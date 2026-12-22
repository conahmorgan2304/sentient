const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

const LEARNED = {
  on: true, learned_at: "2026-12-20T04:20:00+00:00", problem: null, learning: false, symbol: "£", readings_known: 12,
  rooms: [{ room: "Lounge", area_id: "lounge", learned: true, warms_an_hour: 0.9, loses_a_tenth: 0.2, off_by: 0.7, checked: 69 },
    { room: "Study <b>", area_id: "study", learned: false, why: "only 12 usable hours" }],
  devices: [{ name: "Kettle", kwh_a_day: 0.3, watts: 3000, cost_a_day: 0.07, cost_an_hour: 0.75 }, { name: "Router", kwh_a_day: 0.2, watts: null }],
  unusual: [{ sensor: "sensor.f", name: "Freezer", usual: 0.6, latest: 1.4, kind: "energy", unit: "kWh", times: 3 }],
};

test("Mind shows what the house model learned, what it can't forecast yet, and nothing when it's off", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const answer = fixture.answers.find((a) => a.request.type === "sentient/house_model");
  assert.equal(answer?.result?.on, true, "the real integration did not answer sentient/house_model");
  const card = (page) => page.evaluate(() => { const el = window.__panel.shadowRoot.getElementById("mhouse"); return { hidden: el.hidden, text: el.textContent }; });
  const browser = await chromium.launch();
  try {
    answer.result = LEARNED;
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("mind", true));
    await page.waitForFunction(() => !window.__panel.shadowRoot.getElementById("mhouse").hidden);
    const { text } = await card(page);
    for (const words of ["Lounge warms 0.9° an hour", "loses 0.2° an hour when it's 10° colder outside", "forecasts miss by 0.7° over 3 hours",
      "Rooms it can't forecast yet", "Study <b>", "Kettle uses 0.3 kWh a day", "£0.07 a day · £0.75 an hour while it runs", "Router uses 0.2 kWh a day",
      "Freezer isn't its usual", "1.4 kWh on the last full day, usually 0.6 kWh"]) assert.ok(text.includes(words), `${words} missing from: ${text}`);
    if (process.env.SHOT) await (await page.evaluateHandle(() => window.__panel.shadowRoot.getElementById("mhouse"))).screenshot({ path: process.env.SHOT });
    assert.deepEqual(errors.filter((e) => !e.includes("Failed to load resource")), []);
    await page.close();

    answer.result = { on: false };
    const off = await openPage(browser, fixture, true);
    await off.page.evaluate(() => window.__panel._show("mind", true));
    await settle(off.page);
    assert.equal((await card(off.page)).hidden, true);
    await off.page.close();
  } finally {
    await browser.close();
  }
});
