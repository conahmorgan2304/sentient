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
import {houseOf, inFront, inventory, partOf, picture, pictureOf, spotsOf, squeeze} from "./sentient-dashboard-house-plan.js";
import {buildFloor, CY, figures, sights, glows, H as WALL_HEIGHT, HEED, ICE, Lines, perform, pictures, RIDGE, screens, shellOf, STOREY} from "./sentient-dashboard-house-model.js";
import {costOf, linksOf, load, metersOf, personSensor, piecesOf, powerOf, reel, roomAt, sunAt, sunColour, sunshine, sunWay, tapOf, visitsOf, working} from "./sentient-dashboard-house-live.js";
import {CSS, useFont} from "./sentient-dashboard-house-style.js";

const NOW = 1440, AHEAD = 600, SPAN = NOW + AHEAD, MINUTE = 60000;   // the strip, in minutes: a day back, ten hours on
const LENSES = [["light", "Light"], ["warmth", "Warmth"], ["watch", "Watch"], ["power", "Power"], ["mind", "Mind"]];
const FIRES = {light:"lights", warmth:"climate", watch:"security", power:"devices", mind:"ai"};
const WET = ["rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail"];
const DOWN = ["unavailable", "unknown", undefined, null, ""];
const list = (value) => Array.isArray(value) ? value : [];
const clamp = (v, low, high) => Math.max(low, Math.min(high, v));
const mix = (a, b, k) => a + (b - a) * k;
const plain = (text) => String(text || "").toLocaleLowerCase().replace(/[’']/g, "");
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);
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
const css = (c, white = 0) => `rgb(${c.map((v) => Math.round(255 * (Math.pow(v, .6) * (1 - white) + white))).join()})`;

/* ---------- How sharply to draw: as sharp as the screen, unless that makes this one slow ---------- */
const SHARPEST = 1.5, SOFTEST = .85, SMOOTH = 21;   // pixels drawn per layout pixel, and a frame in milliseconds
let sharp = SHARPEST, tried = null, enough = false;   // kept while the page is open, so the view doesn't start slow twice
const density = () => Math.min(window.devicePixelRatio || 1, sharp);

export function createHouse(app) {
  const el = document.createElement("div");
  el.className = "house-view";
  const root = el.attachShadow({mode:"open"});
  root.innerHTML = `<style>${CSS}</style><main id="app" data-lens="light">
    <div id="orb" aria-hidden="true"></div><canvas id="house" aria-hidden="true"></canvas><div id="tags"></div>
    <button id="talk" type="button" aria-label="Tap to talk"></button>
    <button id="clock" type="button" aria-label="Open"><b id="time" data-no-i18n></b><span id="date" data-no-i18n></span></button>
    <p id="voice" aria-live="polite"></p>
    <div id="sky"><b id="out" data-no-i18n></b><span id="next"></span></div>
    <p id="state"></p><section id="shelf"></section><section id="open" hidden></section>
    <footer><nav id="lens" aria-label="House">${LENSES.map(([key, name]) => `<button type="button" data-lens-to="${key}" aria-label="${name}">${picture(key)}<span>${name}</span></button>`).join("")}</nav>
      <form id="ask" autocomplete="off"><input id="q" type="text" enterkeyhint="send" maxlength="500" aria-label="Ask or tell Sentient something" placeholder="Ask or tell Sentient something"><button id="send" aria-label="Send">${picture("send")}</button></form>
      <div id="modes"><button type="button" data-quick="hush" hidden>${picture("hush")}<span>Hush</span></button><button type="button" data-quick="guest_mode" hidden>${picture("guest")}<span>Guest</span></button><button type="button" data-quick="security" hidden>${picture("alarm")}<span>Security</span></button><button type="button" id="flip" data-leave>${picture("grid")}<span>Dashboard</span></button><button type="button" id="foldw" data-fold>${picture("house")}<span>Open</span></button></div></footer>
    <div id="day" hidden><svg id="trace" preserveAspectRatio="none" aria-hidden="true"></svg><div id="hours" aria-hidden="true"></div><input id="when" type="range" min="0" max="${SPAN}" step="1" value="${NOW}" aria-label="Go back through the day"></div>
    <button id="flipn" type="button" data-leave hidden>${picture("grid")}<span>Dashboard</span></button><button id="fold" type="button" data-fold hidden>${picture("house")}<span>Close</span></button>
    <p id="hint" hidden>Tap the house to open it, or drag to turn it</p><button id="now" type="button" hidden>Back to now</button>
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
  let t = NOW, lens = "light", focus = null, shut = true, star = null, said = null, asking = false, conversation = null;
  let replay = null;   // a visit being played back: its own moment stands in for the strip's
  const live = () => t === NOW && !replay, stamp = (m) => replay ? replay.at : Date.now() - (NOW - m) * MINUTE;
  const wants = (what) => app.wants?.(what) !== false;   // each of these can be switched off in Settings

  /* ---------- The last day, from Home Assistant's history ---------- */
  let past = null, pastAt = 0, pastLoading = false;
  let minded = new Set();   // every entity this view shows: anything else changing draws nothing
  const watched = () => [...stock.lamps, ...stock.things, ...stock.contacts, ...stock.motion].map((row) => row.id)
    .concat(mains.flatMap((room) => room.temps).filter((id) => id.startsWith("sensor.")), list(profile().weather).slice(0, 1), works.map((work) => work.id), wants("replay") ? home.cameras.map((camera) => personSensor(camera.id)) : []);
  async function loadPast() {
    if (pastLoading || !showing || Date.now() - pastAt < 30 * MINUTE) return;
    pastLoading = true;
    try {
      const entity_ids = [...new Set(watched())];
      const rows = entity_ids.length ? await hass().callWS({type:"history/history_during_period", start_time:new Date(Date.now() - NOW * MINUTE).toISOString(), entity_ids, minimal_response:true, no_attributes:true, significant_changes_only:false}) : {};
      past = Object.fromEntries(Object.entries(rows || {}).map(([id, changes]) => [id, list(changes).map((row) => [(row.lu ?? row.lc ?? 0) * 1000, row.s])]));
      for (const [id, changes] of Object.entries(past)) {   // what the recorder hasn't written down yet
        const state = states()[id];
        const at = Date.parse(state?.last_changed);
        if (state && changes.length && at > changes.at(-1)[0] && changes.at(-1)[1] !== state.state) changes.push([at, state.state]);
      }
    } catch { past ??= null; }   // no recorder, or not allowed: the view stays live only
    pastAt = Date.now();
    pastLoading = false;
    if (gone) return;
    trace(); layout(); paint();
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
  const lastOn = (id) => {
    const rows = past?.[id] || [], at = stamp(t), gone = ["unavailable", "unknown"];
    let i = rows.length - 1;
    while (i >= 0 && (rows[i][0] > at || rows[i][1] !== "on")) i--;
    if (i < 0) return null;
    let first = i;
    for (let k = i - 1; k >= 0 && (rows[k][1] === "on" || gone.includes(rows[k][1])); k--) if (rows[k][1] === "on") first = k;
    return {from:rows[first][0], to:rows[i + 1]?.[0] ?? null};
  };
  const stateOf = (id) => live() ? waiting.get(id)?.state ?? states()[id]?.state : changeAt(id, t)?.[1];
  const minutesSince = (when) => Math.max(0, (stamp(t) - when) / MINUTE);

  /* ---------- What the house is doing ---------- */
  const waiting = new Map();   // what was just asked for, shown until Home Assistant answers
  const hope = (id, state, v) => { waiting.set(id, {state, v, until:Date.now() + 5000}); };
  function lampNow(lamp) {
    const state = states()[lamp.id], ask = live() && waiting.get(lamp.id), on = stateOf(lamp.id) === "on";
    if (!live()) return {on, v:on ? .9 : 0, c:kelvin(2700)};
    const more = state?.attributes || {}, v = ask?.v ?? (Number.isFinite(more.brightness) ? more.brightness / 255 : 1);
    const colour = ["hs", "xy", "rgb", "rgbw", "rgbww"].includes(more.color_mode) && list(more.rgb_color).length === 3
      ? more.rgb_color.map((x) => Math.pow(x / 255, 1.7)) : kelvin(more.color_temp_kelvin || 2700);
    return {on, v:on ? Math.max(.02, v) : 0, c:colour};
  }
  const knownState = (row) => ["on", "off"].includes(stateOf(row.id));
  const missing = (label, items) => {
    const n = items.filter((item) => !knownState(item)).length;
    return n ? `${line(label)} · ${n} ${line("unknown")}` : "";
  };
  const lit = (lamp) => stateOf(lamp.id) === "on";
  const fahrenheit = () => hass().config?.unit_system?.temperature === "°F", celsius = (v) => fahrenheit() ? (v - 32) / 1.8 : v;
  const number = (v, digits = 1) => Number(v).toLocaleString(locale(), {minimumFractionDigits:digits, maximumFractionDigits:digits});
  function degrees(room) {   // in the house's own unit
    const values = room.temps.map((id) => {
      if (id.startsWith("climate.")) return live() ? parseFloat(states()[id]?.attributes?.current_temperature) : NaN;
      const unit = states()[id]?.attributes?.unit_of_measurement, v = parseFloat(stateOf(id));
      return unit === "°F" && !fahrenheit() ? (v - 32) / 1.8 : unit === "°C" && fahrenheit() ? v * 1.8 + 32 : v;
    }).filter(Number.isFinite);
    return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  }
  // minutes since something moved in a room, or null where nothing can tell
  function moved(room) {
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
  const openNow = () => home.contacts.filter((contact) => stateOf(contact.id) === "on").map((contact) => {
    const run = lastOn(contact.id), changed = live() ? Date.parse(states()[contact.id]?.last_changed) : changeAt(contact.id, t)?.[0];
    const since = run && run.to == null ? Math.min(run.from, changed) : changed;
    const drawn = home.openings.find((opening) => opening.sensor === contact.id);
    return {...contact, room:drawn ? standsIn(drawn, contact) : contact.room, opening:drawn, minutes:Number.isFinite(since) ? minutesSince(since) : 0};
  });
  const weather = () => states()[list(profile().weather)[0]];
  const raining = () => WET.includes(live() ? weather()?.state : changeAt(list(profile().weather)[0], t)?.[1]);
  const guests = () => app.sensor("guest_mode")?.state === "on";
  const seen = (camera) => {   // a Frigate camera's own "person" sensor, when it has one
    return (live() || replay) && stateOf(personSensor(camera)) === "on";
  };

  /* ---------- Furniture that works ---------- */
  let works = [], pieces = new Map();   // the device each piece of furniture is, and the pieces by their ids
  const runs = () => list(app.sensor("mind")?.attributes?.appliances);
  const runOf = (work) => live() ? runs().find((row) => row.entity_id === work.id) : null;
  const isOn = (work) => waiting.has(work.id) && live() ? waiting.get(work.id).state === "on" : working(work, stateOf(work.id), live() ? states()[work.id]?.attributes : null, runOf(work)) === true;
  const worksIn = (room) => works.filter((work) => work.room === room.id && !work.twice);
  function settleWorks() {
    pieces = new Map(piecesOf(home).map((piece) => [piece.id, piece]));
    const listed = new Set([...home.lamps, ...home.things].map((row) => row.id));
    works = !wants("working") ? [] : links.filter((link) => pieces.has(link.piece)).map((link) => {
      const piece = pieces.get(link.piece), room = roomAt(home, piece);
      return {...link, f:piece.f, room:room?.id || "", twice:listed.has(link.id), k:0};   // twice: a plug that already has its own place on the model
    });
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
  const FACE = {N:Math.PI, S:0, E:-Math.PI / 2, W:Math.PI / 2};
  function turnTo(step) {
    let side = step?.side;
    if (step?.camera) { const camera = home.cameras.find((row) => row.id === step.camera), room = camera && whole(camera.room); side = room?.out ? inFront(home, room) ? "N" : "S" : ""; }
    if (!side) return;
    const to = FACE[side] + .5, full = Math.PI * 2;
    spin = to + Math.round((spin - to) / full) * full;
  }
  function play(visit) {
    replay ??= {was:{shut, spin, lens, focus}};
    Object.assign(replay, {visit, reel:reel(visit), u:0, step:-1, at:visit.from - 4000});
    choosing = false; said = null; focus = null; star = null; shut = true; lens = "watch";
    turnTo(visit.steps.find((step) => step.side || step.camera));
    fire("security"); layout(); paint();
  }
  function roll(dt) {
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
    replay = null; t = NOW;
    ({shut, lens} = was);
    focus = mains.find((room) => room.id === was.focus?.id) || null;
    spin = was.spin + Math.round((spin - was.spin) / (Math.PI * 2)) * Math.PI * 2;
    layout(); paint();
  }

  /* ---------- The sun ---------- */
  let sunNow = {up:-90, strong:0}, sunDir = null;
  function followSun() {
    const {latitude, longitude} = hass().config || {}, on = wants("sun") && Number.isFinite(home.north) && Number.isFinite(latitude) && Number.isFinite(longitude);
    if (!on) { sunNow = {up:-90, strong:0}; return; }
    const at = sunAt(stamp(t), latitude, longitude), sky = weather();
    const state = live() ? sky?.state : changeAt(list(profile().weather)[0], t)?.[1];
    sunNow = {...at, strong:at.up > .5 ? sunshine(state, live() ? sky?.attributes?.cloud_coverage : undefined) : 0};
    if (sunNow.strong > 0 && (!sunDir || Math.abs(sunDir.up - at.up) > .6 || Math.abs(sunDir.round - at.round) > .8) && (!sunDir || sunDir.done)) { sunDir = {...at, way:sunWay(at, home.north)}; wake(); }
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
  let known = [], knownAt = 0;
  async function loadKnown() {
    if (Date.now() - knownAt < 2 * MINUTE) return;
    knownAt = Date.now();
    try {
      const {items} = await hass().callWS({type:"sentient/memories"});
      if (gone) return;
      known = list(items).filter((item) => item.text && !item.owner);   // a note about one person isn't put on a wall
      settleKnown(); paint();
    } catch { /* not allowed for this person, or not set up: the view says there is nothing to show */ }
  }
  let memories = [];
  function settleKnown() {
    const count = new Map();
    memories = [];
    for (const item of known) {
      const links = list(item.links).map(String);
      const room = mains.find((q) => q.area && links.includes("area:" + q.area))
        || mains.find((q) => links.some((id) => id.includes(".") && [...lampsIn(q), ...thingsIn(q)].some((row) => row.id === id)))
        || mains.find((q) => plain(item.text).includes(plain(q.name)));
      if (!room || (count.get(room) || 0) >= 6) continue;
      count.set(room, (count.get(room) || 0) + 1);
      memories.push({id:item.id, text:item.text, room});
    }
    if (star != null && !memories[star]) star = null;
  }
  const remembered = () => guests() ? [] : memories;

  /* ---------- Words ---------- */
  const locale = () => { const l = hass().locale?.language || hass().language || "en"; return l === "en" ? "en-GB" : l; };
  const twelve = () => ({"12":true, "24":false})[hass().locale?.time_format];
  const clockAt = (when) => new Date(when).toLocaleTimeString(locale(), {hour:"2-digit", minute:"2-digit", ...(twelve() !== undefined && {hour12:twelve()})});
  const span = (m) => m < 90 ? `${Math.max(1, Math.round(m))} min` : `${Math.round(m / 60)} h`;
  const line = (text) => `<span>${esc(text)}</span>`;

  /* ---------- The stage ---------- */
  const uni = {uRes:{value:new T.Vector2()}, uPx:{value:1}, uT:{value:0}, uRain:{value:0}, uM:{value:80}, uOut:{value:1}, uLow:{value:new T.Vector2(-1, .1)}};
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(20, 1, 100, 12000), canvas = $("house");
  const gl = new T.WebGLRenderer({canvas, antialias:true, alpha:true, premultipliedAlpha:true, powerPreference:"high-performance"});
  gl.setClearColor(0, 0);
  const FL = [], beam = new Lines(240, uni, {value:1});
  beam.mesh.material.depthTest = false;
  scene.add(beam.mesh);
  let outline = [], TOP = 0, cut = null, baked = false;
  const free = (floor) => { floor.pictures?.forEach((one) => one.dispose()); scene.remove(floor.group); floor.group.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); }); };

  function build() {
    FL.splice(0).forEach(free);
    FL.push(...home.floors.map((_, f) => buildFloor(home, f, uni)));
    const top = FL.length - 1;
    const box = (rooms, y0, y1, edge) => {
      const at = (k, fn) => fn(...rooms.map((r) => r[k]));
      return [at(0, Math.min) - edge, at(2, Math.max) + edge].flatMap((x) => [at(1, Math.min) - edge, at(3, Math.max) + edge].flatMap((z) => [[x, y0, z], [x, y1, z]]));
    };
    outline = [];
    for (const F of FL) {
      F.glow = glows(24, uni);
      F.fig = figures(12, uni, F.u.uDim);
      F.shell = shellOf(home, F.f, uni, F);
      F.sight = sights(home, F.f, uni, F.u.uDim);
      F.screen = screens(12, uni, F.u.uDim);
      F.pictures = pictures(home, F, uni);
      F.group.add(F.glow.mesh, F.fig.mesh, F.shell.mesh, F.shell.lines, F.sight.mesh, F.screen.mesh, ...F.pictures.map((one) => one.mesh));
      F.levels = F.lamps.map(() => 0);
      F.group.rotation.order = "XYZ";
      F.c = {x:0, y:0, z:0, s:50, a:.4, b:0, d:0};
      F.g = {...F.c};
      scene.add(F.group);
      const all = F.rooms.map((q) => q.r), inside = F.inside.map((q) => q.r), up = F.f * STOREY;
      // the corners used to fit it to the screen: without its gardens, but with room for their names
      const names = F.rooms.filter((q) => q.out && !q.of).map((q) => inFront(home, q) ? [0, -AHEAD] : [NAME, 0]), edge = (k) => inside.map((r) => r[k]), house = [Math.min(...edge(0)), Math.min(...edge(1)), Math.max(...edge(2)), Math.max(...edge(3))];
      F.house = house;
      F.pts = [...box([[house[0], house[1] + Math.min(0, ...names.map((n) => n[1])), house[2], house[3] + Math.max(0, ...names.map((n) => n[0]))]], -.2, 0, .22), ...box(inside, 0, 1.1, .1)];
      const ridge = [0, 2].map((k) => [k ? Math.max(...inside.map((q) => q[2])) : Math.min(...inside.map((q) => q[0])), WALL_HEIGHT + RIDGE,
        (Math.min(...inside.map((q) => q[1])) + Math.max(...inside.map((q) => q[3]))) / 2]);
      outline.push(...[...(F.f ? [] : box(all, -.2, .55, .22)), ...box(inside, 0, WALL_HEIGHT, .2), ...(F.f === top ? ridge : [])].map(([x, y, z]) => [x, y + up, z]));
    }
    TOP = top * STOREY + WALL_HEIGHT + RIDGE + .3;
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

  /* ---------- Where everything sits ---------- */
  let W = 0, V = 0, orb = {x:0, y:0, r:0}, orbNow = null, narrow = false, squat = false, spin = .62, turning = false, shutBox = [0, 0, 0, 0];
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
  const NAME = 1.15, AHEAD = 2;   // metres left clear beside the open house for a garden's name
  const gardens = () => shut || Boolean(focus?.out);   // the open house is only its rooms: a garden shows once it is tapped, or on the shut house
  const place = (id, style) => { const node = $(id); if (node._at !== style) node.style.cssText = node._at = style; };
  function layout() {
    if (!W || !FL.length) return;
    const bare = lens === "light", day = $("day").hidden ? 0 : 1;
    const foot = (narrow ? bare ? 178 : 268 : squat && (bare || watching()) ? 150 : 274) - (day ? 0 : 50), top = squat ? 92 : W > 1500 ? 140 : 118;
    stage.classList.toggle("no-day", !day);
    if (focus) {
      const all = parts(focus).map((p) => p.r), F = FL[focus.f], side = (i) => all.map((r) => r[i]), a = Math.min(...side(0)), b = Math.min(...side(1)), c = Math.max(...side(2)), d = Math.max(...side(3));
      const wide = narrow ? W - 40 : Math.min(W * .42, 760), tall = narrow ? V * .3 : V * (squat ? .42 : .52), tilt = .86, yaw = narrow ? 0 : .16;
      const s = Math.min(wide / 3.4, wide / (c - a + .6), tall / ((d - b) * Math.sin(tilt) + 1.1)), px = narrow ? W / 2 : W * .31, py = narrow ? V * .33 : V * (squat ? .4 : .47);
      const cx = (a + c) / 2, cz = (b + d) / 2, X = cx * Math.cos(yaw) + cz * Math.sin(yaw), Z = -cx * Math.sin(yaw) + cz * Math.cos(yaw);
      for (const G of FL) Object.assign(G.g, G === F ? {x:px - W / 2 - X * s, y:V / 2 - py + Z * Math.sin(tilt) * s, s, a:tilt, b:yaw, d:1} : {d:0});
      orb = narrow ? {x:W - 62, y:V * .52 + 46, r:44} : {x:W * .885, y:V * .25, r:Math.min(V * .1, 105)};
      uni.uM.value = s;
    } else if (shut) {
      const low = V - (bare && !narrow ? 158 - (day ? 0 : 50) : foot) - 30, tilt = narrow ? .5 : .44;
      if (narrow) { const r = Math.min(V * .066, 62); orb = {x:W / 2, y:152 + r, r}; }
      else { const r = Math.min((low - top) * .4, W * .135); orb = {x:Math.max(W * .2, r * 1.15 + 18), y:(top + low) / 2, r}; }
      shutBox = narrow ? [14, orb.y + orb.r + 18, W - 14, low] : [orb.x + orb.r * 1.13 + 24, top, W - 26, low];
      const g = fit(outline, tilt, spin, shutBox);
      for (const F of FL) { const up = F.f * STOREY * g.s; Object.assign(F.g, {x:g.x, y:g.y + up * Math.cos(tilt), z:up * Math.sin(tilt), s:g.s, a:tilt, b:spin, d:1}); }
      uni.uM.value = g.s;
      place("hint", `left:${(shutBox[0] + shutBox[2]) / 2}px;top:${low + 4}px`);
    } else {
      /* the floors go in columns either side of the orb, or one above the other on a phone; the higher floor is always on top */
      const gap = 14;
      const tall = (F) => { const zs = F.pts.map((p) => p[2]); return (Math.max(...zs) - Math.min(...zs)) * .8 + 1.1; };
      const stack = (floors, [x0, y0, x1, y1]) => {
        const all = floors.reduce((n, F) => n + tall(F), 0), room = y1 - y0 - gap * (floors.length - 1);
        let y = y0;
        return floors.slice().sort((a, b) => b.f - a.f).map((F) => { const h = room * tall(F) / all, row = [F, [x0, y, x1, y + h]]; y += h + gap; return row; });
      };
      let columns, tilt, side;
      if (narrow) {
        const r = Math.min(V * .066, 62);
        orb = {x:W / 2, y:152 + r, r};
        columns = [[FL, [13, orb.y + r + 22, W - 13, V - foot]]];
        tilt = .92; side = () => 0;
      } else {
        const h = V - foot - top, r = Math.min(h * .46, W * .135), ring = r * 1.13, half = Math.floor(FL.length / 2), left = FL.slice(0, half), right = FL.slice(half);
        orb = left.length ? {x:W / 2, y:top + h * .5, r} : {x:Math.max(W * .2, ring + 18), y:top + h * .5, r};
        columns = left.length ? [[left, [16, top, W / 2 - ring - 18, V - foot]], [right, [W / 2 + ring + 18, top, W - 16, V - foot]]] : [[FL, [orb.x + ring + 30, top, W - 26, V - foot]]];
        tilt = .9; side = (F) => left.length ? left.includes(F) ? .075 : -.075 : 0;
      }
      const boxes = columns.flatMap(([floors, area]) => stack(floors, area)), s = Math.min(...boxes.map(([F, box]) => fit(F.pts, tilt, side(F), box).s));
      for (const [F, box] of boxes) Object.assign(F.g, fit(F.pts, tilt, side(F), box, s), {a:tilt, b:side(F), d:1});
      uni.uM.value = s;
    }
    if (!shut) for (const F of FL) F.g.z = 0;
    const floorOf = focus ? narrow ? V * .52 : V - 140 + (day ? 0 : 50) : V - foot;   // where the pictures or the buttons begin: no camera's view goes past it
    uni.uLow.value.set(1 - 2 * floorOf / V, 80 / V);
    const D0 = V / 2 / Math.tan(Math.PI / 18);
    cam.aspect = W / V; cam.position.set(0, 0, D0); cam.near = D0 * .3; cam.far = D0 * 2.4;
    cam.updateProjectionMatrix(); cam.updateMatrixWorld();
    place("talk", `left:${orb.x - orb.r}px;top:${orb.y - orb.r}px;width:${orb.r * 2}px;height:${orb.r * 2}px`);
    place("flipn", `top:${orb.y - 22}px`); place("fold", `top:${orb.y - 22}px`);
    $("flipn").hidden = !narrow || !!focus; $("fold").hidden = !narrow || !!focus || shut; $("hint").hidden = !shut || Boolean(replay);
    place("state", `top:${orb.y + orb.r + (narrow ? 4 : 30)}px;left:${orb.x}px`);
    $("state").hidden = !!focus || narrow || orb.y + orb.r + 58 > V - (shut ? 158 : 262);
    place("now", `left:${orb.x}px;top:${orb.y + orb.r + (narrow ? -20 : 14)}px`);
    const drop = day ? 0 : 50;
    place("shelf", narrow ? `bottom:${176 - drop}px;height:84px` : `bottom:${152 - drop}px;height:116px`);
    place("open", narrow ? `left:16px;right:16px;top:${V * .52}px;bottom:${180 - drop}px;overflow:auto`
      : `left:${W * .57}px;width:${Math.min(W * .36, 600)}px;top:${V * .36}px;max-height:${V * .64 - 146}px;overflow:hidden auto`);
    wake();
  }
  function size() {
    W = stage.clientWidth; V = stage.clientHeight;
    if (!W || !V) return;
    narrow = W < 761; squat = !narrow && V < 520;
    gl.setPixelRatio(density());
    gl.setSize(W, V, false);
    uni.uRes.value.set(W, V);
    for (const node of tags.values()) node._w = undefined;
    layout();
    if (home) paint();
  }

  /* ---------- Names, things and warnings pinned to the model ---------- */
  const tags = new Map(), v3 = new T.Vector3();
  function tag(id, html, cls, floor, point, label, data) {
    let node = tags.get(id);
    if (!node) {
      node = document.createElement("button");
      node.type = "button";
      node.style.opacity = node._o = 0;   // placeTags brings it in once it knows where it goes
      Object.assign(node.dataset, data);
      $("tags").append(node);
      tags.set(id, node);
    }
    if (node._h !== html) { node.innerHTML = node._h = html; node._w = undefined; }
    if (node._c !== cls) { node.className = "tag " + (node._c = cls); node._w = undefined; }
    if (node._l !== label) { node.setAttribute("aria-label", node._l = label); node.title = label; }
    Object.assign(node, {_f:floor, _p:point, _on:true});
    return node;
  }
  const spot = (row) => { const [a, b, c, d] = roomOf(row.room).r; return [a + (c - a) * row.p[0], row.y ? Math.min(row.y, 1.2) : .95, b + (d - b) * row.p[1]]; };
  const pictured = (row) => row.y ? picture("bulb") : /^mdi:[a-z0-9-]+$/.test(row.icon || "") ? `<ha-icon icon="${row.icon}"></ha-icon>` : picture(pictureOf(row));
  // on the model itself: everything in a room with a few things, only what is on in a crowded one or on a small screen
  function pinned() {
    const rows = [];
    for (const room of mains) {
      if (room.out) continue;
      const lamps = lampsIn(room), all = [...thingsIn(room), ...(lamps.length > 1 ? lamps : [])], crowded = narrow || squat || all.length > 6;
      rows.push(...all.filter((row) => !crowded || stateOf(row.id) === "on").slice(0, 8));
    }
    return rows;
  }
  const kindPicture = (work) => picture({desk:"tv", radiator:"heat", bunk:"bed", pond:"water"}[work.kind] || work.kind);
  function overPiece(work) {
    const [a, b, c, d] = pieces.get(work.piece).r;
    return [(a + c) / 2, {tv:1.1, desk:1, washer:1, cooker:1}[work.kind] || .7, (b + d) / 2];
  }
  function drawTags() {
    for (const node of tags.values()) node._on = false;
    const open = openNow(), px = uni.uM.value, things = !shut && !focus && lens === "light" ? pinned() : [];
    const doorAt = (contact) => FL[whole(contact.room)?.f]?.openings.find((opening) => opening.sensor === contact.id);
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
      if (lens === "warmth") info = v == null ? "" : `<i data-no-i18n>${number(v)}°</i>`;
      else if (lens === "power") info = (usage?.rooms.get(room.id) ?? 0) >= .5 ? `<i data-no-i18n>${amount(usage.rooms.get(room.id))}</i>` : "";
      else if (narrow) info = "";
      else if (lens === "light" && live()) {
        const on = lampsIn(room).filter(lit), top = on.length ? Math.max(...on.map((lamp) => lampNow(lamp).v)) : 0;
        info = top && top < .995 ? `<i data-no-i18n>${Math.round(top * 100)}%</i>` : "";
      } else if (lens === "watch" && age != null && age < 60) info = age < 1.5 ? "<i>Moving</i>" : `<i>${span(age)} ago</i>`;
      const wide = (c - a) * px, deep = (d - b) * px * .78, flat = info && deep < 52 ? " flat" : "";
      if (flat && wide < 150) info = "";   // a shallow, narrow room has room for its name only
      const node = tag("r-" + room.id, `${narrow && info ? "" : `<b data-no-i18n>${esc(room.name)}</b>`}${info}`, "room" + flat, room.f, [(a + c) / 2, 0, (b + d) / 2],
        room.name, {look:room.id});
      node._room = [-wide / 2, -deep / 2, wide / 2, deep / 2];
      const most = Math.max(54, wide * .98) + "px";
      if (node.style.maxWidth !== most) node.style.maxWidth = most;
    }
    for (const row of things) {
      const on = stateOf(row.id) === "on", node = tag("d-" + row.id + (row.again ? "@" + row.room : ""), pictured(row), "thing" + (on ? " on" : "") + (waiting.has(row.id) ? " wait" : ""), roomOf(row.room).f, spot(row), row.name, {flip:row.id});
      node.setAttribute("aria-pressed", knownState(row) ? on : "mixed");
      const [a, b, c, d] = roomOf(row.room).r, [x, , z] = node._p;
      node._room = [Math.min(0, (a + .35 - x) * px), Math.min(0, (b + .5 - z) * px * .78), Math.max(0, (c - .35 - x) * px), Math.max(0, (d - .2 - z) * px * .78)];
    }
    if (!shut && !focus && lens === "light") for (const work of works) {
      const room = roomOf(work.room), on = isOn(work);
      if (work.twice || !room || room.out || (narrow || squat) && !on) continue;
      const node = tag("w-" + work.piece, kindPicture(work), "thing" + (on ? " on" : "") + (waiting.has(work.id) ? " wait" : ""), work.f, overPiece(work), work.name, {press:work.piece});
      node.setAttribute("aria-pressed", on);
      node._room = [-40, -24, 40, 24];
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
      const point = room.out && !gardens() ? beside(room, q ? q.ns ? q.m : q.k : (room.r[0] + room.r[2]) / 2, inFront(home, room) ? AHEAD - .4 : .75) : q?.low ? (q.ns ? [q.m, .3, q.k - q.out[1] * 1.2] : [q.k - q.out[0] * 1.2, .3, q.m]) : q ? shut ? q.ns ? [q.m, 2.6, q.k + q.out[1] * .3] : [q.k + q.out[0] * .3, 2.6, q.m]
        : q.ns ? [q.m, .1, q.k + q.out[1] * (q.door ? .75 : 1)] : [q.k + q.out[0] * (q.door ? .5 : 1), q.door ? 1.3 : .4, q.m]
        : [(room.r[0] + room.r[2]) / 2, .6, room.r[3]];
      tag("o-" + contact.id, `${own(contact.name)} <i>${(lens === "watch" || focus) && !replay ? span(contact.minutes) : "open"}</i>`, "warn", room.f, point, contact.name, shut ? {fold:""} : {look:room.id});
      tags.get("o-" + contact.id).toggleAttribute("data-fold", shut);
      if (!shut) tags.get("o-" + contact.id).dataset.look = room.id;
    }
    for (const [id, node] of tags) if (!node._on) { node.remove(); tags.delete(id); }
  }
  /* cameras and warnings go exactly where they belong (a warning clear of a camera), then things, then names: each steps aside for what is already there, and one
     that fits nowhere in its room is left out (the room itself still answers a tap, and holds everything in it) */
  const RANK = {warn:0, yard:1, star:1, eye:-1, thing:2, room:3}, rankOf = (node) => RANK[node._c.split(" ")[0]];
  const NUDGE = [0, .2, -.2, .4, -.4, .7, -.7, 1, -1], STEPS = NUDGE.flatMap((dy) => NUDGE.map((dx) => [dx, dy])).sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
  function placeTags() {
    const used = [], shown = !shut && cut <= .4;
    for (const F of FL) F.group.updateMatrixWorld();
    for (const node of [...tags.values()].sort((a, b) => rankOf(a) - rankOf(b))) {
      const F = FL[node._f], rank = rankOf(node);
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
      const o = !rank && shut || eye ? 1 : !shown || !fits ? 0 : Math.max(0, (F.c.d - .3) / .7);
      if (node._o !== o) { node.style.opacity = node._o = o; node.style.pointerEvents = o ? "" : "none"; }
    }
  }

  /* the cameras to show, on the floors they are on: only the open room's own when one is open. What each one covers is drawn under Watch. */
  const eyes = () => lens === "mind" || !app.cameraViews() ? [] : FL.flatMap((F) => F.sight.views.filter(({camera}) => focus ? whole(camera.room) === focus : shut || !roomOf(camera.room).out).map((view) => [F, view]));
  const watching = () => lens === "watch" && app.cameraViews() && home.cameras.length > 0;   // on a phone held sideways the model is worth more than a row of stills
  const eyeHeight = (camera) => shut ? camera.h : Math.min(camera.h, 1.2);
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
  function frame(dt) {
    clock += dt;
    if (replay) roll(dt);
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
    const open = openNow(), strength = lens === "light" || focus ? 1 : lens === "warmth" ? .16 : .34;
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
        F.glow.put([p[0], .7, p[2]], ["wax", "heat", "bed"].includes(pictureOf(row)) ? [.5, .16, .03] : [0, .4, .42], 1.5);
      }
      F.live.start(); F.screen.start();
      for (const work of works) {
        if (work.f !== F.f) continue;
        const on = isOn(work) ? 1 : 0;
        work.k = Math.abs(work.k - on) < .02 ? on : (move = true, mix(work.k, on, quick * .5));
        if (!work.k || roomOf(work.room)?.out && !gardens()) continue;
        const shine = perform(pieces.get(work.piece), {lines:F.live, screen:F.screen}, work.k * (lens === "light" || focus ? 1 : .6), calm.matches ? 1.3 : clock);
        if (shine && (lens === "light" || focus) && cut <= .4) F.glow.put(...shine);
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
        const h = hot === room ? 1 : 0;
        F.u.uH.value[i] = mix(F.u.uH.value[i], h, quick);
        if (Math.abs(F.u.uH.value[i] - h) > .01) move = true;
      }
      drawMoving(F, open, quick);
    }
    drawSights();
    if (drawPictures(quick)) move = true;
    drawBeams(open);
    placeTags();
    if (move) wake();
    gl.render(scene, cam);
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
    F.fig.start();
    for (const o of F.openings) {
      if (o.low && !gardens()) continue;
      const walls = standing && !o.low, off = o.low ? .02 : walls ? .1 : 0;
      if (o.inner && walls) continue;   // a gate between two rooms, behind the walls of the shut house
      const to = o.sensor && open.some((contact) => contact.id === o.sensor) ? 1 : 0;   // it swings: it isn't open one moment and shut the next
      o.swing = o.swing == null || Math.abs(o.swing - to) < .01 ? to : (wake(), mix(o.swing, to, quick * .45));
      const ajar = o.swing > 0;
      const q = (m, y, e = 0) => o.ns ? [m, y, o.k + o.out[1] * (e + off)] : [o.k + o.out[0] * (e + off), y, m];
      const y0 = o.door ? .01 : walls ? .9 : .72, y1 = walls ? 2.05 : o.low ? 1 : o.door ? 1.05 : 1.2;
      if (o.gate) { drawGate(L, o, q, ajar, pulse); continue; }
      if (!ajar) {
        if (o.door) L.path([q(o.a, y0), q(o.a, y1), q(o.b, y1), q(o.b, y0)], CY, .9, 2);
        else L.path(walls ? [q(o.a, y0), q(o.a, y1), q(o.b, y1), q(o.b, y0), q(o.a, y0)] : [q(o.a, y0), q(o.a, y1 - .3), q(o.b, y1 - .3), q(o.b, y0)], CY, .7, 2);
        continue;
      }
      if (!o.door) { drawSash(L, o, q, y0, y1, pulse); continue; }
      const wide = o.b - o.a, end = [o.a + Math.cos(1.15 * o.swing) * wide, Math.sin(1.15 * o.swing) * wide];
      L.path([q(o.a, y0), q(o.a, y1), q(end[0], y1, end[1]), q(end[0], y0, end[1]), q(o.a, y0)], HEED, pulse * 1.1, 3.4);
      L.path([q(o.a, y0), q(o.b, y0), q(o.b, y1)], HEED, pulse * .77, 3.4);
    }
    if (lens === "light" || lens === "watch") for (const room of F.inside) {
      if (room.of) continue;
      const age = moved(room), hold = lens === "watch" ? 12 : 4;
      if (age == null || age >= hold) continue;
      const [a, b, c, d] = room.r, j = room.id.length * 1.9 + a, x = (a + c) / 2 + Math.sin(j) * (c - a) * .16, z = (b + d) / 2 + (d - b) * .12;
      const strong = (1 - age / hold) * (lens === "watch" ? 1.2 : .6), u = calm.matches ? .4 : (((clock * .5 + j) % 1) + 1) % 1;
      F.fig.put(x, 0, z, age < 1.5 ? [.35, 1, 1] : CY, strong);
      L.ring(x, .02, z, .22 + u * .5, CY, (1 - u) * strong, 2);
    }
    if (lens === "power" && !focus && usage) for (const room of F.inside) {   // the busier the room, the faster its rings run
      const using = room.of ? 0 : usage.rooms.get(room.id) || 0, k = load(using);
      if (using < 5 || standing) continue;
      const [a, b, c, d] = room.r, r = Math.min(c - a, d - b) * .42, colour = effort(k);
      for (const e of [0, .5]) { const u = calm.matches ? .5 + e * .4 : (clock * (.18 + .5 * k) + e) % 1; L.ring((a + c) / 2, .03, (b + d) / 2, .15 + r * u, colour, (1 - u) * (.35 + .75 * k), 2.4, 24); }
    }
    const yard = F.rooms.find((room) => room.out);
    if (yard && gardens() && uni.uRain.value > .5) for (let i = 0; i < 46; i++) {
      const h = (i * 7.31) % 1, x = yard.r[0] + ((i * 3.77) % 1) * (yard.r[2] - yard.r[0]), z = yard.r[1] + ((i * 5.13) % 1) * (yard.r[3] - yard.r[1]);
      const y = (cut > 3 ? 7 : 2.6) * (1 - ((clock * (cut > 3 ? .75 : 1.5) + h * 9.7) % 1));
      if (!F.inside.some((q) => x > q.r[0] && x < q.r[2] && z > q.r[1] && z < q.r[3])) L.seg([x, y, z], [x, y + .26, z], [.4, .85, 1], .42, 1.3);
    }
    if (lens === "mind" && !focus) for (const node of tags.values()) {
      if (node._c === "star" && node._f === F.f) L.seg([node._p[0], 0, node._p[2]], node._p, CY, node.getAttribute("aria-pressed") === "true" ? .9 : .35, 1.6);
    }
    if (F.sight && lens === "watch") for (const [G, {camera, x, z, edge}] of eyes()) {
      if (G !== F) continue;
      const colour = seen(camera.id) ? HEED : CY, from = [x, eyeHeight(camera), z], ground = ([a, b]) => [a, .06, b];
      L.seg(from, ground(edge[0]), colour, .55, 1.6, 0, 3); L.seg(from, ground(edge.at(-1)), colour, .55, 1.6, 0, 3);
      L.path(edge.map(ground), colour, .5, 1.6, 0, 3);
      if (seen(camera.id)) {   // somebody is somewhere in this picture: where in it, nobody can say
        const [a, b] = edge[edge.length >> 1], l = Math.hypot(a - x, b - z), k = Math.min(.5, 2.6 / Math.max(l, .1));
        F.fig.put(x + (a - x) * k, 0, z + (b - z) * k, [1, .5, .2], 1.3);
        L.ring(x + (a - x) * k, .03, z + (b - z) * k, .3 + .3 * ((clock * .6) % 1), HEED, 1 - (clock * .6) % 1, 2.4);
      }
    }
    L.end(); F.fig.end();
  }
  /* what the cameras see: cyan, and the warning colour while one sees a person */
  function drawSights() {
    const now = new Map(lens === "watch" ? eyes().map(([, view]) => [view, 1]) : []);
    for (const F of FL) {
      F.sight.mesh.visible = F.sight.views.some((view) => now.has(view));
      F.sight.views.forEach((view, i) => {
        const person = seen(view.camera.id), colour = person ? HEED : CY;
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
    if (said?.rooms.length) return said.rooms.map((room) => [room, CY, 1]);
    if (lens === "mind") return [...new Set(remembered().map((item) => item.room))].map((room) => [room, CY, star != null && remembered()[star]?.room === room ? 1.2 : .55]);
    return narrow ? [] : open.filter((contact) => contact.room).map((contact) => [whole(contact.room), HEED, .7, contact.id]);
  }
  function drawBeams(open) {
    beam.start();
    if (!shut && !focus && cut < .4) {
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
  const mode = () => asking ? "think" : app.mode() || (said ? "speak" : "");

  /* ---------- What it says along the top, and the shelf under the house ---------- */
  function headline() {
    if (replay) {
      const step = replay.visit.steps[replay.step], at = new Date(replay.at).toLocaleTimeString(locale(), {hour:"2-digit", minute:"2-digit", second:"2-digit", ...(twelve() !== undefined && {hour12:twelve()})});
      return `<b class="clock" data-no-i18n>${at}</b> ${step ? telling(step) : ""}`;
    }
    if (said) return said.ours ? line(said.text) : own(said.text);
    if (asking) return line("Thinking");
    const open = openNow(), rows = [], warm = mains.filter((room) => !room.out && degrees(room) != null).sort((a, b) => degrees(a) - degrees(b));
    const opened = () => {
      if (open.length && open.length < 4) rows.push(...open.map((contact) => `<button type="button" ${contact.room ? `data-look="${whole(contact.room).id}"` : `data-info="${esc(contact.id)}"`}>${esc(contact.name)} is open.</button>`));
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
    if (lens === "warmth") return warm.length ? `${line("Coolest room")} ${own(`${warm[0].name} ${number(degrees(warm[0]))}°`)}` : line(mains.some((room) => room.temps.length) ? "unknown" : "No room has a temperature sensor.");
    if (lens === "light" && raining()) rows.push(line("It’s raining."));
    opened();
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
    node.hidden = !!focus || (narrow || shut || squat) && lens === "light" || squat && watching();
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
    if (replay) return replay.visit.steps.map((step, i, all) => narrow && Math.abs(i - clamp(replay.step, 1, Math.max(1, all.length - 2))) > 1 ? "" : `<p class="step${i === replay.step ? " on" : i < replay.step ? " was" : ""}"><b data-no-i18n>${clockAt(step.at)}</b>${telling(step)}</p>`).join("");
    if (lens === "watch") {
      loadVisits();
      if (choosing && visits.length) return `<button type="button" class="pill" data-visits>Cameras</button>${visits.map(visitButton).join("")}`;
      const again = visits.length ? `<button type="button" class="pill replays" data-visits>${picture("play")}<span>Replay a visit</span></button>` : "";
      const cameras = list(profile().cameras).filter((id) => !home.hidden.includes(id)).slice(0, narrow ? 8 : Math.max(3, Math.floor((W - 72 - (again ? 150 : 0)) / 184)));
      return again + cameras.map(cameraTile).join("");
    }
    const lines = guests() ? [] : list(app.sensor("last_spoken")?.attributes?.log).filter((row) => row.said && Date.parse(row.time) <= stamp(t)).sort((a, b) => Date.parse(b.time) - Date.parse(a.time)).slice(0, 4);
    return lines.map((row) => `<p class="line">${own(`“${row.said}”`)}<small data-no-i18n>${clockAt(row.time)}</small></p>`).join("");
  }
  const cameraTile = (id) => {
    const url = live() ? states()[id]?.attributes?.entity_picture : "", still = url?.startsWith("/api/") ? (hass().hassUrl ? hass().hassUrl(url) : url) : "";
    return `<button type="button" class="cam ${seen(id) ? "hot" : ""}" data-camera="${esc(id)}">${still ? `<img data-still="${esc(still)}" alt="">` : "<s></s>"}<span>${own(app.name(id))}${!live() ? " <em>Live</em>" : seen(id) ? " <em>Person</em>" : ""}</span></button>`;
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
    const v = degrees(focus), age = moved(focus), lamps = lampsIn(focus), things = thingsIn(focus), mine = worksIn(focus), using = usage?.rooms.get(focus.id) || 0, seenHere = focusVisits(), notes = remembered().filter((item) => item.room === focus);
    return `<button type="button" class="pill back" data-back>Back to the house</button><div><h2 data-no-i18n>${esc(focus.name)}</h2><p class="temp">${v != null ? `<b data-no-i18n>${number(v)}°</b> ` : ""}${age == null ? "" : age < 1.5 ? "<span>Moving</span>" : age < NOW ? `<span>Last movement</span> <span>${span(age)} ago</span>` : ""}</p>${using >= .5 ? `<p class="using" style="--c:${css(effort(load(using)), .25)}">${picture("power")}<b data-no-i18n>${amount(using)}</b> ${priced(using)}</p>` : ""}${sunlit().includes(focus) ? `<p class="using sun">${picture("sun")}<span>The sun is shining in</span></p>` : ""}<small id="room-occupancy" data-no-i18n hidden></small></div>
      ${mine.length ? `<div class="things">${mine.map((work) => { const on = isOn(work), run = runOf(work), more = on && run?.done_about ? `<small>${line("done about")} ${own(run.done_about)}</small>` : on && work.kind === "tv" && live() && states()[work.id]?.attributes?.media_title ? `<small>${own(states()[work.id].attributes.media_title)}</small>` : ""; return `<button type="button" class="${on ? "on" : ""}" data-press="${esc(work.piece)}" aria-pressed="${on}">${kindPicture(work)}<span>${own(work.name)}${more}</span></button>`; }).join("")}</div>` : ""}
      ${lamps.map((lamp) => { const l = lampNow(lamp), p = l.on ? Math.round(l.v * 100) : 0; return `<div class="dimmer" style="--v:${p}%"><span></span><label>${own(lamp.name)}<b>${!knownState(lamp) ? "unknown" : l.on ? lamp.onoff || !live() ? "On" : p + "%" : "Off"}</b></label><input type="range" min="0" max="100" value="${p}" data-dim="${esc(lamp.id)}" ${lamp.onoff ? "step=\"100\"" : ""} aria-label="${esc(lamp.name)}" ${live() ? "" : "disabled"}></div>`; }).join("")}
      ${things.length ? `<div class="things">${things.map((row) => { const on = stateOf(row.id) === "on"; return `<button type="button" class="${on ? "on" : ""}" data-flip="${esc(row.id)}" aria-pressed="${knownState(row) ? on : "mixed"}">${pictured(row)}${own(row.name)}${knownState(row) ? "" : line("unknown")}</button>`; }).join("")}</div>` : ""}
      ${focus.cameras.length ? `<div class="cams">${focus.cameras.map(cameraTile).join("")}</div>` : ""}
      ${seenHere.length ? `<div class="visits">${seenHere.map(visitButton).join("")}</div>` : ""}
      ${notes.length ? `<ul class="know" data-no-i18n>${notes.map((item) => `<li>${esc(item.text)}</li>`).join("")}</ul>` : ""}`;
  }
  const drawn = {}, put = (id, html) => { if (drawn[id] === html) return false; $(id).innerHTML = drawn[id] = html; return true; };
  let holding = false;   // a slider under a finger isn't redrawn: it would be let go
  function paint() {
    if (!home || !showing) return;
    stage.dataset.lens = lens;
    stage.classList.toggle("near", !!focus);
    stage.classList.toggle("playing", !!replay);
    usage = meters.length && (lens === "power" || focus) ? powerOf(meters, meterNow) : null;
    if (usage && !live() && lens === "power") loadHourly();
    const label = shut ? "Open" : "Close", fold = $("foldw").lastElementChild;
    if (fold._s !== label) { fold._s = label; fold.textContent = label; $("clock").setAttribute("aria-label", label); }
    const at = stamp(t), date = new Date(at).toLocaleDateString(locale(), {weekday:"long", day:"numeric", month:"long"});
    if ($("time").textContent !== clockAt(at)) $("time").textContent = clockAt(at);
    if ($("date").textContent !== date) $("date").textContent = date;
    put("voice", headline());
    $("voice").classList.toggle("long", (said?.text || (star != null && lens === "mind" && remembered()[star]?.text) || "").length > 150);
    $("voice").hidden = !!focus && !said && !asking;
    if (!holding) { if (put("shelf", shelf())) stills(true); $("open").hidden = !focus; if (put("open", opened())) stills(true); }
    drawOccupancy();
    put("state", live() ? app.mode() === "listen" ? "Listening" : app.mode() === "think" || asking ? "Thinking" : app.mode() === "speak" ? "Speaking" : "Tap to talk" : "");
    const sky = weather(), out = live() && Number.isFinite(sky?.attributes?.temperature) ? `${number(sky.attributes.temperature)}°` : "";
    if ($("out").textContent !== out) $("out").textContent = out;
    const next = ahead().find((row) => row.alarm);
    put("next", live() && next ? `Alarm <span data-no-i18n>${clockAt(next.at)}</span>` : out ? "Outside" : "");
    for (const button of $("lens").children) { button.setAttribute("aria-pressed", button.dataset.lensTo === lens); if (button.dataset.lensTo === "power") button.hidden = !meters.length; }
    for (const button of $("modes").querySelectorAll("[data-quick]")) {
      const key = button.dataset.quick, state = key === "security" ? states()[list(profile().alarm)[0]] : app.sensor(key);
      button.hidden = key === "security" ? list(profile().alarm).length !== 1 : !state?.entity_id?.startsWith("switch.");
      button.setAttribute("aria-pressed", key === "security" ? /^armed/.test(state?.state || "") : state?.state === "on");
    }
    $("now").hidden = live();
    if (+$("when").value !== t) $("when").value = t;
    $("when").setAttribute("aria-valuetext", clockAt(at));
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
    $("day").hidden = !past;
    if (!past) return;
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
    hope(id, on ? "on" : "off", more.brightness_pct ? more.brightness_pct / 100 : undefined);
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
    if (what === "on" || what === "off") send(work.id, what === "on");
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
  const tapRoom = (room) => {
    if (!live()) return backNow();
    const lamps = lampsIn(room).filter((lamp) => !DOWN.includes(states()[lamp.id]?.state));
    if (!lamps.length) return look(room);
    const on = lamps.some(lit);
    for (const lamp of lamps) if (lit(lamp) === on) send(lamp.id, !on);
    hot = room;
    setTimeout(() => { if (hot === room) { hot = null; wake(); } }, 260);
    fire("lights"); paint();
  };
  const look = (room) => { focus = room; star = null; hot = null; if (room) shut = false; layout(); paint(); loadOccupancy(); };
  const backNow = () => { if (replay) return stopReplay(); t = NOW; layout(); paint(); };
  const setLens = (to) => { if (replay) stopReplay(); choosing = false; lens = to; star = null; focus = null; fire(FIRES[to]); if (to === "mind") loadKnown(); layout(); paint(); };
  const fold = (to = !shut) => { if (replay) { stopReplay(); to = false; } shut = to; if (shut) focus = null; layout(); paint(); };
  let quiet = 0;
  const say = (text, ours) => {
    const words = plain(text);
    said = {ours, text:text.slice(0, 600), rooms:mains.filter((room) => plain(room.name).length > 2 && words.includes(plain(room.name))).slice(0, 4)};
    clearTimeout(quiet);
    quiet = setTimeout(() => { said = null; paint(); }, clamp(text.length * 70, 7500, 40000));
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
  root.addEventListener("pointerdown", (event) => { closing = app.closeDrawer(); if (closing) event.stopPropagation(); }, true);
  root.addEventListener("click", (event) => { if (closing) { closing = false; event.stopPropagation(); event.preventDefault(); } }, true);
  root.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (heldFired) { heldFired = false; return; }
    const x = button.dataset;
    if ("leave" in x) app.leave();
    else if (button.id === "talk") app.talk();
    else if ("fold" in x) fold();
    else if (button.id === "clock") fold();
    else if (button.id === "now") backNow();
    else if (x.lensTo) setLens(x.lensTo);
    else if (x.quick) app.quick(x.quick);
    else if (x.flip) flip(x.flip);
    else if (x.press) press(x.press);
    else if (x.replay) { const visit = visits.find((row) => String(row.from) === x.replay); if (visit) play(visit); }
    else if ("visits" in x) { choosing = !choosing; paint(); }
    else if (x.look) look(roomOf(x.look));
    else if ("back" in x) look(null);
    else if (x.star) { star = star === +x.star ? null : +x.star; if (star != null) fire("ai"); paint(); }
    else if (x.camera) app.cameras(x.camera);
    else if (x.info) app.info(x.info);
    else if ("allOff" in x) { for (const lamp of [...home.lamps, ...home.looseLamps].filter(lit)) send(lamp.id, false); fire("lights"); paint(); }
  });
  // press and hold a lamp or a thing for Home Assistant's own details
  root.addEventListener("pointerdown", (event) => {
    heldFired = false; clearTimeout(held);
    const over = event.target.closest?.("[data-flip],[data-press]")?.dataset, id = over?.flip || works.find((work) => work.piece === over?.press)?.id;
    if (id) held = setTimeout(() => { heldFired = true; if (navigator.vibrate) navigator.vibrate(30); app.info(id); }, 550);
  });
  for (const type of ["pointerup", "pointercancel", "pointerleave"]) root.addEventListener(type, () => clearTimeout(held));
  root.addEventListener("input", (event) => {
    const input = event.target;
    if (input.dataset.dim) {
      holding = true;
      const lamp = home.lamps.find((q) => q.id === input.dataset.dim), v = input.value / 100, box = input.parentNode;
      hope(lamp.id, v > .01 ? "on" : "off", v);
      box.style.setProperty("--v", input.value + "%");
      box.querySelector("b").textContent = v > .01 ? lamp.onoff ? "On" : input.value + "%" : "Off";
      wake();
    } else if (input.id === "target") {
      holding = true;
      aim = +input.value;
      const share = (aim - input.min) / (input.max - input.min), left = parseFloat(input.style.left) + share * parseFloat(input.style.width);
      input.nextSibling.style.left = left + "%";
      input.nextSibling.lastElementChild.textContent = number(aim) + "°";
      $("mark").setAttribute("x", left * 10 - 2.5);
    } else if (input.id === "when") {
      if (replay) stopReplay();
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
    if (input.dataset.dim) { dim(home.lamps.find((q) => q.id === input.dataset.dim), input.value / 100); fire("lights"); }
    else if (input.id === "target") {
      const heating = thermostat();
      if (heating) hass().callService("climate", "set_temperature", {entity_id:heating.id, temperature:+input.value});
      setTimeout(() => { aim = null; paint(); }, 4000);
      fire("climate");
    } else return;
    paint();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && focus) look(null);
    event.stopPropagation();   // Home Assistant's own one-letter shortcuts aren't for words being typed here
  });
  $("ask").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $("q").value.trim();
    if (!text) return $("q").focus();
    $("q").value = ""; $("q").blur();
    ask(text);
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
      for (const height of [.15, .6, 1]) {
        plane.constant = -height;
        const p = line3.intersectPlane(plane, new T.Vector3()), room = p && [...F.inside, ...(gardens() ? F.rooms : [])].find((q) => p.x > q.r[0] && p.x < q.r[2] && p.z > q.r[1] && p.z < q.r[3]);
        if (room) return partOf(home, room);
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
    for (const height of [1, .7, .4, .1]) {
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
  canvas.addEventListener("pointerdown", (event) => {
    const p = at(event);
    if (replay) { stopReplay(); return; }
    if (shut && !inBox(p)) return;
    canvas.setPointerCapture(event.pointerId);
    grab = shut ? {turn:true, x:p[0], from:spin} : {room:under(p), piece:pieceUnder(p), x:p[0]};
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
    if (grab.turn) {
      if (Math.abs(dx) > 8) grab.moved = turning = true;
      if (grab.moved) { spin = grab.from + dx / 160; layout(); }
      return;
    }
    if (Math.abs(dx) > 14) grab.moved = true;
    if (!grab.moved || !grab.room || !live()) return;
    grab.lamps ??= lampsIn(grab.room).filter((lamp) => !lamp.onoff && !DOWN.includes(states()[lamp.id]?.state)).map((lamp) => [lamp, lampNow(lamp).v]);
    for (const row of grab.lamps) { row[2] = clamp(row[1] + dx / 260, 0, 1); hope(row[0].id, row[2] > .02 ? "on" : "off", row[2]); }
    paint();
  });
  const letGo = (tapped) => {
    const g = grab;
    grab = null; turning = false; hot = null;
    wake();
    if (!g || !tapped) return;
    if (g.turn) { if (!g.moved) fold(false); return; }
    if (g.moved) { for (const [lamp, , v] of g.lamps || []) if (v !== undefined) dim(lamp, v); return; }
    if (g.piece) return press(g.piece);
    if (g.room && focus) { if (g.room === focus) tapRoom(focus); else look(null); }
    else if (g.room) { if (lens === "light") tapRoom(g.room); else look(g.room); }
    else if (focus) look(null);
  };
  canvas.addEventListener("pointerup", () => letGo(true));
  canvas.addEventListener("pointercancel", () => letGo(false));

  /* ---------- Running ---------- */
  let showing = false, gone = false, raf = 0, houseAt = 0, orbAt = 0, stale = 0, paintedAt = 0, minuteNow = 0, broken = false;
  const lively = () => replay || (lens === "power" && usage?.total >= 5) || works.some((work) => work.k || isOn(work)) || raining() || openNow().length || said || lens === "mind" || mains.some((room) => (moved(room) ?? 99) < 12);
  let idle = false, idleAt = 0, frameAt = 0, frames = 0, spent = 0;
  /* Too slow: draw fewer pixels. If that brings nothing, the pixels weren't what was slow, so put them back and leave it. */
  function ease(now) {
    const took = now - frameAt;
    frameAt = now;
    if (enough || took <= 0 || took > 1000) return;
    if (++frames <= 10) return;   // the first few after a change are spent on the change
    spent += took;
    if (frames < 50) return;
    const each = spent / (frames - 10);
    frames = spent = 0;
    if (tried && each > tried.each * .93) { sharp = tried.sharp; enough = true; }
    else if (each > SMOOTH && density() > SOFTEST) { tried = {each, sharp}; sharp = Math.max(SOFTEST, density() * .8); }
    else { tried = null; return; }
    size();
  }
  function loop(now) {
    raf = requestAnimationFrame(loop);
    if (document.hidden || !W) return;
    ease(now);
    if (!baked) { baked = bake(9); wake(); } else castSun(9);
    if (stale && now - paintedAt > 200) { stale = 0; paintedAt = now; paint(); }
    if (now - idleAt > 500) {
      idleAt = now;
      idle = !lively();
      for (const [id, ask] of waiting) if (Date.now() > ask.until) { waiting.delete(id); stale = 1; }
      if (lens === "watch" || focus?.cameras.length) stills();
      if (home) { followSun(); loadPictures(); }
      const minute = Math.floor(Date.now() / MINUTE);
      if (minute !== minuteNow) {
        if (minuteNow) { if (minute % 5 === 0) trace(); loadPast(); }
        minuteNow = minute; stale = 1;
      }
    }
    if (now - houseAt >= (dirty ? 14 : idle ? 1e9 : 48)) {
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
  const poke = () => { clearTimeout(rest); if (showing) rest = setTimeout(() => { if (replay) stopReplay(); t = NOW; said = null; choosing = false; fold(true); }, 120000); };   // left alone, it closes itself up
  for (const type of ["pointerdown", "keydown", "input"]) root.addEventListener(type, poke, true);
  canvas.addEventListener("webglcontextlost", (event) => { event.preventDefault(); broken = true; $("broken").hidden = false; });
  canvas.addEventListener("webglcontextrestored", () => { broken = false; $("broken").hidden = true; homeKey = ""; api.refresh(); });

  /* what this view shows: anything else changing draws nothing */
  function note() {
    const p = profile(), cameras = list(p.cameras);
    minded = new Set([...watched(), ...home.looseLamps.map((row) => row.id), ...home.looseThings.map((row) => row.id), ...mains.flatMap((room) => room.temps),
      ...list(p.climate), ...works.map((work) => work.id), ...cameras, ...cameras.map(personSensor), ...list(p.alarm), ...list(p.speakers), ...Object.values(p.sensors || {}).filter(Boolean)]);
  }

  const api = {
    el,
    get showing() { return showing; },
    show() {
      if (showing || gone) return;
      showing = true;
      frames = spent = 0;
      resize.observe(stage);
      size();
      api.refresh();
      raf = requestAnimationFrame(loop);
      setTimeout(loadPast, 900);
      if (lens === "mind") loadKnown();
      poke();
    },
    hide() {
      if (!showing) return;
      showing = false;
      occupancyRead = occupancyResult = null;
      cancelAnimationFrame(raf);
      clearTimeout(rest);
      resize.disconnect();
      returnOrb();
    },
    /* the rooms, the plan or the entities changed: put the house together again, but only if something in it is different */
    refresh() {
      if (!showing) return;
      const next = inventory(hass(), profile()), made = houseOf(hass(), next, app.plan());
      const key = JSON.stringify(made);
      stock = next;
      links = wants("working") ? linksOf(hass(), next, made, runs()) : [];
      const measured = wants("power") ? metersOf(hass(), made) : [];
      if (key === homeKey) { meters = measured; settleWorks(); if (lens === "power" && !meters.length) lens = "light"; note(); return paint(); }
      const was = focus?.id, first = !homeKey;
      homeKey = key;
      replay = null; meters = measured; visitsAt = hourlyAt = 0;
      home = squeeze(made);
      mains = home.rooms.filter((room) => !room.of);
      focus = mains.find((room) => room.id === was) || null;
      hot = null;
      for (const node of tags.values()) node.remove();
      tags.clear();
      settleWorks();
      if (lens === "power" && !meters.length) lens = "light";
      note();
      build(); settleKnown(); layout();
      if (first) orbNow = {...orb};
      for (const F of FL) Object.assign(F.c, F.g, first && {d:0});
      paint();
    },
    /* new states: remembered for the strip, and drawn at the next chance */
    changed(before, after) {
      if (!home || ![...minded].some((id) => before[id] !== after[id]) && !((lens === "power" || focus) && meters.some(({id}) => before[id] !== after[id]))) return;
      for (const id of waiting.keys()) if (before[id] !== after[id]) waiting.delete(id);
      if (past) for (const id of Object.keys(past)) if (before[id]?.state !== after[id]?.state && after[id]) past[id].push([Date.now(), after[id].state]);
      stale = 1;
    },
    dispose() {
      api.hide();
      gone = true;
      clearTimeout(quiet);
      FL.splice(0).forEach(free);
      beam.mesh.geometry.dispose(); beam.mesh.material.dispose();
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
      return {shut, lens, focus:focus?.name || null, gardens:uni.uOut.value > .5, live:live(), cut, baked, broken, day:!$("day").hidden, asking, rooms:mains.map((room) => room.name),
        works:works.map((work) => ({piece:work.piece, kind:work.kind, id:work.id, on:isOn(work), k:work.k})), power:usage && {total:usage.total, rooms:Object.fromEntries(usage.rooms)}, meters:meters.length,
        laid:FL.flatMap((F) => F.pictures).filter((one) => one.on.value > .5).map((one) => one.camera.id), visits:visits.length, replay:replay && {at:replay.at, step:replay.step, end:replay.reel.end},
        sun:{...sunNow, done:Boolean(sunDir?.done), rooms:sunlit().map((room) => room.name)}, swing:FL.flatMap((F) => F.openings).filter((o) => o.sensor).map((o) => [o.sensor, o.swing ?? null]), lamps:home.lamps.length, things:home.things.length,
        drawnOpen:FL.flatMap((F) => F.openings).filter((o) => o.sensor && stateOf(o.sensor) === "on").map((o) => `${o.gate ? "gate" : o.door ? "door" : "window"} ${o.sensor}`),
        calls:gl.info.render.calls, triangles:gl.info.render.triangles, settled:!dirty, density:gl.getPixelRatio(), orbDensity:holo?.r?.getPixelRatio(),
        parts:shut ? {house:onScreen(FL[0], outline)} : Object.fromEntries(FL.map((F) => ["floor" + F.f, onScreen(F, F.pts)])), orb:[orb.x - orb.r, orb.y - orb.r, orb.x + orb.r, orb.y + orb.r]};
    },
    at:(room) => { const q = mains.find((r) => r.name === room), F = FL[q.f]; F.group.updateMatrixWorld(); v3.set((q.r[0] + q.r[2]) / 2, .15, (q.r[1] + q.r[3]) / 2).applyMatrix4(F.group.matrixWorld).project(cam); return [(v3.x + 1) / 2 * W, (1 - v3.y) / 2 * V]; },
  };
  return api;
}
