// Editing settings on the sidebar page, and how its cards are drawn: what a save sends, what is read again,
// where search and errors lead, and that a card is only rewritten when its content changes.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, act, settle, tap } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }
const options = { skip: !chromium && !process.env.CI && "playwright isn't installed" };
const recorded = (name = "defaults") => JSON.parse(fs.readFileSync(path.join(__dirname, `../build/panel/${name}.json`), "utf8"));

// A page whose settings live in `window.__store`, as they do in the integration: a save changes them, and so can anything else.
async function openSettings(browser, { fixture = recorded(), size, view = "settings" } = {}) {
  const { page, errors } = await openPage(browser, fixture, true);
  if (size) await page.setViewportSize(size);
  await page.evaluate(() => {
    customElements.define("ha-form", class extends HTMLElement {
      set schema(rows) { this._rows = rows; this.replaceChildren(...rows.map((row) => { const el = document.createElement("div"); el.schema = row; el.textContent = row.name; el.style.height = "56px"; return el; })); }
      get schema() { return this._rows; }
    });
    const hass = window.__hass, call = hass.callWS.bind(hass);
    window.__saves = []; window.__asked = 0; window.__store = {}; window.__fail = null;
    hass.callWS = async (msg) => {
      if (msg.type === "sentient/settings") {
        window.__asked++;
        if (window.__fail) throw window.__fail;
      }
      if (msg.type === "sentient/settings/save") {
        window.__saves.push(msg);
        if (window.__refuse) throw window.__refuse;
        Object.assign(window.__store, msg.data);
        const answer = await call({ type: "sentient/settings" });
        return { saved: msg.group, data: { ...answer.data, ...window.__store } };
      }
      const answer = await call(msg);
      return msg.type === "sentient/settings" ? { ...answer, data: { ...answer.data, ...window.__store } } : answer;
    };
    window.__edit = (name, value) => {
      const form = [...window.__panel.shadowRoot.querySelectorAll("ha-form")].find((el) => el.schema.some((row) => row.name === name));
      form.dispatchEvent(new CustomEvent("value-changed", { detail: { value: { ...form.data, [name]: value } } }));
    };
  });
  await page.evaluate((v) => window.__panel._show(v, true), view);
  await page.waitForFunction(() => window.__panel._settings || window.__panel._view !== "settings");
  return { page, errors };
}
const inPage = async (work) => {
  const browser = await chromium.launch();
  try { await work(browser); } finally { await browser.close(); }
};

test("a save sends only what was changed, so a newer change made elsewhere is kept", options, () => inPage(async (browser) => {
  const { page, errors } = await openSettings(browser);
  await act(page, "goto", "voice");
  await page.waitForFunction(() => window.__panel._forms?.length);
  const save = page.locator('.savebar [data-act="save"]'), undo = page.locator('.savebar [data-act="reset"]');
  assert.equal(await save.isDisabled(), true, "SAVE is live with nothing to save");
  await page.evaluate(() => { window.__store.follow_minutes = 15; window.__edit("speak_volume", 40); });  // the voice changes one while this page is open
  assert.equal(await save.isDisabled(), false);
  assert.equal(await undo.isDisabled(), false);
  await save.click();
  await page.waitForFunction(() => /SAVED/.test(window.__panel.shadowRoot.getElementById("status").textContent));
  assert.deepEqual(await page.evaluate(() => window.__saves.map((msg) => msg.data)), [{ speak_volume: 40 }]);
  assert.equal(await page.evaluate(() => window.__store.follow_minutes), 15);
  assert.equal(await save.isDisabled(), true);
  // changed and changed back is nothing to save
  await page.evaluate(() => { window.__edit("speak_volume", 60); window.__edit("speak_volume", 40); });
  assert.equal(await save.isDisabled(), true);
  assert.deepEqual(errors, []);
}));

test("settings are read again on opening, and after a failed load, without a refresh", options, () => inPage(async (browser) => {
  const { page } = await openSettings(browser);
  await page.evaluate(() => { window.__store.persona = "Orbit"; window.__panel._show("overview", true); window.__panel._show("settings", true); });
  await page.waitForFunction(() => window.__panel._settings.data.persona === "Orbit");
  await page.evaluate(() => {
    window.__panel._settings = null; window.__fail = new Error("Home Assistant is starting");
    window.__panel._show("overview", true); window.__panel._show("settings", true);
  });
  await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("snav").textContent.includes("Home Assistant is starting"));
  await page.evaluate(() => { window.__fail = null; window.__panel._show("overview", true); window.__panel._show("settings", true); });
  await page.waitForFunction(() => window.__panel._settings && !window.__panel.shadowRoot.getElementById("snav").textContent.includes("Home Assistant is starting"));
}));

