const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium} = require("playwright");

const root = process.env.SENTIENT_DASHBOARD_BASELINE || resolve(__dirname, "../custom_components/sentient/frontend");
const fixture = `<!doctype html>
<meta charset="utf-8">
<style>body{margin:0;background:#04070c}</style>
<script>
window.players = [];
window.nativeTalk = 0;
window.moreInfo = [];
window.mockSubscriptions = [];
window.forecasts = [];
window.services = [];
window.edit = async (what) => (await import("/sentient_frontend/sentient-dashboard-editors.js")).openEditor(card._hass, what, document.body);
document.addEventListener("hass-more-info", (e) => moreInfo.push(e.detail.entityId));
customElements.define("mock-dashboard-camera", class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({mode:"open"});
    const video = root.appendChild(document.createElement("video"));
    video.muted = video.autoplay = video.playsInline = true;
    video.style.width = "100%";
    const source = document.createElement("canvas");
    source.width = 320;
    source.height = 200;
    const ctx = source.getContext("2d");
    let frame = 0;
    const draw = () => {
      ctx.fillStyle = "#0b2433";
      ctx.fillRect(0, 0, 320, 200);
      ctx.fillStyle = "#53b8bd";
      ctx.fillRect(frame++ % 280, 108, 40, 18);
      ctx.font = "20px sans-serif";
      ctx.fillText("Synthetic video", 80, 90);
    };
    draw();
    this.timer = setInterval(draw, 100);
    video.srcObject = source.captureStream(10);
    this.video = video;
  }
  disconnectedCallback() {
    clearInterval(this.timer);
    this.video.srcObject.getTracks().forEach((track) => track.stop());
  }
});
window.loadCardHelpers = async () => ({createCardElement(config) {
  const node = document.createElement(config.type === "picture-entity" && window.useMockVideo ? "mock-dashboard-camera" : "div");
  node.dataset.native = config.type;
  if (config.type === "picture-entity") players.push(node);
  if (config.type === "button") {
    const action = document.createElement("ha-card");
    action.addEventListener("action", () => {if (config.tap_action.action === "assist") nativeTalk++;});
    node.attachShadow({mode:"open"}).append(action);
  }
  return node;
}});
window.connectHome = (home, mode, language) => {
  const deck = document.createElement("sentient-dashboard-card");
  document.body.append(deck);
  deck.setConfig(mode === "preview" ? {preview_settings:home.options} : {});
  const connection = {
    subscribeEvents:async (fn) => {
      mockSubscriptions.push(fn);
      return () => mockSubscriptions.splice(mockSubscriptions.indexOf(fn), 1);
    },
    subscribeMessage:async (fn, message) => {
      forecasts.push(message);
      fn({forecast:[{datetime:"2026-11-29", temperature:11, condition:"cloudy"}]});
      return () => forecasts.splice(forecasts.indexOf(message), 1);
    },
  };
  const groupRevisions = {lights:"auto",devices:"auto"};
  const state = {states:home.states, entities:home.entities, areas:home.areas, devices:home.devices, connection,
    ...(language && {language, locale:{language}}),
    user:{is_admin:mode !== "viewer"},
    callService:(...args) => services.push(args),
    callWS:async msg => {
      if (msg.type === "sentient/dashboard/save_groups") {
        if (mode === "viewer" || msg.revision !== groupRevisions[msg.section]) throw Error("Could not save layout");
        const groups = home.options.dashboard_groups ||= {};
        if (msg.groups === null) delete groups[msg.section];
        else groups[msg.section] = msg.groups;
        groupRevisions[msg.section] += "-saved";
        for (const notify of mockSubscriptions) notify();
        return {revision:groupRevisions[msg.section]};
      }
      if (msg.type !== "sentient/dashboard") throw Error("Unexpected command");
      if (mode === "preview") throw {code:"unknown_command"};
      if (mode === "unauthorized") throw {code:"unauthorized"};
      return {enabled:home.enabled !== false, settings:home.options,
        ...(mode !== "viewer" && {group_revisions:{...groupRevisions}})};
    }
  };
  deck.hass = state;
  window.card = deck;
  window.change = (id, value, attrs) => {
    state.states = {...state.states, [id]:{...state.states[id], state:value, attributes:{...state.states[id]?.attributes, ...attrs}}};
    deck.hass = {...state};
  };
  window.disable = () => {home.enabled = false; for (const notify of mockSubscriptions) notify();};
};
</script>
<script type="module" src="/sentient_frontend/sentient-dashboard-card.js"></script>`;

