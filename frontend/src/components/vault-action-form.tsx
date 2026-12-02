"use client";

import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { initialActionFeedbackState, type ActionFeedbackState } from "@/lib/action-feedback";
import { formatMoney } from "@/lib/format";

type Props = {
  action: (prev: ActionFeedbackState, formData: FormData) => Promise<ActionFeedbackState>;
  children: ReactNode;
  confirmMessage: string;
  submitLabel: string;
  pendingLabel: string;
  className?: string;
  disabled?: boolean;
  scope?: string;
  context?: string;
  effect?: "transfer" | "expense" | "funding" | "deposit";
  balance?: number;
  bankBalance?: number;
  currency?: string;
  primary?: boolean;
};

function parseAmount(raw: string) {
  if (!/^\d+(?:\.\d{1,2})?$/.test(raw)) return null;
  const [whole, fraction = ""] = raw.split(".");
  const n = Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

export function VaultActionForm({
  action, children, confirmMessage, submitLabel, pendingLabel, className, disabled,
  scope, context, effect, balance, bankBalance, currency = "EGP", primary,
}: Props) {
  const router = useRouter();
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const intent = useRef<FormData | null>(null);
  const [reviewedBalance, setReviewedBalance] = useState<number | undefined>(undefined);
  const [hasIntent, setHasIntent] = useState(false);
  const [pending, setPending] = useState(false);
  const [amount, setAmount] = useState("");
  const [state, setState] = useState<ActionFeedbackState>(initialActionFeedbackState);
  const [uncertain, setUncertain] = useState(false);
  const [stale, setStale] = useState(false);
  const displayedBalance = uncertain ? reviewedBalance : balance;
  const amountMinor = effect === "transfer" ? displayedBalance ?? null : parseAmount(amount);
  const insufficient = amountMinor !== null && balance !== undefined &&
    (effect === "expense" || effect === "deposit") && amountMinor > balance;
  const after = amountMinor === null || balance === undefined ? null :
    effect === "transfer" ? 0 : effect === "funding" ? balance + amountMinor : balance - amountMinor;
  const replayable = effect === "expense" || effect === "deposit" || effect === "funding";

  function open() {
    if (!uncertain) {
      form.current?.reset();
      setAmount("");
      setState(initialActionFeedbackState);
      setReviewedBalance(balance);
      setStale(false);
    }
    dialog.current?.showModal();
  }
  function close() {
    if (busy.current) return;
    dialog.current?.close();
    trigger.current?.querySelector("button")?.focus();
  }
  async function dispatch(data: FormData, replay: boolean) {
    if (busy.current) return;
    busy.current = true;
    setPending(true);
    try {
      const result = await action(initialActionFeedbackState, data);
      setState(result);
      if (result.notice && !result.error) {
        intent.current = null;
        setHasIntent(false);
        setUncertain(false);
        closeAfterSuccess();
        router.refresh();
      } else {
        const unknown = replay || result.outcome !== "rejected";
        setUncertain(unknown);
        if (!unknown) {
          intent.current = null;
        setHasIntent(false);
          setStale(true);
          router.refresh();
        }
      }
    } catch {
      setState({ notice: null, error: "تعذر الاتصال ولم تتأكد نتيجة العملية.", outcome: "uncertain" });
      setUncertain(true);
    } finally {
      busy.current = false;
      setPending(false);
    }
  }
  function closeAfterSuccess() {
    dialog.current?.close();
    trigger.current?.querySelector("button")?.focus();
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current || uncertain || stale || insufficient) return;
    if (reviewedBalance !== balance) {
      setStale(true);
      setState({ notice: null, error: "تغير الرصيد. أغلق النافذة وراجع البيانات المحدّثة.", outcome: "rejected" });
      return;
    }
    const data = new FormData(event.currentTarget);
    data.set("idempotency_key", crypto.randomUUID());
    if (scope) data.set("vault_scope", scope);
    if (effect === "transfer" && balance !== undefined) data.set("review_balance_minor", String(balance));
    intent.current = data;
    setHasIntent(true);
    void dispatch(data, false);
  }
  return (
    <div className="min-w-0" ref={trigger}>
      <Button type="button" variant={primary ? "default" : "outline"} size="lg" className="w-full whitespace-normal" disabled={disabled && !uncertain} onClick={open}>
        {uncertain ? "نتيجة غير مؤكدة · " + submitLabel : submitLabel}
      </Button>
      {state.notice && <p role="status" className="mt-1 break-words text-xs text-[var(--status-success)]">{state.notice}</p>}
      {uncertain && <p role="alert" className="mt-1 text-xs text-[var(--status-warning)]">راجع نتيجة الحركة قبل تكرارها.</p>}
      <dialog ref={dialog} aria-labelledby={titleId} className="fixed inset-0 m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-lg overflow-y-auto overscroll-contain rounded-2xl border border-[var(--border)] bg-white p-5 text-[var(--text)] shadow-xl backdrop:bg-slate-950/45" onCancel={(e) => { e.preventDefault(); close(); }}>
        <div className="mb-4 flex items-start justify-between gap-3">
          <div><h2 id={titleId} className="text-xl font-bold">{submitLabel}</h2>{context && <p className="mt-1 text-sm text-[var(--muted-strong)]">{context}</p>}</div>
          <Button type="button" variant="ghost" size="sm" disabled={pending} onClick={close}>إغلاق</Button>
        </div>
        <form ref={form} onSubmit={submit} onChange={(e) => setAmount(String(new FormData(e.currentTarget).get("amount") || ""))} className={className}>
          <input type="hidden" name="idempotency_key" defaultValue="" />
          <fieldset disabled={pending || uncertain || stale} className="space-y-3">
            {children}
            <p className="text-sm text-[var(--muted-strong)]">{confirmMessage}</p>
            {!uncertain && balance !== undefined && <dl className="space-y-2 rounded-xl bg-[var(--surface-2)] p-3 text-sm">
              <div className="flex justify-between gap-2"><dt>الرصيد الحالي</dt><dd className="font-bold tabular-nums">{formatMoney(balance, currency)}</dd></div>
              {amountMinor !== null && <div className="flex justify-between gap-2"><dt>المبلغ</dt><dd className="font-bold tabular-nums">{formatMoney(amountMinor, currency)}</dd></div>}
              {after !== null && !insufficient && <div className="flex justify-between gap-2 border-t border-[var(--border)] pt-2"><dt>الرصيد المتوقع بعد النجاح</dt><dd className="font-bold tabular-nums">{formatMoney(after, currency)}</dd></div>}
              {effect === "deposit" && bankBalance !== undefined && amountMinor !== null && !insufficient && <div className="flex justify-between gap-2"><dt>البنك المتوقع</dt><dd className="font-bold tabular-nums">{formatMoney(bankBalance + amountMinor, currency)}</dd></div>}
              <p className="text-xs text-[var(--muted-strong)]">معاينة فقط؛ النتيجة النهائية يحددها الخادم.</p>
            </dl>}
            {insufficient && <p role="alert" className="text-sm text-[var(--status-danger)]">الرصيد غير كافٍ.</p>}
          </fieldset>
          {state.error && <p role="alert" className="my-2 rounded-lg bg-[var(--status-warning-soft)] p-3 text-sm text-[var(--status-warning)]">{state.error}</p>}
          {uncertain ? <div className="space-y-2">
            <p className="text-sm font-bold">الطلب الأصلي: {submitLabel}{amountMinor !== null ? " · " + formatMoney(amountMinor, currency) : ""}</p>
            <p className="text-sm">لم تتأكد النتيجة. راجع سجل الحركات مع الإدارة قبل تسجيل حركة أخرى مماثلة. لا توجد واجهة استعادة مؤكدة لهذه الحركة.</p>
            <Button type="button" variant="outline" disabled={pending} onClick={() => router.refresh()}>تحديث الأرصدة والسجل</Button>
            {replayable && <Button type="button" disabled={pending || !hasIntent} onClick={() => { if (intent.current) void dispatch(intent.current, true); }}>إعادة نفس الطلب بالمفتاح الأصلي</Button>}
            {!replayable && <p className="text-xs">لا تعِد إرسال هذه الحركة تلقائيًا؛ قد يتغير المبلغ أو حالة المراجعة.</p>}
          </div> : <Button type="submit" size="lg" className="mt-3 w-full bg-[var(--accent-strong)]" disabled={pending || stale || insufficient || (effect !== undefined && (amountMinor === null || amountMinor <= 0))}>
            {pending ? pendingLabel : submitLabel}
          </Button>}
        </form>
      </dialog>
    </div>
  );
}
