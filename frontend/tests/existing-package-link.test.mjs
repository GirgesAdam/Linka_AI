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
const here = dirname(fileURLToPath(import.meta.url));
const visitDir = join(here, "../src/app/(dashboard)/appointments/[appointmentId]");
const source = readFileSync(join(visitDir, "existing-package-link.tsx"), "utf8");
const actionsSource = readFileSync(join(visitDir, "actions.ts"), "utf8");
const pageSource = readFileSync(join(visitDir, "page.tsx"), "utf8");

const primaryAction = () => undefined;
const lineAction = () => undefined;

function render(target, serviceName = "Full Body") {
  const fauxForm = ({ children, action, storageKey, successHref, successMessage }) =>
    React.createElement(
      "form",
      {
        "data-action": action === primaryAction ? "primary" : action === lineAction ? "line" : "unknown",
        "data-storage": storageKey,
        "data-success-href": successHref,
        "data-success": successMessage,
      },
      children,
    );
  const fauxButton = ({ children }) => React.createElement("button", null, children);
  const mocks = {
    react: React,
    "react/jsx-runtime": require("react/jsx-runtime"),
    "lucide-react": { Link2: () => React.createElement("span") },
    "@/components/idempotent-mutation-form": {
      IdempotentMutationForm: fauxForm,
      PendingSubmitButton: fauxButton,
    },
    "./actions": {
      linkExistingPackageToAppointment: primaryAction,
      linkExistingPackageToAdditionalService: lineAction,
    },
  };
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
  }).outputText;
  const compiled = { exports: {} };
  const scopedRequire = (name) => {
    if (Object.prototype.hasOwnProperty.call(mocks, name)) return mocks[name];
    if (name === "@/lib/types") return {};
    throw new Error("Unexpected module in isolated UI test: " + name);
  };
  new Function("require", "module", "exports", output)(scopedRequire, compiled, compiled.exports);
  return renderToStaticMarkup(
    React.createElement(compiled.exports.ExistingPackageLink, {
      appointmentId: "appt-1",
      patientId: "patient-1",
      target,
      serviceName,
    }),
  );
}

const pkg = {
  id: "pkg-1", name: "Full Body Package", laser_device_name: "Candela", sessions_remaining: 2,
};

test("primary target lists only server-approved packages and posts to the primary action", () => {
  const html = render({
    target: "primary", line_id: null, service_id: "svc", laser_device_key: "candela",
    payment_block: null, packages: [pkg],
  });
  assert.match(html, /ربط باكيدج موجودة عند المريض/);
  assert.match(html, /data-action="primary"/);
  assert.match(html, /value="pkg-1"/);
  assert.match(html, /Full Body Package · Candela · ٢ جلسة متبقية/);
  assert.match(html, /storage="linka:operation:existing-package-link:appt-1:primary"/);
  assert.match(html, /visit_saved=existing_package_link/);
  assert.match(html, /مفيش شراء ولا تحصيل/);
  assert.doesNotMatch(html, /name="line_id"/);
  assert.doesNotMatch(html, /offer_id/);
});

test("additional-service target carries its line id and uses the line action", () => {
  const html = render({
    target: "additional_service", line_id: "line-9", service_id: "face", laser_device_key: "candela",
    payment_block: null, packages: [{ ...pkg, id: "face-pkg", name: "Face Package" }],
  }, "Face");
  assert.match(html, /data-action="line"/);
  assert.match(html, /name="line_id" value="line-9"/);
  assert.match(html, /existing-package-link:appt-1:line:line-9/);
  assert.match(html, /تم ربط Face بباكيدج موجودة/);
});

test("payment block replaces the form with a refund-first message", () => {
  const html = render({
    target: "primary", line_id: null, service_id: "svc", laser_device_key: null,
    payment_block: "Refund or reconcile ...", packages: [pkg],
  });
  assert.match(html, /role="alert"/);
  assert.match(html, /استرد المبلغ أو سوّيه/);
  assert.doesNotMatch(html, /<form/);
  assert.doesNotMatch(html, /<select/);
});

test("server actions call the dedicated endpoints with an idempotency key", () => {
  assert.match(actionsSource, /\/existing-package`/);
  assert.match(actionsSource, /additional-services\/\$\{lineId\}\/existing-package/);
  assert.match(actionsSource, /operationIdempotencyKey\(\s*formData,\s*lineId \? `existing-package-link:\$\{lineId\}` : "existing-package-link"/);
  assert.match(actionsSource, /patient_package_id: packageId/);
});

test("rejection reasons are translated for reception", () => {
  for (const pattern of [
    /before linking an existing package/,
    /belongs to another patient/,
    /not active on the appointment date/,
    /before its purchase time/,
    /session\(s\) remaining/,
    /different package link/,
  ]) {
    assert.match(actionsSource, pattern);
  }
  const specific = actionsSource.indexOf("before linking an existing package");
  const generic = actionsSource.indexOf('detail.includes("package")');
  assert.ok(specific > 0 && specific < generic, "specific messages must win over the generic package fallback");
});

test("visit page loads linkable packages and keeps link separate from buying a new package", () => {
  assert.match(pageSource, /\/linkable-packages`/);
  assert.match(pageSource, /<ExistingPackageLink[\s\S]*target=\{primaryLinkTarget\}/);
  assert.match(pageSource, /target=\{lineLinkTargets\.get\(line\.id\)!\}/);
  const link = pageSource.indexOf("target={primaryLinkTarget}");
  const buy = pageSource.indexOf("purchasePackageFromAppointment}");
  assert.ok(link > 0 && buy > link);
});
