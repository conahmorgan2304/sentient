// The live figure in the 3D house: from somebody's feet in a camera's picture to a spot on the ground, walked between real
// spots only, never guessed, and forgotten once nobody is seen.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {join, resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const root = resolve(__dirname, "../custom_components/sentient/frontend");
const load = (name) => import(pathToFileURL(join(root, `sentient-dashboard-house-${name}.js`)));
const flat = () => 0;
const close = (a, b, by, why) => assert(a && Math.hypot(a[0] - b[0], a[1] - b[1]) < by, `${why || ""} ${a} should be ${b}`);

test("a point of the picture goes back to the ground it came from, through a flat lens and a very wide one", async () => {
  const {seenAt} = await load("plan"), {groundWay, meetsGround} = await load("people");
  for (const camera of [{aim:180, h:4.4, wide:100, far:8, tilt:56}, {aim:160, h:2.3, wide:105, far:7, tilt:46}, {aim:0, h:1.3, wide:175, far:5, tilt:32}, {aim:171, h:2.4, wide:165, far:6, tilt:90}, {aim:30, h:2.4, wide:90, far:5}]) {
    for (const ratio of [9 / 16, 3 / 4]) {
      const see = seenAt(camera, ratio), way = groundWay(camera, ratio);
      let n = 0;
      for (let dx = -6; dx <= 6; dx += .5) for (let dz = -6; dz <= 6; dz += .5) {
        const at = see(dx, dz);
        if (!at) continue;
        n++;
        close(meetsGround([10, camera.h, 20], way(at), flat), [10 + dx, 20 + dz], .02, JSON.stringify(camera));
      }
      assert(n > 10, "it sees some ground");
    }
  }
  assert.equal(groundWay({aim:0, h:2, wide:90, far:5, tilt:10}, 9 / 16)([.5, 0]), null, "above the horizon there is no ground");
});

test("on ground at two heights, the spot is on the part that is really there", async () => {
  const {seenAt} = await load("plan"), {groundWay, meetsGround} = await load("people"), camera = {aim:180, h:3, wide:90, far:9, tilt:45};
  const at = (x, z) => z > 4 ? -.5 : 0;   // half a metre lower from four metres out
  const low = seenAt({...camera, h:3.5}, 9 / 16)(1, 6), high = seenAt(camera, 9 / 16)(1, 2);
  close(meetsGround([0, 3, 0], groundWay(camera, 9 / 16)(low), at), [1, 6], .02, "lower part");
  close(meetsGround([0, 3, 0], groundWay(camera, 9 / 16)(high), at), [1, 2], .02, "upper part");
});

test("a camera with two lenses in one picture places people by the lens that sees them", async () => {
  const {seenAt, lensesOf, sightOf} = await load("plan"), {placed} = await load("people");
  const home = {rooms:[{id:"y", f:0, r:[-10, -10, 10, 10], out:1}]};
  const camera = {id:"camera.two", room:"y", p:[.5, .5], h:2.4, far:7, aim:90, wide:90, tilt:40, lenses:"above", aim2:270, wide2:100, tilt2:45};
  const lenses = lensesOf(camera), views = lenses.map((lens) => ({camera:lens, ...sightOf(home, lens, [])}));
  assert.deepEqual(lenses.map((lens) => [lens.aim, lens.wide, lens.tilt, lens.part]), [[90, 90, 40, [0, 0, 1, .5]], [270, 100, 45, [0, .5, 1, 1]]]);
  const right = seenAt(lenses[0], 9 / 16)(3, .5), left = seenAt(lenses[1], 9 / 16)(-3, .5);
  const one = placed(views, [right[0], right[1] / 2], 18 / 16, flat), two = placed(views, [left[0], .5 + left[1] / 2], 18 / 16, flat);
  close(one.p, [3, .5], .03, "upper"); close(two.p, [-3, .5], .03, "lower");
  assert.deepEqual([one.view, two.view], views);
  assert.equal(placed(views, [.5, .4999], 18 / 16, flat).p, null, "feet cut off at the bottom of the upper picture");
  assert.deepEqual(lensesOf({id:"camera.one"}), [{id:"camera.one"}]);
});

