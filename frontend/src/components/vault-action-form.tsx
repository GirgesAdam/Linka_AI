"use client";

import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { initialActionFeedbackState, type ActionFeedbackState } from "@/lib/action-feedback";
import { formatMoney } from "@/lib/format";
import { clearVaultIntent, persistVaultIntent, readVaultIntent, subscribeVaultIntent, vaultIntentFormData, type VaultIntent } from "@/lib/vault-intents";

type Props = {
  action: (prev: ActionFeedbackState, formData: FormData) => Promise<ActionFeedbackState>;
  children: ReactNode;
  confirmMessage: string;
  submitLabel: string;
  pendingLabel: string;
  className?: string;
  disabled?: boolean;
  scope?: string;
  intentScope?: string;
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
  scope, intentScope, context, effect, balance, bankBalance, currency = "EGP", primary,
}: Props) {
  const router = useRouter();
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const intent = useRef<VaultIntent | null>(null);
  const [intentRecord, setIntentRecord] = useState<VaultIntent | null>(null);
  const [reviewedBalance, setReviewedBalance] = useState<number | undefined>(undefined);
  const [hasIntent, setHasIntent] = useState(false);
  const [pending, setPending] = useState(false);
  const [amount, setAmount] = useState("");
  const [state, setState] = useState<ActionFeedbackState>(initialActionFeedbackState);
  const [uncertain, setUncertain] = useState(false);
  const [stale, setStale] = useState(false);
  const savedFields = Object.fromEntries(intentRecord?.fields ?? []);
  const savedAmount = parseAmount(String(savedFields.amount || ""));
  const displayedBalance = uncertain ? reviewedBalance : balance;
  const amountMinor = effect === "transfer" ? displayedBalance ?? null : uncertain ? savedAmount : parseAmount(amount);
  const insufficient = amountMinor !== null && balance !== undefined &&
    (effect === "expense" || effect === "deposit") && amountMinor > balance;
  const after = amountMinor === null || balance === undefined ? null :
    effect === "transfer" ? 0 : effect === "funding" ? balance + amountMinor : balance - amountMinor;
  const replayable = true;

  const restoreIntent = useCallback((saved: VaultIntent) => {
    intent.current = saved;
    setIntentRecord(saved);
    setHasIntent(true);
    setUncertain(true);
    const expected = Number(saved.fields.find(([name]) => name === "expected_balance_minor")?.[1]);
    setReviewedBalance(Number.isSafeInteger(expected) && expected > 0 ? expected : undefined);
    setState({ notice: null, error: "هناك عملية مالية محفوظة لم تتأكد نتيجتها. استعد نفس الطلب للتحقق من السجل دون إنشاء حركة جديدة.", outcome: "uncertain" });
  }, []);

  useEffect(() => {
    intent.current = null;
    setStale(false);
    setAmount("");
    setIntentRecord(null);
    setHasIntent(false);
    setUncertain(false);
    setReviewedBalance(undefined);
    setState(initialActionFeedbackState);
    if (!intentScope) return;
    const saved = readVaultIntent(intentScope);
    if (saved) restoreIntent(saved);
    return subscribeVaultIntent(intentScope, (next) => {
      if (next) {
        if (!intent.current || intent.current.fields.find(([name]) => name === "idempotency_key")?.[1] === next.fields.find(([name]) => name === "idempotency_key")?.[1]) {
          restoreIntent(next);
        }
      } else if (intent.current) {
        setState({ notice: null, error: "تم تحديث حالة الطلب في تبويب آخر. استخدم نفس الطلب للتحقق قبل بدء حركة جديدة.", outcome: "uncertain" });
      }
    });
  }, [intentScope, restoreIntent]);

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
  async function dispatch(saved: VaultIntent) {
    if (busy.current) return;
    busy.current = true;
    setPending(true);
    try {
      const result = await action(initialActionFeedbackState, vaultIntentFormData(saved));
      setState(result);
      if (result.notice && !result.error) {
        clearVaultIntent(saved.scope, String(saved.fields.find(([name]) => name === "idempotency_key")?.[1] || ""));
        intent.current = null;
        setIntentRecord(null);
        setHasIntent(false);
        setUncertain(false);
        closeAfterSuccess();
        router.refresh();
      } else {
        const unknown = result.outcome !== "rejected";
        setUncertain(unknown);
        if (!unknown) {
          clearVaultIntent(saved.scope, String(saved.fields.find(([name]) => name === "idempotency_key")?.[1] || ""));
          intent.current = null;
          setIntentRecord(null);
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
    if (!intentScope) {
      setState({ notice: null, error: "تعذر تحديد نطاق حفظ العملية؛ لم يتم إرسال أي طلب مالي.", outcome: "rejected" });
      return;
    }
    const existing = readVaultIntent(intentScope);
    if (existing) {
      restoreIntent(existing);
      dialog.current?.showModal();
      return;
    }
    const data = new FormData(event.currentTarget);
    data.set("idempotency_key", crypto.randomUUID());
    if (scope) data.set("vault_scope", scope);
    if (effect === "transfer" && balance !== undefined) data.set("expected_balance_minor", String(balance));
    const saved = persistVaultIntent(intentScope, submitLabel, data);
    if (!saved) {
      setState({ notice: null, error: "تعذر حفظ الطلب المالي محليًا؛ لم يتم إرساله. تحقق من إعدادات تخزين المتصفح ثم أعد المحاولة.", outcome: "rejected" });
      return;
    }
    intent.current = saved;
    setIntentRecord(saved);
    setHasIntent(true);
    void dispatch(saved);
  }
  return (
    <div className="min-w-0" ref={trigger}>
      <Button type="button" variant={primary ? "default" : "outline"} size="lg" className="w-full whitespace-normal" disabled={disabled && !uncertain} onClick={open}>
        {uncertain ? "نتيجة غير مؤكدة · " + submitLabel : submitLabel}
      </Button>
      {state.notice && <p role="status" className="mt-1 break-words text-xs text-[var(--status-success)]">{state.notice}</p>}
      {uncertain && <p role="alert" className="mt-1 text-xs font-semibold text-[var(--status-warning)]">توجد عملية محفوظة على هذا الحساب وتحتاج تحققًا.</p>}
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
            <p className="text-sm font-bold">الطلب الأصلي: {intentRecord?.operation || submitLabel}{amountMinor !== null ? " · " + formatMoney(amountMinor, currency) : ""}</p>
            <p className="break-all text-xs text-[var(--muted-strong)]">مرجع الطلب: {String(savedFields.idempotency_key || "").slice(-8)}</p>
            <p className="text-sm">لم تتأكد النتيجة. الاستعادة تعيد نفس البيانات والمفتاح؛ الخادم يفحص السجلات تحت أقفال الحساب قبل أي كتابة. عدم ظهور سجل في قراءة منفصلة لا يُعد دليل فشل.</p>
            <Button type="button" variant="outline" disabled={pending} onClick={() => router.refresh()}>تحديث الأرصدة والسجل</Button>
            {replayable && <Button type="button" disabled={pending || !hasIntent} onClick={() => { if (intent.current) void dispatch(intent.current); }}>التحقق واستعادة نفس العملية</Button>}
          </div> : <Button type="submit" size="lg" className="mt-3 w-full bg-[var(--accent-strong)]" disabled={pending || stale || insufficient || (effect !== undefined && (amountMinor === null || amountMinor <= 0))}>
            {pending ? pendingLabel : submitLabel}
          </Button>}
        </form>
      </dialog>
    </div>
  );
}
