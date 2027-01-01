const {test}=require("node:test");
const assert=require("node:assert/strict");
const {resolve}=require("node:path");
const {pathToFileURL}=require("node:url");
const load=name=>import(pathToFileURL(resolve(__dirname,`../custom_components/sentient/frontend/sentient-dashboard-house-${name}.js`)));
const room=(id,r,shape,more={})=>({id,name:id,f:0,r,...(shape&&{shape}),...more});
const build=async rooms=>(await load("polygons")).interiorFloorGeometry({rooms},0);
const close=(a,b)=>assert(Math.abs(a-b)<1e-6,[a,b]);
test("concave interior floor triangulates either winding without filling the recess",async()=>{
  const {interiorOutline,triangulateInterior,polygonArea,polygonRoomAt}=await load("polygons");
  const shape=[[0,0],[1,0],[1,.4],[.4,.4],[.4,1],[0,1]];
  for(const s of [shape,[...shape].reverse()]){
    const r=room("L",[0,0,5,5],s),p=interiorOutline(r),tri=triangulateInterior(p);
    assert.equal(tri.length,4);close(tri.reduce((n,t)=>n+polygonArea(t),0),16);
    const G=await build([r]);assert.equal(G.ok,true);assert.equal(G.walls.length,6);
    assert.equal(polygonRoomAt(G,4,4),null);assert.equal(polygonRoomAt(G,1,4).id,"L");
  }
});
test("two diagonal triangles share one actual wall, with opposite normals and exact door width",async()=>{
  const {polygonOpening}=await load("polygons");
  const a=room("a",[0,0,4,4],[[0,0],[1,0],[0,1]]),b=room("b",[0,0,4,4],[[1,0],[1,1],[0,1]]);
  const G=await build([a,b]);assert.equal(G.ok,true);
  const shared=G.walls.filter(w=>!w.outer);assert.equal(shared.length,1);close(shared[0].length,Math.sqrt(32));assert.equal(G.walls.filter(w=>w.outer).length,4);
  const [x,y]=shared[0].sources.map(s=>s.out);close(x[0]+y[0],0);close(x[1]+y[1],0);
  const door=polygonOpening(G,{room:"a",edge:1,at:.5,w:1});assert.equal(door.run,shared[0]);close(door.centre[0],2);close(door.centre[1],2);close(Math.hypot(door.to[0]-door.from[0],door.to[1]-door.from[1]),1);
  assert.equal(polygonOpening(G,{room:"a",edge:1,at:.02,w:1}),null,"opening cannot overrun the actual edge");
  assert.equal(polygonOpening(G,{room:"a",side:"E",at:.5,w:1}),null,"polygon does not guess old cardinal edge");
  const joined=await build([a,{...b,of:"a"}]);assert.equal(joined.ok,true);assert.equal(joined.walls.filter(w=>!w.outer).length,0);
});
test("partial diagonal adjacency splits only its shared portion and forbids crossing the junction",async()=>{
  const {polygonOpening}=await load("polygons");
  const a=room("a",[0,0,6,6],[[0,0],[1,0],[0,1]]);
  const b=room("b",[2,2,6,6],[[1,0],[1,1],[0,1]]); // diagonal from (6,2) to (2,6) is not the same line
  const g=await build([a,b]);assert.equal(g.ok,true);assert.equal(g.walls.filter(w=>!w.outer).length,0);
  const c=room("c",[2,0,6,4],[[1,0],[1,1],[0,1]]);
  const G=await build([a,c]);assert.equal(G.ok,true);
  const shared=G.walls.filter(w=>!w.outer);assert.equal(shared.length,1);close(shared[0].length,Math.sqrt(32));
  const ext=G.walls.find(w=>w.outer&&w.sources.some(s=>s.room===a&&s.edge===1));assert(ext);close(ext.length,Math.sqrt(8));
  assert.equal(polygonOpening(G,{room:"a",edge:1,at:2/3,w:1}),null,"no opening across a shared/exterior change");
});
test("overlap, self-crossing, invalid extent and thin collinear overlap are rejected",async()=>{
  const square=room("a",[0,0,4,4]);
  for(const b of [room("b",[0,0,4,4]),room("b",[3.9,0,8,4]),room("b",[1,1,2,2]),room("b",[2,2,6,6],[[0,0],[1,0],[0,1]])]){
    assert.deepEqual(await build([square,b]),{ok:false,reason:"overlapping_rooms",rooms:["a","b"]});
  }
  for(const shape of [[[0,0],[1,1],[1,0],[0,1]],[[.1,0],[1,0],[1,1],[.1,1]],[[0,0],[1,0],[1,1],[1,1],[0,1]]]){
    assert.equal((await build([room("bad",[0,0,1,1],shape)])).reason,"invalid_outline");
  }
});
test("rectangular legacy cardinal openings retain exact offsets and wall geometry",async()=>{
  const {polygonOpening}=await load("polygons"),{wallsOf}=await load("plan");
  const rooms=[room("a",[0,0,4,4]),room("b",[4,0,6,4])],G=await build(rooms);
  assert.equal(G.ok,true);
  const old=wallsOf({rooms},0).map(w=>[w.o,w.c,w.a,w.b,w.outer,w.rooms.map(r=>r.id)].join("|")).sort();
  const next=G.walls.map(w=>{const flat=Math.abs(w.from[1]-w.to[1])<1e-6,k=flat?0:1;return [flat?"x":"z",w.from[1-k],w.from[k],w.to[k],w.outer,w.rooms.map(r=>r.id)].join("|");}).sort();
  assert.deepEqual(next,old);
  for(const [side,centre] of [["N",[1,0]],["S",[1,4]],["W",[0,1]],["E",[4,1]]]){
    const p=polygonOpening(G,{room:"a",side,at:.25,w:.8});assert(p);close(p.centre[0],centre[0]);close(p.centre[1],centre[1]);
  }
});

