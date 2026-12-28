/* Keeps an open page up to date: ships with Sentient and loads with every Home Assistant page.

   A browser runs the code it loaded when the page was opened, so a wall tablet that is never closed went on running
   the old pages after an update. Home Assistant's service worker, where the browser has one, also opens a page from
   its saved copies first, so even a page opened after the update can be the old one. The address of this file carries
   the fingerprint of the page files the page was made for; when a page opens, and when Home Assistant is back after a
   restart, Sentient is asked for the fingerprint of the files there are now. If the two differ, the page loads itself
   again without the saved copies, once, but only a page that shows something of Sentient's or is on a wall screen (it
   shows answers there: sentient-show.js), and only when nobody is using it:
   - nothing touched, typed or scrolled for two minutes, or ten with a pop-up open, and no speaker in a conversation;
   - on Sentient's own pages or a dashboard that isn't being edited, never in Home Assistant's settings;
   - never over something typed or changed and not saved: an open editor is marked data-editing, and a page with
     changes of its own refuses the "sentient-refresh" event.
   Settings > This page switches it off; Sentient is asked again just before every reload. */
(() => {
  if (window.sentientFresh) return;
  window.sentientFresh = true;
  const SECOND = 1000, ALONE = 120 * SECOND, POPUP = 600 * SECOND, TRIES = 40, DONE = "sentient-refreshed", FILES = "/sentient_frontend/";
  const started = new URL(import.meta.url).searchParams.get("v");
  const home = () => document.querySelector("home-assistant")?.hass;
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
  let touched = Date.now(), asking = 0, waiting = null, connection = null;
  const typed = new Set();
  for (const kind of ["pointerdown", "keydown", "wheel", "touchstart", "input"])
    window.addEventListener(kind, (event) => {
      touched = Date.now();
      const field = event.composedPath()[0];
      if (kind === "input" && field.matches?.('textarea, [contenteditable], input:not([type="range"], [type="checkbox"], [type="radio"], [type="color"])')) typed.add(field);
    }, { capture: true, passive: true });

  // something written and not sent yet; a field that has been emptied, or has gone, no longer counts
  const writing = () => {
    for (const field of typed) if (!field.isConnected || !String(field.value ?? field.textContent).trim()) typed.delete(field);
    return typed.size > 0;
  };
  const showing = (node) => { const box = node.getBoundingClientRect(); return box.width > 0 && box.height > 0; };
  const open = (what, root = document) => [...root.querySelectorAll("*")].some((node) =>
    (node.matches(what) && showing(node)) || (node.shadowRoot && open(what, node.shadowRoot)));
  const ours = (hass) => {
    const panel = hass.panels?.[location.pathname.split("/")[1]];
    if (panel?.component_name === "lovelace") return new URLSearchParams(location.search).get("edit") !== "1";
    return String(panel?.config?._panel_custom?.name || "").startsWith("sentient-");
  };
  const free = () => {
    const hass = home(), alone = Date.now() - touched;
    if (!hass || !window.sentientInUse || alone < ALONE || !ours(hass) || writing()) return false;
    if (Object.values(hass.states || {}).some((s) => s.entity_id.startsWith("assist_satellite.") && ["listening", "processing", "responding"].includes(s.state))) return false;
    if (open("[data-editing]") || (alone < POPUP && open('dialog[open], [role="dialog"], [role="alertdialog"]'))) return false;
    return window.dispatchEvent(new CustomEvent("sentient-refresh", { cancelable: true }));
  };

  // what Sentient says about its page files now, or nothing when it doesn't answer or a newer question took over
  async function ask() {
    const turn = ++asking;
    for (let i = 0; i < TRIES && turn === asking; i++) {
      const answer = await connection.sendMessagePromise({ type: "sentient/pages" }).catch(() => null);   // not there yet, just after a restart
      if (answer && !answer.wait) return answer;
      await pause(30 * SECOND);
    }
    return null;
  }
  // the copies the service worker keeps of Sentient's files, and of the pages that name them by their old addresses
  async function forget() {
    for (const name of (await caches.keys()).filter((kept) => !kept.includes("precache"))) {
      const cache = await caches.open(name);
      for (const copy of await cache.keys()) {
        const kind = (await cache.match(copy))?.headers.get("Content-Type") || "";
        if (new URL(copy.url).pathname.startsWith(FILES) || kind.includes("text/html")) await cache.delete(copy);
      }
    }
  }
  async function check() {
    const now = await ask();
    if (!now) return;
    clearInterval(waiting);
    if (!now.on || now.pages === started) return;
    waiting = setInterval(async () => {
      if (!free()) return;
      clearInterval(waiting);
      const again = await ask();   // it may have been switched off, or updated again, since
      if (!again?.on || again.pages === started) return;
      if (!free()) return check();
      try {
        if (sessionStorage.getItem(DONE) === again.pages) return;   // once for each update, whatever happens
        sessionStorage.setItem(DONE, again.pages);
      } catch { return; }
      if (window.caches) await forget().catch(() => {});
      location.reload();
    }, 15 * SECOND);
  }
  (async () => {
    for (let i = 0; i < 60 && !window.hassConnection; i++) await pause(SECOND);
    connection = (await window.hassConnection)?.conn;
    if (!connection || !started) return;
    connection.addEventListener("ready", check);
    check();
  })().catch(() => {});
})();
