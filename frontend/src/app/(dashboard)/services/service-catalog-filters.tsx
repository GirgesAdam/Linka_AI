"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ListFilter, Search } from "lucide-react";

const categories = [
  { value: "all", label: "كل الفئات" },
  { value: "laser", label: "ليزر" },
  { value: "dermatology", label: "جلدية" },
  { value: "slimming", label: "تخسيس" },
] as const;

const readinessOptions = [
  { value: "all", label: "كل الحالات" },
  { value: "ready", label: "جاهزة للحجز" },
  { value: "incomplete", label: "إعداد ناقص" },
  { value: "inactive", label: "متوقفة" },
] as const;

function FilterButton({
  active,
  children,
  onClick,
}: {
  active: boolean;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={
        "rounded-full border px-3 py-2 text-xs font-bold transition " +
        (active
          ? "border-[var(--interactive)] bg-[var(--interactive-soft)] text-[var(--interactive-strong)]"
          : "border-[var(--border)] bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50")
      }
    >
      {children}
    </button>
  );
}

export function ServiceCatalogFilters({ children }: { children: ReactNode }) {
  const catalogRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<(typeof categories)[number]["value"]>("all");
  const [readiness, setReadiness] = useState<(typeof readinessOptions)[number]["value"]>("all");
  const [visibleCount, setVisibleCount] = useState<number | null>(null);
  const [totalCount, setTotalCount] = useState<number | null>(null);

  useEffect(() => {
    const root = catalogRef.current;
    if (!root) return;

    const normalizedQuery = query.trim().toLocaleLowerCase();
    const cards = Array.from(root.querySelectorAll<HTMLElement>("[data-service-card]"));
    let visible = 0;

    for (const card of cards) {
      const matchesQuery = !normalizedQuery
        || (card.dataset.search || "").toLocaleLowerCase().includes(normalizedQuery);
      const matchesCategory = category === "all" || card.dataset.category === category;
      const matchesReadiness = readiness === "all" || card.dataset.readiness === readiness;
      const shouldShow = matchesQuery && matchesCategory && matchesReadiness;
      card.hidden = !shouldShow;
      card.style.display = shouldShow ? "" : "none";
      if (shouldShow) visible += 1;
    }

    for (const group of Array.from(root.querySelectorAll<HTMLElement>("[data-service-group]"))) {
      const hasVisibleCards = group.querySelectorAll("[data-service-card]:not([hidden])").length > 0;
      group.hidden = !hasVisibleCards;
      group.style.display = hasVisibleCards ? "" : "none";
    }

    setTotalCount(cards.length);
    setVisibleCount(visible);
  }, [query, category, readiness]);

  return (
    <section className="space-y-4">
      <div className="rounded-2xl border border-[var(--border)] bg-white p-4 shadow-sm">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <label className="relative block min-w-0 flex-1">
            <Search className="absolute right-3 top-3 text-slate-400" size={16} />
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="ابحث عن خدمة أو جهاز..."
              aria-label="ابحث عن خدمة أو جهاز"
              className="form-control h-11 min-h-11 w-full pr-9"
            />
          </label>
          <div className="text-xs font-semibold text-[var(--muted)]" aria-live="polite">
            {visibleCount === null ? "جاري تجهيز القائمة..." : visibleCount + " خدمة"}
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <span className="ml-1 text-xs font-black text-slate-500">الفئة</span>
          {categories.map((item) => (
            <FilterButton key={item.value} active={category === item.value} onClick={() => setCategory(item.value)}>
              {item.label}
            </FilterButton>
          ))}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="ml-1 inline-flex items-center gap-1 text-xs font-black text-slate-500">
            <ListFilter size={13} /> حالة الإعداد
          </span>
          {readinessOptions.map((item) => (
            <FilterButton key={item.value} active={readiness === item.value} onClick={() => setReadiness(item.value)}>
              {item.label}
            </FilterButton>
          ))}
        </div>
      </div>

      <div ref={catalogRef} className="space-y-6">
        {children}
        {visibleCount === 0 && totalCount !== null && totalCount > 0 ? (
          <div className="rounded-2xl border border-dashed border-[var(--border)] bg-white px-5 py-12 text-center">
            <div className="font-black text-slate-900">لا توجد خدمات مطابقة</div>
            <p className="mt-1 text-sm text-[var(--muted)]">غيّر عبارة البحث أو الفلاتر الحالية لعرض خدمات أخرى.</p>
          </div>
        ) : null}
      </div>
    </section>
  );
}
