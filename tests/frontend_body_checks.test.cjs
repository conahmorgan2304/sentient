const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { fakeHass, openPage, PANEL, tap } = require("./panel_harness.cjs");

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("body checks show what each clip held, take an answer, and end with a choice", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  assert.ok(fixture.answers.find((a) => a.request.type === "sentient/mind/details").result.body_checks, "run test_panel_fixture.py first");
  const browser = await chromium.launch();
  try {
    for (const admin of [true, false]) {
      const { page, errors } = await openPage(browser, fixture, admin);
      await page.evaluate(() => {
        const original = window.__hass.callWS;
        window.__asked = [];
        window.confirm = () => true;
        window.__hass.callWS = (msg) => {
          if (!msg.type.startsWith("sentient/security/body_checks/")) return original(msg);
          if (msg.type.endsWith("/pictures")) return original(msg);
          window.__asked.push(msg);
          return Promise.resolve({});
        };
        window.__panel._show("security", true);
      });
      const card = page.locator("#bodychecks");
      if (!admin) {
        await page.waitForTimeout(300);
        assert.equal(await card.isVisible(), false);
        await page.close();
        continue;
      }
      await card.waitFor({ state: "visible" });
      const text = await card.textContent();
      assert.match(text, /BODY CHECK TRIAL/);
      assert.match(text, /FINISHED/);
      assert.match(text, /Body found: by day 1 of 1 clips, by night 0 of 1/);
      assert.match(text, /body found in 8 of 10 pictures · Standing about 3 s · Crouching or sitting about 4 s · Arm raised about 2 s · On the move/);
      assert.match(text, /no clear body in 7 pictures/);
      assert.match(text, /couldn't check this clip/);
      assert.match(text, /You marked 1 right and 0 wrong/);
      // a clip that couldn't be checked has nothing to mark
      assert.equal(await card.locator('[data-act=bodyreview]:not([data-value=clear])').count(), 2);
      if (process.env.SHOT) {
        await card.screenshot({ path: process.env.SHOT + "-desk.png" });
      }
      assert.ok(await page.evaluate(() => {
        const button = window.__panel.shadowRoot.querySelector('#bodychecks [data-act=bodyreview][data-id="visit-0"][data-value=wrong]');
        button?.click();
        return !!button;
      }));
      await page.waitForFunction(() => /You marked 1 right and 1 wrong/.test(window.__panel.shadowRoot.getElementById("bodychecks").textContent));
      assert.ok(await tap(page, "bodytrial"));
      await page.waitForFunction(() => /DAY 1 OF 7/.test(window.__panel.shadowRoot.getElementById("bodychecks").textContent));
      assert.deepEqual(await page.evaluate(() => window.__asked), [
        { type: "sentient/security/body_checks/review", event_ids: ["visit-0"], value: "wrong" },
        { type: "sentient/security/body_checks/trial", again: true },
      ]);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
});

test("a check's picture has its skeleton, and its clip opens in a player that closes every way a phone can", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "../build/panel/all_on.json"), "utf8"));
  const clip = fs.readFileSync(process.env.CLIP || path.join(__dirname, "fixtures/pose/marker.mp4"));
  const sha256 = createHash("sha256").update(clip).digest("hex");
  const origin = "http://localhost:8767", assets = "/sentient_frontend/v-1/";
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: process.env.SHOT ? 2 : 1 });
    const errors = [], fetched = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route(origin + "/**", (route) => {
      const at = new URL(route.request().url()).pathname;
      if (at.startsWith(assets)) return route.fulfill({ contentType: "text/javascript", path: path.join(path.dirname(PANEL), at.slice(assets.length)) });
      if (at.startsWith("/api/")) {
        fetched.push(at);
        if (at.includes("/gone/")) return route.fulfill({ status: 404, body: "" });
        return at.endsWith(".jpg") ? route.fulfill({ status: 404, body: "" }) : route.fulfill({ contentType: "video/mp4", body: clip });
      }
      return route.fulfill({ contentType: "text/html", body: '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><body style="margin:0;background:#050a12"></body>' });
    });
    await page.goto(origin + "/before");
    await page.goto(origin + "/sentient/security");
    await page.addScriptTag({ url: origin + assets + "sentient-panel.js" });
    await page.evaluate(`
      const hass = window.__hass = ${fakeHass(fixture, true)}, call = hass.callWS.bind(hass);
      window.asked = []; window.poses = [];
      hass.callWS = (msg) => {
        window.asked.push(msg);
        // a visit of four pieces, 2.5 seconds each in clips of 3; nothing was recorded for the third
        if (msg.type === "sentient/pose_replay/clip" && ["visit-1", "loiter"].includes(msg.events[0])) {
          const index = Math.min(3, Math.floor(msg.at / 2.5));
          return Promise.resolve({ camera: "camera.gate", event: index < 2 ? msg.events[0] : "loiter-2", observed_at: "2026-12-29T14:00:00+00:00",
            piece: index % 2, index, pieces: 4, from: index * 2.5, to: index * 2.5 + 2.5, length: 10,
            path: "/api/frigate/recording/gate/start/" + (index === 2 ? "gone/" : index) + "/end/9" });
        }
        if (msg.type === "sentient/pose_replay/clip") return Promise.reject(new Error("not a person"));
        if (msg.type !== "sentient/security/body_checks/clip") return call(msg);
        const base = { camera: "camera.gate", observed_at: "2026-12-29T14:00:00+00:00", at: 0, long: false, skeleton: true };
        if (msg.event === "visit-0") return Promise.resolve({ ...base, path: "/api/frigate/notifications/visit-0/clip.mp4" });
        if (msg.event === "visit-1") return Promise.resolve({ ...base, at: 2.5, long: true, path: "/api/frigate/notifications/visit-1/clip.mp4" });
        return Promise.reject(new Error("gone"));
      };
      hass.connection.subscribeMessage = (receive, request) => {
        window.poses.push(request); window.poseSend = receive; (window.sends ||= []).push(receive);
        return Promise.resolve(() => { window.stopped = (window.stopped || 0) + 1; });
      };
      const panel = window.__panel = document.createElement("sentient-panel");
      panel.narrow = true; panel.panel = { config: {} };
      document.body.append(panel);
      panel.hass = hass;
      panel._show("security", true);
    `);
    const first = page.locator('#bodychecks .bodypic[data-id="visit-0"]'), viewer = page.locator("#clipv"), video = page.locator("#visualclip");
    await first.locator("svg path.joint").waitFor({ state: "attached" });
    assert.equal(await page.evaluate(() => window.asked.filter((m) => m.type.endsWith("/pictures")).length), 1);
    assert.match(await first.locator("path").first().getAttribute("d"), /^M50\.0 16\.7L51\.2 15\.0/);
    const [image, lines] = [await first.locator("img").boundingBox(), await first.locator("svg").boundingBox()];
    for (const side of ["x", "y", "width", "height"]) assert.ok(Math.abs(image[side] - lines[side]) < 1, side);
    if (process.env.SHOT) { await page.locator("#bodychecks").scrollIntoViewIfNeeded(); await page.locator("#bodychecks").screenshot({ path: process.env.SHOT + "-card.png" }); }

    // tap: the clip plays here, and the skeleton comes without another tap
    await first.click();
    await page.waitForFunction(() => window.poses.length === 1 && window.__panel._visualPlayback?.video.readyState >= 2);
    assert.equal(page.context().pages().length, 1);
    assert.deepEqual(await page.evaluate(() => window.poses[0]), { type: "sentient/pose_replay", camera: "camera.gate", event: "visit-0",
      observed_at: "2026-12-29T14:00:00+00:00", confirmed: true });
    assert.equal(await page.locator("#poseoverlay").isChecked(), true);
    const evidence = { camera: "camera.gate", event: "visit-0", observed_at: "2026-12-29T14:00:00+00:00", status: "ready", expires_in: 120,
      width: await video.evaluate((v) => v.videoWidth), height: await video.evaluate((v) => v.videoHeight), duration_us: 3000000,
      coverage: { sampled: 12, expected: 12, matched: 12, detected: 12 },
      frames: Array.from({ length: 14 }, (_, n) => ({ pts_us: n * 250000, poses: [{ score: 0.9,
        points: Array.from({ length: 17 }, (_, i) => [0.2 + n * 0.02 + (i % 4) * 0.02, 0.2 + Math.floor(i / 4) * 0.13, 0.9]) }] })) };
    // a kept check of other bytes is never drawn: this recording is looked at afresh
    await page.evaluate((v) => window.poseSend(v), { ...evidence, sha256: "0".repeat(64) });
    assert.equal(await page.evaluate(() => window.poses.length === 2 && window.poses[1].fresh), true);
    await page.evaluate(() => window.poseSend({ status: "waiting" }));
    assert.match(await page.locator("#posestatus").textContent(), /Waiting for Frigate/);
    await page.evaluate((v) => window.poseSend(v), { ...evidence, sha256 });
    // between two close samples the skeleton moves with the body instead of flashing
    await video.evaluate((v) => { v.pause(); v.currentTime = 0.9; });
    await page.waitForFunction(() => {
      const r = window.__panel._visualPlayback;
      return !r.video.seeking && Math.abs(r.frameTime - 0.9) < 0.12 && !r.canvas.hidden;
    });
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT + "-player.png" });
    // full screen keeps the skeleton with the video
    await page.locator("#posefull").click();
    await page.waitForFunction(() => window.__panel.shadowRoot.fullscreenElement?.className === "pose-video");
    await page.waitForFunction(() => { const r = window.__panel._visualPlayback; return !r.canvas.hidden && r.canvas.clientWidth === r.video.clientWidth && r.canvas.width === r.video.clientWidth; });
    await page.evaluate(() => document.exitFullscreen());
    await page.waitForFunction(() => !document.fullscreenElement);
    const closing = page.locator("#clipv [data-act=clipclose]");
    const size = await closing.boundingBox();
    assert.ok(size.height >= 44 && size.x + size.width <= 390 && size.y < 120, "the close button is big enough to tap and always in sight");

    // the answer can be given beside the clip
    await page.locator("#clipfoot [data-act=bodyreview][data-value=right]").click();
    await page.waitForFunction(() => /Got it right/.test(window.__panel.shadowRoot.getElementById("clipfoot").textContent));
    assert.equal(await viewer.count(), 1);

    // the button, the phone's Back and Escape each close it, and none of them leaves the page
    const here = () => page.evaluate(() => location.pathname);
    await closing.click();
    await viewer.waitFor({ state: "detached" });
    assert.equal(await page.evaluate(() => window.__panel._visualPlayback), null);
    await page.waitForFunction(() => !history.state?.sentientClip);
    await first.click();
    await viewer.waitFor();
    await page.evaluate(() => history.back());
    await viewer.waitFor({ state: "detached" });
    assert.equal(await here(), "/sentient/security");
    await page.locator('#bodychecks .bodypic[data-id="visit-1"]').click();
    // a long visit opens where its picture is from, and holds there until that piece has its skeleton
    const asks = () => page.evaluate(() => window.poses.map((p) => [p.event, p.piece]));
    await page.waitForFunction(() => window.poses.at(-1).piece === 1 && window.__panel._visualPlayback.video.readyState >= 2);
    assert.equal(await video.evaluate((v) => v.paused), true);
    assert.equal(await page.locator("#clipclock").textContent(), "0:02 / 0:10");
    const answer = (n, piece, event) => page.evaluate(([v, n]) => window.sends.at(n)(v), [{ ...evidence, sha256, event, piece }, n]);
    // while it plays the one after is made ready, and what wasn't recorded is passed over
    let count = (await asks()).length;
    await answer(-1, 1, "visit-1");
    await page.waitForFunction(() => !window.__panel._visualPlayback.video.paused);
    await page.waitForFunction(() => window.__panel._visualPlayback.clip.info.index === 3, null, { timeout: 15000 });
    await page.waitForFunction((n) => window.poses.length === n + 1 && window.poses.at(-1).event === "loiter-2" && window.poses.at(-1).piece === 1, count);
    assert.equal(await video.evaluate((v) => v.paused), true);
    await answer(-1, 1, "loiter-2");
    await page.waitForFunction(() => { const r = window.__panel._visualPlayback; return !r.canvas.hidden && r.frameTime > 0.45; });
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT + "-long.png" });
    // drag back to the start: another piece, checked again
    count = (await asks()).length;
    await page.locator("#cliptime").evaluate((el) => { el.value = 1; el.dispatchEvent(new Event("input")); el.dispatchEvent(new Event("change")); });
    await page.waitForFunction((n) => window.poses.length === n + 1 && window.poses.at(-1).piece === 0, count);
    await answer(-1, 0, "visit-1");
    // the next piece is asked about before this one ends, and only once
    await page.waitForFunction((n) => window.poses.length === n + 2 && window.poses.at(-1).piece === 1, count);
    assert.equal(await page.evaluate(() => window.__panel._visualPlayback.clip.info.index), 0);
    await answer(-1, 1, "visit-1");
    await page.waitForFunction(() => window.__panel._visualPlayback.clip.info.index === 1 && !window.__panel._visualPlayback.video.paused);
    assert.equal((await asks()).length, count + 2);  // it had its skeleton already
    await page.locator("#clipgo").click();
    assert.equal(await video.evaluate((v) => v.paused), true);
    await page.locator("#posefull").click();
    await page.waitForFunction(() => window.__panel.shadowRoot.fullscreenElement?.classList.contains("long"));
    assert.equal(await page.locator("#cliptime").isVisible(), true);
    await page.evaluate(() => document.exitFullscreen());
    await page.waitForFunction(() => !document.fullscreenElement);
    await page.getByText("OLDER CHECK").click();
    await page.waitForFunction(() => window.__panel._bodyShown?.id === "visit-0");
    await page.keyboard.press("Escape");
    await viewer.waitFor({ state: "detached" });
    await page.waitForFunction(() => !history.state?.sentientClip);
    assert.equal(await here(), "/sentient/security");

    // every other clip and picture opens the same way, and says so when there's nothing to play
    // a visit Frigate split into several events plays through, with the overlay there to switch on
    count = (await asks()).length;
    await page.evaluate(() => window.__panel._openClip("/api/frigate/notifications/loiter/clip.mp4", "GATE", "", ["loiter", "loiter-2"]));
    await page.waitForFunction(() => window.__panel._visualPlayback?.clip?.info && !window.__panel._visualPlayback.video.paused);
    assert.deepEqual(await page.evaluate(() => window.asked.at(-1).events), ["loiter", "loiter-2"]);
    assert.equal((await asks()).length, count);
    await page.locator("#poseoverlay").check();
    await page.waitForFunction((n) => window.poses.length === n + 1, count);
    assert.equal(await video.evaluate((v) => v.paused), true);
    await page.locator("#poseoverlay").uncheck();
    await page.waitForFunction(() => !window.__panel._visualPlayback.video.paused);
    await page.evaluate(() => window.__panel._openClip("/api/frigate/notifications/other/clip.mp4", "GATE"));
    await page.waitForFunction(() => window.__panel._visualPlayback?.video.readyState >= 2);
    assert.equal(await page.locator("#poseoverlay").count(), 0);
    await page.evaluate(() => window.__panel._openClip("/api/frigate/notifications/gone/clip.mp4", "GATE"));
    await page.waitForFunction(() => /can't be played here/.test(window.__panel._$("visualplaystatus")?.textContent));
    assert.equal(await viewer.count(), 1);
    // another page of the panel takes it away without going back a step
    await page.evaluate(() => window.__panel._show("mind", true));
    assert.equal(await viewer.count(), 0);
    assert.equal(await page.locator('a[href*="/api/frigate/"]').count(), 0);
    await page.evaluate(() => window.__panel._show("security", true));
    assert.equal(await page.locator('a[href*="/api/frigate/"]').count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
