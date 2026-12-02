import Link from "next/link";
import { Banknote, CreditCard, Receipt, ShieldCheck, TrendingDown, TrendingUp, WalletCards } from "lucide-react";

import { PageHeader } from "@/components/page-header";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatMoney } from "@/lib/format";
import { tiaRequest } from "@/lib/tia/api";
import { requireSectionAccess } from "@/lib/tia/require-section-access";

import { ExpenseNotice, FinancePeriod, financePeriodQuery, type FinanceSearchParams } from "./finance-period";

type ProfitabilityCurrency = {
  currency: string;
  gross_payments_minor: number;
  refunds_minor: number;
  net_revenue_minor: number;
  expenses_minor: number;
  profit_minor: number;
};

type Profitability = {
  start_date: string;
  end_date: string;
  currencies: ProfitabilityCurrency[];
};

type PaymentBreakdown = {
  start_date: string;
  end_date: string;
  rows: Array<{
    payment_method: string;
    currency: string;
    amount_minor: number;
    transaction_count: number;
  }>;
};

const paymentMethodLabels: Record<string, string> = {
  cash: "Cash",
  visa: "Visa",
  instapay: "InstaPay",
};

function ProfitCard({ item }: { item: ProfitabilityCurrency }) {
  const profitable = item.profit_minor >= 0;
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-3">
        <div>
          <CardTitle>ملخص المالية</CardTitle>
          <p className="mt-1 text-xs font-semibold text-[var(--muted)]">الدخل والمصروفات وصافي الربح خلال الفترة المحددة</p>
        </div>
        <span className={`grid size-10 place-items-center rounded-xl ${profitable ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>
          {profitable ? <TrendingUp size={19} /> : <TrendingDown size={19} />}
        </span>
      </CardHeader>
      <CardContent>
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl bg-slate-50 p-3">
            <div className="text-[11px] font-bold text-slate-500">صافي الإيرادات</div>
            <div className="mt-1 text-lg font-black text-slate-950">{formatMoney(item.net_revenue_minor, item.currency)}</div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <div className="text-[11px] font-bold text-slate-500">المصروفات</div>
            <div className="mt-1 text-lg font-black text-slate-950">{formatMoney(item.expenses_minor, item.currency)}</div>
          </div>
          <div className={`rounded-xl p-3 ${profitable ? "bg-emerald-50" : "bg-rose-50"}`}>
            <div className={`text-[11px] font-bold ${profitable ? "text-emerald-700" : "text-rose-700"}`}>صافي الربح</div>
            <div className={`mt-1 text-lg font-black ${profitable ? "text-emerald-950" : "text-rose-950"}`}>{formatMoney(item.profit_minor, item.currency)}</div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export default async function FinancePage({ searchParams }: { searchParams: Promise<FinanceSearchParams> }) {
  const { workspace } = await requireSectionAccess("administration");
  const raw = await searchParams;
  const profitability = await tiaRequest<Profitability>(`/finance/profitability${financePeriodQuery(raw)}`);
  const period = new URLSearchParams({ start_date: profitability.start_date, end_date: profitability.end_date });
  const paymentBreakdown = await tiaRequest<PaymentBreakdown>(`/finance/payment-method-breakdown?${period}`);
  const quickLinks = [
    ...(workspace.role === "admin" ? [
      { href: "/finance/vaults", label: "الخزائن", icon: Banknote },
      { href: "/finance/reviews", label: "المراجعات المالية", icon: ShieldCheck },
    ] : []),
    { href: `/finance/expenses?${period}`, label: "المصروفات", icon: Receipt },
  ];

  return (
    <>
      <PageHeader title="نظرة عامة على المالية" description="صافي الإيرادات والمصروفات والربح للفترة المحددة."
        action={<Link href={`/finance/expenses?${period}#add-expense`} className="inline-flex rounded-xl border border-[var(--border)] px-4 py-2.5 text-sm font-bold text-[var(--accent-strong)] hover:bg-[var(--surface-2)]">إضافة مصروف</Link>} />
      <ExpenseNotice notice={raw.notice} />
      <FinancePeriod period={profitability} />
      <div className="mb-5 grid gap-4">
        {profitability.currencies.length ? profitability.currencies.map((item) => <ProfitCard key={item.currency} item={item} />) : (
          <Card><CardContent className="py-10 text-center"><WalletCards className="mx-auto text-slate-300" size={34} /><div className="mt-3 font-black text-slate-900">لا توجد حركة مالية في هذه الفترة</div></CardContent></Card>
        )}
      </div>

      <Card className="mb-5">
        <CardHeader className="flex-row items-center justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2"><CreditCard size={17} /> الدفعات حسب طريقة الدفع</CardTitle>
            <p className="mt-1 text-xs text-[var(--muted)]">يعرض Cash وVisa وInstaPay فقط. السجلات القديمة تظل محفوظة محاسبيًا ولا تظهر هنا.</p>
          </div>
        </CardHeader>
        <CardContent>
          {paymentBreakdown.rows.length ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {paymentBreakdown.rows.map((row) => (
                <div key={`${row.payment_method}-${row.currency}`} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="font-black text-slate-900">{paymentMethodLabels[row.payment_method] || row.payment_method}</div>
                    <Receipt size={15} className="text-slate-400" />
                  </div>
                  <div className="mt-2 text-xl font-black">{formatMoney(row.amount_minor, row.currency)}</div>
                  <div className="mt-1 text-xs text-[var(--muted)]">{row.transaction_count.toLocaleString("ar-EG")} دفعة</div>
                </div>
              ))}
            </div>
          ) : <div className="rounded-xl border border-dashed p-6 text-center text-sm text-[var(--muted)]">لا توجد دفعات بالطرق الحالية في الفترة المختارة.</div>}
        </CardContent>
      </Card>

      <nav aria-label="روابط المالية السريعة" className="flex flex-wrap gap-3">
        {quickLinks.map(({ href, label, icon: Icon }) => (
          <Link key={href} href={href} className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] px-4 py-3 text-sm font-bold text-[var(--accent-strong)] hover:bg-[var(--surface-2)]">
            <Icon size={16} aria-hidden="true" />{label}
          </Link>
        ))}
      </nav>
    </>
  );
}
