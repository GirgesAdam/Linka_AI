import { Badge } from "@/components/ui/badge";
import { IdempotentMutationForm, PendingSubmitButton } from "@/components/idempotent-mutation-form";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { formatMoney } from "@/lib/format";
import { tiaRequest } from "@/lib/tia/api";
import { getAppContext } from "@/lib/tia/workspace";
import { purchasePatientPackage, recordPatientPackagePayment } from "../actions";
import { PackageCancellationForm } from "./package-cancellation-form";

type BranchOption = {
  id: string;
  name: string;
  is_active: boolean;
};

type PackageOffer = {
  id: string;
  service_name: string;
  device_name: string | null;
  sessions_count: number;
  price_minor: number;
  currency: string;
  savings_minor: number;
};

type PatientPackage = {
  purchase_transaction_id: string | null;
  package_offer_id: string | null;
  id: string;
  name: string;
  branch_id: string | null;
  sessions_purchased: number;
  opening_sessions_remaining: number | null;
  sessions_total_known: boolean;
  sessions_reserved: number;
  sessions_consumed: number;
  sessions_remaining: number;
  sale_price_minor: number;
  amount_paid_minor: number;
  amount_refunded_minor: number;
  balance_due_minor: number;
  pending_vault_payment_count: number;
  pending_vault_payment_reasons: string[];
  latest_payment_transaction_id: string | null;
  latest_payment_branch_id: string | null;
  latest_payment_method: string | null;
  latest_payment_vault_status: string | null;
  latest_payment_vault_pending_reason: string | null;
  cancellation_consumed_sessions: number;
  cancellation_default_charge_minor: number | null;
  laser_device_name: string | null;
  currency: string;
  effective_status: string;
};

const statusLabels: Record<string, string> = {
  active: "نشطة",
  exhausted: "مكتملة",
  expired: "منتهية",
  cancelled: "ملغاة",
};

const statusTone: Record<string, "green" | "gray" | "red" | "yellow"> = {
  active: "green",
  exhausted: "gray",
  expired: "yellow",
  cancelled: "red",
};

function majorAmount(minor: number) {
  return (Math.max(0, minor) / 100).toFixed(2);
}

function pendingVaultReasonLabel(reason: string) {
  const labels: Record<string, string> = {
    awaiting_posting: "لم تكتمل محاولة ترحيل العملية إلى الخزنة",
    incomplete_payment_allocations: "لم يتم تحديد توزيع مالي مكتمل للدفعة",
    allocation_patient_mismatch: "الدفعة مرتبطة بعميل مختلف عن الزيارة",
    ambiguous_branch: "توزيع الدفعة يشمل أكثر من فرع",
    package_payment_branch_unassigned: "لم يتم تحديد فرع استلام الدفعة النقدية",
    package_payment_branch_inactive: "فرع استلام الدفعة غير نشط",
    package_payment_branch_unavailable: "فرع استلام الدفعة غير متاح",
    package_payment_package_mismatch: "الدفعة غير مرتبطة بالباكيدج الصحيح",
    reception_not_activated: "خزنة الاستقبال غير مفعلة في الفرع",
    main_channel_not_activated: "قناة التحصيل الرئيسية غير مفعلة",
    payment_predates_vault_activation: "تاريخ الدفعة يسبق تفعيل الخزنة",
    electronic_payment_predates_activation: "تاريخ التحصيل الإلكتروني يسبق تفعيل الخزنة",
    backdated_receipt_requires_review: "توقيت الدفعة يحتاج مراجعة مالية",
    unposted_original_payment: "عملية الاسترداد مرتبطة بدفعة أصلية غير مرحلة",
  };
  return labels[reason] || "تحتاج الدفعة إلى مراجعة مالية";
}

