const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, tap } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("current Frigate labels require an explicit admin tap and clear on leaving Security", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const file = path.join(__dirname, "../build/panel/defaults.json");
  assert.ok(fs.existsSync(file), "run test_panel_fixture.py first");
  const fixture = JSON.parse(fs.readFileSync(file, "utf8"));
  const health = fixture.answers.find(a => a.request.type === "sentient/security/frigate_health");
  assert.ok(health);
  health.result = { enabled: false, live_labels_enabled: true };
  fixture.answers.push({ request: { type: "sentient/security/frigate_labels" }, result: {
    enabled: true,
    cameras: [{ name: "Gate", tracks: [{ kind: "car", label: "<test>", plate: "NOT A REAL PLATE", frame: Date.now() / 1000 }] }],
  } });
  for (const admin of [true, false]) {
    const browser = await chromium.launch();
    try {
      const { page, errors } = await openPage(browser, fixture, admin);
      await page.evaluate(() => {
        let original = window.__hass.callWS;
        window.__labelRequests = 0;
        window.__hass.callWS = msg => {
          if (msg.type === "sentient/security/frigate_labels") window.__labelRequests++;
          return original(msg);
        };
        window.__panel._show("security", true);
      });
      await page.waitForFunction(() => (window.__panel._frigateHealthAt || 0) > 0);
      assert.equal(await page.evaluate(() => window.__labelRequests), 0);
      if (admin) {
        assert.ok(await tap(page, "frigatelabels"));
        assert.equal(await page.evaluate(() => window.__labelRequests), 1);
        const view = page.locator("#frigatelabels [role=status]");
        assert.match(await view.textContent(), /<test> · NOT A REAL PLATE/);
        assert.equal(await view.locator("test").count(), 0, "track labels must be escaped");
        await page.evaluate(() => window.__panel._show("overview", true));
        assert.equal(await page.locator("#frigatelabels").textContent(), "");
      } else {
        assert.equal(await page.locator('[data-act="frigatelabels"]').count(), 0);
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  }
});
