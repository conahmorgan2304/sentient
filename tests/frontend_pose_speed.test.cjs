const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("the pose speed test shows its figures, runs, stops, and uses its suggestion only when told", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const original = window.__hass.callWS;
      window.__asked = [];
      window.__hass.callWS = (msg) => {
        if (msg.type === "sentient/pose_speed/test") {
          window.__asked.push(msg);
          return Promise.resolve(msg.start ? { available: true, running: true, trying: 2, rows: [], ended: null, chosen: 1, suggested: null }
            : { available: true, running: false, trying: null, rows: [], ended: "stopped", chosen: 1, suggested: null });
        }
        if (msg.type === "sentient/settings/save") { window.__asked.push(msg); return Promise.resolve({ data: { ...window.__panel._settings.data, ...msg.data } }); }
        return original(msg);
      };
      window.__panel._show("settings", true);
    });
    await page.waitForFunction(() => window.__panel._settings?.groups?.length);
    await page.evaluate(() => { window.__panel._group = "camsec"; window.__panel._drawBody(); });
    const card = page.locator("#posespeed");
    await card.waitFor({ state: "visible" });
    const text = await card.textContent();
    assert.match(text, /POSE SPEED TEST/);
    assert.match(text, /2 a second\s*32 pictures in 12.1 s · slowest camera 4.9 FPS · highest load 31%/);
    assert.match(text, /Too slow/);
    assert.match(text, /Suggested: 2 a second · Now: 1 a second/);
    if (process.env.SHOT2) await card.screenshot({ path: process.env.SHOT2 });
    const press = (value) => page.evaluate((v) => window.__panel.shadowRoot.querySelector(`#posespeed [data-value=${v}]`).click(), value);
    // something else changed on the page and not saved yet has to survive the suggestion being used
    await page.evaluate(() => { window.__panel._draft = { ...window.__panel._draft, pose_max_host_load: 60 }; });
    await press("use");
    await page.waitForFunction(() => /Now: 2 a second/.test(window.__panel.shadowRoot.getElementById("posespeed").textContent));
    assert.equal(await page.evaluate(() => window.__panel._draft.pose_max_host_load), 60);
    assert.equal(await page.evaluate(() => window.__panel._draft.pose_sample_fps), 2);
    await press("start");
    await page.waitForFunction(() => /Testing 2 a second/.test(window.__panel.shadowRoot.getElementById("posespeed").textContent));
    await press("stop");
    await page.waitForFunction(() => /The test was stopped/.test(window.__panel.shadowRoot.getElementById("posespeed").textContent));
    assert.deepEqual(await page.evaluate(() => window.__asked), [
      { type: "sentient/settings/save", group: "camsec", data: { pose_sample_fps: 2 } },
      { type: "sentient/pose_speed/test", start: true },
      { type: "sentient/pose_speed/test", start: false },
    ]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