const state = (id, value, attributes = {}) => ({entity_id:id,state:value,attributes});
const house = {
  states:Object.fromEntries([
    state("camera.porch", "streaming", {friendly_name:"Porch"}),
    state("camera.drive", "idle", {friendly_name:"Drive"}),
    state("camera.duplicate", "idle"),
    state("climate.downstairs", "heat", {current_temperature:19.3, temperature:20, hvac_action:"heating"}),
    state("climate.other", "idle", {current_temperature:24}),
    state("alarm_control_panel.perimeter", "disarmed"),
    state("binary_sensor.entry", "on", {device_class:"door", friendly_name:"Side door"}),
    state("binary_sensor.drive_person", "on"),
    state("light.island", "on", {friendly_name:"Island"}),
    state("light.office", "off", {friendly_name:"Office light"}),
    state("light.hidden", "on", {friendly_name:"Accent strip"}),
    state("switch.pump", "off"),
    state("water_heater.boiler", "heating"),
    state("weather.roof", "rainy", {temperature:9.4}),
    state("assist_satellite.front", "idle", {friendly_name:"Front desk"}),
    state("sensor.renamed_house", "awake"),
    state("sensor.renamed_ai", "awake", {ai:{today:12}, features:{on:18, working:11, quiet:2, new:3, problem:1}}),
  ].map((s) => [s.entity_id,s])),
  options:{
    persona:"Orbit", door_camera:["camera.porch"], clip_cameras:["camera.drive"], ignore_cameras:["camera.duplicate"],
    heating_entities:["climate.downstairs"], camera_security_entries:["binary_sensor.entry"],
    camera_security_sensors:["binary_sensor.drive_person"], briefing_weather:["weather.roof"],
    speakers:["assist_satellite.front"], sentient_dashboard_alarm:["alarm_control_panel.perimeter"],
  },
  entities:{
    "sensor.renamed_house":{entity_id:"sensor.renamed_house", platform:"sentient",translation_key:"house"},
    "sensor.renamed_ai":{entity_id:"sensor.renamed_ai", platform:"sentient",translation_key:"mind"},
    "light.island":{area_id:"kitchen"},
    "light.office":{area_id:"study"},
    "light.hidden":{hidden_by:"user"},
    "water_heater.boiler":{device_id:"boiler"},
  },
  areas:{kitchen:{name:"Kitchen"},study:{name:"Study"}}, devices:{boiler:{area_id:"kitchen"}},
};
const flat = {
  states:Object.fromEntries([
    state("light.corner", "on"), state("weather.city", "sunny", {temperature:23.2}),
    state("sensor.another_alias", "awake", {ai:{today:3}}),
  ].map((s) => [s.entity_id,s])),
  entities:{"sensor.another_alias":{entity_id:"sensor.another_alias", platform:"sentient", translation_key:"mind"}},
  options:{persona:"Nova", briefing_weather:"weather.city"},
};
// Nine cameras: the dashboard counts every one of them and opens only as many live pictures as asked for.
const nineCameras = Object.fromEntries(
  Array.from({length:9}, (_, i) => [`camera.cam${i}`, state(`camera.cam${i}`, "recording", {friendly_name:`Cam ${i}`})]));
const many = {
  states:{...nineCameras},
  options:{persona:"Orbit"},
};
const manyAll = {
  states:{...nineCameras},
  options:{persona:"Orbit", sentient_dashboard_cameras:9},
};

async function dashboardServer() {
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/" || path === "/sentient-dashboard") {
      res.writeHead(200, {"content-type":"text/html"}).end(fixture);
      return;
    }
    const file = path.match(/^\/sentient_frontend\/(sentient-(?:dashboard-(?:card|holo|groups|tiles|panes|pages|popups|editors)|i18n)\.js|vendor\/three-r170\.js|i18n\/(?:house\/)?[a-z-]+\.json)$/)?.[1];
    if (!file) {res.writeHead(404).end(); return;}
    const type = file.endsWith(".json") ? "application/json" : "text/javascript";
    try {res.writeHead(200, {"content-type":type}).end(await fs.readFile(join(root, file)));}
    catch {res.end();}
  });
  await new Promise((ready) => server.listen(0,"127.0.0.1",ready));
  return server;
}

function launchDashboardBrowser() {
  const executablePath = process.env.SENTIENT_DASHBOARD_CHROMIUM;
  return chromium.launch({
    ...(executablePath && {executablePath}),
    args:["--no-sandbox","--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"],
  });
}

