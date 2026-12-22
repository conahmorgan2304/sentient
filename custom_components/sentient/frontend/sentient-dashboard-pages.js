/* The Sentient dashboard's full pages: Thermal, Weather, Vision and Mind.
 *
 * Each page is a list of sections ({key, cls, html}); the card keeps one element per section and only redraws the
 * ones whose markup changed, so the weather sky and the knowledge graph keep their motion between updates.
 * Everything comes from the card's profile and the house's own entities: nothing here names a particular house.
 */

const bad = new Set(["unknown", "unavailable", "none", ""]);
const ok = (state) => Boolean(state && !bad.has(String(state.state).toLowerCase()));
const list = (value) => Array.isArray(value) ? value : [];
const num = (value) => { const n = parseFloat(value); return Number.isFinite(n) ? n : NaN; };
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[ch]);
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const round = (value, digits = 0) => Number.isFinite(value) ? value.toFixed(digits) : "—";
const word = (value) => String(value ?? "").replaceAll("_", " ");
const hm = (value, locale) => {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString(locale, {hour:"2-digit", minute:"2-digit"});
};
const section = (key, cls, title, body, tag = "") =>
  ({key, cls, html:`<h2><span class="ttl">${esc(title)}</span>${tag ? `<span class="tag">${esc(tag)}</span>` : ""}</h2><div class="pane-body">${body}</div>`});

