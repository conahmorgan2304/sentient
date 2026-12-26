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
window.shaders = [];
for (const kind of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) if (kind) {
  const real = kind.prototype.shaderSource;
  kind.prototype.shaderSource = function (shader, source) { shaders.push(source); return real.call(this, shader, source); };
}
window.loadCardHelpers = async () => ({createCardElement() {return document.createElement("div");}});
window.connectHome = (home, on, config = {}, occupancy = false) => {
  window.settings = {persona:"Orbit", ...(on && {house:{plan:null, ...(occupancy && {occupancy:true})}})};
  window.evidenceRequests = [];
  const connection = {subscribeEvents:async (fn) => {subscribers.push(fn); return () => {};}, subscribeMessage:async () => () => {}};
  const base = {...home, devices:{}, connection, user:{is_admin:true}, language:"en", locale:{language:"en", time_format:"24"},
    config:{unit_system:{temperature:"°C"}, time_zone:"Europe/London"}, hassUrl:(u) => u,
    callService:async (domain, service, data) => {calls.push([domain, service, data.entity_id]);},
    callWS:async (msg) => {
      if (msg.type === "sentient/dashboard") return {enabled:true, settings, group_revisions:{}, house_revision:"r1"};
      if (msg.type === "sentient/memories") return {items:[]};
      if (msg.type === "sentient/house/occupancy" && occupancy) {
        evidenceRequests.push(msg.area);
        if (msg.area === "cucina") return {rooms:[{confidence:"corroborated", fresh_sources:2, permitted_sources:2,
          sources:[{kind:"motion", status:"positive", age_seconds:1}]}]};
        return {rooms:[{confidence:"unknown", fresh_sources:0, permitted_sources:0, sources:[]}]};
      }
      if (msg.type === "history/history_during_period") return structuredClone(window.recorded || {});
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

test("furniture: every kind can be drawn any way round, and a room is furnished until somebody arranges it", async () => {
  const kit = await import(pathToFileURL(join(root, "sentient-dashboard-house-furniture.js")));
  for (const [kind, [name, w, d]] of Object.entries(kit.FURNITURE)) {
    const piece = {kind, r:[1, 2, 1 + w, 2 + d], turn:0};
    for (let i = 0; i < 8; i++) {
      const blocks = kit.blocksOf(piece);
      assert(name && blocks.length && blocks.every((b) => b[3] > b[0] && b[4] > b[1] && b[5] > b[2] && b[1] >= 0), `${kind} turned ${i}`);
      assert.equal(Boolean(blocks[0].about), i % 2 === 1);
      assert(blocks.every((b) => b[0] > piece.r[0] - .06 && b[3] < piece.r[2] + .06 && b[2] > piece.r[1] - .06 && b[5] < piece.r[3] + .06), `${kind} turned ${i} stays on its floor`);
      kit.turned(piece);
    }
    assert.deepEqual([piece.turn, ...piece.r.map((v) => +v.toFixed(2))], [0, ...[1, 2, 1 + w, 2 + d].map((v) => +v.toFixed(2))], `${kind} is back where it was after a full turn`);
  }
  // an unturned piece has its back to the front of the house, and a quarter takes it clockwise
  const back = (turn) => kit.blocksOf({kind:"chair", r:[0, 0, 1, 1], turn}).sort((a, b) => b[4] - a[4])[0];
  assert.deepEqual([0, 2, 4, 6].map((turn) => { const [a, , b, c, , d] = back(turn); return b < .1 && d < .1 ? "N" : a > .9 ? "E" : b > .9 ? "S" : c < .1 ? "W" : "?"; }), ["N", "E", "S", "W"]);

  for (const kind of ["kitchen", "dining", "living", "bedroom", "kids", "bath", "study", "plain"]) for (const r of [[0, 0, 4, 3.4], [0, 0, .7, .7], [-2, 1, 0, 6]]) for (let turn = 0; turn < 4; turn++) {
    const pieces = kit.usual({id:"q", f:1, kind, r, turn});
    if (r[2] === 4) assert(pieces.length, kind);
    assert(pieces.every((q) => q.f === 1 && q.r[0] > r[0] - .02 && q.r[1] > r[1] - .02 && q.r[2] < r[2] + .02 && q.r[3] < r[3] + .02), `${kind} stays in its room`);
    assert.deepEqual(kit.usual({id:"q", f:1, kind, r, turn, own:1}), []);
  }
});

test("things stay where they were put, in a room next door too, until they change area", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js"))), hass = makeHome();
  hass.states["light.all"] = {entity_id:"light.all", state:"on", attributes:{...light("All lights"), entity_id:["light.cucina", "light.letto"]}};
  hass.states["light.pair"] = {entity_id:"light.pair", state:"on", attributes:{...light("Pair"), entity_id:["light.cucina"]}};
  for (const id of ["switch.hush", "media_player.speaker"]) {
    hass.states[id] = {entity_id:id, state:"on", attributes:{friendly_name:"Do not disturb"}};
    hass.entities[id] = {entity_id:id, area_id:"cucina", device_id:"speaker"};
  }
  const stock = plans.inventory(hass, {lights:Object.keys(hass.states).filter((id) => id.startsWith("light.")), devices:["switch.kettle", "switch.hush"]});
  assert.deepEqual(stock.lamps.map((row) => row.id).sort(), ["light.bagno", "light.cucina", "light.letto", "light.pair", "light.salotto"], "a group over several rooms isn't a lamp in one of them");
  const plan = plans.firstPlan(hass, stock), kitchen = plan.rooms.find((room) => room.name === "Kitchen");
  plan.rooms.push({id:"dining", name:"Dining room", f:0, r:[20, 0, 23, 3], kind:"dining"});
  const living = plan.rooms.find((room) => room.name === "Living room"), where = (places, id) => plans.houseOf(hass, stock, {...plan, places}).things.find((row) => row.id === id)?.room;
  assert.equal(where({}, "switch.kettle"), kitchen.id);
  assert.equal(where({"switch.kettle":{room:"dining", p:[.5, .5]}}, "switch.kettle"), "dining");
  assert.equal(where({"switch.kettle":{room:living.id, p:[.5, .5], area:"cucina"}}, "switch.kettle"), living.id);
  assert.equal(where({"switch.kettle":{room:living.id, p:[.5, .5], area:"letto"}}, "switch.kettle"), kitchen.id, "it has moved to another area since");
  assert.equal(where({"switch.kettle":{room:living.id, p:[.5, .5]}}, "switch.kettle"), kitchen.id, "a place saved before areas were kept");
  assert.equal(where({}, "switch.hush"), undefined, "a speaker's own setting isn't a thing in the room");
  assert.equal(where({"switch.hush":{room:kitchen.id, p:[.5, .5]}}, "switch.hush"), kitchen.id);
});

test("a camera is on the house only where it was put, and sees as far as the walls let it", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js"))), hass = makeHome();
  for (const id of ["camera.yard", "camera.spare"]) hass.states[id] = {entity_id:id, state:"idle", attributes:{friendly_name:id}};
  const stock = plans.inventory(hass, {cameras:["camera.yard", "camera.spare"]});
  const plan = {floors:[{id:"f", name:"Ground"}], rooms:[{id:"room", name:"Room", f:0, r:[0, 0, 4, 4], kind:"plain"}, {id:"lawn", name:"Lawn", f:0, r:[0, 4, 4, 14], kind:"garden", out:1}], openings:[], stairs:[],
    items:[{id:"hut", name:"Hut", kind:"shed", f:0, r:[0, 8, 2, 10]}, {id:"net", name:"Net", kind:"round", f:0, r:[2, 8, 4, 10]}]};
  assert.deepEqual(plans.houseOf(hass, stock, plan).cameras, [], "nobody has said where they are");
  const home = plans.houseOf(hass, stock, {...plan, places:{"camera.yard":{room:"lawn", p:[.5, 0], aim:180, h:2, wide:90, far:6}}});
  assert.deepEqual(home.cameras.map((camera) => [camera.id, camera.room, camera.aim, camera.far]), [["camera.yard", "lawn", 180, 6]]);
  const far = (camera) => { const {x, z, edge} = plans.sightOf(home, camera); return edge.map((p) => Math.hypot(p[0] - x, p[1] - z)); };
  assert(far(home.cameras[0]).every((v) => Math.abs(v - 6) < 1e-6), "nothing in its way");
  const indoors = {...home.cameras[0], room:"room", p:[.5, .5]}, seen = far({...indoors, wide:20});
  assert(Math.max(...seen) < 2.1, `the wall stops it: ${seen}`);
  assert(Math.min(...far({...indoors, h:4, wide:20})) > 5.9, "one fixed higher than the wall looks over it");
  assert.equal(plans.hostOf(home, "hut").kind, "shed");
  assert.equal(plans.hostOf(home, "net"), undefined, "a trampoline has no door");
  assert.deepEqual([plans.isLow(home.rooms[0]), plans.isLow(home.rooms[1]), plans.isLow(home.items[0])], [false, true, true]);
  assert.deepEqual([plans.inFront(home, home.rooms[1]), plans.inFront(home, {f:0, r:[0, -4, 4, 0]})], [false, true]);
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
    const open = async (on, occupancy = false) => {
      await page.goto(`http://127.0.0.1:${server.address().port}/`);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      await page.evaluate(([home, on, occupancy]) => connectHome(home, on, {}, occupancy), [makeHome(), on, occupancy]);
      await page.waitForFunction(() => card._profile);
    };
    await run({page, open, asked});
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    server.close();
  }
}

test("an open window finds its own sensor, and nothing is guessed", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js")));
  const pair = (openings, contacts) => {
    const home = {rooms:[{id:"k", area:"kitchen"}, {id:"d", of:"k"}, {id:"b", area:"bed"}, {id:"y", area:"yard", out:1}], openings:openings.map(([name, room, more]) => ({name, room, side:"N", at:.5, w:1, ...more}))};
    plans.pairContacts(home, contacts.map(([id, name, area, kind = ""]) => ({id, name, area, door:kind === "door", window:kind === "window"})));
    return home.openings.map((opening) => opening.sensor || "");
  };
  assert.deepEqual(pair([["Bedroom window", "b"], ["Dining window", "d"]], [["s.1", "bed window", "bed"], ["s.2", "Kitchen window", "kitchen"]]), ["s.1", "s.2"], "its own room's, also from the other half of an open-plan room");
  assert.deepEqual(pair([["Kitchen window", "k"], ["Dining window", "d"]], [["s.1", "Dining window", "kitchen"], ["s.2", "Kitchen window", "kitchen"]]), ["s.2", "s.1"], "two in one room go by name");
  assert.deepEqual(pair([["Left", "k"], ["Right", "k"]], [["s.1", "Window sensor", "kitchen", "window"]]), ["", ""], "two that would do equally well are left alone");
  assert.deepEqual(pair([["Kitchen window", "k"]], [["s.1", "Fridge", "kitchen"]]), [""], "a fridge isn't a window");
  assert.deepEqual(pair([["Kitchen window", "k"]], [["s.1", "Frigo", "kitchen"]]), [""], "nor is something that shares no word with it");
  assert.deepEqual(pair([["Window", "k"]], [["s.1", "Fenster", "kitchen", "window"]]), ["s.1"], "unless Home Assistant says it is a window");
  assert.deepEqual(pair([["Window", "b", {unwired:1}], ["Window", "k", {sensor:"s.9"}]], [["s.1", "Window", "bed"], ["s.2", "Window", "kitchen"]]), ["", "s.9"], "told to have none, or given one by hand");
  assert.deepEqual(pair([["Back door", "k", {door:1}], ["Cupboard", "b", {door:1}]], [["s.1", "Back door", "kitchen", "door"], ["s.2", "Wardrobe", "bed", "door"]]), ["s.1", ""], "a door needs nearly the same name");
  const home = {rooms:[{id:"k", area:"kitchen"}], openings:[{name:"Window", room:"k", sensor:"s.1", auto:1}]};
  plans.pairContacts(home, []);
  assert.deepEqual(home.openings, [{name:"Window", room:"k"}], "worked out again each time");
});

