/* The Sentient dashboard's side panels, top-bar chips and status strip.
 *
 * Pure functions: each takes what the card already knows about the house (its profile and the state lookup) and
 * returns HTML. Nothing here is tied to one house: every entity comes from the card's profile, or is found by what
 * it is (a battery, the processor load) and left out when the house has none.
 */

const unavailable = new Set(["unknown", "unavailable", "none", ""]);
const ok = (state) => Boolean(state && !unavailable.has(String(state.state).toLowerCase()));
const list = (value) => Array.isArray(value) ? value : [];
const num = (value) => { const n = parseFloat(value); return Number.isFinite(n) ? n : NaN; };

export const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
})[ch]);

const minutesSince = (time, now) => Math.max(0, Math.floor((now - new Date(time).getTime()) / 60000));
const clock = (value, locale) => {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "--:--" : date.toLocaleTimeString(locale, {hour:"2-digit", minute:"2-digit"});
};
const degrees = (value) => Number.isFinite(value) ? value.toFixed(1) + "°" : "—";

/* The whole of this module's look; the card adds it to its own style. */
export const PANES_CSS = `
  :host{--red:#ff4b5c;--green:#3dffa8;--blue:#2f9bff}
  .pane h2 .tag{margin-left:auto;order:3;font-size:calc(9px * var(--sentient-dash-text-scale,1));font-weight:700;letter-spacing:1.26px;color:var(--cyan);white-space:nowrap}
  .pane h2 .tag.warn{color:var(--amber)}
  .pane h2::after{order:2}
  .per{display:grid;grid-template-columns:repeat(4,1fr);gap:6px}
  .pc{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-height:38px;padding:7px 3px;border-radius:11px;border:1px solid #00fff724;background:#00fff708;min-width:0;text-align:center}
  .pc ha-icon{--mdc-icon-size:16px;color:var(--cyan)}
  .pc b{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:calc(9px * var(--sentient-dash-text-scale,1));letter-spacing:0.54px;color:#e6ffff}
  .pc span{font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.12px;color:var(--muted);text-transform:uppercase}
  .stage.text-compensated .pc b{white-space:normal;overflow-wrap:anywhere;text-overflow:clip}
  .pc.o{border-color:#ffbe5580;background:#ffbe5512}.pc.o ha-icon,.pc.o span{color:var(--amber)}
  .pc.r{border-color:#ff4b5c99;background:#ff4b5c14}.pc.r ha-icon,.pc.r span{color:var(--red)}
  .pc.x{opacity:.45}
  button.pc{font:inherit;color:inherit}
  .att{display:flex;align-items:center;gap:10px;width:100%;padding:8px 9px;margin-bottom:6px;border-radius:11px;border:1px solid #00fff724;background:#00fff708;text-align:left;min-width:0}
  .att>ha-icon{--mdc-icon-size:20px;color:var(--cyan);flex:none}
  .att>div{min-width:0}
  .att b,.att span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .att b{font-size:calc(10px * var(--sentient-dash-text-scale,1));letter-spacing:1.2px;color:#e6ffff;text-transform:uppercase}
  .att span{font-size:calc(10px * var(--sentient-dash-text-scale,1));color:var(--muted);margin-top:2px}
  /* The box already has fixed padding. Keep its text lines from growing with
     the compensated font declaration in the affected embedded WebKit build. */
  .stage.text-compensated .att :is(b,span){line-height:12px}
  .att.a{border-color:#ffbe5575}.att.a>ha-icon{color:var(--amber)}
  .att.r{border-color:#ff4b5c99;background:#ff4b5c12}.att.r>ha-icon{color:var(--red)}
  .clear{display:flex;align-items:center;gap:9px;padding:8px 4px;font-size:calc(10px * var(--sentient-dash-text-scale,1));letter-spacing:1.4px;color:var(--green);text-transform:uppercase}
  .clear ha-icon{--mdc-icon-size:20px}
  .ev{display:flex;gap:8px;align-items:flex-start;padding:5px 0;min-width:0}
  .ev .tm{width:38px;flex:none;font-size:calc(9px * var(--sentient-dash-text-scale,1));color:var(--cyan);font-variant-numeric:tabular-nums;padding-top:3px}
  .ev .nd{width:22px;height:22px;flex:none;border-radius:50%;display:grid;place-items:center;border:1px solid #00fff745;background:#00fff70c}
  .ev .nd ha-icon{--mdc-icon-size:13px;color:var(--cyan)}
  .ev.a .nd{border-color:#ffbe5570}.ev.a .nd ha-icon{color:var(--amber)}
  .ev.b .nd ha-icon{color:#7fd8ff}
  .ev .x{min-width:0;font-size:calc(10.5px * var(--sentient-dash-text-scale,1));line-height:1.35;color:#dff9fb;overflow-wrap:anywhere}
  .ev .k{display:block;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.5px;color:var(--muted);text-transform:uppercase}
  /* Keep the quote and its smaller label at their original line heights. */
  .stage.text-compensated .ev .x{line-height:14.175px}
  .stage.text-compensated .ev .k{line-height:10.125px}
  .sit{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid #23404e;min-width:0}
  .sit>ha-icon{--mdc-icon-size:18px;color:var(--cyan);flex:none;margin-top:1px}
  .sit.a>ha-icon{color:var(--amber)}.sit.b>ha-icon{color:#7fd8ff}
  .sit div{min-width:0;font-size:calc(10.5px * var(--sentient-dash-text-scale,1));line-height:1.4;color:#dff9fb;overflow-wrap:anywhere}
  .sit .k{display:block;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.5px;color:var(--muted);text-transform:uppercase;margin-bottom:1px}
  .vit{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin-bottom:6px}
  .vit.v5{grid-template-columns:repeat(5,1fr);gap:2px}
  .vr{position:relative;text-align:center;min-width:0}
  .vr svg{width:100%;max-width:52px;display:block;margin:0 auto}
  .vr .tr{fill:none;stroke:#00fff71a;stroke-width:4}
  .vr .pr{fill:none;stroke:var(--cyan);stroke-width:4;stroke-linecap:round;transform:rotate(-90deg);transform-origin:center;filter:drop-shadow(0 0 3px var(--cyan))}
  .vr.a .pr{stroke:var(--amber);filter:drop-shadow(0 0 3px var(--amber))}
  .vr .n{position:absolute;left:0;right:0;top:15px;font-size:calc(10px * var(--sentient-dash-text-scale,1));font-weight:700;color:#eaffff}
  .vr .l{margin-top:2px;font-size:calc(6.5px * var(--sentient-dash-text-scale,1));letter-spacing:0.91px;color:var(--muted);text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .scope{display:block;width:100%;height:34px;border-radius:9px;background:#00fff706;border:1px solid #00fff718}
  .scope polyline{fill:none;stroke-width:1.6;stroke-linejoin:round;stroke-linecap:round}
  .sleg{display:flex;gap:9px;margin-top:6px;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:0.9px;color:var(--muted);text-transform:uppercase;flex-wrap:wrap}
  .sleg span{display:flex;align-items:center;gap:4px}
  .sleg i{width:7px;height:3px;border-radius:2px}
  .sleg b{color:#eaffff;font-size:calc(9px * var(--sentient-dash-text-scale,1))}
  .sat{display:flex;align-items:center;gap:9px;width:100%;padding:8px 9px;margin-bottom:6px;border-radius:11px;border:1px solid #00fff724;background:#00fff708;text-align:left;min-width:0}
  .sat>i{width:8px;height:8px;border-radius:50%;background:var(--cyan);box-shadow:0 0 7px var(--cyan);flex:none}
  .sat b{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:calc(10.5px * var(--sentient-dash-text-scale,1));color:#e6ffff;font-weight:600}
  .sat em{display:flex;gap:2px;align-items:flex-end;height:14px}
  .sat em i{width:3px;height:3px;border-radius:1px;background:#00fff74d}
  .sat span{font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.2px;color:var(--muted);text-transform:uppercase;min-width:52px;text-align:right}
  .sat small{flex:none;font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:.5px;color:#00fff7b3;font-variant-numeric:tabular-nums}
  .sat small.a{color:#ffbe55}
  .sat.l,.sat.s{border-color:#00fff78a}
  .sat.l span,.sat.s span{color:var(--cyan)}
  .sat.p{border-color:#2f9bff99}.sat.p>i{background:var(--blue);box-shadow:0 0 7px var(--blue)}.sat.p span{color:var(--blue)}
  .sat.x{opacity:.45}.sat.x>i{background:#8cabb855;box-shadow:none}
  .sat.l em i,.sat.s em i{background:var(--cyan);animation:meter .9s ease-in-out infinite}
  .sat em i:nth-child(2){animation-delay:-.2s}.sat em i:nth-child(3){animation-delay:-.45s}.sat em i:nth-child(4){animation-delay:-.1s}.sat em i:nth-child(5){animation-delay:-.65s}
  @keyframes meter{0%,100%{height:3px}50%{height:14px}}
  .np{display:flex;flex-direction:column;gap:7px}
  .np .npa{display:flex;gap:11px;align-items:center}
  .pane:has(.np){flex:1 1 auto}
  .np .npa img,.np .npz{width:64px;height:64px;flex:none;border-radius:12px;object-fit:cover;border:1px solid #00fff759;box-shadow:0 0 20px #00fff72e;background:#071018}
  .np .npt{font-size:calc(13px * var(--sentient-dash-text-scale,1));font-weight:700;color:#eaffff;line-height:1.25;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .np .npr{font-size:calc(10.5px * var(--sentient-dash-text-scale,1));color:var(--cyan);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .np .npv{font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.44px;color:var(--muted);margin-top:6px;text-transform:uppercase}
  .np .npb{height:4px;border-radius:2px;background:#00fff71f;overflow:hidden}
  .np .npb i{display:block;height:100%;background:linear-gradient(90deg,var(--blue),var(--cyan));box-shadow:0 0 9px var(--cyan)}
  .np .nptt{display:flex;justify-content:space-between;font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:0.96px;color:var(--muted);margin-top:-4px}
  .np .npc{display:flex;gap:6px}
  .np .npc button{flex:1;height:32px;display:grid;place-items:center;padding:0;background:#081521;border:1px solid #1a4451;border-radius:9px}
  .np .npc button.pp{flex:1.5;border-color:#00fff78a}
  .np .npc ha-icon{--mdc-icon-size:20px;color:var(--cyan)}
  .np .npm{font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-transform:uppercase}
  .np .npq{display:flex;align-items:flex-end;gap:3px;height:20px}
  .np .npq i{flex:1;border-radius:2px;background:linear-gradient(0deg,#00fff71a,var(--cyan));animation:npq 1s ease-in-out infinite}
  ${Array.from({length:24}, (_, n) => `.np .npq i:nth-child(${n + 1}){animation-delay:-${((n * 37) % 100) / 100}s;animation-duration:${(0.6 + ((n * 53) % 70) / 100).toFixed(2)}s}`).join("\n  ")}
  @keyframes npq{0%,100%{height:12%}50%{height:100%}}
  .top .chips span.chip{display:flex;align-items:center;gap:5px;padding:4px 9px}
  .top .chips span.chip ha-icon{--mdc-icon-size:13px}
  .top .chips .chip.a{color:var(--amber);border-color:#ffbe5575}
  .top .chips .chip.r{color:var(--red);border-color:#ff4b5c99}
  .top .chips .chip.g{color:var(--green);border-color:#3dffa866}
  .top .chips .chip.b{color:#7fd8ff;border-color:#2f9bff80}
  .qls{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}
  .ql{position:relative;display:flex;flex-direction:column;align-items:center;gap:3px;min-width:0;min-height:58px;padding:8px 3px 9px;border-radius:12px;border:1px solid #00fff724;background:#00fff708;color:#c9dfe6;overflow:hidden}
  .ql ha-icon{--mdc-icon-size:19px;color:#7d9aa6}
  .ql b{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:calc(9px * var(--sentient-dash-text-scale,1));font-weight:650}
  .ql span{font-size:calc(7.5px * var(--sentient-dash-text-scale,1));font-weight:700;letter-spacing:.9px;color:var(--muted);text-transform:uppercase}
  .ql i{position:absolute;left:0;bottom:0;height:2px;background:var(--cyan);box-shadow:0 0 7px var(--cyan)}
  .ql.on{border-color:#00fff7b0;background:radial-gradient(circle at 50% 20%,#00fff730,#00fff70d);box-shadow:0 0 13px #00fff72e}
  .ql.on ha-icon,.ql.on span{color:var(--cyan)} .ql.on ha-icon{filter:drop-shadow(0 0 6px #00fff7)} .ql.on b{color:#fff}
  .ql.x{opacity:.45}
  .strip{display:flex;flex:1;min-width:0;margin:0 12px;border:1px solid #00fff724;border-radius:11px;background:#00fff706;overflow:hidden}
  .strip .si{flex:1;display:flex;align-items:center;justify-content:center;gap:6px;min-width:0;padding:4px 6px;border:0;border-left:1px solid #00fff71f;background:none}
  .strip .si:first-child{border-left:0}
  .stage.text-compensated .strip .si > div{min-width:0}
  .stage.text-compensated .strip .si :is(b,span){overflow:hidden;text-overflow:ellipsis}
  .strip .si ha-icon{--mdc-icon-size:16px;color:var(--cyan);flex:none}
  .strip .si b{display:block;font-size:calc(10px * var(--sentient-dash-text-scale,1));color:#eaffff;letter-spacing:0.4px;white-space:nowrap}
  .strip .si span{display:block;font-size:calc(6.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.17px;color:var(--muted);white-space:nowrap;text-transform:uppercase}
  .strip .si.a ha-icon,.strip .si.a b{color:var(--amber)}
  .strip .si.r ha-icon,.strip .si.r b{color:var(--red)}
  .strip .si.b ha-icon,.strip .si.b b{color:#7fd8ff}
  .stage.portrait .strip{display:none}
  /* Beside the orb the columns are short: one line for each thing, so a panel shows all of it without scrolling. */
  .stage:not(.phone) .rail .pane{padding:12px 14px 10px}
  .stage:not(.phone) .rail .pane h2{margin-bottom:8px}
  .stage:not(.phone) .rail .att{padding:5px 9px;margin-bottom:4px}
  .stage:not(.phone) .rail .att>div{flex:1;min-width:0;display:flex;align-items:baseline;gap:10px}
  .stage:not(.phone) .rail .att b{flex:1 1 auto;letter-spacing:.7px}
  .stage:not(.phone) .rail .att span{flex:0 1 auto;max-width:60%;min-width:0;margin:0;text-align:right}
  .stage:not(.phone) .rail .sit{padding:4px 0;gap:8px}
  .stage:not(.phone) .rail .sit ha-icon{--mdc-icon-size:16px}
  .stage:not(.phone) .rail .sit div{line-height:1.25}
  .stage:not(.phone) .rail [data-rail=voices]{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px}
  .stage:not(.phone) .rail .sat{margin:0;padding:6px 8px;gap:7px}
  .stage:not(.phone) .rail .sat em{display:none}
  .stage:not(.phone) .rail .sat span{min-width:0}
  .stage:not(.phone) .rail .sat:not(.x,.l,.p,.s) span{display:none}
  .stage:not(.phone) .rail .ql{min-height:50px;padding:5px 3px 6px;gap:2px}
  .stage:not(.phone) .rail .vr svg{max-width:44px}
  .stage:not(.phone) .rail .vr .n{top:12px}
  .stage:not(.phone) .rail .scope{height:22px}
  .stage.portrait:not(.phone) .rail .per{grid-template-columns:repeat(6,minmax(0,1fr));gap:5px}
  .stage.portrait:not(.phone) .rail .pc{padding:5px 2px}
  .stage.portrait:not(.phone) .rail .np :is(.npq,.npm){display:none}
  .stage.portrait:not(.phone) .rail .pane{padding:10px 14px 7px}
  .stage.portrait:not(.phone) .rail .att{padding:4px 9px}
  .stage.portrait:not(.phone) .rail .np :is(.npa img,.npz){width:48px;height:48px}
  .stage.phone :is(.pc span,.ev .k,.sit .k,.vr .l,.sleg,.sat span,.sat small,.np .npv,.np .nptt,.np .npm){font-size:calc(9px * var(--sentient-dash-text-scale,1))}
`;

