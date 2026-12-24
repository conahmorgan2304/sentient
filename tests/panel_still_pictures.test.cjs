// Camera spots on a camera with live video only (issue #515): shows the frame the server took, never the black stand-in.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { openPage, settle, tap } = require("./panel_harness.cjs");

const state = (id, name) => ({ entity_id: id, state: "streaming", attributes: { friendly_name: name, entity_picture: `/api/camera_proxy/${id}?token=x` } });
const PIC = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
const fixture = {
  answers: [{ request: { type: "sentient/spots" }, result: { spots: [{ name: "the drive", camera: "camera.nest", box: [0.1, 0.1, 0.5, 0.5] }] } }],
  entities: { "camera.nest": { entity_id: "camera.nest", platform: "nest" } },
  states: { "camera.nest": state("camera.nest", "Nest"), "camera.gate": state("camera.gate", "Gate") },
};

test("a live-video-only camera shows its live frame, says so while waiting and when there is none", async () => {
  const browser = await chromium.launch();
  try {
    const { page } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const p = window.__panel, body = document.createElement("div"), ask = p._hass.callWS;
      window.__asked = [];
      p._hass.callWS = (m) => (m.type === "sentient/spots/picture" ? new Promise((done) => window.__asked.push({ camera: m.camera, done })) : ask(m));
      body.id = "body"; p.shadowRoot.querySelector("#body")?.remove(); p.shadowRoot.appendChild(body);
      p._editorOpen = () => true; p._drawSide = () => {}; p._group = "spots"; p._cam = "camera.nest";
      return p._loadSpots();
    });
    const answer = async (result) => { await page.evaluate((r) => window.__asked.at(-1).done(r), result); await settle(page); };
    const look = () => page.evaluate(() => {
      const r = window.__panel.shadowRoot, off = (a) => r.querySelector(`[data-act="${a}"]`).disabled;
      return { text: r.querySelector("#snap .nostill")?.textContent.trim() || "", img: r.querySelector("#snap img")?.getAttribute("src") || "",
        boxes: r.querySelectorAll("#snap .box").length, off: [off("spdraw"), off("spfind")], drawing: !!window.__panel._drawing,
        listed: r.querySelectorAll("input.alias").length, asked: window.__asked.length };
    });
    await settle(page);
    assert.deepEqual(await look(), { text: "Getting a picture from the live video…", img: "", boxes: 0, off: [true, true], drawing: false, listed: 1, asked: 1 });
    await answer({ usable: true, picture: PIC });
    assert.deepEqual(await look(), { text: "", img: PIC, boxes: 1, off: [false, false], drawing: false, listed: 1, asked: 1 });
    // a new picture keeps the last one up until it arrives, and a failure stops the drawing
    await tap(page, "spdraw");
    await tap(page, "snap");
    assert.deepEqual([(await look()).img, (await look()).drawing, (await look()).asked], [PIC, true, 2]);
    await answer({ usable: false, picture: null });
    const none = await look();
    assert.match(none.text, /^This camera only gives live video, and no picture/);
    assert.deepEqual([none.img, none.off, none.drawing, none.asked], ["", [true, true], false, 2]);
    await tap(page, "snap");
    await answer({ usable: true, picture: PIC });
    assert.equal((await look()).img, PIC);
    // any other camera shows its own picture at once
    await page.selectOption("#spcam", "camera.gate");
    await settle(page);
    assert.match((await look()).img, /^\/api\/camera_proxy\/camera\.gate/);
    await answer({ usable: true, picture: null });
    assert.match((await look()).img, /^\/api\/camera_proxy\/camera\.gate/);
    assert.deepEqual((await look()).off, [false, false]);
  } finally { await browser.close(); }
});
