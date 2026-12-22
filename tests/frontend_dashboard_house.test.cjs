// The house view beside the Sentient Dashboard: off until it is switched on, one tap from the dashboard and back, in one piece
// until it is tapped, nothing over anything else, real devices behind what is touched, and a layout people draw themselves.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const root = resolve(__dirname, "../custom_components/sentient/frontend");
const fixture = `<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>html,body{margin:0;background:#000;--header-height:0px}</style>
<script>
window.calls = [];
window.subscribers = [];
window.loadCardHelpers = async () => ({createCardElement() {return document.createElement("div");}});
window.connectHome = (home, on, config = {}) => {
  window.settings = {persona:"Orbit", ...(on && {house:{plan:null}})};
  const connection = {subscribeEvents:async (fn) => {subscribers.push(fn); return () => {};}, subscribeMessage:async () => () => {}};
  const base = {...home, devices:{}, connection, user:{is_admin:true}, language:"en", locale:{language:"en", time_format:"24"},
    config:{unit_system:{temperature:"°C"}, time_zone:"Europe/London"}, hassUrl:(u) => u,
    callService:async (domain, service, data) => {calls.push([domain, service, data.entity_id]);},
    callWS:async (msg) => {
      if (msg.type === "sentient/dashboard") return {enabled:true, settings, group_revisions:{}, house_revision:"r1"};
      if (msg.type === "sentient/memories") return {items:[]};
      if (msg.type === "history/history_during_period") return {};
      if (msg.type === "sentient/dashboard/save_house") {
        window.saved = msg;
        settings.house = {plan:msg.plan};
        for (const notify of subscribers) notify();
        return {revision:"r2"};
      }
      throw Error("Unexpected command " + msg.type);
    }};
  const deck = document.createElement("sentient-dashboard-card");
  deck.setAttribute("panel", "");
  document.body.append(deck);
  deck.setConfig(config);
  deck.hass = base;
  window.card = deck;
};
window.edit = async () => (await import("/sentient_frontend/sentient-dashboard-editors.js")).openEditor(card._hass, "house", document.body);
window.inHouse = (selector) => card._house.el.shadowRoot.querySelector(selector);
</script>
<script type="module" src="/sentient_frontend/sentient-dashboard-card.js"></script>`;

const now = new Date().toISOString();
const entity = (id, state, attributes = {}) => [id, {entity_id:id, state, attributes, last_changed:now, last_updated:now}];
const light = (name) => ({friendly_name:name, supported_color_modes:["brightness"]});
const makeHome = () => ({
  states:Object.fromEntries([
    entity("light.cucina", "on", {...light("Cucina"), brightness:200}), entity("light.salotto", "off", light("Salotto")),
    entity("light.letto", "off", light("Letto")), entity("light.bagno", "off", light("Bagno")),
    entity("switch.kettle", "off", {friendly_name:"Kettle"}),
    entity("binary_sensor.back", "on", {friendly_name:"Back door", device_class:"door"}),
    entity("sensor.letto", "18.2", {friendly_name:"Letto", device_class:"temperature", unit_of_measurement:"°C"}),
  ]),
  entities:Object.fromEntries([["light.cucina", "cucina"], ["switch.kettle", "cucina"], ["binary_sensor.back", "cucina"], ["light.salotto", "salotto"],
    ["light.letto", "letto"], ["sensor.letto", "letto"], ["light.bagno", "bagno"]].map(([id, area_id]) => [id, {entity_id:id, area_id}])),
  areas:Object.fromEntries([["cucina", "Kitchen", "down"], ["salotto", "Living room", "down"], ["letto", "Bedroom", "up"], ["bagno", "Bathroom", "up"]]
    .map(([area_id, name, floor_id]) => [area_id, {area_id, name, floor_id}])),
  floors:{down:{floor_id:"down", name:"Downstairs", level:0}, up:{floor_id:"up", name:"Upstairs", level:1}},
});

