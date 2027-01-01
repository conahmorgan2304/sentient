/* The house view's machines, and what stands in a garden: how each is drawn, and what it does while it is working.
 *
 * It is furniture like the rest (see sentient-dashboard-house-furniture.js): kind: its name, how big a new one is, and its blocks for
 * a floor w across and d deep, its front facing down the plan. `kit` is what furniture is built from. A block with `drop` slopes: its
 * front edge is that much lower than its back. With `flat` its
 * underside stays level. One with `side` 1 or 3 is a dial that looks sideways: a wheel.
 */
import {NEW_OUTDOORS} from "./sentient-dashboard-house-decor.js";
export const INDOORS = ["dishwasher", "oven", "hood", "mixer", "winecooler", "fireplace", "stove", "boiler", "aircon", "dehumidifier", "hoover", "console", "cinema", "panel", "rack", "battery", "softener", "smoke", "leak", "electricmeter", "watermeter", "printer", "router", "walltablet", "wallspeaker"];
export const OUTDOORS = ["gardenlight", "mower", "solar", "car", "motorbike", "bicycle", "pergola", "veg", "woodfence", "picket", "gardenbench", "hutch", "stonewall", "flowerplanter", "wheeliebin", "trampoline", "gardenswing", "metalrail", "hedge", "greenhouse", "picnictable", "barbecue", "rotaryline", "sunlounger", "waterbutt", "gardentree", "parasol", "gardenstorage", "compostbin", "wheelbarrow", "trellisarch", "birdbath", "birdtable", "hosereel", "gardenslide", "weatherstation", "mailbox", "shrub", ...NEW_OUTDOORS];
/* these look after themselves: on is how they should be, so they are never "left on" and nothing asks for them to be switched off */
export const STEADY = ["smoke", "leak", "rack", "panel", "battery", "softener", "solar", "boiler", "mower", "car", "fridge", "electricmeter", "watermeter", "printer", "router", "walltablet", "weatherstation", "mailbox"];
/* the ones that make a flame or real heat: a tap can put one out, never light it */
export const BURNS = ["cooker", "oven", "fireplace", "stove"];

