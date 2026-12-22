// The command-centre look: the core with the day around it, the memory map, and one tap for each light.
const {test, before, after} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {chromium} = require("playwright");
const {openPage} = require("./panel_harness.cjs");

const ROOT = path.join(__dirname, "..");
const FIXTURE = path.join(ROOT, "build/panel/all_on.json");
let browser;
before(async () => { browser = await chromium.launch({args:["--no-sandbox"]}); });
after(async () => { await browser?.close(); });

function house() {
  const fixture = JSON.parse(fs.readFileSync(FIXTURE, "utf8"));
  const answer = (type) => fixture.answers.find((a) => a.request.type === type);
  answer("sentient/memories").result.items = [
    {id:"a", text:"The boiler was serviced in September", category:"fact", created:new Date().toISOString(), hits:3, links:["area:loft"], pinned:true},
    {id:"b", text:"The loft hatch sticks", category:"fact", created:new Date().toISOString(), hits:0, links:["area:loft"], pinned:false},
    {id:"c", text:"No announcements after ten", category:"preference", created:new Date().toISOString(), hits:9, links:[], pinned:false},
  ];
  const day = answer("sentient/day").result;
  day.on = true; day.hours = day.hours.map(() => ({movement:0, spoke:0, outside:0, you:0})); day.hours[8] = {movement:4, spoke:1, outside:0, you:2};
  return fixture;
}

test("the day is drawn around the core, and the picture stays when the core can't be drawn", async () => {
  const {page, errors} = await openPage(browser, house(), true, "en-GB");
  const root = (fn) => page.evaluate(fn);
  await page.waitForFunction(() => window.__panel.shadowRoot.querySelectorAll("#hdial .db").length === 3);
  assert.equal(await root(() => window.__panel.shadowRoot.querySelectorAll("#hdial .db0").length), 24);
  assert.equal(await root(() => window.__panel.shadowRoot.querySelectorAll("#hdial path.hand").length), 1);
  assert.equal(await root(() => { const orb = window.__panel.shadowRoot.getElementById("horb"); return Boolean(orb.querySelector("canvas")) !== (getComputedStyle(orb.querySelector("img")).display !== "none"); }), true);
  assert.deepEqual(errors.filter((e) => !e.includes("404")), []);  // the logo isn't served here
  await page.close();
});

test("the core stops when the page is taken away", async () => {
  const {page} = await openPage(browser, house(), true, "en-GB");
  const stopped = await page.evaluate(async () => {
    let stops = 0;
    window.__panel._core = {stop() { stops++; }};
    window.__panel.remove();
    return [stops, window.__panel._core === undefined];
  });
  assert.deepEqual(stopped, [1, true]);
  await page.close();
});

test("the memory map shows each kind, names the star under the pointer, and is put away with guests in", async () => {
  const {page, errors} = await openPage(browser, house(), true, "en-GB");
  await page.evaluate(() => window.__panel._show("mind", false));
  await page.waitForFunction(() => window.__panel._map && !window.__panel.shadowRoot.getElementById("mmap").hidden);
  const labels = await page.evaluate(() => [...window.__panel.shadowRoot.querySelectorAll(".mk")].map((b) => b.textContent.trim()));
  assert.deepEqual(labels, ["FACT 2", "PREFERENCE 1"]);
  const said = await page.evaluate(() => {
    const root = window.__panel.shadowRoot, canvas = root.querySelector("#mmapc canvas"), box = canvas.getBoundingClientRect(), tip = root.getElementById("mmapt");
    const found = new Set();
    for (let x = 0; x < box.width; x += 9) for (let y = 0; y < box.height; y += 9) {
      canvas.dispatchEvent(new PointerEvent("pointermove", {clientX:box.left + x, clientY:box.top + y}));
      if (!tip.hidden) found.add(tip.textContent);
    }
    canvas.dispatchEvent(new PointerEvent("pointerleave"));
    return {found:[...found].sort(), after:tip.hidden};
  });
  assert.deepEqual(said, {found:["No announcements after ten", "The boiler was serviced in September", "The loft hatch sticks"], after:true});
  // tapping a kind opens Memories showing only that kind
  await page.evaluate(() => window.__panel.shadowRoot.querySelector('.mk[data-id="fact"]').click());
  await page.waitForFunction(() => window.__panel.shadowRoot.querySelectorAll("#body .mem, #sheetb .mem").length === 2);
  const guest = await page.evaluate(() => {
    const id = Object.keys(window.__hass.states).find((k) => k.endsWith("_guest_mode"));
    window.__hass = {...window.__hass, states:{...window.__hass.states, [id]:{...window.__hass.states[id], state:"on", last_updated:"now"}}};
    window.__panel.hass = window.__hass;
    window.__panel._render();
    const root = window.__panel.shadowRoot;
    return [root.getElementById("mmap").hidden, root.getElementById("mmapl").textContent];
  });
  assert.deepEqual(guest, [true, ""]);
  assert.deepEqual(errors.filter((e) => !e.includes("404")), []);  // the logo isn't served here
  await page.close();
});

