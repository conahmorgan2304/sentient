/* The Sentient dashboard's pop-ups: what opens when a tile is pressed.
 *
 * Each one is laid out like the Sentient command centre it grew from: a radar and the perimeter for Security, big
 * readings and a thermal map for Climate, switch tiles for Lights and Devices, readings and bins for Outside, and
 * the status of Sentient itself. Pure functions: they take what the card already knows about the house (its profile
 * and the state lookup) and return HTML. Nothing here names a particular house; every entity comes from the profile
 * and anything the house doesn't have is left out.
 */

import { healthRow } from "./sentient-dashboard-panes.js";

const unavailable = new Set(["unknown", "unavailable", "none", ""]);
const ok = (state) => Boolean(state && !unavailable.has(String(state.state).toLowerCase()));
const list = (value) => Array.isArray(value) ? value : [];
const num = (value) => { const n = parseFloat(value); return Number.isFinite(n) ? n : NaN; };
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[ch]);
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const degrees = (value, digits = 1) => Number.isFinite(value) ? value.toFixed(digits) : "—";
const word = (value) => String(value ?? "").replaceAll("_", " ");
const clock = (value, locale) => {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString(locale, {hour:"2-digit", minute:"2-digit"});
};
// times from the Mind sensor are ISO strings or seconds since 1970
const instant = (value) => typeof value === "number" ? new Date(value < 1e12 ? value * 1000 : value) : new Date(value);
const ago = (time, now) => {
  const minutes = Math.max(0, Math.floor((now - new Date(time).getTime()) / 60000));
  if (!Number.isFinite(minutes)) return "—";
  return minutes < 1 ? "NOW" : minutes < 60 ? minutes + "m" : minutes < 1440 ? Math.floor(minutes / 60) + "h" : Math.floor(minutes / 1440) + "d";
};
const compass = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

// What a pressed tile can switch: the domains that have one on/off action, and the service that does it.
export const TOGGLE = {
  light:"homeassistant.toggle", switch:"homeassistant.toggle", fan:"homeassistant.toggle", humidifier:"homeassistant.toggle",
  input_boolean:"homeassistant.toggle", water_heater:"homeassistant.toggle", climate:"climate.toggle", cover:"cover.toggle",
  media_player:"media_player.toggle",
};
// What "all off" may switch off, by domain: nothing that locks, opens or plays.
export const OFF = {light:"light.turn_off", switch:"switch.turn_off", fan:"fan.turn_off", humidifier:"humidifier.turn_off", water_heater:"water_heater.turn_off", climate:"climate.turn_off"};

const isOn = (state, id) => {
  if (!ok(state)) return false;
  const domain = id.split(".", 1)[0];
  if (domain === "vacuum") return state.state === "cleaning";
  if (domain === "cover") return state.state === "open" || state.state === "opening";
  if (domain === "media_player") return ["on", "playing", "buffering"].includes(state.state);
  if (domain === "climate" || domain === "water_heater") return state.state !== "off";
  return state.state === "on";
};

const ICONS = {
  light:["mdi:lightbulb-on", "mdi:lightbulb-outline"], switch:["mdi:toggle-switch", "mdi:toggle-switch-off-outline"],
  fan:["mdi:fan", "mdi:fan-off"], climate:["mdi:radiator", "mdi:radiator-off"], water_heater:["mdi:kettle-steam", "mdi:kettle-outline"],
  vacuum:["mdi:robot-vacuum", "mdi:robot-vacuum"], cover:["mdi:window-shutter-open", "mdi:window-shutter"], media_player:["mdi:speaker", "mdi:speaker-off"],
  humidifier:["mdi:air-humidifier", "mdi:air-humidifier-off"], lock:["mdi:lock-open-variant", "mdi:lock"],
};
const iconFor = (id, on, state) => state?.attributes?.icon || (ICONS[id.split(".", 1)[0]] || ["mdi:circle-slice-8", "mdi:circle-outline"])[on ? 0 : 1];

