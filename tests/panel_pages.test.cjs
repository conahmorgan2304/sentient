// Page checks: open every tab, every Settings page and the main editors of the sidebar page in a real browser,
// against what the real integration answered (recorded by tests/test_panel_fixture.py into build/panel/).
// Any uncaught error or unhandled promise rejection on the page fails the check — a page that won't open,
// like "Doorbell & AI looks" in 1.5.12, fails here instead of in someone's house.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.join(__dirname, "..");
const { openPage, settle, tap, act } = require("./panel_harness.cjs");
const FIXTURES = ["defaults", "all_on"].map((n) => path.join(ROOT, "build/panel", n + ".json"));

let chromium;
try { ({ chromium } = require("playwright")); } catch (_) { chromium = null; }

test("Voice Health retains the warning and displays recorded voice activity separately", { skip: !chromium && !process.env.CI }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const health = Object.values(fixture.states).find((state) => state.attributes?.issues);
  assert.ok(health, "house health fixture missing");
  health.attributes.issues = [{ kind: "voice", name: "Kitchen", entity_id: "assist_satellite.kitchen",
    text: "Kitchen heard no words in 3 of its last 4 runs: check its microphone, or the wake word may be going off by itself",
    miss_evidence: { activity_reported: 1, no_event_recorded: 1, unknown: 1 } }];
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("overview", true));
    await settle(page);
    const healthCard = page.locator("#health");
    // The original warning remains; the activity detail is evidence, not a fault classification.
    await healthCard.getByText("Kitchen heard no words in 3 of its last 4 runs:", { exact: false }).waitFor();
    assert.equal(await healthCard.locator("[data-voice-miss-detail]").textContent(),
      "No-text runs: 1 with voice activity reported · 1 with no activity event recorded · 1 unknown");
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

for (const file of FIXTURES) {
  const name = path.basename(file, ".json");
  test(`every tab, Settings page and editor opens (${name})`, { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
    assert.ok(fs.existsSync(file), `${file} is missing: run pytest tests/test_panel_fixture.py first`);
    const fixture = JSON.parse(fs.readFileSync(file, "utf8"));
    const browser = await chromium.launch();
    try {
      for (const admin of [true, false]) {
        const { page, errors } = await openPage(browser, fixture, admin);
        // HA supplies ha-form on the live page. The harness can inspect the
        // schema the panel hands it without downloading the whole HA frontend.
        await page.evaluate(() => {
          if (!customElements.get("ha-form")) customElements.define("ha-form", class extends HTMLElement {});
        });
        const opened = [];
        for (const view of ["overview", "house", "mind", "security", "timeline", "settings"]) {
          await page.evaluate((v) => window.__panel._show(v, true), view);
          await settle(page);
          opened.push(view);
          if (view === "settings") {
            assert.equal(await page.evaluate(() => Boolean(window.__panel.shadowRoot.getElementById("shist"))), admin);
          }
          if (view === "mind" && name === "all_on") {
            await page.waitForFunction(() => window.__panel.shadowRoot.textContent.includes(
              "88% of the prompt opening matched on comparable turns (not a cache hit measure)"));
            await page.waitForFunction(() => window.__panel.shadowRoot.textContent.includes(
              "No-text runs: 1 with voice activity reported · 1 with no activity event recorded · 1 unknown"));
            for (const id of ["mrel", "mquiz", "mknow", "mlearn"]) {
              await page.waitForFunction((key) => {
                const card = window.__panel.shadowRoot.getElementById(key);
                return card && !card.hidden && card.textContent.trim().length > 0;
              }, id, { timeout: 5000 });
            }
            await page.waitForFunction(() => {
              const card = window.__panel.shadowRoot.getElementById("mquiz");
              return card?.textContent.includes("1 not verified") && card.textContent.includes("1 of 3 right")
                && card.textContent.includes("Not verified") && card.textContent.includes("CHECK FAILED");
            }, {}, { timeout: 5000 });
            if (admin) {
              await page.waitForFunction(() => {
                const card = window.__panel.shadowRoot.getElementById("mdeliv");
                return card?.textContent.includes("Announcement room exclusions")
                  && card.textContent.includes("Kitchen window");
              }, {}, { timeout: 5000 });
              await page.waitForFunction(() => window.__panel.shadowRoot.querySelector('[data-act="routereview"][data-value="scan"]'));
              await act(page, "routereview", "", {value:"scan"});
              await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("minc").textContent.includes("Route sources or coverage are unavailable."));
            } else {
              assert.equal(await page.evaluate(() => Boolean(window.__panel.shadowRoot.querySelector('[data-act="routereview"]'))), false);
            }
          }
        }
        if (name === "all_on" && admin) {
          await page.evaluate(() => window.__panel._show("mind", true));
          await page.waitForFunction(() => window.__panel.shadowRoot.querySelectorAll("[data-rule-outcome]").length === 2);
          const rows = await page.evaluate(() => Array.from(window.__panel.shadowRoot.querySelectorAll("[data-rule-outcome]"), (row) => row.textContent));
          assert.ok(rows.some((row) => row.includes("Kitchen window light") && row.includes("1 linked to another action")));
          assert.ok(rows.some((row) => row.includes("Evening switch check") && row.includes("No rule outcome evidence yet.")));
        }
        if (admin) {
          const pages = await page.evaluate(() => Object.keys(window.__panel._pages()));
          assert.ok(pages.length > 30, `only ${pages.length} Settings pages found`);
          for (const id of pages) {
            await act(page, "goto", id);
            opened.push("settings:" + id);
          }
          await act(page, "goto", "screen");
          await page.waitForFunction(() => [...window.__panel.shadowRoot.querySelectorAll("ha-form")]
            .some((form) => form.schema?.some((field) => field.name === "tablet_popups")));
          const popupDuration = await page.evaluate(() => {
            const forms = [...window.__panel.shadowRoot.querySelectorAll("ha-form")];
            const field = forms.flatMap((form) => form.schema || []).find((entry) => entry.name === "tablet_popup_seconds");
            return field && { min: field.selector.number.min, max: field.selector.number.max, value: forms[0].data.tablet_popup_seconds };
          });
          assert.deepEqual(popupDuration, name === "all_on" ? {min:5, max:120, value:15} : undefined);
          await act(page, "goto", "voice");
          await page.waitForFunction(() => {
            const parts = [...window.__panel.shadowRoot.querySelectorAll("details.sec")];
            return parts.some((part) => part.querySelector("summary")?.textContent.includes("Advanced: diagnostics, checks & trials")
              && part.querySelector("ha-form")?.schema?.some((field) => field.name === "prompt_cache_order"));
          });
          // the editors and dialogs
          for (const kind of ["alarms", "schedules", "offers", "announce", "checks", "autooff", "rules", "rooms", "maintenance"]) {
            await act(page, "goto", kind);
            assert.ok(await tap(page, "itadd"), `no add button on ${kind}`);
            opened.push("editor:" + kind);
          }
          await act(page, "goto", "motion"); assert.ok(await tap(page, "mladd"), "no add button on motion lights"); opened.push("editor:motion");
          await act(page, "goto", "shortcuts"); assert.ok(await tap(page, "scadd"), "no add button on voice routines"); opened.push("editor:shortcuts");
          const wizard = fixture.answers.find((a) => a.request.type === "sentient/wizard");
          if (wizard && wizard.result) {
            await page.evaluate((w) => window.__panel._openWizard(w), wizard.result);
            await settle(page); opened.push("wizard");
          }
          await act(page, "layoutstart"); opened.push("layout editing");
          await page.evaluate(() => window.__panel._show("mind", true)); await settle(page);
          await act(page, "layouttoggle"); opened.push("layout done");
        }
        const missing = await page.evaluate(() => [...new Set(window.__unanswered)]);
        await page.close();
        assert.deepEqual(errors, [], `${name}, ${admin ? "admin" : "not admin"}: errors after opening ${opened.length} pages`);
        assert.deepEqual(missing, [], `${name}: the page asked for something the fixture doesn't record — add it to READS in tests/test_panel_fixture.py`);
      }
    } finally {
      await browser.close();
    }
  });
}