export function machines({box, bit, tin, dial, split, legs, body, STUFF:{OAK, DARK, CLOTH, LINEN, QUILT, WHITE, STEEL, GLASS, LEAF, CLAY, BRIGHT, WATER, STONE, RED, GOLD}}) {
  const slab = (x0, z0, x1, z1, back, front, thick, shade, stuff) => Object.assign(bit(x0, back - thick, z0, x1, back, z1, shade, stuff), {drop:back - front});
  const wheel = (x, y, z, r, thick, shade = .8, stuff = GLASS) => [1, 3].map((side) => Object.assign(box(x - thick / 2, y - r, z - r, x + thick / 2, y + r, z + r, shade, stuff), {round:2, bit:1, side}));
  /* a white box on a dark plinth, with a door and a handle along its top */
  const front = (w, d, stuff = WHITE) => [body(box(0, .04, 0, w, .86, d - .03, 1, stuff)), bit(.03, 0, .03, w - .03, .04, d - .08, .5, GLASS), body(bit(-.002, .86, 0, w + .002, .875, d - .01, 1.1, stuff))];
  const glow = (x, y, z, stuff = BRIGHT, w = .03) => bit(x - w / 2, y, z, x + w / 2, y + .014, z + .004, 1.6, stuff);
  return {
    dishwasher:["Dishwasher", .6, .6, (w, d) => [...front(w, d), body(bit(.012, .09, d - .03, w - .012, .72, d - .012, 1.12, WHITE)), bit(.012, .735, d - .03, w - .012, .85, d - .016, 1.1, STEEL), bit(w * .22, .68, d - .012, w * .78, .7, d + .018, 1.5, STEEL),
      ...[.6, .68, .76, .84].map((x) => dial(w * x, .79, .012, d - .016, d - .008, 1.5, WHITE)), bit(w * .1, .77, d - .016, w * .34, .815, d - .011, 1.1, GLASS), glow(w * .16, .786, d - .011)]],
    oven:["Oven", .6, .6, (w, d) => [box(0, .03, 0, w, 1.42, d - .03, .85, WHITE), bit(.02, 0, .03, w - .02, .03, d - .07, .5, GLASS), bit(.015, .05, d - .03, w - .015, .56, d - .012, 1.05, WHITE), bit(w * .3, .5, d - .012, w * .7, .515, d + .014, 1.5, STEEL),
      box(.02, .6, d - .03, w - .02, 1.18, d - .008, 1, GLASS), bit(.07, .67, d - .008, w - .07, .98, d - .004, .8, CLAY), bit(.06, 1.02, d - .008, w - .06, 1.04, d + .028, 1.6, STEEL), dial(w * .2, 1.115, .026, d - .008, d + .014, 1.3, STEEL), dial(w * .8, 1.115, .026, d - .008, d + .014, 1.3, STEEL),
      bit(w * .36, 1.09, d - .008, w * .64, 1.14, d - .003, 1.1, DARK), glow(w * .5, 1.108, d - .003, GOLD, w * .16), bit(.015, 1.2, d - .03, w - .015, 1.4, d - .012, 1.05, WHITE)]],
    hood:["Cooker hood", .6, .5, (w, d) => [box(0, 1.2, 0, w, 1.27, d, 1.15, STEEL), bit(w * .06, 1.195, d * .1, w * .94, 1.2, d * .92, .6, GLASS), slab(w * .06, .02, w * .94, d * .94, 1.42, 1.27, .02, 1.2, STEEL), box(w * .34, 1.27, 0, w * .66, 1.6, d * .42, 1.05, STEEL),
      ...[.4, .5, .6].map((x) => dial(w * x, 1.235, .012, d, d + .008, 1.5, WHITE))]],
    mixer:["Food processor", .24, .32, (w, d) => [bit(0, 0, 0, w, .1, d, 1.1, WHITE), bit(w * .3, .1, .01, w * .7, .3, d * .3, 1.05, WHITE), bit(w * .24, .27, .01, w * .76, .36, d * .86, 1.15, WHITE), tin(w / 2, d * .62, Math.min(w, d) * .36, .1, .2, 1.4, STEEL, 1.18), tin(w / 2, d * .62, Math.min(w, d) * .4, .2, .206, .6, STEEL),
      tin(w / 2, d * .62, .014, .2, .28, 1.3, STEEL), dial(w / 2, .05, .022, d, d + .014, 1.4, STEEL), glow(w * .8, .05, d)]],
    winecooler:["Wine cooler", .6, .58, (w, d) => [body(box(0, .03, 0, w, .86, d - .03, .9, GLASS)), bit(.03, 0, .03, w - .03, .03, d - .08, .4, GLASS), bit(.02, .06, d - .03, w - .02, .84, d - .02, .9, DARK),
      ...[.14, .28, .42, .56, .7].flatMap((y, i) => [bit(.05, y - .03, d - .02, w - .05, y - .02, d - .012, 1.2, OAK), ...split(.07, w - .07, .1, (a, b, j) => dial((a + b) / 2, y + .025, Math.min(.034, (b - a) * .42), d - .02, d - .006, 1.1, [RED, LEAF, GOLD, CLAY][(i * 3 + j) % 4]))]),
      ...[[0, .02], [w - .02, w]].map(([a, b]) => bit(a, .05, d - .03, b, .85, d - .004, 1.4, STEEL)), bit(0, .83, d - .03, w, .855, d - .004, 1.4, STEEL), bit(w * .9, .3, d - .004, w * .93, .6, d + .026, 1.6, STEEL), body(bit(-.002, .86, 0, w + .002, .875, d, 1.1, GLASS))]],
    fireplace:["Fireplace", 1.3, .4, (w, d) => {
      const side = w * .17, z = d * .82;
      return [box(0, 0, 0, side, .92, z, 1, STONE), box(w - side, 0, 0, w, .92, z, 1, STONE), box(side, .72, 0, w - side, .92, z, 1, STONE), body(box(-.04, .92, 0, w + .04, .99, d, 1.15, OAK)), bit(side, 0, 0, w - side, .72, .04, .5, GLASS), bit(-.02, 0, z, w + .02, .035, d + .05, .9, STONE),
        ...[.36, .5, .64].map((x) => bit(w * x - .014, .035, z * .35, w * x + .014, .1, z * .9, .8, GLASS)), bit(w * .3, .1, z * .42, w * .7, .17, z * .58, 1, OAK), bit(w * .34, .1, z * .64, w * .66, .16, z * .8, .85, DARK), bit(w * .38, .17, z * .5, w * .6, .23, z * .66, 1.1, OAK),
        ...split(.03, side - .02, .2, (a, b) => [.12, .38, .64].map((y) => bit(a, y, z, b, y + .2, z + .006, 1.15, STONE))), tin(w * .12, d * .5, .045, .99, 1.13, 1, CLAY, 1.2), bit(w * .4, .99, d * .2, w * .62, 1.24, d * .26, 1, GOLD), bit(w * .42, 1.01, d * .26, w * .6, 1.22, d * .265, 1, WATER)];
    }],
    stove:["Pellet stove", .56, .56, (w, d) => [body(box(.02, .06, .02, w - .02, .98, d - .03, .9, GLASS)), ...legs(w, d, .06, .05, .8, GLASS, .04), bit(0, .98, 0, w, 1.01, d, 1.2, STEEL), bit(w * .14, .4, d - .03, w * .86, .84, d - .012, 1.3, STEEL), bit(w * .2, .45, d - .012, w * .8, .79, d - .006, .8, CLAY), bit(w * .88, .52, d - .012, w * .92, .7, d + .024, 1.6, STEEL),
      ...[.14, .2, .26].map((y) => bit(w * .2, y, d - .03, w * .8, y + .02, d - .022, 1.4, STEEL)), tin(w / 2, d * .26, .055, 1.01, 1.6, 1.1, GLASS), tin(w / 2, d * .26, .066, 1.2, 1.225, 1.3, STEEL), bit(w * .6, 1.01, d * .5, w * .88, 1.02, d * .72, 1.2, DARK), glow(w * .74, 1.02, d * .6, GOLD, .08)]],
    boiler:["Water heater", .52, .52, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r * .8, 0, .06, .7, GLASS), tin(w / 2, d / 2, r, .06, 1.28, 1.1, WHITE), tin(w / 2, d / 2, r * .98, 1.28, 1.34, 1.2, WHITE, .7), ...[.24, 1.12].map((y) => tin(w / 2, d / 2, r * 1.012, y, y + .02, .9, STEEL)),
      bit(w / 2 - .08, .55, d - .03, w / 2 + .08, .8, d + .012, 1, GLASS), glow(w / 2, .72, d + .012, BRIGHT, .09), dial(w / 2, .62, .026, d + .012, d + .03, 1.4, STEEL), tin(w * .34, d / 2, .022, 1.32, 1.6, 1.2, CLAY), tin(w * .66, d / 2, .022, 1.32, 1.6, 1.2, CLAY)]; }],
    aircon:["Air conditioner", .9, .24, (w, d) => [box(0, .86, 0, w, 1.14, d * .86, 1.15, WHITE), bit(.01, .9, d * .86, w - .01, 1.13, d, 1.2, WHITE), bit(.04, .862, d * .5, w - .04, .885, d * .98, .5, GLASS), bit(.05, .885, d, w - .05, .892, d + .01, .8, STEEL), bit(w * .8, 1.03, d, w * .93, 1.07, d + .003, 1, GLASS), glow(w * .865, 1.043, d + .003, BRIGHT, .05),
      ...split(.05, w - .05, .2, (a, b) => bit(a, 1.14, .04, b, 1.146, d * .75, .7, STEEL))]],
    dehumidifier:["Dehumidifier", .36, .26, (w, d) => [box(0, .03, 0, w, .58, d - .01, 1.1, WHITE), bit(.02, 0, .02, w - .02, .03, d - .03, .5, GLASS), bit(.02, .04, d - .01, w - .02, .2, d, 1, STEEL), bit(.05, .07, d, w - .05, .17, d + .003, 1.2, WATER), ...[.26, .31, .36, .41, .46].map((y) => bit(.04, y, d - .01, w - .04, y + .022, d, .7, GLASS)),
      bit(.02, .58, .02, w - .02, .595, d - .03, 1.2, STEEL), ...[.08, .11, .14].map((z) => bit(.05, .595, z, w - .05, .6, z + .012, .6, GLASS)), glow(w * .8, .53, d, BRIGHT, .04)]],
    hoover:["Vacuum cleaner", .3, .34, (w, d) => [bit(0, 0, d * .62, w, .07, d, 1, GLASS), bit(w * .06, .07, d * .7, w * .94, .085, d * .96, 1.1, RED), bit(w * .46, .05, d * .5, w * .54, .8, d * .58, 1.3, STEEL), tin(w / 2, d * .4, .062, .5, .8, 1, WATER), tin(w / 2, d * .4, .066, .78, .86, 1, RED), bit(w * .38, .84, d * .3, w * .62, .92, d * .62, .9, GLASS), bit(w * .45, .9, d * .1, w * .55, 1.08, d * .2, .9, GLASS),
      bit(w * .45, 1.04, d * .1, w * .55, 1.1, d * .5, .9, GLASS), bit(w * .3, .78, 0, w * .7, .98, .03, 1.1, WHITE)]],
    console:["Games console", .3, .26, (w, d) => [bit(.02, 0, .02, w - .02, .012, d - .02, .5, GLASS), body(bit(0, .012, 0, w, .032, d, 1.25, WHITE)), bit(.012, .032, .01, w - .012, .062, d - .008, 1, GLASS), body(bit(0, .062, 0, w, .08, d, 1.25, WHITE)), glow(w * .5, .044, d - .008, BRIGHT, w * .7), bit(w * .56, .08, d * .3, w * .92, .1, d * .62, 1.2, WHITE), tin(w * .66, d * .46, .016, .1, .115, 1, GLASS), tin(w * .82, d * .46, .016, .1, .115, 1, GLASS)]],
    cinema:["Home cinema", 2.4, .45, (w, d) => [...[[0, .2], [w - .2, w]].flatMap(([a, b]) => [box(a, .02, d * .2, b, 1.02, d * .85, .9, GLASS), ...[[.76, .055], [.56, .072], [.32, .072]].map(([y, r]) => dial((a + b) / 2, y, r, d * .85, d * .85 + .012, 1.4, STEEL)), ...[[.76, .032], [.56, .045], [.32, .045]].map(([y, r]) => dial((a + b) / 2, y, r, d * .85 + .012, d * .85 + .016, .8, GLASS))]),
      box(.26, .34, d * .28, w - .26, 1.42, d * .28 + .03, 1, GLASS), bit(.29, .37, d * .28 + .03, w - .29, 1.39, d * .28 + .036, 1.15, LINEN), box(.3, .04, d * .2, w - .3, .24, d * .8, .9, DARK), bit(.28, .24, d * .16, w - .28, .27, d * .84, 1.1, OAK), bit(w * .36, .27, d * .5, w * .64, .33, d * .7, 1, GLASS), ...[.3, w - .36].map((x) => bit(x, .04, d * .28, x + .06, .5, d * .3, 1, GLASS))]],
    panel:["Control panel", .3, .05, (w, d) => [bit(0, .84, 0, w, 1.04, d * .6, 1.2, STEEL), bit(.008, .848, d * .6, w - .008, 1.032, d * .7, 1, GLASS), bit(w * .06, .99, d * .7, w * .5, 1.012, d * .74, 1.5, BRIGHT), ...[0, 1, 2].flatMap((i) => [0, 1].map((j) => bit(w * (.06 + i * .3), .87 + j * .055, d * .7, w * (.06 + i * .3) + w * .25, .912 + j * .055, d * .74, 1, i === 1 && !j ? GOLD : WATER)))]],
    walltablet:["Wall tablet", .4, .045, (w, d) => [bit(0, .82, 0, w, 1.1, d * .7, .9, GLASS), bit(.012, .832, d * .7, w - .012, 1.088, d * .82, .6, DARK), bit(w * .08, 1.04, d * .82, w * .46, 1.064, d * .86, 1.5, BRIGHT),
      ...[0, 1, 2].map((i) => bit(w * (.08 + i * .29), .865, d * .82, w * (.08 + i * .29) + w * .25, .93, d * .86, 1.1, WATER)), dial(w * .72, .995, w * .085, d * .82, d * .86, 1.6, BRIGHT), dial(w * .72, .995, w * .05, d * .86, d * .88, 1, GLASS)]],
    wallspeaker:["Wall speaker", .14, .07, (w, d) => { const r = Math.min(w, .22) / 2; return [dial(w / 2, .98, r, 0, d * .72, .9, CLOTH), dial(w / 2, .98, r * .86, d * .72, d * .9, .6, GLASS), dial(w / 2, .98, r * .6, d * .9, d, .9, DARK), bit(w / 2 - r * .35, .98 - r * .9, d * .9, w / 2 + r * .35, .98 - r * .74, d * 1.04, 1.6, BRIGHT)]; }],
    rack:["Server rack", .6, .6, (w, d) => [box(0, .05, 0, w, 1.3, d - .02, .9, GLASS), bit(.03, 0, .03, w - .03, .05, d - .06, .5, GLASS), ...[[.1, .16], [.28, .1], [.4, .1], [.53, .2], [.76, .06], [.84, .06], [.93, .16], [1.12, .12]].flatMap(([y, h], i) => [bit(.045, y, d - .02, w - .045, y + h, d - .006, 1, i % 3 ? STEEL : DARK),
      ...[0, 1, 2, 3].filter((j) => (i + j) % 3).map((j) => bit(.08 + j * .05, y + h / 2 - .008, d - .006, .1 + j * .05, y + h / 2 + .008, d - .002, 1.6, j % 2 ? BRIGHT : LEAF))]), ...[0, w - .035].map((x) => bit(x, .06, d - .02, x + .035, 1.29, d, 1.2, STEEL)), bit(.04, 1.3, .06, w - .04, 1.312, d - .08, .7, STEEL)]],
    battery:["Home battery", .62, .17, (w, d) => [box(0, .12, 0, w, 1.06, d, 1.2, WHITE), bit(-.004, 1.06, 0, w + .004, 1.075, d + .004, 1.1, STEEL), bit(w * .47, .3, d, w * .53, .9, d + .004, .7, GLASS), bit(w * .47, .3, d + .004, w * .53, .66, d + .007, 1.5, BRIGHT), bit(w * .2, 1.075, d * .3, w * .28, 1.4, d * .6, 1.1, STEEL)]],
    softener:["Water softener", .3, .5, (w, d) => [box(0, 0, 0, w, .74, d, 1.15, WHITE), bit(-.004, .74, d * .34, w + .004, .77, d + .006, 1, WATER), box(0, .74, 0, w, .96, d * .34, 1, GLASS), bit(w * .22, .85, d * .34, w * .78, .92, d * .34 + .004, 1.1, WATER), glow(w * .5, .87, d * .34 + .004, BRIGHT, w * .3), bit(w * .2, .2, d, w * .8, .5, d + .003, 1, STEEL),
      ...[.3, .7].map((x) => bit(w * x - .015, .82, -.05, w * x + .015, .85, 0, 1.3, CLAY))]],
    smoke:["Smoke or CO alarm", .15, .06, (w, d) => [dial(w / 2, .95, Math.min(w, .2) / 2, 0, d * .7, 1.2, WHITE), dial(w / 2, .95, Math.min(w, .2) * .34, d * .7, d, 1.3, WHITE), dial(w / 2, .95, .012, d, d + .004, 1.2, RED)]],
    leak:["Leak sensor", .12, .12, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r * .94, 0, .012, .8, STEEL), tin(w / 2, d / 2, r, .012, .034, 1.25, WHITE, .9), tin(w / 2, d / 2, r * .3, .034, .037, 1.5, WATER)]; }],

    electricmeter:["Electricity meter", .25, .14, (w,d)=>[
      body(box(0,.75,0,w,1.12,d*.85,1.15,WHITE)),bit(w*.12,.99,d*.85,w*.88,1.08,d,1,GLASS),
      ...[.2,.5,.8].map(x=>bit(w*x-.018,.78,d*.25,w*x+.018,.86,d,1.2,STEEL)),
      bit(w*.22,1.015,d,w*.78,1.052,d+.005,1.3,WATER)]],
    watermeter:["Water meter", .35, .18, (w,d)=>[
      box(0,.44,d*.38,w,.50,d*.62,1.1,CLAY),tin(w/2,d/2,Math.min(w,d)*.47,.41,.57,1.2,STEEL),
      tin(w/2,d/2,Math.min(w,d)*.37,.57,.59,1.25,WHITE),bit(w*.36,.59,d*.34,w*.64,.60,d*.65,.8,GLASS)]],
    printer:["Printer", .46, .39, (w,d)=>[
      body(box(0,0,0,w,.24,d,1.1,WHITE)),bit(w*.06,.18,d*.05,w*.94,.26,d*.66,.9,GLASS),
      bit(w*.15,.06,d*.94,w*.85,.105,d,1,GLASS),bit(w*.18,.047,d*.8,w*.82,.057,d*1.12,1.2,WHITE),
      bit(w*.7,.255,d*.72,w*.92,.265,d*.9,1.2,STEEL)]],
    router:["Internet router or modem", .27, .19, (w,d)=>[
      body(box(0,0,0,w,.065,d,1.2,WHITE)),...([.13,.87].map(x=>tin(w*x,d*.1,.012,.06,.28,1.1,GLASS))),
      bit(w*.1,.025,d,w*.9,.042,d+.004,.8,GLASS),...[.2,.4,.6,.8].map(x=>glow(w*x,.03,d+.004,STEEL,.012))]],
    weatherstation:["Weather station", .55, .55, (w,d)=>[
      tin(w/2,d/2,.035,0,1.65,1.1,STEEL),bit(w*.1,1.42,d*.46,w*.9,1.47,d*.54,1.2,WHITE),
      ...[.15,.85].map(x=>tin(w*x,d/2,.05,1.45,1.63,1.1,WHITE)),
      tin(w/2,d/2,.04,1.65,1.79,1.2,STEEL),...[0,1,2].map(i=>{const a=i*Math.PI*2/3;return tin(w/2+w*.32*Math.cos(a),d/2+d*.32*Math.sin(a),.055,1.73,1.8,1.1,GLASS)})]],
    mailbox:["Mailbox", .4, .35, (w,d)=>[
      tin(w/2,d/2,.035,0,.81,1.1,STEEL),body(box(0,.8,0,w,1.12,d,1.05,STEEL)),
      bit(w*.08,1.12,0,w*.92,1.16,d,1.2,STEEL),bit(w*.16,1.035,d,w*.84,1.065,d+.004,.8,GLASS),
      bit(w*.4,.96,d,w*.6,.99,d+.005,1.05,WHITE)]],
    shrub:["Shrub", .65, .65, (w,d)=>[
      tin(w/2,d/2,.025,0,.4,.9,OAK),...[[.3,.4,.24,.18,.62],[.7,.5,.24,.17,.65],[.48,.74,.25,.2,.68],[.5,.42,.34,.25,.8]].map(([x,z,r,y0,y1])=>tin(w*x,d*z,Math.min(w,d)*r,y0,y1,1.05,LEAF,.8))]],
    gardenlight:["Garden light", .16, .16, (w, d) => { const r = Math.min(w, d) / 2; return [tin(w / 2, d / 2, r, 0, .03, .9, STONE), tin(w / 2, d / 2, r * .5, .03, .5, 1.1, GLASS), tin(w / 2, d / 2, r * .62, .5, .64, 1.4, LINEN), tin(w / 2, d / 2, r * 1.05, .64, .68, 1.1, GLASS, .5)]; }],
    mower:["Robot mower", .56, .8, (w, d) => { const z = d * .56; return [bit(.02, 0, 0, w - .02, .02, d * .5, .8, GLASS), bit(w * .2, .02, 0, w * .8, .3, .07, 1, GLASS), glow(w / 2, .24, .07, BRIGHT, w * .3), box(w * .1, .06, d * .16, w * .9, .2, d - .04, 1, STONE), slab(w * .16, d * .2, w * .84, d * .92, .3, .2, .1, 1.15, WHITE), bit(w * .3, .27, z * .7, w * .7, .286, z, 1.1, RED),
      ...wheel(w * .09, .11, d * .3, .11, .06), ...wheel(w * .91, .11, d * .3, .11, .06), ...wheel(w * .16, .05, d * .88, .05, .04), ...wheel(w * .84, .05, d * .88, .05, .04)]; }],
    solar:["Solar panels", 2, 1.1, (w, d, tilt) => { const low = .28, back = Number.isFinite(tilt) ? low + d * Math.tan(tilt*Math.PI/180) : .95, at = (z) => back - (back - low) * z / d; return [slab(0, 0, w, d, back, low, .035, 1.3, STEEL),
      ...split(.02, w - .02, 1, (a, b) => split(0, 1, .25, (p, q) => split(a, b, .32, (x0, x1) => { const z0 = .03 + p * (d - .06), z1 = .03 + q * (d - .06); return slab(x0, z0, x1, z1, at(z0) + .008, at(z1) + .008, .006, 1.15, QUILT); }))),
      ...[.1, w / 2 - .02, w - .14].flatMap((x) => [bit(x, 0, .06, x + .04, at(.06) - .035, .1, 1.1, STEEL), bit(x, 0, d - .14, x + .04, at(d - .14) - .035, d - .1, 1.1, STEEL), bit(x, .02, .1, x + .04, .05, d - .14, .9, STEEL)])]; }],
    car:["Car", 1.8, 4.2, (w, d) => {
      const r = .32, tyre = .2, wedge = (z0, z1, back, fore, shade, stuff, in_ = .1) => Object.assign(bit(in_, .8, z0 * d, w - in_, back, z1 * d, shade, stuff), {drop:back - fore, flat:1});
      return [box(.02, .24, .04, w - .02, .72, d - .04, 1.1, STEEL), wedge(.68, .985, .92, .8, 1.15, STEEL, .06), bit(.05, .72, .06, w - .05, .8, d * .985, 1.05, STEEL), bit(.06, .8, .06, w - .06, .92, d * .68, 1.1, STEEL),
        wedge(.03, .13, .94, 1.36, 1.2, GLASS, .15), box(.14, .92, d * .13, w - .14, 1.38, d * .54, .9, GLASS), wedge(.54, .7, 1.38, .92, 1.1, WATER, .15), bit(.12, 1.38, d * .115, w - .12, 1.42, d * .555, 1.15, STEEL),
        ...[.22, .37, .53].flatMap((z) => [.125, w - .14].map((x) => bit(x, .92, d * z, x + .015, 1.38, d * z + .05, 1.1, STEEL))), ...[0, w - .03].flatMap((x) => [.3, .46].map((z) => bit(x, .66, d * z, x + .03, .685, d * z + .14, 1.6, STEEL))),
        ...[-.055, w - .055].map((x) => bit(x, .9, d * .55, x + .11, 1, d * .58, 1.1, STEEL)), ...[.12, w - .46].flatMap((x) => [bit(x, .56, d - .045, x + .34, .66, d - .025, 1.7, LINEN), bit(x, .58, .025, x + .34, .7, .045, 1.5, RED)]),
        bit(w * .28, .32, d - .045, w * .72, .5, d - .03, .7, GLASS), bit(w * .36, .4, .03, w * .64, .5, .045, 1.3, WHITE), ...[d * .19, d * .81].flatMap((z) => [.06, w - .06].flatMap((x) => [...wheel(x, r, z, r, tyre), ...wheel(x, r, z, r * .62, tyre + .012, 1.4, STEEL)]))];
    }],
    motorbike:["Motorbike", .7, 2, (w, d) => { const m = w / 2, r = .3; return [...wheel(m, r, r + .02, r, .14), ...wheel(m, r, r + .02, r * .55, .152, 1.4, STEEL), ...wheel(m, r, d - r - .02, r, .11), ...wheel(m, r, d - r - .02, r * .55, .122, 1.4, STEEL), box(m - .13, .26, d * .32, m + .13, .56, d * .62, .9, STEEL), slab(m - .13, d * .46, m + .13, d * .72, .82, .7, .2, 1.1, RED),
      bit(m - .13, .68, d * .1, m + .13, .76, d * .47, 1, GLASS), slab(m - .03, d * .68, m + .03, d - r - .02, .9, .32, .06, 1.3, STEEL), bit(.02, .92, d * .69, w - .02, .95, d * .72, 1, GLASS), dial(m, .8, .085, d * .73, d * .78, 1.6, LINEN), bit(m + .13, .22, .08, m + .2, .3, d * .5, 1.4, STEEL)]; }],
    bicycle:["Bicycle", .5, 1.7, (w, d) => { const m = w / 2; return [bit(m - .06, .84, d * .28, m + .06, .88, d * .42, 1, GLASS), bit(.02, .96, d * .72, w - .02, .98, d * .74, 1.2, GLASS), bit(m - .012, .5, d * .33, m + .012, .84, d * .36, 1.3, STEEL), bit(m - .012, .7, d * .72, m + .012, .96, d * .74, 1.3, STEEL), ...wheel(m, .33, d * .45, .07, .05, 1.2, STEEL)]; }],
    pergola:["Pergola", 3, 2.4, (w, d) => { const y = 1.86; return [...[[.08, .1], [w - .18, .1], [.08, d - .2], [w - .18, d - .2]].map(([x, z]) => box(x, 0, z, x + .1, y, z + .1, 1, OAK)), box(-.05, y, .1, w + .05, y + .1, .2, 1.1, OAK), box(-.05, y, d - .2, w + .05, y + .1, d - .1, 1.1, OAK),
      ...split(.05, w - .05, .38, (a, b) => bit((a + b) / 2 - .03, y + .1, -.05, (a + b) / 2 + .03, y + .18, d + .05, 1.2, OAK)), ...[.2, .55, .85].map((u, i) => tin(.13, .15, .09 + i * .02, u * y, u * y + .3, 1 + i * .1, LEAF, .7))]; }],
    woodfence:["Wooden fence", 1.8, .14, (w, d) => {
      const n = Math.max(2, Math.min(16, Math.round(w / .16))), post = Math.min(w * .09, .09);
      return [box(0, 0, 0, post, 1.5, d, .85, OAK), box(w - post, 0, 0, w, 1.5, d, .85, OAK),
        ...[.35, 1.16].map((y) => bit(post, y, 0, w - post, y + .09, d * .5, .8, DARK)),
        ...Array.from({length:n}, (_, i) => bit(w * (i + .02) / n, .06, d * .5, w * (i + .98) / n, 1.42, d, i % 2 ? 1 : 1.12, OAK))];
    }],
    picket:["Picket fence", 1.8, .14, (w, d) => {
      const n = Math.max(2, Math.min(16, Math.round(w / .16)));
      return [...[.25, .67].map((y) => bit(0, y, 0, w, y + .06, d * .5, 1, WHITE)),
        ...Array.from({length:n}, (_, i) => bit(w * (i + .2) / n, .05, d * .5, w * (i + .8) / n, .84, d, 1.1, WHITE))];
    }],
    gardenbench:["Garden bench", 1.3, .58, (w, d) => [
      ...[.1, .82].flatMap((x) => [box(w * x, 0, d * .14, w * (x + .08), .45, d * .23, .85, STEEL),
        box(w * x, 0, d * .8, w * (x + .08), .45, d * .89, .85, STEEL), box(w * x, .44, d * .1, w * (x + .08), .9, d * .2, .9, STEEL)]),
      ...Array.from({length:5}, (_, i) => bit(0, .44, d * (i + .12) / 5, w, .49, d * (i + .96) / 5, 1.1, OAK)),
      ...[.57, .7, .83].map((y) => bit(0, y, d * .1, w, y + .08, d * .19, 1.1, OAK))]],
    hutch:["Rabbit hutch", 1.4, .7, (w, d) => [
      ...legs(w, d, .24, Math.min(w, d) * .08, .85, OAK, Math.min(w, d) * .04),
      box(0, .24, 0, w, .29, d, 1, OAK), box(0, .29, 0, w, .84, d * .05, .85, DARK),
      ...[0, .38, .96].map((x) => box(w * x, .29, 0, w * (x + .04), .84, d, .9, OAK)),
      box(0, .29, d * .95, w * .4, .84, d, 1, OAK),
      ...Array.from({length:7}, (_, i) => bit(w * (.42 + i * .08), .29, d * .96, w * (.43 + i * .08), .84, d, 1.25, STEEL)),
      ...[.45, .64].map((y) => bit(w * .4, y, d * .97, w, y + .015, d, 1.15, STEEL)),
      box(0, .84, 0, w, .93, d, 1, STONE)]],
    stonewall:["Stone wall", 1.8, .25, (w, d) => {
      const n = Math.max(1, Math.min(12, Math.round(w/.3)));
      return [box(0,0,0,w,.82,d,.75,STONE), box(0,.82,0,w,.89,d,1.12,STONE),
        ...Array.from({length:3}, (_,row) => Array.from({length:n}, (_,i) =>
          bit(w*(i+.025)/n,(row+.04)*.27,d*.96,w*(i+.975)/n,(row+.94)*.27,d,1.05+((i+row)%3)*.1,STONE))).flat()];
    }],
    flowerplanter:["Raised flower planter", 1.2, .55, (w,d) => {
      const n = Math.max(1,Math.min(6,Math.round(w/.2))), r = Math.min(d*.15,w/n*.32);
      return [box(0,0,0,w,.4,d,1,CLAY),bit(w*.04,.4,d*.05,w*.96,.43,d*.95,.7,DARK),
        ...Array.from({length:n},(_,i)=>{const x=w*(i+.5)/n,z=d*(i%2?.6:.4);
          return [tin(x,z,r*.72,.43,.6,1.2,LEAF,.65),tin(x,z,r,.57,.68,1.4,i%2?GOLD:RED,.85)];}).flat()];
    }],
    wheeliebin:["Wheelie bin", .56, .68, (w,d) => {
      const r = Math.min(w,d)*.13;
      return [box(w*.07,.12,d*.06,w*.93,.93,d*.94,.9,LEAF),box(0,.93,0,w,.99,d,1.1,LEAF),
        bit(w*.2,.89,d*.94,w*.8,.93,d,1.2,GLASS),...wheel(w*.1,r,d*.13,r,w*.12),...wheel(w*.9,r,d*.13,r,w*.12)];
    }],
    trampoline:["Trampoline", 2.4, 2.4, (w,d) => {
      const cx=w/2,cz=d/2,r=Math.min(w,d)*.47;
      return [tin(cx,cz,r,.42,.49,1.1,STEEL),tin(cx,cz,r*.9,.49,.505,.8,GLASS),
        ...Array.from({length:6},(_,i)=>{const a=i*Math.PI/3,x=cx+Math.cos(a)*r*.82,z=cz+Math.sin(a)*r*.82;return tin(x,z,r*.035,0,.42,1.1,STEEL);})];
    }],
    gardenswing:["Garden swing", 1.8, 1.4, (w,d) => [
      ...[.06,.89].flatMap(x=>[box(w*x,0,d*.08,w*(x+.045),1.65,d*.13,1,STEEL),box(w*x,0,d*.86,w*(x+.045),1.65,d*.91,1,STEEL),box(w*x,1.6,d*.08,w*(x+.045),1.67,d*.91,1,STEEL)]),
      box(w*.06,1.59,d*.48,w*.935,1.68,d*.52,1.1,STEEL),
      ...[.28,.7].map(x=>bit(w*x,.53,d*.49,w*(x+.015),1.59,d*.51,1.25,DARK)),
      box(w*.25,.48,d*.4,w*.75,.54,d*.66,1.2,OAK)]],
    metalrail:["Metal rail fence", 1.8, .12, (w,d)=>{
      const n=Math.max(2,Math.min(14,Math.round(w/.13)));
      return [...[.015,.925].map(x=>box(w*x,0,0,w*(x+.06),1.24,d,1.1,STEEL)),
        ...[.24,1.02].map(y=>bit(0,y,d*.25,w,y+.05,d*.75,1,STEEL)),
        ...Array.from({length:n},(_,i)=>bit(w*(i+.36)/n,.08,d*.35,w*(i+.64)/n,1.15,d*.65,1.2,STEEL))];
    }],
    hedge:["Hedge", 2, .7, (w,d)=>{
      const n=Math.max(2,Math.min(10,Math.round(w/.25)));
      return [box(0,0,d*.08,w,.25,d*.92,.8,DARK),box(0,.25,d*.045,w,.98,d*.955,.8,LEAF),
        ...Array.from({length:n},(_,i)=>{const x=w*(i+.5)/n,r=Math.min(w/n*.49,d*.46);return tin(x,d/2,r,.88,1.08+(i%3)*.04,1.05+(i%2)*.12,LEAF,.8);})];
    }],
    greenhouse:["Greenhouse", 1.8, 2.4, (w,d)=>{
      const t=Math.min(w,d)*.025;
      return [box(0,0,0,w,.07,d,.85,STONE),box(0,.07,0,w,1.51,t,.9,WATER),box(0,.07,d-t,w,1.51,d,1.15,WATER),
        box(0,.07,t,t,1.51,d-t,1.1,WATER),box(w-t,.07,t,w,1.51,d-t,1.1,WATER),
        slab(0,0,w,d*.5,1.56,1.92,.045,1.15,WATER),slab(0,d*.5,w,d,1.92,1.56,.045,1.15,WATER),
        ...[0,w-t].flatMap(x=>[Object.assign(box(x,1.51,0,x+t,1.56,d*.5,1.05,WATER),{drop:-.36,flat:1}),Object.assign(box(x,1.51,d*.5,x+t,1.92,d,1.05,WATER),{drop:.36,flat:1})]),
        ...[0,w-t].flatMap(x=>[0,d*.5-t/2,d-t].map(z=>bit(x,.07,z,x+t,1.55,z+t,1.4,STEEL))),
        ...[.33,.66].flatMap(u=>[bit(w*u-t/2,.07,0,w*u+t/2,1.52,t,1.3,STEEL),bit(w*u-t/2,.07,d-t,w*u+t/2,1.52,d,1.3,STEEL)]),
        bit(0,1.92,d*.5-t/2,w,1.955,d*.5+t/2,1.5,STEEL),bit(w*.46,.06,d-t,w*.8,1.38,d,1.25,WATER)];
    }],
    picnictable:["Picnic table", 1.6, 1.4, (w,d)=>[
      ...[.12,.81].flatMap(x=>[box(w*x,0,d*.23,w*(x+.07),.7,d*.29,.9,OAK),box(w*x,0,d*.71,w*(x+.07),.7,d*.77,.9,OAK),
        box(w*x,.39,d*.08,w*(x+.07),.45,d*.92,1,OAK)]),
      ...[.08,.78].flatMap(z=>[box(0,.43,d*z,w,.49,d*(z+.14),1.14,OAK),box(w*.08,0,d*z,w*.16,.43,d*(z+.14),.85,OAK),box(w*.84,0,d*z,w*.92,.43,d*(z+.14),.85,OAK)]),
      ...Array.from({length:4},(_,i)=>box(0,.7,d*(.29+i*.105),w,.76,d*(.385+i*.105),1+(i%2)*.12,OAK))]],
    barbecue:["Barbecue", 1.1, .55, (w,d)=>{
      return [box(w*.16,.76,d*.09,w*.84,.91,d*.83,.8,GLASS),box(w*.19,.91,d*.12,w*.81,1.13,d*.77,1.08,STEEL),
        bit(w*.23,1.13,d*.16,w*.77,1.18,d*.73,1.15,STEEL),bit(w*.31,.98,d*.77,w*.69,1.025,d*.88,1.3,STEEL),
        box(0,.76,d*.12,w*.16,.81,d*.78,1.1,STEEL),box(w*.84,.76,d*.12,w,.81,d*.78,1.1,STEEL),
        ...[.19,.75].flatMap(x=>[box(w*x,0,d*.13,w*(x+.06),.76,d*.24,.85,STEEL),box(w*x,0,d*.68,w*(x+.06),.76,d*.79,.85,STEEL)]),
        box(w*.2,.19,d*.19,w*.8,.23,d*.74,1,STEEL),bit(w*.18,.69,d*.78,w*.82,.76,d*.85,1,GLASS)];
    }],
    rotaryline:["Rotary washing line", 1.8, 1.8, (w,d)=>{
      const r=Math.min(w,d),cx=w/2,cz=d/2;
      return [tin(cx,cz,r*.08,0,.045,1,STEEL),tin(cx,cz,r*.023,.045,1.9,1.15,STEEL),
        box(w*.04,1.7,d*.49,w*.96,1.75,d*.51,1.15,STEEL),box(w*.49,1.7,d*.04,w*.51,1.75,d*.96,1.15,STEEL),
        ...[.12,.25,.38].flatMap((u,i)=>{
          const v=1-u,y=1.745+i*.016,t=.008;
          return [bit(w*u,y,d*u,w*v,y+.012,d*(u+t),1.3,WHITE),bit(w*u,y,d*(v-t),w*v,y+.012,d*v,1.3,WHITE),
            bit(w*u,y,d*(u+t),w*(u+t),y+.012,d*(v-t),1.3,WHITE),bit(w*(v-t),y,d*(u+t),w*v,y+.012,d*(v-t),1.3,WHITE)];
        })];
    }],
    sunlounger:["Sun lounger", .65, 1.9, (w,d)=>[
      ...[.1,.84].flatMap(x=>[box(w*x,0,d*.11,w*(x+.06),.34,d*.17,.85,STEEL),box(w*x,0,d*.82,w*(x+.06),.34,d*.88,.85,STEEL),
        box(w*x,.3,d*.06,w*(x+.06),.36,d*.94,.9,STEEL)]),
      box(w*.05,.34,d*.36,w*.95,.4,d*.96,1.1,CLOTH),slab(w*.05,d*.04,w*.95,d*.38,.78,.4,.06,1.15,CLOTH),
      bit(w*.16,.39,d*.37,w*.84,.435,d*.46,1.25,LINEN),bit(w*.16,.4,d*.84,w*.84,.43,d*.92,1.18,LINEN)]],
    waterbutt:["Water butt", .55, .55, (w,d)=>{
      const r=Math.min(w,d)*.42,cx=w/2,cz=d*.46;
      return [tin(cx,cz,r*.83,0,.09,.9,DARK),tin(cx,cz,r,.09,.86,1,LEAF,.94),
        tin(cx,cz,r*1.04,.86,.92,1.2,LEAF),tin(cx,cz,r*.32,.92,.945,.85,DARK),
        ...[.23,.5,.76].map(y=>tin(cx,cz,r*1.01,y,y+.022,.8,LEAF)),
        bit(w*.43,.14,d*.76,w*.57,.195,d*.94,1.25,STEEL),bit(w*.46,.1,d*.87,w*.54,.165,d*.96,1.15,STEEL)];
    }],
    gardentree:["Ornamental garden tree", 1.55, 1.55, (w,d)=>{
      const r=Math.min(w,d),leaf=(x,z,rad,y0,y1,shade,top)=>tin(w*x,d*z,r*rad,y0,y1,shade,LEAF,top);
      return [tin(w/2,d/2,r*.065,0,1.5,1.05,OAK),
        bit(w*.28,.91,d*.45,w*.52,1.12,d*.55,.9,OAK),bit(w*.48,1.03,d*.45,w*.72,1.23,d*.55,.9,OAK),
        leaf(.49,.5,.28,1.02,1.58,.85,1.2),leaf(.28,.48,.22,1.16,1.68,1.06,.7),leaf(.72,.48,.22,1.15,1.7,1.15,.7),
        leaf(.51,.28,.21,1.24,1.73,1.1,.7),leaf(.5,.72,.21,1.2,1.7,.94,.75),
        leaf(.5,.5,.31,1.48,1.99,1.2,.52)];
    }],
    parasol:["Patio parasol", 1.8, 1.8, (w,d)=>{
      const r=Math.min(w,d),x=w/2,z=d/2;
      return [tin(x,z,r*.13,0,.09,.85,STONE),tin(x,z,r*.035,.09,1.84,1.2,STEEL),
        tin(x,z,r*.05,1.59,1.68,1.2,OAK),
        tin(x,z,r*.48,1.72,1.86,1.15,CLOTH,.77),
        tin(x,z,r*.37,1.86,1.98,1.24,CLOTH,.56),
        tin(x,z,r*.21,1.98,2.075,1.3,LINEN,.15),
        tin(x,z,r*.032,2.075,2.12,1.25,STEEL)];
    }],
    gardenstorage:["Garden storage box", 1.2, .55, (w,d)=>[
      box(w*.05,.025,d*.05,w*.95,.56,d*.95,.9,DARK),
      box(0,.56,0,w,.63,d,1.15,OAK),
      ...[.06,.94].flatMap(x=>[bit(w*(x-.035),.025,d*.035,w*(x+.035),.53,d*.075,.95,OAK),
        bit(w*(x-.035),.025,d*.925,w*(x+.035),.53,d*.965,.95,OAK)]),
      ...[.15,.27,.39,.5].map(y=>bit(w*.07,y,d*.95,w*.93,y+.035,d*.98,1.05,OAK)),
      bit(w*.39,.5,d*.98,w*.61,.55,d,1.25,STEEL)]],
    compostbin:["Compost bin", .75, .75, (w,d)=>[
      box(w*.05,0,d*.05,w*.95,.08,d*.95,.9,DARK),
      box(w*.07,.08,d*.07,w*.93,.85,d*.93,.85,LEAF),
      box(0,.85,0,w,.91,d,1.1,LEAF),
      bit(w*.23,.91,d*.43,w*.77,.945,d*.57,1.05,DARK),
      ...[.22,.35,.48,.61,.74].map(y=>bit(w*.17,y,d*.93,w*.83,y+.032,d*.955,.6,DARK)),
      bit(w*.22,.085,d*.955,w*.78,.385,d*.98,.9,LEAF),
      bit(w*.39,.31,d*.98,w*.61,.345,d,1.2,STEEL)]],
    wheelbarrow:["Wheelbarrow", .62, 1.16, (w,d)=>{
      const r=Math.min(w*.23,d*.16),x=w/2,z=d*.19;
      return [...wheel(x,r,z,r,Math.min(w*.16,d*.1),.92,GLASS),
        ...wheel(x,r,z,r*.42,Math.min(w*.18,d*.11),1.3,STEEL),
        box(w*.18,.26,d*.16,w*.82,.3,d*.66,1,STEEL),
        box(w*.1,.3,d*.15,w*.9,.365,d*.75,1.06,STEEL),
        box(w*.1,.365,d*.15,w*.18,.55,d*.75,1,STEEL),
        box(w*.82,.365,d*.15,w*.9,.55,d*.75,1.15,STEEL),
        box(w*.18,.365,d*.15,w*.82,.55,d*.23,1.08,STEEL),
        box(w*.18,.365,d*.67,w*.82,.55,d*.75,1.08,STEEL),
        ...[.17,.75].flatMap(u=>[box(w*u,0,d*.62,w*(u+.08),.29,d*.7,.8,DARK),
          box(w*u,.27,d*.53,w*(u+.08),.33,d*.97,1.05,OAK)])];
    }],
    trellisarch:["Garden trellis arch", 1.25, .55, (w,d)=>[
      ...[.015,.88].flatMap(x=>[box(w*x,0,d*.04,w*(x+.105),1.52,d*.15,1.05,OAK),
        box(w*x,0,d*.85,w*(x+.105),1.52,d*.96,1.05,OAK),
        ...[.45,.85,1.25].map(y=>bit(w*(x+.015),y,d*.12,w*(x+.09),y+.06,d*.88,1.15,OAK))]),
      box(w*.055,1.46,0,w*.25,1.64,d,1.1,OAK),
      box(w*.75,1.46,0,w*.945,1.64,d,1.1,OAK),
      box(w*.2,1.6,d*.02,w*.38,1.78,d*.98,1.15,OAK),
      box(w*.62,1.6,d*.02,w*.8,1.78,d*.98,1.15,OAK),
      box(w*.33,1.74,d*.04,w*.67,1.88,d*.96,1.2,OAK)]],
    birdbath:["Bird bath", .56, .56, (w,d)=>{
      const x=w/2,z=d/2,r=Math.min(w,d)*.47;
      return [tin(x,z,r*.62,0,.08,.9,STONE),tin(x,z,r*.25,.08,.48,1.05,STONE,.75),
        tin(x,z,r*.36,.48,.52,1.1,STONE),tin(x,z,r*.8,.52,.59,1,STONE,1.25),
        tin(x,z,r,.59,.625,1.15,STONE),tin(x,z,r*.83,.625,.628,1.3,WATER)];
    }],
    birdtable:["Bird table", .56, .56, (w,d)=>[
      box(w*.08,0,d*.43,w*.92,.06,d*.57,1, OAK),box(w*.43,0,d*.08,w*.57,.06,d*.92,1,OAK),
      box(w*.43,.06,d*.43,w*.57,1.18,d*.57,.95,OAK),box(0,1.18,0,w,1.22,d,1.1,OAK),
      ...[.07,.86].flatMap(x=>[bit(w*x,1.22,d*.08,w*(x+.07),1.57,d*.15,1,OAK),
        bit(w*x,1.22,d*.85,w*(x+.07),1.57,d*.92,1,OAK)]),
      box(0,1.56,0,w,1.61,d,.9,DARK),box(w*.08,1.61,d*.19,w*.92,1.68,d*.81,1.15,OAK),
      bit(w*.05,1.22,d*.05,w*.95,1.25,d*.1,1.1,OAK),bit(w*.05,1.22,d*.9,w*.95,1.25,d*.95,1.1,OAK)]],
    hosereel:["Garden hose reel", .54, .43, (w,d)=>{
      const r=Math.min(w*.37,d*.4,.19),x=w/2,z=d*.48,y=.32;
      return [box(w*.045,0,d*.06,w*.13,.06,d*.94,.9,DARK),box(w*.87,0,d*.06,w*.955,.06,d*.94,.9,DARK),
        ...[.08,.85].map(u=>box(w*u,.04,d*.42,w*(u+.07),.52,d*.56,1.1,STEEL)),
        ...wheel(x,y,z,r,w*.54,1.05,LEAF),...wheel(x,y,z,r*1.15,w*.63,.95,DARK),
        ...wheel(x,y,z,r*.29,w*.69,1.3,STEEL),bit(w*.89,y,d*.48,w*.98,y+.05,d*.58,1.15,STEEL),
        bit(w*.94,y+.05,d*.49,w*.98,y+.15,d*.56,1.1,DARK)];
    }],
    gardenslide:["Garden slide", .82, 2.25, (w,d)=>{
      const ledge=.94;
      return [box(w*.17,ledge,d*.01,w*.83,ledge+.06,d*.23,1.2,RED),
        ...[.11,.81].map(x=>box(w*x,0,d*.04,w*(x+.08),ledge+.19,d*.11,.95,STEEL)),
        ...[.18,.38,.58,.78].map(y=>bit(w*.18,y,d*.045,w*.82,y+.045,d*.12,1.1,STEEL)),
        ...[.13,.8].map(x=>box(w*x,0,d*.18,w*(x+.07),ledge,d*.25,.95,STEEL)),
        slab(w*.19,d*.23,w*.81,d*.91,ledge+.04,.12,.045,1.2,RED),
        ...[.14,.81].map(x=>slab(w*x,d*.23,w*(x+.05),d*.91,ledge+.12,.2,.09,1.1,RED)),
        box(w*.15,.075,d*.91,w*.85,.12,d,1.2,RED)];
    }],
    veg:["Vegetable patch", 2, 1.1, (w, d) => [box(0, 0, 0, w, .26, .05, 1, OAK), box(0, 0, d - .05, w, .26, d, 1, OAK), box(0, 0, .05, .05, .26, d - .05, 1, OAK), box(w - .05, 0, .05, w, .26, d - .05, 1, OAK), bit(.05, .1, .05, w - .05, .22, d - .05, .8, DARK),
      ...split(.08, d - .08, .28, (z0, z1, row) => split(.1, w - .1, .3, (x0, x1) => { const x = (x0 + x1) / 2, z = (z0 + z1) / 2; return [[tin(x, z, .1, .22, .32, 1.2, LEAF, .7), tin(x, z, .06, .32, .36, 1.5, LEAF, .5)], [tin(x, z, .012, .22, .72, 1, OAK), tin(x, z, .075, .3, .66, 1, LEAF, .5), tin(x + .05, z + .05, .028, .42, .47, 1.3, RED), tin(x - .04, z + .06, .028, .54, .59, 1.3, RED)], [tin(x, z, .05, .22, .36, 1.35, LEAF, 1.8)]][row % 3]; }))]],
  };
}