/* One switch tile: the name, and ON / OFF / the brightness. Tap to switch, press and hold for more. */
export function tile(ctx, id) {
  const state = ctx.state(id);
  const on = isOn(state, id);
  const domain = id.split(".", 1)[0];
  const brightness = num(state?.attributes?.brightness);
  let label;
  if (!ok(state)) label = "Offline";
  else if (domain === "light" && on && Number.isFinite(brightness)) label = Math.round(brightness / 2.55) + "%";
  else if (domain === "climate" || domain === "water_heater") label = on ? word(ctx.displayState?.(state) || state.state) : "OFF";
  else if (domain === "vacuum") label = word(ctx.displayState?.(state) || state.state);
  else label = on ? "On" : "OFF";
  const action = TOGGLE[domain] ? `data-toggle="${esc(id)}"` : domain === "vacuum" ? `data-vacuum="${esc(id)}"` : `data-entity="${esc(id)}"`;
  return `<button type="button" class="pp-tl ${on ? "on" : ""} ${ok(state) ? "" : "x"}" ${action} data-hold="${esc(id)}">
    <ha-icon icon="${esc(iconFor(id, on, state))}"></ha-icon><span><b>${esc(ctx.name(id))}</b><i>${esc(label)}</i></span></button>`;
}

const sectionTitle = (text) => `<div class="pp-lb pp-sec">${text}</div>`;

/* The Lights and Devices pop-ups: tiles grouped as the house groups them, and one button for all of them. */
export function grouped(key, ctx) {
  const groups = ctx.p.drawerGroups[key].filter((group) => group.entities.length);
  const everything = groups.flatMap((group) => group.entities);
  const off = [...new Set(everything.filter((id) => OFF[id.split(".", 1)[0]] && isOn(ctx.state(id), id)))];
  const bar = `<div class="pp-row"><button type="button" class="pp-btn on" data-all-off="${esc(key)}"${off.length ? "" : " disabled"}>
    <ha-icon icon="${key === "lights" ? "mdi:lightbulb-group-off" : "mdi:power-plug-off"}"></ha-icon>${key === "lights" ? "All off" : "All devices off"}</button></div>`;
  const sections = groups.map((group) => `<section class="entity-group"><h3>${esc(group.title)}</h3><div class="pp-tiles">${group.entities.map((id) => tile(ctx, id)).join("")}</div></section>`).join("");
  return bar + (sections || "<p>No devices selected for this view.</p>") + (everything.length ? `<div class="pp-hint">Tap to switch on or off · press and hold for more</div>` : "");
}

/* ---------------------------------------------------------------- Security */
const KINDS = [[/window/i, "window", "mdi:window-closed-variant", "mdi:window-open-variant"], [/gate|fence/i, "gate", "mdi:gate", "mdi:gate-open"],
  [/garage/i, "garage", "mdi:garage", "mdi:garage-open"]];
function kindOf(id, state) {
  const hit = KINDS.find(([test]) => test.test(id + " " + (state?.attributes?.friendly_name || "")) || test.test(state?.attributes?.device_class || ""));
  return hit ? {kind:hit[1], shut:hit[2], open:hit[3]} : {kind:"door", shut:"mdi:door-closed", open:"mdi:door-open"};
}
const shortName = (name) => String(name).replace(/\s*(door|window|sensor|contact)s?$/i, "").trim() || String(name);

function radar(ctx, contacts) {
  const R = 118, c = 140;
  const dots = contacts.map((contact, i) => {
    const angle = -Math.PI / 2 + i * Math.PI * 2 / contacts.length;
    const radius = contact.kind === "window" ? R * .6 : R * .9;
    const x = c + radius * Math.cos(angle), y = c + radius * Math.sin(angle);
    const lx = c + (radius + 17) * Math.cos(angle), ly = c + (radius + 14) * Math.sin(angle) + 3;
    const cls = !contact.ok ? "x" : contact.open ? "o" : "";
    return `<g class="rd ${cls}"><circle class="pulse" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="5"/><circle class="dot" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${contact.open ? 4.5 : 3}"/>
      <text x="${clamp(lx, 34, 246).toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="middle">${esc(shortName(contact.name).slice(0, 14).toUpperCase())}</text></g>`;
  }).join("");
  return `<svg class="pp-radar" viewBox="0 0 280 280" role="img" aria-hidden="true"><circle cx="${c}" cy="${c}" r="${R}" class="ring"/><circle cx="${c}" cy="${c}" r="${R * .6}" class="ring"/>
    <circle cx="${c}" cy="${c}" r="${R * .3}" class="ring"/><path d="M${c} ${c - R - 10}V${c + R + 10}M${c - R - 10} ${c}H${c + R + 10}" class="cross"/>
    <g class="sweep"><path d="M${c} ${c}L${c} ${c - R}A${R} ${R} 0 0 0 ${(c - R * Math.sin(.9)).toFixed(1)} ${(c - R * Math.cos(.9)).toFixed(1)}Z"/></g>${dots}<circle cx="${c}" cy="${c}" r="3" class="hub"/></svg>`;
}

