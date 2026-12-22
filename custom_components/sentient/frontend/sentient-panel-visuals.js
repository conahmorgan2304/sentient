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
  if (!window.SentientDashboardHolo) await import("/sentient_frontend/sentient-dashboard-holo.js");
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

/* Every memory as a star, grouped by kind around the middle. Bigger means used more, brighter means used lately,
   and a line joins memories about the same person, room or thing. pick(memory or null, x, y) says which one is under the pointer. */
export function createMemoryMap(host, colours, pick) {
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
    loop.wake();
  };
  const at = (s, time) => {
    const turn = still() ? 0 : Math.sin(time / 9000 + s.phase) * 0.05, a = s.angle + turn, g = groups[s.group];
    return [width * g.x + Math.cos(a) * s.reach * Math.min(118, width * 0.16), height * g.y + Math.sin(a) * s.reach * Math.min(74, height * 0.18)];
  };
  const draw = (time) => {
    ctx.clearRect(0, 0, width, height);
    ctx.globalCompositeOperation = "lighter";
    const cx = width / 2, cy = height / 2;
    const core = 230 + (still() ? 0 : 14 * Math.sin(time / 1100));
    ctx.globalAlpha = 0.5; ctx.drawImage(middle, cx - core / 2, cy - core / 2, core, core); ctx.globalAlpha = 1;
    for (const [i, g] of groups.entries()) {  // the thought running from the middle to each kind of memory
      const gx = width * g.x, gy = height * g.y;
      ctx.strokeStyle = g.colour + "40"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.quadraticCurveTo((cx + gx) / 2 + (gy - cy) * 0.18, (cy + gy) / 2 - (gx - cx) * 0.12, gx, gy); ctx.stroke();
      if (!still()) {
        const t = (time / 3600 + i * 0.31) % 1, u = 1 - t, mx = (cx + gx) / 2 + (gy - cy) * 0.18, my = (cy + gy) / 2 - (gx - cx) * 0.12;
        const s = 16 * Math.sin(t * Math.PI);
        ctx.drawImage(sprites[g.colour], u * u * cx + 2 * u * t * mx + t * t * gx - s / 2, u * u * cy + 2 * u * t * my + t * t * gy - s / 2, s, s);
      }
    }
    const spots = stars.map((s) => at(s, time));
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
    set(memories, kinds) {  // kinds: [name, x, y], where each group sits (0 to 1 across and down)
      groups = kinds.map(([name, x, y]) => ({ name, x, y, colour: colours[name] || colours.other }));
      for (const g of groups) sprites[g.colour] = sprites[g.colour] || glow(g.colour);
      const index = new Map(groups.map((g, i) => [g.name, i])), week = 7 * 864e5;
      stars = memories.filter((m) => index.has(m.category)).map((m) => {
        const h = spread(`${m.id}`), age = Date.now() - new Date(m.used || m.created).getTime();
        return { memory: m, group: index.get(m.category), angle: (h % 6283) / 1000, reach: 0.16 + 0.84 * Math.sqrt(((h >>> 12) % 1000) / 1000),
          phase: (h >>> 7) % 628 / 100, size: 4.5 + Math.min(9, Math.sqrt(m.hits || 0) * 2.1), light: age < week ? 1 : age < 8 * week ? 0.72 : 0.45, pinned: m.pinned };
      });
      const about = new Map();
      stars.forEach((s, i) => { for (const link of s.memory.links || []) about.set(link, [...(about.get(link) || []), i]); });
      lines = [...about.values()].flatMap((list) => list.slice(1, 9).map((i, n) => [list[n], i]));
      hot = null;
      loop.wake();
    },
    wake: loop.wake,
    stop() { loop.stop(); size.disconnect(); canvas.remove(); },
  };
}
