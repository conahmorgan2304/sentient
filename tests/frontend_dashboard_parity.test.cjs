// The dashboard's side panels, pages and tap-to-talk behave like the Sentient command centre: Now Playing takes over the
// stream panel, the thermal buttons call only the services they are drawn for, the rain radar loads only on a tap, and
// tap-to-talk runs the household's own script, button, automation or scene before falling back to Assist.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium, webkit} = require("playwright");

const root = resolve(__dirname, "../custom_components/sentient/frontend");
const now = Date.now();
const fixture = `<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#04070c}</style>
<script>
window.calls = [];
const state = (id, value, attributes = {}) => ({entity_id:id,state:value,attributes,last_changed:new Date(Date.now()-${40*60000}).toISOString()});
const S = [
 state("camera.front","streaming",{friendly_name:"Front Door"}), state("camera.drive","idle",{friendly_name:"Drive"}), state("camera.back","unavailable",{friendly_name:"Garden"}),
 state("alarm_control_panel.home","armed_home",{friendly_name:"Alarm"}),
 state("binary_sensor.front_door","on",{device_class:"door",friendly_name:"Front Door"}),
 state("binary_sensor.back_door","off",{device_class:"door",friendly_name:"Back Door"}),
 state("binary_sensor.kitchen_window","off",{device_class:"window",friendly_name:"Kitchen Window"}),
 state("binary_sensor.bed_window","on",{device_class:"window",friendly_name:"Bedroom Window"}),
 state("binary_sensor.gate","off",{device_class:"door",friendly_name:"Side Gate"}),
 state("binary_sensor.garage","unavailable",{device_class:"garage_door",friendly_name:"Garage Door"}),
 state("binary_sensor.drive_person_occupancy","off",{friendly_name:"Drive person occupancy"}),
 state("binary_sensor.front_person_occupancy","on",{friendly_name:"Front person occupancy"}),
 state("climate.living","heat",{friendly_name:"Living Room",current_temperature:20.1,temperature:21,hvac_action:"heating",hvac_modes:["off","heat","auto"]}),
 state("climate.bed","heat",{friendly_name:"Bedroom",current_temperature:18.4,temperature:19,hvac_action:"idle",hvac_modes:["off","heat","auto"]}),
 state("sensor.living_temp","20.1",{device_class:"temperature",friendly_name:"Living Room Temperature",unit_of_measurement:"°C"}),
 state("sensor.bed_temp","18.4",{device_class:"temperature",friendly_name:"Bedroom Temperature",unit_of_measurement:"°C"}),
 state("sensor.kitchen_temp","22.6",{device_class:"temperature",friendly_name:"Kitchen Temperature",unit_of_measurement:"°C"}),
 state("sensor.bath_temp","24.3",{device_class:"temperature",friendly_name:"Bathroom Temperature",unit_of_measurement:"°C"}),
 state("sensor.office_temp","16.0",{device_class:"temperature",friendly_name:"Office Temperature",unit_of_measurement:"°C"}),
 state("sensor.living_hum","48",{device_class:"humidity",unit_of_measurement:"%",friendly_name:"Living humidity"}),
 state("sensor.bath_hum","67",{device_class:"humidity",unit_of_measurement:"%",friendly_name:"Bath humidity"}),
 state("weather.home","partlycloudy",{friendly_name:"Home",temperature:9.4,apparent_temperature:6.8,humidity:81,pressure:1011,pressure_unit:"hPa",wind_speed:14,wind_speed_unit:"km/h",wind_bearing:225,cloud_coverage:62,uv_index:1}),
 state("sun.sun","above_horizon",{next_rising:new Date(Date.now()+${15*3600000}).toISOString(),next_setting:new Date(Date.now()+${3*3600000}).toISOString()}),
 state("media_player.kitchen_echo","playing",{friendly_name:"Kitchen Echo",media_title:"Everything In Its Right Place",media_artist:"Radiohead",media_content_type:"music",media_duration:251,media_position:80,media_position_updated_at:new Date().toISOString(),volume_level:.4}),
 state("media_player.living_echo","playing",{friendly_name:"Living Room Echo",media_title:"x",media_content_type:"music"}),
 state("assist_satellite.kitchen","idle",{friendly_name:"Kitchen Assist satellite"}), state("assist_satellite.living","listening",{friendly_name:"Living Room Assist satellite"}), state("assist_satellite.bed","unavailable",{friendly_name:"Bedroom Assist satellite"}),
 state("light.a","on",{friendly_name:"Lamp"}), state("switch.p","on",{friendly_name:"Plug"}),
 state("sensor.system_monitor_processor_use","23",{unit_of_measurement:"%"}), state("sensor.system_monitor_memory_use","61",{unit_of_measurement:"%"}), state("sensor.system_monitor_processor_temperature","52",{unit_of_measurement:"°C"}),
 state("sensor.door_battery","9",{device_class:"battery",unit_of_measurement:"%",friendly_name:"Back Door battery"}),
 state("sensor.waste_collection_schedule_refuse","Grey bin in 1 day",{friendly_name:"waste collection schedule refuse","${new Date(Date.now()+86400000).toISOString().slice(0,10)}":"Refuse"}),
 state("sensor.waste_collection_schedule_recycling","Recycling in 8 days",{friendly_name:"waste collection schedule recycling","${new Date(Date.now()+8*86400000).toISOString().slice(0,10)}":"Recycling"}),
 state("sensor.aisent_mind","awake",{ai:{today:42,average_per_day:50},reliability:{enabled:true,clean_rate:.96},self_test:{right:9,total:10},conversation_quality:{clarification_rate:.12},
   self:{status:[{name:"Speaking",status:"ok",why:""},{name:"Hearing",status:"ok",why:""},{name:"Cameras",status:"limited",why:"one offline"},{name:"Heating",status:"ok",why:""}]},
   cognitive_authority:{earned:false,progress:{household_reviewed:6,household_needed:10},why:["needs 4 more reviewed household incidents"]},
   thoughts:["Rain is likely after 4pm, so the washing should come in.","The boys' room has been cold for three nights running.","Frost forecast tonight so I will check the car."],
   learned_overnight:["Dinner is usually at six on weekdays."],lessons:["Do not announce the bins after nine."],wondering:["Is the study heating meant to stay on?"],asked:[],style_notes:["Brief"],appliances:[1,2],
   voice_timings:[{total_ms:1800},{total_ms:2400},{total_ms:5200},{total_ms:1600},{total_ms:2100},{total_ms:1900}],
   security_incidents:[{start:new Date(Date.now()-3600000).toISOString(),end:new Date(Date.now()-3500000).toISOString(),stage:"resolved",sources:["binary_sensor.front_person_occupancy"]}]}),
 state("sensor.aisent_health","ok",{issues:[{name:"Camera",text:"Garden camera is offline"}]}),
 state("sensor.aisent_house","awake"), state("sensor.aisent_room","Kitchen",{quiet_hours:false}),
 state("sensor.aisent_spoken","x",{log:[{time:new Date(Date.now()-600000).toISOString(),said:"The back door was left open."}],noticed:[{time:new Date(Date.now()-1200000).toISOString(),message:"Rabbit hutch light is still on"}]}),
 state("sensor.aisent_screen","x",{coming_up:[{what:"Dentist",at:new Date(Date.now()+86400000).toISOString()}]}),
 state("sensor.aisent_visitors","x",{recent:[{time:new Date(Date.now()-5400000).toISOString(),description:"Parcel left at the front door",parcel:true}]}),
 state("sensor.aisent_memories","412",{unit_of_measurement:"memories"}),
];
const keys={"sensor.aisent_mind":"mind","sensor.aisent_health":"health","sensor.aisent_house":"house","sensor.aisent_room":"likely_room","sensor.aisent_spoken":"last_spoken","sensor.aisent_screen":"screen","sensor.aisent_visitors":"visitors","sensor.aisent_memories":"memories"};
window.connectHome = (page) => {
  const deck = document.createElement("sentient-dashboard-card");
  document.body.append(deck); deck.setConfig({});
  const entities = Object.fromEntries(Object.entries(keys).map(([id,k])=>[id,{entity_id:id,platform:"sentient",translation_key:k}]));
  Object.assign(entities,{"sensor.living_temp":{area_id:"living"},"sensor.bed_temp":{area_id:"bed"},"sensor.kitchen_temp":{area_id:"kitchen"},"sensor.bath_temp":{area_id:"bath"},"sensor.office_temp":{area_id:"office"},"sensor.living_hum":{area_id:"living"},"sensor.bath_hum":{area_id:"bath"}});
  const days=["rainy","partlycloudy","sunny","cloudy","pouring","sunny","partlycloudy"];
  const hass = {states:Object.fromEntries(S.map(s=>[s.entity_id,s])),entities,areas:{living:{name:"Living Room"},bed:{name:"Bedroom"},kitchen:{name:"Kitchen"},bath:{name:"Bathroom"},office:{name:"Office"}},devices:{},
   config:{latitude:53.5,longitude:-2.8},locale:{language:"en"},language:"en",
   callService:(d,s,x)=>calls.push([d,s,x]),
   connection:{subscribeEvents:async()=>()=>{},subscribeMessage:async(fn,msg)=>{
      if(msg.forecast_type==="daily") fn({forecast:days.map((c,i)=>({datetime:new Date(Date.now()+i*86400000).toISOString(),condition:c,temperature:11+i%3,templow:4+i%2,precipitation_probability:[80,20,0,30,90,0,10][i]}))});
      else fn({forecast:Array.from({length:24},(_,i)=>({datetime:new Date(Date.now()+i*3600000).toISOString(),temperature:8+Math.sin(i/4)*3,precipitation_probability:i>6&&i<12?70:5}))});
      return ()=>{}}},
   callWS:async(msg)=>{ if(msg.type==="sentient/dashboard") return {enabled:true,settings:{persona:"Sentient",camera_security_entries:["binary_sensor.front_door","binary_sensor.back_door","binary_sensor.kitchen_window","binary_sensor.bed_window","binary_sensor.gate","binary_sensor.garage"],camera_security_sensors:["binary_sensor.drive_person_occupancy","binary_sensor.front_person_occupancy"],door_camera:["camera.front"],clip_cameras:["camera.drive","camera.back"],heating_entities:["climate.living","climate.bed"],briefing_weather:["weather.home"],sentient_dashboard_alarm:["alarm_control_panel.home"],speakers:["assist_satellite.kitchen","assist_satellite.living","assist_satellite.bed"],media_speakers:["media_player.kitchen_echo","media_player.living_echo"],inside_sensors:["sensor.living_temp","sensor.bed_temp","sensor.kitchen_temp","sensor.bath_temp","sensor.office_temp"]},group_revisions:{lights:"auto",devices:"auto"}}; if(msg.type==="history/history_during_period") return Object.fromEntries(msg.entity_ids.map(id=>[id,Array.from({length:60},(_,i)=>({s:String(30+Math.sin(i/5+id.length)*20)}))])); return {};}};
  deck.hass = hass; window.card = deck;
};
</script><script type="module" src="/sentient_frontend/sentient-dashboard-card.js"></script>`;

