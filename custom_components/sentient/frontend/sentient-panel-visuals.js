/* The moving parts of Sentient's sidebar page: the living core on Overview and the memory map on Mind.
   Loaded with import() when one of them is first shown, so the page itself opens without waiting for it.
   Both draw only while they're on screen, and hold still when the device asks for less movement. */

const FRAME = 33;  // about 30 pictures a second: smooth, and half the work of a full-rate canvas
const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// Calls draw(time) about 30 times a second while the element is on screen and the page is in front.
function whileVisible(element, draw) {
  let raf = 0, last = 0, seen = false, ended = false;
  const tick = (time) => {
    raf = 0;
    if (ended || !seen || document.hidden) return;
    if (time - last >= FRAME - 2) { last = time; if (draw(time) === false) return; }
    raf = requestAnimationFrame(tick);
  };
  const wake = () => { if (!raf && !ended && seen && !document.hidden) raf = requestAnimationFrame(tick); };
  const watcher = new IntersectionObserver((entries) => { seen = entries.at(-1).isIntersecting; wake(); });
  watcher.observe(element);
  document.addEventListener("visibilitychange", wake);
  return { wake, stop() { ended = true; cancelAnimationFrame(raf); watcher.disconnect(); document.removeEventListener("visibilitychange", wake); } };
}

/* The same core as the Sentient Dashboard, without its rings (the page draws the day around it instead).
   Returns null when the device can't draw it, so the page keeps its picture. */
export async function createCore(host, mode) {
  if (!window.SentientDashboardHolo) await import("./sentient-dashboard-holo.js");
  const api = window.SentientDashboardHolo;
  const library = await api.load();
  if (!host.isConnected) return null;
  const canvas = document.createElement("canvas");
  canvas.setAttribute("aria-hidden", "true");
  const holo = api.create(library, canvas, 420, 420);
  holo.coreOnly();
  host.appendChild(canvas);
  host.classList.add("live");
  let frames = 0;
  const end = () => { loop.stop(); holo.dispose(); canvas.remove(); host.classList.remove("live"); };
  const loop = whileVisible(host, () => {
    try { holo.render({ mode: mode(), boot: 1 }); } catch { end(); return false; }
    return !(still() && ++frames > 40);  // long enough for its light to load, then it holds still
  });
  return { stop: end, wake: () => { frames = 0; loop.wake(); }, fire: (what) => holo.fireSynapses(what) };
}

const spread = (text) => {  // the same memory always lands in the same place
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  h ^= h >>> 13; h = Math.imul(h, 1540483477); h ^= h >>> 15;
  return h >>> 0;
};

function glow(colour) {
  const c = document.createElement("canvas"), n = c.width = c.height = 64, g = c.getContext("2d");
  const r = g.createRadialGradient(n / 2, n / 2, 0, n / 2, n / 2, n / 2);
  r.addColorStop(0, "#fff"); r.addColorStop(0.12, colour); r.addColorStop(0.32, colour + "55"); r.addColorStop(1, colour + "00");
  g.fillStyle = r; g.fillRect(0, 0, n, n);
  return c;
}

/* Every memory as a star around the middle. Each kind that has any gets a slice of the circle, wider the more it holds, so the
   map is full whatever a house remembers. Bigger means used more, brighter means used lately; a branch runs from the middle
   through each kind to every one of its memories, and a line joins memories about the same person, room or thing.
   pick(memory or null, x, y) says which one is under the pointer; tag(name) gives the label of a kind, placed here. */
