// Synthetic, local CPU benchmark for the 3D house's lighting bake.
// Run: node scripts/benchmark_house_lighting.mjs [baseline checkout] [candidate checkout]
// The two-checkout comparison requires identical geometry and lighting buffers.
// It does not measure WebGL, real mobile hardware, or frame rate.
import assert from "node:assert/strict";
import {join, resolve} from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {performance} from "node:perf_hooks";

const current = fileURLToPath(new URL("../", import.meta.url));
const roots = process.argv.slice(2).map(root => resolve(root));
if (!roots.length) roots.push(current);
if (roots.length > 2) throw Error("Supply at most two checkouts.");

async function benchmark(root) {
  const load = name => import(pathToFileURL(join(root, "custom_components/sentient/frontend", "sentient-dashboard-house-" + name + ".js")));
  const {inventory, houseOf, squeeze} = await load("plan");
  const {buildFloor} = await load("model");
  const now = new Date().toISOString();
  const home = {states:{}, entities:{}, areas:{}, floors:{}, devices:{}, language:"en"};
  const titles = ["Kitchen", "Living room", "Bedroom", "Bathroom"];
  for (let f = 0; f < 3; f++) {
    const floor_id = "floor" + f;
    home.floors[floor_id] = {floor_id, name:"Level " + (f + 1), level:f};
    for (const [i, title] of titles.entries()) {
      const area_id = "area_" + f + "_" + i;
      home.areas[area_id] = {area_id, name:title + " " + (f + 1), floor_id};
      for (const [id, state, attributes] of [
        ["light." + area_id, "on", {friendly_name:title + " ceiling", supported_color_modes:["brightness"], brightness:180}],
        ["light." + area_id + "_lamp", "on", {friendly_name:title + " lamp", supported_color_modes:["brightness"], brightness:110}],
        ["switch." + area_id, "on", {friendly_name:title + " plug"}],
        ["binary_sensor." + area_id, "off", {friendly_name:title + " window", device_class:"window"}],
      ]) {
        home.states[id] = {entity_id:id, state, attributes, last_changed:now, last_updated:now};
        home.entities[id] = {entity_id:id, area_id};
      }
    }
  }

  const raw = houseOf(home, inventory(home, {}), null);
  raw.lamps = raw.rooms.flatMap((r, i) => [
    {id:"light.a" + i, room:r.id, p:[.5, .5], y:2.2},
    {id:"light.b" + i, room:r.id, p:[.25, .75], y:1.15},
  ]);
  raw.items = raw.rooms.flatMap((r, i) => {
    const [a, b, c, d] = r.r, w = c - a, h = d - b;
    return [
      ["sofa", .05, .08, .43, .3, 1],
      ["table", .50, .42, .84, .65, 0],
      ["wardrobe", .60, .05, .9, .25, 0],
      ["chair", .12, .53, .3, .76, 1],
      ["desk", .45, .75, .85, .94, 0],
    ].map(([kind, x, z, X, Z, turn], j) => ({
      id:"p" + i + "_" + j, kind, f:r.f, r:[a + x*w, b + z*h, a + X*w, b + Z*h], turn,
    }));
  });
  const model = squeeze(raw);
  assert.equal(model.rooms.length, 12);
  assert.equal(model.lamps.length, 24);
  assert.equal(model.items.length, 60);

  const results = [];
  for (let iteration = 0; iteration < 3; iteration++) {
    const floors = model.floors.map((_, i) => buildFloor(model, i, {}));
    const start = performance.now(), cpu = process.cpuUsage();
    for (const floor of floors) for (let i = 0; i < floor.count; i++) floor.bake(i);
    const ms = +(performance.now() - start).toFixed(1), used = process.cpuUsage(cpu);
    const checksum = floors.map(({mesh}) => {
      let hash = 2166136261;
      for (const key of ["position", "ao", "l0", "l1", "l2"]) {
        const array = mesh.geometry.attributes[key].array;
        for (const word of new Uint32Array(array.buffer)) hash = Math.imul(hash ^ word, 16777619);
      }
      return (hash >>> 0).toString(16);
    });
    const result = {iteration, ms, cpuMs:+((used.user + used.system)/1000).toFixed(1),
      vertices:floors.reduce((n, f) => n + f.count, 0), checksum};
    results.push(result);
    console.log(JSON.stringify({root, ...result}));
  }
  return results;
}
const baseline = await benchmark(roots[0]);
if (roots.length === 2) {
  const candidate = await benchmark(roots[1]);
  const geometryAndLight = rows => rows.map(({vertices, checksum}) => ({vertices, checksum}));
  assert.deepEqual(geometryAndLight(candidate), geometryAndLight(baseline));
  console.log("Geometry and lighting buffers match in all three runs.");
}
