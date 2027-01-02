// A layout's own roofs: how high each stands over a spot, where walls under them are cut, which edges show, and what each is made of.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {resolve}=require("node:path");
const {pathToFileURL}=require("node:url");
const load=()=>import(pathToFileURL(resolve(__dirname,"../custom_components/sentient/frontend/sentient-dashboard-house-roofs.js")));
const close=(a,b,why)=>assert(Math.abs(a-b)<1e-6,`${why||""} ${a} is not ${b}`);
const STOREY=2.6,WALL=2.4,RIDGE=1.7;
// a long pitched roof on the upper floor, a wing crossing it at the same height, and a flat dormer on its north side
const home={roofs:[
  {id:"main",kind:"gable",f:1,r:[0,0,20,8],eave:.1,rise:4,ridge:"x"},
  {id:"wing",kind:"gable",f:1,r:[6,4,14,11],eave:.1,rise:4,ridge:"z"},
  {id:"dormer",kind:"flat",f:1,r:[2,1,5,2.5],eave:2.5},
]};

test("each roof's height is worked out above the ground floor, and the highest one over a spot wins",async()=>{
  const {roofsOf}=await load(),R=roofsOf(home,STOREY,WALL,RIDGE),[main,wing,dormer]=R.parts;
  close(main.eave,2.7);close(main.top,6.7);close(R.highest,6.7);
  close(main.at(10,0),2.7,"at the eaves");close(main.at(10,4),6.7,"on the ridge");close(main.at(10,2),4.7,"halfway up");
  assert.equal(main.at(21,4),-Infinity,"nothing beyond its outline");
  close(wing.at(10,9),6.7,"the wing's ridge runs the other way");close(wing.at(6,9),2.7);
  close(dormer.at(3,2),5.1,"a flat roof is level");
  close(R.top(3,2),5.1,"the dormer stands over the slope it rises out of");
  close(R.top(3,2,dormer),4.7,"and without it the slope is what is there");
  close(R.top(8,7),Math.max(main.at(8,7),wing.at(8,7)),"in the valley the higher of the two");
  assert.equal(R.top(30,30),-Infinity);
  // without its own figures a roof sits on its floor's walls and rises as the one pitched roof does
  const plain=roofsOf({roofs:[{id:"a",kind:"gable",f:0,r:[0,0,4,4]}]},STOREY,WALL,RIDGE).parts[0];
  close(plain.eave,WALL);close(plain.top,WALL+RIDGE);assert.equal(plain.alongX,true);
  assert.deepEqual(roofsOf({},STOREY,WALL,RIDGE).parts,[]);assert.equal(roofsOf({roofs:[{id:"bad"}]},STOREY,WALL,RIDGE).parts.length,0);
});

test("a wall under the roofs is cut where one starts, ends or turns over its ridge, and into short runs between",async()=>{
  const {roofsOf,roofRuns,ROOF_STEP}=await load(),R=roofsOf(home,STOREY,WALL,RIDGE);
  const across=roofRuns(R,-1,9,false),marks=new Set(across.flat().map(v=>+v.toFixed(6)));
  for(const z of [-1,0,1,2.5,4,8,9]) assert(marks.has(z),`a cut at ${z}`);   // the main roof's eaves and ridge, the dormer's two edges, where the wing starts
  assert(!marks.has(11),"not beyond the run itself");
  assert(across.every(([a,b])=>b-a>0&&b-a<=ROOF_STEP+1e-9));
  close(across[0][0],-1);close(across.at(-1)[1],9);
  for(let i=1;i<across.length;i++) close(across[i][0],across[i-1][1],"no gap");
  const along=new Set(roofRuns(R,0,20,true).flat().map(v=>+v.toFixed(6)));
  for(const x of [2,5,6,10,14]) assert(along.has(x),`a cut at ${x}`);   // the dormer, the wing's eaves and its ridge
});

