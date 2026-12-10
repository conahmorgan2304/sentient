// The tiles round the Sentient Dashboard's orb are the house's to choose: hidden, renamed, re-ordered, a room or a
// handful of devices of its own, and an administrator does it from Sentient Settings. The built-in eight stay as they were.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium} = require("playwright");

const root = resolve(__dirname, "../custom_components/sentient/frontend");
const fixture = `<!doctype html>
<meta charset="utf-8">
<style>body{margin:0;background:#04070c}</style>
<script>
window.subscribers = [];
window.saved = [];
window.loadCardHelpers = async () => ({createCardElement(config) {const node = document.createElement("div"); return node;}});
window.edit = async (what) => (await import("/sentient_frontend/sentient-dashboard-editors.js")).openEditor(card._hass, what, document.body);
window.connectHome = (home, {admin = true, config = {}} = {}) => {
  const deck = document.createElement("sentient-dashboard-card");
  document.body.append(deck);
  deck.setConfig(config);
  const connection = {subscribeEvents:async (fn) => {subscribers.push(fn); return () => {}}, subscribeMessage:async () => () => {}};
  const state = {states:home.states, entities:home.entities, areas:home.areas, devices:{}, connection, user:{is_admin:admin},
    callService() {},
    callWS:async (msg) => {
      if (msg.type === "sentient/dashboard/save_tiles") {
        if (msg.revision !== home.revision) throw Error("Someone changed these tiles.");
        saved.push(msg.tiles);
        if (msg.tiles === null) delete home.options.dashboard_tiles; else home.options.dashboard_tiles = msg.tiles;
        home.revision += "+";
        for (const notify of subscribers) notify();
        return {revision:home.revision};
      }
      if (msg.type !== "sentient/dashboard") throw Error("Unexpected command");
      return {enabled:true, settings:home.options, ...(admin && {group_revisions:{lights:"a", devices:"a"}, tiles_revision:home.revision})};
    }};
  deck.hass = state;
  window.card = deck;
};
</script>
<script type="module" src="/sentient_frontend/sentient-dashboard-card.js"></script>`;

const entity = (id, value, attributes = {}) => ({entity_id:id, state:value, attributes});
const makeHome = () => ({
  revision:"r1",
  states:Object.fromEntries([
    entity("light.lamp", "on", {friendly_name:"Lamp"}), entity("switch.tv_plug", "off", {friendly_name:"TV plug"}),
    entity("sensor.lounge_temp", "21.4", {device_class:"temperature", unit_of_measurement:"°C"}),
    entity("light.stufa", "on", {friendly_name:"Stove light"}), entity("light.island", "on"),
    entity("switch.pump", "on", {friendly_name:"Pump"}), entity("light.garage", "off", {friendly_name:"Garage"}),
    entity("light.desk", "off", {friendly_name:"Desk"}),
    entity("weather.roof", "rainy", {temperature:9.4}),
  ].map((s) => [s.entity_id, s])),
  entities:{
    "light.lamp":{area_id:"lounge"}, "switch.tv_plug":{area_id:"lounge"}, "sensor.lounge_temp":{area_id:"lounge"},
    "light.stufa":{area_id:"cucina"}, "light.island":{area_id:"kitchen"}, "light.desk":{area_id:"study"},
  },
  areas:{lounge:{name:"Living Room"}, cucina:{name:"Cucina"}, kitchen:{name:"Kitchen"}, study:{name:"Study"}},
  options:{persona:"Orbit", briefing_weather:["weather.roof"]},
});

