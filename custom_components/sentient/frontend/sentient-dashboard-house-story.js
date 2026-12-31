/* "Why?" on the house view, and the story of your day it plays back.
 *
 * Both come from what Sentient has on record: what it saw, what it did about it and why. Nothing here works anything out: a
 * moment with no reason on record says so. The clips are Frigate's own, played here; the voice is the house's own, played by
 * this screen, so nothing is said in another room.
 */
const list = (value) => Array.isArray(value) ? value : [];
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);
const own = (text) => `<span data-no-i18n>${esc(text)}</span>`;   // the house's own words: never translated here
const line = (text) => `<span>${esc(text)}</span>`;

/* ---------- Where somebody walked ---------- */
/* A point so far along the way (0 to 1). */
export function partWay(way, u) {
  const legs = way.slice(1).map((p, i) => Math.hypot(p[0] - way[i][0], p[1] - way[i][1])), all = legs.reduce((sum, leg) => sum + leg, 0);
  let left = Math.max(0, Math.min(1, u)) * all;
  for (let i = 0; i < legs.length; i++) {
    if (left <= legs[i] || i === legs.length - 1) { const k = legs[i] ? Math.min(1, left / legs[i]) : 0; return [0, 1].map((j) => way[i][j] + (way[i + 1][j] - way[i][j]) * k); }
    left -= legs[i];
  }
  return way[0];
}

/* Is this point inside the shape? For what a camera can see of the ground. */
export const within = ([x, z], shape) => shape.reduce((yes, [a, b], i) => {
  const [c, d] = shape[(i + 1) % shape.length];
  return b > z !== d > z && x < (c - a) * (z - b) / (d - b) + a ? !yes : yes;
}, false);

/* ---------- A clip ---------- */
/* Its picture at once, the clip as soon as it plays, and whatever Frigate still has when it doesn't. gone: nothing was kept. */
export function film(event, address, gone) {
  const box = document.createElement("div"), base = address(`/api/frigate/notifications/${encodeURIComponent(event)}/`), video = document.createElement("video"), still = new Image();
  box.className = "film"; box.dataset.event = event;
  Object.assign(video, {muted:true, loop:true, autoplay:true, playsInline:true, src:base + "clip.mp4"});
  video.setAttribute("muted", ""); video.setAttribute("playsinline", "");
  still.alt = "";
  const kinds = ["snapshot.jpg", "thumbnail.jpg"];
  let moving = false;
  still.onerror = () => { const next = kinds.shift(); if (next) still.src = base + next; else { still.remove(); if (!moving && !video.isConnected) gone?.(); } };
  still.src = base + kinds.shift();
  video.onplaying = () => { moving = true; box.classList.add("moving"); };
  video.onerror = () => { box.classList.remove("moving"); video.remove(); if (!still.isConnected) gone?.(); else { kinds.unshift("snapshot.jpg"); still.src = base + "event_preview.gif"; } };
  box.append(still, video);
  box.rest = (still) => still ? video.pause() : void video.play().catch(() => {});   // the same clip is up somewhere else
  box.stop = () => { video.onerror = still.onerror = null; video.pause(); video.removeAttribute("src"); video.load(); box.remove(); };
  return box;
}

/* ---------- Why? ---------- */
const DID = {said:"It said", held:"It kept this to itself", quiet:"It kept quiet", phoned:"It told your phones"};
export function whySays({title, loading, failed, row, live}, clockAt) {
  const part = (name, html) => html ? `<section><h3>${name}</h3>${html}</section>` : "";
  let body = "";
  if (loading) body = `<p class="none">Looking at the records</p>`;
  else if (failed) body = `<p class="none">${esc(failed)}</p>`;
  else {
    const did = list(row.did).map((one) => `<p>${line(DID[one.kind] || DID.quiet)}${one.text ? ` ${own(`“${one.text}”`)}` : ""}${one.note || one.where ? `<small>${esc(one.note || one.where)}</small>` : ""}</p>`).join("");
    const saw = row.saw ? `<p data-no-i18n>${esc(row.saw)}</p>` : "", opened = list(row.opened).map((name) => `<p>${own(name)} <span>opened</span></p>`).join("");
    const about = saw || opened || did || row.why;
    body = (row.event ? `<div class="slot" data-film="${esc(row.event)}"></div>` : "") + `<div class="facts">` + part("What it saw", saw + opened) + part("What it did", did)
      + part("Why", row.why ? `<p>${esc(row.why)}</p>` : about ? `<p class="none">No reason was written down.</p>` : "")
      + part("What changed it", row.by ? `<p>${line(row.by)}${row.changed ? ` ${own(`(${row.changed})`)}` : ""}</p>` : "")
      + (about || row.by ? "" : `<p class="none">Nothing is on record about this in the last while.</p>`)
      + (list(row.uses).length ? part("What uses it", `<p data-no-i18n>${esc(row.uses.join(", "))}</p>`) : about || row.by ? "" : `<p class="none">Nothing in Sentient listens to it, so it never speaks about it.</p>`) + "</div>";
  }
  return `<header><h2>${title ? own(title) : line("Why?")}</h2>${row?.at ? `<time data-no-i18n>${clockAt(row.at)}</time>` : ""}</header><div class="body">${body}</div>`
    + `<div class="chips">${live && row?.camera ? `<button type="button" class="pill" data-camera="${esc(row.camera)}">Live camera</button>` : ""}<button type="button" class="pill" data-why-over>Close</button></div>`;
}

