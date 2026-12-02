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
 "sentient-dashboard-tiles.js", "sentient-dashboard-panes.js", "sentient-dashboard-pages.js", "sentient-dashboard-editors.js", "sentient-hub-card.js",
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
