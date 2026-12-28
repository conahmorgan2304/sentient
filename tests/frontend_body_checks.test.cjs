const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, tap } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("body checks show what each clip held, take an answer, and end with a choice", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  assert.ok(fixture.answers.find((a) => a.request.type === "sentient/mind/details").result.body_checks, "run test_panel_fixture.py first");
  const browser = await chromium.launch();
  try {
    for (const admin of [true, false]) {
      const { page, errors } = await openPage(browser, fixture, admin);
      await page.evaluate(() => {
        const original = window.__hass.callWS;
        window.__asked = [];
        window.confirm = () => true;
        window.__hass.callWS = (msg) => {
          if (!msg.type.startsWith("sentient/security/body_checks/")) return original(msg);
          window.__asked.push(msg);
          return Promise.resolve({});
        };
        window.__panel._show("security", true);
      });
      const card = page.locator("#bodychecks");
      if (!admin) {
        await page.waitForTimeout(300);
        assert.equal(await card.isVisible(), false);
        await page.close();
        continue;
      }
      await card.waitFor({ state: "visible" });
      const text = await card.textContent();
      assert.match(text, /BODY CHECK TRIAL/);
      assert.match(text, /FINISHED/);
      assert.match(text, /Body found: by day 1 of 1 clips, by night 0 of 1/);
      assert.match(text, /body found in 8 of 10 pictures · Standing about 3 s · Crouching or sitting about 4 s · Arm raised about 2 s · On the move/);
      assert.match(text, /no clear body in 7 pictures/);
      assert.match(text, /couldn't check this clip/);
      assert.match(text, /You marked 1 right and 0 wrong/);
      // a clip that couldn't be checked has nothing to mark
      assert.equal(await card.locator('[data-act=bodyreview]:not([data-value=clear])').count(), 2);
      if (process.env.SHOT) {
        await card.locator("details").evaluate((d) => { d.open = true; });
        await card.screenshot({ path: process.env.SHOT });
      }
      assert.ok(await page.evaluate(() => {
        const button = window.__panel.shadowRoot.querySelector('#bodychecks [data-act=bodyreview][data-id="visit-0"][data-value=wrong]');
        button?.click();
        return !!button;
      }));
      await page.waitForFunction(() => /You marked 1 right and 1 wrong/.test(window.__panel.shadowRoot.getElementById("bodychecks").textContent));
      assert.ok(await tap(page, "bodytrial"));
      await page.waitForFunction(() => /DAY 1 OF 7/.test(window.__panel.shadowRoot.getElementById("bodychecks").textContent));
      assert.deepEqual(await page.evaluate(() => window.__asked), [
        { type: "sentient/security/body_checks/review", event_ids: ["visit-0"], value: "wrong" },
        { type: "sentient/security/body_checks/trial", again: true },
      ]);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
});