export function security(ctx) {
  const p = ctx.p;
  const contacts = p.contacts.map((id) => {
    const state = ctx.state(id);
    const kind = kindOf(id, state);
    return {id, state, name:ctx.name(id), ok:ok(state), open:state?.state === "on", kind:kind.kind, openIcon:kind.open, shutIcon:kind.shut};
  });
  const open = contacts.filter((contact) => contact.open).length;
  const alarmId = p.alarm.find((id) => ok(ctx.state(id))) || p.alarm[0];
  const alarm = ctx.state(alarmId);
  const armed = alarm && alarm.state !== "disarmed";
  const by = alarm?.attributes?.changed_by;
  const rows = contacts.map((contact) => `<button type="button" class="pp-li ${contact.open ? "a" : ""} ${contact.ok ? "" : "x"}" data-entity="${esc(contact.id)}">
    <ha-icon icon="${contact.open ? contact.openIcon : contact.shutIcon}"></ha-icon><b>${esc(contact.name)}</b>
    <em>${contact.ok ? (contact.open ? "Open" : "Closed") + " · " + esc(ago(contact.state.last_changed, ctx.now)) : "Offline"}</em></button>`).join("");
  const motion = list(p.motion).map((id) => ({id, state:ctx.state(id)})).filter((item) => item.state);
  const incident = list(ctx.sensor("mind")?.attributes?.security_incidents)[0];
  const incidentHtml = incident ? `${sectionTitle(`Security incident · ${esc(incident.stage || "")}`)}
    <div class="pp-txt">${esc(clock(instant(incident.start), ctx.locale))} — ${esc(incident.stage_why || "")}</div>
    ${list(incident.evidence).slice(-4).map((item) => `<div class="pp-txt mono">${esc(clock(instant(item.time), ctx.locale))} · ${esc(item.text)}</div>`).join("")}
    ${incident.assessment?.limitation ? `<div class="pp-note">${esc(incident.assessment.limitation)}</div>` : ""}` : "";
  return `${contacts.length ? `<div class="pp-radar-box"><div class="pp-lb">Perimeter scan · ${open} open</div>${radar(ctx, contacts)}</div>` : ""}
    ${alarm ? `<div class="pp-state"><div class="pp-big ${armed ? "warn" : ""}">${esc(word(ctx.displayState?.(alarm) || alarm.state).toUpperCase())}</div>${by ? `<span class="pp-lb">${esc(by)}</span>` : ""}</div>
    <div class="pp-row"><button type="button" class="pp-btn on" data-entity="${esc(alarmId)}"><ha-icon icon="mdi:dialpad"></ha-icon>Arm / disarm keypad</button></div>` : ""}
    ${rows ? sectionTitle("Perimeter") + rows : "<p>No contact sensors selected.</p>"}
    ${motion.length ? sectionTitle("Motion sensors") + `<div class="pp-tiles c4">${motion.map(({id, state}) => `<button type="button" class="pp-tl ${state.state === "on" ? "wa" : ""} ${ok(state) ? "" : "x"}" data-entity="${esc(id)}"><span><b>${esc(shortName(ctx.name(id)).replace(/\s*motion$/i, ""))}</b><i>${!ok(state) ? "Offline" : state.state === "on" ? "Active" : esc(ago(state.last_changed, ctx.now))}</i></span></button>`).join("")}</div>` : ""}
    ${incidentHtml}`;
}

/* ---------------------------------------------------------------- Climate */
const level = (celsius) => !Number.isFinite(celsius) ? "x" : celsius < 16 ? "cold" : celsius < 18 ? "cool" : celsius < 23 ? "ok" : celsius < 26 ? "warm" : "hot";

