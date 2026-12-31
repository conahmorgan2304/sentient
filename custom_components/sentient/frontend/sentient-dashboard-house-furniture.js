/* The house view's furniture: what each piece looks like, in plain blocks, and what a room has in it until somebody arranges it.
 *
 * A piece is {kind, r, turn}: r is the floor it stands on in metres, turn counts eighths of a turn. Unturned, its back is to the
 * front of the house; each quarter takes its back round clockwise, seen from above. An odd eighth leaves r alone and swings the
 * piece about its middle, so a television can stand across a corner.
 */
import {decor} from "./sentient-dashboard-house-decor.js";
import {machines} from "./sentient-dashboard-house-machines.js";

/* What a block is made of: a colour, before the room's own light falls on it. 0 is the plain grey of the house itself. */
export const STUFF = [[.30, .34, .36], [.40, .29, .19], [.22, .16, .11], [.17, .27, .33], [.62, .62, .59], [.20, .31, .46], [.66, .70, .72], [.42, .47, .50],
  [.035, .05, .06], [.13, .34, .15], [.46, .22, .13], [.05, .36, .46], [.10, .28, .36], [.36, .38, .39], [.50, .20, .22], [.52, .40, .16]];
const [, OAK, DARK, CLOTH, LINEN, QUILT, WHITE, STEEL, GLASS, LEAF, CLAY, BRIGHT, WATER, STONE, RED, GOLD] = STUFF.keys();

/* A block: [x0, y0, z0, x1, y1, z1, shade, stuff]. `bit` is a small detail: no glowing edge of its own, and no shadow worth
   working out. `round` 1 stands up like a tin, `round` 2 faces forwards like a dial; `top` is how wide a tin is at its top. */
const box = (x0, y0, z0, x1, y1, z1, shade = 1, stuff = 0) => [x0, y0, z0, x1, y1, z1, shade, stuff];
const body = (block) => Object.assign(block, {paintBody:1});
const bit = (...block) => Object.assign(box(...block), {bit:1});
const tin = (x, z, r, y0, y1, shade = 1, stuff = 0, top = 1) => Object.assign(box(x - r, y0, z - r, x + r, y1, z + r, shade, stuff), {round:1, top, bit:1});
const dial = (x, y, r, z0, z1, shade = 1, stuff = 0) => Object.assign(box(x - r, y - r, z0, x + r, y + r, z1, shade, stuff), {round:2, bit:1});
const split = (from, to, each, make) => {   // as many equal parts as fit
  const n = Math.max(1, Math.min(8, Math.round((to - from) / each))), step = (to - from) / n;
  return Array.from({length:n}, (_, i) => make(from + i * step + .012, from + (i + 1) * step - .012, i, n)).flatMap((made) => Array.isArray(made[0]) ? made : [made]);
};
const legs = (w, d, y, thick, shade = 1, stuff = OAK, in_ = .03) => [[in_, in_], [w - in_ - thick, in_], [in_, d - in_ - thick], [w - in_ - thick, d - in_ - thick]]
  .map(([x, z]) => bit(x, 0, z, x + thick, y, z + thick, shade, stuff));
/* a cupboard door or a drawer front on the front face z, with a handle: at its side for a door, along its top for a drawer */
const door = (a, b, y0, y1, z, shade, stuff, side = 1) => [bit(a, y0, z, b, y1, z + .018, shade, stuff),
  bit(side ? b - .05 : a + .035, (y0 + y1) / 2 - .07, z + .018, side ? b - .035 : a + .05, (y0 + y1) / 2 + .07, z + .04, 1.5, STEEL)];
const doors = (w, y0, y1, z, shade, stuff, each = .5) => split(.02, w - .02, each, (a, b, i, n) => door(a, b, y0, y1, z, shade, stuff, n === 1 || i % 2 === 0 ? 1 : 0));
const drawer = (a, b, y0, y1, z, shade, stuff) => [bit(a, y0, z, b, y1, z + .018, shade, stuff),
  bit((a + b) / 2 - Math.min(.09, (b - a) / 4), (y0 + y1) / 2 - .008, z + .018, (a + b) / 2 + Math.min(.09, (b - a) / 4), (y0 + y1) / 2 + .012, z + .042, 1.5, STEEL)];
const chest = (w, y0, y1, z, rows, shade, stuff) => Array.from({length:rows}, (_, i) => drawer(.025, w - .025, y0 + (y1 - y0) * i / rows + .01, y0 + (y1 - y0) * (i + 1) / rows - .01, z, shade, stuff)).flat();
/* a kitchen base unit: set-back plinth, cupboard, and a stone top with an upstand at the wall */
const unit = (w, d) => [box(0, .1, 0, w, .86, d - .04, .8, WHITE), bit(.02, 0, .04, w - .02, .1, d - .09, .5, GLASS), box(0, .86, 0, w, .9, d, .85, STONE), bit(0, .9, 0, w, .96, .025, .95, STONE)];
/* what a bed has on it: a mattress, a quilt turned down below the pillows, and the pillows */
const bedding = (w, d, y, high = .16, quilt = QUILT, across = w > 1.2 ? 2 : 1) => {
  const fold = Math.min(.6, d * .36);
  return [box(.03, y, .06, w - .03, y + high, d - .03, 1, LINEN), bit(.015, y + .03, fold + .12, w - .015, y + high + .045, d - .015, 1, quilt),
    bit(.015, y + high - .02, fold, w - .015, y + high + .06, fold + .16, 1.05, LINEN),
    ...split(.06, w - .06, (w - .12) / across, (a, b) => [bit(a + .02, y + high, .1, b - .02, y + high + .07, .1 + fold * .62, 1.1, LINEN), bit(a + .06, y + high + .07, .14, b - .06, y + high + .095, .06 + fold * .62, 1.15, LINEN)])];
};
/* the seat, back and cushions of a sofa along the back wall, from a to b */
const seats = (a, b, d, y = .4) => split(a, b, .72, (x0, x1) => [box(x0, y, .24, x1, y + .1, d - .015, 1.15, CLOTH), bit(x0 + .01, y + .1, .2, x1 - .01, y + .4, .34, 1.3, CLOTH)]);
const arm = (x0, x1, z0, z1) => [box(x0, .08, z0, x1, .54, z1, .85, CLOTH), dial((x0 + x1) / 2, .54, (x1 - x0) / 2 + .012, z0, z1 + .012, 1, CLOTH)];
const scatter = (x, y, z, stuff, size = .34) => [bit(x - size / 2, y, z, x + size / 2, y + size * .85, z + .1, 1, stuff), bit(x - size / 2 + .04, y + .03, z + .1, x + size / 2 - .04, y + size * .85 - .03, z + .125, 1.15, stuff)];
const lamp = (x, z, y, s = 1) => [tin(x, z, .055 * s, y, y + .02, 1.2, STEEL), tin(x, z, .013, y + .02, y + .2 * s, 1.2, STEEL), tin(x, z, .1 * s, y + .17 * s, y + .34 * s, 1.35, LINEN, .68)];
const SPINES = [RED, QUILT, LINEN, GOLD, BRIGHT, DARK, LEAF, CLAY];
const books = (from, to, y, high, d) => {   // a row of books: not all as thick or as tall, and one gap
  const row = [];
  for (let x = from, i = Math.round(y * 10); x < to - .05 && row.length < 16; i++) {
    const thick = .035 + .012 * (i * 7 % 4), tall = high * (.7 + .07 * (i * 5 % 4));
    if (i % 7 !== 3) row.push(bit(x, y, .05, Math.min(to, x + thick - .004), y + tall, d - .05 - .01 * (i % 3), 1, SPINES[i * 3 % SPINES.length]));
    x += thick;
  }
  return row;
};

