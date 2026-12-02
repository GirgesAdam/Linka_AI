import { Fragment } from "react";
import { AlertTriangle, ShieldCheck } from "lucide-react";

import { VaultActionForm } from "@/components/vault-action-form";
import { Textarea } from "@/components/ui/textarea";
import { formatMoney } from "@/lib/format";
import type { ReceptionVault, VaultPendingPayment } from "@/lib/vault";

import { resolvePendingVaultPayment } from "../vault-actions";
import { ElectronicPendingActions } from "./electronic-pending-actions";

const reasons: Record<string, string> = {
  incomplete_payment_allocations: "التخصيصات غير مكتملة",
  ambiguous_branch: "الدفع موزع على أكثر من فرع أو الفرع غير معروف",
  reception_not_activated: "خزنة الفرع لم تكن مفعلة",
  main_channel_not_activated: "قناة الدفع الرئيسية لم تكن مفعلة",
  unposted_original_payment: "أصل المرتجع غير مُرحّل",
  allocation_patient_mismatch: "تخصيصات الدفعة تخص مريضًا آخر",
};

export function PendingVaultPayments({
  payments, vaults, unavailable, scope, isDemo = false,
}: {
  payments: VaultPendingPayment[];
  vaults: ReceptionVault[];
  unavailable: boolean;
  scope?: string;
  isDemo?: boolean;
}) {
  const eligible = (p: VaultPendingPayment) => !p.review_outcome && p.transaction_type === "payment" && (p.payment_method === "cash" ? p.resolution_eligible && Boolean(p.verified_branch_id && vaults.some(v=>v.activated && v.branch_id===p.verified_branch_id)) : p.electronic_action === "opening_review" || p.electronic_action === "eligible_retry");
  const groups = {
    ready: "إجراءات متاحة",
    blocked: "تحتاج أدلة أو قرارًا محاسبيًا",
    reviewed: "تمت المراجعة",
  };
  const groupFor = (payment: VaultPendingPayment) =>
    payment.review_outcome ? "reviewed" : !isDemo && eligible(payment) ? "ready" : "blocked";
  const actionLabels = {
    cash: "ترحيل نقدي متاح",
    opening_review: "مراجعة تاريخية متاحة",
    eligible_retry: "إعادة ترحيل إلكتروني متاحة",
  };
  const groupOrder = { ready: 0, blocked: 1, reviewed: 2 };
  const ordered = [...payments].sort((a, b) => groupOrder[groupFor(a)] - groupOrder[groupFor(b)]);
  return (
    <details open className="rounded-xl border border-amber-200 p-4" aria-label="المدفوعات المعلقة">
      <summary className="cursor-pointer text-sm font-bold text-slate-900">
        <AlertTriangle size={17} className="inline" /> المراجعات المالية {unavailable ? "— تعذر التحميل" : "· " + (isDemo ? 0 : payments.filter(eligible).length) + " لها إجراء متاح · " + payments.length + " سجل"}
      </summary>
      <p className="mt-2 text-xs text-slate-600">
        لا تُضاف الدفعات غير الموثقة لخزنة أي فرع. الحركات التي تحتوي على أدلة متعارضة أو مدفوعات تسبق التفعيل تتطلب مراجعة مستقلة، وليس اختيارًا عشوائيًا للفرع.
      </p>
      {unavailable ? (
        <p role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-800">تعذر تحميل الحركات المالية المعلقة؛ لا يمكن تأكيد عدم وجودها حاليًا.</p>
      ) : payments.length === 0 ? (
        <p className="mt-3 text-xs text-slate-500">لا توجد حركات معلقة.</p>
      ) : (
        <div className="mt-4 space-y-4">
          {ordered.map((payment, index) => (
            <Fragment key={payment.pending_id}>
              {(index === 0 || groupFor(ordered[index - 1]) !== groupFor(payment)) && (
                <h2 className="pt-2 text-sm font-bold text-[var(--muted-strong)]">{groups[groupFor(payment)]}</h2>
              )}
              <article className="rounded-lg border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold">{formatMoney(payment.amount_minor, payment.currency)}</div>
                    <p className="mt-1 text-xs text-slate-500">
                      {payment.payment_method.toUpperCase()} · {payment.transaction_type === "refund" ? "استرداد" : payment.transaction_type === "payment" ? "دفعة" : payment.transaction_type} · {payment.source} · {new Date(payment.created_at).toLocaleString("ar-EG")}
                    </p>
                    <p className="mt-1 text-xs font-semibold">{payment.review_outcome ? "تمت المراجعة" : groupFor(payment) === "ready" ? (payment.payment_method === "cash" ? actionLabels.cash : actionLabels[payment.electronic_action ?? "cash"]) : payment.reason === "reception_not_activated" || payment.reason === "unposted_original_payment" ? "حركة تاريخية غير مؤهلة للترحيل" : "تحتاج أدلة أو تحقيقًا"}</p>

                  </div>
                  <span className="rounded-lg bg-amber-50 px-2 py-1 text-xs font-bold text-amber-900">
                    {reasons[payment.reason] || payment.reason}
                  </span>
                </div>
                <details className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                  <summary className="cursor-pointer font-bold">دليل إسناد الفرع ومراجع الحركة</summary>
                  <p className="mt-2 break-all">مرجع الدفعة: {payment.transaction_id}</p>
                  {payment.external_reference && <p className="break-words">مرجع خارجي: {payment.external_reference}</p>}
                  {payment.allocations.length === 0 ? (
                    <p className="mt-1">لا توجد تخصيصات موثقة لهذه الدفعة.</p>
                  ) : (
                    payment.allocations.map((allocation) => (
                      <p className="mt-1" key={allocation.allocation_id}>
                        {allocation.branch_name || "فرع غير محدد"} · {formatMoney(allocation.amount_minor, payment.currency)}
                        {" · "}الموعد: <span className="break-all">{allocation.appointment_id}</span>
                        {!allocation.patient_matches_source ? " · تحذير: المريض غير مطابق للمصدر" : null}
                      </p>
                    ))
                  )}
                  {payment.appointment_id && (
                    <p className="mt-2 break-all text-[11px]">مرجع الموعد المصدر: {payment.appointment_id}</p>
                  )}
                  {payment.origin_appointment_id && <p className="break-all">الموعد الأصلي: {payment.origin_appointment_id}</p>}
                </details>
                {isDemo ? <p className="mt-3 text-sm">المراجعة للعرض فقط في Demo.</p> : payment.payment_method === "cash" ? (eligible(payment) ? (
                  <VaultActionForm
                    key={scope ? `${scope}:pending:${payment.pending_id}:branch:${payment.verified_branch_id}:cash-resolution` : `pending:${payment.pending_id}:cash-resolution`}
                    action={resolvePendingVaultPayment}
                    className="mt-4 space-y-3"
                    submitLabel="اعتماد وترحيل الدفعة"
                    pendingLabel="جاري الترحيل..."
                    scope={scope}
                    intentScope={scope ? `${scope}:pending:${payment.pending_id}:branch:${payment.verified_branch_id}:cash-resolution` : undefined}
                    context={formatMoney(payment.amount_minor,payment.currency)}
                    confirmMessage="ترحيل الدفعة إلى الفرع المثبت فقط. الخادم يتحقق من الأدلة مجددًا."
                  >
                    <input type="hidden" name="pending_id" value={payment.pending_id} />
                    <input type="hidden" name="branch_id" value={payment.verified_branch_id ?? ""} />
                    <p className="text-sm font-bold">الفرع المثبت: {vaults.find(v=>v.branch_id===payment.verified_branch_id)?.branch_name}</p>
                    <label className="block">
                      <span className="mb-1 block text-xs font-semibold text-slate-600">
                        سبب اعتماد التسوية والمرجع الداعم
                      </span>
                      <Textarea name="explanation" required minLength={8} maxLength={500} rows={2}
                        placeholder="مثال: تمت مراجعة سجلات التخصيص وإثبات ارتباط المبلغ بالكامل بالفرع..." />
                    </label>
                    <p className="flex items-center gap-1 text-xs text-emerald-800">
                      <ShieldCheck size={14} /> الفرع والمبلغ سيتحقق منهما السيرفر مجددًا.
                    </p>
                  </VaultActionForm>
                ) : (
                  <p className="mt-3 text-xs font-semibold text-amber-900">
                    لا يمكن الترحيل من هذه الشاشة حاليًا: يلزم اكتمال دليل الإسناد أو معالجة سبب التعليق دون تخمين.
                  </p>
                )) : (<ElectronicPendingActions payment={payment} scope={scope} />)}
              </article>
            </Fragment>
          ))}
        </div>
      )}
    </details>
  );
}
