/* The house view's layout editor, opened from Sentient's Settings (This page, Dashboard layout).
 *
 * A plain plan seen from above, to scale and worked with a finger: pick a room and drag it or its edges, slide doors and windows
 * along the walls, put the stairs, the lamps and the garden things where they are. Nothing is kept until Save, which sends the
 * layout to Sentient's own settings; every screen showing the house view then draws the new one.
 */
import { SIGHT, areaIdOf, hostOf, houseOf, inFront, inventory, isGate, isLow, kindOf, lensesOf, lookDown, pairContacts, pairCovers, picture, pictureOf, seenAt, sightOf, wallsOf, exteriorSide, roomWallSide, roomSplit, applyRoomSplit, roomJoin, applyRoomJoin, openingRuns, openingSlots, openingObstacles, styleOpeningFit, roomPartClear, measuredRoomPart, measuredRoomEdge, applyMeasuredRoomEdge, measuredGardenGate } from "./sentient-dashboard-house-plan.js";
import { BLINDS, DOORS, isGarage, swatch } from "./sentient-dashboard-house-blinds.js";
import { OUTDOORS } from "./sentient-dashboard-house-machines.js";
import { COLOURS, WALL_ACCENTS, FURNITURE, SMALL, blocksOf, isFurniture, swing, turned, usual, MODEL_HEIGHTS, fenceHeight, validFenceHeight, paintableItem, validPaint, itemPaint, itemDefaultPaint, itemBlockPaint, gardenPaint } from "./sentient-dashboard-house-furniture.js";
import { WORKS, candidates, canWork, choices, linksOf, metersOf, starters, sunAt } from "./sentient-dashboard-house-live.js";
import { followed, inLens, calibrationFit, calibrationMark, listen } from "./sentient-dashboard-house-people.js";
import { MAX_CORNERS, validOutline, cornersOf, flightsOf, gardenSection, gardenInset, forgetGround, groundOf, holds, inShape, outlineOf, railsOf, sideAt, split, stepChoices, stepTransitions, measuredStep, stepEditSite, edgeFenceChoices, measuredFenceWithin, waysOf, precisePieceSpot, preciseSizedPieceSpot, measuredGardenCorner, applyMeasuredGardenCorner, gardenSlope, stairFinish, STAIR_FINISH_COLOURS } from "./sentient-dashboard-house-ground.js";
import { EDITOR_CSS, useFont } from "./sentient-dashboard-house-style.js";
import { CATEGORIES, itemsFor } from "./sentient-dashboard-house-catalogue.js";
import { NEW_DECOR } from "./sentient-dashboard-house-decor.js";
import { diagonalShapes, diagonalPairs, polygonWallPanels, polygonArea, ANGLE_FURNITURE, ANGLE_KINDS, angleItemTouches, angledFurnitureFits, angledFurnitureRoom, splitShapes, wallEnds, outlinePoint, middleOfOutline } from "./sentient-dashboard-house-polygons.js";
import { gardenPieces } from "./sentient-dashboard-house-garden.js";
import { aids } from "./sentient-dashboard-house-aids.js";
import { entityPicker } from "./sentient-dashboard-house-entity-picker.js";
import { t } from "./sentient-i18n.js";
const KINDS = [
  ["kitchen", "Kitchen"],
  ["dining", "Dining room"],
  ["living", "Living room"],
  ["bedroom", "Bedroom"],
  ["kids", "Child’s bedroom"],
  ["bath", "Bathroom"],
  ["study", "Study"],
  ["none", "Hall or landing"],
  ["well", "Top of the stairs"],
  ["plain", "Other room"],
  ["garden", "Outside"],
];
const ADD = [
  ["stairs", "Stairs", 0.9, 2],
  ["shed", "Shed", 1.8, 1.4],
  ["round", "Simple trampoline", 2.4, 2.4],
  ["pond", "Pond", 0.9, 0.9],
  ["pool", "Swimming pool", 3, 2],
  ["box", "Box", 1, 0.6],
  ["steps", "Steps", 1, 0.75],
];
const WAYS = ["North", "North-east", "East", "South-east", "South", "South-west", "West", "North-west"];
/* what a floor and a wall can be covered with */
const LOOKS = {
  floor: [
    ["boards", "Floorboards"],
    ["herringbone", "Herringbone"],
    ["tiles", "Tiles"],
    ["checks", "Checks"],
    ["hexagons", "Hexagons"],
    ["carpet", "Carpet"],
    ["stripes", "Stripes"],
    ["marble", "Marble"],
    ["granite", "Granite floor"],
    ["plain", "Plain"],
    ["photo", "Your own photo"],
  ],
  ground: [
    ["grass", "Grass"],
    ["paving", "Paving slabs"],
    ["blocks", "Block paving"],
    ["decking", "Decking"],
    ["gravel", "Gravel"],
    ["asphalt", "Asphalt"],
    ["soil", "Soil"],
    ["photo", "Your own photo"],
  ],
  outside: [
    ["plain", "Painted"],
    ["bricks", "Bricks"],
    ["stone", "Stone"],
    ["boards", "Boards"],
  ],
  walls: [
    ["plain", "Plain"],
    ["stripes", "Stripes"],
    ["bricks", "Bricks"],
    ["panels", "Panels"],
    ["tiles", "Tiles"],
    ["dots", "Dots"],
    ["twotone", "Two-tone"],
    ["checkerborder", "Checker border"],
    ["woodborder", "Wooden border"],
    ["metalstripes", "Horizontal metallic stripes"],
    ["gaming", "Gaming pixels"],
    ["photo", "Your own photo"],
  ],
  steps: [
    ["", "Straight"],
    ["curved", "Curved"],
    ["diagonal", "Diagonal"],
  ],
  rail: [
    ["", "None"],
    ["left", "On the left going up"],
    ["right", "On the right going up"],
    ["both", "On both sides"],
  ],
  solar: [
    ["", "None"],
    ["front", "On the front"],
    ["back", "On the back"],
    ["both", "Front and back"],
  ],
};
const MODES = [
    ["rooms", "Rooms"],
    ["doors", "Doors and windows"],
    ["furniture", "Furniture"],
    ["things", "Things"],
  ],
  MIN = 0.6,
  SIDE = { W: 0, N: 1, E: 2, S: 3 };
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`),
  own = (v) => `<span data-no-i18n>${esc(v)}</span>`;
const copy = (v) => JSON.parse(JSON.stringify(v)),
  snap5 = (v) => Math.round(v * 20) / 20,
  clamp = (v, a, b) => Math.max(a, Math.min(b, v)),
  uid = () => Date.now().toString(36);

/* what is kept: the plan's own fields, and where a lamp or a thing was put by hand */
const KEEP = {
  floors: ["id", "name"],
  rooms: ["id", "name", "f", "r", "kind", "area", "of", "turn", "hub", "out", "own", "floor", "walls", "shape", "angle_pair", "up", "slope", "exterior", "ground_colour", "unfenced", "wall_sides"],
  openings: ["id", "name", "room", "side", "at", "w", "door", "gate", "inner", "sensor", "unwired", "style", "blind", "shade", "cover", "uncover"],
  stairs: ["id", "f", "r", "up", "leg", "finish"],
  items: ["id", "name", "kind", "f", "r", "turn", "device", "undevice", "start", "bend", "turned", "rail", "height", "colour", "tilt", "power_sensor", "active_watts", "pool_shape", "pool_style"],
};
const layer = (o) => (o.kind === "rug" ? 0 : SMALL.includes(o.kind) || ["hood", "aircon", "panel", "walltablet", "wallspeaker", "smoke"].includes(o.kind) ? 2 : 1); // a rug lies under the rest, a kettle stands on them
const isCamera = (o) => o?.wide !== undefined;
const planOf = (P) => ({
  ...Object.fromEntries(
    Object.entries(KEEP).map(([part, keys]) => [
      part,
      P[part].map((row) => Object.fromEntries(keys.filter((k) => row[k] !== undefined && row[k] !== "" && !(k === "sensor" && row.auto) && !(k === "cover" && row.coverAuto) && !(k==="height"&&(!validFenceHeight(row.kind,row.height)||row.height===MODEL_HEIGHTS[row.kind]))).map((k) => [k, row[k]]))), // a sensor found by itself isn't saved: it is found again
    ]),
  ),
  ...(P.hidden.length && { hidden: P.hidden }),
  ...(Number.isFinite(P.north) && { north: P.north }),
  ...(P.outside && Object.keys(P.outside).length && { outside: P.outside }),
  ...(P.roofs?.length && { roofs: P.roofs }), // the layout's own roofs have no controls here yet: they are kept as they were saved
  ...(P.steady?.length && { steady: P.steady }),
  ...(P.guests && { guests: P.guests }),
  ...(P.room_status_excluded?.length && { room_status_excluded: P.room_status_excluded }),
  places: {
    ...P.stash, // where hidden things stood, for when they are shown again
    ...Object.fromEntries(
      [...P.lamps, ...P.things, ...P.cameras]
        .filter((d) => d.set)
        .map((d) => [d.id, { room: d.room, p: d.p, ...(d.area && { area: d.area }), ...(d.also?.length && { also: d.also }), ...(isCamera(d) && { aim: d.aim, h: d.h, wide: d.wide, far: d.far, ...(d.tilt != null && { tilt: d.tilt }), ...(d.lenses && { lenses: d.lenses, aim2: d.aim2, wide2: d.wide2, tilt2: d.tilt2 }) }) }]),
    ),
  },
});

/* hass: Home Assistant. stock: the house's things (inventory). saved: the layout kept in Settings, or nothing yet.
   save(plan or null) keeps it; done(changed) is called once the editor has closed. */
export function editor({ el, root, hass, stock, saved, wants = () => true, save, done, history }) {
  let aid = null;
  const load = (plan) => {
      const { floors, rooms, openings, stairs, items, lamps, things, cameras, hidden, north, places, steady, guests, outside, roofs, room_status_excluded } = houseOf(hass, stock, plan);
      return { floors, rooms, openings, stairs, items, lamps, things, cameras, hidden, north, steady, guests, outside, roofs, room_status_excluded, stash: Object.fromEntries(Object.entries(places).filter(([id]) => hidden.includes(id))) };
    },
    first = JSON.stringify(planOf(load(null)));
  const sensed = (id) => !!P.openings.find((o) => o.id === id)?.sensor,
    areas = Object.entries(hass.areas || {})
      .map(([k, a]) => [a.area_id || k, a.name || k])
      .sort((a, b) => a[1].localeCompare(b[1]));
  let P,
    f = 0,
    mode = "rooms",
    angleTarget=null,
    catalogueReturnMode = null,
    finderOpen = false, finderQuery = "", finderLimit = 60, finderRows = [], finderInventory = [],
    sel = null,
    swap = false,
    cornerRoom = null,
    chosenCorner = null,
    stepPicking = null,
    fencePicking = null,
    insetPreview = null,
    roomPartPreview = null,
    gardenCornerPreview = null,
    gardenGatePreview = null,
    piecePreview = null,
    follow = true,
    undo = [],
    redo = [],
    before = null,
    drag = null,
    guide = [],
    state = "",
    asked = false,
    busy = false,
    kept = "",
    listed = false,
    litOpen = false,
    fit = true,
    s = 40,
    ox = 0,
    oy = 0,
    W = 0,
    V = 0,
    on = false;
  const q$ = (x) => el.querySelector(x),
    byId = (id) => P.rooms.find((r) => r.id === id),
    host = (id) => hostOf(P, id),
    base = (r) => (r?.of ? byId(r.of) : r),
    label = (r) => base(r)?.name || "Room",
    here = () => P.rooms.filter((r) => r.f === f);
  const X = (x) => ox + x * s,
    Y = (z) => oy + z * s,
    /* the furniture on this floor: what was arranged by hand, and in the other rooms the usual pieces, which only become the
       room's own (claim) once one of them is changed */
    standing = () => [...P.items.filter((o) => o.f === f && isFurniture(o)), ...here().flatMap(usual)],
    middle = (r) => [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2],
    within = (r, [x, z]) => x > r[0] && x < r[2] && z > r[1] && z < r[3],
    furnitureIn = (room) => P.items.filter((o) => o.f === room.f && isFurniture(o) && within(room.r, middle(o.r)));
  function claim(o) {
    if (P.items.includes(o)) return o;
    const room = here().find((r) => usual(r).some((q) => q.id === o.id)),
      set = usual(room).map((q, i) => ({ ...q, id: `i${uid()}${i.toString(36)}`, was: q.id }));
    room.own = 1;
    const mine = set.find((q) => q.was === o.id);
    for (const q of set) delete q.was;
    P.items.push(...set);
    sel = { t: "item", id: mine.id };
    return mine;
  }

  /* ---------- Sums about walls ---------- */
  const over = (a, b, k) => Math.min(a.r[k + 2], b.r[k + 2]) - Math.max(a.r[k], b.r[k]); // how much two rooms share along x (0) or z (1)
  const wallOf = (r, side, at) => {
    const i = SIDE[side],
      x = i % 2,
      a = r.r[x ? 0 : 1],
      b = r.r[x ? 2 : 3],
      m = a + (b - a) * at,
      k = sideAt(r, side, m); // a garden's fence can slant
    return { x: !!x, k, m, p: x ? [m, k] : [k, m] };
  };
  /* ---------- Gardens: their corners, and how high the ground is ---------- */
  const yardUp = (r) => r.up ?? base(r).up ?? 0,
    ground = () => {
      forgetGround(P);
      return groundOf(P, f);
    },
    signed = (v) => `${v < 0 ? "−" : "+"}${m2(Math.abs(v))} m`;
  /* everything that stands on a garden stays where it is while its corners move */
  const standingOn = (r) => ({
    box: [...r.r],
    // Hidden pieces retain their saved primary and secondary positions too.
    // They may be shown again after the garden's bounding box has changed.
    dots: [...P.lamps.flatMap(dotsOf), ...P.things, ...P.cameras, ...Object.values(P.stash).flatMap(dotsOf)].filter((d) => d.room === r.id).map((d) => [d, spot(d), [...d.p]]),
    gates: P.openings.filter((o) => o.room === r.id).map((o) => [o, wallOf(r, o.side, o.at).m, o.at]),
  });
  function restoreStanding(r, {box, dots, gates}) {
    const changed=(i)=>!box||r.r[i]!==box[i]||r.r[i+2]!==box[i+2];
    const fraction=(m,i)=>+clamp((m-r.r[i])/(r.r[i+2]-r.r[i]),0,1).toFixed(4);
    // Keep the unchanged coordinate bit-for-bit, including the original value
    // if an edge is dragged out and then back. Clamp only to the new bounds.
    for (const [q, point, original] of dots) q.p=point.map((m,i)=>changed(i)?fraction(m,i):original[i]);
    for (const [o,m,at] of gates) {
      const i="NS".includes(o.side)?0:1;
      o.at=changed(i)?fraction(m,i):at;
    }
  }
  function reform(r, points, on) {
    const [a, b, c, d] = [0, 1, 0, 1].map((i, k) => Number(Math[k < 2 ? "min" : "max"](...points.map((p) => p[i])).toFixed(3)));
    if (c - a < MIN || d - b < MIN || [a,b,c,d].some((v) => Math.abs(v)>200)) return false;
    const shape = points.map(([x,z]) => [(x-a)/(c-a),(z-b)/(d-b)].map((v) => +clamp(v,0,1).toFixed(4)));
    if (!validOutline(shape)) return false;
    r.r = [a,b,c,d];
    r.shape = shape;
    if (r.shape.length === 4 && r.shape.every((p) => p.every((v) => v < 0.001 || v > 0.999)) && new Set(r.shape.map((p) => p.map(Math.round).join())).size === 4) delete r.shape;
    restoreStanding(r,on);
    return true;
  }
  /* a corner in line with its neighbours isn't one */
  const tidied = (points) => {
    const rest = points.filter((p, i) => {
      const [a, b] = [points.at(i - 1), points[(i + 1) % points.length]],
        long = Math.hypot(b[0] - a[0], b[1] - a[1]);
      // Only remove a point between its neighbours, never one past the end of the edge.
      const along = ((p[0]-a[0])*(b[0]-a[0])+(p[1]-a[1])*(b[1]-a[1])) / long**2;
      return long < 0.01 || along < 0 || along > 1 || Math.abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / long > 0.05;
    });
    return rest.length > 2 ? rest : points;
  };
  /* a corner goes to another garden's corner when it is close to one, in line with a wall or another corner, or onto a slanting edge */
  function snapCorner(p, r, others) {
    const reach = Math.min(12 / s, 0.15),
      far = (q) => Math.hypot(q[0] - p[0], q[1] - p[1]),
      yards = here().filter((q) => q.out && q !== r),
      corner = yards.flatMap(cornersOf).sort((a, b) => far(a) - far(b))[0];
    if (corner && far(corner) < reach) return [...corner];
    const at = [0, 1].map((ax) => {
      const line = [...lines(ax, [r]), ...yards.flatMap(cornersOf).map((q) => q[ax]), ...others.map((q) => q[ax])].sort((a, b) => Math.abs(a - p[ax]) - Math.abs(b - p[ax]))[0];
      if (line === undefined || Math.abs(line - p[ax]) >= Math.min(9 / s, 0.07)) return null;
      guide.push([ax, line]);
      return line;
    });
    if (at.every((v) => v === null))
      for (const q of yards) {
        const points = cornersOf(q);
        for (let i = 0; i < points.length; i++) {
          const [a, b] = [points[i], points[(i + 1) % points.length]],
            [dx, dz] = [b[0] - a[0], b[1] - a[1]],
            t = clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / (dx * dx + dz * dz), 0, 1),
            on = [a[0] + dx * t, a[1] + dz * t];
          if (far(on) < reach) return on;
        }
      }
    return at.map((v, i) => +(v ?? snap5(p[i])).toFixed(3));
  }
  /* the far half of a garden, along the same fence, as a part of it whose ground can be higher or lower */
  function addPart(r) {
    if (P.rooms.length >= 60) return false;
    const [a,b,c,d] = r.r, far = inFront(P,r) ? -1 : 1, points = cornersOf(r), id = "n" + uid();
    // A concave garden can cross a cut more than twice. Try bounded alternate cuts rather than
    // draw a height section joining separate pieces across a gap in the garden.
    const cuts = [.5, .33, .67].flatMap((u) => {
      const z=b+(d-b)*u, x=a+(c-a)*u;
      return [{line:[[a,z],[c,z]], ax:1, at:z, direction:far}, {line:[[x,b],[x,d]], ax:0, at:x, direction:1}];
    });
    for (const {line,ax,at,direction} of cuts) {
      const halves=split(points,...line).sort((p,q) => direction * (q.reduce((sum,x)=>sum+x[ax],0)/q.length - p.reduce((sum,x)=>sum+x[ax],0)/p.length));
      for (const half of halves) {
        const part={id,name:r.name,f,r:[...r.r],kind:"garden",of:base(r).id,out:1,up:+clamp(yardUp(r)-.4,-3,3).toFixed(2)};
        if (!reform(part,tidied(half),{dots:[],gates:[]})) continue;
        P.rooms.push(part);
        sel={t:"room",id};
        chosenCorner=null;
        return true;
      }
    }
    return false;
  }
  const nextLevel = (r) => +clamp(yardUp(r) <= -2.6 ? yardUp(r)+.4 : yardUp(r)-.4,-3,3).toFixed(2);
  function preciseLevel(r) {
    const side = q$("[data-level-side]").value,
      percent = q$("[data-level-percent]").value.trim().replace(",","."),
      height = q$("[data-level-height]").value.trim().replace(",","."),
      up = +height, points = percent && gardenSection(r,side,+percent/100);
    const part={id:"n"+uid(),name:r.name,f,r:[...r.r],kind:"garden",of:base(r).id,out:1,up:+up.toFixed(2),
      ...(r.floor && {floor:{...r.floor}}), ...(validPaint(r.ground_colour)&&{ground_colour:r.ground_colour})};
    if (P.rooms.length>=60 || !points || !height || !Number.isFinite(up) || up < -3 || up > 3 || !reform(part,points,{dots:[],gates:[]})) {
      state="Choose a connected section and a valid height between −3 and 3 metres.";
      return tell();
    }
    act(() => {
      P.rooms.push(part);
      sel={t:"room",id:part.id};
      chosenCorner=null;
    });
  }
  function insetControls(r) {
    if(P.rooms.length>=60) return "";
    const w=r.r[2]-r.r[0],d=r.r[3]-r.r[1],number=(v)=>+v.toFixed(3);
    const wide=Math.min(2,w*.5),deep=Math.min(2,d*.5);
    return `<details><summary>Place an inset garden level</summary><p>Measure a rectangle inside this garden level for a raised or lower area, or a patio at the same height. Leave space around the edges and other levels.</p><div class="nums"><label>From left edge (m)<input data-inset="x" inputmode="decimal" value="${number((w-wide)/2)}"></label><label>From top edge (m)<input data-inset="z" inputmode="decimal" value="${number((d-deep)/2)}"></label><label>Width (m)<input data-inset="w" inputmode="decimal" value="${number(wide)}"></label><label>Depth (m)<input data-inset="d" inputmode="decimal" value="${number(deep)}"></label><label>New ground height (m)<input data-inset="up" inputmode="decimal" value="${yardUp(r)}"></label><label>Ground<select data-inset="ground"><option value="">Same as the rest</option>${LOOKS.ground.filter(([k])=>k!=="photo").map(([k,n])=>`<option value="${k}">${n}</option>`).join("")}</select></label></div><div class="row"><button data-e="preview-inset">Preview level</button><button data-e="add-inset">Add level</button></div></details>`;
  }
  function insetLevel(r,preview) {
    const number=(key)=>{const v=q$(`[data-inset="${key}"]`).value.trim().replace(",",".");return v?+v:NaN;};
    const x=number("x"),z=number("z"),w=number("w"),d=number("d"),up=number("up"),finish=q$('[data-inset="ground"]').value;
    insetPreview=null;
    const box=Number.isFinite(up)&&up>=-3&&up<=3&&gardenInset(P,r,x,z,w,d,ground());
    if(!box) {
      state="Choose a rectangle entirely inside the visible garden level, away from other levels and stairs, with a height between −3 and 3 metres.";
      tell();return draw();
    }
    if(preview) {insetPreview={id:r.id,r:box};state=dirty()?"Not saved yet":"";tell();return draw();}
    const floor=LOOKS.ground.some(([k])=>k===finish&&k!=="photo")?{is:finish}:r.floor?{...r.floor}:undefined;
    act(()=>{
      const id="n"+uid();
      P.rooms.push({id,name:r.name,f,r:box,kind:"garden",of:base(r).id,out:1,up:+up.toFixed(2),...(floor&&{floor}),...(!finish&&validPaint(r.ground_colour)&&{ground_colour:r.ground_colour})});
      sel={t:"room",id};chosenCorner=null;
    });
  }
  function measuredCornerControls(o) {
    if(chosenCorner?.id!==o.id)return "";
    const p=cornersOf(o)[chosenCorner.index];if(!p)return "";
    return `<details><summary>Position this garden corner precisely</summary><p>Measure from the current left and top edges to this corner. Use negative values beyond those edges. Leave mapped levels, gates and fittings clear.</p><div class="nums"><label>From left edge (m)<input data-garden-corner="x" inputmode="decimal" value="${+(p[0]-o.r[0]).toFixed(3)}"></label><label>From top edge (m)<input data-garden-corner="z" inputmode="decimal" value="${+(p[1]-o.r[1]).toFixed(3)}"></label></div><div class="row"><button data-e="preview-corner">Preview garden corner</button><button data-e="apply-corner">Apply measurements</button></div></details>`;
  }
  function preciseGardenCorner(o,preview) {
    const number=key=>{const v=q$(`[data-garden-corner="${key}"]`)?.value.trim().replace(",",".");return v?+v:NaN;},
      x=number("x"),z=number("z"),index=chosenCorner?.id===o.id?chosenCorner.index:-1;
    gardenCornerPreview=null;
    const edit=measuredGardenCorner(P,o,index,x,z);
    if(!edit){state="Choose a valid garden corner that keeps existing levels, gates and fittings clear.";tell();return draw();}
    if(preview){gardenCornerPreview={...o,r:edit.r,shape:edit.shape};fit=true;state=dirty()?"Not saved yet":"";tell();return draw();}
    act(()=>{applyMeasuredGardenCorner(P,o,index,x,z);chosenCorner=null;fit=true;});
  }
  function slopeControls(room) {
    const slope=gardenSlope(room);
    return `<details ${slope?"open":""}><summary>Ground slope</summary><div class="nums"><label>Slope direction<select data-slope-axis><option value="">Flat ground</option><option value="x" ${slope?.axis==="x"?"selected":""}>Across</option><option value="z" ${slope?.axis==="z"?"selected":""}>Front to back</option></select></label>${slope?`<label>Height at far edge (m)<input type="number" min="-3" max="3" step="0.05" data-slope-end value="${slope.end}"></label>`:""}</div><p>The existing ground height is the left or front edge. Set the height at the opposite edge.</p></details>`;
  }
  function levelControls(r) {
    const levels = here().filter((q)=>q.out && base(q)===base(r));
    const select = levels.length>1 ? `<label>Select garden level<select data-level-host>${levels.map((q,i)=>`<option value="${esc(q.id)}" ${q===r?"selected":""} data-no-i18n>${q.of ? i+" · " : esc(q.name)+" · "}${signed(yardUp(q))}</option>`).join("")}</select></label>` : "";
    const add = P.rooms.length<60 ? `<details><summary>Place a level precisely</summary><p>Choose a connected section of this outline and set its height. You can still edit its corners afterwards.</p><div class="nums"><label>Side of the outline<select data-level-side><option value="N">Front</option><option value="S">Back</option><option value="W">Left</option><option value="E">Right</option></select></label><label>Share of its width or depth (%)<input type="number" min="5" max="95" step="1" data-level-percent value="50"></label><label>New ground height (m)<input type="number" min="-3" max="3" step="0.05" data-level-height value="${nextLevel(r)}"></label></div><div class="row"><button data-e="precise-level">Add level</button></div></details>` : "";
    return select+add+insetControls(r);
  }
  function stepControls(r) {
    if (P.items.length>=400 || (!here().some((q)=>q.out&&base(q)===base(r)&&yardUp(q)!==yardUp(r))&&!stepPicking)) return "";
    if (stepPicking?.id!==r.id) return '<div class="row"><button data-e="choose-step">Choose where to add steps</button></div>';
    const G=ground(),main=base(r).id;
    stepPicking.choices=stepChoices(P,f,main,G);
    stepPicking.transitions=stepTransitions(P,f,main,G);
    stepPicking.index=null;stepPicking.transition=null;stepPicking.measured=null;
    const automatic=stepPicking.choices.length ? `<p>Choose a clear straight transition between two ground levels. The plan previews the stairs.</p><label>Staircase position<select data-step-choice><option value="">Choose a transition</option>${stepPicking.choices.map((q,i)=>`<option value="${i}" data-no-i18n>${i+1} · ${signed(q.low)} → ${signed(q.high)}</option>`).join("")}</select></label><div class="row"><button data-e="place-step" disabled>Add stairs here</button></div>` : `<p>${stepPicking.transitions.length?"No automatic staircase position found. Try measured placement.":"No clear straight transition found. You can position steps manually."}</p>`;
    return automatic+measuredStepControls(false)+'<div class="row"><button data-e="cancel-step">Cancel</button></div>';
  }
  function measuredStepControls(editing) {
    return stepPicking.transitions.length?`<details><summary>${editing?"Reposition steps precisely":"Place steps precisely"}</summary><p>Choose a transition, measure from its left or top end to the centre of the stairs, then set their width and depth. This only edits the model.</p><label>Staircase transition<select data-measured-step="transition"><option value="">Choose a transition</option>${stepPicking.transitions.map((q,i)=>`<option value="${i}" data-no-i18n>${i+1} · ${signed(q.low)} → ${signed(q.high)} · ${m2(q.length)} m</option>`).join("")}</select></label><div class="nums"><label>Distance to centre (m)<input data-measured-step="distance" inputmode="decimal" value="0"></label><label>Width (m)<input data-measured-step="width" inputmode="decimal" value="1"></label><label>Depth (m)<input data-measured-step="depth" inputmode="decimal" value="1"></label></div><div class="row"><button data-e="preview-measured-step">Preview steps</button><button data-e="place-measured-step">${editing?"Apply measurements":"Add stairs here"}</button></div></details>`:"";
  }
  function stepEditControls(o) {
    if(o.bend||o.turned)return "";
    if(!stepPicking?.editing)return '<div class="row"><button data-e="choose-step-edit">Reposition steps precisely</button></div>';
    const site=stepEditSite(P,f,o);
    stepPicking.transitions=site?stepTransitions(site.model,f,site.main,site.G):[];
    stepPicking.choices=[];stepPicking.index=null;stepPicking.transition=null;stepPicking.measured=null;
    return (stepPicking.transitions.length?measuredStepControls(true):'<p>No clear straight transition found. You can position steps manually.</p>')+'<div class="row"><button data-e="cancel-step">Cancel</button></div>';
  }
  function preciseStep(preview) {
    const editing=stepPicking?.editing, r=editing?find(sel):byId(stepPicking?.id),edge=stepPicking?.transitions?.[stepPicking.transition],
      number=key=>{const v=q$(`[data-measured-step="${key}"]`)?.value.trim().replace(",",".");return v?+v:NaN;};
    if(!r||!stepPicking||r.id!==stepPicking.id)return;
    stepPicking.measured=null;
    const site=editing?stepEditSite(P,f,r):{model:P,main:base(r).id,G:ground()},
      choice=edge&&site&&measuredStep(site.model,f,site.main,edge.key,number("distance"),number("width"),number("depth"),site.G);
    if(!choice){state="Choose a clear measured staircase that stays on the same two garden levels.";tell();return draw();}
    if(preview){stepPicking.measured=choice;state=dirty()?"Not saved yet":"";tell();return draw();}
    act(()=>{
      if(editing)r.r=choice.r;
      else {
        const id="x"+uid();P.items.push({id,name:"Steps",kind:"steps",f,r:choice.r});mode="things";sel={t:"item",id};
      }
      stepPicking=null;
    });
  }
  function chooseMeasuredStep(index) {
    if(!stepPicking)return;
    stepPicking.transition=index===""?null:+index;stepPicking.measured=null;stepPicking.index=null;
    const select=q$("[data-step-choice]");if(select)select.value="";
    const auto=q$("[data-e=place-step]");if(auto)auto.disabled=true;
    const edge=stepPicking.transitions[stepPicking.transition];
    if(edge){
      q$('[data-measured-step="distance"]').value=+(edge.length/2).toFixed(3);
      q$('[data-measured-step="width"]').value=+Math.min(1,edge.length-.1).toFixed(3);
      q$('[data-measured-step="depth"]').value=Math.max(.75,Math.round((edge.high-edge.low)/.17)*.25);
    }
    draw();
  }
  function placeStep() {
    const choice=stepPicking?.choices[stepPicking.index];
    if(!choice||P.items.length>=400) return;
    const r=byId(stepPicking.id), fresh=r&&stepChoices(P,f,base(r).id,ground()).find((q)=>q.low===choice.low&&q.high===choice.high&&q.r.every((v,i)=>v===choice.r[i]));
    if(!fresh) {panel();draw();return;}
    act(()=>{
      const id="x"+uid();P.items.push({id,name:"Steps",kind:"steps",f,r:choice.r});
      mode="things";sel={t:"item",id};stepPicking=null;
    });
  }
  const FENCE_KINDS=["woodfence","picket","metalrail","stonewall"];
  function fenceHeightControls(o) {
    if(!Object.hasOwn(MODEL_HEIGHTS,o.kind))return "";
    const plant = !FENCE_KINDS.includes(o.kind);
    return `<p>${plant?"Decorative plant height only.":"Decorative model height only; this does not assess real fence safety."}</p><div class="nums"><label>${plant?"Plant height (m)":"Fence height (m)"}<input data-fence-height inputmode="decimal" value="${fenceHeight(o)}"></label></div><div class="row"><button data-e="set-fence-height">Apply height</button><button data-e="reset-fence-height">Reset height</button></div>`;
  }
  function setFenceHeight(o,reset=false) {
    if(!Object.hasOwn(MODEL_HEIGHTS,o.kind))return;
    const text=q$("[data-fence-height]")?.value.trim().replace(",","."),height=reset?MODEL_HEIGHTS[o.kind]:text?+text:NaN;
    if(!validFenceHeight(o.kind,height)){state=FENCE_KINDS.includes(o.kind)?"Choose a fence height between 0.2 and 3 metres.":"Choose a valid plant height.";return tell();}
    act(()=>{
      const piece=claim(o),value=+height.toFixed(3);
      if(value===MODEL_HEIGHTS[o.kind])delete piece.height;else piece.height=value;
    });
  }
  function panelTiltControls(o) {
    if(o.kind!=="solar")return "";
    return `<div class="nums"><label>Solar panel tilt (°)<input data-item-tilt type="number" min="0" max="60" step="1" value="${Number.isFinite(o.tilt)?o.tilt:""}" placeholder="31"></label></div><p>Leave blank for original panel angle.</p>`;
  }
  const fenceChoices=(r,kind)=>edgeFenceChoices(P,r,FURNITURE[kind][2],[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs],ground());
  function fenceControls(r) {
    if(P.items.length>=400||!here().some(q=>q.out&&base(q)===base(r)&&yardUp(q)<yardUp(r))) return "";
    if(fencePicking?.id!==r.id) return '<div class="row"><button data-e="choose-fence">Place a fence beside a raised edge</button></div>';
    fencePicking.choices=fenceChoices(r,fencePicking.kind);
    fencePicking.index=null;fencePicking.measured=null;
    const type=`<label>Fence type<select data-fence-kind>${FENCE_KINDS.map(k=>`<option value="${k}" ${k===fencePicking.kind?"selected":""}>${FURNITURE[k][0]}</option>`).join("")}</select></label>`;
    return `<p>Choose a clear straight span on the higher level. The plan previews the decorative fence, leaving stairs and gates clear.</p>${type}${fencePicking.choices.length?`<label>Fence position<select data-fence-choice><option value="">Choose a span</option>${fencePicking.choices.map((q,i)=>`<option value="${i}" data-no-i18n>${i+1} · ${m2(q.length)} m</option>`).join("")}</select></label><div class="row"><button data-e="place-fence" disabled>Place fence here</button></div><details><summary>Place a shorter fence precisely</summary><p>Measure from the left end of the clear span (top end for a vertical fence) to the centre of the fence.</p><div class="nums"><label>Distance to centre (m)<input data-measured-fence="distance" inputmode="decimal" value="" disabled></label><label>Length (m)<input data-measured-fence="length" inputmode="decimal" value="" disabled></label></div><div class="row"><button data-e="preview-measured-fence" disabled>Preview fence</button><button data-e="place-measured-fence" disabled>Apply measurements</button></div></details>`:"<p>No clear straight span found for this fence.</p>"}<div class="row"><button data-e="cancel-fence">Cancel</button></div>`;
  }
  function clearMeasuredFence() {
    if(!fencePicking)return;
    fencePicking.measured=null;
    const button=q$("[data-e=place-fence]");if(button)button.disabled=!fencePicking.choices[fencePicking.index];
  }
  function placeFence(measured=false,preview=false) {
    const choice=fencePicking?.choices[fencePicking.index],r=byId(fencePicking?.id),kind=fencePicking?.kind;
    if(!choice||!r||!FENCE_KINDS.includes(kind)||P.items.length>=400) return;
    const fresh=fenceChoices(r,kind).find(q=>q.turn===choice.turn&&q.r.every((v,i)=>v===choice.r[i]));
    if(!fresh) {panel();draw();return;}
    let fit=fresh;
    if(measured){
      const number=key=>{const text=q$(`[data-measured-fence="${key}"]`).value.trim().replace(",",".");return text?+text:NaN;};
      clearMeasuredFence();
      fit=measuredFenceWithin(fresh,number("distance"),number("length"));
      if(fit){
        const [x,z]=middle(fit.r),obstacles=[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs];
        if(!precisePieceSpot(P,r,{id:Symbol(),f,r:fit.r,turn:fit.turn},x-r.r[0],z-r.r[1],obstacles,ground()))fit=null;
      }
      if(!fit){state="Choose a shorter fence that fits inside the selected clear span.";tell();return draw();}
      if(preview){fencePicking.measured=fit;q$("[data-e=place-fence]").disabled=true;state=dirty()?"Not saved yet":"";tell();return draw();}
    }
    act(()=>{
      const id="i"+uid();
      P.items.push({id,kind,f,r:fit.r,...(fit.turn&&{turn:fit.turn})});
      mode="furniture";sel={t:"item",id};fencePicking=null;
    });
  }
  /* new steps go where higher and lower ground meet: against the middle of the longest such edge without any */
  function stepSpot(w, d) {
    const G = ground(),
      edge = G.ledges()
        .filter(({ left, right }) => left && right && !left.house && !right.house && !left.step && !right.step && Math.abs(left.up - right.up) > 0.05)
        .map((q) => ({ ...q, long: Math.hypot(q.to[0] - q.from[0], q.to[1] - q.from[1]) }))
        .sort((p, q) => q.long - p.long)[0];
    if (!edge) return null;
    const down = edge.left.up > edge.right.up ? 1 : -1,
      [x, z] = [0, 1].map((i) => (edge.from[i] + edge.to[i]) / 2),
      flat = Math.abs(edge.out[1]) > Math.abs(edge.out[0]),
      way = down * Math.sign(edge.out[flat ? 1 : 0]);
    return flat ? boxAt(x - w / 2, way > 0 ? z : z - d, w, d) : boxAt(way > 0 ? x : x - d, z - w / 2, d, w);
  }
  const across = (r, side, at) => {
    const { p } = wallOf(r, side, at),
      d = { W: [-0.1, 0], E: [0.1, 0], N: [0, -0.1], S: [0, 0.1] }[side],
      [x, z] = [p[0] + d[0], p[1] + d[1]];
    return P.rooms.find((q) => q.f === r.f && q !== r && !q.out && x > q.r[0] && x < q.r[2] && z > q.r[1] && z < q.r[3]);
  };
  /* the nearest stretch of wall a door or window fits in. A door also goes in a shed, or in a fence as a gate. */
  function nearestWall(pt, w, reach = 1e9, door = 0, editOpening = undefined) {
    let best = null;
    const walls=wallsOf(P,f), obstacles=editOpening!==undefined?openingObstacles(P,f,editOpening):[];
    for (const r of [...here(), ...(door ? P.items.filter((q) => q.f === f && q.kind === "shed") : [])]) {
      if (r.out && !door) continue;
      for (const side of "NESW") {
        const i=SIDE[side], x=i%2, axis=x?0:1, a=r.r[axis], b=r.r[axis+2], len=b-a;
        const half=Math.min(w,len-.1)/2;
        const slots = isLow(r) ? [[a+half,b-half]] : editOpening!==undefined ? openingSlots(P,r,side,w,editOpening,walls,obstacles) :
          openingRuns(P,r,side,walls).filter((wall)=>wall.b-wall.a>=.1).map((wall)=>[wall.a+Math.min(w,wall.b-wall.a-.1)/2,wall.b-Math.min(w,wall.b-wall.a-.1)/2]);
        for(const [lo,hi] of slots) {
          const m=clamp(pt[axis],lo,hi), d=Math.hypot(pt[axis]-m,pt[1-axis]-(r.shape?sideAt(r,side,m):r.r[i]));
          if(d >= (best?.d ?? reach)-1e-6) continue;
          const at=(m-a)/len, o=across(r,side,at);
          if(r.out ? o||side===(inFront(P,r)?"S":"N") : r.kind!=="shed"&&o&&base(o)===base(r)) continue;
          best={d,room:r.id,side,at};
        }
      }
    }
    return best;
  }
  const wallLength = (o) => {const r=host(o.room).r, axis="NS".includes(o.side)?0:1; return r[axis+2]-r[axis];};
  function fittedOpening(o,width,at) {
    const r=host(o.room),axis="NS".includes(o.side)?0:1, centre=r.r[axis]+at*wallLength(o);
    return openingSlots(P,r,o.side,width,o.id).some(([lo,hi])=>centre>=lo-.0005&&centre<=hi+.0005);
  }
  const blockedOpening = () => {state="The opening needs a clear stretch of wall.";tell();};
  function preciseOpening(o) {
    const value=q$("[data-wall-position]").value.trim().replace(",","."), at=+((+value/wallLength(o)).toFixed(4));
    const r=host(o.room), axis="NS".includes(o.side)?0:1, len=wallLength(o), current=r.r[axis]+o.at*len, desired=r.r[axis]+at*len;
    // Keep the same physical wall run, and hence its interior/exterior neighbours.
    // Drag the opening deliberately when it needs to move to another wall.
    const run=openingRuns(P,r,o.side).find((w)=>current>=w.a&&current<=w.b);
    if(!value||!Number.isFinite(at)||at<0||at>1||!run||desired<run.a||desired>run.b||!fittedOpening(o,o.w,at)) return blockedOpening();
    act(()=>{o.at=at;});
  }
  function gardenGateControls(o) {
    const r=host(o.room);if(!r?.out||!isGate(o,r))return "";
    return `<details><summary>Position garden gate precisely</summary><p>Measure along the chosen garden side from its left or top edge to the centre of the gate. Use a clear straight fence run; this only edits the model.</p><div class="nums"><label>Distance to centre (m)<input data-garden-gate="distance" inputmode="decimal" value="${+(o.at*wallLength(o)).toFixed(3)}"></label><label>Width (m)<input data-garden-gate="width" inputmode="decimal" value="${o.w}"></label></div><div class="row"><button data-e="preview-gate">Preview gate</button><button data-e="apply-gate">Place opening</button></div></details>`;
  }
  function preciseGardenGate(o,preview) {
    const number=key=>{const v=q$(`[data-garden-gate="${key}"]`)?.value.trim().replace(",",".");return v?+v:NaN;},
      distance=number("distance"),width=number("width"),fitGate=measuredGardenGate(P,o,distance,width);
    gardenGatePreview=null;
    if(!fitGate){state="Choose a clear straight gate span on one garden level, away from corners, other gates and obstructions.";tell();return draw();}
    if(preview){gardenGatePreview={id:o.id,r:fitGate.rect};fit=true;state=dirty()?"Not saved yet":"";tell();return draw();}
    act(()=>{o.at=fitGate.at;o.w=fitGate.w;fit=true;});
  }
  // Only manual decorative floor pieces or unlinked legacy garden structures.
  // A shed with a mapped opening keeps its normal movement workflow; its
  // associated opening and any live devices must never be reconfigured here.
  const gardenStructure=o=>["shed","round","pool"].includes(o.kind)&&!P.openings.some(q=>q.room===o.id);
  const precisePieceRooms=(o)=>P.items.includes(o)&&(isFurniture(o)||gardenStructure(o))&&!canWork(o)&&!o.device&&!o.start&&o.kind!=="rug"
    ? here().filter(r=>!!r.out===(OUTDOORS.includes(o.kind)||gardenStructure(o))) : [];
  // A pool must fit wholly on one clear, level garden surface, including
  // after ordinary pointer dragging or resizing, not just precise placement.
  function poolFootprint(o, r) {
    if(o.kind!=="pool")return true;
    const [x,z]=middle(r), G=ground(),room=G.owner(x,z)?.room;
    if(!room?.out)return false;
    const obstacles=[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs];
    return Boolean(precisePieceSpot(P,room,{...o,r},x-room.r[0],z-room.r[1],obstacles,G));
  }
  function pieceControls(o) {
    const rooms=precisePieceRooms(o);
    if(!rooms.length)return "";
    const [x,z]=middle(o.r),room=rooms.findLast(r=>holds(r,x,z))||rooms[0],number=v=>+v.toFixed(4),
      flat=((o.turn||0)>>1)%2,wide=o.r[flat?3:2]-o.r[flat?1:0],deep=o.r[flat?2:3]-o.r[flat?0:1];
    return `<details><summary>Position precisely</summary><p>Choose a room section or garden level, then measure from its left and top edges to the centre of the item.</p>${room.out?"<p>Items can cross joined parts of the same garden at the same height.</p>":"<p>Furniture can cross a joined section of the same room if its entire footprint fits.</p>"}<div class="nums"><label>Room or garden level<select data-piece-room>${rooms.map((r,i)=>`<option value="${esc(r.id)}" ${r===room?"selected":""} data-no-i18n>${esc(label(r))}${r.of?" · "+(i+1):""}${r.out?" · "+signed(yardUp(r)):""}</option>`).join("")}</select></label><label>From left edge (m)<input data-piece-x inputmode="decimal" value="${number(x-room.r[0])}"></label><label>From top edge (m)<input data-piece-z inputmode="decimal" value="${number(z-room.r[1])}"></label><label>Width (m)<input data-piece-w inputmode="decimal" value="${number(wide)}"></label>${o.kind==="round"?"":`<label>Depth (m)<input data-piece-d inputmode="decimal" value="${number(deep)}"></label>`}</div><div class="row"><button data-e="preview-piece">Preview item</button><button data-e="placepiece">Place item</button></div></details>`;
  }
  function placePiece(o,preview=false) {
    const room=byId(q$("[data-piece-room]")?.value),number=key=>{const text=q$(key)?.value.trim().replace(",",".");return text?+text:NaN;},
      x=number("[data-piece-x]"),z=number("[data-piece-z]"),w=number("[data-piece-w]"),d=o.kind==="round"?w:number("[data-piece-d]");
    piecePreview=null;
    const obstacles=[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs],
      flat=((o.turn||0)>>1)%2,wide=o.r[flat?3:2]-o.r[flat?1:0],deep=o.r[flat?2:3]-o.r[flat?0:1],
      unchanged=Math.abs(w-wide)<.000051&&Math.abs(d-deep)<.000051,
      G=room?.out?ground():null,
      r=precisePieceRooms(o).includes(room)&&(unchanged
        ? precisePieceSpot(P,room,o,x,z,obstacles,G)
        : preciseSizedPieceSpot(P,room,o,x,z,w,d,least(o),obstacles,G));
    if(!r) {state="The item needs a clear space within the selected room or level.";tell();return draw();}
    if(preview){piecePreview={id:o.id,r,turn:o.turn||0};fit=true;state=dirty()?"Not saved yet":"";tell();return draw();}
    act(()=>{o.r=r;});
  }
  /* the blinds, curtains and garage doors the house may show */
  const blinds = () => (stock.covers || []).filter((c) => !P.hidden.includes(c.id));
  const settleDoor = (o) => {
    const r = host(o.room);
    if (isLow(r)) o.door = 1;
    if (!o.door) delete o.gate;
    o.inner = !isLow(r) && o.door && !sensed(o.id) && across(r, o.side, o.at) ? 1 : 0;
    if (!o.door || isLow(r) || o.inner || isGate(o, r)) delete o.style; // these are doors to the outside
    if (isLow(r) || o.inner || isGarage(o)) for (const k of ["blind", "shade"]) delete o[k];
    if (!o.blind && !isGarage(o)) for (const k of ["cover", "coverAuto", "uncover"]) delete o[k];
  };
  const FLIP = { N: "S", S: "N", E: "W", W: "E" };
  function afterSwap(rooms) {
    for (const o of P.openings) {
      const r = host(o.room);
      if (!rooms.includes(r)) continue;
      const inside = !!across(r, o.side, o.at),
        wants = !!o.inner;
      if (inside !== wants && !!across(r, FLIP[o.side], o.at) === wants) o.side = FLIP[o.side];
    }
  }
  const clashes = () => {
    const out = [],
      h = here();
    h.forEach((a, i) =>
      h.slice(i + 1).forEach((b) => {
        if (!a.out && !b.out && !(a.angle_pair && a.angle_pair===b.angle_pair) && over(a, b, 0) > 0.04 && over(a, b, 1) > 0.04) out.push([a, b]);
      }),
    );
    return out;
  };

  const ANGLE_NOTE="Angled rooms stay unmapped. Remove the partition before editing walls or fittings.";
  const angledFloor=()=>P.rooms.some(r=>r.f===f&&r.angle_pair);
  const angleValid=(plan,floor)=>{
    if(!plan.rooms.some(r=>r.f===floor&&r.angle_pair))return true;
    const checked=diagonalPairs(plan,floor);
    return checked.ok&&(!checked.geometry||polygonWallPanels(checked.geometry,plan.openings.filter(o=>plan.rooms.some(r=>r.f===floor&&!r.out&&r.id===o.room))).ok);
  };
  const anglePlan=(room,which,id)=>{
    if(!room||!ANGLE_KINDS.has(room.kind)||usual(room).length||P.items.some(o=>angleItemTouches(room,o))||room.out||room.of||room.area||room.hub||room.turn||room.shape||room.angle_pair||
      P.rooms.length>=60||P.rooms.some(r=>r.of===room.id)||
      P.lamps.flatMap(dotsOf).concat(P.things,P.cameras).some(d=>d.room===room.id))return null;
    const shapes=diagonalShapes(which);
    if(!shapes||room.r[2]-room.r[0]<1.2||room.r[3]-room.r[1]<1.2)return null;
    const plan=planOf(P),a=plan.rooms.find(r=>r.id===room.id);
    Object.assign(a,{own:1,angle_pair:a.id,shape:shapes[0]});
    const b={...copy(a),id,name:(a.name+" 2").slice(0,60),shape:shapes[1]};
    plan.rooms.push(b);
    return angleValid(plan,room.f)?[a,b]:null;
  };
  function splitAngle(room,which){
    let id="a"+uid();while(P.rooms.some(r=>r.id===id))id+="x";
    const pair=anglePlan(room,which,id);
    if(!pair)return;
    act(()=>{Object.assign(room,pair[0]);P.rooms.push(pair[1]);sel={t:"room",id:room.id};});
  }
  function removeAngle(room){
    if(!room?.angle_pair)return;
    const primary=P.rooms.find(r=>r.angle_pair===room.angle_pair&&r.id===room.angle_pair);
    if(!primary)return;
    act(()=>{P.rooms=P.rooms.filter(r=>r.angle_pair!==room.angle_pair||r===primary);delete primary.angle_pair;delete primary.shape;sel={t:"room",id:primary.id};});
  }
  /* the two ends of the wall of the angled room in hand, to drag round its outline */
  function angleWall(){
    const room=mode==="rooms"&&sel?.t==="room"&&find(sel);
    if(!room?.angle_pair)return null;
    const [first,second]=[true,false].map(primary=>P.rooms.find(r=>r.angle_pair===room.angle_pair&&(r.id===room.angle_pair)===primary)),
      ends=first&&second&&wallEnds(first.shape,second.shape);
    if(!ends)return null;
    const [a,b,c,d]=first.r;
    return {first,second,ends,spots:ends.map(([u,v])=>[a+(c-a)*u,b+(d-b)*v])};
  }
  // A place that would cross furniture, spoil a neighbour's door or leave a sliver is passed over: the wall stays where it was.
  function moveWall(end,x,z){
    const wall=angleWall();if(!wall)return;
    const ends=wall.ends.map(p=>[...p]);ends[end]=outlinePoint(wall.first.r,x,z);
    const shapes=splitShapes(...ends),[a,b,c,d]=wall.first.r;
    if(!shapes||shapes.some(shape=>Math.abs(polygonArea(shape))*(c-a)*(d-b)<.5))return;
    const plan=planOf(P);
    [wall.first,wall.second].forEach((room,i)=>{plan.rooms.find(r=>r.id===room.id).shape=shapes[i];});
    if(!angleValid(plan,wall.first.f))return;
    wall.first.shape=shapes[0];wall.second.shape=shapes[1];
  }
  const angleRoom=()=>P.rooms.find(r=>r.id===angleTarget&&r.f===f&&r.angle_pair);
  const anglePieces=()=>P.items.filter(o=>angledFurnitureRoom(P,o)?.f===f);
  function angleFurnish(room){
    if(!room?.angle_pair||room.f!==f)return;
    angleTarget=room.id;mode="furniture";sel=null;panel();draw();
  }
  const angleObstacles=()=>[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs];
  function checkAnglePiece(room,piece){
    if(!angledFurnitureFits(room,piece))return false;
    const [x,z]=middle(piece.r),r=precisePieceSpot(P,room,piece,x-room.r[0],z-room.r[1],angleObstacles(),null);
    return r&&r.every((v,i)=>Math.abs(v-piece.r[i])<.000051);
  }
  const angleFailure=()=>{state="The item needs a clear space within the selected room or level.";tell();draw();};
  function addAngled(kind){
    const room=angleRoom();if(!room||!ANGLE_FURNITURE.has(kind)||P.items.length>=400)return;
    const [a,b,c,d]=room.r,[,w,h]=FURNITURE[kind],points=cornersOf(room),mid=middleOfOutline(points),
      grid=Math.max(.2,(c-a)/50,(d-b)/50),candidate={id:"x"+uid(),kind,f,undevice:1},obstacles=angleObstacles();
    let best=null,nearest=Infinity;
    for(let x=a+.05+w/2;x<=c-.05-w/2;x+=grid)for(let z=b+.05+h/2;z<=d-.05-h/2;z+=grid){
      const dist=Math.hypot(x-mid[0],z-mid[1]);if(dist>=nearest)continue;
      candidate.r=[x-w/2,z-h/2,x+w/2,z+h/2].map(v=>+v.toFixed(3));
      if(!angledFurnitureFits(room,candidate))continue;
      const r=precisePieceSpot(P,room,candidate,x-a,z-b,obstacles,null);
      if(r&&angledFurnitureFits(room,{...candidate,r})){best=r;nearest=dist;}
    }
    if(!best)return angleFailure();
    act(()=>{P.items.push({...candidate,r:best});sel={t:"item",id:candidate.id};});
  }
  function furnishGarden(room){
    const obstacles=[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs],G=ground();
    const set=gardenPieces(room,P.rooms.filter(q=>q.f===room.f&&!q.out),FURNITURE,
      (piece,x,z,taken)=>precisePieceSpot(P,room,piece,x,z,[...obstacles,...taken],G),400-P.items.length);
    if(!set.length){state="There isn’t room for anything more here.";tell();return draw();}
    act(()=>{P.items.push(...set.map(q=>({id:"i"+uid(),...q})));});
  }
  function editAngled(piece,turn=false){
    const room=angledFurnitureRoom(P,piece);if(!room||room.f!==f)return;
    const next=copy(piece);
    if(turn)turned(next);
    else{
      const num=key=>{const s=q$(`[data-angle-item="${key}"]`)?.value.trim().replace(",",".");return s?+s:NaN;},
        x=num("x"),z=num("z"),w=num("w"),d=num("d");
      if(![x,z,w,d].every(Number.isFinite)||w<.1||d<.1)return angleFailure();
      const cx=room.r[0]+x,cz=room.r[1]+z;
      next.r=[cx-w/2,cz-d/2,cx+w/2,cz+d/2].map(v=>+v.toFixed(3));
    }
    if(!checkAnglePiece(room,next))return angleFailure();
    act(()=>{Object.assign(piece,next);});
  }
  function angleFurniturePanel(piece){
    const owner=angledFurnitureRoom(P,piece),room=owner||angleRoom();
    if(room)angleTarget=room.id;
    const rooms=here().filter(r=>r.angle_pair),choose='<div class="row">'+rooms.map(r=>`<button data-angle-room="${esc(r.id)}" aria-pressed="${r===room}">${own(r.name)}</button>`).join("")+'</div>';
    let h='<p>Place unlinked furniture precisely inside the selected room.</p>'+choose;
    if(!room)return h;
    if(!piece||!owner)return h+catalogue();
    const [x,z]=middle(piece.r),fmt=v=>+v.toFixed(3),input=(key,label,v)=>`<label>${label}<input data-angle-item="${key}" inputmode="decimal" value="${fmt(v)}"></label>`;
    h+=`<p class="big">${FURNITURE[piece.kind][0]}</p><div class="nums">${input("x","From left edge (m)",x-room.r[0])}${input("z","From top edge (m)",z-room.r[1])}${input("w","Across",piece.r[2]-piece.r[0])}${input("d","Front to back",piece.r[3]-piece.r[1])}</div>${itemColours(piece)}<div class="row"><button data-e="angle-place">Place item</button><button data-e="angle-turn">Turn it</button><button data-e="angle-remove-piece">Remove</button></div>`;
    return h;
  }
  const angleControls=room=>[0,1].map(which=>anglePlan(room,which,"angled-preview-"+uid())?'<button data-e="angle-'+which+'">'+(which===0?"Split diagonally (top right to bottom left)":"Split diagonally (top left to bottom right)")+'</button>':"").join("");

  /* ---------- Keeping it ---------- */
  const mark = () => {
    insetPreview=null;roomPartPreview=null;gardenCornerPreview=null;gardenGatePreview=null;piecePreview=null;
    if(fencePicking) {fencePicking.index=null;fencePicking.measured=null;}
    if(stepPicking) stepPicking.measured=null;
    before ??= JSON.stringify(P);
  };
  function commit() {
    const b = before;
    before = null;
    if (b) {
      pairContacts(P, stock.contacts);
      pairCovers(P, blinds());
    }
    if (!b || b === JSON.stringify(P)) return;
    undo.push(b);
    if (undo.length > 80) undo.shift();
    redo = [];
    store();
  }
  const dirty = () => JSON.stringify(planOf(P)) !== kept;
  function store() {
    asked = false;
    state = dirty() ? "Not saved yet" : "";
    tell();
  }
  // the lamps and things follow their rooms' Home Assistant areas, so they are put in again after a room's area or name changes
  function rehome() {
    P = load(planOf(P));
  }
  async function keep() {
    if (busy) return;
    document.activeElement?.blur?.();
    root.activeElement?.blur();
    if(P.floors.some((_,i)=>!angleValid(planOf(P),i))){state=ANGLE_NOTE;tell();return;}
    busy = true;
    state = "Saving";
    tell();
    const plan = planOf(P),
      text = JSON.stringify(plan);
    try {
      await save(text === first ? null : plan);
      close(true);
    } catch (error) {
      busy = false;
      state = error?.message || "Could not save.";
      tell();
    }
  }
  function leave() {
    if (busy) return;
    if (dirty() && !asked) {
      asked = true;
      return tell();
    }
    close(false);
  }
  function close(changed) {
    if (!on) return;
    on = false;
    aid?.close();
    stopMarking();
    watch.disconnect();
    done(changed);
  }
  const step = (from, to) => {
    if (!from.length) return;
    to.push(JSON.stringify(P));
    P = JSON.parse(from.pop());
    chosenCorner = null;
    f = Math.min(f, P.floors.length - 1);
    if (sel && !find(sel)) sel = null;
    store();
    floors();
    panel();
    draw();
  };
  const tell = () => {
    if (!on) return;
    const e = q$("#e-state");
    if (e.textContent !== state) e.textContent = state;
    q$("[data-e=save]").disabled = busy || !dirty();
    const c = asked ? "Leave without saving" : "Close";
    if (q$("[data-e=leave]").textContent !== c) q$("[data-e=leave]").textContent = c;
    for (const [id, a] of [
      ["undo", undo],
      ["redo", redo],
    ])
      q$(`[data-e=${id}]`).disabled = !a.length;
  };
  const act = (fn) => {
    mark();
    fn();
    commit();
    panel();
    draw();
  };

  /* ---------- The rooms a light lights ---------- */
  const dotsOf = (l) => [l, ...(l.also || [])], // where it hangs in each of them
    litBy = (l, r) => dotsOf(l).find((d) => base(byId(d.room)) === r),
    freeSpot = (r) =>
      [
        [0.5, 0.5],
        [0.3, 0.5],
        [0.7, 0.5],
        [0.5, 0.3],
        [0.5, 0.7],
      ].find((p) => ![...P.lamps.flatMap(dotsOf), ...P.things].some((d) => d.room === r.id && Math.hypot(d.p[0] - p[0], d.p[1] - p[1]) < 0.12)) || [0.5, 0.5];
  /* each room once, the first being the light's own place */
  function settleLight(l, dots) {
    dots = dots.filter((d, i) => byId(d.room) && dots.findIndex((q) => byId(q.room) && base(byId(q.room)) === base(byId(d.room))) === i);
    if (!dots.length) return delete l.set;
    const [own, ...also] = dots.map(({ room, p }) => ({ room, p }));
    Object.assign(l, own, { set: 1, also });
    if (!also.length) delete l.also;
  }
  function light(id, r, yes) {
    const l = P.lamps.find((q) => q.id === id);
    if (!l) P.lamps.push({ ...stock.lamps.find((q) => q.id === id), room: r.id, p: freeSpot(r), set: 1 });
    else settleLight(l, yes ? [...dotsOf(l), { room: r.id, p: freeSpot(r) }] : dotsOf(l).filter((d) => base(byId(d.room)) !== r));
  }
  const lightTick = (l, r, name, small) => {
    const lit = P.lamps.find((q) => q.id === l.id),
      yes = !!lit && !!litBy(lit, r);
    return `<label class="tick"><input type="checkbox" data-light="${esc(l.id)}" data-in="${esc(r.id)}" ${yes ? "checked" : ""} ${yes && dotsOf(lit).length < 2 ? "disabled" : ""}><span data-no-i18n>${esc(name)}${small ? `<small>${esc(small)}</small>` : ""}</span></label>`;
  };
  const mainRooms = () => P.rooms.filter((r) => !r.of).sort((a, b) => a.f - b.f || (a.out || 0) - (b.out || 0) || a.name.localeCompare(b.name));
  const roomsLit = (l) =>
    `<h3>Rooms it lights</h3><div class="ticks">${mainRooms()
      .map((r) => lightTick(l, r, r.name, r.f !== f ? P.floors[r.f].name : ""))
      .join("")}</div>`;
  const lightsHere = (r) => {
    const all = stock.lamps.filter((l) => !P.hidden.includes(l.id)).sort((a, b) => a.name.localeCompare(b.name)),
      n = P.lamps.filter((l) => litBy(l, r)).length;
    return all.length
      ? `<details class="lit" ${litOpen ? "open" : ""}><summary><span>Lights in this room</span><span> · <b id="e-lit" data-no-i18n>${n}</b></span></summary><p>A light can be in more than one room. Tick it in each room it lights.</p><div class="ticks">${all
          .map((l) => {
            const at = P.lamps.find((q) => q.id === l.id),
              others = at ? dotsOf(at).map((d) => base(byId(d.room))).filter((q) => q !== r) : [];
            return lightTick(l, r, l.name, others.map((q) => q.name).join(", "));
          })
          .join("")}</div></details>`
      : "";
  };

  /* ---------- What can be picked ---------- */
  const find = (x) =>
    x &&
    {
      room: () => byId(x.id),
      door: () => P.openings.find((o) => o.id === x.id),
      item: () => P.items.find((o) => o.id === x.id) || standing().find((o) => o.id === x.id),
      stairs: () => P.stairs.find((o) => o.id === x.id),
      lamp: () => P.lamps.find((o) => o.id === x.id),
      thing: () => P.things.find((o) => o.id === x.id),
      camera: () => P.cameras.find((o) => o.id === x.id),
    }[x.t]();
  // the dot in hand: a light has one in each room it lights
  const inHand = (o) => (sel.t === "lamp" && dotsOf(o)[sel.k || 0]) || o;
  const spot = (d) => {
    const [a, b, c, e] = byId(d.room).r;
    return [a + (c - a) * d.p[0], b + (e - b) * d.p[1]];
  };
  const grips = (o) => {
    if (isCamera(o)) {
      // one dot, at the far end of what it sees: it turns the camera and says how far it looks
      const [x, z] = spot(o),
        a = (o.aim * Math.PI) / 180;
      return [[X(x + Math.sin(a) * o.far), Y(z - Math.cos(a) * o.far)]];
    }
    if (o.turn % 2) return []; // across a corner: its size is set under the plan
    const [a, b, c, d] = o.r,
      x = X((a + c) / 2),
      y = Y((b + d) / 2),
      px = (c - a) * s < 96 ? 13 : 0,
      py = (d - b) * s < 96 ? 13 : 0;
    return [
      [X(a) - px, y],
      [x, Y(b) - py],
      [X(c) + px, y],
      [x, Y(d) + py],
    ];
  };
  /* halfway along each side: drawing a new point must not exceed the saved plan limit */
  const editingCorners = (r) => r.out && (r.shape || cornerRoom === r.id),
    middles = (r) => cornersOf(r).length >= MAX_CORNERS ? [] : cornersOf(r).map((p, i, all) => [X((p[0] + all[(i + 1) % all.length][0]) / 2), Y((p[1] + all[(i + 1) % all.length][1]) / 2), 1]);
  const near = (list, at, e, max) => {
    let b = null,
      m = max;
    for (const o of list) {
      const [x, y] = at(o),
        d = Math.hypot(x - e[0], y - e[1]);
      if (d < m) {
        m = d;
        b = o;
      }
    }
    return b;
  };
  const metres = ([x, y]) => [(x - ox) / s, (y - oy) / s];
  const inside = (r, [x, y]) => x > X(r[0]) && x < X(r[2]) && y > Y(r[1]) && y < Y(r[3]),
    size = (r) => (r[2] - r[0]) * (r[3] - r[1]);
  const inPiece=(o,p)=>{
    if(o.turn%2&&FENCE_KINDS.includes(o.kind)) {
      const [x,z]=middle(o.r),cx=X(x),cz=Y(z);
      p=[cx+(p[0]-cx+p[1]-cz)*Math.SQRT1_2,cz+(p[1]-cz-p[0]+cx)*Math.SQRT1_2];
    }
    return inside(o.r,p);
  };
  function pick(e) {
    if (mode === "rooms") {
      const r = here()
        .filter((q) => holds(q, ...metres(e)))
        .sort((a, b) => (a.out || 0) - (b.out || 0) || (a.out ? (b.of ? 1 : 0) - (a.of ? 1 : 0) : 0) || size(a.r) - size(b.r))[0];
      return r && { t: "room", id: r.id };
    }
    if (mode === "doors") {
      const o = near(
        P.openings.filter((q) => host(q.room).f === f),
        (q) => {
          const { p } = wallOf(host(q.room), q.side, q.at);
          return [X(p[0]), Y(p[1])];
        },
        e,
        30,
      );
      return o && { t: "door", id: o.id };
    }
    if (mode === "furniture") {
      const o = standing()
        .filter((q) => inPiece(q,e) || Math.hypot(X(middle(q.r)[0]) - e[0], Y(middle(q.r)[1]) - e[1]) < 14)
        .sort((a, b) => (a.kind === "rug") - (b.kind === "rug") || size(a.r) - size(b.r))[0];
      return o && { t: "item", id: o.id };
    }
    const dots = [...P.lamps.flatMap((l) => dotsOf(l).map((o, k) => ({ t: "lamp", o, id: l.id, k }))), ...P.things.map((l) => ({ t: "thing", o: l })), ...P.cameras.map((l) => ({ t: "camera", o: l }))].filter((d) => byId(d.o.room).f === f),
      d = near(
        dots,
        (q) => {
          const p = spot(q.o);
          return [X(p[0]), Y(p[1])];
        },
        e,
        24,
      );
    if (d) return { t: d.t, id: d.id || d.o.id, ...(d.k && { k: d.k }) };
    const big = [...P.stairs.map((o) => ({ t: "stairs", o })), ...P.items.filter((o) => !isFurniture(o)).map((o) => ({ t: "item", o }))]
      .filter((q) => q.o.f === f && inside(q.o.r, e))
      .sort((a, b) => size(a.o.r) - size(b.o.r))[0];
    return big && { t: big.t, id: big.o.id };
  }

  /* ---------- Moving walls: two rooms move together only where one wall is between them. Outside walls are free, so a room can
     stick out past the next one, and the garden simply runs up to whatever the house does. ---------- */
  function group(r, i) {
    const ax = i % 2,
      c = r.r[i],
      set = [[r, i]];
    if (follow)
      for (let n = 0; n < set.length; n++)
        for (const q of here())
          for (const j of [ax, ax + 2])
            if (
              !q.out &&
              !r.out &&
              j !== set[n][1] &&
              Math.abs(q.r[j] - c) < 0.03 &&
              !set.some(([a, b]) => a === q && b === j) &&
              over(set[n][0], q, 1 - ax) > 0.03
            )
              set.push([q, j]);
    return set;
  }
  const limit = (set, v) => {
    for (const [q, j] of set) {
      const axis = j % 2, length = q.r[axis + 2] - q.r[axis];
      // Avoid squeezing a joined indoor section until its door or window extends
      // past the corner. Existing imperfect layouts can still grow, never worsen.
      const along = axis === 0 ? "NS" : "EW";
      const minimum = q.out || !(q.of || P.rooms.some((r) => r.of === q.id)) ? MIN : Math.max(MIN, ...P.openings.filter((o) => o.room === q.id && along.includes(o.side))
        .map((o) => Math.min(length, o.w / Math.max(.001, 2 * Math.min(o.at, 1-o.at)))));
      v = j < 2 ? Math.min(v, q.r[j+2]-minimum) : Math.max(v, q.r[j-2]+minimum);
    }
    return v;
  };
  const lines = (ax, skip) => P.rooms.filter((q) => !skip.includes(q)).flatMap((q) => [q.r[ax], q.r[ax + 2]]);
  const pull = (v, ax, skip) => {
    let b = null,
      m = Math.min(9 / s, 0.07);
    for (const c of lines(ax, skip))
      if (Math.abs(c - v) < m) {
        m = Math.abs(c - v);
        b = c;
      }
    return b;
  };
  const moveEdge = (set, v) => {
    v = limit(set, v);
    for (const [q, j] of set) q.r[j] = +v.toFixed(3);
  };
  const yards = (set) => {
    const [r, i] = set[0],
      ax = i % 2;
    return r.out
      ? []
      : here()
          .filter((q) => q.out)
          .flatMap((q) =>
            [ax, ax + 2].filter((j) => j !== i && Math.abs(q.r[j] - r.r[i]) < 0.03 && over(q, r, 1 - ax) > 0.03).map((j) => [q, j, q.r[j]]),
          );
  };
  const reach = (list, v) => {
    for (const [q, j, c] of list) q.r[j] = +(j < 2 ? Math.min(c, v) : Math.max(c, v)).toFixed(3);
  };
  // A measured or dragged edge can extend an adjoining garden too. Capture
  // the original physical positions before either boundary is touched.
  const gardensStanding = (set, nearby) => [...new Set([...set,...nearby].map(([q])=>q).filter(q=>q.out))].map(q=>[q,standingOn(q)]);
  const restoreGardens = (saved) => { for (const [q,on] of saved) restoreStanding(q,on); };
  function resize(r, ax, to) {
    const a = group(r, ax),
      b = group(r, ax + 2),
      useFar = b.length < 2 || a.length > 1,
      set = useFar ? b : a,
      y = yards(set), planted=gardensStanding(set,y);
    moveEdge(set, useFar ? r.r[ax] + to : r.r[ax + 2] - to);
    reach(y, set[0][0].r[set[0][1]]);
    restoreGardens(planted);
  } // grow into free space first, so the next room keeps its size
  const reshape = (o, w, d) => {
    const x = (o.r[0] + o.r[2]) / 2,
      z = (o.r[1] + o.r[3]) / 2;
    const r = [x - w / 2, z - d / 2, x + w / 2, z + d / 2].map((v) => +v.toFixed(3));
    if(poolFootprint(o,r))o.r=r;
    else {state="The item needs a clear space within the selected room or level.";tell();}
  };

  /* ---------- Drawing ---------- */
  function frame() {
    const floor = [...P.rooms.filter((r) => r.f === f), ...(gardenCornerPreview?[gardenCornerPreview]:[])],
      house = [...floor.filter((r) => !r.out), ...(roomPartPreview ? [{r:roomPartPreview.r}] : [])],
      end = Math.max(...house.map((r) => r.r[3])),
      all =
        mode === "things" || !house.length || (sel?.t === "room" && byId(sel.id)?.out) || (sel?.t === "door" && isLow(host(find(sel)?.room)))
          ? floor
          : [
              ...house,
              ...floor
                .filter((r) => r.out)
                .map((r) => ({
                  r: [
                    Math.max(r.r[0], Math.min(...house.map((q) => q.r[0])) - 1.6),
                    Math.max(r.r[1], Math.min(...house.map((q) => q.r[1])) - 1.6),
                    Math.min(r.r[2], Math.max(...house.map((q) => q.r[2])) + 1.6),
                    Math.min(r.r[3], end + 1.6),
                  ],
                })),
            ],
      a = Math.min(...all.map((r) => r.r[0])),
      b = Math.min(...all.map((r) => r.r[1])),
      c = Math.max(...all.map((r) => r.r[2])),
      d = Math.max(...all.map((r) => r.r[3]));
    s = Math.max(4, Math.min((W - 44) / (c - a), (V - 64) / (d - b), 110));
    ox = W / 2 - ((a + c) / 2) * s;
    oy = V / 2 - ((b + d) / 2) * s;
  }
  /* a camera and the ground it covers, as large as they go, to line its picture up */
  function closeUp(o) {
    const all = lensesOf(o).flatMap((lens) => ((q) => [[q.x, q.z], ...q.edge])(sightOf(P, lens))),
      [a, b] = [0, 1].map((i) => Math.min(...all.map((q) => q[i])) - 0.6),
      [c, d] = [0, 1].map((i) => Math.max(...all.map((q) => q[i])) + 0.6);
    s = Math.max(4, Math.min((W - 44) / (c - a), (V - 64) / (d - b), 110));
    ox = W / 2 - ((a + c) / 2) * s;
    oy = V / 2 - ((b + d) / 2) * s;
    fit = false;
  }
  function hold() {
    const all = P.rooms.filter((r) => r.f === f),
      keep = (o, lo, hi, room) => {
        const a = o + lo * s,
          b = o + hi * s,
          m = 28;
        return b - a <= room - 2 * m ? o + clamp(a, m, room - m - (b - a)) - a : o + clamp(a, room - m - (b - a), m) - a;
      };
    ox = keep(ox, Math.min(...all.map((r) => r.r[0])), Math.max(...all.map((r) => r.r[2])), W);
    oy = keep(oy, Math.min(...all.map((r) => r.r[1])), Math.max(...all.map((r) => r.r[3])), V);
  } // the plan can't be pushed off the screen
  /* A garden can be longer than the board and have rooms standing in it: its name goes in the largest clear part on show. */
  function inSight(room) {
    if (!room.out) return room.r;
    const see = [-ox / s, (24 - oy) / s, (W - ox) / s, (V - 24 - oy) / s];
    let r = room.r.map((v, i) => (i < 2 ? Math.max(v, see[i]) : Math.min(v, see[i])));
    if (r[2] - r[0] < 0.4 || r[3] - r[1] < 0.4) return room.r;
    for (const q of here())
      if (q !== room && q.id !== room.of && over(q, { r }, 0) > 0.05 && over(q, { r }, 1) > 0.05)
        r = [0, 1, 2, 3].map((i) => r.map((v, j) => (j === i ? q.r[(i + 2) % 4] : v))).sort((x, y) => size(y) - size(x))[0];
    return r;
  }
  function words(t, w, n = 14) {
    const max = Math.max(3, Math.floor((w - 6) / (n * 0.54))),
      out = [];
    for (const x of t.split(" ")) {
      if (out.length && (out.at(-1) + " " + x).length <= max) out[out.length - 1] += " " + x;
      else out.push(x);
    }
    const long = Math.max(...out.map((x) => x.length));
    return [out, long > max ? Math.max(10, (n * max) / long) : n];
  }
  const m2 = (v) => {
    const odd = Math.abs(v % 0.1);
    return v.toFixed(odd > 0.04 && odd < 0.06 ? 2 : 1);
  };
  function draw() {
    if (!on) return;
    const svg = q$("svg.board");
    W = svg.clientWidth;
    V = svg.clientHeight;
    if (!W || !V) return;   // no room for the plan yet
    if (fit && !drag?.moved) frame();
    else if (fit);
    else if (!drag || drag.kind === "pan") hold();
    svg.setAttribute("viewBox", `0 0 ${W} ${V}`);
    let h = "",
      g = "";
    const g0 = X(0) % s,
      g1 = Y(0) % s;
    let grid = "";
    for (let x = g0; x < W; x += s) grid += `M${x.toFixed(1)} 0V${V}`;
    for (let y = g1; y < V; y += s) grid += `M0 ${y.toFixed(1)}H${W}`;
    h += `<path d="${grid}" class="grid"/>`;
    h += aid?.under(X, Y, s) || "";
    svg.classList.toggle("tracing", Boolean(aid?.tracing()));
    const box = (r, c, more = "") =>
      `<rect x="${X(r[0]).toFixed(1)}" y="${Y(r[1]).toFixed(1)}" width="${((r[2] - r[0]) * s).toFixed(1)}" height="${((r[3] - r[1]) * s).toFixed(1)}" class="${c}" ${more}/>`;
    for (const r of P.rooms) if (r.f !== f && !r.out) h += box(r.r, "ghost");
    const bad = new Set(clashes().flat()),
      rs = here(),
      cur = find(sel);
    const plot = (r, c) => (r.out || r.shape ? `<path d="M${cornersOf(r).map(([x, z]) => `${X(x).toFixed(1)} ${Y(z).toFixed(1)}`).join("L")}Z" class="${c}"/>` : box(r.r, c));
    for (const r of [...rs].sort((a, b) => (b.out || 0) - (a.out || 0) || (a.out ? (a.of ? 1 : 0) - (b.of ? 1 : 0) : 0) || (a === cur) - (b === cur))) {
      h += plot(
        r,
        `rm${r.out && yardUp(r) ? (yardUp(r) > 0 ? " high" : " low") : ""}${r.out ? " out" : ""}${bad.has(r) ? " bad" : ""}${cur && base(cur) === base(r) && sel.t === "room" ? (r === cur ? " sel" : " kin") : ""}`,
      );
      const colour=r.out&&gardenPaint(r,base(r));
      if(colour&&!bad.has(r))h+=`<path d="M${cornersOf(r).map(([x,z])=>`${X(x).toFixed(1)} ${Y(z).toFixed(1)}`).join("L")}Z" fill="${colour}" opacity=".25" pointer-events="none" data-ground-preview="${esc(r.id)}"/>`;
    }
    const things1 = mode === "things",
      dress = mode === "furniture",
      pictured = things1 && isCamera(cur) ? groundPicture(cur) : ""; // under everything but the floors, so the plan can be read over it
    h += pictured;
    svg.classList.toggle("lining", !!pictured);
    for (const o of standing().sort((a, b) => layer(a) - layer(b))) {
      let d = "", painted = "";
      for (const q of blocksOf(o).sort((a, b) => a[4] - b[4])) {
        if (q.bit && Math.max(q[3] - q[0], q[5] - q[2]) < 0.12) continue; // a handle is a speck from up here
        if (q.round === 1) {
          const [x, z] = q.about ? swing([(q[0] + q[3]) / 2, (q[2] + q[5]) / 2], q.about) : [(q[0] + q[3]) / 2, (q[2] + q[5]) / 2],
            r = ((q[3] - q[0]) / 2) * s;
          const shape=`<path d="M${(X(x) - r).toFixed(1)} ${Y(z).toFixed(1)}a${r.toFixed(1)} ${r.toFixed(1)} 0 1 0 ${(2 * r).toFixed(1)} 0a${r.toFixed(1)} ${r.toFixed(1)} 0 1 0 ${(-2 * r).toFixed(1)} 0Z"/>`;
          d += shape;
          if(itemBlockPaint(o,q))painted+=shape;
          continue;
        }
        const c = [
          [q[0], q[2]],
          [q[3], q[2]],
          [q[3], q[5]],
          [q[0], q[5]],
        ].map((p) => (q.about ? swing(p, q.about) : p));
        const shape=`<path d="M${c.map(([x, z]) => `${X(x).toFixed(1)} ${Y(z).toFixed(1)}`).join("L")}Z"/>`;
        d += shape;
        if(itemBlockPaint(o,q))painted+=shape;
      }
      h += `<g class="fu${dress ? " live" : ""}${cur?.id === o.id ? " sel" : ""}">${d}</g>`;
      if(painted)h+=`<g fill="${itemPaint(o)}" opacity=".35" pointer-events="none" data-item-preview="${esc(o.id)}">${painted}</g>`;
    }
    // One fresh terrain survey per draw is enough for every garden flight.
    // Keep it local to this draw so a drag or height edit never reuses
    // geometry from the preceding frame.
    let gardenFlights;
    for (const o of P.items)
      if (o.f === f && !isFurniture(o)) {
        const [a, b, c, d] = o.r,
          k = `it${things1 ? " live" : ""}${cur === o ? " sel" : ""}`;
        h +=
          o.kind === "pool"
            ? (o.pool_shape === "oval" ? `<ellipse cx="${X((a+c)/2)}" cy="${Y((b+d)/2)}" rx="${(c-a)*s/2}" ry="${(d-b)*s/2}" class="${k}"/><ellipse cx="${X((a+c)/2)}" cy="${Y((b+d)/2)}" rx="${(c-a)*s*.44}" ry="${(d-b)*s*.44}" fill="#1689c6" pointer-events="none" data-pool-water/>` : box(o.r,k)+box([a+(c-a)*.06,b+(d-b)*.06,c-(c-a)*.06,d-(d-b)*.06],"",'fill="#1689c6" pointer-events="none" data-pool-water'))
            : o.kind === "round" || o.kind === "pond"
            ? `<circle cx="${X((a + c) / 2)}" cy="${Y((b + d) / 2)}" r="${(Math.min(c - a, d - b) / 2) * s}" class="${k}"/>`
            : box(o.r, k);
        if(itemPaint(o))h+=box(o.r,"",`fill="${itemPaint(o)}" opacity=".35" pointer-events="none" data-item-preview="${esc(o.id)}"`);
        if (o.kind === "steps") {
          const flight = (gardenFlights ??= ground().flights).find(q=>q.id===o.id) || waysOf(o)[0],
            at = ([x, z]) => `${X(x)} ${Y(z)}`,
            line = (points) => `M${points.map(at).join("L")}`;
          let p = o.bend ? `${line(outlineOf(flight))}Z` : "";
          for (let i = 1; i < 4; i++) p += line([flight.spot(i / 4, 0), flight.spot(i / 4, 1)]);
          h += `<path d="${p}" class="tread"/>`;
          if (o.rail && flight.step) h += `<path d="${railsOf(flight).map((way) => line(way.map(([x, , z]) => [x, z]))).join("")}" class="rail"/>`;
        }
        if (things1 && o.kind !== "steps") {
          const [w, n] = words(o.name, (c - a) * s, 12);
          w.forEach((t, i) => {
            g += `<text x="${X((a + c) / 2)}" y="${Y((b + d) / 2) + (i - (w.length - 1) / 2) * 13 + 4}" font-size="${n}" class="nm" data-no-i18n>${esc(t)}</text>`;
          });
        }
      }
    for (const o of P.stairs)
      if (o.f === f) {
        const [a, b, c, d] = o.r,
          v = "NS".includes(o.up);
        h += box(o.r, `it st${things1 ? " live" : ""}${cur === o ? " sel" : ""}`);
        const finish=stairFinish(o);
        if(finish)h+=box(o.r,"",`fill="${finish.colour}" opacity=".65" pointer-events="none" data-stair-preview="${esc(o.id)}"`);
        let p = "";
        for (let i = 1; i < 9; i++) p += v ? `M${X(a)} ${Y(b + ((d - b) * i) / 9)}H${X(c)}` : `M${X(a + ((c - a) * i) / 9)} ${Y(b)}V${Y(d)}`;
        const x = X((a + c) / 2),
          y = Y((b + d) / 2),
          L = (v ? d - b : c - a) * s * 0.32,
          A = { N: 0, E: 90, S: 180, W: 270 }[o.up];
        h += `<path d="${p}" class="tread"/>`;
        if (things1) h += `<path d="M0 ${L}V${-L}M-6 ${-L + 7}L0 ${-L}L6 ${-L + 7}" class="arrow" transform="translate(${x} ${y}) rotate(${A})"/>`;
      }
    let w = "";
    const angle=angledFloor()?diagonalPairs(planOf(P),f):null;
    if(angle?.ok&&angle.geometry)for(const q of angle.geometry.walls)w+=`M${X(q.from[0])} ${Y(q.from[1])}L${X(q.to[0])} ${Y(q.to[1])}`;
    else for (const q of wallsOf(P, f)) w += q.o === "x" ? `M${X(q.a)} ${Y(q.c)}H${X(q.b)}` : `M${X(q.c)} ${Y(q.a)}V${Y(q.b)}`;
    h += `<path d="${w}" class="wall"/>`;
    for(const q of wallsOf(P,f)){const side=exteriorSide(q),colour=q.rooms[0]?.exterior?.[side];if(side&&validPaint(colour))
      h+=`<path d="${q.o==="x"?`M${X(q.a)} ${Y(q.c)}H${X(q.b)}`:`M${X(q.c)} ${Y(q.a)}V${Y(q.b)}`}" stroke="${colour}" stroke-width="3" fill="none" pointer-events="none" data-exterior-preview="${esc(q.rooms[0].id)}-${side}"/>`;}

    for (const o of P.openings) {
      const r = host(o.room);
      if (r.f !== f) continue;
      const { x, k, m } = wallOf(r, o.side, o.at),
        a = m - o.w / 2,
        b = m + o.w / 2,
        pt = (u, e = 0) => (x ? `${X(u).toFixed(1)} ${(Y(k) + e).toFixed(1)}` : `${(X(k) + e).toFixed(1)} ${Y(u).toFixed(1)}`),
        c = cur === o ? " sel" : "";
      h += `<path d="M${pt(a)}L${pt(b)}" class="gap"/>`;
      if (o.door && mode === "doors") {
        const dir = "NW".includes(o.side) ? 1 : -1,
          len = o.w * s * dir;
        if (isGate(o, r)) {
          // bars across the gap, so it can be told from a door
          let bars = `M${pt(a, -5)}L${pt(a, 5)}M${pt(b, -5)}L${pt(b, 5)}`;
          for (let i = 1; i < 5; i++) bars += `M${pt(a + ((b - a) * i) / 5, -3)}L${pt(a + ((b - a) * i) / 5, 3)}`;
          h += `<path d="${bars}M${pt(a)}L${pt(b)}" class="leaf${c}"/>`;
        } else if (o.style === "french") h += `<path d="M${pt(a)}L${pt(a, len / 2)}M${pt(b)}L${pt(b, len / 2)}" class="leaf${c}"/><path d="M${pt(a, len / 2)}Q${pt(m, len / 2)} ${pt(m)}Q${pt(m, len / 2)} ${pt(b, len / 2)}" class="swing${c}"/>`;
        else if (o.style === "sliding") h += `<path d="M${pt(a, -3)}L${pt(m + o.w * 0.05, -3)}M${pt(m - o.w * 0.05, 3)}L${pt(b, 3)}" class="leaf${c}"/>`;
        else if (o.style === "garage") h += `<path d="M${pt(a, -4)}L${pt(b, -4)}L${pt(b, 4)}L${pt(a, 4)}ZM${pt(a)}L${pt(b)}" class="leaf${c}"/>`;
        else h += `<path d="M${pt(a)}L${pt(a, len)}" class="leaf${c}"/><path d="M${pt(a, len)}Q${pt(b, len)} ${pt(b)}" class="swing${c}"/>`;
      } else if (!o.door)
        h += `<path d="M${pt(a, -3)}L${pt(b, -3)}M${pt(a, 3)}L${pt(b, 3)}M${pt(a, -3)}L${pt(a, 3)}M${pt(b, -3)}L${pt(b, 3)}" class="pane${c}"/>`;
      if (o.blind && wants("blinds")) {
        // what hangs there: a line of its own beside the window, on the side it hangs
        const e = 8 * ("NW".includes(o.side) ? 1 : -1) * (o.blind === "shutters" ? -1 : 1);
        h += `<path d="M${pt(a, e)}L${pt(b, e)}" class="blind${c}"/>`;
      }
      if (mode === "doors" && !angledFloor()) {
        const p = pt(m).split(" ");
        g += `<circle cx="${p[0]}" cy="${p[1]}" r="${cur === o ? 13 : 8}" class="grip${cur === o ? "" : " soft"}"/>`;
      }
    }
    if (!things1 && !dress)
      for (const r of rs) {
        if (r.of && size(r.r) * s * s < 2600) continue;
        const [a, b, c, d] = inSight(r),
          centre=r.angle_pair?middleOfOutline(cornersOf(r)):[(a+c)/2,(b+d)/2],
          dims = !r.angle_pair && mode === "rooms" && (d - b) * s > 58 && (c - a) * s > 62,
          [t, n] = words(r.out && r.of ? (yardUp(r) ? signed(yardUp(r)) : label(r)) : label(r), (c - a) * s, 15),
          x = X(centre[0]),
          y0 = Y(centre[1]) - ((t.length - 1) * (n + 1) + (dims ? 15 : 0)) / 2 + n * 0.35;
        t.forEach((q, i) => {
          g += `<text x="${x}" y="${y0 + i * (n + 1)}" font-size="${n}" class="nm${r.of ? " part" : ""}" data-no-i18n>${esc(q)}</text>`;
        });
        if (dims)
          g += `<text x="${x}" y="${y0 + t.length * (n + 1) + 1}" font-size="12.5" class="dim" data-no-i18n>${m2(r.r[2] - r.r[0])} × ${m2(r.r[3] - r.r[1])} m</text>`;
      }
    if (things1)
      for (const [t, list] of [
        ["lamp", P.lamps],
        ["thing", P.things],
        ["camera", P.cameras],
      ])
        for (const [d, o, k] of list.flatMap((o) => (t === "lamp" ? dotsOf(o) : [o]).map((d, k) => [d, o, k]))) {
          if (byId(d.room).f !== f) continue;
          const p = spot(d),
            c = cur !== o ? "" : k === (sel.k || 0) ? " sel" : " kin";
          if (k && byId(o.room).f === f) {
            const q = spot(o);
            h += `<path d="M${X(q[0]).toFixed(1)} ${Y(q[1]).toFixed(1)}L${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)}" class="tie${c && " sel"}"/>`;
          }
          g += `<g transform="translate(${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)})" class="dot ${t}${c}"><circle r="${c ? 17 : 13}"/><g transform="translate(-9 -9) scale(.75)">${picture(t === "lamp" ? "bulb" : t === "camera" ? "camera" : pictureOf(o)).replace(/^<svg[^>]*>|<\/svg>$/g, "")}</g></g>`;
        }
    if (things1)
      for (const d of P.cameras) {
        if (byId(d.room).f !== f) continue;
        for (const { x, z, edge } of lensesOf(d).map((lens) => sightOf(P, lens)))
          h += `<path d="M${[[x, z], ...edge].map((q) => `${X(q[0]).toFixed(1)} ${Y(q[1]).toFixed(1)}`).join("L")}Z" class="sight${cur !== d ? "" : pictured ? " sel bare" : " sel"}"/>`;
      }
    if (!angledFloor() && cur && (sel.t === "camera" || sel.t === "room" || sel.t === "item" || sel.t === "stairs"))
      for (const [x, y, soft] of [...(editingCorners(cur) ? middles(cur) : grips(cur)), ...(sel.t === "room" && cur.out ? cornersOf(cur).map(([x, z]) => [X(x), Y(z)]) : [])]) g += `<circle cx="${x}" cy="${y}" r="${soft ? 7 : 10}" class="grip${soft ? " soft" : ""}"/>`;
    if (cur?.out && chosenCorner?.id === cur.id && mode === "rooms") {
      const p = cornersOf(cur)[chosenCorner.index];
      if (p) g += `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="4" class="grip soft"/>`;
    }
    for (const [x, z] of angleWall()?.spots ?? []) g += `<circle cx="${X(x)}" cy="${Y(z)}" r="10" class="grip" data-wall-end=""/>`;
    for (const [ax, v] of guide) g += ax ? `<path d="M0 ${Y(v)}H${W}" class="guide"/>` : `<path d="M${X(v)} 0V${V}" class="guide"/>`;
    if (cur && sel.t === "camera" && marks(cur)) for (const [i, row] of marks(cur).rows.entries()) g += `<g transform="translate(${X(row.p[0]).toFixed(1)} ${Y(row.p[1]).toFixed(1)})" class="stood"><circle r="11"/><text y="4.5" data-no-i18n>${i + 1}</text></g>`;
    if (Number.isFinite(P.north) && mode === "rooms" && wants("sun")) g += compass(W - 46, V - 58);
    q$("[data-e=fit]").hidden = fit;
    const step=stepPicking?.measured||stepPicking?.choices[stepPicking.index];
    const edge=stepPicking?.transitions?.[stepPicking.transition];
    if(edge&&mode===(stepPicking.editing?"things":"rooms")&&cur?.id===stepPicking.id)g+=`<path d="M${X(edge.from[0])} ${Y(edge.from[1])}L${X(edge.to[0])} ${Y(edge.to[1])}" class="guide" data-step-transition-preview="" style="pointer-events:none"/>`;
    if(step&&mode===(stepPicking.editing?"things":"rooms")&&cur?.id===stepPicking.id) g+=box(step.r,"it sel",'data-step-preview="" style="stroke-dasharray:5 3;pointer-events:none"');
    if(gardenGatePreview&&mode==="doors"&&cur?.id===gardenGatePreview.id) g+=box(gardenGatePreview.r,"it sel",'data-garden-gate-preview="" style="stroke-dasharray:5 3;pointer-events:none"');
    if(gardenCornerPreview&&mode==="rooms"&&cur?.id===gardenCornerPreview.id) g+='<g data-garden-corner-preview="" style="stroke-dasharray:5 3;pointer-events:none">'+plot(gardenCornerPreview,"it sel")+'</g>';
    if(roomPartPreview&&mode==="rooms"&&cur?.id===roomPartPreview.id) g+=box(roomPartPreview.r,"it sel",'data-roompart-preview="" style="stroke-dasharray:5 3;pointer-events:none"');
    if(piecePreview&&["furniture","things"].includes(mode)&&cur?.id===piecePreview.id) {
      const [x,z]=middle(piecePreview.r),rotation=piecePreview.turn%2?` transform="rotate(45 ${X(x)} ${Y(z)})"`:"";
      g+=box(piecePreview.r,"it sel",'data-piece-preview="" style="stroke-dasharray:5 3;pointer-events:none"'+rotation);
    }
    if(insetPreview&&mode==="rooms"&&cur?.id===insetPreview.id) g+=box(insetPreview.r,"it sel",'data-inset-preview="" style="stroke-dasharray:5 3;pointer-events:none"');
    const fence=fencePicking?.measured||fencePicking?.choices[fencePicking.index];
    if(fence&&mode==="rooms"&&cur?.id===fencePicking.id) {
      const [x,z]=middle(fence.r),rotation=fence.turn%2?` transform="rotate(45 ${X(x)} ${Y(z)})"`:"";
      g+=box(fence.r,"it sel",'data-fence-preview="" '+(fencePicking.measured?'data-measured-fence-preview="" ':'')+'style="stroke-dasharray:5 3;pointer-events:none"'+rotation);
    }
    svg.innerHTML = `${h}${g}<text x="${W / 2}" y="17" class="way">Front of the house</text><text x="${W / 2}" y="${V - 8}" class="way">Back of the house</text>`;
    const ruler = aid?.over(X, Y);
    if (ruler) svg.insertAdjacentHTML("beforeend", ruler);
    aid?.drawn();
  }

  /* The camera's own picture, laid on the plan where the 3D house will lay it on the ground, to line it up by eye. */
  const views = new Map(),
    sheet = document.createElement("canvas");
  function look(id) {
    if (views.has(id)) return views.get(id);
    const view = { ready: false };
    views.set(id, view);
    const open = (url, next) => {
      const image = new Image();
      image.onload = () => {
        const w = Math.min(640, image.naturalWidth),
          h = Math.round((w * image.naturalHeight) / image.naturalWidth),
          flat = Object.assign(document.createElement("canvas"), { width: w, height: h }).getContext("2d", { willReadFrequently: true });
        flat.drawImage(image, 0, 0, w, h);
        try {
          Object.assign(view, { data: flat.getImageData(0, 0, w, h).data, w, h, ready: true });
        } catch {
          return; // from another address, which a page may show but not read
        }
        if (sel?.id !== id) return;
        if (!drag) closeUp(find(sel));
        panel();
        draw();
      };
      image.onerror = () => next?.();
      image.src = hass.hassUrl ? hass.hassUrl(url) : url;
    };
    // the picture's own address runs out after a few minutes; Home Assistant then signs a new one
    const signed = () => hass.callWS({ type: "auth/sign_path", path: `/api/camera_proxy/${id}` }).then((r) => r?.path && open(r.path), () => {}),
      url = hass.states[id]?.attributes?.entity_picture;
    if (url?.startsWith("/api/")) open(url, signed);
    return view;
  }
  const groundPicture = (o) => lensesOf(o).map(groundOfLens).join("");
  function groundOfLens(o) {
    const view = wants("ground") && look(o.id);
    if (!view?.ready) return "";
    const [pl, pt, pr, pb] = o.part || [0, 0, 1, 1], // this lens's piece of the picture
      { x, z, edge } = sightOf(P, o),
      all = [[x, z], ...edge],
      [a, b] = [0, 1].map((i) => Math.min(...all.map((q) => q[i]))),
      [c, d] = [0, 1].map((i) => Math.max(...all.map((q) => q[i]))),
      k = 260 / Math.max(c - a, d - b),
      w = Math.max(1, Math.round((c - a) * k)),
      n = Math.max(1, Math.round((d - b) * k)),
      at = seenAt(o, (view.h * (pb - pt)) / (view.w * (pr - pl))),
      pen = sheet.getContext("2d");
    Object.assign(sheet, { width: w, height: n });
    const img = pen.createImageData(w, n);
    for (let j = 0, i = 0; j < n; j++)
      for (let m = 0; m < w; m++, i += 4) {
        const q = at(a + (m + 0.5) / k - x, b + (j + 0.5) / k - z);
        if (!q) continue;
        const from = (Math.min(view.h - 1, ((pt + q[1] * (pb - pt)) * view.h) | 0) * view.w + Math.min(view.w - 1, ((pl + q[0] * (pr - pl)) * view.w) | 0)) * 4;
        img.data[i] = view.data[from];
        img.data[i + 1] = view.data[from + 1];
        img.data[i + 2] = view.data[from + 2];
        img.data[i + 3] = 235;
      }
    pen.putImageData(img, 0, 0);
    pen.globalCompositeOperation = "destination-in"; // no further than the walls that stop it
    pen.beginPath();
    for (const q of all) pen.lineTo((q[0] - a) * k, (q[1] - b) * k);
    pen.fill();
    return `<image href="${sheet.toDataURL()}" x="${X(a).toFixed(1)}" y="${Y(b).toFixed(1)}" width="${((c - a) * s).toFixed(1)}" height="${((d - b) * s).toFixed(1)}" preserveAspectRatio="none" class="ground"/>`;
  }

  /* which way north is on this plan, and where the sun is now: if that isn't where it is outside, the house faces another way */
  const sunHere = () => {
    const { latitude, longitude } = hass.config || {};
    return Number.isFinite(latitude) && Number.isFinite(longitude) ? sunAt(Date.now(), latitude, longitude) : null;
  };
  const compass = (x, y) => {
    const sun = sunHere(),
      a = sun && ((sun.round - P.north) * Math.PI) / 180;
    return `<g class="compass" transform="translate(${x} ${y})"><circle r="26"/><g transform="rotate(${-P.north})"><path d="M0 -20L6 4L0 0L-6 4Z"/></g>${sun?.up > 0 ? `<circle class="sun" cx="${(Math.sin(a) * 26).toFixed(1)}" cy="${(-Math.cos(a) * 26).toFixed(1)}" r="6"/>` : ""}</g>`;
  };

  /* ---------- What a piece works with ---------- */
  const runs = Object.values(hass.states).find((q) => Array.isArray(q.attributes?.appliances))?.attributes.appliances || [];
  function entityField(key, label, options, selected = "", automatic = false) {
    const rows = options.map(({id, name}) => ({id, name:hass.states?.[id]?.attributes?.friendly_name || name}));
    if (selected && selected !== "none" && !rows.some((row) => row.id === selected)) rows.unshift({id:selected, name:selected});
    const names = new Map();
    for (const row of rows) names.set(row.name, (names.get(row.name) || 0) + 1);
    const id = `entity-field-${key}`;
    return `<div class="entity-field"><label id="${id}-label" for="${id}">${label}</label><div class="entity-control">
      <select id="${id}" data-s="${key}">
        <option value="">${automatic ? "Find it by itself" : "None"}</option>${automatic ? `<option value="none" ${selected === "none" ? "selected" : ""}>None</option>` : ""}
        ${rows.map((row) => `<option value="${esc(row.id)}" ${row.id === selected ? "selected" : ""} data-entity-name="${esc(row.name)}" data-no-i18n>${esc(names.get(row.name) > 1 ? `${row.name} (${row.id})` : row.name)}</option>`).join("")}
      </select>
      <button type="button" class="ic" data-entity-search="${key}" title="Search entities" aria-haspopup="dialog" aria-labelledby="${id}-search ${id}-label">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m14.5 14.5 5 5"/></svg>
        <span id="${id}-search" class="entity-search-label">Search entities</span>
      </button>
    </div></div>`;
  }
  function worksWith(o) {
    if (!canWork(o) || !wants("working")) return "";
    const likely = candidates(hass, stock, P, o, runs),
      rest = choices(hass, o).filter((row) => !likely.some((q) => q.id === row.id)),
      found = !o.device && !o.undevice && linksOf(hass, stock, P, runs).find((q) => q.piece === o.id),
      known = [...likely, ...rest];
    const readOnly = WORKS[o.kind]?.displayOnly;
    const turn = !readOnly && (o.kind === "tv" || o.kind === "desk" || o.start) ? starters(hass, o) : null;
    const meters = Object.entries(hass.states || {}).filter(([id, state]) => id.startsWith("sensor.") && ["W","kW","MW","mW"].includes(state.attributes?.unit_of_measurement)).map(([id,state])=>({id,name:state.attributes?.friendly_name||id}));
    const monitoring = (!readOnly || ["fridge","printer","router"].includes(o.kind)) ? `<div class="nums">${entityField("power_sensor", "Power monitoring sensor", meters, o.power_sensor)}${o.power_sensor ? `<label>Active above (W)<input type="number" min="0" max="1000000" step="any" data-s="active_watts" value="${esc(o.active_watts ?? 5)}"></label>` : ""}</div>` : "";
    return `<div class="nums">${entityField("device", "Works with", known, o.undevice ? "none" : o.device, true)}${turn ? entityField("start", "Turn it on with", turn, o.start) : ""}</div>${monitoring}${found ? `<p><span>Found by itself:</span> ${own(found.name)}</p>` : ""}<p>${readOnly ? "A tap opens device details." : turn ? "The house shows when it’s on, and a tap turns it on or off. If Home Assistant can’t turn it on, choose what does, such as a plug or a script." : "The house shows when it’s on. A tap turns it on or off, if Home Assistant can."}</p>`;
  }

  /* ---------- The part under the plan ---------- */
  const num = (k, name, v) =>
    `<div class="num"><span>${name}</span><button data-n="${k}:-1" aria-label="Less">−</button><input data-v="${k}" inputmode="${k === "up" ? "text" : "decimal"}" value="${m2(v)}" aria-label="${name}"><button data-n="${k}:1" aria-label="More">+</button></div>`;
  const named = (v, l) => `<input class="nm" data-name value="${esc(v)}" maxlength="28" aria-label="${l}" enterkeyhint="done">`,
    bin = (t) => `<button data-e="bin">${t}</button>`;
  const facing = () => {
    const known = Number.isFinite(P.north),
      near = known ? Math.round(P.north / 45) % 8 : -1;
    return `<div class="nums"><label>The front of the house faces<select data-s="north"><option value="">Not set</option>${WAYS.map((n, i) => `<option value="${i * 45}" ${i === near ? "selected" : ""}>${n}</option>`).join("")}</select></label>${known ? num("north", "By the compass (°)", P.north) : ""}</div><p>${known ? "The arrow points north and the dot is the sun now. Change the number until the dot is where the sun really is." : "Stand at the front door looking out: it faces that way. Once set, sunlight falls through the windows where it really would."}</p>`;
  };
  /* a room's floor and walls: a pattern and a colour, or a photo of the real thing */
  let looksOpen = false, interiorOpen = false, interiorChoice = "N";
  const accentLabel = kind => ["twotone","checkerborder","woodborder"].includes(kind) ? "Lower colour" : "Accent colour";
  const mainColourLabel = kind => ["twotone","checkerborder","woodborder"].includes(kind) ? "Upper colour" : "Colour";
  const finishAct = fn => {const top=q$("#e-panel").scrollTop;act(fn);q$("#e-panel").scrollTop=top;};
  const insideSides = r => [...new Set(wallsOf(P,r.f).filter(w=>w.rooms.some(q=>q.id===r.id)).map(w=>roomWallSide(w,r)))];
  function interiorFinishes(r) {
    const sides=insideSides(r);
    if(!sides.length)return "";
    if(!sides.includes(interiorChoice))interiorChoice=sides[0];
    const side=interiorChoice,look=r.wall_sides?.[side],kind=look?.is,accent=WALL_ACCENTS[kind];
    return `<details class="interior" ${interiorOpen?"open":""}><summary>Interior wall finishes</summary><label>Wall<select data-interior-side>${sides.map(s=>`<option value="${s}" ${s===side?"selected":""}>${SIDES[s]}</option>`).join("")}</select></label><div class="nums"><label>Room wall finish<select data-wall-finish="${side}"><option value="">Same as the room</option>${LOOKS.walls.filter(([k])=>k!=="photo").map(([k,n])=>`<option value="${k}" ${kind===k?"selected":""}>${n}</option>`).join("")}</select></label>${look?`<label>${mainColourLabel(kind)}<input type="color" data-side-paint="${side}" value="${validPaint(look.colour)?look.colour:COLOURS.walls[kind]}"></label>`:""}${accent?`<label>${accentLabel(kind)}<input type="color" data-side-accent="${side}" value="${validPaint(look.accent)?look.accent:accent}"></label>`:""}</div></details>`;
  }

  function covers(r) {
    if (r.out) {
      const main=base(r), now=r.floor, look=now||main.floor,
        kind=look?.is||"grass", colour=gardenPaint(r,main)||look?.colour||COLOURS.ground[kind]||COLOURS.ground.grass;
      return `<div class="nums"><label>Ground<select data-cover="floor"><option value="">${r.of ? "Same as the rest" : "Grass"}</option>${LOOKS.ground
        .filter(([k]) => r.of || k !== "grass")
        .map(([k, n]) => `<option value="${k}" ${now?.is === k ? "selected" : ""}>${n}</option>`)
        .join("")}</select></label>${kind === "photo" ? (now?.photo ? num("floor", "How wide the photo is (m)", now.size || 1) : "") : `<label>Colour<input type="color" data-ground-tint value="${colour}"></label>`}</div>${kind!=="photo"&&(r.ground_colour||now?.colour)?'<div class="row"><button data-reset-ground>As it was</button></div>':""}${now?.is === "photo" ? '<div class="row"><button data-photo="floor">Choose a photo</button></div>' : ""}`;

    }
    if (r.of) return "";
    return `<details class="looks" ${looksOpen ? "open" : ""}><summary>Floor and walls</summary>${[
      ["floor", "Floor"],
      ["walls", "Room wall finish"],
    ]
      .map(([part, name]) => {
        const now = r[part];
        return `<div class="nums"><label>${name}<select data-cover="${part}"><option value="">As it was</option>${LOOKS[part].map(([k, n]) => `<option value="${k}" ${now?.is === k ? "selected" : ""}>${n}</option>`).join("")}</select></label>${!now ? "" : now.is === "photo" ? (now.photo ? num(part, "How wide the photo is (m)", now.size || 1) : "") : `<label>${part==="walls"?mainColourLabel(now.is):"Colour"}<input type="color" data-paint="${part}" value="${now.colour || COLOURS[part][now.is]}"></label>${part==="walls"&&WALL_ACCENTS[now.is]?`<label>${accentLabel(now.is)}<input type="color" data-wall-accent value="${validPaint(now.accent)?now.accent:WALL_ACCENTS[now.is]}"></label>`:""}`}</div>${now?.is === "photo" ? `<div class="row"><button data-photo="${part}">Choose a photo</button></div>` : ""}`;
      })
      .join("")}<p>For a photo, stand square to the wall or look straight down at the floor. It is kept in your own Home Assistant and repeats across the surface.</p></details>`;
  }
  /* the outside of the shut house: what its walls are made of, and the colours of the walls, the roof and the doors */
  const SIDES = {N:"Front",S:"Back",W:"Left",E:"Right"};
  const outsideSides = (r) => [...new Set(wallsOf(P,r.f).filter(w=>w.outer&&w.rooms[0]===r).map(exteriorSide))];
  const wallColours = (r) => {
    const sides = outsideSides(r), fallback = P.outside?.walls?.colour || COLOURS.outside.plain;
    if (!sides.length) return "";
    return `<p>Exterior wall colours</p><div class="nums">${sides.map(side=>`<div><label>${SIDES[side]}<input type="color" data-exterior-wall="${side}" value="${r.exterior?.[side]||fallback}"></label>${r.exterior?.[side]?`<button data-reset-wall="${side}">As it was</button>`:""}</div>`).join("")}</div>`;
  };
  const itemColours = (item) => paintableItem(item.kind) ?
    `<div class="nums"><label>Colour<input type="color" data-item-tint value="${itemPaint(item)||itemDefaultPaint(item)}"></label></div>${itemPaint(item)?'<div class="row"><button data-reset-item>As it was</button></div>':""}`:"";
  let paintOpen = false;
  function outsides() {
    const now = P.outside || {},
      tick = (part, name) =>
        `<label class="tick"><input type="checkbox" data-coat="${part}" ${now[part] ? "checked" : ""}><span>${name}</span></label>${now[part] ? `<label>Colour<input type="color" data-brush="${part}" value="${now[part].colour}"></label>` : ""}`;
    return `<details class="paint" ${paintOpen ? "open" : ""}><summary>Outside of the house</summary><p>What the house looks like while it is shut.</p><div class="nums"><label>Walls<select data-coat="walls"><option value="">As it was</option>${LOOKS.outside.map(([k, n]) => `<option value="${k}" ${now.walls?.is === k ? "selected" : ""}>${n}</option>`).join("")}</select></label>${now.walls ? `<label>Colour<input type="color" data-brush="walls" value="${now.walls.colour}"></label>` : ""}</div>${tick("roof", "Colour the roof")}<p>Roof colours</p><div class="nums">${["N","S"].map(side=>`<div><label>${SIDES[side]}<input type="color" data-roof-tint="${side}" value="${now.roof_sides?.[side]||now.roof?.colour||COLOURS.outside.roof}"></label>${now.roof_sides?.[side]?`<button data-reset-roof="${side}">As it was</button>`:""}</div>`).join("")}</div>${tick("doors", "Colour the outside doors")}<div class="nums"><label>Solar panels on the roof<select data-solar>${LOOKS.solar.map(([k, n]) => `<option value="${k}" ${(now.solar?.side || "") === k ? "selected" : ""}>${n}</option>`).join("")}</select></label>${now.solar?.side?`<label>Roof panel tilt above roof (°)<input type="number" min="0" max="30" step="1" data-roof-panel-tilt value="${now.solar.tilt??0}"></label>`:""}</div></details>`;
  }
  /* a photo is made square and small here first, then kept in Home Assistant's own picture store */
  async function photo(r, part) {
    const file = await new Promise((ok) => {
      const input = Object.assign(document.createElement("input"), { type: "file", accept: "image/*", hidden: true });
      input.onchange = () => ok(input.files[0]);
      input.oncancel = () => ok(null);
      el.append(input);
      input.click();
      input.remove();
    });
    if (!file) return;
    state = "Saving the photo";
    tell();
    try {
      const image = await createImageBitmap(file),
        n = Math.min(image.width, image.height),
        flat = Object.assign(document.createElement("canvas"), { width: 768, height: 768 });
      flat.getContext("2d").drawImage(image, (image.width - n) / 2, (image.height - n) / 2, n, n, 0, 0, 768, 768);
      const body = new FormData();
      body.append("file", await new Promise((ok) => flat.toBlob(ok, "image/jpeg", 0.88)), "surface.jpg");
      const answer = await hass.fetchWithAuth("/api/image/upload", { method: "POST", body });
      if (!answer.ok) throw answer.status;
      const { id } = await answer.json();
      state = "";
      act(() => {
        const o = byId(r.id);
        if (o) o[part] = { is: "photo", photo: id, size: o[part]?.size || 1 };
      });
    } catch {
      state = "The photo couldn’t be saved.";
      tell();
    }
  }
  /* two things to say about anything that can be switched */
  function rules(id, leaving = true) {
    if (!id) return "";
    const guests = P.guests || P.lamps.map((l) => l.id);
    return [
      leaving && wants("checks") && ["steady", "Fine to leave on when everybody goes out", (P.steady || []).includes(id)],
      wants("guests") && ["guests", "Guests can use it while Guest mode is on", guests.includes(id)],
      id.startsWith("light.") && ["room_status_excluded", "Exclude from room status", (P.room_status_excluded || []).includes(id)],
    ]
      .filter(Boolean)
      .map(([k, n, now]) => `<label class="tick"><input type="checkbox" data-rule="${k}" data-of="${esc(id)}" ${now ? "checked" : ""}><span>${n}</span></label>`)
      .join("");
  }
  /* what a door or window can be. French, sliding and garage doors are in outside walls only. */
  const doorTypes = (o) => {
    const r = host(o.room),
      gate = isGate(o, r);
    return [["door", "Door", o.door && !gate && !o.style], ...(isLow(r) ? [] : [...(o.inner ? [] : DOORS.map(([k, n]) => [k, n, o.style === k])), ["window", "Window", !o.door]]), ["gate", "Gate", gate]];
  };
  /* covers in a room with a window that has nothing at it yet, and the window each would go to */
  const bareWindow = (c) => P.openings.find((o) => !o.door && !o.blind && byId(o.room) && c.area && base(byId(o.room)).area === c.area);
  const bare = () => blinds().filter((c) => !["garage", "gate", "door"].includes(c.kind) && !P.openings.some((o) => o.cover === c.id) && bareWindow(c));
  /* the blind, curtains or shutters at a window or a glass door, and what moves them, or what moves a garage door */
  function hangs(o) {
    const garage = isGarage(o);
    if (!wants("blinds") || isLow(host(o.room)) || o.inner || isGate(o, host(o.room))) return "";
    const kinds = garage ? "" : `<label>Blind or curtains<select data-s="blind"><option value="">None</option>${BLINDS.map(([k, n]) => `<option value="${k}" ${o.blind === k ? "selected" : ""}>${n}</option>`).join("")}</select></label>`,
      colour = o.blind ? `<label>Colour<input type="color" data-shade value="${o.shade || swatch(o.blind)}"></label>` : "",
      moves = o.blind || garage ? entityField("cover", "What moves it", blinds(), o.coverAuto ? "" : o.uncover ? "none" : o.cover, true) : "";
    return `<div class="nums">${kinds}${colour}${moves}</div>${o.coverAuto ? `<p><span>Found by itself:</span> ${own(blinds().find((c) => c.id === o.cover)?.name)}</p>` : ""}${(o.blind || garage) && !o.cover ? "<p>Nothing in Home Assistant moves it yet, so the house only draws it.</p>" : ""}${rules(o.cover, false)}`;
  }
  const deviceOf = (o) => o.device || (!o.undevice && canWork(o) && wants("working") ? linksOf(hass, stock, P, runs).find((q) => q.piece === o.id)?.id : "");
  /* ---------- A camera's second lens, and lining it up by standing in its view ---------- */
  const twoLenses = (o) =>
    `<div class="nums"><label>Lenses in its picture<select data-s="lenses"><option value="">One lens</option><option value="above" ${o.lenses === "above" ? "selected" : ""}>Two, one above the other</option><option value="beside" ${o.lenses === "beside" ? "selected" : ""}>Two, side by side</option></select></label></div>${o.lenses ? `<p>The numbers above are for the upper or left picture. These are for the other one.</p><div class="nums">${num("aim2", "Which way it looks (°)", o.aim2)}${num("wide2", "How wide it sees (°)", o.wide2)}${num("tilt2", "How far down it looks (°)", o.tilt2)}</div>` : ""}`;
  const watchers = followed({ seen: () => true, now: () => performance.now() / 1000, find: () => ({ p: null, f: 0 }) });
  let marking = null; // the spots stood on so far: {id, rows, unhear, timer}
  const marks = (o) => (marking?.id === o.id ? marking : null);
  function stopMarking() {
    if (!marking) return;
    marking.unhear();
    clearInterval(marking.timer);
    watchers.clear();
    marking = null;
  }
  function startMarking(o) {
    stopMarking();
    marking = { id: o.id, rows: [], said: "", unhear: listen({ hass: () => hass, take: watchers.take }), timer: setInterval(() => marking && on && tellMarks(), 500) };
  }
  /* each lens is lined up from the spots in its own part of the picture */
  const byLens = (o, rows) => lensesOf(o).map((lens, i) => ({ keys: i ? ["aim2", "tilt2", "wide2"] : ["aim", "tilt", "wide"], rows: rows.filter((row) => (inLens(o, row.at, row.ratio || 9 / 16).lens.part?.join() || "") === (lens.part?.join() || "")) }));
  function advice(o) {
    const { rows } = marking, G = ground(), from = spot(o),
      lifted = { ...o, lift: G.at(...from) },
      results = byLens(lifted, rows).map(q => calibrationFit(lifted, q.rows, from, G.at, q.keys));
    return {results, set:results.some(q=>q.set) ? Object.assign({},...results.map(q=>q.set)) : null};
  }
  const feetOf = (o) => watchers.feet(o.id);
  function markLine(o) {
    const { n, row } = feetOf(o);
    return n > 1 ? "The camera sees more than one person. Only you should be in view." : !row ? "The camera doesn’t see you yet. Walk into its view." : inLens(o, row.feet, row.ratio || 9 / 16).at[1] >= 0.985 ? "Your feet are out of its picture. Step further from the camera." : "The camera sees you. Stand still, then tap where you are on the plan.";
  }
  function tellMarks() {
    const o = sel?.id === marking.id ? find(sel) : null,
      p = q$("#e-marks");
    if (!o) return stopMarking();
    if (p && p.textContent !== markLine(o) && p.dataset.line !== markLine(o)) {
      p.dataset.line = markLine(o);
      p.innerHTML = `<span>${markLine(o)}</span>`;
    }
  }
  function markAt(o, p) {
    const {row} = feetOf(o), G = ground();
    const result = calibrationMark(o, marking.rows, row, p, (x,z) => {
      const owner = G.owner(x,z);
      return !!owner && !owner.house;
    });
    marking.notice = result.reason;
    if (!result.row) return;
    marking.rows.push(result.row);
    if (marking.rows.length > 12) marking.rows.shift();
  }
  function standOutside(o) {
    if (!wants("people")) return "";
    const m = marks(o);
    if (!m) return `<p>For the live figure to stand in the right place, stand on a few spots outside and tap each one here.</p><div class="row"><button data-e="stand">Line it up by standing outside</button></div>`;
    const sum = advice(o);
    const notes = {repeat:"Move to a different spot before marking again.", outside:"Mark a spot on the drawn garden."};
    const lens = (q,i) => `<div class="nums"><p>${sum.results.length > 1 ? `<span>Lenses in its picture</span> ${own(i+1)} · ` : ""}<span>Spots marked:</span> ${own(q.count)}</p></div>
      ${q.before === undefined ? "<p>Mark at least two spots, as far apart as you can. Four or more is better.</p>" : `<p><span>Now out by about:</span> ${own(m2(q.before) + " m")}</p>
      ${q.set || q.blocked ? `<p><span>With a better angle:</span> ${own(m2(q.after) + " m")}</p>` : "<p>Not verified</p>"}
      ${q.checkBefore === undefined ? "<p>Not verified</p><p>Five spots for a separate check.</p>" : `<p><span>Separate check spot:</span> ${own(m2(q.checkBefore) + " m → " + m2(q.checkAfter) + " m")}</p><p>The check spot was not used to fit the angles.</p>`}
      ${q.blocked ? "<p>The proposed angle made the check spot worse.</p>" : ""}`}`;
    return `<p id="e-marks" data-line="${esc(markLine(o))}"><span>${markLine(o)}</span></p>${notes[m.notice] ? `<p role="status">${notes[m.notice]}</p>` : ""}${sum.results.map(lens).join("")}<div class="row">${sum.set ? '<button data-e="better" class="go">Use the better angle</button>' : ""}${m.rows.length ? '<button data-e="unmark">Forget the last spot</button>' : ""}<button data-e="stood">Stop marking spots</button></div>`;
  }

  // Search/category choices are local to this editor visit, never saved in a layout.
  const catalogueState = {
    furniture:{category:"living",previous:"living",query:""},
    things:{category:"structures",previous:"structures",query:""},
  };
  const catalogueResults = () => {
    const state = catalogueState[mode];
    const rows = itemsFor(ADD, {mode, hasGarden:here().some(r=>r.out),
      category:state.category, query:state.query, translate:name=>t(hass,name)}).filter(row=>!angledFloor()||ANGLE_FURNITURE.has(row.kind));
    return rows.length ? `<p class="catalogue-count" role="status"><span>Items found</span>: <b data-no-i18n>${rows.length}</b></p>` + rows.map(({kind,name,w,d})=>`<button type="button" data-add="${esc(kind)}">${picture("plus")}<span>${esc(name)}<small data-no-i18n>${m2(w)} × ${m2(d)} m</small></span></button>`).join("")
      : '<p role="status">No matching items</p>';
  };
  const catalogue = () => {
    const state = catalogueState[mode];
    return `<div class="catalogue"><div class="catalogue-tools"><label>Category<select data-catalogue-category>
      ${[["all","All items"],...CATEGORIES].map(([id,name])=>`<option value="${id}" ${id===state.category?"selected":""}>${name}</option>`).join("")}</select></label>
      <label>Search<input type="search" data-catalogue-query maxlength="80" autocomplete="off" enterkeyhint="search" aria-controls="e-catalogue-results" value="${esc(state.query)}"></label>
      <button type="button" data-e="catalogue-clear" class="ghost" ${state.query?"":"disabled"}>Clear</button></div>
      <div id="e-catalogue-results" class="catalogue-results">${catalogueResults()}</div></div>`;
  };
  function refreshCatalogue() {
    const state=catalogueState[mode],results=q$("#e-catalogue-results");
    if (!state||!results) return;
    q$("[data-catalogue-category]").value=state.category;
    q$("[data-e=catalogue-clear]").disabled=!state.query;
    results.innerHTML=catalogueResults();
  }
  function clearCatalogue() {
    const state=catalogueState[mode],input=q$("[data-catalogue-query]");
    if (!state||!input) return;
    state.query="";state.category=state.previous;
    input.value="";refreshCatalogue();
  }

  /* Find what is already on the plan, even when it overlaps a larger object
     or sits beyond the default viewport. No search state is part of the plan. */
  const findNorm = value => String(value || "").normalize("NFKD").toLocaleLowerCase().replace(/\p{M}/gu,"").replace(/[^\p{L}\p{N}]+/gu," ").trim();
  function placedRows() {
    const rows=[], modeName=key=>MODES.find(([k])=>k===key)?.[1]||key;
    const add=(obj,type,tab,floor,name,room,kind,k=0)=>{
      if(!P.floors[floor]||!name)return;
      rows.push({id:obj.id,type,tab,floor,name,room,kind,k,category:modeName(tab)});
    };
    const roomForPiece=o=>P.rooms.filter(r=>r.f===o.f&&holds(r,...middle(o.r))).sort((a,b)=>(a.out||0)-(b.out||0)||size(a.r)-size(b.r))[0];
    for(const r of P.rooms)add(r,"room","rooms",r.f,label(r),null,r.of?"Room part":r.out?"Outside":"Room");
    for(const o of P.openings){
      const r=host(o.room);if(r)add(o,"door","doors",r.f,o.name,r.name,o.door?"Door":"Window");
    }
    const flights=flightsOf(P.stairs);
    for(const o of P.stairs){
      const r=roomForPiece(o),leg=flights.find(q=>q.whole===o)?.leg;
      add(o,"stairs","things",o.f,leg===1?"Up to the half landing":leg===2?"From the half landing up":"Stairs",r&&label(r),"Stairs");
    }
    const savedItems=new Set(P.items.map(o=>o.id));
    for(const o of [...P.items,...P.rooms.flatMap(usual).filter(o=>!savedItems.has(o.id))]){
      const r=roomForPiece(o),kind=FURNITURE[o.kind]?.[0]||ADD.find(([key])=>key===o.kind)?.[1]||o.kind;
      add(o,"item",isFurniture(o)?"furniture":"things",o.f,o.name||kind,r&&label(r),kind);
    }
    for(const lamp of P.lamps)for(const [k,d] of dotsOf(lamp).entries()){
      const r=byId(d.room);if(r)add(lamp,"lamp","things",r.f,lamp.name,label(r),"Light",k);
    }
    for(const [type,list,kind] of [["thing",P.things,"Device"],["camera",P.cameras,"Camera"]])for(const d of list){
      const r=byId(d.room);if(r)add(d,type,"things",r.f,d.name,label(r),kind);
    }
    // Stable disambiguation for several chairs (or identically named rooms) in
    // the same place. A selected result always uses its exact internal id.
    const counts=new Map();
    for(const row of rows){
      const key=JSON.stringify([row.floor,row.room,row.name,row.kind]);
      row.number=(counts.get(key)||0)+1;counts.set(key,row.number);row.group=key;
    }
    for(const row of rows)row.number=counts.get(row.group)>1?row.number:0;
    return rows.sort((a,b)=>a.floor-b.floor||String(a.room||a.name).localeCompare(String(b.room||b.name))||a.name.localeCompare(b.name)||a.number-b.number);
  }
  function refreshFinder(rebuild=false) {
    const box=q$("#e-find-results");
    if(!box)return;
    const words=findNorm(finderQuery).split(" ").filter(Boolean);
    if(rebuild)finderInventory=placedRows().map(row=>({...row,hay:findNorm([row.name,t(hass,row.name),row.room,P.floors[row.floor].name,row.kind,t(hass,row.kind),row.category,t(hass,row.category),row.number||""].join(" "))}));
    finderRows=finderInventory.filter(row=>words.every(w=>row.hay.includes(w)));
    q$("[data-e=find-clear]").disabled=!finderQuery;
    const moreRows = finderRows.length > finderLimit;
    box.innerHTML=finderRows.length?`<p role="status"><span>Items found</span>: <b data-no-i18n>${finderRows.length}</b></p>`+
      finderRows.slice(0,finderLimit).map((row,i)=>`<button type="button" data-find-row="${i}"><span>${row.type==="stairs"||row.type==="item"&&row.name===row.kind?esc(row.name):own(row.name)}${row.number?` <b data-no-i18n>${row.number}</b>`:""}</span><small>${own(P.floors[row.floor].name)}${row.room?" · "+own(row.room):""} · <span>${esc(row.kind)}</span></small></button>`).join("")+
      (moreRows?'<button type="button" data-e="find-more">More</button>':""):'<p role="status">No matching items</p>';
  }
  function toggleFinder(open) {
    finderOpen=open;
    if(open){finderQuery="";finderLimit=60;}
    panel();draw();
    (open?q$("[data-find-query]"):q$("[data-e=find-layout]"))?.focus({preventScroll:true});
  }
  function findTarget(index) {
    const row=finderRows[index];
    if(!finderOpen||!row)return;
    finderOpen=false;catalogueReturnMode=null;swap=false;
    f=row.floor;mode=row.tab;sel={t:row.type,id:row.id,...(row.k&&{k:row.k})};
    const o=find(sel);
    if(!o){sel=null;fit=true;panel();return draw();}
    // Focus the exact geometry or placement point, including a camera or light
    // dot outside the initial house framing. This is view-only, not an edit.
    const point=o.r?middle(o.r):row.type==="door"?wallOf(host(o.room),o.side,o.at).p:spot(inHand(o));
    const span=o.r?[o.r[2]-o.r[0],o.r[3]-o.r[1]]:[1,1];
    const svg=q$("svg.board");W=svg.clientWidth;V=svg.clientHeight;
    if(W>0&&V>0){
      s=Math.max(.5,Math.min(110,(W-44)/Math.max(1,span[0]+.6),(V-64)/Math.max(1,span[1]+.6)));
      ox=W/2-point[0]*s;oy=V/2-point[1]*s;fit=false;
    }else fit=true;
    panel();draw();q$("#e-panel").focus({preventScroll:true});
  }

  function panel() {
    if (!on) return;
    picker.close();
    // The native details toggle event is queued, not synchronous. Read the
    // current disclosure state before replacing its DOM: a quick next edit can
    // redraw the panel before the old element's toggle event is delivered.
    paintOpen = q$("details.paint")?.open ?? paintOpen;
    looksOpen = q$("details.looks")?.open ?? looksOpen;
    interiorOpen = q$("details.interior")?.open ?? interiorOpen;
    listed = q$("details.show")?.open ?? listed;
    litOpen = q$("details.lit")?.open ?? litOpen;
    insetPreview=null;roomPartPreview=null;gardenCornerPreview=null;gardenGatePreview=null;piecePreview=null;
    if (marking && sel?.id !== marking.id) stopMarking();
    q$("[data-e=find-layout]").setAttribute("aria-expanded",String(finderOpen));
    if(finderOpen){
      q$("#e-panel").innerHTML=`<div class="catalogue"><div class="catalogue-tools finder-tools"><label>Find in layout<input type="search" data-find-query maxlength="80" autocomplete="off" aria-controls="e-find-results" value="${esc(finderQuery)}"></label><button type="button" data-e="find-clear" class="ghost">Clear</button></div><div id="e-find-results" class="finder-results"></div><div class="row"><button type="button" data-e="find-cancel">Cancel</button></div></div>`;
      q$("#e-panel").scrollTop=0;refreshFinder(true);tell();return;
    }
    const o = find(sel);
    if (cornerRoom !== o?.id || mode !== "rooms") cornerRoom = null;
    if (chosenCorner?.id !== o?.id || mode !== "rooms") chosenCorner = null;
    if(stepPicking?.id!==o?.id||mode!==(stepPicking?.editing?"things":"rooms")) stepPicking=null;
    if(fencePicking?.id!==o?.id||mode!=="rooms") fencePicking=null;
    const [loose, unlit] = [
        [stock.cameras, P.cameras],
        [stock.lamps, P.lamps],
      ].map(([all, put]) => all.filter((c) => !P.hidden.includes(c.id) && !put.some((q) => q.id === c.id))),
      bad = clashes();
    let h = "";
    if(angledFloor()){
      h=`<p>${ANGLE_NOTE}</p>`;
      if(mode==="rooms"&&sel?.t==="room"&&o?.angle_pair)h+=named(o.name,"Name")+covers(o)+'<p>Drag either end of the wall to change its angle.</p><p>Removing it keeps the original room.</p><div class="row"><button data-e="angle-furnish">Furnish this room</button><button data-e="angle-remove">Remove angled partition</button></div>';
      else if(mode==="rooms"&&sel?.t==="room"&&o&&angleControls(o))h+=named(o.name,"Name")+'<p>Split an empty, unmapped room into two triangular rooms.</p><div class="row">'+angleControls(o)+'</div>';
      if(mode==="furniture")h+=angleFurniturePanel(sel?.t==="item"?o:null);
    }
    else if (swap && o) h = `<p>Tap the room to swap it with.</p><div class="row"><button data-e="noswap">Cancel</button></div>`;
    else if (!o)
      h = {
        rooms:
          () => `<p>Tap a room, then drag it or the dots on its edges. Outside walls don’t have to line up.</p><div class="row"><button data-e="room">Add a room</button>${P.floors.length < 4 ? '<button data-e="up">Add a floor</button>' : ""}${P.floors.length > 1 ? '<button data-e="down">Remove this floor</button>' : ""}<button data-e="reset">Back to the first layout</button></div><label>Name of this floor<input class="nm" data-floor value="${esc(P.floors[f].name)}" maxlength="60" enterkeyhint="done"></label>${outsides()}${wants("sun") ? facing() : ""}
        <details><summary>Copy or paste a layout</summary><p>This is the whole layout as text. Copy it to keep a spare, or paste another one here and use it.</p><textarea spellcheck="false" aria-label="Copy or paste a layout">${esc(JSON.stringify(planOf(P)))}</textarea><div class="row"><button data-e="copy">Copy</button><button data-e="paste">Use this layout</button></div></details>`,
        doors: () =>
          `<p>Drag a dot along the walls. It can move to another wall too, and a door or a gate can go on a shed or in the fence.</p><div class="row"><button data-e="door">Add a door</button><button data-e="window">Add a window</button><button data-e="gate">Add a gate</button>${P.items.some((q) => q.f === f && q.kind === "shed") ? '<button data-e="sheddoor">Add a shed door</button>' : ""}</div>${!wants("blinds") ? "" : `<p>Tap a window to add a blind, curtains or shutters to it, or to take them off.</p>${bare().length ? `<p>Put a blind in the house:</p><div class="row">${bare().map((c) => `<button data-fit="${esc(c.id)}">${picture(c.kind === "curtain" ? "curtains" : "blind")}${own(c.name)}</button>`).join("")}</div>` : ""}`}`,
        furniture: () =>
          `<p>Tap a piece, then drag it where it goes, or add another.</p>${catalogue()}`,
        things: () =>
          `<p>Drag a light, a plug, a camera, the stairs or anything in the garden.</p>${catalogue()}${unlit.length ? `<p>Put a light in the house:</p><div class="row">${unlit.map((c) => `<button data-hang="${esc(c.id)}">${picture("bulb")}${own(c.name)}</button>`).join("")}</div>` : ""}${loose.length ? `<p>Put a camera on the house:</p><div class="row">${loose.map((c) => `<button data-watch="${esc(c.id)}">${picture("camera")}${own(c.name)}</button>`).join("")}</div>` : ""}<details class="show" ${listed ? "open" : ""}><summary><span>Choose what the house shows</span><span id="e-hidden" ${P.hidden.length ? "" : "hidden"}> · <span>Hidden:</span> <b data-no-i18n>${P.hidden.length}</b></span></summary><p>Untick anything you don’t want in the 3D house. It is taken out of the model, its lists and its counts, and tapping a room no longer switches it. Nothing changes in Home Assistant or on the dashboard.</p>${showable()}</details>`,
      }[mode]();
    else if (sel.t === "room" && o.out) {
      const [a, b, c, d] = o.r,
        mains = P.rooms.filter((r) => r.out && !r.of && r !== o && r.f === o.f),
        slopes = ground().yards.some((q) => q.up !== ground().yards[0].up);
      h = `${o.of ? `<p class="big">${own(label(o))}</p>` : named(o.name, "Name")}<p>${editingCorners(o) ? "Drag a corner to change the shape, or pull a small dot to add another corner. Put a corner in line with the ones beside it and it goes away." : "Drag a corner to give it a shape of its own, or the dots on its edges to make it bigger."}</p>${o.shape && o.shape.length > 3 ? "<p>Tap a corner to remove it.</p>" : ""}<div class="nums">${num("w", "Across", c - a)}${num("d", "Front to back", d - b)}${num("up", "Height of the ground (m)", yardUp(o))}</div><p>0 is level with the floor of the house. Less than 0 is lower.</p><label class="tick"><input type="checkbox" data-s="fence" ${base(o).unfenced ? "" : "checked"}><span>Fence round this garden</span></label>${covers(o)}<div class="row">${wants("garden_starter") ? '<button data-e="gardenset">Furnish this garden</button>' : ""}<button data-e="part">Add a part, higher or lower</button>${o.shape && chosenCorner?.id === o.id && o.shape.length > 3 && chosenCorner.index < o.shape.length ? '<button data-e="dropcorner">Remove corner</button>' : ""}${!o.shape ? cornerRoom === o.id ? '<button data-e="corners">Resize garden</button>' : '<button data-e="corners">Add corners</button>' : ""}${slopes ? '<button data-e="steps">Add steps</button>' : ""}${o.shape ? '<button data-e="square">Make it a rectangle</button>' : ""}${bin("Remove")}</div>${
        o.of
          ? ""
          : `<div class="nums"><label>Home Assistant area<select data-s="area"><option value="">None</option>${areas.map(([id, n]) => `<option value="${esc(id)}" ${id === o.area ? "selected" : ""} data-no-i18n>${esc(n)}</option>`).join("")}</select></label><label>Furnished as<select data-s="kind">${KINDS.map(([k, n]) => `<option value="${k}" ${k === o.kind ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>`
      }${mains.length ? `<div class="nums"><label>Part of<select data-s="of"><option value="">A garden of its own</option>${mains.map((r) => `<option value="${esc(r.id)}" ${r.id === o.of ? "selected" : ""} data-no-i18n>${esc(r.name)}</option>`).join("")}</select></label></div>` : ""}${measuredCornerControls(o)}${slopeControls(o)}${levelControls(o)}${stepControls(o)}${fenceControls(o)}${o.of ? "" : lightsHere(base(o))}`;
    } else if (sel.t === "room") {
      const [a, b, c, d] = o.r,
        mains = P.rooms.filter((r) => !r.of && r !== o && r.f === o.f && !r.out);
      h = `${o.of ? `<p class="big">${own(label(o))}</p>` : named(o.name, "Name")}<div class="nums">${num("w", "Across", c - a)}${num("d", "Front to back", d - b)}${o.of ? "" : `<label>Home Assistant area<select data-s="area"><option value="">None</option>${areas.map(([id, n]) => `<option value="${esc(id)}" ${id === o.area ? "selected" : ""} data-no-i18n>${esc(n)}</option>`).join("")}</select></label>`}<label>Furnished as<select data-s="kind">${KINDS.map(([k, n]) => `<option value="${k}" ${k === o.kind ? "selected" : ""}>${n}</option>`).join("")}</select></label><label>Part of<select data-s="of"><option value="">A room of its own</option>${mains.map((r) => `<option value="${esc(r.id)}" ${r.id === o.of ? "selected" : ""} data-no-i18n>${esc(r.name)}</option>`).join("")}</select></label></div><div class="row"><button data-e="swap">Swap with another room</button>${P.rooms.length < 60 && roomPartSpot(o) ? '<button data-e="roompart">Add a room part</button>' : ""}${canSplitIndoor(o,0) ? '<button data-e="splitx">Split left and right</button>' : ""}${canSplitIndoor(o,1) ? '<button data-e="splitz">Split front and back</button>' : ""}${o.own ? '<button data-e="usual">Put the usual furniture back</button>' : o.kind === "none" || o.out ? "" : '<button data-e="turn">Turn the furniture</button>'}${bin("Remove")}</div><p>Split a room into joined sections, then move their edges to shape alcoves and recesses. The join stays open; cuts avoid doors and windows.</p>${measuredPartControls(o)}${measuredEdgeControls(o)}${joinControls(o)}<label class="tick"><input type="checkbox" data-s="follow" ${follow ? "checked" : ""}><span>The room on the other side of a wall moves with it</span></label>${covers(o)}${interiorFinishes(o)}${wallColours(o)}${lightsHere(base(o))}${angleControls(o)?'<p>Split an empty, unmapped room into two triangular rooms.</p><p>Angled rooms stay unmapped. Remove the partition before editing walls or fittings.</p><div class="row">'+angleControls(o)+'</div>':""}`;
    } else if (sel.t === "door")
      h = `${named(o.name, "Name")}<div class="nums">${num("o", "Width", o.w)}<label>Type<select data-s="door">${doorTypes(o)
        .map(([k, n, now]) => `<option value="${k}" ${now ? "selected" : ""}>${n}</option>`)
        .join("")}</select></label>${entityField("sensor", "Contact sensor", stock.contacts, o.auto ? "" : o.unwired && !o.inner ? "none" : o.sensor, !o.inner)}</div>${o.auto ? `<p><span>Found by itself:</span> ${own(stock.contacts.find((c) => c.id === o.sensor)?.name)}</p>` : ""}<p>With a contact sensor, the house shows when it’s open.</p>${hangs(o)}${isLow(host(o.room)) ? gardenGateControls(o) : `<details><summary>Position along wall</summary><p>Measure from the left or top end of this room’s wall to the centre of the opening.</p><div class="nums"><label>Distance to centre (m)<input data-wall-position inputmode="decimal" value="${m2(o.at*wallLength(o))}"></label></div><div class="row"><button data-e="placeopening">Place opening</button></div></details>`}<div class="row">${bin("Remove")}</div>`;
    else if (sel.t === "item" && isFurniture(o)) {
      const flat = (o.turn >> 1) % 2;
      h = `<p class="big">${FURNITURE[o.kind][0]}</p><div class="nums">${num(flat ? "d" : "w", "Wide", flat ? o.r[3] - o.r[1] : o.r[2] - o.r[0])}${num(flat ? "w" : "d", "Deep", flat ? o.r[2] - o.r[0] : o.r[3] - o.r[1])}</div>${worksWith(o)}${rules(deviceOf(o))}${pieceControls(o)}${fenceHeightControls(o)}${panelTiltControls(o)}${itemColours(o)}<div class="row"><button data-e="twist">Turn it</button><button data-e="twin">Add another</button>${bin("Remove")}</div>`;
    } else if (sel.t === "item" && o.kind === "steps")
      h = `<p class="big">Steps</p><p>Put them where higher and lower ground meet. They go up to the higher side by themselves.</p><div class="nums"><label>Shape<select data-s="bend">${LOOKS.steps.map(([k, n]) => `<option value="${k}" ${(o.bend || "") === k ? "selected" : ""}>${n}</option>`).join("")}</select></label><label>Handrail<select data-s="rail">${LOOKS.rail.map(([k, n]) => `<option value="${k}" ${(o.rail || "") === k ? "selected" : ""}>${n}</option>`).join("")}</select></label></div><div class="nums">${num("w", "Across", o.r[2] - o.r[0])}${num("d", "Front to back", o.r[3] - o.r[1])}</div><div class="row">${o.bend ? `<button data-e="turnround">Turn them the other way</button>` : ""}${bin("Remove")}</div>${stepEditControls(o)}`;
    else if (sel.t === "item" && o.kind === "pool")
      h = `${named(o.name, "Name")}<div class="nums">${num("w", "Across", o.r[2]-o.r[0])}${num("d", "Front to back", o.r[3]-o.r[1])}<label>Shape<select data-s="pool_shape"><option value="rectangle" ${o.pool_shape !== "oval" ? "selected" : ""}>Rectangular</option><option value="oval" ${o.pool_shape === "oval" ? "selected" : ""}>Round or oval</option></select></label><label>Pool style<select data-s="pool_style"><option value="in_ground" ${o.pool_style !== "above_ground" ? "selected" : ""}>In-ground</option><option value="above_ground" ${o.pool_style === "above_ground" ? "selected" : ""}>Above-ground</option></select></label></div>${pieceControls(o)}<div class="row">${bin("Remove")}</div>`;
    else if (sel.t === "item")
      h = `${named(o.name, "Name")}<div class="nums">${num("w", "Across", o.r[2] - o.r[0])}${o.kind === "round" || o.kind === "pond" ? "" : num("d", "Front to back", o.r[3] - o.r[1])}</div>${worksWith(o)}${rules(deviceOf(o))}${pieceControls(o)}${itemColours(o)}<div class="row">${bin("Remove")}</div>`;
    else if (sel.t === "stairs")
      h = `<p class="big">Stairs</p><p>The arrow points the way up.</p>${(() => {
        const leg = flightsOf(P.stairs).find((q) => q.whole === o)?.leg;
        return leg
          ? `<div class="nums"><label>This flight goes<select data-s="leg"><option value="1" ${leg === 1 ? "selected" : ""}>Up to the half landing</option><option value="2" ${leg === 2 ? "selected" : ""}>From the half landing up</option></select></label></div>`
          : "";
      })()}<div class="nums"><label>Stair finish<select data-stair-finish><option value="">As it was</option><option value="carpet" ${stairFinish(o)?.is==="carpet"?"selected":""}>Carpet</option><option value="wood" ${stairFinish(o)?.is==="wood"?"selected":""}>Floorboards</option></select></label>${stairFinish(o)?`<label>Colour<input type="color" data-stair-colour value="${stairFinish(o).colour}"></label>`:""}</div>${flightsOf(P.stairs).find(q=>q.whole===o)?.leg?"<p>The half landing uses the upper flight’s finish.</p>":""}<div class="nums">${num("w", "Across", o.r[2] - o.r[0])}${num("d", "Front to back", o.r[3] - o.r[1])}</div><div class="row"><button data-e="spin">Turn the stairs</button>${bin("Remove")}</div>`;
    else if (sel.t === "camera")
      h = `<p class="big">${own(o.name)}</p><p>Drag the camera to where it is fixed. Drag the dot at the end of its view to turn it.</p><div class="nums">${num("aim", "Which way it looks (°)", o.aim)}${num("h", "Height", o.h)}${num("far", "How far it sees", o.far)}${num("wide", "How wide it sees (°)", o.wide)}${wants("ground") ? num("tilt", "How far down it looks (°)", o.tilt ?? lookDown(o)) : ""}</div>${wants("ground") ? `<p>${look(o.id).ready ? "Its picture is on the plan now. Change these numbers until the things in the picture lie where they are on the plan." : "Its picture is laid over the ground it covers. If that doesn’t line up with the plan, change how far down it looks."}</p>` : ""}${twoLenses(o)}${standOutside(o)}<div class="row">${bin("Take it off the house")}</div>`;
    else if (sel.t === "lamp")
      h = `<p class="big">${own(o.name)}</p><p>Drag it to where it hangs. Tick every room it lights: it glows in all of them, and tapping any of them switches it.</p>${roomsLit(o)}${rules(o.id)}<div class="row"><button data-e="hide">Hide it from the house</button></div>`;
    else
      h = `<p class="big">${own(o.name)}</p><p>Drag it to where it really is, in any room on this floor.</p>${rules(o.id)}<div class="row"><button data-e="hide">Hide it from the house</button></div>`;
    if (o && catalogueState[mode] && !swap)
      h = '<div class="row"><button type="button" data-e="catalogue-back">Back to catalogue</button></div>' + h;
    if (bad.length && !swap)
      h =
        `<p class="warnline"><span>These rooms overlap:</span> ${own(
          bad
            .slice(0, 3)
            .map((pair) => pair.map(label).join(" + "))
            .join(", "),
        )}</p>` + h;
    q$("#e-panel").innerHTML = h;
    q$("#e-panel").scrollTop = 0;
    for (const b of el.querySelectorAll("[data-mode]")) b.setAttribute("aria-pressed", b.dataset.mode === mode);
    for (const b of el.querySelectorAll("[data-f]")) b.setAttribute("aria-pressed", +b.dataset.f === f);
    tell();
  }
  /* every light, device and camera the house can show, by kind and then by name, with a tick for the ones it does */
  const showable = () =>
    [
      ["Lights", stock.lamps],
      ["Plugs and devices", stock.things.filter((d) => !d.setting || P.hidden.includes(d.id) || P.things.some((q) => q.id === d.id))],
      ["Cameras", stock.cameras],
      ["Blinds, curtains and garage doors", wants("blinds") ? stock.covers || [] : []],
      ["Power readings", wants("power") ? meters() : []],
    ]
      .filter(([, list]) => list.length)
      .map(
        ([n, list]) =>
          `<h3>${n}</h3>${[...list]
            .sort((a, b) => a.name.localeCompare(b.name))
            .map((d) => `<label class="tick"><input type="checkbox" data-show="${esc(d.id)}" ${P.hidden.includes(d.id) ? "" : "checked"}><span data-no-i18n>${esc(d.name)}${d.area ? `<small>${esc(areas.find((a) => a[0] === d.area)?.[1] || "")}</small>` : ""}</span></label>`)
            .join("")}`,
      )
      .join("");
  const meters = () => metersOf(hass, { ...P, hidden: [] }).map((row) => ({ id: row.id, name: row.name, area: byId(row.room)?.area }));
  /* hidden or shown again: where it stood is kept either way */
  function show(id, yes) {
    const plan = planOf(P);
    plan.hidden = P.hidden.filter((q) => q !== id);
    if (!yes) plan.hidden.push(id);
    P = load(plan);
  }
  const floors = () => {
    q$("#e-floors").innerHTML = P.floors.map((q, i) => `<button type="button" data-f="${i}" data-no-i18n>${esc(q.name)}</button>`).join("");
  };
  const sizes = () => {
    const o = find(sel);
    if (!o?.r) return;
    for (const [k, v] of [
      ["w", o.r[2] - o.r[0]],
      ["d", o.r[3] - o.r[1]],
    ]) {
      const e = q$(`[data-v=${k}]`);
      if (e) e.value = m2(v);
    }
  };
  const least = (o) => (o.kind === "pool" ? .6 : isFurniture(o) ? 0.1 : 0.3); // a radiator is thin
  function setNum(k, v) {
    let o = find(sel);
    if (k === "north" && isFinite(v)) {
      P.north = ((v % 360) + 360) % 360;
      return;
    }
    if (!o || !isFinite(v)) return;
    if (k === "up") {
      o.up = +clamp(v, -3, 3).toFixed(2);
      return;
    }
    if (k === "floor" || k === "walls") {
      o[k] = { ...o[k], size: +clamp(v, 0.2, 20).toFixed(2) };
      return;
    }
    if (sel.t === "item") o = claim(o);
    if (k === "o") {
      if (!isLow(host(o.room))) {
        const width = +clamp(v,.4,5).toFixed(2);
        if (!fittedOpening(o,width,o.at)) return blockedOpening();
        o.w=width;
        return;
      }
      o.w = clamp(v, 0.4, 5);
      const b = wallOf(host(o.room), o.side, 0.5),
        r = host(o.room).r,
        len = b.x ? r[2] - r[0] : r[3] - r[1];
      o.w = Math.min(o.w, len - 0.1);
      o.at = clamp(o.at, o.w / 2 / len, 1 - o.w / 2 / len);
      return;
    }
    if (sel.t === "camera") {
      if (k === "aim" || k === "aim2") v = ((v % 360) + 360) % 360;
      const [lo, hi] = RANGE[k];
      o[k] = +clamp(v, lo, hi).toFixed(2);
      o.set = 1;
      return;
    }
    v = clamp(v, sel.t === "room" ? MIN : least(o), o.out ? 40 : 20);
    if (sel.t === "room") resize(o, k === "w" ? 0 : 1, v);
    else {
      const w = o.r[2] - o.r[0],
        d = o.r[3] - o.r[1],
        round = o.kind === "round" || o.kind === "pond";
      reshape(o, k === "w" || round ? v : w, k === "d" || round ? v : d);
    }
  }
  function removeRoom(o) {
    const rest = P.rooms.filter((r) => r !== o);
    if (!rest.some((r) => r.f === o.f && !r.out)) {
      state = "Each floor needs at least one room.";
      return tell();
    }
    act(() => {
      const own = P.openings.filter((q) => q.room === o.id).map((q) => ({ q, p: wallOf(o, q.side, q.at).p })),
        stuff = furnitureIn(o),
        kids = rest.filter((r) => r.of === o.id);
      if (!o.of && !kids.length) for (const l of P.lamps) if (l.also && litBy(l, o)) settleLight(l, dotsOf(l).filter((d) => d.room !== o.id)); // it still lights its other rooms
      const dots = [...P.lamps.flatMap(dotsOf), ...P.things, ...P.cameras].filter((d) => d.room === o.id).map((d) => ({ d, p: spot(d) }));
      if (kids.length) {
        const { name, area, out, kind } = o;
        Object.assign(kids[0], { name, area }, out && { out }, kind === "none" ? {} : { kind });
        delete kids[0].of;
        for (const k of kids.slice(1)) k.of = kids[0].id;
      }
      P.rooms = rest;
      P.items = P.items.filter((q) => !stuff.includes(q));
      for (const { q, p } of own) {
        const n = nearestWall(p, q.w, 0.2, q.door,q.id);
        if (n) Object.assign(q, { room: n.room, side: n.side, at: n.at });
        else P.openings = P.openings.filter((x) => x !== q);
      }
      P.openings = P.openings.filter((q) => host(q.room) && (!q.inner || across(byId(q.room), q.side, q.at)));
      for (const { d, p } of dots) {
        const r = rest
          .filter((q) => q.f === o.f)
          .map((q) => [Math.hypot(Math.max(q.r[0] - p[0], 0, p[0] - q.r[2]), Math.max(q.r[1] - p[1], 0, p[1] - q.r[3])), q])
          .sort((a, b) => a[0] - b[0])[0][1];
        d.room = r.id;
        d.p = isCamera(d) ? fixed(r, p) : place(r, p);
        if (d.id) d.set = 1;
      }
      for (const l of P.lamps) if (l.also) settleLight(l, dotsOf(l));
      sel = null;
      rehome();
    });
  }
  /* a camera is fixed to a wall, a fence or a shed when it is brought near one, and stands free anywhere else */
  const RANGE = { aim: [0, 360], h: [0.2, 12], far: [1, 30], wide: [20, 180], tilt: [0, 90], aim2: [0, 360], wide2: [20, 180], tilt2: [0, 90] };
  const fixed = (r, [x, z]) => {
    const near = [...here(), ...P.items.filter((q) => q.f === f && q.kind === "shed")].map((q) => q.r),
      to = (v, ax, u) =>
        near
          .filter((q) => u > q[1 - ax] - 0.3 && u < q[3 - ax] + 0.3)
          .flatMap((q) => [q[ax], q[ax + 2]])
          .filter((k) => Math.abs(k - v) < 0.3)
          .sort((a, b) => Math.abs(a - v) - Math.abs(b - v))[0] ?? v,
      at = [to(x, 0, z), to(z, 1, x)];
    return [0, 1].map((i) => +clamp((at[i] - r.r[i]) / (r.r[i + 2] - r.r[i]), 0, 1).toFixed(3));
  };
  const place = (r, [x, z]) =>
    [clamp((x - r.r[0]) / (r.r[2] - r.r[0]), 0.04, 0.96), clamp((z - r.r[1]) / (r.r[3] - r.r[1]), 0.04, 0.96)].map((v) => +v.toFixed(3));
  /* somewhere empty for a new room or thing, as near the middle of the view as it goes */
  const laps = (a, b) => Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > 0.03 && Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > 0.03;
  const boxAt = (x, z, w, d) => [x, z, x + w, z + d].map((v) => +v.toFixed(3));
  const nearest = (list, [cx, cz]) =>
    list.map((r) => [Math.hypot((r[0] + r[2]) / 2 - cx, (r[1] + r[3]) / 2 - cz), r]).sort((a, b) => a[0] - b[0])[0]?.[1];
  function roomSpot() {
    const h = here()
        .filter((r) => !r.out)
        .map((r) => r.r),
      stuff = [...P.items, ...P.stairs].filter((q) => q.f === f).map((q) => q.r),
      xs = h.flatMap((r) => [r[0], r[2]]),
      zs = h.flatMap((r) => [r[1], r[3]]),
      lo = [Math.min(...xs), Math.min(...zs)],
      hi = [Math.max(...xs), Math.max(...zs)],
      mid = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2];
    const clear = (r) => !h.some((q) => laps(q, r)) && !stuff.some((q) => laps(q, r)),
      shut = (r) =>
        [0, 1, 2, 3].filter((i) => {
          const k = 1 - (i % 2);
          return h.some(
            (q) => Math.abs(q[(i + 2) % 4] - r[i]) < 0.03 && Math.min(q[k + 2], r[k + 2]) - Math.max(q[k], r[k]) > 0.6 * (r[k + 2] - r[k]),
          );
        }).length;
    const gaps = [];
    for (const x of new Set(xs))
      for (const X of new Set(xs))
        if (X - x >= 0.8)
          for (const z of new Set(zs))
            for (const Z of new Set(zs))
              if (Z - z >= 0.8) {
                const r = [x, z, X, Z];
                if (clear(r) && shut(r) > 2) gaps.push(r);
              }
    if (gaps.length) return [...gaps.sort((p, q) => size(q) - size(p))[0]]; // an empty pocket between rooms, filled exactly
    for (const n of [2, 1.5, 1]) {
      const c = [];
      for (const x of xs)
        for (const z of zs)
          for (const X of [x, x - n])
            for (const Z of [z, z - n]) {
              const r = boxAt(X, Z, n, n);
              if (clear(r)) c.push(r);
            }
      const best = nearest(c, mid);
      if (best) return best;
    }
    return boxAt(hi[0], lo[1], 2, 2);
  }
  /* Find a clear rectangle sharing a real stretch of wall with the room being edited. Its
     own room ID is retained by the plan, but the shared wall is not drawn (wallsOf). */
  const canSplitIndoor = (o, axis) => roomSplit(P, o, axis) && P.items.length + usual(o).length <= 400;
  function splitIndoor(o, axis) {
    if (!roomSplit(P, o, axis)) return;
    // Keep the existing arranged and default furniture where it stands rather than
    // regenerating the latter to fit the smaller of the two rectangles.
    const furniture = usual(o).map((q,i) => ({...q,id:`i${uid()}${i.toString(36)}`}));
    if (P.items.length + furniture.length > 400) return;
    act(() => {
      const part = applyRoomSplit(P, o, axis, "n" + uid(), furniture);
      if (part) sel = {t:"room", id:part.id};
    });
  }
  function joinControls(o) {
    const choices=here().filter(q=>q!==o&&roomJoin(P,o,q));
    if(!choices.length) return "";
    const direction=(q)=>q.r[2]<=o.r[0]+1e-8?"Left":q.r[0]>=o.r[2]-1e-8?"Right":q.r[3]<=o.r[1]+1e-8?"Front":"Back";
    return `<details><summary>Join rectangular sections</summary><p>Choose an adjoining section to join without moving its fittings.</p><div class="row">${choices.map(q=>`<button data-join-section="${esc(q.id)}">${direction(q)}</button>`).join("")}</div></details>`;
  }
  function joinIndoor(o, other) {
    const join=roomJoin(P,o,other);
    if(!join) return;
    act(()=>{
      const room=applyRoomJoin(P,o,other,join.furniture.map((_,i)=>`i${uid()}${i.toString(36)}`));
      if(room) sel={t:"room",id:room.id};
    });
  }
  function measuredEdgeControls(o) {
    if(!o.of||o.out||o.kind!=="none")return "";
    return `<details><summary>Resize a joined section precisely</summary><p>Choose one wall and move it outwards (positive) or inwards (negative). Other sections and fittings stay in place.</p><div class="nums"><label>Side of the outline<select data-roompart="edge"><option value="N">Front</option><option value="S">Back</option><option value="W">Left</option><option value="E">Right</option></select></label><label>Wall movement (m)<input data-roompart="delta" inputmode="decimal" value="0.5"></label></div><div class="row"><button data-e="preview-roomedge">Preview room part</button><button data-e="apply-roomedge">Apply measurements</button></div></details>`;
  }
  function preciseRoomEdge(o,preview) {
    const side=q$('[data-roompart="edge"]')?.value,value=q$('[data-roompart="delta"]')?.value.trim().replace(",","."),
      delta=value?+value:NaN,edit=measuredRoomEdge(P,o,side,delta);
    roomPartPreview=null;
    if(!edit){state="Choose a clear wall movement that keeps this section joined and all fittings in place.";tell();return draw();}
    if(preview){roomPartPreview={id:o.id,r:edit.r};fit=true;state=dirty()?"Not saved yet":"";tell();return draw();}
    act(()=>{applyMeasuredRoomEdge(P,o,side,delta);fit=true;});
  }
  function measuredPartControls(o) {
    if(P.rooms.length>=60||o.out)return "";
    const width=Math.min(2,o.r[2]-o.r[0]);
    return `<details><summary>Place a room part precisely</summary><p>Measure from the left or front end of the chosen wall. Leave doors, windows and other mapped areas clear.</p><div class="nums"><label>Side of the outline<select data-roompart="side"><option value="N">Front</option><option value="S">Back</option><option value="W">Left</option><option value="E">Right</option></select></label><label>Offset along wall (m)<input data-roompart="offset" inputmode="decimal" value="0"></label><label>Width (m)<input data-roompart="width" inputmode="decimal" value="${+width.toFixed(3)}"></label><label>Depth (m)<input data-roompart="depth" inputmode="decimal" value="1"></label></div><div class="row"><button data-e="preview-roompart">Preview room part</button><button data-e="add-roompart">Add a room part</button></div></details>`;
  }
  function preciseRoomPart(o,preview) {
    const input=key=>q$(`[data-roompart="${key}"]`)?.value.trim().replace(",","."),
      number=key=>{const v=input(key);return v?+v:NaN;};
    roomPartPreview=null;
    const r=measuredRoomPart(P,o,input("side"),number("offset"),number("width"),number("depth"));
    if(!r) {state="Choose a clear joined section with valid measurements, away from existing openings and mapped areas.";tell();return draw();}
    if(preview) {roomPartPreview={id:o.id,r};fit=true;state=dirty()?"Not saved yet":"";tell();return draw();}
    addRoomPart(o,r);
  }
  function addRoomPart(o,r) {
    act(()=>{
      const id="n"+uid();P.rooms.push({id,name:base(o).name,f,r,kind:"none",of:base(o).id});sel={t:"room",id};fit=true;
    });
  }
  function roomPartSpot(o) {
    const [a, b, c, d] = o.r,
      occupied = [...here().filter((r) => !r.out), ...P.stairs.filter((r) => r.f === f), ...P.items.filter((r) => r.f === f)].map((r) => r.r),
      openings = openingObstacles(P, f), candidates = [];
    for (const depth of [1.5, 1, MIN]) {
      for (const [lo, hi, edge, across, direction] of [[a, c, b, 1, -1], [a, c, d, 1, 1], [b, d, a, 0, -1], [b, d, c, 0, 1]]) {
        const width = Math.min(2, hi - lo);
        if (width < MIN) continue;
        const at = [lo, (lo + hi - width) / 2, hi - width],
          outer = Math.min(edge, edge + direction * depth);
        for (const p of at) {
          const r = across ? boxAt(p, outer, width, depth) : boxAt(outer, p, depth, width);
          if (r.every((v) => Math.abs(v) <= 200) && !occupied.some((q) => laps(q, r)) && roomPartClear(r, openings)) candidates.push(r);
        }
      }
      if (candidates.length) return nearest(candidates, middle(o.r));
    }
    return null;
  }
  function thingSpot(w, d, outside, strict=false, kind="") {
    const h = here(),
      roomsOnGround = h.filter((r) => !!r.out === outside),
      taken = [...P.items.filter((q) => !isFurniture(q)), ...standing().filter((q) => q.kind !== "rug"), ...P.stairs]
        .filter((q) => q.f === f)
        .map((q) => q.r)
        .concat(outside ? h.filter((r) => !r.out).map((r) => r.r) : []),
      [cx, cz] = centre(),
      obstacles=strict?[...standing(),...P.items.filter(q=>!isFurniture(q)),...P.stairs]:[],
      survey=strict&&outside?ground():null,
      ledges=survey?.ledges(),
      G=survey?{...survey,ledges:()=>ledges}:null,
      probeId=Symbol("catalogue placement");
    let best, closest = Infinity;
    for (const room of roomsOnGround) {
      const [a, b, x1, z1] = room.r, outline = room.shape && cornersOf(room);
      for (let x = a + 0.1; x + w <= x1; x += 0.25) {
        for (let z = b + 0.1; z + d <= z1; z += 0.25) {
          const r = boxAt(x, z, w, d);
          const [mx, mz] = middle(r), distance = Math.hypot(mx - cx, mz - cz);
          if (distance >= closest) continue;
          if (outline && ![[r[0], r[1]], [r[2], r[1]], [r[2], r[3]], [r[0], r[3]], [mx, mz]].every((p) => inShape(outline, ...p))) continue;
          if (taken.some((q) => laps(q, r))) continue;
          const allowed=strict?precisePieceSpot(P,room,{id:probeId,kind,f,r},mx-room.r[0],mz-room.r[1],obstacles,G):r;
          if(!allowed)continue;
          best = allowed;
          closest = distance;
        }
      }
    }
    return best || (strict?null:boxAt(cx - w / 2, cz - d / 2, w, d));
  }
  /* what hangs on a wall goes on the nearest one, its back to it, and a hood goes over the cooker */
  function onWall(kind, w, d) {
    const cooker = kind === "hood" && nearest(standing().filter((q) => q.kind === "cooker").map((q) => q.r), centre());
    if (cooker) {
      const { turn = 0 } = standing().find((q) => q.r === cooker),
        m = middle(cooker),
        across = (turn >> 1) % 2;
      return { r: boxAt(m[0] - (across ? d : w) / 2, m[1] - (across ? w : d) / 2, across ? d : w, across ? w : d), turn };
    }
    if (!["hood", "aircon", "panel", "walltablet", "wallspeaker", "smoke", "battery"].includes(kind)) return null;
    const n = nearestWall(centre(), w + 0.2);
    if (!n) return null;
    const { x, k, m } = wallOf(byId(n.room), n.side, n.at),
      off = 0.07 + d / 2,
      c = x ? [m, k + (n.side === "N" ? off : -off)] : [k + (n.side === "W" ? off : -off), m];
    return { r: x ? boxAt(c[0] - w / 2, c[1] - d / 2, w, d) : boxAt(c[0] - d / 2, c[1] - w / 2, d, w), turn: { N: 0, E: 2, S: 4, W: 6 }[n.side] };
  }
  /* a kettle or a lamp goes on something: a kettle on a worktop if there is one, anything else on the nearest cabinet or table */
  function onTop(kind, w, d) {
    const cooks = ["kettle", "coffee", "microwave", "toaster", "mixer"].includes(kind) && standing().some((q) => q.kind === "worktop"),
      small = standing().filter((q) => SMALL.includes(q.kind)),
      spots = standing()
        .filter((q) => (cooks ? q.kind === "worktop" : ["cabinet", "table", "desk", "bedside", "drawers", "low", "bookcase", "worktop", "sidetable", "workbench"].includes(q.kind)))
        .flatMap(({ r: [a, b, c, e] }) => {
          const out = [];
          for (let x = a + 0.04; x + w <= c - 0.02; x += 0.12) for (let z = b + 0.04; z + d <= e - 0.02; z += 0.12) out.push(boxAt(x, z, w, d));
          return out;
        })
        .filter((r) => !small.some((q) => laps(q.r, r)));
    return nearest(spots, centre());
  }
  const centre = () => [(W / 2 - ox) / s, (V / 2 - oy) / s];

  /* ---------- Fingers ---------- */
  const down = new Map();
  let pinch = null;
  function start(e) {
    e.preventDefault();
    document.activeElement?.blur?.();
    const svg = e.currentTarget,
      b = svg.getBoundingClientRect(),
      p = [e.clientX - b.left, e.clientY - b.top];
    try {
      svg.setPointerCapture(e.pointerId);
    } catch {
      /* a finger that has already gone */
    }
    down.set(e.pointerId, p);
    if (down.size === 2) {
      if (drag?.moved && before) {
        P = JSON.parse(before);
        before = null;
      }
      drag = null;
      guide = [];
      const [a, c] = [...down.values()];
      pinch = { d: Math.hypot(a[0] - c[0], a[1] - c[1]) || 1, s, ox, oy, m: [(a[0] + c[0]) / 2, (a[1] + c[1]) / 2] };
      draw();
      return;
    }
    if (down.size > 2) return;
    const held = aid?.claim([(p[0] - ox) / s, (p[1] - oy) / s]);
    if (held) { drag = { kind: "pan", p, ox, oy, hit: null, held, moved: 1 }; draw(); return; }
    if (aid?.locked() && !angledFloor()) { drag = { kind: "pan", p, ox, oy, hit: pick(p) }; return; }   // locked: a tap still picks, nothing is dragged
    if(angledFloor()){
      const end=angleWall()?.spots.findIndex(([x,z])=>Math.hypot(X(x)-p[0],Y(z)-p[1])<24)??-1;
      if(end>=0){drag={kind:"wallend",i:end,p,from:angleWall().spots[end]};return;}
    }
    if(angledFloor()){const hit=mode==="rooms"||mode==="furniture"?pick(p):null;drag={kind:"pan",p,ox,oy,hit:mode==="furniture"&&!anglePieces().some(o=>o.id===hit?.id)?null:hit};return;}
    const o = find(sel);
    let kind = "pan",
      i = -1;
    let extra = null;
    if (sel?.t === "camera" && marks(o)) {
      // standing outside: a tap marks a spot, and only the plan itself moves
      drag = { kind: "pan", p, ox, oy, hit: null };
      return;
    }
    if (sel?.t === "room" && o?.out && mode === "rooms" && !swap) {
      const close = (list) => list.map((q, n) => [Math.hypot(q[0] - p[0], q[1] - p[1]), n]).sort((a, c) => a[0] - c[0])[0],
        corner = close(cornersOf(o).map(([x, z]) => [X(x), Y(z)])),
        half = editingCorners(o) && middles(o).length ? close(middles(o)) : [99];
      if (corner[0] < 24 && corner[0] <= half[0]) [kind, i] = ["corner", corner[1]];
      else if (half[0] < 20) [kind, i, extra] = ["corner", half[1] + 1, half[1]];
    }
    if (kind !== "corner" && o && !editingCorners(o) && (o.r || isCamera(o)) && !swap) {
      const g = grips(o)
        .map((q, n) => [Math.hypot(q[0] - p[0], q[1] - p[1]), n])
        .sort((a, c) => a[0] - c[0])[0];
      if (g?.[0] < (isFurniture(o) ? Math.min(25, 12 + 0.25 * s * Math.min(o.r[2] - o.r[0], o.r[3] - o.r[1])) : 25)) {
        kind = "edge";
        i = g[1];
      }
    }
    const grip = kind === "edge" || kind === "corner",
      over = pick(p),
      // a part of a garden lies on the rest of it, so the one on top is the one meant
      mine = (sel?.t === "room" ? mode === "rooms" && holds(o, ...metres(p)) && !(o.out && !o.of && over && byId(over.id)?.of === o.id) : sel?.t === "item" && inPiece(o,p)) && !swap;
    const hit = grip || mine ? sel : over;
    if (!grip && hit && !swap && (hit.t !== "room" || hit.id === sel?.id)) {
      kind = "move";
      if (hit.id !== sel?.id || (hit.k || 0) !== (sel.k || 0)) {
        sel = hit;
        panel();
        draw();
      }
    }
    drag = { kind, i, extra, hit: pick(p) || hit, p, moved: 0, ox, oy };
    const c = find(sel);
    if (kind === "edge") drag.at = isCamera(c) ? 0 : c.r[i];
    if (kind === "move") {
      if (c.r) {
        drag.r = [...c.r];
        // A garden level lives inside its parent's outline. That doesn't
        // make the furniture on it belong to the parent. Use the same visible
        // polygon owner as the 3D renderer and take joined child levels when
        // translating the whole garden. Keep indoor moves unchanged.
        const yard = sel.t === "room" && c.out ? ground() : null;
        const travels = q => {
          if (q.f !== f) return false;
          if (q.of === c.id) return true;
          const owner = yard.owner(...middle(q.r))?.room;
          // A flight spanning levels is a connection, not furniture belonging
          // to one terrace. Move it with the whole garden, not a single level.
          if (c.of && q.kind === "steps") return false;
          return owner?.id === c.id || owner?.of === c.id;
        };
        drag.with =
          yard ? [...P.items, ...P.stairs, ...P.rooms.filter(q=>q.of===c.id)].filter(travels).map(q=>[q,[...q.r]]) :
          sel.t === "room"
            ? [...P.items, ...P.stairs]
                .filter(
                  (q) =>
                    q.f === f &&
                    (q.r[0] + q.r[2]) / 2 > c.r[0] &&
                    (q.r[0] + q.r[2]) / 2 < c.r[2] &&
                    (q.r[1] + q.r[3]) / 2 > c.r[1] &&
                    (q.r[1] + q.r[3]) / 2 < c.r[3] &&
                    !here().some(
                      (r) =>
                        r !== c &&
                        !(r.out && !c.out) &&
                        r.of !== c.id &&
                        (q.r[0] + q.r[2]) / 2 > r.r[0] &&
                        (q.r[0] + q.r[2]) / 2 < r.r[2] &&
                        (q.r[1] + q.r[3]) / 2 > r.r[1] &&
                        (q.r[1] + q.r[3]) / 2 < r.r[3],
                    ),
                )
                .map((q) => [q, [...q.r]])
            : [];
      } else {
        const w = sel.t === "door" ? wallOf(host(c.room), c.side, c.at).p : spot(inHand(c));
        drag.w = w;
      }
    }
  }
  function move(e) {
    if (!down.has(e.pointerId)) return;
    const b = e.currentTarget.getBoundingClientRect(),
      p = [e.clientX - b.left, e.clientY - b.top];
    down.set(e.pointerId, p);
    if (pinch && down.size > 1) {
      const [a, c] = [...down.values()],
        k = clamp((Math.hypot(a[0] - c[0], a[1] - c[1]) / pinch.d) * pinch.s, 18, 260) / pinch.s,
        m = [(a[0] + c[0]) / 2, (a[1] + c[1]) / 2];
      s = pinch.s * k;
      ox = m[0] - (pinch.m[0] - pinch.ox) * k;
      oy = m[1] - (pinch.m[1] - pinch.oy) * k;
      fit = false;
      return draw();
    }
    const d = drag;
    if (!d) return;
    const dx = p[0] - d.p[0],
      dy = p[1] - d.p[1];
    if (!d.moved && Math.hypot(dx, dy) < 7) return;
    if (!d.moved) {
      d.moved = 1;
      if (d.kind !== "pan") {
        mark();
        if (sel.t === "item") claim(find(sel));
      }
    }
    guide = [];
    if (d.held) { d.held(dx / s, dy / s); return draw(); }
    if (d.kind === "pan") {
      ox = d.ox + dx;
      oy = d.oy + dy;
      fit = false;
      return draw();
    }
    const o = find(sel);
    if (d.kind === "wallend") {
      moveWall(d.i, d.from[0] + dx / s, d.from[1] + dy / s);
    } else if (d.kind === "edge" && isCamera(o)) {
      const [x, z] = spot(o),
        to = [(p[0] - ox) / s - x, (p[1] - oy) / s - z],
        aim = (Math.atan2(to[0], -to[1]) * 180) / Math.PI;
      o.aim = (Math.round(aim) + 360) % 360;
      o.far = +clamp(Math.round(Math.hypot(...to) * 4) / 4, ...RANGE.far).toFixed(2);
      o.set = 1;
      q$("[data-v=far]").value = m2(o.far);
      q$("[data-v=aim]").value = m2(o.aim);
    } else if (d.kind === "corner") {
      if (!d.points) {
        d.points = cornersOf(o);
        if (d.extra != null) d.points.splice(d.i, 0, [0, 1].map((k) => (d.points[d.extra][k] + d.points[(d.extra + 1) % d.points.length][k]) / 2));
        d.from = [...d.points[d.i]];
        d.on = standingOn(o);
      }
      d.points[d.i] = snapCorner([d.from[0] + dx / s, d.from[1] + dy / s], o, d.points.filter((_, k) => k !== d.i));
      reform(o, d.points, d.on);
      sizes();
    } else if (d.kind === "edge") {
      const ax = d.i % 2,
        v = d.at + (ax ? dy : dx) / s;
      if (sel.t === "room") {
        d.set ??= group(o, d.i);
        d.yards ??= yards(d.set);
        // One snapshot per gesture, not per frame: a temporarily shortened edge
        // must not lose a fitting's original position when dragged back out.
        d.planted ??= gardensStanding(d.set,d.yards);
        const g = pull(
          v,
          ax,
          d.set.map((q) => q[0]),
        );
        if (g != null) guide = [[ax, g]];
        moveEdge(d.set, g ?? snap5(v));
        reach(d.yards, o.r[d.i]);
        restoreGardens(d.planted);
      } else {
        const low = d.i < 2,
          n = snap5(v);
        const r=[...o.r];
        r[d.i] = +(low ? Math.min(n, r[d.i + 2] - least(o)) : Math.max(n, r[d.i - 2] + least(o))).toFixed(3);
        if(poolFootprint(o,r))o.r=r;
        if (o.kind === "round" || o.kind === "pond") {
          const w = Math.abs(o.r[ax + 2] - o.r[ax]),
            m = (o.r[1 - ax] + o.r[3 - ax]) / 2;
          o.r[1 - ax] = m - w / 2;
          o.r[3 - ax] = m + w / 2;
        }
      }
      sizes();
    } else if (o.r) {
      const by = [dx / s, dy / s].map((v, ax) => {
        const lo = d.r[ax] + v,
          hi = d.r[ax + 2] + v;
        if (sel.t === "room") {
          const a = pull(lo, ax, [o]),
            c = pull(hi, ax, [o]);
          if (a != null && (c == null || Math.abs(a - lo) <= Math.abs(c - hi))) {
            guide.push([ax, a]);
            return a - d.r[ax];
          }
          if (c != null) {
            guide.push([ax, c]);
            return c - d.r[ax + 2];
          }
        }
        // furniture goes up against the walls: within a hand's width of one, that is where it stands
        if (sel.t === "item" && isFurniture(o) && !(o.turn % 2)) {
          const near = here()
            .filter((r) => !r.out)
            .flatMap((r) => [r.r[ax] + 0.05 - lo, r.r[ax + 2] - 0.05 - hi])
            .sort((a, c) => Math.abs(a) - Math.abs(c))[0];
          if (Math.abs(near) < 0.08) return +(lo + near - d.r[ax]).toFixed(3);
        }
        return snap5(lo) - d.r[ax];
      });
      const go = (r) => r.map((v, i) => +(v + by[i % 2]).toFixed(3));
      const moved=go(d.r);
      if(poolFootprint(o,moved)){o.r=moved;
        for (const [q, r] of d.with) q.r = go(r);}
    } else {
      const w = [d.w[0] + dx / s, d.w[1] + dy / s];
      if (sel.t === "door") {
        const n = nearestWall(w, o.w, 1e9, o.door,o.id);
        if (n) {
          Object.assign(o, { room: n.room, side: n.side, at: +n.at.toFixed(4) });
          settleDoor(o);
        }
      } else {
        // A dot dropped on a garden level belongs to that visible polygon,
        // not the first overlapping bounding box. The ground is unchanged
        // during a dot drag; survey it once, and retain nearest-wall
        // behaviour for points outside mapped ground.
        d.ground ??= ground();
        const surface = d.ground.owner(...w), r = surface?.room || here()
          .map((q) => [Math.hypot(Math.max(q.r[0] - w[0], 0, w[0] - q.r[2]), Math.max(q.r[1] - w[1], 0, w[1] - q.r[3])), q])
          .sort((a, c) => a[0] - c[0] || (a[1].out || 0) - (c[1].out || 0))[0][1];
        const dot = inHand(o);
        dot.room = r.id;
        dot.p = isCamera(o) ? fixed(r, w) : place(r, w);
        o.set = 1;
      }
    }
    draw();
  }
  function end(e) {
    if (!down.delete(e.pointerId)) return;
    if (pinch) {
      if (!down.size) pinch = null;
      return;
    }
    const d = drag;
    drag = null;
    guide = [];
    if (!d) return;
    if (e.type === "pointercancel") {
      if (before) {
        P = JSON.parse(before);
        before = null;
      }
      return draw();
    }
    if (d.moved) {
      if (d.kind !== "pan") {
        const o = find(sel);
        if (sel.t === "lamp" && o.also) {
          // dropped in a room it already lights: the two become one
          const dot = inHand(o),
            room = base(byId(dot.room));
          settleLight(o, dotsOf(o).filter((q) => q === dot || base(byId(q.room)) !== room));
          sel = { t: "lamp", id: o.id, k: dotsOf(o).findIndex((q) => base(byId(q.room)) === room) };
        }
        if (d.kind === "corner") {
          if (!reform(o, tidied(d.points), d.on)) {
            if (before) P = JSON.parse(before);
            before = null;
            chosenCorner = null;
            state = "That isn’t a house layout.";
            tell();
            panel();
            return draw();
          }
          chosenCorner = null;
        }
        commit();
        panel();
      }
      return draw();
    }
    if (d.kind === "corner" && d.extra == null) {
      chosenCorner = {id:sel.id,index:d.i};
      panel();
      return draw();
    }
    if (swap) {
      const a = find(sel),
        b = d.hit && find(d.hit);
      swap = false;
      if (a && b && b !== a)
        act(() => {
          const [ours, theirs] = [furnitureIn(a), furnitureIn(b)],
            by = [0, 1].map((i) => middle(b.r)[i] - middle(a.r)[i]);
          for (const q of ours) q.r = q.r.map((v, i) => +(v + by[i % 2]).toFixed(3));
          for (const q of theirs) q.r = q.r.map((v, i) => +(v - by[i % 2]).toFixed(3));
          [a.r, b.r] = [b.r, a.r];
          afterSwap([a, b]);
        });
      else {
        panel();
        draw();
      }
      return;
    }
    if (sel?.t === "camera" && marks(find(sel))) {
      // standing outside: a tap is where they are, not something else to pick
      markAt(find(sel), [(d.p[0] - ox) / s, (d.p[1] - oy) / s]);
      panel();
      return draw();
    }
    sel = d.hit || null;
    if (sel?.t === "camera" && wants("ground") && look(sel.id).ready) closeUp(find(sel));
    panel();
    draw();
  }

  /* ---------- Buttons ---------- */
  function press(e) {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    const x = b.dataset,
      o = find(sel);
    if(x.entitySearch)return picker.open(b);
    if(x.angleRoom)return angleFurnish(byId(x.angleRoom));
    if(x.e==="angle-furnish")return angleFurnish(o);
    if(x.e==="gardenset")return furnishGarden(o);
    if(x.e==="angle-place"||x.e==="angle-turn")return editAngled(o,x.e==="angle-turn");
    if(x.e==="angle-remove-piece"&&anglePieces().includes(o))return act(()=>{P.items=P.items.filter(q=>q!==o);sel=null;});
    if(x.add&&angledFloor())return addAngled(x.add);
    if(x.e==="angle-0"||x.e==="angle-1")return splitAngle(o,Number(x.e.slice(-1)));
    if(x.e==="angle-remove")return removeAngle(o);
    if(x.e==="find-layout")return toggleFinder(!finderOpen);
    if(x.e==="find-cancel")return toggleFinder(false);
    if(x.e==="find-clear"){
      finderQuery="";finderLimit=60;q$("[data-find-query]").value="";refreshFinder();q$("[data-find-query]").focus();return;
    }
    if(x.e==="find-more"){const firstNew=finderLimit;finderLimit+=60;refreshFinder();q$(`[data-find-row="${firstNew}"]`)?.focus();return;}
    if(x.findRow!==undefined)return findTarget(+x.findRow);
    if (x.resetWall && sel?.t==="room" && !o.out && outsideSides(o).includes(x.resetWall))
      return act(()=>{ delete o.exterior?.[x.resetWall]; if(o.exterior&&!Object.keys(o.exterior).length)delete o.exterior; });
    if (x.resetRoof && ["N","S"].includes(x.resetRoof))
      return act(()=>{ delete P.outside?.roof_sides?.[x.resetRoof]; if(P.outside?.roof_sides&&!Object.keys(P.outside.roof_sides).length)delete P.outside.roof_sides; if(P.outside&&!Object.keys(P.outside).length)delete P.outside; });
    if (x.resetGround!==undefined && sel?.t==="room" && o.out)
      return act(()=>{delete o.ground_colour;if(o.floor)delete o.floor.colour;});
    if (x.resetItem!==undefined && sel?.t==="item" && paintableItem(o.kind))
      return act(()=>{delete o.colour;});
    if (x.joinSection) return joinIndoor(o,byId(x.joinSection));
    if (x.mode) {
      finderOpen=false;catalogueReturnMode=null;
      mode = x.mode;
      sel = null;
      swap = false;
      panel();
      return draw();
    }
    if (x.f) {
      finderOpen=false;catalogueReturnMode=null;
      f = +x.f;
      angleTarget=null;sel = null;
      swap = false;
      fit = true;
      panel();
      return draw();
    }
    if (x.n) {
      const [k, d] = x.n.split(":"),
        v = k === "up" ? yardUp(o) : k === "floor" || k === "walls" ? o[k].size || 1 : k === "north" ? P.north : k === "tilt" ? (o.tilt ?? lookDown(o)) : isCamera(o) ? o[k] : k === "o" ? o.w : k === "w" ? o.r[2] - o.r[0] : o.r[3] - o.r[1];
      mark();
      setNum(k, k === "wide" || k === "wide2" || k === "north" ? v + d * 5 : ["tilt", "aim", "tilt2", "aim2"].includes(k) ? v + d * 2 : Math.round((v + d * (k === "far" ? 0.5 : 0.1)) * 20) / 20);
      commit();
      if(stepPicking||fencePicking) {panel();return draw();}
      const i = q$(`[data-v=${k}]`);
      if (k === "north") {
        panel();
        return draw();
      }
      if (k === "floor" || k === "walls") {
        i.value = m2(o[k].size);
        return;
      }
      if (k === "up") i.value = m2(o.up);
      else if (k === "o" || isCamera(o)) i.value = m2(k === "o" ? o.w : o[k]);
      else sizes();
      return draw();
    }
    if (x.photo) return photo(o, x.photo);
    if (x.hang)
      return act(() => {
        const c = centre(),
          r = here().sort((a, b) => Math.hypot(...middle(a.r).map((v, i) => v - c[i])) - Math.hypot(...middle(b.r).map((v, i) => v - c[i])))[0];
        light(x.hang, r, true);
        sel = { t: "lamp", id: x.hang };
      });
    if (x.fit)
      return act(() => {
        const c = blinds().find((q) => q.id === x.fit),
          w = bareWindow(c);
        w.blind = { curtain: "curtains", shutter: "shutters", shade: "roman" }[c.kind] || "roller";
        w.cover = c.id;
        f = host(w.room).f;
        sel = { t: "door", id: w.id };
      });
    if (x.watch)
      return act(() => {
        // on the nearest wall of the part of the plan in view, looking out from it; from there it is dragged into place
        const c = centre(),
          r = here().sort((a, b) => Math.hypot(...middle(a.r).map((v, i) => v - c[i])) - Math.hypot(...middle(b.r).map((v, i) => v - c[i])))[0];
        P.cameras.push({ ...stock.cameras.find((q) => q.id === x.watch), ...SIGHT, room: r.id, p: place(r, c), set: 1 });
        sel = { t: "camera", id: x.watch };
      });
    if (x.e==="catalogue-clear") return clearCatalogue();
    if (x.e==="catalogue-back") {
      if(catalogueReturnMode) mode=catalogueReturnMode;
      catalogueReturnMode=null; sel=null; panel(); draw();
      q$("[data-catalogue-category]")?.focus({preventScroll:true});
      return;
    }
    if (x.add)
      return act(() => {
        if (Object.hasOwn(FURNITURE, x.add)) {
          const from=mode;
          if (another(x.add,FURNITURE[x.add][1],FURNITURE[x.add][2])) {
            catalogueReturnMode=from; mode="furniture";
          }
          return;
        }
        const [k, n, w, d] = ADD.find((a) => a[0] === x.add),
          r = k === "pool" ? thingSpot(w,d,true,true,k) : (k === "steps" && stepSpot(w, d)) || thingSpot(w, d, k !== "stairs" && here().some((q) => q.out)),
          id = "x" + uid();
        if (!r) { state = "The item needs a clear space within the selected room or level."; tell(); return; }
        if (k === "stairs") {
          P.stairs.push({ id, f, r, up: "N" });
          sel = { t: "stairs", id };
        } else {
          P.items.push({ id, name: n, kind: k, f, r, ...(k==="pool"&&{pool_shape:"rectangle",pool_style:"in_ground"}) });
          sel = { t: "item", id };
        }
      });
    ({
      save: keep,
      leave,
      undo: () => step(undo, redo),
      redo: () => step(redo, undo),
      noswap: () => {
        swap = false;
        panel();
      },
      swap: () => {
        swap = true;
        panel();
      },
      fit: () => {
        fit = true;
        draw();
      },
      reset: () => {
        act(() => {
          const { north } = P; // a new plan of the same house: it still faces the same way
          P = load(null);
          if (Number.isFinite(north)) P.north = north;
          sel = null;
          f = 0;
          fit = true;
        });
        floors();
        panel();
      },
      up: () => {
        act(() => {
          const all = P.rooms.filter((r) => !r.out).map((r) => r.r),
            x = Math.min(...all.map((r) => r[0])),
            z = Math.min(...all.map((r) => r[1]));
          P.floors.push({ id: "f" + uid(), name: "Upstairs" });
          f = P.floors.length - 1;
          fit = true;
          P.rooms.push({ id: "n" + uid(), name: "New room", f, r: boxAt(x, z, 4, 4), kind: "plain" });
        });
        floors();
        panel();
      },
      down: () => {
        act(() => {
          const gone = new Set(P.rooms.filter((r) => r.f === f).map((r) => r.id));
          P.rooms = P.rooms.filter((r) => !gone.has(r.id));
          for (const k of ["stairs", "items"]) P[k] = P[k].filter((q) => q.f !== f);
          if (P.roofs) P.roofs = P.roofs.filter((q) => q.f !== f);
          P.openings = P.openings.filter((q) => host(q.room));
          P.floors.splice(f, 1);
          for (const q of [...P.rooms, ...P.stairs, ...P.items, ...(P.roofs || [])]) if (q.f > f) q.f--;
          for (const d of [...P.lamps, ...P.things, ...P.cameras])
            if (d.also) settleLight(d, dotsOf(d).filter((q) => !gone.has(q.room)));
            else if (gone.has(d.room)) delete d.set;
          f = Math.max(0, f - 1);
          fit = true;
          rehome();
        });
        floors();
        panel();
      },
      copy: async () => {
        const box = q$("textarea");
        box.select();
        try {
          await navigator.clipboard.writeText(box.value);
        } catch {
          root.ownerDocument.execCommand("copy");
        }
        b.textContent = "Copied";
      },
      paste: () => {
        let next;
        try {
          next = load(JSON.parse(q$("textarea").value));
          if (!usable(next)) throw 0;
        } catch {
          state = "That isn’t a house layout.";
          return tell();
        }
        act(() => {
          P = next;
          f = 0;
          sel = null;
          fit = true;
        });
        floors();
        panel();
      },
      "precise-level": () => preciseLevel(o),
      "preview-inset": () => insetLevel(o,true),
      "add-inset": () => insetLevel(o,false),
      part: () => {
        act(() => { if (!addPart(o)) state = "That isn’t a house layout."; });
      },
      dropcorner: () => {
        const points = cornersOf(o);
        if (chosenCorner?.id !== o.id || points.length <= 3) return;
        points.splice(chosenCorner.index,1);
        act(() => {
          if (!reform(o,tidied(points),standingOn(o))) state = "That isn’t a house layout.";
          chosenCorner = null;
        });
      },
      corners: () => {
        cornerRoom = cornerRoom === o.id ? null : o.id;
        panel();
        draw();
      },
      splitx: () => splitIndoor(o, 0),
      splitz: () => splitIndoor(o, 1),
      roompart: () => {
        const spot = roomPartSpot(o);
        if (!spot || P.rooms.length >= 60) return;
        addRoomPart(o,spot);
      },
      "preview-corner": () => preciseGardenCorner(o,true),
      "apply-corner": () => preciseGardenCorner(o,false),
      "preview-roomedge": () => preciseRoomEdge(o,true),
      "apply-roomedge": () => preciseRoomEdge(o,false),
      "preview-roompart": () => preciseRoomPart(o,true),
      "add-roompart": () => preciseRoomPart(o,false),
      "choose-step": () => { const top=q$("#e-panel").scrollTop;fencePicking=null;stepPicking={id:o.id,choices:[],index:null};panel();q$("#e-panel").scrollTop=top;draw(); },
      "choose-step-edit": () => { const top=q$("#e-panel").scrollTop;stepPicking={id:o.id,editing:true,choices:[],index:null};panel();q$("#e-panel").scrollTop=top;draw(); },
      "cancel-step": () => {stepPicking=null;panel();draw();},
      "place-step": placeStep,
      "preview-measured-step": () => preciseStep(true),
      "place-measured-step": () => preciseStep(false),
      "choose-fence": () => { const top=q$("#e-panel").scrollTop;stepPicking=null;fencePicking={id:o.id,kind:"metalrail",choices:[],index:null};panel();q$("#e-panel").scrollTop=top;draw(); },
      "cancel-fence": () => {fencePicking=null;panel();draw();},
      "place-fence": () => placeFence(),
      "preview-measured-fence": () => placeFence(true,true),
      "place-measured-fence": () => placeFence(true),
      steps: () =>
        act(() => {
          const id = "x" + uid();
          P.items.push({ id, name: "Steps", kind: "steps", f, r: stepSpot(1, 0.75) || thingSpot(1, 0.75, true) });
          mode = "things";
          sel = { t: "item", id };
        }),
      square: () =>
        act(() => {
          const on = standingOn(o);
          delete o.shape;
          cornerRoom = null;
          chosenCorner = null;
          reform(o, cornersOf(o), on);
        }),
      "set-fence-height": () => setFenceHeight(o),
      "reset-fence-height": () => setFenceHeight(o,true),
      twist: () => act(() => turned(claim(o))),
      "preview-piece": () => placePiece(o,true),
      placepiece: () => placePiece(o),
      twin: () => act(() => another(o.kind, o.r[2] - o.r[0], o.r[3] - o.r[1], o.turn,o.height,itemPaint(o),o.tilt)),
      usual: () =>
        act(() => {
          const gone = furnitureIn(o);
          P.items = P.items.filter((q) => !gone.includes(q));
          delete o.own;
        }),
      turn: () =>
        act(() => {
          o.turn = ((o.turn || 0) + 1) % 4;
        }),
      spin: () =>
        act(() => {
          o.up = { N: "E", E: "S", S: "W", W: "N" }[o.up];
          reshape(o, o.r[3] - o.r[1], o.r[2] - o.r[0]);
        }),
      turnround: () =>
        act(() => {
          if (o.turned) delete o.turned;
          else o.turned = 1;
        }),
      room: () => {
        act(() => {
          const id = "n" + uid();
          P.rooms.push({ id, name: "New room", f, r: roomSpot(), kind: "plain" });
          fit = true;
          sel = { t: "room", id };
        });
        q$("[data-name]")?.select();
      },
      placeopening: () => preciseOpening(o),
      "preview-gate": () => preciseGardenGate(o,true),
      "apply-gate": () => preciseGardenGate(o,false),
      door: () => opening(1),
      window: () => opening(0),
      gate: () => {
        // in the fence furthest from the house, which is where a garden's gate usually is
        const r = here().filter((q) => q.out).sort((a, b) => size(b.r) - size(a.r))[0];
        if (!r) return opening(1, 1);
        const side = inFront(P, r) ? "N" : "S",
          far = r.r[2] - r.r[0],
          clear = (at) => !P.openings.some((o) => o.room === r.id && o.side === side && Math.abs(o.at - at) * far < (o.w + 1) / 2);
        added({ name: "Gate", room: r.id, side, at: [0.5, 0.3, 0.7, 0.15, 0.85].find(clear) ?? 0.5, w: 1, door: 1, gate: 1 });
      },
      sheddoor: () => {
        const c = centre(),
          r = P.items.filter((q) => q.f === f && q.kind === "shed").sort((a, b) => Math.hypot(middle(a.r)[0] - c[0], middle(a.r)[1] - c[1]) - Math.hypot(middle(b.r)[0] - c[0], middle(b.r)[1] - c[1]))[0];
        added({ name: "Shed door", room: r.id, side: r.r[2] - r.r[0] > r.r[3] - r.r[1] ? "S" : middle(r.r)[0] < 0 ? "E" : "W", at: 0.5, w: 0.8, door: 1 });
      },
      stand: () => {
        startMarking(o);
        panel();
        draw();
      },
      stood: () => {
        stopMarking();
        panel();
        draw();
      },
      unmark: () => {
        marking?.rows.pop();
        if (marking) marking.notice = null;
        panel();
        draw();
      },
      better: () => {
        const sum = marks(o) && advice(o);
        if (sum?.set) act(() => Object.assign(o, sum.set, { set: 1 }));
      },
      hide: () =>
        act(() => {
          show(o.id, false);
          sel = null;
        }),
      bin: () => {
        if (sel.t === "room") return removeRoom(o);
        act(() => {
          const k = { door: "openings", item: "items", stairs: "stairs", camera: "cameras" }[sel.t],
            gone = k === "items" ? claim(o) : o;
          P[k] = P[k].filter((q) => q !== gone);
          if (k === "items") P.openings = P.openings.filter((q) => host(q.room)); // a shed takes its door with it
          sel = null;
        });
      },
    })[x.e]?.();
  }
  /* another piece of furniture, in the first clear spot near the middle of the view. The room it lands in keeps what it has. */
  const another = (kind, w, d, turn, height, colour, tilt) => {
    const hung = turn === undefined && onWall(kind, w, d);
    if (hung) turn = hung.turn;
    const strict=NEW_DECOR.includes(kind), outdoor=OUTDOORS.includes(kind);
    const r = hung?.r || (SMALL.includes(kind) && onTop(kind, w, d)) || thingSpot(w, d, outdoor && (strict||here().some(q=>q.out)),strict,kind);
    if(!r){state="The item needs a clear space within the selected room or level.";tell();return false;}
    const room = here().find((q) => !q.out && within(q.r, middle(r))),
      defaults = room ? usual(room) : [],
      first = defaults[0];
    if(P.items.length+defaults.length>=400){state="Too many items";tell();return false;}
    if (first) claim(first);
    else if (room) room.own = 1;
    const id = "x" + uid();
    P.items.push({ id, kind, f, r, ...(turn && { turn }), ...(validFenceHeight(kind,height)&&height!==MODEL_HEIGHTS[kind]&&{height}), ...(paintableItem(kind)&&validPaint(colour)&&{colour}), ...(kind==="solar"&&Number.isFinite(tilt)&&tilt>=0&&tilt<=60&&{tilt}) });
    sel = { t: "item", id };
    return true;
  };
  const usable = (p) =>
    p.floors.length > 0 &&
    p.floors.length < 5 &&
    p.floors.every((q, i) => q.name && p.rooms.some((r) => r.f === i && !r.out)) &&
    [...p.rooms, ...p.stairs, ...p.items].every((q) => q.r?.length === 4 && q.r.every(Number.isFinite) && p.floors[q.f]) &&
    p.rooms.every((r) => !r.shape || validOutline(r.shape)) &&
    p.items.every((o) => (ADD.some(([k]) => k === o.kind) || isFurniture(o))&&(!Object.hasOwn(MODEL_HEIGHTS,o.kind)||o.height===undefined||validFenceHeight(o.kind,o.height))) &&
    p.openings.every((o) => hostOf(p, o.room) && "NESW".includes(o.side) && Number.isFinite(o.at + o.w));
  const added = (row) =>
    act(() => {
      const o = { id: "o" + uid(), ...row };
      o.w = Math.min(o.w, +((i) => host(o.room).r[i + 2] - host(o.room).r[i] - 0.1)("NS".includes(o.side) ? 0 : 1).toFixed(2));
      P.openings.push(o);
      fit = true;
      sel = { t: "door", id: o.id };
    });
  const opening = (door, gate) =>
    act(() => {
      const n = nearestWall(centre(), door ? 0.8 : 1.2,1e9,0,null);
      if (!n) return blockedOpening();
      const o = { id: "o" + uid(), name: gate ? "Gate" : door ? "Door" : "Window", room: n.room, side: n.side, at: n.at, w: door ? 0.8 : 1.2, ...(door && { door }), ...(gate && { gate }) };
      P.openings.push(o);
      settleDoor(o);
      sel = { t: "door", id: o.id };
    });
  function typed(e) {
    const x = e.target,
      o = find(sel);
    if(x.dataset.findQuery!==undefined&&finderOpen){
      finderQuery=x.value;finderLimit=60;refreshFinder();return;
    }
    if(x.dataset.catalogueQuery!==undefined&&catalogueState[mode]){
      const state=catalogueState[mode];
      if(!state.query&&x.value){state.previous=state.category;state.category="all";}
      state.query=x.value;
      if(!state.query)state.category=state.previous;
      refreshCatalogue();return;
    }
    if(["pieceRoom","pieceX","pieceZ","pieceW","pieceD"].some(k=>x.dataset[k]!==undefined)) {
      if(piecePreview){piecePreview=null;draw();}
      // A new room selection is handled by chosen() below to set its centre.
      if(x.dataset.pieceRoom===undefined)return;
    }
    if(x.dataset.measuredFence!==undefined){if(fencePicking?.measured){clearMeasuredFence();draw();}return;}
    if (x.dataset.measuredStep!==undefined) {if(stepPicking?.measured){stepPicking.measured=null;draw();}return;}
    if (x.dataset.gardenGate!==undefined) {if(gardenGatePreview){gardenGatePreview=null;draw();}return;}
    if (x.dataset.gardenCorner!==undefined) {if(gardenCornerPreview){gardenCornerPreview=null;draw();}return;}
    if (x.dataset.roompart!==undefined) {if(roomPartPreview){roomPartPreview=null;draw();}return;}
    if (x.dataset.inset!==undefined) { if(insetPreview){insetPreview=null;draw();} return; }
    if (x.dataset.floor !== undefined) {
      mark();
      P.floors[f].name = x.value.trim() || "Floor";
      return;
    }
    if (x.dataset.name !== undefined && o) {
      mark();
      o.name = x.value.trim() || "Unnamed";
      draw();
    }
  }
  function chosen(e) {
    const x = e.target,
      o = find(sel);
    if(x.dataset.catalogueCategory!==undefined&&catalogueState[mode]){
      const state=catalogueState[mode];
      state.category=state.previous=x.value;state.query="";
      q$("[data-catalogue-query]").value="";refreshCatalogue();return;
    }
    if(["pieceRoom","pieceX","pieceZ","pieceW","pieceD"].some(k=>x.dataset[k]!==undefined)) {
      if(piecePreview){piecePreview=null;draw();}
      // A new room selection is handled by chosen() below to set its centre.
      if(x.dataset.pieceRoom===undefined)return;
    }
    if(x.dataset.measuredFence!==undefined){if(fencePicking?.measured){clearMeasuredFence();draw();}return;}
    if (x.dataset.measuredStep!==undefined) {if(x.dataset.measuredStep==="transition")return chooseMeasuredStep(x.value);if(stepPicking?.measured){stepPicking.measured=null;draw();}return;}
    if (x.dataset.gardenGate!==undefined) {if(gardenGatePreview){gardenGatePreview=null;draw();}return;}
    if (x.dataset.gardenCorner!==undefined) {if(gardenCornerPreview){gardenCornerPreview=null;draw();}return;}
    if (x.dataset.roompart!==undefined) {if(roomPartPreview){roomPartPreview=null;draw();}return;}
    if (x.dataset.inset!==undefined) { if(insetPreview){insetPreview=null;draw();} return; }
    if (x.dataset.floor !== undefined) {
      commit();
      return (floors(), panel());
    }
    if (x.dataset.name !== undefined) {
      if (sel?.t === "room" && o) {
        if (o.kind === "plain" && !o.own) furnish(o, kindOf(o.name));
        rehome();
      }
      commit();
      panel();
      return draw();
    }
    if (x.dataset.v) {
      mark();
      setNum(x.dataset.v, parseFloat(x.value.replace(",", ".")));
      commit();
      panel();
      return draw();
    }
    if (x.dataset.show) {
      // the list stays where it is, so several can be ticked one after another
      mark();
      show(x.dataset.show, x.checked);
      commit();
      const n = q$("#e-hidden");
      n.hidden = !P.hidden.length;
      n.lastElementChild.textContent = P.hidden.length;
      return draw();
    }
    if (x.dataset.light !== undefined) {
      mark();
      light(x.dataset.light, byId(x.dataset.in), x.checked);
      if (sel?.k) sel = { t: "lamp", id: sel.id }; // back to its own place
      commit();
      const top = q$("#e-panel").scrollTop,
        again = [x.dataset.light, x.dataset.in];
      panel();
      q$("#e-panel").scrollTop = top; // several can be ticked one after another
      [...el.querySelectorAll("[data-light]")].find((q) => q.dataset.light === again[0] && q.dataset.in === again[1])?.focus({ preventScroll: true });
      return draw();
    }
    if (x.dataset.rule) {
      const id = x.dataset.of,
        rows = new Set(P[x.dataset.rule] || (x.dataset.rule === "guests" ? P.lamps.map((l) => l.id) : []));
      mark();
      rows[x.checked ? "add" : "delete"](id);
      P[x.dataset.rule] = [...rows];
      return commit();
    }
    if (sel?.t==="stairs" && x.dataset.stairFinish!==undefined)
      return act(()=>{
        if(!x.value)delete o.finish;
        else if(Object.hasOwn(STAIR_FINISH_COLOURS,x.value)&&stairFinish(o)?.is!==x.value)
          o.finish={is:x.value,colour:STAIR_FINISH_COLOURS[x.value]};
      });
    if (sel?.t==="stairs" && x.dataset.stairColour!==undefined && stairFinish(o) && validPaint(x.value))
      return act(()=>{o.finish={is:stairFinish(o).is,colour:x.value};});
    if (x.dataset.shade !== undefined) {
      mark();
      o.shade = x.value;
      return commit();
    }
    if(sel?.t==="room" && !o.out){
      if(x.dataset.interiorSide!==undefined && insideSides(o).includes(x.value)){
        interiorChoice=x.value;const top=q$("#e-panel").scrollTop;panel();q$("#e-panel").scrollTop=top;return;
      }
      if(x.dataset.wallFinish && insideSides(o).includes(x.dataset.wallFinish)){
        const side=x.dataset.wallFinish;
        if(x.value && !LOOKS.walls.some(([k])=>k===x.value&&k!=="photo"))return;
        return finishAct(()=>{if(x.value)o.wall_sides={...o.wall_sides,[side]:{is:x.value}};
          else {delete o.wall_sides?.[side];if(o.wall_sides&&!Object.keys(o.wall_sides).length)delete o.wall_sides;}});
      }
      const side=x.dataset.sidePaint||x.dataset.sideAccent, look=o.wall_sides?.[side];
      if(look && insideSides(o).includes(side)&&validPaint(x.value)){
        if(x.dataset.sidePaint)return finishAct(()=>{look.colour=x.value;});
        if(x.dataset.sideAccent&&WALL_ACCENTS[look.is])return finishAct(()=>{look.accent=x.value;});
      }
      if(x.dataset.wallAccent!==undefined && !o.of && WALL_ACCENTS[o.walls?.is] && validPaint(x.value))
        return finishAct(()=>{o.walls.accent=x.value;});
    }
    if (x.dataset.exteriorWall && sel?.t==="room" && !o.out && outsideSides(o).includes(x.dataset.exteriorWall) && validPaint(x.value))
      return act(()=>{o.exterior={...o.exterior,[x.dataset.exteriorWall]:x.value};});
    if (x.dataset.roofTint && ["N","S"].includes(x.dataset.roofTint) && validPaint(x.value))
      return act(()=>{P.outside={...P.outside,roof_sides:{...P.outside?.roof_sides,[x.dataset.roofTint]:x.value}};});
    if(sel?.t==="room"&&o.out&&x.dataset.slopeAxis!==undefined){
      if(!["","x","z"].includes(x.value))return;
      return act(()=>{if(!x.value)delete o.slope;else{o.up=yardUp(o);o.slope={axis:x.value,end:o.slope?.end??+clamp(o.up+(o.up>2.6?-.4:.4),-3,3).toFixed(2)};}});
    }
    if(sel?.t==="room"&&o.out&&x.dataset.slopeEnd!==undefined&&gardenSlope(o)){
      const number=Number(x.value);if(!x.value.trim()||!Number.isFinite(number)||number<-3||number>3)return panel();
      return act(()=>{o.slope={...o.slope,end:+number.toFixed(2)};});
    }
    if (x.dataset.groundTint!==undefined && sel?.t==="room" && o.out && validPaint(x.value))
      return act(()=>{o.ground_colour=x.value;});
    if (x.dataset.itemTint!==undefined && sel?.t==="item" && paintableItem(o.kind) && validPaint(x.value))
      return act(()=>{claim(o).colour=x.value;});
    if (x.dataset.paint) {
      mark();
      o[x.dataset.paint] = { ...o[x.dataset.paint], colour: x.value };
      commit();
      return draw();
    }
    if (x.dataset.cover)
      return act(() => {
        if (x.value) o[x.dataset.cover] = { is: x.value, ...(x.value === o[x.dataset.cover]?.is && o[x.dataset.cover]) };
        else delete o[x.dataset.cover];
      });
    if (x.dataset.itemTilt !== undefined && o?.kind==="solar") {
      const raw=x.value.trim(), tilt=Number(raw);
      if(raw&&(!Number.isFinite(tilt)||tilt<0||tilt>60)){state="Choose a solar panel tilt between 0 and 60 degrees.";return tell();}
      return act(()=>{const piece=claim(o);if(raw)piece.tilt=tilt;else delete piece.tilt;});
    }
    if (x.dataset.roofPanelTilt !== undefined && P.outside?.solar?.side) {
      const tilt=Number(x.value);
      if(!Number.isFinite(tilt)||tilt<0||tilt>30){state="Choose a roof panel tilt between 0 and 30 degrees.";return tell();}
      return act(()=>{if(tilt)P.outside.solar.tilt=tilt;else delete P.outside.solar.tilt;});
    }
    if (x.dataset.solar !== undefined)
      return act(() => {
        P.outside = { ...P.outside, solar: { ...P.outside?.solar, side: x.value } };
        if (!x.value) delete P.outside.solar;
        if (!Object.keys(P.outside).length) delete P.outside;
      });
    if (x.dataset.coat)
      return act(() => {
        const part = x.dataset.coat,
          { [part]: was, ...rest } = P.outside || {};
        P.outside = rest;
        if (part === "walls" ? x.value : x.checked) P.outside[part] = part === "walls" ? { is: x.value, colour: COLOURS.outside[x.value] } : { colour: was?.colour || COLOURS.outside[part] };
        if (!Object.keys(P.outside).length) delete P.outside;
      });
    if (x.dataset.brush) {
      mark();
      P.outside = { ...P.outside, [x.dataset.brush]: { ...P.outside[x.dataset.brush], colour: x.value } };
      return commit();
    }
    if(x.dataset.pieceRoom!==undefined) {
      const r=byId(x.value);
      if(r&&precisePieceRooms(o).includes(r)) {
        q$("[data-piece-x]").value=+((r.r[2]-r.r[0])/2).toFixed(3);
        q$("[data-piece-z]").value=+((r.r[3]-r.r[1])/2).toFixed(3);
      }
      return;
    }
    if(x.dataset.fenceKind!==undefined) {
      if(!fencePicking||!FENCE_KINDS.includes(x.value)) return;
      const top=q$("#e-panel").scrollTop;
      fencePicking.kind=x.value;panel();q$("#e-panel").scrollTop=top;return draw();
    }
    if(x.dataset.fenceChoice!==undefined) {
      if(!fencePicking) return;
      fencePicking.index=x.value===""?null:+x.value;fencePicking.measured=null;
      const choice=fencePicking.choices[fencePicking.index],distance=q$('[data-measured-fence="distance"]'),length=q$('[data-measured-fence="length"]');
      q$("[data-e=place-fence]").disabled=!choice;
      for(const input of [distance,length,q$("[data-e=preview-measured-fence]"),q$("[data-e=place-measured-fence]")])input.disabled=!choice;
      if(choice){
        const axis=choice.turn<2?0:1,total=choice.r[axis+2]-choice.r[axis];
        distance.value=+(total/2).toFixed(3);length.value=+Math.max(.6,Math.min(1.8,total-.01)).toFixed(3);
      }
      return draw();
    }
    if (x.dataset.stepChoice !== undefined) {
      if(!stepPicking) return;
      stepPicking.index=x.value===""?null:+x.value;stepPicking.transition=null;stepPicking.measured=null;
      const measured=q$('[data-measured-step="transition"]');if(measured)measured.value="";
      q$("[data-e=place-step]").disabled=!stepPicking.choices[stepPicking.index];
      return draw();
    }
    if (x.dataset.levelHost !== undefined) {
      const r=byId(x.value);
      if (r?.out && r.f===f && base(r)===base(o)) { sel={t:"room",id:r.id}; panel(); draw(); }
      return;
    }
    if (x.dataset.s === "follow") {
      follow = x.checked;
      return;
    }
    if (x.dataset.s === "north")
      return act(() => {
        if (x.value) P.north = +x.value;
        else delete P.north;
      });
    if (!o || !x.dataset.s) return;
    act(() => {
      if (x.dataset.s === "fence") {
        if (x.checked) delete base(o).unfenced;
        else base(o).unfenced = 1;
        return;
      }
      if (sel.t === "item" && o.kind === "pool" && ["pool_shape","pool_style"].includes(x.dataset.s)) {
        if ((x.dataset.s==="pool_shape"?["rectangle","oval"]:["in_ground","above_ground"]).includes(x.value)) o[x.dataset.s]=x.value;
        return;
      }
      if (x.dataset.s === "power_sensor" || x.dataset.s === "active_watts") {
        const q = claim(o);
        if (x.dataset.s === "power_sensor") {
          if (x.value) { q.power_sensor = x.value; q.active_watts ??= 5; }
          else { delete q.power_sensor; delete q.active_watts; }
        } else if (x.value.trim() && Number.isFinite(+x.value) && +x.value >= 0 && +x.value <= 1000000) q.active_watts = +x.value;
        return;
      }
      if (x.dataset.s === "device" || x.dataset.s === "start") {
        const q = claim(o);
        if (x.dataset.s === "start") {
          if (x.value) q.start = x.value;
          else delete q.start;
          return;
        }
        delete q.device;
        delete q.undevice;
        if (x.value === "none") q.undevice = 1;
        else if (x.value) q.device = x.value;
        return;
      }
      if (x.dataset.s === "kind") {
        const gone = furnitureIn(o); // another kind of room starts again with its usual furniture
        P.items = P.items.filter((q) => !gone.includes(q));
        delete o.own;
        furnish(o, x.value);
      }
      if (x.dataset.s === "area") {
        for (const q of P.rooms) if (x.value && q.area === x.value) q.area = "";
        o.area = x.value;
        rehome();
        return;
      }
      if (x.dataset.s === "sensor") {
        for (const q of P.openings) if (q.sensor === x.value) delete q.sensor;
        delete o.auto;
        delete o.unwired;
        delete o.sensor;
        if (x.value === "none") o.unwired = 1;
        else if (x.value) o.sensor = x.value;
        settleDoor(o);
        return;
      }
      if (x.dataset.s === "bend" || x.dataset.s === "rail") {
        if (x.value) o[x.dataset.s] = x.value;
        else delete o[x.dataset.s];
        if (x.dataset.s === "bend") delete o.turned;
        return;
      }
      if (x.dataset.s === "lenses") {
        for (const k of ["lenses", "aim2", "wide2", "tilt2"]) delete o[k];
        if (x.value) Object.assign(o, { lenses: x.value, aim2: (o.aim + o.wide) % 360, wide2: Math.min(180, o.wide), tilt2: o.tilt ?? lookDown(o), set: 1 }); // beside the first until it is turned
      }
      if (x.dataset.s === "blind") {
        if (x.value) o.blind = x.value;
        else for (const k of ["blind", "shade", "cover", "coverAuto", "uncover"]) delete o[k];
        return;
      }
      if (x.dataset.s === "cover") {
        for (const q of P.openings) if (q.cover === x.value) for (const k of ["cover", "coverAuto"]) delete q[k];
        for (const k of ["cover", "coverAuto", "uncover"]) delete o[k];
        if (x.value === "none") o.uncover = 1;
        else if (x.value) o.cover = x.value;
        return;
      }
      if (x.dataset.s === "door") {
        const [, , wide] = DOORS.find(([k]) => k === x.value) || [];
        if (wide && !isLow(host(o.room))) {
          const fit=styleOpeningFit(P,host(o.room),o,wide);
          if(!fit) return blockedOpening();
          o.w=fit.width; o.at=fit.at;
        }
        o.door = x.value === "window" ? 0 : 1;
        if (wide) {
          o.style = x.value;
          if(isLow(host(o.room))) setNum("o", Math.max(o.w, wide));
        } else delete o.style;
        if (x.value === "window") delete o.gate;
        else o.gate = x.value === "gate" ? 1 : 0;
        if (!o.gate && !host(o.room).out) delete o.gate; // only a fence needs to be told that it is a door
        settleDoor(o);
      }
      if (x.dataset.s === "leg") {
        const leg = +x.value,
          pair = flightsOf(P.stairs).filter((q) => q.leg),
          i = pair.findIndex((q) => q.whole === o),
          other = pair[i % 2 ? i - 1 : i + 1].whole;
        o.leg = leg;
        other.leg = 3 - leg;
        return;
      }
      if (x.dataset.s === "of") {
        if (x.value && o.out) {
          for (const k of P.rooms) if (k.of === o.id) k.of = x.value;
          o.of = x.value;
        } else if (x.value) {
          for (const k of P.rooms) if (k.of === o.id) k.of = x.value;
          o.of = x.value;
          delete o.out;
        } else {
          delete o.of;
          if (P.rooms.some((r) => r !== o && r.name === o.name)) o.name += " 2";
        }
      }
    });
  }
  const furnish = (o, k) => {
    if (!!o.out !== (k === "garden")) {
      // indoors there is no shape or height, and a floor isn't ground
      for (const r of [o, ...P.rooms.filter((q) => q.of === o.id)]) {
        for (const key of ["shape", "up", "slope", "floor", "walls", "exterior", "ground_colour", "unfenced", "wall_sides"]) delete r[key];
        if (k === "garden") r.out = 1;
        else delete r.out;
      }
    }
    o.kind = k;
    if (k === "garden") o.out = 1;
    else delete o.out;
  };

  on = true;
  P = load(saved);
  kept = saved ? JSON.stringify(planOf(P)) : first;
  el.innerHTML = `<header><div class="top"><h2>Edit house layout</h2><span id="e-state" role="status"></span><button type="button" data-e="leave" class="ghost">Close</button><button type="button" data-e="save" class="go" disabled>Save</button></div><div class="bar"><div class="seg" id="e-floors"></div><button data-e="fit" class="ic" aria-label="Show the whole floor" hidden>${picture("fit")}</button><button type="button" data-e="find-layout" class="ic" aria-label="Find in layout" aria-controls="e-panel" aria-expanded="false"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m14.5 14.5 5 5"/></svg></button><button data-e="undo" class="ic" aria-label="Undo">${picture("undo")}</button><button data-e="redo" class="ic" aria-label="Redo">${picture("redo")}</button></div></header><div class="seg modes">${MODES.map(([k, n]) => `<button data-mode="${k}">${n}</button>`).join("")}</div><svg class="board" role="img" aria-label="Edit house layout"></svg><div id="e-panel" tabindex="-1"></div>`;
  const areaNames = new Map(areas);
  const picker = entityPicker(el, (id) => areaNames.get(areaIdOf(hass, id)) || "");
  const v = q$("svg.board");
  v.onpointerdown = e=>{if(finderOpen){toggleFinder(false);return;}start(e);};
  v.onpointermove = move;
  v.onpointerup = v.onpointercancel = end;
  v.onwheel = (e) => {
    e.preventDefault();
    const b = v.getBoundingClientRect(),
      p = [e.clientX - b.left, e.clientY - b.top],
      n = clamp(s * Math.exp(-e.deltaY * 0.0015), 18, 260),
      k = n / s;
    ox = p[0] - (p[0] - ox) * k;
    oy = p[1] - (p[1] - oy) * k;
    s = n;
    fit = false;
    draw();
  };
  // Chromium can suppress the compatibility click for a genuine, fast
  // toolbar tap just after a board drag. Undo/redo are safe, local edits;
  // recognise a complete unmoved touch tap on the same enabled button.
  // Keyboard and mouse still use the normal click handler.
  const historyButton = e=>e.target.closest('button[data-e="undo"],button[data-e="redo"]');
  let historyTouch=null, historyClick=null;
  el.addEventListener("pointerdown",e=>{
    if(e.pointerType!=="touch"){historyClick=null;return;}
    if(!e.isPrimary){if(historyTouch)historyTouch.moved=true;return;}
    const b=historyButton(e);
    historyTouch=b&&!b.disabled?{b,id:e.pointerId,x:e.clientX,y:e.clientY,moved:false}:null;
  });
  const movedHistory=e=>historyTouch?.id===e.pointerId&&Math.hypot(e.clientX-historyTouch.x,e.clientY-historyTouch.y)>10;
  el.addEventListener("pointermove",e=>{if(movedHistory(e))historyTouch.moved=true;});
  el.addEventListener("pointercancel",e=>{if(historyTouch?.id===e.pointerId)historyTouch=null;});
  el.addEventListener("pointerup",e=>{
    if(historyTouch?.id!==e.pointerId)return;
    const tap=historyTouch, moved=tap.moved||movedHistory(e);
    historyTouch=null;
    const box=tap.b.getBoundingClientRect(),inside=e.clientX>=box.left&&e.clientX<=box.right&&e.clientY>=box.top&&e.clientY<=box.bottom;
    // Keep the compatibility click, if one arrives, from performing the
    // same action twice. Also reject any click following a moved tap.
    historyClick={b:tap.b,until:performance.now()+800};
    if(!moved&&inside&&historyButton(e)===tap.b&&!tap.b.disabled)press(e);
  });
  el.onclick = e=>{
    if(historyClick&&performance.now()<=historyClick.until&&historyButton(e)===historyClick.b&&
      (e.pointerType==="touch"||e.sourceCapabilities?.firesTouchEvents||(!e.pointerType&&e.detail>0))){
      historyClick=null;return;
    }
    press(e);
  };
  el.oninput = typed;
  el.onchange = chosen;
  el.addEventListener(
    "toggle",
    (e) => {
      if (!e.target.isConnected) return;
      if (e.target.matches?.("details.show")) listed = e.target.open;
      if (e.target.matches?.("details.paint")) paintOpen = e.target.open;
      if (e.target.matches?.("details.looks")) looksOpen = e.target.open;
      if (e.target.matches?.("details.interior")) interiorOpen = e.target.open;
      if (e.target.matches?.("details.lit")) litOpen = e.target.open;
    },
    true,
  );
  el.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter" && e.target.tagName === "INPUT") e.target.blur();
    if(e.key==="Escape"&&finderOpen){e.preventDefault();toggleFinder(false);return;}
    if (e.key === "Escape" && e.target.matches?.("[data-catalogue-query]")) {e.preventDefault();clearCatalogue();return;}
    if (e.key === "Escape") leave();
  };
  const watch = new ResizeObserver(() => draw());
  watch.observe(v);
  floors();
  panel();
  draw();
  aid = aids({ el, hass, stock, history, editor: {
    plan: () => planOf(P),
    floor: () => f,
    middle: () => [(W / 2 - ox) / s, (V / 2 - oy) / s],
    redraw: () => draw(),
    open: (plan) => {   // a restore point: put on the plan as one step, so Undo goes back and Save keeps it
      mark();
      P = load(plan);
      f = Math.min(f, P.floors.length - 1);
      sel = null;
      fit = true;
      commit();
      floors(); panel(); draw();
    },
  } });
  draw();
  q$("[data-e=leave]").focus({ preventScroll: true });
  return { peek: () => ({ P, sel, s, ox, oy, f, state, undo: undo.length, plan: planOf(P) }) };
}