/* kind: its name, how big a new one is, and its blocks for a floor w across and d deep. */
export const FURNITURE = {
  sofa:["Sofa", 1.9, .9, (w, d) => {
    const side = Math.min(.2, w * .16);
    return [box(side, .1, .02, w - side, .4, d - .03, .75, CLOTH), box(0, .1, 0, w, .8, .22, .9, CLOTH), ...arm(0, side, .02, d - .01), ...arm(w - side, w, .02, d - .01), ...legs(w, d, .1, .05, .9, DARK),
      ...seats(side, w - side, d), ...(w > 1.3 ? [...scatter(side + .24, .5, .34, BRIGHT), ...scatter(w - side - .24, .5, .34, GOLD)] : [])];
  }],
  corner:["Corner sofa", 2.3, 2.1, (w, d) => {
    const deep = Math.min(.92, w * .55, d * .55), side = .17;
    return [box(side, .1, .02, w, .4, deep - .02, .75, CLOTH), box(w - deep + .02, .1, deep - .02, w, .4, d - side, .75, CLOTH), box(0, .1, 0, w, .8, .22, .9, CLOTH), box(w - .22, .1, .22, w, .8, d, .9, CLOTH),
      ...arm(0, side, .02, deep), box(w - deep, .08, d - side, w - .22, .6, d, .9, CLOTH), ...seats(side, w - deep, deep), ...legs(w, deep, .1, .05, .9, DARK),
      box(w - deep + .012, .4, .24, w - .24, .5, deep - .012, 1.15, CLOTH), bit(w - deep + .012, .5, .2, w - .36, .8, .34, 1.3, CLOTH),
      ...split(deep, d - side, .72, (a, b) => [box(w - deep + .015, .4, a, w - .24, .5, b, 1.15, CLOTH), bit(w - .34, .5, a + .01, w - .2, .8, b - .01, 1.3, CLOTH)]),
      ...scatter(side + .26, .5, .34, BRIGHT), ...scatter(w - .62, .5, .34, GOLD)];
  }],
  armchair:["Armchair", .85, .85, (w, d) => FURNITURE.sofa[3](w, d)],
  low:["Coffee table", 1, .55, (w, d) => [box(0, .34, 0, w, .39, d, 1.1, OAK), bit(.06, .12, .06, w - .06, .145, d - .06, .8, OAK), ...legs(w, d, .34, .05, .8, DARK),
    ...(w > .6 && d > .35 ? [bit(w * .16, .39, d * .22, w * .16 + .24, .41, d * .22 + .17, 1, RED), bit(w * .16 + .015, .41, d * .22 + .01, w * .16 + .22, .428, d * .22 + .16, 1, LINEN), tin(w * .72, d * .6, .042, .39, .48, 1.1, WHITE), tin(w * .72, d * .6, .034, .48, .482, 1, DARK)] : [])]],
  tv:["Television", 1.4, .4, (w, d) => [box(0, .08, 0, w, .4, d, .85, DARK), box(-.01, .4, -.005, w + .01, .43, d + .01, 1, OAK), bit(.05, 0, .04, w - .05, .08, d - .05, .5, GLASS),
    ...doors(w, .11, .38, d, 1.1, DARK, .55), bit(w * .34, .43, d * .3, w * .66, .445, d * .75, 1, STEEL), bit(w * .47, .445, d * .42, w * .53, .56, d * .5, 1, STEEL),
    box(w * .03, .54, d * .42, w * .97, 1.16, d * .42 + .045, 1, GLASS), bit(w * .03 + .02, .565, d * .42 + .045, w * .97 - .02, 1.14, d * .42 + .05, 1.1, WATER), bit(w * .28, .43, d * .8, w * .72, .48, d * .95, 1.4, GLASS)]],
  bookcase:["Bookcase", 1, .32, (w, d) => [box(0, 0, 0, w, 1.3, .025, .8, DARK), box(0, 0, 0, .035, 1.3, d, 1, OAK), box(w - .035, 0, 0, w, 1.3, d, 1, OAK), box(0, 1.27, 0, w, 1.3, d, 1.15, OAK),
    ...[.05, .46, .87].flatMap((y, i) => [bit(.035, y, .025, w - .035, y + .025, d - .005, 1.05, OAK), ...books(.06, w * [.94, .7, .86][i], y + .025, .34, d)]), bit(w * .76, .485, d * .3, w * .9, .66, d * .75, 1, CLAY),
    ...books(.08, w * .4, 1.3, .2, d), tin(w * .8, d * .5, .055, 1.3, 1.38, 1, CLAY, 1.25), tin(w * .8, d * .5, .1, 1.38, 1.52, 1, LEAF, .4)]],
  cabinet:["Cabinet", 1.2, .42, (w, d) => [box(0, .08, 0, w, .8, d, .8, OAK), box(-.005, .8, 0, w + .005, .84, d + .02, 1.15, OAK), bit(.03, 0, .03, w - .03, .08, d - .04, .6, DARK), ...doors(w, .11, .77, d, 1.05, OAK)]],
  table:["Table", 1.5, .85, (w, d) => [box(0, .71, 0, w, .75, d, 1.1, OAK), bit(.05, .62, .05, w - .05, .71, d - .05, .75, OAK), ...legs(w, d, .71, .07, .85, OAK),
    bit(Math.max(.04, w / 2 - .5), .75, d / 2 - Math.min(.16, d * .2), Math.min(w - .04, w / 2 + .5), .756, d / 2 + Math.min(.16, d * .2), 1, BRIGHT),
    tin(w / 2, d / 2, Math.min(.13, w * .2, d * .2), .756, .83, 1, WHITE, 1.35), ...[[-.04, .02, RED], [.045, .03, GOLD], [0, -.045, LEAF]].map(([x, z, stuff]) => tin(w / 2 + x, d / 2 + z, .042, .8, .87, 1.2, stuff, .7))]],
  chair:["Chair", .42, .44, (w, d) => [box(0, .42, .02, w, .455, d, 1, OAK), bit(.025, .455, .05, w - .025, .49, d - .02, 1.1, CLOTH), ...legs(w, d, .42, .04, .85, OAK, .01), bit(.01, .42, 0, .05, .94, .04, .95, OAK), bit(w - .05, .42, 0, w - .01, .94, .04, .95, OAK),
    bit(0, .84, .005, w, .95, .035, 1.15, OAK), bit(.05, .68, .01, w - .05, .74, .03, 1.05, OAK), bit(.05, .55, .01, w - .05, .6, .03, 1.05, OAK)]],
  worktop:["Worktop", 1.8, .6, (w, d) => [...unit(w, d), ...doors(w, .12, .84, d - .04, 1, WHITE)]],
  sink:["Sink", .8, .6, (w, d) => [...unit(w, d), ...doors(w, .12, .84, d - .04, 1, WHITE), bit(w * .08, .9, d * .2, w * .92, .908, d * .9, 1.25, STEEL), bit(w * .13, .908, d * .27, w * .58, .911, d * .84, .4, STEEL),
    ...[0, 1, 2, 3].map((i) => bit(w * (.65 + i * .06), .908, d * .3, w * (.65 + i * .06) + .012, .914, d * .82, .7, STEEL)), tin(w * .355, d * .55, .025, .911, .914, 1.5, STEEL),
    tin(w * .36, d * .14, .022, .9, 1.14, 1.5, STEEL), bit(w * .36 - .014, 1.12, d * .14, w * .36 + .014, 1.148, d * .48, 1.5, STEEL), bit(w * .36 - .014, 1.06, d * .48 - .028, w * .36 + .014, 1.12, d * .48, 1.5, STEEL), bit(w * .36 + .03, .96, d * .12, w * .36 + .09, .98, d * .16, 1.4, STEEL)]],
  cooker:["Cooker", .6, .6, (w, d) => [body(box(0, .05, 0, w, .88, d - .03, 1.1, STEEL)), bit(.03, 0, .03, w - .03, .05, d - .08, .5, GLASS), box(0, .88, 0, w, .905, d, 1.2, GLASS), bit(.05, .2, d - .03, w - .05, .68, d - .01, 1.2, GLASS), bit(.09, .27, d - .01, w - .09, .58, d - .006, .8, CLAY),
    bit(.07, .69, d - .01, w - .07, .71, d + .025, 1.6, STEEL), ...[.16, .32, .5, .68, .84].map((x) => dial(w * x, .79, .026, d - .03, d + .012, .9, GLASS)),
    ...[[.27, .3, .085], [.73, .3, .11], [.27, .72, .11], [.73, .72, .085]].flatMap(([x, z, r]) => [tin(w * x, d * z, r * Math.min(1, w / .6), .905, .912, 1.2, STEEL), tin(w * x, d * z, r * .78 * Math.min(1, w / .6), .912, .914, 1.6, GLASS)])]],
  fridge:["Fridge freezer", .6, .65, (w, d) => [body(box(0, .03, 0, w, 1.4, d - .06, .8, STEEL)), box(.005, .05, d - .06, w - .005, .54, d - .01, 1.15, WHITE), box(.005, .56, d - .06, w - .005, 1.395, d - .01, 1.15, WHITE), bit(.03, 0, .04, w - .03, .03, d - .09, .5, GLASS),
    bit(w * .84, .64, d - .01, w * .89, 1.02, d + .03, 1.3, STEEL), bit(w * .84, .27, d - .01, w * .89, .5, d + .03, 1.3, STEEL), bit(w * .3, .98, d - .01, w * .56, 1.2, d - .003, 1.1, GLASS), bit(w * .34, 1.13, d - .003, w * .52, 1.17, d, 1.2, BRIGHT),
    bit(.02, 1.4, .02, w - .02, 1.412, d - .1, 1.1, WHITE)]],
  washer:["Washing machine", .6, .6, (w, d) => [box(0, .02, 0, w, .86, d - .03, 1, WHITE), bit(.01, .72, d - .03, w - .01, .85, d - .018, .95, STEEL), bit(w * .06, .745, d - .018, w * .34, .83, d - .008, 1.15, WHITE), dial(w * .52, .787, .036, d - .018, d + .012, 1.3, STEEL), bit(w * .66, .76, d - .018, w * .92, .815, d - .012, 1.2, GLASS), bit(w * .69, .775, d - .012, w * .82, .8, d - .009, 1.2, BRIGHT),
    dial(w / 2, .4, Math.min(.215, w * .38), d - .03, d + .012, 1.3, STEEL), dial(w / 2, .4, Math.min(.165, w * .29), d + .012, d + .022, 1.4, GLASS), dial(w / 2 - .03, .43, Math.min(.07, w * .12), d + .022, d + .025, 1, WATER), bit(-.002, .86, 0, w + .002, .875, d - .02, 1.1, WHITE)]],
  bed:["Bed", 1.5, 2.05, (w, d) => [box(0, .06, 0, w, .92, .06, .9, OAK), ...split(.04, w - .04, .4, (a, b) => bit(a, .42, .06, b, .88, .085, 1.15, CLOTH)), box(0, .14, .06, w, .3, d, .9, OAK), ...legs(w, d, .14, .07, .8, DARK), ...bedding(w, d, .3, .18),
    bit(.005, .42, d - .5, w - .005, .54, d - .1, 1.1, BRIGHT)]],
  // no taller than the cut walls: seen from above, a full-height one would lean over the floor beside it and look like it stood there
  bunk:["Bunk bed", .95, 1.95, (w, d) => [...[[0, 0], [w - .06, 0], [0, d - .06], [w - .06, d - .06]].flatMap(([x, z]) => [box(x, 0, z, x + .06, 1.1, z + .06, 1.1, OAK), bit(x - .006, 1.1, z - .006, x + .066, 1.12, z + .066, 1.3, OAK)]),
    box(0, .1, .06, w, .18, d - .06, .9, OAK), ...bedding(w, d, .18, .1, RED, 1), box(0, .64, .06, w, .72, d - .06, .9, OAK), ...bedding(w, d, .72, .1, QUILT, 1),
    ...[.86, .98].flatMap((y) => [bit(0, y, .06, .03, y + .045, d - .06, 1.2, OAK), bit(w - .03, y, .06, w, y + .045, d * .66, 1.2, OAK), bit(.06, y, 0, w - .06, y + .045, .03, 1.2, OAK), bit(.06, y, d - .03, w - .06, y + .045, d, 1.2, OAK)]),
    ...[.25, .4].flatMap((y) => [bit(.06, y, 0, w - .06, y + .05, .03, 1, OAK), bit(.06, y, d - .03, w - .06, y + .05, d, 1, OAK)]),
    box(w, 0, d * .7, w + .035, 1.08, d * .7 + .04, 1.2, OAK), box(w, 0, d * .7 + .36, w + .035, 1.08, d * .7 + .4, 1.2, OAK), ...[.16, .36, .56, .76].map((y) => bit(w, y, d * .7 + .04, w + .035, y + .035, d * .7 + .36, 1.25, OAK))]],
  bedside:["Bedside table", .45, .42, (w, d) => [box(0, .06, 0, w, .48, d, .85, OAK), box(-.005, .48, -.002, w + .005, .505, d + .012, 1.15, OAK), ...legs(w, d, .06, .04, .8, DARK), ...chest(w, .08, .47, d, 2, 1.05, OAK), ...lamp(w * .5, d * .42, .505, Math.min(1, w / .4))]],
  wardrobe:["Wardrobe", 1.2, .6, (w, d) => [box(0, .06, 0, w, 1.38, d, .75, OAK), box(-.012, 1.38, -.004, w + .012, 1.42, d + .025, 1.1, OAK), bit(.02, 0, .03, w - .02, .06, d - .03, .5, DARK),
    ...split(.015, w - .015, .5, (a, b, i, n) => [...door(a, b, .09, 1.36, d, 1, OAK, n === 1 || i % 2 === 0 ? 1 : 0), bit(a + .07, .16, d + .018, b - .07, .66, d + .026, .85, OAK), bit(a + .07, .74, d + .018, b - .07, 1.29, d + .026, i === n - 1 && n > 1 ? 1.2 : .85, i === n - 1 && n > 1 ? WATER : OAK)])]],
  drawers:["Chest of drawers", .9, .45, (w, d) => [box(0, .06, 0, w, .8, d, .8, OAK), box(-.008, .8, -.002, w + .008, .83, d + .018, 1.15, OAK), ...legs(w, d, .06, .05, .8, DARK),
    ...[0, 1, 2].flatMap((i) => (w > .7 ? [[.025, w / 2 - .008], [w / 2 + .008, w - .025]] : [[.025, w - .025]]).flatMap(([a, b]) => drawer(a, b, .08 + i * .24, .08 + i * .24 + .22, d, 1.05, OAK)))]],
  desk:["Desk", 1.2, .6, (w, d) => {
    const roomy = w > .7 && d > .38, side = Math.min(.36, w * .4);
    return [box(0, .7, 0, w, .735, d, 1.1, OAK), ...(roomy ? [bit(.01, 0, .03, .05, .7, .07, 1, STEEL), bit(.01, 0, d - .07, .05, .7, d - .03, 1, STEEL), box(w - side, .06, .03, w - .01, .7, d - .03, .85, WHITE),
      ...[.08, .28, .48].flatMap((y) => drawer(w - side + .015, w - .025, y, y + .19, d - .03, 1.1, WHITE)), bit(w * .44 - .1, .735, d * .22, w * .44 + .1, .745, d * .44, 1.2, STEEL), bit(w * .44 - .02, .745, d * .28, w * .44 + .02, .86, d * .33, 1.2, STEEL),
      box(w * .44 - .27, .82, d * .33, w * .44 + .27, 1.14, d * .33 + .03, 1, GLASS), bit(w * .44 - .255, .835, d * .33 + .03, w * .44 + .255, 1.125, d * .33 + .034, 1.2, WATER),
      bit(w * .44 - .2, .735, d * .66, w * .44 + .2, .75, d * .86, 1.1, GLASS), ...[0, 1, 2].map((i) => bit(w * .44 - .185, .75, d * .66 + .01 + i * d * .062, w * .44 + .185, .754, d * .66 + .01 + i * d * .062 + .025, 1, STEEL)), tin(w * .44 + .29, d * .76, .03, .735, .755, 1.1, STEEL)]
      : [bit(.01, 0, .01, .05, .7, d - .01, .9, OAK), bit(w - .05, 0, .01, w - .01, .7, d - .01, .9, OAK)])];
  }],
  bath:["Bath", .7, 1.65, (w, d) => [box(0, 0, 0, w, .16, d, 1, WHITE), box(0, .16, 0, .07, .56, d, 1, WHITE), box(w - .07, .16, 0, w, .56, d, 1, WHITE), box(.07, .16, 0, w - .07, .56, .11, 1, WHITE), box(.07, .16, d - .09, w - .07, .56, d, 1, WHITE),
    bit(.07, .16, .11, w - .07, .36, d - .09, 1.3, WATER), bit(-.008, .55, -.004, .085, .575, d + .008, 1.15, WHITE), bit(w - .085, .55, -.004, w + .008, .575, d + .008, 1.15, WHITE), bit(.085, .55, -.004, w - .085, .575, .13, 1.15, WHITE), bit(.085, .55, d - .11, w - .085, .575, d + .008, 1.15, WHITE),
    tin(w * .36, .06, .024, .575, .66, 1.5, STEEL), tin(w * .64, .06, .024, .575, .66, 1.5, STEEL), bit(w * .47, .6, .05, w * .53, .63, .2, 1.5, STEEL), bit(w * .34, .61, .045, w * .66, .63, .075, 1.4, STEEL)]],
  shower:["Shower", .85, .85, (w, d) => [box(0, 0, 0, w, .07, d, 1.05, WHITE), bit(.06, .07, .06, w - .06, .074, d - .06, .85, WHITE), tin(w / 2, d / 2, .05, .074, .08, 1.3, STEEL),
    box(0, .07, d - .03, .03, 1.6, d, 1.3, STEEL), box(w - .03, .07, d - .03, w, 1.6, d, 1.3, STEEL), box(0, 1.6, d - .03, w, 1.63, d, 1.3, STEEL), box(w - .03, .07, 0, w, 1.6, .03, 1.3, STEEL), box(w - .03, 1.6, .03, w, 1.63, d - .03, 1.3, STEEL),
    bit(w * .485, .8, .01, w * .515, 1.56, .035, 1.5, STEEL), bit(w * .42, .84, .01, w * .58, .92, .06, 1.4, STEEL), bit(w * .485, 1.53, .035, w * .515, 1.56, .26, 1.5, STEEL), tin(w / 2, .26, .11, 1.49, 1.52, 1.5, STEEL), bit(w * .47, .55, d - .02, w * .53, 1.05, d + .02, 1.4, STEEL)]],
  basin:["Washbasin", .52, .42, (w, d) => [tin(w / 2, d * .42, Math.min(.1, w * .2), 0, .64, 1, WHITE, .85), box(0, .64, 0, w, .82, d, 1.05, WHITE), bit(-.006, .81, -.002, w + .006, .83, d + .008, 1.15, WHITE), tin(w / 2, d * .58, Math.min(w, d) * .37, .83, .833, .55, STEEL), tin(w / 2, d * .58, .02, .833, .836, 1.4, STEEL),
    tin(w / 2, d * .13, .02, .83, .96, 1.5, STEEL), bit(w / 2 - .013, .94, d * .13, w / 2 + .013, .965, d * .42, 1.5, STEEL), tin(w * .28, d * .13, .02, .83, .88, 1.4, STEEL), tin(w * .72, d * .13, .02, .83, .88, 1.4, STEEL)]],
  toilet:["Toilet", .4, .66, (w, d) => {
    const r = Math.min(w * .47, d * .3), z = d - r;
    return [box(0, .38, 0, w, .78, .17, 1, WHITE), bit(-.008, .78, -.002, w + .008, .81, .185, 1.15, WHITE), tin(w / 2, .09, .03, .81, .822, 1.5, STEEL), box(w * .22, 0, .1, w * .78, .36, z, .9, WHITE), tin(w / 2, z, r * .72, 0, .38, .95, WHITE, 1.3),
      bit(w / 2 - r * .94, .36, .17, w / 2 + r * .94, .4, z, 1, WHITE), tin(w / 2, z, r, .37, .42, 1.15, WHITE), tin(w / 2, z - .01, r * .66, .42, .423, .7, WATER), bit(w / 2 - r * .8, .42, .175, w / 2 + r * .8, .78, .21, 1.15, WHITE)];
  }],
  radiator:["Radiator", 1, .1, (w, d) => {
    const n = Math.max(4, Math.min(22, Math.round(w / .075)));
    return [box(0, .14, d * .2, w, .66, d * .6, .9, WHITE), ...Array.from({length:n}, (_, i) => bit(w * (i + .18) / n, .13, d * .1, w * (i + .82) / n, .67, d, 1.1, WHITE)), bit(-.004, .67, 0, w + .004, .685, d, 1.15, WHITE),
      bit(-.03, .1, d * .3, 0, .2, d * .8, 1.3, STEEL), bit(w * .06, 0, d * .35, w * .06 + .02, .14, d * .55, 1.2, STEEL), bit(w * .94 - .02, 0, d * .35, w * .94, .14, d * .55, 1.2, STEEL)];
  }],
  rug:["Rug", 2, 1.4, (w, d) => [box(0, 0, 0, w, .012, d, 1, QUILT), bit(.07, .012, .07, w - .07, .015, d - .07, 1.2, LINEN), bit(.12, .015, .12, w - .12, .018, d - .12, .95, QUILT),
    ...split(.2, w - .2, .36, (a, b) => bit(a + .05, .018, .24, b - .05, .021, d - .24, 1, (Math.round(a * 10) % 2) ? BRIGHT : CLOTH))]],
  plant:["Plant", .4, .4, (w, d) => {
    const s = Math.min(w, d), at = (x, z, r, y0, y1, shade, top) => tin(w / 2 + s * x, d / 2 + s * z, s * r, y0, y1, shade, LEAF, top);
    return [tin(w / 2, d / 2, s * .24, 0, .3, 1.1, CLAY, 1.3), tin(w / 2, d / 2, s * .33, .27, .31, 1.25, CLAY), tin(w / 2, d / 2, s * .27, .31, .315, .8, DARK), tin(w / 2, d / 2, .018, .3, .6, .9, DARK),
      at(0, 0, .3, .42, .74, .9, .5), at(-.24, .06, .2, .5, .8, 1.1, .3), at(.23, .1, .21, .46, .76, 1.2, .3), at(.05, -.24, .2, .54, .86, 1, .3), at(-.02, .26, .17, .44, .68, 1.25, .3), at(.02, 0, .22, .7, 1.02, 1.3, .15)];
  }],
  footstool:["Footstool", .55, .45, (w, d) => [box(0, .12, 0, w, .32, d, .9, CLOTH), box(0, .32, 0, w, .4, d, 1.18, CLOTH),
    ...legs(w, d, .12, Math.min(w, d) * .12, .85, DARK, Math.min(w, d) * .08)]],
  cot:["Cot", .75, 1.35, (w, d) => [box(0, .15, 0, w, .28, d, .95, OAK), box(w * .08, .28, d * .05, w * .92, .39, d * .95, 1.12, LINEN),
    ...[0, w * .92].flatMap((x) => [box(x, .7, 0, x + w * .08, .76, d, 1.1, OAK),
      ...Array.from({length:8}, (_, i) => bit(x, .28, d * (i + .2) / 8, x + w * .08, .72, d * (i + .52) / 8, 1, OAK))]),
    ...[0, d * .94].map((z) => box(0, .1, z, w, .76, z + d * .06, .9, OAK))]],
  shoerack:["Shoe rack", .85, .32, (w,d) => {
    const n=Math.max(1,Math.min(5,Math.round(w/.17)));
    return [box(0,0,0,w*.045,.7,d,.85,OAK),box(w*.955,0,0,w,.7,d,.85,OAK),
      ...[.09,.3,.51,.69].map(y=>box(0,y,0,w,y+.035,d,1.05,OAK)),
      ...[.125,.335,.545].flatMap((y,row)=>Array.from({length:n},(_,i)=>{
        const x=w*(i+.5)/n, l=w/n*.36;
        return [bit(x-l,y,d*.18,x-l*.12,y+.06,d*.84,.75+i%2*.15,SPINES[(i+row)%SPINES.length]),bit(x+l*.12,y,d*.18,x+l,y+.06,d*.84,.75+i%2*.15,SPINES[(i+row)%SPINES.length])];}).flat())];
  }],
  coatstand:["Coat stand", .45, .45, (w,d) => {const x=w/2,z=d/2,r=Math.min(w,d);return [
    tin(x,z,r*.49,0,.035,1,STEEL),tin(x,z,r*.045,.035,1.7,1.1,OAK),
    bit(w*.13,1.33,d*.47,w*.51,1.38,d*.53,1.2,OAK),bit(w*.49,1.39,d*.47,w*.87,1.44,d*.53,1.2,OAK),
    bit(w*.46,1.48,d*.14,w*.54,1.53,d*.86,1.2,OAK),tin(x,z,r*.08,1.7,1.76,1.15,OAK)];}],
  laundrybasket:["Laundry basket", .46, .4, (w,d) => {
    return [box(w*.04,0,d*.05,w*.96,.51,d*.95,1,CLOTH),box(0,.51,0,w,.56,d,1.1,OAK),
      ...[.1,.2,.3,.4].flatMap(y=>[bit(w*.04,y,d*.93,w*.96,y+.025,d*.965,.82,OAK),bit(w*.04,y,d*.035,w*.96,y+.025,d*.07,.9,OAK)]),
      ...[.15,.75].map(u=>bit(w*u,.43,d*.945,w*(u+.1),.47,d*.99,.8,DARK)),bit(w*.08,.56,d*.09,w*.92,.565,d*.91,.92,LINEN)];
  }],
  kitchenbin:["Kitchen bin", .36, .36, (w,d)=>{const r=Math.min(w,d)*.46,x=w/2,z=d*.46;return [
    tin(x,z,r*.94,0,.06,.9,GLASS),body(tin(x,z,r,.06,.61,1.2,STEEL,.94)),tin(x,z,r,.61,.65,.86,GLASS),
    bit(w*.3,.045,d*.88,w*.7,.075,d,1.2,STEEL)];}],
  cattree:["Cat tree", .6, .65, (w,d)=>{
    const r=Math.min(w,d), post=(x,z,y0,y1)=>tin(w*x,d*z,r*.065,y0,y1,1.1,OAK);
    return [box(0,0,0,w,.055,d,.9,CLOTH),post(.22,.22,.055,.48),post(.78,.74,.055,.48),
      box(w*.08,.48,d*.06,w*.92,.54,d*.92,1.05,LINEN),post(.22,.22,.54,.99),post(.76,.7,.54,.84),
      box(w*.48,.84,d*.48,w*.98,.9,d*.98,.95,LINEN),box(w*.04,.99,d*.03,w*.57,1.06,d*.58,1.25,CLOTH),
      bit(w*.04,1.06,d*.03,w*.57,1.17,d*.12,1.12,CLOTH),bit(w*.04,1.06,d*.12,w*.13,1.17,d*.58,1.12,CLOTH)];
  }],
  officechair:["Office chair", .65, .65, (w,d)=>{
    const cx=w/2,cz=d/2,r=Math.min(w,d);
    return [box(w*.08,.07,d*.44,w*.92,.11,d*.56,.8,STEEL),box(w*.44,.07,d*.08,w*.56,.11,d*.92,.8,STEEL),
      ...[[.11,.5],[.89,.5],[.5,.11],[.5,.89]].map(([x,z])=>tin(w*x,d*z,r*.055,0,.085,.8,GLASS)),
      tin(cx,cz,r*.095,.11,.44,1.15,STEEL),box(w*.14,.44,d*.18,w*.86,.53,d*.83,1.12,CLOTH),
      box(w*.17,.51,d*.06,w*.83,.99,d*.2,1,CLOTH),bit(w*.23,.58,d*.04,w*.77,.91,d*.06,1.2,STEEL),
      ...[.05,.86].flatMap(x=>[box(w*x,.53,d*.42,w*(x+.09),.67,d*.53,.9,STEEL),box(w*x,.67,d*.28,w*(x+.09),.72,d*.69,1.1,CLOTH)])];
  }],
  littertray:["Cat litter tray", .5, .65, (w,d)=>[
    box(w*.04,0,d*.04,w*.96,.055,d*.96,.9,CLOTH),
    box(w*.04,.055,d*.04,w*.12,.25,d*.96,1.1,CLOTH),
    box(w*.88,.055,d*.04,w*.96,.25,d*.96,1.1,CLOTH),
    box(w*.12,.055,d*.04,w*.88,.25,d*.12,1.1,CLOTH),
    box(w*.12,.055,d*.88,w*.88,.14,d*.96,1.1,CLOTH),
    bit(w*.12,.055,d*.12,w*.88,.095,d*.88,1.05,LINEN),
    bit(w*.7,.095,d*.59,w*.85,.12,d*.84,1.15,STEEL),
    bit(w*.75,.12,d*.44,w*.8,.145,d*.62,1.1,STEEL)]],
  clothesairer:["Clothes airer", 1.05, .55, (w,d)=>[
    ...[.06,.88].flatMap(x=>[box(w*x,0,d*.08,w*(x+.06),.91,d*.14,1.05,STEEL),
      box(w*x,0,d*.86,w*(x+.06),.91,d*.92,1.05,STEEL),
      bit(w*x,.38,d*.08,w*(x+.06),.42,d*.92,.9,STEEL)]),
    ...[.14,.28,.42,.56,.7,.84].map(z=>bit(w*.06,.91,d*z,w*.94,.935,d*(z+.025),1.15,WHITE)),
    bit(w*.06,.71,d*.29,w*.44,.91,d*.31,.95,CLOTH),bit(w*.49,.58,d*.56,w*.86,.91,d*.58,1.05,LINEN)]],
  uprightpiano:["Upright piano", 1.38, .59, (w,d)=>[
    box(0,.07,0,w,1.19,d*.65,.91,DARK),box(0,1.19,0,w,1.24,d*.72,1.1,OAK),
    box(0,.69,d*.64,w,.79,d,.98,DARK),box(w*.05,.79,d*.66,w*.95,.812,d*.97,1.2,LINEN),
    ...Array.from({length:8},(_,i)=>bit(w*(.11+i*.104),.812,d*.67,w*(.14+i*.104),.845,d*.83,1.1,GLASS)),
    ...[.035,.905].map(x=>box(w*x,0,d*.7,w*(x+.06),.69,d*.94,.91,OAK)),
    box(w*.1,.33,d*.645,w*.9,.61,d*.67,1.05,OAK),
    bit(w*.39,.08,d*.65,w*.61,.105,d*.82,1.3,GOLD)]],
  dressingtable:["Dressing table", 1.1, .45, (w,d)=>[
    box(0,.7,0,w,.75,d,1.15,OAK),box(w*.03,.12,d*.06,w*.31,.7,d*.94,.95,OAK),
    box(w*.69,.12,d*.06,w*.97,.7,d*.94,.95,OAK),
    ...[.08,.76].flatMap(x=>[box(w*x,0,d*.11,w*(x+.11),.12,d*.24,.85,DARK),box(w*x,0,d*.76,w*(x+.11),.12,d*.89,.85,DARK)]),
    ...[.25,.49].flatMap(y=>[bit(w*.06,y,d*.94,w*.28,y+.19,d*.97,1.1,WHITE),bit(w*.12,y+.125,d*.97,w*.22,y+.15,d*.995,1.3,STEEL)]),
    box(w*.22,.75,d*.04,w*.78,1.32,d*.13,1.1,OAK),bit(w*.25,.79,d*.13,w*.75,1.29,d*.15,1.4,STEEL),
    bit(w*.8,.75,d*.22,w*.94,.81,d*.55,1.05,LINEN)]],
  /* things that switch on: small ones stand on whatever is under them (settle) */
  kettle:["Kettle", .2, .24, (w, d) => { const r = Math.min(w, d) * .42; return [tin(w / 2, d / 2, r * 1.05, 0, .025, .8, GLASS), body(tin(w / 2, d / 2, r, .025, .2, 1.3, STEEL, .78)), tin(w / 2, d / 2, r * .74, .2, .215, 1, GLASS), tin(w / 2, d / 2, r * .16, .215, .235, 1, GLASS),
    bit(w / 2 - .012, .05, d / 2 - r * 1.5, w / 2 + .012, .2, d / 2 - r * 1.28, .9, GLASS), bit(w / 2 - .012, .19, d / 2 - r * 1.5, w / 2 + .012, .21, d / 2 - r * .6, .9, GLASS), bit(w / 2 - .018, .15, d / 2 + r * .7, w / 2 + .018, .185, d / 2 + r * 1.2, 1.3, STEEL)]; }],
  coffee:["Coffee machine", .28, .36, (w, d) => [bit(0, 0, 0, w, .04, d, .9, GLASS), body(bit(0, .04, 0, w, .34, d * .48, 1, GLASS)), body(bit(0, .25, d * .48, w, .34, d * .92, 1.1, GLASS)), bit(w * .1, .34, d * .1, w * .9, .355, d * .85, 1.3, STEEL), bit(w * .42, .2, d * .62, w * .58, .25, d * .74, 1.4, STEEL),
    tin(w / 2, d * .68, .035, .045, .12, 1.2, WHITE), bit(w * .1, .04, d * .52, w * .9, .046, d * .95, 1.3, STEEL), bit(w * .2, .28, d * .92, w * .8, .315, d * .925, 1.2, BRIGHT)]],
  microwave:["Microwave", .5, .36, (w, d) => [body(box(0, .01, 0, w, .29, d - .02, 1, STEEL)), bit(.02, .03, d - .02, w * .74, .27, d - .008, 1, GLASS), bit(w * .76, .03, d - .02, w - .015, .27, d - .01, 1.1, GLASS), bit(w * .79, .21, d - .01, w - .04, .25, d - .006, 1.2, BRIGHT),
    dial(w * .875, .12, .03, d - .01, d + .012, 1.3, STEEL), bit(w * .71, .05, d - .008, w * .73, .25, d + .015, 1.4, STEEL)]],
  toaster:["Toaster", .3, .2, (w, d) => [bit(.01, 0, .01, w - .01, .02, d - .01, .7, GLASS), body(bit(0, .02, 0, w, .19, d, 1.2, STEEL)), bit(w * .12, .19, d * .22, w * .88, .194, d * .4, .6, GLASS), bit(w * .12, .19, d * .6, w * .88, .194, d * .78, .6, GLASS), bit(w, .11, d * .42, w + .025, .135, d * .58, 1, GLASS)]],
  purifier:["Air purifier", .28, .28, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r * .94, 0, .03, .7, GLASS), tin(w / 2, d / 2, r, .03, .5, 1.1, WHITE, .94), ...[.08, .15, .22, .29].map((y) => tin(w / 2, d / 2, r * 1.012, y, y + .02, .75, STEEL)), tin(w / 2, d / 2, r * .94, .5, .53, 1.2, WHITE), tin(w / 2, d / 2, r * .72, .53, .535, .8, GLASS), tin(w / 2, d / 2, r * .2, .535, .545, 1.3, STEEL)]; }],
  diffuser:["Air diffuser", .16, .16, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r, 0, .035, 1, OAK), tin(w / 2, d / 2, r * .98, .035, .11, 1.1, WHITE, .8), tin(w / 2, d / 2, r * .78, .11, .18, 1.15, WHITE, .3), tin(w / 2, d / 2, r * .12, .18, .185, .7, GLASS)]; }],
  fan:["Fan", .42, .42, (w, d) => { const s = Math.min(w, d), y = .92, r = s * .46; return [tin(w / 2, d / 2, s * .4, 0, .03, 1, WHITE), tin(w / 2, d / 2, .018, .03, .78, 1.2, STEEL), bit(w / 2 - .045, .76, d * .3, w / 2 + .045, .84, d * .6, 1, WHITE), dial(w / 2, y, .055, d * .28, d * .62, 1, WHITE), dial(w / 2, y, r, d * .5, d * .515, .35, STEEL), dial(w / 2, y, .035, d * .62, d * .7, 1.4, STEEL)]; }],
  heater:["Portable heater", .55, .22, (w, d) => { const n = Math.max(5, Math.min(12, Math.round(w / .06))); return [box(.03, .1, d * .3, w - .03, .6, d * .7, .8, WHITE), ...Array.from({length:n}, (_, i) => bit(.03 + (w - .06) * (i + .15) / n, .08, d * .12, .03 + (w - .06) * (i + .85) / n, .62, d * .88, 1.1, WHITE)), bit(w - .05, .12, d * .1, w, .6, d * .9, 1, GLASS), bit(w - .04, .5, d * .9, w - .01, .55, d * .91, 1.3, BRIGHT),
    ...[.06, w - .12].flatMap((x) => [bit(x, .03, 0, x + .05, .08, d, .9, GLASS), bit(x, 0, .01, x + .05, .04, .05, .7, GLASS), bit(x, 0, d - .05, x + .05, .04, d - .01, .7, GLASS)])]; }],
  floorlamp:["Floor lamp", .36, .36, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r * .72, 0, .025, 1, GLASS), tin(w / 2, d / 2, .013, .025, 1.05, 1.2, STEEL), tin(w / 2, d / 2, r, 1.02, 1.28, 1.35, LINEN, .66)]; }],
  tablelamp:["Table lamp", .24, .24, (w, d) => lamp(w / 2, d / 2, 0, Math.min(w, d) / .22)],
  speaker:["Speaker", .16, .16, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r * .96, 0, .012, .7, GLASS), tin(w / 2, d / 2, r, .012, r * 2, 1.2, CLOTH), tin(w / 2, d / 2, r * .95, r * 2, r * 2 + .012, 1, GLASS), tin(w / 2, d / 2, r * .3, r * 2 + .012, r * 2 + .016, 1.4, STEEL)]; }],
  vacuum:["Robot vacuum", .36, .46, (w, d) => { const r = Math.min(w / 2, d * .38); return [bit(w * .2, 0, 0, w * .8, .14, d * .14, 1, WHITE), bit(w * .2, 0, d * .14, w * .8, .012, d * .4, .8, GLASS), body(tin(w / 2, d - r, r, .012, .085, 1, GLASS)), tin(w / 2, d - r, r * .92, .085, .09, 1.1, WHITE), tin(w / 2, d - r, r * .26, .09, .108, 1.2, STEEL)]; }],
  tree:["Christmas tree", .9, .9, (w, d) => { const r = Math.min(w, d) / 2, at = (k, y0, y1, top, shade) => tin(w / 2, d / 2, r * k, y0, y1, shade, LEAF, top); return [tin(w / 2, d / 2, r * .3, 0, .16, 1, RED, 1.2), tin(w / 2, d / 2, .035, .14, .3, 1, DARK),
    at(1, .26, .6, .42, .8), at(.8, .5, .84, .4, .95), at(.6, .74, 1.06, .34, 1.1), at(.38, .97, 1.3, .06, 1.25), tin(w / 2, d / 2, .035, 1.3, 1.36, 1.6, GOLD, .3)]; }],
};
Object.assign(FURNITURE, machines({box, bit, tin, dial, split, legs, body, STUFF:{OAK, DARK, CLOTH, LINEN, QUILT, WHITE, STEEL, GLASS, LEAF, CLAY, BRIGHT, WATER, STONE, RED, GOLD}}));
Object.assign(FURNITURE, decor({box, bit, tin, STUFF:{OAK, DARK, CLOTH, LINEN, WHITE, STEEL, GLASS, LEAF, CLAY, WATER, STONE, RED, GOLD}}));
/* What a small thing can stand on, and how high that is. Settling gives each one the height of whatever is under its middle. */
const TOP = {sidetable:.56, workbench:.94, worktop:.9, sink:.9, table:.75, low:.39, drawers:.83, cabinet:.84, desk:.735, bedside:.505, tv:.43, bookcase:1.3, washer:.875, fridge:1.41, wardrobe:1.42, dishwasher:.875, winecooler:.875, fireplace:.99};
export const SMALL = ["kettle", "coffee", "microwave", "toaster", "purifier", "diffuser", "tablelamp", "speaker", "mixer", "console", "printer", "router"];
export function settle(home) {
  const under = [...home.rooms.flatMap((room) => usual(room)), ...home.items].filter((piece) => TOP[piece.kind]);
  for (const piece of home.items) if (SMALL.includes(piece.kind)) {
    const x = (piece.r[0] + piece.r[2]) / 2, z = (piece.r[1] + piece.r[3]) / 2;
    piece.y = Math.max(0, ...under.filter(({f, r:[a, b, c, d]}) => f === piece.f && x > a && x < c && z > b && z < d).map((one) => TOP[one.kind]));
  }
}
export const isFurniture = (item) => Object.hasOwn(FURNITURE, item.kind);

