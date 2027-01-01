/* Opt-in interior polygon geometry foundation. The existing cardinal wall
 * model stays in use until its rendering, opening and interaction consumers
 * have migrated. These functions never mutate saved layouts. Polygon edges
 * use the original vertex ordinal, rather than a transient generated run.
 */
import {validOutline, inShape} from "./sentient-dashboard-house-ground.js";
const EPS=1e-7, SQUARE=[[0,0],[1,0],[1,1],[0,1]], SIDES=["N","E","S","W"];
const sub=(a,b)=>[a[0]-b[0],a[1]-b[1]], dot=(a,b)=>a[0]*b[0]+a[1]*b[1],
  cross=(a,b)=>a[0]*b[1]-a[1]*b[0], orient=(a,b,c)=>cross(sub(b,a),sub(c,a)),
  scale=(p,k)=>p.map(n=>n*k), add=(a,b)=>a.map((n,i)=>n+b[i]), lerp=(a,b,u)=>add(a,scale(sub(b,a),u));
export const polygonArea=points=>points.reduce((sum,p,i)=>sum+cross(p,points[(i+1)%points.length]),0)/2;
const bounds=points=>[0,1,0,1].map((i,k)=>Math[k<2?"min":"max"](...points.map(p=>p[i])));
const strictOverlap=(a,b)=>Math.min(a[2],b[2])-Math.max(a[0],b[0])>EPS&&Math.min(a[3],b[3])-Math.max(a[1],b[1])>EPS;

/* Normalised polygon must use its full declared rectangle. No silently
   extending, moving or clipping a saved room. Collinear vertices remain
   valid source edges but are removed for triangulation alone. */
export function interiorOutline(room) {
  if(!room||room.out||!Array.isArray(room.r)||room.r.length!==4||!room.r.every(Number.isFinite))return null;
  const [a,b,c,d]=room.r;if(c-a<.05||d-b<.05)return null;
  const shape=room.shape??SQUARE;
  if(!Array.isArray(shape)||!shape.every(p=>Array.isArray(p)&&p.length===2&&p.every(v=>Number.isFinite(v)&&v>=0&&v<=1))||!validOutline(shape))return null;
  // The two halves of an angled room share the original rectangle, so neither need reach all its sides.
  if(!room.angle_pair&&bounds(shape).some((n,i)=>Math.abs(n-[0,0,1,1][i])>EPS))return null;
  const points=shape.map(([x,z])=>[a+(c-a)*x,b+(d-b)*z]);
  return Math.abs(polygonArea(points))>EPS?points:null;
}

/* Ear clipping for a simple, concave outline, either winding. Coordinates
   remain untouched; output has positive 2D area (reverse for a +Y mesh). */
export function triangulateInterior(points) {
  if(!Array.isArray(points)||points.length<3)return null;
  let rest=points.map(p=>[...p]), triangles=[];
  if(polygonArea(rest)<0)rest.reverse();
  let changed=true;
  while(changed&&rest.length>3){
    changed=false;
    for(let i=0;i<rest.length;i++){
      const a=rest.at(i-1),b=rest[i],c=rest[(i+1)%rest.length];
      if(Math.abs(orient(a,b,c))<=EPS&&dot(sub(b,a),sub(b,c))<=EPS){rest.splice(i,1);changed=true;break;}
    }
  }
  const inTri=(p,a,b,c)=>orient(a,b,p)>=-EPS&&orient(b,c,p)>=-EPS&&orient(c,a,p)>=-EPS;
  while(rest.length>3){
    let clipped=false;
    for(let i=0;i<rest.length;i++){
      const a=rest.at(i-1),b=rest[i],c=rest[(i+1)%rest.length];
      if(orient(a,b,c)<=EPS||rest.some((p,k)=>k!==i&&k!==(i+rest.length-1)%rest.length&&k!==(i+1)%rest.length&&inTri(p,a,b,c)))continue;
      triangles.push([a,b,c]);rest.splice(i,1);clipped=true;break;
    }
    if(!clipped)return null;
  }
  if(orient(...rest)<=EPS)return null;
  triangles.push(rest);
  const total=triangles.reduce((sum,t)=>sum+polygonArea(t),0);
  return Math.abs(total-Math.abs(polygonArea(points)))<=Math.max(EPS,total*EPS)?triangles:null;
}