test("no spot is made up: feet out of the picture, or nowhere the camera looks", async () => {
  const {seenAt, sightOf} = await load("plan"), {placed} = await load("people");
  const home = {rooms:[{id:"y", f:0, r:[-10, 0, 10, 20], out:1}]}, camera = {id:"camera.a", room:"y", p:[.5, 0], h:2.4, far:6, aim:180, wide:90, tilt:40};
  const views = [{camera, ...sightOf(home, camera, [])}], see = (x, z) => seenAt(camera, 9 / 16)(x, z);
  close(placed(views, see(1, 4), 9 / 16, flat).p, [1, 4], .03);
  assert.equal(placed(views, [.5, 1], 9 / 16, flat).p, null, "the feet are below the picture");
  assert.equal(placed(views, see(0, 9), 9 / 16, flat).p, null, "three metres past what it sees");
  close(placed(views, see(0, 6.5), 9 / 16, flat).p, [0, 6], .1, "a little past it: at its edge");
  const outside = (x) => x > 0, wall = placed(views, see(-.4, 4), 9 / 16, flat, outside).p;
  assert(wall[0] > 0 && Math.hypot(wall[0] + .4, wall[1] - 4) < .76, `a little inside the wall: beside it, ${wall}`);
  assert.equal(placed(views, see(-2, 4), 9 / 16, flat, outside).p, null, "nobody stands well inside a wall");
  assert.equal(placed([], [.5, .5], 9 / 16, flat), null, "a camera that isn't on the layout");
});

const crew = async (more = {}) => {
  const {followed} = await load("people"), clock = {t:100}, on = new Set(["camera.a", "camera.b"]);
  const views = {"camera.a":{camera:{id:"camera.a"}}, "camera.b":{camera:{id:"camera.b"}}};
  const crowd = followed({now:() => clock.t, seen:(id) => on.has(id), find:(id, [x, z]) => views[id] ? {view:views[id], f:0, p:z > 90 ? null : [x, z]} : null, ...more});
  return {crowd, clock, on, say:(id, camera, at, rest) => crowd.take({people:[{id, camera, at, ago:0, ...rest}]})};
};

test("the figure walks from one real spot to the next and never past it", async () => {
  const {crowd, clock, say} = await crew();
  say("1", "camera.a", [0, 0]);
  assert.deepEqual(crowd.look().spots[0].p, [0, 0]);
  clock.t += .8; say("1", "camera.a", [2, 0]);
  assert.deepEqual(crowd.look().spots[0].p, [0, 0], "it starts from where it was");
  clock.t += .4;
  const half = crowd.look().spots[0];
  assert(half.walking && Math.abs(half.p[0] - 1) < .01, `half way: ${half.p}`);
  for (let i = 0; i < 40; i++) { clock.t += .1; assert(crowd.look().spots[0].p[0] <= 2 + 1e-9, "not a step further than a camera saw"); }
  assert.deepEqual([crowd.look().spots[0].p, crowd.look().spots[0].walking], [[2, 0], false]);
});

test("when nobody is seen the last real spot is marked for a minute, then forgotten", async () => {
  const {crowd, clock, on, say} = await crew();
  say("1", "camera.a", [3, 4]);
  clock.t += 1; say("1", "camera.a", [3, 4], {over:true});
  let now = crowd.look();
  assert.deepEqual([now.spots.length, now.last.p], [0, [3, 4]]);
  clock.t += 30; assert(crowd.look().last.left < .6);
  clock.t += 31; now = crowd.look();
  assert.deepEqual([now.last, crowd.size], [null, 0]);
  // somebody else is seen: that is where to look, not at the old mark
  say("2", "camera.a", [1, 1]); say("2", "camera.a", [1, 1], {over:true}); say("3", "camera.b", [8, 8]);
  assert.equal(crowd.look().last, null);
  // the end of an event that never arrived: the camera's own sensor says nobody is there
  on.delete("camera.b"); clock.t += 21; now = crowd.look();
  assert.deepEqual([now.spots.length, now.last.p], [0, [8, 8]]);
  // A camera sensor still saying "person" does not establish their feet
  // are on the same coordinates five minutes after the last frame.
  say("4", "camera.a", [5, 5]); clock.t += 300;
  assert.deepEqual([crowd.look().spots.length,crowd.look().areas.map(v=>v.camera.id)],[0,["camera.a"]]);
  say("4", "camera.a", [5, 5], {over:true, hidden:true});
  assert.deepEqual([crowd.look().spots.length, crowd.look().last], [0, null], "gone somewhere the household chose not to watch: no mark either");
});