test("House health bell opens the device exclusion in Settings and allows undo", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[0], "utf8"));
  const health = Object.values(fixture.states).find((state) => state.entity_id.endsWith("_house_health"));
  health.attributes.issues = [{kind:"wear", name:"switch.plug dropping", device:"switch.plug",
    device_id:"test-device", text:"The plug keeps dropping offline"}];
  const settings = fixture.answers.find((row) => row.request.type === "sentient/settings").result;
  settings.data.health_ignore = [];
  fixture.answers.push({request:{type:"sentient/health/ignore", device_id:"test-device"},
    result:{ignored:["switch.plug"], health_ignore:["switch.plug"]}});
  fixture.answers.push({request:{type:"sentient/settings/save", group:"health"}, result:settings});
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      window.confirm = () => true;
      customElements.define("ha-form", class extends HTMLElement {});
      const hass = window.__hass;
      const call = hass.callWS.bind(hass);
      hass.callWS = (msg) => {
        if (msg.type === "sentient/settings/save") window.__healthSave = msg;
        if (msg.type === "sentient/health/ignore") window.__ignored = true;
        // the integration remembers the exclusion, so settings read again have it
        if (msg.type === "sentient/settings" && window.__ignored) {
          return call(msg).then((answer) => ({...answer, data: {...answer.data, health_ignore: ["switch.plug"]}}));
        }
        return call(msg);
      };
    });
    await page.evaluate(() => window.__panel._show("settings", true));
    await page.waitForFunction(() => window.__panel._settings);
    await page.evaluate(() => window.__panel._show("overview", true));
    const bell = page.getByRole("button", {name:"Stop flagging switch.plug"});
    await bell.click();
    await bell.waitFor({state:"detached"});
    await act(page, "goto", "health");
    const form = page.locator("ha-form").first();
    await form.waitFor({state:"attached"});
    assert.deepEqual(await form.evaluate((el) => el.data.health_ignore), ["switch.plug"]);
    await form.evaluate((el) => el.dispatchEvent(new CustomEvent("value-changed", {detail:{value:{health_ignore:[]}}})));
    await page.locator('[data-act="save"]').click();
    await page.waitForFunction(() => window.__healthSave);
    const submitted = await page.evaluate(() => window.__healthSave);
    assert.deepEqual(submitted.health_ignore_baseline, ["switch.plug"]);
    assert.deepEqual(submitted.data.health_ignore, []);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("Timeline shows driveway and speaker evidence without replacing the room", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[0], "utf8"));
  const result = fixture.answers.find((row) => row.request.type === "sentient/timeline" && row.request.hours === 72).result;
  const crop = "A fresh snapshot was checked inside the drawn outline.";
  const voice = "The speaker accepted the announcement. Playback wasn't verified.";
  result.items = [
    { time: new Date().toISOString(), kind: "drive_check", text: "Driveway check", evidence_detail: crop },
    { time: new Date().toISOString(), kind: "said", text: "Test announcement", detail: "Kitchen speaker", evidence_detail: voice },
  ];
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("timeline", true));
    const drive = page.locator(".tli.k-drive_check");
    const speech = page.locator(".tli.k-said");
    await drive.waitFor({ timeout: 5000 });
    assert.ok((await drive.innerText()).includes(crop));
    const line = await speech.innerText();
    assert.ok(line.includes("Kitchen speaker") && line.includes(voice));
    await page.locator('[data-act="tlkind"][data-id="drive_check"]').click();
    await settle(page);
    assert.equal(await speech.count(), 0);
    assert.equal(await drive.count(), 1);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("House task inbox starts, displays and dismisses a private heating comparison", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  Object.assign(fixture.answers.find((row) => row.request.type === "sentient/heating").result,
    { task_inbox: true, energy_comparison: true });
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass;
      const call = hass.callWS.bind(hass);
      window.__inboxOps = [];
      let active = null;
      hass.callWS = (msg) => {
        if (msg.type !== "sentient/tasks/inbox") return call(msg);
        window.__inboxOps.push(msg.operation);
        if (msg.operation === "start") active = { id: "job", status: "pending", requested_at: "2026-12-10T09:00:00Z" };
        if (msg.operation === "dismiss" && msg.receipt_id === "job") active = null;
        const receipts = active ? [{ ...active }] : [];
        if (active?.status === "pending") {
          active = { ...active, status: "finished", matched_days: 5, observed_change_kwh_per_day: -2 };
        }
        return Promise.resolve({ receipts });
      };
      window.__panel._show("house", true);
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("[data-act=taskstart]")?.disabled === false);
    assert.ok(await tap(page, "taskstart"));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#taskinbox").textContent.includes("Pending"));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#taskinbox").textContent.includes("-2 kWh/day change across 5 matched days."));
    assert.ok(await tap(page, "taskdismiss"));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#taskinbox").textContent.includes("No task receipts yet."));
    assert.deepEqual((await page.evaluate(() => window.__inboxOps)).filter((op) => op !== "list"), ["start", "dismiss"]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("House inbox explains a too-short Recorder window before starting a comparison", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  Object.assign(fixture.answers.find((row) => row.request.type === "sentient/heating").result,
    { task_inbox: true, energy_comparison: true });
  fixture.answers.find((row) => row.request.type === "sentient/tasks/inbox").result = { receipts: [], prerequisite: "short_retention" };
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("house", true));
    await page.waitForFunction(() => {
      const inbox = window.__panel.shadowRoot.querySelector("#taskinbox");
      return inbox?.textContent.includes("Recorder keeps too few raw-history days for this comparison.")
        && inbox.querySelector("[data-act=taskstart]").disabled;
    });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});