export function createMemoryMap(host, colours, pick, tag) {
  const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d");
  canvas.setAttribute("aria-hidden", "true");
  host.appendChild(canvas);
  let stars = [], lines = [], groups = [], width = 0, height = 0, hot = null;
  const sprites = {}, middle = document.createElement("canvas");
  middle.width = middle.height = 128;
  const halo = middle.getContext("2d"), fade = halo.createRadialGradient(64, 64, 0, 64, 64, 64);
  fade.addColorStop(0, "rgba(0,255,247,.55)"); fade.addColorStop(0.35, "rgba(0,190,220,.22)"); fade.addColorStop(1, "rgba(0,120,160,0)");
  halo.fillStyle = fade; halo.fillRect(0, 0, 128, 128);
  const place = () => {
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    width = host.clientWidth; height = host.clientHeight;
    canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    arrange();
    loop.wake();
  };
  const arrange = () => {
    if (!width || !height) return;
    const cx = width / 2, cy = height / 2, rx = cx - 14, ry = cy - 12;
    const share = groups.map((g) => Math.sqrt(g.count) + 1.2), whole = share.reduce((sum, v) => sum + v, 0);
    const taken = [[cx - 66, cy - 44, cx + 66, cy + 44]];  // the number in the middle, then every label
    const free = (x, y, room) => !taken.some(([l, t, r, b]) => x > l - room && x < r + room && y > t - room && y < b + room);
    let turn = -Math.PI;  // the first kind starts on the left and they go round clockwise
    groups.forEach((g, i) => {
      g.from = turn; turn += share[i] / whole * Math.PI * 2; g.to = turn;
      const mid = (g.from + g.to) / 2;
      const out = g.to - g.from > Math.PI ? 0 : 1;  // one kind that goes most of the way round branches from the middle itself
      g.x = cx + Math.cos(mid) * rx * 0.36 * out; g.y = cy + Math.sin(mid) * ry * 0.42 * out;
      const label = tag && tag(g.name);
      if (!label) return;
      const w = label.offsetWidth / 2 || 60, h = label.offsetHeight / 2 || 12;
      const x = Math.min(width - w - 2, Math.max(w + 2, cx + Math.cos(mid) * rx));
      let y = Math.min(height - h, Math.max(h, cy + Math.sin(mid) * ry));
      const step = y < cy ? h * 2 + 6 : -h * 2 - 6;
      const clash = () => taken.some(([l, t, r, b]) => x + w > l - 6 && x - w < r + 6 && y + h > t - 4 && y - h < b + 4);
      for (let n = 0; n < 6 && clash(); n++) y += step;  // narrow screens: two labels side by side don't fit
      label.style.left = `${x}px`; label.style.top = `${y}px`;
      taken.push([x - w, y - h, x + w, y + h]);
    });
    groups.forEach((g, i) => {
      const own = stars.filter((s) => s.group === i), edge = Math.min(0.09, (g.to - g.from) * 0.12);
      let n = 0;
      own.forEach((s, k) => {
        const reach = 0.5 + 0.48 * Math.sqrt((k + 0.5) / own.length);
        for (let tries = 0; tries < 24; tries++) {  // spread evenly over the slice, stepping past anything in the way
          const a = g.from + edge + (n++ * 0.618034 + 0.31) % 1 * (g.to - g.from - edge * 2);
          s.x = cx + Math.cos(a) * rx * reach; s.y = cy + Math.sin(a) * ry * reach;
          if (free(s.x, s.y, 9)) break;
        }
      });
    });
  };
  const at = (s, time) => still() ? [s.x, s.y] : [s.x + Math.sin(time / 2900 + s.phase) * 2.5, s.y + Math.cos(time / 3700 + s.phase) * 2.5];
  const draw = (time) => {
    ctx.clearRect(0, 0, width, height);
    ctx.globalCompositeOperation = "lighter";
    const cx = width / 2, cy = height / 2;
    const core = 230 + (still() ? 0 : 14 * Math.sin(time / 1100));
    ctx.globalAlpha = 0.5; ctx.drawImage(middle, cx - core / 2, cy - core / 2, core, core); ctx.globalAlpha = 1;
    for (const [i, g] of groups.entries()) {  // the thought running from the middle to each kind of memory
      const gx = g.x, gy = g.y;
      ctx.strokeStyle = g.colour + "66"; ctx.lineWidth = 1.4;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.quadraticCurveTo((cx + gx) / 2 + (gy - cy) * 0.18, (cy + gy) / 2 - (gx - cx) * 0.12, gx, gy); ctx.stroke();
      if (!still()) {
        const t = (time / 3600 + i * 0.31) % 1, u = 1 - t, mx = (cx + gx) / 2 + (gy - cy) * 0.18, my = (cy + gy) / 2 - (gx - cx) * 0.12;
        const s = 16 * Math.sin(t * Math.PI);
        ctx.drawImage(sprites[g.colour], u * u * cx + 2 * u * t * mx + t * t * gx - s / 2, u * u * cy + 2 * u * t * my + t * t * gy - s / 2, s, s);
      }
    }
    const spots = stars.map((s) => at(s, time));
    stars.forEach((s, i) => {  // and on from there to every memory of that kind
      const g = groups[s.group], [x, y] = spots[i];
      ctx.strokeStyle = g.colour + (i === hot ? "cc" : "2b"); ctx.lineWidth = i === hot ? 1.4 : 0.8;
      ctx.beginPath(); ctx.moveTo(g.x, g.y); ctx.quadraticCurveTo(g.x + (g.x - cx) * 0.6, g.y + (g.y - cy) * 0.6, x, y); ctx.stroke();
    });
    for (const g of groups) ctx.drawImage(sprites[g.colour], g.x - 13, g.y - 13, 26, 26);
    ctx.lineWidth = 0.7;
    for (const [a, b] of lines) {
      const on = hot != null && (a === hot || b === hot);
      ctx.strokeStyle = groups[stars[a].group].colour + (on ? "ee" : "30");
      ctx.beginPath(); ctx.moveTo(...spots[a]); ctx.quadraticCurveTo((spots[a][0] + spots[b][0]) / 4 + cx / 2, (spots[a][1] + spots[b][1]) / 4 + cy / 2, ...spots[b]); ctx.stroke();
    }
    stars.forEach((s, i) => {
      const [x, y] = spots[i], size = s.size * (i === hot ? 1.9 : 1);
      ctx.globalAlpha = i === hot ? 1 : s.light * (still() ? 1 : 0.86 + 0.14 * Math.sin(time / 900 + s.phase * 3));
      ctx.drawImage(sprites[groups[s.group].colour], x - size, y - size, size * 2, size * 2);
      if (s.pinned || i === hot) { ctx.strokeStyle = groups[s.group].colour; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(x, y, size * 0.55 + 2, 0, 7); ctx.stroke(); }
    });
    ctx.globalAlpha = 1;
    return !still();
  };
  const loop = whileVisible(host, draw);
  const nearest = (event) => {
    const box = canvas.getBoundingClientRect(), x = (event.clientX - box.left) * width / box.width, y = (event.clientY - box.top) * height / box.height;
    let best = null, gap = event.pointerType === "touch" ? 26 : 16;
    stars.forEach((s, i) => { const [sx, sy] = at(s, performance.now()), d = Math.hypot(sx - x, sy - y); if (d < gap) { gap = d; best = i; } });
    return best;
  };
  const point = (event) => {
    const now = nearest(event);
    if (now === hot) return;
    hot = now;
    if (hot == null) pick(null); else pick(stars[hot].memory, ...at(stars[hot], performance.now()));
    loop.wake();
  };
  canvas.addEventListener("pointermove", point);
  canvas.addEventListener("pointerdown", point);
  canvas.addEventListener("pointerleave", () => { hot = null; pick(null); loop.wake(); });
  const size = new ResizeObserver(place);
  size.observe(host);
  return {
    set(memories, kinds) {  // kinds: every kind there is, in order; one with no memories gets no slice
      groups = kinds.map((name) => ({ name, count: memories.filter((m) => m.category === name).length, colour: colours[name] || colours.other })).filter((g) => g.count);
      for (const g of groups) sprites[g.colour] = sprites[g.colour] || glow(g.colour);
      const index = new Map(groups.map((g, i) => [g.name, i])), week = 7 * 864e5;
      stars = memories.filter((m) => index.has(m.category)).map((m) => {
        const h = spread(`${m.id}`), age = Date.now() - new Date(m.used || m.created).getTime();
        return { memory: m, group: index.get(m.category), x: 0, y: 0,
          phase: (h >>> 7) % 628 / 100, size: 4.5 + Math.min(9, Math.sqrt(m.hits || 0) * 2.1), light: age < week ? 1 : age < 8 * week ? 0.8 : 0.6, pinned: m.pinned };
      });
      const about = new Map();
      stars.forEach((s, i) => { for (const link of s.memory.links || []) about.set(link, [...(about.get(link) || []), i]); });
      lines = [...about.values()].flatMap((list) => list.slice(1, 9).map((i, n) => [list[n], i]));
      hot = null;
      // A first set (or a new size) can arrive before ResizeObserver gets its turn.
      // Measure now so pointer targets and labels never start at the canvas origin.
      if (host.clientWidth !== width || host.clientHeight !== height) place();
      else { arrange(); loop.wake(); }
    },
    wake: loop.wake,
    stop() { loop.stop(); size.disconnect(); canvas.remove(); },
  };
}
