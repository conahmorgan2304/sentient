// Show why there is (or isn't) any watch-only quiet-decision evidence.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }
const source = fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8");

test("Mind shows seven-day remark gating reasons even when no change qualified for a quiet outcome", {skip: !chromium && !process.env.CI && "playwright isn't installed"}, async () => {
  const browser = await chromium.launch({executablePath:process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined, args: ["--no-sandbox"]});
  try {
    const fixture = JSON.parse(source);
    const brain = fixture.answers.find(a => a.request.type === "sentient/brain").result;
    Object.assign(brain, {on:true,gating:"watch",would_skip:0,gating_evidence:{quiet:0,spoke:0,quiet_percent:null,reason_days:7,reasons:{
      considered:4,insufficient_history:3,not_usual:1,eligible:0,unverified_result:0
    }}});
    const {page,errors}=await openPage(browser,fixture,true,"en");
    await page.setViewportSize({width:420,height:800});
    await page.evaluate(()=>window.__panel._show("mind",true));
    await page.waitForFunction(()=>{
      const el=window.__panel.shadowRoot.getElementById("mlearn");
      return el && !el.hidden && el.textContent.includes("Remark checks in 7 days: 4 considered")
        && el.textContent.includes("3 need more history · 1 unusual · 0 eligible · 0 invalid or failed AI results")
        && !el.textContent.includes("the AI stayed quiet about");
    });
    assert.deepEqual(errors.filter(e => !e.includes("Failed to load resource")), []);
    await page.close();
  } finally { await browser.close(); }
});
