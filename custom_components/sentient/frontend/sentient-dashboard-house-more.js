/* What else the house view works out: where music is playing and whether it can move, what is left on before everybody goes,
 * the way out, where heat gets away, the weather and the time of year outside, and how a room could look. Only sums and
 * look-ups, no drawing and no calls, so each can be checked on its own.
 */
import {flightsOf} from "./sentient-dashboard-house-ground.js";
import {areaIdOf, hostOf, isGate, partOf, wallsOf} from "./sentient-dashboard-house-plan.js";
import {SPEAKERS} from "./sentient-dashboard-house-live.js";

const list = (value) => Array.isArray(value) ? value : [];
const DOWN = ["unavailable", "unknown", undefined, null, ""];
const tight = (text) => String(text || "").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
const nameOf = (hass, id) => hass.states?.[id]?.attributes?.friendly_name || id.split(".").at(-1).replaceAll("_", " ");
const shown = (hass, id) => { const row = hass.entities?.[id]; return !row?.hidden_by && !row?.hidden && !row?.disabled_by; };
export const mainsOf = (home) => home.rooms.filter((room) => !room.of);

/* ---------- Music ---------- */
const TV = /\btvs?\b|television|telly|fernseher|télé|televis/i;
const PLAYS = ["playing", "buffering"], JOINS = 524288;
/* Every speaker that is in a room of this house: by its area, or by the piece of furniture it was given to. links: {piece room, id}. */
export function playersOf(hass, home, placed = new Map()) {
  const gone = new Set(home.hidden), rooms = mainsOf(home), rows = [];
  for (const id of Object.keys(hass.states || {})) {
    if (!id.startsWith("media_player.") || !shown(hass, id) || gone.has(id)) continue;
    const name = nameOf(hass, id), area = areaIdOf(hass, id), room = placed.get(id) || rooms.find((one) => area && one.area === area)?.id;
    if (room && !(TV.test(name) || hass.states[id].attributes?.device_class === "tv")) rows.push({id, name, room, platform:hass.entities?.[id]?.platform || "", placed:placed.has(id)});
  }
  return rows;
}
/* What is playing in each room. A speaker often shows up more than once; the one that knows the track speaks for the room. */
export function musicOf(hass, players) {
  const rooms = new Map();
  for (const player of players) {
    const state = hass.states[player.id], more = state?.attributes || {};
    if (!PLAYS.includes(state?.state)) continue;
    const row = {...player, title:more.media_title || "", artist:more.media_artist || more.app_name || "", volume:more.volume_level, score:(more.media_title ? 2 : 0) + (player.platform === "music_assistant" ? 1 : 0)};
    if (!rooms.has(player.room) || rooms.get(player.room).score < row.score) rooms.set(player.room, row);
  }
  return rooms;
}
/* How music can go from one speaker to another room: {to, how}. "queue": Music Assistant hands over what is playing; "join": the
   new speaker joins and the old one leaves; null when neither works between these two. */
export function handover(hass, from, players, room) {
  const there = players.filter((player) => player.room === room && player.id !== from.id && !DOWN.includes(hass.states[player.id]?.state));
  const queue = from.platform === "music_assistant" && hass.services?.music_assistant?.transfer_queue && there.find((player) => player.platform === "music_assistant");
  if (queue) return {to:queue, how:"queue"};
  const groups = (id) => ((hass.states[id]?.attributes?.supported_features || 0) & JOINS) > 0;
  const join = groups(from.id) && there.find((player) => player.platform === from.platform && groups(player.id));
  return join ? {to:join, how:"join"} : null;
}

/* ---------- Leaving, and going to bed ---------- */
/* What is still open or on, the most important first. on: {open, lamps, things, works, music} as the house shows them now.
   night: what is in a bedroom is left alone, apart from a door to the outside. steady: chosen in Settings as fine to leave on. */