test("a first layout comes from the home's own floors and areas, and a saved one is kept", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js")));
  const hass = makeHome(), ids = Object.keys(hass.states);
  const stock = plans.inventory(hass, {lights:ids.filter((id) => id.startsWith("light.")), devices:["switch.kettle"], contacts:["binary_sensor.back"]});
  const first = plans.firstPlan(hass, stock);
  assert.deepEqual(first.floors.map((floor) => floor.name), ["Downstairs", "Upstairs"]);
  for (const [name, floor] of [["Kitchen", 0], ["Living room", 0], ["Bedroom", 1], ["Bathroom", 1]]) {
    assert.equal(first.rooms.find((room) => room.name === name)?.f, floor, name);
  }
  const inside = first.rooms.filter((room) => !room.out && !room.of);
  for (const [i, a] of inside.entries()) for (const b of inside.slice(i + 1)) {
    const over = Math.min(a.r[2], b.r[2]) - Math.max(a.r[0], b.r[0]) > .01 && Math.min(a.r[3], b.r[3]) - Math.max(a.r[1], b.r[1]) > .01;
    assert(a.f !== b.f || !over, `${a.name} is drawn over ${b.name}`);
  }
  const mine = structuredClone(first);
  mine.rooms.find((room) => room.name === "Kitchen").name = "Galley";
  assert(plans.houseOf(hass, stock, mine).rooms.some((room) => room.name === "Galley"));
  assert(plans.firstPlan({...hass, areas:{}, floors:{}, entities:{}, states:{}}, plans.inventory({...hass, areas:{}, floors:{}, entities:{}, states:{}})).rooms.length > 0);
});

// A home with a floor called "Garden" between its two storeys, holding the garden and the front door.
const withGardenFloor = (name = "Garden") => {
  const hass = makeHome();
  hass.floors = {down:{...hass.floors.down}, out:{floor_id:"out", name, level:1}, up:{...hass.floors.up, level:2}};
  for (const [area_id, area] of [["yard", "Garden"], ["step", "Front door"]]) {
    hass.areas[area_id] = {area_id, name:area, floor_id:"out"};
    hass.states["light." + area_id] = {entity_id:"light." + area_id, state:"off", attributes:light(area)};
    hass.entities["light." + area_id] = {entity_id:"light." + area_id, area_id};
  }
  return hass;
};
const crossed = (rooms) => rooms.flatMap((a, i) => rooms.slice(i + 1).filter((b) => a.f === b.f
  && Math.min(a.r[2], b.r[2]) - Math.max(a.r[0], b.r[0]) > .01 && Math.min(a.r[3], b.r[3]) - Math.max(a.r[1], b.r[1]) > .01).map((b) => `${a.name} over ${b.name}`));

