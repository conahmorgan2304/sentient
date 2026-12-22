/* The house view's furniture: what each piece looks like, in plain blocks, and what a room has in it until somebody arranges it.
 *
 * A piece is {kind, r, turn}: r is the floor it stands on in metres, turn counts eighths of a turn. Unturned, its back is to the
 * front of the house; each quarter takes its back round clockwise, seen from above. An odd eighth leaves r alone and swings the
 * piece about its middle, so a television can stand across a corner.
 */
const box = (x0, y0, z0, x1, y1, z1, shade = 1) => [x0, y0, z0, x1, y1, z1, shade];
const unit = (w, d) => [box(0, 0, 0, w, .86, d - .03, .9), box(0, .86, 0, w, .9, d, 1.5)];
const fronts = (w, d, rows, y0, y1) => rows.map((_, i) => {
  const step = (y1 - y0) / rows.length;
  return box(.03, y0 + i * step + .02, d, w - .03, y0 + (i + 1) * step - .02, d + .015, 1.3);
});
const cushions = (from, to, make) => {
  const n = Math.max(1, Math.round((to - from) / .7)), step = (to - from) / n;
  return Array.from({length:n}, (_, i) => make(from + i * step + .015, from + (i + 1) * step - .015));
};
const mattress = (w, d, y, high = .16) => [box(.03, y, .06, w - .03, y + high, d - .03, 1.5),
  ...cushions(.05, w - .05, (a, b) => box(a + .03, y + high, .12, b - .03, y + high + .09, .46, 2.1)).slice(0, 2),
  box(.02, y + high, Math.min(.62, d * .4), w - .02, y + high + .035, d - .02, 1.05)];

