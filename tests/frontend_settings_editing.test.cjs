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
  const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? {executablePath: process.env.SENTIENT_CHROMIUM_PATH, args: ["--no-sandbox"]} : {});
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

test("specialist Settings stay folded and every enabled control remains available", options, () => inPage(async (browser) => {
  // These budgets are the number of editable controls on first opening each page, not the total options.
  const budgets = { page:5, voice:7, door:5, mind:4, memory:5, quiet:5, reading:2 };
  for (const name of ["defaults", "all_on"]) {
    const {page, errors} = await openSettings(browser, {fixture:recorded(name)});
    for (const [id, budget] of Object.entries(budgets)) {
      await act(page, "goto", id);
      await page.waitForFunction((id) => window.__panel._group === id && window.__panel._forms?.length > 0, id);
      const counts = await page.evaluate((id) => {
        const root = window.__panel.shadowRoot, forms = [...root.querySelectorAll("#formwrap ha-form")];
        const fields = forms.flatMap((f) => f.schema.map((x) => x.name));
        const initial = forms.filter((f) => !f.closest("details") || f.closest("details").open).reduce((n, f) => n + f.schema.length, 0);
        const group = window.__panel._settings.groups.find((g) => g.id === id);
        return {initial, fields, offered:group.schema.map((f) => f.name)};
      }, id);
      assert.ok(counts.initial <= budget, `${id}/${name}: ${counts.initial} > ${budget} open controls`);
      assert.equal(new Set(counts.fields).size, counts.fields.length, "no duplicated form control");
      if (name === "all_on") assert.deepEqual([...counts.fields].sort(), [...counts.offered].sort(), `${id}: every offered control is accessible`);
    }
    assert.deepEqual(errors, []);
    await page.close();
  }
}));

test("3D house sections only appear when useful, and turning them off retains the individual choices", options, () => inPage(async (browser) => {
  const {page, errors} = await openSettings(browser);
  await act(page, "goto", "page");
  await page.waitForFunction(() => window.__panel._forms?.length);
  const section = page.locator('#formwrap details.sec').filter({has:page.locator('summary>span',{hasText:/^House$/})});
  assert.equal(await section.count(), 1);
  assert.equal(await section.isVisible(), false);
  await page.evaluate(() => window.__edit("sentient_dashboard_house", true));
  assert.equal(await section.isVisible(), true);
  await section.locator("summary").click();
  await page.evaluate(() => window.__edit("sentient_dashboard_house_power", false));
  await page.evaluate(() => window.__edit("sentient_dashboard_house", false));
  assert.equal(await section.isVisible(), false);
  await page.evaluate(() => window.__edit("sentient_dashboard_house", true));
  assert.equal(await section.isVisible(), true);
  assert.equal(await page.evaluate(() => window.__panel._draft.sentient_dashboard_house_power), false);
  assert.deepEqual(errors, []);
}));