test("grouped noticing shows the selected subject, not the whole candidate batch", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[0], "utf8"));
  const spoken = fixture.states["sensor.nova_last_spoken"].attributes;
  spoken.noticed = [
    {time: new Date().toISOString(), changes: ["12:00 Washer finished", "12:00 Washer cycle complete", "12:00 Back door open"],
      entities: ["sensor.washer", "sensor.washer_cycle", "binary_sensor.back_door"], selected_change_indices: [0, 1],
      selected_entities: ["sensor.washer", "sensor.washer_cycle"], attributed_entities: ["sensor.washer", "sensor.washer_cycle"], result: "spoken"},
    {time: new Date().toISOString(), changes: ["12:01 Legacy notice"], result: "stayed quiet"},
  ];
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    const card = page.locator("sentient-panel").locator("#said");
    await card.getByText("12:00 Washer finished; 12:00 Washer cycle complete", {exact: true}).waitFor();
    assert.equal(await card.getByText(/Back door open/).count(), 0);
    assert.equal(await card.getByText("12:01 Legacy notice", {exact: true}).count(), 1);
    assert.deepEqual(errors, []);
    await page.close();
  } finally {
    await browser.close();
  }
});

test("House inbox starts a private morning-heating investigation for a named room", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  Object.assign(fixture.answers.find((row) => row.request.type === "sentient/heating").result,
    { task_inbox: true, energy_comparison: true });
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass;
      const call = hass.callWS.bind(hass);
      window.__morningRequests = [];
      hass.callWS = (msg) => {
        if (msg.type !== "sentient/tasks/inbox") return call(msg);
        if (msg.operation === "investigate") window.__morningRequests.push(msg);
        return Promise.resolve({ morning_investigation: true, receipts: window.__morningRequests.length
          ? [{ id: "morning", kind: "morning", status: "pending", due: "2026-12-17T12:00:00Z" }] : [] });
      };
      window.__panel._show("house", true);
    });
    await page.locator("#taskroom").fill("Living room");
    assert.ok(await tap(page, "taskinvestigate"));
    await page.locator('[data-act="taskcancel"][data-id="morning"]').waitFor();
    assert.deepEqual(await page.evaluate(() => window.__morningRequests),
      [{ type: "sentient/tasks/inbox", operation: "investigate", room: "Living room" }]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("Settings history reports a failed load instead of an empty history", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[0], "utf8"));
  const history = fixture.answers.find((answer) => answer.request.type === "sentient/settings/history");
  history.error = { message: "Temporary connection failure" };
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("settings", true));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#shist [role=status]")?.textContent.includes("This page could not load."));
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