/* A box turned k quarters inside a space w across and h deep (as it was before turning). */
const quarter = ([x0, z0, x1, z1], k, w, h) => k === 1 ? [h - z1, x0, h - z0, x1] : k === 2 ? [w - x1, h - z1, w - x0, h - z0] : k === 3 ? [z0, w - x1, z1, w - x0] : [x0, z0, x1, z1];

/* The blocks of a piece where it stands: [x0, y0, z0, x1, y1, z1, shade, stuff], with what a block says about itself (bit, round,
   top, drop). One turned an odd eighth has `about`, the point its blocks are swung round by an eighth. `face` is the way a dial looks. */
// Only decorative fence pieces have a user-set model height. Keep the
// defaults exactly as drawn; this changes neither their footprint nor lift.
export const FENCE_HEIGHTS={woodfence:1.5,picket:.84,metalrail:1.24,stonewall:.89};
export const MODEL_HEIGHTS={...FENCE_HEIGHTS,hedge:1.16,gardentree:1.99,shrub:.8};
export const validFenceHeight=(kind,height)=>Object.hasOwn(MODEL_HEIGHTS,kind)&&Number.isFinite(height)&&height>=.2&&height<=(kind==="gardentree"?8:3);
export const fenceHeight=({kind,height})=>validFenceHeight(kind,height)?height:MODEL_HEIGHTS[kind];
const FACES = [[0, 1], [-1, 0], [0, -1], [1, 0]];
export function blocksOf({kind, r:[a, b, c, d], turn = 0, y = 0, height, tilt}) {
  const k = (turn >> 1) % 4, w = k % 2 ? d - b : c - a, h = k % 2 ? c - a : d - b,
    scale=validFenceHeight(kind,height)?height/MODEL_HEIGHTS[kind]:1;
  return FURNITURE[kind][3](w, h, kind==="solar"&&Number.isFinite(tilt)&&tilt>=0&&tilt<=60?tilt:undefined).map((from) => {
    const [x0, y0, z0, x1, y1, z1, shade, stuff] = from, q = quarter([x0, z0, x1, z1], k, w, h), block = [a + q[0], y0 * scale + y, b + q[1], a + q[2], y1 * scale + y, b + q[3], shade, stuff];
    if (from.bit) block.bit = 1;
    if (from.paintBody) block.paintBody = 1;
    if (from.round) Object.assign(block, {round:from.round, top:from.top ?? 1, face:FACES[(k + (from.side || 0)) % 4]});
    if (from.drop) Object.assign(block, {drop:from.drop, flat:from.flat, face:FACES[k]});
    if (turn % 2) block.about = [(a + c) / 2, (b + d) / 2];
    return block;
  });
}
export const EIGHTH = Math.SQRT1_2;
export const swing = ([x, z], [cx, cz]) => [cx + (x - cx - z + cz) * EIGHTH, cz + (x - cx + z - cz) * EIGHTH];