/* Convex triangle clip is used to distinguish legal touching boundaries
   from actual overlap (including identical rooms or thin collinear overlap
   where none of the vertices lies strictly inside the other room). */
function intersectTriangle(a,b){
  let result=a;
  for(let i=0;i<3&&result.length;i++){
    const x=b[i],y=b[(i+1)%3],next=[];
    for(let k=0;k<result.length;k++){
      const p=result[k],q=result[(k+1)%result.length],u=orient(x,y,p),v=orient(x,y,q);
      if(u>=-EPS)next.push(p);
      if((u<-EPS)!==(v<-EPS)&&Math.abs(u-v)>EPS)next.push(lerp(p,q,u/(u-v)));
    }
    result=next;
  }
  return result.length>=3?Math.abs(polygonArea(result)):0;
}

export function interiorFloorGeometry(home,floor) {
  const rooms=home.rooms.filter(r=>r.f===floor&&!r.out), shapes=[];
  for(const room of rooms){
    const points=interiorOutline(room),triangles=points&&triangulateInterior(points);
    if(!triangles)return {ok:false,reason:"invalid_outline",rooms:[room.id]};
    shapes.push({room,points,triangles,bounds:bounds(points)});
  }
  for(let i=0;i<shapes.length;i++)for(let j=i+1;j<shapes.length;j++){
    const a=shapes[i],b=shapes[j];
    if(!strictOverlap(a.bounds,b.bounds))continue;
    if(a.triangles.some(t=>b.triangles.some(u=>strictOverlap(bounds(t),bounds(u))&&intersectTriangle(t,u)>EPS)))
      return {ok:false,reason:"overlapping_rooms",rooms:[a.room.id,b.room.id]};
  }
  // Canonical supporting line is independent of which room supplied it or
  // how a polygon is wound. Split overlapping collinear spans once, so two
  // rooms sharing a diagonal wall never produce two overlapping meshes.
  const lines=[],edges=[];
  for(const {room,points} of shapes){
    const ccw=polygonArea(points)>0;
    for(let edge=0;edge<points.length;edge++){
      const from=points[edge],to=points[(edge+1)%points.length],d=sub(to,from),length=Math.hypot(...d),
        along=scale(d,1/length),out=ccw?[along[1],-along[0]]:[-along[1],along[0]],
        axis=along[0]<-EPS||Math.abs(along[0])<=EPS&&along[1]<0?scale(along,-1):along,
        normal=[-axis[1],axis[0]],off=dot(normal,from);
      const ref={room,edge,from,to,length,out};
      let line=lines.find(g=>Math.abs(cross(g.axis,axis))<EPS&&Math.abs(dot(g.normal,from)-g.off)<EPS&&Math.abs(dot(g.normal,to)-g.off)<EPS);
      if(!line){line={axis,normal,off,spans:[]};lines.push(line);}
      const start=dot(line.axis,from),end=dot(line.axis,to);
      line.spans.push({ref,start,end,lo:Math.min(start,end),hi:Math.max(start,end)});
      edges.push(ref);
    }
  }
  const walls=[];
  const family=room=>room.of||room.id;
  for(const line of lines){
    const sorted=line.spans.flatMap(s=>[s.lo,s.hi]).sort((a,b)=>a-b),cuts=sorted.filter((v,i)=>!i||v-sorted[i-1]>EPS);
    const point=v=>add(scale(line.axis,v),scale(line.normal,line.off));
    for(let i=1;i<cuts.length;i++){
      const a=cuts[i-1],b=cuts[i];if(b-a<=EPS)continue;
      const spans=line.spans.filter(s=>s.lo<=a+EPS&&s.hi>=b-EPS);
      if(!spans.length)continue;
      if(spans.length>2)return {ok:false,reason:"non_manifold_wall",rooms:spans.map(s=>s.ref.room.id)};
      if(spans.length===2&&family(spans[0].ref.room)===family(spans[1].ref.room))continue;
      const sources=spans.map(s=>({...s.ref,t0:(a-s.start)/(s.end-s.start),t1:(b-s.start)/(s.end-s.start)}));
      walls.push({from:point(a),to:point(b),length:b-a,outer:spans.length===1,rooms:sources.map(s=>s.room),sources});
    }
  }
  return {ok:true,shapes,edges,walls};
}