export const PAGES_CSS = `
  .pg{display:grid;gap:12px;min-height:100%}
  .pg>.pane{margin:0;min-width:0;display:flex;flex-direction:column}
  .pg>.pane>.pane-body{flex:1;min-height:0}
  .pg .tag{margin-left:auto;order:3;font-size:calc(9px * var(--sentient-dash-text-scale,1));font-weight:700;letter-spacing:1.26px;color:var(--cyan)}
  .pg .tag:empty{display:none}
  .pg h2::after{order:2}
  .pg.climate{grid-template-columns:430px minmax(0,1fr);grid-template-rows:auto minmax(0,1fr)}
  .pg.climate .dial-pane{grid-row:1/3}
  .pg.weather{grid-template-columns:minmax(0,1.05fr) minmax(0,1.5fr) minmax(0,.95fr);grid-template-rows:minmax(0,1fr) minmax(0,.8fr)}
  .pg.weather .sky{grid-row:1/3}
  .pg.weather .hourly{grid-column:2}.pg.weather .daily{grid-column:2;grid-row:2}
  .pg.weather .daylight{grid-column:3}.pg.weather .extra{grid-column:3;grid-row:2}
  .pg.weather .radar{grid-column:2/4;grid-row:1/3}
  .pg.mind{grid-template-columns:minmax(0,.9fr) minmax(0,1.2fr) minmax(0,1fr);grid-template-rows:minmax(0,1fr)}
  .pg.vision{grid-template-columns:minmax(0,1fr);align-content:start}
  .stage.portrait .pg.climate,.stage.portrait .pg.weather,.stage.portrait .pg.mind{grid-template-columns:minmax(0,1fr);grid-template-rows:none}
  .stage.portrait .pg.weather>.pane{grid-column:auto!important;grid-row:auto!important}
  .stage.phone .pg.vision{grid-template-columns:minmax(0,1fr)}
  .stage.phone .pg .chart{height:150px}
  .stage.phone .chart text{font-size:16px}
  .stage.phone .days{gap:4px;height:auto}
  .stage.phone .rooms{grid-template-columns:repeat(2,minmax(0,1fr))}
  .stage.phone .vc{grid-template-columns:repeat(2,minmax(0,1fr))}
  .stage.phone :is(.rd span,.room b .air small,.wst span,.sun span,.sec,.mr span,.vc span,.inc span){font-size:calc(9px * var(--sentient-dash-text-scale,1))}
  .dial{display:block;width:100%;max-width:300px;margin:0 auto}
  .dial .tk{stroke-width:3;stroke-linecap:round}
  .dial .off{stroke:#1d3c47}
  .dial text{fill:#eaffff;text-anchor:middle}
  .dial .big{font-size:calc(44px * var(--sentient-dash-text-scale,1));font-weight:300}
  .dial .sub{font-size:calc(9px * var(--sentient-dash-text-scale,1));letter-spacing:2.7px;fill:var(--muted)}
  .dial .mark{fill:#fff;filter:drop-shadow(0 0 4px #fff)}
  .ctl{display:grid;grid-template-columns:repeat(4,1fr);gap:7px;margin:10px 0 12px}
  .ctl button{height:40px;border:1px solid #1a4451;border-radius:10px;background:#081521;font-weight:750;letter-spacing:1.32px;font-size:calc(11px * var(--sentient-dash-text-scale,1));text-transform:uppercase}
  .ctl button:hover{border-color:var(--cyan);color:var(--cyan)}
  .ctl button.on{border-color:var(--cyan);color:var(--cyan);background:#00fff712}
  .ctl button:disabled{opacity:.35;pointer-events:none}
  .rd{display:grid;grid-template-columns:repeat(3,1fr);gap:7px}
  .rd div{padding:7px 8px;border:1px solid #00fff720;border-radius:10px;background:#00fff706;min-width:0}
  .rd b{display:block;font-size:calc(14px * var(--sentient-dash-text-scale,1));color:#eaffff;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .rd span{display:block;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.5px;color:var(--muted);text-transform:uppercase;margin-top:2px}
  .rooms{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:9px;align-content:start}
  .room{padding:10px;border:1px solid #00fff724;border-radius:13px;background:#00fff707;text-align:left;min-width:0;display:block}
  .room .rh{display:flex;align-items:center;gap:7px;font-size:calc(10px * var(--sentient-dash-text-scale,1));letter-spacing:1px;color:#d4eeff;text-transform:uppercase}
  .room .rh span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .room ha-icon{--mdc-icon-size:17px;color:var(--cyan);flex:none}
  .room b{display:block;font-size:calc(24px * var(--sentient-dash-text-scale,1));font-weight:300;margin:6px 0 2px;color:#eaffff}
  .room b .air{float:right;margin-top:calc(9px * var(--sentient-dash-text-scale,1));font-size:calc(12px * var(--sentient-dash-text-scale,1));font-weight:400;color:#bfe9f5;letter-spacing:0.6px}
  .room b .air small{font-size:calc(8px * var(--sentient-dash-text-scale,1));margin-left:3px;color:var(--muted);letter-spacing:0.8px}
  .room b .air.hi,.room b .air.hi small{color:var(--amber);text-shadow:0 0 6px #ffb02e66}
  .room em{font-style:normal;font-size:calc(9px * var(--sentient-dash-text-scale,1));color:var(--muted);letter-spacing:0.9px}
  .room .br{height:3px;border-radius:2px;background:#00fff71f;margin-top:7px;overflow:hidden}
  .room .br i{display:block;height:100%;background:var(--cyan);box-shadow:0 0 7px var(--cyan)}
  .room.hot ha-icon{color:var(--amber)}.room.hot .br i{background:var(--amber);box-shadow:0 0 7px var(--amber)}
  .room.cold ha-icon{color:#2f9bff}.room.cold .br i{background:#2f9bff;box-shadow:0 0 7px #2f9bff}
  .sky{position:relative;overflow:hidden}
  .sky>.pane-body{display:flex;flex-direction:column}
  .scene{position:relative;flex:1;min-height:200px;border-radius:14px;overflow:hidden;border:1px solid #00fff730}
  .scene>*{position:absolute}
  .scene .orb{width:54px;height:54px;border-radius:50%;left:62%;top:24px}
  .scene.day .orb{background:radial-gradient(circle,#fff6c9,#ffc65a 60%,#ff9a3a);box-shadow:0 0 38px 16px #ffbe5566}
  .scene.night .orb{background:radial-gradient(circle at 36% 36%,#fff,#cfe3ff 62%,#8fa6c8);box-shadow:0 0 30px 10px #9fc0ff44}
  .scene .star{width:2px;height:2px;border-radius:50%;background:#fff;animation:twinkle 3s ease-in-out infinite}
  @keyframes twinkle{0%,100%{opacity:.25}50%{opacity:1}}
  .scene .cl{height:26px;border-radius:26px;background:#dff4ffcc;filter:blur(2px);animation:drift 38s linear infinite}
  .scene.dark .cl{background:#6c8394d0}
  @keyframes drift{from{transform:translateX(-120px)}to{transform:translateX(420px)}}
  .scene .rain{inset:0;overflow:hidden}
  .scene .rain i{position:absolute;top:-20px;width:1.5px;height:14px;background:#9fd8ffaa;animation:fall .8s linear infinite}
  .scene .rain.snow i{width:4px;height:4px;border-radius:50%;background:#fff;animation-duration:3s}
  @keyframes fall{to{transform:translateY(210px)}}
  .scene .flash{inset:0;background:#fff;opacity:0;animation:flash 6s ease-in-out infinite}
  @keyframes flash{0%,92%,100%{opacity:0}94%{opacity:.5}96%{opacity:.1}98%{opacity:.4}}
  .scene .fog{left:0;right:0;height:16px;background:#dff4ff40;filter:blur(6px)}
  .scene .hero{left:14px;bottom:10px;right:14px;display:flex;align-items:flex-end;justify-content:space-between;text-shadow:0 2px 8px #000a}
  .hero .t{font-size:calc(62px * var(--sentient-dash-text-scale,1));font-weight:300;line-height:1;color:#fff}
  .hero .c{text-align:right;font-size:calc(12px * var(--sentient-dash-text-scale,1));letter-spacing:1.68px;text-transform:uppercase;color:#eaffff}
  .hero .c small{display:block;font-size:calc(9px * var(--sentient-dash-text-scale,1));color:#bfe3ee;letter-spacing:0.72px;margin-top:3px;text-transform:none}
  .wst{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:10px}
  .wst div{padding:9px;border:1px solid #00fff722;border-radius:11px;background:#00fff707;display:flex;gap:9px;align-items:center;min-width:0}
  .wst ha-icon{--mdc-icon-size:22px;color:var(--cyan);flex:none}
  .wst b{display:block;font-size:calc(15px * var(--sentient-dash-text-scale,1));color:#eaffff;font-weight:600;white-space:nowrap}
  .wst span{display:block;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.5px;color:var(--muted);text-transform:uppercase}
  .wst .arrow{--mdc-icon-size:20px;transition:transform .6s}
  .chart{display:block;width:100%;height:100%;max-height:300px}
  .chart text{fill:var(--muted);font-size:calc(9px * var(--sentient-dash-text-scale,1));text-anchor:middle}
  .chart .fst{text-anchor:start}
  .chart .tl{fill:none;stroke:var(--cyan);stroke-width:2;filter:drop-shadow(0 0 4px var(--cyan))}
  .chart .ta{fill:url(#tg);opacity:.35}
  .chart .pb{fill:#2f9bff;opacity:.7}
  .chart .gl{stroke:#00fff71a;stroke-width:1}
  .chart .tv{fill:#eaffff;font-weight:700}
  .days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:7px;height:100%}
  .day{padding:8px 4px;border:1px solid #00fff722;border-radius:12px;background:#00fff707;text-align:center;display:flex;flex-direction:column;gap:3px;align-items:center;justify-content:center;min-width:0}
  .day span{font-size:calc(9px * var(--sentient-dash-text-scale,1));letter-spacing:1.26px;color:var(--muted);text-transform:uppercase}
  .day ha-icon{--mdc-icon-size:26px;color:var(--cyan)}
  .day b{font-size:calc(14px * var(--sentient-dash-text-scale,1));color:#eaffff}.day em{font-style:normal;font-size:calc(11px * var(--sentient-dash-text-scale,1));color:var(--muted)}
  .day small{font-size:calc(9px * var(--sentient-dash-text-scale,1));color:#7fd8ff}
  .arc{display:block;width:100%;max-height:120px}
  .arc .path{fill:none;stroke:#00fff72a;stroke-width:2;stroke-dasharray:3 4}
  .arc .done{fill:none;stroke:var(--amber);stroke-width:2.5}
  .arc text{fill:var(--muted);font-size:calc(9px * var(--sentient-dash-text-scale,1))}
  .sun{display:flex;justify-content:space-between;font-size:calc(11px * var(--sentient-dash-text-scale,1));color:#eaffff;margin-top:4px}
  .sun span{color:var(--muted);font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.44px;display:block;text-transform:uppercase}
  .li{display:flex;align-items:center;gap:9px;padding:7px 0;border-bottom:1px solid #23404e;font-size:calc(11px * var(--sentient-dash-text-scale,1));min-width:0}
  .li ha-icon{--mdc-icon-size:18px;color:var(--cyan);flex:none}
  .li b{flex:1;min-width:0;font-weight:600;color:#e6ffff;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .li em{font-style:normal;color:var(--muted);font-size:calc(10px * var(--sentient-dash-text-scale,1));white-space:nowrap}
  /* Mind self-check rows: restore the glyphs, not taller row boxes. */
  .stage.text-compensated .self .li{line-height:13px}
  .stage.text-compensated .self .li em{line-height:12px}
  .li.a ha-icon,.li.a em{color:var(--amber)}.li.r ha-icon,.li.r em{color:#ff4b5c}.li.g ha-icon,.li.g em{color:#3dffa8}
  .note{padding:8px 10px;margin:0 0 7px;border-left:2px solid var(--cyan);background:#00fff708;border-radius:0 9px 9px 0;font-size:calc(11px * var(--sentient-dash-text-scale,1));line-height:1.45;color:#dff9fb;overflow-wrap:anywhere}
  .sec{font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.92px;color:var(--muted);text-transform:uppercase;margin:12px 0 6px}
  .sec:first-child{margin-top:0}
  .rb{padding:7px 12px;border:1px solid #1a4451;border-radius:9px;background:#081521;font-size:calc(10px * var(--sentient-dash-text-scale,1));letter-spacing:1.4px;text-transform:uppercase;font-weight:700}
  .rb:hover{border-color:var(--cyan);color:var(--cyan)}
  .radar iframe{width:100%;height:100%;min-height:380px;border:0;border-radius:12px;background:#02060b}
  .rings{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}
  .mr{text-align:center;position:relative}
  .mr svg{width:100%;max-width:74px;display:block;margin:0 auto}
  .mr .tr{fill:none;stroke:#00fff71a;stroke-width:5}
  .mr .pr{fill:none;stroke:var(--cyan);stroke-width:5;stroke-linecap:round;transform:rotate(-90deg);transform-origin:center;filter:drop-shadow(0 0 3px var(--cyan))}
  .mr.a .pr{stroke:var(--amber);filter:drop-shadow(0 0 3px var(--amber))}
  .mr b{position:absolute;left:0;right:0;top:calc(50% - 18px);font-size:calc(14px * var(--sentient-dash-text-scale,1));color:#eaffff}
  .mr span{display:block;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.2px;color:var(--muted);text-transform:uppercase;margin-top:3px}
  .bar{height:6px;border-radius:3px;background:#00fff71f;overflow:hidden;margin:6px 0}
  .bar i{display:block;height:100%;background:linear-gradient(90deg,#2f9bff,var(--cyan));box-shadow:0 0 8px var(--cyan)}
  .why{font-size:calc(10px * var(--sentient-dash-text-scale,1));color:var(--muted);line-height:1.45}
  .graph{display:block;width:100%;max-height:300px}
  .graph .sp{stroke:#00fff733;stroke-width:1}
  .graph .nd{fill:#00fff714;stroke:var(--cyan);stroke-width:1.3;filter:drop-shadow(0 0 5px #00fff7aa)}
  .graph .nd.core{fill:#00fff733;stroke-width:2}
  .graph text{fill:#d4eeff;font-size:calc(9px * var(--sentient-dash-text-scale,1));text-anchor:middle;letter-spacing:0.9px}
  .graph .cnt{fill:#eaffff;font-size:calc(12px * var(--sentient-dash-text-scale,1));font-weight:700}
  .graph .pulse{animation:pulse 3.2s ease-in-out infinite;transform-origin:center;transform-box:fill-box}
  @keyframes pulse{0%,100%{opacity:.7}50%{opacity:1}}
  .lat{display:flex;align-items:flex-end;gap:5px;height:70px;margin-top:6px}
  .lat i{flex:1;border-radius:3px 3px 0 0;background:linear-gradient(0deg,#2f9bff55,var(--cyan));min-height:3px;position:relative}
  .lat i.slow{background:linear-gradient(0deg,#ffbe5555,var(--amber))}
  .sc{display:grid;grid-template-columns:1fr auto;gap:2px 10px;align-items:center;font-size:calc(11px * var(--sentient-dash-text-scale,1))}
  .vc{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:7px}
  .vc button{display:flex;align-items:center;gap:7px;padding:8px;border:1px solid #00fff724;border-radius:11px;background:#00fff707;text-align:left;min-width:0}
  .vc ha-icon{--mdc-icon-size:19px;color:var(--cyan);flex:none}
  .vc b{display:block;font-size:calc(10.5px * var(--sentient-dash-text-scale,1));color:#e6ffff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .vc span{display:block;font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.28px;color:var(--muted);text-transform:uppercase}
  .vc .x{opacity:.45}.vc .a{border-color:#ffbe5575}.vc .a ha-icon{color:var(--amber)}
  .tl2{display:grid;gap:7px}
  .inc{display:flex;gap:9px;padding:8px 9px;border:1px solid #00fff722;border-radius:11px;background:#00fff706;min-width:0}
  .inc ha-icon{--mdc-icon-size:18px;color:var(--cyan);flex:none;margin-top:1px}
  .inc.a ha-icon{color:var(--amber)}
  .inc div{min-width:0;font-size:calc(10.5px * var(--sentient-dash-text-scale,1));color:#dff9fb;line-height:1.4;overflow-wrap:anywhere}
  .inc span{display:block;font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.44px;color:var(--muted);text-transform:uppercase}
`;