/* A piece as it was before it was turned: how wide and deep it is, and where a point of it stands on the floor. */
export function standing({r:[a, b, c, d], turn = 0}) {
  const k = (turn >> 1) % 4, w = k % 2 ? d - b : c - a, h = k % 2 ? c - a : d - b, middle = [(a + c) / 2, (b + d) / 2];
  const at = (x, z) => { const q = k === 1 ? [h - z, x] : k === 2 ? [w - x, h - z] : k === 3 ? [z, w - x] : [x, z], spot = [a + q[0], b + q[1]]; return turn % 2 ? swing(spot, middle) : spot; };
  return {w, d:h, at};
}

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

/* The colour each floor and wall covering has until another is chosen. */
// Room finishes with a second editable colour; the border itself stays recognisable.
export const WALL_ACCENTS = {twotone:"#56708a", checkerborder:"#343a40", woodborder:"#78604b", metalstripes:"#606972", gaming:"#418fe8"};
export const COLOURS = {
  floor:{boards:"#8f6a48", herringbone:"#a07a52", tiles:"#8f9a9e", checks:"#a9b3b6", hexagons:"#7f949c", carpet:"#6f7f8c", stripes:"#6d7f8a", marble:"#b9bec0", granite:"#404348", plain:"#7c868b", photo:"#ffffff"},
  ground:{grass:"#3f7a4c", paving:"#8d9599", blocks:"#8b6a58", decking:"#7d5c40", gravel:"#9a958a", asphalt:"#6b747c", soil:"#5a4636", photo:"#ffffff"},
  outside:{plain:"#c9c2b2", bricks:"#a8553c", stone:"#8f8a80", boards:"#8a6b4a", roof:"#4a4f5c", doors:"#2f6fb0"},
  walls:{plain:"#7a8a90", stripes:"#6f8791", bricks:"#93523c", panels:"#7d8a8a", tiles:"#8fa3a8", dots:"#7b8794", photo:"#ffffff", twotone:"#ece8df", checkerborder:"#ece8df", woodborder:"#ece8df", metalstripes:"#a8b0b8", gaming:"#17365c"},
};


