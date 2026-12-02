import { Banknote, Pencil, Plus, Trash2 } from "lucide-react";

import { ActionFeedbackForm } from "@/components/action-feedback-form";
import { ConfirmActionForm } from "@/components/confirm-action-form";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { formatMoney } from "@/lib/format";
import { tiaRequest } from "@/lib/tia/api";
import { requireSectionAccess } from "@/lib/tia/require-section-access";

import { createExpense, deleteExpense, updateExpense } from "../actions";
import { ExpenseNotice, FinancePeriod, financePeriodQuery, type FinanceSearchParams } from "../finance-period";

type ExpenseCategory =
  | "rent"
  | "payroll"
  | "supplies"
  | "marketing"
  | "utilities"
  | "maintenance"
  | "software"
  | "taxes"
  | "other";
type ExpenseType = "fixed" | "variable";

type Expense = {
  id: string;
  title: string;
  category: ExpenseCategory;
  expense_type: ExpenseType;
  amount_minor: number;
  currency: string;
  incurred_on: string;
  note: string | null;
  is_vault_linked: boolean;
  created_at: string;
  updated_at: string;
};

const categoryLabels: Record<ExpenseCategory, string> = {
  rent: "إيجار",
  payroll: "رواتب",
  supplies: "مستلزمات",
  marketing: "تسويق",
  utilities: "مرافق",
  maintenance: "صيانة",
  software: "برامج واشتراكات",
  taxes: "ضرائب ورسوم",
  other: "أخرى",
};
const expenseTypeLabels: Record<ExpenseType, string> = {
  fixed: "مصروف ثابت",
  variable: "مصروف متغير",
};
const categories = Object.entries(categoryLabels) as Array<[ExpenseCategory, string]>;
function amountInputValue(minor: number) {
  return (minor / 100).toFixed(minor % 100 === 0 ? 0 : 2);
}

function ExpenseFields({ expense, defaultDate }: { expense?: Expense; defaultDate: string }) {
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <label className="xl:col-span-2">
          <span className="mb-1.5 block text-xs font-bold text-slate-600">المصروف</span>
          <Input name="title" required maxLength={200} defaultValue={expense?.title || ""} placeholder="مثال: إيجار العيادة" />
        </label>
        <label>
          <span className="mb-1.5 block text-xs font-bold text-slate-600">النوع</span>
          <Select required name="expense_type" defaultValue={expense?.expense_type || "variable"}>
            <option value="fixed">ثابت</option>
            <option value="variable">متغير</option>
          </Select>
        </label>
        <label>
          <span className="mb-1.5 block text-xs font-bold text-slate-600">التصنيف</span>
          <Select required name="category" defaultValue={expense?.category || "other"}>
            {categories.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </label>
        <label>
          <span className="mb-1.5 block text-xs font-bold text-slate-600">المبلغ بالجنيه (٠٫٠١ فأكثر)</span>
          <Input name="amount" type="number" min="0.01" step="0.01" required defaultValue={expense ? amountInputValue(expense.amount_minor) : ""} placeholder="0.00" />
        </label>
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-[220px_minmax(0,1fr)]">
        <label>
          <span className="mb-1.5 block text-xs font-bold text-slate-600">تاريخ المصروف</span>
          <Input name="incurred_on" type="date" required defaultValue={expense?.incurred_on || defaultDate} />
        </label>
        <label>
          <span className="mb-1.5 block text-xs font-bold text-slate-600">ملاحظة اختيارية</span>
          <Textarea name="note" maxLength={1000} defaultValue={expense?.note || ""} rows={2} placeholder="أي تفاصيل تساعد في المراجعة لاحقًا" />
        </label>
      </div>
    </>
  );
}

const expenseLimit = 500;