test("dashboard side panels, pages and tap-to-talk follow the command centre", async () => {
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") {res.writeHead(200, {"content-type":"text/html"}).end(fixture); return;}
    const file = path.match(/^\/sentient_frontend\/(sentient-(?:dashboard-(?:card|holo|groups|tiles|panes|pages|editors)|i18n)\.js|vendor\/three-r170\.js|i18n\/(?:house\/)?[a-z-]+\.json)$/)?.[1];
    if (!file) {res.writeHead(404).end(); return;}
    try {res.writeHead(200, {"content-type":file.endsWith(".json") ? "application/json" : "text/javascript"}).end(await fs.readFile(join(root, file)));}
    catch {res.end();}
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  let browser;
  try {
    browser = process.env.SENTIENT_DASHBOARD_WEBKIT ? await webkit.launch() : await chromium.launch(process.env.SENTIENT_DASHBOARD_CHROMIUM ? {
      executablePath:process.env.SENTIENT_DASHBOARD_CHROMIUM,
      args:["--no-sandbox","--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"],
    } : {args:["--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"]});
    const page = await browser.newPage({viewport:{width:1280, height:768}});
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    await page.evaluate(() => connectHome());
    const root = (selector) => page.locator(`sentient-dashboard-card >> ${selector}`);
    // a software-rendered WebGL page draws few frames, and Playwright waits for the target to hold still across frames:
    // press buttons from inside the page instead
    const tap = (selector, which = 0) => page.evaluate(([sel, n]) => {
      const nodes = card.shadowRoot.querySelectorAll(sel);
      if (!nodes.length) throw new Error("no " + sel);
      nodes[n < 0 ? nodes.length + n : n].click();
    }, [selector, which]);
    await page.waitForFunction(() => card._profile && card.shadowRoot.querySelector(".rail .per"));

    // Keep the top Core tile clear of the full status strip, including the Doors shortcut.
    await page.evaluate(() => card.setAttribute("panel", ""));
    for (const [width, height] of [[1280, 768], [1280, 640]]) {
      await page.setViewportSize({width, height});
      await page.waitForFunction(([w, h]) => Math.abs(Number(card._stage.style.getPropertyValue("--scale")) -
        Math.min(w / 1280, h / 768)) < .001, [width, height]);
      const {gap, scale, hit} = await page.evaluate(() => {
        const root = card.shadowRoot;
        const tile = root.querySelector(".tile");
        const strip = root.querySelector(".strip");
        const doors = [...strip.querySelectorAll("button")].find((button) => button.querySelector("span")?.textContent === "Doors");
        const box = doors.getBoundingClientRect();
        return {
          gap:tile.getBoundingClientRect().top - strip.getBoundingClientRect().bottom,
          scale:Number(card._stage.style.getPropertyValue("--scale")),
          hit:root.elementFromPoint(box.left + box.width / 2, box.bottom - 2)?.closest("button") === doors,
        };
      });
      assert.ok(gap >= 6 * scale, `top tile clearance at ${width}×${height}: ${gap}px`);
      assert.equal(hit, true, "Doors stays clickable at the bottom of its button");
    }
    await page.evaluate(() => card.removeAttribute("panel"));
    await page.setViewportSize({width:1280, height:768});

    // the side panels carry the house at a glance
    assert.deepEqual(await root(".rail h2 .ttl").allTextContents(),
      ["Perimeter","Attention","Now Playing","Situation","Core Vitals","Voice Nodes"]);
    const left = await root(".rail").nth(0).textContent(), right = await root(".rail").nth(1).textContent();
    assert.match(left, /Everything In Its Right Place/);
    assert.match(left, /Radiohead/);
    assert.match(right, /CPU23%Mem61%Temp52°/);  // system_monitor
    assert.match(right, /Kitchen/);

    // the music buttons call one media_player service each, on the player that is playing
    await tap('[data-call="media_player.media_play_pause"]');
    await tap('[data-call="media_player.media_next_track"]');
    await tap('[data-call="media_player.volume_up"]');
    assert.deepEqual(await page.evaluate(() => calls.map(([d, s, x]) => [d, s, x.entity_id])), [
      ["media_player","media_play_pause",["media_player.kitchen_echo"]],
      ["media_player","media_next_track",["media_player.kitchen_echo"]],
      ["media_player","volume_up",["media_player.kitchen_echo"]],
    ]);
    // a button cannot be turned into another service or onto another kind of entity
    await page.evaluate(() => {
      const b = card.shadowRoot.querySelector('[data-call="media_player.volume_up"]');
      b.dataset.call = "media_player.turn_off"; b.click();
      b.dataset.call = "media_player.volume_up"; b.dataset.target = "light.a"; b.click();
    });
    assert.equal(await page.evaluate(() => calls.length), 3);
    // stopped music hands the panel back
    await page.evaluate(() => {
      for (const id of ["media_player.kitchen_echo","media_player.living_echo"]) {
        card.hass = {...card._hass, states:{...card._hass.states, [id]:{...card._hass.states[id], state:"idle"}}};
      }
    });
    await page.waitForFunction(() => /Sentient Stream/.test(card.shadowRoot.textContent));

    // tap-to-talk: the house's own script, button, automation or scene; Assist only when none is chosen
    const talk = async (target) => {
      await page.evaluate((id) => {
        calls.length = 0; card._config = {...card._config, talk_script:id};
        card.hass = {...card._hass, states:{...card._hass.states, [id]:{entity_id:id, state:"on", attributes:{}}}};
      }, target);
      await tap(".core[data-talk]");
      return page.evaluate(() => calls.at(-1));
    };
    assert.deepEqual(await talk("script.wake_kitchen"), ["script","turn_on",{entity_id:"script.wake_kitchen"}]);
    assert.deepEqual(await talk("button.wake"), ["button","press",{entity_id:"button.wake"}]);
    assert.deepEqual(await talk("automation.wake"), ["automation","trigger",{entity_id:"automation.wake", skip_condition:true}]);
    assert.deepEqual(await talk("scene.wake"), ["scene","turn_on",{entity_id:"scene.wake"}]);

    // Climate: dial, set-point and mode buttons that only call the services they are drawn for
    await tap('.navs [data-page="climate"]');
    await page.waitForFunction(() => card._page === "climate" && card.shadowRoot.querySelector(".dial"));
    assert.match(await root(".deep-page").textContent(), /Thermal Core/);
    await page.evaluate(() => { calls.length = 0; });
    await tap('[data-call="climate.set_temperature"]', -1);
    await tap('[data-call="climate.set_hvac_mode"][data-mode="heat"]');
    const climate = await page.evaluate(() => calls.map(([d, s, x]) => [d, s, x]));
    assert.equal(climate[0][1], "set_temperature");
    assert.deepEqual(climate[0][2].entity_id, ["climate.living","climate.bed"]);
    assert.equal(climate[0][2].temperature, 20.5);
    assert.deepEqual(climate[1], ["climate","set_hvac_mode",{entity_id:["climate.living","climate.bed"], hvac_mode:"heat"}]);
    // an out-of-range set-point is clamped, and a mode the thermostat lacks is not sent
    await page.evaluate(() => {
      calls.length = 0;
      const b = card.shadowRoot.querySelector('[data-call="climate.set_temperature"]');
      b.dataset.value = "99"; b.click();
      const m = card.shadowRoot.querySelector('[data-call="climate.set_hvac_mode"]');
      m.dataset.mode = "cool"; m.click();
    });
    assert.deepEqual(await page.evaluate(() => calls), [["climate","set_temperature",{entity_id:["climate.living","climate.bed"], temperature:35}]]);

    // Weather: the hourly and daily forecasts, and a rain radar that stays unloaded until it is asked for
    await tap('.navs [data-page="weather"]');
    await page.waitForFunction(() => card._page === "weather" && card.shadowRoot.querySelector(".deep-page svg"));
    const weather = await root(".deep-page").textContent();
    for (const word of ["Wind","Humidity","Pressure","Sunrise","Sunset","7-day Outlook","Collections","Show rain radar"]) assert.match(weather, new RegExp(word));
    assert.equal(await root(".deep-page iframe").count(), 0);
    await tap('[data-radar="on"]');
    const radar = root(".deep-page iframe");
    await radar.waitFor();
    assert.match(await radar.getAttribute("src"), /^https:\/\/embed\.windy\.com\//);
    assert.equal(await radar.getAttribute("referrerpolicy"), "no-referrer");
    assert.match(await radar.getAttribute("sandbox"), /allow-scripts/);
    assert.doesNotMatch(await radar.getAttribute("sandbox"), /allow-top-navigation|allow-popups/);
    await tap('[data-radar="off"]');
    assert.equal(await root(".deep-page iframe").count(), 0);
    await tap('[data-radar="on"]');
    await tap('.navs [data-page="mind"]');
    await tap('.navs [data-page="weather"]');
    await page.waitForFunction(() => card._page === "weather");
    assert.equal(await root(".deep-page iframe").count(), 0);  // leaving the page closes the radar

    // Mind and Cameras pages
    await tap('.navs [data-page="mind"]');
    await page.waitForFunction(() => card._page === "mind" && card.shadowRoot.querySelector(".graph"));
    const mind = await root(".deep-page").textContent();
    for (const word of ["Self-awareness","Reasoning quality","Autonomy earned","Learned overnight","Curious about","Rain is likely after 4pm"]) assert.match(mind, new RegExp(word));
    await tap('.navs [data-page="cameras"]');
    await page.waitForFunction(() => card._page === "cameras");
    assert.match(await root(".deep-page").textContent(), /Incident Review/);
    // #322: render the reported Italian labels, including SVG text and both Mind states.
    await page.evaluate(() => {
      const hass = card._hass, id = "sensor.aisent_mind", mind = hass.states[id];
      card.hass = {...hass, language:"it", locale:{language:"it"},
        formatEntityState:(state) => state.entity_id === "alarm_control_panel.home" ? "Disattivo" : undefined,
        states:{...hass.states, [id]:{...mind, attributes:{...mind.attributes, thoughts:[], recent_conversations:[{}]}}}};
    });
    const checkLabels = async (view, labels) => {
      await tap(`.navs [data-page="${view}"]`);
      for (const text of labels) {
        await root(".deep-page").getByText(text, {exact:true}).waitFor({state:"attached", timeout:5000});
      }
    };
    await checkLabels("climate", ["Media della casa", "Variazione", "Profilo"]);
    await checkLabels("weather", ["Note sulle previsioni", "Note di Sentient", "Nulla di rilevante nelle previsioni."]);
    await checkLabels("cameras", ["Revisione degli incidenti"]);
    await checkLabels("mind", ["Senza errori", "Compreso", "Normale", "Pensieri e lezioni"]);
    const graph = await root(".deep-page svg.graph text:not(.cnt)").allTextContents();
    for (const label of ["Lezioni", "Conversazioni", "Incidenti", "Visite", "Domande", "Elettrodomestici"]) {
      assert.ok(graph.includes(label), `missing Italian graph label: ${label}`);
    }
    await page.evaluate(() => {
      const hass = card._hass, id = "sensor.aisent_mind", mind = hass.states[id];
      card.hass = {...hass, states:{...hass.states, [id]:{...mind,
        attributes:{...mind.attributes, ai:{...mind.attributes.ai, failing:true}}}}};
    });
    await root(".deep-page").getByText("Degradato", {exact:true}).waitFor({state:"attached"});
    await tap('.navs [data-page="home"]');
    await root('.tile[data-group="security"]').getByText("Disattivo", {exact:true}).waitFor({state:"attached"});
    await page.setViewportSize({width:3840, height:2090});
    const sizing = () => page.evaluate(() => {
      const stage = card._stage;
      const label = stage.querySelector(".tile output");
      return {
        zoom:Number(stage.style.getPropertyValue("--scale")),
        compensation:stage.style.getPropertyValue("--sentient-dash-text-scale"),
        font:parseFloat(getComputedStyle(label).fontSize),
        probeLeft:!!stage.querySelector(".sentient-text-zoom-probe"),
        tracking:Object.fromEntries([".navs button", ".dock button", ".strip .si b", ".strip .si span",
          ".pc b", ".status b", ".status small"].map(selector =>
          [selector, parseFloat(getComputedStyle(stage.querySelector(selector)).letterSpacing)])),
        perimeterWrap:getComputedStyle(stage.querySelector(".pc b")).whiteSpace,
        stripOverflow:getComputedStyle(stage.querySelector(".strip .si b")).textOverflow,
      };
    });
    await page.waitForFunction(() => Number(card._stage.style.getPropertyValue("--scale")) > 2.5);
    const regular = await sizing();
    assert.equal(regular.compensation, "");
    assert.equal(regular.font, 17);
    const spacing = async () => {
      const streamAndAttention = await page.evaluate(() => {
        const stage = card._stage;
        const label = stage.querySelector('.ev .x:has([aria-hidden="true"]) .k');
        const item = stage.querySelector(".att");
        return {
          activityLabel:label.offsetHeight,
          activityLine:parseFloat(getComputedStyle(label.parentElement).lineHeight),
          attentionBox:item.offsetHeight,
        };
      });
      await tap('.navs [data-page="mind"]');
      await page.waitForFunction(() => card._stage.querySelector(".self .li"));
      const selfCheckRow = await page.evaluate(() => card._stage.querySelector(".self .li").offsetHeight);
      await tap('.navs [data-page="home"]');
      return {...streamAndAttention, selfCheckRow};
    };
    const regularSpacing = await spacing();
    const checkSpacing = (actual) => {
      for (const [name, expected] of Object.entries(regularSpacing)) {
        // Native "normal" line metrics vary by the available fallback font.
        const tolerance = name.startsWith("activity") ? 2 : 4;
        assert.ok(expected > 0 && Math.abs(actual[name] - expected) <= tolerance,
          `${name} is ${actual[name]} design px; normal layout is ${expected}`);
      }
    };
    // #340: every page's text, not just Nucleo's, must keep its tracking when
    // the text fix is on, and SVG text (the thermal dial, charts, graph) must not be enlarged.
    const pageViews = ["home", "climate", "weather", "mind", "cameras"];
    const typography = async () => {
      const result = {};
      for (const view of pageViews) {
        await tap(`.navs [data-page="${view}"]`);
        await page.waitForFunction(v => card._page === v && (v === "home" || card.shadowRoot.querySelector(".deep-page .pane")), view);
        result[view] = await page.evaluate(() => [...card._stage.querySelectorAll("*")]
          .filter(el => el.getClientRects().length && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()))
          .map(el => {
            const style = getComputedStyle(el);
            return {name:`${el.tagName.toLowerCase()}.${el.getAttribute("class") || ""}`, svg:el instanceof SVGElement,
              tracking:parseFloat(style.letterSpacing) || 0, font:parseFloat(style.fontSize)};
          }));
      }
      await tap('.navs [data-page="home"]');
      return result;
    };
    const regularType = await typography();
    // Model the embedded WebKit report: its computed font is divided by the
    // ancestor's zoom. Test both detection and the CSS declarations it drives.
    await page.evaluate(() => {
      const actualStyle = window.getComputedStyle.bind(window);
      try {
        window.getComputedStyle = (el, pseudo) => el.classList.contains("sentient-text-zoom-probe")
          ? {fontSize:16 / Number(card._stage.style.getPropertyValue("--scale")) + "px"}
          : actualStyle(el, pseudo);
        card._needsTextCompensation = undefined;
        card._fit();
      } finally {
        window.getComputedStyle = actualStyle;
      }
    });
    const embedded = await sizing();
    checkSpacing(await spacing());
    const embeddedType = await typography();
    for (const view of pageViews) {
      const before = regularType[view], after = embeddedType[view];
      assert.ok(before.length > 5, `${view}: too little text measured`);
      assert.deepEqual(after.map(x => x.name), before.map(x => x.name), `${view}: page changed while measuring`);
      before.forEach((was, i) => {
        const now = after[i];
        assert.ok(Math.abs(now.tracking - was.tracking) < .01, `${view} ${was.name}: tracking ${was.tracking} became ${now.tracking}`);
        const expected = was.svg ? was.font : was.font * embedded.zoom;
        assert.ok(Math.abs(now.font - expected) < .05, `${view} ${was.name}: font ${now.font}, expected ${expected}`);
      });
      if (view === "climate") assert.ok(before.some(x => x.svg && x.name === "text.big"), "thermal dial number not measured");
    }
    assert.equal(embedded.zoom, regular.zoom);
    assert.equal(Number(embedded.compensation), embedded.zoom);
    assert.ok(Math.abs(embedded.font / embedded.zoom - 17) < .05);
    assert.equal(embedded.probeLeft, false);
    // A high zoom magnifies font-relative spacing a second time in the
    // affected path. Restored glyph height must not expand the tracking.
    assert.deepEqual(embedded.tracking, regular.tracking);
    assert.equal(embedded.tracking[".status b"], 5.76);
    assert.equal(regular.perimeterWrap, "nowrap");
    assert.equal(embedded.perimeterWrap, "normal");
    assert.equal(regular.stripOverflow, "clip");
    assert.equal(embedded.stripOverflow, "ellipsis");
    await page.setViewportSize({width:1000, height:625});
    await page.waitForFunction(() => Number(card._stage.style.getPropertyValue("--scale")) < .95);
    const compact = await sizing();
    assert.equal(Number(compact.compensation), compact.zoom);
    assert.ok(Math.abs(compact.font / compact.zoom - 17) < .05);
    assert.deepEqual(compact.tracking, regular.tracking);
    checkSpacing(await spacing());
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    server.close();
  }
});
// #340: the embedded WebKit text fix enlarges declared font sizes, and font-relative letter spacing would be enlarged
// with them. Keep dashboard tracking in design pixels so it scales only with the stage.
test("dashboard letter spacing stays in design pixels", async () => {
  const files = (await fs.readdir(root)).filter(name => /^sentient-dashboard-.*\.js$/.test(name));
  assert.ok(files.includes("sentient-dashboard-pages.js"));
  for (const name of files) {
    const source = await fs.readFile(join(root, name), "utf8");
    assert.doesNotMatch(source, /letter-spacing:\s*-?\d*\.?\d+em\b/, `${name} uses em letter spacing`);
  }
});