const contactKind = (id, state) => {
  const species = state?.attributes?.device_class;
  const name = String(state?.attributes?.friendly_name || id);
  if (/gate/i.test(name)) return "gate";
  if (species === "window" || /window/i.test(name)) return "window";
  return "door";
};
const contactIcon = (kind, open) => ({
  gate:open ? "mdi:gate-open" : "mdi:gate",
  window:open ? "mdi:window-open-variant" : "mdi:window-closed-variant",
  door:open ? "mdi:door-open" : "mdi:door-closed",
})[kind];
const shortName = (name) => name.replace(/\s+(door|window|gate)$/i, "").replace(/\s+(contact|sensor)$/i, "") || name;

/* Dates the Waste Collection Schedule integration publishes as attribute names. */
function collection(ctx) {
  const today = new Date(ctx.now);
  today.setHours(0, 0, 0, 0);
  return ctx.p.collections.map((id) => {
    const state = ctx.state(id);
    const key = Object.keys(state?.attributes || {}).find((name) => /^\d{4}-\d{2}-\d{2}$/.test(name));
    if (!key) return null;
    return {
      name:String(state.attributes.friendly_name || id).replace(/^waste collection schedule\s*/i, "").replace(/_/g, " "),
      days:Math.round((new Date(key + "T00:00:00") - today) / 864e5),
    };
  }).filter(Boolean).sort((a, b) => a.days - b.days)[0];
}

