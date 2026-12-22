// The Sentient dashboard's pop-ups follow the command centre: Security has its radar and perimeter, Climate its thermal
// map, Lights and Devices their switch tiles, Outside its readings and bins, Sentient its status. Tiles switch only what the
// dashboard shows, a held tile opens its details, a tap outside closes the pop-up, and a pop-up scrolls under a finger and
// is not redrawn while one is on it.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium} = require("playwright");
const {fixture} = require("./fixtures/dashboard_home.cjs");

const root = resolve(__dirname, "../custom_components/sentient/frontend");

async function open() {
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") {res.writeHead(200, {"content-type":"text/html"}).end(fixture); return;}
    const file = path.match(/^\/sentient_frontend\/(sentient-(?:dashboard-(?:card|holo|groups|tiles|panes|pages|popups|editors)|i18n)\.js|vendor\/three-r170\.js|i18n\/(?:house\/)?[a-z-]+\.json)$/)?.[1];
    if (!file) {res.writeHead(404).end(); return;}
    try {res.writeHead(200, {"content-type":file.endsWith(".json") ? "application/json" : "text/javascript"}).end(await fs.readFile(join(root, file)));}
    catch {res.end();}
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  const browser = await chromium.launch(process.env.SENTIENT_DASHBOARD_CHROMIUM ? {
    executablePath:process.env.SENTIENT_DASHBOARD_CHROMIUM,
    args:["--no-sandbox","--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"],
  } : {args:["--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"]});
  const context = await browser.newContext({viewport:{width:1280, height:768}, hasTouch:true});
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://127.0.0.1:${server.address().port}`);
  await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
  await page.evaluate(() => connectHome());
  await page.waitForFunction(() => card._profile && card.shadowRoot.querySelector(".rail .per"));
  const close = async () => {await browser.close(); server.close();};
  return {page, context, errors, close};
}
// open a pop-up and wait for its layout (the module loads on first use)
const show = async (page, key, selector) => {
  await page.evaluate((k) => card._setDrawer(k), key);
  await page.waitForFunction((s) => card.shadowRoot.querySelector(".details " + s), selector);
};
const texts = (page, selector) => page.evaluate((s) => [...card.shadowRoot.querySelectorAll(s)].map((el) => { const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), t = []; while (w.nextNode()) t.push(w.currentNode.textContent); return t.join(" ").replace(/\s+/g, " ").trim(); }), selector);
const calls = (page) => page.evaluate(() => calls.map(([d, s, x]) => [d, s, x]));

test("each pop-up has the command centre's layout", async () => {
  const {page, errors, close} = await open();
  try {
    // Security: radar, big alarm state, keypad, perimeter rows with how long ago, and who is open
    await show(page, "security", ".pp-radar");
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelector(".drawer h2").textContent), "Security");
    assert.match(await page.evaluate(() => card.shadowRoot.querySelector(".pp-big").textContent), /ARMED HOME/);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelector('.pp-btn[data-entity="alarm_control_panel.home"]')?.textContent.trim()), "Arm / disarm keypad");
    const perimeter = await texts(page, ".pp-li");
    assert.equal(perimeter.length, 6);
    assert.match(perimeter[0], /^Front Door\s*Open · 40m$/);
    assert.match(perimeter[1], /^Back Door\s*Closed · 40m$/);
    assert.deepEqual(await page.evaluate(() => [...card.shadowRoot.querySelectorAll(".pp-li.a")].map((el) => el.dataset.entity)), ["binary_sensor.front_door", "binary_sensor.bed_window"]);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelectorAll(".pp-radar .rd").length), 6);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelectorAll(".pp-radar .rd.o").length), 2);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelectorAll(".pp-radar .rd.x").length), 1, "the garage door is offline");

    // Climate: both thermostats, the set-point, a bar for every room and the thermostat tiles
    await show(page, "climate", ".pp-hero");
    assert.match(await page.evaluate(() => card.shadowRoot.querySelector(".pp-hero").textContent), /20\.1/);
    assert.equal((await texts(page, ".pp-tr")).length, 5);
    assert.match((await texts(page, ".pp-tr"))[0], /^LIVING\s*48% RH\s*20\.1°$/);
    assert.deepEqual(await texts(page, ".pp-tiles.c2 .pp-tl b"), ["Living Room", "Bedroom"]);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelectorAll(".pp-tk").length), 5, "each bar shows the set-point");

    // Outside: the big reading, the rest of the readings and the bins
    await show(page, "weather", ".pp-tiles");
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelector(".drawer h2").textContent), "Outside");
    assert.match(await page.evaluate(() => card.shadowRoot.querySelector(".pp-big").textContent), /9\.4/);
    assert.deepEqual(await texts(page, ".pp-tl.static"), ["Humidity 81%", "Wind 14 SW", "Pressure 1011", "Dew point —", "Cloud 62%", "UV 1"]);
    assert.equal((await texts(page, ".pp-li")).length, 2);
    assert.match((await texts(page, ".pp-li"))[0], /refuse\s*Tomorrow/);

    // Sentient: how it is, and the House health issue
    await show(page, "ai", ".pp-tl.static");
    assert.deepEqual(await texts(page, ".pp-tl.static b"), ["Speaking", "Hearing", "Cameras", "Heating"]);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelectorAll(".pp-tl.static.wa").length), 1);
    assert.match(await page.evaluate(() => card.shadowRoot.querySelector(".pp-li.a").textContent), /Garden camera is offline/);
    await page.evaluate(() => {
      const id = card._profile.sensors.health, hass = card._hass;
      card.hass = {...hass, states:{...hass.states, [id]:{...hass.states[id], attributes:{issues:[{kind:"battery", name:"Loft sensor", level:7}]}}}};
    });
    await page.waitForFunction(() => /Loft sensor\s*7%/.test(card.shadowRoot.querySelector(".pp-li.a")?.textContent || ""));

    // Vision keeps its live pictures, and gets the Grid button
    await page.evaluate(() => card._setDrawer("cameras"));
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelector(".drawer-grid").hidden), false);
    await page.evaluate(() => card._setDrawer("lights"));
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelector(".drawer-grid").hidden), true);
    assert.deepEqual(errors, []);
  } finally { await close(); }
});

