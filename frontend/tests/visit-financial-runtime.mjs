// Test-only: execute actual frontend server actions against the isolated
// FastAPI/PG17 fixture. Next revalidation and HTTP transport are adapters;
// the application mutation code, idempotency helpers and backend are real.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { randomUUID } from "node:crypto";

const [origin, appointmentId, scenario, method = "cash"] = process.argv.slice(2);
const extras = JSON.parse(process.argv[6] || "{}");
let lastResponse;
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
assert.match(appointmentId, /^[0-9a-f-]{36}$/);
const actionsDir = new URL("../src/app/(dashboard)/appointments/[appointmentId]/", import.meta.url);
const urlFor = (path) => new URL(path, actionsDir).href;
const helper = urlFor("financial-intent.ts");
const operation = new URL("../src/lib/tia/operation-idempotency.ts", import.meta.url).href;
const dataModule = (source) => "data:text/javascript," + encodeURIComponent(source);
const apiModule = dataModule("export const tiaRequest = (...args) => globalThis.__visitApi(...args); export const TiaApiError = globalThis.__VisitApiError;");
const modules = new Map([
  ["next/cache", dataModule("export const revalidatePath = () => {};")],
  ["next/navigation", dataModule("export const redirect = (path) => { throw Error('REDIRECT:' + path); }; export const unstable_rethrow = (error) => { if (error instanceof Error && error.message.startsWith('REDIRECT:')) throw error; };")],
  ["@/lib/tia/api", apiModule],
  ["@/lib/tia/operation-idempotency", operation],
  ["./financial-intent", helper],
  ["./patient-phone-lookup", new URL("../src/app/(dashboard)/appointments/patient-phone-lookup.ts", import.meta.url).href],
]);
registerHooks({
  resolve(specifier, context, nextResolve) {
    return modules.has(specifier) ? { url: modules.get(specifier), shortCircuit: true } : nextResolve(specifier, context);
  },
});