test("what is hidden isn't in the house, and a gate is a gate where it is picked", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js")));
  const hass = makeHome(), stock = plans.inventory(hass, {lights:["light.cucina", "light.salotto"], devices:["switch.kettle"], contacts:["binary_sensor.back"]});
  const plan = plans.firstPlan(hass, stock), before = structuredClone(plan);
  const seen = (home) => [...home.lamps, ...home.looseLamps, ...home.things, ...home.looseThings].map((row) => row.id).sort();
  assert.deepEqual(seen(plans.houseOf(hass, stock, plan)), ["light.cucina", "light.salotto", "switch.kettle"]);
  assert.deepEqual(seen(plans.houseOf(hass, stock, {...plan, hidden:["switch.kettle", "light.cucina"]})), ["light.salotto"]);
  assert.deepEqual(plan, before, "the saved layout itself isn't changed");
  const yard = {out:1}, room = {}, door = {door:1};
  assert.deepEqual([[door, yard], [door, room], [{...door, gate:1}, room], [{...door, gate:0}, yard], [{gate:1}, room]].map(([opening, host]) => plans.isGate(opening, host)), [true, false, true, false, false]);
});

test("every piece of furniture has parts of its own, inside its own space", async () => {
  const kit = await import(pathToFileURL(join(root, "sentient-dashboard-house-furniture.js")));
  const looks = new Map();
  for (const [kind, [, w, d]] of Object.entries(kit.FURNITURE)) {
    const blocks = kit.blocksOf({kind, r:[0, 0, w, d], turn:0});
    assert(blocks.length >= 3, `${kind} is more than a box`);
    for (const [a, low, b, c, high, e] of blocks) {
      assert([a, low, b, c, high, e].every(Number.isFinite), kind);
      assert(a >= -.08 && b >= -.08 && c <= w + .08 && e <= d + .08 && low >= -.001 && high > low, `${kind} keeps to its place: ${[a, low, b, c, high, e]}`);
    }
    assert(blocks.every((block) => kit.STUFF[block[7] || 0]), `${kind} is made of something`);
    const look = JSON.stringify(blocks.map((block) => [...block].map((v) => Math.round(v * 50))));
    assert(!looks.has(look), `${kind} looks like ${looks.get(look)}`);
    looks.set(look, kind);
  }
});

