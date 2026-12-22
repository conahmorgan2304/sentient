// The dashboard's side panels, pages and tap-to-talk behave like the Sentient command centre: Now Playing takes over the
// stream panel, the thermal buttons call only the services they are drawn for, the rain radar loads only on a tap, and
// tap-to-talk runs the household's own script, button, automation or scene before falling back to Assist.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const {createServer} = require("node:http");
const {join, resolve} = require("node:path");
const {chromium, webkit} = require("playwright");

const root = resolve(__dirname, "../custom_components/sentient/frontend");
const {fixture, now} = require("./fixtures/dashboard_home.cjs");

test("dashboard side panels, pages and tap-to-talk follow the command centre", async () => {
  const server = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    if (path === "/") {res.writeHead(200, {"content-type":"text/html"}).end(fixture); return;}
    const file = path.match(/^\/sentient_frontend\/(sentient-(?:dashboard-(?:card|holo|groups|tiles|panes|pages|popups|editors)|i18n)\.js|vendor\/three-r170\.js|i18n\/(?:house\/)?[a-z-]+\.json)$/)?.[1];
    if (!file) {res.writeHead(404).end(); return;}
    try {res.writeHead(200, {"content-type":file.endsWith(".json") ? "application/json" : "text/javascript"}).end(await fs.readFile(join(root, file)));}
    catch {res.end();}
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  let browser;
  try {
    browser = process.env.SENTIENT_DASHBOARD_WEBKIT ? await webkit.launch() : await chromium.launch(process.env.SENTIENT_DASHBOARD_CHROMIUM ? {
      executablePath:process.env.SENTIENT_DASHBOARD_CHROMIUM,
      args:["--no-sandbox","--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"],
    } : {args:["--use-angle=swiftshader","--enable-unsafe-swiftshader","--disable-dev-shm-usage"]});
    const page = await browser.newPage({viewport:{width:1280, height:768}});
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.waitForFunction(() => customElements.get("sentient-dashboard-card"));
    await page.evaluate(() => connectHome());
    const root = (selector) => page.locator(`sentient-dashboard-card >> ${selector}`);
    // a software-rendered WebGL page draws few frames, and Playwright waits for the target to hold still across frames:
    // press buttons from inside the page instead
    const tap = (selector, which = 0) => page.evaluate(([sel, n]) => {
      const nodes = card.shadowRoot.querySelectorAll(sel);
      if (!nodes.length) throw new Error("no " + sel);
      nodes[n < 0 ? nodes.length + n : n].click();
    }, [selector, which]);
    await page.waitForFunction(() => card._profile && card.shadowRoot.querySelector(".rail .per"));

    // Keep the top Core tile clear of the full status strip, including the Doors shortcut.
    await page.evaluate(() => card.setAttribute("panel", ""));
    for (const [width, height] of [[1280, 768], [1280, 640]]) {
      await page.setViewportSize({width, height});
      await page.waitForFunction(([w, h]) => Math.abs(Number(card._stage.style.getPropertyValue("--scale")) -
        Math.min(w / 1280, h / 768)) < .001, [width, height]);
      const {gap, scale, hit} = await page.evaluate(() => {
        const root = card.shadowRoot;
        const tile = root.querySelector(".tile");
        const strip = root.querySelector(".strip");
        const doors = [...strip.querySelectorAll("button")].find((button) => button.querySelector("span")?.textContent === "Doors");
        const box = doors.getBoundingClientRect();
        return {
          gap:tile.getBoundingClientRect().top - strip.getBoundingClientRect().bottom,
          scale:Number(card._stage.style.getPropertyValue("--scale")),
          hit:root.elementFromPoint(box.left + box.width / 2, box.bottom - 2)?.closest("button") === doors,
        };
      });
      assert.ok(gap >= 6 * scale, `top tile clearance at ${width}×${height}: ${gap}px`);
      assert.equal(hit, true, "Doors stays clickable at the bottom of its button");
    }
    await page.evaluate(() => card.removeAttribute("panel"));
    await page.setViewportSize({width:1280, height:768});

    // Keep unverified tests visibly separate while retaining the original score.
    await page.evaluate(() => {
      const hass = card._hass, id = "sensor.aisent_mind", mind = hass.states[id];
      card.hass = {...hass, states:{...hass.states, [id]:{...mind,
        attributes:{...mind.attributes, self_test:{right:1, total:3, unverified:1, failed:1}}}}};
    });
    await page.waitForFunction(() => card.shadowRoot.querySelector(".vit")?.textContent.includes("1 not verified"));
    // the side panels carry the house at a glance
    assert.deepEqual(await root(".rail h2 .ttl").allTextContents(),
      ["Perimeter","Attention","Now Playing","Situation","Lights","Core Vitals","Voice Nodes"]);
    // and show all of it without scrolling; Situation leaves the doors to Perimeter
    assert.deepEqual(await page.evaluate(() => [...card.shadowRoot.querySelectorAll(".rail .pane")]
      .filter((pane) => pane.clientHeight && pane.scrollHeight > pane.clientHeight + 3).map((pane) => pane.dataset.pane)), []);
    assert.doesNotMatch(await root("[data-rail=situation]").textContent(), /Security/);
    // House health problems carry what was measured, not always a sentence: each still says what's wrong
    const health = await page.evaluate(() => card._hass.states["sensor.aisent_health"]);
    const said = async (...issues) => {
      await page.evaluate((issues) => {
        const id = "sensor.aisent_health", hass = card._hass;
        card.hass = {...hass, states:{...hass.states, [id]:{...hass.states[id], attributes:{...hass.states[id].attributes, issues}}}};
      }, issues);
      await page.waitForFunction((name) => card.shadowRoot.querySelector("[data-rail=attention]").textContent.includes(name), issues[0].title || issues[0].name);
      return root("[data-rail=attention]").textContent();
    };
    const since = new Date(Date.now() - 3 * 864e5).toISOString();
    assert.match(await said({kind:"battery", name:"Loft sensor", level:7, entity_id:"sensor.loft"}, {kind:"offline", name:"Shed plug", since, device_id:"d"}),
      /Loft sensor7%.*Shed plugOFFLINE · \w/);
    assert.match(await said({kind:"battery", name:"Remote", level:null, entity_id:"binary_sensor.remote"}, {kind:"stuck", name:"Landing", since}), /RemoteLOW.*LandingNOTHING SINCE \w/);
    assert.match(await said({kind:"wiring", name:"light.old", gone:true}, {kind:"speaker", name:"Kitchen", since}), /light\.oldNO LONGER EXISTS.*Couldn't speak on Kitchen/);
    assert.match(await said({kind:"ai", name:"The AI", title:"AI isn't answering"}, {kind:"limit", name:"AI calls", level:150}), /The AI isn't answeringPLAIN WORDS.*used up/);
    assert.match(await said({kind:"wear", name:"Boiler sensor dropping", text:"Boiler sensor keeps dropping out"}), /keeps dropping out/);
    assert.match(await said({kind:"something new", name:"A later kind"}), /A later kind/);
    assert.doesNotMatch(await said({kind:"battery", name:"Loft sensor", level:7}, {kind:"offline", name:"Shed plug"}), /object Object|undefined|Invalid/);
    // a battery House health lists isn't listed again below it
    const battery = await page.evaluate(() => card._profile.batteries.find((id) => parseFloat(card._hass.states[id].state) < 15));
    assert.ok(battery);
    await said({kind:"battery", name:"Listed once", level:9, entity_id:battery});
    assert.equal(await root("[data-rail=attention] .att").filter({hasText:"9%"}).count(), 1);
    await page.evaluate((health) => { card.hass = {...card._hass, states:{...card._hass.states, "sensor.aisent_health":health}}; }, health);
    const left = await root(".rail").nth(0).textContent(), right = await root(".rail").nth(1).textContent();
    assert.match(left, /Everything In Its Right Place/);
    assert.match(left, /Radiohead/);
    assert.match(right, /CPU23%Mem61%Temp52°/);  // system_monitor
    assert.match(right, /Kitchen/);
    assert.match(right, /1\/3Self-test1 not verified/);

    // the music buttons call one media_player service each, on the player that is playing
    await tap('[data-call="media_player.media_play_pause"]');
    await tap('[data-call="media_player.media_next_track"]');
    await tap('[data-call="media_player.volume_up"]');
    assert.deepEqual(await page.evaluate(() => calls.map(([d, s, x]) => [d, s, x.entity_id])), [
      ["media_player","media_play_pause",["media_player.kitchen_echo"]],
      ["media_player","media_next_track",["media_player.kitchen_echo"]],
      ["media_player","volume_up",["media_player.kitchen_echo"]],
    ]);
    // a button cannot be turned into another service or onto another kind of entity
    await page.evaluate(() => {
      const b = card.shadowRoot.querySelector('[data-call="media_player.volume_up"]');
      b.dataset.call = "media_player.turn_off"; b.click();
      b.dataset.call = "media_player.volume_up"; b.dataset.target = "light.a"; b.click();
    });
    assert.equal(await page.evaluate(() => calls.length), 3);
    // stopped music hands the panel back
    await page.evaluate(() => {
      for (const id of ["media_player.kitchen_echo","media_player.living_echo"]) {
        card.hass = {...card._hass, states:{...card._hass.states, [id]:{...card._hass.states[id], state:"idle"}}};
      }
    });
    await page.waitForFunction(() => /Sentient Stream/.test(card.shadowRoot.textContent));

    // tap-to-talk: the house's own script, button, automation or scene; Assist only when none is chosen
    const talk = async (target) => {
      await page.evaluate((id) => {
        calls.length = 0; card._config = {...card._config, talk_script:id};
        card.hass = {...card._hass, states:{...card._hass.states, [id]:{entity_id:id, state:"on", attributes:{}}}};
      }, target);
      await tap(".core[data-talk]");
      return page.evaluate(() => calls.at(-1));
    };
    assert.deepEqual(await talk("script.wake_kitchen"), ["script","turn_on",{entity_id:"script.wake_kitchen"}]);
    assert.deepEqual(await talk("button.wake"), ["button","press",{entity_id:"button.wake"}]);
    assert.deepEqual(await talk("automation.wake"), ["automation","trigger",{entity_id:"automation.wake", skip_condition:true}]);
    assert.deepEqual(await talk("scene.wake"), ["scene","turn_on",{entity_id:"scene.wake"}]);

    // Climate: dial, set-point and mode buttons that only call the services they are drawn for
    await tap('.navs [data-page="climate"]');
    await page.waitForFunction(() => card._page === "climate" && card.shadowRoot.querySelector(".dial"));
    assert.match(await root(".deep-page").textContent(), /Thermal Core/);
    await page.evaluate(() => { calls.length = 0; });
    await tap('[data-call="climate.set_temperature"]', -1);
    await tap('[data-call="climate.set_hvac_mode"][data-mode="heat"]');
    const climate = await page.evaluate(() => calls.map(([d, s, x]) => [d, s, x]));
    assert.equal(climate[0][1], "set_temperature");
    assert.deepEqual(climate[0][2].entity_id, ["climate.living","climate.bed"]);
    assert.equal(climate[0][2].temperature, 20.5);
    assert.deepEqual(climate[1], ["climate","set_hvac_mode",{entity_id:["climate.living","climate.bed"], hvac_mode:"heat"}]);
    // an out-of-range set-point is clamped, and a mode the thermostat lacks is not sent
    await page.evaluate(() => {
      calls.length = 0;
      const b = card.shadowRoot.querySelector('[data-call="climate.set_temperature"]');
      b.dataset.value = "99"; b.click();
      const m = card.shadowRoot.querySelector('[data-call="climate.set_hvac_mode"]');
      m.dataset.mode = "cool"; m.click();
    });
    assert.deepEqual(await page.evaluate(() => calls), [["climate","set_temperature",{entity_id:["climate.living","climate.bed"], temperature:35}]]);

    // Weather: the hourly and daily forecasts, and a rain radar that stays unloaded until it is asked for
    await tap('.navs [data-page="weather"]');
    await page.waitForFunction(() => card._page === "weather" && card.shadowRoot.querySelector(".deep-page svg"));
    const weather = await root(".deep-page").textContent();
    for (const word of ["Wind","Humidity","Pressure","Sunrise","Sunset","7-day Outlook","Collections","Show rain radar"]) assert.match(weather, new RegExp(word));
    assert.equal(await root(".deep-page iframe").count(), 0);
    await tap('[data-radar="on"]');
    const radar = root(".deep-page iframe");
    await radar.waitFor();
    assert.match(await radar.getAttribute("src"), /^https:\/\/embed\.windy\.com\//);
    assert.equal(await radar.getAttribute("referrerpolicy"), "no-referrer");
    assert.match(await radar.getAttribute("sandbox"), /allow-scripts/);
    assert.doesNotMatch(await radar.getAttribute("sandbox"), /allow-top-navigation|allow-popups/);
    await tap('[data-radar="off"]');
    assert.equal(await root(".deep-page iframe").count(), 0);
    await tap('[data-radar="on"]');
    await tap('.navs [data-page="mind"]');
    await tap('.navs [data-page="weather"]');
    await page.waitForFunction(() => card._page === "weather");
    assert.equal(await root(".deep-page iframe").count(), 0);  // leaving the page closes the radar

    // Mind and Cameras pages
    await tap('.navs [data-page="mind"]');
    await page.waitForFunction(() => card._page === "mind" && card.shadowRoot.querySelector(".graph"));
    const mind = await root(".deep-page").textContent();
    for (const word of ["Self-awareness","Reasoning quality","Autonomy earned","Learned overnight","Curious about","Rain is likely after 4pm"]) assert.match(mind, new RegExp(word));
    assert.match(mind, /1\/3Self-test1 not verified/);
    await tap('.navs [data-page="cameras"]');
    await page.waitForFunction(() => card._page === "cameras");
    assert.match(await root(".deep-page").textContent(), /Incident Review/);
    // #322: render the reported Italian labels, including SVG text and both Mind states.
    await page.evaluate(() => {
      const hass = card._hass, id = "sensor.aisent_mind", mind = hass.states[id];
      card.hass = {...hass, language:"it", locale:{language:"it"},
        formatEntityState:(state) => state.entity_id === "alarm_control_panel.home" ? "Disattivo" : undefined,
        states:{...hass.states, [id]:{...mind, attributes:{...mind.attributes, thoughts:["Controllare le luci."], recent_conversations:[{}]}}}};
    });
    const checkLabels = async (view, labels) => {
      await tap(`.navs [data-page="${view}"]`);
      for (const text of labels) {
        await root(".deep-page").getByText(text, {exact:true}).waitFor({state:"attached", timeout:5000});
      }
    };
    await checkLabels("climate", ["Media della casa", "Variazione", "Profilo"]);
    await checkLabels("weather", ["Note sulle previsioni", "Note di Sentient", "Nulla di rilevante nelle previsioni."]);
    await checkLabels("cameras", ["Revisione degli incidenti"]);
    await checkLabels("mind", ["Senza errori", "Compreso", "Normale", "Pensieri e lezioni", "LIMITATO"]);
    const graph = await root(".deep-page svg.graph text:not(.cnt)").allTextContents();
    for (const label of ["Lezioni", "Conversazioni", "Incidenti", "Visite", "Domande", "Elettrodomestici", "Pensieri"]) {
      assert.ok(graph.includes(label), `missing Italian graph label: ${label}`);
    }
    await page.evaluate(() => {
      const hass = card._hass, id = "sensor.aisent_mind", mind = hass.states[id];
      card.hass = {...hass, states:{...hass.states, [id]:{...mind,
        attributes:{...mind.attributes, ai:{...mind.attributes.ai, failing:true}}}}};
    });
    await root(".deep-page").getByText("Degradato", {exact:true}).waitFor({state:"attached"});
    await tap('.navs [data-page="home"]');
    await root('.tile[data-group="security"]').getByText("Disattivo", {exact:true}).waitFor({state:"attached"});
    await root(".chips").getByText("SVEGLIA", {exact:true}).waitFor({state:"attached"});
    // #413: AI failure takes priority over the issue count; both and the normal state translate.
    await root(".chips").getByText("IA in errore", {exact:true}).waitFor({state:"attached"});
    const setAIChip = (failing, count) => page.evaluate(([failing, count]) => {
      const hass = card._hass, mindId = "sensor.aisent_mind", healthId = "sensor.aisent_health";
      const mind = hass.states[mindId], health = hass.states[healthId];
      card.hass = {...hass, states:{...hass.states,
        [mindId]:{...mind, attributes:{...mind.attributes, ai:{...mind.attributes.ai, failing}}},
        [healthId]:{...health, attributes:{...health.attributes, issues:Array(count).fill({})}},
      }};
    }, [failing, count]);
    await setAIChip(false, 12);
    await root(".chips").getByText("12 da controllare", {exact:true}).waitFor({state:"attached"});
    await setAIChip(false, 0);
    await root(".chips").getByText("IA operativa", {exact:true}).waitFor({state:"attached"});
    await root(".vit").getByText("Affidabile", {exact:true}).waitFor({state:"attached"});
    await page.evaluate(() => {
      const hass = card._hass, id = "sensor.aisent_house";
      card.hass = {...hass, states:{...hass.states, [id]:{...hass.states[id], state:"asleep"}}};
    });
    await root(".chips").getByText("ADDORMENTATA", {exact:true}).waitFor({state:"attached"});
    await page.setViewportSize({width:3840, height:2090});
    const sizing = () => page.evaluate(() => {
      const stage = card._stage;
      const label = stage.querySelector(".tile output");
      return {
        zoom:Number(stage.style.getPropertyValue("--scale")),
        compensation:stage.style.getPropertyValue("--sentient-dash-text-scale"),
        font:parseFloat(getComputedStyle(label).fontSize),
        probeLeft:!!card.shadowRoot.querySelector(".sentient-text-zoom-probe, .sentient-text-zoom-reference"),
        tracking:Object.fromEntries([".navs button", ".dock button", ".strip .si b", ".strip .si span",
          ".pc b", ".status b", ".status small"].map(selector =>
          [selector, parseFloat(getComputedStyle(stage.querySelector(selector)).letterSpacing)])),
        perimeterWrap:getComputedStyle(stage.querySelector(".pc b")).whiteSpace,
        stripOverflow:getComputedStyle(stage.querySelector(".strip .si b")).textOverflow,
      };
    });
    await page.waitForFunction(() => Number(card._stage.style.getPropertyValue("--scale")) > 2.5);
    const regular = await sizing();
    assert.equal(regular.compensation, "");
    assert.equal(regular.font, 17);
    const spacing = async () => {
      const streamAndAttention = await page.evaluate(() => {
        const stage = card._stage;
        const label = stage.querySelector('.ev .x:has([aria-hidden="true"]) .k');
        const item = stage.querySelector(".att");
        return {
          activityLabel:label.offsetHeight,
          activityLine:parseFloat(getComputedStyle(label.parentElement).lineHeight),
          attentionBox:item.offsetHeight,
        };
      });
      await tap('.navs [data-page="mind"]');
      await page.waitForFunction(() => card._stage.querySelector(".self .li"));
      const selfCheckRow = await page.evaluate(() => card._stage.querySelector(".self .li").offsetHeight);
      await tap('.navs [data-page="home"]');
      return {...streamAndAttention, selfCheckRow};
    };
    const regularSpacing = await spacing();
    const checkSpacing = (actual) => {
      for (const [name, expected] of Object.entries(regularSpacing)) {
        // Native "normal" line metrics vary by the available fallback font.
        const tolerance = name.startsWith("activity") ? 2 : 4;
        assert.ok(expected > 0 && Math.abs(actual[name] - expected) <= tolerance,
          `${name} is ${actual[name]} design px; normal layout is ${expected}`);
      }
    };
    // #340: every page's text, not just Nucleo's, must keep its tracking when
    // the text fix is on, and SVG text (the thermal dial, charts, graph) must not be enlarged.
    const pageViews = ["home", "climate", "weather", "mind", "cameras"];
    const typography = async () => {
      const result = {};
      for (const view of pageViews) {
        await tap(`.navs [data-page="${view}"]`);
        await page.waitForFunction(v => card._page === v && (v === "home" || card.shadowRoot.querySelector(".deep-page .pane")), view);
        result[view] = await page.evaluate(() => [...card._stage.querySelectorAll("*")]
          .filter(el => el.getClientRects().length && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()))
          .map(el => {
            const style = getComputedStyle(el);
            return {name:`${el.tagName.toLowerCase()}.${el.getAttribute("class") || ""}`, svg:el instanceof SVGElement,
              tracking:parseFloat(style.letterSpacing) || 0, font:parseFloat(style.fontSize)};
          }));
      }
      await tap('.navs [data-page="home"]');
      return result;
    };
    const regularType = await typography();
    // Model the embedded WebKit report: its computed font is divided by the
    // ancestor's zoom. Test both detection and the CSS declarations it drives.
    await page.evaluate(() => {
      window.nativeDashboardStyle = window.getComputedStyle;
      window.getComputedStyle = (el, pseudo) => el.classList.contains("sentient-text-zoom-probe")
        ? {fontSize:16 / Number(card._stage.style.getPropertyValue("--scale")) + "px"}
        : window.nativeDashboardStyle.call(window, el, pseudo);
      card._textFitScale = undefined;
      card._fit();
    });
    const embedded = await sizing();
    checkSpacing(await spacing());
    const embeddedType = await typography();
    for (const view of pageViews) {
      const before = regularType[view], after = embeddedType[view];
      assert.ok(before.length > 5, `${view}: too little text measured`);
      assert.deepEqual(after.map(x => x.name), before.map(x => x.name), `${view}: page changed while measuring`);
      before.forEach((was, i) => {
        const now = after[i];
        assert.ok(Math.abs(now.tracking - was.tracking) < .01, `${view} ${was.name}: tracking ${was.tracking} became ${now.tracking}`);
        const expected = was.svg ? was.font : was.font * embedded.zoom;
        assert.ok(Math.abs(now.font - expected) < .05, `${view} ${was.name}: font ${now.font}, expected ${expected}`);
      });
      if (view === "climate") assert.ok(before.some(x => x.svg && x.name === "text.big"), "thermal dial number not measured");
    }
    assert.equal(embedded.zoom, regular.zoom);
    assert.equal(Number(embedded.compensation), embedded.zoom);
    assert.ok(Math.abs(embedded.font / embedded.zoom - 17) < .05);
    assert.equal(embedded.probeLeft, false);
    // A high zoom magnifies font-relative spacing a second time in the
    // affected path. Restored glyph height must not expand the tracking.
    assert.deepEqual(embedded.tracking, regular.tracking);
    assert.equal(embedded.tracking[".status b"], 5.76);
    assert.equal(regular.perimeterWrap, "nowrap");
    assert.equal(embedded.perimeterWrap, "normal");
    assert.equal(regular.stripOverflow, "clip");
    assert.equal(embedded.stripOverflow, "ellipsis");
    await page.setViewportSize({width:1000, height:625});
    await page.waitForFunction(() => Number(card._stage.style.getPropertyValue("--scale")) < .95);
    const compact = await sizing();
    assert.equal(Number(compact.compensation), compact.zoom);
    assert.ok(Math.abs(compact.font / compact.zoom - 17) < .05);
    assert.deepEqual(compact.tracking, regular.tracking);
    checkSpacing(await spacing());
    // #411: computed CSS is unchanged; only text geometry stops scaling at
    // fullscreen. Exercise a working small window, fullscreen, and both again.
    await page.evaluate(() => {
      window.getComputedStyle = window.nativeDashboardStyle;
      const nativeRect = Range.prototype.getBoundingClientRect;
      Range.prototype.getBoundingClientRect = function () {
        const span = this.startContainer;
        const scale = Number(card._stage.style.getPropertyValue("--scale"));
        if (span.classList?.contains("sentient-text-zoom-probe") && scale > 2) {
          const control = document.createRange();
          control.selectNodeContents(card.shadowRoot.querySelector(".sentient-text-zoom-reference"));
          return nativeRect.call(control);
        }
        return nativeRect.call(this);
      };
      // Start from the normal behaviour at this size, before the fullscreen resize.
      card._textFitScale = undefined;
      card._fit();
    });
    assert.equal((await sizing()).compensation, "");
    for (let pass = 0; pass < 2; pass++) {
      await page.setViewportSize({width:3840, height:2090});
      await page.waitForFunction(() => Number(card._stage.style.getPropertyValue("--scale")) > 2.5);
      const fullscreen = await sizing();
      assert.equal(Number(fullscreen.compensation), fullscreen.zoom);
      assert.ok(Math.abs(fullscreen.font / fullscreen.zoom - 17) < .05);
      assert.equal(fullscreen.probeLeft, false);
      await page.setViewportSize({width:1000, height:625});
      await page.waitForFunction(() => Number(card._stage.style.getPropertyValue("--scale")) < .95);
      const resized = await sizing();
      assert.equal(resized.compensation, "");
      assert.equal(resized.font, 17);
      assert.equal(resized.probeLeft, false);
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    server.close();
  }
});
// #340: the embedded WebKit text fix enlarges declared font sizes, and font-relative letter spacing would be enlarged
// with them. Keep dashboard tracking in design pixels so it scales only with the stage.
test("dashboard letter spacing stays in design pixels", async () => {
  const files = (await fs.readdir(root)).filter(name => /^sentient-dashboard-.*\.js$/.test(name));
  assert.ok(files.includes("sentient-dashboard-pages.js"));
  for (const name of files) {
    const source = await fs.readFile(join(root, name), "utf8");
    assert.doesNotMatch(source, /letter-spacing:\s*-?\d*\.?\d+em\b/, `${name} uses em letter spacing`);
  }
});
