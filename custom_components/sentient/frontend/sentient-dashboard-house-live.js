/* What makes the house view work by itself: which device each piece of furniture is, where the power goes, what happened at a
 * door or a gate, and where the sun is. Only sums and look-ups, no drawing, so each can be checked on its own.
 *
 * Nothing here is guessed: a piece with no device found stays plain furniture, a reading nobody can place is counted as
 * elsewhere, and the sun is worked out from the house's own place on the map.
 */
import {areaIdOf, hostOf, isGate, partOf} from "./sentient-dashboard-house-plan.js";
import {BURNS} from "./sentient-dashboard-house-machines.js";
import {usual} from "./sentient-dashboard-house-furniture.js";

const list = (value) => Array.isArray(value) ? value : [];
const tight = (text) => String(text || "").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
const domainOf = (id) => id.split(".", 1)[0];
const DOWN = ["unavailable", "unknown", undefined, null, ""];
const nameOf = (hass, id) => hass.states?.[id]?.attributes?.friendly_name || id.split(".").at(-1).replaceAll("_", " ");
const shown = (hass, id) => { const row = hass.entities?.[id]; return !row?.hidden_by && !row?.hidden && !row?.disabled_by && !row?.entity_category; };

/* ---------- Furniture that works ---------- */
/* what each piece can be, by the words in a device's name, and the most watts it draws while it is only waiting */
const TV = /\btvs?\b|television|telly|fernseher|télé|televis|telewizor|テレビ|电视|телевизор/i;
const WASH = /wash|dryer|drier|tumble|laundry|wasch|trockner|lave|sèche|lavadora|secadora|lavatrice|asciugatrice|lavastoviglie|wasmachine|droger|vaatwas|pralka|suszarka|zmywarka|tvätt|vaske|çamaşır/i;
export const WORKS = {
  fridge:{words:/fridge|refrigerator|freezer|kühlschrank|réfrigérateur|nevera|frigorifero/i, domains:["sensor"], sensorClasses:["power"], idle:5, displayOnly:true},
  mailbox:{words:/parcel|mailbox|package|delivery|postbox/i, domains:["binary_sensor"], classes:["package"], explicitOnly:true, idle:0, displayOnly:true},
  electricmeter:{words:/electricity|energy|power meter/i, domains:["sensor"], sensorClasses:["energy","power"], explicitOnly:true, idle:0, displayOnly:true, reading:true},
  watermeter:{words:/water meter|water flow/i, domains:["sensor"], sensorClasses:["water","volume","volume_flow_rate"], explicitOnly:true, idle:0, displayOnly:true, reading:true},
  weatherstation:{words:/weather|wind|rain/i, domains:["sensor"], sensorClasses:["wind_speed","precipitation","temperature","humidity","pressure"], explicitOnly:true, idle:0, displayOnly:true, reading:true},
  printer:{words:/printer|imprimante|drucker/i, domains:["sensor","binary_sensor"], sensorClasses:["power","enum"], classes:["running","connectivity"], explicitOnly:true, idle:5, displayOnly:true},
  router:{words:/router|modem|wifi/i, domains:["sensor","binary_sensor"], sensorClasses:["power","enum"], classes:["connectivity"], explicitOnly:true, idle:1, displayOnly:true},
  tv:{words:TV, domains:["media_player", "sensor", "switch"], idle:15},
  washer:{words:WASH, domains:["sensor", "binary_sensor"], idle:5},
  cooker:{words:/\boven|cooker|\bhob\b|\bstove|\bherd\b|backofen|\bfour\b|cuisinière|horno|forno|piekarnik|\bugn\b/i, domains:["sensor", "binary_sensor", "climate", "switch"], idle:15},
  radiator:{words:/heater|radiator|heating|heizung|heizkörper|chauffage|radiateur|calefac|radiador|riscald|termosif|verwarming|grzejnik/i, domains:["climate", "switch"], idle:5},
  bed:{words:/blanket|bed ?warmer|heizdecke|couverture|manta eléctrica|coperta/i, domains:["switch", "climate"], idle:5},
  desk:{words:/\bpc\b|computer|\bimac\b|monitor|desktop|workstation|ordinateur|ordenador|laptop/i, domains:["media_player", "binary_sensor", "sensor", "switch"], idle:15},
  pond:{words:/fountain|\bpond|water feature|springbrunnen|fontaine|fuente|fontana|fontein/i, domains:["switch"], idle:3},
};
WORKS.bunk = WORKS.bed;
/* the ones that are only here to be switched. `not`: words that mean another of them */
const AIR = /purif|air ?clean|luftreinig|purificat|depurat|luchtreinig|oczyszczacz|luftren/i, MIST = /diffus|aroma|vapori[sz]|humidif|wax ?melt|scent|luftbefeucht|umidific|luchtbevocht/i;
Object.assign(WORKS, {
  kettle:{words:/kettle|wasserkocher|bouilloire|hervidor|bollitore|waterkoker|czajnik|vattenkokare|vandkoger|chaleira/i, domains:["switch", "sensor", "binary_sensor"], idle:15},
  coffee:{words:/coffee|espresso|nespresso|kaffee|\bcafé|caffè|koffie|\bkaffe|ekspres/i, domains:["switch", "sensor", "binary_sensor"], idle:15},
  microwave:{words:/microwave|mikrowelle|micro-?ondes|microondas|microonde|magnetron|mikrofal/i, domains:["switch", "sensor", "binary_sensor"], idle:15},
  toaster:{words:/toaster|grille-?pain|tostador|tostapane|broodrooster|toster|brødrister|brödrost/i, domains:["switch", "sensor", "binary_sensor"], idle:15},
  purifier:{words:AIR, domains:["fan", "switch", "humidifier"], idle:3},
  diffuser:{words:MIST, domains:["humidifier", "fan", "switch", "light"], idle:3},
  fan:{words:/\bfan\b|cooler|ventilat|air ?con|wentylator|\bfläkt/i, not:(name) => AIR.test(name) || MIST.test(name), domains:["fan", "switch", "climate"], idle:3},
  heater:{words:/heater|heizlüfter|heizgerät|chauffage|calefactor|stufetta|kachel|grzejnik/i, domains:["climate", "switch", "fan"], idle:15},
  floorlamp:{words:/\b(lamp|light|lights)\b|leuchte|lampe|lámpara|lampada|lampa/i, domains:["light", "switch"], idle:1},
  speaker:{words:/./, not:(name, state) => TV.test(name) || state?.attributes?.device_class === "tv", domains:["media_player"], idle:5},
  wallspeaker:{words:/./, not:(name, state) => TV.test(name) || state?.attributes?.device_class === "tv", domains:["media_player"], idle:5},
  vacuum:{words:/./, domains:["vacuum"], idle:0},
  tree:{words:/christmas|xmas|\btree\b|fairy|weihnacht|noël|navidad|natale|kerst|święt/i, domains:["switch", "light"], idle:1},
});
/* the machines, and what stands in the garden. `classes`: the kinds of sensor that say what this one does, where they aren't the usual ones */
const TELLS = ["sensor", "binary_sensor"];
Object.assign(WORKS, {
  dishwasher:{words:/dish ?washer|geschirrsp|lave-?vaisselle|lavavajillas|lavastoviglie|vaatwas|zmywarka|diskmaskin|opvaskemaskin|oppvaskmaskin/i, domains:[...TELLS, "switch"], idle:5},
  oven:{words:/\boven\b|backofen|\bfour\b|horno|\bforno|piekarnik|\bugn\b|\bovn\b/i, not:(name) => /micro/i.test(name), domains:[...TELLS, "climate", "switch"], idle:15},
  hood:{words:/hood|extractor|dunstabzug|hotte|campana|cappa|afzuigkap|okap/i, domains:["fan", "switch", "light"], idle:3},
  mixer:{words:/food processor|blender|\bmixer|thermomix|kitchen ?aid|küchenmaschine|robot cuis|robot de cocina|\bmixeur/i, domains:["switch", ...TELLS], idle:5},
  winecooler:{words:/wine|weinkühl|cave à vin|vinoteca|cantinetta|wijn/i, domains:["switch", "climate", ...TELLS], idle:2},
  fireplace:{words:/fire ?place|\bfire\b|\bkamin|cheminée|chimenea|caminetto|open haard|kominek/i, domains:["climate", "switch", "light", "fan", ...TELLS], idle:5},
  stove:{words:/\bstove\b|pellet|wood ?burner|\bofen\b|poêle|estufa|\bstufa|kachel|piecyk/i, domains:["climate", "switch", ...TELLS], idle:15},
  boiler:{words:/water ?heater|boiler|hot ?water|immersion|warmwasser|chauffe-?eau|ballon d.eau|calentador|scaldabagno|scaldacqua|podgrzewacz|varmvatten/i, domains:["water_heater", "climate", "switch", ...TELLS], idle:15},
  aircon:{words:/air ?con|\bac\b|\ba\/c\b|cooling|split unit|heat ?pump|klima|clim\b|climatis|aire acond|condizionat|wärmepumpe/i, domains:["climate", "fan", "switch"], idle:10},
  dehumidifier:{words:/dehumid|entfeucht|déshumid|deshumid|deumidif|ontvochtig|osuszacz|avfukt/i, domains:["humidifier", "switch", "fan"], idle:5},
  hoover:{words:/vacuum|hoover|dyson|staubsauger|aspirateur|aspirador|aspirapolvere|stofzuiger|odkurzacz/i, domains:["switch", ...TELLS], idle:5},
  console:{words:/play ?station|\bps ?[345]\b|xbox|nintendo|steam ?deck|games? console|konsole/i, domains:["media_player", "switch", ...TELLS], idle:15},
  cinema:{words:/cinema|projector|projektor|beamer|projecteur|proyector|proiettore|home ?theat|heimkino/i, domains:["media_player", "switch", ...TELLS], idle:15},
  panel:{words:/tablet|wall ?panel|control panel|kiosk|nspanel|tablette/i, domains:["light", "switch", "media_player", "binary_sensor"], idle:1},
  walltablet:{words:/tablet|wall ?panel|control panel|kiosk|nspanel|tablette/i, domains:["light", "switch", "media_player", "binary_sensor"], idle:1},
  rack:{words:/server|\brack\b|\bnas\b|\bnuc\b|synology|router|network|proxmox|serveur|servidor/i, domains:[...TELLS, "switch"], idle:3},
  battery:{words:/powerwall|home battery|house battery|battery (power|store|storage)|batteriespeicher|hausspeicher|batterie domestique|\baccu|solarbank/i, domains:["sensor", "binary_sensor"], idle:10},
  softener:{words:/soften|enthärt|adoucisseur|descalcificador|addolcitore|ontharder|zmiękczacz/i, domains:["switch", ...TELLS], idle:2},
  smoke:{words:/smoke|\bco\b|carbon monoxide|\bgas\b|rauch|fumée|humo|fumo|rook|dymu|\brök/i, domains:["binary_sensor"], classes:["smoke", "gas", "carbon_monoxide"], idle:0},
  leak:{words:/leak|flood|water|moist|wasser|fuite|\beau\b|fuga|agua|acqua|lek|zalani/i, domains:["binary_sensor"], classes:["moisture"], idle:0},
  gardenlight:{words:/\b(lamp|light|lights)\b|leuchte|lampe|lámpara|lampada|lampa/i, domains:["light", "switch"], idle:1},
  mower:{words:/./, domains:["lawn_mower"], idle:0},
  solar:{words:/solar|\bpv\b|photovolt|panneau|panels?\b|fotovolt|zonne/i, domains:["sensor"], idle:5},
  car:{words:/\bcar\b|\bev\b|charger|wall ?box|tesla|zappi|\bauto\b|voiture|coche|laadpaal/i, domains:["binary_sensor", "sensor", "switch"], classes:["battery_charging", "plug", "running", "power"], idle:100},
});
WORKS.tablelamp = WORKS.floorlamp;
const SWITCHED = ["kettle", "coffee", "microwave", "toaster", "mixer"];   // what turns it on is worth more here than what only measures it
export const SPEAKERS = ["speaker", "wallspeaker"];
export const LAMPS = ["floorlamp", "tablelamp", "gardenlight"];
const SAYS = ["running", "power", "plug", "connectivity"];   // the kinds of binary sensor that say whether something is on
/* a device whose name says one of these is that one's, when the house has one: a dishwasher isn't a washing machine */
const RIVALS = {washer:["dishwasher"], cooker:["oven", "hood", "stove"], stove:["fireplace"], heater:["stove", "fireplace", "boiler"], radiator:["aircon", "boiler", "stove", "fireplace"], diffuser:["dehumidifier"], fan:["aircon", "hood"], speaker:["cinema", "console"], tv:["cinema", "console"], vacuum:["hoover"]};
const NOT_IT = /autoplay|crossfade|alarm|do not disturb|adaptive|child ?lock|volume|temperature|energy|voltage|current\b/i;
export const canWork = (piece) => Object.hasOwn(WORKS, piece.kind);
export const TURNS_ON = ["switch", "fan", "light", "input_boolean", "script", "scene", "button", "input_button"];   // what can be asked to start something that can't start itself
const CLIMATE_OFF = 128, CLIMATE_ON = 256;
const CAN_ON = 128, CAN_OFF = 256;   // a media player's own word for what it can do