/* A decorative object colour changes only its visible material, never its
   dimensions, links, illumination or the neon outlines. */
export const PAINTABLE_OUTDOOR = new Set([
  "woodfence","picket","metalrail","stonewall","gardenbench","hutch","flowerplanter",
  "picnictable","pergola","gardenstorage","trellisarch","parasol","sunlounger","gardenswing",
  "shed","box","wheeliebin","compostbin","birdtable","birdbath",
  "raisedplanter","rabbitrun","dogkennel","sandpit",
]);
// Indoor overrides are deliberately per kind and per body material. A
// steel fridge casing and a steel handle do not share the same paint role;
// ambiguous casing parts are explicitly marked above/in machines().
const INDOOR_BODY = {
  sofa:[CLOTH], corner:[CLOTH], armchair:[CLOTH], footstool:[CLOTH], officechair:[CLOTH],
  low:[OAK], tv:[OAK,DARK], bookcase:[OAK], cabinet:[OAK], table:[OAK], chair:[OAK,CLOTH],
  worktop:[WHITE,STONE], sink:[WHITE,STONE], cooker:[], fridge:[WHITE], washer:[WHITE],
  bed:[OAK], bunk:[OAK], bedside:[OAK], wardrobe:[OAK], drawers:[OAK], desk:[OAK,WHITE], cot:[OAK],
  bath:[WHITE], shower:[WHITE], basin:[WHITE], toilet:[WHITE], radiator:[WHITE], rug:[QUILT], plant:[CLAY],
  kettle:[], coffee:[], microwave:[], toaster:[], purifier:[WHITE], diffuser:[WHITE], fan:[WHITE], heater:[WHITE],
  speaker:[CLOTH], vacuum:[WHITE], kitchenbin:[], shoerack:[OAK], coatstand:[OAK], laundrybasket:[CLOTH,OAK],
  cattree:[CLOTH,LINEN], littertray:[CLOTH], uprightpiano:[OAK,DARK], dressingtable:[OAK,WHITE],
  dishwasher:[], oven:[WHITE], hood:[STEEL], mixer:[WHITE], winecooler:[], fireplace:[STONE], stove:[],
  boiler:[WHITE], aircon:[WHITE], dehumidifier:[WHITE], hoover:[RED], console:[],
  sidetable:[OAK], aquarium:[DARK,OAK], standingmirror:[OAK,DARK], workbench:[OAK], toolchest:[RED],
};
export const PAINTABLE_INDOOR = new Set(Object.keys(INDOOR_BODY));
export const paintableItem = (kind) => PAINTABLE_OUTDOOR.has(kind) || PAINTABLE_INDOOR.has(kind);
export const validPaint = (colour) => typeof colour === "string" && /^#[0-9a-f]{6}$/.test(colour);
export const itemPaint = (item) => paintableItem(item.kind) && validPaint(item.colour) ? item.colour : null;
const indoorBody = (item, block) => PAINTABLE_INDOOR.has(item.kind)
  && (block.paintBody || INDOOR_BODY[item.kind].includes(block[7] || 0));
