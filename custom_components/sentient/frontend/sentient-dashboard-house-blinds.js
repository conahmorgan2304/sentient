/* The house view's blinds, curtains, shutters and garage doors: how far each one really is, how it is drawn, what light it lets
 * through and what a finger can do with it.
 *
 * A blind belongs to a window or a glass door of the plan ({blind, cover}); a garage door is a door of its own style. Which cover
 * moves it is Home Assistant's: its position when it gives one, else open or shut. One without a cover is only drawn.
 */
import {T} from "./vendor/three-r170.js";

export const BLINDS = [["roller", "Roller blind"], ["venetian", "Venetian blind"], ["vertical", "Vertical blind"], ["roman", "Roman blind"], ["curtains", "Curtains"], ["shutters", "Outside shutters"]];
export const DOORS = [["french", "French doors", 1.6], ["sliding", "Sliding glass doors", 2.4], ["garage", "Garage door", 2.4]];   // and how wide one usually is
const DOWN = ["unavailable", "unknown", undefined, null, ""];
/* what a cover can do, in Home Assistant's own bits */
const CAN = {open:1, close:2, set:4, stop:8, tilt:128};
export const canMove = (state, what) => !DOWN.includes(state?.state) && Boolean((state.attributes?.supported_features || 0) & CAN[what]);
export const isGarage = (o) => o.style === "garage";
export const isGlass = (o) => !o.door || o.style === "french" || o.style === "sliding";
export const isMoving = (state) => ["opening", "closing"].includes(state);
export const standsOpen = (state) => state === "open" || isMoving(state);   // a garage door on its way is not shut

/* How open something is, 0 to 1, from what its cover says; null when nothing can tell. position: only known for now. */
export function openness(state, position) {
  if (DOWN.includes(state)) return null;
  const at = Number.isFinite(position) ? Math.max(0, Math.min(1, position / 100)) : null;
  return at ?? (state === "closed" || state === "closing" ? 0 : 1);
}

/* Does the sun get past it at this point of the window? u: how far along it, v: how far down from its top, both 0 to 1.
   shut: how far it is shut, 0 to 1. tilt: how open its slats are, 0 to 1, or null when it hasn't said. */
export function letsThrough(kind, shut, tilt, u, v) {
  if (!kind || shut < .02) return true;
  if (kind === "curtains") return Math.abs(u - .5) < (1 - shut) / 2;
  if (kind === "vertical") return u > shut || tilt != null && tilt > .5;
  return v > shut || kind === "venetian" && tilt != null && tilt > .5;
}

const PALE = {roller:[.5, .6, .64], venetian:[.56, .62, .63], vertical:[.52, .6, .62], roman:[.54, .5, .42], curtains:[.3, .42, .5], shutters:[.4, .45, .47], garage:[.34, .42, .46]};
export const shadeColour = (o) => {
  if (!o.shade) return PALE[isGarage(o) ? "garage" : o.blind] || PALE.roller;
  const hex = parseInt(o.shade.slice(1), 16);
  return [hex >> 16, hex >> 8 & 255, hex & 255].map((c) => .03 + .75 * Math.pow(c / 255, 1.7));
};

/* the colour a blind has before anybody picks one, as a colour box shows it */
export const swatch = (kind) => `#${PALE[kind].map((c) => Math.round(255 * Math.pow((c - .03) / .75, 1 / 1.7)).toString(16).padStart(2, "0")).join("")}`;

