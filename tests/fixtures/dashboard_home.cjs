// The Sentient dashboard card on a small invented house: a page to load the card, with `connectHome()` to give it states.
// Shared by the dashboard tests that need a house with doors, heating, weather, music and a Sentient mind.
const now = Date.now();
const fixture = `<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#04070c}</style>
<script>
window.calls = [];
const state = (id, value, attributes = {}) => ({entity_id:id,state:value,attributes,last_changed:new Date(Date.now()-${40*60000}).toISOString()});
const S = [
 state("camera.front","streaming",{friendly_name:"Front Door"}), state("camera.drive","idle",{friendly_name:"Drive"}), state("camera.back","unavailable",{friendly_name:"Garden"}),
 state("alarm_control_panel.home","armed_home",{friendly_name:"Alarm"}),
 state("binary_sensor.front_door","on",{device_class:"door",friendly_name:"Front Door"}),
 state("binary_sensor.back_door","off",{device_class:"door",friendly_name:"Back Door"}),
 state("binary_sensor.kitchen_window","off",{device_class:"window",friendly_name:"Kitchen Window"}),
 state("binary_sensor.bed_window","on",{device_class:"window",friendly_name:"Bedroom Window"}),
 state("binary_sensor.gate","off",{device_class:"door",friendly_name:"Side Gate"}),
 state("binary_sensor.garage","unavailable",{device_class:"garage_door",friendly_name:"Garage Door"}),
 state("binary_sensor.drive_person_occupancy","off",{friendly_name:"Drive person occupancy"}),
 state("binary_sensor.front_person_occupancy","on",{friendly_name:"Front person occupancy"}),
 state("climate.living","heat",{friendly_name:"Living Room",current_temperature:20.1,temperature:21,hvac_action:"heating",hvac_modes:["off","heat","auto"]}),
 state("climate.bed","heat",{friendly_name:"Bedroom",current_temperature:18.4,temperature:19,hvac_action:"idle",hvac_modes:["off","heat","auto"]}),
 state("sensor.living_temp","20.1",{device_class:"temperature",friendly_name:"Living Room Temperature",unit_of_measurement:"°C"}),
 state("sensor.bed_temp","18.4",{device_class:"temperature",friendly_name:"Bedroom Temperature",unit_of_measurement:"°C"}),
 state("sensor.kitchen_temp","22.6",{device_class:"temperature",friendly_name:"Kitchen Temperature",unit_of_measurement:"°C"}),
 state("sensor.bath_temp","24.3",{device_class:"temperature",friendly_name:"Bathroom Temperature",unit_of_measurement:"°C"}),
 state("sensor.office_temp","16.0",{device_class:"temperature",friendly_name:"Office Temperature",unit_of_measurement:"°C"}),
 state("sensor.living_hum","48",{device_class:"humidity",unit_of_measurement:"%",friendly_name:"Living humidity"}),
 state("sensor.bath_hum","67",{device_class:"humidity",unit_of_measurement:"%",friendly_name:"Bath humidity"}),
 state("weather.home","partlycloudy",{friendly_name:"Home",temperature:9.4,apparent_temperature:6.8,humidity:81,pressure:1011,pressure_unit:"hPa",wind_speed:14,wind_speed_unit:"km/h",wind_bearing:225,cloud_coverage:62,uv_index:1}),
 state("sun.sun","above_horizon",{next_rising:new Date(Date.now()+${15*3600000}).toISOString(),next_setting:new Date(Date.now()+${3*3600000}).toISOString()}),
 state("media_player.kitchen_echo","playing",{friendly_name:"Kitchen Echo",media_title:"Everything In Its Right Place",media_artist:"Radiohead",media_content_type:"music",media_duration:251,media_position:80,media_position_updated_at:new Date().toISOString(),volume_level:.4}),
 state("media_player.living_echo","playing",{friendly_name:"Living Room Echo",media_title:"x",media_content_type:"music"}),
 state("assist_satellite.kitchen","idle",{friendly_name:"Kitchen Assist satellite"}), state("assist_satellite.living","listening",{friendly_name:"Living Room Assist satellite"}), state("assist_satellite.bed","unavailable",{friendly_name:"Bedroom Assist satellite"}),
 state("light.a","on",{friendly_name:"Lamp"}), state("switch.p","on",{friendly_name:"Plug"}),
 state("sensor.system_monitor_processor_use","23",{unit_of_measurement:"%"}), state("sensor.system_monitor_memory_use","61",{unit_of_measurement:"%"}), state("sensor.system_monitor_processor_temperature","52",{unit_of_measurement:"°C"}),
 state("sensor.door_battery","9",{device_class:"battery",unit_of_measurement:"%",friendly_name:"Back Door battery"}),
 state("sensor.waste_collection_schedule_refuse","Grey bin in 1 day",{friendly_name:"waste collection schedule refuse","${new Date(Date.now()+86400000).toISOString().slice(0,10)}":"Refuse"}),
 state("sensor.waste_collection_schedule_recycling","Recycling in 8 days",{friendly_name:"waste collection schedule recycling","${new Date(Date.now()+8*86400000).toISOString().slice(0,10)}":"Recycling"}),
 state("sensor.aisent_mind","awake",{ai:{today:42,average_per_day:50},reliability:{enabled:true,clean_rate:.96},self_test:{right:9,total:10},conversation_quality:{clarification_rate:.12},
   self:{status:[{name:"Speaking",status:"ok",why:""},{name:"Hearing",status:"ok",why:""},{name:"Cameras",status:"limited",why:"one offline"},{name:"Heating",status:"ok",why:""}]},
   cognitive_authority:{earned:false,progress:{household_reviewed:6,household_needed:10},why:["needs 4 more reviewed household incidents"]},
   thoughts:["Rain is likely after 4pm, so the washing should come in.","The boys' room has been cold for three nights running.","Frost forecast tonight so I will check the car."],
   learned_overnight:["Dinner is usually at six on weekdays."],lessons:["Do not announce the bins after nine."],wondering:["Is the study heating meant to stay on?"],asked:[],style_notes:["Brief"],appliances:[1,2],
   voice_timings:[{total_ms:1800},{total_ms:2400},{total_ms:5200},{total_ms:1600},{total_ms:2100},{total_ms:1900}],
   security_incidents:[{start:new Date(Date.now()-3600000).toISOString(),end:new Date(Date.now()-3500000).toISOString(),stage:"resolved",sources:["binary_sensor.front_person_occupancy"]}]}),
 state("sensor.aisent_health","ok",{issues:[{name:"Camera",text:"Garden camera is offline"}]}),
 state("sensor.aisent_house","awake"), state("sensor.aisent_room","Kitchen",{quiet_hours:false}),
 state("sensor.aisent_spoken","x",{log:[{time:new Date(Date.now()-600000).toISOString(),said:"The back door was left open."}],noticed:[{time:new Date(Date.now()-1200000).toISOString(),message:"Rabbit hutch light is still on"}]}),
 state("sensor.aisent_screen","x",{coming_up:[{what:"Dentist",at:new Date(Date.now()+86400000).toISOString()}]}),
 state("sensor.aisent_visitors","x",{recent:[{time:new Date(Date.now()-5400000).toISOString(),description:"Parcel left at the front door",parcel:true}]}),
 state("sensor.aisent_memories","412",{unit_of_measurement:"memories"}),
];
const keys={"sensor.aisent_mind":"mind","sensor.aisent_health":"health","sensor.aisent_house":"house","sensor.aisent_room":"likely_room","sensor.aisent_spoken":"last_spoken","sensor.aisent_screen":"screen","sensor.aisent_visitors":"visitors","sensor.aisent_memories":"memories"};
window.connectHome = (page) => {
  const deck = document.createElement("sentient-dashboard-card");
  document.body.append(deck); deck.setConfig({});
  const entities = Object.fromEntries(Object.entries(keys).map(([id,k])=>[id,{entity_id:id,platform:"sentient",translation_key:k}]));
  Object.assign(entities,{"sensor.living_temp":{area_id:"living"},"sensor.bed_temp":{area_id:"bed"},"sensor.kitchen_temp":{area_id:"kitchen"},"sensor.bath_temp":{area_id:"bath"},"sensor.office_temp":{area_id:"office"},"sensor.living_hum":{area_id:"living"},"sensor.bath_hum":{area_id:"bath"}});
  const days=["rainy","partlycloudy","sunny","cloudy","pouring","sunny","partlycloudy"];
  const hass = {states:Object.fromEntries(S.map(s=>[s.entity_id,s])),entities,areas:{living:{name:"Living Room"},bed:{name:"Bedroom"},kitchen:{name:"Kitchen"},bath:{name:"Bathroom"},office:{name:"Office"}},devices:{},
   config:{latitude:53.5,longitude:-2.8},locale:{language:"en"},language:"en",
   callService:(d,s,x)=>calls.push([d,s,x]),
   connection:{subscribeEvents:async()=>()=>{},subscribeMessage:async(fn,msg)=>{
      if(msg.forecast_type==="daily") fn({forecast:days.map((c,i)=>({datetime:new Date(Date.now()+i*86400000).toISOString(),condition:c,temperature:11+i%3,templow:4+i%2,precipitation_probability:[80,20,0,30,90,0,10][i]}))});
      else fn({forecast:Array.from({length:24},(_,i)=>({datetime:new Date(Date.now()+i*3600000).toISOString(),temperature:8+Math.sin(i/4)*3,precipitation_probability:i>6&&i<12?70:5}))});
      return ()=>{}}},
   callWS:async(msg)=>{ if(msg.type==="sentient/dashboard") return {enabled:true,settings:{persona:"Sentient",camera_security_entries:["binary_sensor.front_door","binary_sensor.back_door","binary_sensor.kitchen_window","binary_sensor.bed_window","binary_sensor.gate","binary_sensor.garage"],camera_security_sensors:["binary_sensor.drive_person_occupancy","binary_sensor.front_person_occupancy"],door_camera:["camera.front"],clip_cameras:["camera.drive","camera.back"],heating_entities:["climate.living","climate.bed"],briefing_weather:["weather.home"],sentient_dashboard_alarm:["alarm_control_panel.home"],speakers:["assist_satellite.kitchen","assist_satellite.living","assist_satellite.bed"],media_speakers:["media_player.kitchen_echo","media_player.living_echo"],sentient_dashboard_room_temperatures:["sensor.living_temp","sensor.bed_temp","sensor.kitchen_temp","sensor.bath_temp","sensor.office_temp"]},group_revisions:{lights:"auto",devices:"auto"}}; if(msg.type==="history/history_during_period") return Object.fromEntries(msg.entity_ids.map(id=>[id,Array.from({length:60},(_,i)=>({s:String(30+Math.sin(i/5+id.length)*20)}))])); return {};}};
  deck.hass = hass; window.card = deck;
};
</script><script type="module" src="/sentient_frontend/sentient-dashboard-card.js"></script>`;
module.exports = {fixture, now};
