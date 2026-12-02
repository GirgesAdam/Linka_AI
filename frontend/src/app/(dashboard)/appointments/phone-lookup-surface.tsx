"use client";

import { useEffect, useRef, useState, type ReactNode, type FormEvent } from "react";
import type { PhoneLookupState } from "./patient-phone-lookup";

export function PhoneLookupSurface({ fieldName, lookupForm, children }: {
  fieldName: string; lookupForm: ReactNode; children: ReactNode;
}) {
  const [dirty, setDirty] = useState(false);
  const [searching, setSearching] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  function cancelTimer() {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
  }
  useEffect(() => () => { if (timer.current !== null) clearTimeout(timer.current); }, []);
  function onChange(event: FormEvent<HTMLDivElement>) {
    const input = event.target;
    if (!(input instanceof HTMLInputElement)) return;
    cancelTimer();
    setDirty(true);
    setSearching(false);
    if (input.name !== fieldName || !/^01[0125][0-9]{8}$/.test(input.value)) return;
    const form = input.form;
    const value = input.value;
    timer.current = setTimeout(() => {
      if (form?.isConnected && input.value === value && form.checkValidity()) form.requestSubmit();
    }, 450);
  }
  return (
    <div className="min-w-0 space-y-3">
      <div onChange={onChange} onSubmitCapture={() => { cancelTimer(); setDirty(true); setSearching(true); }}>{lookupForm}</div>
      {dirty && <p role="status" className="text-xs text-[var(--muted)]">{searching ? "جارٍ البحث عن العميل..." : "ابحث عن الرقم المحدّث قبل متابعة الحجز."}</p>}
      <div hidden={dirty} className="min-w-0">{children}</div>
    </div>
  );
}
export function PhoneLookupFeedback({ state }: { state: PhoneLookupState }) {
  if (state === "matched" || state === "new" || state === "idle") return null;
  return <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
    {state === "ambiguous" ? "يوجد أكثر من سجل مطابق لهذا الرقم. راجع ملف العميل من صفحة العملاء قبل الحجز."
      : state === "invalid" ? "أدخل رقم هاتف مصري صالحًا من 11 رقمًا."
      : "تعذر التأكد من نتيجة البحث. أعد البحث قبل إنشاء عميل جديد."}
  </p>;
}