test("leaving a page with unsaved changes asks first, and reading settings again never replaces them", options, () => inPage(async (browser) => {
  const { page } = await openSettings(browser);
  await act(page, "goto", "voice");
  await page.waitForFunction(() => window.__panel._forms?.length);
  await page.evaluate(() => { window.__asks = []; window.confirm = (text) => { window.__asks.push(text); return false; }; window.__edit("speak_volume", 40); });
  await page.locator('.tabs [data-view="house"]').click();
  assert.deepEqual(await page.evaluate(() => [window.__asks.length, window.__panel._view]), [1, "settings"]);
  await page.evaluate(() => { window.__store.speak_volume = 70; return window.__panel._openSettings(); });
  assert.equal(await page.evaluate(() => window.__panel._draft.speak_volume), 40);
  await page.evaluate(() => { window.confirm = () => true; });
  await page.locator('.tabs [data-view="house"]').click();
  assert.equal(await page.evaluate(() => window.__panel._view), "house");
}));

test("search finds words in any order and opens the page at that setting", options, () => inPage(async (browser) => {
  const { page } = await openSettings(browser);
  await page.locator("#sfind").fill("quiet volume");
  const hit = page.locator('#snav [data-field="night_volume"]');
  assert.equal(await hit.count(), 1);
  await hit.click();
  await page.waitForFunction(() => {
    const row = [...window.__panel.shadowRoot.querySelectorAll("ha-form>div")].find((el) => el.schema.name === "night_volume");
    if (!row?.closest("details")?.open) return false;
    const box = row.getBoundingClientRect();
    return box.height && box.top >= 0 && box.bottom <= innerHeight;
  });
}));

test("a value the integration refuses is named by its label and shown", options, () => inPage(async (browser) => {
  const { page } = await openSettings(browser);
  await act(page, "goto", "voice");
  await page.waitForFunction(() => window.__panel._forms?.length);
  await page.evaluate(() => { window.__refuse = new Error("value must be at most 100 for dictionary value @ data['night_volume']"); window.__edit("night_volume", 400); });
  assert.ok(await tap(page, "save"));
  await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("status").textContent === "Speaking volume in quiet hours: value must be at most 100");
}));

test("SAVE stays on screen while a long page is scrolled, on a tablet and above a phone's tabs", options, () => inPage(async (browser) => {
  for (const size of [{ width: 1280, height: 720 }, { width: 390, height: 800 }]) {
    const { page } = await openSettings(browser, { size });
    await act(page, "goto", "voice");
    await page.waitForFunction(() => window.__panel._forms?.length);
    await page.evaluate(() => { window.__panel.shadowRoot.querySelectorAll("details.sec").forEach((el) => { el.open = true; }); window.__edit("speak_volume", 40); });
    await settle(page);
    const at = await page.evaluate(() => {
      const box = (el) => el.getBoundingClientRect(), root = window.__panel.shadowRoot;
      const save = box(root.querySelector('.savebar [data-act="save"]')), tabs = box(root.querySelector(".tabs"));
      return { bottom: save.bottom, limit: innerWidth < 721 ? tabs.top : innerHeight, page: box(root.getElementById("body")).bottom };
    });
    assert.ok(at.page > at.limit + 200, "the page isn't long enough to prove anything");
    assert.ok(at.bottom <= at.limit, `SAVE is at ${at.bottom}, past ${at.limit} at ${size.width}px`);
    await page.close();
  }
}));

test("a card is rewritten only when its content changes, and keeps what was unfolded", options, () => inPage(async (browser) => {
  const { page, errors } = await openSettings(browser, { fixture: recorded("all_on"), view: "mind" });
  await settle(page);
  await page.evaluate(() => window.__panel._render());
  await settle(page);
  const changes = await page.evaluate(async () => {
    const panel = window.__panel, seen = [];
    const watch = new MutationObserver((rows) => seen.push(...rows.filter((row) => row.type === "childList").map((row) => row.target.id || row.target.className)));
    watch.observe(panel.shadowRoot.getElementById("mp"), { childList: true, subtree: true });
    panel._render();
    await new Promise((done) => setTimeout(done, 200));
    watch.disconnect();
    return seen;
  });
  assert.deepEqual(changes, [], "an unchanged page was redrawn");
  const folds = await page.evaluate(async () => {
    const panel = window.__panel, root = panel.shadowRoot.getElementById("mp");
    const fold = [...root.querySelectorAll(".card details")][0], card = fold.closest(".card");
    fold.open = true;
    const mind = Object.values(window.__hass.states).find((state) => state.entity_id.endsWith("_mind"));
    mind.attributes.self.status.forEach((row) => { row.why = "changed for this test"; });
    const before = card.innerHTML;
    panel._render();
    await new Promise((done) => setTimeout(done, 200));
    return { changed: before !== card.innerHTML, open: card.querySelector("details").open };
  });
  assert.deepEqual(folds, { changed: true, open: true });
  assert.deepEqual(errors, []);
}));