const CONDITION_ICON = {
  "clear-night":"night", cloudy:"cloudy", exceptional:"cloudy-alert", fog:"fog", hail:"hail", lightning:"lightning",
  "lightning-rainy":"lightning-rainy", partlycloudy:"partly-cloudy", pouring:"pouring", rainy:"rainy", snowy:"snowy",
  "snowy-rainy":"snowy-rainy", sunny:"sunny", windy:"windy", "windy-variant":"windy-variant",
};
const icon = (condition, night = false) => `mdi:weather-${night && condition === "sunny" ? "night" : CONDITION_ICON[condition] || "cloudy"}`;
const COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
const bearing = (value) => Number.isFinite(value) ? COMPASS[Math.round(value / 22.5) % 16] : "";

/* ---------------------------------------------------------------- Thermal */
const HEAT = [[10, "#2f9bff"], [15, "#00d9ff"], [19, "#00fff7"], [23, "#ffbe55"], [27, "#ff7a45"], [99, "#ff4b5c"]];
const heatColour = (degrees) => (HEAT.find(([limit]) => limit >= degrees) || HEAT.at(-1))[1];
const point = (angle, radius) => [150 + radius * Math.cos(angle * Math.PI / 180), 150 + radius * Math.sin(angle * Math.PI / 180)];

