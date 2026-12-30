const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { fakeHass, PANEL } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("a visit's clips play one after another, in a player that closes every way a phone can", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  // these visits are all on incident cards in the fixture; without those, each has a card of its own
  const details = fixture.answers.find((a) => a.request.type === "sentient/mind/details").result;
  details.security_incidents = [];
  const clip = fs.readFileSync(path.join(__dirname, "fixtures/clip.mp4"));
  const origin = "http://localhost:8767", assets = "/sentient_frontend/v-1/";
  const url = (id) => `/api/frigate/notifications/${id}/clip.mp4`;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: process.env.SHOT ? 2 : 1 });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const tries = {};
    await page.route(origin + "/**", (route) => {
      const at = new URL(route.request().url()).pathname;
      if (at.startsWith(assets)) return route.fulfill({ contentType: "text/javascript", path: path.join(path.dirname(PANEL), at.slice(assets.length)) });
      if (at.startsWith("/api/")) {
        tries[at] = (tries[at] || 0) + 1;
        if (at.includes("/gone/") || at.endsWith(".jpg") || (at.includes("/stubborn/") && tries[at] === 1)) return route.fulfill({ status: 404, body: "" });
        return route.fulfill({ contentType: "video/mp4", body: clip });
      }
      return route.fulfill({ contentType: "text/html", body: '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><body style="margin:0;background:#050a12"></body>' });
    });
    await page.goto(origin + "/before");
    await page.goto(origin + "/sentient/security");
    await page.addScriptTag({ url: origin + assets + "sentient-panel.js" });
    await page.evaluate(`
      const hass = window.__hass = ${fakeHass(fixture, true)};
      const panel = window.__panel = document.createElement("sentient-panel");
      panel.narrow = true; panel.panel = { config: {} };
      document.body.append(panel);
      panel.hass = hass;
      panel._show("security", true);
    `);
    await page.waitForFunction(() => window.__panel._mindDetails?.security_visits?.length);
    const viewer = page.locator("#clipv"), video = page.locator("#visualclip"), status = page.locator("#visualplaystatus");
    const here = () => page.evaluate(() => location.pathname);
    const playing = (id) => page.waitForFunction((src) => {
      const v = window.__panel._visualPlayback?.video;
      return v && v.getAttribute("src") === src && v.readyState >= 2;
    }, url(id));

    // the visit's own button plays all of it: what the first clip showed isn't shown again, and a lost clip is passed over
    const button = page.locator("[data-act=clip][data-visit]").first();
    await button.waitFor({ state: "attached" });  // folded away on a phone
    await page.evaluate((clips) => {
      const id = window.__panel.shadowRoot.querySelector("[data-act=clip][data-visit]").dataset.visit;
      window.__panel._mindDetails.security_visits.find((v) => v.id === id).clips = clips;
    }, [{ clip: url("first") }, { clip: url("gone") }, { clip: url("second"), last: 1 }]);
    await button.evaluate((el) => el.click());
    await playing("first");
    await page.waitForFunction(() => window.__panel._$("visualplaystatus").textContent === "1 / 3");
    const length = await video.evaluate((v) => v.duration);
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT + "-player.png" });
    await video.evaluate((v) => { v.pause(); v.currentTime = v.duration - 0.2; return v.play(); });
    await playing("second");
    await page.waitForFunction((from) => window.__panel._visualPlayback.video.currentTime >= from, length - 1.05);
    assert.equal(await status.textContent(), "3 / 3");

    const closing = page.locator("#clipv [data-act=clipclose]");
    const size = await closing.boundingBox();
    assert.ok(size.height >= 44 && size.x + size.width <= 390 && size.y < 120, "the close button is big enough to tap and always in sight");

    // the button, the phone's Back and Escape each close it, and none of them leaves the page
    await closing.click();
    await viewer.waitFor({ state: "detached" });
    assert.equal(await page.evaluate(() => window.__panel._visualPlayback), null);
    await page.waitForFunction(() => !history.state?.sentientClip);
    const open = (id) => page.evaluate((src) => window.__panel._openClip(src, "GATE"), url(id));
    await open("other");
    await playing("other");
    assert.equal(await status.textContent(), "");
    await page.evaluate(() => history.back());
    await viewer.waitFor({ state: "detached" });
    assert.equal(await here(), "/sentient/security");
    await open("other");
    await viewer.waitFor();
    await page.keyboard.press("Escape");
    await viewer.waitFor({ state: "detached" });
    await page.waitForFunction(() => !history.state?.sentientClip);
    assert.equal(await here(), "/sentient/security");

    // a phone that won't play the link gets the whole clip instead
    await open("stubborn");
    await page.waitForFunction(() => {
      const v = window.__panel._visualPlayback?.video;
      return v?.src.startsWith("blob:") && v.readyState >= 2;
    });

    // and it says so when there's nothing to play
    await open("gone");
    await page.waitForFunction(() => /can't be played here/.test(window.__panel._$("visualplaystatus")?.textContent));
    assert.equal(await viewer.count(), 1);

    // a clip from the search waits for a tap, and says how it went
    const found = (id) => page.evaluate((src) => {
      window.__panel._stopReplay();
      window.__panel._clipHost("PLAY CLIP");
      window.__panel._mountClips([{ clip: src }], true);
    }, url(id));
    await found("found");
    assert.equal(await status.textContent(), "Playback request accepted");
    assert.equal(await video.evaluate((v) => v.paused), true);
    assert.equal(tries[url("found")], undefined);
    await video.evaluate((v) => { v.muted = true; return v.play(); });
    await page.waitForFunction(() => window.__panel._$("visualplaystatus").textContent === "Playback started");
    await found("gone");
    await video.evaluate((v) => { v.play().catch(() => {}); });
    await page.waitForFunction(() => window.__panel._$("visualplaystatus").textContent === "Playback could not be verified");

    // another page of the panel takes it away without going back a step
    await page.evaluate(() => window.__panel._show("mind", true));
    assert.equal(await viewer.count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("Clips Watched plays only a source-authorised exact event, retaining unbound review text", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const { openPage } = require("./panel_harness.cjs");
  const row = { camera: "gate", summary: "Retained words", local: "Mon 13:00", event_bound: true };
  const url = (id) => `/api/frigate/notifications/${id}/clip.mp4`;
  fixture.answers.find(a => a.request.type === "sentient/clips").result = { on: true, items: [
    { ...row, event: "grouped", event_bound: false, clip: url("grouped"), summary: "Grouped review retained" },
    { ...row, event: "stale", clip: null },
    { ...row, event: "mismatch", clip: url("another") },
    { ...row, event: "allowed", clip: url("allowed") },
  ] };
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.waitForFunction(() => window.__panel._clips?.items?.length === 4);
    const card = page.locator("#clipc");
    assert.match(await card.textContent(), /Grouped review retained/);
    assert.deepEqual(await card.locator("[data-act=clip]").evaluateAll(els => els.map(e => e.dataset.id)), [url("allowed")]);
    const open = await page.evaluate(() => {
      const p = window.__panel;
      p._openClip = (path) => { window.openedClip = path; };
      p.shadowRoot.querySelector("#clipc [data-act=clip]").click();
      return window.openedClip;
    });
    assert.equal(open, url("allowed"));
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});
