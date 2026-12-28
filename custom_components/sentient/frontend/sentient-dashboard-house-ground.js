/* The ground outside: gardens of any shape, some parts higher than others, and the steps between them. Also which flight of the stairs
 * is on which floor. Only geometry, worked out from the plan; the model draws it and the layout editor uses the same sums.
 *
 * A yard is a room with `out`. shape: its corners, each a fraction (0 to 1) of its box, or the whole box without one. up: how high
 * its ground is in metres, against the floor of the house. A part of a garden (`of`) lies on top of the rest of it, higher or lower.
 */
const SQUARE = [[0, 0], [1, 0], [1, 1], [0, 1]];
export const DROP = .2;   // the plate the house stands on: how thick it is

export const cornersOf = ({r:[a, b, c, d], shape}) => (shape || SQUARE).map(([u, v]) => [a + (c - a) * u, b + (d - b) * v]);
export function inShape(points, x, z) {
  let is = false;
  for (let i = 0, k = points.length - 1; i < points.length; k = i++) {
    const [ax, az] = points[i], [bx, bz] = points[k];
    if (az > z !== bz > z && x < (bx - ax) * (z - az) / (bz - az) + ax) is = !is;
  }
  return is;
}
/* Is this point of the plan in the room? In a garden with a shape of its own, not just in its box. */
export const holds = (room, x, z) => x > room.r[0] && x < room.r[2] && z > room.r[1] && z < room.r[3] && (!room.shape || inShape(cornersOf(room), x, z));
/* Where the fence on one side of a garden runs, m metres along the plan: the furthest edge that way. */
export function sideAt(host, side, m) {
  const flat = "NS".includes(side), far = "SE".includes(side), box = host.r[{N:1, S:3, W:0, E:2}[side]];
  if (!host.shape) return box;
  const points = cornersOf(host), met = [];
  points.forEach((p, i) => {
    const q = points[(i + 1) % points.length], [u, w] = flat ? [p[0], q[0]] : [p[1], q[1]], [v, y] = flat ? [p[1], q[1]] : [p[0], q[0]];
    if (Math.min(u, w) > m || Math.max(u, w) < m) return;
    met.push(...(Math.abs(w - u) < .001 ? [v, y] : [v + (y - v) * (m - u) / (w - u)]));
  });
  return met.length ? Math[far ? "max" : "min"](...met) : box;
}

const known = new WeakMap();
export const forgetGround = (home) => known.delete(home);
export function groundOf(home, f = 0) {
  if (!known.has(home)) known.set(home, new Map());
  const floors = known.get(home);
  if (!floors.has(f)) floors.set(f, survey(home, f));
  return floors.get(f);
}

function survey(home, f) {
  const inside = home.rooms.filter((room) => !room.out && room.f === f), main = (room) => home.rooms.find((one) => one.id === room.of) || room;
  const yards = home.rooms.filter((room) => room.out && room.f === f).sort((a, b) => (a.of ? 1 : 0) - (b.of ? 1 : 0))
    .map((room) => ({id:room.id, room, up:room.up ?? main(room).up ?? 0, points:cornersOf(room), main:main(room).id}));
  const indoors = {id:"", house:1, up:0}, steps = home.items.filter((item) => item.kind === "steps" && item.f === f);
  const indoor = (x, z) => inside.some(({r:[a, b, c, d]}) => x > a && x < c && z > b && z < d);
  const yardAt = (x, z) => yards.findLast((yard) => inShape(yard.points, x, z));
  const plain = (x, z) => indoor(x, z) ? indoors : yardAt(x, z) || null;
  /* A flight of steps joins the ground on two of its sides: the two that differ most. It goes up from the lower one. */
  const flights = steps.map((item) => {
    const [a, b, c, d] = item.r, spots = [.2, .5, .8], beyond = (side) => {
      const met = spots.map((u) => plain(...{N:[a + (c - a) * u, b - .12], S:[a + (c - a) * u, d + .12], W:[a - .12, b + (d - b) * u], E:[c + .12, b + (d - b) * u]}[side])).filter(Boolean);
      return met.length ? met.reduce((sum, one) => sum + one.up, 0) / met.length : null;
    };
    const [n, s, w, e] = ["N", "S", "W", "E"].map(beyond), here = yardAt((a + c) / 2, (b + d) / 2)?.up ?? 0, rise = (p, q) => (q ?? here) - (p ?? here);
    const across = rise(s, n), along = rise(w, e), ways = Math.abs(across) >= Math.abs(along) ? [across, across >= 0 ? "N" : "S", s, n] : [along, along >= 0 ? "E" : "W", w, e];
    const ends = [ways[2] ?? here, ways[3] ?? here];
    return {id:item.id, step:item, r:item.r, points:cornersOf({r:item.r}), up:Math.min(...ends), high:Math.max(...ends), way:ways[1], room:yardAt((a + c) / 2, (b + d) / 2)?.room};
  }).filter((flight) => flight.room);
  for (const flight of flights) flight.count = Math.max(1, Math.round((flight.high - flight.up) / .17));
  const stepAt = (x, z) => flights.find(({r:[a, b, c, d]}) => x > a && x < c && z > b && z < d);
  const owner = (x, z) => { const one = plain(x, z); return one && !one.house && stepAt(x, z) || one; };
  const uneven = yards.some(({room}) => room.shape || room.of || room.up) || flights.length > 0;
  const tread = ({r:[a, b, c, d], way, count, up, high}, x, z) => {
    const u = {N:(d - z) / (d - b), S:(z - b) / (d - b), E:(x - a) / (c - a), W:(c - x) / (c - a)}[way];
    return up + (high - up) * Math.min(count, Math.floor(u * count) + 1) / count;
  };
  /* how high the ground is here: 0 in the house and where nothing is drawn */
  const at = (x, z) => { if (!uneven) return 0; const one = owner(x, z); return one ? one.step ? tread(one, x, z) : one.up : 0; };
  /* how far down the edge of the ground goes: each garden as far as its own lowest part */
  for (const yard of yards) yard.foot = Math.min(0, ...yards.filter((one) => one.main === yard.main).map((one) => one.up)) - DROP;
  for (const flight of flights) flight.foot = yards.find((yard) => yard.room === flight.room).foot;
  indoors.foot = -DROP;
  const areas = [...yards, ...flights];
  return {uneven, yards, flights, owner, at, base:Math.min(-DROP, ...yards.map((yard) => yard.foot)), cells:(size) => cellsOf(areas, inside, owner, size), ledges:() => ledgesOf(areas, inside, owner)};
}