/* Opens it over Settings, full screen. Resolves with whether anything was saved. */
export async function openHouseEditor(hass, host) {
  const result = await hass.callWS({ type: "sentient/dashboard" });
  if (!result?.settings?.house) throw new Error("The house view is switched off.");
  await import("./sentient-dashboard-card.js"); // it knows which lights, plugs and sensors this house's dashboard shows
  const stock = inventory(hass, customElements.get("sentient-dashboard-card").profileFor(hass, result.settings));
  useFont();
  const outer = document.createElement("div"),
    root = outer.attachShadow({ mode: "open" }),
    el = document.createElement("div");
  outer.className = "house-editor";
  el.id = "edit";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.dataset.editing = "";   // the page isn't loaded again over it
  el.setAttribute("aria-label", "Edit house layout");
  root.innerHTML = `<style>${EDITOR_CSS}</style>`;
  root.append(el);
  (host || document.body).append(outer);
  return new Promise((resolve, reject) => {
    try {
      outer.editor = editor({
        el,
        root,
        hass,
        stock,
        saved: result.settings.house.plan,
        wants: (what) => result.settings.house[what] !== false,
        save: (plan) => hass.callWS({ type: "sentient/dashboard/save_house", revision: result.house_revision, plan }),
        history: () => hass.callWS({ type: "sentient/dashboard/house_history" }),
        done: (changed) => {
          outer.remove();
          resolve(changed);
        },
      });
    } catch (error) {
      outer.remove();
      return reject(error);
    }
    if (!/^en(-|$)/i.test(String(hass.locale?.language || hass.language || "en")))
      import("./sentient-i18n.js").then(
        (m) => m.attach(root, hass),
        () => {},
      );
  });
}
