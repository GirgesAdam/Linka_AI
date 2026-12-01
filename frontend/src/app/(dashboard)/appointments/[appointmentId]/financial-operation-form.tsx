"use client";

import { useCallback, useSyncExternalStore, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { createClientRequestId } from "@/lib/utils";
import { isOperationToken } from "@/lib/tia/operation-idempotency";
import { captureFinancialIntent, financialIntentData, parseFinancialIntent, type FinancialIntent, type FinancialKind, type FinancialOutcome } from "./financial-intent";
import { recordAppointmentPayment, refundAppointmentPayment } from "./actions";

type Action = (data: FormData) => Promise<FinancialOutcome>;
const eventName = "linka-visit-financial-operation";
const running = new Set<string>();
const keyFor = (id: string) => "linka:visit:pending-financial:" + id;
const notify = () => window.dispatchEvent(new Event(eventName));

function subscribe(callback: () => void) {
  window.addEventListener(eventName, callback);
  window.addEventListener("storage", callback);
  return () => {
    window.removeEventListener(eventName, callback);
    window.removeEventListener("storage", callback);
  };
}
function snapshot(id: string) {
  try {
    return (running.has(id) ? "1:" : "0:") + (window.sessionStorage.getItem(keyFor(id)) ?? "");
  } catch {
    return "unavailable";
  }
}
const serverSnapshot = () => "";
function useFinancialState(id: string) {
  const read = useCallback(() => snapshot(id), [id]);
  const state = useSyncExternalStore(subscribe, read, serverSnapshot);
  const ready = state !== "" && state !== "unavailable";
  const raw = ready ? state.slice(2) : "";
  return { ready, busy: state.startsWith("1:"), raw, blocked: !ready || state.startsWith("1:") || !!raw };
}

async function dispatch(id: string, intent: FinancialIntent, replay: boolean, action: Action) {
  if (running.has(id)) return;
  running.add(id);
  notify();
  let result: FinancialOutcome;
  try {
    result = await action(financialIntentData(intent, replay));
  } catch {
    result = { status: "uncertain", message: "تعذر التأكد من نتيجة العملية. تحقق من نفس العملية قبل تسجيل دفعة جديدة." };
  }
  if (result.status === "success" || result.status === "rejected") {
    try {
      // Keep the original token and payload until the backend confirms or explicitly rejects.
      window.sessionStorage.setItem(intent.operationKey, createClientRequestId());
      window.sessionStorage.removeItem(keyFor(id));
    } catch {
      running.delete(id);
      notify();
      return;
    }
    const params = new URLSearchParams(
      result.status === "success" ? { visit_saved: "financial_verified" } : { visit_error: result.message },
    );
    window.location.replace("/appointments/" + encodeURIComponent(id) + "?" + params);
    return;
  }
  running.delete(id);
  notify();
}

export function FinancialMutationForm({ action, kind, appointmentId, storageKey, className, canSubmit = true, children }: {
  action: Action; kind: FinancialKind; appointmentId: string; storageKey: string; className?: string; canSubmit?: boolean; children: ReactNode;
}) {
  const state = useFinancialState(appointmentId);
  async function submit(formData: FormData) {
    // Synchronous storage + in-flight guard prevents two submissions before React rerenders.
    if (!canSubmit || snapshot(appointmentId) !== "0:") return;
    let intent: FinancialIntent;
    try {
      const existing = window.sessionStorage.getItem(storageKey);
      const token = existing && isOperationToken(existing) ? existing : createClientRequestId();
      intent = captureFinancialIntent(kind, formData, token, storageKey);
      window.sessionStorage.setItem(storageKey, token);
      window.sessionStorage.setItem(keyFor(appointmentId), JSON.stringify(intent));
    } catch {
      notify();
      return;
    }
    await dispatch(appointmentId, intent, false, action);
  }
  return (
    <form action={submit}>
      <fieldset disabled={state.blocked} aria-busy={state.busy} className={className ?? "min-w-0 space-y-3"}>
        {children}
      </fieldset>
    </form>
  );
}

const methods: Record<string, string> = { cash: "Cash", visa: "Visa", instapay: "InstaPay" };

// Always mounted on the visit, even if a successful but unacknowledged checkout
// removed the payment form or reduced the original transaction's refundable balance to zero.
export function VisitFinancialRecovery({ appointmentId, currency }: { appointmentId: string; currency: string }) {
  const state = useFinancialState(appointmentId);
  if (!state.ready) {
    return state.blocked && typeof window !== "undefined" && snapshot(appointmentId) === "unavailable"
      ? <p role="alert" className="rounded-xl border border-amber-300 p-3">التخزين المؤقت غير متاح. لا يمكن تأمين إعادة محاولة العملية المالية في هذا المتصفح.</p>
      : null;
  }
  if (!state.raw) return null;
  const intent = parseFinancialIntent(state.raw, appointmentId);
  if (!intent) return <p role="alert" className="rounded-xl border border-amber-300 p-3">توجد عملية سابقة لا يمكن قراءتها. راجع سجل الحساب مع الإدارة قبل إجراء عملية جديدة.</p>;
  const fields = new Map(intent.fields);
  const method = fields.get(intent.kind === "checkout" ? "payment_method" : "refund_method") || "";
  return (
    <section aria-live="polite" className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
      <h2 className="font-bold">{state.busy ? "جارٍ التحقق من العملية المالية" : "نتيجة العملية السابقة غير مؤكدة"}</h2>
      <p>{intent.kind === "refund" ? "استرداد" : "تحصيل"}: {fields.get("amount")} {currency}{method ? " / " + (methods[method] || method) : ""}</p>
      <p>لن يتم تسجيل عملية جديدة حتى يتم التحقق من الطلب السابق. إعادة المحاولة تستخدم نفس البيانات ونفس مفتاح العملية.</p>
      <Button type="button" variant="outline" disabled={state.busy} onClick={() => void dispatch(appointmentId, intent, true, intent.kind === "checkout" ? recordAppointmentPayment : refundAppointmentPayment)}>
        {state.busy ? "جارٍ التحقق..." : "التحقق من العملية السابقة"}
      </Button>
    </section>
  );
}
