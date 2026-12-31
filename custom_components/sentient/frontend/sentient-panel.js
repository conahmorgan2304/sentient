/* Sentient sidebar panel — ships with the integration, not editable from the dashboard editor.
   Finds Sentient's own sensors through the entity registry (platform "sentient"), so it works in any house.
   Two views: Overview (what the house knows and is doing) and Settings (memories plus every option,
   drawn with Home Assistant's own form from the schema the integration sends). */
(() => {
  if (customElements.get("sentient-panel")) return;

  const KEYS = ["memories", "last_spoken", "likely_room", "watches", "routines", "visitors", "health", "hush", "guest_mode", "chime", "party_mode", "mind", "media_speakers", "house", "holiday"];
  // list pages you use day to day live on the tab they belong to; their switches stay in Settings
  const ON_TABS = {
    house: ["alarms", "schedules", "shortcuts", "motion", "autooff", "maintenance", "games"],
    mind: ["people", "memories", "mutes", "features", "usage", "privacy"],
    security: ["spots", "checks", "tidy"],
  };
  const AI_PURPOSE_COUNTS = {
    animals: "ANIMALS {a}",
    bins: "BINS {a}",
    "book recap": "BOOK RECAP {a}",
    briefing: "BRIEFING {a}",
    "camera checks": "CAMERA CHECKS {a}",
    "clip watch": "CLIP WATCH {a}",
    clips: "CLIPS {a}",
    digest: "DIGEST {a}",
    doorbell: "DOORBELL {a}",
    drive: "DRIVE {a}",
    manual: "MANUAL {a}",
    noticing: "NOTICING {a}",
    overnight: "OVERNIGHT {a}",
    question: "QUESTION {a}",
    recipe: "RECIPE {a}",
    routing_calibration: "ROUTING_CALIBRATION {a}",
    security: "SECURITY {a}",
    "self-test": "SELF-TEST {a}",
    "speech language": "SPEECH LANGUAGE {a}",
    "tidy checks": "TIDY CHECKS {a}",
    tomorrow: "TOMORROW {a}",
    upkeep: "UPKEEP {a}",
    watches: "WATCHES {a}",
    welcome: "WELCOME {a}",
  };
  const TAB_OF = Object.fromEntries(Object.entries(ON_TABS).flatMap(([tab, ids]) => ids.map((id) => [id, tab])));
  const SWITCH = { clips: "clip_watch", camsec: "camera_security", nightwatch: "night_watch", away: "away_lights_on", bins: "bins_check",
    rain: "rain_warnings", alexa: "alexa_skill", energy: "energy_insight", autobackup: "auto_backup", screen: "screen", updates: "update_checker",
    party: "party_whole_house", safety: "critical_alerts", heating: "preheat", appliances: "appliance_announce", briefing: "briefings",
    search: "search_hints", door: "faces", profiles: "people_profiles", animals: "hutch_check", tidiness: "tidy_checks", air: "air_coach" };
  // where each list sits on its tab: a card of rows in the column it belongs with (card id -> [title, pages])
  const MAP_COLOUR = { fact: "#00fff7", preference: "#b48cff", person: "#ffbe55", routine: "#3dffa8", note: "#6fb4ff", correction: "#ff7d9c", other: "#7fefff" };
  const MANAGE = {
    hmg1: ["ALARMS &amp; ROUTINES", ["alarms", "schedules", "shortcuts", "maintenance", "games"]],
    hmg2: ["MOTION &amp; AUTO-OFF", ["motion", "autooff"]],
    mmg: ["MEMORY &amp; PRIVACY", ["people", "memories", "mutes", "features", "usage", "privacy"]],
    smg: ["CAMERA SET-UP", ["spots", "checks", "tidy"]],
  };
  // the house's language (sentient-i18n.js swaps the page's words; LOCALE formats dates and times)
  const I18N_URL = "./sentient-i18n.js";
  let LOCALE = "en-GB", I18N = null, HASS = null;
  const isEnglish = (h) => /^en(-|$)/i.test(String((h && ((h.locale && h.locale.language) || h.language)) || "en"));
  const T = (s) => (I18N && HASS ? I18N.t(HASS, s) : s);
  const trialJobLabel = (job) => {
    if (job === "related words for memories") return T("Related words for memories");
    if (job === "daily digest") return T("Daily digest");
    return job;
  };
  // Interpolate the English template before the shadow-root translation pass.
  const sentence = (template, ...values) => template.replace(/\{([a-z])\}/g, (_, slot) => values[slot.charCodeAt(0) - 97] ?? "");
  const voiceMissDetail = (missed) => missed
    ? `<small data-no-i18n data-voice-miss-detail>${esc(sentence(T("No-text runs: {a} with voice activity reported · {b} with no activity event recorded · {c} unknown"), missed.activity_reported, missed.no_event_recorded, missed.unknown))}</small>` : "";
  const confirmT = (s) => window.confirm(T(s));
  // House health's device names, reasons and fixes may contain user-defined
  // text. Translate only the exact System Monitor wording and numeric slot.
  const healthLoad = (row) => {
    let cause = row.cause, fix = row.fix, stale = false;
    if (row.kind === "processor") {
      const last = /^Processor last reported at (\d+)% \(reading is stale\)$/.exec(cause);
      const current = /^Processor at (\d+)% right now$/.exec(cause);
      if (last) { stale = true; cause = sentence(T("Processor last reported at {a}% (reading is stale)"), last[1]); }
      else if (current) cause = sentence(T("Processor at {a}% right now"), current[1]);
      if ((last || current) && fix === "Usually passes; if it stays high, look at what's busy (camera detection, a loop).")
        fix = T("Usually passes; if it stays high, look at what's busy (camera detection, a loop).");
    } else if (row.kind === "memory") {
      const last = /^Memory last reported at (\d+)% \(reading is stale\)$/.exec(cause);
      const current = /^Memory at (\d+)% right now$/.exec(cause);
      if (last) { stale = true; cause = sentence(T("Memory last reported at {a}% (reading is stale)"), last[1]); }
      else if (current) cause = sentence(T("Memory at {a}% right now"), current[1]);
      if ((last || current) && fix === "Usually passes; if it stays high, restart the busiest app or add-on.")
        fix = T("Usually passes; if it stays high, restart the busiest app or add-on.");
    }
    return { ...row, cause, fix, stale };
  };
  const healthMissing = (label) => {
    switch (label) {
      case "processor (no System Monitor processor sensor)":
      case "processor (no usable System Monitor reading)": return T("processor (no usable System Monitor reading)");
      case "memory (no System Monitor memory sensor)":
      case "memory (no usable System Monitor reading)": return T("memory (no usable System Monitor reading)");
      case "processor (last reported reading is stale)": return T("processor (last reported reading is stale)");
      case "memory (last reported reading is stale)": return T("memory (last reported reading is stale)");
      default: return label;
    }
  };
  const CLIP_MAX_BYTES = 64 * 1024 * 1024;
  async function wholeClip(path, signal) {
    const response = await fetch(path, { signal, redirect: "error", cache: "no-store" });
    if (!response.ok || !response.body || Number(response.headers.get("Content-Length")) > CLIP_MAX_BYTES) throw new Error();
    const reader = response.body.getReader(), chunks = [];
    let size = 0;
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > CLIP_MAX_BYTES) throw new Error();
        chunks.push(value);
      }
    } finally {
      await reader.cancel();
    }
    if (!size) throw new Error();
    return URL.createObjectURL(new Blob(chunks, { type: "video/mp4" }));
  }
  // option labels inside a form schema written in English (the item editors)
  const trSchema = (x) => (Array.isArray(x) ? x.map(trSchema) : x && typeof x === "object"
    ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, k === "label" && typeof v === "string" ? T(v) : trSchema(v)])) : x);
  const esc = (t) => String(t == null ? "" : t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const hm = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", ...(!isEnglish(HASS) && { hourCycle: "h23", timeZone: HASS.config?.time_zone }) }); };
  const stateLabel = (hass, entityId, state) => {
    const entity = hass.states[entityId];
    return !isEnglish(hass) && hass.formatEntityState
      ? hass.formatEntityState(entity || { entity_id: entityId, state, attributes: {} }, state) || state
      : state;
  };
  const heldWhy = (reason) => {
    const [kind, what] = String(reason || "").split(/:(.*)/s);
    if (kind === "hushed_by") return what === "announcement" ? "AFTER ANOTHER ANNOUNCEMENT" : "AFTER " + String(what || "SOMETHING ELSE").split(".").pop().replaceAll("_", " ").toUpperCase();
    return ({ quiet_hours: "QUIET HOURS", said_recently: "SAID RECENTLY", duplicate: "JUST SAID", thumbs_down: "THUMBS-DOWN", guest_mode: "GUESTS IN", hourly_limit: "ENOUGH THIS HOUR", no_speaker: "NO SPEAKER", hushed: "HUSHED", holiday: "ON HOLIDAY", room_quiet: "ROOM'S QUIET TIME" })[kind] || kind.replaceAll("_", " ").toUpperCase();
  };
  const day = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleDateString(LOCALE, { day: "numeric", month: "short" }); };
  const left = (iso, fallback) => {
    const d = iso ? new Date(iso) : null;
    const m = d && !isNaN(d) ? Math.max(0, Math.round((d - Date.now()) / 60000)) : fallback;
    if (m == null) return "LIVE";
    return m >= 60 ? `${Math.floor(m / 60)}H ${m % 60}M` : `${m} MIN`;
  };
  const CAT_ICON = { fact: "mdi:information-outline", preference: "mdi:heart-outline", person: "mdi:account-outline", routine: "mdi:calendar-clock", note: "mdi:note-text-outline", correction: "mdi:school-outline" };

  // ha-form is lazy-loaded by the frontend; opening a card editor pulls it (and the selectors) in.
  let formReady;
  const loadForm = () => formReady || (formReady = (async () => {
    if (customElements.get("ha-form")) return true;
    try {
      const helpers = await window.loadCardHelpers();
      for (const type of ["tile", "entities"]) {
        if (customElements.get("ha-form")) break;
        const card = await helpers.createCardElement({ type, entity: "sun.sun", entities: [] });
        if (card && card.constructor.getConfigElement) await card.constructor.getConfigElement();
      }
    } catch (e) { /* fall through to the wait */ }
    await Promise.race([customElements.whenDefined("ha-form"), new Promise((r) => setTimeout(r, 5000))]);
    return !!customElements.get("ha-form");
  })());

  const dayNameShort = (iso) => {
    const d = new Date(iso), t = new Date();
    return d.toDateString() === t.toDateString() ? "TODAY" : d.toLocaleDateString(LOCALE, { weekday: "short" }).toUpperCase();
  };

  // Write a card's HTML only when it differs from what it already shows. The page redraws on every sensor change and
  // every 30 seconds; rewriting an unchanged card closed whatever was unfolded in it, dropped the keyboard's place
  // and made the translator read it all again. A card something else has written into since is always redrawn.
  const painted = new WeakMap();
  const foldKeys = (el) => {
    const seen = {};
    return [...el.querySelectorAll("details")].map((d) => {
      const name = (d.querySelector("summary")?.textContent || "").replace(/\d+/g, "#").trim();
      seen[name] = (seen[name] || 0) + 1;
      return [d, `${name}|${seen[name]}`];
    });
  };
  const controlKey = (n) => [n.dataset.act, n.dataset.id, n.dataset.text, n.dataset.value].join("|");
  const paint = (el, html, keep) => {
    const was = painted.get(el);
    if (was && was.html === html && was.last === el.lastElementChild) return;
    const open = was ? new Set(foldKeys(el).filter(([d]) => d.open).map(([, key]) => key)) : new Set();
    const focus = el.getRootNode().activeElement;
    const back = focus && el.contains(focus) && focus.dataset.act ? controlKey(focus) : null;
    if (keep) {
      const template = document.createElement("template");
      template.innerHTML = html;
      for (const node of [...el.childNodes]) if (node !== keep) node.remove();
      el.insertBefore(template.content, keep);
    } else el.innerHTML = html;
    painted.set(el, { html, last: el.lastElementChild });
    if (open.size) for (const [d, key] of foldKeys(el)) if (open.has(key)) d.open = true;
    if (back) [...el.querySelectorAll("[data-act]")].find((n) => controlKey(n) === back)?.focus({ preventScroll: true });
  };
  // Links and rows that act like buttons get a place in the tab order and say what they are.
  const LOOSE = "[data-act]:not(button):not(summary):not(input):not(select):not([href]):not([role])";
  const makeReachable = (root) => {
    const list = root.matches?.(LOOSE) ? [root, ...root.querySelectorAll(LOOSE)] : root.querySelectorAll?.(LOOSE) || [];
    for (const el of list) {
      el.setAttribute("role", "button");
      if (!el.hasAttribute("tabindex")) el.tabIndex = 0;
    }
  };
  const same = (a, b) => JSON.stringify(a ?? "") === JSON.stringify(b ?? "");

  class SentientPanel extends HTMLElement {
    set hass(hass) {
      this._hass = hass;
      if (this._offlineDocScope && this._offlineDocScope !== this._innerScope().key) this._clearOfflineDoctor();
      if (this._capabilityScope && this._capabilityScope !== this._innerScope().key) this._clearCapabilityMap();
      if (this._backgroundReviewScope && this._backgroundReviewScope !== this._innerScope().key) this._clearBackgroundReview();
      if (this._visualPlayback && this._visualPlayback.scope !== this._innerScope().key) this._clearVisualPlayback();
      if (this._tlScope && this._tlScope !== this._innerScope().key) {
        this._tlItems = [];
        this._tlRequest = this._tlContext = null;
        if (this.shadowRoot) this._$("tlsearch").value = "";
        this._tlScope = this._innerScope().key;
        if (this._view === "timeline") {
          this._drawTimelineContext();
          this._drawTimeline();
          this._openTimeline();
        }
      } else if (this._tlContext && this._tlContext.scope !== this._innerScope().key) {
        this._tlContext = null;
        if (this._view === "timeline") this._openTimeline();
      }
      if (!this.shadowRoot) this._build();
      this._language(hass);
      if (!this._layoutFetched) this._loadLayouts();
      if (!this._wizChecked && hass.user && hass.user.is_admin) {
        this._wizChecked = true;
        hass.callWS({ type: "sentient/wizard", language: hass.language }).then((w) => { if (w.show) this._openWizard(w); }, () => {});
      }
      if (this._wizForm) this._wizForm.hass = hass;
      for (const f of (this._forms && this._forms.length ? this._forms : [this._form])) if (f) f.hass = hass;
      const ids = this._ids();
      const sig = KEYS.map((k) => { const s = ids[k] && hass.states[ids[k]]; return s ? s.last_updated : ""; }).join("|") + "#" + this._security().key;
      if (sig !== this._sig) {
        const memChanged = ids.memories && hass.states[ids.memories] && hass.states[ids.memories].last_updated !== this._memSig;
        this._sig = sig;
        this._render();
        if (memChanged) { this._memSig = hass.states[ids.memories].last_updated; if (this._editorOpen()) this._loadMemories(); }
      }
    }
    set narrow(n) { this._narrow = n; if (this._menu) this._menu.narrow = n; }
    set panel(p) { this._panel = p; }
    set route(r) {
      this._route = r;
      const path = String((r && r.path) || "");
      const want = path.startsWith("/settings") ? "settings" : path.startsWith("/timeline") ? "timeline" : path.startsWith("/mind") ? "mind" : path.startsWith("/security") ? "security" : path.startsWith("/house") ? "house" : "overview";
      // a phone notification was tapped: show that moment on the timeline
      try {
        const item = new URLSearchParams(window.location.search).get("item");
        if (want === "timeline" && item && item !== this._tlFocusDone && item !== this._tlFocus) {
          this._tlContext = null; this._tlFocus = item; this._tlKind = "all";
          this._tlMissingLink = false;
          if (this.shadowRoot) this._$("tlsearch").value = "";
          if (this.shadowRoot && this._view === "timeline") this._openTimeline();  // already open: fetch it fresh
        }
      } catch (e) { /* no query string */ }
      if (this.shadowRoot && want !== this._view) this._show(want, false);
      else if (!this.shadowRoot) this._view = want;
    }

    connectedCallback() {
      this._tick = setInterval(() => this._render(), 30000);
      window.sentientInUse = true;   // sentient-fresh.js: worth keeping up to date, but not over changes nobody has saved
      this._keep ??= (ev) => { if (this._dirty || this._editing || this._mlEdit || this._scEdit || this._itEdit) ev.preventDefault(); };
      window.addEventListener("sentient-refresh", this._keep);
    }
    disconnectedCallback() {
      window.removeEventListener("sentient-refresh", this._keep);
      this._clearBackgroundReview();
      this._clearCapabilityMap();
      this._clearOfflineDoctor();
      clearTimeout(this._taskPoll);
      clearTimeout(this._speedTimer);
      this._clearFrigateLabels();
      this._clearVisualPlayback();
      clearInterval(this._tick);
      this._core?.stop(); this._map?.stop();
      this._core = this._map = this._coreTurn = undefined;
      this._mapRequest = this._mapSig = null;
      this._clearLive();
      this._tlContext = null;
      clearTimeout(this._tlTimer);
      this._tlTimer = this._tlRequest = null;
      for (const sub of this._tlSubs || []) sub.then((unsub) => unsub()).catch(() => {});
      this._tlSubs = null;
    }

    _ids() {
      if (this._idCache && this._idCache.n === Object.keys(this._hass.entities || {}).length) return this._idCache.ids;
      const ids = {};
      for (const e of Object.values(this._hass.entities || {})) {
        if (e.platform === "sentient" && KEYS.includes(e.translation_key)) ids[e.translation_key] = e.entity_id;
      }
      this._idCache = { n: Object.keys(this._hass.entities || {}).length, ids };
      return ids;
    }
    _st(key) { const id = this._ids()[key]; return id ? this._hass.states[id] : undefined; }
    _attr(key, name, dflt) { const s = this._st(key); return (s && s.attributes && s.attributes[name] != null) ? s.attributes[name] : dflt; }
    _call(service, data, confirmText) {
      if (confirmText && !confirmT(confirmText)) return Promise.resolve();
      return this._hass.callService("sentient", service, data).catch((err) => window.alert(err.message || String(err)));
    }
    _$(id) { return id === "body" && this._host ? this._host : this.shadowRoot.getElementById(id); }
    // a list page (alarms, memories…) is open for editing: on the Settings tab, or on the tab it lives on
    _editorOpen() { return this._view === "settings" || !!this._host; }

    _language(hass) {
      const previous = HASS && I18N && [I18N.languageOf(HASS), I18N.houseText(HASS)].join();
      HASS = hass;
      LOCALE = isEnglish(hass) ? "en-GB" : String((hass.locale && hass.locale.language) || hass.language);
      if (this._i18nUpdate) {
        const changed = previous !== [I18N.languageOf(hass), I18N.houseText(hass)].join();
        const updated = this._i18nUpdate(hass);
        if (changed) updated.then(() => this._redrawLanguage());
        return;
      }
      if (this._i18nLoading || isEnglish(hass)) return;
      this._i18nLoading = import(I18N_URL).then((m) => {
        I18N = m;
        this._i18nUpdate = m.attach(this.shadowRoot, this._hass);
        m.prepare(this._hass).then(() => this._redrawLanguage());
      }, () => {});  // no translations: the page stays in English
    }

    _redrawLanguage() {
      if (this._view === "mind") this._drawBrain();
      else if (this._view === "overview") this._render();
      else if (this._view === "settings") {
        if (this._sq) this._drawSide();
      }
    }

    _build() {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = `<style>${CSS}
        .clipv{z-index:30}.clipcard{width:100%;max-width:980px;margin:0 auto;padding:14px 16px}
        .cliph{display:flex;align-items:center;gap:12px;margin-bottom:12px}.cliph b{flex:1;min-width:0;overflow-wrap:anywhere}
        .cliph .btn{display:flex;align-items:center;gap:6px;min-height:44px;padding:0 16px}.cliph ha-icon{--mdc-icon-size:18px}
        .clipb video.plain,.clipb>img{display:block;width:100%;max-height:70vh;object-fit:contain;background:#000;border-radius:8px}
        .evthumb[data-act]{cursor:pointer}
        </style>
        <div class="top"><span id="menu"></span><span class="ttl" id="ttl">SENTIENT</span>
          <nav class="tabs"><button data-view="overview" class="on" aria-label="OVERVIEW"><ha-icon icon="mdi:view-dashboard-outline"></ha-icon><span>OVERVIEW</span></button>
            <button data-view="house" aria-label="HOUSE"><ha-icon icon="mdi:home-lightning-bolt-outline"></ha-icon><span>HOUSE</span></button>
            <button data-view="mind" aria-label="MIND"><ha-icon icon="mdi:head-lightbulb-outline"></ha-icon><span>MIND</span></button>
            <button data-view="security" aria-label="SECURITY"><ha-icon icon="mdi:shield-home-outline"></ha-icon><span>SECURITY</span></button>
            <button data-view="timeline" aria-label="TIMELINE"><ha-icon icon="mdi:timeline-clock-outline"></ha-icon><span>TIMELINE</span></button>
            <button data-view="settings" aria-label="SETTINGS"><ha-icon icon="mdi:cog-outline"></ha-icon><span>SETTINGS</span></button></nav>
          <form class="ask" id="askf"><ha-icon icon="mdi:creation-outline"></ha-icon><input id="ask" placeholder="Ask anything…" autocomplete="off"></form>
          <button class="brief" id="brief"><ha-icon icon="mdi:text-box-outline"></ha-icon><span>BRIEFING</span></button></div>
        <div class="reply" id="reply" hidden></div>
        <div class="page" id="ov"><div id="head" class="card head"><div id="hcore" class="hcore" hidden><div id="hdial" class="hdial"></div><div id="horb" class="horb"><img src="/sentient_static/logo.png" alt=""></div></div><div id="hinfo" class="hinfo"></div></div><div id="aiwarn" class="warnbar" role="status" hidden></div>
          <div class="lanes ov3">
            <section class="lane" aria-label="Right now"><div class="lt">RIGHT NOW</div><div id="whatsnew" class="card" hidden></div><div id="sug" class="card" hidden></div><div id="today" class="card"></div><div id="around" class="card" hidden></div><div id="health" class="card"></div><div id="sec" class="card"></div></section>
            <section class="lane" aria-label="What's been happening"><div class="lt">WHAT'S BEEN HAPPENING</div><div id="day" class="card" hidden></div><div id="said" class="card said"></div></section>
            <section class="lane" aria-label="Coming up"><div class="lt">COMING UP</div><div id="soon" class="card"></div><div id="watch" class="card"></div><div id="mind" class="card"></div></section>
          </div></div>
        <div class="page" id="mp" hidden><div id="aiwarn2" class="warnbar" role="status" hidden></div><div id="mbrain" class="card brain"><div id="mbtop"></div><div id="mmap" class="mmap" hidden><div id="mmapc" class="mmapc"></div><div id="mmapl"></div><div id="mmapt" class="mmapt" role="status" hidden></div></div><div id="mbinfo"></div></div>
          <div class="lanes ov3">
            <section class="lane" aria-label="Thinking"><div class="lt">THINKING</div><div id="minner" class="card" hidden></div><div id="mthink" class="card"></div><div id="mmg" class="card mg" hidden></div><div id="mlater" class="card" hidden></div></section>
            <section class="lane" aria-label="Learning"><div class="lt">LEARNING</div><div id="mlearn" class="card" hidden></div><div id="mpairedtest" class="card" hidden></div><div id="mhouse" class="card" hidden></div><div id="mreflex" class="card" hidden></div><div id="mknow" class="card" hidden></div><div id="mcheck" class="card" hidden></div><div id="mgoals" class="card" hidden></div></section>
            <section class="lane" aria-label="How it's doing"><div class="lt">HOW IT'S DOING</div><div id="mself" class="card" hidden></div><div id="mvoice" class="card"></div><div id="mquiz" class="card" hidden></div><div id="mrel" class="card" hidden></div><div id="mupd" class="card" hidden></div><div id="mdeliv" class="card"></div><div id="mai" class="card"></div></section>
          </div></div>
        <div class="page" id="hp" hidden><div id="rooms" class="card rooms" hidden></div>
          <div class="lanes ov3">
            <section class="lane" aria-label="Heating"><div class="lt">HEATING</div><div id="heat" class="card"></div></section>
            <section class="lane" aria-label="Energy, appliances and routines"><div class="lt">ROUTINES &amp; APPLIANCES</div><div id="rout" class="card"></div><div id="hmg1" class="card mg" hidden></div><div id="energy" class="card" hidden></div><div id="mtr" class="card" hidden></div><div id="apl" class="card" hidden></div></section>
            <section class="lane" aria-label="Comfort"><div class="lt">COMFORT &amp; LIGHTS</div><div id="ins" class="card" hidden></div><div id="mlc" class="card" hidden></div><div id="hmg2" class="card mg" hidden></div></section>
          </div></div>
        <div class="page" id="scp" hidden>
          <div id="sechero" class="card sec-hero"></div>
          <div class="lanes ov3">
            <section class="lane" aria-label="Live"><div class="lt">LIVE</div><div id="camc" class="card"></div><div id="live" class="card"></div><div id="sec2" class="card"></div></section>
            <section class="lane" aria-label="Linked events"><div class="lt">LINKED EVENTS</div><div id="sectl" class="card"></div><div id="snaps" class="card" hidden></div></section>
            <section class="lane" aria-label="Around the house"><div class="lt">AROUND THE HOUSE</div><div id="frigatehealth" class="card" hidden></div><div id="frigatelabels" class="card" hidden></div><div id="visit" class="card"></div><div id="smg" class="card mg" hidden></div><div id="minc" class="card" hidden></div><div id="clipc" class="card" hidden></div></section>
          </div></div>
        <div class="page tlp" id="tl" hidden><div class="card"><div class="h"><span class="t">TIMELINE</span><i></i><em id="tlcount"></em></div>
          <div class="digest" id="tldig"></div><div id="tltools" class="tl-tools">
            <div class="tl-search find"><ha-icon icon="mdi:magnify"></ha-icon><input id="tlsearch" type="search" aria-label="Search" placeholder="Search" autocomplete="off"><button id="tlclear" class="btn sm ghost" disabled>CLEAR</button></div>
            <div id="tlquick" class="tl-quick"></div>
          </div><div class="filters" id="tlf"></div><div id="tllist"></div><div id="tlcontext" hidden></div></div></div>
        <div class="page set" id="set" hidden><nav class="card side" id="side"></nav><div class="card body" id="body"></div></div>
        <div class="wiz sheet" id="sheet" hidden><div class="card sheetc" role="dialog" aria-modal="true"><button class="wsx" data-act="tabpageclose" title="Close" aria-label="Close"><ha-icon icon="mdi:close"></ha-icon></button><div id="sheetb" class="body"></div></div></div>
        <div class="foldbk" id="foldbk" data-act="foldclose" hidden></div><button class="wsx foldx" id="foldx" data-act="foldclose" title="Close" aria-label="Close" hidden><ha-icon icon="mdi:close"></ha-icon></button>
        <div class="wiz" id="wiz" hidden><div class="card wizc" id="wizc"></div></div>`;
      this._initLayouts();
      new MutationObserver((records) => {
        for (const r of records) for (const n of r.addedNodes) if (n.nodeType === 1) makeReachable(n);
      }).observe(this.shadowRoot, { subtree: true, childList: true });
      new MutationObserver((records) => {
        // only what changes a column or the page it's on: not the clock, the header or Settings
        if (records.some(({ target }) => { const el = target.nodeType === 1 ? target : target.parentElement; return el && (el.classList.contains("page") || el.closest(".lanes") || el.closest(".brain,.rooms,.warnbar")); })) this._fitSoon();
      }).observe(this.shadowRoot, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["hidden", "open"] });
      if (window.ResizeObserver) new ResizeObserver(() => this._fitSoon()).observe(this);
      const menu = document.createElement("ha-menu-button");
      menu.hass = this._hass; menu.narrow = this._narrow;
      this._$("menu").appendChild(menu);
      this._menu = menu;
      const brief = this._$("brief");
      brief.addEventListener("click", () => {
        if (brief.classList.contains("busy")) return;
        brief.classList.add("busy"); brief.querySelector("span").textContent = "PREPARING";
        const done = () => { brief.classList.remove("busy"); brief.querySelector("span").textContent = "BRIEFING"; };
        this._hass.callService("sentient", "briefing", { priority: "urgent" }).then(() => setTimeout(done, 4000), (e) => { done(); window.alert(e.message || e); });
      });
      this.shadowRoot.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
        if (this._dirty && b.dataset.view !== this._view && !confirmT("Leave without saving your changes?")) return;
        this._show(b.dataset.view, true);
      }));
      this._$("askf").addEventListener("submit", (ev) => { ev.preventDefault(); this._ask(); });
      this._$("tlsearch").addEventListener("input", () => this._drawTimeline());
      this._$("tlclear").addEventListener("click", () => {
        this._$("tlsearch").value = "";
        this._drawTimeline();
        this._$("tlsearch").focus();
      });
      this.shadowRoot.addEventListener("click", (ev) => this._click(ev));
      this.shadowRoot.addEventListener("dragstart", (ev) => this._layoutDragStart(ev));
      this.shadowRoot.addEventListener("dragover", (ev) => this._layoutDragOver(ev));
      this.shadowRoot.addEventListener("drop", (ev) => this._layoutDrop(ev));
      this.shadowRoot.addEventListener("dragend", () => { this._dragCard = null; });
      this.shadowRoot.addEventListener("submit", (ev) => this._submit(ev));
      this._$("sheet").addEventListener("click", (ev) => {
        if (ev.target !== this._$("sheet")) return;
        if (this._dirty && !confirmT("Leave without saving your changes?")) return;
        this._dirty = false; this._closeTabPage();
      });
      this.shadowRoot.addEventListener("change", (ev) => {
        const how = ev.target.dataset && ev.target.dataset.pmem;
        if (how) this._personMemory(ev.target.dataset.id, how, how === "level" ? { level: ev.target.value } : { to: ev.target.value || null });
        else if (ev.target.name === "kind" && ev.target.form?.dataset.form === "person") ev.target.form.dataset.kind = ev.target.value;
      });
      this.shadowRoot.addEventListener("change", (ev) => {
        if (ev.target.id === "visualsearchcamera") {
          const selector = this._$("visualsearchscene");
          if (selector) {
            const camera = this._cams?.visual_search?.find((item) => item.id === ev.target.value);
            selector.replaceChildren(new Option(T("Any zone"), ""),
              ...(camera?.scenes || []).map((name) => new Option(name, name)));
          }
          return;
        }
        const id = ev.target.dataset && ev.target.dataset.mltoggle;
        if (!id) return;
        const r = (this._ml.rules || []).find((x) => x.id === id);
        if (r) this._motionDo("sentient/motion_lights/save", { rule: { id, light: r.light, motion: r.motion, enabled: ev.target.checked } }).then(() => { this._drawMotion(); this._drawMlCard(); });
      });
      this.shadowRoot.addEventListener("input", (ev) => {
        if (ev.target.id === "mfind") { this._find = ev.target.value; this._drawMemories(); }
        if (ev.target.id === "sfind") { this._sq = ev.target.value; this._drawSide(); }
      });
      this.shadowRoot.addEventListener("keydown", (ev) => {
        if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches?.('[data-act][role="button"]:not(button)')) {
          ev.preventDefault(); ev.target.click(); return;
        }
        if (ev.key === "Enter" && ev.target.id === "sfind" && this._sq) {
          this._$("snav").querySelector(".nav")?.click(); return;
        }
        if (ev.key === "Escape" && this._big) { this._cardClose(); return; }
        if (ev.key === "Escape" && (this._pMem || this._pEdit)) { this._pMem = this._pEdit = null; this._drawPeople(); return; }
        if (ev.key === "Escape" && this._editing) { this._editing = null; this._drawMemories(); }
        else if (ev.key === "Escape" && this._host && (!this._dirty || confirmT("Leave without saving your changes?"))) { this._dirty = false; this._closeTabPage(); }
      });
      this._group = "home";
      this._show(this._view || "overview", false);
    }

    _show(view, push) {
      if (view !== "timeline" && this._view === "timeline") {
        clearTimeout(this._tlTimer);
        this._tlTimer = this._tlRequest = this._tlContext = null;
        this._tlFocus = null;
        this._tlMissingLink = false;
        this._drawTimelineContext();
      }
      if (view === "security" && this._view !== view) this._camAt = 0;
      if (this._view === "security" && view !== "security") { this._clearFrigateLabels(); this._clearLive(); this._frigateHealthAt = 0; }
      if (this._view !== view) this._clearVisualPlayback();
      // an editor open on another tab is closed (its ids would clash with the Settings page); a page that now lives
      // on a tab isn't left as the Settings page to show
      if (view !== this._view) { this._closeTabPage(); this._dirty = false; this._cardClose(); this._folds = null; }
      if (view === "settings" && (TAB_OF[this._group] || view !== this._view)) this._group = "home";  // Settings opens on its front page
      this._view = view;
      this.setAttribute("view", view);
      if (this._layoutRoots && this._layoutRoots[view]) { this._layoutFetched = false; this._loadLayouts(); }
      this.shadowRoot.querySelectorAll(".tabs button").forEach((b) => {
        b.classList.toggle("on", b.dataset.view === view);
        if (b.dataset.view === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
      });
      this._$("ov").hidden = view !== "overview";
      this._$("set").hidden = view !== "settings";
      this._$("tl").hidden = view !== "timeline";
      this._$("mp").hidden = view !== "mind";
      this._$("scp").hidden = view !== "security";
      this._$("hp").hidden = view !== "house";
      if (push && this._route) {
        const base = this._route.prefix || "/sentient";
        history.replaceState(history.state, "", view === "overview" ? base : `${base}/${view}`);
      }
      if (view === "settings") this._openSettings();
      else if (view === "timeline") this._openTimeline();
      else this._render();
    }

    // "house:rout": open that tab and bring the card into view
    _jump(where) {
      const [view, id] = where.split(":");
      if (view !== this._view) this._show(view, true);
      const card = this._$(id);
      if (!card || card.hidden) return;
      this._fit();
      if (card.classList.contains("fold") || card.classList.contains("peek")) this._cardOpen(id);
      this._point(card);
    }

    // Bring something into view and light its edge for a moment.
    _point(el, block = "nearest") {
      const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      el.scrollIntoView({ behavior: still ? "auto" : "smooth", block });
      el.animate?.([{ outline: "2px solid rgba(0,255,247,.95)", outlineOffset: "3px" }, { outline: "2px solid rgba(0,255,247,0)", outlineOffset: "3px" }],
        { duration: 2200, easing: "ease-in" });
    }

    // ---------- optional saved card arrangements ----------
    _initLayouts() {
      this._layoutDefaults = {};
      this._layoutData = {};
      this._layoutEnabled = false;
      this._layoutEdit = false;
      this._fitSoon();
      this._layoutRoots = { overview: "ov", house: "hp", mind: "mp", security: "scp" };
      for (const [page, id] of Object.entries(this._layoutRoots)) {
        const root = this._$(id);
        if (!root) continue;
        const lanes = [...root.querySelectorAll(".lanes > section.lane")];
        this._layoutDefaults[page] = lanes.flatMap((lane, index) =>
          [...lane.querySelectorAll(":scope > .card")].filter((card) => card.id)
            .map((card) => ({ id: card.id, visible: true, lane: index })));
        const bar = document.createElement("div");
        bar.className = "layout-toolbar";
        bar.hidden = true;
        bar.style.cssText = "padding:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap";
        // only while editing, which is started from Settings → This page → EDIT PAGE LAYOUT; otherwise the tabs
        // show just their cards (in the saved layout when "Rearrange the Sentient page" is on)
        bar.innerHTML = '<button class="btn sm" data-act="layouttoggle">DONE EDITING</button>' +
          '<button class="btn sm ghost" data-act="layoutshowall" hidden>SHOW ALL</button>' +
          '<button class="btn sm ghost" data-act="layoutreset" hidden>RESET PAGE</button>' +
          '<span class="dim" data-layout-msg></span>';
        root.insertBefore(bar, root.firstChild);
      }
    }

    async _loadLayouts() {
      if (!this._hass || this._layoutFetched) return;
      this._layoutFetched = true;
      try {
        const response = await this._hass.callWS({ type: "sentient/layout" });
        this._layoutEnabled = response.enabled === true;
        this._layoutData = response.layout || {};
        this._applyLayouts(true);
      } catch (_) {
        // Older installations may lack the optional API; normal cards remain unchanged.
        this._layoutData = {};
        this._layoutEnabled = false;
      }
    }

    _layoutCurrent() {
      return this._layoutRoots && this._layoutRoots[this._view] ? this._view : null;
    }

    _layoutRows(page) {
      const root = this._$(this._layoutRoots[page]);
      const lanes = root ? [...root.querySelectorAll(".lanes > section.lane")] : [];
      return lanes.flatMap((lane, index) =>
        [...lane.querySelectorAll(":scope > .card")].filter((c) => c.id)
          .map((c) => ({ id: c.id, visible: c.style.display !== "none", lane: index })));
    }

    _applyLayouts(force = false) {
      if (!this._layoutRoots) return;
      const admin = !!(this._hass && this._hass.user && this._hass.user.is_admin);
      for (const [page, id] of Object.entries(this._layoutRoots)) {
        const root = this._$(id);
        if (!root) continue;
        const bar = root.querySelector(".layout-toolbar");
        if (bar) {
          const editing = admin && this._layoutEnabled && this._layoutEdit && page === this._view;
          bar.hidden = !editing;
          bar.style.display = editing ? "flex" : "none";
          for (const action of ["layoutshowall", "layoutreset"]) {
            const button = bar.querySelector('[data-act="' + action + '"]');
            if (button) button.hidden = !editing;
          }
        }
        const lanes = [...root.querySelectorAll(".lanes > section.lane")];
        const cards = [...root.querySelectorAll(".lanes > section.lane > .card")];
        const saved = this._layoutEnabled ? (this._layoutData && this._layoutData[page] || []) : (this._layoutDefaults[page] || []);
        const key = JSON.stringify(saved);
        if (force || root.dataset.layoutApplied !== key) {
          for (const item of saved) {
            if (!item || typeof item.id !== "string" || !lanes[item.lane]) continue;
            const card = cards.find((c) => c.id === item.id);
            if (card && card.parentElement !== lanes[item.lane]) lanes[item.lane].appendChild(card);
          }
          // Apply saved ordering within each lane exactly once per changed layout.
          for (const item of saved) {
            if (!item || !lanes[item.lane]) continue;
            const card = cards.find((c) => c.id === item.id);
            if (card && card.parentElement === lanes[item.lane]) lanes[item.lane].appendChild(card);
          }
          root.dataset.layoutApplied = key;
        }
        const visibility = new Map(saved.map((x) => [x.id, x.visible]));
        if (page === "security" && visibility.get("live") === false && this._liveCamKey) this._clearLive();
        for (const card of cards) {
          card.style.display = visibility.get(card.id) === false ? "none" : "";
          card.draggable = !!(admin && this._layoutEnabled && this._layoutEdit && this._view === page && card.style.display !== "none");
          card.querySelectorAll(":scope > .layout-card-tools").forEach((e) => e.remove());
          if (!admin || !this._layoutEnabled || !this._layoutEdit || this._view !== page || card.style.display === "none") continue;
          const tools = document.createElement("div");
          tools.className = "layout-card-tools";
          tools.style.cssText = "display:flex;gap:4px;justify-content:flex-end;padding:4px;background:rgba(0,0,0,.35);border-radius:8px";
          for (const [dir, label] of [["up", "↑"], ["down", "↓"], ["left", "←"], ["right", "→"]]) {
            const button = document.createElement("button");
            button.className = "btn sm ghost";
            button.dataset.act = "layoutmove";
            button.dataset.id = card.id;
            button.dataset.dir = dir;
            button.textContent = label;
            button.title = "Move card " + dir;
            tools.appendChild(button);
          }
          const hide = document.createElement("button");
          hide.className = "btn sm ghost";
          hide.dataset.act = "layouthide";
          hide.dataset.id = card.id;
          hide.textContent = "HIDE";
          tools.appendChild(hide);
          card.prepend(tools);
        }
      }
    }

    _layoutDragStart(event) {
      const page = this._layoutCurrent();
      if (!this._layoutEnabled || !this._layoutEdit || !this._hass.user?.is_admin || !page) return;
      const card = event.target.closest(".lanes > section.lane > .card");
      const root = this._$(this._layoutRoots[page]);
      if (!card || !root.contains(card) || !card.id) return;
      this._dragCard = { page, id: card.id };
      if (event.dataTransfer) {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", card.id);
      }
    }

    _layoutDragOver(event) {
      if (!this._dragCard || this._dragCard.page !== this._layoutCurrent()) return;
      const lane = event.target.closest(".lanes > section.lane");
      if (!lane || !this._$(this._layoutRoots[this._dragCard.page]).contains(lane)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
    }

    async _layoutDrop(event) {
      const drag = this._dragCard;
      this._dragCard = null;
      if (!drag || !this._layoutEnabled || !this._layoutEdit
          || !this._hass.user?.is_admin || drag.page !== this._layoutCurrent()) return;
      const root = this._$(this._layoutRoots[drag.page]);
      const lane = event.target.closest(".lanes > section.lane");
      if (!lane || !root.contains(lane)) return;
      const cards = [...root.querySelectorAll(".lanes > section.lane > .card")];
      const source = cards.find((c) => c.id === drag.id);
      if (!source) return;
      event.preventDefault();
      const before = event.target.closest(".card");
      if (before && before !== source && before.parentElement === lane) before.before(source);
      else lane.appendChild(source);
      const snapshot = this._layoutData[drag.page];
      this._layoutData[drag.page] = this._layoutRows(drag.page);
      try {
        const response = await this._hass.callWS({ type: "sentient/layout", action: "save", layout: this._layoutData });
        this._layoutData = response.layout || this._layoutData;
      } catch (error) {
        this._layoutData[drag.page] = snapshot;
        const message = root.querySelector("[data-layout-msg]");
        if (message) message.textContent = "SAVE FAILED · " + String(error.message || error);
      }
      this._applyLayouts(true);
    }

    async _layoutAction(act, id, direction) {
      const page = this._layoutCurrent();
      if (!page || !this._hass || !this._hass.user?.is_admin) return;
      if (act === "layoutenable") {
        const enabled = !this._layoutEnabled;
        try {
          const response = await this._hass.callWS({ type: "sentient/layout", action: "enable", enabled });
          this._layoutEnabled = response.enabled === true;
          this._layoutData = response.layout || {};
          this._layoutEdit = false;
          this._fitSoon();
          this._applyLayouts(true);
        } catch (error) {
          const root = this._$(this._layoutRoots[page]);
          const message = root && root.querySelector("[data-layout-msg]");
          if (message) message.textContent = "CHANGE FAILED — " + String(error.message || error);
        }
        return;
      }
      if (act === "layouttoggle") {  // DONE EDITING: the toolbar and card tools go away, the layout stays
        this._layoutEdit = false;
        this._fitSoon();
        this._applyLayouts();
        return;
      }
      if (!this._layoutEnabled || !this._layoutEdit) return;
      const root = this._$(this._layoutRoots[page]);
      const lanes = [...root.querySelectorAll(".lanes > section.lane")];
      const card = [...root.querySelectorAll(".lanes > section.lane > .card")].find((c) => c.id === id);
      if (act === "layoutreset") {
        const available = [...root.querySelectorAll(".lanes > section.lane > .card")];
        for (const item of this._layoutDefaults[page] || []) {
          const cardToRestore = available.find((c) => c.id === item.id);
          if (cardToRestore && lanes[item.lane]) lanes[item.lane].appendChild(cardToRestore);
        }
        delete this._layoutData[page];
        root.dataset.layoutApplied = "";
      } else if (act === "layoutshowall") {
        this._layoutData[page] = this._layoutRows(page).map((x) => ({ ...x, visible: true }));
      } else if (act === "layouthide" && card) {
        card.style.display = "none";
        this._layoutData[page] = this._layoutRows(page);
      } else if (act === "layoutmove" && card) {
        const lane = lanes.indexOf(card.parentElement);
        if (direction === "left" && lane > 0) lanes[lane - 1].appendChild(card);
        else if (direction === "right" && lane < lanes.length - 1) lanes[lane + 1].appendChild(card);
        else if (direction === "up" && card.previousElementSibling && card.previousElementSibling.classList.contains("card"))
          card.previousElementSibling.before(card);
        else if (direction === "down" && card.nextElementSibling && card.nextElementSibling.classList.contains("card"))
          card.nextElementSibling.after(card);
        this._layoutData[page] = this._layoutRows(page);
      } else return;
      try {
        const response = await this._hass.callWS({ type: "sentient/layout", action: "save", layout: this._layoutData });
        this._layoutData = response.layout || this._layoutData;
      } catch (error) {
        const bar = root.querySelector("[data-layout-msg]");
        if (bar) bar.textContent = "SAVE FAILED — " + String(error.message || error);
      }
      this._applyLayouts(true);
    }

    // ---------- overview ----------
    _render() {
      if (!this._hass || !this.shadowRoot) return;
      if (this._menu) this._menu.hass = this._hass;
      const R = (id) => this._$(id);
      const room = this._st("likely_room");
      const persona = this._attr("likely_room", "persona", "Sentient");
      R("ttl").textContent = String(persona).toUpperCase();
      if (this._view === "settings") {
        if (this._group === "motion" && !this._mlEdit && Date.now() - (this._mlAt || 0) > 10000) { this._mlAt = Date.now(); this._loadMotion(); }
        return;
      }

      R("hcore").hidden = !room;
      if (!room) {
        paint(R("hinfo"), `<div class="e">SENTIENT IS STARTING — OR ISN'T SET UP YET</div>`);
        return;
      }
      const scores = this._attr("likely_room", "scores", {});
      const top = Math.max(1, ...Object.values(scores));
      const bars = Object.entries(scores).slice(0, 5).map(([k, v]) =>
        `<div class="b"><span>${esc(k).toUpperCase()}</span><div><i style="width:${Math.round((v / top) * 100)}%"></i></div></div>`).join("");
      const st = (k) => (this._st(k) ? this._st(k).state : "—");
      const ai = ((this._st("mind") || {}).attributes || {}).ai || {};
      const aiTxt = ai.failing && ai.backup ? "USUAL AI DOWN · BACKUP ANSWERING" : ai.failing ? "AI NOT ANSWERING · PLAIN WORDS" : ai.capped ? "AI LIMIT REACHED · PLAIN WORDS" : `AI ${ai.today ?? this._attr("likely_room", "ai_checks_today", 0)}${ai.limit ? "/" + ai.limit : ""} TODAY`;
      const stat = (icon, n, l, go, act = "jump", cls = "") => `<${go ? "button" : "div"} class="sat${cls}"${go ? ` data-act="${act}" data-id="${esc(go)}"` : ""}><ha-icon icon="${icon}"></ha-icon><b class="n">${esc(n)}</b><span class="l">${l}</span></${go ? "button" : "div"}>`;
      const asleep = (this._st("house") || {}).state === "asleep", quiet = this._attr("likely_room", "quiet_hours");
      const now = new Date();
      paint(R("hinfo"), `<div class="hclk"><b>${now.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}</b><span>${esc(now.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long" }).toUpperCase())}</span></div>
        <div class="hst${ai.failing || ai.capped ? " warn" : ""}"><b><ha-icon icon="${asleep ? "mdi:weather-night" : quiet ? "mdi:volume-low" : "mdi:pulse"}"></ha-icon>${asleep ? "HOUSE ASLEEP" : quiet ? "QUIET HOURS" : "AWAKE"}</b><span>${aiTxt}</span></div>
        <div class="sats sl">${stat("mdi:brain", st("memories"), "MEMORIES", "memories", "goto")}${stat("mdi:calendar-sync", st("routines"), "ROUTINES", "house:rout")}${stat("mdi:creation-outline", ai.today ?? 0, ai.limit ? `AI TASKS / ${ai.limit}` : "AI TASKS")}</div>
        <div class="sats sr">${stat("mdi:eye-outline", st("watches"), "WATCHING", "overview:watch")}${stat("mdi:doorbell-video", st("visitors"), "VISITORS", "security:visit")}${stat("mdi:heart-pulse", st("health"), "PROBLEMS", "overview:health", "jump", +st("health") > 0 ? " warn" : "")}</div>
        <div class="hroom"><small>WHERE PEOPLE ARE</small><b>${esc(room.state)}</b><div class="rm">${bars || '<div class="b">NO RECENT MOTION</div>'}</div></div>
        <div class="modes">${this._modeChip("hush", "mdi:volume-off", "HUSH 1 HOUR", "HUSHED")}${this._modeChip("guest_mode", "mdi:account-multiple", "GUEST MODE", "GUESTS IN")}${this._holidayChip()}${this._showChips()}${this._chimeChip()}${(this._sc || []).map((r) => `<button class="mode run" data-act="scrun" data-id="${esc(r.id)}"><ha-icon icon="mdi:play-circle-outline"></ha-icon>${esc(r.name).toUpperCase()}</button>`).join("")}</div>`);
      this._drawDial();
      if (this._view === "overview") this._startCore();

      // when the AI keeps failing or today's calls are used up, say so plainly at the top
      const warn = ai.failing && ai.backup ? `<ha-icon icon="mdi:robot-confused-outline"></ha-icon><b>The usual AI isn't answering<small>The backup AI is answering background jobs until it's back</small></b>`
        : ai.failing ? `<ha-icon icon="mdi:robot-confused-outline"></ha-icon><b>The AI isn't answering right now<small>Remarks, camera looks and briefings use plain words until it's back${ai.last_error ? " · " + esc(String(ai.last_error).slice(0, 140)) : ""}</small></b>`
        : ai.capped ? `<ha-icon icon="mdi:counter"></ha-icon><b>Today's ${esc(String(ai.limit))} AI tasks are used up<small>Plain words until midnight · the limit is in Settings → Mind</small></b>` : "";
      for (const id of ["aiwarn", "aiwarn2"]) { R(id).hidden = !warn; paint(R(id), warn); }

      // what's new since the last update it was seen (loaded once; GOT IT hides it)
      if (this._newAt === undefined) {
        this._newAt = Date.now();
        this._hass.callWS({ type: "sentient/whats_new" }).then((r) => { this._new = r.releases || []; this._render(); }, () => { this._new = []; });
      }
      const news = this._new || [];
      R("whatsnew").hidden = !news.length;
      paint(R("whatsnew"), news.length ? this._h("WHAT'S NEW", esc(news[0].version)) + news.map((rel) => rel.items.map((t) => `<div class="r"><ha-icon icon="mdi:creation-outline"></ha-icon><b class="wrap">${esc(t)}</b></div>`).join("")).join("")
        + `<div class="row"><button class="btn sm" data-act="newseen">GOT IT</button></div>` : "");

      // suggestions: things it could use but isn't (refreshed every ten minutes; empty when turned off)
      if (!this._sugAt || Date.now() - this._sugAt > 600000) {
        this._sugAt = Date.now();
        this._hass.callWS({ type: "sentient/suggestions" }).then((r) => { this._sug = r.items || []; this._render(); }, () => { this._sug = []; });
      }
      const sug = this._sug || [];
      R("sug").hidden = !sug.length;
      paint(R("sug"), sug.length ? this._h("SUGGESTIONS", `${sug.length}`) + sug.map((s) => `<div class="r"><ha-icon icon="mdi:lightbulb-auto-outline"></ha-icon><b class="wrap">${esc(s.text)}</b>
          ${s.url ? `<a class="btn sm" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">HOW</a>` : `<button class="btn sm" data-act="sugyes" data-id="${esc(s.id)}">USE IT</button>`}<a class="x" data-act="sugno" data-id="${esc(s.id)}" title="Don't suggest again">✕</a></div>`).join("") : "");

      // the TODAY and COMING UP cards (refreshed every minute while the overview is open)
      if (this._view === "overview" && (!this._todayAt || Date.now() - this._todayAt > 60000)) this._loadToday();
      if (this._view === "overview" && (!this._dayAt || Date.now() - this._dayAt > 120000)) this._loadDay();
      // rooms at a glance (House tab) and the around-the-house card (overview), every 30 seconds while shown
      if ((this._view === "house" || this._view === "overview") && (!this._glAt || Date.now() - this._glAt > 30000)) this._loadGlance();
      // heating zones and schedule (refreshed every 30 seconds while the House tab is open)
      if (this._taskKey && this._taskScope() !== this._taskKey) {
        this._taskKey = this._taskRequest = null;
        this._taskRows = [];
        clearTimeout(this._taskPoll);
        this._drawTaskInbox();
      }
      if (this._view === "house" && (!this._heatAt || Date.now() - this._heatAt > 30000) && !this._heatEdit) this._loadHeat();
      // the real cameras (refreshed every minute)
      if (!this._camAt || Date.now() - this._camAt > 60000) {
        this._camAt = Date.now();
        this._hass.callWS({ type: "sentient/cameras" }).then((r) => { this._cams = r; this._drawCameras(); }, () => { this._cams = null; });
      }
      this._drawCameras();

      // clips watched as they happened (refreshed every two minutes; hidden when off and empty)
      if (!this._clipAt || Date.now() - this._clipAt > 120000) {
        this._clipAt = Date.now();
        this._hass.callWS({ type: "sentient/clips" }).then((r) => { this._clips = r; this._render(); }, () => { this._clips = null; });
      }
      const cl = this._clips || { on: false, items: [] };
      const clipIc = { delivery: "mdi:package-variant-closed", visitor: "mdi:account", household: "mdi:home-account", "passer-by": "mdi:walk", animal: "mdi:paw", vehicle: "mdi:car", suspicious: "mdi:alert-outline", nothing: "mdi:minus" };
      R("clipc").hidden = !cl.on && !(cl.items || []).length;
      paint(R("clipc"), this._h("CLIPS WATCHED", `${(cl.items || []).length}`) + ((cl.items || []).slice(0, 12).map((c) => `<div class="r"><ha-icon icon="${esc(clipIc[c.kind] || "mdi:filmstrip-box")}"></ha-icon><b class="wrap">${esc(c.local)} · ${esc(c.camera.replace(/_/g, " ").toUpperCase())} — ${esc(c.summary)}${c.whose ? ` <i>(probably ${esc(c.whose)})</i>` : ""}</b>${c.event_bound === true && c.clip === `/api/frigate/notifications/${encodeURIComponent(c.event)}/clip.mp4` ? `<button class="btn sm ghost" data-act="clip" data-id="${esc(c.clip)}" data-text="${esc(c.camera.replace(/_/g, " ").toUpperCase())} · ${esc(c.local)}">PLAY</button>` : ""}</div>`).join("")
        || `<div class="e">NOTHING WATCHED YET${Object.keys(cl.skipped || {}).length ? " · SKIPPED: " + Object.entries(cl.skipped).map(([k, v]) => `${v} ${esc(k).toUpperCase()}`).join(", ") : " · IT WRITES HERE WHEN THE CAMERAS SEE SOMEONE"}</div>`));

      // routines
      const routines = this._attr("routines", "routines", []);
      const on = routines.filter((r) => r.adopted).length;
      const gone = this._attr("routines", "deleted", []);
      const back = gone.length ? `<a class="lnk" data-act="unforget" data-text="Let ${gone.length} deleted routine${gone.length > 1 ? "s" : ""} be learned again?">${gone.length} DELETED · BRING BACK</a>` : "";
      paint(R("rout"), this._h("ROUTINES &amp; HABITS", `${on} AUTOMATED · ${routines.length} LEARNED`) + back +
        (routines.slice(0, 6).map((r) => {
          const tag = r.adopted ? "HOUSE DOES IT" : r.declined ? "DECLINED" : r.offered ? "OFFERED" : "LEARNED";
          const cls = r.adopted ? "on" : r.declined ? "off" : "";
          const ask = r.adopted ? `Stop the house doing: ${r.routine}` : `Let the house do this from now on: ${r.routine}`;
          return `<div class="r rtr ${cls}" data-act="adopt" data-id="${esc(r.id)}" data-text="${esc(ask)}"><ha-icon icon="${esc(r.adopted ? "mdi:robot-happy-outline" : "mdi:repeat")}"></ha-icon>
            <b class="wrap">${esc(r.routine)}<small>${esc(r.how_sure)}${r.proved && (!r.adopted || r.review_suggested) ? " · " + esc(r.proved) : ""} · tap to ${r.adopted ? "stop" : "let the house do it"}</small></b><s>${tag}</s><a class="x" data-act="unlearn" data-id="${esc(r.id)}" data-text="${esc(r.routine)}" title="Delete">✕</a></div>`;
        }).join("") || '<div class="e">NO ROUTINES LEARNED YET · CHECKED EACH NIGHT</div>'));

      // watches (left alone while a reminder is being typed)
      const act = this.shadowRoot.activeElement;
      const typing = act && act.closest && act.closest('form[data-form="remind"]');
      const watches = this._attr("watches", "watches", []);
      if (!typing) paint(R("watch"), this._h("WATCHES &amp; REMINDERS", `${watches.length} ACTIVE`) + (watches.map((w) => {
        const ic = w.kind === "reminder" ? "mdi:bell-ring-outline" : w.kind === "camera" ? "mdi:cctv" : "mdi:eye-outline";
        return `<div class="r"><ha-icon icon="${esc(ic)}"></ha-icon><b>${esc(w.what)}${w.spot ? " · " + esc(w.spot) : ""}${w.for_minutes ? " · for " + esc(w.for_minutes) + " min" : ""}${w.only_if ? " · if " + esc(w.only_if) : ""}${w.then ? " · then " + esc(w.then) : ""}</b><u>${left(w.ends, w.minutes_left)}</u>
          <a class="x" data-act="cancel" data-id="${esc(w.id)}" data-text="${esc(w.what)}" title="Cancel">✕</a></div>`;
      }).join("") || '<div class="e">NOTHING BEING WATCHED · SAY “KEEP AN EYE ON…”</div>')
        + `<form class="add" data-form="remind"><ha-icon icon="mdi:bell-plus-outline"></ha-icon><input name="msg" placeholder="Remind…, e.g. take the bins out" autocomplete="off">
            <input name="when" class="when" placeholder="20m · 1h · 18:30" autocomplete="off"><button class="btn sm" type="submit">SET</button></form>`);

      if (this._sc === undefined) { this._sc = null; this._loadShortcuts(); }
      if (ON_TABS[this._view] && this._hass.user && this._hass.user.is_admin && Date.now() - (this._mgrAt || 0) > 60000) {
        this._mgrAt = Date.now();
        const kinds = ON_TABS[this._view].filter((k) => ["alarms", "schedules", "autooff", "maintenance", "checks", "tidy"].includes(k));
        Promise.all([
          ...kinds.map((k) => this._loadItems(k)),
          ...(ON_TABS[this._view].includes("spots") ? [this._loadSpots()] : []),
          ...(ON_TABS[this._view].includes("mutes") ? [this._loadMutes(true)] : []),
          ...(ON_TABS[this._view].includes("games") ? [this._hass.callWS({ type: "sentient/games" }).then((r) => { this._games = r; }, () => {})] : []),
          ...(!this._settings ? [this._hass.callWS({ type: "sentient/settings", language: this._hass.language }).then((r) => { this._settings = r; this._settingsErr = null; }, (e) => { this._settingsErr = e.message || String(e); })] : []),
        ]).then(() => this._drawManage());
      }
      if (this._view === "mind" && Date.now() - (this._pplAt || 0) > 60000) { this._pplAt = Date.now(); this._loadPeople(); }
      if (ON_TABS[this._view]) this._drawManage();

      // energy (every 10 minutes)
      if (Date.now() - (this._enAt || 0) > 600000) {
        this._enAt = Date.now();
        this._hass.callWS({ type: "sentient/energy" }).then((r) => { this._en = r; this._drawEnergy(); }, () => {});
      }
      this._drawEnergy();

      // water, gas and heat (every 10 minutes)
      if (Date.now() - (this._mtrAt || 0) > 600000) {
        this._mtrAt = Date.now();
        this._hass.callWS({ type: "sentient/meters" }).then((r) => { this._mtr = r; this._drawMeters(); }, () => {});
      }
      this._drawMeters();

      // heating & night watch (every 5 minutes)
      if (Date.now() - (this._insAt || 0) > 300000) {
        this._insAt = Date.now();
        this._hass.callWS({ type: "sentient/insights" }).then((r) => { this._ins = r; this._drawInsights(); }, () => {});
      }
      this._drawInsights();

      this._drawSecurity();

      // motion lights
      if (Date.now() - (this._mlAt || 0) > 20000) { this._mlAt = Date.now(); this._loadMotion(); }
      this._drawMlCard();

      // house health
      const issues = this._attr("health", "issues", []), updates = this._attr("health", "updates", []);
      const ago = (t) => t ? (Date.now() - new Date(t) > 864e5 ? day(t) : hm(t)) : "";
      // "Stop flagging": an unplugged or retired device goes on House health's ignore list (undo in Settings)
      // (not on a hub row: ignoring a hub would list each of its devices on its own instead)
      const stop = (i) => i.device_id && !i.with && this._hass.user && this._hass.user.is_admin
        ? `<button class="hx" data-act="hignore" data-id="${esc(i.device_id)}" data-name="${esc(i.device || i.name)}" title="Stop flagging ${esc(i.device || i.name)}" aria-label="Stop flagging ${esc(i.device || i.name)}"><ha-icon icon="mdi:bell-off-outline"></ha-icon></button>` : "";
      // ✕ clears one problem until it goes away by itself (it shows again if it comes back)
      const clear = (i) => this._hass.user && this._hass.user.is_admin
        ? `<button class="hx" data-act="hclear" data-id="${esc(i.kind + ":" + i.name)}" title="Clear this problem" aria-label="Clear this problem"><ha-icon icon="mdi:close"></ha-icon></button>` : "";
      const healthRows = issues.slice(0, 6).map((i) => (i.kind === "offline"
        ? `<div class="r bad"><ha-icon icon="mdi:lan-disconnect"></ha-icon><b>${esc(i.name)}${i.with ? `<small>${esc(sentence(i.with === 1 ? "and {a} of its device" : "and {a} of its devices", i.with))}</small>` : ""}${i.why ? `<small>${esc(i.why)}</small>` : ""}</b><u>OFFLINE${i.since ? " · " + ago(i.since) : ""}</u>${stop(i)}</div>`
        : i.kind === "ai" ? `<div class="r bad"><ha-icon icon="mdi:robot-confused-outline"></ha-icon><b title="${esc(i.detail || "")}">The AI isn't answering</b><u>PLAIN WORDS</u></div>`
        : i.kind === "limit" ? `<div class="r warn"><ha-icon icon="mdi:counter"></ha-icon><b>Today's AI tasks are used up</b><u>${esc(i.level)} · PLAIN WORDS</u></div>`
        : i.kind === "speaker" ? `<div class="r bad"><ha-icon icon="mdi:speaker-off"></ha-icon><b title="${esc(i.detail || "")}">Couldn't speak on ${esc(i.name)}</b><u>${ago(i.since)}</u></div>`
        : ["wear", "fight", "frozen", "snapshot_failed", "hidden_camera"].includes(i.kind) ? `<div class="r warn"><ha-icon icon="${esc(i.kind === "fight" ? "mdi:sword-cross" : ["frozen", "snapshot_failed", "hidden_camera"].includes(i.kind) ? "mdi:cctv-off" : "mdi:wrench-clock")}"></ha-icon><b class="wrap">${esc(i.text)}</b>${stop(i)}</div>`
        : i.kind === "duplicate" ? `<div class="r warn"><ha-icon icon="mdi:content-duplicate"></ha-icon><b class="wrap">${esc(i.text)}</b>${this._hass.user && this._hass.user.is_admin ? `<button class="hx" data-act="hdupe" data-id="${esc(i.device_id)}" data-name="${esc(i.name)}" title="Disable the empty copy" aria-label="Disable the empty copy of ${esc(i.name)}"><ha-icon icon="mdi:eye-off-outline"></ha-icon></button>` : ""}</div>`
        : i.kind === "stuck" ? `<div class="r warn"><ha-icon icon="mdi:motion-sensor-off"></ha-icon><b>${esc(i.name)}</b><u>${i.on ? "STUCK ON" : "NOTHING SINCE " + ago(i.since)}</u></div>`
        : i.kind === "wiring" ? `<div class="r warn"><ha-icon icon="mdi:link-variant-off"></ha-icon><b class="wrap">${esc(i.name)}</b><u>${i.gone ? "NO LONGER EXISTS" : "OFFLINE"}</u></div>`
        : i.text ? `<div class="r warn"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><b class="wrap">${esc(i.text)}${i.kind === "voice" ? voiceMissDetail(i.miss_evidence) : ""}</b></div>`
        : `<div class="r warn"><ha-icon icon="mdi:battery-alert-variant-outline"></ha-icon><b>${esc(i.name)}</b><u>${i.level == null ? "LOW" : i.level + "%"}</u></div>`).replace(/<\/div>$/, `${clear(i)}</div>`)).join("")
        + (updates.length ? `<div class="r"><ha-icon icon="mdi:package-up"></ha-icon><b>${updates.length} update${updates.length > 1 ? "s" : ""} waiting · ${esc(updates.slice(0, 3).join(", "))}</b></div>` : "");
      // the explained score (Settings → House health), when it's on: every point taken off names its cause and fix
      const sc = this._attr("health", "score", null);
      const loads = (sc?.load || []).map(healthLoad);
      const taken = sc ? [...(sc.neglect || []), ...loads] : [];
      const missing = sc?.not_measured || [];
      const staleLoad = loads.some((d) => d.stale) || missing.some((label) =>
        label === "processor (last reported reading is stale)" || label === "memory (last reported reading is stale)");
      const loadLabel = staleLoad ? T("last reported load −{a}") : T("load right now −{a}");
      const scoreBlock = sc ? `<details class="hscore"><summary data-no-i18n>${esc(sentence(T("Health score {a}"), sc.score))} · ${esc(sentence(T("neglect −{a}"), sc.neglect_points || 0))} · ${esc(sentence(loadLabel, sc.load_points || 0))}</summary>${taken.map((d) => `<div class="r ${["processor", "memory"].includes(d.kind) ? "" : "warn"}"><b class="wrap" data-no-i18n>−${esc(d.points)} ${esc(d.cause)}<small>${esc(d.fix)}</small></b></div>`).join("") || `<div class="e">${esc(sentence("Nothing taken off"))}</div>`}${missing.length ? `<small class="hsn" data-no-i18n>${esc(sentence(T("Not measured: {a}"), missing.map(healthMissing).join(", ")))}</small>` : ""}</details>` : "";
      const batteryPlan = this._hass.user?.is_admin && !this._st("mind")?.attributes?.guest_mode
        && this._st("guest_mode")?.state !== "on" ? this._batteryPlanning(this._mindDetails?.battery_planning)
          + this._dropoutPlanning(this._mindDetails?.dropout_planning) : "";
      paint(R("health"), this._h("HOUSE HEALTH", issues.length ? `${issues.length} PROBLEM${issues.length > 1 ? "S" : ""}` : "ALL GOOD")
        + scoreBlock + (healthRows || '<div class="e">EVERYTHING ONLINE · BATTERIES FINE</div>') + batteryPlan);

      // mind: what it's thinking, wondering, waiting to check and pass on
      const mindState = this._st("mind");
      const mindAttrs = mindState?.attributes || {};
      const guest = mindAttrs.guest_mode || this._st("guest_mode")?.state === "on";
      const privateDetails = !guest && this._hass.user?.is_admin;
      // refetched when the sensor changes, and at most once a minute while one of these pages is open (the sensor
      // no longer changes every minute by itself)
      const stamp = `${mindState?.last_updated || ""}:${privateDetails ? "private" : "public"}:${Math.floor(Date.now() / 60000)}`;
      if (this._mindDetailsScope !== privateDetails) {
        this._mindDetails = null;
        this._mindDetailsScope = privateDetails;
      }
      if (this._mindDetailsStamp !== stamp && ["overview", "mind", "security"].includes(this._view)) {
        this._mindDetailsStamp = stamp;
        this._hass.callWS({ type: "sentient/mind/details" }).then((details) => {
          if (this._mindDetailsStamp !== stamp) return;
          this._mindDetails = details;
          this._render();
        }, () => { this._mindDetails = null; });  // older versions publish the data on the sensor
      }
      const mind = { ...mindAttrs, ...this._mindDetails };
      if (!privateDetails) {
        for (const key of ["speech_deliveries", "voice_timings", "voice_sessions", "conversation_diagnostics", "recent_conversations"]) delete mind[key];
        mind.self_test = (this._mindDetails && this._mindDetails.self_test) || mindAttrs.self_test;
      }
      if (guest) {
        delete mind.self_test;
        delete mind.reliability;
      }
      const fresh = mind.last_reflection && Date.now() - new Date(mind.last_reflection) < 16 * 3600e3;
      const voiceCheckRow = mind.live_voice_check_enabled === false ? "" : this._voiceCheckRow(mind.voice_check);
      const updateRow = this._updateRow(mind.sentient_updates);
      const deliveryRows = (mind.speech_deliveries || []).slice(0, 10).map((d) => `<div class="r"><ha-icon icon="mdi:speaker-multiple"></ha-icon><b class="wrap">Announcement delivery<details><summary>${d.message ? esc(d.message) : "Announcement delivery"}</summary>${d.results.map((r) => `<small>${esc(this._hass.states[r.entity_id]?.attributes?.friendly_name || r.entity_id)} · ${esc(r.status.replaceAll("_", " "))}${r.stage ? " · " + esc(r.stage.replaceAll("_", " ")) : ""}${r.service ? " · " + esc(r.service) : ""}${r.duration_ms != null ? " · " + esc(r.duration_ms) + " ms" : ""}${r.error ? " · " + esc(r.error) : ""}</small>`).join("")}<small>${esc(d.note)}</small></details></b><u>${hm(d.time)}</u></div>`).join("");
      const hybrid = privateDetails ? mind.hybrid_ai : null;
      const hybridRows = hybrid ? (hybrid.providers || []).map((item) =>
        `<div class="r"><ha-icon icon="mdi:chart-line"></ha-icon><b class="wrap">${esc(item.provider)} · ${esc(item.language)}
          <small>${esc(item.verified)}/${esc(item.calls)} · ${esc(item.p95_ms)} ms</small></b></div>`).join("") : "";
      const routed = hybrid?.latest;
      const hybridLatest = routed ? `<div class="r"><ha-icon icon="mdi:robot-outline"></ha-icon><b class="wrap">
        ${esc(T(routed.job))} · ${esc(routed.provider || "AI Task")} · ${esc(routed.latency_ms)} ms
        <small>${routed.verified ? "✓" : esc(T("Not verified"))} · ${esc(sentence(T("{a} calls · {b} tools"), routed.calls, routed.tools))}</small>
        <small>${esc(sentence(T("Estimated cost {a} · billed cost unknown"), routed.estimated_cost ?? "—"))}</small>
        </b></div>` : "";
      const voiceRows = [
        voiceCheckRow,
        this._speakerRunsRow(mind.voice_runs),
        ...(mind.voice_timing_enabled && (mind.conversation_quality || {}).turns ? [(() => {
          const q = mind.conversation_quality, pct = (r) => r == null ? "" : ` (${Math.round(r * 100)}%)`;
          const speed = q.speed || {}, dispatch = speed.dispatch;
          const speedLine = (template, ...values) => `<small>${esc(sentence(template, ...values))}</small>`;
          const dispatchRows = dispatch ?
            speedLine("Observed dispatches: {a}/{b} turns measured · {c} without a non-native agent or AI task", dispatch.turns, dispatch.total_turns, dispatch.without_ai_dispatch) +
            speedLine("Agent attempts: {a} main · {b} backup · {c} native Home Assistant included · {d} AI-task attempts (not API requests)", dispatch.main_attempts, dispatch.backup_attempts, dispatch.native_attempts, dispatch.ai_task_attempts) +
            (dispatch.without_ms != null || dispatch.with_ms != null ? speedLine("Typical completed turn: {a} ms without these AI dispatches · {b} ms with them", dispatch.without_ms ?? "—", dispatch.with_ms ?? "—") : "") +
            (dispatch.input_possible ? speedLine("HA input: {a}/{b} non-native attempts measured · {c} complete turns", dispatch.input_samples, dispatch.input_possible, dispatch.complete_input_turns) : "") :
            speedLine("Observed dispatches: {a}/{b} turns measured · {c} without a non-native agent or AI task", 0, q.turns, "—");
          const inputRows = dispatch?.system_chars != null ? speedLine("Typical complete turn: {a} system text characters · {b} chat text characters · about {c} tool schema characters (not tokens or billing; excludes tool results and media)", dispatch.system_chars, dispatch.chat_chars, dispatch.schema_chars) :
            speed.prompt_chars != null ? speedLine("Sentient API only: {a} prompt characters · about {b} tool schema characters", speed.prompt_chars, speed.tool_chars ?? "—") : "";
          return `<div class="r"><ha-icon icon="mdi:chat-processing-outline"></ha-icon><b class="wrap">How conversations go<small>${esc(q.turns)} turns · ${esc(q.follow_ups)} follow-ups, ${esc(q.carried_on)} carried on from the last one · ${esc(q.follow_ups_needing_clarification)} needed asking which${esc(pct(q.clarification_rate))} · ${esc(q.answers_corrected)} answers corrected${esc(pct(q.correction_rate))}${q.misheard ? " · " + esc(q.misheard) + " half-heard, asked again" : ""}${q.median_ms != null ? " · typically " + esc(q.median_ms) + " ms" : ""}${q.speed && q.speed.prompt_same != null ? " · " + esc(Math.round(q.speed.prompt_same * 100)) + "% of the prompt opening matched on comparable turns (not a cache hit measure)" : ""}</small>${dispatchRows}${inputRows}</b><u>MEASURED</u></div>`
            + (q.memory && q.memory.turns_with_memories ? `<div class="r"><ha-icon icon="mdi:brain"></ha-icon><b class="wrap">Memory word-match indicators<small>${esc(q.memory.turns_with_one_on_topic)} times a memory given to the voice was on the subject asked, ${esc(q.memory.turns_using_one)} times some memory words appeared in the answer${q.memory.use_rate != null ? ` (${Math.round(q.memory.use_rate * 100)}%)` : ""} · searched for more ${esc(q.memory.had_to_search)} times · corrected ${esc(q.memory.corrected)} times · word overlap is not proof of correct recall</small></b><u>INDICATOR</u></div>` : "");
        })()] : []),
        ...(mind.voice_timing_enabled ? (mind.voice_timings || []).slice(0, 5).map((t) => `<div class="r"><ha-icon icon="mdi:timer-outline"></ha-icon><b class="wrap">Voice response · ${esc(t.total_ms)} ms<small>${esc(t.outcome)} · ${t.listen ? "LISTEN" : "STOP"}</small><details><summary>Where time went</summary>${Object.entries(t.stages_ms || {}).map(([k,v]) => `<small>${esc(k.replaceAll("_", " "))}: ${esc(v)} ms</small>`).join("")}<small>Stages can overlap. Agent time includes tools. Microphone capture and final pipeline TTS/playback are not measured.</small></details></b><u>${hm(t.time)}</u></div>`) : []),
        ...(mind.voice_sessions || []).map((s) => `<div class="r"><ha-icon icon="mdi:account-voice"></ha-icon><b class="wrap">${esc(s.pending_action || s.goal || s.topic || "Voice session")}${s.unanswered_question ? " · " + esc(s.unanswered_question) : ""}<small>${esc((s.listen_reason || "").replaceAll("_", " "))}${s.missing_detail ? " · " + esc(s.missing_detail) : ""}</small></b><u>${esc(s.state.replaceAll("_", " "))}${s.undo_available ? " · UNDO AVAILABLE" : ""}</u></div>`),
        ...(mind.conversation_diagnostics || []).slice(0, 8).map((d) => `<div class="r"><ha-icon icon="mdi:message-text-clock"></ha-icon><b class="wrap">${esc(d.request)}<details><summary>Exchange details</summary><small>REPLY · ${esc(d.reply)}</small></details><small>GOAL · ${esc(d.goal || "Unspecified")} · DEVICES · ${esc((d.entities || []).join(", ") || "None selected")}</small><small>${esc((d.reason || "").replaceAll("_", " "))}</small></b><u>${d.listen ? "LISTEN" : "STOP"} · ${hm(d.time)}</u></div>`),
      ].join("");
      const reviewControls = !!(this._hass.user?.is_admin && !this._st("guest_mode")?.state?.includes("on"));
      // the camera events behind each incident, so its card can show the picture, the camera and what was seen
      const seen = new Map();
      for (const v of mind.security_visits || []) for (const id of v.ids || []) seen.set(id, v);
      for (const e of mind.security_events || []) if (!seen.has(e.id)) seen.set(e.id, { ...e, labels: [e.label], ids: [e.id] });
      const camName = (src) => this._hass.states?.[src]?.attributes?.friendly_name || String(src).replace(/^[a-z_]+\./, "").replace(/_/g, " ");
      const meaning = { observed: "One report so far", investigating: "More than one camera or sensor, or at night",
        "likely household": "Probably someone from the house", concerning: "Worth a look: an alert while you were out or the alarm was set, or someone stayed a while",
        resolved: "Nothing new for half an hour" };
      this._incidentEvents = new Set();
      const incidentRow = (i) => {
        const ids = i.evidence.map((e) => e.event_id).filter(Boolean);
        ids.forEach((id) => this._incidentEvents.add(id));
        const linked = ids.map((id) => seen.get(id)).filter(Boolean);
        const pic = linked.find((v) => v.snapshot)?.snapshot;
        const labels = [...new Set(linked.flatMap((v) => v.labels || []))];
        const zones = [...new Set(linked.flatMap((v) => v.zones || []))].map((z) => String(z).replace(/_/g, " "));
        const others = i.evidence.filter((e) => !e.event_id).map((e) => e.text);
        const title = [i.sources.map(camName).join(" + "), labels.join(", ")].filter(Boolean).join(" · ") || i.evidence.slice(-1)[0]?.text || "Security incident";
        const answer = this._incidentReviewReply?.id === i.id ? this._incidentReviewReply : null;
        const buttons = !reviewControls ? "" : i.reviewed
          ? `<div><button class="btn sm ghost" data-act="incidentreview" data-id="${esc(i.id)}" data-value="clear">UNDO</button></div>`
          : `<small>What was it?</small><div>${[["household", "ONE OF US"], ["visitor", "A VISITOR"], ["false_detection", "NOTHING / AN ANIMAL"],
              ["concerning", "WORRYING"], ["unresolved", "NOT SURE"]].map(([value, label]) =>
              `<button class="btn sm ghost" ${this._incidentReviewSaving === i.id ? "disabled" : ""} data-act="incidentreview" data-id="${esc(i.id)}" data-value="${value}">${label}</button>`).join("")}</div>`;
        const stage = i.stage ? `<small>${esc(i.stage.toUpperCase())} · ${esc(meaning[i.stage] || i.stage_why || "")}${i.stage_by && i.stage_by !== "rules" ? " · DECIDED BY THE COGNITIVE CORE" : ""}${i.rules_stage && i.rules_stage !== i.stage ? " · RULES SAID " + esc(i.rules_stage.toUpperCase()) : ""}</small>` : "";
        const picture = pic ? `<a class="evthumb" data-act="clip" data-kind="picture" data-id="${esc(pic)}" data-text="${esc(title.toUpperCase())}" aria-label="${esc(T("Show the picture"))}"><img loading="lazy" alt="" src="${esc(pic)}"></a>` : '<ha-icon icon="mdi:shield-search"></ha-icon>';
        return `<div class="r ev">${picture}<b class="wrap">${esc(title.toUpperCase())}${zones.length ? `<small>In ${esc(zones.join(", "))}</small>` : ""}${others.length ? `<small>${esc(others.slice(-2).join(" · "))}</small>` : ""}${stage}${i.reviewed ? '<small role="status">Reviewed</small>' : ""}<details><summary>What was recorded</summary>${i.evidence.map((e) => `<small>${esc(hm(e.time))} · ${esc(e.text)}</small>`).join("")}<small>${esc(i.link)}</small></details>${buttons}${privateDetails ? `<button class="btn sm ghost" data-act="incidentcontext" data-id="${esc(i.id)}">REVIEW TIMELINE</button>` : ""}${answer ? `<small role="status">${esc(answer.message)}</small>` : ""}</b><u>${hm(i.start)}</u></div>`;
      };
      // reviewed incidents fold away, so what's left is what still needs a look
      const incidents = (mind.security_incidents || []).slice(0, 6);
      const reviewedIncidents = incidents.filter((i) => i.reviewed);
      const incidentRows = incidents.filter((i) => !i.reviewed).map(incidentRow).join("")
        + (reviewedIncidents.length ? this._fold("incidents", `REVIEWED INCIDENTS (${reviewedIncidents.length})`, reviewedIncidents.map(incidentRow).join("")) : "");
      // whether the cognitive core decides incident stages yet, and what it still needs (Settings → Safety)
      const auth = mind.cognitive_authority || {};
      const judged = (who) => who ? `${who.agreed}/${who.household} household right, ${who.false_household}/${who.others} others wrongly household, ${who.missed} threats called less serious` : "";
      const authScores = auth.compared && auth.compared.core && (auth.compared.core.household || auth.compared.core.others)
        ? `<small>CORE: ${esc(judged(auth.compared.core))}${auth.compared.rules ? ` · RULES: ${esc(judged(auth.compared.rules))}` : ""}</small>` : "";
      const hu = auth.heads_up || {};
      const authRow = auth.switched_on && incidentRows ? `<div class="r"><ha-icon icon="mdi:head-cog-outline"></ha-icon><b class="wrap">${auth.deciding
        ? "The cognitive core decides incident stages"
        : "The cognitive core isn't deciding yet"}<small>${esc(auth.deciding ? "Your reviews show it gets each kind of incident right. It never changes an alert." : (auth.why || []).join(" · "))}</small>${authScores}${hu.switched_on ? `<small>NIGHT HEADS-UPS: ${esc(hu.deciding ? "left unsaid when it's sure it's someone from the house" : "said as usual — " + (hu.why || []).join(" · "))}</small>` : ""}</b><u>${auth.deciding ? "DECIDING" : "LEARNING"}</u></div>` : "";
      if (!privateDetails || !mind.route_learning_enabled || this._routeReviewUser !== this._hass.user?.id) {
        this._routeReview = this._routeReviewError = null;
      }
      const routeRows = privateDetails && mind.route_learning_enabled ? this._routeReviewRows() : "";
      const incidentList = routeRows + (incidentRows ? authRow + incidentRows + this._securityEventRows(mind) : this._securityEventRows(mind));
      const thinkList = [
        ...(fresh ? (mind.thoughts || []) : []).map((t) => `<div class="r"><ha-icon icon="mdi:lightbulb-on-outline"></ha-icon><b>${esc(t)}</b><u>OVERNIGHT</u></div>`),
        ...(mind.wondering || []).map((q) => `<div class="r"><ha-icon icon="mdi:help-circle-outline"></ha-icon><b>${esc(q)}</b>
          <button class="btn sm ghost" data-act="wonderask">ASK</button><a class="x" data-act="wonderx" data-text="${esc(q)}" title="Don't ask">✕</a></div>`),
        ...(mind.follow_ups || []).map((f) => `<div class="r"><ha-icon icon="mdi:sync"></ha-icon><b>Check back: ${esc(f.about)}</b><u>${esc(f.at)}</u>
          <a class="x" data-act="fux" data-id="${esc(f.id)}" data-text="${esc(f.about)}" title="Cancel">✕</a></div>`),
        ...(mind.to_pass_on || []).map((t) => `<div class="r dim"><ha-icon icon="mdi:account-arrow-right-outline"></ha-icon><b>${esc(t)}</b><u>TO PASS ON</u></div>`),
        ...(mind.lessons || []).slice(-2).map((t) => `<div class="r dim"><ha-icon icon="mdi:school-outline"></ha-icon><b>${esc(t)}</b><u>LESSON</u></div>`),
        ...(mind.recent_conversations || []).slice(0, 3).map((c) => `<div class="r dim"><ha-icon icon="mdi:chat-outline"></ha-icon>
          <b>${esc(((c.conversation || [])[0] || "").replace(/^They: /, ""))}</b><u>${esc(String(c.when || "").split(" ").pop())}${c.room ? " · " + esc(c.room).toUpperCase() : ""}</u></div>`),
      ];
      const mindRows = thinkList.join("");
      const mindCount = (mind.wondering || []).length + (mind.follow_ups || []).length;
      // the last hour, on request: straight from the timeline, no AI
      const lastHour = this._lh ? (this._lh.length ? this._lh.map((i) => `<div class="r dim"><ha-icon icon="mdi:clock-outline"></ha-icon>
          <b>${esc(i.text)}</b><u>${hm(i.time)}</u></div>`).join("") : '<div class="e">NOTHING IN THE LAST HOUR</div>') : "";
      const mindTitle = mindCount ? `${mindCount} ON ITS MIND` : `${this._st("mind") ? this._st("mind").state : 0} TALKS TODAY`;
      const meter = (top) => {
        if (!ai.by_purpose) return "";
        const cost = ai.cost_today;
        const usage = ai.routing_usage;
        const recent = usage?.last_7_days;
        const parts = [
          ai.limit ? sentence("AI {a} OF {b} TODAY", ai.today, ai.limit) : sentence("AI {a} TODAY", ai.today),
          ...Object.entries(ai.by_purpose).slice(0, top).map(([purpose, count]) => Object.hasOwn(AI_PURPOSE_COUNTS, purpose)
            ? sentence(AI_PURPOSE_COUNTS[purpose], count) : `${purpose.toUpperCase()} ${count}`),
          ai.average_per_day != null ? sentence("USUALLY {a}/DAY", ai.average_per_day) : "",
          ai.service_attempts_today == null ? "" : sentence(
            ai.retry_attempts_today === 1 ? "{a} SERVICE ATTEMPTS ({b} RETRY)" : "{a} SERVICE ATTEMPTS ({b} RETRIES)",
            ai.service_attempts_today, ai.retry_attempts_today || 0),
          cost?.estimated_attempts ? sentence("Estimated AI cost {a} for {b} attempts", cost.estimated_cost, cost.estimated_attempts) : "",
          cost?.unknown_attempts ? sentence("AI attempts with unknown cost {a}", cost.unknown_attempts) : "",
          top > 3 && recent && (ai.routing?.enabled || recent.replaced || recent.trial_calls) ?
            sentence("Usual AI requests replaced: {a} today, {b} in 7 days ({c} zero-estimate); {d} extra trial calls in 7 days. Billing unknown.",
              usage.today.replaced, recent.replaced, recent.zero_estimate_replacements, recent.trial_calls) : "",
          top > 3 && recent && (recent.ordinary_trial_family || recent.ordinary_media || recent.ordinary_other) ?
            sentence(T("Ordinary AI responses in 7 days: {a} trial-family text, {b} media, {c} other; {d} trial-family responses without an active trial profile."),
              recent.ordinary_trial_family || 0, recent.ordinary_media || 0, recent.ordinary_other || 0,
              recent.ordinary_without_trial_profile || 0) : "",
        ];
        return `<div class="hint meter">${esc(parts.filter(Boolean).join(" · "))}</div>`;
      };
      // the overview keeps a short summary; everything else lives on the MIND tab
      paint(R("mind"), this._h("MIND", mindTitle)
        + (thinkList.slice(0, 4).join("") || '<div class="e">NOTHING ON ITS MIND · THINKS IT OVER EACH NIGHT</div>')
        + `<div class="row lh"><button class="btn sm ghost" data-act="openmind"><ha-icon icon="mdi:head-lightbulb-outline"></ha-icon> OPEN MIND ›</button></div>`
        + meter(3));
      paint(R("mthink"), this._h("ON ITS MIND", mindTitle)
        + this._batteryPlanning(privateDetails ? mind.battery_planning : null)
        + this._dropoutPlanning(privateDetails ? mind.dropout_planning : null)
        + (mindRows || '<div class="e">NOTHING ON ITS MIND · THINKS IT OVER EACH NIGHT</div>')
        + `<div class="row lh"><button class="btn sm ghost" data-act="lasthour"><ha-icon icon="mdi:history"></ha-icon> ${this._lh ? "HIDE THE LAST HOUR" : "WHAT HAPPENED THIS LAST HOUR?"}</button></div>`
        + lastHour + meter(12));
      paint(R("mvoice"), this._h("VOICE", (mind.voice_sessions || []).length ? `${mind.voice_sessions.length} TALKING` : "")
        + hybridLatest + hybridRows
        + (voiceRows || '<div class="e">NO RECENT VOICE CONVERSATIONS · TURN ON CONVERSATION SESSIONS IN SETTINGS → VOICE TO SEE THEM HERE</div>'));
      const rel = mind.reliability || {}, quiz = mind.self_test || {};
      R("mquiz").hidden = !quiz.total;
      paint(R("mquiz"), quiz.total ? this._questionsCard(quiz) : "");
      R("mrel").hidden = !rel.enabled;
      paint(R("mrel"), rel.enabled ? this._reliabilityCard(rel) + this._voiceReplay(privateDetails ? mind.voice_replay : null) : "");
      const roomRules = (mind.announcement_room_rules || []).filter((rule) => rule.areas.length);
      paint(R("mdeliv"), this._h("SPEAKER DELIVERIES", (mind.speech_deliveries || []).length ? `${mind.speech_deliveries.length} RECENT` : "")
        + (deliveryRows || '<div class="e">NO RECENT ANNOUNCEMENTS · OR DELIVERY HISTORY IS OFF IN SETTINGS → VOICE</div>')
        + (roomRules.length ? this._h(esc(T("Announcement room exclusions")), "") + roomRules.map((rule) =>
          `<div class="r"><ha-icon icon="mdi:volume-off"></ha-icon><b class="wrap">${esc(rule.announcement)}<small>${esc(rule.areas.join(", "))}</small></b></div>`
        ).join("") : ""));
      R("minc").hidden = !incidentList;
      paint(R("minc"), incidentList ? this._h("EVENT DETAILS", "") + incidentList : "");
      if (this._view === "security") {
        this._drawLive(mind); this._drawSecTimeline(mind); this._drawSnaps(mind);
        const scope = this._innerScope();
        if (scope.guest || !this._hass.user?.is_admin
            || (this._labelScope && scope.key !== this._labelScope)) this._clearFrigateLabels();
        if (Date.now() - (this._frigateHealthAt || 0) > 15000) this._loadFrigateHealth();
      }
      R("mupd").hidden = !updateRow;
      paint(R("mupd"), updateRow ? this._h("UPDATES", "") + updateRow : "");
      const paired = privateDetails ? mind.learning_effectiveness?.before_after_comparison : null;
      R("mpairedtest").hidden = paired?.metric !== "paired_selftest_pass_fraction";
      paint(R("mpairedtest"), paired?.metric === "paired_selftest_pass_fraction" ? this._pairedSelfTest(paired) : "");
      const reflexes = privateDetails && mind.shadow_reflexes;
      R("mreflex").hidden = !reflexes;
      const eligibility = reflexes?.eligibility, details = reflexes?.details;
      const detailCount = (...keys) => keys.reduce((total, key) => total + (Number.isSafeInteger(details?.[key]) && details[key] >= 0 ? details[key] : 0), 0);
      const detailRows = details ?
        `<small>${esc(sentence("New checks: {a} already handled locally · {b} busy", detailCount("local_known_off"), detailCount("busy")))}</small>` +
        `<small>${esc(sentence("Skipped wording: {a} questions, timed or long · {b} negated or combined · {c} not a clear off request", detailCount("question_or_length"), detailCount("negated_or_combined"), detailCount("not_off_request")))}</small>` +
        `<small>${esc(sentence("Unsupported details: {a} provider retry or fallback · {b} extra or unknown tool · {c} service, target or dispatch mismatch · {d} extra device change", detailCount("provider_fallback", "provider_repeated"), detailCount("multiple_tools", "unsupported_tool"), detailCount("unsupported_service", "invalid_target", "wrong_target", "multiple_dispatches", "wrapper_mismatch"), detailCount("additional_state_change")))}</small>` : "";
      paint(R("mreflex"), reflexes ? this._h("REFLEXES", "LEARNING ONLY") +
        `<div class="r"><ha-icon icon="mdi:flash-outline"></ha-icon><b class="wrap">${esc(sentence("{a} learned · {b} would have matched · {c} agreed", reflexes.learned, reflexes.would_match, reflexes.agreed))}</b></div>` +
        (eligibility ? `<div class="r"><ha-icon icon="mdi:clipboard-check-outline"></ha-icon><b class="wrap">${esc(sentence("AI-path checks since reset: {a} verified receipts · {b} waiting for correction window", eligibility.verified, reflexes.pending))}<small>${esc(sentence("{a} no room · {b} not eligible · {c} corrected · {d} safety or state check", eligibility.no_room, eligibility.not_candidate, eligibility.corrected, eligibility.preflight))}</small><small>${esc(sentence("{a} no action · {b} unsupported or multiple actions/tools · {c} unverified result", eligibility.no_action, eligibility.unsupported, eligibility.unverified))}</small>${detailRows}</b></div>` : "") : "");
      if (this._view === "mind") this._loadInner();
      this._drawBrainStrip(mind, ai);
      this._drawAppliances(mind.appliances || []);

      // visitors
      const visits = this._attr("visitors", "recent", []);
      paint(R("visit"), this._h("VISITORS", `${st("visitors")} TODAY`) + (visits.slice(0, 8).map((v) =>
        `<div class="r"><ha-icon icon="${esc(v.kind === "delivery" ? "mdi:package-variant-closed" : "mdi:doorbell-video")}"></ha-icon>
          <b>${v.name ? esc(v.name) + " — " : ""}${esc(v.description)}${v.parcel_left ? " · PARCEL LEFT" : ""}</b><u>${hm(v.time)}</u></div>`).join("")
        || '<div class="e">NO ONE AT THE DOOR YET</div>'));

      // said & noticed (left alone while a "say it differently" note is being typed)
      const styleOn = !!((this._st("mind") || {}).attributes || {}).style_feedback && !!(this._hass.user && this._hass.user.is_admin);  // it changes settings: admins only
      if (act && act.closest && act.closest('form[data-form="restyle"]')) return;
      // the same line said or held again and again (the kettle, the gate) is one row with a count, newest time first
      const fold = (items, key) => {
        const seen = new Map(), out = [];
        for (const it of items) {
          const k = key(it);
          if (seen.has(k)) seen.get(k).n += 1;
          else { const g = { ...it, n: 1 }; seen.set(k, g); out.push(g); }
        }
        return out;
      };
      const times = (l) => hm(l.time) + (l.n > 1 ? ` · ×${l.n}` : "");
      const log = fold(this._attr("last_spoken", "log", []), (l) => (l.said ? "s|" + String(l.said).toLowerCase() : "h|" + String(l.held).toLowerCase() + "|" + l.reason)).slice(0, 20).map((l) => l.said
        ? `<div class="r"><ha-icon icon="mdi:account-voice"></ha-icon><b>${esc(l.said)}</b><u>${times(l)}</u>${(this._thumbs || {})[l.said] ? `<s class="thd">${this._thumbs[l.said] === "up" ? "👍" : this._thumbs[l.said] === "styled" ? "✎ NOTED" : "👎"}</s>` : `<a class="x th" data-act="thumb" data-id="up" data-text="${esc(l.said)}" data-src="${esc(l.source || "")}" title="Good to hear"><ha-icon icon="mdi:thumb-up-outline"></ha-icon></a><a class="x th" data-act="thumb" data-id="down" data-text="${esc(l.said)}" data-src="${esc(l.source || "")}" title="Not worth saying"><ha-icon icon="mdi:thumb-down-outline"></ha-icon></a>`}${styleOn ? `<a class="x th" data-act="restyle" data-text="${esc(l.said)}" title="Say it differently"><ha-icon icon="mdi:comment-edit-outline"></ha-icon></a>` : ""}</div>
          ${styleOn && this._restyle === l.said ? `<div class="r restyle">${["Shorter", "Plainer", "Less cheeky", "More detail"].map((n) => `<button class="btn sm ghost" data-act="restyleset" data-id="${esc(n)}" data-text="${esc(l.said)}">${n.toUpperCase()}</button>`).join("")}
            <form data-form="restyle" data-text="${esc(l.said)}"><input name="note" placeholder="Or say how…" autocomplete="off"><button class="btn sm" type="submit">SAVE</button></form><a class="x" data-act="restylex" title="Close">✕</a></div>` : ""}`
        : `<div class="r dim"><ha-icon icon="mdi:volume-off"></ha-icon><b>${esc(l.held)}</b><u>${esc(heldWhy(l.reason))}${l.n > 1 ? ` · ×${l.n}` : ""}</u></div>`).join("");
      // A grouped decision describes all the candidates for compatibility. Once
      // a subject was selected, the result belongs only to those observations.
      const noticedText = (d) => {
        const changes = d.changes || [];
        return (Array.isArray(d.selected_change_indices) ? d.selected_change_indices.map((i) => changes[i]).filter(Boolean) : changes).join("; ");
      };
      const noticed = fold(this._attr("last_spoken", "noticed", []), (d) => noticedText(d).replace(/^\d\d:\d\d /, "") + "|" + d.result).slice(0, 6).map((d) =>
        `<div class="r dim"><ha-icon icon="mdi:radar"></ha-icon><b>${esc(noticedText(d))}</b><u>${esc(d.result).toUpperCase()}${d.n > 1 ? ` · ×${d.n}` : ""}</u></div>`).join("");
      paint(R("said"), this._h("SAID &amp; NOTICED", "") + (log + noticed || '<div class="e">QUIET SO FAR</div>'));
      this._applyLayouts();
    }

    // ---------- settings ----------
    async _openSettings() {
      this._drawSide();
      // The Settings front page needs the settings schema, not a fresh copy
      // of every private memory, camera spot and routine. Their own editors
      // and managing tabs already load these records when actually opened.
      if (this._settings && !this._dirty) this._drawBody();
      // Always asked for again: a setting may have been changed by voice, on another screen or by an undo since,
      // and a failed load (Home Assistant restarting) is tried again rather than remembered.
      const changed = await this._refreshSettings();
      if (this._$("set").hidden || this._dirty) return;
      if (changed) { this._drawSide(); this._drawBody(); }
    }

    /** Fetch the settings again; true when what's shown should be drawn again. Unsaved edits are never replaced. */
    async _refreshSettings() {
      const first = !this._settings, error = this._settingsErr;
      try {
        const fresh = await this._hass.callWS({ type: "sentient/settings", language: this._hass.language });
        if (this._dirty) return false;
        const changed = first || Boolean(error) || !same(fresh, this._settings);
        this._settings = fresh; this._settingsErr = null;
        return changed;
      } catch (e) {
        if (!first) return false;
        this._settingsErr = e.code === "unauthorized" ? "Only an administrator can change settings." : (e.message || String(e));
        return true;
      }
    }

    // ---------- every lane fits the screen ----------
    // A lane shows as many of its cards as there is room for. One that only partly fits is cut short with a fade, and the
    // rest keep their title and count; tapping any of them opens it in full over the page. Warnings get room first.
    _fitSoon() {
      if (this._fitDue) return;
      this._fitDue = true;
      requestAnimationFrame(() => { this._fitDue = false; if (this.isConnected) this._fit(); });
    }

    _fit() {
      const page = this._layoutRoots && this._$(this._layoutRoots[this._view]);
      if (!page || page.hidden || this._big) return;
      const editing = this._layoutEdit;  // moving cards about needs all of them whole
      const lanes = [...page.querySelectorAll(".lanes > .lane")].filter((l) => l.offsetHeight).map((lane) => {
        const cards = [...lane.children].filter((c) => c.classList.contains("card") && c.offsetHeight);
        return { lane, cards, top: lane.scrollTop };
      });
      const all = lanes.flatMap((l) => l.cards);
      all.forEach((c) => { c.classList.remove("fold", "peek"); c.style.maxHeight = ""; });
      if (editing) { all.forEach((c) => this._foldHead(c, false)); return; }
      const flows = lanes.map(({ lane }) => getComputedStyle(lane).overflowY !== "auto");  // a phone: the page scrolls
      const kept = this._folds || (this._folds = {});
      const typing = this.shadowRoot.activeElement && this.shadowRoot.activeElement.closest("input,textarea,select") && this.shadowRoot.activeElement.closest(".lane > .card");
      const plans = lanes.map(({ lane, cards }, i) => {
        const gap = parseFloat(getComputedStyle(lane).rowGap) || 0;
        const label = lane.querySelector(":scope > .lt");
        const size = cards.map((c) => c.classList.contains("said") ? c.scrollHeight + 2 : c.offsetHeight);
        const least = cards.map((c, n) => { const h = c.firstElementChild; return h && h.classList.contains("h") ? Math.min(size[n], h.offsetHeight + 26) : size[n]; });
        const room = flows[i] ? Math.max(380, window.innerHeight * 0.55) : lane.clientHeight - (label ? label.offsetHeight + gap : 0);
        let left = room - least.reduce((sum, h) => sum + h + gap, -gap);
        const order = cards.map((c, n) => n).sort((a, b) => !!cards[b].querySelector(".r.warn") - !!cards[a].querySelector(".r.warn") || a - b);
        const plan = [];
        for (const n of order) {
          const id = cards[n].id, more = size[n] - least[n];
          if (cards[n] === typing || (this._openCards && this._openCards.has(id))) { plan[n] = "open"; left -= more; }  // never folds away under someone typing
          else if (!more || more <= left - (kept[id] === "fold" ? 40 : 0)) { plan[n] = "open"; left -= more; }  // one that was folded needs room to spare, so it doesn't flicker
          else {
            const cut = this._foldCut(cards[n], least[n] + left);
            plan[n] = cut ? cut : "fold";
            if (cut) left -= cut - least[n];
          }
          kept[id] = plan[n];
        }
        return plan;
      });
      lanes.forEach(({ lane, cards, top }, i) => {
        cards.forEach((c, n) => {
          const how = plans[i][n];
          if (how === "fold") c.classList.add("fold");
          else if (how !== "open") { c.classList.add("peek"); c.style.maxHeight = `${Math.floor(how)}px`; }
          this._foldHead(c, how !== "open" || !!(this._openCards && this._openCards.has(c.id)), how === "open");
        });
        if (lane.scrollTop !== top) lane.scrollTop = top;
      });
    }

    // The most of a card that fits in `room` without slicing through anything: the bottom of its last whole row. 0 if not even one fits.
    _foldCut(card, room) {
      const top = card.getBoundingClientRect().top, head = card.firstElementChild;
      const seen = (e) => !head.contains(e) && (e.checkVisibility ? e.checkVisibility() : e.offsetHeight);  // not what's inside a closed list
      const innermost = (all) => all.filter((e) => !all.some((o) => o !== e && e.contains(o)));
      const rows = innermost([...card.querySelectorAll(".r, .e, .hint, .lgs, .ltrend, .chips, .row, summary")].filter(seen));
      const loose = innermost([...card.querySelectorAll(":scope > *, img, input, button")].filter((e) => seen(e) && !rows.some((o) => o === e || o.contains(e) || e.contains(o))));
      const parts = [...rows, ...loose];
      const spans = parts.map((e) => {
        // the last thing in a box reaches down to the box's own edge, or its border would be left behind
        let box = e, from = e.getBoundingClientRect().top;
        while (box.parentElement !== card) {
          const up = box.parentElement, others = parts.filter((o) => o !== e && up.contains(o)), end = box.getBoundingClientRect().bottom;
          if (others.some((o) => o.getBoundingClientRect().bottom > end + 1)) break;
          box = up;
          if (!others.length) from = Math.min(from, up.getBoundingClientRect().top);
        }
        return [from - top, box.getBoundingClientRect().bottom - top];
      });
      const cuts = spans.map(([, bottom]) => bottom).filter((y) => y <= room - 4 && !spans.some(([a, b]) => a < y - 1 && b > y + 1));
      if (!cuts.length) return 0;
      const last = Math.max(...cuts), next = Math.min(Infinity, ...spans.map(([a]) => a).filter((a) => a >= last - 1));
      return Math.ceil(last + Math.max(0, Math.min(4, next - last)));  // a little air, but none of the next row
    }

    _foldHead(card, can, open) {
      const h = card.firstElementChild;
      if (!h || !h.classList.contains("h")) return;
      if (!can) {
        if (h.dataset.act === "foldopen") { delete h.dataset.act; delete h.dataset.id; ["role", "tabindex", "aria-expanded"].forEach((a) => h.removeAttribute(a)); }
        return;
      }
      h.dataset.act = "foldopen"; h.dataset.id = card.id;
      h.setAttribute("role", "button"); h.tabIndex = 0; h.setAttribute("aria-expanded", String(!!open));
    }

    _cardOpen(id) {
      const card = this._$(id);
      if (!card) return;
      if (this._big) { this._cardClose(); return; }
      if (getComputedStyle(card.parentElement).overflowY !== "auto") {  // on a phone it opens where it is
        const open = this._openCards || (this._openCards = new Set());
        if (!open.delete(id)) open.add(id);
        this._fit();
        return;
      }
      const hold = document.createElement("div");
      hold.className = "foldhold"; hold.style.height = `${card.offsetHeight}px`;
      card.before(hold);
      this._big = { card, hold };
      card.classList.remove("fold", "peek"); card.style.maxHeight = "";
      card.classList.add("big");
      this._foldHead(card, true, true);
      this._$("foldbk").hidden = this._$("foldx").hidden = false;
      this._$("foldx").focus();
    }

    _cardClose() {
      if (!this._big) return;
      const { card, hold } = this._big;
      this._big = null;
      card.classList.remove("big"); hold.remove();
      this._$("foldbk").hidden = this._$("foldx").hidden = true;
      this._fit();
      const h = card.firstElementChild;
      if (h && h.dataset.act === "foldopen") h.focus({ preventScroll: true });
    }

    _phone() { return window.matchMedia("(max-width: 720px)").matches; }

    _pages() {
      const groups = (this._settings && this._settings.groups) || [];
      const n = (k) => (this._it && this._it[k] ? this._it[k].items.length : null);
      const count = this._memories ? this._memories.length : this._st("memories") ? this._st("memories").state : "";
      // Every page the Settings tab has: id -> [icon, title, short line]
      const pages = {
        // only while switched on (Settings › Voice › People profiles)
        ...(this._peopleOn() ? { people: ["mdi:account-group-outline", "People", this._ppl && this._ppl.on
          ? this._ppl.people.map((p) => p.name).join(", ") || "Nobody added yet" : ""] } : {}),
        memories: ["mdi:brain", "Memories", count !== "" ? `${count} remembered` : ""],
        mutes: ["mdi:volume-mute", "Shushed", this._mutes ? `${this._mutes.length} muted` : "Things it won't mention"],
        spots: ["mdi:selection-marker", "Camera spots", this._spots ? `${this._spots.length} taught` : "Named areas the AI zooms into"],
        shortcuts: ["mdi:playlist-play", "Voice routines", this._sc ? `${this._sc.length} · goodnight, morning…` : "Goodnight, good morning…"],
        schedules: ["mdi:calendar-clock", "Automated routines", n("schedules") !== null ? `${n("schedules")} · on a schedule` : "Done by itself at a set time"],
        motion: ["mdi:motion-sensor", "Motion lights", this._ml ? `${this._ml.rules.length} light${this._ml.rules.length === 1 ? "" : "s"} · after dark` : "Lights that follow movement"],
        alarms: ["mdi:alarm", "Alarms", n("alarms") !== null ? `${n("alarms")} set · said at a time` : "Wake-ups, bins, appointments"],
        offers: ["mdi:hand-heart-outline", "Offers", n("offers") !== null ? `${n("offers")} · fancy a brew?` : "Questions it asks — a brew?"],
        announce: ["mdi:bullhorn-outline", "Announcements", n("announce") !== null ? `${n("announce")} · doorbell, gate` : "Doorbell, gate…"],
        autooff: ["mdi:timer-off-outline", "Auto-off", n("autooff") !== null ? `${n("autooff")} · lights, coffee…` : "Off when left on or the room's empty"],
        rules: ["mdi:script-text-outline", "Rules", n("rules") !== null ? `${n("rules")} · when this, do that` : "When this happens, do that"],
        maintenance: ["mdi:wrench-clock", "Maintenance", n("maintenance") !== null ? `${n("maintenance")} counted by use` : "Filters and descaling, by use"],
        rooms: ["mdi:door-open", "Rooms", n("rooms") !== null ? `${n("rooms")} with their own ways` : "Private, gentler, own volume or quiet"],
        checks: ["mdi:cctv", "Camera checks", n("checks") !== null ? `${n("checks")} watching` : "Delivery van outside?"],
        // tidy checks: only while switched on (Settings › Cameras › Tidy checks)
        ...(this._settings && this._settings.data && this._settings.data.tidy_checks
          ? { tidy: ["mdi:broom", "Tidy checks", n("tidy") !== null ? `${n("tidy")} watching` : "Is the house tidy?"] } : {}),
        backup: ["mdi:backup-restore", "Backup", "Download or restore everything"],
        usage: ["mdi:chart-timeline-variant-shimmer", "How it's used", this._use ? `${this._use.never.length} on but never used` : "What's used, and what isn't"],
        ...(this._features().length ? { features: ["mdi:puzzle-check-outline", "Features", this._featuresHead()] } : {}),
        privacy: ["mdi:shield-lock-outline", "What leaves the house", this._priv ? `${this._priv.totals.times} sent this week` : "AI calls and searches, and forgetting"],
        doctor: ["mdi:stethoscope", "Setup doctor", this._doc ? (this._doc.status === "ok" ? "All good" : `${this._doc.rows.filter((r) => r.status === "warn" || r.status === "bad").length} to look at`) : "Check the setup and what to fix"],
      };
      groups.forEach((g) => { pages[g.id] = [g.icon, g.title, g.blurb]; });
      if (pages.games && this._games && this._games.games) pages.games = [pages.games[0], "Story games", `${this._games.games.length} game${this._games.games.length === 1 ? "" : "s"}${this._games.games.some((g) => g.active) ? " · one being played" : ""}`];
      return pages;
    }

    // the Settings menus: [section, id, icon, title, pages]
    _menus(pages) {
      const menus = [
        ["essentials", "voice", "mdi:account-voice", "Voice", ["voice", "voicebackup", "voiceid", "profiles", "alexa", "search"]],
        ["essentials", "speaking", "mdi:bullhorn-outline", "Speaking", ["quiet", "rooms", "announce", "offers", "briefing", "phone", "personal", "screen"]],
        ["essentials", "system", "mdi:cog-outline", "System", ["doctor", "health", "never", "page", "updates", "backup", "autobackup"]],
        ["extras", "safety", "mdi:shield-home-outline", "Safety", ["safety", "nightwatch"]],
        ["extras", "cameras", "mdi:cctv", "Cameras", ["camsec", "door", "clips", "drive", "tidiness", "camwake"]],
        ["extras", "lights", "mdi:lightbulb-auto-outline", "Routines", ["rules", "trust", "away", "party"]],
        ["extras", "heat", "mdi:radiator", "Heating", ["heating", "heating_zones", "air", "energy", "appliances"]],
        ["extras", "outdoors", "mdi:pine-tree", "Outdoors", ["animals", "rain", "warnings", "bins"]],
        ["extras", "media", "mdi:book-open-variant", "Books & docs", ["reading", "manuals"]],
        ["extras", "brain", "mdi:brain", "Brain", ["mind", "memory", "noticing", "skills"]],
      ];
      const placed = new Set(menus.flatMap((m) => m[4]));
      // Story games' on/off switch stays here; its games are on the House tab. Anything new lands in Brain & memory.
      Object.keys(pages).forEach((id) => { if (!placed.has(id) && !TAB_OF[id]) menus[menus.length - 1][4].push(id); });
      return menus;
    }

    _drawSide() {
      const groups = (this._settings && this._settings.groups) || [];
      const pages = this._pages();
      // Essentials first; optional features under Extras, each with its on/off state. Anything not listed lands last.
      const data = (this._settings && this._settings.data) || {};
      const menus = this._menus(pages);
      const mine = menus.find((m) => m[4].includes(this._group));
      if (!this._openMenus) this._openMenus = new Set();
      if (mine && this._menuFor !== this._group) { this._menuFor = this._group; if (!this._phone()) this._openMenus.add(mine[1]); }
      const chip = (id) => SWITCH[id] && data[SWITCH[id]] !== undefined ? `<em class="onoff${data[SWITCH[id]] ? " on" : ""}">${data[SWITCH[id]] ? "ON" : "OFF"}</em>` : "";
      const item = (id, sub2) => {
        const [icon, title, sub] = pages[id];
        return `<button class="nav${this._group === id ? " on" : ""}" data-act="group" data-id="${esc(id)}"><ha-icon icon="${esc(icon)}"></ha-icon><span><b>${esc(title)}</b>${(sub2 || sub) ? `<i>${esc(sub2 || sub)}</i>` : ""}</span>${chip(id)}</button>`;
      };
      const side = this._$("side");
      if (!side.querySelector("#sfind")) {
        side.innerHTML = `<button class="sh shb" data-act="group" data-id="home" title="Settings front page"><ha-icon icon="mdi:cog-outline"></ha-icon>SETTINGS</button>
          <label class="find sfind"><ha-icon icon="mdi:magnify"></ha-icon><input id="sfind" type="search" aria-label="Search settings…" placeholder="Search settings…" autocomplete="off" value="${esc(this._sq || "")}"></label><div id="snav"></div>`;
      }
      const q = (this._sq || "").trim().toLowerCase();
      let html;
      if (q) {
        // pages whose title or blurb match, then single settings: every word has to be there, in any order, and a
        // setting named that way comes before one that only mentions it. Tapping one opens its page at that setting.
        const labels = (this._settings && this._settings.labels) || {}, helpers = (this._settings && this._settings.helpers) || {};
        // Ignore accent differences in Latin text without stripping marks
        // that are part of the spelling in other scripts.
        const fold = (text) => text.toLocaleLowerCase(LOCALE).normalize("NFD").replace(/(\p{Script=Latin})\p{M}+/gu, "$1");
        const words = fold(this._sq.trim()).split(/\s+/);
        const hit = (...texts) => {
          const all = fold(texts.join(" "));
          return words.every((word) => all.includes(word));
        };
        const titles = new Map(Object.entries(pages).map(([id, [, title]]) => [id, T(title)]));
        const pageHits = Object.keys(pages).filter((id) => {
          const [, title, blurb = ""] = pages[id];
          return hit(title, titles.get(id), blurb, T(blurb));
        });
        const named = [], mentioned = [];
        for (const g of groups) for (const f of g.schema || []) {
          const label = labels[f.name] || f.name, page = pages[g.id] ? pages[g.id][1] : g.id;
          if (hit(label)) named.push([g.id, f.name, label, page]);
          else if (hit(label, page, titles.get(g.id), helpers[f.name] || "")) mentioned.push([g.id, f.name, label, page]);
        }
        const state = (name) => typeof data[name] === "boolean" ? `<em class="onoff${data[name] ? " on" : ""}">${data[name] ? "ON" : "OFF"}</em>` : "";
        html = (pageHits.map((id) => item(id)).join("") + [...named, ...mentioned].slice(0, 30).map(([gid, field, label, page]) => `<button class="nav" data-act="group" data-id="${esc(gid)}" data-field="${esc(field)}"><ha-icon icon="mdi:tune-variant"></ha-icon><span><b>${esc(label)}</b><i>in ${esc(page)}</i></span>${state(field)}</button>`).join(""))
          || '<div class="e">NOTHING MATCHES · TRY ANOTHER WORD</div>';
      } else {
        let section = "";
        const simple = data.simple_settings && !this._showAll;
        // An advanced page reached from search or a direct link remains
        // navigable even while the rest of the optional menus are collapsed.
        html = menus.filter((m) => !simple || m[0] === "essentials" || m === mine).map(([sec, mid, icon, title, ids]) => {
          const list = ids.filter((id) => pages[id]);
          if (!list.length) return "";
          const open = this._openMenus.has(mid);
          const here = mine && mine[1] === mid;
          const on = list.filter((id) => SWITCH[id] && data[SWITCH[id]]).length;
          const switched = list.some((id) => SWITCH[id]);  // a group with no on/off switch says how many pages it holds, not "0 ON"
          const head = sec !== section ? `<div class="ssec">${sec === "essentials" ? "ESSENTIALS" : "EXTRAS · OPTIONAL FEATURES"}</div>` : "";
          section = sec;
          return head + `<div class="menu${open ? " open" : ""}${here ? " here" : ""}">
            <button class="mh" data-act="menu" data-id="${esc(mid)}" aria-expanded="${esc(open)}"><ha-icon icon="${esc(icon)}"></ha-icon><span>${esc(title)}</span><u>${sec === "extras" && switched ? `${on} ON` : list.length}</u><ha-icon class="chev" icon="mdi:chevron-down"></ha-icon></button>
            <div class="mi">${list.map((id) => item(id)).join("")}</div></div>`;
        }).join("");
      }
      if (!q && data.simple_settings && this._group !== "home") {
        html += this._showAll ? `<button class="btn ghost wizbtn" data-act="showless">SHOW LESS</button>`
          : `<button class="btn ghost wizbtn" data-act="showall"><ha-icon icon="mdi:plus-circle-outline"></ha-icon>SHOW EVERYTHING</button>`;
      }
      // a phone shows the groups once: the front page has them all, and a page keeps only its own group here
      side.dataset.at = q ? "search" : this._group === "home" ? "home" : "page";
      this._$("snav").innerHTML = html + (this._settingsErr ? `<div class="note">${esc(this._settingsErr)}</div>` : "");
      this._drawManage();
    }

    // ---------- list pages on the House, Mind and Security tabs ----------
    // Each list is a row in a card that sits in the column it belongs with (alarms beside the routines, memories under
    // what it's thinking); tapping a row opens its editor in a sheet over the page, so the tab itself never jumps about.
    _drawManage() {
      const admin = !!(this._hass && this._hass.user && this._hass.user.is_admin);
      const pages = this._pages();
      for (const [cid, [title, ids]] of Object.entries(MANAGE)) {
        const el = this._$(cid);
        if (!el) continue;
        // somebody without administrator rights gets one page here: their own, when they have a profile
        const list = ids.filter((id) => pages[id] && (admin || (id === "people" && this._ppl.people.length)));
        el.hidden = !list.length;
        if (el.hidden) continue;
        paint(el, this._h(title, "TAP TO EDIT") + list.map((id) => {
          const [icon, name, sub] = pages[id];
          const warn = id === "features" && this._features().some((f) => f.status === "problem");  // a problem still shows without opening it
          return `<button class="r mgrow${warn ? " warn" : ""}" data-act="tabpage" data-id="${esc(id)}"><ha-icon icon="${esc(icon)}"></ha-icon><b>${esc(name)}</b><u>${esc(sub || "")}</u><ha-icon class="go" icon="mdi:chevron-right"></ha-icon></button>`;
        }).join(""));
      }
    }

    async _openTabPage(id) {
      if (!TAB_OF[id] || this._view !== TAB_OF[id]) return;
      const sheet = this._$("sheet"), host = this._$("sheetb");
      const settingsBody = this.shadowRoot.getElementById("body");
      if (settingsBody) settingsBody.innerHTML = "";  // one copy of each editor on the page at a time
      this._host = host;
      this._group = id; this._editing = null; this._mlEdit = null; this._scEdit = null; this._itEdit = null; this._form = null;
      sheet.hidden = false;
      host.innerHTML = '<div class="e">LOADING…</div>';
      this._pWho = this._pEdit = this._pMem = this._pSay = null;
      if (!this._settings && this._hass.user?.is_admin) await this._refreshSettings();
      if (this._host !== host || this._group !== id) return;
      if (id === "memories") this._loadMemories();
      else if (id === "people") this._loadPeople();
      else if (id === "spots") this._loadSpots();
      else if (id === "motion") this._loadMotion();
      this._drawBody();
      const x = sheet.querySelector(".wsx");
      if (x) x.focus();
    }

    _closeTabPage() {
      const sheet = this._$("sheet"), host = this._$("sheetb");
      if (!sheet || sheet.hidden) return;
      this._host = null; this._form = null; this._forms = []; this._editing = null; this._mlEdit = null; this._scEdit = null; this._itEdit = null;
      sheet.hidden = true;
      host.innerHTML = "";
      this._mgrAt = 0;  // counts on the rows follow what was just changed
      this._render();
    }

    // ---------- Settings front page ----------
    _drawHome() {
      const body = this.shadowRoot.getElementById("body");
      if (!body) return;
      const pages = this._pages(), menus = this._menus(pages), data = (this._settings && this._settings.data) || {};
      const doc = this._doc;
      const simple = data.simple_settings && !this._showAll;
      const card = ([sec, mid, icon, title, ids]) => {
        const list = ids.filter((id) => pages[id]);
        if (!list.length) return "";
        const switched = list.filter((id) => SWITCH[id] && data[SWITCH[id]] !== undefined);
        const on = switched.filter((id) => data[SWITCH[id]]).length;
        // one light for each page: lit when it's on, dark when it's off, dim when it has no switch
        const lights = list.map((id) => `<i class="${!switched.includes(id) ? "" : data[SWITCH[id]] ? "on" : "off"}"></i>`).join("");
        return `<button class="hc deck${on ? " lit" : ""}" data-act="homemenu" data-id="${esc(mid)}"><ha-icon icon="${esc(icon)}"></ha-icon><span><b>${esc(title)}</b><i>${esc(list.map((id) => pages[id][1]).join(" · "))}</i></span><em>${sec === "extras" && list.some((id) => SWITCH[id]) ? `${on} on` : list.length}</em><u class="lights" aria-hidden="true">${lights}</u></button>`;
      };
      const all = Object.keys(SWITCH).filter((id) => pages[id] && data[SWITCH[id]] !== undefined);
      const lit = all.filter((id) => data[SWITCH[id]]).length;
      const tabs = [["house", "mdi:home-lightning-bolt-outline", "House"], ["mind", "mdi:head-lightbulb-outline", "Mind"], ["security", "mdi:shield-home-outline", "Security"]];
      body.innerHTML = `<div class="bh"><ha-icon icon="mdi:cog-outline"></ha-icon><div><div class="bt">SETTINGS</div><div class="bs">Every switch and set-up page. Pick a group, or search for a setting by name.</div></div>${all.length ? `<div class="deckn"><svg viewBox="0 0 64 64" aria-hidden="true">${all.map((id, i) => { const gap = 360 / all.length; return `<circle class="${i < lit ? "on" : ""}" cx="32" cy="32" r="27" pathLength="360" stroke-dasharray="${Math.max(2, gap - 5)} 360" stroke-dashoffset="${-i * gap}"/>`; }).join("")}</svg><b>${lit}<small>/${all.length}</small></b><span>Optional features</span></div>` : ""}</div>
        <div class="hrow"><button class="hc act" data-act="wizard"><ha-icon icon="mdi:auto-fix"></ha-icon><span><b>Set-up wizard</b><i>Ten short steps, filled in from your house</i></span></button>
          <button class="hc act" data-act="group" data-id="doctor"><ha-icon icon="mdi:stethoscope"></ha-icon><span><b>Setup doctor</b><i>${doc ? (doc.status === "ok" ? "All good" : `${doc.rows.filter((r) => r.status === "warn" || r.status === "bad").length} to look at`) : "Check the setup and what to fix"}</i></span></button>
          <button class="hc act" data-act="group" data-id="backup"><ha-icon icon="mdi:backup-restore"></ha-icon><span><b>Backup</b><i>Download or restore everything</i></span></button></div>
        <div class="hsec">Essentials</div><div class="hgrid">${menus.filter((m) => m[0] === "essentials").map(card).join("")}</div>
        <div class="hsec">Optional features</div>
        ${simple ? "" : `<div class="hgrid">${menus.filter((m) => m[0] === "extras").map(card).join("")}</div>`}
        ${data.simple_settings ? `<div class="hrow"><button class="hc act" data-act="${simple ? "showall" : "showless"}"><ha-icon icon="mdi:${simple ? "plus-circle-outline" : "minus-circle-outline"}"></ha-icon><span><b>${simple ? "SHOW EVERYTHING" : "SHOW LESS"}</b></span></button></div>` : ""}
        ${pages.features || pages.usage ? `<div class="hrow">${["features", "usage"].filter(id => pages[id]).map(id => `<button class="hc act" data-act="goto" data-id="${esc(id)}"><ha-icon icon="${esc(pages[id][0])}"></ha-icon><span><b>${esc(pages[id][1])}</b><i>${esc(pages[id][2])}</i></span></button>`).join("")}</div>` : ""}
        <div class="hsec">Kept on their own tabs</div><div class="hgrid">${tabs.map(([tab, icon, name]) => `<button class="hc" data-act="hometab" data-id="${tab}"><ha-icon icon="${icon}"></ha-icon><span><b>${name} tab</b><i>${esc(ON_TABS[tab].filter((id) => pages[id]).map((id) => pages[id][1]).join(" · "))}</i></span><ha-icon class="go" icon="mdi:chevron-right"></ha-icon></button>`).join("")}</div>
        ${this._hass.user?.is_admin ? `<div class="hsec">Recent changes</div><div id="shist" class="card shist">${this._historyRows()}</div>` : ""}
        ${this._settingsErr ? `<div class="note">${esc(this._settingsErr)}</div>` : ""}`;
    }

    // 1.77: every Settings change, newest first, with one-tap undo (settings_history.py)
    _historyRows() {
      if (this._shist === undefined) {
        this._shist = null;
        this._hass.callWS({ type: "sentient/settings/history" }).then((r) => { this._shist = r.items || []; }, () => { this._shist = false; })
          .then(() => { const el = this.shadowRoot.getElementById("shist"); if (el) el.innerHTML = this._historyRows(); });
        return '<div class="e">LOADING…</div>';
      }
      if (this._shist === false) return `<div class="e" role="status">${esc(T("This page could not load."))}</div>`;
      if (!this._shist) return '<div class="e">LOADING…</div>';
      if (!this._shist.length) return `<div class="e">${esc(T("NO CHANGES YET"))}</div>`;
      const labels = (this._settings && this._settings.labels) || {};
      const cut = (s) => s.length > 40 ? s.slice(0, 39) + "…" : s;
      const shown = (v) => v === true ? T("ON") : v === false ? T("OFF") : v == null || v === "" || (Array.isArray(v) && !v.length) ? "—" : cut(Array.isArray(v) ? v.join(", ") : String(v));
      const source = { settings: "Settings page", voice: "By voice", wizard: "Set-up wizard", undo: "Undo", restore: "Backup restored" };
      const icon = { settings: "mdi:tune-variant", voice: "mdi:account-voice", wizard: "mdi:auto-fix", undo: "mdi:undo", restore: "mdi:backup-restore" };
      const when = (iso) => { const d = new Date(iso), today = new Date(); const tm = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }); return d.toDateString() === today.toDateString() ? tm : d.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" }) + " " + tm; };
      const rows = this._shist.slice(0, this._shistAll ? 50 : 4).map((i) => {
        const name = (k) => labels[k] || k.replaceAll("_", " ");
        const names = i.changes.map((c) => name(c.key));
        // a value that wasn't set before has nothing worth showing on the left of an arrow
        const value = (c) => c.too_big || c.redacted ? "" : shown(c.before) === "—" ? shown(c.after) : `${shown(c.before)} → ${shown(c.after)}`;
        const line = (c) => `${esc(name(c.key))}${c.too_big || c.redacted ? "" : `: ${esc(value(c))}`}`;
        const title = i.changes.length === 1 ? line(i.changes[0]) : `${esc(names.slice(0, 3).join(", "))}${names.length > 3 ? " +" + esc(names.length - 3) : ""}`;
        const detail = i.changes.length > 1 ? `<details><summary>${esc(sentence("{a} CHANGES", i.changes.length))}</summary>${i.changes.map((c) => `<small>${line(c)}</small>`).join("")}</details>` : "";
        const who = [esc(T(source[i.source] || "Changed elsewhere")), i.user ? esc(i.user) : ""].filter(Boolean).join(" · ");
        return `<div class="r"><ha-icon icon="${icon[i.source] || "mdi:cog-sync-outline"}"></ha-icon><b class="wrap">${title}<small>${esc(when(i.time))} · ${who}</small>${detail}</b>${i.undoable ? `<button class="btn ghost sundo" data-act="sundo" data-id="${esc(i.id)}"><ha-icon icon="mdi:undo"></ha-icon>UNDO</button>` : "<u>KEPT</u>"}</div>`;
      }).join("");
      const more = this._shist.length > 4 && !this._shistAll ? `<button class="lnk" data-act="shistall">${esc(T("SHOW ALL"))} ${esc(this._shist.length)}</button>` : "";
      return rows + more;
    }

    async _loadMemories() {
      try {
        const res = await this._hass.callWS({ type: "sentient/memories" });
        this._memories = res.items; this._cats = res.categories; this._admin = res.admin;
      } catch (e) {
        this._memories = this._attr("memories", "items", []);
        this._cats = ["fact", "preference", "person", "routine", "note", "correction"];
      }
      if (this._editorOpen()) { this._drawSide(); if (this._group === "memories") this._drawMemories(); }
    }

    _drawBody() {
      this._forms = [];
      if (this._group === "home") { this._form = null; this._drawHome(); return; }
      if (this._group === "memories") { this._form = null; this._drawMemories(); return; }
      if (this._group === "people") { this._form = null; this._drawPeople(); return; }
      if (this._group === "spots") { this._form = null; this._drawSpots(); return; }
      if (this._group === "motion") { this._form = null; this._drawMotion(); return; }
      if (this._group === "mutes") { this._form = null; this._loadMutes(); return; }
      if (this._group === "shortcuts") { this._form = null; this._loadShortcuts(); return; }
      if (this._group === "backup") { this._form = null; this._drawBackup(); return; }
      if (this._group === "doctor") { this._form = null; this._drawDoctor(); return; }
      if (this._group === "privacy") { this._form = null; this._drawPrivacy(); return; }
      if (this._group === "usage") { this._form = null; this._drawUsage(); return; }
      if (this._group === "features") { this._form = null; this._drawFeatures(); return; }
      if (["alarms", "schedules", "offers", "announce", "checks", "autooff", "rules", "rooms", "maintenance", "tidy"].includes(this._group)) { this._form = null; this._itEdit = null; this._loadItems(this._group); return; }
      const g = this._settings && this._settings.groups.find((x) => x.id === this._group);
      if (!g) { this._group = "home"; this._drawHome(); return; }
      const body = this._$("body");
      if (g.id === "voiceid" && g.voice_id && !g.voice_id.installed) {
        // the add-on isn't running: no options, just where to get it
        this._form = null;
        body.innerHTML = `<div class="bh"><ha-icon icon="${esc(g.icon)}"></ha-icon><div><div class="bt">${esc(g.title).toUpperCase()}</div><div class="bs">${esc(g.blurb)}</div></div></div>
          <div class="vidcard"><div class="vidt">SENTIENT VOICE RECOGNITION ISN'T INSTALLED</div>
          <div class="vids">It is a separate add-on and integration. Install it, enrol each person's voice, then come back here: the options appear as soon as it is running.</div>
          <div class="row"><a class="btn" href="${esc(g.voice_id.hacs)}" target="_blank" rel="noopener">GET IT IN HACS</a>
          <a class="btn ghost" href="${esc(g.voice_id.repo)}" target="_blank" rel="noopener">INSTALL STEPS ON GITHUB</a>
          <button class="btn ghost" data-act="vidrefresh">I'VE INSTALLED IT · CHECK AGAIN</button></div></div>`;
        return;
      }
      const vid = g.id === "voiceid" && g.voice_id ? g.voice_id : null;
      body.innerHTML = `<div class="bh"><ha-icon icon="${esc(g.icon)}"></ha-icon><div><div class="bt">${esc(g.title).toUpperCase()}</div><div class="bs">${esc(g.blurb)}</div></div></div>
        ${vid ? `<div class="vidcard ok"><div class="vidt">SENTIENT VOICE RECOGNITION IS RUNNING</div><div class="vids">${vid.heard ? "Last heard: " + esc(vid.heard.name || "an unrecognised voice") + " · " + esc(new Date(vid.heard.at).toLocaleString(LOCALE)) + "<br>" + esc(vid.heard.why) + (vid.heard.similarity != null ? " · similarity " + esc(String(vid.heard.similarity)) : "") + (vid.heard.gap != null ? " · lead over the next voice " + esc(String(vid.heard.gap)) : "") : vid.last ? "Last heard: " + esc(vid.last.name || "an unrecognised voice") + " · " + esc(new Date(vid.last.at).toLocaleString(LOCALE)) : "No voice heard yet since Sentient started."}</div>${vid.enabled ? `<div class="vids">${(vid.recent || []).length ? "<b>Recent voices</b><br>" + vid.recent.map((h) => esc(new Date(h.at).toLocaleTimeString(LOCALE)) + " · " + esc(h.name || "not matched") + " · " + esc(h.why) + (h.similarity != null ? " · " + esc(String(h.similarity)) : "")).join("<br>") : ""}</div>
          <div class="row"><select id="vidsatellite" aria-label="Assist speaker"><option value="">Select an Assist speaker</option>${Object.values(this._hass.states).filter((state) => state.entity_id.startsWith("assist_satellite.") && !["unavailable", "unknown"].includes(state.state)).map((state) => `<option value="${esc(state.entity_id)}">${esc(state.attributes.friendly_name || state.entity_id)}</option>`).join("")}</select><input id="vidname" style="flex:1;min-width:140px" placeholder="Name to record" maxlength="40"><button class="btn" data-act="videnrol">RECORD FROM A SPEAKER</button><button class="btn ghost" data-act="videnrolx">CANCEL</button></div>
          <label class="vids"><input type="checkbox" id="vidconsent"> The person agreed to enrol their voice</label><div class="vids">The selected pipeline’s speech-to-text provider transcribes each sample.</div>
          <div class="vids" id="vidsay" role="status"></div>
          <div class="vids" id="viddetail"></div>` : '<div class="vids">Switch on "Use who is speaking" below to see recent voices and record from a speaker.</div>'}</div>` : ""}
        <div id="formwrap" class="formwrap"><div class="e">LOADING…</div></div>
        ${g.id === "page" && this._hass.user?.is_admin && this._settings.data.custom_pages === true ? `<div class="vidcard"><div class="vidt">PAGE LAYOUT</div>
          <div class="vids">Opens the Overview ready to edit: move, hide or show cards on any tab, then DONE EDITING. No edit button is shown on the tabs the rest of the time.</div>
          <div class="row"><button class="btn sm" data-act="layoutstart">EDIT PAGE LAYOUT</button></div></div>` : ""}
        ${g.id === "page" && this._hass.user?.is_admin && this._settings.data.sentient_dashboard === true ? `<div class="vidcard"><div class="vidt">DASHBOARD LAYOUT</div>
          <div class="vids">Choose the tiles around the orb, and how the lights and devices are grouped in their drawers. Saved in Sentient, so every screen shows the same.</div>
          <div class="row"><button class="btn sm" data-act="dashedit" data-what="tiles">EDIT TILES</button><button class="btn sm ghost" data-act="dashedit" data-what="lights">EDIT LIGHT GROUPS</button><button class="btn sm ghost" data-act="dashedit" data-what="devices">EDIT DEVICE GROUPS</button>${this._settings.data.sentient_dashboard_house === true ? '<button class="btn sm ghost" data-act="dashedit" data-what="house">EDIT HOUSE LAYOUT</button>' : ""}</div>
          <div class="vids" id="dashsay" role="status"></div></div>` : ""}
        ${g.id === "door" && this._hass.user?.is_admin && this._settings.data.ai_routing_enabled === true ? `<div class="vidcard"><div class="vidt">AI ROUTING CALIBRATION</div>
          <div class="vids">Only an administrator can send one generic, potentially billable test at a time. No household information is included. Save routing options before testing. Twenty measured calls per provider are needed, and service availability does not verify answer accuracy.</div>
          <div class="row"><button class="btn sm ghost" data-act="routecalstatus">CHECK COUNTS</button>
          <button class="btn sm ghost" data-act="routecal" data-provider="alternative">TEST ALTERNATIVE ONCE</button>
          <button class="btn sm ghost" data-act="routecal" data-provider="primary">TEST PRIMARY ONCE</button>
           <button class="btn sm ghost" data-act="routecalreset" data-provider="alternative">RETRY ALTERNATIVE JOBS</button></div>
          <div class="vids" id="routingcalstatus" role="status">Calibration is off until requested.</div>
          ${this._settings.data.ai_routing_background_trial === true ? `<div class="vids">${esc(T("Review one existing comparison privately. Its prompt and both answers can contain household information and expire after an hour. No extra AI calls; reviews do not prove accuracy or enable this model."))}</div>
           <div class="row"><button class="btn sm ghost" data-act="backgroundreview" data-value="arm">${esc(T("REVIEW NEXT COMPARISON"))}</button>
           <button class="btn sm ghost" data-act="backgroundreview" data-value="status">${esc(T("CHECK"))}</button></div>
           <div id="backgroundreviewstatus" role="status"></div>
           <div id="backgroundreviewcontent"></div>
           <div class="vids"><b>${esc(T("Synthetic local fixtures"))}</b><br>
             ${esc(T("Run one selected made-up example through the configured local alternative only. No household data, primary AI request or production permission."))}</div>
           <div class="row"><button class="btn sm ghost" data-act="routefixturestatus">${esc(T("CHECK"))}</button>
             <select id="routefixture" aria-label="${esc(T("Synthetic local fixtures"))}" disabled><option value="">${esc(T("None selected"))}</option></select>
             <button class="btn sm ghost" data-act="routefixturerun" disabled>${esc(T("RUN SELECTED LOCAL TEST"))}</button></div>
           <div class="vids" id="routefixturestatus" role="status"></div>` : ""}</div>` : ""}
        ${g.id === "games" ? '<div id="gamewrap" class="gamewrap"></div>' : ""}
        <div class="bar savebar"><span id="status" role="status"></span>${g.id === "safety" ? '<button class="btn ghost" data-act="critest">TEST ALERT</button>' : ""}${g.id === "reading" ? '<button class="btn ghost" data-act="stopread">STOP READING</button><button class="btn ghost" data-act="trytts">TRY THE VOICE</button>' : ""}<button class="btn ghost" data-act="reset" disabled>UNDO CHANGES</button><button class="btn" data-act="save" disabled>SAVE</button></div>`;
      this._draft = { ...this._settings.data };
      this._base = { ...this._settings.data };
      this._healthIgnoreBaseline = [...(this._draft.health_ignore || [])];
      this._dirty = false;
      this._status("");
      if (g.id === "games") this._loadGames();
      if (vid && vid.enabled) this._loadVoiceDetail();
      loadForm().then((ok) => {
        if (this._group !== g.id) return;
        const wrap = this._$("formwrap");
        if (!ok) {
          wrap.innerHTML = `<div class="e">THE SETTINGS FORM COULDN'T LOAD · REFRESH THE PAGE AND TRY AGAIN</div>`;
          return;
        }
        const S = this._settings;
        // a setting that only matters while another is on stays hidden until it is (its value is kept)
        const groupNames = new Set(g.schema.map((f) => f.name));
        const visible = (d, name, seen = new Set()) => {
          // An enabled parent still needs its own ancestors; for shared fields
          // either visible enabled parent is sufficient. Values remain in the draft.
          if (seen.has(name)) return false;
          const parents = this._settingParents(name).filter(p => groupNames.has(p));
          return !parents.length || parents.some(p => d[p] && visible(d, p, new Set([...seen, name])));
        };
        const shown = (d, schema) => schema.filter((f) => visible(d, f.name));
        // the longest pages fold into sections; anything a section doesn't name goes in a last "More" section
        let parts = [{ title: "", open: true, schema: g.schema }];
        if (Array.isArray(g.sections) && g.sections.length) {
          const named = new Set(g.sections.flatMap((x) => x.names));
          parts = g.sections.map((x) => ({ title: x.title, open: !!x.open, schema: x.names.map((n) => g.schema.find((f) => f.name === n)).filter(Boolean) }));
          const rest = g.schema.filter((f) => !named.has(f.name));
          if (rest.length) parts.push({ title: "More", open: false, schema: rest });
          parts = parts.filter((x) => x.schema.length);
        }
        const forms = [];
        const refresh = () => {
          for (const { form, part, box } of forms) {
            const next = shown(this._draft, part.schema);
            if (next.length !== form.schema.length || next.some((f, i) => f.name !== form.schema[i].name)) form.schema = next;
            form.data = this._draft;
            if (box) {
              box.querySelector(".secn").textContent = `${next.length}`;
              box.hidden = !next.length;
            }
          }
        };
        wrap.innerHTML = "";
        for (const part of parts) {
          const form = document.createElement("ha-form");
          form.hass = this._hass;
          form.schema = shown(this._draft, part.schema);
          form.data = this._draft;
          form.computeLabel = (sc) => S.labels[sc.name] || sc.name;
          form.computeHelper = (sc) => this._settingsHelper(sc);
          form.localizeValue = (key) => S.selector[key] || key.split(".").pop();
          form.addEventListener("value-changed", (ev) => {
            this._draft = { ...this._draft, ...ev.detail.value };
            refresh();
            const edited = g.schema.some((f) => !same(this._draft[f.name], this._base[f.name]));
            this._setDirty(edited);
            this._status(edited ? "UNSAVED CHANGES" : "", "warn");
          });
          let box = null;
          if (part.title) {
            box = document.createElement("details");
            box.className = "sec";
            box.open = part.open;
            box.hidden = !form.schema.length;
            box.innerHTML = `<summary><span>${esc(part.title)}</span><em class="secn">${form.schema.length}</em><ha-icon class="chev" icon="mdi:chevron-down"></ha-icon></summary>`;
            box.appendChild(form);
            wrap.appendChild(box);
          } else wrap.appendChild(form);
          forms.push({ form, part, box });
        }
        this._forms = forms.map((x) => x.form);
        this._form = forms[0] ? forms[0].form : null;
        const want = this._want;
        this._want = null;
        if (want) this._revealField(want);
      });
    }

    // ---------- set-up wizard ----------
    async _openWizard(w) {
      const el = this._$("wiz");
      el.hidden = false;
      this._$("wizc").innerHTML = '<div class="e">LOOKING AROUND THE HOUSE…</div>';
      try {
        w = w || await this._hass.callWS({ type: "sentient/wizard", language: this._hass.language });
      } catch (e) {
        this._$("wizc").innerHTML = `<div class="e">${esc(e.message || e)}</div><div class="wizbar"><button class="btn ghost" data-act="wizlater">CLOSE</button></div>`;
        return;
      }
      this._wiz = { ...w, i: 0, draft: { ...w.data }, backupPipeline: false }  // the pipelines are the user's: changing them is their choice;
      this._wizGo(0);
    }

    _closeWizard() { this._$("wiz").hidden = true; this._wizForm = null; }

    _wizGo(i) {
      const W = this._wiz, steps = W.steps, last = steps.length;  // one extra step at the end: test & finish
      W.i = Math.max(0, Math.min(i, last));
      const dots = [...steps, { title: "Test" }].map((s, n) => `<i class="${esc(n === W.i ? "on" : n < W.i ? "done" : "")}"></i>`).join("");
      const head = (icon, title, blurb) => `<div class="wizh"><div class="wizdots">${dots}</div><div class="wizn">STEP ${W.i + 1} OF ${last + 1}</div></div>
        <div class="bh"><ha-icon icon="${esc(icon)}"></ha-icon><div><div class="bt">${esc(title).toUpperCase()}</div><div class="bs">${esc(blurb)}</div></div></div>`;
      const c = this._$("wizc");
      if (W.i === last) {
        const persona = W.draft.persona || W.persona;
        const quick = W.quick && W.quick.length ? `<div class="wizsug"><ha-icon icon="mdi:auto-fix"></ha-icon>FILLED IN FROM YOUR HOUSE — CHECK AND CHANGE ANYTHING</div>` : "";
        c.innerHTML = head("mdi:check-decagram-outline", "Test & finish", `That's it. Say hello on the speakers to check they work, then finish. Everything can be changed later under Settings.`)
          + quick
          + (W.own_agent ? `<label class="wizchk"><input type="checkbox" id="wizpipe" ${W.backupPipeline ? "checked" : ""}><span>Use <b>${esc(persona)} with backup</b> in my voice pipelines, so simple things still work if the AI is down</span></label>` : "")
          + `<div class="wizres" id="wizres"></div>
          <div class="wizbar"><button class="btn ghost" data-act="wizback">BACK</button><span></span><button class="btn ghost" data-act="wiztest"><ha-icon icon="mdi:speaker-play"></ha-icon> SAY HELLO</button><button class="btn ghost" data-act="wizdoctor"><ha-icon icon="mdi:stethoscope"></ha-icon> FINISH &amp; CHECK THE SETUP</button><button class="btn" data-act="wizdone">FINISH</button></div>`;
        const pipe = this._$("wizpipe");
        if (pipe) pipe.addEventListener("change", () => { W.backupPipeline = pipe.checked; });
        this._wizForm = null;
        return;
      }
      const st = steps[W.i];
      const suggested = st.schema.filter((sc) => (W.suggested || []).includes(sc.name)).length;
      c.innerHTML = head(st.icon, st.title, st.blurb)
        + (suggested ? `<div class="wizsug"><ha-icon icon="mdi:auto-fix"></ha-icon>FILLED IN FROM YOUR HOUSE — CHECK AND CHANGE ANYTHING</div>` : "")
        + `<div class="formwrap" id="wizform"><div class="e">LOADING…</div></div>
        <div class="wizbar">${W.i ? '<button class="btn ghost" data-act="wizback">BACK</button>' : '<button class="btn ghost" data-act="wizlater">LATER</button>'}<span id="wizst"></span>${W.i ? "" : '<button class="btn ghost" data-act="wizquick"><ha-icon icon="mdi:lightning-bolt-outline"></ha-icon> USE EVERYTHING SUGGESTED</button>'}<button class="btn" data-act="wiznext">NEXT</button></div>`;
      loadForm().then((ok) => {
        if (this._wiz !== W || W.i !== steps.indexOf(st)) return;
        const wrap = this._$("wizform");
        if (!ok) { wrap.innerHTML = '<div class="e">THE FORM COULDN\'T LOAD · REFRESH THE PAGE</div>'; return; }
        const form = document.createElement("ha-form");
        form.hass = this._hass;
        form.schema = st.schema;
        form.data = W.draft;
        form.computeLabel = (sc) => W.labels[sc.name] || sc.name;
        form.computeHelper = (sc) => W.helpers[sc.name] || "";
        form.localizeValue = (key) => W.selector[key] || key.split(".").pop();
        form.addEventListener("value-changed", (ev) => { W.draft = { ...ev.detail.value }; form.data = W.draft; });
        wrap.innerHTML = "";
        wrap.appendChild(form);
        this._wizForm = form;
      });
    }

    async _wizNext() {
      const W = this._wiz, st = W.steps[W.i];
      const data = {};
      for (const sc of st.schema) { const v = W.draft[sc.name]; if (v !== undefined && v !== null && v !== "") data[sc.name] = v; }
      const status = this._$("wizst");
      if (status) { status.textContent = "SAVING…"; status.className = ""; }
      try {
        const res = await this._hass.callWS({ type: "sentient/wizard/save", step: st.id, data });
        W.draft = { ...W.draft, ...res.data };
        this._settings = null;  // the Settings tab reloads with these
        this._wizGo(W.i + 1);
      } catch (e) {
        if (status) { status.textContent = String(e.message || e).toUpperCase(); status.className = "warn"; }
      }
    }

    async _wizQuick() {
      // one tap: every step takes the house's suggestions (never over anything already chosen), then test & finish
      const W = this._wiz, status = this._$("wizst");
      if (status) { status.textContent = "SAVING…"; status.className = ""; }
      try {
        const res = await this._hass.callWS({ type: "sentient/wizard/quick" });
        W.draft = { ...W.draft, ...res.data };
        W.quick = res.filled || [];
        this._settings = null;  // the Settings tab reloads with these
        this._wizGo(W.steps.length);
      } catch (e) {
        if (status) { status.textContent = String(e.message || e).toUpperCase(); status.className = "warn"; }
      }
    }

    async _wizTest() {
      const out = this._$("wizres");
      out.innerHTML = '<div class="e">SAYING HELLO…</div>';
      try {
        const r = await this._hass.callWS({ type: "sentient/wizard/finish", test: true });
        out.innerHTML = r.spoken
          ? `<div class="r"><ha-icon icon="mdi:check-circle-outline"></ha-icon><b>Said on ${esc((r.speakers || []).map((s) => (this._hass.states[s] || {}).attributes ? this._hass.states[s].attributes.friendly_name || s : s).join(", "))}</b></div>`
          : `<div class="r warn"><ha-icon icon="mdi:alert-outline"></ha-icon><b>Not said: ${esc(String(r.reason || "").replace(/_/g, " "))}</b></div>`;
      } catch (e) {
        out.innerHTML = `<div class="r bad"><ha-icon icon="mdi:alert-outline"></ha-icon><b>${esc(e.message || e)}</b></div>`;
      }
    }

    async _wizFinish() {
      const W = this._wiz;
      if (W.own_agent && W.backupPipeline) {
        try {
          const { pipelines } = await this._hass.callWS({ type: "assist_pipeline/pipeline/list" });
          const main = W.draft.voice_agent;
          for (const p of pipelines || []) {
            if (!main || p.conversation_engine !== main) continue;
            const { id, ...rest } = p;
            await this._hass.callWS({ type: "assist_pipeline/pipeline/update", pipeline_id: id, ...rest, conversation_engine: W.own_agent });
          }
        } catch (e) { /* the pipeline can be changed by hand */ }
      }
      try { await this._hass.callWS({ type: "sentient/wizard/finish" }); } catch (e) { /* closes anyway */ }
      this._closeWizard();
      this._render();
    }

    _status(text, kind) {
      const el = this._$("status");
      if (el) { el.textContent = text; el.className = kind || ""; }
    }

    // SAVE and UNDO CHANGES wake up once something on the page differs from what's saved
    _setDirty(on) {
      this._dirty = on;
      const bar = this._$("body")?.querySelector(".bar.savebar");
      if (!bar) return;
      bar.classList.toggle("dirty", on);
      for (const b of bar.querySelectorAll('[data-act="save"],[data-act="reset"]')) b.disabled = !on;
    }

    _settingParents(name) {
      const S = this._settings || {};
      const any = S.depends_any?.[name], parent = S.depends?.[name];
      return Array.isArray(any) ? any : parent ? [parent] : [];
    }

    // Open the section a setting is in, bring it into view and light it for a moment. Home Assistant's form draws its
    // rows a moment after it is given them, so this waits for the row; for a hidden setting show a visible parent.
    async _revealField(name) {
      const forms = this._forms || [];
      let form = forms.find((f) => f.schema.some((x) => x.name === name));
      const seen = new Set([name]), pending = [...this._settingParents(name)];
      while (!form && pending.length) {
        name = pending.shift();
        if (seen.has(name)) continue;
        seen.add(name);
        form = forms.find((f) => f.schema.some((x) => x.name === name));
        if (!form) pending.push(...this._settingParents(name));
      }
      if (!form) return;
      const box = form.closest("details.sec");
      if (box) box.open = true;
      for (let i = 0; i < 20 && form.isConnected; i++) {
        const row = [...(form.shadowRoot || form).querySelectorAll("*")].find((n) => n.name === name || n.schema?.name === name);
        if (row && row.getBoundingClientRect().height) { this._point(row, "center"); return; }
        await new Promise((r) => setTimeout(r, 100));
      }
      if (form.isConnected) this._point(box || form);
    }

    _settingsHelper(field) {
      const S = this._settings;
      return (S.helpers[field.name] || "").replace("{night_temperature_range}", S.night_temperature_range);
    }

    _applySettingsSave(result) {
      const S = this._settings;
      S.data = result.data;
      S.temperature_unit = result.temperature_unit;
      S.night_temperature_range = result.night_temperature_range;
      if (!result.temperature_fields) return;
      const fields = new Map(result.temperature_fields.map((field) => [field.name, field]));
      for (const group of S.groups) group.schema = group.schema.map((field) => fields.get(field.name) || field);
    }

    async _save() {
      const g = this._settings.groups.find((x) => x.id === this._group);
      if (!g) return;
      // Only what was changed on this page is sent (an emptied field as "", which clears it). Sending every field put
      // back older values over anything changed by voice or on another screen since the page was opened.
      const data = {};
      for (const { name } of g.schema) if (!same(this._draft[name], this._base[name])) data[name] = this._draft[name] ?? "";
      if (!Object.keys(data).length) { this._setDirty(false); this._status("NOTHING TO SAVE", "ok"); return; }
      this._status("SAVING…");
      try {
        const res = await this._hass.callWS({
          type: "sentient/settings/save", group: g.id, data, temperature_unit: this._settings.temperature_unit,
          ...(g.id === "health" && { health_ignore_baseline: this._healthIgnoreBaseline }),
        });
        this._applySettingsSave(res);
        this._shist = undefined;  // the front page's Recent changes shows this save next time
        this._enAt = 0; this._en = null;  // energy card follows its on/off setting
        this._mtrAt = 0; this._mtr = null;  // the meters card does too
        if (this._group !== g.id) return;
        if (res.temperature_fields) this._drawBody();
        else {
          this._draft = { ...res.data };
          this._base = { ...res.data };
          this._healthIgnoreBaseline = [...(this._draft.health_ignore || [])];
          for (const f of (this._forms && this._forms.length ? this._forms : [this._form])) if (f) f.data = this._draft;
        }
        this._setDirty(false);
        this._status("SAVED ✓", "ok");
      } catch (e) {
        // the integration names the field it wouldn't take ("… @ data['night_volume']"): say it in the page's words and show it
        const text = e.message || String(e), field = /@ data\['([^']+)'\]/.exec(text)?.[1];
        const label = field && this._settings.labels[field];
        this._status(label ? `${label}: ${text.replace(/ for dictionary value.*| @ data\[.*/s, "")}` : text, "bad");
        if (label) this._revealField(field);
      }
    }

    _drawMemories() {
      if (!this._editorOpen() || this._group !== "memories") return;
      const body = this._$("body");
      const items = this._memories || [];
      const q = (this._find || "").toLowerCase().trim();
      const shown = q ? items.filter((m) => m.text.toLowerCase().includes(q) || m.category.includes(q)) : items;
      const cats = this._cats || [];
      const opts = (sel) => cats.map((c) => `<option value="${esc(c)}"${c === sel ? " selected" : ""}>${c[0].toUpperCase() + c.slice(1)}</option>`).join("");
      const byCat = {};
      items.forEach((m) => { byCat[m.category] = (byCat[m.category] || 0) + 1; });
      const keepFocus = this.shadowRoot.activeElement && this.shadowRoot.activeElement.id === "mfind";
      const rows = shown.map((m) => this._editing === m.id
        ? `<form class="r edit" data-form="edit" data-id="${esc(m.id)}"><ha-icon icon="${esc(CAT_ICON[m.category] || "mdi:brain")}"></ha-icon>
            <input name="text" value="${esc(m.text)}" autocomplete="off"><select name="category">${opts(m.category)}</select>
            <button class="btn sm" type="submit">SAVE</button><a class="x" data-act="noedit" title="Cancel">✕</a></form>`
        : `<div class="r mem"><ha-icon icon="${esc(CAT_ICON[m.category] || "mdi:brain")}"></ha-icon><b class="wrap" data-act="edit" data-id="${esc(m.id)}" title="Tap to edit">${esc(m.text)}${(m.links || []).length || m.expires ? `<small>${m.expires && !m.pinned ? "UNTIL " + esc(new Date(m.expires).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" }).toUpperCase()) : ""}${m.expires && !m.pinned && (m.links || []).length ? " · " : ""}${(m.links || []).length ? "ABOUT " + esc(m.links.map((l) => l.startsWith("area:") ? l.slice(5).replace(/_/g, " ") : String((this._hass.states[l] || {}).attributes?.friendly_name || l)).join(", ").toUpperCase()) : ""}</small>` : ""}</b>
            <s>${esc(m.category).toUpperCase()}${m.basis === "guess" ? " · A GUESS" : m.basis === "confirmed" ? " · CONFIRMED" : ""}</s><u>${day(m.created)}${m.hits ? ` · USED ${m.hits}×` : ""}</u>
            <a class="x${m.pinned ? " pin" : ""}" data-act="pin" data-id="${esc(m.id)}" title="${m.pinned ? "Pinned: always given to the voice — tap to unpin" : "Pin: always give this to the voice"}"><ha-icon icon="${m.pinned ? "mdi:pin" : "mdi:pin-outline"}"></ha-icon></a><a class="x" data-act="edit" data-id="${esc(m.id)}" title="Edit">✎</a><a class="x" data-act="forget" data-id="${esc(m.id)}" data-text="${esc(m.text)}" title="Forget">✕</a></div>`).join("");
      body.innerHTML = `<div class="bh"><ha-icon icon="mdi:brain"></ha-icon><div><div class="bt">MEMORIES</div>
          <div class="bs">What the house knows and shares with every voice assistant. Tap one to edit it.</div></div>
          <div class="chips">${Object.entries(byCat).map(([c, n]) => `<span>${esc(c).toUpperCase()} ${n}</span>`).join("")}</div></div>
        <form class="add" data-form="add"><ha-icon icon="mdi:plus"></ha-icon><input name="text" placeholder="Add a memory, e.g. “The bins go out on Thursday night”" autocomplete="off">
          <select name="category">${opts("fact")}</select><button class="btn sm" type="submit">ADD</button></form>
        <div class="find"><ha-icon icon="mdi:magnify"></ha-icon><input id="mfind" placeholder="Search ${items.length} memories…" value="${esc(this._find || "")}" autocomplete="off"></div>
        <div class="list">${rows || `<div class="e">${q ? "NOTHING MATCHES" : "NOTHING REMEMBERED YET · SAY “REMEMBER THAT…”"}</div>`}</div>`;
      if (keepFocus) { const f = this._$("mfind"); f.focus(); f.setSelectionRange(f.value.length, f.value.length); }
      if (this._editing) { const i = body.querySelector("form.edit input"); if (i) i.focus(); }
    }

    // ---------- people ----------
    _peopleOn() {
      const data = this._settings && this._settings.data;
      return data ? !!data.people_profiles : !!(this._ppl && this._ppl.on);
    }

    async _loadPeople() {
      try { this._ppl = await this._hass.callWS({ type: "sentient/people" }); }
      catch (e) { this._ppl = { on: false, people: [], err: e.message || String(e) }; }
      this._drawPeople();
      if (ON_TABS[this._view]) this._drawManage();
    }

    // one change on the page: the answer is the whole page as it is now
    async _peopleDo(msg) {
      this._pSay = null;
      try {
        const res = await this._hass.callWS(msg);
        if (res && res.people) this._ppl = res;
        this._pMem = null;
        return res;
      } catch (e) { this._pSay = e.message || String(e); return null; }
      finally { this._drawPeople(); }
    }

    _personMemory(id, action, extra) { return this._peopleDo({ type: "sentient/people/memory", memory_id: id, action, ...(extra || {}) }); }

    async _personSave(form) {
      const f = form.elements, id = form.dataset.id;
      const person = { name: f.name.value, kind: f.kind.value, person: f.person.value || null, voice_id: f.voice_id.value || null,
        face: f.face.value || null, own_login: f.own_login.checked, face_photos: f.face_photos.checked, style: f.style.value };
      this._pDraft = person;  // what was typed stays if it's refused
      const res = await this._peopleDo({ type: "sentient/people/save", person: id ? { id, ...person } : person, ...(id ? {} : { agreed: f.agreed.checked }) });
      if (!res) return;
      this._pEdit = this._pDraft = null;
      if (res.saved) this._pWho = res.saved;
      this._drawPeople();
    }

    async _personDelete(id) {
      const voice = !!this._$("pvoice")?.checked, photos = !!this._$("pphotos")?.checked;
      if (!confirmT("Delete this person and everything kept for them? This can't be undone.")) return;
      const res = await this._peopleDo({ type: "sentient/people/delete", person_id: id, voice, photos });
      if (!res) return;
      this._pWho = null;
      const failed = res.failed || [];
      this._pSay = [failed.includes("voice") ? T("Their saved voice couldn't be deleted. Delete it in Sentient Voice Recognition.") : "",
        failed.includes("photos") ? T("Their face photos couldn't be deleted. Delete them in Frigate.") : "",
        failed.includes("disk") ? T("The change couldn't be written to disk yet. Check the free space.") : ""].filter(Boolean).join(" ") || null;
      this._drawPeople();
    }

    _personRow(m, whose) {
      const P = this._ppl, basis = { said: "SAID ALOUD", told: "TYPED IN", guess: "A GUESS", confirmed: "CONFIRMED" };
      if (this._pMem === m.id) return `<form class="r edit" data-form="pmem" data-id="${esc(m.id)}"><ha-icon icon="mdi:pencil-outline"></ha-icon>
        <input name="text" aria-label="Memory" value="${esc(m.text)}" autocomplete="off"><button class="btn sm" type="submit">SAVE</button><button class="btn sm ghost" type="button" data-act="pmno">CANCEL</button></form>`;
      const levels = ["everyday", "personal", ...(whose && (whose.mine || m.level === "private") ? ["private"] : [])];
      return `<div class="r pmem"><ha-icon icon="${m.level === "private" && whose ? "mdi:lock-outline" : esc(CAT_ICON[m.category] || "mdi:brain")}"></ha-icon>
        <b class="wrap"><span data-act="pmedit" data-id="${esc(m.id)}">${esc(m.text)}</span><small><span>${basis[m.basis] || basis.said}</span> · <span>${esc(day(m.created))}</span> · ${m.used ? `<span>LAST USED</span> <span>${esc(day(m.used))}</span>` : "<span>NOT USED YET</span>"}</small></b>
        <div class="pmc">${whose ? `<select data-pmem="level" data-id="${esc(m.id)}" aria-label="How private">${levels.map((l) => `<option value="${l}"${l === m.level ? " selected" : ""}>${l[0].toUpperCase() + l.slice(1)}</option>`).join("")}</select>` : ""}
          ${P.admin ? `<select data-pmem="move" data-id="${esc(m.id)}" aria-label="Whose?">${whose ? "" : "<option selected disabled>Whose?</option>"}${P.people.map((p) => `<option value="${esc(p.id)}"${whose && p.id === whose.id ? " selected" : ""}>${esc(p.name)}</option>`).join("")}<option value="">Everybody</option></select>` : ""}
          <button class="x" data-act="pmedit" data-id="${esc(m.id)}" title="Edit">✎</button><button class="x" data-act="pmdel" data-id="${esc(m.id)}" title="Delete">✕</button></div></div>`;
    }

    _personForm(P, who) {
      const v = this._pDraft || who || { kind: "adult" };
      const pick = (name, label, rows, now) => `<label><span>${label}</span><select name="${name}"><option value="">None</option>${rows.map((r) => `<option value="${esc(r.id)}"${r.id === now ? " selected" : ""}>${esc(r.name)}</option>`).join("")}${now && !rows.some((r) => r.id === now) ? `<option value="${esc(now)}" selected>${esc(who && who.voice_name && name === "voice_id" ? who.voice_name : now)}</option>` : ""}</select></label>`;
      const tick = (name, label, on, cls) => `<label class="tick ${cls || ""}"><input type="checkbox" name="${name}"${on ? " checked" : ""}><span>${label}</span></label>`;
      return `<form class="pform" data-form="person" data-kind="${v.kind === "child" ? "child" : "adult"}" data-id="${esc(who ? who.id : "")}">
        <label><span>Name</span><input name="name" maxlength="40" value="${esc(v.name || "")}" autocomplete="off" required></label>
        <label><span><span>Adult</span> / <span>Child</span></span><select name="kind"><option value="adult"${v.kind === "child" ? "" : " selected"}>Adult</option><option value="child"${v.kind === "child" ? " selected" : ""}>Child</option></select></label>
        <div class="hint kid">A child is never told apart by voice or face, and nothing is learned about them automatically.</div>
        ${pick("person", "Home Assistant person (their login and phone)", P.persons || [], v.person)}
        ${tick("own_login", "Nobody else uses this login", v.own_login)}
        <div class="grown">${pick("voice_id", "Saved voice", P.voices || [], v.voice_id)}
          ${P.voices_need_update ? '<div class="hint">Update Sentient Voice Recognition to link a saved voice.</div>' : ""}
          ${pick("face", "Name in Frigate's face library", (P.faces || []).map((f) => ({ id: f, name: f })), v.face)}
          ${tick("face_photos", "Their face photo may go to the AI with a clip, to tell who it is", v.face_photos)}</div>
        <label><span>How they like being spoken to</span><input name="style" maxlength="200" value="${esc(v.style || "")}" autocomplete="off"></label>
        ${who ? "" : tick("agreed", "They're here and they agree to this, or I'm this child's parent", false)}
        <div class="row"><button class="btn sm" type="submit">SAVE</button><button class="btn sm ghost" type="button" data-act="pmno">CANCEL</button></div></form>`;
    }

    _drawPeople() {
      if (!this._editorOpen() || this._group !== "people") return;
      const body = this._$("body") || this._$("sheetb"), P = this._ppl;
      if (!P) { body.innerHTML = '<div class="e">LOADING…</div>'; return; }
      if (!P.on) { body.innerHTML = `<div class="e">${P.err ? esc(P.err) : "OFF"}</div>`; return; }
      const say = this._pSay ? `<div class="note" role="alert">${esc(this._pSay)}</div>` : "";
      const head = (title, sub, extra) => `<div class="bh"><ha-icon icon="mdi:account-group-outline"></ha-icon><div><div class="bt">${title}</div><div class="bs">${sub}</div></div>${extra || ""}</div>${say}`;
      const back = '<button class="btn sm ghost" data-act="pback"><ha-icon icon="mdi:arrow-left"></ha-icon><span>PEOPLE</span></button>';
      const who = P.people.find((p) => p.id === this._pWho) || (!P.admin && P.people[0]) || null;
      if (this._pEdit && P.admin) {
        body.innerHTML = head(this._pEdit === "new" ? "ADD SOMEBODY" : esc(who ? who.name : ""), "") + this._personForm(P, this._pEdit === "new" ? null : who);
        return;
      }
      this._pDraft = null;
      if (who) {
        const links = [who.kind === "child" ? "CHILD" : "", who.person ? "PHONE" : "", who.voice_id ? "VOICE" : "", who.face ? "FACE" : ""].filter(Boolean);
        body.innerHTML = head(esc(who.name), "Everyday: used when it's probably them. Personal: only when it's certain. Private: never spoken and never given to an AI.",
          `<div class="chips">${links.map((l) => `<span>${l}</span>`).join("")}</div>`)
          + (P.admin ? `<div class="pbar">${back}<button class="btn sm ghost" data-act="pedit" data-id="${esc(who.id)}">EDIT</button></div>` : "")
          + `<div class="h"><span class="t">MEMORIES</span><i></i><em>${who.memories.length + who.hidden}</em></div>
            <div class="list">${who.memories.map((m) => this._personRow(m, who)).join("") || (who.hidden ? "" : '<div class="e">NOTHING KEPT YET</div>')}
            ${who.hidden ? `<div class="r"><ha-icon icon="mdi:lock-outline"></ha-icon><b class="wrap">Private notes only they can read</b><u>${who.hidden}</u></div>` : ""}</div>`
          + (who.usual.length ? `<div class="h"><span class="t">USUAL LEVELS</span><i></i></div>${who.usual.map((u) => `<div class="r"><ha-icon icon="mdi:tune-variant"></ha-icon><b>${esc(u.name)}</b><u>${esc(u.level + u.unit)}</u></div>`).join("")}` : "")
          + (P.admin ? `<div class="h"><span class="t">DELETE THIS PERSON</span><i></i></div><div class="pform">
              <div class="hint">Deletes their profile, memories and preferences.</div>
              ${who.voice_id ? '<label class="tick"><input type="checkbox" id="pvoice" checked><span>Delete their saved voice too</span></label>' : ""}
              ${who.face ? '<label class="tick"><input type="checkbox" id="pphotos"><span>Delete their face photos from Frigate too</span></label>' : ""}
              <div class="row"><button class="btn sm ghost danger" data-act="pdelete" data-id="${esc(who.id)}">DELETE</button></div></div>` : "")
          + this._peopleLimits();
        return;
      }
      const c = P.certainty || { requests: 0 }, ask = P.to_confirm || [], lost = P.unclaimed || [];
      body.innerHTML = head("PEOPLE", "What Sentient keeps for each person, and how it tells who's asking.",
        P.admin ? '<button class="btn sm" data-act="pedit">ADD SOMEBODY</button>' : "")
        + (P.people.map((p) => `<button class="r mgrow" data-act="popen" data-id="${esc(p.id)}"><ha-icon icon="${p.kind === "child" ? "mdi:account-child-outline" : "mdi:account-outline"}"></ha-icon><b>${esc(p.name)}</b><u><span>MEMORIES</span> ${p.memories.length + p.hidden}</u><ha-icon class="go" icon="mdi:chevron-right"></ha-icon></button>`).join("") || '<div class="e">NOBODY ADDED YET</div>')
        + (ask.length ? `<div class="h"><span class="t">WHOSE ARE THESE?</span><i></i><em>${ask.length}</em></div><div class="hint">These name somebody. Until you say, anyone can be told them.</div>
          ${ask.map((m) => `<div class="r prop"><ha-icon icon="mdi:help-circle-outline"></ha-icon><b class="wrap">${esc(m.text)}</b><button class="btn sm" data-act="pmgive" data-id="${esc(m.id)}" data-to="${esc(m.suggest)}">${esc((P.people.find((p) => p.id === m.suggest) || {}).name || "")}</button><button class="btn sm ghost" data-act="pmgive" data-id="${esc(m.id)}">EVERYBODY</button></div>`).join("")}` : "")
        + (lost.length ? `<div class="h"><span class="t">FOR SOMEBODY WITHOUT A PROFILE</span><i></i><em>${lost.length}</em></div><div class="hint">Nobody is told these until you move them.</div>${lost.map((m) => this._personRow(m, null)).join("")}` : "")
        + (P.admin ? `<div class="h"><span class="t">HOW SURE IT'S BEEN THIS WEEK</span><i></i></div>${c.requests ? `<div class="chips pcert"><span><span>SURE</span> ${c.levels.sure}</span><span><span>PROBABLY</span> ${c.levels.probably}</span><span><span>NOT SURE</span> ${c.levels.unsure}</span></div>
          ${c.matched ? `<div class="r"><ha-icon icon="mdi:account-voice"></ha-icon><b class="wrap">Strong voice matches</b><u>${c.strong} / ${c.matched}</u></div><div class="r"><ha-icon icon="mdi:chart-bell-curve"></ha-icon><b class="wrap">Usual voice score</b><u>${c.middle} · ≥ ${c.strong_from}</u></div>` : ""}` : '<div class="e">NOTHING HEARD YET</div>'}` : "")
        + this._peopleLimits();
    }

    _peopleLimits() {
      return `<div class="h"><span class="t">WHAT TO KNOW</span><i></i></div>
        <div class="hint">Being recognised never unlocks a door, changes the alarm or skips a confirmation.</div>
        <div class="hint">Backups made earlier still hold what you delete here, and anything already sent to your AI can't be called back.</div>
        <div class="hint">A Home Assistant administrator can open the files Sentient keeps, private notes included.</div>`;
    }

    // ---------- camera spots ----------
    async _loadGames() {
      try { this._games = await this._hass.callWS({ type: "sentient/games" }); } catch (e) { this._games = { enabled: false, games: [], err: e.message || String(e) }; }
      this._drawGames();
    }

    // what the Games page just did, shown on the page itself (a pop-up can be hidden by phone apps)
    _gameSay(text, cls) {
      this._gmsg = text ? { text, cls } : null;
      const el = this._$("gmsg");
      if (el) { el.textContent = text || ""; el.className = "gmsg " + (cls || ""); el.hidden = !text; }
    }

    async _gameDo(msg) {
      this._gameSay(msg.op === "from_template" || (msg.op === "save" && !msg.game) ? "CREATING THE GAME…" : "SAVING…", "warn");
      try {
        const r = await Promise.race([
          this._hass.callWS({ type: "sentient/games/edit", ...msg }),
          new Promise((_, reject) => setTimeout(() => reject(new Error("No answer from Home Assistant. Check the connection and try again.")), 20000)),
        ]);
        this._games = { ...(this._games || {}), enabled: true, games: r.games };
        this._gmsg = { text: msg.op === "from_template" || (msg.op === "save" && !msg.game) ? "GAME CREATED ✓" : "SAVED ✓", cls: "ok" };
        this._drawGames();
        return true;
      } catch (e) {
        this._gameSay(String((e && e.message) || e || "Something went wrong").toUpperCase(), "bad");
        return false;
      }
    }

    _drawGames() {
      const wrap = this._$("gamewrap");
      if (!wrap || this._group !== "games") return;
      const G = this._games || { enabled: false, games: [] };
      if (!G.enabled) {
        wrap.innerHTML = `<div class="h"><span class="t">YOUR GAMES</span><i></i></div><div class="e">${G.err ? esc(G.err) : "SWITCH STORY GAMES ON ABOVE AND PRESS SAVE TO WRITE GAMES"}</div>`;
        return;
      }
      const list = G.games || [];
      if (!this._gid || !list.find((x) => x.id === this._gid)) this._gid = list[0] ? list[0].id : null;
      const cur = list.find((x) => x.id === this._gid);
      const kinds = G.kinds || ["place", "item", "flag", "person", "clue", "note"];
      const entries = cur ? [...cur.entries].sort((a, b) => kinds.indexOf(a.kind) - kinds.indexOf(b.kind)) : [];
      const on = list.find((x) => x.active);
      const gm = this._gmsg;
      wrap.innerHTML = `<div class="h"><span class="t">YOUR GAMES</span><i></i><em>${list.length}</em></div>
        <div id="gmsg" class="gmsg ${gm ? esc(gm.cls) : ""}" role="status"${gm ? "" : " hidden"}>${gm ? esc(gm.text) : ""}</div>
        ${on ? `<div class="row"><span class="hint">PLAYING NOW: ${esc(on.name).toUpperCase()}</span><button class="btn sm ghost" data-act="gstop">PUT AWAY</button></div>` : ""}
        <div class="row">${list.map((x) => `<button class="btn sm${x.id === this._gid ? "" : " ghost"}" data-act="gopen" data-id="${esc(x.id)}">${esc(x.name).toUpperCase()}${x.active ? " ▶" : ""}</button>`).join("")}
          <button class="btn sm ghost" data-act="gnew">+ NEW GAME</button></div>
        ${this._gnew ? `<div class="row"><span class="hint">START FROM</span><button class="btn sm${this._gtpl ? " ghost" : ""}" data-act="gtpl" data-id="">BLANK GAME</button>
          ${(G.templates || []).map((t) => `<button class="btn sm${this._gtpl === t.id ? "" : " ghost"}" data-act="gtpl" data-id="${esc(t.id)}" title="${esc(t.about)}">${esc(t.name).toUpperCase()}</button>`).join("")}</div>` : ""}
        ${this._gnew && this._gtpl ? (() => { const t = (G.templates || []).find((x) => x.id === this._gtpl); return t ? `<form class="gform" data-form="gtemplate" data-id="${esc(t.id)}">
          <div class="hint">${esc(t.about)} CHANGE ANY NAME OR ROOM; LEAVE A BLANK TO USE THE DEFAULT. YOU CAN EDIT THE GAME AFTERWARDS.</div>
          ${t.fields.map((f) => `<div class="add"><ha-icon icon="mdi:pencil-outline"></ha-icon><input name="${esc(f.key)}" placeholder="${esc(f.label)}: ${esc(f.hint)}" value="${esc(f.default || "")}" autocomplete="off"></div>`).join("")}
          <div class="row"><button class="btn sm" type="submit">CREATE GAME</button><button class="btn sm ghost" type="button" data-act="gcancel">CANCEL</button></div></form>` : ""; })() : ""}
        ${(this._gnew && !this._gtpl) || (!this._gnew && cur) ? `<form class="gform" data-form="game" data-id="${this._gnew ? "" : esc(cur.id)}">
          <div class="h"><span class="t">${this._gnew ? "NEW GAME" : "THE GAME"}</span><i></i></div>
          <div class="add"><ha-icon icon="mdi:dice-multiple-outline"></ha-icon><input name="name" placeholder="Name, e.g. Escape the flat" value="${this._gnew ? "" : esc(cur.name)}" autocomplete="off"></div>
          <div class="add"><ha-icon icon="mdi:map-outline"></ha-icon><input name="setting" placeholder="Setting: where it is and what is going on" value="${this._gnew ? "" : esc(cur.setting)}" autocomplete="off"></div>
          <div class="add"><ha-icon icon="mdi:script-text-outline"></ha-icon><input name="rules" placeholder="Rules for the game master: tone, hints, how strict" value="${this._gnew ? "" : esc(cur.rules)}" autocomplete="off"></div>
          <div class="row"><button class="btn sm" type="submit">${this._gnew ? "CREATE" : "SAVE GAME"}</button>
            ${this._gnew ? '<button class="btn sm ghost" type="button" data-act="gcancel">CANCEL</button>' : `<button class="btn sm ghost" type="button" data-act="gstart" data-id="${esc(cur.id)}">PLAY IT</button>
            <button class="btn sm ghost" type="button" data-act="grestart" data-id="${esc(cur.id)}">START THE STORY AGAIN</button>
            <button class="btn sm ghost" type="button" data-act="gdel" data-id="${esc(cur.id)}">DELETE GAME</button>`}</div></form>` : '<div class="e">NO GAMES YET · CREATE ONE, OR ASK THE VOICE TO MAKE ONE</div>'}
        ${cur && !this._gnew ? `<div class="h" style="margin-top:14px"><span class="t">${esc(cur.name).toUpperCase()}'S MEMORY</span><i></i><em>${entries.length}</em></div>
          <div class="hint">ONLY SHOWN TO A VOICE WHILE THIS GAME IS BEING PLAYED</div>
          ${entries.map((e) => `<div class="r"><ha-icon icon="mdi:bookmark-outline"></ha-icon><b class="wrap">${esc(e.key)}${e.value ? ` · ${esc(e.value)}` : ""}<small>${esc(e.kind)}</small></b>
              <a class="x" data-act="gedit" data-id="${esc(e.id)}" title="Change">✎</a><a class="x" data-act="gentrydel" data-id="${esc(e.id)}" title="Remove">✕</a></div>`).join("") || '<div class="e">NOTHING YET · IT FILLS IN AS THE GAME IS PLAYED</div>'}
          <form class="add" data-form="gentry" data-id="${esc(cur.id)}" data-entry="${esc(this._gedit || "")}">
            <select name="kind">${kinds.map((k) => `<option${(this._gkind || "item") === k ? " selected" : ""}>${esc(k)}</option>`).join("")}</select>
            <input name="key" placeholder="Name, e.g. brass key" value="${esc(this._gkey || "")}" autocomplete="off">
            <input name="value" placeholder="State, e.g. in the drawer" value="${esc(this._gval || "")}" autocomplete="off">
            <button class="btn sm" type="submit">${this._gedit ? "CHANGE" : "ADD"}</button></form>
          ${cur.log.length ? `<div class="h" style="margin-top:14px"><span class="t">THE STORY SO FAR</span><i></i><em>${cur.log.length}</em></div>
            ${cur.log.slice(-12).reverse().map((l) => `<div class="r dim"><ha-icon icon="mdi:history"></ha-icon><b class="wrap">${esc(l.text)}</b></div>`).join("")}` : ""}` : ""}`;
    }

    async _loadSpots() {
      try { this._spots = (await this._hass.callWS({ type: "sentient/spots" })).spots; } catch (e) { this._spots = []; }
      if (this._editorOpen()) { this._drawSide(); if (this._group === "spots") this._drawSpots(); }
    }

    _cameras() {
      return Object.values(this._hass.states).filter((s) => s.entity_id.startsWith("camera.") && s.state !== "unavailable")
        .map((s) => ({ id: s.entity_id, name: s.attributes.friendly_name || s.entity_id }))
        .sort((a, b) => a.name.localeCompare(b.name));
    }

    _snapUrl(cam) {
      const st = this._hass.states[cam];
      const pic = st && st.attributes.entity_picture;
      return pic ? `${pic}${pic.includes("?") ? "&" : "?"}t=${this._snapT || 0}` : "";
    }

    // a camera with live video only (a WebRTC Nest) answers with its integration's stand-in image: the server takes
    // a frame of the live video instead, which can take a few seconds
    async _checkStill(cam) {
      const key = `${cam}|${this._snapT || 0}`;
      if (!cam || this._stillKey === key) return;
      this._stillKey = key;
      const before = this._still || {};
      // a Nest says it's getting one; any other camera shows its own picture meanwhile
      this._still = before.cam === cam && before.picture ? before : { cam, waiting: this._hass.entities?.[cam]?.platform === "nest" };
      let res = {};
      try { res = await this._hass.callWS({ type: "sentient/spots/picture", camera: cam }); } catch (e) { /* can't tell: show what the camera gives */ }
      if (this._stillKey !== key) return;
      const was = this._still;
      this._still = { cam, none: res.usable === false, picture: res.picture || "" };
      if (!was.waiting && !!was.none === this._still.none && (was.picture || "") === this._still.picture) return;
      if (this._still.none) { this._drawing = false; this._draft_box = null; this._pts = []; }
      this._drawSpots();
    }

    _drawSpots() {
      if (!this._editorOpen() || this._group !== "spots") return;
      const cams = this._cameras();
      const spots = this._spots || [];
      if (!this._cam || !cams.find((c) => c.id === this._cam)) {
        const withSpot = spots.find((sp) => cams.find((c) => c.id === sp.camera));
        this._cam = withSpot ? withSpot.camera : (cams[0] && cams[0].id);
      }
      this._checkStill(this._cam);
      const still = this._still?.cam === this._cam ? this._still : {};
      const noStill = !!this._cam && !!(still.none || still.waiting);
      const here = spots.filter((sp) => sp.camera === this._cam);
      const box = (b, label, cls) => `<div class="box ${cls || ""}" style="left:${b[0] * 100}%;top:${b[1] * 100}%;width:${(b[2] - b[0]) * 100}%;height:${(b[3] - b[1]) * 100}%">${label ? `<span>${esc(label)}</span>` : ""}</div>`;
      const poly = (pts, label, cls) => `<svg class="shape ${cls || ""}" viewBox="0 0 100 100" preserveAspectRatio="none"><polygon points="${esc(pts.map((p) => `${p[0] * 100},${p[1] * 100}`).join(" "))}"/></svg>`
        + (label ? `<div class="box lbl" style="left:${Math.min(...pts.map((p) => p[0])) * 100}%;top:${Math.min(...pts.map((p) => p[1])) * 100}%;width:0;height:0;border:0;box-shadow:none"><span>${esc(label)}</span></div>` : "");
      const mark = (sp) => (sp.points && sp.points.length >= 3 ? poly(sp.points, sp.name) : box(sp.box, sp.name));
      const pts = this._pts || [];
      const draft = this._shape
        ? (pts.length ? poly(pts, this._spName || "new spot", "new") + pts.map((p) => `<i class="dotp" style="left:${p[0] * 100}%;top:${p[1] * 100}%"></i>`).join("") : "")
        : (this._draft_box ? box(this._draft_box, this._spName || "new spot", "new") : "");
      const ready = this._shape ? pts.length >= 3 : !!this._draft_box;
      const body = this._$("body");
      body.innerHTML = `<div class="bh"><ha-icon icon="mdi:selection-marker"></ha-icon><div><div class="bt">CAMERA SPOTS</div>
          <div class="bs">Name a part of a camera's picture — "the rabbit pen", "the drive" — and other names for it. Questions that mention it use the camera that can see it, and send the AI just that part. Draw a shape to leave out what's next to it (a neighbour's car).</div></div></div>
        <div class="spotgrid"><div>
          <div class="row"><select id="spcam">${cams.map((c) => `<option value="${esc(c.id)}"${c.id === this._cam ? " selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
            <button class="btn ghost sm" data-act="snap">↻ NEW PICTURE</button></div>
          <div class="snap${this._drawing ? " drawing" : ""}" id="snap">${noStill ? `<div class="e nostill">${still.waiting ? "Getting a picture from the live video…" : "This camera only gives live video, and no picture could be taken from it just now. Wait a moment, then tap New picture."}</div>` : this._cam ? `<img src="${esc(still.picture || this._snapUrl(this._cam))}" alt="" draggable="false">` : '<div class="e">NO CAMERAS</div>'}
            ${noStill ? "" : here.map(mark).join("")}${this._drawing ? draft : ""}</div>
          <div class="hint">${noStill ? "" : this._drawing ? (this._shape ? "TAP EACH CORNER OF THE AREA, THEN SAVE" : "DRAG ON THE PICTURE TO MARK THE SPOT") : "TIP: “DRAW IT” LETS YOU MARK IT YOURSELF — NO AI NEEDED"}</div>
        </div><div>
          <div class="h"><span class="t">TEACH A SPOT</span><i></i></div>
          <form class="add" data-form="spot"><ha-icon icon="mdi:tag-outline"></ha-icon><input name="name" id="spname" placeholder="Name, e.g. the drive" value="${esc(this._spName || "")}" autocomplete="off"></form>
          <form class="add" data-form="spot"><ha-icon icon="mdi:tag-multiple-outline"></ha-icon><input name="aliases" id="spalias" placeholder="Also called, e.g. driveway, parking space" value="${esc(this._spAlias || "")}" autocomplete="off"></form>
          <div class="row"><button class="btn sm" data-act="spfind"${noStill ? " disabled" : ""}>FIND IT WITH AI</button>
            <button class="btn ghost sm" data-act="spdraw"${noStill ? " disabled" : ""}>${this._drawing ? "STOP DRAWING" : "DRAW IT"}</button>
            ${this._drawing ? `<button class="btn ghost sm" data-act="spshape">${this._shape ? "BOX INSTEAD" : "SHAPE INSTEAD"}</button>` : ""}
            ${this._drawing && this._shape && pts.length ? `<button class="btn ghost sm" data-act="spundo">UNDO POINT</button>` : ""}
            ${this._drawing ? `<button class="btn sm" data-act="spsave" id="spsave"${ready ? "" : " disabled"}>SAVE SPOT</button>` : ""}</div>
          <div class="spmsg" id="spmsg">${esc(this._spMsg || "")}</div>
          <div class="h" style="margin-top:14px"><span class="t">ON THIS CAMERA</span><i></i><em>${here.length}</em></div>
          ${here.map((sp) => `<div class="r"><ha-icon icon="${esc(sp.points ? "mdi:vector-polygon" : "mdi:selection-marker")}"></ha-icon><b>${esc(sp.name)}</b>
              <input class="alias" data-alias="${esc(sp.name)}" value="${esc(sp.aliases || "")}" placeholder="also called…">
              <a class="x" data-act="spforget" data-id="${esc(sp.name)}" title="Forget">✕</a></div>`).join("") || '<div class="e">NONE YET</div>'}
          <div class="h" style="margin-top:14px"><span class="t">ASK THE CAMERA</span><i></i></div>
          <form class="add" data-form="look"><ha-icon icon="mdi:eye-outline"></ha-icon><input name="q" placeholder="${esc(here[0] ? `Is anything in ${esc(here[0].name)}?` : "What can you see?")}" autocomplete="off">
            <select name="spot"><option value="">Whole picture</option>${here.map((sp) => `<option>${esc(sp.name)}</option>`).join("")}</select><button class="btn sm" type="submit">ASK</button></form>
          <div class="spmsg ans" id="spans">${esc(this._lookAns || "")}</div>
        </div></div>`;
      this._$("spcam") && this._$("spcam").addEventListener("change", (ev) => { this._cam = ev.target.value; this._draft_box = null; this._pts = []; this._lookAns = ""; this._drawSpots(); });
      const nm = this._$("spname");
      if (nm) nm.addEventListener("input", (ev) => { this._spName = ev.target.value; });
      const al = this._$("spalias");
      if (al) al.addEventListener("input", (ev) => { this._spAlias = ev.target.value; });
      body.querySelectorAll("input.alias").forEach((inp) => inp.addEventListener("change", () => {
        this._hass.callWS({ type: "sentient/spots/aliases", name: inp.dataset.alias, aliases: inp.value })
          .then((r) => { this._spots = r.spots; }, (e) => window.alert(e.message || e));
      }));
      const snap = this._$("snap");
      if (snap && this._drawing) {
        const pos = (ev) => { const r = snap.getBoundingClientRect(); return [Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height))]; };
        if (this._shape) {
          snap.addEventListener("pointerdown", (ev) => { ev.preventDefault(); this._pts = [...(this._pts || []), pos(ev)]; this._drawSpots(); });
          return;
        }
        snap.addEventListener("pointerdown", (ev) => { ev.preventDefault(); snap.setPointerCapture(ev.pointerId); this._dragFrom = pos(ev); });
        snap.addEventListener("pointermove", (ev) => {
          if (!this._dragFrom) return;
          const [x, y] = pos(ev), [a, b] = this._dragFrom;
          this._draft_box = [Math.min(a, x), Math.min(b, y), Math.max(a, x), Math.max(b, y)];
          let el = snap.querySelector(".box.new");
          if (!el) { el = document.createElement("div"); el.className = "box new"; snap.appendChild(el); }
          const d = this._draft_box;
          Object.assign(el.style, { left: d[0] * 100 + "%", top: d[1] * 100 + "%", width: (d[2] - d[0]) * 100 + "%", height: (d[3] - d[1]) * 100 + "%" });
        });
        const end = () => { this._dragFrom = null; const b = this._$("spsave"); if (b && this._draft_box) b.disabled = false; };
        snap.addEventListener("pointerup", end);
        snap.addEventListener("pointercancel", end);
        snap.addEventListener("lostpointercapture", end);
      }
    }

    async _spotDo(kind) {
      const name = (this._spName || "").trim();
      const say = (t) => { this._spMsg = t; const m = this._$("spmsg"); if (m) m.textContent = t; };
      try {
        if (kind === "find") {
          if (!name) return say("Give the spot a name first.");
          say(`Looking for ${name}…`);
          const res = await this._hass.callWS({ type: "sentient/spots/learn", camera: this._cam, name });
          this._spots = res.spots; this._spName = ""; say(`Found ${res.result.name}.`);
        } else if (kind === "save") {
          if (!name) return say("Give the spot a name first.");
          const pts = this._pts || [];
          if (this._shape ? pts.length < 3 : !this._draft_box) return say(this._shape ? "Tap at least three corners first." : "Drag on the picture to mark it first.");
          const req = { type: "sentient/spots/set", camera: this._cam, name, box: this._draft_box || [0, 0, 1, 1], aliases: this._spAlias || "" };
          if (this._shape) req.points = pts;
          const res = await this._hass.callWS(req);
          this._spots = res.spots; this._spName = ""; this._spAlias = ""; this._draft_box = null; this._pts = []; this._drawing = false; say(`Saved ${res.result.name}.`);
        }
      } catch (e) { say(e.message || String(e)); }
      this._drawSide(); this._drawSpots();
    }



    // ---------- named routines ----------
    async _loadShortcuts() {
      try { this._sc = (await this._hass.callWS({ type: "sentient/shortcuts" })).items || []; } catch (e) { this._sc = []; }
      if (this._editorOpen()) { this._drawSide(); if (this._group === "shortcuts" && !this._scEdit) { this._drawShortcuts(); this._teach(); } }
      else this._render();  // routine buttons on the overview
    }

    // a routine learned by watching: the same lesson as "watch this" by voice, so either can start or finish it
    async _teach(action, more) {
      const say = (text) => { const m = this._$("tchmsg"); if (m) m.textContent = text; };
      try {
        const r = await this._hass.callWS({ type: "sentient/teach", ...(action ? { action } : {}), ...(more || {}) });
        this._tch = r; this._sc = r.items;
        if (action === "save") { this._drawSide(); this._drawShortcuts(); } else this._drawTeach();
        if (action === "finish" && r.stage === "watching") say(T("Nothing it can learn has changed yet."));
      } catch (e) { if (action) say(e.message || String(e)); }
      clearTimeout(this._tchT);
      if (this._tch && this._tch.stage && this.isConnected && this._$("teach") && document.visibilityState !== "hidden")
        this._tchT = setTimeout(() => { if (this._$("teach")) this._teach(); }, 2000);
    }

    _drawTeach() {
      const box = this._$("teach"), t = this._tch;
      if (!box) return;
      if (!t || !t.enabled) { box.innerHTML = ""; this._tchShown = null; return; }
      const list = JSON.stringify([t.stage, t.steps, t.remind, t.left_out]);
      if (box.firstChild && list === this._tchShown) return;  // the same as before: leave the name being typed alone
      const typed = (this._$("tchname") || {}).value;
      this._tchShown = list;
      const row = (icon, name, said, id) => `<div class="r"><ha-icon icon="${icon}"></ha-icon><b>${esc(name)}</b><s>${esc(said)}</s>
          ${id && t.stage === "naming" ? `<a class="x" data-act="tchdrop" data-id="${esc(id)}" title="Leave this out">✕</a>` : ""}</div>`;
      const seen = (t.steps || []).map((s) => row("mdi:check", s.name, s.said, s.entity)).join("")
        + (t.remind || []).map((s) => row("mdi:bell-outline", s.name, T("tells you if it's still open"), s.entity)).join("")
        + (t.left_out || []).map((s) => `<div class="hint">${esc(s.name)}: ${esc(s.why)}</div>`).join("");
      box.innerHTML = `<div class="card ml"><div class="h"><span class="t">SHOW IT A ROUTINE</span><i></i></div>
        ${!t.stage ? '<div class="hint">Do it once by hand and it becomes a routine. Press Watch me, or say “watch this” to any voice assistant.</div>'
    : t.stage === "watching" ? '<div class="hint">Watching. Do what you want it to learn, then press Done.</div>' : '<div class="hint">This is what it will do when you ask for it. Give it a name to keep it.</div>'}
        ${seen}${t.stage === "naming" ? `<input id="tchname" class="tchname" maxlength="60" placeholder="Name of the routine" aria-label="Name of the routine" value="${esc(typed || t.name || "")}">` : ""}
        <div class="row end"><span class="spmsg" id="tchmsg"></span>${!t.stage ? '<button class="btn sm" data-act="tchstart">WATCH ME</button>'
    : `<button class="btn ghost sm" data-act="tchcancel">CANCEL</button>${t.stage === "watching" ? '<button class="btn sm" data-act="tchdone">DONE</button>' : '<button class="btn sm" data-act="tchsave">SAVE</button>'}`}</div></div>`;
    }

    _drawShortcuts() {
      const rows = (this._sc || []).map((r) => `<div class="card ml"><div class="r"><ha-icon icon="mdi:playlist-play"></ha-icon><b>${esc(r.name)}</b>
            <s>${(r.actions || []).length} STEP${(r.actions || []).length === 1 ? "" : "S"}</s>
            <button class="btn sm" data-act="scrun" data-id="${esc(r.id)}">RUN</button>
            <a class="x" data-act="scedit" data-id="${esc(r.id)}" title="Edit">✎</a><a class="x" data-act="scdel" data-id="${esc(r.id)}" data-text="${esc(r.name)}" title="Delete">✕</a></div>
          <div class="mlsub">${r.aliases ? `<ha-icon icon="mdi:microphone"></ha-icon>“${esc(r.name)}”, ${esc(r.aliases)}` : `<ha-icon icon="mdi:microphone"></ha-icon>“${esc(r.name)}”`}</div>
          <div class="chips left">${r.taught ? "<span>LEARNED BY WATCHING</span>" : ""}${r.check_open ? "<span>CHECKS DOORS &amp; WINDOWS</span>" : ""}${r.check_lights ? "<span>CHECKS LIGHTS</span>" : ""}${r.check_locks ? "<span>CHECKS LOCKS</span>" : ""}${r.inputs ? `<span>TAKES ${esc(r.inputs.split("\n").map((l) => l.split(":")[0].trim()).filter(Boolean).join(", ")).toUpperCase()}</span>` : ""}${r.say ? `<span>SAYS “${esc(r.say).toUpperCase()}”</span>` : ""}</div>
          ${r.last_run ? `<div class="hint">LAST RUN ${hm(r.last_run)}</div>` : ""}</div>`).join("");
      this._$("body").innerHTML = `<div class="bh"><ha-icon icon="mdi:playlist-play"></ha-icon><div><div class="bt">VOICE ROUTINES</div>
          <div class="bs">Routines you start — “goodnight”, “good morning”, “leaving”. Say the name to any voice assistant, tap RUN, or call sentient.run_routine. They can check for anything left open or on first. Things that should happen by themselves at a set time are Automated routines.</div></div></div>
        <div id="teach"></div>
        <div class="mllist">${rows || '<div class="e">NO ROUTINES YET</div>'}</div><div id="scedit"></div>
        <div class="bar"><span id="status"></span><button class="btn" data-act="scadd">+ NEW ROUTINE</button></div>`;
      this._drawTeach();
    }

    _openShortcutForm(item) {
      this._scEdit = item;
      const wrap = this._$("scedit");
      wrap.innerHTML = `<div class="card mlform"><div class="h"><span class="t">${item.id ? "EDIT" : "NEW"} ROUTINE</span><i></i></div>
        <div id="scformwrap" class="formwrap"><div class="e">LOADING…</div></div>
        <div class="row end"><span class="spmsg" id="scmsg"></span><button class="btn ghost sm" data-act="sccancel">CANCEL</button><button class="btn sm" data-act="scsave">SAVE</button></div></div>`;
      wrap.scrollIntoView({ behavior: "smooth", block: "nearest" });
      const LABELS = { name: "Name", aliases: "Other ways of asking (comma separated)", say: "Say when done",
        check_open: "First check for doors and windows left open", check_lights: "First check for lights left on", check_locks: "First check for anything unlocked",
        inputs: "Details it can be told — one per line, 'name: what it is' (e.g. 'rooms: which rooms — living room, kitchen'). Use them in actions as {{ rooms }}", actions: "Actions" };
      const schema = [
        { name: "name", required: true, selector: { text: {} } },
        { name: "aliases", selector: { text: {} } },
        { name: "say", selector: { text: {} } },
        { name: "check_open", selector: { boolean: {} } },
        { name: "check_lights", selector: { boolean: {} } },
        { name: "check_locks", selector: { boolean: {} } },
        { name: "inputs", selector: { text: { multiline: true } } },
        { name: "actions", selector: { action: {} } },
      ];
      loadForm().then((ok) => {
        const fw = this._$("scformwrap");
        if (!fw || this._scEdit !== item) return;
        if (!ok) { fw.innerHTML = '<div class="e">THE FORM COULDN\'T LOAD · REFRESH THE PAGE</div>'; return; }
        const form = document.createElement("ha-form");
        form.hass = this._hass; form.schema = schema; form.data = this._scDraft;
        form.computeLabel = (sc) => T(LABELS[sc.name] || sc.name);
        form.addEventListener("value-changed", (ev) => { this._scDraft = { ...ev.detail.value }; form.data = this._scDraft; });
        fw.innerHTML = ""; fw.appendChild(form); this._form = form;
      });
    }

    // ---------- alarms, offers, announcements, camera checks ----------
    async _loadItems(kind, extra) {
      this._it = this._it || {};
      try { this._it[kind] = await this._hass.callWS({ type: "sentient/items", kind, ...(extra || {}) }); } catch (e) { this._it[kind] = { items: [], meta: null, err: e.message || String(e) }; }
      if (this._editorOpen()) { this._drawSide(); if (this._group === kind && !this._itEdit) this._drawItems(kind); }
    }

    _drawItems(kind) {
      const data = (this._it || {})[kind];
      const body = this._$("body");
      if (!data || !data.meta) { body.innerHTML = `<div class="e">${esc((data && data.err) || "LOADING…")}</div>`; return; }
      const m = data.meta;
      const when = (it) => (kind === "alarms" || kind === "schedules") && it._next ? `<s>NEXT ${esc(new Date(it._next).toLocaleString(LOCALE, { weekday: "short", hour: "2-digit", minute: "2-digit" }).toUpperCase())}</s>` : "";
      // learned habits the house took over: shown with the schedules, with a way to stop each one
      const learned = (data.learned || []).length ? `<div class="h" style="margin-top:14px"><span class="t">LEARNED HABITS IT DOES FOR YOU</span><i></i></div>`
        + data.learned.map((l) => `<div class="card ml"><div class="r"><ha-icon icon="mdi:school-outline"></ha-icon><b>${esc(l.text)}</b>
            <button class="btn ghost sm" data-act="unadopt" data-id="${esc(l.id)}" data-text="${esc(l.text)}">STOP</button></div></div>`).join("") : "";
      const rows = data.items.map((it) => `<div class="card ml${it.enabled === false ? " off" : ""}"><div class="r"><ha-icon icon="${esc(m.icon)}"></ha-icon><b>${esc(it.name)}</b>${when(it)}
            <label class="tg" title="On or off"><input type="checkbox" data-ittoggle="${esc(it.id)}"${it.enabled === false ? "" : " checked"}><i></i></label>
            <button class="btn ghost sm" data-act="ittest" data-id="${esc(it.id)}">TRY</button>
            <a class="x" data-act="itedit" data-id="${esc(it.id)}" title="Edit">✎</a><a class="x" data-act="itdel" data-id="${esc(it.id)}" data-text="${esc(it.name)}" title="Delete">✕</a></div>
          <div class="mlsub">${esc(it._summary || "")}</div>${it.last_answer ? `<div class="hint">LAST: ${esc(it.last_answer).toUpperCase()}</div>` : ""}</div>`).join("");
      body.innerHTML = `<div class="bh"><ha-icon icon="${esc(m.icon)}"></ha-icon><div><div class="bt">${esc(m.title).toUpperCase()}</div>
          <div class="bs">${esc(m.blurb)}</div></div></div>
        <div class="mllist">${rows || '<div class="e">NONE YET</div>'}</div>${learned}<div id="itedit"></div>
        <div class="bar"><span id="status"></span><button class="btn" data-act="itadd">${esc(m.add)}</button></div>`;
      body.querySelectorAll("input[data-ittoggle]").forEach((cb) => cb.addEventListener("change", () => {
        const it = data.items.find((x) => x.id === cb.dataset.ittoggle);
        if (!it) return;
        this._hass.callWS({ type: "sentient/items/save", kind, item: { ...it, enabled: cb.checked } })
          .then((r) => { this._it[kind] = r; this._drawItems(kind); }, (e) => window.alert(e.message || e));
      }));
    }

    _openItemForm(kind, item) {
      const data = this._it[kind];
      this._itEdit = item;
      this._itDraft = { ...data.meta.defaults, ...item };
      const wrap = this._$("itedit");
      wrap.innerHTML = `<div class="card mlform"><div class="h"><span class="t">${item.id ? "EDIT" : "NEW"}</span><i></i></div>
        <div id="itformwrap" class="formwrap"><div class="e">LOADING…</div></div>
        <div class="row end"><span class="spmsg" id="itmsg"></span><button class="btn ghost sm" data-act="itcancel">CANCEL</button><button class="btn sm" data-act="itsave">SAVE</button></div></div>`;
      wrap.scrollIntoView({ behavior: "smooth", block: "nearest" });
      loadForm().then((ok) => {
        const fw = this._$("itformwrap");
        if (!fw || this._itEdit !== item) return;
        if (!ok) { fw.innerHTML = '<div class="e">THE FORM COULDN\'T LOAD · REFRESH THE PAGE</div>'; return; }
        const form = document.createElement("ha-form");
        form.hass = this._hass; form.schema = trSchema(data.meta.schema); form.data = this._itDraft;
        form.computeLabel = (sc) => T(data.meta.labels[sc.name] || sc.name);
        form.addEventListener("value-changed", (ev) => { this._itDraft = { ...ev.detail.value }; form.data = this._itDraft; });
        fw.innerHTML = ""; fw.appendChild(form); this._form = form;
      });
    }

    // ---------- setup doctor ----------
    _capabilityVisible() {
      return this._hass?.user?.is_admin && this._settings?.data?.capability_awareness === true && !this._innerScope().guest;
    }
    _clearCapabilityMap() {
      this._capabilityScope = null;
      this._capabilityRequest = (this._capabilityRequest || 0) + 1;
      const input = this._$("capmapentity"), result = this._$("capmapresult");
      if (input) input.value = "";
      if (result) result.textContent = "";
      const card = this._$("capmapcard");
      if (card && !this._capabilityVisible()) card.hidden = true;
    }
    _capabilityCard() {
      if (!this._capabilityVisible()) return "";
      this._capabilityScope = this._innerScope().key;
      return `<div class="card" id="capmapcard"><div class="h"><span class="t">${esc(T("Capability map"))}</span><i></i></div>
        <label class="mlsub" for="capmapentity">${esc(T("Inspect an exact entity ID. Nothing is changed."))}</label><div class="ask"><input id="capmapentity" maxlength="255" autocomplete="off" spellcheck="false"><button class="btn sm" data-act="capmapcheck">${esc(T("CHECK"))}</button></div>
        <div id="capmapresult" aria-live="polite"></div></div>`;
    }
    async _inspectCapability() {
      const input = this._$("capmapentity"), result = this._$("capmapresult");
      if (!input || !result || !this._capabilityVisible()) return;
      const id = input.value.trim();
      if (!/^[a-z0-9_]+\.[a-z0-9_]+$/.test(id) || id.length > 255) {
        result.textContent = T("Inspect an exact entity ID. Nothing is changed.");
        return;
      }
      const button = input.parentNode.querySelector("button"), scope = this._innerScope().key;
      if (button.disabled) return;
      button.disabled = true;
      const request = this._capabilityRequest = (this._capabilityRequest || 0) + 1;
      result.textContent = T("CHECKING…");
      const current = () => request === this._capabilityRequest && this.isConnected && result === this._$("capmapresult") && this._group === "doctor"
        && this._innerScope().key === scope && this._capabilityVisible();
      const label = (text) => esc(T(text));
      const val = (value) => esc(value ?? "—");
      const yes = (value) => value == null ? label("Not verified") : label(value ? "Yes" : "No");
      const status = (value) => label(({ missing: "Missing", reported: "Reported", unverified: "Not verified",
        unavailable: "unavailable", unknown: "unknown", not_exposed: "not exposed", ambiguous: "Ambiguous selection",
        unusable: "No usable reading", restricted: "Not verified", checked: "Checks", limit: "LIMITED" })[value] || "Not verified");
      const row = (name, value) => `<div class="mlsub"><b>${name}</b> · ${value}</div>`;
      try {
        const r = await this._hass.callWS({ type: "sentient/doctor/capability", entity_id: id });
        if (!current()) return;
        const e = r.entity, m = r.room_measurement, c = r.coverage;
        result.innerHTML = `<div class="vidcard"><b>${val(e.entity_id)}</b>
          ${row(label("Room"), val(e.area))}${row(label("Device"), val(e.device))}
          ${row("integration", val(e.integration) + " · " + val(e.integration_state))}
          ${row("registered / disabled / hidden", [e.registered, e.disabled, e.hidden].map(yes).join(" / "))}
          ${row("Assist", yes(e.exposed))}${row(label("Reported"), status(e.report))}
          ${m ? `<div class="vidt">${label("Room sensor selection")} · ${label(m.kind === "humidity" ? "Humidity" : "TEMPERATURE")}</div>
            ${row(label("Room"), val(m.area))}
            ${row(label("Selected sensor"), val(m.selected))}
            ${row(label("Reported"), status(m.status))}
            ${row(label("Exposed candidates"), (m.alternatives || []).map(val).join(", ") || label("None"))}
            ${m.alternative_count > m.alternatives.length ? `<div class="mlsub">+${m.alternative_count - m.alternatives.length}</div>` : ""}` : ""}
          <div class="vidt">${label("Dependencies")} · ${val(r.consumer_count)}</div>
          ${(r.consumers || []).map(x => row(val(x.entity_id), label(x.relation === "literal" ? "Configured reference" : "Possible target") + (x.incomplete ? " · " + label("Not verified") : ""))).join("")}
          ${row(label("SETTINGS"), (r.settings || []).map(val).join(", ") || label("None"))}
          <div class="vidt">${label("Coverage")}</div>
          ${row("automations.yaml", status(c.automation_file))}${row("scripts.yaml", status(c.script_file))}
          ${row(label("Checks"), val(c.checked))}
          <div class="mlsub"><b>${label("Unknown or unchecked references")}</b></div>
          ${["with_gaps", "not_checked", "outside_editor", "unresolved_matches"].map(key => row(val(key), val(c[key]))).join("")}
          ${c.limited ? `<div class="mlsub">${label("LIMITED")}</div>` : ""}
          <div class="hint">${label("Editor files only. Templates and indirect effects are not verified.")}</div></div>`;
      } catch {
        if (current()) result.textContent = T("Not verified");
      } finally { button.disabled = false; }
    }
    _clearOfflineDoctor() {
      this._offlineDocScope = null;
      this._doctorRequest = (this._doctorRequest || 0) + 1;
      this._doc = null;
      this.shadowRoot?.querySelectorAll("[data-offline-readiness]").forEach(el => el.remove());
    }
    _offlineDoctorCard(r) {
      const report = r.offline;
      const tr = text => esc(T(text));
      const labels = {local: "Local candidate", native: "Native Home Assistant", cloud: "Cloud provider",
        remote: "Remote endpoint", unknown: "Not verified", unavailable: "unavailable", missing: "Not configured"};
      const route = item => {
        if (!item) return "";
        return tr(labels[item.kind] || "Not verified") + (item.path?.length ? " · " + item.path.map(esc).join(" → ") : "");
      };
      const stage = (label, item) => `<div class="vidcard"><b>${tr(label)}</b><div class="mlsub">${tr("PRIMARY")} · ${route(item.main)}</div>
        ${item.backup ? `<div class="mlsub">${tr("Backup")} · ${route(item.backup)}</div>` : ""}
        ${item.native_commands ? `<div class="mlsub">${tr("Native simple commands only")}</div>` : ""}</div>`;
      return `<div class="card doc ${esc(r.status)} docprob" data-offline-readiness>
        <div class="r"><ha-icon icon="mdi:information-outline"></ha-icon><b class="wrap">${tr("Without the internet")}${report.preferred ? ` · ${tr("Preferred voice pipeline")}` : ""}</b></div>
        <div class="mlsub"><b>${tr(report.candidate ? "Local path configured (not tested)" : "Offline path incomplete or not verified")}</b></div>
        ${report.speakers?.length ? `<div class="mlsub">${tr("Speakers")} · ${report.speakers.map(esc).join(", ")}</div>` : ""}
        ${report.stages ? stage("Hearing", report.stages.hearing) + stage("Conversation", report.stages.conversation) + stage("Speaking", report.stages.speaking) : `<div class="mlsub">${tr("Pipeline assignment not verified")}</div>`}
        ${report.limited ? `<div class="mlsub">${tr("LIMITED")}</div>` : ""}
        <div class="hint">${tr("Model failure is different from internet loss: hearing and speaking may still work if the cloud is reachable.")}</div>
        <div class="hint">${tr("Configuration only. A real internet outage and audible playback have not been tested.")}</div>
        ${r.fix ? `<div class="docfix">${tr(r.fix)}</div>` : ""}</div>`;
    }
    async _drawDoctor(refresh) {
      const body = this._$("body");
      if (!this._doc || refresh) {
        body.innerHTML = `<div class="e">CHECKING…</div>`;
        const scope = this._hass.user ? this._innerScope().key : null;
        this._offlineDocScope = scope;
        const request = this._doctorRequest = (this._doctorRequest || 0) + 1;
        const current = () => request === this._doctorRequest && (!scope || scope === this._innerScope().key);
        try {
          const result = await this._hass.callWS({ type: "sentient/doctor" });
          if (!current()) return;
          this._doc = result;
        } catch (e) { if (current()) body.innerHTML = `<div class="e">${esc(e.message || String(e))}</div>`; return; }
        this._drawSide();
      }
      if (this._group !== "doctor") return;
      const ic = { ok: "mdi:check-circle-outline", warn: "mdi:alert-outline", bad: "mdi:close-circle-outline" };
      // Home Assistant names voice satellites "<room> Assist satellite"; the section already says what they are
      const short = (name) => { const n = String(name).replace(/\s*assist satellite/ig, "").trim() || String(name); return n.charAt(0).toUpperCase() + n.slice(1); };
      const offlineVisible = this._hass?.user?.is_admin && !this._innerScope().guest
        && this._offlineDocScope === this._innerScope().key;
      const all = (this._doc.rows || []).filter(r => !r.offline || offlineVisible);
      const offline = all.filter(r => r.offline), ordinary = all.filter(r => !r.offline);
      const problems = ordinary.filter((r) => r.status !== "ok");
      // problems first, in full, with what to do
      const problemCards = problems.filter(r => !r.offline).map((r) => `<div class="card doc ${esc(r.status)} docprob"><div class="r"><ha-icon icon="${esc(ic[r.status] || ic.warn)}"></ha-icon><b class="wrap">${esc(short(r.name))}<small>${esc(r.area)}</small></b><button class="btn sm ghost" data-act="docrun">CHECK AGAIN</button></div>
          <div class="mlsub">${esc(r.detail)}</div>${r.fix ? `<div class="docfix">${esc(r.fix)}</div>` : ""}</div>`).join("");
      // then every area as its own section of small tiles; a detail every tile shares is said once
      const areas = [...new Set(ordinary.map((r) => r.area))];
      const sections = areas.map((a) => {
        const ok = ordinary.filter((r) => r.area === a && r.status === "ok");
        if (!ok.length) return "";
        const counts = new Map();
        for (const r of ok) counts.set(r.detail, (counts.get(r.detail) || 0) + 1);
        const [common, times] = [...counts].sort((x, y) => y[1] - x[1])[0];
        const shared = times > 1 ? common : "";
        const tiles = ok.map((r) => `<div class="doctile"><ha-icon icon="${ic.ok}"></ha-icon><span><b>${esc(short(r.name))}</b>${shared && r.detail === shared ? "" : `<i>${esc(r.detail)}</i>`}</span></div>`).join("");
        const bad = ordinary.filter((r) => r.area === a && r.status !== "ok").length;
        return `<section class="docarea">${this._h(esc(a.toUpperCase()), bad ? `${ok.length} OK · ${bad} TO LOOK AT` : `${ok.length} OK`)}${shared ? `<div class="docshared">${esc(shared)}</div>` : ""}<div class="docgrid">${tiles}</div></section>`;
      }).join("");
      const summary = problems.length
        ? `<div class="docsum warn"><ha-icon icon="mdi:alert-outline"></ha-icon><b>${problems.length} to look at</b><span>${ordinary.length - problems.length} of ${ordinary.length} checks passed</span></div>`
        : `<div class="docsum"><ha-icon icon="mdi:check-decagram-outline"></ha-icon><b>Everything checks out</b><span>All ${ordinary.length} checks passed</span></div>`;
      const rows = summary + (problemCards ? `<div class="docprobs">${problemCards}</div>` : "") + offline.map(r => this._offlineDoctorCard(r)).join("") + sections;
      body.innerHTML = `<div class="bh"><ha-icon icon="mdi:stethoscope"></ha-icon><div><div class="bt">SETUP DOCTOR</div>
          <div class="bs">Checks Sentient's setup — the AI, the voice pipeline, speakers, voices, cameras and folders — and says what to fix. Nothing is changed and no AI is used. TEST SPEAKERS says a short line on each one.</div></div></div>
        <div class="doclist">${rows}</div>${this._capabilityCard()}<div class="spmsg" id="docmsg"></div>
        <div class="hint">DOWNLOAD THE LAST DAY saves a file of what happened in the house over the last 24 hours (from the house ledger) and what Sentient decided, for checking a new version against your own days. It stays on your device; nothing is sent.</div>
        <div class="bar"><span id="status"></span><button class="btn ghost" data-act="replayexport">DOWNLOAD THE LAST DAY</button><button class="btn ghost" data-act="docspeak">TEST SPEAKERS</button><button class="btn" data-act="docrun">CHECK AGAIN</button></div>`;
    }

    // ---------- how it's used ----------
    async _drawUsage(refresh) {
      const body = this._$("body");
      if (!this._use || refresh) {
        body.innerHTML = `<div class="e">LOADING…</div>`;
        try { this._use = await this._hass.callWS({ type: "sentient/usage" }); } catch (e) { body.innerHTML = `<div class="e">${esc(e.message || String(e))}</div>`; return; }
        this._drawSide();
      }
      if (this._group !== "usage") return;
      const U = this._use;
      const ago = (d) => d ? new Date(d).toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : "";
      const row = (r, icon, right, act) => `<div class="r"><ha-icon icon="${esc(icon)}"></ha-icon><b class="wrap">${esc(r.name)}${r.last_used ? `<small>last used ${esc(ago(r.last_used))}</small>` : ""}</b>${right}${act ? `<button class="btn sm ghost" data-act="group" data-id="${esc(r.page)}">SETTINGS</button>` : ""}</div>`;
      body.innerHTML = `<div class="bh"><ha-icon icon="mdi:chart-timeline-variant-shimmer"></ha-icon><div><div class="bt">HOW IT'S USED</div>
          <div class="bs">Which optional features are earning their keep — counted when you use one by voice or it says something. Anything on but never used is worth switching off to keep things simple.${U.since ? ` Counting since ${esc(ago(U.since))}.` : ""}</div></div></div>
        <div class="card ml">${this._h("ON BUT NOT USED THIS MONTH", String(U.never.length))}${U.never.map((r) => row(r, "mdi:sleep", "", true)).join("") || `<div class="e">EVERYTHING THAT'S ON GETS USED</div>`}</div>
        <div class="card ml" style="margin-top:12px">${this._h("USED THIS MONTH", String(U.used.length))}${U.used.map((r) => row(r, "mdi:check-circle-outline", `<u>${esc(String(r.used_this_month))}×</u>`)).join("") || '<div class="e">NOTHING COUNTED YET</div>'}</div>
        ${U.off.length ? `<details class="caps"><summary>Switched off (${esc(String(U.off.length))})</summary>${U.off.map((r) => row(r, "mdi:minus-circle-outline", "", true)).join("")}</details>` : ""}
        <div class="bar"><span id="status"></span><button class="btn ghost" data-act="userun">REFRESH</button></div>`;
    }

    // ---------- features: each one's badge, with its use and AI jobs this week (usage.py health) ----------
    _featureHealth() { return (this._mindDetails && this._mindDetails.features) || this._attr("mind", "features") || {}; }  // the list itself comes over the websocket

    _features() { return this._featureHealth().features || []; }

    _featuresHead() {
      const tot = this._featureHealth().totals || {};
      return [`${tot.working || 0} WORKING`, tot.quiet ? `${tot.quiet} QUIET` : "", tot.problem ? `${tot.problem} WITH A PROBLEM` : ""].filter(Boolean).join(" · ");
    }

    _drawFeatures() {
      const F = this._featureHealth(), feats = this._features();
      const badge = { working: "WORKING", quiet: "QUIET", new: "NEW", problem: "PROBLEM", off: "OFF" };
      const fic = { working: "mdi:check-circle-outline", quiet: "mdi:sleep", new: "mdi:timer-sand", problem: "mdi:alert-circle-outline", off: "mdi:minus-circle-outline" };
      const week = (f) => [f.used_week ? `used ${f.used_week}× this week` : "", f.ai_week ? (f.ai_week === 1 ? "1 AI job this week" : `${f.ai_week} AI jobs this week`) : ""].filter(Boolean).join(" · ");
      const row = (f) => `<div class="r${f.status === "problem" || f.status === "quiet" ? " warn" : f.status === "off" ? " dim" : ""}"><ha-icon icon="${fic[f.status] || fic.off}"></ha-icon><b class="wrap">${esc(f.name)}${f.why || week(f) ? `<small>${esc([f.why, week(f)].filter(Boolean).join(" · "))}</small>` : ""}</b>${f.status === "problem" || f.status === "quiet" ? `<button class="btn sm ghost" data-act="goto" data-id="${esc(f.page)}">SETTINGS</button>` : ""}<u>${badge[f.status] || ""}</u></div>`;
      const look = feats.filter((f) => f.status === "problem" || f.status === "quiet");
      const fine = feats.filter((f) => f.status === "working" || f.status === "new");
      const off = feats.filter((f) => f.status === "off");
      const own = Object.entries(F.other_ai || {}).map(([purpose, n]) => Object.hasOwn(AI_PURPOSE_COUNTS, purpose) ? sentence(AI_PURPOSE_COUNTS[purpose], n) : `${purpose.toUpperCase()} ${n}`);
      paint(this._$("body"), this._h("FEATURES", this._featuresHead())
        + look.map(row).join("")
        + (fine.length ? `<div class="fchips">${fine.map((f) => `<span class="fchip${f.status === "new" ? " new" : ""}" title="${esc([f.why, week(f)].filter(Boolean).join(" · "))}">${esc(f.name)}${f.used_week + f.ai_week ? `<b>${esc(f.used_week + f.ai_week)}</b>` : ""}</span>`).join("")}</div>` : "")
        + (own.length ? `<div class="hint">SENTIENT'S OWN AI JOBS THIS WEEK · ${esc(own.join(" · "))}</div>` : "")
        + `<div class="hint">${esc(`QUIET MEANS ON BUT UNUSED FOR ${F.quiet_days || 7} DAYS`)}</div>`
        + (off.length ? `<details class="caps"><summary>Switched off (${off.length})</summary>${off.map(row).join("")}</details>` : ""));
    }

    // ---------- what leaves the house ----------
    async _drawPrivacy(refresh) {
      const body = this._$("body");
      if (!this._priv || refresh) {
        body.innerHTML = `<div class="e">LOADING…</div>`;
        try { this._priv = await this._hass.callWS({ type: "sentient/privacy" }); } catch (e) { body.innerHTML = `<div class="e">${esc(e.message || String(e))}</div>`; return; }
        this._drawSide();
      }
      if (this._group !== "privacy") return;
      const P = this._priv;
      const n = (v, one, many) => `${v} ${v === 1 ? one : many}`;
      const what = (r) => [r.pictures && n(r.pictures, "picture", "pictures"), r.clips && n(r.clips, "clip", "clips"), r.documents && n(r.documents, "document", "documents")].filter(Boolean).join(", ") || "text only";
      const rows = Object.entries(P.by_feature || {}).map(([f, r]) => `<div class="r"><ha-icon icon="mdi:cloud-upload-outline"></ha-icon><b class="wrap">${esc(f)}<small>${esc(what(r))}</small></b><u>${esc(String(r.times))}×</u></div>`).join("");
      const recent = (P.last_48_hours || []).slice(0, 30).map((s) => `<div class="r dim"><span class="tm">${new Date(s.time).toLocaleString(LOCALE, { weekday: "short", hour: "2-digit", minute: "2-digit" })}</span><b class="wrap">${esc(s.feature)}<small>${esc(what(s))} · to ${esc(s.to)}</small></b></div>`).join("");
      body.innerHTML = `<div class="bh"><ha-icon icon="mdi:shield-lock-outline"></ha-icon><div><div class="bt">WHAT LEAVES THE HOUSE</div>
          <div class="bs">Every AI call and web search Sentient makes by itself, by feature — what kind of thing was sent and where, never what it said or showed. Questions you ask a voice go through your voice agent, not here.</div></div></div>
        ${P.keeping_record ? "" : '<div class="hint">THE RECORD IS TURNED OFF · SETTINGS → MIND</div>'}
        <div class="card ml">${this._h("LAST 7 DAYS", `${esc(String(P.totals.times))} SENT · ${esc(String(P.totals.pictures))} PICTURES · ${esc(String(P.totals.clips))} CLIPS`)}${rows || '<div class="e">NOTHING SENT THIS WEEK</div>'}
          ${P.where && P.where.length ? `<div class="hint">SENT TO ${esc(P.where.join(", ")).toUpperCase()}</div>` : ""}</div>
        ${recent ? `<details class="caps"><summary>The last 48 hours, one by one</summary>${recent}</details>` : ""}
        <div class="spmsg" id="privmsg"></div>
        <div class="bar"><span id="status"></span><button class="btn ghost" data-act="privrun">REFRESH</button><button class="btn" data-act="privforget">FORGET THE LAST 48 HOURS</button></div>`;
    }

    // ---------- backup ----------
    _drawBackup() {
      this._$("body").innerHTML = `<div class="bh"><ha-icon icon="mdi:backup-restore"></ha-icon><div><div class="bt">BACKUP</div>
          <div class="bs">Everything Sentient has learned and been told — memories, camera spots, motion lights, routines, shushes and which learned routines you adopted — in one file. Restoring adds to what's here and never deletes.</div></div></div>
        <div class="card ml"><div class="r"><ha-icon icon="mdi:download"></ha-icon><b>Download a backup now</b><button class="btn sm" data-act="bkdown">DOWNLOAD</button></div>
          <div class="r"><ha-icon icon="mdi:file-document-outline"></ha-icon><b class="wrap">A readable copy<small>Memories, routines, lists and settings as plain text to read or print — not for restoring. Secrets and addresses are left out.</small></b><button class="btn sm ghost" data-act="bkread">READABLE COPY</button></div></div>
        <div class="card ml" style="margin-top:12px"><div class="r"><ha-icon icon="mdi:upload"></ha-icon><b>Restore from a backup file</b>
          <label class="tg" title="Also restore settings"><input type="checkbox" id="bkset"><i></i></label><u>ALSO SETTINGS</u>
          <button class="btn sm" data-act="bkup">CHOOSE FILE…</button></div><input type="file" id="bkfile" accept="application/json,.json" hidden></div>
        <div class="card ml" style="margin-top:12px" id="bkauto"><div class="e">LOOKING FOR SAVED BACKUPS…</div></div>
        <div class="spmsg" id="bkmsg"></div>`;
      this._$("bkfile").addEventListener("change", (ev) => this._restore(ev.target.files[0]));
      this._loadBackups();
    }

    async _loadBackups() {
      let res = { items: [], on: false };
      try { res = await this._hass.callWS({ type: "sentient/backups" }); } catch (e) { /* not admin */ }
      const el = this._$("bkauto");
      if (!el) return;
      el.innerHTML = `<div class="r"><ha-icon icon="mdi:calendar-sync-outline"></ha-icon><b>Saved backups ${res.on ? "· WEEKLY IS ON" : "· WEEKLY IS OFF (Settings → Weekly backup)"}</b><button class="btn sm ghost" data-act="bksave">BACK UP NOW</button></div>`
        + (res.items.length ? res.items.map((b) => `<div class="r dim"><ha-icon icon="mdi:file-outline"></ha-icon><b>${esc(b.name)}</b><u>${Math.round(b.size / 1024)} KB</u>
          <button class="btn sm ghost" data-act="bkrestore" data-id="${esc(b.name)}">RESTORE</button></div>`).join("") : '<div class="e">NONE SAVED YET</div>');
    }

    async _download() {
      const data = await this._hass.callWS({ type: "sentient/export" });
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `sentient-backup-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      this._$("bkmsg").textContent = `Saved ${data.memories.length} memories, ${data.spots.length} spots, ${data.motion_lights.rules.length} motion lights and ${data.routines.length} routines.`;
    }

    async _restore(file) {
      const msg = this._$("bkmsg");
      if (!file) return;
      try {
        const data = JSON.parse(await file.text());
        if (!confirmT(`Restore ${file.name}? It adds to what's here and doesn't delete anything.`)) return;
        const res = await this._hass.callWS({ type: "sentient/import", data, settings: this._$("bkset").checked });
        msg.textContent = "Restored: " + Object.entries(res).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ") + ".";
        this._loadMemories(); this._loadSpots(); this._loadMotion(); this._loadShortcuts();
      } catch (e) { msg.textContent = e.message || String(e); }
    }

    // ---------- shushed ----------
    async _loadMutes(quiet, extra) {
      try { const r = await this._hass.callWS({ type: "sentient/mutes", ...(extra || {}) }); this._mutes = r.mutes; this._learnedQuiet = r.learned || []; } catch (e) { this._mutes = []; this._learnedQuiet = []; }
      if (this._editorOpen()) { this._drawSide(); if (this._group === "mutes") this._drawMutes(); }
    }

    _drawMutes() {
      const rows = (this._mutes || []).map((m) => `<div class="r"><ha-icon icon="${esc(m.kind === "entity" ? "mdi:volume-off" : "mdi:text-box-remove-outline")}"></ha-icon>
          <b>${esc(m.name)}</b><u>${m.until ? "UNTIL " + hm(m.until) : "UNTIL UNSHUSHED"}</u><a class="x" data-act="unmute" data-id="${esc(m.id)}" title="Unshush">✕</a></div>`).join("");
      this._$("body").innerHTML = `<div class="bh"><ha-icon icon="mdi:volume-mute"></ha-icon><div><div class="bt">SHUSHED</div>
          <div class="bs">Things the house won't mention — say “stop telling me about the washing machine” (or “for tonight”). Urgent and safety alerts always get through.</div></div></div>
        ${rows || '<div class="e">NOTHING SHUSHED</div>'}
        ${rows ? '<div class="bar"><span></span><button class="btn ghost" data-act="unmuteall">UNSHUSH EVERYTHING</button></div>' : ""}
        <div class="bh" style="margin-top:22px"><ha-icon icon="mdi:school-outline"></ha-icon><div><div class="bt">LEARNED FROM FEEDBACK</div>
          <div class="bs">What the house has picked up from shushes, hushing it straight after a remark, and declined or deleted routines. It fades by itself over a month or so; ✕ forgets it now.</div></div></div>
        ${(this._learnedQuiet || []).map((f) => `<div class="r"><ha-icon icon="${esc(f.kind === "offers" ? "mdi:calendar-remove-outline" : "mdi:comment-off-outline")}"></ha-icon>
          <b>${esc(f.name)}</b><u>${esc(f.effect).toUpperCase()} · ${esc((f.why || [])[0] || "")}</u><a class="x" data-act="unlearnq" data-id="${esc(f.key)}" title="Forget this">✕</a></div>`).join("") || '<div class="e">NOTHING YET</div>'}`;
    }

    // ---------- motion lights ----------
    async _loadMotion() {
      try { this._ml = await this._hass.callWS({ type: "sentient/motion_lights" }); } catch (e) { this._ml = { rules: [] }; }
      if (this._editorOpen()) { this._drawSide(); if (this._group === "motion" && !this._mlEdit) this._drawMotion(); }
      else this._drawMlCard();
    }

    _modeChip(key, icon, offLabel, onLabel) {
      const st = this._st(key);
      if (!st) return "";
      const on = st.state === "on";
      const until = on && st.attributes.until ? ` · TILL ${hm(st.attributes.until)}` : "";
      return `<button class="mode${on ? " on" : ""}" data-act="mode" data-id="${esc(st.entity_id)}"><ha-icon icon="${esc(icon)}"></ha-icon>${on ? onLabel + until : offLabel}</button>`;
    }

    _holidayChip() {
      const st = this._st("holiday");
      if (!st || st.state === "unavailable") return "";
      const on = st.state === "on";
      const back = on && st.attributes.until ? ` · TILL ${new Date(st.attributes.until).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" }).toUpperCase()}` : "";
      if (!on) return "";  // started from the switch or by voice; shown here while it's on
      return `<button class="mode on" data-act="mode" data-id="${esc(st.entity_id)}"><ha-icon icon="mdi:island"></ha-icon>ON HOLIDAY${esc(back)}</button>`;
    }

    _showChips() {
      const st = this._st("party_mode");
      if (!st) return "";
      const SHOWS = { disco: ["mdi:party-popper", "DISCO"], party: ["mdi:glass-cocktail", "PARTY"], rainbow: ["mdi:looks", "RAINBOW"],
        chill: ["mdi:weather-night", "CHILL"], halloween: ["mdi:halloween", "HALLOWEEN"], christmas: ["mdi:pine-tree", "CHRISTMAS"] };
      const on = st.state === "on", style = st.attributes.style;
      const list = (st.attributes.buttons || []).filter((s) => SHOWS[s]);
      if (on && style && !list.includes(style) && SHOWS[style]) list.push(style); // whatever is running can always be stopped here
      return list.map((s) => {
        const lit = on && style === s;
        const until = lit && st.attributes.until ? ` · TILL ${hm(st.attributes.until)}` : "";
        const ear = lit && st.attributes.following_sound ? ' <ha-icon icon="mdi:music-note"></ha-icon>' : "";
        return `<button class="mode${lit ? " on" : ""}" data-act="show" data-id="${esc(s)}"><ha-icon icon="${esc(SHOWS[s][0])}"></ha-icon>${SHOWS[s][1]}${lit ? " ON" + until : ""}${ear}</button>`;
      }).join("");
    }

    _chimeChip() {
      const st = this._st("chime");
      if (!st) return "";
      const on = st.state === "on";
      return `<button class="mode chime${on ? " lit" : ""}" data-act="mode" data-id="${esc(st.entity_id)}"><ha-icon icon="${esc(on ? "mdi:bell-ring-outline" : "mdi:bell-off-outline")}"></ha-icon>CHIME ${on ? "ON" : "OFF"}</button>`;
    }

    _drawEnergy() {
      const el = this._$("energy"), en = this._en;
      if (!el || !en || en.enabled === false || (!(en.devices || []).length && !en.house && !en.grid_export && !(en.batteries || []).length)) { if (el) el.hidden = true; return; }
      el.hidden = false;
      const known = (v) => Number.isFinite(v) && v >= 0;
      const amount = (v) => known(v) ? esc(v) + " kWh" : "<span>Unknown</span>";
      const top = (en.devices || []).slice(0, 5), max = Math.max(0.01, ...top.map((d) => Math.max(d.kwh || 0, d.usual || 0)));
      const pct = known(en.total_kwh) && en.usual_kwh > 0 ? Math.round((en.total_kwh / en.usual_kwh) * 100) : null;
      const house = en.house, hmax = house ? Math.max(0.01, house.kwh || 0, house.usual || 0) : 0;
      const title = house ? "GRID IMPORT TODAY" : top.length ? "TRACKED DEVICES TODAY" : "Energy";
      const summary = known(en.total_kwh) ? `${en.total_kwh} KWH${en.cost_today != null ? ` · ${en.currency_symbol || "£"}${en.cost_today.toFixed(2)}` : ""}${pct != null ? ` · ${pct}% OF USUAL` : ""}` : "";
      const bar = (d, scale) => known(d.kwh) ? `<div class="bar2"><i style="width:${Math.round((d.kwh / scale) * 100)}%"></i>${known(d.usual) ? `<b style="left:${Math.min(100, Math.round((d.usual / scale) * 100))}%" title="Usual by now"></b>` : ""}</div>` : "";
      paint(el, this._h(title, summary)
        + (!summary && (house || top.length) ? '<div class="hint">Unknown</div>' : "")
        + (house ? `<div class="en${house.unusual ? " hot" : ""}"><span>GRID IMPORT</span>
            ${bar(house, hmax)}<u>${amount(house.kwh)}${house.unusual ? " ↑" : ""}</u></div>` : "")
        + (en.grid_export ? `<div class="en"><span>GRID EXPORT</span><u>${amount(en.grid_export.kwh)}</u></div>` : "")
        + (en.batteries || []).map(b => `<div class="en"><span>${esc(b.name)}${Number.isFinite(b.power_w) ? ` · ${esc(b.power_w)} W` : ""}</span><u><span>Charged</span> ${amount(b.charge_kwh)} · <span>Discharged</span> ${amount(b.discharge_kwh)}</u></div>`).join("")
        + top.map((d) => `<div class="en${d.unusual ? " hot" : ""}"><span>${esc(d.name)}</span>
            ${bar(d, max)}<u>${amount(d.kwh)}${d.unusual ? " ↑" : ""}</u></div>`).join("")
        + `<div class="hint" title="Energy: grid imports are not total household consumption. Without a grid meter, the total is tracked devices only. Estimated cost uses the displayed total and the configured rate.">UP TO ${esc(en.up_to)} · MARKER = USUAL BY NOW · ${pct != null ? "% AGAINST A NORMAL DAY SO FAR" : ""}</div>`);
    }

    _drawMeters() {
      const el = this._$("mtr"), m = this._mtr;
      if (!el) return;
      const media = (m && m.enabled !== false) ? (m.media || []) : [];
      const alerts = (m && m.alerts) || [];
      if (!media.length && !alerts.length) { el.hidden = true; return; }
      el.hidden = false;
      const rows = media.map((sec) => {
        const max = Math.max(0.01, sec.today, sec.usual);
        const medium = (sec.medium || "").toUpperCase();
        const head = ["WATER", "GAS", "HEAT"].includes(medium)
          ? `<div class="h"><span class="t">${esc(medium)} TODAY</span><i></i><em>${sec.today} ${esc(sec.unit || "")}</em></div>` : "";
        const meters = (sec.meters || []).map((x) => `<div class="en${x.unusual || x.alert ? " hot" : ""}"><span>${esc(x.name)}</span>
            <div class="bar2"><i style="width:${Math.round((x.today / max) * 100)}%"></i><b style="left:${Math.min(100, Math.round((x.usual / max) * 100))}%" title="Usual by now"></b></div>
            <u>${x.today}${x.unusual ? " ↑" : ""}</u></div>`).join("");
        const alert = alerts.find((a) => (sec.meters || []).some((x) => x.id === a.id));
        const line = alert ? `<div class="en hot"><span>LEAK?</span><u>${esc(alert.litres || alert.litres_per_hour || "")}</u></div>` : "";
        const quiet = (sec.meters || []).filter((x) => x.background && !x.alert)
          .map((x) => `<div class="en"><span>BACKGROUND</span><u>${esc(x.background.litres_per_hour)} L/H</u></div>`).join("");
        return `${head}${meters}${quiet}${line}`;
      }).join("");
      const only = alerts.filter((a) => !media.some((sec) => (sec.meters || []).some((x) => x.id === a.id)))
        .map((a) => `<div class="en hot"><span>LEAK?</span><u>${esc(a.litres || a.litres_per_hour || "")}</u></div>`).join("");
      paint(el, rows + only + `<div class="hint" title="Water, gas and heat from the Energy dashboard, compared with the same time over the past week. A marker shows the usual amount by now.">UP TO ${esc((m && m.up_to) || "")}</div>`);
    }

    _dropoutPlanning(plan) {
      if (!plan) return "";
      const outcomes = ["hit", "false_alarm", "miss", "clear", "unverified"].map(k => plan.outcomes?.[k]);
      const results = outcomes.every(n => Number.isInteger(n) && n >= 0) && outcomes.some(n => n > 0)
        ? `<small>${esc(sentence("24-hour forecasts checked against health reports: {a} repeated as predicted, {b} false alarms, {c} missed repeats, {d} correctly clear, {e} unverified", ...outcomes))}</small>` : "";
      const upcoming = (Array.isArray(plan.upcoming) ? plan.upcoming : []).slice(0, 6)
        .filter(row => row && typeof row.name === "string" && Number.isFinite(Date.parse(row.through))
          && Number.isInteger(row.samples) && row.samples >= 2
          && (row.within_horizon == null || Number.isInteger(row.within_horizon)
            && row.within_horizon > row.samples / 2 && row.within_horizon <= row.samples))
        .map(row => {
          const through = new Date(row.through).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: HASS.config?.time_zone });
          // An older backend lacks the count. Keep its cautious description, never invent evidence.
          const prediction = row.within_horizon == null
            ? sentence("May be reported offline again by {a}, based on {b} observed recovery intervals", through, row.samples)
            : sentence("May be reported offline again by {a}; {b} of {c} observed recovery intervals ended within 24 hours", through, row.within_horizon, row.samples);
          const checked = [row.checked_hits, row.checked_false_alarms];
          const evidence = checked.every(n => Number.isInteger(n) && n >= 0) && checked.some(n => n > 0)
            ? " · " + sentence("Earlier warnings checked for this device: {a} repeats, {b} false alarms", ...checked) : "";
          return `<small>${esc(row.name)} · ${esc(prediction)}${esc(evidence)}</small>`;
        }).join("");
      return upcoming || results ? `<div class="r"><ha-icon icon="mdi:lan-pending"></ha-icon><b class="wrap">${esc(T("Reported connection recurrence"))}${upcoming}${results}</b></div>` : "";
    }

    _batteryPlanning(plan) {
      if (!plan || !Number.isFinite(plan.threshold) || plan.threshold <= 0 || plan.threshold >= 100) return "";
      const outcomes = ["hit", "false_alarm", "miss", "correct_clear", "unverified"].map(k => plan.outcomes?.[k]);
      const results = outcomes.every(n => Number.isInteger(n) && n >= 0) && outcomes.some(n => n > 0)
        ? `<small>${esc(sentence("Seven-day forecasts checked against daily readings: {a} low as predicted, {b} false alarms, {c} missed lows, {d} correctly clear, {e} unverified", ...outcomes))}</small>` : "";
      const upcoming = (Array.isArray(plan.upcoming) ? plan.upcoming : []).slice(0, 6)
        .filter(row => row && typeof row.name === "string" && Number.isFinite(row.level) && row.level >= 0 && row.level <= 100
          && /^\d{4}-\d{2}-\d{2}$/.test(row.through))
        .map(row => `<small>${esc(row.name)} · ${esc(sentence("May fall below {a}% by {b} at the recent rate (now {c}%)", plan.threshold, row.through, row.level))}</small>`).join("");
      return upcoming || results ? `<div class="r"><ha-icon icon="mdi:battery-clock-outline"></ha-icon><b class="wrap">${esc(T("Battery replacement planning"))}${upcoming}${results}</b></div>` : "";
    }

    _drawAppliances(list) {
      const el = this._$("apl");
      if (!el) return;
      if (!list.length) { el.hidden = true; return; }
      el.hidden = false;
      const dur = (m) => (m >= 60 ? `${Math.floor(m / 60)}H${m % 60 ? " " + (m % 60) + "M" : ""}` : `${m} MIN`);
      const running = list.filter((a) => a.running).length;
      paint(el, this._h("APPLIANCES", running ? `${running} RUNNING` : "ALL IDLE") + list.slice(0, 6).map((a) => {
        const icon = a.entity_id.startsWith("vacuum.") ? "mdi:robot-vacuum" : /dish/i.test(a.name) ? "mdi:dishwasher" : /dry/i.test(a.name) ? "mdi:tumble-dryer" : "mdi:washing-machine";
        const tag = a.running ? `RUNNING ${dur(a.minutes_so_far || 0)}${a.done_about ? " · DONE ~" + esc(a.done_about) : ""}`
          : a.usual_minutes ? `USUALLY ${dur(a.usual_minutes)}` : `LEARNING · ${a.runs_seen}/3 RUNS`;
        const forecast = Number.isInteger(a.start_forecast_checks) && a.start_forecast_checks > 0
          && Number.isFinite(a.start_forecast_mean_error_minutes) && a.start_forecast_mean_error_minutes >= 0
          ? `<small>${esc(sentence("Past start forecasts: mean error {a} min ({b} checked)", a.start_forecast_mean_error_minutes, a.start_forecast_checks))}</small>` : "";
        const outcomes = a.start_forecast_outcomes;
        const counts = ["within", "outside", "overrun", "unverified"].map(k => outcomes?.[k]);
        const coverage = counts.every(n => Number.isInteger(n) && n >= 0) && counts.some(n => n > 0)
          ? `<small>${esc(sentence("Past start forecasts: {a} within prior range, {b} outside, {c} overrun only, {d} unverified", ...counts))}</small>` : "";
        const legacy = ["runs", "errors"].map(k => a.legacy_learning?.[k]);
        const older = legacy.every(n => Number.isInteger(n) && n >= 0) && legacy.some(n => n > 0)
          ? `<small>${esc(sentence("Older learning lacks verified source or continuity: {a} run durations, {b} forecast errors", ...legacy))}</small>` : "";
        return `<div class="r${a.running ? " on" : " dim"}"><ha-icon icon="${esc(icon)}"></ha-icon><b${forecast || coverage || older ? ' class="wrap"' : ""}>${esc(a.name)}${forecast}${coverage}${older}</b><u>${tag}</u></div>`;
      }).join(""));
    }

    _drawInsights() {
      const el = this._$("ins"), r = this._ins;
      if (!el || !r) { if (el) el.hidden = true; return; }
      const h = r.heating || {}, nw = r.night_watch || {};
      const zones = (h.zones || []).filter((z) => z.warms_per_hour || z.comfortable_at);
      if (!zones.length && !nw.on) { el.hidden = true; return; }
      el.hidden = false;
      const up = { ...(h.usually_up || {}) }, wb = h.warm_by || {};
      if (wb.weekdays) up.weekdays = wb.weekdays; if (wb.weekends) up.weekends = wb.weekends;
      const upTxt = [up.weekdays && `WEEKDAYS ${up.weekdays}`, up.weekends && `WEEKENDS ${up.weekends}`].filter(Boolean).join(" · ");
      const zoneRows = zones.map((z) => `<div class="r"><ha-icon icon="mdi:radiator"></ha-icon><b>${esc(z.name)}</b>
          <u>${z.now != null ? z.now + "° NOW · " : ""}${z.warms_per_hour ? z.warms_per_hour + "°/H" : "LEARNING"}${z.comfortable_at ? " · USUALLY " + z.comfortable_at + "°" : ""}</u></div>
          ${z.needs_to_start ? `<div class="hint">TO BE ${z.comfortable_at}° BY ${esc(z.warm_by)} IT NEEDS TO START ${esc(z.needs_to_start)}${h.preheat ? " · WARMS UP EARLY ✓" : ""}</div>` : ""}`).join("");
      const recent = (nw.recent_unusual || []).slice(0, 3);
      const nwRows = nw.on ? `<div class="r"><ha-icon icon="mdi:shield-moon-outline"></ha-icon><b>Night watch</b>
          <u>${nw.learning ? `LEARNING · ${nw.days_of_history} DAYS` : `${(nw.watching || []).length} WATCHED`}${nw.announces ? " · SPEAKS" : ""}</u></div>`
        + (recent.length ? recent.map((t) => `<div class="hint">${esc(t).toUpperCase()}</div>`).join("") : '<div class="hint">NOTHING UNUSUAL IN THE LAST 3 DAYS</div>') : "";
      paint(el, this._h("HEATING &amp; NIGHT WATCH", upTxt ? "WARM BY " + upTxt : "") + zoneRows + nwRows);
    }

    _security() {
      if (this._secCache && Date.now() - this._secCache.t < 2000 && this._secCache.h === this._hass) return this._secCache.v;
      const v = this._securityNow();
      this._secCache = { t: Date.now(), h: this._hass, v };
      return v;
    }

    _securityNow() {
      const open = [], unlocked = [], alarms = [], unknown = [];
      let openings = 0, locks = 0;
      for (const st of Object.values(this._hass.states)) {
        const [d] = st.entity_id.split(".");
        const dc = st.attributes.device_class, name = st.attributes.friendly_name || st.entity_id;
        const state = st.attributes.restored || st.attributes.assumed_state ? "unknown" : st.state;
        if (d === "binary_sensor" && ["door", "window", "garage_door", "opening"].includes(dc)) {
          openings++;
          if (state === "on") open.push({ name, icon: dc === "window" ? "mdi:window-open-variant" : "mdi:door-open" });
          else if (state !== "off") unknown.push(name);
        } else if (d === "cover" && ["garage", "gate", "door"].includes(dc)) {
          openings++;
          if (["open", "opening"].includes(state)) open.push({ name, icon: "mdi:garage-open" });
          else if (state !== "closed") unknown.push(name);
        } else if (d === "lock") {
          locks++;
          if (["unlocked", "open", "opening", "jammed"].includes(state)) unlocked.push({ name, state });
          else if (state !== "locked") unknown.push(name);
        } else if (d === "alarm_control_panel") {
          alarms.push({ name, state });
          if (!["disarmed", "triggered", "pending", "armed_home", "armed_away", "armed_night", "armed_vacation", "armed_custom_bypass"].includes(state)) unknown.push(name);
        }
      }
      const key = JSON.stringify([open, unlocked, alarms, unknown, openings, locks]);
      return { open, unlocked, alarms, unknown, openings, locks, key };
    }

    // ---------- overview: today and coming up ----------
    _loadToday() {
      this._todayAt = Date.now();
      this._hass.callWS({ type: "sentient/today" }).then((r) => { this._today = r; this._drawToday(); }, () => {});
    }

    _drawToday() {
      const t = this._today, el = this._$("today"), el2 = this._$("soon");
      if (!t || !el || !el2) return;
      const ic = { "clear-night": "mdi:weather-night", cloudy: "mdi:weather-cloudy", fog: "mdi:weather-fog", hail: "mdi:weather-hail", lightning: "mdi:weather-lightning", "lightning-rainy": "mdi:weather-lightning-rainy", partlycloudy: "mdi:weather-partly-cloudy", pouring: "mdi:weather-pouring", rainy: "mdi:weather-rainy", snowy: "mdi:weather-snowy", "snowy-rainy": "mdi:weather-snowy-rainy", sunny: "mdi:weather-sunny", windy: "mdi:weather-windy", exceptional: "mdi:alert-circle-outline" };
      const w = t.weather, hz = (t.heating || {}).zones || [], nx = (t.heating || {}).next;
      const tiles = [];
      if (w) tiles.push(`<div class="tt"><ha-icon icon="${esc(ic[w.condition] || "mdi:weather-partly-cloudy")}"></ha-icon><b>${esc(w.temp)}${esc(w.unit || "°")}</b><span>${esc(String(w.condition).replace(/-/g, " ").toUpperCase())}${w.wind != null ? " · WIND " + esc(w.wind) : ""}</span></div>`);
      for (const z of hz.slice(0, 2)) tiles.push(`<div class="tt${z.action === "heating" ? " warm" : ""}"><ha-icon icon="mdi:thermometer"></ha-icon><b>${esc(z.now ?? "–")}°</b><span>${esc(z.name.toUpperCase())}${z.state === "off" ? " · HEATING OFF" : z.target != null ? " · SET " + esc(z.target) + "°" : ""}</span></div>`);
      const ppl = (t.people || []).map((p) => `<span class="pp${p.home ? " home" : ""}">${esc(p.name.toUpperCase())} · ${p.home ? "HOME" : esc(String(p.where).replace(/_/g, " ").toUpperCase())}</span>`).join("");
      paint(el, this._h("TODAY", new Date().toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "short" }).toUpperCase())
        + `<div class="ttiles">${tiles.join("") || '<div class="e">CHOOSE A WEATHER ENTITY IN SETTINGS → BRIEFINGS</div>'}</div>`
        + (ppl ? `<div class="ppl">${ppl}</div>` : "")
        + (nx ? `<div class="hint">HEATING NEXT: ${esc(new Date(nx.time).toLocaleString(LOCALE, { weekday: "short", hour: "2-digit", minute: "2-digit" }).toUpperCase())} ${nx.what === "on" ? "ON TO " + esc(nx.temp) + "°" : "NIGHT TEMPERATURE" + (nx.night != null ? " " + esc(nx.night) + "°" : "")} · ${esc(nx.name.toUpperCase())}</div>` : ""));
      const kic = { alarm: "mdi:alarm", routine: "mdi:calendar-sync", bins: "mdi:trash-can-outline", watch: "mdi:eye-outline" };
      const when = (iso) => { const d = new Date(iso), today = new Date(); const tm = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }); return d.toDateString() === today.toDateString() ? tm : d.toLocaleDateString(LOCALE, { weekday: "short" }).toUpperCase() + " " + tm; };
      paint(el2, this._h("COMING UP", (t.soon || []).length ? `${t.soon.length}` : "")
        + ((t.soon || []).map((x) => `<div class="r${x.kind === "routine" ? " dim" : ""}"><ha-icon icon="${esc(kic[x.kind] || "mdi:clock-outline")}"></ha-icon><b>${esc(x.what)}</b><u>${esc(when(x.when))}</u></div>`).join("")
          || '<div class="e">NOTHING DUE IN THE NEXT DAY OR SO</div>'));
    }

    // ---------- the day so far (overview) ----------
    _loadDay() {
      this._dayAt = Date.now();
      this._hass.callWS({ type: "sentient/day" }).then((r) => { this._day = r; this._drawDay(); }, () => { this._day = null; this._drawDay(); });
    }

    _drawDay() {
      const el = this._$("day");
      if (!el) return;
      const d = this._day;
      el.hidden = !(d && d.on);
      if (!d || !d.on) { paint(el, ""); return; }
      const G = [["movement", "MOVEMENT"], ["spoke", "SAID"], ["outside", "OUTSIDE"], ["you", "YOU ASKED"]];
      const facts = [d.first_move ? esc(sentence("FIRST UP {a}", d.first_move)) : "", d.busiest ? esc(sentence("BUSIEST {a}", d.busiest)) : ""].filter(Boolean).join(" · ");
      paint(el, this._h("THE DAY SO FAR", facts)
        + `<div class="dkey">${G.map(([k, l]) => `<span class="${k}"><i></i>${d.totals[k]} ${l}</span>`).join("")}</div>`);
      this._drawDial();
    }

    // The day around the core: midnight at the top, one bar an hour, the night's sleep, the next alarm and the hand at now
    _drawDial() {
      const el = this._$("hdial");
      if (!el || this._view !== "overview") return;
      const C = 200, now = new Date(), hour = now.getHours() + now.getMinutes() / 60;
      const xy = (h, r) => { const a = (h / 24) * 2 * Math.PI - Math.PI / 2; return `${(C + r * Math.cos(a)).toFixed(1)} ${(C + r * Math.sin(a)).toFixed(1)}`; };
      const arc = (from, to, r, cls) => { const span = (to - from + 24) % 24; return span < 0.05 ? "" : `<path class="${cls}" d="M${xy(from, r)}A${r} ${r} 0 ${span > 12 ? 1 : 0} 1 ${xy(to, r)}"/>`; };
      const clock = (t) => { const m = /^(\d{1,2}):(\d\d)/.exec(String(t || "")); return m ? +m[1] + m[2] / 60 : null; };
      const d = this._day && this._day.on ? this._day : null;
      const kinds = ["movement", "spoke", "outside", "you"];
      const top = d ? Math.max(1, ...d.hours.map((h) => kinds.reduce((n, k) => n + h[k], 0))) : 1;
      let svg = "";
      for (let q = 0; q < 96; q++) svg += `<path class="${q % 4 ? "tk" : "tk hr"}" d="M${xy(q / 4, 188)}L${xy(q / 4, q % 4 ? 191 : 194)}"/>`;
      if (d) d.hours.forEach((h, i) => {
        let r = 149;
        svg += `<path class="db0" d="M${xy(i + 0.5, r)}L${xy(i + 0.5, 183)}"/>`;
        for (const k of kinds) if (h[k]) { const to = r + Math.max(1.5, (h[k] / top) * 34); svg += `<path class="db ${k}" d="M${xy(i + 0.5, r)}L${xy(i + 0.5, to)}"/>`; r = to; }
      });
      svg += arc(0, hour, 143, "gone") + arc(hour, 24, 143, "left");
      const bed = clock(this._attr("house", "usual_bedtime")), up = clock(this._attr("house", "usual_up"));
      if (bed != null && up != null) svg += arc(bed, up, 198, "sleep");
      const alarm = this._attr("house", "next_alarm");
      if (alarm) { const a = new Date(alarm), [x, y] = xy(a.getHours() + a.getMinutes() / 60, 198).split(" "); svg += `<circle class="alarm" cx="${x}" cy="${y}" r="3.6"/>`; }
      const [hx, hy] = xy(hour, 143).split(" ");
      svg += `<path class="hand" d="M${xy(hour, 143)}L${xy(hour, 188)}"/><circle class="hand" cx="${hx}" cy="${hy}" r="3.2"/>`;
      const label = (h) => `<span style="left:${(50 + 32 * Math.sin(h / 12 * Math.PI)).toFixed(1)}%;top:${(50 - 32 * Math.cos(h / 12 * Math.PI)).toFixed(1)}%">${String(h).padStart(2, "0")}</span>`;
      paint(el, `<svg viewBox="0 0 400 400" aria-hidden="true">${svg}</svg>${[0, 6, 12, 18].map(label).join("")}`);
    }

    _visuals() { return this._visualsAsked || (this._visualsAsked = import("./sentient-panel-visuals.js")); }

    // the dashboard's own core, live; the page's picture stays when this device can't draw it
    _startCore() {
      if (this._core !== undefined) return;
      this._core = null;
      const turn = this._coreTurn = {};
      const mode = () => {
        const ai = this._attr("mind", "ai", {});
        return ai.failing ? "warn" : (this._st("house") || {}).state === "asleep" ? "off" : this._$("reply").querySelector(".thinking") ? "think" : "";
      };
      this._visuals().then((v) => v.createCore(this._$("horb"), mode)).then((core) => {
        if (this._coreTurn !== turn || !this.isConnected) { core?.stop(); return; }
        this._core = core;
      }).catch(() => {});
    }

    // ---------- what it's thinking (Mind tab) ----------
    _innerScope() {
      const guest = Boolean(this._attr("mind", "guest_mode", false) || this._st("guest_mode")?.state === "on");
      return { guest, key: `${this._hass.user?.id || ""}:${this._hass.user?.is_admin || false}:${guest}` };
    }

    _loadInner() {
      const { guest, key } = this._innerScope();
      if (key !== this._innerScopeKey) {
        this._innerScopeKey = key;
        this._innerAt = 0;
        this._inner = this._brain = this._mcheck = this._writeups = this._house = null;
        this._drawInner();
        this._drawBrain();
        this._drawHouse();
        this._drawCheck();
      }
      if (this._innerAt && Date.now() - this._innerAt < 60000) return;
      this._innerAt = Date.now();
      const request = this._innerRequest = {};
      const current = () => request === this._innerRequest && this._innerScope().key === key;
      const load = (type, accept) => this._hass.callWS({ type }).then(
        (result) => { if (current()) accept(result); },
        () => { if (current()) accept(null); },
      );
      if (!guest) {
        load("sentient/inner", (result) => { this._inner = result; this._drawInner(); });
        load("sentient/memory/review", (result) => { this._mcheck = result?.pairs || []; this._drawCheck(); });
        load("sentient/house_model", (result) => { this._house = result; this._drawHouse(); });
      }
      load("sentient/brain", (result) => { this._brain = result; this._drawBrain(); });
      if (!guest && this._hass.user?.is_admin) load("sentient/writeups", (result) => { this._writeups = result?.items || []; this._render(); });
    }

    // HOW THE HOUSE BEHAVES: how each room warms and cools, what devices cost and readings that aren't their usual
    _drawHouse() {
      const el = this._$("mhouse");
      if (!el) return;
      const m = this._house;
      el.hidden = !(m && m.on);
      if (!m || !m.on) { paint(el, ""); return; }
      const row = (icon, title, small, cls = "") => `<div class="r${cls}"><ha-icon icon="mdi:${icon}"></ha-icon><b class="wrap">${esc(title)}<small>${esc(small)}</small></b></div>`;
      const num = (v, places) => Number(v).toLocaleString(LOCALE, { maximumFractionDigits: places });
      const cash = (v) => `${m.symbol || ""}${Number(v).toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      const rooms = m.rooms || [], rows = [];
      rooms.filter((r) => r.learned).forEach((r) => rows.push(row("home-thermometer-outline", sentence("{a} warms {b}° an hour", r.room, num(r.warms_an_hour, 1)),
        `${sentence("loses {a}° an hour when it's 10° colder outside", num(r.loses_a_tenth, 1))} · ${sentence("forecasts miss by {a}° over 3 hours", num(r.off_by, 1))}`)));
      const waiting = rooms.filter((r) => !r.learned).map((r) => r.room);
      if (waiting.length) rows.push(row("timer-sand", T("Rooms it can't forecast yet"), waiting.join(" · "), " dim"));
      (m.devices || []).slice(0, 5).forEach((d) => rows.push(row("lightning-bolt-outline", sentence("{a} uses {b} kWh a day", d.name, num(d.kwh_a_day, 2)),
        [d.cost_a_day != null ? sentence("{a} a day", cash(d.cost_a_day)) : "", d.cost_an_hour != null ? sentence("{a} an hour while it runs", cash(d.cost_an_hour)) : ""].filter(Boolean).join(" · "))));
      (m.unusual || []).slice(0, 4).forEach((u) => rows.push(row("chart-bell-curve", sentence("{a} isn't its usual", u.name),
        sentence("{a} on the last full day, usually {b}", `${num(u.latest, 2)} ${u.unit || ""}`.trim(), `${num(u.usual, 2)} ${u.unit || ""}`.trim()), " warn")));
      if (!m.learned_at) rows.push(`<div class="e">${esc(T("Reading the last four weeks of history"))}</div>`);
      if (m.problem) rows.push(`<div class="e">${esc(T("The history couldn't be read last time, so this may be old"))}</div>`);
      paint(el, this._h("HOW THE HOUSE BEHAVES", "") + rows.join("") + this._houseScenarios(m));
    }

    _houseScenarios(model) {
      const inputs = model.scenario_inputs;
      if (!inputs || !this._hass.user?.is_admin || this._innerScope().guest) return "";
      const result = this._scenarioResult || {};
      const params = this._scenarioInputs || {};
      const labels = { heating_off: "Heating off", open_window: "Open window", delay_heating: "Delay heating", appliance_overlap: "Overlapping appliances" };
      const options = (rows, value) => rows.map((row) =>
        `<option value="${esc(row.id)}"${row.id === value ? " selected" : ""}>${esc(row.name)}</option>`).join("");
      const rooms = (result.rooms || []).map((r) => `<div class="r"><b class="wrap">${esc(r.room)}
        <small>${esc(r.baseline)} → ${esc(r.scenario)} ${esc(result.unit)} · ${esc(sentence("forecasts miss by {a}° over 3 hours", r.historical_3h_mean_error))}</small></b></div>`).join("");
      const notes = [result.error, result.record_warning, result.coverage, result.assumptions,
        result.delay_note, result.alternative, ...(result.preflight || []).map((row) => row.note)].filter(Boolean);
      const outcomes = (model.predictions || []).map((row) =>
        `<div class="r"><b class="wrap">${esc(row.room)} · ${hm(row.through)}<small><span>${esc(T("Baseline forecast"))}</span>: ${esc(row.expected)} ${esc(row.unit)}
        ${row.status === "observed" && row.observed != null ? ` → <span>${esc(T("OBSERVED"))}</span> ${esc(row.observed)} ${esc(row.unit)}`
          : ` · <span>${esc(T(row.status === "pending" ? "Pending" : "Unverified"))}</span>`}</small>
        ${row.status !== "pending" && Number.isInteger(row.observed_sensors) && Number.isInteger(row.sensor_count)
          ? `<small>${esc(sentence("Sensors observed near the end: {a}/{b}", row.observed_sensors, row.sensor_count))}</small>` : ""}</b>
        ${row.status === "pending" ? `<button class="btn sm ghost" data-act="houseobserved" data-id="${esc(row.id)}">${esc(T("Check reading"))}</button>` : ""}</div>`).join("");
      const loads = result.overlap_watts == null ? "" : `<div class="r"><b>${esc(result.overlap_watts)} W → ${esc(result.separate_watts)} W
        <small>${esc(result.energy_kwh)} kWh</small></b></div>`;
      return this._h(esc(T("House scenarios")), "") + `<div id="scenario-form" class="row lh">
        <label>${esc(T("What if?"))} <select data-scenario="scenario">${options(Object.entries(labels).map(([id, name]) => ({ id, name: T(name) })), params.scenario)}</select></label>
        <label>${esc(T("Hours"))} <input data-scenario="hours" type="number" min="1" max="8" value="${esc(params.hours || 3)}"></label>
        <label>${esc(T("Room"))} <select data-scenario="room"><option value="">—</option>${options(inputs.rooms, params.room)}</select></label>
        <label>${esc(T("Extra heat loss (%)"))} <input data-scenario="loss_increase" type="number" min="10" max="200" value="${esc(params.loss_increase || 50)}"></label>
        <label>${esc(T("Delay (minutes)"))} <input data-scenario="delay_minutes" type="number" min="0" max="180" value="${esc(params.delay_minutes ?? 30)}"></label>
        <label>${esc(T("Appliance one"))} <select data-scenario="first"><option value="">—</option>${options(inputs.loads, params.first)}</select></label>
        <label>${esc(T("Appliance two"))} <select data-scenario="second"><option value="">—</option>${options(inputs.loads, params.second)}</select></label>
        <label><input data-scenario="record" type="checkbox"> ${esc(T("Keep baseline to check later"))}</label>
        <button class="btn sm" data-act="housescenario" ${this._scenarioBusy ? "disabled" : ""}>${esc(T("Compare"))}</button>
      </div>` + rooms + loads + notes.map((note) => `<div class="e">${esc(T(note))}</div>`).join("")
        + (result.missing_rooms?.length ? `<div class="e">${esc(T("Rooms it can't forecast yet"))} · ${esc(result.missing_rooms.join(", "))}</div>` : "") + outcomes;
    }

    async _runHouseScenario(prediction) {
      const model = this._house;
      if (!model?.scenario_inputs || this._scenarioBusy || this._view !== "mind" || this._innerScope().guest) return;
      const form = this._$("scenario-form");
      const value = (name) => form.querySelector(`[data-scenario="${name}"]`).value;
      const params = { scenario: value("scenario"), hours: Number(value("hours")), room: value("room"),
        loss_increase: Number(value("loss_increase")), delay_minutes: Number(value("delay_minutes")),
        first: value("first"), second: value("second") };
      this._scenarioInputs = params;
      const { first, second, ...fields } = params;
      const request = prediction ? { prediction } : { ...fields,
        record: form.querySelector('[data-scenario="record"]').checked,
        ...(params.scenario === "appliance_overlap" && { loads: [first, second] }) };
      this._scenarioBusy = true;
      try {
        const result = await this._hass.callWS({ type: "sentient/house/scenario", ...request });
        if (this._house !== model || this._view !== "mind" || this._innerScope().guest) return;
        this._scenarioResult = prediction && !result.error ? this._scenarioResult : result;
        model.predictions = result.predictions;
      } catch (err) {
        if (this._house === model && !this._innerScope().guest) this._scenarioResult = { error: err.message };
      } finally {
        this._scenarioBusy = false;
        this._drawHouse();
      }
    }

    // HOW I'M LEARNING: retrospective familiarity, prospective opening forecasts, outcomes and AI calls saved
    _drawBrain() {
      const el = this._$("mlearn");
      if (!el) return;
      const b = this._brain;
      el.hidden = !(b && b.on);
      if (!b || !b.on) { paint(el, ""); return; }
      const pct = (v) => (v == null ? "—" : `${v}%`);
      const p = b.prediction || {}, o = b.outcome || {}, ind = b.independence || {};
      const rings = [];
      const ring = (v) => `<span class="ring" aria-hidden="true"><svg viewBox="0 0 64 64"><circle cx="32" cy="32" r="27"/>${v ? `<circle class="v" cx="32" cy="32" r="27" pathLength="100" stroke-dasharray="${Math.min(100, v)} 100"/>` : ""}</svg><i>${v == null ? "—" : `${v}<small>%</small>`}</i></span>`;
      // retrospective familiarity, day by day (not a forward prediction score)
      const days = (b.trend || []).map((t) => t.percent).filter((v) => v != null);
      const low = Math.min(...days), tall = Math.max(8, Math.max(...days) - low);
      const spot = (v, i) => `${(i / (days.length - 1) * 100).toFixed(1)} ${(34 - (v - low) / tall * 28).toFixed(1)}`;
      const trend = days.length > 2 ? `<div class="ltrend" aria-hidden="true"><svg viewBox="0 0 100 40" preserveAspectRatio="none"><path class="a" d="M0 40L${days.map(spot).join("L")}L100 40Z"/><path class="l" d="M${days.map(spot).join("L")}"/></svg><i style="top:${(34 - (days.at(-1) - low) / tall * 28) / 40 * 100}%"></i></div>` : "";
      const rows = [];
      rings.push(`<div class="lg">${ring(p.percent)}<b class="wrap">${esc(sentence(T("Familiarity: {a} of today's changes"), pct(p.percent)))}<small>${b.warming ? "warming up from history…" : `${esc(sentence("{a} judged", p.judged || 0))}${(b.trend || []).length > 1 ? ` · ${esc(sentence("{a}% → {b}% over {c} days", b.trend[0].percent, b.trend[b.trend.length - 1].percent, b.trend.length))}` : ""}`}</small></b></div>`);
      const f = b.forward_openings;
      if (this._hass?.user?.is_admin && !this._innerScope().guest && b.expectations_on && b.ledger_on
          && f?.kind === "reported_contact_openings" && f.outcomes) {
        const count = (v) => Number.isSafeInteger(v) && v >= 0 ? v : 0;
        const [hit, falseAlarm, miss, clear, unverified] = ["hit", "false_alarm", "miss", "clear", "unverified"].map((k) => count(f.outcomes[k]));
        const info = sentence(T("Sensor reports only: {a} verified windows · {b} pending · {c} min each"),
          hit + falseAlarm + miss + clear, count(f.pending), count(f.horizon_minutes));
        const outcomes = sentence(T("{a} hits · {b} false alarms · {c} misses · {d} correctly quiet · {e} unverified"),
          hit, falseAlarm, miss, clear, unverified);
        rows.push(`<div class="r" data-opening-forecasts><ha-icon icon="mdi:chart-timeline-variant"></ha-icon><b class="wrap" data-no-i18n>${esc(T("Forecasts of reported openings (learning only)"))}<small>${esc(info)}<br>${esc(outcomes)}</small></b></div>`);
      }
      if ((p.surprises || []).length) rows.push(`<div class="r warn"><ha-icon icon="mdi:alert-decagram-outline"></ha-icon><b class="wrap">Surprises today<small data-no-i18n>${esc(p.surprises.slice(-3).map((x) => sentence(T("{a} {b} at {c}"), x.name || x.entity, stateLabel(this._hass, x.entity, x.new), hm(x.ts * 1000))).join(" · "))}</small></b></div>`);
      rings.push(`<div class="lg">${ring(o.percent)}<b class="wrap">${esc(sentence("Reactions: {a} went well", pct(o.percent)))}<small>${esc(sentence("{a} acted on", o.good || 0))} · ${esc(sentence("{a} put straight back (30 days)", o.bad || 0))}</small></b></div>`);
      rings.push(`<div class="lg">${ring(ind.percent)}<b class="wrap">${esc(sentence("Without the AI: {a}", pct(ind.percent)))}<small>${esc(sentence("{a} saved today", ind.without_ai || 0))} · ${esc(sentence("{a} AI calls", ind.ai_calls ?? "?"))}${b.gating === "watch" && b.would_skip ? ` · ${esc(sentence("skipping the usual would save {a}", b.would_skip))}` : ""}${b.gating === "watch" && b.gating_evidence?.quiet_percent != null ? ` · ${esc(sentence("the AI stayed quiet about {a} of them", pct(b.gating_evidence.quiet_percent)))}` : ""}</small></b></div>`);
      const gr = b.gating_evidence?.reasons;
      if (gr && b.gating === "watch") rows.push(`<div class="r"><ha-icon icon="mdi:clipboard-search-outline"></ha-icon><b class="wrap">${esc(sentence(T("Remark checks in {a} days: {b} considered"), b.gating_evidence.reason_days, gr.considered))}<small>${esc(sentence(T("{a} need more history · {b} unusual · {c} eligible · {d} invalid or failed AI results"), gr.insufficient_history, gr.not_usual, gr.eligible, gr.unverified_result))}</small></b></div>`);
      const ab = b.answered_by || {}, abt = ab.turns || {}, abj = ab.jobs || {};
      if ((abt.rules || 0) + (abt.main || 0) + (abt.backup || 0) + (abj.usual || 0) + (abj.strong || 0)) rows.push(`<div class="r"><ha-icon icon="mdi:account-voice"></ha-icon><b class="wrap">${esc(sentence("Who answered in the last {a} days", ab.days || 7))}<small>${esc(sentence("voice: {a} by Sentient's own rules, {b} by the main agent, {c} by the backup", abt.rules || 0, abt.main || 0, abt.backup || 0))} · ${esc(sentence("background jobs: {a} by the usual AI, {b} by the stronger AI", abj.usual || 0, abj.strong || 0))}</small></b></div>`);
      rows.push(`<div class="r"><ha-icon icon="mdi:database-clock-outline"></ha-icon><b class="wrap">${b.ledger_on ? esc(sentence("House ledger: {a} changes", (b.ledger || 0).toLocaleString(LOCALE))) : "House ledger: off"}<small>${esc(sentence("{a} switched by themselves this week", b.unexplained_week || 0))} · ${esc(sentence("search: {a}", b.search))}${b.recall_misses ? ` · ${esc(sentence("{a} found nothing today", b.recall_misses))}` : ""}</small></b></div>`);
      const c = b.corrections;
      if (c && c.corrections) rows.push(`<div class="r"><ha-icon icon="mdi:school-outline"></ha-icon><b class="wrap">${esc(c.stuck_rate == null ? sentence("Corrections without observed repeats: {a} of {b}", c.stuck, c.judged) : sentence("Corrections without observed repeats: {a}%", Math.round(c.stuck_rate * 100)))}<small>${esc(sentence("{a} thumbs down, shushes and hushes this month", c.corrections))} · ${esc(sentence("{a} still mentioned again within a fortnight", c.said_again))} · ${esc(sentence("{a} still being watched", c.corrections - c.judged))} · silence is not proof a correction worked</small></b></div>`);
      if ((b.by_themselves || []).length) rows.push(`<div class="r dim"><ha-icon icon="mdi:help-circle-outline"></ha-icon><b class="wrap">Switched by themselves most this week<small>${esc(b.by_themselves.map((x) => `${x.name} ${x.times}×`).join(" · "))}</small></b></div>`);
      const beliefLabel = (belief) => {
        const { claim, params } = belief;
        if (isEnglish(this._hass) || belief.kind !== "by_itself" || !params) return esc(claim);
        // The stored claim keeps its original name even if the entity was renamed.
        const end = claim.lastIndexOf(` goes to ${params.state} by itself around `);
        const template = T("{a} goes to {b} by itself around {c}");
        if (end < 0 || template === "{a} goes to {b} by itself around {c}") return esc(claim);
        return `<span data-no-i18n>${esc(sentence(template, claim.slice(0, end),
          stateLabel(this._hass, params.entity, params.state), `${String(params.hour).padStart(2, "0")}:00`))}</span>`;
      };
      (b.beliefs || []).slice(0, 4).forEach((x) => rows.push(`<div class="r${x.status === "held" ? "" : " dim"}"><ha-icon icon="mdi:lightbulb-question-outline"></ha-icon><b class="wrap">${beliefLabel(x)}<small>${esc(x.status)} · ${esc(sentence("confidence {a}%", Math.round(x.confidence * 100)))} · ${esc(sentence("{a} held, {b} missed", x.support, x.against))}</small></b></div>`));
      (b.voice || []).forEach((v) => rows.push(`<div class="r warn"><ha-icon icon="mdi:microphone-off"></ha-icon><b class="wrap">${esc(sentence("{a} is slow to hear you", v.name))}<small>${esc(v.samples.map((s) => sentence("{a}s for {b} words", s.seconds, s.words)).join(" · "))}</small></b></div>`));
      (b.trust || []).slice(0, 3).forEach((t) => rows.push(`<div class="r dim"><ha-icon icon="mdi:shield-half-full"></ha-icon><b class="wrap">${esc(sentence("{a}: trusted {b}%", t.name, Math.round(t.trust * 100)))}<small>${esc(t.why)}</small></b></div>`));
      const admin = this._hass.user && this._hass.user.is_admin;
      if (admin && !this._innerScope().guest && Array.isArray(b.rule_outcomes)) {
        rows.push(`<div class="r"><ha-icon icon="mdi:clipboard-check-outline"></ha-icon><b class="wrap">${esc(T("Rule outcomes"))}<small>${esc(T("Up to 14 days of reports for rules with one light or switch command."))}</small></b></div>`);
        if (!b.rule_outcomes.length) rows.push(`<div class="e">${esc(T("No rule outcome evidence yet."))}</div>`);
        const names = new Map();
        for (const rule of b.rule_outcomes) names.set(rule.name, (names.get(rule.name) || 0) + 1);
        for (const rule of b.rule_outcomes) {
          const name = names.get(rule.name) > 1 ? `${rule.name} (${rule.id})` : rule.name;
          const counts = rule.outcomes || {};
          const outcomes = [
            sentence(T("{a} opportunities"), rule.opportunities || 0),
            sentence(T("{a} target reported · {b} other state · {c} action errors"),
              counts.reported_target || 0, counts.reported_other || 0, counts.action_error || 0),
            sentence(T("{a} linked to another action · {b} unconfirmed · {c} unavailable · {d} already at target"),
              counts.other_actor || 0, counts.unconfirmed || 0, counts.unavailable || 0, counts.already_target || 0),
          ];
          const details = !rule.supported ? [T("Outcome check unavailable for this rule.")]
            : !Object.keys(counts).length ? [T("No rule outcome evidence yet.")] : outcomes;
          rows.push(`<div class="r" data-rule-outcome="${esc(rule.id)}"><b class="wrap" data-no-i18n>${esc(name)}<small>${details.map(esc).join("<br>")}</small></b></div>`);
        }
      }
      paint(el, this._h("HOW I'M LEARNING", b.gating === "on" ? "SKIPPING THE USUAL" : b.gating === "watch" ? "WATCHING" : "")
        + `<div class="lgs">${rings.join("")}</div>` + trend + rows.join("")
        + (admin ? `<div class="r dim"><ha-icon icon="mdi:eraser"></ha-icon><b class="wrap">Start again<small><a class="lnk" data-act="brainclear" data-id="ledger">Clear the ledger</a> · <a class="lnk" data-act="brainclear" data-id="learning">Clear what it learned</a></small></b></div>` : ""));
    }

    _drawCheck() {
      const el = this._$("mcheck");
      if (!el) return;
      const pairs = this._mcheck || [];
      el.hidden = !pairs.length;
      if (!pairs.length) { paint(el, ""); return; }
      const admin = this._hass.user && this._hass.user.is_admin;
      paint(el, this._h("MEMORY CHECK-UP", `${pairs.length} TO LOOK AT`)
        + pairs.map((p) => `<div class="mc"><div class="mck">${p.kind === "possible" ? esc(T("to look at").toUpperCase()) : p.kind === "conflict" ? "THESE SAY DIFFERENT THINGS" : "THE SAME THING TWICE"}</div>`
          + `<div class="mct"><b>${esc(p.newer.text)}</b><small>NEWER · ${esc(p.newer.category.toUpperCase())}${p.newer.pinned ? " · PINNED" : ""}</small></div>`
          + `<div class="mct"><b>${esc(p.older.text)}</b><small>OLDER · ${esc(p.older.category.toUpperCase())}${p.older.pinned ? " · PINNED" : ""}</small></div>`
          + (admin ? `<div class="row"><button class="btn sm" data-act="mckeep" data-id="${esc(p.pair)}" data-keep="${esc(p.newer.id)}">KEEP NEWER</button><button class="btn sm ghost" data-act="mckeep" data-id="${esc(p.pair)}" data-keep="${esc(p.older.id)}">KEEP OLDER</button><button class="btn sm ghost" data-act="mckeep" data-id="${esc(p.pair)}" data-keep="">BOTH ARE RIGHT</button></div>` : "")
          + `</div>`).join(""));
    }

    _drawInner() {
      const el = this._$("minner");
      if (!el) return;
      const i = this._inner;
      this._drawKnow();
      const off = !i || !(i.learn || i.day || i.thoughts_on);
      el.hidden = off;
      if (off) { paint(el, ""); return; }
      const icon = { lesson: "mdi:school-outline", day: "mdi:weather-sunset-up", guess: "mdi:crystal-ball", memory: "mdi:brain" };
      const admin = this._hass.user && this._hass.user.is_admin;
      const th = i.thoughts || [];
      const bits = [i.corrections != null ? `${i.corrections} CORRECTIONS · 2 WEEKS` : "", i.prediction && i.prediction.tried ? `NEXT ROOM ${Math.round((i.prediction.rate || 0) * 100)}% RIGHT` : ""].filter(Boolean).join(" · ");
      paint(el, this._h("WHAT I'M THINKING", th.length ? `${th.length}` : "")
        + (th.map((t) => `<div class="r"><ha-icon icon="${esc(icon[t.kind] || "mdi:thought-bubble-outline")}"></ha-icon><b class="wrap">${esc(t.text)}<small>${esc(t.why || "")}</small></b>${admin && !["guess", "memory"].includes(t.kind) ? `<button class="btn sm ghost" data-act="innerno" data-id="${esc(t.key)}" title="Dismiss">✕</button>` : ""}</div>`).join("")
          || '<div class="e">NOTHING TO REPORT · IT SAYS SO WHEN IT LEARNS SOMETHING</div>')
        + (i.noisy || []).map((n) => `<div class="r dim"><ha-icon icon="mdi:volume-off"></ha-icon><b class="wrap">I keep deciding the ${esc(n.name.toLowerCase())} isn't worth mentioning (${n.times} times this week)<small>each look costs an AI call</small></b>${admin ? `<button class="btn sm ghost" data-act="unwatch" data-id="${esc(n.entity_id)}">STOP WATCHING</button>` : ""}</div>`).join("")
        + (bits ? `<div class="hint">${esc(bits)}</div>` : ""));
    }

    // ---------- rooms at a glance (House tab) and around the house (overview) ----------
    _loadGlance() {
      this._glAt = Date.now();
      this._hass.callWS({ type: "sentient/glance" }).then((r) => { this._gl = r; this._drawRooms(); this._drawAround(); }, () => { this._gl = null; this._drawRooms(); this._drawAround(); });
    }

    _ago(m) {
      return m == null ? "" : m < 1 ? "JUST NOW" : m < 60 ? `${m}M AGO` : m < 1440 ? `${Math.floor(m / 60)}H AGO` : `${Math.floor(m / 1440)}D AGO`;
    }

    _drawRooms() {
      const el = this._$("rooms");
      if (!el) return;
      const rows = this._gl && this._gl.on ? this._gl.rooms || [] : [];
      el.hidden = !rows.length;
      if (!rows.length) { paint(el, ""); return; }
      const lit = rows.reduce((n, r) => n + r.lights_on.length, 0), open = rows.reduce((n, r) => n + r.open.length, 0);
      const tile = (r) => {
        const on = r.lights_on.length;
        const chips = [
          r.lights ? `<button class="rc${on ? " on" : ""}"${on ? ` data-act="roomlights" data-id="${esc(r.area_id)}" title="Turn off: ${esc(r.lights_on.join(", "))}"` : " disabled"}><ha-icon icon="${on ? "mdi:lightbulb-on" : "mdi:lightbulb-outline"}"></ha-icon>${on ? `${on} ON` : "OFF"}</button>` : "",
          r.open.length ? `<span class="rc warn" title="${esc(r.open.join(", "))}"><ha-icon icon="mdi:window-open-variant"></ha-icon>${r.open.length} OPEN</span>` : "",
          r.moving || r.moved_mins != null ? `<span class="rc${r.moving ? " live" : ""}"><ha-icon icon="mdi:motion-sensor"></ha-icon>${r.moving ? "MOVING" : this._ago(r.moved_mins)}</span>` : "",
          r.playing.length ? `<span class="rc live" title="${esc(r.playing.join(", "))}"><ha-icon icon="mdi:music"></ha-icon>${esc(r.playing[0].toUpperCase())}</span>` : "",
        ].join("");
        return `<div class="rt${r.likely ? " here" : ""}${on ? " lit" : ""}"><div class="rn"><ha-icon icon="${esc(r.icon || "mdi:floor-plan")}"></ha-icon><b title="${esc(r.name)}">${esc(r.name)}</b>${r.likely ? "<s>HERE</s>" : r.outdoor ? "<s>OUTSIDE</s>" : ""}</div>`
          + `<div class="rv"><span class="rtemp" title="${r.temp != null ? esc((r.temp_set ? "Chosen in the area's settings: " : "From ") + (r.temp_from || []).join(", ")) : "No room temperature sensor. Choose one in Home Assistant: Settings > Areas, labels &amp; zones > this area > Temperature sensor"}">${r.temp != null ? esc(r.temp) + "°" : "–"}</span>${r.humidity != null ? `<span class="rh">${esc(r.humidity)}%</span>` : ""}${r.heating ? `<ha-icon class="fl" icon="mdi:fire" title="${esc(r.heating)} heating"></ha-icon>` : ""}</div>`
          + `<div class="rs">${chips}</div></div>`;
      };
      paint(el, this._h("ROOMS", `${rows.length} ROOMS${lit ? ` · ${lit} LIGHT${lit > 1 ? "S" : ""} ON` : ""}${open ? ` · ${open} OPEN` : ""}`) + `<div class="rgrid">${rows.map(tile).join("")}</div>`);
    }

    _drawAround() {
      const el = this._$("around");
      if (!el) return;
      const s = this._gl && this._gl.on ? this._gl.summary : null;
      el.hidden = !s;
      if (!s) { paint(el, ""); return; }
      const rows = [];
      if (s.lights_on.length) rows.push(`<div class="r"><ha-icon icon="mdi:lightbulb-on"></ha-icon><b class="wrap">Lights on<small>${s.lights_on.map((l) => `<a class="lnk" data-act="roomlights" data-id="${esc(l.area_id)}" title="Turn them off">${esc(l.room)}${l.count > 1 ? " ×" + l.count : ""}</a>`).join(" · ")}</small></b><u>TAP A ROOM · OFF</u></div>`);
      else rows.push(`<div class="r dim"><ha-icon icon="mdi:lightbulb-outline"></ha-icon><b>All the lights are off</b></div>`);
      if (s.open.length) rows.push(`<div class="r warn"><ha-icon icon="mdi:window-open-variant"></ha-icon><b class="wrap">${s.open.length} open<small>${esc(s.open.map((o) => o.what).join(" · "))}</small></b></div>`);
      if (s.moving.length) rows.push(`<div class="r"><ha-icon icon="mdi:motion-sensor"></ha-icon><b class="wrap">Movement now<small>${esc(s.moving.join(" · "))}</small></b></div>`);
      if (s.playing.length) rows.push(`<div class="r"><ha-icon icon="mdi:music"></ha-icon><b class="wrap">Playing<small>${esc(s.playing.join(" · "))}</small></b></div>`);
      if (s.warmest) rows.push(`<div class="r"><ha-icon icon="mdi:thermometer-lines"></ha-icon><b class="wrap">Warmest ${esc(s.warmest.room)} ${esc(s.warmest.temp)}°<small>coolest ${esc(s.coolest.room)} ${esc(s.coolest.temp)}°</small></b></div>`);
      if ((s.outside || []).length) rows.push(`<div class="r"><ha-icon icon="mdi:tree-outline"></ha-icon><b class="wrap">Outside<small>${s.outside.map((o) => `${esc(o.room)} ${esc(o.temp)}°`).join(" · ")}</small></b></div>`);
      paint(el, this._h("AROUND THE HOUSE", s.open.length ? `${s.open.length} OPEN` : "NONE REPORTED OPEN") + rows.join(""));
    }

    _drawKnow() {
      const el = this._$("mknow");
      if (!el) return;
      const k = this._inner && this._inner.knows;
      el.hidden = !k;
      if (!k) { paint(el, ""); return; }
      paint(el, this._h("WHAT I KNOW", `${k.length}`)
        + (k.map((x) => `<div class="r${x.warn ? " warn" : ""}"><ha-icon icon="${esc(x.icon)}"></ha-icon><b class="wrap">${esc(x.text)}${x.why ? `<small>${esc(x.why)}</small>` : ""}</b></div>`).join("")
          || '<div class="e">NOTHING LEARNED YET · GIVE IT A FEW DAYS</div>'));
    }

    // the heating's last day: temperature against the setting, with the times it was heating shaded
    _loadHeatGraph() {
      const h = this._heat;
      if (!h || !h.zones.length) return;
      this._hgAt = Date.now();
      const ids = h.zones.slice(0, 3).map((z) => z.entity_id);
      this._hass.callWS({ type: "history/history_during_period", start_time: new Date(Date.now() - 864e5).toISOString(), entity_ids: ids, minimal_response: false, no_attributes: false, significant_changes_only: false })
        .then((r) => { this._hg = r; const g = this._$("hgraph"); if (g) g.innerHTML = this._heatGraph(); }, () => { this._hg = {}; });
    }

    _heatGraph() {
      const h = this._heat, hist = this._hg;
      if (!hist) return '<div class="hg"><div class="hgl" style="left:10px;top:8px">LOADING…</div></div>';
      const end = Date.now(), start = end - 864e5, W = 1440, H = 100;
      const out = [];
      for (const z of h.zones.slice(0, 3)) {
        const rows = hist[z.entity_id] || [];
        if (!rows.length) continue;
        const pts = [], set = [], heat = [];
        let last = null;
        rows.forEach((row, i) => {
          const t = Math.max(start, (row.lu || row.lc || 0) * 1000), a = row.a || last || {};
          last = a;
          const nextT = i + 1 < rows.length ? Math.max(start, (rows[i + 1].lu || rows[i + 1].lc || 0) * 1000) : end;
          if (a.current_temperature != null) pts.push([t, +a.current_temperature]);
          set.push([t, row.s === "off" ? null : a.temperature != null ? +a.temperature : null, nextT]);
          if (a.hvac_action === "heating") heat.push([t, nextT]);
        });
        if (pts.length < 2) continue;
        pts.push([end, pts[pts.length - 1][1]]);
        const vals = [...pts.map((p) => p[1]), ...set.filter((x) => x[1] != null).map((x) => x[1])];
        const lo = Math.floor(Math.min(...vals) - 0.5), hi = Math.ceil(Math.max(...vals) + 0.5);
        const X = (t) => ((t - start) / 864e5 * W).toFixed(1), Y = (v) => (H - 6 - (v - lo) / Math.max(1, hi - lo) * (H - 18)).toFixed(1);
        const line = pts.map((p, i) => `${i ? "L" : "M"}${X(p[0])} ${Y(p[1])}`).join("");
        const steps = set.filter((x) => x[1] != null).map((x) => `M${X(x[0])} ${Y(x[1])}H${X(x[2])}`).join("");
        const shade = heat.map(([a, b]) => `<rect x="${X(a)}" y="0" width="${Math.max(1, X(b) - X(a))}" height="${H}"></rect>`).join("");
        const ticks = [6, 12, 18].map((hh) => { const d = new Date(end); d.setHours(hh, 0, 0, 0); if (d.getTime() > end) d.setDate(d.getDate() - 1); return `<div class="hgl tk" style="left:${((d.getTime() - start) / 864e5 * 100).toFixed(1)}%">${String(hh).padStart(2, "0")}:00</div>`; }).join("");
        out.push(`<div class="hg">${h.zones.length > 1 ? `<div class="hgl nm">${esc(z.name.toUpperCase())}</div>` : ""}<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><g class="heat">${shade}</g><path class="set" d="${steps}"></path><path class="now" d="${line}"></path></svg>`
          + `<div class="hgl" style="right:6px;top:4px">${hi}°</div><div class="hgl" style="right:6px;bottom:4px">${lo}°</div>${ticks}</div>`);
      }
      return out.join("") ? out.join("") + `<div class="hgk"><span class="k now"></span>TEMPERATURE <span class="k set"></span>SET TO <span class="k heat"></span>HEATING</div>` : '<div class="hint">NO HISTORY FOR THE LAST DAY YET</div>';
    }

    // ---------- heating (House tab) ----------
    _loadHeat() {
      this._heatAt = Date.now();
      return this._hass.callWS({ type: "sentient/heating" }).then((r) => { this._heat = r; this._drawHeat(); }, () => { this._heat = null; this._drawHeat(); });
    }

    _drawHeat() {
      const el = this._$("heat");
      if (!el || this._heatEdit) return;
      const h = this._heat;
      if (!h) { paint(el, this._h("HEATING", "") + '<div class="e">LOADING THE HEATING…</div>'); return; }
      const D = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
      const daysTxt = (d) => (d.length === 7 ? "EVERY DAY" : d.join() === D.slice(0, 5).join() ? "WEEKDAYS" : d.join() === "sat,sun" ? "WEEKENDS" : d.map((x) => x.toUpperCase()).join(" "));
      const zname = (id) => ((h.zones.find((z) => z.entity_id === id) || {}).name || id);
      const zone = (z) => {
        const live = this._hass.states[z.entity_id], mode = live ? live.state : z.state;
        const tag = ["unavailable", "unknown"].includes(mode) ? "OFFLINE" : mode === "off" ? "OFF" : z.action === "heating" ? "HEATING" : "IDLE";
        const sch = z.scheduled && z.scheduled.on ? `SCHEDULED ${z.scheduled.temp}° TILL ${z.scheduled.until}` : "";
        const nums = [z.now != null ? `${z.now}° NOW` : "", z.target != null && mode !== "off" ? `TARGET ${z.target}°` : "", sch].filter(Boolean).join(" · ");
        return `<div class="r${tag === "HEATING" ? " on" : tag === "OFFLINE" ? " bad" : tag === "OFF" ? " dim" : ""}"><ha-icon icon="${esc(tag === "HEATING" ? "mdi:radiator" : tag === "OFF" ? "mdi:radiator-off" : "mdi:radiator-disabled")}"></ha-icon><b>${esc(z.name)}</b><u>${esc(nums)}${nums ? " · " : ""}${tag}</u></div>`;
      };
      let html = this._h("HEATING", h.zones.length ? `${h.zones.length} HEATER${h.zones.length > 1 ? "S" : ""}${h.warming_now.length ? " · WARMING " + esc(h.warming_now.join(", ").toUpperCase()) : ""}` : "NO THERMOSTATS CHOSEN")
        + (h.zones.map(zone).join("") || '<div class="e">CHOOSE YOUR THERMOSTATS UNDER ZONE SETTINGS</div>');
      if (h.graph && h.zones.length) {
        html += `<div class="sub">LAST 24 HOURS</div><div id="hgraph">${this._heatGraph()}</div>`;
        if (!this._hgAt || Date.now() - this._hgAt > 600000) this._loadHeatGraph();
      }
      if (h.schedule_on) {
        const nx = h.next ? `NEXT: ${new Date(h.next.time).toLocaleString(LOCALE, { weekday: "short", hour: "2-digit", minute: "2-digit" }).toUpperCase()} ${h.next.what === "on" ? "ON TO " + h.next.temp + "°" : "NIGHT " + (h.next.night != null ? h.next.night + "°" : "TEMPERATURE")}` : "";
        html += `<div class="sub">SCHEDULE${nx ? " · " + esc(nx) : ""}</div>`;
        if ((h.programmes || []).length && (!h.ticking || Date.now() - new Date(h.ticking) > 180000)) html += `<div class="r bad"><ha-icon icon="mdi:clock-alert-outline"></ha-icon><b class="wrap">The schedule's minute check isn't running<small>Nothing will switch until Home Assistant is restarted — if this stays after a restart, please report it</small></b></div>`;
        html += (h.programmes || []).map((p) => `<div class="prog${p.enabled ? "" : " dim"}"><div class="ph"><b>${esc(p.name)}</b><u>${esc(daysTxt(p.days))} · ${esc(p.heaters.map(zname).join(", "))}</u>`
          + (h.admin ? `<button class="btn sm ghost" data-act="progonoff" data-id="${esc(p.id)}">${p.enabled ? "ON" : "OFF"}</button><button class="btn sm ghost" data-act="progedit" data-id="${esc(p.id)}">EDIT</button><button class="btn sm ghost" data-act="progdel" data-id="${esc(p.id)}" title="Delete">✕</button>` : "")
          + `</div><div class="pbar">${this._progBar(p.periods)}</div><div class="pchips">${p.periods.map((x) => `<span>${esc(x.on)}–${esc(x.off)} · ${esc(x.temp)}°</span>`).join("")}</div>${this._progRan((h.ran || {})[p.id])}
          ${h.conflicts?.[p.id] ? `<div class="pran bad">${esc(h.conflicts[p.id])}. The latest start time takes priority. Equal start times use the first saved period.</div>` : ""}</div>`).join("")
          || ((h.suggested || []).length ? "" : '<div class="e">NO HEATING SCHEDULE YET</div>');
        if (!(h.programmes || []).length && (h.suggested || []).length) {
          html += `<div class="hint">A STARTING POINT FROM WHAT I'VE LEARNED (WHEN YOU'RE USUALLY UP AND HOW FAST THE HOUSE WARMS) — NOTHING IS SAVED UNTIL YOU SAY SO</div>`
            + h.suggested.map((p, i) => `<div class="prog sug"><div class="ph"><b>${esc(p.name)}</b><u>${esc(daysTxt(p.days))}</u>${h.admin ? `<button class="btn sm" data-act="progsug" data-id="${i}">USE THIS</button><button class="btn sm ghost" data-act="progsugedit" data-id="${i}">CHANGE IT</button>` : ""}</div><div class="pbar">${this._progBar(p.periods)}</div><div class="pchips">${p.periods.map((x) => `<span>${esc(x.on)}–${esc(x.off)} · ${esc(x.temp)}°</span>`).join("")}</div></div>`).join("");
        }
        if ((h.schedules || []).length) html += `<div class="hint">${h.schedules.length} OLDER SINGLE HEATING TIME${h.schedules.length > 1 ? "S" : ""} STILL RUN · ` + h.schedules.map((x) => `${esc(x.time)} ${esc(x.what)} <a class="lnk" data-act="heatdel" data-id="${esc(x.id)}">REMOVE</a>`).join(" · ") + "</div>";
        if (h.admin && h.zones.length) html += `<div class="row"><button class="btn sm" data-act="prognew">+ NEW SCHEDULE</button></div>`;
      } else {
        const status = h.scenario_mode ? "Voice heating scenarios active; timed heating paused." : "HEATING SCHEDULE IS OFF";
        const link = h.scenario_mode ? "SETTINGS" : "TURN IT ON IN SETTINGS";
        html += `<div class="hint">${status}${h.scenario_mode && !h.admin ? "" : ` · <a class="lnk" data-act="goto" data-id="heating">${link}</a>`}</div>`;
      }
      const up = [h.usually_up && h.usually_up.weekdays && `UP ${h.usually_up.weekdays} WEEKDAYS`, h.warm_by && h.warm_by.weekdays && `WARM BY ${h.warm_by.weekdays}`].filter(Boolean).join(" · ");
      if (up) html += `<div class="hint">${esc(up)}</div>`;
      if (h.admin) {
        const energy = this._heatEnergy;
        const observed = energy?.status === "measured"
          ? `OBSERVED ${esc(energy.observed_change_kwh_per_day)} KWH/DAY (${esc(energy.matched_days)} MATCHED DAYS) · NOT PROOF OF SAVINGS`
          : energy ? `ENERGY COMPARISON: ${esc(String(energy.status || "UNKNOWN").replaceAll("_", " ").toUpperCase())}` : "";
        const guest = this._innerScope().guest;
        html += `<div class="row"><button class="btn sm ghost" data-act="heatzones">ZONE SETTINGS</button>${h.energy_comparison && !guest && !h.task_inbox ? '<button class="btn sm ghost" data-act="heatenergy">COMPARE RECORDED KWH</button>' : ""}</div><div id="heatzones"></div>`
          + (!guest && !h.task_inbox && observed ? `<div class="hint">${observed}<small>Recorded before/after energy use; weather, occupancy and price can change independently.</small></div>` : "")
          + (h.task_inbox && !guest ? '<div id="taskinbox"></div>' : "");
      }
      paint(el, html);
      if (this._heatZonesOpen) this._openHeatZones(true);
      this._drawTaskInbox();
      if (this._taskScope()) this._loadTaskInbox();
    }

    _taskScope() {
      const { guest, key } = this._innerScope();
      return this.isConnected && this._view === "house" && this._hass.user?.is_admin && !guest && this._heat?.task_inbox ? key : null;
    }

    _loadTaskInbox(operation = "list", id, room, fields = {}) {
      const scope = this._taskScope();
      if (!scope) return;
      if (scope !== this._taskKey) {
        this._taskKey = scope;
        this._taskRows = [];
        this._taskAt = 0;
        this._taskError = false;
        this._taskPrerequisite = null;
      }
      if (operation === "list" && (this._taskRequest || Date.now() - this._taskAt < 1000)) return;
      const request = this._taskRequest = {};
      const current = () => request === this._taskRequest && this._taskScope() === scope;
      this._hass.callWS({ type: "sentient/tasks/inbox", operation, ...(id ? { receipt_id: id } : {}), ...(room ? { room } : {}), ...fields }).then(
        (data) => {
          if (!current()) return;
          this._taskRows = data.receipts || [];
          this._taskPrerequisite = data.prerequisite || null;
          this._taskMorning = data.morning_investigation === true;
          this._taskBackground = data.background_investigations === true;
          this._taskError = false;
        },
        () => {
          if (!current()) return;
          this._taskRows = [];
          this._taskError = true;
        },
      ).finally(() => {
        if (request !== this._taskRequest) return;
        this._taskRequest = null;
        if (this._taskScope() !== scope) return;
        this._taskAt = Date.now();
        this._drawTaskInbox();
        clearTimeout(this._taskPoll);
        if (this._taskRows.some((row) => row.status === "pending")) {
          const quick = this._taskRows.some((row) => row.status === "pending" && !["morning", "investigation"].includes(row.kind));
          this._taskPoll = setTimeout(() => this._loadTaskInbox(), quick ? 1100 : 60000);
        }
      });
    }

    _drawTaskInbox() {
      const el = this._$("taskinbox");
      if (!el) return;
      const scope = this._taskScope();
      if (!scope) { el.replaceChildren(); return; }
      const rows = this._taskKey === scope ? this._taskRows : [];
      const pending = rows.some((row) => row.status === "pending");
      const states = { pending: "Pending", finished: "Finished", failed: "Failed", cancelled: "Cancelled", incomplete: "Incomplete", expired: "Expired" };
      const details = {
        not_configured: "Choose a cumulative heating kWh sensor and a comparison date.",
        meter_unreadable: "No usable kWh history for the selected meter.",
        short_retention: "Recorder keeps too few raw-history days for this comparison.",
        window_in_progress: "The comparison window is still in progress.",
        insufficient_history: "Too few comparable days in Recorder.",
        unavailable: "Couldn't read enough valid Recorder data.",
        interrupted: "The check was interrupted. Start it again if you still need it.",
      };
      const loaded = this._taskKey === scope && this._taskAt;
      const prerequisite = loaded && this._taskPrerequisite;
      const disabled = !loaded || pending || prerequisite || this._taskError;
      el.innerHTML = `<div class="row"><b>${esc(T("Task inbox"))}</b><button class="btn sm ghost" data-act="taskstart"${disabled ? " disabled" : ""}>${esc(T("Compare recorded kWh"))}</button></div>`
        + `<div class="hint" data-no-i18n>${esc(T("The comparison needs five day pairs 14 days apart in Recorder's raw history."))} ${prerequisite ? `<small>${esc(T(details[prerequisite]))}</small>` : ""}</div>`
        + (loaded && this._taskMorning ? `<div class="row"><input id="taskroom" class="tin" type="text" maxlength="64" aria-label="${esc(T("Room"))}" placeholder="${esc(T("Room"))}"><button class="btn sm ghost" data-act="taskinvestigate"${pending ? " disabled" : ""}>${esc(T("Investigate morning heating"))}</button></div>` : "")
        + (loaded && this._taskBackground ? `<div class="row">
          <label>${esc(T("Device name"))} <input id="taskdevice" class="tin" type="text" maxlength="64"></label>
          <label>${esc(T("Hours"))} <input id="taskhours" type="number" min="1" max="12" value="1"></label>
          <button class="btn sm ghost" data-act="taskbackground" data-id="availability">${esc(T("Check device availability"))}</button>
          <button class="btn sm ghost" data-act="taskbackground" data-id="availability_history">${esc(T("Investigate past device availability"))}</button>
          <button class="btn sm ghost" data-act="taskbackground" data-id="electricity">${esc(T("Check unusual electricity use"))}</button>
        </div>` : "")
        + `<div role="status" data-no-i18n>${(this._taskKey === scope && this._taskError) ? `<div class="hint">${esc(T("Couldn't open or update the task inbox."))}</div>` : ""}
          ${rows.map((row) => {
            const investigation = row.kind === "investigation";
            const question = row.question === "availability_history" ? `${T("Investigate past device availability")} · ${row.subject}` : row.question === "availability" ? `${T("Device availability")} · ${row.subject}` : T("Unusual electricity use");
            const resume = investigation && row.status === "cancelled" && Date.parse(row.deadline) > Date.now();
            const progress = row.checkpoint ? T("Checkpoint saved") : T("Waiting for evidence");
            const interval = row.window_start && row.window_end
              ? day(row.window_start) + " " + hm(row.window_start) + " → " + day(row.window_end) + " " + hm(row.window_end)
              : "";
            const detail = investigation && row.status === "pending"
              ? `${progress} · ${sentence(T("Due: {a}"), row.due ? day(row.due) + " " + hm(row.due) : "")}`
              : investigation && row.summary ? row.summary
              : row.kind === "morning" && row.status === "pending"
              ? sentence(T("Due: {a}"), row.due ? day(row.due) + " " + hm(row.due) : "")
              : row.kind === "morning" && row.status === "finished" ? row.summary
              : row.status === "finished"
              ? sentence(T("{a} kWh/day change across {b} matched days."), row.observed_change_kwh_per_day, row.matched_days)
              : details[row.reason] ? T(details[row.reason]) : "";
            const timing = row.ended_at || row.requested_at;
            return `<div class="r" data-task-receipt="${esc(row.id)}"><b class="wrap">${investigation ? esc(question) + " · " : ""}${esc(T(states[row.status]))} · ${esc(timing ? day(timing) + " " + hm(timing) : "")}${interval ? `<small>${esc(interval)}</small>` : ""}${detail ? `<small>${esc(detail)}</small>` : ""}</b>
              ${row.timeline_context_available ? `<button class="btn sm ghost" data-act="taskcontext" data-id="${esc(row.id)}">${esc(T("REVIEW TIMELINE"))}</button>` : ""}
              ${resume ? `<button class="btn sm ghost" data-act="taskresume" data-id="${esc(row.id)}">${esc(T("Resume"))}</button>` : ""}
              <button class="btn sm ghost" data-act="${row.status === "pending" ? "taskcancel" : "taskdismiss"}" data-id="${esc(row.id)}">${esc(T(row.status === "pending" ? "Cancel" : "Dismiss"))}</button></div>`;
          }).join("") || `<div class="hint">${esc(T("No task receipts yet."))}</div>`}
        </div>`
        + (rows.some((row) => row.status === "finished" && !row.kind) ? `<small class="hint" data-no-i18n>${esc(T("The comparison measures a change in use. It cannot prove savings."))}</small>` : "");
    }

    // what a programme did the last time it acted
    _progRan(r) {
      if (!r) return '<div class="pran">HASN\'T SWITCHED ANYTHING SINCE HOME ASSISTANT STARTED</div>';
      const t = new Date(r.time), today = t.toDateString() === new Date().toDateString();
      const when = (today ? "" : t.toLocaleDateString(LOCALE, { weekday: "short" }).toUpperCase() + " ") + t.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
      return `<div class="pran${r.ok === false ? " bad" : ""}">LAST: ${esc(when)} · ${r.ok === false ? "✕ " : r.ok ? "✓ " : ""}${esc(String(r.why || "").toUpperCase())}</div>`;
    }

    // a 24-hour bar with the on periods filled in
    _progBar(periods) {
      const m = (t) => { const [a, b] = t.split(":"); return +a * 60 + +b; };
      const segs = [];
      for (const p of periods) {
        const on = m(p.on), off = m(p.off);
        if (on < off) segs.push([on, off]); else { segs.push([on, 1440]); segs.push([0, off]); }
      }
      return segs.map(([a, b]) => `<i style="left:${(a / 14.4).toFixed(2)}%;width:${((b - a) / 14.4).toFixed(2)}%"></i>`).join("")
        + [6, 12, 18].map((hh) => `<s style="left:${(hh / 24 * 100).toFixed(2)}%">${hh}</s>`).join("");
    }

    _editProg(p) {
      const el = this._$("heat"), h = this._heat;
      if (!el || !h) return;
      this._heatEdit = true;
      const D = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
      const cur = p || { name: "", heaters: h.zones.map((z) => z.entity_id), days: D.slice(0, 5), periods: [{ on: "06:00", off: "09:00", temp: h.min > 30 ? 70 : 21 }], enabled: true };  // 21 °C is about 70 °F; min is 41 on a Fahrenheit house
      this._progDraft = JSON.parse(JSON.stringify(cur));
      const row = (x, i) => `<div class="pper"><input type="time" data-pi="${i}" data-pk="on" value="${esc(x.on)}"><span>TO</span><input type="time" data-pi="${i}" data-pk="off" value="${esc(x.off)}"><input type="number" data-pi="${i}" data-pk="temp" min="${h.min}" max="${h.max}" step="0.5" value="${esc(x.temp)}"><span>°</span><button class="btn sm ghost" data-act="progrmper" data-id="${i}" title="Remove">✕</button></div>`;
      const draw = () => {
        const d = this._progDraft;
        el.innerHTML = this._h(p && p.id ? "EDIT SCHEDULE" : "NEW SCHEDULE", "")
          + `<form class="hform" id="progform" onsubmit="return false"><input type="text" id="pname" placeholder="Name, e.g. Weekdays" value="${esc(d.name)}" style="flex:1 1 100%">`
          + `<div class="sub" style="flex-basis:100%">HEATERS</div><div class="dchips">${h.zones.map((z) => `<label><input type="checkbox" data-heater="${esc(z.entity_id)}"${d.heaters.includes(z.entity_id) ? " checked" : ""}><span>${esc(z.name.toUpperCase())}</span></label>`).join("")}</div>`
          + `<div class="sub" style="flex-basis:100%">DAYS · <a class="lnk" data-act="progdays" data-id="wk">WEEKDAYS</a> · <a class="lnk" data-act="progdays" data-id="we">WEEKENDS</a> · <a class="lnk" data-act="progdays" data-id="all">EVERY DAY</a></div><div class="dchips">${D.map((x) => `<label><input type="checkbox" data-day="${x}"${d.days.includes(x) ? " checked" : ""}><span>${x.toUpperCase()}</span></label>`).join("")}</div>`
          + `<div class="sub" style="flex-basis:100%">HEATING PERIODS · BETWEEN THEM IT HOLDS THE NIGHT TEMPERATURE</div>${d.periods.map(row).join("")}`
          + `<div class="pbar" style="flex-basis:100%">${this._progBar(d.periods.filter((x) => x.on && x.off && x.on !== x.off))}</div>`
          + `<div class="row" style="flex-basis:100%"><button class="btn sm ghost" data-act="progaddper">+ ADD ON/OFF TIME</button><span style="flex:1"></span><span id="progmsg" class="hint"></span><button class="btn sm ghost" data-act="progcancel">CANCEL</button><button class="btn sm" data-act="progsave" data-id="${esc(p ? p.id : "")}">SAVE</button></div></form>`;
        const form = this._$("progform");
        form.addEventListener("input", (e) => {
          const t = e.target, dd = this._progDraft;
          if (t.id === "pname") dd.name = t.value;
          else if (t.dataset.pi != null) { dd.periods[+t.dataset.pi][t.dataset.pk] = t.dataset.pk === "temp" ? Number(t.value) : t.value; const bar = form.querySelector(".pbar"); if (bar) bar.innerHTML = this._progBar(dd.periods.filter((x) => x.on && x.off && x.on !== x.off)); }
        });
        form.addEventListener("change", (e) => {
          const t = e.target, dd = this._progDraft;
          if (t.dataset.heater) dd.heaters = t.checked ? [...new Set([...dd.heaters, t.dataset.heater])] : dd.heaters.filter((x) => x !== t.dataset.heater);
          if (t.dataset.day) dd.days = D.filter((x) => (x === t.dataset.day ? t.checked : dd.days.includes(x)));
        });
      };
      this._progRedraw = draw;
      draw();
    }

    async _saveProg(id) {
      const msg = this._$("progmsg");
      try {
        const body = { type: "sentient/heating/programme/save", programme: this._progDraft };
        if (id) body.programme_id = id;
        await this._hass.callWS(body);
        this._heatEdit = false; this._heatAt = 0; await this._loadHeat();
      } catch (e) { if (msg) msg.textContent = (e.message || String(e)).toUpperCase(); }
    }

    async _openHeatZones(keep) {
      const wrap = this._$("heatzones");
      if (!wrap) return;
      if (!keep && this._heatZonesOpen) { this._heatZonesOpen = false; this._heatEdit = false; wrap.innerHTML = ""; return; }
      this._heatZonesOpen = true; this._heatEdit = true;
      try { if (!this._settings) this._settings = await this._hass.callWS({ type: "sentient/settings", language: this._hass.language }); }
      catch (e) { wrap.innerHTML = `<div class="e">${esc(e.message || e)}</div>`; return; }
      const g = this._settings.groups.find((x) => x.id === "heating_zones");
      if (!g || !(await loadForm())) { wrap.innerHTML = '<div class="e">THE FORM COULDN\'T LOAD</div>'; return; }
      const S = this._settings;
      this._heatDraft = { ...S.data };
      const form = document.createElement("ha-form");
      form.hass = this._hass; form.schema = g.schema; form.data = this._heatDraft;
      form.computeLabel = (sc) => S.labels[sc.name] || sc.name;
      form.computeHelper = (sc) => this._settingsHelper(sc);
      form.localizeValue = (key) => S.selector[key] || key.split(".").pop();
      form.addEventListener("value-changed", (ev) => { this._heatDraft = { ...ev.detail.value }; form.data = this._heatDraft; });
      wrap.innerHTML = '<div class="bar"><span id="heatzmsg"></span><button class="btn sm" data-act="heatzsave">SAVE ZONE SETTINGS</button></div>';
      wrap.insertBefore(form, wrap.firstChild);
    }

    async _saveHeatZones() {
      const g = this._settings.groups.find((x) => x.id === "heating_zones");
      const data = {};
      for (const n of g.schema.map((x) => x.name)) data[n] = this._heatDraft[n] === undefined || this._heatDraft[n] === null ? "" : this._heatDraft[n];
      const msg = this._$("heatzmsg");
      try {
        const res = await this._hass.callWS({
          type: "sentient/settings/save", group: "heating_zones", data, temperature_unit: this._settings.temperature_unit,
        });
        this._applySettingsSave(res);
        if (msg) msg.textContent = "SAVED ✓";
        this._heatEdit = false; this._heatAt = 0; await this._loadHeat();
      } catch (e) { if (msg) msg.textContent = (e.message || String(e)).toUpperCase(); }
    }

    // ---------- security: live view that follows motion, linked events, snapshots ----------
    _loadVoiceDetail() {
      this._hass.callWS({ type: "sentient/voice_id/details" }).then((r) => {
        const el = this._$("viddetail");
        if (!el || !r.available) return;
        const d = r.detail;
        let html = "";
        if (!d) html = "Couldn't ask Sentient Voice Recognition for its status.";
        else {
          html += (d.engine ? "Voice engine: answering" : "<b>Voice engine: not answering</b>") + " · match level " + esc(String(d.threshold)) + "<br>";
          html += d.profiles.length ? d.profiles.map((p) => esc(p.name) + (p.nearest ? " · closest other voice " + esc(p.nearest) + " (" + esc(String(p.nearest_score)) + ")" + (p.nearest_score >= 0.8 ? " — very alike, may be confused" : "") : "")).join("<br>") : "No voices saved yet.";
        }
        if (r.advice) html += `<br><br>${esc(r.advice.text)}<br><button class="btn sm" data-act="vidthreshold" data-id="${esc(String(r.advice.value))}">LOWER THE MATCH LEVEL TO ${esc(String(r.advice.value))}</button>`;
        el.innerHTML = html;
      }, () => {});
    }

    _camOf(e) {  // a Frigate event's camera ("gate") or an evidence source ("camera.gate") → a camera entity
      const id = String(e.camera ? "camera." + e.camera : e.source || "");
      return id.startsWith("camera.") && this._hass.states[id] ? id : null;
    }

    _clearLive() {
      clearTimeout(this._liveTimer);
      const live = this.shadowRoot && this._$("live");
      if (live) {
        live.querySelector(".lvc img")?.removeAttribute("src");
        live.replaceChildren();
      }
      this._liveCamKey = null;
      this._liveKey = null;
      this._liveCard = null;
    }

    _drawLive(mind) {
      if ((this._layoutData?.security || []).some((row) => row.id === "live" && row.visible === false)) {
        if (this._liveCamKey) this._clearLive();
        return;  // do not create/refresh a hidden live player
      }
      const el = this._$("live");
      if (!el) return;
      const cams = ((this._cams || {}).cameras || []).map((c) => c.entity_id);
      const events = (mind.security_events || []).filter((e) => !e.parked && cams.includes(this._camOf(e)));
      const latest = events.find((e) => this._camOf(e));
      const active = events.filter((e) => e.end == null && this._camOf(e));
      if (this._liveFollow !== false && latest) this._liveCam = this._camOf(latest);
      if (!cams.includes(this._liveCam)) this._liveCam = cams[0];
      const cam = this._liveCam, st = cam && this._hass.states[cam];
      if (!st) { this._clearLive(); el.innerHTML = this._h("LIVE", "") + '<div class="e">NO CAMERAS FOUND</div>'; return; }
      const here = active.filter((e) => this._camOf(e) === cam).map((e) => e.label.toUpperCase());
      const pic = String(st.attributes.entity_picture || "");
      const stream = pic.replace("/api/camera_proxy/", "/api/camera_proxy_stream/");
      const key = cam + "|" + stream;
      const head = this._h("LIVE · " + esc(String(st.attributes.friendly_name || cam).toUpperCase()), this._liveFollow === false ? "PINNED" : "FOLLOWING MOTION");
      const chips = `<div class="tchips">${cams.map((c) => `<a class="tchip${c === cam ? " on" : ""}" data-act="livecam" data-id="${esc(c)}">${esc(String((this._hass.states[c] || {}).attributes?.friendly_name || c).toUpperCase())}</a>`).join("")}<a class="tchip${this._liveFollow === false ? "" : " on"}" data-act="livefollow">FOLLOW MOTION</a>${((st.attributes.supported_features || 0) & 2) === 2 ? `<a class="tchip${(() => { try { return JSON.parse(localStorage.getItem("sentient-live-smooth") || "[]").includes(cam) || JSON.parse(localStorage.getItem("sentient-live-auto") || "[]").includes(cam) || (this._hass.entities?.[cam]?.platform === "nest" && !JSON.parse(localStorage.getItem("sentient-live-picture") || "[]").includes(cam)); } catch (e) { return false; } })() ? " on" : ""}" data-act="livesmooth" data-id="${esc(cam)}" title="Home Assistant's own video player: smoother, but some cameras show black">SMOOTH VIDEO</a>` : ""}</div>`;
      const badge = here.length ? `<span class="lbadge">● ${esc([...new Set(here)].join(" · "))} NOW</span>` : (latest ? `<span class="lbadge dim">LAST: ${esc(latest.label.toUpperCase())} · ${esc(new Date(latest.start * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }))}</span>` : "");
      // Nest WebRTC cameras can return a successful placeholder image from the picture proxy.
      // Prefer Home Assistant's native player for Nest immediately, without relying on an image error.
      // Other cameras retain the existing picture-first fallback; users can override either mode.
      let smooth = false;
      try {
        smooth = JSON.parse(localStorage.getItem("sentient-live-smooth") || "[]").includes(cam)
          || JSON.parse(localStorage.getItem("sentient-live-auto") || "[]").includes(cam)
          || (this._hass.entities?.[cam]?.platform === "nest"
            && !JSON.parse(localStorage.getItem("sentient-live-picture") || "[]").includes(cam));
      } catch (e) { /* storage off */ }
      const canSmooth = ((st.attributes.supported_features || 0) & 2) === 2;
      const mode = cam + "|" + (smooth && canSmooth ? "smooth" : "picture");
      if (this._liveCamKey !== mode || !el.querySelector(".lv")) {
        this._clearLive();
        this._liveCamKey = mode;
        this._liveKey = key;
        this._liveCard = null;
        el.innerHTML = head + `<div class="lv"><div class="lvc"></div><div class="lvo">${badge}</div></div>` + chips;
        const holder = el.querySelector(".lvc");
        const picture = () => {
          holder.innerHTML = `<img alt="" src="${esc(stream)}">`;
          if (!canSmooth || !window.loadCardHelpers) return;
          const img = holder.querySelector("img");
          // no first picture (error, or nothing for 8 s): try Home Assistant's player once and remember it for this camera
          const giveUp = () => {
            clearTimeout(this._liveTimer);
            if (this._liveCamKey !== mode || !holder.isConnected) return;
            try {
              const auto = JSON.parse(localStorage.getItem("sentient-live-auto") || "[]");
              if (!auto.includes(cam)) localStorage.setItem("sentient-live-auto", JSON.stringify([...auto, cam]));
            } catch (e) { return; /* storage off: stays on the picture feed */ }
            this._render();
          };
          img.addEventListener("load", () => clearTimeout(this._liveTimer));
          img.addEventListener("error", giveUp);
          this._liveTimer = setTimeout(giveUp, 8000);
        };
        if (smooth && canSmooth && window.loadCardHelpers) {
          // Native stream cards can fail to initialise (or reject their helper
          // promise) without ever raising an <img> error. Keep a usable
          // picture fallback rather than a permanently empty Nest player.
          let resolved = false;
          const nativeFallback = () => {
            if (resolved || this._liveCamKey !== mode || !holder.isConnected) return;
            resolved = true;
            picture();
          };
          // A player that loads but never shows a frame (no error raised either) also falls back: after 12 s
          // the card is looked inside for a video that is playing or a picture that loaded.
          const showing = (root, depth = 0) => {
            if (!root || depth > 8) return false;
            for (const v of root.querySelectorAll ? root.querySelectorAll("video") : []) if (v.readyState >= 2) return true;
            for (const i of root.querySelectorAll ? root.querySelectorAll("img") : []) if (i.complete && i.naturalWidth > 0) return true;
            for (const n of root.querySelectorAll ? root.querySelectorAll("*") : []) if (n.shadowRoot && showing(n.shadowRoot, depth + 1)) return true;
            return false;
          };
          this._liveTimer = setTimeout(nativeFallback, 12000);
          Promise.resolve().then(() => window.loadCardHelpers()).then((helpers) => {
            if (resolved || this._liveCamKey !== mode || !holder.isConnected) return;
            let card;
            try {
              card = helpers.createCardElement({ type: "picture-entity", entity: cam, camera_view: "live", show_name: false, show_state: false });
            } catch (e) { card = null; }
            if (!card || /error/i.test(card.localName || "")) { clearTimeout(this._liveTimer); nativeFallback(); return; }
            card.hass = this._hass;
            this._liveCard = card;
            holder.innerHTML = "";
            holder.appendChild(card);
            clearTimeout(this._liveTimer);
            this._liveTimer = setTimeout(() => {
              if (resolved || this._liveCamKey !== mode || !holder.isConnected) return;
              if (showing(card) || showing(card.shadowRoot)) { resolved = true; return; }
              this._liveCard = null;
              nativeFallback();
            }, 12000);
          }, nativeFallback);
        } else picture();
      } else {
        if (this._liveCard) this._liveCard.hass = this._hass;
        const img = el.querySelector(".lvc img");
        if (img && this._liveKey !== key) { this._liveKey = key; img.src = stream; }
        el.querySelector(".h").outerHTML = head;
        el.querySelector(".lvo").innerHTML = badge;
        el.querySelector(".tchips").outerHTML = chips;
      }
    }

    async _loadFrigateHealth() {
      const request = (this._frigateHealthRequest || 0) + 1;
      this._frigateHealthRequest = request;
      this._frigateHealthAt = Date.now();
      let health;
      try {
        health = await this._hass.callWS({ type: "sentient/security/frigate_health" });
      } catch {
        health = { enabled: false };
      }
      if (request === this._frigateHealthRequest && this._view === "security") this._drawFrigateHealth(health);
    }

    _drawFrigateHealth(health) {
      const labels = this._$("frigatelabels");
      const scope = health.live_labels_enabled && this._hass?.user?.is_admin ? this._innerScope() : null;
      if (!scope || scope.guest) {
        this._clearFrigateLabels();
      } else if (labels) {
        if (this._labelScope && this._labelScope !== scope.key) this._clearFrigateLabels();
        this._labelScope = scope.key;
        labels.hidden = false;
        if (!labels.firstElementChild) labels.innerHTML = '<button class="btn sm ghost" data-act="frigatelabels">SHOW CURRENT FRIGATE LABELS</button><div class="frigatehealth" role="status"></div>';
      }
      const el = this._$("frigatehealth");
      if (!el) return;
      el.hidden = !health.enabled;
      if (el.hidden) { el.replaceChildren(); return; }
      const rows = health.cameras.map(camera => {
        const label = camera.processing === "zero_rate" ? "ZERO PROCESSING RATE" : camera.processing === "reporting"
          ? `${camera.process_fps.toFixed(1)} FPS PROCESSING` : "PROCESSING UNKNOWN";
        const last = camera.last_event_received ? hm(camera.last_event_received) : "none received this session";
        return `<div class="r${camera.processing === "reporting" ? "" : " warn"}"><ha-icon icon="mdi:cctv"></ha-icon><b>${esc(camera.name)}</b><u>${esc(label)}</u><small>HA ${esc(camera.ha_report)} · Last MQTT event ${esc(last)}</small></div>`;
      });
      const open = el.querySelector("details")?.open;
      const availability = (health.availability || "UNKNOWN").toUpperCase();
      const last = health.availability === "unknown" && health.last_reported_availability === "online" ? " (LAST REPORT ONLINE)" : "";
      el.innerHTML = `<details class="frigatehealth"${open ? " open" : ""}><summary>FRIGATE PIPELINE · ${esc(availability + last)} · ${health.stats_fresh ? "FRESH STATS" : "NO FRESH STATS"}</summary>
        ${rows.join("") || '<div class="e">NO CONFIGURED CAMERA TELEMETRY</div>'}
        <small>Processing and event receipts do not verify recordings. Quiet cameras may have no recent events.</small></details>`;
    }

    _clearFrigateLabels() {
      clearTimeout(this._labelTimer);
      this._labelRequest = null;
      this._labelScope = null;
      const el = this.shadowRoot?.getElementById("frigatelabels");
      if (el) { el.hidden = true; el.replaceChildren(); }
    }

    async _loadFrigateLabels() {
      const el = this._$("frigatelabels");
      const status = el?.querySelector("[role=status]");
      const scope = this._innerScope();
      if (!status || !this._hass.user?.is_admin || scope.guest || this._view !== "security") return;
      const request = this._labelRequest = {};
      const current = () => this.isConnected && request === this._labelRequest && this._view === "security"
        && this._innerScope().key === scope.key && status.isConnected;
      clearTimeout(this._labelTimer);
      status.replaceChildren();
      let result;
      try { result = await this._hass.callWS({ type: "sentient/security/frigate_labels" }); } catch { /* unavailable */ }
      if (!current()) return;
      if (!result?.enabled) {
        status.textContent = T("FRIGATE LABELS UNAVAILABLE");
      } else {
        const rows = result.cameras.flatMap(camera => camera.tracks.map(track => {
          const label = [track.kind, track.label, track.plate].filter(Boolean).join(" · ");
          return `<div class="r"><b class="wrap">${esc(camera.name)}</b><small>${esc(label)} · ${esc(hm(new Date(track.frame * 1000)))}</small></div>`;
        }));
        status.innerHTML = rows.join("") || '<div class="e">NO FRESH FRIGATE LABELS</div>';
      }
      this._labelTimer = setTimeout(() => { if (current()) status.replaceChildren(); }, 15000);
    }

    _securityMedia(mind) {
      // Availability flags describe what Frigate reported; only the exact
      // media paths returned by the current backend authorise a preview.
      const rows = new Map();
      for (const event of mind.security_events || []) {
        if (typeof event.id !== "string" || typeof event.camera !== "string" || !Number.isFinite(event.start)) continue;
        const base = "/api/frigate/notifications/" + encodeURIComponent(event.id) + "/";
        const path = (value) => typeof value === "string" && value.startsWith(base) ? value : null;
        const snapshot = path(event.snapshot), clip = path(event.clip);
        if (snapshot || clip) rows.set(event.id, { ...event, snapshot, clip,
          key: JSON.stringify([event.id, event.camera, event.start, snapshot, clip]) });
      }
      return rows;
    }

    _drawSecTimeline(mind) {
      const el = this._$("sectl");
      if (!el) return;
      const media = this._secMedia = this._securityMedia(mind);
      const selected = media.get(this._secSnap);
      if (!selected || selected.key !== this._secSnapKey) this._secSnap = this._secSnapKey = null;
      if (this._visualPlayback?.securityEventKey && ![...media.values()].some(row => row.key === this._visualPlayback.securityEventKey)) {
        this._clearVisualPlayback();  // only this Security drilldown's player
      }
      const hours = this._tlHours || 3, now = Date.now(), from = now - hours * 3600e3;
      const incidents = (mind.security_incidents || []).filter((i) => new Date(i.end || i.start).getTime() >= from);
      const lanes = new Map(), dots = [], links = [];
      const name = (src) => { const st = this._hass.states[src]; return String(st ? st.attributes.friendly_name || src : src).replace(/ (person )?occupancy$/i, "").toUpperCase(); };
      for (const inc of incidents) {
        let prev = null;
        const ev = [...inc.evidence].sort((a, b) => a.time.localeCompare(b.time));
        for (const e of ev) {
          const t = new Date(e.time).getTime();
          if (!Number.isFinite(t) || t < from || t > now) continue;
          if (!lanes.has(e.source)) lanes.set(e.source, lanes.size);
          const label = (e.text.match(/reported (\w+)/i) || [])[1] || "motion";
          const row = media.get(e.event_id);
          const sameCamera = row && e.source === "camera." + row.camera;
          // A reused event ID cannot turn an older incident into a new recording.
          const start = row?.start * 1000, end = (row?.end ?? row?.start) * 1000;
          const sameMoment = sameCamera && t >= start - 2000 && t <= end + 2000;
          const d = { t, lane: lanes.get(e.source), label: label.toLowerCase(), id: sameMoment ? row.id : null, inc: inc.id };
          dots.push(d);
          if (prev && prev.lane !== d.lane) links.push([prev, d]);
          prev = d;
        }
      }
      const rowH = 26, H = Math.max(1, lanes.size) * rowH + 22;
      const x = (t) => (((t - from) / (now - from)) * 98 + 1);  // percent across
      const y = (lane) => lane * rowH + 14;
      const col = { person: "#00fff7", car: "#ffbe55", bicycle: "#b48cff", motorcycle: "#ff8fa3", cat: "#8cff9e", dog: "#8cff9e", motion: "#7fa9b8" };
      let svg = `<svg viewBox="0 0 100 ${H}" preserveAspectRatio="none" class="tlsvg">`;
      for (const [, i] of lanes) svg += `<line x1="0" x2="100" y1="${y(i)}" y2="${y(i)}" class="tll" vector-effect="non-scaling-stroke"/>`;
      let ticks = "";
      for (let k = 1; k < hours; k++) { const tx = x(from + k * 3600e3); svg += `<line x1="${tx}" x2="${tx}" y1="0" y2="${H - 16}" class="tlg" vector-effect="non-scaling-stroke"/>`; ticks += `<span style="left:${tx}%">${new Date(from + k * 3600e3).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}</span>`; }
      for (const [a, b] of links) svg += `<line x1="${x(a.t)}" y1="${y(a.lane)}" x2="${x(b.t)}" y2="${y(b.lane)}" class="tlk" vector-effect="non-scaling-stroke"/>`;
      svg += "</svg>";
      const dotsHtml = dots.map((d) => `<a class="tld" style="left:${x(d.t)}%;top:${y(d.lane)}px;background:${col[d.label] || col.motion}"${d.id ? ` data-act="secsnap" data-id="${esc(d.id)}"` : ""} title="${esc(d.label)} · ${esc(new Date(d.t).toLocaleTimeString())}"></a>`).join("");
      svg += dotsHtml + `<div class="tlticks">${ticks}</div>`;
      const labels = [...lanes.keys()].map((src) => `<div style="top:${y(lanes.get(src)) - 7}px">${esc(name(src))}</div>`).join("");
      const legend = Object.entries({ person: "PERSON", car: "CAR", bicycle: "BIKE", motorcycle: "MOTORBIKE", cat: "ANIMAL" }).map(([k, v]) => `<span><i style="background:${col[k]}"></i>${v}</span>`).join("");
      paint(el, this._h("LINKED EVENTS", `${incidents.length} INCIDENT${incidents.length === 1 ? "" : "S"} · ${dots.length} SIGHTINGS`)
        + `<div class="tchips">${[1, 3, 6, 12].map((hh) => `<button type="button" class="tchip${hh === hours ? " on" : ""}" aria-pressed="${hh === hours}" data-act="sectlh" data-id="${hh}">${hh}H</button>`).join("")}</div>`
        + (dots.length ? `<div class="tlw"><div class="tlnames">${labels}</div><div class="tlplot" style="height:${H}px">${svg}</div></div><div class="tlleg">${legend}<span><b>—</b> SAME INCIDENT, ANOTHER CAMERA</span></div>`
          : '<div class="e">NO RECORDS RETAINED</div>')
        + (this._secSnap && selected ? `<div class="snapbig">${selected.snapshot ? `<img alt="" src="${esc(selected.snapshot)}">` : ""}
          <div class="snap-actions">${selected.clip ? `<button class="btn sm ghost" data-act="clip" data-id="${esc(selected.clip)}" data-sec-event="${esc(selected.key)}">PLAY CLIP</button>` : ""}
          <button type="button" class="btn sm ghost" data-act="secsnap" data-id="">Close</button></div></div>` : ""));
    }

    _drawSnaps(mind) {
      const el = this._$("snaps");
      if (!el) return;
      const evs = [...this._securityMedia(mind).values()].filter((e) => e.snapshot && !e.parked).slice(0, 8);
      el.hidden = !evs.length;
      if (!evs.length) { el.replaceChildren(); return; }
      paint(el, this._h("LATEST SNAPSHOTS", `${evs.length}`) + `<div class="sgrid">${evs.map((e) => `<a class="sg" data-act="secsnap" data-id="${esc(e.id)}"><img loading="lazy" alt="" src="${esc(e.snapshot)}"><span>${esc(e.camera.replace(/_/g, " ").toUpperCase())} · ${esc(e.label.toUpperCase())} · ${esc(new Date(e.start * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }))}</span></a>`).join("")}</div>`);
    }

    // ---------- the player: every clip and picture opens in it, with a button, Escape and Back to close it ----------
    _clipHost(title) {
      let host = this._$("clipv");
      if (!host) {
        host = document.createElement("div");
        Object.assign(host, { id: "clipv", className: "wiz sheet clipv" });
        host.setAttribute("role", "dialog");
        host.setAttribute("aria-modal", "true");
        host.innerHTML = `<div class="card clipcard"><div class="cliph"><b data-no-i18n></b><button class="btn" data-act="clipclose"><ha-icon icon="mdi:close"></ha-icon>${esc(T("Close"))}</button></div><div class="clipb" id="clipb"></div></div>`;
        const from = this.shadowRoot.activeElement;
        // Back on a phone closes the clip instead of leaving the page: opening it adds a step to go back to
        const back = () => { if (!history.state?.sentientClip) this._clearVisualPlayback(); };
        const key = (ev) => { if (ev.key === "Escape") { ev.stopImmediatePropagation(); this._closeClip(); } };
        host.addEventListener("click", (ev) => { if (ev.target === host) this._closeClip(); });
        window.addEventListener("popstate", back);
        window.addEventListener("keydown", key, true);
        history.pushState({ ...history.state, sentientClip: true }, "");
        host.gone = () => {
          window.removeEventListener("popstate", back);
          window.removeEventListener("keydown", key, true);
          host.remove();
          if (from?.isConnected) from.focus({ preventScroll: true });
        };
        this.shadowRoot.append(host);
        host.querySelector("button").focus({ preventScroll: true });
      }
      const heading = host.querySelector(".cliph b");
      heading.textContent = title || "";
      host.setAttribute("aria-label", title || T("Play clip"));
      return this._$("clipb");
    }

    _closeClip() {
      this._clearVisualPlayback(true);
    }

    _openClip(path, title, kind, visit) {
      this._stopReplay();
      const body = this._clipHost(title);
      if (kind === "picture") {
        const picture = new Image();
        picture.alt = "";
        picture.src = path;
        body.replaceChildren(picture);
      } else {
        body.replaceChildren();
        const clips = this._mindDetails?.security_visits?.find((v) => v.id === visit)?.clips;
        this._mountClips(clips?.length ? clips : [{ clip: path }]);
      }
    }

    _drawCameras() {
      const el = this._$("camc");
      if (!el) return;
      const scope = this._innerScope();
      const searched = this._visualPlayback?.searched;  // any other clip isn't this card's to close
      if (scope.guest || this._visualScope !== scope.key || this._view !== "security") {
        this._visualMatches = this._lastVisualSearch = null;
        if (searched) this._clearVisualPlayback();
        this._visualScope = scope.key;
      }
      const c = this._cams;
      if (!c || !(c.cameras || []).length) { el.hidden = true; if (searched) this._clearVisualPlayback(); return; }
      el.hidden = false;
      const busy = c.cameras.reduce((n, x) => n + (x.today || 0), 0);
      paint(el, this._h("CAMERAS", esc([c.cameras.length, sentence("{a} DETECTIONS TODAY", busy)].join(" · ")))
        + c.cameras.map((x) => {
          const live = this._hass.states[x.entity_id] || { state: x.state };
          const ok = !["unavailable", "unknown"].includes(live.state);
          return `<div class="r rtr${ok ? "" : " bad"}${this._liveCam === x.entity_id ? " on" : ""}" data-act="livecam" data-id="${esc(x.entity_id)}"><ha-icon icon="${esc(ok ? "mdi:cctv" : "mdi:video-off-outline")}"></ha-icon><b>${esc(x.name)}</b>`
            + `<u>${esc(ok ? stateLabel(this._hass, x.entity_id, live.state).toUpperCase() : "OFFLINE")}${x.today ? " · " + esc(sentence("{a} TODAY", x.today)) : ""}</u></div>`;
        }).join("")
        + (c.hidden ? `<div class="hint">${esc(sentence("{a} EXTRA VIEWS HIDDEN (SUB-STREAMS, SCREENSHOTS, MAPS)", c.hidden))}</div>` : "") + this._visualStates(c.visual_states) + this._visualSearch(c.visual_search));
    }

    _visualStates(data) {
      if (!data?.enabled || this._innerScope().guest) return "";
      const choices = { bins: ["out", "in"], gate: ["open", "closed"], enclosure: ["open", "closed"], object: ["present", "absent"] };
      const rows = (data.sources || []).map((row) => {
        const buttons = row.observation && !row.reviewed && this._hass.user?.is_admin ? (choices[row.kind] || []).map((actual) =>
          `<button class="btn sm ghost" data-act="visualreview" data-id="${esc(row.id)}" data-value="${actual}">${esc(T(actual))}</button>`).join("") : "";
        const counts = Object.entries(row.reviews || {}).filter(([,n]) => n.matched || n.corrected).map(([light,n]) =>
          `${T(light)} · ${n.matched || 0} ✓ · ${n.corrected || 0} ✕`).join(" · ");
        return `<div class="r"><ha-icon icon="mdi:image-check-outline"></ha-icon><b class="wrap">${row.spot ? esc(row.spot) : esc(T(row.kind))}
          ${row.spot ? `<small>${esc(T("Mapped crop only. Classifier input unverified."))}</small>` : ""}
          <small>${esc(T(row.report || "unknown"))} · ${esc(T(row.status.replaceAll("_", " ")))} · ${esc(T(row.light))}
          ${row.age_seconds == null ? "" : " · " + esc(row.age_seconds) + " s"}${row.confidence == null ? "" : " · " + esc(Math.round(row.confidence * 100)) + "%"}</small>
          ${counts ? `<small>${esc(counts)}</small>` : ""}<span class="row">${buttons}</span></b></div>`;
      }).join("");
      return this._h(esc(T("Local visual states")), "") + (rows || `<div class="e">${esc(T("No authorised visual sources"))}</div>`);
    }

    async _visualStateReview(id, actual) {
      const current = this._cams;
      const row = current?.visual_states?.sources?.find((source) => source.id === id);
      if (!row || this._innerScope().guest || this._visualReviewBusy) return;
      this._visualReviewBusy = true;
      try {
        const result = await this._hass.callWS({ type: "sentient/visual_states/review", source: id, actual, observation: row.observation });
        if (current === this._cams && !this._innerScope().guest) current.visual_states = result;
      } catch (err) {
        if (current === this._cams && !this._innerScope().guest) this._status(err.message, "warn");
      } finally {
        this._visualReviewBusy = false;
        this._drawCameras();
      }
    }

    _visualSearch(cameras) {
      if (!cameras?.length || this._view !== "security" || !this._hass.user?.is_admin || this._innerScope().guest) return "";
      const last = this._lastVisualSearch || {};
      const results = this._visualMatches || {};
      const objects = ["package", "bicycle", "car", "cat", "dog", "truck"];
      const camera = cameras.find((row) => row.id === last.camera) || cameras[0];
      const hasScenes = cameras.some((row) => row.scenes?.length);
      const scenes = camera.scenes || [];
      const match = (row) => `<div class="r"><b class="wrap">${esc(T(row.label))} · ${esc(day(row.at) + " " + hm(row.at))}
          <small data-no-i18n>${esc(row.event)} · ${esc(T(row.evidence.replaceAll("_", " ")))}</small></b>
          ${row.clip_reported && row.proof ? `<button class="btn sm ghost" data-act="visualplay" data-id="${esc(row.event)}">${esc(T("Play clip"))}</button>` : ""}</div>`;
      return this._h(esc(T("Search retained visual evidence")), "")
        + `<div class="row lh"><label>${esc(T("Camera"))} <select id="visualsearchcamera">${cameras.map((row) =>
          `<option value="${esc(row.id)}"${row.id === last.camera ? " selected" : ""}>${esc(row.name)}</option>`).join("")}</select></label>
          <label>${esc(T("Object"))} <select id="visualsearchobject">${objects.map((value) =>
          `<option value="${value}"${value === last.object ? " selected" : ""}>${esc(T(value))}</option>`).join("")}</select></label>
          ${hasScenes ? `<label>${esc(T("Zone"))} <select id="visualsearchscene">
            <option value="">${esc(T("Any zone"))}</option>${scenes.map((scene) =>
              `<option value="${esc(scene)}"${scene === last.scene ? " selected" : ""}>${esc(scene)}</option>`).join("")}</select></label>` : ""}
          <label>${esc(T("Hours"))} <input id="visualsearchhours" type="number" min="1" max="72" value="${esc(last.hours || 24)}"></label>
          <button class="btn sm ghost" data-act="visualsearch">${esc(T("Search"))}</button></div>`
        + (results.error ? `<div class="e">${esc(T(results.error))}</div>` : "")
        + (results.coverage ? `<div class="e">${esc(T(results.coverage))}
          ${results.semantic_search === "unavailable" ? esc(T("Frigate description search is unavailable.")) : ""}</div>` : "")
        + (results.events || []).map(match).join("");
    }

    async _runVisualSearch(event) {
      if (!this._cams?.visual_search?.length || this._view !== "security" || this._innerScope().guest || this._visualSearchBusy) return;
      const scope = this._innerScope().key;
      const current = () => this._view === "security" && !this._innerScope().guest && this._innerScope().key === scope;
      let request;
      if (event) {
        const item = this._visualMatches?.events?.find((row) => row.event === event);
        if (!item?.proof || !confirmT("Play this exact recording?")) return;
        request = { ...this._lastVisualSearch, event, observed_at: item.at, proof: item.proof, confirmed: true,
          ios: /iPad|iPhone|iPod/.test(navigator.userAgent) };
      } else {
        request = { camera: this._$("visualsearchcamera").value, object: this._$("visualsearchobject").value,
          hours: Number(this._$("visualsearchhours").value) };
        const scene = this._$("visualsearchscene")?.value;
        if (scene) request.scene = scene;
      }
      this._visualSearchBusy = true;
      this._clearVisualPlayback();
      try {
        const result = await this._hass.callWS({ type: "sentient/visual_evidence/search", ...request });
        if (!current()) return;
        if (event) {
          if (result.status === "accepted") {
            this._clipHost(T(request.object || "Play clip"));
            this._mountClips([{ clip: result.path }], true);
          }
          if (result.error) this._visualMatches = { ...this._visualMatches, error: result.error,
            ...(result.search_again ? { events: [] } : {}) };
        } else {
          this._lastVisualSearch = request;
          this._visualMatches = result;
        }
      } catch (err) {
        if (current()) this._visualMatches = { error: err.message };
      } finally {
        this._visualSearchBusy = false;
        if (current()) this._drawCameras();
      }
    }

    // Take the player away. Somebody closing it also takes back the step it added to the history.
    _clearVisualPlayback(closed) {
      this._stopReplay();
      const host = this._$("clipv");
      if (!host) return;
      host.gone();
      if (!history.state?.sentientClip) return;
      if (closed) history.back();
      else history.replaceState({ ...history.state, sentientClip: undefined }, "");
    }

    _stopReplay() {
      const replay = this._visualPlayback;
      if (!replay) return;
      this._visualPlayback = null;
      replay.abort.abort();
      replay.video.pause();
      replay.video.removeAttribute("src");
      replay.video.load();
      if (replay.blob) URL.revokeObjectURL(replay.blob);
      this._$("visualreplay")?.remove();
    }

    // Play these clips one after another. `last` is how many seconds at a clip's end the one before it hasn't shown.
    _mountClips(clips, searched) {
      const el = document.createElement("div");
      el.id = "visualreplay";
      el.innerHTML = `<div id="visualplaystatus" class="hint" role="status">${esc(searched ? T("Playback request accepted") : "")}</div><video id="visualclip" class="plain" controls playsinline preload="none"></video>`;
      this._$("clipb").replaceChildren(el);
      const video = el.querySelector("video"), status = el.firstElementChild;
      const replay = this._visualPlayback = { video, searched, scope: this._innerScope().key, abort: new AbortController() };
      let at = 0, whole = false, skipped = false;
      const counted = () => clips.length > 1 ? `${at + 1} / ${clips.length}` : "";
      const start = (src) => {
        video.src = src;
        if (searched) return;  // opened from a search, nothing is fetched until a tap
        video.preload = "auto";
        video.play().catch((err) => {
          if (err.name !== "NotAllowedError" || video.muted) return;
          video.muted = true;  // some browsers only start a silent clip by themselves
          video.play().catch(() => {});
        });
      };
      const show = (n) => {
        at = n;
        whole = skipped = false;
        if (replay.blob) URL.revokeObjectURL(replay.blob);
        replay.blob = null;
        status.textContent = counted();
        start(clips[at].clip);
      };
      video.addEventListener("loadedmetadata", () => {
        const { last } = clips[at];
        if (skipped || !last || !Number.isFinite(video.duration) || last >= video.duration) return;
        skipped = true;
        video.currentTime = video.duration - last;
      });
      video.addEventListener("playing", () => { status.textContent = searched ? T("Playback started") : counted(); });
      video.addEventListener("ended", () => { if (at + 1 < clips.length) show(at + 1); });
      video.addEventListener("error", async () => {
        if (this._visualPlayback !== replay || !video.getAttribute("src")) return;
        if (!searched && !whole) {
          // an iPhone plays the same clip once it has all of it
          const asked = at;
          whole = true;
          try {
            const blob = await wholeClip(clips[at].clip, replay.abort.signal);
            if (this._visualPlayback !== replay || at !== asked) { URL.revokeObjectURL(blob); return; }
            replay.blob = blob;
            start(blob);
            return;
          } catch { if (this._visualPlayback !== replay || at !== asked) return; }
        }
        if (at + 1 < clips.length) { show(at + 1); return; }  // Frigate no longer has this one
        status.textContent = T(searched ? "Playback could not be verified" : "This clip can't be played here. It may be gone, or this device can't play its format.");
      });
      if (searched) start(clips[0].clip);
      else show(0);
    }

    _drawSecurity() {
      for (const id of ["sec", "sec2"]) this._drawSecurityInto(this._$(id));
      if (this._view === "security") this._drawSecurityHero();
    }

    _drawSecurityHero() {
      const el = this._$("sechero");
      if (!el) return;
      const { open, unlocked, alarms, unknown, openings, locks } = this._security();
      const active = alarms.filter(a => ["triggered", "pending"].includes(a.state)).length;
      const alarmCount = alarms.filter(a => a.state.startsWith("armed_")).length;
      const issues = open.length + unlocked.length;
      const known = openings + locks > 0 && !unknown.length;
      const tone = active ? "danger" : issues || !known ? "attention" : "reported";
      const status = active ? "ALARM ACTIVE" : issues ? `${issues} TO CHECK` : !known ? "UNCONFIRMED" : openings ? "ALL SHUT" : "LOCKS REPORT LOCKED";
      const tile = (label, value, icon, state) =>
        `<button type="button" class="sec-metric ${state}" data-act="jump" data-id="security:sec2" data-value="${esc(label)}"><ha-icon icon="mdi:${icon}"></ha-icon><span><b>${esc(value)}</b><small>${esc(T(label))}</small></span></button>`;
      paint(el, `<div class="sec-status ${tone}"><div class="sec-shield"><ha-icon icon="mdi:${active ? "shield-alert-outline" : issues || !known ? "shield-half-full" : "shield-check-outline"}"></ha-icon></div>
        <div><div class="sec-kicker">${esc(T("SECURITY"))}</div><strong>${esc(T(status))}</strong></div></div>
        <div class="sec-metrics">
        ${tile("Open", openings ? `${open.length}/${openings}` : "—", "door-open", open.length ? "attention" : "")}
        ${tile("Locks to check", locks ? `${unlocked.length}/${locks}` : "—", "lock-open-variant-outline", unlocked.length ? "danger" : "")}
        ${tile("STATUS UNKNOWN", openings + locks + alarms.length ? unknown.length : "—", "help-circle-outline", unknown.length || !known ? "attention" : "")}
        ${tile("Armed alarms", alarms.length ? `${alarmCount}/${alarms.length}` : "—", "shield-lock-outline", active ? "danger" : "")}
        </div>`);
    }

    _drawSecurityInto(el) {
      if (!el) return;
      const { open, unlocked, alarms, unknown, openings, locks } = this._security();
      const bad = open.length + unlocked.length;
      const alarmActive = alarms.some((alarm) => ["triggered", "pending"].includes(alarm.state));
      const perimeter = openings + locks;
      const uncertain = unknown.length || !perimeter;
      paint(el, this._h("SECURITY", alarmActive ? "ALARM ACTIVE" : bad ? `${bad} TO CHECK` : uncertain ? "UNCONFIRMED" : openings ? "ALL SHUT" : "LOCKS REPORT LOCKED")
        + open.map((o) => `<div class="r warn"><ha-icon icon="${esc(o.icon)}"></ha-icon><b>${esc(o.name)}</b><u>OPEN</u></div>`).join("")
        + unlocked.map((u) => `<div class="r bad"><ha-icon icon="mdi:lock-open-variant-outline"></ha-icon><b>${esc(u.name)}</b><u>${esc(u.state.toUpperCase())}</u></div>`).join("")
        + unknown.map((name) => `<div class="r warn"><ha-icon icon="mdi:help-circle-outline"></ha-icon><b>${esc(name)}</b><u>STATUS UNKNOWN</u></div>`).join("")
        + (!perimeter ? '<div class="e">NO DOOR, WINDOW OR LOCK READINGS</div>' : "")
        + (bad || uncertain || alarmActive ? "" : `<div class="r"><ha-icon icon="mdi:shield-check-outline"></ha-icon><b>${openings ? "Monitored openings report closed" : "Monitored locks report locked"}</b></div>`)
        + alarms.map((alarm) => {
          const armed = alarm.state.startsWith("armed");
          return `<div class="r${["triggered", "pending"].includes(alarm.state) ? " bad" : armed ? "" : " dim"}"><ha-icon icon="${armed ? "mdi:shield-lock" : "mdi:shield-outline"}"></ha-icon><b>${esc(alarm.name)}</b><u>${esc(alarm.state.replace("armed_", "SET · ").replace("_", " ").toUpperCase())}</u></div>`;
        }).join(""));
    }

    _drawMlCard() {
      const el = this._$("mlc"), ml = this._ml;
      if (!el || !ml || !ml.rules.length) { if (el) el.hidden = true; return; }
      el.hidden = false;
      const on = ml.rules.filter((r) => r.managing).length;
      paint(el, this._h("MOTION LIGHTS", ml.dark ? (ml.late_night ? "LATE NIGHT · DIMMED" : ml.quiet ? "QUIET HOURS" : "DARK · ACTIVE") : "DAYLIGHT · RESTING")
        + ml.rules.map((r) => {
          const st = this._hass.states[r.light], lit = st && st.state === "on";
          return `<div class="r${r.enabled ? "" : " dim"}"><ha-icon icon="${esc(lit ? "mdi:lightbulb-on" : "mdi:lightbulb-outline")}"${lit ? ' class="lit"' : ""}></ha-icon><b>${esc(this._name(r.light))}</b>
            <u>${!r.enabled ? "OFF" : r.managing ? (r.timer ? "COUNTING DOWN" : "ON BY MOTION") : (r.quiet_now ?? (r.respect_quiet && ml.quiet)) ? "QUIET" : "READY"}</u>
            <label class="tg"><input type="checkbox" data-mltoggle="${esc(r.id)}"${r.enabled ? " checked" : ""}><i></i></label></div>`;
        }).join("") + (on ? `<div class="hint">${on} ON BY MOTION NOW</div>` : ""));
    }

    _name(id) { const s = this._hass.states[id]; return s ? (s.attributes.friendly_name || id) : id; }

    _areaOf(id) {
      const e = (this._hass.entities || {})[id];
      if (!e) return null;
      if (e.area_id) return e.area_id;
      const d = e.device_id && (this._hass.devices || {})[e.device_id];
      return d ? d.area_id : null;
    }

    _motionNear(light) {
      const area = this._areaOf(light);
      if (!area) return [];
      return Object.keys(this._hass.states).filter((id) => id.startsWith("binary_sensor.") && this._areaOf(id) === area
        && ["motion", "occupancy", "presence"].includes(this._hass.states[id].attributes.device_class));
    }

    _drawMotion() {
      if (!this._editorOpen() || this._group !== "motion") return;
      const ml = this._ml || { rules: [] };
      const pill = (on, text, cls) => `<span class="pill ${on ? cls || "on" : ""}">${esc(text)}</span>`;
      const rows = ml.rules.map((r) => {
        const st = this._hass.states[r.light];
        const lit = st && st.state === "on";
        const chips = [
          !r.respect_quiet ? "IGNORES QUIET HOURS" : r.quiet_start && r.quiet_end ? `QUIET ${esc(r.quiet_start)}–${esc(r.quiet_end)}` : "OFF IN HOUSE QUIET HOURS",
          r.only_dark ? (r.lux_sensor ? `BELOW ${r.lux_below} LX` : "SUNSET → SUNRISE") : "ANY TIME",
          r.waiting_minutes && r.waiting_minutes > r.off_after ? `OFF AFTER ${r.waiting_minutes} MIN (WAITING LONGER)` : `OFF AFTER ${r.off_after} MIN`,
          r.light.startsWith("light.") ? `${r.brightness}%${r.night_brightness ? ` · ${r.night_brightness}% LATE` : ""}` : "",
        ].filter(Boolean);
        return `<div class="card ml${r.enabled ? "" : " off"}"><div class="r"><ha-icon icon="${esc(lit ? "mdi:lightbulb-on" : "mdi:lightbulb-outline")}" class="${esc(lit ? "lit" : "")}"></ha-icon>
            <b>${esc(this._name(r.light))}</b><s>${r.managing ? (r.timer ? "ON · COUNTING DOWN" : "ON BY MOTION") : lit ? "ON" : "OFF"}</s>
            <label class="tg" title="${esc(r.enabled ? "On" : "Off")}"><input type="checkbox" data-mltoggle="${esc(r.id)}"${r.enabled ? " checked" : ""}><i></i></label>
            <a class="x" data-act="mledit" data-id="${esc(r.id)}" title="Edit">✎</a><a class="x" data-act="mldel" data-id="${esc(r.id)}" data-text="${esc(this._name(r.light))}" title="Remove">✕</a></div>
          <div class="mlsub"><ha-icon icon="mdi:motion-sensor"></ha-icon>${r.motion.map((m) => esc(this._name(m))).join(" · ")}</div>
          <div class="chips left">${chips.map((c) => `<span>${c}</span>`).join("")}</div>
          ${r.last ? `<div class="hint">LAST: ${esc(r.last).toUpperCase()} · ${hm(r.last_time)}</div>` : ""}</div>`;
      }).join("");
      this._$("body").innerHTML = `<div class="bh"><ha-icon icon="mdi:motion-sensor"></ha-icon><div><div class="bt">MOTION LIGHTS</div>
          <div class="bs">Lights that come on with movement between sunset and sunrise and go off when it stops. Each light can use the house quiet hours or set its own window. Late-night dimming has a separate schedule. A light someone switched on by hand is left alone.</div></div>
          <div class="chips">${pill(ml.dark, ml.dark ? "DARK" : "DAYLIGHT")}${pill(ml.quiet, "QUIET HOURS", "warn")}${pill(ml.late_night, "LATE NIGHT", "warn")}</div></div>
        <form class="add night" data-form="mlnight"><ha-icon icon="mdi:weather-night"></ha-icon><span>Late night (dimmed) from</span>
          <input type="time" name="start" value="${esc(ml.night_start || "23:00")}"><span>until</span><input type="time" name="end" value="${esc(ml.night_end || "06:00")}">
          <button class="btn ghost sm" type="submit">SAVE</button></form>
        <div class="mllist">${rows || '<div class="e">NO MOTION LIGHTS YET</div>'}</div>
        <div id="mledit"></div>
        <div class="bar"><span id="status"></span><button class="btn" data-act="mladd">+ ADD A MOTION LIGHT</button></div>`;
      if (this._mlEdit) this._openMotionForm(this._mlEdit);
    }

    _openMotionForm(rule) {
      this._mlEdit = rule;
      const wrap = this._$("mledit");
      if (!wrap) return;
      wrap.innerHTML = `<div class="card mlform"><div class="h"><span class="t">${rule.id ? "EDIT" : "NEW"} MOTION LIGHT</span><i></i></div>
        <div id="mlformwrap" class="formwrap"><div class="e">LOADING…</div></div>
        <div class="add night"><label>Quiet from <input id="mlquietstart" type="time" value="${esc(this._mlDraft.quiet_start || "")}"></label>
          <label>Quiet until <input id="mlquietend" type="time" value="${esc(this._mlDraft.quiet_end || "")}"></label></div>
        <div class="hint">Optional, for this light only. Clear both fields to use the house hours. At the custom start time, Sentient switches off the light if motion turned it on.</div>
        <div class="row end"><span class="spmsg" id="mlmsg"></span><button class="btn ghost sm" data-act="mlcancel">CANCEL</button><button class="btn sm" data-act="mlsave">SAVE</button></div></div>`;
      wrap.scrollIntoView({ behavior: "smooth", block: "nearest" });
      const LABELS = {
        light: "Light", motion: "Motion sensors", enabled: "On", respect_quiet: "Stay off during quiet hours", protect_voice_override: "Keep motion from undoing voice-off",
        only_dark: "Only between sunset and sunrise", off_after: "Off after no movement for", wait_longer: "Wait longer if it comes straight back on", stay_off_by_hand: "Stay off after it's switched off by hand",
        brightness: "Brightness", night_brightness: "Late-night brightness",
        lux_sensor: "Light sensor (optional)", lux_below: "Dark below",
      };
      const HELP = {
        motion: "Any of these seeing movement turns the light on. Picked from the light's room when you choose the light.",
        respect_quiet: "Uses this light’s custom times if set below. Switch off to let motion work through quiet hours.",
        protect_voice_override: "Optional: for two minutes after a guarded voice-off request, motion will not turn this light back on. Off by default.",
        wait_longer: "If movement turns it back on within five minutes of going off, someone was sitting still: it waits twice as long next time, then four times, until it has been off for half an hour.",
        stay_off_by_hand: "On: switched off at the switch or by voice, it stays off while there's still movement, until the room has been still for 10 minutes (good for bedrooms). Off: the next movement puts it back on (good for a kitchen you switch off on the way out).",
        night_brightness: "Used late at night (the window above). 0 keeps the normal brightness.",
        lux_sensor: "For dim rooms: with a light sensor, “dark” means it reads below the level here, not just after sunset.",
      };
      const schema = [
        { name: "light", required: true, selector: { entity: { domain: ["light", "switch"] } } },
        { name: "motion", required: true, selector: { entity: { domain: "binary_sensor", multiple: true } } },
        { name: "enabled", selector: { boolean: {} } },
        { name: "respect_quiet", selector: { boolean: {} } },
        { name: "protect_voice_override", selector: { boolean: {} } },
        { name: "only_dark", selector: { boolean: {} } },
        { name: "off_after", selector: { number: { min: 0.5, max: 60, step: 0.5, unit_of_measurement: "min", mode: "box" } } },
        { name: "wait_longer", selector: { boolean: {} } },
        { name: "stay_off_by_hand", selector: { boolean: {} } },
        { name: "brightness", selector: { number: { min: 1, max: 100, unit_of_measurement: "%", mode: "slider" } } },
        { name: "night_brightness", selector: { number: { min: 0, max: 100, unit_of_measurement: "%", mode: "slider" } } },
        { name: "lux_sensor", selector: { entity: { domain: "sensor", device_class: "illuminance" } } },
        { name: "lux_below", selector: { number: { min: 1, max: 1000, unit_of_measurement: "lx", mode: "box" } } },
      ];
      loadForm().then((ok) => {
        const fw = this._$("mlformwrap");
        if (!fw || this._mlEdit !== rule) return;
        if (!ok) { fw.innerHTML = '<div class="e">THE FORM COULDN\'T LOAD · REFRESH THE PAGE</div>'; return; }
        const form = document.createElement("ha-form");
        form.hass = this._hass; form.schema = schema; form.data = this._mlDraft;
        form.computeLabel = (sc) => T(LABELS[sc.name] || sc.name);
        form.computeHelper = (sc) => T(HELP[sc.name] || "");
        form.addEventListener("value-changed", (ev) => {
          const v = { ...ev.detail.value };
          if (v.light && v.light !== this._mlDraft.light && !(v.motion || []).length) v.motion = this._motionNear(v.light);
          this._mlDraft = v; form.data = v;
        });
        fw.innerHTML = ""; fw.appendChild(form); this._form = form;
      });
    }

    async _motionDo(type, data, msgEl) {
      try {
        this._ml = await this._hass.callWS({ type, ...data });
        return true;
      } catch (e) {
        const m = this._$(msgEl || "status"); if (m) { m.textContent = e.message || String(e); m.className = "bad"; }
        return false;
      }
    }


    // ---------- timeline ----------
    async _openTimeline() {
      if (this._tlContext) { this._drawTimelineContext(); return; }
      this._drawTimelineContext();
      this._tlScope = this._innerScope().key;
      if (!this._tlSubs && this._hass.connection) {
        // Events are only invalidations. Fetch the authoritative, bounded list
        // rather than appending potentially stale or private event payloads.
        this._tlSubs = [
          this._hass.connection.subscribeEvents(() => this._queueTimelineReload(), "sentient_timeline"),
          this._hass.connection.subscribeEvents((ev) => this._queueTimelineReload(ev.data?.forgotten), "sentient_timeline_changed"),
        ];
        for (const sub of this._tlSubs) sub.catch(() => {});
      }
      clearTimeout(this._tlTimer);
      this._tlTimer = null;
      await this._reloadTimeline();
    }

    _queueTimelineReload(forgotten = false) {
      if (forgotten) {
        // A deleted record must not remain in an open replay or a previously
        // fetched list, even while a new response is in flight.
        this._tlItems = [];
        this._tlRequest = this._tlContext = null;
        this._$("tlsearch").value = "";
        if (this._view === "timeline") {
          this._drawTimelineContext();
          this._drawTimeline();
        }
      }
      if (!this.isConnected || this._view !== "timeline") return;
      this._tlDirty = true;
      if (this._tlTimer || this._tlRequest || this._tlContext) return;
      this._tlTimer = setTimeout(() => {
        this._tlTimer = null;
        if (this.isConnected && this._view === "timeline" && !this._tlContext)
          this._reloadTimeline();
      }, 400);
    }

    async _reloadTimeline() {
      if (this._tlRequest) { this._tlDirty = true; return; }
      const scope = this._innerScope().key;
      const request = this._tlRequest = {};
      this._tlDirty = false;
      const current = () => this._tlRequest === request && this.isConnected
        && this._view === "timeline" && !this._tlContext && this._innerScope().key === scope;
      try {
        const result = await this._hass.callWS({ type: "sentient/timeline", hours: 72, limit: 1000 });
        if (!current()) return;
        this._tlItems = result.items || [];
        this._tlError = false;
      } catch {
        if (!current()) return;
        this._tlError = true;
      } finally {
        if (current()) {
          this._tlRequest = null;
          const scroll = this.scrollTop, focusing = this._tlFocus;
          this._drawTimeline(!this._tlError);
          if (!focusing) this.scrollTop = scroll;
          if (this._tlDirty) this._queueTimelineReload();
        } else if (this._tlRequest === request) {
          this._tlRequest = null;
        }
      }
    }

    async _openTimelineContext(id, incident, task = false, itemKey = null, cameraEvent = false) {
      const { guest, key } = this._innerScope();
      if (!id || guest || !this._hass.user?.is_admin) return;
      if (this._tlTimer || this._tlRequest) this._tlDirty = true;
      clearTimeout(this._tlTimer);
      this._tlTimer = this._tlRequest = null;
      const opener = this.shadowRoot?.activeElement;
      const context = this._tlContext = { scope: key, incident, cameraEvent, returning: task ? "house" : (incident || cameraEvent) ? "security" : "timeline",
        scroll: this.scrollTop, opener: opener?.dataset.act === "tlcontext" ? controlKey(opener) : null };
      if (this._view !== "timeline") this._show("timeline", true);
      else this._drawTimelineContext();
      this.shadowRoot?.querySelector("#tlcontext [data-act=tlcontextback]")?.focus();
      const current = () => this.isConnected && this._tlContext === context && this._view === "timeline"
        && this._innerScope().key === key;
      try {
        const result = await this._hass.callWS({ type: "sentient/timeline/context",
          ...(task ? { receipt_id: id } : incident ? { incident_id: id } : cameraEvent ? { event_id: id } : { item_time: id, ...(itemKey ? { item_key: itemKey } : {}) }) });
        if (!current()) return;
        if (!Array.isArray(result?.evidence) || !Array.isArray(result?.items)) context.failed = true;
        else context.result = result;
      } catch {
        if (!current()) return;
        context.failed = true;
      }
      this._drawTimelineContext();
    }

    _drawTimelineContext() {
      const panel = this._$("tlcontext");
      if (!panel) return;
      const context = this._tlContext;
      panel.hidden = !context;
      for (const id of ["tldig", "tltools", "tlf", "tllist"]) this._$(id).hidden = Boolean(context);
      if (!context) { panel.replaceChildren(); return; }
      this._$("tlcount").textContent = "REVIEW TIMELINE";
      const header = '<div class="row"><button class="btn sm ghost" data-act="tlcontextback">BACK</button></div>';
      if (context.failed || !context.result) {
        paint(panel, header + `<div class="e" role="status">${context.failed ? "REPLAY UNAVAILABLE" : "LOADING…"}</div>`);
        return;
      }
      const { evidence, items, total, camera_evidence } = context.result;
      const date = (iso) => new Date(iso).toLocaleString(LOCALE);
      const row = (e, mark) => `<div class="r${e.anchor ? " context-anchor" : ""}"${e.anchor ? ' aria-current="true"' : ""}><ha-icon icon="mdi:${mark ? "shield-search" : "clock-outline"}"></ha-icon><b class="wrap">
        ${esc(e.text)}<small>${esc(date(e.time))}${e.detail ? " · " + esc(e.detail) : ""}${mark && e.source ? " · " + esc(this._hass.states?.[e.source]?.attributes?.friendly_name || String(e.source).replace(/^[a-z_]+\./, "").replace(/_/g, " ")) : ""}</small>
        ${mark ? `<small>${esc(e.status === "observed" ? "OBSERVED" : e.status === "inferred" ? "INFERRED" : "UNKNOWN")}</small>` :
          e.occurrence ? `<small>${esc(e.occurrence === "first" ? "FIRST RECORD" : "LAST RECORD")}</small>` : ""}</b></div>`;
      const cameraRecords = Array.isArray(camera_evidence) ? camera_evidence : [];
      const reviewNames = {useful:"Good catch", not_useful:"Ignored", false_positive:"Not a person", cat:"cat"};
      const detectorNames = {reported:"OBSERVED", rejected:"Rejected", unknown:"unknown"};
      const cameraRecord = (record) => `<div class="r"><ha-icon icon="mdi:cctv"></ha-icon><b class="wrap">
        ${esc(this._hass.states?.[record.camera]?.attributes?.friendly_name || String(record.camera || "").replace(/^camera\./, "").replace(/_/g, " "))}
        <small>${esc(T("retained detector metadata"))} · ${esc(T(record.label || "unknown"))} · ${esc(T(detectorNames[record.detector_status] || "unknown"))}</small>
        <small>${esc(date(record.start))}${record.end ? " – " + esc(date(record.end)) : ""}</small>
        <small>${esc(T("Correction"))}: ${esc(T(reviewNames[record.review] || "unknown"))}${record.reviewed_at ? " · " + esc(date(record.reviewed_at)) : ""}</small>
        <small>${esc(T(record.review ? "Checked and reviewed, not proven accurate" : "Insufficient independent evidence"))}</small>
        ${record.link === "camera_time_candidate" ? '<small>' + esc(T("Close in time does not mean connected.")) + '</small>' : ""}
        </b></div>`;
      paint(panel, header + `<b>${esc(date(context.result.anchor_start))}${context.result.anchor_start !== context.result.anchor_end ? " – " + esc(date(context.result.anchor_end)) : ""}</b><div class="hint">${esc(date(context.result.from))} – ${esc(date(context.result.to))}</div>
        <div class="hint">Retained records only. Missing records do not mean nothing happened.</div>
        ${context.incident ? this._h("INCIDENT EVIDENCE", "") + (evidence.map(e => row(e, true)).join("") || '<div class="e">NO RECORDS RETAINED</div>') : ""}
        ${cameraRecords.length || context.cameraEvent ? this._h(esc(T("retained detector metadata")), "") + (cameraRecords.map(cameraRecord).join("") || '<div class="e">NO RECORDS RETAINED</div>') : ""}
        ${this._h("NEARBY TIMELINE RECORDS", `${items.length}/${total}`)}
        <div class="hint">Close in time does not mean connected.</div>
        ${total > items.length ? '<div class="hint">More records were omitted.</div>' : ""}
        ${items.map(e => row(e, false)).join("") || '<div class="e">NO RECORDS RETAINED</div>'}`);
    }

    _closeTimelineContext() {
      const context = this._tlContext;
      this._tlContext = null;
      if (context?.returning === "security" || context?.returning === "house") this._show(context.returning, true);
      else {
        this._drawTimelineContext();
        this._drawTimeline();
        this.scrollTop = context?.scroll ?? 0;
        if (context?.opener) [...this._$("tllist").querySelectorAll("[data-act=tlcontext]")]
          .find(el => controlKey(el) === context.opener)?.focus({ preventScroll: true });
        if (this._tlDirty || this._tlError || !this._tlItems) this._openTimeline();
      }
    }

    async _restyleSave(text, note) {
      try {
        await this._hass.callWS({ type: "sentient/feedback/style", text, note });
        this._thumbs = { ...(this._thumbs || {}), [text]: "styled" };
      } catch (e) { /* turned off or not loaded: nothing to do */ }
      this._restyle = null;
      this._render();
    }

    async _lastHour() {
      if (this._lh) { this._lh = null; this._render(); return; }
      try {
        const items = (await this._hass.callWS({ type: "sentient/timeline", hours: 1, limit: 30 })).items || [];
        this._lh = items.filter((i) => !["held", "digest"].includes(i.kind));
      } catch (e) { this._lh = []; }
      this._render();
    }

    _drawTimeline(followLink = false) {
      const KIND = {
        said: ["mdi:account-voice", "SAID"], held: ["mdi:volume-off", "HELD BACK"], mode: ["mdi:tune-variant", "MODE"], noticed: ["mdi:radar", "NOTICED"],
        visitor: ["mdi:doorbell-video", "VISITOR"], watch: ["mdi:bell-ring-outline", "WATCH"],
        light: ["mdi:motion-sensor", "LIGHT"], health: ["mdi:home-heart", "HEALTH"], digest: ["mdi:creation-outline", "DIGEST"], critical: ["mdi:fire-alert", "ALERT"], energy: ["mdi:lightning-bolt", "ENERGY"], security: ["mdi:shield-alert-outline", "SECURITY"], mind: ["mdi:head-lightbulb-outline", "MIND"], loop: ["mdi:sync", "FOLLOW-UP"], drive: ["mdi:car", "DRIVE"], drive_check: ["mdi:camera", "DRIVEWAY CHECK"], appliance: ["mdi:washing-machine", "APPLIANCE"], animal: ["mdi:rabbit", "ANIMALS"], voice: ["mdi:gesture-tap-button", "VOICE ACTION"], clip: ["mdi:filmstrip-box", "CLIP"],
        heating: ["mdi:radiator", "HEATING"], learned: ["mdi:school-outline", "THIS WEEK"], meter: ["mdi:water", "WATER"],
      };
      const dig = (this._tlItems || []).find((i) => i.kind === "digest");
      const digEl = this._$("tldig");
      if (!digEl._tap) { digEl._tap = true; digEl.addEventListener("click", (e) => { if (e.target.closest("b")) digEl.classList.toggle("open"); }); }
      digEl.innerHTML = `<ha-icon icon="mdi:creation-outline"></ha-icon><div class="dt">${dig ? `<b>${esc(dig.text)}</b><i>DIGEST · ${dayNameShort(dig.time)} ${hm(dig.time)}</i>` : "<b>Ask for a short AI summary of the last 24 hours.</b>"}</div>
        <button class="btn sm" data-act="digest"${this._digBusy ? " disabled" : ""}>${this._digBusy ? "THINKING…" : "SUMMARISE 24H"}</button>
        <button class="btn sm ghost" data-act="weekly">THIS WEEK</button>`;
      const allowReplay = this._hass.user?.is_admin && !this._innerScope().guest;
      const want = this._tlKind || "all";
      const search = this._$("tlsearch").value.trim().toLocaleLowerCase(LOCALE);
      const retained = this._tlItems || [];
      const matching = retained.filter(i => !search || [i.text, i.detail, i.evidence_detail, i.analysis, i.why, i.phoned,
        KIND[i.kind]?.[1], hm(i.kind === "held" && i.last ? i.last : i.time)].some(v => String(v ?? "").toLocaleLowerCase(LOCALE).includes(search)));
      const items = matching.filter(i => want === "all" ? i !== dig : want === "phones" ? i.phoned : i.kind === want);
      const phoned = matching.filter(i => i.phoned).length;
      const counts = {};
      matching.forEach((i) => { counts[i.kind] = (counts[i.kind] || 0) + 1; });
      const all = matching.filter(i => i !== dig).length;
      this._$("tlclear").disabled = !this._$("tlsearch").value;
      const filter = (key, label, count, icon) =>
        `<button type="button" class="${key === want ? "on" : ""}" aria-pressed="${key === want}" data-act="tlkind" data-id="${esc(key)}">${icon ? `<ha-icon icon="${esc(icon)}"></ha-icon>` : ""}<span>${esc(label)}</span><b>${esc(count)}</b></button>`;
      paint(this._$("tlquick"), [
        ["all", "ALL", all, "mdi:timeline-clock-outline"], ["security", "SECURITY", counts.security || 0, KIND.security[0]],
        ["critical", "ALERT", counts.critical || 0, KIND.critical[0]], ["visitor", "VISITOR", counts.visitor || 0, KIND.visitor[0]],
        ["health", "HEALTH", counts.health || 0, KIND.health[0]], ["phones", "SENT TO PHONES", phoned, "mdi:cellphone-message"]
      ].map(([key, label, count, icon]) => filter(key, label, count, icon)).join(""));
      const quickKeys = new Set(["security", "critical", "visitor", "health"]);
      const filterScroll = this._$("tlf").scrollLeft;
      paint(this._$("tlf"), [...Object.entries(KIND).filter(([key]) => !quickKeys.has(key)).map(([k,v]) => [k,v[1],counts[k] || 0,v[0]])]
        .map(([k, label, n, icon]) => filter(k, label, n, icon)).join(""));
      this._$("tlf").scrollLeft = filterScroll;
      this._$("tlcount").textContent = "LAST 3 DAYS";
      const dayName = (d) => {
        const today = new Date(); today.setHours(0, 0, 0, 0);
        const that = new Date(d); that.setHours(0, 0, 0, 0);
        const diff = Math.round((today - that) / 864e5);
        return diff === 0 ? "TODAY" : diff === 1 ? "YESTERDAY" : that.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long" }).toUpperCase();
      };
      const dayCounts = new Map();
      for (const i of items) {
        const d = dayName(i.kind === "held" && i.last ? i.last : i.time);
        dayCounts.set(d, (dayCounts.get(d) || 0) + 1);
      }
      let last = "", html = "";
      for (const i of items) {
        const activity = i.kind === "held" && i.last ? i.last : i.time;
        const d = dayName(activity);
        if (d !== last) { html += `<div class="day"><ha-icon icon="mdi:calendar-blank-outline"></ha-icon><span>${esc(d)}</span><b>${dayCounts.get(d)}</b></div>`; last = d; }
        const [icon, label] = KIND[i.kind] || ["mdi:circle-small", i.kind.toUpperCase()];
        const linkedTime = this._tlFocus || this._tlFocusDone;
        const focus = linkedTime && (i.time === linkedTime || activity === linkedTime);
        html += `<div class="tli k-${esc(i.kind)}${focus ? " focus" : ""}"><span class="tm">${hm(activity)}</span><span class="dot"><ha-icon icon="${esc(icon)}"></ha-icon></span>
          <div class="tx"><b>${esc(i.text)}</b>${i.detail ? `<i>${esc(i.detail)}</i>` : ""}${activity !== i.time ? `<i>${esc(T("FIRST RECORD"))}: ${esc(new Date(i.time).toLocaleString(LOCALE))}</i>` : ""}${i.evidence_detail ? `<i>${esc(i.evidence_detail)}</i>` : ""}${i.analysis ? `<i>AI review: ${esc(i.analysis)}</i>` : ""}${i.why ? `<i>Why: ${esc(i.why)}</i>` : ""}${i.phoned ? `<i>Sent to phones: ${esc(i.phoned)}</i>` : ""}</div><span class="tl-end"><s>${esc(label)}</s>${allowReplay ? `<button class="btn sm ghost" data-act="tlcontext" data-id="${esc(activity)}" data-value="${esc(i.replay_key || "")}" aria-label="REVIEW TIMELINE" title="REVIEW TIMELINE"><ha-icon icon="mdi:history"></ha-icon><span class="tl-replay-label">REVIEW TIMELINE</span></button>` : ""}</span></div>`;
      }
      const focusLink = followLink && this._tlFocus;
      if (focusLink) {
        this._tlMissingLink = !retained.some(i => i.time === focusLink || (i.kind === "held" && i.last === focusLink));
        this._tlFocusDone = this._tlFocus;
        this._tlFocus = null;
      }
      const status = this._tlError ? "The history couldn't be read last time, so this may be old"
        : this._tlMissingLink ? T("Linked record unavailable.") : "";
      const empty = search ? "NOTHING MATCHES · TRY ANOTHER WORD" : want === "phones"
        ? "NOTHING SENT TO PHONES IN THE LAST 3 DAYS" : "NOTHING YET · THE TIMELINE FILLS AS THE HOUSE SPEAKS, NOTICES AND ACTS";
      const list = this._$("tllist");
      paint(list, (status ? `<div class="e" role="status">${esc(status)}</div>` : "") + (html || (!this._tlError ? `<div class="e">${empty}</div>` : "")));
      if (focusLink) list.querySelector(".tli.focus")?.scrollIntoView({ block: "center" });
    }

    _updateRow(info) {
      if (!info?.enabled || !this._hass.user?.is_admin) return "";
      const label = info.error ? "CHECK FAILED" : info.update_available ? "UPDATE AVAILABLE" : info.latest_version ? "NO NEWER RELEASE" : "NOT CHECKED YET";
      return `<div class="r stackr"><ha-icon icon="mdi:update"></ha-icon><b class="wrap">SENTIENT · ${esc(label)}<small>Loaded: ${esc(info.installed_version || "unknown")} · Latest: ${esc(info.latest_version || "unknown")}</small><small>${esc(info.error || info.note || "")}</small><small>${info.last_checked ? "Last check: " + esc(new Date(info.last_checked).toLocaleString()) : ""}</small><small role="status">${esc(this._updatesFeedback || "")}</small><a href="https://github.com/conahmorgan2304/sentient/releases" target="_blank" rel="noopener noreferrer">Release notes</a></b><button class="btn sm ghost" data-act="checkupdates" ${this._updatesSaving ? "disabled" : ""}>${this._updatesSaving ? "CHECKING…" : "CHECK NOW"}</button><button class="btn sm ghost" data-act="refreshpanel">REFRESH PANEL</button></div>`;
    }

    async _checkUpdates() {
      if (this._updatesSaving) return;
      this._updatesSaving = true;
      this._updatesFeedback = "Checking…";
      this._render();
      try {
        const result = await this._hass.callWS({ type: "sentient/update_check" });
        const hacs = !result.error && result.latest_version ? await this._refreshHacs() : false;
        this._updatesFeedback = result.error ? `Check failed: ${result.error}` : result.latest_version ? `Latest stable release: ${result.latest_version}. ${result.update_available ? (hacs ? "HACS has been told to look again; the update should show in HACS shortly." : "Update available — under Settings → Updates (Marketplace), or in HACS on older Home Assistant.") : "No newer release found."}` : "Checker disabled.";
      } catch (error) {
        this._updatesFeedback = error.message || String(error);
      } finally {
        this._updatesSaving = false;
        this._render();
      }
    }

    async _refreshHacs() {
      // best effort, HACS only (before Home Assistant 2026.11): it refreshed repositories now and then, so a new release
      // could take a while to show. The Marketplace has no such call, so this simply does nothing there.
      try {
        const repos = await this._hass.callWS({ type: "hacs/repositories/list", categories: ["integration"] });
        const repo = (repos || []).find((r) => String(r.full_name || "").toLowerCase() === "conahmorgan2304/sentient");
        if (!repo) return false;
        await this._hass.callWS({ type: "hacs/repository/refresh", repository: String(repo.id) });
        return true;
      } catch (_err) {
        return false;
      }
    }

    _voiceCheckRow(sensorValue) {
      const voiceCheck = this._voiceCheckState(sensorValue);
      return this._hass.user?.is_admin ? `<div class="r"><ha-icon icon="mdi:microphone-message"></ha-icon><b class="wrap">LIVE VOICE CHECK<small>${voiceCheck ? esc(voiceCheck.status.replaceAll("_", " ")) : "Start, then ask your voice device: How is the system? Say No thankyou afterwards."}</small>${voiceCheck ? `<small>${esc(voiceCheck.instructions)}</small><small>Replies heard: ${voiceCheck.heard_replies === null ? "not confirmed" : voiceCheck.heard_replies ? "confirmed by you" : "not heard"}</small><details><summary>Observed turns</summary>${voiceCheck.steps.map((s) => `<small>${esc(s.input_text)} → ${esc(s.reply)} · ${s.continue_listening ? "LISTEN" : "STOP"} · ${s.passed ? "EXPECTED" : "UNEXPECTED"}<br>Agent: ${esc(s.agent || "not supplied")} · Device: ${esc(s.satellite_id || s.device_id || "not supplied")}</small>`).join("")}<small>${esc(voiceCheck.limits)}</small></details>` : ""}</b></div><div class="row vc"><button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="start">DISCUSSION</button><button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="start_single">SINGLE REPLY</button><button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="start_question">QUESTION</button><button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="start_cancel">CANCEL</button>${voiceCheck ? `<button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="clear">CLEAR</button>` : ""}</div>${["passed_agent_checks", "failed_agent_checks"].includes(voiceCheck?.status) && voiceCheck.heard_replies === null ? `<div class="r"><b>Did you hear the replies?</b><button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="heard" data-run="${esc(voiceCheck.id)}">YES</button><button class="btn sm ghost" ${this._voiceCheckSaving ? "disabled" : ""} data-act="voicecheck" data-id="not_heard" data-run="${esc(voiceCheck.id)}">NO</button></div>` : ""}${this._voiceCheckSaving ? '<div class="r" role="status">Saving voice check…</div>' : ""}${this._voiceCheckError ? `<div class="r bad" role="alert">${esc(this._voiceCheckError)}</div>` : ""}${voiceCheck?.heard_replies != null ? `<div class="r" role="status"><b>${voiceCheck.heard_replies ? "SAVED · You confirmed you heard the replies." : "SAVED · You reported that replies were not heard."}</b><small>This records playback feedback; the LISTEN / STOP results remain above.</small></div>` : ""}` : "";
    }

    // 1.75: every speaker run timed from when you stop talking to when the reply starts (voice_runs.py)
    _speakerRunsRow(v) {
      if (!v || !v.runs) return "";
      const sec = (ms) => (ms / 1000).toFixed(1);
      const stage = { heard_ms: "the slowest part is hearing you", think_ms: "the slowest part is working out the answer",
        voice_ms: "the slowest part is turning the reply into speech" }[v.slowest_stage];
      const line = [
        `${v.runs} in the last day`,
        v.median_ms != null ? `the reply starts ${sec(v.median_ms)} s after you stop talking` : "",
        v.p90_ms != null ? `90% within ${sec(v.p90_ms)} s` : "",
        v.local ? `${v.local} answered on the spot` : "",
        v.no_words ? `${v.no_words} heard no words` : "",
        v.slow ? `${v.slow} slower than ${sec(v.slow_ms)} s` : "",
        stage || "",
      ].filter(Boolean).map(esc).join(" · ");
      const warn = v.no_words * 3 >= v.runs || v.slow * 3 >= Math.max(1, v.runs - v.no_words);
      const speakers = Object.values(v.speakers || {}).map((s) => {
        const evidence = s.no_words ? voiceMissDetail(s.miss_evidence) : "";
        return `<small>${esc(s.name || "")} · ${esc(`${s.runs} runs`)}${s.median_ms != null ? " · " + esc(`usually ${sec(s.median_ms)} s`) : ""}${s.no_words ? " · " + esc(`${s.no_words} heard no words`) : ""}</small>${evidence}`;
      }).join("");
      const days = (v.days || []).filter((d) => d.runs);
      const top = Math.max(1, ...days.map((d) => d.median_ms || 0));
      const chart = days.length > 1 ? `<small>Last 7 days</small><span class="vrbars">${days.map((d) => `<i class="${d.median_ms > v.slow_ms ? "a" : ""}" style="height:${Math.max(8, Math.round((d.median_ms || 0) / top * 100))}%"></i>`).join("")}</span>` : "";
      return `<div class="r${warn ? " warn" : ""}"><ha-icon icon="mdi:timer-sand"></ha-icon><b class="wrap">Speaker runs<small>${line}</small>${speakers}${chart}</b><u>MEASURED</u></div>`;
    }

    _voiceCheckState(sensorValue) {
      // Use the acknowledged response immediately, until HA supplies a newer sensor value.
      if (this._voiceCheckReply && this._voiceCheckReply.sensor === sensorValue) return this._voiceCheckReply.value;
      this._voiceCheckReply = null;
      return sensorValue;
    }

    async _voiceCheckAction(action, runId) {
      if (this._voiceCheckSaving) return;
      this._voiceCheckSaving = true;
      this._voiceCheckError = "";
      this._render();
      try {
        const result = await this._hass.callWS({ type: "sentient/voice_check", action, ...(runId ? { run_id: runId } : {}) });
        this._voiceCheckReply = { value: result, sensor: this._st("mind")?.attributes?.voice_check };
      } catch (error) {
        this._voiceCheckError = error.message || String(error);
      } finally {
        this._voiceCheckSaving = false;
        this._render();
      }
    }

    _securityEventRows(mind) {
      // one card per visit: events on a camera within a minute of each other (from the integration)
      const covered = this._incidentEvents || new Set();  // already on an incident's card (drawn first)
      const visits = (mind.security_visits || []).filter((v) => !(v.ids || []).some((id) => covered.has(id))).slice(0, 12);
      const feedbackOn = !!mind.security_event_feedback_enabled && !!this._hass.user?.is_admin;
      const canReplay = !!this._hass.user?.is_admin && this._st("guest_mode")?.state !== "on" && !mind.guest_mode;
      this._securityFeedbackReplies ||= new Map();
      for (const key of this._securityFeedbackReplies.keys()) {
        if (!visits.some(v => v.id === key) || !feedbackOn) this._securityFeedbackReplies.delete(key);
      }
      const said = { useful: "good catch", not_useful: "ignored", false_positive: "not a person", cat: "a cat" };
      const zoneName = (z) => String(z).replace(/_/g, " ");
      const time = (t) => t ? new Date(t * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) : "";
      const zoneReply = this._securityZoneReply;
      const summaries = (mind.security_event_feedback_summary || []).map(c => `<div class="r dim"><b class="wrap">${esc(c.camera)} · ${esc(c.reviewed)} EVENTS REVIEWED<small>Good catch: ${esc(c.useful)} · Ignored: ${esc(c.not_useful)} · Not a person: ${esc(c.false_positive + c.cat)}</small>${c.suggestion ? `<small>${esc(c.suggestion)}</small>` : ""}${(c.zones || []).map(z => `<small>${esc(zoneName(z.zone))}: ${esc(z.not_a_person)} marked not a person. Stop listing movement that's only in this zone? Frigate isn't changed.</small>${feedbackOn ? `<button class="btn sm ghost" data-act="securityzonehide" data-id="${esc(c.camera)}" data-text="${esc(z.zone)}">HIDE THIS ZONE</button>` : ""}`).join("")}${zoneReply && zoneReply.camera === c.camera ? `<small role="${zoneReply.error ? "alert" : "status"}">${esc(zoneReply.message)}</small>` : ""}<small>${esc(c.limits)}</small></b></div>`).join("");
      const card = (v) => {
        const ack = this._securityFeedbackReplies.get(v.id);
        const sensor = v.feedback?.value || null;
        const feedback = ack && ack.sensor === sensor ? ack.value : v.feedback;
        if (ack && ack.sensor !== sensor) this._securityFeedbackReplies.delete(v.id);
        const pending = this._securityFeedbackSaving === v.id;
        const error = feedbackOn && this._securityFeedbackError?.id === v.id ? this._securityFeedbackError.message : "";
        const action = (value, label) => `<button class="btn sm ghost" ${pending ? "disabled" : ""} data-act="securityfeedback" data-id="${esc(v.id)}" data-value="${value}">${label}</button>`;
        const when = time(v.start) + (v.end && time(v.end) !== time(v.start) ? "–" + time(v.end) : v.end ? "" : " · NOW");
        const where = (v.zones || []).length ? `In ${v.zones.map(zoneName).join(", ")}` : "Not in a zone";
        const count = (v.ids || []).length > 1 ? ` · ${v.ids.length} events` : "";
        const clipTitle = `${v.camera.replace(/_/g, " ").toUpperCase()} · ${when}`;
        const eventLinks = canReplay ? (v.ids || []).slice(0, 20).map((id, index) =>
          `<button class="btn sm ghost" data-act="eventcontext" data-id="${esc(id)}">${esc(T("REVIEW TIMELINE"))}${(v.ids || []).length > 1 ? " " + (index + 1) : ""}</button>`).join("") : "";

        const pic = v.snapshot ? `<a class="evthumb" data-act="clip" data-kind="picture" data-id="${esc(v.snapshot)}" data-text="${esc(clipTitle)}" aria-label="${esc(T("Show the picture"))}"><img loading="lazy" alt="" src="${esc(v.snapshot)}"></a>` : '<ha-icon icon="mdi:cctv"></ha-icon>';
        const buttons = !feedbackOn ? "" : feedback
          ? `<div>${action("clear", "UNDO")}</div>`
          : `<div>${action("useful", "GOOD CATCH")}${action("false_positive", "NOT A PERSON")}${action("not_useful", "IGNORE")}</div>`;
        return `<div class="r ev">${pic}<b class="wrap">${esc(v.camera.replace(/_/g, " ").toUpperCase())} · ${esc(when)} · ${esc((v.labels || []).join(", ").toUpperCase())}<small>${esc(where)}${esc(count)}</small>${v.analysis ? `<small>AI INFERENCE · ${esc(v.analysis.summary)}</small>` : ""}<details><summary>Evidence and alert reasons</summary>${(v.alerts || []).map(a => `<small>${esc(a.reason)} · ${esc(a.text)}<br>${esc(a.link)}</small>`).join("")}<small>${esc(v.limits)}</small></details>${eventLinks ? ((v.ids || []).length > 4 ? this._fold("event-replay-" + v.id, "REVIEW TIMELINE", eventLinks) : `<div>${eventLinks}</div>`) : ""}${canReplay && (v.ids || []).length > 20 ? `<small>${esc(T("More records were omitted."))}</small>` : ""}${feedback ? `<small role="status">Marked ${esc(said[feedback.value] || feedback.value)}${ack?.incidents ? " · counted as a reviewed false detection" : ""}</small>` : ""}${v.clip ? `<button class="btn sm ghost" data-act="clip" data-id="${esc(v.clip)}" data-visit="${esc(v.id)}" data-text="${esc(clipTitle)}">CLIP</button>` : ""}${buttons}${pending ? '<small role="status">Saving event feedback…</small>' : ""}${error ? `<small role="alert">${esc(error)}</small>` : ""}</b></div>`;
      };
      const marked = (v) => {
        const ack = this._securityFeedbackReplies.get(v.id);
        return ack && ack.sensor === (v.feedback?.value || null) ? !!ack.value : !!v.feedback;
      };
      const open = feedbackOn ? visits.filter(v => !marked(v)) : visits;
      const done = feedbackOn ? visits.filter(marked) : [];
      return open.map(card).join("") + (done.length ? this._fold("visits", `REVIEWED (${done.length})`, done.map(card).join("")) : "") + summaries;
    }

    _fold(key, title, body) {
      // a folded list that stays open or shut when the page redraws
      const open = (this._foldOpen ||= new Set()).has(key);
      return `<details class="evdone"${open ? " open" : ""}><summary data-act="evdone" data-id="${key}">${esc(title)}</summary>${body}</details>`;
    }

    _clearBackgroundReview() {
      clearTimeout(this._backgroundReviewTimer);
      this._backgroundReviewScope = null;
      const target = this.shadowRoot && this._$("backgroundreviewcontent");
      if (target) target.replaceChildren();
    }

    async _backgroundReviewAction(action, token) {
      if (!this._hass.user?.is_admin || this._backgroundReviewBusy) return;
      if (this._st("mind")?.attributes?.guest_mode || this._st("guest_mode")?.state === "on") return;
      if (action === "arm" && !confirmT("Review one existing comparison privately. Its prompt and both answers can contain household information and expire after an hour. No extra AI calls; reviews do not prove accuracy or enable this model.")) return;
      this._clearBackgroundReview();
      this._backgroundReviewBusy = true;
      const scope = this._innerScope().key;
      try {
        const result = await this._hass.callWS({type: "sentient/ai/background_review", action, ...(token ? {token} : {})});
        if (scope !== this._innerScope().key || !this._hass.user?.is_admin) return;
        const status = this._$("backgroundreviewstatus"), content = this._$("backgroundreviewcontent");
        if (!status || !content) return;
        const sample = result.pending;
        const summary = (result.jobs || []).map(row => [trialJobLabel(row.job), T("ACCEPT DRAFT") + ": " + row.accept, T("REJECT") + ": " + row.reject, T("NOT SURE") + ": " + row.unsure].join(" · "));
        status.textContent = [sample?.state === "armed" || sample?.state === "running" || sample?.state === "busy" ? T("CHECK AGAIN") : "", ...summary].filter(Boolean).join("; ");
        if (!sample?.token) return;
        this._backgroundReviewScope = scope;
        const button = (value, label) => `<button class="btn sm ghost" data-act="backgroundreview" data-id="${esc(sample.token)}" data-value="${value}">${esc(T(label))}</button>`;
        if (sample.state === "ready") {
          const pre = document.createElement("pre");
          pre.style.cssText = "white-space:pre-wrap;overflow-wrap:anywhere;max-height:40vh;overflow:auto";
          pre.setAttribute("data-no-i18n", "");
          pre.textContent = sample.prompt + "\n\n" + T("PRIMARY") + "\n" + JSON.stringify(sample.reference, null, 2) + "\n\n" + T("ALTERNATIVE") + "\n" + JSON.stringify(sample.candidate, null, 2);
          content.append(pre);
          const actions = document.createElement("div");
          actions.innerHTML = button("accept", "ACCEPT DRAFT") + button("reject", "REJECT") + button("unsure", "NOT SURE") + button("cancel", "DISMISS");
          content.append(actions);
        } else {
          content.innerHTML = button("cancel", "DISMISS");
        }
        this._backgroundReviewTimer = setTimeout(() => this._clearBackgroundReview(), Math.max(0, Math.min(60000, sample.expires_at * 1000 - Date.now())));
      } catch (error) {
        const status = this._$("backgroundreviewstatus");
        if (status) status.textContent = String(error.message || error);
      } finally {
        this._backgroundReviewBusy = false;
      }
    }

    async _routeCalibration(action, provider) {
      if (!this._hass.user?.is_admin || this._routingCalBusy) return;
      if (action === "run" && !confirmT("Run ONE potentially billable, privacy-safe AI Task calibration request?")) return;
       if (action === "reset_jobs" && !confirmT("Clear alternative-model job penalties and let eligible jobs try it again? This does not run a paid test. The alternative still has to pass the normal reliability checks.")) return;
      const target = this._$("routingcalstatus");
      if (!target) return;
      this._routingCalBusy = true;
      target.textContent = "CHECKING AI PROVIDERS…";
      try {
        const status = await this._hass.callWS({ type: "sentient/ai/routing/calibrate", action, provider });
        const detail = (label, value) => label + " " + value.samples + "/20 sampled" +
          (value.success_rate == null ? " · NOT ENOUGH DATA" : " · " + Math.round(value.success_rate * 100) + "% service success · p95 " + value.p95_ms + " ms");
        const kinds = (status.by_kind_of_job || []).map((k) => `${trialJobLabel(k.job)} on ${k.provider.replace("ai_task.", "")}: ${Math.round(k.completed * 100)}% of ${k.calls}`);
        const trial = status.background_trial;
        const trialRows = (trial?.jobs || []).map((row) => sentence(T("{a}: {b}/{c} valid formats, {d}/{e} decisions agreed, p95 {f} ms"),
          trialJobLabel(row.job), row.valid, row.samples, row.agreed, row.decisions, row.p95_ms));
        const readinessReason = {
          format_failed: "Format, decision or local evidence check failed",
          decision_disagreement: "Format, decision or local evidence check failed",
          guard_failed: "Format, decision or local evidence check failed",
          more_comparisons: "More real comparisons needed",
          missing_checks: "Insufficient independent evidence",
          more_reviews: "More consistent reviews needed",
          not_semantic_proof: "Checked and reviewed, not proven accurate",
        };
        const readiness = (trial?.readiness || []).map(row => sentence(T("{a}: {b}/{c} real comparisons; local checks {d}/{e} original, {f}/{e} alternative; reviews {g}/{h} accepted. {i}"),
          trialJobLabel(row.job), row.samples, row.target, row.primary_passed, row.checks, row.candidate_passed, row.accepted, row.reviewed,
          T(readinessReason[row.reason] || "Insufficient independent evidence")));
        // Per-family receipts are only populated when an actual dispatch
        // was attributed. Do not infer which older aggregate calls belonged
        // to a job, or report trial traffic as avoided provider calls.
        const usageRows = Object.entries(status.routing_usage?.by_job || {}).flatMap(([job, usage]) => {
          const recent = usage?.last_7_days, today = usage?.today;
          if (!recent || !today || !(recent.replaced || recent.trial_calls)) return [];
          return [trialJobLabel(job) + ": " + sentence(T("Usual AI requests replaced: {a} today, {b} in 7 days ({c} zero-estimate); {d} extra trial calls in 7 days. Billing unknown."),
            today.replaced, recent.replaced, recent.zero_estimate_replacements, recent.trial_calls)];
        });
        const coverage = status.routing_usage?.last_7_days;
        const coverageText = coverage && (coverage.ordinary_trial_family || coverage.ordinary_media || coverage.ordinary_other) ?
          " · " + sentence(T("Ordinary AI responses in 7 days: {a} trial-family text, {b} media, {c} other; {d} trial-family responses without an active trial profile."),
            coverage.ordinary_trial_family || 0, coverage.ordinary_media || 0, coverage.ordinary_other || 0,
            coverage.ordinary_without_trial_profile || 0) : "";
        const recordedRows = Object.entries(trial?.opportunities?.today || {}).flatMap(([job, row]) =>
          row.deterministic_dispatched ? [sentence(T("{a}: {b}/{c} recorded-output comparisons matched today ({d} dispatched; learning only)."),
            trialJobLabel(job), row.deterministic_matched || 0, row.deterministic_results || 0, row.deterministic_dispatched)] : []);
        const trialText = trial?.enabled ? " · " + T("Background AI is learning only; its answers are not used.") + ` ${trial.budget_dispatches_today ?? trial.attempts_today}/${trial.daily_limit || "∞"}` +
          (trialRows.length ? " " + trialRows.join("; ") : "") +
          (recordedRows.length ? " · " + recordedRows.join(" · ") : "") +
          (readiness.length ? " · " + readiness.join(" · ") : "") : "";
        target.textContent = (status.job_penalties_reset ? "ALTERNATIVE JOB PENALTIES RESET · " : "") +
          detail("PRIMARY", status.primary) + " | " + detail("ALTERNATIVE", status.alternative) +
          (kinds.length ? " · BY KIND OF JOB: " + kinds.join("; ") : "") +
          " · Pricing and answer quality require separate verification." + trialText + coverageText +
          (usageRows.length ? " · " + usageRows.join(" · ") : "");
      } catch (error) {
        target.textContent = "CALIBRATION FAILED · " + String(error.message || error);
      } finally {
        this._routingCalBusy = false;
      }
    }

    async _routeFixtureAction(action) {
      if (!this._hass.user?.is_admin || this._routingCalBusy) return;
      const select = this._$("routefixture"), target = this._$("routefixturestatus");
      if (!select || !target) return;
      const run = this.shadowRoot.querySelector('[data-act="routefixturerun"]');
      const chosen = select.value;
      if (action === "fixture_run" && (!chosen || !run || run.disabled)) return;
      this._routingCalBusy = true;
      if (run) run.disabled = true;
      select.disabled = true;
      target.textContent = T("CHECKING…");
      try {
        const reply = await this._hass.callWS({type: "sentient/ai/routing/calibrate", action,
          provider: "alternative", ...(action === "fixture_run" ? {fixture_id: chosen} : {})});
        const lab = reply.fixture_lab;
        if (!lab?.enabled) {
          target.textContent = T("REPLAY UNAVAILABLE");
          return;
        }
        const fixtures = Array.isArray(lab.fixtures) ? lab.fixtures : [];
        select.replaceChildren(new Option(T("None selected"), ""));
        for (const f of fixtures) {
          if (typeof f.id !== "string" || typeof f.label !== "string") continue;
          const mark = f.passed === true ? " ✓" : f.status === "failed" ? " ✕" : "";
          select.add(new Option(T(f.label) + mark, f.id));
        }
        if (fixtures.some(f => f.id === chosen)) select.value = chosen;
        select.disabled = false;
        select.onchange = () => { if (run) run.disabled = this._routingCalBusy || !select.value; };
        const passed = fixtures.filter(f => f.passed === true).length;
        const state = reply.fixture_run?.status;
        const result = state === "passed" ? T("DONE") : state === "failed" ? T("CHECK FAILED")
          : state ? T("Not verified") : "";
        target.textContent = (result ? result + " · " : "") + passed + "/" + fixtures.length + " " + T("checks passed")
          + " · " + T("These tests use made-up examples. Household improvements are unverified.");
      } catch (error) {
        target.textContent = T("CALIBRATION FAILED ·") + " " + String(error.message || error);
      } finally {
        this._routingCalBusy = false;
        if (run) run.disabled = select.disabled || !select.value;
      }
    }

    _routeReviewRows() {
      const result = this._routeReview;
      const button = (action, label, id = "") => `<button class="btn sm ghost" ${this._routeReviewBusy ? "disabled" : ""} data-act="routereview" data-value="${action}" data-id="${esc(id)}">${label}</button>`;
      const names = (route, direction) => (direction === "reverse" ? [...route].reverse() : route)
        .map(id => this._hass.states?.[id]?.attributes?.friendly_name || id);
      const stamp = value => new Date(value).toLocaleString(this._hass.locale?.language, {timeZone:this._hass.config?.time_zone, timeZoneName:"short"});
      const observations = row => `<small>${names(result.route, row.direction).map((name, index) => `${esc(name)} · ${esc(stamp(row.times[index]))}`).join(" → ")}</small>
        <small>${esc(row.seconds.join(" s / "))} s</small><small>${esc(sentence("Camera detection ended {a} · Count changed {b}", stamp(row.event_end), row.count_times.map(stamp).join(" / ")))}</small>
        <small>${esc(sentence("Checked window {a}", row.window.map(stamp).join(" – ")))}</small>`;
      const candidate = result?.candidate;
      return `<div class="r"><ha-icon icon="mdi:map-marker-path"></ha-icon><b class="wrap">Route timing review
        <small>Review one configured route using retained records from the last ten minutes. Requires Recorder history for both exposed contacts, the camera, its person-count sensor and detection switch. Timing cannot establish passage or identity. Reviews do not change alerts.</small>
        ${button("scan", "CHECK ROUTE")} ${button("clear", "CLEAR REVIEWS")}
        ${result?.reason ? `<small role="status">${esc(result.reason)}</small>` : ""}
        ${candidate ? `<small>Detection was enabled and the recorded person count matched.</small>${observations(candidate)}${button("confirm", "CONFIRM OBSERVATIONS", candidate.token)} ${button("reject", "REJECT", candidate.token)}` : ""}
        ${result?.directions ? Object.entries(result.directions).map(([direction, data]) => `<details><summary>${esc(names(result.route, direction).join(" → "))} · ${esc(sentence("Reviewed examples: {a}", data.count))}</summary>
          ${data.median_seconds ? `<small>${esc(sentence("Median reviewed timing: {a}", data.median_seconds.join(" s / ") + " s"))}</small>` : ""}${data.examples.map(row => `<small>${row.accepted ? "Confirmed" : "Rejected"}</small>${observations(row)}${row.accepted ? button("correct", "REJECT", row.id) : ""} ${button("undo", "UNDO", row.id)}`).join("")}</details>`).join("") : ""}
        ${this._routeReviewError ? `<small role="status">${esc(this._routeReviewError)}</small>` : ""}</b></div>`;
    }

    async _routeReviewAction(action, id) {
      if (!this._hass.user?.is_admin || this._routeReviewBusy) return;
      if (this._st("mind")?.attributes?.guest_mode || this._st("guest_mode")?.state === "on") return;
      if (action === "clear" && !window.confirm("Clear all route timing reviews?")) return;
      const user = this._hass.user.id;
      this._routeReviewUser = user;
      this._routeReviewBusy = true;
      this._routeReviewError = null;
      this._render();
      const call = (action, id) => this._hass.callWS({type:"sentient/security/route_review", action, ...(id ? {id_or_token:id} : {})});
      let saved = false;
      try {
        if (action !== "scan") { await call(action, id); saved = true; }
        if (action === "clear") {
          this._routeReview = {reason:"Route reviews cleared."};
          return;
        }
        const result = await call("scan");
        if (this._hass.user?.id === user) this._routeReview = result;
      } catch (error) {
        this._routeReview = null;
        this._routeReviewError = (saved ? "Review saved. Refresh failed. " : "") + String(error.message || error);
      } finally {
        this._routeReviewBusy = false;
        this._render();
      }
    }

    async _incidentReview(id, outcome) {
      if (!this._hass.user?.is_admin || !id || this._incidentReviewSaving) return;
      this._incidentReviewSaving = id;
      try {
        await this._hass.callWS({ type: "sentient/security/incident/review", incident_id: id, outcome });
        this._incidentReviewReply = { id, message: outcome === "clear" ? "REVIEW TAKEN BACK" : "THANKS · THIS HELPS IT LEARN · NO ALERT RULES CHANGED" };
      } catch (error) {
        this._incidentReviewReply = { id, message: "REVIEW FAILED · " + String(error.message || error) };
      } finally {
        this._incidentReviewSaving = null;
        this._render();
      }
    }

    async _securityFeedback(id, value) {
      if (this._securityFeedbackSaving || !this._hass.user?.is_admin || !this._st("mind")?.attributes?.security_event_feedback_enabled) return;
      this._securityFeedbackSaving = id;
      this._securityFeedbackError = null;
      this._render();
      try {
        const visit = (this._mindDetails?.security_visits || this._st("mind")?.attributes?.security_visits || []).find(v => v.id === id);
        const result = await this._hass.callWS({ type: "sentient/security/event/feedback", event_id: id, value,
          event_ids: (visit?.ids || [id]).slice(0, 50) });
        this._securityFeedbackReplies ||= new Map();
        this._securityFeedbackReplies.set(id, { value: result.feedback, sensor: visit?.feedback?.value || null,
          incidents: result.incidents_reviewed || 0 });
      } catch (error) {
        this._securityFeedbackError = { id, message: error.message || String(error) };
      } finally {
        this._securityFeedbackSaving = null;
        this._render();
      }
    }

    // where the voice went wrong this week, by plain rules: the measure a change to Sentient should improve
    _reliabilityCard(rel) {
      const when = (t) => t ? new Date(t).toLocaleString(LOCALE, { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "";
      const rate = rel.clean_rate == null ? "" : esc(sentence("{a}% WITHOUT A PROBLEM", Math.round(rel.clean_rate * 100)));
      const counts = (rel.counts || []).map((c) => `${esc(c.label)} (${esc(c.count)})`).join(" · ");
      const head = rel.turns
        ? `<div class="r"><ha-icon icon="mdi:check-decagram-outline"></ha-icon><b class="wrap">${esc(sentence(rel.turns === 1 ? "{a} voice turn in {b} days" : "{a} voice turns in {b} days", rel.turns, rel.days))} · ${esc(sentence("{a} without a problem", rel.clean_turns))}${counts ? `<small>${counts}</small>` : ""}</b><u>${rate}</u></div>`
        : '<div class="e">NO VOICE TURNS CHECKED YET · ASK SENTIENT SOMETHING</div>';
      const rows = (rel.recent || []).map((r) => `<div class="r warn"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><b class="wrap">${esc(r.asked)}<small>${esc(r.problems.map((p) => p.label).join(" · "))}</small><details><summary>What happened</summary><small>SAID · ${esc(r.said)}</small><small>TOOLS · ${esc((r.tools || []).join(", ") || "none")}</small>${r.problems.map((p) => `<small>${esc(p.label)} · ${esc(p.detail)}</small>`).join("")}</details></b><u>${when(r.time)}${r.room ? " · " + esc(r.room).toUpperCase() : ""}</u></div>`).join("");
      const clear = this._hass.user?.is_admin && (rel.recent || []).length ? `<div class="row lh"><button class="btn sm ghost" data-act="reliabilityclear"><ha-icon icon="mdi:delete-outline"></ha-icon> CLEAR</button></div>` : "";
      return this._h("WHERE THE VOICE WENT WRONG", (rel.recent || []).length ? String(rel.recent.length) : "") + head + this._writeupRows() + rows + clear;
    }

    _voiceReplay(cases) {
      if (!cases) return "";
      const review = (kind, verdict, label) => `<button class="btn sm ghost" data-act="voicereplay"
        data-id="${esc(kind)}" data-value="${verdict}">${esc(T(label))}</button>`;
      const score = (result) => `${result.passed}/${result.total} · ${esc(sentence("{a} false flags, {b} missed faults", result.false_flags, result.missed))}`;
      const names = { claimed_done: "Said it was done, but nothing was done", no_evidence: "Answered about the past without looking",
        tool_failed: "A tool failed", offered_impossible: "Offered something no device can do" };
      const rows = cases.map((c) => `<div class="r"><ha-icon icon="mdi:clipboard-check-outline"></ha-icon><b class="wrap">${esc(T(names[c.kind] || ""))}
        ${c.before ? `<small>${esc(T("Before replay checks"))} · ${score(c.before)}</small>
          <small>${esc(T("With replay checks"))} · ${score(c.after)}</small>` : ""}
        ${c.review ? `<small>${esc(T(c.review === "confirmed" ? "Confirmed fault" : "False alarm"))}</small>` : ""}
        <span class="row">${review(c.kind, "confirmed", "Confirmed fault")}${review(c.kind, "false_alarm", "False alarm")}</span></b></div>`).join("");
      return this._h(esc(T("Local voice replay")), "") + (rows || `<div class="e">${esc(T("No cases to review yet"))}</div>`)
        + `<small>${esc(T("These tests use made-up examples. Household improvements are unverified."))}</small>`;
    }

    async _voiceReplayReview(kind, verdict) {
      if (!this._hass.user?.is_admin || !this._mindDetails || this._voiceReviewBusy) return;
      const scope = this._mindDetails;
      this._voiceReviewBusy = true;
      try {
        const cases = await this._hass.callWS({ type: "sentient/reliability/review", case: kind, verdict });
        if (this._mindDetails === scope) scope.voice_replay = cases;
      } catch (err) {
        this._status(err.message || T("Not verified"), "warn");
      } finally {
        this._voiceReviewBusy = false;
        this._render();
      }
    }

    // faults nothing in Settings can put right, each with its evidence and a suggested change to copy
    _writeupRows() {
      if (!this._hass.user?.is_admin || !(this._writeups || []).length) return "";
      return this._writeups.map((w) => `<div class="r warn"><ha-icon icon="mdi:file-document-edit-outline"></ha-icon><b class="wrap"><span data-no-i18n>${esc(w.title)}</span><small>${esc(T("Written up, with a suggested fix"))}</small><details><summary>${esc(T("Read it"))}</summary><pre style="white-space:pre-wrap;user-select:text;margin:6px 0;font-size:12px" data-no-i18n>${esc(w.text)}</pre></details><span class="row"><button class="btn sm" data-act="writeupcopy" data-id="${esc(w.id)}"><ha-icon icon="mdi:content-copy"></ha-icon> ${esc(T("COPY"))}</button><button class="btn sm ghost" data-act="writeupdismiss" data-id="${esc(w.id)}">${esc(T("DISMISS"))}</button></span></b></div>`).join("");
    }

    async _writeupCopy(button) {
      const item = (this._writeups || []).find((w) => w.id === button.dataset.id);
      if (!item) return;
      const pre = button.closest(".r")?.querySelector("pre");
      try {
        await navigator.clipboard.writeText(item.text);
        button.textContent = T("COPIED");
      } catch (_err) { // no clipboard over plain http: open it with the words selected
        if (!pre) return;
        pre.closest("details").open = true;
        const range = document.createRange();
        range.selectNodeContents(pre);
        const chosen = this.shadowRoot.getSelection ? this.shadowRoot.getSelection() : window.getSelection();
        chosen.removeAllRanges();
        chosen.addRange(range);
      }
    }

    async _writeupDismiss(id) {
      try { await this._hass.callWS({ type: "sentient/writeups/dismiss", item: id }); } catch (_err) { /* already gone */ }
      this._writeups = (this._writeups || []).filter((w) => w.id !== id);
      this._render();
    }

    // Only same-question, independently graded tests in two retained versions are compared.
    _pairedSelfTest(paired) {
      const counts = sentence(T("{a} matched · {b} comparable · {c} unverified (need {d})"),
        paired.matched_questions ?? 0, paired.comparable_pairs ?? 0, paired.unverified_pairs ?? 0, paired.minimum_pairs ?? "—");
      const versions = paired.before_version && paired.after_version
        ? `<small data-no-i18n>${esc(paired.before_version)} → ${esc(paired.after_version)}</small>` : "";
      const evidence = paired.measured === true
        ? sentence(T("{a} passed before · {b} passed after · {c} improved · {d} regressed"),
          paired.before_passed, paired.after_passed, paired.improved_pairs, paired.regressed_pairs)
        : T("More real comparisons needed");
      return this._h(T("Paired self-test evidence"), "") +
        `<div class="r"><ha-icon icon="mdi:clipboard-check-outline"></ha-icon><b class="wrap">${esc(counts)}${versions}<small>${esc(evidence)}</small><small>${esc(T("Compares the same questions across versions; not proof of learning or general accuracy."))}</small></b></div>`;
    }

    // the overnight question set: last night's score, each question, and how the score has moved
    _questionsCard(quiz) {
      const when = (t) => t ? new Date(t).toLocaleString(LOCALE, { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "";
      const notVerified = (count) => sentence("{a} not verified", count);
      const trend = (quiz.history || []).slice(-14).map((h) => h.total ? Math.round(h.right / h.total * 100) + "%" : "").filter(Boolean).join(" · ");
      const rows = (quiz.results || []).map((r) => {
        const unverified = !r.right && r.outcome === "unverified_evidence";
        return `<div class="r${r.right || unverified ? "" : " warn"}"><ha-icon icon="${r.right ? "mdi:check" : unverified ? "mdi:help-circle-outline" : "mdi:close"}"></ha-icon><b class="wrap">${esc(r.question)}<details><summary>${r.right ? "All good" : unverified ? "Not verified" : "CHECK FAILED"}</summary><small>SAID · ${esc(r.answer)}</small><small>EXPECTED · ${esc(r.expected)}</small>${r.outcome ? `<small>Why · ${esc(r.outcome.replaceAll("_", " "))}</small>` : ""}${Object.entries(r.tool_errors || {}).map(([tool, reason]) => `<small>${esc(tool)} · ${esc(String(reason).replaceAll("_", " "))}</small>`).join("")}<small>TOOLS · ${esc((r.tools || []).join(", ") || "none")}${r.ms != null ? " · " + esc(r.ms) + " ms" : ""}</small></details></b><u>${esc(String(r.kind || "").toUpperCase())}</u></div>`;
      }).join("");
      return this._h("HOUSEHOLD QUESTIONS", `${quiz.right} OF ${quiz.total}`)
        + `<div class="r"><ha-icon icon="mdi:clipboard-check-outline"></ha-icon><b class="wrap">${esc(quiz.right)} of ${esc(quiz.total)} right${quiz.unverified ? `<small>${esc(notVerified(quiz.unverified))}</small>` : ""}${trend ? `<small>RECENT RUNS · ${esc(trend)}</small>` : ""}</b><u>${when(quiz.time)}</u></div>`
        + this._fold("quiz", `EACH QUESTION (${(quiz.results || []).length})`, rows);
    }

    async _reliabilityClear() {
      if (!this._hass.user?.is_admin) return;
      try {
        await this._hass.callWS({ type: "sentient/reliability/clear" });
        this._mindDetailsStamp = null;
        this._mindDetails = null;
      } catch (_err) { /* shown on the next refresh */ }
      this._render();
    }

    async _securityZoneHide(camera, zone) {
      if (!this._hass.user?.is_admin || !camera || !zone || this._securityZoneSaving) return;
      this._securityZoneSaving = true;
      try {
        await this._hass.callWS({ type: "sentient/security/zone/hide", camera, zone, hide: true });
        this._securityZoneReply = { camera, message: `${zone.replace(/_/g, " ")} hidden. List it again from Settings → Camera security.` };
      } catch (error) {
        this._securityZoneReply = { camera, error: true, message: "COULDN'T HIDE THE ZONE · " + String(error.message || error) };
      } finally {
        this._securityZoneSaving = false;
        this._render();
      }
    }

    // ---------- events ----------
    async _dashEdit(what) {
      const say = this._$("dashsay");
      if (say) say.textContent = "";
      try {
        const module = await import("./sentient-dashboard-editors.js");
        const changed = await module.openEditor(this._hass, what, this.shadowRoot);
        if (changed && say) say.textContent = "Saved. The dashboard updates by itself.";
      } catch {
        if (say) say.textContent = "Could not open the editor.";
      }
    }
    _click(ev) {
      const el = ev.target.closest("[data-act]");
      if (!el) {
        const cut = ev.target.closest(".card.peek");  // anywhere on a card that's cut short opens it
        if (cut && !ev.target.closest("a,button,input,select,textarea,summary,label")) this._cardOpen(cut.id);
        return;
      }
      const { act, id, text } = el.dataset;
      if (act === "dashedit") {  // from Settings → This page: the dashboard's tiles and groups
        this._dashEdit(el.dataset.what);
        return;
      }
      if (act === "layoutstart") {  // from Settings → This page
        if (!this._hass.user?.is_admin) return;
        this._layoutEdit = true;
        this._fitSoon();
        this._show("overview", true);
        return;
      }
      if (act.startsWith("layout")) { this._layoutAction(act, id, el.dataset.dir); return; }
      if (act === "jump") { this._jump(id); return; }
      if (act === "checkupdates") this._checkUpdates();
      else if (act === "clip") {
        const key = el.dataset.secEvent;
        if (!key || [...(this._secMedia?.values() || [])].some(row => row.key === key && row.clip === id)) {
          this._openClip(id, text, el.dataset.kind, el.dataset.visit);
          if (key && this._visualPlayback) this._visualPlayback.securityEventKey = key;
        }
      }
      else if (act === "clipclose") this._closeClip();
      else if (act === "frigatelabels") this._loadFrigateLabels();
      else if (act === "securityfeedback") this._securityFeedback(id, el.dataset.value);
      else if (act === "securityzonehide") this._securityZoneHide(id, text);
      else if (act === "reliabilityclear") this._reliabilityClear();
      else if (act === "voicereplay") this._voiceReplayReview(id, el.dataset.value);
      else if (act === "visualreview") this._visualStateReview(id, el.dataset.value);
      else if (act === "visualsearch" || act === "visualplay") this._runVisualSearch(act === "visualplay" ? id : null);
      else if (act === "housescenario" || act === "houseobserved") this._runHouseScenario(act === "houseobserved" ? id : null);
      else if (act === "writeupcopy") this._writeupCopy(el);
      else if (act === "writeupdismiss") this._writeupDismiss(el.dataset.id);
      else if (act === "evdone") {  // the click comes before the toggle
        const open = (this._foldOpen ||= new Set());
        if (el.parentElement?.open) open.delete(id); else open.add(id);
      }
      else if (act === "incidentreview") this._incidentReview(id, el.dataset.value);
      else if (act === "incidentcontext" || act === "tlcontext") this._openTimelineContext(id, act === "incidentcontext", false, el.dataset.value);
      else if (act === "eventcontext") this._openTimelineContext(id, false, false, null, true);
      else if (act === "tlcontextback") this._closeTimelineContext();
      else if (act === "taskcontext") this._openTimelineContext(id, false, true);
      else if (act === "routereview") this._routeReviewAction(el.dataset.value, id);
      else if (act === "backgroundreview") this._backgroundReviewAction(el.dataset.value, id);
      else if (act === "routecal" || act === "routecalstatus" || act === "routecalreset")
        this._routeCalibration(act === "routecal" ? "run" : act === "routecalreset" ? "reset_jobs" : "status", el.dataset.provider || "alternative");
      else if (act === "routefixturestatus" || act === "routefixturerun")
        this._routeFixtureAction(act === "routefixturerun" ? "fixture_run" : "fixture_status");
      else if (act === "refreshpanel") window.location.reload();
      else if (act === "voicecheck") {
        this._voiceCheckAction(id, el.dataset.run);
      }
      else if (act === "forget") this._call("forget", { what: id }, `Forget: ${text}?`);
      else if (act === "cancel") this._call("cancel_watch", { what: id }, `Stop: ${text}?`);
      else if (act === "wonderask") this._call("wonder", { ask_now: true });
      else if (act === "lasthour") this._lastHour();
      else if (act === "openmind") this._show("mind", true);
      else if (act === "mckeep") { const keep = el.dataset.keep || null; if (keep || confirmT("Keep both as they are?")) this._hass.callWS({ type: "sentient/memory/resolve", pair: id, keep }).then(() => { this._innerAt = 0; this._loadInner(); }); }
      else if (act === "unwatch") this._hass.callWS({ type: "sentient/notice/unwatch", entity_id: id }).then(() => { this._innerAt = 0; this._loadInner(); });
      else if (act === "innerno") this._hass.callWS({ type: "sentient/inner/dismiss", key: id }).then(() => { this._innerAt = 0; this._loadInner(); });
      else if (act === "livecam") { this._liveCam = id; this._liveFollow = false; this._render(); }
      else if (act === "livesmooth") {
        try {
          const list = JSON.parse(localStorage.getItem("sentient-live-smooth") || "[]");
          const auto = JSON.parse(localStorage.getItem("sentient-live-auto") || "[]");
          const picture = JSON.parse(localStorage.getItem("sentient-live-picture") || "[]");
          const isNest = this._hass.entities?.[id]?.platform === "nest";
          const on = list.includes(id) || auto.includes(id) || (isNest && !picture.includes(id));
          localStorage.setItem("sentient-live-smooth", JSON.stringify(on ? list.filter((x) => x !== id) : [...list, id]));
          localStorage.setItem("sentient-live-auto", JSON.stringify(auto.filter((x) => x !== id)));
          localStorage.setItem("sentient-live-picture", JSON.stringify(isNest && on ? [...picture.filter((x) => x !== id), id] : picture.filter((x) => x !== id)));
        } catch (e) { /* storage off: stays on the picture stream */ }
        this._render();
      }
      else if (act === "livefollow") { this._liveFollow = this._liveFollow === false ? true : false; this._render(); }
      else if (act === "sectlh") { this._tlHours = +id; this._render(); }
      else if (act === "secsnap") {
        const selected = this._view === "security" && this._secMedia?.get(id);
        if (selected) this._secPreviewFrom = [el.closest("#snaps") ? "snaps" : "sectl", id];
        this._secSnap = selected ? selected.id : null;
        this._secSnapKey = selected ? selected.key : null;
        this._render();
        const preview = this._$("sectl").querySelector(".snapbig");
        if (preview) {
          preview.querySelector("button").focus({ preventScroll: true });
          this._point(preview);
        } else if (this._secPreviewFrom) {
          const [card, opener] = this._secPreviewFrom;
          this._secPreviewFrom = null;
          [...this._$(card).querySelectorAll("[data-act=secsnap]")]
            .find(button => button.dataset.id === opener)?.focus();
        }
      }
      else if (act === "taskstart") this._loadTaskInbox("start");
      else if (act === "taskinvestigate") {
        const room = this._$("taskroom")?.value.trim();
        if (room) this._loadTaskInbox("investigate", null, room);
      }
      else if (act === "taskbackground") {
        const subject = this._$("taskdevice")?.value.trim();
        const hours = Number(this._$("taskhours")?.value || 1);
        if (id === "electricity" || subject) this._loadTaskInbox("background", null, null,
          { question: id, hours, ...(["availability", "availability_history"].includes(id) && { subject }) });
      }
      else if (act === "taskresume") this._loadTaskInbox("resume", id);
      else if (act === "taskcancel") this._loadTaskInbox("cancel", id);
      else if (act === "taskdismiss") this._loadTaskInbox("dismiss", id);
      else if (act === "heatenergy") {
        this._hass.callWS({ type: "sentient/heating/energy_comparison" }).then(
          (value) => { this._heatEnergy = value; this._drawHeat(); },
          (err) => { this._heatEnergy = { status: err.message || String(err) }; this._drawHeat(); });
      }
      else if (act === "prognew") this._editProg(null);
      else if (act === "progsug") { const p = ((this._heat || {}).suggested || [])[+id]; if (p) this._hass.callWS({ type: "sentient/heating/programme/save", programme: { ...p, name: p.name.replace(" (suggested)", "") } }).then(() => { this._heatAt = 0; this._loadHeat(); }, (e) => window.alert(e.message || String(e))); }
      else if (act === "progsugedit") { const p = ((this._heat || {}).suggested || [])[+id]; if (p) this._editProg({ ...p, name: p.name.replace(" (suggested)", ""), id: undefined }); }
      else if (act === "progedit") this._editProg(((this._heat || {}).programmes || []).find((p) => p.id === id));
      else if (act === "progcancel") { this._heatEdit = false; this._drawHeat(); }
      else if (act === "progsave") this._saveProg(id);
      else if (act === "progaddper") { const ps = this._progDraft.periods, last = ps[ps.length - 1]; ps.push({ on: last ? last.off : "06:00", off: last ? (String((+last.off.slice(0, 2) + 2) % 24).padStart(2, "0") + last.off.slice(2)) : "09:00", temp: last ? last.temp : 21 }); this._progRedraw(); }
      else if (act === "progrmper") { this._progDraft.periods.splice(+id, 1); this._progRedraw(); }
      else if (act === "progdays") { const D = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]; this._progDraft.days = id === "wk" ? D.slice(0, 5) : id === "we" ? ["sat", "sun"] : D; this._progRedraw(); }
      else if (act === "progdel") { if (confirmT("Delete this heating schedule?")) this._hass.callWS({ type: "sentient/heating/programme/delete", programme_id: id }).then(() => { this._heatAt = 0; this._loadHeat(); }); }
      else if (act === "progonoff") { const p = ((this._heat || {}).programmes || []).find((x) => x.id === id); if (p) this._hass.callWS({ type: "sentient/heating/programme/save", programme_id: id, programme: { ...p, enabled: !p.enabled } }).then(() => { this._heatAt = 0; this._loadHeat(); }, (e) => window.alert(e.message || String(e))); }
      else if (act === "heatzones") this._openHeatZones(false);
      else if (act === "roomlights") this._hass.callService("light", "turn_off", {}, { area_id: id }).then(() => { this._glAt = 0; setTimeout(() => this._loadGlance(), 800); }, (e) => window.alert(e.message || e));
      else if (act === "heatzsave") this._saveHeatZones();
      else if (act === "heatdel") { if (confirmT("Delete this heating time?")) this._hass.callWS({ type: "sentient/items/delete", kind: "heating", item_id: id }).then(() => { this._heatAt = 0; this._loadHeat(); }); }
      else if (act === "heatonoff") {
        const x = ((this._heat || {}).schedules || []).find((i) => i.id === id);
        if (x) this._hass.callWS({ type: "sentient/heating/save", item_id: id, entity_id: x.entity_id, time: x.time, days: x.days, temperature: x.temperature, enabled: !x.enabled }).then(() => { this._heatAt = 0; this._loadHeat(); });
      }
      else if (act === "bksave") this._hass.callWS({ type: "sentient/backups/save" }).then((r) => { this._$("bkmsg").textContent = `Saved ${r.name}.`; this._loadBackups(); }, (e) => { this._$("bkmsg").textContent = e.message || String(e); });
      else if (act === "bkrestore") {
        if (!confirmT(`Restore ${id}? It adds to what's here and doesn't delete anything.`)) return;
        this._hass.callWS({ type: "sentient/backups/restore", name: id, settings: this._$("bkset").checked }).then((res) => {
          this._$("bkmsg").textContent = "Restored: " + Object.entries(res).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ") + ".";
          this._loadMemories(); this._loadSpots(); this._loadMotion(); this._loadShortcuts();
        }, (e) => { this._$("bkmsg").textContent = e.message || String(e); });
      }
      else if (act === "newseen") {
        this._new = [];
        this._render();
        this._hass.callWS({ type: "sentient/whats_new/seen" }).catch(() => {});
      }
      else if (act === "propyes" || act === "propno") {
        (this._propDone = this._propDone || new Set()).add(id);
        this._render();
        this._hass.callWS({ type: "sentient/proposal", proposal: id, accept: act === "propyes" }).catch(() => {});
      }
      else if (act === "sugyes" || act === "sugno") {
        this._sug = (this._sug || []).filter((s) => s.id !== id);
        this._render();
        this._hass.callWS({ type: "sentient/suggestions/act", suggestion: id, accept: act === "sugyes" }).catch(() => {});
      }
      else if (act === "restyle") { this._restyle = this._restyle === text ? null : text; this._render(); }
      else if (act === "restylex") { this._restyle = null; this._render(); }
      else if (act === "restyleset") this._restyleSave(text, id);
      else if (act === "wonderx") this._call("wonder", { dismiss: text });
      else if (act === "fux") this._call("cancel_follow_up", { about: id }, `Stop checking: ${text}?`);
      else if (act === "adopt") this._call("adopt_routine", { routine: id }, text);
      else if (act === "unadopt") this._call("adopt_routine", { routine: id, adopt: false }, `Stop doing this for you?\n\n${text}`).then(() => this._loadItems("schedules"));
      else if (act === "unlearnq") this._loadMutes(false, { unlearn: id });
      else if (act === "unlearn") this._call("forget_routine", { routine: id }, `Delete this for good? It won't be learned or offered again.\n\n${text}`);
      else if (act === "unforget") this._call("forget_routine", { restore: true }, text);
      else if (act === "memkind") { this._find = id; this._openTabPage("memories"); }
      else if (act === "goto") {
        if (TAB_OF[id]) { this._show(TAB_OF[id], true); this._openTabPage(id); }
        else {
          // the page is chosen after switching tabs: coming from another tab, _show opens Settings on its front page
          this._show("settings", true);
          this._group = id;
          if (this._settings) { this._drawSide(); this._drawBody(); }
        }
      }
      else if (act === "hdupe") {
        if (!confirmT(`Disable the empty copy of ${el.dataset.name || "this device"}? It has no entities, so nothing stops working, and Home Assistant keeps it disabled even when its integration reloads. Undo from its device page.`)) return;
        this._hass.callWS({ type: "sentient/health/disable_copy", device_id: id }).then(() => { const row = el.closest(".r"); if (row) row.remove(); }, (e) => window.alert(e.message || String(e)));
      }
      else if (act === "brainclear") {
        const what = id === "ledger" ? "every recorded change in the house ledger" : "everything it has learned (expectations, beliefs, reactions, saved AI answers)";
        if (!confirmT(`Clear ${what}? This can't be undone.`)) return;
        this._hass.callWS({ type: "sentient/brain/clear", what: id }).then(() => { this._innerAt = 0; this._loadInner(); }, (e) => window.alert(e.message || String(e)));
      }
      else if (act === "hclear") {
        el.disabled = true;
        this._hass.callWS({ type: "sentient/health/dismiss", key: id }).then(
          () => { const row = el.closest(".r"); if (row) row.remove(); },
          (e) => { el.disabled = false; window.alert(e.message || String(e)); });
      }
      else if (act === "hignore") {
        const name = el.dataset.name || "this device";
        if (!confirmT(`Stop flagging ${name}? It goes on House health's ignore list; take it off again in Settings → House health.`)) return;
        el.disabled = true;
        this._hass.callWS({ type: "sentient/health/ignore", device_id: id }).then(
          (res) => {
            if (this._settings && res.health_ignore) this._settings.data.health_ignore = res.health_ignore;
            const row = el.closest(".r");
            if (row) row.remove();
          },
          (e) => { el.disabled = false; window.alert(e.message || String(e)); });
      }
      else if (act === "homemenu") {
        const menu = this._menus(this._pages()).find((m) => m[1] === id);
        const first = menu && menu[4].find((x) => this._pages()[x]);
        if (first) { if (!this._openMenus) this._openMenus = new Set(); this._openMenus.clear(); this._openMenus.add(id); this._group = first; this._drawSide(); this._drawBody(); if (this._phone()) this._$("body").scrollIntoView({ behavior: "smooth", block: "start" }); }
      }
      else if (act === "hometab") this._show(id, true);
      else if (act === "tabpage") { if (this._dirty && !confirmT("Leave without saving your changes?")) return; this._dirty = false; this._openTabPage(id); }
      else if (act === "foldopen") this._cardOpen(id);
      else if (act === "foldclose") this._cardClose();
      else if (act === "tabpageclose") { if (this._dirty && !confirmT("Leave without saving your changes?")) return; this._dirty = false; this._closeTabPage(); }
      else if (act === "shistall") { this._shistAll = true; const box = this.shadowRoot.getElementById("shist"); if (box) box.innerHTML = this._historyRows(); }
      else if (act === "sundo") {
        el.disabled = true;
        this._hass.callWS({ type: "sentient/settings/undo", change: Number(id) }).then(async (res) => {
          this._shist = undefined;
          this._settings = await this._hass.callWS({ type: "sentient/settings", language: this._hass.language });
          const labels = this._settings.labels || {};
          if (res.skipped && res.skipped.length) window.alert(`${T("Changed again since, so left as they are:")} ${res.skipped.map((k) => labels[k] || k.replaceAll("_", " ")).join(", ")}`);
          this._drawSide(); this._drawBody();
        }).catch((e) => { el.disabled = false; this._drawBody(); window.alert(e.message || String(e)); });
      }
      else if (act === "wizard") this._openWizard();
      else if (act === "wizback") this._wizGo(this._wiz.i - 1);
      else if (act === "wiznext") this._wizNext();
      else if (act === "wizquick") this._wizQuick();
      else if (act === "wizlater") this._closeWizard();
      else if (act === "wiztest") this._wizTest();
      else if (act === "wizdone") this._wizFinish();
      else if (act === "wizdoctor") this._wizFinish().then(() => { this._doc = null; this._group = "doctor"; this._show("settings", true); });
      else if (act === "thumb") {
        const up = id === "up";
        this._thumbs = { ...(this._thumbs || {}), [text]: id };
        this._hass.callWS({ type: "sentient/feedback/thumb", text, source: el.dataset.src || null, up }).then(() => this._render(), () => {});
        this._render();
      }
      else if (act === "menu") {
        if (!this._openMenus) this._openMenus = new Set();
        if (this._openMenus.has(id)) this._openMenus.delete(id); else this._openMenus.add(id);
        this._drawSide();
      } else if (act === "group" && TAB_OF[id]) {
        // a search hit for a page that lives on a tab: take them there
        if (this._dirty && !confirmT("Leave without saving your changes?")) return;
        this._dirty = false; this._show(TAB_OF[id], true); this._openTabPage(id);
      } else if (act === "group") {
        if (this._dirty && !confirmT("Leave without saving your changes?")) return;
        this._dirty = false; this._group = id; this._editing = null; this._mlEdit = null; this._scEdit = null;
        this._want = el.dataset.field || null;
        if (this._phone() && this._openMenus) this._openMenus.clear();
        this._drawSide(); this._drawBody();
        if (this._phone()) this._$("body").scrollIntoView({ behavior: "smooth", block: "start" });
      } else if (act === "save") this._save();
      else if (act === "reset") this._drawBody();
      else if (act === "edit") { this._editing = id; this._drawMemories(); }
      else if (act === "noedit") { this._editing = null; this._drawMemories(); }
      else if (act === "pback") { this._pWho = this._pEdit = this._pMem = this._pSay = null; this._drawPeople(); }
      else if (act === "popen") { this._pWho = id; this._pEdit = this._pMem = this._pSay = null; this._drawPeople(); }
      else if (act === "pedit") { this._pEdit = id || "new"; this._pSay = null; this._drawPeople(); }
      else if (act === "pmedit") { this._pMem = id; this._drawPeople(); }
      else if (act === "pmno") { this._pMem = this._pEdit = null; this._drawPeople(); }
      else if (act === "pmdel") { if (confirmT("Delete this memory?")) this._personMemory(id, "delete"); }
      else if (act === "pmgive") this._personMemory(id, "move", { to: el.dataset.to || null });
      else if (act === "pdelete") this._personDelete(id);
      else if (act === "snap") { this._snapT = Date.now(); this._drawSpots(); }
      else if (act === "spdraw") { this._drawing = !this._drawing; if (!this._drawing) { this._draft_box = null; this._pts = []; } this._drawSpots(); }
      else if (act === "spshape") { this._shape = !this._shape; this._draft_box = null; this._pts = []; this._drawSpots(); }
      else if (act === "spundo") { this._pts = (this._pts || []).slice(0, -1); this._drawSpots(); }
      else if (act === "spfind") this._spotDo("find");
      else if (act === "spsave") this._spotDo("save");
      else if (act === "mode") { this._hass.callService("switch", "toggle", { entity_id: id }); }
      else if (act === "show") {
        const st = this._st("party_mode");
        const stop = st && st.state === "on" && st.attributes.style === id;
        this._hass.callService("sentient", "party", stop ? { on: false } : { style: id }).catch((e) => window.alert(e.message || e));
      }
      else if (act === "weekly") {
        this._hass.callWS({ type: "sentient/weekly" }).then(() => { this._tlKind = "learned"; this._drawTimeline(); }, (e) => window.alert(e.message || e));
      }
      else if (act === "digest") {
        this._digBusy = true; this._drawTimeline();
        this._hass.callWS({ type: "sentient/digest", hours: 24 }).catch((e) => window.alert(e.message || e))
          .finally(() => { this._digBusy = false; this._drawTimeline(); });
      }
      else if (act === "itadd") { this._openItemForm(this._group, {}); }
      else if (act === "itedit") { const it = ((this._it || {})[this._group] || { items: [] }).items.find((x) => x.id === id); if (it) this._openItemForm(this._group, it); }
      else if (act === "itcancel") { this._itEdit = null; this._form = null; this._drawItems(this._group); }
      else if (act === "itsave") {
        const kind = this._group, msg = this._$("itmsg");
        this._hass.callWS({ type: "sentient/items/save", kind, item: this._itDraft })
          .then((r) => { this._it[kind] = r; this._itEdit = null; this._form = null; this._drawSide(); this._drawItems(kind); },
            (e) => { if (msg) msg.textContent = e.message || String(e); });
      } else if (act === "itdel") {
        if (!confirmT(`Delete ${text}?`)) return;
        const kind = this._group;
        this._hass.callWS({ type: "sentient/items/delete", kind, item_id: id }).then((r) => { this._it[kind] = r; this._drawSide(); this._drawItems(kind); });
      } else if (act === "ittest") {
        const kind = this._group, st = this._$("status");
        if (st) st.textContent = "TRYING…";
        this._hass.callWS({ type: "sentient/items/test", kind, item_id: id }).then((r) => {
          this._it[kind] = r; this._drawItems(kind);
          const res = r.result || {}, s2 = this._$("status");
          if (s2) s2.textContent = res.tidy !== undefined ? (res.tidy ? "TIDY" : "NEEDS A TIDY — " + (res.mess || "")) : res.match !== undefined ? (res.match ? "YES — " : "NO — ") + (res.seen || "") : res.spoken === false ? `HELD BACK: ${(res.reason || "").toUpperCase()}` : "DONE";
        }, (e) => { const s2 = this._$("status"); if (s2) s2.textContent = e.message || String(e); });
      }
      else if (act === "scadd") { this._scDraft = { name: "", aliases: "", say: "", check_open: false, check_lights: false, check_locks: false, inputs: "", actions: [] }; this._openShortcutForm({}); }
      else if (act === "scedit") { const r = (this._sc || []).find((x) => x.id === id); if (r) { this._scDraft = { ...r }; this._openShortcutForm(r); } }
      else if (act === "tchstart") this._teach("start");
      else if (act === "tchdone") this._teach("finish");
      else if (act === "tchcancel") this._teach("cancel");
      else if (act === "tchdrop") this._teach("leave_out", { entity: id });
      else if (act === "tchsave") this._teach("save", { name: (this._$("tchname") || {}).value || "" });
      else if (act === "sccancel") { this._scEdit = null; this._form = null; this._drawShortcuts(); }
      else if (act === "scsave") {
        const item = {};
        ["id", "name", "aliases", "say", "check_open", "check_lights", "check_locks", "inputs", "actions"].forEach((k) => { if (this._scDraft[k] !== undefined && this._scDraft[k] !== null) item[k] = this._scDraft[k]; });
        this._hass.callWS({ type: "sentient/shortcuts/save", item }).then((r) => { this._sc = r.items; this._scEdit = null; this._form = null; this._drawSide(); this._drawShortcuts(); },
          (e) => { const m = this._$("scmsg"); if (m) m.textContent = e.message || String(e); });
      } else if (act === "scdel") {
        if (!confirmT(`Delete the routine “${text}”?`)) return;
        this._hass.callWS({ type: "sentient/shortcuts/delete", item_id: id }).then((r) => { this._sc = r.items; this._drawSide(); this._drawShortcuts(); });
      } else if (act === "scrun") {
        const r = (this._sc || []).find((x) => x.id === id);
        this._hass.callService("sentient", "run_routine", { name: r ? r.name : id }).then(() => this._loadShortcuts(), (e) => window.alert(e.message || e));
      } else if (act === "bkdown") this._download().catch((e) => { this._$("bkmsg").textContent = e.message || String(e); });
      else if (act === "bkup") this._$("bkfile").click();
      else if (act === "bkread") {
        this._hass.callWS({ type: "sentient/export/readable" }).then((r) => {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([r.text], { type: "text/markdown" }));
          a.download = `sentient-readable-${new Date().toISOString().slice(0, 10)}.md`;
          document.body.appendChild(a); a.click(); a.remove();
          setTimeout(() => URL.revokeObjectURL(a.href), 2000);
        }, (e) => { this._$("bkmsg").textContent = e.message || String(e); });
      }
      else if (act === "unmute") this._loadMutes(false, { remove: id });
      else if (act === "unmuteall") this._loadMutes(false, { clear: true });
      else if (act === "gopen") { this._gid = id; this._gnew = false; this._gedit = null; this._drawGames(); }
      else if (act === "gnew") { this._gnew = true; this._gtpl = null; this._gmsg = null; this._drawGames(); }
      else if (act === "gtpl") { this._gtpl = id || null; this._drawGames(); }
      else if (act === "gcancel") { this._gnew = false; this._gtpl = null; this._drawGames(); }
      else if (act === "gstart") this._gameDo({ op: "start", game: id });
      else if (act === "gstop") this._gameDo({ op: "stop" });
      else if (act === "grestart") { if (confirmT("Start this story again? The saved memory and story so far are cleared; the setting and rules stay.")) this._gameDo({ op: "restart", game: id }); }
      else if (act === "gdel") { if (confirmT("Delete this game and everything saved for it?")) this._gameDo({ op: "delete", game: id }); }
      else if (act === "gentrydel") this._gameDo({ op: "remove", game: this._gid, entry: id });
      else if (act === "gedit") {
        const e = ((this._games.games.find((x) => x.id === this._gid) || {}).entries || []).find((x) => x.id === id);
        if (e) { this._gedit = e.id; this._gkind = e.kind; this._gkey = e.key; this._gval = e.value; this._drawGames(); }
      }
      else if (act === "videnrol") {
        const name = (this._$("vidname") || {}).value || "";
        const say = this._$("vidsay");
        if (!name.trim()) { if (say) say.textContent = "Type the name first."; return; }
        const satellite = (this._$("vidsatellite") || {}).value;
        const consent = Boolean((this._$("vidconsent") || {}).checked);
        if (!satellite || !consent) { if (say) say.textContent = "Select a speaker and confirm consent."; return; }
        if (say) say.textContent = "Opening…";
        this._hass.callWS({ type: "sentient/voice_id/enrol", name: name.trim(), satellite_id: satellite, consent }).then(
          (r) => { if (say) say.innerHTML = "Recording is open for " + r.minutes + " minutes. Say the wake word at the selected speaker, then read: <b>" + esc(r.sentence) + "</b> The speaker will give you the next two."; },
          (e) => { if (say) say.textContent = e.message || String(e); });
      }
      else if (act === "vidthreshold") {
        this._hass.callWS({ type: "sentient/voice_id/threshold", value: parseFloat(id) }).then(
          () => { const el = this._$("viddetail"); if (el) el.textContent = "Match level changed to " + id + "."; },
          (e) => { const el = this._$("viddetail"); if (el) el.textContent = e.message || String(e); });
      }
      else if (act === "videnrolx") {
        this._hass.callWS({ type: "sentient/voice_id/enrol_cancel" }).then(() => { const say = this._$("vidsay"); if (say) say.textContent = "Cancelled."; }, () => {});
      }
      else if (act === "vidrefresh") {
        this._hass.callWS({ type: "sentient/settings", language: this._hass.language }).then(
          (r) => { this._settings = r; this._drawBody(); },
          () => {});
      }
      else if (act === "stopread") {
        this._status("STOPPING…", "warn");
        this._hass.callWS({ type: "sentient/reading/stop" }).then(
          (r) => this._status((r.stopped || []).length ? "STOPPED ✓" : "NOTHING WAS BEING READ", "ok"),
          (e) => this._status(e.message || String(e), "bad"));
      }
      else if (act === "trytts") {
        const d = this._draft || {};
        this._status("PLAYING…", "warn");
        this._hass.callWS({ type: "sentient/reading/try", engine: d.reading_tts || null, voice: d.reading_voice || null }).then(
          (r) => this._status(r.ok ? `PLAYING ON ${String(r.speaker_name || "").toUpperCase()} ✓` : String(r.why || "COULDN'T PLAY IT").toUpperCase(), r.ok ? "ok" : "bad"),
          (e) => this._status(e.message || String(e), "bad"));
      }
      else if (act === "pin") {
        const m = (this._memories || []).find((x) => x.id === id);
        if (m) this._hass.callWS({ type: "sentient/memory/update", memory_id: m.id, text: m.text, pinned: !m.pinned })
          .then(() => { m.pinned = !m.pinned; this._drawMemories(); }, (e) => window.alert(e.message || e));
      }
      else if (act === "capmapcheck") this._inspectCapability();
      else if (act === "docrun") this._drawDoctor(true);
      else if (act === "replayexport") {
        const msg = this._$("docmsg");
        if (msg) msg.textContent = "GATHERING THE DAY…";
        this._hass.callWS({ type: "sentient/replay/export", hours: 24 }).then((r) => {
          if (r.error) { if (msg) msg.textContent = r.error; return; }
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([JSON.stringify(r)], { type: "application/json" }));
          a.download = `sentient-day-${new Date().toISOString().slice(0, 10)}.json`;
          document.body.appendChild(a); a.click(); a.remove();
          setTimeout(() => URL.revokeObjectURL(a.href), 2000);
          if (msg) msg.textContent = `SAVED · ${r.changes.length} CHANGES · ${r.decisions.length} DECISIONS`;
        }, (e) => { if (msg) msg.textContent = e.message || String(e); });
      }
      else if (act === "privrun") this._drawPrivacy(true);
      else if (act === "userun") this._drawUsage(true);
      else if (act === "showall" || act === "showless") {
        const fromHome = !!el.closest("#body");
        this._showAll = act === "showall";
        this._drawSide();
        if (this._group === "home" && !this._host) {
          this._drawHome();
          // The former button was replaced. Keep keyboard focus on its new
          // counterpart rather than dropping it to the document body.
          const replacement = this.shadowRoot.getElementById("body")?.querySelector(`[data-act="${this._showAll ? "showless" : "showall"}"]`);
          if (replacement && fromHome) replacement.focus({ preventScroll: true });
        }
      }
      else if (act === "privforget") {
        if (!confirmT("Forget everything Sentient kept from the last 48 hours — the timeline, conversations, visitors, clip descriptions, faces seen, new memories (not pinned ones) and this record? It can't recall what was already sent to an AI service.")) return;
        this._hass.callWS({ type: "sentient/privacy/forget", hours: 48 }).then((r) => {
          const total = Object.values(r.forgot).filter((v) => typeof v === "number").reduce((a, b) => a + b, 0);
          if (r.forgot.database_error) this._status(r.forgot.database_error, "warn");
          else this._status(`FORGOT ${total} THING${total === 1 ? "" : "S"} ✓`, "ok");
          this._drawPrivacy(true);
        }, (e) => this._status(e.message || String(e), "bad"));
      }
      else if (act === "docspeak") {
        if (!confirmT("Say a short test line on every speaker, one after another?")) return;
        this._status("TESTING…", "warn");
        this._hass.callWS({ type: "sentient/doctor/speakers" }).then((r) => {
          const bad = r.results.filter((x) => !x.ok).map((x) => x.speaker);
          this._status(!r.results.length ? "NO SPEAKERS CONFIGURED" : bad.length ? `DIDN'T ACCEPT IT: ${bad.join(", ").toUpperCase()}` : `ALL ${r.results.length} SPEAKERS ACCEPTED IT ✓`, !r.results.length || bad.length ? "bad" : "ok");
        }, (e) => this._status(e.message || String(e), "bad"));
      }
      else if (act === "critest") {
        if (!confirmT("Say a test safety alert on every speaker now?")) return;
        this._hass.callWS({ type: "sentient/critical/test" }).then(() => this._status("TEST ALERT SENT ✓", "ok"), (e) => this._status(e.message || String(e), "bad"));
      }
      else if (act === "tlkind") { this._tlKind = id; this._drawTimeline(); }
      else if (act === "mladd") {
        this._mlDraft = { enabled: true, respect_quiet: true, protect_voice_override: false, only_dark: true, off_after: 3, wait_longer: true, stay_off_by_hand: true, brightness: 100, night_brightness: 10, lux_below: 30, motion: [] };
        this._openMotionForm({});
      } else if (act === "mledit") {
        const r = (this._ml.rules || []).find((x) => x.id === id);
        if (r) { this._mlDraft = { ...r }; this._openMotionForm(r); }
      } else if (act === "mlcancel") { this._mlEdit = null; this._form = null; this._drawMotion(); }
      else if (act === "mlsave") {
        const keys = ["id", "light", "motion", "enabled", "respect_quiet", "protect_voice_override", "only_dark", "off_after", "wait_longer", "stay_off_by_hand", "brightness", "night_brightness", "lux_sensor", "lux_below"];
        const rule = {};
        keys.forEach((k) => { if (this._mlDraft[k] !== undefined && this._mlDraft[k] !== null) rule[k] = this._mlDraft[k]; });
        if (!rule.lux_sensor) rule.lux_sensor = null;
        rule.quiet_start = this._$("mlquietstart")?.value || null;
        rule.quiet_end = this._$("mlquietend")?.value || null;
        this._motionDo("sentient/motion_lights/save", { rule }, "mlmsg").then((ok) => {
          if (ok) { this._mlEdit = null; this._form = null; this._drawSide(); this._drawMotion(); }
        });
      } else if (act === "mldel") {
        if (!confirmT(`Stop ${text} following motion?`)) return;
        this._motionDo("sentient/motion_lights/delete", { rule_id: id }).then(() => { this._drawSide(); this._drawMotion(); });
      }
      else if (act === "spforget") {
        if (!confirmT(`Forget the spot “${id}”?`)) return;
        this._hass.callWS({ type: "sentient/spots/forget", name: id }).then((r) => { this._spots = r.spots; this._drawSide(); this._drawSpots(); }, (e) => window.alert(e.message || e));
      }
    }

    async _submit(ev) {
      const form = ev.target;
      if (!form.dataset || !form.dataset.form) return;
      ev.preventDefault();
      if (form.dataset.form === "mlnight") {
        const ok = await this._motionDo("sentient/motion_lights/night", { start: form.elements.start.value, end: form.elements.end.value });
        if (ok) { this._drawMotion(); const st = this._$("status"); if (st) { st.textContent = "LATE-NIGHT WINDOW SAVED ✓"; st.className = "ok"; } }
        return;
      }
      if (form.dataset.form === "game") {
        const f = form.elements;
        if (await this._gameDo({ op: "save", game: form.dataset.id || undefined, name: f.name.value, setting: f.setting.value, rules: f.rules.value })) this._gnew = false;
        this._drawGames();
        return;
      }
      if (form.dataset.form === "gtemplate") {
        const values = {};
        for (const el of form.querySelectorAll("input[name], select[name], textarea[name]")) values[el.name] = el.value;  // not form.elements: Home Assistant's element registry refuses to loop over it
        if (await this._gameDo({ op: "from_template", template: form.dataset.id, values })) { this._gnew = false; this._gtpl = null; const l = this._games.games; this._gid = l.length ? l[l.length - 1].id : null; }
        this._drawGames();
        return;
      }
      if (form.dataset.form === "gentry") {
        const f = form.elements;
        if (!f.key.value.trim()) return;
        const ok = await this._gameDo({ op: "set", game: form.dataset.id, kind: f.kind.value, key: f.key.value, value: f.value.value, ...(form.dataset.entry ? { entry: form.dataset.entry } : {}) });
        if (ok) { this._gedit = null; this._gkey = this._gval = ""; this._drawGames(); }
        return;
      }
      if (form.dataset.form === "restyle") {
        const note = (new FormData(form).get("note") || "").toString().trim();
        if (note) this._restyleSave(form.dataset.text, note);
        return;
      }
      if (form.dataset.form === "remind") {
        const message = form.elements.msg.value.trim(), when = form.elements.when.value.trim().toLowerCase();
        if (!message) return;
        const data = { message };
        let m;
        if ((m = when.match(/^(\d+(?:\.\d+)?)\s*(m|min|mins|minutes?)?$/))) data.minutes = parseFloat(m[1]);
        else if ((m = when.match(/^(\d+(?:\.\d+)?)\s*(h|hr|hrs|hours?)$/))) data.minutes = parseFloat(m[1]) * 60;
        else if (when) data.at = when;
        else data.minutes = 30;
        try {
          await this._hass.callService("sentient", "remind", data);
          form.elements.msg.value = ""; form.elements.when.value = "";
          if (this.shadowRoot.activeElement) this.shadowRoot.activeElement.blur();
          this._render();
        } catch (e) { window.alert(e.message || String(e)); }
        return;
      }
      if (form.dataset.form === "spot") { this._spotDo(this._drawing && (this._draft_box || (this._pts || []).length >= 3) ? "save" : "find"); return; }
      if (form.dataset.form === "look") {
        const q = form.elements.q.value.trim() || form.elements.q.placeholder, spot = form.elements.spot.value;
        const out = this._$("spans"); out.textContent = "LOOKING…";
        try {
          const res = await this._hass.callWS({ type: "sentient/look", camera: this._cam, question: q, ...(spot ? { spot } : {}) });
          this._lookAns = res.result.answer || "No answer.";
        } catch (e) { this._lookAns = e.message || String(e); }
        out.textContent = this._lookAns;
        return;
      }
      if (form.dataset.form === "person") { this._personSave(form); return; }
      if (form.dataset.form === "pmem") { this._personMemory(form.dataset.id, "edit", { text: form.elements.text.value }); return; }
      const text = form.elements.text.value.trim(), category = form.elements.category.value;
      if (!text) return;
      try {
        if (form.dataset.form === "add") {
          await this._hass.callService("sentient", "remember", { text, category });
          form.elements.text.value = "";
        } else {
          await this._hass.callWS({ type: "sentient/memory/update", memory_id: form.dataset.id, text, category });
          this._editing = null;
        }
        this._loadMemories();
      } catch (e) { window.alert(e.message || String(e)); }
    }

    async _agent() {
      const chosen = this._attr("likely_room", "chat_agent");
      if (chosen) return chosen;
      if (this._agentId !== undefined) return this._agentId;
      try {
        const res = await this._hass.callWS({ type: "assist_pipeline/pipeline/list" });
        const pipe = (res.pipelines || []).find((p) => p.id === res.preferred_pipeline);
        this._agentId = pipe ? pipe.conversation_engine : null;
      } catch (e) { this._agentId = null; }
      return this._agentId;
    }

    async _ask() {
      const input = this._$("ask"), reply = this._$("reply");
      const text = input.value.trim();
      if (!text || this._askPending) return;
      this._askPending = true;
      input.value = ""; reply.hidden = false;
      reply.innerHTML = `<span class="q">${esc(text)}</span><span class="a thinking">THINKING…</span>`;
      try {
        const msg = { type: "conversation/process", text, language: this._hass.language };
        const agent = await this._agent();
        if (agent) msg.agent_id = agent;
        if (this._cid) msg.conversation_id = this._cid;
        // a question about a camera spot is answered by looking, whichever agent this box uses
        let seen = null;
        if ((this._hass.user || {}).is_admin && /^(is|are|any\w*|can|could|do|how|what|whats|check|see|look|please)\b/i.test(text)) {
          try { seen = await this._hass.callWS({ ...msg, type: "sentient/ask_spot" }); } catch (e) { /* the agent answers instead */ }
        }
        const res = seen && seen.answer ? { conversation_id: seen.conversation_id, response: { speech: { plain: { speech: seen.answer } } } } : await this._hass.callWS(msg);
        this._cid = res.conversation_id;
        const speech = (((res.response || {}).speech || {}).plain || {}).speech || "No answer.";
        reply.innerHTML = `<span class="q">${esc(text)}</span><span class="a">${esc(speech)}</span><a class="x" id="rx">✕</a>`;
      } catch (e) {
        reply.innerHTML = `<span class="q">${esc(text)}</span><span class="a err">${esc(e.message || e)}</span><a class="x" id="rx">✕</a>`;
      } finally {
        this._askPending = false;
      }
      const rx = this._$("rx");
      if (rx) rx.addEventListener("click", () => { reply.hidden = true; this._cid = null; });
    }

    // the Mind page's top strip: how much it's thought today, the last week, and how it talks
    _drawBrainStrip(mind, ai) {
      const R = (id) => this._$(id);
      const tk = mind.talking || {};
      const days = Object.entries(ai.last_7_days || {});
      if (ai.today != null) days.push(["today", ai.today]);
      const most = Math.max(1, ...days.map(([, n]) => n));
      const wd = (d) => d === "today" ? "TODAY" : new Date(d + "T12:00:00").toLocaleDateString(LOCALE, { weekday: "short" }).toUpperCase();
      const bars = days.slice(-8).map(([d, n]) => `<div class="wbar${d === "today" ? " now" : ""}" title="${esc(String(n))} AI calls"><b>${esc(String(n))}</b><i style="--n:${(n / most).toFixed(3)}"></i><span>${wd(d)}</span></div>`).join("");
      const tile = (n, l, cls) => `<div class="s${cls ? " " + cls : ""}"><div class="n">${esc(String(n))}</div><div class="l">${l}</div></div>`;
      const chip = (onNow, text) => `<span class="tchip${onNow ? " on" : ""}">${text}</span>`;
      const later = mind.ask_later || [];
      const used = ai.limit ? Math.min(100, Math.round(((ai.today || 0) / ai.limit) * 100)) : 0;
      paint(R("mbtop"), this._h("MIND", ai.failing ? "AI NOT ANSWERING" : ai.capped ? "AI LIMIT REACHED" : "THINKING NORMALLY"));
      this._drawMap();
      paint(R("mbinfo"), `<div class="brh"><div class="brl">
          <div class="st">${tile(ai.today ?? 0, ai.limit ? `AI TASKS OF ${ai.limit}` : "AI TASKS")}${tile(ai.failed_today || 0, "FAILED TODAY", ai.failed_today ? "warn" : "")}${tile(this._st("mind") ? this._st("mind").state : 0, "TALKS TODAY")}${tile(this._st("memories") ? this._st("memories").state : 0, "MEMORIES", "mem")}${tile((mind.follow_ups || []).length + later.length, "TO COME BACK TO")}</div>
          ${ai.limit ? `<div class="use"><i style="width:${used}%"></i></div>` : ""}
</div></div>`);
      paint(R("mai"), this._h("AI TASKS", ai.average_per_day != null ? esc(sentence("USUALLY {a} A DAY", ai.average_per_day)) : "") + `<div class="brh"><div class="brl"><div class="tchips">${chip(tk.style === "natural", tk.style === "natural" ? "NATURAL TALK" : "BRIEF TALK")}${chip(tk.carry_on_minutes > 0, tk.carry_on_minutes > 0 ? esc(sentence("CARRIES ON {a} MIN", tk.carry_on_minutes)) : "NEW CHAT EACH TIME")}${chip(tk.focused_tools, "FOCUSED TOOLS")}${chip(tk.ask_later, "ASKS HOW THINGS WENT")}</div></div>
        <div class="week"><div class="wt">LAST WEEK</div><div class="wbars">${bars || '<div class="e">NO HISTORY YET</div>'}</div></div></div>`);
      // about itself: what works right now, and what its own records show
      const me = mind.self;
      R("mself").hidden = !me;
      if (me) {
        const ic = { ok: "mdi:check-circle-outline", limited: "mdi:alert-circle-outline", off: "mdi:minus-circle-outline" };
        const row = (c) => `<div class="r${c.status === "ok" ? " dim" : c.status === "limited" ? " warn" : ""}"><ha-icon icon="${esc(ic[c.status] || ic.off)}"></ha-icon><b class="wrap">${esc(c.name)}${c.why ? `<small>${esc(c.why)}</small>` : ""}</b><u>${esc(c.status.toUpperCase())}</u></div>`;
        const notOk = (me.status || []).filter((c) => c.status !== "ok").map(row).join("");
        const statusRows = (me.status || []).filter((c) => c.status === "ok").map(row).join("");
        const found = (me.findings || []).map((f) => `<div class="r"><ha-icon icon="mdi:head-lightbulb-outline"></ha-icon><b class="wrap">${esc(f.text)}</b><s>SELF-CHECK</s></div>`).join("");
        const limited = (me.status || []).filter((c) => c.status !== "ok").length;
        const gone = this._propDone || new Set();
        const props = (mind.proposals || []).filter((p) => !gone.has(p.id)).map((p) => `<div class="r prop"><ha-icon icon="mdi:tune-variant"></ha-icon>
          <b class="wrap">I'd change: ${esc(p.change.charAt(0).toLowerCase() + p.change.slice(1))}<small>Because ${esc(p.because)}</small></b>
          <button class="btn sm" data-act="propyes" data-id="${esc(p.id)}">YES</button><button class="btn sm ghost" data-act="propno" data-id="${esc(p.id)}">NO</button></div>`).join("");
        paint(R("mself"), this._h("ABOUT ITSELF", limited ? esc(sentence("{a} LIMITED", limited)) : "ALL WORKING")
          + notOk + props + found + (me.enabled === false ? "" : (found ? "" : '<div class="hint">NOTHING STANDS OUT IN ITS OWN RECORDS THIS WEEK</div>'))
          + (me.adjusted || []).map((a) => `<div class="hint">LAST NIGHT · ${esc(a).toUpperCase()}</div>`).join("")
          + `${statusRows ? `<details class="caps"><summary>${notOk ? "Everything else is working" : "What it can do right now · all working"}</summary>${statusRows}</details>` : ""}`);
      }
      if (this._group === "features" && this._editorOpen()) this._drawFeatures();
      if (this._view === "mind") this._drawManage();
      const goals = mind.goals || [];
      R("mgoals").hidden = !goals.length;
      paint(R("mgoals"), goals.length ? this._h("GOALS", `${goals.length}`) + goals.map((g) => `<div class="r"><ha-icon icon="mdi:flag-checkered"></ha-icon><b class="wrap">${esc(g.title)}<small>${g.progress ? esc(g.progress) : g.follows ? `following ${esc(g.follows)} · first check tonight` : "no sensor to follow"}</small></b><u>UNTIL ${esc(day(g.ends)).toUpperCase()}</u></div>`).join("") : "");
      R("mlater").hidden = !later.length;
      paint(R("mlater"), later.length ? this._h("WILL ASK HOW IT WENT", `${later.length}`) + later.map((t) => `<div class="r"><ha-icon icon="mdi:comment-question-outline"></ha-icon><b class="wrap">${esc(t.question)}<small>${esc(t.about)}</small></b><u>${new Date(t.due) > new Date() ? "FROM " + (Date.now() - new Date(t.due) > -864e5 ? hm(t.due) : day(t.due)) : "NEXT CHAT"}</u></div>`).join("") : "");
    }

    // ---------- the memory map (Mind tab) ----------
    // Everything it remembers, as stars grouped by kind. Only for the people who can open Memories, never with guests in.
    _drawMap() {
      const el = this._$("mmap"), tip = this._$("mmapt");
      const { guest, key } = this._innerScope();
      const clear = () => {
        el.hidden = tip.hidden = true;
        tip.textContent = "";
        paint(this._$("mmapl"), "");
        this._map?.set([], []);
      };
      if (guest || !this._hass.user?.is_admin) {
        this._mapRequest = this._mapSig = null;
        clear();
        return;
      }
      if (this._view !== "mind") return;
      const stamp = key + ":" + (this._st("memories")?.last_updated || "");
      if (this._mapSig === stamp) return;
      this._mapSig = stamp;
      const request = this._mapRequest = {};
      const current = () => this.isConnected && request === this._mapRequest && this._innerScope().key === key;
      this._hass.callWS({ type: "sentient/memories" }).then((r) => {
        if (!current()) return;
        const items = r.items || [], kinds = [...new Set([...(r.categories || []), ...items.map((m) => m.category)])];
        if (!items.length) { clear(); return; }
        el.hidden = false;
        tip.hidden = true;
        tip.textContent = "";
        paint(this._$("mmapl"), kinds.map((name) => {
          const n = items.filter((m) => m.category === name).length;
          return n ? `<button class="mk" style="--k:${MAP_COLOUR[name] || MAP_COLOUR.other}" data-act="memkind" data-id="${esc(name)}"><ha-icon icon="${esc(CAT_ICON[name] || "mdi:brain")}"></ha-icon>${esc(name).toUpperCase()} <b>${n}</b></button>` : "";
        }).join("") + `<button class="mmid" data-act="goto" data-id="memories"><b>${items.length}</b><span>MEMORIES</span></button>`);
        const pick = (memory, x, y) => {
          tip.hidden = !memory;
          if (!memory) return;
          tip.textContent = memory.text;
          tip.style.left = `${Math.min(Math.max(x, 130), Math.max(130, el.clientWidth - 130))}px`;
          tip.style.top = `${y}px`;
          tip.classList.toggle("under", y < 90);
        };
        this._visuals().then((v) => {
          if (!current()) return;
          if (!this._map) this._map = v.createMemoryMap(this._$("mmapc"), MAP_COLOUR, pick,
            (name) => [...this._$("mmapl").querySelectorAll(".mk")].find((k) => k.dataset.id === name));
          this._map.set(items, kinds);
        }).catch(() => { if (current()) this._mapSig = null; });
      }, () => { if (current()) { this._mapSig = null; clear(); } });
    }

    _h(title, pill, tight) {
      return `<div class="h${tight ? " tight" : ""}"><span class="t">${title}</span><i></i>${pill ? `<em>${pill}</em>` : ""}</div>`;
    }
  }

  const CSS = `
:host{--sat:var(--safe-area-inset-top, env(safe-area-inset-top, 0px));--sal:var(--safe-area-inset-left, env(safe-area-inset-left, 0px));--sar:var(--safe-area-inset-right, env(safe-area-inset-right, 0px));--sab:var(--safe-area-inset-bottom, env(safe-area-inset-bottom, 0px));display:block;height:100vh;height:100dvh;overflow-y:auto;overscroll-behavior-y:contain;width:100%;max-width:100vw;overflow-x:hidden;color:#dff6fa;color-scheme:dark;-webkit-tap-highlight-color:transparent;font-family:var(--ha-font-family-body, Roboto, sans-serif);
  background:radial-gradient(ellipse at 20% 0%, rgba(0,255,255,0.07), transparent 50%), radial-gradient(ellipse at 90% 100%, rgba(0,140,255,0.06), transparent 50%), #070b16}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
input,textarea,select{-webkit-appearance:none;appearance:none}
input:focus,textarea:focus{background-color:transparent}
input:-webkit-autofill{-webkit-box-shadow:0 0 0 40px #0c1424 inset;-webkit-text-fill-color:#e6f5fa}
img,video{max-width:100%}
[hidden]{display:none !important}
button{font:inherit;color:inherit;background:none;border:none;padding:0;cursor:pointer}
.top{display:flex;align-items:center;gap:10px;height:calc(56px + var(--sat));padding:var(--sat) max(16px, var(--sar)) 0 max(16px, var(--sal));box-sizing:border-box;border-bottom:1px solid rgba(0,255,255,.12);background:rgba(7,11,22,.85);position:sticky;top:0;z-index:2}
.top .ttl{flex:none;font-size:14px;font-weight:600;letter-spacing:.42em;color:#00fff7;text-shadow:0 0 8px rgba(0,255,247,.5)}
.tabs{display:flex;gap:4px;margin-left:8px;padding:3px;border-radius:14px;border:1px solid rgba(0,255,247,.18);background:rgba(0,255,247,.03)}
.tabs button{display:flex;align-items:center;gap:6px;padding:5px 12px;border-radius:11px;font-size:10px;font-weight:700;letter-spacing:.16em;color:rgba(150,220,235,.74)}
.tabs button ha-icon{--mdc-icon-size:15px}
.tabs button.on{color:#00fff7;background:rgba(0,255,247,.12);box-shadow:0 0 10px rgba(0,255,247,.2) inset}
.brief{display:flex;align-items:center;gap:6px;font-size:10px;font-weight:700;letter-spacing:.16em;padding:6px 12px;border-radius:12px;color:#7fefff;border:1px solid rgba(0,255,247,.5);background:rgba(0,255,247,.08);box-shadow:0 0 10px rgba(0,255,247,.18)}
.brief ha-icon{--mdc-icon-size:14px;color:#00fff7} .brief.busy{opacity:.7}
.ask{flex:1;display:flex;align-items:center;gap:8px;max-width:640px;margin:0 auto;padding:6px 12px;border-radius:14px;border:1px solid rgba(0,255,247,.28);background:rgba(0,255,247,.05)}
.ask ha-icon,.add ha-icon,.find ha-icon{--mdc-icon-size:16px;color:#00fff7;flex:none}
input,select{font:inherit;font-size:13px;color:#e6f5fa}
.ask input,.add input,.find input{flex:1;min-width:0;width:0;background:none;border:none;outline:none}
.cols>*,.set>*{min-width:0}
input::placeholder{color:rgba(150,220,235,.74)}
select{color-scheme:dark}
select option,select optgroup{background:#0d1626;color:#e6f5fa}
select{background:#0d1626;border:1px solid rgba(0,255,247,.3);border-radius:8px;padding:5px 8px;outline:none}
.reply{display:flex;align-items:flex-start;gap:12px;max-width:1564px;margin:12px auto 0;padding:12px 16px;border-radius:16px;border:1px solid rgba(0,255,247,.3);background:rgba(0,255,247,.06);box-shadow:0 0 14px rgba(0,255,247,.12)}
.reply .q{flex:none;max-width:35%;font-size:11px;font-weight:700;letter-spacing:.08em;color:rgba(150,220,235,.74)}
.reply .a{flex:1;font-size:14px;line-height:1.45;color:#e6f5fa} .reply .a.thinking{color:#00fff7;letter-spacing:.2em;font-size:11px;font-weight:700}
.reply .a.err{color:#ff8fa3}
.page{max-width:2200px;margin:0 auto;padding:18px}
.card{position:relative;border-radius:20px;padding:14px 16px;overflow:hidden;
  background:radial-gradient(circle at 20% 0%, rgba(0,255,255,0.09), transparent 45%),linear-gradient(160deg, rgba(10,15,25,0.96), rgba(18,26,50,0.92));
  border:1px solid rgba(0,255,255,0.28);box-shadow:0 0 14px rgba(0,255,255,0.14), inset 0 0 22px rgba(0,255,255,0.05)}
.head{display:flex;align-items:center;gap:20px}
.head img{width:128px;height:128px;border-radius:18px;box-shadow:0 0 24px rgba(0,255,247,.35);flex:none;object-fit:cover}
.m{flex:1;min-width:0}
.ti{font-size:26px;font-weight:300;letter-spacing:.45em;color:#dff6fa;text-shadow:0 0 14px rgba(0,255,247,.6)}
.sub{margin-top:4px;font-size:10px;font-weight:700;letter-spacing:.22em;color:rgba(150,220,235,.75)}
.st{display:flex;gap:8px;margin-top:12px}
.s{flex:1 1 0;min-width:0;padding:7px 9px;border-radius:12px;border:1px solid rgba(0,255,247,.22);background:rgba(0,255,247,.06)}
.s[data-act]{cursor:pointer} .s[data-act]:hover{border-color:rgba(0,255,247,.55)}
.s .l{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.s .n{font-size:20px;color:#fff;text-shadow:0 0 8px rgba(0,255,247,.5)} .s .l{font-size:10px;font-weight:700;letter-spacing:.10em;color:rgba(150,220,235,.74);margin-top:2px}
.rm{width:250px;flex:none} .rm .t{font-size:10px;font-weight:700;letter-spacing:.24em;color:#00fff7;margin-bottom:8px}
.b{display:flex;align-items:center;gap:8px;margin-bottom:6px;font-size:10px;font-weight:700;letter-spacing:.06em;color:rgba(180,220,235,.80)}
.b span{width:92px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .b div{flex:1;height:6px;border-radius:3px;background:rgba(0,255,247,.1);overflow:hidden}
.b i{display:block;height:100%;border-radius:3px;background:linear-gradient(90deg,#00a8ff,#00fff7);box-shadow:0 0 6px rgba(0,255,247,.6)}
.cols{display:grid;grid-template-columns:repeat(3, minmax(0, 1fr));gap:16px;margin-top:16px;align-items:start}
.stack{display:flex;flex-direction:column;gap:10px}
.wiz{position:fixed;inset:0;z-index:20;display:flex;align-items:flex-start;justify-content:center;padding:6vh 16px 16px;background:rgba(3,6,14,.78);backdrop-filter:blur(6px);overflow-y:auto}
.wizc{width:100%;max-width:760px;padding:20px 22px}
.wizh{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px}
.wizdots{display:flex;gap:6px} .wizdots i{width:22px;height:4px;border-radius:2px;background:rgba(0,255,247,.15)} .wizdots i.done{background:rgba(0,255,247,.5)} .wizdots i.on{background:#00fff7;box-shadow:0 0 8px rgba(0,255,247,.7)}
.wizn{font-size:10px;font-weight:700;letter-spacing:.12em;color:rgba(150,220,235,.74)}
.wizsug{display:flex;align-items:center;gap:8px;margin:12px 0 4px;padding:8px 12px;border-radius:10px;font-size:10px;font-weight:700;letter-spacing:.14em;color:#7fefff;border:1px dashed rgba(0,255,247,.35);background:rgba(0,255,247,.05)} .wizsug ha-icon{--mdc-icon-size:16px;color:#00fff7}
.wizbar{display:flex;align-items:center;gap:10px;margin-top:18px;padding-top:14px;border-top:1px solid rgba(0,255,247,.15)} .wizbar span{flex:1;font-size:10px;font-weight:700;letter-spacing:.14em} .wizbar span.warn{color:#ffb86b}
.wizbar .btn ha-icon{--mdc-icon-size:14px;vertical-align:-2px}
.wizchk{display:flex;gap:10px;align-items:flex-start;margin-top:16px;font-size:13px;line-height:1.4;color:#dff6fa;cursor:pointer} .wizchk input{-webkit-appearance:checkbox;appearance:auto;margin-top:3px;accent-color:#00fff7}
.wizres{margin-top:12px}
.wizbtn{display:flex;align-items:center;gap:8px;justify-content:center;width:100%;margin:2px 0 10px} .wizbtn ha-icon{--mdc-icon-size:16px}
.th{width:22px;height:22px;opacity:.55} .th:hover{opacity:1;color:#00fff7} .th ha-icon{--mdc-icon-size:14px} .thd{text-decoration:none;font-size:12px}
.hint.meter{margin-top:8px;padding-top:8px;border-top:1px solid rgba(0,255,247,.1)}
/* Overview and Mind: cards flow into balanced columns (no gaps under short columns), and the page itself
   scrolls when it must, without a visible scroll bar. Settings and the timeline keep theirs. */
/* Overview and Mind: fixed lanes, each with one job, the same height, the last card stretching to the bottom */
.lanes{display:grid;gap:16px;margin-top:16px;align-items:stretch}
.warnbar{display:flex;align-items:center;gap:12px;margin-top:14px;padding:11px 16px;border-radius:16px;border:1px solid rgba(255,190,85,.45);background:linear-gradient(90deg,rgba(255,180,60,.12),rgba(255,180,60,.03))}
.warnbar ha-icon{--mdc-icon-size:22px;color:#ffbe55;flex:none} .warnbar b{font-weight:500;font-size:13.5px;color:#ffe2b0}
.warnbar small{display:block;margin-top:2px;font-size:11px;color:rgba(255,226,176,.7)}
#mp>.warnbar{margin:0 0 14px}
.ov3{grid-template-columns:repeat(3,minmax(0,1fr))}
.mp2{grid-template-columns:minmax(0,1.15fr) minmax(0,1fr)}
.lane{display:flex;flex-direction:column;gap:14px;min-width:0}
.lane>.card{flex:none;display:flex;flex-direction:column}
.lane>.card>.hint.meter{margin-top:auto}
.lane>.card>.e:last-child{margin:auto 0}
.lt{display:flex;align-items:center;gap:10px;margin:2px 4px -4px;font-size:10px;font-weight:700;letter-spacing:.18em;color:rgba(127,239,255,.74)}
.lt::after{content:"";flex:1;height:1px;background:linear-gradient(90deg,rgba(0,255,247,.22),transparent)}
.caps{margin-top:6px} .caps>summary{cursor:pointer;font-size:10px;font-weight:700;letter-spacing:.16em;color:#7fefff;padding:6px 2px;list-style:none}
.caps>summary::-webkit-details-marker{display:none} .caps>summary::before{content:"▸ "} .caps[open]>summary::before{content:"▾ "}
.rtr{cursor:pointer} .rtr.on{border-color:rgba(0,255,247,.45);background:rgba(0,255,247,.09)} .rtr.off{opacity:.55}
.rtr s{text-decoration:none;font-size:10px;font-weight:700;letter-spacing:.08em;color:#7fefff;white-space:nowrap}
.brain{margin-top:0}
.brh{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(260px,1fr);gap:22px;align-items:stretch}
.brh .st{margin-top:4px}
.s.warn .n{color:#ffbe55;text-shadow:0 0 8px rgba(255,190,85,.5)}
.use{height:4px;margin-top:10px;border-radius:2px;background:rgba(0,255,247,.1);overflow:hidden}
.use i{display:block;height:100%;background:linear-gradient(90deg,#00a8ff,#00fff7);box-shadow:0 0 6px rgba(0,255,247,.6)}
.tchips{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px;justify-content:flex-start}
.tchip{font-size:10px;font-weight:700;letter-spacing:.08em;padding:4px 9px;border-radius:10px;color:rgba(150,220,235,.74);border:1px solid rgba(150,220,235,.18)}
.tchip.on{color:#7fefff;border-color:rgba(0,255,247,.45);background:rgba(0,255,247,.08)}
.week{display:flex;flex-direction:column;padding-left:22px;border-left:1px solid rgba(0,255,247,.12)}
.wt{font-size:10px;font-weight:700;letter-spacing:.11em;color:rgba(150,220,235,.74);margin-bottom:10px}
.wbars{flex:1;display:flex;align-items:flex-end;gap:8px;min-height:104px}
.wbar{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:5px;min-width:0}
.wbar i{display:block;height:max(3px,calc(var(--n) * var(--wh,64px)));width:100%;max-width:26px;border-radius:5px 5px 2px 2px;background:linear-gradient(180deg,rgba(0,255,247,.55),rgba(0,168,255,.25));flex:none}
.wbar.now i{background:linear-gradient(180deg,#00fff7,#00a8ff);box-shadow:0 0 10px rgba(0,255,247,.55)}
.wbar b{font-size:10px;font-weight:600;color:#bff8ff}
.wbar span{font-size:10px;font-weight:700;letter-spacing:.06em;color:rgba(150,220,235,.74)} .wbar.now span{color:#00fff7}
@media (max-width: 1100px){
  .ov3{grid-template-columns:repeat(2,minmax(0,1fr))}
  .ov3>.lane:nth-child(3){grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch}
  .ov3>.lane:nth-child(3)>.lt{grid-column:1/-1}
  .brh{grid-template-columns:1fr} .week{padding:14px 0 0;border-left:none;border-top:1px solid rgba(0,255,247,.12)}
}
@media (max-width: 720px){
  .lanes.ov3,.lanes.mp2{grid-template-columns:1fr}
  .ov3>.lane:nth-child(3){display:flex;align-items:stretch}
  .r.stackr{flex-wrap:wrap} .r.stackr b{flex:1 1 calc(100% - 30px)}
}
.flow{columns:3;column-gap:16px;margin-top:16px}
.flow>*{break-inside:avoid;margin:0 0 14px;width:100%}
.flow>.stack{break-inside:avoid;display:flex;gap:14px}
.flow>[hidden],.flow>.stack:empty{display:none}
:host([view="overview"]),:host([view="mind"]),:host([view="security"]),:host([view="house"]){scrollbar-width:none}
:host([view="overview"])::-webkit-scrollbar,:host([view="mind"])::-webkit-scrollbar,:host([view="security"])::-webkit-scrollbar,:host([view="house"])::-webkit-scrollbar{display:none}
#mp .flow{columns:2}
#scp .lanes,#hp .lanes{align-items:start}
.lv{position:relative;border-radius:12px;overflow:hidden;background:#000;aspect-ratio:16/9;border:1px solid rgba(0,255,247,.25)}
.lv img{display:block;width:100%;height:100%;object-fit:contain} .lvc{width:100%;height:100%} .lvc>*{display:block;width:100%;height:100%;--ha-card-border-radius:0;--ha-card-border-width:0}
.lvo{position:absolute;left:8px;top:8px;right:8px;display:flex;gap:6px}
.lbadge{font-size:10px;font-weight:700;letter-spacing:.08em;padding:4px 8px;border-radius:8px;color:#041014;background:#00fff7;box-shadow:0 0 10px rgba(0,255,247,.6)} .lbadge.dim{color:#cfeff5;background:rgba(0,0,0,.55);box-shadow:none}
.tchip[data-act]{cursor:pointer}
.tlw{display:flex;gap:8px;margin-top:10px} .tlnames{position:relative;flex:none;width:92px} .tlnames div{position:absolute;left:0;right:0;font-size:10px;font-weight:700;letter-spacing:.05em;color:rgba(150,220,235,.75);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tlplot{flex:1;min-width:0} .tlsvg{width:100%;height:100%;overflow:visible}
.tll{stroke:rgba(0,255,247,.12);stroke-width:1} .tlg{stroke:rgba(0,255,247,.08);stroke-dasharray:3 4}
.tlk{stroke:rgba(0,255,247,.55);stroke-width:1.5;fill:none} .tlplot{position:relative} .tlsvg{position:absolute;inset:0}
.tld{position:absolute;width:10px;height:10px;margin:-5px 0 0 -5px;border-radius:50%;border:1.5px solid #041014;cursor:pointer;box-shadow:0 0 6px rgba(0,255,247,.4)} .tld:hover{border-color:#fff}
.tlticks{position:absolute;left:0;right:0;bottom:0;height:14px} .tlticks span{position:absolute;transform:translateX(-50%);font-size:10px;color:rgba(150,220,235,.74)}
.tlleg{display:flex;flex-wrap:wrap;gap:10px;margin-top:8px;font-size:10px;font-weight:700;letter-spacing:.06em;color:rgba(150,220,235,.74)} .tlleg i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px;vertical-align:-1px}
.snapbig{margin-top:10px;border-radius:12px;overflow:hidden;border:1px solid rgba(0,255,247,.3)} .snapbig img{display:block;width:100%}
.snap-actions{display:flex;flex-wrap:wrap;gap:8px;padding:8px}.snap-actions button{min-height:44px}.snap-actions button:last-child{margin-inline-start:auto}
.sgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.sg{display:block;position:relative;border-radius:10px;overflow:hidden;border:1px solid rgba(0,255,247,.2);cursor:pointer;background:#000;aspect-ratio:16/10}
.sg img{display:block;width:100%;height:100%;object-fit:cover} .sg span{position:absolute;left:0;right:0;bottom:0;padding:3px 6px;font-size:10px;font-weight:700;letter-spacing:.05em;color:#dff6fa;background:linear-gradient(transparent,rgba(0,0,0,.8))}
.r b .btn{margin:6px 6px 0 0;display:inline-flex} .r b>div{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px} .r b>div .btn{margin:0}
.ttiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px}
.tt{display:flex;flex-direction:column;gap:2px;padding:8px 10px;border-radius:12px;border:1px solid rgba(0,255,247,.18);background:rgba(0,255,247,.05)} .tt ha-icon{--mdc-icon-size:20px;color:#00fff7} .tt b{font-size:20px;font-weight:300;color:#fff} .tt span{font-size:10px;font-weight:700;letter-spacing:.07em;color:rgba(150,220,235,.74)}
.tt.warm{border-color:rgba(255,170,80,.5)} .tt.warm ha-icon{color:#ffbe55}
.ppl{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px} .pp{font-size:10px;font-weight:700;letter-spacing:.07em;padding:4px 9px;border-radius:10px;color:rgba(150,220,235,.74);border:1px solid rgba(150,220,235,.18)} .pp.home{color:#7fefff;border-color:rgba(0,255,247,.45);background:rgba(0,255,247,.08)}
.mc{padding:8px 10px;margin-bottom:8px;border-radius:10px;border:1px solid rgba(255,190,85,.3);background:rgba(255,190,85,.04)} .mck{font-size:10px;font-weight:700;letter-spacing:.10em;color:#ffbe55;margin-bottom:6px}
.mct{padding:4px 0} .mct b{display:block;font-weight:400;font-size:12.5px} .mct small{font-size:10px;font-weight:700;letter-spacing:.07em;color:rgba(150,220,235,.74)}
.sub{font-size:10px;font-weight:700;letter-spacing:.12em;color:rgba(150,220,235,.74);margin:12px 2px 4px}
.hform{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px}
.hform select,.hform input[type=time],.hform input[type=number]{background:rgba(0,0,0,.25);border:1px solid rgba(0,255,247,.3);border-radius:8px;padding:6px 8px;color:#cfeff5;color-scheme:dark;font:inherit;font-size:12px}
.hform input[type=number]{width:70px}.offl{font-size:10px;letter-spacing:.12em;color:rgba(150,220,235,.80)}
.dchips{display:flex;gap:4px;flex-wrap:wrap;flex-basis:100%}.dchips label{cursor:pointer}.dchips input{position:absolute;opacity:0;pointer-events:none}
.dchips span{display:inline-block;font-size:10px;font-weight:700;letter-spacing:.06em;padding:4px 7px;border-radius:8px;border:1px solid rgba(0,255,247,.25);color:rgba(150,220,235,.74)}
.dchips input:checked+span{color:#041014;background:#7fefff;border-color:#7fefff}
.prog{padding:8px 10px;margin-bottom:6px;border-radius:10px;border:1px solid rgba(0,255,247,.12);background:rgba(0,255,247,.035)} .prog.dim{opacity:.55} .prog.sug{border-style:dashed;border-color:rgba(255,190,85,.4)}
.prog .ph{display:flex;align-items:center;gap:8px} .prog .ph b{font-weight:500;font-size:12.5px} .prog .ph u{flex:1;text-decoration:none;font-size:10px;font-weight:700;letter-spacing:.05em;color:rgba(150,220,235,.74)}
.pbar{position:relative;height:14px;margin:8px 0 4px;border-radius:4px;background:rgba(0,255,247,.06);overflow:hidden}
.pbar i{position:absolute;top:0;bottom:0;background:linear-gradient(90deg,#ff9e57,#ffbe55);box-shadow:0 0 6px rgba(255,170,80,.6)}
.pbar s{position:absolute;z-index:1;top:1px;transform:translateX(-50%);text-decoration:none;font-size:10px;color:rgba(200,235,245,.55)}
.pchips{display:flex;flex-wrap:wrap;gap:4px} .pchips span{font-size:10px;font-weight:700;letter-spacing:.06em;padding:3px 7px;border-radius:8px;color:#ffd9a8;border:1px solid rgba(255,190,85,.35)}
.pper{display:flex;align-items:center;gap:6px;flex-basis:100%} .pper span{font-size:10px;font-weight:700;letter-spacing:.07em;color:rgba(150,220,235,.74)}
.hform input[type=text]{background:rgba(0,0,0,.25);border:1px solid rgba(0,255,247,.3);border-radius:8px;padding:6px 8px;color:#cfeff5;font:inherit;font-size:12px}
.r b small{display:block;margin-top:3px;font-size:11px;line-height:1.35;color:rgba(150,220,235,.74);white-space:normal}
.r b details{display:block;margin-top:3px} .r b summary{cursor:pointer;font-size:11px;color:#7fefff;list-style:none}
.r b summary::-webkit-details-marker{display:none} .r b summary::before{content:"▸ "} .r b details[open] summary::before{content:"▾ "}
@media (min-width: 2200px){ .flow{columns:4} #mp .flow{columns:3} }
@media (max-width: 1100px){ .flow{columns:2} }
@media (max-width: 720px){ .flow{columns:1} }
.h{display:flex;align-items:center;gap:10px;margin-bottom:10px} .h.tight{margin:0}
.h .t{flex:none;white-space:nowrap;font-size:12px;font-weight:700;letter-spacing:.26em;color:#00fff7;text-shadow:0 0 6px rgba(0,255,247,.5)}
.h i{flex:1;height:1px;background:linear-gradient(90deg,rgba(0,255,247,.45),transparent)}
.h em{font-style:normal;font-size:10px;font-weight:700;letter-spacing:.08em;padding:3px 9px;border-radius:10px;color:#7fefff;border:1px solid rgba(0,255,247,.45);background:rgba(0,255,247,.08);white-space:nowrap;min-width:0;overflow:hidden;text-overflow:ellipsis}
.r{display:flex;align-items:center;gap:10px;padding:7px 10px;margin-bottom:5px;border-radius:10px;border:1px solid rgba(0,255,247,.10);background:rgba(0,255,247,.035)}
.r ha-icon{--mdc-icon-size:16px;color:#00fff7;flex:none} .r.dim{opacity:.62} .r.dim ha-icon{color:#5aa9b8}
.r.bad{border-color:rgba(255,90,120,.35);background:rgba(255,80,110,.06)} .r.bad ha-icon,.r.bad u{color:#ff7088}
.r.warn{border-color:rgba(255,190,85,.35);background:rgba(255,180,60,.05)} .r.warn ha-icon,.r.warn u{color:#ffbe55}
.fchips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 4px} .fchip{display:inline-flex;align-items:center;gap:6px;padding:4px 9px;border:1px solid rgba(0,255,247,.28);border-radius:999px;font-size:11px;color:#cfeff5;background:rgba(0,255,247,.05)}
.fchip b{font-size:10px;color:#00fff7;font-weight:700} .fchip.new{opacity:.6;border-style:dashed}
.r b{font-weight:400;font-size:12.5px;color:rgba(230,245,250,.93);flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.r b.wrap{white-space:normal}
.vrbars{display:flex;align-items:flex-end;gap:3px;height:26px;margin-top:4px;max-width:140px} .vrbars i{flex:1;min-height:3px;border-radius:2px 2px 0 0;background:linear-gradient(#00fff7,rgba(0,255,247,.25));box-shadow:0 0 6px rgba(0,255,247,.35)} .vrbars i.a{background:linear-gradient(#ffbe55,rgba(255,190,85,.25));box-shadow:0 0 6px rgba(255,190,85,.35)}
.r s{text-decoration:none;flex:none;font-size:10px;font-weight:700;letter-spacing:.07em;padding:2px 7px;border-radius:8px;color:#7fefff;border:1px solid rgba(0,255,247,.35)}
.r u{text-decoration:none;flex:none;font-size:10px;font-weight:700;letter-spacing:.05em;color:rgba(150,220,235,.74)}
.x{flex:none;width:24px;height:24px;display:flex;align-items:center;justify-content:center;border-radius:50%;font-size:12px;color:rgba(150,220,235,.74);cursor:pointer}
.x:hover{color:#ff7088;background:rgba(255,80,110,.12)}
.rt{cursor:pointer;padding:10px 12px} .rt .r{margin:0} .rt:active{transform:scale(.99)}
.rt.on{border-color:rgba(61,255,168,.55)} .rt.on s{color:#3dffa8;border-color:#3dffa8}
.rt.off s{color:rgba(255,120,140,.85);border-color:rgba(255,120,140,.6)}
.rt .x{margin-left:8px} .lnk{display:inline-block;margin-top:6px;font-size:11px;letter-spacing:.12em;color:var(--ac,#00fff7);cursor:pointer;opacity:.8} .lnk:hover{opacity:1}
.gmsg{margin:8px 2px;padding:8px 10px;border-radius:8px;font-size:12px;letter-spacing:.08em;border:1px solid rgba(0,255,247,.25);color:#7fffe9} .gmsg.warn{color:#ffd166;border-color:rgba(255,209,102,.4)} .gmsg.bad{color:#ff6b7a;border-color:rgba(255,107,122,.5)} .gmsg[hidden]{display:none}
.hint small{font-size:inherit} .hint{font-size:10px;letter-spacing:.08em;color:rgba(150,220,235,.74);margin:6px 2px 0}
.rgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:7px}
.rt{display:flex;flex-direction:column;gap:3px;min-width:0;padding:7px 9px;border-radius:12px;border:1px solid rgba(0,255,247,.14);background:rgba(0,255,247,.035)}
.rt.here{border-color:rgba(0,255,247,.6);box-shadow:inset 0 0 14px rgba(0,255,247,.14)} .rt.lit{background:linear-gradient(160deg,rgba(255,200,90,.09),rgba(0,255,247,.03))}
.rn{display:flex;align-items:center;gap:6px;min-width:0} .rn ha-icon{--mdc-icon-size:15px;color:#00fff7;flex:none} .rn b{font-size:10px;font-weight:700;letter-spacing:.12em;color:#e6f5fa;text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .rn s{margin-left:auto;text-decoration:none;font-size:10px;font-weight:700;letter-spacing:.08em;color:#00fff7}
.rv{display:flex;align-items:baseline;gap:8px} .rtemp{font-size:19px;font-weight:300;color:#fff;line-height:1.1} .rh{font-size:10px;letter-spacing:.06em;color:rgba(150,220,235,.74)} .rv .fl{--mdc-icon-size:15px;color:#ffa94d;align-self:center}
.rs{display:flex;flex-wrap:wrap;gap:3px} .rc{display:inline-flex;align-items:center;gap:3px;font:inherit;font-size:10px;font-weight:700;letter-spacing:.05em;padding:2px 6px;border-radius:9px;border:1px solid rgba(150,220,235,.16);color:rgba(150,220,235,.74);background:none;max-width:100%;overflow:hidden;white-space:nowrap;text-overflow:ellipsis} .rc ha-icon{--mdc-icon-size:12px;flex:none}
.rc.on{color:#ffd27f;border-color:rgba(255,200,90,.45);background:rgba(255,200,90,.08);cursor:pointer} .rc.on:hover{background:rgba(255,200,90,.18)} .rc.live{color:#7fefff;border-color:rgba(0,255,247,.4)} .rc.warn{color:#ffbe55;border-color:rgba(255,190,85,.5)}
.r.warn{border-color:rgba(255,190,85,.4)} .r.warn ha-icon{color:#ffbe55}
#hgraph{margin:2px 0 4px} .hg{position:relative;height:86px;margin-bottom:6px;border-radius:10px;background:rgba(0,0,0,.2);border:1px solid rgba(0,255,247,.1);overflow:hidden}
.hg svg{position:absolute;inset:0;width:100%;height:100%} .hg .heat rect{fill:rgba(255,169,77,.16)} .hg .set{fill:none;stroke:#ffa94d;stroke-width:1.5;stroke-dasharray:5 4;vector-effect:non-scaling-stroke} .hg .now{fill:none;stroke:#00fff7;stroke-width:2;vector-effect:non-scaling-stroke;filter:drop-shadow(0 0 3px rgba(0,255,247,.6))}
.hgl{position:absolute;font-size:10px;font-weight:700;letter-spacing:.06em;color:rgba(150,220,235,.74);pointer-events:none} .hgl.tk{bottom:3px;transform:translateX(-50%)} .hgl.nm{left:8px;top:4px;color:#7fefff}
.hgk{display:flex;align-items:center;gap:6px;font-size:10px;font-weight:700;letter-spacing:.07em;color:rgba(150,220,235,.74);margin:0 2px 4px} .hgk .k{display:inline-block;width:14px;height:3px;border-radius:2px;margin-left:6px} .hgk .k.now{background:#00fff7} .hgk .k.set{background:#ffa94d} .hgk .k.heat{height:8px;background:rgba(255,169,77,.3)}
.row.vc{margin:-2px 0 8px 30px}
.dchart{display:grid;grid-template-columns:repeat(24,1fr);gap:3px;align-items:end;height:84px;padding:4px 2px 0;border-bottom:1px solid rgba(0,255,247,.18)}
.dc{display:flex;flex-direction:column-reverse;height:100%;border-radius:3px 3px 0 0;background:rgba(0,255,247,.03);overflow:hidden} .dc.later{background:transparent;opacity:.35} .dc.nowc{box-shadow:0 0 0 1px rgba(0,255,247,.5)}
.dc i{display:block;flex:none;min-height:2px} .dc i.movement,.dkey .movement i{background:#00b8d9} .dc i.spoke,.dkey .spoke i{background:#b48cff} .dc i.outside,.dkey .outside i{background:#ffa94d} .dc i.you,.dkey .you i{background:#3dffa8}
.dticks{position:relative;height:12px;margin:2px 2px 0} .dticks span{position:absolute;font-size:10px;font-weight:700;letter-spacing:.06em;color:rgba(150,220,235,.74)}
.dkey{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:4px} .dkey span{display:inline-flex;align-items:center;gap:5px;font-size:10px;font-weight:700;letter-spacing:.07em;color:rgba(150,220,235,.74)} .dkey i{display:inline-block;width:8px;height:8px;border-radius:2px}
.pran{font-size:10px;font-weight:700;letter-spacing:.07em;color:rgba(61,255,168,.75);margin-top:5px} .pran.bad{color:#ff6b80}
.e{padding:10px 12px;text-align:center;font-size:11px;letter-spacing:.2em;color:rgba(150,200,215,.74)}
/* settings */
.set{display:grid;grid-template-columns:300px minmax(0,1fr);gap:16px;align-items:start}
.side{position:sticky;top:calc(74px + var(--sat));padding:12px;display:flex;flex-direction:column;gap:4px}
.sh{font-size:11px;font-weight:700;letter-spacing:.32em;color:#00fff7;padding:4px 10px 10px;text-shadow:0 0 6px rgba(0,255,247,.5)}
.menu{border-radius:14px;border:1px solid rgba(0,255,247,.08);background:rgba(0,255,247,.015)}
.menu.here{border-color:rgba(0,255,247,.22)}
.mh{display:flex;align-items:center;gap:10px;width:100%;padding:11px 12px;border-radius:14px;text-align:left;font-size:11.5px;font-weight:700;letter-spacing:.16em;text-transform:uppercase;color:#bfefff}
.mh ha-icon{--mdc-icon-size:19px;color:#5fd8e6;flex:none} .mh span{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mh u{text-decoration:none;font-size:10px;letter-spacing:0;font-weight:600;color:rgba(150,220,235,.74);border:1px solid rgba(0,255,247,.2);border-radius:9px;padding:1px 7px}
.mh .chev{--mdc-icon-size:18px;transition:transform .2s} .menu.open .chev{transform:rotate(180deg)}
.mh:hover{background:rgba(0,255,247,.05)} .menu.here .mh>ha-icon:first-child{color:#00fff7}
.mi{display:none;flex-direction:column;gap:2px;padding:0 6px 8px 14px} .menu.open .mi{display:flex}
.nav{display:flex;align-items:center;gap:12px;text-align:left;padding:10px 12px;border-radius:12px;border:1px solid transparent}
.nav ha-icon{--mdc-icon-size:20px;color:#5fd8e6;flex:none}
.nav span{display:flex;flex-direction:column;min-width:0} .nav b{font-weight:500;font-size:13.5px;color:#e6f5fa}
.nav i{font-style:normal;font-size:10.5px;color:rgba(150,220,235,.74);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nav:hover{background:rgba(0,255,247,.05)}
.nav span{flex:1}
.onoff{flex:none;font-style:normal;font-size:10px;font-weight:700;letter-spacing:.08em;padding:2px 7px;border-radius:8px;color:rgba(150,220,235,.74);border:1px solid rgba(150,220,235,.18)}
.onoff.on{color:#7fefff;border-color:rgba(0,255,247,.45);background:rgba(0,255,247,.08)}
.ssec{margin:12px 10px 4px;font-size:10px;font-weight:700;letter-spacing:.16em;color:rgba(127,239,255,.74)}
.sfind{display:flex;align-items:center;gap:8px;margin:2px 0 6px;padding:7px 11px;border-radius:12px;border:1px solid rgba(0,255,247,.25);background:rgba(0,255,247,.04)}
.sfind input{flex:1;min-width:0;background:none;border:none;outline:none} .sfind:focus-within{border-color:rgba(0,255,247,.6)}
#snav{display:flex;flex-direction:column;gap:4px}
.nav.on{border-color:rgba(0,255,247,.45);background:rgba(0,255,247,.09);box-shadow:0 0 12px rgba(0,255,247,.15)} .nav.on ha-icon{color:#00fff7}
.note{margin-top:8px;padding:10px;border-radius:10px;font-size:11px;color:#ffbe55;border:1px dashed rgba(255,190,85,.4)}
.body{padding:20px 22px;min-height:400px}
.bh{display:flex;align-items:center;gap:14px;margin-bottom:16px}
.bh>ha-icon{--mdc-icon-size:28px;color:#00fff7;filter:drop-shadow(0 0 6px rgba(0,255,247,.6))}
.bh>div:not(.chips){flex:1}
.bt{font-size:15px;font-weight:700;letter-spacing:.32em;color:#dff6fa} .bs{font-size:12px;color:rgba(150,220,235,.74);margin-top:3px}
.chips{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.chips span{font-size:10px;font-weight:700;letter-spacing:.07em;padding:3px 8px;border-radius:9px;color:#7fefff;border:1px solid rgba(0,255,247,.3)}
.add,.find{display:flex;align-items:center;gap:10px;margin-bottom:10px;padding:8px 12px;border-radius:12px;border:1px dashed rgba(0,255,247,.35);background:rgba(0,255,247,.03)}
.add .when{flex:none;width:120px;border-left:1px solid rgba(0,255,247,.2);padding-left:10px}
.find{border-style:solid;border-color:rgba(0,255,247,.15)}
.list .r{padding:9px 10px}
.r.mem b{cursor:text} .r.mem b:hover{color:#fff}
.r.edit{border-color:rgba(0,255,247,.5);background:rgba(0,255,247,.08)}
.tchname{display:block;width:100%;box-sizing:border-box;margin-top:10px;color:#e6f5fa;font:inherit}
.tchname,.r.edit input{flex:1;min-width:0;background:rgba(0,0,0,.25);border:1px solid rgba(0,255,247,.3);border-radius:8px;padding:6px 8px;outline:none}
.btn{flex:none;font-size:10px;font-weight:700;letter-spacing:.16em;padding:8px 16px;border-radius:10px;color:#041016;background:linear-gradient(90deg,#00c8ff,#00fff7);box-shadow:0 0 12px rgba(0,255,247,.35)}
.r.pmem{flex-wrap:wrap} .r.pmem b{flex:1 1 220px} .pmc{display:flex;align-items:center;gap:6px;flex:none;margin-left:auto} button.x{background:none;border:none;padding:0;font-family:inherit}
.pmc select,.pform select,.pform input:not([type=checkbox]){background:#0b1322;color:#e6f5fa;border:1px solid rgba(0,255,247,.25);border-radius:8px;padding:6px 8px;font:inherit;font-size:12px;min-height:32px}
.pform{display:grid;gap:12px;max-width:560px} .pform label{display:grid;gap:5px;font-size:12.5px;color:rgba(230,245,250,.93)} .pform .tick{grid-template-columns:20px 1fr;align-items:center} .pform .tick input{appearance:auto;width:18px;height:18px;margin:0;accent-color:#00fff7}
.pform .grown{display:grid;gap:12px} .pform[data-kind=child] .grown,.pform[data-kind=adult] .kid{display:none} .pform .hint{margin:0} .pform .row{display:flex;gap:8px} .btn.ghost.danger{color:#ff7088;border-color:rgba(255,90,120,.45)}
.pbar .btn{display:inline-flex;align-items:center;gap:6px} .pbar ha-icon{--mdc-icon-size:14px} .pbar{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px} .pcert{justify-content:flex-start;margin-bottom:8px} .pcert span span{all:unset}
.btn.sm{padding:6px 12px} .r.prop{flex-wrap:wrap;gap:8px} .r.prop .btn{flex:none} .btn[disabled]{opacity:.35;cursor:default} .btn.ghost{color:#7fefff;background:none;border:1px solid rgba(0,255,247,.35);box-shadow:none}
.bar{display:flex;align-items:center;justify-content:flex-end;gap:10px;margin-top:18px;padding-top:14px;border-top:1px solid rgba(0,255,247,.15);position:sticky;bottom:0}
/* Save stays in reach while a long page is scrolled. The card may not clip, or the bar sticks to the card instead of the screen. */
.set>.body{overflow:visible}
.savebar{z-index:1;margin:18px -12px 0;padding:12px;border-radius:14px;border:1px solid transparent;border-top-color:rgba(0,255,247,.15);background:#0b1322;flex-wrap:wrap}
.savebar.dirty{bottom:10px;border-color:rgba(255,190,85,.5);background:#0b1322;box-shadow:0 8px 30px #000a}
#status{overflow-wrap:anywhere}
.tin{min-width:0;padding:7px 10px;border-radius:10px;border:1px solid rgba(0,255,247,.3);background:rgba(0,0,0,.25)}
.lane>.card,.set>.body{scroll-margin:120px 0 90px}
[data-act]:focus-visible,.tabs button:focus-visible,.brief:focus-visible{outline:2px solid #00fff7;outline-offset:2px}
#status{flex:1;font-size:10px;font-weight:700;letter-spacing:.16em;color:rgba(150,220,235,.74)}
#status.ok{color:#3dffa8} #status.warn{color:#ffbe55} #status.bad{color:#ff7088;letter-spacing:.02em;font-weight:400;font-size:12px}
.formwrap{--primary-color:#00fff7;--accent-color:#00fff7;--primary-text-color:#e6f5fa;--secondary-text-color:rgba(150,220,235,.75);
  --disabled-text-color:rgba(150,220,235,.4);--divider-color:rgba(0,255,247,.18);--card-background-color:#0c1424;--secondary-background-color:#0c1424;
  --input-fill-color:rgba(0,255,247,.04);--mdc-text-field-fill-color:rgba(0,255,247,.04);--mdc-select-fill-color:rgba(0,255,247,.04);
  --mdc-theme-primary:#00fff7;--mdc-theme-surface:#0c1424;--mdc-theme-text-primary-on-background:#e6f5fa;
  --mdc-text-field-ink-color:#e6f5fa;--mdc-text-field-label-ink-color:rgba(150,220,235,.75);--mdc-text-field-idle-line-color:rgba(0,255,247,.3);
  --mdc-select-ink-color:#e6f5fa;--mdc-select-label-ink-color:rgba(150,220,235,.75);--mdc-select-idle-line-color:rgba(0,255,247,.3);
  --input-ink-color:#e6f5fa;--input-label-ink-color:rgba(150,220,235,.75);--input-idle-line-color:rgba(0,255,247,.3);--input-dropdown-icon-color:#7fefff;
  --ha-card-background:#0c1424;--sidebar-text-color:#e6f5fa;--state-icon-color:#00fff7;--paper-item-icon-color:#00fff7;
  --switch-checked-color:#00fff7;--switch-checked-button-color:#00fff7;--switch-checked-track-color:#0aa;
  --wa-color-neutral-fill-quiet:rgba(0,255,247,.06);--wa-color-neutral-fill-normal:rgba(0,255,247,.12);--wa-color-neutral-fill-loud:#5fd8e6;
  --wa-color-neutral-border-quiet:rgba(0,255,247,.22);--wa-color-neutral-border-normal:rgba(0,255,247,.35);--wa-color-neutral-border-loud:rgba(0,255,247,.6);
  --wa-color-neutral-on-quiet:#e6f5fa;--wa-color-neutral-on-normal:#e6f5fa;--wa-color-neutral-on-loud:#041016;
  --wa-color-brand-fill-quiet:rgba(0,255,247,.10);--wa-color-brand-fill-normal:rgba(0,255,247,.25);--wa-color-brand-fill-loud:#00fff7;
  --wa-color-brand-border-quiet:rgba(0,255,247,.35);--wa-color-brand-border-normal:#00c8d8;--wa-color-brand-border-loud:#00fff7;
  --wa-color-brand-on-quiet:#7fefff;--wa-color-brand-on-normal:#e6f5fa;--wa-color-brand-on-loud:#041016;
  --wa-color-text-quiet:rgba(150,220,235,.75);--wa-color-text-normal:#e6f5fa;--wa-color-surface-default:#0c1424;--wa-color-surface-raised:#101a2c;
  --wa-color-surface-border:rgba(0,255,247,.22);--wa-form-control-background-color:rgba(0,255,247,.04);--wa-form-control-border-color:rgba(0,255,247,.25);
  --wa-form-control-value-color:#e6f5fa;--wa-form-control-placeholder-color:rgba(150,220,235,.45);--wa-form-control-label-color:rgba(150,220,235,.8);
  --wa-form-control-hint-color:rgba(150,220,235,.6);
  --ha-color-fill-neutral-quiet-resting:rgba(0,255,247,.05);--ha-color-fill-neutral-quiet-hover:rgba(0,255,247,.09);--ha-color-fill-neutral-normal-resting:rgba(0,255,247,.10);
  --ha-color-fill-primary-quiet-resting:rgba(0,255,247,.10);--ha-color-fill-primary-normal-resting:rgba(0,255,247,.2);--ha-color-fill-primary-loud-resting:#00c8d8;
  --ha-color-on-primary-quiet:#7fefff;--ha-color-on-primary-normal:#e6f5fa;--ha-color-on-primary-loud:#041016;
  --ha-color-border-neutral-quiet:rgba(0,255,247,.22);--ha-color-border-neutral-normal:rgba(0,255,247,.35);
  --ha-color-text-primary:#e6f5fa;--ha-color-text-secondary:rgba(150,220,235,.75);--ha-color-form-background:rgba(0,255,247,.04);
  --ha-color-surface-default:#0c1424;--ha-color-on-neutral-quiet:#e6f5fa;--ha-color-on-neutral-normal:#e6f5fa;color-scheme:dark;
  --ha-color-form-background-hover:rgba(0,255,247,.08);--ha-color-form-background-disabled:rgba(0,255,247,.02);
  --ha-color-fill-neutral-quiet-active:rgba(0,255,247,.12);--ha-color-fill-neutral-normal-hover:rgba(0,255,247,.14);--ha-color-fill-neutral-normal-active:rgba(0,255,247,.18);
  --ha-color-fill-primary-quiet-hover:rgba(0,255,247,.14);--ha-color-fill-primary-quiet-active:rgba(0,255,247,.18);
  --mdc-ripple-color:#00fff7;--mdc-ripple-hover-opacity:.06;--mdc-ripple-focus-opacity:.1;--mdc-ripple-press-opacity:.12;
  --mdc-text-field-hover-line-color:#00fff7;--mdc-text-field-disabled-fill-color:rgba(0,255,247,.02);--mdc-select-hover-line-color:#00fff7;
  --input-hover-line-color:#00fff7;--input-disabled-fill-color:rgba(0,255,247,.02);--input-fill-color-hover:rgba(0,255,247,.08);
  --wa-form-control-background-color-hover:rgba(0,255,247,.08);--wa-color-neutral-fill-quiet-hover:rgba(0,255,247,.1);
  --primary-background-color:#0c1424;--secondary-background-color:#0c1424;--code-editor-background-color:#0c1424;--mdc-theme-background:#0c1424;
  --ha-dialog-surface-background:#0c1424;--mdc-dialog-content-ink-color:#e6f5fa;--list-item-hover-background-color:rgba(0,255,247,.08);
  color:#e6f5fa}
.formwrap ha-form{display:block;max-width:880px}
.vidcard{margin:14px 0;max-width:720px;padding:14px 16px;border:1px solid rgba(255,170,0,.4);border-radius:10px;background:rgba(255,170,0,.06)} .vidcard.ok{border-color:rgba(0,255,247,.35);background:rgba(0,255,247,.05)} .vidt{font-weight:700;letter-spacing:.08em;font-size:12px;margin-bottom:6px} .vids{opacity:.85;margin-bottom:10px} .vidcard .row{display:flex;gap:10px;flex-wrap:wrap} .vidcard a.btn{text-decoration:none}
.gamewrap{margin-top:18px;max-width:880px} .gamewrap .row{flex-wrap:wrap;margin:6px 0} .gamewrap .add select{background:rgba(0,255,247,.06);color:#e6f5fa;border:1px solid rgba(0,255,247,.25);border-radius:8px;padding:6px}
.spotgrid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:20px;align-items:start}
.restyle{flex-wrap:wrap;gap:6px} .restyle form{display:flex;gap:6px;flex:1;min-width:180px} .restyle input{flex:1;min-width:0;background:transparent;border:1px solid rgba(0,255,247,.3);border-radius:8px;color:inherit;padding:6px 8px}
.row{display:flex;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap} .row select{flex:1;min-width:0}
.snap{position:relative;border-radius:14px;overflow:hidden;border:1px solid rgba(0,255,247,.3);background:#000;aspect-ratio:16/9;user-select:none;touch-action:none}
.snap img{display:block;width:100%;height:100%;object-fit:fill;pointer-events:none}
.snap .nostill{height:100%;box-sizing:border-box;display:flex;align-items:center;padding:24px;text-align:left;font-size:13px;letter-spacing:normal;line-height:1.5;color:#cfeaf2;user-select:text}
.r.ev{align-items:flex-start}
.evthumb{flex:0 0 auto;width:96px;aspect-ratio:4/3;border-radius:6px;overflow:hidden;background:rgba(127,127,127,.15)}
.evthumb img{display:block;width:100%;height:100%;object-fit:cover}
.evdone>summary{cursor:pointer;padding:6px 0;opacity:.75;font-size:.8em;letter-spacing:.08em}
.snap.drawing{cursor:crosshair;border-color:#00fff7;box-shadow:0 0 16px rgba(0,255,247,.35)}
.box{position:absolute;border:2px solid #00fff7;border-radius:6px;box-shadow:0 0 10px rgba(0,255,247,.6), inset 0 0 18px rgba(0,255,247,.15);pointer-events:none}
.box span{position:absolute;left:-2px;top:-22px;font-size:10px;font-weight:700;letter-spacing:.12em;padding:2px 7px;border-radius:6px;background:#00fff7;color:#041016;white-space:nowrap;text-transform:uppercase}
.shape{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
.shape polygon{fill:rgba(0,255,247,.12);stroke:#00fff7;stroke-width:.5;vector-effect:non-scaling-stroke;filter:drop-shadow(0 0 4px rgba(0,255,247,.7))}
.shape.new polygon{fill:rgba(255,190,85,.12);stroke:#ffbe55;stroke-dasharray:4 3}
.dotp{position:absolute;width:10px;height:10px;margin:-5px 0 0 -5px;border-radius:50%;background:#ffbe55;box-shadow:0 0 6px #ffbe55;pointer-events:none}
.box.lbl span{top:-22px}
.r input.alias{flex:1;min-width:80px;font-size:11.5px;background:rgba(0,0,0,.2);border:1px solid rgba(0,255,247,.18);border-radius:8px;padding:4px 8px;outline:none}
.box.new{border-style:dashed;border-color:#ffbe55;box-shadow:0 0 10px rgba(255,190,85,.5)} .box.new span{background:#ffbe55}
.spmsg{min-height:16px;font-size:12px;color:#7fefff;margin:4px 2px} .spmsg.ans{font-size:13.5px;line-height:1.45;color:#e6f5fa}
@media (max-width: 1100px){ .spotgrid{grid-template-columns:1fr} }
.pill{font-size:10px;font-weight:700;letter-spacing:.07em;padding:3px 8px;border-radius:9px;color:rgba(150,220,235,.74);border:1px solid rgba(150,220,235,.2)}
.pill.on{color:#00fff7;border-color:rgba(0,255,247,.5)} .pill.warn{color:#ffbe55;border-color:rgba(255,190,85,.5)}
.night{flex-wrap:wrap} .night span{font-size:12px;color:rgba(150,220,235,.80)} .night input[type=time]{flex:none;width:auto;background:rgba(0,0,0,.25);border:1px solid rgba(0,255,247,.3);border-radius:8px;padding:4px 8px;color-scheme:dark}
.mllist{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(360px,100%),1fr));gap:12px;margin-top:6px}
.ml{padding:12px 14px} .ml .r{margin:0;background:none;border:none;padding:0 0 6px} .ml.off{opacity:.55} .doc.bad{border-left:3px solid var(--bad,#ff6b80)} .doc.warn{border-left:3px solid var(--warn,#ffbe55)} .doc.ok ha-icon{color:var(--ok,#3dffa8)} .x.pin ha-icon{color:var(--accent,#00fff7)} .x ha-icon{--mdc-icon-size:16px}
.r ha-icon.lit,.ml ha-icon.lit{color:#ffd76a;filter:drop-shadow(0 0 6px rgba(255,215,106,.7))}
.mlsub{display:flex;align-items:center;gap:6px;font-size:11.5px;color:rgba(150,220,235,.75);margin:2px 0 8px} .mlsub ha-icon{--mdc-icon-size:14px;color:#5fd8e6}
.doclist{display:flex;flex-direction:column;gap:18px;margin-top:6px}
.docsum{display:flex;align-items:center;gap:10px;padding:12px 14px;border:1px solid rgba(61,255,168,.35);border-radius:14px;background:rgba(61,255,168,.06)}
.docsum ha-icon{color:var(--ok,#3dffa8)} .docsum b{font-size:14px} .docsum span{margin-left:auto;font-size:11px;letter-spacing:.08em;color:rgba(150,220,235,.74)}
.docsum.warn{border-color:rgba(255,190,85,.45);background:rgba(255,190,85,.07)} .docsum.warn ha-icon{color:var(--warn,#ffbe55)}
.docprobs{display:grid;gap:10px} .docprob{padding:12px 14px} .docprob .r{margin:0;background:none;border:none;padding:0 0 6px}
.docfix{font-size:12px;color:#e6f7fa;padding:8px 10px;border-radius:8px;background:rgba(255,255,255,.04)}
.docarea .h{margin-top:0} .docshared{font-size:11.5px;color:rgba(150,220,235,.74);margin:-2px 2px 8px}
.docgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(230px,100%),1fr));gap:8px}
.doctile{display:flex;align-items:flex-start;gap:8px;padding:9px 12px;border:1px solid rgba(0,255,247,.14);border-radius:10px;background:rgba(0,255,247,.03);min-width:0}
.doctile ha-icon{--mdc-icon-size:16px;color:var(--ok,#3dffa8);flex:0 0 auto;margin-top:1px}
.doctile span{display:flex;flex-direction:column;gap:2px;min-width:0} .doctile b{font-size:12.5px;font-weight:500;overflow-wrap:anywhere} .doctile i{font-style:normal;font-size:11px;color:rgba(150,220,235,.74);overflow-wrap:anywhere}
.chips.left{justify-content:flex-start}
.mlform{margin-top:14px;border-color:rgba(0,255,247,.55)} .row.end{justify-content:flex-end;margin-top:10px} .row.end .spmsg{flex:1;color:#ff7088}
.tg{position:relative;flex:none;width:34px;height:18px;cursor:pointer} .tg input{position:absolute;opacity:0;width:100%;height:100%;margin:0;cursor:pointer}
.tg i{position:absolute;inset:0;border-radius:9px;background:rgba(150,220,235,.2);transition:.2s;pointer-events:none}
.tg i::after{content:"";position:absolute;left:2px;top:2px;width:14px;height:14px;border-radius:50%;background:#9bb;transition:.2s}
.tg input:checked+i{background:rgba(0,255,247,.35)} .tg input:checked+i::after{left:18px;background:#00fff7;box-shadow:0 0 6px #00fff7}
.tlp{max-width:1100px}
.filters{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
.filters button{font-size:10px;font-weight:700;letter-spacing:.08em;padding:5px 10px;border-radius:10px;color:rgba(150,220,235,.74);border:1px solid rgba(0,255,247,.18)}
.filters button b{font-weight:700;color:#7fefff;margin-left:4px} .filters button.on{color:#041016;background:#00fff7;border-color:#00fff7} .filters button.on b{color:#041016}
.day{font-size:10px;font-weight:700;letter-spacing:.3em;color:#00fff7;margin:16px 0 8px;padding-bottom:6px;border-bottom:1px solid rgba(0,255,247,.18)}
.tli{display:grid;grid-template-columns:48px 30px minmax(0,1fr) auto;align-items:center;gap:10px;padding:6px 4px;position:relative}
.tli.focus,.context-anchor{background:rgba(0,255,247,.08);outline:1px solid rgba(0,255,247,.45);border-radius:10px}
.tli .tm{font-size:11px;font-weight:700;color:rgba(150,220,235,.74);text-align:right}
.tli .dot{width:28px;height:28px;border-radius:50%;display:flex;align-items:center;justify-content:center;border:1px solid rgba(0,255,247,.35);background:rgba(0,255,247,.06)}
.tli .dot ha-icon{--mdc-icon-size:15px;color:#00fff7}
.tli .tx{min-width:0} .tli .tx b{display:block;font-weight:400;font-size:13px;line-height:1.4;color:#e6f5fa;overflow-wrap:anywhere} .tli .tx i{display:block;font-style:normal;font-size:11px;line-height:1.35;color:rgba(150,220,235,.74);margin-top:2px;overflow-wrap:anywhere}
.tli s{text-decoration:none;font-size:10px;font-weight:700;letter-spacing:.07em;padding:2px 7px;border-radius:8px;color:#7fefff;border:1px solid rgba(0,255,247,.3)}
.tl-end{display:flex;align-items:center;gap:4px;justify-content:flex-end}.tl-end button{padding:5px;flex:none}.tl-end ha-icon{--mdc-icon-size:15px}
.tli.k-held,.tli.k-noticed{opacity:.65} .tli.k-health .dot{border-color:rgba(255,190,85,.5)} .tli.k-health .dot ha-icon{color:#ffbe55}
.tli.k-visitor .dot{border-color:rgba(61,255,168,.5)} .tli.k-visitor .dot ha-icon{color:#3dffa8} .tli.k-light .dot ha-icon{color:#ffd76a} .tli.k-critical .dot{border-color:#ff5a78;background:rgba(255,80,110,.15)} .tli.k-critical .dot ha-icon{color:#ff5a78}
.modes{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.mode{display:flex;align-items:center;gap:6px;font-size:10px;font-weight:700;letter-spacing:.08em;padding:5px 11px;border-radius:12px;color:rgba(150,220,235,.75);border:1px solid rgba(0,255,247,.25)}
.mode ha-icon{--mdc-icon-size:14px} .mode.lit{color:#00fff7;border-color:rgba(0,255,247,.55)} .mode.run{color:#e6f5fa;border-color:rgba(0,255,247,.4);background:rgba(0,255,247,.06)} .mode.on{color:#041016;background:#ffbe55;border-color:#ffbe55;box-shadow:0 0 12px rgba(255,190,85,.45)}
.digest{display:flex;align-items:center;gap:12px;margin-bottom:14px;padding:12px 14px;border-radius:14px;border:1px solid rgba(0,255,247,.35);background:rgba(0,255,247,.06)}
.digest>ha-icon{--mdc-icon-size:22px;color:#00fff7;flex:none} .digest .dt{flex:1;min-width:0}
.digest .dt b{display:block;font-weight:400;font-size:13.5px;line-height:1.45;color:#e6f5fa} .digest .dt i{display:block;font-style:normal;font-size:10px;font-weight:700;letter-spacing:.10em;color:rgba(150,220,235,.74);margin-top:4px}
.en{display:grid;grid-template-columns:120px minmax(0,1fr) 54px;align-items:center;gap:8px;margin-bottom:7px;font-size:11.5px}
.en span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:rgba(230,245,250,.9)} .en u{text-decoration:none;text-align:right;font-weight:700;font-size:10.5px;color:#7fefff}
.bar2{position:relative;height:7px;border-radius:4px;background:rgba(0,255,247,.08)} .bar2 i{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:linear-gradient(90deg,#00a8ff,#00fff7)}
.bar2 b{position:absolute;top:-3px;width:2px;height:13px;background:rgba(255,255,255,.7);border-radius:1px}
.en.hot .bar2 i{background:linear-gradient(90deg,#ff9a3d,#ff5a78)} .en.hot u{color:#ff7088}
.tli.k-energy .dot ha-icon{color:#ffbe55} .tli.k-security .dot ha-icon{color:#ff7088}
/* lists on the House, Mind and Security tabs: rows in a card in the column they belong with */
.mgrow{width:100%;text-align:left;cursor:pointer;font:inherit}
.mgrow u{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mgrow .go,.hc .go{--mdc-icon-size:18px;color:rgba(150,220,235,.74);flex:none}
.mgrow:hover{border-color:rgba(0,255,247,.4);background:rgba(0,255,247,.07)} .mgrow:hover .go{color:#00fff7}
.mgrow:focus-visible,.hc:focus-visible,.shb:focus-visible{outline:2px solid #00fff7;outline-offset:2px}
/* the editor for one of those lists: a sheet over the page */
.sheet{padding:4vh 16px 16px;align-items:flex-start}
.sheetc{width:100%;max-width:1500px;margin:0 auto;max-height:92vh;padding:0;display:flex;flex-direction:column}
.sheetc>.body{flex:1 1 auto;min-height:0;overflow-y:auto;padding:20px 22px;scrollbar-width:thin;scrollbar-color:rgba(0,255,247,.3) transparent}
.sheetc .bh{padding-right:48px}
.wsx{position:absolute;top:14px;right:14px;z-index:2;display:flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:10px;
  color:rgba(150,220,235,.75);border:1px solid rgba(0,255,247,.18);background:rgba(4,12,20,.7)}
.wsx ha-icon{--mdc-icon-size:18px} .wsx:hover,.wsx:focus-visible{color:#00fff7;border-color:rgba(0,255,247,.45);outline:none}
/* Settings front page */
.shist{padding:8px} .shist .r{margin-bottom:5px} .shist small{display:block} .sundo{flex:none;display:flex;align-items:center;gap:5px;padding:5px 10px;font-size:10px;letter-spacing:.12em} .sundo ha-icon{--mdc-icon-size:14px}
.shb{display:flex;align-items:center;gap:8px;width:100%;text-align:left;border-radius:10px} .shb ha-icon{--mdc-icon-size:16px} .shb:hover{background:rgba(0,255,247,.05)}
.hsec{margin:20px 2px 8px;font-size:11px;font-weight:700;letter-spacing:.18em;text-transform:uppercase;color:rgba(127,239,255,.74)}
.hrow,.hgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.hc{display:flex;align-items:center;gap:12px;min-width:0;padding:13px 14px;border-radius:14px;text-align:left;border:1px solid rgba(0,255,247,.14);background:rgba(0,255,247,.03)}
.hc>ha-icon:first-child{--mdc-icon-size:22px;color:#5fd8e6;flex:none}
.hc span{display:flex;flex-direction:column;gap:2px;flex:1;min-width:0}
.hc b{font-size:14px;font-weight:500;color:#e6f5fa}
.hc i{font-style:normal;font-size:11px;line-height:1.35;color:rgba(150,220,235,.74);display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.hc em{flex:none;font-style:normal;font-size:10px;font-weight:600;color:rgba(150,220,235,.75);border:1px solid rgba(0,255,247,.2);border-radius:9px;padding:1px 8px}
.hc:hover{border-color:rgba(0,255,247,.4);background:rgba(0,255,247,.07)} .hc:hover>ha-icon:first-child{color:#00fff7}
.hc.act{border-color:rgba(0,255,247,.3);background:linear-gradient(160deg,rgba(0,200,255,.09),rgba(0,255,247,.03))}
@media (max-width: 1100px){ .hrow,.hgrid{grid-template-columns:repeat(2,minmax(0,1fr))} }
.hx{flex:none;display:flex;align-items:center;justify-content:center;width:28px;height:28px;margin-left:6px;border-radius:8px;color:rgba(150,220,235,.74);border:1px solid rgba(0,255,247,.14);background:transparent}
.hx ha-icon{--mdc-icon-size:16px} .hx:hover,.hx:focus-visible{color:#00fff7;border-color:rgba(0,255,247,.45);outline:none} .hx:disabled{opacity:.4}
/* the longest settings pages fold into sections */
.sec{margin:0 0 10px;border-radius:14px;border:1px solid rgba(0,255,247,.1);background:rgba(0,255,247,.015)}
.sec[open]{border-color:rgba(0,255,247,.22)}
.sec>summary{display:flex;align-items:center;gap:10px;padding:12px 14px;cursor:pointer;list-style:none;border-radius:14px;
  font-size:11.5px;font-weight:700;letter-spacing:.16em;text-transform:uppercase;color:#bfefff}
.sec>summary::-webkit-details-marker{display:none}
.sec>summary:hover{background:rgba(0,255,247,.04)} .sec>summary:focus-visible{outline:2px solid #00fff7;outline-offset:-2px}
.sec>summary span{flex:1}
.sec>summary em{font-style:normal;font-size:10px;letter-spacing:0;font-weight:600;color:rgba(150,220,235,.74);border:1px solid rgba(0,255,247,.2);border-radius:9px;padding:1px 7px}
.sec>summary .chev{--mdc-icon-size:18px;color:rgba(150,220,235,.74);transition:transform .2s} .sec[open]>summary .chev{transform:rotate(180deg)}
.sec>ha-form{display:block;padding:2px 14px 14px}
@media (max-width: 720px){ .hrow,.hgrid{grid-template-columns:1fr} .sheet{padding:0} .sheetc{max-height:100dvh;height:100dvh;border-radius:0} .sheetc>.body{padding:14px 12px} .sh.shb{display:flex} .mgrow u{display:none} }
@media (prefers-reduced-motion: reduce){ .sec>summary .chev{transition:none} }
@media (max-width: 1100px){ .cols{grid-template-columns:1fr 1fr} .rm{display:none} .set{grid-template-columns:230px minmax(0,1fr)} .nav i{display:none} }
/* narrow screens: asking gets its own row instead of going away */
@media (max-width: 899px){ .top{flex-wrap:wrap;height:auto;min-height:calc(56px + var(--sat));row-gap:0;padding-bottom:8px !important} .top .ttl{flex:0 1 auto;min-width:0;letter-spacing:.2em;overflow:hidden;text-overflow:ellipsis} .tabs button{letter-spacing:.06em;padding:5px 8px} .top .brief{margin-left:auto} .ask{order:9;flex:1 1 100%;max-width:none;margin:0} .side{top:calc(118px + var(--sat))} }
@media (max-width: 720px){ .page{padding:10px} .top{padding:var(--sat) max(8px, var(--sar)) 0 max(8px, var(--sal));gap:6px} .top .ttl{letter-spacing:.2em;font-size:12px;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1} .tabs{margin-left:0} .tabs button{padding:6px 9px} .brief span{display:none} .brief{padding:6px 8px}
  .tli{align-items:start} .tli .tm{padding-top:6px} .card{padding:12px} .body{padding:14px 12px} .en{grid-template-columns:90px minmax(0,1fr) 46px} .reply{margin:8px 10px 0} .reply .q{display:none}
  .r{flex-wrap:wrap} .r b{white-space:normal} .formwrap ha-form{max-width:100%} .spotgrid{gap:12px} .digest{flex-wrap:wrap;align-items:flex-start} .digest .dt{flex:1 1 calc(100% - 40px)} .digest .dt b{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:4;overflow:hidden;cursor:pointer} .digest.open .dt b{-webkit-line-clamp:unset;display:block} .digest .btn{flex:1 1 100%;text-align:center;justify-content:center} .filters{flex-wrap:nowrap;overflow-x:auto;padding-bottom:4px} .filters button{flex:none} .modes{justify-content:center} .tli{grid-template-columns:40px 28px minmax(0,1fr)} .tli:has(.tl-end button){grid-template-columns:40px 28px minmax(0,1fr) auto} .tl-end:not(:has(button)){display:none} .tli s{display:none} .add .when{width:84px}  .cols{grid-template-columns:1fr} .head{flex-direction:column;text-align:center} .head img{width:120px;height:120px} .ti{font-size:22px} .st{justify-content:center;flex-wrap:wrap} .st .s{flex:1 1 calc(33.3% - 8px)}
  .set{grid-template-columns:1fr} .side{position:static;padding:8px 0} .sh{display:none} .nav i{display:none} .nav{padding:8px 10px} .top{padding-top:calc(var(--sat) + 8px)}
  .tabs{position:fixed;left:0;right:0;bottom:0;z-index:5;margin:0;gap:0;padding:4px max(4px,var(--sar)) calc(4px + var(--sab)) max(4px,var(--sal));border-radius:0;border-width:1px 0 0;background:#080d19}
  .tabs button{flex:1 1 0;min-width:0;flex-direction:column;gap:3px;min-height:48px;justify-content:center;padding:4px 0;letter-spacing:.02em} .tabs button ha-icon{--mdc-icon-size:20px}
  .side[data-at="home"] #snav>:not(.note),.side[data-at="page"] #snav>:not(.here,.note){display:none}
  .page{padding-bottom:calc(74px + var(--sab))} .savebar{bottom:calc(58px + var(--sab))} .savebar.dirty{bottom:calc(66px + var(--sab))} .sheetc .savebar{bottom:0} }
.frigatehealth summary{cursor:pointer;font-size:11px;color:#9be4e9}
.hscore summary{cursor:pointer;font-size:11px;color:#9be4e9;margin:4px 0} .hscore .hsn{display:block;font-size:10px;color:#a8bccb;margin-top:4px}
.frigatehealth small{display:block;flex-basis:100%;font-size:10px;color:#a8bccb;overflow-wrap:anywhere}
.frigatehealth .r:first-of-type{margin-top:8px}
/* Tablet and up: Overview, House, Mind and Security fit the screen. The cards share the height with no gaps,
   and a long list scrolls inside its own card (no visible scroll bar). Small or short screens keep the flowing page. */
@media (min-width: 900px) and (min-height: 520px){
  :host([view="overview"]),:host([view="house"]),:host([view="mind"]),:host([view="security"]){overflow-y:hidden}
  #ov,#hp,#mp,#scp{height:calc(100vh - 56px - var(--sat) - var(--sab));height:calc(100dvh - 56px - var(--sat) - var(--sab));display:flex;flex-direction:column;gap:10px;padding:10px 12px}
  #ov>*,#mp>*{margin-top:0}
  #ov>.card.head,#ov>.warnbar,#mp>.warnbar,#mp>.brain,#hp>.card.rooms{flex:none;margin:0}
  .lanes{flex:1 1 auto;min-height:0;margin-top:0;gap:10px;align-items:stretch !important}
  .lanes{grid-template-columns:none !important;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr)}
  .ov3>.lane:nth-child(3){display:flex !important;grid-column:auto !important}
  .lane{gap:10px;min-height:0;overflow-y:auto;scrollbar-width:none} .lane::-webkit-scrollbar{display:none}
  .lanes>.lane:not(:has(>.card:not([hidden]))){display:none !important}
  .lane>.lt{flex:none;margin:0 4px -2px}
  .lane>.card{flex:none;padding:10px 12px}
  #ov .lane>.card.said{flex:1 1 auto;min-height:160px;overflow-y:auto;scrollbar-width:none} #ov .lane>.card.said::-webkit-scrollbar{display:none}
  .card .h{margin-bottom:7px}
  .r{padding:5px 9px;margin-bottom:4px}
  .head{gap:14px;padding:10px 14px}
  .head img{width:84px;height:84px;border-radius:14px}
  .ti{font-size:21px}
  .st{margin-top:7px}
  .s{padding:5px 8px}
  .s .n{font-size:17px}
  .brh{gap:16px}
  .wbars{min-height:70px}
  .tchips{margin-top:8px}
}
/* ---------- the command-centre look ---------- */
:host{background:radial-gradient(ellipse at 50% 42%, rgba(0,190,220,.075), transparent 46%), radial-gradient(ellipse at 50% 120%, rgba(0,90,160,.12), transparent 55%), #02060d}
.top{background:rgba(2,6,13,.88);border-bottom-color:transparent}
.tabs{border-radius:16px;border-color:rgba(0,255,247,.2);background:rgba(3,14,22,.8)}
.tabs button{border:1px solid transparent} @media (min-width: 1000px){ .tabs button{padding:7px 14px} }
.tabs button.on{border-color:rgba(0,255,247,.65);background:linear-gradient(180deg,rgba(0,255,247,.2),rgba(0,255,247,.06));box-shadow:0 0 16px rgba(0,255,247,.22), inset 0 0 12px rgba(0,255,247,.12);color:#eaffff}
.card{border-radius:18px;background:linear-gradient(170deg, rgba(5,20,30,.88), rgba(3,10,18,.92));border-color:rgba(0,255,247,.2);box-shadow:0 0 22px rgba(0,200,220,.07), inset 0 0 26px rgba(0,255,247,.03)}
.lane>.card::before,.rooms.card::before,.body.card::before,.wizc::before{content:"";position:absolute;top:0;left:20px;width:46px;height:2px;border-radius:0 0 2px 2px;background:#00fff7;box-shadow:0 0 10px 1px rgba(0,255,247,.75)}
.h em{border-color:rgba(0,255,247,.28);background:none}
.r{border-color:transparent;background:rgba(0,255,247,.03)}
.r+.r{margin-top:0}
.r.warn{border-color:rgba(255,190,85,.42);background:linear-gradient(90deg,rgba(255,180,60,.12),rgba(255,180,60,.02))}
.r.bad{border-color:rgba(255,90,120,.42);background:linear-gradient(90deg,rgba(255,80,110,.13),rgba(255,80,110,.02))}
.tt{border-color:rgba(0,255,247,.13);background:rgba(0,255,247,.03);padding:10px 12px} .tt b{font-size:25px;color:#00fff7;font-weight:500;text-shadow:0 0 14px rgba(0,255,247,.45)}
.tt.warm b{color:#ffbe55;text-shadow:0 0 14px rgba(255,190,85,.45)}

/* Overview: the core, with the day around it */
.head{display:grid;grid-template-columns:minmax(84px,1fr) minmax(0,340px) minmax(84px,1fr);grid-template-areas:"clk clk st" "sl core sr" "room room room" "modes modes modes";gap:10px 14px;align-items:center;overflow:visible;background:none;border:none;box-shadow:none}
.hinfo{display:contents}
.hinfo>.e{grid-column:1/-1}
.hcore{grid-area:core;position:relative;width:100%;aspect-ratio:1;margin:12px auto 8px;max-width:var(--dial,340px)}
.horb{position:absolute;inset:14.5%;border-radius:50%;overflow:hidden}
.horb::before{content:"";position:absolute;inset:0;border-radius:50%;background:radial-gradient(circle,rgba(0,255,247,.16),transparent 68%)}
.horb canvas{position:absolute;inset:0;width:100% !important;height:100% !important;mix-blend-mode:screen;-webkit-mask:radial-gradient(circle,#000 60%,transparent 71%);mask:radial-gradient(circle,#000 60%,transparent 71%)}
.head .horb img{position:absolute;inset:16%;width:68%;height:68%;border-radius:50%;object-fit:cover;box-shadow:0 0 40px rgba(0,255,247,.4)} .horb.live img{display:none}
.hdial{position:absolute;inset:0} .hdial svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.hdial path{fill:none;stroke-linecap:round} .hdial .tk{stroke:rgba(0,255,247,.2);stroke-width:1} .hdial .tk.hr{stroke:rgba(0,255,247,.6);stroke-width:1.4}
.hdial .gone{stroke:#00fff7;stroke-width:2.4;filter:drop-shadow(0 0 5px rgba(0,255,247,.9))} .hdial .left{stroke:rgba(0,255,247,.17);stroke-width:1.6;stroke-dasharray:1 5}
.hdial .sleep{stroke:#5b7cff;stroke-width:3;opacity:.75} .hdial .alarm{fill:#ffbe55;filter:drop-shadow(0 0 5px #ffbe55)}
.hdial .db0{stroke:rgba(0,255,247,.07);stroke-width:13;stroke-linecap:butt} .hdial .db{stroke-width:13;stroke-linecap:butt;stroke:#00b8d9}
.hdial .spoke{stroke:#b48cff} .hdial .outside{stroke:#ffa94d} .hdial .you{stroke:#3dffa8}
.hdial path.hand{stroke:#fff;stroke-width:1.8;filter:drop-shadow(0 0 4px #00fff7)} .hdial circle.hand{fill:#fff;filter:drop-shadow(0 0 6px #00fff7)}
.hdial span{position:absolute;transform:translate(-50%,-50%);font-size:10px;font-weight:700;letter-spacing:.06em;color:rgba(150,220,235,.74)}
.hclk{grid-area:clk;align-self:start} .hclk b{display:block;font-size:44px;line-height:1;font-weight:600;letter-spacing:.03em;color:#fff;text-shadow:0 0 22px rgba(0,255,247,.45)} .hclk span{display:block;margin-top:7px;font-size:10px;font-weight:700;letter-spacing:.2em;color:rgba(150,220,235,.74)}
.hst{grid-area:st;align-self:start;justify-self:end;text-align:right} .hst b{display:inline-flex;align-items:center;gap:8px;padding:8px 13px;border-radius:13px;font-size:11px;font-weight:700;letter-spacing:.14em;color:#eaffff;border:1px solid rgba(0,255,247,.5);background:rgba(0,255,247,.07)} .hst ha-icon{--mdc-icon-size:16px;color:#00fff7} .hst span{display:block;margin-top:7px;font-size:10px;font-weight:700;letter-spacing:.12em;color:rgba(150,220,235,.74)}
.hst.warn b{border-color:rgba(255,190,85,.7);background:rgba(255,190,85,.08)} .hst.warn ha-icon,.hst.warn span{color:#ffbe55}
.sats{display:flex;flex-direction:column;gap:12px;min-width:0} .sl{grid-area:sl} .sr{grid-area:sr}
.sat{display:grid;grid-template-columns:auto minmax(0,1fr);gap:1px 8px;align-items:center;width:100%;padding:10px 12px;border-radius:14px;text-align:left;border:1px solid rgba(0,255,247,.2);background:linear-gradient(170deg,rgba(5,22,32,.9),rgba(3,10,18,.9))}
.sat ha-icon{--mdc-icon-size:17px;color:#00fff7;opacity:.85} .sat .n{font-size:22px;line-height:1.1;font-weight:600;color:#00fff7;text-shadow:0 0 14px rgba(0,255,247,.55)} .sat .l{grid-column:1/-1;font-size:10px;font-weight:700;letter-spacing:.1em;color:rgba(150,220,235,.74);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sat.warn{border-color:rgba(255,190,85,.55)} .sat.warn .n,.sat.warn ha-icon{color:#ffbe55;text-shadow:0 0 14px rgba(255,190,85,.5)}
button.sat:hover{border-color:rgba(0,255,247,.6);background:rgba(0,255,247,.09)} button.sat:focus-visible{outline:2px solid #00fff7;outline-offset:2px}
.hroom{grid-area:room;display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto;gap:0 24px;align-items:center} .hroom small{font-size:10px;font-weight:700;letter-spacing:.2em;color:rgba(150,220,235,.74)} .hroom>b{grid-row:2;font-size:27px;line-height:1.15;font-weight:500;color:#fff;text-shadow:0 0 18px rgba(0,255,247,.4)}
.hroom .rm{grid-column:2;grid-row:1/3;width:auto;display:flex;gap:12px;min-width:0} .hroom .rm .b{flex:1 1 0;min-width:0;flex-direction:column;align-items:stretch;gap:5px;margin:0} .hroom .rm .b span{width:auto} .hroom .rm .b div{flex:none;height:4px}
.head .modes{grid-area:modes;margin:0;justify-content:center} .mode{padding:8px 14px;border-radius:13px;background:rgba(3,14,22,.7)}
.dkey{justify-content:space-between} .dkey span{letter-spacing:.05em}

/* Mind: the memory map */
.brain{display:flex;flex-direction:column}
.mmap{position:relative;height:340px;margin:0 -6px} .mmapc,.mmapc canvas{position:absolute;inset:0;width:100%;height:100%} .mmapc canvas{cursor:crosshair}
.mk{position:absolute;transform:translate(-50%,-50%);display:flex;align-items:center;gap:5px;padding:4px 9px;border-radius:10px;font-size:10px;font-weight:700;letter-spacing:.1em;white-space:nowrap;color:#dff6fa;background:rgba(2,8,15,.72);border:1px solid color-mix(in srgb,var(--k) 38%,transparent)} .mk ha-icon{--mdc-icon-size:13px;color:var(--k)} .mk b{color:var(--k)} .mk:hover,.mk:focus-visible{border-color:var(--k);outline:none;box-shadow:0 0 12px color-mix(in srgb,var(--k) 40%,transparent)}
.mmapt{position:absolute;z-index:2;max-width:250px;transform:translate(-50%,calc(-100% - 14px));padding:8px 12px;border-radius:12px;font-size:12.5px;line-height:1.35;color:#f2fdff;background:rgba(3,14,22,.95);border:1px solid rgba(0,255,247,.5);box-shadow:0 0 20px rgba(0,255,247,.2);pointer-events:none} .mmapt.under{transform:translate(-50%,18px)}
.brh{gap:18px} .brh .s{background:none;border:none;border-left:2px solid rgba(0,255,247,.35);border-radius:0;padding:2px 10px} .brh .s .n{font-size:22px;font-weight:600;color:#00fff7;text-shadow:0 0 14px rgba(0,255,247,.5)} .brh .s.warn .n{color:#ffbe55}
.ltrend{position:relative;height:74px;margin:0 0 10px} .ltrend svg{width:100%;height:100%;overflow:visible} .ltrend .a{fill:rgba(0,255,247,.09)} .ltrend .l{fill:none;stroke:#00fff7;stroke-width:2;vector-effect:non-scaling-stroke;filter:drop-shadow(0 0 5px rgba(0,255,247,.8))} .ltrend i{position:absolute;right:-4px;width:9px;height:9px;margin-top:-4px;border-radius:50%;background:#fff;box-shadow:0 0 10px 2px #00fff7}
.lgs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-bottom:10px} .lg{display:flex;flex-direction:column;align-items:center;gap:8px;text-align:center} .lg>b{font-weight:400;font-size:12px;line-height:1.35;color:rgba(230,245,250,.93)} .lg small{display:block;margin-top:3px;font-size:10.5px;line-height:1.35;color:rgba(150,220,235,.74)}
.ring{position:relative;width:76px;height:76px} .ring svg{width:100%;height:100%;transform:rotate(-90deg)} .ring circle{fill:none;stroke:rgba(0,255,247,.13);stroke-width:5} .ring .v{stroke:#00fff7;stroke-linecap:round;filter:drop-shadow(0 0 4px rgba(0,255,247,.8))} .ring i{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-style:normal;font-size:20px;font-weight:600;color:#fff} .lg .ring i small{margin:4px 0 0 1px;font-size:10px}

/* House: rooms */
.rgrid{gap:9px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))} .rt{padding:11px 13px;gap:5px;border-radius:15px;background:linear-gradient(170deg,rgba(5,20,30,.7),rgba(3,10,18,.7))} .rt .rtemp{font-size:27px;font-weight:600;color:#00fff7;text-shadow:0 0 14px rgba(0,255,247,.4)}
.rt.lit{border-color:rgba(255,200,90,.42);background:radial-gradient(ellipse at 80% 0%,rgba(255,200,90,.2),transparent 60%),rgba(5,16,24,.8)} .rt.here{border-color:#00fff7;box-shadow:0 0 18px rgba(0,255,247,.22), inset 0 0 18px rgba(0,255,247,.12)}

/* Settings: the control deck */
.body .bh>ha-icon{padding:11px;border-radius:15px;border:1px solid rgba(0,255,247,.35);background:rgba(0,255,247,.07)} .bt{font-size:19px;letter-spacing:.24em}
.deckn{position:relative;flex:none !important;display:flex;align-items:center;gap:12px} .deckn svg{width:66px;height:66px;transform:rotate(-90deg)} .deckn circle{fill:none;stroke:rgba(0,255,247,.14);stroke-width:6} .deckn circle.on{stroke:#00fff7;filter:drop-shadow(0 0 3px rgba(0,255,247,.8))} .deckn b{position:absolute;left:0;width:66px;text-align:center;font-size:21px;font-weight:600;color:#fff} .deckn small{font-size:11px;font-weight:600;color:rgba(200,235,245,.8)} .deckn span{font-size:12px;color:rgba(200,235,245,.85)}
.hrow,.hgrid{gap:12px} .hc{border-radius:16px;border-color:rgba(0,255,247,.17);background:linear-gradient(170deg,rgba(6,24,35,.75),rgba(3,10,18,.75));transition:border-color .15s,box-shadow .15s}
.hc>ha-icon:first-child{padding:10px;border-radius:13px;background:rgba(0,255,247,.06);color:#5fd8e6} .hc:hover{border-color:rgba(0,255,247,.6);box-shadow:0 0 20px rgba(0,255,247,.14)}
.hc.deck{position:relative;padding-bottom:26px} .hc.lit>ha-icon:first-child{color:#00fff7;background:rgba(0,255,247,.13);box-shadow:0 0 16px rgba(0,255,247,.2)} .hc.lit em{color:#eaffff;border-color:rgba(0,255,247,.55)}
.lights{position:absolute;left:16px;right:16px;bottom:11px;display:flex;gap:5px;text-decoration:none} .hc .lights i{flex:1;height:3px;margin:0;border-radius:2px;background:rgba(0,255,247,.3)} .hc .lights i.on{background:#00fff7;box-shadow:0 0 8px rgba(0,255,247,.8)} .hc .lights i.off{background:rgba(150,220,235,.13)}
.find.sfind{border-color:rgba(0,255,247,.4);background:rgba(0,255,247,.06)}
.menu.here{background:rgba(0,255,247,.05)}

@media (max-width: 620px){
  .head{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"clk st" "core core" "sl sl" "sr sr" "room room" "modes modes";padding:4px 2px} .hcore{width:min(100%,330px)}
  .sats{flex-direction:row;gap:8px} .sat{flex:1 1 0;padding:9px 10px} .hroom{grid-template-columns:minmax(0,1fr)} .hroom .rm{grid-column:1;grid-row:3;margin-top:9px;flex-wrap:wrap} .hroom .rm .b{flex:1 1 27%}
  .hst span{max-width:150px;margin-left:auto} .mmap{height:400px} .deckn span{display:none} .lgs{gap:6px} .hclk b{font-size:38px}
}
/* Tablet and up: the core in the middle, a lane down each side, the third lane under it */
@media (min-width: 900px) and (min-height: 520px){
  #ov,#mp{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.32fr) minmax(0,1fr);grid-template-rows:auto auto minmax(0,1fr);gap:10px 14px;align-content:stretch}
  #ov[hidden],#mp[hidden]{display:none !important}
  #ov>.warnbar,#mp>.warnbar{grid-column:1/-1;grid-row:1}
  #ov>.head,#mp>.brain{grid-column:2;grid-row:2;margin:0}
  #ov>.lanes,#mp>.lanes{display:contents}
  #ov .lane,#mp .lane{grid-row:2/4;grid-column:1} #ov .lane:nth-child(3),#mp .lane:nth-child(3){grid-column:3} #ov .lane:nth-child(2),#mp .lane:nth-child(2){grid-row:3;grid-column:2}
  #ov>.head{--dial:min(400px,41vh);grid-template-columns:minmax(0,1fr) var(--dial) minmax(0,1fr);padding:2px 0 0;gap:6px 14px} .hcore{margin:6px auto 4px}
  #ov>.head .hclk{grid-row:1/3} .hst{grid-row:1}
  .mmap{height:min(400px,38vh)}
  .lane>.card{padding:13px 15px 11px} .r{padding:7px 10px;margin-bottom:5px}
}
@media (min-width: 900px) and (max-width: 1420px) and (min-height: 520px){ #ov>.head{--dial:min(100% - 200px,38vh);gap:6px 10px} .sat{padding:8px} .sat ha-icon{display:none} .sat .n{grid-column:1/-1;font-size:19px} .sat .l{white-space:normal;letter-spacing:.03em} .hroom .rm .b:nth-child(n+4){display:none} .hclk b{font-size:34px} .lgs{gap:6px} }
.btn:has(>ha-icon){display:inline-flex;align-items:center;justify-content:center;gap:8px} .btn>ha-icon{--mdc-icon-size:16px}
.mmid{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;gap:2px;padding:10px 16px;border-radius:50%} .mmid b{font-size:44px;line-height:1;font-weight:600;color:#fff;text-shadow:0 0 24px #00fff7,0 0 6px rgba(0,255,247,.8)} .mmid span{font-size:10px;font-weight:700;letter-spacing:.22em;color:#aef6fb} .mmid:focus-visible{outline:2px solid #00fff7}
/* what it said and noticed, as a line through the day */
.said .r{position:relative;align-items:flex-start;gap:13px;margin:0;padding:8px 4px;background:none;border:none;border-radius:0} .said .r>b{white-space:normal;font-size:13.5px;line-height:1.4;padding-top:3px} .said .r>u,.said .r>.x,.said .r>s{margin-top:5px}
.said .r:not(.restyle)>ha-icon:first-child{position:relative;z-index:1;display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;border:1px solid rgba(0,255,247,.5);background:#04131c;box-shadow:0 0 10px rgba(0,255,247,.2)} .said .r.dim>ha-icon:first-child{border-color:rgba(150,220,235,.25);box-shadow:none}
.said .r:not(.restyle)::before{content:"";position:absolute;left:17.5px;top:0;bottom:0;width:1px;background:rgba(0,255,247,.22)} .said .r:last-child::before{bottom:auto;height:14px}
@media (min-width: 900px){ .brh{grid-template-columns:minmax(0,1fr);gap:10px} .brh .week{padding:0;border:none;display:grid;grid-template-columns:150px minmax(0,1fr);gap:14px;align-items:end} .brh .wt{margin:0} .brh .wbars{min-height:0;height:62px} .brh .wbars{--wh:30px} }
.mmap:not([hidden])~#mbinfo .s.mem{display:none}
/* cards that don't fit their lane: just the title, or cut short with a fade; opened in full over the page */
.lane>.card.fold>:not(.h:first-child){display:none !important} .lane>.card.fold>.h{margin-bottom:0}
.lane>.card.fold{padding-top:11px;padding-bottom:11px;min-height:0} .lane>.card.peek{overflow:hidden !important;cursor:pointer}
.lane>.card.peek::after{content:"";position:absolute;left:0;right:0;bottom:0;height:10px;pointer-events:none;border-radius:0 0 18px 18px;background:linear-gradient(180deg,transparent,rgba(0,255,247,.2))}
.lane>.card>.h[data-act="foldopen"]{cursor:pointer} .lane>.card>.h[data-act="foldopen"]::after{content:"";flex:none;width:7px;height:7px;margin:-3px 4px 0 2px;border:solid #7fefff;border-width:0 2px 2px 0;transform:rotate(45deg)} .lane>.card>.h[aria-expanded="true"]::after{transform:rotate(225deg);margin-top:4px}
.lane>.card.fold:hover,.lane>.card.peek:hover{border-color:rgba(0,255,247,.5)} .lane>.card>.h[data-act="foldopen"]:focus-visible{outline:2px solid #00fff7;outline-offset:4px;border-radius:8px}
.lane>.card.fold:has(.r.warn)>.h em{color:#ffb84d;border-color:rgba(255,184,77,.6)}
.lane>.card.said{flex:none !important;min-height:0 !important}
.foldbk[hidden],.foldx[hidden]{display:none !important} .foldbk{position:fixed;inset:0;z-index:20;background:rgba(1,5,10,.8)} .foldx{position:fixed;top:calc(7vh + 8px);right:calc(50vw - min(440px,46vw) + 10px);z-index:22}
.lane>.card.big{position:fixed;z-index:21;top:7vh;left:calc(50vw - min(440px,46vw));width:min(880px,92vw);max-height:86vh;overflow-y:auto !important;padding:18px 22px;background:#04101a;border-color:rgba(0,255,247,.5);box-shadow:0 0 60px rgba(0,255,247,.2);scrollbar-width:thin} .lane>.card.big>.h{padding-right:44px} .lane>.card.big>.h::after{display:none}
/* a short screen keeps the three learning dials in view */
@media (min-width: 900px) and (min-height: 520px) and (max-height: 900px){ .mmap{height:min(400px,34vh)} .ring{width:60px;height:60px} .lg{gap:4px} .lgs{margin-bottom:6px} }
/* Settings front page on one screen */
@media (min-width: 1300px){ .hrow,.hgrid{grid-template-columns:repeat(4,minmax(0,1fr))} .hrow{grid-template-columns:repeat(3,minmax(0,1fr))} .hc{padding:10px 13px} .hc.deck{padding-bottom:21px} .hc i{-webkit-line-clamp:1} .hsec{margin:11px 2px 6px} .shist{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 10px} .shist>.btn,.shist>.e{grid-column:1/-1} }
@media (max-width: 720px){ .hgrid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px} .hgrid .hc span i,.hrow .hc span i,.hgrid .hc .go{display:none} .hgrid .hc{padding:10px} .hgrid .hc.deck{padding-bottom:22px} .hgrid .hc b{font-size:13px} .hgrid .hc>ha-icon:first-child,.hrow .hc>ha-icon:first-child{padding:7px} .hrow{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px} .hrow .hc{flex-direction:column;gap:6px;padding:10px 6px;text-align:center} .hrow .hc b{font-size:12.5px} .hrow .hc .go{display:none} .brh .st{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))} }
@media (max-width: 720px){ .tabs{background:#040b14;border-color:rgba(0,255,247,.2);border-radius:0} .tabs button{padding:4px 0} .hclk{text-align:left} }

/* Security command strip and Timeline history: local display only, no new polling. */
#scp>.sec-hero{flex:none;display:flex;align-items:center;gap:16px;margin-bottom:12px;padding:12px 16px;border:1px solid rgba(0,255,247,.32);background:radial-gradient(ellipse at left,rgba(0,255,247,.12),transparent 48%),linear-gradient(110deg,#071622,#061018)}
.sec-status{display:flex;align-items:center;gap:12px;min-width:180px;flex:1;color:#7fefff}.sec-status.attention{color:#ffbe55}.sec-status.danger{color:#ff7088}
.sec-shield{width:58px;height:58px;flex:none;display:grid;place-items:center;border:1px solid currentColor;border-radius:17px;box-shadow:inset 0 0 18px rgba(0,255,247,.08)}.sec-shield ha-icon{--mdc-icon-size:35px}
.sec-kicker{font-size:10px;letter-spacing:.17em;color:#9dc8d2;font-weight:700}.sec-status strong{display:block;font-size:17px;line-height:1.23;letter-spacing:.06em;margin-top:5px;overflow-wrap:anywhere}
.sec-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;flex:3;min-width:0}.sec-metric{display:flex;align-items:center;gap:10px;min-width:0;min-height:58px;padding:9px 12px;text-align:left;border:1px solid rgba(0,255,247,.2);border-radius:12px;background:rgba(0,255,247,.035);color:#7fefff}.sec-metric.attention{color:#ffbe55;border-color:rgba(255,190,85,.45);background:rgba(255,190,85,.06)}.sec-metric.danger{color:#ff7088;border-color:rgba(255,112,136,.45);background:rgba(255,112,136,.06)}
.sec-metric ha-icon{--mdc-icon-size:22px;flex:none}.sec-metric span{min-width:0}.sec-metric b{display:block;font-size:21px;line-height:1.05;font-variant-numeric:tabular-nums}.sec-metric small{display:block;margin-top:5px;font-size:10px;line-height:1.2;letter-spacing:.04em;text-transform:uppercase;color:#b6dce3;overflow-wrap:anywhere}
.sec-metric:hover,.sec-metric:focus-visible{border-color:currentColor;outline:1px solid currentColor}
#scp #sectl .tlw{padding:10px 8px;border-radius:12px;border:1px solid rgba(0,255,247,.14);background:linear-gradient(180deg,rgba(0,255,247,.04),transparent)}
#scp #sectl .tchip{min-height:34px;min-width:44px;text-align:center} #scp #sectl .tchip:focus-visible{outline:2px solid #7fefff;outline-offset:2px}
.tlp{max-width:1260px}.tlp>.card{padding:18px 20px}
.tl-tools{margin:12px 0}.tl-search{display:flex;align-items:center;gap:9px;border:1px solid rgba(0,255,247,.3);border-radius:12px;padding:6px 9px;background:rgba(0,255,247,.04);margin-bottom:12px}.tl-search input{min-height:34px;flex:1;min-width:0}.tl-search:focus-within{border-color:#7fefff}.tl-search button{min-height:34px;flex:none}.tl-search button:disabled{opacity:.5;cursor:default}
.tl-quick{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}.tl-quick button{display:grid;grid-template-columns:24px 1fr;align-items:center;gap:3px 8px;text-align:left;min-width:0;padding:10px;border:1px solid rgba(0,255,247,.22);border-radius:12px;background:rgba(0,255,247,.04);color:#b6dce3}.tl-quick ha-icon{grid-row:1/3;--mdc-icon-size:21px;color:#7fefff}.tl-quick b{grid-column:2;font-size:22px;font-variant-numeric:tabular-nums;line-height:1;color:#dffaff}.tl-quick span{font-size:10px;font-weight:700;line-height:1.2;overflow-wrap:anywhere}.tl-quick button[data-id="critical"] ha-icon,.tl-quick button[data-id="security"] ha-icon{color:#ff7088}.tl-quick button[data-id=health] ha-icon{color:#ffbe55}.tl-quick button[data-id="visitor"] ha-icon{color:#3dffa8}.tl-quick button.on{border-color:#00fff7;background:rgba(0,255,247,.14);box-shadow:inset 0 0 12px rgba(0,255,247,.08)}.tl-quick button:focus-visible,.tlp .filters button:focus-visible{outline:2px solid #7fefff;outline-offset:2px}
.tlp .filters button{display:flex;align-items:center;gap:5px;min-height:35px;padding:6px 9px;white-space:nowrap}.tlp .filters button ha-icon{--mdc-icon-size:14px}.tlp .filters button b{margin-left:1px}
.tlp .day{display:flex;align-items:center;gap:8px;letter-spacing:.13em;padding:10px;margin:15px 0 7px;border:1px solid rgba(0,255,247,.18);border-radius:10px;background:#071722}.tlp .day ha-icon{--mdc-icon-size:16px;flex:none}.tlp .day span{min-width:0;flex:1;overflow-wrap:anywhere}.tlp .day b{font-size:12px;letter-spacing:0;background:rgba(0,255,247,.1);padding:3px 8px;border-radius:10px}
.tlp .tli{margin:4px 0;padding:10px 8px;border-radius:12px;background:rgba(0,255,247,.025);border:1px solid rgba(0,255,247,.07);align-items:start}.tlp .tli .tm{padding-top:6px}.tlp .tli .tx b{font-size:14px}.tlp .tli .tx i{font-size:12px;color:#a6c7d0}.tlp .tli.k-held,.tlp .tli.k-noticed{opacity:1}.tlp .tli.k-critical{border-color:rgba(255,112,136,.45);background:rgba(255,112,136,.065)}.tlp .tli.k-security{border-color:rgba(255,112,136,.2)}.tlp .tli.k-health{border-color:rgba(255,190,85,.2)}.tlp .tli.focus{border-color:#00fff7}.tlp .tl-end button{min-width:44px;min-height:44px;display:flex;align-items:center;gap:6px}.tl-replay-label{font-size:10px;letter-spacing:.02em;max-width:80px;overflow-wrap:anywhere}.tlp .tl-end{align-items:center;flex-wrap:wrap;justify-content:flex-end}
@media(min-width:900px) and (min-height:520px){#scp>.sec-hero{margin:0;padding:9px 13px}.sec-shield{width:48px;height:48px}.sec-shield ha-icon{--mdc-icon-size:29px}.sec-metric{min-height:48px;padding:6px 10px}}
@media(max-width:1000px){.sec-status{min-width:130px}.sec-hero{gap:10px}.sec-metric{padding:8px;gap:5px}.sec-metric ha-icon{--mdc-icon-size:18px}.tl-quick{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:720px){#scp>.sec-hero{display:block;padding:10px}.sec-status{margin-bottom:10px}.sec-shield{width:42px;height:42px}.sec-shield ha-icon{--mdc-icon-size:26px}.sec-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.sec-metric{min-height:48px}.tlp>.card{padding:12px}.tl-quick{grid-template-columns:repeat(2,minmax(0,1fr))}.tlp .tli{padding:9px 5px;gap:6px}.tlp .tli .tx b{font-size:13px}.tlp .tli .tx i{font-size:11px}.tlp .tl-end button{min-width:42px}.tl-replay-label{display:none}}
`;
  customElements.define("sentient-panel", SentientPanel);
})();