test("old frames can only show camera coverage, never current feet or a newly timed last mark", async()=>{
  const {crowd,clock,on,say}=await crew();
  on.delete("camera.a");
  say("old","camera.a",[1,1],{ago:300});
  assert.deepEqual(crowd.look(),{spots:[],areas:[],last:null});
  on.add("camera.a");
  say("old","camera.a",[1,1],{ago:300});
  assert.deepEqual([crowd.look().spots.length,crowd.look().areas.map(v=>v.camera.id)],[0,["camera.a"]]);
  assert.equal(crowd.feet("camera.a").n,0,"old snapshots cannot calibrate a camera");
  crowd.again();assert.equal(crowd.look().spots.length,0,"rebuilding the layout cannot revive stale coordinates");
  say("old","camera.a",[6,5],{ago:0});
  assert.deepEqual([crowd.look().spots[0].p,crowd.look().spots[0].walking],[[6,5],false],"fresh observation does not animate from an old guess");
  say("old","camera.a",[1,1],{ago:300});
  assert.deepEqual(crowd.look().spots[0].p,[6,5],"late older frame cannot move the current marker");
  clock.t+=21;
  assert.deepEqual([crowd.look().spots.length,crowd.look().areas.map(v=>v.camera.id)],[0,["camera.a"]]);
  on.delete("camera.a");assert.deepEqual(crowd.look(),{spots:[],areas:[],last:null});
  on.add("camera.a");say("missing","camera.a",[3,4],{ago:undefined});
  assert.equal(crowd.size,0,"missing time never supplies coordinates");
  say("negative","camera.a",[3,4],{ago:-1});assert.equal(crowd.size,0);
  say("old","camera.a",[3,4],{ago:599});clock.t+=2;
  assert.equal(crowd.size,1);assert.deepEqual(crowd.look(),{spots:[],areas:[],last:null},"client also respects server retention");
  say("recent","camera.a",[2,3],{ago:12});
  clock.t+=1;say("recent","camera.a",[2,3],{over:true});
  assert(crowd.look().last.left<.82,"ring age is the actual earlier frame, not its receipt");
  say("recent","camera.a",[2,3],{over:true,hidden:true});
  assert.equal(crowd.look().last,null,"late hidden event clears the last spot");
});
test("stale multi-lens tracks light camera-wide coverage, not the old lens", async()=>{
  const views=[{camera:{id:"camera.a",lens:1}},{camera:{id:"camera.a",lens:2}}];
  const {crowd,say,clock}=await crew({find:()=>({view:views[0],p:[1,1],f:0}),coverage:()=>views});
  say("one","camera.a",[1,1]);assert.equal(crowd.look().spots.length,1);
  clock.t+=21;assert.deepEqual(crowd.look().areas,views);
  say("one","camera.a",[1,1]);assert.equal(crowd.look().spots.length,1);assert.equal(crowd.look().areas.length,0);
});

test("feet out of the picture light the area, and two cameras on one person make one figure", async () => {
  const {crowd, say} = await crew();
  say("1", "camera.a", [0, 99]);
  let now = crowd.look();
  assert.deepEqual([now.spots.length, now.areas.map((view) => view.camera.id), crowd.knows("camera.a"), crowd.knows("camera.b")], [0, ["camera.a"], true, false]);
  say("1", "camera.a", [0, 0, 3.2]); // the recording's timestamp is not a coordinate
  assert.deepEqual([crowd.look().spots.length,crowd.look().areas.length],[0,1],"malformed three-value frame cannot establish a position");
  say("1", "camera.a", [0, 0]);
  assert.deepEqual([crowd.look().spots[0].p,crowd.look().spots[0].walking,crowd.look().areas],[[0,0],false,[]],"valid fresh frame restores localisation after below-picture feet");
  say("2", "camera.b", [.8, 0]);
  now = crowd.look();
  assert.deepEqual([now.spots.map((spot) => spot.cameras), now.areas], [[["camera.a", "camera.b"]], []]);
  say("3", "camera.a", [.4, 0]);
  assert.equal(crowd.look().spots.length, 2, "one camera seeing two people is two people, however close");
  assert.equal(crowd.take({clear:true}), true);
  assert.deepEqual([crowd.size, crowd.look()], [0, {spots:[], areas:[], last:null}]);
});

test("the page asks again after Sentient or the connection has been away, and stops for good when it is closed or switched off", async () => {
  const {listen} = await load("people"), heard = [], asks = [];
  let ended = 0, ready = null, refuse = null;
  const connection = {addEventListener:(type, fn) => { ready = fn; }, removeEventListener:() => { ready = null; },
    subscribeMessage:async (fn, msg, options) => { if (refuse) throw refuse; asks.push([fn, msg.type, options.resubscribe]); return () => { ended++; }; }};
  const stop = listen({hass:() => ({connection}), take:(event) => heard.push(event), wait:5}), rest = (ms) => new Promise((done) => setTimeout(done, ms));
  await rest(1);
  assert.deepEqual(asks.map((row) => row.slice(1)), [["sentient/house/people", false]]);
  asks[0][0]({stopped:true}); await rest(20);
  assert.equal(asks.length, 2, "Sentient was loaded again");
  ready(); await rest(1);
  assert.equal(asks.length, 3, "Home Assistant was away");
  stop(); await rest(10);
  assert.deepEqual([asks.length, ended, ready], [3, 1, null]);
  asks[2][0]({people:[]});
  assert.equal(heard.filter((event) => event.people).length, 0, "nothing is taken once it is closed");
  refuse = {code:"not_enabled"};
  const other = listen({hass:() => ({connection}), take:() => {}, wait:5}); await rest(20); refuse = null; await rest(20);
  assert.equal(asks.length, 3, "switched off: it doesn't keep asking");
  other();
});

