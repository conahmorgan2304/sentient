/* Roofs drawn from the layout itself. Without any, the shut house keeps its one pitched roof over the top floor.
   A layout may instead list its own: each a rectangle (its outline seen from above, eaves included) standing on one
   floor, either pitched both ways from a ridge ("gable") or flat. Where two overlap the higher one shows, so a wing
   that crosses the main roof, a dormer or a raised box each come out as they are built. Walls stop under them. */
export const ROOF_KINDS = ["gable", "flat"],
  ROOF_INSET = 0.23, // a roof's own walls (under its eaves, and closing its two ends) stand this far inside its outline
  ROOF_REACH = 1, // maximum overhang for fitting the infill to a matched house wall
  ROOF_STEP = 0.25; // walls and edges under a slope are cut into runs no longer than this

/* every roof with its heights worked out in metres above the ground floor: storey is the height from one floor to the next, wall a room's own height */
export function roofsOf(home, storey, wall, ridge) {
  const parts = (home?.roofs || []).filter((p) => Array.isArray(p?.r) && p.r.length === 4).map((p) => {
    const [a, b, c, d] = p.r,
      f = p.f || 0,
      flat = p.kind === "flat",
      alongX = p.ridge !== "z",
      lo = alongX ? b : a,
      hi = alongX ? d : c,
      mid = (lo + hi) / 2,
      half = (hi - lo) / 2,
      eave = f * storey + (Number.isFinite(p.eave) ? p.eave : wall),
      rise = flat ? 0 : Number.isFinite(p.rise) ? p.rise : ridge,
      inset = Math.min(ROOF_INSET, (c - a) / 4, (d - b) / 4),
      part = { id: p.id, f, flat, alongX, a, b, c, d, lo, hi, mid, half, inset, eave, rise, top: eave + rise,
        ends: (alongX ? [a,c] : [b,d]).map((v,i)=>v+(i?-inset:inset)), sides:[lo+inset,hi-inset] };
    part.at = (x, z) => (x < a - 1e-6 || x > c + 1e-6 || z < b - 1e-6 || z > d + 1e-6 ? -Infinity : flat ? eave : eave + rise * (1 - Math.abs((alongX ? z : x) - mid) / half));
    return part;
  });
  /* how high the roof is over a spot, whichever part is highest there: -Infinity where none covers it */
  const top = (x, z, but, minFloor = 0) => {
    let y = -Infinity;
    for (const p of parts) if (p !== but && p.f >= minFloor) y = Math.max(y, p.at(x, z));
    return y;
  };
  return { parts, top, highest: parts.reduce((y, p) => Math.max(y, p.top), -Infinity) };
}

/* Match the infill to existing wall planes under an overhang. Clamp to the roof
   itself and fall back to adaptive inset if opposed walls cannot fit. */
export function fitRoofs(roofs, wallsOf) {
  for (const p of roofs.parts) {
    if (p.flat) continue;
    const walls = wallsOf(p.f), along = p.alongX ? [p.a,p.c] : [p.b,p.d];
    const fit = (alongX, edge, way, from, to, other) => {
      const near = walls.filter(w => w.alongX === alongX && w.way === way
        && (edge-w.at)*way >= -0.05 && (edge-w.at)*way < ROOF_REACH
        && Math.min(w.to,to)-Math.max(w.from,from)>0.3).map(w=>w.at*way);
      const wanted = near.length ? (Math.max(...near)+0.05)*way : edge-way*p.inset;
      return Math.max(Math.min(edge,other)+0.001,Math.min(Math.max(edge,other)-0.001,wanted));
    };
    const pair = (alongX, lo, hi, from, to) => {
      const a=fit(alongX,lo,-1,from,to,hi), b=fit(alongX,hi,1,from,to,lo);
      return a < b-0.002 ? [a,b] : [lo+p.inset,hi-p.inset];
    };
    p.ends=pair(!p.alongX,...along,p.lo,p.hi);
    p.sides=pair(p.alongX,p.lo,p.hi,...along);
  }
  return roofs;
}

/* a run from a to b along x (or along z), cut wherever a roof starts, ends or turns over its ridge, and into short pieces between */
export function roofRuns(roofs, a, b, alongX) {
  const marks = [a, b];
  for (const p of roofs.parts)
    for (const v of alongX ? [p.a, p.c, ...(p.alongX || p.flat ? [] : [p.mid])] : [p.b, p.d, ...(p.alongX && !p.flat ? [p.mid] : [])])
      if (v > a + 1e-4 && v < b - 1e-4) marks.push(v);
  marks.sort((u, v) => u - v);
  const runs = [];
  for (let i = 0; i < marks.length - 1; i++) {
    const from = marks[i],
      long = marks[i + 1] - from,
      n = Math.max(1, Math.ceil(long / ROOF_STEP));
    if (long < 1e-4) continue;
    for (let j = 0; j < n; j++) runs.push([from + (long * j) / n, from + (long * (j + 1)) / n]);
  }
  return runs;
}

