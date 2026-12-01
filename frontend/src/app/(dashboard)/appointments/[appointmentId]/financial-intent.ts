import type { AppointmentOperationsDetail, AppointmentPaymentSummary } from "@/lib/types";

export type FinancialOutcome = {
  status: "success" | "rejected" | "uncertain" | "unknown";
  message: string;
};
export type FinancialKind = "checkout" | "refund";
export type FinancialIntent = {
  kind: FinancialKind;
  token: string;
  operationKey: string;
  fields: [string, string][];
};

const tokenPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const checkoutFields = [
  "appointment_id", "patient_id", "amount", "discount", "payment_method",
  "external_reference", "pulse_mode", "pulse_pack_offer_id", "expected_review", "financial_review", "reviewed_pulse",
];
const refundFields = ["appointment_id", "patient_id", "payment_transaction_id", "amount", "reason", "refund_method", "expected_review", "financial_review"];

export function captureFinancialIntent(kind: FinancialKind, data: FormData, token: string, operationKey: string): FinancialIntent {
  return {
    kind, token, operationKey,
    fields: (kind === "checkout" ? checkoutFields : refundFields).map((key) => [key, String(data.get(key) ?? "")]),
  };
}

export function parseFinancialIntent(raw: string, appointmentId: string): FinancialIntent | null {
  try {
    const value = JSON.parse(raw) as FinancialIntent;
    if (!value || !["checkout", "refund"].includes(value.kind) || !tokenPattern.test(value.token) || !Array.isArray(value.fields)) return null;
    const expected = value.kind === "checkout" ? checkoutFields : refundFields;
    if (value.fields.length !== expected.length || !value.fields.every((entry, index) =>
      Array.isArray(entry) && entry.length === 2 && entry[0] === expected[index] && typeof entry[1] === "string")) return null;
    const fields = new Map(value.fields);
    if (fields.get("appointment_id") !== appointmentId) return null;
    const key = value.kind === "checkout"
      ? "linka:operation:appointment-payment:" + appointmentId
      : "linka:operation:appointment-refund:" + fields.get("payment_transaction_id");
    if (value.operationKey !== key) return null;
    return value;
  } catch {
    return null;
  }
}

export function financialIntentData(intent: FinancialIntent, replay = false, verifyOnly = false): FormData {
  const data = new FormData();
  for (const [key, value] of intent.fields) data.set(key, value);
  data.set("operation_token", intent.token);
  if (replay) data.set("replay_uncertain", "true");
  if (verifyOnly) data.set("verify_only", "true");
  return data;
}

// A UI freshness check, not a substitute for the backend's transaction validation.
export function checkoutReviewKey(payments: AppointmentPaymentSummary, detail: AppointmentOperationsDetail): string {
  const appointment = detail.appointment;
  return JSON.stringify([
    appointment.id, appointment.status, appointment.start_at, appointment.updated_at, appointment.branch_id, appointment.service_id,
    appointment.doctor_id, appointment.laser_device_key, appointment.laser_pulses_used,
    detail.allowed_actions.includes("complete"), payments.can_refund, payments.currency, payments.billing_context,
    payments.subtotal_minor, payments.discount_minor, payments.price_minor, payments.balance_minor,
    payments.gross_paid_minor, payments.refunded_minor, payments.net_paid_minor,
    payments.service_price_minor, payments.products_total_minor, payments.additional_services_total_minor,
    payments.package_sales_total_minor, payments.pulse_pack_sales_total_minor, payments.pulse_overage_total_minor,
    payments.transactions.map((transaction) => [transaction.id, transaction.refundable_minor]).sort((a, b) => String(a[0]).localeCompare(String(b[0]))),
  ]);
}

export function parseCheckoutMinor(value: string): number | null {
  const normalized = value.trim().replace(",", ".");
  if (!/^\d+(?:\.\d{0,2})?$/.test(normalized)) return null;
  const [whole, fraction = ""] = normalized.split(".");
  const minor = Number(whole) * 100 + Number((fraction + "00").slice(0, 2));
  return Number.isSafeInteger(minor) ? minor : null;
}

export function checkoutPreview(subtotal: number, discount: number | null, paid: number, amount: number | null, completesVisit: boolean, paymentMethod: string) {
  if (discount === null || amount === null || discount > subtotal || subtotal - discount < paid) return null;
  const balance = subtotal - discount - paid;
  if (amount > balance || (amount === 0 && (!completesVisit || balance > 0))) return null;
  if (amount > 0 && !["cash", "visa", "instapay"].includes(paymentMethod)) return null;
  return { balance, remaining: balance - amount, amount };
}
