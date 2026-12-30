// Actual Home Assistant panel fixture plus explicit aggregate examples; independent of physical presence.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle } = require("./panel_harness.cjs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
const brain = fixture.answers.find(answer => answer.request.type === "sentient/brain").result;
const row = "[data-opening-forecasts]";

test("Mind shows separate prospective sensor-report outcomes, translated, without authority or probability claims", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  assert.equal(brain.prediction.kind, "retrospective_familiarity");
  assert.equal(brain.forward_openings.kind, "reported_contact_openings");
  assert.equal(brain.forward_openings.horizon_minutes, 60);
  const browser = await chromium.launch({ executablePath: process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined });
  try {
    brain.forward_openings = { ...brain.forward_openings, outcomes: { hit: 2, false_alarm: 1, miss: 3, clear: 4, unverified: 5 }, pending: 6 };
    brain.prediction = { ...brain.prediction, percent: 73, judged: 20 };
    for (const lang of ["en", "pl"]) {
      const bad = [];
      const observedBrowser = { newPage: async (...args) => {
        const p = await browser.newPage(...args);
        p.on("response", r => { if (r.status() >= 400) bad.push(r.url()); });
        return p;
      } };
      const { page, errors } = await openPage(observedBrowser, fixture, true, lang);
      await page.setViewportSize({ width: 390, height: 840 });
      await page.evaluate(() => window.__panel._show("mind", true));
      const title = lang === "en" ? "Forecasts of reported openings (learning only)" : "Prognozy zgłoszonych otwarć (tylko nauka)";
      const info = lang === "en" ? "Sensor reports only: 10 verified windows · 6 pending · 60 min each" : "Tylko raporty czujników: 10 zweryfikowanych przedziałów · 6 oczekujących · po 60 min";
      const outcomes = lang === "en" ? "2 hits · 1 false alarms · 3 misses · 4 correctly quiet · 5 unverified" : "2 trafień · 1 fałszywych alarmów · 3 pominięć · 4 prawidłowo przewidzianych spokojnych przedziałów · 5 niezweryfikowanych";
      const familiarity = lang === "en" ? "Familiarity: 73% of today's changes" : "Znajomość: 73% dzisiejszych zmian";
      await page.waitForFunction(([selector, t, i, o, f]) => {
        const root = window.__panel.shadowRoot;
        const forecast = root.querySelector(selector);
        return forecast?.textContent.includes(t) && forecast.textContent.includes(i) && forecast.textContent.includes(o)
          && root.getElementById("mlearn").textContent.includes(f);
      }, [row, title, info, outcomes, familiarity]);
      assert.equal(await page.evaluate(selector => {
        const forecast = window.__panel.shadowRoot.querySelector(selector);
        return forecast.classList.contains("warn") || forecast.classList.contains("bad") || forecast.textContent.includes("%")
          || forecast.scrollWidth > forecast.clientWidth + 1 || !!forecast.querySelector("button, [data-act]");
      }, row), false);
      // Privacy changes also hide already-rendered data from the UI, even if a
      // backend fixture returns the old admin payload (the backend itself also filters it).
      await page.evaluate(() => { window.__panel._hass.user.is_admin = false; window.__panel._render(); });
      await settle(page);
      assert.equal(await page.evaluate(selector => !!window.__panel.shadowRoot.querySelector(selector), row), false);
      await page.evaluate(() => {
        window.__panel._hass.user.is_admin = true;
        const state = window.__panel._st("guest_mode");
        if (!state) throw new Error("No guest-mode switch in actual fixture");
        state.state = "on";
        window.__panel._render();
      });
      await settle(page);
      assert.equal(await page.evaluate(selector => !!window.__panel.shadowRoot.querySelector(selector), row), false);
      assert.ok(bad.every(url => new URL(url).pathname === "/sentient_static/logo.png"), bad.join(", "));
      assert.ok(errors.length <= bad.length && errors.every(e => e.includes("console: Failed to load resource") && e.includes("404")), errors.join("\n"));
      await page.close();
    }
  } finally { await browser.close(); }
});
