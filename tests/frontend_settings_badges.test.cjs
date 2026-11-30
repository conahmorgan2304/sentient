// The Settings menu badges: a group with on/off switches says how many are on; a group with none says how many pages it holds
// (it used to say "0 ON" for Books & docs and Brain, which looked like features that were switched off).
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const { openPage, settle } = require("./panel_harness.cjs");
const FILE = path.join(__dirname, "..", "build/panel/defaults.json");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("a Settings group with no master switch shows its page count, not '0 ON'", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  assert.ok(fs.existsSync(FILE), `${FILE} is missing: run pytest tests/test_panel_fixture.py first`);
  const fixture = JSON.parse(fs.readFileSync(FILE, "utf8"));
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => { window.__panel._showAll = true; window.__panel._show("settings", true); });
    await settle(page);
    const badges = await page.evaluate(() => Object.fromEntries([...window.__panel.shadowRoot.querySelectorAll(".mh")]
      .map((b) => [b.querySelector("span").textContent.trim(), b.querySelector("u").textContent.trim()])));
    assert.match(badges["Books & docs"], /^\d+$/, `Books & docs has no switches, got ${JSON.stringify(badges["Books & docs"])}`);
    assert.match(badges["Brain"], /^\d+$/, `Brain has no switches, got ${JSON.stringify(badges["Brain"])}`);
    assert.match(badges["Safety"], /^\d+ ON$/, `Safety has switches, got ${JSON.stringify(badges["Safety"])}`);
    // the Settings home cards say the same
    await page.evaluate(() => { window.__panel._showAll = false; window.__panel._show("settings", true); });
    await settle(page);
    const cards = await page.evaluate(() => Object.fromEntries([...window.__panel.shadowRoot.querySelectorAll(".hc[data-act=homemenu]")]
      .map((b) => [b.querySelector("b").textContent.trim(), b.querySelector("em").textContent.trim()])));
    assert.ok(Object.keys(cards).length, "no Settings home cards found");
    for (const name of ["Books & docs", "Brain"]) if (cards[name] !== undefined) assert.match(cards[name], /^\d+$/, `${name} card, got ${JSON.stringify(cards[name])}`);
    assert.deepEqual(errors, []);
    await page.close();
  } finally {
    await browser.close();
  }
});