export default async function ExpensesPage({ searchParams }: { searchParams: Promise<FinanceSearchParams> }) {
  await requireSectionAccess("administration");
  const raw = await searchParams;
  const profitability = await tiaRequest<{ start_date: string; end_date: string }>(`/finance/profitability${financePeriodQuery(raw)}`);
  const query = new URLSearchParams({
    start_date: profitability.start_date,
    end_date: profitability.end_date,
    limit: String(expenseLimit),
  });
  const expenses = await tiaRequest<Expense[]>(`/finance/expenses?${query}`);
  const currencies = [...new Set(expenses.map((expense) => expense.currency))];
  const totals = expenses.length < expenseLimit ? currencies.flatMap((currency) =>
    (["fixed", "variable"] as const).map((type) => ({
      currency,
      type,
      amount: expenses.reduce((sum, expense) =>
        expense.currency === currency && expense.expense_type === type ? sum + expense.amount_minor : sum, 0),
    })),
  ) : [];

  return (
    <>
      <PageHeader title="المصروفات" description="سجّل المصروفات الثابتة والمتغيرة وراجع سجل الفترة." />
      <ExpenseNotice notice={raw.notice} />
      <FinancePeriod period={profitability} />
      {totals.length > 0 && totals.every(({ amount }) => Number.isSafeInteger(amount)) && (
        <dl className="mb-5 grid gap-3 sm:grid-cols-2">
          {totals.map(({ amount, currency, type }) => (
            <div key={`${currency}-${type}`} className="rounded-xl border border-[var(--border)] bg-[var(--surface-2)] p-4">
              <dt className="text-sm font-semibold text-[var(--muted-strong)]">{type === "fixed" ? "إجمالي المصروفات الثابتة" : "إجمالي المصروفات المتغيرة"}</dt>
              <dd className="mt-1 text-xl font-black tabular-nums">{formatMoney(amount, currency)}</dd>
            </div>
          ))}
        </dl>
      )}
      <Card id="add-expense" className="mb-5 scroll-mt-4">
        <CardHeader className="flex-row items-center justify-between gap-3">
          <div><CardTitle>إضافة مصروف</CardTitle><p className="mt-1 text-xs text-[var(--muted)]">اختر هل المصروف ثابت أو متغير وسجله وقت حدوثه.</p></div>
          <span className="grid size-9 place-items-center rounded-xl bg-teal-50 text-teal-700"><Plus size={17} /></span>
        </CardHeader>
        <CardContent>
          <ActionFeedbackForm action={createExpense} className="space-y-4" submitLabel="إضافة المصروف" pendingLabel="جاري تسجيل المصروف...">
            <ExpenseFields defaultDate={profitability.end_date} />
          </ActionFeedbackForm>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row items-center justify-between gap-3">
          <div><CardTitle>المصروفات</CardTitle><p className="mt-1 text-xs text-[var(--muted)]">{expenses.length >= expenseLimit ? "يُعرض أحدث ٥٠٠ مصروف في الفترة." : expenses.length.toLocaleString("ar-EG") + " مصروف في الفترة."}</p></div>
          <span className="grid size-9 place-items-center rounded-xl bg-slate-100 text-slate-600"><Banknote size={17} /></span>
        </CardHeader>
        <CardContent>
          {expenses.length ? (
            <div className="overflow-x-auto">
              <table aria-label="سجل المصروفات" className="w-full table-fixed text-sm">
                <colgroup><col className="w-1/3" /><col /><col /><col /><col /></colgroup>
                <thead className="border-b border-[var(--border)] bg-[var(--surface-2)] text-[var(--muted-strong)]">
                  <tr>
                    <th scope="col" className="p-3 text-start">المصروف</th>
                    <th scope="col" className="p-3 text-start">التصنيف</th>
                    <th scope="col" className="p-3 text-start">النوع</th>
                    <th scope="col" className="p-3 text-start">التاريخ</th>
                    <th scope="col" className="p-3 text-end">المبلغ</th>
                  </tr>
                </thead>
                {expenses.map((expense) => (
                  <tbody key={expense.id} className="border-b border-[var(--border)] last:border-0">
                    <tr className="align-top">
                      <th scope="row" className="p-3 text-start">
                        <p className="break-words font-bold text-slate-950">{expense.title}</p>
                        {expense.note && <p className="mt-1 break-words font-normal text-[var(--muted-strong)]">{expense.note}</p>}
                      </th>
                      <td className="p-3">{categoryLabels[expense.category]}</td>
                      <td className="p-3">{expenseTypeLabels[expense.expense_type]}</td>
                      <td className="p-3 tabular-nums"><bdi>{expense.incurred_on}</bdi></td>
                      <td className="p-3 text-end font-black tabular-nums">{formatMoney(expense.amount_minor, expense.currency)}</td>
                    </tr>
                    <tr><td colSpan={5} className="px-3 pb-3">
                        {expense.is_vault_linked && (
                          <p className="mt-3 rounded-lg bg-violet-50 p-2 text-xs font-semibold text-violet-800">مصروف خزنة الريسبشن؛ لا يمكن تعديله أو حذفه دون حركة تصحيح معتمدة.</p>
                        )}
                        {!expense.is_vault_linked && (
                          <div className="mt-3 border-t border-slate-100 pt-3">
                            <details>
                              <summary className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-bold text-teal-700 hover:text-teal-800"><Pencil size={14} /> تعديل المصروف</summary>
                              <ActionFeedbackForm action={updateExpense} className="mt-4 space-y-4 rounded-xl bg-slate-50 p-4" submitLabel="حفظ التعديل" pendingLabel="جاري الحفظ..." size="sm"><input type="hidden" name="expense_id" value={expense.id} /><ExpenseFields expense={expense} defaultDate={profitability.end_date} /></ActionFeedbackForm>
                            </details>
                            <details className="mt-2">
                              <summary className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-bold text-rose-700 hover:text-rose-800"><Trash2 size={14} /> حذف المصروف</summary>
                              <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-rose-50 p-3"><span className="text-xs font-semibold text-rose-900">الحذف نهائي ولن يدخل هذا المصروف في حساب الربحية بعد ذلك.</span><ConfirmActionForm action={deleteExpense} ariaLabel="حذف المصروف" confirmMessage={"هل أنت متأكد من حذف المصروف " + expense.title + "؟ الحذف نهائي وسيتم تحديث حساب الربحية."}><input type="hidden" name="expense_id" value={expense.id} /><input type="hidden" name="return_start_date" value={profitability.start_date} /><input type="hidden" name="return_end_date" value={profitability.end_date} /></ConfirmActionForm></div>
                            </details>
                          </div>
                        )}
                    </td></tr>
                  </tbody>
                ))}
              </table>
            </div>
          ) : <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-[var(--muted)]">لا توجد مصروفات مسجلة في هذه الفترة.</div>}
        </CardContent>
      </Card>
    </>
  );
}