test("dashboard follows Sentient settings in different homes and keeps native feeds mounted", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const url = `http://127.0.0.1:${server.address().port}`;
    const errors = [];
    const newPage = async () => {
      const page = await browser.newPage({viewport:{width:1280,height:820}});
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {if (m.type() === "error" && /WebGL|THREE/.test(m.text())) errors.push(m.text());});
      return page;
    };
    let page = await newPage();
    const open = async (profile, mode, language) => {
      await page.goto(url);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      await page.evaluate(([selected, type, lang]) => connectHome(selected, type, lang), [profile,mode,language]);
    };
    const text = (id, selector = "output") => page.locator(`[data-group="${id}"] ${selector}`).textContent();
    await open(house);
    await page.waitForFunction(() => card._holo?.filamentPlate.visible && players.length === 2);
    await page.waitForFunction(() => card._holo.synapseBurst?.repeating);
    assert.equal(await text("ai"), "12 jobs");
    assert.equal(await text("lights"), "1/2");
    assert.equal(await text("climate"), "19.3°");
    assert.equal(await text("weather"), "9.4°");
    assert.equal(await text("security","small"), "1 open");
    assert.equal(await text("cameras"), "Person");
    assert.equal((await page.locator(".brand").textContent()).trim(), "");
    assert.deepEqual(await page.locator(".rail h2 .ttl").allTextContents(),
      ["Perimeter","Attention","Sentient Stream","Situation","Lights","Core Vitals","Voice Nodes"]);
    // 1.78: the Features ring (working out of switched on), amber with a problem, on the same row as the others
    const rings = await page.evaluate(() => [...card.shadowRoot.querySelectorAll(".vit .vr")].map((r) => ({
      text:r.textContent.trim(), amber:r.classList.contains("a"), top:Math.round(r.getBoundingClientRect().top)})));
    const features = rings.find((r) => r.text.startsWith("11/18"));
    assert.ok(features, JSON.stringify(rings));
    assert.equal(features.text, "11/18Features1 to check");
    assert.equal(features.amber, true);
    assert.equal(new Set(rings.map((r) => r.top)).size, 1, `rings wrapped onto a second row: ${JSON.stringify(rings)}`);
    assert.deepEqual(await page.evaluate(() => card._held), [
      "security:binary_sensor.entry","cameras:binary_sensor.drive_person","climate:climate.downstairs","kitchen:water_heater.boiler",
    ]);
    await page.waitForFunction(() => new Set(card._holo.synapseBursts.map((burst) => burst.source)).size === 4);
    assert.equal(await page.evaluate(() => card._holo.r.getContext().getError()), 0);
    assert.equal(await page.evaluate(() => card._holo.r.info.render.calls), 36);
    if (process.env.SENTIENT_DASHBOARD_SCREEN) await page.screenshot({path:process.env.SENTIENT_DASHBOARD_SCREEN});
    // an upright screen (a tablet or fridge screen turned on its side) gets the upright layout, and back again
    await page.setViewportSize({width:800,height:1280});
    await page.waitForFunction(() => card._stage.classList.contains("portrait"));
    const upright = await page.evaluate(() => {
      const box = (el) => el.getBoundingClientRect();
      const stage = box(card._stage), tiles = [...card.shadowRoot.querySelectorAll(".tile")].map(box);
      const rails = [...card.shadowRoot.querySelectorAll(".rail")].map(box), dock = box(card.shadowRoot.querySelector(".dock"));
      const inside = (r) => r.left >= stage.left - 1 && r.right <= stage.right + 1 && r.top >= stage.top - 1 && r.bottom <= stage.bottom + 1;
      return {inside:[...tiles, ...rails, dock].every(inside), below:Math.min(...rails.map((r) => r.top)) >= Math.max(...tiles.map((t) => t.bottom)),
        sideBySide:rails[0].right <= rails[1].left, aboveDock:Math.max(...rails.map((r) => r.bottom)) <= dock.top, fills:stage.width > 720};
    });
    assert.deepEqual(upright, {inside:true, below:true, sideBySide:true, aboveDock:true, fills:true});
    if (process.env.SENTIENT_DASHBOARD_PORTRAIT) await page.screenshot({path:process.env.SENTIENT_DASHBOARD_PORTRAIT});
    await page.setViewportSize({width:1280,height:820});
    await page.waitForFunction(() => !card._stage.classList.contains("portrait"));
    await page.locator('[data-group="cameras"]').click();
    assert.equal(await page.locator(".camera-deck").getAttribute("aria-hidden"), "false");
    assert.equal(await page.evaluate(() => players.every((node) => node.isConnected)), true);
    await page.getByRole("button",{name:"Close"}).click();
    await page.locator('[data-group="lights"]').click();
    await page.locator(".entity-group h3").first().waitFor();   // the pop-up's layout loads with the page, a slow machine takes longer
    assert.deepEqual(await page.locator(".entity-group h3").allTextContents(), ["Kitchen","Study"]);
    assert.equal(await page.locator("[data-edit-groups], [data-edit-tiles]").count(), 0);  // editing lives in Sentient Settings now
    await page.evaluate(() => { edit("lights"); });
    const editor = page.locator("sentient-dashboard-groups");
    await editor.getByRole("button",{name:"Remove Island", exact:true}).click();
    await editor.getByRole("button",{name:"Remove group 1", exact:true}).click();
    await editor.getByLabel("Group name").fill("Work lights");
    await editor.getByRole("button",{name:"Add group", exact:true}).click();
    await editor.getByLabel("Group name").nth(1).fill("Evening lights");
    await editor.getByLabel("Add an entity").nth(1).selectOption("light.hidden");
    await editor.getByRole("button",{name:"Move group 2 up", exact:true}).click();
    await editor.getByRole("button",{name:"Save groups"}).click();
    await page.waitForFunction(() => card._profile.lights.includes("light.hidden") && !card._profile.lights.includes("light.island"));
    assert.deepEqual(await page.locator(".entity-group h3").allTextContents(), ["Evening lights","Work lights"]);
    await page.getByRole("button",{name:"Close"}).click();
    await page.getByRole("button",{name:"Lights off"}).click();
    assert.deepEqual(await page.evaluate(() => services.at(-1)), ["light","turn_off",{entity_id:["light.hidden","light.office"]}]);

    await page.locator('[data-group="devices"]').click();
    await page.evaluate(() => { edit("devices"); });
    await editor.getByRole("button",{name:"Remove group 1",exact:true}).click();
    await editor.getByRole("button",{name:"Save groups"}).click();
    await page.waitForFunction(() => card._profile.devices.length === 0 && !document.querySelector("sentient-dashboard-groups"));
    await page.evaluate(() => { edit("devices"); });
    await editor.getByRole("button",{name:"Use automatic grouping"}).click();
    await editor.getByRole("button",{name:"Save groups"}).click();
    await page.waitForFunction(() => card._profile.devices.includes("switch.pump") && !document.querySelector("sentient-dashboard-groups"));
    await page.getByRole("button",{name:"Close"}).click();
    assert.equal(await page.evaluate(() => players.length), 2);
    assert.equal(await page.evaluate(() => players.every((node) => node.isConnected)), true);
    await page.locator(".core[data-talk]").click();
    await page.waitForFunction(() => nativeTalk === 1);
    await page.evaluate(() => {
      change("binary_sensor.entry","off");
      change("binary_sensor.drive_person","off");
      change("weather.roof","rainy",{temperature:10.2});
      change("assist_satellite.front","processing");
      change("light.office","on");
      change("switch.pump","on");
    });
    await page.waitForFunction(() => card._mode === "think" && !card._held.some((source) => source.startsWith("security:")));
    await page.waitForFunction(() => card._holo.synapseBursts.filter((burst) => !burst.repeating).length >= 2);
    assert.equal(await text("weather"), "10.2°");
    await page.locator('.navs [data-page="cameras"]').click();
    await page.waitForFunction(() => card._page === "cameras" && card._cameraDeck.classList.contains("page-feeds"));
    assert.equal(await page.evaluate(() => players.length), 2);
    assert.equal(await page.evaluate(() => players.every((node) => node.isConnected)), true);
    // the pages module loads on the first page visit, so its text can arrive after the page is chosen
    await page.waitForFunction(() => /Vision Intel/.test(card.shadowRoot.querySelector(".deep-page")?.textContent || ""));
    assert(await page.locator(".deep-page").textContent().then((text) => text.includes("Vision Intel") && text.includes("Incident Review")));
    await page.locator('.navs [data-page="climate"]').click();
    await page.waitForFunction(() => card._page === "climate");
    assert(await page.locator(".deep-page").textContent().then((text) => text.includes("Thermal Core")));
    await page.locator('.navs [data-page="weather"]').click();
    await page.waitForFunction(() => card._page === "weather" && forecasts.length === 2 && forecasts.map((m) => m.forecast_type).sort().join() === "daily,hourly");
    assert(await page.locator(".deep-page").textContent().then((text) => text.includes("7-day Outlook") && text.includes("11°")));
    await page.locator('.navs [data-page="mind"]').click();
    await page.waitForFunction(() => card._page === "mind" && forecasts.length === 0);
    assert(await page.locator(".deep-page").textContent().then((text) => text.includes("Self-awareness")));
    await page.locator('.navs [data-page="home"]').click();
    await page.waitForFunction(() => card._page === "home");
    assert.equal(await page.evaluate(() => players.length), 2);
    await page.evaluate(() => disable());
    await page.waitForFunction(() => !card._holo && !card._raf && players.every((node) => !node.isConnected));

    await open(flat);
    await page.waitForFunction(() => card._holo?.filamentPlate.visible);
    assert.equal(await text("ai"), "3 jobs");
    assert.equal(await text("lights"), "1/1");
    assert.equal(await text("climate"), "—");
    assert.equal(await text("cameras"), "—");
    assert.equal(await page.evaluate(() => players.length), 0);
    const state = await page.evaluate(() => {
      const holo = card._holo;
      card.remove();
      return [holo.disposed, card._raf, mockSubscriptions.length];
    });
    assert.deepEqual(state, [true,0,0]);

    await open(flat,"preview");
    await page.waitForFunction(() => card._profile !== null && card._profile.persona === "Nova");
    await open(flat,"unauthorized");
    await page.waitForFunction(() => card._status.textContent.includes("unavailable"));
    assert.equal(await page.evaluate(() => Boolean(card._holo)), false);
    assert.deepEqual(errors,[]);

    // The 3D centre is covered above. The homes below are about cameras and languages, so they get a new browser that
    // never loads it: after minutes of drawing it in software, a slow runner's browser could stall for 30 seconds.
    await browser.close();
    browser = await launchDashboardBrowser();
    page = await newPage();
    await page.route("**/sentient-dashboard-holo.js*", (route) => route.abort());
    // Nine cameras: the tile counts all of them, and only the asked-for number of live pictures open.
    await open(many);
    await page.waitForFunction(() => card._profile?.cameras.length === 9);
    assert.equal(await text("cameras"), "9/9 live");
    assert.equal(await page.evaluate(() => players.length), 4);
    await open(manyAll);
    await page.waitForFunction(() => card._profile?.cameras.length === 9);
    assert.equal(await text("cameras"), "9/9 live");
    assert.equal(await page.evaluate(() => players.length), 9);
    assert.deepEqual(errors,[]);

    // The quotation marks are decorative, not part of the catalogue lookup.
    const said = "I couldn't confirm the tv studio was on after the request. It may not have received the command.";
    const written = "Non sono riuscito a confermare che tv studio fosse acceso dopo la richiesta. Potrebbe non aver ricevuto il comando.";
    const italian = structuredClone(flat);
    italian.states["sensor.recent_speech"] = {entity_id:"sensor.recent_speech", state:"ok", attributes:{
      log:[{time:"2026-12-04T09:00:00Z", said}],
    }};
    italian.entities["sensor.recent_speech"] = {
      entity_id:"sensor.recent_speech", platform:"sentient", translation_key:"last_spoken",
    };
    await open(italian, undefined, "it");
    await page.locator(".ev .x span", {hasText:written}).waitFor();
    assert.ok((await page.locator(".ev .x").textContent()).endsWith(`“${written}”`));

    // In Polish the dashboard and its group editor (its own shadow root) follow the house's language (#282).
    await open(house, undefined, "pl");
    await page.waitForFunction(() => card._i18nUpdate && card._profile !== null);
    await page.evaluate(() => { edit("lights"); });
    const polish = page.locator("sentient-dashboard-groups");
    await polish.getByLabel("Nazwa grupy").first().waitFor();
    await polish.getByRole("button",{name:"Dodaj grupę", exact:true}).waitFor();
    await polish.getByRole("button",{name:"Usuń grupę 1", exact:true}).waitFor();
    assert.deepEqual(errors,[]);
  } finally {
    await browser?.close();
    server.close();
  }
});

