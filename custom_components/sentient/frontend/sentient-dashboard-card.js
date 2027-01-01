/* Optional Sentient Dashboard. The card and its renderer are independent of other dashboards. */
(() => {
  if (customElements.get("sentient-dashboard-card")) return;

  const STAGE = {width:1280, height:768, x:640, y:360};
  // The phone layout: used below this width when upright, how wide it is drawn, and the height and middle of the orb's part.
  const PHONE = {below:600, width:340, hero:398, x:170, y:183};
  const CANVAS = {width:900, height:760, left:190, top:-20};
  // The built-in tiles, clockwise from the top: label, icon and the hologram ring each one lights.
  const BUILTIN_TILES = {
    security:["Security", "mdi:shield-home-outline", 8], cameras:["Vision", "mdi:cctv", 5],
    climate:["Climate", "mdi:home-thermometer-outline", 3], kitchen:["Kitchen", "mdi:chef-hat", 1],
    weather:["Outside", "mdi:weather-partly-cloudy", 0], devices:["Devices", "mdi:power-plug-outline", 2],
    lights:["Lights", "mdi:lightbulb-group-outline", 4], ai:["Sentient", "mdi:head-snowflake-outline", 6],
  };
  const MAX_TILES = 9;  // the hologram has nine rings, one for each tile
  const ICON = /^mdi:[a-z0-9]+(?:-[a-z0-9]+)*$/;
  // What a room tile follows: the things in the room you can switch, plus its temperature or humidity reading.
  const ROOM_DOMAINS = ["light", "switch", "fan", "climate", "cover", "media_player", "water_heater", "vacuum", "lock", "humidifier"];
  const SENSOR_KEYS = ["mind", "health", "house", "likely_room", "last_spoken", "screen", "visitors", "hush", "guest_mode", "memories"];
  const PAGES = [
    ["home", "Core", "mdi:hexagon-multiple-outline"],
    ["climate", "Thermal", "mdi:thermometer-lines"],
    ["cameras", "Vision", "mdi:cctv"],
    ["weather", "Weather", "mdi:weather-partly-cloudy"],
    ["mind", "Mind", "mdi:head-snowflake-outline"],
  ];
  const RAILS = [
    [["perimeter","Perimeter"],["attention","Attention"],["stream","Sentient Stream"]],
    [["situation","Situation"],["quick","Lights"],["vitals","Core Vitals"],["voices","Voice Nodes"]],
  ];
  /* A link to one part of the dashboard, "/sentient-dashboard#house". Home Assistant moves an address with no view in it on to
     the first view and drops what follows the #, so it is kept here until the dashboard is there to follow it. */
  let linked = null;
  const keepLink = (url) => {
    const {pathname, hash} = new URL(url, location.href);
    if (hash && /^\/[^/]+\/?$/.test(pathname)) linked = {board:pathname.split("/")[1], hash, at:Date.now()};
  };
  if (performance.now() < 60_000) keepLink(performance.getEntriesByType("navigation")[0]?.name || location.href);
  window.addEventListener("location-changed", () => keepLink(location.href));
  const followLink = () => {
    const [board, view] = location.pathname.split("/").filter(Boolean);
    if (!linked || !view) return false;   // not moved on yet
    const {hash, ...link} = linked;
    linked = null;
    if (location.hash || link.board !== board || Date.now() - link.at > 60_000) return false;
    history.replaceState(history.state, "", hash);
    return true;
  };
  const panel = (title, contents) => `<section class="pane"><h2><span class="ttl">${esc(title)}</span><span class="tag"></span></h2><div class="pane-body">${contents}</div></section>`;
  const dash = "—";
  const unavailable = new Set(["unknown", "unavailable"]);
  const unique = (values) => [...new Set(values)];
  const list = (value) => Array.isArray(value) ? value : typeof value === "string" ? [value] : [];
  const available = (state) => Boolean(state && !unavailable.has(state.state));
  const isPowered = (state, id) => {
    if (!available(state)) return false;
    const domain = id.split(".", 1)[0];
    if (domain === "vacuum") return state.state === "cleaning";
    if (domain === "cover") return state.state === "opening" || state.state === "open";
    if (domain === "water_heater" || domain === "climate") return state.state !== "off";
    if (domain === "media_player") return ["on", "playing", "buffering"].includes(state.state);
    if (domain === "lock") return state.state === "unlocked";
    return state.state === "on";
  };
  // The tiles to draw: the card's own `tiles:` setting, else the ones saved in Sentient's settings, else the
  // built-in set. Anything unknown or repeated is dropped, and the nine rings cap the number.
  function resolveTiles(config, settings) {
    const saved = Array.isArray(config?.tiles) ? config.tiles : settings?.dashboard_tiles;
    const tiles = readTiles(Array.isArray(saved) ? saved : []);
    return tiles.length ? tiles : readTiles(Object.keys(BUILTIN_TILES));  // a list with nothing usable in it is the default set
  }
  function readTiles(wanted) {
    const text = (value, max) => typeof value === "string" ? value.trim().slice(0, max) : "";
    const seen = new Set();
    const tiles = [];
    for (const raw of wanted) {
      const item = typeof raw === "string" ? {id:raw} : raw;
      if (!item || typeof item.id !== "string" || seen.has(item.id) || tiles.length >= MAX_TILES) continue;
      const builtin = BUILTIN_TILES[item.id];
      const type = item.type === "area" || item.type === "entities" ? item.type : "builtin";
      if (type === "builtin" ? !builtin : builtin) continue;  // an unknown built-in, or a new tile with a built-in's name
      const area = text(item.area, 80);
      if (type === "area" && !area) continue;
      seen.add(item.id);
      tiles.push({
        id:item.id, type, area:type === "area" || item.id === "kitchen" ? area : "",
        entities:type === "entities" ? list(item.entities).filter((id) => typeof id === "string" && /^[a-z_]+\.[a-z0-9_]+$/.test(id)).slice(0, 60) : [],
        title:text(item.title, 24) || builtin?.[0] || area || "Devices",
        icon:ICON.test(item.icon || "") ? item.icon : builtin?.[1] || (type === "area" ? "mdi:sofa-outline" : "mdi:devices"),
        ring:builtin?.[2],
      });
    }
    const free = Array.from({length:MAX_TILES}, (_, ring) => ring).filter((ring) => !tiles.some((tile) => tile.ring === ring));
    for (const tile of tiles) if (tile.ring === undefined) tile.ring = free.shift() ?? 7;
    return tiles;
  }
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[ch]);
  const fmt = (value, digits = 1) => value !== undefined && value !== null && Number.isFinite(Number(value))
    ? Number(value).toFixed(digits) : dash;
  const DEFAULT_CAMERA_LIMIT = 4;
  const groupDomain = {
    cameras:["camera"], visionSensors:["binary_sensor"], contacts:["binary_sensor"],
    climate:["climate"], roomSensors:["sensor"], alarm:["alarm_control_panel"], weather:["weather"],
    lights:["light"], devices:["switch", "fan", "vacuum", "water_heater", "cover"],
    kitchen:["switch", "fan", "water_heater", "light", "sensor"],
    speakers:["assist_satellite"], media:["media_player"],
  };

  function bindings(hass, settings, overrides, tiles = []) {
    const states = hass.states || {};
    const registry = hass.entities || {};
    const entities = Object.keys(states).filter((id) => {
      const row = registry[id];
      return !row?.hidden_by && !row?.hidden && !row?.disabled_by && !row?.entity_category;
    });
    const ids = (groups, values) => unique(list(values).filter((id) => {
      return typeof id === "string" && states[id] && groups.includes(id.split(".")[0]);
    }));
    const pick = (group, preferred, fallback) => {
      const domains = groupDomain[group];
      if (Object.hasOwn(overrides, group)) return ids(domains, overrides[group]);
      const chosen = ids(domains, preferred);
      return chosen.length ? chosen : ids(domains, fallback);
    };
    const byDomain = (domain) => entities.filter((id) => id.startsWith(domain + "."));
    const species = (id) => states[id]?.attributes?.device_class;
    const area = (id) => {
      const row = registry[id];
      const areaId = row?.area_id || hass.devices?.[row?.device_id]?.area_id;
      return hass.areas?.[areaId]?.name || "";
    };
    const contactSensors = byDomain("binary_sensor").filter((id) => ["door", "window", "opening", "garage_door"].includes(species(id)));
    const configuredCameras = [...list(settings.door_camera), ...list(settings.drive_camera), ...list(settings.clip_cameras)];
    const ignored = new Set(list(settings.ignore_cameras));
    const cameras = pick("cameras", [], [...configuredCameras, ...byDomain("camera")])
      .filter((id) => Object.hasOwn(overrides, "cameras") || !ignored.has(id));
    // How many live pictures the dashboard opens at once; every camera stays in the list.
    const limit = Number(settings.sentient_dashboard_cameras);
    const cameraLimit = Number.isFinite(limit) && limit > 0 ? Math.min(Math.floor(limit), 20) : DEFAULT_CAMERA_LIMIT;
    const visionSensors = pick("visionSensors", [...list(settings.camera_security_sensors), ...list(settings.camera_security_inside)],
      byDomain("binary_sensor").filter((id) => /_person_occupancy$/.test(id)));
    const alarm = pick("alarm", settings.sentient_dashboard_alarm, byDomain("alarm_control_panel"));
    const allClimate = byDomain("climate");
    const climate = pick("climate", settings.heating_entities, allClimate);
    // An area says where a sensor is, not whether it measures room air.
    const roomSensors = pick("roomSensors", settings.sentient_dashboard_room_temperatures, []);
    const weather = pick("weather", settings.briefing_weather, byDomain("weather").slice(0, 1));
    const defaultLights = pick("lights", [], byDomain("light"));
    const appliances = list(settings.appliances);
    // The Kitchen tile follows the room called Kitchen, or whichever room it has been pointed at (another language, say).
    const kitchenRoom = (tiles.find((tile) => tile.id === "kitchen")?.area || "Kitchen").toLocaleLowerCase();
    const kitchen = pick("kitchen", [], [...byDomain("water_heater"), ...appliances, ...defaultLights].filter((id) => area(id).toLocaleLowerCase() === kitchenRoom));
    const deviceCandidates = [...byDomain("switch"), ...byDomain("fan"), ...byDomain("vacuum"), ...byDomain("water_heater")];
    const defaultDevices = pick("devices", [], [...appliances, ...deviceCandidates].filter((id) => !kitchen.includes(id)));
    const byArea = (values) => {
      const sections = new Map();
      for (const id of values) {
        const title = area(id) || "Unassigned";
        if (!sections.has(title)) sections.set(title, []);
        sections.get(title).push(id);
      }
      return [...sections].map(([title, entities]) => ({title, entities}));
    };
    const automaticGroups = {lights:byArea(defaultLights), devices:byArea(defaultDevices)};
    const drawerGroups = {...automaticGroups};
    for (const key of ["lights","devices"]) {
      const saved = settings.dashboard_groups?.[key];
      if (!Object.hasOwn(overrides, key) && Array.isArray(saved)) {
        drawerGroups[key] = saved.map((group) => ({title:group.title, entities:ids(groupDomain[key], group.entities)}));
      }
    }
    const lights = unique(drawerGroups.lights.flatMap((group) => group.entities));
    const devices = unique(drawerGroups.devices.flatMap((group) => group.entities));
    const leftOut = new Set(list(settings.perimeter_ignore));  // a dashboard's own list of contacts still wins
    const contacts = pick("contacts", [], [...list(settings.camera_security_entries), ...contactSensors].filter((id) => !leftOut.has(id)));
    const speakers = pick("speakers", [...list(settings.default_speaker), ...list(settings.speakers)], byDomain("assist_satellite"));
    const media = pick("media", [...list(settings.media_speakers), ...list(settings.speakers)], byDomain("media_player"));
    // Optional readings, found by what they are: left out when the house has none.
    const reading = (domain, test) => Object.keys(states).filter((id) => id.startsWith(domain + ".") && test(id, states[id]));
    const batteries = reading("sensor", (id, state) => state.attributes?.device_class === "battery" && state.attributes?.unit_of_measurement === "%" && !registry[id]?.hidden_by && !registry[id]?.disabled_by).slice(0, 80);
    const monitor = (pattern) => reading("sensor", (id, state) => pattern.test(id) && Number.isFinite(parseFloat(state.state)))[0] || "";
    const system = {
      cpu:monitor(/^sensor\.[a-z0-9_]*(processor_use|cpu_use|cpu_usage)$/),
      mem:monitor(/^sensor\.[a-z0-9_]*memory_use(_percent)?$|^sensor\.[a-z0-9_]*memory_usage$/),
      temp:monitor(/^sensor\.[a-z0-9_]*(processor_temperature|cpu_temperature)$/),
    };
    if (system.mem && states[system.mem].attributes?.unit_of_measurement !== "%") system.mem = "";
    const collections = reading("sensor", (id) => /^sensor\.waste_collection_schedule/.test(id));
    const humidity = byDomain("sensor").filter((id) => species(id) === "humidity" && area(id)).slice(0, 24);
    // Room air (carbon dioxide, fine dust) for the Thermal page, only while Sentient's air coach is on: its chosen sensors, else every one in a room.
    const airLimits = settings.air && typeof settings.air === "object" ? settings.air : null;
    const air = !airLimits ? [] : (list(settings.air_sensors).length ? list(settings.air_sensors).filter((id) => states[id])
      : byDomain("sensor").filter((id) => ["carbon_dioxide", "pm25"].includes(species(id)) && area(id))).slice(0, 24);
    // Room motion for the Security pop-up: motion or presence sensors, or an occupancy sensor that says it is motion. Not the
    // Frigate "person" sensors above, and not a speaker's "is speaking".
    const motion = byDomain("binary_sensor").filter((id) => ["motion", "presence"].includes(species(id)) || (species(id) === "occupancy" && /motion/.test(id)))
      .filter((id) => !/_(person|face|cat|dog|car|bird|animal|package)_occupancy$/.test(id)).slice(0, 12);
    const sensors = {};
    for (const entity of Object.values(registry)) {
      if (entity.platform === "sentient" && SENSOR_KEYS.includes(entity.translation_key) && states[entity.entity_id]) {
        sensors[entity.translation_key] ||= entity.entity_id;
      }
    }
    // Echo timers are optional and are matched by integration metadata or their entity convention.
    const timers = byDomain("sensor").filter((id) => /(?:^|_)next_timer(?:_|$)/.test(id.slice(7)));
    const groups = {cameras, visionSensors, alarm, climate, roomSensors, weather, lights, kitchen, devices, contacts, speakers, media, timers, batteries, collections, humidity, motion, air, airLimits};
    // The tiles that follow a room or a chosen list of devices: what they switch, and what they read.
    const custom = {};
    for (const tile of tiles) {
      if (tile.type === "area") {
        const room = tile.area.toLocaleLowerCase();
        const here = entities.filter((id) => area(id).toLocaleLowerCase() === room);
        custom[tile.id] = {
          controls:here.filter((id) => ROOM_DOMAINS.includes(id.split(".", 1)[0])),
          statusControls:here.filter((id) => ROOM_DOMAINS.includes(id.split(".", 1)[0]) && !list(settings.house?.plan?.room_status_excluded).includes(id)),
          readings:here.filter((id) => id.startsWith("sensor.") && ["temperature", "humidity"].includes(species(id))),
        };
      } else if (tile.type === "entities") {
        custom[tile.id] = {controls:unique(tile.entities.filter((id) => states[id])), readings:[]};
      }
    }
    return {
      ...groups, system, custom, sensors, outdoor:list(settings.house?.outdoor), roomStatusExcluded:list(settings.house?.plan?.room_status_excluded), automaticGroups, drawerGroups, cameraLimit, persona:typeof settings.persona === "string" ? settings.persona : "Sentient",
      watched:unique([...Object.values(groups).flat(), ...Object.values(system).filter(Boolean), ...Object.values(custom).flatMap((group) => [...group.controls, ...group.readings]), ...Object.values(sensors)]),
    };
  }

  const css = `
    :host{display:block;position:relative;height:max(320px,calc(100dvh - var(--header-height,56px)));overflow:hidden;background:#04070c;color:#dffaff;font:13px Roboto,system-ui,sans-serif;--cyan:#00fff7;--muted:#8cabb8;--amber:#ffbe55}
    :host([data-house-card]:not([panel])){height:var(--sentient-house-card-height, max(480px,calc(100dvh - var(--header-height,56px))))}
    :host([panel]){height:100dvh;--sat:var(--safe-area-inset-top, env(safe-area-inset-top, 0px));--sal:var(--safe-area-inset-left, env(safe-area-inset-left, 0px));--sar:var(--safe-area-inset-right, env(safe-area-inset-right, 0px));--sab:var(--safe-area-inset-bottom, env(safe-area-inset-bottom, 0px))}
    .safe{position:absolute;inset:0;visibility:hidden;pointer-events:none}
    :host([panel]) .safe{inset:var(--sat) var(--sar) var(--sab) var(--sal)}
    :host([panel]) .stage{left:calc(50% + (var(--sal) - var(--sar)) / 2 / var(--scale,1));top:calc(50% + (var(--sat) - var(--sab)) / 2 / var(--scale,1))}
    *{box-sizing:border-box}
    .stage{position:absolute;left:50%;top:50%;width:1280px;height:768px;font-size:calc(13px * var(--sentient-dash-text-scale,1));zoom:var(--scale,1);transform:translate(-50%,-50%);overflow:hidden;background:radial-gradient(ellipse at 50% 49%,#0a1a21 0%,#091019 51%,#05090f 100%)}
    .stars{position:absolute;inset:0;pointer-events:none}
    .cluster{position:absolute;left:0;top:0;width:1280px;height:768px;pointer-events:none}
    .cluster :is(.tile,.core){pointer-events:auto}
    canvas{position:absolute;pointer-events:none}
    .holo{left:190px;top:-20px;width:900px;height:760px;mix-blend-mode:screen}
    .wires{inset:0;width:100%;height:100%}
    .fallback{position:absolute;left:488px;top:208px;width:304px;height:304px;border-radius:50%;border:1px solid #00fff777;box-shadow:0 0 30px #00fff717;display:grid;place-items:center}
    .fallback::before{content:"";width:115px;height:115px;border-radius:50%;background:radial-gradient(circle at 45% 45%,#a6ffff,#12c4f6 22%,#004470 56%,transparent 73%);box-shadow:0 0 45px #008bb67a}
    .stage.has-holo .fallback{visibility:hidden}
    /* SVG text follows its viewBox, not the stage's font sizing, so the embedded WebKit text fix must not enlarge it. */
    .stage svg{--sentient-dash-text-scale:1}
    button{font:inherit;color:inherit;cursor:pointer}
    button:focus-visible,a:focus-visible{outline:2px solid var(--cyan);outline-offset:3px}
    .top{position:absolute;top:19px;left:24px;right:24px;display:flex;align-items:center;justify-content:space-between}
    /* Keep tracking in design pixels: WebKit can resolve em spacing from the pre-compensated declaration. */
    .brand{display:flex;align-items:center;gap:12px;color:#c9faff;font-size:calc(14px * var(--sentient-dash-text-scale,1));font-weight:800;letter-spacing:3.92px;text-transform:uppercase}
    .brand ha-icon{color:var(--cyan);filter:drop-shadow(0 0 7px #0ff9);--mdc-icon-size:28px}
    :host(:not([panel])) ha-menu-button{display:none}
    .top time{font-size:calc(24px * var(--sentient-dash-text-scale,1));letter-spacing:2.16px;font-variant-numeric:tabular-nums}
    .navs{display:flex;gap:6px;margin-right:auto;margin-left:12px}
    .navs button,.dock button{display:flex;align-items:center;gap:6px;padding:8px 11px;background:#081521;border:1px solid #1a4451;border-radius:9px;font-weight:750;letter-spacing:1.2px;text-transform:uppercase;font-size:calc(10px * var(--sentient-dash-text-scale,1))}
    .navs button[aria-current=page],.dock button:hover{border-color:var(--cyan);color:var(--cyan)}
    .navs:has([data-house]:not([hidden])){gap:4px}  /* six buttons in the room five had */
    .navs:has([data-house]:not([hidden])) button{padding:8px 7px;gap:4px;letter-spacing:.5px}
    .navs ha-icon,.dock ha-icon{color:var(--cyan);--mdc-icon-size:16px}
    .top .chips{display:flex;gap:6px;margin-right:14px}
    .top .chips span{border:1px solid #305462;color:var(--muted);padding:5px 9px;border-radius:16px;font-size:calc(9px * var(--sentient-dash-text-scale,1));text-transform:uppercase}
    .tile,.pane,.drawer{background:linear-gradient(145deg,#0d1724f7,#080e18fa);border:1px solid #00fff750;border-radius:19px;text-align:left}
    .tile{position:absolute;width:152px;height:106px;padding:11px;transform:translate(-50%,-50%);display:flex;flex-direction:column;gap:6px;align-items:stretch}
    .tile:hover,.tile[aria-expanded=true]{background-color:#0e2633;border-color:#26faffc0}
    .tile.held{border-color:#ffbe558f;box-shadow:0 0 17px #ffbe551f}
    .tile strong{display:flex;align-items:center;gap:8px;color:#d4eeff;text-transform:uppercase;letter-spacing:1.9px;font-size:calc(10px * var(--sentient-dash-text-scale,1));white-space:nowrap}
    .tile ha-icon{color:var(--cyan);--mdc-icon-size:19px;filter:drop-shadow(0 0 5px #0ff8)}
    .tile.held ha-icon,.tile.held output{color:var(--amber)}
    .tile output{color:var(--cyan);display:block;font-size:calc(17px * var(--sentient-dash-text-scale,1));text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .tile small{font-size:calc(9px * var(--sentient-dash-text-scale,1));font-weight:650;text-transform:uppercase;color:var(--muted);letter-spacing:0.675px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .bars{display:flex;gap:3px;margin-top:auto}
    .bars i{height:4px;width:13px;border-radius:4px;background:#12323b}
    .bars i.on{background:var(--cyan);box-shadow:0 0 7px #00fff78f}
    .bars i.alert{background:var(--amber);box-shadow:0 0 7px #ffbe557f}
    .core{position:absolute;left:640px;top:360px;transform:translate(-50%,-50%);width:155px;height:155px;border:0;border-radius:50%;background:none}
    .status{position:absolute;left:50%;top:525px;transform:translateX(-50%);text-align:center;text-transform:uppercase;pointer-events:none;white-space:nowrap}
    .status b{display:block;color:var(--cyan);font-size:calc(16px * var(--sentient-dash-text-scale,1));font-weight:800;letter-spacing:5.76px;text-shadow:0 0 10px #00fff799}
    .status small{display:block;max-width:196px;overflow:hidden;text-overflow:ellipsis;margin:5px auto 0;color:var(--muted);font-size:calc(9px * var(--sentient-dash-text-scale,1));font-weight:750;letter-spacing:2.34px}
    .status small.countdown{color:var(--amber);transform:translateY(7px)}
    .rail{position:absolute;width:290px;top:68px;bottom:72px;display:flex;flex-direction:column;gap:10px}
    .left{left:20px}.right{right:20px}
    .pane{padding:14px;min-height:0;overflow:auto;scrollbar-width:thin;border-color:#00fff735}
    .rail .pane{flex:1 1 auto}  /* room by need: a long list gets what a short one leaves */
    /* A cyan glow along the bottom edge while a panel has more below; the first layer moves with the text and covers it at the end. */
    .rail .pane,.pg>.pane{background:linear-gradient(#0a111b00,#0a111b 45%) 0 100%/100% 24px no-repeat local,linear-gradient(transparent,#00fff72e) 0 100%/100% 14px no-repeat scroll,linear-gradient(145deg,#0d1724f7,#080e18fa)}
    .pane h2,.drawer h2{margin:0 0 10px;color:#d7fcff;letter-spacing:1.98px;font-size:calc(11px * var(--sentient-dash-text-scale,1));text-transform:uppercase;display:flex;align-items:center;gap:8px}
    .pane h2::after{content:"";height:1px;flex:1;background:linear-gradient(90deg,#00fff74f,transparent)}
    .pane p{line-height:1.55;color:var(--muted);margin:5px 0 8px;overflow-wrap:anywhere}
    .rows{display:grid;gap:4px}
    .reading{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid #23404e;font-size:calc(11px * var(--sentient-dash-text-scale,1));min-width:0}
    button.reading{width:100%;background:none;border:0;border-bottom:1px solid #23404e;text-align:left}
    .reading span{min-width:0;overflow:hidden;text-overflow:ellipsis}
    .reading b{color:var(--cyan);font-size:calc(10px * var(--sentient-dash-text-scale,1));white-space:nowrap}
    .reading.alert b{color:var(--amber)}
    .dock{position:absolute;z-index:2;bottom:14px;left:50%;transform:translateX(-50%);display:flex;gap:7px;padding:7px;border:1px solid #255462;border-radius:22px;background:#08141ff7;white-space:nowrap}
    .dock button[hidden]{display:none}
    .deep-page{position:absolute;inset:68px 20px 74px;overflow:auto;scrollbar-width:thin}
    .deep-page .page-layout{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;min-height:100%}
    .deep-page .full{grid-column:1/-1}
    .deep-page .big-reading{font-size:calc(56px * var(--sentient-dash-text-scale,1));font-variant-numeric:tabular-nums;line-height:1;margin:20px 0 10px;color:var(--cyan)}
    .deep-page .forecast{display:grid;grid-template-columns:repeat(7,1fr);gap:8px}
    .deep-page .forecast .reading{display:grid;gap:8px}
    .stage.deeper :is(.rail,.tiles,.core,.status,.holo,.wires,.fallback){visibility:hidden;pointer-events:none}
    .stage.vision-page .deep-page{left:654px}
    .drawer{z-index:3;position:absolute;left:50%;top:76px;bottom:74px;transform:translateX(-50%);width:610px;padding:20px;box-shadow:0 0 0 100vmax #02060b9c;overflow:hidden;display:flex;flex-direction:column;border-color:#00fff773;border-radius:22px}
    [hidden]{display:none!important}
    .drawer header{display:flex;align-items:center;gap:10px;margin-bottom:14px;flex:none;min-height:34px}
    .drawer h2{font-size:calc(14px * var(--sentient-dash-text-scale,1));letter-spacing:4.2px;color:var(--cyan);margin:0}
    .drawer h2::after{display:none}
    .drawer-icon{--mdc-icon-size:22px;color:var(--cyan)}
    .drawer-actions{display:flex;gap:7px;margin-left:auto}
    .drawer .drawer-close{width:34px;height:34px;padding:0;border-radius:50%;border-color:#00fff759;background:none;display:flex;align-items:center;justify-content:center}
    .drawer .drawer-close ha-icon{--mdc-icon-size:18px;color:#e6ffff}
    .drawer button,.native-action{padding:7px 10px;border:1px solid #255462;border-radius:8px;background:#0d202b}
    .entity-group + .entity-group{margin-top:15px}
    .entity-group h3{color:var(--cyan);font-size:calc(11px * var(--sentient-dash-text-scale,1));font-weight:750;letter-spacing:1.54px;text-transform:uppercase;margin:4px 0 7px}
    .camera-deck{max-height:calc(100% - 64px);overflow:auto}
    /* the pop-up scrolls by touch as well as by wheel: it keeps the scroll to itself and is not redrawn under a finger */
    .details{flex:1 1 auto;min-height:0;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;touch-action:pan-y;-webkit-overflow-scrolling:touch;scrollbar-width:none}
    .details::-webkit-scrollbar{display:none}
    .detail-row{width:100%;display:flex;justify-content:space-between;gap:15px;align-items:center;text-align:left;margin:4px 0 5px;min-height:42px;padding:9px 12px;border-radius:11px;border:1px solid #00fff714;background:none}
    .detail-row span:last-child{color:#9edbe1}
    .camera-deck{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .camera-frame{min-width:0;color:var(--muted);font-size:calc(11px * var(--sentient-dash-text-scale,1))}
    .camera-frame button{display:block;margin-top:4px;width:100%;padding:6px 8px;text-align:left;color:#d4eeff;background:#0d202b;border:1px solid #255462;border-radius:8px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .camera-frame>img,.camera-frame>.camera-holder{display:block;width:100%;aspect-ratio:16/10;overflow:hidden;background:#020509;border-radius:8px}
    .camera-frame img{object-fit:cover}
    .camera-frame.chosen{grid-column:1/-1;order:-1}
    .camera-deck.parked,.native-actions{position:absolute;left:0;top:0;width:560px;opacity:0;pointer-events:none;z-index:-1}
    .camera-deck.parked{transform:translateX(-150%)}
    .camera-deck.visible{position:absolute;z-index:4;left:354px;right:354px;top:151px;max-height:509px;padding-bottom:10px}
    .camera-deck.page-feeds{left:20px;right:auto;top:68px;width:612px;max-height:605px}
    /* portrait screens (a tablet or fridge screen stood upright): the orb on top, the two rails side by side below */
    .stage.portrait{width:768px;height:1280px}
    .stage.portrait .cluster{left:-256px;top:48px}  /* moved, not transformed: a transform would cut the hologram off from the blend behind it */
    .stage.portrait .rail{top:auto;bottom:80px;height:450px;width:calc(50% - 26px)}
    .stage.portrait .top .chips{display:none}
    .stage.portrait .navs{margin-left:8px}
    .stage.portrait .navs button{padding:8px 9px}
    .stage.portrait .camera-deck.visible{left:40px;right:40px}
    .stage.portrait .camera-deck.page-feeds{left:20px;right:auto;width:728px;max-height:560px}
    .stage.portrait.vision-page .deep-page{left:20px;top:640px}
    /* On small screens the page scrolls instead of shrinking to fit. The orb leads, the tiles sit in two columns
       at their usual size, the panels follow at full width, and the views and quick controls stay in reach. */
    .stage.phone{width:var(--phone-width,340px);height:var(--tall,700px);display:flex;flex-direction:column;overflow:hidden auto;overscroll-behavior:contain;scrollbar-width:none}
    .stage.phone::-webkit-scrollbar{display:none}
    .stage.phone.popup{overflow:hidden}
    .stage.phone>*{flex:none}
    .stage.phone .stars{height:100%}
    .stage.phone .top{position:sticky;top:0;left:auto;right:auto;order:-1;z-index:2;padding:6px;gap:4px;background:#060c13f5;border-bottom:1px solid #1a4451}
    .stage.phone .brand>ha-icon,.stage.phone .top time{display:none}
    .stage.phone .navs{flex:1;margin:0;gap:4px}
    .stage.phone :is(.navs,.dock) button{flex:1 1 0;min-width:0;min-height:44px;padding:5px 1px;flex-direction:column;justify-content:center;gap:3px;letter-spacing:0;line-height:1.1;text-align:center;font-size:calc(10px * var(--sentient-dash-text-scale,1))}
    .stage.phone :is(.navs,.dock) ha-icon{--mdc-icon-size:18px}
    .stage.phone .cluster{position:relative;left:0;top:0;width:auto;height:auto;padding-top:398px;overflow:clip}
    .stage.phone .holo{left:calc(50% - 450px);top:-197px}
    .stage.phone .wires{inset:auto;left:calc(50% - 170px);top:0;width:340px;height:398px}
    .stage.phone .fallback{left:calc(50% - 152px);top:31px}
    .stage.phone .core{left:50%;top:183px}
    .stage.phone .status{top:350px}
    .stage.phone .status small{max-width:300px}
    .stage.phone .tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:0 12px 12px}
    .stage.phone .tile{position:static;transform:none;width:auto;height:96px}
    .stage.phone .tile:last-child:nth-child(odd){grid-column:1/-1}
    .stage.phone .rail{position:static;width:auto;height:auto;margin:0 12px 10px}
    .stage.phone .pane{overflow:visible}
    .stage.phone .rail .pane{flex:none}
    .stage.phone .dock{position:sticky;bottom:0;left:auto;transform:none;margin-top:auto;gap:4px;padding:6px;border-width:1px 0 0;border-radius:0;white-space:normal}
    .stage.phone.deeper :is(.cluster,.rail){display:none}
    .stage.phone .deep-page,.stage.phone.vision-page .deep-page{position:static;overflow:visible;margin:12px}
    .stage.phone .drawer{left:8px;right:8px;top:8px;bottom:8px;width:auto;padding:14px;transform:none;background:#0a111b}
    .stage.phone .camera-deck{grid-template-columns:minmax(0,1fr)}
    .stage.phone .camera-deck.visible{left:22px;right:22px;top:66px;max-height:none;bottom:22px}
    .stage.phone .camera-deck.page-feeds{position:static;width:auto;max-height:none;margin:12px 12px 0;padding:0;overflow:visible;z-index:auto}
    .stage.phone.vision-page .deep-page{order:1}
    .stage.phone.vision-page .dock{order:2}
    .config-status{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);color:#b6d7e5;text-align:center}
    /* The house view stands behind the stage; only a pop-up opened from it still shows here, live cameras and all. */
    .house{position:absolute;inset:0;isolation:isolate}
    :host([panel]) .house{inset:var(--sat) var(--sar) var(--sab) var(--sal)}
    .stage.under{background:none;pointer-events:none;overflow:visible}
    .stage.under>:not(.drawer,.camera-deck,.native-actions){visibility:hidden}
    .stage.under :is(.drawer,.camera-deck.visible){pointer-events:auto}
    .stage.inactive :is(canvas,.fallback,.rail,.dock,.navs,.chips,.deep-page){visibility:hidden}
    /* ---------- the command-centre look: a clock, the views in the middle, and cards lit along their top edge ---------- */
    .stage{background:radial-gradient(ellipse at 50% 47%,#06202b 0%,#040d15 42%,#02060d 78%)}
    .top{top:14px;left:20px;right:20px;height:46px;justify-content:flex-start;gap:12px}
    .top .brand>ha-icon{display:none}
    .brand{gap:0}
    .now{order:1;flex:none;white-space:nowrap}
    .top time{display:block;font-size:calc(30px * var(--sentient-dash-text-scale,1));line-height:1;font-weight:700;letter-spacing:.8px;color:#fff;text-shadow:0 0 16px #00fff780}
    .now small{display:block;margin-top:5px;font-size:calc(8px * var(--sentient-dash-text-scale,1));font-weight:700;letter-spacing:1.6px;color:var(--muted);text-transform:uppercase}
    .top .chips{order:2;margin:0;gap:4px 5px;flex-wrap:wrap;width:214px;max-height:50px;overflow:hidden;align-content:center}
    .top .chips span.chip{padding:3px 8px;background:#04111acc}
    .navs{position:absolute;left:50%;transform:translateX(-50%);margin:0;gap:3px;padding:4px;border-radius:15px;border:1px solid #00fff733;background:#030e16e6}
    .navs button{padding:9px 10px;border-color:transparent;border-radius:11px;background:none;color:#9cc4d0}
    .navs button[aria-current=page]{color:#eaffff;border-color:#00fff7b0;background:linear-gradient(180deg,#00fff738,#00fff712);box-shadow:0 0 14px #00fff738,inset 0 0 10px #00fff71f}
    .top .strip{order:3;flex:none;width:384px;margin:0 0 0 auto;border-color:#00fff72b;border-radius:13px;background:#030e16b3}
    .tile,.pane,.drawer{background:linear-gradient(170deg,#061823f5,#030a12f5);border-color:#00fff738;border-radius:15px}
    .rail .pane,.pg>.pane{background:linear-gradient(#050f1700,#050f17 45%) 0 100%/100% 24px no-repeat local,linear-gradient(transparent,#00fff72e) 0 100%/100% 14px no-repeat scroll,linear-gradient(170deg,#061823f5,#030a12f5)}
    .rail .pane{position:relative}
    .drawer,.stage.phone .drawer{background:linear-gradient(170deg,#071b26,#030a12)}
    .top .strip .si{flex:1 1 auto;gap:5px;padding:4px 5px}
    .top .strip .si span{letter-spacing:.5px}
    .tile::before,.rail .pane h2::before,.drawer::before{content:"";position:absolute;top:-1px;left:16px;width:34px;height:2px;border-radius:2px;background:var(--cyan);box-shadow:0 0 9px 1px #00fff7b8}
    .tile.held::before{background:var(--amber);box-shadow:0 0 9px 1px #ffbe55b8}
    .tile{box-shadow:0 0 18px #00c8dc12}
    .tile output{font-weight:700;letter-spacing:.6px;text-shadow:0 0 12px #00fff773}
    .tile.held output{text-shadow:0 0 12px #ffbe5573}
    .bars i{height:3px;flex:0 1 20px}
    .pane h2{color:var(--cyan);text-shadow:0 0 8px #00fff766}
    .rail .pane[data-pane=quick],.rail .pane[data-pane=vitals]{flex:none}
    .dock{border-color:#00fff733;background:#030e16f2}
    .dock button{padding:11px 15px;border-color:#00fff733;border-radius:13px;background:linear-gradient(170deg,#06182399,#030a1299)}
    .dock button[aria-pressed=true]{color:#fff;border-color:#ffbe55b0;background:#ffbe5522}
    .stage.portrait .top .chips,.stage.portrait .rail .pane[data-pane=quick]{display:none}
    .stage.portrait .navs{margin:0;left:auto;right:0;transform:none}
    .stage.phone .now{display:none}
    .stage.phone :is(.top,.dock){background:#040c14}
    .stage.phone .top{height:auto}
    .stage.phone .navs{position:static;transform:none;padding:0;border:0;background:none}
    .stage.phone .tile{position:relative;left:auto!important;top:auto!important}
    .stage.compact .top{flex-wrap:wrap}
    .stage.compact .top .chips{display:none}
    .stage.compact .top :is(.navs,.strip){flex:1 0 min(100%,320px);width:auto;margin:0}
    .stage.compact .top .strip .si{min-height:44px}
    .stage.compact .top .strip .si span{font-size:10px;letter-spacing:0}
    .stage.compact :is(.tile,.status) small{font-size:calc(10px * var(--sentient-dash-text-scale,1))}
    .stage.compact-wide .cluster{padding-top:0;min-height:262px}
    .stage.compact-wide .tiles{margin:12px 12px 12px calc(50% + 6px)}
    .stage.compact-wide .holo{width:585px;height:494px;left:calc(25% - 292.5px);top:-128px}
    .stage.compact-wide .wires{width:221px;height:259px;left:calc(25% - 110.5px)}
    .stage.compact-wide .fallback{width:198px;height:198px;left:calc(25% - 99px);top:20px}
    .stage.compact-wide .fallback::before{width:75px;height:75px}
    .stage.compact-wide .core{left:25%;top:119px;width:101px;height:101px}
    .stage.compact-wide .status{left:25%;top:231px}
  `;

  class SentientDashboard extends HTMLElement {
    _config = {};
    _settings = null;
    _streams = new Map();
    _tileElements = new Map();
    _activationBursts = [];
    _timerTotals = new Map();
    _held = [];
    _heldCategories = [];
    _raf = 0;
    _loadCycle = 0;
    _cameraCycle = 0;
    _lastDraw = 0;
    _mode = "";
    _retryAt = 0;
    _retries = 0;

    setConfig(config) {
      const previous = this._config;
      this._config = config || {};
      this.toggleAttribute("data-house-card", this._houseOnly);
      const height = this._houseOnly && typeof this._config.house_height === "number" && Number.isFinite(this._config.house_height)
        ? Math.min(1600, Math.max(480, this._config.house_height)) : null;
      if (height) this.style.setProperty("--sentient-house-card-height", height + "px");
      else this.style.removeProperty("--sentient-house-card-height");
      if (this._house && (previous?.house_view !== this._config.house_view || previous?.house_floor !== this._config.house_floor || previous?.house_room !== this._config.house_room || previous?.view !== this._config.view)) this._dropHouse();
      if (this.isConnected && this._hass) this._loadSettings();
    }
    set panel(panel) {
      if (panel) this.setAttribute("panel", "");
    }
    getCardSize() { return this._houseOnly && Number.isFinite(this._config.house_height) ? Math.ceil(Math.min(1600, Math.max(480, this._config.house_height)) / 50) : 12; }
    // which entities this house's dashboard shows, for the layout editor in Settings
    static profileFor(hass, settings) { return bindings(hass, settings, {}, resolveTiles({}, settings)); }
    // The house's language: sentient-i18n.js swaps this card's words, as it does on the sidebar page and the hub card.
    _language(hass) {
      if (!this.shadowRoot) return;
      if (this._i18nUpdate) { this._i18nUpdate(hass); return; }
      const language = String((hass && ((hass.locale && hass.locale.language) || hass.language)) || "en");
      if (this._i18nLoading || /^en(-|$)/i.test(language)) return;
      this._i18nLoading = import("./sentient-i18n.js").then((m) => {
        this._i18n = m;
        const own = m.attach(this.shadowRoot, this._hass || hass);
        this._i18nUpdate = (next) => { own(next); this._houseWords?.(next); };
        this._translateHouse();
      }, () => { this._i18nLoading = null; });
    }
    set hass(hass) {
      const previous = this._hass;
      this._hass = hass;
      if (!this.isConnected) return;
      this._language(hass);
      if (previous?.connection !== hass.connection || (!this._settings && !this._settingsLoading)) this._loadSettings();
      this._menu.hass = hass;
      if (this._conversation) this._conversation.hass = hass;
      for (const [id, stream] of this._streams) {
        if (stream.card) stream.card.hass = hass;
        else if (previous?.states[id] !== hass.states[id]) this._setCameraPicture(id, stream);
      }
      if (!this._profile) return;
      if (previous && (previous.user?.id !== hass.user?.id || previous.user?.is_admin !== hass.user?.is_admin)) {
        this._house?.refresh();  // user-scoped data must not wait for an entity change
      }
      if (previous && previous.states !== hass.states) {
        this._captureActivations(previous.states, hass.states);
        this._house?.changed(previous.states, hass.states);
      }
      if (!previous || previous.entities !== hass.entities || previous.devices !== hass.devices || previous.areas !== hass.areas) {
        this._bind();
      } else if (this._profile.watched.some((id) => previous.states[id] !== hass.states[id])) {
        this._stateDirty = true;
      }
    }

    connectedCallback() {
      window.sentientInUse = true;   // sentient-fresh.js: worth keeping up to date
      if (!this.shadowRoot) this._build();
      this._resize = new ResizeObserver(() => this._fit());
      this._resize.observe(this);
      document.addEventListener("visibilitychange", this._visibility);
      window.addEventListener("sentient-dashboard-holo-ready", this._holoReady);
      window.addEventListener("hashchange", this._readPage);
      window.addEventListener("location-changed", this._arrived);
      if (!this._config?.preview_settings) followLink();
      this._readPage();
      this._fit();
      if (this._hass) { this._language(this._hass); this._loadSettings(); }
    }
    disconnectedCallback() {
      clearTimeout(this._holdTimer); clearTimeout(this._touchEnd);
      this._resize?.disconnect();
      document.removeEventListener("visibilitychange", this._visibility);
      window.removeEventListener("sentient-dashboard-holo-ready", this._holoReady);
      window.removeEventListener("hashchange", this._readPage);
      window.removeEventListener("location-changed", this._arrived);
      this._loadCycle++;
      this._settingsLoading = false;
      this._cameraCycle++;
      this._stopSettingsSubscription();
      this._settings = this._profile = null;
      this._stop();
    }
    _stop() {
      cancelAnimationFrame(this._raf);
      this._raf = 0;
      this._holo?.dispose();
      this._holo = null;
      this._holoLoading = false;
      this._holoCycle = (this._holoCycle || 0) + 1;
      this._retries = 0;
      this._retryAt = 0;
      this._rays = null;
      this._signatures = null;
      this._held = [];
      this._heldCategories = [];
      this._activationBursts.length = 0;
      this._timerTotals.clear();
      this._timers = [];
      this._timerActive = false;
      this._streams.clear();
      this._cameraDeck?.replaceChildren();
      this._native?.replaceChildren();
      this._conversation = null;
      this._stopForecast();
      this._radar = false;
      this._setDrawer("");
      this._stage?.classList.remove("has-holo");
      this._dropHouse();
    }
    _visibility = () => {
      if (document.hidden) {
        cancelAnimationFrame(this._raf);
        this._raf = 0;
      } else {
        this._lastDraw = 0;
        this._start();
      }
    };
    _holoReady = () => this._loadHolo();

    _build() {
      const root = this.attachShadow({mode:"open"});
      root.innerHTML = `<style>${css}</style><div class="safe" aria-hidden="true"></div><div class="house" hidden></div><div class="stage inactive">
        <div class="stars"></div>
        <div class="cluster"><div class="fallback" aria-hidden="true"></div>
        <canvas class="holo" aria-hidden="true"></canvas><canvas class="wires" width="1280" height="768" aria-hidden="true"></canvas>
        <div class="tiles"></div>
        <button class="core" type="button" data-talk aria-label="Tap to talk to Sentient"></button>
        <div class="status"><b>Standby</b><small>Tap to talk</small></div></div>
        <div class="top"><div class="brand"><ha-menu-button></ha-menu-button><ha-icon icon="mdi:hexagon-multiple-outline" aria-hidden="true"></ha-icon></div>
          <nav class="navs" aria-label="Dashboard views">${PAGES.map(([id,label,icon]) => `<button type="button" data-page="${id}"><ha-icon icon="${icon}"></ha-icon>${label}</button>`).join("")}<button type="button" data-house hidden><ha-icon icon="mdi:home-variant-outline"></ha-icon>House</button></nav>
          <div class="strip"></div><div class="chips"></div><div class="now"><time></time><small></small></div></div>
        ${RAILS.map((items,i) => `<aside class="rail ${i===0?"left":"right"}">${items.map(([id,label]) => panel(label,`<div data-rail="${id}"></div>`)).join("")}</aside>`).join("")}
        <section class="deep-page" hidden></section>
        <footer class="dock" aria-label="Quick controls">
          <button type="button" data-action="lights"><ha-icon icon="mdi:lightbulb-group-off-outline"></ha-icon>Lights off</button>
          <button type="button" data-action="devices"><ha-icon icon="mdi:power-plug-outline"></ha-icon>Devices</button>
          <button type="button" data-action="hush" hidden><ha-icon icon="mdi:volume-off"></ha-icon>Hush</button>
          <button type="button" data-action="guest_mode" hidden><ha-icon icon="mdi:account-group-outline"></ha-icon>Guest</button>
          <button type="button" data-action="security"><ha-icon icon="mdi:shield-key-outline"></ha-icon>Security</button>
          <button type="button" data-talk><ha-icon icon="mdi:microphone-outline"></ha-icon>Talk</button>
        </footer>
        <section class="drawer" hidden aria-label="Device details"><header><ha-icon class="drawer-icon"></ha-icon><h2></h2><div class="drawer-actions">
          <button data-page="cameras" type="button" class="drawer-grid" hidden>Grid</button>
          <button data-close type="button" class="drawer-close" aria-label="Close"><ha-icon icon="mdi:close"></ha-icon></button>
        </div></header><div class="details"></div></section>
        <div class="camera-deck parked" aria-hidden="true" inert></div><div class="native-actions" aria-hidden="true"></div>
        <div class="config-status" role="status">Connecting to Sentient…</div>
      </div>`;
      this._stage = root.querySelector(".stage");
      this._houseHolder = root.querySelector(".house");
      this._cameraDeck = root.querySelector(".camera-deck");
      this._native = root.querySelector(".native-actions");
      this._canvas = root.querySelector(".holo");
      this._wires = root.querySelector(".wires").getContext("2d");
      this._drawer = root.querySelector(".drawer");
      this._details = this._drawer.querySelector(".details");
      this._dock = root.querySelector(".dock");
      this._summary = root.querySelector(".status");
      this._time = root.querySelector("time");
      this._status = root.querySelector(".config-status");
      this._rails = new Map([...root.querySelectorAll("[data-rail]")].map(el => [el.dataset.rail,el]));
      this._pageElement = root.querySelector(".deep-page");
      this._nav = root.querySelector(".navs");
      this._chips = root.querySelector(".chips");
      this._strip = root.querySelector(".strip");
      this._menu = root.querySelector("ha-menu-button");
      this._menu.hass = this._hass;
      this._coreButton = root.querySelector(".core");
      this._tileHolder = root.querySelector(".tiles");
      this._mountTiles(resolveTiles(this._config, null));
      let seed = 380;
      const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
      root.querySelector(".stars").style.backgroundImage = Array.from({length:32}, () =>
        `radial-gradient(circle at ${(random()*100).toFixed(2)}% ${(random()*100).toFixed(2)}%, rgba(0,255,247,${(.10+random()*.26).toFixed(2)}) 0, transparent 2px)`
      ).join(",");
      root.addEventListener("click", (event) => this._click(event));
      for (const type of ["pointerdown", "pointermove", "pointerup", "pointercancel"]) root.addEventListener(type, (event) => this._pointer(event), {passive:true});
      // A finger on the pop-up is tracked by touch events: once the browser starts a scroll it cancels the pointer, which
      // would look like the finger lifting while it is still down.
      for (const type of ["touchstart", "touchend", "touchcancel"]) root.addEventListener(type, (event) => this._finger(event), {passive:true});
      root.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        this._setDrawer("");
      });
    }
    // The tiles go round the orb at even steps from the top, so the built-in eight sit where they always have.
    _mountTiles(tiles) {
      const holder = this._tileHolder;
      holder.replaceChildren();
      this._tileElements.clear();
      this._tileMeta = new Map(tiles.map((tile) => [tile.id, tile]));
      this._tileSignature = JSON.stringify(tiles);
      for (const [index, {id:key, title:label, icon, ring}] of tiles.entries()) {
        const angle = (-90 + index * 360 / tiles.length) * Math.PI / 180;
        const x = STAGE.x + 250 * Math.cos(angle);
        // Give the top tile clearance from the two-line Security/Doors strip.
        // Use the same centre for the button and its animated wire.
        const y = STAGE.y + 262 * Math.sin(angle) + (index === 0 ? 18 : 0);
        const button = document.createElement("button");
        button.className = "tile";
        button.type = "button";
        button.dataset.group = key;
        button.setAttribute("aria-expanded", "false");
        button.style.left = x + "px";
        button.style.top = y + "px";
        button.innerHTML = `<strong><ha-icon icon="${esc(icon)}"></ha-icon>${esc(label)}</strong><output></output><small></small><span class="bars" aria-hidden="true"></span>`;
        holder.append(button);
        this._tileElements.set(key, {button, x, y, angle, ring,
          value:button.querySelector("output"), caption:button.querySelector("small"), bars:button.querySelector(".bars")});
      }
    }
    _fit() {
      const safe = this.shadowRoot?.querySelector(".safe");  // the part not under a phone's notch or status bar
      const width = safe?.clientWidth || this.clientWidth || window.innerWidth;
      const height = safe?.clientHeight || this.clientHeight || window.innerHeight;
      // a screen taller than it is wide gets the upright layout; the house's own screen decides, nothing to set
      const portrait = height > width;
      this._stage.classList.toggle("portrait", portrait);
      const compact = !portrait && height < 560;
      const compactWide = compact && width >= 640;
      this._stage.classList.toggle("compact", compact);
      this._stage.classList.toggle("compact-wide", compactWide);
      const phone = compact || (portrait && width < PHONE.below);
      if (this._phone !== phone) {
        this._phone = phone;
        this._stage.classList.toggle("phone", phone);
        this._stage.scrollTop = this._scrolled = 0;
      }
      const [w, h] = portrait ? [STAGE.height, STAGE.width] : [STAGE.width, STAGE.height];
      const scale = compact ? Math.min(1, width/PHONE.width) : phone ? width/PHONE.width : Math.min(width/w, height/h);
      this._stage.style.setProperty("--phone-width", (compact ? width/scale : PHONE.width) + "px");
      this._stage.style.setProperty("--tall", height/scale + "px");
      this._stage.style.setProperty("--scale", scale);
      this._fitText(scale);
      // The wires are drawn on a canvas, so give it one pixel per screen pixel instead of 1280x768 stretched up.
      // It covers the whole ring of tiles whichever way up the screen is; a phone has only the orb and its timer rings.
      const wires = this._wires?.canvas;
      if (wires) {
        const density = Math.min(3, scale * (window.devicePixelRatio || 1) * (compactWide ? .65 : 1));
        const [cw, ch] = (phone ? [PHONE.width, PHONE.hero] : [STAGE.width, STAGE.height]).map((size) => Math.round(size * density));
        if (wires.width !== cw || wires.height !== ch) {wires.width = cw; wires.height = ch;}
      }
    }
    _fitText(scale) {
      // Embedded WebKit can scale boxes without scaling text. Some builds report
      // an inverse-zoomed font size (#340); others still report its CSS size (#411).
      // Recheck only when the fit changes, not on animation frames or state updates.
      if (!this._stage.isConnected || !Number.isFinite(scale) || scale <= 0 || this._textFitScale === scale) return;
      this._textFitScale = scale;
      let compensate = false;
      if (Math.abs(scale - 1) > .08) {
        const probe = document.createElement("span");
        probe.className = "sentient-text-zoom-probe";
        probe.setAttribute("aria-hidden", "true");
        probe.style.cssText = "position:absolute;visibility:hidden;pointer-events:none;white-space:nowrap;font-size:16px;line-height:1";
        probe.append(document.createTextNode("MMMMMMMM"));  // Measurement glyphs, not a UI label.
        const reference = probe.cloneNode(true);
        reference.className = "sentient-text-zoom-reference";
        this._stage.append(probe);
        this.shadowRoot.append(reference);
        try {
          const measured = parseFloat(getComputedStyle(probe).fontSize);
          const width = el => {
            const range = document.createRange();
            range.selectNodeContents(el);
            return range.getBoundingClientRect().width;
          };
          const baseWidth = width(reference);
          const ratio = baseWidth > 0 ? width(probe) / baseWidth : NaN;
          // Compare text-run geometry, not the span's CSS box. Bias towards
          // leaving normal text alone when measurement is unavailable or ambiguous.
          const fixedText = Math.abs(ratio - 1) < .035 && Math.abs(ratio - scale) > .06;
          compensate = fixedText || (Number.isFinite(measured) && measured > 0 &&
            Math.abs(measured - 16) > .5 && Math.abs(measured * scale - 16) < .5);
        } finally {
          probe.remove();
          reference.remove();
        }
      }
      this._stage.classList.toggle("text-compensated", compensate);
      if (compensate) this._stage.style.setProperty("--sentient-dash-text-scale", scale);
      else this._stage.style.removeProperty("--sentient-dash-text-scale");
    }
    async _loadSettings() {
      const cycle = ++this._loadCycle;
      this._settingsLoading = true;
      this._syncSettingsSubscription();
      let result;
      try {
        result = await this._hass.callWS({type:"sentient/dashboard"});
      } catch (error) {
        // A Lovelace preview can use a settings snapshot on an older integration.
        result = (error?.code === "unknown_command" && this._config.preview_settings)
          ? {enabled:true, settings:this._config.preview_settings} : null;
      }
      if (cycle !== this._loadCycle || !this.isConnected) return;
      this._settingsLoading = false;
      this._settings = result || {enabled:false};
      const ready = Boolean(result?.enabled && (!this._houseOnly || this._houseOn));
      this._stage.classList.toggle("inactive", !ready);
      this._status.hidden = ready;
      this._stage.querySelector(".tiles").hidden = !ready;
      this._coreButton.hidden = !ready;
      this._summary.hidden = !ready;
      if (!ready) {
        this._profile = null;
        this._stop();
        this._status.textContent = !result ? "Sentient Dashboard settings are unavailable."
          : result.enabled ? "Switch on House view in Sentient settings." : "Enable Sentient Dashboard in Sentient settings.";
      } else {
        this._bind();
        this._loadHolo();
        this._start();
      }
    }
    _stopSettingsSubscription() {
      const subscription = this._settingsSubscription;
      this._settingsSubscription = null;
      subscription?.unsubscribe?.();
    }
    _syncSettingsSubscription() {
      const connection = this._hass.connection;
      if (connection === this._settingsSubscription?.connection) return;
      this._stopSettingsSubscription();
      if (!connection?.subscribeEvents) return;
      const subscription = this._settingsSubscription = {connection};
      const current = () => this._settingsSubscription === subscription;
      connection.subscribeEvents(() => {
        if (current()) this._loadSettings();
      }, "sentient_dashboard_settings_changed").then((unsubscribe) => {
        if (current()) subscription.unsubscribe = unsubscribe;
        else unsubscribe();
      }).catch(() => {
        if (current()) this._settingsSubscription = null;
      });
    }
    // Draw the tiles this house has chosen, but only start again when the list has changed.
    _applyTiles() {
      const tiles = resolveTiles(this._config, this._settings?.settings);
      if (JSON.stringify(tiles) !== this._tileSignature) {
        this._mountTiles(tiles);
        this._rays = null;
        this._signatures = null;
        this._lightsInitialised = false;
        if (this._open && !this._tileMeta.has(this._open) && !BUILTIN_TILES[this._open]) this._setDrawer("");
      }
      return tiles;
    }
    _bind() {
      this._profile = bindings(this._hass, this._settings.settings || {}, this._config.entities || {}, this._applyTiles());
      this._updateState(false);
      this._loadScope();
      this._syncCameras();
      this._setDrawer(this._open || "");
      this._syncForecast();
      this._chooseView();
      this._house?.refresh();
    }
    /* The house view (Settings, This page): another way of looking at the same home, one tap away. Which of the two a screen
       shows is remembered on that screen; #house opens it once without changing that. Nothing of it loads until it is shown.
       On someone's own dashboard, `view: house` on the card shows only the house, and `back: /their-dashboard/page` is where
       its Dashboard button goes. The layout and the switch stay in Sentient's settings, so there is one of each. */
    get _houseOnly() { return this._config.view === "house"; }
    get _houseOn() { return Boolean(this._settings?.settings?.house && !this._config.preview_settings); }
    _chooseView() {
      const hash = location.hash.slice(1);
      let kept = "";
      try { kept = localStorage.getItem("sentient-dashboard-view"); } catch { /* storage switched off: the dashboard shows first */ }
      this._nav.querySelector("[data-house]").hidden = !this._houseOn;
      const show = this._houseOn && Boolean(this._profile) && (this._houseOnly || hash === "house" || !hash && kept === "house");
      if (!this._houseOn) this._dropHouse();
      if (show === this._houseShown) return;
      this._houseShown = show;
      this._setDrawer("");
      this._stage.classList.toggle("under", show);
      this._houseHolder.hidden = !show;
      if (show) this._openHouse(); else this._leaveHouse();
    }
    _setView(house) {
      if (this._houseOnly) {
        if (house) return;
        const back = this._config.back;
        if (typeof back !== "string" || !/^\/(?![/\\])/.test(back)) { history.back(); return; }
        history.pushState(null, "", back);
        window.dispatchEvent(new CustomEvent("location-changed", {detail:{replace:false}}));
        return;
      }
      try { localStorage.setItem("sentient-dashboard-view", house ? "house" : "dashboard"); } catch { /* not remembered, but still shown */ }
      if (location.hash) location.hash = ""; else this._chooseView();
    }
    async _openHouse() {
      try {
        const {createHouse} = await import("./sentient-dashboard-house.js");
        if (!this._houseShown) return;
        if (!this._house) {
          this._house = createHouse({
            hass:() => this._hass, profile:() => this._profile, plan:() => this._settings?.settings?.house?.plan, cameraViews:() => this._settings?.settings?.house?.cameras !== false,
            wants:(what) => this._settings?.settings?.house?.[what] !== false, solid:() => this._settings?.settings?.house?.solid === true, tariff:() => this._settings?.settings?.house?.tariff,
            speechTargets:() => this._settings?.settings?.house?.speech_targets || [],
            houseView:() => this._houseOnly ? this._config.house_view : undefined,
            houseFloor:() => this._houseOnly ? this._config.house_floor : undefined,
            houseRoom:() => this._houseOnly ? this._config.house_room : undefined,
            occupancy:() => this._settings?.settings?.house?.occupancy === true
              && this._sensor("guest_mode")?.state !== "on" && !this._sensor("mind")?.attributes?.guest_mode,
            occupancyText:(text) => this._i18n?.t(this._hass, text) ?? text,
            holo:() => this._holo, canvas:() => this._canvas, orbSize:CANVAS, orbFailed:() => this._lostHolo(),
            mode:() => this._mode, busy:() => this._timerActive, held:() => this._held,
            name:(id) => this._name(id), sensor:(key) => this._sensor(key), info:(id) => this._moreInfo(id),
            talk:() => this._talk(), quick:(action) => this._quickAction(action), cameras:(id) => this._showCamera(id),
            closeDrawer:() => { if (!this._open) return false; this._setDrawer(""); return true; }, leave:() => this._setView(false),
          });
          this._houseHolder.replaceChildren(this._house.el);
          this._translateHouse();
        }
        this._house.show();
      } catch (error) {
        console.error("Sentient: the house view could not open", error);
        if (this._houseShown) this._setView(false);
      }
    }
    _translateHouse() {
      if (this._i18n && this._house && !this._houseWords) this._houseWords = this._i18n.attach(this._house.el.shadowRoot, this._hass);
    }
    // the orb goes back to its place in the middle of the dashboard
    _leaveHouse() {
      this._house?.hide();
      if (this._canvas && !this._stage.contains(this._canvas)) this._stage.querySelector(".fallback").after(this._canvas);
    }
    _dropHouse() {
      if (!this._stage) return;
      this._houseShown = false;
      this._stage.classList.remove("under");
      this._houseHolder.hidden = true;
      this._leaveHouse();
      this._house?.dispose();
      this._house = this._houseWords = null;
    }
    async _loadHolo() {
      if (!this._profile || this._holo || this._holoLoading || !this.isConnected) return;
      const cycle = (this._holoCycle || 0) + 1;
      this._holoCycle = cycle;
      this._holoLoading = true;
      try {
        if (!window.SentientDashboardHolo && !this._config.preview_settings) {
          await import("./sentient-dashboard-holo.js");
        }
        const api = window.SentientDashboardHolo;
        if (!api) return;
        const library = await api.load();
        if (!this.isConnected || cycle !== this._holoCycle) return;
        // A renderer disposed after losing its context cannot reuse its canvas.
        const canvas = document.createElement("canvas");
        canvas.className = "holo";
        canvas.setAttribute("aria-hidden", "true");
        if (this._canvas.isConnected) this._canvas.replaceWith(canvas);
        this._canvas = canvas;
        this._holo = api.create(library, canvas, CANVAS.width, CANVAS.height);
        this._stage.classList.add("has-holo");
        this._rays = null;
        this._lightsInitialised = false;
      } catch {
        if (cycle === this._holoCycle) this._retryAt = performance.now() + 5000 * ++this._retries;
      } finally {
        if (cycle === this._holoCycle) this._holoLoading = false;
      }
    }
    _start() {
      if (!this._raf && this._profile && !document.hidden) this._raf = requestAnimationFrame(this._frame);
    }
    _frame = (time) => {
      this._raf = 0;
      if (!this._profile || !this.isConnected || document.hidden) return;
      this._start();
      if (time - this._lastDraw < 32) return;
      this._lastDraw = time;
      if (this._stateDirty) this._updateState(true);
      if (Math.floor(time / 500) !== this._clockTick) {
        this._clockTick = Math.floor(time / 500);
        this._updateClock();
      }
      if (!this._holo && !this._holoLoading && this._retries < 3 && time >= this._retryAt
          && (window.SentientDashboardHolo || !this._config.preview_settings)) this._loadHolo();
      if (this._holo && this._page === "home") {
        try {
          for (const category of this._activationBursts) this._holo.fireSynapses(category);
          this._activationBursts.length = 0;
          if (!this._lightsInitialised) this._showRingStates();
          if (this._houseShown) return;  // the house view draws the orb itself
          this._holo.render({mode:this._mode, boot:1, activity:this._timerActive, heldSynapses:this._held});
          // Back off consecutive failures, and give a working renderer a fresh recovery budget.
          this._retries = 0;
        } catch { this._lostHolo(); }
      }
      if (this._page === "home" && !this._houseShown) this._drawWires(time);
    };
    _lostHolo() {
      this._holo?.dispose();
      this._holo = null;
      this._stage.classList.remove("has-holo");
      this._retryAt = performance.now() + 5000 * ++this._retries;
      this._rays = null;
    }
    _state(id) { return this._hass.states?.[id]; }
    _displayState(state, override) {
      return state ? this._hass.formatEntityState?.(state, override) : undefined;
    }
    _name(id) { return this._state(id)?.attributes?.friendly_name || id.split(".").at(-1).replaceAll("_", " "); }
    _first(ids) { return ids.map((id) => this._state(id)).find(available); }
    _sensor(key) { return this._state(this._profile?.sensors[key]); }
    _captureActivations(previous, current) {
      for (const category of ["lights","devices"]) {
        for (const id of this._profile[category]) {
          if (previous[id]?.state === current[id]?.state || !available(previous[id])) continue;
          if (isPowered(previous[id],id) || !isPowered(current[id],id)) continue;
          if (this._activationBursts.length === 64) this._activationBursts.shift();
          this._activationBursts.push(category);
        }
      }
    }

    _arrived = () => { if (!this._config?.preview_settings && followLink()) this._readPage(); };
    _readPage = () => {
      const page = location.hash.slice(1);
      this._page = !this._houseOnly && PAGES.some(([key]) => key === page) ? page : "home";
      if (this._page !== "weather") this._radar = false;  // the rain radar is another site: it opens only when asked, on each visit
      this._stage.classList.toggle("deeper", this._page !== "home");
      this._stage.classList.toggle("vision-page", this._page === "cameras");
      for (const button of this._nav.querySelectorAll("button")) {
        if (button.dataset.page === this._page) button.setAttribute("aria-current", "page");
        else button.removeAttribute("aria-current");
      }
      this._setDrawer("");
      this._stage.scrollTop = 0;
      this._renderPage();
      this._syncForecast();
      this._chooseView();
    };
    _replace(element, html) {
      if (element._sentientContent === html) return;
      element._sentientContent = html;
      element.innerHTML = html;
    }
    _row(label, value, id, alert = false) {
      const content = `<span>${esc(label)}</span><b>${esc(value)}</b>`;
      const classes = "reading" + (alert ? " alert" : "");
      return id ? `<button type="button" class="${classes}" data-entity="${esc(id)}">${content}</button>`
        : `<div class="${classes}">${content}</div>`;
    }
    _entityRows(ids, format) {
      return ids.map((id) => {
        const state = this._state(id);
        const stateLabel = available(state)
          ? state.state.replaceAll("_", " ") + (state.attributes?.unit_of_measurement ? " " + state.attributes.unit_of_measurement : "")
          : "Offline";
        return this._row(this._name(id), format?.(state) ?? stateLabel, id);
      }).join("");
    }
    _paneContext() {
      return {
        p:this._profile, now:Date.now(), locale:this._hass.locale?.language, fahrenheit:this._hass.config?.unit_system?.temperature === "°F", config:this._config, history:this._scope,
        state:(id) => this._state(id), displayState:(state, override) => this._displayState(state, override), name:(id) => this._name(id), sensor:(key) => this._sensor(key),
      };
    }
    _loadPanes() {
      if (this._panes || this._panesLoading) return;
      this._panesLoading = import("./sentient-dashboard-panes.js").then((module) => {
        this._panes = module;
        const style = document.createElement("style");
        style.textContent = module.PANES_CSS;
        this.shadowRoot.append(style);
        if (this._profile) this._renderRails();
      }, () => { this._panesFailed = true; if (this._profile) this._renderRails(); });
    }
    // The pop-ups' layouts load on first use; until they have, the pop-up shows its title only and is drawn again when they arrive.
    _loadPopups() {
      if (this._popups || this._popupsLoading) return;
      this._popupsLoading = import("./sentient-dashboard-popups.js").then((module) => {
        this._popups = module;
        const style = document.createElement("style");
        style.textContent = module.POPUPS_CSS;
        this.shadowRoot.append(style);
        if (this._open) this._renderDrawer();
      }, () => { this._popupsFailed = true; if (this._open) this._renderDrawer(); });
    }
    _renderRails() {
      const p = this._profile;
      const panes = this._panes;
      this._loadPopups();   // ready before the first tap, so a pop-up never opens empty
      if (!panes) {
        this._loadPanes();
        if (this._panesFailed) for (const element of this._rails.values()) this._replace(element, "<p>The side panels could not load.</p>");
        return;
      }
      const ctx = this._paneContext();
      const titles = {perimeter:"Perimeter", attention:"Attention", stream:"Sentient Stream", situation:"Situation", quick:"Lights", vitals:"Core Vitals", voices:"Voice Nodes"};
      const empty = {
        perimeter:"No contact sensors selected.", stream:"No recent Sentient activity.", situation:"No house status yet.", voices:"No Assist satellites selected.",
      };
      for (const key of Object.keys(titles)) {
        const out = panes[key](ctx);
        const element = this._rails.get(key);
        this._replace(element, out.html || `<p>${empty[key] || ""}</p>`);
        const pane = element.closest(".pane");
        pane.dataset.pane = key;
        pane.hidden = Boolean(out.none);
        const heading = pane.querySelector(".ttl"), tag = pane.querySelector(".tag");
        const title = out.title || titles[key];
        if (heading.dataset.title !== title) { heading.dataset.title = title; heading.textContent = title; }
        if (tag.dataset.tag !== (out.tag || "")) { tag.dataset.tag = out.tag || ""; tag.textContent = out.tag || ""; }
        tag.classList.toggle("warn", Boolean(out.warn));
        if (key === "stream") this._playing = Boolean(out.playing);
      }
      this._replace(this._chips, panes.chips(ctx));
      this._replace(this._strip, panes.strip(ctx));
      for (const action of ["hush","guest_mode"]) {
        const button = this.shadowRoot.querySelector(`[data-action="${action}"]`);
        const state = this._sensor(action);
        button.hidden = !state?.entity_id?.startsWith("switch.");
        button.setAttribute("aria-pressed", String(state?.state === "on"));
      }
      this.shadowRoot.querySelector('[data-action="lights"]').disabled = !p.lights.length;
    }
    // The system-monitor lines on the Core Vitals scope: the last few minutes, then one more reading every few seconds.
    async _loadScope() {
      const system = this._profile?.system || {};
      const ids = Object.values(system).filter(Boolean);
      if (!ids.length || this._scope) return;
      this._scope = {cpu:[], mem:[], temp:[]};
      const keys = Object.fromEntries(Object.entries(system).filter(([, id]) => id).map(([key, id]) => [id, key]));
      try {
        const start = new Date(Date.now() - 6 * 60000).toISOString();
        const result = await this._hass.callWS({type:"history/history_during_period", start_time:start, entity_ids:ids, minimal_response:true, no_attributes:true, significant_changes_only:false});
        for (const [id, rows] of Object.entries(result || {})) {
          const key = keys[id];
          if (key) this._scope[key] = list(rows).map((row) => parseFloat(row.s)).filter(Number.isFinite).slice(-90);
        }
      } catch { /* the live readings still draw */ }
    }
    _sampleScope() {
      const now = Date.now();
      if (!this._scope || now - (this._scopeAt || 0) < 4000) return;
      this._scopeAt = now;
      for (const [key, id] of Object.entries(this._profile.system)) {
        const value = parseFloat(this._state(id)?.state);
        if (!id || !Number.isFinite(value)) continue;
        this._scope[key].push(value);
        if (this._scope[key].length > 90) this._scope[key].shift();
      }
      if (this._page === "home") this._panes && this._replaceVitals();
    }
    _replaceVitals() {
      const element = this._rails.get("vitals");
      if (element) this._replace(element, this._panes.vitals(this._paneContext()).html);
    }
    _loadPages() {
      if (this._pages || this._pagesLoading) return;
      this._pagesLoading = import("./sentient-dashboard-pages.js").then((module) => {
        this._pages = module;
        const style = document.createElement("style");
        style.textContent = module.PAGES_CSS;
        this.shadowRoot.append(style);
        this._renderPage();
      }, () => { this._pagesFailed = true; this._renderPage(); });
    }
    _renderPage() {
      const p = this._profile, page = this._page;
      this._pageElement.hidden = !p || page === "home";
      if (!p || page === "home") return;
      if (!this._pages) {
        this._loadPages();
        if (this._pagesFailed) this._replace(this._pageElement, "<p>This page could not load.</p>");
        return;
      }
      const layout = {climate:"climate", weather:"weather", mind:"mind", cameras:"vision"}[page];
      const sections = this._pages.PAGES[page]({
        ...this._paneContext(), area:(id) => this._area(id), forecast:this._forecast, hourly:this._hourly, radar:Boolean(this._radar),
        latitude:this._hass.config?.latitude, longitude:this._hass.config?.longitude,
      });
      const signature = layout + ":" + sections.map((item) => item.key + item.cls).join();
      if (this._pageSignature !== signature) {
        this._pageSignature = signature;
        this._pageElement._sentientContent = null;
        this._pageElement.innerHTML = `<div class="pg ${layout}">${sections.map((item) => `<section class="pane ${item.cls}" data-k="${item.key}"></section>`).join("")}</div>`;
      }
      for (const item of sections) this._replace(this._pageElement.querySelector(`[data-k="${item.key}"]`), item.html);
    }
    _area(id) {
      const row = this._hass.entities?.[id];
      const areaId = row?.area_id || this._hass.devices?.[row?.device_id]?.area_id;
      return this._hass.areas?.[areaId]?.name || "";
    }
    _stopForecast() {
      this._forecastCycle = (this._forecastCycle || 0) + 1;
      for (const unsubscribe of this._forecastUnsubscribes || []) unsubscribe();
      this._forecastUnsubscribes = [];
      this._forecastFor = null;
      this._forecast = null;
      this._hourly = null;
    }
    _syncForecast() {
      const entity = this._page === "weather" && this._profile?.weather[0];
      const connection = this._hass?.connection;
      if (!entity || !connection?.subscribeMessage) {
        if (this._forecastFor) this._stopForecast();
        return;
      }
      if (entity === this._forecastFor) return;
      this._stopForecast();
      this._forecastFor = entity;
      const cycle = this._forecastCycle;
      for (const [type, key, count] of [["daily", "_forecast", 7], ["hourly", "_hourly", 24]]) {
        connection.subscribeMessage((message) => {
          if (cycle !== this._forecastCycle || !this.isConnected) return;
          this[key] = list(message.forecast).slice(0, count);
          this._renderPage();
        }, {type:"weather/subscribe_forecast", entity_id:entity, forecast_type:type})
          .then((unsubscribe) => {
            if (cycle === this._forecastCycle && this.isConnected) this._forecastUnsubscribes.push(unsubscribe);
            else unsubscribe();
          }).catch(() => {});  // a weather service may offer only one of the two
      }
    }

    _updateClock() {
      const now = Date.now();
      const minute = Math.floor(now / 60000);
      const locale = this._hass.locale?.language;
      if (minute !== this._displayMinute || locale !== this._clockLocale) {
        this._displayMinute = minute;
        this._clockLocale = locale;
        this._time.textContent = new Date(now).toLocaleTimeString(locale, {hour:"2-digit", minute:"2-digit"});
        this._time.nextElementSibling.textContent = new Date(now).toLocaleDateString(locale, {weekday:"long", day:"numeric", month:"long"});
      }
      const totals = this._timerTotals;
      const timers = [];
      for (const id of this._profile.timers) {
        const time = Date.parse(this._state(id)?.state);
        const left = Math.ceil((time - now) / 1000);
        if (!(left > 0 && time - now <= 21600000)) continue;
        const previous = totals.get(id);
        const total = previous?.end === time ? Math.max(previous.total, left) : left;
        if (previous?.end !== time || previous.total !== total) totals.set(id, {end:time, total});
        timers.push({id, time, left, total, name:this._name(id).replace(/\s+next[ _]timer.*$/i, "")});
      }
      // Retain the starting duration only for timers still being displayed.
      if (totals.size > timers.length) {
        const active = new Set(timers.map((timer) => timer.id));
        for (const id of totals.keys()) if (!active.has(id)) totals.delete(id);
      }
      this._timers = timers.sort((a,b) => a.time - b.time);
      const next = this._timers[0];
      this._timerActive = Boolean(next);
      const badge = this._summary.querySelector("small");
      badge.classList.toggle("countdown", this._timerActive);
      const label = next ? `${next.name} ${Math.floor(next.left/60)}:${String(next.left%60).padStart(2,"0")}`
        : this._speaker ? this._name(this._speaker).replace(/\s*assist satellite$/i, "") : "Tap to talk";
      if (this._clockLabel !== label) {
        this._clockLabel = label;
        badge.textContent = label;
      }
      this._panes?.tick(this.shadowRoot, now);
      this._sampleScope();
    }
    _updateState(animate) {
      this._stateDirty = false;
      const p = this._profile;
      const states = (ids) => ids.map((id) => this._state(id));
      const on = (ids) => states(ids).filter((state) => state?.state === "on").length;
      const activeContacts = on(p.contacts);
      const detected = on(p.visionSensors);
      const alarm = p.alarm.length === 1 ? this._first(p.alarm) : undefined;
      const activeAlarms = p.alarm.filter((id) => ["triggered", "pending"].includes(this._state(id)?.state));
      const alert = activeAlarms.length > 0;
      const climate = p.climate.length === 1 ? this._first(p.climate) : undefined;
      const thermal = p.climate.filter((id) => ["heating","cooling"].includes(this._state(id)?.attributes?.hvac_action));
      const thermalAction = thermal.length ? this._state(thermal[0]).attributes.hvac_action : null;
      // several thermostats: how cool to how warm the rooms are, since one number would be a guess at which matters
      const temperatures = states(p.climate).filter(available).map((state) => parseFloat(state.attributes?.current_temperature)).filter(Number.isFinite);
      const [coolest, warmest] = [Math.min(...temperatures), Math.max(...temperatures)].map((value) => fmt(value));
      const spread = !temperatures.length ? String(p.climate.length) : coolest === warmest ? coolest + "°" : `${coolest}–${warmest}°`;
      const weather = this._first(p.weather);
      const mind = this._state(p.sensors.mind);
      const health = this._state(p.sensors.health);
      const issues = health?.attributes?.issues?.length || 0;
      const ai = mind?.attributes?.ai;
      const activeSpeakers = states(p.speakers).filter((state) => ["listening","processing","responding"].includes(state?.state));
      const speaker = activeSpeakers[0];
      this._speaker = speaker?.entity_id;
      this._mode = ({listening:"listen", processing:"think", responding:"speak"})[speaker?.state] || (ai?.failing ? "warn" : "");
      const hushed = this._sensor("hush")?.state === "on";
      const offline = p.speakers.length > 0 && !states(p.speakers).some(available);
      const label = ({listen:"Listening", think:"Thinking", speak:"Speaking", warn:"Degraded"})[this._mode] || (offline ? "Offline" : hushed ? "Hushed" : "Standby");
      const heading = this._summary.querySelector("b");
      if (heading.dataset.label !== label) { heading.dataset.label = label; heading.textContent = label; }
      const kitchen = this._first(p.kitchen);
      const kitchenStatus = p.kitchen.filter((id) => !p.roomStatusExcluded?.includes(id));
      const kitchenHeating = p.kitchen.filter((id) => {
        const state = this._state(id);
        return ["heating","boiling"].includes(state?.state)
          || state?.attributes?.hvac_action === "heating" || state?.attributes?.current_operation === "heating";
      });
      const boiling = kitchenHeating.length > 0;
      const heatLabel = thermalAction ? thermalAction[0].toUpperCase()+thermalAction.slice(1) : "";
      const activeDevices = p.devices.filter((id) => isPowered(this._state(id), id)).length;
      const cameraCount = states(p.cameras).filter(available).length;
      const info = {
        security:[alert ? "Alert" : (this._displayState(alarm) || alarm?.state?.replaceAll("_"," ")) || (p.contacts.length ? "Perimeter" : dash), p.contacts.length ? (activeContacts ? `${activeContacts} open` : "All closed") : "No contacts", activeContacts > 0 || alert, p.contacts, true],
        cameras:[detected ? "Person" : (p.cameras.length ? `${cameraCount}/${p.cameras.length} live` : dash), detected ? `${detected} active detector${detected === 1 ? "" : "s"}` : "Camera feeds", detected > 0, p.cameras],
        climate:[climate ? fmt(climate.attributes?.current_temperature) + "°" : (p.climate.length > 1 ? spread : dash), climate ? `Set ${fmt(climate.attributes?.temperature)}° · ${heatLabel || climate.state}` : (heatLabel || (p.climate.length > 1 ? `${p.climate.length} thermostats` : p.climate.length ? "Thermostats" : "No thermostat")), thermal.length > 0, p.climate],
        kitchen:[boiling ? "Heating" : kitchen ? (on(kitchenStatus) || 0) + " on" : dash, kitchen ? this._name(kitchen.entity_id) : "No devices", boiling, kitchenStatus],
        weather:[weather ? fmt(weather.attributes?.temperature) + "°" : dash, this._displayState(weather) || weather?.state?.replaceAll("_"," ") || "No weather source", false, []],
        devices:[p.devices.length ? `${activeDevices}/${p.devices.length}` : dash, "Devices on", false, p.devices],
        lights:[p.lights.length ? `${on(p.lights)}/${p.lights.length}` : dash, "Lights on", false, p.lights],
        ai:[ai?.today !== undefined ? `${ai.today} jobs` : available(mind) ? mind.state : dash, issues ? `${issues} health issue${issues === 1 ? "" : "s"}` : health ? "All healthy" : "Sentient status", activeSpeakers.length > 0, p.speakers],
      };
      for (const tile of this._tileMeta.values()) {
        const group = p.custom?.[tile.id];
        if (!group) continue;
        const statusControls = group.statusControls || group.controls;
        const active = statusControls.filter((id) => isPowered(this._state(id), id)).length;
        const reading = group.readings.map((id) => this._state(id)).find(available);
        const count = group.controls.length;
        info[tile.id] = [
          count ? `${active} on` : dash,
          reading ? `${fmt(reading.state)}${reading.attributes?.unit_of_measurement || ""}` : count ? `${count} device${count === 1 ? "" : "s"}` : "No devices",
          false, statusControls, false,
        ];
      }
      const previousCategories = this._heldCategories || [];
      const categories = [];
      const previous = this._signatures || {};
      const signatures = {};
      for (const [key, [value, caption, held, ids, warnOn]] of Object.entries(info)) {
        const tile = this._tileElements.get(key);
        if (!tile) continue;  // a built-in tile this house has hidden
        const bars = ids.slice(0, 9).map((id) => {
          const state = this._state(id)?.state;
          return state === "on" ? (warnOn ? "alert" : "on") : (["off", "unknown", "unavailable"].includes(state) || !state ? "" : "on");
        });
        const sign = JSON.stringify([key === "climate" || key === "weather" ? "" : value, caption, bars, held]);
        signatures[key] = sign;
        if (tile.value.textContent !== value) tile.value.textContent = value;
        if (previous[key] !== sign) {
          tile.caption.textContent = caption;
          tile.button.classList.toggle("held", held);
          tile.bars.innerHTML = bars.map((bar) => `<i class="${bar}"></i>`).join("");
          if (animate && previous[key] && !held && !previousCategories.includes(key) && !["lights","devices","kitchen"].includes(key)) {
            this._holo?.fireSynapses(key);
          }
          this._lightsInitialised = false;
        }
        if (held) categories.push(key);
      }
      this._signatures = signatures;
      this._heldCategories = categories;
      this._held = [
        ...[...activeAlarms,...p.contacts.filter((id) => this._state(id)?.state === "on")].map((id) => "security:"+id),
        ...p.visionSensors.filter((id) => this._state(id)?.state === "on").map((id) => "cameras:"+id),
        ...thermal.map((id) => "climate:"+id),
        ...kitchenHeating.map((id) => "kitchen:"+id),
        ...activeSpeakers.map((state) => "ai:"+state.entity_id),
      ].filter((held) => this._tileElements.has(held.split(":", 1)[0]));
      this._renderRails();
      this._renderPage();
      if (this._open) this._renderDrawer();
      this._updateClock();
    }
    _showRingStates() {
      for (let ring = 0; ring < MAX_TILES; ring++) this._holo.ringLight(ring, null, true);  // a hidden tile's ring goes dark
      for (const [key, tile] of this._tileElements) this._holo.ringLight(tile.ring, this._heldCategories.includes(key) ? 0xffbe55 : null, true);
      this._lightsInitialised = true;
    }
    // An arc round the orb for each running Echo timer: amber and shrinking, red once it has run out.
    _drawTimers(ctx) {
      const compactWide = this._stage.classList.contains("compact-wide");
      for (const [index, timer] of (this._timers || []).slice(0, 4).entries()) {
        const radius = compactWide ? 120 + 15 * index : (this._phone ? 132 : 176) + 11 * index;
        const share = Math.max(0, Math.min(1, timer.left / Math.max(1, timer.total)));
        const colour = timer.left <= 0 ? "255,75,92" : "255,190,85";
        ctx.lineCap = "round";
        ctx.strokeStyle = `rgba(${colour},.16)`;
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.arc(STAGE.x, STAGE.y, radius, 0, 2 * Math.PI);
        ctx.stroke();
        ctx.strokeStyle = `rgba(${colour},.92)`;
        ctx.shadowColor = `rgba(${colour},.8)`;
        ctx.shadowBlur = 8;
        ctx.beginPath();
        ctx.arc(STAGE.x, STAGE.y, radius, -Math.PI / 2, -Math.PI / 2 + share * 2 * Math.PI);
        ctx.stroke();
        ctx.shadowBlur = 0;
        ctx.fillStyle = `rgb(${colour})`;
        ctx.font = `700 ${compactWide ? 16 : 9}px Roboto,system-ui,sans-serif`;
        ctx.textAlign = "left";
        ctx.fillText(`${timer.name.toUpperCase()} ${Math.floor(timer.left / 60)}:${String(timer.left % 60).padStart(2, "0")}`, STAGE.x + 6, STAGE.y - radius - 4);
      }
    }
    _drawWires(time) {
      const ctx = this._wires;
      if (!ctx) return;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
      if (this._phone) {
        const size = ctx.canvas.width / PHONE.width;
        ctx.setTransform(size, 0, 0, size, (PHONE.x - STAGE.x) * size, (PHONE.y - STAGE.y) * size);
      } else ctx.setTransform(ctx.canvas.width / STAGE.width, 0, 0, ctx.canvas.height / STAGE.height, 0, 0);
      if (this._open) return;
      this._drawTimers(ctx);
      if (this._phone) return;  // the tiles are a list below the orb there, with nothing to wire up
      if (!this._rays) {
        this._rays = [...this._tileElements].map(([key, tile]) => {
          const {x,y,angle,ring} = tile;
          const end = this._holo?.ringAt(ring, -angle);
          const x2 = end ? CANVAS.left + end[0] : STAGE.x + (62+7*ring)*Math.cos(angle);
          const y2 = end ? CANVAS.top + end[1] : STAGE.y + (62+7*ring)*Math.sin(angle);
          const dx = x2-x, dy = y2-y, span = Math.hypot(dx,dy) || 1;
          const fraction = Math.min(74/Math.max(Math.abs(dx),.001), 50/Math.max(Math.abs(dy),.001));
          const x1 = x + dx*fraction, y1 = y + dy*fraction;
          return [key, x1, y1, (x1+x2)/2 - dy/span*16, (y1+y2)/2 + dx/span*16, x2, y2];
        });
        // Wait for Three.js to update the projection before caching the endpoints.
        if (!this._holo) return;
      }
      ctx.lineCap = "round";
      for (const [i, [key, x1, y1, cx, cy, x2, y2]] of this._rays.entries()) {
        const held = this._heldCategories.includes(key);
        ctx.strokeStyle = held ? "rgba(255,190,85,.64)" : "rgba(0,255,247,.37)";
        ctx.lineWidth = held ? 1.8 : 1.3;
        ctx.beginPath();
        ctx.moveTo(x1,y1);
        ctx.quadraticCurveTo(cx,cy,x2,y2);
        ctx.stroke();
        const t = (time*(held ? .00068 : .00028) + i*.127)%1;
        const rest = 1-t;
        const x = rest*rest*x1 + 2*rest*t*cx + t*t*x2;
        const y = rest*rest*y1 + 2*rest*t*cy + t*t*y2;
        ctx.fillStyle = held ? "#ffe2a3" : "#c1fff9";
        ctx.beginPath();
        ctx.arc(x,y,1.55,0,2*Math.PI);
        ctx.moveTo(x2+2.15,y2);
        ctx.arc(x2,y2,2.15,0,2*Math.PI);
        ctx.fill();
      }
    }
    _syncCameras() {
      // Every camera stays in the list; only this many live pictures are opened at once.
      const all = this._profile?.cameras || [];
      const wanted = all.slice(0, this._profile?.cameraLimit ?? DEFAULT_CAMERA_LIMIT);
      for (const [id, stream] of this._streams) {
        if (wanted.includes(id)) continue;
        stream.frame.remove();
        this._streams.delete(id);
      }
      for (const id of wanted) {
        if (this._streams.has(id)) continue;
        const frame = document.createElement("div");
        frame.className = "camera-frame";
        frame.innerHTML = `<div class="camera-holder"></div><button type="button" data-entity="${esc(id)}">${esc(this._name(id))}</button>`;
        this._cameraDeck.append(frame);
        const stream = {frame, holder:frame.firstElementChild};
        this._streams.set(id, stream);
        this._buildCamera(id, stream);
      }
    }
    async _buildCamera(id, stream) {
      const cycle = this._cameraCycle;
      try {
        const helpers = await window.loadCardHelpers();
        const card = await helpers.createCardElement({type:"picture-entity", entity:id, camera_view:"live", show_name:false, show_state:false, tap_action:{action:"none"}});
        if (cycle !== this._cameraCycle || this._streams.get(id) !== stream) return;
        if (!card || /error/i.test(card.localName)) throw new Error("Native camera card unavailable");
        card.hass = this._hass;
        stream.card = card;
        stream.holder.append(card);
      } catch {
        if (this._streams.get(id) === stream) this._setCameraPicture(id, stream);
      }
    }
    _setCameraPicture(id, stream) {
      const picture = this._state(id)?.attributes?.entity_picture;
      if (!picture || stream.picture === picture || !picture.startsWith("/api/")) return;
      stream.picture = picture;
      const img = document.createElement("img");
      img.alt = this._name(id);
      img.style.width = img.style.height = "100%";
      img.style.objectFit = "cover";
      img.src = this._hass.hassUrl ? this._hass.hassUrl(picture) : picture;
      stream.holder.replaceChildren(img);
    }
    /* the live pictures, with the one that was tapped first and full width */
    _showCamera(id) {
      if (id && !this._streams.has(id)) return this._moreInfo(id);
      this._setDrawer("cameras");
      if (id) this._streams.get(id).frame.classList.add("chosen");
      this._cameraDeck.scrollTop = 0;
    }
    _setDrawer(key) {
      for (const {frame} of this._streams.values()) frame.classList.remove("chosen");
      const opened = this._open;
      this._open = key;
      if (!this._drawer) return;
      this._holdPage(Boolean(key), Boolean(opened));
      this._drawer.hidden = !key;
      const pageFeeds = Boolean(this._profile && !key && this._page === "cameras");
      const showFeeds = key === "cameras" || pageFeeds;
      this._cameraDeck.classList.toggle("parked", !showFeeds);
      this._cameraDeck.classList.toggle("visible", showFeeds);
      this._cameraDeck.classList.toggle("page-feeds", pageFeeds);
      this._cameraDeck.inert = !showFeeds;
      this._cameraDeck.setAttribute("aria-hidden", String(!showFeeds));
      for (const [tile, {button}] of this._tileElements) button.setAttribute("aria-expanded", String(tile === key));
      if (key) this._renderDrawer();
    }
    // On a phone the page behind a pop-up stays still, and is where it was when the pop-up closes.
    _holdPage(open, was) {
      if (open === was) return;
      if (open) this._scrolled = this._stage.scrollTop;
      if (open && this._phone) this._stage.scrollTop = 0;
      this._stage.classList.toggle("popup", open);
      if (!open && this._phone) this._stage.scrollTop = this._scrolled || 0;
    }
    _renderDrawer() {
      const key = this._open;
      const p = this._profile;
      if (!key || !p) return;
      const title = this._tileMeta.get(key)?.title || BUILTIN_TILES[key]?.[0] || "";
      this._drawer.querySelector("h2").textContent = title;
      const symbol = this._tileMeta.get(key)?.icon || BUILTIN_TILES[key]?.[1] || "";
      const icon = this._drawer.querySelector(".drawer-icon");
      if (symbol && icon.getAttribute("icon") !== symbol) icon.setAttribute("icon", symbol);
      this._drawer.querySelector(".drawer-grid").hidden = key !== "cameras";
      // A pop-up is not redrawn under a finger: the touch would lose the list it is scrolling. It catches up when the finger lifts.
      if (this._touching) { this._drawerStale = true; return; }
      this._drawerStale = false;
      const grouped = key === "lights" || key === "devices";
      const details = this._details;
      const ids = {
        security:[...p.alarm, ...p.contacts], climate:[...p.climate, ...p.roomSensors],
        weather:p.weather, lights:p.lights, kitchen:p.kitchen, devices:p.devices,
        ai:[...Object.values(p.sensors), ...p.speakers, ...p.media],
      }[key] || (p.custom?.[key] ? [...p.custom[key].controls, ...p.custom[key].readings] : []);
      let html;
      if (key === "cameras") {
        html = p.cameras.length ? "" : "<p>No devices selected for this view.</p>";  // the live pictures are the camera deck
      } else if (BUILTIN_TILES[key]) {  // custom tiles are plain lists; the built-in ones have their own layouts
        if (!this._popups) {
          this._loadPopups();
          if (!this._popupsFailed) return;
        } else {
          html = grouped ? this._popups.grouped(key, this._popupContext()) : this._popups.POPUPS[key]?.(this._popupContext());
        }
      }
      if (html === undefined) {
        const rows = grouped
          ? p.drawerGroups[key].filter((group) => group.entities.length).map((group) =>
            `<section class="entity-group"><h3>${esc(group.title)}</h3>${this._entityRows(group.entities)}</section>`).join("")
          : ids.map((id) => {
            const state = this._state(id);
            const unit = state?.attributes?.unit_of_measurement || "";
            return `<button type="button" class="detail-row" data-entity="${esc(id)}"><span>${esc(this._name(id))}</span><span>${esc(available(state) ? state.state.replaceAll("_"," ") + (unit ? " " + unit : "") : dash)}</span></button>`;
          }).join("");
        html = rows || "<p>No devices selected for this view.</p>";
      }
      if (this._drawerHTML !== html) {
        const scroll = details.scrollTop;
        details.innerHTML = html;
        this._drawerHTML = html;
        if (scroll && this._drawerKey === key) details.scrollTop = scroll;
      }
      this._drawerKey = key;
    }
    _popupContext() {
      return {...this._paneContext(), area:(id) => this._area(id)};
    }
    _click(event) {
      if (event.target.closest(".house")) return;  // the house view answers its own taps
      if (this._pressHeld) { this._pressHeld = false; return; }  // the press-and-hold already opened the details
      const button = event.target.closest("button");
      if (!button) {
        // a tap anywhere outside an open pop-up closes it
        if (this._open && !event.composedPath().some((node) => node.classList?.contains("drawer") || node.classList?.contains("camera-deck"))) this._setDrawer("");
        return;
      }
      if (button.dataset.toggle) this._toggle(button.dataset.toggle);
      else if (button.dataset.allOff) this._allOff(button.dataset.allOff);
      else if (button.dataset.vacuum) this._vacuum(button.dataset.vacuum);
      else if (button.hasAttribute("data-radar-open")) { this._radar = true; location.hash = "weather"; }
      else if (button.dataset.radar) { this._radar = button.dataset.radar === "on"; this._renderPage(); }
      else if (button.dataset.call) this._call(button.dataset);
      else if (button.hasAttribute("data-talk")) this._talk();
      else if (button.hasAttribute("data-close")) this._setDrawer("");
      else if (button.hasAttribute("data-house")) this._setView(true);
      else if (button.dataset.page) location.hash = button.dataset.page === "home" ? "" : button.dataset.page;
      else if (button.dataset.action) this._quickAction(button.dataset.action);
      else if (button.dataset.group) this._setDrawer(button.dataset.group === this._open ? "" : button.dataset.group);
      else if (button.dataset.entity && this._state(button.dataset.entity)) this._moreInfo(button.dataset.entity);
    }
    // What a pop-up tile may switch: the lights, devices and kitchen things the dashboard shows, and Sentient's own Hush and Guest switches.
    _switchable() {
      const p = this._profile;
      return new Set([...p.lights, ...p.devices, ...p.kitchen, ...Object.values(p.custom || {}).flatMap((tile) => tile.controls),
        ...["hush", "guest_mode"].map((key) => p.sensors[key]).filter(Boolean)]);
    }
    _toggle(id) {
      const service = this._popups?.TOGGLE[String(id).split(".", 1)[0]];
      if (!service || !this._profile || !this._switchable().has(id) || !this._state(id)) return;
      const [domain, name] = service.split(".");
      this._hass.callService(domain, name, {entity_id:id});
      if (navigator.vibrate) navigator.vibrate(15);
    }
    _vacuum(id) {
      const state = this._state(id);
      if (!state || !id.startsWith("vacuum.") || !this._switchable().has(id)) return;
      this._hass.callService("vacuum", state.state === "cleaning" ? "return_to_base" : "start", {entity_id:id});
    }
    // "All off" on Lights or Devices: the ones that are on and have an off, a service for each kind.
    _allOff(key) {
      if (!this._popups || !this._profile || !["lights", "devices"].includes(key)) return;
      const byService = new Map();
      for (const id of this._profile[key]) {
        const service = this._popups.OFF[id.split(".", 1)[0]];
        const state = this._state(id);
        if (!service || !available(state) || state.state === "off") continue;
        byService.set(service, [...(byService.get(service) || []), id]);
      }
      for (const [service, ids] of byService) { const [domain, name] = service.split("."); this._hass.callService(domain, name, {entity_id:ids}); }
    }
    // Press and hold a pop-up tile for the details (brightness, colour…); a finger that moves is scrolling, not holding.
    _pointer(event) {
      const type = event.type;
      if (type === "pointerdown") {
        clearTimeout(this._holdTimer);
        const hold = event.isPrimary && event.target.closest?.("[data-hold]");
        if (hold) {
          this._holdAt = [event.clientX, event.clientY];
          this._holdTimer = setTimeout(() => {
            this._holdTimer = 0; this._pressHeld = true;
            hold.classList.add("held"); setTimeout(() => hold.classList.remove("held"), 300);
            if (navigator.vibrate) navigator.vibrate(30);
            if (this._state(hold.dataset.hold)) this._moreInfo(hold.dataset.hold);
          }, 550);
        }
      } else if (type === "pointermove") {
        if (this._holdTimer && Math.hypot(event.clientX - this._holdAt[0], event.clientY - this._holdAt[1]) > 10) { clearTimeout(this._holdTimer); this._holdTimer = 0; }
      } else {
        clearTimeout(this._holdTimer); this._holdTimer = 0;
        if (type === "pointercancel") this._pressHeld = false;
      }
    }
    _finger(event) {
      clearTimeout(this._touchEnd);
      if (event.type === "touchstart") { this._touching = Boolean(event.target.closest?.(".drawer")); return; }
      if (event.touches?.length) return;   // another finger is still down
      // let a fling finish before the pop-up is drawn again
      this._touchEnd = setTimeout(() => { this._touching = false; if (this._drawerStale && this._open) this._renderDrawer(); }, 450);
    }
    // The few buttons the panels carry, each limited to one service on the kind of thing it was drawn for.
    _call({call:service, target, value, mode}) {
      const [domain, name] = String(service).split(".");
      const targets = String(target || "").split(",").filter((id) => id.split(".")[0] === domain && this._state(id));
      if (!targets.length) return;
      if (domain === "media_player" && ["media_play_pause", "media_next_track", "media_previous_track", "volume_up", "volume_down"].includes(name)) {
        this._hass.callService(domain, name, {entity_id:targets});
      } else if (service === "climate.set_temperature" && /^\d+(\.\d)?$/.test(value || "")) {
        const temperature = Math.min(35, Math.max(5, Number(value)));
        this._hass.callService(domain, name, {entity_id:targets, temperature});
      } else if (service === "climate.set_hvac_mode" && mode) {
        const supported = targets.filter((id) => list(this._state(id).attributes?.hvac_modes).includes(mode));
        if (supported.length) this._hass.callService(domain, name, {entity_id:supported, hvac_mode:mode});
      }
    }
    _quickAction(action) {
      const p = this._profile;
      if (!p) return;
      if (action === "lights" && p.lights.length) {
        this._hass.callService("light","turn_off",{entity_id:p.lights});
      } else if (action === "hush" || action === "guest_mode") {
        const id = p.sensors[action];
        if (id?.startsWith("switch.")) this._hass.callService("switch","toggle",{entity_id:id});
      } else if (action === "security" && p.alarm.length === 1) {
        this._moreInfo(p.alarm[0]);
      } else {
        this._setDrawer(action);
      }
    }
    _moreInfo(entityId) {
      this.dispatchEvent(new CustomEvent("hass-more-info", {bubbles:true, composed:true, detail:{entityId}}));
    }
    async _talk() {
      const hass = this._hass;
      // What a tap runs, if the house has chosen one (Sentient settings, or `talk_script:` on the card): a script,
      // button, automation or scene that wakes the voice assistant on this screen. Otherwise HA's own Assist box.
      const chosen = [this._config.talk_script, ...list(this._settings?.settings?.sentient_dashboard_talk)]
        .find((id) => typeof id === "string" && hass.states[id]);
      if (chosen) {
        const domain = chosen.split(".", 1)[0];
        const [service, data] = {
          script:["turn_on", {entity_id:chosen}], scene:["turn_on", {entity_id:chosen}],
          button:["press", {entity_id:chosen}], automation:["trigger", {entity_id:chosen, skip_condition:true}],
        }[domain] || [];
        if (service) { hass.callService(domain, service, data); return; }
      }
      try {
        if (!this._conversation) {
          const helpers = await window.loadCardHelpers();
          const button = await helpers.createCardElement({type:"button", name:"Assist", tap_action:{action:"assist", start_listening:true}});
          if (!this.isConnected) return;
          button.hass = hass;
          this._conversation = button;
          this._native.replaceChildren(button);
        }
        await this._conversation.updateComplete;
        const card = this._conversation.shadowRoot?.querySelector("ha-card");
        if (card) {
          card.dispatchEvent(new CustomEvent("action", {bubbles:true, composed:true, detail:{action:"tap"}}));
          return;
        }
      } catch { /* A satellite remains available when the native Assist button cannot load. */ }
      const speaker = this._profile?.speakers[0];
      if (speaker) this._moreInfo(speaker);
    }
  }

  customElements.define("sentient-dashboard-card", SentientDashboard);
  // Dedicated picker entry, using exactly the same house renderer and permissions.
  class SentientHouseCard extends SentientDashboard {
    static getStubConfig() { return {house_view:"exterior", house_height:640}; }
    setConfig(config) { super.setConfig({house_height:640, ...config, view:"house"}); }
  }
  customElements.define("sentient-house-card", SentientHouseCard);
  window.customCards = window.customCards || [];
  window.customCards.push({type:"sentient-house-card", name:"Sentient 3D House",
    description:"Exterior or interior 3D house view, with optional floor selection.", preview:false});
  window.customCards.push({type:"sentient-dashboard-card", name:"Sentient Dashboard",
    description:"A full-screen Command Centre populated from Sentient settings.", preview:false});
})();
