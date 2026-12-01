"use client";

import { useState } from "react";

import { CircleDollarSign, Zap } from "lucide-react";

import { PendingSubmitButton } from "@/components/idempotent-mutation-form";
import { FinancialMutationForm } from "./financial-operation-form";
import { checkoutPreview, parseCheckoutMinor } from "./financial-intent";
import { formatMoney } from "@/lib/format";
import type { PulsePackOffer } from "@/lib/types";

import { recordAppointmentPayment } from "./actions";

function major(minor: number) {
  return (minor / 100).toFixed(2);
}

function parseMinor(value: string) {
  const normalized = value.trim().replace(",", ".");
  if (!/^\d+(?:\.\d{0,2})?$/.test(normalized)) return 0;
  const [whole, fraction = ""] = normalized.split(".");
  return Number(whole || "0") * 100 + Number((fraction + "00").slice(0, 2));
}

type BillingChoice = "standard" | "pulse_balance" | "pulse_pack" | "pulse_overage" | "pulse_pending";

type PulseCheckout = {
  lockedToPulse: boolean;
  deviceName: string;
  pulsesUsed: number;
  availableBalance: number;
  deficitPulses: number;
  overagePriceMinor: number | null;
  overageCurrency: string;
  offers: PulsePackOffer[];
  canSwitchToPulse: boolean;
};

