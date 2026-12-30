const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {openPage, act, settle} = require("./panel_harness.cjs");
let chromium;
try { ({chromium} = require("playwright")); } catch (_) { chromium = null; }

test("synthetic local fixture control requests one selected example only after an admin clicks", {skip: !chromium && !process.env.CI}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname,"../build/panel/all_on.json"),"utf8"));
  const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? {executablePath:process.env.SENTIENT_CHROMIUM_PATH,args:["--no-sandbox"]} : {});
  try {
    const {page, errors} = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass, call = hass.callWS.bind(hass);
      window.__fixtureCalls = [];
      hass.callWS = async msg => {
        if (msg.type !== "sentient/ai/routing/calibrate") return call(msg);
        window.__fixtureCalls.push(msg);
        const passed = msg.action === "fixture_run";
        return { fixture_lab: {enabled:true, synthetic:true, production_credit:false,
          fixtures: [{id:"tags-kitchen", label:"Everyday kitchen words", passed},
                     {id:"tidy-redundancy", label:"Exact redundant memories"}]},
          ...(passed ? {fixture_run:{status:"passed"}} : {}) };
      };
      window.__panel._show("settings",true);
    });
    await settle(page);
    await act(page, "goto", "door");
    const check = page.locator('[data-act="routefixturestatus"]');
    const run = page.locator('[data-act="routefixturerun"]');
    const choose = page.locator("#routefixture");
    await check.waitFor();
    assert.equal(await run.isDisabled(), true);
    assert.equal(await choose.isDisabled(), true);
    assert.deepEqual(await page.evaluate(() => window.__fixtureCalls), []);
    await check.click();
    await page.waitForFunction(() => !window.__panel.shadowRoot.getElementById("routefixture").disabled);
    assert.equal(await run.isDisabled(), true);
    await choose.selectOption("tags-kitchen");
    assert.equal(await run.isDisabled(), false);
    await run.click();
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("routefixturestatus").textContent.includes("1/2 checks passed"));
    assert.match(await page.locator("#routefixturestatus").textContent(), /Household improvements are unverified/);
    assert.deepEqual(await page.evaluate(() => window.__fixtureCalls), [
      {type:"sentient/ai/routing/calibrate",action:"fixture_status",provider:"alternative"},
      {type:"sentient/ai/routing/calibrate",action:"fixture_run",provider:"alternative",fixture_id:"tags-kitchen"}
    ]);
    assert.deepEqual(errors, []);
    const readonly = await openPage(browser, fixture, false);
    await readonly.page.evaluate(() => window.__panel._show("settings", true));
    await settle(readonly.page);
    assert.equal(await readonly.page.locator('[data-act="routefixturestatus"]').count(), 0);
    assert.equal(await readonly.page.locator('[data-act="routefixturerun"]').count(), 0);
  } finally { await browser.close(); }
});
