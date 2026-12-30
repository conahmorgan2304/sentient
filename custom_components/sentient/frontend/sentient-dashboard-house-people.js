/* Where somebody outside is right now: from their feet in a camera's picture to a spot on the ground, and a figure that walks
 * from one such spot to the next.
 *
 * A figure is only ever at, or on its way to, a place where a camera really saw somebody's feet. It never walks on by itself. When
 * the feet are out of the picture it isn't known where they are, so the camera's ground is lit in place of a figure; when nobody
 * is seen any more, the last real spot is marked for a minute and then forgotten.
 */
import {FLAT, lensesOf, lookDown} from "./sentient-dashboard-house-plan.js";
import {partWay} from "./sentient-dashboard-house-story.js";

export const RING = 60, QUIET = 20;   // seconds: how long the last spot stays marked, and how long without a word before the camera's own sensor is asked
const EDGE = .985, OVER = .75, SAME = 1.5, STEP = .1;

/* The way a point of the picture lies from the camera: how far across the plan it goes for every metre down. The other way round
   from seenAt. null: level or above, where there is no ground to see. */
export function groundWay(camera, ratio) {
  const half = camera.wide * Math.PI / 360, bent = camera.wide > FLAT, tall = bent ? half * ratio : Math.atan(Math.tan(half) * ratio);
  const across = bent ? half : Math.tan(half), down = bent ? tall : Math.tan(tall);
  const tilt = (camera.tilt ?? lookDown(camera, ratio)) * Math.PI / 180, c = Math.cos(tilt), s = Math.sin(tilt), turn = camera.aim * Math.PI / 180;
  const ax = Math.sin(turn), az = -Math.cos(turn);
  return ([u, v]) => {
    const m = (u * 2 - 1) * across, n = (1 - v * 2) * down;
    // straight ahead, to the side and up, in the camera's own directions
    const [f, side, up] = bent ? [Math.cos(n) * Math.cos(m), Math.cos(n) * Math.sin(m), Math.sin(n)] : [1, m, n];
    const drop = f * s - up * c, ahead = f * c + up * s;
    return drop < .001 ? null : [(ahead * ax - side * az) / drop, (ahead * az + side * ax) / drop];
  };
}

/* The spot on the ground at a point of the picture: along that line until it meets the ground, which can be higher or lower
   further out. at(x, z): how high the ground is. */
export function meetsGround(eye, way, at, far = 40) {
  const long = Math.hypot(...way), [x, y, z] = eye;
  if (long < 1e-6) return [x, z];
  const spot = (d) => [x + way[0] / long * d, z + way[1] / long * d];
  for (let d = 0; d <= far; d += STEP) if (y - d / long <= at(...spot(d))) {   // between the last step and this one
    let low = Math.max(0, d - STEP), high = d;
    for (let i = 0; i < 8; i++) { const mid = (low + high) / 2; if (y - mid / long <= at(...spot(mid))) high = mid; else low = mid; }
    return spot(high);
  }
  return null;
}

/* Which lens of a camera a point is in, and where in that lens's own part of the picture. */
export function inLens(camera, at, ratio) {
  const lenses = lensesOf(camera), lens = lenses.find(({part}) => !part || at[0] <= part[2] && at[1] <= part[3]) || lenses.at(-1), [a, b, c, d] = lens.part || [0, 0, 1, 1];
  return {lens, at:[(at[0] - a) / (c - a), (at[1] - b) / (d - b)].map((v) => Math.max(0, Math.min(1, v))), ratio:ratio * (d - b) / (c - a)};
}

/* The nearest place to a spot where somebody can stand, if it is only a little way off: a camera lined up by eye is that far out. */
function nearby(p, stands) {
  if (stands(...p)) return p;
  for (let far = .15; far <= OVER + 1e-9; far += .15) for (let i = 0; i < 16; i++) {
    const q = [p[0] + Math.cos(i * Math.PI / 8) * far, p[1] + Math.sin(i * Math.PI / 8) * far];
    if (stands(...q)) return q;
  }
  return null;
}

