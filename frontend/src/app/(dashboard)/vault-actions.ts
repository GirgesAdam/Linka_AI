"use server";

import { revalidatePath } from "next/cache";
import { actionFeedbackFailure, type ActionFeedbackState } from "@/lib/action-feedback";
import { TiaApiError, tiaRequest } from "@/lib/tia/api";
import { getAppContext } from "@/lib/tia/workspace";
import { formatMoney } from "@/lib/format";
import type { ReceptionVault } from "@/lib/vault";

class VaultInputError extends Error {}
function vaultFailure(error: unknown, fallback: string): ActionFeedbackState {
  const rejected = error instanceof VaultInputError || (error instanceof TiaApiError &&
    [400, 401, 403, 404, 409, 422].includes(error.status) &&
    !/could not confirm/i.test(error.technicalMessage || ""));
  return rejected ? { ...actionFeedbackFailure(error, fallback), outcome: "rejected" } : { notice: null, error: fallback, outcome: "uncertain" };
}

// A stale browser must not send an operation in a newly selected workspace.
// This is a UI context guard; existing API authorization remains authoritative.
async function checkContext(data: FormData) {
  const expected = String(data.get("vault_scope") || "");
  if (!expected) return; // retain compatibility with existing callers
  const { me, workspace } = await getAppContext();
  if (expected !== workspace.workspace_id + ":" + me.user.id || workspace.is_demo) {
    throw new VaultInputError("تغيرت العيادة أو المستخدم. حدّث الصفحة قبل التنفيذ.");
  }
}

const vaultKinds = new Set(["reception", "main_cash", "main_bank"]);
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function moneyMinor(value: FormDataEntryValue | null): number {
  const raw = String(value ?? "").trim();
  if (!/^\d+(?:\.\d{1,2})?$/.test(raw)) throw new VaultInputError("راجع قيمة المبلغ المدخلة.");
  const [whole, fraction = ""] = raw.split(".");
  const amount = Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  if (!Number.isSafeInteger(amount) || amount <= 0) {
    throw new VaultInputError("المبلغ غير صالح.");
  }
  return amount;
}

function branchId(formData: FormData) {
  const value = String(formData.get("branch_id") || "");
  if (!uuidPattern.test(value)) throw new VaultInputError("يجب اختيار فرع صحيح.");
  return value;
}

function idempotencyKey(formData: FormData) {
  const value = String(formData.get("idempotency_key") || "");
  if (!uuidPattern.test(value)) throw new VaultInputError("تعذر تحديد العملية. حدّث الصفحة وحاول مرة أخرى.");
  return value;
}

function refreshFinanceAndReception() {
  revalidatePath("/dashboard");
  revalidatePath("/finance");
}

export async function transferReceptionBalance(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    const branch = branchId(formData);
    const reviewed = formData.get("review_balance_minor");
    if (reviewed !== null) {
      const vaults = await tiaRequest<ReceptionVault[]>("/vault/reception");
      const current = vaults.find((v) => v.branch_id === branch);
      if (!current?.activated || current.balance_minor <= 0 || String(current.balance_minor) !== String(reviewed)) {
        throw new VaultInputError("تغير رصيد الفرع منذ المراجعة. حدّث الصفحة وراجع المبلغ مجددًا.");
      }
    }
    const result = await tiaRequest<{ amount_minor: number; currency: string }>("/vault/reception/" + branch + "/transfer", {
      method: "POST",
      body: JSON.stringify({ idempotency_key: idempotencyKey(formData) }),
    });
    refreshFinanceAndReception();
    return { notice: "تم توريد العهدة إلى الخزنة الرئيسية بنجاح." + (Number.isSafeInteger(result?.amount_minor) ? " المبلغ الفعلي: " + formatMoney(result.amount_minor, result.currency) : ""), error: null };
  } catch (error) {
    return vaultFailure(error, "تعذر تأكيد نتيجة التوريد. حدّث الرصيد قبل إعادة المحاولة.");
  }
}

export async function recordReceptionExpense(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    const branch = branchId(formData);
    const description = String(formData.get("description") || "").trim();
    if (!description || description.length > 200) throw new VaultInputError("الوصف مطلوب ويجب ألا يتجاوز 200 حرف.");
    const amount_minor = moneyMinor(formData.get("amount"));
    await tiaRequest("/vault/reception/" + branch + "/expenses", {
      method: "POST",
      body: JSON.stringify({
        amount_minor, description, idempotency_key: idempotencyKey(formData),
      }),
    });
    refreshFinanceAndReception();
    return { notice: "تم تسجيل المصروف وخصم المبلغ من خزنة الريسبشن.", error: null };
  } catch (error) {
    return vaultFailure(error, "تعذر تأكيد نتيجة المصروف. حدّث الرصيد قبل إعادة المحاولة.");
  }
}