/* kind: its name, how big a new one is, and its blocks for a floor w across and d deep. */
export const FURNITURE = {
  sofa:["Sofa", 1.9, .9, (w, d) => [box(0, .1, 0, w, .4, d), box(0, .4, 0, w, .82, .22), box(0, .4, .22, .17, .6, d), box(w - .17, .4, .22, w, .6, d),
    ...cushions(.17, w - .17, (a, b) => box(a, .4, .22, b, .5, d - .02, 1.3))]],
  corner:["Corner sofa", 2.3, 2.1, (w, d) => {
    const deep = Math.min(.92, w * .55, d * .55);
    return [box(0, .1, 0, w, .4, deep), box(w - deep, .1, deep, w, .4, d), box(0, .4, 0, w, .82, .22), box(w - .22, .4, .22, w, .82, d),
      box(0, .4, .22, .17, .6, deep), box(w - deep, .4, d - .17, w - .22, .6, d), ...cushions(.17, w - .22, (a, b) => box(a, .4, .22, b, .5, deep - .02, 1.3)),
      ...cushions(deep, d - .17, (a, b) => box(w - deep + .02, .4, a, w - .22, .5, b, 1.3))];
  }],
  armchair:["Armchair", .85, .85, (w, d) => FURNITURE.sofa[3](w, d)],
  low:["Coffee table", 1, .55, (w, d) => [box(0, .34, 0, w, .39, d, 1.6), box(.05, 0, .05, .1, .34, d - .05), box(w - .1, 0, .05, w - .05, .34, d - .05)]],
  tv:["Television", 1.4, .4, (w, d) => [box(0, .06, 0, w, .42, d, .9), box(w * .4, .42, d * .3, w * .6, .5, d * .7, .7), box(w * .05, .5, d * .42, w * .95, 1.16, d * .42 + .05, .3)]],
  bookcase:["Bookcase", 1, .32, (w, d) => [box(0, 0, 0, w, 1.3, .03, .7), box(0, 0, 0, .04, 1.3, d), box(w - .04, 0, 0, w, 1.3, d),
    ...[.02, .42, .82, 1.27].map((y) => box(.04, y, .03, w - .04, y + .03, d, 1.3)), box(.08, .45, .05, w * .6, .7, d - .06, .6), box(w * .3, .05, .05, w - .1, .3, d - .06, .6)]],
  cabinet:["Cabinet", 1.2, .42, (w, d) => [box(0, .06, 0, w, .8, d), box(0, .8, 0, w, .84, d + .02, 1.5),
    ...cushions(.02, w - .02, (a, b) => box(a, .1, d, b, .76, d + .015, 1.3))]],
  table:["Table", 1.5, .85, (w, d) => [box(0, .7, 0, w, .75, d, 1.5), ...[[.05, .05], [w - .11, .05], [.05, d - .11], [w - .11, d - .11]].map(([x, z]) => box(x, 0, z, x + .06, .7, z + .06))]],
  chair:["Chair", .42, .44, (w, d) => [box(0, .4, 0, w, .46, d, 1.2), box(0, .46, 0, w, .9, .04, 1.1), box(w * .12, 0, d * .12, w * .88, .4, d * .16, .7), box(w * .12, 0, d * .84, w * .88, .4, d * .88, .7)]],
  worktop:["Worktop", 1.8, .6, unit],
  sink:["Sink", .8, .6, (w, d) => [...unit(w, d), box(w * .14, .9, d * .24, w * .86, .906, d * .84, .25), box(w * .47, .9, d * .1, w * .53, 1.12, d * .16, 2), box(w * .47, 1.08, d * .16, w * .53, 1.12, d * .42, 2)]],
  cooker:["Cooker", .6, .6, (w, d) => [box(0, 0, 0, w, .88, d - .02, .7), box(0, .88, 0, w, .91, d, .4), box(.06, .3, d - .02, w - .06, .7, d, .25),
    ...[[.27, .3], [.73, .3], [.27, .7], [.73, .7]].map(([x, z]) => box(w * x - .06, .91, d * z - .06, w * x + .06, .92, d * z + .06, 1.7))]],
  fridge:["Fridge freezer", .6, .65, (w, d) => [box(0, 0, 0, w, .52, d - .02, 1.5), box(0, .535, 0, w, 1.4, d - .02, 1.5), box(w * .82, .62, d - .02, w * .88, 1.05, d + .02, .5), box(w * .82, .25, d - .02, w * .88, .48, d + .02, .5)]],
  washer:["Washing machine", .6, .6, (w, d) => [box(0, 0, 0, w, .86, d - .02, 1.8), box(w * .2, .2, d - .02, w * .8, .62, d, .25)]],
  bed:["Bed", 1.5, 2.05, (w, d) => [box(0, .08, 0, w, .85, .06, .8), box(0, .08, .06, w, .3, d, .7), ...mattress(w, d, .3)]],
  // no taller than the cut walls: seen from above, a full-height one would lean over the floor beside it and look like it stood there
  bunk:["Bunk bed", .95, 1.95, (w, d) => [...[[0, 0], [w - .06, 0], [0, d - .06], [w - .06, d - .06]].map(([x, z]) => box(x, 0, z, x + .06, 1.08, z + .06, 1.2)),
    box(0, .1, .06, w, .17, d - .06, .8), ...mattress(w, d, .17, .1), box(0, .64, .06, w, .71, d - .06, .8), ...mattress(w, d, .71, .1),
    box(0, .98, .06, .035, 1.03, d - .06, 1.3), box(w - .035, .98, .06, w, 1.03, d * .68, 1.3), box(.06, .98, 0, w - .06, 1.03, .035, 1.3), box(.06, .98, d - .035, w - .06, 1.03, d, 1.3),
    box(w, 0, d * .7, w + .04, 1.03, d * .7 + .04, 1.3), box(w, 0, d * .7 + .36, w + .04, 1.03, d * .7 + .4, 1.3), ...[.2, .42, .64].map((y) => box(w, y, d * .7 + .04, w + .04, y + .04, d * .7 + .36, 1.3))]],
  bedside:["Bedside table", .45, .42, (w, d) => [box(0, 0, 0, w, .5, d), ...fronts(w, d, [1, 1], .04, .5)]],
  wardrobe:["Wardrobe", 1.2, .6, (w, d) => [box(0, 0, 0, w, 1.4, d, .8), ...cushions(.02, w - .02, (a, b) => box(a, .06, d, b, 1.36, d + .015, 1.15))]],
  drawers:["Chest of drawers", .9, .45, (w, d) => [box(0, 0, 0, w, .82, d), ...fronts(w, d, [1, 1, 1], .04, .8)]],
  desk:["Desk", 1.2, .6, (w, d) => [box(0, .7, 0, w, .74, d, 1.5), box(0, 0, .02, .04, .7, d - .02), box(w - .36, .1, .04, w, .7, d - .04)]],
  bath:["Bath", .7, 1.65, (w, d) => [box(0, 0, 0, w, .2, d, 1.6), box(0, .2, 0, .08, .55, d, 2), box(w - .08, .2, 0, w, .55, d, 2), box(.08, .2, 0, w - .08, .55, .1, 2), box(.08, .2, d - .08, w - .08, .55, d, 2)]],
  shower:["Shower", .85, .85, (w, d) => [box(0, 0, 0, w, .07, d, 1.9), box(0, .07, d - .03, .04, 1.6, d, 1.2), box(w - .04, .07, d - .03, w, 1.6, d, 1.2), box(0, 1.6, d - .03, w, 1.64, d, 1.2),
    box(w * .48, .5, 0, w * .52, 1.6, .03, 2), box(w * .38, 1.56, .03, w * .62, 1.6, .3, 2)]],
  basin:["Washbasin", .52, .42, (w, d) => [box(w * .36, 0, .04, w * .64, .62, d * .6, 1.8), box(0, .62, 0, w, .82, d, 2), box(w * .14, .82, d * .3, w * .86, .826, d * .88, .5)]],
  toilet:["Toilet", .4, .66, (w, d) => [box(0, .3, 0, w, .8, .17, 2), box(.04, 0, .1, w - .04, .4, d, 2), box(.02, .4, .19, w - .02, .44, d, 2.2)]],
  radiator:["Radiator", 1, .1, (w, d) => [box(0, .12, 0, w, .68, d, 1.8)]],
  rug:["Rug", 2, 1.4, (w, d) => [box(0, 0, 0, w, .012, d, 1.35), box(.1, .012, .1, w - .1, .016, d - .1, .95)]],
  plant:["Plant", .4, .4, (w, d) => [box(w * .25, 0, d * .25, w * .75, .3, d * .75, 1.4), box(w * .1, .42, d * .1, w * .9, .66, d * .9, .8), box(w * .22, .66, d * .22, w * .78, .9, d * .78, 1), box(w * .46, .3, d * .46, w * .54, .42, d * .54, .6)]],
};
export const isFurniture = (item) => Object.hasOwn(FURNITURE, item.kind);