export function climate(ctx) {
  const p = ctx.p;
  const fahrenheit = Boolean(ctx.fahrenheit), toC = (value) => fahrenheit ? (value - 32) * 5 / 9 : value;
  const thermostats = p.climate.map((id) => ctx.state(id)).filter(ok);
  const first = thermostats[0];
  const current = num(first?.attributes?.current_temperature);
  const setpoints = thermostats.map((state) => num(state.attributes?.temperature)).filter(Number.isFinite);
  const setpoint = setpoints.length ? setpoints.reduce((a, b) => a + b, 0) / setpoints.length : NaN;
  const target = p.climate.filter((id) => ok(ctx.state(id))).join(",");
  const modes = new Set(thermostats.flatMap((state) => list(state.attributes?.hvac_modes)));
  const auto = ["auto", "heat_cool"].find((mode) => modes.has(mode));
  const step = (delta) => Number.isFinite(setpoint) ? (Math.round((setpoint + (fahrenheit ? delta * 2 : delta)) * 2) / 2).toFixed(1) : "";
  const unit = fahrenheit ? "°F" : "°C";
  const button = (label, attrs, on = false, off = false, extra = "") =>
    `<button type="button" class="pp-btn ${on ? (extra || "on") : ""} ${label.length === 1 ? "sq" : ""}" ${attrs} data-target="${esc(target)}"${off ? " disabled" : ""}>${esc(label)}</button>`;
  const rooms = p.roomSensors.map((id) => ({id, name:ctx.name(id).replace(/\s*(room\s*)?temperature$/i, ""), value:num(ctx.state(id)?.state), area:ctx.area?.(id) || ""}))
    .filter((room) => Number.isFinite(room.value));
  const low = fahrenheit ? 50 : 10, high = fahrenheit ? 82 : 28;
  const at = (value) => clamp((value - low) / (high - low) * 100, 0, 100);
  const humidityFor = (room) => {
    const id = p.humidity.find((candidate) => room.area && ctx.area?.(candidate) === room.area);
    const value = num(ctx.state(id)?.state);
    return Number.isFinite(value) ? Math.round(value) + "% RH" : "";
  };
  const map = rooms.length ? `${sectionTitle("Rooms")}<div class="pp-therm">${rooms.map((room) => {
    const width = at(room.value);
    return `<button type="button" class="pp-tr ${level(toC(room.value))}" data-entity="${esc(room.id)}"><b>${esc(room.name.toUpperCase())}<span>${esc(humidityFor(room))}</span></b>
      <div class="pp-tbw"><div class="pp-tb"></div><div class="pp-tf" style="width:${width.toFixed(0)}%;--bw:${width ? (10000 / width).toFixed(0) : 100}%"></div>${Number.isFinite(setpoint) ? `<div class="pp-tk" style="left:${at(setpoint).toFixed(0)}%"></div>` : ""}</div>
      <em>${degrees(room.value)}°</em></button>`;
  }).join("")}<div class="pp-tscale"><span></span><div><span>${low}°</span><span class="pp-sp">Setpoint</span><span>${high}°</span></div><span></span></div></div>` : "";
  const heaters = thermostats.map((state) => {
    const heating = state.attributes?.hvac_action === "heating";
    const preset = state.attributes?.preset_mode && state.attributes.preset_mode !== "none" ? " · " + word(state.attributes.preset_mode) : "";
    return `<button type="button" class="pp-tl ${heating ? "wa" : isOn(state, state.entity_id) ? "on" : ""}" data-entity="${esc(state.entity_id)}"><ha-icon icon="${heating ? "mdi:fire" : "mdi:thermostat"}"></ha-icon>
      <span><b>${esc(ctx.name(state.entity_id))}</b><i>${esc(degrees(num(state.attributes?.current_temperature)))}° → ${esc(degrees(num(state.attributes?.temperature)))}°${esc(preset)}</i></span></button>`;
  }).join("");
  if (!thermostats.length && !rooms.length) return "<p>No thermostats selected.</p>";
  return `${thermostats.length ? `<div class="pp-hero"><div><div class="pp-lb">${esc(ctx.name(first.entity_id))} · Live</div><div class="pp-big">${degrees(current)}<small>${unit}</small></div></div>
      <div class="r"><div class="pp-lb">Setpoint</div><div class="pp-big md">${degrees(setpoint)}<small>°</small></div></div></div>
    <div class="pp-row">${button("−", `data-call="climate.set_temperature" data-value="${step(-.5)}"`, false, !Number.isFinite(setpoint))}
      ${button(auto && ctx.displayState?.(first, auto) || "Auto", `data-call="climate.set_hvac_mode" data-mode="${auto || ""}"`, Boolean(auto) && first.state === auto, !auto)}
      ${button(ctx.displayState?.(first, "heat") || "Heat", `data-call="climate.set_hvac_mode" data-mode="heat"`, first.state === "heat", !modes.has("heat"), "hot")}
      ${button("+", `data-call="climate.set_temperature" data-value="${step(.5)}"`, false, !Number.isFinite(setpoint))}</div>` : ""}
    ${map}${thermostats.length > 1 ? sectionTitle("Thermostats") + `<div class="pp-tiles c2">${heaters}</div>` : ""}`;
}

