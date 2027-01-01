// "Show me" (sentient-show.js): the clips and charts beside a spoken answer, on whichever page is open.
const {test, before, after, beforeEach, afterEach} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium} = require("playwright");

const root = resolve(__dirname, "../custom_components/sentient/frontend");
const PICTURE = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPj/HwAEhgH/iZ1k3wAAAABJRU5ErkJggg==", "base64");
const fixture = `<!doctype html><meta charset="utf-8"><body><script>
window.asked = []; window.moves = []; window.push = null;
window.addEventListener("sentient-show-step", (e) => moves.push(e.detail.done ? {done:true, finished:e.detail.finished} : {index:e.detail.index, camera:e.detail.step.camera}));
const conn = {sendMessagePromise:async (m) => { asked.push(m); }, heard:{}, refuse:0,
  addEventListener:(kind, fn) => { conn.heard[kind] = fn; },
  subscribeMessage:async (fn, m, how) => { asked.push(m); window.how = how; if (conn.refuse-- > 0) throw {code:"unknown_command"}; push = fn; return () => {}; }};
window.hassConnection = Promise.resolve({conn});
document.body.append(Object.assign(document.createElement("home-assistant"), {hass:{language:"en", states:{"assist_satellite.hall":{state:"idle"}}}}));
KIOSK
</script><script type="module" src="/sentient_frontend/sentient-show.js"></script></body>`;
const KIOSK = `window.woken = []; window.kioskSatellite = {getDeviceInfo:async () => ({name:"Hallway", uuid:"abc"}),
  screenOn:async () => woken.push("on"), stopScreensaver:async () => woken.push("saver"), setInteractionActive:async (on) => woken.push(on)};`;

let browser, server, page, kiosk, fetched, errors;
before(async () => {
  server = createServer(async (request, response) => {
    const path = new URL(request.url, "http://x").pathname;
    if (path.startsWith("/sentient_frontend/")) {
      response.setHeader("Content-Type", path.endsWith(".json") ? "application/json" : "text/javascript");
      response.end(await fs.readFile(join(root, path.slice(19))));
    } else if (path.startsWith("/api/frigate/")) {
      fetched.push(path);
      if (/gone|clip\.mp4|event_preview/.test(path)) { response.statusCode = 404; response.end(); return; }
      response.setHeader("Content-Type", "image/png"); response.end(PICTURE);
    } else { response.setHeader("Content-Type", "text/html"); response.end(path === "/" ? fixture.replace("KIOSK", kiosk) : ""); }
  }).listen(0);
  browser = await chromium.launch();
});
after(async () => { await browser.close(); server.close(); });
beforeEach(async () => {
  kiosk = ""; fetched = []; errors = [];
  page = await browser.newPage({viewport:{width:1280, height:800}});
  page.on("pageerror", (error) => errors.push(String(error)));
});
afterEach(async () => { await page.close(); assert.deepEqual(errors, []); });

const load = async () => { await page.goto(`http://localhost:${server.address().port}/`); await page.waitForFunction(() => window.push); };
const showing = () => page.evaluate(() => {
  const root = document.querySelector("sentient-show")?.shadowRoot;
  return root && {title:root.querySelector("header b").textContent, text:root.getElementById("text").textContent, media:root.querySelector(".stage").firstElementChild?.tagName,
    src:root.querySelector(".stage img, .stage video")?.getAttribute("src"), on:[...root.querySelectorAll("nav button")].findIndex((b) => b.classList.contains("on"))};
});
const visits = {title:"At the door today", steps:[
  {at:"2026-12-27T09:12:00Z", text:"A driver left a parcel.", event:"one", camera:"camera.door", seconds:0.6},
  {at:"2026-12-27T11:40:00Z", text:"Two children rang.", event:"two", camera:"camera.door", seconds:0.6}]};

test("says which device it is on, and nothing else", async () => {
  kiosk = KIOSK;
  await load();
  assert.deepEqual(await page.evaluate(() => asked[0]), {type:"sentient/show/subscribe", names:["Hallway"], ids:["abc"], wall:true, visible:true});
  assert.equal(await page.evaluate(() => window.sentientInUse), true, "a wall screen loads itself again after an update");
});

