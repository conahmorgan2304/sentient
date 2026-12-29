"use strict";
// Shares the browser tests out between several GitHub machines (.github/workflows/validate.yml). One file, the 3D
// house, is most of the wait, so node's own --test-shard, which deals out whole files, can't help: this deals out tests.
//
//   NODE_OPTIONS="--require ./tests/shard.cjs" TEST_SHARD=1/6 node --test --test-concurrency=1 tests/*.test.cjs
//
// Each file's tests are dealt in the order they're written: 1st to one machine, 2nd to the next, and so on. So a new
// test always lands on exactly one machine with nothing to keep up to date, and the same test at two screen sizes goes
// to two machines. Without TEST_SHARD, every test runs.
const Module = require("node:module");
const {basename} = require("node:path");

/** Which machine (1 to total) runs a file's test number `index` (from 0). Files start at different machines. */
function machineFor(file, index, total) {
  const start = [...basename(file)].reduce((sum, letter) => sum + letter.charCodeAt(0), 0);
  return (start + index) % total + 1;
}

/** "2/6" as {machine:2, total:6}. Anything else is a mistake that must stop the run, never quietly drop tests. */
function parse(text) {
  const [, machine, total] = (/^(\d+)\/(\d+)$/.exec(text) || []).map(Number);
  if (!(machine >= 1 && machine <= total)) throw new Error(`TEST_SHARD must be like 1/6, not "${text}"`);
  return {machine, total};
}

/** node:test's `test`, leaving out the tests that belong to another machine. */
function dealt(test, file, {machine, total}) {
  let index = 0;
  const mine = new Proxy(test, {
    apply: (target, self, args) => machineFor(file, index++, total) === machine ? Reflect.apply(target, self, args) : Promise.resolve(),
    get: (target, key) => key === "test" || key === "default" ? mine : Reflect.get(target, key),
  });
  return mine;
}

if (process.env.TEST_SHARD) {
  const shard = parse(process.env.TEST_SHARD), load = Module._load, files = new Map();
  Module._load = function (request, parent, ...rest) {
    const loaded = load.call(this, request, parent, ...rest), file = parent?.filename || "";
    if (request !== "node:test" || !file.endsWith(".test.cjs")) return loaded;
    if (!files.has(file)) files.set(file, dealt(loaded, file, shard));
    return files.get(file);
  };
}

module.exports = {machineFor, parse};