test("the light tiles: up to eight, how bright each is, and left out when the house has none", async () => {
  const panes = await import(path.join(ROOT, "custom_components/sentient/frontend/sentient-dashboard-panes.js"));
  const states = {"light.lamp":{state:"on", attributes:{brightness:128}}, "light.hall":{state:"off", attributes:{}}, "light.shed":{state:"unavailable", attributes:{}}};
  const ctx = (lights) => ({p:{lights}, state:(id) => states[id], name:(id) => id === "light.lamp" ? "Lamp light" : id});
  const some = panes.quick(ctx(Object.keys(states)));
  assert.equal(some.tag, "1 / 3");
  assert.match(some.html, /class="ql on" data-toggle="light\.lamp" data-hold="light\.lamp"[^]*?<b>Lamp<\/b><span>50%<\/span>/);
  assert.match(some.html, /class="ql x"[^]*?Offline/);
  for (let i = 0; i < 10; i++) states[`light.n${i}`] = {state:"off", attributes:{}};
  assert.equal(panes.quick(ctx(Object.keys(states))).html.match(/data-toggle/g).length, 8);
  assert.equal(panes.quick(ctx([])).none, true);
});

test("Features is a row under Memory & privacy that opens its own page, amber when something has a problem", async () => {
  const fixture = house();
  const {page, errors} = await openPage(browser, fixture, true, "en-GB");
  await page.evaluate(() => window.__panel._show("mind", true));
  await page.waitForFunction(() => window.__panel._mindDetails);   // its own answer first, or a late one would take the place of the list below
  await page.evaluate(() => {
    // the sensor only counts them; the list comes over the websocket
    const p = window.__panel;
    p._st("mind").attributes.features = {on:3, working:1, problem:1};
    p._mindDetails = {...p._mindDetails, features:{quiet_days:7, totals:{working:1, problem:1}, other_ai:{}, features:[
      {id:"brief", name:"Briefings", status:"working", why:"", used_week:4, ai_week:0, page:"briefing"},
      {id:"rain", name:"Rain warnings", status:"problem", why:"no weather entity", used_week:0, ai_week:0, page:"rain"},
      {id:"disco", name:"Party mode", status:"off", why:"", used_week:0, ai_week:0, page:"party"}]}};
    p._show("mind", true);
  });
  const row = page.locator('#mmg [data-act="tabpage"][data-id="features"]');
  await row.waitFor();
  assert.match(await row.textContent(), /Features.*1 WORKING · 1 WITH A PROBLEM/s);
  assert.ok(await row.evaluate((el) => el.classList.contains("warn")));
  assert.equal(await page.locator("#mfeat").count(), 0);
  assert.equal(await page.locator("#mp .fchip").count(), 0);  // the long list isn't on the page itself
  await row.click();
  const sheet = page.locator("#sheetb");
  await sheet.locator(".fchip", {hasText:"Briefings"}).waitFor();
  assert.match(await sheet.textContent(), /Rain warnings.*no weather entity.*Switched off \(1\)/s);
  await sheet.locator('[data-act="goto"][data-id="rain"]').click();
  assert.equal(await page.evaluate(() => window.__panel._view), "settings");
  assert.deepEqual(errors.filter((e) => !/404/.test(e)), []);  // the picture isn't served here
  await page.close();
});

