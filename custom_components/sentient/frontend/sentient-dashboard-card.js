/* Optional Sentient Dashboard. The card and its renderer are independent of other dashboards. */
(() => {
  if (customElements.get("sentient-dashboard-card")) return;

  const STAGE = {width:1280, height:768, x:640, y:360};
  const CANVAS = {width:900, height:760, left:190, top:-20};
  const TILES = [
    ["security", "Security", "mdi:shield-home-outline", -90, 8],
    ["cameras", "Vision", "mdi:cctv", -45, 5],
    ["climate", "Climate", "mdi:home-thermometer-outline", 0, 3],
    ["kitchen", "Kitchen", "mdi:chef-hat", 45, 1],
    ["weather", "Outside", "mdi:weather-partly-cloudy", 90, 0],
    ["devices", "Devices", "mdi:power-plug-outline", 135, 2],
    ["lights", "Lights", "mdi:lightbulb-group-outline", 180, 4],
    ["ai", "Sentient", "mdi:head-snowflake-outline", 225, 6],
  ];
  const SENSOR_KEYS = ["mind", "health", "house", "likely_room", "last_spoken", "screen", "visitors"];
  const dash = "—";
  const unavailable = new Set(["unknown", "unavailable"]);
  const unique = (values) => [...new Set(values)];
  const list = (value) => Array.isArray(value) ? value : typeof value === "string" ? [value] : [];
  const available = (state) => Boolean(state && !unavailable.has(state.state));
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[ch]);
  const fmt = (value, digits = 1) => value !== undefined && value !== null && Number.isFinite(Number(value))
    ? Number(value).toFixed(digits) : dash;
  const CAMERA_LIMIT = 4;
  const groupDomain = {
    cameras:["camera"], visionSensors:["binary_sensor"], contacts:["binary_sensor"],
    climate:["climate"], roomSensors:["sensor"], alarm:["alarm_control_panel"], weather:["weather"],
    lights:["light"], devices:["switch", "fan", "vacuum", "water_heater", "cover"],
    kitchen:["switch", "fan", "water_heater", "light", "sensor"],
    speakers:["assist_satellite"], media:["media_player"],
  };

  function bindings(hass, settings, overrides) {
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
      .filter((id) => Object.hasOwn(overrides, "cameras") || !ignored.has(id)).slice(0, CAMERA_LIMIT);
    const visionSensors = pick("visionSensors", [...list(settings.camera_security_sensors), ...list(settings.camera_security_inside)],
      byDomain("binary_sensor").filter((id) => /_person_occupancy$/.test(id)));
    const alarm = pick("alarm", settings.sentient_dashboard_alarm, byDomain("alarm_control_panel"));
    const allClimate = byDomain("climate");
    const climate = pick("climate", settings.heating_entities, allClimate);
    const roomSensors = pick("roomSensors", settings.inside_sensors, byDomain("sensor").filter((id) => area(id) && species(id) === "temperature")).slice(0, 12);
    const weather = pick("weather", settings.briefing_weather, byDomain("weather").slice(0, 1));
    const lights = pick("lights", [], byDomain("light"));
    const appliances = list(settings.appliances);
    const kitchen = pick("kitchen", [], [...byDomain("water_heater"), ...appliances, ...lights].filter((id) => /^kitchen$/i.test(area(id))));
    const deviceCandidates = [...byDomain("switch"), ...byDomain("fan"), ...byDomain("vacuum"), ...byDomain("water_heater")];
    const devices = pick("devices", [], [...appliances, ...deviceCandidates].filter((id) => !kitchen.includes(id)));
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
    return {
      ...groups, sensors, persona:typeof settings.persona === "string" ? settings.persona : "Sentient",
      watched:unique([...Object.values(groups).flat(), ...Object.values(sensors)]),
    };
  }

  const css = `
    :host{display:block;position:relative;height:max(320px,calc(100dvh - var(--header-height,56px)));overflow:hidden;background:#04070c;color:#dffaff;font:13px Roboto,system-ui,sans-serif;--cyan:#00fff7;--muted:#8cabb8;--amber:#ffbe55}
    :host([panel]){height:100dvh}
    *{box-sizing:border-box}
    .stage{position:absolute;left:50%;top:50%;width:1280px;height:768px;transform:translate(-50%,-50%) scale(var(--scale,1));overflow:hidden;background:radial-gradient(ellipse at 50% 49%,#0a1a21 0%,#091019 51%,#05090f 100%)}
    .stars{position:absolute;inset:0;pointer-events:none}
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
    .tile,.rail,.drawer{background:linear-gradient(145deg,#0d1724f7,#080e18fa);border:1px solid #00fff750;border-radius:19px;text-align:left}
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
    .rail{position:absolute;width:183px;padding:13px 14px;border-color:#00fff728;top:123px}
    .left{left:23px}.right{right:23px}
    .rail h2,.drawer h2{margin:0;color:#d7fcff;letter-spacing:.18em;font-size:11px;text-transform:uppercase}
    .rail p{line-height:1.65;color:var(--muted);margin:10px 0 2px}
    .drawer{z-index:3;position:absolute;left:50%;top:76px;bottom:74px;transform:translateX(-50%);width:610px;padding:20px;box-shadow:0 0 0 100vmax #02060b9c;overflow:hidden}
    [hidden]{display:none!important}
    .drawer header{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px}
    .drawer h2{font-size:14px}
    .drawer button,.native-action{padding:7px 10px;border:1px solid #255462;border-radius:8px;background:#0d202b}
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
    .config-status{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);color:#b6d7e5;text-align:center}
    .stage.inactive canvas,.stage.inactive .fallback,.stage.inactive .rail{visibility:hidden}
  `;

  class SentientDashboard extends HTMLElement {
    _config = {};
    _settings = null;
    _streams = new Map();
    _tileElements = new Map();
    _held = [];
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
    set hass(hass) {
      const previous = this._hass;
      this._hass = hass;
      if (!this.isConnected) return;
      if (!this._settings && !this._settingsLoading) this._loadSettings();
      this._menu.hass = hass;
      if (this._conversation) this._conversation.hass = hass;
      for (const [id, stream] of this._streams) {
        if (stream.card) stream.card.hass = hass;
        else if (previous?.states[id] !== hass.states[id]) this._setCameraPicture(id, stream);
      }
      if (!this._profile) return;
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
      this._fit();
      if (this._hass) this._loadSettings();
    }
    disconnectedCallback() {
      this._resize?.disconnect();
      document.removeEventListener("visibilitychange", this._visibility);
      window.removeEventListener("sentient-dashboard-holo-ready", this._holoReady);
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
      this._streams.clear();
      this._cameraDeck?.replaceChildren();
      this._native?.replaceChildren();
      this._conversation = null;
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
      root.innerHTML = `<style>${css}</style><div class="stage inactive">
        <div class="stars"></div><div class="fallback" aria-hidden="true"></div>
        <canvas class="holo" aria-hidden="true"></canvas><canvas class="wires" width="1280" height="768" aria-hidden="true"></canvas>
        <div class="top"><div class="brand"><ha-menu-button></ha-menu-button><ha-icon icon="mdi:hexagon-multiple-outline"></ha-icon><span>Sentient Dashboard</span></div><time></time></div>
        <aside class="rail left"><h2>Perimeter</h2><p></p></aside>
        <aside class="rail right"><h2>House status</h2><p></p></aside>
        <div class="tiles"></div>
        <button class="core" type="button" data-talk aria-label="Tap to talk to Sentient"></button>
        <div class="status"><b>Standby</b><small>Tap to talk</small></div>
        <section class="drawer" hidden aria-label="Device details"><header><h2></h2><button data-close type="button">Close</button></header><div class="details"></div></section>
        <div class="camera-deck parked" aria-hidden="true" inert></div><div class="native-actions" aria-hidden="true"></div>
        <div class="config-status" role="status">Connecting to Sentient…</div>
      </div>`;
      this._stage = root.querySelector(".stage");
      this._cameraDeck = root.querySelector(".camera-deck");
      this._native = root.querySelector(".native-actions");
      this._canvas = root.querySelector(".holo");
      this._wires = root.querySelector(".wires").getContext("2d");
      this._drawer = root.querySelector(".drawer");
      this._summary = root.querySelector(".status");
      this._time = root.querySelector("time");
      this._status = root.querySelector(".config-status");
      this._left = root.querySelector(".left p");
      this._right = root.querySelector(".right p");
      this._brand = root.querySelector(".brand span");
      this._menu = root.querySelector("ha-menu-button");
      this._menu.hass = this._hass;
      this._coreButton = root.querySelector(".core");
      this._mountTiles(root.querySelector(".tiles"));
      let seed = 380;
      const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
      root.querySelector(".stars").style.backgroundImage = Array.from({length:32}, () =>
        `radial-gradient(circle at ${(random()*100).toFixed(2)}% ${(random()*100).toFixed(2)}%, rgba(0,255,247,${(.10+random()*.26).toFixed(2)}) 0, transparent 2px)`
      ).join(",");
      root.addEventListener("click", (event) => this._click(event));
      root.addEventListener("keydown", (event) => { if (event.key === "Escape") this._setDrawer(""); });
    }
    _mountTiles(holder) {
      for (const [key, label, icon, degree, ring] of TILES) {
        const angle = degree * Math.PI / 180;
        const x = STAGE.x + 250 * Math.cos(angle);
        const y = STAGE.y + 262 * Math.sin(angle);
        const button = document.createElement("button");
        button.className = "tile";
        button.type = "button";
        button.dataset.group = key;
        button.setAttribute("aria-expanded", "false");
        button.style.left = x + "px";
        button.style.top = y + "px";
        button.innerHTML = `<strong><ha-icon icon="${icon}"></ha-icon>${label}</strong><output></output><small></small><span class="bars" aria-hidden="true"></span>`;
        holder.append(button);
        this._tileElements.set(key, {button, x, y, angle, ring,
          value:button.querySelector("output"), caption:button.querySelector("small"), bars:button.querySelector(".bars")});
      }
    }
    _fit() {
      const width = this.clientWidth || window.innerWidth;
      const height = this.clientHeight || window.innerHeight;
      this._stage.style.setProperty("--scale", Math.min(width/STAGE.width, height/STAGE.height));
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
    _bind() {
      this._profile = bindings(this._hass, this._settings.settings || {}, this._config.entities || {});
      const name = this._profile.persona;
      this._brand.textContent = name === "Sentient" ? "Sentient Dashboard" : `${name} · Sentient Dashboard`;
      this._updateState(false);
      this._syncCameras();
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
      if (this._holo) {
        try {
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
      this._drawWires(time);
    };
    _state(id) { return this._hass.states?.[id]; }
    _name(id) { return this._state(id)?.attributes?.friendly_name || id.split(".").at(-1).replaceAll("_", " "); }
    _first(ids) { return ids.map((id) => this._state(id)).find(available); }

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
      const alert = states(p.alarm).some((state) => ["triggered", "pending"].includes(state?.state));
      const climate = p.climate.length === 1 ? this._first(p.climate) : undefined;
      const heating = states(p.climate).some((state) => state?.attributes?.hvac_action === "heating");
      const weather = this._first(p.weather);
      const mind = this._state(p.sensors.mind);
      const health = this._state(p.sensors.health);
      const issues = health?.attributes?.issues?.length || 0;
      const ai = mind?.attributes?.ai;
      const speaker = states(p.speakers).find((state) => ["listening","processing","responding"].includes(state?.state));
      this._speaker = speaker?.entity_id;
      this._mode = ({listening:"listen", processing:"think", responding:"speak"})[speaker?.state] || (ai?.failing ? "warn" : "");
      this._summary.querySelector("b").textContent = ({listen:"Listening",think:"Thinking",speak:"Replying",warn:"Attention"})[this._mode] || "Standby";
      const kitchen = this._first(p.kitchen);
      const boiling = states(p.kitchen).some((state) => ["heating","boiling"].includes(state?.state)
        || state?.attributes?.hvac_action === "heating" || state?.attributes?.current_operation === "heating");
      const cameraCount = states(p.cameras).filter(available).length;
      const info = {
        security:[alert ? "Alert" : alarm?.state?.replaceAll("_"," ") || (p.contacts.length ? "Perimeter" : dash), p.contacts.length ? (activeContacts ? `${activeContacts} open` : "All closed") : "No contacts", activeContacts > 0 || alert, p.contacts, true],
        cameras:[detected ? "Person" : (p.cameras.length ? `${cameraCount}/${p.cameras.length} live` : dash), detected ? `${detected} active detector${detected === 1 ? "" : "s"}` : "Camera feeds", detected > 0, p.cameras],
        climate:[climate ? fmt(climate.attributes?.current_temperature) + "°" : (p.climate.length > 1 ? `${p.climate.length} thermostats` : dash), climate ? `Set ${fmt(climate.attributes?.temperature)}° · ${heating ? "Heating" : climate.state}` : (heating ? "Heating" : p.climate.length ? "Thermostats" : "No thermostat"), heating, p.climate],
        kitchen:[boiling ? "Heating" : kitchen ? (on(p.kitchen) || 0) + " on" : dash, kitchen ? this._name(kitchen.entity_id) : "No devices", boiling, p.kitchen],
        weather:[weather ? fmt(weather.attributes?.temperature) + "°" : dash, weather?.state?.replaceAll("_"," ") || "No weather source", false, []],
        devices:[p.devices.length ? `${on(p.devices)}/${p.devices.length}` : dash, "Devices on", false, p.devices],
        lights:[p.lights.length ? `${on(p.lights)}/${p.lights.length}` : dash, "Lights on", false, p.lights],
        ai:[ai?.today !== undefined ? `${ai.today} jobs` : available(mind) ? mind.state : dash, issues ? `${issues} health issues` : health ? "All healthy" : "Sentient status", false, p.speakers],
      };
      const oldHeld = this._held;
      const nextHeld = [];
      const previous = this._signatures || {};
      const signatures = {};
      for (const [key, [value, caption, held, ids, warnOn]] of Object.entries(info)) {
        const tile = this._tileElements.get(key);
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
          if (animate && previous[key] && !held && !oldHeld.includes(key)) this._holo?.fireSynapses(key);
          this._lightsInitialised = false;
        }
        if (held) nextHeld.push(key);
      }
      this._signatures = signatures;
      this._held = nextHeld;
      this._left.textContent = p.contacts.length ? (activeContacts ? p.contacts.filter((id) => this._state(id)?.state === "on").map((id) => this._name(id)).join(" · ") : "All monitored contacts closed") : "No contacts selected";
      const room = this._state(p.sensors.likely_room);
      const home = this._state(p.sensors.house);
      this._right.textContent = [available(home) ? home.state : "", available(room) ? room.state : "", p.speakers.length ? `${p.speakers.length} voice node${p.speakers.length === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · ") || "No house status available";
      if (this._open) this._renderDrawer();
      this._updateClock();
    }
    _showRingStates() {
      for (const [key, tile] of this._tileElements) this._holo.ringLight(tile.ring, this._held.includes(key) ? 0xffbe55 : null, true);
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
        const held = this._held.includes(key);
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
      const wanted = this._profile?.cameras || [];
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
      this._open = key;
      if (!this._drawer) return;
      this._drawer.hidden = !key;
      this._cameraDeck.classList.toggle("parked", key !== "cameras");
      this._cameraDeck.classList.toggle("visible", key === "cameras");
      this._cameraDeck.inert = key !== "cameras";
      this._cameraDeck.setAttribute("aria-hidden", String(key !== "cameras"));
      for (const [tile, {button}] of this._tileElements) button.setAttribute("aria-expanded", String(tile === key));
      if (key) this._renderDrawer();
    }
    _renderDrawer() {
      const key = this._open;
      const p = this._profile;
      if (!key || !p) return;
      this._drawer.querySelector("h2").textContent = TILES.find(([id]) => id === key)?.[1] || "";
      const ids = {
        security:[...p.alarm, ...p.contacts], climate:[...p.climate, ...p.roomSensors],
        weather:p.weather, lights:p.lights, kitchen:p.kitchen, devices:p.devices,
        ai:[...Object.values(p.sensors), ...p.speakers, ...p.media],
      }[key] || [];
      const html = ids.map((id) => {
        const state = this._state(id);
        const unit = state?.attributes?.unit_of_measurement || "";
        return `<button type="button" class="detail-row" data-entity="${esc(id)}"><span>${esc(this._name(id))}</span><span>${esc(available(state) ? state.state.replaceAll("_"," ") + (unit ? " " + unit : "") : dash)}</span></button>`;
      }).join("") || (key === "cameras" && p.cameras.length ? "" : "<p>No devices selected for this view.</p>");
      const details = this._drawer.querySelector(".details");
      if (this._drawerHTML !== html) {
        details.innerHTML = html;
        this._drawerHTML = html;
      }
    }
    _click(event) {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-talk")) this._talk();
      else if (button.hasAttribute("data-close")) this._setDrawer("");
      else if (button.dataset.group) this._setDrawer(button.dataset.group === this._open ? "" : button.dataset.group);
      else if (button.dataset.entity && this._state(button.dataset.entity)) this._moreInfo(button.dataset.entity);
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