test("an off grandparent hides its retained on child; search opens the visible controlling setting", options, () => inPage(async (browser) => {
  const {page, errors} = await openSettings(browser, {fixture:recorded("all_on")});
  await act(page, "goto", "quiet");
  await page.waitForFunction(() => window.__panel._forms?.length);
  const has = (name) => page.evaluate((name) => window.__panel._forms.some((f) => f.schema.some((x) => x.name === name)), name);
  assert.equal(await has("alarm_actions"), true);
  await page.evaluate(() => window.__edit("morning_alarms", false));
  assert.equal(await has("alarm_ring"), false);
  assert.equal(await has("alarm_actions"), false);
  assert.equal(await page.evaluate(() => window.__panel._draft.alarm_ring), true, "remember the hidden on choice");
  await page.locator('.savebar [data-act="save"]').click();
  await page.waitForFunction(() => /SAVED/.test(window.__panel.shadowRoot.getElementById("status").textContent));
  assert.deepEqual(await page.evaluate(() => window.__saves.map((s) => s.data)), [{morning_alarms:false}]);
  await page.locator("#sfind").fill("When the alarm rings, do");
  await page.locator('#snav [data-field="alarm_actions"]').click();
  await page.waitForFunction(() => {
    const row = [...window.__panel.shadowRoot.querySelectorAll("ha-form>div")].find((el) => el.schema.name === "morning_alarms");
    return row?.getBoundingClientRect().height > 0 && row.closest("details")?.open;
  });
  assert.equal(await page.evaluate(() => window.__panel._draft.morning_alarms), false, "search did not enable the parent");
  assert.equal(await has("alarm_actions"), false);
  await page.evaluate(() => window.__edit("morning_alarms", true));
  assert.equal(await has("alarm_actions"), true);
  assert.equal(await page.evaluate(() => window.__panel._draft.alarm_ring), true, "the preserved choice works when enabled again");
  assert.deepEqual(errors, []);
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
          jobs: [{ job: "worth saying?", samples: 2, valid: 1, decisions: 2, agreed: 1, p95_ms: 17399 },
            { job: "related words for memories", samples: 1, valid: 1, decisions: 0, agreed: 0, p95_ms: 5500 },
            { job: "daily digest", samples: 1, valid: 1, decisions: 0, agreed: 0, p95_ms: 6000 }],
          readiness: [
            {job:"the story of the day", samples:5, target:20, primary_passed:4, checks:4, candidate_passed:3, accepted:0, reviewed:0, reason:"guard_failed", eligible_to_serve:false},
            {job:"briefing", samples:0, target:20, primary_passed:0, checks:0, candidate_passed:0, accepted:0, reviewed:0, reason:"more_comparisons", eligible_to_serve:false},
            {job:"related words for memories", samples:1, target:20, primary_passed:1, checks:1, candidate_passed:1, accepted:0, reviewed:0, reason:"more_comparisons", eligible_to_serve:false},
            {job:"daily digest", samples:1, target:20, primary_passed:1, checks:1, candidate_passed:0, accepted:0, reviewed:0, reason:"guard_failed", eligible_to_serve:false}
          ] },
        routing_usage: { today: {replaced: 6}, last_7_days: {replaced: 9, trial_calls: 4},
          by_job: {
            "daily digest": { today: {replaced: 1}, last_7_days: {replaced: 2, trial_calls: 0, zero_estimate_replacements: 1}},
            "the story of the day": { today: {replaced: 0}, last_7_days: {replaced: 0, trial_calls: 4, zero_estimate_replacements: 0}}
          } } };
    };
  });
  await page.locator('[data-act="routecalstatus"]').click();
  const status = page.locator('#routingcalstatus');
  await page.waitForFunction(() => window.__panel.shadowRoot.getElementById('routingcalstatus').textContent.includes('learning only'));
  assert.match(await status.textContent(), /Background AI is learning only; its answers are not used\./);
  assert.match(await status.textContent(), /2\/∞/);
  assert.match(await status.textContent(), /1\/2 valid formats, 1\/2 decisions agreed, p95 17399 ms/);
  assert.match(await status.textContent(), /the story of the day: 5\/20 real comparisons; local checks 4\/4 original, 3\/4 alternative; reviews 0\/0 accepted. Format, decision or local evidence check failed/);
  assert.match(await status.textContent(), /briefing: 0\/20 real comparisons;.*More real comparisons needed/);
  assert.match(await status.textContent(), /Related words for memories: 1\/1 valid formats, 0\/0 decisions agreed/);
  assert.match(await status.textContent(), /Related words for memories: 1\/20 real comparisons; local checks 1\/1 original, 1\/1 alternative/);
  assert.match(await status.textContent(), /Daily digest: 1\/1 valid formats, 0\/0 decisions agreed/);
  assert.match(await status.textContent(), /Daily digest: 1\/20 real comparisons; local checks 1\/1 original, 0\/1 alternative/);
  assert.match(await status.textContent(), /Daily digest: Usual AI requests replaced: 1 today, 2 in 7 days \(1 zero-estimate\); 0 extra trial calls in 7 days\. Billing unknown\./);
  assert.match(await status.textContent(), /the story of the day: Usual AI requests replaced: 0 today, 0 in 7 days \(0 zero-estimate\); 4 extra trial calls in 7 days\. Billing unknown\./);
  assert.doesNotMatch(await status.textContent(), /briefing: Usual AI requests replaced/);
  assert.deepEqual(await page.evaluate(() => window.__trialCalls.map(c => c.action)), ["status"]);
  assert.deepEqual(errors, []);
}));

