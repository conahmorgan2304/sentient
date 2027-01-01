/* Helpers around the layout editor: a lock, a live 3D view, a picture to trace over (scaled with a ruler) and restore points.
   The lock, the view and the picture belong to this screen only; the restore points are kept by Home Assistant. */
import {preview} from "./sentient-dashboard-house-preview.js";

const LOCK = "sentient-house-editor-lock", VIEW = "sentient-house-editor-3d", TRACE = "sentient-house-trace";
const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key, value) => { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); return true; } catch { return false; } };
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const LONGEST = 1600;   // a phone photo is far bigger than a plan needs

/* `editor` is what the aids may ask of the editor: plan(), floor(), redraw(), open(plan) and middle() in metres. */
export function aids({el, hass, stock, editor, history}) {
  const head = el.querySelector("header");
  head.insertAdjacentHTML("beforeend", `<div class="aids" role="group" aria-label="Edit house layout"><button type="button" class="ghost" data-aid="lock" aria-pressed="false">Lock layout</button><button type="button" class="ghost" data-aid="view" aria-pressed="false">3D view</button><button type="button" class="ghost" data-aid="trace" aria-expanded="false">Trace a picture</button>${history ? `<button type="button" class="ghost" data-aid="restore" aria-expanded="false">Restore points</button>` : ""}</div>`);
  el.insertAdjacentHTML("beforeend", `<div id="e-aid" role="dialog" hidden></div><div id="e-3d" hidden><canvas aria-label="3D view"></canvas><p>Drag to turn</p></div>`);
  const box = el.querySelector("#e-aid"), side = el.querySelector("#e-3d"), canvas = side.querySelector("canvas");
  let locked = read(LOCK) === "1", view = null, open = "", picking = "", points = [], later = 0, gone = false;
  let trace = null;
  try { trace = JSON.parse(read(TRACE) || "null"); } catch { trace = null; }

  const keep = () => { if (!write(TRACE, trace && JSON.stringify(trace))) say("This picture is too big for this browser to remember."); };
  const say = (words) => { const note = box.querySelector("[data-aid-note]"); if (note) note.textContent = words; };
  const press = (name, on) => head.querySelector(`[data-aid=${name}]`)?.setAttribute("aria-pressed", String(on));

  function show3d(on) {
    side.hidden = !on;
    el.classList.toggle("with-3d", on);
    press("view", on);
    write(VIEW, on ? "1" : null);
    if (on && !view) {
      try { view = preview(canvas, hass, stock); } catch { side.querySelector("p").textContent = "This screen can’t draw the 3D view."; }
    }
    if (!on && view) { view.close(); view = null; }
    editor.redraw(true);
  }
  let from = null;
  canvas.addEventListener("pointerdown", (event) => { from = event.clientX; canvas.setPointerCapture(event.pointerId); });
  canvas.addEventListener("pointermove", (event) => { if (from == null || !view) return; view.turn((event.clientX - from) * .01); from = event.clientX; });
  canvas.addEventListener("pointerup", () => { from = null; });

  /* ---------- A picture under the plan ---------- */
  function adopt(image) {
    const k = Math.min(1, LONGEST / Math.max(image.naturalWidth, image.naturalHeight)), small = document.createElement("canvas");
    small.width = Math.max(1, Math.round(image.naturalWidth * k)); small.height = Math.max(1, Math.round(image.naturalHeight * k));
    small.getContext("2d").drawImage(image, 0, 0, small.width, small.height);
    const wide = 10, mpp = wide / small.width, [x, z] = editor.middle();   // ten metres across until the ruler says otherwise
    trace = {url:small.toDataURL("image/jpeg", .8), w:small.width, h:small.height, mpp, x:x - wide / 2, z:z - small.height * mpp / 2, opacity:.6};
    keep(); traceBox(); editor.redraw();
  }
  function load(url) {
    const image = new Image();
    image.onload = () => { if (!gone) adopt(image); };
    image.onerror = () => say("That picture couldn’t be opened.");
    image.src = url;
  }
  const maps = () => Object.values(hass.states || {}).filter((state) => /^(image|camera)\./.test(state.entity_id) && state.attributes?.entity_picture
    && /map/i.test(`${state.entity_id} ${state.attributes.friendly_name || ""}`));
  function traceBox() {
    const found = maps();
    box.innerHTML = `<h3>Trace a picture</h3><p>Put a floor plan, photo or vacuum map under the plan and draw over it. It stays on this screen only.</p>
      <label class="ghost file">Choose a picture<input type="file" accept="image/*" data-aid-file></label>
      ${found.map((state) => `<button type="button" class="ghost" data-aid-map="${esc(state.entity_id)}"><span>Use</span> <span data-no-i18n>${esc(state.attributes.friendly_name || state.entity_id)}</span></button>`).join("")}
      ${trace ? `<div class="row"><button type="button" class="ghost" data-aid-do="ruler" aria-pressed="${picking === "ruler"}">Set the scale with a ruler</button><button type="button" class="ghost" data-aid-do="move" aria-pressed="${picking === "move"}">Move the picture</button><button type="button" class="ghost" data-aid-do="remove">Remove it</button></div>
      <label>See-through<input type="range" min="15" max="100" value="${Math.round(trace.opacity * 100)}" data-aid-opacity></label>
      ${picking === "ruler" && points.length === 2 ? `<label>The real length between the two marks (m)<input data-aid-length inputmode="decimal" value=""></label><button type="button" class="go" data-aid-do="scale">Scale the picture</button>` : ""}` : ""}
      <p data-aid-note role="status">${picking === "ruler" && points.length < 2 ? "Tap both ends of something you know the length of." : picking === "move" ? "Drag on the plan to move the picture." : ""}</p>`;
  }
  function scaleBy(words) {
    const real = Number(String(words).replace(",", ".")), [a, b] = points, drawn = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!(real > .05 && real < 200) || drawn < .01) return say("Type the length in metres.");
    const k = real / drawn;   // about the first mark, which stays where it is
    trace = {...trace, mpp:trace.mpp * k, x:a[0] - (a[0] - trace.x) * k, z:a[1] - (a[1] - trace.z) * k};
    picking = ""; points = []; keep(); traceBox(); editor.redraw();
  }

  /* ---------- Restore points ---------- */
  let kept = [];
  async function restoreBox() {
    box.innerHTML = `<h3>Restore points</h3><p>Each time you save, the layout it replaces is kept here, up to ten of them.</p><p data-aid-note role="status">Loading…</p>`;
    try { kept = (await history())?.points || []; } catch (error) { say(error?.message || "Could not load the restore points."); return; }
    if (gone || open !== "restore") return;
    const when = (at) => new Date(at).toLocaleString(hass.locale?.language, {dateStyle:"medium", timeStyle:"short"});
    box.innerHTML = `<h3>Restore points</h3><p>Each time you save, the layout it replaces is kept here, up to ten of them.</p>
      ${kept.length ? kept.map((point, i) => `<button type="button" class="ghost" data-aid-point="${i}"><span data-no-i18n>${esc(when(point.saved_at))}</span> · <span data-no-i18n>${point.rooms}</span> <span>rooms</span> · <span data-no-i18n>${point.items}</span> <span>items</span></button>`).join("") : "<p>Nothing is kept yet.</p>"}
      <p data-aid-note role="status"></p>`;
  }

  function panel(name) {
    open = open === name ? "" : name;
    picking = ""; points = [];
    box.hidden = !open;
    /* under the buttons that open it, however many lines they take: it never covers them */
    const under = Math.round(head.querySelector(".aids").getBoundingClientRect().bottom - el.getBoundingClientRect().top) + 8;
    box.style.top = `${under}px`; box.style.maxHeight = `calc(100% - ${under + 12}px)`;
    for (const other of ["trace", "restore"]) head.querySelector(`[data-aid=${other}]`)?.setAttribute("aria-expanded", String(open === other));
    if (open === "trace") traceBox();
    else if (open === "restore") void restoreBox();
    editor.redraw();
  }

  head.querySelector(".aids").addEventListener("click", (event) => {
    const name = event.target.closest("button")?.dataset.aid;
    if (name === "lock") { locked = !locked; write(LOCK, locked ? "1" : null); press("lock", locked); el.classList.toggle("locked", locked); }
    else if (name === "view") show3d(side.hidden);
    else if (name) panel(name);
    event.stopPropagation();
  });
  box.addEventListener("click", (event) => {
    event.stopPropagation();
    const button = event.target.closest("button");
    if (!button) return;
    const {aidDo, aidMap, aidPoint} = button.dataset;
    if (aidMap) load(hass.hassUrl ? hass.hassUrl(hass.states[aidMap].attributes.entity_picture) : hass.states[aidMap].attributes.entity_picture);
    else if (aidPoint) { editor.open(kept[+aidPoint].plan); say("Loaded. Check it, then press Save to keep it, or Undo to go back."); }
    else if (aidDo === "ruler" || aidDo === "move") { picking = picking === aidDo ? "" : aidDo; points = []; traceBox(); editor.redraw(); }
    else if (aidDo === "remove") { trace = null; picking = ""; points = []; keep(); traceBox(); editor.redraw(); }
    else if (aidDo === "scale") scaleBy(box.querySelector("[data-aid-length]").value);
  });
  box.addEventListener("change", (event) => {
    event.stopPropagation();
    const file = event.target.matches("[data-aid-file]") && event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => load(reader.result);
    reader.readAsDataURL(file);
  });
  box.addEventListener("input", (event) => {
    if (!event.target.matches("[data-aid-opacity]") || !trace) return;
    trace.opacity = event.target.value / 100; keep(); editor.redraw();
  });

  press("lock", locked); el.classList.toggle("locked", locked);
  if (read(VIEW) === "1") queueMicrotask(() => { if (!gone) show3d(true); });

  return {
    locked:() => locked,
    tracing:() => Boolean(trace),
    /* what lies under the plan, and the ruler over it; X and Y turn metres into the plan's own pixels */
    under(X, Y, s) {
      if (!trace) return "";
      return `<image class="trace" href="${trace.url}" x="${X(trace.x).toFixed(1)}" y="${Y(trace.z).toFixed(1)}" width="${(trace.w * trace.mpp * s).toFixed(1)}" height="${(trace.h * trace.mpp * s).toFixed(1)}" opacity="${trace.opacity}" preserveAspectRatio="none" pointer-events="none"/>`;
    },
    over(X, Y) {
      if (!points.length) return "";
      return `<g class="ruler">${points.length === 2 ? `<path d="M${X(points[0][0])} ${Y(points[0][1])}L${X(points[1][0])} ${Y(points[1][1])}"/>` : ""}${points.map(([x, z]) => `<circle cx="${X(x)}" cy="${Y(z)}" r="6"/>`).join("")}</g>`;
    },
    /* a finger on the plan while marking or moving the picture is ours: returns what a drag then does */
    claim([x, z]) {
      if (!trace || !picking) return null;
      if (picking === "ruler") {
        if (points.length >= 2) points = [];
        points.push([x, z]); traceBox();
        return () => {};
      }
      const start = {x:trace.x, z:trace.z};
      return (dx, dz) => { trace.x = start.x + dx; trace.z = start.z + dz; keep(); };
    },
    /* the plan was drawn: the 3D view follows a moment later, once the finger has stopped */
    drawn() {
      if (!view) return;
      clearTimeout(later);
      later = setTimeout(() => { if (view) view.show(editor.plan(), editor.floor()); }, 200);
    },
    close() { gone = true; clearTimeout(later); view?.close(); view = null; },
  };
}
