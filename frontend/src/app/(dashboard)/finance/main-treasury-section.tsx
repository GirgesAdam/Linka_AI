import { Banknote, Building2, Landmark, Receipt } from "lucide-react";

import { VaultActionForm } from "@/components/vault-action-form";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { formatMoney } from "@/lib/format";
import type { MainTreasury, MainTreasuryMovement, ReceptionVault, VaultPendingPayment } from "@/lib/vault";
import { PendingVaultPayments } from "./pending-vault-payments";

import { recordMainBankDeposit } from "../vault-actions";
import { VaultFundingForm } from "../vault-funding-form";

const movementLabels: Record<string, string> = {
  opening: "رصيد افتتاحي سابق",
  manual_funding: "إضافة أموال يدوياً",
  payment: "تحصيل",
  refund: "مرتجع",
  transfer_in: "توريد من الريسبشن",
  transfer_out: "توريد",
  expense: "مصروف",
  correction: "تسوية معتمدة",
};

function Movement({
  entry, branches,
}: {
  entry: MainTreasuryMovement;
  branches: ReceptionVault[];
}) {
  const source = branches.find((b) => b.branch_id === entry.branch_id);
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 py-3 text-sm last:border-0">
      <div>
        <div className="font-semibold text-slate-900">{entry.account_kind === "main_bank" && entry.kind === "transfer_in" ? "إيداع في البنك" : entry.account_kind === "main_cash" && entry.kind === "transfer_out" && !entry.branch_id ? "توريد إلى البنك" : movementLabels[entry.kind] || entry.kind}</div>
        <div className="mt-1 text-xs text-slate-500">
          {new Date(entry.created_at).toLocaleString("ar-EG")}
          {" · "}
          {entry.account_kind === "main_cash" ? "Cash" : entry.account_kind === "main_visa" ? "Visa" : entry.account_kind === "main_bank" ? "البنك" : "InstaPay"}
          {source ? ` · من فرع ${source.branch_name}` : null}
        </div>
        {entry.note && <p className="mt-1 text-xs text-slate-600">{entry.note}</p>}
      </div>
      <span className="font-black text-slate-900">{formatMoney(entry.amount_minor, "EGP")}</span>
    </div>
  );
}

export function MainTreasurySection({
  treasury, vaults, movements, pendingPayments, pendingUnavailable, isDemo = false, scope,
}: {
  treasury: MainTreasury;
  vaults: ReceptionVault[];
  movements: MainTreasuryMovement[];
  pendingPayments: VaultPendingPayment[];
  pendingUnavailable: boolean;
  isDemo?: boolean;
  scope?: string;
}) {
  const channels = [
    { kind: "main_cash" as const, label: "رصيد الكاش", amount: treasury.cash_minor, icon: Banknote, activated: treasury.cash_activated },
    { kind: "main_bank" as const, label: "الرصيد البنكي", amount: treasury.bank_minor, icon: Landmark, activated: treasury.bank_activated },
  ];
  return (
    <Card className="mb-5">
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><Building2 size={18} /> الخزنة الرئيسية</CardTitle>
        <p className="mt-1 text-xs text-slate-600">
          الكاش المُورّد فعليًا والرصيد البنكي المسجل (Visa وInstaPay وإيداعات الكاش). الرصيد المسجل لا يثبت التسوية البنكية.
        </p>
      </CardHeader>
      <CardContent className="space-y-6">
        {isDemo && (
          <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm font-semibold text-amber-900">
            الخزنة غير متاحة في الوضع التجريبي حالياً.
          </p>
        )}
        <div className="flex flex-wrap items-end justify-between gap-3 rounded-xl bg-[var(--surface-2)] p-4"><div><p className="text-sm text-[var(--muted-strong)]">إجمالي الرصيد</p><p className="text-3xl font-bold tabular-nums">{formatMoney(treasury.total_recorded_minor,treasury.currency)}</p></div><p className="text-sm">توريدات الاستقبال اليوم: <strong>{formatMoney(treasury.transfers_today_minor,treasury.currency)}</strong></p></div>
        <div className="grid gap-3 sm:grid-cols-2">
          {channels.map(({ kind, label, amount, icon: Icon, activated }) => (
            <div key={kind} className="rounded-xl border border-slate-200 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-600"><Icon size={15} />{label}</div>
              <div className="mt-2 text-xl font-black text-slate-950">{formatMoney(amount, treasury.currency)}</div>
              {!isDemo && activated && (
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <VaultFundingForm kind={kind} scope={scope} context={label} balance={amount} currency={treasury.currency} />
                </div>
              )}
              {!isDemo && !activated && (
                <p role="status" className="mt-3 text-xs text-amber-800">الحساب غير متاح حاليًا. أعد تحميل الصفحة.</p>
              )}
            </div>
          ))}
        </div>
        <details className="text-sm"><summary className="cursor-pointer font-bold text-[var(--accent-strong)]">تفاصيل الرصيد البنكي</summary><dl className="mt-2 space-y-2"><div className="flex justify-between"><dt>Visa</dt><dd>{formatMoney(treasury.visa_minor,treasury.currency)}</dd></div><div className="flex justify-between"><dt>InstaPay</dt><dd>{formatMoney(treasury.instapay_minor,treasury.currency)}</dd></div></dl><p className="mt-2 text-[var(--muted-strong)]">الرصيد البنكي المجمع يشمل إيداعات الكاش والتمويل البنكي المسجل؛ لا يثبت التسوية لدى البنك.</p></details>
        {!isDemo && treasury.cash_activated && treasury.bank_activated && (
          <section className="rounded-xl border border-slate-200 p-4">
            <h3 className="font-bold">توريد الكاش إلى البنك</h3>
            <VaultActionForm key={scope ? `${scope}:main-cash:bank-deposit` : "main-cash:bank-deposit"} action={recordMainBankDeposit} scope={scope} intentScope={scope ? `${scope}:main-cash:bank-deposit` : undefined} context="من كاش الخزنة الرئيسية إلى البنك" effect="deposit" balance={treasury.cash_minor} bankBalance={treasury.bank_minor} currency={treasury.currency} disabled={treasury.cash_minor<=0} confirmMessage="تحويل من الكاش إلى الرصيد البنكي المسجل؛ لا يغير الإجمالي." submitLabel="تحويل الكاش إلى البنك" pendingLabel="جاري التسجيل..." className="mt-3 space-y-2">
              <label className="block text-sm">المبلغ بالجنيه<Input name="amount" type="number" min="0.01" step="0.01" required /></label>
            </VaultActionForm>
          </section>
        )}
        {treasury.unattributed_payment_count > 0 && (
          <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900" role="status">
            توجد {treasury.unattributed_payment_count} حركة دفع غير مسندة. لم تدخل أرصدة خزنة خاطئة؛ يلزم مراجعتها قبل تسوية الحسابات.
          </p>
        )}
        <PendingVaultPayments payments={pendingPayments} vaults={vaults} unavailable={pendingUnavailable} scope={scope} isDemo={isDemo} />
        <details>
          <summary className="cursor-pointer font-bold"><Receipt size={17} className="inline" /> سجل حركات الخزنة الرئيسية</summary>
          {movements.length ? movements.map((entry) => <Movement key={entry.id} entry={entry} branches={vaults} />) : (
            <p className="rounded-lg border border-dashed p-4 text-sm text-slate-500">لا توجد حركات مسجلة حتى الآن.</p>
          )}
        </details>
      </CardContent>
    </Card>
  );
}
