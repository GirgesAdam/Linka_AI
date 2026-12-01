import assert from "node:assert/strict";
import { test } from "node:test";
import { captureFinancialIntent, parseFinancialIntent, financialIntentData, parseCheckoutMinor, checkoutPreview, checkoutReviewKey } from "../src/app/(dashboard)/appointments/[appointmentId]/financial-intent.ts";

const token = "11111111-1111-4111-8111-111111111111";
const operationKey = "linka:operation:appointment-payment:visit-1";
const initial = () => {
  const data = new FormData();
  for (const [key, value] of Object.entries({ appointment_id: "visit-1", patient_id: "patient-1", amount: "200.00", discount: "0.00", payment_method: "visa", external_reference: "test", pulse_mode: "none", expected_review: "snapshot" })) data.set(key, value);
  return data;
};

test("exact recovery preserves the original amount, method and operation identity despite editing the current form", () => {
  const data = initial();
  const intent = captureFinancialIntent("checkout", data, token, operationKey);
  data.set("amount", "300.00");
  data.set("payment_method", "cash");
  const restored = parseFinancialIntent(JSON.stringify(intent), "visit-1");
  assert.ok(restored);
  const replay = financialIntentData(restored, true);
  assert.equal(replay.get("amount"), "200.00");
  assert.equal(replay.get("payment_method"), "visa");
  assert.equal(replay.get("operation_token"), token);
  assert.equal(replay.get("replay_uncertain"), "true");
  assert.equal(replay.get("expected_review"), "snapshot");
  assert.equal(parseFinancialIntent(JSON.stringify(intent), "other-visit"), null);
  assert.equal(parseFinancialIntent(JSON.stringify({ ...intent, token: "invalid" }), "visit-1"), null);
});

test("refund replay preserves original transaction, amount and reason", () => {
  const data = initial();
  data.set("payment_transaction_id", "txn-1");
  data.set("reason", "synthetic test");
  const intent = captureFinancialIntent("refund", data, token, "linka:operation:appointment-refund:txn-1");
  const restored = parseFinancialIntent(JSON.stringify(intent), "visit-1");
  assert.ok(restored);
  const replay = financialIntentData(restored, true);
  assert.equal(replay.get("payment_transaction_id"), "txn-1");
  assert.equal(replay.get("reason"), "synthetic test");
  assert.equal(replay.get("expected_review"), "snapshot");
  assert.equal(replay.get("operation_token"), token);
});

test("checkout preview requires explicit method, allows partial completion and correct zero-charge completion", () => {
  assert.equal(checkoutPreview(10000, 0, 0, 5000, true, ""), null);
  assert.deepEqual(checkoutPreview(10000, 0, 0, 5000, true, "visa"), { balance: 10000, remaining: 5000, amount: 5000 });
  assert.deepEqual(checkoutPreview(10000, 0, 10000, 0, true, ""), { balance: 0, remaining: 0, amount: 0 });
  assert.equal(checkoutPreview(10000, 0, 0, 0, true, ""), null);
  assert.equal(checkoutPreview(10000, 0, 10000, 0, false, ""), null);
  assert.equal(checkoutPreview(10000, 2000, 9000, 0, true, ""), null);
  assert.equal(checkoutPreview(10000, 0, 0, 10001, true, "cash"), null);
  assert.equal(parseCheckoutMinor("12,34"), 1234);
  for (const bad of ["", "-1", "1.234", "Infinity", "99999999999999999999"]) assert.equal(parseCheckoutMinor(bad), null);
});

test("freshness key changes with a payment, discount, eligibility, or service change", () => {
  const p = { currency: "EGP", subtotal_minor: 10000, discount_minor: 0, price_minor: 10000, balance_minor: 10000, gross_paid_minor: 0, refunded_minor: 0, net_paid_minor: 0, transactions: [] };
  const d = { appointment: { id: "visit-1", status: "confirmed", service_id: "service-a" }, allowed_actions: ["complete"] };
  const key = checkoutReviewKey(p, d);
  assert.notEqual(key, checkoutReviewKey({ ...p, discount_minor: 1 }, d));
  assert.notEqual(key, checkoutReviewKey({ ...p, balance_minor: 9000 }, d));
  assert.notEqual(key, checkoutReviewKey(p, { ...d, allowed_actions: [] }));
  assert.notEqual(key, checkoutReviewKey(p, { ...d, appointment: { ...d.appointment, service_id: "service-b" } }));
});

test("patient phone lookup selects only one exact identity and distinguishes lookup failure from new patient", async () => {
  const { classifyPhoneLookup, phoneSearchVariants } = await import("../src/app/(dashboard)/appointments/patient-phone-lookup.ts");
  const a = { id: "a", first_name: "Test", phone: "+201500000001" };
  const b = { id: "b", first_name: "Test 2", phone: "01500000001" };
  const near = { id: "c", first_name: "01500000001", phone: "01500000002" };
  assert.equal(classifyPhoneLookup("01500000001", [[a, near], [a]]).patient.id, "a");
  assert.equal(classifyPhoneLookup("01500000001", [[a, b]]).state, "ambiguous");
  assert.equal(classifyPhoneLookup("01500000001", [[near]]).state, "new");
  assert.equal(classifyPhoneLookup("01500000001", null).state, "unavailable");
  assert.equal(classifyPhoneLookup("01500000001", [Array(100).fill(near)]).state, "unavailable");
  assert.equal(classifyPhoneLookup("015", []).state, "invalid");
  assert.ok(phoneSearchVariants("01500000001").includes("+201500000001"));
});