function dial(current, setpoint, heating, fahrenheit = false) {
  const low = fahrenheit ? 50 : 10, high = fahrenheit ? 86 : 30, ticks = 48;  // 10–30 °C is 50–86 °F
  const at = (temperature) => 135 + clamp((temperature - low) / (high - low), 0, 1) * 270;
  let marks = "";
  for (let i = 0; i < ticks; i++) {
    const temperature = low + i / (ticks - 1) * (high - low);
    const angle = 135 + i / (ticks - 1) * 270;
    const [x1, y1] = point(angle, 106), [x2, y2] = point(angle, 124);
    const lit = Number.isFinite(current) && temperature <= current;
    marks += `<line class="tk${lit ? "" : " off"}" x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}"${lit ? ` stroke="${heatColour(fahrenheit ? (temperature - 32) * 5 / 9 : temperature)}"` : ""}/>`;
  }
  let flag = "";
  if (Number.isFinite(setpoint)) {
    const angle = at(setpoint);
    const [x, y] = point(angle, 132), [a, b] = point(angle - 3.2, 142), [c, d] = point(angle + 3.2, 142);
    flag = `<polygon class="mark" points="${x.toFixed(1)},${y.toFixed(1)} ${a.toFixed(1)},${b.toFixed(1)} ${c.toFixed(1)},${d.toFixed(1)}"/>`;
  }
  return `<svg class="dial" viewBox="0 0 300 300" role="img" aria-label="Temperature dial">${marks}${flag}
    <text class="big" x="150" y="160">${round(current, 1)}°</text>
    <text class="sub" x="150" y="186">${heating ? "HEATING" : "INSIDE"}</text></svg>`;
}

const ROOM_ICONS = [[/bed|sleep|nursery|girl|boy/i, "mdi:bed"], [/living|lounge|sitting/i, "mdi:sofa"], [/kitchen/i, "mdi:chef-hat"],
  [/bath|toilet|shower|wc/i, "mdi:shower"], [/office|study/i, "mdi:desk"], [/hall|landing|stairs/i, "mdi:stairs"],
  [/garage/i, "mdi:garage"], [/garden|outside|shed|hutch/i, "mdi:flower"], [/dining/i, "mdi:silverware-fork-knife"], [/utility|laundry/i, "mdi:washing-machine"]];

export function thermal(ctx) {
  const p = ctx.p;
  const fahrenheit = Boolean(ctx.fahrenheit), celsius = (value) => fahrenheit ? (value - 32) * 5 / 9 : value;  // the limits below are Celsius
  const thermostats = p.climate.map((id) => ctx.state(id)).filter(ok);
  const rooms = p.roomSensors.map((id) => ({id, name:ctx.name(id).replace(/\s*(room\s*)?temperature$/i, ""), temp:num(ctx.state(id)?.state), area:ctx.area(id)}))
    .filter((room) => Number.isFinite(room.temp));
  const readings = [...rooms.map((room) => room.temp), ...thermostats.map((state) => num(state.attributes?.current_temperature)).filter(Number.isFinite)];
  const average = readings.length ? readings.reduce((a, b) => a + b, 0) / readings.length : NaN;
  const setpoints = thermostats.map((state) => num(state.attributes?.temperature)).filter(Number.isFinite);
  const setpoint = setpoints.length ? setpoints.reduce((a, b) => a + b, 0) / setpoints.length : NaN;
  const heating = thermostats.some((state) => state.attributes?.hvac_action === "heating");
  const outside = num(p.weather.map((id) => ctx.state(id)).find(ok)?.attributes?.temperature);
  const humids = p.humidity.map((id) => num(ctx.state(id)?.state)).filter(Number.isFinite);
  const humidity = humids.length ? humids.reduce((a, b) => a + b, 0) / humids.length : NaN;
  const spread = readings.length > 1 ? Math.max(...readings) - Math.min(...readings) : NaN;
  const first = thermostats[0];
  const modes = new Set(thermostats.flatMap((state) => list(state.attributes?.hvac_modes)));
  const auto = ["auto", "heat_cool"].find((mode) => modes.has(mode));
  const target = p.climate.filter((id) => ok(ctx.state(id))).join(",");
  const step = (delta) => Number.isFinite(setpoint) ? (Math.round((setpoint + (fahrenheit ? delta * 2 : delta)) * 2) / 2).toFixed(1) : "";
  const control = (label, attrs, on = false, disabled = false) => `<button type="button" class="${on ? "on" : ""}" ${attrs} data-target="${esc(target)}"${disabled ? " disabled" : ""}>${esc(label)}</button>`;
  const profile = first?.attributes?.preset_mode && first.attributes.preset_mode !== "none" ? word(first.attributes.preset_mode) : first ? word(first.state) : "—";
  const stat = (value, label) => `<div><b>${esc(value)}</b><span>${label}</span></div>`;
  const left = `${dial(average, setpoint, heating, fahrenheit)}
    <div class="ctl">${control("−", `data-call="climate.set_temperature" data-value="${step(-.5)}"`, false, !Number.isFinite(setpoint))}
      ${control(auto && ctx.displayState?.(first, auto) || "AUTO", `data-call="climate.set_hvac_mode" data-mode="${auto || ""}"`, Boolean(auto) && first?.state === auto, !auto)}
      ${control(ctx.displayState?.(first, "heat") || "HEAT", `data-call="climate.set_hvac_mode" data-mode="heat"`, first?.state === "heat", !modes.has("heat"))}
      ${control("+", `data-call="climate.set_temperature" data-value="${step(.5)}"`, false, !Number.isFinite(setpoint))}</div>
    <div class="rd">${stat(round(average, 1) + "°", "House average")}${stat(round(outside, 1) + "°", "Outside")}${stat(Number.isFinite(humidity) ? Math.round(humidity) + "%" : "—", "Humidity")}
      ${stat(round(setpoint, 1) + "°", "Setpoint")}${stat(Number.isFinite(spread) ? round(spread, 1) + "°" : "—", "Variance")}${stat(profile, "Profile")}</div>`;
  const humidityFor = (room) => {
    const match = p.humidity.find((id) => ctx.area(id) && ctx.area(id) === room.area);
    const value = num(ctx.state(match)?.state);
    return Number.isFinite(value) ? Math.round(value) + "%" : "";
  };
  // The room's air, while the air coach is on: carbon dioxide first, else fine dust; amber from the coach's limit.
  const airFor = (room) => {
    if (!room.area) return "";
    for (const [kind, label] of [["carbon_dioxide", "CO₂"], ["pm25", "PM2.5"]]) {
      const match = list(p.air).find((id) => ctx.area(id) === room.area && ctx.state(id)?.attributes?.device_class === kind && Number.isFinite(num(ctx.state(id)?.state)));
      if (!match) continue;
      const value = num(ctx.state(match).state), limit = num(p.airLimits?.[kind === "pm25" ? "pm25" : "co2"]);
      return `<span class="air${Number.isFinite(limit) && value >= limit ? " hi" : ""}">${Math.round(value)}<small>${label}</small></span>`;
    }
    return "";
  };
  const grid = rooms.length ? `<div class="rooms">${rooms.map((room) => {
    const symbol = (ROOM_ICONS.find(([test]) => test.test(room.name + " " + room.area)) || [0, "mdi:thermometer"])[1];
    const level = celsius(room.temp) >= 24 ? "hot" : celsius(room.temp) <= 16 ? "cold" : "";
    return `<button type="button" class="room ${level}" data-entity="${esc(room.id)}"><div class="rh"><ha-icon icon="${symbol}"></ha-icon><span>${esc(room.name)}</span></div>
      <b>${round(room.temp, 1)}°${airFor(room)}</b><em>${humidityFor(room) ? `${esc(humidityFor(room))} <span>Humidity</span>` : "&nbsp;"}</em><div class="br"><i style="width:${clamp((celsius(room.temp) - 10) / 20 * 100, 4, 100).toFixed(0)}%"></i></div></button>`;
  }).join("")}</div>` : "<p>No room temperature sensors selected.</p>";
  return [
    section("dial", "dial-pane", "Thermal Core", thermostats.length || rooms.length ? left : "<p>No thermostats selected.</p>", heating ? "Heating" : ""),
    section("rooms", "rooms-pane", "Rooms", grid, rooms.length ? String(rooms.length) : ""),
    section("thermostats", "stats-pane", "Thermostats", thermostats.length ? thermostats.map((state) => {
      const heat = state.attributes?.hvac_action === "heating";
      return `<button type="button" class="li ${heat ? "a" : ""}" style="width:100%;background:none;border:0;border-bottom:1px solid #23404e;text-align:left" data-entity="${esc(state.entity_id)}"><ha-icon icon="${heat ? "mdi:fire" : "mdi:thermostat"}"></ha-icon><b>${esc(ctx.name(state.entity_id))}</b>
        <em>${round(num(state.attributes?.current_temperature), 1)}° → ${round(num(state.attributes?.temperature), 1)}° · ${esc(word(state.attributes?.hvac_action || state.state))}</em></button>`;
    }).join("") : "<p>No thermostats selected.</p>"),
  ];
}