test("the garden is on the ground outside, never a storey of the house", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js")));
  const stockOf = (hass, outdoor) => plans.inventory(hass, {lights:Object.keys(hass.states).filter((id) => id.startsWith("light.")), outdoor});
  const check = (plan, why) => {
    assert.deepEqual(plan.floors.map((floor) => floor.name), ["Downstairs", "Upstairs"], why);
    for (const name of ["Garden", "Front door"]) {
      const place = plan.rooms.find((room) => room.name === name);
      assert(place.out && place.f === 0, `${why}: ${name} is outside on the ground`);
    }
    assert.equal(plan.rooms.find((room) => room.name === "Bedroom").f, 1, why);
    assert.deepEqual(crossed(plan.rooms), [], why);
    assert(plan.stairs.every((flight) => flight.f === 0), `${why}: no stairs from the garden`);
  };
  const named = withGardenFloor(), picked = withGardenFloor("Level B");
  check(plans.firstPlan(named, stockOf(named)), "a floor named for the garden");
  check(plans.firstPlan(picked, stockOf(picked, ["yard", "step"])), "areas picked as outside in Settings");

  // a layout saved while the garden was still drawn as a storey is put right too, with what stood in it
  const before = {
    floors:[{id:"f0", name:"Downstairs"}, {id:"f1", name:"Garden"}, {id:"f2", name:"Upstairs"}],
    rooms:[{id:"a", name:"Kitchen", f:0, r:[-4, -3, 4, 3], kind:"kitchen", area:"cucina"}, {id:"b", name:"Front door", f:1, r:[-2.8, -.6, 2.8, .6], kind:"none", area:"step", hub:1},
      {id:"c", name:"Garden", f:1, r:[-2.8, .6, 2.8, 3.5], kind:"garden", area:"yard", out:1}, {id:"d", name:"Bedroom", f:2, r:[-4, -3, 4, 3], kind:"bedroom", area:"letto"}],
    openings:[{id:"o", name:"Window", room:"d", side:"N", at:.5, w:1.3}], stairs:[{id:"s0", f:0, r:[-1, -1, 1, 0], up:"E"}, {id:"s1", f:1, r:[-1, -.4, 1, .4], up:"E"}],
    items:[{id:"i", name:"Shed", kind:"shed", f:1, r:[-2, 1, 0, 3]}], places:{},
  };
  const kept = structuredClone(before), home = plans.houseOf(named, stockOf(named, ["yard", "step"]), before);
  check(home, "a layout saved earlier");
  assert.deepEqual(before, kept, "the saved layout itself isn't changed");
  const yard = home.rooms.find((room) => room.id === "c").r, shed = home.items[0];
  assert.equal(yard[1], 3, "the garden starts at the back wall");
  assert.equal(home.rooms.find((room) => room.id === "b").r[3], -3, "the front door area ends at the front wall");
  assert(shed.f === 0 && shed.r[1] > yard[1] && shed.r[3] < yard[3], "the shed is still in the garden");

  assert.equal(plans.kindOf("Cameras"), "plain");
  assert.equal(plans.kindOf("Camera da letto"), "bedroom");

  // a roof garden and a balcony are where they say they are
  const roof = withGardenFloor("Roof garden");
  assert.deepEqual(plans.firstPlan(roof, stockOf(roof)).floors.map((floor) => floor.name), ["Downstairs", "Roof garden", "Upstairs"]);
  const balcony = structuredClone(before);
  balcony.rooms.push({id:"e", name:"Study", f:1, r:[-2.8, -3, 2.8, -.6], kind:"study"});
  assert.equal(plans.houseOf(named, stockOf(named, ["yard", "step"]), balcony).floors.length, 3, "a floor with a real room on it stays");
});

const types = {js:"text/javascript", json:"application/json", woff2:"font/woff2"};
async function withPage(size, run) {
  const asked = [];
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") {res.writeHead(200, {"content-type":"text/html"}).end(fixture); return;}
    const file = path.match(/^\/sentient_frontend\/((?:vendor\/|i18n\/(?:house\/)?)?[a-z0-9.-]+\.(js|json|woff2))$/i);
    asked.push(path);
    const body = file && await fs.readFile(join(root, file[1])).catch(() => null);
    if (!body) {res.writeHead(404).end(); return;}
    res.writeHead(200, {"content-type":types[file[2]]}).end(body);
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  let browser;
  try {
    browser = await chromium.launch({args:["--no-sandbox", "--disable-dev-shm-usage"],
      ...(process.env.SENTIENT_DASHBOARD_CHROMIUM && {executablePath:process.env.SENTIENT_DASHBOARD_CHROMIUM})});
    const page = await browser.newPage({viewport:size, reducedMotion:"reduce"});   // software drawing is slow; without the glides it is one picture per step
    page.setDefaultTimeout(40_000);   // the model is drawn in software here
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const open = async (on) => {
      await page.goto(`http://127.0.0.1:${server.address().port}/`);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      await page.evaluate(([home, on]) => connectHome(home, on), [makeHome(), on]);
      await page.waitForFunction(() => card._profile);
    };
    await run({page, open, asked});
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    server.close();
  }
}

const crossing = (parts) => {
  const names = Object.keys(parts), out = [];
  for (const [i, a] of names.entries()) for (const b of names.slice(i + 1)) {
    const [p, q] = [parts[a], parts[b]];
    if (p[0] < q[2] - 4 && q[0] < p[2] - 4 && p[1] < q[3] - 4 && q[1] < p[3] - 4) out.push(`${a} over ${b}`);
  }
  return out;
};
const drawn = (page) => page.evaluate(() => {
  const {parts, orb} = card._house.inspect(), all = {...parts, orb};
  for (const id of ["clock", "voice", "sky", "ask", "lens", "modes"]) {
    const node = inHouse("#" + id), box = node?.getBoundingClientRect();
    if (box?.width && box.height) all[id] = [box.left, box.top, box.right, box.bottom];
  }
  return all;
});