/* A box turned k quarters inside a space w across and h deep (as it was before turning). */
const quarter = ([x0, z0, x1, z1], k, w, h) => k === 1 ? [h - z1, x0, h - z0, x1] : k === 2 ? [w - x1, h - z1, w - x0, h - z0] : k === 3 ? [z0, w - x1, z1, w - x0] : [x0, z0, x1, z1];

/* The blocks of a piece where it stands: [x0, y0, z0, x1, y1, z1, shade]. One turned an odd eighth has `about`, the point its
   blocks are swung round by an eighth. */
export function blocksOf({kind, r:[a, b, c, d], turn = 0}) {
  const k = (turn >> 1) % 4, w = k % 2 ? d - b : c - a, h = k % 2 ? c - a : d - b;
  return FURNITURE[kind][3](w, h).map(([x0, y0, z0, x1, y1, z1, shade]) => {
    const q = quarter([x0, z0, x1, z1], k, w, h), block = [a + q[0], y0, b + q[1], a + q[2], y1, b + q[3], shade];
    if (turn % 2) block.about = [(a + c) / 2, (b + d) / 2];
    return block;
  });
}
export const EIGHTH = Math.SQRT1_2;
export const swing = ([x, z], [cx, cz]) => [cx + (x - cx - z + cz) * EIGHTH, cz + (x - cx + z - cz) * EIGHTH];

/* An eighth of a turn more. The floor a piece stands on turns with it at every quarter. */
export function turned(item) {
  const turn = ((item.turn || 0) + 1) % 8, [a, b, c, d] = item.r;
  item.turn = turn;
  if (turn % 2) return;
  const x = (a + c) / 2, z = (b + d) / 2, w = (d - b) / 2, h = (c - a) / 2;
  item.r = [x - w, z - h, x + w, z + h].map((v) => +v.toFixed(3));
}