/* the stretches of a straight edge from p to q ([x, y, z], y above the ground floor) that no other part of the roof rises over */
export function roofShown(roofs, p, q) {
  const long = Math.hypot(q[0] - p[0], q[1] - p[1], q[2] - p[2]),
    n = Math.max(1, Math.ceil(long / ROOF_STEP)),
    at = (u) => [0, 1, 2].map((k) => p[k] + (q[k] - p[k]) * u),
    shown = [];
  let from = null;
  for (let i = 0; i < n; i++) {
    const m = at((i + 0.5) / n),
      seen = m[1] >= roofs.top(m[0], m[2]) - 0.06;
    if (seen && from === null) from = i / n;
    if (!seen && from !== null) (shown.push([at(from), at(i / n)]), (from = null));
  }
  if (from !== null) shown.push([at(from), at(1)]);
  return shown;
}

/* whether a spot on a wall (running along x or z, at where, and u along it) is part of the plain wall closing a pitched roof's end.
   The wall may be on the roof's own floor or, unless own is set, on the one underneath that the gable carries straight on from. */
export function onGable(roofs, alongX, where, u, f, own = false) {
  return roofs.parts.some((p) => !p.flat && p.alongX !== alongX && (p.f === f || (!own && p.f === f + 1))
    && u > p.sides[0] + (own ? 0.15 : -0.05) && u < p.sides[1] - (own ? 0.15 : -0.05)
    && p.ends.some(end => Math.abs(end - where) < 0.3));
}

/* the pane of a roof window, lying just over the slope, for a window w wide at u on a wall (running along x or z, at where) whose
   top would come through a pitched roof; null for one that fits under the roof over it, as in a dormer. up is its floor's height. */
export function rooflight(roofs, alongX, where, u, w, up, head, long = 1.1, floor = 0) {
  const spot = alongX ? [u, where] : [where, u],
    top = roofs.top(...spot, null, floor),
    part = roofs.parts.find((p) => p.f >= floor && !p.flat && p.alongX === alongX && p.at(...spot) > top - 1e-6);
  if (!part || top - up >= head) return null;
  const way = where < part.mid ? 1 : -1,
    l = Math.hypot(part.half, part.rise),
    [flat, steep] = [part.half / l, part.rise / l],
    reach = Math.min(long, Math.abs(part.mid - where) / flat - 0.15),
    lift = 0.05;
  if (reach < 0.3) return null;
  const at = (along, far) => {
    const across = where + way * (far * flat - lift * steep), high = top - up + far * steep + lift * flat;
    return alongX ? [along, high, across] : [across, high, along];
  };
  return { p: [at(u - w / 2, 0), at(u + w / 2, 0), at(u + w / 2, reach), at(u - w / 2, reach)], n: alongX ? [0, flat, -way * steep] : [-way * steep, flat, 0] };
}

/* where lights can be strung along a layout's own roofs: their eaves and the edges up to each ridge, as far as each can be seen */
export function roofEaves(roofs) {
  const runs = [];
  for (const part of roofs.parts) {
    const { a, b, c, d, alongX, lo, hi, mid, eave, top } = part,
      P = (along, across, high) => (alongX ? [along, high, across] : [across, high, along]),
      [s0, s1] = alongX ? [a, c] : [b, d],
      lines = part.flat
        ? [[[a, eave, b], [c, eave, b]], [[c, eave, b], [c, eave, d]], [[c, eave, d], [a, eave, d]], [[a, eave, d], [a, eave, b]]]
        : [lo, hi].flatMap((side) => [[P(s0, side, eave), P(s1, side, eave)], ...[s0, s1].map((end) => [P(end, side, eave), P(end, mid, top)])]);
    for (const [p, q] of lines) runs.push(...roofShown(roofs, p, q));
  }
  return runs;
}

/* what one roof is made of, in metres above its own floor (up is that floor's height): flat faces, each with the way it faces and
   what it is (2 the roof, 0 a wall), and the edges to outline. wallAt(alongX, where, u) says whether one of that floor's own
   outside walls already stands on that stretch of the outline. */
