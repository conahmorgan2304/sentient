// Reported recurrence forecasts are informational, not new health warnings or a promise of a fault.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
const details = fixture.answers.find(answer=>answer.request.type==="sentient/mind/details").result;
details.dropout_planning = {
  upcoming:[
    {name:"Hall plug",through:"2027-01-07T14:00:00Z",samples:3,within_horizon:2,checked_hits:1,checked_false_alarms:1},
    {name:"Older backend",through:"2027-01-07T14:00:00Z",samples:3},
    {name:"Unsupported split",through:"2027-01-07T14:00:00Z",samples:2,within_horizon:1},
  ],
  outcomes:{hit:2,false_alarm:1,miss:0,clear:4,unverified:3},
};
test("recurrence evidence is translated, informational and hidden from non-admins", {skip: !chromium && !process.env.CI && "playwright isn't installed"}, async () => {
  const browser = await chromium.launch({executablePath:process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined});
  try {
    for (const lang of ["en","pl"]) {
      const failedUrls=[];
      const observedBrowser={newPage:async (...args)=>{
        const p=await browser.newPage(...args);
        p.on("response",response=>{if(response.status()>=400) failedUrls.push(response.url());});
        return p;
      }};
      const {page,errors}=await openPage(observedBrowser,fixture,true,lang);
      await page.setViewportSize({width:420,height:800});
      await page.evaluate(()=>window.__panel._show("mind",true));
      const title=lang==="en"?"Reported connection recurrence":"Powtarzanie się zgłoszonych rozłączeń";
      const prediction=lang==="en"?"2 of 3 observed recovery intervals ended within 24 hours"
        :"2 z 3 zaobserwowanych odstępów po odzyskaniu połączenia zakończyło się w ciągu 24 godzin";
      const perDevice=lang==="en"?"Earlier warnings checked for this device: 1 repeats, 1 false alarms"
        :"Wcześniejsze sprawdzone ostrzeżenia dla tego urządzenia: 1 powtórzeń, 1 fałszywych alarmów";
      const legacy=lang==="en"?"based on 3 observed recovery intervals"
        :"na podstawie 3 zaobserwowanych odstępów po odzyskaniu połączenia";
      const outcomes=lang==="en"?"2 repeated as predicted, 1 false alarms, 0 missed repeats, 4 correctly clear, 3 unverified"
        :"2 powtórzeń zgodnie z prognozą, 1 fałszywych alarmów, 0 przeoczonych powtórzeń, 4 prawidłowo normalnych, 3 niezweryfikowanych";
      await page.waitForFunction(([t,p,d,l,o])=>["mthink","health"].every(id=>{
        const el=window.__panel.shadowRoot.getElementById(id);
        return el?.textContent.includes(t)&&el.textContent.includes(p)&&el.textContent.includes(d)
          &&el.textContent.includes(l)&&el.textContent.includes(o)&&!el.textContent.includes("Unsupported split");
      }),[title,prediction,perDevice,legacy,outcomes]);
      assert.equal(await page.evaluate(t=>{
        const row=[...window.__panel.shadowRoot.getElementById("health").querySelectorAll(".r")].find(r=>r.textContent.includes(t));
        return row.classList.contains("warn")||row.classList.contains("bad");
      },title),false);
      await page.evaluate(()=>{window.__panel._hass.user.is_admin=false;window.__panel._render();});
      await settle(page);
      assert.equal(await page.evaluate(t=>["mthink","health"].some(id=>window.__panel.shadowRoot.getElementById(id).textContent.includes(t)),title),false);
      assert.ok(failedUrls.every(url=>new URL(url).pathname==="/sentient_static/logo.png"),failedUrls.join(", "));
      assert.ok(errors.length<=failedUrls.length&&errors.every(e=>e.includes("console: Failed to load resource")&&e.includes("404")),errors.join("\n"));
      await page.close();
    }
  } finally {await browser.close();}
});
