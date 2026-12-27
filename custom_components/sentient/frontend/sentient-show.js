/* "Show me": puts what Sentient is telling you on this screen. Ships with Sentient and loads with every Home
   Assistant page, so it works over any dashboard.

   A show is {title, steps, chart?, satellite?, corner?, say?}. Each step is a piece of the answer with something to see:
     text     what is being said            at      when it happened (ISO)
     event    a Frigate event id: its clip, else its moving preview, else its still picture
     clip / picture                         a ready-made address instead
     chart    {start, end, unit, lines, lanes}; without one, the show's own chart. mark {t, v} and lane pick a part out
     camera, room                           for a page that wants to turn to the place
     seconds  how long it stays; otherwise as long as the words take to say

   Sentient sends shows to the nearest screen (showme.py). Another page can open its own:
     window.sentientShow.open(show), .close(), .next(), .prev(), .go(index)
   With show.say, a function (step, index) that returns a promise, it moves on when the promise settles; with a
   satellite, when that speaker starts talking. Every move fires "sentient-show-step" on window with {show, index, step},
   and the end fires it with {show, done: true, finished}. corner: true keeps it small over the page.
   A touch hands the show over: it no longer moves on by itself. */
(() => {
  if (window.sentientShow) return;
  const SECOND = 1000, AFTER = 15 * SECOND, TOUCHED = 90 * SECOND, WAKE = 4 * SECOND;
  const home = () => document.querySelector("home-assistant")?.hass;
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;"})[c]);
  const locale = () => { const l = home()?.locale?.language || home()?.language || "en"; return /^en(-|$)/i.test(l) ? "en-GB" : l; };
  const clock = (at) => { const d = new Date(at); return isNaN(d) ? "" : d.toLocaleTimeString(locale(), {hour:"2-digit", minute:"2-digit"}); };
  const when = (at) => {
    const d = new Date(at), now = new Date();
    if (isNaN(d)) return "";
    return d.toDateString() === now.toDateString() ? clock(at) : `${d.toLocaleDateString(locale(), {weekday:"short"})} ${clock(at)}`;
  };
  const spoken = (text) => 0.6 + String(text || "").split(/\s+/).filter(Boolean).length / 2.6;   // seconds
  const media = (step) => {
    if (!step) return [];
    const base = step.event && `/api/frigate/notifications/${encodeURIComponent(step.event)}/`;
    return [step.clip && ["video", step.clip], base && !step.clip && ["video", base + "clip.mp4"], base && ["img", base + "event_preview.gif"],
      step.picture && ["img", step.picture], base && ["img", base + "snapshot.jpg"], base && ["img", base + "thumbnail.jpg"]].filter(Boolean);
  };

  let host = null, root = null, show = null, index = -1, turn = 0, own = false, timer = null, kiosk = false, drawn = null, ahead = null;
  const $ = (id) => root.getElementById(id);
  const tell = (detail) => window.dispatchEvent(new CustomEvent("sentient-show-step", {detail:{show, ...detail}}));

  // ----- the screen itself ---------------------------------------------------------------------------------------
  const quick = (promise, ms = WAKE) => Promise.race([Promise.resolve(promise).catch(() => null), pause(ms)]);
  async function wake() {
    const app = window.kioskSatellite, fully = window.fully;
    if (app?.screenOn) {
      kiosk = true;
      await quick(Promise.all([app.screenOn(), app.stopScreensaver?.(), app.setInteractionActive?.(true, "media")]));
    } else if (fully?.turnScreenOn) try { fully.turnScreenOn(); fully.stopScreensaver?.(); } catch { /* an older version */ }
    // a tablet that was asleep draws a few frames a second at first: a clip started then is a slideshow
    const until = Date.now() + WAKE;
    let last = performance.now(), good = 0;
    while (good < 4 && Date.now() < until && !document.hidden) {
      const now = await Promise.race([new Promise(requestAnimationFrame), pause(500).then(() => performance.now())]);
      good = now - last < 60 ? good + 1 : 0;
      last = now;
    }
  }
  /** Which device this is: only what the kiosk app or browser_mod says. Nothing about the person or the page. */
  async function who() {
    const out = {names:[], ids:[], wall:false};
    const info = window.kioskSatellite?.getDeviceInfo && await quick(window.kioskSatellite.getDeviceInfo());
    if (info) { out.wall = true; out.names.push(info.name); out.ids.push(info.uuid); }
    if (window.fully?.getDeviceName) try { out.wall = true; out.names.push(window.fully.getDeviceName()); out.ids.push(window.fully.getDeviceId?.()); } catch { /* an older version */ }
    let browser = window.browser_mod?.browserID;
    try { browser ||= localStorage.getItem("browser_mod-browser-id"); } catch { /* no storage */ }
    if (browser) out.ids.push(String(browser).replace(/^"|"$/g, ""));
    for (const key of ["names", "ids"]) out[key] = out[key].filter((v) => typeof v === "string" && v).map((v) => v.slice(0, 100));
    return out;
  }

  // ----- charts --------------------------------------------------------------------------------------------------
  const stamp = (t) => typeof t === "number" ? t : Date.parse(t);
  const nice = (low, high, most = 4) => {
    const step = [0.5, 1, 2, 5, 10, 20, 50, 100].find((s) => (high - low) / s <= most) || Math.ceil((high - low) / most), out = [];
    for (let v = Math.ceil(low / step) * step; v <= high + 1e-9; v += step) out.push(Math.round(v * 10) / 10);
    return out;
  };
  function hours(a, b) {
    const span = (b - a) / 3600000, step = span > 72 ? 24 : [0.25, 0.5, 1, 2, 3, 4, 6, 12].find((s) => span / s <= 7) || 24, out = [];
    const d = new Date(a);
    if (step === 24) d.setHours(24, 0, 0, 0); else if (step < 1) d.setMinutes(0, 0, 0); else d.setHours(0, 0, 0, 0);
    for (; d.getTime() <= b; step === 24 ? d.setDate(d.getDate() + 1) : step < 1 ? d.setMinutes(d.getMinutes() + step * 60) : d.setHours(d.getHours() + step))
      if (d.getTime() >= a) out.push([d.getTime(), step === 24 ? d.toLocaleDateString(locale(), {weekday:"short"}) : clock(d)]);
    return out;
  }
  /** The room's line, with outside in a band of its own under it: on one scale a cold night flattens the room. */
  function chart(data, W, H, step) {
    const a = stamp(data.start), b = stamp(data.end), lines = (data.lines || []).filter((l) => l.points?.length), lanes = data.lanes || [];
    const small = W < 560, left = lines.length ? 52 : 4, right = lines.length ? 20 : 4, unit = data.unit || "", foot = 26, top = 24;
    const lane = Math.min(lines.length ? 46 : 84, Math.max(34, (H - 60) / Math.max(1, lanes.length + (lines.length ? 4 : 0))));
    const plots = Math.max(80, H - foot - lanes.length * lane - top - 8);
    const start = lines.length ? top + plots + 8 : Math.max(8, (H - foot - lanes.length * lane) / 2), base = lanes.length || !lines.length ? start + lanes.length * lane : H - foot;
    const x = (t) => left + (Math.min(b, Math.max(a, stamp(t))) - a) / (b - a) * (W - left - right);
    const inside = lines.filter((l) => l.kind !== "outside"), outside = lines.filter((l) => l.kind === "outside");
    const groups = [inside, outside].filter((g) => g.length), gap = groups.length > 1 ? 30 : 0;
    let from = top, main = null;
    const panels = groups.map((group, n) => {
      const high = (plots - gap) * (groups.length === 1 ? 1 : n ? 0.28 : 0.72), y0 = from, all = group.flatMap((l) => l.points.map((p) => p[1]));
      from += high + gap;
      let least = Math.min(...all), most = Math.max(...all);
      const room = Math.max(0.5, (most - least) * 0.12); least -= room; most += room;
      const y = (v) => y0 + high - (v - least) / (most - least) * high;
      main ||= {y, group};
      const grid = nice(least, most, high < 90 ? 2 : 4).map((v) => `<line class="grid" x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}"/><text x="${left - 8}" y="${y(v) + 4}" text-anchor="end">${v}${esc(unit.replace(/[CF]$/, ""))}</text>`).join("");
      // held readings: a sensor reports when it changes, so the line is flat until the next one
      const path = (points) => points.map(([t, v], i) => `${i ? `H${x(t).toFixed(1)}V` : `M${x(t).toFixed(1)},`}${y(v).toFixed(1)}`).join("") + `H${x(b).toFixed(1)}`;
      return grid + group.map((l, i) => `<path class="line ${esc(l.kind)}" pathLength="1" d="${path(l.points)}"/>
        <g transform="translate(${left + i * (small ? 120 : 170)},${y0 - 12})"><line class="key ${esc(l.kind)}" x2="18"/><text class="ink" x="25" y="4">${esc(l.name)}</text></g>`).join("");
    }).join("");
    let edge = -1e9;
    const ticks = hours(a, b).map(([t, word]) => {
      const at = x(t);
      if (at - edge < (small ? 48 : 60) || at < left + 12 || at > W - right - 16) return "";
      edge = at;
      return `<line class="grid" x1="${at}" x2="${at}" y1="${lines.length ? top : start}" y2="${base}"/><text x="${at}" y="${base + 18}" text-anchor="middle">${esc(word)}</text>`;
    }).join("");
    const bars = lanes.map((l, i) => {
      const h = lane > 60 ? 30 : 14, y0 = start + (i + 1) * lane - h;
      const spans = l.spans.map(([s, e]) => { const at = x(s); return `<rect class="bar ${esc(l.kind)}" x="${at.toFixed(1)}" y="${y0}" width="${Math.max(3, x(e ?? b) - at).toFixed(1)}" height="${h}" rx="3"/>`; }).join("");
      return `<g class="lane${step.lane === i ? " on" : step.lane === undefined ? "" : " off"}"><rect class="track" x="${left}" y="${y0}" width="${W - left - right}" height="${h}" rx="3"/>${spans}
        <text class="ink name" x="${left}" y="${y0 - 6}">${esc(l.name)}${l.note ? ` <tspan class="note" dx="6">${esc(l.note)}</tspan>` : ""}</text></g>`;
    }).join("");
    let mark = "";
    if (step.mark && main) {
      const at = x(step.mark.t), up = main.y(step.mark.v), values = main.group[0].points.map((p) => p[1]), end = at > W * 0.7;
      const low = step.mark.v < (Math.min(...values) + Math.max(...values)) / 2;   // a low is labelled under the line, a high over it
      mark = `<g class="mark"><line x1="${at}" x2="${at}" y1="${top}" y2="${base}"/><circle cx="${at}" cy="${up}" r="6"/>
        <text class="ink" x="${at + (end ? -12 : 12)}" y="${Math.max(top + 14, up + (low ? 24 : -14))}" text-anchor="${end ? "end" : "start"}">${esc(step.mark.v)}${esc(unit)} · ${esc(clock(stamp(step.mark.t)))}</text></g>`;
    }
    return {a, b, left, right, top:lines.length ? top : 0, base, lines, lanes, unit, W,
      svg:`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(step.text || show?.title || "")}">${ticks}${panels}${bars}${mark}<g id="probe"></g></svg>`};
  }
  function probe(event) {
    if (!drawn || !$("probe")) return;
    const box = $("stage").querySelector("svg").getBoundingClientRect(), at = (event.clientX - box.left) * drawn.W / box.width;
    if (at < drawn.left || at > drawn.W - drawn.right) { $("probe").innerHTML = ""; return; }
    const t = drawn.a + (at - drawn.left) / (drawn.W - drawn.left - drawn.right) * (drawn.b - drawn.a);
    const rows = drawn.lines.map((l) => { const p = l.points.findLast(([from]) => stamp(from) <= t); return p && [l.name, `${p[1]}${drawn.unit}`]; }).filter(Boolean);
    for (const l of drawn.lanes) if (l.spans.some(([from, to]) => stamp(from) <= t && t <= (to ? stamp(to) : drawn.b))) rows.push([l.name, l.state || ""]);
    const wide = 24 + 8 * Math.max(clock(t).length, ...rows.map((r) => `${r[0]} ${r[1]}`.length)), flip = at + wide + 14 > drawn.W;
    $("probe").innerHTML = `<line x1="${at}" x2="${at}" y1="${drawn.top}" y2="${drawn.base}"/><g transform="translate(${flip ? at - wide - 10 : at + 10},${drawn.top})"><rect width="${wide}" height="${26 + rows.length * 18}" rx="8"/>
      <text x="12" y="18">${esc(clock(t))}</text>${rows.map((r, i) => `<text class="ink" x="12" y="${36 + i * 18}">${esc(r[0])} <tspan class="value">${esc(r[1])}</tspan></text>`).join("")}</g>`;
  }

  // ----- what is on the stage ------------------------------------------------------------------------------------
  function element(kind, url) {
    const node = document.createElement(kind);
    if (kind === "video") Object.assign(node, {muted:true, playsInline:true, preload:"auto"});
    node.src = url;
    return node;
  }
  /** Shows the first of these that this screen can play. */
  function stage(step, seconds) {
    drawn = null;
    const box = $("stage"), mine = turn, data = step.chart || (media(step).length ? null : show.chart);
    if (data) {
      box.className = "stage chart";
      const edges = getComputedStyle(box);
      drawn = chart(data, Math.max(240, box.clientWidth - 2 * parseFloat(edges.paddingLeft)), Math.max(150, box.clientHeight - 2 * parseFloat(edges.paddingTop)), step);
      const again = box.dataset.chart === String(show.steps.indexOf(step.chart ? step : null)) && box.querySelector("svg");
      box.innerHTML = drawn.svg;
      if (again) box.querySelector("svg").classList.add("still");
      box.dataset.chart = String(show.steps.indexOf(step.chart ? step : null));
      return;
    }
    box.className = "stage"; delete box.dataset.chart;
    const choices = media(step), last = box.firstElementChild;
    if (!choices.length) { box.innerHTML = '<ha-icon class="nothing" icon="mdi:message-text-outline"></ha-icon>'; return; }
    const attempt = (i) => {
      if (mine !== turn || !host) return;
      if (!choices[i]) { box.innerHTML = '<ha-icon class="nothing" icon="mdi:image-off-outline"></ha-icon>'; return; }
      const [kind, url] = choices[i], node = ahead?.url === url ? ahead.node : element(kind, url);
      let failed = false, late = null;
      const next = () => { if (failed) return; failed = true; clearTimeout(late); attempt(i + 1); };
      const use = () => {
        if (failed || node.isConnected || mine !== turn || !host) return;
        clearTimeout(late);
        box.replaceChildren(node);
        if (kind !== "video") return;
        node.loop = index === show.steps.length - 1 || own;
        if (seconds && Number.isFinite(node.duration)) node.playbackRate = Math.min(2, Math.max(1, node.duration / seconds));   // fit a long clip to the words
        node.play()?.catch(() => { if (node.error) next(); });
      };
      node.onerror = next;
      if (node.error) next();   // it failed while it was being fetched ahead of time
      else if (kind === "video") {
        node.oncanplay = use;
        late = setTimeout(next, 6 * SECOND);
        if (node.readyState >= 3) use();
      } else if (node.complete && node.naturalWidth) use(); else node.onload = use;
    };
    if (last && last.tagName === "VIDEO") last.pause();
    if (!last || last.tagName !== "VIDEO" && last.tagName !== "IMG") box.innerHTML = '<i class="wait"></i>';
    attempt(0);
  }
  function rail() {
    $("rail").className = show.steps.some((step) => step.at || step.event || step.picture) ? "" : "pips";
    $("rail").innerHTML = show.steps.length < 2 ? "" : show.steps.map((step, i) => {
      const still = step.event ? `/api/frigate/notifications/${encodeURIComponent(step.event)}/thumbnail.jpg` : step.picture;
      return `<button data-go="${i}" aria-label="${esc([when(step.at), step.text].filter(Boolean).join(" "))}">${still ? `<img alt="" src="${esc(still)}">` : ""}<span>${esc(step.at ? when(step.at) : i + 1)}</span></button>`;
    }).join("");
  }
  function build() {
    host = document.createElement("sentient-show");
    host.setAttribute("popover", "manual");
    root = host.attachShadow({mode:"open"});
    root.innerHTML = `<style>${CSS}</style><section class="${show.corner ? "corner" : "full"}" role="dialog" aria-label="${esc(show.title)}">
      <header><i class="live"></i><b>${esc(show.title)}</b><button id="close" aria-label="Close" title="Close">✕</button></header>
      <div class="stage" id="stage"></div>
      <div class="words"><u id="at"></u><p id="text" aria-live="polite"></p></div><nav id="rail"></nav></section>`;
    document.body.append(host);
    try { host.showPopover(); } catch { host.removeAttribute("popover"); }   // above a dialog that's open, where the browser can
    root.addEventListener("click", (event) => {
      const button = event.composedPath().find((node) => node.tagName === "BUTTON");
      if (button?.id === "close") close(); else if (button?.dataset.go) take(+button.dataset.go);
    });
    root.addEventListener("error", (event) => { if ($("rail").contains(event.target)) event.target.remove(); }, true);   // a picture that has gone
    root.addEventListener("pointerdown", (event) => { if ($("stage").contains(event.target)) { take(); probe(event); } });
    root.addEventListener("pointermove", probe);
    import("./sentient-i18n.js").then((m) => { if (host) m.attach(root, home()); }, () => {});
  }
  const closeLater = (ms) => { clearTimeout(timer); timer = setTimeout(() => close(true), ms); };

  // ----- moving through it ---------------------------------------------------------------------------------------
  function put(i, seconds) {
    turn += 1; index = i;
    const step = show.steps[i];
    $("at").textContent = step.at ? when(step.at) : "";
    $("text").textContent = step.text || "";
    for (const button of $("rail").children) button.classList.toggle("on", +button.dataset.go === i);
    $("rail").children[i]?.scrollIntoView({block:"nearest", inline:"center"});
    stage(step, seconds);
    ahead = null;
    const coming = media(show.steps[i + 1])[0];
    if (coming) ahead = {url:coming[1], node:element(...coming)};
    tell({index, step});
  }
  /** Someone touched it: it stays where they put it. */
  function take(i) {
    own = true;
    if (i !== undefined && show.steps[i]) put(i);
    closeLater(TOUCHED);
  }
  const talking = (id) => home()?.states?.[id]?.state === "responding";
  async function run(mine) {
    if (show.satellite) {
      const until = Date.now() + (show.wait || 12) * SECOND;
      while (mine === show && !own && !talking(show.satellite) && Date.now() < until) await pause(150);
    }
    for (let i = 0; mine === show && !own && i < show.steps.length; i++) {
      const step = show.steps[i], seconds = step.seconds || Math.max(step.event || step.clip ? 5 : 3, spoken(step.text));
      if (index !== i) put(i, seconds);
      const waits = [pause(seconds * SECOND)];
      if (mine.say) waits.push(Promise.resolve().then(() => mine.say(step, i)).catch(() => {}));
      await Promise.all(waits);
    }
    if (mine !== show || own) return;
    const speaking = Date.now() + 60 * SECOND;
    while (mine === show && !own && show.satellite && talking(show.satellite) && Date.now() < speaking) await pause(300);
    if (mine === show && !own) closeLater(AFTER);
  }
  async function open(what) {
    if (!what?.steps?.length) return false;
    if (show) close();
    const mine = show = {...what, steps:what.steps.slice(0, 40)};
    own = false; index = -1; turn += 1;
    await wake();
    if (mine !== show) return false;   // closed, or something newer, while the screen woke up
    build(); rail(); put(0);
    run(mine);
    return true;
  }
  function close(finished = false) {
    if (!show) return;
    clearTimeout(timer);
    const was = show;
    if (host) {
      const clip = $("stage").querySelector("video");
      if (clip) { clip.pause(); clip.removeAttribute("src"); clip.load(); }
      host.remove();
    }
    ahead = host = root = drawn = null; turn += 1;
    if (kiosk) { kiosk = false; quick(window.kioskSatellite?.setInteractionActive?.(false, "media")); }
    show = null;
    tell({show:was, done:true, finished});
  }
  window.sentientShow = {open, close:() => close(), next:() => show && host && take(Math.min(index + 1, show.steps.length - 1)),
    prev:() => show && host && take(Math.max(0, index - 1)), go:(i) => show && host && take(i), get showing() { return show; }};

  // an alert or a person opening another page always wins; an update waits until it's over
  window.addEventListener("location-changed", () => { if (show && !show.corner) close(); });
  window.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
  window.addEventListener("sentient-refresh", (event) => { if (show) event.preventDefault(); });
  window.addEventListener("resize", () => { if (host && drawn) stage(show.steps[index]); });

  // ----- Sentient ------------------------------------------------------------------------------------------------
  let touched = 0;
  (async () => {
    for (let i = 0; i < 60 && !window.hassConnection; i++) await pause(SECOND);
    const conn = (await window.hassConnection)?.conn;
    if (!conn?.subscribeMessage) return;
    const screen = await who();
    const seen = () => conn.sendMessagePromise({type:"sentient/show/seen", visible:!document.hidden}).catch(() => {});
    // subscribes again by itself after a restart; an older Sentient, or none, just refuses
    await conn.subscribeMessage((message) => { if (message.show) open(message.show); else if (message.close) close(); },
      {type:"sentient/show/subscribe", ...screen, visible:!document.hidden});
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("pointerdown", () => { if (Date.now() - touched > 20 * SECOND) { touched = Date.now(); seen(); } }, {capture:true, passive:true});
  })().catch(() => {});

  const CSS = `
:host{all:initial;position:fixed;inset:0;width:auto;height:auto;margin:0;padding:0;border:0;background:none;z-index:2147483000;display:block;overflow:visible;
  font-family:var(--ha-font-family-body,Roboto,system-ui,sans-serif);color:#e6f7fb;pointer-events:none}
section{pointer-events:auto;box-sizing:border-box;display:flex;flex-direction:column;gap:12px;background:radial-gradient(ellipse at 50% 0,rgba(0,229,255,.09),transparent 60%),#070d17;animation:in .28s ease-out}
.full{position:absolute;inset:0;padding:max(18px,env(safe-area-inset-top)) max(24px,env(safe-area-inset-right)) max(16px,env(safe-area-inset-bottom)) max(24px,env(safe-area-inset-left))}
.corner{position:absolute;right:20px;bottom:20px;width:min(44vw,640px);height:min(56vh,520px);padding:14px;border:1px solid rgba(0,229,255,.4);border-radius:18px;box-shadow:0 0 34px rgba(0,0,0,.6),0 0 20px rgba(0,229,255,.16)}
header{display:flex;align-items:center;gap:12px;flex:none}
header b{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:21px;font-weight:500}
.live{width:9px;height:9px;flex:none;border-radius:50%;background:#00e5ff;box-shadow:0 0 10px #00e5ff;animation:beat 1.8s ease-in-out infinite}
button{all:unset;box-sizing:border-box;cursor:pointer;-webkit-tap-highlight-color:transparent}
button:focus-visible{outline:2px solid #00e5ff;outline-offset:2px}
#close{width:48px;height:48px;flex:none;display:grid;place-items:center;border-radius:50%;border:1px solid rgba(0,229,255,.3);color:#a9dfea;font-size:17px}
.stage{flex:1;min-height:0;position:relative;display:grid;place-items:center;overflow:hidden;border-radius:16px;border:1px solid rgba(0,229,255,.24);background:#02060c}
.stage.chart{background:#0a121e;padding:14px;box-sizing:border-box}
.stage video,.stage img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;animation:in .25s}
.nothing{--mdc-icon-size:64px;color:rgba(0,229,255,.35)}
.wait{width:34px;height:34px;border-radius:50%;border:2px solid rgba(0,229,255,.2);border-top-color:#00e5ff;animation:turn 1s linear infinite}
.words{flex:none;display:flex;align-items:baseline;gap:18px;min-height:64px}
.words u{flex:none;text-decoration:none;font-size:26px;font-weight:300;color:#5fe6f7;font-variant-numeric:tabular-nums} .words u:empty{display:none}
.words p{margin:0;font-size:25px;line-height:1.3;overflow-wrap:anywhere}
nav{flex:none;display:flex;gap:10px;overflow-x:auto;scrollbar-width:none} nav:empty{display:none}
nav button{position:relative;flex:none;min-width:72px;height:62px;display:grid;place-items:end start;border-radius:10px;overflow:hidden;border:1px solid rgba(0,229,255,.2);background:#0b1624;opacity:.62;transition:opacity .2s}
nav button.on{opacity:1;border-color:#00e5ff;box-shadow:0 0 12px rgba(0,229,255,.3)}
nav img{height:60px;min-width:72px;max-width:120px;object-fit:cover;grid-area:1/1} nav span{grid-area:1/1;z-index:1;padding:3px 7px;font-size:13px;color:#fff;background:rgba(2,8,14,.72);border-radius:0 8px 0 0}
.pips{justify-content:center;gap:4px} .pips button,.pips button.on{min-width:44px;height:36px;border:0;background:none;box-shadow:none;place-items:center;opacity:1} .pips span{padding:0;width:30px;height:4px;border-radius:2px;font-size:0;background:rgba(0,229,255,.25)} .pips .on span{background:#00e5ff}
.corner header b{font-size:16px} .corner #close{width:40px;height:40px} .corner .words{min-height:44px;gap:12px} .corner .words u,.corner .words p{font-size:16px} .corner nav{display:none}
svg{display:block;max-width:100%;max-height:100%} svg text{font:13px var(--ha-font-family-body,Roboto,system-ui,sans-serif);fill:#8fb0bb} svg .ink{fill:#e0f1f5;font-size:14px} svg .note{fill:#9fc0ca} svg .value{font-weight:700}
.grid{stroke:rgba(143,190,205,.14);stroke-width:1}
.line,.key{fill:none;stroke-width:2.5;stroke-linejoin:round;stroke:#1a9fc0} .line.outside,.key.outside{stroke:#7f93a0;stroke-width:2;stroke-dasharray:none;opacity:.9}
.line{stroke-dasharray:1;stroke-dashoffset:0;animation:draw 1.4s ease-out} .still .line{animation:none}
.track{fill:rgba(143,190,205,.07)} .bar{fill:#1a9fc0} .bar.heat{fill:#d95f43} .bar.open{fill:#8a75e6}
.lane{transition:opacity .3s} .lane.off{opacity:.38} .lane .name{paint-order:stroke;stroke:#0a121e;stroke-width:4px}
.mark line,#probe line{stroke:rgba(224,241,245,.5);stroke-width:1} .mark line{stroke-dasharray:3 4} .mark circle{fill:#5fe6f7;stroke:#0a121e;stroke-width:2} .mark .ink{font-size:17px;paint-order:stroke;stroke:#0a121e;stroke-width:4px}
#probe rect{fill:#122033;stroke:rgba(0,229,255,.3)}
@keyframes in{from{opacity:0}} @keyframes beat{50%{opacity:.35}} @keyframes turn{to{transform:rotate(1turn)}} @keyframes draw{from{stroke-dashoffset:1}}
@media (max-width:640px){.words{flex-direction:column;gap:2px}.words p{font-size:19px}.words u{font-size:17px}.corner{left:10px;right:10px;bottom:10px;width:auto}}
@media (max-height:480px){.full{gap:8px;padding-top:8px;padding-bottom:8px}nav button,nav img{height:44px}.words{min-height:0}.words p{font-size:18px}.words u{font-size:18px}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}`;
})();