export function AppointmentPaymentForm({
  appointmentId,
  patientId,
  currency,
  subtotalMinor,
  servicePriceMinor,
  discountMinor,
  netPaidMinor,
  balanceMinor,
  pulseCheckout,
  completesVisit,
  alreadyCompleted,
  expectedReview,
  financialReview,
  recoveryScope,
}: {
  appointmentId: string;
  patientId: string;
  currency: string;
  subtotalMinor: number;
  servicePriceMinor: number;
  discountMinor: number;
  netPaidMinor: number;
  balanceMinor: number;
  pulseCheckout?: PulseCheckout | null;
  completesVisit: boolean;
  alreadyCompleted: boolean;
  expectedReview: string;
  financialReview: string;
  recoveryScope: string;
}) {
  const [discount, setDiscount] = useState(major(discountMinor));
  const [amount, setAmount] = useState(major(balanceMinor));
  const [billingChoice, setBillingChoice] = useState<BillingChoice>(
    pulseCheckout?.lockedToPulse ? "pulse_pending" : "standard",
  );
  const [selectedOfferId, setSelectedOfferId] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("");
  const [reviewed, setReviewed] = useState("");

  function subtotalFor(choice: BillingChoice, offerId = selectedOfferId) {
    if (!pulseCheckout || choice === "standard" || choice === "pulse_pending") {
      return subtotalMinor;
    }
    const pulseBase = pulseCheckout.lockedToPulse
      ? subtotalMinor
      : Math.max(subtotalMinor - servicePriceMinor, 0);
    if (choice === "pulse_pack") {
      const offer = pulseCheckout.offers.find((item) => item.id === offerId);
      return pulseBase + (offer?.price_minor ?? 0);
    }
    if (choice === "pulse_overage") {
      return pulseBase + pulseCheckout.deficitPulses * (pulseCheckout.overagePriceMinor ?? 0);
    }
    return pulseBase;
  }

  function resetAmount(choice: BillingChoice, offerId = selectedOfferId, nextDiscount = discount) {
    const subtotal = subtotalFor(choice, offerId);
    const requestedDiscount = parseMinor(nextDiscount);
    const discountValue = requestedDiscount;
    const nextBalance = Math.max(subtotal - discountValue - netPaidMinor, 0);
    setAmount(major(nextBalance));
  }

  function updateDiscount(value: string) {
    setDiscount(value);
    resetAmount(billingChoice, selectedOfferId, value);
  }

  function chooseBilling(choice: BillingChoice) {
    setBillingChoice(choice);
    resetAmount(choice);
  }

  function chooseOffer(offerId: string) {
    setSelectedOfferId(offerId);
    if (billingChoice === "pulse_pack") resetAmount("pulse_pack", offerId);
  }

  const pulseMode =
    billingChoice === "pulse_balance"
      ? "use_balance"
      : billingChoice === "pulse_pack"
        ? "purchase_pack"
        : billingChoice === "pulse_overage"
          ? "overage"
          : "none";
  const pulseSelectionRequired =
    Boolean(pulseCheckout?.lockedToPulse) && billingChoice === "pulse_pending";
  const packSelectionRequired =
    billingChoice === "pulse_pack" && !selectedOfferId;
  const coveredFromBalance = pulseCheckout
    ? Math.max(pulseCheckout.pulsesUsed - pulseCheckout.deficitPulses, 0)
    : 0;

  const amountMinor = parseCheckoutMinor(amount);
  const requestedDiscount = parseCheckoutMinor(discount);
  const preview = checkoutPreview(subtotalFor(billingChoice), requestedDiscount, netPaidMinor, amountMinor, completesVisit, paymentMethod);
  const complex = billingChoice !== "standard" || requestedDiscount !== discountMinor;
  const reviewSignature = JSON.stringify([expectedReview, billingChoice, selectedOfferId, amount, discount, paymentMethod]);
  const canSubmit = Boolean(financialReview && preview && !pulseSelectionRequired && !packSelectionRequired && (!complex || reviewed === reviewSignature));
  const actionLabel = completesVisit ? (amountMinor === 0 ? "إتمام الزيارة دون دفعة جديدة" : "تحصيل وإتمام الزيارة") : alreadyCompleted ? "تحصيل دفعة إضافية" : "تحصيل دفعة مقدمة";
  const methodLabel = ({ cash: "Cash", visa: "Visa", instapay: "InstaPay" } as Record<string, string>)[paymentMethod];
  return (
    <FinancialMutationForm
      action={recordAppointmentPayment}
      kind="checkout"
      canSubmit={canSubmit}
      appointmentId={appointmentId}
      recoveryScope={recoveryScope}
      storageKey={`linka:operation:appointment-payment:${appointmentId}`}
      className="min-w-0 space-y-2 border-t border-[var(--border)] pt-2"
    >
      <input type="hidden" name="expected_review" value={expectedReview} />
      <input type="hidden" name="financial_review" value={financialReview} />
      <input type="hidden" name="appointment_id" value={appointmentId} />
      <input type="hidden" name="patient_id" value={patientId} />
      <input type="hidden" name="pulse_mode" value={pulseMode} />
      <input type="hidden" name="pulse_pack_offer_id" value={billingChoice === "pulse_pack" ? selectedOfferId : ""} />
      <input type="hidden" name="reviewed_pulse" value={pulseMode !== "none" && pulseCheckout ? JSON.stringify({
        deficit_pulses: pulseCheckout.deficitPulses,
        subtotal_minor: subtotalFor(billingChoice),
        offer_pulses: billingChoice === "pulse_pack" ? pulseCheckout.offers.find(o => o.id === selectedOfferId)?.pulses_count ?? null : null,
        offer_price_minor: billingChoice === "pulse_pack" ? pulseCheckout.offers.find(o => o.id === selectedOfferId)?.price_minor ?? null : null,
        overage_price_minor: billingChoice === "pulse_overage" ? pulseCheckout.overagePriceMinor : null,
      }) : ""} />

      {pulseCheckout && (
        <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-4">
          <div className="flex items-center gap-2 text-sm font-black text-slate-900">
            <Zap size={16} /> طريقة حساب جلسة الليزر
          </div>
          <div className="mt-2 grid gap-2 text-xs text-slate-900 sm:grid-cols-3">
            <div className="rounded-lg bg-white p-2">
              <span className="text-[var(--muted)]">الاستهلاك</span>
              <b className="mt-1 block">{pulseCheckout.pulsesUsed.toLocaleString("ar-EG")} Pulse</b>
            </div>
            <div className="rounded-lg bg-white p-2">
              <span className="text-[var(--muted)]">المتاح من الرصيد</span>
              <b className="mt-1 block">{pulseCheckout.availableBalance.toLocaleString("ar-EG")} Pulse</b>
            </div>
            <div className="rounded-lg bg-white p-2">
              <span className="text-[var(--muted)]">غير مغطى</span>
              <b className="mt-1 block">{pulseCheckout.deficitPulses.toLocaleString("ar-EG")} Pulse</b>
            </div>
          </div>

          {!pulseCheckout.lockedToPulse && (
            <label className="mt-3 flex cursor-pointer items-start gap-2 rounded-lg bg-white p-3 text-sm">
              <input
                type="radio"
                name="billing_choice"
                checked={billingChoice === "standard"}
                onChange={() => chooseBilling("standard")}
              />
              <span>
                <b className="block">سعر الجلسة العادي</b>
                <span className="text-xs text-[var(--muted)]">الخدمة الأساسية تفضل محسوبة بسعرها المعتاد.</span>
              </span>
            </label>
          )}

          {!pulseCheckout.canSwitchToPulse && !pulseCheckout.lockedToPulse ? (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
              فيه دفعة مسجلة بالفعل على سعر الجلسة العادي. اعمل الاسترداد أو التصحيح الأول قبل تحويل الجلسة إلى Pulses.
            </div>
          ) : (
            <div className="mt-3 grid gap-2">
              {pulseCheckout.deficitPulses === 0 && (
                <label className="flex cursor-pointer items-start gap-2 rounded-lg bg-white p-3 text-sm">
                  <input
                    type="radio"
                    name="billing_choice"
                    checked={billingChoice === "pulse_balance"}
                    onChange={() => chooseBilling("pulse_balance")}
                  />
                  <span>
                    <b className="block">الحساب من رصيد الـPulses</b>
                    <span className="text-xs text-[var(--muted)]">
                      يخصم {pulseCheckout.pulsesUsed.toLocaleString("ar-EG")} Pulse، وسعر الخدمة الأساسية لا يُحسب مرة ثانية.
                    </span>
                  </span>
                </label>
              )}

              {pulseCheckout.offers.length > 0 && (
                <div className="rounded-lg bg-white p-3">
                  <label className="flex cursor-pointer items-start gap-2 text-sm">
                    <input
                      type="radio"
                      name="billing_choice"
                      checked={billingChoice === "pulse_pack"}
                      onChange={() => chooseBilling("pulse_pack")}
                    />
                    <span>
                      <b className="block">شراء باقة Pulses</b>
                      <span className="text-xs text-[var(--muted)]">
                        يتم استخدام الرصيد القديم أولًا، ثم يُخصم المتبقي من الباقة الجديدة ويظل الباقي للجلسات القادمة.
                      </span>
                    </span>
                  </label>
                  {billingChoice === "pulse_pack" && (
                    <select
                      value={selectedOfferId}
                      onChange={(event) => chooseOffer(event.target.value)}
                      className="form-control mt-3 h-10 min-h-10"
                      required
                    >
                      <option value="">اختار الباقة</option>
                      {pulseCheckout.offers.map((offer) => (
                        <option key={offer.id} value={offer.id}>
                          {offer.pulses_count.toLocaleString("ar-EG")} Pulse · {formatMoney(offer.price_minor, offer.currency)}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              )}

              {pulseCheckout.deficitPulses > 0 && (
                <label className={"flex items-start gap-2 rounded-lg bg-white p-3 text-sm " + (pulseCheckout.overagePriceMinor ? "cursor-pointer" : "opacity-70")}>
                  <input
                    type="radio"
                    name="billing_choice"
                    checked={billingChoice === "pulse_overage"}
                    disabled={!pulseCheckout.overagePriceMinor}
                    onChange={() => chooseBilling("pulse_overage")}
                  />
                  <span>
                    <b className="block">دفع الـPulses غير المغطاة</b>
                    <span className="text-xs text-[var(--muted)]">
                      {coveredFromBalance > 0
                        ? "يُخصم " + coveredFromBalance.toLocaleString("ar-EG") + " Pulse من الرصيد أولًا، ثم "
                        : ""}
                      {pulseCheckout.overagePriceMinor
                        ? pulseCheckout.deficitPulses.toLocaleString("ar-EG") + " Pulse × " + formatMoney(pulseCheckout.overagePriceMinor, pulseCheckout.overageCurrency) + "."
                        : "سعر الـPulse الإضافية غير محدد لجهاز " + pulseCheckout.deviceName + "."}
                    </span>
                  </span>
                </label>
              )}
            </div>
          )}

          <div className="mt-3 text-[11px] leading-5 text-[var(--accent-strong)]">
            عند اختيار الحساب بالـPulses، سعر الخدمة الأساسية يُلغى من الحساب. المنتجات والخدمات الإضافية تظل محسوبة بشكل طبيعي.
          </div>
        </div>
      )}

      <div className="space-y-2">
        <div className="flex items-center justify-between gap-3">
          <label htmlFor="visit-amount" className="text-sm font-bold">المبلغ المحصل ({currency})</label>
          <button type="button" className="min-h-10 rounded-lg px-2 text-sm font-bold text-[var(--accent-strong)]" onClick={() => resetAmount(billingChoice)}>كامل المتبقي</button>
        </div>
        <input id="visit-amount" name="amount" inputMode="decimal" required value={amount} onChange={(event) => { setReviewed(""); setAmount(event.target.value); }} className="form-control min-h-11 text-lg font-bold" />
        {(discountMinor > 0 || requestedDiscount !== discountMinor) ? (
          <label className="block text-sm font-bold">الخصم ({currency})
            <input name="discount" inputMode="decimal" required value={discount} onChange={(event) => { setReviewed(""); updateDiscount(event.target.value); }} className="form-control mt-1 min-h-11" />
          </label>
        ) : (
          <details className="rounded-lg border border-[var(--border)] px-3 py-2">
            <summary className="cursor-pointer text-sm font-bold">إضافة خصم</summary>
            <label className="mt-2 block text-sm">الخصم ({currency})
              <input name="discount" inputMode="decimal" required value={discount} onChange={(event) => { setReviewed(""); updateDiscount(event.target.value); }} className="form-control mt-1 min-h-11" />
            </label>
          </details>
        )}
        {amountMinor !== null && amountMinor > 0 ? (
          <>
            <fieldset className="min-w-0 space-y-2">
              <legend className="text-sm font-bold">طريقة الدفع</legend>
              <div className="grid grid-cols-3 gap-2">
                {["cash", "visa", "instapay"].map((method) => (
                  <label key={method} className={"flex min-h-11 cursor-pointer items-center justify-center gap-1 rounded-lg border px-1 text-sm font-bold " + (method === paymentMethod ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent-strong)]" : "border-[var(--border)]")}>
                    <input type="radio" name="payment_method" value={method} checked={method === paymentMethod} required onChange={() => { setReviewed(""); setPaymentMethod(method); }} />
                    {({ cash: "Cash", visa: "Visa", instapay: "InstaPay" } as Record<string, string>)[method]}
                  </label>
                ))}
              </div>
            </fieldset>
            <details className="rounded-lg border border-[var(--border)] p-3">
              <summary className="cursor-pointer text-sm font-bold">رقم الإيصال أو المرجع (اختياري)</summary>
              <input aria-label="رقم الإيصال أو المرجع" name="external_reference" maxLength={128} onChange={() => setReviewed("")} className="form-control mt-2 min-h-11" />
            </details>
          </>
        ) : (
          <input type="hidden" name="payment_method" value="cash" />
        )}
      </div>

      {preview ? (
        <div className="space-y-1.5 rounded-xl bg-[var(--surface-2)] p-3 text-sm" aria-live="polite">
          <div className="flex justify-between gap-2"><span>سيتم تحصيل</span><b>{formatMoney(preview.amount, currency)}</b></div>
          {preview.amount > 0 && <div className="flex justify-between gap-2"><span>وسيلة الدفع</span><b>{methodLabel}</b></div>}
          <div className="flex justify-between gap-2"><span>المتبقي بعد العملية (تقديري)</span><b>{formatMoney(preview.remaining, currency)}</b></div>
          <p className="border-t border-[var(--border)] pt-2 font-semibold">{completesVisit ? "ستصبح الزيارة مكتملة عند نجاح العملية." : alreadyCompleted ? "ستظل الزيارة مكتملة." : "دفعة مقدمة؛ لن يكتمل الموعد قبل وقته."}</p>
          {complex && <p className="text-xs text-[var(--muted)]">يتضمن الحساب تغيير خصم أو تسوية نبضات. راجع القيمة المعروضة؛ النظام يؤكد الحساب النهائي.</p>}
        </div>
      ) : <p role="status" className="text-sm text-amber-800">حدد وسيلة الدفع ومبلغًا صحيحًا ضمن المستحق. لا يجوز أن يجعل الخصم المدفوع أعلى من الإجمالي.</p>}

      {complex && preview && !pulseSelectionRequired && !packSelectionRequired && (
        <label className="flex min-h-11 items-center gap-2 rounded-lg border border-[var(--border)] p-3 text-sm">
          <input type="checkbox" checked={reviewed === reviewSignature} onChange={(event) => setReviewed(event.target.checked ? reviewSignature : "")} />
          راجعت المبلغ والتسوية ونتيجة العملية أعلاه
        </label>
      )}

      {!financialReview && <p role="alert" className="text-sm text-amber-900">خدمة تأكيد الحساب غير متاحة الآن. حدّث الصفحة قبل التحصيل.</p>}
      <PendingSubmitButton pendingLabel="جارٍ تنفيذ العملية..." disabled={!canSubmit} className="min-h-11 w-full">
        <CircleDollarSign size={15} />
        {actionLabel}{preview && preview.amount > 0 ? " / " + formatMoney(preview.amount, currency) + " / " + methodLabel : ""}
      </PendingSubmitButton>
    </FinancialMutationForm>
  );
}
