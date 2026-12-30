// Existing Mind write-up details are the read-only repair lab entry point.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("repair evidence stays within the administrator's copyable fault write-up", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const content = "## Repair lab — observation only\nMatching household tests after: No matching, independently graded test was retained.\nNo recorded recurrence does not mean the fault is fixed. Nothing is executed here. <img src=x>";
  const writeups = { on:true, items:[{ id:"repair-example", title:"A recorded fault", text:content }] };
  fixture.answers = fixture.answers.filter((row) => row.request.type !== "sentient/writeups");
  fixture.answers.push({ request:{type:"sentient/writeups"}, result:writeups });
  const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? {executablePath:process.env.SENTIENT_CHROMIUM_PATH} : {});
  try {
    for (const admin of [true, false]) {
      const {page, errors} = await openPage(browser, fixture, admin);
      try {
        await page.evaluate(() => window.__panel._show("mind", true));
        await settle(page);
        if (admin) {
          await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("[data-act=writeupcopy][data-id=repair-example]"));
          const evidence = await page.evaluate(() => {
            const row = window.__panel.shadowRoot.querySelector("[data-act=writeupcopy][data-id=repair-example]").closest(".r");
            row.querySelector("details").open = true;
            return {text:row.querySelector("pre").textContent, image:!!row.querySelector("img")};
          });
          assert.equal(evidence.text, content);
          assert.equal(evidence.image, false);
        } else {
          assert.equal(await page.evaluate(() => !!window.__panel.shadowRoot.querySelector("[data-act=writeupcopy][data-id=repair-example]")), false);
        }
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    }
  } finally { await browser.close(); }
});