/* Where on the plan somebody stands, from their feet in the picture. views: the camera's, one for each lens ({camera, x, z}). ground(x, z):
   how high it is there. stands(x, z): whether this camera could see somebody there at all: not through a wall of the house.
   {view, p} is a spot; {view, p:null} only says which part of the garden, because the feet can't be seen, or the spot is further off
   than the camera sees well or where nobody can stand. */
export function placed(views, at, ratio, ground, stands = () => true) {
  if (!views.length) return null;
  const whole = views[0].camera, {lens, at:feet, ratio:shape} = inLens(whole.whole || whole, at, ratio || 9 / 16);
  const view = views.find((one) => (one.camera.part?.join() || "") === (lens.part?.join() || "")) || views[0], {x, z} = view;
  if (feet[1] >= EDGE) return {view, p:null};
  const way = groundWay(lens, shape)(feet), p = way && meetsGround([x, Math.max(.4, lens.h) + (whole.lift || 0), z], way, ground);
  const off = p ? Math.hypot(p[0] - x, p[1] - z) : Infinity;
  if (off > lens.far + OVER) return {view, p:null};
  const k = Math.min(1, lens.far / off);   // a little past what it sees: at its edge
  return {view, p:nearby([x + (p[0] - x) * k, z + (p[1] - z) * k], stands)};
}

/* Everybody the cameras are following. find(camera, at, ratio): where that is (placed, with its floor). seen(camera): whether that camera's own sensor still
   says somebody is there. now(): seconds. */
export function followed({find, seen, now}) {
  const people = new Map();
  let last = null;   // the last real spot of the last person to go
  const where = (one, t) => one.to && (one.way ? partWay(one.way, (t - one.set) / one.takes) : one.to);
  const go = (one, t) => {
    people.delete(one.id);
    if (one.to) last = {camera:one.camera, f:one.f, p:one.to, at:Math.max(one.heard, t - QUIET)};
  };
  return {
    clear() { people.clear(); last = null; },
    /* what Sentient sent. Returns whether anything changed */
    take({people:rows = [], clear, stopped}) {
      const t = now();
      if (clear || stopped) { const had = people.size > 0 || last; this.clear(); return Boolean(had); }
      for (const row of rows) {
        const was = people.get(row.id);
        if (row.over) {
          if (was) { if (row.hidden) people.delete(row.id); else go(was, t); }
          continue;
        }
        const found = find(row.camera, row.at, row.ratio);
        if (!found) { people.delete(row.id); continue; }
        const one = {id:row.id, camera:row.camera, since:was?.since ?? t, heard:t, seenAt:t - (row.ago || 0), view:found.view, f:found.f, feet:row.at, ratio:row.ratio, to:found.p};
        if (found.p && was?.to && was.f === found.f) {   // from where the figure is now to where they really were, in about the time that took
          const from = where(was, t);
          if (Math.hypot(found.p[0] - from[0], found.p[1] - from[1]) > .02) Object.assign(one, {way:[from, found.p], set:t, takes:Math.max(.35, Math.min(1.2, t - was.heard))});
        }
        people.set(row.id, one);
        if (found.p) last = null;
      }
      return true;
    },
    /* who to draw: spots, each {p, f, walking}; areas, the views somebody is in without a spot; and the last spot once nobody is seen */
    look() {
      const t = now();
      for (const one of [...people.values()]) if (t - one.heard > QUIET && !seen(one.camera)) go(one, t);
      if (last && t - last.at > RING) last = null;
      const all = [...people.values()].sort((a, b) => a.since - b.since), spots = [], areas = [];
      for (const one of all) if (one.to) {
        const p = where(one, t), twin = spots.find((spot) => spot.f === one.f && !spot.cameras.includes(one.camera) && Math.hypot(spot.p[0] - p[0], spot.p[1] - p[1]) < SAME);
        if (twin) twin.cameras.push(one.camera);   // two cameras looking at the same spot: one figure, and never fewer than one camera sees
        else spots.push({id:one.id, p, f:one.f, cameras:[one.camera], walking:Boolean(one.way) && t - one.set < one.takes});
      }
      for (const one of all) if (!one.to && !areas.includes(one.view)) areas.push(one.view);
      return {spots, areas, last:last && !all.length ? {...last, left:1 - (t - last.at) / RING} : null};
    },
    /* the house was put together again: the same feet, on the new ground */
    again() {
      for (const one of people.values()) {
        const found = find(one.camera, one.feet, one.ratio);
        if (found) Object.assign(one, {view:found.view, f:found.f, to:found.p, way:null}); else people.delete(one.id);
      }
      last = null;
    },
    knows:(camera) => [...people.values()].some((one) => one.camera === camera),
    /* the latest feet one camera saw, for lining it up */
    feet(camera, fresh = 6) {
      const rows = [...people.values()].filter((one) => one.camera === camera && now() - one.seenAt < fresh);
      return {n:rows.length, row:rows.length === 1 ? rows[0] : null};
    },
    get size() { return people.size; },
  };
}

