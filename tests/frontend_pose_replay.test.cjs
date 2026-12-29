const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { fakeHass, PANEL } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

const variants = [
  { name: "the original MP4", host: "localhost:8766", file: "marker.mp4", firstPts: 200000, width: 160, height: 120 },
  { name: "portrait H.264 on LAN HTTP", host: "192.168.50.15:8123", file: "portrait-h264.mp4", firstPts: 0, width: 2304, height: 2592 },
  { name: "portrait HEVC on LAN HTTP", host: "192.168.50.15:8123", file: "portrait-hevc.mp4", firstPts: 0, width: 2304, height: 2592, hevc: true },
];

async function checkReplay(t, { host, file, firstPts, width, height, hevc }) {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const clip = fs.readFileSync(path.join(__dirname, "fixtures/pose", file));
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
    const origin = `http://${host}`;
    const assetPath = "/sentient_frontend/v-537/";
    let hashFetches = 0;
    await page.route(origin + "/**", route => {
      const requestPath = new URL(route.request().url()).pathname;
      if (requestPath.endsWith("/clip.mp4")) return route.fulfill({ contentType: "video/mp4", body: clip });
      if (requestPath === assetPath + "sentient-pose-sha256.js") {
        hashFetches++;
        return route.fulfill({ contentType: "text/javascript", path: path.join(path.dirname(PANEL), "sentient-pose-sha256.js") });
      }
      if (requestPath === assetPath + "sentient-panel.js")
        return route.fulfill({ contentType: "text/javascript", path: PANEL });
      return route.fulfill({ contentType: "text/html", body: "<!doctype html><body></body>" });
    });
    await page.goto(origin + "/");
    const secure = host.startsWith("localhost");
    assert.equal(await page.evaluate(() => window.isSecureContext && !!crypto.subtle), secure);
    await page.addScriptTag({ url: origin + assetPath + "sentient-panel.js" });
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
    await page.locator("#visualsearchobject option[value=person]").waitFor({ state: "attached" });
    if (!secure && !hevc) {
      await page.evaluate(() => {
        const panel = window.__panel;
        window.approvedPoseCameras = panel._cams.pose_cameras;
        delete panel._cams.pose_cameras;
        panel._drawCameras();
      });
      assert.equal(await page.locator("#visualsearchobject option[value=person]").count(), 0);
      assert.equal(hashFetches, 0);
      await page.evaluate(() => {
        const panel = window.__panel;
        panel._cams.pose_cameras = window.approvedPoseCameras;
        panel._drawCameras();
      });
    }
    await page.locator("#visualsearchobject").selectOption("person");
    await page.locator("[data-act=visualsearch]").click();
    await page.locator("[data-act=visualplay]").click();
    await page.waitForFunction(() => {
      const video = window.__panel._$("visualclip");
      return video?.readyState >= 1 || video?.error;
    });
    const video = page.locator("#visualclip");
    const overlay = page.locator("#poseoverlay");
    const canvas = page.locator(".pose-video canvas");
    assert.equal(hashFetches, secure ? 0 : 1);
    if (hevc && await video.evaluate(node => node.error?.code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED)) {
      assert.equal(await overlay.isDisabled(), true);
      assert.match(await page.locator("#posestatus").textContent(), /unavailable for this player/);
      assert.deepEqual(await page.evaluate(() => window.poseCalls), []);
      t.diagnostic("This Chromium has no HEVC decoder. Verified the unsupported-player state.");
      return;
    }
    assert.equal(await video.evaluate(node => node.error), null);
    assert.deepEqual(await video.evaluate(node => [node.videoWidth, node.videoHeight]), [width, height]);
    await video.scrollIntoViewIfNeeded();
    const presented = (pts, visible) => page.waitForFunction(([sample, showing]) => {
      const replay = window.__panel._visualPlayback;
      return replay && !replay.video.seeking && Math.abs(replay.frameTime * 1e6 - sample) <= 2
        && replay.canvas.hidden === !showing;
    }, [pts, visible]);
    await presented(firstPts, false);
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
    const points = Array.from({ length: 17 }, (_, i) => [0.20 + (i % 4) * 0.025, 0.2 + Math.floor(i / 4) * 0.13, 0.9]);
    const result = { ...request, sha256, status: "ready", width, height, duration_us: 3000000, expires_in: 120,
      coverage: { sampled: 3, expected: 3, matched: 2, detected: 2 }, frames: [
        { pts_us: firstPts, poses: [{ score: 0.9, points }] },
        { pts_us: 1000000, poses: [{ score: 0.9, points: points.map(([x, y, p]) => [x + 0.43, y, p]) }] },
      ] };
    // a result for other bytes is looked for afresh once, and never drawn
    await page.evaluate(value => window.poseSend({ ...value, sha256: "0".repeat(64) }), result);
    assert.deepEqual(await page.evaluate(() => window.poseCalls.at(-1)), { ...request, fresh: true });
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
    if (!secure) {
      // Keep the player paused while forcing a different aspect ratio, as can
      // happen when the kiosk resizes. Verify the landmark is inside the image.
      await video.evaluate(node => { node.style.width = "240px"; node.style.height = "190px"; });
      await page.waitForFunction(() => window.__panel._visualPlayback.canvas.height === 190);
      const pixel = await canvas.evaluate(node => {
        const contentWidth = 190 * 2304 / 2592;
        const centre = (node.width - contentWidth) / 2 + (0.20 + 0.43) * contentWidth;
        const ink = node.getContext("2d").getImageData(Math.round(centre), 38, 1, 1).data;
        return Array.from(ink);
      });
      assert.deepEqual(pixel, [0, 255, 247, 255]);
    }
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
    await presented(firstPts, true);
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
    await page.evaluate(guest => {
      const panel = window.__panel;
      if (guest) {
        panel._st("guest_mode").state = "on";
        panel._drawCameras();
      } else window.poseSend({ status: "unavailable", revoked: true });
    }, !secure && !hevc);
    assert.equal(await overlay.count(), 0);
    assert.equal(await video.count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

for (const variant of variants) {
  test(`Security replays ${variant.name} and overlays only the matching frame`, {
    skip: !chromium && !process.env.CI && "playwright isn't installed",
  }, t => checkReplay(t, variant));
}
