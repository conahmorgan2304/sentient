/* How the house view looks. Sizes follow the space it is given (container queries), not the browser window. */
export const FONT = "\"Sentient Saira\",Roboto,\"Segoe UI\",system-ui,sans-serif";

/* Saira, from Sentient's own files, so nothing is fetched from outside the house */
let font = null;
export function useFont() {
  font ??= new FontFace("Sentient Saira", `url(${new URL("./vendor/saira-latin.woff2", import.meta.url)})`, {weight:"100 900", stretch:"50% 125%", display:"swap"})
    .load().then((face) => document.fonts.add(face)).catch(() => {});
  return font;
}

export const CSS = `
:host{position:absolute;inset:0;display:block;container-type:size;color-scheme:dark;--void:#000;--cy:#00fff7;--ice:#e6ffff;--dim:#86b4bd;--glass:#021a20;--heed:#ff7a3d;--lamp:#ffd9a3;--edge:#00fff73d}
*{box-sizing:border-box;min-width:0}
#app{color:var(--ice);font:400 16px/1.35 "Sentient Saira",Roboto,"Segoe UI",system-ui,sans-serif;-webkit-tap-highlight-color:transparent;user-select:none}
button,input{font:inherit;color:inherit}button{background:none;border:0;padding:0;cursor:pointer}
p,ul{margin:0;padding:0;list-style:none}b{font-weight:500}[hidden]{display:none!important}
:focus-visible{outline:2px solid var(--cy);outline-offset:3px}
#app{position:absolute;inset:0;overflow:hidden;background:radial-gradient(60% 46% at 50% 43%,#02222a 0,#010c11 52%,#000 100%)}
#house,#tags{position:absolute;inset:0;width:100%;height:100%}
#house{touch-action:none}#tags{pointer-events:none}
#orb{position:absolute;left:0;top:0;will-change:transform;-webkit-mask:radial-gradient(closest-side,#000 86%,#0000);mask:radial-gradient(closest-side,#000 86%,#0000)}
#orb canvas{display:block;width:100%;height:100%}#talk{position:absolute;border-radius:50%}#orb:empty~#talk{box-shadow:inset 0 0 70px #00fff729,inset 0 0 0 1px #00fff74d}

#app::before{content:"";position:absolute;inset:auto 0 0;height:300px;background:linear-gradient(#0000,#000 62%);opacity:0;transition:opacity .4s;pointer-events:none;z-index:1}#app.near::before,#app.inside::before{opacity:1}footer,#day,#shelf,#open,#voice,#clock,#sky,#state{z-index:2}
/* the three things worth reading from across the room */
#clock{position:absolute;left:36px;top:26px;text-align:left;display:grid;gap:6px}
#clock b{font-weight:200;font-stretch:125%;font-size:84px;line-height:.86;letter-spacing:-1.5px;font-variant-numeric:tabular-nums}
#clock span,#sky span{color:var(--dim);font-size:17px}
#sky{position:absolute;right:36px;top:26px;text-align:right;display:grid;gap:6px}
#sky :is(#wind,#power-now,#energy-today),#sky :is(#wind,#power-now,#energy-today) span{font-size:13px;max-width:190px;line-height:1.15}
#sky b{font-weight:200;font-stretch:125%;font-size:44px;line-height:.95}
#voice{position:absolute;left:50%;top:26px;width:min(860px,48cqw);transform:translateX(-50%);text-align:center;font-weight:300;font-size:31px;line-height:1.24;text-wrap:balance}
#voice.long{font-size:21px;max-height:220px;overflow:auto;text-align:left;user-select:text;text-wrap:pretty;padding:0 8px;background:#000a;border-radius:12px}
#voice button{color:var(--heed);border-bottom:1px solid #ff7a3d80;line-height:1.1}
#state{position:absolute;left:50%;transform:translateX(-50%);font-size:17px;color:var(--dim);text-align:center}

/* names and things, pinned to the model */
.tag{position:absolute;left:0;top:0;pointer-events:auto;white-space:nowrap;will-change:transform;transition:opacity .25s}
.room{display:grid;justify-items:center;gap:1px;padding:6px 8px;font-size:15px;line-height:1.1;color:#c4ebf0;text-shadow:0 0 4px #000,0 0 10px #000,0 1px 2px #000}
.room b{font-size:16px;color:#fff;white-space:normal;text-align:center;text-wrap:balance}.room i{font-style:normal;font-size:14px;color:var(--lamp);font-variant-numeric:tabular-nums}
[data-lens=warmth] .room i{font-size:27px;font-weight:300;font-stretch:112%;color:#fff}
[data-lens=mind] .room i,[data-lens=watch] .room i{color:var(--cy)}
.thing{width:44px;height:44px;display:grid;place-items:center;border-radius:50%}
.thing svg{width:30px;height:30px;padding:6px;border-radius:50%;fill:none;stroke:#8fc4cd;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round;background:#000b0ec4;box-shadow:0 0 0 1px #00fff738;transition:background .2s,box-shadow .2s}
.thing ha-icon{--mdc-icon-size:20px;width:30px;height:30px;display:grid;place-items:center;border-radius:50%;color:#8fc4cd;background:#000b0ec4;box-shadow:0 0 0 1px #00fff738}.thing.on ha-icon{color:#00181a;background:var(--cy);box-shadow:0 0 18px 2px #00fff7a8}.on-item ha-icon{--mdc-icon-size:26px;color:var(--c,var(--cy))}.things ha-icon{--mdc-icon-size:20px;width:32px;height:32px;display:grid;place-items:center;border-radius:50%;flex:none;box-shadow:0 0 0 1px var(--edge)}.things .on ha-icon{background:var(--cy);color:#00181a}
.thing.wait svg,.thing.wait ha-icon{animation:wait .7s ease-in-out infinite alternate}@keyframes wait{to{opacity:.45}}
.thing.on svg{stroke:#00181a;background:var(--cy);box-shadow:0 0 18px 2px #00fff7a8}
.thing:hover svg{box-shadow:0 0 0 2px var(--cy)}
.warn{padding:6px 11px;border-radius:99px;background:#1c0700e0;color:#ffc2a3;font-size:15px;box-shadow:0 0 0 1.5px var(--heed),0 0 22px #ff5c1e59}
.warn i{font-style:normal;color:#ff9e70}
.eye{width:44px;height:44px;display:grid;place-items:center;border-radius:50%}.eye svg{width:30px;height:30px;padding:6px;border-radius:50%;fill:none;stroke:#d5f4f7;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round;background:#000b0ee0;box-shadow:0 0 0 1px var(--cy)}.eye:hover svg{box-shadow:0 0 0 2px var(--cy)}.eye.on svg{color:#ffb08a;stroke:currentColor;box-shadow:0 0 14px 2px currentColor}
.yard{padding:6px 14px;border-radius:99px;font-size:14px;color:#c4ebf0;background:#000b0ec4;box-shadow:0 0 0 1px #00fff766}.yard::after{content:"";position:absolute;inset:-8px}.yard:hover{color:#fff;box-shadow:0 0 0 2px var(--cy)}.yard svg{width:17px;height:17px;margin:-3px 7px -3px -3px;vertical-align:middle;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.yard.on{color:#ffb08a;box-shadow:0 0 0 1px currentColor,0 0 14px currentColor}
.star{width:44px;height:44px;display:grid;place-items:center}.star::before{content:"";width:9px;height:9px;border-radius:50%;background:#fff;box-shadow:0 0 14px 4px var(--cy)}.star[aria-pressed=true]::before{width:15px;height:15px}
.room.flat{grid-auto-flow:column;align-items:baseline;gap:7px}
.room::after,.warn::after,#voice button::after{content:"";position:absolute;inset:-7px}#voice button{position:relative}

/* one shelf under the house: only what this view is about, no boxes */
#shelf{position:absolute;left:36px;right:36px;display:flex;justify-content:center;align-items:flex-start;gap:14px}
.on-item{display:grid;justify-items:center;gap:8px;width:104px;font-size:14px;line-height:1.15;text-align:center;color:#d5f4f7}
.on-item u{text-decoration:none;display:grid;place-items:center;width:62px;height:62px;border-radius:50%;background:radial-gradient(circle,#00090c 60%,#0000 61%),conic-gradient(var(--c,var(--cy)) calc(var(--v,1)*360deg),#00fff724 0);box-shadow:0 0 26px -6px var(--c,var(--cy))}
.on-item svg{width:26px;height:26px;fill:none;stroke:var(--c,var(--cy));stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
.quiet{color:var(--dim);font-size:18px;padding-top:20px}
.pill{min-height:48px;padding:0 20px;border-radius:99px;box-shadow:inset 0 0 0 1px var(--edge)}.pill:hover{box-shadow:inset 0 0 0 1.5px var(--cy)}
#shelf .pill{align-self:center;margin:-22px 0 0 12px}
#therm{position:relative;width:min(1180px,100%);height:128px}
#therm svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
#therm .r{position:absolute;transform:translateX(-50%);font-size:14px;color:#cfeef2;white-space:nowrap;text-align:center}
#therm input{position:absolute;left:0;right:0;top:52px;width:100%;height:44px;margin:0;opacity:0;cursor:ew-resize}
#therm output{position:absolute;top:88px;transform:translateX(-50%);font-size:20px;white-space:nowrap}
.cam{position:relative;flex:0 1 268px;text-align:left;color:var(--dim);font-size:15px;display:grid;gap:6px}
.cam img,.cam s{display:block;width:100%;height:92px;object-fit:cover;border-radius:3px;background:#02161b;filter:saturate(.75) contrast(1.05)}.cam s{display:grid;place-items:center;text-decoration:none;font-size:14px}
.cam.hot img,.cam.hot s{box-shadow:0 0 0 2px var(--heed),0 0 26px #ff5c1e66}.cam.hot{color:#ffc2a3}.cam em{font-style:normal;color:var(--heed);margin-left:.4em}
.line{flex:0 1 330px;display:grid;gap:4px;font-size:16px;line-height:1.3}.line small{font-size:14px;color:var(--dim)}
.go{min-height:48px;padding:0 24px;border-radius:99px;background:var(--cy);color:#001a1c;font-weight:500}

footer{position:absolute;left:36px;right:36px;bottom:74px;display:grid;grid-template-columns:minmax(max-content,1fr) minmax(200px,560px) minmax(max-content,1fr);gap:28px;align-items:center}
#lens,#modes{display:flex;gap:2px}#modes{justify-content:flex-end}
#lens button,#modes button{min-height:52px;padding:0 15px;display:flex;align-items:center;gap:9px;font-size:17px;color:var(--dim);border-radius:99px}
#lens svg,#modes svg,#send svg{width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round;flex:none}
#lens button:hover,#modes button:hover{color:#fff}
#lens button[aria-pressed=true]{color:#fff;background:linear-gradient(#00fff71f,#00fff70a);box-shadow:inset 0 0 0 1px #00fff766,0 0 26px -8px var(--cy)}#lens button[aria-pressed=true] svg{color:var(--cy)}
#modes button[aria-pressed=true]{color:var(--cy)}
#ask{position:relative}
#q{width:100%;height:56px;padding:0 64px 0 26px;border-radius:99px;border:0;background:#01141a;box-shadow:inset 0 0 0 1px var(--edge);font-size:18px;user-select:text}#q::placeholder{color:#7fabb4}#q:focus{outline:0;box-shadow:inset 0 0 0 1.5px var(--cy),0 0 40px -10px var(--cy)}
#send{position:absolute;right:5px;top:5px;width:46px;height:46px;border-radius:50%;display:grid;place-items:center;color:var(--cy)}

#day{position:absolute;left:36px;right:36px;bottom:12px;height:50px}
#trace{position:absolute;left:0;top:0;width:100%;height:26px}
#hours span{white-space:nowrap;position:absolute;top:29px;transform:translateX(-50%);font-size:13px;color:#6f9ba4;font-variant-numeric:tabular-nums}
#when{position:absolute;left:0;top:-9px;width:100%;height:44px;margin:0;appearance:none;background:none;cursor:ew-resize}
#when::-webkit-slider-runnable-track{height:44px}#when::-webkit-slider-thumb{appearance:none;width:3px;height:36px;margin-top:4px;background:#fff;box-shadow:0 0 12px 2px var(--cy);border-radius:2px}
#when::-moz-range-thumb{width:3px;height:36px;border:0;background:#fff;box-shadow:0 0 12px 2px var(--cy)}
#hours i{font-style:normal}#hours .hi{color:#c4ebf0}
#now{position:absolute;transform:translateX(-50%);z-index:3;min-height:44px;padding:0 20px;border-radius:99px;background:#fff;color:#001a1c;font-weight:500}

/* a room opened */
#open{position:absolute;display:grid;gap:20px;align-content:start}
#app.writing #open{left:12px!important;right:12px!important;top:12px!important;bottom:auto!important;width:auto!important;max-width:600px;max-height:none!important;margin:0 auto;overflow:visible!important;z-index:9;padding:16px;border-radius:28px;background:#010b0ef7;box-shadow:inset 0 0 0 1px var(--edge)}#app.writing #open>:not(#room-content),#app.writing #room-content>:not(div:first-child,form:focus-within),#app.writing #room-content>div:first-child>:not(h2){display:none}#app.writing #open h2{margin:0;font-size:22px}
#room-content{display:contents}#room-nav button,#out-of{touch-action:manipulation}
#open h2{margin:0;font-weight:200;font-stretch:118%;font-size:46px;line-height:1}
#open .temp{font-size:19px;color:var(--dim)}#open .temp b{color:#fff}
.dimmer{position:relative;height:60px;border-radius:14px;overflow:hidden;background:#01141a;box-shadow:inset 0 0 0 1px var(--edge)}
.dimmer>span{position:absolute;inset:0;width:var(--v);background:linear-gradient(90deg,#33200d,#a8743f)}.dimmer label{position:absolute;inset:0;display:flex;justify-content:space-between;align-items:center;padding:0 20px;font-size:18px;pointer-events:none;color:#fff;text-shadow:0 0 6px #000a}
.dimmer input{position:absolute;inset:0;width:100%;height:100%;opacity:0;margin:0;cursor:ew-resize}
#open .things{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:2px 18px}#open .things button{display:flex;align-items:center;gap:10px;min-height:48px;font-size:17px;color:var(--dim);text-align:left}#open .things button.on{color:#fff}
#open .things svg{width:32px;height:32px;padding:6px;border-radius:50%;fill:none;stroke:currentColor;stroke-width:1.7;flex:none;box-shadow:0 0 0 1px var(--edge)}#open .on svg{background:var(--cy);stroke:#00181a}
#open .know{display:grid;gap:10px;font-size:16px;color:#c4ebf0}#open .know li{padding-left:20px;position:relative}#open .know li::before{content:"";position:absolute;left:2px;top:8px;width:7px;height:7px;border-radius:50%;background:#fff;box-shadow:0 0 10px 3px var(--cy)}
#open .back{justify-self:start;min-height:44px;font-size:16px}
.cams{display:flex;gap:12px}.cams .cam{flex:0 1 220px}

#hint{position:absolute;z-index:1;transform:translateX(-50%);white-space:nowrap;font-size:15px;color:var(--dim)}
footer,#shelf,#day,#state,#voice,#tags{transition:opacity .5s}
#voice .clock{font-weight:500;color:var(--cy);font-variant-numeric:tabular-nums;margin-right:.4em}
.meter{position:relative;flex:0 1 160px;min-width:120px;text-align:left;display:grid;gap:2px;padding-top:12px;color:#d5f4f7;font-size:15px;line-height:1.2}.meter::before{content:"";position:absolute;inset:0 0 auto;height:4px;border-radius:2px;background:linear-gradient(90deg,var(--c) var(--v),#00fff71f 0);box-shadow:0 0 16px -2px var(--c)}
.meter b{font-size:24px;font-weight:400;color:#fff}.meter small{font-size:14px;color:var(--dim)}.meter>span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#shelf .replays{display:flex;white-space:nowrap;flex:none;align-items:center;gap:8px;margin:0 8px 0 0}.replays svg,.visit svg{width:20px;height:20px;fill:currentColor;stroke:none;flex:none}
.visit{flex:0 0 auto;max-width:230px;min-height:56px;display:flex;align-items:center;gap:10px;padding:6px 16px 6px 12px;text-align:left;font-size:15px;line-height:1.2;color:#d5f4f7;border-radius:14px;box-shadow:inset 0 0 0 1px var(--edge)}.visit:hover{box-shadow:inset 0 0 0 1.5px var(--cy)}.visit svg{color:var(--heed)}.visit b{display:block;font-size:19px;font-weight:400;color:#fff}
#shelf:has(.visit){overflow-x:auto;justify-content:safe center;scrollbar-width:none}#shelf:has(.visit) .pill{margin:0 6px 0 0}.visits{display:flex;flex-wrap:wrap;gap:8px}
.step{flex:0 1 200px;font-size:16px;line-height:1.25;color:var(--dim);opacity:.45;transition:opacity .3s,color .3s}.step b{display:block;font-weight:400;font-size:14px}.step.was{opacity:.75}.step.on{opacity:1;color:#fff}.step.on b{color:var(--heed)}
#open .using{display:flex;align-items:center;gap:8px;font-size:18px;color:#d5f4f7;margin-top:6px}#open .using b{font-weight:500;color:var(--c)}#open .using svg{width:22px;height:22px;fill:none;stroke:var(--c,#ffd27a);stroke-width:1.7;stroke-linejoin:round;stroke-linecap:round}
#open .things button span{min-width:0}#open .things small{display:block;font-size:14px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
@container(max-width:1500px) and (min-width:761px){#clock b{font-size:60px}#sky b{font-size:30px}#voice{font-size:24px}#hours span:nth-last-child(2){display:none}footer{grid-template-columns:auto minmax(200px,1fr) auto;gap:12px;left:18px;right:18px}#lens button span{display:none}#lens button[aria-pressed=true] span{display:inline}#modes button span{display:none}#lens button,#modes button{padding:0 13px}#shelf,#day{left:18px;right:18px}.on-item{width:86px}#clock{left:18px}#sky{right:18px}.room b{font-size:14px}.room i{font-size:13px}.thing svg{width:26px;height:26px;padding:5px}}
@container(max-width:760px){#app.near::before{height:58%;background:linear-gradient(#0000,#000 22%)}footer{left:12px;right:12px;bottom:58px;grid-template-columns:minmax(0,1fr);gap:8px}#clock{left:16px;top:14px}#clock b{font-size:44px}#clock span,#sky span{font-size:14px}#sky{right:16px;top:14px}#sky b{font-size:24px}#voice{top:84px;width:calc(100cqw - 32px);font-size:19px}#state{font-size:15px}#lens{justify-content:space-between}#lens button{flex:1;justify-content:center;padding:0 6px;min-height:46px;font-size:15px;gap:6px}#lens button svg{width:19px;height:19px}#lens:not(:has([hidden])) button:not([aria-pressed=true]) span{display:none}#lens:not(:has([hidden])) button[aria-pressed=true]{flex:none;padding:0 16px}#modes{display:none}#q{height:50px;font-size:16px}#send{width:40px;height:40px}
#day{left:16px;right:16px;bottom:6px}#hours span:nth-child(even){display:none}#shelf{left:0;right:0;padding:0 12px;overflow-x:auto;justify-content:flex-start;scrollbar-width:none;gap:4px}.on-item{flex:0 0 76px;font-size:13px}.on-item u{width:46px;height:46px}.on-item svg{width:20px;height:20px}#shelf .pill{margin:0;flex:none;white-space:nowrap;padding:0 16px}.cam{flex:0 0 150px}.cam img,.cam s{height:64px}.line{flex:0 0 240px;font-size:15px}
.room{font-size:13px}.room b{font-size:13px}.room i{font-size:12px}[data-lens=warmth] .room i{font-size:16px}.thing svg{width:24px;height:24px;padding:4px}.warn{font-size:13px;padding:4px 9px}#open h2{font-size:32px;margin-right:108px;overflow-wrap:anywhere}#open{gap:14px!important}#open .temp{margin-top:4px;font-size:16px;line-height:1.3}.cam{flex:0 0 132px;font-size:12.5px;line-height:1.2;gap:4px;height:92px;align-content:start}.cam img,.cam s{height:58px;font-size:12px}#therm .r{font-size:0}#therm{margin-top:-32px;flex:none}#therm output{font-size:16px}}
#talk{z-index:1}
/* the new look: solid rooms on a lit floor, floors to pick down the side, a Look menu, and a room's controls on a card */
#app.solid{background:radial-gradient(70% 55% at 50% 58%,#072f39 0,#03141a 55%,#010508 100%)}
#app.solid[data-look=warm]{background:radial-gradient(70% 55% at 50% 58%,#33200f 0,#150d07 55%,#050302 100%)}
#app.solid[data-look=blueprint]{background:radial-gradient(70% 55% at 50% 58%,#0a2a63 0,#051434 55%,#010510 100%)}
#floors{position:absolute;left:24px;top:46%;transform:translateY(-50%);z-index:2;display:grid;gap:8px;width:140px}
#floors button{min-height:52px;padding:8px 14px;border-radius:14px;text-align:left;font-size:16px;line-height:1.15;color:var(--dim);background:#01141ad9;box-shadow:inset 0 0 0 1px var(--edge);overflow-wrap:anywhere}
#floors button[aria-pressed=true]{color:#fff;box-shadow:inset 0 0 0 1.5px var(--cy),0 0 22px -8px var(--cy)}
#floors button img{display:block;width:100%;height:58px;object-fit:contain;margin-bottom:4px}
#floors button svg,#tools svg{width:20px;height:20px;flex:none;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
#floors .gardens{display:flex;align-items:center;gap:10px}
#app.solid #shelf{justify-content:safe center;overflow:auto hidden;scrollbar-width:none;box-sizing:content-box;padding-top:18px}
#tools{position:absolute;right:20px;top:max(124px,var(--weather-bottom,0px));z-index:3;display:grid;gap:8px;width:156px}
#tools button{min-height:52px;display:flex;align-items:center;gap:12px;padding:0 16px;border-radius:16px;font-size:16px;color:#c4ebf0;background:#01141ad9;box-shadow:inset 0 0 0 1px var(--edge);text-align:left}
#tools button[aria-expanded=true]{color:#fff;box-shadow:inset 0 0 0 1.5px var(--cy),0 0 22px -8px var(--cy)}
#app.with-tools #foldw,#app.with-tools #flip{display:none}
#look-menu,#find-menu{position:absolute;right:188px;top:124px;z-index:6;width:min(430px,calc(100% - 220px));max-height:calc(100% - 250px);overflow:auto;padding:16px;border-radius:20px;background:#02161c;box-shadow:0 0 0 1px var(--edge),0 16px 44px #000c}
#look-menu:not([hidden]),#find-menu:not([hidden]){display:grid;gap:10px;align-content:start}
#look-menu h3{margin:0;font-size:22px;font-weight:400;color:#fff}
#look-menu .styles{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
#look-menu .styles button{display:grid;gap:6px;padding:6px;border-radius:14px;font-size:15px;color:var(--dim);background:#010c10;box-shadow:inset 0 0 0 1px var(--edge);text-align:center}
#look-menu .styles canvas{width:100%;height:auto;aspect-ratio:23/16;border-radius:9px;background:#03141a}
#look-menu .styles canvas[data-swatch=warm]{background:#150d07}#look-menu .styles canvas[data-swatch=blueprint]{background:#051434}
#look-menu .opt{min-height:46px;display:flex;align-items:center;justify-content:space-between;gap:12px;font-size:16px;color:var(--dim);text-align:left}
#look-menu .seg{display:flex;gap:2px;padding:3px;border-radius:14px;background:#010c10}
#look-menu .seg button{min-height:40px;padding:0 12px;border-radius:11px;font-size:15px;color:var(--dim)}
#look-menu [aria-pressed=true]{color:#fff}
#look-menu .styles button[aria-pressed=true]{box-shadow:inset 0 0 0 1.5px var(--cy),0 0 22px -8px var(--cy)}
#look-menu .seg button[aria-pressed=true]{background:var(--cy);color:#00181a;font-weight:600}
#look-menu u{flex:none;position:relative;width:46px;height:26px;border-radius:13px;background:#0b2a31;text-decoration:none}
#look-menu u::after{content:"";position:absolute;left:3px;top:3px;width:20px;height:20px;border-radius:50%;background:#7fa7ae;transition:left .2s}
#look-menu [aria-pressed=true] u{background:var(--cy)}#look-menu [aria-pressed=true] u::after{left:23px;background:#00181a}
#find-menu{width:min(360px,calc(100% - 220px))}
#find-box{min-height:48px;padding:0 14px;border:0;border-radius:12px;font:inherit;font-size:18px;color:#fff;background:#010c10;box-shadow:inset 0 0 0 1px var(--edge)}
#found{display:grid;gap:4px;font-size:15px;color:var(--dim)}
#found button{min-height:48px;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:0 12px;border-radius:12px;font-size:16px;color:#e4fbfd;text-align:left}
#found button:first-child{box-shadow:inset 0 0 0 1px #00fff766;background:#00fff712}
#found b{font-weight:400}#found small{color:var(--dim)}
#app.solid .tag.room:not(.flat){background:#01141ab8;box-shadow:inset 0 0 0 1px var(--edge);border-radius:16px;padding:5px 11px}
#app.solid .tag.room.flat{background:#01141ab8;box-shadow:inset 0 0 0 1px var(--edge);border-radius:99px}
#app.solid #open .things{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
#app.solid #open .things button{flex-direction:column;justify-content:center;gap:6px;min-height:76px;padding:8px 4px;border-radius:14px;font-size:14px;text-align:center;background:#010c10;box-shadow:inset 0 0 0 1px var(--edge)}
#app.solid #open .things button.on{box-shadow:inset 0 0 0 1.5px var(--cy)}
#app.solid #open .things small{font-size:12px}
#app.one-room [data-back],#app.one-room #fold,#app.one-room #foldw,#app.one-room #flip,#app.one-room #flipn{display:none}
#app.solid #room-nav [data-back]{display:none}
.shut-card{position:absolute;right:10px;top:10px;width:44px;height:44px;font-size:26px;color:var(--dim)}
#app.solid #open{padding:18px 20px;border-radius:24px;background:#02161cf2;box-shadow:inset 0 0 0 1px var(--edge),0 18px 50px #000a}
#app.solid.writing #open{background:#02161c}
#app.no-names .tag.room b{display:none}#app.no-buttons .tag.thing{display:none}
@container(max-height:639px) and (min-width:761px){#tools{top:max(92px,var(--weather-bottom,0px));gap:5px}#tools button{min-height:44px}#look-menu,#find-menu{top:92px;max-height:calc(100% - 180px)}#floors{top:54%}#floors button{min-height:44px}#floors button img{display:none}}
@container(max-width:900px){#tools{width:52px}#tools button{padding:0;justify-content:center}#tools span{display:none}#look-menu,#find-menu{right:82px;width:min(430px,calc(100% - 100px))}}
#app.slim-tools #tools{right:6px;top:max(236px,var(--weather-bottom,0px));width:44px}#app.slim-tools #tools button{min-height:44px;padding:0;justify-content:center;border-radius:14px}#app.slim-tools #tools span,#app.slim-tools #tools [data-leave],#app.slim-tools #foldt{display:none}
#app.slim-tools #look-menu,#app.slim-tools #find-menu{left:12px;right:12px;width:auto;top:124px}
@container(max-width:480px){#look-menu .opt{flex-wrap:wrap}#look-menu .seg button{padding:0 10px;font-size:14px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
/* one tap back to the dashboard */
#flipn{left:12px}#fold{right:12px}#fold,#flipn{position:absolute;z-index:2;min-height:44px;padding:0 14px 0 10px;display:flex;align-items:center;gap:6px;border-radius:99px;font-size:15px;color:#c4ebf0;box-shadow:inset 0 0 0 1px var(--edge)}
#fold svg,#flipn svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
#modes button{white-space:nowrap}@container(max-width:2150px){#modes button span{display:none}#modes button{padding:0 13px}#modes #flip span{display:inline}}@container(min-width:1101px){#modes #foldw span{display:inline}}
@container(max-width:1100px) and (min-width:761px){#voice{width:40cqw;font-size:21px}#sky b{font-size:24px}#clock b{font-size:52px}}
@container(max-height:519px) and (min-width:761px){#clock b{font-size:40px}#clock,#sky,#voice{top:10px}#voice{font-size:19px}#modes #flip span{display:none}}
@container(min-width:761px) and (max-width:900px){#modes #flip span{display:none}}
@container(max-width:400px){#flipn,#fold{font-size:14px;padding:0 10px 0 8px;gap:4px}#flipn svg,#fold svg{width:17px;height:17px}#flipn{left:8px}#fold{right:8px}}@container(max-width:375px){#sky b{font-size:20px}#clock b{font-size:38px}}
/* no recorder, no strip along the bottom: everything moves down into its place */
.no-day footer{bottom:24px}@container(max-width:760px){.no-day footer{bottom:12px}}
/* inside a room: the model fades out behind the clock and, on a wide screen, behind the room's own controls */
#app::after{content:"";position:absolute;inset:0;background:linear-gradient(#000 108px,#0000 150px),linear-gradient(90deg,#0000 calc(57% - 72px),#000 calc(57% - 8px));opacity:0;transition:opacity .4s;pointer-events:none;z-index:1}#app.near::after{opacity:1}#app.near #orb{z-index:2;pointer-events:none}#app.near #tags{z-index:1}
@container(max-width:760px){#app::after{background:linear-gradient(#000 78px,#0000 120px)}}
/* more: what is on, what needs doing, the way out, own views */
.warn svg{width:15px;height:15px;margin:-3px 6px -3px -2px;vertical-align:middle;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.mark{width:44px;height:44px;display:grid;place-items:center;border-radius:50%}.mark svg,.mark ha-icon{--mdc-icon-size:18px;width:30px;height:30px;padding:6px;border-radius:50%;fill:none;stroke:#00181a;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;color:#00181a;background:var(--cy);box-shadow:0 0 18px 2px #00fff7a8}.mark ha-icon{display:grid;place-items:center;padding:0}.mark.heed svg{stroke:#1c0700;background:var(--heed);box-shadow:0 0 20px 3px #ff5c1ea8}.mark.wait{opacity:.5}
.thing.music{touch-action:none}.thing.music::before{content:"";position:absolute;inset:3px;border-radius:50%;box-shadow:0 0 0 1.5px var(--cy);animation:beat 1.8s ease-out infinite}@keyframes beat{to{transform:scale(1.65);opacity:0}}
.thing.note svg{stroke:#ffd9a3;box-shadow:0 0 0 1px #ffd9a380}.thing em,.on-item em{position:absolute;right:0;top:0;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:var(--lamp);color:#1a0d00;font:500 12px/18px inherit;font-style:normal;text-align:center}
.on-item{flex:none}.on-item u{position:relative}.on-item em{right:-4px;top:-2px;height:22px;min-width:22px;border-radius:11px;background:var(--c);color:#00181a;font-size:14px;line-height:22px}
[data-lens=more] #shelf{box-sizing:content-box;justify-content:safe center;overflow:auto hidden;overscroll-behavior:contain;scrollbar-width:none;padding:28px 4px 0}[data-lens=more] #shelf::-webkit-scrollbar{display:none}[data-lens=more] #shelf>.pill{flex:none;margin:4px 0 0;align-self:flex-start;white-space:nowrap;min-height:54px}[data-lens=more] #shelf>.quiet{padding-top:14px;max-width:60ch}
.on-item.row{gap:3px;width:112px;font-size:14px}.on-item.row u{width:54px;height:54px;margin-bottom:4px}.on-item.row>span:not([class]){max-width:100%;overflow:hidden;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}.on-item small{font-size:13px;color:var(--dim)}.on-item.open small,.on-item.hot small,.on-item.battery small{color:#ff9e70}.on-item.wait{opacity:.5}.on-item ha-icon{display:grid;place-items:center}
#shelf .go{box-shadow:none}.kept{display:flex;flex:none;align-items:center;gap:0}.kept .off{width:44px;height:44px;font-size:22px;color:var(--dim)}
[data-lens=more] #shelf .visit{flex:none;margin:0}[data-lens=more] #shelf .step{flex:none}
.cam.big{flex:0 0 min(420px,60cqw)}.cam.big img,.cam.big s{height:112px}
/* a lamp held */
#card{position:absolute;z-index:5;left:50%;bottom:168px;width:min(440px,calc(100% - 24px));transform:translateX(-50%);display:grid;gap:16px;padding:18px;border-radius:22px;background:#00090cf2;box-shadow:inset 0 0 0 1px #00fff766,0 0 60px -10px #00fff780}
.dimmer>span{background:linear-gradient(90deg,#0000,color-mix(in srgb,var(--c,#a8743f) 62%,#000)),#1a1208}.swatch{position:absolute;right:8px;top:8px;width:44px;height:44px;display:grid;place-items:center}.swatch::before{content:"";width:26px;height:26px;border-radius:50%;background:var(--c);box-shadow:0 0 0 2px #0009,0 0 0 3px #fff9}.dimmer:has(.swatch) label{padding-right:62px}
.tints{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:8px}.tints button{height:44px;border-radius:12px;background:var(--c);box-shadow:inset 0 0 0 1px #fff3}.tints button:hover{box-shadow:0 0 0 2px #fff}
.blinds{display:grid;gap:10px}.blinds>p{display:flex;align-items:center;gap:10px;margin:0;font-size:18px}.blinds>p svg{width:24px;height:24px;flex:none;fill:none;stroke:var(--cy);stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.blinds small{margin-left:auto;color:var(--dim);font-size:16px}.blinds .pill{flex:1;text-align:center}.blinds .pill:disabled{opacity:.4}.dimmer.blind>span{background:linear-gradient(90deg,#00333a,#00a3a8)}
.chips{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.chips>span{color:var(--dim)}.chips .pill{min-height:44px;padding:0 16px;font-size:16px}.chips .pill svg{width:18px;height:18px;margin:-3px 6px -3px -2px;vertical-align:middle;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}#card .chips{justify-content:space-between}
/* music, words and notes in a room */
.tune{display:grid;grid-template-columns:32px minmax(0,1fr) 48px;gap:6px 12px;align-items:center}.tune>svg,.round svg,.pins svg,.word svg{width:22px;height:22px;fill:none;stroke:var(--cy);stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.tune p{display:grid}.tune b,.tune small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tune small{color:var(--dim);font-size:14px}.round{width:48px;height:48px;display:grid;place-items:center;border-radius:50%;box-shadow:inset 0 0 0 1px var(--edge)}.tune input{grid-column:1/-1;width:100%;height:32px;margin:0;accent-color:var(--cy)}
.pins{display:grid;gap:2px}.pins li{display:grid;grid-template-columns:28px minmax(0,1fr) 44px;align-items:center;font-size:17px}.pins svg{stroke:var(--lamp)}.pins button{height:44px;font-size:22px;color:var(--dim)}.pins .sure{color:#fff;background:#7a2a08;border-radius:50%}
.word{position:relative}.word input{width:100%;height:50px;padding:0 58px 0 20px;border:0;border-radius:99px;background:#01141a;box-shadow:inset 0 0 0 1px var(--edge);font-size:17px;user-select:text}.word input::placeholder{color:#7fabb4}.word input:focus{outline:0;box-shadow:inset 0 0 0 1.5px var(--cy)}.word button{position:absolute;right:3px;top:3px;width:44px;height:44px;display:grid;place-items:center;border-radius:50%}
#ghost{position:absolute;left:0;top:0;z-index:4;pointer-events:none;width:62px;height:62px;display:grid;place-items:center;border-radius:50%;background:var(--cy);box-shadow:0 0 40px 6px #00fff7a0}#ghost svg{width:30px;height:30px;fill:none;stroke:#00181a;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
/* stood inside a room, and nobody here */
#out-of{position:absolute;z-index:3;transform:translateX(-50%);background:#00090ce0;white-space:nowrap}.inside #voice,.inside #state,.inside #shelf{display:none}
#clock,#sky,#fold,#flipn{transition:opacity .5s}.idle footer,.idle #day,.idle #sky,.idle #fold,.idle #flipn,.idle #state,.idle #now{opacity:0;pointer-events:none}
/* the sky behind it */
#air{position:absolute;inset:0;pointer-events:none;overflow:hidden;--night:0;--fog:0}#air i{position:absolute;inset:0;transition:opacity 3s}
.stars{opacity:calc(var(--night)*.8);background:radial-gradient(1px 1px at 12% 18%,#fff,#0000),radial-gradient(1.4px 1.4px at 27% 9%,#cff,#0000),radial-gradient(1px 1px at 38% 27%,#fff,#0000),radial-gradient(1.6px 1.6px at 47% 6%,#fff,#0000),radial-gradient(1px 1px at 56% 21%,#cff,#0000),radial-gradient(1.4px 1.4px at 66% 11%,#fff,#0000),radial-gradient(1px 1px at 73% 30%,#fff,#0000),radial-gradient(1.6px 1.6px at 84% 16%,#cff,#0000),radial-gradient(1px 1px at 93% 26%,#fff,#0000),radial-gradient(1px 1px at 5% 34%,#fff,#0000),radial-gradient(1px 1px at 97% 8%,#fff,#0000)}
#air .body,#air .clouds>i{inset:auto;left:0;top:0;transition:opacity 1.5s}#air svg{display:block;width:100%;height:100%;overflow:visible}
.sun::before{content:"";position:absolute;inset:-60%;border-radius:50%;opacity:calc(1 - var(--cloud)*.6);background:radial-gradient(#ffc56b70,#ffab4a30 22%,#ff9d3c12 42%,#ff9d3c00 68%)}.sun svg{position:relative}.sun circle{fill:none;stroke:#ffb347;opacity:calc(1 - var(--cloud)*.9)}
.sun .disc{fill:#ffe9bd;stroke:none;opacity:calc(1 - var(--cloud)*.55);filter:drop-shadow(0 0 9px #ffb347)}.sun .ring{stroke-width:1.2}.sun .ticks{stroke-width:7;stroke-dasharray:1.4 8.286}
.moon svg{filter:drop-shadow(0 0 12px #9fe8ff90)}.moon path{fill:#dff6ff}.moon .dark{fill:#04161c;stroke:#9fe8ff66;stroke-width:1;opacity:var(--night)}
.clouds path{fill:#06222af2;stroke:#8fe9f2;stroke-width:1.1;vector-effect:non-scaling-stroke}.clouds .in{fill:none;opacity:.55}.clouds svg{animation:drift 46s ease-in-out infinite alternate}.clouds i:nth-child(even) svg{animation-duration:62s;animation-direction:alternate-reverse}@keyframes drift{from{transform:translateX(-9px)}to{transform:translateX(9px)}}
#app:not([data-lens=light]):not(.tale) :is(.body,.clouds),#app:not(.shut) :is(.body,.clouds){opacity:0!important}
.fog{opacity:calc(var(--fog)*.8);background:linear-gradient(#0000 30%,#9fc6cc2e 55%,#9fc6cc12 80%,#0000)}
.alert #voice{color:#ffc2a3}
@media(prefers-reduced-motion:reduce){.thing.music::before,.clouds svg{animation:none}}
@container(max-width:760px){#card{bottom:96px}.on-item.row{width:92px}.cam.big{flex-basis:70cqw}.cam.big img,.cam.big s{height:58px}#room-nav{padding-right:104px}[data-lens=more] #shelf .on-item u{width:46px;height:46px}[data-lens=more] #shelf .on-item{gap:4px;font-size:13px;width:88px}[data-lens=more] #shelf .on-item svg{width:20px;height:20px}[data-lens=more] #shelf>.pill{min-height:46px}.on-item.row u{margin:0}.on-item.row>span:not([class]){-webkit-line-clamp:1}}
/* "Why?": what it saw, what it did and the reason */
.ask-why{position:relative;min-height:32px;padding:2px 14px;border-radius:99px;font-size:15px;color:var(--ice);box-shadow:inset 0 0 0 1px #00fff766;white-space:nowrap}.ask-why::after{content:"";position:absolute;inset:-7px}.ask-why:hover{box-shadow:inset 0 0 0 1.5px var(--cy)}
#voice .ask-why{color:#fff;border:0;font-size:17px;padding:4px 18px;vertical-align:middle;margin-left:6px}.line .ask-why{margin-left:8px}.step .ask-why{display:block;margin-top:6px}
#why{position:absolute;z-index:5;left:50%;top:50%;transform:translate(-50%,-50%);width:min(620px,calc(100% - 24px));max-height:calc(100% - 32px);display:grid;grid-template-rows:auto minmax(0,1fr) auto;gap:16px;padding:22px 24px;border-radius:22px;background:#000a0e;box-shadow:inset 0 0 0 1px #00fff766,0 0 90px -10px #00fff780}
#why header{display:flex;align-items:baseline;justify-content:space-between;gap:16px}#why h2{margin:0;font-weight:300;font-stretch:112%;font-size:28px;line-height:1.1}#why time{font-size:20px;color:var(--cy);font-variant-numeric:tabular-nums}
#why .body{overflow:hidden auto;display:grid;gap:16px;align-content:start;scrollbar-width:thin;scrollbar-color:#00fff766 #0000}#why .facts{display:grid;gap:16px;align-content:start}#why section{display:grid;gap:6px}#why h3{margin:0;font-weight:400;font-size:15px;color:var(--dim)}#why p{font-size:18px;line-height:1.35;user-select:text;overflow-wrap:anywhere}#why small{display:block;margin-top:2px;font-size:15px;color:var(--dim)}#why .none{color:#c4ebf0}#why .chips{justify-content:flex-end}
.film{position:relative;width:100%;aspect-ratio:16/9;overflow:hidden;border-radius:6px;background:#02161b;box-shadow:0 0 0 1px #00fff780,0 0 44px -6px #00fff780}.film img,.film video{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}.film img,.film video{transition:opacity .4s}.film video,.film.moving img{opacity:0}.film.moving video{opacity:1}
/* the story of your day: the house, the clip on its own screen, and the words along the bottom */
#film{position:absolute;z-index:2;animation:beamed .45s cubic-bezier(.2,.8,.2,1)}#film .film{height:100%}@keyframes beamed{from{opacity:0;transform:scaleY(.02)}}
.tale footer,.tale #day,.tale #shelf,.tale #state,.tale #fold,.tale #flipn,.tale #now,.tale #hint,.tale #sky{display:none}.tale #tags{pointer-events:none}.tale #tags *{pointer-events:none!important}
.tale::before{height:300px;opacity:1!important}#tale{position:absolute;z-index:3;display:flex;flex-direction:column;gap:12px}#tale .caption{flex:0 1 auto;margin-bottom:auto}#tale .marks,#tale .keys,#tale .when{flex:none}.tale #orb{z-index:2;pointer-events:none}
#tale .when{display:flex;align-items:baseline;gap:12px;font-size:18px;color:var(--dim)}#tale .when b{font-weight:300;font-stretch:112%;font-size:26px;color:var(--cy);font-variant-numeric:tabular-nums}
#tale .caption{max-width:62ch;font-weight:300;font-size:25px;line-height:1.3;color:#fff;text-wrap:pretty;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}
#tale .keys{display:flex;align-items:center;gap:10px;overflow-x:auto;scrollbar-width:none;padding:2px}#tale .keys>*{flex:none}#tale .round{width:52px;height:52px}#tale .round svg{width:24px;height:24px;fill:none;stroke:#fff;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}#tale .round:hover{box-shadow:inset 0 0 0 1.5px var(--cy)}#tale .round[aria-pressed=true] svg{stroke:var(--cy)}#tale .pill{white-space:nowrap}#tale .pill[data-tell=close]{position:sticky;right:-2px;background:#02161b;box-shadow:inset 0 0 0 1px #00fff766,0 0 0 8px #000,-16px 0 12px #000}#tale .pill.on{color:var(--cy);box-shadow:inset 0 0 0 1px var(--cy)}
.marks{display:flex;gap:5px}.marks button{position:relative;flex:1;max-width:120px;height:4px;border-radius:2px;background:#00fff72e}.marks button::after{content:"";position:absolute;inset:-14px -2px}.marks .was{background:#00fff780}.marks .on{background:var(--cy);box-shadow:0 0 14px var(--cy)}.marks .alert{background:#ff7a3d4d}.marks .alert.was{background:#ff7a3da0}.marks .alert.on{background:var(--heed);box-shadow:0 0 14px var(--heed)}
.sums{display:flex;flex-wrap:wrap;gap:8px 40px;margin-bottom:auto}.sums li{display:grid;font-size:16px;color:var(--dim)}.sums b{font-weight:200;font-stretch:120%;font-size:46px;line-height:1;color:#fff;font-variant-numeric:tabular-nums}
#voice .hello{display:inline-flex;align-items:center;gap:8px;margin-top:12px;border:0;color:#fff;font-size:18px;line-height:1.2;background:#00fff714;box-shadow:inset 0 0 0 1px #00fff799,0 0 34px -8px var(--cy)}#voice .hello>svg{width:18px;height:18px;fill:currentColor;flex:none}
@container(min-width:761px){#why{left:24px;right:24px;top:auto;bottom:16px;transform:none;width:auto;max-height:min(52%,460px);padding:18px 24px;gap:12px}#why .body:has(.slot){grid-template-columns:minmax(0,34%) minmax(0,1fr);gap:28px}#why .facts{display:block;columns:2 300px;column-gap:32px}#why section{break-inside:avoid;margin-bottom:14px}}
@container(max-height:519px) and (min-width:761px){#why{max-height:calc(100% - 20px);bottom:10px}#tale{gap:6px}#tale .caption{font-size:18px;-webkit-line-clamp:2}#tale .round{width:44px;height:44px}#tale .pill{min-height:44px}#tale .when b{font-size:20px}.sums b{font-size:30px}}
@container(max-width:760px){#why{padding:18px}#why h2{font-size:23px}#why p{font-size:17px}#tale{gap:10px}#tale .when{min-height:52px;padding-left:66px;align-items:center}#tale .caption{font-size:19px;-webkit-line-clamp:4}#tale .sums{margin-top:62px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}.sums b{font-size:34px}.sums li{font-size:13px;line-height:1.2;align-content:start}#tale .round{width:46px;height:46px}#tale .keys{gap:8px}#tale .pill{min-height:46px;padding:0 16px}#voice .hello{font-size:16px;margin-top:8px}}
#broken{position:absolute;inset:0;z-index:6;display:grid;place-content:center;justify-items:center;gap:20px;font-size:20px;background:#000d}
`;