export function perimeter(ctx) {
  const open = ctx.p.contacts.filter((id) => ctx.state(id)?.state === "on").length;
  const html = ctx.p.contacts.map((id) => {
    const state = ctx.state(id);
    const kind = contactKind(id, state);
    const isOpen = state?.state === "on";
    const minutes = isOpen ? minutesSince(state.last_changed, ctx.now) : 0;
    const level = !ok(state) ? "x" : isOpen ? (kind !== "window" && minutes > 15 ? "r" : "o") : "";
    const label = !ok(state) ? "Offline" : isOpen ? (minutes < 1 ? "Open" : minutes + "m") : "Closed";
    return `<button type="button" class="pc ${level}" data-entity="${esc(id)}"><ha-icon icon="${contactIcon(kind, isOpen)}"></ha-icon><b>${esc(shortName(ctx.name(id)))}</b><span>${esc(label)}</span></button>`;
  }).join("");
  return {html:html ? `<div class="per">${html}</div>` : "", tag:open ? `${open} open` : ctx.p.contacts.length ? "Secure" : "", warn:open > 0};
}

/* A House health problem as [level, icon, title, detail]. Most kinds carry no sentence of their own, only what was measured. */
export function healthRow(issue, locale, now) {
  const name = String(issue?.name || issue?.key || "Sentient");
  if (typeof issue === "string") return ["", "mdi:heart-pulse", "Sentient", issue];
  if (issue?.text) return ["", "mdi:heart-pulse", name, String(issue.text)];
  const at = new Date(issue?.since || "");
  const since = Number.isNaN(at.getTime()) ? "" : now - at.getTime() > 864e5 ? at.toLocaleDateString(locale, {weekday:"short", day:"numeric", month:"short"}) : clock(at, locale);
  switch (issue?.kind) {
    case "battery": return ["a", "mdi:battery-alert-variant-outline", name, issue.level == null ? "LOW" : `${issue.level}%`];
    case "offline": return ["r", "mdi:lan-disconnect", name, `OFFLINE${since ? ` · ${since}` : ""}`];
    case "wiring": return ["a", "mdi:link-variant-off", name, issue.gone ? "NO LONGER EXISTS" : "OFFLINE"];
    case "stuck": return ["a", "mdi:motion-sensor-off", name, issue.on ? "STUCK ON" : `NOTHING SINCE${since ? ` ${since}` : ""}`];
    case "speaker": return ["r", "mdi:speaker-off", `Couldn't speak on ${name}`, since];
    case "ai": return ["r", "mdi:robot-confused-outline", "The AI isn't answering", "PLAIN WORDS"];
    case "limit": return ["a", "mdi:counter", "Today's AI tasks are used up", "PLAIN WORDS"];
    default: return ["", "mdi:heart-pulse", name, ""];
  }
}

