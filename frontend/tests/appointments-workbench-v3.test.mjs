import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const require = createRequire(import.meta.url);
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const ts = require("typescript");
const dir = join(dirname(fileURLToPath(import.meta.url)), "../src/app/(dashboard)/appointments");
const source = (name) => readFileSync(join(dir, name), "utf8");

function load(sourceText, mocks = {}) {
  const output = ts.transpileModule(sourceText, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 }
  }).outputText;
  const loaded = { exports: {} };
  const known = { react: React, "react/jsx-runtime": require("react/jsx-runtime"), ...mocks };
  new Function("require", "module", "exports", output)((key) => {
    if (Object.hasOwn(known, key)) return known[key];
    throw new Error("Unexpected import: " + key);
  }, loaded, loaded.exports);
  return loaded.exports;
}

const { ResourceFilter } = load(source("resource-filter.tsx"), {
  "@/components/ui/button": { Button: ({ children, type, disabled, onClick }) => React.createElement("button", { type, disabled, onClick }, children) },
  "@/components/ui/input": { Input: (props) => React.createElement("input", props) },
});
const fixture = {
  resources: Array.from({ length: 8 }, (_, i) => ({ id: "device:" + i, label: "Synthetic " + i })),
  selected: ["device:1", "device:7"],
  date: "2026-12-01", branchId: "branch-test", patientId: "patient-test", view: "agenda"
};
function render(props = {}) {
  return renderToStaticMarkup(React.createElement(ResourceFilter, { ...fixture, ...props }));
}

test("resource filter includes all eight resources and submits the applied selection without losing context", () => {
  const html = render();
  assert.match(html, /<form[^>]*method="get"/);
  assert.match(html, /name="date" value="2026-12-01"/);
  assert.match(html, /name="branch_id" value="branch-test"/);
  assert.match(html, /name="patient_id" value="patient-test"/);
  assert.match(html, /name="view" value="agenda"/);
  assert.deepEqual([...html.matchAll(/name="column" value="([^"]+)"/g)].map((m) => m[1]), fixture.selected);
  assert.equal((html.match(/type="checkbox"/g) || []).length, 8);
  assert.equal((html.match(/checked=""/g) || []).length, 2);
});

test("resource filter does not submit an empty selection or invent patient scope", () => {
  const html = render({ selected: [], patientId: undefined });
  assert.doesNotMatch(html, /name="column"/);
  assert.doesNotMatch(html, /name="patient_id"/);
  assert.match(html, /<button[^>]*type="submit"[^>]*disabled=""/);
});

test("actual page retains responsive defaults, explicit override and query context", () => {
  const page = source("page.tsx");
  assert.match(page, /currentParams\.view === "grid" \? "hidden" : currentParams\.view === "agenda" \? "space-y-3" : "space-y-3 lg:hidden"/);
  assert.match(page, /currentParams\.view === "agenda" \? "hidden" : currentParams\.view === "grid"/);
  assert.match(page, /scheduleHref\(\{ \.\.\.currentParams, view \}/);
  assert.match(page, /aria-label="جدول المواعيد حسب الموارد"/);
  const functions = page.slice(page.indexOf("function scheduleHref("), page.indexOf("function quickBookingHref("));
  const { scheduleHref, resourceFilterHref } = load(functions + "\nexport { scheduleHref, resourceFilterHref };", { "react/jsx-runtime": require("react/jsx-runtime") });
  const current = { patient_id: "patient-test", view: "agenda", column: ["device:1", "device:7"] };
  const day = new URL(scheduleHref(current, "2026-12-02", "branch-test"), "http://localhost").searchParams;
  assert.equal(day.get("view"), "agenda");
  assert.equal(day.get("patient_id"), "patient-test");
  assert.deepEqual(day.getAll("column"), current.column);
  assert.equal(day.get("date"), "2026-12-02");
  const one = new URL(resourceFilterHref(current, "2026-12-01", "branch-test", "device:7"), "http://localhost").searchParams;
  assert.deepEqual(one.getAll("column"), ["device:7"]);
  assert.equal(one.get("view"), "agenda");
  const all = new URL(resourceFilterHref(current, "2026-12-01", "branch-test"), "http://localhost").searchParams;
  assert.equal(all.has("column"), false);
  assert.equal(all.get("patient_id"), "patient-test");
});

test("default view toggle marks Agenda on mobile and Grid on desktop; explicit selection has one active link", () => {
  const page = source("page.tsx");
  const functions = page.slice(page.indexOf("function scheduleHref("), page.indexOf("function resourceFilterHref("));
  const { ScheduleViewToggle } = load('const Link = require("test-link");\n' + functions + "\nexport { ScheduleViewToggle };", {
    "test-link": ({ children, ...props }) => React.createElement("a", props, children),
  });
  const html = (view) => renderToStaticMarkup(React.createElement(ScheduleViewToggle, {
    currentParams: { view, patient_id: "patient-test", column: ["device:1", "device:7"] },
    date: "2026-12-01", branchId: "branch-test",
  }));
  const groups = html(undefined).match(/<nav[\s\S]*?<\/nav>/g);
  assert.equal(groups.length, 2);
  assert.match(groups[0], /class="flex lg:hidden flex-wrap gap-2"/);
  assert.match(groups[0], /view=agenda[^"]*" aria-current="true"/);
  assert.match(groups[1], /class="hidden lg:flex flex-wrap gap-2"/);
  assert.match(groups[1], /view=grid[^"]*" aria-current="true"/);
  for (const view of ["agenda", "grid"]) {
    const markup = html(view);
    assert.equal((markup.match(/<nav/g) || []).length, 1);
    assert.equal((markup.match(/aria-current="true"/g) || []).length, 1);
    assert.match(markup, new RegExp("view=" + view + '[^"]*" aria-current="true"'));
    assert.match(markup, /patient_id=patient-test/);
    assert.match(markup, /branch_id=branch-test/);
    assert.match(markup, /date=2026-12-01/);
    assert.match(markup, /column=device%3A7/);
  }
});