test("a page on an ordinary browser isn't a wall screen", async () => {
  await load();
  assert.equal(await page.evaluate(() => window.sentientInUse), undefined, "a phone's page isn't loaded again for this");
  const first = await page.evaluate(() => asked[0]);
  assert.equal(first.wall, false); assert.deepEqual(first.names, []);
});

test("asks again after a restart until Sentient is back, and only once it's there", async () => {
  await page.clock.install();
  await load();
  const asks = () => page.evaluate(() => asked.filter((m) => m.type === "sentient/show/subscribe").length);
  assert.equal(await page.evaluate(() => how?.resubscribe), false, "the connection's own second try gives up when it's refused");
  await page.evaluate(async () => { const {conn} = await hassConnection; push = null; conn.refuse = 3; conn.heard.ready(); });
  assert.equal(await asks(), 2);
  assert.equal(await page.evaluate(() => push), null);
  for (let i = 0; i < 6; i++) await page.clock.runFor(10000);
  assert.equal(await asks(), 5, "refused three times, then taken, then left alone");
  await page.evaluate((show) => push({show}), visits);
  await page.clock.runFor(1000);
  assert.equal((await showing()).title, "At the door today");
});

test("a second reconnection replaces the asking of the first", async () => {
  await page.clock.install();
  await load();
  await page.evaluate(async () => { const {conn} = await hassConnection; asked.length = 0; conn.refuse = 2; conn.heard.ready(); await null; conn.heard.ready(); });
  for (let i = 0; i < 6; i++) await page.clock.runFor(10000);
  assert.equal(await page.evaluate(() => asked.length), 3);
});

test("goes through the visits by itself, tells the page each move, and falls back from a clip to a picture", async () => {
  await load();
  await page.evaluate((show) => push({show}), visits);
  await page.waitForFunction(() => moves.length >= 1);
  assert.equal((await showing()).title, "At the door today");
  await page.waitForFunction(() => document.querySelector("sentient-show").shadowRoot.querySelector(".stage img"));
  assert.match((await showing()).src, /\/(one|two)\/snapshot\.jpg$/);
  assert.ok(fetched.some((p) => p.endsWith("/one/clip.mp4")) && fetched.some((p) => p.endsWith("/one/event_preview.gif")), "the clip and the preview are tried first");
  await page.waitForFunction(() => moves.length >= 2);
  assert.deepEqual(await page.evaluate(() => moves), [{index:0, camera:"camera.door"}, {index:1, camera:"camera.door"}]);
  assert.equal((await showing()).on, 1);
});

test("waits for the speaker to start talking", async () => {
  await load();
  await page.evaluate((show) => push({show:{...show, satellite:"assist_satellite.hall"}}), visits);
  await page.waitForFunction(() => moves.length === 1);
  await page.waitForTimeout(1500);
  assert.equal(await page.evaluate(() => moves.length), 1, "it stays on the first one until the reply is heard");
  await page.evaluate(() => { document.querySelector("home-assistant").hass.states["assist_satellite.hall"].state = "responding"; });
  await page.waitForFunction(() => moves.length === 2);
});

test("a touch hands it over: it stops moving on by itself", async () => {
  await load();
  await page.evaluate((show) => push({show}), {...visits, steps:visits.steps.map((s) => ({...s, seconds:1.5}))});
  await page.waitForFunction(() => moves.length === 1);
  await page.locator("sentient-show .stage").click();
  await page.waitForTimeout(2000);
  assert.equal(await page.evaluate(() => moves.length), 1);
  await page.locator("sentient-show nav button").nth(1).click();
  assert.equal((await showing()).text, "Two children rang.");
});

test("closes by its button, another page opening, Sentient, and Escape, and says so once", async () => {
  await load();
  for (const how of [() => page.locator("sentient-show #close").click(), () => page.evaluate(() => window.dispatchEvent(new Event("location-changed"))),
    () => page.evaluate(() => push({close:true})), () => page.keyboard.press("Escape")]) {
    await page.evaluate((show) => { moves.length = 0; push({show}); }, visits);
    await page.waitForFunction(() => document.querySelector("sentient-show"));
    await how();
    assert.equal(await page.locator("sentient-show").count(), 0);
    assert.deepEqual((await page.evaluate(() => moves)).filter((m) => m.done), [{done:true, finished:false}]);
  }
});

