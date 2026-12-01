"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

type Resource = { id: string; label: string };

export function ResourceFilter({ resources, selected, date, branchId, patientId, view }: {
  resources: Resource[];
  selected: string[];
  date: string;
  branchId: string;
  patientId?: string;
  view?: string;
}) {
  const [search, setSearch] = useState("");
  const [checked, setChecked] = useState(selected);
  const matches = resources.filter((resource) => resource.label.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  return (
    <details className="min-w-0 rounded-xl border border-slate-200 bg-white">
      <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-xl px-3 py-2 text-sm font-bold text-slate-700 focus-visible:outline-2 focus-visible:outline-[var(--accent)]">
        <span>اختيار التخصصات والأجهزة</span>
        <span className="text-xs text-[var(--accent-strong)]">{selected.length.toLocaleString("ar-EG")} / {resources.length.toLocaleString("ar-EG")}</span>
      </summary>
      <form method="get" className="space-y-3 border-t border-slate-200 p-3">
        <input type="hidden" name="date" value={date} />
        <input type="hidden" name="branch_id" value={branchId} />
        {patientId && <input type="hidden" name="patient_id" value={patientId} />}
        {view && <input type="hidden" name="view" value={view} />}
        {checked.map((id) => <input key={id} type="hidden" name="column" value={id} />)}
        <Input aria-label="البحث عن تخصص أو جهاز" placeholder="ابحث عن تخصص أو جهاز" value={search} onChange={(event) => setSearch(event.target.value)} />
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" size="sm" onClick={() => setChecked(resources.map((resource) => resource.id))}>اختيار الكل</Button>
          <Button type="button" variant="outline" size="sm" onClick={() => setChecked([])}>إلغاء الاختيار</Button>
        </div>
        <div className="grid max-h-64 gap-2 overflow-y-auto sm:grid-cols-2">
          {matches.map((resource) => (
            <label key={resource.id} className="flex min-h-11 min-w-0 items-center gap-2 rounded-lg border border-slate-200 px-3 text-sm font-semibold text-slate-700">
              <input type="checkbox" checked={checked.includes(resource.id)} onChange={(event) => setChecked((previous) => event.target.checked ? [...previous, resource.id] : previous.filter((id) => id !== resource.id))} />
              <span className="break-words">{resource.label}</span>
            </label>
          ))}
          {!matches.length && <p className="text-sm text-slate-600">لا توجد نتائج.</p>}
        </div>
        <Button type="submit" disabled={!checked.length}>تطبيق الاختيار</Button>
        {!checked.length && <p className="text-xs text-slate-600">اختر تخصصاً أو جهازاً واحداً على الأقل.</p>}
      </form>
    </details>
  );
}
