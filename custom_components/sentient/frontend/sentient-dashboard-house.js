/* The house view: the home as a lit scale model beside the real orb, one tap from the Sentient Dashboard.
 *
 * Shut, it is one house with its windows lit by the lights that are really on. A tap opens it into its floors, either side of
 * the orb; a tap on a room works its lights, and sliding along a room dims them. Five ways of looking: light, warmth, watch
 * (what's open, where something moved, the cameras), power (what each room is using, where that is measured) and mind (what
 * Sentient remembers, in the room it is about). The strip along the bottom goes back through the last day in Home Assistant's
 * own history. After "now" it shows only what is really set. A visit at a door or a gate can be played back the same way.
 *
 * The dashboard card owns this: it hands over Home Assistant, the entities it already found, its orb and what the buttons do.
 * Nothing runs unless the house view is on in Settings and this screen is showing it.
 */
import {T} from "./vendor/three-r170.js";
import {areaIdOf, hostOf, houseOf, inFront, inventory, partOf, picture, pictureOf, spotsOf, squeeze, wallsOf} from "./sentient-dashboard-house-plan.js";
import {cornersOf, finely, footpaths, holds, walkPast, surfaceHeight, surfaceRayHit} from "./sentient-dashboard-house-ground.js";
import {roofEaves, rooflight, roofsOf} from "./sentient-dashboard-house-roofs.js";
import {middleOfOutline} from "./sentient-dashboard-house-polygons.js";
import {buildFloor, CELLS, CUT, CUTS, CY, figures, sights, glows, H as WALL_HEIGHT, HEED, ICE, Lines, NO_PICTURE, outdoors, perform, pictures, RIDGE, screens, shellOf, STOREY} from "./sentient-dashboard-house-model.js";
import {costOf, LAMPS as LAMP_KINDS, SPEAKERS, linksOf, load, metersOf, moonAt, outsideDoors, personSensor, piecesOf, powerOf, reel, roomAt, sunAt, sunColour, sunshine, sunWay, speakerTap, tapOf, visitsOf, working} from "./sentient-dashboard-house-live.js";
import {STEADY} from "./sentient-dashboard-house-machines.js";
import {canColour, canDim, canTint, cloudPlaces, escaping, facing, handover, hazardsOf, HUES, inSky, leftOn, moodFor, MOODS, moonShape, musicOf, playersOf, roomFor, roomsSaid, scenesOf, seasonOf, sideOf, skyBand, skyOf, TINTS, troublesOf, waysOut} from "./sentient-dashboard-house-more.js";
import {createStory, film, partWay, periodName, storySays, whySays, within} from "./sentient-dashboard-house-story.js";
import {followed, listen, placed, drawTrackedActivity, drawRoomActivity, illustrativeCameraFigure} from "./sentient-dashboard-house-people.js";
import {CSS, useFont} from "./sentient-dashboard-house-style.js";
import {BLINDS, canMove, drawBlind, isGarage, isGlass, isMoving, openness, slats, standsOpen} from "./sentient-dashboard-house-blinds.js";
import {createHouseDensity} from "./sentient-dashboard-house-density.js";

const NOW = 1440, AHEAD = 600, SPAN = NOW + AHEAD, MINUTE = 60000;   // the strip, in minutes: a day back, ten hours on
const LOOKS = [["neon", "Neon solid"], ["warm", "Warm home"], ["blueprint", "Blueprint"]], LOOK_KEY = "sentient-house-look";   // the new look's styles, and where this screen keeps its choice
const WALLS_HIGH = [["low", "Low"], ["half", "Half"], ["full", "Full"]], LABELS = [["names", "Names"], ["temperature", "Temperature"], ["off", "Off"]];
const TOOL_ICONS = {find:`<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>`, look:`<path d="M12 3a9 9 0 1 0 0 18c2 0 2-1.5 1.5-2.5S14 16 16 16h2a3 3 0 0 0 3-3c0-5-4-10-9-10z"/><path d="M7.5 11h.01M10 7.5h.01M15 7.5h.01"/>`,
  safe:`<path d="M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6z"/>`, dash:`<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/>`, home:`<path d="m3 11 9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>`};
