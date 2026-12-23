/* Opens the dashboard's tile and group editors from Sentient's Settings page (Settings → This page).
 *
 * The editors used to sit on the dashboard itself; they live here now so the dashboard stays a display. The
 * editors are the same elements as before: this builds what they need from the house's own settings and entities,
 * shows them in a window over the Settings page, and saves through the same administrator-only commands.
 */

// The built-in tiles and the icon each wears: the dashboard card's own list, which this must match.
export const BUILTIN = {
  security:["Security", "mdi:shield-home-outline"], cameras:["Vision", "mdi:cctv"], climate:["Climate", "mdi:home-thermometer-outline"],
  kitchen:["Kitchen", "mdi:chef-hat"], weather:["Outside", "mdi:weather-partly-cloudy"], devices:["Devices", "mdi:power-plug-outline"],
  lights:["Lights", "mdi:lightbulb-group-outline"], ai:["Sentient", "mdi:head-snowflake-outline"],
};
const MAX_TILES = 9;
const GROUP_DOMAINS = {lights:["light"], devices:["switch", "fan", "vacuum", "water_heater", "cover"]};
const list = (value) => Array.isArray(value) ? value : typeof value === "string" ? [value] : [];

const nameOf = (hass, id) => hass.states?.[id]?.attributes?.friendly_name || id.split(".").at(-1).replaceAll("_", " ");
const areaOf = (hass, id) => {
  const row = hass.entities?.[id];
  const areaId = row?.area_id || hass.devices?.[row?.device_id]?.area_id;
  return hass.areas?.[areaId]?.name || "";
};
const shown = (hass, id) => {
  const row = hass.entities?.[id];
  return !row?.hidden_by && !row?.hidden && !row?.disabled_by && !row?.entity_category;
};

// What the groups start as when nobody has arranged them: the lights, and the switchable devices, by room.
function automaticGroups(hass, settings, section) {
  const ids = Object.keys(hass.states).filter((id) => shown(hass, id));
  const ofDomain = (...domains) => ids.filter((id) => domains.includes(id.split(".", 1)[0]));
  let chosen = ofDomain("light");
  if (section === "devices") {
    const kitchen = new Set([...ofDomain("water_heater"), ...list(settings.appliances), ...ofDomain("light")]
      .filter((id) => areaOf(hass, id).toLocaleLowerCase() === "kitchen"));
    chosen = [...list(settings.appliances), ...ofDomain("switch", "fan", "vacuum", "water_heater")]
      .filter((id, i, all) => hass.states[id] && all.indexOf(id) === i && !kitchen.has(id));
  }
  const rooms = new Map();
  for (const id of chosen) {
    const title = areaOf(hass, id) || "Unassigned";
    if (!rooms.has(title)) rooms.set(title, []);
    rooms.get(title).push(id);
  }
  return [...rooms].map(([title, entities]) => ({title, entities}));
}

/* what: "tiles", "lights", "devices" or "house". host: where to put the window. Resolves once it is closed. */
export async function openEditor(hass, what, host) {
  if (!hass?.user?.is_admin) return;
  if (what === "house") return (await import("/sentient_frontend/sentient-dashboard-house-editor.js")).openHouseEditor(hass, host);
  const result = await hass.callWS({type:"sentient/dashboard"});
  if (!result?.enabled) throw new Error("The dashboard is switched off.");
  const settings = result.settings || {};
  const tiles = what === "tiles";
  await import(tiles ? "/sentient_frontend/sentient-dashboard-tiles.js" : "/sentient_frontend/sentient-dashboard-groups.js");

  const backdrop = document.createElement("div");
  backdrop.style.cssText = "position:fixed;inset:0;z-index:99;display:grid;place-items:center;background:#02060bd9;padding:16px";
  const box = document.createElement("div");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.dataset.editing = "";   // the page isn't loaded again over it
  box.style.cssText = "width:min(640px,100%);max-height:90vh;overflow:auto;background:#081521;border:1px solid #00fff74d;border-radius:16px;padding:18px;color:#dffaff;font:13px Roboto,system-ui,sans-serif";
  const head = document.createElement("div");
  head.style.cssText = "display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;font-weight:800;letter-spacing:1.92px;text-transform:uppercase;font-size:12px";
  const title = document.createElement("span");
  title.textContent = tiles ? "Edit tiles" : what === "lights" ? "Edit light groups" : "Edit device groups";
  head.append(title);
  box.append(head);
  backdrop.append(box);

  return new Promise((resolve, reject) => {
    const close = (changed = false) => { backdrop.remove(); document.removeEventListener("keydown", onKey); resolve(changed); };
    const onKey = (event) => { if (event.key === "Escape") close(false); };
    const editor = document.createElement(tiles ? "sentient-dashboard-tiles" : "sentient-dashboard-groups");
    try {
      if (tiles) {
        const saved = Array.isArray(settings.dashboard_tiles) ? settings.dashboard_tiles : null;
        const ids = saved ? saved.map((tile) => typeof tile === "string" ? {id:tile} : tile) : Object.keys(BUILTIN).map((id) => ({id}));
        editor.config = {
          tiles:ids.slice(0, MAX_TILES).map((tile) => {
            const builtin = BUILTIN[tile.id];
            return {id:tile.id, type:builtin ? "builtin" : tile.type, title:tile.title || builtin?.[0] || tile.area || "Devices",
              icon:tile.icon || builtin?.[1] || (tile.type === "area" ? "mdi:sofa-outline" : "mdi:devices"), area:tile.area || "", entities:list(tile.entities)};
          }),
          builtin:Object.fromEntries(Object.entries(BUILTIN).map(([id, [label, icon]]) => [id, {title:label, icon}])),
          areas:Object.values(hass.areas || {}).map((room) => room.name).filter(Boolean).sort((a, b) => a.localeCompare(b)),
          candidates:Object.keys(hass.states).map((id) => ({id, name:nameOf(hass, id)})).sort((a, b) => a.name.localeCompare(b.name)),
          max:MAX_TILES,
          restoreAvailable:Array.isArray(settings.dashboard_tiles),
          save:(rows) => hass.callWS({type:"sentient/dashboard/save_tiles", revision:result.tiles_revision, tiles:rows}),
          cancel:() => close(false),
          saved:() => close(true),
        };
      } else {
        const selected = settings.dashboard_groups?.[what];
        editor.config = {
          groups:selected ?? automaticGroups(hass, settings, what),
          restoreAvailable:Array.isArray(selected),
          candidates:Object.values(hass.states).filter((state) => GROUP_DOMAINS[what].includes(state.entity_id.split(".", 1)[0]))
            .map((state) => ({id:state.entity_id, name:nameOf(hass, state.entity_id)})).sort((a, b) => a.name.localeCompare(b.name)),
          save:(groups) => hass.callWS({type:"sentient/dashboard/save_groups", section:what, revision:result.group_revisions?.[what], groups}),
          cancel:() => close(false),
          saved:() => close(true),
        };
      }
    } catch (error) { reject(error); return; }
    box.append(editor);
    (host || document.body).append(backdrop);
    document.addEventListener("keydown", onKey);
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) close(false); });
    const language = String(hass.locale?.language || hass.language || "en");
    if (!/^en(-|$)/i.test(language)) {  // the editors have shadow roots of their own, which the page's translator can't see into
      import("/sentient_frontend/sentient-i18n.js").then((module) => {
        module.attach(box, hass);
        if (editor.shadowRoot) module.attach(editor.shadowRoot, hass);
      }, () => {});
    }
  });
}