/* ---------- The story of your day ---------- */
const INTRO = 3.2, PATIENCE = 8, LEAST = 4.5, WITH_FILM = 7, MOST = 40;   // seconds
/* How long somebody needs to read a line, and to see its clip. */
export const lasts = (text, filmed) => Math.max(filmed ? WITH_FILM : LEAST, Math.min(16, 1.8 + String(text || "").split(/\s+/).filter(Boolean).length * .36));
const PERIODS = {out:"While you were out", today:"Today", night:"Last night", yesterday:"Yesterday"};
export const periodName = (row) => PERIODS[row?.kind] || PERIODS.today;

/* Plays the moments one after another. kit: ask (a call to Home Assistant), address (a path on it), show (a moment, or null for
   the first and last pages) and changed (something to draw again). The page's own clock drives it. */
export function createStory({ask, address, show, changed}) {
  let told = null, turn = 0, audio = null;
  const lines = new Map();   // what has been asked for in the house's voice, by its words
  const voice = (text) => {
    if (!lines.has(text)) lines.set(text, ask({type:"sentient/house/voice", text}).then((row) => row?.url || null, () => null));
    return lines.get(text);
  };
  const hush = () => { if (audio) { audio.onended = audio.onerror = null; audio.pause(); audio.removeAttribute("src"); audio = null; } if (told) told.speaking = false; };
  async function speak(text) {
    hush();
    const mine = told, at = told.i;
    mine.speaking = true;
    const url = await voice(text);
    if (told !== mine || mine.i !== at || !mine.sound || mine.paused) return;
    if (!url) { mine.speaking = false; mine.voiceless = true; return changed(); }
    const player = audio = new Audio(address(url));
    const over = () => { if (audio === player) { audio = null; mine.speaking = false; changed(); } };
    player.onended = player.onerror = over;
    player.play().then(changed, () => { over(); if (told === mine && mine.i === at) { mine.sound = false; changed(); } });   // the browser wants a tap first: the words are on the screen
  }
  function go(i) {
    if (!told || told.loading) return;
    hush();
    told.i = Math.max(-1, Math.min(told.moments.length, i));
    told.u = 0;
    const m = told.moments[told.i];
    told.least = m ? lasts(m.say, m.event) : INTRO;
    show(m || null);
    if (m && told.sound && !told.paused) {
      speak(m.say);
      const next = told.moments[told.i + 1];
      if (next) voice(next.say);
    }
    changed();
  }
  const api = {
    get now() { return told; },
    get speaking() { return Boolean(audio && told?.speaking); },
    async open(period) {
      hush();
      const mine = ++turn, before = told;
      told = {loading:true, i:-1, u:0, least:INTRO, periods:before?.periods || [], period:period || "", moments:[], counts:{}, sound:before ? before.sound : null, paused:false};
      show(null); changed();
      const request = {type:"sentient/house/story", ...(period && {period})};
      try {
        const row = await ask(request);
        if (mine !== turn) return;
        Object.assign(told, {loading:false, periods:list(row.periods), period:row.period, counts:row.counts || {}, moments:list(row.moments), more:row.more || 0, ready:!list(row.moments).length});
        told.sound ??= !row.quiet;   // the house is asleep: it starts silent
      } catch (error) {
        if (mine !== turn) return;
        Object.assign(told, {loading:false, failed:error?.message || "That didn’t work.", ready:true});
      }
      changed();
      if (!told.moments.length) return;
      if (told.sound) voice(told.moments[0].say);
      try {   // the same moments, better told. Until that comes, or if it never does, the recorded words are used
        const row = await ask({...request, period:told.period, words:true});
        if (mine !== turn) return;
        const refreshed = list(row.moments);
        const same = (one, m) => one.at === m.at && one.kind === m.kind && one.event === m.event
          && one.camera === m.camera && one.saw === m.saw && one.why === m.why
          && ["did", "entities", "opened", "walk"].every((key) => JSON.stringify(one[key]) === JSON.stringify(m[key]));
        // Forget Recent or a permission change can complete BETWEEN the two
        // calls. A successful fresh reply may still omit a formerly visible
        // record. Never leave that old card, prefetched voice or counts in
        // playback merely because no AI wording was returned.
        if ((row.period && row.period !== told.period) || told.moments.some((m) => !refreshed.some((one) => same(one, m)))) {
          hush(); lines.clear(); show(null);
          Object.assign(told, {i:-1, u:0, least:INTRO, periods:list(row.periods), period:row.period || told.period,
            counts:row.counts || {}, moments:refreshed, more:row.more || 0, ready:true});
          if (told.sound && refreshed[0]) voice(refreshed[0].say);
          changed();
          return;
        }
        if (row.periods) told.periods = list(row.periods);
        if (row.counts) told.counts = row.counts;
        if (row.more !== undefined) told.more = row.more;
        if (row.worded) for (const [i, m] of told.moments.entries()) {
          if (i <= told.i) continue;
          const exact = refreshed.find((one) => same(one, m));
          if (exact) m.say = exact.say || m.say;
        }
      } catch (error) {
        if (mine === turn && ["stale_story", "guests", "unauthorized", "not_enabled"].includes(error?.code)) {
          hush(); lines.clear(); show(null);
          Object.assign(told, {i:-1, periods:[], moments:[], counts:{}, more:0, failed:error.message, ready:true});
          changed();
        }
      }
      if (mine === turn) told.ready = true;
    },
    tick(dt) {
      if (!told || told.loading || told.paused || told.i >= told.moments.length) return;
      told.u += dt;
      if (told.i < 0) { if (told.moments.length && told.u > INTRO && (told.ready || told.u > PATIENCE)) go(0); return; }
      if (told.u >= told.least && (!told.speaking || told.u > MOST)) go(told.i + 1);
    },
    go,
    step(by) { if (told) { told.paused = false; go(told.i + by); } },
    pause(to = !told?.paused) {
      if (!told || told.paused === to) return;
      told.paused = to;
      if (to) audio?.pause(); else if (audio) audio.play().catch(hush); else if (told.sound && told.moments[told.i] && told.u < 1) speak(told.moments[told.i].say);
      changed();
    },
    sound() {
      if (!told) return;
      told.sound = !told.sound;
      if (!told.sound) hush(); else if (told.moments[told.i] && !told.paused) speak(told.moments[told.i].say);
      changed();
    },
    close() { hush(); turn++; told = null; lines.clear(); },
  };
  return api;
}

