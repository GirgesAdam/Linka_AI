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
