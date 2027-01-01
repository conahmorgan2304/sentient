// The Security overview leaves out the contact sensors chosen in Settings; nothing else.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const src = fs.readFileSync('custom_components/sentient/frontend/sentient-panel.js', 'utf8');
const body = src.match(/\n    _securityNow\(\) \{[\s\S]*?\n    \}\n/)[0];
const securityNow = new Function(`return ({${body}})._securityNow`)();

const state = (entity_id, value, device_class) => [entity_id, { entity_id, state: value, attributes: { device_class, friendly_name: entity_id } }];
const states = Object.fromEntries([
  state('binary_sensor.pantry', 'on', 'door'), state('binary_sensor.wardrobe', 'unavailable', 'opening'),
  state('binary_sensor.back_door', 'on', 'door'), state('lock.front', 'unlocked'),
]);
const run = (ignored) => securityNow.call({ _hass: { states }, _attr: (key, name, dflt) => (key === 'mind' && name === 'perimeter_ignore' && ignored) || dflt });

test('every contact counts when nothing is left out', () => {
  const v = run(undefined);
  assert.equal(v.openings, 3);
  assert.equal(v.open.length, 2);
  assert.deepEqual(v.unknown, ['binary_sensor.wardrobe']);
});

test('chosen contacts leave the open, unknown and total counts', () => {
  const v = run(['binary_sensor.pantry', 'binary_sensor.wardrobe', 'lock.front']);
  assert.equal(v.openings, 1);
  assert.deepEqual(v.open.map((o) => o.name), ['binary_sensor.back_door']);
  assert.deepEqual(v.unknown, []);
  assert.equal(v.unlocked.length, 1);
});
