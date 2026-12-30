// The Sentient Dashboard on an upright phone, and the readings and labels that didn't fit or couldn't be read.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium} = require("playwright");
const {fixture} = require("./fixtures/dashboard_home.cjs");

const root = resolve(__dirname, "../custom_components/sentient/frontend");

async function withDashboard(viewport, work) {
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") return res.writeHead(200, {"content-type":"text/html"}).end(fixture);
    if (!/^\/sentient_frontend\/[\w./-]+$/.test(path) || path.includes("..")) return res.writeHead(404).end();
    try {
      const body = await fs.readFile(join(root, path.slice("/sentient_frontend/".length)));
      res.writeHead(200, {"content-type":path.endsWith(".json") ? "application/json" : "text/javascript"}).end(body);
    } catch { res.writeHead(404).end(); }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  let browser;
  try {
    browser = await chromium.launch({args:["--no-sandbox","--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"]});
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    // These tests are about layout. Drawing the 3D centre in software leaves a slow runner a frame every second or so,
    // which starves clicks until they time out, so it isn't loaded here; frontend_dashboard.test.cjs tests it.
    await page.route("**/sentient-dashboard-holo.js*", (route) => route.abort());
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    await page.evaluate(() => connectHome());
    await page.waitForFunction(() => window.card?._popups && card.shadowRoot.querySelector(".att"));
    await work(page);
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    server.close();
  }
}

test("an upright phone gets a page that scrolls, at a size that can be read", async () => {
  await withDashboard({width:390, height:844}, async (page) => {
    const layout = await page.evaluate(() => {
      const $ = (selector) => [...card.shadowRoot.querySelectorAll(selector)].map((el) => el.getBoundingClientRect());
      const stage = card._stage, own = stage.getBoundingClientRect(), shown = (selector) => $(selector)[0];
      const overlap = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
      const parts = [shown(".core"), shown(".status"), ...$(".tile"), ...$(".rail .pane")];
      return {
        width:Math.round(own.width), scrolls:stage.scrollHeight > stage.clientHeight * 1.5, sideways:stage.scrollWidth > stage.clientWidth,
        inside:parts.every((r) => r.left >= -1 && r.right <= innerWidth + 1),
        overlaps:parts.slice(1).filter((a, i) => parts.slice(1).some((b, j) => j > i && overlap(a, b))).length,
        columns:new Set($(".tile").map((r) => Math.round(r.left))).size, tile:Math.round($(".tile")[0].width),
        buttons:$(":is(.navs, .dock) button:not([hidden])").every((r) => r.width >= 44 && r.height >= 44),
      };
    });
    assert.deepEqual(layout, {width:390, scrolls:true, sideways:false, inside:true, overlaps:0, columns:2, tile:layout.tile, buttons:true});
    assert.ok(layout.tile > 160, `tiles are ${layout.tile}px wide`);
    const small = await page.evaluate(() => {
      const zoom = parseFloat(card._stage.style.getPropertyValue("--scale"));
      return [...card.shadowRoot.querySelectorAll(".stage *")].filter((el) => el.checkVisibility() && !el.closest("svg")
        && [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) && el.offsetWidth * zoom > 0 && getComputedStyle(el).visibility === "visible"
        && el.getBoundingClientRect().height < 9).map((el) => `${el.className} ${el.textContent.trim()}`);
    });
    assert.deepEqual(small, []);
  });
});

test("on a phone the views and quick controls stay in reach, and a pop-up closes back to the same place", async () => {
  await withDashboard({width:390, height:844}, async (page) => {
    const fixed = () => page.evaluate(() => [".top", ".dock"].map((s) => Math.round(card.shadowRoot.querySelector(s).getBoundingClientRect().top)));
    const start = await fixed();
    await page.evaluate(() => { card._stage.scrollTop = 260; });
    assert.deepEqual(await fixed(), start);
    const was = await page.evaluate(() => card._stage.scrollTop);
    await page.locator('[data-group="lights"]').click();
    const box = await page.evaluate(() => {
      const drawer = card.shadowRoot.querySelector(".drawer").getBoundingClientRect(), stage = card._stage.getBoundingClientRect();
      return drawer.top >= stage.top && drawer.bottom <= stage.bottom && drawer.width > innerWidth * .9;
    });
    assert.equal(box, true);
    await page.getByRole("button", {name:"Close", exact:true}).click();
    assert.equal(await page.evaluate(() => card._stage.scrollTop), was);
    // a view opens at its top, with the live pictures above its panels and nothing over the quick controls
    await page.locator('.navs [data-page="cameras"]').click();
    await page.waitForFunction(() => card.shadowRoot.querySelector(".deep-page .pane"));
    const vision = await page.evaluate(() => {
      const box = (s) => card.shadowRoot.querySelector(s).getBoundingClientRect(), dock = box(".dock");
      return {top:card._stage.scrollTop, order:box(".camera-deck").bottom <= box(".deep-page").top,
        dock:card.shadowRoot.elementFromPoint(dock.left + dock.width / 2, dock.top + dock.height / 2).closest(".dock") !== null, players:card._streams.size};
    });
    assert.deepEqual(vision, {top:0, order:true, dock:true, players:3});
    // turned on its side or moved to a tablet, it is the ordinary picture again
    await page.setViewportSize({width:1280, height:820});
    await page.waitForFunction(() => !card._stage.classList.contains("phone") && !card._stage.classList.contains("portrait"));
  });
});

