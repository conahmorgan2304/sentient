"use strict";
// Every test must run on exactly one machine: a sharing-out that dropped one would pass a release nobody had checked.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const {join} = require("node:path");
const {spawnSync} = require("node:child_process");
const {machineFor, parse} = require("./shard.cjs");

const shard = join(__dirname, "shard.cjs");

function run(files, TEST_SHARD) {
  const env = {...process.env, NODE_OPTIONS:`--require ${JSON.stringify(shard)}`, TEST_SHARD};
  delete env.NODE_TEST_CONTEXT;   // this is itself a test: without this, node reports the inner run to the outer one
  const out = spawnSync(process.execPath, ["--test", "--test-reporter=tap", ...files], {env, encoding:"utf8"});
  return {status:out.status, names:[...out.stdout.matchAll(/^ *(?:not )?ok \d+ - (.*)$/gm)].map((row) => row[1])};
}

test("each test runs on exactly one machine, however it is imported, and a failure still fails", () => {
  const dir = fs.mkdtempSync(join(os.tmpdir(), "shard-"));
  try {
    const one = join(dir, "one.test.cjs"), two = join(dir, "two.test.cjs");
    fs.writeFileSync(one, `const {test} = require("node:test"); for (let i = 0; i < 7; i++) test("one " + i, () => {});`);
    fs.writeFileSync(two, `const test = require("node:test"); for (let i = 0; i < 4; i++) test("two " + i, {timeout:5000}, async () => {});
      test("two breaks", () => { throw new Error("broken"); }); test.test("two last", () => {});`);
    const all = run([one, two], "").names.sort();
    assert.equal(all.length, 13, "7 and 6, with nothing shared out");
    for (const total of [1, 3, 6, 9]) {
      const runs = Array.from({length:total}, (_, i) => run([one, two], `${i + 1}/${total}`));
      assert.deepEqual(runs.flatMap((row) => row.names).filter((name) => /^(one|two) /.test(name)).sort(), all, `${total} machines`);
      assert.equal(runs.filter((row) => row.status !== 0).length, 1, "only the machine with the broken test fails");
    }
  } finally {
    fs.rmSync(dir, {recursive:true, force:true});
  }
});

test("a machine number that makes no sense stops the run", () => {
  assert.deepEqual(parse("2/6"), {machine:2, total:6});
  for (const wrong of ["0/6", "7/6", "6", "a/b", "1/0", ""]) assert.throws(() => parse(wrong), /TEST_SHARD/);
});


test("only the measured six-shard dashboard test moves, retaining its index and failures", () => {
  const filename = "frontend_dashboard.test.cjs";
  const title = "dashboard follows Sentient settings in different homes and keeps native feeds mounted";
  assert.equal(machineFor(filename, 0, 6), 2, "the default modulo assignment was shard 2");
  assert.equal(machineFor(filename, 0, 6, title), 1);
  assert.equal(machineFor(filename, 0, 6, "renamed test"), 2);
  assert.equal(machineFor("other_dashboard.test.cjs", 0, 6, title),
    machineFor("other_dashboard.test.cjs", 0, 6), "another file with the same title does not move");
  for (const total of [1, 3, 9]) assert.equal(machineFor(filename, 0, total, title), machineFor(filename, 0, total));
  const dir = fs.mkdtempSync(join(os.tmpdir(), "shard-balance-"));
  try {
    const file = join(dir, filename);
    fs.writeFileSync(file, `const test = require("node:test");
      test(${JSON.stringify(title)}, () => { throw new Error("intentional failure"); });
      test("neighbour", () => {});
      test("next neighbour", () => {});`);
    const watched = [title, "neighbour", "next neighbour"].sort();
    // The existing generic subprocess test above covers unsharded mode and
    // all other runner counts; exercise the exact override on all six here.
    const total = 6;
    const runs = Array.from({length: total}, (_, i) => run([file], `${i + 1}/${total}`));
    assert.deepEqual(runs.flatMap(r => r.names).filter(name => watched.includes(name)).sort(), watched);
    const assigned = machineFor(filename, 0, total, title) - 1;
    assert.notEqual(runs[assigned].status, 0, "the moved failing test must still fail its runner");
    assert.equal(runs.filter(r => r.status !== 0).length, 1);
    assert.ok(runs[machineFor(filename, 1, total) - 1].names.includes("neighbour"));
    assert.ok(runs[machineFor(filename, 2, total) - 1].names.includes("next neighbour"));
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
});
