/* The house view's model. Turns a plan into a lit scale model. Light is worked out once, when the plan loads: how much of each lamp reaches each
   point, with soft shadows, through doorways and windows. After that a lamp changing is one number, so it costs a tablet nothing. */
import { T } from "./vendor/three-r170.js";
import { interiorFloorGeometry, polygonWallPanels, polygonWallOcclusion, polygonArea, diagonalPairs, polygonCardinalOuter, polygonRoomAt } from "./sentient-dashboard-house-polygons.js";
import { fitRoofs, onGable, plateShape, rooflight, roofCeilingTiles, roofFaces, roofRuns, roofsOf } from "./sentient-dashboard-house-roofs.js";
import { FLAT, hostOf, inFront, isGate, isLow, lensesOf, lookDown, partOf, sightOf, spotsOf, wallsOf, exteriorSide, roomWallSide } from "./sentient-dashboard-house-plan.js";
import { flightsOf, groundOf, outlineOf, railsOf, sideAt, stairFinish, surfaceHeight, surfaceNormal } from "./sentient-dashboard-house-ground.js";
import { isGlass, letsThrough } from "./sentient-dashboard-house-blinds.js";
import { OUTDOORS, sketch, work } from "./sentient-dashboard-house-machines.js";
import { COLOURS, WALL_ACCENTS, EIGHTH, STUFF, blocksOf, isFurniture, standing, swing, usual, validPaint, itemPaint, itemBlockPaint, gardenPaint } from "./sentient-dashboard-house-furniture.js";
export const H = 2.4,
  CUT = 1.05, CUTS = {low:.35, half:1.05, full:2.2},
  SILL = 0.72,
  WALL = 0.09;
const OUT = 1, // drawn only while the gardens are shown (uOut), or only while they are not
  ALONE = 2,
  HOLLOW = 0.6; // how deep the stairs come up from, seen from the floor they come up to
export const CY = [0, 1, 0.97],
  ICE = [0.86, 1, 1],
  HEED = [1, 0.36, 0.12];
const LAMPS = 12,
  ROOMS = 24; // lights and rooms one floor can tell apart; past that, a room's lights are drawn as one

const STONEWORK = [0.62, 0.62, 0.58, 1]; // the walls that hold up higher ground
/* a rectangle with others cut out of it, as rectangles */
const around = (r, holes) =>
  holes.reduce(
    (rest, [a, b, c, d]) =>
      rest.flatMap(([x, z, X, Z]) => {
        const [e, g, h, i] = [Math.max(a, x), Math.max(b, z), Math.min(c, X), Math.min(d, Z)];
        if (h - e < 0.01 || i - g < 0.01) return [[x, z, X, Z]];
        return [[x, z, X, g], [x, i, X, Z], [x, g, e, i], [h, g, X, i]].filter(([p, q, s, t]) => s - p > 0.005 && t - q > 0.005);
      }),
    [r],
  );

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
    return here.map((l) => ({ room: l.room, p: l.p, y: l.y + (l.lift || 0), table: l.y < 1.5, pow: power(roomOf(l), count(l.room)), ids: [l.id] }));
  return rooms
    .filter((q) => count(q.id))
    .sort((a, b) => size(b) - size(a))
    .slice(0, LAMPS)
    .map((q) => ({ room: q.id, p: [0.5, 0.5], y: 2.1, table: false, pow: power(q, 1), ids: here.filter((l) => l.room === q.id).map((l) => l.id) }));
}

const RAIL = 0.8; // how high a handrail is over the steps
const POOL_SIDES = 28; // the rim mesh and its outline use the same oval

/* What a trampoline and a pond are made of, under their glowing rings. */
export function yardPiece({ kind, r: [a, b, c, d], pool_shape, pool_style }) {
  const x = (a + c) / 2,
    z = (b + d) / 2,
    r = Math.min(c - a, d - b) / 2;
  const tin = (R, y0, y1, shade, stuff, top = 1) => Object.assign([x - R, y0, z - R, x + R, y1, z + R, shade, stuff], { round: 1, top, face: [0, 1], bit: 1 });
  if (kind === "pool") {
    // A shallow rim on an in-ground visual pool; a raised outer shell on an above-ground one.
    // Both sit on the current terrain: they do not alter existing ground or its owners.
    const h = pool_style === "above_ground" ? .8 : .065, rx=(c-a)/2, rz=(d-b)/2;
    const piece=(scale,y0,y1,shade,stuff)=>Object.assign([x-rx*scale,y0,z-rz*scale,x+rx*scale,y1,z+rz*scale,shade,stuff],
      {bit:1,...(pool_shape==="oval"&&{round:1,ellipse:1,top:1,face:[0,1]})});
    return [piece(1,0,h,.9,13),piece(.88,h,h+.005,1.35,12)];
  }
  if (kind === "round") return [tin(r * 0.97, 0.44, 0.5, 0.8, 5), tin(r * 0.82, 0.5, 0.505, 1, 8)];
  if (kind === "pond") return [tin(r, 0, 0.22, 0.9, 13), tin(r * 0.86, 0.22, 0.225, 1, 12), tin(r * 0.12, 0.22, 0.44, 1, 13), tin(r * 0.2, 0.4, 0.5, 1, 13, 2), tin(r * 0.34, 0.5, 0.503, 1.2, 12)];
  return [];
}

/* What a floor or a wall can be covered with, in the shader's own codes, and the colour each one has until another is chosen. */
export const FLOORS = { boards: 10, herringbone: 11, tiles: 12, checks: 13, hexagons: 14, carpet: 15, stripes: 16, marble: 17, plain: 18, granite: 19, photo: 30 },
  GROUND = { grass: 3, paving: 12, blocks: 21, decking: 10, gravel: 15, asphalt: 15, soil: 18, photo: 30 },
  WALLS = { plain: 18, stripes: 20, bricks: 21, panels: 22, tiles: 23, dots: 24, twotone:25, checkerborder:26, woodborder:27, metalstripes:28, gaming:29, photo: 30 };
export const CELLS = 4; // photos share one picture, this many across and down
/* {is, colour, photo, size} as the shader takes it: a code, and a colour or a photo's place and size. */
function coverOf(look, codes, colours) {
  if (!look || !codes[look.is] || (look.is === "photo" && look.cell === undefined)) return null;
  if (look.is === "photo") return { code: codes.photo, tint: [look.cell % CELLS, Math.floor(look.cell / CELLS), look.size || 1, look.tall || 1] };
  const colour = validPaint(look.colour) ? look.colour : colours[look.is];
  const accent = WALL_ACCENTS[look.is];
  // Preserve existing vertex layout: the fourth colour component carries the
  // second RGB for these five covers only. It is constant on each wall face.
  return { code: codes[look.is], tint: paintOf(colour).concat(accent ? parseInt((validPaint(look.accent)?look.accent:accent).slice(1),16) : 1) };
}
// the screen's own colours, as the light works with them, and never so bright that a lit room washes out
const paintOf = (colour) => {
  const hex = parseInt(colour.slice(1), 16);
  return [hex >> 16, (hex >> 8) & 255, hex & 255].map((c) => 0.02 + 0.66 * Math.pow(c / 255, 1.9));
};
// A conservative index for furniture shadows. The exact intersection test
// still decides whether each ray is blocked, including for rotated furniture.
function solidBounds(box) {
  const [x0, y0, z0, x1, y1, z1] = box;
  if (!box.about) return {box, x0, y0, z0, x1, y1, z1};
  const [x, z] = box.about, scale = 1 / (2 * EIGHTH), pad = 1e-8;
  return {box, y0, y1,
    x0:x + ((x0 - x) - (z1 - z)) * scale - pad, x1:x + ((x1 - x) - (z0 - z)) * scale + pad,
    z0:z + ((x0 - x) + (z0 - z)) * scale - pad, z1:z + ((x1 - x) + (z1 - z)) * scale + pad};
}

function boundsTree(boxes) {
  const bounds = {
    x0:Math.min(...boxes.map((b) => b.x0)), x1:Math.max(...boxes.map((b) => b.x1)),
    y0:Math.min(...boxes.map((b) => b.y0)), y1:Math.max(...boxes.map((b) => b.y1)),
    z0:Math.min(...boxes.map((b) => b.z0)), z1:Math.max(...boxes.map((b) => b.z1)),
  };
  if (boxes.length <= 6) return {...bounds, boxes};
  if (bounds.x1 - bounds.x0 >= bounds.z1 - bounds.z0) boxes.sort((a, b) => a.x0 + a.x1 - b.x0 - b.x1);
  else boxes.sort((a, b) => a.z0 + a.z1 - b.z0 - b.z1);
  const middle = Math.floor(boxes.length / 2);
  return {...bounds, left:boundsTree(boxes.slice(0, middle)), right:boundsTree(boxes.slice(middle))};
}

function hitsSolids(node, x0, y0, z0, x1, y1, z1, ax, ay, az, dx, dy, dz) {
  if (x1 < node.x0 || x0 > node.x1 || y1 < node.y0 || y0 > node.y1 || z1 < node.z0 || z0 > node.z1) return false;
  if (!node.boxes) return hitsSolids(node.left, x0, y0, z0, x1, y1, z1, ax, ay, az, dx, dy, dz)
    || hitsSolids(node.right, x0, y0, z0, x1, y1, z1, ax, ay, az, dx, dy, dz);
  for (const b of node.boxes) {
    if (x1 >= b.x0 && x0 <= b.x1 && y1 >= b.y0 && y0 <= b.y1 && z1 >= b.z0 && z0 <= b.z1
        && hitsBox(b.box, ax, ay, az, dx, dy, dz)) return true;
  }
  return false;
}

function hitsBox(b, ax, ay, az, dx, dy, dz) {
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
  return t0 < t1 - 1e-4 && t1 > 0.004;
}

/* What the outside of the house is painted with, for the shut house: a colour, and for the walls what they are made of. */
export const OUTSIDE = { plain: 1, bricks: 2, stone: 3, boards: 4 };
const COVERS = `
    vec3 cover(){ vec3 c=vC.rgb; vec2 p=vN.y>.5?vP.xz:vec2(abs(vN.x)>.5?vP.z:vP.x,vP.y);
      if(vK>29.5){ vec2 q=fract(p/vec2(vC.z,vC.z*vC.w)); q.y=vN.y>.5?1.-q.y:q.y; vec3 t=texture2D(uPic,(vC.xy+.004+q*.992)/${CELLS}.).rgb; return .02+.66*pow(t,vec3(1.9)); }
      if(vK<10.5){ float r=floor(p.x/.17),h=h1(vec2(r,3.)),j=p.y/1.3+h; return c*(.72+.42*h1(vec2(r,floor(j))))*(.5+.5*smoothstep(0.,.05,fract(p.x/.17))*smoothstep(0.,.012,fract(j))); }
      if(vK<11.5){ vec2 q=p/.12; float s=floor(q.x/4.),x=mod(q.x,4.),up=mod(s,2.)<.5?1.:-1.; float y=q.y+up*x; float b=floor(y/1.4); return c*(.74+.4*h1(vec2(s,b)))*(.55+.45*smoothstep(0.,.1,fract(y/1.4))*smoothstep(0.,.12,min(x,4.-x))); }
      if(vK<12.5){ vec2 g=abs(fract(p/.42)-.5); return c*(.92+.14*h1(floor(p/.42)))*(1.-.45*smoothstep(.47,.49,max(g.x,g.y))); }
      if(vK<13.5){ vec2 g=floor(p/.36); return mod(g.x+g.y,2.)<.5?c:c*.16+.012; }
      if(vK<14.5){ vec2 q=p/.3,s=vec2(1.,1.732),h=s*.5,a=mod(q,s)-h,b=mod(q-h,s)-h,g=dot(a,a)<dot(b,b)?a:b,i=q-g; vec2 m=abs(g); float e=max(m.x,dot(m,vec2(.5,.866))); return c*(.78+.36*h1(floor(i*2.+.5)))*(1.-.5*smoothstep(.455,.48,e)); }
      if(vK<15.5) return c*(.82+.3*h1(floor(p*90.)))*(.94+.1*h1(floor(p*11.)));
      if(vK<16.5) return c*(mod(floor(p.x/.26),2.)<.5?1.12:.55);
      if(vK<17.5){ float n=sin(p.x*3.1+sin(p.y*2.3)*1.7+sin(p.x*7.+p.y*5.)*.5); return c*(1.05-.55*smoothstep(.12,0.,abs(n))-.12*h1(floor(p/.8)))*(1.-.3*smoothstep(.492,.498,max(abs(fract(p.x/.8)-.5),abs(fract(p.y/.8)-.5)))); }
      if(vK<18.5) return c;
      if(vK<19.5){ float grain=h1(floor(p*95.)),stone=h1(floor(p*29.)); return c*(.68+.45*grain+.23*stone)+vec3(.075,.078,.082)*smoothstep(.86,.98,grain)*(.35+.65*stone); }
      if(vK<20.5) return c*(mod(floor(p.x/.12),2.)<.5?1.12:.62);
      if(vK<21.5){ float r=floor(p.y/.09); vec2 q=vec2(p.x/.24+mod(r,2.)*.5,p.y/.09); vec2 g=abs(fract(q)-.5); return c*(.74+.5*h1(floor(q)))*(1.-.55*max(smoothstep(.45,.485,g.x),smoothstep(.36,.45,g.y))); }
      if(vK<22.5){ vec2 g=abs(vec2(fract(p.x/.6)-.5,p.y/1.05-.5)); float e=max(g.x-.4,g.y-.36); return c*(1.+.5*smoothstep(.035,.0,abs(e))*(p.y>.5?1.:-.6)); }
      if(vK<23.5){ vec2 g=abs(fract(p/.15)-.5); return c*(.95+.12*h1(floor(p/.15)))*(1.-.45*smoothstep(.45,.48,max(g.x,g.y))); }
      if(vK<24.5){ vec2 q=p/.2; q.x+=mod(floor(q.y),2.)*.5; return mix(c,min(vec3(.66),c*2.4+.05),smoothstep(.2,.15,length(fract(q)-.5))); }
      float packedRGB=clamp(floor(vC.w+.5),0.,16777215.);
      vec3 accent=.02+.66*pow(vec3(floor(packedRGB/65536.),mod(floor(packedRGB/256.),256.),mod(packedRGB,256.))/255.,vec3(1.9));
      vec3 two=mix(accent,c,step(.58,p.y));
      if(vK<25.5) return two;
      if(vK<26.5){ float check=mod(floor(p.x/.10)+floor((p.y-.52)/.08),2.); return p.y>.52&&p.y<.68?mix(vec3(.025),vec3(.68),check):two; }
      if(vK<27.5){ float grain=.76+.24*sin(p.x*23.+sin(p.y*71.)); return p.y>.55&&p.y<.64?vec3(.28,.14,.063)*grain:two; }
      if(vK<28.5){ float stripe=mod(floor(p.y/.14),2.); return mix(c,accent,stripe)*(.93+.07*h1(floor(p*65.))); }
      // An original 3x5 pixel alphabet spells GAME OVER in a repeating
      // arcade banner. No images, extra textures, animation or game logos.
      p.x*=abs(vN.x)>.5?-vN.x:vN.z;
      vec2 cell=mod(floor(p/.035),vec2(40.,15.));
      float letter=floor(cell.x/4.), column=mod(cell.x,4.), row=cell.y-4.;
      float mask=letter==0.?31567.:letter==1.?23530.:letter==2.?23549.:letter==3.||letter==7.?29391.:letter==5.?31599.:letter==6.?11117.:letter==8.?23275.:0.;
      float pixel=column<3.&&row>=0.&&row<5.?mod(floor(mask/exp2((4.-row)*3.+column)),2.):0.;
      float trace=step(.9,fract(p.y/.16))*.22+.18*step(.88,fract(p.x/.22));
      return mix(c,accent,clamp(pixel*.9+trace,0.,.95)); }`;
