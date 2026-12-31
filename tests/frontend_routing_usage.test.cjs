const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage } = require("./panel_harness.cjs");
let chromium;
try { ({chromium} = require("playwright")); } catch (_) { chromium = null; }

test("AI meter distinguishes real route replacements from extra trials without claiming billing", {skip: !chromium && !process.env.CI}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname,"../build/panel/all_on.json"),"utf8"));
  const mind = fixture.states["sensor.nova_mind"].attributes.ai;
  mind.routing = {enabled:true};
  mind.routing_usage = {today:{replaced:2},last_7_days:{replaced:8,zero_estimate_replacements:5,trial_calls:12,ordinary_trial_family:9,ordinary_media:26,ordinary_other:3,ordinary_without_trial_profile:4}};
  const browser = await chromium.launch();
  try {
    const {page, errors} = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("mind",true));
    await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll(".meter")].some(el => el.textContent.includes("Usual AI requests replaced: 2 today, 8 in 7 days (5 zero-estimate); 12 extra trial calls in 7 days. Billing unknown.")));
    await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll(".meter")].some(el => el.textContent.includes("Ordinary AI responses in 7 days: 9 trial-family text, 26 media, 3 other; 4 trial-family responses without an active trial profile.")));
    assert.deepEqual(errors,[]);
    assert.ok(!(await page.evaluate(() => window.__unanswered)).includes("sentient/ai/routing/calibrate"));
  } finally { await browser.close(); }
});