test("the opt-in room evidence follows focus and is cleared when access is withdrawn", async () => withPage(
  {width:1280, height:820}, async ({page, open}) => {
    await open(true, true);
    await page.locator("[data-house]").click();
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && card._house.inspect().settled);
    const [x0, y0, x1, y1] = (await page.evaluate(() => card._house.inspect())).parts.house;
    await page.mouse.click((x0 + x1) / 2, (y0 + y1) / 2);
    await page.waitForFunction(() => !card._house.inspect().shut && card._house.inspect().settled);
    const room = (name) => page.locator(".tag.room").filter({hasText:name}).click();
    await room("Kitchen");
    await page.waitForFunction(() => inHouse("#room-occupancy")?.textContent === "Corroborated room activity · 2/2");
    assert.equal(await page.evaluate(() => inHouse("#room-occupancy").title), "motion · positive · 1 s");
    await page.locator("[data-back]").click();
    await room("Living room");
    await page.waitForFunction(() => inHouse("#room-occupancy")?.textContent === "Room occupancy unknown · 0/0");
    assert.deepEqual(await page.evaluate(() => evidenceRequests), ["cucina", "salotto"]);
    await page.evaluate(() => {
      settings.house.occupancy = false;
      for (const notify of subscribers) notify();
    });
    await page.waitForFunction(() => {
      const slot = inHouse("#room-occupancy");
      return slot?.hidden && !slot.textContent && !slot.title;
    });
    assert.deepEqual(await page.evaluate(() => calls), []);
  },
));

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

  test(`furniture is arranged piece by piece, and a long garden leaves the rooms their size (${size.width} wide)`, async () => withPage(size, async ({page, open}) => {
    await open(true);
    await page.evaluate(() => {edit();});
    const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
    await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
    await editor.locator("[data-mode=furniture]").click();
    const now = await peek(), board = await editor.locator("svg.board").boundingBox(), kit = await import(pathToFileURL(join(root, "sentient-dashboard-house-furniture.js")));
    const kitchen = now.P.rooms.find((room) => room.name === "Kitchen"), pieces = kit.usual(kitchen), sink = pieces.find((piece) => piece.kind === "sink");
    const at = [board.x + now.ox + (sink.r[0] + sink.r[2]) / 2 * now.s, board.y + now.oy + (sink.r[1] + sink.r[3]) / 2 * now.s];
    await page.mouse.click(...at);
    assert.equal(await editor.locator("#e-panel .big").textContent(), "Sink");
    assert.equal(await editor.locator("[data-e=save]").isDisabled(), true, "looking at a piece changes nothing");
    await page.mouse.move(...at);
    await page.mouse.down();
    await page.mouse.move(at[0], at[1] + 20, {steps:3});
    await page.mouse.move(at[0], at[1] + 40, {steps:3});
    await page.mouse.up();
    let plan = (await peek()).plan;
    assert.equal(plan.rooms.find((room) => room.id === kitchen.id).own, 1);
    assert.equal(plan.items.length, pieces.length, "the rest of the room's furniture stays");
    assert(plan.items.find((piece) => piece.kind === "sink").r[1] > sink.r[1] + .3);
    await editor.locator("[data-e=twist]").click();
    assert.equal((await peek()).plan.items.find((piece) => piece.kind === "sink").turn, (sink.turn + 1) % 8);
    await editor.locator("[data-e=bin]").click();
    await editor.locator("[data-add=bunk]").click();
    plan = (await peek()).plan;
    assert.deepEqual([plan.items.some((piece) => piece.kind === "sink"), plan.items.filter((piece) => piece.kind === "bunk").length], [false, 1]);
    // a garden four times as long as the house is deep
    const z = Math.max(...plan.rooms.filter((room) => room.f === 0).map((room) => room.r[3])), x = [0, 2].map((k) => Math[k ? "max" : "min"](...plan.rooms.map((room) => room.r[k])));
    const widths = [];
    for (const deep of [3, 24]) {
      const long = {...plan, rooms:[...plan.rooms, {id:"lawn", name:"Lawn", f:0, r:[x[0], z, x[1], z + deep], kind:"garden", out:1}]};
      await page.evaluate((next) => {settings.house = {plan:next}; for (const notify of subscribers) notify();}, long);
      if (!widths.length) { await editor.locator("[data-e=leave]").click(); await editor.locator("[data-e=leave]").click(); await page.locator("[data-house]").click(); }
      await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && card._house.inspect().settled && card._house.inspect().rooms.includes("Lawn"));
      if (!widths.length) await page.evaluate(() => inHouse("[data-fold]").click());
      await page.waitForFunction(() => {const i = card._house.inspect(); return !i.shut && i.cut === 0 && i.settled;});
      await page.waitForTimeout(400);
      const parts = await page.evaluate(() => card._house.inspect().parts);
      widths.push(parts.floor1[2] - parts.floor1[0]);
      assert.deepEqual(crossing(await drawn(page)), []);
    }
    assert(Math.abs(widths[1] - widths[0]) < 3, `a garden takes nothing from the rooms: ${widths}`);
  }));
  test(`devices are hidden and shown again, a door is made a gate, and an open window is drawn open (${size.width} wide)`, async () => withPage(size, async ({page, open}) => {
    await open(true);
    await page.evaluate(() => {
      const states = {...card._hass.states}, entities = {...card._hass.entities};
      const stamp = new Date().toISOString();
      states["binary_sensor.letto"] = {entity_id:"binary_sensor.letto", state:"on", attributes:{friendly_name:"Bedroom window", device_class:"opening"}, last_changed:stamp, last_updated:stamp};
      entities["binary_sensor.letto"] = {entity_id:"binary_sensor.letto", area_id:"letto"};
      card.hass = {...card._hass, states, entities};
    });
    await page.waitForFunction(() => card._profile.contacts.includes("binary_sensor.letto"));
    // a layout drawn by hand, whose bedroom window was never told which sensor is its own
    await page.evaluate(async () => {
      const m = await import("/sentient_frontend/sentient-dashboard-house-plan.js"), plan = m.firstPlan(card._hass, m.inventory(card._hass, {lights:card._profile.lights, contacts:["binary_sensor.back"]}));
      plan.openings = plan.openings.filter((o) => o.door || o.room !== plan.rooms.find((room) => room.name === "Bedroom").id);
      plan.openings.push({id:"mine", name:"Bedroom window", room:plan.rooms.find((room) => room.name === "Bedroom").id, side:"N", at:.5, w:1.2});
      settings.house = {plan};
      for (const notify of subscribers) notify();
    });
    await page.waitForFunction(() => card._settings.settings.house.plan);
    await page.evaluate(() => {edit();});
    const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
    await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
    const plan = async () => (await peek()).plan, dots = () => editor.locator("svg .dot").count();

    await editor.locator("[data-mode=things]").click();
    const all = await dots(), list = editor.locator("details.show");
    assert.equal(await list.locator("#e-hidden").isVisible(), false);
    await list.locator("summary").click();
    assert.equal(await list.locator('[data-show="light.cucina"]').isChecked(), true);
    await list.locator('[data-show="switch.kettle"]').uncheck();
    await list.locator('[data-show="light.cucina"]').uncheck();
    assert.deepEqual([(await plan()).hidden, await dots(), await list.locator("#e-hidden b").textContent()], [["switch.kettle", "light.cucina"], all - 2, "2"]);
    await list.locator('[data-show="light.cucina"]').check();
    assert.deepEqual([(await plan()).hidden, await dots()], [["switch.kettle"], all - 1]);
    await editor.locator("[data-e=undo]").click();
    assert.deepEqual((await plan()).hidden, ["switch.kettle", "light.cucina"], "it can be undone");
    await editor.locator("[data-e=redo]").click();

    await editor.locator("[data-mode=doors]").click();
    await editor.locator("[data-e=door]").click();
    await editor.locator("[data-s=door]").selectOption("gate");
    let made = (await plan()).openings.at(-1);
    assert.deepEqual([made.door, made.gate], [1, 1]);
    await editor.locator("[data-s=door]").selectOption("window");
    made = (await plan()).openings.at(-1);
    assert.deepEqual([made.door || 0, made.gate], [0, undefined]);
    await editor.locator("[data-s=door]").selectOption("gate");
    assert.equal((await plan()).openings.at(-1).gate, 1);
    await editor.locator("[data-mode=doors]").click();
    await editor.locator("[data-e=window]").click();
    await editor.locator("[data-s=sensor]").selectOption("none");
    assert.equal((await plan()).openings.at(-1).unwired, 1);
    await editor.locator("[data-e=save]").click();
    await page.waitForFunction(() => window.saved);
    const kept = await page.evaluate(() => saved.plan);
    assert.deepEqual(kept.hidden, ["switch.kettle"]);
    assert(!JSON.stringify(kept).includes('"auto"') && !kept.openings.some((opening) => opening.sensor === "binary_sensor.letto"), "a sensor it found by itself isn't written into the layout");

    await page.locator("[data-house]").click();
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
    const {things, drawnOpen} = await page.evaluate(() => card._house.inspect());
    assert.equal(things, 0);
    assert.deepEqual(drawnOpen.sort(), ["door binary_sensor.back", "window binary_sensor.letto"]);
  }));
  test(`gates, shed doors and cameras are put in place, and a garden opens when it is tapped (${size.width} wide)`, async () => withPage(size, async ({page, open}) => {
    await open(true);
    await page.evaluate(() => {
      const states = {...card._hass.states}, add = (id, state, attributes) => { states[id] = {entity_id:id, state, attributes, last_changed:new Date().toISOString(), last_updated:new Date().toISOString()}; };
      add("camera.yard", "idle", {friendly_name:"Yard camera"}); add("binary_sensor.gate", "on", {friendly_name:"Side gate", device_class:"door"}); add("binary_sensor.yard_person_occupancy", "on", {friendly_name:"Person"});
      card.hass = {...card._hass, states};
    });
    await page.evaluate(async () => {
      const m = await import("/sentient_frontend/sentient-dashboard-house-plan.js"), plan = m.firstPlan(card._hass, m.inventory(card._hass, {lights:card._profile.lights, contacts:card._profile.contacts}));
      const down = plan.rooms.filter((room) => room.f === 0), at = (k) => down.map((room) => room.r[k]), x0 = Math.min(...at(0)), x1 = Math.max(...at(2)), z = Math.max(...at(3));
      plan.rooms.push({id:"lawn", name:"Lawn", f:0, r:[x0, z, x1, z + 12], kind:"garden", out:1});
      plan.items = [{id:"hut", name:"Hut", kind:"shed", f:0, r:[x0 + .5, z + 5, x0 + 2.5, z + 7]}];
      settings.house = {plan}; settings.sentient_dashboard_cameras = ["camera.yard"];
      for (const notify of subscribers) notify();
    });
    await page.waitForFunction(() => card._profile.cameras.includes("camera.yard") && card._settings.settings.house.plan);
    await page.evaluate(() => {edit();});
    const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
    await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
    const drag = async (from, to) => {
      const {ox, oy, s} = await peek(), board = await editor.locator("svg.board").boundingBox(), on = ([x, z]) => [board.x + ox + x * s, board.y + oy + z * s], [a, b] = [on(from), on(to)];
      await page.mouse.move(...a); await page.mouse.down(); await page.mouse.move((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, {steps:3}); await page.mouse.move(...b, {steps:3}); await page.mouse.up();
    };
    await editor.locator("[data-mode=doors]").click();
    await editor.locator("[data-e=gate]").click();
    await editor.locator("[data-s=sensor]").selectOption("binary_sensor.gate");
    await editor.locator("[data-mode=doors]").click();
    await editor.locator("[data-e=sheddoor]").click();
    let plan = (await peek()).plan;
    const lawn = plan.rooms.find((room) => room.id === "lawn").r;
    assert.deepEqual(plan.openings.slice(-2).map((o) => [o.room, o.side, o.sensor || ""]), [["lawn", "S", "binary_sensor.gate"], ["hut", "E", ""]]);
    await editor.locator("[data-mode=things]").click();
    await editor.locator('[data-watch="camera.yard"]').click();
    const spot = async () => { const {plan:{places, rooms}} = await peek(), c = places["camera.yard"], [a, b, x, z] = rooms.find((room) => room.id === c.room).r; return [a + (x - a) * c.p[0], b + (z - b) * c.p[1]]; };
    await drag(await spot(), [lawn[2] - 1, lawn[1] + .1]);
    const [x, z] = await spot();
    assert(Math.abs(z - lawn[1]) < .02, "brought near a wall, it is fixed to it");
    await drag([x, z + (await peek()).plan.places["camera.yard"].far], [x - 4, z + 4]);
    plan = (await peek()).plan;
    assert.equal(plan.places["camera.yard"].aim, 225);
    await editor.locator("[data-e=save]").click();
    await page.waitForFunction(() => window.saved);
    assert.deepEqual(await page.evaluate(() => saved.plan.places["camera.yard"]), plan.places["camera.yard"]);

    await page.locator("[data-house]").click();
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
    const settle = () => page.waitForFunction(() => card._house.inspect().settled), shown = (selector) => page.evaluate((s) => [...card._house.el.shadowRoot.querySelectorAll("#tags " + s)].filter((n) => +n.style.opacity).length, selector);
    await settle();
    assert.equal(await shown(".eye.on"), 1, "the camera is on the shut house without looking for it, and somebody is in front of it");
    await page.evaluate(() => {inHouse('[data-lens-to="mind"]').click();});
    await page.waitForFunction(() => !inHouse("#tags .eye"));
    await page.evaluate(() => {inHouse('[data-lens-to="watch"]').click();});
    await settle();
    assert.equal(await shown(".eye.on"), 1);
    await page.evaluate(() => {inHouse("[data-fold]").click();});
    await page.waitForFunction(() => {const i = card._house.inspect(); return !i.shut && i.cut === 0 && i.settled;});
    assert.deepEqual([await shown(".eye"), await shown(".yard"), await page.evaluate(() => card._house.inspect().gardens)], [0, 1, false], "the open house is only its rooms");
    // a tablet's graphics chip only skips what is hidden while the big solid surfaces never discard a pixel
    const solid = await page.evaluate(() => shaders.filter((source) => source.includes("uAmb") && source.includes("gl_FragColor")));
    assert(solid.length && solid.every((source) => !/\bdiscard\b/.test(source.slice(source.indexOf("uAmb")))), "rooms and gardens are drawn without a discard");
    assert.deepEqual(crossing(await drawn(page)), []);
    assert(await page.evaluate(() => inHouse("#tags .yard.on svg") !== null), "the garden's name says there is a camera, and that it sees somebody");
    await page.evaluate(() => {inHouse("#tags .yard").click();});
    await page.waitForFunction(() => card._house.inspect().focus === "Lawn" && card._house.inspect().settled);
    assert.deepEqual([await shown(".eye"), await page.evaluate(() => card._house.inspect().gardens)], [1, true]);
    await page.evaluate(() => {settings.house = {...settings.house, cameras:false}; for (const notify of subscribers) notify();});
    await page.waitForFunction(() => !card._house.el.shadowRoot.querySelector("#tags .eye, #tags .yard svg"));
  }));
}