const tool_icon = (key) => `<svg viewBox="0 0 24 24" aria-hidden="true">${TOOL_ICONS[key]}</svg>`;
const LENSES = [["light", "Light"], ["warmth", "Warmth"], ["humidity", "Humidity"], ["watch", "Watch"], ["power", "Power"], ["mind", "Mind"], ["more", "More"]];
const FIRES = {light:"lights", warmth:"climate", humidity:"climate", watch:"security", power:"devices", mind:"ai", more:"devices"};
const HANDS_OFF = 15000, ALERT = 25000, SURE = 5000;   // how long since a finger before the house turns by itself, how long it stays there, and how long a second tap has
const WET = ["rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail"];
const DOWN = ["unavailable", "unknown", undefined, null, ""];
const list = (value) => Array.isArray(value) ? value : [];
const clamp = (v, low, high) => Math.max(low, Math.min(high, v));
const mix = (a, b, k) => a + (b - a) * k;
const plain = (text) => String(text || "").toLocaleLowerCase().replace(/[’']/g, "");
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);
const upper = (text) => { const [first = "", ...rest] = String(text); return first.toLocaleUpperCase() + rest.join(""); };   // a name at the start of a sentence
const own = (text) => `<span data-no-i18n>${esc(text)}</span>`;   // the house's own names and words: never translated

/* ---------- Colour ---------- */
const along = (stops, v) => {
  let i = 1;
  while (i < stops.length - 1 && v > stops[i][0]) i++;
  const a = stops[i - 1], b = stops[i], u = clamp((v - a[0]) / (b[0] - a[0]), 0, 1);
  return [1, 2, 3].map((j) => mix(a[j], b[j], u));
};
const kelvin = (k) => along([[2200, 1, .42, .1], [2700, 1, .56, .24], [4000, 1, .82, .6], [6500, .82, .93, 1]], k);
const heat = (c) => along([[14, .02, .16, .95], [16.5, 0, .5, .95], [18.5, 0, .85, .75], [19.5, .85, .72, .3], [20.6, 1, .56, .1], [22, 1, .26, .05], [24, .95, .1, .08]], c);
const effort = (k) => along([[0, 0, .5, .42], [.35, .05, .8, .4], [.62, 1, .62, .1], [1, 1, .16, .04]], k);   // how hard a room is working
const hue = ([h, sat]) => [0, 8, 4].map((n) => { const k = (n + h / 30) % 12; return Math.pow(1 - sat / 100 * Math.max(-1, Math.min(k - 3, 9 - k, 1)) * .5 - sat / 200, 1.7); });
const css = (c, white = 0) => `rgb(${c.map((v) => Math.round(255 * (Math.pow(v, .6) * (1 - white) + white))).join()})`;

/* ---------- How sharply to draw: as sharp as the screen, unless that makes this one slow ---------- */
const sharpness = createHouseDensity(() => window.devicePixelRatio || 1);
const density = sharpness.density;

export function createHouse(app) {
  const el = document.createElement("div");
  el.className = "house-view";
  const root = el.attachShadow({mode:"open"});
  root.innerHTML = `<style>${CSS}</style><main id="app" data-lens="light">
    <div id="air" aria-hidden="true"><i class="stars"></i><i class="body sun"></i><i class="body moon"></i><i class="clouds"></i><i class="fog"></i></div><div id="orb" aria-hidden="true"></div><canvas id="house" aria-hidden="true"></canvas><div id="tags"></div>
    <button id="talk" type="button" aria-label="Tap to talk"></button>
    <button id="clock" type="button" aria-label="Open"><b id="time" data-no-i18n></b><span id="date" data-no-i18n></span></button>
    <p id="voice" aria-live="polite"></p>
    <div id="sky"><b id="out" data-no-i18n></b><span id="next"></span><span id="wind" hidden></span><span id="power-now" hidden></span><span id="energy-today" hidden></span></div>
    <p id="state"></p><nav id="floors" aria-label="Floors" hidden></nav><nav id="tools" aria-label="House" hidden><button type="button" id="finds" aria-expanded="false">${tool_icon("find")}<span>Find</span></button><button type="button" id="looks" aria-expanded="false">${tool_icon("look")}<span>Look</span></button><button type="button" id="safety">${tool_icon("safe")}<span>Safety</span></button><button type="button" data-leave>${tool_icon("dash")}<span>Dashboard</span></button><button type="button" id="foldt" data-fold>${tool_icon("home")}<span>Open</span></button></nav><div id="look-menu" role="dialog" aria-label="Look" hidden></div><div id="find-menu" role="dialog" aria-label="Find" hidden><input id="find-box" type="search" autocomplete="off" placeholder="Where is…?" aria-label="Find"><div id="found"></div></div><section id="shelf"></section><section id="open" hidden><div class="chips" id="room-nav"><button type="button" class="pill back" data-back>Back to the house</button><button type="button" class="pill back" data-step hidden>Step inside</button></div><div id="room-content"></div></section>
    <footer><nav id="lens" aria-label="House">${LENSES.map(([key, name]) => `<button type="button" data-lens-to="${key}" aria-label="${name}">${picture(key === "humidity" ? "drop" : key)}<span>${name}</span></button>`).join("")}</nav>
      <form id="ask" autocomplete="off"><input id="q" type="text" enterkeyhint="send" maxlength="500" aria-label="Ask or tell Sentient something" placeholder="Ask or tell Sentient something"><button id="send" aria-label="Send">${picture("send")}</button></form>
      <div id="modes"><button type="button" data-quick="hush" hidden>${picture("hush")}<span>Hush</span></button><button type="button" data-quick="guest_mode" hidden>${picture("guest")}<span>Guest</span></button><button type="button" data-quick="security" hidden>${picture("alarm")}<span>Security</span></button><button type="button" id="flip" data-leave>${picture("grid")}<span>Dashboard</span></button><button type="button" id="foldw" data-fold>${picture("house")}<span>Open</span></button></div></footer>
    <div id="day" hidden><svg id="trace" preserveAspectRatio="none" aria-hidden="true"></svg><div id="hours" aria-hidden="true"></div><input id="when" type="range" min="0" max="${SPAN}" step="1" value="${NOW}" aria-label="Go back through the day"></div>
    <button id="flipn" type="button" data-leave hidden>${picture("grid")}<span>Dashboard</span></button><button id="fold" type="button" data-fold hidden>${picture("house")}<span>Close</span></button>
    <p id="hint" hidden>Tap the house to open it, or drag to turn it</p><button id="now" type="button" hidden>Back to now</button>
    <div id="film" aria-hidden="true" hidden></div><section id="tale" aria-label="The story of your day" hidden></section><div id="why" role="dialog" aria-label="Why?" hidden></div>
    <div id="card" role="dialog" aria-label="Light" hidden></div><div id="ghost" aria-hidden="true" hidden></div><button id="out-of" type="button" class="pill" data-step-back hidden>Step back</button>
    <div id="broken" role="status" hidden><p>This screen can’t draw the 3D house.</p><button type="button" class="go" data-leave>Dashboard</button></div></main>`;
  useFont();
  const $ = (id) => root.getElementById(id);
  const stage = $("app"), calm = matchMedia("(prefers-reduced-motion: reduce)");
  const hass = () => app.hass(), states = () => hass().states || {}, profile = () => app.profile() || {};

  /* ---------- The house as it is now ---------- */
  let home, stock, mains = [], homeKey = "";
  const roomOf = (id) => home.rooms.find((room) => room.id === id), whole = (id) => partOf(home, roomOf(id));
  const parts = (room) => home.rooms.filter((q) => q === room || q.of === room.id);
  const lampsIn = (room) => home.lamps.flatMap(spotsOf).filter((lamp) => whole(lamp.room) === room), thingsIn = (room) => home.things.filter((thing) => whole(thing.room) === room);
  let t = NOW, lens = "light", focus = null, shut = app.houseView?.() !== "interior", star = null, said = null, asking = false, conversation = null;
  let replay = null;   // a visit being played back: its own moment stands in for the strip's
  const live = () => t === NOW && !replay, stamp = (m) => replay ? replay.at : Date.now() - (NOW - m) * MINUTE;
  const wants = (what) => app.wants?.(what) !== false;   // each of these can be switched off in Settings
  let tool = "", near = false, nearSpin = 0, idling = false, touchedAt = Date.now();   // what is picked under More, standing inside a room, and nobody here
  let pretend = null;   // a routine being tried: {row, states}. The house shows it; nothing real changes

  /* ---------- The last day, from Home Assistant's history ---------- */
  let past = null, pastAt = 0, pastLoading = false, pastKey, pastRequest = null;
  let minded = new Set();   // every entity this view shows: anything else changing draws nothing
  const roomStatusLamps = (room) => lampsIn(room).filter((lamp) => !list(home.room_status_excluded).includes(lamp.id));
  const watched = () => [...stock.lamps, ...stock.things, ...stock.contacts, ...stock.motion].map((row) => row.id).concat(home.openings.map((opening) => opening.cover).filter(Boolean))
    .concat(mains.flatMap((room) => room.temps).filter((id) => id.startsWith("sensor.")), list(profile().weather).slice(0, 1), works.map((work) => work.id), wants("replay") ? home.cameras.map((camera) => personSensor(camera.id)) : []);
  // A cache belongs to the current entity set and signed-in user, never to a
  // previous layout or a request that was made before Guest mode.
  const historyScope = () => {
    if (forGuests()) return {ids:[], key:null};
    const ids = [...new Set(watched())].sort();
    return {ids, key:JSON.stringify([hass().user?.id ?? null, hass().user?.is_admin === true, ids])};
  };
  function syncPast() {
    const scope = historyScope();
    if (scope.key === pastKey) return scope;
    const previouslySet = pastKey !== undefined;
    pastKey = scope.key;
    past = null; pastAt = 0; pastLoading = false; pastRequest = null;
    visits = []; visitsAt = 0;
    if (scope.key === null) { t = NOW; dayAt = null; choosing = false; }
    if (previouslySet) trace();
    return scope;
  }
  async function loadPast() {
    if (!showing || gone || !home) return;
    const {ids:entity_ids, key} = syncPast();
    if (key === null || pastLoading || Date.now() - pastAt < 30 * MINUTE) return;
    const request = pastRequest = {};
    pastLoading = true;
    try {
      const rows = entity_ids.length ? await hass().callWS({type:"history/history_during_period", start_time:new Date(Date.now() - NOW * MINUTE).toISOString(), entity_ids, minimal_response:true, no_attributes:true, significant_changes_only:false}) : {};
      if (pastRequest !== request || !showing || gone || historyScope().key !== key) return;
      past = Object.fromEntries(entity_ids.filter((id) => Object.hasOwn(rows || {}, id)).map((id) => [id, list(rows[id]).map((row) => [(row.lu ?? row.lc ?? 0) * 1000, row.s])]));
      for (const [id, changes] of Object.entries(past)) {   // what the recorder hasn't written down yet
        const state = states()[id];
        const at = Date.parse(state?.last_changed);
        if (state && changes.length && at > changes.at(-1)[0] && changes.at(-1)[1] !== state.state) changes.push([at, state.state]);
      }
    } catch { /* no recorder, or not allowed: the view stays live only */ }
    finally {
      if (pastRequest === request) {
        pastRequest = null; pastLoading = false;
        if (showing && !gone && historyScope().key === key) {
          pastAt = Date.now(); visitsAt = 0;
          trace(); layout(); paint();
        }
      }
    }
  }
  function refreshPast() {
    const before = pastKey;
    const {key} = syncPast();
    if (before !== undefined && before !== key && key !== null) void loadPast();
  }
  // the change that was in force at minute m: [when, state]
  const changeAt = (id, m) => {
    const rows = past?.[id];
    if (!rows?.length) return null;
    const at = stamp(m);
    let low = 0, high = rows.length;
    while (low < high) { const mid = low + high >> 1; if (rows[mid][0] <= at) low = mid + 1; else high = mid; }
    return low ? rows[low - 1] : null;
  };
  // the last time something was on: [from, to], with no end while it still is. Home Assistant's own "last changed" starts again
  // at every restart, so a quiet room looked as if it had just moved and a door as if it had just been opened
  const onOf = (id, state) => id.startsWith("cover.") ? standsOpen(state) : state === "on";   // a garage door says "open"
  const lastOn = (id) => {
    const rows = past?.[id] || [], at = stamp(t), gone = ["unavailable", "unknown"];
    let i = rows.length - 1;
    while (i >= 0 && (rows[i][0] > at || !onOf(id, rows[i][1]))) i--;
    if (i < 0) return null;
    let first = i;
    for (let k = i - 1; k >= 0 && (onOf(id, rows[k][1]) || gone.includes(rows[k][1])); k--) if (onOf(id, rows[k][1])) first = k;
    return {from:rows[first][0], to:rows[i + 1]?.[0] ?? null};
  };
  const stateOf = (id) => pretend?.states.has(id) && live() ? pretend.states.get(id).state : live() ? waiting.get(id)?.state ?? states()[id]?.state : changeAt(id, t)?.[1];
  const minutesSince = (when) => Math.max(0, (stamp(t) - when) / MINUTE);

  /* ---------- What the house is doing ---------- */
  const waiting = new Map();   // what was just asked for, shown until Home Assistant answers
  const hope = (id, state, v, c) => { waiting.set(id, {state, v, c:c ?? waiting.get(id)?.c, until:Date.now() + 5000}); };
  function lampNow(lamp) {
    const state = states()[lamp.id], ask = live() && waiting.get(lamp.id), on = stateOf(lamp.id) === "on";
    if (!live()) return {on, v:on ? .9 : 0, c:kelvin(2700)};
    const look = pretend?.states.get(lamp.id);
    if (look) return {on, v:on ? clamp((look.brightness_pct ?? 100) / 100, .02, 1) : 0, c:list(look.rgb_color).length === 3 ? look.rgb_color.map((x) => Math.pow(x / 255, 1.7)) : list(look.hs_color).length === 2 ? hue(look.hs_color) : kelvin(look.color_temp_kelvin || 2700)};
    const more = state?.attributes || {}, v = ask?.v ?? (Number.isFinite(more.brightness) ? more.brightness / 255 : 1);
    const colour = ask?.c ? ask.c : ["hs", "xy", "rgb", "rgbw", "rgbww"].includes(more.color_mode) && list(more.rgb_color).length === 3
      ? more.rgb_color.map((x) => Math.pow(x / 255, 1.7)) : kelvin(more.color_temp_kelvin || 2700);
    return {on, v:on ? Math.max(.02, v) : 0, c:colour};
  }
  const knownState = (row) => row.cover ? !DOWN.includes(stateOf(row.id)) : ["on", "off"].includes(stateOf(row.id));   // a garage door with no sensor goes by the door itself
  const missing = (label, items) => {
    const lost = items.filter((item) => !knownState(item));
    return lost.length ? `${lost.length === 1 && lost[0].name ? own(upper(lost[0].name)) : `${line(label)} · ${lost.length}`} ${line("unknown")}` : "";
  };
  const lit = (lamp) => stateOf(lamp.id) === "on";
  const fahrenheit = () => hass().config?.unit_system?.temperature === "°F", celsius = (v) => fahrenheit() ? (v - 32) / 1.8 : v;
  const number = (v, digits = 1) => Number(v).toLocaleString(locale(), {minimumFractionDigits:digits, maximumFractionDigits:digits});
  function degrees(room) {   // in the house's own unit
    const values = (room.temps.length ? room.temps : openTo(room)?.temps || []).map((id) => {
      if (id.startsWith("climate.")) return live() ? parseFloat(states()[id]?.attributes?.current_temperature) : NaN;
      const unit = states()[id]?.attributes?.unit_of_measurement, v = parseFloat(stateOf(id));
      return unit === "°F" && !fahrenheit() ? (v - 32) / 1.8 : unit === "°C" && fahrenheit() ? v * 1.8 + 32 : v;
    }).filter(Number.isFinite);
    return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  }
  function dampness(room) {
    const values = list(room.damps).map((id) => parseFloat(stateOf(id))).filter(Number.isFinite);
    return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  }
  const damper = () => wants("humidity") && mains.some((room) => list(room.damps).length);
  /* a room with no sensor of its own that is open to one that has (a wide way through with no door in it): it is the same air */
  const openTo = (room) => {
    for (const way of home.openings) {
      if (way.door || !way.inner || way.w < 1.2) continue;
      const host = roomOf(way.room), wall = host && wallsOf(home, host.f).find((one) => !one.outer && one.rooms.includes(host) && one.rooms.some((other) => whole(other.id) === room) && way.w <= one.b - one.a + .1);
      if (!wall || !wall.rooms.some((one) => whole(one.id) === room)) continue;
      const other = wall.rooms.map((one) => whole(one.id)).find((one) => one !== room);
      if (other?.temps.length) return other;
    }
    return null;
  };
  // minutes since something moved in a room, or null where nothing can tell
  function moved(room) {
    if (pretend) return null;
    const ages = room.motion.map((id) => {
      const state = stateOf(id);
      if (state === "on") return 0;
      if (state !== "off") return NaN;
      const run = lastOn(id), changed = live() ? Date.parse(states()[id].last_changed) : stamp(t);
      return run ? minutesSince(run.to ?? changed) : live() && !past?.[id]?.length && !pastLoading ? minutesSince(changed) : NaN;
    }).filter(Number.isFinite);
    return ages.length ? Math.min(...ages) : null;
  }
  const standsIn = (opening, contact) => roomOf(opening.room) ? opening.room : contact.room || home.rooms.find((room) => room.out)?.id || "";   // a shed's door is out in the garden
  const openNow = () => home.contacts.filter((contact) => onOf(contact.id, stateOf(contact.id))).map((contact) => {
    const run = lastOn(contact.id), changed = live() ? Date.parse(states()[contact.id]?.last_changed) : changeAt(contact.id, t)?.[0];
    const since = run && run.to == null ? Math.min(run.from, changed) : changed;
    const drawn = home.openings.find((opening) => opening.sensor === contact.id || contact.cover && opening.cover === contact.id);
    return {...contact, room:drawn ? standsIn(drawn, contact) : contact.room, opening:drawn, minutes:Number.isFinite(since) ? minutesSince(since) : 0};
  });
  /* ---------- Blinds, curtains, shutters and garage doors ---------- */
  const withCover = () => home.openings.filter((opening) => opening.cover && (opening.blind || isGarage(opening)));
  const blindOf = (cover) => cover?.startsWith("cover.") ? withCover().find((opening) => opening.cover === cover) : null;
  /* how open one really is, 0 to 1, or null when nothing can tell. Its position is only known for now: before that, open or shut. */
  function blindNow(id) {
    const state = states()[id], tried = live() && pretend?.states.get(id), last = !live() && changeAt(id, t);
    if (tried) return {open:openness(tried.state, tried.position), tilt:null};
    const now = live() || last && last === past?.[id]?.at(-1);   // nothing has moved it since
    return {open:openness(live() ? state?.state : last?.[1], now ? state?.attributes?.current_position : undefined), tilt:now && Number.isFinite(state?.attributes?.current_tilt_position) ? state.attributes.current_tilt_position / 100 : null};
  }
  const blindSays = (id) => {
    const state = stateOf(id), {open} = blindNow(id);
    return live() && isMoving(state) ? line(state === "opening" ? "Opening" : "Closing") : open == null ? line("unknown") : open < .01 ? line("Closed") : open > .99 ? line("Open") : `${own(Math.round(open * 100) + "%")} ${line("open")}`;
  };
  function moveBlind(id, what, position) {
    if (!live()) return backNow();
    const opening = blindOf(id), garage = opening && isGarage(opening);
    if (DOWN.includes(states()[id]?.state)) return app.info(id);
    if (garage && (what === "open" || position > 0) && !asked("g-" + id)) {   // a garage is opened by asking twice: a sleeve can brush a screen
      surely("g-" + id, () => {});
      return say("Tap it again to open the garage door.", true);
    }
    sure = null; said = said?.ours ? null : said;
    if (what !== "stop" && what !== "tilt") { const now = blindNow(id).open ?? 0; hope(id, what === "open" || what === "set" && position / 100 > now ? "opening" : "closing"); }
    call("cover", {open:"open_cover", close:"close_cover", stop:"stop_cover", set:"set_cover_position", tilt:"set_cover_tilt_position"}[what], {entity_id:id, ...(what === "set" && {position}), ...(what === "tilt" && {tilt_position:position})})
      .catch(() => { waiting.delete(id); failed(); paint(); });
    fire("devices");
    if (navigator.vibrate) navigator.vibrate(15);
    paint();
  }
  const blindPicture = (opening) => picture(isGarage(opening) ? "garage" : opening.blind === "curtains" || opening.blind === "vertical" ? "curtains" : "blind");
  /* what a finger can do with one: open, stop, shut, and how far where its motor can stop partway. Open and shut are always there:
     one moved by hand or by its own remote can stand otherwise than Home Assistant last heard */
  function blindTools(opening) {
    const id = opening.cover, state = states()[id], {open, tilt} = blindNow(id), on = live() && !DOWN.includes(state?.state), can = (what) => canMove(state, what), p = Math.round((open ?? 0) * 100);
    const slide = (what, v, label) => `<div class="dimmer blind" style="--v:${v}%;--c:var(--cy)"><span></span><label>${line(label)}<b data-no-i18n>${v}%</b></label><input type="range" min="0" max="100" value="${v}" data-cover-${what}="${esc(id)}" aria-label="${label}"></div>`;
    const key = (what, name) => can(what) ? `<button type="button" class="pill" data-move="${what}" data-cover="${esc(id)}">${asked("g-" + id) && what === "open" ? "Tap again to confirm" : name}</button>` : "";
    return !on ? "" : `<div class="chips">${key("open", "Open it")}${key("stop", "Stop")}${key("close", "Close it")}</div>${can("set") ? slide("set", p, "How far open") : ""}${can("tilt") && tilt != null ? slide("tilt", Math.round(tilt * 100), "Slats open") : ""}`;
  }
  const weather = () => states()[list(profile().weather)[0]];
  const raining = () => WET.includes(live() ? weather()?.state : changeAt(list(profile().weather)[0], t)?.[1]);
  const guests = () => app.sensor("guest_mode")?.state === "on";
  const seen = (camera) => {   // a Frigate camera's own "person" sensor, when it has one
    return (live() || replay) && stateOf(personSensor(camera)) === "on";
  };

  /* Where people outside are, as Frigate follows them. Nobody is shown while guests are here, on another day or in a story. */
  let crowd = {spots:[], areas:[], last:null}, unhear = null, crowdKey = "";
  const holdsSpot = ([a, b, c, d], x, z, by = 0) => x > a - by && x < c + by && z > b - by && z < d + by;
  const indoors = (F, x, z, by) => F.inside.some(({r}) => holdsSpot(r, x, z, by));
  const middleOf = ({x, z, edge}) => { const [a, b] = edge[edge.length >> 1]; return [x + (a - x) * .8, z + (b - z) * .8]; };
  const looksOut = (F, view) => !indoors(F, ...middleOf(view));   // one fixed to the house belongs to a room, and still looks at the garden
  const strollers = followed({seen, now:() => performance.now() / 1000,
    coverage:camera=>FL.flatMap(F=>F.sight?.views.filter(view=>view.camera.id===camera)||[]),
    find(camera, at, ratio) {
    for (const F of FL) {
      const views = F.sight.views.filter((view) => view.camera.id === camera), own = views.length && whole(views[0].camera.room);
      const here = placed(views, at, ratio, F.ground.at, (x, z) => looksOut(F, views[0]) ? !indoors(F, x, z, .1) : parts(own).some(({r}) => holdsSpot(r, x, z)));
      if (here) return {...here, f:F.f};
    }
    return null;
  }});
  const following = () => wants("people") && app.cameraViews() && !guests();
  function hearPeople() {
    if (showing && following() && home?.cameras.length) unhear ??= listen({hass, take:(event) => { if (strollers.take(event)) wake(); }});
    else if (unhear) { unhear(); unhear = null; strollers.clear(); wake(); }
  }
  function lookAtPeople() {
    crowd = strollers.size || crowd.last || crowd.spots.length || crowd.areas.length ? strollers.look() : crowd;
    if (!live() || !following() || lens === "mind") crowd = {spots:[], areas:[], last:null};
    if (crowd.spots.some((spot) => spot.walking)) wake();
    const key = `${crowd.last?.at || ""}`;
    if (key !== crowdKey) { crowdKey = key; stale = 1; }
  }
  const showsAt = (F, [x, z]) => indoors(F, x, z) ? cut - F.f * STOREY <= 1.6 && (!focus || parts(focus).some(({r}) => holdsSpot(r, x, z))) : gardens();

  /* A historical story may use the existing illustrative figure. Live
     camera activity without a fresh positional frame only lights its view;
     never place a person at an invented point in the middle of the picture. */
  const stands = (camera) => illustrativeCameraFigure(live(), seen(camera), strollers.knows(camera), replay?.tale && walk?.stops.includes(camera));
  const lookedAt = (camera) => seen(camera) || shown?.camera === camera;   // the one a moment of the story is about, too

  /* ---------- Furniture that works ---------- */
  let works = [], pieces = new Map();   // the device each piece of furniture is, and the pieces by their ids
  const runs = () => list(app.sensor("mind")?.attributes?.appliances);
  const runOf = (work) => live() ? runs().find((row) => row.entity_id === work.id) : null;
  const isOn = (work) => work.active_watts !== undefined ? working(work, null, null, null, live() ? states()[work.power_sensor] : null) === true : pretend?.states.has(work.id) && live() ? !["off", "idle", "paused", "docked", "standby"].includes(pretend.states.get(work.id).state) : waiting.has(work.id) && live() ? waiting.get(work.id).state === "on" : working(work, stateOf(work.id), live() ? states()[work.id]?.attributes : null, runOf(work)) === true;
  const worksIn = (room) => works.filter((work) => work.room === room.id && !work.twice);
  function settleWorks() {
    pieces = new Map(piecesOf(home).map((piece) => [piece.id, piece]));
    const listed = new Set(home.lamps.map((row) => row.id));
    works = !wants("working") ? [] : links.filter((link) => pieces.has(link.piece)).map((link) => {
      const piece = pieces.get(link.piece), room = roomAt(home, piece);
      return {...link, f:piece.f, room:room?.id || "", twice:listed.has(link.id), k:0};   // twice: a light, which has its own place on the model and its own slider
    });
  }

  /* A lamp or a plug that a piece of furniture stands for is where that piece is: its light comes from there, and it is shown once. */
  function standLinks(home) {
    const at = new Map(piecesOf(home).map((piece) => [piece.id, piece]));
    for (const link of links) {
      const piece = at.get(link.piece), x = piece && (piece.r[0] + piece.r[2]) / 2, z = piece && (piece.r[1] + piece.r[3]) / 2;
      const room = piece && home.rooms.find(({f, r:[a, b, c, d]}) => f === piece.f && x > a && x < c && z > b && z < d);
      if (!room) continue;
      const loose = home.looseLamps.findIndex((lamp) => lamp.id === link.id);
      if (loose >= 0) home.lamps.push({...home.looseLamps.splice(loose, 1)[0], y:(piece.y || 0) + .8});   // one in no room has no height yet, and a light at no height at all can't be drawn
      const lamp = home.lamps.find((row) => row.id === link.id), [a, b, c, d] = room.r;
      if (lamp) Object.assign(lamp, {room:room.id, p:[(x - a) / (c - a), (z - b) / (d - b)], ...(LAMP_KINDS.includes(piece.kind) && {y:(piece.y || 0) + (({floorlamp:1.34, gardenlight:.6})[piece.kind] || .36)})});
      home.things = home.things.filter((row) => row.id !== link.id);
      home.looseThings = home.looseThings.filter((row) => row.id !== link.id);
    }
  }

  /* ---------- Power: what each room is using ---------- */
  let links = [], meters = [], usage = null, hourly = null, hourlyAt = 0;
  async function loadHourly() {   // the past, an hour at a time: every reading of every plug would be far too much to fetch
    if (Date.now() - hourlyAt < 10 * MINUTE || !meters.length) return;
    hourlyAt = Date.now();
    try {
      hourly = await hass().callWS({type:"recorder/statistics_during_period", start_time:new Date(Date.now() - (NOW + 60) * MINUTE).toISOString(), statistic_ids:meters.map((meter) => meter.id), period:"hour", types:["mean"], units:{power:"W"}});
      if (!gone) paint();
    } catch { hourly ??= {}; }
  }
  const meterNow = (id) => {
    if (live()) { const state = states()[id]; return DOWN.includes(state?.state) ? null : [state.state, state.attributes?.unit_of_measurement]; }
    const at = stamp(t), row = list(hourly?.[id]).findLast((one) => (typeof one.start === "number" ? one.start : Date.parse(one.start)) <= at);
    return row?.mean == null ? null : [row.mean, "W"];
  };
  // The Energy page report is recorded energy, not the instantaneous device watts below.
  // Read only while this admin view is visible, at the same cadence as the Energy page.
  let daily = null, dailyAt = 0, dailyKey, dailyRequest = null;
  const energyScope = () => guests() || hass().user?.is_admin !== true ? null
    : JSON.stringify([viewScope(), new Date().toLocaleDateString("en-CA", {timeZone:hass().config?.time_zone || "UTC"})]);
  const energyForView = () => {
    const key = energyScope();
    if (key !== dailyKey) { dailyKey = key; daily = null; dailyAt = 0; dailyRequest = null; }
    if (!showing || !live() || !wants("power") || guests() || hass().user?.is_admin !== true) return;
    if (dailyRequest || Date.now() - dailyAt < 10 * MINUTE) return;
    dailyAt = Date.now();
    const request = dailyRequest = {};
    const current = () => showing && !gone && dailyRequest === request && energyScope() === key;
    Promise.resolve(hass().callWS({type:"sentient/energy"})).then((result) => {
      if (current()) daily = result;
    }, () => { if (current()) daily = null; }).finally(() => {
      if (current()) { dailyRequest = null; paint(); }
    });
  };
  const amount = (w) => w < 999.5 ? `${Math.round(w)} W` : `${number(w / 1000, w < 9950 ? 1 : 0)} kW`;
  const cost = (w) => costOf(w, app.tariff?.(), number);
  const priced = (w) => { const c = cost(w); return c ? `${own(c)} ${line("an hour")}` : ""; };

  /* ---------- What happened at a door or a gate ---------- */
  let visits = [], visitsAt = 0, choosing = false;
  function loadVisits() {
    if (Date.now() - visitsAt < 3000) return;
    visitsAt = Date.now();
    visits = past && wants("replay") ? visitsOf(home, past, guests() ? [] : list(app.sensor("last_spoken")?.attributes?.log)) : [];
  }
  const NAMED = {open:"opened", shut:"closed", person:"saw a person"};
  const telling = (step) => step.do === "said" ? own(`“${step.said}”`) : `${own(step.name)} ${line(NAMED[step.do])}`;
  const nameVisit = (visit) => [...new Map([...visit.steps.filter((step) => step.opening), ...visit.steps.filter((step) => step.camera)].map((step) => [step.id, step.name])).values()].slice(0, 3).join(", ");
  const visitButton = (visit) => `<button type="button" class="visit" data-replay="${visit.from}">${picture("play")}<span><b data-no-i18n>${clockAt(visit.from)}</b>${own(nameVisit(visit))}</span></button>`;
  /* the house turns so that the side it is happening on is in front */
  function turnTo(step) {
    let side = step?.side;
    if (step?.camera) { const camera = home.cameras.find((row) => row.id === step.camera), room = camera && whole(camera.room); side = room?.out ? inFront(home, room) ? "N" : "S" : ""; }
    if (!side) return;
    spin = facing(side, spin);
  }
  function play(visit) {
    replay ??= {was:{shut, spin, lens, focus}};
    Object.assign(replay, {visit, reel:reel(visit), u:0, step:-1, at:visit.from - 4000});
    choosing = false; said = null; focus = null; star = null; shut = true; lens = "watch";
    turnTo(visit.steps.find((step) => step.side || step.camera));
    fire("security"); layout(); paint();
  }
  function roll(dt) {
    if (why) return;   // what happened stands still while somebody reads about it
    if (replay.tale) return rollTale(dt);
    replay.u += dt;
    replay.at = replay.reel.at(replay.u);
    t = clamp(Math.round(NOW - (Date.now() - replay.at) / MINUTE), 0, NOW - 1);
    const step = replay.visit.steps.findLastIndex((one) => replay.at >= one.at);
    if (step !== replay.step) { replay.step = step; turnTo(replay.visit.steps[step]); layout(); paint(); }
    else if (Math.floor(replay.at / 1000) !== replay.tick) { replay.tick = Math.floor(replay.at / 1000); paint(); }
    if (replay.u >= replay.reel.end) stopReplay();
    wake();
  }
  function stopReplay() {
    const {was} = replay;
    if (replay.tale) { story.close(); showFilm(null); shown = walk = null; pointing = null; }
    replay = null; t = NOW;
    ({shut, lens} = was);
    focus = mains.find((room) => room.id === was.focus?.id) || null;
    spin = was.spin + Math.round((spin - was.spin) / (Math.PI * 2)) * Math.PI * 2;
    layout(); paint();
  }

  /* ---------- "Why?" ---------- */
  /* What Sentient saw, what it did about it and the reason, from its own records: for an alert, an open door, a line it said, or a lamp */
  let why = null, walk = null;
  const canAsk = () => wants("why") && !guests();
  const whyButton = (data, name = "Why?") => canAsk() ? `<button type="button" class="ask-why" ${Object.entries(data).map(([key, value]) => `data-${key}="${esc(value)}"`).join(" ")}>${name}</button>` : "";
  const REFUSED = {not_enabled:"That part of the 3D house is turned off.", guests:"Not shown while guests are here.", unauthorized:"You can’t see that device."};
  async function askWhy({entity, at, said, title = ""}) {
    const mine = why = {title, loading:true, live:live()};
    if (replay?.tale) story.pause(true);
    card = null; layout(); paint();
    try {
      const row = await hass().callWS({type:"sentient/house/why", ...(entity && {entity}), ...(at && {at}), ...(said && {said})});
      if (why !== mine) return;
      Object.assign(mine, {loading:false, row:row || {}, title:title || row?.name || ""});
      if (list(row?.walk).length > 1 && !replay?.tale) walk = walkOf(row.walk);
    } catch (error) {
      if (why !== mine) return;
      Object.assign(mine, {loading:false, failed:REFUSED[error?.code] || "That didn’t work."});
    }
    if (!gone) { fire("security"); paint(); }
  }
  function whyOver() {
    const was = why;
    why = null;
    if (!replay?.tale) walk = null;
    layout(); paint();
    if (was && replay?.tale) { playingFilm?.rest(false); story.pause(false); }
  }
  /* The way they may have come, past each camera that saw them, through the gate and in at the door that opened: on foot, round
     whatever stands there. stops: cameras, and the contacts of the gates and doors. */
  function walkOf(stops) {
    const places = stops.map((id) => {
      for (const F of FL) {
        const view = F.sight.views.find((one) => one.camera.id === id), door = !view && F.openings.find((one) => one.sensor === id);
        if (view) return {f:F.f, p:groundOf(view), seen:(p) => within(p, [[view.x, view.z], ...view.edge])};
        if (door) return {f:F.f, door:!gateAt(door), p:onWall(door, gateAt(door) ? 0 : .45), sill:onWall(door, 0)};
      }
      return null;
    }).filter(Boolean), row = places.filter((place) => place.f === places[0].f);
    if (row.length < 2) return null;
    const F = FL[row[0].f], path = footpaths(home, F.f, F.openings.filter(gateAt).map((one) => [...onWall(one, 0), one.w])), {way, marks} = walkPast(row, path), last = row.at(-1);
    return {f:F.f, way:[...(row[0].door ? [row[0].sill] : []), ...way, ...(last.door ? [last.sill] : [])], marks, stops, at:clock};
  }
  const gateAt = (opening) => Boolean(hostOf(home, opening.room)?.out), onWall = ({ns, m, k, out}, by) => ns ? [m, k + out[1] * by] : [k + out[0] * by, m];
  const groundOf = ({x, z, edge}) => { const [a, b] = edge[edge.length >> 1], l = Math.hypot(a - x, b - z), k = Math.min(.5, 2.6 / Math.max(l, .1)); return [x + (a - x) * k, z + (b - z) * k]; };

  /* ---------- The story of your day ---------- */
  /* What happened while somebody was out, today or last night, one moment at a time: the house turns to where it was, as it was
     then, with the camera's clip beside it and Sentient telling it. */
  let shown = null, playingFilm = null, welcome = null, homeAt = 0, people = [], arriving = 0;
  const TOLD = "sentient-house-story", FRESH = 180 * MINUTE;
  const story = createStory({ask:(message) => hass().callWS(message), address:(path) => hass().hassUrl ? hass().hassUrl(path) : path, show:(m) => showMoment(m), changed:() => { if (!gone && home) paint(); }});
  function tell(period) {
    if (!wants("story") || guests()) return;
    if (replay && !replay.tale) stopReplay();
    stopPretend(); dayAt = null; why = null; card = null; alert = null; said = null; star = null; near = false; choosing = false; tool = "";
    replay ??= {tale:true, was:{shut, spin, lens, focus}, at:Date.now()};
    focus = null; lens = "watch";
    if (welcome) { try { localStorage.setItem(TOLD, welcome.end); } catch { /* it is offered again, which does no harm */ } welcome = null; }
    fire("ai"); story.open(period);
  }
  function showFilm(event) {
    if (playingFilm?.dataset.event === (event || undefined)) return;
    playingFilm?.stop(); playingFilm = null;
    if (event) { const mine = playingFilm = film(event, (path) => hass().hassUrl ? hass().hassUrl(path) : path, () => { if (playingFilm === mine) { mine.stop(); playingFilm = null; layout(); } }); $("film").replaceChildren(mine); }
  }
  /* where a moment is on the model: its camera, its door, or the room of whatever it is about */
  function placeOf(m) {
    const camera = home.cameras.find((row) => row.id === m.camera), doors = list(m.entities).flatMap((id) => home.openings.filter((opening) => opening.sensor === id));   // the one it is about comes first
    const door = doors.find((opening) => !opening.inner) || doors[0], room = camera ? whole(camera.room) : door ? whole(door.room) : list(m.entities).map((id) => roomFor(hass(), home, {entity_id:id})).find(Boolean) || null;
    return {camera, room, side:camera ? sideOf(home, room) : door && !door.inner ? roomOf(door.room)?.out ? sideOf(home, whole(door.room)) : door.side : "",
      name:camera ? app.name(camera.id) : upper(list(m.opened).join(", ")) || upper(door?.name || "") || room?.name || (list(m.entities)[0] ? app.name(m.entities[0]) : "")};
  }
  function showMoment(m) {
    const place = m && placeOf(m);
    shown = m ? {camera:place.camera?.id || "", name:place.name} : null;
    walk = m && list(m.walk).length > 1 ? walkOf(m.walk) : null;
    pointing = null;
    if (m) {
      replay.at = Date.parse(m.at) - 3000;
      t = clamp(Math.round(NOW - (Date.now() - replay.at) / MINUTE), 0, NOW - 1);
      shut = Boolean(place.side || !place.room);   // something inside the house opens it: the rest is seen from outside
      if (place.side) spin = facing(place.side, spin);
      if (place.room && !place.camera) pointing = {rooms:[place.room], until:Infinity};
      fire(m.kind === "alert" || m.kind === "visitor" ? "security" : "ai");
    } else { shut = true; replay.at = Date.now(); t = NOW - 1; }
    showFilm(m?.event);
    layout();
  }
  function rollTale(dt) {
    story.tick(dt);
    const {now} = story;
    if (shown && now && !now.paused) {
      replay.at += dt * 4000;   // a little quicker than it was, so a door is seen to open
      t = clamp(Math.round(NOW - (Date.now() - replay.at) / MINUTE), 0, NOW - 1);
      if (Math.floor(replay.at / 2000) !== replay.tick) { replay.tick = Math.floor(replay.at / 2000); paint(); }
    }
    wake();
  }
  /* somebody has just come home: what happened while they were out is one tap away. Asked once for each time somebody comes in. */
  async function cameHome() {
    if (!wants("story") || guests()) { welcome = null; return; }
    const since = Math.max(0, ...people.map((id) => states()[id]).filter((state) => state?.state === "home").map((state) => Date.parse(state.last_changed) || 0));
    if (welcome && Date.now() - Date.parse(welcome.end) > FRESH) { welcome = null; stale = 1; }
    if (since <= homeAt || Date.now() - since > FRESH) return;
    homeAt = since;
    try {
      const row = await hass().callWS({type:"sentient/house/story"}), out = list(row?.periods)[0];
      let had = "";
      try { had = localStorage.getItem(TOLD) || ""; } catch { /* storage switched off */ }
      if (gone || out?.kind !== "out" || !list(row.moments).length || out.end === had || Date.now() - Date.parse(out.end) > FRESH) return;
      welcome = {end:out.end, name:out.name || "", id:out.id};
      stale = 1;
    } catch { /* switched off, or not for this person */ }
  }
  const hello = () => welcome && live() && !replay ? `<button type="button" class="pill hello" data-tell="${esc(welcome.id)}">${picture("play")}${welcome.name ? `${own(welcome.name)}: ` : ""}${line("While you were out")}</button>` : "";
  function taleSays() {
    const told = story.now;
    return told ? storySays(told, {clockAt, picture, where:shown?.name, why:canAsk()}) : "";
  }

  /* ---------- The sun ---------- */
  let sunNow = {up:-90, strong:0}, sunDir = null;
  function followSun() {
    const {latitude, longitude} = hass().config || {}, on = wants("sun") && Number.isFinite(home.north) && Number.isFinite(latitude) && Number.isFinite(longitude);
    if (!on) { sunNow = {up:-90, strong:0}; return; }
    const at = sunAt(stamp(t), latitude, longitude), sky = weather();
    const state = live() ? sky?.state : changeAt(list(profile().weather)[0], t)?.[1];
    sunNow = {...at, strong:at.up > .5 ? sunshine(state, live() ? sky?.attributes?.cloud_coverage : undefined) : 0};
    // a blind that has come to rest somewhere else lets another patch of it in
    const panes = FL.flatMap((F) => F.openings.filter((o) => o.blind && isGlass(o))), rest = panes.some((o) => o.moving) ? sunDir?.rest : panes.map((o) => `${Math.round((o.shut || 0) * 25)}/${Math.round((o.tilt ?? 0) * 4)}`).join();
    if (sunNow.strong > 0 && (!sunDir || Math.abs(sunDir.up - at.up) > .6 || Math.abs(sunDir.round - at.round) > .8 || sunDir.rest !== rest) && (!sunDir || sunDir.done)) {
      for (const o of panes) o.cast = {shut:o.shut || 0, tilt:o.tilt ?? null};
      sunDir = {...at, way:sunWay(at, home.north), rest}; wake();
    }
  }
  function castSun(budget) {   // where it falls, a slice at a time
    if (!sunDir || sunDir.done) return;
    const end = performance.now() + budget;
    for (const F of FL) if (!F.shine(sunDir.way, end)) return;
    sunDir.done = true;
    paint();
  }
  const sunlit = () => sunNow.strong > .2 && sunDir?.done ? mains.filter((room) => !room.out && FL[room.f].sunny(room.id)) : [];

  /* ---------- What Sentient remembers, in the room it is about ---------- */
  let known = [], knownAt = 0, knownKey, knownRequest = null, knownEpoch = {};
  function syncKnown() {
    const key = viewScope();
    if (knownKey === key) return false;
    knownKey = key;
    known = []; memories = []; star = null; knownAt = 0; knownRequest = null; knownEpoch = {};
    return true;
  }
  async function loadKnown() {
    syncKnown();
    if (!showing || gone || guests() || knownRequest || Date.now() - knownAt < 2 * MINUTE) return;
    knownAt = Date.now();
    const key = knownKey, request = knownRequest = {};
    const current = () => showing && !gone && knownRequest === request && viewScope() === key;
    try {
      const {items} = await hass().callWS({type:"sentient/memories"});
      if (!current()) return;
      known = list(items).filter((item) => item.text && !item.owner);   // a note about one person isn't put on a wall
    } catch {
      if (current()) known = [];  // not allowed or not set up
    } finally {
      if (current()) { knownRequest = null; settleKnown(); paint(); }
    }
  }
  let memories = [];
  function settleKnown() {
    const count = new Map();
    memories = [];
    for (const item of known) {
      const links = list(item.links).map(String);
      const room = mains.find((q) => links.includes("house:" + q.id)) || mains.find((q) => q.area && links.includes("area:" + q.area))
        || mains.find((q) => links.some((id) => id.includes(".") && [...lampsIn(q), ...thingsIn(q)].some((row) => row.id === id)))
        || mains.find((q) => plain(item.text).includes(plain(q.name)));
      if (!room || (count.get(room) || 0) >= 6) continue;
      count.set(room, (count.get(room) || 0) + 1);
      memories.push({id:item.id, text:item.text, room, pinned:item.source === "house"});
    }
    if (star != null && !memories[star]) star = null;
  }
  const remembered = () => guests() || knownKey !== viewScope() ? [] : memories.filter((item) => !item.pinned || wants("notes"));
  const notesIn = (room) => wants("notes") ? remembered().filter((item) => item.pinned && item.room === room) : [];

  /* ---------- Guests ---------- */
  /* While Guest mode is on, the house is only what guests may use: the lights and the heating, or what was picked in Settings. */
  const forGuests = () => wants("guests") && guests();
  function onlyForGuests(plan) {
    const may = plan.guests && new Set(plan.guests), keep = (rows, always) => rows.filter((row) => may ? may.has(row.id) : always);
    Object.assign(plan, {lamps:keep(plan.lamps, true), looseLamps:keep(plan.looseLamps, true), things:keep(plan.things, false), looseThings:keep(plan.looseThings, false), cameras:[], contacts:[],
      openings:plan.openings.map(({sensor, cover, ...row}) => may?.has(cover) ? {...row, cover} : row), items:plan.items.map((row) => may?.has(row.device) ? row : {...row, device:undefined, undevice:1})});
    for (const room of plan.rooms) Object.assign(room, {motion:[], cameras:[]});
    return plan;
  }

  /* ---------- Music ---------- */
  let players = [], playing = new Map();   // every speaker in a room, and what is playing where
  const settlePlayers = () => { players = wants("music") && !forGuests() ? playersOf(hass(), home, new Map(works.filter((work) => SPEAKERS.includes(work.kind) && work.room).map((work) => [work.id, work.room]))) : []; };
  const speakerIn = (room) => playing.get(room.id) || players.filter((player) => player.room === room.id && states()[player.id]?.state === "paused" && states()[player.id].attributes?.media_title)[0];
  const call = (domain, service, data) => Promise.resolve(hass().callService(domain, service, data));
  const failed = () => say("That didn’t work. Home Assistant said no.", true);
  function moveMusic(from, room) {
    const way = from.room !== room.id && handover(hass(), from, players, room.id);
    if (from.room === room.id) return;
    if (!way) return say("Those two speakers can’t hand music over to each other.", true);
    fire("media");
    (way.how === "queue" ? call("music_assistant", "transfer_queue", {source_player:from.id, entity_id:way.to.id})
      : call("media_player", "join", {entity_id:from.id, group_members:[way.to.id]}).then(() => call("media_player", "unjoin", {entity_id:from.id}))).catch(failed);
    hot = room; setTimeout(() => { if (hot === room) { hot = null; wake(); } }, 900);
    if (navigator.vibrate) navigator.vibrate(20);
    paint();
  }

  /* ---------- Under More: what each of its views lists ---------- */
  const TECHNICAL = new Set(["boiler", "heater", "radiator", "smoke", "leak", "panel", "walltablet", "rack", "battery", "aircon", "softener", "solar", "router", "weatherstation", "electricmeter", "watermeter", "electricitymeter", "modem"]);
  const TOOLS = [["technical", "tools", "Technical equipment", "working"], ["story", "story", "The story of your day", "story"], ["leave", "leave", "Leaving", "checks"], ["bed", "moon", "Bedtime", "checks"], ["trouble", "battery", "Trouble spots", "troubles"], ["jobs", "tools", "Jobs due", "troubles"],
    ["exit", "exit", "Way out", "safety"], ["day", "clock", "The day in a minute", "closer"], ["try", "scene", "Try a routine", "routines"], ["views", "star", "My views", "closer"]];
  const tools = () => forGuests() ? [] : TOOLS.filter(([key, , , part]) => wants(part) && (key !== "day" || past) && (key !== "exit" || routes.length));
  let extras = {}, extrasAt = 0, rows = [], sure = null, routes = [], views = [], danger = [], dayAt = null;
  async function loadExtras(force) {
    if (!force && Date.now() - extrasAt < MINUTE || !wants("troubles") && !wants("routines")) return;
    extrasAt = Date.now();
    try { extras = await hass().callWS({type:"sentient/house/extras"}) || {}; if (!gone) paint(); } catch { extras = {}; }
  }
  /* Safety opens what Sentient already has: the way out of each room, else the devices that need seeing to. It switches nothing. */
  const safetyTool = () => tools().some(([key]) => key === "exit") ? "exit" : tools().some(([key]) => key === "trouble") ? "trouble" : "";
  /* Find: a room or a device by its name, and the house goes there. No AI is asked. */
  let found = [];
  function findable() {
    const rows = mains.map((room) => ({name:room.name, room}));
    const add = (name, id, roomId) => { const room = whole(roomId) || roomOf(roomId); if (name && room) rows.push({name, id, room, where:room.name}); };
    for (const work of works) add(work.name, work.id, work.room);
    for (const room of mains) for (const row of [...lampsIn(room), ...thingsIn(room)]) add(row.name, row.id, room.id);
    const seenAs = new Set();
    return rows.filter((row) => { const key = `${row.name}|${row.room.id}`.toLowerCase(); return !seenAs.has(key) && seenAs.add(key); });
  }
  const plainly = (words) => words.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f’']/g, "").trim();
  function matching(words) {
    const want = plainly(words), rows = findable();
    if (!want) return rows.filter((row) => !row.id);
    return rows.filter((row) => plainly(row.name).includes(want) || plainly(`${row.where || ""} ${row.name}`).includes(want))
      .sort((a, b) => Number(!plainly(a.name).startsWith(want)) - Number(!plainly(b.name).startsWith(want)));
  }
  function listFound() {
    found = matching($("find-box").value).slice(0, 12);
    $("found").innerHTML = found.length ? found.map((row, i) => `<button type="button" data-found="${i}"><b data-no-i18n>${esc(row.name)}</b>${row.where ? `<small data-no-i18n>${esc(row.where)}</small>` : ""}</button>`).join("") : line("Nothing in the house is called that.");
  }
  function findMenu(open) {
    $("find-menu").hidden = !open;
    $("finds").setAttribute("aria-expanded", String(open));
    if (!open) { $("find-box").value = ""; return; }
    listFound(); $("find-box").focus();
  }
  function flyTo(row) {
    if (!row) return;
    findMenu(false);
    if (lens === "more" || lens === "mind") setLens("light");
    look(row.room);
    hot = row.room; setTimeout(() => { if (hot === row.room) { hot = null; wake(); } }, 1600); wake();
  }
  /* "Where is the vacuum?" in the box along the bottom is answered by the house itself, when it is one thing it can point at */
  function whereIs(words) {
    const asked = /^\s*where(?:[’']s| is| are)\s+(?:the |my |our )?(.+?)[\s?.!]*$/i.exec(words);
    if (!asked || !solid()) return false;
    const rows = matching(asked[1]), exact = rows.filter((row) => plainly(row.name) === plainly(asked[1])), row = (exact.length ? exact : rows).length === 1 ? (exact.length ? exact : rows)[0] : null;
    if (!row) return false;
    flyTo(row);
    say(row.where ? `${row.name}: ${row.where}` : row.name);   // plain words: the headline marks them as the house's own
    return true;
  }
  root.addEventListener("input", (event) => { if (event.target.id === "find-box") listFound(); });
  root.addEventListener("keydown", (event) => {
    if (event.target.id !== "find-box") return;
    if (event.key === "Enter") { event.preventDefault(); flyTo(found[0]); }
    else if (event.key === "Escape") findMenu(false);
  });
  const troubles = () => troublesOf(hass(), home, app.sensor("health")?.attributes?.issues);
  const STILL = ["off", "pause", "dock", "park"];
  const leftBehind = (night) => leftOn(home, {
    open:openNow().map((contact) => ({...contact, door:contact.opening ? contact.opening.door : contact.door})),
    lamps:[...home.lamps, ...home.looseLamps].filter(lit), things:[...home.things, ...home.looseThings].filter((row) => stateOf(row.id) === "on"),
    works:works.filter((work) => !work.twice && !STEADY.includes(work.kind) && isOn(work)).map((work) => ({...work, can:STILL.includes(tapOf(work, states()[work.id]?.state, states()[work.id]?.attributes, true))})),
    music:[...playing.values()].filter((row) => !works.some((work) => work.id === row.id)),
  }, night);
  const jobRows = () => list(extras.jobs).map((job) => ({key:"j-" + job.name, id:job.entity_id || "", name:job.name, kind:"job", why:job.why, room:(works.find((work) => work.id === job.entity_id)?.room || roomFor(hass(), home, job)?.id) || ""}));
  function toolRows() {
    if (lens !== "more" || !live()) return [];
    if (tool === "leave" || tool === "bed") return leftBehind(tool === "bed").map((row) => ({key:row.id, ...row}));
    if (tool === "trouble") return troubles();
    if (tool === "jobs") return jobRows();
    if (tool === "technical") return works.filter((work) => !work.twice && roomOf(work.room) && states()[work.id]).map((work) => ({...work, key:work.piece, equipment:true})).sort((a, b) => Number(TECHNICAL.has(b.kind)) - Number(TECHNICAL.has(a.kind)));
    if (tool === "exit") return danger.map((row) => ({key:row.id, ...row}));
    return [];
  }
  /* where a row is on the model: on its own piece, lamp, door or plug, else in the middle of its room */
  function pointOf(row) {
    const work = works.find((one) => one.piece === row.piece || row.id && one.id === row.id);
    if (work && pieces.has(work.piece)) return [work.f, overPiece(work)];
    const lamp = row.id && [...home.lamps, ...home.things].find((one) => one.id === row.id);
    if (lamp) return [roomOf(lamp.room).f, spot(lamp)];
    const opening = row.id && FL.flatMap((F) => F.openings.map((one) => [F, one])).find(([, one]) => one.sensor === row.id);
    if (opening) { const [F, q] = opening; return [F.f, q.ns ? [q.m, 1.2 + q.lift, q.k] : [q.k, 1.2 + q.lift, q.m]]; }
    const room = roomOf(row.room);
    if (!room) return null;
    const x = (room.r[0] + room.r[2]) / 2, z = (room.r[1] + room.r[3]) / 2;
    return [room.f, [x, .6 + FL[room.f].ground.at(x, z), z]];
  }
  /* a second tap within a few seconds: for what shouldn't happen by brushing the screen */
  function surely(key, what) {
    if (sure?.key === key && Date.now() < sure.until) { sure = null; what(); return true; }
    sure = {key, until:Date.now() + SURE};
    setTimeout(() => { if (sure?.key === key && Date.now() >= sure.until) { sure = null; if (!gone) paint(); } }, SURE + 50);
    paint();
    return false;
  }
  const asked = (key) => sure?.key === key && Date.now() < sure.until;
  function sortRow(row) {
    if (row.equipment) return live() && !forGuests() && app.info(row.id);
    if (row.kind === "job") return void surely(row.key, () => call("sentient", "maintenance_done", {job:row.name}).then(() => loadExtras(true), failed));
    if (row.kind === "open") return look(whole(row.room) || null);
    if (row.kind === "music" && !row.piece) { hope(row.id, "paused"); call("media_player", "media_pause", {entity_id:row.id}).catch(failed); return paint(); }
    if (row.piece && row.can) return press(row.piece);
    if (row.can) { send(row.id, false); return paint(); }
    if (row.id) app.info(row.id);
  }
  function openTool(key) {
    if (key === "story") return tell();
    stopPretend(); dayAt = null; t = NOW; sure = null; focus = null; near = false;
    tool = key; choosing = false;
    if (key === "day") { dayAt = 0; t = 0; shut = false; }
    if (["trouble", "jobs", "leave", "bed", "exit", "try", "technical"].includes(key)) shut = false;
    if (key === "jobs" || key === "try") loadExtras();
    if (key === "views") loadViews();
    fire(FIRES.more); layout(); paint();
  }
  const KINDS = {light:"bulb", thing:"plug", open:"house", hot:"heat", music:"music", battery:"battery", offline:"plug", stuck:"plug", job:"tools", smoke:"smoke", water:"drop"};
  const rowPicture = (row) => { const work = works.find((one) => one.piece === row.piece); return work ? kindPicture(work) : row.kind === "thing" ? pictured([...home.things, ...home.looseThings].find((one) => one.id === row.id) || {id:row.id, name:row.name}) : picture(KINDS[row.kind] || "plug"); };
  function rowSays(row) {
    if (row.equipment) { const state = states()[row.id]; return state && !DOWN.includes(state.state) ? own(state.state) : line("Not answering"); }
    if (asked(row.key)) return line("Tap again to confirm");
    if (row.kind === "open") return `<span>open</span> ${own(span(row.minutes))}`;
    if (row.kind === "battery") return row.level == null ? line("Battery low") : own(row.level + "%");
    if (row.kind === "offline") return line("Not answering");
    if (row.kind === "stuck") return line("Hasn’t changed for days");
    if (row.kind === "job") return line("Due");
    if (["smoke", "water"].includes(row.kind)) return own(whole(row.room)?.name || "");
    return line(row.can || row.piece ? "On" : "Playing");
  }
  const back = (label = "Back") => `<button type="button" class="pill" data-tool="">${label}</button>`;
  function toolShelf() {
    if (!tool) return tools().map(([key, icon, name]) => {
      const n = key === "leave" ? leftBehind(false).length : key === "trouble" ? troubles().length : key === "jobs" ? list(extras.jobs).length : 0;
      return `<button type="button" class="on-item" data-tool="${key}" style="--v:${n ? 1 : 0};--c:${n && key !== "leave" ? "var(--heed)" : "var(--cy)"}"><u>${picture(icon)}${n ? `<em data-no-i18n>${n}</em>` : ""}</u>${line(name)}</button>`;
    }).join("");
    if (tool === "day") return back() + `<button type="button" class="pill" data-tool="day">Play it again</button>`;
    if (tool === "try") {
      if (pretend) {
        const {row} = pretend;
        return `<button type="button" class="pill" data-pretend="">Back</button><button type="button" class="pill go" data-carry>${asked("carry") ? "Tap again to confirm" : "Do it for real"}</button>`
          + row.changes.slice(0, 14).map((change) => `<p class="step on">${own(app.name(change.entity_id))}<b>${change.state === "on" ? change.brightness_pct ? own(change.brightness_pct + "%") : line("On") : change.state === "off" ? line("Off") : own(change.state)}</b></p>`).join("");
      }
      return back() + (list(extras.routines).length ? list(extras.routines).map((row, i) => `<button type="button" class="visit" data-pretend="${i}">${picture("play")}<span><b data-no-i18n>${esc(row.name)}</b>${line({routine:"Routine", scene:"Scene", script:"Script"}[row.kind])}</span></button>`).join("") : `<p class="quiet">There is nothing to try yet. Routines, scenes and scripts that switch something show here.</p>`);
    }
    if (tool === "views") return back() + (mayEditViews() ? views : []).map((view, i) => `<span class="kept"><button type="button" class="visit" data-view="${i}">${picture(view.lens)}<span><b data-no-i18n>${esc(view.name)}</b></span></button><button type="button" class="off" data-forget="${i}" aria-label="Remove">×</button></span>`).join("")
      + (mayEditViews() && views.length < 8 ? `<button type="button" class="pill" data-keep>Keep the view I just had</button>` : "");
    const can = rows.filter((row) => row.can && row.kind !== "open").length;
    return back() + rows.map((row, i) => `<button type="button" class="on-item row ${row.kind}${waiting.has(row.id) ? " wait" : ""}" data-row="${i}" style="--c:${["open", "hot", "battery", "offline", "smoke", "water"].includes(row.kind) ? "var(--heed)" : "var(--cy)"}"><u>${rowPicture(row)}</u>${own(row.name)}<small>${rowSays(row)}</small></button>`).join("")
      + (["leave", "bed"].includes(tool) && can > 1 ? `<button type="button" class="pill" data-sort-all>${asked("all") ? "Tap again to confirm" : "Turn them all off"}</button>` : "");
  }
  function toolSays() {
    if (pretend) return `${own(pretend.row.name)}: ${line("only a preview. Nothing has changed.")}${pretend.row.unsure ? ` ${line("Some steps can’t be shown here.")}` : ""}`;
    const n = rows.length;
    if (tool === "leave" || tool === "bed") return n ? `${own(String(n))} ${line("still on or open. Tap one to sort it out.")}` : line("Everything is off and shut.");
    if (tool === "trouble") return n ? line("These need seeing to.") : line("Every battery and device looks fine.");
    if (tool === "jobs") return n ? line("Jobs that are due. Tap one twice when it’s done.") : line("No jobs are due.");
    if (tool === "exit") return danger.length ? `${own(danger.map((row) => row.name).join(", "))}. ${line("Get out if you’re in danger.")}` : `${line("The nearest way out of each room.")}${routes.some((route) => route.unsure) ? ` ${line("Draw the inside doors in Settings to make it exact.")}` : ""}`;
    if (tool === "day") return line("The day in a minute");
    if (tool === "try") return line("Pick one to see what it would do.");
    if (tool === "views") return line("My views");
    if (tool === "technical") return line("Select equipment to see its details.");
    return line("What would you like to see?");
  }
  /* trying a routine: the house shows what it would do, and nothing is sent */
  function tryOut(row) { pretend = {row, states:new Map(row.changes.map((change) => [change.entity_id, change]))}; shut = false; focus = null; layout(); paint(); }
  function stopPretend() { if (pretend) { pretend = null; sure = null; } }
  function carryOut() {
    const {row} = pretend;
    for (const change of row.changes) hope(change.entity_id, change.state, change.brightness_pct ? change.brightness_pct / 100 : undefined);
    stopPretend();
    (row.kind === "routine" ? call("sentient", "run_routine", {name:row.id}) : call(row.kind, "turn_on", {entity_id:row.id})).catch(failed);
    fire("devices"); paint();
  }
  /* views of your own are kept with your Home Assistant user, so every screen you are signed in on has them */
  let lastView = null, viewsAt = 0, viewsKey, viewsRequest = null, viewsReady = false;
  const KEEP_AS = "sentient_house_views";
  const viewScope = () => JSON.stringify([hass().user?.id ?? null, hass().user?.is_admin === true, guests()]);
  function syncViews() {
    const key = viewScope();
    if (key === viewsKey) return false;
    viewsKey = key;
    views = []; lastView = null; viewsAt = 0; viewsReady = false; viewsRequest = null;
    return true;
  }
  const mayEditViews = () => viewsReady && !viewsRequest && viewsKey === viewScope() && !guests();
  async function loadViews() {
    syncViews();
    if (!showing || gone || guests() || viewsRequest || Date.now() - viewsAt < MINUTE) return;
    viewsAt = Date.now();
    const key = viewsKey, request = viewsRequest = {};
    const current = () => showing && !gone && viewsRequest === request && viewScope() === key;
    try {
      const result = await hass().callWS({type:"frontend/get_user_data", key:KEEP_AS});
      if (!current()) return;
      views = list(result?.value).filter((view) => view && LENSES.some(([key]) => key === view.lens)).slice(0, 8);
      viewsReady = true;
    } catch {
      if (current()) { views = []; viewsReady = false; }
    } finally {
      if (current()) { viewsRequest = null; paint(); }
    }
  }
  const keepViews = () => {
    if (!mayEditViews()) return;
    hass().callWS({type:"frontend/set_user_data", key:KEEP_AS, value:views}).catch(failed);
    paint();
  };
  const viewNow = () => ({lens, shut, spin:+spin.toFixed(2), room:focus?.id || "", near, nearSpin:+nearSpin.toFixed(2)});
  function showView(view) {
    tool = ""; lens = view.lens === "power" && !meters.length ? "light" : view.lens; shut = Boolean(view.shut); spin = Number(view.spin) || spin;
    focus = mains.find((room) => room.id === view.room) || null; near = Boolean(view.near && focus); nearSpin = Number(view.nearSpin) || 0;
    if (lens === "mind") loadKnown();
    layout(); paint();
  }
  function nameView(view) {
    const kind = LENSES.find(([key]) => key === view.lens)[1], where = roomOf(view.room)?.name || "";
    const word = app.occupancyText?.(kind) || kind;
    return [where, word].filter(Boolean).join(", ");
  }

  /* ---------- Turning to what matters ---------- */
  let pointing = null, alert = null, saidAt = "", justSaid = null;   // justSaid: the last line spoken aloud, for as long as "Why?" is worth offering
  const handsOff = () => Date.now() - touchedAt > HANDS_OFF && !replay && !pretend && !turning && !holding && dayAt === null;
  function pointTo(rooms, seconds = 12) {
    if (!wants("points") || !rooms.length) return;
    pointing = {rooms, until:Date.now() + seconds * 1000};
    const side = shut && !turning && sideOf(home, rooms[0]);
    if (side) { spin = facing(side, spin); layout(); }
    wake();
  }
  /* what Sentient has just said out loud, wherever it was said */
  function heard() {
    const log = app.sensor("last_spoken"), last = list(log?.attributes?.log).filter((row) => row.said).reduce((a, b) => !a || Date.parse(b.time) > Date.parse(a.time) ? b : a, null);
    const was = saidAt;
    saidAt = last?.time || "";
    if (!was || !saidAt || saidAt === was || Date.now() - Date.parse(saidAt) > 30000 || guests()) return;
    if (canAsk()) { justSaid = {text:last.said, time:saidAt, until:Date.now() + clamp(last.said.length * 90, 15000, 40000)}; stale = 1; }
    if (handsOff()) pointTo(roomsSaid(home, last.said));
  }
  /* somebody at a door, a gate or the bell: turn to it and show the camera that sees it, then go back to how it was */
  function alertTo(step) {
    if (!wants("points") || forGuests() || !step || danger.length || !handsOff() && !alert) return;
    const side = step.side || sideOf(home, step.camera && whole(home.cameras.find((camera) => camera.id === step.camera)?.room));
    const nearest = step.camera || cameraAt(step.id) || home.cameras.filter((camera) => sideOf(home, whole(camera.room)) === side || whole(camera.room) === step.room)[0]?.id || "";
    alert = {...step, camera:nearest, until:Date.now() + ALERT, was:alert?.was || {lens, shut, spin, focus, tool, near}};
    idling = false; lens = "watch"; focus = null; near = false; shut = true; choosing = false; tool = "";
    if (side) spin = facing(side, spin);
    fire("security"); layout(); paint();
  }
  /* the camera placed to look at a door or a gate, the closest of them: from where it stands and which way it faces, not from its name */
  function cameraAt(sensor) {
    const seeing = FL.flatMap((F) => F.openings.filter((one) => one.sensor === sensor).flatMap((one) => {
      const x = one.ns ? one.m : one.k + one.out[0] * .5, z = one.ns ? one.k + one.out[1] * .5 : one.m;
      return F.sight.views.filter((view) => within([x, z], [[view.x, view.z], ...view.edge])).map((view) => [Math.hypot(view.x - x, view.z - z), view.camera.id]);
    }));
    return seeing.sort((a, b) => a[0] - b[0])[0]?.[1] || "";
  }
  function alertOver() {
    const {was} = alert;
    alert = null;
    ({lens, tool, near} = was);
    shut = was.shut; spin = was.spin; focus = mains.find((room) => room.id === was.focus?.id) || null;
    layout(); paint();
  }
  const cameraFor = () => app.cameraViews() ? alert?.camera : "";
  function watchDoors(from, to) {
    if (!wants("points")) return;
    const came = (id) => from[id]?.state === "off" && to[id]?.state === "on";
    for (const door of outsideDoors(home)) if (came(door.sensor)) return alertTo({id:door.sensor, name:door.name, does:"open", side:roomOf(door.room)?.out ? sideOf(home, whole(door.room)) : door.side, room:door.room});
    for (const camera of home.cameras) if (came(personSensor(camera.id))) return alertTo({id:personSensor(camera.id), name:camera.name, does:"person", camera:camera.id});
    for (const id of bells) {
      const rang = id.startsWith("event.") ? from[id] && to[id]?.state !== from[id].state && !DOWN.includes(to[id]?.state) && !DOWN.includes(from[id].state) : came(id);
      if (rang) return alertTo({id, name:app.name(id), does:"bell", side:sideOf(home, roomFor(hass(), home, {entity_id:id, name:app.name(id)})) || "N"});
    }
  }
  let bells = [];
  // a doorbell camera has a dozen sensors with "doorbell" in the name (noise, tamper, cat): only one that ends in the bell itself, or in it being pressed, is somebody ringing
  const RINGS = /(door ?bell|klingel|sonnette|timbre|campanello)( (press|pressed|push|pushed|button|ring|ringing|rang|ding|chime|visitor|call))?( \d+)?$/i;
  const findBells = () => Object.keys(states()).filter((id) => id.startsWith("event.") ? states()[id].attributes?.device_class === "doorbell" : id.startsWith("binary_sensor.") && RINGS.test(id.replaceAll("_", " "))).slice(0, 6);
  function mindDanger() {
    const now = wants("safety") ? hazardsOf(hass(), home) : [], had = new Set(danger.map((row) => row.id)), fresh = now.some((row) => !had.has(row.id)), over = danger.length && !now.length;
    danger = now;
    if (fresh || over) {
      routes = waysOut(home, new Set(now.filter((row) => row.kind === "smoke").map((row) => row.room)));
      if (fresh) { alert = null; idling = false; openToolFor("exit"); }
      else if (tool === "exit") setLens("light");
    }
  }
  const openToolFor = (key) => { if (replay) stopReplay(); lens = "more"; openTool(key); };

  /* ---------- Outside ---------- */
  let sky = skyOf(""), season = {is:""}, warm = new Set(), leaks = [], bodies = null;
  const outside = () => sky.rain > .02 || sky.snow > .02 || sky.storm || sky.wind > .05 || season.is || season.fireworks;
  function followSky() {
    const now = weather(), at = new Date(stamp(t)), {latitude, longitude, country} = hass().config || {};
    const up = Number.isFinite(latitude) && Number.isFinite(longitude) ? sunAt(+at, latitude, longitude).up : 90;
    sky = wants("weather") ? skyOf(live() ? now?.state : changeAt(list(profile().weather)[0], t)?.[1], live() ? now?.attributes : {}, up) : skyOf("");
    season = wants("seasons") ? seasonOf(at, latitude, country) : {is:""};
    if (!wants("weather")) sky.night = season.is === "fireflies" ? skyOf("", {}, up).night : 0;
    const air = $("air"), look = `--night:${sky.night.toFixed(2)};--fog:${sky.fog};--cloud:${sky.cloud.toFixed(2)}`;
    if (air._look !== look) air.style.cssText = air._look = look;
    bodies = wants("weather") && Number.isFinite(latitude) && Number.isFinite(longitude) ? {sun:sunAt(+at, latitude, longitude), moon:moonAt(+at, latitude, longitude), south:latitude < 0} : null;
    if (shut && Boolean(bodies) !== skyKept) layout(); else drawSky();
  }
  /* the sun and the moon where they really are, on their own side of the house, with as much cloud as there is */
  const CLOUD = `<svg viewBox="-60 -34 120 52"><path d="M-40 14A15 15 0 0 1-38-15A21 21 0 0 1-1-25A17 17 0 0 1 28-15A15 15 0 0 1 42 14Z"/><path class="in" d="M-27 5A11 11 0 0 1-15-6M4-13A12 12 0 0 1 22-5"/></svg>`;
  const SUN = `<svg viewBox="-50 -50 100 100"><circle class="disc" r="21"/><circle class="ring" r="29"/><circle class="ticks" r="37"/></svg>`;
  function drawSky() {
    const band = skyBand(shutBox, skyTop, roofTop, narrow || squat ? 15 : 22);
    const r = band.radius, drawn = Boolean(bodies) && shut && !focus && W > 0 && r >= 4, draw = (node, html) => { if (node._html !== html) node.innerHTML = node._html = html; };
    const place = (node, x, y, size, opacity) => {
      const look = opacity > 0 ? `width:${size.toFixed(1)}px;height:${size.toFixed(1)}px;transform:translate(${(x - size / 2).toFixed(1)}px,${(y - size / 2).toFixed(1)}px);opacity:${opacity.toFixed(2)}` : "opacity:0";
      if (node._look !== look) node.style.cssText = node._look = look;
    };
    const air = $("air"), sun = air.querySelector(".sun"), moon = air.querySelector(".moon"), clouds = air.querySelector(".clouds");
    const up = (body) => drawn ? clamp((body.up + .8) / 1.6, 0, 1) : 0, front = Number.isFinite(home?.north) ? home.north : bodies?.south ? 0 : 180;
    const at = (body) => inSky(body, front, spin, band.box, r);
    let first = null;
    if (drawn && bodies.moon.up > -.8) {
      first = at(bodies.moon);
      draw(moon, `<svg viewBox="-50 -50 100 100"><circle class="dark" r="24"/><path d="${moonShape(bodies.moon.phase, 24, bodies.south)}"/></svg>`);
    }
    place(moon, ...(first || [0, 0]), r * 4.2, drawn && first ? up(bodies.moon) * (.15 + .85 * sky.night) * (1 - .6 * sky.cloud) : 0);
    if (drawn && bodies.sun.up > -.8) { first = at(bodies.sun); draw(sun, SUN); }
    place(sun, ...(first || [0, 0]), r * 4.8, drawn && bodies.sun.up > -.8 ? up(bodies.sun) : 0);
    // the first cloud half covers whichever is out, and all of it when there is nothing but cloud
    const all = drawn ? cloudPlaces(sky.cloud, shutBox, skyTop, () => band.box[3], narrow ? 92 : squat ? 88 : 150, first, r) : [];
    draw(clouds, all.map(() => `<i>${CLOUD}</i>`).join(""));
    all.forEach(({x, y, wide, clear}, i) => place(clouds.children[i], x, y, wide, clear ? 1 : 0));
  }
  /* rooms with the heating on now: by their own thermostat or heater, or all of them when one thermostat does the lot */
  function followHeat() {
    warm = new Set(); leaks = [];
    if (!wants("weather") || !live() || pretend) return;
    const heats = (id) => { const state = states()[id]; return state && (state.attributes?.hvac_action ? ["heating", "preheating"].includes(state.attributes.hvac_action) : state.state === "heat" && state.attributes?.current_temperature < state.attributes?.temperature); };
    for (const work of works) if (["heater", "radiator"].includes(work.kind) && isOn(work)) warm.add(work.room);
    const all = list(profile().climate);
    for (const id of all) if (heats(id)) { const room = roomFor(hass(), home, {entity_id:id}); if (room && all.length > 1) warm.add(room.id); else warm = true; if (warm === true) break; }
    leaks = warm === true || warm.size ? escaping(home, openNow(), warm) : [];
  }

  /* ---------- Words ---------- */
  const locale = () => { const l = hass().locale?.language || hass().language || "en"; return l === "en" ? "en-GB" : l; };
  const twelve = () => ({"12":true, "24":false})[hass().locale?.time_format];
  let timeLocale, timeFormat, timeFormatter;
  function clockAt(when) {
    const language = locale(), hour12 = twelve(), date = new Date(when);
    if (!timeFormatter || language !== timeLocale || hour12 !== timeFormat) {
      timeLocale = language;
      timeFormat = hour12;
      timeFormatter = new Intl.DateTimeFormat(language, {hour:"2-digit", minute:"2-digit", hour12});
    }
    return Number.isNaN(+date) ? date.toString() : timeFormatter.format(date);
  }
  const span = (m) => m < 90 ? `${Math.max(1, Math.round(m))} min` : `${Math.round(m / 60)} h`;
  const line = (text) => `<span>${esc(text)}</span>`;

  /* ---------- The stage ---------- */
  const uni = {uLook:{value:0}, uRes:{value:new T.Vector2()}, uPx:{value:1}, uT:{value:0}, uRain:{value:0}, uM:{value:80}, uOut:{value:1}, uLow:{value:new T.Vector2(-1, .1)}, uPic:{value:NO_PICTURE}};
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(20, 1, 100, 12000), canvas = $("house");
  const gl = new T.WebGLRenderer({canvas, antialias:true, alpha:true, premultipliedAlpha:true, powerPreference:"high-performance"});
  gl.setClearColor(0, 0);
  const FL = [], beam = new Lines(240, uni, {value:1});
  beam.mesh.material.depthTest = false;
  scene.add(beam.mesh);
  const air = new Lines(900, uni, {value:1});   // the weather and the time of year, round the house
  let plot = [0, 0, 0, 0];

  /* the photos somebody chose for a floor or a wall: small copies side by side in one picture, so a tablet holds only one */
  const photos = new Map(), sheet = document.createElement("canvas");
  let sheetMap = null;
  function hangPhotos() {
    const wanted = home.rooms.flatMap((room) => [room.floor, room.walls]).filter((look) => look?.is === "photo" && look.photo);
    for (const look of wanted) {
      let one = photos.get(look.photo);
      if (!one && photos.size < CELLS * CELLS) {
        photos.set(look.photo, one = {cell:photos.size});
        const image = new Image();
        image.onload = () => {
          if (gone) return;
          sheetMap ??= Object.assign(new T.CanvasTexture(sheet), {generateMipmaps:false, minFilter:T.LinearFilter, flipY:false});
          if (sheet.width !== 256 * CELLS) sheet.width = sheet.height = 256 * CELLS;
          sheet.getContext("2d").drawImage(image, one.cell % CELLS * 256, Math.floor(one.cell / CELLS) * 256, 256, 256);
          sheetMap.needsUpdate = true; uni.uPic.value = sheetMap; one.ready = true;
          clearTimeout(hung); hung = setTimeout(() => { if (!gone && home) { hangPhotos(); build(); layout(); paint(); } }, 60);
        };
        const url = `/api/image/serve/${look.photo}/512x512`;
        image.src = hass().hassUrl ? hass().hassUrl(url) : url;
      }
      if (one?.ready) look.cell = one.cell; else delete look.cell;
    }
  }
  let hung = 0;
  let outline = [], roofTop = 0, roofLines = null, TOP = 0, cut = null, baked = false;
  const free = (floor) => { floor.pictures?.forEach((one) => one.dispose()); scene.remove(floor.group); floor.group.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); }); };

  function build() {
    air.mesh.removeFromParent();   // it goes from one model to the next
    FL.splice(0).forEach(free);
    const {cut:high, furniture} = wanted();
    cutNow = high; builtAs = JSON.stringify(wanted()); picturesDue = true; floorPics = [];
    FL.push(...home.floors.map((_, f) => buildFloor(home, f, uni, {cut:high, keep:furniture ? null : new Set(links.map((link) => link.piece))})));
    const top = FL.length - 1;
    const box = (rooms, y0, y1, edge) => {
      const at = (k, fn) => fn(...rooms.map((r) => r[k]));
      return [at(0, Math.min) - edge, at(2, Math.max) + edge].flatMap((x) => [at(1, Math.min) - edge, at(3, Math.max) + edge].flatMap((z) => [[x, y0, z], [x, y1, z]]));
    };
    outline = [];
    // the layout's own roofs, which may stand higher or lower than the one pitched roof drawn without them
    const roofs = home.roofs?.length ? roofsOf(home, STOREY, WALL_HEIGHT, RIDGE) : null;
    for (const F of FL) {
      F.glow = glows(24, uni);
      F.fig = figures(20, uni, F.u.uDim);
      F.shell = shellOf(home, F.f, uni, F);
      // a window the slope cuts through lies in it while the house is shut
      for (const o of F.openings) o.pane = roofs && !o.door && !o.inner && !o.low ? rooflight(roofs, Boolean(o.ns), o.k, (o.a + o.b) / 2, o.b - o.a, F.f * STOREY, 2.05, 1.1, F.f) : null;
      F.sight = sights(home, F.f, uni, F.u.uDim);
      F.screen = screens(12, uni, F.u.uDim);
      F.pictures = pictures(home, F, uni);
      F.slats = slats(Math.max(1, F.openings.filter((o) => o.blind || isGarage(o)).length) * 40, uni, F.u.uDim);
      F.group.add(F.glow.mesh, F.fig.mesh, F.shell.mesh, F.shell.lines, F.sight.mesh, F.screen.mesh, F.slats.mesh, ...F.pictures.map((one) => one.mesh));
      F.levels = F.lamps.map(() => 0);
      F.group.rotation.order = "XYZ";
      F.c = {x:0, y:0, z:0, s:50, a:.4, b:0, d:0};
      F.g = {...F.c};
      scene.add(F.group);
      const all = F.rooms.map((q) => q.r), inside = F.inside.map((q) => q.r), up = F.f * STOREY;
      // the corners used to fit it to the screen: without its gardens, but with room for their names
      const names = F.rooms.filter((q) => q.out && !q.of).map((q) => inFront(home, q) ? [0, -AHEAD] : [NAME, 0]), edge = (k) => inside.map((r) => r[k]), house = [Math.min(...edge(0)), Math.min(...edge(1)), Math.max(...edge(2)), Math.max(...edge(3))];
      F.house = house;
      F.pts = [...box([[house[0], house[1] + Math.min(0, ...names.map((n) => n[1])), house[2], house[3] + Math.max(0, ...names.map((n) => n[0]))]], -.2, 0, .22), ...box(inside, 0, Math.max(1.1, cutNow), .1)];
      const ridge = [0, 2].map((k) => [k ? Math.max(...inside.map((q) => q[2])) : Math.min(...inside.map((q) => q[0])), WALL_HEIGHT + RIDGE,
        (Math.min(...inside.map((q) => q[1])) + Math.max(...inside.map((q) => q[3]))) / 2]);
      outline.push(...[...(F.f ? [] : box(all, F.ground.base, .55 + Math.max(0, ...F.ground.yards.flatMap((yard) => [yard.up,yard.slope?.end??yard.up])), .22)), ...box(inside, 0, WALL_HEIGHT, .2), ...(roofs ? roofs.parts.filter((part) => part.f === F.f).flatMap((part) => [part.a, part.c].flatMap(x=>[part.b, part.d].map(z=>[x, part.top - up, z]))) : F.f === top ? ridge : [])].map(([x, y, z]) => [x, y + up, z]));
    }
    TOP = (roofs ? Math.max(top * STOREY + WALL_HEIGHT, roofs.highest) : top * STOREY + WALL_HEIGHT + RIDGE) + .3;
    roofLines = roofs ? roofEaves(roofs) : null;
    const lowest = FL[0].rooms.map((room) => room.r);
    plot = [0, 1, 2, 3].map((k) => (k < 2 ? Math.min : Math.max)(...lowest.map((r) => r[k]), FL[0].house[k] + (k < 2 ? -1.6 : 1.6)));
    FL[0].group.add(air.mesh);
    cut = shut ? TOP : Math.min(cut ?? 0, TOP);
    baked = false; sunDir = null; groundAt = 0;
  }
  // light is worked out a slice at a time, so the screen never waits for it
  function bake(budget) {
    const end = performance.now() + budget;
    for (const F of FL) {
      F.at ??= 0;
      while (F.at < F.count) {
        F.bake(F.at++);
        if (!(F.at & 63) && performance.now() > end) { F.done(); return false; }
      }
      if (!F.ok) { F.ok = true; F.done(); }
    }
    return true;
  }

  /* ---------- The new look, switched on in Settings: solid walls, a small orb out of the way, floors and styles to pick ---------- */
  const solid = () => app.solid?.() === true;
  let chosen = {style:"neon", walls:"half", sunset:false, furniture:true, labels:"names", buttons:true}, floorShown = null, looked = false;
  try {
    const kept = JSON.parse(localStorage.getItem(LOOK_KEY) || "{}");
    if (kept.names === false) kept.labels = "off";   // the switch this screen had before
    delete kept.names;
    chosen = {...chosen, ...kept};
  } catch { /* storage switched off: the choice lasts while the page does */ }
  let cutNow = CUT, builtAs = "", swatchesDue = false, picturesDue = true, floorPics = [];
  const wanted = () => solid() ? {cut:CUTS[chosen.walls] || CUT, furniture:chosen.furniture !== false} : {cut:CUT, furniture:true};
  const styleNow = () => chosen.sunset && states()["sun.sun"]?.state === "below_horizon" ? "warm" : chosen.style;
  function dress() {
    const on = solid(), style = LOOKS.findIndex(([key]) => key === styleNow()), number = on ? Math.max(0, style) + 1 : 0;
    if (uni.uLook.value !== number) picturesDue = true;
    uni.uLook.value = number;
    for (const F of FL) F.u.uFade.value = number === 1 || number === 2 ? .45 : 1;
    stage.classList.toggle("solid", on);
    stage.dataset.look = on ? LOOKS[number - 1][0] : "";
    stage.classList.toggle("no-names", on && chosen.labels === "off");
    stage.classList.toggle("no-buttons", on && !chosen.buttons);
    const shape = JSON.stringify(wanted());
    if (FL.length && shape !== builtAs) { build(); dress(); layout(); for (const F of FL) Object.assign(F.c, F.g); }
    if (on !== looked) { looked = on; if (!on) { floorShown = null; lookMenu(false); findMenu(false); } layout(); }
  }
  function lookMenu(open) {
    const menu = $("look-menu"), picked = (yes) => `aria-pressed="${Boolean(yes)}"`;
    menu.hidden = !open;
    $("looks").setAttribute("aria-expanded", String(open));
    if (!open) { menu.innerHTML = ""; return; }
    const segment = (name, key, list) => `<div class="opt"><span>${name}</span><span class="seg" role="group" aria-label="${name}">${list.map(([value, words]) => `<button type="button" data-set="${key}" data-value="${value}" ${picked(chosen[key] === value)}>${words}</button>`).join("")}</span></div>`;
    const toggle = (name, key) => `<button type="button" class="opt" data-show="${key}" ${picked(chosen[key])}><span>${name}</span><u></u></button>`;
    menu.innerHTML = `<h3>Look</h3><div class="styles">${LOOKS.map(([key, name]) => `<button type="button" data-style-to="${key}" ${picked(chosen.style === key)}><canvas data-swatch="${key}" width="184" height="128"></canvas><span>${name}</span></button>`).join("")}</div>`
      + segment("Walls", "walls", WALLS_HIGH) + toggle("Change to Warm home after sunset", "sunset") + toggle("Furniture", "furniture") + toggle("Device buttons on the house", "buttons") + segment("Labels", "labels", LABELS);
    swatchesDue = true; wake();
  }
  function choose(change) {
    chosen = {...chosen, ...change};
    try { localStorage.setItem(LOOK_KEY, JSON.stringify(chosen)); } catch { /* it lasts while the page does */ }
    picturesDue = true;
    dress(); paint(); lookMenu(true); wake();
  }
  /* part of the picture just drawn, copied out: the style pictures in Look and the floor pictures down the side */
  function cropOf(floors) {
    const ratio = gl.getPixelRatio(), points = [];
    for (const F of floors) {
      F.group.updateMatrixWorld();
      for (const p of F.pts) { v3.set(...p).applyMatrix4(F.group.matrixWorld).project(cam); points.push([(v3.x + 1) / 2 * W, (1 - v3.y) / 2 * V]); }
    }
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]), x = Math.max(0, Math.min(...xs)), y = Math.max(0, Math.min(...ys));
    return [x * ratio, y * ratio, Math.max(1, Math.min(W, Math.max(...xs)) - x) * ratio, Math.max(1, Math.min(V, Math.max(...ys)) - y) * ratio];
  }
  function copyTo(target, [x, y, w, h]) {
    const ctx = target.getContext("2d"), k = Math.min(target.width / w, target.height / h);
    ctx.clearRect(0, 0, target.width, target.height);
    ctx.drawImage(canvas, x, y, w, h, (target.width - w * k) / 2, (target.height - h * k) / 2, w * k, h * k);
  }
  function takePictures() {   // straight after a draw, while the picture is still there to copy
    const shown = FL.filter((F) => F.c.d > .5);
    if (!shown.length) return;
    if (swatchesDue) {
      swatchesDue = false;
      const now = uni.uLook.value, faded = FL.map((F) => F.u.uFade.value), crop = cropOf(shown.slice(0, 1));
      for (const target of $("look-menu").querySelectorAll("canvas[data-swatch]")) {
        const number = LOOKS.findIndex(([key]) => key === target.dataset.swatch) + 1;
        uni.uLook.value = number;
        for (const F of FL) F.u.uFade.value = number === 3 ? 1 : .45;
        gl.render(scene, cam); copyTo(target, crop);
      }
      uni.uLook.value = now; FL.forEach((F, i) => F.u.uFade.value = faded[i]);
      gl.render(scene, cam);
    }
    if (picturesDue && !$("floors").hidden && shown.length === FL.length && !shut && !focus && floorShown == null) {
      picturesDue = false;
      const target = document.createElement("canvas");
      target.width = 240; target.height = 120;
      floorPics = [null, ...FL].map((F) => { copyTo(target, cropOf(F ? [F] : FL)); return target.toDataURL(); });
      floorRail();
    }
  }
  /* which floor the open house shows: the one picked on screen, else the card's own. Anything being shown to somebody brings back them all */
  function onlyFloor() {
    if (solid() && !narrow && floorShown != null && !alert && !replay && !pretend) return FL.find((F) => F.f === floorShown);
    const pick = app.houseFloor?.();
    return typeof pick === "number" ? FL.find((F) => F.f === pick) : typeof pick === "string" ? FL.find((F) => home.floors[F.f]?.name === pick) : null;
  }
  function floorRail() {
    const on = solid() && !narrow && !shut && !focus && !replay && !idling && FL.length > 1 && app.houseFloor?.() == null, rail = $("floors");
    rail.hidden = !on;
    if (!on) return;
    const button = (to, words, pic) => `<button type="button" data-floor-to="${to}" aria-pressed="${String(floorShown ?? "all") === String(to)}">${pic ? `<img alt="" src="${pic}">` : ""}${words}</button>`;
    const made = button("all", `<span>${FL.length === 2 ? "Both floors" : "All floors"}</span>`, floorPics[0]) + FL.map((F) => button(F.f, own(home.floors[F.f]?.name || F.f + 1), floorPics[F.f + 1])).join("")
      + (mains.some((room) => room.out) ? `<button type="button" class="gardens" data-gardens>${tool_icon("home")}<span>Gardens</span></button>` : "");
    if (rail._s !== made) { rail._s = made; rail.innerHTML = made; }
  }

  /* ---------- Where everything sits ---------- */
  let W = 0, V = 0, orb = {x:0, y:0, r:0}, orbNow = null, narrow = false, squat = false, spin = .62, turning = false, shutBox = [0, 0, 0, 0], skyTop = 0, skyKept = false;   // skyTop: as high as a cloud goes; skyKept: the shut house leaves room over it for them
  /* the biggest and best-centred way to get these points inside a box on the screen */
  function fit(points, a, b, [x0, y0, x1, y1], max = 1e9) {
    const D = V / 2 / Math.tan(Math.PI / 18), ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b);
    const q = points.map(([x, y, z]) => { const X = x * cb + z * sb, Z = z * cb - x * sb; return [X, y * ca - Z * sa, y * sa + Z * ca]; });
    let s = 40, x = 0, y = 0;
    for (let n = 0; n < 6; n++) {
      const u = q.map(([X, Y, Z]) => { const k = D / (D - Z * s); return [(x + X * s) * k, (y + Y * s) * k]; });
      const l = Math.min(...u.map((p) => p[0])), r = Math.max(...u.map((p) => p[0])), d = Math.min(...u.map((p) => p[1])), top = Math.max(...u.map((p) => p[1]));
      const f = n < 5 ? Math.min((x1 - x0) / (r - l), (y1 - y0) / (top - d), max / s) : 1;
      x = x * f + ((x0 + x1) / 2 - W / 2) - (l + r) / 2 * f;
      y = y * f + (V / 2 - (y0 + y1) / 2) - (d + top) / 2 * f;
      s *= f;
    }
    return {x, y, s};
  }
  /* Highest projected point of the entire closed model, including a higher part of a split-level layout. */
  function topOf(a, b, {y, s}) {
    const D = V / 2 / Math.tan(Math.PI / 18), ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b);
    return Math.min(...outline.map(([X, Y, Z]) => {
      const w = Z * cb - X * sb, k = D / (D - (Y * sa + w * ca) * s);
      return V / 2 - (y + (Y * ca - w * sa) * s) * k;
    }));
  }
  const NAME = 1.15, AHEAD = 2;   // metres left clear beside the open house for a garden's name
  const gardens = () => shut || Boolean(focus?.out);   // the open house is only its rooms: a garden shows once it is tapped, or on the shut house
  const place = (id, style) => { const node = $(id); if (node._at !== style) node.style.cssText = node._at = style; };
  /* a dashboard card for one room (house_room: its area or its name) stays in that room, for a tablet in a bedroom */
  const onlyRoom = () => {
    const want = String(app.houseRoom?.() || "").toLowerCase();
    return want ? mains.find((room) => !room.out && (String(room.area || "").toLowerCase() === want || room.name.toLowerCase() === want)) : null;
  };
  /* the weather and power lines top right can run to several: the side buttons start under them */
  function clearSky() {
    const tools = $("tools");
    if (tools.hidden || !stage.classList.contains("with-tools")) return;
    const sky = $("sky");
    const under = sky.offsetTop + sky.offsetHeight + 10;
    if (tools._weatherBottom !== under) {
      tools._weatherBottom = under;
      tools.style.setProperty("--weather-bottom", `${under}px`);
    }
  }
  function layout() {
    if (!W || !FL.length) return;
    const one = replay ? null : onlyRoom();
    if (one) { if (focus !== one) { focus = one; near = false; } shut = false; }
    stage.classList.toggle("one-room", Boolean(one));
    const bare = lens === "light" || idling, day = $("day").hidden ? 0 : 1;
    const foot = idling ? 90 : (narrow ? bare ? 178 : 268 : squat && (bare || watching()) ? 150 : 274) - (day ? 0 : 50), top = squat ? 92 : W > 1500 ? 140 : 118;
    stage.classList.toggle("no-day", !day);
    // the new look keeps the orb small, in the bottom corner, and gives the house the room
    const dock = solid() && !narrow, corner = () => { const r = clamp(Math.min(W, V) * .085, 40, 72); return {x:W - r * 1.13 - 22, y:V - (day ? 138 : 88) - r * 1.13, r}; };
    stage.classList.toggle("tale", Boolean(replay?.tale));
    const rail = dock && !focus && !replay && !idling, beside = rail ? 190 : 0;
    /* a phone has Dashboard and Close of its own: only Find, Look and Safety join them, in a slim column */
    const slim = solid() && narrow && !focus && !replay && !idling;
    stage.classList.toggle("with-tools", rail); stage.classList.toggle("slim-tools", slim); $("tools").hidden = !rail && !slim;
    clearSky();
    $("safety").hidden = !safetyTool();
    const foldWords = `<span>${shut ? "Open" : "Close"}</span>`;
    if ($("foldt")._w !== foldWords) { $("foldt")._w = foldWords; $("foldt").innerHTML = tool_icon("home") + foldWords; }
    if (replay?.tale) layTale();
    else if (focus && near) {   // stood inside it: the room fills the screen, and a finger turns it
      const box = [narrow ? 14 : 30, narrow ? 130 : top - 10, W - (narrow ? 14 : 30), V - (narrow ? 150 : squat ? 90 : 140)], tall = [0, 1.15];
      const g = fit(parts(focus).flatMap(({r:[a, b, c, d]}) => tall.flatMap((y) => [[a, y, b], [c, y, b], [a, y, d], [c, y, d]])), .62, nearSpin, box);
      for (const G of FL) Object.assign(G.g, G === FL[focus.f] ? {...g, a:.62, b:nearSpin, d:1} : {d:0});
      orb = {x:W - (narrow ? 44 : 84), y:narrow ? V - 190 : V - 190, r:narrow ? 30 : 46};
      uni.uM.value = g.s;
      place("out-of", `left:50%;top:${narrow ? 84 : 26}px`);
    } else if (focus) {
      const all = parts(focus).map((p) => p.r), F = FL[focus.f], side = (i) => all.map((r) => r[i]), a = Math.min(...side(0)), b = Math.min(...side(1)), c = Math.max(...side(2)), d = Math.max(...side(3));
      const wide = narrow ? W - 40 : Math.min(W * .42, 760), tall = narrow ? V * .3 : V * (squat ? .42 : .52), tilt = .86, yaw = narrow ? 0 : .16;
      const s = Math.min(wide / 3.4, wide / (c - a + .6), tall / ((d - b) * Math.sin(tilt) + 1.1)), px = narrow ? W / 2 : W * .31, py = narrow ? V * .33 : V * (squat ? .4 : .47);
      const cx = (a + c) / 2, cz = (b + d) / 2, X = cx * Math.cos(yaw) + cz * Math.sin(yaw), Z = -cx * Math.sin(yaw) + cz * Math.cos(yaw);
      for (const G of FL) Object.assign(G.g, G === F ? {x:px - W / 2 - X * s, y:V / 2 - py + Z * Math.sin(tilt) * s, s, a:tilt, b:yaw, d:1} : {d:0});
      orb = narrow ? {x:W - 62, y:V * .52 + 46, r:44} : dock ? corner() : {x:W * .885, y:V * .25, r:Math.min(V * .1, 105)};
      uni.uM.value = s;
    } else if (shut) {
      const sheet = why && !narrow ? Math.min(V * .52, 460) + 6 : 0, low = Math.min(V - sheet, idling ? V - foot : V - (bare && !narrow ? 158 - (day ? 0 : 50) : foot) - 30), tilt = narrow ? .5 : .44;
      if (narrow) { const r = Math.min(V * .066, 62); orb = {x:W / 2, y:152 + r, r}; }
      else if (dock) orb = corner();
      else { const r = Math.min((low - top) * .4, W * .135); orb = {x:Math.max(W * .2, r * 1.15 + 18), y:(top + low) / 2, r}; }
      shutBox = narrow ? [14, orb.y + orb.r + 18, W - 14, low] : dock ? [26, top, Math.min(orb.x - orb.r * 1.13 - 10, W - beside), low] : [orb.x + orb.r * 1.13 + 24, top, W - 26, low];
      skyKept = Boolean(bodies); skyTop = narrow ? shutBox[1] : top - (squat ? 24 : 40);
      if (skyKept) shutBox[1] = skyTop + Math.min(narrow ? 60 : squat ? 56 : 96, Math.max(0, (low - skyTop) * .35));   // room for a cloud above the ridge
      const g = fit(outline, tilt, spin, shutBox);
      for (const F of FL) { const up = F.f * STOREY * g.s; Object.assign(F.g, {x:g.x, y:g.y + up * Math.cos(tilt), z:up * Math.sin(tilt), s:g.s, a:tilt, b:spin, d:1}); }
      uni.uM.value = g.s;
      roofTop = topOf(tilt, spin, g);
      place("hint", `left:${(shutBox[0] + shutBox[2]) / 2}px;top:${low + 4}px`);
    } else {
      /* the floors go in columns either side of the orb, or one above the other on a phone; the higher floor is always on top */
      const gap = 14;
      // A dedicated house-only Lovelace card can show one named floor; the new look can pick one on screen.
      const floor = onlyFloor();
      const floors = floor ? [floor] : FL;
      const tall = (F) => { const zs = F.pts.map((p) => p[2]); return (Math.max(...zs) - Math.min(...zs)) * .8 + 1.1; };
      const stack = (floors, [x0, y0, x1, y1]) => {
        const all = floors.reduce((n, F) => n + tall(F), 0), room = y1 - y0 - gap * (floors.length - 1);
        let y = y0;
        return floors.slice().sort((a, b) => b.f - a.f).map((F) => { const h = room * tall(F) / all, row = [F, [x0, y, x1, y + h]]; y += h + gap; return row; });
      };
      let columns, tilt, side;
      if (dock) {
        orb = corner();
        const rail = FL.length > 1 && app.houseFloor?.() == null ? 176 : 16, half = Math.floor(floors.length / 2), left = floors.slice(0, half), right = floors.slice(half);
        tilt = .9; side = (F) => left.length ? left.includes(F) ? .075 : -.075 : 0;
        const inBox = ([x1, y1]) => {
          const mid = (rail + x1) / 2;
          return left.length ? [[left, [rail, top, mid - 10, y1]], [right, [mid + 10, top, x1, y1]]] : [[floors, [rail, top, x1, y1]]];
        };
        // beside the orb, or above it: whichever draws the floors bigger
        const size = (plan) => Math.min(...plan.flatMap(([some, area]) => stack(some, area)).map(([F, box]) => fit(F.pts, tilt, side(F), box).s));
        const plans = [inBox([Math.min(orb.x - orb.r * 1.13 - 10, W - beside - 16), V - foot]), inBox([W - beside - 16, Math.min(V - foot, orb.y - orb.r * 1.13 - 8)])];
        columns = size(plans[0]) >= size(plans[1]) ? plans[0] : plans[1];
      } else if (narrow) {
        const r = Math.min(V * .066, 62);
        orb = {x:W / 2, y:152 + r, r};
        columns = [[floors, [13, orb.y + r + 22, W - 13, V - foot]]];
        tilt = .92; side = () => 0;
      } else {
        const h = V - foot - top, r = Math.min(h * .46, W * .135), ring = r * 1.13, half = Math.floor(floors.length / 2), left = floors.slice(0, half), right = floors.slice(half);
        orb = left.length ? {x:W / 2, y:top + h * .5, r} : {x:Math.max(W * .2, ring + 18), y:top + h * .5, r};
        columns = left.length ? [[left, [16, top, W / 2 - ring - 18, V - foot]], [right, [W / 2 + ring + 18, top, W - 16, V - foot]]] : [[floors, [orb.x + ring + 30, top, W - 26, V - foot]]];
        tilt = .9; side = (F) => left.length ? left.includes(F) ? .075 : -.075 : 0;
      }
      for (const F of FL) if (!floors.includes(F)) F.g.d = 0;
      const boxes = columns.flatMap(([floors, area]) => stack(floors, area)), s = Math.min(...boxes.map(([F, box]) => fit(F.pts, tilt, side(F), box).s));
      for (const [F, box] of boxes) Object.assign(F.g, fit(F.pts, tilt, side(F), box, s), {a:tilt, b:side(F), d:1});
      uni.uM.value = s;
    }
    if (!shut) for (const F of FL) F.g.z = 0;
    const floorOf = replay?.tale ? shutBox[3] : focus ? narrow ? V * .52 : V - 140 + (day ? 0 : 50) : V - foot;   // where the pictures or the buttons begin: no camera's view goes past it
    uni.uLow.value.set(1 - 2 * floorOf / V, 80 / V);
    const D0 = V / 2 / Math.tan(Math.PI / 18);
    cam.aspect = W / V; cam.position.set(0, 0, D0); cam.near = D0 * .3; cam.far = D0 * 2.4;
    cam.updateProjectionMatrix(); cam.updateMatrixWorld();
    place("talk", `left:${orb.x - orb.r}px;top:${orb.y - orb.r}px;width:${orb.r * 2}px;height:${orb.r * 2}px`);
    place("flipn", `top:${orb.y - 22}px`); place("fold", `top:${orb.y - 22}px`);
    $("out-of").hidden = !near; stage.classList.toggle("inside", near); stage.classList.toggle("shut", shut); stage.classList.toggle("idle", idling);
    $("flipn").hidden = !narrow || !!focus; $("fold").hidden = !narrow || !!focus || shut; $("hint").hidden = !shut || Boolean(replay) || idling || Boolean(alert);
    place("state", `top:${orb.y + orb.r + (narrow ? 4 : 30)}px;left:${orb.x}px`);
    $("film").hidden = !playingFilm || Boolean(why);   // "Why?" shows the clip itself
    $("state").hidden = !!focus || Boolean(replay?.tale) || narrow || orb.y + orb.r + 58 > V - (shut ? 158 : 262);
    place("now", dock && !replay?.tale && !focus ? `left:50%;top:${V - (day ? 184 : 134)}px` : `left:${orb.x}px;top:${orb.y + orb.r + (narrow ? -20 : 14)}px`);
    floorRail();
    if (!rail && !$("look-menu").hidden) lookMenu(false);
    if (!rail && !$("find-menu").hidden) findMenu(false);
    const drop = day ? 0 : 50;
    place("shelf", narrow ? `bottom:${176 - drop}px;height:84px` : `bottom:${152 - drop}px;height:116px${dock && !replay?.tale ? `;right:${Math.round(W - orb.x + orb.r * 1.13 + 6)}px` : ""}`);   // it stops short of the orb

    place("open", narrow ? `left:16px;right:16px;top:${V * .52}px;bottom:${180 - drop}px;overflow:auto`
      : solid() ? `left:${W * .57}px;width:${Math.min(W * .36, 600)}px;top:124px;max-height:${Math.max(240, (orb.y - orb.r * 1.13) - 132)}px;overflow:hidden auto`   // the room's panel, down the right over the orb
      : `left:${W * .57}px;width:${Math.min(W * .36, 600)}px;top:${V * .36}px;max-height:${V * .64 - 146}px;overflow:hidden auto`);
    drawSky();
    wake();
  }
  /* while a story is told: the house in the middle, the words along the bottom beside the orb, and the clip on a screen of its own */
  function layTale() {
    const filmed = Boolean(playingFilm), words = narrow ? 252 : squat ? 164 : 226, edge = narrow ? 14 : 30, top = narrow ? 118 : squat ? 80 : 112, low = V - words - 14, gap = 24;
    const wide = Math.min(narrow ? W - edge * 2 : W * .4, (narrow ? Math.min(V * .27, 260) : low - top) * 16 / 9), high = wide * 9 / 16;
    place("film", narrow ? `left:${(W - wide) / 2}px;top:${top}px;width:${wide}px;height:${high}px` : `left:${edge}px;top:${top + (low - top - high) / 2}px;width:${wide}px;height:${high}px`);
    place("tale", `left:${narrow ? edge : 178}px;right:${edge}px;height:${words - 14}px;bottom:14px`);
    orb = narrow ? {x:edge + 26, y:V - words + 26, r:26} : {x:94, y:V - words / 2 - (squat ? 0 : 16), r:squat ? 40 : 60};
    const box = shutBox = narrow ? [edge, top + (filmed ? high + 14 : 0), W - edge, low] : [filmed ? edge + wide + gap : edge, top, W - edge, low];
    skyTop = box[1];
    if (shut && bodies) box[1] += Math.min(narrow ? 60 : squat ? 54 : 88, Math.max(0, (low - skyTop) * .35));
    if (shut) {
      const tilt = narrow ? .5 : .44, g = fit(outline, tilt, spin, box);
      for (const F of FL) { const up = F.f * STOREY * g.s; Object.assign(F.g, {x:g.x, y:g.y + up * Math.cos(tilt), z:up * Math.sin(tilt), s:g.s, a:tilt, b:spin, d:1}); }
      uni.uM.value = g.s;
      roofTop = topOf(tilt, spin, g);
    } else {   // the floors side by side where there is the width for it, else one above the other
      const n = FL.length, across = (box[2] - box[0]) / (box[3] - box[1]) > 1.6, one = across ? (box[2] - box[0] - gap * (n - 1)) / n : (box[3] - box[1] - gap * (n - 1)) / n;
      const boxes = FL.map((F, i) => across ? [box[0] + i * (one + gap), box[1], box[0] + i * (one + gap) + one, box[3]] : [box[0], box[1] + (n - 1 - i) * (one + gap), box[2], box[1] + (n - 1 - i) * (one + gap) + one]);
      const s = Math.min(...FL.map((F, i) => fit(F.pts, .9, 0, boxes[i]).s));
      FL.forEach((F, i) => Object.assign(F.g, fit(F.pts, .9, 0, boxes[i], s), {a:.9, b:0, d:1}));
      uni.uM.value = s;
    }
  }
  function size() {
    W = stage.clientWidth; V = stage.clientHeight;
    if (!W || !V) return;
    if (writingAt && V < writingAt) writingAt = V;
    else if (writingAt && V > writingAt + 120) { writingAt = 0; roomBox()?.blur(); }   // the keyboard was put away
    narrow = W < 761; squat = !narrow && V < 520;
    gl.setPixelRatio(density());
    gl.setSize(W, V, false);
    uni.uRes.value.set(W, V);
    for (const node of tags.values()) node._w = undefined;
    layout();
    if (home) paint();
  }

  /* the clip's screen is thrown by its own camera: two faint edges of light from the one to the other */
  function beamFilm() {
    const F = FL.find((one) => one.sight.views.some((view) => view.camera.id === shown?.camera)), view = F?.sight.views.find((one) => one.camera.id === shown.camera), box = $("film");
    if (!view) return;
    F.group.updateMatrixWorld();
    v3.set(view.x, eyeHeight(view.camera), view.z).applyMatrix4(F.group.matrixWorld);
    const from = [v3.x, v3.y, 0], {offsetLeft:x, offsetTop:y, offsetWidth:w, offsetHeight:h} = box, ends = narrow ? [[x, y + h], [x + w, y + h]] : [[x + w, y], [x + w, y + h]];
    for (const [px, py] of ends) beam.seg(from, world({x:px, y:py}), CY, .3 + .08 * Math.sin(clock * 5), 1.8);
    beam.seg(from, world({x:(ends[0][0] + ends[1][0]) / 2, y:(ends[0][1] + ends[1][1]) / 2}), CY, .12, 14);
  }

  /* ---------- Names, things and warnings pinned to the model ---------- */
  const tags = new Map(), v3 = new T.Vector3();
  function tag(id, html, cls, floor, point, label, data) {
    let node = tags.get(id);
    if (!node) {
      node = document.createElement("button");
      node.type = "button";
      node.style.opacity = node._o = 0;   // placeTags brings it in once it knows where it goes
      $("tags").append(node);
      tags.set(id, node);
    }
    const what = JSON.stringify(data);
    if (node._d !== what) { node._d = what; for (const key of Object.keys(node.dataset)) delete node.dataset[key]; Object.assign(node.dataset, data); }
    if (node._h !== html) { node.innerHTML = node._h = html; node._w = undefined; }
    if (node._c !== cls) { node.className = "tag " + (node._c = cls); node._w = undefined; }
    if (node._l !== label) { node.setAttribute("aria-label", node._l = label); node.title = label; }
    Object.assign(node, {_f:floor, _p:point, _on:true});
    return node;
  }
  const spot = (row) => { const [a, b, c, d] = roomOf(row.room).r; return [a + (c - a) * row.p[0], (row.lift || 0) + (row.y ? Math.min(row.y, 1.2) : .95), b + (d - b) * row.p[1]]; };
  const pictured = (row) => row.y ? picture("bulb") : /^mdi:(?!help)[a-z0-9-]+$/.test(row.icon || "") ? `<ha-icon icon="${row.icon}"></ha-icon>` : picture(pictureOf(row));
  // on the model itself: everything in a room with a few things, only what is on in a crowded one or on a small screen
  function pinned() {
    const rows = [];
    for (const room of mains) {
      if (room.out) continue;
      const lamps = lampsIn(room), all = [...thingsIn(room), ...(lamps.length > 1 ? lamps : [])], busy = Math.min(5, works.filter((work) => work.room === room.id && !work.twice && isOn(work)).length), crowded = narrow || squat || all.length + busy > 6;
      rows.push(...all.filter((row) => !crowded || stateOf(row.id) === "on").slice(0, 8 - busy));
    }
    return rows;
  }
  const kindPicture = (work) => picture({desk:"tv", radiator:"heat", bunk:"bed", pond:"water", heater:"heat", diffuser:"mist", floorlamp:"lamp", tablelamp:"lamp", gardenlight:"lamp", cinema:"tv", stove:"fireplace", dehumidifier:"drop", leak:"drop", smoke:"alarm", hoover:"purifier"}[work.kind] || work.kind);
  function overPiece(work) {
    const piece = pieces.get(work.piece), [a, b, c, d] = piece.r;
    return [(a + c) / 2, (piece.y || 0) + ({tv:1.1, desk:1, washer:1, cooker:1, floorlamp:1.3, fan:1.2, kettle:.3, coffee:.4, microwave:.35, toaster:.3, purifier:.6, diffuser:.3, speaker:.3, wallspeaker:1.15, walltablet:1.2, tablelamp:.4, vacuum:.25, tree:1.3, oven:1.45, hood:1.5, mixer:.45, fireplace:1.1, stove:1.15, boiler:1.4, aircon:1.25, cinema:1.5, panel:1.1, rack:1.35, battery:1.15, smoke:1.05, leak:.15, console:.25, gardenlight:.75, mower:.4, solar:1, car:1.4, motorbike:1, bicycle:1}[work.kind] || .7), (b + d) / 2];
  }
  function drawTags() {
    for (const node of tags.values()) node._on = false;
    const open = openNow(), px = uni.uM.value, things = !shut && !focus && lens === "light" ? pinned() : [];
    const doorAt = (contact) => FL[whole(contact.room)?.f]?.openings.find((opening) => opening.sensor === contact.id || contact.cover && opening.cover === contact.id);
    /* beside the open house, in the place of each garden: its name, to tap */
    const beside = (room, x, by) => { const h = FL[room.f].house; return [clamp(x, h[0] + .8, h[2] - .8), 0, inFront(home, room) ? h[1] - by : h[3] + by]; };
    if (!shut && !focus) for (const room of mains) {
      if (room.out) {
        const same = mains.filter((q) => q.out && q.f === room.f && inFront(home, q) === inFront(home, room)), h = FL[room.f].house;
        const x = same.length > 1 ? h[0] + (h[2] - h[0]) * (same.indexOf(room) + .5) / same.length : (h[0] + h[2]) / 2;
        const watched = app.cameraViews() ? home.cameras.filter((camera) => whole(camera.room) === room) : [], person = watched.some((camera) => seen(camera.id));
        tag("y-" + room.id, (watched.length ? picture("camera") : "") + own(room.name), "yard" + (person ? " on" : ""), room.f, beside(room, x, inFront(home, room) ? AHEAD - .4 : .75), room.name, {look:room.id});
        continue;
      }
      const [a, b, c, d] = room.r, big = Math.max(...parts(room).map((q) => (q.r[2] - q.r[0]) * (q.r[3] - q.r[1])));
      if ((narrow || squat) && big < (squat ? 7 : 3)) continue;
      const v = degrees(room), age = moved(room);
      let info = "";
      if (lens === "warmth" || lens === "light" && solid() && chosen.labels === "temperature") info = v == null ? "" : `<i data-no-i18n>${number(v)}°</i>`;
      else if (lens === "humidity") { const wet = dampness(room); info = wet == null ? "" : `<i data-no-i18n>${number(wet, 0)}%</i>`; }
      else if (lens === "power") info = (usage?.rooms.get(room.id) ?? 0) >= .5 ? `<i data-no-i18n>${amount(usage.rooms.get(room.id))}</i>` : "";
      else if (narrow) info = "";
      else if (lens === "light" && live()) {
        const on = roomStatusLamps(room).filter(lit), top = on.length ? Math.max(...on.map((lamp) => lampNow(lamp).v)) : 0;
        info = top && top < .995 ? `<i data-no-i18n>${Math.round(top * 100)}%</i>` : "";
      } else if (lens === "watch" && age != null && age < 60) info = age < 1.5 ? "<i>Moving</i>" : `<i>${span(age)} ago</i>`;
      const centre=room.angle_pair?middleOfOutline(cornersOf(room)):[(a+c)/2,(b+d)/2];
      const wide = (c - a) * px, deep = (d - b) * px * .78, flat = info && deep < 52 ? " flat" : "";
      if (flat && wide < 150) info = "";   // a shallow, narrow room has room for its name only
      const node = tag("r-" + room.id, `${narrow && info ? "" : `<b data-no-i18n>${esc(room.name)}</b>`}${info}`, "room" + flat, room.f, [centre[0], 0, centre[1]],
        room.name, {look:room.id});
      node._room = [-wide / 2, -deep / 2, wide / 2, deep / 2];
      const most = Math.max(54, wide * .98) + "px";
      if (node.style.maxWidth !== most) node.style.maxWidth = most;
    }
    for (const row of things) {
      const on = stateOf(row.id) === "on", node = tag("d-" + row.id + (row.again ? "@" + row.room : ""), pictured(row), "thing" + (on ? " on" : "") + (waiting.has(row.id) ? " wait" : ""), roomOf(row.room).f, spot(row), row.name, !forGuests() && (row.id.startsWith("fan.") || list(home.steady).includes(row.id)) ? {equipment:row.id} : {flip:row.id});
      node.setAttribute("aria-pressed", knownState(row) ? on : "mixed");
      const [a, b, c, d] = roomOf(row.room).r, [x, , z] = node._p;
      node._room = [Math.min(0, (a + .35 - x) * px), Math.min(0, (b + .5 - z) * px * .78), Math.max(0, (c - .35 - x) * px), Math.max(0, (d - .2 - z) * px * .78)];
    }
    const many = new Map(), shown = new Map();
    if (!focus) for (const work of works) many.set(work.room, (many.get(work.room) || 0) + 1);
    if (!shut && (!focus && (lens === "light" || pretend || tool === "technical") || near)) for (const work of works) {
      const room = roomOf(work.room), on = isOn(work), technical = tool === "technical";
      if (technical && !TECHNICAL.has(work.kind)) continue;
      if (work.twice || !room || near && room !== focus || !near && (room.out || !technical && (narrow || squat || many.get(work.room) > 5) && !on || (shown.get(work.room) || 0) > 5)) continue;
      if (!near) shown.set(work.room, (shown.get(work.room) || 0) + 1);
      const node = tag("w-" + work.piece, kindPicture(work), "thing" + (on ? " on" : "") + (waiting.has(work.id) ? " wait" : ""), work.f, overPiece(work), work.name, technical || !forGuests() && !near && (TECHNICAL.has(work.kind) || work.id.startsWith("switch.") || work.id.startsWith("fan.")) ? {equipment:work.id} : {press:work.piece});
      node.setAttribute("aria-pressed", on);
      node._room = [-40, -24, 40, 24];
    }
    /* blinds, curtains and garage doors, over the window they are at: a tap opens what moves them */
    if (!shut && (!focus && (lens === "light" || pretend) && !narrow && !squat || near)) for (const opening of withCover()) {
      const F = FL[(roomOf(opening.room) || {}).f], o = F?.openings.find((one) => one.id === opening.id), room = o && whole(opening.room), open = blindNow(opening.cover).open;
      if (!o || !room || room.out || near && room !== focus) continue;
      const node = tag("b-" + opening.id, blindPicture(opening), "thing" + (open != null && open < .99 ? " on" : "") + (waiting.has(opening.cover) ? " wait" : ""), F.f, o.ns ? [o.m, .95, o.k - o.out[1] * .3] : [o.k - o.out[0] * .3, .95, o.m], opening.name, {card:opening.cover});
      node._room = [-40, -24, 40, 24];
    }
    if (near) for (const row of [...lampsIn(focus), ...thingsIn(focus)]) {
      const on = stateOf(row.id) === "on", node = tag("d-" + row.id + (row.again ? "@" + row.room : ""), pictured(row), "thing" + (on ? " on" : "") + (waiting.has(row.id) ? " wait" : ""), focus.f, spot(row), row.name, {flip:row.id});
      node.setAttribute("aria-pressed", on);
      node._room = [-60, -40, 60, 40];
    }
    /* music, in the room it is playing in: tap to pause, slide it to another room */
    if (!shut && !focus && (lens === "light" || lens === "more" && !tool)) for (const [id, row] of playing) {
      const room = roomOf(id), [a, b, c, d] = room.r;
      if (room.out || works.some((work) => SPEAKERS.includes(work.kind) && work.room === id && isOn(work) && lens === "light")) continue;
      tag("m-" + id, picture("music"), "thing music on", room.f, [a + (c - a) * .82, .8, b + (d - b) * .2], row.title || row.name, {sound:row.id})._room = [-(c - a) * px * .5, -20, 20, (d - b) * px * .4];
    }
    if (!shut && !focus && (lens === "light" || lens === "more" && !tool)) for (const room of mains) {
      const notes = notesIn(room), [a, b, c, d] = room.r;
      if (notes.length && !room.out) tag("n-" + room.id, picture("pin") + (notes.length > 1 ? `<em data-no-i18n>${notes.length}</em>` : ""), "thing note", room.f, [a + (c - a) * .2, .6, b + (d - b) * .82], notes[0].text, {look:room.id})._room = [-10, -(d - b) * px * .3, (c - a) * px * .4, 10];
    }
    if (!shut && !focus && lens === "more") rows.forEach((row, i) => {
      const at = !(roomOf(row.room)?.out) && pointOf(row);
      if (!at || row.kind === "open") return;
      tag("x-" + row.key, rowPicture(row), "mark" + (["hot", "battery", "offline", "stuck", "smoke", "water"].includes(row.kind) ? " heed" : "") + (waiting.has(row.id) ? " wait" : ""), at[0], at[1], row.name, {row:i})._room = [-50, -30, 50, 30];
    });
    if (crowd.last && FL[crowd.last.f] && showsAt(FL[crowd.last.f], crowd.last.p)) {
      const {f, p:[x, z], camera} = crowd.last;
      tag("last", line("Last seen here"), "warn last", f, [x, FL[f].ground.at(x, z) + .9, z], "Last seen here", {camera});
    }
    for (const [F, view] of eyes()) {
      const {camera, x, z} = view, person = seen(camera.id);
      tag("c-" + camera.id, picture("camera"), "eye" + (person ? " on" : ""), F.f, [x, eyeHeight(camera), z], app.name(camera.id), {camera:camera.id})._room = [0, 0, 0, 0];
    }
    if (!shut && !focus && lens === "mind") {
      const nth = new Map(), all = remembered();
      all.forEach((item, i) => {
        const room = item.room, k = nth.get(room) || 0, n = all.filter((q) => q.room === room).length, [a, b, c, d] = room.r;
        nth.set(room, k + 1);
        tag("s-" + item.id, "", "star", room.f, [a + (c - a) * ((k + 1) / (n + 1)), 1.7 + (k % 2) * .7, b + (d - b) * (.28 + .2 * (k % 3))], "Memory", {star:i}).setAttribute("aria-pressed", star === i);
      });
    }
    if (lens !== "mind") for (const contact of open) {
      const room = whole(contact.room);
      if (!room || focus && focus !== room) continue;
      const q = doorAt(contact);
      /* clear of what it names, so the open door, window or gate can be seen: over it on the shut house, inside the fence for a gate */
      const point = room.out && !gardens() ? beside(room, q ? q.ns ? q.m : q.k : (room.r[0] + room.r[2]) / 2, inFront(home, room) ? AHEAD - .4 : .75) : q?.low ? (q.ns ? [q.m, .3 + q.lift, q.k - q.out[1] * 1.2] : [q.k - q.out[0] * 1.2, .3 + q.lift, q.m]) : q ? shut ? q.ns ? [q.m, 2.6, q.k + q.out[1] * .3] : [q.k + q.out[0] * .3, 2.6, q.m]
        : q.ns ? [q.m, .1, q.k + q.out[1] * (q.door ? .75 : 1)] : [q.k + q.out[0] * (q.door ? .5 : 1), q.door ? 1.3 : .4, q.m]
        : [(room.r[0] + room.r[2]) / 2, .6, room.r[3]];
      tag("o-" + contact.id, `${leaks.some((row) => row.id === contact.id) ? picture("heat") : sky.rain > .02 && q && !q.door && !q.low ? picture("drop") : ""}${own(upper(contact.name))} <i>${(lens === "watch" || focus) && !replay ? span(contact.minutes) : "open"}</i>`, "warn", room.f, point, contact.name, {});
      const node = tags.get("o-" + contact.id), asks = canAsk() && live() && !contact.cover && (lens === "watch" || Boolean(focus));   // under Watch, and in its own room, a tap says what Sentient made of it
      node.toggleAttribute("data-fold", shut && !asks);
      for (const [key, value] of [["look", !shut && !asks && room.id], ["why", asks && contact.id], ["name", asks && upper(contact.name)]]) if (value) node.dataset[key] = value; else delete node.dataset[key];
    }
    for (const [id, node] of tags) if (!node._on) { node.remove(); tags.delete(id); }
  }
  /* cameras and warnings go exactly where they belong (a warning clear of a camera), then things, then names: each steps aside for what is already there, and one
     that fits nowhere in its room is left out (the room itself still answers a tap, and holds everything in it) */
  const RANK = {warn:0, yard:1, star:1, eye:-1, mark:2, thing:2, room:3}, rankOf = (node) => RANK[node._c.split(" ")[0]];
  const NUDGE = [0, .2, -.2, .4, -.4, .7, -.7, 1, -1], STEPS = NUDGE.flatMap((dy) => NUDGE.map((dx) => [dx, dy])).sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
  function placeTags() {
    const used = [], shown = !shut && cut <= .4;
    for (const F of FL) F.group.updateMatrixWorld();
    for (const node of [...tags.values()].sort((a, b) => rankOf(a) - rankOf(b))) {
      const F = FL[node._f], rank = rankOf(node);
      if (F.c.d < .01) { node.style.opacity = node._o = 0; node.style.pointerEvents = "none"; continue; }
      v3.set(...node._p).applyMatrix4(F.group.matrixWorld).project(cam);
      let x = (v3.x + 1) / 2 * W, y = (1 - v3.y) / 2 * V, fits = true;
      if (node._w === undefined) { node._w = node.offsetWidth; node._t = node.offsetHeight; node._step = 0; }
      const round = (rank < 0 || rank === 1 || rank === 2) && !node._c.startsWith("yard"), w = round ? 30 : node._w, h = round ? 30 : node._t - (rank ? 6 : 0);
      const free = (px, py) => used.every((u) => Math.abs(u[0] - px) >= (u[2] + w) / 2 || Math.abs(u[1] - py) >= (u[3] + h) / 2);
      if (!rank) {
        x = clamp(x, w / 2 + 8, W - w / 2 - 8);
        for (let i = 0; i < 4; i++) for (const u of used) if (Math.abs(u[0] - x) < (u[2] + w) / 2 + 6 && Math.abs(u[1] - y) < (u[3] + h) / 2 + 2) y = u[1] - (u[3] + h) / 2 - 4;
      } else if (node._c.startsWith("yard")) {   // a garden's name goes beside an open gate's
        const inWay = used.filter((u) => Math.abs(u[0] - x) < (u[2] + w) / 2 + 6 && Math.abs(u[1] - y) < (u[3] + h) / 2);
        const at = inWay.length && inWay.flatMap((u) => { const side = (u[2] + w) / 2 + 8, over = (u[3] + h) / 2 + 4; return [[u[0] + side, y], [u[0] - side, y], [x, y > F.c.y * -1 + V / 2 ? u[1] + over : u[1] - over]]; })
          .concat([[w / 2 + 8, y], [W - w / 2 - 8, y]])
          .find(([px, py]) => px > w / 2 + 4 && px < W - w / 2 - 4 && !(Math.abs(px - orb.x) < orb.r + w / 2 && Math.abs(py - orb.y) < orb.r) && free(px, py));   // never off the edge of a phone, nor over the orb
        if (at) [x, y] = at;
      } else if (rank > 1 && shown) {
        // how far it may move and still be in its own room
        const [left, up, right, down] = node._room, go = ([dx, dy]) => rank === 2 ? [x + clamp(dx * 200, left, right), y + clamp(dy * 60, up, down)]
          : [x + dx * Math.max(0, right - w / 2 - 4), y + dy * Math.max(0, down - h / 2)];
        const at = [node._step, ...STEPS.keys()].find((i) => free(...go(STEPS[i])));
        fits = at !== undefined;
        node._step = at ?? 0;
        [x, y] = go(STEPS[node._step]);
      }
      if (fits) used.push([x, y, w, h]);
      node.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px) translate(-50%,-50%)`;
      const eye = shut && node._c.startsWith("eye") && !behind(node, F);   // on the closed house, a camera round the far side is hidden
      let o = !rank && shut || eye ? 1 : !shown || !fits ? 0 : Math.max(0, (F.c.d - .3) / .7);
      if (idling && rank) o = 0;
      if (node._o !== o) { node.style.opacity = node._o = o; node.style.pointerEvents = o ? "" : "none"; }
    }
  }

  /* the cameras to show, on the floors they are on: only the open room's own when one is open. What each one covers is drawn under Watch. */
  const eyes = () => lens === "mind" || !app.cameraViews() ? [] : FL.flatMap((F) => F.sight.views.filter(({camera}) => focus ? whole(camera.room) === focus : shut || !roomOf(camera.room).out).map((view) => [F, view]));
  const watching = () => lens === "watch" && app.cameraViews() && home.cameras.length > 0;   // on a phone held sideways the model is worth more than a row of stills
  const eyeHeight = (camera) => (shut ? camera.h : Math.min(camera.h, 1.2)) + (camera.lift || 0);
  const ray2 = new T.Ray(), wallBox = new T.Box3(), turned = new T.Matrix4();
  function behind(node, F) {
    turned.copy(F.group.matrixWorld).invert();
    ray2.origin.set(...node._p); ray2.direction.copy(cam.position).applyMatrix4(turned).sub(ray2.origin).normalize();
    ray2.origin.addScaledVector(ray2.direction, .15);
    const y = -F.f * STOREY, top = y + (FL.length - 1) * STOREY + WALL_HEIGHT;
    return FL.some((G) => G.inside.some(({r:[a, b, c, d]}) => {
      wallBox.min.set(a + .1, y, b + .1); wallBox.max.set(c - .1, G.f ? top : y + WALL_HEIGHT, d - .1);
      return ray2.intersectBox(wallBox, v3) !== null;
    }));
  }

  /* ---------- One picture of the house ---------- */
  let clock = 0, dirty = 2, hot = null;
  const wake = () => { dirty = 2; };
  const world = (p) => [p.x - W / 2, V / 2 - p.y, 0];
  let passed = 0;   // seconds since the last picture
  function frame(dt) {
    clock += dt; passed = dt;
    if (replay) roll(dt);
    lookAtPeople();
    if (dayAt !== null) {
      dayAt = Math.min(1, dayAt + dt / 60);
      const now = Math.round(dayAt * NOW);
      if (now !== t) { t = now; stale = 1; }
      if (dayAt >= 1) { dayAt = null; t = NOW; stale = 1; }
      wake();
    }
    if (idling && !calm.matches && !turning && !pointing) { spin += dt * .045; layout(); }
    uni.uT.value = calm.matches ? 0 : clock;
    const k = calm.matches ? 1 : 1 - Math.exp(-dt * 5.2), quick = calm.matches ? 1 : 1 - Math.exp(-dt * 11);
    let move = false;
    /* opening: the slice runs down from the ridge first, then the floors part. Shutting: the floors meet, then it runs back up. */
    const met = FL.every((F) => Math.hypot(F.c.x - F.g.x, F.c.y - F.g.y) < F.g.s * .3), goal = shut ? met || calm.matches ? TOP : cut : 0;
    if (cut !== goal) { cut = calm.matches ? goal : goal > cut ? Math.min(goal, cut + dt * 9) : Math.max(goal, cut - dt * 9); move = true; }
    const held = !shut && cut > STOREY * (FL.length - 1) + .4 && FL.length > 1;
    const yards = gardens() ? 1 : 0;
    uni.uOut.value = Math.abs(uni.uOut.value - yards) < .01 ? yards : (move = true, mix(uni.uOut.value, yards, quick));
    for (const F of FL) {
      if (held) move = true;
      else for (const q of ["x", "y", "z", "s", "a", "b", "d"]) {
        const g = F.g[q] ?? 0, n = mix(F.c[q], g, turning ? 1 : k);
        if (Math.abs(n - g) > (q < "x" ? .002 : .15)) move = true;
        F.c[q] = n;
      }
      F.group.position.set(F.c.x, F.c.y, F.c.z); F.group.scale.setScalar(F.c.s); F.group.rotation.set(F.c.a, F.c.b, 0);
      F.u.uDim.value = F.c.d; F.group.visible = F.c.d > .01; F.group.renderOrder = F.f;
      const S = F.shell, slice = cut - F.f * STOREY;
      S.u.uCut.value = slice; S.mesh.visible = S.lines.visible = slice > .02;
      // Interior cutaway and upper floor plate outlines are only for the
      // opened model; their widened, depth-biased strokes can show through
      // the closed shell, especially at a small scale or an oblique angle.
      F.u.uShell.value = S.mesh.visible ? 1 : 0;
      S.u.uLine.value = clamp(slice / (F.f === FL.length - 1 ? WALL_HEIGHT + RIDGE : WALL_HEIGHT), 0, 1) ** 2;
      F.u.uAmb.value = mix(F.u.uAmb.value, lens === "light" ? 1 : .7, k);
      const bright = sunDir?.done || F.u.uSun.value.x ? sunNow.strong * (lens === "light" || focus ? 1 : .35) : 0, sun = sunColour(Math.max(0, sunNow.up));
      [F.u.uSun.value, S.u.uSun.value].forEach((v, i) => {
        const to = sun.map((c) => c * bright * (i ? 1.6 : .62));
        if (Math.abs(v.x - to[0]) > .004) move = true;
        v.set(mix(v.x, to[0], quick), mix(v.y, to[1], quick), mix(v.z, to[2], quick));
      });
      if (sunDir) S.u.uWay.value.set(...sunDir.way);
    }
    orbNow ??= {...orb};
    for (const q of ["x", "y", "r"]) { const n = mix(orbNow[q], orb[q], k); if (Math.abs(n - orb[q]) > .2) move = true; orbNow[q] = n; }
    placeOrb();
    uni.uRain.value = mix(uni.uRain.value, raining() ? 1 : 0, quick);
    const open = openNow(), strength = lens === "light" || focus || pretend || dayAt !== null || lens === "more" && !tool ? 1 : lens === "warmth" || lens === "humidity" ? .16 : .34;
    for (const F of FL) {
      F.glow.start();
      F.lamps.forEach((source, i) => {
        const ls = source.ids.map((id) => lampNow(home.lamps.find((lamp) => lamp.id === id)));
        const goalNow = ls.reduce((sum, l) => sum + l.v, 0) / ls.length, on = ls.filter((l) => l.on);
        let s = mix(F.levels[i], goalNow, quick);
        if (Math.abs(s - goalNow) > .004) move = true; else s = goalNow;
        F.levels[i] = s;
        const c = on.length ? [0, 1, 2].map((j) => on.reduce((sum, l) => sum + l.c[j], 0) / on.length) : source.last || kelvin(2700), b = s * strength;
        source.last = c;
        F.u.uL.value[i].set(c[0] * b, c[1] * b, c[2] * b);
        if (s > .01 && (gardens() || !roomOf(source.room).out)) F.glow.put(F.lampAt[i], c.map((x) => x * b * (.55 + .45 * s)), 2.6 * (.7 + .3 * source.pow));
      });
      if (lens === "light" || focus) for (const row of home.things) {
        if (roomOf(row.room).f !== F.f || roomOf(row.room).out && !gardens() || stateOf(row.id) !== "on" || works.some((work) => work.id === row.id)) continue;
        const p = spot(row);
        F.glow.put([p[0], .7 + (row.lift || 0), p[2]], ["wax", "heat", "bed"].includes(pictureOf(row)) ? [.5, .16, .03] : [0, .4, .42], 1.5);
      }
      F.live.start(); F.screen.start();
      for (const work of works) {
        if (work.f !== F.f) continue;
        const on = isOn(work) ? 1 : 0;
        work.k = Math.abs(work.k - on) < .02 ? on : (move = true, mix(work.k, on, quick * .5));
        if (!work.k || roomOf(work.room)?.out && !gardens()) continue;
        const shine = perform(pieces.get(work.piece), {lines:F.live, screen:F.screen}, work.k * (lens === "light" || focus ? 1 : .6), calm.matches ? 1.3 : clock);
        if (shine && (lens === "light" || focus || pretend) && cut <= .4) F.glow.put(...shine);
      }
      F.screen.end();
      F.glow.end();
      if (F.shell.mesh.visible) {
        const w = F.shell.u.uW.value;
        for (const v of w) v.set(0, 0, 0);
        F.lamps.forEach((source, i) => { const v = w[F.slot.get(source.room)], q = F.u.uL.value[i]; v.set(Math.min(1.1, v.x + q.x), Math.min(1.1, v.y + q.y), Math.min(1.1, v.z + q.z)); });
      }
      for (const room of F.rooms) {
        if (room.of) continue;
        const i = F.slot.get(room.id), tint = F.u.uR.value[i], v = lens === "warmth" && !focus && !room.out ? degrees(room) : null;
        let c = [0, .5, .5], a = 0;
        const using = lens === "power" && !focus ? usage?.rooms.get(room.id) || 0 : 0;
        if (v != null) { c = heat(celsius(v)); a = .82; }
        else if (using >= .5) { const k = load(using); c = effort(k); a = (.3 + .55 * k) * (1 + .12 * Math.sin(clock * (1 + 3 * k))); }
        else if (lens === "mind" && !focus && remembered().some((item) => item.room === room)) { c = [0, .55, .6]; a = .25; }
        tint.set(mix(tint.x, c[0], quick), mix(tint.y, c[1], quick), mix(tint.z, c[2], quick), mix(tint.w, a, quick));
        if (Math.abs(tint.w - a) > (using ? .1 : .005)) move = true;
        const h = hot === room || pointing?.rooms.includes(room) || danger.some((row) => row.room === room.id) ? 1 : 0;
        F.u.uH.value[i] = mix(F.u.uH.value[i], h, quick);
        if (Math.abs(F.u.uH.value[i] - h) > .01) move = true;
      }
      drawMoving(F, open, quick);
    }
    air.start();
    if (outside() && (shut || gardens() || cut > .4)) outdoors(air, {box:FL[0].house, yard:gardens() ? plot : FL[0].house.map((v, i) => v + (i < 2 ? -1.6 : 1.6)), high:(FL.length - 1) * STOREY + WALL_HEIGHT, top:TOP - .3, edges:roofLines, sky, season, open:cut < TOP - .5, k:FL[0].c.d}, calm.matches ? 1.3 : clock);
    air.end();
    drawSights();
    if (drawPictures(quick)) move = true;
    drawBeams(open);
    placeTags();
    if (move) wake();
    gl.render(scene, cam);
    if (swatchesDue || picturesDue && !move) takePictures();
  }
  /* an open window: its frame, and a sash standing well out from it. A wide one opens at both ends, as they do. */
  function drawSash(L, o, q, y0, y1, pulse) {
    const wide = o.b - o.a, pair = wide > 1.1, leaf = pair ? Math.min(.75, wide / 2) : wide, x = Math.cos(1.05 * o.swing) * leaf, out = Math.sin(1.05 * o.swing) * leaf;
    L.path([q(o.a, y0), q(o.a, y1), q(o.b, y1), q(o.b, y0), q(o.a, y0)], HEED, pulse * .8, 3);
    for (const [hinge, way] of pair ? [[o.a, 1], [o.b, -1]] : [[o.a, 1]]) {
      const at = (u, y) => q(hinge + way * x * u, y, out * u), middle = (y0 + y1) / 2;
      L.path([at(0, y0), at(0, y1), at(1, y1), at(1, y0), at(0, y0)], HEED, pulse * 1.15, 3.6);
      L.seg(at(0, middle), at(1, middle), HEED, pulse * .6, 2);
      for (const [u, v] of [[.2, .55], [.4, .75]]) L.seg(at(u, y0 + (y1 - y0) * .15), at(v, y1 - (y1 - y0) * .15), HEED, pulse * .35, 1.8);   // light on the glass
    }
  }
  /* French doors: two leaves with bars across the glass, each swinging out from its own side. Sliding ones: one pane going behind the other. */
  function drawGlass(L, o, q, y0, y1, pulse) {
    const wide = o.b - o.a, ajar = o.swing > 0, colour = ajar ? HEED : CY, k = ajar ? pulse : .9, m = (o.a + o.b) / 2;
    L.path([q(o.a, y0), q(o.a, y1), q(o.b, y1), q(o.b, y0), ...(ajar ? [q(o.a, y0)] : [])], colour, k * .9, ajar ? 3 : 2);
    if (o.style === "sliding") {
      const slid = wide * .46 * o.swing;
      for (const [from, to, e] of [[o.a, m + .03, .02], [m - .03 - slid, o.b - slid, -.02]]) {
        L.path([q(from, y0, e), q(from, y1, e), q(to, y1, e), q(to, y0, e), q(from, y0, e)], colour, k * .8, 2.2);
        for (const u of [.25, .4]) L.seg(q(from + (to - from) * u, y0 + (y1 - y0) * .2, e), q(from + (to - from) * (u + .3), y1 - (y1 - y0) * .2, e), colour, k * .22, 1.6);   // light on the glass
      }
      L.seg(q(m - slid + .06, (y0 + y1) / 2 - .09, -.02), q(m - slid + .06, (y0 + y1) / 2 + .09, -.02), colour, k, 3);
      return;
    }
    const leaf = wide / 2, x = Math.cos(1.3 * o.swing) * leaf, out = Math.sin(1.3 * o.swing) * leaf;
    for (const [hinge, way] of [[o.a, 1], [o.b, -1]]) {
      const at = (u, y) => q(hinge + way * x * u, y, out * u);
      L.path([at(0, y0), at(0, y1), at(1, y1), at(1, y0), at(0, y0)], colour, k, 2.6);
      for (const v of [.33, .66]) L.seg(at(.08, y0 + (y1 - y0) * v), at(.92, y0 + (y1 - y0) * v), colour, k * .5, 1.7);
      L.seg(at(.5, y0 + .04), at(.5, y1 - .03), colour, k * .5, 1.7);
      L.seg(at(.9, (y0 + y1) / 2 - .06), at(.9, (y0 + y1) / 2 + .06), colour, k, 3);
    }
  }
  /* what hangs at a window, or shuts a garage, as far across it as it really is. It moves there at a blind's own pace. */
  function hang(F, o, q, y0, y1, walls, pulse) {
    const says = o.cover ? blindNow(o.cover) : {open:null, tilt:null}, garage = isGarage(o);
    const to = says.open != null ? 1 - says.open : garage ? 1 - o.swing : o.shut ?? 0, was = o.shut ?? to;
    o.shut = Math.abs(was - to) < .004 || calm.matches ? to : was + clamp(to - was, -passed * .4, passed * .4);
    o.tilt = says.tilt;
    o.moving = o.shut !== to;
    if (o.moving) wake();
    const light = [0, 0, 0], room = whole(o.room);
    F.lamps.forEach((source, i) => { if (whole(source.room) === room) { const v = F.u.uL.value[i]; light[0] = Math.min(1.4, light[0] + v.x); light[1] = Math.min(1.4, light[1] + v.y); light[2] = Math.min(1.4, light[2] + v.z); } });
    const open = garage && o.shut < .98;
    drawBlind(o, {L:F.live, S:F.slats, q, a:o.a, b:o.b, y0, y1:walls || cutNow > 1.5 ? y1 : (o.door && !garage ? 1.25 : garage ? 1.05 : 1.27) * Math.min(1, cutNow / CUT), shut:o.shut, tilt:o.tilt, light, outside:walls, glow:open ? HEED.map((c) => c * (.6 + .4 * pulse)) : CY});
  }
  /* a gate: posts, two rails, bars and a brace, swung out when its sensor says it is open */
  function drawGate(L, o, q, ajar, pulse) {
    const wide = o.b - o.a, turn = 1.15 * o.swing, c = Math.cos(turn), s = Math.sin(turn), colour = ajar ? HEED : CY, k = ajar ? pulse : .9;
    const at = (u, y) => q(o.a + c * wide * u, y, s * wide * u), n = Math.max(3, Math.min(9, Math.round(wide / .16)));
    for (const post of [o.a, o.b]) L.seg(q(post, .01), q(post, 1.08), colour, k, 3.2);
    if (ajar) L.seg(q(o.a, .02), q(o.b, .02), colour, k * .7, 2.6);
    for (const y of [.14, .84]) L.seg(at(.03, y), at(.97, y), colour, k, 2.6);
    for (let i = 0; i <= n; i++) L.seg(at(.03 + .94 * i / n, .06), at(.03 + .94 * i / n, .97), colour, k * (i % n ? .6 : 1), i % n ? 1.8 : 2.4);
    L.seg(at(.03, .14), at(.97, .84), colour, k * .8, 2.2);
  }
  /* what changes by itself: doors and windows, where something moved, the rain */
  function drawMoving(F, open, quick) {
    const standing = cut - F.f * STOREY > 1.6, L = F.live, pulse = .75 + .25 * Math.sin(clock * 3);
    F.fig.start(); F.slats.start();
    for (const o of F.openings) {
      if (o.low && !gardens()) continue;
      const walls = standing && !o.low, off = o.low ? .02 : walls ? .1 : 0;
      if (o.inner && walls) continue;   // a gate between two rooms, behind the walls of the shut house
      const to = o.sensor && open.some((contact) => contact.id === o.sensor) ? 1 : 0, garage = isGarage(o);   // it swings: it isn't open one moment and shut the next
      o.swing = o.swing == null || Math.abs(o.swing - to) < .01 ? to : (wake(), mix(o.swing, to, quick * .45));
      const ajar = o.swing > 0;
      const q = walls && o.pane ? (m, y, e = 0) => {   // along the slope as it would be up the wall
        const u = (m - o.a) / (o.b - o.a), v = (y - .9) / 1.15, [p0, p1, , p3] = o.pane.p;
        return [0, 1, 2].map((i) => p0[i] + (p1[i] - p0[i]) * u + (p3[i] - p0[i]) * v + o.pane.n[i] * (e + .02));
      } : (m, y, e = 0) => o.ns ? [m, y + o.lift, o.k + o.out[1] * (e + off)] : [o.k + o.out[0] * (e + off), y + o.lift, m];
      let y0 = o.door ? .01 : walls ? .9 : .72, y1 = walls ? 2.05 : o.low ? 1 : o.door ? 1.05 : 1.2;
      const tall = cutNow > 1.5, part = Math.min(1, cutNow / CUT);   // in the open house a window and a door are as high as its walls
      if (!walls && !o.low && tall) { y0 = o.door ? .01 : .9; y1 = 2; }
      else if (!walls && !o.low) { y0 = o.door ? .01 : y0 * part; y1 *= part; }
      if (o.gate) { drawGate(L, o, q, ajar, pulse); continue; }
      if (o.blind || garage) hang(F, o, q, y0, y1, walls, pulse);
      if (garage) continue;
      if (o.style) { drawGlass(L, o, q, y0, y1, pulse); if (!ajar) continue; }
      if (!ajar) {
        if (o.door) L.path([q(o.a, y0), q(o.a, y1), q(o.b, y1), q(o.b, y0)], CY, .9, 2);
        else L.path(walls ? [q(o.a, y0), q(o.a, y1), q(o.b, y1), q(o.b, y0), q(o.a, y0)] : [q(o.a, y0), q(o.a, y1 - .3), q(o.b, y1 - .3), q(o.b, y0)], CY, .7, 2);
        continue;
      }
      if (!o.low && leaks.some((row) => row.id === o.sensor)) for (let i = 0; i < 6; i++) {   // warm air going out
        const u = calm.matches ? .5 : (clock * .45 + i / 6) % 1, m = o.a + (o.b - o.a) * ((i * .37) % 1), y = (y0 + y1) / 2 + .15 + u * .5;
        L.path([0, .17, .33, .5, .67, .83, 1].map((v) => q(m + Math.sin(v * 5 + clock * 2 + i) * .05, y + v * .16, -.35 + (u + v * .4) * 1.5)), [1, .42, .1], Math.sin(u * Math.PI) * 1.2, 2.8);
      }
      if (!o.low && !o.inner && sky.rain > .02) for (let i = 0; i < 9; i++) {   // rain coming in
        const u = calm.matches ? .5 : (clock * 1.3 + i * .37) % 1, m = o.a + (o.b - o.a) * ((i * .29) % 1), e = .7 - u * 1.2;
        L.seg(q(m, y1 + .1 - u * (y1 - .05), e), q(m, y1 - .02 - u * (y1 - .05), e - .06), [.4, .85, 1], 1.1, 2.6);
      }
      if (!o.door) { drawSash(L, o, q, y0, y1, pulse); continue; }
      if (o.style) continue;
      const wide = o.b - o.a, end = [o.a + Math.cos(1.15 * o.swing) * wide, Math.sin(1.15 * o.swing) * wide];
      L.path([q(o.a, y0), q(o.a, y1), q(end[0], y1, end[1]), q(end[0], y0, end[1]), q(o.a, y0)], HEED, pulse * 1.1, 3.4);
      L.path([q(o.a, y0), q(o.b, y0), q(o.b, y1)], HEED, pulse * .77, 3.4);
    }
    if (lens === "light" || lens === "watch") for (const room of F.inside) {
      if (room.of) continue;
      drawRoomActivity(F, room, moved(room), lens, clock, calm.matches, CY);
    }
    if (lens === "power" && !focus && usage) for (const room of F.inside) {   // the busier the room, the faster its rings run
      const using = room.of ? 0 : usage.rooms.get(room.id) || 0, k = load(using);
      if (using < 5 || standing) continue;
      const [a, b, c, d] = room.r, r = Math.min(c - a, d - b) * .42, colour = effort(k);
      for (const e of [0, .5]) { const u = calm.matches ? .5 + e * .4 : (clock * (.18 + .5 * k) + e) % 1; L.ring((a + c) / 2, .03, (b + d) / 2, .15 + r * u, colour, (1 - u) * (.35 + .75 * k), 2.4, 24); }
    }
    if (tool === "exit" && lens === "more" && !standing) {
      const fire = new Set(danger.map((row) => row.room));
      for (const route of routes) for (let i = 1; i < route.steps.length; i++) {
        const from = route.steps[i - 1], to = route.steps[i];
        if (from.f !== F.f || to.f !== F.f) continue;
        const a = [from.p[0], .85, from.p[1]], b = [to.p[0], .85, to.p[1]], colour = fire.has(route.room) ? HEED : [.2, 1, .5];
        L.seg(a, b, colour, .8, 5);
        L.seg(a, b, colour, 1.6, 6, .9);
      }
      for (const o of F.openings) if (routes.some((route) => route.exit === o.id)) {
        const [x, z] = o.ns ? [o.m, o.k] : [o.k, o.m], u = calm.matches ? .5 : (clock * .6) % 1;
        L.ring(x, .05, z, .25 + u * .55, [.25, 1, .55], 1.3 * (1 - u), 3.4);
      }
      for (const row of danger) { const room = roomOf(row.room); if (room?.f === F.f) { const u = calm.matches ? .5 : (clock * .8) % 1; L.ring((room.r[0] + room.r[2]) / 2, .05, (room.r[1] + room.r[3]) / 2, .3 + u, HEED, 1.4 * (1 - u), 4); } }
    }
    if (pointing) for (const main of pointing.rooms) for (const room of parts(main)) {   // the room Sentient means: a line of light going up it
      if (room.f !== F.f || room.out && !gardens()) continue;
      const [a, b, c, d] = room.r, high = standing ? WALL_HEIGHT : 1.1, u = calm.matches ? .5 : (clock * .55) % 1, e = standing ? .14 : 0;
      const round = room.out||room.shape ? cornersOf(room) : [[a - e, b - e], [c + e, b - e], [c + e, d + e], [a - e, d + e]], yard = F.ground.yards.find((yard) => yard.room === room);
      for (const [y, k] of [[.02, .8], [high, .8], [high * u, 1.3 * Math.sin(u * Math.PI)]]) L.path([...round, round[0]].map(([px, pz]) => [px, y + surfaceHeight(yard,px,pz), pz]), CY, k * (.75 + .25 * pulse), 3.2);
    }
    if (lens === "mind" && !focus) for (const node of tags.values()) {
      if (node._c === "star" && node._f === F.f) L.seg([node._p[0], 0, node._p[2]], node._p, CY, node.getAttribute("aria-pressed") === "true" ? .9 : .35, 1.6);
    }
    if (F.sight && lens === "watch") for (const [G, {camera, x, z, edge}] of eyes()) {
      if (G !== F) continue;
      const colour = lookedAt(camera.id) ? HEED : CY, from = [x, eyeHeight(camera), z], ground = ([a, b]) => [a, .06 + F.ground.at(a, b), b];
      L.seg(from, ground(edge[0]), colour, .55, 1.6, 0, 3); L.seg(from, ground(edge.at(-1)), colour, .55, 1.6, 0, 3);
      L.path(edge.map(ground), colour, .5, 1.6, 0, 3);
      if (stands(camera.id)) {
        const [a, b] = groundOf({x, z, edge});
        const up = F.ground.at(a, b);
        F.fig.put(a, up, b, [1, .5, .2], 1.3);
        L.ring(a, up + .03, b, .3 + .3 * ((clock * .6) % 1), HEED, 1 - (clock * .6) % 1, 2.4);
      }
    }
    drawTrackedActivity(F, crowd, {showsAt, middleOf, clock, calm:calm.matches, pulse, colour:HEED});
    if (walk?.f === F.f && (gardens() || replay?.tale)) {   // from one camera to the next: the way that was open to them, and somebody walking it
      const u = calm.matches ? 1 : ((clock - walk.at) % 6) / 5, [x, z] = partWay(walk.way, u), up = F.ground.at(x, z);
      const way = (F.ground.uneven ? finely(walk.way, .2) : walk.way).map(([px, pz]) => [px, .07 + F.ground.at(px, pz), pz]);
      L.path(way, HEED, .35 + .2 * pulse, 5, 0, 3);
      for (const [px, pz] of walk.marks) L.ring(px, .04 + F.ground.at(px, pz), pz, .16, HEED, .8, 2.4);
      F.fig.put(x, up, z, [1, .5, .2], 1.5);
      L.ring(x, up + .05, z, .3 + .25 * ((clock * .8) % 1), HEED, 1.2 * (1 - (clock * .8) % 1), 3);
    }
    L.end(); F.fig.end(); F.slats.end();
  }
  /* what the cameras see: cyan, and the warning colour while one sees a person */
  function drawSights() {
    const now = new Map(lens === "watch" ? eyes().map(([, view]) => [view, 1]) : []);
    for (const F of FL) {
      F.sight.mesh.visible = F.sight.views.some((view) => now.has(view));
      F.sight.views.forEach((view, i) => {
        const person = lookedAt(view.camera.id), colour = person ? HEED : CY;
        F.sight.colours[i].set(...colour, now.has(view) ? (person ? 1.5 : 1) * (1 - .6 * F.pictures[i].on.value) : 0);
      });
    }
  }
  /* each camera's own picture, laid on the ground it covers: under Watch, and in a garden that is open */
  const laid = () => live() && wants("ground") && (lens === "watch" || focus?.out) ? eyes().map(([, view]) => view.camera.id) : [];
  function drawPictures(quick) {
    const now = laid();
    let move = false;
    for (const F of FL) for (const one of F.pictures) {
      const to = one.ready && now.includes(one.camera.id) && states()[one.camera.id]?.state !== "unavailable" ? 1 : 0;
      if (Math.abs(one.on.value - to) > .01) { one.on.value = mix(one.on.value, to, quick * .5); move = true; } else one.on.value = to;
      one.mesh.visible = one.on.value > 0;
    }
    return move;
  }
  let groundAt = 0;
  function loadPictures() {
    const now = laid();
    if (!now.length || Date.now() - groundAt < (focus ? 3000 : 10000)) return;
    groundAt = Date.now();
    for (const F of FL) for (const one of F.pictures) {
      const url = states()[one.camera.id]?.attributes?.entity_picture;
      if (!now.includes(one.camera.id) || one.loading || !url?.startsWith("/api/")) continue;
      const image = new Image();
      one.loading = image;
      image.onload = () => { one.loading = null; if (!gone && FL.includes(F)) { one.show(image); wake(); } };
      image.onerror = () => { one.loading = null; };
      image.src = (hass().hassUrl ? hass().hassUrl(url) : url) + (url.includes("?") ? "&" : "?") + "_=" + groundAt;
    }
  }
  /* Sentient reaching into the rooms it is talking about */
  function beams(open) {
    if (pointing) return pointing.rooms.map((room) => [room, CY, 1]);
    if (tool) return [];
    if (said?.rooms.length) return said.rooms.map((room) => [room, CY, 1]);
    if (lens === "mind") return [...new Set(remembered().map((item) => item.room))].map((room) => [room, CY, star != null && remembered()[star]?.room === room ? 1.2 : .55]);
    return narrow ? [] : open.filter((contact) => contact.room).map((contact) => [whole(contact.room), HEED, .7, contact.id]);
  }
  function drawBeams(open) {
    beam.start();
    if (replay?.tale && playingFilm && !why) beamFilm();
    else if (!shut && !focus && cut < .4) {
      const from = world(orbNow);
      for (const [room, colour, strong, contact] of beams(open)) {
        const F = FL[room.f], pin = contact && tags.get("o-" + contact);
        F.group.updateMatrixWorld();
        if (pin) v3.set(...pin._p); else v3.set((room.r[0] + room.r[2]) / 2, .02, (room.r[1] + room.r[3]) / 2);
        v3.applyMatrix4(F.group.matrixWorld);
        const dx = v3.x - from[0], dy = v3.y - from[1], l = Math.hypot(dx, dy) || 1, s = orbNow.r * 1.02 / l, a = [from[0] + dx * s, from[1] + dy * s], pts = [];
        for (let i = 0; i <= 18; i++) { const u = i / 18; pts.push([a[0] + (v3.x - a[0]) * u, a[1] + (v3.y - a[1]) * u + Math.sin(u * Math.PI) * l * .12, 0]); }
        for (let i = 1; i < pts.length; i++) {
          beam.seg(pts[i - 1], pts[i], colour, strong * (.35 + .3 * Math.sin(i / 18 * Math.PI)), 2);
          const head = ((clock * .55 + l * .003) % 1.25) * 18;
          if (Math.abs(i - head) < 2.6) beam.seg(pts[i - 1], pts[i], ICE, strong * (1 - Math.abs(i - head) / 2.6), 4);
        }
      }
    }
    beam.end();
  }

  /* ---------- The orb: the dashboard's own, borrowed while this view shows ---------- */
  let holo = null;
  function placeOrb() {
    const {width, height} = app.orbSize, k = orbNow.r / .9 * 2 / height;
    $("orb").style.cssText = `width:${width}px;height:${height}px;transform:translate(${(orbNow.x - width / 2).toFixed(1)}px,${(orbNow.y - height / 2).toFixed(1)}px) scale(${k.toFixed(4)})`;
  }
  function borrowOrb() {
    const now = app.holo();
    if (!now || now === holo && app.canvas().parentNode === $("orb")) return;
    holo = now;
    $("orb").replaceChildren(app.canvas());
    sharpenOrb();
    if (holo.cam) { holo._fov ??= holo.cam.fov; holo.cam.fov = 13.4; holo.cam.updateProjectionMatrix(); }
  }
  /* here the orb is shown smaller than the dashboard draws it, so draw it at the size it is seen */
  function sharpenOrb() {
    holo?.sharpness?.(orb.r / .9 * 2 / app.orbSize.height * Math.max(density(), Math.min(window.devicePixelRatio || 1, 1.1)));
  }
  function returnOrb() {
    holo?.sharpness?.();
    if (holo?.cam && holo._fov) { holo.cam.fov = holo._fov; holo.cam.updateProjectionMatrix(); }
    holo = null;
  }
  const mode = () => asking ? "think" : replay?.tale ? story.speaking ? "speak" : story.now?.loading ? "think" : "" : app.mode() || (said ? "speak" : "");

  /* ---------- What it says along the top, and the shelf under the house ---------- */
  function headline() {
    if (replay?.tale) { const told = story.now, row = list(told?.periods).find((one) => one.id === told.period); return row ? `${row.name ? `${own(row.name)}: ` : ""}${line(periodName(row))}` : line("The story of your day"); }
    if (replay) {
      const step = replay.visit.steps[replay.step], at = new Date(replay.at).toLocaleTimeString(locale(), {hour:"2-digit", minute:"2-digit", second:"2-digit", ...(twelve() !== undefined && {hour12:twelve()})});
      return `<b class="clock" data-no-i18n>${at}</b> ${step ? telling(step) : ""}`;
    }
    if (said) return said.ours ? line(said.text) : own(said.text);
    if (asking) return line("Thinking");
    if (alert) return `${own(upper(alert.name))}: ${line({open:"opened", person:"saw a person", bell:"somebody rang the bell"}[alert.does])} ${whyButton({why:alert.id, name:upper(alert.name)})}`;
    if (justSaid && live() && (lens === "light" || lens === "watch")) return `${own(`“${justSaid.text}”`)} ${whyButton({why:"", said:justSaid.time})}`;
    if (lens === "more") return toolSays();
    const open = openNow(), rows = [], coldest = mains.filter((room) => !room.out && degrees(room) != null).sort((a, b) => degrees(a) - degrees(b));
    const opened = () => {
      if (open.length && open.length < 4) rows.push(...open.map((contact) => `<button type="button" ${contact.room ? `data-look="${whole(contact.room).id}"` : `data-info="${esc(contact.id)}"`}>${esc(upper(contact.name))} is open.</button>`));
      else if (open.length) rows.push(`<button type="button" data-lens-to="watch">${open.length} doors and windows are open.</button>`);
      const gaps = missing("Doors and windows", home.contacts);
      if (gaps) rows.push(gaps);
      else if (!open.length && home.contacts.length) rows.push(line("Everything is shut."));
    };
    if (lens === "mind") {
      if (guests()) return line("Guest mode is on, so what Sentient remembers stays off the screen.");
      const all = remembered();
      return star != null && all[star] ? own(all[star].text) : line(all.length ? "What Sentient remembers, in the room it’s about. Touch a light to read it." : "Nothing remembered about one room yet.");
    }
    if (lens === "power") {
      if (!usage?.rows.length) return line(live() ? "unknown" : hourly ? "Nothing was recorded for this hour." : "Loading");
      const elsewhere = usage.rooms.get("") || 0;
      return `${own(amount(usage.total))} ${line(live() ? "in use now, of what is measured." : "on average that hour, of what is measured.")} ${priced(usage.total)}${elsewhere >= 1 && !narrow ? ` · ${line("Not in a room")} ${own(amount(elsewhere))}` : ""}`;
    }
    if (lens === "humidity") {
      const wet = mains.filter((room) => !room.out && dampness(room) != null)   // outdoor air is always damp: it is no room.sort((a, b) => dampness(b) - dampness(a))[0];
      return wet ? `${line("Dampest room")} ${own(`${wet.name} ${number(dampness(wet), 0)}%`)}` : line("unknown");
    }
    if (lens === "warmth") return coldest.length ? `${leaks.length ? `${line("Heat is getting out.")} ${own(leaks.map((row) => row.name).join(", "))}. ` : ""}${line("Coolest room")} ${own(`${coldest[0].name} ${number(degrees(coldest[0]))}°`)}` : line(mains.some((room) => room.temps.length) ? "unknown" : "No room has a temperature sensor.");
    const wet = sky.rain > .02 && open.filter((contact) => contact.opening && !contact.opening.door && !contact.opening.inner);
    if (lens === "light" && wet?.length) rows.push(line("It’s raining in."));
    else if (lens === "light" && raining()) rows.push(line("It’s raining."));
    if (leaks.length && (lens === "light" || lens === "warmth")) rows.push(line("Heat is getting out."));
    opened();
    if (hello()) return `${rows.slice(0, 2).join(" ")}<br>${hello()}`;
    if (lens === "light") {
      const lamps = [...home.lamps, ...home.looseLamps], n = lamps.filter(lit).length, gaps = missing("Lights", lamps);
      if (n && !(narrow && open.length > 2)) rows.push(line(n === 1 ? "1 light is on." : `${n} lights are on.`));
      if (gaps) rows.push(gaps);
      else if (!n && lamps.length) rows.push(line("The lights are off."));
      const sunny = sunlit();
      if (sunny.length && sunny.length < 4 && open.length < 2 && !narrow) rows.push(`${line("Sunlight in")} ${own(sunny.map((room) => room.name).join(", "))}`);
    } else {
      const last = mains.map((room) => [moved(room), room]).filter((row) => row[0] != null).sort((a, b) => a[0] - b[0])[0];
      if (last && !narrow) rows.push(`${line("Last movement")} ${own(last[1].name)}`);
    }
    return rows.join(" ");
  }
  function thermostat() {
    const all = list(profile().climate).filter((id) => !DOWN.includes(states()[id]?.state));
    const id = all.find((q) => Number.isFinite(states()[q].attributes?.temperature)) || "";
    return id && all.length === 1 ? {id, state:states()[id]} : null;
  }
  const canvasHeat = (lo) => Array.from({length:11}, (_, i) => `<stop offset="${i * 10}%" stop-color="${css(heat(lo + i))}"/>`).join("");
  function shelf() {
    const node = $("shelf");
    node.hidden = idling || !!focus || Boolean(replay?.tale) || (narrow || shut || squat) && lens === "light" || squat && watching();
    if (node.hidden) return "";
    if (lens === "light") {
      const on = [...home.lamps, ...home.looseLamps].filter(lit).map((lamp) => [lamp, lampNow(lamp)]).map(([lamp, l]) => [lamp, l.v, css(l.c, .45)])
        .concat([...home.things, ...home.looseThings].filter((row) => stateOf(row.id) === "on").map((row) => [row, 1, "var(--cy)"]));
      if (!on.length && [...home.lamps, ...home.looseLamps, ...home.things, ...home.looseThings].some((row) => !knownState(row))) return line("unknown");
      if (!on.length && !live()) return "";
      if (!on.length) return !home.lamps.length ? "" : "<p class=\"quiet\">Nothing is on. Tap a room to light it.</p>";
      const room = Math.max(4, Math.floor((W - 200) / 112));
      return on.slice(0, room).map(([row, v, c]) => `<button type="button" class="on-item" aria-pressed="true" data-flip="${esc(row.id)}" style="--v:${v.toFixed(2)};--c:${c}"><u>${pictured(row)}</u>${own(row.name)}</button>`).join("")
        + (on.length > room ? `<p class="quiet">+${on.length - room}</p>` : "") + (live() && home.lamps.some(lit) ? "<button type=\"button\" class=\"pill\" data-all-off>Lights off</button>" : "");
    }
    if (lens === "warmth") {
      const rooms = mains.filter((room) => !room.out && degrees(room) != null).sort((a, b) => degrees(a) - degrees(b));
      const low = Math.min(14, ...rooms.map((room) => Math.floor(celsius(degrees(room))))), high = Math.max(24, ...rooms.map((room) => Math.ceil(celsius(degrees(room))))), x = (v) => (celsius(v) - low) / (high - low) * 100;
      const last = [-99, -99], names = rooms.map((room) => {
        const p = x(degrees(room)), row = p - last[0] > 9 ? 0 : p - last[1] > 9 ? 1 : -1;
        if (row < 0) return "";
        last[row] = p;
        return `<span class="r" data-no-i18n style="left:${p.toFixed(1)}%;top:${row ? 20 : 0}px">${esc(room.name)}</span>`;
      }).join("");
      const heating = live() ? thermostat() : null, a = heating?.state.attributes, back = (c) => fahrenheit() ? c * 1.8 + 32 : c;
      const from = a && Math.max(a.min_temp ?? -99, back(low)), to = a && Math.min(a.max_temp ?? 99, back(high)), target = a && clamp(aim ?? a.temperature, from, to);
      return `<div id="therm"><svg viewBox="0 0 1000 128" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="hg">${canvasHeat(low)}</linearGradient></defs><rect y="70" width="1000" height="7" rx="3" fill="url(#hg)"/>${rooms.map((room) => `<rect x="${(x(degrees(room)) * 10 - 1.5).toFixed(1)}" y="46" width="3" height="24" fill="${css(heat(celsius(degrees(room))))}"/>`).join("")}${a ? `<rect id="mark" x="${(x(target) * 10 - 2.5).toFixed(1)}" y="58" width="5" height="32" fill="#fff"/>` : ""}</svg>${names}${a ? `<input id="target" type="range" min="${from}" max="${to}" step="${a.target_temp_step || .5}" value="${target}" style="left:${x(from)}%;width:${x(to) - x(from)}%" aria-label="Heating"><output style="left:${x(target)}%"><span>Heating</span> <span data-no-i18n>${number(target)}°</span></output>` : ""}</div>`;
    }
    if (lens === "power") {
      const rows = list(usage?.rows).filter((row) => row.watts >= .5), most = Math.max(1, ...rows.map((row) => row.watts)), fit = narrow ? 8 : Math.max(3, Math.floor((W - 72) / 172));
      return rows.slice(0, fit).map((row) => `<button type="button" class="meter" data-info="${esc(row.id)}" style="--v:${(row.watts / most * 100).toFixed(1)}%;--c:${css(effort(load(row.watts)), .15)}">${own(row.name)}<b data-no-i18n>${amount(row.watts)}</b><small>${priced(row.watts)}</small></button>`).join("");
    }
    if (lens === "more") return toolShelf();
    if (replay) return replay.visit.steps.map((step, i, all) => narrow && Math.abs(i - clamp(replay.step, 1, Math.max(1, all.length - 2))) > 1 ? "" : `<p class="step${i === replay.step ? " on" : i < replay.step ? " was" : ""}"><b data-no-i18n>${clockAt(step.at)}</b>${telling(step)} ${i === replay.step ? whyButton({why:step.do === "said" ? "" : step.camera || step.id, at:new Date(step.at).toISOString(), name:step.do === "said" ? "" : upper(step.name)}) : ""}</p>`).join("");
    if (lens === "watch") {
      loadVisits();
      if (choosing && visits.length) return `<button type="button" class="pill" data-visits>Cameras</button>${visits.map(visitButton).join("")}`;
      const again = visits.length ? `<button type="button" class="pill replays" data-visits>${picture("play")}<span>Replay a visit</span></button>` : "";
      const eye = cameraFor(), cameras = list(profile().cameras).filter((id) => !home.hidden.includes(id)).sort((a, b) => (b === eye) - (a === eye)).slice(0, narrow ? 8 : Math.max(3, Math.floor((W - 72 - (again ? 150 : 0)) / 184)));
      return again + cameras.map(cameraTile).join("");
    }
    const lines = guests() ? [] : list(app.sensor("last_spoken")?.attributes?.log).filter((row) => row.said && Date.parse(row.time) <= stamp(t)).sort((a, b) => Date.parse(b.time) - Date.parse(a.time)).slice(0, 4);
    return lines.map((row) => `<p class="line">${own(`“${row.said}”`)}<small><span data-no-i18n>${clockAt(row.time)}</span> ${whyButton({why:"", said:row.time})}</small></p>`).join("");
  }
  const cameraTile = (id) => {
    const url = live() ? states()[id]?.attributes?.entity_picture : "", still = url?.startsWith("/api/") ? (hass().hassUrl ? hass().hassUrl(url) : url) : "";
    return `<button type="button" class="cam ${seen(id) || alert?.camera === id ? "hot" : ""}${alert?.camera === id ? " big" : ""}" data-camera="${esc(id)}">${still ? `<img data-still="${esc(still)}" alt="">` : "<s></s>"}<span>${own(app.name(id))}${!live() ? " <em>Live</em>" : seen(id) ? " <em>Person</em>" : ""}</span></button>`;
  };
  // camera stills, taken again every ten seconds while they are on screen; tapping one opens the dashboard's own live pictures
  let stillsAt = 0;
  function stills(force) {
    if (!live() || !force && Date.now() - stillsAt < 10000) return;
    stillsAt = Date.now();
    for (const img of root.querySelectorAll("img[data-still]")) {
      const url = img.dataset.still, next = new Image();
      next.onload = () => { if (img.isConnected && img.dataset.still === url) img.src = next.src; };
      next.src = url + (url.includes("?") ? "&" : "?") + "_=" + stillsAt;
      if (!img.src) img.src = next.src;
    }
  }
  let occupancyRead = null, occupancyResult = null, occupancyAt = 0;
  const occupancyAllowed = () => app.occupancy?.() && focus?.area && live() && showing;
  function loadOccupancy() {
    occupancyResult = null;
    occupancyRead = null;
    if (!occupancyAllowed()) return;
    const room = focus, request = {};
    occupancyRead = request;
    hass().callWS({type:"sentient/house/occupancy", area:room.area}).then((result) => {
      if (occupancyRead !== request || focus !== room || !occupancyAllowed()) return;
      occupancyResult = result.rooms?.[0] || null;
      occupancyAt = Date.now();
      drawOccupancy();
    }, () => {});
  }
  function drawOccupancy() {
    const slot = $("room-occupancy");
    if (!slot) return;
    const allowed = occupancyAllowed();
    if (!allowed) occupancyRead = occupancyResult = null;
    const result = allowed && Date.now() - occupancyAt < 30000 ? occupancyResult : null;
    slot.hidden = !result;
    if (!result) {
      if (slot.textContent) slot.textContent = "";
      if (slot.title) slot.removeAttribute("title");
      return;
    }
    const label = result.confidence === "corroborated" ? "Corroborated room activity"
      : result.confidence === "single_source" ? "One source reports room activity" : "Room occupancy unknown";
    const summary = app.occupancyText(label) + " · " + result.fresh_sources + "/" + result.permitted_sources;
    if (slot.textContent !== summary) slot.textContent = summary;
    slot.title = result.sources.map((row) => row.kind + " · " + row.status
      + (row.age_seconds == null ? "" : " · " + row.age_seconds + " s")).join("\n");
  }

  function focusVisits() {   // the last few at this room's own doors
    if (!wants("replay")) return [];
    const here = new Set(home.openings.filter((opening) => whole(standsIn(opening, {})) === focus).map((opening) => opening.id));
    if (!here.size) return [];
    loadVisits();
    return visits.filter((visit) => visit.steps.some((step) => here.has(step.opening))).slice(0, 3);
  }
  function opened() {
    if (!focus) return "";
    const v = degrees(focus), age = moved(focus), lamps = lampsIn(focus), things = thingsIn(focus), mine = worksIn(focus), using = usage?.rooms.get(focus.id) || 0, seenHere = focusVisits(), notes = remembered().filter((item) => item.room === focus && !item.pinned);
    const wet = wants("humidity") ? dampness(focus) : null;
    const pieces_ = mine.length ? `<div class="things">${mine.map((work) => { const on = isOn(work), run = runOf(work), more = on && run?.done_about ? `<small>${line("done about")} ${own(run.done_about)}</small>` : on && work.kind === "tv" && live() && states()[work.id]?.attributes?.media_title ? `<small>${own(states()[work.id].attributes.media_title)}</small>` : ""; return `<button type="button" class="${on ? "on" : ""}" data-press="${esc(work.piece)}" aria-pressed="${on}">${kindPicture(work)}<span>${own(work.name)}${more}</span></button>`; }).join("")}</div>` : "";
    const lights = lamps.map((lamp) => dimmer(lamp, wants("moods"))).join("");
    const blinds = withCover().filter((opening) => whole(opening.room) === focus).map((opening) => `<div class="blinds"><p>${blindPicture(opening)}${own(opening.name)}<small>${blindSays(opening.cover)}</small></p>${blindTools(opening)}</div>`).join("");
    return `${solid() ? `<button type="button" class="shut-card" data-back aria-label="Back to the house">×</button>` : ""}<div><h2 data-no-i18n>${esc(focus.name)}</h2><p class="temp">${v != null ? `<b data-no-i18n>${number(v)}°</b> ` : ""}${wet == null ? "" : `<b data-no-i18n>${number(wet, 0)}%</b> <span>humidity</span> `}${age == null ? "" : age < 1.5 ? "<span>Moving</span>" : age < NOW ? `<span>Last movement</span> <span>${span(age)} ago</span>` : ""}</p>${using >= .5 ? `<p class="using" style="--c:${css(effort(load(using)), .25)}">${picture("power")}<b data-no-i18n>${amount(using)}</b> ${priced(using)}</p>` : ""}${sunlit().includes(focus) ? `<p class="using sun">${picture("sun")}<span>The sun is shining in</span></p>` : ""}<small id="room-occupancy" data-no-i18n hidden></small></div>
      ${solid() ? lights + blinds + pieces_ : pieces_ + lights + blinds}
      ${things.length ? `<div class="things">${things.map((row) => { const on = stateOf(row.id) === "on"; return `<button type="button" class="${on ? "on" : ""}" data-flip="${esc(row.id)}" aria-pressed="${knownState(row) ? on : "mixed"}">${pictured(row)}${own(row.name)}${knownState(row) ? "" : line("unknown")}</button>`; }).join("")}</div>` : ""}
      ${focus.cameras.length ? `<div class="cams">${focus.cameras.map(cameraTile).join("")}</div>` : ""}
      ${seenHere.length ? `<div class="visits">${seenHere.map(visitButton).join("")}</div>` : ""}
      ${notes.length ? `<ul class="know" data-no-i18n>${notes.map((item) => `<li>${esc(item.text)}</li>`).join("")}</ul>` : ""}
      ${roomMore()}`;
  }
  /* Room speech is permission-filtered by the backend and bound to a real
     area, never guessed from a device name or a drawn piece of furniture. */
  let sendingRoomSpeech = false;
  const voicesIn = (room) => !room?.area ? [] : list(app.speechTargets?.()).filter((id) =>
    areaIdOf(hass(), id) === room.area && !DOWN.includes(states()[id]?.state) && !home.hidden.includes(id));
  const goesTo = (row) => mains.filter((room) => room.id !== row.room && handover(hass(), row, players, room.id));
  function roomMore() {   // the rest of a room's panel: how it looks, its music, and a word or a note in it
    if (!live() || focus.out && !lampsIn(focus).length) return "";
    const lamps = lampsIn(focus).filter((lamp) => !DOWN.includes(states()[lamp.id]?.state)), scenes = wants("moods") && !forGuests() ? scenesOf(hass(), focus) : [], row = speakerIn(focus), here = row && states()[row.id];
    const away = [...playing.values()].filter((one) => one.room !== focus.id && handover(hass(), one, players, focus.id)), to = row && playing.has(focus.id) ? goesTo(row) : [], notes = notesIn(focus), mediaAction = speakerTap(here?.state,here?.attributes);
    return (wants("moods") && (lamps.some((lamp) => canDim(states()[lamp.id])) || scenes.length) ? `<div class="chips">${lamps.some((lamp) => canDim(states()[lamp.id])) ? MOODS.map(([key, name]) => `<button type="button" class="pill" data-mood="${key}">${name}</button>`).join("") : ""}${scenes.map((scene) => `<button type="button" class="pill" data-scene="${esc(scene.id)}">${own(scene.name)}</button>`).join("")}${solid() && lamps.some(lit) ? `<button type="button" class="pill" data-room-off>Lights off</button>` : ""}</div>` : "")
      + (here ? `<div class="tune">${picture("music")}<p><b data-no-i18n>${esc(here.attributes?.media_title || row.name)}</b><small data-no-i18n>${esc(here.attributes?.media_artist || row.name)}</small></p><button type="button" class="round" data-sound="${esc(row.id)}" aria-label="${mediaAction === "pause" ? "Pause" : mediaAction === "play" ? "Play" : "More details"}">${picture(mediaAction === "info" ? "speaker" : mediaAction)}</button>${Number.isFinite(here.attributes?.volume_level) ? `<input type="range" min="0" max="100" value="${Math.round(here.attributes.volume_level * 100)}" data-volume="${esc(row.id)}" aria-label="Volume">` : ""}</div>` : "")
      + (to.length ? `<div class="chips"><span>Move it to</span>${to.map((room) => `<button type="button" class="pill" data-sound-to="${esc(room.id)}">${own(room.name)}</button>`).join("")}</div>` : "")
      + (away.length && !playing.has(focus.id) ? `<div class="chips">${away.map((one) => `<button type="button" class="pill" data-bring="${esc(one.room)}">${picture("music")}<span>Bring the music here from</span> ${own(roomOf(one.room).name)}</button>`).join("")}</div>` : "")
      + (notes.length ? `<ul class="pins">${notes.map((item) => `<li>${picture("pin")}${own(item.text)}<button type="button" data-unpin="${esc(item.id)}" aria-label="${asked("n-" + item.id) ? "Tap again to confirm" : "Remove"}" class="${asked("n-" + item.id) ? "sure" : ""}">×</button></li>`).join("")}</ul>` : "")
      + (wants("talk") && !guests() && !focus.out && voicesIn(focus).length ? `<form class="word" data-say data-area="${esc(focus.area)}" autocomplete="off"><input type="text" name="say" maxlength="300" enterkeyhint="send" aria-label="Say something in this room" placeholder="Say something in this room"><button type="submit" aria-label="Send" ${sendingRoomSpeech ? "disabled" : ""}>${picture("speaker")}</button></form>` : "")
      + (wants("notes") && !guests() ? `<form class="word" data-pin autocomplete="off"><input type="text" name="pin" maxlength="200" enterkeyhint="done" aria-label="Pin a note here" placeholder="Pin a note here"><button aria-label="Pin a note here">${picture("pin")}</button></form>` : "");
  }
  /* one lamp, held: how bright and what colour */
  let card = null;
  const lampOf = (id) => [...home.lamps, ...home.looseLamps].find((lamp) => lamp.id === id);
  const dimmer = (lamp, pick) => { const l = lampNow(lamp), p = l.on ? Math.round(l.v * 100) : 0, state = states()[lamp.id]; return `<div class="dimmer" style="--v:${p}%;--c:${css(l.c, .1)}"><span></span><label>${own(lamp.name)}<b>${!knownState(lamp) ? "unknown" : l.on ? lamp.onoff || !live() ? "On" : p + "%" : "Off"}</b></label><input type="range" min="0" max="100" value="${p}" data-dim="${esc(lamp.id)}" ${lamp.onoff ? "step=\"100\"" : ""} aria-label="${esc(lamp.name)}" ${live() ? "" : "disabled"}>${pick && live() && (canTint(state) || canColour(state)) ? `<button type="button" class="swatch" data-card="${esc(lamp.id)}" aria-label="Colour" style="--c:${css(l.c, l.on ? .25 : 0)}"></button>` : ""}</div>`; };
  function cardSays() {
    const lamp = card && lampOf(card), blind = card && blindOf(card);
    if (blind) return `<div class="blinds"><p>${blindPicture(blind)}${own(blind.name)}<small>${blindSays(card)}</small></p>${blindTools(blind)}</div><div class="chips"><button type="button" class="pill" data-card-info>More details</button><button type="button" class="pill" data-card="">Done</button></div>`;
    if (!lamp) return "";
    const state = states()[card];
    return dimmer(lamp) + (canTint(state) ? `<div class="tints">${TINTS.map(([c, k]) => `<button type="button" data-tint="${k}" style="--c:${c}" aria-label="${k} K" data-no-i18n></button>`).join("")}</div>` : "")
      + (canColour(state) ? `<div class="tints">${HUES.map((h) => `<button type="button" data-hue="${h.join()}" style="--c:${css(hue(h), .06)}" aria-label="Colour"></button>`).join("")}</div>` : "")
      + `<div class="chips"><button type="button" class="pill" data-card-info>More details</button>${canAsk() ? `<button type="button" class="pill" data-why="${esc(card)}" data-name="${esc(lamp.name)}">Why?</button>` : ""}<button type="button" class="pill" data-card="">Close</button></div>`;
  }
  const openCard = (id) => { card = id; const lamp = lampOf(id) || blindOf(id); $("card").setAttribute("aria-label", lamp?.name || ""); paint(); };
  let roomFormPointer = null, roomFormRelease = 0, writingAt = 0;
  const roomBox = () => root.activeElement?.matches?.("#open form input") ? root.activeElement : null;
  const typing = () => sendingRoomSpeech || roomFormPointer !== null
    || performance.now() < roomFormRelease
    || Boolean(roomBox());   // an empty box counts: redrawing it would shut the keyboard before a letter is typed
  let panelOf = null, whyFilm = null;
  const drawn = {}, put = (id, html) => { if (drawn[id] === html) return false; $(id).innerHTML = drawn[id] = html; return true; };
  let holding = false;   // a slider under a finger isn't redrawn: it would be let go
  function paint() {
    if (!home || !showing) return;
    if (syncViews() && wants("closer")) void loadViews();
    if (syncKnown() && (lens === "mind" || wants("notes"))) void loadKnown();
    followSky(); followHeat();
    playing = players.length && live() && !pretend ? musicOf(hass(), players) : new Map();
    rows = toolRows();
    dress();
    stage.dataset.lens = lens;
    stage.classList.toggle("near", !!focus && !near);
    stage.classList.toggle("alert", !!alert || danger.length > 0);
    stage.classList.toggle("playing", !!replay);
    usage = meters.length && (live() || lens === "power" || focus) ? powerOf(meters, meterNow) : null;
    if (usage && !live() && lens === "power") loadHourly();
    const label = shut ? "Open" : "Close", fold = $("foldw").lastElementChild;
    if (fold._s !== label) { fold._s = label; fold.textContent = label; $("clock").setAttribute("aria-label", label); }
    const at = stamp(t), date = new Date(at).toLocaleDateString(locale(), {weekday:"long", day:"numeric", month:"long"});
    const time = clockAt(at);
    if ($("time").textContent !== time) $("time").textContent = time;
    if ($("date").textContent !== date) $("date").textContent = date;
    put("voice", headline());
    $("voice").classList.toggle("long", (said?.text || (star != null && lens === "mind" && remembered()[star]?.text) || "").length > 150);
    $("voice").hidden = !!focus && !said && !asking;
    if (put("tale", taleSays())) $("tale").hidden = !drawn.tale;
    if (put("why", why ? whySays(why, clockAt) : "")) {
      $("why").hidden = !why;
      $("why").querySelector("[data-why-over]")?.focus({preventScroll:true});   // so Escape closes it, and a keyboard starts there
      const slot = $("why").querySelector("[data-film]");
      whyFilm?.stop(); whyFilm = null;
      if (slot) slot.replaceChildren(whyFilm = film(slot.dataset.film, (path) => hass().hassUrl ? hass().hassUrl(path) : path, () => slot.remove()));
    }
    if (!holding) {
      if (put("shelf", shelf())) stills(true);
      $("open").hidden = !focus || near;
      // Keep the navigation targets mounted while live room details change.
      $("room-nav").querySelector("[data-step]").hidden = !focus || !!focus.out || !wants("closer");
      if ((panelOf !== focus || !typing()) && put("room-content", opened())) stills(true);   // words being typed here aren't wiped by a door opening
      panelOf = focus;
      put("card", cardSays()); $("card").hidden = !drawn.card;
    }
    drawOccupancy();
    put("state", live() ? app.mode() === "listen" ? "Listening" : app.mode() === "think" || asking ? "Thinking" : app.mode() === "speak" ? "Speaking" : "Tap to talk" : "");
    const sky = weather(), out = live() && Number.isFinite(sky?.attributes?.temperature) ? `${number(sky.attributes.temperature)}°` : "";
    if ($("out").textContent !== out) $("out").textContent = out;
    const wind = sky?.attributes?.wind_speed, windUnit = sky?.attributes?.wind_speed_unit;
    const validWind = live() && wants("weather") && !DOWN.includes(sky?.state) && Number.isFinite(wind) && wind >= 0 && typeof windUnit === "string" && ["m/s", "km/h", "mph", "kn", "ft/s"].includes(windUnit);
    put("wind", validWind ? line("Wind") + " " + own(number(wind, 1) + " " + windUnit) : "");
    $("wind").hidden = !validWind;
    const measured = live() && !forGuests() && usage?.rows.length;
    put("power-now", measured ? line("Measured power") + " " + own(amount(usage.total)) : "");
    $("power-now").hidden = !measured;
    energyForView();
    const dailyKnown = live() && wants("power") && !guests() && hass().user?.is_admin === true && daily?.enabled && daily.device_data_available === true
      && Number.isFinite(daily.device_total_kwh) && daily.device_total_kwh >= 0 && /^\d{2}:\d{2}$/.test(daily.up_to || "");
    put("energy-today", dailyKnown ? line("Tracked devices today") + " " + own(number(daily.device_total_kwh, 2) + " kWh") + " · " + own(daily.up_to) : "");
    $("energy-today").hidden = !dailyKnown;
    clearSky();
    const next = ahead().find((row) => row.alarm);
    put("next", live() && next ? `Alarm <span data-no-i18n>${clockAt(next.at)}</span>` : out ? "Outside" : "");
    for (const button of $("lens").children) { button.setAttribute("aria-pressed", button.dataset.lensTo === lens); const to = button.dataset.lensTo; button.hidden = to === "humidity" ? !damper() : to === "power" ? !meters.length || forGuests() : to === "more" ? !tools().length : ["watch", "mind"].includes(to) && forGuests(); }
    for (const button of $("modes").querySelectorAll("[data-quick]")) {
      const key = button.dataset.quick, state = key === "security" ? states()[list(profile().alarm)[0]] : app.sensor(key);
      button.hidden = key === "security" ? list(profile().alarm).length !== 1 : !state?.entity_id?.startsWith("switch.");
      button.setAttribute("aria-pressed", key === "security" ? /^armed/.test(state?.state || "") : state?.state === "on");
    }
    $("now").hidden = live() || tool === "day";
    if (+$("when").value !== t) $("when").value = t;
    $("when").setAttribute("aria-valuetext", time);
    drawTags();
    wake();
  }

  /* ---------- The day along the bottom ---------- */
  // only what is really set: the alarm, what Sentient has coming up, sunrise and sunset
  function ahead() {
    const end = Date.now() + AHEAD * MINUTE, sun = states()["sun.sun"]?.attributes || {}, rows = [];
    const add = (at, more) => { const when = Date.parse(at); if (when > Date.now() && when < end) rows.push({at:when, ...more}); };
    add(app.sensor("house")?.attributes?.next_alarm, {alarm:true, name:"Alarm"});
    for (const next of guests() ? [] : list(app.sensor("screen")?.attributes?.coming_up)) if (next?.what) add(next.at, {what:next.what});
    add(sun.next_rising, {name:"Sunrise"}); add(sun.next_setting, {name:"Sunset"});
    return rows.sort((a, b) => a.at - b.at);
  }
  let traced = "";
  function trace() {
    const had = !$("day").hidden, moves = (stock?.motion || []).map((row) => past?.[row.id]).filter(Boolean);
    $("day").hidden = !past || forGuests();
    if ($("day").hidden) { if (had) layout(); return; }
    const from = Date.now() - NOW * MINUTE, slots = new Array(NOW / 10).fill(0);
    for (const rows of moves) rows.forEach(([when, state], i) => {
      if (state !== "on") return;
      const a = Math.max(0, (when - from) / MINUTE), b = Math.max(a + .5, Math.min(NOW, ((rows[i + 1]?.[0] ?? Date.now()) - from) / MINUTE));
      for (let s = Math.floor(a / 10); s < slots.length && s * 10 < b; s++) slots[s] += Math.max(0, Math.min(b, s * 10 + 10) - Math.max(a, s * 10));
    });
    const top = Math.max(1, ...slots), to = ahead(), minute = (at) => NOW + (at - Date.now()) / MINUTE;
    const bars = slots.map((v, i) => { const h = v ? 3 + 21 * Math.sqrt(v / top) : 1.5; return `<rect x="${i * 10 + 2}" y="${(25 - h).toFixed(1)}" width="6" height="${h.toFixed(1)}" fill="#00fff7" opacity="${v ? .72 : .25}"/>`; }).join("");
    $("trace").setAttribute("viewBox", `0 0 ${SPAN} 26`);
    $("trace").innerHTML = `${bars}<path d="M${NOW + 6} 24.5H${SPAN}" stroke="#86b4bd" stroke-dasharray="5 9" stroke-width="1.5"/>${to.map((row) => `<rect x="${(minute(row.at) - 2).toFixed(1)}" y="4" width="4" height="20" fill="#fff"/>`).join("")}`;
    const each = W < 761 ? 360 : W < 1100 ? 240 : 120, first = new Date(from), marks = [];
    first.setMinutes(0, 0, 0); first.setHours(first.getHours() + 1);
    for (let at = first.getTime(); minute(at) < NOW - 60; at += each * MINUTE) marks.push(`<span data-no-i18n style="left:${(minute(at) / SPAN * 100).toFixed(2)}%">${clockAt(at)}</span>`);
    marks.push(`<span class="hi" style="left:${NOW / SPAN * 100}%">Now</span>`);
    let last = NOW + (W < 761 ? 160 : 60);
    for (const row of to) {   // named only where there is room for the name
      const x = minute(row.at), half = (row.what ? Math.min(28, row.what.length) * 3.4 + 24 : 46) * SPAN / Math.max(320, W);
      if (x - half < last || x + half > SPAN + 30) continue;
      last = x + half;
      marks.push(`<span class="hi" style="left:${(x / SPAN * 100).toFixed(2)}%"><i data-no-i18n>${clockAt(row.at)}</i> ${row.what ? own(row.what.slice(0, 28)) : row.name}</span>`);
    }
    const html = marks.join("");
    if (traced !== html) $("hours").innerHTML = traced = html;
    if (!had) layout();
  }

  /* ---------- Doing things ---------- */
  const fire = (what) => { try { app.holo()?.fireSynapses(what); } catch { /* the orb is only decoration here */ } };
  const send = (id, on, more = {}) => {
    const domain = id.split(".", 1)[0];
    hope(id, on ? "on" : "off", more.brightness_pct ? more.brightness_pct / 100 : waiting.get(id)?.v, more.color_temp_kelvin ? kelvin(more.color_temp_kelvin) : more.hs_color ? hue(more.hs_color) : undefined);
    Promise.resolve(hass().callService(domain, on ? "turn_on" : "turn_off", {entity_id:id, ...more})).catch(() => { waiting.delete(id); paint(); });
  };
  const flip = (id) => {
    if (!live()) return backNow();
    if (DOWN.includes(states()[id]?.state)) return app.info(id);
    send(id, stateOf(id) !== "on");
    fire(id.startsWith("light.") ? "lights" : "devices");
    if (navigator.vibrate) navigator.vibrate(15);
    paint();
  };
  /* a piece of furniture was tapped: switched, started by whatever was chosen for that, or its details when nothing can switch it */
  const press = (piece) => {
    const work = works.find((row) => row.piece === piece);
    if (!work) return;
    if (!live()) return backNow();
    const state = states()[work.id], on = isOn(work), what = tapOf(work, state?.state, state?.attributes, on);
    if (what === "on" && work.kind === "heater" && !asked("heat-" + piece)) {   // heat is asked for twice: a sleeve can brush a screen
      surely("heat-" + piece, () => {});
      return say("Tap it again to turn the heater on.", true);
    }
    if (what === "mow" && !asked("mow-" + piece)) {   // and so are blades
      surely("mow-" + piece, () => {});
      return say("Tap it again to start the mower.", true);
    }
    if (what === "on" || what === "off") { sure = null; said = said?.ours ? null : said; send(work.id, what === "on"); }
    else if (what === "play" || what === "pause") { hope(work.id, what === "play" ? "on" : "off"); call("media_player", "media_" + what, {entity_id:work.id}).catch(failed); }
    else if (what === "clean" || what === "dock") { hope(work.id, what === "clean" ? "on" : "off"); call("vacuum", what === "clean" ? "start" : "return_to_base", {entity_id:work.id}).catch(failed); }
    else if (what === "mow" || what === "park") { hope(work.id, what === "mow" ? "on" : "off"); call("lawn_mower", what === "mow" ? "start_mowing" : "dock", {entity_id:work.id}).catch(failed); }
    else if (what === "start") {
      const domain = work.start.split(".", 1)[0];
      waiting.set(work.id, {state:"on", until:Date.now() + 20000});   // a television takes its time
      Promise.resolve(hass().callService(domain, /button$/.test(domain) ? "press" : "turn_on", {entity_id:work.start})).catch(() => { waiting.delete(work.id); paint(); });
    } else if (work.kind === "tv" && !on) return say("Home Assistant can’t turn this on by itself. Choose what does in Settings, Edit house layout.", true);
    else return app.info(work.id);
    fire("devices");
    if (navigator.vibrate) navigator.vibrate(15);
    paint();
  };
  const dim = (lamp, v) => v < .02 ? send(lamp.id, false) : send(lamp.id, true, lamp.id.startsWith("light.") && !lamp.onoff ? {brightness_pct:Math.max(1, Math.round(v * 100))} : {});
  let lastTap = null;   // the room tapped last, and when
  let pendingTap = null;   // a room just tapped: a second tap steps inside instead, so its lights wait a moment for it
  const settleTap = () => { const tapped = pendingTap; pendingTap = null; if (!tapped) return; clearTimeout(tapped.timer); for (const [id, on] of tapped.lamps) send(id, on); if (lastTap?.room === tapped.room) lastTap.sent = tapped.lamps; };
  const stepIn = (room) => { near = true; nearSpin = room.f === focus?.f ? 0 : .16; focus = room; star = null; hot = null; shut = false; fire(FIRES[lens]); layout(); paint(); };
  const tapRoom = (room) => {
    if (!live()) return backNow();
    const lamps = roomStatusLamps(room).filter((lamp) => !DOWN.includes(states()[lamp.id]?.state));
    if (!lamps.length) return look(room);
    const on = lamps.some(lit);
    settleTap();
    const turn = [...new Set(lamps.filter((lamp) => lit(lamp) === on).map((lamp) => lamp.id))];
    if (wants("closer") && !near && !room.out) {
      for (const id of turn) hope(id, on ? "off" : "on");
      pendingTap = {room, lamps:turn.map((id) => [id, !on]), timer:setTimeout(settleTap, 260)};
    } else for (const id of turn) send(id, !on);
    hot = room;
    setTimeout(() => { if (hot === room) { hot = null; wake(); } }, 260);
    fire("lights"); paint();
  };
  const look = (room) => { focus = room; near = false; card = null; star = null; hot = null; if (room) shut = false; layout(); paint(); loadOccupancy(); };
  const backNow = () => { if (replay) return stopReplay(); dayAt = null; t = NOW; layout(); paint(); };
  const setLens = (to) => {
    if (replay) stopReplay();
    if (to === "more" && lens !== "more") lastView = viewNow();
    if (to !== "more" && dayAt !== null) t = NOW;
    stopPretend(); dayAt = null; tool = ""; near = false; alert = null; card = null;
    if (to === "more") loadExtras();
    choosing = false; lens = to; star = null; focus = null; fire(FIRES[to]); if (to === "mind") loadKnown(); layout(); paint();
  };
  const fold = (to = !shut) => { if (replay) { stopReplay(); to = false; } shut = to; near = false; card = null; if (shut) focus = null; layout(); paint(); };
  let quiet = 0;
  const say = (text, ours) => {
    const words = plain(text);
    said = {ours, text:text.slice(0, 600), rooms:mains.filter((room) => plain(room.name).length > 2 && words.includes(plain(room.name))).slice(0, 4)};
    clearTimeout(quiet);
    quiet = setTimeout(() => { said = null; paint(); }, clamp(text.length * 70, 7500, 40000));
    if (!ours) pointTo(said.rooms);   // the house turns to the room the answer is about
    layout(); paint();
  };
  /* words typed here go through the house's own preferred Assist pipeline, the same one a speaker uses */
  async function ask(text) {
    if (asking) return;
    if (replay) stopReplay();
    asking = true; said = null; t = NOW;
    paint();
    let stop = null, done = false, timer = 0;
    const end = (reply, ours = !reply) => { if (done) return; done = true; asking = false; clearTimeout(timer); stop?.(); if (!gone) say(reply || "No answer came back. Try again.", ours); };
    timer = setTimeout(() => end(), 90000);
    try {
      stop = await hass().connection.subscribeMessage((event) => {
        if (event.type === "intent-end") {
          const output = event.data?.intent_output || {};
          conversation = output.conversation_id || conversation;
          end(output.response?.speech?.plain?.speech || "Done.", !output.response?.speech?.plain?.speech);
        } else if (event.type === "error") end(event.data?.message);
        else if (event.type === "run-end") end();
      }, {type:"assist_pipeline/run", start_stage:"intent", end_stage:"intent", input:{text}, ...(conversation && {conversation_id:conversation})});
      if (done) stop?.();
    } catch { end(); }
  }

  /* ---------- Fingers ---------- */
  let aim = null, held = 0, heldFired = false, rest = 0, closing = false;
  // with a pop-up open over the house, the first tap outside only closes it
  root.addEventListener("pointerdown", (event) => {
    closing = app.closeDrawer();
    if (!$("look-menu").hidden && !event.target.closest?.("#look-menu, #looks")) { lookMenu(false); closing = true; }
    if (!$("find-menu").hidden && !event.target.closest?.("#find-menu, #finds")) { findMenu(false); closing = true; }
    if (idling) { idling = false; closing = true; layout(); paint(); }   // nobody was here: the first touch only wakes it
    if (card && !event.target.closest?.("#card")) { card = null; closing = true; paint(); }
    if (why && !event.target.closest?.("#why")) { closing = true; whyOver(); }
    if (alert) alert = null;   // somebody is here now, so it stays where it is
    if (closing) event.stopPropagation();
  }, true);
  // a finger that passed over something on its way isn't a tap on it
  let from = null, slid = false;
  root.addEventListener("pointerdown", (event) => { from = [event.clientX, event.clientY]; slid = false; }, true);
  root.addEventListener("pointermove", (event) => { if (from && !slid && Math.hypot(event.clientX - from[0], event.clientY - from[1]) > 14) { slid = true; clearTimeout(held); } }, true);
  root.addEventListener("click", (event) => { if (slid && event.target.closest?.(".tag, #shelf [data-row]") && event.detail) { event.stopPropagation(); event.preventDefault(); } slid = false; from = null; }, true);
  root.addEventListener("click", (event) => { if (closing) { closing = false; event.stopPropagation(); event.preventDefault(); } }, true);
  root.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (heldFired) { heldFired = false; return; }
    const x = button.dataset;
    if ("leave" in x) app.leave();
    else if ("why" in x) askWhy({entity:x.why, at:x.at, said:x.said, title:x.name});
    else if ("whyOver" in x) whyOver();
    else if (x.tellOf) tell(x.tellOf);
    else if (x.tellTo) story.go(+x.tellTo);
    else if ("tell" in x) tellKey(x.tell);
    else if (button.id === "talk") app.talk();
    else if (button.id === "looks") { findMenu(false); lookMenu($("look-menu").hidden); }
    else if (button.id === "finds") { lookMenu(false); findMenu($("find-menu").hidden); }
    else if (button.id === "safety") openToolFor(safetyTool());
    else if (x.styleTo) choose({style:x.styleTo});
    else if (x.set) choose({[x.set]:x.value});
    else if (x.show) choose({[x.show]:!chosen[x.show]});
    else if ("gardens" in x) { const yards = mains.filter((room) => room.out); look(yards.find((room) => !inFront(home, room)) || yards[0]); }
    else if (x.found) flyTo(found[+x.found]);
    else if (x.floorTo) { floorShown = x.floorTo === "all" ? null : +x.floorTo; layout(); paint(); }
    else if ("fold" in x) fold();
    else if (button.id === "clock") fold();
    else if (button.id === "now") backNow();
    else if (x.lensTo) setLens(x.lensTo);
    else if (x.quick) app.quick(x.quick);
    else if (x.flip) flip(x.flip);
    else if (x.press) press(x.press);
    else if (x.equipment && states()[x.equipment] && !forGuests() && live()) app.info(x.equipment);
    else if ("tool" in x) { if (!x.tool && forGuests()) setLens("light"); else openTool(x.tool); }
    else if (x.row) { if (rows[+x.row]) sortRow(rows[+x.row]); }
    else if ("sortAll" in x) surely("all", () => { for (const row of rows.filter((one) => one.can && one.kind !== "open")) sortRow(row); });
    else if ("pretend" in x) { const row = list(extras.routines)[+x.pretend]; if (x.pretend && row) tryOut(row); else { stopPretend(); paint(); } }
    else if ("carry" in x) { if (pretend) surely("carry", carryOut); }
    else if (x.view) { if (mayEditViews() && views[+x.view]) showView(views[+x.view]); }
    else if (x.forget) { if (mayEditViews()) { views.splice(+x.forget, 1); keepViews(); } }
    else if ("keep" in x) { if (mayEditViews() && views.length < 8) { const view = lastView || {...viewNow(), lens:"light"}; views.push({...view, name:nameView(view)}); keepViews(); } }
    else if (x.mood) setMood(focus, x.mood);
    else if ("roomOff" in x) { for (const lamp of lampsIn(focus).filter(lit)) send(lamp.id, false); paint(); }
    else if (x.scene) { call("scene", "turn_on", {entity_id:x.scene}).catch(failed); fire("lights"); }
    else if (x.soundTo) { if (playing.has(focus?.id)) moveMusic(playing.get(focus.id), roomOf(x.soundTo)); }
    else if (x.bring) { if (playing.has(x.bring)) moveMusic(playing.get(x.bring), focus); }
    else if (x.sound) { const state = states()[x.sound], what = speakerTap(state?.state,state?.attributes);
      if (what === "info") return app.info(x.sound);
      call("media_player", "media_" + what, {entity_id:x.sound}).catch(failed); fire("media"); }
    else if (x.unpin && !guests() && knownKey === viewScope()) {
      const key = knownKey, epoch = knownEpoch;
      surely("n-" + x.unpin, () => {
        if (viewScope() !== key || knownEpoch !== epoch) return;
        hass().callWS({type:"sentient/house/note/remove", note:x.unpin}).then(() => {
          if (gone || viewScope() !== key || knownEpoch !== epoch) return;
          known = known.filter((item) => item.id !== x.unpin); settleKnown(); paint();
        }, failed);
      });
    }
    else if ("step" in x) { if (focus) stepIn(focus); }
    else if ("stepBack" in x) { near = false; layout(); paint(); }
    else if (x.move) moveBlind(x.cover, x.move);
    else if ("card" in x) { if (x.card) openCard(x.card); else { card = null; paint(); } }
    else if ("cardInfo" in x) { const id = card; card = null; paint(); app.info(id); }
    else if (x.tint) { const more = states()[card]?.attributes || {}; send(card, true, {color_temp_kelvin:clamp(+x.tint, more.min_color_temp_kelvin || 2000, more.max_color_temp_kelvin || 6500)}); fire("lights"); paint(); }
    else if (x.hue) { send(card, true, {hs_color:x.hue.split(",").map(Number)}); fire("lights"); paint(); }
    else if (x.replay) { const visit = visits.find((row) => String(row.from) === x.replay); if (visit) play(visit); }
    else if ("visits" in x) { choosing = !choosing; paint(); }
    else if (x.look) look(roomOf(x.look));
    else if ("back" in x) look(null);
    else if (x.star) { star = star === +x.star ? null : +x.star; if (star != null) fire("ai"); paint(); }
    else if (x.camera) { if (why) whyOver(); app.cameras(x.camera); }
    else if (x.info) app.info(x.info);
    else if ("allOff" in x) { for (const lamp of [...home.lamps, ...home.looseLamps].filter(lit)) send(lamp.id, false); fire("lights"); paint(); }
  });
  function tellKey(key) {
    const told = story.now;
    if (!told) return tell(key);
    if (key === "close") stopReplay();
    else if (key === "again") story.go(0);
    else if (key === "back" || key === "next") story.step(key === "back" ? -1 : 1);
    else if (key === "pause") story.pause();
    else if (key === "sound") story.sound();
    else if (key === "why" && told.moments[told.i]) { const m = told.moments[told.i]; story.pause(true); why = {title:shown?.name || "", row:m, live:false}; playingFilm?.rest(true); layout(); paint(); }   // the whole of it is already here
  }
  root.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !why && !replay?.tale) return;
    event.stopPropagation();
    if (why) whyOver(); else stopReplay();
  });
  function setMood(room, key) {
    const mood = MOODS.find((row) => row[0] === key);
    for (const id of new Set(roomStatusLamps(room).map((lamp) => lamp.id))) {
      const state = states()[id];
      if (DOWN.includes(state?.state)) continue;
      const {on, ...more} = id.startsWith("light.") ? moodFor(state, mood) : {on:mood[2] > .3};
      if (on || lit({id})) send(id, on, more);
    }
    fire("lights"); paint();
  }
  // A live state update between pointerdown and the native submit click
  // must not replace the room form (especially when focus moves to Send).
  /* A phone or tablet keyboard takes the bottom half of the screen, where the room's boxes are. While one is being
     written in it moves to the top, with only the room's name above it. */
  root.addEventListener("focusin", () => {
    if (!roomBox() || !matchMedia("(pointer:coarse)").matches) return;
    writingAt = V;
    stage.classList.add("writing");
    $("open").scrollTop = 0;
  });
  root.addEventListener("focusout", () => setTimeout(() => {
    if (gone || roomBox()) return;
    stage.classList.remove("writing");
    paint();   // whatever changed while it was being written in
  }, 350));    // not at once: the press that took the focus away has to land first
  root.addEventListener("pointerdown", (event) => {
    const box = roomBox();
    if (box && event.target.closest?.("#open form button")) event.preventDefault();   // Send keeps the box, so nothing moves under the finger
    else if (box && !event.target.closest?.("#open form")) box.blur();
    roomFormPointer = event.target.closest?.("#open form") ? event.pointerId : null;
    roomFormRelease = 0;
  }, true);
  for (const type of ["pointerup", "pointercancel", "pointerleave"]) root.addEventListener(type, (event) => {
    if (roomFormPointer !== event.pointerId) return;
    roomFormPointer = null;
    roomFormRelease = type === "pointerup" ? performance.now() + 350 : 0;
  }, true);
  root.addEventListener("submit", (event) => {
    const form = event.target;
    if (!("say" in form.dataset || "pin" in form.dataset)) return;
    event.preventDefault();
    const input = form.querySelector("input"), text = input?.value.trim(), room = focus;
    if (!room || !text) return;
    if ("say" in form.dataset) {
      if (sendingRoomSpeech) return;
      if (!live() || guests() || !wants("talk") || room.out || !room.area || room.area !== form.dataset.area || !voicesIn(room).length) {
        say("Speaker delivery wasn't confirmed.", true);
        return;
      }
      sendingRoomSpeech = true;
      form.querySelector("button").disabled = true;
      input.value = ""; input.blur();
      // The response distinguishes service acceptance from audible playback.
      // No retries or fallback to another room on a failed/timed-out request.
      hass().callWS({type:"sentient/house/say", area:room.area, text}).then((reply) => {
        if (gone) return;
        say(reply?.spoken === true && list(reply.speakers).length === 1
          ? "The speaker accepted the announcement. Playback wasn't verified."
          : ["room_quiet", "quiet_hours", "hushed"].includes(reply?.reason)
            ? "Held back for quiet hours"
            : reply?.reason === "no_speaker" ? "No usable speech destination"
            : reply?.reason === "delivery_timeout" ? "The speaker request timed out. I couldn't confirm playback, and I haven't retried it."
            : "Speaker delivery wasn't confirmed.", true);
      }, () => { if (!gone) say("Speaker delivery wasn't confirmed.", true); })
        .finally(() => {
          sendingRoomSpeech = false;
          form.querySelector("button").disabled = false;
          if (!gone) paint();
        });
      return;
    }
    input.value = ""; input.blur();
    const key = viewScope(), epoch = knownEpoch;
    if (guests() || knownKey !== key) return;
    hass().callWS({type:"sentient/house/note", text, room:room.id, ...(room.area && {area:room.area})}).then(({note:item}) => {
      if (gone || viewScope() !== key || knownKey !== key || knownEpoch !== epoch) return;
      known.unshift(item); settleKnown(); paint();
    }, failed);
  });
  /* music is slid from the room it is in to another one */
  let carried = null;
  $("tags").addEventListener("pointerdown", (event) => {
    const button = event.target.closest("[data-sound],[data-press]"), work = button?.dataset.press && works.find((one) => one.piece === button.dataset.press && one.kind === "speaker");
    const from = button && !focus && live() && (button.dataset.sound ? [...playing.values()].find((row) => row.id === button.dataset.sound) : work && playing.get(work.room));
    if (!from) return;
    carried = {from, x:event.clientX, y:event.clientY, button};
    button.setPointerCapture(event.pointerId);
  });
  $("tags").addEventListener("pointermove", (event) => {
    if (!carried || !carried.moved && Math.hypot(event.clientX - carried.x, event.clientY - carried.y) < 12) return;
    if (!carried.moved) { carried.moved = true; clearTimeout(held); $("ghost").innerHTML = picture("music"); $("ghost").hidden = false; }
    const p = at(event), room = under(p);
    $("ghost").style.transform = `translate(${p[0]}px,${p[1]}px) translate(-50%,-120%)`;
    if (hot !== room) { hot = room; wake(); }
  });
  const drop = (event) => {
    const was = carried;
    carried = null;
    if (!was?.moved) return;
    $("ghost").hidden = true; hot = null; heldFired = true;   // the click that follows isn't a tap
    setTimeout(() => { heldFired = false; }, 60);
    const room = event.type === "pointerup" && under(at(event));
    if (room) moveMusic(was.from, room); else wake();
  };
  for (const type of ["pointerup", "pointercancel"]) $("tags").addEventListener(type, drop);
  // press and hold a lamp for its colours, or a thing for Home Assistant's own details
  root.addEventListener("pointerdown", (event) => {
    heldFired = false; clearTimeout(held);
    const over = event.target.closest?.("[data-flip],[data-press]")?.dataset, id = over?.flip || works.find((work) => work.piece === over?.press)?.id;
    if (id) held = setTimeout(() => { heldFired = true; if (navigator.vibrate) navigator.vibrate(30); if (wants("moods") && live() && id.startsWith("light.") && lampOf(id) && !DOWN.includes(states()[id]?.state)) openCard(id); else app.info(id); }, 550);
  });
  for (const type of ["pointerup", "pointercancel", "pointerleave"]) root.addEventListener(type, () => clearTimeout(held));
  root.addEventListener("input", (event) => {
    const input = event.target;
    if (input.dataset.dim) {
      holding = true;
      const lamp = lampOf(input.dataset.dim), v = input.value / 100, box = input.parentNode;
      hope(lamp.id, v > .01 ? "on" : "off", v);
      box.style.setProperty("--v", input.value + "%");
      box.querySelector("b").textContent = v > .01 ? lamp.onoff ? "On" : input.value + "%" : "Off";
      wake();
    } else if (input.dataset.volume) holding = true;
    else if (input.dataset.coverSet || input.dataset.coverTilt) {
      holding = true;
      input.parentNode.style.setProperty("--v", input.value + "%");
      input.parentNode.querySelector("b").textContent = input.value + "%";
    }
    else if (input.id === "target") {
      holding = true;
      aim = +input.value;
      const share = (aim - input.min) / (input.max - input.min), left = parseFloat(input.style.left) + share * parseFloat(input.style.width);
      input.nextSibling.style.left = left + "%";
      input.nextSibling.lastElementChild.textContent = number(aim) + "°";
      $("mark").setAttribute("x", left * 10 - 2.5);
    } else if (input.id === "when") {
      if (replay) stopReplay();
      dayAt = null; stopPretend();
      const v = Math.min(NOW, +input.value);
      t = v > NOW - 4 ? NOW : v;
      input.value = t;
      said = null;
      if (focus) { focus = null; layout(); }
      paint();
    }
  });
  root.addEventListener("change", (event) => {
    const input = event.target;
    holding = false;
    if (input.dataset.coverSet) moveBlind(input.dataset.coverSet, "set", +input.value);
    else if (input.dataset.coverTilt) moveBlind(input.dataset.coverTilt, "tilt", +input.value);
    else if (input.dataset.dim) { dim(lampOf(input.dataset.dim), input.value / 100); fire("lights"); }
    else if (input.dataset.volume) call("media_player", "volume_set", {entity_id:input.dataset.volume, volume_level:input.value / 100}).catch(failed);
    else if (input.id === "target") {
      const heating = thermostat();
      if (heating) hass().callService("climate", "set_temperature", {entity_id:heating.id, temperature:+input.value});
      setTimeout(() => { aim = null; paint(); }, 4000);
      fire("climate");
    } else return;
    paint();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { if (card) { card = null; paint(); } else if (near) { near = false; layout(); paint(); } else if (focus) look(null); }
    event.stopPropagation();   // Home Assistant's own one-letter shortcuts aren't for words being typed here
  });
  // A press in the house stops here. A dashboard card around it (custom:button-card) cancels every click and finger lift
  // that reaches it, and a cancelled click never sends a form: neither Enter nor the button did anything.
  for (const type of ["click", "mousedown", "touchstart", "touchend"]) root.addEventListener(type, (event) => event.stopPropagation(), {passive:true});
  $("ask").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $("q").value.trim();
    if (!text) return $("q").focus();
    $("q").value = ""; $("q").blur();
    if (!whereIs(text)) ask(text);
  });

  /* touching the model: tap a room for its lights, slide along it to dim them; shut, drag to turn it and tap to open it */
  const ray = new T.Raycaster(), inverse = new T.Matrix4(), line3 = new T.Ray(), plane = new T.Plane(new T.Vector3(0, 1, 0), -.15);
  let grab = null;
  const at = (event) => { const b = canvas.getBoundingClientRect(); return [(event.clientX - b.left) / b.width * W, (event.clientY - b.top) / b.height * V]; };
  const inBox = ([x, y]) => x > shutBox[0] && x < shutBox[2] && y > shutBox[1] && y < shutBox[3];
  function under([x, y]) {
    ray.setFromCamera(new T.Vector2(x / W * 2 - 1, 1 - y / V * 2), cam);
    for (const F of FL) {
      if (F.c.d < .5) continue;
      F.group.updateMatrixWorld();
      line3.copy(ray.ray).applyMatrix4(inverse.copy(F.group.matrixWorld).invert());
      const inclined=gardens()&&F.ground.yards.some(yard=>yard.slope);
      for (const height of [.15, .6, 1, ...(gardens()&&!inclined ? F.ground.yards.filter((yard) => yard.up).map((yard) => yard.up) : [])]) {
        plane.constant = -height;
        const p = line3.intersectPlane(plane, new T.Vector3()), room = p && [...F.inside, ...(gardens()&&!inclined ? F.rooms : [])].find((q) => holds(q, p.x, p.z));
        if (room) return partOf(home, room);
      }
      if(inclined){
        const hit=surfaceRayHit(F.ground,line3.origin.toArray(),line3.direction.toArray());
        if(hit)return partOf(home,hit.room);
      }
    }
    return null;
  }
  /* the working piece under a finger, in the room that is open */
  function pieceUnder([x, y]) {
    if (!focus) return null;
    const F = FL[focus.f];
    ray.setFromCamera(new T.Vector2(x / W * 2 - 1, 1 - y / V * 2), cam);
    F.group.updateMatrixWorld();
    line3.copy(ray.ray).applyMatrix4(inverse.copy(F.group.matrixWorld).invert());
    const lifts = [...new Set([0, ...works.filter((row) => row.room === focus.id).map((row) => pieces.get(row.piece).lift || 0)])];
    for (const height of lifts.flatMap((up) => [1, .7, .4, .1].map((y) => y + up))) {
      plane.constant = -height;
      const p = line3.intersectPlane(plane, new T.Vector3()), work = p && works.find((row) => {
        if (row.room !== focus.id) return false;
        const [a, b, c, d] = pieces.get(row.piece).r;
        return p.x > a - .1 && p.x < c + .1 && p.z > b - .1 && p.z < d + .1;
      });
      if (work) return work.piece;
    }
    return null;
  }
  /* the blind or the garage door under a finger, in the room that is open */
  function blindUnder(p) {
    if (!focus) return "";
    const F = FL[focus.f], on = F.openings.filter((o) => o.cover && whole(o.room) === focus);
    if (!on.length) return "";
    ray.setFromCamera(new T.Vector2(p[0] / W * 2 - 1, 1 - p[1] / V * 2), cam);
    F.group.updateMatrixWorld();
    line3.copy(ray.ray).applyMatrix4(inverse.copy(F.group.matrixWorld).invert());
    return on.find((o) => {
      const [x, z] = [o.k - o.out[0] * .085, o.k - o.out[1] * .085];
      wallBox.min.set(o.ns ? o.a : x - .06, o.door ? 0 : .66, o.ns ? z - .06 : o.a); wallBox.max.set(o.ns ? o.b : x + .06, 1.32, o.ns ? z + .06 : o.b);
      return line3.intersectBox(wallBox, v3) !== null;
    })?.cover || "";
  }
  canvas.addEventListener("pointerdown", (event) => {
    const p = at(event);
    if (replay && !replay.tale) { stopReplay(); return; }
    if (shut && !inBox(p)) return;
    canvas.setPointerCapture(event.pointerId);
    if (replay?.tale && !shut) return story.pause();
    grab = shut ? {turn:true, x:p[0], from:spin} : near ? {inside:true, x:p[0], y:p[1], from:nearSpin, room:under(p), piece:pieceUnder(p), blind:blindUnder(p)} : {room:under(p), piece:pieceUnder(p), blind:blindUnder(p), x:p[0], y:p[1], since:event.timeStamp, touch:event.pointerType !== "mouse"};
    if (grab.room) { hot = grab.room; wake(); }
  });
  canvas.addEventListener("pointermove", (event) => {
    const p = at(event);
    if (!grab) {
      if (event.pointerType !== "mouse") return;
      const room = shut || focus ? null : under(p);
      canvas.style.cursor = shut ? inBox(p) ? "pointer" : "" : room ? "pointer" : "";
      if (room !== hot) { hot = room; wake(); }
      return;
    }
    const dx = p[0] - grab.x;
    if (grab.inside) {
      if (Math.hypot(dx, p[1] - grab.y) > 10) grab.moved = turning = true;
      if (grab.moved) { nearSpin = grab.from + dx / 200; layout(); }
      return;
    }
    if (grab.turn) {
      if (Math.abs(dx) > 8) grab.moved = turning = true;
      if (grab.moved) { spin = grab.from + dx / 160; layout(); }
      return;
    }
    /* a finger passing over isn't a tap, whichever way it goes: only one that rested on the room first, then slid sideways, dims its lights */
    if (!grab.moved && Math.hypot(dx, p[1] - grab.y) > 10) { grab.moved = true; grab.passing = grab.touch && event.timeStamp - grab.since < REST || Math.abs(dx) < Math.abs(p[1] - grab.y); if (grab.passing) { hot = null; wake(); } }
    if (!grab.moved || grab.passing || !grab.room || !live() || tool === "technical") return;
    grab.lamps ??= roomStatusLamps(grab.room).filter((lamp) => !lamp.onoff && !DOWN.includes(states()[lamp.id]?.state)).map((lamp) => [lamp, lampNow(lamp).v]);
    for (const row of grab.lamps) { row[2] = clamp(row[1] + dx / 260, 0, 1); hope(row[0].id, row[2] > .02 ? "on" : "off", row[2]); }
    paint();
  });
  const REST = 220;   // milliseconds
  const letGo = (tapped, at = 0) => {
    const g = grab;
    grab = null; turning = false; hot = null;
    wake();
    if (!g || !tapped) return;
    if (g.turn) { if (!g.moved) { if (replay?.tale) story.pause(); else fold(false); } return; }
    if (g.inside && g.moved) return;
    if (g.moved) { for (const [lamp, , v] of g.lamps || []) if (v !== undefined) dim(lamp, v); return; }
    const before = lastTap;
    lastTap = {room:g.room, at};
    if (g.room && before?.room === g.room && at - before.at < 420 && wants("closer") && live() && !near && !g.room.out) {   // tapped twice: its lights stay as they were, and the house steps inside
      if (pendingTap) { clearTimeout(pendingTap.timer); for (const [id] of pendingTap.lamps) waiting.delete(id); pendingTap = null; }
      else for (const [id, on] of before.sent || []) send(id, !on);   // a slow screen had already switched them
      lastTap = null;
      return stepIn(g.room);
    }
    if (g.blind) return openCard(g.blind);
    if (g.piece) return press(g.piece);
    if (g.room && focus) { if (g.room === focus) tapRoom(focus); else look(null); }
    else if (g.room) { if (lens === "light") tapRoom(g.room); else look(g.room); }
    else if (focus) look(null);
  };
  canvas.addEventListener("pointerup", (event) => letGo(true, event.timeStamp));
  canvas.addEventListener("pointercancel", () => letGo(false));

  /* ---------- Running ---------- */
  let showing = false, gone = false, raf = 0, houseAt = 0, orbAt = 0, stale = 0, paintedAt = 0, minuteNow = 0, broken = false;
  const lively = () => strollers.size || crowd.last || replay || walk || idling || dayAt !== null || pointing || alert || playing.size || leaks.length || danger.length || lens === "more" && tool === "exit" || (shut || gardens()) && outside() || (lens === "power" && usage?.total >= 5) || works.some((work) => (work.k || isOn(work)) && !STEADY.includes(work.kind)) || raining() || openNow().length || said || lens === "mind" || mains.some((room) => (moved(room) ?? 99) < 12);
  let idle = false, idleAt = 0;
  const sampleDensity = sharpness.probe();
  function loop(now) {
    raf = requestAnimationFrame(loop);
    if (document.hidden || !W) return;
    if (sampleDensity.observe(now)) size();
    if (!baked) { baked = bake(9); wake(); } else castSun(9);
    if (stale && now - paintedAt > 200) { stale = 0; paintedAt = now; paint(); }
    if (now - idleAt > 500) {
      idleAt = now;
      idle = !lively();
      if (alert && Date.now() > alert.until) alertOver();
      if (pointing && Date.now() > pointing.until) { pointing = null; wake(); }
      if (justSaid && Date.now() > justSaid.until) { justSaid = null; stale = 1; }
      for (const [id, ask] of waiting) if (Date.now() > ask.until) { waiting.delete(id); stale = 1; }
      if (lens === "watch" || focus?.cameras.length) stills();
      if (home) { followSun(); loadPictures(); }
      const minute = Math.floor(Date.now() / MINUTE);
      if (minute !== minuteNow) {
        if (minuteNow) { if (minute % 5 === 0) trace(); loadPast(); cameHome(); }
        minuteNow = minute; stale = 1;
      }
    }
    if (now - houseAt >= (idling ? 50 : dirty ? 14 : idle ? 1e9 : 48)) {
      const dt = Math.min(.1, (now - houseAt) / 1000 || .016);
      houseAt = now;
      if (dirty) dirty--;
      frame(dt);
    }
    if (now - orbAt > 31) {
      orbAt = now;
      borrowOrb();
      sharpenOrb();
      if (holo) try { holo.render({mode:mode(), boot:1, activity:app.busy(), heldSynapses:app.held()}); } catch { app.orbFailed(); holo = null; }
    }
  }
  const resize = new ResizeObserver(size);
  const poke = () => {
    touchedAt = Date.now();
    clearTimeout(rest);
    if (showing) rest = setTimeout(() => {
      if (danger.length || root.activeElement?.closest?.("form") || replay?.tale && !story.now.paused && story.now.i < story.now.moments.length) return poke();
      if (replay) stopReplay();
      stopPretend(); dayAt = null; t = NOW; said = null; why = walk = null; choosing = false; tool = "";
      if (lens === "more") lens = "light";
      idling = wants("idle");
      floorShown = null; lookMenu(false);
      fold(true);
    }, 120000);
  };   // left alone, it closes itself up
  for (const type of ["pointerdown", "keydown", "input"]) root.addEventListener(type, poke, true);
  canvas.addEventListener("webglcontextlost", (event) => { event.preventDefault(); broken = true; $("broken").hidden = false; });
  canvas.addEventListener("webglcontextrestored", () => { broken = false; $("broken").hidden = true; homeKey = ""; api.refresh(); });

  /* what this view shows: anything else changing draws nothing */
  function note() {
    const p = profile(), cameras = list(p.cameras);
    minded = new Set([...watched(), ...home.looseLamps.map((row) => row.id), ...home.looseThings.map((row) => row.id), ...mains.flatMap((room) => room.temps),
      ...list(p.climate), ...works.map((work) => work.id), ...cameras, ...cameras.map(personSensor), ...list(p.alarm), ...list(p.speakers), ...Object.values(p.sensors || {}).filter(Boolean), ...players.map((player) => player.id), ...bells, "sun.sun"]);
    people = Object.keys(states()).filter((id) => id.startsWith("person."));
    alarms = Object.keys(states()).filter((id) => id.startsWith("binary_sensor.") && ["smoke", "gas", "carbon_monoxide", "moisture"].includes(states()[id].attributes?.device_class));
  }
  let alarms = [], asGuests = false;

  /* "Where is the vacuum?" asked of a speaker: this is the nearest screen, so the house goes there (where_is.py) */
  const pointedOut = ({detail}) => {
    const row = findable().find((one) => one.id === detail?.entity) || findable().find((one) => !one.id && plainly(one.name) === plainly(detail?.room || ""));
    if (!row) return;
    flyTo(row);
    if (row.where) say(`${row.name}: ${row.where}`);
  };

  const api = {
    el,
    get showing() { return showing; },
    show() {
      if (showing || gone) return;
      showing = true;
      window.addEventListener("sentient-find", pointedOut);
      sampleDensity.reset();
      resize.observe(stage);
      size();
      api.refresh();
      raf = requestAnimationFrame(loop);
      setTimeout(loadPast, 900);
      setTimeout(() => { if (showing) cameHome(); }, 1500);
      if (lens === "mind" || wants("notes")) loadKnown();
      if (wants("closer")) loadViews();
      hearPeople();
      poke();
    },
    hide() {
      if (!showing) return;
      showing = false;
      window.removeEventListener("sentient-find", pointedOut);
      pastRequest = null; pastLoading = false;
      if (viewsRequest) { viewsRequest = null; viewsAt = 0; }
      if (knownRequest) { knownRequest = null; knownAt = 0; }
      if (dailyRequest) { dailyRequest = null; dailyAt = 0; }
      hearPeople();
      occupancyRead = occupancyResult = null;
      cancelAnimationFrame(raf);
      clearTimeout(rest);
      settleTap();
      if (replay?.tale) stopReplay();   // nothing is told to a page nobody sees
      clearTimeout(arriving);
      whyFilm?.stop(); whyFilm = null; why = walk = null;
      idling = false; alert = null; card = null;
      resize.disconnect();
      returnOrb();
    },
    /* the rooms, the plan or the entities changed: put the house together again, but only if something in it is different */
    refresh() {
      if (!showing) return;
      const next = inventory(hass(), profile()), made = houseOf(hass(), next, app.plan());
      asGuests = forGuests();
      if (asGuests) onlyForGuests(made);
      if (!wants("blinds")) {   // switched off: none is drawn, read or moved, and a garage door goes by its contact sensor alone
        made.openings = made.openings.map(({blind, cover, shade, ...row}) => row);
        made.contacts = made.contacts.filter((contact) => !contact.cover);
      }
      stock = next;
      links = wants("working") ? linksOf(hass(), next, made, runs()) : [];
      const measured = wants("power") && !asGuests ? metersOf(hass(), made) : [];
      standLinks(made);
      const key = JSON.stringify([made, asGuests]);
      bells = wants("points") && !asGuests ? findBells() : [];
      if (key === homeKey) { hearPeople(); meters = measured; settleWorks(); settlePlayers(); mindDanger(); if (lens === "power" && !meters.length) lens = "light"; note(); refreshPast(); return paint(); }
      const was = focus?.id, first = !homeKey;
      homeKey = key;
      if (replay?.tale) stopReplay();
      why = walk = null; welcome = null;
      replay = null; meters = measured; visitsAt = hourlyAt = 0;
      home = squeeze(made);
      for (const room of home.rooms) for (const side of ["floor", "walls"]) if (room[side]) room[side] = {...room[side]};
      pretend = null; pointing = null; alert = null; card = null; tool = ""; near = false; dayAt = null; danger = [];
      mains = home.rooms.filter((room) => !room.of);
      focus = mains.find((room) => room.id === was) || null;
      hot = null;
      for (const node of tags.values()) node.remove();
      tags.clear();
      settleWorks(); settlePlayers();
      routes = wants("safety") ? waysOut(home) : [];
      if (lens === "humidity" && !damper() || lens === "power" && !meters.length || lens === "more" && !tools().length || asGuests && !["light", "warmth", "humidity"].includes(lens)) lens = "light";
      note(); hangPhotos();
      build(); dress(); settleKnown(); refreshPast(); layout();
      strollers.again(); hearPeople();
      if (first) orbNow = {...orb};
      for (const F of FL) Object.assign(F.c, F.g, first && {d:0});
      if (first && wants("notes") && !asGuests) loadKnown();
      paint();
      mindDanger();
    },
    /* new states: remembered for the strip, and drawn at the next chance */
    changed(before, after) {
      if (!home || !showing) return;
      if (asGuests !== forGuests()) return api.refresh();
      if (alarms.some((id) => before[id]?.state !== after[id]?.state)) mindDanger();
      watchDoors(before, after); heard(); hearPeople();
      if (people.some((id) => after[id]?.state === "home" && before[id] && before[id].state !== "home")) { clearTimeout(arriving); arriving = setTimeout(() => { if (showing) cameHome(); }, 8000); }   // once Home Assistant has written it down
      // Weather is drawn even when the configured weather entity isn't among the rooms' devices.
      // Resolve it from the current profile, since a profile update can change it without rebuilding the house.
      const weatherId = list(profile().weather)[0];
      const weatherChanged = live() && wants("weather") && weatherId && before[weatherId] !== after[weatherId];
      if (!weatherChanged && ![...minded, ...alarms].some((id) => before[id] !== after[id]) && !((live() || lens === "power" || focus) && meters.some(({id}) => before[id] !== after[id]))) return;
      for (const id of waiting.keys()) if (before[id] !== after[id]) waiting.delete(id);
      if (past) for (const id of Object.keys(past)) if (before[id]?.state !== after[id]?.state && after[id]) past[id].push([Date.now(), after[id].state]);
      stale = 1;
    },
    dispose() {
      api.hide();
      gone = true;
      clearTimeout(quiet);
      FL.splice(0).forEach(free);
      clearTimeout(hung); clearTimeout(pendingTap?.timer);
      for (const one of [beam, air]) { one.mesh.geometry.dispose(); one.mesh.material.dispose(); }
      sheetMap?.dispose();
      gl.dispose();
      gl.forceContextLoss();
      el.remove();
    },
    /* for the page checks: what is showing and where */
    inspect() {
      const onScreen = (F, points) => {
        F.group.updateMatrixWorld();
        const q = points.map((p) => new T.Vector3(...p).applyMatrix4(F.group.matrixWorld).project(cam)).map((v) => [(v.x + 1) / 2 * W, (1 - v.y) / 2 * V]);
        return [Math.min(...q.map((p) => p[0])), Math.min(...q.map((p) => p[1])), Math.max(...q.map((p) => p[0])), Math.max(...q.map((p) => p[1]))];
      };
      return {tool, visibleFloors:FL.filter((F) => F.group.visible && F.c.d > .5).map((F) => F.f), rows:rows.map((row) => ({id:row.id, name:row.name, kind:row.kind, room:row.room})), near, nearSpin, spin, idling, alert:alert && {name:alert.name, camera:alert.camera}, pointing:pointing?.rooms.map((room) => room.name) || null, pretend:pretend?.row.name || null, card,
        players:players.map((player) => [player.id, player.room]), playing:[...playing].map(([room, row]) => [room, row.id]), sky, season, leaks:leaks.map((row) => row.id), danger:danger.map((row) => row.id), routes:routes.length, views:views.map((view) => view.name), guests:asGuests,
        photos:[...photos.values()].filter((one) => one.ready).length, shut, lens, focus:focus?.name || null, gardens:uni.uOut.value > .5, live:live(), cut, baked, broken, day:!$("day").hidden, asking, rooms:mains.map((room) => room.name),
        works:works.map((work) => ({piece:work.piece, kind:work.kind, id:work.id, on:isOn(work), k:work.k})), power:usage && {total:usage.total, rooms:Object.fromEntries(usage.rooms)}, meters:meters.length,
        laid:FL.flatMap((F) => F.pictures).filter((one) => one.on.value > .5).map((one) => one.camera.id), visits:visits.length, replay:replay && !replay.tale && {at:replay.at, step:replay.step, end:replay.reel.end},
        why:why && {title:why.title, loading:Boolean(why.loading), film:whyFilm?.dataset.event || null}, walk:walk && walk.way, passed:walk && walk.marks, standing:lens === "watch" ? [...new Set(eyes().map(([, view]) => view.camera.id))].filter(stands) : [], welcome:Boolean(welcome), film:playingFilm?.dataset.event || null,
        story:story.now && {i:story.now.i, n:story.now.moments.length, period:story.now.period, paused:story.now.paused, sound:story.now.sound, speaking:story.now.speaking, camera:shown?.camera || null},
        sun:{...sunNow, done:Boolean(sunDir?.done), rooms:sunlit().map((room) => room.name)}, swing:FL.flatMap((F) => F.openings).filter((o) => o.sensor).map((o) => [o.sensor, o.swing ?? null]), lamps:home.lamps.length, things:home.things.length,
        blinds:FL.flatMap((F) => F.openings).filter((o) => o.blind || isGarage(o)).map((o) => ({id:o.id, kind:o.blind || "garage", cover:o.cover || null, shut:o.shut ?? null, tilt:o.tilt ?? null})), slats:FL.reduce((n, F) => n + F.slats.count, 0),
        drawnOpen:FL.flatMap((F) => F.openings).filter((o) => o.sensor && stateOf(o.sensor) === "on").map((o) => `${o.gate ? "gate" : o.door ? "door" : "window"} ${o.sensor}`),
        people:{spots:crowd.spots.map(({p, f, cameras, walking}) => ({p, f, cameras, walking})), areas:crowd.areas.map((view) => view.camera.id), last:crowd.last && {p:crowd.last.p, left:crowd.last.left}},
        painted:["uWalls", "uRoof", "uDoors"].map((part) => FL[0].shell?.u[part].value.w || 0), heights:FL[0].ground.yards.map((yard) => yard.up),
        look:uni.uLook.value, calls:gl.info.render.calls, triangles:gl.info.render.triangles, settled:!dirty, density:gl.getPixelRatio(), orbDensity:holo?.r?.getPixelRatio(),
        parts:shut ? {house:onScreen(FL[0], outline)} : Object.fromEntries(FL.map((F) => ["floor" + F.f, onScreen(F, F.pts)])), orb:[orb.x - orb.r, orb.y - orb.r, orb.x + orb.r, orb.y + orb.r]};
    },
    at:(room) => { const q = mains.find((r) => r.name === room), F = FL[q.f]; F.group.updateMatrixWorld(); v3.set((q.r[0] + q.r[2]) / 2, .15, (q.r[1] + q.r[3]) / 2).applyMatrix4(F.group.matrixWorld).project(cam); return [(v3.x + 1) / 2 * W, (1 - v3.y) / 2 * V]; },
  };
  return api;
}
