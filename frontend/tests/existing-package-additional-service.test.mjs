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
const source = readFileSync(
  join(here, "../src/app/(dashboard)/appointments/[appointmentId]/additional-service-form.tsx"),
  "utf8",
);
const actionsSource = readFileSync(
  join(here, "../src/app/(dashboard)/appointments/[appointmentId]/actions.ts"),
  "utf8",
);
const mutationFormSource = readFileSync(
  join(here, "../src/components/idempotent-mutation-form.tsx"),
  "utf8",
);

function htmlFor({
  serviceId = "face",
  primaryLaserDeviceKey = "candela",
  deviceChoice = null,
  devicePrices,
  pulseDataLoadFailed = false,
  devicePricesLoadFailed = false,
  packageOffersLoadFailed = false,
  billingMethod = "package",
  patientPackageId = "face-package",
  packages,
  failed = false,
  service,
  packageOfferId = "",
  packageOffers = [],
} = {}) {
  let index = 0;
  const selected = [
    serviceId, billingMethod, "", "purchase_pack", "", patientPackageId, packageOfferId, deviceChoice,
  ];
  const mockReact = {
    ...React,
    useState: (initialValue) => React.useState(selected[index++] ?? initialValue),
    useMemo: React.useMemo,
  };
  const fauxForm = ({ children, successMessage, successHref }) =>
    React.createElement(
      "div",
      { "data-success": successMessage, "data-success-href": successHref },
      children,
    );
  const fauxButton = ({ disabled, children }) =>
    React.createElement("button", { disabled }, children);
  const icon = () => React.createElement("span");
  const mocks = {
    react: mockReact,
    "react/jsx-runtime": require("react/jsx-runtime"),
    "lucide-react": { PackagePlus: icon, Plus: icon, Zap: icon },
    "@/components/idempotent-mutation-form": {
      IdempotentMutationForm: fauxForm,
      PendingSubmitButton: fauxButton,
    },
    "@/lib/format": { formatMoney: (minor) => (minor / 100).toFixed(2) + " EGP" },
    "./actions": { addAppointmentAdditionalService: () => undefined },
  };
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
  }).outputText;
  const compiledModule = { exports: {} };
  const scopedRequire = (name) => {
    if (Object.prototype.hasOwnProperty.call(mocks, name)) return mocks[name];
    throw new Error("Unexpected module in isolated UI test: " + name);
  };
  new Function("require", "module", "exports", output)(
    scopedRequire, compiledModule, compiledModule.exports,
  );
  const defaults = [
    { id: "primary", name: "Primary", is_active: true, requires_laser_device: true, price_minor: 50000, currency: "EGP" },
    { id: "face", name: "Face", is_active: true, requires_laser_device: true, price_minor: 20000, currency: "EGP" },
  ];
  const props = {
    appointmentId: "synthetic-appointment",
    patientId: "synthetic-patient",
    primaryServiceId: "primary",
    primaryLaserDeviceKey,
    pulseDataLoadFailed, devicePricesLoadFailed, packageOffersLoadFailed,
    appointmentStartAt: "2026-11-10T12:00:00+00:00",
    services: service ? [defaults[0], service] : defaults,
    packageOffers,
    devicePrices: devicePrices ?? [{ service_id: "face", device_key: "candela", device_name: "Candela", price_minor: 20000, configured: true, currency: "EGP" }],
    patientPackages: packages ?? [{
      id: "face-package", service_id: "face", patient_id: "synthetic-patient",
      name: "Synthetic Face Package", laser_device_key: "candela", laser_device_name: "Candela",
      status: "active", effective_status: "active", sessions_remaining: 2,
      purchased_at: "2026-11-01T00:00:00Z", expires_at: null,
    }],
    packageLoadFailed: failed,
    pulseBalances: [],
    pulsePackOffers: [],
    pulseSettings: [],
  };
  return renderToStaticMarkup(React.createElement(compiledModule.exports.AdditionalServiceForm, props));
}