test("Italian Mind empty states and Recent Visits captions render on the dashboard", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const page = await browser.newPage({viewport:{width:1280,height:820}});
    // The page must render its text even on a device without WebGL.
    await page.route("**/sentient-dashboard-holo.js", (route) => route.abort());
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    const italian = structuredClone(flat);
    const caption = "Una persona con <una borsa> & un pacco.";
    italian.states["sensor.synthetic_visits"] = state("sensor.synthetic_visits", "3", {recent:[
      {description:"A person with a bag", written_description:caption, time:"2026-12-04T10:00:00Z"},
      {description:"Saved English caption", time:"2026-12-04T09:00:00Z"},
      {time:"2026-12-04T08:00:00Z"},
    ]});
    italian.entities["sensor.synthetic_visits"] = {entity_id:"sensor.synthetic_visits", platform:"sentient", translation_key:"visitors"};
    await page.evaluate((home) => connectHome(home, undefined, "it"), italian);
    await page.locator('.navs [data-page="mind"]').dispatchEvent("click");
    await page.getByText("Nessuna novità durante la notte.", {exact:true}).waitFor({timeout:10000});
    await page.getByText("Niente al momento.", {exact:true}).waitFor({timeout:10000});
    await page.locator('.navs [data-page="cameras"]').dispatchEvent("click");
    const visits = page.locator(".inc");
    const freshCaption = visits.getByText(caption, {exact:true});
    await freshCaption.waitFor({timeout:10000});
    assert.equal(await freshCaption.locator("*").count(), 0);
    await visits.getByText("Saved English caption", {exact:true}).waitFor({timeout:10000});
    await visits.getByText("Attività alla porta", {exact:true}).waitFor({timeout:10000});
  } finally {
    await browser?.close();
    server.close();
  }
});