export const NO_PICTURE = new T.DataTexture(new Uint8Array([120, 120, 120, 255]), 1, 1);
NO_PICTURE.needsUpdate = true;

export function buildFloor(home, f, uni, {polygonPreview=false, cut=CUT, keep=null}={}) {
  // keep: with furniture switched off on a screen, the ids of the pieces that stand for a device and so stay
  const rooms = home.rooms.filter((q) => q.f === f),
    inside = rooms.filter((q) => !q.out),
    lamps = sourcesOf(home, rooms);
  const rm = (id) => home.rooms.find((q) => q.id === id),
    slot = new Map();
  [...rooms]
    .sort((p, q) => (p.of ? 1 : 0) - (q.of ? 1 : 0))
    .forEach((q) => slot.set(q.id, slot.get(q.of) ?? Math.min(ROOMS - 1, new Set(slot.values()).size)));
  // The actual cutaway renderer has a deliberately internal preview path.
  // Only a complete rectangular envelope with no existing openings, stair
  // or furniture ambiguity is supported at this stage. Never activate it
  // from saved layouts until shell, editor and opening migration are ready.
  let polygon=null,polyPanels=null;
  if(polygonPreview&&inside.some(room=>room.shape)){
    polygon=interiorFloorGeometry(home,f);
    const bounds=[0,1,0,1].map((i,k)=>Math[k<2?"min":"max"](...inside.map(r=>r.r[i+(k>=2?2:0)]))),
      area=(bounds[2]-bounds[0])*(bounds[3]-bounds[1]);
    if(!polygon.ok||Math.abs(polygon.shapes.reduce((sum,q)=>sum+Math.abs(polygonArea(q.points)),0)-area)>1e-6||
      home.openings.some(o=>hostOf(home,o.room)?.f===f)||home.stairs.some(o=>o.f===f)||home.items.some(o=>o.f===f)||
      inside.some(q=>!q.own||q.kind==="well"))throw Error("Unsupported angled-floor preview");
    polyPanels=polygonWallPanels(polygon,[],H,SILL,2);
  }
  if(!polygon&&inside.some(room=>room.angle_pair)){
    const checked=diagonalPairs(home,f);
    if(!checked.ok||!checked.geometry)throw Error("Unsupported angled-floor layout");
    polygon=checked.geometry;
    polyPanels=polygonWallPanels(polygon,home.openings.filter(o=>inside.some(r=>r.id===o.room)),H,SILL,2);
    if(!polyPanels.ok)throw Error("Unsupported angled-floor opening");
  }
  const walls = polygon?[]:wallsOf(home, f),
    ground = groundOf(home, f);
  const openings = home.openings
    .filter((o) => hostOf(home, o.room)?.f === f)
    .map((o) => {
      const host = hostOf(home, o.room),
        low = isLow(host),
        [a, b, c, d] = host.r,
        ns = "NS".includes(o.side),
        L = ns ? c - a : d - b,
        m = (ns ? a : b) + L * o.at,
        k = sideAt(host, o.side, m),
        out = { N: [0, -1], S: [0, 1], W: [-1, 0], E: [1, 0] }[o.side],
        lift = !low ? 0 : host.out ? ground.at(ns ? m : k - out[0] * 0.05, ns ? k - out[1] * 0.05 : m) : host.lift || 0;
      const h = { a: m - o.w / 2, b: m + o.w / 2, y0: o.door ? 0 : SILL, y1: 2, id: o.id, door: o.door, inner: o.inner };
      for (const s of low ? [] : walls)
        if (s.o === (ns ? "x" : "z") && Math.abs(s.c - k) < 0.03 && s.a <= m && s.b >= m)
          s.holes.push({ ...h, a: Math.max(s.a, h.a), b: Math.min(s.b, h.b) });
      return { ...o, ns, k, m, a: h.a, b: h.b, out, low, lift, inner: low ? 0 : o.inner, gate: isGate(o, host) };
    });
  for (const s of walls) s.holes.sort((a, b) => a.a - b.a);
  /* the stairs on this floor: a flight that starts from a half landing belongs to the floor above it */
  const flights = flightsOf(home.stairs),
    stairs = flights.filter((s) => s.f === f && s.leg !== 2),
    wells = inside.filter((q) => q.kind === "well"),
    items = home.items.filter((s) => s.f === f && (!keep || !isFurniture(s) || keep.has(s.id))),
    at = ([a, b, c, d]) =>
      (polygon&&polygonRoomAt(polygon,(a+c)/2,(b+d)/2))||[...inside, ...rooms].find((q) => (a + c) / 2 > q.r[0] && (a + c) / 2 < q.r[2] && (b + d) / 2 > q.r[1] && (b + d) / 2 < q.r[3]) || rooms[0],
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
    ...(keep ? [] : rooms).flatMap((q) => usual(q).flatMap((piece) => blocksOf(piece).map((b) => Object.assign(b, { q })))),
    ...items.filter(isFurniture).flatMap((piece) => blocksOf(piece).map((b) => Object.assign(b, { q: at(piece.r), bright: OUTDOORS.includes(piece.kind), paint:itemBlockPaint(piece,b) }))),
  ];
  const stairCover = s => coverOf(stairFinish(s), {carpet:FLOORS.carpet,wood:FLOORS.boards}, {});
  for (const s of stairs) {
    for (let i = 0; i < STEPS; i++) {
      const [a, b, c, d] = step(s, i);
      boxes.push(Object.assign([a, 0, b, c, (s.leg ? 0.075 : 0.12) * (i + 1), d, 1.1], { q: at(s.whole.r), finish:stairCover(s) }));
    }
    if (!s.leg) continue;
    // the half landing, and the first steps of the flight that goes on from it, as far up as the walls are drawn
    const on = flights.find((q) => q.leg === 2 && q.first === s.whole);
    boxes.push(Object.assign([s.landing[0], 0.56, s.landing[1], s.landing[2], 0.68, s.landing[3], 1.1], { q: at(s.whole.r), finish:stairCover(on) }));
    for (let i = 0; i < 4; i++) {
      const [a, b, c, d] = step(on, i);
      boxes.push(Object.assign([a, 0.56 + 0.09 * i, b, c, 0.68 + 0.09 * (i + 1), d, 1.1], { q: at(on.whole.r), finish:stairCover(on) }));
    }
  }
  /* the top of the stairs: a hollow in this floor, with the flight that comes up into it from the floor below or from its half landing */
  const arrivals = flights
    .filter((s) => s.f === f - 1 && s.leg !== 1)
    .map((s) => ({ ...s, well: wells.find(({ r }) => (s.whole.r[0] + s.whole.r[2]) / 2 > r[0] && (s.whole.r[0] + s.whole.r[2]) / 2 < r[2] && (s.whole.r[1] + s.whole.r[3]) / 2 > r[1] && (s.whole.r[1] + s.whole.r[3]) / 2 < r[3]) })),
    hollows = [...new Set(arrivals.map((s) => s.well).filter(Boolean))];
  for (const s of arrivals) {
    if (!s.well) continue;
    const { r } = s.well,
      put = ([a, b, c, d], y0, y1) => {
        const e = [Math.max(a, r[0]), Math.max(b, r[1]), Math.min(c, r[2]), Math.min(d, r[3])];
        if (e[2] - e[0] > 0.02 && e[3] - e[1] > 0.02) boxes.push(Object.assign([e[0], y0, e[1], e[2], y1, e[3], 1.1], { q: s.well, finish:stairCover(s) }));
      };
    for (let i = 0; i < STEPS; i++) put(step(s, i), -HOLLOW, -HOLLOW + (HOLLOW * (i + 1)) / STEPS - 0.004);
    if (s.leg) put(s.landing, -HOLLOW, -HOLLOW + 0.02);
  }
  for (const s of items)
    if (s.kind === "shed" || s.kind === "box") {
      const [a, b, c, d] = s.r,
        y = s.y || 0;
      boxes.push(Object.assign([a, y, b, c, y + (s.kind === "shed" ? 1.15 : 0.7), d, 0.85, s.kind === "shed" ? 2 : 1], { q: at(s.r), paint:itemPaint(s) }));
    }
  for (const s of items)
    for (const piece of yardPiece(s)) {
      piece[1] += s.y || 0;
      piece[4] += s.y || 0;
      boxes.push(Object.assign(piece, { q: at(s.r) }));
    }
  for (const s of ground.flights.filter((q) => q.way))
    for (let i = 0; i < s.count; i++) {
      // each step a block as deep as what is left of the flight, so its side is one piece
      const [a, b, c, d] = s.r,
        u = i / s.count,
        way = { N: [a, b, c, d - (d - b) * u], S: [a, b + (d - b) * u, c, d], E: [a + (c - a) * u, b, c, d], W: [a, b, c - (c - a) * u, d] }[s.way],
        rise = Math.max(0.04, (s.high - s.up) / s.count);
      boxes.push(Object.assign([way[0], s.up + rise * i, way[1], way[2], s.up + rise * (i + 1), way[3], 1.25, 13], { q: s.room }));
    }
  const lampAt = lamps.map((l) => {
    const [a, b, c, d] = rm(l.room).r;
    return [a + (c - a) * l.p[0], l.y, b + (d - b) * l.p[1]];
  });

  /* a floor or a wall somebody chose: how it is drawn (a code the shader knows), and its colour */
  const mainOf = (room) => partOf(home, room),
    looks = {
      floor: (room) => coverOf(mainOf(room).floor, FLOORS, COLOURS.floor),
      ground: (room) => {
        const main = mainOf(room), look = room.floor || main.floor, paint = gardenPaint(room,main);
        // Keep the original grass shader for old plans unless an explicit override is chosen.
        return paint ? coverOf({...look,is:look?.is || "grass",colour:paint},GROUND,COLOURS.ground)
          : look?.is === "grass" ? null : coverOf(look,GROUND,COLOURS.ground);
      },
      walls: (room, wall) => coverOf(room.wall_sides?.[roomWallSide(wall,room)] || mainOf(room).walls, WALLS, COLOURS.walls),
    };
  /* surfaces, cut fine enough to carry their own light */
  const P = [],
    N = [],
    A = [],
    C = [],
    I = [];
  let tint = [0, 0, 0, 0];
  const v = (p, n, s, k, q) => {
    C.push(...tint);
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
      n = piece.ellipse ? POOL_SIDES : (Math.max(c - a, d - b, piece.round === 2 ? y1 - y0 : 0) > 0.22 ? 14 : 8),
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
          ? [[mx + x * R, far ? y1 : near, mz + y * R * (piece.ellipse ? (d-b)/(c-a) : 1)], piece.ellipse ? [x/Math.hypot(x,y*(c-a)/(d-b)),0,y*(c-a)/(d-b)/Math.hypot(x,y*(c-a)/(d-b))] : [x, 0, y]]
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
  /* a solid that stands on an outline: `points` go round it clockwise as seen from above, low and high give each corner's height */
  const prism = (points, low, high, s, k, q) => {
    const n = points.length,
      top = points.map((p, i) => [p[0], high[i], p[1]]),
      [a, b, c] = [top[0], top[1], top[2]],
      u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]],
      w = [c[0] - a[0], c[1] - a[1], c[2] - a[2]],
      up = [u[2] * w[1] - u[1] * w[2], u[0] * w[2] - u[2] * w[0], u[1] * w[0] - u[0] * w[1]],
      l = Math.hypot(...up) * (up[1] < 0 ? -1 : 1) || 1,
      lid = top.map((p) => v(p, up.map((e) => e / l), s, k, q));
    for (let i = 1; i < n - 1; i++) up[1] > 0 ? I.push(lid[0], lid[i + 1], lid[i]) : I.push(lid[0], lid[i], lid[i + 1]);
    const turn = Math.sign(points.reduce((sum, p, i) => sum + p[0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * p[1], 0));
    points.forEach((p, i) => {
      const j = (i + 1) % n,
        e = points[j],
        long = Math.hypot(e[0] - p[0], e[1] - p[1]) || 1,
        m = [((e[1] - p[1]) / long) * turn, 0, (-(e[0] - p[0]) / long) * turn],
        [t, r, o, z] = [[p[0], low[i], p[1]], [e[0], low[j], e[1]], [e[0], high[j], e[1]], [p[0], high[i], p[1]]].map((x) => v(x, m, s, k, q));
      turn > 0 ? I.push(t, o, r, t, z, o) : I.push(t, r, o, t, o, z);
    });
  };
  /* a block whose top slopes down to its front */
  const sloping = (b) => {
    const [x0, y0, z0, x1, y1, z1, s = 1, stuff = 0] = b,
      [fx, fz] = b.face,
      corners = [[x0, z0], [x1, z0], [x1, z1], [x0, z1]],
      down = corners.map(([x, z]) => -b.drop * (fx ? (fx > 0 ? x - x0 : x1 - x) / (x1 - x0) : (fz > 0 ? z - z0 : z1 - z) / (z1 - z0)));
    prism(b.about ? corners.map((p) => swing(p, b.about)) : corners, down.map((y) => y0 + (b.flat ? 0 : y)), down.map((y) => y1 + y), s, -stuff, b.q);
  };
  /* a shed's pitched roof, and the boards that close its two ends */
  const roof = ([a, b, c, d], q, y = 0) => {
    const x = (a + c) / 2,
      rise = 0.35,
      over = 0.08,
      l = Math.hypot(x - a + over, rise);
    for (const side of [-1, 1]) {
      const edge = side < 0 ? a - over : c + over,
        n = [(side * rise) / l, (x - a + over) / l, 0];
      face([edge, y + 1.15, b - over], [0, 0, 1], [(x - edge) / l, rise / l, 0], d - b + over * 2, l, 0.4, n, 0.9, -13, q);
    }
    for (const [z, side] of [
      [b, -1],
      [d, 1],
    ]) {
      const [i, j, k] = [
        [a, y + 1.15, z],
        [c, y + 1.15, z],
        [x, y + 1.15 + rise, z],
      ].map((p) => v(p, [0, 0, side], 0.85, -2, q));
      side > 0 ? I.push(i, j, k) : I.push(i, k, j);
    }
  };
  const wood = { living: 1, bedroom: 1, kids: 1, study: 1, dining: 1, plain: 1 };
  if(polygon)for(const {room,triangles} of polygon.shapes){
    const look=looks.floor(room);if(look)tint=look.tint;
    for(const [a,b,c] of triangles){
      const n=Math.max(1,Math.min(100,Math.ceil(Math.max(Math.hypot(b[0]-a[0],b[1]-a[1]),Math.hypot(c[0]-a[0],c[1]-a[1]))/.13))),grid=[];
      for(let i=0;i<=n;i++){
        const row=[];
        for(let j=0;j<=n-i;j++){
          const x=a[0]+(b[0]-a[0])*i/n+(c[0]-a[0])*j/n,z=a[1]+(b[1]-a[1])*i/n+(c[1]-a[1])*j/n;
          row.push(v([x,0,z],[0,1,0],1,look?look.code:wood[room.kind]?1:2,room));
        }
        grid.push(row);
      }
      for(let i=0;i<n;i++)for(let j=0;j<n-i;j++){
        I.push(grid[i][j],grid[i][j+1],grid[i+1][j]);
        if(j<n-i-1)I.push(grid[i][j+1],grid[i+1][j+1],grid[i+1][j]);
      }
    }
    tint=[0,0,0,0];
  }
  for (const q of rooms) {
    if (q.kind === "well" || (q.out && ground.uneven) || (polygon&&!q.out)) continue;
    const [a, b, c, d] = q.r;
    const look = q.out ? looks.ground(q) : looks.floor(q);
    if (look) tint = look.tint;
    face([a, q.out ? -0.007 : 0, b], [1, 0, 0], [0, 0, 1], c - a, d - b, q.out ? 0.16 : 0.1, [0, 1, 0], 1, look ? look.code : q.out ? 3 : wood[q.kind] ? 1 : 2, q);
    tint = [0, 0, 0, 0];
  }
  for (const b of boxes) {
    if (b.finish) tint = b.finish.tint;
    else if (b.paint) tint = paintOf(b.paint).concat(1);
    b.round ? round(b, b.q) : b.drop ? sloping(b) : block(b, b.bit ? 9 : 0.16, b.finish?.code ?? -(b[7] || 0), b.q, 1, b.about);
    tint = [0,0,0,0];
  }
  for (const s of ground.flights.filter((q) => !q.way))
    for (let i = 0; i < s.count; i++) {
      const rise = Math.max(0.04, (s.high - s.up) / s.count),
        points = outlineOf(s, i / s.count);
      prism(points, points.map(() => s.up + rise * i), points.map(() => s.up + rise * (i + 1)), 1.25, -13, s.room);
    }
  for (const s of items) if (s.kind === "shed") roof(s.r, at(s.r), s.y);
  /* the inside of the hollow the stairs come up in, and its underside */
  for (const q of hollows) {
    const [a, b, c, d] = q.r.map((v, i) => v + (i < 2 ? 0.006 : -0.006)),
      down = [0, -1, 0],
      y = -HOLLOW - 0.02;
    face([a, y, b], [1, 0, 0], [0, 0, 1], c - a, d - b, 0.16, [0, 1, 0], 0.7, 0, q);
    face([a, y, b], [1, 0, 0], [0, 0, 1], c - a, d - b, 9, down, 0.5, 6, q);
    for (const n of [1, -1]) {
      for (const z of [b, d]) face([a, y, z], [1, 0, 0], [0, 1, 0], c - a, HOLLOW + 0.02, n > 0 === (z === b) ? 0.16 : 9, [0, 0, n], 1, n > 0 === (z === b) ? 4 : 6, q);
      for (const x of [a, c]) face([x, y, b], [0, 0, 1], [0, 1, 0], d - b, HOLLOW + 0.02, n > 0 === (x === a) ? 0.16 : 9, [n, 0, 0], 1, n > 0 === (x === a) ? 4 : 6, q);
    }
  }
  // Interior cutaway outlines sit behind the closed shell. Their screen-space
  // stroke expansion and depth bias otherwise let scraps show through at
  // oblique views, especially when the entire plot is squeezed onto a phone.
  // Keep outside objects, fencing, window frames and live camera lines intact.
  let part = 0, behindShell = 1;
  const line = [],
    L = (a, b, c, al, w = 2, covered = behindShell) => line.push([a, b, c, al, w, part, covered]);
  if(polyPanels)for(const {wall,panels,holes} of polyPanels.runs){
    const axis=[(wall.to[0]-wall.from[0])/wall.length,0,(wall.to[1]-wall.from[1])/wall.length],
      normal=[axis[2],0,-axis[0]],point=(u,y,offset)=>[wall.from[0]+axis[0]*u+normal[0]*offset,y,wall.from[1]+axis[2]*u+normal[2]*offset];
    for(const panel of panels){
      const y1=Math.min(cut,panel.y1),y0=panel.y0;if(y1<=y0)continue;
      for(const side of [-1,1]){
        const source=wall.sources.find(s=>(s.out[0]*normal[0]+s.out[1]*normal[2])*side<0),room=source?.room||wall.rooms[0],
          cardinal=source&&(Math.abs(source.out[0])<.001?(source.out[1]<0?"N":"S"):Math.abs(source.out[1])<.001?(source.out[0]<0?"W":"E"):null),
          look=source?coverOf(room.wall_sides?.[cardinal]||mainOf(room).walls,WALLS,COLOURS.walls):null;
        if(look)tint=look.tint;
        face(point(panel.a,y0,side*WALL/2),axis,[0,1,0],panel.b-panel.a,y1-y0,.15,normal.map(n=>n*side),1,look?look.code:4,room);
        tint=[0,0,0,0];
        L(point(panel.a,y1,side*WALL/2),point(panel.b,y1,side*WALL/2),CY,wall.outer?1:.72,2.6);
      }
      face(point(panel.a,y1,-WALL/2),axis,normal,panel.b-panel.a,WALL,9,[0,1,0],1,5,wall.rooms[0]);
      // A cardinal opening's exposed side is a genuine reveal, not an
      // empty seam between the parallel wall surfaces.
      for(const [edge,dir] of [[panel.a,-1],[panel.b,1]])
        if(holes.some(h=>Math.abs(edge-(dir<0?h.b:h.a))<.00001&&y0>=h.y0&&y1<=h.y1))
          face(point(edge,y0,-WALL/2),normal,[0,1,0],WALL,y1-y0,.15,axis.map(n=>n*dir),1,4,wall.rooms[0]);
    }
  }
  for (const s of walls) {
    const cuts = [[s.a, s.b, 0, cut]];
    for (const h of s.holes) {
      const last = cuts.pop();
      cuts.push([last[0], h.a, 0, cut]);
      if (h.y0 > 0) cuts.push([h.a, h.b, 0, Math.min(h.y0, cut)]);
      if (cut > h.y1) cuts.push([h.a, h.b, h.y1, cut]);   // full walls carry on over a window or a door
      cuts.push([h.b, last[1], 0, cut]);
    }
    for (const [a, b, y0, y1] of cuts) {
      if (b - a < 0.03) continue;
      const q = s.rooms[0],
        t = WALL / 2,
        x = s.o === "x",
        bx = x ? [a, y0, s.c - t, b, y1, s.c + t, 1] : [s.c - t, y0, a, s.c + t, y1, b, 1];
      /* each side of a wall belongs to the room it faces, so two rooms can be papered differently */
      const facing = (up) => {
          const [low, high] = x ? [1, 3] : [0, 2];
          return s.rooms.find((one) => (one.r[low] + one.r[high]) / 2 > s.c === up);
        },
        papers = [facing(false), facing(true)].map((one) => one && looks.walls(one,s));
      if (!papers[0] && !papers[1]) block(bx, 0.15, 4, q, 0);
      else {
        for (const [up, look, room] of [
          [0, papers[0], facing(false)],
          [1, papers[1], facing(true)],
        ]) {
          if (look) tint = look.tint;
          const o = s.c + (up ? t : -t),
            n = up ? 1 : -1;
          x ? face([a, y0, o], [1, 0, 0], [0, 1, 0], b - a, y1 - y0, 0.15, [0, 0, n], 1, look ? look.code : 4, room || q) : face([o, y0, a], [0, 0, 1], [0, 1, 0], b - a, y1 - y0, 0.15, [n, 0, 0], 1, look ? look.code : 4, room || q);
          tint = [0, 0, 0, 0];
        }
        for (const [k, n] of [
          [a, -1],
          [b, 1],
        ])
          x ? face([k, y0, s.c - t], [0, 0, 1], [0, 1, 0], WALL, y1 - y0, 0.15, [n, 0, 0], 1, 4, q) : face([s.c - t, y0, k], [1, 0, 0], [0, 1, 0], WALL, y1 - y0, 0.15, [0, 0, n], 1, 4, q);
      }
      face([bx[0], y1, bx[2]], [1, 0, 0], [0, 0, 1], bx[3] - bx[0], bx[5] - bx[2], 9, [0, 1, 0], 1, 5, q);
      const p = (k, y, o) => (x ? [k, y, s.c + o] : [s.c + o, y, k]),
        full = y1 === cut;
      for (const o of [-t, t]) L(p(a, y1, o), p(b, y1, o), CY, full ? (s.outer ? 1 : 0.72) : 0.55, full ? 2.6 : 1.8);
      L(p(a, y1, -t), p(a, y1, t), CY, full ? 0.8 : 0.4);
      L(p(b, y1, -t), p(b, y1, t), CY, full ? 0.8 : 0.4);
      if (full && !y0) for (const k of [a, b]) for (const o of [-t, t]) L(p(k, 0, o), p(k, y1, o), CY, 0.22, 1.6);
    }
  }
  /* the front edge of every step that isn't straight, and the rails beside any of them */
  part = OUT; behindShell = 0;
  for (const s of ground.flights) {
    const rise = (s.high - s.up) / s.count;
    if (!s.way) for (let i = 0; i < s.count; i++) {
      const [p, q] = [0, 1].map((side) => s.spot(i / s.count, side));
      L([p[0], s.up + rise * (i + 1), p[1]], [q[0], s.up + rise * (i + 1), q[1]], CY, 0.4, 1.5);
    }
    for (const way of railsOf(s)) {
      const high = way.map(([x, y, z]) => [x, y + RAIL, z]);
      for (let i = 1; i < way.length; i++) (L(high[i - 1], high[i], CY, 1, 2.8), L(way[i - 1].map((v, k) => v + (k === 1 ? RAIL / 2 : 0)), way[i].map((v, k) => v + (k === 1 ? RAIL / 2 : 0)), CY, 0.35, 1.5));
      const posts = Math.max(1, Math.ceil(s.count / 2));
      for (let i = 0; i <= posts; i++) {
        const u = (i / posts) * (way.length - 1),
          k = Math.min(way.length - 2, Math.floor(u)),
          p = way[k].map((v, j) => v + (way[k + 1][j] - v) * (u - k));
        L(p, [p[0], p[1] + RAIL, p[2]], CY, i % posts ? 0.45 : 0.9, i % posts ? 1.6 : 2.4);
      }
    }
  }
  for (const s of items.filter(isFurniture)) {
    const { w, d, at: spot } = standing(s),
      p = ([x, y, z]) => {
        const [X, Z] = spot(x, z);
        return [X, y + (s.y || 0), Z];
      };
    part = at(s.r).out ? OUT : 0; behindShell = part === OUT ? 0 : 1;
    sketch(s, { w, d }, (a, b, al, wide) => L(p(a), p(b), CY, al, wide));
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
    part = b.q.out ? OUT : 0; behindShell = part === OUT ? 0 : 1;
    c.forEach(([x, z], i) => {
      const [X, Z] = c[(i + 1) % 4];
      L([x, y1, z], [X, y1, Z], CY, b.bright ? 0.7 : 0.3, 1.5);
      if (y1 - y0 > 0.2) L([x, y0, z], [x, y1, z], CY, b.bright ? 0.4 : 0.13, 1.4);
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
    if (which === OUT && ground.uneven) continue; // the ground has its own shape and its own edges
    part = which;
    const fake = { id: rooms[0].id, part: which };
    // under roofs of its own an upper floor only reaches as far as its rooms, so no plate hangs out over a recess in the plan
    const shape = f > 0 && home.roofs?.length ? plateShape([a, b, c, d], (which === ALONE ? inside : rooms).map((q) => q.r), edge) : null;
    for (const [e, g, h, i] of around([a, b, c, d], [...hollows.map((q) => q.r), ...(shape?.empty || [])])) block([e, -0.2, g, h, -0.015, i, 0.5], 0.8, 6, fake);
    for (const [y, al, w] of [
      [-0.015, 0.85, 2.4],
      [-0.2, 0.35, 1.8],
    ]) {
      if (shape) {
        for (const [p, q] of shape.edges) L([p[0], y, p[1]], [q[0], y, q[1]], CY, al, w, 1);
        continue;
      }
      const p = [
        [a, y, b],
        [c, y, b],
        [c, y, d],
        [a, y, d],
      ];
      p.forEach((q, i) => L(q, p[(i + 1) % 4], CY, al, w, f > 0 ? 1 : 0));
    }
    for (const [x, z] of shape?.corners || [
      [a, b],
      [c, b],
      [c, d],
      [a, d],
    ])
      L([x, -0.2, z], [x, -0.015, z], CY, 0.5, 2, f > 0 ? 1 : 0);
  }
  part = 0; behindShell = 1;
  for (const { r: [a, b, c, d] } of hollows) L([a, 0, b], [c, 0, b], CY, 0.5), L([a, 0, d], [c, 0, d], CY, 0.5), L([a, 0, b], [a, 0, d], CY, 0.5), L([c, 0, b], [c, 0, d], CY, 0.5);
  part = OUT; behindShell = 0;
  // a garden can be kept without its automatic fence: the choice is its main area's, and covers every level of it
  const unfenced = (room) => Boolean(mainOf(room).unfenced);
  /* a garden with a shape of its own, or with higher and lower parts: its ground, the walls that hold it up, and the fence round it */
  if (ground.uneven) {
    const corners = new Map(), floor = new Map();
    // Keep each area's cells in the same order without re-scanning the whole
    // garden for every terrace or flight. The mesh, materials and light bake
    // are unchanged.
    for(const cell of ground.cells(0.16)){
      if(!floor.has(cell.area))floor.set(cell.area,[]);
      floor.get(cell.area).push(cell);
    }
    for (const one of [...ground.yards, ...ground.flights]) {
      const look = looks.ground(one.room),
        put = new Map(), normal=surfaceNormal(one);
      if (look) tint = look.tint;
      for (const { points } of floor.get(one)||[]) {
        const at = points.map(([x, z]) => {
          const key = `${x.toFixed(3)},${z.toFixed(3)}`;
          if (!put.has(key)) put.set(key, v([x, surfaceHeight(one,x,z) - 0.007, z], normal, 1, look ? look.code : 3, one.room));
          return put.get(key);
        });
        const turn = points.reduce((sum, [x, z], i) => sum + x * points[(i + 1) % points.length][1] - points[(i + 1) % points.length][0] * z, 0) > 0;
        for (let i = 2; i < at.length; i++) turn ? I.push(at[0], at[i], at[i - 1]) : I.push(at[0], at[i - 1], at[i]);
      }
      tint = [0, 0, 0, 0];
    }
    // A sloped edge has a different height at each end. Draw its actual
    // retaining face (split where two planes cross), not a flat step.
    const slopedEdge=({from,to,out,left,right})=>{
      const long=Math.hypot(to[0]-from[0],to[1]-from[1]),way=[(to[0]-from[0])/long,(to[1]-from[1])/long],
        edge=!left||!right,yard=[left,right].find(one=>one&&!one.house),
        xy=u=>[from[0]+way[0]*u,from[1]+way[1]*u],
        height=(area,other,u)=>area?surfaceHeight(area,...xy(u)):other.foot,
        hl=u=>height(left,right,u),hr=u=>height(right,left,u),
        top=u=>Math.max(hl(u),hr(u)),low=u=>Math.min(hl(u),hr(u)),
        point=(u,y)=>{const [x,z]=xy(u);return [x,y,z];},
        d0=hl(0)-hr(0),d1=hl(long)-hr(long),cuts=d0*d1<0?[0,long*d0/(d0-d1),long]:[0,long];
      for(let j=1;j<cuts.length;j++){
        const a=cuts[j-1],b=cuts[j],n=hl((a+b)/2)>hr((a+b)/2)?1:-1,
          normal=[out[0]*n,0,out[1]*n],q={id:(yard?.room||rooms[0]).id,out:1};
        if(Math.max(top(a)-low(a),top(b)-low(b))>.015){
          if(!edge)tint=STONEWORK;
          // Small strips keep the existing light bake responsive while the
          // top and bottom follow the measured plane exactly.
          const count=Math.max(1,Math.ceil((b-a)/.16));
          for(let i=0;i<count;i++){
            const u=a+(b-a)*i/count,w=a+(b-a)*(i+1)/count,
              p=[point(u,low(u)),point(w,low(w)),point(w,top(w)),point(u,top(u))],
              ids=p.map(p=>v(p,normal,edge?.5:1,edge?6:21,q));
            n<0?I.push(ids[0],ids[1],ids[2],ids[0],ids[2],ids[3]):I.push(ids[0],ids[2],ids[1],ids[0],ids[3],ids[2]);
          }
          tint=[0,0,0,0];
        }
        L(point(a,top(a)),point(b,top(b)),CY,edge?.85:.7,edge?2.4:1.8);
        if(edge||Math.max(top(a)-low(a),top(b)-low(b))>.1)L(point(a,low(a)),point(b,low(b)),CY,.35,1.8);
      }
      const two=left&&right&&!left.house&&!right.house&&!left.step&&!right.step&&left.main!==right.main;
      if(!(two||edge&&yard&&!yard.step))return;
      if(two?unfenced(left.room)&&unfenced(right.room):unfenced(yard.room))return;
      const own=[left,right].map(one=>one?.id),gaps=openings.filter(o=>o.low&&own.includes(o.room))
        .map(o=>[o.ns?o.m:o.k,o.ns?o.k:o.m,o.w/2])
        .map(([x,z,half])=>[(x-from[0])*way[0]+(z-from[1])*way[1],Math.abs((x-from[0])*way[1]-(z-from[1])*way[0]),half])
        .filter(([,off])=>off<.15).map(([u,,half])=>[u-half,u+half]).sort((a,b)=>a[0]-b[0]),
        p=(u,y)=>point(u,(two?top(u):surfaceHeight(yard,...xy(u)))+y),count=Math.max(1,Math.round(long/.31));
      for(let i=0;i<=count;i++){
        const u=long*i/count;if(!gaps.some(([a,b])=>u>a&&u<b))L(p(u,0),p(u,.55),CY,.3,1.5);
      }
      let u=0;for(const [a,b] of [...gaps,[long,long]]){if(a>u)L(p(u,.55),p(Math.min(a,long),.55),CY,.5,1.8);u=Math.max(u,b);}
    };
    for (const { from, to, out, left, right } of ground.ledges()) {
      if(left?.slope||right?.slope){slopedEdge({from,to,out,left,right});continue;}
      const [hl, hr] = [left ? left.up : right.foot, right ? right.up : left.foot],
        top = Math.max(hl, hr),
        low = Math.min(hl, hr),
        long = Math.hypot(to[0] - from[0], to[1] - from[1]),
        way = [(to[0] - from[0]) / long, 0, (to[1] - from[1]) / long],
        edge = !left || !right,
        yard = [left, right].find((one) => one && !one.house),
        up = (p, y) => [p[0], y, p[1]];
      if (top - low > 0.015) {
        const n = hr < hl ? 1 : -1;
        if (!edge) tint = STONEWORK;
        face(up(from, low), way, [0, 1, 0], long, top - low - (edge ? 0 : 0.007), edge ? 0.8 : 0.16, [out[0] * n, 0, out[1] * n], edge ? 0.5 : 1, edge ? 6 : 21, { id: (yard?.room || rooms[0]).id, out: 1 });
        tint = [0, 0, 0, 0];
      }
      if (edge) {
        L(up(from, top), up(to, top), CY, 0.85, 2.4);
        L(up(from, low), up(to, low), CY, 0.35, 1.8);
        for (const p of [from, to]) {
          const key = p.map((c) => Math.round(c * 40)).join(),
            met = corners.get(key);
          if (!met) corners.set(key, way);
          else if (Math.abs(met[0] * way[2] - met[2] * way[0]) > 0.05) L(up(p, low), up(p, top), CY, 0.5);
        }
      } else if (left.house || right.house) {
        if (top - low > 0.015) L(up(from, low), up(to, low), CY, 0.4, 1.8);
      } else {
        L(up(from, top), up(to, top), CY, top - low > 0.015 ? 0.7 : 0.3, 1.8);
        if (top - low > 0.1) L(up(from, low), up(to, low), CY, 0.25, 1.6);
      }
      // a fence round the outside and between one garden and the next, with a gap wherever there is a gate
      const two = left && right && !left.house && !right.house && !left.step && !right.step && left.main !== right.main;
      if (!(two || (edge && yard && !yard.step))) continue;
      if (two ? unfenced(left.room) && unfenced(right.room) : unfenced(yard.room)) continue;
      const own = [left, right].map((one) => one?.id),
        gaps = openings
          .filter((o) => o.low && own.includes(o.room))
          .map((o) => [o.ns ? o.m : o.k, o.ns ? o.k : o.m, o.w / 2])
          .map(([x, z, half]) => [(x - from[0]) * way[0] + (z - from[1]) * way[2], Math.abs((x - from[0]) * way[2] - (z - from[1]) * way[0]), half])
          .filter(([, off]) => off < 0.15)
          .map(([u, , half]) => [u - half, u + half])
          .sort((a, b) => a[0] - b[0]),
        stand = two ? top : yard.up,
        p = (u, y) => [from[0] + way[0] * u, stand + y, from[1] + way[2] * u],
        count = Math.max(1, Math.round(long / 0.31));
      for (let i = 0; i <= count; i++) {
        const u = (long * i) / count;
        if (!gaps.some(([a, b]) => u > a && u < b)) L(p(u, 0), p(u, 0.55), CY, 0.3, 1.5);
      }
      let u = 0;
      for (const [a, b] of [...gaps, [long, long]]) {
        if (a > u) L(p(u, 0.55), p(Math.min(a, long), 0.55), CY, 0.5, 1.8);
        u = Math.max(u, b);
      }
    }
  } else for (const yard of rooms.filter((q) => q.out && !unfenced(q))) {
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
      y = s.y || 0,
      r = Math.min(c - a, d - b) / 2;
    if (s.kind === "round") {
      ring(x, z, r, y + 0.5, 0.8);
      ring(x, z, r, y, 0.25);
      for (let i = 0; i < 8; i++) {
        const u = i * 0.785,
          p = [x + Math.sin(u) * r, z + Math.cos(u) * r];
        L([p[0], y, p[1]], [p[0], y + 0.5, p[1]], CY, 0.3, 1.5);
      }
    }
    if (s.kind === "pond") {
      ring(x, z, r, y + 0.22, 0.8, 22);
      ring(x, z, r * 0.43, y + 0.5, 0.7, 14);
      ring(x, z, r, y, 0.4, 22);
    }
    if (s.kind === "pool") {
      const h=s.pool_style==="above_ground"?.8:.065;
      const edge=(scale,level,alpha)=>{
        const rx=(c-a)*scale/2,rz=(d-b)*scale/2;
        const points=s.pool_shape==="oval"
          ? Array.from({length:POOL_SIDES},(_,i)=>{
            const angle=i/POOL_SIDES*Math.PI*2;
            return [x+Math.sin(angle)*rx,level,z+Math.cos(angle)*rz];
          })
          : [[x-rx,level,z-rz],[x+rx,level,z-rz],[x+rx,level,z+rz],[x-rx,level,z+rz]];
        points.forEach((p,i)=>L(p,points[(i+1)%points.length],CY,alpha,1.8));
      };
      edge(1,y+h,.75);edge(.88,y+h+.005,.55);
      if(s.pool_style==="above_ground")edge(1,y,.35);
    }
    if (s.kind === "shed") {
      for (const q of [b, d]) {
        L([a, y + 1.15, q], [x, y + 1.5, q], CY, 0.6);
        L([x, y + 1.5, q], [c, y + 1.15, q], CY, 0.6);
      }
      L([x, y + 1.5, b], [x, y + 1.5, d], CY, 0.6);
    }
  }

  behindShell = 1;
  for (const s of arrivals.filter((q) => !q.well)) // nothing says where the floor is open, so the flight below is only outlined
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
  const solidTree = solid.length ? boundsTree(solid.map(solidBounds)) : null;
  const block1 = (ax, ay, az, bx, by, bz, solids = solid, closed = false) => {
    const dx = bx - ax,
      dy = by - ay,
      dz = bz - az;
    if(polyPanels&&polygonWallOcclusion(polyPanels,[ax,ay,az],[bx,by,bz],closed))return 1;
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
    if (solids !== solid) return solids.some((box) => hitsBox(box, ax, ay, az, dx, dy, dz));
    return solidTree && hitsSolids(solidTree, Math.min(ax, bx), Math.min(ay, by), Math.min(az, bz),
      Math.max(ax, bx), Math.max(ay, by), Math.max(az, bz), ax, ay, az, dx, dy, dz);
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
    if (k > 4.5 && k < 9.5) {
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
        const t = polygon&&nx&&nz ? [nx*y-nz*z,x,nz*y+nx*z] : nx ? [nx * y, x, z] : [x, z, nz * y];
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
  const panes = openings.filter((o) => isGlass(o) && !o.inner && !o.low),
    whole = home.rooms.filter((q) => !q.out).map((q) => [q.r, (q.f - f) * (H + 0.2), (q.f - f) * (H + 0.2) + H + (q.f === home.floors.length - 1 ? 0.9 : 0.2)]),
    covers = [...whole, ...items.filter((s) => s.kind === "shed").map((s) => [s.r, s.y || 0, (s.y || 0) + 1.1])],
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
        const foot = o.door ? 0.04 : SILL;
        if (m < o.a || m > o.b || h < foot || h > 2) continue;
        if (o.cast && !letsThrough(o.blind, o.cast.shut, o.cast.tilt, (m - o.a) / (o.b - o.a), (2 - h) / (2 - foot))) return 0;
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
        if ((A[i * 4 + 1] > 4.5 && A[i * 4 + 1] < 9.5) || (!out && !faces)) continue;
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
          const at = ny > 0.5 ? [x + e, y, z + g] : polygon&&nx&&nz?[x-nz*e,y+g,z+nx*e]:[x + (nx ? 0 : e), y + g, z + (nx ? e : 0)];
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
  geo.setAttribute("aC", new T.Float32BufferAttribute(C, 4));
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
    uShell: { value: 0 },
    uAmb: { value: 1 },
    uPic: uni.uPic || { value: NO_PICTURE },
    uSun: { value: new T.Vector3() },
    uFade: { value: 1 },   // how bright the house's own outlines are: the solid look turns them down
  };
  // What isn't shown is put out of sight as a whole, never with a discard here: with one in it, a tablet's graphics chip
  // can no longer skip what is hidden behind something else (19 frames a second instead of 60 on one wall tablet).
  const mat = new T.ShaderMaterial({
    uniforms: u,
    vertexShader: `
    attribute vec4 aA,aC,l0,l1,l2; attribute float ao,sun; uniform vec3 uSun; uniform vec3 uL[${LAMPS}]; uniform vec4 uR[${ROOMS}]; uniform float uH[${ROOMS}];
    varying vec3 vI,vP,vN,vM; varying float vS,vK,vO,vH,vQ; varying vec4 vR,vC; uniform float uOut;
    const vec3 STUFF[${STUFF.length}]=vec3[${STUFF.length}](${STUFF.map((c) => `vec3(${c.map((v) => v.toFixed(3)).join()})`).join()});
    void main(){ vQ=aA.w<.5?1.:aA.w<1.5?uOut:1.-uOut; int i=int(aA.z+.5); vR=uR[i]; vH=uH[i]; vS=aA.x; vK=aA.y; vC=aC; vM=STUFF[int(max(0.,-aA.y)+.5)]; vO=ao; vP=position; vN=normal;
      vI=uL[0]*l0.x+uL[1]*l0.y+uL[2]*l0.z+uL[3]*l0.w+uL[4]*l1.x+uL[5]*l1.y+uL[6]*l1.z+uL[7]*l1.w+uL[8]*l2.x+uL[9]*l2.y+uL[10]*l2.z+uL[11]*l2.w+uSun*sun; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); if(vQ<.004) gl_Position=vec4(0.,0.,2.,1.); }`,
    fragmentShader: `varying vec3 vI,vP,vN,vM; varying float vS,vK,vO,vH,vQ; varying vec4 vR,vC; uniform float uDim,uAmb,uT,uRain,uLook; uniform sampler2D uPic;
    float h1(vec2 p){ return fract(sin(dot(p,vec2(12.98,78.23)))*43758.5); }
    ${COVERS}
    void main(){ vec3 alb=vM*vS; float amb=1.;
      if(vK>.5&&vK<1.5){ float r=floor(vP.x/.17); float j=fract(vP.z/1.3+h1(vec2(r,3.))); float gap=smoothstep(0.,.05,fract(vP.x/.17))*smoothstep(0.,.012,j); alb=mix(vec3(.30,.27,.25),vec3(.40,.35,.31),h1(vec2(r,floor(vP.z/1.3+h1(vec2(r,3.))))))*(.55+.45*gap); }
      else if(vK>1.5&&vK<2.5){ vec2 g=abs(fract(vP.xz/.42)-.5); alb=vec3(.36,.40,.42)*(1.-.4*smoothstep(.47,.49,max(g.x,g.y))); }
      else if(vK>2.5&&vK<3.5){ float n=h1(floor(vP.xz*14.)); alb=vC.a>.5?vC.rgb*(.82+.3*n):mix(vec3(.13,.21,.18),vec3(.2,.3,.24),n); amb=1.25;
        if(uRain>.01) for(int k=0;k<3;k++){ float fk=float(k); vec2 q=vP.xz*1.25+fk*vec2(3.7,9.1); vec2 c=floor(q); float ph=h1(c+fk); float t=fract(uT*.75+ph); vec2 o=vec2(h1(c+t-fract(t)+1.),h1(c+7.))*.6+.2; float d=length(fract(q)-o); alb+=vec3(.25,.6,.7)*uRain*smoothstep(.035,0.,abs(d-t*.34))*(1.-t)*.9; } }
      else if(vK>3.5&&vK<4.5) alb=vec3(.34,.39,.42);
      else if(vK>4.5&&vK<5.5) alb=vec3(0.);
      else if(vK>9.5) alb=cover();
      else if(vK<.5&&vC.a>.5) alb=vC.rgb*vS;
      vec3 c=alb*vI*4.6; c+=alb*vec3(.03,.18,.23)*uAmb*amb*(.25+.75*vO)*(vN.y>.5?1.:.75);
      if(vK>4.5&&vK<5.5) c=vec3(0.,.42,.44); if(vK>5.5&&vK<9.5) c=vec3(.0,.035,.045)*(vN.y>.5?1.:1.8);
      if(vN.y>.5&&(vK>.5&&vK<3.5||vK>9.5)){ c=mix(c,vR.rgb*(.30+.35*vO)+c*.45,vR.a); }
      if(vK<4.5||vK>9.5) c+=vR.rgb*vR.a*.10*vO+vec3(0.,.10,.11)*vH*(.4+.6*vO);
      if(uLook>.5){   // the solid look: one soft light from over the viewer's shoulder, darker in corners and at the feet of things
        float key=.5+.5*max(0.,dot(vN,vec3(.33,.79,.52))), shade=.22+.78*vO*vO;
        vec3 sky=uLook<1.5?vec3(.34,.52,.62):uLook<2.5?vec3(.66,.52,.38):vec3(.10,.24,.52);
        vec3 solid=vK>3.5&&vK<4.5?(uLook<1.5?vec3(.40,.50,.56):uLook<2.5?vec3(.60,.52,.43):vec3(.30,.44,.70)):uLook>2.5?vec3(.34)+alb*.4:alb;
        if(vK>4.5&&vK<5.5) c=uLook<1.5?vec3(0.,.62,.66):uLook<2.5?vec3(.50,.40,.29):vec3(.28,.52,.9);
        else if(vK<5.5||vK>9.5){ vec3 lamp=alb*vI*4.6; c=mix(c,vec3(0.),uLook>2.5?.75:0.)+solid*sky*key*shade*uAmb*1.15+lamp*(uLook>2.5?.5:.15); }
      }
      c=1.-exp(-c*1.55); c=pow(c,vec3(.82)); gl_FragColor=vec4(c*uDim,1.)*vQ; }`,
  });
  const group = new T.Group(),
    mesh = new T.Mesh(geo, mat);
  mesh.frustumCulled = false;
  group.add(mesh);
  const still = new Lines(line.length + 4, uni, u.uDim, u.uShell, u.uFade);
  for (const [a, b, c, al, w, which, covered] of line) still.seg(a, b, c, al, w, 0, which, covered);
  still.end();
  group.add(still.mesh);
  const live = new Lines(1400, uni, u.uDim);
  group.add(live.mesh);
  return {
    f,
    group,
    mesh,
    u,
    rooms,
    inside,
    ...(polygon&&{polygon}),
    slot,
    lamps,
    lampAt,
    openings: openings.filter((o) => !o.inner || o.gate),
    box,
    ground,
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
    last = f === home.floors.length - 1,
    ground = groundOf(home, f),
    P = [],
    N = [],
    K = [],
    Paint = [],
    I = [],
    line = [],
    t = 0.12,
    L = (a, b, al = 0.9, w = 2.2, c = CY) => line.push([a, b, c, al, w]),
    rm = (id) => home.rooms.find((q) => q.id === id),
    // the layout's own roofs, if it has any: walls and ceilings stop under them, and they take the place of the one pitched roof
    R = home.roofs?.length ? roofsOf(home, STOREY, H, RIDGE) : null,
    up = f * STOREY,
    flatRoofs = R?.parts.filter((p) => p.flat && p.f >= f) || [],
    under = ([x, z]) => {
      const top = R?.top(x, z, null, f) ?? -Infinity;
      // The wall meets a flat roof's plane. Sloped roofs keep the clearance used by their infill.
      return top - up - (flatRoofs.some((p) => p.eave === top && p.at(x, z) === top) ? 0 : .03);
    },
    lid = (...spots) => {
      const highs = spots.map(under).filter(Number.isFinite);
      return highs.length ? Math.min(...highs) : Infinity;
    };
  const quad = (p, n, k, r, paint = [0,0,0,0]) => {
    const i = P.length / 3;
    for (const q of p) {
      P.push(...q);
      N.push(...n);
      K.push(k, r);
      Paint.push(...paint);
    }
    I.push(i, i + 1, i + 2);
    if (p.length > 3) I.push(i, i + 2, i + 3);
  };
  const envelope=floor=>{
      const checked=home.rooms.some(r=>r.f===floor&&r.angle_pair)?diagonalPairs(home,floor):null;
      return checked?.ok&&checked.geometry?polygonCardinalOuter(checked.geometry)||[]:wallsOf(home,floor).filter(s=>s.outer);
    },
    outer=F.polygon?polygonCardinalOuter(F.polygon)||[]:envelope(f),
    below=f>0?envelope(f-1):[],above=!last?envelope(f+1):[],
    // Only the visible ledges need an outline. Subtract coincident wall runs
    // from neighbouring storeys, including partial overlap on irregular plans.
    exposed = (s, neighbours) => neighbours.reduce((runs, q) => {
      if (s.o !== q.o || Math.abs(s.c - q.c) > .025 || exteriorSide(s) !== exteriorSide(q)) return runs;
      return runs.flatMap(([a, b]) => q.b <= a || q.a >= b ? [[a,b]] : [[a,Math.min(b,q.a)],[Math.max(a,q.b),b]].filter(([u,v]) => v-u > .001));
    }, [[s.a,s.b]]),
    ends = new Map(),
    holes = home.openings
      .filter((o) => !o.inner && rm(o.room)?.f === f && !rm(o.room).out)
      .map((o) => {
        const [a, b, c, d] = rm(o.room).r,
          ns = "NS".includes(o.side),
          m = (ns ? a : b) + (ns ? c - a : d - b) * o.at;
        return { o, ns, m, k: { N: b, S: d, W: a, E: c }[o.side] };
      });
  if (R) fitRoofs(R, floor => (floor === f ? outer : envelope(floor)).map(s => {
    const x=s.o==="x", r=s.rooms[0].r;
    return {alongX:x,at:s.c,way:s.c>(x?r[1]+r[3]:r[0]+r[2])/2?1:-1,from:s.a,to:s.b};
  }));
  for (const s of outer) {
    const x = s.o === "x",
      r = s.rooms[0].r,
      mid = x ? (r[1] + r[3]) / 2 : (r[0] + r[2]) / 2,
      sg = s.c > mid ? 1 : -1,
      k = s.c + sg * t,
      p = (u, y, e = 0) => (x ? [u, y, k + sg * e] : [k + sg * e, y, u]),
      n = x ? [0, 0, sg] : [sg, 0, 0],
      slot = F.slot.get(s.rooms[0].id),
      colour = s.rooms[0].exterior?.[exteriorSide(s)],
      paint = validPaint(colour) ? [...paintOf(colour),OUTSIDE[home.outside?.walls?.is] || 1] : [0,0,0,0];
    // The closed storeys sit STOREY apart, with H-tall rooms. Skin the
    // thickness of the upper floor down to the ceiling below, in the upper
    // wall's own material. This also follows a stepped-back upper footprint
    // instead of adding a parapet to a lower terrace. Only the closed shell
    // uses this foot: interior walls, garden levels and floor movement stay put.
    const slab = f > 0 ? H - STOREY : 0;
    // where the ground outside is lower than the floor, the wall goes down to it
    const foot = ground.uneven ? Math.min(slab, ...[0.02, 0.25, 0.5, 0.75, 0.98].map((u) => ground.at(...(x ? [s.a + (s.b - s.a) * u, k + sg * 0.1] : [k + sg * 0.1, s.a + (s.b - s.a) * u])))) : slab;
    const A = s.a - t,
      B = s.b + t,
      mine = holes.filter((h) => h.ns === x && Math.abs(h.k - s.c) < 0.03 && h.m > s.a && h.m < s.b).sort((a, b) => a.m - b.m);
    // a window in a wall that the slope cuts through is a roof window: it lies in the slope, and the wall behind it is whole
    if (R) for (const h of mine.filter((one) => !one.o.door)) {
      const pane = rooflight(R, x, s.c, h.m, h.o.w, up, 2.05, 1.1, f);
      if (!pane) continue;
      mine.splice(mine.indexOf(h), 1);
      quad(pane.p, pane.n, 1, slot); // its frame is drawn with the other windows', as it may be open
    }
    let u = A;
    const top = (u) => lid(x ? [u, s.c] : [s.c, u], x ? [u, k] : [k, u]),
      wall = (a, b, y0, y1, what = 0, e = 0, look = paint) => {
        if (b - a <= 0.001) return;
        if (!R) return quad([p(a, y0, e), p(b, y0, e), p(b, y1, e), p(a, y1, e)], n, what, slot, look);
        for (const [u, v] of roofRuns(R, a, b, x)) {
          const t0 = Math.max(y0, Math.min(y1, top(u + 1e-4))), t1 = Math.max(y0, Math.min(y1, top(v - 1e-4)));
          if (t0 - y0 > 0.01 || t1 - y0 > 0.01) quad([p(u, y0, e), p(v, y0, e), p(v, t1, e), p(u, t0, e)], n, what, slot, look);
        }
      },
      // the line along the top of a wall, only where the wall gets that high
      rim = (a, b, y, al, w) => {
        if (!R) return L(p(a, y, 0.01), p(b, y, 0.01), al, w);
        // a gable end is one plain wall: no line where a storey or a room behind it stops
        let from = null;
        for (const [u, v] of roofRuns(R, a, b, x)) {
          const full = top((u + v) / 2) >= y - 0.01 && !onGable(R, x, s.c, (u + v) / 2, f);
          if (full && from === null) from = u;
          if (!full && from !== null) (L(p(from, y, 0.01), p(u, y, 0.01), al, w), (from = null));
        }
        if (from !== null) L(p(from, y, 0.01), p(b, y, 0.01), al, w);
      };
    for (const h of mine) {
      const a = Math.max(u, h.m - h.o.w / 2),
        b = Math.min(B, h.m + h.o.w / 2),
        y0 = h.o.door ? 0 : 0.9,
        y1 = 2.05;
      wall(u, a, foot, H);
      if (y0 > foot) wall(a, b, foot, y0);
      wall(a, b, y1, H);
      const glass = !h.o.door || h.o.style === "french" || h.o.style === "sliding";
      wall(a, b, y0, y1, glass ? 1 : 3, -0.05, [0,0,0,0]);
      if (!h.o.door) {
        const q = (a + b) / 2, to = Math.min(y1, top(q));
        if (to > y0) L(p(q, y0, 0.01), p(q, to, 0.01), 0.5, 1.6);
      }
      u = b;
    }
    wall(u, B, foot, H);
    for (const [a,b] of exposed(s,above)) rim(a, b, H, last ? 0.5 : 0.95, 2.4);
    for (const [a,b] of exposed(s,below)) f > 0 ? rim(a, b, foot + 0.01, 0.55, 2) : L(p(a, foot + 0.01, 0.01), p(b, foot + 0.01, 0.01), 0.55, 2);
    for (const e of [s.a, s.b]) {
      const q = x ? [e, s.c] : [s.c, e],
        id = q.map((v) => Math.round(v * 20)).join(),
        c = ends.get(id) || { q, foot: 0, top: H };
      c.top = Math.min(c.top, top(e));
      c[s.o] = sg;
      c.foot = Math.min(c.foot, foot);
      ends.set(id, c);
    }
  }
  for (const { q, x, z, foot, top } of ends.values())
    if (x && z && R) {
      // a corner of a room behind a gable end isn't a corner of the house, and one under a slope stops clear of it
      if (onGable(R, true, q[1], q[0], f, true) || onGable(R, false, q[0], q[1], f, true)) continue;
      const roof = lid([q[0] + z * t * 1.1, q[1] + x * t * 1.1]), high = Math.min(top, roof - (roof < H + 0.1 ? 0.3 : 0.05));
      if (high - foot > 0.05) L([q[0] + z * t * 1.1, foot, q[1] + x * t * 1.1], [q[0] + z * t * 1.1, high, q[1] + x * t * 1.1], 0.95, 2.4);
    } else if (x && z && top > foot) L([q[0] + z * t * 1.1, foot, q[1] + x * t * 1.1], [q[0] + z * t * 1.1, top, q[1] + x * t * 1.1], 0.95, 2.4);
  const ceiling=F.polygon?inside.filter((room,i)=>!room.angle_pair||inside.findIndex(q=>q.angle_pair===room.angle_pair)===i):inside;
  const flat = (a, b, c, d) => quad([[a, H, b], [c, H, b], [c, H, d], [a, H, d]], [0, 1, 0], 4, 0);
  // A level roof at ceiling height already supplies this surface.
  const coveredCeiling = flatRoofs.filter((p) => Math.abs(p.eave - up - H) < 1e-6).map(({a, b, c, d}) => [a, b, c, d]);
  for (const {
    r: [a, b, c, d],
  } of ceiling) {
    if (!R) {
      flat(a - t, b - t, c + t, d + t);
      continue;
    }
    for (const r of around([a - t, b - t, c + t, d + t], coveredCeiling))
      for (const tile of roofCeilingTiles(R, r, f, up, H)) flat(...tile);
  }
  if (R) {
    const sides = { N: null, S: null }, wallOn = (alongX, where, u) => outer.some((s) => (s.o === "x") === alongX && Math.abs(s.c - where) < 0.3 && u > s.a - t - 0.01 && u < s.b + t + 0.01);
    for (const side of ["N", "S"]) sides[side] = validPaint(home.outside?.roof_sides?.[side]) ? [...paintOf(home.outside.roof_sides[side]), 1] : [0,0,0,0];
    for (const part of R.parts.filter((one) => one.f === f)) {
      const made = roofFaces(R, part, up, H, STOREY, wallOn);
      for (const face of made.faces) quad(face.p, face.n, face.k, 0, face.side ? sides[face.side] : [0,0,0,0]);
      for (const [a, b, al, w] of made.edges) L(a, b, al, w);
    }
  }
  if (last && !R) {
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
      n = [(m - b) / l, (h - y) / l],
      roofPaint = (side) => validPaint(home.outside?.roof_sides?.[side]) ? [...paintOf(home.outside.roof_sides[side]),1] : [0,0,0,0];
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
      roofPaint("N"),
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
      roofPaint("S"),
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
    /* solar panels on the roof, in as many columns and rows as fit on that side of it */
    const panels = home.outside?.solar?.side, roofTilt = Number.isFinite(home.outside?.solar?.tilt)?Math.max(0,Math.min(30,home.outside.solar.tilt))*Math.PI/180:0,
      cols = Math.floor((c - a - 0.7) / 1.05),
      rows = Math.min(2, Math.floor((l - 0.35) / 1.2));
    for (const [side, eave, way] of panels && cols > 0 && rows > 0 ? [["front", b, -1], ["back", d, 1]] : []) {
      if (panels !== "both" && panels !== side) continue;
      const tall = Math.min(1.6, (l - 0.35) / rows),
        from = (l - tall * rows) / 2,
        left = (a + c) / 2 - (cols * 1.05) / 2,
        // a point on this slope: so far along the ridge and so far up from the eaves, lying just over the tiles
        on = (x, up, lift = 0.05) => [x, y + ((h - y) * up) / l + n[0] * lift, eave + ((m - eave) * up) / l + n[1] * way * lift];
      for (let i = 0; i < cols; i++)
        for (let j = 0; j < rows; j++) {
          const [p, q, s, t] = [left + i * 1.05 + 0.03, left + (i + 1) * 1.05 - 0.03, from + j * tall + 0.03, from + (j + 1) * tall - 0.03],
            panelPoint=(x,u)=>on(x,u,.05+(u-s)*Math.tan(roofTilt)), edge = [panelPoint(p, s), panelPoint(q, s), panelPoint(q, t), panelPoint(p, t)];
          quad(edge, [0, n[0]*Math.cos(roofTilt)-n[1]*Math.sin(roofTilt), (n[1]*Math.cos(roofTilt)+n[0]*Math.sin(roofTilt))*way], 5, 0);
          edge.forEach((w, k) => L(w, edge[(k + 1) % 4], 0.6, 1.5));
          for (const u of [1 / 3, 2 / 3]) L(panelPoint(p + (q - p) * u, s), panelPoint(p + (q - p) * u, t), 0.18, 1.1);
          for (const u of [0.25, 0.5, 0.75]) L(panelPoint(p, s + (t - s) * u), panelPoint(q, s + (t - s) * u), 0.18, 1.1);
        }
    }
    L([a, h, m], [c, h, m], 1, 2.8);
    L([a, y, b], [c, y, b], 0.9, 2.4);
    L([a, y, d], [c, y, d], 0.9, 2.4);
  }
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.Float32BufferAttribute(P, 3));
  g.setAttribute("normal", new T.Float32BufferAttribute(N, 3));
  g.setAttribute("aK", new T.Float32BufferAttribute(K, 2));
  g.setAttribute("aPaint", new T.Float32BufferAttribute(Paint,4));
  g.setIndex(I);
  const { walls, roof, doors } = home.outside || {},
    painted = Object.fromEntries(
      [
        ["uWalls", walls, walls && (OUTSIDE[walls.is] || 1)],
        ["uRoof", roof, 1],
        ["uDoors", doors, 1],
      ].map(([k, look, how]) => [k, { value: look?.colour ? new T.Vector4(...paintOf(look.colour), how) : new T.Vector4(0, 0, 0, 0) }]),
    );
  const u = { ...uni, uCut: { value: 0 }, uWallY: { value: f * STOREY }, uWallHeight: { value: (home.floors.length - 1) * STOREY + H }, uW: { value: Array.from({ length: ROOMS }, () => new T.Vector3()) }, uLine: { value: 0 }, uSun: { value: new T.Vector3() }, uWay: { value: new T.Vector3(0, -1, 0) }, ...painted };
  const mesh = new T.Mesh(
    g,
    new T.ShaderMaterial({
      side: T.DoubleSide,
      uniforms: u,
      vertexShader: `attribute vec2 aK; attribute vec4 aPaint; varying vec4 vPaint; uniform vec3 uW[${ROOMS}]; varying vec3 vP,vN,vW; varying float vK; void main(){ vP=position; vN=normal; vK=aK.x; vPaint=aPaint; vW=uW[int(aK.y+.5)]; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
      fragmentShader: `varying vec3 vP,vN,vW; varying vec4 vPaint; varying float vK; uniform float uCut,uWallY,uWallHeight,uLook; uniform vec3 uSun,uWay; uniform vec4 uWalls,uRoof,uDoors;
      float h1(vec2 p){ return fract(sin(dot(p,vec2(12.98,78.23)))*43758.5); }
      vec3 made(vec4 paint){ vec2 p=vec2(abs(vN.x)>.5?vP.z:vP.x,vP.y+uWallY); vec3 c=paint.rgb;
        if(paint.w<1.5) return c*(.96+.06*h1(floor(p*40.)));
        if(paint.w<2.5){ float r=floor(p.y/.1); vec2 q=vec2(p.x/.3+mod(r,2.)*.5,p.y/.1),g=abs(fract(q)-.5); return c*(.74+.5*h1(floor(q)))*(1.-.5*max(smoothstep(.45,.485,g.x),smoothstep(.36,.46,g.y))); }
        if(paint.w<3.5){ float r=floor(p.y/.24); vec2 q=vec2(p.x/(.34+.2*h1(vec2(r,1.)))+h1(vec2(r,5.)),p.y/.24),g=abs(fract(q)-.5); return c*(.68+.55*h1(floor(q)))*(1.-.5*max(smoothstep(.46,.49,g.x),smoothstep(.44,.48,g.y))); }
        return c*(.55+.45*smoothstep(0.,.18,fract(p.y/.16)))*(.9+.16*h1(vec2(floor(p.y/.16),2.))); }
      void main(){ if(vP.y>uCut) discard; float lit=.62+.38*abs(vN.x)+.25*max(0.,vN.z); float wallY=smoothstep(0.,uWallHeight,vP.y+uWallY); vec3 c=vec3(.004,.030,.040)*lit*(1.-.35*wallY)*2.1;
      if(vK>.5&&vK<1.5){ float y=max(0.,(vP.y-.9)/1.15); c=vec3(.004,.05,.062)*(.6+.8*y)+vW*(.62+.5*(1.-y)); }
      else if(vK>1.5&&vK<2.5){ float r=abs(fract(vP.y/.17)-.5); c=vec3(.004,.034,.044)*(vN.z>0.?1.35:.8)*(.72+.5*smoothstep(.5,.4,r)); }
      else if(vK>2.5&&vK<3.5) c=vec3(.006,.058,.070);
      else if(vK>4.5) c=vec3(.004,.020,.062)*(vN.z>0.?1.6:1.);
      else if(vK>3.5) c=vec3(.003,.024,.032);
      vec4 wallPaint=vPaint.w>.5?vPaint:uWalls;
      if(vK<.5&&wallPaint.w>.5) c=made(wallPaint)*lit*.62*(1.-.25*wallY);
      else if(vK>1.5&&vK<2.5&&(vPaint.w>.5||uRoof.w>.5)) c=(vPaint.w>.5?vPaint.rgb:uRoof.rgb)*(vN.z>0.?.7:.5)*(.72+.5*smoothstep(.5,.4,abs(fract(vP.y/.17)-.5)));
      else if(vK>2.5&&vK<3.5&&uDoors.w>.5) c=uDoors.rgb*.8;
      if(vK<.5||vK>1.5) c+=vec3(.05,.075,.08)*uSun*max(0.,dot(vN,uWay))*(vK>4.5?1.5:vK>1.5&&vK<2.5?.55+.45*smoothstep(.5,.4,abs(fract(vP.y/.17)-.5)):1.);
      if(uLook>.5&&(vK<.5||vK>1.5&&vK<2.5)&&wallPaint.w<.5){ vec3 sky=uLook<1.5?vec3(.30,.48,.58):uLook<2.5?vec3(.62,.48,.34):vec3(.09,.22,.50);
        float key=.45+.55*max(0.,dot(vN,vec3(.33,.79,.52))); c+=sky*key*(vK<.5?.17*(1.-.3*wallY):.07); }
      // A soft exterior fill reveals material colours without altering the interior or sky.
      c*=1.45; c+=vec3(.009,.012,.013)*lit;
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
  constructor(max, uni, dim, shell = { value: 0 }, fade = { value: 1 }) {
    this.max = max;
    const g = (this.g = new T.InstancedBufferGeometry());
    g.setAttribute("position", new T.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3));
    g.setIndex([0, 1, 2, 0, 2, 3]);
    for (const [k, n] of [
      ["iA", 3],
      ["iB", 3],
      ["iC", 4],
      ["iW", 4],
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
        uniforms: { ...uni, uDim: dim, uShell: shell, uFade: fade },
        vertexShader: `attribute vec3 iA,iB; attribute vec4 iC,iW; uniform vec2 uRes; uniform float uPx,uOut,uShell; varying float vS,vL,vQ; varying vec4 vC; varying float vF; varying vec3 vB;
        void main(){ vec4 A=projectionMatrix*modelViewMatrix*vec4(iA,1.),B=projectionMatrix*modelViewMatrix*vec4(iB,1.); vec2 s=(B.xy/B.w-A.xy/A.w)*uRes; float l=length(s); vec2 d=l>1e-4?s/l:vec2(1.,0.),n=vec2(-d.y,d.x); vec4 P=mix(A,B,position.x); P.xy+=(n*position.y+d*(position.x*2.-1.)*.3)*iW.x*2.2*uPx/uRes*P.w; P.z-=.0006*P.w; gl_Position=P; vS=position.y; vL=position.x; vC=iC; vF=iW.y; vQ=(iW.z<.5||iW.z>2.5?1.:iW.z<1.5?uOut:1.-uOut)*(1.-iW.w*uShell); vB=vec3(P.y,P.w,iW.z>2.5?1.:0.); }`,
        fragmentShader: `varying float vS,vL,vF,vQ; varying vec4 vC; varying vec3 vB; uniform float uT,uDim,uFade; uniform vec2 uLow; void main(){ float d=abs(vS); float a=(smoothstep(.42,.16,d)+.22*pow(1.-d,2.))*vC.a*uDim*uFade; if(vF>.5) a*=.12+1.6*pow(max(0.,1.-abs(fract(vL-uT*vF)-.5)*2.6),3.); a*=vQ; if(vB.z>.5) a*=clamp((vB.x/vB.y-uLow.x)/uLow.y,0.,1.); gl_FragColor=vec4(vC.rgb*a+vec3(a*a*.18),0.); }`,
      }),
    );
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = 3;
    this.n = 0;
  }
  start() {
    this.n = 0;
  }
  seg(a, b, c = CY, al = 1, w = 2, flow = 0, part = 0, covered = 0) {
    const i = this.n;
    if (i >= this.max) return;
    this.n++;
    this.iA.array.set(a, i * 3);
    this.iB.array.set(b, i * 3);
    this.iC.array.set([c[0], c[1], c[2], al], i * 4);
    this.iW.array.set([w, flow, part, covered], i * 4);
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
/* A camera's view as flat pieces: one fan on level ground. On ground that goes up and down, small pieces, each at the height of the
   ground under it. Each is four corners, or three. */
function spread(ground, { x, z, edge }, y) {
  const out = [];
  for (let k = 1; k < edge.length; k++) {
    const [p, q] = [edge[k - 1], edge[k]];
    if (!ground.uneven) {
      out.push([[x, y, z], [p[0], y, p[1]], [q[0], y, q[1]]]);
      continue;
    }
    const n = Math.max(1, Math.min(60, Math.ceil(Math.max(Math.hypot(p[0] - x, p[1] - z), Math.hypot(q[0] - x, q[1] - z)) / 0.25))),
      on = ([a, b], u) => [x + (a - x) * u, z + (b - z) * u];
    for (let i = 0; i < n; i++) {
      const [a, b, c, d] = [on(p, i / n), on(p, (i + 1) / n), on(q, (i + 1) / n), on(q, i / n)],
        h = y + ground.at((a[0] + b[0] + c[0] + d[0]) / 4, (a[1] + b[1] + c[1] + d[1]) / 4);
      out.push((i ? [a, b, c, d] : [a, b, c]).map(([u, w]) => [u, h, w]));
    }
  }
  return out.flatMap((piece) => (piece.length > 3 ? [piece.slice(0, 3), [piece[0], piece[2], piece[3]]] : [piece]));
}
export function sights(home, f, uni, dim) {
  const cameras = home.cameras.filter((camera) => home.rooms.find((room) => room.id === camera.room).f === f).flatMap(lensesOf).slice(0, 16),
    walls = wallsOf(home, f),
    ground = groundOf(home, f),
    at = [],
    way = [];
  const views = cameras.map((camera, i) => {
    const { x, z, edge } = sightOf(home, camera, walls);
    for (const p of spread(ground, { x, z, edge }, 0.05).flat()) {
      at.push(...p);
      way.push(Math.hypot(p[0] - x, p[2] - z), camera.far, i);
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
    const at = spread(groundOf(home, F.f), { x, z, edge }, 0.035).flat(2);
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
      uEye: { value: new T.Vector3(x, Math.max(0.4, camera.h) + (camera.lift || 0), z) },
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
        void main(){ vec2 q=vP.xz-uEye.xz; float ahead=dot(q,uAim),side=dot(q,vec2(-uAim.y,uAim.x)),c=cos(uLens.z),s=sin(uLens.z),h=max(.05,uEye.y-vP.y+.035);
          float f=ahead*c+h*s,up=ahead*s-h*c; vec2 n;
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
        const [l, t, r, b] = camera.part || [0, 0, 1, 1], // only this lens's piece of it
          full = [image.naturalWidth || 640, image.naturalHeight || 360],
          from = [l * full[0], t * full[1], (r - l) * full[0], (b - t) * full[1]],
          w = Math.min(640, Math.round(from[2])),
          h = Math.round((w * from[3]) / from[2]);
        if (canvas.width !== w || canvas.height !== h) {
          canvas.width = w;
          canvas.height = h;
          map.dispose();
        }
        canvas.getContext("2d").drawImage(image, ...from, 0, 0, w, h);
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
      return [X, y + (piece.y || 0), Z];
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
  const cx = w / 2,
    cz = d / 2,
    size = Math.min(w, d);
  /* wisps rising from a point: steam, mist or warm air */
  const wisps = (n, from, high, spread, colour, al, speed = 0.4) => {
    for (let i = 0; i < n; i++) {
      const u = (clock * speed + i / n) % 1,
        a = i * 2.4;
      let last;
      for (let j = 0; j <= 5; j++) {
        const v = u * 0.7 + (j / 5) * 0.3,
          q = p(cx + Math.sin(a) * spread * (0.3 + v) + Math.sin(v * 9 + clock * 1.4 + i) * 0.018, from + v * high, cz + Math.cos(a) * spread * (0.3 + v));
        if (last) L.seg(last, q, colour, Math.sin(Math.min(1, v) * Math.PI) * al * k, 2.2);
        last = q;
      }
    }
  };
  if (piece.kind === "kettle") {
    loop(cx, 0.03, cz, size * 0.46, 0, HEED, (0.7 + 0.3 * Math.sin(clock * 5)) * k, 3, 18);
    wisps(4, 0.24, 0.42, 0.05, ICE, 0.75, 0.55);
    return [p(cx, 0.12, cz), [0.5 * k, 0.17 * k, 0.04 * k], 1.1];
  }
  if (piece.kind === "coffee") {
    L.path([p(w * 0.2, 0.3, d * 0.93), p(w * 0.8, 0.3, d * 0.93)], CY, k, 3);
    L.seg(p(cx, 0.2, d * 0.68), p(cx, 0.12, d * 0.68), [0.8, 0.45, 0.2], 0.9 * k, 2.6, 1.6);
    wisps(3, 0.14, 0.4, 0.04, ICE, 0.6);
    return [p(cx, 0.25, d), [0.05 * k, 0.32 * k, 0.36 * k], 1.1];
  }
  if (piece.kind === "microwave") {
    const f = 0.8 + 0.2 * Math.sin(clock * 6);
    L.path([p(0.03, 0.04, d), p(w * 0.73, 0.04, d), p(w * 0.73, 0.26, d), p(0.03, 0.26, d), p(0.03, 0.04, d)], [1, 0.75, 0.35], 0.9 * k, 2.6);
    loop(w * 0.38, 0.05, d * 0.5, size * 0.3, 0, [1, 0.75, 0.35], 0.8 * k, 2, 6, clock * 0.4, clock * 0.4 + 0.5);
    return [p(w * 0.38, 0.15, d + 0.08), [0.5 * k * f, 0.34 * k * f, 0.12 * k], 1.3];
  }
  if (piece.kind === "toaster") {
    for (const z of [0.31, 0.69]) L.seg(p(w * 0.12, 0.2, d * z), p(w * 0.88, 0.2, d * z), HEED, (0.75 + 0.25 * Math.sin(clock * 3 + z * 9)) * k, 3.4);
    wisps(3, 0.2, 0.3, 0.06, warm, 0.5);
    return [p(cx, 0.24, cz), [0.45 * k, 0.14 * k, 0.03 * k], 1];
  }
  if (piece.kind === "purifier") {
    for (let i = 0; i < 3; i++) {
      const u = (clock * 0.35 + i / 3) % 1;
      loop(cx, 0.56 + u * 0.5, cz, size * (0.3 + u * 0.55), 0, CY, (1 - u) * 0.95 * k, 2.4, 20, clock * 0.1 + i * 0.2, clock * 0.1 + i * 0.2 + 0.8);
    }
    for (let i = 0; i < 3; i++) {
      const u = 1 - ((clock * 0.4 + i / 3) % 1);
      loop(cx, 0.04 + 0.05 * i, cz, size * (0.55 + u * 0.5), 0, [0.3, 0.7, 1], (1 - u) * 0.55 * k, 1.8, 20);
    }
    return [p(cx, 0.5, cz), [0, 0.32 * k, 0.4 * k], 1.8];
  }
  if (piece.kind === "diffuser") {
    wisps(7, 0.18, 0.62, 0.11, [0.62, 0.8, 1], 0.7, 0.28);
    loop(cx, 0.036, cz, size * 0.56, 0, [0.75, 0.5, 1], (0.65 + 0.25 * Math.sin(clock * 1.1)) * k, 2.6, 18);
    return [p(cx, 0.12, cz), [0.26 * k, 0.2 * k, 0.46 * k], 1.3];
  }
  if (piece.kind === "fan") {
    const r = size * 0.44,
      z = d * 0.56;
    loop(cx, 0.92, z, r, 1, CY, 0.7 * k, 2.4, 24);
    for (let i = 0; i < 3; i++) {
      const a = clock * 1.9 + i / 3;
      loop(cx, 0.92, z, r * 0.86, 1, ICE, 0.75 * k, 3, 6, a, a + 0.13);
      L.seg(p(cx, 0.92, z), p(cx + Math.sin(a * 6.2832) * r * 0.86, 0.92 + Math.cos(a * 6.2832) * r * 0.86, z), CY, 0.85 * k, 3);
      const u = (clock * 0.7 + i / 3) % 1;
      loop(cx, 0.92, d * 0.7 + u * 0.95, r * (0.55 + u * 0.5), 1, [0.35, 0.8, 1], (1 - u) * 0.6 * k, 1.8, 18);
    }
    return [p(cx, 0.92, d), [0, 0.26 * k, 0.34 * k], 1.8];
  }
  if (piece.kind === "heater") {
    for (let i = 0; i < 5; i++) L.seg(p(w * (0.1 + i * 0.2), 0.12, d * 0.9), p(w * (0.1 + i * 0.2), 0.58, d * 0.9), warm, (0.6 + 0.3 * Math.sin(clock * 2 + i)) * k, 3);
    wisps(6, 0.62, 0.5, w * 0.4, warm, 0.85, 0.32);
    return [p(cx, 0.4, d + 0.1), [0.55 * k, 0.17 * k, 0.03 * k], 1.9];
  }
  if (piece.kind === "wallspeaker") {
    // sound coming off the wall: rings opening outwards from the puck
    const beat = 0.6 + 0.4 * Math.abs(Math.sin(clock * 3.1));
    loop(cx, 0.98, d + 0.01, size * 0.5, 1, ICE, beat * k, 3, 18);
    for (let i = 0; i < 3; i++) {
      const u = (clock * 0.45 + i / 3) % 1;
      loop(cx, 0.98, d + 0.02 + u * 0.4, size * 0.5 + u * 0.3, 1, [0.55, 0.45, 1], (1 - u) * 0.9 * k, 2.6, 26);
    }
    return [p(cx, 0.98, d + 0.2), [0.2 * k * beat, 0.18 * k * beat, 0.5 * k * beat], 1.2];
  }
  if (piece.kind === "speaker") {
    // sound going out, and the notes of it going up: that something is playing, never how loud each beat really is
    const beat = 0.6 + 0.4 * Math.abs(Math.sin(clock * 3.1));
    loop(cx, size + 0.02, cz, size * 0.48, 0, ICE, beat * k, 3, 18);
    for (let i = 0; i < 3; i++) {
      const u = (clock * 0.45 + i / 3) % 1;
      loop(cx, 0.03, cz, size * 0.6 + u * 0.75, 0, [0.55, 0.45, 1], (1 - u) * 0.9 * k, 2.6, 26);
    }
    for (let i = 0; i < 2; i++) {
      const u = (clock * 0.3 + i / 2) % 1,
        x = cx + (i ? 0.13 : -0.13) + Math.sin(u * 7 + i) * 0.05,
        y = size + 0.12 + u * 0.55,
        al = Math.sin(u * Math.PI) * k;
      loop(x, y, cz, 0.026, 1, ICE, al, 3.4, 8);
      L.path([p(x + 0.026, y, cz), p(x + 0.026, y + 0.12, cz), p(x + 0.075, y + 0.095, cz)], ICE, al, 2.6);
    }
    return [p(cx, 0.2, cz), [0.2 * k * beat, 0.18 * k * beat, 0.5 * k * beat], 1.7];
  }
  if (piece.kind === "vacuum") {
    // it is out of its dock and at work. Where in the room, it doesn't say, so it only ever circles in front of its dock
    const a = clock * 0.7,
      R = 0.42,
      x = cx + Math.sin(a) * R,
      z = d + 0.35 + Math.cos(a) * R,
      r = Math.min(w / 2, 0.17);
    loop(x, 0.06, z, r, 0, CY, k, 3, 20);
    loop(x, 0.1, z, r * 0.4, 0, ICE, 0.9 * k, 2.6, 12);
    loop(cx, 0.02, d + 0.35, R, 0, CY, 0.7 * k, 5, 14, (a - 2.4) / 6.2832, a / 6.2832);
    return [p(x, 0.1, z), [0, 0.32 * k, 0.36 * k], 1.3];
  }
  if (piece.kind === "tree") {
    const r = size / 2;
    for (let i = 0; i < 34; i++) {
      const u = (i + 0.5) / 34,
        a = u * 6.2832 * 5,
        R = r * (1 - u) * 0.98 + 0.02,
        q = p(cx + Math.sin(a) * R, 0.3 + u * 1.0, cz + Math.cos(a) * R),
        c = FAIRY[i % FAIRY.length];
      L.seg(q, [q[0], q[1] + 0.012, q[2]], c, (0.45 + 0.55 * Math.sin(clock * 2.2 + i * 1.7)) * 1.5 * k, 4.6);
    }
    L.seg(p(cx, 1.32, cz), p(cx, 1.42, cz), [1, 0.85, 0.4], 1.4 * k, 6);
    return [p(cx, 0.8, cz), [0.4 * k, 0.26 * k, 0.1 * k], 2.4];
  }
  return work(piece, { L, p, loop, wisps, screen, w, d, seed }, { CY, ICE, HEED }, k, clock);
}

/* The colours of fairy lights, along the eaves and on a tree. */
export const FAIRY = [
  [1, 0.24, 0.16],
  [1, 0.72, 0.22],
  [0.2, 1, 0.45],
  [0.25, 0.6, 1],
  [0.95, 0.35, 0.95],
];

/* The weather and the time of year, over and round the house: `box` is the house [x0, z0, x1, z1], `yard` the whole plot, `high` the
   eaves. Each is drawn with a few dozen lines at most. open: the walls are off, so nothing falls inside them. */
export function outdoors(L, { box, yard, high, top, edges, sky, season, open, k = 1 }, clock) {
  const [a, b, c, d] = box,
    [ya, yb, yc, yd] = yard,
    w = yc - ya,
    h = yd - yb,
    hold = (x, z) => x > a - 0.25 && x < c + 0.25 && z > b - 0.25 && z < d + 0.25,
    tall = open ? 2.6 : top + 2.6,
    slope = (z) => top - (Math.abs(z - (b + d) / 2) / ((d - b) / 2 + 0.28)) * (top - high),
    fall = (n, speed, draw, seed = 0) => {
      for (let i = 0; i < n; i++) {
        const u = ((i * 7.31 + seed) % 1) * 0.999,
          x = ya + ((i * 3.77 + seed) % 1) * w,
          z = yb + ((i * 5.13 + seed) % 1) * h,
          t = (clock * speed * (0.8 + u * 0.4) + u * 9.7) % 1,
          floor = hold(x, z) ? (open ? -1 : slope(z)) : 0;
        if (floor < 0) continue;
        draw(x, floor + (tall - floor) * (1 - t), z, t, i, floor);
      }
    };
  const lean = sky.wind * 0.55;
  if (sky.rain > 0.02) fall(Math.round(40 + 70 * sky.rain), open ? 1.5 : 0.8, (x, y, z, t) => L.seg([x + lean * (1 - t), y, z], [x + lean * (1 - t) - lean * 0.16, y + 0.3, z], [0.4, 0.85, 1], 0.42 * k * (0.6 + 0.4 * sky.rain), 1.3));
  if (sky.snow > 0.02) fall(Math.round(90 * sky.snow), 0.13, (x, y, z, t, i) => { const X = x + Math.sin(clock * 0.8 + i) * 0.16 + lean * (1 - t); L.seg([X, y, z], [X, y + 0.02, z], ICE, 0.85 * k, 3.6); });
  if (sky.storm && clock % 7 < 0.22) {
    let p = [ya + ((Math.floor(clock / 7) * 0.37) % 1) * w, tall + 1, yb + h * 0.1];
    for (let i = 0; i < 7; i++) {
      const q = [p[0] + (((i * 5.7 + Math.floor(clock / 7)) % 1) - 0.5) * 1.1, p[1] - (tall + 1) / 7, p[2]];
      L.seg(p, q, [0.8, 0.9, 1], 1.5 * k, 5);
      p = q;
    }
  }
  if (sky.wind > 0.05) for (let i = 0; i < Math.round(5 + 9 * sky.wind); i++) {
    const u = (clock * (0.16 + 0.22 * sky.wind) + i * 0.37) % 1.3,
      z = yb + ((i * 0.61) % 1) * h,
      y = 0.4 + ((i * 0.43) % 1) * (open ? 1.6 : top),
      long = 1.4 + sky.wind;
    let last;
    if (open && z > b - 0.3 && z < d + 0.3) continue;
    for (let j = 0; j <= 7; j++) {
      const x = ya - 1 + u * (w + 2) - (j / 7) * long,
        q = [x, y + Math.sin(x * 1.6 + i) * 0.09, z];
      if (last && x > ya - 1 && x < yc + 1) L.seg(last, q, [0.55, 0.85, 1], 0.5 * k * Math.sin((j / 7) * Math.PI) * (0.5 + 0.5 * sky.wind), 1.8);
      last = q;
    }
  }
  const is = season.is;
  if (is === "christmas" && !open) {
    const m = (b + d) / 2, e = 0.28, runs = edges?.map(([p, q]) => [[p[0], p[1] - 0.04, p[2]], [q[0], q[1] - 0.04, q[2]]]) || [
      [[a - e, high - 0.1, b - e], [c + e, high - 0.1, b - e]],
      [[a - e, high - 0.1, d + e], [c + e, high - 0.1, d + e]],
      ...[a - e, c + e].flatMap((x) => [[[x, high - 0.1, b - e], [x, top - 0.04, m]], [[x, high - 0.1, d + e], [x, top - 0.04, m]]]),
    ];
    let i = 0;
    for (const [p, q] of runs) {
      const n = Math.max(1, Math.min(26, Math.round(Math.hypot(q[0] - p[0], q[1] - p[1], q[2] - p[2]) / 0.42)));
      for (let j = 0; j <= n; j++, i++) {
        const u = j / n,
          at = [0, 1, 2].map((v) => p[v] + (q[v] - p[v]) * u);
        at[1] -= 0.05 * Math.abs(Math.sin(u * n * 0.7));
        L.seg(at, [at[0], at[1] - 0.05, at[2]], FAIRY[i % FAIRY.length], (0.55 + 0.45 * Math.sin(clock * 1.6 + i * 1.3)) * 1.35 * k, 5);
      }
    }
  }
  const petals = { blossom: [[1, 0.62, 0.78], [1, 0.85, 0.92]], leaves: [[1, 0.42, 0.1], [0.95, 0.66, 0.14], [0.75, 0.24, 0.08]], hearts: [[1, 0.2, 0.42], [1, 0.5, 0.62]] }[is];
  if (petals && !sky.rain && !sky.snow) fall(24, 0.07, (x, y, z, t, i) => {
    const X = x + Math.sin(clock * 0.9 + i * 2) * 0.3 + lean * (1 - t), r = 0.05, s = clock * 1.4 + i;
    if (is === "hearts") return L.path([[X, y, z], [X - r, y + r, z], [X - r * 0.5, y + r * 1.6, z], [X, y + r, z], [X + r * 0.5, y + r * 1.6, z], [X + r, y + r, z], [X, y, z]], petals[i % 2], 0.85 * k, 2.2);
    L.seg([X - Math.cos(s) * r, y - Math.sin(s) * r * 0.6, z], [X + Math.cos(s) * r, y + Math.sin(s) * r * 0.6, z], petals[i % petals.length], 0.9 * k, 3.6);
  });
  if (is === "fireflies" && sky.night > 0.3) for (let i = 0; i < 16; i++) {
    const x = ya + ((i * 0.377) % 1) * w + Math.sin(clock * 0.31 + i) * 0.5, z = yb + ((i * 0.713) % 1) * h + Math.cos(clock * 0.27 + i * 2) * 0.5, y = 0.35 + 0.3 * Math.sin(clock * 0.5 + i * 1.4) + 0.3;
    if (!hold(x, z)) L.seg([x, y, z], [x, y + 0.02, z], [0.85, 1, 0.35], Math.max(0, Math.sin(clock * 1.1 + i * 2.1)) * 1.3 * k, 4);
  }
  if (is === "halloween") for (const [x, z] of [[a + 0.5, d + 0.55], [a + 1.1, d + 0.7], [c - 0.6, b - 0.5]]) {   // pumpkins at the doors
    const f = (0.75 + 0.25 * Math.sin(clock * 7 + x * 5)) * k;
    L.ring(x, 0.13, z, 0.17, [1, 0.42, 0.06], f, 5, 12);
    L.ring(x, 0.22, z, 0.11, [1, 0.42, 0.06], f, 4, 10);
    L.seg([x, 0.27, z], [x + 0.02, 0.36, z], [0.3, 0.8, 0.3], 0.8 * k, 3);
  }
  if (season.fireworks) for (let n = 0; n < 3; n++) {
    const round = Math.floor(clock / 2.4 + n * 0.37), u = (clock / 2.4 + n * 0.37) % 1, x = ya + ((round * 0.618 + n * 0.3) % 1) * w, z = yb + ((round * 0.35 + n * 0.4) % 1) * h, y = top + 1.4 + ((round * 0.27) % 1) * 1.2, col = FAIRY[(round + n) % FAIRY.length];
    if (u < 0.3) L.seg([x, y * (u / 0.3) * 0.8, z], [x, y * (u / 0.3), z], [1, 0.85, 0.5], 0.9 * k, 2.6);
    else for (let i = 0; i < 14; i++) {
      const g = i * 2.39996, e = 1 - (2 * (i + 0.5)) / 14, r = Math.sqrt(1 - e * e), v = (u - 0.3) / 0.7, R = 1.3 * Math.sqrt(v), q = (s) => [x + Math.cos(g) * r * R * s, y + e * R * s - v * v * 0.6, z + Math.sin(g) * r * R * s];
      L.seg(q(0.72), q(1), col, (1 - v) * 1.2 * k, 3);
    }
  }
}
