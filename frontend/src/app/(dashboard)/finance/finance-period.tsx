import { CalendarRange } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

export type FinanceSearchParams = { start_date?: string; end_date?: string; notice?: string };
type Period = { start_date: string; end_date: string };

export function financePeriodQuery(params: FinanceSearchParams) {
  const query = new URLSearchParams();
  for (const name of ["start_date", "end_date"] as const) {
    const value = params[name];
    if (value && /^\d{4}-\d{2}-\d{2}$/.test(value)) query.set(name, value);
  }
  return query.size ? `?${query}` : "";
}

export function FinancePeriod({ period }: { period: Period }) {
  return (
    <Card className="mb-5">
      <CardContent className="py-4">
        <form method="GET" aria-label="الفترة المالية" className="flex flex-wrap items-end gap-3">
          <label className="text-sm font-semibold">من<Input name="start_date" type="date" max={period.end_date} defaultValue={period.start_date} /></label>
          <label className="text-sm font-semibold">إلى<Input name="end_date" type="date" min={period.start_date} defaultValue={period.end_date} /></label>
          <Button type="submit" variant="outline"><CalendarRange size={16} aria-hidden="true" />تطبيق الفترة</Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function ExpenseNotice({ notice }: { notice?: string }) {
  if (notice === "delete_failed") {
    return <p role="alert" className="mb-5 rounded-xl bg-red-50 px-4 py-3 text-sm font-bold text-red-700">تعذر حذف المصروف. حدّث الصفحة وحاول مرة أخرى.</p>;
  }
  if (notice === "expense_deleted") {
    return <p role="status" className="mb-5 rounded-xl bg-emerald-50 px-4 py-3 text-sm font-bold text-emerald-800">تم حذف المصروف بنجاح، وتم تحديث حسابات الربحية.</p>;
  }
  return null;
}