/* every piece on the house: the usual furniture of rooms nobody arranged, and what was put there by hand */
export const piecesOf = (home) => [...home.rooms.flatMap((room) => usual(room)), ...home.items].filter(canWork);
export function roomAt(home, {f, r:[a, b, c, d]}) {
  const x = (a + c) / 2, z = (b + d) / 2, here = home.rooms.filter((room) => room.f === f && x > room.r[0] && x < room.r[2] && z > room.r[1] && z < room.r[3]);
  return partOf(home, here.find((room) => !room.out) || here[0]) || null;
}

/* The devices a piece could be, the likeliest first. `runs`: the appliances Sentient already times. */
export function candidates(hass, stock, home, piece, runs = []) {
  const work = WORKS[piece.kind], room = roomAt(home, piece), states = hass.states || {}, gone = new Set(home.hidden);
  const picked = new Set([...stock.things, ...stock.lamps, ...stock.climate].map((row) => row.id)), timed = new Set(runs.map((row) => row.entity_id));
  const alone = piecesOf(home).filter((other) => other.kind === piece.kind).length === 1, place = tight(room?.name);
  if(work.explicitOnly)return [];
  const kinds = new Set(piecesOf(home).map((other) => other.kind)), rivals = (RIVALS[piece.kind] || []).filter((kind) => kinds.has(kind));
  const rows = [];
  for (const id of Object.keys(states)) {
    const domain = domainOf(id), state = states[id];
    if (!work.domains.includes(domain) && !timed.has(id) || !shown(hass, id) || gone.has(id)) continue;
    const name = nameOf(hass, id), kind = state.attributes?.device_class, area = areaIdOf(hass, id);
    if (domain === "sensor" && !(work.sensorClasses || ["power"]).includes(kind) && !timed.has(id)) continue;
    if (domain === "binary_sensor" && !(work.classes || SAYS).includes(kind) && !timed.has(id)) continue;
    const said = work.classes && domain === "binary_sensor" && kind !== "plug" && ["smoke", "leak"].includes(piece.kind) || work.words.test(name) || work.words.test(id.replaceAll("_", " ")) || domain === "media_player" && piece.kind === "tv" && kind === "tv";
    const own = piece.kind === "radiator" && domain === "climate";   // a room's thermostat is its radiators, whatever it is called
    if (!said && !own || NOT_IT.test(name) || work.not?.(name, state) || rivals.some((kind) => WORKS[kind].words.test(name))) continue;
    const here = room?.area && area === room.area ? 2 : area ? 0 : place.length > 3 && tight(name).includes(place) ? 1.5 : alone ? 1 : 0;
    if (!here) continue;
    const can = domain === "media_player" ? ((state.attributes?.supported_features || 0) & CAN_ON ? 1 : 0) + (kind === "tv" ? 1 : 0) : 0;
    rows.push({id, name, score:here * 100 + (timed.has(id) ? 40 : 0) + (SWITCHED.includes(piece.kind) && domain === work.domains[0] ? 60 : 0) + (work.domains.length - Math.max(0, work.domains.indexOf(domain))) * 8 + (picked.has(id) ? 5 : 0) + can + (said ? .5 : 0)});
  }
  rows.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
  if (!rows.length && piece.kind === "radiator" && room && !room.out && stock.climate.length === 1 && !gone.has(stock.climate[0].id)) rows.push({...stock.climate[0], score:1});   // one thermostat for the whole house
  return rows;
}