export function attention(ctx) {
  const rows = [], listed = new Set();
  for (const id of ctx.p.alarm) {
    if (["triggered", "pending"].includes(ctx.state(id)?.state)) rows.push(["r", "mdi:alarm-light", ctx.state(id).state === "triggered" ? "Alarm triggered" : "Alarm pending", ctx.name(id), id]);
  }
  for (const id of ctx.p.contacts) {
    const state = ctx.state(id);
    if (state?.state !== "on" || contactKind(id, state) === "window") continue;
    const minutes = minutesSince(state.last_changed, ctx.now);
    if (minutes > 15) rows.push(["r", contactKind(id, state) === "gate" ? "mdi:gate-open" : "mdi:door-open", `${shortName(ctx.name(id))} open`, `${minutes} min`, id]);
  }
  for (const id of ctx.p.cameras) {
    if (!ok(ctx.state(id))) rows.push(["r", "mdi:cctv-off", `${ctx.name(id)} offline`, "No feed", id]);
  }
  for (const issue of list(ctx.sensor("health")?.attributes?.issues).slice(0, 2)) {
    rows.push([...healthRow(issue, ctx.locale, ctx.now), ctx.p.sensors.health]);
    if (issue?.kind === "battery") listed.add(issue.entity_id);
  }
  for (const id of ctx.p.batteries) {
    if (listed.has(id)) continue;  // House health already has it
    const level = num(ctx.state(id)?.state);
    if (level < 15) rows.push(["a", "mdi:battery-alert-variant-outline", ctx.name(id), `${Math.round(level)}%`, id]);
  }
  const html = rows.length
    ? rows.slice(0, 4).map(([level, icon, title, sub, id]) =>
      `<button type="button" class="att ${level}" data-entity="${esc(id)}"><ha-icon icon="${icon}"></ha-icon><div><b>${esc(title)}</b><span>${esc(sub)}</span></div></button>`).join("")
    : `<div class="clear"><ha-icon icon="mdi:shield-check-outline"></ha-icon>Nothing needs attention</div>`;
  return {html, tag:rows.length ? String(rows.length) : "Clear", warn:rows.length > 0};
}

