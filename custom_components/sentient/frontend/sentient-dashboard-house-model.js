/* The house view's model. Turns a plan into a lit scale model. Light is worked out once, when the plan loads: how much of each lamp reaches each
   point, with soft shadows, through doorways and windows. After that a lamp changing is one number, so it costs a tablet nothing. */
import { T } from "./vendor/three-r170.js";
import { FLAT, hostOf, inFront, isGate, isLow, lookDown, sightOf, spotsOf, wallsOf } from "./sentient-dashboard-house-plan.js";
import { EIGHTH, STUFF, blocksOf, isFurniture, standing, swing, usual } from "./sentient-dashboard-house-furniture.js";
export const H = 2.4,
  CUT = 1.05,
  SILL = 0.72,
  WALL = 0.09;
const OUT = 1, // drawn only while the gardens are shown (uOut), or only while they are not
  ALONE = 2;
export const CY = [0, 1, 0.97],
  ICE = [0.86, 1, 1],
  HEED = [1, 0.36, 0.12];
const LAMPS = 12,
  ROOMS = 24; // lights and rooms one floor can tell apart; past that, a room's lights are drawn as one

const rnd = (
  (s) => () =>
    (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296
)(77);
const sph = Array.from({ length: 14 }, (_, i) => {
  const y = (i + 0.5) / 14,
    a = i * 2.39996,
    r = Math.sqrt(1 - y * y);
  return [Math.cos(a) * r, y, Math.sin(a) * r];
});

/* The points light comes from: one for each lamp in each room it lights, or one for each lit room when a floor has more lamps than can be told apart. */
function sourcesOf(home, rooms) {
  const here = home.lamps.flatMap(spotsOf).filter((l) => rooms.some((q) => q.id === l.room)),
    roomOf = (l) => rooms.find((q) => q.id === l.room),
    size = (q) => (q.r[2] - q.r[0]) * (q.r[3] - q.r[1]);
  const power = (q, n) => Math.max(0.6, Math.min(1.4, Math.sqrt(size(q)) / 3.4)) / Math.sqrt(n),
    count = (id) => here.filter((l) => l.room === id).length;
  if (here.length <= LAMPS)
    return here.map((l) => ({ room: l.room, p: l.p, y: l.y, table: l.y < 1.5, pow: power(roomOf(l), count(l.room)), ids: [l.id] }));
  return rooms
    .filter((q) => count(q.id))
    .sort((a, b) => size(b) - size(a))
    .slice(0, LAMPS)
    .map((q) => ({ room: q.id, p: [0.5, 0.5], y: 2.1, table: false, pow: power(q, 1), ids: here.filter((l) => l.room === q.id).map((l) => l.id) }));
}

/* What a trampoline and a pond are made of, under their glowing rings. */
function yardPiece({ kind, r: [a, b, c, d] }) {
  const x = (a + c) / 2,
    z = (b + d) / 2,
    r = Math.min(c - a, d - b) / 2;
  const tin = (R, y0, y1, shade, stuff, top = 1) => Object.assign([x - R, y0, z - R, x + R, y1, z + R, shade, stuff], { round: 1, top, face: [0, 1], bit: 1 });
  if (kind === "round") return [tin(r * 0.97, 0.44, 0.5, 0.8, 5), tin(r * 0.82, 0.5, 0.505, 1, 8)];
  if (kind === "pond") return [tin(r, 0, 0.22, 0.9, 13), tin(r * 0.86, 0.22, 0.225, 1, 12), tin(r * 0.12, 0.22, 0.44, 1, 13), tin(r * 0.2, 0.4, 0.5, 1, 13, 2), tin(r * 0.34, 0.5, 0.503, 1.2, 12)];
  return [];
}

export function buildFloor(home, f, uni) {
  const rooms = home.rooms.filter((q) => q.f === f),
    inside = rooms.filter((q) => !q.out),
    lamps = sourcesOf(home, rooms);
  const rm = (id) => home.rooms.find((q) => q.id === id),
    slot = new Map();
  [...rooms]
    .sort((p, q) => (p.of ? 1 : 0) - (q.of ? 1 : 0))
    .forEach((q) => slot.set(q.id, slot.get(q.of) ?? Math.min(ROOMS - 1, new Set(slot.values()).size)));
  const walls = wallsOf(home, f);
  const openings = home.openings
    .filter((o) => hostOf(home, o.room)?.f === f)
    .map((o) => {
      const host = hostOf(home, o.room),
        low = isLow(host),
        [a, b, c, d] = host.r,
        ns = "NS".includes(o.side),
        L = ns ? c - a : d - b,
        m = (ns ? a : b) + L * o.at,
        k = o.side === "N" ? b : o.side === "S" ? d : o.side === "W" ? a : c,
        out = { N: [0, -1], S: [0, 1], W: [-1, 0], E: [1, 0] }[o.side];
      const h = { a: m - o.w / 2, b: m + o.w / 2, y0: o.door ? 0 : SILL, y1: 2, id: o.id, door: o.door, inner: o.inner };
      for (const s of low ? [] : walls)
        if (s.o === (ns ? "x" : "z") && Math.abs(s.c - k) < 0.03 && s.a <= m && s.b >= m)
          s.holes.push({ ...h, a: Math.max(s.a, h.a), b: Math.min(s.b, h.b) });
      return { ...o, ns, k, m, a: h.a, b: h.b, out, low, inner: low ? 0 : o.inner, gate: isGate(o, host) };
    });
  for (const s of walls) s.holes.sort((a, b) => a.a - b.a);
  const stairs = home.stairs.filter((s) => s.f === f),
    items = home.items.filter((s) => s.f === f),
    at = ([a, b, c, d]) =>
      [...inside, ...rooms].find((q) => (a + c) / 2 > q.r[0] && (a + c) / 2 < q.r[2] && (b + d) / 2 > q.r[1] && (b + d) / 2 < q.r[3]) || rooms[0],
    STEPS = 9;
  // step i of a flight, counted from the bottom
  const step = ({ r: [a, b, c, d], up }, i) => {
    const u = i / STEPS,
      v = (i + 1) / STEPS;
    return up === "N"
      ? [a, d - (d - b) * v, c, d - (d - b) * u]
      : up === "S"
        ? [a, b + (d - b) * u, c, b + (d - b) * v]
        : up === "E"
          ? [a + (c - a) * u, b, a + (c - a) * v, d]
          : [c - (c - a) * v, b, c - (c - a) * u, d];
  };
  const boxes = [
    ...rooms.flatMap((q) => usual(q).flatMap((piece) => blocksOf(piece).map((b) => Object.assign(b, { q })))),
    ...items.filter(isFurniture).flatMap((piece) => blocksOf(piece).map((b) => Object.assign(b, { q: at(piece.r) }))),
  ];
  for (const s of stairs)
    for (let i = 0; i < STEPS; i++) {
      const [a, b, c, d] = step(s, i);
      boxes.push(Object.assign([a, 0, b, c, 0.12 * (i + 1), d, 1.1], { q: at(s.r) }));
    }
  for (const s of items)
    if (s.kind === "shed" || s.kind === "box") {
      const [a, b, c, d] = s.r;
      boxes.push(Object.assign([a, 0, b, c, s.kind === "shed" ? 1.15 : 0.7, d, 0.85, s.kind === "shed" ? 2 : 1], { q: at(s.r) }));
    }
  for (const s of items) for (const piece of yardPiece(s)) boxes.push(Object.assign(piece, { q: at(s.r) }));
  const lampAt = lamps.map((l) => {
    const [a, b, c, d] = rm(l.room).r;
    return [a + (c - a) * l.p[0], l.y, b + (d - b) * l.p[1]];
  });

  /* surfaces, cut fine enough to carry their own light */
  const P = [],
    N = [],
    A = [],
    I = [];
  const v = (p, n, s, k, q) => {
    P.push(...p);
    N.push(...n);
    A.push(s, k, slot.get(q.id), q.part ?? (q.out ? OUT : 0));
    return P.length / 3 - 1;
  };
  const face = (o, u, w, lu, lw, step, n, s, k, q) => {
    const nu = Math.max(1, Math.round(lu / step)),
      nw = Math.max(1, Math.round(lw / step)),
      at = [];
    for (let j = 0; j <= nw; j++)
      for (let i = 0; i <= nu; i++) {
        const a = (lu * i) / nu,
          b = (lw * j) / nw;
        at.push(v([o[0] + u[0] * a + w[0] * b, o[1] + u[1] * a + w[1] * b, o[2] + u[2] * a + w[2] * b], n, s, k, q));
      }
    const flip = (u[1] * w[2] - u[2] * w[1]) * n[0] + (u[2] * w[0] - u[0] * w[2]) * n[1] + (u[0] * w[1] - u[1] * w[0]) * n[2] < 0;
    for (let j = 0; j < nw; j++)
      for (let i = 0; i < nu; i++) {
        const a = at[j * (nu + 1) + i],
          b = at[j * (nu + 1) + i + 1],
          c = at[(j + 1) * (nu + 1) + i + 1],
          d = at[(j + 1) * (nu + 1) + i];
        flip ? I.push(a, c, b, a, d, c) : I.push(a, b, c, a, c, d);
      }
  };
  /* a round block: a tin standing up, or a dial facing forwards. Its sides, then the end that can be seen. */
  const round = (piece, q) => {
    const [a, y0, b, c, y1, d, s, stuff] = piece,
      about = piece.about,
      n = Math.max(c - a, d - b, piece.round === 2 ? y1 - y0 : 0) > 0.22 ? 14 : 8,
      up = piece.round === 1,
      [fx, fz] = piece.face,
      turn = (p) => (about ? swing([p[0], p[2]], about) : [p[0], p[2]]),
      way = (x, y, z) => (about ? [(x - z) * EIGHTH, y, (x + z) * EIGHTH] : [x, y, z]),
      put = (p, m, shade) => {
        const [X, Z] = turn(p);
        return v([X, p[1], Z], way(...m), shade, -stuff, q);
      },
      mx = (a + c) / 2,
      my = (y0 + y1) / 2,
      mz = (b + d) / 2,
      r = up ? (c - a) / 2 : (y1 - y0) / 2,
      long = fx ? c - a : d - b,
      near = up ? y0 : 0,
      at = (i, far) => {
        const t = (i / n) * Math.PI * 2,
          x = Math.sin(t),
          y = Math.cos(t),
          R = far ? r * piece.top : r;
        return up
          ? [[mx + x * R, far ? y1 : near, mz + y * R], [x, 0, y]]
          : [[mx + fx * long * (far ? 0.5 : -0.5) + -fz * x * r, my + y * r, mz + fz * long * (far ? 0.5 : -0.5) + fx * x * r], [-fz * x, y, fx * x]];
      };
    const sides = [];
    for (let i = 0; i <= n; i++) {
      const m = at(i, 0)[1];
      sides.push([put(at(i, 0)[0], m, s), put(at(i, 1)[0], m, s)]);
    }
    for (let i = 0; i < n; i++) {
      const [p, t] = sides[i],
        [u, w] = sides[i + 1];
      up ? I.push(p, u, w, p, w, t) : I.push(p, w, u, p, t, w);
    }
    const m = up ? [0, 1, 0] : [fx, 0, fz],
      hub = put(up ? [mx, y1, mz] : [mx + (fx * long) / 2, my, mz + (fz * long) / 2], m, s),
      rim = [];
    for (let i = 0; i <= n; i++) rim.push(put(at(i, 1)[0], m, s));
    for (let i = 0; i < n; i++) up ? I.push(hub, rim[i], rim[i + 1]) : I.push(hub, rim[i + 1], rim[i]);
  };
  const block = ([a, y0, b, c, y1, d, s = 1], step, k, q, top = 1, about) => {
    const w = c - a,
      h = y1 - y0,
      l = d - b;
    if (about) {
      // swung round by an eighth, so its sides run across the room
      const p = (x, y, z) => {
          const [X, Z] = swing([x, z], about);
          return [X, y, Z];
        },
        e = EIGHTH;
      face(p(a, y1, b), [e, 0, e], [-e, 0, e], w, l, step, [0, 1, 0], s, k, q);
      face(p(a, y0, b), [e, 0, e], [0, 1, 0], w, h, step, [e, 0, -e], s, k, q);
      face(p(a, y0, d), [e, 0, e], [0, 1, 0], w, h, step, [-e, 0, e], s, k, q);
      face(p(a, y0, b), [-e, 0, e], [0, 1, 0], l, h, step, [-e, 0, -e], s, k, q);
      face(p(c, y0, b), [-e, 0, e], [0, 1, 0], l, h, step, [e, 0, e], s, k, q);
      return;
    }
    if (top) face([a, y1, b], [1, 0, 0], [0, 0, 1], w, l, step, [0, 1, 0], s, k, q);
    face([a, y0, b], [1, 0, 0], [0, 1, 0], w, h, step, [0, 0, -1], s, k, q);
    face([a, y0, d], [1, 0, 0], [0, 1, 0], w, h, step, [0, 0, 1], s, k, q);
    face([a, y0, b], [0, 0, 1], [0, 1, 0], l, h, step, [-1, 0, 0], s, k, q);
    face([c, y0, b], [0, 0, 1], [0, 1, 0], l, h, step, [1, 0, 0], s, k, q);
  };
  /* a shed's pitched roof, and the boards that close its two ends */
  const roof = ([a, b, c, d], q) => {
    const x = (a + c) / 2,
      rise = 0.35,
      over = 0.08,
      l = Math.hypot(x - a + over, rise);
    for (const side of [-1, 1]) {
      const edge = side < 0 ? a - over : c + over,
        n = [(side * rise) / l, (x - a + over) / l, 0];
      face([edge, 1.15, b - over], [0, 0, 1], [(x - edge) / l, rise / l, 0], d - b + over * 2, l, 0.4, n, 0.9, -13, q);
    }
    for (const [z, side] of [
      [b, -1],
      [d, 1],
    ]) {
      const [i, j, k] = [
        [a, 1.15, z],
        [c, 1.15, z],
        [x, 1.15 + rise, z],
      ].map((p) => v(p, [0, 0, side], 0.85, -2, q));
      side > 0 ? I.push(i, j, k) : I.push(i, k, j);
    }
  };
  const wood = { living: 1, bedroom: 1, kids: 1, study: 1, dining: 1, plain: 1 };
  for (const q of rooms) {
    if (q.kind === "well") continue;
    const [a, b, c, d] = q.r;
    face([a, q.out ? -0.007 : 0, b], [1, 0, 0], [0, 0, 1], c - a, d - b, q.out ? 0.16 : 0.1, [0, 1, 0], 1, q.out ? 3 : wood[q.kind] ? 1 : 2, q);
  }
  for (const b of boxes) b.round ? round(b, b.q) : block(b, b.bit ? 9 : 0.16, -(b[7] || 0), b.q, 1, b.about);
  for (const s of items) if (s.kind === "shed") roof(s.r, at(s.r));
  let part = 0;
  const line = [],
    L = (a, b, c, al, w = 2) => line.push([a, b, c, al, w, part]);
  for (const s of walls) {
    const cuts = [[s.a, s.b, 0, CUT]];
    for (const h of s.holes) {
      const last = cuts.pop();
      cuts.push([last[0], h.a, 0, CUT]);
      if (h.y0 > 0) cuts.push([h.a, h.b, 0, h.y0]);
      cuts.push([h.b, last[1], 0, CUT]);
    }
    for (const [a, b, y0, y1] of cuts) {
      if (b - a < 0.03) continue;
      const q = s.rooms[0],
        t = WALL / 2,
        x = s.o === "x",
        bx = x ? [a, y0, s.c - t, b, y1, s.c + t, 1] : [s.c - t, y0, a, s.c + t, y1, b, 1];
      block(bx, 0.15, 4, q, 0);
      face([bx[0], y1, bx[2]], [1, 0, 0], [0, 0, 1], bx[3] - bx[0], bx[5] - bx[2], 9, [0, 1, 0], 1, 5, q);
      const p = (k, y, o) => (x ? [k, y, s.c + o] : [s.c + o, y, k]),
        full = y1 === CUT;
      for (const o of [-t, t]) L(p(a, y1, o), p(b, y1, o), CY, full ? (s.outer ? 1 : 0.72) : 0.55, full ? 2.6 : 1.8);
      L(p(a, y1, -t), p(a, y1, t), CY, full ? 0.8 : 0.4);
      L(p(b, y1, -t), p(b, y1, t), CY, full ? 0.8 : 0.4);
      if (full) for (const k of [a, b]) for (const o of [-t, t]) L(p(k, 0, o), p(k, y1, o), CY, 0.22, 1.6);
    }
  }
  for (const b of boxes) {
    if (b.bit) continue;
    const [x0, y0, z0, x1, y1, z1] = b,
      c = [
        [x0, z0],
        [x1, z0],
        [x1, z1],
        [x0, z1],
      ].map((p) => (b.about ? swing(p, b.about) : p));
    if (Math.max(x1 - x0, z1 - z0) < 0.2) continue;
    part = b.q.out ? OUT : 0;
    c.forEach(([x, z], i) => {
      const [X, Z] = c[(i + 1) % 4];
      L([x, y1, z], [X, y1, Z], CY, 0.3, 1.5);
      if (y1 - y0 > 0.2) L([x, y0, z], [x, y1, z], CY, 0.13, 1.4);
    });
  }
  /* the plate it stands on: the whole plot, and the smaller one that takes its place while the gardens are left out */
  const edge = f ? 0.1 : 0.22,
    plate = (set) => [0, 1, 2, 3].map((i) => (i < 2 ? Math.min(...set.map((q) => q.r[i])) - edge : Math.max(...set.map((q) => q.r[i])) + edge)),
    box = plate(rooms);
  for (const [[a, b, c, d], which] of rooms.some((q) => q.out)
    ? [
        [box, OUT],
        [plate(inside), ALONE],
      ]
    : [[box, 0]]) {
    part = which;
    const fake = { id: rooms[0].id, part: which };
    block([a, -0.2, b, c, -0.015, d, 0.5], 0.8, 6, fake);
    for (const [y, al, w] of [
      [-0.015, 0.85, 2.4],
      [-0.2, 0.35, 1.8],
    ]) {
      const p = [
        [a, y, b],
        [c, y, b],
        [c, y, d],
        [a, y, d],
      ];
      p.forEach((q, i) => L(q, p[(i + 1) % 4], CY, al, w));
    }
    for (const [x, z] of [
      [a, b],
      [c, b],
      [c, d],
      [a, d],
    ])
      L([x, -0.2, z], [x, -0.015, z], CY, 0.5);
  }
  part = OUT;
  for (const yard of rooms.filter((q) => q.out)) {
    const [a, b, c, d] = yard.r,
      n = Math.max(1, Math.round((c - a) / 0.3)),
      k = Math.max(1, Math.round((d - b) / 0.32));
    // a fence, with a gap wherever there is a gate
    const fence = (side, from, to, count, p) => {
      const gates = openings.filter((o) => o.room === yard.id && o.side === side).sort((q, r) => q.a - r.a);
      for (let i = 0; i <= count; i++) {
        const u = from + ((to - from) * i) / count;
        if (!gates.some((o) => u > o.a && u < o.b)) L(p(u, 0), p(u, 0.55), CY, 0.3, 1.5);
      }
      let u = from;
      for (const o of [...gates, { a: to, b: to }]) {
        if (o.a > u) L(p(u, 0.55), p(o.a, 0.55), CY, 0.5, 1.8);
        u = Math.max(u, o.b);
      }
    };
    const ahead = inFront(home, yard);
    fence(ahead ? "N" : "S", a, c, n, (u, y) => [u, y, ahead ? b : d]);
    fence("W", b, d, k, (u, y) => [a, y, u]);
    fence("E", b, d, k, (u, y) => [c, y, u]);
  }
  const ring = (x, z, r, y, al, m = 30) => {
    for (let i = 0; i < m; i++) {
      const p = (k) => [x + Math.sin((k / m) * 6.2832) * r, y, z + Math.cos((k / m) * 6.2832) * r];
      L(p(i), p(i + 1), CY, al, 1.8);
    }
  };
  for (const s of items) {
    const [a, b, c, d] = s.r,
      x = (a + c) / 2,
      z = (b + d) / 2,
      r = Math.min(c - a, d - b) / 2;
    if (s.kind === "round") {
      ring(x, z, r, 0.5, 0.8);
      ring(x, z, r, 0, 0.25);
      for (let i = 0; i < 8; i++) {
        const u = i * 0.785,
          p = [x + Math.sin(u) * r, z + Math.cos(u) * r];
        L([p[0], 0, p[1]], [p[0], 0.5, p[1]], CY, 0.3, 1.5);
      }
    }
    if (s.kind === "pond") {
      ring(x, z, r, 0.22, 0.8, 22);
      ring(x, z, r * 0.43, 0.5, 0.7, 14);
      ring(x, z, r, 0, 0.4, 22);
    }
    if (s.kind === "shed") {
      for (const q of [b, d]) {
        L([a, 1.15, q], [x, 1.5, q], CY, 0.6);
        L([x, 1.5, q], [c, 1.15, q], CY, 0.6);
      }
      L([x, 1.5, b], [x, 1.5, d], CY, 0.6);
    }
  }

  for (const s of home.stairs.filter((q) => q.f === f - 1))
    for (let i = 0; i < STEPS; i++) {
      const [a, b, c, d] = step(s, i),
        al = 0.12 + i * 0.065,
        p = [
          [a, 0, b],
          [c, 0, b],
          [c, 0, d],
          [a, 0, d],
        ];
      p.forEach((q, j) => L(q, p[(j + 1) % 4], CY, al, 1.8));
    }
  /* light: which lamps each point can see */
  const count = P.length / 3,
    L0 = new Float32Array(count * 4),
    L1 = new Float32Array(count * 4),
    L2 = new Float32Array(count * 4),
    ao = new Float32Array(count);
  const solid = boxes.filter((block) => {
    const [a, y0, b, c, y1, d] = block;
    return !block.bit && y1 - y0 > 0.03 && Math.max(c - a, d - b) > 0.12 && Math.min(c - a, d - b) > 0.02;
  }); // a tap or a handle casts no shadow worth working out
  const block1 = (ax, ay, az, bx, by, bz, solids = solid, closed = false) => {
    const dx = bx - ax,
      dy = by - ay,
      dz = bz - az;
    for (const s of walls) {
      const x = s.o === "x",
        den = x ? dz : dx;
      if (Math.abs(den) < 1e-6) continue;
      const t = (s.c - (x ? az : ax)) / den;
      if (t <= 0.002 || t >= 0.998) continue;
      const y = ay + dy * t;
      if (y > H) continue;
      const p = x ? ax + dx * t : az + dz * t;
      if (p < s.a || p > s.b) continue;
      let hole = 0;
      for (const h of s.holes)
        if (p > h.a && p < h.b && y > h.y0 && y < h.y1 && !(closed && h.door && h.b - h.a < 1.3)) {
          hole = 1;
          break;
        }
      if (!hole) return 1;
    }
    for (const b of solids) {
      let t0 = 0,
        t1 = 1,
        ox = ax,
        oz = az,
        rx = dx,
        rz = dz;
      if (b.about) {
        // the ray turned back the other way, instead of the box
        const x = ax - b.about[0],
          z = az - b.about[1];
        ox = b.about[0] + (x + z) * EIGHTH;
        oz = b.about[1] + (z - x) * EIGHTH;
        rx = (dx + dz) * EIGHTH;
        rz = (dz - dx) * EIGHTH;
      }
      for (let k = 0; k < 3; k++) {
        const o = k ? (k === 1 ? ay : oz) : ox,
          d = k ? (k === 1 ? dy : rz) : rx,
          lo = b[k],
          hi = b[k + 3];
        if (Math.abs(d) < 1e-7) {
          if (o < lo || o > hi) {
            t0 = 2;
            break;
          }
          continue;
        }
        let u = (lo - o) / d,
          w = (hi - o) / d;
        if (u > w) [u, w] = [w, u];
        if (u > t0) t0 = u;
        if (w < t1) t1 = w;
        if (t0 > t1) break;
      }
      if (t0 < t1 - 1e-4 && t1 > 0.004) return 1;
    }
    return 0;
  };
  const own = lamps.map((l) => slot.get(l.room)),
    area = lamps.map((l) => {
      const r = rm(l.room).r;
      return (r[2] - r[0]) * (r[3] - r[1]);
    });
  const tuck = (i) => {
    const k = A[i * 4 + 1];
    const px = P[i * 3] + N[i * 3] * 0.025,
      py = P[i * 3 + 1] + N[i * 3 + 1] * 0.025,
      pz = P[i * 3 + 2] + N[i * 3 + 2] * 0.025,
      nx = N[i * 3],
      ny = N[i * 3 + 1],
      nz = N[i * 3 + 2];
    return [k, px, py, pz, nx, ny, nz];
  };
  const bake = (i) => {
    const [k, px, py, pz, nx, ny, nz] = tuck(i);
    if (k > 4.5) {
      ao[i] = 1;
      return;
    }
    let open = 0,
      sum = 0;
    const close = solid.filter((b) => {
      const e = b.about ? 1.4 + Math.max(b[3] - b[0], b[5] - b[2]) : 0.95;
      return px > b[0] - e && px < b[3] + e && pz > b[2] - e && pz < b[5] + e && py < b[4] + e;
    });
    for (const s of sph) {
      let [x, y, z] = s;
      if (ny < 0.5) {
        const t = nx ? [nx * y, x, z] : [x, z, nz * y];
        [x, y, z] = t;
      }
      const w = x * nx + y * ny + z * nz;
      if (w <= 0) continue;
      sum += w;
      if (!block1(px, py, pz, px + x * 0.9, py + y * 0.9, pz + z * 0.9, close)) open += w;
    }
    ao[i] = sum ? open / sum : 1;
    lamps.forEach((l, j) => {
      const [lx, ly, lz] = lampAt[j],
        same = own[j] === A[i * 4 + 2],
        n = same ? 9 : 5,
        dx = lx - px,
        dy = ly - py,
        dz = lz - pz,
        far = dx * dx + dy * dy + dz * dz;
      if (far > 60) return;
      let e = 0;
      const rad = l.table ? 0.1 : 0.2;
      for (let m = 0; m < n; m++) {
        const a = m * 2.4 + rnd(),
          r = rad * Math.sqrt((m + 0.5) / n),
          x = dx + Math.cos(a) * r,
          z = dz + Math.sin(a) * r,
          d2 = x * x + dy * dy + z * z,
          c = (x * nx + dy * ny + z * nz) / Math.sqrt(d2);
        if (c <= 0) continue;
        if (!block1(px, py, pz, px + x * 0.97, py + dy * 0.97, pz + z * 0.97)) e += c / (d2 + 0.35);
      }
      let val = (e / n) * l.pow;
      if (same) val += (l.pow * 0.28 * ao[i]) / Math.sqrt(area[j] + 2);
      (j < 4 ? L0 : j < 8 ? L1 : L2)[i * 4 + (j % 4)] = val;
    });
  };

  /* the sun: which points it reaches through a window, past the furniture, or in a garden past the house itself. Worked out again
     when it has moved, a slice at a time like the lamps, and shown once every point is done. */
  const panes = openings.filter((o) => !o.door && !o.inner && !o.low),
    whole = home.rooms.filter((q) => !q.out).map((q) => [q.r, (q.f - f) * (H + 0.2), (q.f - f) * (H + 0.2) + H + (q.f === home.floors.length - 1 ? 0.9 : 0.2)]),
    covers = [...whole, ...items.filter((s) => s.kind === "shed").map((s) => [s.r, 0, 1.1])],
    // is there a house (or a shed) between this point and the sun?
    shaded = (x, y, z, [sx, sy, sz]) =>
      covers.some(([[a, b, c, d], low, high]) => {
        let t0 = 0.02,
          t1 = 80;
        for (const [o, w, lo, hi] of [
          [x, sx, a, c],
          [y, sy, low, high],
          [z, sz, b, d],
        ]) {
          if (Math.abs(w) < 1e-6) {
            if (o < lo || o > hi) return false;
            continue;
          }
          const u = (lo - o) / w,
            v = (hi - o) / w;
          t0 = Math.max(t0, Math.min(u, v));
          t1 = Math.min(t1, Math.max(u, v));
        }
        return t0 < t1 - 0.02;
      }),
    reach = (x, y, z, way) => {
      for (const o of panes) {
        const k = o.ns ? 2 : 0,
          facing = way[k] * o.out[o.ns ? 1 : 0];
        if (facing < 0.02) continue;
        const t = (o.k - (o.ns ? z : x)) / way[k];
        if (t < 0.01) continue;
        const m = (o.ns ? x : z) + way[2 - k] * t,
          h = y + way[1] * t;
        if (m < o.a || m > o.b || h < SILL || h > 2) continue;
        // nobody knows which inside doors stand open, so the sun goes no further than the room, or through a wide way without a door
        if (block1(x, y, z, x + way[0] * t * 0.97, h - way[1] * t * 0.03, z + way[2] * t * 0.97, solid, true)) continue;
        return shaded(x + way[0] * (t + 0.15), h, z + way[2] * (t + 0.15), way) ? 0 : 1;
      }
      return 0;
    };
  let shining = null;
  /* way: the direction to the sun, or null for none. True once it is worked out. */
  const shine = (way, end) => {
    if (shining?.way !== way) shining = { way, at: 0, next: new Float32Array(count), lit: new Map() };
    if (shining.done) return true;
    const S = shining,
      faces = way && panes.some((o) => way[o.ns ? 2 : 0] * o.out[o.ns ? 1 : 0] > 0.02);
    if (way && way[1] > 0.02)
      for (; S.at < count; S.at++) {
        if (!(S.at & 127) && performance.now() > end) return false;
        const i = S.at,
          out = A[i * 4 + 3] === OUT;
        if (A[i * 4 + 1] > 4.5 || (!out && !faces)) continue;
        const [, x, y, z, nx, ny, nz] = tuck(i),
          c = nx * way[0] + ny * way[1] + nz * way[2];
        if (c <= 0.01) continue;
        let n = 0;
        for (const [e, g] of [
          [-0.035, -0.02],
          [0.03, -0.035],
          [-0.03, 0.035],
          [0.035, 0.02],
        ]) {
          const at = ny > 0.5 ? [x + e, y, z + g] : [x + (nx ? 0 : e), y + g, z + (nx ? e : 0)];
          n += out ? (shaded(...at, way) ? 0 : 1) : reach(...at, way);
        }
        if (!n) continue;
        S.next[i] = (n / 4) * Math.sqrt(c);
        // a floor or furniture in the light counts, a bright door frame doesn't
        if (!out && n > 2 && ny > 0.5) {
          const q = inside.find((o) => x > o.r[0] && x < o.r[2] && z > o.r[1] && z < o.r[3]);
          if (q) S.lit.set(q.of || q.id, (S.lit.get(q.of || q.id) || 0) + 1);
        }
      }
    sun.set(S.next);
    gs.needsUpdate = true;
    return (S.done = true);
  };

  const geo = new T.BufferGeometry();
  geo.setAttribute("position", new T.Float32BufferAttribute(P, 3));
  geo.setAttribute("normal", new T.Float32BufferAttribute(N, 3));
  geo.setAttribute("aA", new T.Float32BufferAttribute(A, 4));
  const g0 = new T.BufferAttribute(L0, 4),
    g1 = new T.BufferAttribute(L1, 4),
    g2 = new T.BufferAttribute(L2, 4),
    ga = new T.BufferAttribute(ao, 1),
    sun = new Float32Array(count),
    gs = new T.BufferAttribute(sun, 1);
  geo.setAttribute("l0", g0);
  geo.setAttribute("l1", g1);
  geo.setAttribute("l2", g2);
  geo.setAttribute("ao", ga);
  geo.setAttribute("sun", gs);
  geo.setIndex(I);
  const u = {
    ...uni,
    uL: { value: Array.from({ length: LAMPS }, () => new T.Vector3()) },
    uR: { value: Array.from({ length: ROOMS }, () => new T.Vector4()) },
    uH: { value: new Float32Array(ROOMS) },
    uDim: { value: 1 },
    uAmb: { value: 1 },
    uSun: { value: new T.Vector3() },
  };
  // What isn't shown is put out of sight as a whole, never with a discard here: with one in it, a tablet's graphics chip
  // can no longer skip what is hidden behind something else (19 frames a second instead of 60 on one wall tablet).
  const mat = new T.ShaderMaterial({
    uniforms: u,
    vertexShader: `
    attribute vec4 aA,l0,l1,l2; attribute float ao,sun; uniform vec3 uSun; uniform vec3 uL[${LAMPS}]; uniform vec4 uR[${ROOMS}]; uniform float uH[${ROOMS}];
    varying vec3 vI,vP,vN,vM; varying float vS,vK,vO,vH,vQ; varying vec4 vR; uniform float uOut;
    const vec3 STUFF[${STUFF.length}]=vec3[${STUFF.length}](${STUFF.map((c) => `vec3(${c.map((v) => v.toFixed(3)).join()})`).join()});
    void main(){ vQ=aA.w<.5?1.:aA.w<1.5?uOut:1.-uOut; int i=int(aA.z+.5); vR=uR[i]; vH=uH[i]; vS=aA.x; vK=aA.y; vM=STUFF[int(max(0.,-aA.y)+.5)]; vO=ao; vP=position; vN=normal;
      vI=uL[0]*l0.x+uL[1]*l0.y+uL[2]*l0.z+uL[3]*l0.w+uL[4]*l1.x+uL[5]*l1.y+uL[6]*l1.z+uL[7]*l1.w+uL[8]*l2.x+uL[9]*l2.y+uL[10]*l2.z+uL[11]*l2.w+uSun*sun; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); if(vQ<.004) gl_Position=vec4(0.,0.,2.,1.); }`,
    fragmentShader: `varying vec3 vI,vP,vN,vM; varying float vS,vK,vO,vH,vQ; varying vec4 vR; uniform float uDim,uAmb,uT,uRain;
    float h1(vec2 p){ return fract(sin(dot(p,vec2(12.98,78.23)))*43758.5); }
    void main(){ vec3 alb=vM*vS; float amb=1.;
      if(vK>.5&&vK<1.5){ float r=floor(vP.x/.17); float j=fract(vP.z/1.3+h1(vec2(r,3.))); float gap=smoothstep(0.,.05,fract(vP.x/.17))*smoothstep(0.,.012,j); alb=mix(vec3(.30,.27,.25),vec3(.40,.35,.31),h1(vec2(r,floor(vP.z/1.3+h1(vec2(r,3.))))))*(.55+.45*gap); }
      else if(vK>1.5&&vK<2.5){ vec2 g=abs(fract(vP.xz/.42)-.5); alb=vec3(.36,.40,.42)*(1.-.4*smoothstep(.47,.49,max(g.x,g.y))); }
      else if(vK>2.5&&vK<3.5){ float n=h1(floor(vP.xz*14.)); alb=mix(vec3(.13,.21,.18),vec3(.2,.3,.24),n); amb=1.25;
        if(uRain>.01) for(int k=0;k<3;k++){ float fk=float(k); vec2 q=vP.xz*1.25+fk*vec2(3.7,9.1); vec2 c=floor(q); float ph=h1(c+fk); float t=fract(uT*.75+ph); vec2 o=vec2(h1(c+t-fract(t)+1.),h1(c+7.))*.6+.2; float d=length(fract(q)-o); alb+=vec3(.25,.6,.7)*uRain*smoothstep(.035,0.,abs(d-t*.34))*(1.-t)*.9; } }
      else if(vK>3.5&&vK<4.5) alb=vec3(.34,.39,.42);
      else if(vK>4.5&&vK<5.5) alb=vec3(0.);
      vec3 c=alb*vI*4.6; c+=alb*vec3(.03,.18,.23)*uAmb*amb*(.25+.75*vO)*(vN.y>.5?1.:.75);
      if(vK>4.5&&vK<5.5) c=vec3(0.,.42,.44); if(vK>5.5) c=vec3(.0,.035,.045)*(vN.y>.5?1.:1.8);
      if(vN.y>.5&&vK>.5&&vK<3.5){ c=mix(c,vR.rgb*(.30+.35*vO)+c*.45,vR.a); }
      if(vK<4.5) c+=vR.rgb*vR.a*.10*vO+vec3(0.,.10,.11)*vH*(.4+.6*vO);
      c=1.-exp(-c*1.55); c=pow(c,vec3(.82)); gl_FragColor=vec4(c*uDim,1.)*vQ; }`,
  });
  const group = new T.Group(),
    mesh = new T.Mesh(geo, mat);
  mesh.frustumCulled = false;
  group.add(mesh);
  const still = new Lines(line.length + 4, uni, u.uDim);
  for (const [a, b, c, al, w, which] of line) still.seg(a, b, c, al, w, 0, which);
  still.end();
  group.add(still.mesh);
  const live = new Lines(640, uni, u.uDim);
  group.add(live.mesh);
  return {
    f,
    group,
    mesh,
    u,
    rooms,
    inside,
    slot,
    lamps,
    lampAt,
    openings: openings.filter((o) => !o.inner || o.gate),
    box,
    live,
    count,
    bake,
    shine,
    sunny: (id) => Boolean(shining?.done && shining.lit.get(id) > 5),
    done() {
      g0.needsUpdate = g1.needsUpdate = g2.needsUpdate = ga.needsUpdate = true;
    },
  };
}

/* the house shut: full-height walls, lit windows and a roof round the same plan. uCut slices it away from the ridge down. */
export const STOREY = H + 0.2,
  RIDGE = 1.7;
export function shellOf(home, f, uni, F) {
  const inside = F.inside,
    top = f === home.floors.length - 1,
    P = [],
    N = [],
    K = [],
    I = [],
    line = [],
    t = 0.12,
    L = (a, b, al = 0.9, w = 2.2, c = CY) => line.push([a, b, c, al, w]),
    rm = (id) => home.rooms.find((q) => q.id === id);
  const quad = (p, n, k, r) => {
    const i = P.length / 3;
    for (const q of p) {
      P.push(...q);
      N.push(...n);
      K.push(k, r);
    }
    I.push(i, i + 1, i + 2);
    if (p.length > 3) I.push(i, i + 2, i + 3);
  };
  const outer = wallsOf(home, f).filter((s) => s.outer),
    ends = new Map(),
    holes = home.openings
      .filter((o) => !o.inner && rm(o.room)?.f === f && !rm(o.room).out)
      .map((o) => {
        const [a, b, c, d] = rm(o.room).r,
          ns = "NS".includes(o.side),
          m = (ns ? a : b) + (ns ? c - a : d - b) * o.at;
        return { o, ns, m, k: { N: b, S: d, W: a, E: c }[o.side] };
      });
  for (const s of outer) {
    const x = s.o === "x",
      r = s.rooms[0].r,
      mid = x ? (r[1] + r[3]) / 2 : (r[0] + r[2]) / 2,
      sg = s.c > mid ? 1 : -1,
      k = s.c + sg * t,
      p = (u, y, e = 0) => (x ? [u, y, k + sg * e] : [k + sg * e, y, u]),
      n = x ? [0, 0, sg] : [sg, 0, 0],
      slot = F.slot.get(s.rooms[0].id);
    const A = s.a - t,
      B = s.b + t,
      mine = holes.filter((h) => h.ns === x && Math.abs(h.k - s.c) < 0.03 && h.m > s.a && h.m < s.b).sort((a, b) => a.m - b.m);
    let u = A;
    const wall = (a, b, y0, y1) => b - a > 0.001 && quad([p(a, y0), p(b, y0), p(b, y1), p(a, y1)], n, 0, slot);
    for (const h of mine) {
      const a = Math.max(u, h.m - h.o.w / 2),
        b = Math.min(B, h.m + h.o.w / 2),
        y0 = h.o.door ? 0 : 0.9,
        y1 = 2.05;
      wall(u, a, 0, H);
      wall(a, b, 0, y0);
      wall(a, b, y1, H);
      quad([p(a, y0, -0.05), p(b, y0, -0.05), p(b, y1, -0.05), p(a, y1, -0.05)], n, h.o.door ? 3 : 1, slot);
      if (!h.o.door) {
        const q = (a + b) / 2;
        L(p(q, y0, 0.01), p(q, y1, 0.01), 0.5, 1.6);
      }
      u = b;
    }
    wall(u, B, 0, H);
    L(p(s.a, H, 0.01), p(s.b, H, 0.01), top ? 0.5 : 0.95, 2.4);
    L(p(s.a, 0.01, 0.01), p(s.b, 0.01, 0.01), 0.55, 2);
    for (const e of [s.a, s.b]) {
      const q = x ? [e, s.c] : [s.c, e],
        id = q.map((v) => Math.round(v * 20)).join(),
        c = ends.get(id) || { q };
      c[s.o] = sg;
      ends.set(id, c);
    }
  }
  for (const { q, x, z } of ends.values())
    if (x && z) L([q[0] + z * t * 1.1, 0, q[1] + x * t * 1.1], [q[0] + z * t * 1.1, H, q[1] + x * t * 1.1], 0.95, 2.4);
  for (const {
    r: [a, b, c, d],
  } of inside)
    quad(
      [
        [a - t, H, b - t],
        [c + t, H, b - t],
        [c + t, H, d + t],
        [a - t, H, d + t],
      ],
      [0, 1, 0],
      4,
      0,
    );
  if (top) {
    const v = (i, fn) => fn(...inside.map((q) => q.r[i])),
      e = 0.28,
      a = v(0, Math.min) - e,
      b = v(1, Math.min) - e,
      c = v(2, Math.max) + e,
      d = v(3, Math.max) + e,
      y = H - 0.06,
      h = H + RIDGE,
      m = (b + d) / 2,
      l = Math.hypot(h - y, m - b),
      n = [(m - b) / l, (h - y) / l];
    quad(
      [
        [a, y, b],
        [c, y, b],
        [c, h, m],
        [a, h, m],
      ],
      [0, n[0], -n[1]],
      2,
      0,
    );
    quad(
      [
        [a, y, d],
        [c, y, d],
        [c, h, m],
        [a, h, m],
      ],
      [0, n[0], n[1]],
      2,
      0,
    );
    for (const [x, s] of [
      [a + e, -1],
      [c - e, 1],
    ])
      quad(
        [
          [x, y, b + e],
          [x, y, d - e],
          [x, h - 0.12, m],
        ],
        [s, 0, 0],
        0,
        0,
      );
    for (const x of [a, c]) (L([x, y, b], [x, h, m], 0.95, 2.6), L([x, y, d], [x, h, m], 0.95, 2.6));
    L([a, h, m], [c, h, m], 1, 2.8);
    L([a, y, b], [c, y, b], 0.9, 2.4);
    L([a, y, d], [c, y, d], 0.9, 2.4);
  }
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.Float32BufferAttribute(P, 3));
  g.setAttribute("normal", new T.Float32BufferAttribute(N, 3));
  g.setAttribute("aK", new T.Float32BufferAttribute(K, 2));
  g.setIndex(I);
  const u = { ...uni, uCut: { value: 0 }, uW: { value: Array.from({ length: ROOMS }, () => new T.Vector3()) }, uLine: { value: 0 }, uSun: { value: new T.Vector3() }, uWay: { value: new T.Vector3(0, -1, 0) } };
  const mesh = new T.Mesh(
    g,
    new T.ShaderMaterial({
      side: T.DoubleSide,
      uniforms: u,
      vertexShader: `attribute vec2 aK; uniform vec3 uW[${ROOMS}]; varying vec3 vP,vN,vW; varying float vK; void main(){ vP=position; vN=normal; vK=aK.x; vW=uW[int(aK.y+.5)]; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
      fragmentShader: `varying vec3 vP,vN,vW; varying float vK; uniform float uCut; uniform vec3 uSun,uWay; void main(){ if(vP.y>uCut) discard; float lit=.62+.38*abs(vN.x)+.25*max(0.,vN.z); vec3 c=vec3(.004,.030,.040)*lit*(1.-.35*smoothstep(0.,2.4,vP.y))*2.1;
      if(vK>.5&&vK<1.5){ float y=(vP.y-.9)/1.15; c=vec3(.004,.05,.062)*(.6+.8*y)+vW*(.62+.5*(1.-y)); }
      else if(vK>1.5&&vK<2.5){ float r=abs(fract(vP.y/.17)-.5); c=vec3(.004,.034,.044)*(vN.z>0.?1.35:.8)*(.72+.5*smoothstep(.5,.4,r)); }
      else if(vK>2.5&&vK<3.5) c=vec3(.006,.058,.070);
      else if(vK>3.5) c=vec3(.003,.024,.032);
      if(vK<.5||vK>1.5) c+=vec3(.05,.075,.08)*uSun*max(0.,dot(vN,uWay))*(vK>1.5&&vK<2.5?.55+.45*smoothstep(.5,.4,abs(fract(vP.y/.17)-.5)):1.);
      float d=uCut-vP.y; c+=vec3(.35,1.,1.)*(smoothstep(.05,.0,d)+.35*exp(-d*9.)); c=pow(1.-exp(-c*1.5),vec3(.82)); gl_FragColor=vec4(c,1.); }`,
    }),
  );
  mesh.frustumCulled = false;
  const ln = new Lines(line.length + 2, uni, u.uLine);
  for (const [a, b, c, al, w] of line) ln.seg(a, b, c, al, w);
  ln.end();
  return { mesh, lines: ln.mesh, u };
}

/* crisp glowing lines, one draw call for the lot */
export class Lines {
  constructor(max, uni, dim) {
    this.max = max;
    const g = (this.g = new T.InstancedBufferGeometry());
    g.setAttribute("position", new T.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3));
    g.setIndex([0, 1, 2, 0, 2, 3]);
    for (const [k, n] of [
      ["iA", 3],
      ["iB", 3],
      ["iC", 4],
      ["iW", 3],
    ])
      g.setAttribute(k, (this[k] = new T.InstancedBufferAttribute(new Float32Array(max * n), n)));
    this.mesh = new T.Mesh(
      g,
      new T.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        blending: T.CustomBlending,
        blendEquation: T.AddEquation,
        blendSrc: T.OneFactor,
        blendDst: T.OneFactor,
        side: T.DoubleSide,
        uniforms: { ...uni, uDim: dim },
        vertexShader: `attribute vec3 iA,iB; attribute vec4 iC; attribute vec3 iW; uniform vec2 uRes; uniform float uPx,uOut; varying float vS,vL,vQ; varying vec4 vC; varying float vF; varying vec3 vB;
        void main(){ vec4 A=projectionMatrix*modelViewMatrix*vec4(iA,1.),B=projectionMatrix*modelViewMatrix*vec4(iB,1.); vec2 s=(B.xy/B.w-A.xy/A.w)*uRes; float l=length(s); vec2 d=l>1e-4?s/l:vec2(1.,0.),n=vec2(-d.y,d.x); vec4 P=mix(A,B,position.x); P.xy+=(n*position.y+d*(position.x*2.-1.)*.3)*iW.x*2.2*uPx/uRes*P.w; P.z-=.0006*P.w; gl_Position=P; vS=position.y; vL=position.x; vC=iC; vF=iW.y; vQ=iW.z<.5||iW.z>2.5?1.:iW.z<1.5?uOut:1.-uOut; vB=vec3(P.y,P.w,iW.z>2.5?1.:0.); }`,
        fragmentShader: `varying float vS,vL,vF,vQ; varying vec4 vC; varying vec3 vB; uniform float uT,uDim; uniform vec2 uLow; void main(){ float d=abs(vS); float a=(smoothstep(.42,.16,d)+.22*pow(1.-d,2.))*vC.a*uDim; if(vF>.5) a*=.12+1.6*pow(max(0.,1.-abs(fract(vL-uT*vF)-.5)*2.6),3.); a*=vQ; if(vB.z>.5) a*=clamp((vB.x/vB.y-uLow.x)/uLow.y,0.,1.); gl_FragColor=vec4(vC.rgb*a+vec3(a*a*.18),0.); }`,
      }),
    );
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = 3;
    this.n = 0;
  }
  start() {
    this.n = 0;
  }
  seg(a, b, c = CY, al = 1, w = 2, flow = 0, part = 0) {
    const i = this.n;
    if (i >= this.max) return;
    this.n++;
    this.iA.array.set(a, i * 3);
    this.iB.array.set(b, i * 3);
    this.iC.array.set([c[0], c[1], c[2], al], i * 4);
    this.iW.array.set([w, flow, part], i * 3);
  }
  path(p, c, al, w, flow, part) {
    for (let i = 1; i < p.length; i++) this.seg(p[i - 1], p[i], c, al, w, flow, part);
  }
  ring(x, y, z, r, c, al, w, n = 28) {
    let p;
    for (let i = 0; i <= n; i++) {
      const a = (i / n) * 6.2832,
        q = [x + Math.sin(a) * r, y, z + Math.cos(a) * r];
      if (p) this.seg(p, q, c, al, w);
      p = q;
    }
  }
  end() {
    this.g.instanceCount = this.n;
    for (const k of ["iA", "iB", "iC", "iW"]) this[k].needsUpdate = true;
    this.mesh.visible = this.n > 0;
  }
}

/* bulbs and the haze round them */
export function glows(max, uni) {
  const g = new T.BufferGeometry(),
    p = new Float32Array(max * 3),
    c = new Float32Array(max * 4),
    A = new T.BufferAttribute(p, 3),
    B = new T.BufferAttribute(c, 4);
  g.setAttribute("position", A);
  g.setAttribute("aC", B);
  const m = new T.Points(
    g,
    new T.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: T.CustomBlending,
      blendSrc: T.OneFactor,
      blendDst: T.OneFactor,
      uniforms: uni,
      vertexShader: `attribute vec4 aC; uniform float uPx,uM; varying vec3 vC; void main(){ vC=aC.rgb; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); gl_PointSize=aC.w*uM*uPx; }`,
      fragmentShader: `varying vec3 vC; void main(){ float r=length(gl_PointCoord-.5)*2.; if(r>1.) discard; float a=.16*pow(1.-r,2.)+1.3*smoothstep(.09,.03,r); gl_FragColor=vec4(vC*a,0.); }`,
    }),
  );
  m.frustumCulled = false;
  m.renderOrder = 4;
  return {
    mesh: m,
    n: 0,
    start() {
      this.n = 0;
    },
    put(q, col, size) {
      if (this.n >= max) return;
      p.set(q, this.n * 3);
      c.set([...col, size], this.n * 4);
      this.n++;
    },
    end() {
      g.setDrawRange(0, this.n);
      A.needsUpdate = B.needsUpdate = true;
    },
  };
}

/* a person, as the house senses one: a shape made of light, never a name */
export function figures(max, uni, dim) {
  const prof = [
      [0, 0],
      [0.13, 0],
      [0.15, 0.1],
      [0.13, 0.5],
      [0.19, 0.85],
      [0.21, 1.2],
      [0.23, 1.38],
      [0.1, 1.46],
      [0.06, 1.5],
      [0.11, 1.56],
      [0.125, 1.66],
      [0.1, 1.77],
      [0, 1.82],
    ].map(([x, y]) => new T.Vector2(x, y)),
    g = new T.LatheGeometry(prof, 16);
  g.scale(0.86, 0.86, 0.6);
  const ig = new T.InstancedBufferGeometry();
  ig.index = g.index;
  ig.setAttribute("position", g.attributes.position);
  ig.setAttribute("normal", g.attributes.normal);
  const P = new T.InstancedBufferAttribute(new Float32Array(max * 4), 4),
    C = new T.InstancedBufferAttribute(new Float32Array(max * 3), 3);
  ig.setAttribute("iP", P);
  ig.setAttribute("iC", C);
  const m = new T.Mesh(
    ig,
    new T.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: T.CustomBlending,
      blendSrc: T.OneFactor,
      blendDst: T.OneFactor,
      uniforms: { ...uni, uDim: dim },
      vertexShader: `attribute vec4 iP; attribute vec3 iC; varying vec3 vN,vV,vC; varying float vY; void main(){ vec4 q=modelViewMatrix*vec4(position+iP.xyz,1.); vN=normalMatrix*normal; vV=vec3(0.,0.,1.); vY=position.y; vC=iC*iP.w; gl_Position=projectionMatrix*q; }`,
      fragmentShader: `varying vec3 vN,vV,vC; varying float vY; uniform float uT,uDim; void main(){ float f=1.-abs(dot(normalize(vN),vV)); float s=smoothstep(.2,.65,sin(vY*70.-uT*3.)*.5+.5); gl_FragColor=vec4(vC*uDim*(.10+.26*s*(.4+f)+.85*f*f),0.); }`,
    }),
  );
  m.frustumCulled = false;
  m.renderOrder = 3;
  return {
    mesh: m,
    n: 0,
    start() {
      this.n = 0;
    },
    put(x, y, z, c, a) {
      if (this.n >= max) return;
      P.array.set([x, y, z, a], this.n * 4);
      C.array.set(c, this.n * 3);
      this.n++;
    },
    end() {
      ig.instanceCount = this.n;
      P.needsUpdate = C.needsUpdate = true;
      m.visible = this.n > 0;
    },
  };
}

/* what the cameras on one floor can see: light lying on the ground, with a pulse running out from each camera.
   It fades out at uLow, the bottom of the model's part of the screen: a view can reach far past the garden */
export function sights(home, f, uni, dim) {
  const cameras = home.cameras.filter((camera) => home.rooms.find((room) => room.id === camera.room).f === f).slice(0, 16),
    walls = wallsOf(home, f),
    at = [],
    way = [];
  const views = cameras.map((camera, i) => {
    const { x, z, edge } = sightOf(home, camera, walls);
    for (let k = 1; k < edge.length; k++) {
      at.push(x, 0.05, z, edge[k - 1][0], 0.05, edge[k - 1][1], edge[k][0], 0.05, edge[k][1]);
      for (const p of [null, edge[k - 1], edge[k]]) way.push(p ? Math.hypot(p[0] - x, p[1] - z) : 0, camera.far, i);
    }
    return { camera, x, z, edge };
  });
  const g = new T.BufferGeometry(),
    colours = Array.from({ length: 16 }, () => new T.Vector4());
  g.setAttribute("position", new T.Float32BufferAttribute(at, 3));
  g.setAttribute("aW", new T.Float32BufferAttribute(way, 3));
  const mesh = new T.Mesh(
    g,
    new T.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      side: T.DoubleSide,
      blending: T.CustomBlending,
      blendSrc: T.OneFactor,
      blendDst: T.OneFactor,
      uniforms: { ...uni, uDim: dim, uS: { value: colours } },
      vertexShader: `attribute vec3 aW; uniform vec4 uS[16]; varying vec3 vC; varying vec2 vW,vB; void main(){ vec4 s=uS[int(aW.z+.5)]; vC=s.rgb*s.a; vW=aW.xy; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); vB=gl_Position.yw; }`,
      fragmentShader: `varying vec3 vC; varying vec2 vW,vB; uniform float uT,uDim; uniform vec2 uLow; void main(){ float u=vW.x/vW.y; float p=fract(uT*.22)*1.35; float a=.10+.20*(1.-u)*(1.-u)+.22*smoothstep(.16,0.,abs(u-p))*(1.-u*.6); a*=clamp((vB.x/vB.y-uLow.x)/uLow.y,0.,1.); gl_FragColor=vec4(vC*uDim*a,0.); }`,
    }),
  );
  mesh.frustumCulled = false;
  mesh.renderOrder = 2;
  return { mesh, views, colours };
}

/* a camera's own picture, laid back over the ground it covers. Each point of the ground asks where in the picture it is: a camera
   h metres up, looking down by `tilt`, sees it there. A very wide one bends its picture evenly, so that is undone the same way. */
export function pictures(home, F, uni) {
  return F.sight.views.map(({ camera, x, z, edge }) => {
    const at = [];
    for (let k = 1; k < edge.length; k++) at.push(x, 0.035, z, edge[k - 1][0], 0.035, edge[k - 1][1], edge[k][0], 0.035, edge[k][1]);
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute(at, 3));
    const canvas = document.createElement("canvas"),
      map = new T.CanvasTexture(canvas),
      turn = (camera.aim * Math.PI) / 180;
    map.generateMipmaps = false;
    map.minFilter = map.magFilter = T.LinearFilter;
    const u = {
      ...uni,
      uDim: F.u.uDim,
      map: { value: map },
      uEye: { value: new T.Vector3(x, Math.max(0.4, camera.h), z) },
      uAim: { value: new T.Vector2(Math.sin(turn), -Math.cos(turn)) },
      uLens: { value: new T.Vector4() },
      uFar: { value: camera.far },
      uOn: { value: 0 },
    };
    const mesh = new T.Mesh(
      g,
      new T.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        side: T.DoubleSide,
        blending: T.CustomBlending,
        blendSrc: T.OneFactor,
        blendDst: T.OneMinusSrcAlphaFactor,
        uniforms: u,
        vertexShader: `varying vec3 vP; varying vec2 vB; void main(){ vP=position; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); vB=gl_Position.yw; }`,
        fragmentShader: `varying vec3 vP; varying vec2 vB; uniform sampler2D map; uniform vec3 uEye; uniform vec2 uAim,uLow; uniform vec4 uLens; uniform float uFar,uOn,uDim;
        void main(){ vec2 q=vP.xz-uEye.xz; float ahead=dot(q,uAim),side=dot(q,vec2(-uAim.y,uAim.x)),c=cos(uLens.z),s=sin(uLens.z);
          float f=ahead*c+uEye.y*s,up=ahead*s-uEye.y*c; vec2 n;
          if(uLens.w>.5) n=vec2(atan(side,f),atan(up,length(vec2(f,side))))/uLens.xy; else n=vec2(side,up)/max(f,.001)/uLens.xy;
          vec2 e=smoothstep(1.,.88,abs(n)); float a=e.x*e.y*step(.001,f)*(1.-.75*smoothstep(.7,1.,length(q)/uFar))*uOn*uDim*.94*clamp((vB.x/vB.y-uLow.x)/uLow.y,0.,1.);
          vec3 p=texture2D(map,clamp(n*.5+.5,0.,1.)).rgb; p=mix(vec3(dot(p,vec3(.3,.59,.11))),p,.85)*vec3(.92,1.02,1.04); gl_FragColor=vec4(p*a,a); }`,
      }),
    );
    mesh.frustumCulled = false;
    mesh.visible = false;
    mesh.renderOrder = 1;
    return {
      camera,
      mesh,
      on: u.uOn,
      /* a new still, no bigger than it needs to be */
      show(image) {
        const w = Math.min(640, image.naturalWidth || 640),
          h = Math.round((w * (image.naturalHeight || 360)) / (image.naturalWidth || 640));
        if (canvas.width !== w || canvas.height !== h) {
          canvas.width = w;
          canvas.height = h;
          map.dispose();
        }
        canvas.getContext("2d").drawImage(image, 0, 0, w, h);
        map.needsUpdate = true;
        const bent = camera.wide > FLAT ? 1 : 0,
          half = (camera.wide * Math.PI) / 360,
          tall = bent ? (half * h) / w : Math.atan((Math.tan(half) * h) / w);
        const tilt = ((camera.tilt ?? lookDown(camera, h / w)) * Math.PI) / 180;
        u.uLens.value.set(bent ? half : Math.tan(half), bent ? tall : Math.tan(tall), tilt, bent);
        this.ready = true;
      },
      dispose() {
        map.dispose();
      },
    };
  });
}

/* screens that are on: a lit pane with colours drifting over it, for a television or a computer, and the light it throws on the floor
   in front (a seed under nought). Never what is really playing. */
export function screens(max, uni, dim) {
  const g = new T.BufferGeometry(),
    P = new T.BufferAttribute(new Float32Array(max * 12), 3),
    U = new T.BufferAttribute(new Float32Array(max * 12), 3),
    index = [];
  for (let i = 0; i < max; i++) index.push(i * 4, i * 4 + 1, i * 4 + 2, i * 4, i * 4 + 2, i * 4 + 3);
  g.setAttribute("position", P);
  g.setAttribute("aU", U);
  g.setIndex(index);
  const mesh = new T.Mesh(
    g,
    new T.ShaderMaterial({
      side: T.DoubleSide,
      transparent: true,
      depthWrite: false,
      blending: T.CustomBlending,
      blendSrc: T.OneFactor,
      blendDst: T.OneMinusSrcAlphaFactor,
      uniforms: { ...uni, uDim: dim },
      vertexShader: `attribute vec3 aU; varying vec3 vU; void main(){ vU=aU; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); gl_Position.z-=.0008*gl_Position.w; }`,
      fragmentShader: `varying vec3 vU; uniform float uT,uDim; void main(){ vec2 p=vU.xy; float t=uT*.6+abs(vU.z)*7.; vec3 c=.5+.5*cos(vec3(0.,2.1,4.2)+t*.7+p.x*3.+sin(p.y*4.+t)*1.3); c=mix(vec3(.1,.75,.85),c,.45)*(.55+.45*sin(p.x*5.+t*1.7)*sin(p.y*3.-t)); vec2 e=smoothstep(.5,.44,abs(p-.5)); if(vU.z<0.){ vec2 q=vec2((p.x-.5)*2.,p.y); float a=smoothstep(1.,.1,abs(q.x))*smoothstep(1.,.05,q.y)*(.75+.25*sin(t*3.1)*sin(t*1.3)); gl_FragColor=vec4(mix(vec3(.1,.7,.9),c,.3)*a*.85*uDim,0.); } else gl_FragColor=vec4((c*1.1+.12)*e.x*e.y*uDim,1.); }`,
    }),
  );
  mesh.frustumCulled = false;
  mesh.renderOrder = 2;
  let n = 0;
  return {
    mesh,
    start() {
      n = 0;
    },
    put(corners, seed) {
      if (n >= max) return;
      corners.forEach((p, i) => {
        P.array.set(p, n * 12 + i * 3);
        U.array.set([[0, 0], [1, 0], [1, 1], [0, 1]][i].concat(seed), n * 12 + i * 3);
      });
      n++;
    },
    end() {
      g.setDrawRange(0, n * 6);
      P.needsUpdate = U.needsUpdate = true;
      mesh.visible = n > 0;
    },
  };
}

/* What a piece does while it is working, drawn over it: a lit screen, a turning drum, glowing rings, warm air rising, water. k: how
   far it has come on (0 to 1), clock: seconds. Returns where its glow is and what colour, or null. */
export function perform(piece, { lines: L, screen }, k, clock) {
  const { w, d, at } = standing(piece),
    p = (x, y, z) => {
      const [X, Z] = at(x, z);
      return [X, y, Z];
    },
    loop = (x, y, z, r, up, colour, al, wide = 2.4, n = 20, from = 0, to = 1) => {
      let last;
      for (let i = 0; i <= n; i++) {
        const a = (from + ((to - from) * i) / n) * 6.2832,
          q = up ? p(x + Math.sin(a) * r, y + Math.cos(a) * r, z) : p(x + Math.sin(a) * r, y, z + Math.cos(a) * r);
        if (last) L.seg(last, q, colour, al, wide);
        last = q;
      }
    };
  const warm = [1, 0.42, 0.1],
    seed = (piece.r[0] * 3.7 + piece.r[1]) % 1;
  if (piece.kind === "tv") {
    const z = d * 0.42 + 0.056;
    screen.put([p(w * 0.03 + 0.02, 0.565, z), p(w * 0.97 - 0.02, 0.565, z), p(w * 0.97 - 0.02, 1.14, z), p(w * 0.03 + 0.02, 1.14, z)], seed);
    L.path([p(w * 0.03, 0.54, z), p(w * 0.97, 0.54, z), p(w * 0.97, 1.16, z), p(w * 0.03, 1.16, z), p(w * 0.03, 0.54, z)], CY, 0.9 * k, 2.4);
    screen.put([p(w * 0.12, 0.03, d + 0.02), p(w * 0.88, 0.03, d + 0.02), p(w * 1.35, 0.03, d + 1.9), p(-w * 0.35, 0.03, d + 1.9)], -1 - seed);
    const f = 0.8 + 0.2 * Math.sin(clock * 2.3 + seed * 9) * Math.sin(clock * 1.1);
    return [p(w / 2, 0.75, d + 0.35), [0.05 * k * f, 0.5 * k * f, 0.62 * k * f], 3.4];
  }
  if (piece.kind === "desk") {
    if (w <= 0.7 || d <= 0.38) return [p(w / 2, 0.8, d / 2), [0, 0.3 * k, 0.4 * k], 1.6];
    const z = d * 0.33 + 0.038,
      m = w * 0.44;
    screen.put([p(m - 0.255, 0.835, z), p(m + 0.255, 0.835, z), p(m + 0.255, 1.125, z), p(m - 0.255, 1.125, z)], seed);
    return [p(m, 0.9, d + 0.15), [0.03 * k, 0.34 * k, 0.44 * k], 1.9];
  }
  if (piece.kind === "washer") {
    // the drum turns one way for a while and then the other, as they do
    const r = Math.min(0.165, w * 0.29),
      z = d + 0.034,
      spin = Math.sin(clock * 0.35) * 9 + clock * 0.4;
    loop(w / 2, 0.4, z, r, 1, CY, 0.95 * k, 2.8);
    for (let i = 0; i < 3; i++) {
      const from = spin / 6.2832 + i / 3;
      loop(w / 2, 0.4, z, r * 0.72, 1, ICE, 0.9 * k, 3, 6, from, from + 0.17);
      const a = (from + 0.05) * 6.2832;
      L.seg(p(w / 2 + Math.sin(a) * r * 0.2, 0.4 + Math.cos(a) * r * 0.2, z), p(w / 2 + Math.sin(a) * r * 0.62, 0.4 + Math.cos(a) * r * 0.62, z), CY, 0.6 * k, 2);
    }
    L.path([p(0, 0.87, 0), p(w, 0.87, 0), p(w, 0.87, d), p(0, 0.87, d), p(0, 0.87, 0)], CY, (0.45 + 0.2 * Math.sin(clock * 4)) * k, 2.2);
    return [p(w / 2, 0.4, d + 0.2), [0, 0.42 * k, 0.45 * k], 1.7];
  }
  if (piece.kind === "cooker") {
    const f = 0.8 + 0.2 * Math.sin(clock * 1.7);
    for (const [x, z, r] of [
      [0.27, 0.3, 0.085],
      [0.73, 0.3, 0.11],
      [0.27, 0.72, 0.11],
      [0.73, 0.72, 0.085],
    ]) loop(w * x, 0.925, d * z, r * 0.7 * Math.min(1, w / 0.6), 0, HEED, 0.9 * k * f, 2.6, 14);
    L.path([p(0.09, 0.3, d + 0.01), p(w - 0.09, 0.3, d + 0.01), p(w - 0.09, 0.6, d + 0.01), p(0.09, 0.6, d + 0.01), p(0.09, 0.3, d + 0.01)], warm, 0.8 * k * f, 2.4);
    return [p(w / 2, 0.8, d * 0.6), [0.5 * k * f, 0.15 * k * f, 0.03 * k], 1.7];
  }
  if (piece.kind === "radiator") {
    const n = Math.max(3, Math.min(9, Math.round(w / 0.18)));
    for (let i = 0; i < n; i++) {
      const x = (w * (i + 0.5)) / n,
        u = (clock * 0.32 + i * 0.37) % 1;
      let last;
      for (let j = 0; j <= 6; j++) {
        const y = 0.72 + u * 0.4 + j * 0.055,
          q = p(x + Math.sin(j * 1.1 + clock * 1.5 + i) * 0.028, y, d + 0.03);
        if (last) L.seg(last, q, warm, Math.sin(Math.min(1, u) * Math.PI) * 0.85 * k * (1 - j / 9), 2.2);
        last = q;
      }
    }
    L.seg(p(0, 0.69, d), p(w, 0.69, d), warm, 0.9 * k, 2.6);
    return [p(w / 2, 0.5, d + 0.1), [0.42 * k, 0.13 * k, 0.02 * k], 1.8];
  }
  if (piece.kind === "bed" || piece.kind === "bunk") {
    const y = piece.kind === "bed" ? 0.56 : 0.35,
      f = 0.75 + 0.25 * Math.sin(clock * 1.2);
    for (const e of [0.08, 0.2]) L.path([p(e, y, d * 0.4 + e), p(w - e, y, d * 0.4 + e), p(w - e, y, d - e), p(e, y, d - e), p(e, y, d * 0.4 + e)], warm, 0.6 * k * f, 2.2);
    return [p(w / 2, y + 0.1, d * 0.65), [0.42 * k * f, 0.13 * k * f, 0.02 * k], 2.2];
  }
  if (piece.kind === "pond") {
    const r = Math.min(w, d) / 2;
    for (let i = 0; i < 8; i++) {
      const a = i * 0.785,
        u = (clock * 0.8 + i * 0.125) % 1;
      let last;
      for (let j = 0; j <= 5; j++) {
        const v = j / 5,
          q = p(w / 2 + Math.sin(a) * r * 0.62 * v, 0.5 + v * (1 - v) * 1.7 - v * 0.25, d / 2 + Math.cos(a) * r * 0.62 * v);
        if (last) L.seg(last, q, [0.4, 0.9, 1], (0.3 + 0.7 * Math.max(0, 1 - Math.abs(v - u) * 3)) * k, 2);
        last = q;
      }
    }
    loop(w / 2, 0.235, d / 2, r * (0.3 + 0.5 * ((clock * 0.5) % 1)), 0, CY, (1 - ((clock * 0.5) % 1)) * 0.7 * k, 1.8, 20);
    return [p(w / 2, 0.5, d / 2), [0, 0.3 * k, 0.4 * k], 2];
  }
  return null;
}