export async function recordVaultFunding(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    const kind = String(formData.get("kind") || "");
    if (!vaultKinds.has(kind)) throw new VaultInputError("نوع الخزنة غير صالح.");
    const rawBranch = String(formData.get("branch_id") || "");
    if (kind !== "reception" && rawBranch) throw new VaultInputError("الخزنة الرئيسية لا تتبع فرعًا.");
    const path = kind === "reception"
      ? "/vault/reception/" + branchId(formData) + "/funding"
      : "/vault/treasury/" + kind + "/funding";
    const amount_minor = moneyMinor(formData.get("amount"));
    const note = String(formData.get("note") || "").trim();
    if (amount_minor > 1_000_000_000_000 || note.length > 500) throw new VaultInputError("راجع المبلغ والملاحظات.");
    await tiaRequest(path, {
      method: "POST",
      body: JSON.stringify({ amount_minor, note: note || null, idempotency_key: idempotencyKey(formData) }),
    });
    refreshFinanceAndReception();
    return { notice: "تمت إضافة الأموال إلى الخزنة دون تسجيل إيراد.", error: null };
  } catch (error) {
    return vaultFailure(error, "تعذر تأكيد إضافة الأموال. حدّث الرصيد قبل إعادة المحاولة.");
  }
}

export async function recordMainBankDeposit(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    await tiaRequest("/vault/treasury/bank-deposits", {
      method: "POST",
      body: JSON.stringify({
        amount_minor: moneyMinor(formData.get("amount")),
        idempotency_key: idempotencyKey(formData),
      }),
    });
    refreshFinanceAndReception();
    return { notice: "تم توريد الكاش إلى البنك.", error: null };
  } catch (error) {
    return vaultFailure(error, "تعذر تأكيد التوريد إلى البنك. حدّث الرصيد قبل إعادة المحاولة.");
  }
}

export async function resolvePendingVaultPayment(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    const pending_id = String(formData.get("pending_id") || "");
    if (!uuidPattern.test(pending_id)) throw new VaultInputError("الحركة المالية المطلوبة غير صالحة.");
    const branch_id = branchId(formData);
    const explanation = String(formData.get("explanation") || "").trim();
    if (explanation.length < 8 || explanation.length > 500) {
      throw new VaultInputError("اكتب سبب المراجعة والمستند الذي يثبت ملكية الفرع (8–500 حرف).");
    }
    await tiaRequest("/vault/pending-payments/" + pending_id + "/resolve", {
      method: "POST",
      body: JSON.stringify({ branch_id, explanation }),
    });
    refreshFinanceAndReception();
    return {
      notice: "تمت مراجعة الدفعة وترحيلها إلى الفرع الذي تثبته سجلات التخصيص.",
      error: null,
    };
  } catch (error) {
    return vaultFailure(error, "تعذر تأكيد التسوية. حدّث الصفحة قبل إعادة المحاولة.");
  }
}


export async function reviewElectronicOpeningReceipt(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    const pending_id = String(formData.get("pending_id") || "");
    if (!uuidPattern.test(pending_id)) throw new VaultInputError("مرجع الدفعة غير صالح.");
    const outcome = String(formData.get("outcome") || "");
    if (outcome !== "included_in_opening" && outcome !== "requires_accounting_decision") {
      throw new VaultInputError("اختر نتيجة المراجعة.");
    }
    const explanation = String(formData.get("explanation") || "").trim();
    if (explanation.length < 8 || explanation.length > 500) {
      throw new VaultInputError("اكتب دليل التسوية (8–500 حرف).");
    }
    await tiaRequest("/vault/pending-payments/" + pending_id + "/electronic-opening-review", {
      method: "POST",
      body: JSON.stringify({ outcome, explanation }),
    });
    refreshFinanceAndReception();
    return {
      notice: outcome === "included_in_opening"
        ? "تم توثيق أن المبلغ مشمول في رصيد افتتاحي تاريخي مسجل، دون إضافة تحصيل جديد."
        : "تم توثيق الحالة كمعلقة لقرار محاسبي، دون ترحيل أي مبلغ.",
      error: null,
    };
  } catch (error) {
    return vaultFailure(error, "لم تُؤكَّد المراجعة؛ حدّث البيانات قبل المحاولة.");
  }
}


export async function retryEligibleElectronicReceipt(
  _previous: ActionFeedbackState, formData: FormData,
): Promise<ActionFeedbackState> {
  try {
    await checkContext(formData);
    const pending_id = String(formData.get("pending_id") || "");
    if (!uuidPattern.test(pending_id)) throw new VaultInputError("مرجع الدفعة غير صالح.");
    const explanation = String(formData.get("explanation") || "").trim();
    if (explanation.length < 8 || explanation.length > 500) {
      throw new VaultInputError("اكتب مبرر إعادة الترحيل (8–500 حرف).");
    }
    await tiaRequest("/vault/pending-payments/" + pending_id + "/electronic-retry", {
      method: "POST", body: JSON.stringify({ explanation }),
    });
    refreshFinanceAndReception();
    return {
      notice: "تم ترحيل الدفعة الإلكترونية المؤهلة مرة واحدة بعد مراجعة تاريخ التفعيل.",
      error: null,
    };
  } catch (error) {
    return vaultFailure(error, "تعذر تأكيد الترحيل؛ حدّث الرصيد قبل إعادة المحاولة.");
  }
}