test("the dashboard's tiles can be chosen, and the built-in eight keep their standard positions", async () => {
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") {res.writeHead(200, {"content-type":"text/html"}).end(fixture); return;}
    const file = path.match(/^\/sentient_frontend\/(sentient-(?:dashboard-(?:card|groups|tiles|panes|pages|popups|editors)|i18n)\.js)$/)?.[1];
    if (!file) {res.writeHead(404).end(); return;}
    res.writeHead(200, {"content-type":"text/javascript"}).end(await fs.readFile(join(root, file)));
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  let browser;
  try {
    browser = await chromium.launch({args:["--no-sandbox", "--disable-dev-shm-usage"],
      ...(process.env.SENTIENT_DASHBOARD_CHROMIUM && {executablePath:process.env.SENTIENT_DASHBOARD_CHROMIUM})});
    const url = `http://127.0.0.1:${server.address().port}`;
    const page = await browser.newPage({viewport:{width:1280, height:820}});
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    let home;
    const open = async (changes = {}, options) => {
      home = makeHome();
      Object.assign(home.options, changes);
      await page.goto(url);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      await page.evaluate(([h, o]) => connectHome(h, o), [home, options || {}]);
      await page.waitForFunction(() => card._profile);
    };
    const ids = () => page.evaluate(() => [...card.shadowRoot.querySelectorAll(".tile")].map((t) => t.dataset.group));
    const text = (id, selector = "output") => page.locator(`[data-group="${id}"] ${selector}`).textContent();
    const dockButton = page.locator('.dock [data-edit-tiles]');  // the dashboard itself has no editing buttons any more

    // nothing chosen: the built-in eight in their standard order, with clearance for the top tile
    await open();
    assert.deepEqual(await ids(), ["security", "cameras", "climate", "kitchen", "weather", "devices", "lights", "ai"]);
    const spots = await page.evaluate(() => [...card._tileElements.values()].map((t) => [Math.round(t.x), Math.round(t.y), t.ring]));
    assert.deepEqual(spots, [[640, 116, 8], [817, 175, 5], [890, 360, 3], [817, 545, 1], [640, 622, 0], [463, 545, 2], [390, 360, 4], [463, 175, 6]]);
    assert.equal(await text("kitchen"), "1 on");  // the room called Kitchen
    assert.equal(await dockButton.count(), 0);

    // chosen: hidden, renamed, a room, a list of devices, and the Kitchen tile pointed at another room's name
    await open({dashboard_tiles:[
      {id:"weather", type:"builtin", title:"Roof"},
      {id:"lounge", type:"area", title:"Lounge", area:"living room", icon:"mdi:sofa"},
      {id:"kitchen", type:"builtin", area:"Cucina"},
      {id:"garage", type:"entities", title:"Garage <b>", entities:["switch.pump", "light.garage", "light.missing"]},
      {id:"lights", type:"builtin"},
      {id:"security", type:"area", title:"Borrowed built-in name", area:"Study"},  // not allowed: dropped
      {id:"study", type:"area", title:"", area:""},                                // nothing to follow: dropped
    ]});
    assert.deepEqual(await ids(), ["weather", "lounge", "kitchen", "garage", "lights"]);
    assert.equal(await text("weather", "strong"), "Roof");
    assert.equal(await text("lounge"), "1 on");
    assert.equal(await text("lounge", "small"), "21.4°C");
    assert.equal(await text("lounge", "strong"), "Lounge");
    assert.equal(await page.locator('[data-group="lounge"] ha-icon').getAttribute("icon"), "mdi:sofa");
    assert.equal(await text("kitchen"), "1 on");
    assert.deepEqual(await page.evaluate(() => card._profile.kitchen), ["light.stufa"]);
    assert.equal(await text("garage"), "1 on");
    assert.equal(await text("garage", "small"), "2 devices");
    assert.equal(await text("garage", "strong"), "Garage <b>");  // typed as text, never as markup
    assert.equal(await page.locator('[data-group="garage"] b').count(), 0);
    await page.locator('[data-group="lounge"]').click();
    assert.equal(await page.locator(".drawer h2").textContent(), "Lounge");
    assert.deepEqual(await page.locator(".drawer .detail-row span:first-child").allTextContents(), ["Lamp", "TV plug", "lounge temp"]);
    await page.getByRole("button", {name:"Close"}).click();
    // a hidden built-in tile's own drawer still opens from the dock
    await page.getByRole("button", {name:"Devices", exact:true}).click();
    assert.equal(await page.locator(".drawer h2").textContent(), "Devices");
    await page.getByRole("button", {name:"Close"}).click();

    // the card's own tiles: setting wins over what is saved
    await open({dashboard_tiles:[{id:"lights"}]}, {config:{tiles:["climate", {id:"den", type:"area", area:"Study", title:"Den"}]}});
    assert.deepEqual(await ids(), ["climate", "den"]);
    assert.equal(await text("den"), "0 on");

    // more tiles than the head has rings: nine are drawn, each on its own ring, none on top of another
    await open({}, {config:{tiles:[...["security", "cameras", "climate", "kitchen", "weather", "devices", "lights", "ai"],
      ...Array.from({length:4}, (_, n) => ({id:`extra${n}`, type:"area", title:`Extra ${n}`, area:"Study"}))]}});
    assert.equal((await ids()).length, 9);
    assert.deepEqual((await page.evaluate(() => [...card._tileElements.values()].map((t) => t.ring))).sort(), [0, 1, 2, 3, 4, 5, 6, 7, 8]);
    const overlap = await page.evaluate(() => {
      const boxes = [...card.shadowRoot.querySelectorAll(".tile")].map((t) => t.getBoundingClientRect());
      return boxes.some((a, i) => boxes.some((b, j) => j > i && a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
    });
    assert.equal(overlap, false);

    // an administrator edits them from Settings, and what is saved is only what differs from the way they come
    await open();
    await page.evaluate(() => { edit("tiles"); });
    const editor = page.locator("sentient-dashboard-tiles");
    await editor.getByRole("button", {name:"Add a room tile"}).click();
    await editor.getByRole("button", {name:"Save tiles"}).click();
    assert.equal(await editor.locator("[role=status]").textContent(), "Give each tile a name.");
    await editor.getByLabel("Tile name").last().fill("Study room");
    await editor.getByRole("button", {name:"Save tiles"}).click();
    assert.equal(await editor.locator("[role=status]").textContent(), "Choose a room or at least one device for each new tile.");
    await editor.getByLabel("Room").last().selectOption("Study");
    await editor.getByRole("button", {name:"Remove tile 2"}).click();       // hide Vision
    await editor.getByLabel("Tile name").first().fill("Home safe");        // rename Security
    await editor.getByRole("button", {name:"Add a device tile"}).click();
    await editor.getByLabel("Tile name").last().fill("Workshop");
    await editor.getByLabel("Add an entity").last().fill("switch.pump");
    await editor.getByLabel("Add an entity").last().dispatchEvent("change");
    await editor.getByRole("button", {name:"Move tile 1 down"}).click();
    await editor.getByRole("button", {name:"Save tiles"}).click();
    await page.waitForFunction(() => !document.querySelector("sentient-dashboard-tiles") && card._tileMeta.has("tile_1"));
    assert.deepEqual(await page.evaluate(() => saved.at(-1)), [
      {id:"climate", type:"builtin"}, {id:"security", type:"builtin", title:"Home safe"}, {id:"kitchen", type:"builtin"},
      {id:"weather", type:"builtin"}, {id:"devices", type:"builtin"}, {id:"lights", type:"builtin"}, {id:"ai", type:"builtin"},
      {id:"tile_1", type:"area", title:"Study room", area:"Study"},
      {id:"tile_2", type:"entities", title:"Workshop", entities:["switch.pump"]},
    ]);
    assert.deepEqual(await ids(), ["climate", "security", "kitchen", "weather", "devices", "lights", "ai", "tile_1", "tile_2"]);
    assert.equal(await text("tile_2"), "1 on");
    // and puts them back again: at nine tiles nothing more can be added, a hidden one can be shown once there is
    // room, and every tile can be returned to the default set
    await page.evaluate(() => { edit("tiles"); });
    assert.equal(await editor.getByRole("button", {name:"Show"}).isDisabled(), true);
    assert.equal(await editor.getByRole("button", {name:"Add a room tile"}).isDisabled(), true);
    await editor.getByRole("button", {name:"Remove tile 9"}).click();
    await editor.getByRole("button", {name:"Show"}).click();
    assert.equal(await editor.getByLabel("Tile name").count(), 9);
    await editor.getByRole("button", {name:"Use the default tiles"}).click();
    await page.waitForFunction(() => !document.querySelector("sentient-dashboard-tiles") && card._tileMeta.size === 8);
    assert.equal(await page.evaluate(() => saved.at(-1)), null);
    assert.deepEqual(await ids(), ["security", "cameras", "climate", "kitchen", "weather", "devices", "lights", "ai"]);

    // someone who is not an administrator sees the tiles but has no way to change them
    await open({dashboard_tiles:[{id:"lights"}]}, {admin:false});
    assert.deepEqual(await ids(), ["lights"]);
    await page.evaluate(() => edit("tiles"));
    assert.equal(await page.locator("sentient-dashboard-tiles").count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    server.close();
  }
});