test("Every column fits the screen: what doesn't fit folds to its title, warnings keep their room, and a tap opens it in full", async () => {
  const {page, errors} = await openPage(browser, house(), true, "en-GB");
  await page.setViewportSize({width:1440, height:800});
  for (const view of ["overview", "house", "mind", "security"]) {
    await page.evaluate((v) => window.__panel._show(v, true), view);
    await page.waitForTimeout(150);
    const over = await page.evaluate(() => [...window.__panel.shadowRoot.querySelectorAll(".page:not([hidden]) .lane")].filter((l) => l.scrollHeight > l.clientHeight + 2).map((l) => l.textContent.slice(0, 40)));
    assert.deepEqual(over, [], view);
  }
  // long cards, one of them with a warning at the bottom of the column
  await page.evaluate(() => {
    const p = window.__panel; p._show("mind", true);
    const lane = p._$("mself").parentElement;
    const away = document.createElement("div"); away.hidden = true; away.append(...lane.children); lane.parentElement.append(away);  // the page still draws its own cards
    lane.insertAdjacentHTML("beforeend", ["a", "b", "c"].map((id) => `<div class="card" id="t${id}"><div class="h"><span class="t">${id}</span><i></i><em>9</em></div>${`<div class="r${id === "c" ? " warn" : ""}"><b>row</b></div>`.repeat(9)}</div>`).join(""));
  });
  const how = () => page.evaluate(() => ["ta", "tb", "tc"].map((id) => window.__panel._$(id).className));
  await page.waitForFunction(() => /fold|peek/.test(window.__panel._$("tb").className));
  assert.deepEqual((await how())[2], "card");
  const head = page.locator("#tb > .h");
  assert.equal(await head.getAttribute("aria-expanded"), "false");
  await head.focus(); await page.keyboard.press("Enter");  // by keyboard as well as by touch
  assert.match((await how())[1], /big/);
  assert.equal(await page.locator("#tb .r").last().isVisible(), true);
  await page.keyboard.press("Escape");
  assert.match((await how())[1], /fold|peek/);
  await head.click(); await page.locator("#foldx").click();
  assert.match((await how())[1], /fold|peek/);
  // while cards are being moved about they are all whole
  await page.evaluate(() => { window.__panel._layoutEdit = true; window.__panel._fit(); });
  assert.deepEqual(await how(), ["card", "card", "card"]);
  await page.evaluate(() => { window.__panel._layoutEdit = false; });
  // on a phone a tap opens it where it is
  await page.setViewportSize({width:390, height:844});
  await page.waitForFunction(() => /fold|peek/.test(window.__panel._$("tb").className));
  await head.click();
  assert.deepEqual((await how())[1], "card");
  assert.equal(await head.getAttribute("aria-expanded"), "true");
  await head.click();
  assert.match((await how())[1], /fold|peek/);
  assert.deepEqual(errors.filter((e) => !/404/.test(e)), []);
  await page.close();
});

test("House health names each problem for what it is, not as a low battery", async () => {
  const {page, errors} = await openPage(browser, house(), true, "en-GB");
  await page.evaluate(() => {
    const p = window.__panel;
    p._st("health").attributes.issues = [
      {kind:"wiring", name:"light.old", gone:true}, {kind:"voice", name:"Kitchen", text:"Kitchen keeps hearing no words"},
      {kind:"selftest", name:"Self-test: rain", text:"The rain question was answered wrongly"}, {kind:"battery", name:"Loft sensor", level:null}];
    p._show("overview", true); p._render();
  });
  const rows = await page.locator("#health .r").allTextContents();
  assert.match(rows[0], /light\.old\s*NO LONGER EXISTS/);
  assert.match(rows[1], /Kitchen keeps hearing no words/);
  assert.match(rows[2], /The rain question was answered wrongly/);
  assert.match(rows[3], /Loft sensor\s*LOW/);
  assert.equal(rows.filter((r) => r.includes("LOW")).length, 1);
  assert.deepEqual(errors.filter((e) => !/404/.test(e)), []);
  await page.close();
});