const boxPoints = ([a, b, c, d]) => [[a, b], [c, b], [c, d], [a, d]];
const sidesOf = (areas, inside) => [...areas.map((area) => area.points), ...inside.map((room) => boxPoints(room.r))]
  .flatMap((points) => points.map((p, i) => [p, points[(i + 1) % points.length]])).filter(([p, q]) => Math.hypot(q[0] - p[0], q[1] - p[1]) > .004);

/* The ground cut into small pieces, each wholly in one area: a grid with a line through every corner, and the cells a slanting edge
   crosses cut along it. */
function cellsOf(areas, inside, owner, size) {
  const sides = sidesOf(areas, inside), slant = sides.filter(([p, q]) => Math.abs(p[0] - q[0]) > .004 && Math.abs(p[1] - q[1]) > .004);
  const grid = (i) => {
    const lo = Math.min(...areas.flatMap((area) => area.points.map((p) => p[i]))), hi = Math.max(...areas.flatMap((area) => area.points.map((p) => p[i])));
    const marks = [...new Set(sides.flat().map((p) => +p[i].toFixed(3)))].filter((v) => v >= lo - .002 && v <= hi + .002).sort((a, b) => a - b).filter((v, k, all) => !k || v - all[k - 1] > .004);
    return marks.flatMap((v, k) => {
      if (!k) return [v];
      const from = marks[k - 1], n = Math.max(1, Math.round((v - from) / size));
      return Array.from({length:n}, (_, j) => from + (v - from) * (j + 1) / n);
    });
  };
  if (!areas.length) return [];
  const xs = grid(0), zs = grid(1), pieces = [];
  for (let j = 1; j < zs.length; j++) for (let i = 1; i < xs.length; i++) {
    const [a, b, c, d] = [xs[i - 1], zs[j - 1], xs[i], zs[j]];
    let parts = [boxPoints([a, b, c, d])];
    for (const [p, q] of slant) {
      if (Math.max(p[0], q[0]) <= a || Math.min(p[0], q[0]) >= c || Math.max(p[1], q[1]) <= b || Math.min(p[1], q[1]) >= d) continue;
      parts = parts.flatMap((part) => split(part, p, q));
    }
    for (const part of parts) {
      const n = part.length, area = owner(part.reduce((sum, p) => sum + p[0], 0) / n, part.reduce((sum, p) => sum + p[1], 0) / n);
      if (area && !area.house) pieces.push({area, points:part});
    }
  }
  return pieces;
}
/* one flat piece cut in two by the line through p and q */
export function split(points, p, q) {
  const side = ([x, z]) => (q[0] - p[0]) * (z - p[1]) - (q[1] - p[1]) * (x - p[0]), two = [[], []];
  points.forEach((one, i) => {
    const next = points[(i + 1) % points.length], u = side(one), w = side(next);
    if (u >= -1e-6) two[0].push(one);
    if (u <= 1e-6) two[1].push(one);
    if (u > 1e-6 && w < -1e-6 || u < -1e-6 && w > 1e-6) {
      const t = u / (u - w), met = [one[0] + (next[0] - one[0]) * t, one[1] + (next[1] - one[1]) * t];
      two[0].push(met); two[1].push(met);
    }
  });
  return two.filter((part) => part.length > 2 && Math.abs(part.reduce((sum, [x, z], i) => { const [X, Z] = part[(i + 1) % part.length]; return sum + x * Z - X * z; }, 0)) > 1e-6);
}

