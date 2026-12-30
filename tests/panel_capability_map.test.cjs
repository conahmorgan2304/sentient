// Real browser, the doctor's own action and translation machinery.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage, settle } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }
const result = {
  entity: {entity_id:"sensor.kitchen_humidity", area:"Kitchen", device:"Humidity sensor", integration:"zigbee", registered:true, hidden:false, disabled:false, exposed:false, report:"reported"},
  room_measurement:{kind:"humidity", area:"Kitchen", selected:"sensor.kitchen_humidity", status:"not_exposed", alternatives:["sensor.kitchen_air_humidity"], alternative_count:1},
  consumers:[{entity_id:"automation.ventilate",relation:"literal",incomplete:false}], consumer_count:1, settings:[],
  coverage:{automation_file:"checked",script_file:"missing",checked:2,with_gaps:1,not_checked:0,outside_editor:1,unresolved_matches:0,limited:false},
};
const fx = {states:{},entities:{},answers:[
  {request:{type:"sentient/doctor"},result:{rows:[],status:"ok"}},
  {request:{type:"sentient/settings"},result:{data:{capability_awareness:true},groups:[]}},
  {request:{type:"sentient/doctor/capability",entity_id:"sensor.kitchen_humidity"},result},
]};
test("setup doctor explains an unexposed selected humidity sensor, and clears data on guest or user change", {skip:!chromium && !process.env.CI && "playwright isn't installed"}, async()=>{
  const browser=await chromium.launch({executablePath:process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined});
  try {
    for(const lang of ["en","pl"]) {
      const {page,errors}=await openPage(browser,fx,true,lang);
      await page.evaluate(async()=>{
        const p=window.__panel;
        p._settings={data:{capability_awareness:true},groups:[]};
        p._group="doctor";
        p._view="settings";
        p.setAttribute("view","settings");
        p._$("set").hidden=false;
        p._doc={rows:[],status:"ok"};
        await p._drawDoctor();
      });
      const input=page.locator("sentient-panel").locator("#capmapentity");
      await input.fill("sensor.kitchen_humidity");
      await page.locator("sentient-panel").locator('[data-act="capmapcheck"]').click();
      const output=page.locator("sentient-panel").locator("#capmapresult");
      await page.waitForFunction(()=>window.__panel.shadowRoot.getElementById("capmapresult").textContent.includes("sensor.kitchen_air_humidity"), {}, {timeout:5000});
      const text=await output.textContent();
      assert.match(text,/sensor\.kitchen_humidity/);
      assert.match(text,/automation\.ventilate/);
      assert.match(text,lang==="en"?/not exposed/:/nieudostępniony|nieudostępnione|nie jest udostępn|nie wystawion/i);
      assert.match(text,lang==="en"?/Editor files only/:/Tylko pliki edytora/);
      await page.evaluate(()=>{window.__panel.hass={...window.__hass,user:{id:"u2",is_admin:false}};});
      await settle(page);
      assert.equal(await output.textContent(),"");
      assert.equal(await input.inputValue(),"");
      assert.equal(await page.locator("sentient-panel").locator("#capmapcard").isVisible(),false);
      assert.ok(errors.every(e=>e.includes("Failed to load resource") && e.includes("404")),errors.join("\n"));
      await page.close();
    }
  } finally {await browser.close();}
});
