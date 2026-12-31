const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage, settle } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("real energy card keeps unmeasured cost and totals unknown and actual export zero", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const browser = await chromium.launch({executablePath: process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined});
  try {
    const { page } = await openPage(browser, {answers:[],entities:{},states:{}}, true, "en");
    await page.evaluate(() => {
      const p = window.__panel, el = document.createElement("div"), old = p._$.bind(p);
      p._$ = id => id === "energy" ? el : old(id);
      el.id = "energy-test"; p.shadowRoot.appendChild(el);
      p._en = {enabled:true,devices:[{name:"Washer",kwh:null,usual:null}],house:{kwh:null,usual:null},total_kwh:null,cost_today:null,usual_kwh:null,grid_export:{kwh:0},batteries:[{name:"Battery",charge_kwh:null,discharge_kwh:0,power_w:-200}],up_to:"10:00"};
      p._drawEnergy();
    });
    await settle(page);
    const actual = await page.evaluate(() => {
      const el = window.__panel.shadowRoot.getElementById("energy-test");
      return {text:el.textContent,html:el.innerHTML,rows:[...el.querySelectorAll(".en")].map(x=>x.textContent.trim())};
    });
    assert.match(actual.rows.find(x=>x.includes("GRID IMPORT")), /Unknown/);
    assert.match(actual.rows.find(x=>x.includes("GRID EXPORT")), /0 kWh/);
    assert.match(actual.rows.find(x=>x.includes("Washer")), /Unknown/);
    assert.match(actual.rows.find(x=>x.includes("Battery")), /Charged\s+Unknown.*Discharged\s+0 kWh/s);
    assert.doesNotMatch(actual.text, /£0\.00|NaN|null KWH/);
    assert.doesNotMatch(actual.html, /NaN%/);
    await page.evaluate(() => {
      const p=window.__panel;
      p._en={enabled:true,devices:[],house:null,total_kwh:null,cost_today:null,usual_kwh:null,grid_export:null,batteries:[{name:"Battery",charge_kwh:0,discharge_kwh:0}],up_to:"10:00"};
      p._drawEnergy();
    });
    assert.doesNotMatch(await page.evaluate(()=>window.__panel.shadowRoot.getElementById("energy-test").textContent), /GRID EXPORT|£0\.00|null KWH/);
  } finally { await browser.close(); }
});