test("existing-package option shows matching package, session count and zero extra charge", () => {
  const html = htmlFor();
  assert.match(html, /استخدام باكيدج موجودة/);
  assert.match(html, /Synthetic Face Package/);
  assert.match(html, /٢ جلسة/);
  assert.match(html, /المتبقي بعدها 1 جلسة/);
  assert.match(html, /0 EGP/);
  assert.match(html, /data-success="تمت إضافة جلسة Face من باكيدج Synthetic Face Package/);
  assert.match(html, /visit_saved=existing_package_service/);
  assert.doesNotMatch(html, /<button disabled=""/);
});

test("unrelated, wrong-device, expired, cancelled, exhausted and future packages cannot be chosen", () => {
  const valid = {
    id: "valid", service_id: "face", patient_id: "synthetic-patient",
    name: "Valid synthetic", laser_device_key: "candela", laser_device_name: "Candela",
    status: "active", effective_status: "active", sessions_remaining: 2,
    purchased_at: "2026-11-01T00:00:00Z", expires_at: null,
  };
  const invalid = [
    { ...valid, id: "bad-service", name: "Wrong Service", service_id: "primary" },
    { ...valid, id: "bad-device", name: "Wrong Device", laser_device_key: "different" },
    { ...valid, id: "expired", name: "Expired Package", expires_at: "2026-11-09" },
    { ...valid, id: "cancelled", name: "Cancelled Package", status: "cancelled" },
    { ...valid, id: "exhausted", name: "Exhausted Package", sessions_remaining: 0 },
    { ...valid, id: "future", name: "Future Package", purchased_at: "2026-11-11T00:00:00Z" },
  ];
  const html = htmlFor({ packages: [valid, ...invalid], patientPackageId: "valid" });
  assert.match(html, /Valid synthetic/);
  for (const pkg of invalid) assert.doesNotMatch(html, new RegExp(pkg.name));
});

test("no eligible packages is not conflated with API load failure", () => {
  const unavailable = htmlFor({ packages: [], patientPackageId: "" });
  assert.match(unavailable, /لا توجد باكيدج صالحة/);
  assert.match(unavailable, /<button disabled=""/);
  const failed = htmlFor({ packages: [], failed: true, patientPackageId: "" });
  assert.match(failed, /تعذر تحميل باكيدجات العميل/);
  assert.match(failed, /إعادة المحاولة/);
  assert.doesNotMatch(failed, /لا توجد باكيدج صالحة/);
});

test("non-laser pricing does not claim base service price is the doctor's final price", () => {
  const html = htmlFor({
    serviceId: "consult",
    billingMethod: "standard",
    patientPackageId: "",
    service: { id: "consult", name: "Consult", is_active: true, requires_laser_device: false, price_minor: 15000, currency: "EGP" },
  });
  assert.match(html, /السعر النهائي/);
  assert.match(html, /حسب تسعير الطبيب/);
  assert.doesNotMatch(html, /150.00 EGP/);
  assert.doesNotMatch(html, /<button disabled=""/);
});

test("pulse billing choice remains visible for laser service", () => {
  const html = htmlFor({ billingMethod: "pulse", patientPackageId: "" });
  assert.match(html, /الحساب بالـPulses/);
  assert.match(html, /عدد الـPulses المستخدمة فعليًا/);
  assert.doesNotMatch(html, /تمت إضافة جلسة Face من باكيدج/);
});


test("new package purchase is offered for the selected service and device and adds no fake payment", () => {
  const html = htmlFor({
    billingMethod: "new_package",
    packageOfferId: "face-offer",
    packageOffers: [{
      id: "face-offer",
      service_id: "face",
      service_name: "Face",
      device_key: "candela",
      device_name: "Candela",
      sessions_count: 4,
      price_minor: 400000,
      currency: "EGP",
    }],
  });
  assert.match(html, /شراء باكيدج جديدة/);
  assert.match(html, /name="package_offer_id" value="face-offer"/);
  assert.match(html, /name="patient_package_id" value=""/);
  assert.match(html, /name="pulse_mode" value="none"/);
  assert.match(html, /[٤4] جلسات/);
  assert.match(html, /4000\.00 EGP/);
  assert.match(html, /الجلسة الحالية هتتحسب كأول جلسة من الباكيدج/);
  assert.match(html, /مش هيتسجل أي دفع تلقائيًا/);
  assert.match(html, /visit_saved=extra_package/);
  assert.match(html, /سعر الباكيدج ظاهر ضمن إجمالي الحساب دون تسجيل دفعة/);
  assert.doesNotMatch(html, /<button disabled=""/);
});

test("new package offers default to the primary device with independent device selection", () => {
  const html = htmlFor({
    billingMethod: "new_package",
    packageOfferId: "face-offer",
    packageOffers: [
      {
        id: "face-offer", service_id: "face", service_name: "Face",
        device_key: "candela", device_name: "Candela", sessions_count: 4,
        price_minor: 400000, currency: "EGP",
      },
      {
        id: "wrong-service", service_id: "primary", service_name: "Primary",
        device_key: "candela", device_name: "Candela", sessions_count: 6,
        price_minor: 500000, currency: "EGP",
      },
      {
        id: "wrong-device", service_id: "face", service_name: "Face",
        device_key: "alex", device_name: "Alex", sessions_count: 6,
        price_minor: 500000, currency: "EGP",
      },
      {
        id: "wrong-currency", service_id: "face", service_name: "Face",
        device_key: "candela", device_name: "Candela", sessions_count: 6,
        price_minor: 500000, currency: "USD",
      },
    ],
  });
  assert.match(html, /face-offer/);
  assert.doesNotMatch(html, /جهاز الليزر \(يتبع الخدمة الأساسية\)/);
  assert.match(html, /name="laser_device_key"/);
  assert.match(html, /value="candela" selected=""/);
  assert.doesNotMatch(html, /wrong-service/);
  assert.doesNotMatch(html, /wrong-device/);
  assert.doesNotMatch(html, /wrong-currency/);
  assert.doesNotMatch(html, /Alex/);
});

test("new non-laser service package accepts only a package offer without a device", () => {
  const html = htmlFor({
    serviceId: "consult",
    billingMethod: "new_package",
    packageOfferId: "consult-offer",
    patientPackageId: "",
    service: {
      id: "consult", name: "Consult", is_active: true,
      requires_laser_device: false, price_minor: 15000, currency: "EGP",
    },
    packageOffers: [
      {
        id: "consult-offer", service_id: "consult", service_name: "Consult",
        device_key: null, device_name: null, sessions_count: 3,
        price_minor: 30000, currency: "EGP",
      },
      {
        id: "device-offer", service_id: "consult", service_name: "Consult",
        device_key: "candela", device_name: "Candela", sessions_count: 3,
        price_minor: 30000, currency: "EGP",
      },
    ],
  });
  assert.match(html, /consult-offer/);
  assert.doesNotMatch(html, /device-offer/);
  assert.doesNotMatch(html, /Candela/);
  assert.match(html, /[٣3] جلسات/);
});


test("a unique compatible additional device is selected without a primary laser device", () => {
  const html = htmlFor({
    primaryLaserDeviceKey: null,
    billingMethod: "standard",
  });
  assert.match(html, /name="laser_device_key"/);
  assert.match(html, /value="candela" selected=""/);
  assert.doesNotMatch(html, /<button disabled=""/);
});

const multiDevicePrices = [
  {service_id: "face", device_key: "candela", device_name: "Candela", price_minor: 20000, configured: true, currency: "EGP"},
  {service_id: "face", device_key: "alex", device_name: "Alex", price_minor: 32000, configured: true, currency: "EGP"},
  {service_id: "face", device_key: "unconfigured", device_name: "Unconfigured", price_minor: null, configured: false, currency: "EGP"},
];

test("selected alternate device drives standalone pricing and preserves the primary choice as an option", () => {
  const html = htmlFor({deviceChoice: "alex", devicePrices: multiDevicePrices, billingMethod: "standard"});
  assert.match(html, /value="alex" selected=""/);
  assert.match(html, /value="candela"/);
  assert.match(html, /320\.00 EGP/);
  assert.doesNotMatch(html, /Unconfigured/);
  assert.doesNotMatch(html, /<button disabled=""/);
});

test("switching the additional device invalidates a package belonging to the primary device", () => {
  const html = htmlFor({deviceChoice: "alex", devicePrices: multiDevicePrices});
  assert.doesNotMatch(html, /Synthetic Face Package/);
  assert.match(html, /<button disabled=""/);
});

test("multiple alternate devices without a primary require explicit selection", () => {
  const html = htmlFor({primaryLaserDeviceKey: null, devicePrices: multiDevicePrices, billingMethod: "standard"});
  assert.match(html, /value="" disabled="" selected=""/);
  assert.match(html, /<button disabled=""/);
});

test("failed price lookup blocks additional laser service submission", () => {
  const html = htmlFor({devicePrices: [], devicePricesLoadFailed: true, billingMethod: "standard"});
  assert.match(html, /role="alert"/);
  assert.match(html, /<button disabled=""/);
});


test("server action forwards the package offer and preserves Next.js redirect errors", () => {
  assert.match(actionsSource, /laser_device_key: laserDeviceKey \|\| null/);
  assert.match(actionsSource, /package_offer_id: packageOfferId \|\| null/);
  assert.match(actionsSource, /import \{ redirect, unstable_rethrow \} from "next\/navigation"/);
  assert.equal((actionsSource.match(/unstable_rethrow\(error\);/g) || []).length, 11);
  assert.match(actionsSource, /تم استخدام طلب الإضافة السابق ببيانات مختلفة/);
  assert.match(actionsSource, /if \(errorMessage\) redirect\(`\/appointments\/\$\{appointmentId\}\?visit_error=/);
  assert.doesNotMatch(actionsSource, /if \(errorMessage\) throw new Error\(errorMessage\)/);
  assert.match(actionsSource, /detail\.includes\("product line items that require staff review before rescheduling"\)/);
  assert.match(actionsSource, /الموعد يحتوي على بنود منتجات تحتاج مراجعة الموظف قبل إعادة الجدولة/);
  assert.match(actionsSource, /detail\.includes\("already attached"\)/);
  assert.match(actionsSource, /redirect\(`\/appointments\/\$\{appointmentId\}\?visit_error=\$\{encodeURIComponent\("عدد الـPulses لازم يكون رقم صحيح أكبر من صفر\."\)\}`\)/);
});

test("idempotent mutation form rethrows Next.js redirects before showing ordinary errors", () => {
  assert.match(mutationFormSource, /import \{ unstable_rethrow, useRouter \} from "next\/navigation"/);
  assert.match(mutationFormSource, /catch \(error\) \{\s*unstable_rethrow\(error\);\s*setNotice\(null\);/);
});
