// The cards' own words in other languages: every label a card writes itself — text between tags and title /
// aria-label / placeholder values in its source — must be in the page's or the house's translations
// (custom_components/sentient/frontend/i18n/en.json, i18n/house/en.json). Text that comes from the house (names,
// states, timeline) is built from ${…} and isn't checked. A new English label without a translation fails here:
// add it to i18n/en.json and every language.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.join(__dirname, "..");
const FRONT = path.join(ROOT, "custom_components/sentient/frontend");
const CARDS = ["sentient-dashboard-card.js", "sentient-dashboard-groups.js",
 "sentient-dashboard-tiles.js", "sentient-dashboard-panes.js", "sentient-dashboard-pages.js", "sentient-dashboard-popups.js", "sentient-dashboard-editors.js",
  "sentient-dashboard-house.js", "sentient-dashboard-house-story.js", "sentient-dashboard-house-blinds.js", "sentient-dashboard-house-machines.js", "sentient-dashboard-house-editor.js", "sentient-dashboard-house-people.js", "sentient-hub-card.js",
  "sentient-screen-card.js", "sentient-shows-card.js"];
// written by a card but not words to translate: product names
const NOT_WORDS = new Set(["Sentient", "Sentient Dashboard", "Assist"]);

function labels(src) {
  src = src.replace(/<style>[\s\S]*?<\/style>/g, "").replace(/\/\/[^\n]*/g, "");
  const out = new Set();
  const add = (t) => {
    t = t.replace(/\s+/g, " ").trim();
    // code that happens to sit between > and < (comparisons, quoted strings, calls) isn't a label
    if (!/[A-Za-z]{2}/.test(t) || /[${}=;"()|\\/]|=>|&\w+;|\bthis\b|\.replace\b|&&/.test(t) || NOT_WORDS.has(t)) return;
    out.add(t);
  };
  for (const m of src.matchAll(/>([^<>`]+)</g)) add(m[1]);
  for (const m of src.matchAll(/\b(?:title|aria-label|placeholder)="([^"$]+)"/g)) add(m[1]);
  for (const m of src.matchAll(/textContent\s*=\s*"([^"]+)"/g)) add(m[1]);
  return [...out];
}

test("every label a card writes itself has a translation", async () => {
  const m = await import(path.join(FRONT, "sentient-i18n.js"));
  const read = (f) => JSON.parse(fs.readFileSync(path.join(FRONT, "i18n", f), "utf8"));
  const page = read("en.json"), house = read("house/en.json");
  const d = m.compile(Object.fromEntries(page.map((k) => [k, "⁣" + k])), Object.fromEntries(house.map((k) => [k, "⁣" + k])));
  const missing = [];
  for (const card of CARDS) {
    for (const t of labels(fs.readFileSync(path.join(FRONT, card), "utf8"))) {
      if (m.translate(t, d) === t) missing.push(`${card}: ${t}`);
    }
  }
  assert.deepEqual(missing, [], "labels with no translation");
});

test("dashboard uses Home Assistant's translated alarm, thermostat and weather states", async () => {
  const [{chips, strip}, {thermal, weather}, i18n] = await Promise.all([
    import(path.join(FRONT, "sentient-dashboard-panes.js")),
    import(path.join(FRONT, "sentient-dashboard-pages.js")),
    import(path.join(FRONT, "sentient-i18n.js")),
  ]);
  const states = {
    "alarm_control_panel.home": {state:"disarmed"},
    "climate.home": {state:"heat", attributes:{temperature:20, current_temperature:19, hvac_modes:["heat", "auto"]}},
    "weather.home": {state:"partlycloudy", attributes:{temperature:17}},
    "sensor.room": {state:"19"},
    "sensor.humidity": {state:"62"},
  };
  for (const [entity_id, state] of Object.entries(states)) state.entity_id = entity_id;
  const ctx = {
    p:{alarm:["alarm_control_panel.home"], contacts:[], climate:["climate.home"], weather:["weather.home"],
       collections:[], roomSensors:["sensor.room"], humidity:["sensor.humidity"]},
    state:(id) => states[id], sensor:() => undefined, name:(id) => id, area:() => "room", locale:"it",
    displayState:(state, value) => ({disarmed:"Disinserito", heat:"Riscaldamento", auto:"Automatico",
       partlycloudy:"Parzialmente nuvoloso & asciutto"})[value ?? state?.state],
  };
  const italian = JSON.parse(fs.readFileSync(path.join(FRONT,"i18n/it.json"), "utf8"));
  assert.match(strip(ctx), /Disinserito<\/b><span>Security/);
  assert.equal(i18n.translate("Security", i18n.compile(italian)), "Sicurezza");
  assert.doesNotMatch(strip(ctx), />Alarm</);
  assert.match(chips(ctx), /Disinserito/);
  const heat = thermal(ctx).map((section) => section.html).join("");
  assert.match(heat, /data-mode="heat"[^>]*>Riscaldamento/);
  assert.match(heat, /data-mode="auto"[^>]*>Automatico/);
  assert.match(heat, /62% <span>Humidity<\/span>/);
  assert.equal(i18n.translate("Humidity", i18n.compile(italian)), "Umidità");
  assert.match(weather(ctx)[0].html, /Parzialmente nuvoloso &amp; asciutto/);
  const fallback = {...ctx, displayState:undefined};
  assert.match(chips(fallback), /Alarm off/);
  assert.match(weather(fallback)[0].html, /partlycloudy/);
});

test("Core and Mind give the reported Italian dashboard labels translatable keys", async () => {
  const [{chips, vitals}, {mind}, i18n] = await Promise.all([
    import(path.join(FRONT, "sentient-dashboard-panes.js")),
    import(path.join(FRONT, "sentient-dashboard-pages.js")),
    import(path.join(FRONT, "sentient-i18n.js")),
  ]);
  const it = i18n.compile(JSON.parse(fs.readFileSync(path.join(FRONT, "i18n/it.json"), "utf8")));
  const house = {state:"awake"};
  const lesson = "Keep the lamp's nickname exactly as entered.";
  const sensors = {house, mind:{attributes:{
    self:{status:[{name:"House health", status:"limited"}]}, thoughts:["Un pensiero"], lessons:[lesson],
  }}};
  const ctx = {p:{alarm:[], system:{}}, sensor:key => sensors[key]};
  const labels = html => [...html.matchAll(/>([\w ]+)</g)].map(m => i18n.translate(m[1], it));
  assert.ok(labels(chips(ctx)).includes("SVEGLIA"));
  house.state = "asleep";
  assert.ok(labels(chips(ctx)).includes("ADDORMENTATA"));
  assert.ok(labels(vitals(ctx).html).includes("Affidabile"));
  const sections = mind(ctx);
  assert.ok(labels(sections.find(s => s.key === "self").html).includes("LIMITATO"));
  assert.ok(labels(sections.find(s => s.key === "graph").html).includes("Pensieri"));
  assert.ok(sections.find(s => s.key === "thinking").html.includes("Keep the lamp&#39;s nickname exactly as entered."));
});

test("Core AI chips translate normal, failing and pending counts in Italian", async () => {
  const [{chips}, i18n] = await Promise.all([
    import(path.join(FRONT, "sentient-dashboard-panes.js")),
    import(path.join(FRONT, "sentient-i18n.js")),
  ]);
  const italian = JSON.parse(fs.readFileSync(path.join(FRONT, "i18n/it.json"), "utf8"));
  const dict = i18n.compile(italian);
  for (const [failing, count, english, translated] of [
    [false, 0, "AI nominal", "IA operativa"],
    [true, 2, "AI failing", "IA in errore"],
    [false, 1, "1 to check", "1 da controllare"],
    [false, 12, "12 to check", "12 da controllare"],
  ]) {
    const sensors = {
      mind: {attributes:{ai:{failing}}},
      health: {attributes:{issues:Array(count).fill({})}},
    };
    const html = chips({p:{alarm:[]}, sensor:key => sensors[key]});
    const label = html.match(/icon="mdi:brain"><\/ha-icon>([^<]+)<\/span>/)?.[1];
    assert.equal(label, english);
    assert.equal(i18n.translate(label, dict), translated);
    assert.equal(i18n.translate(label.toUpperCase(), dict), translated.toUpperCase());
  }
});