export function roofFaces(roofs, part, up, wall, storey, wallAt = () => false) {
  const faces = [],
    edges = [],
    { a, b, c, d, alongX, lo, hi, mid, half, flat } = part,
    y = part.eave - up,
    h = part.top - up,
    /* a point so far along the ridge, so far across it and so high */
    P = (along, across, high) => (alongX ? [along, high, across] : [across, high, along]),
    N = (along, across, high) => (alongX ? [along, high, across] : [across, high, along]),
    [s0, s1] = alongX ? [a, c] : [b, d],
    edge = (p, q, al = 0.9, w = 2.4) => {
      for (const [u, v] of roofShown(roofs, [p[0], p[1] + up, p[2]], [q[0], q[1] + up, q[2]])) edges.push([[u[0], u[1] - up, u[2]], [v[0], v[1] - up, v[2]], al, w]);
    };
  if (flat) {
    faces.push({ p: [[a, y, b], [c, y, b], [c, y, d], [a, y, d]], n: [0, 1, 0], k: 2 });
    /* its sides: down to the roof it rises out of, or to the top of the wall it sits on */
    for (const [x, where, out] of [[true, b, -1], [true, d, 1], [false, a, -1], [false, c, 1]]) {
      const [from, to] = x ? [a, c] : [b, d],
        spot = (u, e = 0) => (x ? [u, where + out * e] : [where + out * e, u]),
        low = (u, mine) => {
          const under = roofs.top(...spot(u, 0.03), part) - up,
            sill = Math.min(y, wall);
          return Math.min(y, mine ? Math.max(sill, under) : Number.isFinite(under) ? under : sill);
        };
      for (const [u, v] of roofRuns(roofs, from, to, x)) {
        const mine = wallAt(x, where, (u + v) / 2),
          l0 = low(u + 1e-4, mine),
          l1 = low(v - 1e-4, mine),
          at = (w, high) => (x ? [w, high, where] : [where, high, w]);
        if (y - l0 > 0.01 || y - l1 > 0.01) faces.push({ p: [at(u, l0), at(v, l1), at(v, y), at(u, y)], n: x ? [0, 0, out] : [out, 0, 0], k: 0 });
      }
    }
    for (const [p, q] of [[[a, y, b], [c, y, b]], [[c, y, b], [c, y, d]], [[c, y, d], [a, y, d]], [[a, y, d], [a, y, b]]]) edge(p, q);
    return { faces, edges };
  }
  const l = Math.hypot(part.rise, half),
    tilt = [half / l, part.rise / l],
    high = (across) => y + part.rise * (1 - Math.abs(across - mid) / half),
    /* where the walls under it start: on the walls below when it sits on its floor's own, else at the floor (or the ceiling underneath) */
    foot = y >= wall ? wall : part.f > 0 ? wall - storey : 0;
  for (const [eaves, way] of [[lo, -1], [hi, 1]]) {
    faces.push({ p: [P(s0, eaves, y), P(s1, eaves, y), P(s1, mid, h), P(s0, mid, h)], n: N(0, way * tilt[1], tilt[0]), k: 2, side: alongX ? (way < 0 ? "N" : "S") : null });
    const inside = part.sides[way < 0 ? 0 : 1];
    for (const [u,v] of roofRuns(roofs,...part.ends,alongX)) {
      const base = wallAt(alongX,inside,(u+v)/2) ? Math.max(foot,wall) : foot;
      if (high(inside) - base > .01) faces.push({p:[P(u,inside,base),P(v,inside,base),P(v,inside,high(inside)),P(u,inside,high(inside))],n:N(0,way,0),k:0});
    }
    edge(P(s0, eaves, y), P(s1, eaves, y));
    for (const end of [s0, s1]) edge(P(end, eaves, y), P(end, mid, h), 0.95, 2.6);
  }
  for (const [end, way] of [[part.ends[0], -1], [part.ends[1], 1]]) {
    const [u, v] = part.sides;
    const spans = roofRuns(roofs,u,v,!alongX), held = (a,b)=>wallAt(!alongX,end,(a+b)/2);
    if (!spans.some(([a,b])=>held(a,b))) {
      if (Math.abs(high(u)-high(v))<0.001 && u<mid && mid<v) {
        if (high(u)-foot>0.01) faces.push({p:[P(end,u,foot),P(end,v,foot),P(end,v,high(v)),P(end,u,high(u))],n:N(way,0,0),k:0});
        faces.push({p:[P(end,u,high(u)),P(end,v,high(v)),P(end,mid,h-.12)],n:N(way,0,0),k:0});
        continue;
      }
      const split = Math.max(u,Math.min(v,mid));
      for (const [a,b] of [[u,split],[split,v]]) if (b-a>0.001) {
        const topA=Math.max(foot,high(a)),topB=Math.max(foot,high(b));
        if(topA-foot>0.01||topB-foot>0.01) faces.push({p:[P(end,a,foot),P(end,b,foot),P(end,b,topB),P(end,a,topA)],n:N(way,0,0),k:0});
      }
    } else {
      // The existing wall has its own doors/windows and is already clipped under the slope.
      // Do not place a second opaque wall in front of those openings.
      for (const [a,b] of spans) {
        const base = held(a,b) ? Math.max(foot,wall) : foot;
        const topA = Math.max(base,high(a)-.03),topB = Math.max(base,high(b)-.03);
        if (topA-base>.01||topB-base>.01) faces.push({p:[P(end,a,base),P(end,b,base),P(end,b,topB),P(end,a,topA)],n:N(way,0,0),k:0});
      }
    }
  }
  edge(P(s0, mid, h), P(s1, mid, h), 1, 2.8);
  return { faces, edges };
}