/* everything a piece could be told to work with, and everything that could turn it on, by name */
const named = (hass, ids) => {
  const rows = ids.map((id) => ({id, name:nameOf(hass, id)})), often = new Map();
  for (const row of rows) often.set(row.name, (often.get(row.name) || 0) + 1);
  return rows.map((row) => often.get(row.name) > 1 ? {...row, name:`${row.name} (${row.id})`} : row).sort((a, b) => a.name.localeCompare(b.name));
};
export function choices(hass, piece) {
  return named(hass, Object.keys(hass.states || {}).filter((id) => {
    const domain = domainOf(id), kind = hass.states[id].attributes?.device_class;
    return shown(hass, id) && WORKS[piece.kind].domains.includes(domain) && !(SPEAKERS.includes(piece.kind) && kind === "tv") && (domain !== "sensor" || (WORKS[piece.kind].sensorClasses || ["power", "enum"]).includes(kind)) && (domain !== "binary_sensor" || (WORKS[piece.kind].classes || SAYS).includes(kind));
  }));
}
export function starters(hass, piece) {
  const rows = named(hass, Object.keys(hass.states || {}).filter((id) => TURNS_ON.includes(domainOf(id)) && shown(hass, id) && !NOT_IT.test(nameOf(hass, id))));
  const said = (row) => WORKS[piece.kind].words.test(row.name);   // the ones that say so come first
  return [...rows.filter(said), ...rows.filter((row) => !said(row))];
}

