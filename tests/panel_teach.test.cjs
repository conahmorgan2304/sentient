// "Watch me" on the Voice routines page: a routine learned by watching (teach.py), from the button to the saved routine.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { openPage, settle, tap, act } = require("./panel_harness.cjs");

const FIXTURE = path.join(__dirname, "../build/panel/defaults.json");
let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("a routine is shown, named and saved on the page", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, JSON.parse(fs.readFileSync(FIXTURE, "utf8")), true);
    await page.evaluate(() => {
      const real = window.__hass.callWS.bind(window.__hass);
      const lesson = { enabled: true, stage: null, name: "", steps: [], remind: [], left_out: [], items: [] };
      window.__sent = [];
      window.__lesson = lesson;
      window.__hass.callWS = (msg) => {
        if (msg.type !== "sentient/teach") return real(msg);
        if (msg.action) window.__sent.push(msg);
        if (msg.action === "start") lesson.stage = "watching";
        if (msg.action === "finish") lesson.stage = "naming";
        if (msg.action === "leave_out") lesson.steps = lesson.steps.filter((s) => s.entity !== msg.entity);
        if (msg.action === "save") {
          if (!msg.name) return Promise.reject({ message: "I need a short name" });
          lesson.stage = null; lesson.steps = [];
          lesson.items = [{ id: "a1", name: msg.name, actions: [{}], taught: {} }];
        }
        return Promise.resolve(JSON.parse(JSON.stringify(lesson)));
      };
    });
    const text = () => page.evaluate(() => window.__panel.shadowRoot.getElementById("teach").textContent);
    await page.evaluate(() => window.__panel._show("settings", true));
    await act(page, "goto", "shortcuts");
    assert.ok(await tap(page, "tchstart"), "no Watch me button");
    assert.match(await text(), /Watching\./);
    // what's done by hand turns up without touching the page
    await page.evaluate(() => { window.__lesson.steps = [{ entity: "light.lamp", name: "Living room lamp", said: "on at 40%" }, { entity: "light.hall", name: "Hallway light", said: "off" }];
      window.__lesson.remind = [{ entity: "binary_sensor.back", name: "Back door" }];
      window.__lesson.left_out = [{ name: "Heater", why: "it's set to ask first" }]; });
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("teach").textContent.includes("on at 40%"), {}, { timeout: 5000 });
    await tap(page, "tchdone");
    assert.match(await text(), /Heater: it's set to ask first/);
    await act(page, "tchdrop", "light.hall");
    assert.doesNotMatch(await text(), /Hallway light/);
    await tap(page, "tchsave");
    assert.match(await text(), /I need a short name/);
    // a name being typed isn't lost when the page looks again
    await page.evaluate(() => { const i = window.__panel.shadowRoot.getElementById("tchname"); i.value = "Film ni"; i.focus(); });
    await page.waitForTimeout(2300);
    assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tchname").value), "Film ni");
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT });
    await page.evaluate(() => { window.__panel.shadowRoot.getElementById("tchname").value = "Film night"; });
    await tap(page, "tchsave");
    await settle(page);
    assert.match(await page.evaluate(() => window.__panel.shadowRoot.getElementById("teach").parentElement.textContent), /Film night.*LEARNED BY WATCHING/s);
    assert.deepEqual(await page.evaluate(() => window.__sent.map((m) => m.action)), ["start", "finish", "leave_out", "save", "save"]);
    // switched off in Settings, there's nothing to press
    await page.evaluate(() => { window.__lesson.enabled = false; });
    await act(page, "goto", "shortcuts");
    await page.waitForFunction(() => !window.__panel.shadowRoot.getElementById("teach").textContent, {}, { timeout: 5000 });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