test("tablet labels fit: the caption clears the tiles, several thermostats show their range, camera names can be read", async () => {
  await withDashboard({width:1280, height:768}, async (page) => {
    await page.waitForFunction(() => /living room/i.test(card.shadowRoot.querySelector(".status small").textContent));
    const found = await page.evaluate(() => {
      const q = (s) => card.shadowRoot.querySelector(s), box = (s) => q(s).getBoundingClientRect();
      const label = q(".status small"), caption = label.getBoundingClientRect();
      const wide = label.textContent;
      label.textContent = "A room with a very long name indeed, upstairs at the back";
      const long = label.getBoundingClientRect();
      const clear = ["devices", "kitchen"].map((id) => box(`[data-group="${id}"]`)).every((tile) => long.right <= tile.left || long.left >= tile.right || long.bottom <= tile.top || long.top >= tile.bottom);
      label.textContent = wide;
      const name = getComputedStyle(q(".camera-frame button"));
      return {caption:wide, clear, height:caption.height > 0, climate:q('[data-group="climate"] output').textContent, health:q('[data-group="ai"] small').textContent, name:[name.color, name.backgroundColor]};
    });
    assert.deepEqual(found, {caption:"Living Room", clear:true, height:true, climate:"18.4–20.1°", health:"1 health issue", name:["rgb(212, 238, 255)", "rgb(13, 32, 43)"]});
  });
});

test("upright tablets draw the lines at full sharpness and the weather chart keeps its first time", async () => {
  await withDashboard({width:800, height:1280}, async (page) => {
    const wires = await page.evaluate(() => { const c = card.shadowRoot.querySelector(".wires"), r = c.getBoundingClientRect(); return [c.width / r.width, c.height / r.height]; });
    for (const density of wires) assert.ok(Math.abs(density - 1) < .02, `${wires}`);
    await page.locator('.navs [data-page="weather"]').click();
    await page.waitForFunction(() => card.shadowRoot.querySelector(".chart .fst"));
    const cut = await page.evaluate(() => {
      const chart = card.shadowRoot.querySelector(".chart").getBoundingClientRect();
      return [...card.shadowRoot.querySelectorAll(".chart text")].filter((t) => t.getBoundingClientRect().left < chart.left - .5).map((t) => t.textContent);
    });
    assert.deepEqual(cut, []);
  });
});

test("a short landscape phone keeps the orb, views and quick controls at a usable scale", async () => {
  await withDashboard({width:844,height:390}, async (page) => {
    const layout = await page.evaluate(() => {
      const {shadowRoot, _stage} = card;
      const nav = shadowRoot.querySelector(".navs"), dock = shadowRoot.querySelector(".dock");
      const box = el => el.getBoundingClientRect();
      const core = box(shadowRoot.querySelector(".core"));
      const tile = box(shadowRoot.querySelector(".tile"));
      return {
        width:Math.round(box(_stage).width),
        scrolls:_stage.scrollHeight > _stage.clientHeight,
        sideways:_stage.scrollWidth > _stage.clientWidth,
        orbAndTile:core.right < tile.left && Math.max(core.bottom,tile.bottom) <= box(dock).top,
        buttons:[...nav.querySelectorAll("button:not([hidden])"), ...dock.querySelectorAll("button:not([hidden])")]
          .every(el => box(el).height >= 44 && box(el).width >= 44 && box(el).bottom <= innerHeight),
      };
    });
    assert.deepEqual(layout, {width:844,scrolls:true,sideways:false,orbAndTile:true,buttons:true});
    await page.locator('.navs [data-page="weather"]').click();
    await page.locator(".deep-page .chart").first().waitFor();
    await page.locator('.navs [data-page="home"]').click();
    await page.locator('[data-group="lights"]').click();
    await page.getByRole("button", {name:"Close", exact:true}).click();
    await page.setViewportSize({width:1280,height:768});
    await page.waitForFunction(() => !card._stage.classList.contains("phone"));
  });
});
