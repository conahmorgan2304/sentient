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

test("background trial counts use the daily allowance and report exact recorded-output checks separately", {skip: !chromium && !process.env.CI}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname,"../build/panel/all_on.json"),"utf8"));
  const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? {executablePath: process.env.SENTIENT_CHROMIUM_PATH, args:["--no-sandbox"]} : {});
  try {
    const {page, errors} = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass, call = hass.callWS.bind(hass);
      window.__routingCalls = [];
      hass.callWS = async msg => {
        if (msg.type !== "sentient/ai/routing/calibrate") return call(msg);
        window.__routingCalls.push(msg);
        return {primary:{samples:0}, alternative:{samples:0},
          background_trial:{enabled:true,attempts_today:0,budget_dispatches_today:3,daily_limit:4,
            jobs:[], readiness:[{job:"the story of the day",samples:0,target:20,checks:0,primary_passed:0,candidate_passed:0,accepted:0,reviewed:0,reason:"more_comparisons"}],
            opportunities:{today:{"the story of the day":{deterministic_dispatched:2,deterministic_results:1,deterministic_matched:1}}}}};
      };
      window.__panel._show("settings",true);
    });
    // The counts button is in the intelligence/provider settings.
    await page.evaluate(() => {
      const el = window.__panel.shadowRoot.getElementById("routingcalstatus");
      if (!el) {
        const target = document.createElement("span");
        target.id = "routingcalstatus";
        window.__panel.shadowRoot.append(target);
      }
      return window.__panel._routeCalibration("status","alternative");
    });
    const status = await page.locator("#routingcalstatus").textContent();
    assert.match(status,/learning only; its answers are not used\. 3\/4/);
    assert.match(status,/1\/1 recorded-output comparisons matched today \(2 dispatched; learning only\)/);
    assert.match(status,/0\/20 real comparisons/);
    assert.deepEqual(await page.evaluate(()=>window.__routingCalls), [{type:"sentient/ai/routing/calibrate",action:"status",provider:"alternative"}]);
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
});