/* Which device each piece is: the one it was given in Settings, else the likeliest nobody else has taken. */
export function linksOf(hass, stock, home, runs = []) {
  const pieces = piecesOf(home), taken = new Set(pieces.map((piece) => piece.device).filter(Boolean)), rows = [];
  const gonePower = (piece) => list(home.hidden).includes(piece.power_sensor);
  const add = (piece, id) => rows.push({piece:piece.id, kind:piece.kind, id, name:nameOf(hass, id), ...(piece.start && {start:piece.start}), ...(piece.active_watts !== undefined && {active_watts:piece.active_watts,power_sensor:list(home.hidden).includes(piece.power_sensor) ? undefined : piece.power_sensor})});
  for (const piece of pieces) if (piece.device && hass.states?.[piece.device] && !list(home.hidden).includes(piece.device)) add(piece, piece.device);
  for (const piece of pieces) {
    if (piece.device || piece.undevice) { if (piece.undevice && piece.power_sensor && !gonePower(piece)) add(piece,piece.power_sensor); continue; }
    const one = candidates(hass, stock, home, piece, runs).find((row) => !taken.has(row.id) || piece.kind === "radiator");
    if (one) { taken.add(one.id); add(piece, one.id); }
    else if (piece.power_sensor && !gonePower(piece)) add(piece, piece.power_sensor);
  }
  return rows;
}