const people = async (admin, fn) => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const answer = fixture.answers.find((row) => row.request.type === "sentient/people").result;
  if (!admin) { answer.people = answer.people.filter((p) => p.name === "Alex").map((p) => ({ ...p, mine: true })); answer.admin = false; }
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, admin);
    await page.evaluate((result) => {
      const hass = window.__hass, call = hass.callWS.bind(hass);
      window.__sent = [];
      window.confirm = () => true;
      hass.callWS = (msg) => {
        if (!msg.type.startsWith("sentient/people/")) return call(msg);
        window.__sent.push(msg);
        if (window.__refuse) return Promise.reject(new Error(window.__refuse));
        return Promise.resolve({ ...result, ...(msg.type.endsWith("/delete") ? { failed: ["photos"] } : { saved: result.people[0].id }) });
      };
      window.__panel._show("mind", true);
    }, answer);
    await page.locator('#mmg [data-act="tabpage"][data-id="people"]').click();
    await fn(page, answer, () => page.evaluate(() => window.__sent));
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
};

test("People page: whose memory it is and how private, editing and deleting", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, () =>
  people(true, async (page, answer, sent) => {
    const sheet = page.locator("#sheetb"), alex = answer.people.find((p) => p.name === "Alex");
    await sheet.getByText("Alex's car is the blue one").waitFor();
    await sheet.locator('[data-act="pmgive"][data-to]').first().click();
    assert.equal((await sent())[0].to, alex.id);
    // somebody's own page: a private note is counted for an administrator, never shown, and can't be picked for them
    await sheet.locator(`[data-act="popen"][data-id="${alex.id}"]`).click();
    const row = sheet.locator(".pmem", { hasText: "Alex is learning the piano" });
    await row.waitFor();
    assert.ok((await sheet.innerText()).includes("Private notes only they can read"));
    assert.ok(!(await sheet.innerText()).includes("notebook"));
    assert.deepEqual(await row.locator('[data-pmem="level"] option').evaluateAll((o) => o.map((x) => x.value)), ["everyday", "personal"]);
    await row.locator('[data-pmem="level"]').selectOption("everyday");
    await row.locator('[data-pmem="move"]').selectOption("");
    await row.locator('button[data-act="pmedit"]').click();
    await sheet.locator('form[data-form="pmem"] input').fill("Alex plays the piano");
    await sheet.locator('form[data-form="pmem"] [type="submit"]').click();
    await page.waitForFunction(() => window.__sent.length === 4);
    assert.deepEqual((await sent()).slice(1).map(({ action, level, to, text }) => [action, level, to, text]),
      [["level", "everyday", undefined, undefined], ["move", undefined, null, undefined], ["edit", undefined, undefined, "Alex plays the piano"]]);
    await sheet.locator('[data-act="pdelete"]').click();
    await sheet.getByText("Their face photos couldn't be deleted. Delete them in Frigate.").waitFor();
    assert.equal((await sent()).at(-1).person_id, alex.id);
  }));

test("People page: adding somebody needs their agreement and keeps what was typed when refused", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, () =>
  people(true, async (page, _answer, sent) => {
    const sheet = page.locator("#sheetb"), form = sheet.locator('form[data-form="person"]');
    await sheet.locator('[data-act="pedit"]').click();
    await page.evaluate(() => { window.__refuse = "Confirm that this person is here and agrees"; });
    await form.locator('[name="name"]').fill("Sam");
    await form.locator('[type="submit"]').click();
    await sheet.locator('[role="alert"]').waitFor();
    assert.equal(await form.locator('[name="name"]').inputValue(), "Sam");
    // a child's form has no voice or face to link
    await form.locator('[name="kind"]').selectOption("child");
    assert.equal(await form.locator('[name="voice_id"]').isVisible(), false);
    await form.locator('[name="kind"]').selectOption("adult");
    assert.equal(await form.locator('[name="voice_id"]').isVisible(), true);
    await page.evaluate(() => { window.__refuse = null; });
    await form.locator('[name="agreed"]').check();
    await form.locator('[type="submit"]').click();
    await form.waitFor({ state: "detached" });
    const [first, second] = await sent();
    assert.deepEqual([first.agreed, second.agreed, second.person.name, second.person.kind], [false, true, "Sam", "adult"]);
  }));

test("People page: without administrator rights it's only your own, and private is yours to choose", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, () =>
  people(false, async (page) => {
    const sheet = page.locator("#sheetb"), row = sheet.locator(".pmem", { hasText: "Alex is learning the piano" });
    await row.waitFor();
    assert.deepEqual(await row.locator('[data-pmem="level"] option').evaluateAll((o) => o.map((x) => x.value)), ["everyday", "personal", "private"]);
    for (const hidden of ["pdelete", "pedit", "pback"]) assert.equal(await sheet.locator(`[data-act="${hidden}"]`).count(), 0);
    assert.equal(await sheet.locator('[data-pmem="move"]').count(), 0);
    assert.equal(await page.locator("#mmg .mgrow").count(), 1);
  }));