test("an edge shows only where no other roof rises over it",async()=>{
  const {roofsOf,roofShown}=await load(),R=roofsOf(home,STOREY,WALL,RIDGE);
  // the main roof's south eaves run under the wing between its two sides
  const eaves=roofShown(R,[0,2.7,8],[20,2.7,8]);
  assert.equal(eaves.length,2);close(eaves[0][0][0],0);close(eaves[0][1][0],6);close(eaves[1][0][0],14);close(eaves[1][1][0],20);
  // its ridge is on top all the way, the wing's only south of the main slope
  assert.equal(roofShown(R,[0,6.7,4],[20,6.7,4]).length,1);
  const wing=roofShown(R,[10,6.7,4],[10,6.7,11]);
  assert.equal(wing.length,1);close(wing[0][1][2],11);
});

test("a pitched roof is two slopes with walls under its eaves and closing both ends; a flat one has sides down to what it stands on",async()=>{
  const {roofsOf,roofFaces,roofEaves,ROOF_INSET}=await load(),R=roofsOf(home,STOREY,WALL,RIDGE),[main,,dormer]=R.parts,up=STOREY;
  const gable=roofFaces(R,main,up,WALL,STOREY),slopes=gable.faces.filter(face=>face.k===2),walls=gable.faces.filter(face=>face.k===0);
  assert.deepEqual(slopes.map(face=>face.side),["N","S"]);
  for(const slope of slopes){ const ys=slope.p.map(p=>p[1]); close(Math.min(...ys),.1);close(Math.max(...ys),4.1); assert(slope.n[1]>0,"it faces up"); }
  assert(slopes[0].n[2]<0&&slopes[1].n[2]>0,"and out, each its own way");
  // on an upper floor with its eaves below the ceiling, its walls start at the ceiling of the floor underneath
  close(Math.min(...walls.flatMap(face=>face.p.map(p=>p[1]))),WALL-STOREY);
  assert.equal(walls.filter(face=>face.p.length===3).length,2,"a triangle closes each end");
  for(const end of walls.filter(face=>face.p.length===3)) assert([ROOF_INSET,20-ROOF_INSET].some(x=>end.p.every(p=>Math.abs(p[0]-x)<1e-9)),"inside the outline");
  assert(gable.edges.length>=5);assert(gable.edges.every(([a,b])=>a.length===3&&b.length===3));
  // the dormer: its top, and sides that follow the slope down; along a wall of its own floor only the strip above that wall
  const free=roofFaces(R,dormer,up,WALL,STOREY),top=free.faces.find(face=>face.k===2);
  assert(top.p.every(p=>Math.abs(p[1]-2.5)<1e-9));
  const front=free.faces.filter(face=>face.k===0&&face.n[2]===-1),lowest=faces=>Math.min(...faces.flatMap(face=>face.p.map(p=>p[1])));
  close(lowest(front),main.at(3,1-.03)-up,"down to the slope");
  const held=roofFaces(R,dormer,up,WALL,STOREY,(alongX,where)=>alongX&&where===1).faces.filter(face=>face.k===0&&face.n[2]===-1);
  close(lowest(held),WALL,"down to the top of its own wall");
  assert.equal(free.faces.filter(face=>face.k===0&&face.n[2]===1).length,0,"nothing where the slope is already higher than it");
  assert(roofEaves(R).length>8&&roofEaves(R).every(([p,q])=>Math.hypot(q[0]-p[0],q[1]-p[1],q[2]-p[2])>.1));
});

test("an upper floor's plate follows an L of rooms, leaving the recess open",async()=>{
  const {plateShape}=await load(),area=rows=>rows.reduce((n,[a,b,c,d])=>n+(c-a)*(d-b),0);
  const L=plateShape([-.1,-.1,10.1,10.1],[[0,0,10,4],[6,4,10,10]],.1);
  close(area(L.empty),6*6,"the recess, less the edge round the rooms");
  assert.equal(L.edges.length,6);assert.equal(L.corners.length,6);
  const box=plateShape([-.1,-.1,10.1,4.1],[[0,0,5,4],[5,0,10,4]],.1);
  assert.deepEqual(box.empty,[]);assert.equal(box.edges.length,4);assert.equal(box.corners.length,4);
});

