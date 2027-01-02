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
  window.historyRequests = [];
  const connection = {subscribeEvents:async (fn) => {subscribers.push(fn); return () => {};}, subscribeMessage:async () => () => {}};
  const base = {...home, devices:{}, connection, user:{is_admin:true}, language:"en", locale:{language:"en", time_format:"24"},
    config:{unit_system:{temperature:"°C"}, time_zone:"Europe/London"}, hassUrl:(u) => u,
    callService:async (domain, service, data) => {calls.push([domain, service, data.entity_id]);},
    callWS:async (msg) => {
      if (msg.type === "sentient/dashboard") return {enabled:true, settings, group_revisions:{}, house_revision:"r1"};
      if (msg.type === "sentient/memories") return {items:[]};
      if (msg.type === "sentient/energy") return window.energyReport || {enabled:false};
      if (msg.type === "sentient/house/occupancy" && occupancy) {
        evidenceRequests.push(msg.area);
        if (msg.area === "cucina") return {rooms:[{confidence:"corroborated", fresh_sources:2, permitted_sources:2,
          sources:[{kind:"motion", status:"positive", age_seconds:1}]}]};
        return {rooms:[{confidence:"unknown", fresh_sources:0, permitted_sources:0, sources:[]}]};
      }
      if (msg.type === "history/history_during_period") {
        historyRequests.push([...msg.entity_ids]);
        if (window.deferHistory) return new Promise(resolve => window.pendingHistory.push(resolve));
        return structuredClone(window.recorded || {});
      }
      if (msg.type === "recorder/statistics_during_period") {
        (window.statistics ||= []).push(msg);
        return Object.fromEntries(msg.statistic_ids.map((id) => [id, [{start:Date.now() - 3 * 3600000, mean:1000}]]));
      }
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
  hass.states["switch.all"] = {entity_id:"switch.all", state:"on", attributes:{friendly_name:"All plugs", entity_id:["switch.kettle", "light.letto"]}};
  hass.states["switch.two"] = {entity_id:"switch.two", state:"on", attributes:{friendly_name:"Both", entity_id:["switch.kettle", "light.cucina"]}};
  const stock = plans.inventory(hass, {lights:Object.keys(hass.states).filter((id) => id.startsWith("light.")), devices:["switch.kettle", "switch.hush", "switch.all", "switch.two"]});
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
  const loose = plans.houseOf(hass, stock, plan).looseThings.map((row) => row.id);
  assert.deepEqual([loose.includes("switch.all"), loose.includes("switch.two")], [false, true], "every plug in the house isn't one thing");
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
async function withPage(size, run, hasTouch = false, assets = root) {
  const asked = [];
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") {res.writeHead(200, {"content-type":"text/html"}).end(fixture); return;}
    const file = path.match(/^\/sentient_frontend\/((?:vendor\/|i18n\/(?:house\/)?)?[a-z0-9.-]+\.(js|json|woff2))$/i);
    asked.push(path);
    const body = file && await fs.readFile(join(assets, file[1])).catch(() => null);
    if (!body) {res.writeHead(404).end(); return;}
    res.writeHead(200, {"content-type":types[file[2]]}).end(body);
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  let browser;
  try {
    browser = await chromium.launch({args:["--no-sandbox", "--disable-dev-shm-usage"],
      ...(process.env.SENTIENT_DASHBOARD_CHROMIUM && {executablePath:process.env.SENTIENT_DASHBOARD_CHROMIUM})});
    const page = await browser.newPage({viewport:size, reducedMotion:"reduce", hasTouch});   // software drawing is slow; without the glides it is one picture per step
    page.setDefaultTimeout(40_000);   // the model is drawn in software here
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const open = async (on, occupancy = false, home = makeHome()) => {
      await page.goto(`http://127.0.0.1:${server.address().port}/`);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      await page.evaluate(([home, on, occupancy]) => connectHome(home, on, {}, occupancy), [home, on, occupancy]);
      await page.waitForFunction(() => card._profile);
    };
    const openLayout = async (plan, extraStates={}, extraEntities={}) => {
      await page.goto(`http://127.0.0.1:${server.address().port}/`);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      await page.evaluate(async ([home,plan,extraStates,extraEntities]) => {
        const add = (id, name) => [id,{entity_id:id,state:"idle",attributes:{friendly_name:name}}];
        Object.assign(home.states,Object.fromEntries([add("camera.back","Back"),add("camera.shed","Shed")]),extraStates);
        Object.assign(home.entities,extraEntities);
        window.saved = null; window.heard = null;
        const hass={...home,devices:{},user:{is_admin:true},language:"en",locale:{language:"en"},
          config:{unit_system:{temperature:"°C"},time_zone:"Europe/London"},
          callService:async(...args)=>calls.push(args),
          connection:{subscribeMessage:async (fn,msg)=>{ if(msg.type==="sentient/house/people") window.heard=fn; return ()=>{if(window.heard===fn)window.heard=null;}; }},
          callWS:async msg=>{if(msg.type==="sentient/dashboard")return {enabled:true,settings:{persona:"Orbit",house:{plan},sentient_dashboard_cameras:["camera.back","camera.shed"]},house_revision:"r1"};
            if(msg.type==="sentient/dashboard/save_house"){window.saved=msg;return {revision:"r2"};}
            throw Error("Unexpected command "+msg.type);}
        };
        (await import("/sentient_frontend/sentient-dashboard-house-editor.js")).openHouseEditor(hass,document.body);
      },[makeHome(),plan,extraStates,extraEntities]);
      await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    };
    await run({page, open, openLayout, asked});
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

test("a light can be in more than one room, and is still one light", async () => {
  const plans = await module$("plan"), hass = makeHome(), stock = plans.inventory(hass, {lights:["light.cucina", "light.salotto"]});
  const rooms = [["cook", [0, 0, 3, 3], {area:"cucina"}], ["dine", [0, 3, 3, 6]], ["lounge", [3, 0, 7, 6], {area:"salotto"}], ["nook", [7, 0, 9, 6], {of:"lounge"}], ["lawn", [0, 6, 9, 60], {out:1}]]
    .map(([id, r, more]) => ({id, name:id, f:0, r, kind:"plain", ...more}));
  const place = {room:"cook", p:[.5, .5], area:"cucina"}, at = (also) => plans.houseOf(hass, stock, {...flat, items:[], rooms, places:{"light.cucina":{...place, also}}});
  const lamp = (home) => home.lamps.find((row) => row.id === "light.cucina"), spots = (home) => plans.spotsOf(lamp(home)).map((row) => row.room);
  const home = at([{room:"dine", p:[.2, .3]}, {room:"lawn", p:[.5, 1]}]);
  assert.equal(home.lamps.length, 2, "it is counted once");
  assert.deepEqual(spots(home), ["cook", "dine", "lawn"]);
  assert.deepEqual(plans.spotsOf(home.lamps.find((row) => row.id === "light.salotto")).length, 1);
  assert.deepEqual(spots(at([{room:"cook", p:[0, 0]}, {room:"nook", p:[0, 0]}, {room:"lounge", p:[0, 0]}, {room:"gone", p:[0, 0]}])), ["cook", "nook"], "each room once, a part being its room");
  plans.squeeze(home);
  assert(Math.abs(lamp(home).also[1].p[1] - 1) < 1e-6 && lamp(home).also[0].p[1] === .3, "a long garden is drawn shorter, with its light still at the end");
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

const module$ = (name) => import(pathToFileURL(join(root, `sentient-dashboard-house${name && "-" + name}.js`)));
const reading = (name, state, unit, device_class = "power") => ({state:String(state), attributes:{friendly_name:name, device_class, unit_of_measurement:unit}});
const flat = {floors:[{id:"f", name:"Ground"}], openings:[], stairs:[], hidden:[], cameras:[], places:{},
  rooms:[{id:"den", name:"Den", f:0, r:[0, 0, 4, 4], kind:"living", own:1, area:"den"}, {id:"kit", name:"Kitchen", f:0, r:[4, 0, 8, 4], kind:"kitchen", own:1, area:"kit"}],
  items:[{id:"tv", kind:"tv", f:0, r:[1, 0, 2, .3]}, {id:"wash", kind:"washer", f:0, r:[5, 0, 5.6, .6]}]};

test("each piece of furniture is the device in its own room, and nothing is guessed", async () => {
  const live = await module$("live"), stock = {things:[], lamps:[], climate:[]}, home = structuredClone(flat);
  const hass = {areas:{}, states:{
    "media_player.den": {state:"off", attributes:{friendly_name:"Den TV", device_class:"tv", supported_features:384}},
    "media_player.loft": {state:"off", attributes:{friendly_name:"Loft TV", device_class:"tv"}},
    "switch.den_heater_child_lock": {state:"on", attributes:{friendly_name:"TV child lock"}},
    "sensor.washing_machine": reading("Washing machine power", 420, "W"),
    "sensor.washing_machine_energy": reading("Washing machine energy", 3, "kWh", "energy"),
    "script.tv_on": {state:"off", attributes:{friendly_name:"TV on"}}, "script.bins": {state:"off", attributes:{friendly_name:"Bins"}},
  }, entities:{"media_player.den":{area_id:"den"}, "media_player.loft":{area_id:"loft"}, "sensor.washing_machine":{area_id:"kit"}}};
  const links = () => live.linksOf(hass, stock, home).map((row) => [row.piece, row.id]);
  assert.deepEqual(links(), [["tv", "media_player.den"], ["wash", "sensor.washing_machine"]]);
  home.items[0].undevice = 1;
  assert.deepEqual(links(), [["wash", "sensor.washing_machine"]], "told to work with nothing");
  Object.assign(home.items[0], {device:"media_player.loft", start:"script.tv_on"}); delete home.items[0].undevice;
  assert.deepEqual(links()[0], ["tv", "media_player.loft"], "what was picked wins");
  home.hidden = ["sensor.washing_machine"];
  assert.equal(links().length, 1, "what is hidden isn't used");
  assert.equal(live.starters(hass, home.items[0])[0].id, "script.tv_on", "what is named after it comes first");
  assert(!live.choices(hass, home.items[1]).some((row) => row.id === "sensor.washing_machine_energy"));

  const tv = {id:"media_player.den", kind:"tv"}, wash = {id:"sensor.washing_machine", kind:"washer"}, on = (link, state, attributes, run) => live.working(link, state, attributes, run);
  assert.deepEqual([on(tv, "playing"), on(tv, "off"), on(tv, "unavailable")], [true, false, false], "a television that has left the network is off");
  assert.deepEqual([on(wash, "420", {unit_of_measurement:"W"}), on(wash, ".4", {unit_of_measurement:"kW"}), on(wash, "1", {unit_of_measurement:"W"}), on(wash, "unavailable")], [true, true, false, null]);
  assert.equal(on(wash, "1", {unit_of_measurement:"W"}, {running:true}), true, "Sentient's own timing knows it is between cycles");
  const can = {supported_features:384};
  assert.deepEqual([live.tapOf(tv, "off", can, false), live.tapOf(tv, "on", can, true), live.tapOf(tv, "unavailable", can, false), live.tapOf({...tv, start:"script.tv_on"}, "unavailable", {}, false)], ["on", "off", "info", "start"]);
  const oven = {id:"switch.oven", kind:"cooker"};
  assert.deepEqual([live.tapOf(oven, "off", {}, false), live.tapOf(oven, "on", {}, true)], ["info", "off"], "a stray tap never sets a cooker going");
  assert.equal(live.tapOf(wash, "420", {}, true), "info", "a reading can't be switched");
});

test("power is counted once, in the room it is in, and priced", async () => {
  const live = await module$("live");
  const hass = {areas:{}, states:{
    "sensor.tv": reading("TV power", 90, "W"), "sensor.plug_a": reading("Kettle power", 2, "kW"), "sensor.plug_b": reading("Kettle instant power", 1990, "W"),
    "sensor.grid": reading("Grid power", 5000, "W"), "sensor.lamp": reading("Lamp power", "unavailable", "W"), "sensor.server": reading("Server power", 30, "W"),
    "sensor.sum": {...reading("Downstairs power", 2100, "W"), attributes:{...reading("Downstairs power", 0, "W").attributes, entity_id:["sensor.tv"]}},
  }, entities:{"sensor.tv":{area_id:"den"}, "sensor.plug_a":{area_id:"kit", device_id:"p"}, "sensor.plug_b":{area_id:"kit", device_id:"p"}, "sensor.lamp":{area_id:"den"}}};
  const read = (id) => [hass.states[id].state, hass.states[id].attributes.unit_of_measurement], use = live.powerOf(live.metersOf(hass, flat), read);
  assert.deepEqual([...use.rooms], [["kit", 2000], ["den", 90], ["", 30]]);
  assert.equal(use.total, 2120, "not the whole house's meter, nor a sum of others");
  const number = (v, d) => v.toFixed(d), pounds = {price:.245, code:"GBP", symbol:"£"};
  assert.deepEqual([2000, 40, 8000].map((w) => live.costOf(w, pounds, number)), ["49p", "1.0p", "£1.96"]);
  assert.equal(live.costOf(2000, {price:0, code:"GBP", symbol:"£"}, number), "", "no price, no cost");
  assert.equal(live.costOf(2000, {price:2, code:"SEK", symbol:"kr "}, number), "kr 4.00");
  assert(live.load(5) === 0 && live.load(3000) === 1 && live.load(100) > live.load(20));
});

test("a visit is what the sensors recorded, in order, and only at an outside door or gate", async () => {
  const live = await module$("live"), start = Date.parse("2026-12-20T10:00:00Z"), at = (s) => start + s * 1000;
  const home = {...structuredClone(flat), rooms:[...flat.rooms, {id:"yard", name:"Yard", f:0, r:[0, 4, 8, 12], kind:"garden", out:1}], cameras:[{id:"camera.yard", name:"Yard camera", room:"yard"}],
    openings:[{id:"g", name:"Side gate", room:"yard", side:"S", at:.5, w:1, door:1, gate:1, sensor:"binary_sensor.gate"}, {id:"in", name:"Den door", room:"den", side:"E", at:.5, w:.8, door:1, inner:1, sensor:"binary_sensor.den"}, {id:"w", name:"Window", room:"den", side:"N", at:.5, w:1, sensor:"binary_sensor.window"}]};
  const past = {"binary_sensor.gate":[[at(-9999), "off"], [at(10), "on"], [at(20), "off"], [at(4000), "unavailable"], [at(4001), "on"]], "binary_sensor.den":[[at(-9999), "off"], [at(12), "on"]], "binary_sensor.window":[[at(-9999), "off"], [at(12), "on"]],
    "binary_sensor.yard_person_occupancy":[[at(-9999), "off"], [at(0), "on"], [at(3), "off"], [at(5), "on"], [at(3000), "off"], [at(3100), "on"]]};
  const visits = live.visitsOf(home, past, [{time:new Date(at(22)).toISOString(), said:"Someone is at the gate."}], at(9000));
  assert.equal(visits.length, 1, "somebody walking by isn't a visit, and a sensor coming back isn't a gate opening");
  assert.deepEqual(visits[0].steps.map((step) => [step.do, (step.at - start) / 1000]), [["person", 0], ["open", 10], ["shut", 20], ["said", 22]]);
  const film = live.reel(visits[0]);
  assert(film.end > 4 && film.end < 60, `watched in ${film.end} s`);
  assert.deepEqual(live.visitsOf(home, null), []);
});

test("the sun is where it really is, and shines only where a window lets it", async () => {
  const live = await module$("live"), {buildFloor} = await module$("model"), near = (got, want) => assert(Math.abs(got - want) < .4, `${got}, not ${want}`);
  const noon = live.sunAt(Date.parse("2026-12-26T12:01:00Z"), 51.5, 0); near(noon.up, 15.1); near(noon.round, 180);
  near(live.sunAt(Date.parse("2026-06-21T12:02:00Z"), 51.5, 0).up, 61.9);
  assert(live.sunAt(Date.parse("2026-12-26T02:00:00Z"), -33.9, 151.2).round > 300 || live.sunAt(Date.parse("2026-12-26T02:00:00Z"), -33.9, 151.2).round < 60, "north of Sydney");
  assert(live.sunAt(Date.parse("2026-12-26T00:00:00Z"), 51.5, 0).up < -50, "night");
  assert.deepEqual([live.sunshine("sunny"), live.sunshine("rainy"), live.sunshine("cloudy")], [1, 0, 0]);
  assert(live.sunshine("partlycloudy", 80) < live.sunshine("partlycloudy", 20));
  const back = live.sunWay({up:20, round:180}, 0), front = live.sunWay({up:20, round:180}, 180);
  assert(back[2] > .9 && front[2] < -.9, "a house facing north has the midday sun behind it");
  // two rooms side by side, each with a window at the back; a door between them that may be shut
  const home = {...structuredClone(flat), lamps:[], things:[], contacts:[], openings:[{id:"a", name:"Window", room:"den", side:"S", at:.5, w:2}, {id:"b", name:"Window", room:"kit", side:"N", at:.5, w:2}, {id:"c", name:"Door", room:"den", side:"E", at:.5, w:.8, door:1, inner:1}]};
  const F = buildFloor(home, 0, {}), lit = () => ["den", "kit"].filter((id) => F.sunny(id)), sum = () => F.mesh.geometry.attributes.sun.array.reduce((a, v) => a + v, 0);
  assert.equal(F.shine(back, Infinity), true);
  assert.deepEqual(lit(), ["den"]); assert(sum() > 10);
  F.shine(front, Infinity); assert.deepEqual(lit(), ["kit"]);
  F.shine(null, Infinity); assert.deepEqual([lit(), sum()], [[], 0], "gone when the sun has set");
  assert.equal(F.shine(live.sunWay({up:20, round:170}, 0), -1), false, "a slice at a time");
});

test("how far down a camera looks is worked out until somebody says", async () => {
  const plans = await module$("plan"), down = (camera) => plans.lookDown({h:2.4, wide:90, far:5, ...camera});
  assert(down({}) > 30 && down({}) < 60);
  assert(down({far:20}) < down({}) && down({h:4}) > down({}) && down({h:20, far:1, wide:180}) <= 90);
});

test("each point of the ground is where the camera sees it", async () => {
  const plans = await module$("plan"), near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 1e-6), camera = {h:3, aim:180, wide:90, far:9, tilt:45};
  const see = plans.seenAt(camera, 9 / 16);
  assert(near(see(0, 3), [.5, .5]), "three metres up and looking half way down, the middle of its picture is three metres off");
  assert(see(0, 5)[1] < .5 && see(0, 2)[1] > .5, "further away is higher up");
  assert(see(-1, 3)[0] > .5, "looking back from the front of the house, its right is the plan's left");
  assert.equal(see(0, -3), null, "nothing behind it");
  assert(near(plans.seenAt({...camera, aim:90}, 9 / 16)(3, 0), [.5, .5]));
  const wide = plans.seenAt({...camera, wide:160}, 9 / 16);
  assert(near(wide(0, 3), [.5, .5]) && wide(-12, 3)?.[0] > .8, "a very wide one sees nearly sideways");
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
    await editor.locator("[data-catalogue-query]").fill("bunk");await editor.locator("[data-add=bunk]").click();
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

/* the test home with a television, a kettle on a meter, and a gate somebody came through two hours ago */
const alive = (page, off = []) => page.evaluate(async (off) => {
  const stamp = new Date().toISOString(), states = {...card._hass.states}, entities = {...card._hass.entities};
  const add = (id, state, attributes, area_id) => { states[id] = {entity_id:id, state, attributes, last_changed:stamp, last_updated:stamp}; entities[id] = {entity_id:id, area_id}; };
  add("media_player.salotto", "unavailable", {friendly_name:"Lounge TV", device_class:"tv"}, "salotto");
  add("script.tv_on", "off", {friendly_name:"TV on"});
  add("sensor.kettle", "2000", {friendly_name:"Kettle power", device_class:"power", unit_of_measurement:"W"}, "cucina");
  add("binary_sensor.gate", "off", {friendly_name:"Side gate", device_class:"door"}, "salotto");
  const m = await import("/sentient_frontend/sentient-dashboard-house-plan.js"), plan = m.firstPlan(card._hass, m.inventory(card._hass, {lights:card._profile.lights, contacts:["binary_sensor.back"]}));
  const lounge = plan.rooms.find((room) => room.name === "Living room");
  plan.openings = plan.openings.filter((o) => o.room !== lounge.id || o.inner);
  plan.openings.push({id:"wide", name:"Window", room:lounge.id, side:"S", at:.5, w:1.6}, {id:"gate", name:"Side gate", room:lounge.id, side:"N", at:.5, w:1, door:1, gate:1, sensor:"binary_sensor.gate"});
  lounge.own = 1;
  plan.items = [...(plan.items || []), {id:"telly", kind:"tv", f:lounge.f, r:[lounge.r[0] + .2, lounge.r[1] + .2, lounge.r[0] + 1.3, lounge.r[1] + .5], start:"script.tv_on"}];
  plan.north = 0;
  const ago = (min) => (Date.now() - min * 60000) / 1000;
  window.recorded = {"binary_sensor.gate":[{s:"off", lu:ago(1500)}, {s:"on", lu:ago(120)}, {s:"off", lu:ago(119)}]};
  settings.house = {plan, tariff:{price:.25, code:"GBP", symbol:"£"}, ...Object.fromEntries(off.map((key) => [key, false]))};
  card.hass = {...card._hass, states, entities, config:{...card._hass.config, latitude:51.5, longitude:0}};
  for (const notify of subscribers) notify();
}, off);

test("furniture works, power is priced, the sun comes in and a visit plays back", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await page.clock.setFixedTime(new Date("2026-06-21T12:00:00Z"));
  await open(true);
  await alive(page);
  await page.waitForFunction(() => card._settings.settings.house.tariff);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && card._house.inspect().sun.done);
  const look = () => page.evaluate(() => card._house.inspect()), button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector);
  let now = await look();
  assert.deepEqual(now.works.map((work) => [work.piece, work.id, work.on]).filter((row) => row[0] === "telly"), [["telly", "media_player.salotto", false]]);
  assert(now.sun.up > 50 && now.sun.rooms.includes("Kitchen"), JSON.stringify(now.sun));
  await button("[data-fold]");
  await button("[data-lens-to=power]");
  now = await look();
  assert.equal(now.power.total, 2000);
  assert.match(await page.evaluate(() => inHouse("#voice").textContent), /2(\.0)? kW.*50p/);

  // earlier hours come from Home Assistant's own statistics
  const slide = (back) => page.evaluate((back) => { const strip = inHouse("#when"); strip.value = strip.max - back; if (strip.valueAsNumber > 1440 - back) strip.value = 1440 - back; strip.dispatchEvent(new Event("input", {bubbles:true})); }, back);
  await slide(120);
  await page.waitForFunction(() => /1(\.0)? kW on average that hour/.test(inHouse("#voice").textContent));
  assert.deepEqual(await page.evaluate(() => [statistics.length, statistics[0].period, statistics[0].statistic_ids]), [1, "hour", ["sensor.kettle"]]);
  await button("#now");

  await button("[data-lens-to=light]");
  await button('[data-look][aria-label="Living room"]');
  await page.waitForFunction(() => inHouse("#open [data-press=telly]"));
  await button("#open [data-press=telly]");
  assert.deepEqual(await page.evaluate(() => calls.at(-1)), ["script", "turn_on", "script.tv_on"], "a television that can't be turned on is started by what was chosen");
  assert.equal((await look()).works.find((work) => work.piece === "telly").on, true);

  await button("[data-lens-to=watch]");
  await page.waitForFunction(() => inHouse("[data-visits]"));
  await button("[data-visits]");
  await button("[data-replay]");
  assert.deepEqual(await page.evaluate(() => { const {shut, live, replay} = card._house.inspect(); return [shut, live, Boolean(replay)]; }), [true, false, true]);
}));

test("the new look is off until it is switched on, then keeps the orb small, picks a floor and remembers a style", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  const button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector);
  const switched = async (on) => {
    await page.evaluate((on) => { settings.house.solid = on; for (const notify of subscribers) notify(); }, on);
    await page.waitForFunction((on) => card._house.inspect().look > 0 === on, on);
  };
  const seen = () => page.evaluate(() => ({look:card._house.inspect().look, orb:card._house.inspect().orb[2] - card._house.inspect().orb[0], left:card._house.inspect().orb[0],
    rail:!inHouse("#floors").hidden, looks:!inHouse("#tools").hidden, floors:[...inHouse("#floors").children].length, names:inHouse("#app").classList.contains("no-names")}));

  await button("[data-fold]");
  const before = await seen();
  assert.deepEqual([before.look, before.rail, before.looks], [0, false, false]);

  await switched(true);
  const on = await seen();
  assert.deepEqual([on.look, on.rail, on.looks], [1, true, true]);
  assert.ok(on.orb < before.orb * .6 && on.left > 1280 * .8, `the orb is small and out of the way: ${on.orb} at ${on.left}, was ${before.orb}`);
  assert.equal(on.floors, 3);   // all floors, then each of the two

  await button("[data-floor-to='1']");
  assert.deepEqual(await page.evaluate(() => [inHouse("[data-floor-to='1']").getAttribute("aria-pressed"), inHouse("[data-floor-to=all]").getAttribute("aria-pressed")]), ["true", "false"]);
  await button("[data-floor-to=all]");

  await button("#looks");
  await button("[data-style-to=blueprint]");
  await button("[data-set=labels][data-value=off]");
  assert.deepEqual([(await seen()).look, (await seen()).names, (await seen()).looks], [3, true, true]);
  assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage.getItem("sentient-house-look"))),
    {style:"blueprint", walls:"half", sunset:false, furniture:true, labels:"off", buttons:true});

  await switched(false);
  const off = await seen();
  assert.deepEqual([off.look, off.rail, off.looks, off.names], [0, false, false, false]);
  assert.ok(Math.abs(off.orb - before.orb) < 1, `the orb is back as it was: ${off.orb} and ${before.orb}`);
  await switched(true);
  assert.equal((await seen()).look, 3);   // this screen kept its choice
}));

test("the new look's menus: style pictures, wall height, furniture, and Find goes to what is asked for without AI", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await page.evaluate(() => { settings.house.solid = true; for (const notify of subscribers) notify(); });
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  const button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector);
  await button("[data-fold]");
  await button("#looks");
  // each style has a picture of this house, drawn once the menu is up
  await page.waitForFunction(() => [...inHouse("#look-menu").querySelectorAll("canvas")].every((c) => c.getContext("2d").getImageData(0, 0, c.width, c.height).data.some((v) => v > 0)));
  for (const walls of ["full", "low", "half"]) {
    await button(`[data-set=walls][data-value=${walls}]`);
    assert.equal(await page.evaluate((walls) => inHouse(`[data-set=walls][data-value=${walls}]`).getAttribute("aria-pressed"), walls), "true");
  }
  await button("[data-show=furniture]");
  assert.equal(await page.evaluate(() => inHouse("[data-show=furniture]").getAttribute("aria-pressed")), "false");
  await button("[data-show=furniture]");

  await button("#finds");
  assert.equal(await page.evaluate(() => inHouse("#look-menu").hidden), true);   // one menu at a time
  await page.evaluate(() => { const box = inHouse("#find-box"); box.value = "bedr"; box.dispatchEvent(new Event("input", {bubbles:true, composed:true})); });
  assert.match(await page.evaluate(() => inHouse("#found button").textContent), /^Bedroom$/);
  await button("#found button");
  await page.waitForFunction(() => inHouse("#open h2")?.textContent === "Bedroom");
  assert.equal(await page.evaluate(() => inHouse("#find-menu").hidden), true);
  await button("#open .shut-card");

  // "Where is ...?" in the box along the bottom is answered by the house: nothing is sent to Assist (the fake house would throw)
  await page.evaluate(() => { inHouse("#q").value = "Where is the kettle?"; inHouse("#ask").requestSubmit(); });
  await page.waitForFunction(() => inHouse("#open h2")?.textContent === "Kitchen");
  assert.equal(await page.evaluate(() => inHouse("#voice").textContent), "Kettle: Kitchen");   // words, not markup
  assert.deepEqual(await page.evaluate(() => window.calls), []);   // and nothing was switched

  // "Where is the vacuum?" asked of a speaker: the house on the nearest screen is sent to the room (where_is.py)
  await button("[data-back]");
  await page.evaluate(() => window.dispatchEvent(new CustomEvent("sentient-find", {detail:{entity:"switch.kettle", room:"Nowhere"}})));
  await page.waitForFunction(() => inHouse("#open h2")?.textContent === "Kitchen");
  assert.deepEqual(await page.evaluate(() => window.calls), []);
}));

test("the side buttons start under the weather and power lines, however many there are", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await page.evaluate(() => { settings.house.solid = true; for (const notify of subscribers) notify(); });
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && !inHouse("#tools").hidden);
  await page.evaluate(() => { inHouse("#sky").style.paddingBottom = "120px"; for (const notify of subscribers) notify(); });
  await page.waitForFunction(() => inHouse("#tools").getBoundingClientRect().top >= inHouse("#sky").getBoundingClientRect().bottom);
}));

test("a phone gets Find, Look and Safety beside its own Dashboard and Close", async () => withPage({width:390, height:844}, async ({page, open}) => {
  await open(true);
  await page.evaluate(() => { settings.house.solid = true; for (const notify of subscribers) notify(); });
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && !inHouse("#tools").hidden);
  assert.deepEqual(await page.evaluate(() => [...inHouse("#tools").querySelectorAll("button")].filter((b) => b.offsetWidth).map((b) => b.id)), ["finds", "looks", "safety"]);
  await page.evaluate(() => inHouse("#looks").click());
  const box = await page.evaluate(() => { const r = inHouse("#look-menu").getBoundingClientRect(); return [r.left, r.right, innerWidth]; });
  assert.ok(box[0] >= 0 && box[1] <= box[2], `the menu is on the screen: ${box}`);
}, true));

test("a house card given house_room stays in that one room", async () => withPage({width:800, height:600}, async ({page, open}) => {
  await open(true);
  await page.evaluate(([home]) => { card.remove(); connectHome(home, true, {view:"house", house_room:"bagno"}); }, [makeHome()]);
  await page.waitForFunction(() => card._house?.showing && inHouse("#open h2")?.textContent === "Bathroom");
  await page.evaluate(() => inHouse("#app [data-back]").click());
  await page.waitForTimeout(500);
  assert.equal(await page.evaluate(() => inHouse("#open h2").textContent), "Bathroom");
}));

test("Furnish this garden puts the standard pieces round the chosen garden, clear of the house and of each other", async () => {
  const {gardenPieces} = await import(pathToFileURL(join(root, "sentient-dashboard-house-garden.js")));
  const {FURNITURE} = await import(pathToFileURL(join(root, "sentient-dashboard-house-furniture.js")));
  const lawn = {id:"lawn", f:0, r:[0, 2, 6, 14], out:1}, house = [{r:[0, -6, 6, 2]}];
  const set = gardenPieces(lawn, house, FURNITURE, (piece) => piece.r);
  assert.equal(set.length, 14);
  for (const [i, {r}] of set.entries()) {
    assert.ok(r[0] >= 0 && r[2] <= 6 && r[3] <= 14 && r[1] >= 3 - 1e-9, `inside, and a metre off the back door: ${r}`);
    for (const other of set.slice(i + 1)) assert.ok(r[2] < other.r[0] || other.r[2] < r[0] || r[3] < other.r[1] || other.r[3] < r[1], "nothing on top of anything");
  }
  assert.equal(gardenPieces({...lawn, r:[0, 2, 3, 6]}, house, FURNITURE, (piece) => piece.r).length, 3, "a small one gets a few");
  assert.deepEqual(gardenPieces(lawn, house, FURNITURE, () => null), []);
});

test("one tap in the layout editor furnishes the chosen garden, and Undo takes it all back", async () => withPage({width:1000, height:800}, async ({page, openLayout}) => {
  await openLayout({floors:[{id:"f", name:"Ground"}], rooms:[{id:"house", name:"House", f:0, r:[0,0,4,3], kind:"none"},
    {id:"yard", name:"Garden", f:0, r:[0,3,6,11], kind:"garden", out:1}], openings:[], stairs:[], items:[], places:{}});
  const editor = page.locator(".house-editor"), items = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek().plan.items.length);
  const label = await editor.locator("svg.board text", {hasText:"Garden"}).first().boundingBox();
  await page.mouse.click(label.x + label.width / 2, label.y + label.height / 2);
  await editor.locator("[data-e=gardenset]").click();
  assert.ok(await items() >= 8);
  await editor.locator("[data-e=undo]").click();
  assert.equal(await items(), 0);
}));

for (const [how, size] of [["upright", {width:412, height:860}], ["on its side", {width:780, height:412}]])
  test(`on a phone ${how} the editor opens, and its 3D view and the plan each have their own room`, async () => withPage(size, async ({page, openLayout}) => {
    await openLayout({floors:[{id:"f", name:"Ground"}], rooms:[{id:"house", name:"House", f:0, r:[0,0,4,3], kind:"none"}], openings:[], stairs:[], items:[], places:{}});
    await page.locator(".house-editor [data-aid=view]").click();
    await page.waitForFunction(() => document.querySelector(".house-editor").shadowRoot.querySelector("#e-3d canvas").clientWidth > 100);
    const [plan, view] = await page.evaluate(() => ["svg.board", "#e-3d"].map((s) => { const b = document.querySelector(".house-editor").shadowRoot.querySelector(s).getBoundingClientRect(); return {x:b.x, y:b.y, right:b.right, bottom:b.bottom, wide:b.width, high:b.height}; }));
    assert.ok(plan.wide > 150 && plan.high > 150 && view.wide > 150 && view.high > 100, JSON.stringify({plan, view}));
    assert.ok(view.y >= plan.bottom - 1 || view.x >= plan.right - 1, `beside or under, never over: ${JSON.stringify({plan, view})}`);
  }, true));

test("the layout editor can be locked, shows the floor in 3D, traces a picture and loads a restore point", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await page.evaluate(() => {
    const real = card._hass.callWS;
    card._hass.callWS = async (msg) => {
      if (msg.type !== "sentient/dashboard/house_history") return real(msg);
      const {plan} = document.querySelector(".house-editor").editor.peek();
      return {points:[{saved_at:new Date().toISOString(), rooms:plan.rooms.length, items:0, plan:{...plan, rooms:plan.rooms.map((room) => room.name === "Kitchen" ? {...room, name:"Old kitchen"} : room)}}]};
    };
    void edit();
  });
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());

  await editor.locator("[data-aid=lock]").click();
  const before = (await peek()).plan;
  const board = await editor.locator("svg.board").boundingBox();
  for (const [x, y] of [[.4, .4], [.6, .45]]) {
    await page.mouse.move(board.x + board.width * x, board.y + board.height * y);
    await page.mouse.down(); await page.mouse.move(board.x + board.width * x + 60, board.y + board.height * y + 40, {steps:4}); await page.mouse.up();
  }
  assert.deepEqual((await peek()).plan, before, "a locked layout isn't dragged about");

  await editor.locator("[data-aid=view]").click();
  await page.waitForFunction(() => { const c = document.querySelector(".house-editor").shadowRoot.querySelector("#e-3d canvas"); return c.width > 300; });

  await editor.locator("[data-aid=trace]").click();
  await editor.locator("[data-aid-file]").setInputFiles({name:"map.svg", mimeType:"image/svg+xml", buffer:Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"><rect width="400" height="300" fill="#456"/></svg>')});
  await page.waitForFunction(() => document.querySelector(".house-editor").shadowRoot.querySelector("image.trace"));
  const wide = () => page.evaluate(() => +document.querySelector(".house-editor").shadowRoot.querySelector("image.trace").getAttribute("width") / document.querySelector(".house-editor").editor.peek().s);
  assert.ok(Math.abs(await wide() - 10) < .01, "ten metres across until the ruler says otherwise");
  await editor.locator("[data-aid-do=ruler]").click();
  const scale = (await peek()).s, at = await editor.locator("svg.board").boundingBox();
  await page.mouse.click(at.x + at.width * .4, at.y + at.height * .5);
  await page.mouse.click(at.x + at.width * .4 + scale * 2, at.y + at.height * .5);
  await editor.locator("[data-aid-length]").fill("4");
  await editor.locator("[data-aid-do=scale]").click();
  assert.ok(Math.abs(await wide() - 20) < .3, `two metres marked as four makes it twice as big: ${await wide()}`);

  await editor.locator("[data-aid=restore]").click();
  await editor.locator("[data-aid-point='0']").click();
  assert.ok((await peek()).plan.rooms.some((room) => room.name === "Old kitchen"));
  await editor.locator("[data-e=undo]").click();
  assert.ok((await peek()).plan.rooms.some((room) => room.name === "Kitchen"));
}));

test("each part of the house can be switched off, and then does nothing", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await alive(page, ["working", "replay", "ground", "power", "sun"]);
  await page.waitForFunction(() => card._settings.settings.house.tariff);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  const button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector);
  await button("[data-fold]");
  await button("[data-lens-to=watch]");
  await page.waitForTimeout(500);
  const now = await page.evaluate(() => card._house.inspect());
  assert.deepEqual([now.works, now.power || null, now.laid, now.visits, now.sun.strong], [[], null, [], 0, 0]);
  assert.deepEqual(await page.evaluate(() => [Boolean(inHouse("[data-lens-to=power]:not([hidden])")), Boolean(inHouse("[data-visits]")), window.statistics || []]), [false, false, []]);
  // nor are their choices offered in the layout editor; what was chosen stays in the layout
  await page.evaluate(() => {edit();});
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const editor = page.locator(".house-editor");
  assert.equal(await editor.locator("[data-s=north]").count(), 0);
  assert.deepEqual(await page.evaluate(() => { const {plan} = document.querySelector(".house-editor").editor.peek(); return [plan.north, plan.items.find((item) => item.id === "telly").start]; }), [0, "script.tv_on"]);
}));

test("the layout editor sets the way the house faces and what a piece works with", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await alive(page);
  await page.waitForFunction(() => card._settings.settings.house.tariff);
  await page.evaluate(() => {edit();});
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
  assert.equal(await editor.locator("svg .compass").count(), 1);
  await editor.locator("[data-s=north]").selectOption("225");
  await editor.locator('[data-n="north:1"]').click();
  assert.equal((await peek()).plan.north, 230);
  await editor.locator("[data-e=undo]").click();
  assert.equal((await peek()).plan.north, 225, "it can be undone");
  await editor.locator("[data-mode=furniture]").click();
  const {P, s, ox, oy} = await peek(), telly = P.items.find((item) => item.id === "telly"), board = await editor.locator("svg.board").boundingBox();
  await page.mouse.click(board.x + ox + (telly.r[0] + telly.r[2]) / 2 * s, board.y + oy + (telly.r[1] + telly.r[3]) / 2 * s);
  assert.match(await editor.locator("#e-panel").innerText(), /Found by itself: Lounge TV/);
  await editor.locator("[data-s=device]").selectOption("none");
  assert.equal((await peek()).plan.items.find((item) => item.id === "telly").undevice, 1);
  await editor.locator("[data-s=device]").selectOption("media_player.salotto");
  await editor.locator("[data-s=start]").selectOption("");
  await editor.locator("[data-e=save]").click();
  await page.waitForFunction(() => window.saved);
  const kept = await page.evaluate(() => saved.plan), item = kept.items.find((row) => row.id === "telly");
  assert.deepEqual([kept.north, item.device, item.undevice, item.start], [225, "media_player.salotto", undefined, undefined]);
}));

test("a light is given its rooms in the layout editor, and lights every one of them", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await page.evaluate(async () => {
    const m = await import("/sentient_frontend/sentient-dashboard-house-plan.js"), plan = m.firstPlan(card._hass, m.inventory(card._hass, {lights:card._profile.lights}));
    const cook = plan.rooms.find((room) => room.area === "cucina"), [a, b, c, d] = cook.r;
    cook.r = [a, b, c, (b + d) / 2];
    plan.rooms.push({id:"dine", name:"Dining", f:cook.f, r:[a, (b + d) / 2, c, d], kind:"dining"});
    plan.rooms = plan.rooms.filter((room) => room.area !== "bagno");
    plan.openings = plan.openings.filter((opening) => plan.rooms.some((room) => room.id === opening.room));
    settings.house = {plan};
    for (const notify of subscribers) notify();
  });
  await page.waitForFunction(() => card._settings.settings.house.plan);
  await page.evaluate(() => {edit();});
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const editor = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek()), place = async (id) => (await peek()).plan.places[id];
  const cook = (await peek()).P.rooms.find((room) => room.area === "cucina").id, tick = (id, room) => editor.locator(`[data-light="${id}"][data-in="${room}"]`);
  const on = async ({room, p}) => { const {P, s, ox, oy} = await peek(), [a, b, c, d] = P.rooms.find((q) => q.id === room).r, board = await editor.locator("svg.board").boundingBox(); return [board.x + ox + (a + (c - a) * p[0]) * s, board.y + oy + (b + (d - b) * p[1]) * s]; };
  await editor.locator("[data-mode=things]").click();
  await page.mouse.click(...await on((await peek()).P.lamps.find((lamp) => lamp.id === "light.cucina")));
  assert(await tick("light.cucina", cook).isDisabled(), "its only room can't be taken away");
  await tick("light.cucina", "dine").check();
  assert.deepEqual([(await place("light.cucina")).room, (await place("light.cucina")).also.map((spot) => spot.room)], [cook, ["dine"]]);
  // each room has its own dot, dragged by itself
  const from = await on((await place("light.cucina")).also[0]);
  await page.mouse.move(...from); await page.mouse.down(); await page.mouse.move(from[0] + 20, from[1] + 12, {steps:4}); await page.mouse.up();
  let now = await place("light.cucina");
  assert(now.also[0].p[0] > .5 && now.also[0].p[1] > .5 && now.p[0] === .5, JSON.stringify(now));
  await tick("light.cucina", cook).uncheck();
  now = await place("light.cucina");
  assert.deepEqual([now.room, now.also], ["dine", undefined]);
  await editor.locator("[data-e=undo]").click();
  // dropped on a room it already lights, the two become one
  const back = await on((await place("light.cucina")).also[0]), to = await on({room:cook, p:[.3, .3]});
  await page.mouse.move(...back); await page.mouse.down(); await page.mouse.move(...to, {steps:4}); await page.mouse.up();
  now = await place("light.cucina");
  assert.deepEqual([now.room, now.also], [cook, undefined]);
  await editor.locator("[data-e=undo]").click();
  // a light in no room yet
  await editor.locator("[data-mode=things]").click();
  await editor.locator('[data-hang="light.bagno"]').click();
  assert((await place("light.bagno")).room);
  assert.equal(await editor.locator('[data-hang="light.bagno"]').count(), 0);
  // the same list from the room's own side; a room taken away leaves the light in its other ones
  await editor.locator("[data-mode=rooms]").click();
  await page.mouse.click(...await on({room:"dine", p:[.5, .5]}));
  await editor.locator("details.lit summary").click();
  await tick("light.salotto", "dine").check();
  assert.equal(await editor.locator("#e-lit").innerText(), String((await peek()).P.lamps.filter((lamp) => lamp.room === "dine" || lamp.also?.some((spot) => spot.room === "dine")).length));
  await editor.locator("[data-e=bin]").click();
  assert.deepEqual([(await place("light.cucina")).room, (await place("light.cucina")).also], [cook, undefined]);
  await editor.locator("[data-e=undo]").click();
  await editor.locator("[data-e=save]").click();
  await page.waitForFunction(() => window.saved);
  assert.deepEqual(await page.evaluate(() => saved.plan.places["light.cucina"].also.map((spot) => spot.room)), ["dine"]);

  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  assert.equal(await page.evaluate(() => card._house.inspect().lamps), (await page.evaluate(() => card._profile.lights)).length, "still one light, however many rooms it is in");
  await page.evaluate(() => {inHouse("[data-fold]").click();});
  await page.waitForFunction(() => {const i = card._house.inspect(); return !i.shut && i.cut === 0 && i.settled;});
  await page.evaluate(() => {inHouse('#tags [data-look="dine"]').click();});
  await page.waitForFunction(() => inHouse('[data-dim="light.cucina"], [data-flip="light.cucina"]'));
}));

test("after a restart a quiet room isn't moving, and an open door keeps its time", async () => withPage({width:1334, height:801}, async ({page, open}) => {
  // Keep elapsed minutes fixed even on slower software renderers.
  await page.clock.setFixedTime(new Date("2026-06-21T12:00:00Z"));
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

// The long recovery/back-off path is tested on the same clock-driven policy in
// frontend_house_density.test.cjs; the browser test above still verifies the real canvas and orb.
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

test("history follows the current house and guest mode, not an old request", async () => withPage({width:390, height:844}, async ({page, open}) => {
  await page.route("**/sentient-dashboard-holo.js*", route => route.abort());
  await open(true);
  await page.evaluate(() => {
    const stamp = new Date().toISOString(), h = card._hass;
    card.hass = {...h, states:{...h.states, "switch.guests":{entity_id:"switch.guests", state:"off", attributes:{friendly_name:"Guest mode"}, last_changed:stamp}},
      entities:{...h.entities, "switch.guests":{entity_id:"switch.guests", platform:"sentient", translation_key:"guest_mode"}}};
    window.putGuest = state => {
      const h = card._hass;
      card.hass = {...h, states:{...h.states, "switch.guests":{...h.states["switch.guests"], state}}};
    };
    window.deferHistory = true; window.pendingHistory = [];
    for (const notify of subscribers) notify();
  });
  await page.evaluate(() => card.shadowRoot.querySelector("[data-house]").click());
  await page.waitForFunction(() => card._house?.showing && pendingHistory.length === 1);
  await page.evaluate(() => putGuest("on"));
  await page.waitForFunction(() => card._house.inspect().guests);
  await page.evaluate(() => { pendingHistory.shift()({"light.cucina":[{s:"on",lu:Date.now()/1000-7200}]}); });
  await page.waitForTimeout(250);
  assert(!await page.evaluate(() => card._house.inspect().day), "an old reply must not restore the guest-hidden timeline");
  await page.evaluate(() => putGuest("off"));
  await page.waitForFunction(() => pendingHistory.length === 1, null, {timeout:6000});
  await page.evaluate(() => { pendingHistory.shift()({"light.cucina":[{s:"off",lu:Date.now()/1000-7200}]}); });
  await page.waitForFunction(() => card._house.inspect().day);
  await page.evaluate(() => { const slider = inHouse("#when"); slider.value = 1380; slider.dispatchEvent(new Event("input",{bubbles:true})); });
  assert(!await page.evaluate(() => card._house.inspect().live));
  await page.evaluate(() => putGuest("on"));
  await page.waitForFunction(() => card._house.inspect().guests);
  assert(await page.evaluate(() => card._house.inspect().live), "guest mode must return to live, not remain in the past");
  assert(!await page.evaluate(() => card._house.inspect().day));
  await page.evaluate(() => {putGuest("off");});
  await page.waitForFunction(() => pendingHistory.length === 1, null, {timeout:6000});
  await page.evaluate(() => {pendingHistory.shift()({});});
  await page.waitForFunction(() => card._house.inspect().day);
  // A newly selected temperature sensor changes the scope before the 30-minute cache expires.
  await page.evaluate(() => {
    const h = card._hass, id = "sensor.new_temp";
    card.hass = {...h, states:{...h.states, [id]:{entity_id:id,state:"20",attributes:{device_class:"temperature",unit_of_measurement:"°C"}}},
      entities:{...h.entities,[id]:{entity_id:id,area_id:"salotto"}},
      areas:{...h.areas,salotto:{...h.areas.salotto,temperature_entity_id:id}}};
    card._house.refresh();
  });
  await page.waitForFunction(() => pendingHistory.length === 1, null, {timeout:6000});
  assert(await page.evaluate(() => historyRequests.at(-1).includes("sensor.new_temp")));
  await page.evaluate(() => {pendingHistory.shift()({});});
  await page.waitForFunction(() => card._house.inspect().day);
  const count = await page.evaluate(() => historyRequests.length);
  await page.evaluate(() => card._house.refresh());
  await page.waitForTimeout(300);
  assert.equal(await page.evaluate(() => historyRequests.length),count,"unchanged refresh reuses current history");
}, true));

/* ---------- What else the house shows, and what can be done from it ---------- */
const twoRooms = {floors:[{id:"g", name:"Ground"}, {id:"u", name:"Up"}], hidden:[], cameras:[], places:{}, items:[], steady:[],
  rooms:[{id:"kitchen", name:"Kitchen", f:0, r:[0, 0, 4, 4], kind:"kitchen", area:"k"}, {id:"hall", name:"Hallway", f:0, r:[4, 0, 6, 4], kind:"hall", area:"h"},
    {id:"bed", name:"Bedroom", f:1, r:[0, 0, 4, 4], kind:"bedroom", area:"b"}, {id:"top", name:"Landing", f:1, r:[4, 0, 6, 4], kind:"hall", area:"t"}, {id:"yard", name:"Garden", f:0, r:[0, 4, 6, 9], kind:"garden", out:1}],
  openings:[{id:"front", name:"Front door", room:"hall", side:"N", at:.5, w:1, door:1}, {id:"in", name:"Kitchen door", room:"kitchen", side:"E", at:.5, w:1, door:1, inner:1},
    {id:"bd", name:"Bedroom door", room:"bed", side:"E", at:.5, w:1, door:1, inner:1}],
  stairs:[{id:"s", f:0, r:[4.2, 1, 5.2, 3.5], up:"N"}]};

test("music is where it plays, and is only moved between speakers that can hand it over", async () => {
  const {playersOf, musicOf, handover} = await module$("more");
  const player = (state, more = {}) => ({state, attributes:{friendly_name:"Speaker", ...more}});
  const hass = {states:{"media_player.k":player("playing", {supported_features:524288}), "media_player.k2":player("playing", {media_title:"A song"}), "media_player.h":player("idle"), "media_player.b":player("idle", {supported_features:524288}),
    "media_player.tv":player("playing", {device_class:"tv"}), "media_player.away":player("playing")}, services:{music_assistant:{transfer_queue:{}}},
  entities:{"media_player.k":{area_id:"k", platform:"esphome"}, "media_player.k2":{area_id:"k", platform:"music_assistant"}, "media_player.h":{area_id:"h", platform:"music_assistant"}, "media_player.b":{area_id:"b", platform:"esphome"}, "media_player.tv":{area_id:"h"}}, devices:{}};
  const players = playersOf(hass, twoRooms), playing = musicOf(hass, players);
  assert.deepEqual(players.map((row) => row.id).sort(), ["media_player.b", "media_player.h", "media_player.k", "media_player.k2"], "a television, and a speaker in no room, aren't in it");
  assert.deepEqual([...playing].map(([room, row]) => [room, row.id, row.title]), [["kitchen", "media_player.k2", "A song"]], "the one that knows the song speaks for the room");
  assert.deepEqual(Object.values(handover(hass, playing.get("kitchen"), players, "hall")).map((v) => v.id || v), ["media_player.h", "queue"]);
  assert.equal(handover(hass, playing.get("kitchen"), players, "bed"), null);
  assert.equal(handover(hass, players.find((row) => row.id === "media_player.k"), players, "bed").how, "join");
  assert.deepEqual(playersOf(hass, {...twoRooms, hidden:["media_player.k"]}).map((row) => row.id).includes("media_player.k"), false);
});

test("what is left on: the open door first, bedrooms left alone at night, and what may stay on never named", async () => {
  const {leftOn} = await module$("more");
  const now = {open:[{id:"d", name:"Back door", room:"kitchen", door:1, minutes:3}, {id:"w", name:"Bedroom window", room:"bed", minutes:9}], lamps:[{id:"light.k", name:"Kitchen", room:"kitchen"}, {id:"light.b", name:"Bed", room:"bed"}],
    works:[{id:"switch.kettle", name:"Kettle", room:"kitchen", kind:"kettle", piece:"p1", can:true}], things:[{id:"switch.fridge", name:"Fridge", room:"kitchen"}], music:[{id:"media_player.k", name:"Radio", room:"kitchen"}]};
  assert.deepEqual(leftOn({...twoRooms, steady:["switch.fridge"]}, now).map((row) => [row.id, row.kind]), [["d", "open"], ["w", "open"], ["switch.kettle", "hot"], ["light.k", "light"], ["light.b", "light"], ["media_player.k", "music"]]);
  assert.deepEqual(leftOn(twoRooms, now, true).map((row) => row.id), ["d", "switch.kettle", "light.k", "switch.fridge", "media_player.k"]);
  assert.deepEqual(leftOn(twoRooms, {}), []);
});

test("the way out follows the doors and the stairs that are drawn, and says when it had to guess", async () => {
  const {waysOut, hazardsOf} = await module$("more");
  const ways = Object.fromEntries(waysOut(twoRooms).map((way) => [way.room, way]));
  assert.deepEqual(Object.keys(ways).sort(), ["bed", "hall", "kitchen", "top"]);
  assert(Object.values(ways).every((way) => way.exit === "front" && !way.unsure));
  assert.deepEqual([...new Set(ways.bed.steps.map((step) => step.f))], [1, 0], "down the stairs");
  const guess = waysOut({...twoRooms, openings:twoRooms.openings.filter((o) => o.id !== "in")}).find((way) => way.room === "kitchen");
  assert.equal(guess.unsure, true, "no door is drawn between the kitchen and the hall");
  assert.deepEqual(waysOut({...twoRooms, openings:[]}), []);
  const alarm = (device_class, state, friendly_name) => ({state, attributes:{device_class, friendly_name}});
  const hass = {states:{"binary_sensor.a":alarm("smoke", "on", "Kitchen smoke"), "binary_sensor.b":alarm("smoke", "off", "Hall smoke"), "binary_sensor.c":alarm("moisture", "on", "Kitchen leak"), "binary_sensor.d":alarm("moisture", "on", "Plant soil"), "binary_sensor.e":alarm("door", "on", "Door")}, entities:{}, devices:{}};
  assert.deepEqual(hazardsOf(hass, twoRooms).map((row) => [row.id, row.kind, row.room]), [["binary_sensor.a", "smoke", "kitchen"], ["binary_sensor.c", "water", "kitchen"]]);
});

test("the moon is where it really is and as full as it is, and what is in the sky keeps to its own side and is never lost behind the roof", async () => {
  const {sunAt, moonAt} = await module$("live"), {skyBand, inSky, moonShape, cloudsOf, skyOf} = await module$("more");
  // over Iceland on 12 August 2026 the moon was in front of the sun
  const when = Date.parse("2026-08-12T17:46:00Z"), sun = sunAt(when, 65.2, -25.2), moon = moonAt(when, 65.2, -25.2);
  assert(Math.abs(sun.up - moon.up) < 1.6 && Math.abs(sun.round - moon.round) < 1.6 && moon.lit < .001, JSON.stringify([sun, moon]));
  assert(moonAt(Date.parse("2026-12-24T01:28:00Z"), 51.5, 0).lit > .999, "full");
  const last = moonAt(Date.parse("2026-12-30T19:00:00Z"), 51.5, 0); assert(Math.abs(last.phase - .75) < .01, "last quarter");
  const box = [100, 200, 900, 450], band = skyBand(box, 40, 190, 20), at = (round, turned, up = 30) => inSky({up, round}, 180, turned, band.box, band.radius);
  assert(at(90, 0)[0] !== at(270, 0)[0] && Math.abs(at(90, 0)[0] + at(270, 0)[0] - 1000) < .01, "one side in the morning, the other at night");
  assert(Math.abs(at(180, 0)[0] - 500) < .01 && Math.abs(at(180, Math.PI / 2)[0] - 500) > 300, "it goes round as the house is turned");
  assert(at(90, 0, 60)[1] < at(90, 0, 10)[1], "higher at noon in June");
  assert(at(180, 0, 5)[1] + band.radius * 2.4 < 190, "whole sun above the roof");
  for (let round = 0; round < 360; round += 15) for (const up of [0, 20, 90]) { const [x, y] = at(round, .6, up); assert(x - band.radius * 2.4 >= 100 - 1e-6 && x + band.radius * 2.4 <= 900 + 1e-6 && y - band.radius * 2.4 >= 40 - 1e-6 && y + band.radius * 2.4 <= 182 + 1e-6); }
  assert.notEqual(moonShape(.1, 24, false), moonShape(.9, 24, false));
  assert.equal(moonShape(.1, 24, false).replace(/ /g, ""), moonShape(.9, 24, true).replace(/ /g, ""), "the other way round in the south");
  assert.deepEqual([cloudsOf(0).length, cloudsOf(skyOf("cloudy").cloud).length, cloudsOf(skyOf("partlycloudy").cloud).length, skyOf("rainy", {cloud_coverage:10}).cloud], [0, 5, 3, .85]);
});

test("sky stays above the highest part of a multi-level house, including the full sun and moon", async () => {
  const {skyBand, inSky, cloudPlaces} = await module$("more");
  for (const [box, ceiling, roofTop, preferred] of [
    [[100, 210, 900, 700], 100, 190, 22],
    [[14, 250, 374, 600], 198, 232, 15],
    [[100, 130, 900, 400], 80, 95, 15],
  ]) {
    const band = skyBand(box, ceiling, roofTop, preferred), floor = Math.min(roofTop, box[1]);
    assert(band.radius > 0 && band.radius <= preferred);
    // Low sun on either side, every rotation; the complete visible element stays in the sky.
    for (let turn = 0; turn < Math.PI * 2; turn += .3) {
      for (const round of [0, 45, 90, 180, 270]) for (const up of [0, 10, 60, 90]) {
        const [x, y] = inSky({up, round}, 180, turn, band.box, band.radius);
        const extent = band.radius * 2.4;
        assert(x - extent >= box[0] - 1e-6 && x + extent <= box[2] + 1e-6);
        assert(y - extent >= ceiling - 1e-6 && y + extent <= floor - 8 + 1e-6, JSON.stringify({y,extent,ceiling,floor}));
      }
    }
    const first = inSky({up:5, round:90}, 180, 0, band.box, band.radius);
    for (const {y, wide, clear} of cloudPlaces(1, box, ceiling, () => band.box[3], 92, first, band.radius)) {
      if (clear) assert(y + wide * .19 < floor && y - wide * .2 >= ceiling - 1e-6);
    }
  }
  assert.equal(skyBand([100, 130, 900, 400], 120, 125, 22).radius, 0, "hide when no space remains");
});

test("clouds go over the house and never behind it", async () => {
  const {cloudPlaces} = await module$("more");
  const ridge = (x) => 260 + Math.abs(x - 500) * .35, box = [100, 60, 900, 700], places = (roof, first = null) => cloudPlaces(1, box, 20, roof, 150, first, 30);
  for (const first of [null, [300, 180], [500, 250]]) {
    const set = places(ridge, first);
    assert(set.filter((one) => one.clear).length >= 3, JSON.stringify(set));
    for (const {x, y, wide, clear} of set) if (clear) for (const k of [-.4, -.2, 0, .2, .4]) assert(y + wide * .19 < ridge(x + wide * k), `under the roof at ${x}`);
    assert(set.every(({y, wide, clear}) => !clear || y - wide * .2 >= 19.9), "and under the top of the sky");
  }
  assert(places(() => 72).every(({wide, clear}) => !clear || wide < 150), "smaller where there is less room");
  assert(places(() => 40).every(({clear}) => !clear), "and none where there isn't any");
});

test("the weather, the time of year and heat getting out are only what is really so", async () => {
  const {skyOf, seasonOf, escaping} = await module$("more");
  assert.deepEqual([skyOf("pouring").rain, skyOf("snowy").snow, skyOf("sunny").rain, skyOf(undefined).wind], [1, 1, 0, 0]);
  assert(skyOf("sunny", {wind_speed:40, wind_speed_unit:"mph"}).wind === 1 && skyOf("sunny", {wind_speed:10, wind_speed_unit:"km/h"}).wind === 0);
  assert.deepEqual([skyOf("sunny", {}, 30).night, skyOf("sunny", {}, -20).night], [0, 1]);
  const on = (text, ...where) => seasonOf(new Date(text), ...where).is;
  assert.deepEqual([on("2026-12-20T12:00"), on("2026-10-30T12:00"), on("2026-04-10T12:00"), on("2026-04-10T12:00", -35), on("2026-04-10T12:00", 5), on("2026-01-20T12:00")], ["christmas", "halloween", "blossom", "leaves", "", ""]);
  const window$ = (room, minutes, inner) => ({opening:{room, inner}, minutes});
  assert.equal(escaping(twoRooms, [window$("kitchen", 5), window$("kitchen", 1), window$("bed", 5), window$("kitchen", 9, 1)], new Set(["kitchen"])).length, 1);
  assert.equal(escaping(twoRooms, [window$("kitchen", 5), window$("bed", 5)], true).length, 2);
});

/* the same home with music in the kitchen, a voice in the living room, a smoke alarm, and Sentient's own sensors */
const busy = async (page, off = [], waitBaked = true) => {
  await alive(page, off);
  await page.evaluate(() => {
    const stamp = new Date().toISOString(), states = {...card._hass.states}, entities = {...card._hass.entities};
    const add = (id, state, attributes, entity = {}) => { states[id] = {entity_id:id, state, attributes, last_changed:stamp, last_updated:stamp}; entities[id] = {entity_id:id, ...entity}; };
    add("media_player.kitchen", "playing", {friendly_name:"Kitchen speaker", media_title:"A song", volume_level:.3}, {area_id:"cucina", platform:"music_assistant"});
    add("media_player.lounge", "idle", {friendly_name:"Lounge speaker"}, {area_id:"salotto", platform:"music_assistant"});
    add("assist_satellite.lounge", "idle", {friendly_name:"Lounge satellite"}, {area_id:"salotto"});
    add("binary_sensor.smoke", "off", {friendly_name:"Kitchen smoke alarm", device_class:"smoke"}, {area_id:"cucina"});
    add("switch.guests", "off", {friendly_name:"Guest mode"}, {platform:"sentient", translation_key:"guest_mode"});
    add("sensor.health", "1", {issues:[{kind:"battery", name:"Door battery", level:7, entity_id:"sensor.door_battery"}]}, {platform:"sentient", translation_key:"health"});
    states["light.cucina"] = {...states["light.cucina"], attributes:{...states["light.cucina"].attributes, supported_color_modes:["hs"], color_mode:"hs", hs_color:[30, 80]}};
    const kitchen = settings.house.plan.rooms.find((room) => room.name === "Kitchen");
    settings.house.plan.places = {...settings.house.plan.places, "light.cucina":{room:kitchen.id, p:[.3, .6]}};
    settings.house.speech_targets = ["assist_satellite.lounge"];
    window.sent = []; window.asks = []; window.kept = {}; window.speechReply = {spoken:true, speakers:["assist_satellite.lounge"], reason:"spoken"};
    const base = card._hass.callWS;
    window.more = {services:{music_assistant:{transfer_queue:{}}}, callService:async (domain, service, data) => { sent.push([domain, service, data]); },
      callWS:async (msg) => {
        asks.push(msg.type);
        if (msg.type === "sentient/house/extras") return {jobs:[{name:"Clean the filter", why:"due", entity_id:"switch.kettle"}], routines:[{id:"Film night", kind:"routine", name:"Film night", unsure:1, changes:[{entity_id:"light.salotto", state:"on", brightness_pct:20}, {entity_id:"light.cucina", state:"off"}]}]};
        if (msg.type === "sentient/house/say") { sent.push(msg); return window.speechReply; }
        if (msg.type === "sentient/house/note") { asks.push(msg); return {note:{id:"n1", text:msg.text, source:"house", links:["house:" + msg.room]}}; }
        if (msg.type === "frontend/get_user_data") return {value:kept[msg.key] ?? null};
        if (msg.type === "frontend/set_user_data") { kept[msg.key] = msg.value; return null; }
        return base(msg);
      }};
    window.put = (id, state) => { card.hass = {...card._hass, states:{...card._hass.states, [id]:{...card._hass.states[id], state, last_changed:new Date().toISOString()}}}; };
    card.hass = {...card._hass, ...more, states, entities};
    for (const notify of subscribers) notify();
  });
  await page.waitForFunction(() => card._settings.settings.house.tariff);
  await page.locator("[data-house]").click();
  await page.waitForFunction((bake) => card._house?.showing && (!bake || card._house.inspect().baked),waitBaked);
};
const PARTS = ["working", "checks", "troubles", "points", "weather", "seasons", "music", "moods", "closer", "idle", "notes", "safety", "routines", "talk", "guests", "why", "story"];
const middle = (page, selector) => page.evaluate((selector) => { const b = inHouse(selector).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }, selector);

test("music is slid to another room, a held lamp has colours, and two taps step inside without switching anything", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  const look = () => page.evaluate(() => card._house.inspect()), sent = () => page.evaluate(() => window.sent.splice(0));
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.waitForFunction(() => inHouse('#tags [data-sound="media_player.kitchen"]')?.offsetWidth && card._house.inspect().settled);
  const from = await middle(page, '#tags [data-sound="media_player.kitchen"]'), to = await middle(page, '#tags [data-look][aria-label="Living room"]');
  await page.mouse.move(...from);
  await page.mouse.down();
  await page.mouse.move(from[0] + 30, from[1] + 20, {steps:3});
  await page.mouse.move(to[0], to[1] + 14, {steps:4});
  assert.equal(await page.evaluate(() => inHouse("#ghost").hidden), false);
  await page.mouse.up();
  assert.deepEqual(await sent(), [["music_assistant", "transfer_queue", {source_player:"media_player.kitchen", entity_id:"media_player.lounge"}]]);

  const lamp = await middle(page, '[data-flip="light.cucina"]');
  await page.mouse.move(...lamp);
  await page.mouse.down();
  await page.waitForFunction(() => card._house.inspect().card === "light.cucina");
  await page.mouse.up();
  await page.mouse.click(...await middle(page, "#card [data-hue], #card [data-tint]"));
  const [[domain, service, data]] = await sent();
  assert.deepEqual([domain, service, data.entity_id, Boolean(data.hs_color || data.color_temp_kelvin || data.rgb_color)], ["light", "turn_on", "light.cucina", true]);
  await page.mouse.click(...await middle(page, '#card [data-card=""]'));

  // the two taps are given their times here, so a slow machine can't make two single taps of them
  const spot = await middle(page, '#tags [data-look][aria-label="Kitchen"]');
  const tapped = await page.evaluate(([x, y]) => {
    const canvas = inHouse("#house");
    for (let i = 0; i < 2; i++) for (const type of ["pointerdown", "pointerup"]) canvas.dispatchEvent(new PointerEvent(type, {pointerId:1, isPrimary:true, clientX:x, clientY:y + 14, bubbles:true}));
    const {near, focus} = card._house.inspect();
    return {near, focus};
  }, spot);
  assert.deepEqual(tapped, {near:true, focus:"Kitchen"});
  await page.waitForTimeout(400);
  assert.deepEqual((await sent()).filter(([kind]) => kind === "light"), []);
  assert.equal((await look()).near, true);
}));

test("More: what is left on, what needs seeing to, a routine tried first, views kept, and words for a room", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  const look = () => page.evaluate(() => card._house.inspect()), button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector), sent = () => page.evaluate(() => window.sent.splice(0));
  await button("[data-fold]");
  await button("[data-lens-to=more]");
  await page.waitForFunction(() => inHouse("[data-tool=try]"));
  const above = await page.evaluate(() => Math.min(...[...card._house.el.shadowRoot.querySelectorAll("#shelf .on-item u")].map((one) => one.getBoundingClientRect().top)) - inHouse("#shelf").getBoundingClientRect().top);
  assert(above >= 20, `the row scrolls sideways, so what sticks out of it is cut: the glow needs room above it (${above})`);
  await button("[data-tool=leave]");
  let rows = (await look()).rows.map((row) => row.id);
  assert(["binary_sensor.back", "light.cucina", "media_player.kitchen"].every((id) => rows.includes(id)), rows.join());
  assert.deepEqual(await sent(), [], "looking switches nothing");
  await button(`[data-row="${rows.indexOf("light.cucina")}"]`);
  assert.deepEqual((await sent()).map(([kind, does, data]) => [kind, does, data.entity_id]), [["light", "turn_off", "light.cucina"]]);
  assert(!(await look()).rows.some((row) => row.id === "light.cucina"));
  await button('[data-tool=""]');
  await button("[data-tool=trouble]");
  assert.deepEqual((await look()).rows.map((row) => row.name), ["Door"]);
  await button('[data-tool=""]');
  await button("[data-tool=jobs]");
  await button('[data-row="0"]');
  assert.deepEqual(await sent(), [], "a job is only done on the second tap");
  await button('[data-row="0"]');
  assert.deepEqual(await sent(), [["sentient", "maintenance_done", {job:"Clean the filter"}]]);

  await button('[data-tool=""]');
  await button("[data-tool=try]");
  await button('[data-pretend="0"]');
  assert.equal((await look()).pretend, "Film night");
  assert.match(await page.evaluate(() => inHouse("#voice").textContent), /only a preview.*can’t be shown/);
  await button("[data-carry]");
  assert.deepEqual(await sent(), []);
  await button("[data-carry]");
  assert.deepEqual(await sent(), [["sentient", "run_routine", {name:"Film night"}]]);

  await button("[data-lens-to=warmth]");
  await button("[data-lens-to=more]");
  await button("[data-tool=views]");
  await button("[data-keep]");
  assert.deepEqual(await page.evaluate(() => [card._house.inspect().views, kept.sentient_house_views[0].lens]), [["Warmth"], "warmth"]);
  await button('[data-view="0"]');
  assert.equal((await look()).lens, "warmth");

  await button("[data-lens-to=light]");
  await button('[data-look][aria-label="Living room"]');
  await page.waitForFunction(() => inHouse("[name=say]") && inHouse("[name=pin]"));
  const write = (name, text) => page.evaluate(([name, text]) => { const input = inHouse(`[name=${name}]`); input.value = text; input.form.requestSubmit(); }, [name, text]);
  await write("say", "Tea is ready");
  assert.deepEqual(await sent(), [{type:"sentient/house/say", area:"salotto", text:"Tea is ready"}]);
  await write("pin", "The bulb is a GU10");
  await page.waitForFunction(() => /The bulb is a GU10/.test(inHouse("#open").textContent));
  assert.equal(await page.evaluate(() => asks.find((msg) => msg.type === "sentient/house/note").text), "The bulb is a GU10");
}));

test("smoke opens the house at once, somebody at the gate turns it only when it is let be, and guests see theirs", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  const look = () => page.evaluate(() => card._house.inspect());
  await page.evaluate(() => put("binary_sensor.gate", "on"));
  await page.waitForTimeout(300);
  assert.equal((await look()).alert, null, "somebody touched it a moment ago");
  await page.evaluate(() => { put("binary_sensor.gate", "off"); const real = Date.now; Date.now = () => real() + 60000; put("binary_sensor.gate", "on"); });
  await page.waitForFunction(() => card._house.inspect().alert?.name === "Side gate");
  await page.evaluate(() => put("binary_sensor.smoke", "on"));
  await page.waitForFunction(() => card._house.inspect().danger.length);
  const now = await look();
  assert.deepEqual([now.alert, now.tool, now.shut, now.routes > 0], [null, "exit", false, true]);
  assert.match(await page.evaluate(() => inHouse("#voice").textContent), /Kitchen smoke alarm.*Get out/);
  await page.evaluate(() => { put("binary_sensor.smoke", "off"); put("switch.guests", "on"); });
  await page.waitForFunction(() => card._house.inspect().guests && !card._house.inspect().danger.length);
  const guest = await look();
  assert.deepEqual([guest.players, guest.works.filter((work) => work.id === "media_player.salotto")], [[], []]);
  assert.deepEqual(await page.evaluate(() => [...card._house.el.shadowRoot.querySelectorAll("[data-lens-to]")].filter((one) => !one.hidden).map((one) => one.dataset.lensTo)), ["light", "warmth"], "no cameras, no visits, no memories");
  assert(guest.lamps > 0);
}));

test("every one of the newer parts can be switched off, and then asks for nothing and shows nothing", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page, PARTS);
  const button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector);
  await button("[data-fold]");
  await page.evaluate(() => { put("binary_sensor.smoke", "on"); const real = Date.now; Date.now = () => real() + 60000; put("binary_sensor.gate", "on"); });
  await page.waitForTimeout(400);
  const now = await page.evaluate(() => card._house.inspect());
  assert.deepEqual([now.alert, now.danger, now.routes, now.players, now.playing, now.season.is, now.sky.rain, now.leaks, now.idling, now.views], [null, [], 0, [], [], "", 0, [], false, []]);
  assert.equal(await page.evaluate(() => inHouse("[data-lens-to=more]:not([hidden])")), null, "there is nothing left under More");
  await button("[data-lens-to=watch]");
  assert.equal(await page.evaluate(() => inHouse("[data-why]")), null, "an open door is only an open door");
  assert.deepEqual(await page.evaluate(() => asks.filter((type) => /house\/(why|story|voice)/.test(type))), []);
  await button("[data-lens-to=light]");
  await button('[data-look][aria-label="Living room"]');
  await page.waitForFunction(() => card._house.inspect().focus === "Living room");
  assert.deepEqual(await page.evaluate(() => ["[name=say]", "[name=pin]", "[data-mood]", "[data-near]", "[data-sound]"].filter((selector) => inHouse("#open " + selector))), []);
  assert.deepEqual(await page.evaluate(() => asks.filter((type) => typeof type !== "string" || /house\/extras|house\/note|user_data/.test(type))), []);
}));

test("a tree whose lights are in no room is drawn, and lights the room it stands in", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  const said = [];
  page.on("console", (line) => { if (line.type() === "error" && /NaN/.test(line.text())) said.push(line.text()); });
  await busy(page);
  await page.evaluate(() => {
    const plan = settings.house.plan, [a, b] = plan.rooms.find((room) => room.name === "Living room").r;
    settings.house.plan = {...plan, items:[...plan.items, {id:"xmas", kind:"tree", f:plan.rooms.find((room) => room.name === "Living room").f, r:[a + .2, b + .2, a + .9, b + .9], device:"light.tree"}]};
    const stamp = new Date().toISOString();
    card.hass = {...card._hass, states:{...card._hass.states, "light.tree":{entity_id:"light.tree", state:"on", attributes:{friendly_name:"Christmas tree", supported_color_modes:["onoff"]}, last_changed:stamp, last_updated:stamp}},
      entities:{...card._hass.entities, "light.tree":{entity_id:"light.tree"}}};
    for (const notify of subscribers) notify();
  });
  await page.waitForFunction(() => {const i = card._house.inspect(); return i.baked && i.settled && i.works.some((work) => work.piece === "xmas" && work.on);});
  await page.evaluate(() => {inHouse("[data-fold]").click();});
  await page.waitForFunction(() => {const i = card._house.inspect(); return !i.shut && i.cut === 0 && i.settled;});
  assert.deepEqual(said, []);
}));

test("a doorbell camera's noise isn't somebody ringing, but its bell is", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  await page.evaluate(() => {
    const stamp = new Date().toISOString(), ids = ["binary_sensor.front_door_doorbell_noise", "binary_sensor.front_door_doorbell_tamper_detection", "binary_sensor.cameras_front_door_doorbell_doorbell", "binary_sensor.porch_doorbell_pressed"];
    card.hass = {...card._hass, states:{...card._hass.states, ...Object.fromEntries(ids.map((id) => [id, {entity_id:id, state:"off", attributes:{friendly_name:id.slice(14)}, last_changed:stamp, last_updated:stamp}]))},
      entities:{...card._hass.entities, ...Object.fromEntries(ids.map((id) => [id, {entity_id:id}]))}};
    for (const notify of subscribers) notify();
    const real = Date.now; Date.now = () => real() + 60000;
  });
  await page.waitForTimeout(500);
  for (const id of ["binary_sensor.front_door_doorbell_noise", "binary_sensor.front_door_doorbell_tamper_detection"]) await page.evaluate((id) => put(id, "on"), id);
  await page.waitForTimeout(400);
  assert.equal(await page.evaluate(() => card._house.inspect().alert), null);
  await page.evaluate(() => put("binary_sensor.cameras_front_door_doorbell_doorbell", "on"));
  await page.waitForFunction(() => /somebody rang the bell/.test(inHouse("#voice").textContent));
  assert.match(await page.evaluate(() => inHouse("#voice").textContent), /^[A-Z]/, "a name that starts the line starts with a capital");
}));

for (const width of [1520, 1779, 1920]) test(`every view's name fits on its own button at ${width} wide`, async () => withPage({width, height:1068}, async ({page, open}) => {
  await open(true);
  await busy(page);
  const wrong = await page.evaluate(() => {
    const buttons = [...card._house.el.shadowRoot.querySelectorAll("#lens button")].filter((one) => !one.hidden), boxes = buttons.map((one) => one.getBoundingClientRect());
    const foot = [...card._house.el.shadowRoot.querySelectorAll("#lens,#ask,#modes")].map((one) => one.getBoundingClientRect());
    if (buttons.length !== 6) return ["not every view is showing", buttons.length];
    const words = (one) => { const range = document.createRange(); range.selectNodeContents(one.lastElementChild); return range.getBoundingClientRect(); };   // the words themselves: their box can be squeezed smaller
    return [...buttons.flatMap((one, i) => words(one).right > boxes[i].right - 8 ? [one.textContent] : []), ...foot.flatMap((one, i) => i && one.left < foot[i - 1].right ? ["row " + i] : [])];
  });
  assert.deepEqual(wrong, []);
}));

/* ---------- "Why?" and the story of your day ---------- */
test("somebody on foot goes round what stands there, in by the gate, up the steps and to the door that opened", async () => {
  const {footpaths, walkPast} = await module$("ground"), {partWay, within} = await module$("story");
  const fan = [[0, 0], [-4, 8], [4, 8]];
  assert.deepEqual([within([0, 4], fan), within([4, 2], fan), within([0, -1], fan)], [true, false, false]);
  // a house 10 m wide with a higher terrace behind it, steps down on the right, a shed on the left, and a gate at the far end
  const home = {rooms:[{id:"in", f:0, r:[0, 0, 10, 6]}, {id:"yard", f:0, out:1, r:[0, 6, 10, 26]}, {id:"low", f:0, out:1, of:"yard", up:-.5, r:[0, 10, 10, 26]}],
    items:[{id:"hut", kind:"shed", f:0, r:[0, 12, 6, 16]}, {id:"up", kind:"steps", f:0, r:[7, 9.9, 8, 10.9]}]};
  const path = footpaths(home, 0, [[3, 26, 1]]), gate = {p:[3, 26]}, door = {p:[1, 6.45]}, street = {p:[8, 29]};
  const steps = (way) => Array.from({length:401}, (_, i) => partWay(way, i / 400)), hit = (way, [a, b, c, d]) => steps(way).some(([x, z]) => x > a && x < c && z > b && z < d);
  assert.deepEqual(path([1, 20], [9, 20]), [[1, 20], [9, 20]], "a clear way is straight");
  assert(!hit(path([5, -3], [5, 8]), [0, 0, 10, 6]), "never through the house");
  const {way, marks} = walkPast([street, gate, {p:[8, 14], seen:(p) => within(p, [[5, 12], [10, 12], [10, 22], [5, 22]])}, {p:[9.5, 7], seen:(p) => within(p, [[0, 6], [10, 6], [10, 11], [0, 11]])}, door], path);
  assert(!hit(way, [0, 0, 10, 6]) && !hit(way, [0, 12, 6, 16]), "round the shed and not through the wall");
  assert(steps(way).filter(([, z], i, all) => i && z < 10 !== all[i - 1][1] < 10).every(([x]) => x > 6.7 && x < 8.3), "up by the steps, not over the edge");
  assert(steps(way).filter(([x, z]) => x > 6.7 && x < 8.3 && z > 10.1 && z < 10.7).every(([x]) => x > 7.2 && x < 7.8), "by the middle of them, not along their edge");
  assert(steps(way).filter(([, z], i, all) => i && z < 26 !== all[i - 1][1] < 26).every(([x]) => x > 2.2 && x < 3.8), "in through the gate, not over the fence");
  assert.deepEqual([way[0], way.at(-1), marks.length], [street.p, door.p, 5]);
  assert(!steps(way).some(([x, z]) => x > 9 && z < 9), "a camera is passed as soon as it can see them: no detour to the middle of its view");
  assert.deepEqual(walkPast([{p:[1, 20]}, {p:[5, 24], seen:() => false}, {p:[9, 20]}], path).way, [[1, 20], [5, 24], [9, 20]], "one that saw them somewhere else is gone to");
  // nothing round it but walls: it still answers
  assert.equal(footpaths({rooms:[], items:[]})([0, 0], [3, 0]).length, 2);
});

test("the story waits for its voice, starts with the recorded words, and says only what it was given", async () => {
  const {createStory, storySays, whySays, lasts} = await module$("story"), shown = [], asked = [], played = [];
  global.Audio = class { constructor(src) { this.src = src; played.push(this); } play() { return Promise.resolve(); } pause() { this.paused = true; } removeAttribute() {} };
  const moments = () => [{at:"2026-12-20T10:00:00Z", kind:"visitor", say:"The post came."}, {at:"2026-12-20T11:00:00Z", kind:"open", say:"The door opened."}];
  let better;
  const story = createStory({address:(path) => path, show:(m) => shown.push(m?.say || null), changed() {}, ask:async (msg) => {
    asked.push(msg);
    if (msg.type === "sentient/house/voice") return {url:"/voice/" + msg.text};
    if (msg.words) { await new Promise((done) => { better = done; }); return {worded:true, moments:moments().map((m) => ({...m, say:m.say + " Better."}))}; }
    return {periods:[{id:"out0", kind:"out", name:"Sam"}], period:"out0", counts:{visitors:1}, moments:moments(), quiet:false};
  }});
  const settle = () => new Promise((done) => setTimeout(done, 5)), pass = (seconds) => { for (let i = 0; i < seconds * 10; i++) story.tick(.1); };
  story.open(); await settle();
  assert.deepEqual(asked.filter((msg) => msg.words).length, 1, "the wording is asked for once");
  pass(4);
  assert.equal(story.now.i, -1, "a little longer for the wording");
  better(); await settle(); pass(1); await settle();
  assert.deepEqual([story.now.i, shown.at(-1), played.at(-1).src], [0, "The post came. Better.", "/voice/The post came. Better."]);
  pass(20);
  assert.equal(story.now.i, 0, "it doesn't talk over itself");
  played.at(-1).onended(); pass(.2); await settle();
  assert.equal(story.now.i, 1);
  story.pause(); played.at(-1).onended(); pass(60);
  assert.equal(story.now.i, 1, "paused is paused");
  story.pause(false); await settle();   // it had hardly begun: the line is said again
  played.at(-1).onended(); pass(20);
  assert.equal(story.now.i, 2);
  assert.match(storySays(story.now, {clockAt:String, picture:String, why:true}), /Play it again/);
  story.go(0); await settle(); story.close();
  assert(played.at(-1).paused && story.now === null, "closing it stops the voice");

  // asleep: silent until somebody asks for sound. No AI: the recorded words
  const night = createStory({address:String, show() {}, changed() {}, ask:async (msg) => { if (msg.words) throw Error("no AI"); return {periods:[{id:"night", kind:"night"}], period:"night", moments:moments(), quiet:true}; }}), before = played.length;
  await night.open(); await settle(); pass.call(null, 0);
  for (let i = 0; i < 40; i++) night.tick(.1);
  await settle();
  assert.deepEqual([night.now.i, night.now.moments[0].say, night.now.sound, played.length - before], [0, "The post came.", false, 0]);
  assert(lasts("one two three", false) >= 4 && lasts("word ".repeat(200), true) <= 16);
  delete global.Audio;

  const plain = (html) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
  assert.match(plain(whySays({title:"Shed", row:{uses:[]}}, String)), /Nothing is on record.*Nothing in Sentient listens/);
  assert.match(plain(whySays({title:"Gate", row:{saw:"A person.", did:[{kind:"held", text:"Somebody is here", note:"hushed"}]}}, String)), /What it saw A person\. What it did It kept this to itself “Somebody is here” hushed Why No reason was written down/);
  assert(!whySays({title:"<img>", row:{saw:"<b>x</b>"}}, String).includes("<img>"));
});

test("a successful story refresh cannot replay a moment removed between requests", async () => {
  const {createStory} = await module$("story");
  const shown = [];
  let refresh;
  const old = {at:"2026-12-20T10:00:00Z", kind:"visitor", saw:"A private visitor", say:"A private visitor"};
  const story = createStory({ask:async(msg) => {
    if (msg.words) return new Promise((resolve) => { refresh = resolve; });
    return {period:"today", periods:[{id:"today", name:"Former outing"}], counts:{visitors:1}, moments:[old], quiet:true};
  }, address:String, show:m=>shown.push(m?.say || null), changed() {}});
  const started=story.open();
  await new Promise(r=>setTimeout(r,5));
  assert.equal(story.now.moments.length,1);
  refresh({period:"today",periods:[{id:"today"}],counts:{visitors:0},moments:[],worded:false});
  await started;
  assert.equal(story.now.moments.length,0);
  assert.equal(story.now.counts.visitors,0);
  assert.equal(story.now.i,-1);
  assert.equal(shown.at(-1),null);
  assert.doesNotMatch(JSON.stringify(story.now),/private visitor|Former outing/);
  story.close();
});

/* a home whose records say somebody came while Sam was out */
const lived = async (page, more = {}) => {
  await page.route("**/api/frigate/notifications/**", (route) => /snapshot|thumbnail/.test(route.request().url()) ? route.fulfill({contentType:"image/svg+xml", body:'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="9"/>'}) : route.fulfill({status:404, body:""}));
  await page.evaluate((more) => {
    const ago = (min) => new Date(Date.now() - min * 60000).toISOString(), base = more.callWS;
    window.asked = []; window.heardAudio = [];
    window.Audio = class { constructor(src) { this.src = src; heardAudio.push(this); } play() { this.playing = true; return Promise.resolve(); } pause() { this.playing = false; } removeAttribute() {} };
    window.records = {callWS:async (msg) => {
      if (!/^sentient\/house\/(why|story|voice)$/.test(msg.type)) return window.more.callWS(msg);
      asked.push(msg);
      if (msg.type.endsWith("voice")) return {url:"/said.mp3"};
      if (msg.type.endsWith("why")) return msg.entity === "light.cucina" ? {name:"Cucina", by:"the house itself", changed:"10:02", uses:[]}
        : {at:ago(1), saw:"A person by the gate.", did:[{kind:"quiet", note:"Back door had just opened"}], why:"Back door had just opened", event:"17.5-a", uses:["the 'Gate' announcement"]};
      return {periods:[{id:"out0", kind:"out", name:"Sam", start:ago(300), end:ago(10)}, {id:"today", kind:"today", start:ago(600), end:ago(0)}], period:msg.period || "out0", counts:{visitors:1, openings:2}, worded:false, quiet:false, moments:[
        {at:ago(120), kind:"visitor", walk:["binary_sensor.gate", "binary_sensor.back"], say:"Somebody came to the side gate.", saw:"A person.", did:[{kind:"said", text:"There's somebody at the gate"}], why:"the gate opened", event:"17.5-a", entities:["binary_sensor.gate", "binary_sensor.back"]},
        {at:ago(60), kind:"house", say:"The kettle was left on.", did:[], entities:["switch.kettle"]}]};
    }};
    const sam = (state, at) => { card.hass = {...card._hass, ...records, states:{...card._hass.states, "person.sam":{entity_id:"person.sam", state, attributes:{friendly_name:"Sam"}, last_changed:at, last_updated:at}}}; };
    sam("not_home", ago(300));
    for (const notify of subscribers) notify();   // somebody new to the house view
    window.samComesHome = () => sam("home", ago(0));
  }, more);
};

test("Why? is on an alert, an open door and a held lamp, and says what was seen, done and why", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  await lived(page);
  const look = () => page.evaluate(() => card._house.inspect()), text = (selector) => page.evaluate((selector) => inHouse(selector).textContent.replace(/\s+/g, " "), selector);
  await page.evaluate(() => { const real = Date.now; Date.now = () => real() + 60000; put("binary_sensor.gate", "on"); });
  await page.waitForFunction(() => inHouse("#voice [data-why='binary_sensor.gate']"));
  await page.mouse.click(...await middle(page, "#voice [data-why]"));
  await page.waitForFunction(() => /A person by the gate/.test(inHouse("#why").textContent));
  assert.match(await text("#why"), /Side gate.*What it saw.*What it did.*It kept quiet.*Back door had just opened.*Why.*What uses it.*'Gate' announcement/);
  assert.equal((await look()).why.film, "17.5-a");
  assert.match(await page.evaluate(() => getComputedStyle(inHouse("#why")).backgroundColor), /^rgb\(/, "nothing behind it shows through");
  await page.waitForFunction(() => { const {src, naturalWidth} = inHouse("#why img"); return !inHouse("#why video") && /event_preview|snapshot|thumbnail/.test(src) && naturalWidth; });   // no clip was kept: its still is shown
  const seen = await page.evaluate(async () => {
    const {film} = await import("/sentient_frontend/sentient-dashboard-house-story.js"), box = film("other-shape", (path) => path), [still, video] = box.children, at = [];
    video.removeAttribute("src"); video.load(); inHouse("#why").append(box);
    const note = () => at.push([+getComputedStyle(still).opacity, video.isConnected ? +getComputedStyle(video).opacity : null]);
    for (const one of [still, video]) one.style.transition = "none";
    note(); video.onplaying(); note(); video.onerror(); note(); box.remove();
    return at;
  });
  assert.deepEqual(seen, [[1, 0], [0, 1], [1, null]], "a clip of another shape has no still showing round its edges, and the still is back when the clip fails");
  const box = await page.evaluate(() => { const b = inHouse("#why").getBoundingClientRect(), h = card._house.inspect().parts.house; return [b.left >= 0, b.right <= innerWidth, b.bottom <= innerHeight, h[1] < b.top]; });
  assert.deepEqual(box, [true, true, true, true], "on the screen, with the house above it");
  await page.keyboard.press("Escape");
  assert.equal((await look()).why, null);

  await page.evaluate(() => inHouse("[data-lens-to=watch]").click());
  await page.waitForFunction(() => inHouse("#tags [data-why='binary_sensor.back']"));
  await page.evaluate(() => inHouse("#tags [data-why='binary_sensor.back']").click());
  await page.waitForFunction(() => card._house.inspect().why && !card._house.inspect().why.loading);
  assert.deepEqual(await page.evaluate(() => asked.filter((msg) => msg.type.endsWith("why")).map((msg) => msg.entity)), ["binary_sensor.gate", "binary_sensor.back"]);
  await page.mouse.click(5, 300);
  assert.deepEqual([(await look()).why, (await look()).shut], [null, true], "a tap outside only closes it");

  await page.evaluate(() => put("switch.guests", "on"));
  await page.waitForFunction(() => card._house.inspect().guests);
  assert.equal(await page.evaluate(() => inHouse("[data-why]")), null, "guests aren't told who came");
}));

test("somebody comes home and one tap plays what happened: the house as it was, the clip, the voice, and then all as before", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  await lived(page);
  const look = () => page.evaluate(() => card._house.inspect()), button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector), said = () => page.evaluate(() => inHouse("#tale").textContent.replace(/\s+/g, " "));
  await page.waitForTimeout(300);
  await page.evaluate(() => samComesHome());
  await page.waitForFunction(() => inHouse("#voice .hello"), null, {timeout:20000});
  assert.match(await page.evaluate(() => inHouse("#voice .hello").textContent), /Sam: ?While you were out/);
  assert.deepEqual(await page.evaluate(() => asked), [{type:"sentient/house/story"}], "offering it costs no AI");
  await page.mouse.click(...await middle(page, "#voice .hello"));
  await page.waitForFunction(() => /1 ?Visitors/.test(inHouse("#tale").textContent));
  assert.deepEqual(await page.evaluate(() => [getComputedStyle(inHouse("footer")).display, asked.filter((msg) => msg.words).length]), ["none", 1]);
  await page.setViewportSize({width:390, height:844});
  await page.waitForFunction(() => { const over = inHouse("[data-tell=close]").getBoundingClientRect(); return innerWidth === 390 && over.left > 0 && over.right <= 390; });   // Close is always in reach, however many days there are
  await page.setViewportSize({width:1280, height:800});
  await button("[data-tell-of=today]");
  await page.waitForFunction(() => card._house.inspect().story.period === "today" && inHouse("[data-tell-of=today].on"));
  await page.waitForFunction(() => card._house.inspect().story.i === 0, null, {timeout:15000});
  let now = await look();
  assert.deepEqual([now.live, now.shut, now.lens, now.film, now.story.sound], [false, true, "watch", "17.5-a", true]);
  assert.match(await said(), /Side gate ?Somebody came to the side gate\./);
  assert.equal(now.passed.length, 2);
  assert(now.walk.length >= 3 && Math.hypot(now.walk.at(-1)[0] - now.passed[1][0], now.walk.at(-1)[1] - now.passed[1][1]) < .5, "from the gate, up to the back door and in: " + JSON.stringify(now.walk));
  const turned = await page.evaluate(async () => {
    const m = await import("/sentient_frontend/sentient-dashboard-house-more.js"), {spin} = card._house.inspect(), at = (side) => Math.abs(m.facing(side, spin) - spin) < .01;
    return ["N", "E", "S", "W"].filter(at).map((side) => side + " " + settings.house.plan.openings.filter((o) => o.side === side && /gate|back/.test(o.sensor || "")).map((o) => o.sensor));
  });
  assert.match(turned.join(), /gate/, "it turns to the gate, not to the back door that kept the last one quiet: " + turned);
  await page.waitForFunction(() => heardAudio.at(-1)?.playing);
  await page.waitForFunction(() => card._house.inspect().settled || true);
  const apart = await page.evaluate(() => { const film = inHouse("#film").getBoundingClientRect(), tale = inHouse("#tale").getBoundingClientRect(); return film.bottom <= tale.top && film.left >= 0 && tale.bottom <= innerHeight; });
  assert(apart, "nothing over anything else");
  await page.setViewportSize({width:844, height:390});
  await page.waitForFunction(() => { const film = inHouse("#film").getBoundingClientRect(), tale = inHouse("#tale").getBoundingClientRect(); return film.width && film.bottom <= tale.top; });
  assert(await page.evaluate(() => inHouse("#film").getBoundingClientRect().top >= inHouse("#clock").getBoundingClientRect().bottom), "nor on a phone on its side");
  await page.setViewportSize({width:1280, height:800});

  await button("[data-tell=why]");
  await page.waitForFunction(() => /the gate opened/.test(inHouse("#why").textContent));
  assert.deepEqual([(await look()).story.paused, (await look()).why.film, await page.evaluate(() => inHouse("#film").hidden)], [true, "17.5-a", true], "the clip is up once, not twice");
  await button("[data-why-over]");
  assert.equal(await page.evaluate(() => inHouse("#film").hidden), false);
  assert.equal((await look()).story.paused, false);
  await button("[data-tell=sound]");
  assert.deepEqual([(await look()).story.sound, await page.evaluate(() => heardAudio.some((one) => one.playing))], [false, false]);
  await button("[data-tell=next]");
  now = await look();
  assert.deepEqual([now.story.i, now.shut, now.pointing, now.film], [1, false, ["Kitchen"], null], "something inside opens the house to its room");
  await button("[data-tell=next]");
  assert.match(await said(), /Play it again/);
  await button("[data-tell=again]");
  await button("[data-tell=sound]");
  await page.waitForFunction(() => heardAudio.at(-1)?.playing);
  await button("[data-tell=close]");
  now = await look();
  assert.deepEqual([now.story, now.live, now.lens, now.shut, now.pointing, now.welcome, now.film], [null, true, "light", true, null, false, null]);
  assert.equal(await page.evaluate(() => heardAudio.some((one) => one.playing)), false);

  // left for the dashboard in the middle of it: nothing goes on talking
  await button("[data-lens-to=more]");
  await button("[data-tool=story]");
  await page.waitForFunction(() => card._house.inspect().story?.n);
  await button("[data-tell=close]");
  await button("[data-tool=story]");
  await page.waitForFunction(() => card._house.inspect().story?.n);
  await page.evaluate(() => card._setView(false));
  assert.deepEqual([(await look()).story, await page.evaluate(() => heardAudio.some((one) => one.playing))], [null, false]);
}));

test("configured live weather changes repaint the sky without waiting for a minute or device change", async () => withPage({width:900, height:650}, async ({page, open}) => {
  await page.clock.setFixedTime(new Date("2026-12-27T12:00:00Z"));
  await open(true);
  await alive(page);
  await page.waitForFunction(() => card._settings.settings.house.tariff);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing);
  const weather = cloud_coverage => page.evaluate(cloud_coverage => {
    const id = "weather.home";
    card._profile.weather = [id];
    card.hass = {...card._hass, states:{...card._hass.states, [id]:{entity_id:id,state:"partlycloudy",
      attributes:{friendly_name:"Home",temperature:4,cloud_coverage},last_changed:new Date().toISOString()}}};
  }, cloud_coverage);
  await weather(0);
  await page.waitForFunction(() => Number(inHouse(".sun").style.opacity) > .3 && !inHouse(".clouds").children.length);
  await weather(95);
  await page.waitForFunction(() => inHouse(".clouds").children.length > 0);
  await weather(0);
  await page.waitForFunction(() => !inHouse(".clouds").children.length);
}));

test("the sun, the moon and the clouds are in the sky as they are, and only round the shut house", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  const sky = (iso, state, cloud) => page.evaluate(([iso, state, cloud]) => {
    // Freeze the simulated clock: a weather-only update within this minute must repaint on its own.
    Date.now = () => Date.parse(iso);
    const id = "weather.home"; card._profile.weather = [id];
    card.hass = {...card._hass, config:{...card._hass.config, latitude:51.5, longitude:-.1}, states:{...card._hass.states, [id]:{entity_id:id, state, attributes:{friendly_name:"Home", temperature:4, cloud_coverage:cloud}, last_changed:new Date().toISOString()}}};
  }, [iso, state, cloud]);
  const drawn = () => page.evaluate(() => { const seen = (node) => Number(node.style.opacity) > .05 && getComputedStyle(node).opacity !== "0"; return {sun:seen(inHouse(".sun")), moon:seen(inHouse(".moon")), clouds:[...inHouse(".clouds").children].filter(seen).length}; });
  const until = (want) => page.waitForFunction((want) => { const seen = (node) => Number(node.style.opacity) > .3; return seen(inHouse(".sun")) === want.sun && seen(inHouse(".moon")) === want.moon && Boolean(inHouse(".clouds").children.length) === want.clouds; }, want);
  await sky("2026-12-27T12:00:00Z", "sunny", 0);
  await until({sun:true, moon:false, clouds:false});
  const aboveHouse = () => page.waitForFunction(() => {
    const roof = inHouse("#house").getBoundingClientRect().top + card._house.inspect().parts.house[1];
    const sun = inHouse(".sun"), cloudy = [...inHouse(".clouds").children].filter((node) => Number(node.style.opacity) > .05);
    return Number(sun.style.opacity) > .05 && sun.getBoundingClientRect().bottom <= roof - 2
      && cloudy.every((node) => node.querySelector("path").getBoundingClientRect().bottom <= roof - 2);
  });
  await aboveHouse();
  const where = () => page.evaluate(() => { const b = inHouse(".sun").getBoundingClientRect(); return b.left + b.width / 2; }), before = await where();
  const [x, y] = await middle(page, "#house");
  await page.mouse.move(x + 60, y); await page.mouse.down(); await page.mouse.move(x + 260, y, {steps:6}); await page.mouse.up();
  await page.waitForFunction((before) => { const b = inHouse(".sun").getBoundingClientRect(); return Math.abs(b.left + b.width / 2 - before) > 30; }, before);   // turning the house turns what is round it
  await sky("2026-12-27T12:00:00Z", "cloudy", 95);
  await until({sun:true, moon:false, clouds:true});
  await aboveHouse();
  assert(await page.evaluate(() => { const sun = inHouse(".sun").getBoundingClientRect(), cloud = inHouse(".clouds").children[0].getBoundingClientRect(); return Math.hypot(sun.left + sun.width / 2 - cloud.left - cloud.width / 2, sun.top + sun.height / 2 - cloud.top - cloud.height / 2) < 60; }), "a cloud over the sun");
  await page.setViewportSize({width:390, height:820});
  await aboveHouse();
  await page.setViewportSize({width:1280, height:800});
  await aboveHouse();
  await sky("2026-12-27T23:30:00Z", "clear-night", 0);
  await until({sun:false, moon:true, clouds:false});
  await page.evaluate(() => inHouse("#fold, #foldw").click());
  await page.waitForFunction(() => !card._house.inspect().shut);
  assert.deepEqual(await page.evaluate(() => [".sun", ".moon"].map((one) => getComputedStyle(inHouse(one)).opacity > .5 && inHouse(one).style.opacity > .3)), [false, false], "not over the floors");
  await page.evaluate(() => { settings.house.weather = false; for (const notify of subscribers) notify(); });
  await page.evaluate(() => inHouse("#fold, #foldw").click());
  await page.waitForFunction(() => card._house.inspect().shut);
  assert.deepEqual(await drawn(), {sun:false, moon:false, clouds:0}, "switched off with the weather");
}));

test("a garden has its own shape, higher and lower parts, and steps that go up by themselves", async () => {
  const kit = await import(pathToFileURL(join(root, "sentient-dashboard-house-ground.js"))), plans = await import(pathToFileURL(join(root, "sentient-dashboard-house-plan.js")));
  const home = {rooms:[{id:"in", f:0, r:[-4, -2, 4, 2]}, {id:"yard", out:1, f:0, r:[-4, 2, 4, 14], shape:[[0, 0], [1, 0], [.5, 1], [0, 1]]},
    {id:"low", out:1, of:"yard", up:-.5, f:0, r:[-4, 6, 4, 14]}, {id:"bed", out:1, of:"yard", f:0, r:[-4, 2, -3, 3]}], stairs:[], openings:[], lamps:[], things:[], cameras:[],
    items:[{id:"st", kind:"steps", f:0, r:[-1, 6, 0, 6.75]}, {id:"hut", kind:"shed", f:0, r:[-3, 8, -1, 10]}]};
  const ground = kit.groundOf(home), [steps] = ground.flights;
  assert.deepEqual([ground.at(0, 4), ground.at(2, 9), ground.at(0, 0), ground.at(9, 9)], [0, -.5, 0, 0]);
  assert.deepEqual([steps.way, steps.up, steps.high, steps.count], ["N", -.5, 0, 3]);
  assert.deepEqual([6.05, 6.4, 6.7].map((z) => +ground.at(-.5, z).toFixed(3)), [0, -.167, -.333], "a step at a time");
  assert.equal(plans.hostOf(home, "low") && kit.holds(home.rooms[1], 3.5, 12), false, "cut off by the slanting fence");
  assert(Math.abs(kit.sideAt(home.rooms[1], "E", 8) - 2) < 1e-9, "a gate there stands in the fence");
  const area = (points) => Math.abs(points.reduce((sum, [x, z], i) => { const [X, Z] = points[(i + 1) % points.length]; return sum + x * Z - X * z; }, 0)) / 2;
  const cells = ground.cells(.16), of = (id) => cells.filter((cell) => cell.area.id === id).reduce((sum, cell) => sum + area(cell.points), 0);
  assert(Math.abs(of("low") - (64 - .75)) < .01 && Math.abs(of("st") - .75) < .01 && Math.abs(of("bed") - 1) < .01, "every piece of ground belongs to one part, with nothing drawn twice");
  assert(ground.ledges().some(({left, right}) => left && right && Math.abs(left.up - right.up) === .5), "a wall holds up the higher part");
  assert.equal(kit.groundOf({rooms:[home.rooms[0], {...home.rooms[1], shape:undefined}], items:[]}).uneven, false, "a plain garden is drawn as it always was");
  plans.squeeze(home);
  assert.equal(home.items[1].lift, -.5, "a shed stands on its own ground");
});

test("steps can be curved or diagonal, turned round, and have a handrail", async () => {
  const kit = await import(pathToFileURL(join(root, "sentient-dashboard-house-ground.js")));
  const home = (step) => ({rooms:[{id:"house", f:0, r:[-4, -4, 4, 0], kind:"none"}, {id:"yard", f:0, r:[-4, 0, 4, 12], out:1, kind:"garden"}, {id:"low", f:0, r:[-4, 4, 4, 12], out:1, of:"yard", up:-.8}],
    items:[{id:"st", kind:"steps", f:0, ...step}]});
  const area = (points) => Math.abs(points.reduce((sum, [x, z], i) => { const [X, Z] = points[(i + 1) % points.length]; return sum + x * Z - X * z; }, 0)) / 2;
  for (const step of [{r:[0, 4, 1.6, 5.6], bend:"curved"}, {r:[0, 4, 1.6, 5.6], bend:"curved", turned:1}, {r:[0, 3.6, 1.2, 5.4], bend:"diagonal"}, {r:[0, 3.6, 1.2, 5.4], bend:"diagonal", turned:1}]) {
    const ground = kit.groundOf(home(step)), [flight] = ground.flights, why = JSON.stringify(step);
    assert.equal(ground.flights.length, 1, why);
    assert.deepEqual([flight.up, flight.high, flight.count, flight.shape], [-.8, 0, 5, step.bend], why);
    const up = Array.from({length:20}, (_, i) => ground.at(...flight.spot((i + .5) / 20, .5)));
    assert(up.every((y, i) => !i || y >= up[i - 1] - 1e-9) && Math.abs(up.at(-1)) < 1e-9 && up[0] < -.6, `${why} goes up all the way: ${up}`);
    const mine = ground.cells(.16).filter((cell) => cell.area.id === "st").reduce((sum, cell) => sum + area(cell.points), 0);
    assert(Math.abs(mine - area(flight.points)) < .02, `${why} fills its own outline: ${mine} ${area(flight.points)}`);
  }
  const way = (step) => kit.groundOf(home({r:[0, 4, 1.6, 5.6], ...step})).flights[0];
  assert.notEqual(way({bend:"curved"}).line, way({bend:"curved", turned:1}).line);
  assert.notEqual(way({bend:"diagonal"}).line, way({bend:"diagonal", turned:1}).line);
  const rails = (rail, more) => kit.railsOf(way({rail, ...more}));
  assert.deepEqual([rails().length, rails("left").length, rails("both", {bend:"curved"}).length], [0, 1, 2]);
  const [[foot, top]] = [rails("left")[0]], [[other]] = rails("right");
  assert(foot[1] === -.8 && top[1] === 0 && foot[2] > top[2] && foot[0] < other[0], "going up to the house, left is left");
});

test("the new pieces know their own devices, and nothing that burns is lit by a tap", async () => {
  const {working, tapOf, linksOf} = await module$("live"), {INDOORS, OUTDOORS} = await module$("machines"), {FURNITURE} = await module$("furniture");
  const indoorKinds = ["dishwasher", "oven", "hood", "mixer", "winecooler", "fireplace", "stove", "boiler", "aircon", "dehumidifier", "hoover", "console", "cinema", "panel", "rack", "battery", "softener", "smoke", "leak", "electricmeter", "watermeter", "printer", "router", "walltablet", "wallspeaker"];
  assert.deepEqual([...INDOORS].sort(), indoorKinds.sort());
  assert.deepEqual([...INDOORS, ...OUTDOORS].filter((kind) => !FURNITURE[kind]), []);
  for (const kind of ["weatherstation", "mailbox", "shrub"]) assert(OUTDOORS.includes(kind), kind);
  const link = (kind, id) => ({kind, id});
  assert.deepEqual([working(link("oven", "switch.oven"), "on"), working(link("aircon", "climate.a"), "cool", {hvac_action:"cooling"}), working(link("aircon", "climate.a"), "cool", {hvac_action:"idle"}), working(link("boiler", "water_heater.b"), "eco", {}),
    working(link("mower", "lawn_mower.m"), "mowing"), working(link("mower", "lawn_mower.m"), "docked"), working(link("solar", "sensor.pv"), "1.2", {unit_of_measurement:"kW"}), working(link("leak", "binary_sensor.l"), "off")], [true, true, false, true, true, false, true, false]);
  for (const kind of ["cooker", "oven", "fireplace", "stove"]) assert.deepEqual([tapOf(link(kind, "switch.x"), "off", {}, false), tapOf(link(kind, "switch.x"), "on", {}, true)], ["info", "off"], kind);
  for (const kind of ["fridge", "electricmeter", "watermeter", "printer", "router", "weatherstation", "mailbox"]) assert.deepEqual([tapOf(link(kind, "switch.x"), "off", {}, false), tapOf(link(kind, "switch.x"), "on", {}, true)], ["info", "info"], kind);
  assert.deepEqual([tapOf(link("rack", "switch.nas"), "on", {}, true), tapOf(link("mower", "lawn_mower.m"), "docked", {}, false), tapOf(link("mower", "lawn_mower.m"), "mowing", {}, true)], ["info", "mow", "park"]);
  const named = (id, friendly_name) => [id, {entity_id:id, state:"off", attributes:{friendly_name}}];
  const hass = {states:Object.fromEntries([named("switch.dish", "Dishwasher"), ["binary_sensor.wash", {entity_id:"binary_sensor.wash", state:"off", attributes:{friendly_name:"Washing machine", device_class:"running"}}], named("lawn_mower.robbie", "Robbie")]), entities:Object.fromEntries(["switch.dish", "binary_sensor.wash", "lawn_mower.robbie"].map((id) => [id, {entity_id:id, area_id:id === "lawn_mower.robbie" ? "yard" : "kit"}]))};
  const home = {...flat, rooms:[...flat.rooms, {id:"yard", name:"Garden", f:0, r:[0, 4, 8, 12], kind:"garden", out:1, area:"yard"}], items:[{id:"w", kind:"washer", f:0, r:[5, 0, 5.6, .6]}, {id:"d", kind:"dishwasher", f:0, r:[6, 0, 6.6, .6]}, {id:"m", kind:"mower", f:0, r:[1, 6, 1.6, 6.8]}]};
  assert.deepEqual(linksOf(hass, {things:[], lamps:[], climate:[]}, home).map((row) => [row.piece, row.id]).sort(), [["d", "switch.dish"], ["m", "lawn_mower.robbie"], ["w", "binary_sensor.wash"]]);
});

test("two flights side by side are one staircase with a half landing", async () => {
  const {flightsOf} = await import(pathToFileURL(join(root, "sentient-dashboard-house-ground.js")));
  const right = {id:"a", f:0, r:[0, .4, .9, 2.5], up:"S"}, left = {id:"b", f:0, r:[-.85, .4, .05, 2.5], up:"N"};
  const legs = (stairs) => Object.fromEntries(flightsOf(stairs).map((flight) => [flight.id, flight.leg]));
  assert.deepEqual(legs([right, left]), {a:1, b:2}, "the first one drawn goes up first");
  assert.deepEqual(legs([{...right, leg:2}, left]), {a:2, b:1}, "unless the layout says otherwise");
  const [first, second] = flightsOf([right, left]);
  assert.equal(first.r[3], first.landing[1]);
  assert.equal(second.r[3], second.landing[1], "both meet the landing at the back");
  assert.deepEqual(legs([right, {...left, up:"S"}]), {a:0, b:0}, "two going the same way have nothing to do with each other");
  assert.deepEqual(legs([right, {...left, r:[-4, .4, -3, 2.5]}]), {a:0, b:0}, "nor have two apart");
  const {waysOut} = await import(pathToFileURL(join(root, "sentient-dashboard-house-more.js")));
  const [way] = waysOut({floors:[{}, {}], stairs:[right, left], items:[], rooms:[{id:"hall", f:0, r:[-2, -2, 2, 4]}, {id:"land", f:1, r:[-2, -2, 2, 4]}],
    openings:[{id:"out", room:"hall", side:"N", at:.5, w:1, door:1}]}).filter((one) => one.room === "land");
  assert.deepEqual(way.steps.slice(1, 3).map((step) => [step.f, step.p.map((v) => +v.toFixed(2))]), [[1, [-.4, .4]], [0, [.45, .4]]], "down the left flight and out at the foot of the right one");
});

test("garden outlines accept 24 points and reject crossing, retraced, touching and degenerate paths", async () => {
  const {validOutline, MAX_CORNERS} = await module$("ground");
  const regular = (n) => Array.from({length:n}, (_, i) => [.5 + .45*Math.cos(i*2*Math.PI/n), .5 + .45*Math.sin(i*2*Math.PI/n)]);
  assert.equal(MAX_CORNERS, 24);
  for (const shape of [regular(24), [[0,0],[1,0],[1,.4],[.6,.4],[.6,1],[0,1]], [[0,0],[.5,0],[1,0],[1,1],[0,1]]]) assert(validOutline(shape));
  for (const shape of [regular(25), [[0,0],[1,1],[0,1],[1,0]], [[0,0],[1,0],[.5,0],[1,1],[0,1]],
    [[0,0],[1,0],[1,1],[.5,0],[0,1]], [[0,0],[1,0],[1,0],[0,1]], [[0,0],[.5,0],[1,0]]]) assert(!validOutline(shape));
});

test("garden corner selection, invalid drag rollback, direct deletion and undo save the valid outline", async () => withPage({width:1280,height:800}, async ({page,open}) => {
  await open(true);
  const plan = {floors:[{id:"f0",name:"Downstairs"}],rooms:[
    {id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"living"},
    {id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1,shape:[[0,0],[1,0],[.875,.5],[1,1],[0,1]]}],
    openings:[{id:"gate",name:"Gate",room:"yard",side:"S",at:.75,w:.8,door:1}],stairs:[],items:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"), peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const board=await ed.locator("svg.board").boundingBox(), now=await peek();return [board.x+now.ox+x*now.s,board.y+now.oy+z*now.s];};
  await page.mouse.click(...await at(0,4));
  const before=(await peek()).plan, corner=await at(4,2), other=await at(-4,12);
  await page.mouse.move(...corner);await page.mouse.down();await page.mouse.move(...other,{steps:5});await page.mouse.up();
  assert.deepEqual((await peek()).plan,before,"invalid drag cannot lose the garden, its gate or other layout details");
  await page.mouse.click(...await at(3,7));
  await ed.locator("[data-e=dropcorner]").click();
  assert.equal((await peek()).plan.rooms.find((r)=>r.id==="yard").shape,undefined,"the indentation was removed");
  assert.equal((await peek()).plan.openings.find((r)=>r.id==="gate").at,.75);
  await ed.locator("[data-e=undo]").click();
  assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  assert.equal(await page.evaluate(()=>window.saved.plan.rooms.find((r)=>r.id==="yard").shape),undefined);
  await page.evaluate(()=>{edit();});
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.equal((await peek()).plan.rooms.find((r)=>r.id==="yard").shape,undefined);
}));

test("an irregular U-shaped garden receives a valid lower part without connecting across its gap", async () => withPage({width:1280,height:800}, async ({page,open}) => {
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[
    {id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"living"},
    {id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.3],[.35,.3],[.35,1],[0,1]]}],
    openings:[],stairs:[],items:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"), peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const board=await ed.locator("svg.board").boundingBox(), now=await peek();
  await page.mouse.click(board.x+now.ox,board.y+now.oy+4*now.s);
  await ed.locator("[data-e=part]").click();
  const saved=(await peek()).plan, part=saved.rooms.at(-1), {groundOf,validOutline}=await module$("ground");
  assert.equal(part.of,"yard"); assert.equal(part.up,-.4); assert.equal(part.f,0);
  assert(!part.shape||validOutline(part.shape));
  const ground=groundOf(saved,0);
  assert.equal(ground.owner(0,9),null,"the U-shaped garden still has no ground across its gap");
  assert.deepEqual(saved.rooms.find((r)=>r.id==="yard").shape,plan.rooms[1].shape);
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  assert.deepEqual(await page.evaluate(()=>window.saved.plan.rooms),saved.rooms);
}));

test("a rectangular garden gets new corners and indoor rooms get a joined part, retained after saving", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  const plan = {floors:[{id:"f0", name:"Downstairs"}], rooms:[
    {id:"home", name:"Living room", f:0, r:[-4, -2, 4, 2], kind:"living"},
    {id:"yard", name:"Garden", f:0, r:[-4, 2, 4, 12], kind:"garden", out:1},
  ], openings:[], stairs:[], items:[], places:{}};
  // In Settings there is no live dashboard behind this editor. Disconnect the fixture card to match that entry point.
  await page.evaluate((plan) => { settings.house = {plan}; card.remove(); edit(); }, plan);
  const ed = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const at = async (x, z) => { const board = await ed.locator("svg.board").boundingBox(), now = await peek(); return [board.x + now.ox + x * now.s, board.y + now.oy + z * now.s]; };
  await page.mouse.click(...await at(0, 4));
  await ed.locator("[data-e=corners]").click();
  assert.equal(await ed.locator("circle.grip.soft").count(), 4);
  const from = await at(4, 7), to = await at(3, 7);
  await page.mouse.move(...from); await page.mouse.down(); await page.mouse.move(...to, {steps:5}); await page.mouse.up();
  const yard = (await peek()).plan.rooms.find((room) => room.id === "yard");
  assert.deepEqual(yard.r, [-4, 2, 4, 12]);
  assert.deepEqual(yard.shape, [[0, 0], [1, 0], [.875, .5], [1, 1], [0, 1]]);
  await page.mouse.click(...await at(0, 0));
  await ed.locator("[data-e=roompart]").click();
  const part = (await peek()).plan.rooms.at(-1);
  assert.equal(part.of, "home");
  assert.equal(part.kind, "none");
  const {wallsOf} = await module$("plan"), actual = (await peek()).plan;
  assert(wallsOf(actual, 0).every((wall) => !(wall.rooms.some((r) => r.id === part.id) && wall.rooms.some((r) => r.id === "home"))), "the room part joins without an internal wall");
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(() => window.saved && !document.querySelector(".house-editor"));
  const saved = await page.evaluate(() => window.saved.plan);
  assert.deepEqual(saved.rooms.find((r) => r.id === "yard").shape, yard.shape);
  assert.equal(saved.rooms.at(-1).of, "home");
  await page.evaluate(() => { edit(); });
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.rooms, saved.rooms);
}));

test("a decorative fence is placed in an irregular garden and its rotation survives saving", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  const plan = {floors:[{id:"f0", name:"Downstairs"}], rooms:[
    {id:"home", name:"Living room", f:0, r:[-4, -2, 4, 2], kind:"living"},
    {id:"yard", name:"Garden", f:0, r:[-4, 2, 4, 12], kind:"garden", out:1, shape:[[0, 0], [1, 0], [.875, .5], [1, 1], [0, 1]]},
  ], openings:[], stairs:[], items:[], places:{}};
  // In Settings there is no live dashboard behind this editor. Disconnect the fixture card to match that entry point.
  await page.evaluate((plan) => { settings.house = {plan}; card.remove(); edit(); }, plan);
  const ed = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  await ed.locator("[data-mode=furniture]").click();
  await ed.locator("[data-catalogue-query]").fill("woodfence");await ed.locator("[data-add=woodfence]").click();
  const fence = (await peek()).plan.items.at(-1);
  assert.equal(fence.kind, "woodfence");
  assert.equal(fence.device, undefined, "the fence is drawn furniture, not a claimed device");
  const {holds} = await module$("ground");
  assert(holds(plan.rooms[1], (fence.r[0] + fence.r[2]) / 2, (fence.r[1] + fence.r[3]) / 2), "the fence is in the garden");
  await ed.locator("[data-e=twist]").click();
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(() => window.saved && !document.querySelector(".house-editor"));
  const saved = await page.evaluate(() => window.saved.plan);
  assert.equal(saved.items.at(-1).turn, 1);
  await page.evaluate(() => { edit(); });
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.items, saved.items);
}));

test("a garden's shape, its height, its steps and the colours outside are set in the editor", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  const plan = {floors:[{id:"f0", name:"Downstairs"}, {id:"f1", name:"Upstairs"}],
    rooms:[{id:"k", name:"Kitchen", f:0, r:[-4, -2, 0, 2], kind:"kitchen"}, {id:"h", name:"Hall", f:0, r:[0, -2, 4, 2], kind:"none"}, {id:"y", name:"Garden", f:0, r:[-4, 2, 4, 12], kind:"garden", out:1},
      {id:"b", name:"Bedroom", f:1, r:[-4, -2, 2, 2], kind:"bedroom"}, {id:"w", name:"Stairs", f:1, r:[2, -2, 4, 2], kind:"well"}],
    openings:[{id:"g", name:"Gate", room:"y", side:"S", at:.75, w:1, door:1}], stairs:[{id:"s1", f:0, r:[3, -1, 3.9, 1.9], up:"S"}, {id:"s2", f:0, r:[2.1, -1, 3, 1.9], up:"N"}],
    items:[{id:"hut", name:"Shed", kind:"shed", f:0, r:[-3.9, 8, -1.5, 10]}], places:{}};
  await page.evaluate((plan) => { settings.house = {plan}; for (const notify of subscribers) notify(); edit(); }, plan);
  const ed = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const board = await ed.locator("svg.board").boundingBox(), shot = async (name) => process.env.SHOTS && page.screenshot({path:`${process.env.SHOTS}/ed-${name}.png`});
  const at = async (x, z) => { const now = await peek(); return [board.x + now.ox + x * now.s, board.y + now.oy + z * now.s]; };
  const drag = async (from, to) => { const a = await at(...from), b = await at(...to); await page.mouse.move(...a); await page.mouse.down(); await page.mouse.move((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, {steps:3}); await page.mouse.move(...b, {steps:3}); await page.mouse.up(); };
  const yard = async (id = "y") => (await peek()).plan.rooms.find((room) => room.id === id);
  await page.mouse.click(...await at(0, 3));
  await shot("garden");
  await drag([4, 12], [2, 12]);   // the far corner comes in, so that side slants, and the gate stays where it was
  let now = await yard();
  assert.deepEqual([now.r, now.shape], [[-4, 2, 4, 12], [[0, 0], [1, 0], [.75, 1], [0, 1]]]);
  await drag([3, 7], [4, 7]);   // the small dot halfway along makes another corner
  now = await yard();
  assert.equal(now.shape.length, 5);
  assert.deepEqual(now.shape[2], [1, .5]);
  await drag([4, 7], [3, 7]);   // back in line with the ones beside it, it goes away
  assert.equal((await yard()).shape.length, 4);
  assert.equal((await peek()).plan.openings[0].at, .75);
  await shot("shape");

  await ed.locator("[data-e=part]").click();
  const part = (await peek()).plan.rooms.at(-1);
  assert.deepEqual([part.of, part.out, part.up, part.r], ["y", 1, -.4, [-4, 7, 3, 12]], "the far half, along the same fence, a little lower");
  await ed.locator('[data-n="up:-1"]').click();
  assert.equal((await yard(part.id)).up, -.5);
  await ed.locator("[data-cover=floor]").selectOption("gravel");
  await shot("part");
  await ed.locator("[data-e=steps]").click();
  const steps = (await peek()).plan.items.at(-1);
  assert.deepEqual([steps.kind, steps.r[1]], ["steps", 7], "where the two heights meet");
  await shot("steps");

  await page.mouse.click(...await at(3.45, .5));
  assert.equal(await ed.locator("[data-s=leg]").inputValue(), "1");
  await ed.locator("[data-s=leg]").selectOption("2");
  assert.deepEqual((await peek()).plan.stairs.map((stair) => stair.leg), [2, 1]);
  await ed.locator("[data-e=undo]").click();

  await ed.locator("[data-mode=rooms]").click();
  await ed.locator("details.paint summary").click();
  await ed.locator("select[data-coat=walls]").selectOption("bricks");
  await ed.locator("input[data-coat=roof]").check();
  await ed.locator("input[data-brush=roof]").evaluate((input) => { input.value = "#334455"; input.dispatchEvent(new Event("change", {bubbles:true})); });
  await shot("outside");
  assert.deepEqual((await peek()).plan.outside, {walls:{is:"bricks", colour:"#a8553c"}, roof:{colour:"#334455"}});
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(() => window.saved && !document.querySelector(".house-editor"));
  const saved = await page.evaluate(() => window.saved.plan);
  assert.equal(saved.rooms.find((room) => room.id === part.id).floor.is, "gravel");

  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.inspect().rooms.includes("Hall"));   // and the house draws it
  if (process.env.SHOTS) { await page.waitForTimeout(3000); await shot("house"); }
  const drawn = await page.evaluate(() => card._house.inspect());
  assert.deepEqual([drawn.broken, drawn.painted, drawn.heights], [false, [2, 1, 0], [0, -.5]]);
}));

/* the same home with a roller blind at the back window, a garage door, and a finger to touch it with */
const covered = async (page) => page.evaluate(() => {
  const stamp = new Date().toISOString(), states = {...card._hass.states}, plan = settings.house.plan;
  const add = (id, state, attributes) => { states[id] = {entity_id:id, state, attributes, last_changed:stamp, last_updated:stamp}; };
  add("cover.back", "open", {friendly_name:"Back blind", device_class:"blind", current_position:100, supported_features:15});
  add("cover.garage", "closed", {friendly_name:"Garage", device_class:"garage", supported_features:11});
  const lounge = plan.rooms.find((room) => room.name === "Living room"), kitchen = plan.rooms.find((room) => room.name === "Kitchen");
  Object.assign(plan.openings.find((o) => o.id === "wide"), {side:"W", w:1.4, blind:"roller", cover:"cover.back"});
  plan.openings.push({id:"garage", name:"Garage door", room:kitchen.id, side:"W", at:.5, w:2.4, door:1, style:"garage", cover:"cover.garage"});
  card.hass = {...card._hass, states};
  for (const notify of subscribers) notify();
  window.cover = (id, state, position) => { card.hass = {...card._hass, states:{...card._hass.states, [id]:{...card._hass.states[id], state, attributes:{...card._hass.states[id].attributes, ...(position !== undefined && {current_position:position})}, last_changed:new Date().toISOString()}}}; };
  return lounge.id;
});

test("a blind hangs where it really is and is moved from the house, and a garage door is asked for twice", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  await covered(page);
  await page.waitForFunction(() => card._house.inspect().blinds?.length === 2 && card._house.inspect().baked);
  const blinds = () => page.evaluate(() => Object.fromEntries(card._house.inspect().blinds.map((one) => [one.id, one.shut]))), sent = () => page.evaluate(() => window.sent.splice(0)), press = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector);
  await page.waitForFunction(() => { const b = card._house.inspect().blinds; return b.find((one) => one.id === "wide").shut === 0 && b.find((one) => one.id === "garage").shut === 1; });
  await page.emulateMedia({reducedMotion:"no-preference"});
  await page.evaluate(() => cover("cover.back", "closing", 0));
  await page.waitForFunction(() => { const {shut} = card._house.inspect().blinds.find((one) => one.id === "wide"); return shut > 0 && shut < 1; });   // it comes down, it isn't up one moment and down the next
  await page.evaluate(() => cover("cover.back", "closed", 0));
  await page.waitForFunction(() => card._house.inspect().blinds.find((one) => one.id === "wide").shut === 1);
  await page.emulateMedia({reducedMotion:"reduce"});

  await press("[data-fold]");
  await page.waitForFunction(() => inHouse('#tags [data-card="cover.back"]')?.offsetWidth);
  await press('#tags [data-card="cover.back"]');
  await page.waitForFunction(() => /Closed/.test(inHouse("#card").textContent));
  await press('#card [data-move="open"]');
  assert.deepEqual(await sent(), [["cover", "open_cover", {entity_id:"cover.back"}]]);
  await page.evaluate(() => { cover("cover.back", "open", 100); const slide = inHouse("#card [data-cover-set]"); slide.value = 40; slide.dispatchEvent(new Event("input", {bubbles:true})); slide.dispatchEvent(new Event("change", {bubbles:true})); });
  assert.deepEqual(await sent(), [["cover", "set_cover_position", {entity_id:"cover.back", position:40}]]);
  await press('#card [data-card=""]');

  await press('#tags [data-card="cover.garage"]');
  assert.equal(await page.evaluate(() => Boolean(inHouse("#card [data-cover-set]"))), false, "this one can't stop partway");
  await press('#card [data-move="open"]');
  assert.deepEqual(await sent(), [], "not at the first tap");
  await press('#card [data-move="open"]');
  assert.deepEqual(await sent(), [["cover", "open_cover", {entity_id:"cover.garage"}]]);
  await page.evaluate(() => cover("cover.garage", "open"));
  await press("[data-lens-to=watch]");
  await page.waitForFunction(() => /Garage door/.test(inHouse("#voice").textContent + inHouse("#tags").textContent));   // open counts, with no contact sensor on it

  await page.evaluate(() => { settings.house.blinds = false; for (const notify of subscribers) notify(); });
  await page.waitForFunction(() => card._house.inspect().blinds.every((one) => one.kind === "garage" && !one.cover));   // the garage door is still drawn, by its sensor alone
  assert.equal(await page.evaluate(() => [...inHouse("#tags").children].some((node) => node.dataset.card?.startsWith("cover.") && node.offsetWidth)), false);
}));

test("a finger that passes over the house switches nothing: only a tap does, and a rest then a slide dims", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.waitForFunction(() => card._house.inspect().settled && inHouse('#tags [data-look][aria-label="Kitchen"]')?.offsetWidth);
  const [x, y] = await middle(page, '#tags [data-look][aria-label="Kitchen"]');
  /* the times are said here, so a slow machine can't turn a flick into a rest */
  const touch = (rest, ...path) => page.evaluate(async ([x, y, rest, path]) => {
    const canvas = inHouse("#house"), start = performance.now();
    const send = (type, dx, dy, after) => { const event = new PointerEvent(type, {pointerId:1, isPrimary:true, pointerType:"touch", clientX:x + dx, clientY:y + 14 + dy, bubbles:true}); Object.defineProperty(event, "timeStamp", {value:start + after}); canvas.dispatchEvent(event); };
    send("pointerdown", 0, 0, 0);
    path.forEach(([dx, dy], i) => send("pointermove", dx, dy, rest + i * 16));
    send("pointerup", ...(path.at(-1) || [0, 0]), rest + path.length * 16);
    await new Promise((done) => setTimeout(done, 700));
    return window.sent.splice(0).filter(([domain]) => domain === "light");
  }, [x, y, rest, path]);
  assert.deepEqual(await touch(20, [0, -12], [2, -40], [4, -90]), [], "up");
  assert.deepEqual(await touch(20, [12, 0], [50, 3], [110, 6]), [], "sideways, on the way past");
  assert.deepEqual(await touch(500, [0, 14], [3, 60]), [], "down, after a rest");
  const slid = await touch(500, [14, 0], [60, 2]);
  assert(slid.length && slid.every(([, , data]) => data.brightness_pct || data.brightness), `after a rest a slide sideways dims: ${JSON.stringify(slid)}`);
  assert((await touch(60)).length, "and a tap switches");
}));

test("a blind, a kind of door, curved steps and roof panels are chosen in the editor", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await busy(page);
  await covered(page);
  await page.evaluate(() => {
    const plan = settings.house.plan, lounge = plan.rooms.find((room) => room.name === "Kitchen"), [a, , c, d] = lounge.r;
    for (const o of plan.openings) { delete o.blind; delete o.cover; }
    plan.rooms.push({id:"yard", name:"Garden", f:lounge.f, r:[a, d, c, d + 8], kind:"garden", out:1}, {id:"low", name:"Garden", f:lounge.f, r:[a, d + 4, c, d + 8], kind:"garden", out:1, of:"yard", up:-.6});
    plan.items.push({id:"st", name:"Steps", kind:"steps", f:lounge.f, r:[a + .2, d + 4, a + 1.4, d + 5.2]});
    edit();
  });
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  const ed = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek()), opening = async (id) => (await peek()).plan.openings.find((o) => o.id === id);
  const at = async (x, z) => { const now = await peek(), board = await ed.locator("svg.board").boundingBox(); return [board.x + now.ox + x * now.s, board.y + now.oy + z * now.s]; };
  const spot = async (id) => { const {plan} = await peek(), o = plan.openings.find((one) => one.id === id), [a, b, c, d] = plan.rooms.find((room) => room.id === o.room).r; return "NS".includes(o.side) ? at(a + (c - a) * o.at, o.side === "N" ? b : d) : at(o.side === "W" ? a : c, b + (d - b) * o.at); };
  await ed.locator("[data-mode=doors]").click();
  await page.mouse.click(...await spot("wide"));
  await ed.locator("[data-s=blind]").selectOption("venetian");
  await ed.locator("[data-s=cover]").selectOption("cover.back");
  let now = await opening("wide");
  assert.deepEqual([now.blind, now.cover], ["venetian", "cover.back"]);
  await ed.locator("[data-s=door]").selectOption("sliding");
  now = await opening("wide");
  assert.deepEqual([now.door, now.style, now.blind, now.w >= 2], [1, "sliding", "venetian", true]);
  await ed.locator("[data-s=blind]").selectOption("");
  now = await opening("wide");
  assert.deepEqual([now.blind, now.cover], [undefined, undefined], "taken off, with what moved it");

  await ed.locator("[data-mode=things]").click();
  const {plan} = await peek(), [a, b, c, d] = plan.items.find((item) => item.id === "st").r;
  await page.mouse.click(...await at((a + c) / 2, (b + d) / 2));
  await ed.locator("[data-s=bend]").selectOption("curved");
  await ed.locator("[data-s=rail]").selectOption("both");
  await ed.locator("[data-e=turnround]").click();
  const steps = (await peek()).plan.items.find((item) => item.id === "st");
  assert.deepEqual([steps.bend, steps.rail, steps.turned], ["curved", "both", 1]);

  await ed.locator("[data-mode=furniture]").click();
  await ed.locator("[data-catalogue-query]").fill("mower");await ed.locator("[data-add=mower]").click();
  const mower = (await peek()).plan.items.at(-1), yard = plan.rooms.find((room) => room.id === "yard").r;
  assert(mower.kind === "mower" && mower.r[1] >= yard[1] - .01 && mower.r[3] <= yard[3] + .01, "in the garden, not in a room");
  await ed.locator("[data-mode=rooms]").click();
  await ed.locator("details.paint summary").click();
  await ed.locator("[data-solar]").selectOption("both");
  await ed.locator("[data-roof-panel-tilt]").fill("15");
  await ed.locator("[data-roof-panel-tilt]").dispatchEvent("change");
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(() => window.saved && !document.querySelector(".house-editor"));
  assert.deepEqual(await page.evaluate(() => window.saved.plan.outside), {solar:{side:"both",tilt:15}});
  await page.waitForFunction(() => card._house.inspect().baked);
  assert.equal(await page.evaluate(() => card._house.inspect().broken), false);
}));

/* A plain house with a long garden whose far part is lower, seen by one camera on the house and one on the shed. The walk is two real
   cameras' own points of one person coming up from the far end (Frigate's numbers, no picture): [across, down, seconds]. */
const GARDEN = {floors:[{id:"g", name:"Ground"}], stairs:[], openings:[],
  rooms:[{id:"cook", name:"Kitchen", f:0, r:[-3.95, -2.45, .95, 2.55], kind:"kitchen"}, {id:"den", name:"Living room", f:0, r:[.95, -2.45, 3.95, 2.55], kind:"living"},
    {id:"yard", name:"Garden", f:0, r:[-3.95, 2.55, 3.95, 14.55], kind:"garden", out:1}, {id:"low", name:"Garden", f:0, r:[-3.95, 5.35, 3.95, 14.55], kind:"garden", of:"yard", out:1, up:-.5}],
  items:[{id:"st", name:"Steps", kind:"steps", f:0, r:[-.15, 5.3, .95, 6.3]}, {id:"hut", name:"Shed", kind:"shed", f:0, r:[-3.9, 7, -1.6, 9]}],
  places:{"camera.back":{room:"den", p:[.451, 1], aim:181, h:4.4, wide:94, far:8, tilt:56}, "camera.shed":{room:"low", p:[.38, .18], aim:151, h:2.3, wide:104, far:7.25, tilt:48}}};
const WALK = [["shed", .566, .606, 0], ["shed", .552, .615, .2], ["shed", .512, .673, 3.2]];
const COMING = [[.762, .774, .2], [.734, .678, .7], [.712, .56, 1], [.695, .42, 1.8], [.675, .277, 2.8]];
const watched = (page, plan) => page.evaluate((plan) => {
  const add = (id, state, name) => [id, {entity_id:id, state, attributes:{friendly_name:name}, last_changed:new Date().toISOString(), last_updated:new Date().toISOString()}];
  window.heard = null; window.refused = false; window.left = 0;
  const connection = {...card._hass.connection, subscribeMessage:async (fn, msg) => {
    if (msg.type !== "sentient/house/people") return () => {};
    if (refused) throw {code:"not_enabled"};
    window.heard = fn; return () => { left++; if (heard === fn) heard = null; };
  }};
  card.hass = {...card._hass, connection, states:{...card._hass.states, ...Object.fromEntries([add("camera.back", "idle", "Back"), add("camera.shed", "idle", "Shed"),
    add("binary_sensor.back_person_occupancy", "off", "Person"), add("binary_sensor.shed_person_occupancy", "off", "Person")])}};
  settings.house = {plan}; settings.sentient_dashboard_cameras = ["camera.back", "camera.shed"];
  for (const notify of subscribers) notify();
}, plan);
const person = (page, id, camera, at, more = {}) => page.evaluate((row) => heard({people:[row]}), {id, camera, at, ratio:9 / 16, ago:.2, ...more});

test("whoever walks the way of a story isn't standing in a camera's view as well", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await page.evaluate(() => {   // both cameras saw a person all through the last hour; the first moment has a way past them, the second hasn't
    const seen = [{s:"off", lu:(Date.now() - 7200e3) / 1000}, {s:"on", lu:(Date.now() - 3600e3) / 1000}], callWS = card._hass.callWS, at = new Date(Date.now() - 1200e3).toISOString();
    window.recorded = {"binary_sensor.back_person_occupancy":seen, "binary_sensor.shed_person_occupancy":seen};
    const moment = (more) => ({at, kind:"visitor", say:"Somebody came in.", did:[], camera:"camera.shed", ...more});
    card._hass.callWS = async (msg) => msg.type !== "sentient/house/story" ? callWS(msg) : {periods:[{id:"today", kind:"today"}], period:"today", counts:{}, quiet:true, moments:[moment({walk:["camera.shed", "camera.back"]}), moment({})]};
  });
  await watched(page, GARDEN);
  await page.waitForFunction(() => card._profile.cameras.includes("camera.shed") && card._settings.settings.house.plan);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked);
  const button = (selector) => page.evaluate((selector) => inHouse(selector).click(), selector), look = () => page.evaluate(() => { const {walk, standing, story} = card._house.inspect(); return [story.i, Boolean(walk), standing.sort()]; });
  await button("[data-lens-to=more]");
  await button("[data-tool=story]");
  await page.waitForFunction(() => card._house.inspect().story?.i === 0, null, {timeout:15000});
  assert.deepEqual(await look(), [0, true, []], "one person, walking");
  await button("[data-tell=next]");
  assert.deepEqual(await look(), [1, false, ["camera.back", "camera.shed"]], "with no way drawn, a figure stands where somebody was seen");
}));

test("somebody outside stands where the camera saw them, on this floor of the garden, and is marked once they are gone", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  await watched(page, GARDEN);
  await page.waitForFunction(() => card._profile.cameras.includes("camera.shed") && card._settings.settings.house.plan);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && window.heard);
  const people = () => page.evaluate(() => card._house.inspect().people), one = async (n) => { await page.waitForFunction((n) => card._house.inspect().people.spots.length === n, n); return people(); };
  assert.deepEqual(await people(), {spots:[], areas:[], last:null});
  const at = [];
  for (const [i, [u, v]] of COMING.entries()) {
    await person(page, "a", "camera.back", [u, v]);
    if (i) await page.waitForFunction((was) => { const {spots} = card._house.inspect().people; return spots[0] && JSON.stringify(spots[0].p) !== was; }, JSON.stringify(at.at(-1)));
    await page.waitForFunction(() => card._house.inspect().people.spots[0]?.walking === false);
    at.push((await one(1)).spots[0].p);
  }
  for (let i = 1; i < at.length; i++) assert(at[i][1] > at[i - 1][1], `down the garden: ${JSON.stringify(at)}`);
  assert(at.every(([x, z]) => x > -3.95 && x < 3.95 && z > 2.55 && z < 14.55), `in the garden: ${JSON.stringify(at)}`);
  await page.waitForTimeout(700);
  assert.deepEqual((await people()).spots[0].p, at.at(-1), "it doesn't walk on by itself");
  await person(page, "a", "camera.back", [.7, 1]);   // the feet are below the picture
  await page.waitForFunction(() => card._house.inspect().people.areas.length === 1);
  assert.deepEqual((await people()).spots, []);
  await person(page, "a", "camera.back", COMING[2].slice(0,2));
  const spot = (await one(1)).spots[0].p;
  if (process.env.SHOTS) for (const [name, look] of [["live-shut", ""], ["live-garden", "[data-look=yard]"], ["live-watch", "[data-lens-to=watch]"]]) { if (look) await page.evaluate((s) => inHouse(s)?.click(), look); await page.waitForTimeout(1500); await page.screenshot({path:join(process.env.SHOTS, name + ".png")}); }
  await person(page, "a", "camera.back", COMING[2].slice(0,2), {over:true});
  await page.waitForFunction(() => card._house.inspect().people.last);
  assert.deepEqual((await people()).last.p.map((v) => v.toFixed(2)), spot.map((v) => v.toFixed(2)), "the last real spot");
  await page.waitForFunction(() => [...card._house.el.shadowRoot.querySelectorAll(".tag.last")].some((tag) => tag.textContent === "Last seen here"));
  await person(page, "b", "camera.shed", WALK[2].slice(1, 3));
  assert.equal((await one(1)).last, null, "somebody is seen again, so the old mark goes");
  await page.waitForFunction(() => !card._house.el.shadowRoot.querySelector(".tag.last"));

  // guests see none of it, and nothing is asked for once it is switched off or the view is closed
  await page.evaluate(() => { settings.house = {...settings.house, people:false}; for (const notify of subscribers) notify(); });
  await page.waitForFunction(() => !window.heard && left === 1 && !card._house.inspect().people.spots.length);
  await page.evaluate(() => { settings.house = {...settings.house, people:true}; for (const notify of subscribers) notify(); });
  await page.waitForFunction(() => window.heard);
  await person(page, "c", "camera.shed", WALK[0].slice(1, 3));
  await one(1);
  await page.locator("#flip, #flipn").and(page.locator(":visible")).first().click();
  await page.waitForFunction(() => !card._house.showing && !window.heard);
}));

test("a camera is lined up by standing where it sees you, and can have two lenses", async () => withPage({width:900, height:1000}, async ({page, openLayout}) => {
  const askew = structuredClone(GARDEN);
  Object.assign(askew.places["camera.back"], {aim:190, tilt:49});
  // Open the real layout editor directly; the dashboard's unrelated WebGL animation
  // need not keep competing with this interactive calibration test.
  await openLayout(askew);
  const editor = page.locator(".house-editor #edit"), peek = () => page.evaluate(() => { const {P, s, ox, oy, sel, plan} = document.querySelector(".house-editor").editor.peek(); return {s, ox, oy, sel, plan, rooms:P.rooms.length}; });
  await editor.locator('[data-mode="things"]').click();
  const tap = async ([x, z]) => {
    const {s, ox, oy} = await peek(), board = await editor.locator("svg.board").boundingBox();
    await page.mouse.click(board.x + ox + x * s, board.y + oy + z * s);
  };
  await tap([.95 + 3 * .451, 2.55]);
  assert.deepEqual((await peek()).sel, {t:"camera", id:"camera.back"});
  await editor.locator('[data-e="stand"]').click();
  await page.waitForFunction(() => window.heard);
  await editor.getByText("The camera doesn’t see you yet").waitFor();
  const {seenAt} = await module$("plan"), real = GARDEN.places["camera.back"], from = [.95 + 3 * .451, 2.55];
  for (const [x, z] of [[1, 4.6], [3, 5], [-1, 4.8], [0, 5.1], [2, 4.2]]) {
    // A real Frigate track supplies repeated fresh observations while a person
    // stands still. Keep them arriving during slower software-rendered browser runs.
    await page.evaluate(at => {
      clearInterval(window.calibrationFrames);
      const frame = () => window.heard?.({people:[{id:"me",camera:"camera.back",at,ratio:9/16,ago:.2}]});
      frame(); window.calibrationFrames=setInterval(frame,250);
    }, seenAt(real, 9 / 16)(x - from[0], z - from[1]));
    await editor.getByText("The camera sees you. Stand still").waitFor();
    const n = await page.evaluate(() => document.querySelector(".house-editor").shadowRoot.querySelectorAll(".stood").length);
    await tap([x, z]);
    await page.waitForFunction((n) => document.querySelector(".house-editor").shadowRoot.querySelectorAll(".stood").length === n + 1, n);
    if (!n) {
      // Fresh observations of the same feet and place must not inflate calibration evidence.
      await tap([x,z]);
      await editor.getByText("Move to a different spot before marking again.").waitFor();
      assert.equal(await editor.locator(".stood").count(),1);
      assert.equal(await editor.locator("[data-e=save]").isDisabled(),true);
    }
  }
  await page.evaluate(() => clearInterval(window.calibrationFrames));
  await editor.getByText("The check spot was not used to fit the angles.").waitFor();
  assert.equal(await editor.locator("[data-e=save]").isDisabled(),true,"calibration is only advice until accepted");
  if (process.env.SHOTS) await page.screenshot({path:join(process.env.SHOTS, "line-up.png")});
  await editor.locator('[data-e="better"]').click();
  const {aim, tilt} = (await peek()).plan.places["camera.back"];
  assert(Math.abs(aim - real.aim) < 3 && Math.abs(tilt - real.tilt) < 3, `${aim} ${tilt}`);
  await editor.locator('[data-e="stood"]').click();
  await page.waitForFunction(() => !window.heard);
  await editor.locator('[data-s="lenses"]').selectOption("above");
  await editor.locator('[data-v="tilt2"]').fill("30");
  await editor.locator('[data-v="tilt2"]').press("Enter");
  if (process.env.SHOTS) await page.screenshot({path:join(process.env.SHOTS, "two-lenses.png")});
  await editor.locator('[data-e="save"]').click();
  await page.waitForFunction(() => window.saved);
  const kept = await page.evaluate(() => saved.plan.places["camera.back"]);
  assert.deepEqual([kept.lenses, kept.tilt2, kept.aim], ["above", 30, aim]);
  assert(Number.isFinite(kept.aim2) && Number.isFinite(kept.wide2));
}));

test("indoor room splitting preserves every mounted position and avoids a door-sized seam", async () => {
  const {roomSplit,applyRoomSplit,wallsOf,partOf} = await module$("plan");
  const room={id:"r",name:"Study",f:0,r:[0,0,8,6],kind:"plain",area:"study",floor:{is:"boards"},walls:{is:"plain"}};
  const home={rooms:[room],items:[{id:"desk",r:[1,1,2,2]}],openings:[
    {id:"front",room:"r",side:"N",at:.5,w:2,door:1,sensor:"binary_sensor.front_door"},
    {id:"back",room:"r",side:"S",at:.9,w:.5},
    {id:"right",room:"r",side:"E",at:.5,w:.8},
  ], lamps:[{room:"r",p:[.7,.7],also:[{room:"unrelated",p:[.2,.3]}]}],things:[{room:"r",p:[.2,.3]}],cameras:[{room:"r",p:[1,.3],aim:90,h:2.4}],stash:{hidden:{room:"r",p:[.7,.8]}}};
  const position=(d)=>{const r=home.rooms.find((r)=>r.id===d.room).r;return d.p.map((v,i)=>r[i]+v*(r[i+2]-r[i]));};
  const openingPosition=(o)=>{const r=home.rooms.find((r)=>r.id===o.room).r, i="NS".includes(o.side)?0:1; return [r[i]+o.at*(r[i+2]-r[i]),r[{N:1,S:3,E:2,W:0}[o.side]]];};
  const dots=[...home.lamps,...home.things,...home.cameras,...Object.values(home.stash)], places=dots.map(position), openings=home.openings.map(openingPosition), beforeFurniture=structuredClone(home.items);
  const part=applyRoomSplit(home,room,0,"part");
  assert(part); assert.notEqual(part.r[0],4,"midpoint intersects a door");
  assert.equal(partOf(home,part),room); assert.deepEqual(part.floor,room.floor); assert.deepEqual(part.walls,room.walls);
  const near=(a,b)=>a.every((v,i)=>Math.abs(v-b[i])<.001);
  assert(dots.every((d,i)=>near(position(d),places[i])));
  assert(home.openings.every((o,i)=>near(openingPosition(o),openings[i]))); assert.equal(home.openings[0].sensor,"binary_sensor.front_door");
  assert.deepEqual(home.items,beforeFurniture);
  assert(!wallsOf(home,0).some((w)=>w.o==="z"&&Math.abs(w.c-part.r[0])<.001));
  const second=applyRoomSplit(home,part,1,"part2"); assert(second); assert.equal(second.of,"r");
  assert(dots.every((d,i)=>near(position(d),places[i]))); assert(home.openings.every((o,i)=>near(openingPosition(o),openings[i])));
  const blocked={rooms:[{id:"r",r:[0,0,2,2]}, {id:"neighbour",r:[0,-2,2,0]}],items:[],openings:[{room:"neighbour",side:"S",at:.5,w:2}]};
  const unchanged=structuredClone(blocked);
  assert.equal(roomSplit(blocked,blocked.rooms[0],0),null); assert.equal(applyRoomSplit(blocked,blocked.rooms[0],0,"no"),null); assert.deepEqual(blocked,unchanged);
});

test("on a tablet split a room, shape a recess, and save and reopen its joined sections", async () => withPage({width:1024,height:768}, async ({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Downstairs"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,6,4],kind:"none"}],openings:[{id:"door",name:"Door",room:"home",side:"E",at:.75,w:.8,door:1}],stairs:[],items:[],places:{"camera.room":{room:"home",p:[.8,.25],h:2,wide:90,far:4,aim:270},"light.salotto":{room:"home",p:[.75,.6]}}};
  await page.evaluate((plan)=>{const states={...card._hass.states,"camera.room":{entity_id:"camera.room",state:"idle",attributes:{friendly_name:"Room camera"}}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.room"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const board=await ed.locator("svg.board").boundingBox(),now=await peek();return [board.x+now.ox+x*now.s,board.y+now.oy+z*now.s];};
  const original=(await peek()).plan;
  await page.mouse.click(...await at(3,2)); await ed.locator("[data-e=splitx]").click();
  let saved=(await peek()).plan, part=saved.rooms.at(-1);
  assert.equal(part.of,"home"); assert.equal(saved.openings[0].room,part.id); assert.deepEqual(part.r,[3,0,6,4]);
  assert.equal(saved.places["camera.room"].room,part.id); assert.deepEqual(saved.places["camera.room"].p,[.6,.25]);
  assert.equal(saved.places["light.salotto"].room,part.id); assert.deepEqual(saved.places["light.salotto"].p,[.5,.6]);
  await ed.locator("[data-e=undo]").click(); assert.deepEqual((await peek()).plan.rooms,original.rooms);
  await ed.locator("[data-e=redo]").click();
  await page.mouse.click(...await at(4.5,2));
  await ed.locator("[data-e=splitz]").click(); saved=(await peek()).plan;
  assert.equal(saved.rooms.at(-1).of,"home"); assert.equal(saved.openings[0].room,saved.rooms.at(-1).id);
  // Make the lower-right section shallower, retaining its shared side with the original room.
  const from=await at(4.5,4),to=await at(4.5,3.5);
  await page.mouse.move(...from);await page.mouse.down();await page.mouse.move(...to,{steps:3});await page.mouse.up();
  saved=(await peek()).plan;
  assert.equal(saved.rooms.at(-1).r[3],3.5);
  const {wallsOf}=await module$("plan");assert(!wallsOf(saved,0).some(w=>w.rooms.length>1));
  await ed.locator("[data-e=save]").click(); await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();}); await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.rooms,saved.rooms); assert.deepEqual((await peek()).plan.openings,saved.openings); assert.deepEqual((await peek()).plan.places,saved.places);
}));

test("precise garden sections stay inside a concave outline and reject disconnected halves", async () => {
  const {gardenSection,validOutline,inShape} = await module$("ground");
  const room={out:1,r:[-4,2,4,12],shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.3],[.35,.3],[.35,1],[0,1]]};
  assert.equal(gardenSection(room,"S",.5),null,"a cut cannot join the two legs of the U over its gap");
  const north=gardenSection(room,"N",.2), east=gardenSection(room,"E",.3), west=gardenSection(room,"W",.3);
  for (const part of [north,east,west]) { assert(part);assert(validOutline(part));assert(!inShape(part,0,9)); }
  assert(Math.abs(Math.min(...east.map(p=>p[0]))-1.6)<1e-8);assert.equal(Math.max(...east.map(p=>p[0])),4);
  assert.equal(Math.max(...north.map(p=>p[1])),4);
  assert.equal(gardenSection(room,"N",1),null);assert.equal(gardenSection(room,"W",NaN),null);
});

test("on a tablet choose precise raised and lower garden sections, switch levels and reopen", async () => withPage({width:1024,height:768}, async ({page,open}) => {
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[
    {id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.3],[.35,.3],[.35,1],[0,1]],floor:{is:"gravel"}}],
    openings:[{id:"gate",name:"Gate",room:"yard",side:"E",at:.75,w:1,door:1,gate:1}],stairs:[],items:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const board=await ed.locator("svg.board").boundingBox(),now=await peek();
  await page.mouse.click(board.x+now.ox,board.y+now.oy+4*now.s);
  const settings=ed.locator("details").filter({has:page.locator("[data-level-side]")});
  const openLevel=()=>settings.locator("summary").click();
  const add=async(side,percent,height)=>{await ed.locator("[data-level-side]").selectOption(side);await ed.locator("[data-level-percent]").fill(percent);await ed.locator("[data-level-height]").fill(height);await ed.locator("[data-e=precise-level]").click();};
  const original=(await peek()).plan;
  await openLevel(); await add("S","50",".4");
  assert.deepEqual((await peek()).plan,original,"disconnected level must not alter the garden or gate");
  assert.match(await ed.locator("#e-state").textContent(),/Choose a connected section/);
  await add("N","20",".4");
  let saved=(await peek()).plan, raised=saved.rooms.at(-1);
  assert.deepEqual(raised.r,[-4,2,4,4]);assert.equal(raised.up,.4);assert.equal(raised.floor.is,"gravel");assert.equal(raised.of,"yard");
  await ed.locator("[data-level-host]").selectOption("yard");await openLevel();await add("E","30","-.8");
  saved=(await peek()).plan;const lowered=saved.rooms.at(-1);
  assert.deepEqual(lowered.r,[1.6,2,4,12]);assert.equal(lowered.up,-.8);assert.equal(lowered.of,"yard");
  const {groundOf}=await module$("ground"),ground=groundOf(saved,0);
  assert.equal(ground.at(0,3),.4);assert.equal(ground.at(3,9),-.8);assert.equal(ground.owner(0,9),null);assert.equal(ground.at(-3,9),0);
  assert.deepEqual(saved.openings,original.openings);
  await ed.locator("[data-level-host]").selectOption(raised.id);
  assert.equal(await ed.locator("[data-v=up]").inputValue(),"0.4");
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.rooms,saved.rooms);assert.deepEqual((await peek()).plan.openings,saved.openings);
}));

test("new decorative garden objects have bounded static geometry and cannot be operated as devices", async () => {
  const {FURNITURE,blocksOf}=await module$("furniture"),{OUTDOORS}=await module$("machines"),{canWork}=await module$("live");
  for(const kind of ["stonewall","flowerplanter","wheeliebin","trampoline","gardenswing"]) {
    assert(OUTDOORS.includes(kind));assert.equal(canWork({kind}),false);
    for(const turn of [0,1,2,4,6]) {
      const [_,w,d]=FURNITURE[kind],blocks=blocksOf({kind,r:[0,0,w,d],turn});
      assert(blocks.length>1&&blocks.length<50);
      assert(blocks.every(b=>b.every(Number.isFinite)&&b[0]<b[3]&&b[1]<b[4]&&b[2]<b[5]));
    }
  }
});

test("on a tablet place and rotate a stone wall, planter and wheelie bin then reopen", async () => withPage({width:1024,height:768}, async ({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},{id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.3],[.35,.3],[.35,1],[0,1]]}],openings:[],stairs:[],items:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const {holds}=await module$("ground");
  for (const kind of ["stonewall","flowerplanter","wheeliebin"]) {
    await ed.locator("[data-mode=furniture]").click(); await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator("[data-add="+kind+"]").click();
    const {plan}=await peek(),item=plan.items.at(-1);assert.equal(item.kind,kind);assert.equal(item.device,undefined);
    assert(holds(plan.rooms[1],(item.r[0]+item.r[2])/2,(item.r[1]+item.r[3])/2));
    await ed.locator("[data-e=twist]").click();assert.notEqual((await peek()).plan.items.at(-1).turn,item.turn);
  }
  const expected=(await peek()).plan.items;
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.items,expected);
}));

test("openings fit the actual sections of joined walls and avoid neighbouring openings", async()=>{
  const {openingRuns,openingSlots}=await module$("plan");
  const main={id:"main",f:0,r:[0,0,4,4]},part={id:"part",of:"main",f:0,r:[4,2,6,4]},neighbour={id:"other",f:0,r:[0,-2,4,0]};
  const home={rooms:[main,part,neighbour],openings:[{id:"otherdoor",room:"other",side:"S",at:.5,w:1},{id:"own",room:"main",side:"E",at:.25,w:.8}]};
  assert.deepEqual(openingRuns(home,main,"E").map(w=>[w.a,w.b]),[[0,2]]);
  assert.deepEqual(openingRuns(home,part,"W"),[],"the joined side is not a wall");
  const near=(a,b)=>a.length===b.length&&a.every((pair,i)=>pair.every((v,k)=>Math.abs(v-b[i][k])<1e-8));
  assert(near(openingSlots(home,main,"E",.8,"own"),[[.45,1.55]]));
  assert.deepEqual(openingSlots(home,main,"E",.8),[],"another door cannot overlap the original on this short wall");
  assert(near(openingSlots(home,main,"N",.8),[[.45,1.05],[2.95,3.55]]),"the neighbouring room's opening also occupies the shared wall");
  assert.deepEqual(openingSlots(home,main,"E",3,"own"),[]);
});

test("on a tablet precisely position an opening on a split wall, reject the open join and keep its sensor", async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Downstairs"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,4,4],kind:"none"},{id:"part",name:"Living room",f:0,r:[4,2,6,4],kind:"none",of:"home"}],openings:[{id:"door",name:"Back door",room:"home",side:"E",at:.25,w:.8,door:1,sensor:"binary_sensor.back"}],stairs:[],items:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const board=await ed.locator("svg.board").boundingBox(),now=await peek();return [board.x+now.ox+x*now.s,board.y+now.oy+z*now.s];};
  await ed.locator("[data-mode=doors]").click();await page.mouse.click(...await at(4,1));
  const precise=ed.locator("details").filter({has:page.locator("[data-wall-position]")});
  await precise.locator("summary").click();await ed.locator("[data-wall-position]").fill("3");await ed.locator("[data-e=placeopening]").click();
  assert.equal((await peek()).plan.openings[0].at,.25);assert.match(await ed.locator("#e-state").textContent(),/clear stretch of wall/);
  await ed.locator("[data-wall-position]").fill("1.2");await ed.locator("[data-e=placeopening]").click();
  let opening=(await peek()).plan.openings[0];assert.equal(opening.at,.3);assert.equal(opening.sensor,"binary_sensor.back");assert.equal(opening.room,"home");
  await ed.locator("[data-v=o]").fill("3");await ed.locator("[data-v=o]").press("Tab");
  opening=(await peek()).plan.openings[0];assert.equal(opening.w,.8,"wide opening would reach across the join");assert.equal(opening.at,.3);
  await ed.locator("[data-e=undo]").click();assert.equal((await peek()).plan.openings[0].at,.25);
  await ed.locator("[data-e=redo]").click();assert.equal((await peek()).plan.openings[0].at,.3);
  // Drag towards the open seam: the editor may choose another wall, never leave a door in the open join.
  const from=await at(4,1.2),to=await at(4,3.3);
  await page.mouse.move(...from);await page.mouse.down();await page.mouse.move(...to,{steps:4});await page.mouse.up();
  const {plan:moved}=await peek(), now=moved.openings[0],host=moved.rooms.find(r=>r.id===now.room),axis="NS".includes(now.side)?0:1;
  const centre=host.r[axis]+now.at*(host.r[axis+2]-host.r[axis]);
  const {openingSlots}=await module$("plan");assert(openingSlots(moved,host,now.side,now.w,now.id).some(([a,b])=>centre>=a-.001&&centre<=b+.001));
  assert.equal(now.sensor,"binary_sensor.back");
  await ed.locator("[data-e=undo]").click();assert.equal((await peek()).plan.openings[0].at,.3);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.openings,[opening]);
}));

test("ordinary layout still adds doors and windows without crossing other openings", async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);await page.evaluate(()=>{card.remove();edit();});
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const before=(await peek()).plan.openings.length,{openingSlots}=await module$("plan");
  for (const [kind,i] of [["door",1],["window",2]]) {
    await ed.locator("[data-mode=doors]").click();await ed.locator("[data-e="+kind+"]").click();
    const {plan}=await peek(),o=plan.openings.at(-1),r=plan.rooms.find(r=>r.id===o.room),axis="NS".includes(o.side)?0:1;
    assert.equal(plan.openings.length,before+i);assert.equal(Boolean(o.door),kind==="door");
    const centre=r.r[axis]+o.at*(r.r[axis+2]-r.r[axis]);
    assert(openingSlots(plan,r,o.side,o.w,o.id).some(([a,b])=>centre>=a-.001&&centre<=b+.001));
  }
}));

test("precise staircase choices are clear, join real heights, and do not overlap another staircase", async()=>{
  const {stepChoices,groundOf}=await module$("ground");
  const home={rooms:[{id:"home",f:0,r:[0,-3,8,0]},{id:"yard",f:0,out:1,r:[0,0,8,10]},{id:"lower",of:"yard",f:0,out:1,r:[0,5,8,10],up:-.8},{id:"raised",of:"yard",f:0,out:1,r:[0,0,8,2],up:.4}],items:[]};
  const choices=stepChoices(home,0,"yard");assert(choices.some(c=>c.low===-.8&&c.high===0));assert(choices.some(c=>c.low===0&&c.high===.4));
  const low=choices.find(c=>c.low===-.8),occupied={...home,items:[{id:"s",kind:"steps",f:0,r:low.r}]};
  const flight=groundOf(occupied).flights[0];assert.deepEqual([flight.up,flight.high],[-.8,0]);
  const next=stepChoices(occupied,0,"yard");assert(next.some(c=>c.low===-.8&&c.high===0));
  assert(next.every(c=>!(c.r[0]<low.r[2]&&c.r[2]>low.r[0]&&c.r[1]<low.r[3]&&c.r[3]>low.r[1])));
  const concave=structuredClone(home);concave.rooms[2].shape=[[0,0],[1,0],[1,1],[.65,1],[.65,.1],[.35,.1],[.35,1],[0,1]];
  assert(!stepChoices(concave,0,"yard").some(c=>c.low===-.8&&c.r[0]<4&&c.r[2]>4&&c.r[3]>5.5),"the U-shaped gap cannot host steps across absent lower ground");
  const blocked={...home,items:[{id:"x",kind:"stonewall",f:0,r:[0,4,8,8]}]};assert(!stepChoices(blocked,0,"yard").some(c=>c.low===-.8));
  const separate={rooms:[{id:"a",f:0,out:1,r:[0,0,4,4]},{id:"b",f:0,out:1,r:[0,4,4,8],up:-.8}],items:[]};
  assert.deepEqual(stepChoices(separate,0,"a"),[],"do not place stairs over a separate garden's potential fence");
});

test("on a tablet choose two different garden transitions, preview stairs and keep handrails", async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,-3,8,0],kind:"none"},{id:"yard",name:"Garden",f:0,r:[0,0,8,10],kind:"garden",out:1},{id:"lower",name:"Garden",of:"yard",f:0,r:[0,5,8,10],kind:"garden",out:1,up:-.8},{id:"raised",name:"Garden",of:"yard",f:0,r:[0,0,8,2],kind:"garden",out:1,up:.4}],openings:[],items:[],stairs:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const board=await ed.locator("svg.board").boundingBox(),now=await peek();return [board.x+now.ox+x*now.s,board.y+now.oy+z*now.s];};
  const choose=async(match)=>{await ed.locator("[data-mode=rooms]").click();await page.mouse.click(...await at(4,3.5));await ed.locator("[data-e=choose-step]").click();const options=await ed.locator("[data-step-choice] option").allTextContents();const i=options.findIndex(v=>v.includes(match));assert(i>0);await ed.locator("[data-step-choice]").selectOption(String(i-1));assert.equal(await ed.locator("[data-step-preview]").count(),1);await ed.locator("[data-e=place-step]").click();};
  await choose("−0.8 m → +0.0 m");await ed.locator("[data-s=rail]").selectOption("both");
  await choose("+0.0 m → +0.4 m");
  const saved=(await peek()).plan,{groundOf}=await module$("ground"),flights=groundOf(saved,0).flights;
  assert.deepEqual(flights.map(f=>[f.up,f.high]),[[-.8,0],[0,.4]]);assert.equal(saved.items[0].rail,"both");
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan.items,saved.items);
}));

test("garden play furniture can be added and saved without becoming device controls", async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,-3,8,0],kind:"none"},{id:"yard",name:"Garden",f:0,r:[0,0,8,10],kind:"garden",out:1}],openings:[],items:[],stairs:[],places:{}};
  await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  for(const kind of ["trampoline","gardenswing"]){await ed.locator("[data-mode=furniture]").click();await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator("[data-add="+kind+"]").click();const o=(await peek()).plan.items.at(-1);assert.equal(o.kind,kind);assert.equal(o.device,undefined);assert(o.r[1]>=0);}
  const expected=(await peek()).plan.items;await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan.items,expected);
}));

test("eight extra catalogue pieces stay bounded at different sizes and are purely decorative", async()=>{
  const {FURNITURE,blocksOf}=await module$("furniture"),{OUTDOORS}=await module$("machines"),{canWork}=await module$("live");
  const indoors=["shoerack","coatstand","laundrybasket","kitchenbin"],outdoors=["metalrail","hedge","greenhouse","picnictable"];
  for(const kind of [...indoors,...outdoors]) {
    assert.equal(OUTDOORS.includes(kind),outdoors.includes(kind));assert.equal(canWork({kind}),false);
    const [name,w,d]=FURNITURE[kind];assert(name);
    for(const [width,depth] of [[w,d],[.1,.1],[6,3]]) for(const turn of [0,2,4,6]) {
      const r=[0,0,width,depth],blocks=blocksOf({kind,r,turn});assert(blocks.length>=3&&blocks.length<=40,kind);
      assert(blocks.every(b=>b.every(Number.isFinite)&&b[0]>=-1e-6&&b[2]>=-1e-6&&b[3]<=width+1e-6&&b[5]<=depth+1e-6&&b[0]<b[3]&&b[1]<b[4]&&b[2]<b[5]),kind);
    }
  }
});

for(const [group,kinds,out] of [["interior",["shoerack","coatstand","laundrybasket","kitchenbin"],false],["garden",["metalrail","hedge","greenhouse","picnictable"],true]]) {
  test(`on a tablet place and reopen the four new ${group} catalogue pieces`,async()=>withPage({width:1024,height:768},async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,8,6],kind:"none"},{id:"yard",name:"Garden",f:0,r:[0,6,8,16],kind:"garden",out:1}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate((plan)=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    for(const kind of kinds){
      await ed.locator("[data-mode=furniture]").click(); await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator("[data-add="+kind+"]").click();
      const o=(await peek()).plan.items.at(-1),room=plan.rooms[out?1:0];assert.equal(o.kind,kind);assert.equal(o.device,undefined);assert.equal(await ed.locator("[data-s=device]").count(),0);
      assert(o.r[0]>=room.r[0]&&o.r[1]>=room.r[1]&&o.r[2]<=room.r[2]&&o.r[3]<=room.r[3],kind);
      await ed.locator("[data-e=twist]").click();assert.notEqual((await peek()).plan.items.at(-1).turn,o.turn);
    }
    const expected=(await peek()).plan.items;await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan.items,expected);
  }));
}

test("the eight new pieces bake into finite model geometry without new controls", async()=>{
  const {FURNITURE}=await module$("furniture"),{buildFloor}=await module$("model"),{linksOf}=await module$("live");
  const indoors=["shoerack","coatstand","laundrybasket","kitchenbin"],outdoors=["metalrail","hedge","greenhouse","picnictable"];
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",r:[0,0,10,6],f:0,kind:"none"},{id:"yard",name:"Garden",r:[0,6,10,14],f:0,kind:"garden",out:1}],openings:[],stairs:[],items:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  for(const [kinds,z] of [[indoors,1],[outdoors,8]]) for(const [i,kind] of kinds.entries()){const [,w,d]=FURNITURE[kind],x=.5+i*2.4;home.items.push({id:kind,kind,f:0,r:[x,z,x+w,z+d]});}
  const before=buildFloor({...home,items:[]},0,{}),after=buildFloor(home,0,{}),a=before.mesh.geometry.attributes.position.array,b=after.mesh.geometry.attributes.position.array;
  assert(b.length>a.length);assert(b.length-a.length<150000,"static objects do not add unbounded geometry");assert(b.every(Number.isFinite));
  assert.deepEqual(linksOf({states:{},entities:{}},{things:[],lamps:[],climate:[]},home),[]);
});

test("a wider door style grows only as far as its real wall and other openings allow", async()=>{
  const {styleOpeningFit,openingSlots}=await module$("plan");
  const room={id:"r",f:0,r:[0,0,4,2.592]},neighbour={id:"n",f:0,r:[0,2.592,4,4.692]},o={id:"wide",room:"r",side:"W",at:.5,w:1.4},garage={id:"garage",room:"n",side:"W",at:.5,w:2.4};
  const home={rooms:[room,neighbour],openings:[o,garage]},before=structuredClone(home);
  const fit=styleOpeningFit(home,room,o,2.4); assert(fit&&fit.width>=2&&fit.width<2.4&&fit.at<o.at);
  assert(openingSlots(home,room,o.side,fit.width,o.id).some(([a,b])=>fit.at*2.592>=a&&fit.at*2.592<=b));
  assert.deepEqual(home,before,"loaded overlapping legacy garage and original window are never rewritten by measuring the fit");
  const open={rooms:[{id:"r",f:0,r:[0,0,4,4]}],openings:[{...o,at:.2}]};
  const exact=styleOpeningFit(open,open.rooms[0],open.openings[0],2.4);assert.equal(exact.width,2.4);assert(exact.at>.2);
  const short={rooms:[{id:"r",f:0,r:[0,0,4,.9]}],openings:[{...o,w:.8}]};
  assert.equal(styleOpeningFit(short,short.rooms[0],short.openings[0],2.4),null,"no wider style when there is no room to expand at all");
  const joined={rooms:[{id:"r",f:0,r:[0,0,4,4]},{id:"p",f:0,of:"r",r:[-2,1.3,0,4]}],openings:[{...o,at:.15,w:.8}]};
  const small=styleOpeningFit(joined,joined.rooms[0],joined.openings[0],2.4);
  assert(small&&small.width<1.3&&small.at*4+small.width/2<=1.25,"cannot widen across the open join");
});

test("covered house fixture widens sliding style safely and retains its blind and legacy garage", async()=>withPage({width:1280,height:800},async({page,open})=>{
  await open(true);await alive(page);await covered(page);
  await page.evaluate(()=>{for(const o of settings.house.plan.openings){delete o.blind;delete o.cover;}card.remove();edit();});
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const original=(await peek()).plan,wide=original.openings.find(o=>o.id==="wide"),room=original.rooms.find(r=>r.id===wide.room),garage=original.openings.find(o=>o.id==="garage");
  const board=await ed.locator("svg.board").boundingBox(),now=await peek();
  await ed.locator("[data-mode=doors]").click();await page.mouse.click(board.x+now.ox+room.r[0]*now.s,board.y+now.oy+(room.r[1]+wide.at*(room.r[3]-room.r[1]))*now.s);
  await ed.locator("[data-s=blind]").selectOption("venetian");await ed.locator("[data-s=cover]").selectOption("cover.back");
  await ed.locator("[data-s=door]").selectOption("sliding");
  const result=(await peek()).plan,after=result.openings.find(o=>o.id==="wide"),{openingSlots}=await module$("plan");
  assert.deepEqual([after.door,after.style,after.blind,after.cover],[1,"sliding","venetian","cover.back"]);assert(after.w>=2&&after.w<2.4);
  const centre=room.r[1]+after.at*(room.r[3]-room.r[1]);assert(openingSlots(result,room,"W",after.w,after.id).some(([a,b])=>centre>=a&&centre<=b));
  assert.deepEqual(result.openings.find(o=>o.id==="garage"),garage);
  await ed.locator("[data-e=undo]").click();assert.equal((await peek()).plan.openings.find(o=>o.id==="wide").w,wide.w);
  await ed.locator("[data-e=redo]").click();await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  assert.deepEqual(await page.evaluate(()=>window.saved.plan.openings.find(o=>o.id==="wide")),after);
}));

test("a completely blocked wider door style leaves the original opening and sensor untouched", async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);const plan={floors:[{id:"f",name:"Ground"}],rooms:[{id:"r",name:"Kitchen",f:0,r:[0,0,4,.9],kind:"none"}],openings:[{id:"o",name:"Back door",room:"r",side:"W",at:.5,w:.8,door:1,sensor:"binary_sensor.back"}],stairs:[],items:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);const ed=page.locator(".house-editor");await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),original=(await peek()).plan,board=await ed.locator("svg.board").boundingBox(),now=await peek();
  await ed.locator("[data-mode=doors]").click();await page.mouse.click(board.x+now.ox,board.y+now.oy+.45*now.s);await ed.locator("[data-s=door]").selectOption("sliding");
  assert.deepEqual((await peek()).plan,original);assert.match(await ed.locator("#e-state").textContent(),/clear stretch of wall/);
}));

test("precise decoration placement checks the turned footprint, concave outline, levels and collisions", async()=>{
  const {precisePieceSpot}=await module$("ground");
  const room={id:"r",f:0,r:[0,0,4,4]},piece={id:"x",f:0,r:[0,0,2,1],turn:1},home={rooms:[room],items:[]};
  assert.equal(precisePieceSpot(home,room,piece,.7,2),null,"45 degree footprint extends through the wall");
  assert.deepEqual(precisePieceSpot(home,room,piece,2,2),[1,1.5,3,2.5]);
  assert.equal(precisePieceSpot(home,room,piece,2,2,[{id:"other",f:0,r:[1.9,1.9,2.2,2.2]}]),null);
  assert.deepEqual(precisePieceSpot(home,room,piece,2,2,[{id:"rug",kind:"rug",f:0,r:[1,1,3,3]}]),[1,1.5,3,2.5],"a floor rug may sit underneath");
  const yard={id:"yard",f:0,out:1,r:[0,0,10,10],shape:[[0,0],[1,0],[1,1],[.55,1],[.55,.55],[.45,.55],[.45,1],[0,1]]};
  const outdoor={id:"x",f:0,r:[0,0,2,4]},garden={rooms:[yard],items:[]};
  assert.equal(precisePieceSpot(garden,yard,outdoor,5,6),null,"all corners fit but the U-shaped notch crosses the footprint");
  assert.deepEqual(precisePieceSpot(garden,yard,outdoor,2,6),[1,4,3,8]);
  const main={id:"main",f:0,out:1,r:[0,0,10,10]},lower={id:"lower",of:"main",f:0,out:1,r:[4,4,8,8],up:-.8},levels={rooms:[main,lower],items:[]};
  assert.equal(precisePieceSpot(levels,main,piece,4,5),null,"the level edge must not pass under the item");
  assert.deepEqual(precisePieceSpot(levels,lower,piece,2,2),[5,5.5,7,6.5]);
  assert.equal(precisePieceSpot(home,room,piece,NaN,2),null);
});

test("measured decoration size and position validate the new turned footprint",async()=>{
  const {preciseSizedPieceSpot,groundOf}=await module$("ground");
  const yard={id:"yard",f:0,out:1,r:[0,0,10,10],shape:[[0,0],[1,0],[1,1],[.55,1],[.55,.55],[.45,.55],[.45,1],[0,1]]},
    lower={id:"lower",f:0,out:1,of:"yard",r:[0,0,3,3],up:-.5},
    piece={id:"bench",f:0,kind:"gardenbench",r:[7.85,.71,9.15,1.29],turn:3},
    home={rooms:[yard,lower],items:[piece]},G=groundOf(home,0),before=JSON.stringify(home);
  const fit=(room,x,z,w,d,obstacles=home.items)=>preciseSizedPieceSpot(home,room,piece,x,z,w,d,.1,obstacles,G);
  const expected=[1.2,.6,1.8,2.4];
  assert.deepEqual(fit(lower,1.5,1.5,1.8,.6),expected,"quarter turn swaps saved box dimensions before eighth-turn footprint validation");
  assert.equal(fit(yard,5,7,1.8,.6),null,"notch is not a clear placement");
  assert.equal(fit(yard,2.9,1.5,1.8,.6),null,"the newly sized footprint crosses a level");
  assert.equal(fit(lower,1.5,1.5,1.8,.6,[{id:"other",f:0,r:[1.6,1.6,2,2]}]),null);
  for(const invalid of [0,.05,-.3,NaN,Infinity,401])assert.equal(fit(lower,1.5,1.5,invalid,.6),null);
  assert.equal(JSON.stringify(home),before,"preview calculation must not mutate any part of the original plan");
});

test("desktop previews a newly sized decoration, checks its real footprint and saves one undoable change",async()=>withPage({width:1280,height:820},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"Living room",f:0,r:[0,-3,10,0],kind:"none"},{id:"garden",name:"Garden",f:0,r:[0,0,10,10],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.55,1],[.55,.55],[.45,.55],[.45,1],[0,1]]},{id:"lower",name:"Garden",f:0,r:[0,0,3,3],kind:"garden",out:1,of:"garden",up:-.4}],openings:[],stairs:[],places:{},items:[{id:"bench",kind:"gardenbench",f:0,r:[7.85,.71,9.15,1.29],turn:3},{id:"planter",kind:"flowerplanter",f:0,r:[.1,.1,.5,.5]}]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  await ed.locator("[data-mode=furniture]").click();
  const board=await ed.locator("svg.board").boundingBox(),n=await peek();
  await page.mouse.click(board.x+n.ox+8.5*n.s,board.y+n.oy+n.s);
  const det=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await det.locator("summary").click();
  const before=await peek(),set=async(x,z,w,d)=>{
    await ed.locator("[data-piece-x]").fill(x);await ed.locator("[data-piece-z]").fill(z);
    await ed.locator("[data-piece-w]").fill(w);await ed.locator("[data-piece-d]").fill(d);
  };
  await set("5","7","1.8",".6");await ed.locator("[data-e=preview-piece]").click();
  assert.equal(await ed.locator("[data-piece-preview]").count(),0);assert.deepEqual((await peek()).plan,before.plan);
  await ed.locator("[data-piece-room]").selectOption("lower");await set("1.5","1.5","1.8",".6");await ed.locator("[data-e=preview-piece]").click();
  assert.equal(await ed.locator("[data-piece-preview]").count(),1);
  assert.match(await ed.locator("[data-piece-preview]").getAttribute("transform"),/^rotate\(45 /);
  assert.deepEqual((await peek()).plan,before.plan);assert.equal((await peek()).undo,before.undo);
  assert.equal(await ed.locator("[data-e=save]").isEnabled(),false,"preview does not dirty the saved layout");
  await ed.locator("[data-piece-w]").fill("0");assert.equal(await ed.locator("[data-piece-preview]").count(),0);
  await ed.locator("[data-e=placepiece]").click();assert.deepEqual((await peek()).plan,before.plan);
  await ed.locator("[data-piece-w]").fill("1.8");await ed.locator("[data-e=placepiece]").click();
  const after=await peek();
  assert.equal(after.undo,before.undo+1,"size and position are one editor change");
  assert.deepEqual(after.plan.items[0],{...before.plan.items[0],r:[1.2,.6,1.8,2.4]});
  assert.deepEqual(after.plan.items[1],before.plan.items[1]);assert.deepEqual(after.plan.rooms,before.plan.rooms);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before.plan);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after.plan);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan,after.plan);
}));

for(const [device,size] of [["tablet",{width:1024,height:768}],["phone",{width:390,height:844}]])test(`touch precisely previews and resizes unlinked garden structures and leaves mapped sheds alone on a ${device}`,async()=>withPage(size,async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"Living room",f:0,r:[0,-3,10,0],kind:"none"},{id:"garden",name:"Garden",f:0,r:[0,0,10,8],kind:"garden",out:1},{id:"lower",name:"Garden",f:0,r:[0,0,3,3],kind:"garden",out:1,of:"garden",up:-.4}],
    openings:[{id:"shed-door",name:"Shed door",room:"shed",side:"S",at:.5,w:.7,door:1}],stairs:[],places:{},
    items:[{id:"tramp",name:"Trampoline",kind:"round",f:0,r:[7,1,9,3]},{id:"shed",name:"Shed",kind:"shed",f:0,r:[6,5,9,7]},{id:"shed2",name:"Store shed",kind:"shed",f:0,r:[4,4,5.4,5.4]}]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await ed.locator("[data-mode=things]").tap();await page.touchscreen.tap(...await at(8,2));
  const det=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await det.locator("summary").tap();
  const before=await peek();await ed.locator("[data-piece-room]").selectOption("lower");
  await ed.locator("[data-piece-x]").fill("1.5");await ed.locator("[data-piece-z]").fill("1.5");await ed.locator("[data-piece-w]").fill("1.2");
  assert.equal(await ed.locator("[data-piece-d]").count(),0,"a round structure uses one diameter");
  await ed.locator("[data-e=preview-piece]").tap();
  assert.equal(await ed.locator("[data-piece-preview]").count(),1);assert.deepEqual((await peek()).plan,before.plan);
  await ed.locator("[data-e=placepiece]").tap();
  const after=await peek();assert.deepEqual(after.plan.items[0],{...before.plan.items[0],r:[.9,.9,2.1,2.1]});
  assert.deepEqual(after.plan.items[1],before.plan.items[1]);assert.deepEqual(after.plan.openings,before.plan.openings);
  await page.touchscreen.tap(...await at(7.5,6));assert.equal((await peek()).sel.id,"shed");
  assert.equal(await ed.locator("[data-piece-room]").count(),0,"a shed with mapped openings is deliberately excluded");
  await page.touchscreen.tap(...await at(4.7,4.7));assert.equal((await peek()).sel.id,"shed2");
  await det.locator("summary").tap();
  await ed.locator("[data-piece-x]").fill("4.5");await ed.locator("[data-piece-z]").fill("1.5");
  await ed.locator("[data-piece-w]").fill("1.6");await ed.locator("[data-piece-d]").fill("1.1");
  await ed.locator("[data-e=preview-piece]").tap();assert.equal(await ed.locator("[data-piece-preview]").count(),1);
  assert.deepEqual((await peek()).plan,after.plan);
  await ed.locator("[data-e=placepiece]").tap();
  const final=(await peek()).plan;assert.deepEqual(final.items[2],{...after.plan.items[2],r:[3.7,.95,5.3,2.05]});
  assert.deepEqual(final.openings,after.plan.openings);assert.deepEqual(final.rooms,after.plan.rooms);
  await ed.locator("[data-e=save]").tap();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan,final);
},true));

test("on a tablet precisely position outdoor decoration within a selected level and save", async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"Living room",f:0,r:[0,-3,10,0],kind:"none"},{id:"garden",name:"Garden",f:0,r:[0,0,10,10],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.55,1],[.55,.55],[.45,.55],[.45,1],[0,1]]},{id:"lower",name:"Garden",f:0,r:[0,0,3,2],kind:"garden",out:1,of:"garden",up:-.4}],openings:[],stairs:[],places:{},items:[{id:"bench",kind:"gardenbench",f:0,r:[7.85,.71,9.15,1.29]},{id:"planter",kind:"flowerplanter",f:0,r:[.2,.2,1.4,.75]}]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await ed.locator("[data-mode=furniture]").click();await page.mouse.click(...await at(8.5,1));
  const det=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await det.locator("summary").click();
  const place=async(x,z)=>{await ed.locator("[data-piece-x]").fill(x);await ed.locator("[data-piece-z]").fill(z);await ed.locator("[data-e=placepiece]").click();};
  const old=(await peek()).plan;await place("5","7");assert.deepEqual((await peek()).plan,old);assert.match(await ed.locator("#e-state").textContent(),/clear space/);
  await ed.locator("[data-piece-room]").selectOption("lower");await place(".8",".5");assert.deepEqual((await peek()).plan,old,"cannot overlap the planter");
  await place("2.1","1.2");const saved=(await peek()).plan;assert.deepEqual(saved.items.find(o=>o.id==="bench").r,[1.45,.91,2.75,1.49]);
  assert.deepEqual(saved.items.find(o=>o.id==="planter"),old.items.find(o=>o.id==="planter"));assert.deepEqual(saved.rooms,old.rooms);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan.items,old.items);await ed.locator("[data-e=redo]").click();
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan.items,saved.items);
}));

test("precise furniture placement preserves 45 degree rotation and does not expose device-bound controls",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"main",name:"Living room",f:0,r:[0,0,4,4],kind:"none"},{id:"part",name:"Living room",f:0,r:[4,0,7,4],kind:"none",of:"main"}],openings:[],stairs:[],places:{},items:[{id:"rack",kind:"shoerack",f:0,r:[1.5,1.8,2.35,2.12],turn:1},{id:"tv",kind:"tv",f:0,r:[.5,.4,1.9,.8],device:"media_player.salotto"}]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};await ed.locator("[data-mode=furniture]").click();await page.mouse.click(...await at(1.925,1.96));
  const det=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await det.locator("summary").click();
  const old=(await peek()).plan;await ed.locator("[data-piece-x]").fill(".2");await ed.locator("[data-e=placepiece]").click();assert.deepEqual((await peek()).plan,old);
  await ed.locator("[data-piece-room]").selectOption("part");await ed.locator("[data-piece-x]").fill("1.4");await ed.locator("[data-piece-z]").fill("2.2");await ed.locator("[data-e=placepiece]").click();
  const saved=(await peek()).plan;assert.equal(saved.items[0].turn,1);assert.deepEqual(saved.items[0].r,[4.975,2.04,5.825,2.36]);assert.deepEqual(saved.items[1],old.items[1]);
  await page.mouse.click(...await at(1.2,.6));assert.equal(await ed.locator("[data-piece-room]").count(),0,"live device-bound furniture stays on its ordinary workflow");
}));

test("garden corner changes preserve visible and hidden cameras and a hidden light's secondary position",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const hiddenCamera={room:"yard",p:[.5,.4],h:2.4,wide:90,far:5,aim:180,tilt:45,lenses:"beside",aim2:90,wide2:75,tilt2:35},
    hiddenLight={room:"home",p:[.5,.5],area:"salotto",also:[{room:"yard",p:[.5,.4]}]},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},{id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1}],openings:[],stairs:[],items:[],hidden:["camera.hidden","light.salotto"],places:{"camera.hidden":hiddenCamera,"camera.visible":{room:"yard",p:[.5,.4],h:2.4,wide:90,far:5,aim:180},"light.salotto":hiddenLight}};
  await page.evaluate(plan=>{const states={...card._hass.states};for(const id of ["camera.hidden","camera.visible"])states[id]={entity_id:id,state:"idle",attributes:{friendly_name:id}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.hidden","camera.visible"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const board=await ed.locator("svg.board").boundingBox(),n=await peek();return [board.x+n.ox+x*n.s,board.y+n.oy+z*n.s];};
  const world=(p,spot)=>{const r=p.rooms.find(r=>r.id===spot.room).r;return [r[0]+spot.p[0]*(r[2]-r[0]),r[1]+spot.p[1]*(r[3]-r[1])];};
  const before=(await peek()).plan;
  assert.deepEqual(world(before,before.places["camera.hidden"]),[0,6]);assert.deepEqual(world(before,before.places["camera.visible"]),[0,6]);assert.deepEqual(world(before,before.places["light.salotto"].also[0]),[0,6]);
  await page.mouse.click(...await at(0,3));await ed.locator("[data-e=corners]").click();
  const a=await at(-4,12),b=await at(-6,12);await page.mouse.move(...a);await page.mouse.down();await page.mouse.move(...b,{steps:5});await page.mouse.up();
  const after=(await peek()).plan;assert.deepEqual(after.rooms[1].r,[-6,2,4,12]);assert.deepEqual(after.hidden,before.hidden);
  assert.deepEqual(after.places["camera.hidden"],{...before.places["camera.hidden"],p:[.6,.4]});
  assert.deepEqual(after.places["camera.visible"],{...before.places["camera.visible"],p:[.6,.4]});
  assert.deepEqual(after.places["light.salotto"],{...before.places["light.salotto"],also:[{room:"yard",p:[.6,.4]}]});
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-mode=things]").click();await ed.locator("details.show summary").click();
  assert.equal(await ed.locator('[data-show="camera.hidden"]').isChecked(),false);assert.equal(await ed.locator('[data-show="light.salotto"]').isChecked(),false);
  await ed.locator('[data-show="camera.hidden"]').check();await ed.locator('[data-show="light.salotto"]').check();
  const shown=(await peek()).plan;assert(!shown.hidden?.includes("camera.hidden")&&!shown.hidden?.includes("light.salotto"));
  assert.deepEqual(shown.places["camera.hidden"],after.places["camera.hidden"]);assert.deepEqual(shown.places["light.salotto"],after.places["light.salotto"]);
  assert.deepEqual(world(shown,shown.places["camera.hidden"]),[0,6]);assert.deepEqual(world(shown,shown.places["camera.visible"]),[0,6]);assert.deepEqual(world(shown,shown.places["light.salotto"].also[0]),[0,6]);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,shown);
}));

test("when a removed garden corner leaves a fitting outside the box hidden and visible positions clamp alike",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const camera={room:"yard",p:[.1,.5],aim:180,h:2.4,wide:90,far:5},plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},{id:"yard",name:"Garden",f:0,r:[-6,2,4,12],kind:"garden",out:1,shape:[[.2,0],[1,0],[1,1],[.2,1],[0,.5]]}],openings:[],stairs:[],items:[],hidden:["camera.hidden"],places:{"camera.hidden":camera,"camera.visible":camera}};
  await page.evaluate(plan=>{const states={...card._hass.states};for(const id of ["camera.hidden","camera.visible"])states[id]={entity_id:id,state:"idle",attributes:{friendly_name:id}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.hidden","camera.visible"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const board=await ed.locator("svg.board").boundingBox(),n=await peek();return [board.x+n.ox+x*n.s,board.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(0,3));await page.mouse.click(...await at(-6,7));await ed.locator("[data-e=dropcorner]").click();
  const after=(await peek()).plan;assert.deepEqual(after.rooms[1].r,[-4,2,4,12]);assert.deepEqual(after.places["camera.hidden"].p,[0,.5]);assert.deepEqual(after.places["camera.visible"].p,[0,.5]);assert.deepEqual(after.hidden,["camera.hidden"]);
}));

test("join rectangular sections safely preserves the shared room and all fitting coordinates",async()=>{
  const {roomJoin,applyRoomJoin,wallsOf,partOf}=await module$("plan");
  const {usual}=await module$("furniture");
  const a={id:"home",name:"Living room",f:0,r:[0,0,4,4],kind:"living",area:"salotto",floor:{is:"boards"}},
    b={id:"part",name:"Living room",f:0,r:[4,0,8,4],kind:"none",of:"home",floor:{is:"boards"}},
    c={id:"other",name:"Living room",f:0,r:[4,4,8,7],kind:"none",of:"home"};
  const home={rooms:[a,b,c],items:[{id:"rack",kind:"shoerack",f:0,r:[6,1,7,2]}],openings:[
    {id:"front",room:"home",side:"N",at:.5,w:1,door:1,sensor:"binary_sensor.front"},
    {id:"right",room:"part",side:"E",at:.5,w:1,door:1,sensor:"binary_sensor.back"},
    {id:"window",room:"part",side:"N",at:.5,w:1,blind:"roller",cover:"cover.blind"},
  ],lamps:[{id:"light.x",room:"part",p:[.5,.75],also:[{room:"otherRoom",p:[.5,.5]}]}],things:[{room:"home",p:[.5,.5]}],
    cameras:[{id:"camera.x",room:"part",p:[1,.5],aim:180,h:2.4}],stash:{hidden:{room:"home",p:[.5,.4],also:[{room:"part",p:[.25,.75]}]}}};
  const before=structuredClone(home),generated=usual(a);
  assert(generated.length>0);assert.equal(roomJoin(home,a,c),null,"a partial edge cannot fill an L-shaped gap");
  for(const change of [
    p=>{p.rooms[1].f=1;},p=>delete p.rooms[1].of,p=>{p.rooms[1].kind="study";},
    p=>{p.rooms[0].kind="well";},p=>{p.rooms[1].area="other";},p=>{p.rooms[1].floor={is:"tiles"};},p=>{p.rooms[1].r[0]=4.0001;},
    p=>p.openings.push({id:"seam",room:"part",side:"W",at:.5,w:1}),
    p=>p.rooms.push({id:"overlap",f:0,r:[1,1,2,2],kind:"none"}),
  ]) {
    const bad=structuredClone(before);change(bad);const unchanged=structuredClone(bad);
    assert.equal(applyRoomJoin(bad,bad.rooms[0],bad.rooms[1],[]),null);assert.deepEqual(bad,unchanged);
  }
  const position=(p,d)=>{const r=p.rooms.find(q=>q.id===d.room).r;return d.p.map((v,i)=>r[i]+v*(r[i+2]-r[i]));};
  const op=(p,o)=>{const r=p.rooms.find(q=>q.id===o.room).r,i="NS".includes(o.side)?0:1;return [r[i]+o.at*(r[i+2]-r[i]),r[{N:1,S:3,E:2,W:0}[o.side]]];};
  const keep=applyRoomJoin(home,b,a,generated.map((q,i)=>"new"+i));
  assert.equal(keep,a);assert.equal(keep.area,"salotto");assert.deepEqual(keep.r,[0,0,8,4]);assert.equal(keep.own,1);
  assert.equal(partOf(home,c),keep);assert.equal(home.rooms.length,2);
  assert.deepEqual(home.openings.map(o=>op(home,o)),before.openings.map(o=>op(before,o)));
  assert.equal(home.openings[1].sensor,"binary_sensor.back");assert.equal(home.openings[2].cover,"cover.blind");
  for(const key of ["lamps","things","cameras"]) assert.deepEqual(position(home,home[key][0]),position(before,before[key][0]));
  assert.deepEqual(position(home,home.stash.hidden.also[0]),position(before,before.stash.hidden.also[0]));
  assert.deepEqual(position(home,home.stash.hidden),position(before,before.stash.hidden));
  assert.deepEqual(home.lamps[0].also,before.lamps[0].also);assert.equal(home.cameras[0].aim,180);assert.equal(home.lamps[0].set,1);
  assert.deepEqual(home.items[0],before.items[0]);assert.deepEqual(home.items.slice(1).map(q=>q.r),generated.map(q=>q.r));assert.deepEqual(usual(keep),[]);
  assert(!wallsOf(home,0).some(w=>w.o==="z"&&w.c===4&&w.a<4));
  assert(!wallsOf(home,0).some(w=>w.o==="x"&&w.c===4&&w.a>=4));
});

test("on a tablet join sections explicitly and retain saved contacts furniture and hidden fittings",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const camera={room:"right",p:[.5,.25],h:2.4,wide:90,far:5,aim:180,tilt:45,lenses:"beside",aim2:90,wide2:75,tilt2:35},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[
      {id:"home",name:"Living room",f:0,r:[0,0,4,4],kind:"none",area:"salotto"},
      {id:"right",name:"Living room",f:0,r:[4,0,8,4],kind:"none",of:"home"},
      {id:"left",name:"Living room",f:0,r:[-4,0,0,4],kind:"none",of:"home"},
      {id:"hall",name:"Hall",f:0,r:[-4,4,0,6],kind:"none"}],
      openings:[{id:"front",name:"Front",room:"home",side:"N",at:.5,w:1,door:1,sensor:"binary_sensor.front"},{id:"back",name:"Back",room:"right",side:"E",at:.5,w:1,door:1,sensor:"binary_sensor.back"}],
      stairs:[],items:[{id:"rack",kind:"shoerack",f:0,r:[6,1,7,2]}],
      hidden:["camera.hidden","light.salotto"],places:{"camera.hidden":camera,"camera.visible":camera,"light.salotto":{room:"hall",p:[.5,.5],area:"salotto",also:[{room:"right",p:[.5,.75]}]}}};
  await page.evaluate(plan=>{const states={...card._hass.states};for(const id of ["camera.hidden","camera.visible"])states[id]={entity_id:id,state:"idle",attributes:{friendly_name:id}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.hidden","camera.visible"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan;
  await page.mouse.click(...await at(2,2));const join=ed.locator("details").filter({has:page.locator("[data-join-section]")});
  await join.locator("summary").click();assert.equal(await ed.locator("[data-join-section]").count(),2);await ed.locator('[data-join-section="right"]').click();
  const after=(await peek()).plan;
  assert.deepEqual(after.rooms[0].r,[0,0,8,4]);assert.equal(after.rooms.length,3);assert.equal(after.rooms[1].id,"left");
  assert.equal(after.openings[1].room,"home");assert.equal(after.openings[0].at,.25);assert.equal(after.openings[1].at,.5);
  assert.equal(after.openings[1].sensor,before.openings[1].sensor);assert.deepEqual(after.items,before.items);
  assert.deepEqual(after.hidden,before.hidden);
  assert.deepEqual(after.places["camera.hidden"],{...before.places["camera.hidden"],room:"home",p:[.75,.25]});
  assert.deepEqual(after.places["camera.visible"],{...before.places["camera.visible"],room:"home",p:[.75,.25]});
  assert.deepEqual(after.places["light.salotto"],{...before.places["light.salotto"],also:[{room:"home",p:[.75,.75]}]});
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-mode=things]").click();await ed.locator("details.show summary").click();
  await ed.locator('[data-show="camera.hidden"]').check();await ed.locator('[data-show="light.salotto"]').check();
  const shown=(await peek()).plan;assert.deepEqual(shown.places["camera.hidden"],after.places["camera.hidden"]);assert.deepEqual(shown.places["light.salotto"],after.places["light.salotto"]);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,shown);
}));

test("measured irregular garden resize keeps fittings, gates and a raised level in place",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const camera={room:"yard",p:[.5,.4123],h:2.4,wide:90,far:5,aim:180,tilt:45,lenses:"beside",aim2:90,wide2:75,tilt2:35},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.5,1],[.5,.75],[0,.75]]},
      {id:"level",name:"Garden",f:0,r:[1,8,4,12],kind:"garden",out:1,of:"yard",up:.4}],
      openings:[{id:"gate",name:"Gate",room:"yard",side:"S",at:.75,w:1,door:1,gate:1,sensor:"binary_sensor.back"}],
      stairs:[],items:[{id:"bench",kind:"gardenbench",f:0,r:[-2,4,-.5,4.5]}],hidden:["camera.hidden","light.salotto"],
      places:{"camera.hidden":camera,"camera.visible":camera,"light.salotto":{room:"home",p:[.5,.5],area:"salotto",also:[{room:"yard",p:[.5,.4123]}]}}};
  await page.evaluate(plan=>{const states={...card._hass.states};for(const id of ["camera.hidden","camera.visible"])states[id]={entity_id:id,state:"idle",attributes:{friendly_name:id}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.hidden","camera.visible"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan;await page.mouse.click(...await at(0,3));
  const size=async(key,value)=>{const v=ed.locator(`[data-v="${key}"]`);await v.fill(value);await v.press("Tab");};
  await size("w","10");
  const after=(await peek()).plan;
  assert.deepEqual(after.rooms[1].r,[-4,2,6,12]);assert.deepEqual(after.rooms[1].shape,before.rooms[1].shape);
  assert.deepEqual(after.rooms[2],before.rooms[2]);assert.deepEqual(after.items,before.items);assert.deepEqual(after.hidden,before.hidden);
  for(const id of ["camera.hidden","camera.visible"]) assert.deepEqual(after.places[id],{...before.places[id],p:[.4,.4123]});
  assert.deepEqual(after.places["light.salotto"],{...before.places["light.salotto"],also:[{room:"yard",p:[.4,.4123]}]});
  assert.deepEqual(after.openings[0],{...before.openings[0],at:.6});
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
  await page.mouse.click(...await at(0,3));await size("d","4");
  const shorter=(await peek()).plan;
  // The old physical point is 4.123m from the top; only this axis needs clamping.
  assert.deepEqual(shorter.places["camera.hidden"].p,[.4,1]);assert.deepEqual(shorter.places["camera.visible"].p,[.4,1]);assert.equal(shorter.openings[0].at,.6);
}));

test("rectangle garden edge drag restores original fittings after a temporary shrink",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const camera={room:"yard",p:[.75,.4],h:2.4,wide:90,far:5,aim:180},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},{id:"yard",name:"Garden",f:0,r:[-4,2,4,12],kind:"garden",out:1}],
      openings:[{id:"gate",name:"Gate",room:"yard",side:"S",at:.75,w:1,door:1,gate:1}],stairs:[],items:[],
      hidden:["camera.hidden"],places:{"camera.hidden":camera,"camera.visible":camera}};
  await page.evaluate(plan=>{const states={...card._hass.states};for(const id of ["camera.hidden","camera.visible"])states[id]={entity_id:id,state:"idle",attributes:{friendly_name:id}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.hidden","camera.visible"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(0,3));const before=(await peek()).plan;
  const from=await at(4,7),inward=await at(1,7),outward=await at(6,7);await page.mouse.move(...from);await page.mouse.down();
  await page.mouse.move(...inward,{steps:4});let mid=(await peek()).plan;
  assert.deepEqual(mid.rooms[1].r,[-4,2,1,12]);assert.deepEqual(mid.places["camera.hidden"].p,[1,.4]);assert.equal(mid.openings[0].at,1);
  await page.mouse.move(...outward,{steps:5});await page.mouse.up();
  const after=(await peek()).plan;
  assert.deepEqual(after.rooms[1].r,[-4,2,6,12]);for(const id of ["camera.hidden","camera.visible"])assert.deepEqual(after.places[id],{...before.places[id],p:[.6,.4]});assert.deepEqual(after.openings[0],{...before.openings[0],at:.6});
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("automatic adjoining garden extension keeps its existing camera and gate position",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const camera={room:"yard",p:[.5,.5],h:2.4,wide:90,far:5,aim:180},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[-4,-2,4,2],kind:"none"},{id:"yard",name:"Garden",f:0,r:[4,-2,10,2],kind:"garden",out:1}],
      openings:[{id:"gate",name:"Gate",room:"yard",side:"S",at:.5,w:1,door:1,gate:1}],stairs:[],items:[],
      hidden:["camera.hidden"],places:{"camera.hidden":camera,"camera.visible":camera}};
  await page.evaluate(plan=>{const states={...card._hass.states};for(const id of ["camera.hidden","camera.visible"])states[id]={entity_id:id,state:"idle",attributes:{friendly_name:id}};card.hass={...card._hass,states};settings.house={plan};settings.sentient_dashboard_cameras=["camera.hidden","camera.visible"];card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan;await page.mouse.click(...await at(0,0));
  const width=ed.locator('[data-v="w"]');await width.fill("6");await width.press("Tab");
  const after=(await peek()).plan;
  assert.deepEqual(after.rooms[0].r,[-4,-2,2,2]);assert.deepEqual(after.rooms[1].r,[2,-2,10,2]);
  for(const id of ["camera.hidden","camera.visible"])assert.deepEqual(after.places[id],{...before.places[id],p:[.625,.5]});assert.deepEqual(after.openings[0],{...before.openings[0],at:.625});
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("inset garden levels require their whole rectangle on one visible level and render a same-height patio",async()=>{
  const {gardenInset,groundOf}=await module$("ground"),{buildFloor}=await module$("model");
  const room={id:"yard",name:"Garden",f:0,r:[0,0,10,10],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.3],[.35,.3],[.35,1],[0,1]]};
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,10,0],kind:"none"},room],items:[],openings:[],stairs:[],lamps:[],things:[],cameras:[],contacts:[]};
  assert.deepEqual(gardenInset(home,room,.5,4,2,2),[.5,4,2.5,6]);
  assert.equal(gardenInset(home,room,2,4,4,2),null,"the middle of the U is not garden");
  assert.equal(gardenInset(home,room,1,1,8,8),null,"all corners can be inside while a gap cuts the footprint");
  assert.equal(gardenInset(home,room,0,4,2,2),null,"leave perimeter and gate ownership untouched");
  assert.equal(gardenInset(home,room,.5,4,.2,2),null);assert.equal(gardenInset(home,room,.5,4,Infinity,2),null);
  const raised={id:"patio",name:"Garden",f:0,r:[.5,4,2.5,6],kind:"garden",out:1,of:"yard",up:.75,floor:{is:"decking"}},
    island={id:"island",name:"Garden",f:0,r:[1.3,4.8,1.9,5.4],kind:"garden",out:1,of:"yard",up:.2};
  const withIsland={...home,rooms:[...home.rooms,island]};assert.equal(gardenInset(withIsland,room,.5,4,2,2),null,"a wholly internal existing level also prevents covering it");
  const withSteps={...home,items:[{id:"steps",kind:"steps",f:0,r:[1.3,4.8,1.9,5.4]}]};
  assert.equal(gardenInset(withSteps,room,.5,4,2,2),null);
  const withHouse={...home,rooms:[...home.rooms,{id:"extra",f:0,r:[1,5,2,6],kind:"none"}]};assert.equal(gardenInset(withHouse,room,.5,4,2,2),null);
  const modified={...home,rooms:[...home.rooms,raised]},G=groundOf(modified,0);
  assert.deepEqual([G.at(1.5,5),G.at(.2,5),G.owner(5,5)],[.75,0,null]);assert.equal(G.ledges().filter(e=>e.left?.id==="patio"||e.right?.id==="patio").length,4);
  assert.deepEqual(gardenInset(modified,raised,.3,.3,1,1),[.8,4.3,1.8,5.3],"a new level can be inside a selected existing level");
  assert.equal(gardenInset(modified,room,.6,4.1,1,1),null,"not on the selected base where a higher visible level owns it");
  // A same-height patio is not another floor or a duplicate surface: each ground
  // cell has one owner, and the existing renderer uses the patio material code.
  const flat={...home,rooms:[...home.rooms,{...raised,up:0}]},F=groundOf(flat,0),model=buildFloor(flat,0,{}),P=model.mesh.geometry.attributes.position.array,A=model.mesh.geometry.attributes.aA.array;
  assert.equal(F.at(1.5,5),0);assert.equal(F.owner(1.5,5).id,"patio");
  const area=(points)=>Math.abs(points.reduce((sum,[x,z],i)=>{const [u,v]=points[(i+1)%points.length];return sum+x*v-u*z;},0))/2;
  assert(Math.abs(F.cells(.16).filter(c=>c.area.id==="patio").reduce((sum,c)=>sum+area(c.points),0)-4)<.01);
  let decking=0,grass=0;
  for(let i=0;i<P.length/3;i++) if(Math.abs(P[3*i+1]+.007)<.001) {
    if(P[3*i]>.51&&P[3*i]<2.49&&P[3*i+2]>4.01&&P[3*i+2]<5.99&&A[4*i+1]===10) decking++;
    if(P[3*i]>.1&&P[3*i]<.4&&P[3*i+2]>4.01&&P[3*i+2]<5.99&&A[4*i+1]===3) grass++;
  }
  assert(decking>0&&grass>0,"actual baked ground mesh contains the patio finish and surrounding grass");assert(P.every(Number.isFinite));
});

test("on a tablet preview and add a measured inset patio or raised garden level without changing surrounding terrain",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,10,0],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[0,0,10,10],kind:"garden",out:1,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.3],[.35,.3],[.35,1],[0,1]]}],
    openings:[{id:"gate",name:"Gate",room:"yard",side:"E",at:.75,w:1,door:1,gate:1,sensor:"binary_sensor.back"}],stairs:[],items:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan;await page.mouse.click(...await at(1,1));
  const inset=ed.locator("details").filter({has:page.locator("[data-inset]")}),openInset=()=>inset.locator("summary").click();
  const fill=async(x,z,w,d,up,ground)=>{for(const [k,v] of Object.entries({x,z,w,d,up}))await ed.locator(`[data-inset="${k}"]`).fill(String(v));await ed.locator('[data-inset="ground"]').selectOption(ground);};
  await openInset();await fill(2,4,4,2,.75,"decking");await ed.locator("[data-e=preview-inset]").click();assert.equal(await ed.locator("[data-inset-preview]").count(),0);await ed.locator("[data-e=add-inset]").click();assert.deepEqual((await peek()).plan,before);
  await fill(.5,4,2,2,0,"decking");await ed.locator("[data-e=preview-inset]").click();assert.equal(await ed.locator("[data-inset-preview]").count(),1);assert.deepEqual((await peek()).plan,before);
  await ed.locator('[data-inset="up"]').fill(".75");assert.equal(await ed.locator("[data-inset-preview]").count(),0);
  await ed.locator("[data-e=preview-inset]").click();await ed.locator("[data-e=add-inset]").click();
  const raised=(await peek()).plan,part=raised.rooms.at(-1);
  assert.deepEqual(part.r,[.5,4,2.5,6]);assert.equal(part.up,.75);assert.equal(part.of,"yard");assert.deepEqual(part.floor,{is:"decking"});
  assert.deepEqual(raised.rooms.slice(0,2),before.rooms);assert.deepEqual(raised.openings,before.openings);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,raised);
  await page.mouse.click(...await at(8,1));await openInset();await fill(7,4,2,2,0,"paving");await ed.locator("[data-e=preview-inset]").click();assert.equal(await ed.locator("[data-inset-preview]").count(),1);await ed.locator("[data-e=add-inset]").click();
  const after=(await peek()).plan,patio=after.rooms.at(-1),{groundOf}=await module$("ground");assert.deepEqual(patio.r,[7,4,9,6]);assert.equal(patio.up,0);assert.deepEqual(patio.floor,{is:"paving"});
  const G=groundOf(after,0);assert.deepEqual([G.at(1.5,5),G.at(8,5),G.owner(5,5)],[.75,0,null]);assert.equal(G.owner(8,5).id,patio.id);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("edge fence choices follow actual upper ledges and leave stair and gate intervals clear",async()=>{
  const {edgeFenceChoices,groundOf,precisePieceSpot}=await module$("ground"),{squeeze}=await module$("plan"),{blocksOf}=await module$("furniture");
  const base={id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,0,8,8]},raised={id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.8,r:[0,4,8,8]},
    step={id:"stairs1",kind:"steps",f:0,r:[3.5,3.5,4.5,4.75]},gate={id:"gate",room:"high",side:"N",at:.2,w:1,door:1,gate:1,sensor:"binary_sensor.back"};
  const home={rooms:[{id:"home",f:0,kind:"none",r:[0,-3,8,0]},base,raised],items:[step],stairs:[],openings:[],lamps:[],things:[],cameras:[]};
  assert.deepEqual(edgeFenceChoices(home,raised,.12).map(q=>q.r),[[.25,4.06,3.25,4.18],[4.75,4.06,7.75,4.18]]);
  assert.deepEqual(edgeFenceChoices(home,base,.12),[],"the lower side is not selected for fencing");
  const withGate={...home,openings:[gate]},choices=edgeFenceChoices(withGate,raised,.12);
  assert.deepEqual(choices.map(q=>q.r),[[2.55,4.06,3.25,4.18],[4.75,4.06,7.75,4.18]]);
  const withObstacle={...withGate,items:[step,{id:"bench",kind:"gardenbench",f:0,r:[6,4.03,7,4.7]}]};
  assert(edgeFenceChoices(withObstacle,raised,.12).every(q=>q.r[2]<=5.85+1e-8||q.r[0]>=7.15-1e-8));
  const occupied={...home,items:[step,{id:"one",kind:"metalrail",f:0,r:choices[1].r}]};
  assert(edgeFenceChoices(occupied,raised,.12).every(q=>q.r[2]<3.5),"an existing fence cannot be duplicated");
  const G=groundOf(withGate,0);
  const fence={id:"fence",kind:"metalrail",f:0,r:choices[1].r,turn:choices[1].turn};
  assert.deepEqual(precisePieceSpot(withGate,raised,fence,6.25,0.12,[step],G),fence.r);
  assert([fence.r[0],fence.r[2]].every(x=>[fence.r[1],fence.r[3]].every(z=>G.at(x,z)===.8)));
  const drawn=structuredClone({...withGate,items:[...withGate.items,fence]});squeeze(drawn);assert.equal(drawn.items[1].lift,.8);assert(blocksOf(drawn.items[1]).flat().every(Number.isFinite));
  const sideways={...raised,r:[4,0,8,8]},vertical={...home,rooms:[home.rooms[0],base,sideways],items:[]};
  assert(edgeFenceChoices(vertical,sideways,.12).length>0);assert(edgeFenceChoices(vertical,sideways,.12).every(q=>q.turn===2&&q.r[2]-q.r[0]<.121));
  const angled={...raised,shape:[[0,0],[1,1],[0,1]]},diagonal={...home,rooms:[home.rooms[0],base,angled],items:[]};
  assert.deepEqual(edgeFenceChoices(diagonal,angled,.12),[],"non-45-degree diagonals require a different placement representation");
  assert.equal(edgeFenceChoices({...home,items:Array.from({length:400},()=>step)},raised,.12).length,0);
});

test("on a tablet select fence type, preview a raised edge and save it without blocking the staircase or gate",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,8,0],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[0,0,8,8],kind:"garden",out:1},{id:"high",name:"Garden",f:0,r:[0,4,8,8],kind:"garden",out:1,of:"yard",up:.8}],
    openings:[{id:"gate",name:"Gate",room:"high",side:"N",at:.2,w:1,door:1,gate:1,sensor:"binary_sensor.back"}],
    stairs:[],items:[{id:"steps1",name:"Steps",f:0,kind:"steps",r:[3.5,3.5,4.5,4.75]}],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan;await page.mouse.click(...await at(1,1));
  assert.equal(await ed.locator("[data-e=choose-fence]").count(),0);
  await ed.locator("[data-level-host]").selectOption("high");
  await ed.locator("[data-e=choose-fence]").click();await ed.locator("[data-fence-kind]").selectOption("stonewall");
  assert.equal(await ed.locator("[data-e=place-fence]").isDisabled(),true);
  await ed.locator("[data-fence-choice]").selectOption("1");
  assert.equal(await ed.locator("[data-fence-preview]").count(),1);assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=cancel-fence]").click();assert.equal(await ed.locator("[data-fence-preview]").count(),0);assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=choose-fence]").click();await ed.locator("[data-fence-kind]").selectOption("stonewall");await ed.locator("[data-fence-choice]").selectOption("1");
  await ed.locator("[data-e=place-fence]").click();
  const after=(await peek()).plan,newFence=after.items.at(-1);
  assert.equal(newFence.kind,"stonewall");assert.deepEqual(newFence.r,[4.75,4.06,7.75,4.31]);assert.equal(newFence.device,undefined);
  assert.deepEqual(after.rooms,before.rooms);assert.deepEqual(after.openings,before.openings);assert.deepEqual(after.items[0],before.items[0]);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

const STAGE16_INDOOR=["cattree","officechair"],STAGE16_OUTDOOR=["barbecue","rotaryline","sunlounger","waterbutt"];
test("six practical catalogue additions are finite decorative shapes at small and large sizes",async()=>{
  const {FURNITURE,blocksOf}=await module$("furniture"),{INDOORS,OUTDOORS,BURNS}=await module$("machines"),{canWork}=await module$("live");
  for(const kind of [...STAGE16_INDOOR,...STAGE16_OUTDOOR]){
    const [name,w,d]=FURNITURE[kind];assert(name);assert.equal(OUTDOORS.includes(kind),STAGE16_OUTDOOR.includes(kind));
    assert(!INDOORS.includes(kind)&&!BURNS.includes(kind)&&!canWork({kind}),kind+" must remain decorative");
    for(const [width,depth] of [[w,d],[.1,.1],[6,3],[.1,6],[6,.1]])for(const turn of [0,1,2,4,6,7]){
      const blocks=blocksOf({kind,r:[0,0,width,depth],turn});
      assert(blocks.length>=6&&blocks.length<=18,kind);
      assert(blocks.every(b=>b.every(Number.isFinite)&&b[0]>=-1e-6&&b[2]>=-1e-6&&b[3]<=width+1e-6&&b[5]<=depth+1e-6&&b[0]<b[3]&&b[1]<b[4]&&b[2]<b[5]),kind);
      if(turn%2)assert(blocks.every(b=>b.about?.every(Number.isFinite)));
    }
  }
});

for(const [group,kinds,out] of [["interior",STAGE16_INDOOR,false],["garden",STAGE16_OUTDOOR,true]]){
  test(`on a tablet place turn resize and reopen the new practical ${group} objects`,async()=>withPage({width:1024,height:768},async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,10,6],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,6,10,16],kind:"garden",out:1}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    for(const kind of kinds){
      await ed.locator("[data-mode=furniture]").click();await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator("[data-add="+kind+"]").click();
      const current=(await peek()).plan.items.at(-1),room=plan.rooms[out?1:0];assert.equal(current.kind,kind);assert.equal(current.device,undefined);
      assert.equal(await ed.locator("[data-s=device]").count(),0);assert.equal(await ed.locator("[data-s=start]").count(),0);
      assert(current.r[0]>=room.r[0]&&current.r[1]>=room.r[1]&&current.r[2]<=room.r[2]&&current.r[3]<=room.r[3],kind);
      await ed.locator("[data-e=twist]").click();let rotated=(await peek()).plan.items.at(-1);assert.notEqual(rotated.turn,current.turn);
      const wider=+(rotated.r[2]-rotated.r[0]+.1).toFixed(3),width=ed.locator('[data-v="w"]');await width.fill(String(wider));await width.press("Tab");
      const resized=(await peek()).plan.items.at(-1);assert(Math.abs(resized.r[2]-resized.r[0]-wider)<.002);assert.equal(resized.turn,rotated.turn);
    }
    const expected=(await peek()).plan.items;await ed.locator("[data-e=undo]").click();assert.notDeepEqual((await peek()).plan.items,expected);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan.items,expected);
    await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan.items,expected);
  }));
}

test("six decorative additions bake a finite model on ordinary and raised garden ground without device links",async()=>{
  const {FURNITURE}=await module$("furniture"),{buildFloor}=await module$("model"),{linksOf}=await module$("live"),{squeeze}=await module$("plan");
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,10,6],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[0,6,10,16],kind:"garden",out:1},{id:"patio",name:"Garden",f:0,r:[0,8,10,13],kind:"garden",out:1,of:"yard",up:.6,floor:{is:"decking"}}],
    openings:[],items:[],stairs:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  for(const [kinds,z] of [[STAGE16_INDOOR,1],[STAGE16_OUTDOOR,9]])for(const [i,kind] of kinds.entries()){
    const [,w,d]=FURNITURE[kind],x=.4+i*2.4;home.items.push({id:kind,kind,f:0,r:[x,z,x+w,z+d]});
  }
  const placed=squeeze(structuredClone(home));for(const item of placed.items)assert.equal(item.lift,STAGE16_OUTDOOR.includes(item.kind)?.6:0);
  const old=buildFloor({...placed,items:[]},0,{}),fresh=buildFloor(placed,0,{}),before=old.mesh.geometry.attributes.position.array,after=fresh.mesh.geometry.attributes.position.array;
  const vertices=(after.length-before.length)/3;assert(vertices>0&&vertices<30000);assert(after.every(Number.isFinite));
  assert.deepEqual(linksOf({states:{},entities:{}},{things:[],lamps:[],climate:[]},placed),[]);
  console.log("Six new objects baked vertices:",vertices);
});

test("exact eighth-turn garden fence ledges fit the selected high ground and preserve obstructions",async()=>{
  const {edgeFenceChoices,groundOf,precisePieceSpot}=await module$("ground"),{swing}=await module$("furniture");
  const yard={id:"yard",f:0,out:1,r:[0,0,8,8]},house={id:"home",f:0,r:[0,-3,8,0]},common={rooms:[house,yard],items:[],stairs:[],openings:[]};
  for(const [shape,turn] of [[[[0,0],[1,1],[0,1]],1],[[[0,1],[1,0],[1,1]],3]]){
    const high={id:"high",f:0,out:1,of:"yard",up:.8,r:[0,0,8,8],shape},home={...common,rooms:[...common.rooms,high]},G=groundOf(home,0);
    const choices=edgeFenceChoices(home,high,.12);
    assert.equal(choices.length,3);assert(choices.every(q=>q.turn===turn&&q.length<=4));
    for(const q of choices){
      const r=q.r,centre=[(r[0]+r[2])/2,(r[1]+r[3])/2],corners=[[r[0],r[1]],[r[2],r[1]],[r[2],r[3]],[r[0],r[3]]].map(p=>swing(p,centre));
      assert(corners.every(p=>G.at(...p)===.8),"every actual rotated corner is on higher ground");
      assert.deepEqual(precisePieceSpot(home,high,{id:"f",f:0,r,turn},...centre,[],G),r);
    }
    assert.deepEqual(edgeFenceChoices(home,yard,.12),[]);
    const occupied={...home,items:[{id:"fence",kind:"metalrail",f:0,r:choices[1].r,turn}]};
    assert(edgeFenceChoices(occupied,high,.12).every(q=>q.r.join()!==choices[1].r.join()),"existing rotated fence cannot be duplicated");
  }
  const high={id:"high",f:0,out:1,of:"yard",up:.8,r:[0,0,8,8],shape:[[0,0],[1,1],[0,1]]};
  const gate={id:"gate",room:"high",side:"N",at:.5,w:1,door:1,gate:1},steps={id:"stairs",kind:"steps",f:0,r:[3.35,3.35,4.65,4.65],bend:"diagonal"};
  for(const [items,openings] of [[[],[gate]],[[steps],[]],[[steps],[gate]]]){
    const home={...common,rooms:[...common.rooms,high],items,openings},G=groundOf(home,0),choices=edgeFenceChoices(home,high,.12);
    assert(choices.length>=2&&choices.length<=24);assert(choices.every(q=>q.turn===1));
    for(const q of choices){
      const r=q.r,centre=[(r[0]+r[2])/2,(r[1]+r[3])/2],corners=[[r[0],r[1]],[r[2],r[1]],[r[2],r[3]],[r[0],r[3]]].map(p=>swing(p,centre));
      assert(corners.every(p=>G.at(...p)===.8));
      const along=corners.map(([x,z])=>(x+z)*Math.SQRT1_2),outside=(lo,hi)=>Math.max(...along)<=lo*Math.SQRT2-.15+.002||Math.min(...along)>=hi*Math.SQRT2+.15-.002;
      if(openings.length)assert(outside(3.2,4.8),"the projected diagonal gate clearance square plus 15cm margin remains clear");
      if(items.length)assert(outside(3.35,4.65),"the projected mapped staircase bounds plus 15cm margin remain clear");
    }
  }
  const arbitrary={...high,shape:[[0,0],[1,.6],[0,1]]};
  // The only non-perimeter ledge is 8 by 4.8, not an eighth-turn.
  assert.deepEqual(edgeFenceChoices({...common,rooms:[...common.rooms,arbitrary]},arbitrary,.12),[]);
});

test("visual walking replay uses the actual odd-turn decorative fence footprint and not its saved box",async()=>{
  const {footpaths}=await module$("ground"),flat={rooms:[{id:"yard",f:0,out:1,r:[0,0,8,8]}],items:[]};
  const f={id:"f",kind:"metalrail",f:0,r:[2.4,4.04,5.4,4.16],turn:1};
  const clear=[[2.6,4.55],[2.6,3.8]],across=[[4.9,4.6],[4.4,5.1]],path=footpaths({...flat,items:[f]},0);
  assert.deepEqual(path(...clear),clear,"avoid inventing an obstruction at the unrotated box");
  assert.deepEqual(footpaths(flat,0)(...across),across);
  const around=path(...across);assert(around.length>2,"the drawn diagonal fence obstructs the direct replay path");
  const centre=[3.9,4.1];
  for(let i=1;i<around.length;i++)for(let j=0;j<=100;j++){
    const p=around[i-1].map((v,k)=>v+(around[i][k]-v)*j/100),x=centre[0]+(p[0]-centre[0]+p[1]-centre[1])*Math.SQRT1_2,z=centre[1]+(p[1]-centre[1]-p[0]+centre[0])*Math.SQRT1_2;
    assert(!(x>2.4&&x<5.4&&z>4.04&&z<4.16),"no replay line crosses the actual fence");
  }
  const original=footpaths({...flat,items:[{...f,turn:0}]},0);
  assert.notDeepEqual(original(...clear),clear,"existing cardinal replay footprint still blocks the straight path");
});

for(const [slope,shape,turn,index] of [[1,[[0,0],[1,1],[0,1]],1,"0"],[-1,[[0,1],[1,0],[1,1]],3,"2"]]){
  test(`on a tablet preview and reopen an exact ${slope} diagonal fence then select its drawn end`,async()=>withPage({width:1024,height:768},async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,8,0],kind:"none"},
      {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,0,8,8]},
      {id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.8,r:[0,0,8,8],shape}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
    const before=(await peek()).plan;await page.mouse.click(...await at(4,.5));await ed.locator("[data-level-host]").selectOption("high");
    await ed.locator("[data-e=choose-fence]").click();await ed.locator("[data-fence-choice]").selectOption(index);
    const preview=ed.locator("[data-fence-preview]");assert.equal(await preview.count(),1);assert.match(await preview.getAttribute("transform"),/^rotate\(45 /);assert.deepEqual((await peek()).plan,before);
    await ed.locator("[data-e=place-fence]").click();const after=(await peek()).plan,fence=after.items[0];
    assert.equal(fence.turn,turn);assert.equal(fence.kind,"metalrail");assert.deepEqual(after.rooms,before.rooms);
    await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
    await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
    await ed.locator("[data-mode=furniture]").click();
    const [x,z]=[(fence.r[0]+fence.r[2])/2,(fence.r[1]+fence.r[3])/2];
    // The actual lower end is far outside the thin unrotated box and is not
    // the centre target. Clicking there must select the drawn fence itself.
    await page.mouse.click(...await at(x-slope,z-1));
    assert.equal((await peek()).sel.id,fence.id);assert.equal(await ed.locator("[data-e=twist]").count(),1);
  }));
}

test("joined room part clearance considers physical opening spans on every same-floor host",async()=>{
  const {openingObstacles,roomPartClear,openingRuns}=await module$("plan");
  const main={id:"home",f:0,r:[0,0,4,4]},sibling={id:"sibling",of:"home",f:0,r:[-2,-2,0,0]},
    neighbour={id:"other",f:0,r:[-2,-2,0,0]},up={id:"up",f:1,r:main.r},yard={id:"yard",f:0,out:1,r:main.r},
    door={id:"door",room:"home",side:"N",at:.5,w:.8,door:1,sensor:"binary_sensor.back"};
  const roomPart=[0,-1.5,2,0],home={rooms:[main],openings:[door]};
  assert.equal(roomPartClear(roomPart,openingObstacles(home,0)),false);
  assert.equal(roomPartClear([0,4,2,5.5],openingObstacles(home,0)),true);
  assert.equal(roomPartClear([0,-1,1.56,0],openingObstacles(home,0)),false,"5cm clearance is retained");
  assert.equal(roomPartClear([0,-1,1.55,0],openingObstacles(home,0)),true);
  for(const host of [sibling,neighbour]){
    const window={id:"window",room:host.id,side:"E",at:.5,w:.6,sensor:"binary_sensor.window"};
    const plan={rooms:[main,host],openings:[window]};
    assert(openingRuns(plan,host,"E").some(w=>w.a<=-1.3&&w.b>=-.7));
    assert.equal(roomPartClear(roomPart,openingObstacles(plan,0)),false,"a side wall opening of "+host.id+" is also protected");
    assert.equal(roomPartClear([2,-1.5,4,0],openingObstacles(plan,0)),true);
  }
  const notHere={rooms:[main,up,yard],openings:[{...door,room:up.id},{...door,room:yard.id}]};
  assert.equal(roomPartClear(roomPart,openingObstacles(notHere,0)),true,"unrelated floors and outdoor gates don't block an indoor part");
  const near={...main,r:[0,.024,4,4]};
  assert.equal(roomPartClear(roomPart,openingObstacles({rooms:[near],openings:[door]},0)),false);
});

for(const blocked of [false,true]){
  test(`on a tablet adding a joined room part ${blocked?"is unavailable if all openings would be obstructed":"keeps existing doors and neighbouring openings"}`,async()=>withPage({width:1024,height:768},async({page,open})=>{
    await open(true);
    const main={id:"home",name:"Living room",f:0,r:[0,0,4,4],kind:"none",area:"salotto"},
      door={id:"door",name:"Back door",room:"home",side:"N",at:.5,w:.8,door:1,sensor:"binary_sensor.back"},
      neighbour={id:"other",name:"Office",f:0,r:[-2,4,0,6],kind:"none"},
      window={id:"window",name:"Window",room:"other",side:"E",at:.5,w:.8,sensor:"binary_sensor.window"},
      rooms=blocked?[main]:[main,neighbour],openings=blocked?[door,...["E","S","W"].map(side=>({...door,id:side,side,sensor:"binary_sensor."+side.toLowerCase()}))]:[door,window],
      plan={floors:[{id:"f0",name:"Ground"}],rooms,openings,stairs:[],items:[],places:{}};
    await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
    await page.mouse.click(...await at(2,2));
    const before=(await peek()).plan,{wallsOf,openingRuns}=await module$("plan");
    const valid=(p)=>p.openings.every(o=>{const host=p.rooms.find(r=>r.id===o.room),axis="NS".includes(o.side)?0:1,
      centre=host.r[axis]+o.at*(host.r[axis+2]-host.r[axis]);return openingRuns(p,host,o.side).some(w=>w.a<=centre-o.w/2&&w.b>=centre+o.w/2);});
    assert(valid(before));
    let after=before;
    if(blocked){
      assert.equal(await ed.locator("[data-e=roompart]").count(),0);
      assert.deepEqual((await peek()).plan,before);
      assert.equal(await ed.locator("[data-e=save]").isDisabled(),true);
      await ed.locator("[data-e=leave]").click();
      await page.waitForFunction(()=>!document.querySelector(".house-editor"));
    }else{
      await ed.locator("[data-e=roompart]").click();
      after=(await peek()).plan;
      assert.equal(after.rooms.length,before.rooms.length+1);
      assert.equal(after.rooms.at(-1).of,"home");
      assert.notDeepEqual(after.rooms.at(-1).r,[1,-1.5,3,0]);
      assert(valid(after),"all existing opening widths still have a real run");
      assert.deepEqual(after.openings,before.openings);
      assert(wallsOf(after,0).every(w=>!(w.rooms.some(r=>r.id==="home")&&w.rooms.some(r=>r.id===after.rooms.at(-1).id))));
      await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
      await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
      await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    }
    await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    assert.deepEqual((await peek()).plan,after);assert(valid(after));
  }));
}

test("measured joined room sections fit explicit clear spans and refuse covered ground or openings",async()=>{
  const {measuredRoomPart,openingRuns,wallsOf}=await module$("plan");
  const room={id:"home",f:0,r:[0,0,4,4]},doors=["N","E","S","W"].map(side=>({id:side,room:"home",side,at:.5,w:.8,door:1,sensor:"binary_sensor."+side.toLowerCase()})),
    home={rooms:[room],items:[],stairs:[],openings:doors};
  for(const [side,expected] of [["N",[.25,-1,1.35,0]],["E",[4,.25,5,1.35]],["S",[.25,4,1.35,5]],["W",[-1,.25,0,1.35]]]){
    const r=measuredRoomPart(home,room,side,.25,1.1,1);assert.deepEqual(r,expected);
    const part={id:"part",of:"home",f:0,r},after={...home,rooms:[room,part]};
    assert(doors.every(o=>openingRuns(after,room,o.side).some(w=>w.a<=1.6&&w.b>=2.4)));
    assert(!wallsOf(after,0).some(w=>w.rooms.includes(room)&&w.rooms.includes(part)));
    assert.equal(measuredRoomPart(home,room,side,1,2,1),null);
  }
  for(const [offset,width,depth] of [[-1,1,1],[0,.59,1],[0,1,.59],[3.5,1,1],[0,1,21],[NaN,1,1],[0,Infinity,1]])assert.equal(measuredRoomPart(home,room,"N",offset,width,depth),null);
  const ok=[.25,-1,1.35,0],outline={id:"yard",f:0,out:1,r:[0,-3,4,0],shape:[[0,0],[1,0],[1,1],[.4,1],[.4,.3],[.05,.3],[.05,1],[0,1]]};
  assert.deepEqual(measuredRoomPart({...home,rooms:[room,outline]},room,"N",.25,1.1,1),ok,"empty concave recess is not mapped ground");
  for(const other of [{...outline,shape:undefined},{...outline,shape:[[0,0],[1,0],[1,1],[0,1]]},{id:"neighbour",f:0,r:[1,-1.5,3,0]},{id:"lower",f:0,out:1,up:-2,r:[.7,-.8,.9,-.6]}]){
    assert.equal(measuredRoomPart({...home,rooms:[room,other]},room,"N",.25,1.1,1),null);
  }
  const adjoining={id:"sibling",f:0,of:"home",r:[-2,-2,0,0]},window={id:"neighbour",room:"sibling",side:"E",at:.75,w:.4};
  assert.equal(measuredRoomPart({...home,rooms:[room,adjoining],openings:[...doors,window]},room,"N",0,1,1),null);
  const gateRoom={id:"yard",f:0,out:1,r:[-2,-2,0,0]},gate={id:"gate",room:"yard",side:"E",at:.75,w:.4,gate:1};
  assert.equal(measuredRoomPart({...home,rooms:[room,gateRoom],openings:[...doors,gate]},room,"N",0,1,1),null);
  // A slanted perimeter gate can lie away from its rectangle's nominal
  // side. Protect its real position and width without filling the recess.
  const slant={id:"slope",f:0,out:1,r:[-2,-2,0,0],shape:[[0,0],[1,0],[0,1]]},
    slantGate={id:"slopeGate",room:"slope",side:"E",at:.5,w:.6,door:1,gate:1};
  const {openingObstacles,roomPartClear}=await module$("plan");
  const slantObstacles=openingObstacles({rooms:[slant],openings:[slantGate]},0,undefined,true);
  assert.equal(slantObstacles[0].off,-1);
  assert.equal(roomPartClear([-1,-1.2,-.4,-.4],slantObstacles),false);
  assert.equal(roomPartClear([0,-1.2,.6,-.4],slantObstacles),true);
  for(const [key,row] of [["stairs",{f:0,r:[.3,-2,1,-.1]}],["items",{f:0,r:[.3,-2,1,-.1]}],["items",{f:0,turn:1,r:[-.2,-3.4,1.8,-3.2]}]]){
    const occupied={...home,[key]:[row]};
    // The rotated fixture is tested against a deeper extension, whose right
    // corner intersects the actual slanted end rather than its stored box.
    if(row.turn)assert.equal(measuredRoomPart(occupied,room,"N",.25,1.1,3),null);
    else assert.equal(measuredRoomPart(occupied,room,"N",.25,1.1,1),null);
  }
  assert.deepEqual(measuredRoomPart({...home,rooms:[room,{id:"up",f:1,r:ok}]},room,"N",.25,1.1,1),ok);
  assert.equal(measuredRoomPart({...home,rooms:[room,...Array.from({length:59},()=>({f:1,r:ok}))]},room,"N",.25,1.1,1),null);
});

test("on a tablet preview measured joined room part despite blocked auto placement, validate and reopen",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const room={id:"home",name:"Living room",f:0,r:[0,0,4,4],kind:"none",area:"salotto"},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[room],openings:["N","E","S","W"].map(side=>({id:side,name:"Door",room:"home",side,at:.5,w:.8,door:1,sensor:"binary_sensor."+side.toLowerCase()})),stairs:[],items:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(2,2));const before=(await peek()).plan;
  assert.equal(await ed.locator("[data-e=roompart]").count(),0);
  await ed.locator("summary").filter({hasText:"Place a room part precisely"}).click();
  const set=async(k,v)=>ed.locator(`[data-roompart=${k}]`).fill(v);
  await set("offset",".25");await set("width","1.1");await set("depth","1");
  await ed.locator("[data-e=preview-roompart]").click();
  const preview=ed.locator("[data-roompart-preview]");assert.equal(await preview.count(),1);
  const pb=await preview.boundingBox(),bb=await ed.locator("svg.board").boundingBox();
  assert(pb.x>=bb.x&&pb.y>=bb.y&&pb.x+pb.width<=bb.x+bb.width&&pb.y+pb.height<=bb.y+bb.height);
  assert.deepEqual((await peek()).plan,before);assert.equal(await ed.locator("[data-e=save]").isDisabled(),true);
  await set("width","2");assert.equal(await preview.count(),0);
  await ed.locator("[data-e=add-roompart]").click();assert.deepEqual((await peek()).plan,before);
  assert.equal(await preview.count(),0);
  await set("width","1.1");await ed.locator("[data-e=preview-roompart]").click();assert.equal(await preview.count(),1);
  await ed.locator("[data-e=add-roompart]").click();
  const after=(await peek()).plan,part=after.rooms.at(-1);assert.deepEqual(part.r,[.25,-1,1.35,0]);assert.equal(part.of,"home");assert.deepEqual(after.openings,before.openings);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan,after);
  const {openingRuns}=await module$("plan");assert(after.openings.every(o=>openingRuns(after,after.rooms[0],o.side).some(w=>w.a<=1.6&&w.b>=2.4)));
}));

test("precise joined section resize keeps other rooms, real wall openings and physical fittings fixed",async()=>{
  const {measuredRoomEdge,applyMeasuredRoomEdge,openingRuns}=await module$("plan");
  const main={id:"main",f:0,r:[0,0,4,4],kind:"none"},part={id:"part",of:"main",f:0,r:[4,1,6,3],kind:"none"},
    door={id:"door",room:"part",side:"N",at:.35,w:.6,door:1,sensor:"binary_sensor.back"},
    camera={id:"camera",room:"part",p:[.25,0],h:2.8,aim:90,lenses:"beside",aim2:180},
    hidden={room:"main",p:[.5,.5],also:[{room:"part",p:[.5,.5]}]},
    home={rooms:[main,part],openings:[door],stairs:[],items:[{id:"chair",kind:"officechair",f:0,r:[4.3,1.7,4.9,2.4]}],lamps:[],things:[],cameras:[camera],stash:{"light.hidden":hidden}};
  const before=structuredClone(home),edit=measuredRoomEdge(home,part,"E",.75);
  assert.deepEqual(edit.r,[4,1,6.75,3]);assert.deepEqual(home,before);
  assert(applyMeasuredRoomEdge(home,part,"E",.75));assert.deepEqual(main,before.rooms[0]);assert.deepEqual(home.items,before.items);
  assert.equal(door.sensor,"binary_sensor.back");assert(Math.abs(4+door.at*2.75-4.7)<.001);
  assert(openingRuns(home,part,"N").some(w=>w.a<=4.4&&w.b>=5));
  assert(Math.abs(4+camera.p[0]*2.75-4.5)<.001);assert.equal(camera.p[1],0);assert.equal(camera.aim2,180);assert.equal(camera.set,1);
  assert(Math.abs(4+hidden.also[0].p[0]*2.75-5)<.001);
  for(const [side,delta] of [["W",-.5],["W",.5],["N",.3],["E",-2.2],["E",Infinity],["E",0]])assert.equal(measuredRoomEdge(home,part,side,delta),null);
  const cases=[
    {...home,rooms:[main,part,{id:"other",f:0,r:[6.75,1,8,3]}]},
    {...home,rooms:[main,part,{id:"yard",f:0,out:1,r:[6.75,1,8,3]}]},
    {...home,stairs:[{f:0,r:[6.75,1,7.5,3]}]},
    {...home,items:[...home.items,{id:"new",kind:"bench",f:0,r:[6.8,1,7.3,2]}]},
    {...home,openings:[...home.openings,{id:"new",room:"part",side:"E",at:.5,w:.8}]},
    {...home,cameras:[...home.cameras,{id:"edge",room:"part",p:[1,.5]}]},
    {...home,stash:{...home.stash,"camera.wall":{room:"part",p:[1,.5]}}},
  ];
  for(const plan of cases){const saved=structuredClone(plan);assert.equal(applyMeasuredRoomEdge(plan,part,"E",.5),false);assert.deepEqual(plan,saved);}
  const shrunk=measuredRoomEdge(home,part,"E",-.6);assert.deepEqual(shrunk.r,[4,1,6.15,3]);
  const overlaps={...home,items:[...home.items,{id:"other",kind:"metalrail",f:0,turn:1,r:[5.6,.6,7.6,.8]}]};
  assert.equal(measuredRoomEdge(overlaps,part,"E",.5),null,"the rotated obstruction actually crosses the extension");
  // All four signed directions honour the selected edge, not the old
  // automatic width/depth heuristic that may move a different wall.
  for(const [side,base,r] of [
    ["N",[0,4,4,7],[0,-.5,4,4]],["S",[0,-3,4,0],[0,0,4,4.5]],
    ["W",[4,0,7,4],[-.5,0,4,4]],["E",[-3,0,0,4],[0,0,4.5,4]],
  ]){
    const m={id:"m",f:0,r:base,kind:"none"},p={id:"p",of:"m",f:0,r:[0,0,4,4],kind:"none"},h={rooms:[m,p],items:[],stairs:[],openings:[]};
    assert.deepEqual(measuredRoomEdge(h,p,side,.5).r,r);
    assert(applyMeasuredRoomEdge(h,p,side,.5));assert(applyMeasuredRoomEdge(h,p,side,-.5));assert.deepEqual(p.r,[0,0,4,4]);
  }
});

test("on a tablet preview and resize an existing joined section while preserving its hidden camera and door",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const main={id:"home",name:"Living room",f:0,r:[0,0,4,4],kind:"none",area:"salotto"},child={id:"part",name:"Living room",f:0,r:[4,1,6,3],kind:"none",of:"home"},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[main,child],openings:[{id:"door",name:"Door",room:"part",side:"N",at:.35,w:.6,door:1,sensor:"binary_sensor.back"}],stairs:[],items:[],
      places:{"camera.hidden":{room:"part",p:[.25,0],h:2.4,wide:90,far:5,aim:180,lenses:"beside",aim2:90,wide2:75,tilt2:35}},hidden:["camera.hidden"]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(5,2));const before=(await peek()).plan;assert.equal((await peek()).sel.id,"part");
  await ed.locator("summary").filter({hasText:"Resize a joined section precisely"}).click();
  await ed.locator('[data-roompart="edge"]').selectOption("E");
  const delta=ed.locator('[data-roompart="delta"]');
  await delta.fill(".75");await ed.locator("[data-e=preview-roomedge]").click();
  assert.equal(await ed.locator("[data-roompart-preview]").count(),1);assert.deepEqual((await peek()).plan,before);
  await delta.fill("-1.9");assert.equal(await ed.locator("[data-roompart-preview]").count(),0);
  await ed.locator("[data-e=apply-roomedge]").click();assert.deepEqual((await peek()).plan,before);
  await delta.fill(".75");await ed.locator("[data-e=preview-roomedge]").click();await ed.locator("[data-e=apply-roomedge]").click();
  const after=(await peek()).plan;
  assert.deepEqual(after.rooms.find(q=>q.id==="part").r,[4,1,6.75,3]);assert.deepEqual(after.rooms[0],before.rooms[0]);
  assert.equal(after.openings[0].sensor,before.openings[0].sensor);assert(Math.abs(after.openings[0].at*2.75-.7)<.001);
  assert(Math.abs(after.places["camera.hidden"].p[0]*2.75-.5)<.001);assert.equal(after.places["camera.hidden"].aim2,90);
  assert.deepEqual(after.hidden,before.hidden);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

const STAGE21_INDOOR=["littertray","dressingtable"],STAGE21_OUTDOOR=["gardentree","parasol","gardenstorage","compostbin","wheelbarrow","trellisarch"];
test("eight missing decorative objects have finite bounded static models under every turn",async()=>{
  const {FURNITURE,blocksOf,isFurniture}=await module$("furniture"),{INDOORS,OUTDOORS,BURNS}=await module$("machines"),{canWork}=await module$("live");
  for(const kind of [...STAGE21_INDOOR,...STAGE21_OUTDOOR]){
    const [name,w,d]=FURNITURE[kind];assert(name);assert(isFurniture({kind}));assert.equal(OUTDOORS.includes(kind),STAGE21_OUTDOOR.includes(kind));
    assert(!INDOORS.includes(kind)&&!BURNS.includes(kind)&&!canWork({kind}),kind);
    for(const [width,depth] of [[w,d],[.1,.1],[6,3],[.1,6],[6,.1]])for(const turn of [0,1,2,3,4,5,6,7]){
      const blocks=blocksOf({kind,r:[0,0,width,depth],turn});
      assert(blocks.length>=6&&blocks.length<=18,kind);
      assert(blocks.every(b=>b.every(Number.isFinite)&&b[0]>=-1e-6&&b[1]>=-1e-6&&b[2]>=-1e-6&&b[3]<=width+1e-6&&b[5]<=depth+1e-6&&b[0]<b[3]&&b[1]<b[4]&&b[2]<b[5]),kind);
      if(turn%2)assert(blocks.every(b=>b.about?.every(Number.isFinite)));
    }
  }
});

for(const [group,kinds,out] of [["indoor",STAGE21_INDOOR,false],["garden shade and storage",STAGE21_OUTDOOR.slice(0,3),true],["garden tools and arch",STAGE21_OUTDOOR.slice(3),true]]){
  test(`on a tablet place rotate resize and reopen the new ${group} decorative objects`,async()=>withPage({width:1024,height:768},async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,12,6],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,6,12,20],kind:"garden",out:1},
      {id:"patio",name:"Garden",f:0,r:[0,9,12,17],kind:"garden",out:1,of:"yard",up:.75,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.6],[.35,.6],[.35,1],[0,1]]}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    const {groundOf,precisePieceSpot}=await module$("ground");
    for(const [i,kind] of kinds.entries()){
      await ed.locator("[data-mode=furniture]").click();await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator("[data-add="+kind+"]").click();
      const current=(await peek()).plan.items.at(-1);assert.equal(current.kind,kind);assert.equal(current.device,undefined);
      assert.equal(await ed.locator("[data-s=device]").count(),0);assert.equal(await ed.locator("[data-s=start]").count(),0);
      await ed.locator("[data-e=twist]").click();
      const rotated=(await peek()).plan.items.at(-1);assert.notEqual(rotated.turn,current.turn);
      const wider=+(rotated.r[2]-rotated.r[0]+.1).toFixed(3),width=ed.locator('[data-v="w"]');await width.fill(String(wider));await width.press("Tab");
      const measured=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await measured.locator("summary").click();
      await ed.locator("[data-piece-room]").selectOption(out?"patio":"home");
      const x=1.5+i*3,z=2;
      await ed.locator("[data-piece-x]").fill(String(x));await ed.locator("[data-piece-z]").fill(String(z));await ed.locator("[data-e=placepiece]").click();
      const now=(await peek()).plan,item=now.items.at(-1),host=now.rooms.find(r=>r.id===(out?"patio":"home"));
      assert(Math.abs(item.r[2]-item.r[0]-wider)<.002);assert.equal(item.turn,rotated.turn);
      assert(Math.abs((item.r[0]+item.r[2])/2-host.r[0]-x)<.002);assert(Math.abs((item.r[1]+item.r[3])/2-host.r[1]-z)<.002);
      const G=out?groundOf(now,0):null;assert.deepEqual(precisePieceSpot(now,host,item,x,z,now.items,G),item.r);
      if(out)assert.equal(G.at(host.r[0]+x,host.r[1]+z),.75);
    }
    const expected=(await peek()).plan;await ed.locator("[data-e=undo]").click();assert.notDeepEqual((await peek()).plan,expected);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,expected);
    await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,expected);
  }));
}

test("eight decorative additions bake lightweight finite geometry at different actual garden heights",async()=>{
  const {FURNITURE}=await module$("furniture"),{buildFloor}=await module$("model"),{linksOf}=await module$("live"),{squeeze}=await module$("plan");
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,18,6],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[0,6,18,20],kind:"garden",out:1},
    {id:"patio",name:"Garden",f:0,r:[0,10,18,16],kind:"garden",out:1,of:"yard",up:.75}],openings:[],items:[],stairs:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  for(const [kinds,z] of [[STAGE21_INDOOR,1],[STAGE21_OUTDOOR.slice(0,3),7],[STAGE21_OUTDOOR.slice(3),11]])for(const [i,kind] of kinds.entries()){
    const [,w,d]=FURNITURE[kind],x=.5+i*3.2;home.items.push({id:kind,kind,f:0,r:[x,z,x+w,z+d],turn:1});
  }
  const placed=squeeze(structuredClone(home));for(const item of placed.items)assert.equal(item.lift,STAGE21_OUTDOOR.slice(3).includes(item.kind)?.75:0);
  const old=buildFloor({...placed,items:[]},0,{}),fresh=buildFloor(placed,0,{}),before=old.mesh.geometry.attributes.position.array,after=fresh.mesh.geometry.attributes.position.array;
  const vertices=(after.length-before.length)/3;assert(vertices>0&&vertices<12000);assert(after.every(Number.isFinite));
  assert.deepEqual(linksOf({states:{},entities:{}},{things:[],lamps:[],climate:[]},placed),[]);
  console.log("Eight new objects baked vertices:",vertices);
});

test("measured garden corner uses saved precision and protects other levels, gates and hidden fittings",async()=>{
  const {measuredGardenCorner,applyMeasuredGardenCorner,cornersOf,sideAt}=await module$("ground");
  const base={id:"yard",f:0,out:1,r:[0,0,10,10]},level={id:"high",f:0,out:1,of:"yard",up:.65,r:[1,1,9,9],shape:[[0,0],[1,0],[1,1],[.5,1],[.5,.5],[0,.5]]},
    other={id:"lower",f:0,out:1,of:"yard",up:-.3,r:[6.5,6.5,7.5,7.5]},
    gate={id:"gate",room:"high",side:"N",at:.7,w:.8,door:1,gate:1,sensor:"binary_sensor.gate"},
    camera={room:"high",p:[.1,.1],aim:90,lenses:"beside",aim2:180},light={room:"yard",p:[.1,.1],also:[{room:"high",p:[.8,.3]}]},
    home={rooms:[base,level,other],openings:[gate],items:[{id:"chair",kind:"chair",f:0,r:[7,2,7.5,2.5]}],stairs:[],stash:{"camera.hidden":camera,"light.hidden":light}};
  const before=structuredClone(home),edit=measuredGardenCorner(home,level,4,4.237,3.417);
  assert(edit);assert.deepEqual(home,before);assert.deepEqual(edit.r,level.r);
  assert.deepEqual(edit.shape[4],[.5296,.4271]);assert(applyMeasuredGardenCorner(home,level,4,4.237,3.417));
  assert.deepEqual(home.rooms[0],before.rooms[0]);assert.deepEqual(home.rooms[2],before.rooms[2]);assert.deepEqual(home.openings,before.openings);assert.deepEqual(home.stash,before.stash);
  assert(Math.hypot(...cornersOf(level)[4].map((v,k)=>v-[5.237,4.417][k]))<.001);
  for(const [x,z] of [[4,8],[NaN,2],[9,9],[4.2368,3.4168],[-3,-3]])assert.equal(measuredGardenCorner(home,level,4,x,z),null);

  const old=before.rooms[1],testHome={...before,rooms:[before.rooms[0],old,before.rooms[2]]};
  for(const blocked of [
    {...testHome,rooms:[...testHome.rooms,{id:"sibling",out:1,f:0,of:"yard",up:.2,r:[3,4.8,3.3,4.95]}]},
    {...testHome,rooms:[...testHome.rooms,{id:"house",f:0,r:[3,4.8,3.3,4.95]}]},
    {...testHome,items:[{id:"pot",kind:"plant",f:0,r:[3,4.8,3.3,4.95]}]},
    {...testHome,stairs:[{id:"steps",f:0,r:[3,4.8,3.3,4.95]}]},
    {...testHome,stash:{"camera.edge":{room:"yard",p:[.31,.49]}}},
    {...testHome,openings:[...before.openings,{id:"gate2",room:"high",side:"S",at:.25,w:.8,door:1,gate:1}]},
  ]){
    const snapshot=structuredClone(blocked);assert.equal(applyMeasuredGardenCorner(blocked,old,4,4.237,3.417),false);assert.deepEqual(blocked,snapshot);
  }
  // The child must remain inside a concave parent's outline, including its
  // complete edges, not merely the new vertex.
  const concave={id:"yard",f:0,out:1,r:[0,0,10,10],shape:[[0,0],[1,0],[1,1],[.6,1],[.6,.5],[.4,.5],[.4,1],[0,1]]},
    small={id:"child",of:"yard",out:1,f:0,r:[1,1,3,8]},hc={rooms:[concave,small],openings:[],stairs:[],items:[]};
  assert.equal(measuredGardenCorner(hc,small,2,6,7),null,"vertex inside opposite arm is not permission to cross the hole");
  // Moving an extreme corner changes the saved box. Preserve every physical
  // dot and gate coordinate after rebasing, including hidden secondary dots.
  const outer={id:"outer",f:0,out:1,r:[0,0,8,8]},camera2={room:"outer",p:[.75,.75],aim:270,lenses:"beside",aim2:90},
    light2={room:"outer",p:[.7,.65],also:[{room:"outer",p:[.85,.8]}]},
    gate2={id:"g2",room:"outer",side:"S",at:.75,w:.6,door:1,gate:1,sensor:"binary_sensor.back"},
    h2={rooms:[outer],openings:[gate2],stairs:[],items:[],stash:{"camera.hidden":camera2,"light.hidden":light2}};
  assert(applyMeasuredGardenCorner(h2,outer,0,-.237,-.417));assert.deepEqual(outer.r,[-.237,-.417,8,8]);
  const physical=d=>d.p.map((v,k)=>outer.r[k]+v*(outer.r[k+2]-outer.r[k]));
  for(const [d,expected] of [[camera2,[6,6]],[light2,[5.6,5.2]],[light2.also[0],[6.8,6.4]]])assert(Math.hypot(...physical(d).map((v,k)=>v-expected[k]))<.002);
  const m=outer.r[0]+gate2.at*(outer.r[2]-outer.r[0]);assert(Math.abs(m-6)<.002);assert.equal(sideAt(outer,"S",m),8);assert.equal(gate2.sensor,"binary_sensor.back");
  assert.equal(camera2.aim2,90);
});

test("on a tablet preview an exact garden corner on a raised level, reject invalid input and reopen",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const base={id:"yard",name:"Garden",f:0,kind:"garden",out:1,r:[0,0,10,10]},level={id:"high",name:"Garden",kind:"garden",f:0,out:1,of:"yard",up:.65,r:[1,1,9,9],shape:[[0,0],[1,0],[1,1],[.5,1],[.5,.5],[0,.5]],floor:{is:"decking"}},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"House",f:0,r:[0,-3,10,0],kind:"none"},base,level,
      {id:"lower",name:"Garden",kind:"garden",f:0,out:1,of:"yard",up:-.3,r:[6.5,6.5,7.5,7.5]}],
      openings:[{id:"gate",name:"Gate",room:"high",side:"N",at:.7,w:.8,door:1,gate:1,sensor:"binary_sensor.back"}],stairs:[],items:[],
      places:{"camera.hidden":{room:"high",p:[.1,.1],h:2.4,wide:90,far:5,aim:180,lenses:"beside",aim2:90,wide2:75,tilt2:35},
        "light.hidden":{room:"house",p:[.1,.1],also:[{room:"high",p:[.8,.3]}]}},hidden:["camera.hidden","light.hidden"]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(2,2));await ed.locator("[data-level-host]").selectOption("high");
  await page.mouse.click(...await at(5,5));assert.equal((await peek()).sel.id,"high");
  const before=(await peek()).plan;
  await ed.locator("summary").filter({hasText:"Position this garden corner precisely"}).click();
  const x=ed.locator('[data-garden-corner="x"]'),z=ed.locator('[data-garden-corner="z"]');
  await x.fill("4.237");await z.fill("3.417");await ed.locator("[data-e=preview-corner]").click();
  assert.equal(await ed.locator("[data-garden-corner-preview]").count(),1);assert.deepEqual((await peek()).plan,before);
  assert.equal(await ed.locator("[data-e=save]").isDisabled(),true);
  await x.fill("4");await z.fill("8");assert.equal(await ed.locator("[data-garden-corner-preview]").count(),0);
  await ed.locator("[data-e=apply-corner]").click();assert.deepEqual((await peek()).plan,before);
  await x.fill("4.237");await z.fill("3.417");await ed.locator("[data-e=preview-corner]").click();assert.equal(await ed.locator("[data-garden-corner-preview]").count(),1);
  await ed.locator("[data-e=apply-corner]").click();
  const after=(await peek()).plan,high=after.rooms.find(r=>r.id==="high");
  assert.deepEqual(high.shape[4],[.5296,.4271]);assert.equal(high.up,.65);assert.deepEqual(high.floor,before.rooms.find(r=>r.id==="high").floor);
  assert.deepEqual(after.rooms.filter(r=>r.id!=="high"),before.rooms.filter(r=>r.id!=="high"));assert.deepEqual(after.openings,before.openings);assert.deepEqual(after.places,before.places);assert.deepEqual(after.hidden,before.hidden);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("on a tablet a measured exterior garden corner rebases but does not move saved hidden placements or gate",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const garden={id:"yard",name:"Garden",f:0,kind:"garden",out:1,r:[0,0,8,8]},
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"House",f:0,r:[0,9,8,12],kind:"none"},garden],
      openings:[{id:"gate",name:"Gate",room:"yard",side:"S",at:.75,w:.6,door:1,gate:1,sensor:"binary_sensor.back"}],items:[],stairs:[],
      places:{"camera.hidden":{room:"yard",p:[.75,.75],h:2.4,wide:90,far:5,aim:180,lenses:"beside",aim2:90,wide2:75,tilt2:35},
        "light.hidden":{room:"house",p:[.7,.65],also:[{room:"yard",p:[.85,.8]}]}},hidden:["camera.hidden","light.hidden"]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(4,7.7));assert.equal((await peek()).sel.id,"yard");await ed.locator("[data-e=corners]").click();await page.mouse.click(...await at(0,0));
  assert.equal((await peek()).sel.id,"yard");
  const corner=ed.locator("summary").filter({hasText:"Position this garden corner precisely"});assert.equal(await corner.count(),1);
  await corner.click();
  const before=(await peek()).plan;
  await ed.locator('[data-garden-corner="x"]').fill("-.237");await ed.locator('[data-garden-corner="z"]').fill("-.417");await ed.locator("[data-e=preview-corner]").click();
  const preview=ed.locator("[data-garden-corner-preview]");assert.equal(await preview.count(),1);assert.deepEqual((await peek()).plan,before);
  const pb=await preview.boundingBox(),bb=await ed.locator("svg.board").boundingBox();assert(pb.x>=bb.x&&pb.y>=bb.y&&pb.x+pb.width<=bb.x+bb.width&&pb.y+pb.height<=bb.y+bb.height);
  await ed.locator("[data-e=apply-corner]").click();
  const after=(await peek()).plan;assert.deepEqual(after.rooms.find(r=>r.id==="yard").r,[-.237,-.417,8,8]);
  const physical=(p,d)=>{const r=p.rooms.find(q=>q.id===d.room).r;return d.p.map((v,k)=>r[k]+v*(r[k+2]-r[k]));},
    {sideAt}=await module$("ground"),gatePoint=p=>{const o=p.openings[0],r=p.rooms.find(q=>q.id===o.room),m=r.r[0]+o.at*(r.r[2]-r.r[0]);return [m,sideAt(r,o.side,m)];};
  for(const [prior,next] of [[before.places["camera.hidden"],after.places["camera.hidden"]],[before.places["light.hidden"],after.places["light.hidden"]],
    [before.places["light.hidden"].also[0],after.places["light.hidden"].also[0]]])assert(Math.hypot(...physical(before,prior).map((v,k)=>v-physical(after,next)[k]))<.002);
  assert(Math.hypot(...gatePoint(before).map((v,k)=>v-gatePoint(after)[k]))<.002);assert.equal(after.openings[0].sensor,"binary_sensor.back");
  assert.equal(after.places["camera.hidden"].aim2,90);assert.deepEqual(after.hidden,before.hidden);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("decorative fence height changes only local vertical blocks under every turn, never ground or route footprints",async()=>{
  const {blocksOf,FENCE_HEIGHTS,fenceHeight,validFenceHeight}=await module$("furniture"),{footpaths,edgeFenceChoices}=await module$("ground");
  const kinds=Object.keys(FENCE_HEIGHTS);
  assert.deepEqual(FENCE_HEIGHTS,{woodfence:1.5,picket:.84,metalrail:1.24,stonewall:.89});
  for(const kind of kinds)for(const turn of [0,1,2,3,4,5,6,7]){
    const item={id:"fence",kind,f:0,r:[1,2,3,2.2],turn,y:.75};
    const old=blocksOf(item);assert.equal(fenceHeight(item),FENCE_HEIGHTS[kind]);
    assert.deepEqual(blocksOf({...item,height:FENCE_HEIGHTS[kind]}),old,"default mesh is bit-for-bit identical");
    for(const height of [.2,.63,1.89,3]){
      const blocks=blocksOf({...item,height});assert.equal(blocks.length,old.length);
      assert(Math.abs(Math.min(...blocks.map(b=>b[1]))-(.75+(Math.min(...old.map(b=>b[1]))-.75)*height/FENCE_HEIGHTS[kind]))<1e-8);
      assert(Math.abs(Math.max(...blocks.map(b=>b[4]))-(.75+height))<1e-8);
      for(const [i,b] of blocks.entries()){
        for(const k of [0,2,3,5,6,7])assert.equal(b[k],old[i][k]);assert.deepEqual(b.about,old[i].about);assert.equal(b.bit,old[i].bit);
        assert(Math.abs(b[1]-(.75+(old[i][1]-.75)*height/FENCE_HEIGHTS[kind]))<1e-8);
      }
    }
    for(const height of [NaN,Infinity,.19,3.01,"2",null]){assert.equal(validFenceHeight(kind,height),false);assert.deepEqual(blocksOf({...item,height}),old);}
  }
  const chair={kind:"chair",r:[0,0,1,1]};assert.deepEqual(blocksOf({...chair,height:3}),blocksOf(chair));assert.equal(validFenceHeight("chair",3),false);
  const base={id:"yard",f:0,out:1,r:[0,0,8,8]},raised={id:"high",f:0,out:1,of:"yard",up:.75,r:[0,4,8,8]},
    r=[1,4.06,4,4.18],fence={id:"f",kind:"metalrail",f:0,r,turn:0},home={rooms:[base,raised],items:[fence],openings:[],stairs:[]},tall={...home,items:[{...fence,height:2.6}]};
  assert.deepEqual(edgeFenceChoices(home,raised,.12),edgeFenceChoices(tall,raised,.12));
  for(const [a,b] of [[[2,3],[2,5]],[[.5,4.5],[6,4.5]]])assert.deepEqual(footpaths(home,0)(a,b),footpaths(tall,0)(a,b));
});

test("custom decorative fence height is reflected in the baked raised-ground mesh without extra model blocks",async()=>{
  const {buildFloor}=await module$("model"),{squeeze}=await module$("plan");
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,8,4],kind:"none"},
    {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,4,8,12]},{id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.75,r:[0,7,8,12]}],
    openings:[],items:[{id:"f",kind:"woodfence",f:0,r:[2,8,5,8.14],turn:1}],stairs:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  const old=squeeze(structuredClone(home)),next=squeeze(structuredClone({...home,items:[{...home.items[0],height:2.6}]}));
  assert.equal(old.items[0].lift,.75);assert.equal(next.items[0].lift,.75);
  const a=buildFloor(old,0,{}).mesh.geometry.attributes.position.array,b=buildFloor(next,0,{}).mesh.geometry.attributes.position.array;
  // The existing mesh baker can subdivide visible faces differently when
  // their height changes. Procedural block count stays constant; bound the
  // resulting mesh variation and inspect the actual rotated fence footprint.
  assert(Math.abs(a.length-b.length)/3<512);
  const r=old.items[0].r,cx=(r[0]+r[2])/2,cz=(r[1]+r[3])/2;
  const top=vertices=>{
    let highest=-Infinity;
    for(let i=0;i<vertices.length;i+=3){
      const x=cx+(vertices[i]-cx+vertices[i+2]-cz)*Math.SQRT1_2,z=cz+(vertices[i+2]-cz-vertices[i]+cx)*Math.SQRT1_2;
      if(x>=r[0]-.001&&x<=r[2]+.001&&z>=r[1]-.001&&z<=r[3]+.001)highest=Math.max(highest,vertices[i+1]);
    }
    return highest;
  };
  assert(Math.abs(top(b)-3.35)<.001);assert(Math.abs(top(a)-2.25)<.001);
  console.log("Baked fence mesh vertex variation:",(b.length-a.length)/3,"physical tops",top(a),top(b));
});

test("on a tablet set reset duplicate and reopen four decorative fence heights without moving the plan",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const kinds=["woodfence","picket","metalrail","stonewall"],heights=[2.6,.4,1.6,.65],
    plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"House",f:0,r:[0,0,12,4],kind:"none"},
      {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,4,12,14]},
      {id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.75,r:[0,6,12,14]}],
      openings:[],stairs:[],items:kinds.map((kind,i)=>({id:"f"+i,kind,f:0,r:[.55+2.7*i,6.2,2.35+2.7*i,6.4],turn:i%2})),places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  await ed.locator("[data-mode=furniture]").click();const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan,{FENCE_HEIGHTS}=await module$("furniture");
  for(const [i,kind] of kinds.entries()){
    await page.mouse.click(...await at(1.45+i*2.7,6.3));assert.equal((await peek()).sel.id,"f"+i);
    const input=ed.locator("[data-fence-height]");assert.equal(+(await input.inputValue()),FENCE_HEIGHTS[kind]);
    await input.fill("3.1");await ed.locator("[data-e=set-fence-height]").click();assert.equal((await peek()).plan.items[i].height,undefined);
    await input.fill(String(heights[i]));await ed.locator("[data-e=set-fence-height]").click();assert.equal((await peek()).plan.items[i].height,heights[i]);
    assert.deepEqual((await peek()).plan.items[i].r,before.items[i].r);
  }
  const saved=(await peek()).plan;assert.deepEqual(saved.rooms,before.rooms);assert.deepEqual(saved.openings,before.openings);
  await ed.locator("[data-e=reset-fence-height]").click();assert.equal((await peek()).plan.items[3].height,undefined);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,saved);
  await ed.locator("[data-e=redo]").click();assert.equal((await peek()).plan.items[3].height,undefined);
  await ed.locator("[data-e=undo]").click();await page.mouse.click(...await at(9.55,6.3));
  await ed.locator("[data-e=twin]").click();const copied=(await peek()).plan.items.at(-1);assert.equal(copied.height,.65);assert.equal(copied.device,undefined);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,saved);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,saved);
  await ed.locator("[data-mode=furniture]").click();await page.mouse.click(...await at(1.45,6.3));
  assert.equal(+(await ed.locator("[data-fence-height]").inputValue()),2.6);
}));

test("measured garden gate requires full actual straight fence span and rejects occupied or uneven edges",async()=>{
  const {measuredGardenGate}=await module$("plan"),{sideAt}=await module$("ground");
  const house={id:"house",f:0,r:[0,-3,8,0]},yard={id:"yard",f:0,out:1,r:[0,0,8,8],shape:[[0,0],[1,0],[1,1],[.5,1],[.5,.5],[0,.5]],up:.5},
    gate={id:"gate",room:"yard",side:"S",at:.475,w:1,door:1,gate:1,sensor:"binary_sensor.gate"},
    home={rooms:[house,yard],items:[],stairs:[],openings:[gate]};
  const before=structuredClone(home);
  assert.deepEqual([3.3,3.8,4.3].map(x=>sideAt(yard,"S",x)),[4,4,8],"old nominal span crosses a real corner");
  assert.equal(measuredGardenGate(home,gate,3.8,1),null);
  const fit=measuredGardenGate(home,gate,2,1);assert.deepEqual(fit,{at:.25,w:1,rect:[1.5,3.965,2.5,4.035],lift:.5});
  assert.deepEqual(measuredGardenGate(home,gate,5.5,1),{at:.6875,w:1,rect:[5,7.965,6,8.035],lift:.5});
  assert.equal(measuredGardenGate(home,gate,4.5,1),null,"5cm end clearance remains");
  assert.deepEqual(home,before);
  for(const [distance,width] of [[0,1],[8,1],[-1,1],[2,.39],[2,5.01],[NaN,1],[2,Infinity]])assert.equal(measuredGardenGate(home,gate,distance,width),null);
  for(const [key,row] of [["items",{id:"rail",kind:"metalrail",f:0,r:[1.6,3.95,2.4,4.05]}],
    ["stairs",{id:"steps",f:0,r:[1.6,3.5,2.4,4.3]}],
    ["items",{id:"rotated",kind:"woodfence",f:0,r:[.8,3.4,2.8,3.5],turn:1}]]){
    const blocked={...home,[key]:[row]};assert.equal(measuredGardenGate(blocked,gate,2,1),null);
  }
  const sameSide={...gate,id:"other",at:.33,w:.6};
  assert.equal(measuredGardenGate({...home,openings:[gate,sameSide]},gate,2,1),null);
  assert(measuredGardenGate({...home,openings:[gate,sameSide]},gate,5.5,1));
  const other={id:"otherYard",f:0,out:1,r:[0,4,4,6],up:1};
  assert.equal(measuredGardenGate({...home,rooms:[house,yard,other]},gate,2,1),null,"different-level neighbour cannot carry a straight gate");
  // The preview is not a cached decision: the selected level may be covered
  // by a different raised level before the next validation.
  home.rooms.push({id:"cover",f:0,out:1,of:"yard",r:[1,3,3,4],up:.9});
  assert.equal(measuredGardenGate(home,gate,2,1),null);home.rooms.pop();assert(measuredGardenGate(home,gate,2,1));
  home.rooms.push({...other,up:.5});
  assert(measuredGardenGate(home,gate,2,1),"a clear equal-height fence between separate gardens is drawn");
  const neighbourGate={id:"otherGate",room:"otherYard",side:"N",at:.5,w:.8,door:1,gate:1};
  home.openings.push(neighbourGate);assert.equal(measuredGardenGate(home,gate,2,1),null,"other host's gate on the same physical fence is protected");
  const flat={id:"yard",f:0,out:1,r:[0,0,8,8]},straight={...home,rooms:[house,flat],openings:[gate]};
  assert(measuredGardenGate(straight,gate,2,1));gate.side="N";assert.equal(measuredGardenGate(straight,gate,2,1),null,"no fence is drawn on the house-facing flat side");
  const slope={...yard,shape:[[0,0],[1,0],[0,1]]};gate.side="S";
  assert.equal(measuredGardenGate({...home,rooms:[house,slope],openings:[gate]},gate,2,1),null,"no unsupported diagonal gate representation");
});

test("on a tablet preview and repair a linked garden gate spanning a concave corner safely",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"House",f:0,r:[0,-3,8,0],kind:"none"},
    {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,0,8,2.5],shape:[[0,0],[1,0],[1,1],[.5,1],[.5,.5],[0,.5]],up:.5}],
    openings:[{id:"gate",room:"yard",name:"Back gate",side:"S",at:.475,w:1,door:1,gate:1,sensor:"binary_sensor.back",style:"french"}],
    stairs:[],items:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  await ed.locator("[data-mode=doors]").click();const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(3.8,1.25));assert.equal((await peek()).sel.id,"gate");
  const before=(await peek()).plan;
  await ed.locator("summary").filter({hasText:"Position garden gate precisely"}).click();
  const distance=ed.locator('[data-garden-gate="distance"]'),width=ed.locator('[data-garden-gate="width"]');
  assert.equal(+(await distance.inputValue()),3.8);
  await ed.locator("[data-e=preview-gate]").click();assert.equal(await ed.locator("[data-garden-gate-preview]").count(),0);assert.deepEqual((await peek()).plan,before);
  await distance.fill("2");await width.fill("1.1");await ed.locator("[data-e=preview-gate]").click();
  assert.equal(await ed.locator("[data-garden-gate-preview]").count(),1);assert.deepEqual((await peek()).plan,before);assert.equal(await ed.locator("[data-e=save]").isDisabled(),true);
  await distance.fill("3.8");assert.equal(await ed.locator("[data-garden-gate-preview]").count(),0);await ed.locator("[data-e=apply-gate]").click();assert.deepEqual((await peek()).plan,before);
  await distance.fill("2");await ed.locator("[data-e=preview-gate]").click();await ed.locator("[data-e=apply-gate]").click();
  const after=(await peek()).plan;assert.deepEqual(after.openings[0],{...before.openings[0],at:.25,w:1.1});assert.deepEqual(after.rooms,before.rooms);assert.deepEqual(after.items,before.items);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan,after);
}));

test("measured garden staircase fits a clear actual transition even when all automatic choices are occupied",async()=>{
  const {groundOf,stepChoices,stepTransitions,measuredStep}=await module$("ground");
  const house={id:"home",f:0,r:[0,-3,8,0]},yard={id:"yard",out:1,f:0,r:[0,0,8,8]},high={id:"high",out:1,f:0,of:"yard",up:.6,r:[0,4,8,8]},
    pots=[2,4,6].map((x,i)=>({id:"pot"+i,kind:"flowerplanter",f:0,r:[x-.15,3.3,x+.15,3.7]})),
    home={rooms:[house,yard,high],items:pots,stairs:[],openings:[]};
  assert.equal(stepChoices(home,0,"yard").length,0);
  const transitions=stepTransitions(home,0,"yard");assert.equal(transitions.length,1);const {key}=transitions[0],before=structuredClone(home);
  const choice=measuredStep(home,0,"yard",key,3.05,.85,1.2);
  assert.deepEqual(choice,{r:[2.625,2.8,3.475,4],low:0,high:.6,from:[0,4],to:[8,4]});assert.deepEqual(home,before);
  const next={...home,items:[...pots,{id:"steps",f:0,kind:"steps",r:choice.r}]},flight=groundOf(next,0).flights.find(q=>q.id==="steps");
  assert.equal(flight.up,0);assert.equal(flight.high,.6);assert.equal(flight.line,"z");
  for(const [offset,width,depth] of [[2,.85,1.2],[.4,.85,1.2],[3.05,.59,1.2],[3.05,.85,.59],[3.05,4.01,1.2],[3.05,.85,6.01],[NaN,1,1],[3.05,Infinity,1]])assert.equal(measuredStep(home,0,"yard",key,offset,width,depth),null);
  for(const [column,row] of [["items",{id:"fence",kind:"woodfence",f:0,r:[2.9,3.35,3.2,3.45]}],
    ["items",{id:"rail",kind:"metalrail",f:0,r:[2.1,2.3,4.1,2.4],turn:1}],
    ["stairs",{id:"steps",f:0,r:[2.9,2.85,3.2,3.1]}]]){
    const blocked={...home,[column]:[...home[column],row]};assert.equal(measuredStep(blocked,0,"yard",key,3.05,.85,1.2),null);
  }
  const gate={id:"gate",room:"high",side:"N",at:3.05/8,w:.8,door:1,gate:1};
  assert.equal(measuredStep({...home,openings:[gate]},0,"yard",key,3.05,.85,1.2),null);
  // An inset missing patch crosses the lower approach, though the full
  // transition remains present and the requested centre itself is valid.
  const notched={...yard,shape:[[0,0],[.35,0],[.35,.43],[.45,.43],[.45,0],[1,0],[1,1],[0,1]]},
    gap={...home,rooms:[house,notched,high]};
  assert.equal(measuredStep(gap,0,"yard",key,3.05,.85,1.2),null);
  const separate={...home,rooms:[house,yard,{...high,of:undefined}]};assert.deepEqual(stepTransitions(separate,0,"yard"),[]);
  const diagonal={...home,rooms:[house,yard,{...high,r:[0,0,8,8],shape:[[0,0],[1,1],[0,1]]}]};assert.deepEqual(stepTransitions(diagonal,0,"yard"),[]);
  // Fresh revalidation invalidates a selected key if the height changes.
  high.up=.9;assert.equal(measuredStep(home,0,"yard",key,3.05,.85,1.2),null);high.up=.6;
  for(const [r,expected,line] of [[[0,0,8,4],[2.625,4,3.475,5.2],"z"],[[4,0,8,8],[2.8,2.625,4,3.475],"x"],[[0,0,4,8],[4,2.625,5.2,3.475],"x"]]){
    const model={rooms:[yard,{...high,r}],items:[],stairs:[],openings:[]},e=stepTransitions(model,0,"yard")[0],
      measured=measuredStep(model,0,"yard",e.key,3.05,.85,1.2);assert.deepEqual(measured.r,expected);
    const actual=groundOf({...model,items:[{id:"steps",kind:"steps",f:0,r:measured.r}]},0).flights[0];assert.equal(actual.high,.6);assert.equal(actual.up,0);assert.equal(actual.line,line);
  }
});

test("on a tablet preview measured staircase between raised garden levels when presets are blocked",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,8,0],kind:"none"},
    {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,0,8,8]},
    {id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.6,r:[0,4,8,8]}],
    items:[2,4,6].map((x,i)=>({id:"pot"+i,kind:"flowerplanter",f:0,r:[x-.15,3.3,x+.15,3.7]})),openings:[],stairs:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await page.mouse.click(...await at(3,1));await ed.locator("[data-e=choose-step]").click();
  const before=(await peek()).plan;assert.equal(await ed.locator("[data-step-choice]").count(),0);
  await ed.locator("summary").filter({hasText:"Place steps precisely"}).click();
  await ed.locator('[data-measured-step="transition"]').selectOption("0");assert.equal(await ed.locator("[data-step-transition-preview]").count(),1);
  const distance=ed.locator('[data-measured-step="distance"]'),width=ed.locator('[data-measured-step="width"]'),depth=ed.locator('[data-measured-step="depth"]');
  await distance.fill("3.05");await width.fill(".85");await depth.fill("1.2");
  await ed.locator("[data-e=preview-measured-step]").click();assert.equal(await ed.locator("[data-step-preview]").count(),1);
  assert.deepEqual((await peek()).plan,before);assert.equal(await ed.locator("[data-e=save]").isDisabled(),true);
  await distance.fill("2");assert.equal(await ed.locator("[data-step-preview]").count(),0);
  await ed.locator("[data-e=place-measured-step]").click();assert.deepEqual((await peek()).plan,before);
  await distance.fill("3.05");await ed.locator("[data-e=preview-measured-step]").click();assert.equal(await ed.locator("[data-step-preview]").count(),1);
  await ed.locator("[data-e=place-measured-step]").click();
  const after=(await peek()).plan,steps=after.items.at(-1);assert.equal(steps.kind,"steps");assert.deepEqual(steps.r,[2.625,2.8,3.475,4]);
  assert.deepEqual(after.rooms,before.rooms);assert.deepEqual(after.items.slice(0,-1),before.items);assert.equal(steps.device,undefined);
  const {groundOf}=await module$("ground"),actual=groundOf(after,0).flights.find(q=>q.id===steps.id);assert.equal(actual.up,0);assert.equal(actual.high,.6);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("reposition measured existing garden staircase on a tablet without losing its handrail",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,8,0],kind:"none"},
    {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,0,8,8]},
    {id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.6,r:[0,4,8,8]}],
    items:[{id:"pot",kind:"flowerplanter",f:0,r:[1.85,3.3,2.15,3.7]},
      {id:"steps",name:"Steps",kind:"steps",f:0,r:[2.625,2.8,3.475,4],rail:"both"}],openings:[],stairs:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await ed.locator("[data-mode=things]").click();await page.mouse.click(...await at(3.05,3.4));
  const before=(await peek()).plan;
  await ed.locator("[data-e=choose-step-edit]").click();await ed.locator("summary").filter({hasText:"Reposition steps precisely"}).click();
  await ed.locator('[data-measured-step="transition"]').selectOption("0");
  const distance=ed.locator('[data-measured-step="distance"]'),width=ed.locator('[data-measured-step="width"]'),depth=ed.locator('[data-measured-step="depth"]');
  await distance.fill("2");await width.fill(".85");await depth.fill("1.2");
  await ed.locator("[data-e=preview-measured-step]").click();assert.equal(await ed.locator("[data-step-preview]").count(),0);
  await ed.locator("[data-e=place-measured-step]").click();assert.deepEqual((await peek()).plan,before);
  await distance.fill("3.05");await ed.locator("[data-e=preview-measured-step]").click();assert.equal(await ed.locator("[data-step-preview]").count(),1); // the existing flight does not block itself
  assert.deepEqual((await peek()).plan,before);
  await distance.fill("5");assert.equal(await ed.locator("[data-step-preview]").count(),0);
  await ed.locator("[data-e=preview-measured-step]").click();assert.equal(await ed.locator("[data-step-preview]").count(),1);
  await ed.locator("[data-e=place-measured-step]").click();
  const after=(await peek()).plan;
  assert.deepEqual(after,{...before,items:[before.items[0],{...before.items[1],r:[4.575,2.8,5.425,4]}]});
  const {groundOf,stepEditSite}=await module$("ground"),actual=groundOf(after,0).flights.find(q=>q.id==="steps");assert.equal(actual.up,0);assert.equal(actual.high,.6);
  assert.equal(stepEditSite(after,0,{...after.items[1]}),null);
  const curved={...after,items:[{...after.items[1],bend:"curved"}]};assert.equal(stepEditSite(curved,0,curved.items[0]),null);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);
  await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

const STAGE27_INDOOR=["clothesairer","uprightpiano"],STAGE27_OUTDOOR=["birdbath","birdtable","hosereel","gardenslide"];
test("six garden and home objects have finite bounded static models under every turn",async()=>{
  const {FURNITURE,blocksOf,isFurniture}=await module$("furniture"),{INDOORS,OUTDOORS,BURNS}=await module$("machines"),{canWork}=await module$("live");
  for(const kind of [...STAGE27_INDOOR,...STAGE27_OUTDOOR]){
    const [name,w,d]=FURNITURE[kind];assert(name);assert(isFurniture({kind}));assert.equal(OUTDOORS.includes(kind),STAGE27_OUTDOOR.includes(kind));
    assert(!INDOORS.includes(kind)&&!BURNS.includes(kind)&&!canWork({kind}),kind);
    for(const [width,depth] of [[w,d],[.1,.1],[6,3],[.1,6],[6,.1]])for(const turn of [0,1,2,3,4,5,6,7]){
      const blocks=blocksOf({kind,r:[0,0,width,depth],turn});
      assert(blocks.length>=6&&blocks.length<=18,kind);
      assert(blocks.every(b=>b.every(Number.isFinite)&&b[0]>=-1e-6&&b[1]>=-1e-6&&b[2]>=-1e-6&&b[3]<=width+1e-6&&b[5]<=depth+1e-6&&b[0]<b[3]&&b[1]<b[4]&&b[2]<b[5]),kind);
      if(turn%2)assert(blocks.every(b=>b.about?.every(Number.isFinite)));
    }
  }
});

for(const [group,kinds,out] of [["indoor",STAGE27_INDOOR,false],["garden bird fittings",STAGE27_OUTDOOR.slice(0,2),true],["garden hose and slide",STAGE27_OUTDOOR.slice(2),true]]){
  test(`on a tablet place rotate resize and reopen the stage27 ${group} decorative objects`,async()=>withPage({width:1024,height:768},async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,12,6],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,6,12,20],kind:"garden",out:1},
      {id:"patio",name:"Garden",f:0,r:[0,9,12,17],kind:"garden",out:1,of:"yard",up:.75,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.6],[.35,.6],[.35,1],[0,1]]}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    const {groundOf,precisePieceSpot}=await module$("ground");
    for(const [i,kind] of kinds.entries()){
      await ed.locator("[data-mode=furniture]").click();await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator("[data-add="+kind+"]").click();
      const current=(await peek()).plan.items.at(-1);assert.equal(current.kind,kind);assert.equal(current.device,undefined);
      assert.equal(await ed.locator("[data-s=device]").count(),0);assert.equal(await ed.locator("[data-s=start]").count(),0);
      await ed.locator("[data-e=twist]").click();
      const rotated=(await peek()).plan.items.at(-1);assert.notEqual(rotated.turn,current.turn);
      const wider=+(rotated.r[2]-rotated.r[0]+.1).toFixed(3),width=ed.locator('[data-v="w"]');await width.fill(String(wider));await width.press("Tab");
      const measured=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await measured.locator("summary").click();
      await ed.locator("[data-piece-room]").selectOption(out?"patio":"home");
      const x=2+i*3,z=2.5;
      await ed.locator("[data-piece-x]").fill(String(x));await ed.locator("[data-piece-z]").fill(String(z));await ed.locator("[data-e=placepiece]").click();
      const now=(await peek()).plan,item=now.items.at(-1),host=now.rooms.find(r=>r.id===(out?"patio":"home"));
      assert(Math.abs(item.r[2]-item.r[0]-wider)<.002);assert.equal(item.turn,rotated.turn);
      assert(Math.abs((item.r[0]+item.r[2])/2-host.r[0]-x)<.002);assert(Math.abs((item.r[1]+item.r[3])/2-host.r[1]-z)<.002);
      const G=out?groundOf(now,0):null;assert.deepEqual(precisePieceSpot(now,host,item,x,z,now.items,G),item.r);
      if(out)assert.equal(G.at(host.r[0]+x,host.r[1]+z),.75);
    }
    const expected=(await peek()).plan;await ed.locator("[data-e=undo]").click();assert.notDeepEqual((await peek()).plan,expected);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,expected);
    await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,expected);
  }));
}

test("six garden and home additions bake lightweight finite geometry at different actual garden heights",async()=>{
  const {FURNITURE}=await module$("furniture"),{buildFloor}=await module$("model"),{linksOf}=await module$("live"),{squeeze}=await module$("plan");
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,18,6],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[0,6,18,20],kind:"garden",out:1},
    {id:"patio",name:"Garden",f:0,r:[0,10,18,16],kind:"garden",out:1,of:"yard",up:.75}],openings:[],items:[],stairs:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  for(const [kinds,z] of [[STAGE27_INDOOR,1],[STAGE27_OUTDOOR.slice(0,2),7],[STAGE27_OUTDOOR.slice(2),11]])for(const [i,kind] of kinds.entries()){
    const [,w,d]=FURNITURE[kind],x=.5+i*3.2;home.items.push({id:kind,kind,f:0,r:[x,z,x+w,z+d],turn:1});
  }
  const placed=squeeze(structuredClone(home));for(const item of placed.items)assert.equal(item.lift,STAGE27_OUTDOOR.slice(2).includes(item.kind)?.75:0);
  const old=buildFloor({...placed,items:[]},0,{}),fresh=buildFloor(placed,0,{}),before=old.mesh.geometry.attributes.position.array,after=fresh.mesh.geometry.attributes.position.array;
  const vertices=(after.length-before.length)/3;assert(vertices>0&&vertices<12000);assert(after.every(Number.isFinite));
  assert.deepEqual(linksOf({states:{},entities:{}},{things:[],lamps:[],climate:[]},placed),[]);
  console.log("Six stage27 objects baked vertices:",vertices);
});

test("measured shorter fence stays inside the selected fresh cardinal or diagonal clear span",async()=>{
  const {edgeFenceChoices,measuredFenceWithin,groundOf,precisePieceSpot}=await module$("ground");
  const low={id:"yard",f:0,out:1,kind:"garden",r:[0,0,8,8]};
  for(const [turn,extra] of [[0,{r:[0,4,8,8]}],[2,{r:[4,0,8,8]}],[1,{r:[0,0,8,8],shape:[[0,0],[1,1],[0,1]]}],[3,{r:[0,0,8,8],shape:[[0,1],[1,0],[1,1]]}]]){
    const high={...low,id:"high",of:"yard",up:.8,...extra},home={rooms:[low,high],items:[],stairs:[],openings:[]},
      span=edgeFenceChoices(home,high,.12).find(q=>q.turn===turn&&q.length>2),fit=measuredFenceWithin(span,1.1,1.8);
    assert(fit,turn);assert.equal(fit.turn,turn);
    const axis=turn<2?0:1;assert(Math.abs(fit.r[axis+2]-fit.r[axis]-1.8)<.0011);
    assert(Math.abs((fit.r[3-axis]-fit.r[1-axis])-.12)<.0011);
    const [x,z]=[(fit.r[0]+fit.r[2])/2,(fit.r[1]+fit.r[3])/2];
    assert.deepEqual(precisePieceSpot(home,high,{id:"f",f:0,r:fit.r,turn},x-high.r[0],z-high.r[1],[],groundOf(home,0)),fit.r);
    assert.equal(measuredFenceWithin(span,.9,1.8),null);assert.equal(measuredFenceWithin(span,span.length-.3,1.8),null);
    assert.equal(measuredFenceWithin(span,1,5),null);assert.equal(measuredFenceWithin(span,1,NaN),null);
    const blocked={...home,items:[{id:"block",f:0,r:fit.r,turn,kind:"metalrail"}]};
    assert(!edgeFenceChoices(blocked,high,.12).some(q=>q.turn===span.turn&&q.r.every((v,i)=>v===span.r[i])));
  }
});

test("on a tablet preview a shorter measured diagonal fence and save exact panel length",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,-3,8,0],kind:"none"},
    {id:"yard",name:"Garden",f:0,out:1,kind:"garden",r:[0,0,8,8]},
    {id:"high",name:"Garden",f:0,out:1,kind:"garden",of:"yard",up:.8,r:[0,0,8,8],shape:[[0,1],[1,0],[1,1]]}],openings:[],items:[],stairs:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  const before=(await peek()).plan;await page.mouse.click(...await at(4,.5));await ed.locator("[data-level-host]").selectOption("high");
  await ed.locator("[data-e=choose-fence]").click();await ed.locator("[data-fence-choice]").selectOption("2");
  await ed.locator("summary").filter({hasText:"Place a shorter fence precisely"}).click();
  const distance=ed.locator('[data-measured-fence="distance"]'),length=ed.locator('[data-measured-fence="length"]');
  await distance.fill(".5");await length.fill("1.8");await ed.locator("[data-e=preview-measured-fence]").click();
  assert.equal(await ed.locator("[data-measured-fence-preview]").count(),0);
  await ed.locator("[data-e=place-measured-fence]").click();assert.deepEqual((await peek()).plan,before);
  await distance.fill("1.1");await ed.locator("[data-e=preview-measured-fence]").click();
  assert.match(await ed.locator("[data-measured-fence-preview]").getAttribute("transform"),/^rotate\(45 /);assert.equal(await ed.locator("[data-e=place-fence]").isDisabled(),true);assert.deepEqual((await peek()).plan,before);
  await length.fill("1.7");assert.equal(await ed.locator("[data-measured-fence-preview]").count(),0);assert.equal(await ed.locator("[data-e=place-fence]").isDisabled(),false);
  await length.fill("1.8");await ed.locator("[data-e=preview-measured-fence]").click();await ed.locator("[data-e=place-measured-fence]").click();
  const after=(await peek()).plan,fence=after.items[0];assert.equal(fence.turn,3);assert.equal(fence.kind,"metalrail");
  assert(Math.abs(fence.r[3]-fence.r[1]-1.8)<.0011);assert.deepEqual(after.rooms,before.rooms);assert.deepEqual(after.openings,before.openings);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("precise furniture can cross a same-room join but not a notch, gap, another room or floor",async()=>{
  const {precisePieceSpot}=await module$("ground"),main={id:"main",f:0,r:[0,0,4,4]},part={id:"part",of:"main",f:0,r:[4,.75,7,3.25]},
    home={rooms:[main,part],items:[]},sofa={id:"s",f:0,r:[0,0,2,1],turn:0};
  assert.deepEqual(precisePieceSpot(home,main,sofa,3.9,2),[2.9,1.5,4.9,2.5]);
  assert.deepEqual(precisePieceSpot(home,part,sofa,.1,1.25),[3.1,1.5,5.1,2.5]);
  const turned={...sofa,turn:1};assert.deepEqual(precisePieceSpot(home,main,turned,4,2),[3,1.5,5,2.5]);
  assert.equal(precisePieceSpot(home,main,turned,4,1.2),null);
  assert.equal(precisePieceSpot({...home,rooms:[main,{...part,of:"other"}]},main,sofa,3.9,2),null);
  assert.equal(precisePieceSpot({...home,rooms:[main,{...part,f:1}]},main,sofa,3.9,2),null);
  assert.equal(precisePieceSpot({...home,rooms:[main,{...part,r:[4.005,1,7,3]}]},main,sofa,3.9,2),null,"a narrow gap is not a join");
  const notched={...home,rooms:[main,{...part,r:[4,1,7,1.9]},{...part,id:"right",r:[4,2.1,7,3]}]};
  assert.equal(precisePieceSpot(notched,main,sofa,3.9,2),null,"all four corners are supported but a notch under the middle is not");
  assert.equal(precisePieceSpot(home,main,sofa,3.9,2,[{id:"chair",f:0,r:[4.3,1.8,5,2.4]}]),null);
  assert.equal(precisePieceSpot({...home,rooms:[main,part,{id:"other",f:0,r:[4.4,1,6,3]}]},main,sofa,3.9,2),null);
});

test("on a tablet position a decorative sofa across a joined room seam and save",async()=>withPage({width:1024,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"main",name:"Living room",f:0,r:[0,0,4,4],kind:"none"},
    {id:"part",name:"Living room",f:0,r:[4,.75,7,3.25],of:"main",kind:"none"}],
    openings:[],stairs:[],places:{},items:[{id:"sofa",kind:"sofa",f:0,r:[.5,1.5,2.5,2.5],turn:1},
      {id:"tv",kind:"tv",f:0,r:[.5,.1,1.9,.5],device:"media_player.salotto"}]};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const at=async(x,z)=>{const b=await ed.locator("svg.board").boundingBox(),n=await peek();return [b.x+n.ox+x*n.s,b.y+n.oy+z*n.s];};
  await ed.locator("[data-mode=furniture]").click();await page.mouse.click(...await at(1.5,2));
  const before=(await peek()).plan,det=ed.locator("details").filter({has:page.locator("[data-piece-room]")});await det.locator("summary").click();
  const place=async(x,z)=>{await ed.locator("[data-piece-x]").fill(x);await ed.locator("[data-piece-z]").fill(z);await ed.locator("[data-e=placepiece]").click();};
  await place("4","1.2");assert.deepEqual((await peek()).plan,before);assert.match(await ed.locator("#e-state").textContent(),/clear space/);
  await place("4","2");const after=(await peek()).plan;assert.deepEqual(after.items[0],{...before.items[0],r:[3,1.5,5,2.5]});
  assert.deepEqual(after.items[1],before.items[1]);assert.deepEqual(after.rooms,before.rooms);assert.deepEqual(after.openings,before.openings);
  await ed.locator("[data-e=undo]").click();assert.deepEqual((await peek()).plan,before);await ed.locator("[data-e=redo]").click();assert.deepEqual((await peek()).plan,after);
  await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);assert.deepEqual((await peek()).plan,after);
}));

test("a phone can add, undo and reopen an object beside the notch in a large garden", async () => withPage({width:390,height:844}, async ({page,open}) => {
  await open(true);
  const plan = {
    floors:[{id:"f0",name:"Ground"}],
    rooms:[
      {id:"yard",name:"Garden",f:0,r:[-20,-20,20,20],kind:"garden",out:1,
        shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.4],[.35,.4],[.35,1],[0,1]]},
      {id:"terrace",name:"Terrace",f:0,r:[-12,-12,-6,-6],kind:"garden",out:1,of:"yard",up:.75},
    ],
    openings:[],items:[],stairs:[],places:{},
  };
  await page.evaluate(plan => {settings.house={plan};card.remove();edit();}, plan);
  const ed = page.locator(".house-editor"), peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  await ed.locator("[data-mode=furniture]").tap();
  await ed.locator("[data-catalogue-query]").fill("birdbath");await ed.locator("[data-add=birdbath]").tap();
  const placed = (await peek()).plan, item = placed.items[0];
  assert.equal(placed.items.length, 1);
  assert.equal(item.kind, "birdbath");
  assert.ok(item.r[3] <= -4 && item.r[3] > -4.25, "the item fits on the nearest side of the notch");
  assert.ok(Math.abs((item.r[0] + item.r[2]) / 2) <= .125, "the item is near the centre of the editor");
  await ed.locator("[data-e=undo]").tap();
  assert.equal((await peek()).plan.items.length, 0);
  await ed.locator("[data-e=redo]").tap();
  assert.deepEqual((await peek()).plan, placed);
  if (process.env.SHOTS) await page.screenshot({path:join(process.env.SHOTS,"house-editor-phone.png")});
  await ed.locator("[data-e=save]").tap();
  await page.waitForFunction(() => window.saved && !document.querySelector(".house-editor"));
  await page.evaluate(() => {edit();});
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan, placed);
}, true));

for (const [device, size] of [["phone", {width:390, height:844}], ["tablet", {width:1024, height:768}], ["desktop", {width:1280, height:820}]]) {
  test(`room navigation works during live refresh on a ${device}`, async () => withPage(size, async ({page, open}) => {
    // Keep the real house renderer; avoid drawing the separate animated orb.
    await page.route("**/sentient-dashboard-holo.js*", (route) => route.abort());
    await open(true);
    await page.evaluate(() => card.shadowRoot.querySelector("[data-house]").click());
    await page.waitForFunction(() => card._house?.showing && card._house.inspect().rooms.length > 0);
    await page.evaluate(() => inHouse("[data-fold]").click());
    await page.waitForFunction(() => !card._house.inspect().shut && inHouse(".tag.room"));
    await page.evaluate(() => inHouse('.tag.room[aria-label="Kitchen"]').click());
    await page.waitForFunction(() => card._house.inspect().focus === "Kitchen" && !inHouse("#open").hidden);
    const activate = (selector) => device === "desktop" ? page.locator(selector).click() : page.locator(selector).tap();
    // Change actual room data while a native press is in progress. Replacing the
    // pressed DOM node before pointerup can lose the click on touch browsers.
    const refreshDuringPress = async (selector, brightness) => {
      await page.evaluate(({selector, brightness}) => {
        const button = inHouse(selector), step = inHouse("[data-step]"), back = inHouse("[data-back]");
        button.addEventListener("pointerdown", () => {
          const hass = card._hass, light = hass.states["light.cucina"], before = inHouse("#open").innerHTML;
          card.hass = {...hass, states:{...hass.states, "light.cucina":{...light, attributes:{...light.attributes, brightness}}}};
          card._house.refresh();
          window.navRefresh = {
            detailsChanged: before !== inHouse("#open").innerHTML,
            stable: step === inHouse("[data-step]") && back === inHouse("[data-back]") && button.isConnected,
          };
        }, {once:true});
        window.navRefresh = null;
      }, {selector, brightness});
      await activate(selector);
      assert.deepEqual(await page.evaluate(() => window.navRefresh), {detailsChanged:true, stable:true});
    };
    await refreshDuringPress("[data-step]", 128);
    await page.waitForFunction(() => card._house.inspect().near && !inHouse("#out-of").hidden, null, {timeout:8000});
    if (device === "desktop") await page.locator("[data-step-back]").press("Enter");
    else await activate("[data-step-back]");
    await page.waitForFunction(() => !card._house.inspect().near && !inHouse("#open").hidden, null, {timeout:8000});
    await refreshDuringPress("[data-back]", 200);
    await page.waitForFunction(() => card._house.inspect().focus === null && inHouse("#open").hidden, null, {timeout:8000});
    assert.deepEqual(await page.evaluate(() => calls), [], "navigation is not a device command");
  }, device !== "desktop"));
}

const NEW_STATIC_KINDS=["sidetable","aquarium","standingmirror","workbench","toolchest","raisedplanter","rabbitrun","dogkennel","sandpit","gardenfountain"];
test("catalogue covers the whole legacy and new inventory, with translated labels and helpful synonyms",async()=>{
  const {CATEGORIES,itemsFor}=await module$("catalogue"),{FURNITURE}=await module$("furniture");
  const {NEW_DECOR}=await module$("decor");
  const structures=[["stairs","Stairs",.9,2],["shed","Shed",1.8,1.4],["round","Simple trampoline",2.4,2.4],["pond","Pond",.9,.9],["box","Box",1,.6],["steps","Steps",1,.75],["pool","Swimming pool",3,2]];
  const args={mode:"things",hasGarden:true,category:"all",query:""};
  const all=itemsFor(structures,args),keys=all.map(r=>r.kind);
  assert.equal(new Set(keys).size,keys.length);
  assert.deepEqual(keys.sort(),Object.keys(FURNITURE).concat(structures.map(r=>r[0])).sort());
  const actual=CATEGORIES.flatMap(row=>row[2]);
  assert.deepEqual(actual.slice().sort(),keys.sort(),"categories classify every known piece exactly once");
  assert.deepEqual(NEW_DECOR,NEW_STATIC_KINDS);
  const pageWords=JSON.parse(await fs.readFile(join(root,"i18n/en.json"),"utf8"));
  const houseWords=JSON.parse(await fs.readFile(join(root,"i18n/house/en.json"),"utf8"));
  for(const name of [...all.map(r=>r.name),...CATEGORIES.map(r=>r[1])])assert(pageWords.includes(name)||houseWords.includes(name),name);
  assert(itemsFor(structures,{...args,query:"fish tank",category:"outside"}).some(r=>r.kind==="aquarium"));
  assert(itemsFor(structures,{...args,query:"rabbit pen"}).some(r=>r.kind==="rabbitrun"));
  assert(itemsFor(structures,{...args,query:"wózek",translate:text=>text==="Tool chest"?"Wózek narzędziowy":text}).some(r=>r.kind==="toolchest"));
  assert.equal(itemsFor(structures,{...args,query:"notavalidobject"}).length,0);
  assert(!itemsFor(structures,{...args,hasGarden:false}).some(r=>["steps","pool"].includes(r.kind)));
  assert(itemsFor(structures,{...args,query:"swimming pool"}).some(r=>r.kind==="pool"));
});

test("ten new things have distinct finite geometry, no device binding, and render at garden levels",async()=>{
  const {FURNITURE,blocksOf}=await module$("furniture"),{OUTDOORS,INDOORS,BURNS}=await module$("machines"),{canWork,linksOf}=await module$("live");
  const {squeeze}=await module$("plan"),{buildFloor}=await module$("model");
  const unique=new Set(),home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",r:[0,0,20,6],f:0,kind:"none"},
    {id:"yard",name:"Garden",r:[0,6,20,20],f:0,kind:"garden",out:1},{id:"patio",name:"Garden",r:[0,10,20,16],f:0,kind:"garden",out:1,of:"yard",up:.75}],
    openings:[],items:[],stairs:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  for(const [i,kind] of NEW_STATIC_KINDS.entries()){
    assert.equal(OUTDOORS.includes(kind),i>=5);assert(!INDOORS.includes(kind)&&!BURNS.includes(kind)&&!canWork({kind}),kind);
    const [,w,d]=FURNITURE[kind];
    for(const [width,depth] of [[w,d],[.1,.1],[6,3],[.1,6],[6,.1]])for(const turn of [0,1,2,3,4,5,6,7]){
      const blocks=blocksOf({kind,r:[0,0,width,depth],turn});
      assert(blocks.length>=5&&blocks.length<=65,kind);
      assert(blocks.every(b=>b.every(Number.isFinite)&&b[0]>=-1e-6&&b[1]>=-1e-6&&b[2]>=-1e-6&&b[3]<=width+1e-6&&b[5]<=depth+1e-6&&b[0]<b[3]&&b[1]<b[4]&&b[2]<b[5]),kind);
      if(turn%2)assert(blocks.every(b=>b.about?.every(Number.isFinite)),kind);
    }
    unique.add(JSON.stringify(FURNITURE[kind][3](1,1)));
    const x=.5+(i%5)*3.4,z=i<5?1:11;
    home.items.push({id:kind,kind,f:0,r:[x,z,x+w,z+d],turn:1});
  }
  assert.equal(unique.size,NEW_STATIC_KINDS.length);
  const placed=squeeze(structuredClone(home));for(const [i,item] of placed.items.entries())assert.equal(item.lift,i>=5?.75:0,item.kind);
  const a=buildFloor({...placed,items:[]},0,{}).mesh.geometry.attributes.position.array,b=buildFloor(placed,0,{}).mesh.geometry.attributes.position.array;
  assert(b.every(Number.isFinite));assert((b.length-a.length)/3>500&&(b.length-a.length)/3<30000,"bounded static geometry");
  assert.deepEqual(linksOf({states:{},entities:{}},{things:[],lamps:[],climate:[]},placed),[]);
});

for(const [device,size,touch,lang] of [["desktop",{width:1280,height:820},false,"en"],["tablet",{width:1024,height:768},true,"en"],["phone",{width:390,height:844},true,"pl"]]){
  test(`searchable Things catalogue on ${device}: search, add, back, undo, save and reopen`,async()=>withPage(size,async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"Living room",f:0,r:[0,0,12,6],kind:"none"},{id:"yard",name:"Garden",f:0,r:[0,6,12,20],kind:"garden",out:1},
      {id:"patio",name:"Terrace",f:0,r:[0,10,12,17],kind:"garden",out:1,of:"yard",up:.75,shape:[[0,0],[1,0],[1,1],[.65,1],[.65,.6],[.35,.6],[.35,1],[0,1]]}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate(([plan,lang])=>{settings.house={plan};card._hass.language=lang;card._hass.locale={...card._hass.locale,language:lang};card.remove();edit();},[plan,lang]);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
    const click=loc=>touch?loc.tap():loc.click();
    await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    await click(ed.locator("[data-mode=things]"));
    assert.equal(await ed.locator("[data-catalogue-category]").inputValue(),"structures");
    assert(await ed.locator("[data-add=stairs]").isVisible());
    assert.equal(await ed.locator("[data-add=aquarium]").count(),0);
    assert((await ed.locator("[data-add]").count())<20);
    const search=ed.locator("[data-catalogue-query]");
    if(lang==="pl")await page.waitForFunction(()=>document.querySelector(".house-editor").shadowRoot.querySelector("[data-catalogue-category]").selectedOptions[0].textContent==="Konstrukcje i granice");
    await search.fill(lang==="pl"?"fontanna":"water feature");
    assert.equal(await ed.locator("[data-catalogue-category]").inputValue(),"all");
    assert.equal(await ed.locator("[data-add=gardenfountain]").count(),1);
    await click(ed.locator("[data-e=catalogue-clear]"));
    assert.equal(await search.inputValue(),"");assert.equal(await ed.locator("[data-catalogue-category]").inputValue(),"structures");
    await search.fill("zzzzzz");assert.equal(await ed.locator("[data-add]").count(),0);
    await search.press("Escape");assert.equal(await search.inputValue(),"");assert.equal(await ed.count(),1);
    await search.fill("fish tank");
    const before=await peek(),target=ed.locator("[data-add=aquarium]");
    assert.equal(await target.count(),1);
    assert((await target.boundingBox()).height>=44);
    await click(target);
    const interior=(await peek()).plan.items.at(-1);assert.equal(interior.kind,"aquarium");assert.equal(interior.device,undefined);assert(interior.r[1]<6);
    await click(ed.locator("[data-e=catalogue-back]"));
    assert.equal(await ed.locator("[data-mode=things]").getAttribute("aria-pressed"),"true");assert.equal(await search.inputValue(),"fish tank");
    await search.fill("rabbit pen");
    await click(ed.locator("[data-add=rabbitrun]"));
    const placed=(await peek()).plan,run=placed.items.at(-1),{groundOf,precisePieceSpot}=await module$("ground"),G=groundOf(placed,0);
    assert.equal(run.kind,"rabbitrun");assert.equal(run.device,undefined);const cx=(run.r[0]+run.r[2])/2,cz=(run.r[1]+run.r[3])/2,host=G.owner(cx,cz)?.room;
    assert(host?.out);assert.deepEqual(precisePieceSpot(placed,host,run,cx-host.r[0],cz-host.r[1],placed.items,G),run.r);
    assert((await peek()).undo>before.undo);
    await click(ed.locator("[data-e=undo]"));assert.equal((await peek()).plan.items.length,1);
    await click(ed.locator("[data-e=redo]"));assert.deepEqual((await peek()).plan,placed);
    if(process.env.SENTIENT_CATALOGUE_PLAN&&device==="desktop")await fs.writeFile(process.env.SENTIENT_CATALOGUE_PLAN,JSON.stringify(placed));
    await click(ed.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    assert.deepEqual((await peek()).plan,placed);
    if(process.env.SHOTS)await page.screenshot({path:join(process.env.SHOTS,`house-catalogue-${device}.png`)});
  },touch));
}

test("all ten new decorative items can be placed from Things on a tablet, and outside pieces never fall into a room",async()=>withPage({width:900,height:768},async({page,open})=>{
  await open(true);
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,0,20,6],kind:"none"},{id:"yard",name:"Garden",f:0,r:[0,6,20,20],kind:"garden",out:1},{id:"patio",name:"Terrace",f:0,r:[0,9,20,17],kind:"garden",out:1,of:"yard",up:.5}],openings:[],items:[],stairs:[],places:{}};
  await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  const {groundOf,precisePieceSpot}=await module$("ground");
  for(const [i,kind] of NEW_STATIC_KINDS.entries()){
    await ed.locator("[data-mode=things]").tap();await ed.locator("[data-catalogue-query]").fill(kind);await ed.locator(`[data-add=${kind}]`).tap();
    const p=(await peek()).plan,item=p.items.at(-1);
    assert.equal(item.kind,kind);assert.equal(item.device,undefined);
    assert.equal(await ed.locator("[data-s=device]").count(),0);
    const x=(item.r[0]+item.r[2])/2,z=(item.r[1]+item.r[3])/2,G=groundOf(p,0);
    const host=i<5?p.rooms[0]:G.owner(x,z)?.room;
    assert(host&&!!host.out===(i>=5),kind);
    assert.deepEqual(precisePieceSpot(p,host,item,x-host.r[0],z-host.r[1],p.items,i>=5?G:null),item.r,kind);
    const paintable=kind!=="gardenfountain";
    assert.equal(await ed.locator("[data-item-tint]").count(),paintable?1:0,kind);
    if(paintable){
      await ed.locator("[data-item-tint]").evaluate(input=>{input.value="#994433";input.dispatchEvent(new Event("change",{bubbles:true}));});
      const painted=(await peek()).plan.items.at(-1);
      assert.equal(painted.colour,"#994433",kind);
      assert.deepEqual(painted.r,item.r,kind);
    }
  }
  const saved=(await peek()).plan;
  assert.equal(saved.items.length,10);
  if(process.env.SENTIENT_CATALOGUE_PLAN)await fs.writeFile(process.env.SENTIENT_CATALOGUE_PLAN.replace(".json","-all.json"),JSON.stringify(saved));
  await ed.locator("[data-e=save]").tap();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  assert.deepEqual((await peek()).plan,saved);
  // Remove garden from the synthetic setup and make sure a garden item is not
  // silently placed in the house even when no valid ground exists.
  await ed.locator("[data-e=leave]").tap();await page.waitForFunction(()=>!document.querySelector(".house-editor"));
  await page.evaluate(plan=>{plan.rooms=plan.rooms.filter(r=>!r.out);settings.house={plan};edit();},plan);
  await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
  await ed.locator("[data-mode=things]").tap();await ed.locator("[data-catalogue-query]").fill("rabbitrun");await ed.locator("[data-add=rabbitrun]").tap();
  assert.equal((await peek()).plan.items.length,0);assert.match((await peek()).state,/clear space/);assert(await ed.locator("[data-e=save]").isDisabled());
},true));


test("outdoor paint changes only the intended baked surface materials, not geometry or lighting",async()=>{
  const {buildFloor,shellOf}=await module$("model"),{squeeze}=await module$("plan");
  const home={floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"house",name:"House",f:0,r:[0,0,4,3],kind:"none"},
      {id:"wing",name:"Wing",f:0,r:[4,0,6,3],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,3,6,8],kind:"garden",out:1},
      {id:"lower",name:"Garden",f:0,r:[0,5,5,8],kind:"garden",out:1,of:"yard",up:-.5,shape:[[0,0],[1,0],[.8,1],[0,1]]}],
    openings:[],stairs:[],items:[{id:"fence",kind:"woodfence",f:0,r:[1,6,3,6.14]}],lamps:[],things:[],cameras:[],contacts:[],places:{},
    outside:{walls:{is:"bricks",colour:"#a8553c"},roof:{colour:"#334455"}}};
  const changed=structuredClone(home);
  changed.rooms[0].exterior={N:"#ee2211",E:"#eeeeee"}; // the shared E wall is not exterior
  changed.rooms[2].ground_colour="#227722";
  changed.rooms[3].ground_colour="#887744";
  changed.items[0].colour="#554477";
  changed.outside.roof_sides={N:"#1166cc"};
  const a=squeeze(structuredClone(home)),b=squeeze(changed),f1=buildFloor(a,0,{}),f2=buildFloor(b,0,{});
  const g1=f1.mesh.geometry,g2=f2.mesh.geometry;
  for(const attr of ["position","normal","aA","ao","sun","l0","l1","l2"])assert.deepEqual(g1.attributes[attr].array,g2.attributes[attr].array,attr);
  assert.deepEqual(g1.index.array,g2.index.array);
  const C=g2.attributes.aC.array,A=g2.attributes.aA.array,P=g2.attributes.position.array;
  let upper=0,lower=0,fence=0;
  for(let i=0;i<P.length/3;i++)if(C[i*4+3]>.5){
    if(A[i*4+1]===3&&P[i*3+1]>-.1)upper++;
    if(A[i*4+1]===3&&P[i*3+1]<-.1)lower++;
    if(A[i*4+1]<=0&&P[i*3+2]>=b.items[0].r[1]-.2&&P[i*3+2]<=b.items[0].r[3]+.2)fence++;
  }
  assert(upper&&lower&&fence,"grass, lower section and fence receive actual tint attributes");
  const s1=shellOf(a,0,{},f1),s2=shellOf(b,0,{},f2),x=s1.mesh.geometry,y=s2.mesh.geometry;
  for(const attr of ["position","normal","aK"])assert.deepEqual(x.attributes[attr].array,y.attributes[attr].array,attr);
  assert.deepEqual(x.index.array,y.index.array);
  assert(x.attributes.aPaint.array.every(v=>v===0));
  const paint=y.attributes.aPaint.array,K=y.attributes.aK.array,N=y.attributes.normal.array,points=y.attributes.position.array;
  let front=0,roof=0;
  for(let i=0;i<K.length/2;i++)if(paint[i*4+3]>.5){
    if(K[i*2]===0){front++;assert.equal(N[i*3+2],-1);assert(points[i*3]<b.rooms[0].r[2]+.2);}
    else{roof++;assert.equal(K[i*2],2);assert(N[i*3+2]<0);}
  }
  assert(front&&roof,"only the selected exterior run and front roof slope receive their own colours");
});

test("exterior paint stays open when a change redraws before the native toggle event",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  await openLayout({floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"house",name:"House",f:0,r:[0,0,4,3],kind:"none"}],
    openings:[],stairs:[],items:[],places:{}});
  const ed=page.locator(".house-editor");
  // A native details toggle notification is deferred to a later browser task.
  // Open the actual disclosure and change its control before that notification,
  // as can happen when the browser is busy rendering or localising the editor.
  const state=await ed.evaluate(editor=>{
    const root=editor.shadowRoot,details=root.querySelector("details.paint");
    let notified=false;
    details.addEventListener("toggle",()=>{notified=true;});
    details.querySelector("summary").click();
    const walls=details.querySelector("select[data-coat=walls]");
    walls.value="bricks";
    walls.dispatchEvent(new Event("change",{bubbles:true}));
    return {notified, open:root.querySelector("details.paint").open,
      walls:root.querySelector("select[data-coat=walls]").value};
  });
  assert.deepEqual(state,{notified:false,open:true,walls:"bricks"});
  await ed.locator("input[data-coat=roof]").check();
  assert.equal(await ed.locator("details.paint").evaluate(d=>d.open),true);
  await ed.locator("details.paint summary").tap();
  assert.equal(await ed.locator("details.paint").evaluate(d=>d.open),false);
  await ed.locator("details.paint summary").tap();
  assert.equal(await ed.locator("details.paint").evaluate(d=>d.open),true);
},true));

test("on a touch tablet paint and reopen exterior walls, roof slopes, irregular garden levels and a fence",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan={floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"house",name:"House",f:0,r:[0,0,4,3],kind:"none"},
      {id:"wing",name:"Wing",f:0,r:[4,0,6,3],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,3,6,8],kind:"garden",out:1},
      {id:"lower",name:"Garden",f:0,r:[0,5,5,8],kind:"garden",out:1,of:"yard",up:-.5,shape:[[0,0],[1,0],[.8,1],[0,1]]}],
    openings:[],stairs:[],items:[{id:"fence",kind:"woodfence",f:0,r:[1,6,3,6.14]}],places:{}};
  await openLayout(plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const tap=async(x,z)=>{const {s,ox,oy}=await peek(),box=await ed.locator("svg.board").boundingBox();await page.touchscreen.tap(box.x+ox+x*s,box.y+oy+z*s);};
  const colour=async(selector,value)=>ed.locator(selector).evaluate((input,value)=>{input.value=value;input.dispatchEvent(new Event("change",{bubbles:true}));},value);
  await ed.locator("details.paint summary").click();
  await ed.locator("select[data-coat=walls]").selectOption("bricks");
  await ed.locator("[data-coat=roof]").check();
  await colour("[data-brush=roof]","#334455");
  await colour('[data-roof-tint="N"]',"#1166cc");
  await colour('[data-roof-tint="S"]',"#995533");
  await ed.locator('[data-reset-roof="S"]').click();
  assert.deepEqual((await peek()).plan.outside.roof_sides,{N:"#1166cc"});
  await tap(2,1.5);
  assert.equal((await peek()).sel.id,"house");
  assert.equal(await ed.locator('[data-exterior-wall="E"]').count(),0,"shared interior wall cannot be painted from the exterior controls");
  await colour('[data-exterior-wall="N"]',"#aa3322");
  await colour('[data-exterior-wall="W"]',"#667788");
  await ed.locator('[data-reset-wall="W"]').click();
  assert.deepEqual((await peek()).plan.rooms[0].exterior,{N:"#aa3322"});
  assert.equal(await ed.locator('[data-exterior-preview="house-N"]').getAttribute("stroke"),"#aa3322");
  await tap(3,4);
  assert.equal((await peek()).sel.id,"yard");
  await colour("[data-ground-tint]","#336633");
  await tap(3.5,6.8);
  assert.equal((await peek()).sel.id,"lower");
  await colour("[data-ground-tint]","#886644");
  await ed.locator("[data-reset-ground]").click();
  assert.equal((await peek()).plan.rooms[3].ground_colour,undefined);
  await ed.locator("[data-e=undo]").click();
  assert.equal((await peek()).plan.rooms[3].ground_colour,"#886644");
  assert.equal(await ed.locator('[data-ground-preview="lower"]').getAttribute("fill"),"#886644");
  await ed.locator("[data-mode=furniture]").click();
  await tap(2,6.07);
  assert.equal((await peek()).sel.id,"fence");
  await colour("[data-item-tint]","#554477");
  assert.equal(await ed.locator('[data-item-preview="fence"]').getAttribute("fill"),"#554477");
  await ed.locator("[data-reset-item]").click();
  assert.equal((await peek()).plan.items[0].colour,undefined);
  await ed.locator("[data-e=undo]").click();
  assert.equal((await peek()).plan.items[0].colour,"#554477");
  const expected=(await peek()).plan;
  assert.deepEqual(expected.rooms.map(r=>r.r),plan.rooms.map(r=>r.r));
  assert.deepEqual(expected.items[0].r,plan.items[0].r);
  assert.equal(await page.evaluate(()=>window.saved),null,"nothing sent until Save");
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  const saved=await page.evaluate(()=>window.saved.plan);
  assert.deepEqual(saved,expected);
  await openLayout(saved);
  assert.deepEqual((await peek()).plan,expected);
  await tap(2,1.5);
  assert.equal(await ed.locator('[data-exterior-wall="N"]').inputValue(),"#aa3322");
},true));

test("the actual WebGL shaders visibly recolour the selected shell and outdoor model",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan={floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"house",name:"House",f:0,r:[0,0,4,3],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,3,4,8],kind:"garden",out:1}],
    openings:[],stairs:[],items:[{id:"fence",kind:"woodfence",f:0,r:[1,6,3,6.14]}],places:{}};
  await openLayout(plan);
  const result=await page.evaluate(async plan=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js");
    const {buildFloor,shellOf,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
    const {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
    renderer.setSize(320,240,false);
    const gl=renderer.getContext(),cam=new T.OrthographicCamera(-6,6,4.5,-4.5,.1,100);
    const render=(painted,which)=>{
      const data=structuredClone(plan);
      if(painted){
        data.rooms[0].exterior={N:"#ff8844",W:"#ddaa55"};
        data.rooms[1].ground_colour="#ddaa44";
        data.items[0].colour="#cc3377";
        data.outside={roof_sides:{N:"#7799dd"}};
      }
      const home=squeeze({...data,lamps:[],things:[],cameras:[],contacts:[]});
      const uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},
        uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
      const F=buildFloor(home,0,uni),scene=new T.Scene();
      let shell;
      if(which==="shell"){
        cam.position.set(-5,8,-11);cam.lookAt(0,1,0);
        shell=shellOf(home,0,uni,F);
        shell.u.uCut.value=5;
        scene.add(shell.mesh);
      }else{
        cam.position.set(3,10,8);cam.lookAt(0,0,2);
        // Real sunlight visibility is baked before any coloured outdoor surface
        // can be lit. Use exactly the same overhead sun for both renders.
        F.shine([0,1,0],Infinity);
        F.u.uSun.value.set(.7,.7,.7);
        scene.add(F.mesh);
      }
      renderer.render(scene,cam);
      const pixels=new Uint8Array(320*240*4);
      gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      for(const mesh of [F.mesh,shell?.mesh].filter(Boolean)){mesh.geometry.dispose();mesh.material.dispose();}
      return pixels;
    };
    const diff=(a,b)=>{let n=0;for(let i=0;i<a.length;i+=4)if(Math.abs(a[i]-b[i])+Math.abs(a[i+1]-b[i+1])+Math.abs(a[i+2]-b[i+2])>10)n++;return n;};
    const shell=diff(render(false,"shell"),render(true,"shell")),garden=diff(render(false,"ground"),render(true,"ground"));
    renderer.dispose();
    return {shell,garden};
  },plan);
  assert(result.shell>100&&result.garden>100,JSON.stringify(result));
  console.log("actual changed pixels",result);
}));

for (const [device,size] of [["tablet",{width:1024,height:768}],["phone",{width:390,height:844}]]) test(`room words are sent with the visible button on ${device} touch`, async () => withPage(size, async ({page,open}) => {
  page.setDefaultTimeout(90_000);
  await open(true);
  await busy(page,[],false);
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.evaluate(() => inHouse('[data-look][aria-label="Living room"]').click());
  const input=page.locator('[name=say]');
  await input.waitFor();
  await input.fill("Tea is ready");
  const sendButton=page.locator('[data-say] button');
  await sendButton.tap();
  await page.waitForFunction(()=>sent.some(x=>x.type==="sentient/house/say"));
  assert.deepEqual(await page.evaluate(()=>sent.splice(0)), [{type:"sentient/house/say",area:"salotto",text:"Tea is ready"}]);
  await page.waitForFunction(() => inHouse("#voice").textContent.includes("Playback wasn't verified."));
  await page.evaluate(() => { speechReply = new Promise(resolve => {window.finishSpeech = resolve;}); });
  await input.fill("Second message");
  await sendButton.tap();
  await page.waitForFunction(() => inHouse('[data-say] button').disabled);
  await page.evaluate(() => { const input=inHouse('[name=say]'); input.value="Duplicate"; input.form.requestSubmit(); });
  assert.equal(await page.evaluate(()=>sent.length),1);
  await page.evaluate(() => finishSpeech({spoken:false,reason:"delivery_failed",speakers:[]}));
  await page.waitForFunction(() => inHouse("#voice").textContent.includes("Speaker delivery wasn't confirmed."));
  assert.deepEqual(await page.evaluate(()=>sent.splice(0)), [{type:"sentient/house/say",area:"salotto",text:"Second message"}]);
},true));
// Some dashboards put the card inside a button-card, whose own handler cancels every click and finger lift that
// reaches it. A cancelled click never submits a form, so neither Enter nor the button did anything.
test("the room box sends with Enter and with a tap inside a card that cancels presses", async () => withPage({width:1024,height:768}, async ({page,open}) => {
  page.setDefaultTimeout(90_000);
  await open(true);
  await busy(page,[],false);
  await page.evaluate(() => {
    const host = document.createElement("div");
    for (const type of ["click", "touchend"]) host.addEventListener(type, (event) => event.cancelable && event.preventDefault());
    card.before(host);
    host.append(card);
  });
  await page.waitForFunction(() => card._profile);
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.evaluate(() => inHouse('[data-look][aria-label="Living room"]').click());
  const input = page.locator("[name=say]");
  await input.waitFor();
  await input.tap();
  await page.keyboard.type("Sent with Enter");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => sent.some((msg) => msg.type === "sentient/house/say"), null, {timeout:10_000});
  await page.waitForFunction(() => !inHouse("[data-say] button").disabled && !card._house.el.shadowRoot.querySelector("#app.writing"));
  await input.tap();
  await page.keyboard.type("Sent with the button");
  await page.locator("[data-say] button").tap();
  await page.waitForFunction(() => sent.length === 2, null, {timeout:10_000});
  assert.deepEqual(await page.evaluate(() => sent.splice(0).map((msg) => msg.text)), ["Sent with Enter", "Sent with the button"]);
}, true));

for (const [device,size,keyboard] of [["tablet",{width:1280,height:800},{width:1280,height:420}],["phone",{width:390,height:844},{width:390,height:500}],["tablet whose keyboard only covers it",{width:1280,height:800},null]])
test(`an empty room box keeps the keyboard and stays in sight on a ${device}`, async () => withPage(size, async ({page,open}) => {
  page.setDefaultTimeout(90_000);
  await open(true);
  await busy(page,[],false);
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.evaluate(() => inHouse('[data-look][aria-label="Living room"]').click());
  const input = page.locator("[name=say]");
  await input.waitFor();
  await input.tap();
  await page.evaluate(() => { window.box = inHouse("[name=say]"); });
  if (keyboard) await page.setViewportSize(keyboard);
  await page.evaluate(() => put("light.salotto", card._hass.states["light.salotto"].state === "on" ? "off" : "on"));
  await page.waitForTimeout(500);
  // still the same box, still being written in, at the top of the screen with nothing over it
  assert.deepEqual(await page.evaluate(() => {
    const root = card._house.el.shadowRoot, box = inHouse("[name=say]"), r = box.getBoundingClientRect();
    return [box === window.box, root.activeElement === box, r.bottom < innerHeight * .4, root.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === box,
      inHouse("#open h2").getBoundingClientRect().height > 0];
  }), [true, true, true, true, true]);
  await page.keyboard.type("Tea is ready");
  await page.locator("[data-say] button").tap();
  await page.waitForFunction(() => sent.some((msg) => msg.type === "sentient/house/say"));
  assert.deepEqual(await page.evaluate(() => sent.splice(0)), [{type:"sentient/house/say", area:"salotto", text:"Tea is ready"}]);
  await page.waitForFunction(() => !card._house.el.shadowRoot.querySelector("#app.writing"));
}, true));

for(const [name,size,touch] of [["desktop",{width:1400,height:900},false],["touch",{width:900,height:1000},true]])
test("closed exterior joins the storeys without a gap on "+name,async()=>withPage(size,async({page,openLayout})=>{
  const plan={floors:[{id:"f0",name:"Ground"},{id:"f1",name:"Upper"}],
    rooms:[{id:"ground",name:"Ground",f:0,r:[0,0,6,4],kind:"none"},
      {id:"left",name:"Upper left",f:1,r:[0,0,3,4],kind:"none",exterior:{N:"#aaaaaa",W:"#aaaaaa"}},
      {id:"right",name:"Upper right",f:1,r:[3,1,6,4],kind:"none",exterior:{N:"#bbbbbb"}},
      {id:"yard",name:"Yard",f:0,r:[0,4,6,7],kind:"garden",out:1,up:-.4}],
    openings:[{id:"door",room:"ground",side:"N",at:.7,w:1,door:1}],
    stairs:[],items:[],places:{},outside:{walls:{is:"paint",colour:"#aaaaaa"}}};
  await openLayout(plan);
  const result=await page.evaluate(async plan=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js");
    const {buildFloor,shellOf,NO_PICTURE,H,STOREY}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
    const {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const home=squeeze({...plan,lamps:[],things:[],cameras:[],contacts:[]});
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
    renderer.setSize(400,320,false);
    const uni={uRes:{value:new T.Vector2(400,320)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},
      uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
    const scene=new T.Scene(),cam=new T.OrthographicCamera(-5,5,4,-4,.1,100);
    const floors=home.floors.map((_,i)=>{const F=buildFloor(home,i,uni),S=shellOf(home,i,uni,F);
      S.mesh.position.y=i*STOREY;S.u.uCut.value=10;scene.add(S.mesh);return {...S,F};});
    const [a,b,c,d]=home.rooms[0].r, x=(a+c)/2;
    cam.position.set(x,3,b-15);cam.lookAt(x,3,d);
    renderer.render(scene,cam);
    const gl=renderer.getContext(),read=(x,y,z)=>{const p=new T.Vector3(x,y,z).project(cam),px=new Uint8Array(4);
      gl.readPixels(Math.floor((p.x+1)*200),Math.floor((p.y+1)*160),1,1,gl.RGBA,gl.UNSIGNED_BYTE,px);return [...px.slice(0,3)];};
    const gap=read(a+1,(H+STOREY)/2,b), wall=read(a+1,H-.4,b),
      recessed=read(a+4,(H+STOREY)/2,b+1);
    const upper=floors[1].mesh.geometry.attributes.position.array, A=floors[1].mesh.geometry.attributes.aK.array;
    let foot=Infinity;for(let i=0;i<A.length/2;i++)if(A[i*2]===0)foot=Math.min(foot,upper[i*3+1]);
    // Render the same shell lines and floor base as the actual dashboard.
    for(const [i,S] of floors.entries()){
      S.F.group.position.y=i*STOREY;
      S.lines.position.y=i*STOREY;S.u.uLine.value=1;S.F.u.uShell.value=1;
      scene.add(S.F.group,S.lines);
    }
    renderer.render(scene,cam);
    const seam=Array.from({length:17},(_,i)=>read(a+1,H-.2+i*.025,b-.13));
    const shot=renderer.domElement.toDataURL("image/png");
    const ledge=read(a+4,H,b-.13);
    for(const S of floors)scene.remove(S.F.group,S.lines);
    // The same shell is hidden by the real cutaway rendering path once floors are open.
    floors[1].mesh.visible=false;floors[0].mesh.visible=false;renderer.render(scene,cam);
    const open=read(a+1,(H+STOREY)/2,b);
    renderer.dispose();return {gap,wall,recessed,foot,open,shot,seam,ledge,H,STOREY};
  },plan);
  if(process.env.SHOTS)await fs.writeFile(join(process.env.SHOTS,"storey-"+name+".png"),Buffer.from(result.shot.split(",")[1],"base64"));
  assert(result.wall.some(v=>v>30),"sample the actual painted wall");
  assert(result.gap.some(v=>v>30),JSON.stringify(result.gap));
  assert(result.recessed.some(v=>v>30),"stepped-back upper floor also closes the slab gap");
  assert(result.seam.every(([r,g,b])=>Math.max(g,b)-r<24&&r>30),JSON.stringify(result.seam));
  assert(Math.max(...result.seam.map(p=>p[0]))-Math.min(...result.seam.map(p=>p[0]))<22,"continuous wall shading");
  assert(result.ledge[1]-result.ledge[0]>30,"a real stepped ledge retains its outline");
  assert(Math.abs(result.foot-(result.H-result.STOREY))<1e-5,"upper shell fills exactly the storey separation");
  assert.deepEqual(result.open,[0,0,0],"hidden shell leaves the intentional open floor view clear");
},touch));

test("room announcement survives a live room redraw between pressing and releasing Send", async () => withPage({width:1024,height:768}, async ({page,open}) => {
  page.setDefaultTimeout(90_000);
  await open(true);
  await busy(page,[],false);
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.evaluate(() => inHouse('[data-look][aria-label="Living room"]').click());
  const input=page.locator('[name=say]'),button=page.locator('[data-say] button');
  await input.fill("Tea is ready");
  await button.scrollIntoViewIfNeeded();
  const bounds=await button.boundingBox();
  await page.mouse.move(bounds.x+bounds.width/2,bounds.y+bounds.height/2);
  await page.mouse.down();
  await page.evaluate(() => {
    window.pressedSend=inHouse('[data-say] button');
    put("media_player.lounge","playing");
  });
  await page.waitForTimeout(500);
  assert.equal(await page.evaluate(()=>pressedSend.isConnected),true,"must not replace a pressed Send button");
  await page.mouse.up();
  await page.waitForFunction(()=>sent.some(x=>x.type==="sentient/house/say"));
  assert.deepEqual(await page.evaluate(()=>sent.splice(0)),[{type:"sentient/house/say",area:"salotto",text:"Tea is ready"}]);
}));

test("a speaker with an empty or idle queue opens details, active media still pauses or resumes", async () => {
  const {tapOf,speakerTap} = await module$("live");
  const link={id:"media_player.kitchen_speaker",kind:"speaker"}, can={supported_features:7796287};
  assert.equal(tapOf(link,"idle",can,false),"info");
  assert.equal(tapOf(link,"on",can,false),"info");
  assert.equal(tapOf(link,"playing",can,true),"pause");
  assert.equal(tapOf(link,"paused",can,false),"play");
  assert.equal(speakerTap("paused",{supported_features:1}),"info");
  assert.equal(speakerTap("unavailable",can),"info");
});

test("granite floor is editable, stays saved and shows real speckled stone rather than flat paint", async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan={floors:[{id:"f",name:"Ground"}],rooms:[{id:"room",name:"Kitchen",f:0,r:[0,0,4,3],kind:"none"}],openings:[],stairs:[],items:[],places:{}};
  await openLayout(plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const {s,ox,oy}=await peek(),box=await ed.locator("svg.board").boundingBox();
  await page.touchscreen.tap(box.x+ox+2*s,box.y+oy+1.5*s);
  await ed.locator("details.looks summary").tap();
  await ed.locator('select[data-cover="floor"]').selectOption("granite");
  await ed.locator('[data-paint="floor"]').evaluate(el=>{el.value="#303234";el.dispatchEvent(new Event("change",{bubbles:true}));});
  const selected=(await peek()).plan;
  assert.deepEqual(selected.rooms[0].floor,{is:"granite",colour:"#303234"});
  assert.deepEqual(selected.rooms[0].r,plan.rooms[0].r);
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  assert.deepEqual(await page.evaluate(()=>window.saved.plan.rooms[0].floor),selected.rooms[0].floor);
  await openLayout(selected);
  assert.deepEqual((await peek()).plan.rooms[0].floor,selected.rooms[0].floor);
  const diff=await page.evaluate(async p=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js");
    const {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
    const {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
    renderer.setSize(240,240,false);
    const cam=new T.OrthographicCamera(-2,2,2,-2,.1,100);
    cam.position.set(0,10,0);cam.up.set(0,0,-1);cam.lookAt(0,0,0);
    const uni={uRes:{value:new T.Vector2(240,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
    const render=(is)=>{
      const q=structuredClone(p);q.rooms[0].floor.is=is;
      const home=squeeze({...q,lamps:[{id:"light.sample",room:"room",p:[.5,.5],y:2.2}],things:[],cameras:[],contacts:[]});
      const F=buildFloor(home,0,uni),scene=new T.Scene();
      for(let i=0;i<F.count;i++)F.bake(i);F.done();F.u.uL.value[0].set(1,1,1);scene.add(F.mesh);
      renderer.render(scene,cam);
      const pixels=new Uint8Array(100*100*4);renderer.getContext().readPixels(70,70,100,100,renderer.getContext().RGBA,renderer.getContext().UNSIGNED_BYTE,pixels);
      F.mesh.geometry.dispose();F.mesh.material.dispose();return pixels;
    };
    const g=render("granite"),n=render("plain");let changed=0;for(let i=0;i<g.length;i+=4)if(Math.abs(g[i]-n[i])>3)changed++;
    renderer.dispose();return changed;
  },selected);
  assert(diff>100,`The granite material should show actual granular texture: ${diff}`);
},true));

for(const [name,size,touch] of [["desktop",{width:1400,height:900},false],["touch",{width:900,height:1000},true]])
test("room and individual interior wall finishes survive save/reopen on "+name,async()=>withPage(size,async({page,openLayout})=>{
  const plan={floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"main",name:"Main",f:0,r:[0,0,3,3],kind:"none",exterior:{N:"#345678"}},
      {id:"part",name:"Part",f:0,r:[3,0,5,3],kind:"none",of:"main"},
      {id:"other",name:"Other",f:0,r:[0,3,5,6],kind:"none"}],
    openings:[],stairs:[],items:[],places:{}};
  await openLayout(plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const tap=async(x,z)=>{const {s,ox,oy}=await peek(),box=await ed.locator("svg.board").boundingBox();const xy=[box.x+ox+x*s,box.y+oy+z*s];await(touch?page.touchscreen.tap(...xy):page.mouse.click(...xy));};
  const paint=async(selector,value)=>ed.locator(selector).evaluate((input,value)=>{input.value=value;input.dispatchEvent(new Event("change",{bubbles:true}));},value);
  await tap(1,1);
  await ed.locator("details.looks summary").click();
  await ed.locator("[data-cover=walls]").selectOption("twotone");
  await paint("[data-paint=walls]","#eeeeee");await paint("[data-wall-accent]","#506080");
  await ed.locator("details.interior summary").click();
  await ed.locator("[data-interior-side]").selectOption("N");
  await ed.locator("[data-wall-finish=N]").selectOption("gaming");
  await paint("[data-side-accent=N]","#2288ee");
  await ed.locator("[data-interior-side]").selectOption("S");
  await ed.locator("[data-wall-finish=S]").selectOption("woodborder");
  await ed.locator("[data-wall-finish=S]").selectOption("");
  assert.equal((await peek()).plan.rooms[0].wall_sides.S,undefined);
  await ed.locator("[data-e=undo]").click();
  assert.equal((await peek()).plan.rooms[0].wall_sides.S.is,"woodborder");
  assert.equal(await ed.locator("[data-interior-side] option[value=E]").count(),0,"no wall through a joined room");
  await tap(4,1);
  await ed.locator("[data-interior-side]").selectOption("E");
  await ed.locator("[data-wall-finish=E]").selectOption("checkerborder");
  await tap(2,4);
  await ed.locator("[data-interior-side]").selectOption("N");
  await ed.locator("[data-wall-finish=N]").selectOption("metalstripes");
  const expected=(await peek()).plan;
  assert.deepEqual(expected.rooms[0].walls,{is:"twotone",colour:"#eeeeee",accent:"#506080"});
  assert.deepEqual(expected.rooms[0].wall_sides,{N:{is:"gaming",accent:"#2288ee"},S:{is:"woodborder"}});
  assert.deepEqual(expected.rooms[1].wall_sides,{E:{is:"checkerborder"}});
  assert.deepEqual(expected.rooms[2].wall_sides,{N:{is:"metalstripes"}});
  assert.deepEqual(expected.rooms[0].exterior,plan.rooms[0].exterior);
  assert.deepEqual(expected.rooms.map(r=>r.r),plan.rooms.map(r=>r.r));
  assert.equal(await page.evaluate(()=>window.saved),null);
  await ed.locator("[data-e=save]").click();
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  await openLayout(await page.evaluate(()=>window.saved.plan));
  assert.deepEqual((await peek()).plan,expected);
},touch));

test("interior wall finishes are rendered on the correct side and change actual WebGL pixels",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan={floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"left",name:"Left",f:0,r:[0,0,3,3],kind:"none",walls:{is:"plain",colour:"#888888"}},
      {id:"right",name:"Right",f:0,r:[3,0,6,3],kind:"none",walls:{is:"plain",colour:"#888888"}}],
    openings:[],stairs:[],items:[],places:{}};
  await openLayout(plan);
  const result=await page.evaluate(async plan=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js");
    const {buildFloor,shellOf,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
    const {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
    const gl=renderer.getContext(),cam=new T.OrthographicCamera(-5,5,3.75,-3.75,.1,100);
    const scene=new T.Scene(),uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},
      uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
    const make=(kind)=>{const data=structuredClone(plan);
      if(kind)data.rooms[0].wall_sides={E:{is:kind,colour:"#eeeeee",accent:"#1267aa"}};
      return squeeze({...data,lamps:[],things:[],cameras:[],contacts:[]});};
    const home=make(), original=buildFloor(home,0,uni), originalShell=shellOf(home,0,uni,original);
    const render=(F)=>{scene.add(F.mesh);F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);F.u.uAmb.value=1;
      cam.position.set(-9,4,-1);cam.lookAt(0,.5,0);renderer.render(scene,cam);
      const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      scene.remove(F.mesh);return pixels;};
    const baseline=render(original), diffs=[],geometry=original.mesh.geometry;
    for(const [kind,code] of [["twotone",25],["checkerborder",26],["woodborder",27],["metalstripes",28],["gaming",29]]){
      const home=make(kind),F=buildFloor(home,0,uni),g=F.mesh.geometry,S=shellOf(home,0,uni,F);
      const pos=g.attributes.position.array,n=g.attributes.normal.array,k=g.attributes.aA.array,colors=g.attributes.aC.array;
      let count=0,wrong=0,packed=0;
      for(let i=0;i<k.length/4;i++)if(k[i*4+1]===code){count++;if(n[i*3]!==-1)wrong++;if(colors[i*4+3]===0x1267aa)packed++;}
      const same=["position","normal","aK","aPaint"].every(key=>S.mesh.geometry.attributes[key].array.every((v,i)=>v===originalShell.mesh.geometry.attributes[key].array[i]));
      const pixels=render(F);let changed=0;for(let i=0;i<pixels.length;i+=4)if(Math.abs(pixels[i]-baseline[i])+Math.abs(pixels[i+1]-baseline[i+1])+Math.abs(pixels[i+2]-baseline[i+2])>8)changed++;
      diffs.push({kind,count,wrong,packed,changed,same,vertices:g.attributes.position.count===geometry.attributes.position.count});
      F.mesh.geometry.dispose();F.mesh.material.dispose();S.mesh.geometry.dispose();S.mesh.material.dispose();
    }
    renderer.dispose();return diffs;
  },plan);
  for(const row of result){assert(row.count>0&&row.wrong===0&&row.count===row.packed&&row.same&&row.vertices&&row.changed>30,JSON.stringify(row));}
  console.log("interior finish render differences",result);
}));

test("splitting and rejoining room sections preserves compatible surface finishes",async()=>{
  const {applyRoomSplit,roomJoin,applyRoomJoin}=await module$("plan");
  const original={id:"room",name:"Room",f:0,r:[0,0,6,4],kind:"none",
    walls:{is:"twotone",colour:"#eeeeee",accent:"#334455"},
    wall_sides:{N:{is:"gaming"},W:{is:"woodborder"},E:{is:"checkerborder"}}};
  const home={rooms:[structuredClone(original)],items:[],openings:[],lamps:[],things:[],cameras:[]};
  const a=home.rooms[0],b=applyRoomSplit(home,a,0,"part");
  assert(b);assert.deepEqual(a.wall_sides,{N:{is:"gaming"},W:{is:"woodborder"}});
  assert.deepEqual(b.wall_sides,{N:{is:"gaming"},E:{is:"checkerborder"}});
  b.wall_sides.N={is:"metalstripes"};assert.equal(roomJoin(home,a,b),null,"cannot silently discard a distinct finish");
  b.wall_sides.N={is:"gaming"};
  assert(applyRoomJoin(home,a,b));assert.deepEqual(a,original);
});


const stairFinishPlan = () => ({
  floors:[{id:"f0",name:"Ground"},{id:"f1",name:"Upper"}],
  rooms:[{id:"hall",name:"Hall",f:0,r:[0,0,5,5],kind:"none"},
    {id:"well",name:"Stairwell",f:1,r:[.8,.8,3.3,4.2],kind:"well"},
    {id:"landing",name:"Landing",f:1,r:[3.3,0,5,5],kind:"none"}],
  stairs:[{id:"lower",f:0,r:[1,1,2,4],up:"N",leg:1},
    {id:"upper",f:0,r:[2.1,1,3.1,4],up:"S",leg:2}],
  openings:[],items:[],places:{}
});

test("stair finishes preserve geometry and baked lighting on both flights and the half landing",async()=>{
  const {buildFloor}=await module$("model"),{squeeze}=await module$("plan"),{flightsOf}=await module$("ground");
  const base=stairFinishPlan(),newPlan=structuredClone(base);
  newPlan.stairs[0].finish={is:"wood",colour:"#503324"};
  newPlan.stairs[1].finish={is:"carpet",colour:"#b0b2b6"};
  const home=data=>squeeze({...data,lamps:[],things:[],cameras:[],contacts:[]});
  const a=home(base),b=home(newPlan);
  assert.deepEqual(flightsOf(a.stairs).map(s=>[s.leg,s.r,s.landing]),flightsOf(b.stairs).map(s=>[s.leg,s.r,s.landing]));
  for(let f=0;f<2;f++){
    const g1=buildFloor(a,f,{}).mesh.geometry,g2=buildFloor(b,f,{}).mesh.geometry;
    for(const key of ["position","normal","ao","sun","l0","l1","l2"])assert.deepEqual(g1.attributes[key].array,g2.attributes[key].array,key);
    assert.deepEqual(g1.index.array,g2.index.array);
    let wood=0,carpet=0,half=0;
    const A=g2.attributes.aA.array,C=g2.attributes.aC.array,P=g2.attributes.position.array,N=g2.attributes.normal.array;
    for(let i=0;i<P.length/3;i++){
      const k=A[i*4+1];
      if(k===10){wood++;assert(C[i*4]>C[i*4+1]);}
      if(k===15){
        carpet++;assert(C[i*4+3]>.5);
        if(f===0&&Math.abs(P[i*3+1]-.68)<.001&&N[i*3+1]>.9&&P[i*3+2]<flightsOf(b.stairs)[0].landing[3]+.001)half++;
      }
      for(const j of [0,2,3])assert.equal(A[i*4+j],g1.attributes.aA.array[i*4+j]);
    }
    assert(carpet>0);
    assert.equal(wood>0,f===0);
    if(f===0)assert(half>0,"upper flight finish also appears on the half landing");
  }
});

test("on a touch tablet select and save different stair finishes, undo and reopen",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan=stairFinishPlan();
  await openLayout(plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const tap=async(x,z)=>{const {s,ox,oy}=await peek(),box=await ed.locator("svg.board").boundingBox();await page.touchscreen.tap(box.x+ox+x*s,box.y+oy+z*s);};
  await ed.locator("[data-mode=things]").tap();
  await tap(1.5,2.5);
  assert.equal((await peek()).sel.id,"lower");
  await ed.locator("[data-stair-finish]").selectOption("wood");
  const colour=async(value)=>ed.locator("[data-stair-colour]").evaluate((input,value)=>{input.value=value;input.dispatchEvent(new Event("change",{bubbles:true}));},value);
  assert.equal(await ed.locator("[data-stair-colour]").inputValue(),"#503324");
  await colour("#442211");
  assert.equal(await ed.locator('[data-stair-preview="lower"]').getAttribute("fill"),"#442211");
  await tap(2.6,2.5);
  assert.equal((await peek()).sel.id,"upper");
  await ed.locator("[data-stair-finish]").selectOption("carpet");
  assert.equal(await ed.locator("[data-stair-colour]").inputValue(),"#b0b2b6");
  await colour("#bbbbbb");
  await ed.locator("[data-stair-finish]").selectOption("");
  assert.equal((await peek()).plan.stairs[1].finish,undefined);
  await ed.locator("[data-e=undo]").tap();
  assert.equal((await peek()).plan.stairs[1].finish.colour,"#bbbbbb");
  const expected=(await peek()).plan;
  assert.deepEqual(expected.stairs.map(({finish,...row})=>row),plan.stairs);
  assert.equal(await page.evaluate(()=>window.saved),null);
  await ed.locator("[data-e=save]").tap();
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  const saved=await page.evaluate(()=>window.saved.plan);
  assert.deepEqual(saved,expected);
  await openLayout(saved);
  assert.deepEqual((await peek()).plan,expected);
  await ed.locator("[data-mode=things]").tap();
  await tap(2.6,2.5);
  assert.equal(await ed.locator("[data-stair-colour]").inputValue(),"#bbbbbb");
},true));

test("WebGL visibly draws the chosen stair finishes on both levels",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan=stairFinishPlan();await openLayout(plan);
  const changed=await page.evaluate(async plan=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
      {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js"),
      {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
    const gl=renderer.getContext(),cam=new T.OrthographicCamera(-4,4,3,-3,.1,100);cam.position.set(0,8,6);cam.lookAt(0,0,0);
    const render=(painted,f)=>{
      const data=structuredClone(plan);
      if(painted){data.stairs[0].finish={is:"wood",colour:"#503324"};data.stairs[1].finish={is:"carpet",colour:"#b0b2b6"};}
      const home=squeeze({...data,lamps:[],things:[],cameras:[],contacts:[]}),
        uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}},
        F=buildFloor(home,f,uni),scene=new T.Scene();
      F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);renderer.render(scene,cam);
      const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      F.mesh.geometry.dispose();F.mesh.material.dispose();return pixels;
    };
    const counts=[0,1].map(f=>{
      const a=render(false,f),b=render(true,f);let n=0;
      for(let i=0;i<a.length;i+=4)if(Math.abs(a[i]-b[i])+Math.abs(a[i+1]-b[i+1])+Math.abs(a[i+2]-b[i+2])>10)n++;
      return n;
    });
    renderer.dispose();return counts;
  },plan);
  assert(changed.every(n=>n>100),JSON.stringify(changed));
  console.log("actual stair finish pixels changed by floor",changed);
}));

// Body colour must not repaint a control or a transparent/metal detail with
// the same palette entry merely because it belongs to the painted appliance.
test("indoor body paint preserves every unpainted detail and works at every rotation",async()=>{
  const {FURNITURE,PAINTABLE_INDOOR,PAINTABLE_OUTDOOR,blocksOf,itemPaint,itemBlockPaint,itemDefaultPaint,validPaint}=await module$("furniture");
  for(const kind of PAINTABLE_INDOOR){
    assert(FURNITURE[kind],kind);
    const [,w,d]=FURNITURE[kind],base={kind,r:[0,0,w,d],f:0},painted={...base,colour:"#161616"};
    assert(validPaint(itemDefaultPaint(base)),kind);
    assert.equal(itemPaint(base),null);
    assert.equal(itemPaint(painted),"#161616");
    for(const turn of [0,1,2,3,4,5,6,7]){
      const old=blocksOf({...base,turn}),newBlocks=blocksOf({...painted,turn});
      assert.deepEqual(old,newBlocks,kind);
      const mask=newBlocks.map(b=>itemBlockPaint(painted,b));
      assert(mask.some(Boolean),kind+" body");
      assert(old.every(b=>itemBlockPaint(base,b)===null),kind+" implicit old colour");
    }
  }
  const maskOf=kind=>{
    const [,w,d]=FURNITURE[kind],item={kind,r:[0,0,w,d],colour:"#161616"};
    const blocks=blocksOf(item);
    return blocks.map(b=>({material:b[7],selected:!!itemBlockPaint(item,b),body:!!b.paintBody}));
  };
  assert.deepEqual(maskOf("cooker").map(b=>b.selected),[true,...maskOf("cooker").slice(1).map(()=>false)]);
  assert.deepEqual(maskOf("fridge").map(b=>b.selected),[true,true,true,false,false,false,false,false,true]);
  assert(maskOf("washer").filter(b=>[7,8,11,12].includes(b.material)).every(b=>!b.selected),"washer handles, glass, controls and display");
  assert(maskOf("corner").every(b=>b.selected===(b.material===3)),"sofa upholstery only");
  assert(maskOf("sink").filter(b=>b.material===7).every(b=>!b.selected),"sink metal fixtures");
  assert(maskOf("dishwasher").filter(b=>!b.body).every(b=>!b.selected),"dishwasher controls");
  assert(maskOf("coffee").filter(b=>!b.body).every(b=>!b.selected),"coffee cup, buttons, spout and drip tray");
  assert(maskOf("console").filter(b=>!b.body).every(b=>!b.selected),"console controller and lights");
  for(const kind of ["smoke","leak","floorlamp","tablelamp","tree","solar","gardenfountain"]){
    assert(!PAINTABLE_INDOOR.has(kind)&&!PAINTABLE_OUTDOOR.has(kind),kind);
    assert.equal(itemPaint({kind,colour:"#161616"}),null);
  }
});

const INDOOR_PAINT_PLAN={
  floors:[{id:"f",name:"Ground"}],
  rooms:[{id:"kitchen",name:"Kitchen",f:0,r:[0,0,6,4],kind:"none"},
    {id:"lounge",name:"Lounge",f:0,r:[6,0,12,4],kind:"none"},
    {id:"bedroom",name:"Bedroom",f:0,r:[0,4,5,8],kind:"bedroom"}],
  openings:[],stairs:[],places:{},
  items:[
    {id:"worktop",kind:"worktop",f:0,r:[.2,.2,2,.8]},
    {id:"cabinet",kind:"cabinet",f:0,r:[2.4,.2,3.6,.62]},
    {id:"fridge",kind:"fridge",f:0,r:[4,.2,4.6,.85]},
    {id:"cooker",kind:"cooker",f:0,r:[5,.2,5.6,.8]},
    {id:"washer",kind:"washer",f:0,r:[.2,1.2,.8,1.8],device:"switch.washer"},
    {id:"kettle",kind:"kettle",f:0,r:[1.3,1.2,1.5,1.44]},
    {id:"corner",kind:"corner",f:0,r:[6.4,.4,8.7,2.5]},
  ],
};
for(const [device,size,touch] of [["desktop",{width:1280,height:900},false],["tablet",{width:900,height:1000},true]])test(`paint indoor furniture and appliances, undo, reset and reopen on ${device}`,async()=>withPage(size,async({page,openLayout})=>{
  await openLayout(INDOOR_PAINT_PLAN);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const click=locator=>touch?locator.tap():locator.click();
  const tap=async(x,z)=>{const {s,ox,oy}=await peek(),box=await ed.locator("svg.board").boundingBox();
    const at=[box.x+ox+x*s,box.y+oy+z*s];if(touch)await page.touchscreen.tap(...at);else await page.mouse.click(...at);};
  const select=async(o)=>tap((o.r[0]+o.r[2])/2,(o.r[1]+o.r[3])/2);
  const colour=async value=>ed.locator("[data-item-tint]").evaluate((input,value)=>{input.value=value;input.dispatchEvent(new Event("change",{bubbles:true}));},value);
  await click(ed.locator("[data-mode=furniture]"));
  for(const item of INDOOR_PAINT_PLAN.items){
    await select(item);
    assert.equal((await peek()).sel.id,item.id);
    assert.match(await ed.locator("[data-item-tint]").inputValue(),/^#[0-9a-f]{6}$/);
    assert.equal((await peek()).plan.items.find(x=>x.id===item.id).colour,undefined);
    const paint=item.kind==="corner"?"#b8bcc0":"#161616";
    await colour(paint);
    const p=(await peek()).plan.items.find(x=>x.id===item.id);
    assert.equal(p.colour,paint,item.id);
    assert.deepEqual(p.r,item.r,item.id);
    assert.equal(p.device,item.device,item.id);
    assert.equal(await ed.locator(`[data-item-preview="${p.id}"]`).getAttribute("fill"),paint);
  }
  await click(ed.locator("[data-reset-item]"));
  assert.equal((await peek()).plan.items.find(x=>x.id==="corner").colour,undefined);
  assert.equal(await ed.locator('[data-item-preview="corner"]').count(),0);
  await click(ed.locator("[data-e=undo]"));
  assert.equal((await peek()).plan.items.find(x=>x.id==="corner").colour,"#b8bcc0");
  await click(ed.locator("[data-e=redo]"));
  assert.equal((await peek()).plan.items.find(x=>x.id==="corner").colour,undefined);
  await click(ed.locator("[data-e=undo]"));
  // Claim one default bedroom item on first painting; the usual furniture
  // remains intact rather than the colour being applied to a transient object.
  const {usual}=await module$("furniture");
  const usualPieces=usual(INDOOR_PAINT_PLAN.rooms[2]),wardrobe=usualPieces.find(x=>x.kind==="wardrobe");
  assert(wardrobe);
  await select(wardrobe);
  assert.equal((await peek()).sel.id,wardrobe.id);
  await colour("#79594b");
  const state=await peek(),claimed=state.plan,selected=claimed.items.find(x=>x.id===state.sel.id);
  assert(selected&&selected.kind==="wardrobe"&&selected.colour==="#79594b");
  assert.equal(claimed.rooms[2].own,1);
  assert.equal(claimed.items.length,INDOOR_PAINT_PLAN.items.length+usualPieces.length);
  assert.equal(await page.evaluate(()=>window.saved),null);
  const expected=(await peek()).plan;
  assert.deepEqual(expected.items.slice(0,7).map(x=>x.r),INDOOR_PAINT_PLAN.items.map(x=>x.r));
  await click(ed.locator("[data-e=save]"));
  await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  const saved=await page.evaluate(()=>window.saved.plan);
  assert.deepEqual(saved,expected);
  await openLayout(saved);
  assert.deepEqual((await peek()).plan,saved);
  await click(ed.locator("[data-mode=furniture]"));
  await select(saved.items.find(x=>x.id==="corner"));
  assert.equal(await ed.locator("[data-item-tint]").inputValue(),"#b8bcc0");
},touch));

test("actual indoor WebGL renders black cabinet/appliance bodies and silver upholstery",async()=>withPage({width:900,height:800},async({page,openLayout})=>{
  const base={floors:[{id:"f",name:"Ground"}],rooms:[{id:"room",name:"Room",f:0,r:[0,0,4,4],kind:"none"}],
    openings:[],stairs:[],places:{},items:[]};
  await openLayout(base);
  const result=await page.evaluate(async base=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js");
    const {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
    const {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const {FURNITURE}=await import("/sentient_frontend/sentient-dashboard-house-furniture.js");
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
    renderer.setSize(300,240,false);
    const gl=renderer.getContext(),camera=new T.OrthographicCamera(-3.3,3.3,2.64,-2.64,.1,100);
    camera.position.set(3,6,7);camera.lookAt(0,.5,0);
    const render=(kind,colour)=>{
      const [,w,d]=FURNITURE[kind],data=structuredClone(base);
      data.items=[{id:"paint",kind,f:0,r:[2-w/2,2-d/2,2+w/2,2+d/2],...(colour&&{colour})}];
      // An upholstered piece inside a closed room needs its own actual
      // lighting to show the chosen neutral colour, not only the cyan
      // ambient floorplan glow.
      const lamps=kind==="corner"?[{id:"light.test",room:"room",p:[.5,.5],y:2.1}]:[];
      const home=squeeze({...data,lamps,things:[],cameras:[],contacts:[]});
      const uni={uRes:{value:new T.Vector2(300,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},
        uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
      const F=buildFloor(home,0,uni),scene=new T.Scene();
      F.shine([0,1,0],Infinity);
      F.u.uSun.value.set(.72,.72,.72);
      if(lamps.length){
        for(let i=0;i<F.count;i++)F.bake(i);
        F.done();
        F.u.uL.value[0].set(.65,.65,.65);
      }
      scene.add(F.mesh);
      renderer.render(scene,camera);
      const pixels=new Uint8Array(300*240*4);
      gl.readPixels(0,0,300,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      F.mesh.geometry.dispose();F.mesh.material.dispose();
      return pixels;
    };
    const changed={};
    for(const kind of ["cabinet","worktop","fridge","cooker","washer","corner"]){
      const before=render(kind),after=render(kind,kind==="corner"?"#b8bcc0":"#000000");
      let darker=0,lighter=0,unchanged=0;
      for(let i=0;i<before.length;i+=4){
        const delta=(after[i]+after[i+1]+after[i+2])-(before[i]+before[i+1]+before[i+2]);
        if(delta>12)lighter++;else if(delta< -12)darker++;else unchanged++;
      }
      changed[kind]={darker,lighter,unchanged};
    }
    renderer.dispose();return changed;
  },base);
  console.log("indoor body rendered pixels",result);
  for(const kind of ["cabinet","worktop","fridge","cooker","washer"]){
    assert(result[kind].darker>40,kind+JSON.stringify(result[kind]));
    assert(result[kind].darker>result[kind].lighter,kind+" should darken the painted surfaces");
  }
  assert(result.corner.lighter>100,"silver upholstery visibly lighter");
  assert(Object.values(result).every(r=>r.unchanged>1000),"scene and untouched details remain");
}));

for(const [device,size,touch] of [["desktop",{width:1366,height:900},false],["phone",{width:390,height:844},true]]){
  test(`find an existing layout feature across floors on ${device} without changing the plan`,async()=>withPage(size,async({page,openLayout})=>{
    const plan={floors:[{id:"f0",name:"Ground"},{id:"f1",name:"Upstairs"},{id:"f2",name:"Second floor"},{id:"f3",name:"Third floor"}],
      rooms:[{id:"hall",name:"Hall",f:0,r:[0,0,5,5],kind:"none",walls:{is:"plain",colour:"#778899"}},
        {id:"garden",name:"Garden",f:0,r:[0,5,5,50],kind:"garden",out:1,ground_colour:"#226633"},
        {id:"study",name:"Étude <study>",f:1,r:[0,0,5,5],kind:"none",own:1,area:"letto"},
        {id:"bed",name:"Guest room",f:1,r:[5,0,9,5],kind:"bedroom"},
        {id:"second",name:"Second floor room",f:2,r:[0,0,5,5],kind:"none"},
        {id:"third",name:"Third floor room",f:3,r:[0,0,5,5],kind:"none"}],
      stairs:[{id:"stair",f:0,r:[1,1,2,4],up:"N",finish:{is:"carpet",colour:"#b0b2b6"}}],
      openings:[{id:"window",name:"Study window",room:"study",side:"N",at:.5,w:1}],
      items:[{id:"chair1",kind:"chair",f:1,r:[1,1,1.5,1.5],colour:"#aa6633"},
        {id:"chair2",kind:"chair",f:1,r:[1,1,1.5,1.5],colour:"#4466aa"},
        {id:"fence",kind:"woodfence",f:0,r:[1,47,3,47.14],colour:"#664422"}],
      places:{"camera.back":{room:"garden",p:[.5,.9],aim:180,far:4,wide:80,h:2.4}},hidden:["light.letto"]};
    await openLayout(plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),
      click=loc=>touch?loc.tap():loc.click(),
      open=()=>click(ed.locator("[data-e=find-layout]")),
      search=text=>ed.locator("[data-find-query]").fill(text),
      result=ed.locator("[data-find-row]");
    const initial=await peek();
    const header=await ed.locator(".bar").evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth,icons:[...el.querySelectorAll("button.ic:not([hidden])")].map(b=>b.getBoundingClientRect().width)}));
    assert(header.scroll<=header.width+1,"four floors and finder stay within the viewport");
    assert(header.icons.every(w=>w>=43),"toolbar retains touch-sized actions");
    await open();
    assert.equal(await ed.locator("[data-e=find-layout]").getAttribute("aria-expanded"),"true");
    await search("etude");
    const room=result.filter({hasText:"Étude <study>"}).filter({has:page.locator("small", {hasText:"Room"})});
    assert.equal(await room.count(),1);
    assert.equal(await ed.locator("[data-find-row] study").count(),0,"user-owned name remains text");
    await click(room);
    assert.equal((await peek()).f,1);
    assert.equal((await peek()).sel.id,"study");
    assert.equal(await ed.locator("[data-mode=rooms]").getAttribute("aria-pressed"),"true");
    assert.deepEqual((await peek()).plan,initial.plan);
    await open();await search("chair etude");
    assert.equal(await result.count(),2);
    assert.deepEqual(await result.locator("b").allTextContents(),["1","2"]);
    await click(result.nth(1));
    assert.equal((await peek()).sel.id,"chair2","exact overlapping item selected by id");
    assert.equal(await ed.locator("[data-mode=furniture]").getAttribute("aria-pressed"),"true");
    await open();await search("guest room bed");
    assert(await result.count()>0);
    await click(result.filter({hasText:"Bed"}).first());
    assert.equal((await peek()).sel.t,"item");
    assert.equal((await peek()).plan.rooms.find(r=>r.id==="bed").own,undefined,"selecting an automatic piece never claims it");
    await open();await search("study window");
    assert.equal(await result.count(),1);
    await click(result.first());
    assert.equal((await peek()).sel.id,"window");
    assert.equal(await ed.locator("[data-mode=doors]").getAttribute("aria-pressed"),"true");
    await open();await search("back garden camera");
    assert.equal(await result.count(),1);
    await click(result.first());
    assert.equal((await peek()).sel.id,"camera.back");
    assert.equal(await ed.locator("[data-mode=things]").getAttribute("aria-pressed"),"true");
    await open();await search("stairs hall");
    assert.equal(await result.count(),1);
    await click(result.first());
    assert.equal((await peek()).sel.id,"stair");
    assert.equal(await ed.locator("[data-stair-finish]").inputValue(),"carpet");
    await open();await search("letto");
    assert.equal(await result.count(),0,"hidden devices are not restored or returned by finder");
    assert(await ed.locator("#e-find-results").innerText().then(t=>t.includes("No matching items")));
    await click(ed.locator("[data-e=find-clear]"));
    assert.equal(await ed.locator("[data-find-query]").inputValue(),"");
    if(touch)await click(ed.locator("[data-e=find-cancel]"));else await ed.locator("[data-find-query]").press("Escape");
    assert.equal(await ed.locator("[data-e=find-layout]").getAttribute("aria-expanded"),"false");
    assert.equal((await peek()).sel.id,"stair","cancel restores the selected editor controls");
    await open();await search("wood fence garden");
    assert.equal(await result.count(),1);
    await click(result.first());
    const found=await peek(),board=await ed.locator("svg.board").boundingBox();
    assert.equal(found.sel.id,"fence");assert.equal(found.f,0);
    assert(found.ox+2*found.s>=0&&found.ox+2*found.s<board.width);
    assert(found.oy+47.07*found.s>=0&&found.oy+47.07*found.s<board.height,"feature beyond the default garden view is centred");
    assert.equal(found.undo,initial.undo);
    assert.deepEqual(found.plan,initial.plan);
    assert(await ed.locator("[data-e=save]").isDisabled());
    await ed.locator("[data-item-tint]").evaluate(input=>{input.value="#998877";input.dispatchEvent(new Event("change",{bubbles:true}));});
    const expected=structuredClone(initial.plan);
    expected.items.find(i=>i.id==="fence").colour="#998877";
    assert.deepEqual((await peek()).plan,expected);
    assert.equal(await page.evaluate(()=>window.saved),null);
    await click(ed.locator("[data-e=save]"));
    await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    const saved=await page.evaluate(()=>window.saved.plan);
    assert.deepEqual(saved,expected);
    await openLayout(saved);
    assert.deepEqual((await peek()).plan,expected);
    await open();await search("wood fence garden");await click(result.first());
    assert.equal(await ed.locator("[data-item-tint]").inputValue(),"#998877");
  },touch));
}

test("finder pages long inventories with exact selection and keyboard focus",async()=>withPage({width:1280,height:800},async({page,openLayout})=>{
  const plan={floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"room",name:"Workshop",f:0,r:[0,0,12,12],kind:"none",own:1}],
    stairs:[],openings:[],places:{},
    items:Array.from({length:72},(_,i)=>({id:"chair"+i,kind:"chair",f:0,r:[i%9+.25,Math.floor(i/9)+.25,i%9+.75,Math.floor(i/9)+.75]}))};
  await openLayout(plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),initial=await peek();
  await ed.locator("[data-e=find-layout]").click();await ed.locator("[data-find-query]").fill("chair");
  const result=ed.locator("[data-find-row]");
  assert.equal(await result.count(),60);
  assert.match(await ed.locator("#e-find-results [role=status]").innerText(),/72/);
  await ed.locator("[data-e=find-more]").click();
  assert.equal(await result.count(),72);
  assert.equal(await ed.locator("[data-find-row='60']").evaluate(el=>el.getRootNode().activeElement===el),true);
  await ed.locator("[data-find-row='60']").press("Enter");
  assert.equal((await peek()).sel.id,"chair60");
  assert.deepEqual((await peek()).plan,initial.plan);
  assert(await ed.locator("[data-e=save]").isDisabled());
}));

// Keep a small independent reference of the original grid/owner algorithm.
// Exact equality, not a timing threshold, protects every outlined edge, cell
// owner and material when we accelerate the preparation of complex gardens.
function referenceGarden(G,inside,split,inShape){
  const areas=[...G.yards,...G.flights],house={id:"",house:1,up:0};
  const owner=(x,z)=>{
    if(inside.some(({r:[a,b,c,d]})=>x>a&&x<c&&z>b&&z<d))return house;
    const yard=G.yards.findLast(q=>inShape(q.points,x,z));
    return yard&&(G.flights.find(q=>inShape(q.points,x,z))||yard)||null;
  };
  const box=([a,b,c,d])=>[[a,b],[c,b],[c,d],[a,d]];
  const cells=size=>{
    const sides=[...areas.map(q=>q.points),...inside.map(q=>box(q.r))]
      .flatMap(points=>points.map((p,i)=>[p,points[(i+1)%points.length]])).filter(([p,q])=>Math.hypot(q[0]-p[0],q[1]-p[1])>.004);
    const slant=sides.filter(([p,q])=>Math.abs(p[0]-q[0])>.004&&Math.abs(p[1]-q[1])>.004);
    const grid=i=>{
      const lo=Math.min(...areas.flatMap(area=>area.points.map(p=>p[i]))),hi=Math.max(...areas.flatMap(area=>area.points.map(p=>p[i])));
      const marks=[...new Set(sides.flat().map(p=>+p[i].toFixed(3)))].filter(v=>v>=lo-.002&&v<=hi+.002).sort((a,b)=>a-b).filter((v,k,all)=>!k||v-all[k-1]>.004);
      return marks.flatMap((v,k)=>{
        if(!k)return [v];
        const from=marks[k-1],n=Math.max(1,Math.round((v-from)/size));
        return Array.from({length:n},(_,j)=>from+(v-from)*(j+1)/n);
      });
    };
    if(!areas.length)return [];
    const xs=grid(0),zs=grid(1),pieces=[];
    for(let j=1;j<zs.length;j++)for(let i=1;i<xs.length;i++){
      const [a,b,c,d]=[xs[i-1],zs[j-1],xs[i],zs[j]];
      let parts=[box([a,b,c,d])];
      for(const [p,q] of slant){
        if(Math.max(p[0],q[0])<=a||Math.min(p[0],q[0])>=c||Math.max(p[1],q[1])<=b||Math.min(p[1],q[1])>=d)continue;
        parts=parts.flatMap(part=>split(part,p,q));
      }
      for(const part of parts){
        const n=part.length,area=owner(part.reduce((sum,p)=>sum+p[0],0)/n,part.reduce((sum,p)=>sum+p[1],0)/n);
        if(area&&!area.house)pieces.push({area,points:part});
      }
    }
    return pieces;
  };
  return {owner,cells};
}

const exactGardenFixture=()=>({
  floors:[{id:"f",name:"Ground"}],
  rooms:[{id:"house",name:"House",f:0,r:[0,0,6,4],kind:"none"},
    {id:"yard",name:"Garden",f:0,r:[-2,4,12,15],kind:"garden",out:1,ground_colour:"#335522",
      shape:[[0,0],[1,0],[1,.7],[.82,.9],[.65,.7],[.5,1],[.2,1],[0,.8]]},
    {id:"patio",name:"Patio",f:0,r:[0,4.5,6,8],kind:"garden",out:1,of:"yard",up:.8,
      floor:{is:"paving",colour:"#999988"},shape:[[0,0],[1,0],[.8,1],[0,1]]},
    {id:"low",name:"Lower level",f:0,r:[-1.5,8,5.5,13],kind:"garden",out:1,of:"yard",up:-.4,
      floor:{is:"decking",colour:"#674433"},shape:[[0,0],[.7,0],[1,.3],[.9,.6],[1,1],[0,1]]},
    {id:"raised",name:"Raised garden",f:0,r:[6.5,5,11,10.5],kind:"garden",out:1,of:"yard",up:1.2,
      ground_colour:"#668833",shape:[[0,0],[.8,0],[1,.5],[.8,1],[0,.8],[.15,.5]]}],
  openings:[],stairs:[],places:{},
  items:[{id:"steps",name:"Steps",kind:"steps",f:0,r:[1,7.5,2.2,8.8],bend:"diagonal",rail:"both"},
    {id:"fence",kind:"woodfence",f:0,r:[2,10,4,10.14],colour:"#754833"}],
  lamps:[],things:[],cameras:[],contacts:[]
});

test("optimized complex ground matches the original exact cells and owners at boundaries",async()=>{
  const {groundOf,split,inShape}=await module$("ground");
  for(const step of [null,"diagonal","curved"]){
    const home=exactGardenFixture();
    if(step)home.items[0].bend=step;else home.items=home.items.filter(o=>o.kind!=="steps");
    const G=groundOf(home),reference=referenceGarden(G,home.rooms.filter(r=>!r.out),split,inShape);
    const view=rows=>rows.map(({area,points})=>[area.id,points]);
    for(const size of [.16,.37,.5])assert.deepEqual(view(G.cells(size)),view(reference.cells(size)),`exact grid ${step} ${size}`);
    for(const {points} of [...G.yards,...G.flights])for(const [x,z] of points)
      for(const dx of [-.001,0,.001])for(const dz of [-.001,0,.001])
        assert.equal(G.owner(x+dx,z+dz)?.id,reference.owner(x+dx,z+dz)?.id,`owner on polygon edge ${x},${z}`);
  }
});

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`optimized multi-height garden renders the exact original mesh and pixels on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan=exactGardenFixture();
    await openLayout(plan);
    const result=await page.evaluate(async ({plan,source})=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js"),
        {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js"),
        {groundOf,split,inShape}=await import("/sentient_frontend/sentient-dashboard-house-ground.js");
      // Trusted test-only source above; this fixture runs on a local test server.
      const reference=Function("return ("+source+")")();
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
      renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-10,10,7.5,-7.5,.1,100);
      cam.position.set(10,19,17);cam.lookAt(2,0,7);
      const render=old=>{
        const home=squeeze(structuredClone(plan)),G=groundOf(home,0);
        if(old)G.cells=reference(G,home.rooms.filter(r=>!r.out),split,inShape).cells;
        const uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},
          uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
        const F=buildFloor(home,0,uni),scene=new T.Scene();F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);
        renderer.render(scene,cam);
        const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
        const g=F.mesh.geometry,attrs=Object.fromEntries(Object.entries(g.attributes).map(([key,a])=>[key,a.array.slice()])),indices=g.index.array.slice();
        F.mesh.geometry.dispose();F.mesh.material.dispose();return {pixels,attrs,indices};
      };
      const old=render(true),next=render(false),equal=(a,b)=>a.length===b.length&&a.every((n,i)=>n===b[i]);
      const attrs=Object.keys(old.attrs).filter(key=>!equal(old.attrs[key],next.attrs[key]));
      renderer.dispose();
      return {attrs,indices:equal(old.indices,next.indices),pixels:equal(old.pixels,next.pixels),
        visible:next.pixels.some((n,i)=>i%4!==3&&n>25),vertices:next.attrs.position.length/3};
    },{plan,source:referenceGarden.toString()});
    assert(result.visible&&result.vertices>1000,JSON.stringify(result));
    assert.deepEqual(result.attrs,[]);assert.equal(result.indices,true);assert.equal(result.pixels,true);
    console.log("original and optimized garden pixels identical",name,result.vertices);
  },touch));

const joinedGardenPlan=()=>({
  floors:[{id:"f",name:"Ground"}],
  rooms:[{id:"house",name:"House",f:0,r:[0,0,4,4],kind:"none"},
    {id:"yard",name:"Garden",out:1,f:0,r:[0,5,4,9],up:.6,kind:"garden",ground_colour:"#557744"},
    {id:"part",name:"Garden",out:1,of:"yard",f:0,r:[4,5.75,7,7.6],up:.6,kind:"garden",floor:{is:"decking",colour:"#886644"},
      shape:[[0,0],[1,0],[.9,1],[0,1]]},
    {id:"low",name:"Garden",out:1,of:"yard",f:0,r:[4,7.6,7,9],up:-.3,kind:"garden",ground_colour:"#336633"}],
  openings:[],stairs:[],places:{},
  items:[{id:"bench",kind:"gardenbench",f:0,r:[.5,6.5,2.5,7.5],colour:"#884422"},
    {id:"fence",kind:"woodfence",f:0,r:[.5,8.7,2.5,8.84],colour:"#664422"}]
});

test("a precise garden item can span a joined equal-height surface but not drops or empty notches",async()=>{
  const {precisePieceSpot,groundOf,validOutline}=await module$("ground");
  const home=joinedGardenPlan(),main=home.rooms[1],part=home.rooms[2],bench=home.items[0];
  const fit=(plan,room=plan.rooms[1],x=3.9,z=2,piece=bench,obstacles=plan.items)=>precisePieceSpot(plan,room,piece,x,z,obstacles,groundOf(plan,0));
  assert.deepEqual(fit(home),[2.9,6.5,4.9,7.5]);
  assert.deepEqual(fit(home,part,.1,.95),[3.1,6.2,5.1,7.2]);
  const rotated={...bench,turn:1};
  assert.deepEqual(fit(home,main,3.9,1.5,rotated),[2.9,6,4.9,7],"rotated footprint crosses only the same-height seam");
  const inherited=structuredClone(home);delete inherited.rooms[2].up;
  assert.deepEqual(fit(inherited),[2.9,6.5,4.9,7.5]);
  assert.equal(fit(home,main,3.9,3.2),null,"real lower level is not a join");
  const unlike=structuredClone(home);unlike.rooms[2].up=.61;
  assert.equal(fit(unlike),null,"even a small recorded height difference is not one surface");
  const separate=structuredClone(home);delete separate.rooms[2].of;
  assert.equal(fit(separate),null,"a different garden can have its own fence");
  const narrow=structuredClone(home);narrow.rooms[2].r[0]=4.005;
  assert.equal(fit(narrow),null,"a five-millimetre gap between supported corners is not a join");
  const notch=structuredClone(home);notch.rooms[2].shape=[[0,0],[1,0],[1,1],[0,1],[0,.8],[.4,.8],[.4,.5],[0,.5]];
  assert(validOutline(notch.rooms[2].shape));
  assert.equal(fit(notch),null,"a concave empty notch under the middle is not support");
  const blocked=structuredClone(home);blocked.rooms.push({id:"outbuilding",f:0,r:[4.3,6.85,4.5,7.1],kind:"none"});
  assert.equal(fit(blocked),null,"indoor geometry does not support a garden item");
  const step=structuredClone(home);step.items.push({id:"steps",kind:"steps",f:0,r:[4.25,6.9,4.55,7.2]});
  assert.equal(fit(step,step.rooms[1],3.9,2,bench,[]),null,"a step surface is not a continuous floor");
  assert.equal(fit(home,main,3.9,2,bench,[{id:"other",f:0,r:[4.3,6.8,4.6,7.2]}]),null,"other items still obstruct the footprint");
});

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`precise garden seam placement preserves finish, undo and save on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan=joinedGardenPlan();
    await openLayout(plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),
      click=loc=>touch?loc.tap():loc.click();
    const initial=(await peek()).plan;
    await click(ed.locator("[data-e=find-layout]"));await ed.locator("[data-find-query]").fill("garden bench");
    await click(ed.locator("[data-find-row]").first());
    assert.equal((await peek()).sel.id,"bench");
    const details=ed.locator("details").filter({has:page.locator("[data-piece-room]")});
    await click(details.locator("summary"));
    assert(await details.innerText().then(t=>t.includes("same garden at the same height")));
    await ed.locator("[data-piece-room]").selectOption("yard");
    const place=async(x,z,action)=>{
      await ed.locator("[data-piece-x]").fill(x);await ed.locator("[data-piece-z]").fill(z);
      await click(ed.locator(`[data-e=${action}]`));
    };
    await place("3.9","3.2","preview-piece");
    assert.equal(await ed.locator("[data-piece-preview]").count(),0);
    assert.deepEqual((await peek()).plan,initial);
    assert.match(await ed.locator("#e-state").innerText(),/clear space/);
    await place("3.9","2","preview-piece");
    assert.equal(await ed.locator("[data-piece-preview]").count(),1);
    assert.deepEqual((await peek()).plan,initial);
    await click(ed.locator("[data-e=placepiece]"));
    const expected=structuredClone(initial);expected.items[0].r=[2.9,6.5,4.9,7.5];
    assert.deepEqual((await peek()).plan,expected);
    await click(ed.locator("[data-e=undo]"));assert.deepEqual((await peek()).plan,initial);
    await click(ed.locator("[data-e=redo]"));assert.deepEqual((await peek()).plan,expected);
    assert.equal(await page.evaluate(()=>window.saved),null);
    await click(ed.locator("[data-e=save]"));
    await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    const saved=await page.evaluate(()=>window.saved.plan);assert.deepEqual(saved,expected);
    await openLayout(saved);assert.deepEqual((await peek()).plan,expected);

    // The actual WebGL model must put the painted furniture on the common
    // raised level and show it rather than silently dropping the saved item.
    const rendered=await page.evaluate(async plan=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js"),
        {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js"),{groundOf}=await import("/sentient_frontend/sentient-dashboard-house-ground.js");
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-6,6,4.5,-4.5,.1,100);cam.position.set(5,9,10);cam.lookAt(1,.5,4);
      const render=show=>{
        const data=structuredClone(plan);if(!show)data.items=data.items.filter(i=>i.id!=="bench");
        const home=squeeze({...data,lamps:[],things:[],cameras:[],contacts:[]}),bench=home.items.find(i=>i.id==="bench"),G=groundOf(home),
          uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}},
          F=buildFloor(home,0,uni),scene=new T.Scene();
        F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);renderer.render(scene,cam);
        const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
        const a=F.mesh.geometry.attributes,P=a.position.array,A=a.aA.array,C=a.aC.array;
        let before=0,after=0;
        if(bench){
          const seam=home.rooms.find(r=>r.id==="yard").r[2];
          for(let i=0;i<P.length/3;i++)if(P[i*3+1]>.65&&P[i*3+1]<1.65&&P[i*3]>=bench.r[0]-.01&&P[i*3]<=bench.r[2]+.01&&P[i*3+2]>=bench.r[1]-.01&&P[i*3+2]<=bench.r[3]+.01&&A[i*4+1]<.5&&C[i*4+3]>.5){
            if(P[i*3]<seam-.01)before++;if(P[i*3]>seam+.01)after++;
          }
        }
        const support=bench?[bench.lift,G.at(bench.r[0]+.05,(bench.r[1]+bench.r[3])/2),G.at(bench.r[2]-.05,(bench.r[1]+bench.r[3])/2)]:[];
        F.mesh.geometry.dispose();F.mesh.material.dispose();return {pixels,before,after,support};
      };
      const old=render(false),next=render(true);let changed=0;
      for(let i=0;i<old.pixels.length;i+=4)if(Math.abs(old.pixels[i]-next.pixels[i])+Math.abs(old.pixels[i+1]-next.pixels[i+1])+Math.abs(old.pixels[i+2]-next.pixels[i+2])>10)changed++;
      renderer.dispose();return {before:next.before,after:next.after,support:next.support,changed};
    },saved);
    assert(rendered.before>0&&rendered.after>0&&rendered.changed>20,JSON.stringify(rendered));
    assert.deepEqual(rendered.support,[.6,.6,.6]);
    console.log("painted garden bench visibly spans same level",name,rendered);
  },touch));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`activity evidence draws only known positions in real WebGL on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    await openLayout(exactGardenFixture());
    const result=await page.evaluate(async()=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {figures,Lines}=await import("/sentient_frontend/sentient-dashboard-house-model.js"),
        {followed,drawTrackedActivity,drawRoomActivity,illustrativeCameraFigure}=await import("/sentient_frontend/sentient-dashboard-house-people.js");
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
      renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-5,5,3.75,-3.75,.1,100);
      cam.position.set(0,5,9);cam.lookAt(0,0,3);
      const uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)}};
      const view={camera:{id:"camera.a"},x:0,z:1,edge:[[-2,4],[0,6],[2,4]]};
      const dim={value:1},F={f:0,fig:figures(20,uni,dim),live:new Lines(200,uni,dim),ground:{at:()=>0},sight:{views:[view]},
        inside:[{id:"room",r:[-2,0,2,3]},{id:"part",of:"room",r:[2,1,3,2]}]};
      const scene=new T.Scene();scene.add(F.fig.mesh,F.live.mesh);
      let time=1000,seen=true;
      const track=followed({now:()=>time,seen:()=>seen,find:()=>({view,f:0,p:[0,3]})});
      const capture=draw=>{
        F.fig.start();F.live.start();draw();F.fig.end();F.live.end();renderer.render(scene,cam);
        const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
        return {figures:F.fig.mesh.geometry.instanceCount,lines:F.live.g.instanceCount,pixels:pixels.reduce((n,v,i)=>n+(i%4!==3&&v>25),0)};
      };
      const live=()=>capture(()=>drawTrackedActivity(F,track.look(),{showsAt:()=>true,middleOf:()=>[0,3],clock:time,calm:true,pulse:.5,colour:[1,.5,.2]}));
      const send=ago=>track.take({people:[{id:"one",camera:"camera.a",at:[.5,.5],ratio:.56,ago}]});
      send(300);const old=live();
      send(0);const fresh=live();
      time+=21;const aged=live();
      seen=false;const off=live();
      const activeRoom=capture(()=>drawRoomActivity(F,F.inside[0],.5,"light",time,true,[.35,1,1]));
      const expiredRoom=capture(()=>drawRoomActivity(F,F.inside[0],4,"light",time,true,[.35,1,1]));
      const watchRoom=capture(()=>drawRoomActivity(F,F.inside[0],5,"watch",time,true,[.35,1,1]));
      renderer.dispose();
      return {old,fresh,aged,off,activeRoom,expiredRoom,watchRoom,liveFallback:illustrativeCameraFigure(true,true,false,false),
        replayFallback:illustrativeCameraFigure(false,true,false,false),replayTracked:illustrativeCameraFigure(false,true,true,false)};
    });
    for(const phase of ["old","aged","activeRoom","watchRoom"]){assert.equal(result[phase].figures,0,phase);assert(result[phase].lines>0&&result[phase].pixels>0,JSON.stringify(result));}
    assert.equal(result.fresh.figures,1);assert(result.fresh.pixels>0);
    assert.equal(result.activeRoom.lines,8);assert.deepEqual(result.off,{figures:0,lines:0,pixels:0});assert.deepEqual(result.expiredRoom,result.off);
    assert.equal(result.liveFallback,false);assert.equal(result.replayFallback,true);assert.equal(result.replayTracked,false);
    console.log("3D evidence actual WebGL",name,JSON.stringify(result));
  },touch));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`moving a camera onto a garden level preserves the visible host on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan=exactGardenFixture();
    plan.places={"camera.back":{room:"house",p:[.5,.6],aim:180,h:2.4,wide:85,far:5,tilt:44}};
    await openLayout(plan);
    const editor=page.locator(".house-editor"), peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
    const click=loc=>touch?loc.tap():loc.click();
    await click(editor.locator("[data-mode=things]"));
    const before=(await peek()).plan;
    const drag=async(from,to)=>{
      const {ox,oy,s}=await peek(),board=await editor.locator("svg.board").boundingBox(),at=([x,z])=>[board.x+ox+x*s,board.y+oy+z*s],a=at(from),b=at(to);
      if(touch){
        const cdp=await page.context().newCDPSession(page);
        await cdp.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x:a[0],y:a[1]}]});
        for(let i=1;i<=5;i++)await cdp.send("Input.dispatchTouchEvent",{type:"touchMove",touchPoints:[{x:a[0]+(b[0]-a[0])*i/5,y:a[1]+(b[1]-a[1])*i/5}]});
        await cdp.send("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
        await cdp.detach();
      }else{
        await page.mouse.move(...a);await page.mouse.down();await page.mouse.move(...b,{steps:5});await page.mouse.up();
      }
    };
    const initial=[3,2.4];
    await drag(initial,[3,6]);
    let saved=(await peek()).plan;
    assert.equal(saved.places["camera.back"].room,"patio","the visible raised patio, not its parent garden rectangle");
    assert.deepEqual(saved.rooms,before.rooms);assert.deepEqual(saved.items,before.items);
    assert.equal((await peek()).undo,1,"one committed drag");
    await click(editor.locator("[data-e=undo]"));
    // Touch input can complete before Chromium dispatches its click event.
    // Wait for one actual undo; never repeat the tap or bypass its handler.
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===0);
    assert.deepEqual((await peek()).plan,before);
    await drag(initial,[3,6]);
    // Move onto the lower level. Both areas share the same parent.
    await drag([3,6],[2,11]);
    saved=(await peek()).plan;
    assert.equal(saved.places["camera.back"].room,"low","the visible lower level");
    // The two committed drags leave two genuine undo entries. A single
    // toolbar tap must remove exactly one even if a native click follows.
    assert.equal((await peek()).undo,2);
    const undoButton=editor.locator("[data-e=undo]"),redoButton=editor.locator("[data-e=redo]");
    if(touch){
      const box=await undoButton.boundingBox(),x=box.x+box.width/2,y=box.y+box.height/2,cdp=await page.context().newCDPSession(page);
      await cdp.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x,y}]});
      await cdp.send("Input.dispatchTouchEvent",{type:"touchMove",touchPoints:[{x:x-18,y}]});
      await cdp.send("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
      await page.waitForTimeout(200);assert.equal((await peek()).undo,2,"a moved touch cannot undo");
      await cdp.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x,y}]});
      await cdp.send("Input.dispatchTouchEvent",{type:"touchCancel",touchPoints:[]});
      await cdp.detach();
      await page.waitForTimeout(200);assert.equal((await peek()).undo,2,"a cancelled touch cannot undo");
    }
    if(touch)await undoButton.tap();else await undoButton.press("Enter");
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===1);
    await page.waitForTimeout(400);
    assert.equal((await peek()).undo,1,"one gesture, one undo");
    assert.equal((await peek()).plan.places["camera.back"].room,"patio");
    if(touch)await redoButton.tap();else await redoButton.click();
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===2);
    await page.waitForTimeout(400);
    assert.deepEqual((await peek()).plan,saved,"one redo, preserving saved geometry");
    await click(editor.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved);
    const kept=await page.evaluate(()=>window.saved.plan);
    assert.deepEqual(kept,saved);
    await openLayout(kept);assert.deepEqual((await peek()).plan,kept);
  },touch));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`moving a garden level carries its furniture without disturbing the other levels on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan={floors:[{id:"f",name:"Ground"}],rooms:[
      {id:"house",name:"House",f:0,r:[0,0,10,4],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,4,12,16],kind:"garden",out:1,ground_colour:"#335522",shape:[[0,0],[1,0],[1,.6],[.6,.6],[.6,1],[0,1]]},
      {id:"patio",name:"Garden",f:0,r:[1,5,7,10],kind:"garden",out:1,of:"yard",up:.6,ground_colour:"#999988"},
      {id:"island",name:"Separate island",f:0,r:[8,12,11,15],kind:"garden",out:1,ground_colour:"#446655"}],
      items:[{id:"bench",kind:"gardenbench",f:0,r:[2,6,3.5,6.6],colour:"#664422"},
        {id:"planter",kind:"raisedplanter",f:0,r:[9,8.5,10.2,9.5],colour:"#995522"},
        {id:"other",kind:"raisedplanter",f:0,r:[9,13,10.2,14],colour:"#aa5522"}],
      openings:[],stairs:[],places:{"camera.back":{room:"patio",p:[.2,.7],aim:180,h:2.4,wide:85,far:5}}};
    await openLayout(plan);
    const editor=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),click=loc=>touch?loc.tap():loc.click();
    const before=(await peek()).plan;
    await click(editor.locator("[data-e=find-layout]"));await editor.locator("[data-find-query]").fill("garden room part");
    const result=editor.locator("[data-find-row]");assert.equal(await result.count(),1);await click(result);
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().sel?.id==="patio");
    const drag=async(from,to)=>{
      const {ox,oy,s}=await peek(),board=await editor.locator("svg.board").boundingBox(),at=([x,z])=>[board.x+ox+x*s,board.y+oy+z*s],a=at(from),b=at(to);
      if(touch){
        const cdp=await page.context().newCDPSession(page);
        await cdp.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x:a[0],y:a[1]}]});
        for(let i=1;i<=5;i++)await cdp.send("Input.dispatchTouchEvent",{type:"touchMove",touchPoints:[{x:a[0]+(b[0]-a[0])*i/5,y:a[1]+(b[1]-a[1])*i/5}]});
        await cdp.send("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});await cdp.detach();
      }else{await page.mouse.move(...a);await page.mouse.down();await page.mouse.move(...b,{steps:5});await page.mouse.up();}
      await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===1);
    };
    await drag([4,7.5],[5,7.5]);
    const after=(await peek()).plan, old=before.rooms.find(r=>r.id==="patio"),moved=after.rooms.find(r=>r.id==="patio"),
      delta=[moved.r[0]-old.r[0],moved.r[1]-old.r[1]], shift=r=>r.map((v,i)=>+(v+delta[i%2]).toFixed(3));
    assert(delta[0]>.5,"actual level translation");
    const expected=structuredClone(before);expected.rooms.find(r=>r.id==="patio").r=shift(old.r);
    expected.items.find(r=>r.id==="bench").r=shift(before.items.find(r=>r.id==="bench").r);
    assert.deepEqual(after.items.find(r=>r.id==="bench").r,expected.items.find(r=>r.id==="bench").r,"bench must travel with the visible patio");
    assert.deepEqual(after,expected,"other ground, furniture, camera, and palettes remain untouched");
    await click(editor.locator("[data-e=undo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===0);
    assert.deepEqual((await peek()).plan,before);
    await click(editor.locator("[data-e=redo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===1);
    assert.deepEqual((await peek()).plan,expected);
    await click(editor.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved);
    const saved=await page.evaluate(()=>window.saved.plan);assert.deepEqual(saved,expected);
    await openLayout(saved);assert.deepEqual((await peek()).plan,expected);
    // Translating the entire irregular garden carries its patio and pieces,
    // but not the independent island in its empty bounding-box recess.
    await click(editor.locator("[data-e=find-layout]"));await editor.locator("[data-find-query]").fill("garden outside");
    assert.equal(await result.count(),1);await click(result);
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().sel?.id==="yard");
    await drag([5,11],[4,11]);
    const all=(await peek()).plan, yard=all.rooms.find(r=>r.id==="yard"),start=expected.rooms.find(r=>r.id==="yard"),by=[yard.r[0]-start.r[0],yard.r[1]-start.r[1]];
    assert(by[0]<-.5,"whole garden moved");
    const every=structuredClone(expected),translate=r=>r.map((v,i)=>+(v+by[i%2]).toFixed(3));
    for(const r of every.rooms.filter(r=>r.id==="yard"||r.of==="yard"))r.r=translate(r.r);
    for(const o of every.items.filter(o=>o.id!=="other"))o.r=translate(o.r);
    assert.deepEqual(all,every,"only attached geometry and supported furniture travel; the separate recess island never moves");
  },touch));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`one terrain survey per garden stair redraw preserves the exact paths on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan=exactGardenFixture();
    plan.items=plan.items.filter(i=>i.kind!=="steps");
    for(let i=0;i<8;i++)plan.items.push({id:"step"+i,name:"Garden steps "+i,kind:"steps",f:0,r:[i*.7,7.45,i*.7+.5,8.7],rail:i%2?"both":"left",...(i%3&&{bend:i%3===1?"diagonal":"curved"})});
    // Count actual internal survey calls and completed editor draw entries in
    // this fixture only; source execution and rendered geometry are unchanged.
    for(const [file,needle,increment] of [
      ["sentient-dashboard-house-ground.js","function survey(home, f) {","globalThis.testSurveys=(globalThis.testSurveys||0)+1;"],
      ["sentient-dashboard-house-editor.js","function draw() {\n    if (!on) return;","globalThis.testDraws=(globalThis.testDraws||0)+1;"]
    ]){
      const source=await fs.readFile(join(root,file),"utf8");assert(source.includes(needle));
      await page.route("**/"+file,route=>route.fulfill({contentType:"text/javascript",body:source.replace(needle,needle+"\n"+increment)}));
    }
    await openLayout(plan);
    const editor=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
    const before=(await peek()).plan;
    await page.evaluate(()=>{window.testSurveys=0;window.testDraws=0;});
    const button=editor.locator("[data-mode=things]");if(touch)await button.tap();else await button.click();
    await page.waitForFunction(()=>window.testDraws>0&&document.querySelector(".house-editor").shadowRoot.querySelector("[data-mode=things]").getAttribute("aria-pressed")==="true");
    const result=await page.evaluate(async()=>{
      const {groundOf,waysOf,outlineOf,railsOf}=await import("/sentient_frontend/sentient-dashboard-house-ground.js");
      const counts={surveys:window.testSurveys,draws:window.testDraws};
      const outer=document.querySelector(".house-editor"),{P,f,s,ox,oy}=outer.editor.peek(),board=outer.shadowRoot.querySelector("svg.board");
      const G=groundOf(P,f),at=([x,z])=>`${ox+x*s} ${oy+z*s}`,line=points=>"M"+points.map(at).join("L"),treads=[],rails=[];
      for(const o of P.items.filter(o=>o.f===f&&o.kind==="steps")){
        const flight=G.flights.find(q=>q.id===o.id)||waysOf(o)[0];
        let path=o.bend?line(outlineOf(flight))+"Z":"";
        for(let i=1;i<4;i++)path+=line([flight.spot(i/4,0),flight.spot(i/4,1)]);
        treads.push(path);
        if(o.rail&&flight.step)rails.push(railsOf(flight).map(way=>line(way.map(([x,,z])=>[x,z]))).join(""));
      }
      return {...counts,treads,rails,actualTreads:[...board.querySelectorAll("path.tread")].map(x=>x.getAttribute("d")),
        actualRails:[...board.querySelectorAll("path.rail")].map(x=>x.getAttribute("d"))};
    });
    console.log("garden terrain redraw",name,{surveys:result.surveys,draws:result.draws,treads:result.treads.length,rails:result.rails.length});
    assert.equal(result.treads.length,8);assert(result.rails.length>=4);
    assert.deepEqual(result.actualTreads,result.treads);assert.deepEqual(result.actualRails,result.rails);
    assert.deepEqual((await peek()).plan,before);
    assert.equal(result.surveys,result.draws,"only one full terrain survey for all garden steps in each draw");
  },touch));

test("new catalogue objects have finite meshes and only explicit package evidence lights a mailbox",async()=>{
  const {FURNITURE,blocksOf,MODEL_HEIGHTS}=await module$("furniture"),{working,tapOf,choices}=await module$("live");
  for(const kind of ["electricmeter","watermeter","printer","router","weatherstation","mailbox","shrub"]){
    const [,w,d]=FURNITURE[kind],blocks=blocksOf({kind,r:[0,0,w,d]});
    assert(blocks.length>=3);assert(blocks.every(b=>b.every(Number.isFinite)),kind);
  }
  for(const kind of ["hedge","gardentree","shrub"]){
    const [,w,d]=FURNITURE[kind],p={kind,r:[0,0,w,d],y:.7};
    const before=blocksOf(p),after=blocksOf({...p,height:2.4});
    assert.equal(before.length,after.length);
    assert(Math.abs(Math.max(...after.map(b=>b[4]))-3.1)<.01,kind);
    assert(MODEL_HEIGHTS[kind]>0);
  }
  const link={kind:"mailbox",id:"binary_sensor.parcel"};
  assert.equal(working(link,"on",{device_class:"package"}),true);
  assert.equal(working(link,"off",{device_class:"package"}),false);
  assert.equal(working(link,"unavailable",{device_class:"package"}),null);
  assert.equal(working(link,"on",{device_class:"door"}),null);
  assert.equal(tapOf(link,"on",{},true),"info");
  assert.equal(tapOf({kind:"router",id:"switch.router"},"on",{},true),"info");
  assert.deepEqual(choices({states:{"binary_sensor.parcel":{attributes:{device_class:"package"}},"binary_sensor.door":{attributes:{device_class:"door"}}}}, {kind:"mailbox"}).map(x=>x.id),["binary_sensor.parcel"]);
  const solar={kind:"solar",r:[0,0,2,1.1]};
  const flat=blocksOf({...solar,tilt:0}),tilted=blocksOf({...solar,tilt:45});
  assert(Math.max(...tilted.map(b=>b[4]))>Math.max(...flat.map(b=>b[4]))+.9);
});

test("on mobile edit plant height and panel tilt, preserve and reopen exact layout",async()=>withPage({width:390,height:844},async({page,openLayout})=>{
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"House",f:0,r:[0,0,10,4],kind:"none"},{id:"garden",name:"Garden",f:0,r:[0,4,10,12],out:1,kind:"garden"}],openings:[],stairs:[],places:{},items:[{id:"hedge",kind:"hedge",f:0,r:[1,5,3,5.7]},{id:"solar",kind:"solar",f:0,r:[4,6,6,7.1]}]};
  await openLayout(plan);
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const initial=(await peek()).plan;
  const find=async words=>{await ed.locator("[data-e=find-layout]").tap();await ed.locator("[data-find-query]").fill(words);await ed.locator("[data-find-row]").first().tap();};
  await find("hedge");assert.equal((await peek()).sel.id,"hedge");
  await ed.locator("[data-fence-height]").fill("2.3");
  await ed.locator("[data-e=set-fence-height]").tap();
  assert.equal((await peek()).plan.items[0].height,2.3);
  await find("solar panels");assert.equal((await peek()).sel.id,"solar");
  await ed.locator("[data-item-tilt]").fill("35");await ed.locator("[data-item-tilt]").dispatchEvent("change");
  assert.equal((await peek()).plan.items[1].tilt,35);
  const saved=(await peek()).plan;
  assert.deepEqual(saved.rooms,initial.rooms);assert.deepEqual(saved.items.map(x=>x.r),initial.items.map(x=>x.r));
  await ed.locator("[data-e=save]").tap();await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
  const stored=await page.evaluate(()=>window.saved.plan);assert.deepEqual(stored,saved);
  await openLayout(stored);assert.deepEqual((await peek()).plan,saved);
},true));


test("explicit appliance meter is evidence, while tap follows actual switch state", async () => {
  const live = await module$("live");
  const link = {id:"switch.washer",kind:"washer",active_watts:10,power_sensor:"sensor.washer_power"};
  assert.equal(live.working(link,"on",{},null,{state:"0.005",attributes:{unit_of_measurement:"kW"}}),false);
  assert.equal(live.working(link,"on",{},null,{state:"0.02",attributes:{unit_of_measurement:"kW"}}),true);
  assert.equal(live.working(link,"on",{},null,{state:"unavailable",attributes:{unit_of_measurement:"W"}}),null);
  assert.equal(live.working(link,"on",{},null,{state:"20",attributes:{unit_of_measurement:"kWh"}}),null);
  assert.equal(live.tapOf(link,"on",{},false),"off");
  assert.equal(live.tapOf({...link,id:"sensor.washer_power"},"20",{},true),"info");
});

test("the real editor saves an appliance reading and threshold without changing its control", async () => withPage({width:1280, height:800}, async ({page, openLayout}) => {
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",name:"Kitchen",f:0,r:[0,0,8,6],kind:"kitchen",area:"cucina"}],openings:[],stairs:[],places:{},items:[{id:"appliance",name:"My washer",kind:"washer",f:0,r:[1,1,1.8,2],device:"switch.kettle"}]};
  await openLayout(plan,{"sensor.kettle_power":{entity_id:"sensor.kettle_power",state:"20",attributes:{friendly_name:"Kettle power",device_class:"power",unit_of_measurement:"W"}}});
  const editor=page.locator(".house-editor");
  await editor.locator("[data-e=find-layout]").click();
  await editor.locator("[data-find-query]").fill("My washer");
  await editor.locator("[data-find-row]").click();
  assert.equal(await editor.locator("[data-s=device]").inputValue(),"switch.kettle");
  await editor.locator("[data-s=power_sensor]").selectOption("sensor.kettle_power");
  await editor.locator("[data-s=active_watts]").fill("25");
  await editor.locator("[data-s=active_watts]").press("Tab");
  await editor.locator("[data-e=save]").click();
  await page.waitForFunction(()=>window.saved);
  const item=await page.evaluate(()=>saved.plan.items.find(row=>row.id==="appliance"));
  assert.deepEqual([item.device,item.power_sensor,item.active_watts],["switch.kettle","sensor.kettle_power",25]);
  await openLayout(await page.evaluate(()=>saved.plan),{"sensor.kettle_power":{entity_id:"sensor.kettle_power",state:"20",attributes:{friendly_name:"Kettle power",device_class:"power",unit_of_measurement:"W"}}});
  assert.deepEqual(await page.evaluate(()=>document.querySelector(".house-editor").editor.peek().plan.items[0].power_sensor),"sensor.kettle_power");
}));

for (const [name, size, touch] of [["desktop keyboard", {width:1280,height:900}, false], ["touch phone", {width:390,height:844}, true]]) {
  test(`searchable house entity fields retain their filters and saved mappings on ${name}`, async () => withPage(size, async ({page,openLayout}) => {
    const plan = {floors:[{id:"f",name:"Ground"}], rooms:[{id:"lounge",name:"Living room",kind:"none",area:"salotto",f:0,r:[0,0,7,5]}],
      items:[{id:"tv",name:"Living room screen",kind:"tv",f:0,r:[1,1,2.2,1.5],device:"media_player.studio_01"}],
      openings:[{id:"window",name:"Garden window",room:"lounge",side:"S",at:.5,w:1,inner:0,blind:"roller"}], stairs:[], places:{}};
    const states = Object.fromEntries([
      ...Array.from({length:260}, (_, i) => entity(`switch.wall_${i}`, "off", {friendly_name:`Wall switch ${i}`})),
      ...Array.from({length:180}, (_, i) => entity(`sensor.wall_power_${i}`, "0", {friendly_name:`Wall meter ${i}`,device_class:"power",unit_of_measurement:"W"})),
      entity("media_player.studio_01", "off", {friendly_name:"Télévision Média",device_class:"tv"}),
      entity("media_player.den_02", "off", {friendly_name:"Télévision Média",device_class:"tv"}),
      entity("switch.hidden_tv", "off", {friendly_name:"Télévision Média"}),
      entity("sensor.den_meter", "20", {friendly_name:"Écran puissance",device_class:"power",unit_of_measurement:"kW"}),
      entity("sensor.den_energy", "25", {friendly_name:"Écran puissance",device_class:"energy",unit_of_measurement:"kWh"}),
      entity("script.den_start", "off", {friendly_name:"Allumer écran"}),
      entity("binary_sensor.garden_window", "off", {friendly_name:"Capteur Véranda",device_class:"window"}),
      entity("cover.garden_roller", "open", {friendly_name:"Volet Véranda",device_class:"blind"}),
    ]);
    const registry = {"media_player.studio_01":{area_id:"salotto"},"media_player.den_02":{area_id:"cucina"},
      "switch.hidden_tv":{hidden_by:"user"}};
    await openLayout(plan,states,registry);
    const editor = page.locator(".house-editor"), dialog = editor.locator("dialog.entity-picker"), input = dialog.locator("input[type=search]"),
      results = dialog.locator("[data-choice]"), activate = (locator) => touch ? locator.tap() : locator.click();
    const peek = () => page.evaluate(() => document.querySelector(".house-editor").editor.peek().plan);
    const find = async (text) => {
      await activate(editor.locator("[data-e=find-layout]"));
      await editor.locator("[data-find-query]").fill(text);
      await activate(editor.locator("[data-find-row]"));
    };
    const search = (field) => activate(editor.locator(`[data-entity-search="${field}"]`));
    const value = (field) => editor.locator(`select[data-s="${field}"]`).inputValue();
    const pick = async (field, query) => {
      await search(field);
      await input.fill(query);
      await activate(results);
    };
    await find("Living room screen");
    const before = await peek();
    await page.evaluate(() => {
      window.entityEdits = [];
      document.querySelector(".house-editor").shadowRoot.addEventListener("change", (event) => {
        if (event.target.matches(".entity-control select")) entityEdits.push([event.target.dataset.s,event.target.value]);
      });
    });

    assert.equal(await value("device"),"media_player.studio_01");
    assert(await editor.locator("select[data-s=device] option").count()>400);
    await search("device");
    assert.equal(await results.count(),60);
    assert.equal(await results.nth(0).textContent(),"Find it by itself");
    assert.equal(await results.nth(1).textContent(),"None");
    assert.match(await results.nth(2).textContent(),/media_player\.studio_01/,"the suggested match stays first among entities");
    await activate(dialog.getByRole("button",{name:"More entities"}));
    assert.equal(await results.count(),120);
    await input.fill("script.den_start");
    assert.equal(await results.count(),0,"starter scripts are excluded from Works with");
    assert.equal(await dialog.getByText("No matching entities").isVisible(),true);
    await input.fill("TELEVISION MEDIA");
    assert.equal(await results.count(),2,"accent-insensitive names match both eligible TVs");
    assert.match(await results.nth(0).textContent(),/media_player\.studio_01.*Living room/);
    assert.match(await results.nth(1).textContent(),/media_player\.den_02.*Kitchen/);
    assert.equal(await results.nth(0).getAttribute("aria-current"),"true");
    await page.setViewportSize({...size,width:size.width-10});
    assert.equal(await value("device"),"media_player.studio_01");
    if(touch)await activate(dialog.getByRole("button",{name:"Cancel"}));else await input.press("Escape");
    assert.equal(await dialog.isVisible(),false);
    assert.deepEqual(await peek(),before);
    assert.equal(await editor.locator("[data-e=save]").isEnabled(),false);

    await pick("device","None");
    assert.equal((await peek()).items[0].undevice,1);
    await pick("device","Find it by itself");
    assert.equal(await value("device"),"");
    await search("device");
    await input.fill("MEDIA_PLAYER.DEN_02");
    if (touch) await activate(results);
    else {
      await input.press("ArrowDown");
      assert.equal(await page.evaluate(()=>document.querySelector(".house-editor").shadowRoot.activeElement?.dataset.choice),"0");
      await results.press("ArrowUp");
      await input.press("Enter");
      assert.equal(await value("device"),"","navigating the search has not set a device");
      await results.press("Enter");
    }
    assert.equal(await value("device"),"media_player.den_02");
    assert.equal(await page.evaluate(()=>document.querySelector(".house-editor").shadowRoot.activeElement?.dataset.entitySearch),"device");

    await search("power_sensor");
    await input.fill("ECRAN PUISSANCE");
    assert.equal(await results.count(),1,"energy units are excluded from the power meter list");
    assert.match(await results.textContent(),/sensor\.den_meter/);
    await activate(results);
    await pick("start","allumer ecran");
    assert.equal(await value("start"),"script.den_start");

    await find("Garden window");
    await pick("sensor","capteur veranda");
    await pick("cover","volet veranda");
    const chosen = await peek();
    assert.deepEqual(chosen.items[0],{...before.items[0],device:"media_player.den_02",start:"script.den_start",power_sensor:"sensor.den_meter",active_watts:5});
    assert.deepEqual(chosen.openings[0],{...before.openings[0],sensor:"binary_sensor.garden_window",cover:"cover.garden_roller"});
    assert.deepEqual(await page.evaluate(()=>entityEdits),[["device","none"],["device",""],["device","media_player.den_02"],
      ["power_sensor","sensor.den_meter"],["start","script.den_start"],["sensor","binary_sensor.garden_window"],["cover","cover.garden_roller"]]);
    assert.deepEqual(await page.evaluate(()=>calls),[]);
    await activate(editor.locator("[data-e=save]"));
    await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    const saved = await page.evaluate(()=>window.saved.plan);
    assert.deepEqual(saved,chosen);

    const {"media_player.den_02": unavailable, ...remaining} = states;
    assert(unavailable);
    await openLayout(saved,remaining,registry);
    await find("Living room screen");
    assert.equal(await value("device"),"media_player.den_02","a saved unavailable ID remains selected");
    await search("device");
    await input.fill("den_02");
    assert.equal(await results.getAttribute("aria-current"),"true");
    assert.deepEqual(await peek(),saved);
  },touch));
}

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`measured garden slope saves and renders continuous heights on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan={floors:[{id:"f",name:"Ground"}],rooms:[{id:"house",name:"House",f:0,r:[0,0,6,4],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,4,6,10],kind:"garden",out:1,ground_colour:"#446633",shape:[[0,0],[1,0],[1,1],[.25,1],[0,.7]]}],
      openings:[],stairs:[],items:[],places:{}};
    await openLayout(plan);
    const editor=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),click=loc=>touch?loc.tap():loc.click();
    const before=(await peek()).plan;
    await click(editor.locator("[data-e=find-layout]"));await editor.locator("[data-find-query]").fill("garden outside");
    await click(editor.locator("[data-find-row]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().sel?.id==="yard");
    await click(editor.locator("details:has([data-slope-axis]) summary"));
    await editor.locator("[data-slope-axis]").selectOption("z");
    const end=editor.locator("[data-slope-end]");await end.fill("1.2");await end.press("Tab");
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.find(r=>r.id==="yard").slope?.end===1.2);
    const wanted=structuredClone(before),yard=wanted.rooms.find(r=>r.id==="yard");yard.up=0;yard.slope={axis:"z",end:1.2};
    assert.deepEqual((await peek()).plan,wanted);
    await click(editor.locator("[data-e=undo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===1);
    assert.equal((await peek()).plan.rooms.find(r=>r.id==="yard").slope.end,.4);
    await click(editor.locator("[data-e=redo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===2);
    assert.deepEqual((await peek()).plan,wanted);
    await click(editor.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved);
    const kept=await page.evaluate(()=>window.saved.plan);assert.deepEqual(kept,wanted);
    await openLayout(kept);assert.deepEqual((await peek()).plan,wanted);
    const result=await page.evaluate(async plan=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {groundOf}=await import("/sentient_frontend/sentient-dashboard-house-ground.js"),
        {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
      const home={...plan,lamps:[],cameras:[],things:[],contacts:[]},G=groundOf(home,0);
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-10,10,7.5,-7.5,.1,100);cam.position.set(10,15,14);cam.lookAt(3,0,6);
      const uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},
        uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
      const F=buildFloor(home,0,uni),scene=new T.Scene();F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);
      renderer.render(scene,cam);const pix=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pix);
      const pos=F.mesh.geometry.attributes.position,normal=F.mesh.geometry.attributes.normal;let slopes=0,wrong=0;
      for(let i=0;i<pos.count;i++)if(normal.getY(i)>.9&&normal.getZ(i)<-.1){slopes++;if(Math.abs(pos.getY(i)-(pos.getZ(i)-4)*.2+.007)>.001)wrong++;}
      renderer.dispose();
      return {heights:[G.at(3,4.5),G.at(3,7),G.at(3,9.5)],slopes,wrong,pixels:pix.some((v,i)=>i%4!==3&&v>25)};
    },kept);
    assert(result.heights.every((v,i)=>Math.abs(v-[.1,.6,1.1][i])<1e-8));assert(result.slopes>100&&result.wrong===0&&result.pixels,JSON.stringify(result));
  },touch));

test("continuous garden heights descend across an irregular outline without changing adjoining flat levels",async()=>{
  const {groundOf,surfaceNormal,surfaceRayHit}=await module$("ground");
  const home={rooms:[{id:"house",f:0,r:[0,0,8,3]},
    {id:"garden",f:0,r:[0,3,8,11],out:1,up:1,shape:[[0,0],[1,0],[1,1],[.3,1],[0,.7]],slope:{axis:"x",end:-1}},
    {id:"patio",f:0,r:[2,6,4,8],of:"garden",out:1,up:.5}],items:[]};
  const G=groundOf(home),height=(x,z,v)=>assert(Math.abs(G.at(x,z)-v)<1e-8,[x,z,G.at(x,z),v]);
  height(1,5,.75);height(7,5,-.75);height(3,7,.5);height(8,5,-1);height(8.001,5,0);
  assert.deepEqual(surfaceNormal(G.owner(3,7)),[0,1,0]);
  const n=surfaceNormal(G.owner(1,5));assert(n[0]>0&&n[1]>.9&&n[2]===0);
  const ray=surfaceRayHit(G,[7,4,5],[0,-1,0]);assert.equal(ray.room.id,"garden");assert(Math.abs(ray.point[1]+.75)<1e-8);
  const patio=surfaceRayHit(G,[3,4,7],[0,-1,0]);assert.equal(patio.room.id,"patio");assert.equal(patio.point[1],.5);
  assert.equal(surfaceRayHit(G,[.5,4,10.9],[0,-1,0]),null,"do not select the empty concave recess");
  assert.equal(groundOf({rooms:[{id:"legacy",f:0,r:[0,0,3,3],out:1,up:.5}],items:[]}).at(1,1),.5);
});


for (const [device, size, touch] of [["desktop", {width:1280,height:900}, false], ["tablet", {width:900,height:1000}, true]]) test(`room status excludes a light but still keeps individual control on ${device}`, async () => withPage(size, async ({page,open,openLayout}) => {
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"kitchen",name:"Kitchen",f:0,r:[0,0,8,6],kind:"kitchen",area:"cucina"}],openings:[],stairs:[],items:[],places:{},room_status_excluded:["light.cucina"]};
  await open(true);
  await page.evaluate(plan=>{settings.house={plan};for(const notify of subscribers)notify();},plan);
  await page.waitForFunction(() => card._settings.settings.house.plan?.room_status_excluded?.includes("light.cucina"));
  await page.evaluate(()=>card._nav.querySelector("[data-house]").click());
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().calls > 0);
  const button=selector=>page.evaluate(selector=>inHouse(selector).click(),selector);
  await button("[data-fold]");
  await page.waitForFunction(() => !card._house.inspect().shut);
  await page.waitForFunction(()=>!!inHouse('#tags .room[data-look="kitchen"]'));
  assert.equal(await page.evaluate(()=>inHouse('#tags .room[data-look="kitchen"] i')?.textContent || ""),"","excluded lit nightlight does not show a room brightness level");
  await button('#tags .room[data-look="kitchen"]');
  await page.waitForFunction(() => card._house.inspect().focus === "Kitchen");
  assert(await page.evaluate(() => !!inHouse('[data-dim="light.cucina"]')),"individual light control remains visible");
  assert.equal(await page.evaluate(() => calls.filter(c=>c[2]==="light.cucina").length),0);
  await openLayout(plan);
  const ed=page.locator(".house-editor");
  await ed.locator("[data-e=find-layout]").click();
  await ed.locator("[data-find-query]").fill("Cucina");
  await ed.locator("[data-find-row]").filter({hasText:"Cucina"}).first().click();
  const check=ed.locator('[data-rule=room_status_excluded]');
  assert.equal(await check.isChecked(),true);
  await (touch?check.tap():check.click());
  const kept=await page.evaluate(()=>document.querySelector(".house-editor").editor.peek().plan);
  assert.equal(kept.room_status_excluded,undefined,"toggle can restore participation");
  await (touch?ed.locator("[data-e=save]").tap():ed.locator("[data-e=save]").click());
  await page.waitForFunction(()=>window.saved);
  const saved=await page.evaluate(()=>window.saved.plan);
  assert.equal(saved.room_status_excluded,undefined);
}, touch));

test("main 3D shows measured wind and power without switching lenses or guessing missing values", async () => withPage({width:1280,height:900}, async ({page,open}) => {
  await open(true); await alive(page);
  await page.waitForFunction(() => card._settings.settings.house.tariff);
  await page.evaluate(()=>{window.energyReport={enabled:true,device_data_available:true,device_total_kwh:1.25,up_to:"09:00"};});
  await page.evaluate(()=>card._nav.querySelector("[data-house]").click());
  await page.waitForFunction(() => card._house?.showing && !inHouse("#power-now").hidden);
  await page.waitForFunction(()=>!inHouse("#energy-today").hidden);
  assert.match(await page.evaluate(()=>inHouse("#energy-today").textContent), /1\.25 kWh.*09:00/);
  assert.match(await page.evaluate(()=>inHouse("#power-now").textContent), /2(?:\.0)? kW/);
  await page.evaluate(() => {
    const id="weather.home"; card._profile.weather=[id];
    card.hass={...card._hass,states:{...card._hass.states,[id]:{entity_id:id,state:"sunny",attributes:{wind_speed:7.2,wind_speed_unit:"mph"}}}};
  });
  await page.waitForFunction(()=>!inHouse("#wind").hidden && inHouse("#wind").textContent.includes("7.2 mph"));
  await page.evaluate(() => {
    const id="weather.home", p="sensor.kettle";
    card.hass={...card._hass,states:{...card._hass.states,[id]:{...card._hass.states[id],state:"unavailable"},[p]:{...card._hass.states[p],state:"unavailable"}}};
  });
  await page.waitForFunction(()=>inHouse("#wind").hidden && inHouse("#power-now").hidden);
}));

test("house-only floor card opens the selected real floor, with a bounded embedded height", async () => withPage({width:1280,height:800}, async ({page,open}) => {
  await open(true);
  await page.evaluate((home) => {
    card.remove(); subscribers.length = 0;
    connectHome(home,true,{});
    const hass=card._hass; card.remove();
    window.card=document.createElement("sentient-house-card");
    card.setConfig({house_view:"interior",house_floor:"Upstairs",house_height:640});
    document.body.append(card); card.hass=hass;
  },makeHome());
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().calls > 0 && card._house.inspect().visibleFloors.join() === "1");
  const view = await page.evaluate(() => ({...card._house.inspect(),height:card.getBoundingClientRect().height}));
  assert.equal(view.shut,false);
  assert.deepEqual(view.visibleFloors,[1]);
  assert.equal(view.height,640);
  await page.evaluate(() => inHouse("[data-fold]").click());
  await page.waitForFunction(() => card._house.inspect().visibleFloors.join() === "0,1");
  assert.deepEqual(await page.evaluate(() => card._house.inspect().visibleFloors),[0,1]);
}));

for (const touch of [false,true]) test("technical equipment opens actual details without switching: " + (touch ? "phone" : "desktop"), async () => withPage(touch ? {width:390,height:844} : {width:1280,height:800}, async ({page,open}) => {
  await open(false);
  await page.evaluate(() => {
    card.remove(); subscribers.length=0;
    const last=new Date().toISOString(), rack={entity_id:"switch.rack",state:"on",attributes:{friendly_name:"Network rack"},last_changed:last,last_updated:last};
    const home={states:{[rack.entity_id]:rack},entities:{[rack.entity_id]:{entity_id:rack.entity_id,area_id:"study"}},
      areas:{study:{area_id:"study",name:"Study",floor_id:"down"}},floors:{down:{floor_id:"down",name:"Downstairs",level:0}}};
    connectHome(home,true,{view:"house",house_view:"interior"});
    settings.house.plan={floors:[{id:"down",name:"Downstairs"}],rooms:[{id:"study",area:"study",name:"Study",kind:"none",f:0,r:[0,0,4,4]}],openings:[],stairs:[],places:{},
      items:[{id:"tech-rack",kind:"rack",f:0,r:[.6,.5,1.2,1.1],device:rack.entity_id}]};
    window.info=[]; card.addEventListener("hass-more-info",e=>info.push(e.detail.entityId));
  });
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().calls > 0 && card._house.inspect().works.some(r=>r.id==="switch.rack"));
  await page.evaluate(() => {inHouse("[data-lens-to=more]").click();inHouse("[data-tool=technical]").click();});
  await page.waitForFunction(() => card._house.inspect().rows.some(r=>r.id==="switch.rack"));
  const selector=await page.evaluate(()=> '[data-row="'+card._house.inspect().rows.findIndex(r=>r.id==="switch.rack")+'"]');
  const point = await page.evaluate((selector)=> {
    const node=inHouse(selector); node.scrollIntoView({block:"nearest",inline:"nearest"});
    const rect=node.getBoundingClientRect(); return {x:rect.left+rect.width/2,y:rect.top+rect.height/2,w:rect.width,h:rect.height};
  },selector);
  assert(point.w>0 && point.h>0 && point.x>0 && point.y>0,"technical row is visible and actionable");
  await (touch ? page.touchscreen.tap(point.x,point.y) : page.mouse.click(point.x,point.y));
  assert.deepEqual(await page.evaluate(()=>info),["switch.rack"]);
  assert.deepEqual(await page.evaluate(()=>calls),[]);
  await page.evaluate((selector)=> {const b=inHouse(selector); b.dispatchEvent(new PointerEvent("pointerdown",{bubbles:true,clientX:0,clientY:0}));b.dispatchEvent(new PointerEvent("pointermove",{bubbles:true,clientX:30,clientY:0}));b.dispatchEvent(new MouseEvent("click",{bubbles:true,detail:1}));},selector);
  assert.deepEqual(await page.evaluate(()=>calls),[]);
  assert.deepEqual(await page.evaluate(()=>info),["switch.rack"], "scrolling past equipment must not open it again");
},touch));


for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`canonical angled wall mesh draws a real aperture in Chromium on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    // Load the real frontend modules from the normal editor test server.
    // The polygon renderer foundation is not yet exposed by layout editing.
    await openLayout(exactGardenFixture());
    const result=await page.evaluate(async()=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {interiorFloorGeometry,polygonWallPanels,polygonMeshData}=await import("/sentient_frontend/sentient-dashboard-house-polygons.js");
      const rooms=[{id:"a",f:0,r:[0,0,4,4],shape:[[0,0],[1,0],[0,1]]},{id:"b",f:0,r:[0,0,4,4],shape:[[1,0],[1,1],[0,1]]}];
      const G=interiorFloorGeometry({rooms},0),door={id:"door",room:"a",edge:1,at:.5,w:1,door:1};
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
      const gl=renderer.getContext(),camera=new T.PerspectiveCamera(60,320/240,.03,20);camera.position.set(1,1,1);camera.lookAt(3,1,3);
      const draw=open=>{
        const data=polygonMeshData(G,polygonWallPanels(G,open?[door]:[])),geometry=new T.BufferGeometry();
        geometry.setAttribute("position",new T.Float32BufferAttribute(data.vertices,3));geometry.setAttribute("normal",new T.Float32BufferAttribute(data.normals,3));geometry.setIndex(data.indices);
        const mats=[0x111122,0x77bbee,0xaa4411,0x447733].map(colour=>new T.MeshBasicMaterial({color:colour,side:T.DoubleSide}));
        for(const face of data.faces)geometry.addGroup(face.start,face.count,face.kind==="floor"||face.kind==="ceiling"?0:face.room==="a"?1:face.room==="b"?2:3);
        const mesh=new T.Mesh(geometry,mats),scene=new T.Scene();scene.add(mesh);renderer.render(scene,camera);
        const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
        const ray=new T.Raycaster(camera.position.clone(),new T.Vector3(1,0,1).normalize(),0,2.5);
        const hit=ray.intersectObject(mesh).length;
        geometry.dispose();mats.forEach(m=>m.dispose());return {pixels,hit};
      };
      const closed=draw(false),open=draw(true);renderer.dispose();
      return {closed:closed.hit,open:open.hit,changed:open.pixels.reduce((n,v,i)=>n+(i%4!==3&&v!==closed.pixels[i]),0),visible:open.pixels.some((v,i)=>i%4!==3&&v>25)};
    });
    assert(result.closed>0&&result.open===0&&result.changed>500&&result.visible,JSON.stringify(result));
    console.log("actual angled wall mesh and door aperture",name,result);
  },touch));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`primary cutaway renderer previews a diagonal partition on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    await openLayout(exactGardenFixture());
    const result=await page.evaluate(async()=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
      const base={floors:[{id:"f",name:"Ground"}],rooms:[{id:"a",name:"A",f:0,r:[0,0,4,4],shape:[[0,0],[1,0],[0,1]],kind:"none",own:1,
        floor:{is:"plain",colour:"#444466"}},{id:"b",name:"B",f:0,r:[0,0,4,4],shape:[[1,0],[1,1],[0,1]],kind:"none",own:1,
        floor:{is:"plain",colour:"#665544"}}],openings:[],stairs:[],items:[],lamps:[],cameras:[],things:[],contacts:[]};
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-5,5,3.75,-3.75,.1,100);cam.position.set(5,7,8);cam.lookAt(2,0,2);
      const uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},
        uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
      const F=buildFloor(base,0,uni,{polygonPreview:true}),scene=new T.Scene();F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);
      renderer.render(scene,cam);const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      const pos=F.mesh.geometry.attributes.position,norm=F.mesh.geometry.attributes.normal;let wall=0,wrong=0;
      for(let i=0;i<pos.count;i++)if(Math.abs(norm.getX(i))>.6&&Math.abs(norm.getZ(i))>.6&&Math.abs(norm.getY(i))<.01){
        wall++;if(Math.abs(Math.abs(pos.getX(i)+pos.getZ(i)-4)-.09/Math.sqrt(2))>.002)wrong++;
      }
      let rejected=false;try{buildFloor({...base,openings:[{id:"bad",room:"a",edge:1,at:.5,w:1}]},0,uni,{polygonPreview:true});}catch(e){rejected=String(e).includes("Unsupported angled-floor preview");}
      renderer.dispose();return {wall,wrong,rejected,pixels:pixels.some((v,i)=>i%4!==3&&v>25)};
    });
    assert(result.wall>100&&result.wrong===0&&result.rejected&&result.pixels,JSON.stringify(result));
    console.log("normal cutaway renderer angled preview",name,result);
  },touch));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`editor saves and renders a real constrained angled partition on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan={floors:[{id:"f",name:"Ground"}],rooms:[{id:"a",name:"Blank hall",f:0,r:[0,0,4,4],kind:"none",own:1,floor:{is:"plain",colour:"#444466"}},
      {id:"hall",name:"Other hall",f:0,r:[4,0,6,4],kind:"none",own:1},
      {id:"yard",name:"Garden",f:0,r:[0,4,6,10],kind:"garden",out:1,up:0,slope:{axis:"z",end:1.2},ground_colour:"#446633",shape:[[0,0],[1,0],[1,1],[.25,1],[0,.7]]}],openings:[{id:"door",name:"Door",room:"hall",side:"E",at:.5,w:1,door:1}],
      stairs:[],items:[{id:"chair",kind:"chair",f:0,r:[4.5,1,5,2]}],places:{}};
    await openLayout(plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),click=loc=>touch?loc.tap():loc.click();
    const original=(await peek()).plan;
    await click(ed.locator("[data-e=find-layout]"));await ed.locator("[data-find-query]").fill("Blank hall");
    await click(ed.locator("[data-find-row]").first());
    await click(ed.locator(touch?"[data-e=angle-1]":"[data-e=angle-0]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.length===4);
    const split=(await peek()).plan,a=split.rooms.find(r=>r.id==="a"),b=split.rooms.find(r=>r.angle_pair==="a"&&r.id!=="a");
    assert.deepEqual(a.shape,touch?[[0,0],[1,0],[1,1]]:[[0,0],[1,0],[0,1]]);assert.deepEqual(b.shape,touch?[[0,0],[1,1],[0,1]]:[[1,0],[1,1],[0,1]]);
    assert.deepEqual(split.items,original.items);assert.deepEqual(split.openings,original.openings);assert.deepEqual(split.rooms.find(r=>r.id==="yard"),original.rooms.find(r=>r.id==="yard"));
    assert.equal(await ed.locator("[data-e=angle-remove]").count(),1);
    await click(ed.locator("[data-e=undo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===0);
    assert.deepEqual((await peek()).plan,original);
    await click(ed.locator("[data-e=redo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===1);
    assert.deepEqual((await peek()).plan,split);
    await click(ed.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved);
    const kept=await page.evaluate(()=>window.saved.plan);assert.deepEqual(kept,split);
    await openLayout(kept);assert.deepEqual((await peek()).plan,split);
    const result=await page.evaluate(async({plan,touch})=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js"),
        {buildFloor,shellOf,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
      const home={...plan,lamps:[],cameras:[],things:[],contacts:[],hidden:[]};
      const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-5,5,3.75,-3.75,.1,100);cam.position.set(5,7,8);cam.lookAt(2,0,2);
      const uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
      const F=buildFloor(home,0,uni),scene=new T.Scene();F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);
      renderer.render(scene,cam);const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      const pos=F.mesh.geometry.attributes.position,norm=F.mesh.geometry.attributes.normal;let wall=0,wrong=0;
      // Only assess the partition inside its original room. The separate irregular garden edge also has diagonal vertical faces.
      for(let i=0;i<pos.count;i++)if(Math.abs(norm.getX(i))>.6&&Math.abs(norm.getZ(i))>.6&&Math.abs(norm.getY(i))<.01&&pos.getY(i)>.1&&pos.getX(i)>.1&&pos.getX(i)<3.9&&pos.getZ(i)>.1&&pos.getZ(i)<3.9){
        if(Math.abs(Math.abs(touch?pos.getX(i)-pos.getZ(i):pos.getX(i)+pos.getZ(i)-4)-.09/Math.sqrt(2))<.002)wall++;else wrong++;
      }
      const shell=shellOf(home,0,uni,F);
      renderer.dispose();return {wall,wrong,door:F.openings.some(o=>o.id==="door"),shell:!!shell,heights:[F.ground.at(3,4.5),F.ground.at(3,7),F.ground.at(3,9.5)],pixels:pixels.some((v,i)=>i%4!==3&&v>25)};
    },{plan:kept,touch});
    assert(result.wall>100&&result.wrong===0&&result.door&&result.shell&&result.pixels,JSON.stringify(result));
    assert(result.heights.every((v,i)=>Math.abs(v-[.1,.6,1.1][i])<1e-8),"angled floor preserves continuous garden heights");
    await click(ed.locator("[data-e=find-layout]"));await ed.locator("[data-find-query]").fill("Blank hall");
    await click(ed.locator("[data-find-row]").first());
    await click(ed.locator("[data-e=angle-remove]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.length===3);
    assert.deepEqual((await peek()).plan,original);
    await click(ed.locator("[data-e=undo]"));await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().undo===0);
    assert.deepEqual((await peek()).plan,split);
    await click(ed.locator("[data-mode=doors]"));assert.equal(await ed.locator("[data-e=door]").count(),0);
        console.log("persisted angle cutaway",name,result);
  },touch));

test("saved angled floor opens in the actual dashboard and selects each distinct room", async () => withPage({width:1280,height:900}, async ({page,open}) => {
  const plan={floors:[{id:"f",name:"Ground"}],rooms:[
    {id:"a",name:"First triangle",f:0,r:[0,0,4,4],kind:"none",own:1,angle_pair:"a",shape:[[0,0],[1,0],[0,1]]},
    {id:"b",name:"Second triangle",f:0,r:[0,0,4,4],kind:"none",own:1,angle_pair:"a",shape:[[1,0],[1,1],[0,1]]},
    {id:"hall",name:"Other hall",f:0,r:[4,0,6,4],kind:"none",own:1},
    {id:"yard",name:"Garden",f:0,r:[0,4,6,10],kind:"garden",out:1,up:0,slope:{axis:"z",end:1.2}}],
    openings:[{id:"door",room:"hall",side:"E",at:.5,w:1,door:1,name:"Door"}],stairs:[],items:[],places:{}};
  await open(true);
  await page.evaluate(plan=>{settings.house={plan};for(const notify of subscribers)notify();},plan);
  await page.waitForFunction(()=>card._settings.settings.house.plan?.rooms.some(r=>r.angle_pair==="a"));
  await page.evaluate(()=>card._nav.querySelector("[data-house]").click());
  await page.waitForFunction(()=>card._house?.showing&&card._house.inspect().calls>0);
  await page.evaluate(()=>inHouse("[data-fold]").click());
  await page.waitForFunction(()=>!card._house.inspect().shut&&inHouse('#tags .room[data-look="a"]')&&inHouse('#tags .room[data-look="b"]'));
  const points=await page.evaluate(()=>["a","b"].map(id=>inHouse('#tags .room[data-look="'+id+'"]')._p));
  assert.notDeepEqual(points[0],points[1],"actual room labels are not piled on the original rectangle centre");
  await page.evaluate(()=>inHouse('#tags .room[data-look="a"]').click());
  await page.waitForFunction(()=>card._house.inspect().focus==="First triangle");
  assert.equal(await page.evaluate(()=>calls.length),0,"opening a room does not switch a device");
}));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`ordinary angled rooms furnish and preserve only contained pieces on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan={floors:[{id:"f",name:"Ground"}],rooms:[{id:"a",name:"Blank study",f:0,r:[0,0,4,4],kind:"study",own:1,floor:{is:"plain",colour:"#444466"}},
      {id:"hall",name:"Other hall",f:0,r:[4,0,6,4],kind:"none",own:1}],
      openings:[{id:"door",name:"Door",room:"hall",side:"E",at:.5,w:1,door:1}],stairs:[],
      items:[{id:"original",kind:"chair",f:0,r:[4.5,1,5,2],colour:"#665544"}],places:{}};
    await openLayout(plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),click=loc=>touch?loc.tap():loc.click();
    const before=(await peek()).plan;
    await click(ed.locator("[data-e=find-layout]"));await ed.locator("[data-find-query]").fill("Blank study");
    await click(ed.locator("[data-find-row]").first());
    await click(ed.locator("[data-e=angle-0]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.length===3);
    assert.equal((await peek()).plan.rooms.find(r=>r.id==="a").kind,"study");
    await click(ed.locator("[data-e=angle-furnish]"));
    await ed.locator("[data-catalogue-query]").fill("chair");
    await click(ed.locator("[data-add=chair]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.items.length===2);
    let item=(await peek()).plan.items.find(i=>i.id!=="original");
    assert.equal(item.undevice,1);
    const originalAdded=structuredClone(item);
    for(const [key,val] of [["x","2"],["z","2"],["w",".6"],["d",".6"]])await ed.locator(`[data-angle-item=${key}]`).fill(val);
    await click(ed.locator("[data-e=angle-place]"));
    assert.deepEqual((await peek()).plan.items.find(i=>i.id===item.id),originalAdded,"crossing the partition never changes the piece");
    for(const [key,val] of [["x","1"],["z","1"],["w",".6"],["d",".6"]])await ed.locator(`[data-angle-item=${key}]`).fill(val);
    await click(ed.locator("[data-e=angle-place]"));
    await page.waitForFunction(id=>document.querySelector(".house-editor").editor.peek().plan.items.find(i=>i.id===id).r[0]===.7,item.id);
    await click(ed.locator("[data-e=angle-turn]"));
    await page.waitForFunction(id=>document.querySelector(".house-editor").editor.peek().plan.items.find(i=>i.id===id).turn===1,item.id);
    await ed.locator("[data-item-tint]").fill("#336677");
    await page.waitForFunction(id=>document.querySelector(".house-editor").editor.peek().plan.items.find(i=>i.id===id).colour==="#336677",item.id);
    item=(await peek()).plan.items.find(i=>i.id===item.id);
    assert.deepEqual(item.r,[.7,.7,1.3,1.3]);
    const painted=structuredClone(item);
    await click(ed.locator("[data-e=undo]"));
    await page.waitForFunction(id=>!document.querySelector(".house-editor").editor.peek().plan.items.find(i=>i.id===id).colour,item.id);
    await click(ed.locator("[data-e=redo]"));
    await page.waitForFunction(id=>document.querySelector(".house-editor").editor.peek().plan.items.find(i=>i.id===id).colour==="#336677",item.id);
    assert.deepEqual((await peek()).plan.items.find(i=>i.id===item.id),painted);
    const other=(await peek()).plan.rooms.find(r=>r.angle_pair==="a"&&r.id!=="a");
    await click(ed.locator(`[data-angle-room="${other.id}"]`));await ed.locator("[data-catalogue-query]").fill("chair");await click(ed.locator("[data-add=chair]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.items.length===3);
    const second=(await peek()).plan.items.find(i=>i.id!=="original"&&i.id!==item.id);
    assert(second.r[0]+second.r[1]>4,"other triangle gets its own furniture");
    assert.deepEqual((await peek()).plan.items.find(i=>i.id==="original"),before.items[0]);
    const split=(await peek()).plan;
    await click(ed.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved);
    const kept=await page.evaluate(()=>window.saved.plan);assert.deepEqual(kept,split);
    await openLayout(kept);assert.deepEqual((await peek()).plan,split);
    const result=await page.evaluate(async ({plan,id,otherId,secondId})=>{
      const {angledFurnitureRoom,diagonalPairs}=await import("/sentient_frontend/sentient-dashboard-house-polygons.js"),
        {T}=await import("/sentient_frontend/vendor/three-r170.js"),{buildFloor,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
      const home={...plan,lamps:[],cameras:[],things:[],contacts:[]},
        uni={uRes:{value:new T.Vector2(320,240)},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:80},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}},
        renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
      renderer.setSize(320,240,false);
      const gl=renderer.getContext(),cam=new T.OrthographicCamera(-5,5,3.75,-3.75,.1,100);cam.position.set(5,7,8);cam.lookAt(2,0,2);
      const draw=source=>{
        const F=buildFloor(source,0,uni),scene=new T.Scene();F.shine([0,1,0],Infinity);F.u.uSun.value.set(.7,.7,.7);scene.add(F.mesh);
        renderer.render(scene,cam);const pixels=new Uint8Array(320*240*4);gl.readPixels(0,0,320,240,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
        return {pixels,mesh:F.mesh.geometry.attributes.position.count};
      };
      const full=draw(home),bare=draw({...home,items:home.items.filter(i=>i.id==="original")});renderer.dispose();
      return {valid:diagonalPairs(home,0).ok,room:angledFurnitureRoom(home,plan.items.find(i=>i.id===id))?.id,
        second:angledFurnitureRoom(home,plan.items.find(i=>i.id===secondId))?.id===otherId,
        extra:full.mesh-bare.mesh,changed:full.pixels.reduce((n,v,i)=>n+(i%4!==3&&v!==bare.pixels[i]),0)};
    },{plan:kept,id:item.id,otherId:other.id,secondId:second.id});
    assert(result.valid&&result.room==="a"&&result.second&&result.extra>100&&result.changed>100,JSON.stringify(result));
    console.log("angled furniture actual mesh and changed pixels",name,result);
    await click(ed.locator("[data-e=find-layout]"));await ed.locator("[data-find-query]").fill("Blank study");
    await click(ed.locator("[data-find-row]").first());await click(ed.locator("[data-e=angle-remove]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.length===2);
    assert.deepEqual((await peek()).plan.items,split.items,"removal retains original and newly arranged pieces");
    assert.deepEqual((await peek()).plan.rooms,before.rooms);
  },touch));

test("closed exterior does not expose cutaway outlines at phone and desktop angles",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  const plan={floors:[{id:"f0",name:"Ground"}],rooms:[
    {id:"left",name:"Left",f:0,r:[0,0,3,4],kind:"none"},
    {id:"right",name:"Right",f:0,r:[3,0,6,4],kind:"none"},
    {id:"yard",name:"Yard",f:0,r:[0,4,6,15],kind:"garden",out:1}],
    openings:[{id:"window",room:"left",side:"N",at:.5,w:1.2}],
    stairs:[],items:[],places:{},outside:{walls:{is:"plain",colour:"#aaaaaa"}}};
  await openLayout(plan);
  const result=await page.evaluate(async plan=>{
    const {T}=await import("/sentient_frontend/vendor/three-r170.js");
    const {buildFloor,shellOf,NO_PICTURE}=await import("/sentient_frontend/sentient-dashboard-house-model.js");
    const {squeeze}=await import("/sentient_frontend/sentient-dashboard-house-plan.js");
    const home=squeeze({...plan,lamps:[],things:[],cameras:[],contacts:[]});
    const renderer=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});
    const gl=renderer.getContext(),scene=new T.Scene(),cam=new T.PerspectiveCamera(20,1,1,100),uni={uRes:{value:new T.Vector2()},uPx:{value:1},uT:{value:0},uRain:{value:0},uM:{value:1},uOut:{value:1},uLow:{value:new T.Vector2(-1,.1)},uPic:{value:NO_PICTURE}};
    const F=buildFloor(home,0,uni),S=shellOf(home,0,uni,F);
    S.u.uCut.value=10;S.u.uLine.value=1;F.u.uShell.value=1;
    scene.add(F.group,S.mesh,S.lines);
    const still=F.group.children.find(o=>o.geometry?.attributes?.iW&&o!==F.live.mesh);
    const [a,b,c,d]=home.rooms[0].r,ys=1.05,tests=[];
    for(const [W,H,dpr,distance,yaw] of [[900,700,1,48,.35],[390,700,2,75,.35],[390,700,3,90,.65],[900,700,1,90,-.55]]){
      renderer.setPixelRatio(dpr);renderer.setSize(W,H,false);
      const w=gl.drawingBufferWidth,h=gl.drawingBufferHeight;
      uni.uPx.value=dpr;uni.uRes.value.set(w,h);cam.aspect=W/H;cam.near=distance*.3;cam.far=distance*2.4;cam.updateProjectionMatrix();
      const target=new T.Vector3((a+c)/2,2,(b+d)/2);
      cam.position.copy(target).add(new T.Vector3(Math.sin(yaw)*distance*.9,distance*.44,-Math.cos(yaw)*distance*.9));cam.lookAt(target);cam.updateMatrixWorld();
      const pix=()=>{renderer.render(scene,cam);const px=new Uint8Array(w*h*4);gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,px);return px;};
      // Compare away from the intentional window, corners, roof and base.
      const region=[new T.Vector3(a+.12,ys-.12,b-.12),new T.Vector3(a+.85,ys+.12,b-.12)].map(v=>v.project(cam));
      const x0=Math.max(0,Math.floor((Math.min(...region.map(p=>p.x))+1)*w/2)),x1=Math.min(w,Math.ceil((Math.max(...region.map(p=>p.x))+1)*w/2)),y0=Math.max(0,Math.floor((Math.min(...region.map(p=>p.y))+1)*h/2)),y1=Math.min(h,Math.ceil((Math.max(...region.map(p=>p.y))+1)*h/2));
      still.visible=true;const all=pix();still.visible=false;const clean=pix();still.visible=true;
      let bleed=0,max=0;for(let y=y0;y<y1;y++)for(let x=x0;x<x1;x++){const i=(y*w+x)*4,d=all[i+1]-clean[i+1];if(d>8)bleed++;max=Math.max(max,d);}
      // Garden static edges and the shell's own neon edges still make
      // actual pixels; only the covered cutaway strokes should vanish.
      S.lines.visible=false;const noShellLines=pix();S.lines.visible=true;
      const difference=(one,two)=>{let n=0;for(let i=0;i<one.length;i+=4)if(Math.abs(one[i+1]-two[i+1])>8)n++;return n;};
      const exteriorEdges=difference(all,noShellLines),gardenEdges=difference(all,clean);
      // The same floor viewed open still has its interior edge at CUT:
      // compare with/without its line layer, not merely geometry metadata.
      S.mesh.visible=S.lines.visible=false;F.u.uShell.value=0;
      const opened=pix();still.visible=false;const noOpenLines=pix();still.visible=true;
      let openEdges=0;for(let y=y0;y<y1;y++)for(let x=x0;x<x1;x++){const i=(y*w+x)*4;if(opened[i+1]-noOpenLines[i+1]>8)openEdges++;}
      S.mesh.visible=S.lines.visible=true;F.u.uShell.value=1;
      tests.push({W,H,dpr,distance,yaw,bleed,max,exteriorEdges,gardenEdges,openEdges,region:[x0,x1,y0,y1]});
    }
    renderer.dispose();return tests;
  },plan);
  console.log("CLOSED OUTLINE TEST",result);
  assert(result.every(x=>x.bleed===0),JSON.stringify(result));
  assert(result.every(x=>x.exteriorEdges>10&&x.gardenEdges>10&&x.openEdges>0),"actual exterior/garden and opened interior retain neon strokes "+JSON.stringify(result));
},true));

test("the story panel discards recorded moments when wording loses access", async () => withPage(
  {width:390, height:844}, async ({page, open}) => {
    await open(true);
    await busy(page);
    await page.evaluate(() => {
      const ordinary = card._hass.callWS;
      card._hass.callWS = async (msg) => {
        if (msg.type !== "sentient/house/story") return ordinary(msg);
        if (msg.words) return new Promise((_, reject) => { window.rejectWording = reject; });
        return {periods:[{id:"today", kind:"today", name:"Recorded outing"}], period:"today", quiet:true,
          counts:{visitors:1}, moments:[{at:"2026-12-20T11:00:00Z", kind:"visitor", say:"Recorded visitor"}]};
      };
    });
    await page.evaluate(() => inHouse("[data-lens-to=more]").click());
    await page.waitForFunction(() => inHouse("[data-tool=story]"));
    await page.evaluate(() => inHouse("[data-tool=story]").click());
    await page.waitForFunction(() => window.rejectWording && card._house.inspect().story?.n === 1);
    await page.evaluate(() => rejectWording({code:"stale_story", message:"The story changed. Please open it again."}));
    await page.waitForFunction(() => inHouse("#tale").textContent.includes("The story changed"));
    const story = await page.evaluate(() => card._house.inspect().story);
    assert.equal(story.n, 0);
    assert.doesNotMatch(await page.evaluate(() => inHouse("#tale").textContent), /Recorded (outing|visitor)|Visitors/);
  }, true,
));


test("saved house views cannot cross a signed-in user change", async () => withPage({width:390, height:844}, async ({page, open}) => {
  await page.route("**/sentient-dashboard-holo.js*", route => route.abort());
  await open(true);
  await page.evaluate(() => {
    const h = card._hass, original = h.callWS;
    window.pendingViews = []; window.viewWrites = [];
    card.hass = {...h, user:{id:"admin-a", is_admin:true}, callWS:async msg => {
      if (msg.type === "frontend/get_user_data") return new Promise(resolve => pendingViews.push(resolve));
      if (msg.type === "frontend/set_user_data") {viewWrites.push(msg); return null;}
      return original(msg);
    }};
  });
  await page.evaluate(() => card.shadowRoot.querySelector("[data-house]").click());
  await page.waitForFunction(() => card._house?.showing && pendingViews.length === 1);
  await page.evaluate(() => { const h = card._hass; card.hass = {...h, user:{id:"admin-b", is_admin:true}}; });
  await page.waitForFunction(() => pendingViews.length === 2, null, {timeout:6000});
  await page.evaluate(() => {
    pendingViews.shift()({value:[{lens:"light", name:"First user's view"}]});
    inHouse('[data-lens-to="more"]').click();
    inHouse('[data-tool="views"]')?.click();
  });
  await page.waitForTimeout(200);
  assert.deepEqual(await page.evaluate(() => card._house.inspect().views), []);
  assert(!await page.evaluate(() => inHouse("[data-keep]")), "cannot overwrite another user's views while fetching them");
  await page.evaluate(() => pendingViews.shift()({value:[{lens:"light", name:"Second user's view"}]}));
  await page.waitForFunction(() => card._house.inspect().views.includes("Second user's view"));
  assert.deepEqual(await page.evaluate(() => card._house.inspect().views), ["Second user's view"]);
  assert.deepEqual(await page.evaluate(() => viewWrites), []);
}, true));


test("house memory and energy replies remain within the current account", async () => withPage({width:390,height:844}, async ({page,open}) => {
  await page.route("**/sentient-dashboard-holo.js*", route => route.abort());
  await open(true);
  await page.evaluate(() => {
    const h = card._hass, original = h.callWS;
    window.pendingNotes = []; window.pendingEnergy = [];
    card.hass = {...h, user:{id:"first",is_admin:true}, callWS:async msg => {
      if (msg.type === "sentient/memories") return new Promise(resolve => pendingNotes.push(resolve));
      if (msg.type === "sentient/energy") return new Promise(resolve => pendingEnergy.push(resolve));
      return original(msg);
    }};
  });
  await page.evaluate(() => card.shadowRoot.querySelector("[data-house]").click());
  await page.waitForFunction(() => card._house?.showing && pendingNotes.length === 1 && pendingEnergy.length === 1);
  await page.evaluate(() => {const h=card._hass;card.hass={...h,user:{id:"second",is_admin:true}};});
  await page.waitForFunction(() => pendingNotes.length === 2 && pendingEnergy.length === 2, null, {timeout:6000});
  await page.evaluate(() => {
    pendingNotes.shift()({items:[{id:"old",text:"Old account note",source:"house",links:["area:cucina"]}]});
    pendingEnergy.shift()({enabled:true,device_data_available:true,device_total_kwh:99,up_to:"09:00"});
    if (card._house.inspect().shut) inHouse("[data-fold]").click();
    inHouse('[data-lens-to="mind"]').click();
  });
  await page.waitForTimeout(250);
  assert.equal(await page.evaluate(() => inHouse("#energy-today").hidden),true);
  assert.equal(await page.evaluate(() => !!inHouse('[data-star]')),false);
  await page.evaluate(() => {
    pendingNotes.shift()({items:[{id:"fresh",text:"New account note",source:"house",links:["area:cucina"]}]});
    pendingEnergy.shift()({enabled:true,device_data_available:true,device_total_kwh:1.25,up_to:"09:10"});
  });
  await page.waitForFunction(() => !inHouse("#energy-today").hidden && inHouse('[data-star]'), null, {timeout:20000});
  await page.evaluate(() => inHouse('[data-star]').click());
  assert.match(await page.evaluate(() => inHouse("#voice").textContent), /New account note/);
  assert.match(await page.evaluate(() => inHouse("#energy-today").textContent), /1\.25 kWh/);
  // A role change for the same account is also a new privacy scope.
  await page.evaluate(() => {const h=card._hass;card.hass={...h,user:{...h.user,is_admin:false}};});
  await page.waitForFunction(() => inHouse("#energy-today").hidden && pendingNotes.length === 1);
  assert.equal(await page.evaluate(() => pendingEnergy.length),0);
  await page.evaluate(() => pendingNotes.shift()({items:[]}));
  await page.waitForFunction(() => !inHouse('[data-star]'));
}, true));

test("a wall tablet and a wall speaker hang on the wall and work like the ones they are", async () => {
  const {working, tapOf, linksOf, WORKS, SPEAKERS} = await module$("live"), {STEADY} = await module$("machines"), {FURNITURE} = await module$("furniture");
  for (const kind of ["walltablet", "wallspeaker"]) {
    const [, w, d, blocks] = FURNITURE[kind];
    assert.ok(blocks(w, d).length, `${kind} is drawn`);
    assert.ok(WORKS[kind], `${kind} can be given a device`);
  }
  assert.ok(STEADY.includes("walltablet") && SPEAKERS.includes("wallspeaker"));
  const home = {rooms:[{id:"r", f:0, r:[0, 0, 4, 4], area:"kitchen", kind:"room"}], items:[{id:"s", f:0, r:[1, 0, 1.14, .07], kind:"wallspeaker", device:"media_player.echo"}], hidden:[]};
  const hass = {states:{"media_player.echo":{state:"playing", attributes:{friendly_name:"Echo", supported_features:1}}}, entities:{}, devices:{}};
  assert.deepEqual(linksOf(hass, {things:[], lamps:[], climate:[]}, home).map((row) => [row.piece, row.id]), [["s", "media_player.echo"]]);
  const link = {kind:"wallspeaker", id:"media_player.echo"};
  assert.equal(working(link, "playing", {}, null), true);
  assert.equal(working(link, "idle", {}, null), false);
  assert.equal(tapOf(link, "playing", {supported_features:1}, true), "pause");
});

test("a garden's automatic fence is switched off and on in the editor, for all its levels",async()=>withPage({width:900,height:1000},async({page,openLayout})=>{
  await openLayout({floors:[{id:"f",name:"Ground"}],
    rooms:[{id:"house",name:"House",f:0,r:[0,0,4,3],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,3,4,8],kind:"garden",out:1},
      {id:"lower",name:"Garden",f:0,r:[0,5,4,8],kind:"garden",out:1,of:"yard",up:-.5}],
    openings:[],stairs:[],items:[],places:{}});
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
  const tap=async(x,z)=>{const {s,ox,oy}=await peek(),box=await ed.locator("svg.board").boundingBox();await page.touchscreen.tap(box.x+ox+x*s,box.y+oy+z*s);};
  await tap(2,6.5);
  assert.equal((await peek()).sel.id,"lower");
  const fence=ed.locator('[data-s="fence"]');
  assert.equal(await fence.isChecked(),true);
  await fence.uncheck();
  assert.deepEqual((await peek()).plan.rooms.map(r=>r.unfenced),[undefined,1,undefined]);
  assert.equal(await fence.isChecked(),false);
  await fence.check();
  assert.deepEqual((await peek()).plan.rooms.map(r=>r.unfenced),[undefined,undefined,undefined]);
},true));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`a flat joined garden stays unfenced after reopening the 3D house on ${name}`,async()=>withPage(size,async({page,open,openLayout})=>{
    const plan={floors:[{id:"f",name:"Ground"}],rooms:[
      {id:"house",name:"House",f:0,r:[0,0,4,3],kind:"none"},
      {id:"yard",name:"Garden",f:0,r:[0,3,4,5],kind:"garden",out:1},
      {id:"part",name:"Garden",f:0,r:[0,5,4,8],kind:"garden",out:1,of:"yard"},
    ],openings:[{id:"gate",name:"Gate",room:"part",side:"S",at:.5,w:1,door:1,gate:1,sensor:"binary_sensor.back"}],
    stairs:[],items:[],places:{}};
    await openLayout(plan);
    const ed=page.locator(".house-editor"), activate=locator=>touch?locator.tap():locator.click();
    await activate(ed.locator("[data-e=find-layout]"));
    await ed.locator("[data-find-query]").fill("garden room part");
    await activate(ed.locator("[data-find-row]"));
    assert.equal(await page.evaluate(()=>document.querySelector(".house-editor").editor.peek().sel.id),"part");
    await ed.locator("[data-s=fence]").uncheck();
    await activate(ed.locator("[data-e=save]"));
    await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    const saved=await page.evaluate(()=>window.saved.plan);
    assert.deepEqual(saved.rooms,[plan.rooms[0],{...plan.rooms[1],unfenced:1},plan.rooms[2]]);

    await open(true);
    await page.evaluate(plan=>{settings.house={plan};for(const notify of subscribers)notify();},saved);
    await page.waitForFunction(()=>card._settings.settings.house.plan?.rooms.some(r=>r.id==="part"));
    // Capture the instanced line meshes that the house itself draws.
    await page.evaluate(async()=>{
      const {T}=await import("/sentient_frontend/vendor/three-r170.js");
      const proto=T.InstancedBufferGeometry.prototype, set=proto.setAttribute;
      window.houseLines=[];
      proto.setAttribute=function(key,value){
        if(key==="iB")houseLines.push(this);
        return set.call(this,key,value);
      };
    });
    await activate(page.locator("[data-house]"));
    await page.waitForFunction(()=>card._house?.showing&&card._house.inspect().calls>0,{},{polling:100});
    assert.deepEqual(await page.evaluate(()=>card._house.inspect().drawnOpen),["gate binary_sensor.back"]);
    const drawn=await page.evaluate(()=>{
      let outside=0,posts=0;
      for(const g of houseLines){
        if(!Number.isFinite(g.instanceCount))continue;
        const a=g.getAttribute("iA"),b=g.getAttribute("iB"),w=g.getAttribute("iW");
        for(let i=0;i<g.instanceCount;i++)if(w.getZ(i)===1&&a.getZ(i)>4){
          outside++;
          if(Math.abs(b.getY(i)-a.getY(i)-.55)<1e-6&&a.getX(i)===b.getX(i)&&a.getZ(i)===b.getZ(i))posts++;
        }
      }
      return {outside,posts};
    });
    assert(drawn.outside>0,"the joined part's terrain outline was built");
    assert.equal(drawn.posts,0);
  },touch));

test("a layout's own roofs take the place of the one pitched roof, and the editor keeps them", async () => withPage({width:1280, height:800}, async ({page, open}) => {
  await open(true);
  const roofs = await page.evaluate(async () => {
    const m = await import("/sentient_frontend/sentient-dashboard-house-plan.js"), plan = m.firstPlan(card._hass, m.inventory(card._hass, {lights:card._profile.lights}));
    const upper = plan.rooms.filter((room) => !room.out && room.f === 1), box = [0, 1, 2, 3].map((k) => (k < 2 ? Math.min : Math.max)(...upper.map((room) => room.r[k])) + (k < 2 ? -.3 : .3));
    // a steep roof whose eaves start at the upper floor, so its rooms stand under the slopes, and a flat dormer rising out of it
    plan.roofs = [{id:"main", kind:"gable", f:1, r:box, eave:.1, rise:4.2, ridge:"x"}, {id:"dormer", kind:"flat", f:1, r:[box[0] + 1, box[1] + .4, box[0] + 3, box[1] + 2], eave:2.6}];
    settings.house = {plan};
    for (const notify of subscribers) notify();
    return plan.roofs;
  });
  await page.waitForFunction(() => card._settings.settings.house.plan);
  await page.locator("[data-house]").click();
  await page.waitForFunction(() => card._house?.showing && card._house.inspect().baked && card._house.inspect().settled);
  const {STOREY} = await module$("model"), shut = await page.evaluate(() => card._house.inspect());
  assert.equal(shut.shut, true);
  assert(Math.abs(shut.cut - (STOREY + .1 + 4.2 + .3)) < 1e-6, `the whole roof is inside what is drawn: ${shut.cut}`);
  // opened into its floors and shut again, it is still in one piece
  const [x0, y0, x1, y1] = shut.parts.house;
  await page.mouse.click((x0 + x1) / 2, (y0 + y1) / 2);
  await page.waitForFunction(() => {const now = card._house.inspect(); return !now.shut && now.cut === 0 && now.settled;});
  await page.evaluate(() => {edit();});
  await page.waitForFunction(() => document.querySelector(".house-editor")?.editor);
  assert.deepEqual(await page.evaluate(() => document.querySelector(".house-editor").editor.peek().plan.roofs), roofs, "the editor has no controls for them, and saves them as they were");
}));

for(const [name,size,touch] of [["desktop",{width:1280,height:900},false],["touch phone",{width:390,height:844},true]])
  test(`dragging an end of an angled wall changes its angle on ${name}`,async()=>withPage(size,async({page,openLayout})=>{
    const plan={floors:[{id:"f",name:"Ground"}],rooms:[{id:"a",name:"Blank hall",f:0,r:[0,0,4,4],kind:"none",own:1},{id:"b",name:"Blank den",f:0,r:[4,0,8,4],kind:"none",own:1}],
      openings:[],stairs:[],items:[],places:{}};
    await openLayout(plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek()),click=loc=>touch?loc.tap():loc.click();
    const choose=async room=>{await ed.locator("[data-e=find-layout]").click();   // a click: Chromium drops the first scripted tap after a scripted drag
      await ed.locator("[data-find-query]").fill(room);await ed.locator("[data-find-row]").first().click();};
    await choose("Blank hall");await click(ed.locator("[data-e=angle-0]"));
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.length===3);
    const split=(await peek()).plan;
    const ends=()=>ed.locator("[data-wall-end]").evaluateAll(all=>all.map(e=>{const b=e.getBoundingClientRect();return [b.x+b.width/2,b.y+b.height/2];}));
    const [start,end]=(await ends()).sort((a,b)=>a[1]-b[1]),metre=Math.abs(start[0]-end[0])/4;   // top right and bottom left of a 4 m room
    assert(metre>10,"two handles, at the ends of the wall");
    const drag=async(from,to)=>{
      if(!touch){await page.mouse.move(...from);await page.mouse.down();await page.mouse.move(...to,{steps:6});return page.mouse.up();}
      const cdp=await page.context().newCDPSession(page),at=(type,p)=>cdp.send("Input.dispatchTouchEvent",{type,touchPoints:p?[{x:p[0],y:p[1]}]:[]});
      await at("touchStart",from);for(let i=1;i<=6;i++)await at("touchMove",[0,1].map(k=>from[k]+(to[k]-from[k])*i/6));await at("touchEnd");await cdp.detach();
    };
    await drag(start,[start[0]-metre,start[1]]);
    const moved=(await peek()).plan,shapes=plan=>plan.rooms.filter(r=>r.angle_pair).map(r=>r.shape);
    const [a,b]=shapes(moved),top=a.find(p=>p[1]===0&&p[0]>0&&p[0]<1);
    assert(top&&Math.abs(top[0]-.75)<.03,JSON.stringify(shapes(moved)));
    assert.equal(a.length,3);assert.equal(b.length,4);assert.deepEqual(moved.rooms.find(r=>r.id==="b"),split.rooms.find(r=>r.id==="b"));
    // along its own side there'd be no room left on one side of it: the wall stays
    const [moving,still]=(await ends()).sort((a,b)=>a[1]-b[1]);
    await drag(moving,[still[0],still[1]]);
    assert.equal(shapes((await peek()).plan).length,2);
    assert.deepEqual(await page.evaluate(async plan=>{const {diagonalPairs}=await import("/sentient_frontend/sentient-dashboard-house-polygons.js");return diagonalPairs(plan,0).ok;},(await peek()).plan),true);
    // the other room on this floor can have an angled wall of its own
    await choose("Blank den");await ed.locator("[data-e=angle-1]").click();
    await page.waitForFunction(()=>document.querySelector(".house-editor").editor.peek().plan.rooms.length===4);
    await ed.locator("[data-e=save]").click();await page.waitForFunction(()=>window.saved);
    const kept=await page.evaluate(()=>window.saved.plan);
    await openLayout(kept);assert.deepEqual((await peek()).plan,kept);
  },touch));

test("removing a floor removes its roofs and reindexes the roofs above it", async()=>withPage({width:1280,height:900},async({page,openLayout})=>{
  await openLayout({floors:[{id:"f0",name:"Ground"},{id:"f1",name:"Middle"},{id:"f2",name:"Top"}],
    rooms:[0,1,2].map(f=>({id:"r"+f,name:"Room "+f,f,r:[0,0,4,4],kind:"none"})),
    roofs:[0,1,2].map(f=>({id:"roof"+f,kind:"flat",f,r:[0,0,4,4]})),
    openings:[],stairs:[],items:[],places:{}});
  const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek().plan);
  await ed.locator('[data-f="1"]').click();
  await ed.locator('[data-e="down"]').click();
  assert.deepEqual((await peek()).roofs.map(r=>[r.id,r.f]),[["roof0",0],["roof2",1]]);
  await ed.locator('[data-e="save"]').click();
  await page.waitForFunction(()=>window.saved);
  assert.deepEqual(await page.evaluate(()=>window.saved.plan.roofs.map(r=>[r.id,r.f])),[["roof0",0],["roof2",1]]);
}));

for (const [name, size, touch] of [["desktop",{width:1250,height:850},false],["touch",{width:900,height:768},true]]) {
  test("swimming pool catalogue and editor persists visual shapes on "+name, async()=>withPage(size,async({page,open})=>{
    await open(true);
    const plan={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",f:0,r:[0,0,9,4],kind:"none"},{id:"yard",name:"Garden",f:0,r:[0,4,9,12],kind:"garden",out:1}],openings:[],items:[],stairs:[],places:{}};
    await page.evaluate(plan=>{settings.house={plan};card.remove();edit();},plan);
    const ed=page.locator(".house-editor"),peek=()=>page.evaluate(()=>document.querySelector(".house-editor").editor.peek());
    await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    const click=loc=>touch?loc.tap():loc.click();
    await click(ed.locator("[data-mode=things]"));
    await ed.locator("[data-catalogue-query]").fill("swimming pool");
    await click(ed.locator("[data-add=pool]"));
    const added=(await peek()).plan.items[0];
    assert.equal(added.kind,"pool");assert.equal(added.pool_shape,"rectangle");assert.equal(added.pool_style,"in_ground");
    assert.equal(await ed.locator("rect[data-pool-water]").count(),1);
    assert.equal(await ed.locator("[data-s=device]").count(),0);
    await ed.locator("[data-s=pool_shape]").selectOption("oval");
    await ed.locator("[data-s=pool_style]").selectOption("above_ground");
    assert.equal(await ed.locator("ellipse[data-pool-water]").count(),1);
    await click(ed.locator("details").filter({has:page.locator("[data-piece-room]")}).locator("summary"));
    for(const [key,val] of Object.entries({x:4.5,z:4,w:5,d:2.5}))await ed.locator("[data-piece-"+key+"]").fill(String(val));
    await click(ed.locator("[data-e=placepiece]"));
    const placed=(await peek()).plan;
    assert.deepEqual(placed.items[0],{...added,r:[2,6.75,7,9.25],pool_shape:"oval",pool_style:"above_ground"});
    await click(ed.locator("[data-e=save]"));await page.waitForFunction(()=>window.saved&&!document.querySelector(".house-editor"));
    await page.evaluate(()=>{edit();});await page.waitForFunction(()=>document.querySelector(".house-editor")?.editor);
    assert.deepEqual((await peek()).plan,placed);
  },touch));
}

test("swimming pool model keeps adjustable oval or rectangle and raised rim distinct from pond",async()=>{
  const {yardPiece}=await module$("model");
  for(const pool_shape of ["rectangle","oval"])for(const pool_style of ["in_ground","above_ground"]){
    const [rim,water]=yardPiece({kind:"pool",r:[1,2,7,5],pool_shape,pool_style});
    assert.equal(rim[3]-rim[0],6);assert.equal(rim[5]-rim[2],3);
    assert.equal(water[7],12);assert.equal(Boolean(water.ellipse),pool_shape==="oval");
    assert.equal(rim[4],pool_style==="above_ground"?.8:.065);
    assert.equal(water[1],rim[4]);assert(water[3]-water[0]<6);
  }
  assert.equal(yardPiece({kind:"pond",r:[0,0,1,1]}).length,5);
  const {buildFloor}=await module$("model"),{squeeze}=await module$("plan"),{canWork,linksOf}=await module$("live");
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"home",name:"House",r:[0,0,9,4],f:0,kind:"none"},
    {id:"yard",name:"Garden",r:[0,4,9,12],f:0,kind:"garden",out:1},{id:"patio",name:"Terrace",r:[0,7,9,12],f:0,kind:"garden",out:1,of:"yard",up:.75}],
    openings:[],items:[{id:"pool",kind:"pool",f:0,r:[2,8,7,10.5],pool_shape:"oval",pool_style:"above_ground"}],stairs:[],lamps:[],things:[],cameras:[],contacts:[],places:{}};
  const placed=squeeze(structuredClone(home));
  assert.equal(placed.items[0].lift,.75);assert(!canWork(placed.items[0]));
  const a=buildFloor({...placed,items:[]},0,{}).mesh.geometry.attributes.position.array,b=buildFloor(placed,0,{}).mesh.geometry.attributes.position.array;
  assert(b.every(Number.isFinite));assert(b.length>a.length);
  assert.deepEqual(linksOf({states:{},entities:{}},{things:[],lamps:[],climate:[]},placed),[]);
});

test("an oval pool's rim and water outlines follow the rendered surfaces",async()=>{
  const {buildFloor}=await module$("model");
  const home={floors:[{id:"f0",name:"Ground"}],rooms:[{id:"house",kind:"none",f:0,r:[0,0,9,4]},
    {id:"yard",kind:"garden",out:1,f:0,r:[0,4,9,12]}],
    openings:[],stairs:[],lamps:[],items:[{id:"pool",kind:"pool",f:0,r:[1,5,8,9],pool_shape:"oval",pool_style:"above_ground"}]};
  const model=buildFloor(home,0,{}),p=model.mesh.geometry.getAttribute("position");
  const atHeight=(y,height)=>Math.abs(y-height)<1e-6;
  for(const height of [.8,.805]){
    const vertices=[];
    for(let i=0;i<p.count;i++)if(atHeight(p.getY(i),height))vertices.push([p.getX(i),p.getZ(i)]);
    const outline=[];
    for(const {geometry:g} of model.group.children){
      const a=g?.getAttribute("iA"),b=g?.getAttribute("iB");
      if(!a||!b||!Number.isFinite(g.instanceCount))continue;
      for(let i=0;i<g.instanceCount;i++)if(atHeight(a.getY(i),height)&&atHeight(b.getY(i),height))outline.push([a.getX(i),a.getZ(i)]);
    }
    assert(outline.length>0);
    assert(outline.every(([x,z])=>vertices.some(([a,b])=>Math.hypot(x-a,z-b)<1e-6)),`outline at ${height} follows the mesh`);
  }
});

// Opt-in so the sustained software WebGL workload does not slow normal CI.
test("profile a populated house under repeated dashboard updates", {skip: !process.env.SENTIENT_HOUSE_PROFILE}, async () => {
  const layouts = [
    ["desktop", {width:1280, height:800}, 1],
    ["phone", {width:390, height:844}, 4],
    ["tablet", {width:820, height:1180}, 2],
  ];
  for (const [name, size, rate] of layouts) await withPage(size, async ({page, open}) => {
    if (process.env.SENTIENT_HOUSE_PROFILE_VIEW && process.env.SENTIENT_HOUSE_PROFILE_VIEW !== name) return;
    const home = {states:{}, entities:{}, areas:{}, floors:{}};
    const titles = ["Kitchen", "Living room", "Bedroom", "Bathroom"];
    for (let floor = 0; floor < 3; floor++) {
      const floor_id = "floor" + floor;
      home.floors[floor_id] = {floor_id, name:"Level " + (floor + 1), level:floor};
      for (const [index, title] of titles.entries()) {
        const area_id = "area_" + floor + "_" + index;
        home.areas[area_id] = {area_id, name:title + " " + (floor + 1), floor_id};
        for (const [id, current, attributes] of [
          entity("light." + area_id, "on", {...light(title + " ceiling"), brightness:180}),
          entity("light." + area_id + "_lamp", "on", {...light(title + " lamp"), brightness:110}),
          entity("switch." + area_id, "on", {friendly_name:title + " plug"}),
          entity("binary_sensor." + area_id, "off", {friendly_name:title + " window", device_class:"window"}),
          ...(index === 0 ? [entity("camera." + area_id, "idle", {friendly_name:title + " camera"})] : []),
        ]) {
          home.states[id] = current;
          home.entities[id] = {entity_id:id, area_id};
        }
      }
    }
    const cdp = await page.context().newCDPSession(page);
    await open(true, false, home);
    await page.evaluate(() => {
      settings.house.solid = true;
      settings.sentient_dashboard_cameras = Object.keys(card._hass.states).filter(id => id.startsWith("camera."));
      for (const refresh of subscribers) refresh();
    });
    await page.locator("[data-house]").click();
    await page.waitForFunction(() => card._house?.inspect().calls > 0);
    const before = await page.evaluate(() => card._house.inspect());
    assert(before.rooms.length >= 12 && before.lamps >= 24);
    // Finish the startup paint before measuring steady interactions. A software
    // renderer can be much slower than the emulated CPU or a physical device.
    await cdp.send("Emulation.setCPUThrottlingRate", {rate});
    await cdp.send("Performance.enable");
    const measure = async () => Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map(({name, value}) => [name, value]));
    const start = await measure();
    await cdp.send("Profiler.enable");
    await cdp.send("Profiler.start");
    const work = await page.evaluate(async limit => {
      const house = card._house, tags = house.el.shadowRoot.getElementById("tags");
      let layoutReads = 0, touches = 0, refreshes = 0, peakTags = 0;
      const offsets = ["offsetWidth", "offsetHeight"].map(key => [key, Object.getOwnPropertyDescriptor(HTMLElement.prototype, key)]);
      for (const [key, descriptor] of offsets) Object.defineProperty(HTMLElement.prototype, key, {
        ...descriptor, get() { if (this.parentNode === tags) layoutReads++; return descriptor.get.call(this); },
      });
      const start = performance.now();
      const intervals = [];
      let next = start, frame = start;
      try {
        while (performance.now() < start + limit) {
          await new Promise(resolve => requestAnimationFrame(resolve));
          const now = performance.now();
          intervals.push(now - frame);
          frame = now;
          if (now < next) continue;
          next = now + 250;
          const hass = card._hass, id = "light.area_0_0";
          const old = hass.states[id], states = {...hass.states, [id]:{...old, attributes:{...old.attributes, brightness:100 + (refreshes % 100)}}};
          card.hass = {...hass, states};
          if (++refreshes % 5 === 0) {
            house.el.shadowRoot.getElementById("clock").click();
            touches++;
          }
          if (refreshes % 10 === 0) for (const refresh of subscribers) refresh();
          peakTags = Math.max(peakTags, tags.childElementCount);
        }
      } finally {
        for (const [key, descriptor] of offsets) Object.defineProperty(HTMLElement.prototype, key, descriptor);
      }
      intervals.sort((a,b) => a - b);
      return {ms:Math.round(performance.now() - start), layoutReads, touches, refreshes, peakTags, frames:intervals.length,
        p50:intervals[Math.floor(intervals.length * .5)], p95:intervals[Math.floor(intervals.length * .95)]};
    }, Number(process.env.SENTIENT_HOUSE_PROFILE_MS || 30000));
    const {profile} = await cdp.send("Profiler.stop");
    const end = await measure();
    const top = profile.nodes.filter(n => n.callFrame.url.includes("sentient-dashboard-house") && n.hitCount)
      .sort((a,b) => b.hitCount - a.hitCount).slice(0,8).map(n => [n.callFrame.functionName, n.hitCount]);
    const after = await page.evaluate(() => card._house.inspect());
    assert.deepEqual(after.rooms, before.rooms);
    assert.equal(after.lamps, before.lamps);
    const lighting = await page.evaluate(async () => {
      const {inventory, houseOf, squeeze} = await import("/sentient_frontend/sentient-dashboard-house-plan.js");
      const {buildFloor} = await import("/sentient_frontend/sentient-dashboard-house-model.js?lighting-profile");
      const hass = card._hass;
      const home = squeeze(houseOf(hass, inventory(hass, card._profile), settings.house.plan));
      card._house.hide();
      const floors = home.floors.map((_, index) => buildFloor(home, index, {}));
      const start = performance.now();
      for (const floor of floors) for (let i = 0; i < floor.count; i++) floor.bake(i);
      const ms = Math.round(performance.now() - start);
      const checksum = floors.map(({mesh}) => {
        let hash = 2166136261;
        for (const key of ["ao", "l0", "l1", "l2"]) {
          const array = mesh.geometry.attributes[key].array;
          for (const word of new Uint32Array(array.buffer)) hash = Math.imul(hash ^ word, 16777619);
        }
        return (hash >>> 0).toString(16);
      });
      return {ms, vertices:floors.reduce((n,floor) => n + floor.count, 0), checksum};
    });
    console.log(JSON.stringify({name, rate, ...work, lighting, top, metrics:Object.fromEntries(
      ["ScriptDuration", "LayoutCount", "LayoutDuration", "RecalcStyleCount", "RecalcStyleDuration", "TaskDuration", "Nodes", "JSHeapUsedSize"]
        .map(key => [key, Number((end[key] - start[key]).toFixed(3))])),
      triangles:after.triangles, draws:after.calls, density:after.density}));
  }, name !== "desktop", process.env.SENTIENT_HOUSE_PROFILE_SOURCE || root);
});