test("after a restart a quiet room isn't moving, and an open door keeps its time", async () => withPage({width:1334, height:801}, async ({page, open}) => {
  await open(false);
  const words = (after) => page.evaluate(async ([home, after]) => {
    // everything came back a moment ago, so Home Assistant says it all changed just now
    const pir = (area) => {
      const id = "binary_sensor.pir_" + area, at = new Date().toISOString();
      home.states[id] = {entity_id:id, state:"off", attributes:{friendly_name:area + " motion", device_class:"motion"}, last_changed:at, last_updated:at};
      home.entities[id] = {entity_id:id, area_id:area};
    };
    pir("cucina"); pir("salotto"); pir("letto");
    const row = (minutes, s) => ({s, lu:Date.now() / 1000 - minutes * 60});
    window.recorded = after && {
      "binary_sensor.pir_cucina":[row(1440, "off"), row(32, "on"), row(30, "off"), row(1, "unavailable"), row(.2, "off")],
      "binary_sensor.pir_salotto":[row(1440, "off"), row(1, "unavailable"), row(.2, "off")],
      "binary_sensor.back":[row(1440, "off"), row(45, "on"), row(1, "unavailable"), row(.2, "on")],
    };
    card.remove(); subscribers.length = 0;
    localStorage.setItem("sentient-dashboard-view", "house");
    connectHome(home, true);
    const until = async (test) => { for (let i = 0; i < 400 && !test(); i++) await new Promise((done) => setTimeout(done, 50)); };
    await until(() => card._house?.showing && card._house.inspect().baked);
    inHouse('[data-lens-to="watch"]').click();
    inHouse("[data-fold]").click();
    await until(() => { const i = card._house.inspect(); return !i.shut && i.cut === 0 && i.settled; });
    return [...card._house.el.shadowRoot.querySelectorAll("#tags .tag")].map((node) => node.textContent.trim()).sort();
  }, [makeHome(), after]);
  const rooms = (rows, name) => rows.find((row) => row.startsWith(name));
  let said = await words(true);
  assert.match(rooms(said, "Kitchen"), /30 min ago/, "what the history says, not the restart");
  assert.equal(rooms(said, "Living room"), "Living room", "nothing moved there all day");
  assert.match(rooms(said, "Bedroom"), /Moving/, "a sensor the history doesn't keep still says what it can");
  assert.match(rooms(said, "Back door"), /45 min/);
  said = await words(false);
  assert.match(rooms(said, "Kitchen"), /Moving/, "without any history, the last change is all there is");
}));