export async function PatientPackagePanel({ patientId }: { patientId: string }) {
  const [ctx, packages, offers, branchRows] = await Promise.all([
    getAppContext(),
    tiaRequest<PatientPackage[]>(`/booking/patients/${patientId}/packages`),
    tiaRequest<PackageOffer[]>("/booking/package-offers?active_only=true"),
    tiaRequest<BranchOption[]>("/clinic/branches").catch(() => [] as BranchOption[]),
  ]);
  const activeBranches = branchRows.filter((branch) => branch.is_active);
  const branchNames = new Map(activeBranches.map((branch) => [branch.id, branch.name]));
  const canCancelPackages = ctx.workspace.role === "admin";

  return (
    <Card>
      <CardHeader>
        <CardTitle>الباكيدجات</CardTitle>
        <p className="text-xs leading-5 text-[var(--muted)]">
          الباكيدج ملك للعميل ويمكن استخدام جلساتها في أي فرع تابع للعيادة. فرع البيع والتحصيل بيانات مالية فقط ولا يقيّدان مكان الاستخدام.
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        {packages.length ? (
          <div className="space-y-3">
            {packages.map((item) => (
              <div key={item.id} className="rounded-xl border border-[var(--border)] p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="font-bold">{item.name}</div>
                    <div className="mt-1 text-xs text-[var(--muted)]">
                      {item.laser_device_name || "بدون جهاز محدد"}
                    </div>
                    <div className="mt-1 text-xs text-[var(--muted)]">
                      فرع البيع: {item.branch_id ? branchNames.get(item.branch_id) || "فرع غير متاح" : "غير محدد"}
                    </div>
                    {item.latest_payment_transaction_id && item.latest_payment_vault_status !== "not_applicable" && (
                      <div className="mt-1 text-xs text-[var(--muted)]">
                        آخر فرع تحصيل: {item.latest_payment_branch_id ? branchNames.get(item.latest_payment_branch_id) || "فرع غير متاح" : item.latest_payment_method === "visa" || item.latest_payment_method === "instapay" ? "الخزنة الرئيسية" : "غير محدد"}
                      </div>
                    )}
                  </div>
                  <Badge tone={statusTone[item.effective_status] || "gray"}>
                    {statusLabels[item.effective_status] || item.effective_status}
                  </Badge>
                </div>

                {(item.pending_vault_payment_count > 0 || item.latest_payment_vault_status === "pending" || item.latest_payment_vault_status === "unresolved") && (
                  <div role="alert" className="mt-3 rounded-lg border border-amber-300 p-3 text-xs text-amber-900">
                    <strong>تنبيه مالي:</strong>{" "}
                    {item.pending_vault_payment_count > 0
                      ? `توجد ${item.pending_vault_payment_count} عمليات مالية مسجلة لم تُرحّل إلى الخزنة بعد.`
                      : "آخر دفعة مسجلة لا يظهر لها قيد في الخزنة أو سبب انتظار محفوظ."}
                    {item.pending_vault_payment_reasons.length > 0 && (
                      <ul className="mt-1 list-inside list-disc">
                        {item.pending_vault_payment_reasons.map((reason) => (
                          <li key={reason}>{pendingVaultReasonLabel(reason)}</li>
                        ))}
                      </ul>
                    )}
                    {item.latest_payment_vault_status === "pending" && (
                      <p className="mt-1 font-semibold">آخر دفعة ما زالت معلقة ولم تُحتسب في رصيد الخزنة.</p>
                    )}
                    {item.latest_payment_vault_status === "unresolved" && (
                      <p className="mt-1 font-semibold">لا تعِد تسجيل الدفعة قبل مراجعة العملية وسجل الخزنة لتجنب التكرار.</p>
                    )}
                  </div>
                )}

                <div className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
                  <div className="rounded-lg bg-[var(--surface-2)] p-2">
                    <div className="text-xs text-[var(--muted)]">الجلسات المتبقية</div>
                    <div className="mt-1 font-black">
                      {item.sessions_remaining} من {item.sessions_purchased}
                    </div>
                    {(item.sessions_reserved > 0 || item.sessions_consumed > 0) && (
                      <div className="mt-1 text-[11px] text-[var(--muted)]">
                        {item.sessions_consumed} مستخدمة · {item.sessions_reserved} محجوزة
                      </div>
                    )}
                  </div>
                  <div className="rounded-lg bg-[var(--surface-2)] p-2">
                    <div className="text-xs text-[var(--muted)]">الحساب</div>
                    <div className="mt-1 font-bold">
                      {item.package_offer_id !== null || item.purchase_transaction_id !== null || item.sale_price_minor > 0
                        ? formatMoney(item.amount_paid_minor, item.currency) + " \u0645\u062f\u0641\u0648\u0639 \u0645\u0646 " + formatMoney(item.sale_price_minor, item.currency)
                        : "\u0631\u0635\u064a\u062f \u0627\u0641\u062a\u062a\u0627\u062d\u064a \u2014 \u0644\u0627 \u062a\u0648\u062c\u062f \u0628\u064a\u0627\u0646\u0627\u062a \u0645\u0627\u0644\u064a\u0629 \u0645\u0633\u062c\u0644\u0629"}
                    </div>
                    {(item.package_offer_id !== null || item.purchase_transaction_id !== null || item.sale_price_minor > 0) && (
                      <div className="mt-1 text-[11px] text-[var(--muted)]">
                        {"\u0627\u0644\u0645\u062a\u0628\u0642\u064a " + formatMoney(item.balance_due_minor, item.currency) + (item.amount_refunded_minor > 0 ? " \u00b7 \u0645\u0631\u062a\u062c\u0639 " + formatMoney(item.amount_refunded_minor, item.currency) : "")}
                      </div>
                    )}
                  </div>
                </div>

                {item.effective_status === "active" && item.balance_due_minor > 0 && (
                  <details className="mt-3 rounded-lg border border-[var(--border)] p-2">
                    <summary className="flex min-h-10 cursor-pointer items-center text-xs font-bold text-[var(--interactive)]">تسجيل دفعة للباكيدج</summary>
                    <IdempotentMutationForm action={recordPatientPackagePayment} storageKey={`linka:operation:package-payment:${item.id}`} className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]">
                        <input type="hidden" name="patient_id" value={patientId} />
                        <input type="hidden" name="package_id" value={item.id} />
                        <Input
                          name="amount"
                          type="number"
                          min="0.01"
                          max={majorAmount(item.balance_due_minor)}
                          step="0.01"
                          defaultValue={majorAmount(item.balance_due_minor)}
                          required
                          aria-label="قيمة الدفعة"
                        />
                        <select name="payment_method" defaultValue="cash" className="form-control h-10 min-h-10" aria-label="طريقة الدفع">
                          <option value="cash">Cash</option>
                          <option value="visa">Visa</option>
                          <option value="instapay">InstaPay</option>
                        </select>
                        <select name="branch_id" defaultValue="" className="form-control h-10 min-h-10" aria-label="فرع استلام الدفعة النقدية">
                          <option value="" disabled>اختار فرع استلام الدفعة النقدية</option>
                          {activeBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
                        </select>
                        <p className="text-[11px] text-[var(--muted)] sm:col-span-4">
                          {activeBranches.length
                            ? "اختيار الفرع مطلوب للكاش فقط؛ Visa وInstaPay يُسجلان في الخزنة الرئيسية."
                            : "لا يوجد فرع نشط؛ تحصيل الكاش غير متاح حاليًا، ويمكن استخدام Visa أو InstaPay."}
                        </p>
                        <PendingSubmitButton pendingLabel="جارٍ الحفظ..." type="submit">حفظ الدفعة</PendingSubmitButton>
                    </IdempotentMutationForm>
                  </details>
                )}

                {canCancelPackages && !(item.opening_sessions_remaining !== null && item.purchase_transaction_id === null && item.package_offer_id === null && item.sale_price_minor === 0) && item.effective_status === "active" && item.cancellation_default_charge_minor != null && (
                  <PackageCancellationForm
                    patientId={patientId}
                    packageId={item.id}
                    currency={item.currency}
                    consumedSessions={item.cancellation_consumed_sessions}
                    defaultChargeMinor={item.cancellation_default_charge_minor}
                    amountPaidMinor={item.amount_paid_minor}
                    amountRefundedMinor={item.amount_refunded_minor}
                    branches={activeBranches}
                  />
                )}
                {canCancelPackages && item.effective_status === "active" && item.cancellation_default_charge_minor == null && (
                  <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
                    لا يمكن حساب تسوية الإلغاء تلقائيًا للباكيدج القديمة دي لأن بيانات السعر أو عدد الجلسات الأصلي غير مكتملة.
                  </div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-[var(--border)] p-4 text-sm text-[var(--muted)]">
            لا توجد باكيدجات مسجلة لهذا العميل حتى الآن.
          </div>
        )}

        <details className="rounded-xl border border-[var(--border)] p-3">
          <summary className="flex min-h-10 cursor-pointer items-center text-sm font-bold text-slate-800">بيع باكيدج جديدة</summary>
          {offers.length && activeBranches.length ? (
            <IdempotentMutationForm action={purchasePatientPackage} storageKey={`linka:operation:package-purchase:${patientId}`} className="mt-4 space-y-3">
              <input type="hidden" name="patient_id" value={patientId} />
              <label className="block text-xs font-bold text-slate-700">
                فرع تسجيل البيع (للتقارير فقط)
                <select name="branch_id" required className="form-control mt-1 h-10 min-h-10" defaultValue="">
                  <option value="" disabled>اختار الفرع</option>
                  {activeBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
                </select>
              </label>
              <label className="block text-xs font-bold text-slate-700">
                فرع استلام الدفعة النقدية الأولى (لو الدفع كاش)
                <select name="payment_branch_id" className="form-control mt-1 h-10 min-h-10" defaultValue="">
                  <option value="">اختار فرع استلام الدفعة النقدية</option>
                  {activeBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
                </select>
              </label>
              <label className="block text-xs font-bold text-slate-700">
                العرض
                <select name="offer_id" required className="form-control mt-1 h-10 min-h-10" defaultValue="">
                  <option value="" disabled>اختار الباكيدج</option>
                  {offers.map((offer) => (
                    <option key={offer.id} value={offer.id}>
                      {offer.service_name}{offer.device_name ? ` · ${offer.device_name}` : ""} · {offer.sessions_count} جلسات · {formatMoney(offer.price_minor, offer.currency)}
                    </option>
                  ))}
                </select>
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-xs font-bold text-slate-700">
                  دفعة الآن
                  <Input name="initial_payment" type="number" min="0" step="0.01" defaultValue="0" className="mt-1" />
                  <span className="mt-1 block font-normal leading-5 text-[var(--muted)]">اكتب 0 لو الدفع هيتسجل بعدين. لو هتسجل Cash الآن اختار فرع استلام الفلوس بشكل مستقل عن فرع البيع. Visa وInstaPay يذهبان للخزنة الرئيسية.</span>
                </label>
                <label className="block text-xs font-bold text-slate-700">
                  طريقة الدفع
                  <select name="payment_method" defaultValue="cash" className="form-control mt-1 h-10 min-h-10">
                    <option value="cash">Cash</option>
                    <option value="visa">Visa</option>
                    <option value="instapay">InstaPay</option>
                  </select>
                </label>
              </div>
              <PendingSubmitButton pendingLabel="جارٍ التسجيل..." type="submit" className="w-full">تسجيل الباكيدج</PendingSubmitButton>
            </IdempotentMutationForm>
          ) : (
            <p className="mt-3 text-xs leading-5 text-[var(--muted)]">
              {activeBranches.length
                ? "مفيش عروض باكيدجات مفعلة. أضف باكيدج بعدد الجلسات والسعر المناسب من صفحة الخدمات أولًا."
                : "لا يمكن بيع باكيدج قبل تفعيل فرع نشط وتحديد فرع البيع."}
            </p>
          )}
        </details>
      </CardContent>
    </Card>
  );
}