const AIRS = ["aircon", "fan", "dehumidifier", "winecooler"];
/* Is it running? state: what it says, attributes: only known for now, run: Sentient's own timing of it. null: nothing can tell. */
export function measuredWorking(link, sample) {
  if (!sample || sample.state == null || !String(sample.state).trim()) return null;
  const factor = {W:1,kW:1000,MW:1e6,mW:.001}[sample.attributes?.unit_of_measurement];
  const value = Number(sample.state);
  return factor && Number.isFinite(value) && value >= 0 ? value * factor > link.active_watts : null;
}
export function working(link, state, attributes, run, power) {
  const domain = domainOf(link.id);
  if (WORKS[link.kind]?.reading) return null;
  if (link.kind==="mailbox") return domain==="binary_sensor"&&attributes?.device_class==="package"&&!DOWN.includes(state)?state==="on":null;
  if (link.active_watts !== undefined) return measuredWorking(link, power);
  if (run) return Boolean(run.running);
  if (SPEAKERS.includes(link.kind)) return state === "playing" || state === "buffering";
  if (domain === "vacuum") return DOWN.includes(state) ? null : ["cleaning", "returning"].includes(state);
  if (domain === "media_player") return !["off", "standby", ...DOWN].includes(state);   // a television that is off is often simply gone from the network
  if (DOWN.includes(state)) return null;
  if (domain === "lawn_mower") return state === "mowing" || state === "returning";
  if (domain === "climate" && AIRS.includes(link.kind)) return attributes?.hvac_action ? !["idle", "off"].includes(attributes.hvac_action) : attributes ? state !== "off" : null;   // cooling, drying and blowing count as well
  if (domain === "climate") return attributes?.hvac_action ? ["heating", "preheating"].includes(attributes.hvac_action) : attributes ? state === "heat" : null;
  if (domain === "water_heater") return attributes ? !["off", "idle"].includes(state) : null;
  if (domain === "sensor") {
    const v = parseFloat(state);
    return Number.isFinite(v) ? Math.abs(watts(v, attributes?.unit_of_measurement)) > WORKS[link.kind].idle : /run|wash|dry|spin|rins|heat|cook|bak/i.test(state);
  }
  return state === "on";
}
/* Resume only a paused player with supported playback, never start an idle
   speaker whose queue may be empty. An idle speaker opens its details. */