export const EDITOR_CSS = `
:host{color-scheme:dark;--void:#000;--cy:#00fff7;--ice:#e6ffff;--dim:#86b4bd;--glass:#021a20;--heed:#ff7a3d;--lamp:#ffd9a3;--edge:#00fff73d}
*{box-sizing:border-box;min-width:0}
button,input,select,textarea{font:inherit;color:inherit}button{background:none;border:0;padding:0;cursor:pointer}p{margin:0}[hidden]{display:none!important}
:focus-visible{outline:2px solid var(--cy);outline-offset:3px}
#edit{position:fixed;inset:0;z-index:99;background:#000;color:var(--ice);font:400 16px/1.35 "Sentient Saira",Roboto,"Segoe UI",system-ui,sans-serif;user-select:none;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);display:grid;grid-template:auto minmax(0,1fr) auto auto/minmax(0,1fr)}
#edit header{padding:10px 14px 6px;display:grid;gap:8px}#edit .top,#edit .bar{display:flex;align-items:center;gap:10px}
#edit h2{margin:0;font-weight:300;font-stretch:112%;font-size:20px;line-height:1.2}#edit .top{flex-wrap:wrap;gap:6px 10px}#edit h2{flex:1 1 auto;white-space:nowrap}#e-state{order:9;flex:1 0 100%;min-height:19px;color:var(--dim);font-size:14px;text-align:right}
#edit #e-panel .row .go{color:#00181a}#edit .go{min-height:44px;padding:0 24px;border-radius:99px;background:var(--cy);color:#00181a;font-weight:500}
#edit .ghost{min-height:44px;padding:0 18px;border-radius:99px;box-shadow:inset 0 0 0 1px var(--edge)}#edit svg:not(.board){width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
#edit .ic{width:44px;height:44px;display:grid;place-items:center;border-radius:50%;box-shadow:inset 0 0 0 1px var(--edge)}#edit button:disabled{opacity:.32}
#edit .seg{display:flex;flex:1;border-radius:99px;background:#02161b;padding:3px}#edit .seg button{flex:1 1 auto;min-height:40px;padding:0 10px;border-radius:99px;color:var(--dim);font-size:15px}#edit .seg button[aria-pressed=true]{background:#043a42;color:#fff}
#edit .modes{grid-row:3;margin:8px 14px 0}
#edit .board{grid-row:2;width:100%;height:100%;touch-action:none;display:block;cursor:grab}
#edit .aids{display:flex;flex-wrap:wrap;gap:8px}#edit .aids button{flex:none;font-size:14px;padding:0 14px;white-space:nowrap}#edit .aids [aria-pressed=true],#edit .aids [aria-expanded=true]{background:#043a42;box-shadow:inset 0 0 0 1.5px var(--cy)}
#edit .board.tracing .rm{fill-opacity:.18}#edit .ruler path{stroke:var(--lamp);stroke-width:2.5;fill:none}#edit .ruler circle{fill:var(--lamp)}
#e-aid{position:absolute;z-index:5;right:10px;top:150px;width:min(360px,calc(100% - 20px));max-height:calc(100% - 170px);overflow:auto;display:grid;gap:10px;align-content:start;padding:16px;border-radius:18px;background:#02161c;box-shadow:0 0 0 1px var(--edge),0 16px 44px #000c}
#e-aid h3{margin:0;font-weight:400;font-size:18px}#e-aid p{color:var(--dim);font-size:14px}#e-aid label{display:grid;gap:4px;font-size:14px}#e-aid .row{display:flex;flex-wrap:wrap;gap:8px}#e-aid button.ghost{text-align:left;min-height:44px}#e-aid [aria-pressed=true]{background:#043a42;box-shadow:inset 0 0 0 1.5px var(--cy)}
#e-aid input:not([type]),#e-aid input[inputmode]{min-height:44px;padding:0 12px;border:0;border-radius:10px;background:#010c10;box-shadow:inset 0 0 0 1px var(--edge)}#e-aid .file{display:flex;align-items:center;justify-content:center;cursor:pointer}#e-aid .file input{position:absolute;width:1px;height:1px;opacity:0}
#e-3d{grid-area:2/1;justify-self:end;align-self:stretch;position:relative;width:45%;min-height:0;background:radial-gradient(70% 60% at 50% 55%,#072f39 0,#010508 100%);box-shadow:inset 1px 0 0 var(--edge)}#e-3d canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:ew-resize}#e-3d p{position:absolute;left:10px;bottom:6px;color:var(--dim);font-size:13px;pointer-events:none}
#edit.with-3d .board{width:55%;justify-self:start}
@media(max-width:899px) and (orientation:portrait){#edit.with-3d .board{grid-area:2/1}}
/* an upright phone has no room beside the plan: the view goes under it */
@media(max-width:899px) and (orientation:portrait){#edit.with-3d .board{width:100%;height:55%;align-self:start}#e-3d{justify-self:stretch;align-self:end;width:auto;height:45%;box-shadow:inset 0 1px 0 var(--edge)}}
#e-panel{grid-row:4;height:228px;overflow:auto;padding:12px 14px 14px;display:grid;gap:12px;align-content:start;overscroll-behavior:contain}
#e-panel p{color:var(--dim);line-height:1.35}#e-panel p.big{color:#fff;font-size:20px;font-weight:300}#e-panel p.warnline{color:#ffc2a3}
#edit input.nm{width:100%;height:46px;padding:0 14px;border:0;border-radius:12px;background:#02161b;box-shadow:inset 0 0 0 1px var(--edge);font-size:19px;user-select:text}
#edit button,#edit select,#edit label{touch-action:manipulation}#edit .row{display:flex;flex-wrap:wrap;gap:8px}#edit .row button{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 16px;border-radius:99px;box-shadow:inset 0 0 0 1px var(--edge);font-size:15px;color:#d5f4f7}
#edit .catalogue{display:grid;gap:10px;min-width:0}
#edit .catalogue-tools{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:6px;align-items:end}
#edit .catalogue-tools label{display:grid;gap:4px;min-width:0;font-size:13px;color:var(--dim)}
#edit .catalogue-tools input{width:100%;min-width:0;height:46px;padding:0 8px;border:0;border-radius:12px;background:#02161b;color:#fff;font:inherit;box-shadow:inset 0 0 0 1px var(--edge);user-select:text}
#edit .catalogue-tools .ghost{min-width:44px;padding:0 10px}
#edit .catalogue-results{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
#edit .catalogue-results button{display:flex;align-items:center;gap:8px;text-align:left;min-height:52px;padding:8px 10px;border-radius:12px;box-shadow:inset 0 0 0 1px var(--edge);font-size:14px;color:#d5f4f7;overflow-wrap:anywhere}
#edit .catalogue-results button span{min-width:0}#edit .catalogue-results button svg{flex:0 0 20px}#edit .catalogue-results button small{display:block;color:var(--dim);font-size:12px;margin-top:3px}
#edit .catalogue-results p{grid-column:1/-1}#edit .catalogue-count{font-size:12px}
#edit .bar .ic{flex:0 0 44px}#edit #e-floors{overflow-x:auto;scrollbar-width:thin}#edit #e-floors button{flex:1 0 auto;white-space:nowrap}
#edit .finder-tools{grid-template-columns:minmax(0,1fr) auto}
#edit .finder-results{display:grid;gap:6px}
#edit .finder-results button{display:grid;gap:3px;text-align:left;min-height:48px;padding:8px 12px;border-radius:12px;box-shadow:inset 0 0 0 1px var(--edge);overflow-wrap:anywhere}
#edit .finder-results small{color:var(--dim);font-size:12px}
#edit [data-e=find-layout][aria-expanded=true]{background:#043a42;color:#fff}
#edit .catalogue :is(button,input,select):focus-visible{outline:2px solid var(--cy);outline-offset:2px}
@media(max-width:400px){#edit .catalogue-tools{gap:4px}#edit .catalogue-tools .ghost{min-width:44px;padding:0 6px}}
#edit .nums{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}#edit .nums label{display:grid;gap:4px;font-size:14px;color:var(--dim)}
#edit select{width:100%;height:46px;padding:0 10px;border:0;border-radius:12px;background:#02161b;color:#fff;font:inherit;box-shadow:inset 0 0 0 1px var(--edge)}
#edit .entity-field{display:grid;align-content:start;gap:4px}
#edit .entity-control{display:grid;grid-template-columns:minmax(0,1fr) 44px;align-items:center;gap:6px}
#edit .entity-search-label{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
#edit .entity-picker{width:min(520px,calc(100% - 24px));max-height:calc(100dvh - 24px);padding:0;border:1px solid var(--edge);border-radius:16px;background:#02161c;color:var(--ice)}
#edit .entity-picker::backdrop{background:#000a}
#edit .entity-picker-body{display:grid;grid-template-rows:auto auto auto minmax(0,1fr) auto;gap:10px;padding:16px;max-height:calc(100dvh - 28px)}
#edit .entity-picker h2{white-space:normal}#edit .entity-picker label{display:grid;gap:4px;font-size:14px;color:var(--dim)}
#edit .entity-picker input{width:100%;min-height:46px;padding:0 12px;border:1px solid var(--edge);border-radius:10px;background:#010c10;color:var(--ice);font-size:16px;user-select:text}
#edit .entity-picker .finder-results{grid-row:4;align-content:start;overflow:auto;overscroll-behavior:contain;padding:4px}
#edit .entity-picker .row{grid-row:5;justify-content:end}
#edit .entity-picker [aria-current=true]{background:#043a42;box-shadow:inset 0 0 0 1px var(--cy)}
.num{display:grid;grid-template-columns:44px minmax(0,1fr) 44px;gap:4px 0;align-items:center}.num span{grid-column:1/-1;font-size:14px;color:var(--dim)}.num button{height:46px;font-size:24px;background:#02161b;border-radius:12px 0 0 12px}.num button:last-child{border-radius:0 12px 12px 0}
.num input{height:46px;border:0;background:#02161b;text-align:center;font-size:18px;font-variant-numeric:tabular-nums;border-radius:0;user-select:text}
#edit .tick{display:flex;align-items:center;gap:10px;min-height:44px}#edit .tick input{width:22px;height:22px;accent-color:var(--cy)}
.board text{font-family:inherit;text-anchor:middle;pointer-events:none}.board .grid{stroke:#00fff70f;fill:none}.board .ghost{fill:none;stroke:#86b4bd4d;stroke-dasharray:4 6}
.board .rm{fill:#032027}.board .rm.out{fill:#041811;stroke:#00fff755;stroke-dasharray:3 5}.board .rm.out:where(.high){fill:#0a2a1b}.board .rm.out:where(.low){fill:#02100c}.board .rm.kin{fill:#043039}.board .rm.sel{fill:#06515b}.board .rm.bad{fill:#3a1505}.board .rm.bad.sel{fill:#5c220a}
.board .wall{stroke:var(--cy);stroke-width:3;stroke-linecap:square;fill:none}.board .gap{stroke:#000;stroke-width:7}.board .leaf,.board .swing,.board .pane{fill:none;stroke:#e6ffff;stroke-width:1.8}.board .swing{stroke-opacity:.35;stroke-width:1.2}.board .blind{fill:none;stroke:var(--lamp);stroke-width:4;stroke-linecap:round}.board .blind.sel{stroke-width:6}.board .leaf.sel,.board .pane.sel{stroke:#fff;stroke-width:3}
.board .nm{fill:#fff;font-weight:500}.board .nm.part{fill:var(--dim)}.board .dim{fill:#9fd0d8}.board .way{fill:#5f8a93;font-size:13px}.board .compass circle{fill:#000c;stroke:#00fff755}.board .compass path{fill:var(--cy)}.board .compass .sun{fill:#ffc861;stroke:none}
.board .it{fill:#0a2a24;stroke:#00fff766;stroke-width:1.3}.board .it.live{stroke:#00fff7cc}.board .it.sel{fill:#06515b;stroke:#fff}.board .fu path{fill:#05242a;stroke:#00fff72b;stroke-width:1;stroke-linejoin:round}.board .fu.live path{fill:#07343b;stroke:#00fff799}.board .fu.sel path{fill:#0b6671;stroke:#fff}
.board .rail{fill:none;stroke:#00fff7;stroke-width:2.4;stroke-linecap:round}.board .tread,.board .arrow{fill:none;stroke:#00fff755}.board .arrow{stroke:#e6ffff;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.board .grip{fill:var(--cy);stroke:#000;stroke-width:3}.board .grip.soft{fill:#00171a;stroke:var(--cy);stroke-width:2}.board .stood circle{fill:var(--heed);stroke:#000;stroke-width:2}.board .stood text{fill:#000;font-size:13px;font-weight:600;text-anchor:middle}.board .guide{stroke:var(--heed);stroke-dasharray:6 5}
.board .dot circle{fill:#00171a;stroke:var(--cy);stroke-width:1.5}.board .dot.lamp circle{stroke:var(--lamp)}.board .dot path{fill:none;stroke:#d5f4f7;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}.board .dot.lamp path{stroke:var(--lamp)}.board .dot.camera circle{stroke:#d5f4f7}.board .tie{fill:none;stroke:var(--lamp);stroke-opacity:.35;stroke-width:1.5;stroke-dasharray:2 5}.board .tie.sel{stroke-opacity:.9}.board .dot.kin circle{stroke:#fff}.board .ground{pointer-events:none}.board.lining .it,.board.lining .fu path{fill:none;stroke:#e6ffff}.board.lining .fu path{stroke-opacity:.4}.board .sight{fill:#00fff714;stroke:#00fff766;stroke-width:1.2;stroke-dasharray:4 4}.board .sight.sel{fill:#00fff730;stroke:var(--cy);stroke-dasharray:none}.board .sight.bare{fill:none}.board .dot.sel circle{fill:#06515b;stroke:#fff;stroke-width:2.5}
@media(min-width:900px){#edit{grid-template:auto auto minmax(0,1fr)/420px minmax(0,1fr)}#edit header{grid-area:1/1}#edit .modes{grid-area:2/1}#e-panel{grid-area:3/1;height:auto}#edit .board,#e-3d{grid-area:1/2/-1/3}#e-aid{left:10px;right:auto;top:170px;width:400px}}
@media(max-height:640px) and (max-width:899px){#e-panel{height:168px}}
/* a phone on its side: the tools beside the plan, which would have no height left under them */
@media(min-width:600px) and (max-width:899px) and (max-height:640px) and (orientation:landscape){#edit{grid-template:auto auto minmax(0,1fr)/minmax(0,320px) minmax(0,1fr)}#edit header{grid-area:1/1;max-height:62vh;overflow:auto}#edit .modes{grid-area:2/1}#e-panel{grid-area:3/1;height:auto}#edit .board,#e-3d{grid-area:1/2/-1/3}}
@media(max-width:400px){#edit .modes button{padding:0 6px;font-size:14px}}

#e-panel>label{display:grid;gap:4px;font-size:14px;color:var(--dim)}#e-panel summary{min-height:44px;display:flex;align-items:center;cursor:pointer;color:var(--dim)}#e-panel summary::before{content:"";width:8px;height:8px;margin:0 10px 0 4px;border:solid var(--cy);border-width:0 2px 2px 0;transform:rotate(-45deg)}#e-panel [open]>summary::before{transform:rotate(45deg)}
#e-panel details[open]{display:grid;gap:10px}#e-panel .looks>*,#e-panel .looks::details-content>*{margin-bottom:10px}#edit input[type=color]{width:100%;height:46px;padding:5px;border:0;border-radius:12px;background:#02161b;box-shadow:inset 0 0 0 1px var(--edge);cursor:pointer}#edit input[type=color]::-webkit-color-swatch-wrapper{padding:0}#edit input[type=color]::-webkit-color-swatch{border:0;border-radius:8px}#e-panel h3{margin:8px 0 0;font-size:14px;font-weight:500;color:var(--dim)}#e-panel .ticks{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:0 12px}#e-panel .show .tick{padding:0 4px}#e-panel .tick small{margin-left:8px;color:var(--dim);font-size:13px}#e-panel .show .tick:has(input:not(:checked)) span{opacity:.55}#e-panel textarea{width:100%;height:110px;padding:10px;border:0;border-radius:12px;background:#02161b;color:var(--dim);box-shadow:inset 0 0 0 1px var(--edge);font:13px ui-monospace,monospace;resize:vertical;user-select:text}
`;