test("a wall on a pitched roof's end is known as part of its gable, and one under its eaves or a flat roof isn't",async()=>{
  const {roofsOf,onGable}=await load(),R=roofsOf(home,STOREY,WALL,RIDGE);
  assert(onGable(R,false,.3,4,1));assert(onGable(R,false,19.7,1,1));assert(onGable(R,true,10.7,10,1),"the wing's end");
  assert(onGable(R,false,.3,4,0),"the floor underneath carries on into it");assert(!onGable(R,false,.3,4,0,true));
  assert(!onGable(R,true,.3,10,1),"under the eaves");assert(!onGable(R,false,5,4,1),"inside");assert(!onGable(R,false,.3,.1,1),"the house's own corner");
  assert(!onGable(R,true,10.7,17,0),"beside it");
});

test("a window the slope cuts through lies in the slope; one in a dormer or under a high roof stays in its wall",async()=>{
  const {roofsOf,rooflight}=await load(),R=roofsOf(home,STOREY,WALL,RIDGE),main=R.parts[0];
  const pane=rooflight(R,true,1.4,17,.6,STOREY,2.05);
  assert(pane);close(pane.p[1][0]-pane.p[0][0],.6);
  close(Math.hypot(pane.p[2][1]-pane.p[1][1],pane.p[2][2]-pane.p[1][2]),1.1,"its length is along the slope");
  for(const [x,y,z] of pane.p){const over=y+STOREY-main.at(x,z);assert(over>.02&&over<.12,`just over the slope: ${over}`);}
  assert(pane.n[1]>0&&pane.n[2]<0,"it faces up and out");close(Math.hypot(...pane.n),1);
  assert(rooflight(R,true,6.6,2,.6,STOREY,2.05).n[2]>0,"on the other side, the other way");
  assert.equal(rooflight(R,true,1.4,3,.6,STOREY,2.05),null,"in the dormer");
  assert.equal(rooflight(R,true,3,17,.6,STOREY,2.05),null,"where the roof is high enough");
  assert.equal(rooflight(R,false,.3,1,.6,STOREY,2.05),null,"in a gable end");
});

test("a narrow roof keeps its wall inset inside the rectangle",async()=>{
  const {roofsOf,roofFaces}=await load(),R=roofsOf({roofs:[{id:"tiny",kind:"gable",f:0,r:[0,0,.3,.3],eave:.2,rise:.7}]},STOREY,WALL,RIDGE);
  const part=R.parts[0];
  assert(part.inset>0&&part.inset<.15);
  const faces=roofFaces(R,part,0,WALL,STOREY).faces;
  assert(faces.every(face=>face.p.every(([x,y,z])=>Number.isFinite(y)&&x>=0&&x<=.3&&z>=0&&z<=.3)));
  const triangles=faces.filter(f=>f.p.length===3);
  assert.equal(triangles.length,2);
  assert(triangles.every(f=>f.p[0][2]<f.p[1][2]));
});

test("roofs on lower storeys do not cut upper ceilings or turn their windows into rooflights",async()=>{
  const {roofsOf,rooflight,roofCeilingTiles}=await load(),R=roofsOf({roofs:[{id:"lower",kind:"gable",f:0,r:[0,0,4,4],eave:.1,rise:1}]},STOREY,WALL,RIDGE);
  assert.equal(R.top(2,1,null,1),-Infinity);
  assert.equal(rooflight(R,true,1,2,.6,STOREY,2.05,1.1,1),null);
  assert.deepEqual(roofCeilingTiles(R,[0,0,4,4],1,STOREY,WALL),[[0,0,4,4]]);
  const giant=roofsOf({roofs:[{id:"large",kind:"gable",f:0,r:[0,0,200,200],eave:1,rise:4}]},STOREY,WALL,RIDGE);
  assert(roofCeilingTiles(giant,[0,0,200,200],0,0,WALL).length<=4096);
});