test("background comparison review is explicit and private, with no calibration calls", options, () => inPage(async (browser) => {
  const fixture = recorded("all_on");
  const {page, errors} = await openSettings(browser, {fixture});
  await act(page, "goto", "door");
  await page.evaluate(() => {
    const hass = window.__hass, call = hass.callWS.bind(hass);
    window.__reviewCalls = [];
    hass.callWS = async msg => {
      if (msg.type !== "sentient/ai/background_review") return call(msg);
      window.__reviewCalls.push(msg);
      return msg.action === "status" ? {jobs: [], pending: {
        token:"123", state:"ready", expires_at: Date.now()/1000+3600,
        prompt:"<img src=x onerror=alert(1)>", reference:{message:"Original"}, candidate:{message:"Draft"}
      }} : {jobs: [{job:"related words for memories", accept:0,reject:0,unsure:1}], pending:null};
    };
  });
  assert.equal(await page.evaluate(() => window.__reviewCalls.length), 0);
  await page.locator('[data-act="backgroundreview"][data-value="status"]').click();
  await page.waitForFunction(() => window.__panel.shadowRoot.getElementById('backgroundreviewcontent').textContent.includes("Draft"));
  const content = page.locator('#backgroundreviewcontent');
  assert.match(await content.textContent(), /<img src=x onerror=alert\(1\)>/);
  assert.equal(await content.locator('img').count(),0);
  await content.locator('[data-value="unsure"]').click();
  await page.waitForFunction(() => window.__reviewCalls.length === 2);
  assert.deepEqual(await page.evaluate(() => window.__reviewCalls.map(c => [c.action,c.token])), [["status",undefined],["unsure","123"]]);
  assert.equal(await content.locator('pre').count(),0);
  assert.match(await page.locator("#backgroundreviewstatus").textContent(), /Related words for memories/);
  assert.deepEqual(errors, []);
}));


