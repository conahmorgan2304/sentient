// Camera spots on a camera with live video only (issue #515): says so instead of showing the black stand-in picture.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { openPage, settle, tap } = require("./panel_harness.cjs");

const state = (id, name) => ({ entity_id: id, state: "streaming", attributes: { friendly_name: name, entity_picture: `/api/camera_proxy/${id}?token=x` } });
const fixture = {
  answers: [
    { request: { type: "sentient/spots" }, result: { spots: [{ name: "the drive", camera: "camera.nest", box: [0.1, 0.1, 0.5, 0.5] }] } },
    { request: { type: "sentient/spots/picture", camera: "camera.nest" }, result: { usable: false } },
    { request: { type: "sentient/spots/picture", camera: "camera.gate" }, result: { usable: true } },
  ],
  entities: {}, states: { "camera.nest": state("camera.nest", "Nest"), "camera.gate": state("camera.gate", "Gate") },
};

test("a live-video-only camera explains itself and can't be drawn on; others are unchanged", async () => {
  const browser = await chromium.launch();
  try {
    const { page } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const p = window.__panel, body = document.createElement("div");
      body.id = "body"; p.shadowRoot.querySelector("#body")?.remove(); p.shadowRoot.appendChild(body);
      p._editorOpen = () => true; p._drawSide = () => {}; p._group = "spots"; p._cam = "camera.nest"; p._drawing = true;
      return p._loadSpots();
    });
    await settle(page);
    const look = () => page.evaluate(() => {
      const r = window.__panel.shadowRoot, off = (a) => r.querySelector(`[data-act="${a}"]`).disabled;
      return { text: r.querySelector("#snap").textContent.trim(), img: !!r.querySelector("#snap img"),
        boxes: r.querySelectorAll("#snap .box").length, draw: off("spdraw"), find: off("spfind"), drawing: !!window.__panel._drawing,
        listed: r.querySelectorAll("input.alias").length };
    });
    let out = await look();
    assert.match(out.text, /^This camera only gives live video/);
    assert.deepEqual({ ...out, text: "" }, { text: "", img: false, boxes: 0, draw: true, find: true, drawing: false, listed: 1 });
    if (process.env.SHOT) await (await page.$("#body")).screenshot({ path: process.env.SHOT });
    await page.selectOption("#spcam", "camera.gate");
    await settle(page);
    out = await look();
    assert.deepEqual([out.img, out.draw, out.find], [true, false, false]);
    // a new picture asks again, so a camera that starts giving pictures comes back
    await page.selectOption("#spcam", "camera.nest");
    await settle(page);
    assert.equal((await look()).img, false);
    await page.evaluate(() => { const c = window.__panel._hass.callWS; window.__panel._hass.callWS = (m) => (m.type === "sentient/spots/picture" ? Promise.resolve({ usable: true }) : c(m)); });
    await tap(page, "snap");
    await settle(page);
    assert.equal((await look()).img, true);
  } finally { await browser.close(); }
});