test("a gable infill does not put an opaque face in front of existing doors or windows",async()=>{
  const {roofsOf,roofFaces}=await load(),R=roofsOf({roofs:[{id:"main",kind:"gable",f:1,r:[-.4,-.4,10.4,8.4],eave:.1,rise:4.2}]},STOREY,WALL,RIDGE);
  const part=R.parts[0],west=-.4+part.inset;
  const faces=roofFaces(R,part,STOREY,WALL,STOREY,(alongX,where)=>!alongX&&Math.abs(where-west)<.01).faces;
  const end=faces.filter(face => face.k===0&&face.n[0]===-1);
  assert(end.length,"gable wall still closes above the original room");
  assert(end.every(face=>face.p.every(p=>p[1]>=WALL-1e-6)),"infill never seals lower openings");
});

test("fit wide roof overhangs without blocking openings at any ordinary overhang",async()=>{
  const {roofsOf,fitRoofs,roofFaces,onGable}=await load();
  const walls=[{alongX:false,at:0,way:-1,from:0,to:8},{alongX:false,at:10,way:1,from:0,to:8},{alongX:true,at:0,way:-1,from:0,to:10},{alongX:true,at:8,way:1,from:0,to:10}];
  for(const over of [.1,.25,.4,.8]){
    const R=fitRoofs(roofsOf({roofs:[{id:"a",kind:"gable",f:0,r:[-over,-over,10+over,8+over],eave:.1,rise:4.2,ridge:"x"}]},STOREY,WALL,RIDGE),()=>walls);
    const wallAt=(alongX,where,u)=>walls.some(w=>w.alongX===alongX&&Math.abs(w.at-where)<.3&&u>w.from-.13&&u<w.to+.13);
    const faces=roofFaces(R,R.parts[0],0,WALL,STOREY,wallAt).faces.filter(face=>face.k===0);
    assert(faces.length>0);
    assert(faces.every(face=>face.p.every(([x,y,z])=>y>=WALL-1e-6&&x>=-over&&x<=10+over&&z>=-over&&z<=8+over)));
    assert(onGable(R,false,0,4,0));
    assert(!onGable(R,false,0,0,0,true));
  }
});

test("a flat roof at ceiling height meets the outside wall and leaves a single surface over the room",async()=>{
  const {buildFloor,shellOf,H}=await import(pathToFileURL(resolve(__dirname,"../custom_components/sentient/frontend/sentient-dashboard-house-model.js")));
  const home={floors:["Ground", "Upper"],rooms:[
    {id:"ground",kind:"none",f:0,r:[0,0,6,4]}, {id:"upper",kind:"none",f:1,r:[0,0,6,4]},
  ],openings:[],stairs:[],items:[],lamps:[],places:{},roofs:[{id:"flat",kind:"flat",f:1,r:[-.2,-.2,3,4.2]}]};
  const shell=shellOf(home,1,{},buildFloor(home,1,{}));
  const {position:p,aK:k}=shell.mesh.geometry.attributes;
  const vertices=Array.from({length:p.count},(_,i)=>[p.getX(i),p.getY(i),p.getZ(i),k.getX(i)]);
  const northTop=Math.max(...vertices.filter(([x,,z,kind])=>x>.2&&x<2.8&&Math.abs(z+.12)<1e-6&&kind===0).map(([,y])=>y));
  close(northTop,H,"wall top reaches the flat roof");
  const ceiling=vertices.filter(([, , ,kind])=>kind===4);
  assert(ceiling.some(([x])=>x>5),"the ceiling still covers the part of the room beyond the flat roof");
  assert(ceiling.every(([x])=>x>=3-1e-6),"the roof and ceiling do not overlap on the same plane");
});