export function leftOn(home, {open = [], lamps = [], things = [], works = [], music = []}, night = false) {
  const steady = new Set(home.steady), rooms = new Map(home.rooms.map((room) => [room.id, partOf(home, room)])), rows = [], had = new Set();
  const sleeps = (id) => night && ["bedroom", "kids"].includes(rooms.get(id)?.kind);
  const add = (row, kind, more) => { if (steady.has(row.id) || had.has(row.id)) return; had.add(row.id); rows.push({id:row.id, name:row.name, room:rooms.get(row.room)?.id || "", kind, ...more}); };
  for (const row of open) if (!sleeps(row.room) || row.door) add(row, "open", {minutes:row.minutes, door:row.door});
  for (const row of works) if (["cooker", "oven", "stove", "fireplace", "heater", "kettle", "toaster"].includes(row.kind)) add(row, "hot", {piece:row.piece, can:row.can});
  for (const row of lamps) if (!sleeps(row.room)) add(row, "light", {can:true});
  for (const row of works) if (!sleeps(row.room)) add(row, SPEAKERS.includes(row.kind) ? "music" : "thing", {piece:row.piece, can:row.can});
  for (const row of things) if (!sleeps(row.room)) add(row, "thing", {can:true});
  for (const row of music) if (!sleeps(row.room)) add(row, "music", {can:true});
  return rows;
}

/* ---------- What needs seeing to ---------- */
/* Where something is on the house: its own area, its device's, or the room its name says. */
export function roomFor(hass, home, {entity_id, device_id, name}) {
  const rooms = mainsOf(home), area = entity_id && areaIdOf(hass, entity_id) || hass.devices?.[device_id]?.area_id;
  return rooms.find((room) => area && room.area === area)
    || rooms.filter((room) => tight(room.name).length > 3 && tight(name).includes(tight(room.name))).sort((a, b) => b.name.length - a.name.length)[0] || null;
}
export function troublesOf(hass, home, issues) {
  return list(issues).filter((row) => ["battery", "offline", "stuck"].includes(row.kind)).map((row, i) => ({
    key:`${row.kind}-${row.entity_id || row.device_id || i}`, kind:row.kind, name:String(row.name || "").replace(/\s+battery( level)?$/i, ""), level:row.level ?? null, id:row.entity_id || "", since:row.since,
    room:roomFor(hass, home, row)?.id || ""}));
}

/* ---------- The way out ---------- */
/* From each room to the nearest outside door, by the doors and stairs that are drawn. A way through a wall with no door drawn in it
   counts as further, so it is only used where nothing better is known, and says so (unsure). */