test("Lights and Devices switch their tiles, and all off turns off only what is on", async () => {
  const {page, close} = await open();
  try {
    await page.evaluate(() => {
      const light = (id, name, state, extra = {}) => ({entity_id:id, state, attributes:{friendly_name:name, ...extra}, last_changed:new Date().toISOString()});
      card.hass = {...card._hass, entities:{...card._hass.entities}, states:{...card._hass.states,
        "light.b":light("light.b", "Hall", "on", {brightness:128}), "light.c":light("light.c", "Landing", "off"),
        "fan.f":light("fan.f", "Fan", "on"), "lock.l":light("lock.l", "Front lock", "locked"), "switch.q":light("switch.q", "Heater plug", "off")}};
    });
    await show(page, "lights", ".pp-tl");
    assert.deepEqual(await texts(page, ".pp-tl"), ["Lamp On", "Hall 50%", "Landing OFF"]);
    assert.equal(await page.evaluate(() => card.shadowRoot.querySelectorAll(".pp-tl.on").length), 2);
    assert.deepEqual(await texts(page, ".pp-hint"), ["Tap to switch on or off · press and hold for more"]);

    // a tap switches that one thing
    await page.evaluate(() => { calls.length = 0; card.shadowRoot.querySelector('[data-toggle="light.c"]').click(); });
    assert.deepEqual(await calls(page), [["homeassistant", "toggle", {entity_id:"light.c"}]]);

    // all off: the lights that are on, in one call, and none that are off
    await page.evaluate(() => { calls.length = 0; card.shadowRoot.querySelector('[data-all-off="lights"]').click(); });
    assert.deepEqual(await calls(page), [["light", "turn_off", {entity_id:["light.a", "light.b"]}]]);

    await show(page, "devices", ".pp-tl");
    assert.deepEqual(await texts(page, ".pp-tl b"), ["Plug", "Heater plug", "Fan"]);
    await page.evaluate(() => { calls.length = 0; card.shadowRoot.querySelector('[data-all-off="devices"]').click(); });
    assert.deepEqual(await calls(page), [["switch", "turn_off", {entity_id:["switch.p"]}], ["fan", "turn_off", {entity_id:["fan.f"]}]]);

    // a tile cannot be turned into another service or onto something the dashboard does not show
    await page.evaluate(() => {
      calls.length = 0;
      const tile = card.shadowRoot.querySelector('[data-toggle="switch.q"]');
      tile.dataset.toggle = "lock.l"; tile.click();                 // a lock has no toggle
      tile.dataset.toggle = "script.anything"; tile.click();       // not a kind of thing a tile switches
      tile.dataset.toggle = "light.not_shown"; tile.click();       // not on the dashboard
      const all = card.shadowRoot.querySelector("[data-all-off]");
      all.dataset.allOff = "kitchen"; all.click();
      all.dataset.allOff = "security"; all.click();
    });
    assert.deepEqual(await calls(page), []);
  } finally { await close(); }
});

