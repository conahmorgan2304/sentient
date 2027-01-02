/* A single searchable catalogue for the editor, not a second set of saved settings.
 * Keep stable kinds, and the same rendering and placement tools in both tabs. */
import { FURNITURE } from "./sentient-dashboard-house-furniture.js";
import { OUTDOORS } from "./sentient-dashboard-house-machines.js";

export const CATEGORIES = [
  ["living", "Living room", ["sofa","corner","armchair","low","tv","bookcase","cabinet","rug","plant","footstool","fireplace","stove","tree","sidetable","aquarium"]],
  ["bedroom", "Bedroom", ["bed","bunk","bedside","wardrobe","drawers","cot","shoerack","coatstand","dressingtable","standingmirror"]],
  ["kitchen", "Kitchen", ["table","chair","worktop","sink","cooker","fridge","washer","dishwasher","oven","hood","kettle","coffee","microwave","toaster","mixer","winecooler","laundrybasket","kitchenbin","clothesairer"]],
  ["bathroom", "Bathroom", ["bath","shower","basin","toilet","radiator"]],
  ["study", "Study", ["desk","officechair","uprightpiano","workbench","toolchest","printer","router"]],
  ["technology", "Appliances, lamps and speakers", ["purifier","diffuser","fan","heater","floorlamp","tablelamp","speaker","wallspeaker","walltablet","vacuum","boiler","aircon","dehumidifier","hoover","console","cinema","panel","rack","battery","softener","smoke","leak","gardenlight","mower","solar","electricmeter","watermeter"]],
  ["outside", "For the garden", ["car","motorbike","bicycle","veg","gardenbench","flowerplanter","wheeliebin","greenhouse","picnictable","barbecue","rotaryline","sunlounger","waterbutt","gardentree","parasol","gardenstorage","compostbin","wheelbarrow","birdbath","birdtable","hosereel","raisedplanter","gardenfountain","weatherstation","mailbox","shrub","pool"]],
  ["structures", "Structures and boundaries", ["stairs","shed","box","steps","pergola","woodfence","picket","stonewall","metalrail","hedge","trellisarch","pond"]],
  ["pets", "Pets and play", ["hutch","cattree","littertray","trampoline","round","gardenswing","gardenslide","rabbitrun","dogkennel","sandpit"]],
];

const aliases = {
  sofa: "couch settee", corner: "corner couch sectional l shaped sofa", armchair: "lounge chair",
  low: "coffee table side table", sidetable: "end table occasional table", tv: "television telly",
  drawers: "chest drawers dresser", wardrobe: "closet", standingmirror: "full length mirror freestanding mirror",
  washer: "washing machine laundry", laundrybasket: "hamper", kitchenbin: "rubbish trash garbage waste bin",
  mailbox:"postbox letterbox parcel package deliveries", router:"modem wifi internet network", electricmeter:"electricity energy power meter", watermeter:"water flow consumption meter", weatherstation:"wind rain temperature weather station", shrub:"bush plant",
  wheeliebin: "rubbish trash garbage outdoor waste bin", cooker: "stove range", fridge: "refrigerator",
  walltablet: "wall panel kiosk screen tablet", wallspeaker: "echo dot alexa wall mounted",
  basin: "sink washbasin", toilet: "loo wc", hoover: "vacuum cleaner", vacuum: "robot hoover",
  workbench: "work bench garage workshop", toolchest: "tool box toolbox rolling cabinet",
  hutch: "rabbit cage bunny house", rabbitrun: "rabbit pen bunny enclosure",
  dogkennel: "dog house pet shelter", sandpit: "sandbox sand box", aquarium: "fish tank",
  raisedplanter: "raised garden bed vegetable planter", gardenfountain: "water feature fountain",
  barbecue: "bbq grill", sunlounger: "deck chair sun lounger", waterbutt: "rain barrel",
  woodfence: "wood fence wooden boundary privacy", picket: "picket fence", metalrail: "metal railing fence",
  greenhouse: "green house glasshouse", pergola: "patio canopy", gardenstorage: "storage chest deck box",
  pool:"swimming pool swim water above ground in ground", gardenlight: "outdoor lamp", gardenswing: "swing set", gardenslide: "slide", trellisarch: "garden arch",
};

const norm = (value) => String(value || "").normalize("NFKD").toLocaleLowerCase()
  .replace(/\p{M}/gu,"").replace(/[^\p{L}\p{N}]+/gu," ").trim();

export function itemsFor(structures, {mode, hasGarden, category, query, translate = text => text}) {
  const items = new Map(Object.entries(FURNITURE).map(([kind,[name,w,d]]) => [kind,{kind,name,w,d}]));
  if (mode === "things") for (const [kind,name,w,d] of structures) {
    if (!["steps","pool"].includes(kind) || hasGarden) items.set(kind,{kind,name,w,d});
  }
  const all = [], seen = new Set();
  for (const [group,title,kinds] of CATEGORIES) for (const kind of kinds) {
    if (!items.has(kind) || seen.has(kind)) continue;
    all.push({...items.get(kind),group,title}); seen.add(kind);
  }
  // Future additions remain searchable even before a specific group is assigned.
  for (const [kind,item] of items) if (!seen.has(kind)) all.push({...item,group:OUTDOORS.includes(kind)?"outside":"living",title:OUTDOORS.includes(kind)?"For the garden":"Living room"});
  const words = norm(query).split(" ").filter(Boolean);
  return all.filter(row => words.length
    ? words.every(word => norm([row.kind,row.name,translate(row.name),row.title,translate(row.title),aliases[row.kind]].join(" ")).includes(word))
    : category === "all" || row.group === category);
}