export function waysOut(home) {
  const angled=new Set(home.rooms.filter(r=>r.angle_pair).map(r=>r.f));
  const points = [], inside = home.rooms.filter((room) => !room.out&&!angled.has(room.f));
  const at = (room, side, part) => { const [a, b, c, d] = room.r; return "NS".includes(side) ? [a + (c - a) * part, side === "N" ? b : d] : [side === "W" ? a : c, b + (d - b) * part]; };
  const within = (f, [x, z], slack = .02) => inside.find(({f:g, r:[a, b, c, d]}) => g === f && x > a - slack && x < c + slack && z > b - slack && z < d + slack);
  const joined = new Set(), pair = (a, b) => [a.id, b.id].sort().join();
  const walls = home.floors.map((_, f) => wallsOf(home, f));
  for (const opening of home.openings) {
    const room = hostOf(home, opening.room);
    if (!opening.door || !room?.r || angled.has(room.f) || room.out || room.kind === "shed" || opening.gate && !opening.inner) continue;
    const p = at(room, opening.side, opening.at), flat = "NS".includes(opening.side);
    const wall = walls[room.f].find((one) => one.o === (flat ? "x" : "z") && Math.abs(one.c - p[flat ? 1 : 0]) < .06 && one.a <= p[flat ? 0 : 1] + .02 && one.b >= p[flat ? 0 : 1] - .02);
    const other = wall?.rooms.find((one) => one.id !== room.id);
    if (other) { joined.add(pair(room, other)); points.push({f:room.f, p, rooms:[room.id, other.id], more:0}); }
    else if (!opening.inner) points.push({f:room.f, p, rooms:[room.id], exit:opening, more:0});
  }
  for (let i = 0; i < inside.length; i++) for (let k = i + 1; k < inside.length; k++) {   // two parts of one room, or two rooms that only share a wall
    const a = inside[i], b = inside[k];
    if (a.f !== b.f || joined.has(pair(a, b))) continue;
    const [x0, z0, x1, z1] = [Math.max(a.r[0], b.r[0]), Math.max(a.r[1], b.r[1]), Math.min(a.r[2], b.r[2]), Math.min(a.r[3], b.r[3])];
    if (x1 - x0 < -.03 || z1 - z0 < -.03 || Math.max(x1 - x0, z1 - z0) < .6) continue;
    const one = partOf(home, a) === partOf(home, b);
    points.push({f:a.f, p:[(x0 + x1) / 2, (z0 + z1) / 2], rooms:[a.id, b.id], more:one ? 0 : 12, unsure:!one});
  }
  const flights = flightsOf(home.stairs), ends = ({r:[a, b, c, d], up}) => {
    const x = (a + c) / 2, z = (b + d) / 2;
    return {N:[[x, d], [x, b]], S:[[x, b], [x, d]], E:[[a, z], [c, z]], W:[[c, z], [a, z]]}[up];
  };
  for (const flight of flights) {   // two flights with a half landing between them are one way up: the foot of the first to the head of the second
    if (flight.leg === 2) continue;
    const stair = flight.whole, last = flight.leg ? flights.find((one) => one.first === stair).whole : stair, [low] = ends(stair), [, high] = ends(last);
    const middle = ({r:[a, b, c, d]}) => [(a + c) / 2, (b + d) / 2];
    const under = within(stair.f, low) || within(stair.f, middle(stair)), over = within(stair.f + 1, high) || within(stair.f + 1, middle(last));
    if (!under || !over) continue;
    points.push({f:stair.f, p:low, rooms:[under.id], stair:points.length + 1, more:0}, {f:stair.f + 1, p:high, rooms:[over.id], stair:points.length, more:0});
  }
  /* outwards from every outside door at once: how far each point is from one, and which point comes next */
  const best = points.map((point) => point.exit ? 0 : Infinity), next = points.map(() => -1), done = new Set();
  const gap = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  for (;;) {
    let i = -1;
    best.forEach((v, k) => { if (!done.has(k) && v < Infinity && (i < 0 || v < best[i])) i = k; });
    if (i < 0) break;
    done.add(i);
    points.forEach((point, k) => {
      if (done.has(k) || k === i) return;
      const step = points[i].stair === k ? 4 : point.f === points[i].f && point.rooms.some((id) => points[i].rooms.includes(id)) ? gap(point.p, points[i].p) : Infinity;
      if (best[i] + step + point.more < best[k]) { best[k] = best[i] + step + point.more; next[k] = i; }
    });
  }
  return inside.filter((room) => room.kind !== "well").flatMap((room) => {
    const from = [(room.r[0] + room.r[2]) / 2, (room.r[1] + room.r[3]) / 2];
    let i = -1, far = Infinity;
    points.forEach((point, k) => { const v = best[k] + gap(point.p, from); if (point.f === room.f && point.rooms.includes(room.id) && v < far) { far = v; i = k; } });
    if (i < 0) return [];
    const steps = [{f:room.f, p:from}];
    let unsure = false, exit = null;
    for (let k = i; k >= 0; k = next[k]) { steps.push({f:points[k].f, p:points[k].p, ...(points[k].stair !== undefined && {stair:1})}); unsure ||= Boolean(points[k].unsure); exit = points[k].exit || exit; }
    return exit ? [{room:room.id, steps, exit:exit.id, name:exit.name, unsure, far}] : [];
  });
}
/* Anything that says there is danger now: smoke, gas, carbon monoxide, or water where it shouldn't be. */
const DANGER = {smoke:"smoke", gas:"smoke", carbon_monoxide:"smoke", heat:"", moisture:"water", safety:""};
export const hazardsOf = (hass, home) => Object.keys(hass.states || {}).filter((id) => id.startsWith("binary_sensor.") && hass.states[id].state === "on" && DANGER[hass.states[id].attributes?.device_class] && shown(hass, id)
  && !/\b(window|rain|plant|soil)\b/i.test(nameOf(hass, id))).map((id) => ({id, name:nameOf(hass, id), kind:DANGER[hass.states[id].attributes.device_class], room:roomFor(hass, home, {entity_id:id, name:nameOf(hass, id)})?.id || ""}));

