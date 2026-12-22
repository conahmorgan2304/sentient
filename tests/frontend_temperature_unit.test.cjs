// A Fahrenheit house: the thermal page draws its dial on 50–86° and judges rooms hot or cold by Celsius limits.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {act, openPage, tap} = require("./panel_harness.cjs");

let chromium;
try { ({chromium} = require("playwright")); } catch (_) { chromium = null; }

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

test("saving Fahrenheit updates the Settings form and the heating form without a reload", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(resolve(__dirname, "../build/panel/defaults.json"), "utf8"));
  const browser = await chromium.launch();
  try {
    const {page, errors} = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      // The test harness has no Home Assistant frontend. Supply the same form interface the panel uses.
      customElements.define("ha-form", class extends HTMLElement {});
      const hass = window.__hass;
      const original = hass.callWS.bind(hass);
      hass.callWS = async (msg) => {
        // settings read again after the save come back as they were saved, as the integration sends them
        if (msg.type === "sentient/settings" && window.__savedTemperature) return structuredClone(window.__panel._settings);
        if (msg.type !== "sentient/settings/save") return original(msg);
        window.__savedTemperature = msg;
        const settings = window.__panel._settings;
        const currentField = (name) => settings.groups.flatMap((g) => g.schema).find((f) => f.name === name);
        const temperatureField = (name, min, max) => ({
          ...currentField(name),
          selector: {number: {min, max, step: 1, unit_of_measurement: "°F", mode: "box"}},
        });
        return {
          saved: "animals", temperature_unit: "°F", night_temperature_range: "41–82.4°F",
          data: {...settings.data, temperature_unit: "fahrenheit", animal_low: 37.4, heating_night_temp: 59},
          temperature_fields: [temperatureField("animal_low", 14, 68), temperatureField("heating_night_temp", 41, 82.4)],
        };
      };
      window.__panel._show("settings", true);
    });
    const readField = (name) => page.evaluate((key) => {
      for (const form of window.__panel.shadowRoot.querySelectorAll("ha-form")) {
        const field = form.schema.find((candidate) => candidate.name === key);
        if (field) return {unit: field.selector.number.unit_of_measurement, value: form.data[key], help: form.computeHelper(field)};
      }
      return null;
    }, name);
    await act(page, "goto", "animals");
    assert.equal((await readField("animal_low")).unit, "°C");
    await page.evaluate(() => {
      const form = [...window.__panel.shadowRoot.querySelectorAll("ha-form")]
        .find((field) => field.schema.some((item) => item.name === "temperature_unit"));
      form.dispatchEvent(new CustomEvent("value-changed", {detail: {value: {...form.data, temperature_unit: "fahrenheit"}}}));
    });
    assert.ok(await tap(page, "save"));
    assert.equal(await page.evaluate(() => window.__savedTemperature.temperature_unit), "°C");
    const animal = await readField("animal_low");
    assert.equal(animal.unit, "°F");
    assert.equal(animal.value, 37.4);
    await act(page, "goto", "heating_zones");
    const night = await readField("heating_night_temp");
    assert.equal(night.unit, "°F");
    assert.equal(night.value, 59);
    assert.match(night.help, /41–82\.4°F/);
    assert.doesNotMatch(night.help, /°C/);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