/* ---------------------------------------------------------------- Kitchen */
export function kitchen(ctx) {
  const p = ctx.p;
  const timers = p.timers.map((id) => ({id, state:ctx.state(id)})).filter((item) => ok(item.state));
  const things = p.kitchen.length ? `<div class="pp-tiles">${p.kitchen.map((id) => tile(ctx, id)).join("")}</div>` : "<p>No devices selected for this view.</p>";
  const rows = timers.map(({id, state}) => {
    const time = Date.parse(state.state);
    return `<button type="button" class="pp-li" data-entity="${esc(id)}"><ha-icon icon="mdi:timer-outline"></ha-icon><b>${esc(ctx.name(id))}</b><em>${Number.isNaN(time) ? esc(word(state.state)) : esc(clock(time, ctx.locale))}</em></button>`;
  }).join("");
  return things + (rows ? sectionTitle("Timers") + rows : "") + (p.kitchen.length ? `<div class="pp-hint">Tap to switch on or off · press and hold for more</div>` : "");
}

/* ---------------------------------------------------------------- Outside */
export function outside(ctx) {
  const entity = ctx.p.weather.map((id) => ctx.state(id)).find(ok);
  if (!entity) return "<p>No weather entity selected.</p>";
  const a = entity.attributes || {};
  const unit = ctx.fahrenheit ? "°F" : "°C";
  const bearing = num(a.wind_bearing);
  const stat = (label, value) => `<div class="pp-tl static"><span><b>${label}</b><i class="big">${esc(value)}</i></span></div>`;
  const dew = num(a.dew_point);
  const bins = ctx.p.collections.map((id) => {
    const state = ctx.state(id);
    const key = Object.keys(state?.attributes || {}).find((name) => /^\d{4}-\d{2}-\d{2}$/.test(name));
    if (!key) return "";
    const today = new Date(ctx.now); today.setHours(0, 0, 0, 0);
    const days = Math.round((new Date(key + "T00:00:00") - today) / 864e5);
    const when = days <= 0 ? "Today" : days === 1 ? "Tomorrow" : new Date(key).toLocaleDateString(ctx.locale, {weekday:"short", day:"numeric", month:"short"});
    return `<button type="button" class="pp-li ${days <= 1 ? "a" : ""}" data-entity="${esc(id)}"><ha-icon icon="mdi:trash-can-outline"></ha-icon>
      <b>${esc(String(state.attributes.friendly_name || id).replace(/^waste collection schedule\s*/i, ""))}</b><em>${esc(when)}</em></button>`;
  }).join("");
  return `<div class="pp-big">${degrees(num(a.temperature))}<small>${unit}</small></div>
    <div class="pp-lb" style="margin-top:6px">${esc(word(ctx.displayState?.(entity) || entity.state))} · ${esc(ctx.name(entity.entity_id))}</div>
    <div class="pp-row"><button type="button" class="pp-btn on" data-radar-open><ha-icon icon="mdi:radar"></ha-icon>Rain radar</button>
      <button type="button" class="pp-btn" data-page="weather"><ha-icon icon="mdi:calendar-week"></ha-icon>Forecast</button></div>
    <div class="pp-tiles">${stat("Humidity", Number.isFinite(num(a.humidity)) ? Math.round(num(a.humidity)) + "%" : "—")}
      ${stat("Wind", Number.isFinite(num(a.wind_speed)) ? `${Math.round(num(a.wind_speed))} ${Number.isFinite(bearing) ? compass[Math.round(bearing / 45) % 8] : ""}`.trim() : "—")}
      ${stat("Pressure", Number.isFinite(num(a.pressure)) ? String(Math.round(num(a.pressure))) : "—")}
      ${stat("Dew point", Number.isFinite(dew) ? degrees(dew) + "°" : "—")}
      ${stat("Cloud", Number.isFinite(num(a.cloud_coverage)) ? Math.round(num(a.cloud_coverage)) + "%" : "—")}
      ${stat("UV", Number.isFinite(num(a.uv_index)) ? String(a.uv_index) : "—")}</div>
    ${bins ? sectionTitle("Collections") + bins : ""}`;
}