test("a link to one page of the dashboard still opens it after Home Assistant moves on to the first view", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const page = await browser.newPage({viewport:{width:1280,height:820}});
    const url = `http://127.0.0.1:${server.address().port}`;
    const move = (to) => page.evaluate((to) => { history.replaceState(null, "", to); window.dispatchEvent(new CustomEvent("location-changed")); }, to);
    const showing = () => page.evaluate(() => [location.pathname, location.hash, card._page]);
    await page.goto(`${url}/sentient-dashboard#cameras`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    await move("/sentient-dashboard/home");   // what Home Assistant does with a dashboard's bare address
    await page.evaluate((home) => connectHome(home), flat);
    await page.waitForFunction(() => card._profile);
    assert.deepEqual(await showing(), ["/sentient-dashboard/home", "#cameras", "cameras"]);
    await page.evaluate(() => { location.hash = ""; });
    await page.waitForFunction(() => card._page === "home");
    await move("/sentient-dashboard/home");
    assert.deepEqual(await showing(), ["/sentient-dashboard/home", "", "home"], "a link is followed once");
    await move("/sentient-dashboard#climate");   // from an automation, with the dashboard already open
    await move("/sentient-dashboard/home");
    assert.deepEqual(await showing(), ["/sentient-dashboard/home", "#climate", "climate"]);
    await move("/sentient-dashboard#mind");
    await move("/lovelace/home");
    assert.equal((await showing())[1], "", "another dashboard has nothing to do with it");
  } finally {
    await browser?.close();
    server.close();
  }
});

