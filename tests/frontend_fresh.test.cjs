// An open page after an update: it loads itself again once, only when Sentient's page files changed and nobody is using it.
const {test, before, after} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium} = require("playwright");

const root = resolve(__dirname, "../custom_components/sentient/frontend");
const MINUTE = 60_000;
const fixture = `<!doctype html><meta charset="utf-8"><body><input id="box"><input id="slider" type="range">
<script>
const listeners = [];
const conn = {addEventListener:(kind, fn) => kind === "ready" && listeners.push(fn), sendMessagePromise:async (msg) => {
  const answer = await (await fetch("/ask/" + msg.type)).json();
  if (answer.refused) throw answer;
  return answer;
}};
window.back = () => listeners.forEach((fn) => fn());   // the connection is there again
window.hassConnection = Promise.resolve({conn});
document.querySelector("body").append(Object.assign(document.createElement("home-assistant"), {hass:{
  states:{"assist_satellite.hall":{entity_id:"assist_satellite.hall", state:"idle"}},
  panels:{wall:{component_name:"lovelace"}, config:{component_name:"config"}, custom:{component_name:"custom", config:{_panel_custom:{name:"sentient-panel"}}}},
}}));
</script>
<script src="/sentient_frontend/sentient-shows-card.js"></script>
<script type="module" src="/sentient_frontend/sentient-fresh.js?v=MADE_FOR"></script>
</body>`;

