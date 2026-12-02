// A Fahrenheit house: the thermal page draws its dial on 50–86° and judges rooms hot or cold by Celsius limits.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");

const file = pathToFileURL(resolve(__dirname, "../custom_components/sentient/frontend/sentient-dashboard-pages.js")).href;

const states = {
  "climate.hall": {entity_id: "climate.hall", state: "heat", attributes: {current_temperature: 68, temperature: 70, hvac_action: "idle", hvac_modes: ["off", "heat"]}},
  "sensor.warm": {entity_id: "sensor.warm", state: "77", attributes: {unit_of_measurement: "°F", friendly_name: "Warm room temperature"}},
  "sensor.mild": {entity_id: "sensor.mild", state: "68", attributes: {unit_of_measurement: "°F", friendly_name: "Mild room temperature"}},
  "sensor.cold": {entity_id: "sensor.cold", state: "55", attributes: {unit_of_measurement: "°F", friendly_name: "Cold room temperature"}},
};
const ctx = (fahrenheit) => ({
  p: {climate: ["climate.hall"], roomSensors: ["sensor.warm", "sensor.mild", "sensor.cold"], weather: [], humidity: []},
  now: Date.now(), locale: "en", fahrenheit,
  state: (id) => states[id], name: (id) => states[id].attributes.friendly_name || id, area: () => "", sensor: () => null,
});

test("a Fahrenheit house gets a Fahrenheit dial, steps and room colours", async () => {
  const {PAGES} = await import(file);
  const html = PAGES.climate(ctx(true));
  const text = html.map((pane) => pane.html).join("");  // the panes the page is made of
  assert.match(text, /class="room hot"[^]*?<span>Warm<\/span>/);   // 77 °F is 25 °C
  assert.match(text, /class="room cold"[^]*?<span>Cold<\/span>/);  // 55 °F is 12.8 °C
  assert.match(text, /class="room "[^]*?<span>Mild<\/span>/);
  assert.match(text, /data-value="71\.0"/);                // one degree up from 70 °F, not half a degree
});

test("the same page in Celsius keeps its half-degree steps", async () => {
  const {PAGES} = await import(file);
  const celsius = {...states["climate.hall"], attributes: {...states["climate.hall"].attributes, current_temperature: 20, temperature: 21}};
  const c = ctx(false);
  c.state = (id) => id === "climate.hall" ? celsius : states[id];
  const text = PAGES.climate(c).map((pane) => pane.html).join("");
  assert.match(text, /data-value="21\.5"/);
});