test("standing on a few known spots finds the camera's real angles", async () => {
  const {seenAt} = await load("plan"), {lineUp, outBy} = await load("people");
  const real = {aim:187, tilt:52, wide:96, h:3, far:8}, set = {aim:180, tilt:44, wide:100, h:3, far:8}, see = seenAt(real, 9 / 16);
  const stood = [[-2, 3], [1.5, 2.5], [0, 5], [2.5, 6], [-1.5, 6.5]].map(([x, z], i) => ({at:see(x, z).map((v, k) => v + (i % 2 ? .004 : -.004) * (k ? 1 : -1)), ratio:9 / 16, p:[x, z]}));
  const sum = lineUp(set, stood, [0, 0], flat);
  assert(sum.before > .6 && sum.after < .15, `${sum.before} to ${sum.after}`);
  // a spot that wasn't used to work it out
  const fresh = [{at:see(1, 4), ratio:9 / 16, p:[1, 4]}];
  assert(outBy({...set, ...sum.set}, fresh, [0, 0], flat)[0] < .15);
  const two = lineUp(set, stood.slice(0, 2), [0, 0], flat);
  assert.deepEqual(Object.keys(two.set), ["aim", "tilt"], "two spots don't say how wide it sees");
  assert.equal(lineUp({...real}, stood, [0, 0], flat).set, null, "one that is right already is left alone");
  const low = lineUp({...set, lenses:"above", aim2:10, tilt2:44, wide2:100}, stood.map((row) => ({...row, at:[row.at[0], .5 + row.at[1] / 2], ratio:18 / 16})), [0, 0], flat, ["aim2", "tilt2", "wide2"]);
  assert(!low.set || !("aim" in low.set), "the other lens keeps its own");
});

test("camera calibration rejects repeat taps on the same spot or image and non-garden taps", async () => {
  const {calibrationMark} = await load("people");
  const camera={aim:180,tilt:44,wide:100,h:3,far:8};
  const outdoors=(x,z)=>x>=-3&&x<=3&&z>=1&&z<=8;
  const row={feet:[.3,.4],ratio:9/16,seenAt:10};
  assert.equal(calibrationMark(camera,[],row,[0,0],outdoors).reason,"outside");
  assert.equal(calibrationMark(camera,[],{...row,feet:[.3,1]},[0,2],outdoors).reason,"edge");
  const first=calibrationMark(camera,[],row,[0,2],outdoors).row;
  assert.deepEqual(first.p,[0,2]);
  assert.equal(calibrationMark(camera,[first],row,[2,5],outdoors).reason,"repeat");
  assert.equal(calibrationMark(camera,[first],{...row,feet:[.6,.7],seenAt:20},[0.1,2.1],outdoors).reason,"repeat");
  assert.equal(calibrationMark(camera,[first],{...row,feet:[.301,.4],seenAt:20},[2,5],outdoors).reason,"repeat");
  assert(calibrationMark(camera,[first],{...row,feet:[.6,.7],seenAt:20},[2,5],outdoors).row);
});

test("five distinct marks reserve one check point and never offer an angle that worsens that point", async () => {
  const {seenAt} = await load("plan"), {calibrationFit,outBy} = await load("people");
  const real={aim:187,tilt:52,wide:96,h:3,far:8}, camera={aim:180,tilt:44,wide:100,h:3,far:8};
  const seen=seenAt(real,9/16);
  const rows=[[-2,3],[1.5,2.5],[0,5],[2.5,6],[-1.5,6.5]].map(p=>({at:seen(...p),ratio:9/16,p}));
  const fit=calibrationFit(camera,rows,[0,0],flat);
  assert(fit.set && fit.after<fit.before && fit.checkAfter<fit.checkBefore);
  assert.equal(fit.checkAfter,outBy({...camera,...fit.set},rows.slice(-1),[0,0],flat)[0]);
  const prior=calibrationFit(camera,rows.slice(0,-1),[0,0],flat);
  assert.deepEqual(fit.set,prior.set,"withheld mark must never change fitted angles");
  assert.equal(prior.checkAfter,undefined);
  const original=seenAt(camera,9/16);
  const conflict=[...rows.slice(0,-1),{...rows.at(-1),at:original(...rows.at(-1).p)}];
  const blocked=calibrationFit(camera,conflict,[0,0],flat);
  assert(blocked.blocked && blocked.set===null && blocked.checkAfter>blocked.checkBefore+.15);
  assert.deepEqual(camera,{aim:180,tilt:44,wide:100,h:3,far:8},"no calibration changes without accepting");
});