test("a camera's view stops above the pictures and the buttons", async () => withPage({width:1334, height:801}, async ({page, open}) => {
  await open(true);
  await page.evaluate(async () => {
    const m = await import("/sentient_frontend/sentient-dashboard-house-plan.js"), plan = m.firstPlan(card._hass, m.inventory(card._hass, {lights:card._profile.lights, contacts:card._profile.contacts}));
    const down = plan.rooms.filter((room) => room.f === 0), at = (k) => down.map((room) => room.r[k]), x0 = Math.min(...at(0)), x1 = Math.max(...at(2)), z = Math.max(...at(3));
    plan.rooms.push({id:"lawn", name:"Lawn", f:0, r:[x0, z, x1, z + 6], kind:"garden", out:1});
    plan.places = {...plan.places, "camera.yard":{room:"lawn", p:[.5, 1], aim:180, h:2.4, wide:100, far:20}};   // looks far out over the end of the garden
    const state = {entity_id:"camera.yard", state:"idle", attributes:{friendly_name:"Yard"}, last_changed:new Date().toISOString()};
    card.hass = {...card._hass, states:{...card._hass.states, "camera.yard":state}};
    settings.house = {plan}; settings.sentient_dashboard_cameras = ["camera.yard"];
    for (const notify of subscribers) notify();
  });
  await page.waitForFunction(() => card._profile.cameras.includes("camera.yard") && card._settings.settings.house.plan);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && card._house.inspect().settled);
  const pictures = await page.evaluate(() => {
    inHouse('[data-lens-to="watch"]').click();
    const top = inHouse("#shelf").getBoundingClientRect().top;
    const only = document.createElement("style");   // the drawing by itself
    only.textContent = "*{visibility:hidden!important} canvas{visibility:visible!important} #orb,#orb *{visibility:hidden!important}";
    card._house.el.shadowRoot.append(only);
    return top;
  });
  await page.waitForFunction(() => card._house.inspect().settled);
  await page.waitForTimeout(500);
  const brightest = async (y, height) => {
    const shot = (await page.screenshot({clip:{x:0, y, width:1334, height}})).toString("base64");
    return page.evaluate(async (data) => {
      const image = new Image(); image.src = "data:image/png;base64," + data; await image.decode();
      const canvas = Object.assign(document.createElement("canvas"), {width:image.width, height:image.height}), pen = canvas.getContext("2d");
      pen.drawImage(image, 0, 0);
      const seen = pen.getImageData(0, 0, image.width, image.height).data;
      let most = 0;
      for (let i = 1; i < seen.length; i += 4) most = Math.max(most, seen[i]);
      return most;
    }, shot);
  };
  assert(await brightest(pictures - 90, 50) > 60, "the view is drawn above them");
  const below = await brightest(pictures, 801 - pictures);
  assert(below < 40, `nothing of it lies over them (${below})`);
}));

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