/* The first thing playing that is music, with the rest counted. */
export function playing(ctx) {
  return ctx.p.media.map((id) => ({id, state:ctx.state(id)})).filter(({state}) => {
    const a = state?.attributes || {};
    return state?.state === "playing" && a.media_title
      && (!a.media_content_type || /music|playlist|album|track|podcast|radio|channel/.test(a.media_content_type));
  }).map((item) => ({...item, group:list(item.state.attributes.group_members).length > 1
    || /everywhere|everything|downstairs|upstairs/.test(item.id)})).sort((a, b) => a.group - b.group);
}

const mmss = (seconds) => { const s = Math.max(0, Math.round(seconds || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };

export function nowPlaying(ctx, items) {
  const {id, state} = items[0];
  const a = state.attributes;
  const room = String(a.friendly_name || id).replace(/\s*echo$/i, "");
  const length = a.media_duration || 0;
  const since = a.media_position_updated_at ? new Date(a.media_position_updated_at).getTime() : ctx.now;
  const at = Math.min(length || Infinity, (a.media_position || 0) + (ctx.now - since) / 1000);
  const control = (service, icon, extra = "") =>
    `<button type="button" class="${extra}" data-call="media_player.${service}" data-target="${esc(id)}" aria-label="${service.replaceAll("_", " ")}"><ha-icon icon="${icon}"></ha-icon></button>`;
  const picture = a.entity_picture ? `<img src="${esc(a.entity_picture)}" alt="">` : `<div class="npz"></div>`;
  const others = items.slice(1, 3).map((item) => esc(String(item.state.attributes.friendly_name || item.id))).join(" · ");
  return `<div class="np" data-pos="${a.media_position || 0}" data-ref="${since}" data-len="${length}" data-playing="true"><div class="npa">${picture}<div style="min-width:0"><div class="npt">${esc(a.media_title)}</div>
    <div class="npr">${esc(a.media_artist || a.media_album_name || "")}</div>
    <div class="npv">${esc(room)} · ${a.volume_level == null ? "—" : Math.round(a.volume_level * 100) + "%"}</div></div></div>
    ${length ? `<div class="npb"><i style="width:${Math.min(100, at / length * 100).toFixed(1)}%"></i></div><div class="nptt"><span>${mmss(at)}</span><span>${mmss(length)}</span></div>` : ""}
    <div class="npc">${control("volume_down", "mdi:volume-minus")}${control("media_previous_track", "mdi:skip-previous")}${control("media_play_pause", "mdi:pause", "pp")}${control("media_next_track", "mdi:skip-next")}${control("volume_up", "mdi:volume-plus")}</div>
    ${items.length > 1 ? `<div class="npm">+${items.length - 1} more playing · ${others}</div>` : ""}
    <div class="npq">${"<i></i>".repeat(24)}</div></div>`;
}

export function stream(ctx) {
  const items = playing(ctx);
  if (items.length && ctx.config.now_playing !== false) {
    return {html:nowPlaying(ctx, items), title:"Now Playing", tag:String(items[0].state.attributes.friendly_name || items[0].id).replace(/\s*echo$/i, ""), playing:true};
  }
  const mind = ctx.sensor("mind")?.attributes || {};
  const spoken = ctx.sensor("last_spoken")?.attributes || {};
  const events = [];
  const used = new Set();
  const source = (id) => String(ctx.state(id)?.attributes?.friendly_name || id).replace(/ (person )?occupancy$/i, "");
  for (const incident of list(mind.security_incidents).slice(0, 8)) {
    const from = new Date(incident.start).getTime(), to = new Date(incident.end || incident.start).getTime();
    const said = list(spoken.log).filter((line) => {
      const at = new Date(line.time).getTime();
      return at >= from - 60000 && at <= to + 90000;
    });
    said.forEach((line) => used.add(line.time));
    events.push({time:incident.start, kind:"Incident", level:incident.stage === "resolved" ? "" : "a", icon:"mdi:shield-search",
      text:[...new Set(list(incident.sources).filter((name) => !/zone\d/.test(name)).map(source))].slice(0, 3).join(" · ")});
  }
  for (const line of list(spoken.log).filter((entry) => entry.said && !used.has(entry.time)).slice(0, 8)) {
    events.push({time:line.time, kind:"Spoke", level:"", icon:"mdi:account-voice", text:line.said, quote:true});
  }
  for (const note of list(spoken.noticed).filter((entry) => entry.message).slice(0, 4)) {
    events.push({time:note.time, kind:"Noticed", level:"b", icon:"mdi:eye-outline", text:note.message});
  }
  for (const visit of list(ctx.sensor("visitors")?.attributes?.recent).slice(0, 5)) {
    events.push({time:visit.time, kind:visit.parcel ? "Parcel" : "Visitor", level:visit.parcel ? "a" : "",
      icon:visit.parcel ? "mdi:package-variant-closed" : "mdi:doorbell-video", text:visit.description || "Activity at the door"});
  }
  const rows = events.filter((e) => e.time && !Number.isNaN(new Date(e.time).getTime()))
    .sort((a, b) => new Date(b.time) - new Date(a.time)).slice(0, 9);
  const html = rows.map((e) => `<div class="ev ${e.level}"><span class="tm">${clock(e.time, ctx.locale)}</span><span class="nd"><ha-icon icon="${e.icon}"></ha-icon></span><div class="x"><span class="k">${e.kind}</span>${e.quote ? '<span aria-hidden="true">“</span>' : ""}<span>${esc(e.text)}</span>${e.quote ? '<span aria-hidden="true">”</span>' : ""}</div></div>`).join("");
  return {html:html || "<p>No recent Sentient activity.</p>", title:"Sentient Stream", tag:"", playing:false};
}

/* Moves the Now Playing bar and times along without redrawing the panel (which would restart its equaliser). */
export function tick(root, now) {
  const box = root.querySelector(".np[data-len]");
  if (!box) return;
  const length = Number(box.dataset.len);
  if (!(length > 0)) return;
  const at = Math.min(length, Number(box.dataset.pos) + (now - Number(box.dataset.ref)) / 1000);
  const bar = box.querySelector(".npb i");
  if (bar) bar.style.width = Math.min(100, at / length * 100).toFixed(1) + "%";
  const first = box.querySelector(".nptt span");
  if (first && first.textContent !== mmss(at)) first.textContent = mmss(at);
}

export function situation(ctx) {
  const rows = [];
  const alarm = ctx.p.alarm.map((id) => ctx.state(id)).find(ok);
  if (alarm && !ctx.p.contacts.length) {  // with doors and windows chosen, Perimeter beside it already says this
    rows.push(["mdi:shield-half-full", "Security", ctx.displayState?.(alarm) || (alarm.state === "disarmed" ? "Disarmed" : String(alarm.state).replaceAll("_", " ")), ""]);
  }
  const said = list(ctx.sensor("last_spoken")?.attributes?.log).find((line) => line.said);
  if (said) rows.push(["mdi:account-voice", `Last said · ${clock(said.time, ctx.locale)}`, `“${said.said}”`, ""]);
  const next = list(ctx.sensor("screen")?.attributes?.coming_up)[0];
  if (next?.what) {
    const when = new Date(next.at);
    rows.push(["mdi:calendar-clock", "Coming up", `${next.what}${Number.isNaN(when.getTime()) ? "" : " · " + when.toLocaleDateString(ctx.locale, {weekday:"short"}) + " " + clock(when, ctx.locale)}`, ""]);
  }
  const bin = collection(ctx);
  if (bin) rows.push(["mdi:trash-can-outline", "Collection", `${bin.name}${bin.days <= 0 ? " today" : bin.days === 1 ? " — out tonight" : ` in ${bin.days} days`}`, bin.days <= 1 ? "a" : ""]);
  const thought = list(ctx.sensor("mind")?.attributes?.thoughts)[0];
  if (thought) rows.push(["mdi:head-lightbulb-outline", "Sentient observes", String(thought), "b"]);
  const house = ctx.sensor("house"), room = ctx.sensor("likely_room");
  // The next morning alarm from the phones (Sentient's mornings follow it), from the evening before until it rings.
  const alarmAt = new Date(house?.attributes?.next_alarm || "");
  const ahead = alarmAt.getTime() - Date.now();
  if (ok(house) && Number.isFinite(ahead) && ahead > -60000 && ahead <= 18 * 3600000) {
    rows.splice(alarm && !ctx.p.contacts.length ? 1 : 0, 0, ["mdi:alarm", "Morning alarm", `${alarmAt.toLocaleDateString(ctx.locale, {weekday:"short"})} ${clock(alarmAt, ctx.locale)}${house.attributes.warm_by_alarm ? " · warm by then" : ""}`, ""]);
  }
  if (ok(house)) rows.push(["mdi:home-heart", "House", String(house.state).replaceAll("_", " "), ""]);
  if (ok(room)) rows.push(["mdi:map-marker-radius-outline", "Likely room", String(room.state), ""]);
  const html = rows.slice(0, 4).map(([icon, label, text, level]) =>
    `<div class="sit ${level}"><ha-icon icon="${icon}"></ha-icon><div><span class="k">${esc(label)}</span>${esc(text)}</div></div>`).join("");
  return {html:html || "<p>No house status yet.</p>"};
}

/* One tap for each light, up to eight, the ones that are on first in their glow. */
export function quick(ctx) {
  const lights = ctx.p.lights.filter((id) => ctx.state(id));
  const on = lights.filter((id) => ctx.state(id).state === "on").length;
  const html = lights.slice(0, 8).map((id) => {
    const state = ctx.state(id), lit = state.state === "on";
    const level = lit ? Math.round((num(state.attributes?.brightness) || 255) / 2.55) : 0;
    const label = !ok(state) ? "Offline" : lit ? (state.attributes?.brightness ? `${level}%` : "On") : "Off";
    return `<button type="button" class="ql${lit ? " on" : ""}${ok(state) ? "" : " x"}" data-toggle="${esc(id)}" data-hold="${esc(id)}" aria-pressed="${lit}"><ha-icon icon="${esc(state.attributes?.icon || (lit ? "mdi:lightbulb-on" : "mdi:lightbulb-outline"))}"></ha-icon><b>${esc(ctx.name(id).replace(/\s+lights?$/i, "") || ctx.name(id))}</b><span>${esc(label)}</span><i style="width:${level}%"></i></button>`;
  }).join("");
  return {html:html ? `<div class="qls">${html}</div>` : "", none:!html, tag:lights.length ? `${on} / ${lights.length}` : ""};
}

const ring = (fraction, value, label, level) => {
  const circumference = 2 * Math.PI * 21;
  const share = Math.max(0, Math.min(1, Number.isFinite(fraction) ? fraction : 0));
  return `<div class="vr ${level}"><svg viewBox="0 0 52 52"><circle cx="26" cy="26" r="21" class="tr"/><circle cx="26" cy="26" r="21" class="pr" stroke-dasharray="${(share * circumference).toFixed(1)} ${circumference.toFixed(1)}"/></svg><div class="n">${esc(value)}</div><div class="l">${label}</div></div>`;
};

/* A few minutes of processor, memory and temperature as three lines. */
function scope(history) {
  const lines = [["cpu", "#00fff7", (v) => v], ["mem", "#2f9bff", (v) => v], ["temp", "#ffbe55", (v) => (v - 20) / 70 * 100]].map(([key, colour, scale]) => {
    const values = (history?.[key] || []).filter(Number.isFinite);
    if (values.length < 2) return "";
    const points = values.map((v, i) => `${(i / (values.length - 1) * 260).toFixed(1)},${(60 - Math.max(0, Math.min(100, scale(v))) / 100 * 56).toFixed(1)}`).join(" ");
    return `<polyline points="${points}" stroke="${colour}"/>`;
  }).join("");
  return `<svg class="scope" viewBox="0 0 260 64" preserveAspectRatio="none" aria-hidden="true">${lines}</svg>`;
}

export function vitals(ctx) {
  const mind = ctx.sensor("mind")?.attributes || {};
  const reliability = mind.reliability || {}, test = mind.self_test || {}, ai = mind.ai || {};
  const clean = typeof reliability.clean_rate === "number" ? reliability.clean_rate : NaN;
  const memories = ctx.sensor("memories");
  const feats = mind.features || {};
  const rings = [
    ring(clean, Number.isFinite(clean) ? Math.round(clean * 100) + "%" : "—", "Reliable", clean < 0.9 ? "a" : ""),
    ring((test.right || 0) / (test.total || 1), Number.isFinite(test.total) ? `${test.right}/${test.total}` : "—", `Self-test${test.unverified ? `<br>${esc(test.unverified)} not verified` : ""}`, test.right !== test.total ? "a" : ""),
    ring((ai.today || 0) / Math.max(1, (ai.average_per_day || 50) * 1.5), String(ai.today ?? "—"), "AI jobs", ai.failing ? "a" : ""),
    ...(ok(memories) ? [ring(num(memories.state) / 100, String(memories.state), "Memory", "")] : []),
    // 1.78: optional features working this week, out of those switched on (amber when one has a problem)
    ...(feats.on ? [ring((feats.working || 0) / feats.on, `${feats.working || 0}/${feats.on}`,
      `Features${feats.problem ? `<br>${esc(feats.problem)} to check` : feats.quiet ? `<br>${esc(feats.quiet)} quiet` : ""}`,
      feats.problem ? "a" : "")] : []),
  ];
  const sys = ctx.p.system;
  const reading = (id, unit) => { const value = num(ctx.state(id)?.state); return Number.isFinite(value) ? Math.round(value) + unit : "—"; };
  const legend = sys.cpu || sys.mem || sys.temp ? `<div class="scopes">${scope(ctx.history)}
    <div class="sleg">${sys.cpu ? `<span><i style="background:#00fff7"></i>CPU<b>${reading(sys.cpu, "%")}</b></span>` : ""}${sys.mem ? `<span><i style="background:#2f9bff"></i>Mem<b>${reading(sys.mem, "%")}</b></span>` : ""}${sys.temp ? `<span><i style="background:#ffbe55"></i>Temp<b>${reading(sys.temp, "°")}</b></span>` : ""}</div></div>` : "";
  return {html:`<div class="vit${rings.length > 4 ? " v5" : ""}">${rings.join("")}</div>${legend}`};
}

export function voices(ctx) {
  const label = {x:"Offline", l:"Listening", p:"Thinking", s:"Speaking", "":"Ready"};
  // 1.75: each speaker's usual reply time over the last day, amber when it's slow or keeps hearing no words
  const runs = ctx.sensor("mind")?.attributes?.voice_runs || {};
  const html = ctx.p.speakers.map((id) => {
    const state = ctx.state(id)?.state;
    const kind = !ok(ctx.state(id)) ? "x" : state === "listening" ? "l" : state === "processing" ? "p" : state === "responding" ? "s" : "";
    const run = (runs.speakers || {})[id];
    const warn = run && (run.no_words * 2 >= run.runs && run.no_words >= 2 || (run.median_ms || 0) > (runs.slow_ms || 4000));
    const stat = run && run.median_ms != null ? `<small class="${warn ? "a" : ""}">${esc((run.median_ms / 1000).toFixed(1))}s${run.no_words ? ` · ${esc(run.no_words)}✕` : ""}</small>`
      : run && run.no_words ? `<small class="a">${esc(run.no_words)}✕</small>` : "";
    return `<button type="button" class="sat ${kind}" data-entity="${esc(id)}"><i></i><b>${esc(ctx.name(id).replace(/\s*assist satellite$/i, ""))}</b>${stat}<em><i></i><i></i><i></i><i></i><i></i></em><span>${label[kind]}</span></button>`;
  }).join("");
  const room = ctx.sensor("likely_room");
  const typical = runs.median_ms != null ? `${(runs.median_ms / 1000).toFixed(1)}s` : "";
  return {html, tag:[ok(room) ? "→ " + room.state : "", typical].filter(Boolean).join(" · "),
    warn:Boolean(runs.runs && (runs.no_words * 3 >= runs.runs || (runs.median_ms || 0) > (runs.slow_ms || 4000)))};
}

export function chips(ctx) {
  const alarm = ctx.p.alarm.map((id) => ctx.state(id)).find(ok);
  const house = ctx.sensor("house");
  const issues = list(ctx.sensor("health")?.attributes?.issues).length;
  const failing = ctx.sensor("mind")?.attributes?.ai?.failing;
  const list2 = [];
  if (alarm) {
    const armed = String(alarm.state).startsWith("armed");
    list2.push([alarm.state === "triggered" ? "r" : armed ? "a" : "", armed || alarm.state === "triggered" ? "mdi:shield-lock" : "mdi:shield-outline", ctx.displayState?.(alarm) || (alarm.state === "disarmed" ? "Alarm off" : String(alarm.state).replace(/^armed_/, "").replaceAll("_", " "))]);
  }
  if (ok(house)) {
    const sleep = house.state === "asleep", awake = house.state === "awake";
    // The enum state is lowercase, but these dashboard keys are uppercase.
    list2.push([sleep ? "b" : "g", sleep ? "mdi:sleep" : "mdi:home-heart",
      sleep ? "ASLEEP" : awake ? "AWAKE" : String(house.state).replaceAll("_", " ")]);
  }
  if (ctx.sensor("likely_room")?.attributes?.quiet_hours === true) list2.push(["b", "mdi:weather-night", "Quiet hours"]);
  if (ctx.sensor("hush")?.state === "on") list2.push(["a", "mdi:volume-off", "Hush"]);
  if (ctx.sensor("guest_mode")?.state === "on") list2.push(["a", "mdi:account-group", "Guest"]);
  list2.push([failing ? "r" : issues ? "a" : "g", "mdi:brain", failing ? "AI failing" : issues ? `${issues} to check` : "AI nominal"]);
  return list2.map(([level, icon, text]) => `<span class="chip ${level}"><ha-icon icon="${icon}"></ha-icon>${esc(text)}</span>`).join("");
}

/* Alarm, doors, inside and outside, and the next bin day: the line along the top. */
export function strip(ctx) {
  const items = [];
  const alarm = ctx.p.alarm.map((id) => ctx.state(id)).find(ok);
  if (alarm) {
    items.push([alarm.state === "disarmed" ? "mdi:shield-off-outline" : "mdi:shield-lock-outline",
      ctx.displayState?.(alarm) || String(alarm.state).replace(/^armed_/, "").replaceAll("_", " "), "Security", alarm.state === "triggered" ? "r" : String(alarm.state).startsWith("armed") ? "b" : "", "action:security"]);
  }
  if (ctx.p.contacts.length) {
    const open = ctx.p.contacts.filter((id) => ctx.state(id)?.state === "on");
    items.push([open.length ? "mdi:door-open" : "mdi:door-closed-lock", open.length ? `${open.length} open` : "All closed", "Doors", open.length ? "a" : "", "action:security"]);
  }
  const climate = ctx.p.climate.map((id) => ctx.state(id)).find(ok);
  if (climate) {
    const heating = climate.attributes?.hvac_action === "heating";
    items.push(["mdi:home-thermometer-outline", degrees(num(climate.attributes?.current_temperature)), heating ? "Inside · heating" : "Inside", heating ? "a" : "", "page:climate"]);
  }
  const weather = ctx.p.weather.map((id) => ctx.state(id)).find(ok);
  if (weather) {
    const icon = {"clear-night":"night", partlycloudy:"partly-cloudy", exceptional:"cloudy-alert"}[weather.state] || weather.state;
    items.push([`mdi:weather-${icon}`, degrees(num(weather.attributes?.temperature)), "Outside", "", "page:weather"]);
  }
  const bin = collection(ctx);
  if (bin) items.push(["mdi:trash-can-outline", bin.days <= 0 ? "Today" : bin.days === 1 ? "Tonight" : `${bin.days} days`, bin.name, bin.days <= 1 ? "a" : "", ""]);
  return items.map(([icon, value, label, level, go]) =>
    `<${go ? `button type="button" data-${go.split(":")[0]}="${go.split(":")[1]}"` : "div"} class="si ${level}"><ha-icon icon="${icon}"></ha-icon><div><b>${esc(value)}</b><span>${esc(label)}</span></div></${go ? "button" : "div"}>`).join("");
}