/* ---------------------------------------------------------------- Sentient */
export function sentient(ctx) {
  const p = ctx.p;
  const mind = ctx.sensor("mind")?.attributes || {};
  const ai = mind.ai || {};
  const updates = mind.sentient_updates || {};
  const switches = ["hush", "guest_mode"].map((key) => p.sensors[key]).filter((id) => id?.startsWith("switch.") && ctx.state(id));
  const status = list(mind.self?.status).map((item) => `<div class="pp-tl static ${item.status === "ok" ? "" : "wa"}"><span><b>${esc(item.name)}</b><i>${esc(item.why || item.status)}</i></span></div>`).join("");
  const days = Object.entries(ai.last_7_days || {}).concat([["NOW", ai.today || 0]]);
  const peak = Math.max(1, ...days.map(([, value]) => num(value) || 0));
  const bars = days.map(([day, value]) => `<div><span>${esc(value)}</span><i style="height:${Math.round((num(value) || 0) / peak * 100)}%"></i>${day === "NOW" ? "NOW" : esc(new Date(day).toLocaleDateString(ctx.locale, {weekday:"narrow"}))}</div>`).join("");
  const issues = list(ctx.sensor("health")?.attributes?.issues).map((issue) => {
    const [, icon, title, detail] = healthRow(issue, ctx.locale, ctx.now ?? Date.now());
    return `<button type="button" class="pp-li a" data-entity="${esc(p.sensors.health || "")}"><ha-icon icon="${icon}"></ha-icon><b>${esc(issue?.text || title)}</b>${issue?.text || !detail ? "" : `<em>${esc(detail)}</em>`}</button>`;
  }).join("");
  const asked = list(mind.asked).slice(0, 2);
  const talks = list(mind.recent_conversations).slice(0, 2).map((item) => `<div class="pp-txt"><span class="pp-lb">${esc(item.room)} · ${esc(item.when)}</span><br>${list(item.conversation).slice(0, 2).map((line) => esc(line)).join("<br>")}</div>`).join("");
  return `${switches.length ? `<div class="pp-tiles c2" style="margin-bottom:14px">${switches.map((id) => tile(ctx, id)).join("")}</div>` : ""}
    ${updates.installed_version ? `<div class="pp-lb">${esc(p.persona)} v${esc(updates.installed_version)}${updates.update_available ? ` · UPDATE AVAILABLE · ${esc(updates.latest_version)}` : ""}</div>` : ""}
    ${status ? `<div class="pp-tiles pp-sec">${status}</div>` : ""}
    ${days.length > 1 ? sectionTitle(`AI jobs · LAST 7 DAYS`) + `<div class="pp-bars">${bars}</div>` : ""}
    ${talks ? sectionTitle("Conversations") + talks : ""}
    ${asked.length ? sectionTitle("WONDERING") + asked.map((text) => `<div class="pp-txt">${esc(text)}</div>`).join("") : ""}
    ${sectionTitle("House health")}${issues || `<div class="pp-txt">All healthy</div>`}`;
}

export const POPUPS = {security, climate, kitchen, weather:outside, ai:sentient};