test("a mixed upstairs floor keeps its balcony but sends a garden to the ground", async () => {
  const plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js")));
  const hass = withGardenFloor();
  hass.areas.yard.floor_id = hass.areas.step.floor_id = "up";
  hass.areas.step.name = "Balcony";
  const stock = plans.inventory(hass, {lights:Object.keys(hass.states).filter((id) => id.startsWith("light."))});
  const plan = plans.firstPlan(hass, stock);
  assert.equal(plan.rooms.find((room) => room.name === "Garden").f, 0);
  assert.equal(plan.rooms.find((room) => room.name === "Balcony").f, 1);
  assert.deepEqual(crossed(plan.rooms), []);
});

for (const rows of ["empty", "partial", "complete"]) {
  test(`the history slider distinguishes ${rows} records and shows no live stills`, async () => withPage({width:1334, height:801}, async ({page, open}) => {
    await open(false);
    const home = makeHome();
    home.states["camera.test"] = entity("camera.test", "idle", {friendly_name:"Test", entity_picture:"/api/test.jpg"})[1];
    await page.evaluate(([home, rows]) => {
      card.remove(); subscribers.length = 0;
      localStorage.setItem("sentient-dashboard-view", "house");
      const row = (s) => [{lu:Date.now() / 1000 - 7200, s}];
      window.recorded = rows === "empty" ? {} : Object.fromEntries(Object.keys(home.states).map((id) => [id, row("off")]));
      if (rows === "complete") recorded["sensor.letto"] = row("17.5");
      if (rows === "partial") Object.assign(recorded, {"binary_sensor.back":row("unavailable"), "light.bagno":row("unknown"), "light.cucina":row("on")});
      connectHome(home, true);
      settings.sentient_dashboard_cameras = ["camera.test"];
    }, [home, rows]);
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().day && card._profile.cameras.includes("camera.test"));
    const view = await page.evaluate(() => {
      const when = inHouse("#when");
      when.value = 1380;
      when.dispatchEvent(new Event("input", {bubbles:true}));
      const headline = inHouse("#voice").textContent, shelf = inHouse("#shelf").textContent;
      inHouse('[data-lens-to="warmth"]').click();
      const warmth = inHouse("#voice").textContent, scale = !!inHouse("#therm"), target = !!inHouse("#target");
      inHouse('[data-lens-to="watch"]').click();
      const pastStill = !!inHouse("[data-still]");
      inHouse("#now").click();
      return {headline, shelf, warmth, scale, target, pastStill, nowStill:!!inHouse("[data-still]"), calls};
    });
    if (rows === "complete") assert.match(view.headline, /Everything is shut.*The lights are off/);
    else {
      assert.match(view.headline, /unknown/i);
      assert.doesNotMatch(view.headline + view.shelf, /Everything is shut|lights are off|Nothing is on/);
      if (rows === "partial") assert.match(view.headline, /1 light is on/);
    }
    assert.match(view.warmth, rows === "complete" ? /17\.5°/ : /unknown/i);
    assert(view.scale && !view.target);
    assert(!view.pastStill && view.nowStill);
    assert.deepEqual(view.calls, []);
  }));
}
