// Catches a name used in the panel that isn't defined where it's used (a page that won't open), and a method
// defined twice (the second silently replaces the first, as _drawBrain did from 1.5.0 to 1.5.14).
import globals from "globals";

export default [{
  files: ["custom_components/sentient/frontend/*.js"],
  languageOptions: { ecmaVersion: 2023, sourceType: "script", globals: { ...globals.browser } },
  rules: { "no-undef": "error", "no-dupe-class-members": "error", "no-dupe-keys": "error" },
}, {
  // the shared translator and the dashboard's panes, pages and editors, and the page's moving parts, are ES modules loaded with import()
  files: ["custom_components/sentient/frontend/sentient-fresh.js", "custom_components/sentient/frontend/sentient-show.js", "custom_components/sentient/frontend/sentient-i18n.js", "custom_components/sentient/frontend/sentient-dashboard-panes.js",
    "custom_components/sentient/frontend/sentient-dashboard-pages.js", "custom_components/sentient/frontend/sentient-dashboard-editors.js",
    "custom_components/sentient/frontend/sentient-dashboard-popups.js", "custom_components/sentient/frontend/sentient-dashboard-house.js",
    "custom_components/sentient/frontend/sentient-dashboard-house-density.js", "custom_components/sentient/frontend/sentient-dashboard-house-plan.js", "custom_components/sentient/frontend/sentient-dashboard-house-furniture.js",
    "custom_components/sentient/frontend/sentient-dashboard-house-model.js", "custom_components/sentient/frontend/sentient-dashboard-house-catalogue.js", "custom_components/sentient/frontend/sentient-dashboard-house-decor.js",
    "custom_components/sentient/frontend/sentient-dashboard-house-style.js", "custom_components/sentient/frontend/sentient-dashboard-house-blinds.js", "custom_components/sentient/frontend/sentient-dashboard-house-machines.js", "custom_components/sentient/frontend/sentient-dashboard-house-live.js", "custom_components/sentient/frontend/sentient-dashboard-house-more.js", "custom_components/sentient/frontend/sentient-dashboard-house-people.js", "custom_components/sentient/frontend/sentient-dashboard-house-story.js", "custom_components/sentient/frontend/sentient-dashboard-house-ground.js", "custom_components/sentient/frontend/sentient-dashboard-house-polygons.js", "custom_components/sentient/frontend/sentient-dashboard-house-editor.js",
    "custom_components/sentient/frontend/sentient-dashboard-house-aids.js", "custom_components/sentient/frontend/sentient-dashboard-house-preview.js", "custom_components/sentient/frontend/sentient-dashboard-house-garden.js", "custom_components/sentient/frontend/sentient-dashboard-house-roofs.js",
    "custom_components/sentient/frontend/sentient-dashboard-house-entity-picker.js", "custom_components/sentient/frontend/sentient-panel-visuals.js"],
  languageOptions: { sourceType: "module" },
}];