/* Resolve an opening only against its owning original edge and a single
   actual wall run. Legacy cardinal opening offsets run in increasing x/z,
   unlike the south/west polygon winding. No guessing after a topology edit. */
export function polygonOpening(geometry, opening, margin=.05){
  if(!geometry?.ok||!Number.isFinite(opening?.at)||opening.at<0||opening.at>1||!Number.isFinite(opening.w)||opening.w<=0)return null;
  const original=geometry.shapes.find(s=>s.room.id===opening.room)?.room;
  if(!original)return null;
  const legacy=opening.edge===undefined&&!original.shape,edge=legacy?SIDES.indexOf(opening.side):opening.edge;
  if(!Number.isInteger(edge)||edge<0)return null;
  const ref=geometry.edges.find(s=>s.room===original&&s.edge===edge);
  if(!ref)return null;
  const at=legacy&&(opening.side==="S"||opening.side==="W")?1-opening.at:opening.at,
    half=opening.w/(2*ref.length),clear=margin/ref.length;
  const run=geometry.walls.find(w=>w.sources.some(s=>s.room===original&&s.edge===edge&&at-half-clear>=Math.min(s.t0,s.t1)-EPS&&at+half+clear<=Math.max(s.t0,s.t1)+EPS));
  if(!run)return null;
  return {run,room:original,edge,centre:lerp(ref.from,ref.to,at),from:lerp(ref.from,ref.to,at-half),to:lerp(ref.from,ref.to,at+half),out:ref.out};
}

export function polygonRoomAt(geometry,x,z) {
  if(!geometry?.ok||!Number.isFinite(x)||!Number.isFinite(z))return null;
  return geometry.shapes.find(({points})=>inShape(points,x,z))?.room??null;
}

/* Partition each canonical wall run around its exact openings. Every opening
   must resolve; otherwise no partially trustworthy mesh is returned. */
export function polygonWallPanels(geometry,openings=[],height=2.4,sill=.72,lintel=2) {
  if(!geometry?.ok||![height,sill,lintel].every(Number.isFinite)||sill<0||lintel<=sill||height<lintel)return {ok:false,reason:"invalid_geometry"};
  const runs=geometry.walls.map(wall=>({wall,holes:[],panels:[]}));
  for(const opening of openings){
    const resolved=polygonOpening(geometry,opening);
    if(!resolved)return {ok:false,reason:"invalid_opening",opening:opening.id};
    const row=runs.find(r=>r.wall===resolved.run),axis=scale(sub(row.wall.to,row.wall.from),1/row.wall.length),
      along=p=>dot(sub(p,row.wall.from),axis),a=along(resolved.from),b=along(resolved.to),
      hole={id:opening.id,a:Math.min(a,b),b:Math.max(a,b),y0:opening.door?0:sill,y1:lintel,opening,resolved};
    if(row.holes.some(h=>Math.min(h.b,hole.b)-Math.max(h.a,hole.a)>EPS&&Math.min(h.y1,hole.y1)-Math.max(h.y0,hole.y0)>EPS))
      return {ok:false,reason:"overlapping_openings",opening:opening.id};
    row.holes.push(hole);
  }
  for(const row of runs){
    const xs=[...new Set([0,row.wall.length,...row.holes.flatMap(h=>[h.a,h.b])])].sort((a,b)=>a-b),
      ys=[...new Set([0,height,...row.holes.flatMap(h=>[h.y0,h.y1])])].sort((a,b)=>a-b);
    for(let i=1;i<xs.length;i++)for(let j=1;j<ys.length;j++){
      const a=xs[i-1],b=xs[i],y0=ys[j-1],y1=ys[j],x=(a+b)/2,y=(y0+y1)/2;
      if(b-a<=EPS||y1-y0<=EPS||row.holes.some(h=>x>h.a&&x<h.b&&y>h.y0&&y<h.y1))continue;
      row.panels.push({a,b,y0,y1});
    }
  }
  return {ok:true,runs,height};
}

/* World-space triangles for floors and wall surfaces. Material/room
   ownership accompanies the triangles, so callers can preserve per-room
   finishes and lighting. Thickness is rendered on both sides and around
   apertures. Junction mitres remain a separate structural concern. */