/* The page's side of it: asks while the house is on show, and again once Sentient or the connection has been away. */
export function listen({hass, take, wait = 20000}) {
  let on = true, stop = null, timer = 0, link = null;
  const later = () => { stop = null; clearTimeout(timer); if (on) timer = setTimeout(ask, wait); };
  async function ask() {
    clearTimeout(timer);
    if (!on || stop) return;
    stop = () => {};
    try {
      const {connection} = hass();
      if (link !== connection) { link?.removeEventListener?.("ready", again); link = connection; link.addEventListener?.("ready", again); }
      const end = await connection.subscribeMessage((event) => {
        if (!on) return;
        take(event);
        if (event.stopped) later();
      }, {type:"sentient/house/people"}, {resubscribe:false});
      if (!on) Promise.resolve(end?.()).catch(() => {}); else if (stop) stop = end;
    } catch (error) { if (error?.code === "not_enabled" || error?.code === "unauthorized") { stop = null; on = false; } else later(); }
  }
  function again() { take({clear:true}); stop = null; ask(); }   // connected again: whatever was asked before is gone
  ask();
  return () => { on = false; clearTimeout(timer); link?.removeEventListener?.("ready", again); try { Promise.resolve(stop?.()).catch(() => {}); } catch { /* the connection has gone already */ } stop = null; };
}

/* ---------- Lining a camera up ---------- */
/* How far, in metres, each marked spot is from where the picture puts it. rows: [{at, ratio, p}], p on the plan; from: [x, z]. */
export function outBy(camera, rows, from, ground) {
  return rows.map(({at, ratio, p}) => {
    const {lens, at:feet, ratio:shape} = inLens(camera, at, ratio || 9 / 16), way = groundWay(lens, shape)(feet), found = way && meetsGround([from[0], Math.max(.4, lens.h) + (camera.lift || 0), from[1]], way, ground, 60);
    return found ? Math.min(20, Math.hypot(found[0] - p[0], found[1] - p[1])) : 20;
  });
}
/* A better aim, tilt and, from four spots on, width for one lens, from where somebody really stood. Never far from what was set, and
   null when that is no better. keys: the names of that lens's own fields. */