export function speakerTap(state, attributes) {
  const can = attributes?.supported_features;
  if (["playing", "buffering"].includes(state) && (can == null || can & 1)) return "pause";
  if (state === "paused" && (can == null || can & 16384)) return "play";
  return "info";
}
/* What a tap on it does: "off", "on", "start" (something else turns it on), or "info" when nothing here can switch it. */
export function tapOf(link, state, attributes, on) {
  const domain = domainOf(link.id), can = attributes?.supported_features || 0;
  if (WORKS[link.kind]?.displayOnly) return "info";
  if (link.active_watts !== undefined) { if (domain === "sensor") return "info"; on = working({...link,active_watts:undefined}, state, attributes, null) === true; }
  if (BURNS.includes(link.kind) && !on) return "info";   // nobody should set a cooker or a fire going with a stray tap
  if (["rack", "softener", "battery", "car"].includes(link.kind)) return "info";   // nor stop the server
  if (domain === "lawn_mower") return DOWN.includes(state) ? "info" : on ? "park" : "mow";
  if (SPEAKERS.includes(link.kind)) return speakerTap(state, attributes);
  if (domain === "vacuum") return DOWN.includes(state) ? "info" : on ? "dock" : "clean";
  if (domain === "climate" && ["heater", ...AIRS, ...BURNS].includes(link.kind) && !DOWN.includes(state) && can & (on || state !== "off" ? CLIMATE_OFF : CLIMATE_ON)) return on || state !== "off" ? "off" : "on";
  if (["switch", "fan", "light", "input_boolean", "humidifier"].includes(domain) && !DOWN.includes(state)) return on ? "off" : "on";
  if (domain === "media_player" && !DOWN.includes(state) && can & (on ? CAN_OFF : CAN_ON)) return on ? "off" : "on";
  if (!on && link.start) return "start";
  return "info";
}

/* ---------- Power ---------- */
const watts = (v, unit) => v * ({kW:1000, MW:1e6, mW:.001}[unit] ?? 1);
const WHOLE = /\b(grid|mains|total|whole|overall|house|household|import|export|solar|inverter|meter|phase|standby|all|sum|pv)\b|gesamt|netz|zähler|réseau|compteur|totale?\b/i;   // what counts everything again
const COOKS = /fridge|freezer|kettle|toaster|microwave|dishwasher|oven|cooker|\bhob\b|coffee|kühlschrank|wasserkocher|geschirr|frigo|bouilloire|nevera|hervidor/i;

