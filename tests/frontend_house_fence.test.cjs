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