test("text is at least 10px, phone tabs carry their names and Ask is always there", options, () => inPage(async (browser) => {
  for (const width of [1280, 820, 390]) {
    const { page } = await openSettings(browser, { fixture: recorded("all_on"), size: { width, height: 844 }, view: "overview" });
    for (const view of ["overview", "house", "mind", "security", "timeline", "settings"]) {
      await page.evaluate((v) => window.__panel._show(v, true), view);
      await settle(page);
      const found = await page.evaluate(() => {
        const root = window.__panel.shadowRoot, small = new Set();
        for (const el of root.querySelectorAll("*")) {
          if (!el.checkVisibility() || el.closest("svg") || ![...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim())) continue;
          if (parseFloat(getComputedStyle(el).fontSize) < 10) small.add(`${el.className}: ${el.textContent.trim().slice(0, 30)}`);
        }
        return { small: [...small], wide: window.__panel.scrollWidth - window.__panel.clientWidth, ask: root.querySelector(".ask").checkVisibility(),
          tabs: [...root.querySelectorAll(".tabs button")].map((b) => [b.checkVisibility() && b.getBoundingClientRect().right <= innerWidth && b.innerText.trim().length > 2, b.getAttribute("aria-label")]) };
      });
      assert.deepEqual(found.small, [], `${view} at ${width}px`);
      assert.ok(found.wide <= 1, `${view} scrolls sideways at ${width}px`);
      assert.equal(found.ask, true);
      for (const [named, label] of found.tabs) { assert.ok(named, `a tab has no name at ${width}px`); assert.ok(label); }
    }
    await page.close();
  }
}));

test("the Overview counts open their card, from the keyboard too", options, () => inPage(async (browser) => {
  const { page } = await openSettings(browser, { view: "overview" });
  await settle(page);
  const routines = page.locator('[data-act="jump"][data-id="house:rout"]');
  assert.equal(await routines.getAttribute("role") ?? "button", "button");
  await routines.focus();
  await page.keyboard.press("Enter");
  assert.equal(await page.evaluate(() => window.__panel._view), "house");
}));

test("on a phone the Settings groups are listed once", options, () => inPage(async (browser) => {
  const { page } = await openSettings(browser, { size: { width: 390, height: 844 } });
  assert.equal(await page.locator("#snav .menu").filter({ visible: true }).count(), 0);
  await act(page, "goto", "voice");
  assert.equal(await page.locator("#snav .menu").filter({ visible: true }).count(), 1);
  await page.locator("#sfind").fill("volume");
  assert.ok(await page.locator("#snav .nav").filter({ visible: true }).count() > 1);
}));

test("a page with changes nobody has saved isn't loaded again after an update", options, () => inPage(async (browser) => {
  const { page, errors } = await openSettings(browser);
  const free = () => page.evaluate(() => window.dispatchEvent(new CustomEvent("sentient-refresh", { cancelable: true })));
  await act(page, "goto", "voice");
  await page.waitForFunction(() => window.__panel._forms?.length);
  assert.equal(await page.evaluate(() => window.sentientInUse), true);
  assert.equal(await free(), true, "nothing is changed, so nothing would be lost");
  await page.evaluate(() => window.__edit("speak_volume", 40));
  assert.equal(await free(), false, "an unsaved change would be lost");
  await page.locator('.savebar [data-act="reset"]').click();
  await settle(page);
  assert.equal(await free(), true);
  assert.deepEqual(errors, []);
}));

test("learn-only background trial is visible and checking its counts sends no test request", options, () => inPage(async (browser) => {
  const { page, errors } = await openSettings(browser, { fixture: recorded("all_on") });
  await act(page, "goto", "door");
  await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")].some(el => el.schema.some(r => r.name === "ai_routing_background_trial")));
  await page.evaluate(() => window.__edit("ai_routing_background_trial", true));
  await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")].some(el => el.schema.some(r => r.name === "ai_routing_background_trial_daily_limit")));
  await page.evaluate(() => {
    const hass = window.__hass, call = hass.callWS.bind(hass);
    window.__trialCalls = [];
    hass.callWS = async msg => {
      if (msg.type !== "sentient/ai/routing/calibrate") return call(msg);
      window.__trialCalls.push(msg);
      return { primary: { samples: 20, success_rate: 1, p95_ms: 7000 }, alternative: { samples: 20, success_rate: 1, p95_ms: 6000 },
        background_trial: { enabled: true, attempts_today: 2, daily_limit: 0, serving: false,
          jobs: [{ job: "worth saying?", samples: 2, valid: 1, decisions: 2, agreed: 1, p95_ms: 17399 }] } };
    };
  });
  await page.locator('[data-act="routecalstatus"]').click();
  const status = page.locator('#routingcalstatus');
  await page.waitForFunction(() => window.__panel.shadowRoot.getElementById('routingcalstatus').textContent.includes('learning only'));
  assert.match(await status.textContent(), /2\/∞/);
  assert.match(await status.textContent(), /1\/2 valid formats, 1\/2 decisions agreed, p95 17399 ms/);
  assert.deepEqual(await page.evaluate(() => window.__trialCalls.map(c => c.action)), ["status"]);
  assert.deepEqual(errors, []);
}));