/* ---------------------------------------------------------------- Weather */
function scene(ctx, weather, night) {
  const condition = weather?.state || "";
  const wet = /rain|pouring|lightning|hail/.test(condition), snow = /snow/.test(condition);
  const cloudy = /cloud|rain|pouring|lightning|snow|fog|hail|exceptional/.test(condition);
  const dark = /pouring|lightning|hail|exceptional/.test(condition) || (wet && night);
  const sky = night ? (cloudy ? "#0b1520,#14202d" : "#050b18,#101d38") : wet ? "#3b5568,#6b8799" : cloudy ? "#456a86,#8fb2c8" : "#1f6aa8,#6fc2f0";
  const [from, to] = sky.split(",");
  let html = `<div class="scene ${night ? "night" : "day"}${dark ? " dark" : ""}" style="background:linear-gradient(180deg,${from},${to})">`;
  if (night && !cloudy) for (let i = 0; i < 26; i++) html += `<i class="star" style="left:${(i * 37) % 97}%;top:${(i * 53) % 70}%;animation-delay:-${(i % 7) * .4}s"></i>`;
  if (!(wet || snow) || /partly|sunny|clear/.test(condition)) html += `<i class="orb"></i>`;
  const clouds = /partlycloudy/.test(condition) ? 2 : cloudy ? 5 : 0;
  for (let i = 0; i < clouds; i++) html += `<i class="cl" style="top:${14 + (i * 23) % 70}px;width:${70 + (i * 29) % 60}px;animation-duration:${30 + i * 9}s;animation-delay:-${i * 8}s"></i>`;
  if (wet || snow) {
    html += `<div class="rain${snow ? " snow" : ""}">${Array.from({length:/pouring/.test(condition) ? 44 : 26}, (_, i) =>
      `<i style="left:${(i * 41) % 100}%;animation-delay:-${((i * 17) % 10) / 10}s;animation-duration:${(snow ? 2.4 : .55) + (i % 5) * .12}s"></i>`).join("")}</div>`;
  }
  if (/lightning/.test(condition)) html += `<i class="flash"></i>`;
  if (/fog/.test(condition)) html += [40, 70, 100, 130].map((top) => `<i class="fog" style="top:${top}px"></i>`).join("");
  const feels = num(weather?.attributes?.apparent_temperature);
  const chance = num(ctx.hourly?.[0]?.precipitation_probability);
  html += `<div class="hero"><span class="t">${round(num(weather?.attributes?.temperature), 1)}°</span>
    <span class="c">${esc(ctx.displayState?.(weather) || word(condition) || "—")}<small>${Number.isFinite(feels) ? `Feels like ${round(feels, 1)}°` : ""}${Number.isFinite(chance) ? ` · ${Math.round(chance)}% chance of rain` : ""}</small></span></div></div>`;
  return html;
}