export function lineUp(camera, rows, from, ground, keys = ["aim", "tilt", "wide"]) {
  const start = {...camera, [keys[1]]:camera[keys[1]] ?? lookDown(camera, inLens(camera, rows[0].at, rows[0].ratio || 9 / 16).ratio)}, use = rows.length >= 4 ? keys : keys.slice(0, 2);
  const reach = [45, 35, 25], range = [[-1e9, 1e9], [0, 90], [20, 180]];
  const cost = (one) => outBy(one, rows, from, ground).reduce((sum, v) => sum + Math.min(v, 6) ** 2, 0) / rows.length + use.reduce((sum, key, i) => sum + ((one[key] - start[key]) / reach[i]) ** 2 * .02, 0);
  let best = start, least = cost(start);
  for (const first of [0, -20, 20]) for (const second of [0, -15, 15]) {   // from a few places, so it doesn't stop at the first dip
    let now = {...start, [keys[0]]:start[keys[0]] + first, [keys[1]]:Math.max(0, Math.min(90, start[keys[1]] + second))}, worth = cost(now);
    for (let step = 8; step > .2;) {
      let better = null;
      use.forEach((key, i) => { for (const way of [-step, step]) {
        const v = Math.max(range[i][0], Math.min(range[i][1], now[key] + way));
        if (Math.abs(v - start[key]) > reach[i]) continue;
        const next = {...now, [key]:v}, c = cost(next);
        if (c < (better?.c ?? worth) - 1e-9) better = {next, c};
      } });
      if (better) { now = better.next; worth = better.c; } else step /= 2;
    }
    if (worth < least - 1e-9) { best = now; least = worth; }
  }
  const mean = (one) => outBy(one, rows, from, ground).reduce((sum, v) => sum + v, 0) / rows.length, before = mean(start), after = mean(best);
  if (after > before - .05) return {before, after:before, set:null};
  return {before, after, set:Object.fromEntries(use.map((key, i) => [key, i ? Math.round(best[key] * 2) / 2 : (Math.round(best[key]) % 360 + 360) % 360]))};
}


/* A tap needs a distinct physical spot AND a distinct observation in this lens.
   Repeated taps on one frame must not increase the apparent amount of evidence. */
export function calibrationMark(camera, rows, frame, p, outdoors) {
  if (!frame || !Array.isArray(frame.feet) || frame.feet.length !== 2
      || !frame.feet.every(v => Number.isFinite(v) && v >= 0 && v <= 1))
    return {reason:"no_frame"};
  if (!Array.isArray(p) || p.length !== 2 || !p.every(Number.isFinite) || !outdoors(...p))
    return {reason:"outside"};
  const {lens, at} = inLens(camera, frame.feet, frame.ratio || 9 / 16);
  if (at[1] >= EDGE) return {reason:"edge"};
  const key = lens.part?.join() || "";
  for (const old of rows) {
    const before = inLens(camera, old.at, old.ratio || 9 / 16);
    if ((before.lens.part?.join() || "") !== key) continue;
    if (Math.hypot(old.p[0] - p[0], old.p[1] - p[1]) < .5
        || Math.hypot(before.at[0] - at[0], before.at[1] - at[1]) < .025
        || (Number.isFinite(frame.seenAt) && frame.seenAt === old.seenAt))
      return {reason:"repeat"};
  }
  return {row:{at:[...frame.feet],ratio:frame.ratio,p:[...p],seenAt:frame.seenAt}};
}

/* At five or more distinct points, reserve the last as a check, not as training.
   A check within the same camera/session is useful but not independent validation of the system. */
export function calibrationFit(camera, rows, from, ground, keys = ["aim","tilt","wide"]) {
  if (rows.length < 2) return {count:rows.length};
  const withheld = rows.length >= 5 ? rows.slice(-1) : [];
  const fitted = withheld.length ? rows.slice(0,-1) : rows;
  const result = lineUp(camera, fitted, from, ground, keys);
  const candidate = {...camera,...(result.set || {})};
  const mean = (one, points) => outBy(one, points, from, ground).reduce((sum,v) => sum+v,0)/points.length;
  const out = {count:rows.length,before:mean(camera,fitted),after:mean(candidate,fitted),set:result.set};
  if (withheld.length) {
    out.checkBefore = mean(camera,withheld);
    out.checkAfter = mean(candidate,withheld);
    // Don't offer a fit which makes the reserved point materially worse.
    if (out.set && out.checkAfter > out.checkBefore + .15) {
      out.set = null;
      out.blocked = true;
    }
  }
  return out;
}
