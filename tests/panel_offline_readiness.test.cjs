// Exercise actual Doctor rendering and scope transitions in a browser.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {openPage,settle}=require("./panel_harness.cjs");
let chromium;
try {({chromium}=require("playwright"));} catch (_) {chromium=null;}
const route=(kind,path)=>({kind,path});
const report={code:"offline_readiness",status:"info",area:"Voice",name:"Without the internet",fix:"",
  detail:"Configuration only. A real internet outage and audible playback have not been tested.",
  offline:{preferred:true,candidate:false,speakers:["assist_satellite.kitchen"],limited:false,
    stages:{hearing:{main:route("cloud",["stt.voice_id","stt.cloud"]),backup:null,native_commands:false},
      conversation:{main:route("cloud",["conversation.sentient","conversation.gemini"]),
        backup:route("local",["conversation.sentient","conversation.granite"]),native_commands:true},
      speaking:{main:route("cloud",["tts.cloud"]),backup:null,native_commands:false}}}};
const fixture={states:{},entities:{},answers:[{request:{type:"sentient/doctor"},result:{status:"ok",rows:[report]}},
  {request:{type:"sentient/settings"},result:{data:{work_offline:true},groups:[]}}]};
test("Doctor exposes cloud speech and local conversation candidates separately, not a successful outage test",{
  skip:!chromium&&!process.env.CI&&"playwright isn't installed"},async()=>{
  const browser=await chromium.launch({executablePath:process.env.SENTIENT_CHROMIUM_EXECUTABLE||undefined});
  try {
    for(const lang of ["en","pl"]) {
      const {page,errors}=await openPage(browser,fixture,true,lang);
      await page.evaluate(async()=>{
        const p=window.__panel;
        p._settings={data:{work_offline:true},groups:[]};
        p._group="doctor"; p._view="settings";
        p.setAttribute("view","settings"); p._$("set").hidden=false;
        await p._drawDoctor(true);
      });
      const card=page.locator("sentient-panel").locator("[data-offline-readiness]");
      await card.waitFor({timeout:5000});
      const text=await card.textContent();
      assert.equal(await page.locator("sentient-panel").locator(".docsum.warn").count(),0);
      assert.match(text,/stt\.voice_id → stt\.cloud/);
      assert.match(text,/conversation\.granite/);
      assert.match(text,/tts\.cloud/);
      assert.match(text,lang==="en"?/Local candidate/:/Lokalny kandydat/);
      assert.match(text,lang==="en"?/Cloud provider/:/Dostawca chmurowy/);
      assert.match(text,lang==="en"?/have not been tested/:/Nie przetestowano rzeczywistej awarii internetu/);
      await page.evaluate(()=>{window.__panel.hass={...window.__hass,user:{id:"u2",is_admin:false}};});
      await settle(page);
      assert.equal(await card.count(),0);
      assert.equal(await page.evaluate(()=>window.__panel._doc===null),true);
      assert.ok(errors.every(e=>e.includes("Failed to load resource")&&e.includes("404")),errors.join("\n"));
      await page.close();
    }
  } finally {await browser.close();}
});
