// Saved baseline outcome rows distinguish predictions from observations and show source coverage.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage, settle } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

const forecast = {on:true, learned_at:"2026-12-29T12:00:00Z", rooms:[], devices:[], unusual:[],
  scenario_inputs:{rooms:[{id:"garden",name:"Garden"}],loads:[]},
  predictions:[
    {id:"observed", room:"Garden", expected:19, unit:"°C", status:"observed", observed:20, sensor_count:2,
      observed_sensors:2, through:"2026-12-29T14:00:00Z"},
    {id:"partial", room:"Hallway", expected:18, unit:"°C", status:"unverified", sensor_count:3,
      observed_sensors:1, through:"2026-12-29T15:00:00Z"},
    {id:"pending", room:"Bedroom", expected:17, unit:"°C", status:"pending", sensor_count:2,
      through:"2026-12-29T16:00:00Z"},
  ]};
const fixture = {answers:[{request:{type:"sentient/house_model"},result:forecast}], entities:{}, states:{}};

test("Mind distinguishes saved baseline forecast, observed outcome, partial and pending", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const browser = await chromium.launch({executablePath: process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined});
  try {
    for (const lang of ["en","pl"]) {
      const failedUrls = [];
      const observedBrowser = {newPage:async (...args)=>{
        const opened=await browser.newPage(...args);
        opened.on("response",response=>{if(response.status()>=400) failedUrls.push(response.url());});
        return opened;
      }};
      const {page,errors}=await openPage(observedBrowser,fixture,true,lang);
      await page.setViewportSize({width:420,height:800});
      await page.evaluate(()=>{
        const panel=window.__panel;
        panel._show("mind",true);
        // The fixture has no real state subscription; invoke the ordinary Mind loader.
        panel._loadInner();
      });
      const coverage=lang==="en"?"Sensors observed near the end: 1/3":"Czujniki z odczytami blisko końca: 1/3";
      const baseline=lang==="en"?"Baseline forecast":"Prognoza bazowa";
      await page.waitForFunction(texts=>texts.every(text=>window.__panel.shadowRoot.getElementById("mhouse")?.textContent.includes(text)),[coverage,baseline]);
      await settle(page);
      const result=await page.evaluate(()=>{
        const el=window.__panel.shadowRoot.getElementById("mhouse");
        return {text:el.textContent,buttons:[...el.querySelectorAll("[data-act=houseobserved]")].map(b=>b.dataset.id),
          unanswered:window.__unanswered.includes("sentient/house_model")};
      });
      assert.ok(result.text.includes(baseline), lang + ": " + result.text);
      assert.ok(result.text.includes("20 °C"));
      assert.deepEqual(result.buttons,["pending"]);
      assert.equal(result.unanswered,false);
      assert.ok(failedUrls.every(url=>new URL(url).pathname==="/sentient_static/logo.png"),failedUrls.join(", "));
      assert.ok(errors.length<=failedUrls.length&&errors.every(error=>error.includes("console: Failed to load resource")&&error.includes("404")),errors.join("\n"));
      await page.close();
    }
  } finally {await browser.close();}
});