test("press and hold opens the details, a moving finger does not, and a tap outside closes", async () => {
  const {page, close} = await open();
  try {
    await show(page, "lights", ".pp-tl");
    // Use the browser clock so rendering load cannot decide whether a hold completed.
    const now = Date.now();
    await page.clock.install({time: now});
    await page.clock.pauseAt(now + 60_000);
    await page.evaluate(() => {
      window.infos = []; card.addEventListener("hass-more-info", (e) => infos.push(e.detail.entityId));
      calls.length = 0;
      const tile = card.shadowRoot.querySelector('[data-toggle="light.a"]');
      const press = (type, x, y) => tile.dispatchEvent(new PointerEvent(type, {bubbles:true, composed:true, isPrimary:true, clientX:x, clientY:y}));
      window.press = press; window.tile = tile;
      press("pointerdown", 10, 10);
    });
    await page.clock.fastForward(549);
    assert.deepEqual(await page.evaluate(() => infos), [], "details stay closed before the hold threshold");
    await page.clock.fastForward(1);
    assert.deepEqual(await page.evaluate(() => infos), ["light.a"], "a completed hold opens the details");
    // the click that follows a long press does not also switch the light
    await page.evaluate(() => { press("pointerup", 10, 10); tile.click(); });
    assert.deepEqual(await page.evaluate(() => infos), ["light.a"]);
    assert.deepEqual(await calls(page), []);
    // a finger that moves is a scroll, not a hold
    await page.evaluate(() => { infos.length = 0; press("pointerdown", 10, 10); press("pointermove", 10, 60); });
    await page.clock.fastForward(700);
    await page.evaluate(() => press("pointerup", 10, 60));
    assert.deepEqual(await page.evaluate(() => infos), []);
    // a tap on the dim area round the pop-up closes it; a tap inside does not
    await page.evaluate(() => card.shadowRoot.querySelector(".drawer header").click());
    assert.equal(await page.evaluate(() => card._open), "lights");
    await page.evaluate(() => card.shadowRoot.querySelector(".stage").click());
    assert.equal(await page.evaluate(() => card._open), "");
    // and the round close button
    await page.clock.resume();
    await show(page, "security", ".pp-radar");
    await page.evaluate(() => card.shadowRoot.querySelector(".drawer-close").click());
    assert.equal(await page.evaluate(() => card._open), "");
  } finally { await close(); }
});

test("a pop-up taller than the screen scrolls by touch and is not redrawn under a finger", async () => {
  const {page, context, errors, close} = await open();
  try {
    // forty lights: far more than fit
    await page.evaluate(() => {
      const states = {...card._hass.states};
      for (let i = 0; i < 40; i++) states[`light.many_${i}`] = {entity_id:`light.many_${i}`, state:i % 2 ? "on" : "off", attributes:{friendly_name:`Light ${i}`}, last_changed:new Date().toISOString()};
      card.hass = {...card._hass, entities:{...card._hass.entities}, states};
    });
    await show(page, "lights", ".pp-tl");
    const metrics = () => page.evaluate(() => {
      const el = card._details, box = el.getBoundingClientRect();
      return {scroll:el.scrollTop, height:el.scrollHeight, client:el.clientHeight, x:box.x + box.width / 2, y:box.y + box.height * .7, overflow:getComputedStyle(el).overflowY, touchAction:getComputedStyle(el).touchAction};
    });
    const start = await metrics();
    assert.ok(start.height > start.client * 2, "there is more than a screen of lights");
    assert.equal(start.overflow, "auto");
    assert.equal(start.touchAction, "pan-y");
    const cdp = await context.newCDPSession(page);
    const touch = (type, y) => cdp.send("Input.dispatchTouchEvent", {type, touchPoints:type === "touchEnd" ? [] : [{x:start.x, y, id:1}]});

    await touch("touchStart", start.y);
    for (let y = start.y; y >= start.y - 150; y -= 10) { await touch("touchMove", y); await page.waitForTimeout(40); }
    // while the finger is down a change in the house must not rebuild the list under it
    const before = await page.evaluate(() => { window.firstTile = card._details.querySelector(".pp-tl"); return card._details.scrollTop; });
    assert.ok(before > 60, `the list moved with the finger: ${before}`);
    await page.evaluate(() => {
      const light = card._hass.states["light.a"];
      card.hass = {...card._hass, states:{...card._hass.states, "light.a":{...light, state:"off"}}};
    });
    // the change is drawn on the next frame, which is held back while the finger is down (a slow machine takes longer)
    await page.waitForFunction(() => card._drawerStale === true, null, {timeout:5000});
    assert.equal(await page.evaluate(() => card._details.querySelector(".pp-tl") === firstTile), true, "the tile under the finger is still there");
    await touch("touchEnd");
    // once the finger is up (and a fling has had its moment) the list catches up with the house, where it was
    await page.waitForFunction(() => card._details.querySelector(".pp-tl") !== firstTile, null, {timeout:3000});
    const after = await metrics();
    assert.ok(Math.abs(after.scroll - before) < 40, `scroll position kept: ${before} -> ${after.scroll}`);
    assert.equal(await page.evaluate(() => card._details.querySelector('[data-toggle="light.a"]').classList.contains("on")), false);
    assert.deepEqual(errors, []);
  } finally { await close(); }
});