/* ---------- Heat getting away ---------- */
/* Doors and windows to the outside, open a while in a room that is being heated. warm: the rooms with heating on, or true for the lot. */
export const escaping = (home, open, warm) => open.filter((row) => {
  const room = row.opening && !row.opening.inner && partOf(home, home.rooms.find((one) => one.id === row.opening.room));
  return room && !room.out && row.minutes >= 2 && (warm === true || warm.has(room.id));
});

/* ---------- Outside ---------- */
const RAIN = {rainy:.6, pouring:1, "lightning-rainy":1, "snowy-rainy":.5, hail:.8}, SNOW = {snowy:1, "snowy-rainy":.6};
const METRES = {"km/h":1 / 3.6, "mph":.447, "m/s":1, "kn":.514, "ft/s":.305};
/* The weather as something to draw: each from 0 to 1. up: how high the sun is, in degrees. */
export function skyOf(state, more = {}, up = 90) {
  const wind = Number.isFinite(more.wind_speed) ? more.wind_speed * (METRES[more.wind_speed_unit] ?? 1 / 3.6) : ["windy", "windy-variant", "exceptional"].includes(state) ? 11 : 0;
  const wet = RAIN[state] || SNOW[state] || state === "fog" || /^lightning/.test(state || "");
  return {rain:RAIN[state] || 0, snow:SNOW[state] || 0, fog:state === "fog" ? 1 : 0, storm:/^lightning/.test(state || "") ? 1 : 0, 
    cloud:Math.max(wet ? .85 : 0, Number.isFinite(more.cloud_coverage) ? more.cloud_coverage / 100 : state === "cloudy" ? .9 : ["partlycloudy", "windy-variant"].includes(state) ? .5 : 0),
    wind:Math.max(0, Math.min(1, (wind - 5) / 11)), night:Math.max(0, Math.min(1, (-up - 1) / 7))};
}
/* Keep the entire sky decoration in a band above the highest projected point of the house.
   On small screens fit the bodies to the available band rather than letting them overlap the roof. */