test("voice backup and diagnostics show only relevant controls, retaining hidden choices after save and reopen", options, () => inPage(async (browser) => {
  const fixture = recorded("all_on");
  const stored = {speech_hears:"stt.main", speech_speaks:"tts.main", speech_hears_backup:"stt.backup",
    speech_speaks_backup:"tts.backup", speech_speaks_backup_voice:"Previous voice",
    instant_command_kinds:["heating","volume"], voice_slow_seconds:7};
  const settings = fixture.answers.find(a => a.request.type === "sentient/settings").result;
  Object.assign(settings.data, stored, {home_speech:false, local_commands:false, voice_run_health:false});
  const { page, errors } = await openSettings(browser, {fixture});
  const has = name => page.evaluate(name => window.__panel._forms.some(f => f.schema.some(x => x.name === name)), name);
  const backup = ["speech_hears_backup", "speech_speaks_backup", "speech_speaks_backup_voice"];
  const save = async () => {
    await page.locator('.savebar [data-act="save"]').click();
    await page.waitForFunction(() => /SAVED/.test(window.__panel.shadowRoot.getElementById("status").textContent));
  };
  const reopen = async group => {
    // Open another group, then ask the backend for Settings again.
    await act(page, "goto", "quiet");
    await page.evaluate(() => { window.__panel._show("overview", true); window.__panel._show("settings", true); });
    await page.waitForFunction(() => window.__panel._settings && window.__panel._group === "home");
    await act(page, "goto", group);
    await page.waitForFunction(() => window.__panel._forms?.length);
  };
  await act(page, "goto", "voicebackup");
  await page.waitForFunction(() => window.__panel._forms?.length);
  assert.equal(await has("speech_hears"), true);
  assert.equal(await has("speech_speaks"), true);
  for (const field of backup) assert.equal(await has(field), false);
  await page.locator("#sfind").fill("Backup voice");
  await page.locator('#snav [data-field="speech_speaks_backup_voice"]').click();
  await page.waitForFunction(() => window.__panel._group === "voicebackup" &&
    [...window.__panel.shadowRoot.querySelectorAll("ha-form>div")].some(el => el.schema.name === "home_speech" && el.getBoundingClientRect().height > 0));
  assert.equal(await has("speech_speaks_backup_voice"), false);
  assert.equal(await page.evaluate(() => window.__panel._draft.home_speech), false);
  await page.evaluate(() => window.__edit("home_speech", true));
  for (const field of backup) assert.equal(await has(field), true);
  assert.equal(await page.evaluate(() => window.__panel._draft.speech_speaks_backup_voice), stored.speech_speaks_backup_voice);
  await save();
  await page.evaluate(() => window.__edit("home_speech", false));
  for (const field of backup) assert.equal(await has(field), false);
  await save();
  await reopen("voicebackup");
  assert.equal(await has("speech_hears"), true);
  for (const field of backup) assert.equal(await has(field), false);
  await page.evaluate(() => window.__edit("home_speech", true));
  assert.deepEqual(await page.evaluate(fields => Object.fromEntries(fields.map(k => [k,window.__panel._draft[k]])), backup),
    Object.fromEntries(backup.map(k => [k,stored[k]])));
  await save();

  await act(page, "goto", "voice");
  await page.waitForFunction(() => window.__panel._forms?.length);
  assert.equal(await has("instant_command_kinds"), false);
  assert.equal(await has("voice_slow_seconds"), false);
  await page.evaluate(() => { window.__edit("local_commands", true); window.__edit("voice_run_health", true); });
  assert.equal(await has("instant_command_kinds"), true);
  assert.equal(await has("voice_slow_seconds"), true);
  await save();
  await page.evaluate(() => { window.__edit("local_commands", false); window.__edit("voice_run_health", false); });
  assert.equal(await has("instant_command_kinds"), false);
  assert.equal(await has("voice_slow_seconds"), false);
  await save();
  await reopen("voice");
  assert.equal(await has("instant_command_kinds"), false);
  await page.evaluate(() => { window.__edit("local_commands", true); window.__edit("voice_run_health", true); });
  assert.deepEqual(await page.evaluate(() => window.__panel._draft.instant_command_kinds), stored.instant_command_kinds);
  assert.equal(await page.evaluate(() => window.__panel._draft.voice_slow_seconds), stored.voice_slow_seconds);
  await save();
  assert.deepEqual(await page.evaluate(() => window.__saves.map(s => s.data)), [
    {home_speech:true}, {home_speech:false}, {home_speech:true},
    {local_commands:true,voice_run_health:true}, {local_commands:false,voice_run_health:false},
    {local_commands:true,voice_run_health:true}]);
  assert.deepEqual(errors, []);
  await page.close();
}));