let fault = "";
const posts = [];
class TestApiError extends Error {
  constructor(status, detail) {
    super(String(detail));
    this.status = status;
    this.technicalMessage = JSON.stringify(detail);
  }
}
globalThis.__VisitApiError = TestApiError;
globalThis.__visitApi = async (path, opts = {}) => {
  if (opts.method === "POST" && !path.endsWith("/recovery")) posts.push({ path, key: opts.headers?.["Idempotency-Key"], body: JSON.parse(opts.body || "{}") });
  assert.ok(path === "/booking/appointments/" + appointmentId + "/operations" || path.startsWith("/payments/appointments/" + appointmentId) || (scenario === "phone" && path.startsWith("/crm/patients?q=")) || (scenario === "commerce" && ["/inventory/appointments/" + appointmentId + "/products", "/booking/appointments/" + appointmentId + "/additional-services"].includes(path)) || (scenario === "booking" && (path.startsWith("/booking/availability?") || path === "/booking/appointments" || path === "/booking/appointments/quick" || /^\/booking\/appointments\/[0-9a-f-]{36}\/reschedule$/.test(path))));
  if (opts.method === "POST" && !path.endsWith("/recovery")) {
    if (fault === "before") { fault = ""; throw Error("simulated loss before HTTP dispatch"); }
  }
  const response = await fetch(origin + path, { ...opts, headers: { "Content-Type": "application/json", ...opts.headers } });
  const body = await response.json();
  if (!response.ok) throw new TestApiError(response.status, body.detail);
  if (opts.method === "POST" && !path.endsWith("/recovery") && fault === "after") { fault = ""; throw Error("simulated loss after actual API commit"); }
  if (opts.method === "POST") lastResponse = body;
  return body;
};
const { checkoutReviewKey } = await import(helper);
const { recordAppointmentPayment, refundAppointmentPayment } = await import(urlFor("actions.ts"));
const api = globalThis.__visitApi;
const paymentPath = "/payments/appointments/" + appointmentId;
async function current() {
  const [payments, detail] = await Promise.all([api(paymentPath), api("/booking/appointments/" + appointmentId + "/operations")]);
  return { payments, detail, review: checkoutReviewKey(payments, detail) };
}
async function form(amount, type = method) {
  const { payments, review } = await current();
  const f = new FormData();
  for (const [key, value] of Object.entries({ appointment_id: appointmentId, patient_id: payments.patient_id, amount, discount: (payments.discount_minor / 100).toFixed(2), payment_method: type, pulse_mode: "none", expected_review: review, financial_review: payments.financial_review, operation_token: randomUUID() })) f.set(key, value);
  return f;
}
async function refundForm(amount, transactionId) {
  const f = await form(amount);
  f.set("payment_transaction_id", transactionId);
  f.set("reason", "Synthetic isolated refund");
  return f;
}
async function expectStatus(action, f, status) {
  const outcome = await action(f);
  assert.equal(outcome.status, status, JSON.stringify(outcome));
}
if (scenario === "standard") {
  const first = await form("100.00");
  fault = "before";
  await expectStatus(recordAppointmentPayment, first, "uncertain");
  first.set("replay_uncertain", "true");
  first.set("verify_only", "true");
  await expectStatus(recordAppointmentPayment, first, "unknown");
  assert.equal(posts.length, 1);
  first.delete("verify_only");
  await expectStatus(recordAppointmentPayment, first, "success");
  assert.deepEqual(posts[0], posts[1]);
  let s = await current();
  assert.equal(s.payments.net_paid_minor, 10000);
  assert.equal(s.detail.appointment.status, "completed");
  const transaction = s.payments.transactions.find((t) => t.transaction_type === "payment");
  assert.equal(transaction.payment_method, method);
  await expectStatus(recordAppointmentPayment, await form("400.00"), "success");
  s = await current();
  assert.equal(s.payments.balance_minor, 0);
  await expectStatus(refundAppointmentPayment, await refundForm("10.00", transaction.id), "success");
  await expectStatus(refundAppointmentPayment, await refundForm("90.00", transaction.id), "success");
  s = await current();
  assert.equal(s.payments.net_paid_minor, 40000);
  assert.equal(s.payments.refunded_minor, 10000);
} else if (scenario === "lost_after") {
  const f = await form("100.00");
  fault = "after";
  await expectStatus(recordAppointmentPayment, f, "uncertain");
  assert.equal((await current()).payments.net_paid_minor, 10000);
  f.set("replay_uncertain", "true");
  f.set("verify_only", "true");
  await expectStatus(recordAppointmentPayment, f, "success");
  assert.equal(posts.length, 1, "committed recovery must not dispatch a retry");
  f.set("amount", "101.00");
  await expectStatus(recordAppointmentPayment, f, "uncertain");
  assert.equal(posts.length, 1);
} else if (scenario === "stale") {
  const f = await form("100.00");
  await expectStatus(recordAppointmentPayment, await form("50.00"), "success");
  await expectStatus(recordAppointmentPayment, f, "rejected");
  f.set("replay_uncertain", "true");
  f.set("verify_only", "true");
  await expectStatus(recordAppointmentPayment, f, "unknown");
  assert.equal(posts.length, 1);
  f.delete("verify_only");
  await expectStatus(recordAppointmentPayment, f, "rejected");
  assert.equal(posts.length, 2, "backend must reject stale protected mutation");
  assert.equal((await current()).payments.net_paid_minor, 5000);
} else if (scenario === "package") {
  const f = await form("0.00");
  fault = "after";
  await expectStatus(recordAppointmentPayment, f, "uncertain");
  f.set("replay_uncertain", "true"); f.set("verify_only", "true");
  await expectStatus(recordAppointmentPayment, f, "success");
  assert.equal(posts.length, 1);
  const s = await current();
  assert.equal(s.detail.appointment.status, "completed");
  assert.equal(s.payments.transactions.length, 0);
} else if (scenario === "refund_lost") {
  await expectStatus(recordAppointmentPayment, await form("100.00"), "success");
  const txn = (await current()).payments.transactions[0];
  const f = await refundForm("30.00", txn.id);
  fault = "after";
  await expectStatus(refundAppointmentPayment, f, "uncertain");
  f.set("replay_uncertain", "true"); f.set("verify_only", "true");
  await expectStatus(refundAppointmentPayment, f, "success");
  assert.equal(posts.length, 2);
  f.set("reason", "different reason");
  await expectStatus(refundAppointmentPayment, f, "uncertain");
  assert.equal(posts.length, 2);
} else if (scenario === "pulse") {
  const f = await form("40.00");
  f.set("pulse_mode", "overage");
  f.set("reviewed_pulse", JSON.stringify({ deficit_pulses: 40, subtotal_minor: 4000, overage_price_minor: 100 }));
  const wrong = new FormData();
  for (const [k,v] of f.entries()) wrong.set(k,v);
  wrong.set("reviewed_pulse", JSON.stringify({ deficit_pulses: 41, subtotal_minor: 4100, overage_price_minor: 100 }));
  await expectStatus(recordAppointmentPayment, wrong, "rejected");
  assert.equal((await current()).payments.net_paid_minor, 0);
  fault = "after";
  await expectStatus(recordAppointmentPayment, f, "uncertain");
  f.set("replay_uncertain", "true"); f.set("verify_only", "true");
  await expectStatus(recordAppointmentPayment, f, "success");
  assert.equal((await current()).payments.net_paid_minor, 4000);
} else if (scenario === "future") {
  await expectStatus(recordAppointmentPayment, await form("100.00"), "success");
  const s = await current();
  assert.equal(s.detail.appointment.status, "completed");
  assert.equal(s.payments.net_paid_minor, 10000);
} else if (scenario === "reception") {
  await expectStatus(recordAppointmentPayment, await form("100.00"), "success");
  const s = await current();
  assert.equal(s.payments.can_refund, false);
  const count = posts.length;
  await expectStatus(refundAppointmentPayment, await refundForm("10.00", s.payments.transactions[0].id), "rejected");
  assert.equal(posts.length, count);
} else if (scenario === "phone") {
  const { lookupBookingPatient } = await import(new URL("../src/app/(dashboard)/appointments/patient-phone-lookup.ts", import.meta.url).href);
  const unique = await lookupBookingPatient("01500000001", api);
  assert.equal(unique.state, "matched");
  assert.equal(unique.patient.first_name, "Formatted Synthetic");
  assert.equal((await lookupBookingPatient("01000000002", api)).state, "ambiguous");
  assert.equal((await lookupBookingPatient("01100000003", api)).state, "new");
  assert.equal((await lookupBookingPatient("01500000001", async () => { throw Error("offline"); })).state, "unavailable");
  const { createManualAppointment } = await import(new URL("../src/app/(dashboard)/appointments/actions.ts", import.meta.url).href);
  const f = new FormData();
  f.set("customer_mode", "new");
  f.set("first_name", "Duplicate synthetic attempt");
  f.set("phone", "01500000001");
  const rejected = await createManualAppointment({ ok: false, message: "" }, f);
  assert.equal(rejected.ok, false);
  assert.equal(posts.length, 0, "duplicate patient must not reach POST");
} else if (scenario === "booking") {
  const { createManualAppointment, getManualAppointmentAvailability } = await import(new URL("../src/app/(dashboard)/appointments/actions.ts", import.meta.url).href);
  const { rescheduleAppointment } = await import(urlFor("actions.ts"));
  const input = {branchId: extras.branch_id, serviceId: extras.service_id, date: extras.date, laserDeviceKey: "candela"};
  const availability = await getManualAppointmentAvailability(input);
  assert.equal(availability.ok, true, JSON.stringify(availability));
  const slots = availability.slots.filter(s => s.doctor_id === extras.doctor_id);
  assert.ok(slots.length > 4);
  const initial = slots[0];
  function bookingForm(mode) {
    const f = new FormData();
    for (const [k, v] of Object.entries({customer_mode:"existing", patient_id:extras.patient_id, branch_id:extras.branch_id, doctor_id:extras.doctor_id, service_id:extras.service_id, laser_device_key:"candela", start_at:initial.start_at, clinic_timezone:availability.timezone, booking_mode:mode, operation_token:randomUUID()})) f.set(k,v);
    return f;
  }
  const previous = {ok:false,message:""};
  let result = await createManualAppointment(previous, bookingForm("standard"));
  assert.equal(result.ok, true, JSON.stringify(result));
  const old = lastResponse.id;
  assert.equal((await createManualAppointment(previous, bookingForm("standard"))).ok, false);
  result = await createManualAppointment(previous, bookingForm("quick"));
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.equal(lastResponse.is_quick_booking, true);
  const move = new FormData();
  move.set("appointment_id",old);
  move.set("start_at",slots[4].start_at);
  await assert.rejects(rescheduleAppointment(move), /REDIRECT:\/appointments\//);
  assert.equal(lastResponse.rescheduled_from_appointment_id,old);
} else if (scenario === "commerce") {
  const { addAppointmentProduct, addAppointmentAdditionalService } = await import(urlFor("actions.ts"));
  const stale = await form("100.00");
  const product = new FormData();
  for (const [k,v] of Object.entries({appointment_id:appointmentId,patient_id:extras.patient_id,product_id:extras.product_id,unit_price:"10.00",quantity:"2"})) product.set(k,v);
  await addAppointmentProduct(product);
  const service = new FormData();
  for (const [k,v] of Object.entries({appointment_id:appointmentId,patient_id:extras.patient_id,service_id:extras.face_id,laser_device_key:"candela",pulse_mode:"none",operation_token:randomUUID()})) service.set(k,v);
  await addAppointmentAdditionalService(service);
  assert.equal((await current()).payments.subtotal_minor,72000);
  stale.set("replay_uncertain","true");
  await expectStatus(recordAppointmentPayment,stale,"rejected");
  assert.equal((await current()).payments.net_paid_minor,0);
  await expectStatus(recordAppointmentPayment,await form("720.00"),"success");
  assert.equal((await current()).payments.balance_minor,0);
} else if (scenario === "denied") {
  await expectStatus(recordAppointmentPayment, await form("100.00"), "rejected");
  assert.equal((await current()).payments.net_paid_minor, 0);
} else {
  throw Error("unknown scenario");
}
console.log("VISIT_SERVER_ACTION_REAL_API_PASS " + scenario + " " + method);