/* the plate an upper floor stands on, where it follows its rooms (each with a little edge round it) rather than the box round them
   all: the empty parts of that box, and the outline and corners of what is left */
export function plateShape([a, b, c, d], rooms, edge) {
  const wide = rooms.map(([p, q, r, s]) => [p - edge, q - edge, r + edge, s + edge]),
    cuts = (lo, hi, k) => [...new Set([lo, hi, ...wide.flatMap((r) => [r[k], r[k + 2]])].map((v) => Math.round(Math.min(hi, Math.max(lo, v)) * 1e4) / 1e4))].sort((u, v) => u - v),
    xs = cuts(a, c, 0),
    zs = cuts(b, d, 1),
    full = (i, j) => {
      if (i < 0 || j < 0 || i > xs.length - 2 || j > zs.length - 2) return false;
      const x = (xs[i] + xs[i + 1]) / 2, z = (zs[j] + zs[j + 1]) / 2;
      return wide.some((r) => x > r[0] && x < r[2] && z > r[1] && z < r[3]);
    },
    empty = [],
    edges = [],
    corners = [];
  for (let j = 0; j < zs.length - 1; j++)
    for (let i = 0; i < xs.length - 1; i++) {
      if (full(i, j)) continue;
      const from = i;
      while (i < xs.length - 2 && !full(i + 1, j)) i++;
      empty.push([xs[from], zs[j], xs[i + 1], zs[j + 1]]);
    }
  const trace = (us, vs, side, put) => {
    for (let v = 0; v < vs.length; v++)
      for (let u = 0, from = null, was = 0; u < us.length; u++) {
        const now = u < us.length - 1 ? side(u, v) : 0;
        if (now !== was) {
          if (was) edges.push([put(us[from], vs[v]), put(us[u], vs[v])]);
          from = u;
          was = now;
        }
      }
  };
  trace(xs, zs, (i, j) => full(i, j) - full(i, j - 1), (x, z) => [x, z]);
  trace(zs, xs, (j, i) => full(i, j) - full(i - 1, j), (z, x) => [x, z]);
  for (const [p, q] of edges) for (const at of [p, q]) if (!corners.some((one) => one[0] === at[0] && one[1] === at[1])) corners.push(at);
  return { empty, edges, corners };
}

/* Only roofs that can actually cut this floor's ceiling need tessellation.
   Limit the grid even for a maximal layout so a very large room cannot create
   hundreds of thousands of quads on every tablet. Normal rooms keep the
   original 0.4 m precision. */
export function roofCeilingTiles(roofs, [a, b, c, d], floor, up, wall) {
  const cuts = roofs.parts.some((p) => p.f >= floor && p.eave < up + wall && p.a < c && p.c > a && p.b < d && p.d > b);
  if (!cuts) return [[a, b, c, d]];
  const split = (from, to, n = Math.min(64, Math.max(1, Math.ceil((to - from) / 0.4)))) =>
    Array.from({length: n + 1}, (_, i) => from + (to - from) * i / n);
  const xs = split(a, c), zs = split(b, d), tiles = [];
  for (let i = 0; i < xs.length - 1; i++) for (let j = 0; j < zs.length - 1; j++) {
    const x = xs[i], z = zs[j], x1 = xs[i + 1], z1 = zs[j + 1];
    const highs = [[x,z],[x1,z],[x1,z1],[x,z1]].map(([u,v]) => roofs.top(u,v,null,floor) - up).filter(Number.isFinite);
    if (!highs.length || Math.min(...highs) - .03 >= wall - .04) tiles.push([x,z,x1,z1]);
  }
  return tiles;
}