test("shared AI provider settings follow either routing switch in the unsaved draft", options, () => inPage(async (browser) => {
  const fixture = recorded("defaults");
  const shared = {ai_routing_alternative:"ai_task.local", ai_routing_primary_cost:1.5,
    ai_routing_alternative_cost:0.05, ai_routing_max_p95_ms:7000};
  const fields = Object.keys(shared);
  const settings = fixture.answers.find(a => a.request.type === "sentient/settings").result;
  Object.assign(settings.data, shared, {ai_routing_enabled:false, hybrid_ai_routing:false});
  const { page, errors } = await openSettings(browser, {fixture});
  const has = name => page.evaluate(name => window.__panel._forms.some(f => f.schema.some(x => x.name === name)), name);
  const visible = async expected => {
    for (const field of fields) assert.equal(await has(field), expected, field);
  };
  const edit = (name, value) => page.evaluate(([name,value]) => window.__edit(name,value), [name,value]);
  const save = async () => {
    await page.locator('.savebar [data-act="save"]').click();
    await page.waitForFunction(() => /SAVED/.test(window.__panel.shadowRoot.getElementById("status").textContent));
  };
  await act(page, "goto", "door");
  await page.waitForFunction(() => window.__panel._forms?.length);
  await visible(false);
  await edit("hybrid_ai_routing", true);
  await visible(true); // must work without saving or enabling background routing
  assert.deepEqual(await page.evaluate(fields => Object.fromEntries(fields.map(k => [k,window.__panel._draft[k]])), fields), shared);
  await save();
  await edit("ai_routing_enabled", true);
  await visible(true);
  await edit("ai_routing_enabled", false);
  await visible(true); // disabling background leaves a hybrid-only draft usable
  await edit("ai_routing_enabled", true);
  await edit("hybrid_ai_routing", false);
  await visible(true); // background-only
  await save();
  await edit("ai_routing_enabled", false);
  await visible(false);
  await save();
  await page.evaluate(() => { window.__panel._show("overview", true); window.__panel._show("settings", true); });
  await page.waitForFunction(() => window.__panel._settings && window.__panel._group === "home");
  await page.locator("#sfind").fill("Alternative AI");
  await page.locator('#snav [data-field="ai_routing_alternative"]').click();
  await page.waitForFunction(() => window.__panel._group === "door" &&
    [...window.__panel.shadowRoot.querySelectorAll("ha-form>div")].some(el => el.schema.name === "ai_routing_enabled" && el.getBoundingClientRect().height > 0));
  await visible(false);
  assert.equal(await page.evaluate(() => window.__panel._draft.ai_routing_enabled),false);
  assert.equal(await page.evaluate(() => window.__panel._draft.hybrid_ai_routing),false);
  await edit("hybrid_ai_routing", true);
  await visible(true);
  assert.deepEqual(await page.evaluate(fields => Object.fromEntries(fields.map(k => [k,window.__panel._draft[k]])), fields), shared);
  assert.deepEqual(await page.evaluate(() => window.__saves.map(s => s.data)), [
    {hybrid_ai_routing:true}, {ai_routing_enabled:true, hybrid_ai_routing:false}, {ai_routing_enabled:false}]);
  assert.deepEqual(errors, []);
}));

test("Settings search finds a translated page name without accents", options, () => inPage(async (browser) => {
  const {page,errors} = await openPage(browser, recorded(), true, "fr");
  await page.locator('[data-view="settings"]').click();
  const search = page.getByRole("searchbox", {name:"Rechercher un réglage…"});
  await search.waitFor();
  await search.fill("camera checks");
  assert.equal(await page.locator('#snav [data-id="checks"]').count(), 1);
  await search.fill("verifications camera");
  assert.equal(await page.locator('#snav [data-id="checks"]').count(), 1);
  assert.deepEqual(errors, []);
}));

