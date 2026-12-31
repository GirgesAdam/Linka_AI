import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const root = join(dirname(fileURLToPath(import.meta.url)), "../src/app/(dashboard)");

function load(file, mocks) {
  const { outputText } = ts.transpileModule(readFileSync(join(root, file), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  });
  const mod = { exports: {} };
  new Function("require", "module", "exports", outputText)((name) => mocks[name] ?? require(name), mod, mod.exports);
  return mod.exports;
}

const plain = (tag) => function Plain({ children }) { return React.createElement(tag, null, children); };
const button = ({ children, name, value, type }) => React.createElement("button", { name, value, type }, children);

async function renderSetup(administrator) {
  const page = load("setup/page.tsx", {
    "@/components/permission-link": { PermissionLink: plain("a") },
    "@/components/page-header": { PageHeader: plain("header") },
    "@/components/ui/badge": { Badge: plain("span") },
    "@/components/ui/button": { buttonVariants: () => "" },
    "@/components/ui/card": { Card: plain("div"), CardContent: plain("div") },
    "@/lib/utils": { cn: () => "" },
    "@/lib/section-access": { canAccessSection: (_workspace, section) => section === "administration" && administrator },
    "@/lib/tia/api": {
      tiaRequest: async (path) => ({
        "/clinic/setup-v2": { readiness: { ready: true, missing: [] } },
        "/clinic/knowledge-text": { content: "" },
        "/clinic/history/batches": { batches: [] },
        "/inventory/laser-devices": [],
      })[path],
    },
    "@/lib/tia/workspace": { getAppContext: async () => ({ workspace: {} }) },
    "./clinic-settings-panel": { ClinicSettingsPanel: () => "SETTINGS" },
    "../knowledge/assistant": { AgentKnowledgeAssistant: ({ admin }) => (admin ? "ASSISTANT" : null) },
  }).default;
  return renderToStaticMarkup(await page());
}

test("the settings page shows the assistant to an administrator only", async () => {
  assert.match(await renderSetup(true), /ASSISTANT.*SETTINGS/s);
  assert.doesNotMatch(await renderSetup(false), /ASSISTANT/);
});

function renderAssistant(proposal) {
  const { AgentKnowledgeAssistant } = load("knowledge/assistant.tsx", {
    react: { ...React, useActionState: () => [{ proposal, notice: null, error: null }, () => {}, false] },
    "next/navigation": { useRouter: () => ({ refresh() {} }) },
    "@/components/ui/button": { Button: button },
    "./actions": { knowledgeAssistantAction() {} },
  });
  return renderToStaticMarkup(React.createElement(AgentKnowledgeAssistant, { admin: true }));
}

const proposal = (actions) => ({
  base_fingerprint: "f", assistant_message: "راجع التعديل", preview_lines: actions.map((_, index) => `سطر ${index}`),
  actions, requires_confirmation: true, clarification_question: null,
});

test("the confirmation shows the hours that will be saved, and the closed days", () => {
  const html = renderAssistant(proposal([
    { kind: "update_service", schedule: [] },
    { kind: "set_branch_hours", schedule: [
      { weekday: 5, start_time: "11:00:00", end_time: "15:00:00" },
      { weekday: 5, start_time: "17:00", end_time: "21:00" },
      { weekday: 0, start_time: "11:00", end_time: "21:00" },
    ] },
  ]));
  assert.match(html, /السبت: 11:00–15:00، 17:00–21:00/);
  assert.match(html, /الإثنين: 11:00–21:00/);
  assert.match(html, /الجمعة: مقفول/);
  assert.equal(html.match(/الجمعة: /g).length, 1, "only the action about hours lists days");
  assert.match(html, /value="apply"/);
});

test("nothing can be saved while the assistant still needs an answer", () => {
  assert.doesNotMatch(
    renderAssistant({ ...proposal([]), requires_confirmation: false, clarification_question: "أنهي خدمة؟" }),
    /value="apply"/,
  );
});

test("a proposal may wait for the model, and proposing never saves", async () => {
  const calls = [];
  const { knowledgeAssistantAction } = load("knowledge/actions.ts", {
    "next/cache": { revalidatePath() {} },
    "@/lib/tia/api": { tiaRequest: async (...args) => { calls.push(args); return proposal([]); } },
  });
  const data = new FormData();
  data.set("message", "خلي السعر 650");
  await knowledgeAssistantAction({ proposal: null, notice: null, error: null }, data);
  assert.deepEqual(calls.map(([path]) => path), ["/clinic/knowledge/ai/propose"]);
  assert.deepEqual(calls[0][2], { timeoutMs: 60_000 });
});
