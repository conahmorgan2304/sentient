import {diagonalPairs} from "./sentient-dashboard-house-polygons.js";
/* The house view's plan: which rooms there are, where they stand, and what Home Assistant has in each of them.
 *
 * Nothing about any one home is written here. A house nobody has drawn yet gets a plan made from Home Assistant's own
 * floors and areas; a layout drawn in Settings replaces it. Either way the lights, sensors and switches in each room come
 * from the areas as they are now, so moving a lamp to another room in Home Assistant moves it here too.
 *
 * Metres. x runs left to right, z from the front of the house (-) to the back (+). Shared by the view and the editor.
 */
import {settle, usual} from "./sentient-dashboard-house-furniture.js";
import {forgetGround, groundOf, cornersOf, rectOverlapsOutline, rectOverlapsPiece, sideAt} from "./sentient-dashboard-house-ground.js";
export const PARTS = ["floors", "rooms", "openings", "stairs", "items"];
const copy = (value) => JSON.parse(JSON.stringify(value));
const list = (value) => Array.isArray(value) ? value : [];
const plain = (text) => String(text || "").toLocaleLowerCase().replace(/[’']/g, "").trim();

/* ---------- What kind of room it is, from its icon or its name, and roughly how big one of those is ---------- */
const SIZE = {kitchen:14, dining:10, bath:6, none:6, bedroom:14, kids:11, living:20, study:9, garden:14, plain:10};
const BY_ICON = [
  [/silverware|fridge|stove|kettle|chef|countertop|toaster/, "kitchen"], [/table-(chair|furniture)/, "dining"],
  [/shower|toilet|bath|paper-roll/, "bath"], [/stairs|door|coat-rack|foot-print/, "none"],
  [/teddy|baby|human-child/, "kids"], [/bed/, "bedroom"], [/sofa|television|fireplace/, "living"],
  [/desk|laptop|monitor|briefcase|bookshelf/, "study"], [/tree|flower|grass|grill|fence|garage|car|pool|patio/, "garden"],
];
const BY_NAME = [
  [/kitchen|utility|küche|cuisine|cocina|cucina|keuken|kök|køkken|kjøkken|keittiö|kuchnia|cozinha|kuchyn|konyha|mutfak/, "kitchen"],
  [/dining|esszimmer|salle à manger|comedor|sala da pranzo|eetkamer/, "dining"],
  [/bath|shower|toilet|\bwc\b|en.?suite|badezimmer|salle de bain|baño|bagno|badkamer|badrum|łazienka|banheiro|banyo/, "bath"],
  [/hall|landing|corridor|stairs|porch|\bflur\b|couloir|pasillo|corridoio|ingresso|\bgang\b|korytarz|corredor/, "none"],
  [/child|kids|nursery|boys|girls|baby|kinder|enfant|niñ|bambin/, "kids"],
  [/bed|guest|schlaf|chambre|dormitorio|\bcamera\b|slaapkamer|sovrum|soverom|sypialnia|quarto/, "bedroom"],
  [/living|lounge|sitting|family|snug|wohnzimmer|salon|soggiorno|woonkamer|vardagsrum|\bstue\b|olohuone|sala\b/, "living"],
  [/study|office|büro|arbeitszimmer|bureau|oficina|ufficio|kantoor|kontor/, "study"],
  [/garden|patio|yard|balcony|drive|outside|outdoor|terrace|garten|jardin|jardín|giardino|tuin|trädgård|ogród|jardim|bahçe/, "garden"],
];
export function kindOf(name, icon = "") {
  const text = plain(name);
  return BY_NAME.find(([re]) => re.test(text))?.[1] || BY_ICON.find(([re]) => re.test(icon))?.[1] || "plain";
}

/* ---------- Walls: every room edge, joined where rooms share one ---------- */
export const partOf = (home, room) => room?.of ? home.rooms.find((r) => r.id === room.of) || room : room;
const same = (a, b) => (a.of || a.id) === (b.of || b.id);

export function wallsOf(home, floor) {
  const runs = new Map();
  for (const room of home.rooms) {
    if (room.f !== floor || room.out) continue;
    const [a, b, c, d] = room.r;
    for (const [along, at, from, to] of [["x", b, a, c], ["x", d, a, c], ["z", a, b, d], ["z", c, b, d]]) {
      const key = along + Math.round(at * 20);
      if (!runs.has(key)) runs.set(key, {along, at, list:[]});
      runs.get(key).list.push([from, to, room]);
    }
  }
  const walls = [];
  for (const run of runs.values()) {
    const points = [...new Set(run.list.flatMap(([from, to]) => [from, to]))].sort((a, b) => a - b);
    for (let i = 1; i < points.length; i++) {
      const [from, to] = [points[i - 1], points[i]];
      if (to - from < .04) continue;
      const rooms = run.list.filter(([a, b]) => a <= from + .01 && b >= to - .01).map((row) => row[2]);
      if (!rooms.length || rooms.length > 1 && same(rooms[0], rooms[1])) continue;   // two parts of one room: no wall between them
      walls.push({o:run.along, c:run.at, a:from, b:to, holes:[], outer:rooms.length === 1, rooms});
    }
  }
  return walls;
}

/* The exterior side of an actual wall run, using plan directions rather than
   the sun's compass heading. Shared walls are never exterior paint targets. */
// The room-facing side of a real wall run, including shared walls.
export function roomWallSide(wall, room) {
  if (!room || !wall.rooms.some(r=>r.id===room.id)) return null;
  const r=room.r;
  return wall.o==="x" ? (wall.c>(r[1]+r[3])/2?"S":"N") : (wall.c>(r[0]+r[2])/2?"E":"W");
}
export function exteriorSide(wall) {
  if (!wall.outer || wall.rooms.length !== 1) return null;
  const r = wall.rooms[0].r;
  return wall.o === "x" ? (wall.c > (r[1]+r[3])/2 ? "S" : "N") : (wall.c > (r[0]+r[2])/2 ? "E" : "W");
}

/* Actual wall runs that can host an opening, rather than nominal rectangle sides.
   In a joined room a side may contain open space, or several different wall runs. */
export function openingRuns(home, room, side, walls = wallsOf(home, room.f)) {
  const flat = "NS".includes(side), off = room.r[{N:1,E:2,S:3,W:0}[side]];
  return walls.filter((wall) => wall.o === (flat?"x":"z") && Math.abs(wall.c-off)<.03 && wall.rooms.some((r)=>r.id===room.id));
}

/* Precompute opening centres once during a drag, so a large house does not rescan
   every device and room for each possible wall segment. */
export function openingObstacles(home, floor, ignore, includeOutdoor=false) {
  const rooms=new Map(home.rooms.map((r)=>[r.id,r]));
  return home.openings.flatMap((o)=>{
    const host=rooms.get(o.room);
    if (o.id===ignore || !host || (host.out&&!includeOutdoor) || host.f!==floor) return [];
    const axis="NS".includes(o.side)?0:1, centre=host.r[axis]+o.at*(host.r[axis+2]-host.r[axis]),
      off=host.out?sideAt(host,o.side,centre):host.r[{N:1,E:2,S:3,W:0}[o.side]];
    return [{axis,off,centre,width:o.w,...(host.out&&{out:true})}];
  });
}

/* A new joined section can consume the wall supporting an existing opening,
   or split a neighbouring wall into runs too short to carry it. Compare all
   candidate edges with the physical opening spans (including adjacent hosts).
   Match the wall grouping tolerance and retain the usual 5cm clearance. */
export function roomPartClear(rect, obstacles) {
  return !obstacles.some(({axis,off,centre,width,out})=>{
    const matches=(edge)=>Math.abs(edge-off)<.03||Math.round(edge*20)===Math.round(off*20);
    const overlaps=out?rect[1-axis]<off+.05&&rect[3-axis]>off-.05:matches(rect[1-axis])||matches(rect[3-axis]);
    return overlaps&&rect[axis]<centre+width/2+.05-1e-8&&rect[axis+2]>centre-width/2-.05+1e-8;
  });
}

/* Exact measured section on one selected wall, with an offset from its
   left/front end. The existing rectangle representation keeps the shared
   seam open. Never cover another mapped room, garden, opening or fitting. */
export function measuredRoomPart(home,room,side,offset,width,depth) {
  if(!room||room.out||!home.rooms.includes(room)||home.rooms.length>=60||!["N","E","S","W"].includes(side)
      ||![offset,width,depth].every(Number.isFinite)||offset<0||width<.6||depth<.6||width>20||depth>20)return null;
  const flat="NS".includes(side),axis=flat?0:1,edge=room.r[{N:1,E:2,S:3,W:0}[side]],direction="NW".includes(side)?-1:1;
  if(offset+width>room.r[axis+2]-room.r[axis]+1e-8)return null;
  const along=room.r[axis]+offset,outer=Math.min(edge,edge+direction*depth),
    r=(flat?[along,outer,along+width,outer+depth]:[outer,along,outer+depth,along+width]).map(v=>+v.toFixed(4));
  // Match the saved precision at the seam, including plans saved before the
  // editor adopted three-decimal dimensions.
  if(r.some(v=>Math.abs(v)>200)||r[2]-r[0]<.6-1e-8||r[3]-r[1]<.6-1e-8
      ||r[axis]<room.r[axis]-1e-8||r[axis+2]>room.r[axis+2]+1e-8)return null;
  const sameFloor=q=>q.f===room.f;
  if(home.rooms.some(q=>q!==room&&sameFloor(q)&&rectOverlapsOutline(r,cornersOf(q)))
      ||[...home.stairs,...home.items].some(q=>sameFloor(q)&&rectOverlapsPiece(r,q))
      ||!roomPartClear(r,openingObstacles(home,room.f,undefined,true)))return null;
  return r;
}

/* Move exactly one edge of an existing joined child section, without
   dragging its neighbours along. All physical fittings must remain supported;
   a fitting on the moving wall, overlapping mapped area or disconnected part
   is refused rather than silently moved. Preview and apply share this check. */
export function measuredRoomEdge(home,room,side,delta) {
  if(!room?.of||room.out||room.shape||room.kind!=="none"||!home.rooms.includes(room)
      ||!["N","E","S","W"].includes(side)||!Number.isFinite(delta)||Math.abs(delta)>20||!delta)return null;
  const main=partOf(home,room);
  if(main===room||main.out||main.f!==room.f)return null;
  const i={N:1,E:2,S:3,W:0}[side],axis=i%2,old=room.r,r=[...old];
  r[i]=+(old[i]+(i<2?-delta:delta)).toFixed(4);
  if(r[i]===old[i]||r.some(v=>Math.abs(v)>200)||r[2]-r[0]<.6-1e-8||r[3]-r[1]<.6-1e-8||r[2]-r[0]>20||r[3]-r[1]>20)return null;
  const strip=[...old];strip[axis]=Math.min(r[i],old[i]);strip[axis+2]=Math.max(r[i],old[i]);
  const sameFloor=q=>q.f===room.f;
  if(home.rooms.some(q=>q!==room&&sameFloor(q)&&rectOverlapsOutline(r,cornersOf(q)))
      ||[...home.stairs,...home.items].some(q=>sameFloor(q)&&rectOverlapsPiece(strip,q))
      ||!roomPartClear(strip,openingObstacles(home,room.f,undefined,true)))return null;
  const revised={...room,r},rooms=home.rooms.map(q=>q===room?revised:q),next={...home,rooms},
    family=rooms.filter(q=>sameFloor(q)&&same(q,revised)&&!q.out),seen=new Set([main.id]);
  const touches=(a,b)=>[0,1].some(k=>{
    const lo=Math.min(a.r[k+2],b.r[k+2])-Math.max(a.r[k],b.r[k]);
    const sameWall=(u,v)=>Math.abs(u-v)<.03&&Math.round(u*20)===Math.round(v*20);
    return lo>.04&&(sameWall(a.r[1-k],b.r[3-k])||sameWall(a.r[3-k],b.r[1-k]));
  });
  for(let changed=true;changed;){
    changed=false;
    for(const q of family)if(!seen.has(q.id)&&family.some(other=>seen.has(other.id)&&touches(q,other))){seen.add(q.id);changed=true;}
  }
  if(family.some(q=>!seen.has(q.id)))return null;
  const oldWalls=wallsOf(home,room.f),newWalls=wallsOf(next,room.f),openings=[],dots=[];
  for(const o of home.openings){
    const host=home.rooms.find(q=>q.id===o.room);
    if(!host||host.out||!sameFloor(host))continue;
    const along="NS".includes(o.side)?0:1,centre=host.r[along]+o.at*(host.r[along+2]-host.r[along]);
    const supports=(plan,h,walls,m)=>openingRuns(plan,h,o.side,walls).some(w=>w.a<=m-o.w/2+1e-7&&w.b>=m+o.w/2-1e-7);
    const moved=host===room,newHost=moved?revised:host;
    if(moved&&o.side===side)return null;
    const at=moved&&along===axis?+((centre-r[along])/(r[along+2]-r[along])).toFixed(4):o.at,
      point=newHost.r[along]+at*(newHost.r[along+2]-newHost.r[along]);
    if(moved&&(at<0||at>1)||((moved||supports(home,host,oldWalls,centre))&&!supports(next,newHost,newWalls,point)))return null;
    if(moved&&at!==o.at)openings.push({o,at});
  }
  const live=[...(home.lamps||[]),...(home.things||[]),...(home.cameras||[])];
  for(const root of [...live,...Object.values(home.stash||{})])for(const d of [root,...(root.also||[])]){
    if(d.room!==room.id)continue;
    const point=old[axis]+d.p[axis]*(old[axis+2]-old[axis]);
    // A point on the moving wall is left untouched, not detached into the
    // interior. Nor may a contraction strand a point outside the section.
    if(Math.abs(point-old[i])<.03||point<r[axis]-1e-8||point>r[axis+2]+1e-8)return null;
    const p=d.p.map((v,k)=>k===axis?+((point-r[k])/(r[k+2]-r[k])).toFixed(4):v);
    dots.push({root,d,p,live:live.includes(root)});
  }
  return {r,openings,dots};
}
export function applyMeasuredRoomEdge(home,room,side,delta) {
  const edit=measuredRoomEdge(home,room,side,delta);
  if(!edit)return false;
  room.r=edit.r;
  for(const {o,at} of edit.openings)o.at=at;
  for(const {root,d,p,live} of edit.dots){d.p=p;if(live)root.set=1;}
  return true;
}

/* A measured outdoor gate uses a complete straight run of the fence that the
   house actually draws. No new diagonal or height-transition representation:
   reject unsupported spans and let the user deliberately choose a clear one. */
export function measuredGardenGate(home,opening,distance,width) {
  const host=home.rooms.find(q=>q.id===opening?.room);
  if(!host?.out||!isGate(opening,host)||!home.openings.includes(opening)
      ||!["N","E","S","W"].includes(opening.side)||![distance,width].every(Number.isFinite)||width<.4||width>5)return null;
  forgetGround(home); // The editor may have changed a level since preview.
  const side=opening.side,axis="NS".includes(side)?0:1,len=host.r[axis+2]-host.r[axis],
    at=+(distance/len).toFixed(4),w=+width.toFixed(3),centre=host.r[axis]+at*len,lo=centre-w/2-.05,hi=centre+w/2+.05,
    off=sideAt(host,side,centre),G=groundOf(home,host.f),normal="NW".includes(side)?-1:1;
  if(at<0||at>1||lo<host.r[axis]-1e-8||hi>host.r[axis+2]+1e-8||!Number.isFinite(off)
      ||(!G.uneven&&side===(inFront(home,host)?"S":"N")))return null;
  const runs=[];
  for(const e of G.ledges()){
    const own=e.left?.id===host.id?e.left:e.right?.id===host.id?e.right:null,
      other=own===e.left?e.right:e.left;
    if(!own||own.step||own.house||other&&(other.house||other.step||other.main===own.main||Math.abs(other.up-own.up)>.015))continue;
    const direction=e.out[1-axis]*(own===e.left?1:-1);
    if(direction*normal<.99||Math.abs(e.from[1-axis]-e.to[1-axis])>.002
        ||Math.abs(e.from[1-axis]-off)>.002||Math.abs(e.to[1-axis]-off)>.002)continue;
    runs.push([Math.min(e.from[axis],e.to[axis]),Math.max(e.from[axis],e.to[axis])]);
  }
  const merged=[];
  for(const run of runs.sort((a,b)=>a[0]-b[0])){
    const last=merged.at(-1);
    if(last&&run[0]<=last[1]+1e-6)last[1]=Math.max(last[1],run[1]);else merged.push(run);
  }
  if(!merged.some(([a,b])=>lo>=a-1e-8&&hi<=b+1e-8))return null;
  // A sideAt boundary can switch to a more distant fence at a concave
  // vertex. Check both endpoints, every intervening vertex and interval.
  const cuts=[lo,hi,...cornersOf(host).map(p=>p[axis]).filter(v=>v>lo&&v<hi)].sort((a,b)=>a-b);
  const samples=[...cuts,...cuts.slice(1).map((v,i)=>(v+cuts[i])/2)];
  if(samples.some(v=>Math.abs(sideAt(host,side,v)-off)>.002))return null;
  const p=(v,n=0)=>axis===0?[v,off+n]:[off+n,v],lift=G.owner(...p(centre,-normal*.05))?.up;
  if(!Number.isFinite(lift)||samples.some(v=>{const q=G.owner(...p(v,-normal*.05));return q?.id!==host.id||q.step||Math.abs(q.up-lift)>.001;}))return null;
  const clear=[];clear[axis]=lo;clear[axis+2]=hi;clear[1-axis]=off-.15;clear[3-axis]=off+.15;
  if([...home.items,...home.stairs].some(q=>q.f===host.f&&rectOverlapsPiece(clear,q)))return null;
  for(const o of home.openings){
    if(o===opening)continue;
    const r=home.rooms.find(q=>q.id===o.room);
    if(!r?.out||r.f!==host.f)continue;
    const along="NS".includes(o.side)?0:1,m=r.r[along]+o.at*(r.r[along+2]-r.r[along]),k=sideAt(r,o.side,m),rect=[];
    rect[along]=m-o.w/2-.05;rect[along+2]=m+o.w/2+.05;rect[1-along]=k-.15;rect[3-along]=k+.15;
    if(rectOverlapsPiece(clear,{r:rect}))return null;
  }
  const rect=[];rect[axis]=centre-w/2;rect[axis+2]=centre+w/2;rect[1-axis]=off-.035;rect[3-axis]=off+.035;
  return {at,w,rect,lift};
}

/* Available centre intervals for an opening of the requested width. Keep clear of
   every other opening on the same physical wall, even if attached to its other room. */
export function openingSlots(home, room, side, width, ignore, walls = wallsOf(home, room.f), obstacles = openingObstacles(home,room.f,ignore)) {
  if (!Number.isFinite(width) || width<=0 || !["N","E","S","W"].includes(side)) return [];
  const axis = "NS".includes(side)?0:1, off = room.r[{N:1,E:2,S:3,W:0}[side]], margin = .05;
  const blocked=obstacles.filter((o)=>axis===o.axis&&Math.abs(o.off-off)<.03).map((o)=>{
    const half=(width+o.width)/2+margin;return [o.centre-half,o.centre+half];
  });
  return openingRuns(home,room,side,walls).flatMap((wall)=>{
    let slots=[[wall.a+width/2+margin,wall.b-width/2-margin]].filter(([a,b])=>a<=b);
    for (const [a,b] of blocked) slots=slots.flatMap(([lo,hi])=>b<=lo||a>=hi?[[lo,hi]]:[[lo,Math.min(hi,a)],[Math.max(lo,b),hi]].filter(([x,y])=>x<=y));
    return slots;
  });
}

/* A wider door style used to grow to fit its wall. Retain that convenience, but
   only within the same real wall run and without consuming another opening.
   Prefer the requested width and move the centre as little as possible. */
export function styleOpeningFit(home, room, opening, requested) {
  const axis="NS".includes(opening.side)?0:1, start=room.r[axis], length=room.r[axis+2]-start,
    centre=start+opening.at*length, walls=wallsOf(home,room.f), obstacles=openingObstacles(home,room.f,opening.id),
    run=openingRuns(home,room,opening.side,walls).find((w)=>centre>=w.a&&centre<=w.b);
  if(!run||!Number.isFinite(requested)||!Number.isFinite(opening.w)) return null;
  const attempt=(width)=>{
    const options=openingSlots(home,room,opening.side,width,opening.id,walls,obstacles)
      .filter(([lo,hi])=>lo>=run.a&&hi<=run.b).flatMap(([lo,hi])=>{
        // Saved offsets have four decimal places. Prefer a representable centre
        // within the available interval, not one that rounds over its edge.
        const low=Math.ceil((lo-start)/length*10000-1e-8), high=Math.floor((hi-start)/length*10000+1e-8);
        if(low>high) return [];
        const at=Math.max(low,Math.min(high,Math.round(opening.at*10000)))/10000;
        return [{width,at}];
      });
    return options.sort((a,b)=>Math.abs(a.at-opening.at)-Math.abs(b.at-opening.at))[0]||null;
  };
  const wanted=Math.max(opening.w,Math.min(requested,5)), exact=attempt(wanted);
  if(exact) return exact;
  // No shrinking or silently applying a wider style to an opening that cannot
  // grow at all. Search hundredths of a metre between its saved and ideal size.
  let low=Math.ceil(opening.w*100+1e-8), high=Math.floor(wanted*100), best=null;
  while(low<=high) {
    const mid=Math.floor((low+high)/2), fit=attempt(mid/100);
    if(fit) {best=fit;low=mid+1;} else high=mid-1;
  }
  return best;
}

/* Split a rectangular indoor section without changing the existing outline. A later wall
   edit can form an alcove or a stepped boundary. Each part shares the original room identity.
   Never cut through an opening: moving its host across a seam must retain its physical position. */
export function roomSplit(home, room, axis, minimum = .6) {
  if (!room || room.out || room.shape || home.rooms.length >= 60 || ![0, 1].includes(axis)) return null;
  const low = room.r[axis], high = room.r[axis + 2], length = high - low;
  if (length < 2 * minimum) return null;
  const along = axis === 0 ? "NS" : "EW";
  const blocked = home.openings.flatMap((o) => {
    if (!along.includes(o.side)) return [];
    const host = home.rooms.find((r) => r.id === o.room);
    if (!host || host.out || host.f !== room.f) return [];
    // A shared wall can have its opening attached to the neighbouring room instead.
    const wall = host.r[{N:1,S:3,E:2,W:0}[o.side]];
    if (Math.min(Math.abs(wall-room.r[1-axis]),Math.abs(wall-room.r[3-axis])) >= .03) return [];
    const mid = host.r[axis] + o.at * (host.r[axis+2]-host.r[axis]);
    return [[mid-o.w/2-.05,mid+o.w/2+.05]];
  });
  const middle = (low + high) / 2;
  const round = (v) => Math.round(v * 1000) / 1000;
  const cuts = [middle, low + minimum, high - minimum, ...blocked.flatMap(([a, b]) => [a - .002, b + .002])]
    .map(round).filter((v) => v >= low + minimum - 1e-7 && v <= high - minimum + 1e-7
      && blocked.every(([a,b]) => v < a || v > b));
  const cut = cuts.sort((a,b) => Math.abs(a-middle)-Math.abs(b-middle))[0];
  if (cut === undefined) return null;
  const first = [...room.r], second = [...room.r];
  first[axis + 2] = second[axis] = cut;
  return {first, second, cut};
}

/* Apply a validated split, preserving absolute coordinates and the opening's identity.
   The caller supplies already materialised furniture, and unique IDs. No mutation on failure. */
export function applyRoomSplit(home, room, axis, id, furniture = []) {
  const split = roomSplit(home, room, axis);
  if (!split || home.rooms.some((r) => r.id === id) || home.items.length + furniture.length > 400) return null;
  const old = [...room.r], { first, second, cut } = split;
  const part = {id, name:room.name, f:room.f, r:second, kind:"none", of:room.of || room.id,
    ...(room.floor && {floor:{...room.floor}}), ...(room.walls && {walls:{...room.walls}}),
    ...(room.exterior && {exterior:{...room.exterior}}),
    ...(room.wall_sides && {wall_sides:copy(room.wall_sides)})};
  const along = axis === 0 ? "NS" : "EW", far = axis === 0 ? "E" : "S";
  if (room.wall_sides) {
    // Only the old outer side moves to the new part; don't reproduce a finish
    // on the imaginary seam between two parts of one room.
    delete room.wall_sides[far];
    delete part.wall_sides[axis===0?"W":"N"];
    for(const r of [room,part])if(!Object.keys(r.wall_sides).length)delete r.wall_sides;
  }
  for (const o of home.openings.filter((o) => o.room === room.id)) {
    if (!along.includes(o.side)) {
      if (o.side === far) o.room = id;
      continue;
    }
    const mid = old[axis] + (old[axis+2]-old[axis])*o.at;
    const target = mid > cut ? part : {id:room.id,r:first};
    o.room = target.id;
    o.at = +((mid-target.r[axis])/(target.r[axis+2]-target.r[axis])).toFixed(4);
  }
  // Including hidden stored placements and secondary light positions. Mark automatically
  // placed dots explicit too, so reloading cannot shift them back into the first half.
  const live = [...(home.lamps || []), ...(home.things || []), ...(home.cameras || [])];
  for (const d of [...live, ...Object.values(home.stash || {})]) {
    for (const spot of [d, ...(d.also || [])]) {
      if (spot.room !== room.id) continue;
      const coord = old[axis] + (old[axis+2]-old[axis])*spot.p[axis];
      const target = coord > cut ? part : {id:room.id,r:first};
      spot.room = target.id;
      spot.p = spot.p.map((v,i) => i === axis ? +((coord-target.r[axis])/(target.r[axis+2]-target.r[axis])).toFixed(4) : v);
      if (live.includes(d)) d.set = 1;
    }
  }
  if (furniture.length) { room.own = 1; home.items.push(...furniture); }
  room.r = first;
  home.rooms.push(part);
  return part;
}

/* Join only a pair whose union is exactly one rectangle, on the same floor and
   in the same room. The main room keeps its identity and its area. Do not absorb
   separately configured sections or turn a legacy opening on a seam into a hole
   on a different wall. The geometry check never mutates the existing layout. */
export function roomJoin(home, first, second) {
  if (!first || !second || first === second || first.out || second.out || first.shape || second.shape
    || first.f !== second.f || !same(first,second) || !home.rooms.includes(first) || !home.rooms.includes(second)) return null;
  const main = partOf(home,first), keep = second === main ? second : first, lose = keep === first ? second : first;
  if (main.of || main.out || main.kind === "well" || keep.kind === "well" || main.f !== first.f || !lose.of || lose.kind !== "none" || lose.area || lose.hub || lose.turn
    || home.rooms.some((r)=>r.of===lose.id)) return null;
  for (const key of ["floor","walls"]) {
    const effective=keep[key]||main[key];
    if (lose[key] && Object.keys({...lose[key],...effective}).some((k)=>lose[key][k] !== effective?.[k])) return null;
  }
  const eq=(a,b)=>Math.abs(a-b)<1e-8, a=first.r, b=second.r;
  const axis=[0,1].find((i)=>eq(a[1-i],b[1-i]) && eq(a[3-i],b[3-i]) && (eq(a[i+2],b[i]) || eq(b[i+2],a[i])));
  if (axis===undefined) return null;
  const r=a.map((v,i)=>Math[i<2?"min":"max"](v,b[i]));
  // Only merge actual collinear sides whose finishes agree. A side
  // belonging to just one of the two former parts retains its own finish.
  const wallSides={};
  for(const [side,edge] of Object.entries({N:1,E:2,S:3,W:0})){
    const hosts=[keep,lose].filter(q=>eq(q.r[edge],r[edge]));
    const looks=hosts.map(q=>q.wall_sides?.[side]);
    if(looks.length>1&&Object.keys({...looks[0],...looks[1]}).some(k=>looks[0]?.[k]!==looks[1]?.[k]))return null;
    if(looks[0])wallSides[side]=copy(looks[0]);
  }
  if (home.rooms.some((other)=>other!==first&&other!==second&&!other.out&&other.f===first.f
    && Math.min(r[2],other.r[2])-Math.max(r[0],other.r[0])>1e-8
    && Math.min(r[3],other.r[3])-Math.max(r[1],other.r[1])>1e-8)) return null;
  const merged={...keep,r}, rooms=home.rooms.filter((q)=>q!==lose).map((q)=>q===keep?merged:q), next={...home,rooms};
  const oldWalls=wallsOf(home,first.f), newWalls=wallsOf(next,first.f), openings=[];
  for (const o of home.openings.filter((o)=>o.room===keep.id||o.room===lose.id)) {
    const host=o.room===keep.id?keep:lose, edge={N:1,E:2,S:3,W:0}[o.side], along="NS".includes(o.side)?0:1;
    // The old wall position must remain an exterior edge of the merged
    // rectangle, even when it is shared with another, unrelated room.
    if (!eq(host.r[edge],r[edge])) return null;
    const centre=host.r[along]+(host.r[along+2]-host.r[along])*o.at;
    const at=+((centre-r[along])/(r[along+2]-r[along])).toFixed(4), after=r[along]+(r[along+2]-r[along])*at;
    const fits=(plan,room,walls,m)=>openingRuns(plan,room,o.side,walls).some((w)=>m-o.w/2>=w.a-1e-7&&m+o.w/2<=w.b+1e-7);
    if (!fits(home,host,oldWalls,centre)||!fits(next,merged,newWalls,after)) return null;
    openings.push([o,at]);
  }
  const furniture=usual(keep);
  if(home.items.length+furniture.length>400) return null;
  return {keep,lose,r,openings,furniture,wallSides};
}

/* The editor supplies unique IDs for any usual furniture converted into saved
   pieces. Its existing absolute coordinates are retained, not regenerated. */
export function applyRoomJoin(home, first, second, ids=[]) {
  const join=roomJoin(home,first,second);
  if(!join||ids.length!==join.furniture.length||new Set(ids).size!==ids.length||ids.some(id=>home.items.some(q=>q.id===id))) return null;
  const {keep,lose,r,openings,furniture,wallSides}=join;
  const live=[...(home.lamps||[]),...(home.things||[]),...(home.cameras||[])];
  for(const d of [...live,...Object.values(home.stash||{})]) {
    for(const spot of [d,...(d.also||[])]) {
      if(spot.room!==keep.id&&spot.room!==lose.id) continue;
      const old=spot.room===keep.id?keep.r:lose.r;
      spot.room=keep.id;
      spot.p=spot.p.map((v,i)=>+((old[i]+v*(old[i+2]-old[i])-r[i])/(r[i+2]-r[i])).toFixed(4));
      if(live.includes(d)) d.set=1;
    }
  }
  for(const [o,at] of openings) {o.room=keep.id;o.at=at;}
  // Even an empty automatic arrangement must not generate new furniture in the
  // enlarged space. The existing "Put the usual furniture back" remains available.
  if (keep.kind!=="none"||lose.own) keep.own=1;
  home.items.push(...furniture.map((q,i)=>({...q,id:ids[i]})));
  keep.r=r;
  if(Object.keys(wallSides).length)keep.wall_sides=wallSides;
  else delete keep.wall_sides;
  home.rooms=home.rooms.filter(q=>q!==lose);
  return keep;
}

/* Which side of its room a stretch of wall is, and how far along that side a point on it comes. */
function sideOf(wall, room, middle) {
  const flat = wall.o === "x", [a, b, c, d] = room.r;
  const side = flat ? Math.abs(b - wall.c) < .03 ? "N" : "S" : Math.abs(a - wall.c) < .03 ? "W" : "E";
  return {side, at:+(flat ? (middle - a) / (c - a) : (middle - b) / (d - b)).toFixed(4)};
}

/* ---------- What Home Assistant has in each room ---------- */
const OPENS = ["door", "window", "opening", "garage_door"];
// The same rules as the rooms at a glance (glance.py): a device that speaks, plays or films has a screen or a ring of its own,
// not a lamp, and its temperature, or one named after a chip or an appliance, isn't the room's.
const WALL = 2.4;   // a storey, in metres
const GADGETS = ["media_player", "camera", "assist_satellite"], SCREENS = ["browser_mod", "fully_kiosk"];
const CHIPS = new Set(("cpu processor chip soc board core internal esp wifi system device chamber nozzle hotend extruder heatbed printer spool filament "
  + "ams fridge freezer oven probe meat water tank boiler flow battery motor inverter cylinder pool aquarium sauna").split(" "));
const LAMP_NAME = /\b(light|lights|lamp|lamps)\b/i;
export const areaIdOf = (hass, id) => {
  const row = hass.entities?.[id];
  return row?.area_id || hass.devices?.[row?.device_id]?.area_id || "";
};
const nameOf = (hass, id) => hass.states?.[id]?.attributes?.friendly_name || id.split(".").at(-1).replaceAll("_", " ");

/* what: the lights, devices, contacts, thermostats and chosen room sensors the dashboard shows, and the areas that are outside. */
export function inventory(hass, what = {}) {
  const states = hass.states || {}, registry = hass.entities || {};
  const usable = Object.keys(states).filter((id) => {
    const row = registry[id];
    return !row?.hidden_by && !row?.hidden && !row?.disabled_by && !row?.entity_category;
  });
  const cls = (id) => states[id]?.attributes?.device_class;
  const of = (id) => ({id, name:nameOf(hass, id), area:areaIdOf(hass, id)});
  const gadgets = new Set(Object.keys(registry).filter((id) => GADGETS.includes(id.split(".", 1)[0])).map((id) => registry[id].device_id).filter(Boolean));
  const sensors = usable.filter((id) => id.startsWith("sensor.") && cls(id) === "temperature");
  const chosen = new Set(list(what.roomSensors)), damp = usable.filter((id) => id.startsWith("sensor.") && cls(id) === "humidity");
  const switches = [...new Set([...list(what.devices), ...list(what.kitchen)])]
    .filter((id) => /^(switch|fan)\./.test(id) && registry[id]?.platform !== "sentient");
  const lights = [...new Set([...list(what.lights), ...list(what.kitchen).filter((id) => id.startsWith("light."))])]
    .filter((id) => !SCREENS.includes(registry[id]?.platform) && !gadgets.has(registry[id]?.device_id))
    // "All lights" isn't a lamp in any one room: a group over several rooms leaves its place to its members
    .filter((id, _, all) => new Set(list(states[id]?.attributes?.entity_id).filter((one) => all.includes(one)).map((one) => areaIdOf(hass, one))).size < 2);
  const across = (id) => new Set(list(states[id]?.attributes?.entity_id).filter((one) => states[one]).map((one) => areaIdOf(hass, one))).size > 1;
  const chip = (id) => `${id} ${nameOf(hass, id)}`.toLowerCase().split(/[\s._]+/).some((word) => CHIPS.has(word));
  return {
    outdoor:list(what.outdoor),
    lamps:[
      ...lights.map((id) => ({...of(id), onoff:list(states[id]?.attributes?.supported_color_modes).join() === "onoff" ? 1 : 0})),
      ...switches.filter((id) => id.startsWith("switch.") && LAMP_NAME.test(nameOf(hass, id))).map((id) => ({...of(id), onoff:1})),
    ],
    things:switches.filter((id) => !(id.startsWith("switch.") && LAMP_NAME.test(nameOf(hass, id))))
      .map((id) => ({...of(id), icon:states[id]?.attributes?.icon || registry[id]?.icon || "",
        ...((gadgets.has(registry[id]?.device_id) || across(id)) && {setting:1})})),   // a speaker's "Do not disturb", a tablet's screensaver, "All plugs": only shown once put in a room by hand
    contacts:list(what.contacts).filter((id) => states[id]).map((id) => {
      const kind = cls(id), name = nameOf(hass, id);
      return {...of(id), ...(kind === "window" && {window:1}), door:kind === "window" ? 0 : kind === "opening" && !/door|gate|tür|porte|puerta|porta|deur|dörr/i.test(name) ? 0 : 1};
    }),
    covers:usable.filter((id) => id.startsWith("cover.") && registry[id]?.platform !== "sentient" && !["awning", "damper"].includes(cls(id)))
      .map((id) => ({...of(id), kind:cls(id) || "", ready:!["unavailable", "unknown"].includes(states[id].state), placed:Number.isFinite(states[id].attributes?.current_position)})),
    motion:usable.filter((id) => id.startsWith("binary_sensor.") && ["motion", "occupancy", "presence"].includes(cls(id))
      && !/_(person|face|cat|dog|car|bird|animal|package)_occupancy$/.test(id)).map(of),
    climate:list(what.climate).filter((id) => states[id]).map(of),
    cameras:list(what.cameras).map(of),
    /* A room's temperature: the sensor its area names, else the ones picked for the dashboard, else any in the room that
       isn't a speaker's or a camera's own. A thermostat's own reading comes last. */
    temperature(area) {
      const named = hass.areas?.[area]?.temperature_entity_id;
      if (named && states[named]) return [named];
      const here = sensors.filter((id) => areaIdOf(hass, id) === area), picked = here.filter((id) => chosen.has(id));
      if (picked.length) return picked;
      const room = here.filter((id) => !gadgets.has(registry[id]?.device_id) && !chip(id));
      return room.length ? room : list(what.climate).filter((id) => areaIdOf(hass, id) === area);
    },
    /* A room's humidity, picked the same way: the sensor its area names, else any in the room that isn't a gadget's own. */
    humidity(area) {
      const named = hass.areas?.[area]?.humidity_entity_id;
      if (named && states[named]) return [named];
      return damp.filter((id) => areaIdOf(hass, id) === area && !gadgets.has(registry[id]?.device_id) && !chip(id));
    },
  };
}
export const isOpening = (state) => OPENS.includes(state?.attributes?.device_class);

/* ---------- A first plan from nothing but floors and areas ---------- */
const FRONT = /front|drive|street|porch|vorgarten|einfahrt|devant|allée|entrada|ingresso|oprit|voortuin|podjazd/;   // these go before the house, other outside places behind it
const ROOF = /roof|dach|toit|tetto|azotea|\bdak/;
const GROUND_AREA = /garden|yard|driveway|garten|jardin|jardín|giardino|tuin|trädgård|ogród|jardim|bahçe/;
const RAISED = /balcon|balkon|terrace|terrasse|terraz|veranda/;

/* Which areas are outside: a garden by its name, one picked under Outdoor areas in Settings, and everything on a floor that
   is only a name for the outdoors ("Garden", with the garden and the front door on it). Such a floor is no storey. */
function outsideOf(floors, areas, outdoor) {
  const outside = new Set(areas.filter((area) => outdoor.includes(area.id) || kindOf(area.name, area.icon) === "garden").map((area) => area.id));
  for (const floor of floors) {
    const here = areas.filter((area) => area.floor === floor.id);
    if (kindOf(floor.name) !== "garden" || ROOF.test(plain(floor.name)) || !here.some((area) => outside.has(area.id))) continue;
    if (here.every((area) => outside.has(area.id) || ["none", "plain"].includes(kindOf(area.name, area.icon)))) here.forEach((area) => outside.add(area.id));
  }
  return outside;
}

export function firstPlan(hass, stock) {
  const areas = Object.entries(hass.areas || {}).map(([key, area]) => ({id:area.area_id || key, name:area.name || key, icon:area.icon || "", floor:area.floor_id || ""}));
  const used = new Set([...stock.lamps, ...stock.things, ...stock.contacts, ...stock.motion, ...stock.climate].map((row) => row.area).filter(Boolean));
  let shown = areas.filter((area) => used.has(area.id) || stock.temperature(area.id).length);
  if (!shown.length) shown = areas;
  if (!shown.length) shown = [{id:"", name:"Home", icon:"", floor:""}];
  shown = shown.slice(0, 40).sort((a, b) => a.name.localeCompare(b.name));
  const known = Object.entries(hass.floors || {}).map(([key, floor]) => ({id:floor.floor_id || key, name:floor.name || key, level:floor.level ?? 0}));
  const outside = outsideOf(known, shown, stock.outdoor);
  const levels = known.filter((floor) => shown.some((area) => area.floor === floor.id && !outside.has(area.id))).sort((a, b) => a.level - b.level).slice(0, 4);
  const ground = Math.max(0, levels.findIndex((floor) => floor.level === 0));
  const plan = {floors:[], rooms:[], openings:[], stairs:[], items:[], places:{}};
  const floors = levels.length ? levels : [{id:"", name:"Home"}];
  let n = 0;
  floors.forEach((floor, f) => {
    plan.floors.push({id:"f" + f, name:floor.name});
    const here = shown.filter((area) => {
      const at = floors.findIndex((other) => other.id === area.floor);
      // A garden may share a registry floor with bedrooms. Only move clearly
      // ground-level areas in generated plans. Keep balconies and roof gardens.
      const name = plain(area.name), where = name + " " + plain(floors[at]?.name);
      const yard = outside.has(area.id) && GROUND_AREA.test(name) && !ROOF.test(where) && !RAISED.test(where);
      return (at < 0 || yard ? ground : at) === f;
    }).map((area) => ({...area, kind:outside.has(area.id) ? "garden" : kindOf(area.name, area.icon)}));
    const halls = here.filter((area) => area.kind === "none"), yards = here.filter((area) => area.kind === "garden");
    const rooms = here.filter((area) => !["none", "garden"].includes(area.kind)).sort((a, b) => SIZE[b.kind] - SIZE[a.kind]);
    if (!rooms.length && !halls.length) rooms.push({id:"", name:floor.name, kind:"plain"});   // a floor with only a garden still needs a house on it
    const add = (area, r, more = {}) => plan.rooms.push({id:"r" + n++, name:area.name, f, r:r.map((v) => +v.toFixed(3)), kind:area.kind, ...(area.id && {area:area.id}), ...more});
    const total = rooms.reduce((sum, area) => sum + SIZE[area.kind], 0);
    const W = Math.max(5.6, Math.min(9.6, Math.sqrt(Math.max(total, 12) * 1.75))), hub = halls.length ? 1.2 : 0;
    // two rows of rooms, front and back, with any halls between them
    const rows = [[], []], sum = (row) => row.reduce((all, area) => all + SIZE[area.kind], 0);
    for (const area of rooms) rows[sum(rows[0]) <= sum(rows[1]) ? 0 : 1].push(area);
    const deep = rows.map((row) => row.length ? Math.max(rows[1].length ? 2.1 : 3.2, Math.min(3.9, sum(row) / W)) : 0);
    let z = -(deep[0] + deep[1] + hub) / 2;
    rows.forEach((row, i) => {
      let x = -W / 2;
      for (const area of row) { const w = W * SIZE[area.kind] / sum(row); add(area, [x, z, x + w, z + deep[i]]); x += w; }
      z += deep[i];
      if (!i && hub) {
        halls.forEach((area, j) => add(area, [-W / 2 + W * j / halls.length, z, -W / 2 + W * (j + 1) / halls.length, z + hub], {hub:1}));
        z += hub;
      }
    });
    const before = yards.filter((area) => FRONT.test(plain(area.name))), behind = yards.filter((area) => !before.includes(area)), front = -(deep[0] + deep[1] + hub) / 2;
    for (const [row, from, to] of [[before, front - 2, front], [behind, z, z + 2.9]]) {
      row.forEach((area, j) => add(area, [-W / 2 + W * j / row.length, from, -W / 2 + W * (j + 1) / row.length, to], {out:1}));
    }
  });
  if (plan.floors.length > 1) {   // a flight up from the middle of each hall
    plan.floors.slice(0, -1).forEach((_, f) => {
      const hall = plan.rooms.find((room) => room.f === f && room.hub);
      if (!hall) return;
      const [a, b, c, d] = hall.r, long = Math.min(2.1, (c - a) * .4), x = (a + c) / 2, z = (b + d) / 2;
      plan.stairs.push({id:"s" + f, f, r:[x - long / 2, z - .42, x + long / 2, z + .42].map((v) => +v.toFixed(3)), up:"E"});
    });
  }
  openingsFor(plan, stock);
  return plan;
}

/* Doors and windows for a first plan: one for every sensor in a room that has an outside wall, a window for the rooms with
   none, a front door, and a way through between rooms that touch a hall. */
function openingsFor(plan, stock) {
  let n = 0;
  const taken = new Map();
  const place = (room, name, w, more, prefer = "NSEW") => {
    const spots = wallsOf(plan, room.f).filter((wall) => wall.outer && wall.rooms[0] === room && wall.b - wall.a > w + .2)
      .map((wall) => ({wall, side:sideOf(wall, room, (wall.a + wall.b) / 2).side}))
      .sort((p, q) => prefer.indexOf(p.side) - prefer.indexOf(q.side));
    for (const {wall} of spots) {
      for (const part of [.5, .25, .75]) {
        const middle = wall.a + (wall.b - wall.a) * part, key = `${room.f}${wall.o}${wall.c.toFixed(2)}`, used = taken.get(key) || [];
        if (middle - w / 2 < wall.a + .1 || middle + w / 2 > wall.b - .1 || used.some(([a, b]) => middle + w / 2 > a - .15 && middle - w / 2 < b + .15)) continue;
        taken.set(key, [...used, [middle - w / 2, middle + w / 2]]);
        plan.openings.push({id:"o" + n++, name, room:room.id, ...sideOf(wall, room, middle), w, ...more});
        return true;
      }
    }
    return false;
  };
  for (const contact of stock.contacts) {
    const room = plan.rooms.find((row) => row.area && row.area === contact.area && !row.out);
    if (room) place(room, contact.name, contact.door ? .9 : 1.3, {...(contact.door && {door:1}), sensor:contact.id}, contact.door ? "NSWE" : "SNEW");
  }
  for (const room of plan.rooms) {
    if (room.out || room.hub || plan.openings.some((opening) => opening.room === room.id && !opening.door)) continue;
    place(room, "Window", room.kind === "bath" ? .8 : 1.4, {}, "NSEW");
  }
  if (!plan.openings.some((opening) => opening.door)) {
    const room = plan.rooms.find((row) => row.f === 0 && row.hub) || plan.rooms.find((row) => row.f === 0 && !row.out);
    if (room) place(room, "Front door", .9, {door:1}, "NWES");
  }
  for (const cover of stock.covers || []) {   // a blind that is already there, on a window of its own room
    const kind = {curtain:"curtains", shutter:"shutters", shade:"roller", blind:"roller"}[cover.kind], rooms = plan.rooms.filter((row) => row.area && row.area === cover.area && !row.out).map((row) => row.id);
    const bare = kind && cover.ready && plan.openings.find((opening) => !opening.door && !opening.blind && rooms.includes(opening.room));
    if (bare) Object.assign(bare, {blind:kind, cover:cover.id});
  }
  plan.floors.forEach((_, f) => {
    const joined = new Set();
    for (const wall of wallsOf(plan, f)) {
      if (wall.outer || wall.b - wall.a < .9) continue;
      const [one, two] = wall.rooms, hall = one.hub || two.hub;
      const reached = (room) => plan.rooms.some((row) => row.hub && row.f === f) && wallsOf(plan, f).some((w) => !w.outer && w.rooms.includes(room) && w.rooms.some((row) => row.hub));
      const key = [one.id, two.id].sort().join();
      if (joined.has(key) || !hall && reached(one) && reached(two)) continue;
      joined.add(key);
      plan.openings.push({id:"o" + n++, name:"Door", room:one.id, ...sideOf(wall, one, (wall.a + wall.b) / 2), w:.8, door:1, inner:1});
    }
  });
}

/* A layout saved from a first plan that took the outdoors for a storey (up to 1.93.3): a floor with nothing on it but outside
   places comes off the house, and they go on the ground, before or behind it, in the shapes they had. */
function grounded(plan, outdoor) {
  const isOut = (room) => { const main = partOf(plan, room); return main.out || outdoor.includes(main.area); };
  const only = (f) => plan.rooms.some((room) => room.f === f) && plan.rooms.every((room) => room.f !== f || isOut(room));
  for (let f = plan.floors.length - 1; f >= 0; f--) {
    if (!only(f)) continue;
    const others = plan.floors.map((_, i) => i).filter((i) => i !== f && !only(i)), to = others.filter((i) => i < f).at(-1) ?? others[0];
    if (to === undefined) break;
    const bounds = (rooms) => [0, 1, 2, 3].map((i) => Math[i < 2 ? "min" : "max"](...rooms.map((room) => room.r[i])));
    const moved = plan.rooms.filter((room) => room.f === f), ahead = (room) => FRONT.test(plain(partOf(plan, room).name));
    const house = bounds(plan.rooms.filter((room) => room.f === to)), items = plan.items.filter((item) => item.f === f);
    for (const group of [moved.filter(ahead), moved.filter((room) => !ahead(room))]) {
      if (!group.length) continue;
      const box = bounds(group), by = [(house[0] + house[2] - box[0] - box[2]) / 2, ahead(group[0]) ? house[1] - box[3] : house[3] - box[1]];
      const inside = items.filter((item) => group.some(({r:[a, b, c, d]}) => {
        const x = (item.r[0] + item.r[2]) / 2, z = (item.r[1] + item.r[3]) / 2;
        return x >= a && x <= c && z >= b && z <= d;
      }));
      for (const row of [...group, ...inside]) Object.assign(row, {f:to, r:row.r.map((v, i) => +(v + by[i % 2]).toFixed(3))});
      for (const room of group) { Object.assign(room, {out:1, kind:"garden"}); delete room.hub; }
    }
    const gone = new Set(moved.map((room) => room.id));
    plan.openings = plan.openings.filter((opening) => !gone.has(opening.room));
    for (const key of ["stairs", "items"]) plan[key] = plan[key].filter((row) => row.f !== f);
    plan.floors.splice(f, 1);
    for (const row of [...plan.rooms, ...plan.stairs, ...plan.items]) if (row.f > f) row.f--;
  }
  return plan;
}

/* ---------- Which sensor belongs to which door or window ---------- */
const HOUSEHOLD = /fridge|freezer|oven|cooker|washer|washing|dishwasher|dryer|cupboard|cabinet|drawer|wardrobe|letter|mail|post ?box|safe\b/;   // a sensor on one of these isn't on a window
const wordsOf = (text) => [...new Set(plain(text).split(/[^\p{L}\p{N}]+/u).filter(Boolean))];
const alike = (a, b) => { const p = wordsOf(a), q = wordsOf(b); return 2 * p.filter((word) => q.includes(word)).length / Math.max(1, p.length + q.length); };

/* A door or window nobody has given a sensor takes the one in its own room, so an open window is drawn open without being told
   which is which. A window takes the room's only window sensor, or the one named most like it; a door only one named nearly the
   same. Where two would do equally well nothing is guessed. `auto` marks these: they are worked out each time, never saved. */
export function pairContacts(home, contacts) {
  for (const opening of home.openings) if (opening.auto) { delete opening.auto; delete opening.sensor; }
  const taken = new Set(home.openings.map((opening) => opening.sensor).filter(Boolean));
  const free = home.openings.filter((opening) => !opening.sensor && !opening.unwired && !opening.inner && home.rooms.some((room) => room.id === opening.room));
  const pairs = contacts.filter((contact) => !taken.has(contact.id) && contact.area && (contact.door || !HOUSEHOLD.test(plain(contact.name)))).flatMap((contact) => free
    .filter((opening) => Boolean(opening.door) === Boolean(contact.door) && partOf(home, home.rooms.find((room) => room.id === opening.room)).area === contact.area)
    .map((opening) => ({contact, opening, score:alike(contact.name, opening.name)})).filter((pair) => contact.door ? pair.score >= .8 : contact.window || pair.score > 0));
  match(pairs, taken, (opening) => !opening.sensor, (opening, id) => Object.assign(opening, {sensor:id, auto:1}));
}
/* the likeliest first; each one settled can leave the next with only one place to go */
function match(pairs, taken, bare, give) {
  const open = (pair) => bare(pair.opening) && !taken.has(pair.contact.id);
  for (let again = true; again;) {
    again = false;
    for (const pair of [...pairs].sort((a, b) => b.score - a.score)) {
      if (!open(pair) || pairs.some((other) => other !== pair && open(other) && other.score >= pair.score && (other.contact === pair.contact || other.opening === pair.opening))) continue;
      give(pair.opening, pair.contact.id);
      taken.add(pair.contact.id);
      again = true;
    }
  }
}

/* What moves each blind and garage door nobody has picked a cover for: the one in its own room, the best of them when a blind is in
   Home Assistant twice (one that says where it is before one that doesn't). Where two would do equally well nothing is guessed. */
const SHUTS = ["garage", "gate", "door"];
export function pairCovers(home, covers) {
  for (const opening of home.openings) if (opening.coverAuto) { delete opening.coverAuto; delete opening.cover; }
  const taken = new Set(home.openings.map((opening) => opening.cover).filter(Boolean));
  const free = home.openings.filter((opening) => !opening.cover && !opening.uncover && (opening.blind || opening.style === "garage"));
  const pairs = covers.filter((cover) => !taken.has(cover.id) && cover.area).flatMap((cover) => free
    .filter((opening) => (opening.style === "garage") === SHUTS.includes(cover.kind) && partOf(home, home.rooms.find((room) => room.id === opening.room))?.area === cover.area)
    .map((opening) => ({contact:cover, opening, score:alike(cover.name, opening.name) + (cover.ready ? 4 : 0) + (cover.placed ? 2 : 0)})));
  match(pairs, taken, (opening) => !opening.cover, (opening, id) => Object.assign(opening, {cover:id, coverAuto:1}));
}

/* ---------- Putting the house's things into the plan ---------- */
const SPOTS = [[.12, .2], [.12, .5], [.12, .8], [.88, .28], [.88, .55], [.88, .82], [.4, .13], [.62, .13], [.4, .88], [.62, .88]];

/* What a door or window is in: a room's walls, a garden's fence (a gate) or a shed. A fence and a shed are low. */
export const hostOf = (home, id) => home.rooms.find((room) => room.id === id) || home.items.find((item) => item.kind === "shed" && item.id === id);
export const inFront = (home, yard) => home.rooms.every((room) => room.out || room.f !== yard.f || room.r[1] >= yard.r[3] - .05);   // its far fence is the front one
export const isLow = (host) => Boolean(host?.out || host?.kind === "shed");

/* A gate is a low, barred door. In a fence a door is one unless it is said to be a door; in a wall it is one only when picked. */
export const isGate = (opening, host) => Boolean(opening.door && (opening.gate ?? host?.out));

/* A camera: where it is, how high (h, metres), which way it looks (aim, degrees clockwise from the front of the house), how wide
   (degrees) and how far (metres). Nothing in Home Assistant says so, so only the cameras put on the house by hand are drawn. */
export const SIGHT = {h:2.4, wide:90, far:5, aim:180};
/* How far down a camera looks, in degrees, when nobody has said: the far end of its view is then near the top of the picture, as it
   is when somebody aims one. ratio: its picture's height by its width. A very wide one bends its picture evenly. */
export const FLAT = 110;
export function lookDown(camera, ratio = 9 / 16) {
  const half = camera.wide * Math.PI / 360, tall = camera.wide > FLAT ? half * ratio : Math.atan(Math.tan(half) * ratio);
  return Math.round(Math.min(90, (Math.atan(camera.h / camera.far) + tall * .72) * 180 / Math.PI));
}

/* A camera's lenses, each as a camera of its own. Most have one. Some put two in one picture, one above the other or side by side, and
   each looks its own way. part: its piece of the picture, [left, top, right, bottom], from 0 to 1. */
export const lensesOf = (camera) => camera.lenses ? [{...camera, whole:camera, part:camera.lenses === "above" ? [0, 0, 1, .5] : [0, 0, .5, 1]},
  {...camera, whole:camera, aim:camera.aim2, wide:camera.wide2, tilt:camera.tilt2, part:camera.lenses === "above" ? [0, .5, 1, 1] : [.5, 0, 1, 1]}] : [camera];

/* What a camera can see, on the floor: its own place, then along the far edge of its view. Walls stop it, unless it looks over them. */
export function sightOf(home, camera, walls = wallsOf(home, home.rooms.find((room) => room.id === camera.room).f)) {
  const host=home.rooms.find(room=>room.id===camera.room),checked=home.rooms.some(r=>r.f===host.f&&r.angle_pair)?diagonalPairs(home,host.f):null,
    [a,b,c,d]=host.r, x = a + (c - a) * camera.p[0], z = b + (d - b) * camera.p[1];
  const n = Math.max(8, Math.ceil(camera.wide / 4)), edge = [];
  for (let i = 0; i <= n; i++) {
    const turn = (camera.aim + camera.wide * (i / n - .5)) * Math.PI / 180, dx = Math.sin(turn), dz = -Math.cos(turn);
    let far = camera.far;
    if(camera.h<=WALL&&checked?.ok&&checked.geometry){
      for(const wall of checked.geometry.walls){
        const [ex,ez]=[wall.to[0]-wall.from[0],wall.to[1]-wall.from[1]],off=[wall.from[0]-x,wall.from[1]-z],den=dx*ez-dz*ex;
        if(Math.abs(den)<1e-8)continue;
        const t=(off[0]*ez-off[1]*ex)/den,u=(off[0]*dz-off[1]*dx)/den;
        if(t>.12&&t<far&&u>0&&u<1)far=t;
      }
    }else if (camera.h <= WALL) for (const wall of walls) {
      const along = wall.o === "x", t = along ? (wall.c - z) / dz : (wall.c - x) / dx, m = along ? x + dx * t : z + dz * t;
      if (t > .12 && t < far && m > wall.a && m < wall.b) far = t;
    }
    edge.push([x + dx * far, z + dz * far]);
  }
  return {x, z, edge};
}

/* Where a camera sees each point of the ground: how far along (0 to 1) and down its picture, or null when it can't. dx, dz: metres
   from the camera on the plan. The model's own picture on the ground (pictures) works out the same in the graphics chip. */
export function seenAt(camera, ratio) {
  const half = camera.wide * Math.PI / 360, bent = camera.wide > FLAT, tall = bent ? half * ratio : Math.atan(Math.tan(half) * ratio);
  const across = bent ? half : Math.tan(half), down = bent ? tall : Math.tan(tall), h = Math.max(.4, camera.h);
  const tilt = (camera.tilt ?? lookDown(camera, ratio)) * Math.PI / 180, c = Math.cos(tilt), s = Math.sin(tilt), turn = camera.aim * Math.PI / 180;
  const ax = Math.sin(turn), az = -Math.cos(turn);
  return (dx, dz) => {
    const ahead = dx * ax + dz * az, side = dz * ax - dx * az, f = ahead * c + h * s, up = ahead * s - h * c;
    if (f < .001) return null;
    const u = (bent ? Math.atan2(side, f) : side / f) / across, v = (bent ? Math.atan2(up, Math.hypot(f, side)) : up / f) / down;
    return Math.abs(u) > 1 || Math.abs(v) > 1 ? null : [u / 2 + .5, .5 - v / 2];
  };
}

/* A light, once for each room it lights: itself, then again where it hangs in the others. */
export const spotsOf = (lamp) => lamp.also ? [lamp, ...lamp.also.map((spot) => ({...lamp, ...spot, also:undefined, again:1}))] : [lamp];

/* The whole house, ready to draw: a copy of the plan with every lamp, switch and sensor in its room. */
export function houseOf(hass, stock, saved) {
  const home = copy(saved || firstPlan(hass, stock));
  for (const key of PARTS) home[key] ??= [];
  home.places ??= {};
  /* what was hidden in Settings isn't in this house at all: not on the model, in the lists or the counts, and not switched with its room */
  const hidden = new Set(home.hidden ??= []), shown = (rows) => rows.filter((row) => !hidden.has(row.id));
  if (saved) grounded(home, stock.outdoor);
  const areas = Object.entries(hass.areas || {}).map(([key, area]) => ({id:area.area_id || key, name:plain(area.name)}));
  const mains = home.rooms.filter((room) => !room.of);
  for (const room of mains) {   // a room drawn by hand follows the area it was given, else the one with its name
    if(room.angle_pair){room.area="";continue;}
    if (!room.area || !areas.some((area) => area.id === room.area)) room.area = areas.find((area) => area.name === plain(room.name))?.id || "";
  }
  const whole = (room) => partOf(home, room).id;
  const roomFor = (row) => row.area && mains.find((room) => room.area === row.area);
  const put = (rows, spread) => {
    const placed = [], loose = [];
    for (const row of rows) {
      const place = home.places[row.id], room = place && home.rooms.find((r) => r.id === place.room);
      // where it was put by hand stands until Home Assistant moves it to another area
      const main = room && partOf(home, room).area, still = place?.area ? place.area === row.area : !row.area || !main || main === row.area || !roomFor(row);
      const also = [], lit = new Set([room && whole(room)]);   // the other rooms it lights, each once
      for (const spot of place?.also || []) {
        const other = home.rooms.find((r) => r.id === spot.room);
        if (other && !lit.has(whole(other))) { lit.add(whole(other)); also.push({room:other.id, p:spot.p}); }
      }
      if (room && still) placed.push({...row, room:room.id, p:place.p, set:1, ...(also.length && {also})});
      else if (roomFor(row)) placed.push({...row, room:roomFor(row).id});
      else loose.push(row);
    }
    for (const room of home.rooms) spread(placed.filter((row) => row.room === room.id && !row.p));
    return [placed, loose];
  };
  [home.lamps, home.looseLamps] = put(shown(stock.lamps), (rows) => rows.forEach((row, i) => { row.p = [(i + 1) / (rows.length + 1), .5]; }));
  [home.things, home.looseThings] = put(shown(stock.things).filter((row) => !row.setting || home.places[row.id]), (rows) => rows.forEach((row, i) => { row.p = SPOTS[i % SPOTS.length]; }));
  home.cameras = shown(stock.cameras).filter((row) => home.rooms.some((room) => room.id === home.places[row.id]?.room)).map((row) => ({...row, ...SIGHT, ...home.places[row.id], area:row.area, set:1}));
  for (const lamp of home.lamps) lamp.y = /table|bedside|floor|desk|lamp/i.test(lamp.name) && !/ceiling/i.test(lamp.name) ? 1.2 : 2.1;
  for (const room of mains) {
    const here = (rows) => rows.filter((row) => row.area && row.area === room.area);
    room.temps = room.area ? stock.temperature(room.area) : [];
    room.damps = room.area ? stock.humidity(room.area) : [];
    room.motion = here(stock.motion).map((row) => row.id);
    room.cameras = here(shown(stock.cameras)).map((row) => row.id);
  }
  pairContacts(home, stock.contacts);
  for (const opening of home.openings) if (hidden.has(opening.cover)) { delete opening.cover; opening.uncover = 1; }
  pairCovers(home, shown(stock.covers || []));
  const linked = new Set(home.openings.map((opening) => opening.sensor).filter(Boolean));
  home.contacts = stock.contacts.map((contact) => ({...contact, room:roomFor(contact)?.id || "", drawn:linked.has(contact.id)}));
  for (const opening of home.openings) if (opening.style === "garage" && opening.cover && !opening.sensor) {   // a garage door says itself whether it is open
    home.contacts.push({id:opening.cover, name:opening.name, area:"", door:1, room:opening.room, drawn:true, cover:1});
  }
  settle(home);
  return home;
}

/* A long garden would shrink the house, so the model draws no more than 30 metres of it. The
   plan itself keeps the true size. Everything is then centred on the house. */
export function squeeze(home) {
  const inside = home.rooms.filter((room) => !room.out), outside = home.rooms.filter((room) => room.out), LONG = 30;
  const low = [0, 1].map((i) => Math.min(...inside.map((room) => room.r[i]))), high = [2, 3].map((i) => Math.max(...inside.map((room) => room.r[i])));
  const before = low.map((v, i) => Math.min(1, LONG / Math.max(.01, v - Math.min(v, ...outside.map((room) => room.r[i])))));
  const after = high.map((v, i) => Math.min(1, LONG / Math.max(.01, Math.max(v, ...outside.map((room) => room.r[i + 2])) - v)));
  const at = (v, i) => v < low[i] ? low[i] - (low[i] - v) * before[i] : v > high[i] ? high[i] + (v - high[i]) * after[i] : v;
  const scale = (v, i) => v < low[i] ? before[i] : v > high[i] ? after[i] : 1;
  for (const row of [...home.lamps, ...home.lamps.flatMap((lamp) => lamp.also || []), ...home.things, ...home.cameras]) {
    const room = outside.find((r) => r.id === row.room);
    if (!room) continue;
    const [a, b, c, d] = room.r, to = room.r.map((v, i) => at(v, i % 2));
    row.p = [(at(a + (c - a) * row.p[0], 0) - to[0]) / (to[2] - to[0]), (at(b + (d - b) * row.p[1], 1) - to[1]) / (to[3] - to[1])];
  }
  for (const item of home.items) {
    const [a, b, c, d] = item.r, x = (a + c) / 2, z = (b + d) / 2, n = Math.max(.5, Math.min(scale(x, 0), scale(z, 1)));
    const X = at(x, 0), Z = at(z, 1), w = (c - a) / 2 * n, h = (d - b) / 2 * n;
    item.r = [X - w, Z - h, X + w, Z + h];
  }
  for (const room of outside) room.r = room.r.map((v, i) => at(v, i % 2));
  const middle = [0, 1].map((i) => (low[i] + high[i]) / 2);
  for (const row of [...home.rooms, ...home.stairs, ...home.items, ...(home.roofs || [])]) row.r = row.r.map((v, i) => v - middle[i % 2]);
  /* what stands in a garden stands on its ground: `lift` is how high that is there */
  forgetGround(home);
  for (const item of home.items) {
    item.lift = item.kind === "steps" ? 0 : groundOf(home, item.f).at((item.r[0] + item.r[2]) / 2, (item.r[1] + item.r[3]) / 2);
    if (item.lift) item.y = (item.y || 0) + item.lift;
  }
  for (const row of [...home.lamps, ...home.lamps.flatMap((lamp) => lamp.also || []), ...home.things, ...home.cameras]) {
    const room = outside.find((r) => r.id === row.room);
    row.lift = room ? groundOf(home, room.f).at(room.r[0] + (room.r[2] - room.r[0]) * row.p[0], room.r[1] + (room.r[3] - room.r[1]) * row.p[1]) : 0;
  }
  return home;
}

/* ---------- Pictures for things ---------- */
export const PICTURES = {
  bulb:"M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.3 1.1 2.2h5c0-.9.4-1.6 1.1-2.2A6 6 0 0 0 12 3z",
  kettle:"M7 20h9l1.5-11H6zM9 9a2.5 2.5 0 0 1 5 0M17 11h2.5v5H17M6 11 3.5 9.5",
  coffee:"M5 9h11v6a4 4 0 0 1-4 4H9a4 4 0 0 1-4-4zM16 10.5h2a2 2 0 0 1 0 4h-2M8.5 3v2.5M12.5 3v2.5",
  fan:"M12 12c0-4 .5-7 3-7s2.5 4-3 7zM12 12c4 0 7 .5 7 3s-4 2.5-7-3zM12 12c0 4-.5 7-3 7s-2.5-4 3-7zM12 12c-4 0-7-.5-7-3s4-2.5 7 3z",
  sun:"M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 3v1.5M12 19.5V21M3 12h1.5M19.5 12H21M5.6 5.6l1 1M17.4 17.4l1 1M18.4 5.6l-1 1M6.6 17.4l-1 1",
  wax:"M6 20h12M8 20v-5h8v5M12 11c-1.8-1.6-1.8-3.2 0-5 1.8 1.8 1.8 3.4 0 5z",
  heat:"M7 20c-2.5-3 2.5-5 0-8s2.5-5 0-8M12 20c-2.5-3 2.5-5 0-8s2.5-5 0-8M17 20c-2.5-3 2.5-5 0-8s2.5-5 0-8",
  camera:"M3 8.5 5 6h9l2 2.5v7L14 18H5l-2-2.5zM16 11l5-3v8l-5-3zM9.5 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5",
  plug:"M9 3v5M15 3v5M6.5 8h11v3a5.5 5.5 0 0 1-11 0zM12 16.5V21",
  mist:"M12 4c3 4 5 6.5 5 9a5 5 0 0 1-10 0c0-2.5 2-5 5-9z",
  water:"M12 20v-9M12 11c0-4-5-5-6-1M12 11c0-4 5-5 6-1M12 8c0-2.5-2-4-2-4M5 20h14",
  bed:"M3 18v-6h18v6M3 15h18M5 12V8h14v4M8 5c-1 1 1 1.5 0 3M12 5c-1 1 1 1.5 0 3M16 5c-1 1 1 1.5 0 3",
  light:"M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.3 1.1 2.2h5c0-.9.4-1.6 1.1-2.2A6 6 0 0 0 12 3zM9.5 19h5",
  warmth:"M10 13.5V5a2 2 0 0 1 4 0v8.5a4 4 0 1 1-4 0zM12 9v8",
  watch:"M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6zM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5",
  power:"M13 3 5 14h6l-1 7 8-11h-6z",
  tv:"M3 5h18v11H3zM12 16v4M8 20h8",
  washer:"M5 3h14v18H5zM12 9a4 4 0 1 0 0 8 4 4 0 0 0 0-8M8 6h1M12 6h4",
  cooker:"M5 3h14v18H5zM5 8h14M8 5.5h.5M12 5.5h.5M16 5.5h.5M8 12h8v5H8z",
  pause:"M8 5v14M16 5v14", play:"M7 4.5v15l12-7.5z", previous:"M18 5v14L8 12zM6 5v14", following:"M6 5v14l10-7zM18 5v14",
  speaking:"M4 10v4h3l5 4V6l-5 4zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11", story:"M4 5h16v14H4zM4 9h16M8 5v4M12 5v4M16 5v4M10.5 11.5v5l4-2.5z",
  mind:"M12 4v3M12 17v3M4 12h3M17 12h3M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M6.3 6.3l2.2 2.2M15.5 15.5l2.2 2.2M17.7 6.3l-2.2 2.2M8.5 15.5l-2.2 2.2",
  hush:"M4 10v4h3l5 4V6l-5 4zM16 9.5l5 5M21 9.5l-5 5",
  guest:"M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3.5 19c0-3 2.5-5 5.5-5s5.5 2 5.5 5M16 11a2.5 2.5 0 1 0 0-5M17.5 14.2c1.9.6 3 2.3 3 4.8",
  grid:"M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z",
  house:"M4 11.5 12 5l8 6.5M6 10v9h12v-9M10 19v-5h4v5",
  fit:"M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5",
  undo:"M8 5 4 9l4 4M4 9h10a5.5 5.5 0 0 1 0 11h-4",
  redo:"M16 5l4 4-4 4M20 9H10a5.5 5.5 0 0 0 0 11h4",
  alarm:"M12 3l7 2.5V11c0 4.5-3 8-7 10-4-2-7-5.5-7-10V5.5z",
  plus:"M12 5v14M5 12h14",
  send:"M4 12h15M13 6l6 6-6 6",
  music:"M9 18V6l10-2v11.5M9 18a2.5 2.5 0 1 1-2.5-2.5A2.5 2.5 0 0 1 9 18zM19 15.5a2.5 2.5 0 1 1-2.5-2.5 2.5 2.5 0 0 1 2.5 2.5z",
  speaker:"M7 3h10v18H7zM12 10.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7M12 6.5h.01",
  microwave:"M3 6h18v12H3zM15 6v12M18 9.5h.01M18 13h.01M5.5 8.5h7v7h-7z",
  toaster:"M5 18v-7a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v7zM8 8V4.5M12 8V4M16 8V4.5M19 13h2",
  purifier:"M8 21V6a4 4 0 0 1 8 0v15zM8 13h8M8 16h8M12 7.5h.01M4 9c1.5-1 1.5-3 0-4M20 9c-1.5-1-1.5-3 0-4",
  lamp:"M8 4h8l3 8H5zM12 12v8M8.5 20h7",
  vacuum:"M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5M5.5 8h13",
  tree:"M12 3 7 10h3l-4 6h12l-4-6h3zM12 16v5",
  more:"M5 12h.01M12 12h.01M19 12h.01M5 5h.01M12 5h.01M19 5h.01M5 19h.01M12 19h.01M19 19h.01",
  leave:"M14 4H6v16h8M10 12h11M17.5 8.5 21 12l-3.5 3.5",
  moon:"M19 14.5A7.5 7.5 0 0 1 9.5 5 7.5 7.5 0 1 0 19 14.5z",
  battery:"M4 8h14v8H4zM18 10.5h2.5v3H18M7 10.5v3",
  tools:"M14.5 6.5a4 4 0 0 1 5-1l-2.7 2.7 1.5 1.5L21 7a4 4 0 0 1-5.5 4.7L8 19.5 4.5 16l7.8-7.5a4 4 0 0 1 2.2-2z",
  exit:"M4 21V4h9v17M4 21h16M10 12.5h.01M16 9l4 3-4 3M20 12h-5",
  clock:"M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16M12 8v4.5l3 2",
  pin:"M9 3.5h6l-1 6 3 3.5H7l3-3.5zM12 13v7.5",
  star:"M12 4l2.4 5.2 5.6.7-4.1 3.8 1.1 5.6-5-2.8-5 2.8 1.1-5.6L4 9.9l5.6-.7z",
  scene:"M4 18h16M6 18a6 6 0 0 1 12 0M12 5v3M5 8.5l2 2M19 8.5l-2 2",
  smoke:"M7 20c-2-2 0-4 2-5s3-3 1-5M13 20c-2-2 0-4 2-5s3-3 1-5M8 6c1-2 3-2 4-3",
  blind:"M4 4h16M6 4v10h12V4M6 14h12M12 14v4M12 18h.01M6 7.5h12M6 11h12",
  curtains:"M3 4h18M5 4v16c3-2 4-9 5-16M19 4v16c-3-2-4-9-5-16",
  garage:"M4 20V9l8-5 8 5v11M7 20v-8h10v8M7 15h10M7 17.5h10",
  drop:"M12 4c3 4 5 6.5 5 9a5 5 0 0 1-10 0c0-2.5 2-5 5-9z",
  dishwasher:"M5 3h14v18H5zM5 8h14M8 5.5h.5M15 5.5h1M12 10.5v7M8.5 12l7 4M15.5 12l-7 4",
  oven:"M4 3h16v18H4zM4 8h16M7.5 11h9v6h-9zM8 5.5h.5M15.5 5.5h.5",
  hood:"M9 3h6v6l5 5H4l5-5zM4 14v3h16v-3M8 20h.01M12 20h.01M16 20h.01",
  mixer:"M6 21h12M8 21l-1-5h10l-1 5M7 16V7h10v9M10 7V4h4v3M10 12l4 2M14 12l-4 2",
  winecooler:"M6 3h12v18H6zM10 6h4c.6 3-.4 5-2 5s-2.6-2-2-5zM12 11v5M10.5 16h3",
  fireplace:"M3 5h18M5 5v15M19 5v15M3 20h18M12 9c2.8 2.6 3.6 4.4 3.6 6.2A3.6 3.6 0 0 1 12 19a3.6 3.6 0 0 1-3.6-3.8C8.4 13.8 9 12.7 10 12c.4 1 1 1.4 1.6 1.4C12.5 12 12.6 10.6 12 9z",
  boiler:"M7 5a5 3 0 0 1 10 0v13H7zM9 18v3M15 18v3M10 14h4M12 8c1.3 1.5 1.3 2.5 0 3.2-1.3-.7-1.3-1.7 0-3.2z",
  aircon:"M3 5h18v7H3zM6 9.5h12M7 15c0 2-1.5 2-1.5 4M12 15v4.5M17 15c0 2 1.5 2 1.5 4",
  console:"M7 8h10a4 4 0 0 1 4 4c0 3-1 5-2.5 5S16 14.5 14.5 14.5h-5C8 14.5 7 17 5.5 17S3 15 3 12a4 4 0 0 1 4-4zM8 10v3M6.5 11.5h3M15.5 11h.01M17.5 12.5h.01",
  walltablet:"M3 6h18v12H3zM6 9h6M6 12h4M16.5 9.5a2 2 0 1 0 .01 0",
  wallspeaker:"M12 4a8 8 0 1 0 .01 0M12 8.5a3.5 3.5 0 1 0 .01 0M12 17.5h.01",
  panel:"M4 5h16v14H4zM7 8h4v3H7zM13 8h4M13 10.5h4M7 14h10M7 16.5h6",
  rack:"M5 3h14v18H5zM5 9h14M5 15h14M8 6h.01M8 12h.01M8 18h.01M11 6h5M11 12h5M11 18h5",
  softener:"M6 7h12v14H6zM8 3h8v4H8zM12 11c1.6 2 2.3 3 2.3 4.2a2.3 2.3 0 0 1-4.6 0C9.7 14 10.4 13 12 11z",
  mower:"M3 16v-3l4-5h7l6 5v3M6.5 14.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4M17.5 14.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4M8.5 16.5h7M9 8l1.5 4H20",
  solar:"M6 6h12l3 11H3zM4.5 11.5h15M10 6l-1 11M14 6l1 11M12 17v3M9 20h6",
  car:"M3 16v-4l2-1 2-5h10l2 5 2 1v4zM5 11h14M7 14h.01M17 14h.01M5 16v2.5M19 16v2.5",
  check:"M5 12.5l4.5 4.5L19 7.5",
};
const BY_THING = [
  [/kettle|wasserkocher|bouilloire|hervidor/i, "kettle"], [/coffee|kaffee|café|caffè|koffie/i, "coffee"], [/fan\b|purifier|ventilator/i, "fan"],
  [/\buv\b/i, "sun"], [/wax|candle|melt/i, "wax"], [/blanket|\bbed\b/i, "bed"], [/heater|radiator|heating|heizung/i, "heat"],
  [/humidifier|diffuser|vapori[sz]er|mist/i, "mist"], [/fountain|pump|sprinkler|irrigation/i, "water"],
];
export const pictureOf = (thing) => BY_THING.find(([re]) => re.test(thing.name))?.[1] || (thing.id.startsWith("fan.") ? "fan" : "plug");
export const picture = (key) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${PICTURES[key] || PICTURES.plug}"/></svg>`;
