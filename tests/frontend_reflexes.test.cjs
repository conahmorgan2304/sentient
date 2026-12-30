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
      preflight: 3, no_action: 5, unsupported: 6, unverified: 8 },
    details: { local_known_off: 10, busy: 2, question_or_length: 3, negated_or_combined: 4, not_off_request: 5,
      provider_repeated: 1, provider_fallback: 2, unsupported_tool: 3, multiple_tools: 4,
      unsupported_service: 5, invalid_target: 6, wrong_target: 7, multiple_dispatches: 8, wrapper_mismatch: 9,
      additional_state_change: 2 } };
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
        && card.textContent.includes("5 no action · 6 unsupported or multiple actions/tools · 8 unverified result")
        && card.textContent.includes("New checks: 10 already handled locally · 2 busy")
        && card.textContent.includes("Skipped wording: 3 questions, timed or long · 4 negated or combined · 5 not a clear off request")
        && card.textContent.includes("Unsupported details: 3 provider retry or fallback · 7 extra or unknown tool · 35 service, target or dispatch mismatch · 2 extra device change");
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

    const polish = await openPage(browser, fixture, true, "pl");
    await polish.page.evaluate(() => window.__panel._show("mind", true));
    await polish.page.waitForFunction(() => {
      const card = window.__panel.shadowRoot.getElementById("mreflex");
      return !card.hidden && card.textContent.includes("Nowe kontrole: 10 obsłużonych lokalnie · 2 w trakcie")
        && card.textContent.includes("Pominięte polecenia: 3 pytania, czasowe lub długie")
        && card.textContent.includes("Szczegóły nieobsługiwanych prób: 3 ponowienia lub zmiany dostawcy");
    });
    await polish.page.close();

    delete details.shadow_reflexes.details;
    const legacy = await openPage(browser, fixture, true);
    await legacy.page.evaluate(() => window.__panel._show("mind", true));
    await legacy.page.waitForFunction(() => {
      const card = window.__panel.shadowRoot.getElementById("mreflex");
      return !card.hidden && card.textContent.includes("7 verified receipts") && !card.textContent.includes("New checks:");
    });
    await legacy.page.close();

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
