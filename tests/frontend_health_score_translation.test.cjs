const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("Polish health score translates only known load labels while retaining stale status and household names",
  { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
    const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
    const entity = Object.values(fixture.entities).find((e) => e.translation_key === "health").entity_id;
    fixture.states[entity].attributes.score = {
      score: 86, neglect_points: 3, load_points: 11,
      neglect: [{kind: "offline", points: 3, cause: "Processor at 45% right now <My device>", fix: "Restart my device"}],
      load: [
        {kind: "processor", points: 5, cause: "Processor last reported at 100% (reading is stale)",
          fix: "Usually passes; if it stays high, look at what's busy (camera detection, a loop)."},
        {kind: "memory", points: 5, cause: "Memory at 98% right now",
          fix: "Usually passes; if it stays high, restart the busiest app or add-on."},
      ],
      not_measured: ["processor (last reported reading is stale)", "memory (no usable System Monitor reading)", "Custom source <do not translate>"],
    };
    const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? {
      executablePath: process.env.SENTIENT_CHROMIUM_PATH, args: ["--no-sandbox"],
    } : {});
    try {
      const {page, errors} = await openPage(browser, fixture, true, "pl");
      await page.waitForFunction(() => {
        const block = window.__panel.shadowRoot.querySelector(".hscore");
        const text = block?.textContent || "";
        return text.includes("ostatnio zgłoszone obciążenie −11")
          && text.includes("Ostatnio zgłoszone użycie procesora: 100% (nieaktualny odczyt)")
          && text.includes("Bieżące użycie pamięci: 98%")
          && text.includes("co zajmuje procesor (detekcja kamer, pętla)")
          && text.includes("najbardziej obciążoną aplikację lub dodatek")
          && text.includes("procesor (ostatni odczyt jest nieaktualny)")
          && text.includes("pamięć (brak użytecznego odczytu System Monitor)")
          && text.includes("Processor at 45% right now <My device>")
          && text.includes("Custom source <do not translate>");
      });
      const block = page.locator("sentient-panel .hscore");
      await block.locator("summary").click();
      assert.equal(await block.evaluate((d) => d.open), true);
      // Repaint now-fresh readings, proving summary switches to current load.
      await page.evaluate((entity) => {
        const p = window.__panel;
        const score = p._hass.states[entity].attributes.score;
        score.load = [{kind: "processor", points: 2, cause: "Processor at 88% right now",
          fix: "Usually passes; if it stays high, look at what's busy (camera detection, a loop)."}];
        score.load_points = 2;
        score.not_measured = ["memory (no usable System Monitor reading)"];
        p._render();
      }, entity);
      await page.waitForFunction(() => {
        const text = window.__panel.shadowRoot.querySelector(".hscore")?.textContent || "";
        return text.includes("obciążenie teraz −2") && text.includes("Bieżące użycie procesora: 88%");
      });
      assert.deepEqual(errors.filter((e) => !e.includes("Failed to load resource")), []);
      await page.close();
    } finally {
      await browser.close();
    }
  });