function hourlyChart(ctx) {
  const rows = list(ctx.hourly).slice(0, 24).filter((row) => Number.isFinite(num(row.temperature)));
  if (rows.length < 2) return "<p>Hourly forecast unavailable.</p>";
  const w = 560, h = 240, left = 14, top = 22, bottom = 30, span = w - 2 * left;
  const temps = rows.map((row) => num(row.temperature));
  const low = Math.min(...temps) - 1, high = Math.max(...temps) + 1;
  const x = (i) => left + i / (rows.length - 1) * span;
  const y = (value) => top + (1 - (value - low) / (high - low)) * (h - top - bottom - 20);
  const path = temps.map((value, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(value).toFixed(1)}`).join("");
  const rain = rows.map((row, i) => {
    const amount = num(row.precipitation), chance = num(row.precipitation_probability);
    const level = Number.isFinite(chance) ? chance / 100 : Number.isFinite(amount) ? clamp(amount / 4, 0, 1) : 0;
    return level > 0.02 ? `<rect class="pb" x="${(x(i) - 5).toFixed(1)}" y="${(h - bottom - level * 38).toFixed(1)}" width="10" height="${(level * 38).toFixed(1)}" rx="2"/>` : "";
  }).join("");
  const labels = rows.map((row, i) => i % 4 === 0
    ? `<text${i ? "" : ' class="fst"'} x="${(i ? x(i) : 0).toFixed(1)}" y="${h - 10}">${esc(hm(row.datetime, ctx.locale).replace(/^0/, ""))}</text><text class="tv" x="${x(i).toFixed(1)}" y="${(y(temps[i]) - 8).toFixed(1)}">${Math.round(temps[i])}°</text>` : "").join("");
  return `<svg class="chart" viewBox="0 0 ${w} ${h}"><defs><linearGradient id="tg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#00fff7"/><stop offset="1" stop-color="#00fff700"/></linearGradient></defs>
    <line class="gl" x1="${left}" x2="${w - left}" y1="${h - bottom}" y2="${h - bottom}"/>${rain}<path class="ta" d="${path}L${x(rows.length - 1).toFixed(1)},${h - bottom}L${left},${h - bottom}Z"/><path class="tl" d="${path}"/>${labels}</svg>`;
}

function daylight(ctx) {
  const sun = ctx.state("sun.sun");
  if (!ok(sun)) return "<p>No sun entity available.</p>";
  const rising = new Date(sun.attributes?.next_rising).getTime(), setting = new Date(sun.attributes?.next_setting).getTime();
  const up = sun.state === "above_horizon";
  const set = Number.isFinite(setting) ? setting : ctx.now;
  const rise = up && Number.isFinite(rising) ? rising - 864e5 : rising;
  const share = up && Number.isFinite(rise) ? clamp((ctx.now - rise) / (set - rise), 0, 1) : 0;
  const angle = 180 + share * 180;
  const [x, y] = [100 + 80 * Math.cos(angle * Math.PI / 180), 100 + 80 * Math.sin(angle * Math.PI / 180)];
  const arc = (to) => { const [ex, ey] = [100 + 80 * Math.cos(to * Math.PI / 180), 100 + 80 * Math.sin(to * Math.PI / 180)]; return `M20,100 A80,80 0 0 1 ${ex.toFixed(1)},${ey.toFixed(1)}`; };
  return `<svg class="arc" viewBox="0 0 200 116"><path class="path" d="M20,100 A80,80 0 0 1 180,100"/>${up ? `<path class="done" d="${arc(angle)}"/><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6" fill="#ffbe55" style="filter:drop-shadow(0 0 6px #ffbe55)"/>` : ""}
    <line x1="10" x2="190" y1="100" y2="100" stroke="#00fff733"/></svg>
    <div class="sun"><div><span>Sunrise</span>${hm(up ? rise : rising, ctx.locale)}</div><div style="text-align:right"><span>Sunset</span>${hm(up ? set : setting, ctx.locale)}</div></div>`;
}

export function weather(ctx) {
  const p = ctx.p;
  const entity = p.weather.map((id) => ctx.state(id)).find(ok);
  if (!entity) return [section("none", "sky", "Current Conditions", "<p>No weather entity selected.</p>")];
  const a = entity.attributes || {};
  const night = ctx.state("sun.sun")?.state === "below_horizon" || entity.state === "clear-night";
  const wind = num(a.wind_speed), bear = num(a.wind_bearing);
  const stat = (symbol, value, label, extra = "") => `<div><ha-icon icon="${symbol}"${extra}></ha-icon><p style="margin:0"><b>${esc(value)}</b><span>${label}</span></p></div>`;
  const stats = `<div class="wst">${stat("mdi:navigation", Number.isFinite(wind) ? `${Math.round(wind)} ${a.wind_speed_unit || ""} ${bearing(bear)}`.trim() : "—", "Wind",
      ` class="arrow" style="transform:rotate(${Number.isFinite(bear) ? bear + 180 : 0}deg)"`)}
    ${stat("mdi:water-percent", Number.isFinite(num(a.humidity)) ? Math.round(num(a.humidity)) + "%" : "—", "Humidity")}
    ${stat("mdi:gauge", Number.isFinite(num(a.pressure)) ? `${Math.round(num(a.pressure))} ${a.pressure_unit || ""}`.trim() : "—", "Pressure")}
    ${stat("mdi:cloud-outline", Number.isFinite(num(a.cloud_coverage)) ? Math.round(num(a.cloud_coverage)) + "%" : "—", "Cloud")}
    ${Number.isFinite(num(a.uv_index)) ? stat("mdi:sun-wireless-outline", round(num(a.uv_index), 0), "UV") : ""}</div>`;
  const sections = [section("sky", "sky", "Current Conditions", scene(ctx, entity, night) + stats, ctx.name(entity.entity_id))];
  if (ctx.radar) {
    const lat = num(ctx.latitude), lon = num(ctx.longitude);
    const frame = Number.isFinite(lat) && Number.isFinite(lon)
      ? `<iframe title="Rain radar" loading="lazy" referrerpolicy="no-referrer" sandbox="allow-scripts allow-same-origin" src="https://embed.windy.com/embed2.html?lat=${lat.toFixed(2)}&lon=${lon.toFixed(2)}&zoom=8&level=surface&overlay=radar&menu=&message=&marker=true&calendar=now&pressure=&type=map&location=coordinates&detail=&metricWind=default&metricTemp=default&radarRange=-1"></iframe>`
      : "<p>The house location is not set.</p>";
    sections.push(section("radar", "radar", "Rain Radar", `<div style="margin-bottom:8px"><button type="button" class="rb" data-radar="off">Close radar</button></div>${frame}`, "windy.com"));
    return sections;
  }
  sections.push(section("hourly", "hourly", "Next 24 Hours", hourlyChart(ctx), "Temp · Rain"));
  const days = list(ctx.forecast).slice(0, 7).map((day) => {
    const date = new Date(day.datetime);
    const chance = num(day.precipitation_probability), amount = num(day.precipitation);
    return `<div class="day"><span>${Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString(ctx.locale, {weekday:"short"})}</span><ha-icon icon="${icon(day.condition)}"></ha-icon>
      <b>${round(num(day.temperature), 0)}°</b><em>${round(num(day.templow), 0)}°</em><small>${Number.isFinite(chance) ? Math.round(chance) + "%" : Number.isFinite(amount) ? round(amount, 1) + " mm" : "&nbsp;"}</small></div>`;
  }).join("");
  sections.push(section("daily", "daily", "7-day Outlook", days ? `<div class="days">${days}</div>` : "<p>Daily forecast unavailable.</p>", ""));
  sections.push(section("daylight", "daylight", "Daylight", daylight(ctx) + `<div style="margin-top:12px"><button type="button" class="rb" data-radar="on">Show rain radar</button></div>`));
  const bins = p.collections.map((id) => {
    const state = ctx.state(id);
    const key = Object.keys(state?.attributes || {}).find((name) => /^\d{4}-\d{2}-\d{2}$/.test(name));
    if (!key) return "";
    const today = new Date(ctx.now); today.setHours(0, 0, 0, 0);
    const days = Math.round((new Date(key + "T00:00:00") - today) / 864e5);
    return `<div class="li ${days <= 1 ? "a" : ""}"><ha-icon icon="mdi:trash-can-outline"></ha-icon><b>${esc(String(state.attributes.friendly_name || id).replace(/^waste collection schedule\s*/i, ""))}</b><em>${days <= 0 ? "Today" : days === 1 ? "Tomorrow" : new Date(key).toLocaleDateString(ctx.locale, {weekday:"short", day:"numeric", month:"short"})}</em></div>`;
  }).join("");
  const notes = list(ctx.sensor("mind")?.attributes?.thoughts).map((item) => String(item?.text || item))
    .filter((text) => /rain|wind|weather|cold|frost|ice|sun|storm|forecast|umbrella|warm|heat|snow|wet|dry/i.test(text)).slice(0, 3);
  sections.push(section("extra", "extra", "Outlook Notes",
    `${bins ? `<div class="sec">Collections</div>${bins}` : ""}<div class="sec">Sentient notes</div>${notes.map((text) => `<div class="note">${esc(text)}</div>`).join("") || "<p>Nothing notable in the forecast.</p>"}
`));
  return sections;
}

/* ---------------------------------------------------------------- Mind */
const mindRing = (fraction, value, label, level = "") => {
  const length = 2 * Math.PI * 30;
  return `<div class="mr ${level}"><svg viewBox="0 0 74 74"><circle class="tr" cx="37" cy="37" r="30"/><circle class="pr" cx="37" cy="37" r="30" stroke-dasharray="${(clamp(Number.isFinite(fraction) ? fraction : 0, 0, 1) * length).toFixed(1)} ${length.toFixed(1)}"/></svg><b>${esc(value)}</b><span>${label}</span></div>`;
};

function knowledge(counts) {
  const nodes = counts.filter(([, count]) => count > 0);
  const middle = [150, 120];
  let html = "";
  nodes.forEach(([label, count], i) => {
    const angle = -90 + i * 360 / nodes.length;
    const [x, y] = [middle[0] + 98 * Math.cos(angle * Math.PI / 180) * 1.12, middle[1] + 86 * Math.sin(angle * Math.PI / 180)];
    const radius = clamp(9 + Math.sqrt(count) * 2.6, 11, 26);
    html += `<line class="sp" x1="${middle[0]}" y1="${middle[1]}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}"/>
      <g class="pulse" style="animation-delay:-${(i * .45).toFixed(2)}s"><circle class="nd" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${radius.toFixed(1)}"/><text class="cnt" x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}">${count}</text>
      <text x="${x.toFixed(1)}" y="${(y + radius + 11).toFixed(1)}">${esc(label)}</text></g>`;
  });
  return `<svg class="graph" viewBox="0 0 300 240" role="img" aria-label="Knowledge graph"><circle class="nd core" cx="${middle[0]}" cy="${middle[1]}" r="22"/><circle cx="${middle[0]}" cy="${middle[1]}" r="8" fill="#00fff7" style="filter:drop-shadow(0 0 8px #00fff7)"/>${html}</svg>`;
}

export function mind(ctx) {
  const m = ctx.sensor("mind")?.attributes || {};
  const reliability = m.reliability || {}, test = m.self_test || {}, quality = m.conversation_quality || {};
  const clean = typeof reliability.clean_rate === "number" ? reliability.clean_rate : NaN;
  const understood = typeof quality.clarification_rate === "number" ? 1 - quality.clarification_rate : NaN;
  const status = list(m.self?.status);
  const level = (value) => /ok|ready|on|good|fine/i.test(value) ? "g" : /limit|part|slow|wait/i.test(value) ? "a" : /off|down|fail|broken|missing/i.test(value) ? "r" : "";
  const checks = status.slice(0, 10).map((row) => `<div class="li ${level(row.status)}"><ha-icon icon="${level(row.status) === "g" ? "mdi:check-circle-outline" : level(row.status) === "r" ? "mdi:alert-circle-outline" : "mdi:minus-circle-outline"}"></ha-icon><b>${esc(row.name)}</b><em>${esc(row.status === "limited" ? "LIMITED" : word(row.status))}</em></div>`).join("")
    || `<div class="li ${m.ai?.failing ? "r" : "g"}"><ha-icon icon="mdi:brain"></ha-icon><b>AI jobs today</b><em>${esc(m.ai?.today ?? "—")}</em></div>`;
  const authority = m.cognitive_authority?.progress || null;
  const trust = authority && authority.household_needed ? clamp(authority.household_reviewed / authority.household_needed, 0, 1) : NaN;
  const left = `<div class="sec">System self-check</div>${checks}
    <div class="sec">Reasoning quality</div><div class="rings">
      ${mindRing(clean, Number.isFinite(clean) ? Math.round(clean * 100) + "%" : "—", "Clean", clean < .9 ? "a" : "")}
      ${mindRing(test.total ? test.right / test.total : NaN, test.total ? `${test.right}/${test.total}` : "—", `Self-test${test.unverified ? `<br>${esc(test.unverified)} not verified` : ""}`, test.total && test.right !== test.total ? "a" : "")}
      ${mindRing(understood, Number.isFinite(understood) ? Math.round(understood * 100) + "%" : "—", "Understood")}</div>
    ${authority ? `<div class="sec">Autonomy earned</div><div class="bar"><i style="width:${(Number.isFinite(trust) ? trust * 100 : 0).toFixed(0)}%"></i></div>
      <div class="why">${m.cognitive_authority.earned ? "Earned" : esc(list(m.cognitive_authority.why)[0] || "Learning from your reviews")}</div>` : ""}`;
  const counts = [["Lessons", list(m.lessons).length], ["Chats", list(m.recent_conversations).length || list(m.voice_sessions).length], ["Incidents", list(m.security_incidents).length],
    ["Visits", list(ctx.sensor("visitors")?.attributes?.recent).length], ["Appliances", list(m.appliances).length], ["Questions", list(m.wondering).length + list(m.asked).length],
    ["Thoughts", list(m.thoughts).length], ["Style", list(m.style_notes).length]];
  const times = list(m.voice_timings).map((row) => num(row.total_ms)).filter(Number.isFinite).slice(0, 10).reverse();
  const slowest = Math.max(1, ...times);
  const latency = times.length ? `<div class="sec">Response time</div><div class="lat">${times.map((value) => `<i class="${value > 4000 ? "slow" : ""}" style="height:${(value / slowest * 100).toFixed(0)}%" title="${Math.round(value)} ms"></i>`).join("")}</div>
    <div class="why">${(times.reduce((a, b) => a + b, 0) / times.length / 1000).toFixed(1)} s average over the last ${times.length}</div>` : "";
  const notes = (items, empty) => list(items).slice(0, 6).map((item) => `<div class="note">${esc(item?.text || item?.question || item)}</div>`).join("") || `<p>${empty}</p>`;
  const right = `<div class="sec">Current thoughts</div>${notes(m.thoughts, "No recent thoughts.")}
    <div class="sec">Learned overnight</div>${notes(m.learned_overnight, "Nothing new overnight.")}
    <div class="sec">Lessons learned</div>${notes(m.lessons, "No recent lessons.")}
    <div class="sec">Curious about</div>${notes(m.wondering, "Nothing right now.")}`;
  return [
    section("self", "self", "Self-awareness", left, m.ai?.failing ? "Degraded" : "Nominal"),
    section("graph", "graph-pane", "Knowledge Graph", knowledge(counts) + latency),
    section("thinking", "thinking", "Thoughts and Lessons", right),
  ];
}

/* ---------------------------------------------------------------- Vision */
export function vision(ctx) {
  const p = ctx.p;
  const cameras = p.cameras.map((id) => {
    const state = ctx.state(id);
    const live = ok(state);
    return `<button type="button" data-entity="${esc(id)}" class="${live ? "" : "x"}"><ha-icon icon="${live ? "mdi:cctv" : "mdi:cctv-off"}"></ha-icon><div style="min-width:0"><b>${esc(ctx.name(id))}</b><span>${live ? word(state.state) : "Offline"}</span></div></button>`;
  }).join("");
  const detectors = p.visionSensors.map((id) => {
    const on = ctx.state(id)?.state === "on";
    return `<button type="button" data-entity="${esc(id)}" class="${on ? "a" : ""}"><ha-icon icon="${on ? "mdi:account-alert" : "mdi:account-check-outline"}"></ha-icon><div style="min-width:0"><b>${esc(ctx.name(id).replace(/\s*(person )?occupancy$/i, ""))}</b><span>${on ? "Person" : ok(ctx.state(id)) ? "Clear" : "Offline"}</span></div></button>`;
  }).join("");
  const incidents = list(ctx.sensor("mind")?.attributes?.security_incidents).slice(0, 6).map((row) => {
    const names = [...new Set(list(row.sources).filter((name) => !/zone\d/.test(name)).map((name) => String(ctx.state(name)?.attributes?.friendly_name || name).replace(/ (person )?occupancy$/i, "")))].slice(0, 3).join(" · ");
    return `<div class="inc ${row.stage === "resolved" ? "" : "a"}"><ha-icon icon="mdi:shield-search"></ha-icon><div><span>${esc(word(row.stage || "incident"))} · ${hm(row.start, ctx.locale)}</span>${esc(names || "Camera activity")}</div></div>`;
  }).join("");
  const visits = list(ctx.sensor("visitors")?.attributes?.recent).slice(0, 6).map((row) => {
    const caption = row.written_description || row.description;
    return `<div class="inc ${row.parcel ? "a" : ""}"><ha-icon icon="${row.parcel ? "mdi:package-variant-closed" : "mdi:doorbell-video"}"></ha-icon><div><span>${row.parcel ? "Parcel" : "Visitor"} · ${hm(row.time, ctx.locale)}</span><div${caption ? " data-no-i18n" : ""}>${esc(caption || "Activity at the door")}</div></div></div>`;
  }).join("");
  return [
    section("cameras", "cams", "Vision Intel", cameras ? `<div class="vc">${cameras}</div>` : "<p>No cameras available.</p>", `${p.cameras.filter((id) => ok(ctx.state(id))).length}/${p.cameras.length}`),
    section("detect", "detect", "Person Detection", detectors ? `<div class="vc">${detectors}</div>` : "<p>No detector entities selected.</p>"),
    section("incidents", "incidents", "Incident Review", incidents ? `<div class="tl2">${incidents}</div>` : "<p>No recent incidents.</p>"),
    section("visits", "visits", "Recent Visits", visits ? `<div class="tl2">${visits}</div>` : "<p>No recent visits.</p>"),
  ];
}

export const PAGES = {climate:thermal, weather, mind, cameras:vision};
