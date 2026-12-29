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

test("the memory map fills its card whichever kinds a house has, with no star or label in the way of another", async () => {
  const page = await browser.newPage();
  await page.goto("about:blank");
  const code = require("node:fs").readFileSync(path.join(ROOT, "custom_components/sentient/frontend/sentient-panel-visuals.js"), "utf8").replace(/^import .*$/gm, "");
  const kinds = ["fact", "preference", "person", "routine", "note", "correction"];
  for (const [width, height] of [[740, 360], [480, 280], [350, 400]]) {
    for (const counts of [{fact:18, preference:7, person:4, correction:29}, {fact:38, preference:34, person:26, routine:21, note:14, correction:15}, {fact:9},
      {fact:40, preference:1, person:1, routine:1, note:1, correction:60}]) {
      const got = await page.evaluate(async ({code, kinds, counts, width, height}) => {
        const {createMemoryMap} = await import(URL.createObjectURL(new Blob([code], {type:"text/javascript"})));
        document.body.innerHTML = `<div id="map" style="position:relative;width:${width}px;height:${height}px"></div>`;
        const host = document.getElementById("map"), colours = {other:"#00fff7"}, labels = {};
        for (const name of Object.keys(counts)) {
          const label = labels[name] = document.createElement("button");
          label.style.cssText = "position:absolute;transform:translate(-50%,-50%);font:700 10px sans-serif;padding:4px 9px;margin:0;border:1px solid"; label.textContent = `${name.toUpperCase()} ${counts[name]}`;
          host.append(label);
        }
        const found = new Map();
        const map = createMemoryMap(host, colours, (memory, x, y) => { if (memory) found.set(memory.id, [x, y]); }, (name) => labels[name]);
        // The initial layout must work before a ResizeObserver callback is delivered.
        // Do not wait for an animation frame or an arbitrary sleep before testing pointer targets.
        const memories = Object.entries(counts).flatMap(([category, n]) => Array.from({length:n}, (_, i) => ({id:`${category}${i}`, category, text:"x", created:new Date().toISOString(), links:[]})));
        map.set(memories, kinds);
        const canvas = host.querySelector("canvas"), box = canvas.getBoundingClientRect();
        for (let x = 0; x < width; x += 5) for (let y = 0; y < height; y += 5) canvas.dispatchEvent(new PointerEvent("pointermove", {clientX:box.left + x, clientY:box.top + y}));
        map.stop();
        const rects = Object.values(labels).map((l) => l.getBoundingClientRect()).map((b) => [b.left - box.left, b.top - box.top, b.right - box.left, b.bottom - box.top]);
        const spots = [...found.values()];
        return {found:found.size, all:memories.length,
          out:spots.filter(([x, y]) => x < 0 || y < 0 || x > width || y > height).length + rects.filter(([l, t, r, b]) => l < 0 || t < -1 || r > width || b > height + 1).length,
          hidden:spots.filter(([x, y]) => rects.some(([l, t, r, b]) => x > l && x < r && y > t && y < b)).length,
          over:rects.filter((a, i) => rects.some((b, j) => j > i && a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1])).length,
          corners:new Set(spots.map(([x, y]) => `${x > width / 2}${y > height / 2}`)).size};
      }, {code, kinds, counts, width, height});
      const about = `${JSON.stringify(counts)} at ${width}x${height}`;
      assert.ok(got.found >= got.all * 0.9, `${got.found} of ${got.all} could be pointed at: ${about}`);  // a few may share a spot
      assert.deepEqual([got.out, got.hidden, got.over, got.corners], [0, 0, 0, 4], about);
    }
  }
  await page.close();
});

test("every part of the page comes from the same update as the page, so an old saved copy can't leave the map blank", async () => {
  const {page} = await openPage(browser, house(), true, "en-GB");
  await page.evaluate(() => window.__panel._show("mind", true));
  await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("#mmapl .mk")].length === 2 && [...window.__panel.shadowRoot.querySelectorAll("#mmapl .mk")].every((label) => label.style.left));
  const parts = await page.evaluate(() => performance.getEntriesByType("resource").map((file) => new URL(file.name).pathname).filter((name) => name.endsWith(".js")));
  assert.ok(parts.includes("/sentient_frontend/v-0a1b2c/sentient-panel-visuals.js"), `${parts}`);
  assert.deepEqual(parts.filter((part) => !part.startsWith("/sentient_frontend/v-0a1b2c/")), []);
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
  // the sensor only counts them; the list comes over the websocket, which the page asks again whenever the minute changes
  fixture.answers.find((a) => a.request.type === "sentient/mind/details").result.features = {quiet_days:7, totals:{working:1, problem:1}, other_ai:{}, features:[
    {id:"brief", name:"Briefings", status:"working", why:"", used_week:4, ai_week:0, page:"briefing"},
    {id:"rain", name:"Rain warnings", status:"problem", why:"no weather entity", used_week:0, ai_week:0, page:"rain"},
    {id:"disco", name:"Party mode", status:"off", why:"", used_week:0, ai_week:0, page:"party"}]};
  const {page, errors} = await openPage(browser, fixture, true, "en-GB");
  await page.evaluate(() => {
    window.__panel._st("mind").attributes.features = {on:3, working:1, problem:1};
    window.__panel._show("mind", true);
  });
  await page.waitForFunction(() => window.__panel._mindDetails);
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

test("the memory map clears its tooltip and ignores late results after privacy or data changes", async () => {
  const {page} = await openPage(browser, house(), true, "en-GB");
  try {
    await page.evaluate(() => window.__panel._show("mind", false));
    await page.waitForFunction(() => window.__panel._map);
    const result = await page.evaluate(async () => {
      const panel = window.__panel, tip = panel._$("mmapt");
      tip.hidden = false;
      tip.textContent = "Synthetic note";
      const pending = [], sets = [];
      const call = panel._hass.callWS.bind(panel._hass);
      panel._hass.callWS = (msg) => msg.type === "sentient/memories" ? new Promise((done) => pending.push(done)) : call(msg);
      const set = panel._map.set.bind(panel._map);
      panel._map.set = (items, kinds) => { sets.push(items.length); set(items, kinds); };
      panel._mapSig = null; panel._drawMap();
      panel._mapSig = null; panel._drawMap();
      pending[1]({items:[]});
      await new Promise((done) => setTimeout(done, 0));
      pending[0]({items:[{id:"old", category:"fact", text:"Old note"}]});
      await new Promise((done) => setTimeout(done, 0));
      const empty = panel._$("mmap").hidden;
      panel._hass = {...panel._hass, user:{is_admin:false}};
      panel._drawMap();
      return {empty, tip:tip.textContent, hidden:tip.hidden, repainted:sets.includes(1)};
    });
    assert.deepEqual(result, {empty:true, tip:"", hidden:true, repainted:false});
  } finally { await page.close(); }
});
