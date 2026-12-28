const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { fakeHass, PANEL } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("Security replays the original MP4 and overlays only the matching frame", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const clip = fs.readFileSync(path.join(__dirname, "fixtures/pose/marker.mp4"));
  const sha256 = createHash("sha256").update(clip).digest("hex");
  const cameras = fixture.answers.find((row) => row.request.type === "sentient/cameras").result;
  const camera = cameras.cameras[0]?.entity_id || "camera.sample";
  if (!cameras.cameras.length) cameras.cameras.push({ entity_id: camera, name: "Sample camera", state: "idle" });
  cameras.visual_search = [{ id: camera, name: "Sample camera", scenes: [] }];
  cameras.pose_cameras = [camera];
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 875, height: 690 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("http://localhost:8766/**", route => route.request().url().endsWith("/clip.mp4")
      ? route.fulfill({ contentType: "video/mp4", body: clip })
      : route.fulfill({ contentType: "text/html", body: "<!doctype html><body></body>" }));
    await page.goto("http://localhost:8766/");
    await page.addScriptTag({ path: PANEL });
    await page.evaluate(`
      window.__hass = ${fakeHass(fixture, true)};
      window.confirm = () => true;
      const hass = window.__hass, call = hass.callWS.bind(hass);
      window.poseCalls = [];
      hass.callWS = msg => msg.type !== "sentient/visual_evidence/search" ? call(msg)
        : Promise.resolve(msg.confirmed
          ? { status: "accepted", path: "/api/frigate/notifications/test-event/clip.mp4" }
          : { events: [{ event: "test-event", at: "2026-12-18T13:20:00Z", label: "person",
              evidence: "retained_detector_metadata", clip_reported: true }] });
      hass.connection.subscribeMessage = (receive, request) => {
        window.poseCalls.push(request);
        window.poseSend = receive;
        return Promise.resolve(() => { window.poseUnsubscribed = true; });
      };
      const panel = document.createElement("sentient-panel");
      document.body.append(panel);
      panel.hass = hass;
      panel._show("security", true);
      window.__panel = panel;
    `);
    await page.locator("#visualsearchobject").selectOption("person");
    await page.locator("[data-act=visualsearch]").click();
    await page.locator("[data-act=visualplay]").click();
    await page.waitForFunction(() => window.__panel._$("visualclip")?.readyState >= 1);
    const video = page.locator("#visualclip");
    const overlay = page.locator("#poseoverlay");
    const canvas = page.locator(".pose-video canvas");
    await video.scrollIntoViewIfNeeded();
    const presented = (pts, visible) => page.waitForFunction(([sample, showing]) => {
      const replay = window.__panel._visualPlayback;
      return replay && !replay.video.seeking && Math.abs(replay.frameTime * 1e6 - sample) <= 2
        && replay.canvas.hidden === !showing;
    }, [pts, visible]);
    await presented(200000, false);
    assert.equal(await overlay.isChecked(), false);
    assert.deepEqual(await page.evaluate(() => window.poseCalls), []);
    const originalSource = await video.evaluate(node => node.src);
    assert.match(originalSource, /^blob:/);
    await overlay.check();
    const request = { type: "sentient/pose_replay", camera, event: "test-event",
      observed_at: "2026-12-18T13:20:00Z", confirmed: true };
    assert.deepEqual(await page.evaluate(() => window.poseCalls), [request]);
    await page.evaluate(() => window.poseSend({ status: "missing" }));
    assert.match(await page.locator("#posestatus").textContent(), /Set up a local pose provider/);
    const points = Array.from({ length: 17 }, (_, i) => [0.19 + (i % 4) * 0.025, 0.2 + Math.floor(i / 4) * 0.13, 0.9]);
    const result = { ...request, sha256, status: "ready", width: 160, height: 120, duration_us: 3000000, expires_in: 120,
      coverage: { sampled: 3, expected: 3, matched: 2, detected: 2 }, frames: [
        { pts_us: 200000, poses: [{ score: 0.9, points }] },
        { pts_us: 1000000, poses: [{ score: 0.9, points: points.map(([x, y, p]) => [x + 0.43, y, p]) }] },
      ] };
    await page.evaluate(value => window.poseSend({ ...value, sha256: "0".repeat(64) }), result);
    assert.match(await page.locator("#posestatus").textContent(), /unavailable/);
    assert.equal(await canvas.isVisible(), false);
    await page.evaluate(value => window.poseSend({ ...value, status: "insufficient", frames: [],
      coverage: { sampled: 3, expected: 3, matched: 0, detected: 1 } }), result);
    assert.match(await page.locator("#posestatus").textContent(), /Insufficient/);
    assert.equal(await canvas.isVisible(), false);
    await page.evaluate(value => window.poseSend({ ...value, status: "partial" }), result);
    assert.match(await page.locator("#posestatus").textContent(), /Partial/);
    await page.evaluate(value => window.poseSend(value), result);
    assert.match(await page.locator("#posestatus").textContent(), /2\/2 detector boxes/);
    await page.locator("#posenext").click();
    await presented(1000000, true);
    assert.match(await page.locator("#posequality").textContent(), /90%/);
    assert.equal(await video.evaluate(node => node.src), originalSource);
    const bounds = await canvas.boundingBox(), image = await video.boundingBox();
    assert.equal(Math.round(bounds.width), Math.round(image.width));
    assert.equal(Math.round(bounds.height), Math.round(image.height));
    await video.evaluate(node => { node.currentTime = 0.65; });
    await page.waitForFunction(() => {
      const replay = window.__panel._visualPlayback;
      return !replay.video.seeking && replay.frameTime > 0.55 && replay.frameTime < 0.75;
    });
    assert.equal(await canvas.isVisible(), false);
    await page.locator("#posenext").click();
    await presented(1000000, true);
    await page.locator("#posenext").click();
    await presented(200000, true);
    assert.equal(await canvas.isVisible(), true);
    await overlay.uncheck();
    assert.equal(await canvas.isVisible(), false);
    assert.equal(await page.evaluate(() => Boolean(window.poseUnsubscribed)), true);
    await overlay.check();
    await page.evaluate(() => window.poseSend({ status: "unavailable", revoked: true, expired: true }));
    assert.equal(await overlay.isChecked(), false);
    assert.equal(await canvas.isVisible(), false);
    assert.equal(await video.evaluate(node => node.src), originalSource);
    await overlay.check();
    await page.evaluate(() => window.poseSend({ status: "unavailable", revoked: true }));
    assert.equal(await overlay.count(), 0);
    assert.equal(await video.count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
