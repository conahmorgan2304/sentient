// The appliance card reports historically checked start forecasts, not guaranteed ending times.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage, settle } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

const fixture = { answers: [], entities: {}, states: {} };

test("appliance card shows observed forecast error only with valid measured samples", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const browser = await chromium.launch({executablePath: process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined});
  try {
    for (const lang of ["en", "pl"]) {
      const failedUrls = [];
      const observedBrowser = { newPage: async (...args) => {
        const opened = await browser.newPage(...args);
        opened.on("response", response => { if (response.status() >= 400) failedUrls.push(response.url()); });
        return opened;
      }};
      const { page, errors } = await openPage(observedBrowser, fixture, true, lang);
      await page.setViewportSize({width: 420, height: 800});
      await page.evaluate(() => {
        const p = window.__panel;
        p._show("house", true);
        const real = p._$.bind(p), el = document.createElement("div");
        p._$ = (id) => id === "apl" ? el : real(id);
        // Put the actual card into the shadow DOM so the normal translation observer handles it.
        el.id = "forecast-test";
        p.shadowRoot.appendChild(el);
        p._drawAppliances([
          { entity_id: "sensor.washer", name: "Washer", running: true, minutes_so_far: 18,
            done_about: "12:20", start_forecast_checks: 4, start_forecast_mean_error_minutes: 2.5,
            start_forecast_outcomes: {within: 2, outside: 1, overrun: 1, unverified: 3},
            legacy_learning: {runs: 4, errors: 1} },
          { entity_id: "sensor.dryer", name: "Dryer", running: true, minutes_so_far: 90,
            start_forecast_checks: 0, start_forecast_mean_error_minutes: 0 },
          { entity_id: "sensor.dishwasher", name: "Dishwasher", running: false,
            runs_seen: 7, start_forecast_checks: 3, start_forecast_mean_error_minutes: -5,
            start_forecast_outcomes: {within: -1, outside: 1, overrun: 1, unverified: 2} },
        ]);
      });
      const expected = lang === "en"
        ? "Past start forecasts: mean error 2.5 min (4 checked)"
        : "Poprzednie prognozy przy uruchomieniu: średni błąd 2.5 min (sprawdzono: 4)";
      const expectedCoverage = lang === "en"
        ? "Past start forecasts: 2 within prior range, 1 outside, 1 overrun only, 3 unverified"
        : "Poprzednie prognozy przy uruchomieniu: 2 w poprzednim zakresie, 1 poza nim, 1 tylko przekroczenie czasu, 3 niezweryfikowane";
      const expectedLegacy = lang === "en"
        ? "Older learning lacks verified source or continuity: 4 run durations, 1 forecast errors"
        : "Starsze dane uczenia bez zweryfikowanego źródła lub ciągłości: 4 czasów pracy, 1 błędów prognozy";
      await page.waitForFunction((text) => window.__panel.shadowRoot.getElementById("forecast-test")?.textContent.includes(text), expected);
      await settle(page);
      const actual = await page.evaluate(() => {
        const rows = Array.from(window.__panel.shadowRoot.getElementById("forecast-test").querySelectorAll(".r"));
        return rows.map(row => ({ report: row.querySelector("small")?.textContent || "", coverage: row.querySelectorAll("small")[1]?.textContent || "", legacy: row.querySelectorAll("small")[2]?.textContent || "", time: row.querySelector("u")?.textContent || "" }));
      });
      assert.equal(actual[0].report, expected);
      assert.equal(actual[0].coverage, expectedCoverage);
      assert.equal(actual[0].legacy, expectedLegacy);
      assert.match(actual[0].time, /12:20/);
      assert.equal(actual[1].report, "");
      assert.doesNotMatch(actual[1].time, /\d\d:\d\d/);
      assert.equal(actual[2].report, "");
      assert.equal(actual[2].coverage, "");
      // The shared non-English fixture deliberately serves frontend files, not brand assets.
      // Ignore only the known logo resource, not any other failed request or page error.
      assert.ok(failedUrls.every(url => new URL(url).pathname === "/sentient_static/logo.png"), failedUrls.join(", "));
      assert.ok(errors.length <= failedUrls.length && errors.every(error => error.includes("console: Failed to load resource") && error.includes("404")), errors.join("\n"));
      await page.close();
    }
  } finally { await browser.close(); }
});
