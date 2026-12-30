// The existing Health and Mind rows show forecast evidence without adding a current problem.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
const details = fixture.answers.find(answer => answer.request.type === "sentient/mind/details").result;
details.battery_planning = {
  threshold:20,horizon_days:7,upcoming:[{name:"Porch battery",level:30,through:"2027-01-07"}],
  outcomes:{hit:2,false_alarm:1,miss:0,correct_clear:4,unverified:3},
};

test("battery planning is labelled as a forecast, with measured outcomes and private visibility", {skip: !chromium && !process.env.CI && "playwright isn't installed"}, async () => {
  const browser = await chromium.launch({executablePath: process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined});
  try {
    for (const lang of ["en","pl"]) {
      const failedUrls = [];
      const observedBrowser = {newPage:async (...args)=>{
        const p=await browser.newPage(...args);
        p.on("response",response=>{if(response.status()>=400) failedUrls.push(response.url());});
        return p;
      }};
      const {page,errors}=await openPage(observedBrowser,fixture,true,lang);
      await page.setViewportSize({width:420,height:800});
      await page.evaluate(()=>window.__panel._show("mind",true));
      const prediction=lang==="en"?"May fall below 20% by 2027-01-07 at the recent rate (now 30%)"
        :"W ostatnim tempie może spaść poniżej 20% do 2027-01-07 (teraz 30%)";
      const outcomes=lang==="en"?"2 low as predicted, 1 false alarms, 0 missed lows, 4 correctly clear, 3 unverified"
        :"2 niskich zgodnie z prognozą, 1 fałszywych alarmów, 0 przeoczonych niskich, 4 prawidłowo normalnych, 3 niezweryfikowanych";
      await page.waitForFunction(([p,o])=>{
        const el=window.__panel.shadowRoot.getElementById("mthink");
        return el?.textContent.includes(p) && el.textContent.includes(o);
      },[prediction,outcomes]);
      const healthRow = await page.evaluate(()=>{
        const row=[...window.__panel.shadowRoot.getElementById("health").querySelectorAll(".r")]
          .find(r=>r.textContent.includes("Porch battery"));
        return row ? {text:row.textContent, warning:row.classList.contains("warn") || row.classList.contains("bad")} : null;
      });
      assert.ok(healthRow?.text.includes(prediction));
      assert.equal(healthRow.warning,false);
      await page.evaluate(()=>{
        window.__panel._hass.user.is_admin=false;
        window.__panel._render();
      });
      await settle(page);
      assert.equal(await page.evaluate(()=>["mthink","health"].some(id=>window.__panel.shadowRoot.getElementById(id).textContent.includes("Porch battery"))),false);
      assert.ok(failedUrls.every(url=>new URL(url).pathname==="/sentient_static/logo.png"),failedUrls.join(", "));
      assert.ok(errors.length<=failedUrls.length&&errors.every(e=>e.includes("console: Failed to load resource")&&e.includes("404")),errors.join("\n"));
      await page.close();
    }
  } finally {await browser.close();}
});