/* What a machine does while it is working. The tools are the furniture's own (see perform in the model): p, a point of the piece on the
   floor; L, glowing lines; loop, a ring; wisps, something rising; screen, a lit picture. Returns where its glow is and what colour. */
export function work(piece, {L, p, loop, wisps, screen, w, d, seed}, {CY, ICE, HEED}, k, clock) {
  const cx = w / 2, cz = d / 2, size = Math.min(w, d), warm = [1, .42, .1], fire = [1, .62, .18], blue = [.35, .75, 1], green = [.25, 1, .5], red = [1, .16, .12];
  const frame = (x0, y0, x1, y1, z, c, al, wide = 2.4) => L.path([p(x0, y0, z), p(x1, y0, z), p(x1, y1, z), p(x0, y1, z), p(x0, y0, z)], c, al * k, wide);
  /* flames between two sides, licking up from y */
  const flames = (x0, x1, y, high, z, n) => {
    for (let i = 0; i < n; i++) {
      const x = x0 + (x1 - x0) * (i + .5) / n, tall = high * (.55 + .45 * Math.abs(Math.sin(clock * (2.1 + i * .37) + i * 1.7))) * (1 - .5 * Math.abs((i + .5) / n - .5));
      let last;
      for (let j = 0; j <= 5; j++) {
        const v = j / 5, q = p(x + Math.sin(clock * 5 + i * 2 + v * 4) * .022 * v, y + tall * v, z);
        if (last) L.seg(last, q, v < .5 ? fire : warm, (1 - v * .75) * .95 * k, 4.6 - v * 3);
        last = q;
      }
    }
  };
  const flicker = .8 + .2 * Math.sin(clock * 7 + seed * 9) * Math.sin(clock * 3.1);
  switch (piece.kind) {
    case "mailbox":
      frame(w*.12,.99,w*.88,1.08,d+.008,GOLDEN,.9,4);
      return [p(cx,1.04,d+.04), [.9*k,.6*k,.12*k], 1.5];
    case "fridge":
      return [p(cx,1.39,d+.02), [.1*k,.35*k,.55*k], .7];
    case "dishwasher": {
      frame(.03, .1, w - .03, .7, d + .01, CY, .7);
      for (let i = 0; i < 3; i++) { const u = (clock * .5 + i / 3) % 1; loop(cx, .4, d + .012, size * (.08 + u * .3), 1, blue, (1 - u) * .8 * k, 2.2, 18); }
      const a = clock * 1.6;
      L.seg(p(cx - Math.sin(a) * w * .3, .4 - Math.cos(a) * .2, d + .014), p(cx + Math.sin(a) * w * .3, .4 + Math.cos(a) * .2, d + .014), ICE, .8 * k, 3);
      return [p(cx, .4, d + .2), [0, .36 * k, .5 * k], 1.6];
    }
    case "oven":
      frame(.08, .68, w - .08, .97, d + .004, fire, .9 * flicker, 2.8);
      for (const y of [.71, .94]) L.seg(p(.12, y, d + .006), p(w - .12, y, d + .006), HEED, .8 * k, 3);
      return [p(cx, .8, d + .15), [.5 * k * flicker, .2 * k * flicker, .04 * k], 1.6];
    case "hood":
      for (let i = 0; i < 5; i++) { const u = (clock * .6 + i / 5) % 1, x = w * (.15 + .175 * i); L.seg(p(x, .95 + u * .2, d * .5), p(x + (cx - x) * .3, 1.02 + u * .2, d * .5), ICE, Math.sin(u * Math.PI) * .7 * k, 2); }
      L.seg(p(w * .1, 1.19, d * .5), p(w * .9, 1.19, d * .5), [1, .86, .6], .9 * k, 3.2);
      return [p(cx, 1.05, d * .5), [.4 * k, .32 * k, .2 * k], 1.4];
    case "mixer":
      for (let i = 0; i < 3; i++) loop(cx, .212, d * .62, size * (.12 + .08 * i), 0, ICE, .85 * k, 2.4, 8, clock * (1.9 - i * .3) + i / 3, clock * (1.9 - i * .3) + i / 3 + .45);
      return [p(cx, .3, d * .6), [.05 * k, .3 * k, .34 * k], 1];
    case "winecooler":
      frame(.02, .05, w - .02, .84, d + .002, [.55, .5, 1], .8);
      return [p(cx, .45, d + .12), [.16 * k, .16 * k, .42 * k], 1.5];
    case "fireplace":
      flames(w * .27, w * .73, .1, .5, d * .5, 9);
      wisps(3, .55, .2, w * .12, warm, .4, .5);
      return [p(cx, .35, d + .25), [.72 * k * flicker, .26 * k * flicker, .05 * k], 3];
    case "stove":
      flames(w * .27, w * .73, .47, .28, d + .002, 6);
      frame(w * .19, .44, w * .81, .8, d + .002, fire, .7 * flicker);
      return [p(cx, .6, d + .2), [.62 * k * flicker, .23 * k * flicker, .04 * k], 2.4];
    case "boiler":
      for (let i = 0; i < 4; i++) { const u = (clock * .22 + i / 4) % 1; loop(cx, .12 + u * 1.1, cz, size * .52, 0, u < .4 ? warm : [1, .7, .4], Math.sin(u * Math.PI) * .8 * k, 2.6, 22); }
      return [p(cx, .7, d + .05), [.42 * k, .15 * k, .04 * k], 1.8];
    case "aircon":
      for (let i = 0; i < 7; i++) {   // what it blows falls away from the wall
        const u = (clock * .45 + i * .29) % 1, x = w * (.1 + i * .133);
        let last;
        for (let j = 0; j <= 4; j++) { const v = u * .7 + j * .075, q = p(x + Math.sin(v * 8 + i) * .02, .87 - v * v * .5, d + .02 + v * .95); if (last) L.seg(last, q, blue, Math.sin(Math.min(1, v) * Math.PI) * .85 * k, 2.4); last = q; }
      }
      L.seg(p(.05, .88, d + .01), p(w - .05, .88, d + .01), CY, .9 * k, 2.8);
      return [p(cx, .75, d + .35), [.02 * k, .3 * k, .48 * k], 2.2];
    case "dehumidifier":
      for (let i = 0; i < 4; i++) { const u = (clock * .5 + i / 4) % 1, x = w * (.2 + .2 * i); L.seg(p(x, .5 - u * .3, d + .01), p(x, .46 - u * .3, d + .01), blue, Math.sin(u * Math.PI) * .95 * k, 3.2); }
      wisps(4, .6, .35, w * .2, ICE, .45, .4);
      return [p(cx, .3, d + .1), [0, .28 * k, .45 * k], 1.4];
    case "hoover":
      L.seg(p(.02, .03, d + .01), p(w - .02, .03, d + .01), ICE, .9 * k, 3);
      for (let i = 0; i < 3; i++) { const u = 1 - (clock * .7 + i / 3) % 1; loop(cx, .03, d, w * (.3 + u * .8), 0, CY, (1 - u) * .7 * k, 2, 14, -.25, .25); }
      return [p(cx, .1, d + .1), [0, .3 * k, .36 * k], 1.2];
    case "console":
      L.seg(p(w * .08, .046, d), p(w * .92, .046, d), CY, (.7 + .3 * Math.sin(clock * 1.6)) * k, 3.4);
      loop(w * .74, .11, d * .46, size * .24, 0, [.6, .45, 1], (.5 + .4 * Math.sin(clock * 2.4)) * k, 2.2, 16);
      return [p(cx, .1, d + .05), [.1 * k, .26 * k, .5 * k], 1.1];
    case "cinema": {
      const z = d * .28 + .05, f = .8 + .2 * Math.sin(clock * 2.3 + seed * 9) * Math.sin(clock * 1.1);
      screen.put([p(.3, .38, z), p(w - .3, .38, z), p(w - .3, 1.38, z), p(.3, 1.38, z)], seed);
      frame(.26, .34, w - .26, 1.42, z, CY, .9);
      for (const x of [.1, w - .1]) for (let i = 0; i < 2; i++) { const u = (clock * .9 + i / 2) % 1; loop(x, .56, d * .85 + .03 + u * .25, .06 + u * .1, 1, [.55, .45, 1], (1 - u) * .7 * k, 2, 14); }
      screen.put([p(w * .1, .03, d + .02), p(w * .9, .03, d + .02), p(w * 1.2, .03, d + 2.2), p(-w * .2, .03, d + 2.2)], -1 - seed);
      return [p(cx, .85, d + .4), [.06 * k * f, .52 * k * f, .66 * k * f], 4];
    }
    case "panel":
      frame(0, .84, w, 1.04, d * .8, CY, .9);
      return [p(cx, .94, d + .1), [0, .3 * k, .36 * k], .9];
    case "walltablet":
      frame(0, .82, w, 1.1, d, CY, .9);
      return [p(cx, .96, d + .1), [0, .3 * k, .36 * k], .9];
    case "rack":
      for (let i = 0; i < 12; i++) { const on = Math.sin(clock * (1.7 + i % 5 * .8) + i * 2.4) > -.2; if (on) L.seg(p(.08 + i * 5 % 4 * .05, .15 + i * .092, d + .004), p(.1 + i * 5 % 4 * .05, .15 + i * .092, d + .004), i % 3 ? CY : green, k, 3.6); }
      return [p(cx, .7, d + .12), [0, .24 * k, .28 * k], 1.4];
    case "battery": {
      const u = clock * .5 % 1;
      L.seg(p(cx, .3, d + .01), p(cx, .9, d + .01), green, .55 * k, 4);
      L.seg(p(cx, .3 + u * .5, d + .012), p(cx, .4 + u * .5, d + .012), ICE, Math.sin(u * Math.PI) * k, 5);
      return [p(cx, .6, d + .1), [.04 * k, .4 * k, .2 * k], 1.4];
    }
    case "softener":
      for (let i = 0; i < 3; i++) { const u = (clock * .4 + i / 3) % 1; loop(cx, .1 + u * .55, d + .01, w * .12, 1, blue, Math.sin(u * Math.PI) * .8 * k, 2, 12); }
      return [p(cx, .4, d + .1), [0, .24 * k, .4 * k], 1.2];
    case "smoke":   // it is sounding
      for (let i = 0; i < 3; i++) { const u = (clock * .9 + i / 3) % 1; loop(cx, .95, d + .02, .07 + u * .5, 1, red, (1 - u) * k, 3.4, 26); }
      return [p(cx, .95, d + .1), [.9 * k * flicker, .08 * k, .04 * k], 2.6];
    case "leak":   // it is wet
      for (let i = 0; i < 3; i++) { const u = (clock * .5 + i / 3) % 1; loop(cx, .02, cz, .06 + u * .7, 0, blue, (1 - u) * k, 3, 28); }
      return [p(cx, .08, cz), [.02 * k, .4 * k, .8 * k], 2];
    case "gardenlight":
      loop(cx, .57, cz, size * .36, 0, [1, .85, .6], .9 * k, 3, 14);
      return [p(cx, .5, cz), [.5 * k, .38 * k, .2 * k], 2];
    case "mower":
      for (let i = 0; i < 2; i++) loop(cx, .03, d * .55, w * .34, 0, green, .8 * k, 2.4, 8, clock * 1.8 + i / 2, clock * 1.8 + i / 2 + .3);
      L.seg(p(cx - w * .15, .25, .08), p(cx + w * .15, .25, .08), green, (.6 + .4 * Math.sin(clock * 3)) * k, 3);
      return [p(cx, .15, d * .6), [.06 * k, .42 * k, .14 * k], 1.7];
    case "solar": {
      const u = clock * .3 % 1, rise=Number.isFinite(piece.tilt)?d*Math.tan(piece.tilt*Math.PI/180):.67, y = (z) => .30 + rise * (1-z/d);
      for (let i = 0; i < 2; i++) { const z = d * ((u + i / 2) % 1); L.seg(p(.02, y(z), z), p(w - .02, y(z), z), GOLDEN, Math.sin((u + i / 2) % 1 * Math.PI) * .9 * k, 3); }
      L.path([p(0, y(0), 0), p(w, y(0), 0), p(w, y(d), d), p(0, y(d), d), p(0, y(0), 0)], GOLDEN, .6 * k, 2);
      return [p(cx, .7, d * .7), [.42 * k, .3 * k, .08 * k], 2.6];
    }
    case "car": {   // charging: light running along its sill to the battery
      for (const x of [.03, w - .03]) for (let i = 0; i < 3; i++) { const u = (clock * .35 + i / 3) % 1; L.seg(p(x, .26, d * (.12 + u * .62)), p(x, .26, d * (.2 + u * .62)), green, Math.sin(u * Math.PI) * k, 4); }
      return [p(cx, .2, d / 2), [.04 * k, .42 * k, .2 * k], 3];
    }
  }
  return null;
}
const GOLDEN = [1, .78, .25];

/* What is drawn of a bicycle: its wheels and its frame, as lines. */
export function sketch({kind}, {w, d}, L) {
  if (kind !== "bicycle") return;
  const m = w / 2, r = Math.min(.33, d * .2), back = r + .01, fore = d - r - .01, hub = [m, r, d * .45], seat = [m, .7, d * .35], head = [m, .72, d * .73];
  for (const z of [back, fore]) for (let i = 0; i < 18; i++) {
    const p = (k, R = r) => [m, r + Math.cos(k / 18 * 6.2832) * R, z + Math.sin(k / 18 * 6.2832) * R];
    L(p(i), p(i + 1), .8, 2.4);
    if (i % 3 === 0) L([m, r, z], p(i), .16, 1.2);
  }
  for (const [a, b] of [[[m, r, back], hub], [[m, r, back], seat], [hub, seat], [hub, head], [seat, head], [head, [m, r, fore]]]) L(a, b, .75, 2.6);
}