for (const size of [{width:1280, height:800}, {width:390, height:844}]) {
  test(`the house view is optional and one tap away (${size.width} wide)`, async () => withPage(size, async ({page, open, asked}) => {
    // off: no button, and not a byte of it loaded
    await open(false);
    assert.equal(await page.locator("[data-house]").isVisible(), false);
    assert(!asked.some((path) => path.includes("-house")), "nothing of the house view is fetched while it is off");

    // on: the dashboard stays what opens until someone switches
    await open(true);
    await page.locator("[data-house]").waitFor({state:"visible"});
    assert.equal(await page.evaluate(() => Boolean(card._house?.showing)), false);
    const nav = await page.evaluate(() => [...card._nav.querySelectorAll("button")].map((b) => b.getBoundingClientRect()).map((r) => [r.left, r.right, r.height]));
    assert.equal(nav.length, 6);
    assert(nav.every(([left, right, height], i) => left >= 0 && right <= size.width && (!i || left >= nav[i - 1][1]) && (size.width > 600 || height >= 44)), JSON.stringify(nav));
    await page.locator("[data-house]").click();
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && card._house.inspect().settled);

    // in one piece, clear of the orb and the text; a tap opens it into its floors, which stay clear of each other
    assert.equal(await page.evaluate(() => card._house.inspect().shut), true);
    assert.deepEqual(crossing(await drawn(page)), []);
    const [x0, y0, x1, y1] = (await page.evaluate(() => card._house.inspect())).parts.house;
    await page.mouse.click((x0 + x1) / 2, (y0 + y1) / 2);
    await page.waitForFunction(() => {const now = card._house.inspect(); return !now.shut && now.cut === 0 && now.settled;});
    assert.deepEqual(Object.keys(await page.evaluate(() => card._house.inspect().parts)), ["floor0", "floor1"]);
    assert.deepEqual(crossing(await drawn(page)), []);

    // a tap on a room lights it, and only it (beside its name, which opens the room instead)
    const [x, y] = await page.evaluate(() => {
      const box = [...card._house.el.shadowRoot.querySelectorAll(".tag.room")].find((tag) => tag.textContent.startsWith("Bathroom")).getBoundingClientRect();
      return [box.left + box.width / 2, box.top - 14];
    });
    await page.mouse.click(x, y);
    await page.waitForFunction(() => calls.length);
    assert.deepEqual(await page.evaluate(() => calls), [["light", "turn_on", "light.bagno"]]);

    // back to the dashboard, with its own orb back where it was; the screen remembers which it showed
    await page.evaluate(() => inHouse("[data-leave]").click());
    await page.waitForFunction(() => !card._house.showing && card._stage.contains(card._canvas));
    assert.equal(await page.evaluate(() => localStorage.getItem("sentient-dashboard-view")), "dashboard");
    await page.locator("[data-house]").click();
    await open(true);
    await page.waitForFunction(() => card._house?.showing);

    // switched off in Settings while it is on the screen: gone at once, the dashboard is back
    await page.evaluate(() => {delete settings.house; for (const notify of subscribers) notify();});
    await page.waitForFunction(() => !card._house && card._stage.contains(card._canvas));
    assert.equal(await page.locator("[data-house]").isVisible(), false);
  }));

  test(`the layout is drawn in the editor and saved only when asked (${size.width} wide)`, async () => withPage(size, async ({page, open}) => {
    await open(true);
    await page.evaluate(() => {edit();});
    const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
    await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
    assert.equal(await editor.locator("[data-e=save]").isDisabled(), true);
    const before = await peek(), board = await editor.locator("svg.board").boundingBox();
    const kitchen = before.P.rooms.find((room) => room.name === "Kitchen");
    const at = (x, z) => [board.x + before.ox + x * before.s, board.y + before.oy + z * before.s];
    const middle = at((kitchen.r[0] + kitchen.r[2]) / 2, (kitchen.r[1] + kitchen.r[3]) / 2);
    await page.mouse.click(...middle);
    await page.mouse.move(...middle);
    await page.mouse.down();
    await page.mouse.move(middle[0] - 30, middle[1], {steps:4});
    await page.mouse.move(middle[0] - 60, middle[1], {steps:4});
    await page.mouse.up();
    const moved = (await peek()).P.rooms.find((room) => room.id === kitchen.id);
    assert(moved.r[0] < kitchen.r[0], "the room went where it was dragged");
    assert.equal(await page.evaluate(() => window.saved), undefined);
    await editor.locator("[data-e=save]").click();
    await page.waitForFunction(() => window.saved && !document.querySelector(".house-editor"));
    const saved = await page.evaluate(() => window.saved);
    assert.equal(saved.revision, "r1");
    assert.deepEqual(saved.plan.rooms.find((room) => room.id === kitchen.id).r.map((v) => v.toFixed(2)), moved.r.map((v) => v.toFixed(2)));
  }));
}