/* Every slat, sheet and panel on one floor, in one draw call: boxes that can lean about their own length or turn about upright. */
export function slats(max, uni, dim) {
  const cube = new T.BoxGeometry(2, 2, 2), g = new T.InstancedBufferGeometry(), at = {};
  g.index = cube.index;
  for (const key of ["position", "normal"]) g.setAttribute(key, cube.attributes[key]);
  for (const [key, size] of [["iP", 3], ["iS", 3], ["iR", 4], ["iC", 3]]) g.setAttribute(key, at[key] = new T.InstancedBufferAttribute(new Float32Array(max * size), size));
  const mesh = new T.Mesh(g, new T.ShaderMaterial({
    uniforms:{...uni, uDim:dim}, side:T.DoubleSide,   // turned towards a wall on the far side, a box is mirrored
    vertexShader:`attribute vec3 iP,iS,iC; attribute vec4 iR; varying vec3 vN,vC; varying vec2 vU;
      vec3 lean(vec3 p){ float c=cos(iR.z),s=sin(iR.z); p=vec3(p.x,p.y*c-p.z*s,p.y*s+p.z*c); c=cos(iR.w); s=sin(iR.w); return vec3(p.x*c+p.z*s,p.y,p.z*c-p.x*s); }
      vec3 world(vec3 p){ return vec3(abs(iR.y),0.,abs(iR.x))*p.x+vec3(0.,p.y,0.)+vec3(iR.x,0.,iR.y)*p.z; }
      void main(){ vN=world(lean(normal)); vC=iC; vU=position.xy*iS.xy; gl_Position=projectionMatrix*modelViewMatrix*vec4(iP+world(lean(position*iS)),1.); }`,
    fragmentShader:`varying vec3 vN,vC; varying vec2 vU; uniform float uDim;
      void main(){ vec3 n=normalize(vN); float l=.62+.3*max(0.,n.y)+.2*abs(n.z)+.08*abs(n.x); vec3 c=vC*l; c=pow(1.-exp(-c*1.55),vec3(.82)); gl_FragColor=vec4(c*uDim,1.); }`,
  }));
  mesh.frustumCulled = false;
  let n = 0;
  return {
    mesh,
    start() { n = 0; },
    /* p: its middle; size: half its width along the wall, half its height, half its depth; out: which way the wall faces */
    put(p, size, out, colour, lean = 0, turn = 0) {
      if (n >= max) return;
      at.iP.array.set(p, n * 3); at.iS.array.set(size, n * 3); at.iR.array.set([out[0], out[1], lean, turn], n * 4); at.iC.array.set(colour, n * 3);
      n++;
    },
    end() { g.instanceCount = n; for (const key in at) at[key].needsUpdate = true; mesh.visible = n > 0; },
    get count() { return n; },
  };
}

/* One blind, curtain, shutter or garage door, drawn. L: glowing lines; S: the boxes above. q(m, y, e): the point m along the wall,
   y up, e out from it. a, b: its two sides; y0, y1: its foot and its top. shut: 0 to 1; tilt: 0 to 1 or null; light: its room's.
   outside: the house is shut, so it is seen through the glass. */
