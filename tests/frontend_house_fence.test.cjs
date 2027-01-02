const {test}=require("node:test");
const assert=require("node:assert/strict");
const {resolve}=require("node:path");
const {pathToFileURL}=require("node:url");
const load=name=>import(pathToFileURL(resolve(__dirname,`../custom_components/sentient/frontend/sentient-dashboard-house-${name}.js`)));

const room=(id,r,more={})=>({id,name:id,f:0,r,kind:"plain",...more});
const garden=(id,r,more={})=>room(id,r,{kind:"garden",out:1,...more});
const plan=rooms=>({floors:["Ground floor"],rooms,openings:[],stairs:[],items:[],places:{},lamps:[],hidden:[],shades:[]});
/* the tops of the fences drawn: every line 0.55 m above the ground it stands on */
async function rails(rooms,up=0){
  const {buildFloor}=await load("model");
  const floor=buildFloor(plan(rooms),0,{});
  const drawn=floor.group.children.flatMap(o=>{
    const a=o.geometry?.getAttribute("iA"),b=o.geometry?.getAttribute("iB");
    return a&&b&&Number.isFinite(o.geometry.instanceCount)?[...Array(o.geometry.instanceCount).keys()].map(i=>[a.getY(i),b.getY(i)]):[];
  });
  return drawn.filter(([a,b])=>Math.abs(a-(up+.55))<1e-6&&Math.abs(b-(up+.55))<1e-6).length;
}

const near=(a,b)=>Math.abs(a-b)<1e-6;
function outdoorLines(floor){
  return floor.group.children.flatMap(({geometry:g})=>{
    const a=g?.getAttribute("iA"),b=g?.getAttribute("iB"),w=g?.getAttribute("iW");
    if(!a||!b||!w||!Number.isFinite(g.instanceCount))return [];
    return Array.from({length:g.instanceCount},(_,i)=>i).filter(i=>w.getZ(i)===1).map(i=>
      [a,b].map(v=>[v.getX(i),v.getY(i),v.getZ(i)]));
  });
}

for(const [what,more,up] of [["a flat garden",{},0],["a raised garden",{up:.8},.8]])
  test(`${what} keeps its fence unless that is switched off`,async()=>{
    const house=room("hall",[0,0,4,4]);
    assert(await rails([house,garden("yard",[0,4,4,8],more)],up)>0);
    assert.equal(await rails([house,garden("yard",[0,4,4,8],{...more,unfenced:1})],up),0);
  });

test("a fence between two gardens goes only when neither wants one",async()=>{
  const house=room("hall",[0,0,8,4]);
  const two=(a,b)=>[house,garden("a",[0,4,4,8],{up:.8,...a}),garden("b",[4,4,8,8],{up:.8,...b})];
  const both=await rails(two({},{}),.8),one=await rails(two({unfenced:1},{}),.8);
  assert(one>0&&one<both);
  assert.equal(await rails(two({unfenced:1},{unfenced:1}),.8),0);
});

for(const [name,level,up] of [["flat",{},0],["shaped",{shape:[[0,0],[1,0],[1,1],[0,.8]]},0],
  ["raised",{up:.8},.8],["sloping",{up:.8,slope:{axis:"z",end:1.4}},1.4]]){
  test(`a saved ${name} garden part follows the parent's automatic fence setting`,async()=>{
    const {buildFloor}=await load("model");
    const saved=plan([room("hall",[0,0,4,3]),garden("yard",[0,3,4,5],{unfenced:1}),
      garden("part",[0,5,4,8],{of:"yard",...level})]);
    saved.openings.push({id:"gate",name:"Gate",room:"part",side:"E",at:.5,w:1,door:1,gate:1,sensor:"binary_sensor.gate"});
    saved.items.push({id:"fence",kind:"woodfence",f:0,r:[.2,6,2,6.14],height:1.2});
    // An upper terrace on the same plan still gets its own rail, drawn in local floor coordinates.
    saved.floors.push("Upper floor");
    saved.rooms.push(room("upper",[0,0,4,3],{f:1}),garden("terrace",[0,3,4,5],{f:1}));

    const model=buildFloor(JSON.parse(JSON.stringify(saved)),0,{});
    const noFence=outdoorLines(model);
    const automaticPosts=lines=>lines.filter(([[ax,ay,az],[bx,by,bz]])=>near(ax,bx)&&near(az,bz)&&near(by-ay,.55));
    assert.equal(automaticPosts(noFence).length,0);
    const attributes=model.mesh.geometry.attributes;
    const vertices=where=>Array.from({length:attributes.position.count},(_,i)=>i).some(where);
    assert(vertices(i=>{
      const p=attributes.position;
      return p.getX(i)>.19&&p.getX(i)<2.01&&p.getZ(i)>5.99&&p.getZ(i)<6.15&&p.getY(i)>.9;
    }),"explicit fence geometry remains");
    const gate=model.openings.find(o=>o.id==="gate");
    assert(gate.gate&&gate.sensor==="binary_sensor.gate");
    if(up){
      assert(vertices(i=>
        near(attributes.position.getZ(i),5)&&near(attributes.aA.getY(i),21)),"the retaining wall remains");
    }

    const upper=outdoorLines(buildFloor(saved,1,{}));
    assert(automaticPosts(upper).length>0,"the terrace keeps its rail");
    delete saved.rooms[1].unfenced;
    const fenced=outdoorLines(buildFloor(saved,0,{}));
    assert(automaticPosts(fenced).some(([[,,z]])=>z>5.1),"an older layout without the setting fences the joined part");
    assert(!automaticPosts(fenced).some(([[x,,z]])=>near(x,4)&&z>6.01&&z<6.99),"automatic posts leave space for the gate");
  });
}