test("voice heating scenarios expose exact target rows only when enabled and retain them when disabled", options, () => inPage(async (browser) => {
  const { page, errors } = await openSettings(browser);
  await act(page, "goto", "heating");
  const visible = () => page.evaluate(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")].some(f =>
    f.schema?.some(row => row.name === "heating_scenario_targets")));
  await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")].some(f =>
    f.schema?.some(row => row.name === "heating_scenarios")));
  assert.equal(await visible(), false);
  await page.evaluate(() => window.__edit("heating_scenarios", true));
  await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")].some(f =>
    f.schema?.some(row => row.name === "heating_scenario_targets")));
  const row = [{phrase:"Good morning", entity_id:"climate.heating", temperature:20}];
  await page.evaluate(r => window.__edit("heating_scenario_targets", r), row);
  await page.locator('.savebar [data-act="save"]').click();
  await page.waitForFunction(() => /SAVED/.test(window.__panel.shadowRoot.getElementById("status").textContent));
  assert.deepEqual(await page.evaluate(() => window.__saves.at(-1).data), {heating_scenarios:true, heating_scenario_targets:row});
  await page.evaluate(() => window.__edit("heating_scenarios", false));
  assert.equal(await visible(), false);
  await page.locator('.savebar [data-act="save"]').click();
  await page.waitForFunction(() => /SAVED/.test(window.__panel.shadowRoot.getElementById("status").textContent));
  assert.deepEqual(await page.evaluate(() => window.__saves.at(-1).data), {heating_scenarios:false});
  await page.evaluate(() => window.__edit("heating_scenarios", true));
  await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")].some(f =>
    f.schema?.some(row => row.name === "heating_scenario_targets")));
  assert.deepEqual(await page.evaluate(() => window.__panel._draft.heating_scenario_targets), row);
  assert.deepEqual(errors, []);
}));

test("simple Settings actually hides optional menus on desktop and phone without changing stored options", options, () => inPage(async browser => {
  for (const size of [{width:1280,height:900},{width:390,height:844}]) {
    const {page, errors} = await openSettings(browser, {fixture:recorded("all_on"),size});
    await page.evaluate(async () => {
      window.__store.simple_settings = true;
      await window.__panel._openSettings();
    });
    const body = page.locator("#body");
    assert.equal(await body.locator('[data-act="homemenu"][data-id="heat"]').count(), 0);
    assert.equal(await body.locator('[data-act="homemenu"][data-id="voice"]').count(), 1);
    assert.equal(await body.locator('[data-act="goto"][data-id="usage"]').count(), 1);
    await body.locator('[data-act="showall"]').click();
    assert.equal(await body.locator('[data-act="homemenu"][data-id="heat"]').count(), 1);
    assert.equal(await page.evaluate(() => window.__panel.shadowRoot.activeElement?.dataset.act), "showless");
    await body.locator('[data-act="showless"]').click();
    assert.equal(await body.locator('[data-act="homemenu"][data-id="heat"]').count(), 0);
    // A direct entry from another tab or Settings search still has its menu.
    await act(page, "goto", "heating");
    await page.waitForFunction(() => window.__panel._group === "heating");
    assert.equal(await page.locator('#snav [data-act="menu"][data-id="heat"]').count(), 1);
    assert.equal(await page.locator('#snav [data-act="menu"][data-id="cameras"]').count(), 0);
    assert.deepEqual(await page.evaluate(() => window.__saves), []);
    assert.equal(await page.evaluate(() => window.__store.simple_settings), true);
    assert.deepEqual(errors, []);
    await page.close();
  }
}));

test("opening Settings refreshes its schema, not unrelated private records or lists", options, () => inPage(async browser => {
  const {page, errors} = await openSettings(browser);
  const calls = await page.evaluate(async () => {
    const original = window.__hass.callWS.bind(window.__hass), calls = [];
    window.__hass.callWS = async msg => { calls.push(msg.type); return original(msg); };
    await window.__panel._openSettings();
    return calls;
  });
  assert.ok(calls.includes("sentient/settings"));
  assert.ok(!calls.some(type => /sentient\/(memories|spots|motion_lights|mutes|shortcuts|items)(\/|$)/.test(type)), calls.join(", "));
  // Opening an existing routine/list page still fetches its data.
  await act(page, "goto", "rules");
  await page.waitForFunction(() => !!window.__panel._it?.rules);
  assert.deepEqual(errors, []);
}));