export function polygonMeshData(geometry,panels,thickness=.09){
  if(!geometry?.ok||!panels?.ok||!Number.isFinite(thickness)||thickness<.01||thickness>.5)return null;
  const vertices=[],normals=[],indices=[],faces=[];
  const face=(points,n,meta)=>{
    const first=vertices.length/3, start=indices.length;
    for(const p of points){vertices.push(...p);normals.push(...n);}
    // Orient the winding toward the declared normal, not an arbitrary room's winding.
    const [a,b,c]=points,u=b.map((v,i)=>v-a[i]),w=c.map((v,i)=>v-a[i]),
      cross3=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]],
      forward=cross3.reduce((sum,v,i)=>sum+v*n[i],0)>0;
    for(let i=2;i<points.length;i++)forward?indices.push(first,first+i-1,first+i):indices.push(first,first+i,first+i-1);
    faces.push({...meta,start,count:indices.length-start});
  };
  for(const shape of geometry.shapes)for(const tri of shape.triangles){
    face(tri.map(([x,z])=>[x,0,z]),[0,1,0],{kind:"floor",room:shape.room.id});
    face(tri.map(([x,z])=>[x,panels.height,z]),[0,-1,0],{kind:"ceiling",room:shape.room.id});
  }
  for(const {wall,holes,panels:solid} of panels.runs){
    const axis=scale(sub(wall.to,wall.from),1/wall.length),normal=[axis[1],-axis[0]],
      point=(u,y,side)=>{const p=add(add(wall.from,scale(axis,u)),scale(normal,side*thickness/2));return [p[0],y,p[1]];},
      owners=side=>wall.sources.find(s=>dot(s.out,normal)*side<0),meta=side=>{
        const source=owners(side);return {kind:"wall",room:source?.room.id??wall.rooms[0].id,edge:source?.edge??wall.sources[0].edge,outer:!source};
      };
    for(const p of solid)for(const side of [-1,1])
      face([point(p.a,p.y0,side),point(p.b,p.y0,side),point(p.b,p.y1,side),point(p.a,p.y1,side)],
        [normal[0]*side,0,normal[1]*side],meta(side));
    const cap=(a,b,y,n)=>face([point(a,y,-1),point(b,y,-1),point(b,y,1),point(a,y,1)],n,{kind:"wall_cap",room:wall.rooms[0].id});
    const jamb=(u,y0,y1,n,kind="wall_cap")=>face([point(u,y0,-1),point(u,y0,1),point(u,y1,1),point(u,y1,-1)],n,{kind,room:wall.rooms[0].id});
    cap(0,wall.length,panels.height,[0,1,0]);
    jamb(0,0,panels.height,[-axis[0],0,-axis[1]]);
    jamb(wall.length,0,panels.height,[axis[0],0,axis[1]]);
    for(const hole of holes){
      jamb(hole.a,hole.y0,hole.y1,[axis[0],0,axis[1]],"opening_reveal");
      jamb(hole.b,hole.y0,hole.y1,[-axis[0],0,-axis[1]],"opening_reveal");
      cap(hole.a,hole.b,hole.y1,[0,-1,0]);
      if(hole.y0>0)cap(hole.a,hole.b,hole.y0,[0,1,0]);
    }
  }
  return {vertices,normals,indices,faces};
}

/* Actual segment intersection for lighting and camera rays, with an aperture
   only when its measured wall position AND height match. */
export function polygonWallOcclusion(panels,from,to,closed=false){
  if(!panels?.ok||!from.every(Number.isFinite)||!to.every(Number.isFinite))return null;
  const start=[from[0],from[2]],delta=[to[0]-from[0],to[2]-from[2]],dy=to[1]-from[1];
  let nearest=null;
  for(const row of panels.runs){
    const {wall}=row,span=sub(wall.to,wall.from),off=sub(wall.from,start),den=cross(delta,span);
    if(Math.abs(den)<EPS)continue;
    const t=cross(off,span)/den,u=cross(off,delta)/den,y=from[1]+dy*t;
    if(t<=EPS||t>=1-EPS||u<-EPS||u>1+EPS||y<0||y>panels.height||nearest&&t>=nearest.t)continue;
    const along=u*wall.length;
    if(row.holes.some(h=>along>h.a+EPS&&along<h.b-EPS&&y>h.y0+EPS&&y<h.y1-EPS&&!(closed&&h.opening?.door&&h.b-h.a<1.3)))continue;
    nearest={wall,t,point:[from[0]+delta[0]*t,y,from[2]+delta[1]*t]};
  }
  return nearest;
}

