const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, act, settle } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("Mind shows shadow-only Reflexes counts and Voice offers an opt-out", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const details = fixture.answers.find((answer) => answer.request.type === "sentient/mind/details")?.result;
  assert.ok(details?.shadow_reflexes, "real HA fixture did not return Reflexes counters");
  details.shadow_reflexes = { learned: 3, would_match: 5, agreed: 4, pending: 1,
    eligibility: { verified: 7, no_room: 2, not_candidate: 4, corrected: 1,
      preflight: 3, no_action: 5, unsupported: 6, unverified: 8 } };
  const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? {executablePath: process.env.SENTIENT_CHROMIUM_PATH, args: ["--no-sandbox"]} : {});
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      if (!customElements.get("ha-form")) customElements.define("ha-form", class extends HTMLElement {});
      window.__panel._show("mind", true);
    });
    await page.waitForFunction(() => {
      const card = window.__panel.shadowRoot.getElementById("mreflex");
      return !card.hidden && card.textContent.includes("REFLEXES") && card.textContent.includes("LEARNING ONLY")
        && card.textContent.includes("3 learned · 5 would have matched · 4 agreed")
        && card.textContent.includes("7 verified receipts · 1 waiting for correction window")
        && card.textContent.includes("2 no room · 4 not eligible · 1 corrected · 3 safety or state check")
        && card.textContent.includes("5 no action · 6 unsupported or multiple actions/tools · 8 unverified result");
    });
    await act(page, "goto", "voice");
    await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("details.sec")].some(
      (part) => !part.hidden && part.querySelector("summary")?.textContent.includes("Advanced: diagnostics, checks & trials")
        && part.querySelector("ha-form")?.schema?.some((field) => field.name === "shadow_reflexes")));
    const advanced = page.locator("sentient-panel details.sec").filter({ hasText: "Advanced: diagnostics, checks & trials" });
    await advanced.locator("summary").click();
    assert.equal(await advanced.evaluate((part) => part.open), true);
    await page.close();
    assert.deepEqual(errors.filter((e) => !e.includes("Failed to load resource")), []);

    const nonAdmin = await openPage(browser, fixture, false);
    await nonAdmin.page.evaluate(() => window.__panel._show("mind", true));
    await settle(nonAdmin.page);
    assert.equal(await nonAdmin.page.evaluate(() => window.__panel.shadowRoot.getElementById("mreflex").hidden), true);
    await nonAdmin.page.close();

    details.shadow_reflexes = null;
    const disabled = await openPage(browser, fixture, true);
    await disabled.page.evaluate(() => window.__panel._show("mind", true));
    await settle(disabled.page);
    assert.equal(await disabled.page.evaluate(() => window.__panel.shadowRoot.getElementById("mreflex").hidden), true);
    await disabled.page.close();
  } finally {
    await browser.close();
  }
});
