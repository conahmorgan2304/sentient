// A delayed diagnostic reply must not repopulate the Mind cache for a changed
// household privacy scope or erase a newer successful refresh.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {openPage} = require("./panel_harness.cjs");
let chromium;
try { ({chromium} = require("playwright")); } catch (_) { chromium = null; }
const source = path.join(__dirname, "../build/panel/all_on.json");

test("Mind ignores stale replies across Guest mode, user changes and overlapping refreshes", {skip: !chromium && !process.env.CI && "playwright isn't installed"}, async () => {
  const browser = await chromium.launch({executablePath:process.env.SENTIENT_CHROMIUM_EXECUTABLE || undefined, args:["--no-sandbox"]});
  try {
    const {page, errors} = await openPage(browser, JSON.parse(fs.readFileSync(source, "utf8")), true);
    await page.waitForFunction(() => window.__panel._mindDetails);
    const results = await page.evaluate(async () => {
      const p = window.__panel, hass = window.__hass;
      const original = hass.callWS.bind(hass), pending = [];
      hass.callWS = msg => msg.type === "sentient/mind/details"
        ? new Promise((resolve, reject) => pending.push({resolve, reject}))
        : original(msg);
      const mind = p._st("mind");
      const tick = () => new Promise(resolve => setTimeout(resolve, 0));
      let i = 0;
      function refresh() { mind.last_updated = "test-" + (++i); p._render(); }
      refresh();
      const old = pending.at(-1);
      // Settings has no details fetch, but still must invalidate a private reply.
      p._show("settings", true);
      mind.attributes.guest_mode = true;
      p.hass = {...hass};
      old.resolve({recent_conversations:[{text:"private fixture"}]});
      await tick();
      const guestSafe = p._mindDetails == null;
      mind.attributes.guest_mode = false;
      p.hass = {...hass};
      p._show("mind", true);
      refresh();
      const first = pending.at(-1);
      refresh();
      const second = pending.at(-1);
      second.resolve({features:{marker:"newest"}});
      await tick();
      first.reject(new Error("old request failed"));
      await tick();
      const rejectionSafe = p._mindDetails?.features?.marker === "newest";
      refresh();
      const priorUser = pending.at(-1);
      p.hass = {...hass, user:{...hass.user, id:"different-admin"}};
      const afterSwitch = pending.at(-1);
      const moved = afterSwitch !== priorUser;
      priorUser.resolve({features:{marker:"wrong user"}});
      await tick();
      const userSafe = p._mindDetails == null;
      if (moved) afterSwitch.resolve({features:{marker:"new user"}});
      await tick();
      return {guestSafe, rejectionSafe, moved, userSafe, newUser:p._mindDetails?.features?.marker === "new user"};
    });
    assert.deepEqual(results, {guestSafe:true, rejectionSafe:true, moved:true, userSafe:true, newUser:true});
    assert.deepEqual(errors.filter(e => !e.includes("Failed to load resource")), []);
  } finally { await browser.close(); }
});