/* What a room of each kind has in it: [kind, x, z, across, deep, which wall its back is to]. */
const BACK = {N:0, E:2, S:4, W:6};
const ROOM = {
  kitchen(w, d) {
    const end = Math.max(1.5, w * .55), low = d - .4, cook = .7 + Math.max(0, (low - .7) * .35);
    return [["worktop", .1, .1, end - .9, .6, "N"], ["sink", end - .8, .1, .8, .6, "N"], ["fridge", w - .75, .1, .62, .65, "N"],
      ["worktop", .1, .7, .6, cook - .7, "W"], ["cooker", .1, cook, .6, .6, "W"], ["worktop", .1, cook + .6, .6, low - cook - .6, "W"]];
  },
  dining(w, d) {
    const long = Math.min(1.9, w * .5), deep = Math.min(1, d * .4), x = (w - long) / 2, z = (d - deep) / 2;
    return [["table", x, z, long, deep, "N"], ...[.25, .75].flatMap((at) => [["chair", x + long * at - .21, z - .32, .42, .44, "N"], ["chair", x + long * at - .21, z + deep - .12, .42, .44, "S"]])];
  },
  living(w, d) {
    const sofa = Math.min(2.2, d * .5), z = d * .55 - sofa / 2, tv = Math.min(1.5, d * .4);
    return [["rug", w * .5 - .75, d * .55 - .85, 1.3, 1.7, "W"], ["sofa", .1, z, .9, sofa, "W"], ["low", w * .5 - .4, d * .55 - .5, .5, 1, "W"], ["tv", w - .5, d * .55 - tv / 2, .4, tv, "E"],
      ["bookcase", w * .3, .06, Math.min(1.1, w * .3), .3, "N"], ["plant", w - .55, .1, .42, .42, "N"], ["low", .15, z - .55, .45, .45, "W"]];
  },
  bedroom(w, d) {
    const wide = Math.min(1.7, Math.max(d * .36, Math.min(1.5, d - 1.5))), z = d / 2 - wide / 2;
    return [["bed", w - 2.15, z, 2.05, wide, "E"], ["bedside", w - .52, z - .52, .42, .45, "E"], ["bedside", w - .52, z + wide + .07, .42, .45, "E"],
      ["wardrobe", .1, d - .7, Math.min(1.8, w * .55), .6, "S"], ...(d > 3 ? [["drawers", .06, .3, .45, 1.1, "W"]] : [])];
  },
  kids:(w, d) => [["bed", .1, .1, 1.9, .9, "W"], ["bed", w - 2, d - 1, 1.9, .9, "E"], ["desk", w - .65, .1, .55, 1, "E"], ["drawers", .08, d - .75, .45, .68, "W"]],
  bath:(w, d) => w * d < 2.6 ? [["toilet", (w - .4) / 2, .06, .4, .66, "N"], ...(d > 1.5 ? [["basin", .06, d * .5 - .2, .32, .42, "W"]] : [])] : [["bath", .1, .1, .7, Math.min(1.65, d - .3), "N"], ["basin", w - .48, .2, .42, .52, "E"], ["toilet", w - .72, d - .72, .66, .4, "E"]],
  study:(w, d) => [["desk", .1, .1, Math.max(.8, w * .6), .6, "N"], ["chair", .1 + w * .3 - .21, .62, .42, .44, "S"], ["bookcase", w - .36, d * .4, .3, d * .5, "E"]],
  plain:(w, d) => [["table", w * .3, d * .35, w * .3, d * .3, "N"]],
};

/* The usual furniture of a room nobody has arranged, turned to suit it (room.turn, in quarters). What doesn't fit is left out. */
export function usual(room) {
  if (room.own || !Object.hasOwn(ROOM, room.kind)) return [];
  const [a, b, c, d] = room.r, k = (room.turn || 0) % 4, w = k % 2 ? d - b : c - a, h = k % 2 ? c - a : d - b;
  return ROOM[room.kind](w, h).filter(([, x, z, across, deep]) => across > .09 && deep > .09 && x > -.01 && z > -.01 && x + across < w + .01 && z + deep < h + .01)
    .map(([kind, x, z, across, deep, back], i) => {
      const q = quarter([x, z, x + across, z + deep], k, w, h);
      return {id:`${room.id}-${i}`, kind, f:room.f, r:[a + q[0], b + q[1], a + q[2], b + q[3]].map((v) => +v.toFixed(3)), turn:(BACK[back] + k * 2) % 8};
    });
}