const BODY_EXTENT = 2.4, SKY_GAP = 8;
export function skyBand([x0, y0, x1], ceiling, roofTop, preferredRadius) {
  const bottom = Math.min(y0, roofTop) - SKY_GAP, height = Math.max(0, bottom - ceiling);
  const radius = Math.min(preferredRadius, height / (BODY_EXTENT * 2 + .8), Math.max(0, x1 - x0) / (BODY_EXTENT * 2));
  return {box:[x0, ceiling, x1, bottom], radius};
}
/* Keep the real azimuth and relative elevation, but draw within the reserved space above the whole house. */
export function inSky({up, round}, front, turned, [x0, y0, x1, y1], r) {
  const across = Math.sin((round - front) * Math.PI / 180) * Math.cos(turned) - Math.cos((round - front) * Math.PI / 180) * Math.sin(turned);
  const extent = r * BODY_EXTENT, x = (x0 + x1) / 2 + across * Math.max(0, (x1 - x0) / 2 - extent);
  const top = y0 + extent, bottom = y1 - extent;
  const y = bottom - Math.sqrt(Math.max(0, Math.sin(up * Math.PI / 180))) * Math.max(0, bottom - top);
  return [x, y];
}
/* The lit part of the moon as an outline round 0,0. In the north it grows from the right. */
export function moonShape(phase, r, south) {
  const k = Math.cos(phase * 2 * Math.PI), first = phase < .5;   // k: how far the edge of the dark is across it
  return `M0 ${-r}A${r} ${r} 0 0 ${first !== south ? 1 : 0} 0 ${r}A${(Math.abs(k) * r).toFixed(2)} ${r} 0 0 ${(k > 0) === (first !== south) ? 0 : 1} 0 ${-r}Z`;
}
/* Clouds: how far across the sky each is, how far down its own space over the house, and how big. The first goes over the sun or the moon. */
const CLOUDS = [[.5, .5, 1], [.1, .8, 1.15], [.93, .7, .95], [.3, .2, .8], [.74, .1, .75]];
export const cloudsOf = (cover) => cover < .1 ? [] : CLOUDS.slice(0, Math.max(1, Math.round(cover * CLOUDS.length)));
const CLOUD_UP = .2, CLOUD_DOWN = .19, CLEAR = 8;   // how far a cloud is drawn above and below its middle, for its width, and what is left between it and the roof
/* Every cloud over the house, never behind it: it stays between the top of the sky and the highest roof under it, gets smaller where
   there is less room, and isn't drawn where there is none. first: the sun or the moon, for the first cloud to go over. */
export function cloudPlaces(cover, [x0, y0, x1, y1], ceiling, roof, size, first, r) {
  const set = [], low = y0 + (y1 - y0) * .3;
  return cloudsOf(cover).map(([u, v, big], i) => {
    let wide = size * big;
    const inside = (x) => Math.max(x0 + wide / 2, Math.min(x1 - wide / 2, x));
    let x = inside(!i && first ? first[0] - r * 1.5 * (1 - cover) : x0 + wide / 2 + (x1 - x0 - wide) * u);
    for (const [a, , c] of set) { const gap = (c + wide) * .43; if (Math.abs(a - x) < gap) x = inside(a + (x < a ? -gap : gap)); }   // it moves along for one that is there already
    const under = Math.min(low, ...[-.44, -.22, 0, .22, .44].map((k) => roof(x + wide * k))) - CLEAR;
    wide = Math.min(wide, (under - ceiling) / (CLOUD_UP + CLOUD_DOWN));
    const top = ceiling + wide * CLOUD_UP, bottom = under - wide * CLOUD_DOWN, y = !i && first ? Math.max(top, Math.min(bottom, first[1] + r * .5)) : top + Math.min(bottom - top, 46) * v;
    const clear = wide > size * .45 && set.every(([a, b, c]) => Math.abs(a - x) > (c + wide) * .42 || Math.abs(b - y) > (c + wide) * .26);   // never one across another
    if (clear) set.push([x, y, wide]);
    return {x, y, wide, clear};
  });
}
/* What time of year it is outside. date: the house's own local time. */
export function seasonOf(date, latitude = 50, country = "") {
  const m = date.getMonth() + 1, d = date.getDate(), h = date.getHours(), day = m * 100 + d;
  if (day === 1231 && h >= 20 || day === 101 && h < 2) return {is:"christmas", fireworks:1};
  if (day >= 1201 || day <= 106) return {is:"christmas"};
  if (day >= 1024 && day <= 1031) return {is:"halloween"};
  if (day === 1105 && country === "GB" && h >= 17) return {is:"leaves", fireworks:1};
  if (day === 214) return {is:"hearts"};
  const at = latitude < 0 ? (m + 5) % 12 + 1 : m;
  if (Math.abs(latitude) < 20) return {is:""};
  return {is:at >= 3 && at <= 5 ? "blossom" : at >= 6 && at <= 8 ? "fireflies" : at >= 9 && at <= 11 ? "leaves" : ""};
}