export function drawBlind(o, {L, S, q, a, b, y0, y1, shut, tilt, light, outside, glow}) {
  const kind = isGarage(o) ? "garage" : o.blind, colour = shadeColour(o), lit = (k) => colour.map((c, i) => c * k * (.34 + .9 * light[i]));
  const tall = y1 - y0, wide = b - a, mid = (a + b) / 2, away = kind === "shutters" ? 1 : 0;
  // where it hangs: outside shutters on the face of the wall, everything else inside the room, or just behind the glass seen from outside
  const e = outside ? away ? .035 : -.022 : away ? .07 : kind === "garage" ? 0 : -.085, deep = outside && !away ? .25 : 1;
  const put = (m, y, z, w, h, d, k = 1, lean = 0, turn = 0) => {
    if (outside) { [w, h] = [w * Math.cos(turn) + d * Math.abs(Math.sin(turn)), h * Math.cos(lean) + d * Math.abs(Math.sin(lean))]; lean = turn = 0; }   // pressed flat behind the glass
    S.put(q(m, y, e + z * deep), [w / 2, h / 2, d * deep / 2], o.out, lit(k), lean, turn);
  };
  const edge = (y, k = .9, w = 2.4, z = 0) => L.seg(q(a, y, e + (outside ? .012 : z)), q(b, y, e + (outside ? .012 : z)), glow, k, w);
  const drop = Math.max(.015, tall * shut), low = y1 - drop;
  if (kind === "roller") {
    put(mid, y1, 0, wide + .03, .036, .05, 1.25); put(mid, y1, 0, wide + .03, .05, .036, 1.25);
    put(mid, (y1 + low) / 2, .012, wide - .02, drop, .008);
    put(mid, low, .012, wide - .01, .022, .02, 1.5);
    edge(low, 1.1, 2.6, .03); edge(y1 + .026, .5, 1.6);
  } else if (kind === "venetian") {
    const n = Math.max(1, Math.round(tall / .055)), open = tilt ?? (shut > .98 ? .1 : .35), lean = (1 - open) * 1.25;
    put(mid, y1, 0, wide + .02, .035, .05, 1.3);
    for (let i = 0; i < n; i++) put(mid, y1 - .03 - (drop - .03) * (i + .5) / n, 0, wide - .02, .006, .046, i % 2 ? 1 : 1.12, shut < .06 ? 0 : lean);
    put(mid, low, 0, wide - .01, .02, .04, 1.5);
    for (const u of [.18, .82]) L.seg(q(a + wide * u, y1, e + .026), q(a + wide * u, low, e + .026), glow, .35, 1.3);
    edge(low, 1, 2.4, .024); edge(y1 + .02, .5, 1.6);
  } else if (kind === "vertical") {
    const n = Math.max(4, Math.min(16, Math.round(wide / .1))), span = Math.max(.12, shut) * wide, turn = 1.35 * (tilt ?? (shut > .98 ? .12 : .55));
    put(mid, y1, 0, wide + .02, .035, .045, 1.3);
    for (let i = 0; i < n; i++) put(a + span * (i + .5) / n, (y0 + y1) / 2 - .012, 0, wide / n * 1.02, tall - .03, .007, i % 2 ? 1 : 1.14, 0, shut < .06 ? 1.4 : turn);
    L.seg(q(a, y0 + .01, e + .01), q(a + span, y0 + .01, e + .01), glow, .9, 2.2); edge(y1 + .02, .5, 1.6);
  } else if (kind === "roman") {
    const n = 4, each = tall / n, hang = Math.max(.16, shut), lean = Math.acos(Math.min(1, hang)) * .82;
    put(mid, y1, 0, wide + .02, .04, .05, 1.3);
    for (let i = 0; i < n; i++) for (const half of [0, 1]) put(mid, y1 - .02 - hang * each * (i + .25 + half * .5), .03 * Math.sin(lean), wide - .02, each / 2 * 1.02, .008, half ? .92 : 1.12, half ? lean : -lean);
    const foot = y1 - .02 - hang * tall;
    edge(foot, 1, 2.4, .03); edge(y1 + .024, .5, 1.6);
  } else if (kind === "curtains") {
    const foot = y0 - (outside || o.door ? 0 : .12), side = wide * Math.max(.13, shut * .5) + (outside ? 0 : .05), n = 6;
    for (const way of [1, -1]) {
      const from = way > 0 ? a - (outside ? 0 : .05) : b + (outside ? 0 : .05);
      for (let i = 0; i < n; i++) put(from + way * side * (i + .5) / n, (foot + y1) / 2, 0, side / n * 1.25, y1 - foot, .012, i % 2 ? .82 : 1.2, 0, i % 2 ? .62 : -.62);
      L.seg(q(from + way * side, foot, e + .02), q(from + way * side, y1, e + .02), glow, .8, 2);
    }
    L.seg(q(a - .08, y1 + .03, e), q(b + .08, y1 + .03, e), glow, .95, 3);
  } else if (kind === "shutters") {
    const n = Math.max(1, Math.round(drop / .07));
    put(mid, y1 + .02, .01, wide + .08, .1, .08, 1.25);
    for (let i = 0; i < n; i++) put(mid, y1 - drop * (i + .5) / n, 0, wide + .02, drop / n * .86, .018, i % 2 ? 1 : 1.16);
    for (const m of [a, b]) L.seg(q(m, y0, e + .012), q(m, y1, e + .012), glow, .5, 1.8);
    L.seg(q(a, low, e + .02), q(b, low, e + .02), glow, 1.05, 2.6);
    L.path([q(a - .04, y1 + .07, e + .05), q(b + .04, y1 + .07, e + .05)], glow, .7, 2);
  } else if (kind === "garage") {
    /* four panels that go up and then lie back under the roof */
    const n = 4, each = tall / n, up = tall * (1 - shut);
    for (let i = 0; i < n; i++) {
      const y = y0 + each * (i + .5) + up, over = y - (y1 - each / 2);
      if (over > .001) { if (!outside) put(mid, y1 + .015, -.02 - each / 2 - Math.max(0, over - each / 2), wide - .02, .02, each * .96, 1.1); continue; }
      put(mid, y, 0, wide - .02, each * .94, .03, i % 2 ? 1 : 1.12);
      edge(y - each / 2, .55, 1.8, .02);
    }
    L.path([q(a, y0, e + .02), q(a, y1, e + .02), q(b, y1, e + .02), q(b, y0, e + .02)], glow, .95, 2.6);
    if (up > .02) edge(Math.min(y1, y0 + up), 1.2, 3, .02);
  }
}