/* Every power reading and the room it is in. One reading for each device: some have two that say the same thing. */
export function metersOf(hass, home) {
  const states = hass.states || {}, gone = new Set(home.hidden), mains = home.rooms.filter((room) => !room.of), rows = [];
  const kitchens = mains.filter((room) => room.kind === "kitchen"), pieces = piecesOf(home);
  for (const id of Object.keys(states)) {
    const at = states[id].attributes || {};
    if (!id.startsWith("sensor.") || at.device_class !== "power" || !["W", "kW", "MW", "mW"].includes(at.unit_of_measurement) || gone.has(id)) continue;
    const row = hass.entities?.[id];
    if (row?.hidden_by || row?.hidden || row?.disabled_by || list(at.entities).length || list(at.entity_id).length) continue;   // a sum of others would count them twice
    const name = nameOf(hass, id), area = areaIdOf(hass, id), short = tight(name);
    if (WHOLE.test(name)) continue;
    const called = mains.filter((room) => tight(room.name).length > 3 && short.includes(tight(room.name))).sort((a, b) => b.name.length - a.name.length)[0];
    const piece = pieces.filter((one) => WORKS[one.kind].words.test(name)), room = mains.find((one) => area && one.area === area) || !area && (called
      || COOKS.test(name) && kitchens.length === 1 && kitchens[0] || piece.length === 1 && roomAt(home, piece[0]));
    rows.push({id, name:name.replace(/\s+(device )?power$/i, ""), device:row?.device_id || id, room:room ? room.id : ""});
  }
  return rows;
}
/* How the watts split over the rooms. read: a reading's value and unit, or null. */
export function powerOf(meters, read) {
  const best = new Map();
  for (const meter of meters) {
    const now = read(meter.id), v = now && watts(parseFloat(now[0]), now[1]);
    if (!Number.isFinite(v) || v < 0) continue;
    const other = best.get(meter.device);
    if (!other || v > other.watts) best.set(meter.device, {...meter, watts:v});
  }
  const rows = [...best.values()].sort((a, b) => b.watts - a.watts), rooms = new Map();
  for (const row of rows) rooms.set(row.room, (rooms.get(row.room) || 0) + row.watts);
  return {rows, rooms, total:rows.reduce((sum, row) => sum + row.watts, 0)};
}
/* green, through amber, to red: 5 W is next to nothing, a kettle or a heater is as much as a room gets to use */
export const load = (v) => Math.max(0, Math.min(1, Math.log10(Math.max(v, 1) / 5) / Math.log10(3000 / 5)));
const PENCE = {GBP:"p", USD:"¢", EUR:"c", AUD:"c", CAD:"¢", NZD:"c"};
export function costOf(w, tariff, number) {   // what an hour of it costs
  if (!tariff?.price) return "";
  const v = w / 1000 * tariff.price, small = PENCE[tariff.code];
  return v < 1 && small ? number(v * 100, v < .1 ? 1 : 0) + small : tariff.symbol + number(v, v < .1 ? 3 : 2);
}

/* ---------- What happened at a door or a gate ---------- */
const GAP = 120000, LONGEST = 600000;
export const outsideDoors = (home) => home.openings.filter((opening) => opening.door && opening.sensor && !opening.inner && hostOf(home, opening.room));
export const personSensor = (camera) => `binary_sensor.${camera.split(".")[1]}_person_occupancy`;

/* The day's visits, newest first. Each is what the sensors really recorded: an outside door or gate opening, with whoever a
   camera saw and what Sentient said within two minutes of it. past: {entity: [[when, state], …]}. */
export function visitsOf(home, past, said = [], now = Date.now(), most = 12) {
  const steps = [], went = (id, from, on, off) => {
    const rows = past?.[id] || [];
    rows.forEach(([when, state], i) => {
      const before = rows[i - 1]?.[1];
      if (i && state === "on" && before === "off") steps.push({at:when, ...from, do:on});
      if (off && i && state === "off" && before === "on") steps.push({at:when, ...from, do:off});
    });
  };
  for (const door of outsideDoors(home)) went(door.sensor, {id:door.sensor, opening:door.id, name:door.name, side:door.side, gate:isGate(door, hostOf(home, door.room)) ? 1 : 0}, "open", "shut");
  for (const camera of home.cameras) went(personSensor(camera.id), {id:personSensor(camera.id), camera:camera.id, name:camera.name}, "person");
  steps.sort((a, b) => a.at - b.at);
  const visits = [];
  for (const step of steps) {
    const last = visits.at(-1);
    if (last && step.at - last.steps.at(-1).at < GAP && step.at - last.steps[0].at < LONGEST) last.steps.push(step);
    else visits.push({steps:[step]});
  }
  const alerts = visits.filter((visit) => visit.steps.some((step) => step.do === "open")).slice(-most).reverse();
  for (const visit of alerts) {
    visit.steps = visit.steps.filter((step, i, all) => !(step.do === "person" && all.slice(0, i).some((one) => one.id === step.id && step.at - one.at < 20000)));   // one person, seen again and again
    const [from, to] = [visit.steps[0].at, visit.steps.at(-1).at];
    for (const row of said) { const at = Date.parse(row.time); if (row.said && at > from - 5000 && at < Math.min(now, to + 30000)) visit.steps.push({at, said:row.said, do:"said"}); }
    visit.steps = visit.steps.sort((a, b) => a.at - b.at).slice(0, 14);
    visit.from = visit.steps[0].at; visit.to = visit.steps.at(-1).at;
  }
  return alerts;
}
/* Playing one back: each thing that happened gets time to be seen, and the waits between them are cut short. */
const DWELL = 2.4, LEAD = 1.6, TAIL = 2.6;   // seconds on the screen
export function reel(visit) {
  const marks = [[0, visit.from - 4000]];
  let u = LEAD;
  visit.steps.forEach((step, i) => {
    if (i) u += Math.max(.5, Math.min(DWELL, (step.at - visit.steps[i - 1].at) / 1000));
    marks.push([u, step.at]);
  });
  const end = u + TAIL;
  marks.push([end, visit.to + 4000]);
  return {end, at(seconds) {
    const i = Math.max(1, marks.findIndex(([v]) => v >= Math.min(seconds, end))), [a, from] = marks[i - 1], [b, to] = marks[i];
    return from + (to - from) * Math.max(0, Math.min(1, (seconds - a) / Math.max(.001, b - a)));
  }};
}

