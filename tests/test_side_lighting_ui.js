// Test the real preview/note renderer without a browser or keyboard access.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../web/app.js"), "utf8");
const html = fs.readFileSync(path.join(__dirname, "../web/index.html"), "utf8");
const elements = new Map();
function element(selector) {
  if (!elements.has(selector)) {
    const classes = new Set();
    elements.set(selector, {
      value: selector === "#sideColor" ? "#123456" : "2",
      textContent: "",
      dataset: {},
      style: { setProperty() {} },
      classList: {
        toggle(name, on) { if (on) classes.add(name); else classes.delete(name); },
        contains(name) { return classes.has(name); },
      },
    });
  }
  return elements.get(selector);
}
const context = {
  $: element,
  renderVariantButtons(prefix, names) { context.variants = names; },
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf("function modeIsMusic("),
  source.indexOf("function fillModeSelect(")), context);
vm.runInContext(source.slice(source.indexOf("const DEFAULT_PREVIEW_SCALE"),
  source.indexOf("function renderVariantButtons(")), context);
for (const id of ["sideColorField", "sideDazzleField", "sideBrightField", "sideSpeedField"]) {
  assert.ok(html.includes(`id="${id}"`), `Missing ${id} in the real HTML`);
}
for (const mode of ["LightMusicFollow2", "LightMusicFollow3"]) {
  element("#sideMode").value = mode;
  vm.runInContext('updateLightPreview("side")', context);
  assert.equal(element("#sidePreview").dataset.effect, "fixed");
  assert.equal(element("#sideMusicNote").classList.contains("hidden"), false);
  assert.match(element("#sideMusicNote").textContent, /does not support/);
  assert.equal(context.variants.length, 0);
  assert.equal(element("#sideColorField").classList.contains("is-dimmed"), true);
}
element("#sideMode").value = "LightScreenColor";
vm.runInContext('updateLightPreview("side")', context);
assert.equal(element("#sidePreview").dataset.effect, "fixed");
assert.match(element("#sideMusicNote").textContent, /does not support/);
assert.equal(element("#sideMusicNote").classList.contains("hidden"), false);
for (const field of ["Color", "Dazzle", "Speed", "Option"]) {
  assert.equal(element(`#side${field}Field`).classList.contains("is-dimmed"), true);
}
assert.equal(context.variants.length, 0);
element("#sideMode").value = "LightAlwaysOn";
vm.runInContext('updateLightPreview("side")', context);
assert.equal(element("#sideMusicNote").classList.contains("hidden"), true);
assert.equal(element("#sidePreview").dataset.effect, "fixed");
assert.equal(element("#sideColorField").classList.contains("is-dimmed"), false);
assert.doesNotMatch(html, /strip animates it on its own with Harmony closed/);
// Stored unsupported values must stay visibly identified, not turn into an empty
// select or silently become a supported setting.
vm.runInContext(source.slice(source.indexOf("function setSideModeValue("),
  source.indexOf("function setLightForm(")), context);
const select = {
  options: [{ value: "LightAlwaysOn" }],
  querySelectorAll() { return this.options.filter((option) => option.dataset?.unsupported); },
  add(option) {
    option.remove = () => { this.options = this.options.filter((item) => item !== option); };
    this.options.push(option);
  },
};
context.document = { createElement: () => ({ dataset: {} }) };
context.select = select;
vm.runInContext('setSideModeValue(select, {mode: "LightScreenColor", label: "Screen color"})', context);
assert.equal(select.value, "LightScreenColor");
assert.equal(select.options.length, 2);
assert.equal(select.options[1].disabled, true);
assert.match(select.options[1].textContent, /unsupported side mode/);
vm.runInContext('setSideModeValue(select, {mode: "LightAlwaysOn"})', context);
assert.equal(select.value, "LightAlwaysOn");
assert.equal(select.options.length, 1);
console.log("Side lighting UI tests passed.");
