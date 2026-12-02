"use client";

import { useState } from "react";
import { Banknote } from "lucide-react";
import { VaultActionForm } from "@/components/vault-action-form";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { formatMoney } from "@/lib/format";
import type { ReceptionVault } from "@/lib/vault";
import { recordReceptionExpense, transferReceptionBalance } from "../vault-actions";
import { VaultFundingForm } from "../vault-funding-form";

const movementLabels: Record<string, string> = {
  opening: "رصيد افتتاحي سابق", payment: "تحصيل", refund: "مرتجع", expense: "مصروف",
  transfer_out: "توريد", transfer_in: "توريد وارد", correction: "تسوية معتمدة", manual_funding: "إضافة أموال يدوياً",
};

export function ReceptionVaultSection({ vaults, unavailable, isDemo = false, scope }: {
  vaults: ReceptionVault[]; unavailable: boolean; isDemo?: boolean; scope?: string;
}) {
  const [selected, setSelected] = useState(vaults[0]?.branch_id ?? "");
  const current = vaults.some(v => v.branch_id === selected) ? selected : vaults[0]?.branch_id;
  return (
    <section aria-labelledby="reception-vault-heading" className="mb-5">
      <Card><CardContent className="space-y-3 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="reception-vault-heading" className="flex items-center gap-2 text-lg font-bold"><Banknote size={18} aria-hidden="true" /> خزنة الريسبشن</h2>
          {!isDemo && !unavailable && vaults.length > 1 && <label className="flex items-center gap-2 text-sm">الفرع<select value={current} onChange={e=>setSelected(e.target.value)} className="form-control min-w-0">{vaults.map(v=><option key={v.branch_id} value={v.branch_id}>{v.branch_name}</option>)}</select></label>}
        </div>
        {isDemo ? <p role="status" className="text-sm text-[var(--muted-strong)]">الخزنة غير متاحة في الوضع التجريبي حالياً.</p> : unavailable ? <p role="alert" className="text-sm text-[var(--status-warning)]">تعذر تحميل خزنة الريسبشن. حدّث الصفحة؛ لم يتم تغيير أي رصيد.</p> : !vaults.length ? <p className="text-sm text-[var(--muted-strong)]">لا توجد فروع نشطة متاحة لك.</p> : vaults.map(vault=>(
          <div key={vault.branch_id} hidden={current!==vault.branch_id} className="space-y-3">
            {!vault.activated ? <p role="status" className="text-sm text-[var(--status-warning)]">خزنة الفرع غير متاحة حاليًا.</p> : <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div><p className="text-sm text-[var(--muted-strong)]">رصيد الكاش الحالي · {vault.branch_name}</p><p className="text-2xl font-bold tabular-nums sm:text-3xl">{formatMoney(vault.balance_minor,vault.currency)}</p></div>
                <div className="grid w-full gap-2 sm:w-auto sm:grid-cols-3">
                  <VaultActionForm key={scope ? `${scope}:reception:${vault.branch_id}:full-transfer` : vault.branch_id + ":transfer"} action={transferReceptionBalance} scope={scope} intentScope={scope ? `${scope}:reception:${vault.branch_id}:full-transfer` : undefined} context={vault.branch_name} effect="transfer" balance={vault.balance_minor} currency={vault.currency} primary confirmMessage="الوجهة: الخزنة الرئيسية. يتم توريد كامل الرصيد المتاح دفعة واحدة." submitLabel="توريد العهدة" pendingLabel="جاري التوريد..." disabled={vault.balance_minor<=0}><input type="hidden" name="branch_id" value={vault.branch_id}/></VaultActionForm>
                  <VaultActionForm key={scope ? `${scope}:reception:${vault.branch_id}:expense` : vault.branch_id + ":expense"} action={recordReceptionExpense} scope={scope} intentScope={scope ? `${scope}:reception:${vault.branch_id}:expense` : undefined} context={vault.branch_name} effect="expense" balance={vault.balance_minor} currency={vault.currency} confirmMessage="يُخصم المصروف من كاش هذا الفرع." submitLabel="خصم مصروفات" pendingLabel="جاري تسجيل المصروف..." disabled={vault.balance_minor<=0}>
                    <input type="hidden" name="branch_id" value={vault.branch_id}/>
                    <label className="block text-sm">المبلغ بالجنيه<Input name="amount" type="number" min="0.01" step="0.01" required /></label>
                    <label className="block text-sm">وصف المصروف<Textarea name="description" required rows={2} maxLength={200}/></label>
                  </VaultActionForm>
                  <VaultFundingForm kind="reception" branchId={vault.branch_id} scope={scope} context={vault.branch_name} balance={vault.balance_minor} currency={vault.currency}/>
                </div>
              </div>
              <details><summary className="cursor-pointer border-t border-[var(--border)] pt-2 text-sm font-bold text-[var(--accent-strong)]">حركة اليوم وسجل الحركات</summary>
                <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-3">{[
                  ["العهدة المرحلة",vault.opening_carried_minor],["التحصيل النقدي",vault.cash_today_minor],["إضافة أموال يدوياً",vault.manual_funding_today_minor??0],["الاستردادات",-vault.refunds_today_minor],["المصروفات",-vault.expenses_today_minor],["التوريدات",-vault.transfers_today_minor]
                ].map(([label,amount])=><div key={String(label)} className="flex justify-between gap-2 border-b border-[var(--border)] py-2"><dt>{label}</dt><dd className="font-bold tabular-nums">{formatMoney(Number(amount),vault.currency)}</dd></div>)}</dl>
                <h3 className="mt-4 font-bold">آخر الحركات المسجلة</h3>
                {(vault.recent_movements??[]).length ? vault.recent_movements?.map(entry=><div key={entry.id} className="flex flex-wrap justify-between gap-2 border-b border-[var(--border)] py-2 text-sm"><div className="min-w-0"><p className="font-semibold">{movementLabels[entry.kind]||entry.kind}</p><p className="text-xs text-[var(--muted-strong)]">{new Date(entry.created_at).toLocaleString("ar-EG")}</p>{entry.note&&<p className="break-words text-xs">{entry.note}</p>}</div><span className="font-bold tabular-nums">{formatMoney(entry.amount_minor,vault.currency)}</span></div>):<p className="py-2 text-sm text-[var(--muted-strong)]">لا توجد حركات مسجلة حتى الآن.</p>}
              </details>
            </>}
          </div>
        ))}
      </CardContent></Card>
    </section>
  );
}
