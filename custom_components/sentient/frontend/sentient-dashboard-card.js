/* Optional Sentient Dashboard. The card and its renderer are independent of other dashboards. */
(() => {
  if (customElements.get("sentient-dashboard-card")) return;

  const STAGE = {width:1280, height:768, x:640, y:360};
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
  const SENSOR_KEYS = ["mind", "health", "house", "likely_room", "last_spoken", "screen", "visitors", "hush", "guest_mode"];
  const PAGES = [
    ["home", "Core", "mdi:hexagon-multiple-outline"],
    ["climate", "Thermal", "mdi:thermometer-lines"],
    ["cameras", "Vision", "mdi:cctv"],
    ["weather", "Weather", "mdi:weather-partly-cloudy"],
    ["mind", "Mind", "mdi:head-snowflake-outline"],
  ];
  const RAILS = [
    [["perimeter","Perimeter"],["attention","Attention"],["stream","Sentient Stream"]],
    [["situation","Situation"],["vitals","Core Vitals"],["voices","Voice Nodes"]],
  ];
  const panel = (title, contents) => `<section class="pane"><h2>${esc(title)}</h2><div class="pane-body">${contents}</div></section>`;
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
    const roomSensors = pick("roomSensors", settings.inside_sensors, byDomain("sensor").filter((id) => area(id) && species(id) === "temperature")).slice(0, 12);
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
    const contacts = pick("contacts", [], [...list(settings.camera_security_entries), ...contactSensors]);
    const speakers = pick("speakers", [...list(settings.default_speaker), ...list(settings.speakers)], byDomain("assist_satellite"));
    const media = pick("media", [...list(settings.media_speakers), ...list(settings.speakers)], []);
    const sensors = {};
    for (const entity of Object.values(registry)) {
      if (entity.platform === "sentient" && SENSOR_KEYS.includes(entity.translation_key) && states[entity.entity_id]) {
        sensors[entity.translation_key] ||= entity.entity_id;
      }
    }
    // Echo timers are optional and are matched by integration metadata or their entity convention.
    const timers = byDomain("sensor").filter((id) => /(?:^|_)next_timer(?:_|$)/.test(id.slice(7)));
    const groups = {cameras, visionSensors, alarm, climate, roomSensors, weather, lights, kitchen, devices, contacts, speakers, media, timers};
    // The tiles that follow a room or a chosen list of devices: what they switch, and what they read.
    const custom = {};
    for (const tile of tiles) {
      if (tile.type === "area") {
        const room = tile.area.toLocaleLowerCase();
        const here = entities.filter((id) => area(id).toLocaleLowerCase() === room);
        custom[tile.id] = {
          controls:here.filter((id) => ROOM_DOMAINS.includes(id.split(".", 1)[0])),
          readings:here.filter((id) => id.startsWith("sensor.") && ["temperature", "humidity"].includes(species(id))),
        };
      } else if (tile.type === "entities") {
        custom[tile.id] = {controls:unique(tile.entities.filter((id) => states[id])), readings:[]};
      }
    }
    return {
      ...groups, custom, sensors, automaticGroups, drawerGroups, cameraLimit, persona:typeof settings.persona === "string" ? settings.persona : "Sentient",
      watched:unique([...Object.values(groups).flat(), ...Object.values(custom).flatMap((group) => [...group.controls, ...group.readings]), ...Object.values(sensors)]),
    };
  }

  const css = `
    :host{display:block;position:relative;height:max(320px,calc(100dvh - var(--header-height,56px)));overflow:hidden;background:#04070c;color:#dffaff;font:13px Roboto,system-ui,sans-serif;--cyan:#00fff7;--muted:#8cabb8;--amber:#ffbe55}
    :host([panel]){height:100dvh;--sat:var(--safe-area-inset-top, env(safe-area-inset-top, 0px));--sal:var(--safe-area-inset-left, env(safe-area-inset-left, 0px));--sar:var(--safe-area-inset-right, env(safe-area-inset-right, 0px));--sab:var(--safe-area-inset-bottom, env(safe-area-inset-bottom, 0px))}
    .safe{position:absolute;inset:0;visibility:hidden;pointer-events:none}
    :host([panel]) .safe{inset:var(--sat) var(--sar) var(--sab) var(--sal)}
    :host([panel]) .stage{left:calc(50% + (var(--sal) - var(--sar)) / 2);top:calc(50% + (var(--sat) - var(--sab)) / 2)}
    *{box-sizing:border-box}
    .stage{position:absolute;left:50%;top:50%;width:1280px;height:768px;transform:translate(-50%,-50%) scale(var(--scale,1));overflow:hidden;background:radial-gradient(ellipse at 50% 49%,#0a1a21 0%,#091019 51%,#05090f 100%)}
    .stars{position:absolute;inset:0;pointer-events:none}
    .cluster{position:absolute;left:0;top:0;width:1280px;height:768px;pointer-events:none}
    .cluster :is(.tile,.core){pointer-events:auto}
    canvas{position:absolute;pointer-events:none}
    .holo{left:190px;top:-20px;width:900px;height:760px;mix-blend-mode:screen}
    .wires{inset:0;width:100%;height:100%}
    .fallback{position:absolute;left:488px;top:208px;width:304px;height:304px;border-radius:50%;border:1px solid #00fff777;box-shadow:0 0 30px #00fff717;display:grid;place-items:center}
    .fallback::before{content:"";width:115px;height:115px;border-radius:50%;background:radial-gradient(circle at 45% 45%,#a6ffff,#12c4f6 22%,#004470 56%,transparent 73%);box-shadow:0 0 45px #008bb67a}
    .stage.has-holo .fallback{visibility:hidden}
    button{font:inherit;color:inherit;cursor:pointer}
    button:focus-visible,a:focus-visible{outline:2px solid var(--cyan);outline-offset:3px}
    .top{position:absolute;top:19px;left:24px;right:24px;display:flex;align-items:center;justify-content:space-between}
    .brand{display:flex;align-items:center;gap:12px;color:#c9faff;font-size:14px;font-weight:800;letter-spacing:.28em;text-transform:uppercase}
    .brand ha-icon{color:var(--cyan);filter:drop-shadow(0 0 7px #0ff9);--mdc-icon-size:28px}
    :host(:not([panel])) ha-menu-button{display:none}
    .top time{font-size:24px;letter-spacing:.09em;font-variant-numeric:tabular-nums}
    .navs{display:flex;gap:6px;margin-right:auto;margin-left:12px}
    .navs button,.dock button{display:flex;align-items:center;gap:6px;padding:8px 11px;background:#081521;border:1px solid #1a4451;border-radius:9px;font-weight:750;letter-spacing:.12em;text-transform:uppercase;font-size:10px}
    .navs button[aria-current=page],.dock button:hover{border-color:var(--cyan);color:var(--cyan)}
    .navs ha-icon,.dock ha-icon{color:var(--cyan);--mdc-icon-size:16px}
    .top .chips{display:flex;gap:6px;margin-right:14px}
    .top .chips span{border:1px solid #305462;color:var(--muted);padding:5px 9px;border-radius:16px;font-size:9px;text-transform:uppercase}
    .tile,.pane,.drawer{background:linear-gradient(145deg,#0d1724f7,#080e18fa);border:1px solid #00fff750;border-radius:19px;text-align:left}
    .tile{position:absolute;width:152px;height:106px;padding:11px;transform:translate(-50%,-50%);display:flex;flex-direction:column;gap:6px;align-items:stretch}
    .tile:hover,.tile[aria-expanded=true]{background-color:#0e2633;border-color:#26faffc0}
    .tile.held{border-color:#ffbe558f;box-shadow:0 0 17px #ffbe551f}
    .tile strong{display:flex;align-items:center;gap:8px;color:#d4eeff;text-transform:uppercase;letter-spacing:.19em;font-size:10px;white-space:nowrap}
    .tile ha-icon{color:var(--cyan);--mdc-icon-size:19px;filter:drop-shadow(0 0 5px #0ff8)}
    .tile.held ha-icon,.tile.held output{color:var(--amber)}
    .tile output{color:var(--cyan);display:block;font-size:17px;text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .tile small{font-size:9px;font-weight:650;text-transform:uppercase;color:var(--muted);letter-spacing:.075em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .bars{display:flex;gap:3px;margin-top:auto}
    .bars i{height:4px;width:13px;border-radius:4px;background:#12323b}
    .bars i.on{background:var(--cyan);box-shadow:0 0 7px #00fff78f}
    .bars i.alert{background:var(--amber);box-shadow:0 0 7px #ffbe557f}
    .core{position:absolute;left:640px;top:360px;transform:translate(-50%,-50%);width:155px;height:155px;border:0;border-radius:50%;background:none}
    .status{position:absolute;left:50%;top:525px;transform:translateX(-50%);text-align:center;text-transform:uppercase;pointer-events:none;white-space:nowrap}
    .status b{display:block;color:var(--cyan);font-size:16px;font-weight:800;letter-spacing:.36em;text-shadow:0 0 10px #00fff799}
    .status small{display:block;margin-top:5px;color:var(--muted);font-size:9px;font-weight:750;letter-spacing:.26em}
    .status small.countdown{color:var(--amber);transform:translateY(7px)}
    .rail{position:absolute;width:290px;top:68px;bottom:72px;display:flex;flex-direction:column;gap:10px}
    .left{left:20px}.right{right:20px}
    .pane{padding:14px;min-height:0;overflow:auto;scrollbar-width:thin;border-color:#00fff735}
    .rail .pane{flex:1}
    .pane h2,.drawer h2{margin:0 0 10px;color:#d7fcff;letter-spacing:.18em;font-size:11px;text-transform:uppercase;display:flex;align-items:center;gap:8px}
    .pane h2::after{content:"";height:1px;flex:1;background:linear-gradient(90deg,#00fff74f,transparent)}
    .pane p{line-height:1.55;color:var(--muted);margin:5px 0 8px;overflow-wrap:anywhere}
    .rows{display:grid;gap:4px}
    .reading{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid #23404e;font-size:11px;min-width:0}
    button.reading{width:100%;background:none;border:0;border-bottom:1px solid #23404e;text-align:left}
    .reading span{min-width:0;overflow:hidden;text-overflow:ellipsis}
    .reading b{color:var(--cyan);font-size:10px;white-space:nowrap}
    .reading.alert b{color:var(--amber)}
    .dock{position:absolute;z-index:2;bottom:14px;left:50%;transform:translateX(-50%);display:flex;gap:7px;padding:7px;border:1px solid #255462;border-radius:22px;background:#08141ff7;white-space:nowrap}
    .dock button[hidden]{display:none}
    .deep-page{position:absolute;inset:68px 20px 74px;overflow:auto;scrollbar-width:thin}
    .deep-page .page-layout{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;min-height:100%}
    .deep-page .full{grid-column:1/-1}
    .deep-page .big-reading{font-size:56px;font-variant-numeric:tabular-nums;line-height:1;margin:20px 0 10px;color:var(--cyan)}
    .deep-page .forecast{display:grid;grid-template-columns:repeat(7,1fr);gap:8px}
    .deep-page .forecast .reading{display:grid;gap:8px}
    .stage.deeper :is(.rail,.tiles,.core,.status,.holo,.wires,.fallback){visibility:hidden;pointer-events:none}
    .stage.vision-page .deep-page{left:654px}
    .drawer{z-index:3;position:absolute;left:50%;top:76px;bottom:74px;transform:translateX(-50%);width:610px;padding:20px;box-shadow:0 0 0 100vmax #02060b9c;overflow:hidden}
    [hidden]{display:none!important}
    .drawer header{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px}
    .drawer h2{font-size:14px}
    .drawer-actions{display:flex;gap:7px}
    .drawer button,.native-action{padding:7px 10px;border:1px solid #255462;border-radius:8px;background:#0d202b}
    .drawer :is(.details,sentient-dashboard-groups){max-height:calc(100% - 64px);overflow:auto}
    sentient-dashboard-groups{display:block}
    .entity-group + .entity-group{margin-top:15px}
    .entity-group h3{color:var(--cyan);font-size:11px;font-weight:750;letter-spacing:.14em;text-transform:uppercase;margin:4px 0 7px}
    .details,.camera-deck{max-height:calc(100% - 64px);overflow:auto}
    .detail-row{width:100%;display:flex;justify-content:space-between;gap:15px;align-items:center;text-align:left;margin:4px 0;min-height:42px}
    .detail-row span:last-child{color:#9edbe1}
    .camera-deck{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .camera-frame{min-width:0;color:var(--muted);font-size:11px}
    .camera-frame button{display:block;margin-top:4px;width:100%;text-align:left}
    .camera-frame>img,.camera-frame>.camera-holder{display:block;width:100%;aspect-ratio:16/10;overflow:hidden;background:#020509;border-radius:8px}
    .camera-frame img{object-fit:cover}
    .camera-deck.parked,.native-actions{position:absolute;left:0;top:0;width:560px;opacity:0;pointer-events:none;z-index:-1}
    .camera-deck.parked{transform:translateX(-150%)}
    .camera-deck.visible{position:absolute;z-index:4;left:354px;right:354px;top:151px;max-height:509px;padding-bottom:10px}
    .camera-deck.page-feeds{left:20px;right:auto;top:68px;width:612px;max-height:605px}
    /* portrait screens (a tablet or fridge screen stood upright): the orb on top, the two rails side by side below */
    .stage.portrait{width:768px;height:1280px}
    .stage.portrait .cluster{left:-256px;top:48px}  /* moved, not transformed: a transform would cut the hologram off from the blend behind it */
    .stage.portrait .rail{top:auto;bottom:80px;height:400px;width:calc(50% - 26px)}
    .stage.portrait .top .chips{display:none}
    .stage.portrait .navs{margin-left:8px}
    .stage.portrait .navs button{padding:8px 9px}
    .stage.portrait .camera-deck.visible{left:40px;right:40px}
    .stage.portrait .camera-deck.page-feeds{left:20px;right:auto;width:728px;max-height:560px}
    .stage.portrait.vision-page .deep-page{left:20px;top:640px}
    .config-status{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);color:#b6d7e5;text-align:center}
    .stage.inactive :is(canvas,.fallback,.rail,.dock,.navs,.chips,.deep-page){visibility:hidden}
  `;

  class SentientDashboard extends HTMLElement {
    _config = {};
    _settings = null;
    _streams = new Map();
    _tileElements = new Map();
    _activationBursts = [];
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
      this._config = config || {};
      if (this.isConnected && this._hass) this._loadSettings();
    }
    set panel(panel) {
      if (panel) this.setAttribute("panel", "");
    }
    getCardSize() { return 12; }
    // The house's language: sentient-i18n.js swaps this card's words, as it does on the sidebar page and the hub card.
    _language(hass) {
      if (!this.shadowRoot) return;
      if (this._i18nUpdate) { this._i18nUpdate(hass); return; }
      const language = String((hass && ((hass.locale && hass.locale.language) || hass.language)) || "en");
      if (this._i18nLoading || /^en(-|$)/i.test(language)) return;
      this._i18nLoading = import("/sentient_frontend/sentient-i18n.js").then((m) => {
        this._i18nUpdate = m.attach(this.shadowRoot, this._hass || hass);
      }, () => { this._i18nLoading = null; });
    }
    set hass(hass) {
      const previous = this._hass;
      this._hass = hass;
      if (!this.isConnected) return;
      this._language(hass);
      if (!this._settings && !this._settingsLoading) this._loadSettings();
      this._menu.hass = hass;
      if (this._conversation) this._conversation.hass = hass;
      for (const [id, stream] of this._streams) {
        if (stream.card) stream.card.hass = hass;
        else if (previous?.states[id] !== hass.states[id]) this._setCameraPicture(id, stream);
      }
      if (!this._profile) return;
      if (previous && previous.states !== hass.states) this._captureActivations(previous.states, hass.states);
      if (!previous || previous.entities !== hass.entities || previous.devices !== hass.devices || previous.areas !== hass.areas) {
        this._bind();
      } else if (this._profile.watched.some((id) => previous.states[id] !== hass.states[id])) {
        this._stateDirty = true;
      }
    }

    connectedCallback() {
      if (!this.shadowRoot) this._build();
      this._resize = new ResizeObserver(() => this._fit());
      this._resize.observe(this);
      document.addEventListener("visibilitychange", this._visibility);
      window.addEventListener("sentient-dashboard-holo-ready", this._holoReady);
      window.addEventListener("hashchange", this._readPage);
      this._readPage();
      this._fit();
      if (this._hass) { this._language(this._hass); this._loadSettings(); }
    }
    disconnectedCallback() {
      this._resize?.disconnect();
      document.removeEventListener("visibilitychange", this._visibility);
      window.removeEventListener("sentient-dashboard-holo-ready", this._holoReady);
      window.removeEventListener("hashchange", this._readPage);
      this._loadCycle++;
      this._settingsLoading = false;
      this._cameraCycle++;
      this._unsubscribe?.();
      this._unsubscribe = null;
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
      this._streams.clear();
      this._cameraDeck?.replaceChildren();
      this._native?.replaceChildren();
      this._conversation = null;
      this._stopForecast();
      this._setDrawer("");
      this._stage?.classList.remove("has-holo");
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
      root.innerHTML = `<style>${css}</style><div class="safe" aria-hidden="true"></div><div class="stage inactive">
        <div class="stars"></div>
        <div class="cluster"><div class="fallback" aria-hidden="true"></div>
        <canvas class="holo" aria-hidden="true"></canvas><canvas class="wires" width="1280" height="768" aria-hidden="true"></canvas>
        <div class="tiles"></div>
        <button class="core" type="button" data-talk aria-label="Tap to talk to Sentient"></button>
        <div class="status"><b>Standby</b><small>Tap to talk</small></div></div>
        <div class="top"><div class="brand"><ha-menu-button></ha-menu-button><ha-icon icon="mdi:hexagon-multiple-outline" aria-hidden="true"></ha-icon></div>
          <nav class="navs" aria-label="Dashboard views">${PAGES.map(([id,label,icon]) => `<button type="button" data-page="${id}"><ha-icon icon="${icon}"></ha-icon>${label}</button>`).join("")}</nav>
          <div class="chips"></div><time></time></div>
        ${RAILS.map((items,i) => `<aside class="rail ${i===0?"left":"right"}">${items.map(([id,label]) => panel(label,`<div data-rail="${id}"></div>`)).join("")}</aside>`).join("")}
        <section class="deep-page" hidden></section>
        <footer class="dock" aria-label="Quick controls">
          <button type="button" data-action="lights"><ha-icon icon="mdi:lightbulb-group-off-outline"></ha-icon>Lights off</button>
          <button type="button" data-action="devices"><ha-icon icon="mdi:power-plug-outline"></ha-icon>Devices</button>
          <button type="button" data-action="hush" hidden><ha-icon icon="mdi:volume-off"></ha-icon>Hush</button>
          <button type="button" data-action="guest_mode" hidden><ha-icon icon="mdi:account-group-outline"></ha-icon>Guest</button>
          <button type="button" data-action="security"><ha-icon icon="mdi:shield-key-outline"></ha-icon>Alarm</button>
          <button type="button" data-talk><ha-icon icon="mdi:microphone-outline"></ha-icon>Talk</button>
          <button type="button" data-edit-tiles hidden aria-label="Edit tiles" title="Edit tiles"><ha-icon icon="mdi:tune-variant"></ha-icon></button>
        </footer>
        <section class="drawer" hidden aria-label="Device details"><header><h2></h2><div class="drawer-actions">
          <button data-edit-groups type="button" hidden>Edit groups</button><button data-close type="button">Close</button>
        </div></header><div class="details"></div></section>
        <div class="camera-deck parked" aria-hidden="true" inert></div><div class="native-actions" aria-hidden="true"></div>
        <div class="config-status" role="status">Connecting to Sentient…</div>
      </div>`;
      this._stage = root.querySelector(".stage");
      this._cameraDeck = root.querySelector(".camera-deck");
      this._native = root.querySelector(".native-actions");
      this._canvas = root.querySelector(".holo");
      this._wires = root.querySelector(".wires").getContext("2d");
      this._drawer = root.querySelector(".drawer");
      this._dock = root.querySelector(".dock");
      this._summary = root.querySelector(".status");
      this._time = root.querySelector("time");
      this._status = root.querySelector(".config-status");
      this._rails = new Map([...root.querySelectorAll("[data-rail]")].map(el => [el.dataset.rail,el]));
      this._pageElement = root.querySelector(".deep-page");
      this._nav = root.querySelector(".navs");
      this._chips = root.querySelector(".chips");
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
      root.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (this._groupEditor) this._closeGroupEditor();
        else this._setDrawer("");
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
        const y = STAGE.y + 262 * Math.sin(angle);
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
      const [w, h] = portrait ? [STAGE.height, STAGE.width] : [STAGE.width, STAGE.height];
      this._stage.style.setProperty("--scale", Math.min(width/w, height/h));
    }
    async _loadSettings() {
      const cycle = ++this._loadCycle;
      this._settingsLoading = true;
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
      this._stage.classList.toggle("inactive", !result?.enabled);
      this._status.hidden = Boolean(result?.enabled);
      this._stage.querySelector(".tiles").hidden = !result?.enabled;
      this._coreButton.hidden = !result?.enabled;
      this._summary.hidden = !result?.enabled;
      if (!result?.enabled) {
        this._profile = null;
        this._stop();
        this._status.textContent = result ? "Enable Sentient Dashboard in Sentient settings." : "Sentient Dashboard settings are unavailable.";
      } else {
        this._bind();
        this._loadHolo();
        this._start();
      }
      if (!this._unsubscribe && !this._subscribing && this._hass.connection?.subscribeEvents) {
        this._subscribing = true;
        this._hass.connection.subscribeEvents(() => this._loadSettings(), "sentient_dashboard_settings_changed")
          .then((unsubscribe) => {
            if (this.isConnected) this._unsubscribe = unsubscribe;
            else unsubscribe();
          }).catch(() => {}).finally(() => { this._subscribing = false; });
      }
    }
    // Draw the tiles this house has chosen, but only start again when the list has changed.
    _applyTiles() {
      const tiles = resolveTiles(this._config, this._settings?.settings);
      if (JSON.stringify(tiles) !== this._tileSignature) {
        this._mountTiles(tiles);
        this._rays = null;
        this._signatures = null;
        this._lightsInitialised = false;
        if (this._open && this._open !== "@tiles" && !this._tileMeta.has(this._open) && !BUILTIN_TILES[this._open]) this._setDrawer("");
      }
      return tiles;
    }
    _bind() {
      this._profile = bindings(this._hass, this._settings.settings || {}, this._config.entities || {}, this._applyTiles());
      this._dock.querySelector("[data-edit-tiles]").hidden = !this._mayEditTiles();
      this._updateState(false);
      this._syncCameras();
      this._setDrawer(this._open || "");
      this._syncForecast();
    }
    async _loadHolo() {
      if (!this._profile || this._holo || this._holoLoading || !this.isConnected) return;
      const cycle = (this._holoCycle || 0) + 1;
      this._holoCycle = cycle;
      this._holoLoading = true;
      try {
        if (!window.SentientDashboardHolo && !this._config.preview_settings) {
          await import("/sentient_frontend/sentient-dashboard-holo.js");
        }
        const api = window.SentientDashboardHolo;
        if (!api) return;
        const library = await api.load();
        if (!this.isConnected || cycle !== this._holoCycle) return;
        // A renderer disposed after losing its context cannot reuse its canvas.
        const canvas = document.createElement("canvas");
        canvas.className = "holo";
        canvas.setAttribute("aria-hidden", "true");
        this._canvas.replaceWith(canvas);
        this._canvas = canvas;
        this._holo = api.create(library, canvas, CANVAS.width, CANVAS.height);
        this._stage.classList.add("has-holo");
        this._rays = null;
        this._lightsInitialised = false;
      } catch {
        this._retryAt = performance.now() + 5000 * ++this._retries;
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
          this._holo.render({mode:this._mode, boot:1, activity:this._timerActive, heldSynapses:this._held});
        } catch {
          this._holo.dispose();
          this._holo = null;
          this._stage.classList.remove("has-holo");
          this._retryAt = time + 5000 * ++this._retries;
          this._rays = null;
        }
      }
      if (this._page === "home") this._drawWires(time);
    };
    _state(id) { return this._hass.states?.[id]; }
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

    _readPage = () => {
      const page = location.hash.slice(1);
      this._page = PAGES.some(([key]) => key === page) ? page : "home";
      this._stage.classList.toggle("deeper", this._page !== "home");
      this._stage.classList.toggle("vision-page", this._page === "cameras");
      for (const button of this._nav.querySelectorAll("button")) {
        if (button.dataset.page === this._page) button.setAttribute("aria-current", "page");
        else button.removeAttribute("aria-current");
      }
      this._setDrawer("");
      this._renderPage();
      this._syncForecast();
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
    _renderRails() {
      const p = this._profile;
      const issues = this._sensor("health")?.attributes?.issues || [];
      const ai = this._sensor("mind")?.attributes?.ai || {};
      const house = this._sensor("house");
      const room = this._sensor("likely_room");
      const spoken = this._sensor("last_spoken")?.attributes || {};
      const visitors = this._sensor("visitors")?.attributes?.recent || [];
      const alarms = p.alarm.filter((id) => ["triggered","pending"].includes(this._state(id)?.state));
      const open = p.contacts.filter((id) => this._state(id)?.state === "on");
      const recent = [
        ...list(spoken.log).filter((item) => item?.said).map((item) => ({...item, label:"Spoke", text:item.said})),
        ...list(spoken.noticed).filter((item) => item?.message).map((item) => ({...item, label:"Noticed", text:item.message})),
        ...list(visitors).filter((item) => item?.description).map((item) => ({...item, label:"Vision", text:item.description})),
      ].sort((a,b) => Date.parse(b.time) - Date.parse(a.time)).slice(0,5);
      const issueText = (item) => typeof item === "string" ? item : item?.text || item?.name || item?.issue || "Check house health";
      const rails = {
        perimeter:p.contacts.map((id) => {
          const state = this._state(id);
          return this._row(this._name(id), !available(state) ? "Offline" : state.state === "on" ? "Open" : "Closed", id, state?.state === "on");
        }).join(""),
        attention:[
          ...alarms.map((id) => this._row(this._name(id), "Alarm", id, true)),
          ...open.map((id) => this._row(this._name(id), "Open", id, true)),
          ...list(issues).slice(0,4).map((item) => this._row(issueText(item), "Check", undefined, true)),
        ].join(""),
        stream:recent.map((item) => this._row(item.text, item.label)).join(""),
        situation:[
          ...(available(house) ? [this._row("House",house.state)] : []),
          ...(available(room) ? [this._row("Likely room",room.state)] : []),
          ...p.alarm.map((id) => this._row(this._name(id),this._state(id)?.state || dash,id)),
        ].join(""),
        vitals:[
          this._row("AI jobs today",ai.today ?? dash),
          this._row("House health",issues.length ? `${issues.length} to check` : "Clear"),
          this._row("Cameras online",p.cameras.filter((id)=>available(this._state(id))).length),
        ].join(""),
        voices:this._entityRows(p.speakers),
      };
      const empty = {
        perimeter:"No contact sensors selected.", attention:"Nothing needs attention.",
        stream:"No recent Sentient activity.", situation:"No house status yet.", voices:"No Assist satellites selected.",
      };
      for (const [key, html] of Object.entries(rails)) this._replace(this._rails.get(key), html || `<p>${empty[key] || ""}</p>`);
      this._replace(this._chips, [
        open.length ? `${open.length} open` : "Perimeter clear",
        available(house) ? house.state : "House",
        ai.failing ? "AI degraded" : "Sentient online",
      ].map((value) => `<span>${esc(value)}</span>`).join(""));
      for (const action of ["hush","guest_mode"]) {
        const button = this.shadowRoot.querySelector(`[data-action="${action}"]`);
        const state = this._sensor(action);
        button.hidden = !state?.entity_id?.startsWith("switch.");
        button.setAttribute("aria-pressed", String(state?.state === "on"));
      }
      this.shadowRoot.querySelector('[data-action="lights"]').disabled = !p.lights.length;
    }
    _renderPage() {
      const p = this._profile, page = this._page;
      this._pageElement.hidden = !p || page === "home";
      if (!p || page === "home") return;
      const rows = (ids, empty) => this._entityRows(ids) || `<p>${empty}</p>`;
      let html;
      if (page === "climate") {
        const thermostat = p.climate.length === 1 ? this._first(p.climate) : null;
        html = panel("Thermal Core", thermostat
          ? `<div class="big-reading">${esc(fmt(thermostat.attributes?.current_temperature))}°</div><p>${esc(this._name(thermostat.entity_id))}</p>`
          : `<p>${p.climate.length ? "Select a thermostat below." : "No thermostats selected."}</p>`) +
          panel("Thermostats", rows(p.climate,"No thermostats selected.")) +
          panel("Room Readings", rows(p.roomSensors,"No room temperature sensors selected."));
      } else if (page === "cameras") {
        const visitors = list(this._sensor("visitors")?.attributes?.recent).slice(0,8);
        html = panel("Vision Intel", rows(p.cameras,"No cameras available.")) +
          panel("Person Detection", rows(p.visionSensors,"No detector entities selected.")) +
          panel("Recent Visits", visitors.map((item) => this._row(item.description || item.kind || "Visit",item.parcel ? "Parcel" : "Visitor")).join("") || "<p>No recent visits.</p>");
      } else if (page === "weather") {
        const weather = this._first(p.weather);
        const forecast = (this._forecast || []).slice(0,7).map((day) => {
          const date = new Date(day.datetime);
          return this._row(Number.isFinite(date.getTime()) ? date.toLocaleDateString(undefined,{weekday:"short"}) : dash,
            `${fmt(day.temperature,0)}° · ${day.condition || dash}`);
        }).join("");
        html = panel("Current Conditions", weather
          ? `<div class="big-reading">${esc(fmt(weather.attributes?.temperature))}°</div><p>${esc(weather.state.replaceAll("_"," "))}</p>`
          : "<p>No weather entity selected.</p>") +
          panel("7-day Outlook", forecast ? `<div class="forecast">${forecast}</div>` : "<p>Daily forecast unavailable.</p>");
      } else {
        const mind = this._sensor("mind")?.attributes || {};
        const ai = mind.ai || {}, reliability = mind.reliability || {}, test = mind.self_test || {};
        const thoughts = list(mind.thoughts).slice(0,10).map((item) => `<p>${esc(item)}</p>`).join("");
        const lessons = list(mind.lessons).slice(0,10).map((item) => `<p>${esc(item?.text || item)}</p>`).join("");
        html = panel("System Self-check", [
          this._row("AI jobs today",ai.today ?? dash),this._row("AI status", ai.failing ? "Needs attention" : "Available"),
          this._row("Self-test",Number.isFinite(test.total) ? `${test.right}/${test.total}` : dash),
        ].join("")) + panel("Reasoning Quality", this._row("Reliability",Number.isFinite(reliability.clean_rate) ? Math.round(reliability.clean_rate*100)+"%" : dash)) +
          panel("Current Thoughts", thoughts || "<p>No recent thoughts.</p>") +
          panel("Lessons Learned", lessons || "<p>No recent lessons.</p>");
      }
      this._replace(this._pageElement, `<div class="page-layout">${html}</div>`);
    }
    _stopForecast() {
      this._forecastCycle = (this._forecastCycle || 0) + 1;
      this._forecastUnsubscribe?.();
      this._forecastUnsubscribe = null;
      this._forecastFor = null;
      this._forecast = null;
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
      connection.subscribeMessage((message) => {
        if (cycle !== this._forecastCycle || !this.isConnected) return;
        this._forecast = list(message.forecast).slice(0,7);
        this._renderPage();
      }, {type:"weather/subscribe_forecast", entity_id:entity, forecast_type:"daily"})
        .then((unsubscribe) => {
          if (cycle === this._forecastCycle && this.isConnected) this._forecastUnsubscribe = unsubscribe;
          else unsubscribe();
        }).catch(() => {});
    }

    _updateClock() {
      const now = Date.now();
      this._time.textContent = new Date(now).toLocaleTimeString(this._hass.locale?.language, {hour:"2-digit", minute:"2-digit"});
      const next = this._profile.timers.map((id) => ({id, time:Date.parse(this._state(id)?.state)}))
        .filter((timer) => timer.time > now && timer.time - now <= 21600000).sort((a,b) => a.time - b.time)[0];
      this._timerActive = Boolean(next);
      const badge = this._summary.querySelector("small");
      badge.classList.toggle("countdown", this._timerActive);
      if (next) {
        const seconds = Math.max(0, Math.ceil((next.time-now)/1000));
        const name = this._name(next.id).replace(/\s+next[ _]timer.*$/i, "");
        badge.textContent = `${name} ${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,"0")}`;
      } else {
        badge.textContent = this._speaker ? this._name(this._speaker) : "Tap to talk";
      }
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
      const weather = this._first(p.weather);
      const mind = this._state(p.sensors.mind);
      const health = this._state(p.sensors.health);
      const issues = health?.attributes?.issues?.length || 0;
      const ai = mind?.attributes?.ai;
      const activeSpeakers = states(p.speakers).filter((state) => ["listening","processing","responding"].includes(state?.state));
      const speaker = activeSpeakers[0];
      this._speaker = speaker?.entity_id;
      this._mode = ({listening:"listen", processing:"think", responding:"speak"})[speaker?.state] || (ai?.failing ? "warn" : "");
      this._summary.querySelector("b").textContent = ({listen:"Listening",think:"Thinking",speak:"Replying",warn:"Attention"})[this._mode] || "Standby";
      const kitchen = this._first(p.kitchen);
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
        security:[alert ? "Alert" : alarm?.state?.replaceAll("_"," ") || (p.contacts.length ? "Perimeter" : dash), p.contacts.length ? (activeContacts ? `${activeContacts} open` : "All closed") : "No contacts", activeContacts > 0 || alert, p.contacts, true],
        cameras:[detected ? "Person" : (p.cameras.length ? `${cameraCount}/${p.cameras.length} live` : dash), detected ? `${detected} active detector${detected === 1 ? "" : "s"}` : "Camera feeds", detected > 0, p.cameras],
        climate:[climate ? fmt(climate.attributes?.current_temperature) + "°" : (p.climate.length > 1 ? `${p.climate.length} thermostats` : dash), climate ? `Set ${fmt(climate.attributes?.temperature)}° · ${heatLabel || climate.state}` : (heatLabel || (p.climate.length ? "Thermostats" : "No thermostat")), thermal.length > 0, p.climate],
        kitchen:[boiling ? "Heating" : kitchen ? (on(p.kitchen) || 0) + " on" : dash, kitchen ? this._name(kitchen.entity_id) : "No devices", boiling, p.kitchen],
        weather:[weather ? fmt(weather.attributes?.temperature) + "°" : dash, weather?.state?.replaceAll("_"," ") || "No weather source", false, []],
        devices:[p.devices.length ? `${activeDevices}/${p.devices.length}` : dash, "Devices on", false, p.devices],
        lights:[p.lights.length ? `${on(p.lights)}/${p.lights.length}` : dash, "Lights on", false, p.lights],
        ai:[ai?.today !== undefined ? `${ai.today} jobs` : available(mind) ? mind.state : dash, issues ? `${issues} health issues` : health ? "All healthy" : "Sentient status", activeSpeakers.length > 0, p.speakers],
      };
      for (const tile of this._tileMeta.values()) {
        const group = p.custom?.[tile.id];
        if (!group) continue;
        const active = group.controls.filter((id) => isPowered(this._state(id), id)).length;
        const reading = group.readings.map((id) => this._state(id)).find(available);
        const count = group.controls.length;
        info[tile.id] = [
          count ? `${active} on` : dash,
          reading ? `${fmt(reading.state)}${reading.attributes?.unit_of_measurement || ""}` : count ? `${count} device${count === 1 ? "" : "s"}` : "No devices",
          false, group.controls, false,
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
    _drawWires(time) {
      const ctx = this._wires;
      if (!ctx) return;
      ctx.clearRect(0, 0, STAGE.width, STAGE.height);
      if (this._open) return;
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
    _setDrawer(key) {
      if (this._open !== key) {
        this._closeGroupEditor();
        this._closeTileEditor();
      }
      this._open = key;
      if (!this._drawer) return;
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
    _renderDrawer() {
      const key = this._open;
      const p = this._profile;
      if (!key || !p) return;
      if (key === "@tiles") {
        this._drawer.querySelector("[data-edit-groups]").hidden = true;
        this._drawer.querySelector("h2").textContent = "Edit tiles";
        this._editTiles();
        return;
      }
      const grouped = key === "lights" || key === "devices";
      this._drawer.querySelector("[data-edit-groups]").hidden = !grouped || !this._mayEditGroups(key) || Boolean(this._groupEditor);
      this._drawer.querySelector("h2").textContent = this._tileMeta.get(key)?.title || BUILTIN_TILES[key]?.[0] || "";
      const ids = {
        security:[...p.alarm, ...p.contacts], climate:[...p.climate, ...p.roomSensors],
        weather:p.weather, lights:p.lights, kitchen:p.kitchen, devices:p.devices,
        ai:[...Object.values(p.sensors), ...p.speakers, ...p.media],
      }[key] || (p.custom?.[key] ? [...p.custom[key].controls, ...p.custom[key].readings] : []);
      const details = this._drawer.querySelector(".details");
      if (this._groupEditor) return;
      const rows = grouped
        ? p.drawerGroups[key].filter((group) => group.entities.length).map((group) =>
          `<section class="entity-group"><h3>${esc(group.title)}</h3>${this._entityRows(group.entities)}</section>`).join("")
        : ids.map((id) => {
          const state = this._state(id);
          const unit = state?.attributes?.unit_of_measurement || "";
          return `<button type="button" class="detail-row" data-entity="${esc(id)}"><span>${esc(this._name(id))}</span><span>${esc(available(state) ? state.state.replaceAll("_"," ") + (unit ? " " + unit : "") : dash)}</span></button>`;
        }).join("");
      const html = rows || (key === "cameras" && p.cameras.length ? "" : "<p>No devices selected for this view.</p>");
      if (this._drawerHTML !== html) {
        details.innerHTML = html;
        this._drawerHTML = html;
      }
    }
    // Only an administrator can change the tiles, and not when the card's own `tiles:` setting decides them.
    _mayEditTiles() {
      return Boolean(this._hass?.user?.is_admin && this._settings?.tiles_revision) && !Array.isArray(this._config.tiles);
    }
    async _editTiles() {
      if (!this._mayEditTiles() || this._tileEditor || this._tileEditorLoading) return;
      this._tileEditorLoading = true;
      try {
        await import("/sentient_frontend/sentient-dashboard-tiles.js");
        if (!this.isConnected || this._open !== "@tiles" || !this._mayEditTiles() || this._tileEditor) return;
        const revision = this._settings.tiles_revision;
        const editor = document.createElement("sentient-dashboard-tiles");
        editor.config = {
          tiles:[...this._tileMeta.values()].map(({id, type, title, icon, area, entities}) => ({id, type, title, icon, area, entities})),
          builtin:Object.fromEntries(Object.entries(BUILTIN_TILES).map(([id, [title, icon]]) => [id, {title, icon}])),
          areas:Object.values(this._hass.areas || {}).map((room) => room.name).filter(Boolean).sort((a, b) => a.localeCompare(b)),
          candidates:Object.keys(this._hass.states).map((id) => ({id, name:this._name(id)})).sort((a, b) => a.name.localeCompare(b.name)),
          max:MAX_TILES,
          restoreAvailable:Array.isArray(this._settings.settings?.dashboard_tiles),
          save:(tiles) => this._hass.callWS({type:"sentient/dashboard/save_tiles", revision, tiles}),
          cancel:() => this._setDrawer(""),
          saved:() => {
            this._setDrawer("");
            this._loadSettings();
          },
        };
        this._tileEditor = editor;
        this._drawer.querySelector(".details").hidden = true;
        this._drawer.append(editor);
        this._translateEditor(editor);
      } catch {
        if (this.isConnected && this._open === "@tiles") this._drawer.querySelector(".details").textContent = "Could not open the tile editor.";
      } finally {
        this._tileEditorLoading = false;
      }
    }
    _closeTileEditor() {
      if (!this._tileEditor) return;
      this._tileEditor.remove();
      this._tileEditor = null;
      this._drawer.querySelector(".details").hidden = false;
    }
    _mayEditGroups(section) {
      return Boolean(this._hass.user?.is_admin && this._settings?.group_revisions?.[section])
        && !Object.hasOwn(this._config.entities || {}, section);
    }
    async _editGroups() {
      const section = this._open;
      if (!this._mayEditGroups(section) || this._groupEditor) return;
      const button = this._drawer.querySelector("[data-edit-groups]");
      button.disabled = true;
      try {
        await import("/sentient_frontend/sentient-dashboard-groups.js");
        if (!this.isConnected || this._open !== section || !this._mayEditGroups(section)) return;
        const selected = this._settings.settings?.dashboard_groups?.[section];
        const revision = this._settings.group_revisions[section];
        const candidates = Object.values(this._hass.states)
          .filter((state) => groupDomain[section].includes(state.entity_id.split(".")[0]))
          .map((state) => ({id:state.entity_id, name:this._name(state.entity_id)}))
          .sort((a,b) => a.name.localeCompare(b.name));
        const editor = document.createElement("sentient-dashboard-groups");
        editor.config = {
          groups:selected ?? this._profile.automaticGroups[section],
          restoreAvailable:Array.isArray(selected),
          candidates,
          save:(groups) => this._hass.callWS({type:"sentient/dashboard/save_groups",section,revision,groups}),
          cancel:() => this._closeGroupEditor(true),
          saved:() => {
            this._closeGroupEditor(true);
            this._loadSettings();
          },
        };
        this._groupEditor = editor;
        this._drawer.querySelector(".details").hidden = true;
        this._drawer.append(editor);
        this._translateEditor(editor);
        button.hidden = true;
      } catch {
        if (this.isConnected && this._open === section) button.textContent = "Retry group editor";
      } finally {
        button.disabled = false;
      }
    }
    // The group editor has its own shadow root, which the card's translator can't see into: give it one of its own.
    _translateEditor(editor) {
      if (!this._i18nUpdate || !editor.shadowRoot) return;  // English, or translations not loaded
      import("/sentient_frontend/sentient-i18n.js").then((m) => {
        if (editor.isConnected) m.attach(editor.shadowRoot, this._hass);
      }, () => {});
    }
    _closeGroupEditor(focus = false) {
      if (!this._groupEditor) return;
      this._groupEditor.remove();
      this._groupEditor = null;
      this._drawer.querySelector(".details").hidden = false;
      this._renderDrawer();
      if (focus) this._drawer.querySelector("[data-edit-groups]").focus();
    }
    _click(event) {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-talk")) this._talk();
      else if (button.hasAttribute("data-close")) this._setDrawer("");
      else if (button.hasAttribute("data-edit-groups")) this._editGroups();
      else if (button.hasAttribute("data-edit-tiles")) this._setDrawer(this._open === "@tiles" ? "" : "@tiles");
      else if (button.dataset.page) location.hash = button.dataset.page === "home" ? "" : button.dataset.page;
      else if (button.dataset.action) this._quickAction(button.dataset.action);
      else if (button.dataset.group) this._setDrawer(button.dataset.group === this._open ? "" : button.dataset.group);
      else if (button.dataset.entity && this._state(button.dataset.entity)) this._moreInfo(button.dataset.entity);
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
      const script = this._config.talk_script;
      if (typeof script === "string" && script.startsWith("script.") && hass.states[script]) {
        hass.callService("script", "turn_on", {entity_id:script});
        return;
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
  window.customCards = window.customCards || [];
  window.customCards.push({type:"sentient-dashboard-card", name:"Sentient Dashboard",
    description:"A full-screen Command Centre populated from Sentient settings.", preview:false});
})();