const COUNTS = [["visitors", "Visitors"], ["openings", "Doors opened"], ["spoken", "Times it spoke"], ["quiet", "Times it kept quiet"]];
/* The words and the buttons under it. at: the time of a moment as the house writes it. */
export function storySays(told, {clockAt, picture, where, why}) {
  const m = told.moments[told.i], ended = !told.loading && told.i >= told.moments.length && told.moments.length > 0;
  const button = (key, name, icon, more = "") => `<button type="button" class="round" data-tell="${key}" aria-label="${name}"${more}>${picture(icon)}</button>`;
  const over = `<button type="button" class="pill" data-tell="close">Close</button>`;
  if (told.loading) return `<p class="caption">Looking back through the records</p><div class="keys">${over}</div>`;
  if (!m) {
    const pick = told.periods.map((row) => `<button type="button" class="pill${row.id === told.period ? " on" : ""}" data-tell-of="${esc(row.id)}" aria-pressed="${row.id === told.period}">${row.name ? `${own(row.name)}: ` : ""}${line(periodName(row))}</button>`).join("");
    const some = COUNTS.filter(([key]) => told.counts[key]), sums = some.length ? `<ul class="sums">${some.map(([key, name]) => `<li><b data-no-i18n>${told.counts[key]}</b>${line(name)}</li>`).join("")}</ul>` : "";
    return (told.failed ? `<p class="caption">${esc(told.failed)}</p>` : told.moments.length ? sums || `<p class="caption">${line(ended ? "That’s everything." : "Here is what happened.")}</p>` : `<p class="caption">Nothing worth telling happened.</p>${sums}`)
      + `<div class="keys">${ended ? `<button type="button" class="pill go" data-tell="again">Play it again</button>` : ""}${pick}${over}</div>`;
  }
  return `<p class="when"><b data-no-i18n>${clockAt(m.at)}</b>${where ? own(where) : ""}</p><p class="caption" data-no-i18n>${esc(m.say)}</p>
    <div class="marks" aria-hidden="true">${told.moments.map((one, i) => `<button type="button" tabindex="-1" class="${i < told.i ? "was" : i === told.i ? "on" : ""} ${esc(one.kind)}" data-tell-to="${i}"></button>`).join("")}</div>
    <div class="keys">${button("back", "Previous", "previous")}${button("pause", told.paused ? "Play" : "Pause", told.paused ? "play" : "pause")}${button("next", "Next", "following")}${told.voiceless ? "" : button("sound", "Sound", told.sound ? "speaking" : "hush", ` aria-pressed="${told.sound}"`)}${why ? `<button type="button" class="pill" data-tell="why">Why?</button>` : ""}${over}</div>`;
}