/* Every line where one thing meets another: a garden's edge, a wall of the house, the side of a raised bed. `left` and `right` are
   what is on each side, or null where nothing is; `out` points from left to right. */
function ledgesOf(areas, inside, owner) {
  const sides = sidesOf(areas, inside), seen = new Set(), ledges = [];
  for (const [p, q] of sides) {
    const dx = q[0] - p[0], dz = q[1] - p[1], long = Math.hypot(dx, dz), cuts = [0, 1];
    for (const [r, s] of sides) {
      for (const [x, z] of [r, s]) {
        const t = ((x - p[0]) * dx + (z - p[1]) * dz) / long ** 2;
        if (t > 0 && t < 1 && Math.abs((x - p[0]) * dz - (z - p[1]) * dx) / long < .012) cuts.push(t);
      }
      const ex = s[0] - r[0], ez = s[1] - r[1], den = dx * ez - dz * ex;
      if (Math.abs(den) < 1e-6) continue;
      const t = ((r[0] - p[0]) * ez - (r[1] - p[1]) * ex) / den, u = ((r[0] - p[0]) * dz - (r[1] - p[1]) * dx) / den;
      if (t > 0 && t < 1 && u > 0 && u < 1) cuts.push(t);
    }
    cuts.sort((a, b) => a - b);
    const out = [dz / long, -dx / long];
    for (let i = 1; i < cuts.length; i++) {
      if ((cuts[i] - cuts[i - 1]) * long < .02) continue;
      const from = [p[0] + dx * cuts[i - 1], p[1] + dz * cuts[i - 1]], to = [p[0] + dx * cuts[i], p[1] + dz * cuts[i]];
      const key = [from, to].map((v) => v.map((n) => Math.round(n * 40)).join()).sort().join(";");
      if (seen.has(key)) continue;
      seen.add(key);
      const x = (from[0] + to[0]) / 2, z = (from[1] + to[1]) / 2, left = owner(x - out[0] * .02, z - out[1] * .02), right = owner(x + out[0] * .02, z + out[1] * .02);
      if (left !== right) ledges.push({from, to, out, left, right});
    }
  }
  return ledges;
}

/* A way over the ground with a point every `step` metres, so a line along it can go up and down with it. */
export const finely = (way, step) => way.flatMap((p, i) => {
  if (!i) return [p];
  const from = way[i - 1], n = Math.max(1, Math.ceil(Math.hypot(p[0] - from[0], p[1] - from[1]) / step));
  return Array.from({length:n}, (_, k) => [0, 1].map((j) => from[j] + (p[j] - from[j]) * (k + 1) / n));
});

/* ---------- The stairs indoors ---------- */
/* Two flights side by side, going opposite ways, are one staircase with a half landing between them: the first goes up to the landing
   and the second goes on from there. Which is first: what was said in the layout (leg), or else the one drawn first. The lower floor
   shows the first and the landing, the floor above the second. leg 0: one flight, all the way up. */
const TURNED = {N:"S", S:"N", E:"W", W:"E"};
export function flightsOf(stairs) {
  const free = new Set(stairs), done = [];
  for (const one of stairs) {
    if (!free.delete(one)) continue;
    const flat = "EW".includes(one.up) ? 0 : 1, across = 1 - flat;   // which way it runs
    const other = [...free].find((two) => two.f === one.f && two.up === TURNED[one.up] && !(one.leg && one.leg === two.leg)
      && Math.max(one.r[across], two.r[across]) - Math.min(one.r[across + 2], two.r[across + 2]) < .4
      && Math.min(one.r[across + 2], two.r[across + 2]) - Math.max(one.r[across], two.r[across]) < .5 * Math.min(one.r[across + 2] - one.r[across], two.r[across + 2] - two.r[across])
      && Math.min(one.r[flat + 2], two.r[flat + 2]) - Math.max(one.r[flat], two.r[flat]) > .5 * Math.min(one.r[flat + 2] - one.r[flat], two.r[flat + 2] - two.r[flat]));
    if (!other) { done.push({...one, leg:0, whole:one}); continue; }
    free.delete(other);
    const [first, second] = one.leg === 2 || other.leg === 1 ? [other, one] : [one, other], far = "SE".includes(first.up);
    const both = [0, 1, 2, 3].map((i) => Math[i < 2 ? "min" : "max"](first.r[i], second.r[i])), deep = Math.min(.8, (both[flat + 2] - both[flat]) * .36);
    const landing = [...both], short = (flight) => { const r = [...flight.r]; if (far) r[flat + 2] = both[flat + 2] - deep; else r[flat] = both[flat] + deep; return r; };
    if (far) landing[flat] = both[flat + 2] - deep; else landing[flat + 2] = both[flat] + deep;
    done.push({...first, r:short(first), leg:1, landing, whole:first}, {...second, r:short(second), leg:2, landing, whole:second, first});
  }
  return done;
}