test("Visual evidence playback asks for the exact event and waits for playback", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const cameras = fixture.answers.find((row) => row.request.type === "sentient/cameras").result;
  const camera = cameras.cameras[0]?.entity_id || "camera.sample";
  if (!cameras.cameras.length) cameras.cameras.push({ entity_id: camera, name: "Sample camera", state: "idle" });
  cameras.visual_search = [{ id: camera, name: "Sample camera", scenes: ["driveway"] }];
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    // Use a same-origin relative clip path as Home Assistant does. about:blank
    // rejects relative media URLs before a playback can be attempted.
    await page.route("http://sentient.test/api/frigate/**", (route) => route.fulfill({ status: 200, body: "" }));
    await page.evaluate(() => {
      const base = document.createElement("base");
      base.href = "http://sentient.test/";
      document.head.append(base);
      const hass = window.__hass;
      const call = hass.callWS.bind(hass);
      window.__visualRequests = [];
      hass.callWS = (msg) => {
        if (msg.type !== "sentient/visual_evidence/search") return call(msg);
        window.__visualRequests.push(msg);
        if (msg.confirmed) return Promise.resolve(window.__visualProofExpired
          ? {error: "Search again to verify the recording.", search_again: true}
          : { status: "accepted", path: "/api/frigate/notifications/event-one/clip.mp4" });
        return Promise.resolve({ semantic_search: "available", coverage: "Retained metadata", events: [
          { event: "event-one", at: "2026-12-18T13:20:00Z", label: "package", evidence: "frigate_search_metadata", clip_reported: true, proof: "opaque-search-proof" },
          { event: "unbound-result", at: "2026-12-18T13:21:00Z", label: "package", evidence: "frigate_search_metadata", clip_reported: true },
        ] });
      };
      window.__panel._show("security", true);
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("[data-act=visualsearch]"));
    await page.locator("#visualsearchscene").selectOption("driveway");
    assert.ok(await tap(page, "visualsearch"));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("[data-act=visualplay]"));
    assert.equal(await page.evaluate(() => window.__panel.shadowRoot.querySelectorAll("[data-act=visualplay]").length), 1);
    assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("camc").textContent.includes("opaque-search-proof")), false);
    assert.ok(await tap(page, "visualplay"));
    assert.equal(await page.evaluate(() => window.__visualRequests.length), 1);
    await page.evaluate(() => { window.confirm = () => true; });
    assert.ok(await tap(page, "visualplay"));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#visualplaystatus")?.textContent === "Playback request accepted");
    const confirmed = await page.evaluate(() => window.__visualRequests[1]);
    assert.equal(confirmed.event, "event-one");
    assert.equal(confirmed.scene, "driveway");
    assert.equal(confirmed.observed_at, "2026-12-18T13:20:00Z");
    assert.equal(confirmed.proof, "opaque-search-proof");
    assert.equal(confirmed.confirmed, true);
    await page.evaluate(() => window.__panel.shadowRoot.querySelector("#visualclip").dispatchEvent(new Event("playing")));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector("#visualplaystatus")?.textContent === "Playback started");
    await page.evaluate(() => { window.__visualProofExpired = true; window.__panel._clearVisualPlayback(); });
    assert.ok(await tap(page, "visualplay"));
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("camc").textContent.includes("Search again to verify the recording."));
    assert.equal(await page.evaluate(() => window.__visualRequests.length), 3);
    assert.equal(await page.evaluate(() => Boolean(window.__panel.shadowRoot.querySelector("[data-act=visualplay]"))), false);
    assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("visualsearchscene").value), "driveway");
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("Timeline review opens retained context, returns to normal list and hides controls from non-admins", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const browser = await chromium.launch();
  try {
    for (const admin of [true, false]) {
      const { page, errors } = await openPage(browser, fixture, admin);
      await page.evaluate(() => window.__panel._show("timeline", true));
      await settle(page);
      if (admin) {
        await page.waitForFunction(() => window.__panel.shadowRoot.querySelector('[data-act="tlcontext"]'));
        // Record the selected anchor and give the page a deterministic replay response.
        await page.evaluate(() => {
          const hass = window.__hass;
          const original = hass.callWS.bind(hass);
          window.__replayListReads = 0;
          hass.callWS = msg => {
            if (msg.type === "sentient/timeline") window.__replayListReads++;
            if (msg.type !== "sentient/timeline/context") return original(msg);
            window.__contextRequest = msg;
            return Promise.resolve({from: msg.item_time, to: msg.item_time,
              anchor_start: msg.item_time, anchor_end: msg.item_time, evidence:[],
              items:[{time:msg.item_time, kind:"noticed", text:"Retained nearby record"},
                {time:msg.item_time, kind:"noticed", text:"Selected record", anchor:true}], total:2});
          };
        });
        const selectedKey = await page.evaluate(() => window.__panel.shadowRoot.querySelector('[data-act="tlcontext"]').dataset.value);
        assert.equal(selectedKey.length, 64);
        const review = page.locator('#tllist [data-act="tlcontext"]').first();
        await review.focus();
        await page.keyboard.press("Enter");
        await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tlcontext").textContent.includes("Retained nearby record"));
        assert.equal(await page.evaluate(() => window.__contextRequest.type), "sentient/timeline/context");
        assert.equal(await page.evaluate(() => window.__contextRequest.item_key), selectedKey);
        assert.equal(await page.evaluate(() => window.__panel.shadowRoot.querySelector(".context-anchor[aria-current=true] b").textContent.includes("Selected record")), true);
        assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tllist").hidden), true);
        const back = page.locator('#tlcontext [data-act="tlcontextback"]');
        assert.equal(await back.evaluate(el => el.getRootNode().activeElement === el), true);
        await page.keyboard.press("Enter");
        assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tlcontext").hidden), true);
        assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tllist").hidden), false);
        assert.equal(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tlcontext").textContent), "");
        assert.equal(await review.evaluate(el => el.getRootNode().activeElement === el), true);
        assert.equal(await page.evaluate(() => window.__replayListReads), 0);
      } else {
        assert.equal(await page.evaluate(() => Boolean(window.__panel.shadowRoot.querySelector('[data-act="tlcontext"]'))), false);
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally { await browser.close(); }
});

test("House inbox queues historical availability with the selected exact device and duration", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  Object.assign(fixture.answers.find(row => row.request.type === "sentient/heating").result, {task_inbox:true});
  const browser = await chromium.launch();
  try {
    const {page, errors} = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass, original = hass.callWS.bind(hass);
      hass.callWS = msg => {
        if (msg.type !== "sentient/tasks/inbox") return original(msg);
        if (msg.operation === "background") window.__historyRequest = msg;
        return Promise.resolve({ receipts: [], background_investigations:true });
      };
      window.__panel._show("house", true);
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector('[data-id="availability_history"]'));
    await page.evaluate(() => {
      const root = window.__panel.shadowRoot;
      root.querySelector("#taskdevice").value = "Kitchen meter";
      root.querySelector("#taskhours").value = 3;
      root.querySelector('[data-act="taskbackground"][data-id="availability_history"]').click();
    });
    await page.waitForFunction(() => window.__historyRequest);
    assert.deepEqual(await page.evaluate(() => window.__historyRequest), {type:"sentient/tasks/inbox",
      operation:"background", question:"availability_history", hours:3, subject:"Kitchen meter"});
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});

test("House receipt opens exact retained timeline anchor and Back returns to House", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  Object.assign(fixture.answers.find(row => row.request.type === "sentient/heating").result, {task_inbox:true});
  const browser = await chromium.launch();
  try {
    const {page, errors} = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass, original = hass.callWS.bind(hass);
      const stamp = "2026-12-29T10:00:00Z";
      hass.callWS = msg => {
        if (msg.type === "sentient/tasks/inbox") return Promise.resolve({background_investigations:true, receipts:[
          {id:"owner-receipt",kind:"investigation",question:"availability_history",subject:"Meter",status:"finished",
           requested_at:stamp,summary:"One unconfirmed request",timeline_context_available:true},
          {id:"expired-anchor",kind:"investigation",question:"availability",subject:"Other meter",status:"finished",
           requested_at:stamp,summary:"Retained summary, evidence expired"},
        ]});
        if (msg.type === "sentient/timeline/context") {
          window.__receiptReplay = msg;
          return Promise.resolve({from:stamp,to:stamp,anchor_start:stamp,anchor_end:stamp,evidence:[],
            items:[{time:stamp,kind:"health",text:"Exact device request",anchor:true},
              {time:stamp,kind:"health",text:"Nearby unrelated request"}],total:2});
        }
        return original(msg);
      };
      window.__panel._show("house", true);
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector('[data-act="taskcontext"][data-id="owner-receipt"]'));
    assert.equal(await page.evaluate(() => window.__panel.shadowRoot.querySelectorAll('[data-act="taskcontext"]').length),1);
    assert.ok(await tap(page,"taskcontext"));
    await page.waitForFunction(() => window.__panel.shadowRoot.querySelector(".context-anchor")?.textContent.includes("Exact device request"));
    assert.deepEqual(await page.evaluate(()=>window.__receiptReplay),{type:"sentient/timeline/context",receipt_id:"owner-receipt"});
    assert.equal(await page.evaluate(()=>window.__panel.shadowRoot.querySelectorAll(".context-anchor").length),1);
    assert.ok(await tap(page,"tlcontextback"));
    assert.equal(await page.evaluate(()=>window.__panel._view),"house");
    assert.equal(await page.evaluate(()=>window.__panel.shadowRoot.getElementById("tlcontext").textContent),"");
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
});

test("Timeline refreshes corrected rows once per burst without losing filter, scroll or replay", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => {
      const hass = window.__hass, original = hass.callWS.bind(hass);
      const at = offset => new Date(Date.now() - offset).toISOString();
      window.__tlHandlers = {};
      window.__tlRequests = 0;
      window.__tlRows = [
        {kind:"visitor", time:at(500), text:"Someone at the door"},
        {kind:"held", time:at(86400000), last:at(1000), text:"Rain expected", detail:"held back: quiet hours", replay_key:"held-retry-key"},
        ...Array.from({length:40}, (_, i) => ({kind:"held", time:at(60000*(i+1)), text:"Other held record " + i})),
      ];
      hass.connection.subscribeEvents = (fn, name) => {
        window.__tlHandlers[name] = fn;
        return Promise.resolve(() => delete window.__tlHandlers[name]);
      };
      hass.callWS = msg => {
        if (msg.type === "sentient/timeline") {
          window.__tlRequests++;
          return Promise.resolve({items:JSON.parse(JSON.stringify(window.__tlRows))});
        }
        if (msg.type === "sentient/timeline/context") {
          window.__tlSelected = msg.item_time;
          window.__tlSelectedKey = msg.item_key;
          return Promise.resolve({from:msg.item_time, to:msg.item_time, anchor_start:msg.item_time,
            anchor_end:msg.item_time, evidence:[], items:[{time:msg.item_time, kind:"held", text:"Retained retry", occurrence:"last", anchor:true}], total:1});
        }
        return original(msg);
      };
      window.__panel._show("timeline", true);
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tllist").textContent.includes("Someone at the door"));
    await page.evaluate(() => {
      window.__tlRows[0] = {...window.__tlRows[0], kind:"noticed", text:"Household visit corrected"};
      for (let i=0;i<5;i++) window.__tlHandlers.sentient_timeline_changed({data:{}});
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tllist").textContent.includes("Household visit corrected"));
    assert.equal(await page.evaluate(() => window.__tlRequests), 2);
    assert.ok(!(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tllist").textContent.includes("Someone at the door"))));
    await act(page, "tlkind", "held");
    await page.evaluate(() => {
      window.__panel.scrollTop = 500;
      window.__scrollBefore = window.__panel.scrollTop;
      window.__tlRows[1].detail = "held back: quiet hours · 2 times";
      window.__tlHandlers.sentient_timeline_changed({data:{}});
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tllist").textContent.includes("2 times"));
    const refreshed = await page.evaluate(() => {
      const p = window.__panel, root = p.shadowRoot, row = root.querySelector(".k-held");
      return {scroll:p.scrollTop, before:window.__scrollBefore, selected:p._tlKind,
        first:row.textContent.includes("FIRST RECORD"), retry:row.querySelector('[data-act="tlcontext"]').dataset.id,
        wanted:window.__tlRows[1].last};
    });
    assert.ok(refreshed.before > 0);
    assert.equal(refreshed.scroll, refreshed.before);
    assert.equal(refreshed.selected, "held");
    assert.ok(refreshed.first);
    assert.equal(refreshed.retry, refreshed.wanted);
    await tap(page, "tlcontext");
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tlcontext").textContent.includes("Retained retry"));
    assert.equal(await page.evaluate(() => window.__tlSelected), refreshed.wanted);
    assert.equal(await page.evaluate(() => window.__tlSelectedKey), "held-retry-key");
    assert.ok(await page.evaluate(() => window.__panel.shadowRoot.querySelector(".context-anchor")?.textContent.includes("Retained retry")));
    await page.evaluate(() => window.__tlHandlers.sentient_timeline_changed({data:{}}));
    await page.waitForTimeout(500);
    assert.equal(await page.evaluate(() => window.__tlRequests), 3);
    assert.ok(await page.evaluate(() => window.__panel.shadowRoot.getElementById("tlcontext").textContent.includes("Retained retry")));
    await page.evaluate(() => {
      window.__tlRows = [];
      window.__tlHandlers.sentient_timeline_changed({data:{forgotten:true}});
    });
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tlcontext").hidden
      && !window.__panel.shadowRoot.getElementById("tllist").textContent.includes("Rain expected"));
    await page.waitForFunction(() => window.__tlRequests === 4 && !window.__panel._tlRequest);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});


test("Security media drilldown honours exact backend links and clears stale selections", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const details = fixture.answers.find(a => a.request.type === "sentient/mind/details").result;
  const now = Date.now(), time = offset => new Date(now - offset).toISOString();
  const snap = id => "/api/frigate/notifications/" + id + "/thumbnail.jpg";
  const clip = id => "/api/frigate/notifications/" + id + "/clip.mp4";
  const event = (id, offset, fields) => ({ id, camera:"gate", label:"person", start:(now-offset)/1000,
    end:(now-offset+1000)/1000, has_snapshot:true, has_clip:true, snapshot:null, clip:null, ...fields });
  details.security_events = [
    event("blocked", 60000, {}),
    event("snapshot-only", 120000, {snapshot:snap("snapshot-only")}),
    event("clip-only", 180000, {clip:clip("clip-only")}),
    event("replacement-id", 240000, {snapshot:snap("replacement-id")}),
  ];
  details.security_visits = [];
  const evidence = (source, id, offset) => ({ source, time:time(offset), text:"Frigate reported person", event_id:id });
  details.security_incidents = [{ id:"incident", start:time(3600000), end:time(60000), sources:["camera.gate","camera.other"],
    link:"Time correlation", evidence:[
      evidence("camera.gate","blocked",60000),
      evidence("camera.gate","snapshot-only",120000),
      evidence("camera.gate","clip-only",180000),
      evidence("camera.gate","replacement-id",3600000), // old incident, new same-ID recording
      evidence("camera.other","snapshot-only",120000), // same ID but wrong camera
      evidence("camera.gate","unknown",240000), // no exact current event record
    ] }];
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("security", true));
    await page.waitForFunction(() => window.__panel._mindDetails?.security_events?.[0]?.id === "blocked");
    const links = () => page.evaluate(() => {
      const root = window.__panel.shadowRoot;
      return { dots:root.querySelectorAll("#sectl .tld").length,
        clickable:[...root.querySelectorAll("#sectl .tld[data-act=secsnap]")].map(el=>el.dataset.id).sort(),
        snapshots:[...root.querySelectorAll("#snaps img")].map(el=>el.getAttribute("src")),
        preview:root.querySelector("#sectl .snapbig img")?.getAttribute("src") || null,
        play:root.querySelector("#sectl .snapbig [data-act=clip]")?.dataset.id || null };
    });
    const initial = await links();
    assert.equal(initial.dots, 6);  // no evidence or incident removed
    assert.deepEqual(initial.clickable, ["clip-only","snapshot-only"]);
    assert.deepEqual(initial.snapshots, [snap("snapshot-only"),snap("replacement-id")]);
    await page.locator("#snaps [data-id=snapshot-only]").evaluate(el => el.click());
    assert.equal((await links()).preview, snap("snapshot-only"));
    assert.equal((await links()).play, null);
    await page.locator("#sectl .tld[data-id=clip-only]").evaluate(el => el.click());
    assert.equal((await links()).preview, null);
    assert.equal((await links()).play, clip("clip-only"));
    const play = page.locator("#sectl .snapbig [data-act=clip]");
    const box = await play.boundingBox(), preview = await play.locator("xpath=../..").boundingBox();
    assert.ok(box.height >= 44 && box.y >= preview.y && box.y + box.height <= preview.y + preview.height);
    assert.equal(await play.evaluate(el => el.getRootNode().activeElement === el), true);
    await play.click();
    assert.ok(await page.evaluate(() => window.__panel._visualPlayback?.securityEventKey));
    await page.evaluate(() => {
      const p=window.__panel;
      p._mindDetails.security_events = p._mindDetails.security_events.map(row => ({...row, snapshot:null, clip:null}));
      p._render();
    });
    await page.waitForFunction(() => !window.__panel.shadowRoot.querySelector("#sectl .snapbig")
      && !window.__panel.shadowRoot.querySelector("#clipv"));
    assert.deepEqual(await links(), {dots:6, clickable:[], snapshots:[], preview:null, play:null});
    assert.equal(await page.evaluate(() => window.__panel._secSnap), null);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});

test("House heating card reports when voice scenarios pause timed heating", { skip: !chromium && !process.env.CI && "playwright isn't installed" }, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  assert.equal(fixture.answers.find(row => row.request.type === "sentient/heating").result.scenario_mode, true);
  const browser = await chromium.launch();
  try {
    const { page, errors } = await openPage(browser, fixture, true);
    await page.evaluate(() => window.__panel._show("house", true));
    await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("heat")?.textContent.includes("Voice heating scenarios active; timed heating paused."));
    assert.equal(await page.locator('#heat [data-act="prognew"]').count(), 0);
    assert.equal(await page.locator('#heat [data-act="goto"][data-id="heating"]').count(), 1);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("Security camera forensic replay opens the exact event on a phone and returns to Security", {
  skip: !chromium && !process.env.CI && "playwright isn't installed",
}, async () => {
  const fixture = JSON.parse(fs.readFileSync(FIXTURES[1], "utf8"));
  const mind = fixture.answers.find(row => row.request.type === "sentient/mind/details").result;
  Object.assign(mind, {security_incidents:[], security_visits:[{
    id:"visit-one", ids:["event-first","event-second"], camera:"garden", labels:["person"], zones:[],
    start:1767103200, end:1767103210, alerts:[], limits:"Not proof of one person.",
  }]});
  const browser = await chromium.launch();
  try {
    for (const admin of [true,false]) {
      const {page, errors} = await openPage(browser, fixture, admin);
      await page.setViewportSize({width:390,height:844});
      await page.evaluate(() => {
        const hass = window.__hass, original = hass.callWS.bind(hass);
        hass.callWS = msg => {
          if (msg.type !== "sentient/timeline/context") return original(msg);
          window.__forensicReplay = msg;
          return Promise.resolve({anchor_start:"2026-12-29T10:15:00Z", anchor_end:"2026-12-29T10:15:00Z",
            from:"2026-12-29T10:00:00Z", to:"2026-12-29T10:30:00Z", evidence:[], items:[], total:0,
            camera_evidence:[{camera:"camera.garden", label:"person", detector_status:"rejected", review:"cat",
              start:"2026-12-29T10:15:00Z", reviewed_at:"2026-12-29T10:16:00Z", link:"selected_record"}]});
        };
        window.__panel._show("security", true);
      });
      await settle(page);
      if (admin) {
        const review = page.locator('[data-act="eventcontext"][data-id="event-second"]');
        await page.locator("#minc.card.fold > .h").click();
        await review.waitFor({state:"visible"});
        await review.click();
        await page.waitForFunction(() => window.__panel.shadowRoot.getElementById("tlcontext").textContent.includes("Checked and reviewed, not proven accurate"));
        assert.deepEqual(await page.evaluate(()=>window.__forensicReplay), {type:"sentient/timeline/context",event_id:"event-second"});
        const text = await page.locator("#tlcontext").textContent();
        assert.match(text,/person.*Rejected/s);
        assert.match(text,/Correction: cat/s);
        await page.locator('#tlcontext [data-act="tlcontextback"]').click();
        assert.equal(await page.evaluate(()=>window.__panel._view),"security");
      } else {
        assert.equal(await page.locator('[data-act="eventcontext"]').count(),0);
      }
      assert.deepEqual(errors,[]);
      await page.close();
    }
  } finally {await browser.close();}
});