test("the house alone on someone's own dashboard: its own way back, and Settings still decides", async () => withPage({width:1280, height:800}, async ({page, open, asked}) => {
  await open(false);   // the page, then the card again as another dashboard would hold it
  const only = (on, back) => page.evaluate(([home, on, back]) => {
    card.remove(); subscribers.length = 0;
    history.replaceState(null, "", "/wall/house#cameras");   // a page name in the address opens nothing but the house here
    localStorage.setItem("sentient-dashboard-view", "dashboard");
    window.moves = [];
    window.onlocation ??= addEventListener("location-changed", () => moves.push(location.pathname)) || true;
    connectHome(home, on, {view:"house", back});
  }, [makeHome(), on, back]);

  // switched off: it says so, shows no dashboard in its place and loads nothing of the house
  await only(false, "/wall/home");
  await page.waitForFunction(() => card._status.textContent.startsWith("Switch on House view"));
  assert.equal(await page.locator(".config-status").isVisible(), true);
  assert.equal(await page.locator(".core").isVisible(), false);
  assert(!asked.some((path) => path.includes("-house")));

  // switched on in Settings while it is on the screen
  await page.evaluate(() => {settings.house = {plan:null}; for (const notify of subscribers) notify();});
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  assert.equal(await page.locator(".config-status").isVisible(), false);

  // its Dashboard button goes to the page asked for, and what the other dashboard remembers is left alone
  await page.evaluate(() => inHouse("[data-leave]").click());
  assert.deepEqual(await page.evaluate(() => moves), ["/wall/home"]);
  assert.equal(await page.evaluate(() => localStorage.getItem("sentient-dashboard-view")), "dashboard");

  // never to another site
  await only(true, "//example.com/");
  await page.waitForFunction(() => card._house?.showing);
  await page.evaluate(() => {window.history.back = () => moves.push("back"); inHouse("[data-leave]").click();});
  assert.deepEqual(await page.evaluate(() => moves), ["back"]);
}));

test("a slow screen gets fewer pixels only when that makes it smoother, and the orb its own sharpness back", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  const run = async (slowAbove) => {
    await open(true);
    await page.evaluate((slowAbove) => {
      const next = window.requestAnimationFrame.bind(window);
      let at = 0, seen = 0;
      window.requestAnimationFrame = (draw) => next((now) => {   // the clock of a screen that is slow while it draws more than this
        if (now !== seen) { seen = now; at += (card._house?.el.shadowRoot.getElementById("house").width || 0) > slowAbove ? 40 : 17; }
        draw(at);
      });
      window.widths = [];
      setInterval(() => {const {width} = card._house?.el.shadowRoot.getElementById("house") || {}; if (width && widths.at(-1) !== width) widths.push(width);}, 5);
    }, slowAbove);
    await page.locator("[data-house]").click();
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  };

  await run(1100);
  await page.waitForFunction(() => card._house.inspect().density === .85);
  const {density, orbDensity} = await page.evaluate(() => card._house.inspect()), own = await page.evaluate(() => card._holo.pr);
  assert.equal(density, .85);
  assert(orbDensity < own, `the orb is drawn at the size it is seen (${orbDensity})`);
  await page.evaluate(() => inHouse("[data-leave]").click());
  await page.waitForFunction(() => !card._house.showing);
  assert.equal(await page.evaluate(() => card._holo.r.getPixelRatio()), own);

  // slow whatever it draws: sharp again, and it stays so
  await run(0);
  await page.waitForFunction(() => widths.length >= 3);
  assert.deepEqual(await page.evaluate(() => widths.filter((w) => w !== 300).slice(-3)), [1280, 1088, 1280]);
}));
