// Exercise the real status renderer without a browser, server or HID access.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../web/app.js"), "utf8");
const elements = new Map();
const context = {
  state: {},
  $: (selector) => {
    if (!elements.has(selector)) {
      elements.set(selector, { textContent: "", classList: { toggle() {} } });
    }
    return elements.get(selector);
  },
  renderReadErrors() {},
};
vm.createContext(context);
for (const [start, end] of [
  ["function transportLabel(", "// A failed read"],
  ["function renderStatus(", "/* ---------------------------------------------------------------- lighting"],
]) {
  vm.runInContext(source.slice(source.indexOf(start), source.indexOf(end)), context);
}
function check(status, value, foot) {
  context.state.status = status;
  vm.runInContext("renderStatus(false)", context);
  assert.equal(elements.get("#statBattery").textContent, value);
  assert.equal(elements.get("#statBatteryFoot").textContent, foot);
}
for (const pid of ["5052", "5006"]) {
  for (const battery of [1, 53, 100]) {
    check({ connected: true, pid, battery }, `${battery}%`, "2.4G receiver");
  }
}
for (const battery of [null, undefined, 0, -1, 101, "53", 53.5]) {
  check({ connected: true, pid: "5052", battery }, "—", "battery unavailable");
}
for (const pid of ["5056", "5002"]) {
  check({ connected: true, pid, battery: 53 }, "—", "not reported over cable");
}
check({ connected: false, pid: "5052", battery: 53 }, "—", "not connected");
console.log("Battery UI tests passed.");
