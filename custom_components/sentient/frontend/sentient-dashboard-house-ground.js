/* The ground outside: gardens of any shape, some parts higher than others, and the steps between them. Also which flight of the stairs
 * is on which floor. Only geometry, worked out from the plan; the model draws it and the layout editor uses the same sums.
 *
 * A yard is a room with `out`. shape: its corners, each a fraction (0 to 1) of its box, or the whole box without one. up: how high
 * its ground is in metres, against the floor of the house. A part of a garden (`of`) lies on top of the rest of it, higher or lower.
 */
const SQUARE = [[0, 0], [1, 0], [1, 1], [0, 1]];
export const MAX_CORNERS = 24;
// Keep the same normalised outline checks as dashboard.py. No crossing, touching non-neighbours,
// retraced edge, repeated vertex or zero-area shape. Concave and collinear forward edges are valid.
export function validOutline(points) {
  const n = points.length, eps = 1e-8;
  if (n < 3 || n > MAX_CORNERS || points.some((p) => p.length !== 2 || !p.every(Number.isFinite))) return false;
  const cross = (a,b,c) => (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  const on = (a,b,c) => Math.abs(cross(a,b,c)) <= eps && c.every((v,k) => v >= Math.min(a[k],b[k])-eps && v <= Math.max(a[k],b[k])+eps);
  const meets = (a,b,c,d) => {
    const [u,v,w,x] = [cross(a,b,c),cross(a,b,d),cross(c,d,a),cross(c,d,b)];
    return ((u>eps && v < -eps || u < -eps && v>eps) && (w>eps && x < -eps || w < -eps && x>eps)) || on(a,b,c) || on(a,b,d) || on(c,d,a) || on(c,d,b);
  };
  let area = 0;
  for (let i=0;i<n;i++) {
    const a=points[i], b=points[(i+1)%n], c=points[(i+2)%n];
    if (Math.hypot(b[0]-a[0],b[1]-a[1]) <= eps) return false;
    if (Math.abs(cross(a,b,c)) <= eps && (a[0]-b[0])*(c[0]-b[0])+(a[1]-b[1])*(c[1]-b[1]) > eps) return false;
    area += a[0]*b[1]-b[0]*a[1];
    for (let j=i+2;j<n;j++) {
      if (i===0 && j===n-1) continue;
      if (meets(a,b,points[j],points[(j+1)%n])) return false;
    }
  }
  return Math.abs(area)>eps;
}

export const DROP = .2;   // the plate the house stands on: how thick it is

export const cornersOf = ({r:[a, b, c, d], shape}) => (shape || SQUARE).map(([u, v]) => [a + (c - a) * u, b + (d - b) * v]);
export function inShape(points, x, z) {
  let is = false;
  for (let i = 0, k = points.length - 1; i < points.length; k = i++) {
    const [ax, az] = points[i], [bx, bz] = points[k];
    if (az > z !== bz > z && x < (bx - ax) * (z - az) / (bz - az) + ax) is = !is;
  }
  return is;
}
/* Is this point of the plan in the room? In a garden with a shape of its own, not just in its box. */
export const holds = (room, x, z) => x > room.r[0] && x < room.r[2] && z > room.r[1] && z < room.r[3] && (!room.shape || inShape(cornersOf(room), x, z));
/* Precisely place a decorative floor item. The saved box already includes
   quarter-turn swaps; odd turns add the same 45-degree swing as the model.
   This validates the footprint, not just its centre or unturned bounding box. */
function footprint(r,turn=0) {
  const middle=[(r[0]+r[2])/2,(r[1]+r[3])/2], rotate=([x,z])=>turn%2?[
    middle[0]+(x-middle[0]-z+middle[1])*Math.SQRT1_2,middle[1]+(x-middle[0]+z-middle[1])*Math.SQRT1_2]:[x,z];
  return [[r[0],r[1]],[r[2],r[1]],[r[2],r[3]],[r[0],r[3]]].map(rotate);
}
function inClosed(points,p) {
  if(inShape(points,...p)) return true;
  return points.some((a,i)=>{const b=points[(i+1)%points.length],dx=b[0]-a[0],dz=b[1]-a[1],len=Math.hypot(dx,dz);
    return len>0&&Math.abs(dx*(p[1]-a[1])-dz*(p[0]-a[0]))/len<1e-6&&p.every((v,k)=>v>=Math.min(a[k],b[k])-1e-6&&v<=Math.max(a[k],b[k])+1e-6);});
}
// Does an outline edge travel through the interior of the oriented rectangle?
// A concave notch may enter it even if all four corners appear to be inside.
function cutsPiece(a,b,r,turn) {
  const [x,z]=[(r[0]+r[2])/2,(r[1]+r[3])/2],local=([u,v])=>turn%2?[x+(u-x+v-z)*Math.SQRT1_2,z+(v-z-u+x)*Math.SQRT1_2]:[u,v];
  a=local(a);b=local(b);let lo=0,hi=1;
  for(let i=0;i<2;i++) {
    const start=r[i]+1e-6,end=r[i+2]-1e-6,delta=b[i]-a[i];
    if(Math.abs(delta)<1e-9) {if(a[i]<=start||a[i]>=end)return false;continue;}
    const p=(start-a[i])/delta,q=(end-a[i])/delta;lo=Math.max(lo,Math.min(p,q));hi=Math.min(hi,Math.max(p,q));
  }
  return hi-lo>1e-8;
}
function footprintsOverlap(a,b,tolerance=.03) {
  // A separating axis from either rectangle is sufficient; touching and the
  // existing editor's 3 cm tolerance are not an overlap.
  const axes=[a,b].flatMap((p)=>p.slice(0,2).map((v,i)=>{const q=p[i+1],dx=q[0]-v[0],dz=q[1]-v[1],len=Math.hypot(dx,dz);return [-dz/len,dx/len];}));
  return axes.every((axis)=>{const u=a.map(p=>p[0]*axis[0]+p[1]*axis[1]),v=b.map(p=>p[0]*axis[0]+p[1]*axis[1]);return Math.min(Math.max(...u),Math.max(...v))-Math.max(Math.min(...u),Math.min(...v))>tolerance;});
}
/* A measured indoor extension must not cover mapped outdoor ground, even
   when only a narrow concave edge crosses it. Use the actual outline and
   allow edge contact without inventing an overlap in an empty recess. */
export function rectOverlapsOutline(rect, outline) {
  const inside=([x,z])=>x>rect[0]+1e-6&&x<rect[2]-1e-6&&z>rect[1]+1e-6&&z<rect[3]-1e-6;
  return outline.some((p,i)=>inside(p)||cutsPiece(p,outline[(i+1)%outline.length],rect,0))
    ||inShape(outline,(rect[0]+rect[2])/2,(rect[1]+rect[3])/2);
}
export function rectOverlapsPiece(rect,piece) {
  return rectOverlapsOutline(rect,footprint(piece.r,piece.turn||0));
}
// Small, bounded polygon checks for a single measured corner. Swept
// triangles cover all change to the two incident edges, without sampling a
// whole garden or changing the renderer's ordinary geometry.
const vector=(a,b)=>[b[0]-a[0],b[1]-a[1]];
const cross=(a,b)=>a[0]*b[1]-a[1]*b[0];
const turns=(a,b,c)=>cross(vector(a,b),vector(a,c));
const boundary=(ring,p)=>ring.some((a,i)=>{
  const b=ring[(i+1)%ring.length],len=Math.hypot(...vector(a,b));
  return len>0&&Math.abs(turns(a,b,p))/len<1e-6&&p.every((v,k)=>v>=Math.min(a[k],b[k])-1e-6&&v<=Math.max(a[k],b[k])+1e-6);
});
const strict=(ring,p)=>!boundary(ring,p)&&inShape(ring,...p);
const overlapsTriangle=(triangle,ring)=>{
  const mid=[0,1].map(k=>triangle.reduce((n,p)=>n+p[k],0)/3);
  const midpoints=ring=>ring.map((p,i)=>p.map((v,k)=>(v+ring[(i+1)%ring.length][k])/2));
  return strict(ring,mid)||[...triangle,...midpoints(triangle)].some(p=>strict(ring,p))
    ||[...ring,...midpoints(ring)].some(p=>strict(triangle,p))
    ||triangle.some((a,i)=>ring.some((b,j)=>{
      const c=triangle[(i+1)%3],d=ring[(j+1)%ring.length],u=turns(a,c,b),v=turns(a,c,d),w=turns(b,d,a),x=turns(b,d,c);
      return (u>1e-8&&v< -1e-8||u< -1e-8&&v>1e-8)&&(w>1e-8&&x< -1e-8||w< -1e-8&&x>1e-8);
    }));
};
function edgeInside(ring,a,b) {
  if(!inClosed(ring,a)||!inClosed(ring,b))return false;
  const v=vector(a,b),length=v[0]**2+v[1]**2,steps=[0,1];
  if(length<1e-12)return true;
  for(let i=0;i<ring.length;i++){
    const p=ring[i],q=ring[(i+1)%ring.length],w=vector(p,q),d=vector(a,p),den=cross(v,w);
    if(Math.abs(den)>1e-10){
      const t=cross(d,w)/den,u=cross(d,v)/den;
      if(t>0&&t<1&&u>=-1e-8&&u<=1+1e-8)steps.push(t);
    }else if(Math.abs(cross(d,v))<1e-8){
      for(const end of [p,q]){const t=(vector(a,end)[0]*v[0]+vector(a,end)[1]*v[1])/length;if(t>0&&t<1)steps.push(t);}
    }
  }
  steps.sort((a,b)=>a-b);
  return steps.slice(1).every((t,i)=>inClosed(ring,a.map((p,k)=>p+v[k]*(t+steps[i])/2)));
}

/* Position an existing garden corner using measured offsets. Use the actual
   four-decimal saved outline and leave all other levels and fittings alone.
   Refuse ambiguous/occupied boundary changes rather than move or hide them. */
export function measuredGardenCorner(home,room,index,x,z) {
  if(!room?.out||!home.rooms.includes(room)||!Number.isInteger(index)||![x,z].every(Number.isFinite))return null;
  const old=cornersOf(room),n=old.length;
  if(index<0||index>=n)return null;
  const points=old.map((p,i)=>i===index?[room.r[0]+x,room.r[1]+z]:p);
  const r=[0,1,0,1].map((k,i)=>+Math[i<2?"min":"max"](...points.map(p=>p[k])).toFixed(3));
  if(r.some(v=>Math.abs(v)>200)||r[2]-r[0]<.6-1e-8||r[3]-r[1]<.6-1e-8||r[2]-r[0]>40||r[3]-r[1]>40)return null;
  const shape=points.map(p=>p.map((v,k)=>+Math.max(0,Math.min(1,(v-r[k])/(r[k+2]-r[k]))).toFixed(4)));
  if(!validOutline(shape))return null;
  const revised={...room,r,shape},next=cornersOf(revised);
  if(next.some((p,i)=>Math.hypot(...vector(points[i],p))>.004)||Math.hypot(...vector(old[index],next[index]))<.0005)return null;
  const base=room.of&&home.rooms.find(q=>q.id===room.of&&q.out&&q.f===room.f);
  if(room.of&&!base)return null;
  if(base){const outline=cornersOf(base);if(next.some((p,i)=>!edgeInside(outline,p,next[(i+1)%n])))return null;}
  const moved=next[index],swept=[[old[(index+n-1)%n],old[index],moved],[old[index],moved,old[(index+1)%n]]]
    .filter(p=>Math.abs(turns(...p))>1e-8);
  if(!swept.length)return null;
  const hits=outline=>swept.some(t=>overlapsTriangle(t,outline)),
    near=p=>swept.some(t=>inClosed(t,p)),sameFloor=q=>q.f===room.f;
  if(home.rooms.some(q=>q!==room&&q!==base&&sameFloor(q)&&hits(cornersOf(q)))
      ||[...home.items,...home.stairs].some(q=>sameFloor(q)&&hits(footprint(q.r,q.turn||0))))return null;
  const hosts=new Map(home.rooms.filter(sameFloor).map(q=>[q.id,q])),dots=[],gates=[];
  const live=[...(home.lamps||[]),...(home.things||[]),...(home.cameras||[])];
  for(const root of [...live,...Object.values(home.stash||{})])for(const d of [root,...(root.also||[])]){
    const host=hosts.get(d.room);if(!host)continue;
    const p=d.p.map((v,k)=>host.r[k]+v*(host.r[k+2]-host.r[k]));
    if(near(p))return null;
    if(host===room){
      if(!inClosed(next,p)||p.some((v,k)=>v<r[k]-1e-8||v>r[k+2]+1e-8))return null;
      const offset=p.map((v,k)=>r[k]===room.r[k]&&r[k+2]===room.r[k+2]?d.p[k]:+((v-r[k])/(r[k+2]-r[k])).toFixed(4));
      dots.push({root,d,p:offset,live:live.includes(root)});
    }
  }
  for(const o of home.openings||[]){
    const host=hosts.get(o.room);
    if(!host?.out)continue;
    const axis="NS".includes(o.side)?0:1,m=host.r[axis]+o.at*(host.r[axis+2]-host.r[axis]),off=sideAt(host,o.side,m),width=o.w/2+.05,rect=[];
    rect[axis]=m-width;rect[axis+2]=m+width;rect[1-axis]=off-.05;rect[3-axis]=off+.05;
    if(hits(footprint(rect)))return null;
    if(host===room){
      const at=r[axis]===room.r[axis]&&r[axis+2]===room.r[axis+2]?o.at:+((m-r[axis])/(r[axis+2]-r[axis])).toFixed(4),
        position=r[axis]+at*(r[axis+2]-r[axis]);
      if(at<0||at>1||m-o.w/2<r[axis]-1e-8||m+o.w/2>r[axis+2]+1e-8
          ||[-o.w/2,0,o.w/2].some(d=>Math.abs(sideAt(revised,o.side,position+d)-sideAt(host,o.side,m+d))>.003))return null;
      gates.push({o,at});
    }
  }
  return {r,shape,dots,gates};
}
export function applyMeasuredGardenCorner(home,room,index,x,z) {
  const edit=measuredGardenCorner(home,room,index,x,z);if(!edit)return false;
  room.r=edit.r;room.shape=edit.shape;
  for(const {o,at} of edit.gates)o.at=at;
  for(const {root,d,p,live} of edit.dots){d.p=p;if(live)root.set=1;}
  return true;
}

/* Indoor parts of the same room are one floor surface, with no wall
   along a joined seam. Partition the rotated footprint's bounding box at
   every rectangular part edge: each cell is wholly covered or empty.
   Test the actual rotated footprint against every empty cell, even a
   narrow notch entirely between its corners. Existing outdoor handling
   and the furniture collision tolerance remain separate. */
function joinedRoomFits(home,room,corners,centre) {
  if(room.out||room.shape||!inClosed(cornersOf(room),centre))return false;
  const same=q=>!q.out&&!q.shape&&q.f===room.f&&(q.of||q.id)===(room.of||room.id),
    parts=home.rooms.filter(same);
  if(parts.length<2||!parts.includes(room))return false;
  const limits=[0,1,0,1].map((k,i)=>Math[i<2?"min":"max"](...corners.map(p=>p[k]))),
    near=q=>q.r[0]<limits[2]&&q.r[2]>limits[0]&&q.r[1]<limits[3]&&q.r[3]>limits[1],
    local=parts.filter(near),
    covered=p=>local.some(q=>p[0]>=q.r[0]&&p[0]<=q.r[2]&&p[1]>=q.r[1]&&p[1]<=q.r[3]);
  if(!corners.every(covered))return false;
  // A malformed overlapping old plan must not establish a new placement
  // across an unrelated room. Nothing about a saved layout is rewritten.
  if(home.rooms.some(q=>!q.out&&q.f===room.f&&!same(q)&&near(q)&&footprintsOverlap(corners,footprint(q.r),1e-6)))return false;
  const cuts=[0,1].map(k=>[...new Set([limits[k],limits[k+2],...local.flatMap(q=>[q.r[k],q.r[k+2]]).filter(v=>v>limits[k]&&v<limits[k+2])])].sort((a,b)=>a-b));
  for(let i=1;i<cuts[0].length;i++)for(let j=1;j<cuts[1].length;j++){
    const r=[cuts[0][i-1],cuts[1][j-1],cuts[0][i],cuts[1][j]],
      mid=[(r[0]+r[2])/2,(r[1]+r[3])/2];
    if(!covered(mid)&&footprintsOverlap(corners,footprint(r),1e-6))return false;
  }
  return true;
}

/* A garden's joined sections can make one continuous surface at the same
   height. Test the real visible owner, not just the chosen section's box.
   Partition the rotated footprint at every relevant actual polygon/step
   edge, then prove each piece rests on the same garden and level. This also
   catches thin gaps and recesses that none of the four corners touch. */
function joinedGardenFits(home,room,r,turn,corners,centre,G) {
  const selected=G.owner(...centre);
  if(selected?.id!==room.id||selected.house||selected.step||!selected.main||!G.yards||!G.flights)return false;
  const supported=point=>{
    const owner=G.owner(...point);
    return owner&&!owner.house&&!owner.step&&owner.main===selected.main&&owner.up===selected.up&&!owner.slope&&!selected.slope;
  };
  if(![centre,...corners.map(p=>p.map((v,i)=>centre[i]+(v-centre[i])*.99))].every(supported))return false;
  const edges=sidesOf([...G.yards,...G.flights],home.rooms.filter(q=>!q.out&&q.f===room.f));
  let parts=[corners];
  for(const [a,b] of edges) {
    if(!cutsPiece(a,b,r,turn))continue;
    parts=parts.flatMap(part=>split(part,a,b));
    // An unusually intricate overlap must not stall a tablet or guess.
    if(!parts.length||parts.length>512)return false;
  }
  return parts.every(part=>supported([0,1].map(k=>part.reduce((sum,p)=>sum+p[k],0)/part.length)));
}

export function precisePieceSpot(home, room, piece, x, z, obstacles=[], G=room?.out?groundOf(home,room.f):null) {
  if(!room||room.f!==piece.f||!Number.isFinite(x)||!Number.isFinite(z))return null;
  const w=piece.r[2]-piece.r[0],d=piece.r[3]-piece.r[1],cx=room.r[0]+x,cz=room.r[1]+z,turn=piece.turn||0;
  const r=[cx-w/2,cz-d/2,cx+w/2,cz+d/2].map(v=>+v.toFixed(3));
  if(!r.every(v=>Number.isFinite(v)&&Math.abs(v)<=200)||w<=0||d<=0)return null;
  const corners=footprint(r,turn),outline=cornersOf(room),centre=[(r[0]+r[2])/2,(r[1]+r[3])/2];
  const withinOutline=corners.every(p=>inClosed(outline,p))&&!outline.some((a,i)=>cutsPiece(a,outline[(i+1)%outline.length],r,turn));
  if(G) {
    const samples=[centre,...corners.map(p=>p.map((v,i)=>centre[i]+(v-centre[i])*.99))];
    // Keep the established fast path for a wholly contained piece. Only
    // broaden a rejected placement when its complete footprint is proven
    // to lie on one continuous, same-height garden surface.
    const contained=withinOutline&&samples.every(p=>G.owner(...p)?.id===room.id)
      &&!G.ledges().some(e=>cutsPiece(e.from,e.to,r,turn));
    if(!contained&&!joinedGardenFits(home,room,r,turn,corners,centre,G))return null;
  }else if(!withinOutline&&!joinedRoomFits(home,room,corners,centre))return null;
  if(obstacles.some(o=>o.id!==piece.id&&o.f===piece.f&&o.kind!=="rug"&&footprintsOverlap(corners,footprint(o.r,o.turn||0))))return null;
  return r;
}

/* Size and place a decorative object in one operation, checking the new
   footprint rather than temporarily resizing it at its previous position. */
export function preciseSizedPieceSpot(home, room, piece, x, z, wide, deep, minimum, obstacles=[], G=room?.out?groundOf(home,room.f):null) {
  if(![wide,deep,minimum].every(Number.isFinite)||minimum<.1||wide<minimum||deep<minimum||wide>400||deep>400)return null;
  // Width/depth follow the model's own front, even if the saved rectangle
  // has already been swapped for a quarter turn.
  const flat=((piece.turn||0)>>1)%2, w=flat?deep:wide, d=flat?wide:deep;
  const r=precisePieceSpot(home,room,{...piece,r:[0,0,w,d]},x,z,obstacles,G);
  return r&&r[2]-r[0]>=minimum-1e-8&&r[3]-r[1]>=minimum-1e-8?r:null;
}

/* A measured inset patio or level occupies only the selected visible garden.
   Its complete rectangle (with a small inset margin) must fit, including
   concave edges, and it must not cover another level, the house or a staircase. */
export function gardenInset(home,room,x,z,w,d,G=groundOf(home,room?.f)) {
  if(!room?.out||!home.rooms.includes(room)||home.rooms.length>=60||![x,z,w,d].every(Number.isFinite)||x<0||z<0||w<.6||d<.6) return null;
  const a=room.r[0]+x,b=room.r[1]+z,r=[a,b,a+w,b+d].map(v=>+v.toFixed(3));
  if(r.some(v=>Math.abs(v)>200)||r[2]-r[0]<.6-1e-8||r[3]-r[1]<.6-1e-8) return null;
  // Keep the perimeter (and its gates) outside this inset operation. Exact
  // sections that touch an outside border are already supported by gardenSection.
  const border=.04, clear=r.map((v,i)=>v+(i<2?-border:border)), points=footprint(clear), outline=cornersOf(room);
  if(!points.every(p=>inClosed(outline,p))||outline.some((a,i)=>cutsPiece(a,outline[(i+1)%outline.length],clear,0))) return null;
  const overlaps=q=>q.f===room.f&&q.r[0]<clear[2]&&q.r[2]>clear[0]&&q.r[1]<clear[3]&&q.r[3]>clear[1];
  if(home.rooms.some(q=>!q.out&&overlaps(q))||[...(home.stairs||[]),...home.items.filter(q=>q.kind==="steps")].some(overlaps)) return null;
  // Owner samples reject covering another area entirely; testing every ledge
  // against the rectangle also catches a small island wholly inside it.
  const middle=[(r[0]+r[2])/2,(r[1]+r[3])/2];
  if(![middle,...points].every(p=>G.owner(...p)?.id===room.id)||G.ledges().some(e=>cutsPiece(e.from,e.to,clear,0))) return null;
  return r;
}

/* Where the fence on one side of a garden runs, m metres along the plan: the furthest edge that way. */
export function sideAt(host, side, m) {
  const flat = "NS".includes(side), far = "SE".includes(side), box = host.r[{N:1, S:3, W:0, E:2}[side]];
  if (!host.shape) return box;
  const points = cornersOf(host), met = [];
  points.forEach((p, i) => {
    const q = points[(i + 1) % points.length], [u, w] = flat ? [p[0], q[0]] : [p[1], q[1]], [v, y] = flat ? [p[1], q[1]] : [p[0], q[0]];
    if (Math.min(u, w) > m || Math.max(u, w) < m) return;
    met.push(...(Math.abs(w - u) < .001 ? [v, y] : [v + (y - v) * (m - u) / (w - u)]));
  });
  return met.length ? Math[far ? "max" : "min"](...met) : box;
}

const known = new WeakMap();
export const forgetGround = (home) => known.delete(home);
export function groundOf(home, f = 0) {
  if (!known.has(home)) known.set(home, new Map());
  const floors = known.get(home);
  if (!floors.has(f)) floors.set(f, survey(home, f));
  return floors.get(f);
}

/* ---------- Steps ---------- */
/* Every way a flight could go up: straight along its box, straight but turned an eighth (diagonal), or round a corner of its box
   (curved). way: the side it goes up to, for a straight one. line: the same for a way and its reverse. spot(u, side, off): a point of
   it, u of the way up, `side` across it (0 is on the left going up, 1 on the right), `off` metres before its foot or past its top.
   along(x, z): how far up a point is. */
const EIGHTH = Math.SQRT1_2;
export function waysOf({r:[a, b, c, d], bend}) {
  const w = c - a, h = d - b, mx = (a + c) / 2, mz = (b + d) / 2;
  if (bend === "curved") {
    // the corner it turns round, where its foot runs to from there, and where its top does
    return [[a, d, c, b], [c, d, a, b], [a, b, c, d], [c, b, a, d]].flatMap(([x, z, fx, fz]) => [0, 1].map((upright) => {
      const right = Math.sign((fx - x) * (z - fz)) * (upright ? -1 : 1) > 0;   // the corner is on its left, so it bends that way
      const at = (angle, k) => upright ? [x + (fx - x) * Math.sin(angle) * k, z + (fz - z) * Math.cos(angle) * k] : [x + (fx - x) * Math.cos(angle) * k, z + (fz - z) * Math.sin(angle) * k];
      return {shape:bend, line:`${x},${z}`, turns:right ? 0 : 1, spot:(u, side, off = 0) => {
        const [px, pz] = at(u * Math.PI / 2, right ? side : 1 - side), [qx, qz] = off ? [fx > x ? 1 : -1, fz > z ? 1 : -1] : [0, 0], out = Math.abs(off);
        return !off ? [px, pz] : (off < 0) !== Boolean(upright) ? [px, pz - qz * out] : [px - qx * out, pz];
      }, along:(px, pz) => { const i = Math.abs(px - x) / w, j = Math.abs(pz - z) / h; return (upright ? Math.atan2(i, j) : Math.atan2(j, i)) / (Math.PI / 2); }};
    }));
  }
  if (bend === "diagonal") return [1, -1].flatMap((turn) => [1, -1].map((up) => {
    const out = (x, z) => [mx + (x - turn * z) * EIGHTH, mz + (turn * x + z) * EIGHTH];
    return {shape:bend, line:`${turn}`, spot:(u, side, off = 0) => out((side - .5) * w * up, (.5 - u) * h * up - off * up), along:(px, pz) => .5 - ((pz - mz) - turn * (px - mx)) * EIGHTH * up / h};
  }));
  return ["N", "S", "E", "W"].map((way) => {
    const flat = way === "N" || way === "S", up = way === "N" || way === "E" ? 1 : -1;
    return {shape:"straight", way, line:flat ? "z" : "x", spot:(u, side, off = 0) => flat ? [mx + (side - .5) * w * up, mz + ((.5 - u) * h - off) * up] : [mx + ((u - .5) * w + off) * up, mz + (side - .5) * h * up],
      along:(x, z) => flat ? .5 - (z - mz) * up / h : .5 + (x - mx) * up / w};
  });
}
/* the outline of a flight, or of what is left of it from u up */
export function outlineOf(way, from = 0) {
  const n = way.shape === "curved" ? Math.max(2, Math.ceil((1 - from) * 10)) : 1, edge = (side) => Array.from({length:n + 1}, (_, i) => way.spot(from + (1 - from) * i / n, side));
  if (way.shape !== "curved") return [...edge(0), ...edge(1).reverse()];
  return [way.spot(0, way.turns), ...edge(1 - way.turns)];   // it comes to a point at the corner it goes round
}
/* The rails of a flight, as lines to follow: what was asked for, going up it. Each point is on the ground beside the steps, with the height there. */
export function railsOf(flight) {
  const {rail} = flight.step, sides = rail === "both" ? [0, 1] : rail === "left" ? [0] : rail === "right" ? [1] : [], n = Math.max(flight.shape === "curved" ? 8 : 1, 1);
  return sides.map((side) => Array.from({length:n + 1}, (_, i) => { const u = i / n, [x, z] = flight.spot(u, side ? .97 : .03); return [x, flight.up + (flight.high - flight.up) * u, z]; }));
}

/* A garden slope is a plane between two measured opposite edges. The
   existing height is the left/front edge; end is the right/back edge. */
export function gardenSlope(room) {
  const slope=room?.slope;
  return room?.out&&Number.isFinite(room.up)&&slope&&["x","z"].includes(slope.axis)&&
    Number.isFinite(slope.end)&&slope.end>=-3&&slope.end<=3?slope:null;
}
export function surfaceHeight(area,x,z) {
  const slope=area?.slope;
  if(!slope)return area?.up??0;
  const i=slope.axis==="x"?0:1,r=area.room.r,u=Math.max(0,Math.min(1,((i===0?x:z)-r[i])/(r[i+2]-r[i])));
  return area.up+(slope.end-area.up)*u;
}
export function surfaceNormal(area) {
  if(!area.slope)return [0,1,0];
  const i=area.slope.axis==="x"?0:1,r=area.room.r,k=(area.slope.end-area.up)/(r[i+2]-r[i]),n=Math.hypot(1,k);
  return i===0?[-k/n,1/n,0]:[0,1/n,-k/n];
}

/* Pick the nearest actual garden surface along a local 3D ray. Flat,
   sloped and stair surfaces compete only where they really own the point. */
export function surfaceRayHit(ground, origin, direction) {
  let nearest=null;
  const intersect=(area,anchor,normal)=>{
    const den=direction.reduce((sum,n,i)=>sum+n*normal[i],0);
    if(Math.abs(den)<1e-9)return;
    const distance=anchor.reduce((sum,n,i)=>sum+(n-origin[i])*normal[i],0)/den;
    if(distance<0||nearest&&distance>=nearest.distance)return;
    const p=origin.map((n,i)=>n+direction[i]*distance),owner=ground.owner(p[0],p[2]);
    if(owner!==area||Math.abs(ground.at(p[0],p[2])-p[1])>.002)return;
    nearest={room:area.room,point:p,distance};
  };
  for(const area of ground.yards)intersect(area,[area.room.r[0],area.up,area.room.r[1]],surfaceNormal(area));
  for(const area of ground.flights)for(let i=1;i<=area.count;i++)
    intersect(area,[0,area.up+(area.high-area.up)*i/area.count,0],[0,1,0]);
  return nearest;
}

function survey(home, f) {
  const inside = home.rooms.filter((room) => !room.out && room.f === f), main = (room) => home.rooms.find((one) => one.id === room.of) || room;
  const yards = home.rooms.filter((room) => room.out && room.f === f).sort((a, b) => (a.of ? 1 : 0) - (b.of ? 1 : 0))
    .map((room) => ({id:room.id, room, up:room.up ?? main(room).up ?? 0, points:cornersOf(room), main:main(room).id, ...(gardenSlope(room)&&{slope:gardenSlope(room)})}));
  const indoors = {id:"", house:1, up:0}, steps = home.items.filter((item) => item.kind === "steps" && item.f === f);
  const indoor = (x, z) => inside.some(({r:[a, b, c, d]}) => x > a && x < c && z > b && z < d);
  // Retain the exact polygon test and precedence at shared edges. The
  // inclusive bounds only reject polygons which cannot contain this point.
  const bounded = areas => areas.map(area=>({area,bounds:[
    Math.min(...area.points.map(p=>p[0])),Math.min(...area.points.map(p=>p[1])),
    Math.max(...area.points.map(p=>p[0])),Math.max(...area.points.map(p=>p[1]))]}));
  const contains = ({area,bounds:[a,b,c,d]},x,z) => x>=a&&x<=c&&z>=b&&z<=d&&inShape(area.points,x,z);
  const boundedYards = bounded(yards);
  const yardAt = (x, z) => boundedYards.findLast(one=>contains(one,x,z))?.area;
  const plain = (x, z) => indoor(x, z) ? indoors : yardAt(x, z) || null;
  /* A flight of steps joins the ground on two of its sides: the two that differ most. It goes up from the lower one. */
  const level = (points, bent) => {
    const met = points.flatMap(([x,z])=>{const one=plain(x,z);return one?[surfaceHeight(one,x,z)]:[];});
    return !met.length ? null : bent ? Math[bent](...met) : +(met.reduce((sum, up) => sum + up, 0) / met.length).toFixed(4);   // an end that isn't square to an edge can stand on both sides of it
  };
  const flights = steps.map((item) => {
    const middle = [(item.r[0] + item.r[2]) / 2, (item.r[1] + item.r[3]) / 2], here = surfaceHeight(yardAt(...middle),...middle);
    const ways = waysOf(item).map((way) => {
      const [low, high] = [["min", -.12], ["max", .12]].map(([end, off]) => level([.2, .5, .8].map((side) => way.spot(off < 0 ? 0 : 1, side, off)), way.shape !== "straight" && end) ?? here);
      return {way, low, high};
    }).sort((a, b) => b.high - b.low - a.high + a.low);
    // the way that climbs most; "turn them round" takes the next best that isn't just the same one backwards
    const best = ways[0], {way, low, high} = item.turned ? ways.find((one) => one.way.line !== best.way.line) || best : best;
    return {id:item.id, step:item, r:item.r, ...way, points:outlineOf(way), up:Math.min(low, high), high:Math.max(low, high), room:yardAt(...middle)?.room};
  }).filter((flight) => flight.room);
  for (const flight of flights) flight.count = Math.max(1, Math.round((flight.high - flight.up) / .17));
  const boundedFlights=bounded(flights);
  const stepAt = (x, z) => boundedFlights.find(one=>contains(one,x,z))?.area;
  const owner = (x, z) => { const one = plain(x, z); return one && !one.house && stepAt(x, z) || one; };
  const uneven = yards.some(({room}) => room.shape || room.of || room.up || gardenSlope(room)) || flights.length > 0;
  const tread = ({along, count, up, high}, x, z) => up + (high - up) * Math.min(count, Math.floor(Math.max(0, along(x, z)) * count) + 1) / count;
  /* how high the ground is here: 0 in the house and where nothing is drawn */
  const sloped = yards.filter(one=>one.slope);
  const slopeEdge=(one,x,z)=>one.points.some(([a,b],i)=>{
    const [c,d]=one.points[(i+1)%one.points.length],dx=c-a,dz=d-b,span=Math.hypot(dx,dz);
    return span>0&&Math.abs((x-a)*dz-(z-b)*dx)/span<1e-6&&
      (x-a)*dx+(z-b)*dz>=-1e-6&&(x-c)*dx+(z-d)*dz<=1e-6;
  });
  const at = (x, z) => {
    if(!uneven)return 0;
    // A wall-mounted camera or fitting may be exactly on the fence edge.
    // Only use the explicit sloped boundary there, never nearby empty land.
    const one=owner(x,z)||sloped.findLast(one=>slopeEdge(one,x,z));
    return one?one.step?tread(one,x,z):surfaceHeight(one,x,z):0;
  };
  /* how far down the edge of the ground goes: each garden as far as its own lowest part */
  for (const yard of yards) yard.foot = Math.min(0, ...yards.filter((one) => one.main === yard.main).flatMap(one=>[one.up,one.slope?.end??one.up])) - DROP;
  for (const flight of flights) flight.foot = yards.find((yard) => yard.room === flight.room).foot;
  indoors.foot = -DROP;
  const areas = [...yards, ...flights];
  return {uneven, yards, flights, owner, at, base:Math.min(-DROP, ...yards.map((yard) => yard.foot)), cells:(size) => cellsOf(areas, inside, owner, size), ledges:() => ledgesOf(areas, inside, owner)};
}

const boxPoints = ([a, b, c, d]) => [[a, b], [c, b], [c, d], [a, d]];
const sidesOf = (areas, inside) => [...areas.map((area) => area.points), ...inside.map((room) => boxPoints(room.r))]
  .flatMap((points) => points.map((p, i) => [p, points[(i + 1) % points.length]])).filter(([p, q]) => Math.hypot(q[0] - p[0], q[1] - p[1]) > .004);

/* The ground cut into small pieces, each wholly in one area: a grid with a line through every corner, and the cells a slanting edge
   crosses cut along it. */
function cellsOf(areas, inside, owner, size) {
  const sides = sidesOf(areas, inside), slant = sides.filter(([p, q]) => Math.abs(p[0] - q[0]) > .004 && Math.abs(p[1] - q[1]) > .004)
    .map(([p,q])=>({p,q,minX:Math.min(p[0],q[0]),maxX:Math.max(p[0],q[0]),minZ:Math.min(p[1],q[1]),maxZ:Math.max(p[1],q[1])}));
  const grid = (i) => {
    const lo = Math.min(...areas.flatMap((area) => area.points.map((p) => p[i]))), hi = Math.max(...areas.flatMap((area) => area.points.map((p) => p[i])));
    const marks = [...new Set(sides.flat().map((p) => +p[i].toFixed(3)))].filter((v) => v >= lo - .002 && v <= hi + .002).sort((a, b) => a - b).filter((v, k, all) => !k || v - all[k - 1] > .004);
    return marks.flatMap((v, k) => {
      if (!k) return [v];
      const from = marks[k - 1], n = Math.max(1, Math.round((v - from) / size));
      return Array.from({length:n}, (_, j) => from + (v - from) * (j + 1) / n);
    });
  };
  if (!areas.length) return [];
  const xs = grid(0), zs = grid(1), pieces = [];
  // Every slanted edge used to be checked for every tiny cell, including
  // distant terraces. Filter one row at a time using the same strict overlap
  // tests, then clip in the original edge order. Grid and subdivision stay exact.
  for (let j = 1; j < zs.length; j++) {
    const b=zs[j-1],d=zs[j],near=slant.filter(edge=>edge.maxZ>b&&edge.minZ<d);
    for (let i = 1; i < xs.length; i++) {
      const a=xs[i-1],c=xs[i];
      let parts=[boxPoints([a,b,c,d])];
      for (const {p,q,minX,maxX} of near) {
        if(maxX<=a||minX>=c)continue;
        parts=parts.flatMap(part=>split(part,p,q));
      }
      for (const part of parts) {
        const n = part.length, area = owner(part.reduce((sum, p) => sum + p[0], 0) / n, part.reduce((sum, p) => sum + p[1], 0) / n);
        if (area && !area.house) pieces.push({area, points:part});
      }
    }
  }
  return pieces;
}
/* one flat piece cut in two by the line through p and q */
export function split(points, p, q) {
  const side = ([x, z]) => (q[0] - p[0]) * (z - p[1]) - (q[1] - p[1]) * (x - p[0]), two = [[], []];
  points.forEach((one, i) => {
    const next = points[(i + 1) % points.length], u = side(one), w = side(next);
    if (u >= -1e-6) two[0].push(one);
    if (u <= 1e-6) two[1].push(one);
    if (u > 1e-6 && w < -1e-6 || u < -1e-6 && w > 1e-6) {
      const t = u / (u - w), met = [one[0] + (next[0] - one[0]) * t, one[1] + (next[1] - one[1]) * t];
      two[0].push(met); two[1].push(met);
    }
  });
  return two.filter((part) => part.length > 2 && Math.abs(part.reduce((sum, [x, z], i) => { const [X, Z] = part[(i + 1) % part.length]; return sum + x * Z - X * z; }, 0)) > 1e-6);
}

/* Make one precise level inside the outline. A concave garden can give disconnected
   halves: reject a bridged/retraced cut rather than add ground in an empty recess. */
export function gardenSection(room, side, portion) {
  if (!room?.out || !["N", "E", "S", "W"].includes(side) || !Number.isFinite(portion) || portion < .05 || portion > .95) return null;
  const [x0,z0,x1,z1] = room.r, across = "EW".includes(side), axis = across ? 0 : 1, far = "ES".includes(side);
  const lo = room.r[axis], hi = room.r[axis+2], at = lo+(hi-lo)*(far ? 1-portion : portion);
  const line = across ? [[at,z0],[at,z1]] : [[x0,at],[x1,at]];
  const points = cornersOf(room);
  const part = split(points,...line).find((piece) => piece.every((p) => far ? p[axis] >= at-1e-6 : p[axis] <= at+1e-6));
  if (!part) return null;
  const w = x1-x0, d = z1-z0;
  if (!validOutline(part.map(([x,z]) => [(x-x0)/w,(z-z0)/d]))) return null;
  return part;
}

/* Every line where one thing meets another: a garden's edge, a wall of the house, the side of a raised bed. `left` and `right` are
   what is on each side, or null where nothing is; `out` points from left to right. */
function ledgesOf(areas, inside, owner) {
  const sides = sidesOf(areas, inside), seen = new Set(), ledges = [];
  for (const [p, q] of sides) {
    const dx = q[0] - p[0], dz = q[1] - p[1], long = Math.hypot(dx, dz), cuts = [0, 1];
    for (const [r, s] of sides) {
      for (const [x, z] of [r, s]) {
        const t = ((x - p[0]) * dx + (z - p[1]) * dz) / long ** 2;
        if (t > 0 && t < 1 && Math.abs((x - p[0]) * dz - (z - p[1]) * dx) / long < .012) cuts.push(t);
      }
      const ex = s[0] - r[0], ez = s[1] - r[1], den = dx * ez - dz * ex;
      if (Math.abs(den) < 1e-6) continue;
      const t = ((r[0] - p[0]) * ez - (r[1] - p[1]) * ex) / den, u = ((r[0] - p[0]) * dz - (r[1] - p[1]) * dx) / den;
      if (t > 0 && t < 1 && u > 0 && u < 1) cuts.push(t);
    }
    cuts.sort((a, b) => a - b);
    const out = [dz / long, -dx / long];
    for (let i = 1; i < cuts.length; i++) {
      if ((cuts[i] - cuts[i - 1]) * long < .02) continue;
      const from = [p[0] + dx * cuts[i - 1], p[1] + dz * cuts[i - 1]], to = [p[0] + dx * cuts[i], p[1] + dz * cuts[i]];
      const key = [from, to].map((v) => v.map((n) => Math.round(n * 40)).join()).sort().join(";");
      if (seen.has(key)) continue;
      seen.add(key);
      const x = (from[0] + to[0]) / 2, z = (from[1] + to[1]) / 2, left = owner(x - out[0] * .02, z - out[1] * .02), right = owner(x + out[0] * .02, z + out[1] * .02);
      if (left !== right) ledges.push({from, to, out, left, right});
    }
  }
  return ledges;
}

/* Candidate straight stairs on a real height change, computed only by the editor.
   The flight stands on the lower level; its top meets the higher one. Reject any
   footprint cut by another ledge (including an outside edge), or occupied by an item. */
export function stepChoices(home, f, main, G = groundOf(home,f)) {
  const ledges=G.ledges(), items=home.items.filter((item)=>item.f===f), result=[], seen=new Set();
  const inside=(p,r)=>p.every((v,i)=>v>r[i]+.005&&v<r[i+2]-.005);
  const crosses=({from,to},r)=>{
    if(inside(from,r)||inside(to,r)) return true;
    let lo=0,hi=1;
    for(let i=0;i<2;i++) {
      const a=r[i]+.005,b=r[i+2]-.005,delta=to[i]-from[i];
      if(Math.abs(delta)<1e-8) { if(from[i]<=a||from[i]>=b) return false; continue; }
      const p=(a-from[i])/delta,q=(b-from[i])/delta;
      lo=Math.max(lo,Math.min(p,q));hi=Math.min(hi,Math.max(p,q));
    }
    return hi-lo>1e-6;
  };
  const options=ledges.filter(({left,right,from,to})=>left?.room&&right?.room&&!left.step&&!right.step&&
    !left.slope&&!right.slope&&left.main===main&&right.main===main&&Math.abs(left.up-right.up)>.05&&
    Math.min(Math.abs(to[0]-from[0]),Math.abs(to[1]-from[1]))<.002)
    .map((edge)=>({...edge,long:Math.hypot(edge.to[0]-edge.from[0],edge.to[1]-edge.from[1])})).filter((edge)=>edge.long>=.7)
    .sort((a,b)=>b.long-a.long);
  for(const edge of options) {
    const low=edge.left.up<edge.right.up?edge.left:edge.right, high=low===edge.left?edge.right:edge.left,
      across=Math.abs(edge.out[1])>Math.abs(edge.out[0])?0:1, along=1-across,
      sign=(low===edge.left?-1:1)*Math.sign(edge.out[along]),
      width=Math.min(1,edge.long-.1), depth=Math.max(.75,Math.round((high.up-low.up)/.17)*.25),
      round=(v)=>+v.toFixed(3);
    for(const fraction of [.5,.25,.75]) {
      const edgeOffset=edge.long*fraction;
      if(edgeOffset<width/2+.05-1e-6||edge.long-edgeOffset<width/2+.05-1e-6) continue;
      const mid=edge.from.map((v,i)=>v+(edge.to[i]-v)*fraction), pos=mid[along], centre=mid[across];
      const r=Array(4);r[across]=centre-width/2;r[across+2]=centre+width/2;r[along]=Math.min(pos,pos+sign*depth);r[along+2]=Math.max(pos,pos+sign*depth);
      const box=r.map(round), key=box.join(), clear=[...box];
      clear[along]-=.12;clear[along+2]+=.12;
      if(seen.has(key)||items.some((o)=>o.r[0]<clear[2]&&o.r[2]>clear[0]&&o.r[1]<clear[3]&&o.r[3]>clear[1])||ledges.some((q)=>crosses(q,box))) continue;
      const point=(u,v)=>{const p=[];p[across]=centre+u*width;p[along]=pos+sign*v;return p;};
      const same=(p,level)=>{const owner=G.owner(...p);return owner&&!owner.step&&!owner.house&&owner.up===level.up&&owner.main===level.main;};
      if(![-.4,0,.4].every(u=>same(point(u,.12),low)&&same(point(u,depth+.12),low)&&same(point(u,-.12),high))) continue;
      // The renderer selects the direction with the largest actual height change.
      // Check that it will use this transition rather than a taller neighbouring one.
      const rise=waysOf({r:box}).map((way)=>{
        const depths=[-.12,.12].map((off)=>{
          const heights=[.2,.5,.8].map((u)=>G.owner(...way.spot(off<0?0:1,u,off))).filter(Boolean).map((o)=>o.up);
          return heights.length?+(heights.reduce((sum,v)=>sum+v,0)/heights.length).toFixed(4):low.up;
        });return {way,low:depths[0],high:depths[1]};
      }).sort((a,b)=>b.high-b.low-a.high+a.low)[0];
      if(rise.low!==low.up||rise.high!==high.up||rise.way.line!==(along===0?"x":"z")) continue;
      result.push({r:box,low:low.up,high:high.up,from:edge.from,to:edge.to});seen.add(key);
      if(result.length>=24) return result;
    }
  }
  return result;
}

/* Actual straight height transitions, even if the three automatic
   staircase centres are occupied. Stable keys are recomputed at placement. */
export function stepTransitions(home,f,main,G=groundOf(home,f)) {
  return G.ledges().flatMap(edge=>{
    const {from,to,left,right}=edge;
    if(!left?.room||!right?.room||left.step||right.step||left.house||right.house
        ||left.slope||right.slope||left.main!==main||right.main!==main||Math.abs(left.up-right.up)<=.05
        ||Math.min(Math.abs(to[0]-from[0]),Math.abs(to[1]-from[1]))>.002)return [];
    const low=left.up<right.up?left:right,high=low===left?right:left,
      across=Math.abs(edge.out[1])>Math.abs(edge.out[0])?0:1,along=1-across,
      sign=(low===left?-1:1)*Math.sign(edge.out[along]),ends=[from,to].sort((a,b)=>a[across]-b[across]),
      length=ends[1][across]-ends[0][across];
    if(length<.7)return [];
    const key=JSON.stringify([ends,low.id,high.id,low.up,high.up,sign]);
    return [{key,from:ends[0],to:ends[1],low:low.up,high:high.up,lowId:low.id,highId:high.id,across,along,sign,length}];
  }).sort((a,b)=>b.length-a.length||a.key.localeCompare(b.key)).slice(0,60);
}

/* Place a measured straight flight against a real height transition. This
   is the same saved steps box used by the renderer, not a stair design or
   safety assessment. Validate the actual direction it will choose. */
export function measuredStep(home,f,main,key,distance,width,depth,G) {
  if(home.items.length>=400||![distance,width,depth].every(Number.isFinite)||width<.6||width>4||depth<.6||depth>6)return null;
  if(!G){forgetGround(home);G=groundOf(home,f);}
  const edge=stepTransitions(home,f,main,G).find(q=>q.key===key);if(!edge)return null;
  const {across,along,sign,from,length,low,high,lowId,highId}=edge,
    centre=from[across]+distance,pos=from[along],lo=centre-width/2,hi=centre+width/2;
  if(distance-width/2<.05-1e-8||distance+width/2>length-.05+1e-8)return null;
  const box=[];box[across]=lo;box[across+2]=hi;box[along]=Math.min(pos,pos+sign*depth);box[along+2]=Math.max(pos,pos+sign*depth);
  const r=box.map(v=>+v.toFixed(3));
  if(r.some(v=>Math.abs(v)>200)||r[across+2]-r[across]<.6-1e-8||r[along+2]-r[along]<.6-1e-8)return null;
  const clear=[...r];clear[along]-=.12;clear[along+2]+=.12;
  if([...home.items,...(home.stairs||[])].some(q=>q.f===f&&rectOverlapsPiece(clear,q)))return null;
  for(const o of home.openings||[]){
    const host=home.rooms.find(q=>q.id===o.room&&q.out&&q.f===f);if(!host||!o.door)continue;
    const axis="NS".includes(o.side)?0:1,m=host.r[axis]+o.at*(host.r[axis+2]-host.r[axis]),off=sideAt(host,o.side,m),b=[];
    b[axis]=m-o.w/2-.05;b[axis+2]=m+o.w/2+.05;b[1-axis]=off-.15;b[3-axis]=off+.15;
    if(rectOverlapsPiece(clear,{r:b}))return null;
  }
  const ledges=G.ledges(),point=(u,v)=>{const p=[];p[across]=u;p[along]=pos+sign*v;return p;};
  // The full approach and landing rectangles must remain in their respective
  // levels. Other ledges inside either rectangle invalidate even a concave
  // notch between the corner samples.
  const section=(a,b,id,up)=>{
    const p=point(r[across],a),q=point(r[across+2],b),
      rect=[Math.min(p[0],q[0]),Math.min(p[1],q[1]),Math.max(p[0],q[0]),Math.max(p[1],q[1])],
      inset=rect.map((v,i)=>v+(i<2?.005:-.005)),
      samples=[...footprint(inset),[(p[0]+q[0])/2,(p[1]+q[1])/2]];
    return samples.every(p=>{const o=G.owner(...p);return o?.id===id&&!o.step&&!o.house&&o.up===up;})
      &&!ledges.some(e=>cutsPiece(e.from,e.to,inset,0));
  };
  if(!section(0,depth+.12,lowId,low)||!section(-.12,0,highId,high))return null;
  // Exactly match the renderer's largest actual height change and direction;
  // a narrower span must not accidentally select a different rise.
  const rise=waysOf({r}).map(way=>{
    const heights=[-.12,.12].map(off=>{
      const met=[.2,.5,.8].map(u=>G.owner(...way.spot(off<0?0:1,u,off))).filter(Boolean).map(o=>o.up);
      return met.length?+(met.reduce((sum,v)=>sum+v,0)/met.length).toFixed(4):low;
    });
    return {way,low:heights[0],high:heights[1]};
  }).sort((a,b)=>b.high-b.low-a.high+a.low)[0];
  if(rise.low!==low||rise.high!==high||rise.way.line!==(along===0?"x":"z"))return null;
  return {r,low,high,from:edge.from,to:edge.to};
}

/* Reposition a selected existing straight flight without its own raised
   geometry or footprint blocking inspection of the underlying land. Keep
   every other item, staircase and opening in the normal validation path. */
export function stepEditSite(home,f,item) {
  if(item?.kind!=="steps"||item.f!==f||item.bend||item.turned||!home.items.includes(item))return null;
  const model={...home,items:home.items.filter(q=>q!==item)},G=groundOf(model,f),
    centre=[(item.r[0]+item.r[2])/2,(item.r[1]+item.r[3])/2],owner=G.owner(...centre);
  if(!owner?.room||owner.house||owner.step||!owner.main)return null;
  return {model,G,main:owner.main};
}

/* Furniture fence spans on the higher side of an actual straight internal
   garden ledge. This is a drawing aid, not a recommendation about safe fencing.
   Retain ordinary item geometry and leave the existing stairs and gates open. */
export function edgeFenceChoices(home,room,depth,obstacles=[...home.items,...(home.stairs||[])],G=groundOf(home,room?.f)) {
  if(!room?.out||!home.rooms.includes(room)||!Number.isFinite(depth)||depth<.1||depth>1||home.items.length>=400) return [];
  const ledges=G.ledges(), result=[], seen=new Set(), fixed=obstacles.filter(q=>q.f===room.f&&q.kind!=="rug"), gates=[];
  // Keep a clearance rectangle around each real mapped gate, even when a
  // legacy plan put a gate on an internal level rather than the outer fence.
  for(const o of home.openings||[]) {
    const host=home.rooms.find(q=>q.id===o.room&&q.out&&q.f===room.f);
    if(!host||!o.door||!["N","S","E","W"].includes(o.side)) continue;
    const along="NS".includes(o.side)?0:1, at=host.r[along]+o.at*(host.r[along+2]-host.r[along]), side=sideAt(host,o.side,at), r=[];
    r[along]=at-o.w/2-.3;r[along+2]=at+o.w/2+.3;r[1-along]=side-.45;r[3-along]=side+.45;
    const centre=[];centre[along]=at;centre[1-along]=side;
    // The saved cardinal gate position can lie on a slanting fence. Use a
    // conservative square for diagonal spans so a gate's whole width is clear.
    const half=Math.max(.45,o.w/2+.3),square=[centre[0]-half,centre[1]-half,centre[0]+half,centre[1]+half];
    gates.push({straight:{id:Symbol(),f:room.f,r},diagonal:{id:Symbol(),f:room.f,r:square}});
  }
  const geometry={owner:G.owner,ledges:()=>ledges}, dot=(a,b)=>a[0]*b[0]+a[1]*b[1];
  for(const e of ledges) {
    const high=e.left?.room===room?e.left:e.right?.room===room?e.right:null, low=high===e.left?e.right:e.left;
    if(!high||!low?.room||high.step||low.step||high.slope||low.slope||high.main!==low.main||high.up-low.up<=.05) continue;
    const dx=e.to[0]-e.from[0], dz=e.to[1]-e.from[1], along=Math.abs(dx)>Math.abs(dz)?0:1;
    const cardinal=Math.min(Math.abs(dx),Math.abs(dz))<.002, diagonal=!cardinal&&Math.abs(Math.abs(dx)-Math.abs(dz))<.002;
    if(!cardinal&&!diagonal) continue;   // an arbitrary angle cannot be saved as an eighth-turn
    const slope=dx*dz>0?1:-1, u=diagonal?[Math.SQRT1_2,slope*Math.SQRT1_2]:along===0?[1,0]:[0,1];
    let v=[-u[1],u[0]];
    if(dot(v,e.out)*(high===e.left?-1:1)<0) v=v.map(n=>-n);
    const startU=dot(e.from,u),endU=dot(e.to,u),min=Math.min(startU,endU)+.25,max=Math.max(startU,endU)-.25;
    const pos=(dot(e.from,v)+dot(e.to,v))/2+depth/2+.06;
    const clear=[...fixed,...gates.map(g=>diagonal?g.diagonal:g.straight)];
    // Project the actual rotated obstacle footprint onto the ledge's axes.
    // Cardinal spans retain the existing intervals and clearances.
    const occupied=clear.map(q=>{
      const corners=footprint(q.r,q.turn||0),us=corners.map(p=>dot(p,u)),vs=corners.map(p=>dot(p,v));
      return [Math.min(...us),Math.min(...vs),Math.max(...us),Math.max(...vs)];
    });
    let spans=max-min>=.6?[[min,max]]:[];
    for(const b of occupied) {
      if(b[1]-.1>=pos+depth/2||b[3]+.1<=pos-depth/2) continue;
      const a=b[0]-.15,c=b[2]+.15;
      spans=spans.flatMap(([lo,hi])=>c<=lo||a>=hi?[[lo,hi]]:[[lo,Math.min(hi,a)],[Math.max(lo,c),hi]].filter(([x,y])=>y-x>=.6));
    }
    for(const [lo,hi] of spans) {
      const n=Math.ceil((hi-lo)/4);
      for(let i=0;i<n;i++) {
        const start=lo+(hi-lo)*i/n,end=lo+(hi-lo)*(i+1)/n,mid=(start+end)/2,length=end-start,
          centre=[mid*u[0]+pos*v[0],mid*u[1]+pos*v[1]],turn=diagonal?(slope===1?1:3):along===0?0:2;
        const width=turn<2?length:depth,height=turn<2?depth:length;
        const box=[centre[0]-width/2,centre[1]-height/2,centre[0]+width/2,centre[1]+height/2].map(n=>+n.toFixed(3)),key=box.join()+":"+turn;
        if(seen.has(key)) continue;
        const middle=[(box[0]+box[2])/2-room.r[0],(box[1]+box[3])/2-room.r[1]];
        const placed=precisePieceSpot(home,room,{id:Symbol(),f:room.f,r:box,turn},...middle,clear,geometry);
        if(!placed) continue;
        result.push({r:placed,turn,length:+length.toFixed(2),from:e.from,to:e.to});
        seen.add(key);
        if(result.length>=24) return result;
      }
    }
  }
  return result;
}

/* Shorten a freshly validated clear fence span without moving away from
   its actual ledge. Distance is measured from the leftmost end (topmost
   for a vertical span), along the drawn fence. A small inset absorbs the
   saved millimetre rounding; the original full span is still available. */
export function measuredFenceWithin(span,distance,length) {
  if(!span||![0,1,2,3].includes(span.turn)||![distance,length].every(Number.isFinite)||length<.6||length>4)return null;
  const {r,turn}=span,axis=turn<2?0:1,total=r[axis+2]-r[axis];
  if(distance-length/2<.003||distance+length/2>total-.003)return null;
  const u=turn===0?[1,0]:turn===1?[Math.SQRT1_2,Math.SQRT1_2]:turn===2?[0,1]:[Math.SQRT1_2,-Math.SQRT1_2],
    shift=distance-total/2,centre=[(r[0]+r[2])/2+u[0]*shift,(r[1]+r[3])/2+u[1]*shift],
    dims=[r[2]-r[0],r[3]-r[1]];
  dims[axis]=length;
  const box=centre.map((v,i)=>v-dims[i]/2).concat(centre.map((v,i)=>v+dims[i]/2)).map(v=>+v.toFixed(3));
  if(box.some(v=>Math.abs(v)>200)||box[axis+2]-box[axis]<.6-1e-8)return null;
  return {...span,r:box,length:+length.toFixed(3)};
}

/* A way over the ground with a point every `step` metres, so a line along it can go up and down with it. */
export const finely = (way, step) => way.flatMap((p, i) => {
  if (!i) return [p];
  const from = way[i - 1], n = Math.max(1, Math.ceil(Math.hypot(p[0] - from[0], p[1] - from[1]) / step));
  return Array.from({length:n}, (_, k) => [0, 1].map((j) => from[j] + (p[j] - from[j]) * (k + 1) / n));
});

/* ---------- The stairs indoors ---------- */
export const STAIR_FINISH_COLOURS = {carpet:"#b0b2b6",wood:"#503324"};
/* Only an explicitly selected finish alters the existing stairs. */
export function stairFinish(row) {
  const look=row?.finish;
  if(!look||!Object.hasOwn(STAIR_FINISH_COLOURS,look.is))return null;
  return {is:look.is,colour:typeof look.colour==="string"&&/^#[0-9a-f]{6}$/.test(look.colour)?look.colour:STAIR_FINISH_COLOURS[look.is]};
}
/* Two flights side by side, going opposite ways, are one staircase with a half landing between them: the first goes up to the landing
   and the second goes on from there. Which is first: what was said in the layout (leg), or else the one drawn first. The lower floor
   shows the first and the landing, the floor above the second. leg 0: one flight, all the way up. */
const TURNED = {N:"S", S:"N", E:"W", W:"E"};
export function flightsOf(stairs) {
  const free = new Set(stairs), done = [];
  for (const one of stairs) {
    if (!free.delete(one)) continue;
    const flat = "EW".includes(one.up) ? 0 : 1, across = 1 - flat;   // which way it runs
    const other = [...free].find((two) => two.f === one.f && two.up === TURNED[one.up] && !(one.leg && one.leg === two.leg)
      && Math.max(one.r[across], two.r[across]) - Math.min(one.r[across + 2], two.r[across + 2]) < .4
      && Math.min(one.r[across + 2], two.r[across + 2]) - Math.max(one.r[across], two.r[across]) < .5 * Math.min(one.r[across + 2] - one.r[across], two.r[across + 2] - two.r[across])
      && Math.min(one.r[flat + 2], two.r[flat + 2]) - Math.max(one.r[flat], two.r[flat]) > .5 * Math.min(one.r[flat + 2] - one.r[flat], two.r[flat + 2] - two.r[flat]));
    if (!other) { done.push({...one, leg:0, whole:one}); continue; }
    free.delete(other);
    const [first, second] = one.leg === 2 || other.leg === 1 ? [other, one] : [one, other], far = "SE".includes(first.up);
    const both = [0, 1, 2, 3].map((i) => Math[i < 2 ? "min" : "max"](first.r[i], second.r[i])), deep = Math.min(.8, (both[flat + 2] - both[flat]) * .36);
    const landing = [...both], short = (flight) => { const r = [...flight.r]; if (far) r[flat + 2] = both[flat + 2] - deep; else r[flat] = both[flat] + deep; return r; };
    if (far) landing[flat] = both[flat + 2] - deep; else landing[flat + 2] = both[flat] + deep;
    done.push({...first, r:short(first), leg:1, landing, whole:first}, {...second, r:short(second), leg:2, landing, whole:second, first});
  }
  return done;
}

/* ---------- Walking ---------- */
/* Where somebody on foot could go from one point outside to another: round the house, the sheds and whatever stands in the garden,
   through a gate where the garden has one, and up or down by the middle of the steps. Looked for on squares of SQ metres. A drop or a fence is only
   crossed when there is no other way. gates: where they are, [x, z, width]. Returns a function: way(from, to) gives the points. */
const SQ = .25, BODY = .2, CLIMB = 9, FENCE = 40, EDGING = 2, UNDER = ["steps", "pergola", "gardenlight", "mower", "rug", "leak"];
export function footpaths(home, f = 0, gates = []) {
  const ground = groundOf(home, f), rooms = home.rooms.filter((room) => !room.out && room.f === f).map((room) => room.r);
  const things=home.items.filter(item=>item.f===f&&!UNDER.includes(item.kind)), oddFence=item=>item.turn%2&&["woodfence","picket","metalrail","stonewall"].includes(item.kind);
  const solid=[...rooms,...things.filter(item=>!oddFence(item)).map(item=>item.r)];
  const angled=things.filter(oddFence).map(({r})=>({r,x:(r[0]+r[2])/2,z:(r[1]+r[3])/2}));
  const inside=(x,z,[a,b,c,d])=>x>a-BODY&&x<c+BODY&&z>b-BODY&&z<d+BODY;
  // An odd-turn fence is drawn with an eighth-turn around its centre. Apply
  // the inverse turn before the existing walk-replay obstruction test, rather
  // than treating its unturned saved box as the fence. Other items are unchanged.
  const blocked=(x,z)=>solid.some(r=>inside(x,z,r))||angled.some(q=>inside(q.x+(x-q.x+z-q.z)*Math.SQRT1_2,q.z+(z-q.z-x+q.x)*Math.SQRT1_2,q.r));
  const yardAt = (x, z) => ground.yards.findLast((yard) => inShape(yard.points, x, z));
  const fenced = new Set(gates.map(([x, z]) => ground.yards.find((yard) => [[.3, 0], [-.3, 0], [0, .3], [0, -.3]].some(([dx, dz]) => inShape(yard.points, x + dx, z + dz)))?.main).filter(Boolean));
  const edging = (x, z) => ground.flights.some(({shape, way, r:[a, b, c, d], points}) => {   // on a flight, but along the side of it
    if (shape !== "straight" || !inShape(points, x, z)) return false;
    const [at, low, high] = way === "N" || way === "S" ? [x, a, c] : [z, b, d];
    return Math.min(at - low, high - at) < Math.min(.3, (high - low) / 4);
  });
  /* what it costs to step from one point to the next, over the distance itself */
  const extra = ([ax, az], [bx, bz]) => {
    const one = yardAt(ax, az), two = yardAt(bx, bz), a = ground.owner(ax, az), b = ground.owner(bx, bz);
    if (!one !== !two) return fenced.has((one || two).main) && !gates.some(([x, z, w]) => Math.hypot((ax + bx) / 2 - x, (az + bz) / 2 - z) < w / 2 + SQ) ? FENCE : 0;   // the ground beyond isn't drawn: how high it is isn't known
    return !(a?.step && a === b) && Math.abs(ground.at(ax, az) - ground.at(bx, bz)) > .2 ? CLIMB : edging(bx, bz) ? EDGING : 0;
  };
  const clear = (p, q) => {   // straight from one to the other, with nothing in the way
    const n = Math.max(1, Math.ceil(Math.hypot(q[0] - p[0], q[1] - p[1]) / .1));
    let was = p;
    for (let i = 1; i <= n; i++) {
      const at = [0, 1].map((k) => p[k] + (q[k] - p[k]) * i / n);
      if (blocked(...at) || extra(was, at)) return false;
      was = at;
    }
    return true;
  };
  return (from, to) => {
    if (clear(from, to)) return [from, to];
    const boxes = [...rooms, ...ground.yards.map((yard) => yard.room.r), [...from, ...from], [...to, ...to]];
    const [x0, z0, x1, z1] = [0, 1, 2, 3].map((k) => (k < 2 ? Math.min(...boxes.map((r) => r[k])) - 1.5 : Math.max(...boxes.map((r) => r[k])) + 1.5));
    const W = Math.ceil((x1 - x0) / SQ), H = Math.ceil((z1 - z0) / SQ), spot = (i) => [x0 + (i % W + .5) * SQ, z0 + (Math.floor(i / W) + .5) * SQ];
    const free = new Uint8Array(W * H).map((_, i) => blocked(...spot(i)) ? 0 : 1), far = (i, [x, z]) => { const p = spot(i); return Math.hypot(p[0] - x, p[1] - z); };
    const nearest = (p) => { let best = -1; for (let i = 0; i < free.length; i++) if (free[i] && (best < 0 || far(i, p) < far(best, p))) best = i; return best; };
    const start = nearest(from), end = nearest(to), cost = new Float64Array(W * H).fill(Infinity), back = new Int32Array(W * H).fill(-1), done = new Uint8Array(W * H);
    if (start < 0) return [from, to];
    const queue = [[0, start]];   // the cheapest first
    const push = (row) => { let i = queue.push(row) - 1; while (i) { const up = (i - 1) >> 1; if (queue[up][0] <= row[0]) break; queue[i] = queue[up]; i = up; } queue[i] = row; };
    const pop = () => {
      const top = queue[0], row = queue.pop();
      if (queue.length) { let i = 0; for (;;) { let k = 2 * i + 1; if (k >= queue.length) break; if (k + 1 < queue.length && queue[k + 1][0] < queue[k][0]) k++; if (queue[k][0] >= row[0]) break; queue[i] = queue[k]; i = k; } queue[i] = row; }
      return top;
    };
    cost[start] = 0;
    while (queue.length) {
      const [, i] = pop();
      if (done[i]) continue;
      done[i] = 1;
      if (i === end) break;
      const x = i % W, z = Math.floor(i / W), here = spot(i);
      for (let dz = -1; dz < 2; dz++) for (let dx = -1; dx < 2; dx++) {
        const k = i + dx + dz * W;
        if (!dx && !dz || x + dx < 0 || x + dx >= W || z + dz < 0 || z + dz >= H || !free[k] || done[k] || dx && dz && !(free[i + dx] && free[i + dz * W])) continue;
        const sum = cost[i] + SQ * Math.hypot(dx, dz) + extra(here, spot(k));
        if (sum < cost[k]) { cost[k] = sum; back[k] = i; push([sum + far(k, to), k]); }
      }
    }
    if (!done[end]) return [from, to];
    const way = [to];
    for (let i = end; i >= 0; i = back[i]) way.unshift(spot(i));
    way.unshift(from);
    const short = [from];   // the corners alone, in place of every square
    for (let i = 0; i < way.length - 1;) { let k = way.length - 1; while (k > i + 1 && !clear(way[i], way[k])) k--; short.push(way[k]); i = k; }
    return short;
  };
}
/* The way past a row of places, each {p, seen}. seen(point): a camera's view, which is passed as soon as the way crosses it; without
   one the place itself is on the way. Returns the points and where each place was passed. */
export function walkPast(places, path) {
  const near = (way, place) => { let best = null; for (const p of finely(way, .2)) if (!place.seen || place.seen(p)) { const far = Math.hypot(p[0] - place.p[0], p[1] - place.p[1]); if (!best || far < best.far) best = {far, p}; } return best?.p; };
  const go = (row) => {   // straight from the first to the last, and by way of whatever that doesn't pass
    const way = path(row[0].p, row.at(-1).p), missed = row.findIndex((place, i) => i && i < row.length - 1 && !(place.seen && near(way, place)));
    if (missed < 0) return {way, marks:row.map((place, i) => i && i < row.length - 1 ? near(way, place) : place.p)};
    const one = go(row.slice(0, missed + 1)), two = go(row.slice(missed));
    return {way:[...one.way, ...two.way.slice(1)], marks:[...one.marks, ...two.marks.slice(1)]};
  };
  return go(places);
}
