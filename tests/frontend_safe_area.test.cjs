// The phone app draws pages under the status bar and notch. Sentient's top bar has to stay
// below them, or the menu button can't be tapped and there's no way back out of the page.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const dir = path.join(__dirname, "..", "custom_components", "sentient", "frontend");
const panel = fs.readFileSync(path.join(dir, "sentient-panel.js"), "utf8");
const dashboard = fs.readFileSync(path.join(dir, "sentient-dashboard-card.js"), "utf8");

test("panel top bar is padded clear of the phone's status bar and notch", () => {
  assert.match(panel, /:host\{--sat:var\(--safe-area-inset-top, env\(safe-area-inset-top, 0px\)\)/);
  const top = panel.match(/\n\.top\{[^}]*\}/)[0];
  assert.match(top, /height:calc\(56px \+ var\(--sat\)\)/);
  assert.match(top, /padding:var\(--sat\) max\(16px, var\(--sar\)\) 0 max\(16px, var\(--sal\)\)/);
  assert.match(panel, /@media \(max-width: 720px\)\{[^\n]*\.top\{padding:var\(--sat\) max\(8px, var\(--sar\)\) 0 max\(8px, var\(--sal\)\)/);
  assert.doesNotMatch(panel, /calc\(100dvh - 56px\)/, "page heights must also allow for the inset");
});

test("dashboard opened as its own page fits inside the safe area", () => {
  assert.match(dashboard, /:host\(\[panel\]\)\{height:100dvh;--sat:var\(--safe-area-inset-top/);
  assert.match(dashboard, /:host\(\[panel\]\) \.safe\{inset:var\(--sat\) var\(--sar\) var\(--sab\) var\(--sal\)\}/);
  assert.match(dashboard, /<div class="safe" aria-hidden="true"><\/div><div class="house" hidden><\/div><div class="stage inactive">/);
  assert.match(dashboard, /:host\(\[panel\]\) \.house\{inset:var\(--sat\) var\(--sar\) var\(--sab\) var\(--sal\)\}/);
  assert.match(dashboard, /const width = safe\?\.clientWidth/);
});