// Exercise the real server action with controlled HTTP outcomes; no database or
// production calls. PostgreSQL regression jobs separately exercise the backend.
test("server actions recheck freshness on initial and uncertain checkout/refund, preserve identity and never POST stale intents", async () => {
  const { readFileSync } = await import("node:fs");
  const { createRequire } = await import("node:module");
  const require = createRequire(import.meta.url);
  const ts = require("typescript");
  const { operationIdempotencyKey } = await import("../src/lib/tia/operation-idempotency.ts");
  const intentHelpers = await import("../src/app/(dashboard)/appointments/[appointmentId]/financial-intent.ts");
  const src = readFileSync(new URL("../src/app/(dashboard)/appointments/[appointmentId]/actions.ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const p = { can_refund: true, currency: "EGP", subtotal_minor: 50000, discount_minor: 0, price_minor: 50000, balance_minor: 50000, gross_paid_minor: 0, refunded_minor: 0, net_paid_minor: 0, transactions: [] };
  const d = { appointment: { id: "visit-1", status: "confirmed", service_id: "service-a", updated_at: "1" }, allowed_actions: ["complete"] };
  let payments = p;
  let detail = d;
  let fail = "";
  const posts = [];
  class TiaApiError extends Error { constructor(status) { super("definite rejection"); this.status = status; this.technicalMessage = ""; } }
  const api = async (path, opts) => {
    if (opts?.method === "POST") {
      posts.push({ path, body: JSON.parse(opts.body), key: opts.headers["Idempotency-Key"] });
      if (fail === "transport") throw Error("network");
      if (fail === "rejected") throw new TiaApiError(409);
      return {};
    }
    if (fail === "read") throw Error("read failed");
    if (path.endsWith("/operations")) return detail;
    return payments;
  };
  const mocks = {
    "next/cache": { revalidatePath() {} },
    "next/navigation": { redirect() { throw Error("unexpected redirect"); } },
    "@/lib/tia/api": { TiaApiError, tiaRequest: api },
    "./financial-intent": intentHelpers,
    "@/lib/tia/operation-idempotency": { operationIdempotencyKey },
  };
  const mod = { exports: {} };
  new Function("require", "module", "exports", compiled)((key) => {
    if (!(key in mocks)) throw Error("Unexpected import: " + key);
    return mocks[key];
  }, mod, mod.exports);
  const { recordAppointmentPayment, refundAppointmentPayment } = mod.exports;
  const data = initial();
  data.set("operation_token", token);
  data.set("expected_review", checkoutReviewKey(p, d));
  fail = "transport";
  assert.equal((await recordAppointmentPayment(data)).status, "uncertain");
  assert.equal(posts.length, 1);
  const first = posts[0];
  data.set("replay_uncertain", "true");
  payments = { ...p, balance_minor: 40000, net_paid_minor: 10000 };
  assert.equal((await recordAppointmentPayment(data)).status, "uncertain");
  assert.equal(posts.length, 1, "stale retry must never POST");
  data.delete("replay_uncertain");
  assert.equal((await recordAppointmentPayment(data)).status, "rejected");
  assert.equal(posts.length, 1, "stale first attempt must never POST");
  data.set("replay_uncertain", "true");
  payments = p;
  fail = "read";
  assert.equal((await recordAppointmentPayment(data)).status, "uncertain");
  assert.equal(posts.length, 1);
  fail = "";
  assert.equal((await recordAppointmentPayment(data)).status, "success");
  assert.deepEqual(posts[1], first);
  data.delete("replay_uncertain");
  fail = "rejected";
  assert.equal((await recordAppointmentPayment(data)).status, "rejected");
  data.set("payment_transaction_id", "txn-1");
  data.set("reason", "synthetic");
  data.set("replay_uncertain", "true");
  const count = posts.length;
  payments = { ...p, can_refund: false };
  assert.equal((await refundAppointmentPayment(data)).status, "uncertain");
  assert.equal(posts.length, count, "refund permission change blocks replay");
  payments = p;
  detail = { ...d, appointment: { ...d.appointment, updated_at: "2" } };
  assert.equal((await refundAppointmentPayment(data)).status, "uncertain");
  assert.equal(posts.length, count, "refund snapshot change blocks replay");
  detail = d;
  fail = "";
  assert.equal((await refundAppointmentPayment(data)).status, "success");
  assert.equal(posts.at(-1).key, "dashboard-refund:" + token);
  assert.equal(posts.at(-1).body.payment_transaction_id, "txn-1");
});


test("booking lookup searches normalized CRM data, strips unneeded fields, and fails closed on any failed query", async () => {
  const { lookupBookingPatient } = await import("../src/app/(dashboard)/appointments/patient-phone-lookup.ts");
  const paths = [];
  const result = await lookupBookingPatient("01500000001", async (path) => {
    paths.push(path);
    return [{ id: "a", first_name: "Test", last_name: null, phone: "+20 (150) 000-0001", birth_date: "1990-01-01" }];
  });
  assert.equal(result.state, "matched");
  assert.deepEqual(result.patient, { id: "a", first_name: "Test", last_name: null, phone: "+20 (150) 000-0001" });
  assert.ok(paths.every((path) => path.startsWith("/crm/patients?q=")));
  assert.equal((await lookupBookingPatient("01500000001", async () => { throw Error("offline"); })).state, "unavailable");
});
