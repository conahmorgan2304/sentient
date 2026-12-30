// The retained self-test pairs are learning evidence, not an autonomous authority score.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }
const source = fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8");

test("Mind presents only matched, independently graded evidence and hides it outside admin scope", {skip: !chromium && !process.env.CI && "playwright isn't installed"}, async () => {
  const browser = await chromium.launch({executablePath:process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined, args: ["--no-sandbox"]});
  try {
    for (const lang of ["en", "pl"]) {
      const fixture = JSON.parse(source);
      const details = fixture.answers.find(a => a.request.type === "sentient/mind/details").result;
      details.learning_effectiveness = {before_after_comparison: {
        metric: "paired_selftest_pass_fraction", measured: true, matched_questions: 9,
        comparable_pairs: 8, unverified_pairs: 1, minimum_pairs: 8,
        before_version: "2.43.7", after_version: "2.44.0",
        before_passed: 4, after_passed: 6, improved_pairs: 3, regressed_pairs: 1
      }};
      const {page, errors} = await openPage(browser, fixture, true, lang);
      await page.setViewportSize({width:420,height:800});
      await page.evaluate(() => window.__panel._show("mind",true));
      const title = lang === "en" ? "Paired self-test evidence" : "Wyniki porównania sparowanych autotestów";
      const counts = lang === "en" ? "9 matched · 8 comparable · 1 unverified (need 8)" : "9 pasujących · 8 porównywalnych · 1 niezweryfikowanych (potrzeba 8)";
      const measured = lang === "en" ? "4 passed before · 6 passed after · 3 improved · 1 regressed" : "4 zaliczonych wcześniej · 6 zaliczonych później · 3 poprawionych · 1 pogorszonych";
      await page.waitForFunction(([t,c,m]) => {
        const el = window.__panel.shadowRoot.getElementById("mpairedtest");
        return el && !el.hidden && el.textContent.includes(t) && el.textContent.includes(c)
          && el.textContent.includes(m) && el.textContent.includes("2.43.7 → 2.44.0");
      }, [title, counts, measured]);
      // A previous comparison cannot be made into a score for an unverified current run.
      await page.evaluate(() => {
        const p = window.__panel;
        Object.assign(p._mindDetails.learning_effectiveness.before_after_comparison, {measured: false, comparable_pairs: 1, unverified_pairs: 8});
        p._render();
      });
      await settle(page);
      const updated = await page.evaluate(() => window.__panel.shadowRoot.getElementById("mpairedtest").textContent);
      assert.equal(updated.includes(measured), false);
      const wait = lang === "en" ? "More real comparisons needed" : JSON.parse(fs.readFileSync(path.join(__dirname,"../custom_components/sentient/frontend/i18n/pl.json"),"utf8"))["More real comparisons needed"];
      assert.ok(updated.includes(wait), updated);
      await page.evaluate(() => {window.__panel._hass.user.is_admin=false;window.__panel._render();});
      await settle(page);
      assert.ok(await page.evaluate(() => {
        const el=window.__panel.shadowRoot.getElementById("mpairedtest");
        return el.hidden && !el.textContent;
      }));
      assert.deepEqual(errors.filter(e => !e.includes("Failed to load resource")), []);
      await page.close();
    }
  } finally { await browser.close(); }
});
