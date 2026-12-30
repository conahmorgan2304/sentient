const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }
const fixture = () => JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
const skip = !chromium && !process.env.CI && "playwright isn't installed";

test("Security command strip uses reported states and keeps the existing cards accessible", {skip}, async () => {
  const fx = fixture();
  fx.answers.find(r => r.request.type === "sentient/cameras").result.cameras = [{entity_id:"camera.front",name:"Front door",state:"idle",today:2}];
  // Replace just perimeter states with a controlled set; other integrations remain realistic.
  for (const [id, s] of Object.entries(fx.states)) {
    if (["lock","alarm_control_panel","cover"].includes(id.split(".")[0]) ||
      id.startsWith("binary_sensor.") && ["door","window","garage_door","opening"].includes(s.attributes.device_class))
      delete fx.states[id];
  }
  const st = (entity_id, state, device_class, attrs = {}) => ({
    entity_id, state, attributes:{friendly_name:entity_id,device_class,...attrs}, last_updated:new Date().toISOString(),
  });
  Object.assign(fx.states,{
    "binary_sensor.front":st("binary_sensor.front","on","door"),
    "binary_sensor.back":st("binary_sensor.back","off","door",{assumed_state:true}),
    "lock.gate":st("lock.gate","jammed"),
    "alarm_control_panel.main":st("alarm_control_panel.main","armed_home"),
  });
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fx, true);
    await page.locator('[data-view="security"]').click();
    const hero = page.locator("#sechero");
    await hero.waitFor();
    assert.deepEqual(await hero.locator(".sec-metric b").allTextContents(), ["1/2","1/1","1","1/1"]);
    assert.ok(await hero.locator(".sec-status.attention").isVisible());
    await page.locator("#camc").waitFor({state:"visible"});
    assert.ok(await page.locator("#sectl").isVisible());
    await hero.locator(".sec-metric").first().click();
    assert.ok(await page.locator("#sec2").isVisible());
    await page.evaluate(() => {
      const h = window.__hass;
      const alarm = {...h.states["alarm_control_panel.main"],state:"triggered",last_updated:new Date().toISOString()};
      window.__panel.hass = {...h,states:{...h.states,[alarm.entity_id]:alarm}};
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#sechero .sec-status.danger"));
    assert.ok((await hero.innerText()).includes("ALARM ACTIVE"));
    // Small screens keep all four metrics within the viewport.
    await page.setViewportSize({width:390,height:844});
    await settle(page);
    assert.equal(await hero.locator(".sec-metric").count(),4);
    for (const button of await hero.locator(".sec-metric").all()) {
      const box = await button.boundingBox();
      assert.ok(box && box.x >= 0 && box.x + box.width <= 391);
    }
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});

test("Timeline search and quick filters use only retained records, on phone and desktop", {skip}, async () => {
  const fx = fixture();
  const row = fx.answers.find(r => r.request.type === "sentient/timeline" && r.request.hours === 72);
  const now = new Date().toISOString();
  row.result.items = [
    {time:now,kind:"security",text:"Front door movement",evidence_detail:"Recorded motion",replay_key:"front-key"},
    {time:now,kind:"visitor",text:"Parcel at gate",replay_key:"gate-key"},
    {time:now,kind:"health",text:"Gate camera online",detail:"Fresh telemetry"},
  ];
  const browser = await chromium.launch();
  try {
    const {page,errors} = await openPage(browser,fx,true);
    await page.evaluate(() => {
      const original=window.__hass.callWS.bind(window.__hass);
      window.__timelineReads=0;
      window.__hass.callWS = msg => {
        if (msg.type==="sentient/timeline") window.__timelineReads++;
        return original(msg);
      };
    });
    await page.locator('[data-view="timeline"]').click();
    await page.locator(".tli.k-security").waitFor();
    assert.equal(await page.locator(".tli").count(),3);
    assert.equal(await page.locator(".day b").innerText(),"3");
    await page.locator("#tlsearch").fill("gate");
    assert.equal(await page.locator(".tli").count(),2);
    await page.locator('#tlquick [data-id="visitor"]').click();
    assert.equal(await page.locator(".tli").count(),1);
    assert.equal(await page.locator(".tli.k-visitor [data-act=tlcontext]").getAttribute("data-value"),"gate-key");
    assert.equal(await page.locator('#tlquick [data-id="visitor"]').getAttribute("aria-pressed"),"true");
    await page.locator("#tlsearch").fill("fresh telemetry");
    assert.equal(await page.locator(".tli").count(),0);
    assert.ok((await page.locator("#tllist").innerText()).includes("NOTHING MATCHES"));
    await page.locator('#tlquick [data-id="all"]').click();
    assert.equal(await page.locator(".tli.k-health").count(),1);
    await page.locator("#tlclear").click();
    assert.equal(await page.locator(".tli").count(),3);
    assert.equal(await page.evaluate(()=>window.__timelineReads),1);
    await page.setViewportSize({width:390,height:844});
    await settle(page);
    const tools = await page.locator("#tltools").boundingBox();
    assert.ok(tools.x >= 0 && tools.x + tools.width <= 391);
    for (const button of await page.locator("#tlquick button").all()) {
      const box=await button.boundingBox();
      assert.ok(box.x >= 0 && box.x+box.width <= 391);
    }
    await page.locator("#tlsearch").fill("front door");
    await page.evaluate(()=> {
      const h = window.__hass;
      window.__panel.hass={...h,user:{...h.user,id:"new-user",is_admin:false}};
    });
    assert.equal(await page.locator("#tlsearch").inputValue(),"");
    assert.equal(await page.locator("[data-act=tlcontext]").count(),0);
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
});

test("an imminent morning alarm takes priority over optional status rows", async () => {
  const { situation } = await import("../custom_components/sentient/frontend/sentient-dashboard-panes.js");
  const now = Date.now();
  const st = attributes => ({state:"on",attributes});
  const sensors = {
    house:st({next_alarm:new Date(now+8*3600000).toISOString(),warm_by_alarm:true}),
    last_spoken:st({log:[{said:"A reply",time:now}]}),
    screen:st({coming_up:[{what:"A reminder",at:now}]}),
    mind:st({thoughts:["A thought"]}),
  };
  const ctx = {p:{alarm:["alarm"],contacts:[],collections:["bin"]},now,locale:"en-GB",
    sensor:key=>sensors[key],state:id=>id==="alarm"?{state:"disarmed"}:st({"2027-01-01":"collection"})};
  const {html} = situation(ctx);
  assert.match(html,/Morning alarm.*warm by then/);
  assert.equal((html.match(/class="sit /g)||[]).length,4);
  assert.ok(html.indexOf("Security") < html.indexOf("Morning alarm"));
  sensors.house.attributes.next_alarm = new Date(now+30*3600000).toISOString();
  assert.doesNotMatch(situation(ctx).html,/Morning alarm/);
});

test("a notification link handles shared timestamps and an expired record leaves search usable", {skip}, async () => {
  const fx = fixture();
  const row = fx.answers.find(r => r.request.type === "sentient/timeline" && r.request.hours === 72);
  const now = new Date().toISOString(), earlier = new Date(Date.now() - 60000).toISOString();
  row.result.items = [
    {time:now,kind:"security",text:"Front door movement",replay_key:"a".repeat(64)},
    {time:now,kind:"visitor",text:"Parcel at gate",replay_key:"b".repeat(64)},
    {time:earlier,kind:"health",text:"Garden camera online",replay_key:"c".repeat(64)},
  ];
  const browser = await chromium.launch();
  try {
    const {page,errors} = await openPage(browser,fx,true,"en-GB");
    const navigate = (item) => page.evaluate((time) => {
      history.replaceState({}, "", "?item=" + encodeURIComponent(time));
      window.__panel.route = {path:"/timeline"};
    }, item);
    await navigate(now);
    await page.locator(".tli.focus").first().waitFor();
    assert.equal(await page.locator(".tli.focus").count(), 2);
    assert.equal(await page.evaluate(() => {
      const ids = [...window.__panel.shadowRoot.querySelectorAll("[id]")].map(el => el.id);
      return ids.length - new Set(ids).size;
    }), 0);
    await navigate(new Date(Date.now() - 5 * 86400000).toISOString());
    await page.locator("#tllist [role=status]").getByText("Linked record unavailable.").waitFor();
    await page.locator("#tlsearch").fill("garden");
    assert.equal(await page.locator(".tli").count(), 1);
    assert.match(await page.locator(".tli").innerText(), /Garden camera online/);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});