test("wakes a kiosk first and lets its screensaver back afterwards", async () => {
  kiosk = KIOSK;
  await load();
  await page.evaluate((show) => push({show}), visits);
  await page.waitForFunction(() => document.querySelector("sentient-show"));
  assert.deepEqual(await page.evaluate(() => woken), ["on", "saver", true]);
  await page.evaluate(() => sentientShow.close());
  assert.equal(await page.evaluate(() => woken.at(-1)), false);
});

test("a new show replaces the old one", async () => {
  await load();
  await page.evaluate((show) => push({show}), visits);
  await page.waitForFunction(() => document.querySelector("sentient-show"));
  await page.evaluate((show) => push({show:{...show, title:"Newer"}}), visits);
  await page.waitForFunction(() => document.querySelector("sentient-show")?.shadowRoot.querySelector("header b").textContent === "Newer");
  assert.equal(await page.locator("sentient-show").count(), 1);
});

test("a touch anywhere tells Sentient that the screen is in use", async () => {
  await load();
  await page.mouse.click(400, 400); await page.mouse.click(400, 400);
  assert.deepEqual(await page.evaluate(() => asked.filter((m) => m.type.endsWith("seen"))), [{type:"sentient/show/seen", visible:true, touch:true}]);
});

const cold = {title:"Bedroom, last night", steps:[{text:"It fell from 19.4° to 15.2°.", mark:{t:"2026-12-27T05:40:00Z", v:15.2}, seconds:9}, {text:"The window was open.", lane:0, seconds:9}],
  chart:{start:"2026-12-26T18:00:00Z", end:"2026-12-27T07:00:00Z", unit:"°C",
    lines:[{name:"Bedroom", kind:"room", points:[["2026-12-26T18:00:00Z", 19], ["2026-12-26T23:10:00Z", 19.4], ["2026-12-27T02:00:00Z", 17], ["2026-12-27T05:40:00Z", 15.2]]},
      {name:"Outside", kind:"outside", points:[["2026-12-26T18:00:00Z", 6], ["2026-12-27T03:00:00Z", 2]]}],
    lanes:[{name:"<b>Bedroom window</b>", kind:"open", state:"open", spans:[["2026-12-26T23:05:00Z", null]]}, {name:"Heating", kind:"heat", state:"on", spans:[["2026-12-26T18:00:00Z", "2026-12-26T22:30:00Z"]]}]}};

test("draws the temperatures with what was open under them, and a touch reads a moment off it", async () => {
  await load();
  await page.evaluate((show) => push({show}), cold);
  await page.waitForFunction(() => document.querySelector("sentient-show")?.shadowRoot.querySelector("svg"));
  const drawn = await page.evaluate(() => { const r = document.querySelector("sentient-show").shadowRoot, svg = r.querySelector("svg"); return {
    lines:r.querySelectorAll(".line").length, bars:r.querySelectorAll(".bar").length, mark:r.querySelector(".mark text").textContent, injected:r.querySelectorAll("svg b").length,
    inside:[...svg.querySelectorAll("text")].every((t) => { const a = t.getBoundingClientRect(), b = r.querySelector(".stage").getBoundingClientRect(); return a.left >= b.left && a.right <= b.right && a.top >= b.top && a.bottom <= b.bottom; })}; });
  assert.deepEqual(drawn, {lines:2, bars:2, mark:drawn.mark, injected:0, inside:true});
  assert.match(drawn.mark, /^15\.2°C/);
  const box = await page.locator("sentient-show .stage svg").boundingBox();
  await page.mouse.click(box.x + box.width * 0.95, box.y + box.height / 2);
  const read = await page.evaluate(() => document.querySelector("sentient-show").shadowRoot.getElementById("probe").textContent);
  assert.match(read, /Bedroom 15\.2°C/); assert.match(read, /Bedroom window<\/b> open/); assert.doesNotMatch(read, /Heating/);
});