let browser, server, answer, loads, asked, stuck;   // stuck: whatever the page does, it is given its old copy again
before(async () => {
  server = createServer(async (request, response) => {
    const path = new URL(request.url, "http://x").pathname;
    if (path.startsWith("/ask/")) {
      asked.push(path.slice(5));
      response.end(JSON.stringify(answer));
    } else if (path.startsWith("/sentient_frontend/")) {
      response.setHeader("Content-Type", "text/javascript");
      response.end(await fs.readFile(join(root, path.slice(19))));
    } else if (path === "/favicon.ico") response.end();
    else {
      loads++;
      response.setHeader("Content-Type", "text/html");
      response.end(fixture.replace("MADE_FOR", loads > 1 && !stuck ? answer.pages : "old"));
    }
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  browser = await chromium.launch();
});
after(async () => { await browser?.close(); server?.close(); });

const withCard = () => { const el = document.createElement("sentient-shows-card"); el.setConfig({}); document.body.append(el); };
// A page left open at `path`, with one of Sentient's cards on it unless `card` is false.
async function open(path = "/wall/home", {card = true, first = {on:true, pages:"old"}} = {}) {
  answer = first; loads = 0; asked = []; stuck = false;
  const page = await browser.newPage();
  await page.clock.install();
  await page.goto(`http://127.0.0.1:${server.address().port}${path}`);
  if (card) await page.evaluate(withCard);
  await until(() => asked.length === 1);
  return page;
}
const until = async (check) => {
  for (let i = 0; i < 100; i++) { if (await check()) return; await new Promise((done) => setTimeout(done, 50)); }
  assert.fail("it never happened: " + check);
};
const update = async (page, now = {on:true, pages:"new"}) => {
  const before = asked.length;
  answer = now;
  await page.evaluate(() => back());
  await until(() => asked.length > before);
  await page.waitForTimeout(100);
};
const later = async (page, minutes) => {
  for (let i = 0; i < minutes * 2; i++) {   // in steps, so that the answers arrive in between
    await page.clock.runFor(MINUTE / 2);
    await new Promise((done) => setTimeout(done, 40));
  }
};

test("a page left open loads itself again after an update, once", async () => {
  const page = await open();
  await later(page, 3);
  await update(page, {on:true, pages:"old"});   // a restart without an update
  await later(page, 3);
  assert.equal(loads, 1, "it loaded again although nothing had changed");
  await update(page);
  await later(page, 1);
  await until(() => loads === 2);
  assert.deepEqual([...new Set(asked)], ["sentient/pages"]);
  await until(() => page.evaluate(() => [...document.scripts].some((file) => file.src.endsWith("sentient-fresh.js?v=new"))));
  await page.evaluate(withCard);
  await update(page);
  await later(page, 5);
  assert.equal(loads, 2, "it loaded again for the same update");
  await page.close();
});

test("a page that is given its old copy again doesn't go round in circles", async () => {
  const page = await open();
  await page.addInitScript(() => addEventListener("DOMContentLoaded", () => { window.sentientInUse = true; }));
  stuck = true;
  await update(page);
  for (let i = 0; i < 4; i++) await later(page, 4);
  assert.equal(loads, 2);
  await page.close();
});

test("a page opened from the browser's saved copy after an update is put right, and the saved copies go", async () => {
  const page = await open("/wall/home", {first:{on:true, pages:"new"}});   // made for the old files, though Sentient serves the new ones
  await page.evaluate(async () => {
    const keep = async (cache, path, type) => (await caches.open(cache)).put(path, new Response("x", {headers:{"Content-Type":type}}));
    await keep("file-cache", "/sentient_frontend/sentient-panel.js", "text/javascript");
    await keep("file-cache", "/other/page", "text/html; charset=utf-8");
    await keep("file-cache", "/local/picture.png", "image/png");
    await keep("workbox-precache-v2", "/offline.html", "text/html");
  });
  await later(page, 3);
  await until(() => loads === 2);
  const left = await page.evaluate(async () => (await Promise.all((await caches.keys()).map(async (name) => (await (await caches.open(name)).keys()).map((copy) => new URL(copy.url).pathname)))).flat());
  assert.deepEqual(left.sort(), ["/local/picture.png", "/offline.html"]);
  await page.evaluate(withCard);
  await later(page, 5);
  assert.equal(loads, 2);
  await page.close();
});

test("it waits until Sentient is ready after the restart", async () => {
  const page = await open();
  await later(page, 3);
  await update(page, {refused:true});
  await later(page, 1);
  answer = {wait:true};
  await later(page, 1);
  assert.equal(loads, 1);
  answer = {on:true, pages:"new"};
  await later(page, 2);
  await until(() => loads === 2);
  await page.close();
});

test("nobody loses what they were doing", async () => {
  const page = await open();
  await page.mouse.click(300, 300);
  await update(page);
  await later(page, 1.5);
  assert.equal(loads, 1, "somebody touched it a minute and a half ago");
  await page.locator("#box").fill("half a question");
  await later(page, 20);
  assert.equal(loads, 1, "something written and not sent was thrown away");
  await page.locator("#box").fill("");
  await page.locator("#slider").fill("70");   // a light dimmed is done, not something half written
  await page.evaluate(() => { document.querySelector("home-assistant").hass.states["assist_satellite.hall"].state = "listening"; });
  await later(page, 4);
  assert.equal(loads, 1, "a speaker was listening");
  await page.evaluate(() => {
    document.querySelector("home-assistant").hass.states["assist_satellite.hall"].state = "idle";
    const outer = document.createElement("div");   // an editor inside a shadow root, as the real ones are
    outer.id = "editor";
    outer.attachShadow({mode:"open"}).innerHTML = '<div data-editing role="dialog" style="width:200px;height:200px"></div>';
    document.body.append(outer);
  });
  await later(page, 20);
  assert.equal(loads, 1, "an editor was open");
  await page.evaluate(() => {
    document.querySelector("#editor").remove();
    window.keep = (event) => event.preventDefault();
    window.addEventListener("sentient-refresh", keep);
  });
  await later(page, 20);
  assert.equal(loads, 1, "the page said it had unsaved changes");
  await page.evaluate(() => window.removeEventListener("sentient-refresh", keep));
  await later(page, 1);
  await until(() => loads === 2);
  await page.close();
});

test("a pop-up left open holds it back for ten minutes, not for ever", async () => {
  const page = await open();
  await page.evaluate(() => document.body.insertAdjacentHTML("beforeend", '<div role="dialog" style="width:200px;height:200px"></div>'));
  await update(page);
  await later(page, 8);
  assert.equal(loads, 1);
  await later(page, 4);
  await until(() => loads === 2);
  await page.close();
});

test("only Sentient's own pages and dashboards, and never one being edited", async () => {
  for (const [path, options, why] of [
    ["/config/dashboard", {}, "Home Assistant's settings"], ["/wall/home?edit=1", {}, "a dashboard being edited"],
    ["/wall/home", {card:false}, "a page with nothing of Sentient's on it"],
  ]) {
    const page = await open(path, options);
    await update(page);
    await later(page, 15);
    assert.equal(loads, 1, why);
    await page.close();
  }
  const page = await open("/custom");
  await update(page);
  await later(page, 3);
  await until(() => loads === 2);
  await page.close();
});

test("switched off, it leaves pages alone, and switched on again it hasn't missed the update", async () => {
  const page = await open("/wall/home", {first:{on:false, pages:"old"}});
  await update(page, {on:false, pages:"new"});
  await later(page, 15);
  assert.equal(loads, 1);
  await update(page, {on:true, pages:"new"});
  await page.mouse.click(300, 300);
  answer = {on:false, pages:"new"};   // switched off while it was waiting: asked again before it goes
  await later(page, 5);
  assert.equal(loads, 1);
  await update(page);
  await later(page, 3);
  await until(() => loads === 2);
  await page.close();
});