const ANGLES=[
  [[[0,0],[1,0],[0,1]],[[1,0],[1,1],[0,1]]],
  [[[0,0],[1,0],[1,1]],[[0,0],[1,1],[0,1]]]
];
/* An angled room is two convex rooms filling their original rectangle, with one
   straight wall between them from any point on its outline to any other. The
   enclosing building therefore remains orthogonal. Corner to corner is where
   the wall starts out. */
export const diagonalShapes=which=>ANGLES[which]?.map(s=>s.map(p=>[...p]))??null;
// Which of the rectangle's sides (top, right, bottom, left) a point of its outline is on, as fractions.
const sidesOf=([x,y])=>x<-EPS||x>1+EPS||y<-EPS||y>1+EPS?[]:
  [Math.abs(y),Math.abs(x-1),Math.abs(y-1),Math.abs(x)].flatMap((gap,side)=>gap<=EPS?[side]:[]);
// How far round the outline a point is: a corner at each whole number.
const roundTo=([x,y])=>Math.abs(y)<=EPS?x:Math.abs(x-1)<=EPS?1+y:Math.abs(y-1)<=EPS?3-x:4-y;
const samePoint=(a,b)=>Math.abs(a[0]-b[0])<=EPS&&Math.abs(a[1]-b[1])<=EPS;
const sameShape=(a,b)=>a.length===b.length&&a.some((_,k)=>a.every((p,i)=>samePoint(p,b[(i+k)%b.length])));

/* The two shapes either side of a wall from `from` to `to`, or null where it would leave one of them empty. */
export function splitShapes(from,to){
  const a=sidesOf(from),b=sidesOf(to);
  if(!a.length||!b.length||a.some(side=>b.includes(side)))return null;
  const between=(p,q)=>{
    const start=roundTo(p),span=(roundTo(q)-start+4)%4;
    return SQUARE.map((corner,i)=>[(i-start+4)%4,corner]).filter(([d])=>d>EPS&&d<span-EPS).sort((x,y)=>x[0]-y[0]).map(([,corner])=>[...corner]);
  };
  return [[[...from],...between(from,to),[...to]],[[...to],...between(to,from),[...from]]];
}

/* Where the wall of a saved pair starts and ends, or null when the two aren't a pair. */
export function wallEnds(first,second){
  if(!Array.isArray(first)||!Array.isArray(second))return null;
  const shared=first.map(p=>second.some(q=>samePoint(p,q)));
  if(shared.filter(Boolean).length!==2)return null;
  const i=first.findIndex((_,k)=>shared[k]&&shared[(k+1)%first.length]);
  if(i<0)return null;
  const ends=[first[(i+1)%first.length],first[i]],halves=splitShapes(...ends);
  return halves&&sameShape(first,halves[0])&&sameShape(second,halves[1])?ends.map(p=>[...p]):null;
}

/* The point of a room's outline nearest to a spot, as fractions: a corner when it is within `snap` metres of one. */
export function outlinePoint([a,b,c,d],x,z,snap=.15){
  const within=(v,size)=>{const m=Math.max(0,Math.min(size,v));return m<=snap?0:m>=size-snap?1:+(m/size).toFixed(4);},
    u=within(x-a,c-a),v=within(z-b,d-b);
  return [[Math.abs(z-b),[u,0]],[Math.abs(x-c),[1,v]],[Math.abs(z-d),[u,1]],[Math.abs(x-a),[0,v]]].sort((p,q)=>p[0]-q[0])[0][1];
}

export const middleOfOutline=points=>[0,1].map(i=>points.reduce((sum,p)=>sum+p[i],0)/points.length);