test("fits a phone and a tablet either way up", async () => {
  for (const [width, height] of [[390, 844], [844, 390], [1280, 800], [800, 1280]]) {
    await page.setViewportSize({width, height});
    await load();
    for (const show of [visits, cold]) {
      await page.evaluate((s) => push({show:s}), {...show, steps:show.steps.map((s) => ({...s, seconds:9}))});
      await page.waitForFunction((title) => document.querySelector("sentient-show")?.shadowRoot.querySelector("header b").textContent === title, show.title);
      const out = await page.evaluate(() => [...document.querySelector("sentient-show").shadowRoot.querySelectorAll("header, .stage, .words, #close")].filter((n) => { const b = n.getBoundingClientRect(); return b.left < 0 || b.top < 0 || b.right > innerWidth || b.bottom > innerHeight || b.height < 20; }).map((n) => n.className || n.id || n.tagName));
      assert.deepEqual(out, [], `${width}x${height}`);
    }
  }
});


test("a server close while a private answer is touch-held stops it without touching the live feed", async () => {
  kiosk = KIOSK;
  const clip = await fs.readFile(join(__dirname, "fixtures/clip.mp4"));
  await page.route("**/private-recording.mp4", (route) => route.fulfill({contentType:"video/mp4", body:clip}));
  await page.route("**/independent-live.mp4", (route) => route.fulfill({contentType:"video/mp4", body:clip}));
  await load();
  await page.evaluate(async () => {
    const live = Object.assign(document.createElement("video"), {id:"independent-live", src:"/independent-live.mp4", muted:true, loop:true});
    document.body.append(live);
    await live.play();
    push({show:{title:"Previous visit", steps:[{text:"A private recorded visit", clip:"/private-recording.mp4", seconds:60}]}});
  });
  await page.waitForFunction(() => {
    const clip = document.querySelector("sentient-show")?.shadowRoot.querySelector(".stage video");
    return clip?.readyState >= 2 && !clip.paused;
  });
  await page.locator("sentient-show .stage").click();  // kept open for manual exploration
  await page.evaluate(() => {
    window.privateVideo = document.querySelector("sentient-show").shadowRoot.querySelector(".stage video");
    push({close:true});  // same message dispatched by Forget Recent and guest mode
  });
  assert.equal(await page.locator("sentient-show").count(), 0);
  const state = await page.evaluate(() => ({
    showing: sentientShow.showing, stopped: privateVideo.paused, source: privateVideo.getAttribute("src"),
    live: !document.getElementById("independent-live").paused, kioskReleased: woken.at(-1) === false,
  }));
  assert.deepEqual(state, {showing:null, stopped:true, source:null, live:true, kioskReleased:true});
  await page.waitForTimeout(200);
  assert.equal(await page.locator("sentient-show").count(), 0);
});

test("a server close during tablet wake never builds a forgotten show", async () => {
  kiosk = KIOSK + `window.kioskSatellite.screenOn = () => new Promise((done) => { window.finishWake = done; });`;
  await load();
  await page.evaluate((show) => push({show}), visits);
  await page.waitForFunction(() => window.finishWake);
  await page.evaluate(() => { push({close:true}); finishWake(); });
  await page.waitForTimeout(200);
  assert.equal(await page.locator("sentient-show").count(), 0);
  assert.equal(await page.evaluate(() => sentientShow.showing), null);
  assert.equal(await page.evaluate(() => woken.at(-1)), false);
  assert.deepEqual(fetched, []);
});

test("somewhere to go is passed to the page as it is, and nothing covers the screen", async () => {
  await load();
  await page.evaluate(() => {
    window.found = [];
    window.addEventListener("sentient-find", (event) => found.push(event.detail));
    push({find:{entity:"vacuum.robbie", room:"Hallway"}});
  });
  assert.deepEqual(await page.evaluate(() => found), [{entity:"vacuum.robbie", room:"Hallway"}]);
  assert.equal(await page.locator("sentient-show").count(), 0);
});