/* ---------- The sun ---------- */
const RAD = Math.PI / 180;
const days = (when) => when / 86400000 + 2440587.5 - 2451545;   // since the start of 2000
const along = (n) => { const g = (357.528 + .9856003 * n) * RAD; return 280.46 + .9856474 * n + 1.915 * Math.sin(g) + .02 * Math.sin(2 * g); };   // the sun, round its yearly path
/* Something in the sky, seen from a place on the ground: `l` round the sun's yearly path, `b` above it. */
function seen(n, l, b, latitude, longitude) {
  const tilt = (23.439 - 4e-7 * n) * RAD;
  const right = Math.atan2(Math.cos(tilt) * Math.sin(l) - Math.tan(b) * Math.sin(tilt), Math.cos(l)), down = Math.asin(Math.sin(b) * Math.cos(tilt) + Math.cos(b) * Math.sin(tilt) * Math.sin(l));
  const hour = ((18.697374558 + 24.06570982441908 * n) * 15 + longitude) * RAD - right, lat = latitude * RAD;
  const up = Math.asin(Math.sin(lat) * Math.sin(down) + Math.cos(lat) * Math.cos(down) * Math.cos(hour));
  const round = Math.atan2(-Math.sin(hour), Math.tan(down) * Math.cos(lat) - Math.sin(lat) * Math.cos(hour));
  return {up:up / RAD, round:(round / RAD + 360) % 360};
}
/* Where it is at a moment, in degrees: up from the horizon, and round from north. Good to a hundredth or so. */
export const sunAt = (when, latitude, longitude) => seen(days(when), along(days(when)) * RAD, 0, latitude, longitude);
/* The moon the same way, to within a degree or so. phase: 0 new, a quarter, half for full, three quarters; lit: how much of it shines. */
export function moonAt(when, latitude, longitude) {
  const n = days(when), wave = (deg) => Math.sin(deg * RAD), M = 134.963 + 13.064993 * n, D = 297.85 + 12.190749 * n, F = 93.272 + 13.22935 * n;
  const l = 218.316 + 13.176396 * n + 6.289 * wave(M) + 1.274 * wave(2 * D - M) + .658 * wave(2 * D) - .186 * wave(357.528 + .9856003 * n) - .114 * wave(2 * F), b = 5.128 * wave(F) + .281 * wave(M + F) + .173 * wave(2 * D - F);
  const phase = (((l - along(n)) / 360) % 1 + 1) % 1;
  return {...seen(n, l * RAD, b * RAD, latitude, longitude), phase, lit:(1 - Math.cos(phase * 2 * Math.PI)) / 2};
}
/* The way to the sun from the model, for a house whose front faces `north` degrees round from north. */
export function sunWay({up, round}, north) {
  const turn = (round - north) * RAD, flat = Math.cos(up * RAD);
  return [Math.sin(turn) * flat, Math.sin(up * RAD), -Math.cos(turn) * flat];
}
/* How much of it gets through the weather: from what the forecast says, and how much of the sky is cloud when that is known. */
const SKY = {sunny:1, "clear-night":1, windy:.8, partlycloudy:.65, "windy-variant":.5};
export const sunshine = (state, cloud) => DOWN.includes(state) ? 1 : Object.hasOwn(SKY, state) ? Number.isFinite(cloud) ? Math.max(.25, 1 - cloud / 130) : SKY[state] : 0;
/* Low in the sky it is weaker and redder. */
export const sunColour = (up) => { const k = Math.max(0, Math.min(1, up / 30)); return [1, .62 + .3 * k, .3 + .5 * k].map((c) => c * Math.max(0, Math.min(1, up / 6))); };