test("dashboard clears retired timers and ignores a subscription resolving after reconnect", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const page = await browser.newPage({viewport:{width:1280,height:820}});
    await page.goto(`http://127.0.0.1:${server.address().port}/sentient-dashboard`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    await page.evaluate((home) => connectHome(home), flat);
    await page.waitForFunction(() => card._profile && mockSubscriptions.length === 1);
    await page.waitForFunction(() => card._holo?.r.info.render.calls > 0);
    // A renderer that has recovered from earlier losses must get a fresh retry budget.
    await page.evaluate(() => { card._retries = 3; });
    // The next drawn frame does it. How long a frame takes isn't tested: a busy runner drawing in software can need over 5 s.
    await page.waitForFunction(() => card._retries === 0);
    const timers = await page.evaluate(() => {
      const hass = card._hass;
      const now = Date.now;
      const wallTime = now();
      Date.now = () => wallTime;
      let prior;
      let peak = 0;
      try {
        for (let i = 0; i < 30; i++) {
          const id = `sensor.echo_${i}_next_timer`;
          const state = new Date(wallTime + 120000).toISOString();
          card.hass = {...hass, entities:{...hass.entities}, states:{...hass.states, [id]:{state}}};
          peak = Math.max(peak, card._timerTotals.size);
          prior = id;
        }
        Date.now = () => wallTime + 60000;
        card._updateClock();
        const [timer] = card._timers;
        const clockNode = card._time.firstChild;
        const badge = card._summary.querySelector("small");
        const badgeNode = badge.firstChild;
        card._updateClock();
        const stableText = clockNode === card._time.firstChild && badgeNode === badge.firstChild;
        card.hass = {...card._hass, states:{...card._hass.states, [prior]:{state:"unknown"}}};
        card._updateClock();
        return {peak, stableText, size:card._timerTotals.size, left:timer.left, total:timer.total};
      } finally { Date.now = now; }
    });
    assert.deepEqual(timers, {peak:1, stableText:true, size:0, left:60, total:120});

    const subscription = await page.evaluate(async () => {
      let pending, oldListener, oldUnsubscribed = 0, oldLoads = 0, newCalls = 0, newUnsubscribed = 0;
      const base = card._hass;
      card.hass = {...base, callWS:async (...args) => {oldLoads++; return base.callWS(...args);},
        connection:{subscribeEvents(listener) {
          oldListener = listener;
          return new Promise((resolve) => { pending = resolve; });
        }}};
      await Promise.resolve();
      card.remove();
      card.hass = {...base, connection:{async subscribeEvents() {
        newCalls++;
        return () => {newUnsubscribed++;};
      }}};
      document.body.append(card);
      await Promise.resolve();
      oldListener();
      pending(() => {oldUnsubscribed++;});
      await Promise.resolve();
      card.remove();
      return {oldUnsubscribed, oldLoads, newCalls, newUnsubscribed};
    });
    assert.deepEqual(subscription, {oldUnsubscribed:1, oldLoads:1, newCalls:1, newUnsubscribed:1});
  } finally {
    await browser?.close();
    server.close();
  }
});