// Only unlinked free-standing pieces; exact rotated footprint must clear each wall.
export const ANGLE_FURNITURE=new Set(["sofa","corner","armchair","footstool","officechair","low","bookcase","cabinet","table","chair","bed","bunk","bedside","wardrobe","drawers","desk","cot","plant","shoerack","coatstand","laundrybasket","cattree","littertray","dressingtable","sidetable","standingmirror","uprightpiano","workbench","toolchest"]);
export const ANGLE_KINDS=new Set(["none","plain","living","dining","bedroom","kids","study","bath","kitchen"]);
const furnitureCorners=piece=>{
  const [a,b,c,d]=piece.r,cx=(a+c)/2,cz=(b+d)/2,points=[[a,b],[c,b],[c,d],[a,d]];
  return piece.turn%2?points.map(([x,z])=>[cx+(x-cx-z+cz)/Math.SQRT2,cz+(x-cx+z-cz)/Math.SQRT2]):points;
};
export function angledFurnitureFits(room,piece){
  if(!room?.angle_pair||!piece||room.f!==piece.f||!ANGLE_FURNITURE.has(piece.kind)||piece.device||piece.start||piece.power_sensor||(["bed","desk"].includes(piece.kind)&&!piece.undevice))return false;
  const outline=interiorOutline(room);
  if(!outline)return false;
  const sign=Math.sign(polygonArea(outline));
  // An angled room is convex, so every footprint corner inside all its inward
  // half-planes proves the whole piece clears the physical 0.09m walls.
  return furnitureCorners(piece).every(p=>outline.every((a,i)=>{
    const b=outline[(i+1)%outline.length],edge=sub(b,a);
    return sign*orient(a,b,p)>=.05*Math.hypot(...edge)-EPS;
  }));
}
export const angleItemTouches=(room,piece)=>room.f===piece.f&&strictOverlap(room.r,bounds(furnitureCorners(piece)));
export const angledFurnitureRoom=(home,piece)=>home.rooms.find(r=>angledFurnitureFits(r,piece))||null;

export function diagonalPairs(home,floor){
  const rooms=home.rooms.filter(r=>r.f===floor&&!r.out),shaped=rooms.filter(r=>r.shape||r.angle_pair),groups=new Map();
  for(const r of shaped){
    if(typeof r.angle_pair!=="string"||!r.own||!ANGLE_KINDS.has(r.kind)||r.of||r.area||r.hub||r.turn||!interiorOutline(r))return {ok:false,reason:"unsupported_angled_room"};
    if(!groups.has(r.angle_pair))groups.set(r.angle_pair,[]);groups.get(r.angle_pair).push(r);
  }
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  for(const pair of groups.values()){
    if(pair.length!==2||!pair.some(q=>q.id===q.angle_pair)||!same(pair[0].r,pair[1].r)||!wallEnds(pair[0].shape,pair[1].shape))
      return {ok:false,reason:"unsupported_angled_pair"};
  }
  if(!shaped.length)return {ok:true,groups};
  if(home.stairs?.some(o=>(o.f===floor||o.f+1===floor))||rooms.some(r=>r.kind==="well"))return {ok:false,reason:"angled_floor_stairs"};
  const ids=new Set(shaped.map(r=>r.id));
  if(home.openings?.some(o=>ids.has(o.room))||Object.values(home.places||{}).some(p=>ids.has(p.room)||p.also?.some(d=>ids.has(d.room))))return {ok:false,reason:"angled_room_openings_or_devices"};
  if(home.items?.some(o=>o.f===floor&&shaped.some(r=>angleItemTouches(r,o))&&!angledFurnitureRoom(home,o)))return {ok:false,reason:"angled_room_furniture"};
  const geometry=interiorFloorGeometry(home,floor);
  return geometry.ok?{ok:true,groups,geometry}:geometry;
}

/* Rectangular outside envelope of the first supported polygon pairs is still
   drawn by the established closed-shell renderer. No diagonal exterior is
   accepted by this adapter. */
export function polygonCardinalOuter(geometry){
  if(!geometry?.ok)return null;
  const outer=[];
  for(const w of geometry.walls.filter(w=>w.outer)){
    const dx=w.to[0]-w.from[0],dz=w.to[1]-w.from[1],x=Math.abs(dz)<EPS;
    if(!x&&Math.abs(dx)>=EPS)return null;
    const i=x?0:1,j=1-i,source=w.sources[0];
    outer.push({o:x?"x":"z",c:w.from[j],a:Math.min(w.from[i],w.to[i]),b:Math.max(w.from[i],w.to[i]),outer:true,rooms:w.rooms,holes:[],out:source.out});
  }
  return outer;
}