/* The look of all of it; the card adds it to its own style. */
export const POPUPS_CSS = `
  .pp-lb{font-size:calc(9px * var(--sentient-dash-text-scale,1));font-weight:700;letter-spacing:2.2px;text-transform:uppercase;color:var(--muted)}
  .pp-sp::after{content:" ▮"}
  .pp-sec{margin:16px 0 8px}
  .pp-big{font-size:calc(46px * var(--sentient-dash-text-scale,1));color:#effefe;text-shadow:0 0 18px #00fff766;line-height:1;font-variant-numeric:tabular-nums}
  .pp-big.md{font-size:calc(34px * var(--sentient-dash-text-scale,1))}.pp-big.warn{color:var(--amber);text-shadow:0 0 18px #ffbe5566;font-size:calc(30px * var(--sentient-dash-text-scale,1))}
  .pp-big small{font-size:calc(16px * var(--sentient-dash-text-scale,1));color:var(--cyan)}
  .pp-state{display:flex;align-items:flex-end;gap:14px;margin-top:12px}
  .pp-hero{display:flex;align-items:center;gap:18px}.pp-hero .r{margin-left:auto;text-align:right}
  .pp-row{display:flex;gap:8px;margin:10px 0}.pp-row>.pp-btn{flex:1}
  .pp-btn{display:inline-flex;align-items:center;justify-content:center;gap:7px;height:42px;padding:0 14px;border-radius:13px;border:1px solid #00fff74d;background:#00fff70d;font-size:calc(10px * var(--sentient-dash-text-scale,1));font-weight:700;letter-spacing:2px;text-transform:uppercase;color:#ddffff}
  .pp-btn ha-icon{--mdc-icon-size:17px;color:var(--cyan)}
  .pp-btn.on{background:#00fff72e;border-color:var(--cyan)}
  .pp-btn.hot{background:#ffbe5529;border-color:var(--amber);color:#ffe3b2}
  .pp-btn.sq{flex:0 0 56px;font-size:calc(22px * var(--sentient-dash-text-scale,1));letter-spacing:0}
  .pp-btn:disabled{opacity:.4}
  .pp-btn:active,.pp-tl:active{transform:scale(.96)}
  .pp-tiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.pp-tiles.c2{grid-template-columns:repeat(2,minmax(0,1fr))}.pp-tiles.c4{grid-template-columns:repeat(4,minmax(0,1fr))}
  .pp-tl{min-width:0;height:66px;border-radius:14px;padding:9px 10px;display:flex;flex-direction:column;justify-content:space-between;text-align:left;border:1px solid #00fff726;background:#00fff708;transition:border-color .25s,background .25s,box-shadow .25s;touch-action:manipulation;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none}
  .pp-tl ha-icon{--mdc-icon-size:19px;color:#96b9c880}
  .pp-tl span{display:block;min-width:0}.pp-tl b{display:block;font-size:calc(9px * var(--sentient-dash-text-scale,1));letter-spacing:1.3px;font-weight:700;text-transform:uppercase;color:#cfe9ef;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pp-tl i{display:block;font-style:normal;margin-top:2px;font-size:calc(8px * var(--sentient-dash-text-scale,1));letter-spacing:1.6px;text-transform:uppercase;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pp-tl i.big{font-size:calc(17px * var(--sentient-dash-text-scale,1));letter-spacing:0;color:var(--cyan);margin-top:4px}
  .pp-tl.on{border-color:#00fff799;background:radial-gradient(120% 100% at 50% 0%,#00fff72e,#00fff708);box-shadow:0 0 14px #00fff733}
  .pp-tl.on ha-icon{color:var(--cyan);filter:drop-shadow(0 0 5px var(--cyan))}.pp-tl.on i{color:var(--cyan)}
  .pp-tl.wa{border-color:#ffbe558c;background:#ffbe5514}.pp-tl.wa ha-icon,.pp-tl.wa i{color:var(--amber)}
  .pp-tl.x{opacity:.4}.pp-tl.static{cursor:default}.pp-tl.held{transform:scale(.94);box-shadow:0 0 24px #00fff799}
  .pp-li{display:flex;align-items:center;gap:10px;width:100%;padding:9px 10px;border-radius:11px;border:1px solid #00fff714;background:none;margin-bottom:5px;text-align:left;font-size:calc(11px * var(--sentient-dash-text-scale,1))}
  .pp-li ha-icon{--mdc-icon-size:16px;color:var(--cyan)}.pp-li b{flex:1;font-weight:500;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pp-li em{font-style:normal;font-size:calc(9px * var(--sentient-dash-text-scale,1));letter-spacing:1.6px;text-transform:uppercase;color:var(--muted);white-space:nowrap}
  .pp-li.a{border-color:#ffbe5580}.pp-li.a em,.pp-li.a ha-icon{color:var(--amber)}.pp-li.x{opacity:.5}
  .pp-txt{font-size:calc(11px * var(--sentient-dash-text-scale,1));line-height:1.5;color:#cfeff4;margin-bottom:6px}.pp-txt.mono{font-family:ui-monospace,monospace;font-size:calc(10.5px * var(--sentient-dash-text-scale,1));margin-bottom:2px}
  .pp-note{margin-top:6px;font-size:calc(10px * var(--sentient-dash-text-scale,1));color:var(--muted)}
  .pp-hint{margin-top:14px;font-size:calc(9px * var(--sentient-dash-text-scale,1));letter-spacing:.8px;font-weight:700;color:var(--muted)}
  .pp-radar-box{border:1px solid #00fff733;border-radius:14px;padding:10px 12px;background:#00fff705}
  .pp-radar{display:block;width:100%;max-height:230px;margin:0 auto}
  .pp-radar .ring{fill:none;stroke:#00fff72e}.pp-radar .cross{stroke:#00fff71f}.pp-radar .hub{fill:#00fff7e6}
  .pp-radar .sweep{transform-origin:140px 140px;animation:pp-sweep 5s linear infinite}.pp-radar .sweep path{fill:#00fff726}
  .pp-radar .dot{fill:var(--cyan)}.pp-radar .pulse{fill:none;stroke:var(--amber);opacity:0}
  .pp-radar text{font:600 8px Roboto,sans-serif;fill:#c8ebf2;opacity:.7}
  .pp-radar .o .dot{fill:var(--amber)}.pp-radar .o text{fill:var(--amber);opacity:1}.pp-radar .o .pulse{animation:pp-ping 1.6s ease-out infinite}
  .pp-radar .x .dot{fill:#6c7a82}
  @keyframes pp-sweep{to{transform:rotate(360deg)}}@keyframes pp-ping{0%{opacity:.6;r:5}100%{opacity:0;r:20}}
  .pp-therm{display:flex;flex-direction:column;gap:7px}
  .pp-tr{display:grid;grid-template-columns:96px 1fr 50px;align-items:center;gap:10px;width:100%;background:none;border:0;padding:0;text-align:left;--k:var(--cyan)}
  .pp-tr b{font-size:calc(9.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.2px;font-weight:600;color:#d8f6fa;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pp-tr b span{display:block;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));color:var(--muted);font-weight:400;margin-top:2px}
  .pp-tbw{position:relative}.pp-tb,.pp-tf{height:10px;border-radius:6px;background:linear-gradient(90deg,#2f6bff 0%,#2fd5ff 30%,#00fff7 45%,#3dffa8 60%,#ffbe55 80%,#ff4b5c 100%)}
  .pp-tb{opacity:.22}.pp-tf{position:absolute;left:0;top:0;background-size:var(--bw) 100%;box-shadow:0 0 10px #00fff740}
  .pp-tk{position:absolute;top:-4px;width:2px;height:18px;background:#fff;box-shadow:0 0 6px #fff;border-radius:1px}
  .pp-tr em{font-style:normal;text-align:right;font-size:calc(15px * var(--sentient-dash-text-scale,1));color:var(--k);text-shadow:0 0 8px var(--k)}
  .pp-tr.cold{--k:#2f9bff}.pp-tr.cool{--k:#2fd5ff}.pp-tr.warm{--k:#ffbe55}.pp-tr.hot{--k:#ff4b5c}.pp-tr.x{--k:#6c7a82;opacity:.5}
  .pp-tscale{display:grid;grid-template-columns:96px 1fr 50px;gap:10px;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));letter-spacing:1.2px;text-transform:uppercase;color:var(--muted)}.pp-tscale div{display:flex;justify-content:space-between}
  .pp-bars{display:flex;gap:6px;align-items:flex-end;height:70px}
  .pp-bars div{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;gap:2px;font-size:calc(7.5px * var(--sentient-dash-text-scale,1));color:var(--muted)}
  .pp-bars i{width:100%;border-radius:4px 4px 0 0;background:linear-gradient(0deg,#00fff726,var(--cyan))}
  @media (prefers-reduced-motion:reduce){.pp-radar .sweep,.pp-radar .o .pulse{animation:none}}
  .stage.phone :is(.pp-tiles,.pp-tiles.c4){grid-template-columns:repeat(2,minmax(0,1fr))}
  .stage.phone .pp-tl i:not(.big){font-size:calc(9px * var(--sentient-dash-text-scale,1))}
`;