test("dashboard soak probe measures real rendering and synthetic video through navigation and recovery", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const page = await browser.newPage({
      viewport:{width:1280,height:820}, deviceScaleFactor:1,
      userAgent:"Mozilla/5.0 (Linux; Android 14; Tablet) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36 Fully Kiosk",
    });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/sentient-dashboard`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    await page.addScriptTag({path:resolve(__dirname, "../scripts/dashboard-soak.js")});
    await page.evaluate((home) => {
      window.useMockVideo = true;
      connectHome(home);
    }, house);
    await page.waitForFunction(() => card._holo?.filamentPlate.visible &&
      card._holo.r.info.render.calls > 0 && sentientDashboardSoak.snapshot(card).cameras.every((camera) => camera.decoded > 0));
    // One submitted frame isn't steady drawing: the graphics process may still be building shaders, and no new
    // frame starts until it has. Measure once several have gone through.
    await page.evaluate(() => { window.seenDraws = new Set(); });
    await page.waitForFunction(() => card._lastDraw && seenDraws.add(card._lastDraw).size > 3);
    // Use the standard capture window: software WebGL under parallel CI load
    // may not submit three real frames in a 1.5-second window.
    const sampleMs = Number(process.env.SENTIENT_DASHBOARD_SAMPLE_MS || 8000);
    const measure = () => page.evaluate(async (ms) => {
      const timer = setInterval(() => {
        change("climate.downstairs", "heat", {current_temperature:19 + (Math.round(performance.now() / 200) % 9) / 10});
      }, 250);
      try { return await sentientDashboardSoak.run(card, {minutes:[0], sampleMs:ms}); }
      finally { clearInterval(timer); }
    }, sampleMs);
    // A shared CI machine can stall its software graphics for a whole window (one frame in eight seconds on GitHub,
    // 22 December 2026), which leaves nothing to measure. Take another window then; a dashboard that has really
    // stopped drawing gives no frames in any of them and still fails below.
    let frames = await measure();
    for (let again = 0; again < 3 && frames[0].sample.calls.draws <= 2; again++) frames = await measure();
    const output = process.env.SENTIENT_DASHBOARD_SAMPLE_OUTPUT;
    if (output) await fs.writeFile(output + "-window.json", JSON.stringify(frames, null, 2));
    const [{sample, navigation}] = frames;
    assert.ok(sample.calls.draws > 2, JSON.stringify(sample));
    assert.equal(sample.calls.gradients, 0);
    assert.equal(sample.calls.rendererResize, 0);
    assert.equal(sample.calls.bloomResize, 0);
    assert.deepEqual(sample.before.gpu, sample.after.gpu);
    const identity = ({card, player, source}) => [card, player, source];
    for (const view of [navigation.vision, navigation.drawer]) {
      assert.equal(view.frames.length, 2);
      assert.ok(view.frames.every((frame) => frame.alreadyDecoded), JSON.stringify(view.frames));
      assert.deepEqual(view.cameras.map(identity), navigation.before.map(identity));
    }
    const hidden = await page.evaluate(() => {
      Object.defineProperty(document, "hidden", {configurable:true,value:true});
      document.dispatchEvent(new Event("visibilitychange"));
      const hidden = sentientDashboardSoak.snapshot(card);
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
      return hidden;
    });
    await page.waitForFunction(() => card._lastDraw > 0);
    const resumed = await page.evaluate(() => sentientDashboardSoak.snapshot(card));
    assert.equal(hidden.rafPending, false);
    assert.equal(resumed.rafPending, true);
    assert.equal(resumed.renderer, hidden.renderer);
    const recovery = await page.evaluate(() => sentientDashboardSoak.contextRecovery(card));
    assert.ok(recovery.supported && recovery.recovered);
    assert.deepEqual(recovery.after.cameras.map(identity), navigation.before.map(identity));
    assert.deepEqual(errors, []);
    if (output) {
      await fs.writeFile(output + ".json", JSON.stringify({frames, hidden, resumed, recovery}, null, 2));
      await page.screenshot({path:output + "-overview.png", scale:"css"});
      await page.locator('.navs [data-page="cameras"]').click();
      await page.waitForFunction(() => card._page === "cameras" && /Vision Intel/.test(card._pageElement.textContent));
      await page.screenshot({path:output + "-vision.png", scale:"css"});
    }
  } finally {
    await browser?.close();
    server.close();
  }
});

test("the next morning alarm shows on the status pane from the evening before, in the viewer's language", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const page = await browser.newPage({viewport:{width:1280,height:820}});
    const show = async (attributes, language) => {
      await page.goto(`http://127.0.0.1:${server.address().port}`);
      await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
      const home = structuredClone(house);
      home.states["sensor.renamed_house"].attributes = attributes;
      await page.evaluate(([fixture, lang]) => connectHome(fixture, undefined, lang), [home, language]);
      await page.locator(".sit").first().waitFor({timeout:10000});
      return page.locator(".sit").filter({has:page.locator("ha-icon[icon='mdi:alarm']")});
    };
    const at = (hours) => new Date(Date.now() + hours * 3600000).toISOString();
    let row = await show({next_alarm:at(8), warm_by_alarm:true}, "it");
    await row.filter({hasText:/Sveglia del mattino.*caldo per allora/s}).waitFor({timeout:10000});  // the words load after the row
    assert.match(await row.textContent(), /Sveglia del mattino/);
    assert.match(await row.textContent(), /caldo per allora/);
    row = await show({next_alarm:at(30), warm_by_alarm:true}, "it");
    assert.equal(await row.count(), 0);  // not until the evening before
    row = await show({next_alarm:at(8), warm_by_alarm:false}, "en");
    assert.match(await row.textContent(), /Morning alarm/);
    assert.doesNotMatch(await row.textContent(), /warm by then/);  // no promise about the heating when it doesn't follow the alarm
  } finally {
    await browser?.close();
    server.close();
  }
});