/* ---------- How a room looks ---------- */
export const MOODS = [["bright", "Bright", 1, 4000], ["cosy", "Cosy", .45, 2500], ["film", "Film", .14, 2200], ["night", "Night light", .04, 2000]];
export const TINTS = [["#ffb066", 2200], ["#ffd2a1", 2900], ["#fff1e0", 4000], ["#dfeaff", 6000]];
export const HUES = [[0, 100], [28, 100], [48, 95], [120, 90], [178, 95], [220, 100], [275, 90], [325, 85]];
const COLOURS = ["hs", "xy", "rgb", "rgbw", "rgbww"];
export const canTint = (state) => list(state?.attributes?.supported_color_modes).some((mode) => mode === "color_temp" || COLOURS.includes(mode));
export const canColour = (state) => list(state?.attributes?.supported_color_modes).some((mode) => COLOURS.includes(mode));
export const canDim = (state) => list(state?.attributes?.supported_color_modes).some((mode) => mode !== "onoff");
/* What to ask of one lamp for a mood: nothing it can't do. */
export function moodFor(state, [, , bright, warmth]) {
  if (!canDim(state)) return bright > .3 ? {on:true} : {on:false};
  const [low, high] = [state.attributes.min_color_temp_kelvin || 2000, state.attributes.max_color_temp_kelvin || 6500];
  return {on:true, brightness_pct:Math.max(1, Math.round(bright * 100)), ...(canTint(state) && {color_temp_kelvin:Math.max(low, Math.min(high, warmth))})};
}
/* The scenes that belong to a room: in its area, or named after it. */
export function scenesOf(hass, room) {
  return Object.keys(hass.states || {}).filter((id) => id.startsWith("scene.") && shown(hass, id) && (areaIdOf(hass, id) ? areaIdOf(hass, id) === room.area : tight(room.name).length > 3 && tight(nameOf(hass, id)).includes(tight(room.name))))
    .map((id) => ({id, name:nameOf(hass, id)})).sort((a, b) => a.name.localeCompare(b.name)).slice(0, 8);
}

/* ---------- What the house should turn to ---------- */
const FACE = {N:Math.PI, S:0, E:-Math.PI / 2, W:Math.PI / 2};
/* How far round to turn the shut house so a side of it is in front, by the shortest way. */
export const facing = (side, spin) => { const to = FACE[side] + .5, full = Math.PI * 2; return to + Math.round((spin - to) / full) * full; };
/* The outside wall of a room that says the most: its longest, or its garden's side. */
export function sideOf(home, room) {
  if (!room) return "";
  if (room.out) return home.rooms.every((one) => one.out || one.f !== room.f || one.r[1] >= room.r[3] - .05) ? "N" : "S";
  const mine = home.rooms.filter((one) => partOf(home, one) === room), long = new Map();
  for (const wall of wallsOf(home, room.f)) {
    const one = wall.outer && mine.find((part) => part === wall.rooms[0]);
    if (!one) continue;
    const side = wall.o === "x" ? Math.abs(one.r[1] - wall.c) < .03 ? "N" : "S" : Math.abs(one.r[0] - wall.c) < .03 ? "W" : "E";
    long.set(side, (long.get(side) || 0) + wall.b - wall.a);
  }
  return [...long].sort((a, b) => b[1] - a[1])[0]?.[0] || "";
}
export const gateLike = (home, opening) => isGate(opening, hostOf(home, opening.room));

/* Words somebody typed or said, matched to rooms of the house: the rooms Sentient is talking about. */
export const roomsSaid = (home, text) => { const words = tight(text); return mainsOf(home).filter((room) => tight(room.name).length > 2 && words.includes(tight(room.name))).slice(0, 4); };