test("diagonal aperture cuts actual wall panels and occlusion, not the enclosing rectangle",async()=>{
  const {polygonWallPanels,polygonMeshData,polygonWallOcclusion}=await load("polygons");
  const a=room("a",[0,0,4,4],[[0,0],[1,0],[0,1]]),b=room("b",[0,0,4,4],[[1,0],[1,1],[0,1]]);
  const G=await build([a,b]),door={id:"door",room:"a",edge:1,at:.5,w:1,door:1},P=polygonWallPanels(G,[door]);
  assert.equal(P.ok,true);
  const shared=P.runs.find(r=>!r.wall.outer),area=shared.panels.reduce((n,p)=>n+(p.b-p.a)*(p.y1-p.y0),0);
  close(area-Math.sqrt(32)*2.4,-2);assert.equal(shared.holes.length,1);
  assert.equal(polygonWallOcclusion(P,[1,1,1],[3,1,3]),null,"camera/light ray through real opening");
  assert(polygonWallOcclusion(P,[.4,1,1],[2,1,3]),"outside actual opening remains blocked");
  assert(polygonWallOcclusion(P,[1,2.2,1],[3,2.2,3]),"lintel blocks higher ray");
  const mesh=polygonMeshData(G,P);assert(mesh&&mesh.indices.length>50&&mesh.vertices.length===mesh.normals.length);
  assert(mesh.faces.some(f=>f.kind==="opening_reveal"));assert(mesh.faces.some(f=>f.kind==="wall"&&f.room==="a"&&!f.outer));assert(mesh.faces.some(f=>f.kind==="wall"&&f.room==="b"&&!f.outer));
  assert.deepEqual(polygonWallPanels(G,[door,{...door,id:"same"}]),{ok:false,reason:"overlapping_openings",opening:"same"});
  assert.deepEqual(polygonWallPanels(G,[{...door,at:.01}]),{ok:false,reason:"invalid_opening",opening:"door"});
});
test("an angled wall can run from any side to any other, and saved corner-to-corner pairs still read",async()=>{
  const {splitShapes,wallEnds,outlinePoint,diagonalShapes,diagonalPairs}=await load("polygons");
  for(const which of [0,1]){const [a,b]=diagonalShapes(which),ends=wallEnds(a,b);assert(ends);assert.deepEqual(splitShapes(...ends).map(s=>s.length),[3,3]);}
  const [a,b]=splitShapes([.3,0],[.6,1]);
  assert.deepEqual(a,[[.3,0],[1,0],[1,1],[.6,1]]);assert.deepEqual(b,[[.6,1],[0,1],[0,0],[.3,0]]);
  assert.deepEqual(wallEnds(a,b),[[.3,0],[.6,1]]);
  assert.deepEqual(splitShapes([0,0],[1,.4]),[[[0,0],[1,0],[1,.4]],[[1,.4],[1,1],[0,1],[0,0]]]);
  assert.equal(splitShapes([.2,0],[.8,0]),null);assert.equal(splitShapes([0,0],[1,0]),null);assert.equal(splitShapes([.5,.5],[1,0]),null);
  assert.equal(wallEnds(a,[[.5,1],[0,1],[0,0],[.3,0]]),null);
  assert.deepEqual(outlinePoint([1,1,5,3],2,.4),[.25,0]);assert.deepEqual(outlinePoint([1,1,5,3],1.1,9),[0,1]);assert.deepEqual(outlinePoint([1,1,5,3],4.9,2.5),[1,.75]);
  const base={f:0,r:[0,0,4,4],kind:"none",own:1,angle_pair:"a"},
    home={rooms:[{...base,id:"a",name:"A",shape:a},{...base,id:"b",name:"B",shape:b}],openings:[],items:[],stairs:[],places:{}},
    checked=diagonalPairs(home,0);
  assert.equal(checked.ok,true,checked.reason);
  const shared=checked.geometry.walls.filter(w=>!w.outer);assert.equal(shared.length,1);
  assert(Math.abs(shared[0].length-Math.hypot(1.2,4))<1e-9);
});