test("Thermal ignores automatically discovered equipment and uses only selected room readings", async () => {
  const server = await dashboardServer();
  let browser;
  try {
    browser = await launchDashboardBrowser();
    const page = await browser.newPage();
    const home = structuredClone(house);
    home.states["climate.downstairs"].attributes.current_temperature = 20;
    home.states["climate.downstairs"].attributes.temperature = 18.5;
    home.states["weather.roof"].attributes.temperature = -8;
    home.options.inside_sensors = ["sensor.printer"];
    for (const [name, value] of [["printer", "35"], ["outside", "-8"], ["hall", "18"], ["offline", "unavailable"]]) {
      const id = "sensor." + name;
      home.states[id] = state(id, value, {device_class:"temperature", unit_of_measurement:"°C"});
      home.entities[id] = {area_id:"study"};
    }
    const url = "http://127.0.0.1:" + server.address().port + "/sentient-dashboard";
    async function check(expectedRooms, expectedAverage) {
      await page.goto(url);
      await page.evaluate((fixture) => connectHome(fixture), home);
      await page.locator('.navs [data-page="climate"]').click();
      const thermal = page.locator(".deep-page");
      await thermal.getByText("House average", {exact:true}).waitFor();
      const readout = (label) => thermal.locator(".rd > div").filter({hasText:label}).locator("b").textContent();
      assert.equal(await readout("House average"), expectedAverage);
      assert.equal(await readout("Setpoint"), "18.5°");
      assert.equal(await readout("Outside"), "-8.0°");
      assert.equal(await thermal.locator(".dial .big").textContent(), expectedAverage);
      const shown = await thermal.locator("button.room").evaluateAll((nodes) => nodes.map((node) => node.dataset.entity));
      assert.deepEqual(shown, expectedRooms);
    }
    await check([], "20.0°");
    home.options.sentient_dashboard_room_temperatures = ["sensor.hall", "sensor.offline"];
    await check(["sensor.hall"], "19.0°");
    // The room's air shows on its tile only while the air coach is on, amber from the coach's limit, without changing the tile's height.
    home.states["sensor.study_co2"] = state("sensor.study_co2", "1450", {device_class:"carbon_dioxide", unit_of_measurement:"ppm"});
    home.entities["sensor.study_co2"] = {area_id:"study"};
    const tile = page.locator(".deep-page button.room");
    const height = await tile.evaluate((node) => node.getBoundingClientRect().height);
    assert.equal(await tile.locator(".air").count(), 0);
    home.options.air = {co2:1200, pm25:35};
    await check(["sensor.hall"], "19.0°");
    assert.equal(await tile.locator(".air").textContent(), "1450CO₂");
    assert.match(await tile.locator(".air").getAttribute("class"), /\bhi\b/);
    assert.equal(await tile.evaluate((node) => node.getBoundingClientRect().height), height);
    home.options.air = {co2:1500, pm25:35};
    await check(["sensor.hall"], "19.0°");
    assert.doesNotMatch(await tile.locator(".air").getAttribute("class"), /\bhi\b/);
  } finally {
    await browser?.close();
    server.close();
  }
});