test("A row with a closed list inside keeps its bottom edge when the card is cut short", async () => {
  const {page, errors} = await openPage(browser, house(), true, "en-GB");
  await page.evaluate(() => {
    const p = window.__panel; p._show("mind", true);
    const lane = p._$("mself").parentElement;
    const away = document.createElement("div"); away.hidden = true; away.append(...lane.children); lane.parentElement.append(away);  // the page still draws its own cards
    lane.insertAdjacentHTML("beforeend", ["a", "b"].map((id) => `<div class="card" id="t${id}"><div class="h"><span class="t">${id}</span><i></i></div>${'<div class="r warn"><b class="wrap">asked<small>why</small><details><summary>What happened</summary><small>said</small></details></b></div>'.repeat(14)}</div>`).join(""));
  });
  let cuts = 0;
  for (let height = 760; height <= 960; height += 10) {
    await page.setViewportSize({width:1280, height});
    const [cut, sliced] = await page.evaluate(() => {
      window.__panel._fit();
      const cards = [...window.__panel.shadowRoot.querySelectorAll("#mp .card.peek")];
      return [cards.length, cards.flatMap((card) => {
        const end = card.getBoundingClientRect().bottom;
        return [...card.querySelectorAll(".r")].filter((e) => { const b = e.getBoundingClientRect(); return b.top < end - 2 && b.bottom > end + 1; }).map(() => card.id);
      })];
    });
    cuts += cut;
    assert.deepEqual(sliced, [], `1280x${height}`);
  }
  assert.ok(cuts > 0, "nothing was cut short");
  assert.deepEqual(errors.filter((e) => !/404/.test(e)), []);
  await page.close();
});

test("A card cut short ends after a whole row, at every size", async () => {
  const {page, errors} = await openPage(browser, house(), true, "en-GB");
  await page.evaluate(() => {
    const p = window.__panel; p._show("mind", true);
    const lane = p._$("mself").parentElement;
    const away = document.createElement("div"); away.hidden = true; away.append(...lane.children); lane.parentElement.append(away);  // the page still draws its own cards
    lane.insertAdjacentHTML("beforeend", ["a", "b", "c"].map((id) => `<div class="card" id="t${id}"><div class="h"><span class="t">${id}</span><i></i></div><div class="lgs">${`<div class="lg"><span class="ring"></span><b>dial</b></div>`.repeat(3)}</div>${'<div class="r"><b class="wrap">row<small>two lines</small></b></div>'.repeat(14)}<details open><summary>More</summary>${'<div class="r"><b>inside</b></div>'.repeat(5)}</details></div>`).join(""));
  });
  for (const [width, height] of [[1920, 970], [1779, 1068], [1440, 800], [1280, 800], [1024, 600], [390, 844]]) {
    await page.setViewportSize({width, height});
    await page.evaluate(() => window.__panel._fit());
    const bad = await page.evaluate(() => {
      const cut = [...window.__panel.shadowRoot.querySelectorAll("#mp .card.peek")];
      return {cut:cut.length, sliced:cut.flatMap((card) => {
        const end = card.getBoundingClientRect().bottom;
        return [...card.querySelectorAll(".r, .lgs, .ltrend, summary")].filter((e) => { const b = e.getBoundingClientRect(); return b.top < end - 2 && b.bottom > end + 1; }).map((e) => `${card.id} ${e.className}`);
      })};
    });
    assert.ok(bad.cut > 0, `nothing was cut short at ${width}x${height}`);
    assert.deepEqual(bad.sliced, [], `${width}x${height}`);
  }
  assert.deepEqual(errors.filter((e) => !/404/.test(e)), []);
  await page.close();
});
