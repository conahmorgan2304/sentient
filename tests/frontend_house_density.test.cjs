// The exact production policy, advanced by a controlled frame clock rather than waiting for
// hundreds of real WebGL draw calls on a shared runner. The browser house tests check canvas resizing.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const policy = () => import(pathToFileURL(resolve(__dirname, "../custom_components/sentient/frontend/sentient-dashboard-house-density.js")));
async function setup(dpr = 1) {
  const {createHouseDensity} = await policy();
  const real = createHouseDensity(() => dpr), probe = real.probe();
  let now = 0;
  const frames = (n, ms) => {
    const changes = [];
    for (let i = 0; i < n; i++) {
      now += ms;
      if (probe.observe(now)) changes.push(real.density());
    }
    return changes;
  };
  return {real, probe, frames};
}

test("a slow spell that passes gives the sharp picture back", async () => {
  const {real, frames} = await setup();
  assert.equal(real.density(), 1);
  assert.deepEqual(frames(50, 160), [.85]);
  assert.deepEqual(frames(50, 30), []);
  assert.equal(real.density(), .85);
  // Demand ten seconds of valid smooth observations, excluding ten settling samples per batch.
  assert.deepEqual(frames(14 * 50, 17), []);
  assert.equal(real.density(), .85);
  assert.deepEqual(frames(50, 17), [1]);
  assert.deepEqual(frames(100, 17), []);
  assert.equal(real.density(), 1);
});

test("a sharper picture that proves too slow is stepped back and retried only after more calm", async () => {
  const {real, frames} = await setup();
  frames(50, 160);
  frames(50, 30);
  assert.deepEqual(frames(15 * 50, 17), [1]);
  assert.deepEqual(frames(50, 30), [.85]);
  assert.deepEqual(frames(15 * 50, 17), []);
  assert.equal(real.density(), .85);
  assert.deepEqual(frames(30 * 50, 17), [1]);
});

test("when lower density brings no benefit, restore it and ignore suspended frame intervals", async () => {
  const {real, frames} = await setup();
  assert.deepEqual(frames(50, 40), [.85]);
  assert.deepEqual(frames(50, 40), [1]);
  assert.deepEqual(frames(5, 10_000), []);
  assert.equal(real.density(), 1);
});

test("density never exceeds the screen or the renderer limit", async () => {
  assert.equal((await setup(.75)).real.density(), .75);
  assert.equal((await setup(3)).real.density(), 1.5);
});