export function itemDefaultPaint(item) {
  // The picker starts near the original body's shader colour, not the
  // unrelated outdoor timber swatch. Nothing is stored until it is edited.
  if (!PAINTABLE_INDOOR.has(item.kind)) return COLOURS.outside.boards;
  const material = blocksOf(item).find(block => indoorBody(item, block))?.[7] || 0;
  return "#" + STUFF[material].map(c => Math.round(255*Math.pow(Math.max(0,Math.min(1,(c-.02)/.66)),1/1.9)).toString(16).padStart(2,"0")).join("");
}
export function itemBlockPaint(item, block) {
  const material=block[7]||0, paint=itemPaint(item);
  if(!paint)return null;
  if(PAINTABLE_INDOOR.has(item.kind))return indoorBody(item,block)?paint:null;
  if([GLASS,LEAF,BRIGHT,WATER].includes(material))return null;
  // Keep recognisable mesh, roof, sand, soil and foliage details of the new
  // structures. Their timber/planter body is the painted surface.
  if(["raisedplanter","rabbitrun","dogkennel","sandpit"].includes(item.kind)&&![OAK,CLAY].includes(material))return null;
  return paint;
}
export const gardenPaint = (room, main = room) => {
  const surface = room.floor || main.floor;
  if (surface?.is === "photo") return null;
  return validPaint(room.ground_colour) ? room.ground_colour
    : !room.floor && validPaint(main.ground_colour) ? main.ground_colour : null;
};
