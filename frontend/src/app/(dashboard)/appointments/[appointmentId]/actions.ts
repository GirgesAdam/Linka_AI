"use server";

import { revalidatePath } from "next/cache";
import { redirect, unstable_rethrow } from "next/navigation";
import { TiaApiError, tiaRequest } from "@/lib/tia/api";
import type { Appointment, AppointmentOperationsDetail, AppointmentPaymentSummary } from "@/lib/types";
import { checkoutReviewKey, type FinancialOutcome } from "./financial-intent";
import { operationIdempotencyKey } from "@/lib/tia/operation-idempotency";

function refreshAppointmentViews(appointmentId: string, patientId?: string) {
  revalidatePath("/appointments");
  revalidatePath("/doctors");
  revalidatePath(`/appointments/${appointmentId}`);
  if (patientId) revalidatePath(`/patients/${patientId}`);
  revalidatePath("/dashboard");
  revalidatePath("/finance");
  revalidatePath("/analytics");
}

export async function updateLaserPulses(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const pulsesUsed = Number(String(formData.get("pulses_used") || ""));
  if (!appointmentId || !Number.isInteger(pulsesUsed) || pulsesUsed < 0) return;
  try {
    await tiaRequest(`/booking/appointments/${appointmentId}/laser-usage`, {
      method: "PUT",
      body: JSON.stringify({ pulses_used: pulsesUsed }),
    });
  } catch (error) {
    unstable_rethrow(error);
    const message =
      error instanceof TiaApiError
        ? error.message
        : "ØªØ¹Ø°Ø± Ø­ÙØ¸ Ø§Ø³ØªÙ‡Ù„Ø§Ùƒ Ø§Ù„Ù€Pulses. Ø­Ø§ÙˆÙ„ Ù…Ø±Ø© Ø£Ø®Ø±Ù‰.";
    redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(message)}`);
  }
  refreshAppointmentViews(appointmentId, patientId || undefined);
  redirect(`/appointments/${appointmentId}?visit_saved=pulse_usage`);
}

export async function confirmAppointment(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  if (!appointmentId) return;
  await tiaRequest(`/booking/appointments/${appointmentId}/confirm`, { method: "POST" });
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

export async function updateAppointmentStatus(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const status = String(formData.get("status") || "");
  if (!appointmentId || !status) return;
  await tiaRequest(`/booking/appointments/${appointmentId}/status`, {
    method: "POST",
    body: JSON.stringify({ status }),
  });
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

export type AppointmentServiceChangeState = { ok: boolean; error: string | null };

export type AppointmentEditAvailabilitySlot = {
  start_at: string;
  end_at: string;
};

export type AppointmentEditAvailabilityResult = {
  ok: boolean;
  message: string;
  timezone: string;
  slots: AppointmentEditAvailabilitySlot[];
};

type AppointmentEditAvailabilityResponse = {
  timezone: string;
  slots: AppointmentEditAvailabilitySlot[];
};

export async function getAppointmentEditAvailability(input: {
  appointmentId: string;
  branchId: string;
  serviceId: string;
  doctorId: string;
  date: string;
  laserDeviceKey?: string;
}): Promise<AppointmentEditAvailabilityResult> {
  const appointmentId = input.appointmentId.trim();
  const branchId = input.branchId.trim();
  const serviceId = input.serviceId.trim();
  const doctorId = input.doctorId.trim();
  const date = input.date.trim();
  if (!appointmentId || !branchId || !serviceId || !doctorId || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    return {
      ok: false,
      message: "بيانات الموعد أو الخدمة أو الدكتور غير مكتملة.",
      timezone: "Africa/Cairo",
      slots: [],
    };
  }

  try {
    const query = new URLSearchParams({
      branch_id: branchId,
      service_id: serviceId,
      doctor_id: doctorId,
      date,
      exclude_appointment_id: appointmentId,
      allow_immediate: "true",
    });
    if (input.laserDeviceKey) query.set("laser_device_key", input.laserDeviceKey);
    const response = await tiaRequest<AppointmentEditAvailabilityResponse>(
      `/booking/availability?${query.toString()}`,
    );
    return {
      ok: true,
      message: response.slots.length ? "" : "مفيش مواعيد متاحة للاختيارات دي في اليوم المحدد.",
      timezone: response.timezone,
      slots: response.slots,
    };
  } catch (error) {
    unstable_rethrow(error);
    return {
      ok: false,
      message: error instanceof Error ? error.message : "تعذر تحميل المواعيد المتاحة.",
      timezone: "Africa/Cairo",
      slots: [],
    };
  }
}

function serviceChangeError(error: unknown) {
  if (!(error instanceof TiaApiError)) return "تعذر تعديل الموعد. حاول مرة أخرى.";
  const detail = error.technicalMessage || "";
  if (detail.includes("laser device cannot be changed after actual pulse usage has been recorded")) {
    return "?? ???? ????? ???? ?????? ??? ????? ??? ???Pulses ????????? ?????? ??? ?????? ??????.";
  }
  if (detail.includes("product line items that require staff review before rescheduling")) {
    return "الموعد يحتوي على بنود منتجات تحتاج مراجعة الموظف قبل إعادة الجدولة. راجع بنود المنتجات أولاً.";
  }
  if (detail.includes("proposed primary service is already attached")) {
    return "الخدمة المختارة موجودة بالفعل كخدمة إضافية في نفس الموعد. احذفها من الخدمات الإضافية أولاً أو اختار خدمة أساسية مختلفة.";
  }
  if (detail.includes("incompatible with an existing additional service category")) {
    return "لا يمكن تغيير الخدمة الأساسية لأن هناك خدمة إضافية من فئة مختلفة. راجع الخدمات الإضافية أولاً.";
  }
  if (detail.includes("doctor cannot perform an existing additional service")) {
    return "الدكتور المختار لا يقدم إحدى الخدمات الإضافية الموجودة في الموعد. اختار دكتوراً مناسباً أو راجع الخدمات الإضافية.";
  }
  if (detail.includes("laser device is incompatible with an existing additional service")) {
    return "جهاز الليزر المختار لا يتوافق مع إحدى الخدمات الإضافية المرتبطة بالموعد. راجع جهاز الخدمة الأساسية والخدمات الإضافية.";
  }
  if (detail.includes("currency is incompatible with an existing additional service")) {
    return "عملة الخدمة الأساسية الجديدة لا تتوافق مع إحدى الخدمات الإضافية الموجودة. راجع تسعير الخدمات قبل الحفظ.";
  }
  if (detail.includes("existing additional service is missing")) {
    return "تعذر التحقق من إحدى الخدمات الإضافية المرتبطة بالموعد. راجع بيانات الزيارة قبل تعديلها.";
  }
  if (detail.includes("same service category")) {
    return "الميعاد ده غير متاح لأن فيه جلسة تانية في نفس فئة الخدمات خلال نفس الوقت. اختار وقت مختلف.";
  }
  if (
    detail.includes("not available for the selected service/device with the selected doctor") ||
    detail.includes("Requested appointment time is not available")
  ) {
    return "الخدمة أو الجهاز أو الدكتور مش متاحين في الوقت المختار. اختار وقت مختلف أو دكتور تاني.";
  }
  if (detail.includes("another appointment") || detail.includes("already booked at this time")) {
    return "فيه تعارض مع موعد تاني للدكتور أو الجهاز في الوقت ده. اختار وقت مختلف.";
  }
  if (detail.includes("not assigned") || detail.includes("does not provide")) {
    return "الدكتور المختار غير متاح لتنفيذ الخدمة دي. اختار دكتور تاني للخدمة.";
  }
  if (detail.includes("device") && detail.includes("price")) {
    return "سعر جهاز الليزر المختار غير مفعّل للخدمة دي.";
  }
  return error.message;
}

export async function changeAppointmentService(
  _previous: AppointmentServiceChangeState,
  formData: FormData,
): Promise<AppointmentServiceChangeState> {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const serviceId = String(formData.get("service_id") || "");
  const doctorId = String(formData.get("doctor_id") || "").trim();
  const laserDeviceKey = String(formData.get("laser_device_key") || "").trim();
  const startAt = String(formData.get("start_at") || "").trim();
  if (!appointmentId || !serviceId || !doctorId) {
    return { ok: false, error: "اختار الخدمة والدكتور قبل الحفظ." };
  }
  try {
    await tiaRequest(`/booking/appointments/${appointmentId}/service`, {
      method: "POST",
      body: JSON.stringify({
        service_id: serviceId,
        doctor_id: doctorId,
        laser_device_key: laserDeviceKey || null,
        start_at: startAt || null,
      }),
    });
    refreshAppointmentViews(appointmentId, patientId || undefined);
    return { ok: true, error: null };
  } catch (error) {
    unstable_rethrow(error);
    return { ok: false, error: serviceChangeError(error) };
  }
}

export async function cancelAppointment(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const overridePolicy = formData.get("override_policy") === "1" || formData.get("override_policy") === "on";
  if (!appointmentId) return;
  await tiaRequest(`/booking/appointments/${appointmentId}/cancel`, {
    method: "POST",
    body: JSON.stringify({ reason: "تم إلغاء الموعد يدويًا من لوحة المواعيد", override_policy: overridePolicy }),
  });
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

function moneyToMinor(raw: string) {
  const normalized = raw.trim().replace(",", ".");
  if (!/^\d+(?:\.\d{1,2})?$/.test(normalized)) throw new Error("Ø§ÙƒØªØ¨ Ù…Ø¨Ù„Øº ØµØ­ÙŠØ­ Ø¨Ø­Ø¯ Ø£Ù‚ØµÙ‰ Ø±Ù‚Ù…ÙŠÙ† Ø¹Ø´Ø±ÙŠÙŠÙ†.");
  const [whole, fraction = ""] = normalized.split(".");
  return Number(whole) * 100 + Number((fraction + "00").slice(0, 2));
}

function financialFailure(error: unknown, replay: boolean): FinancialOutcome {
  if (error instanceof TiaApiError && error.status === 409 && /financial_review_stale/.test(error.technicalMessage || "")) {
    return { status: "rejected", message: "تغيّر الحساب ولم تُسجّل العملية القديمة. راجع الحساب المحدّث." };
  }
  // A replay with no confirmed success stays unresolved: authentication, transport,
  // idempotency mismatches and other errors cannot prove the earlier attempt failed.
  if (!replay && error instanceof TiaApiError && [400, 401, 403, 404, 409, 422].includes(error.status)
      && !/idempotency|different checkout|different refund/i.test(error.technicalMessage || "")) {
    return { status: "rejected", message: error.message };
  }
  return { status: "uncertain", message: "لم نتأكد من نتيجة العملية. تحقق من نفس الطلب قبل تسجيل عملية جديدة." };
}

async function submitFinancialOperation(formData: FormData, path: string, prefix: string, payload: object, appointmentId: string, patientId: string, refund: boolean): Promise<FinancialOutcome> {
  const replay = formData.get("replay_uncertain") === "true";
  const verifyOnly = formData.get("verify_only") === "true";
  const key = operationIdempotencyKey(formData, prefix);
  const body = JSON.stringify(payload);
  const review = String(formData.get("financial_review") || "");
  const summaryPath = "/payments/appointments/" + appointmentId;
  try {
    if (replay || verifyOnly) {
      const receipt = await tiaRequest<{ status: "committed" | "unknown" }>(path + "/recovery", {
        method: "POST", headers: { "Idempotency-Key": key }, body,
      });
      if (receipt.status === "committed") {
        refreshAppointmentViews(appointmentId, patientId || undefined);
        return { status: "success", message: "تم تأكيد تسجيل العملية السابقة دون تكرارها." };
      }
      if (receipt.status !== "unknown") return { status: "uncertain", message: "تعذر التأكد من نتيجة العملية." };
      if (verifyOnly) return { status: "unknown", message: "لم يظهر تأكيد بعد. قد يكون الطلب قيد التنفيذ. يمكنك إعادة المحاولة بنفس البيانات بأمان." };
    } else {
      const [payments, detail] = await Promise.all([
        tiaRequest<AppointmentPaymentSummary>(summaryPath),
        tiaRequest<AppointmentOperationsDetail>("/booking/appointments/" + appointmentId + "/operations"),
      ]);
      if ((refund && !payments.can_refund) || checkoutReviewKey(payments, detail) !== String(formData.get("expected_review") || "") || payments.financial_review !== review) {
        return { status: "rejected", message: "تغيّر الحساب أو الصلاحيات. راجع البيانات المحدّثة." };
      }
    }
    // Never dispatch a new financial write against an older backend contract.
    // A legacy pending intent may still be verified read-only.
    if (!/^[a-f0-9]{64}$/.test(review)) {
      return { status: replay ? "uncertain" : "rejected", message: "تعذر الحصول على نسخة الحساب الآمنة. حدّث الصفحة أو راجع الإدارة." };
    }
    await tiaRequest(path, {
      method: "POST",
      headers: { "Idempotency-Key": key, "Financial-Review": review },
      body,
    });
  } catch (error) {
    unstable_rethrow(error);
    return financialFailure(error, replay || verifyOnly);
  }
  refreshAppointmentViews(appointmentId, patientId || undefined);
  return { status: "success", message: "تم تأكيد العملية المالية." };
}

export async function recordAppointmentPayment(formData: FormData): Promise<FinancialOutcome> {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const amount = String(formData.get("amount") || "0");
  const discount = String(formData.get("discount") || "0");
  const paymentMethod = String(formData.get("payment_method") || "");
  const externalReference = String(formData.get("external_reference") || "").trim();
  const pulseMode = String(formData.get("pulse_mode") || "none");
  const pulsePackOfferId = String(formData.get("pulse_pack_offer_id") || "").trim();
  const replay = formData.get("replay_uncertain") === "true";
  if (!appointmentId || !["cash", "visa", "instapay"].includes(paymentMethod)) {
    return { status: replay ? "uncertain" : "rejected", message: "لا يمكن تسجيل الحساب دون موعد وطريقة حساب صالحة." };
  }

  try {
    return await submitFinancialOperation(formData, "/payments/appointments/" + appointmentId + "/checkout", "dashboard-checkout", {
      amount_minor: moneyToMinor(amount), discount_minor: moneyToMinor(discount),
      payment_method: paymentMethod, external_reference: externalReference || null,
      pulse_mode: pulseMode, pulse_pack_offer_id: pulsePackOfferId || null,
      reviewed_pulse: formData.get("reviewed_pulse") ? JSON.parse(String(formData.get("reviewed_pulse"))) : null,
    }, appointmentId, patientId, false);
  } catch (error) {
    unstable_rethrow(error);
    return financialFailure(error, replay);
  }
}

export async function addAppointmentProduct(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const productId = String(formData.get("product_id") || "");
  const unitPrice = String(formData.get("unit_price") || "");
  const quantity = Math.max(1, Number(String(formData.get("quantity") || "1")) || 1);
  if (!appointmentId || !productId || !unitPrice) return;
  await tiaRequest(`/inventory/appointments/${appointmentId}/products`, {
    method: "POST",
    body: JSON.stringify({
      product_id: productId,
      quantity,
      unit_price_minor: moneyToMinor(unitPrice),
    }),
  });
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

export async function removeAppointmentProduct(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const lineId = String(formData.get("line_id") || "");
  if (!appointmentId || !lineId) return;
  await tiaRequest(`/inventory/appointments/${appointmentId}/products/${lineId}`, { method: "DELETE" });
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

function appointmentCommerceError(error: unknown) {
  if (!(error instanceof TiaApiError)) {
    return error instanceof Error ? error.message : "تعذر حفظ تعديل الزيارة. حاول مرة أخرى.";
  }
  const detail = (error.technicalMessage || "").toLowerCase();
  if (detail.includes("before linking an existing package")) {
    return "تم تحصيل مبلغ على الخدمة دي. استرده أو سوّيه أولًا قبل ربطها بباكيدج موجودة.";
  }
  if (detail.includes("belongs to another patient") || detail.includes("package not found")) {
    return "الباكيدج المختارة مش تبع نفس المريض.";
  }
  if (detail.includes("not active on the appointment date")) {
    return "الباكيدج المختارة منتهية أو ملغاة في تاريخ الموعد.";
  }
  if (detail.includes("before its purchase time")) {
    return "الباكيدج المختارة اتشرت بعد ميعاد الزيارة، فمينفعش تغطيها.";
  }
  if (detail.includes("session(s) remaining")) {
    return "رصيد الجلسات في الباكيدج المختارة مش كفاية.";
  }
  if (detail.includes("different package link")) {
    return "طلب الربط السابق كان بباكيدج مختلفة. حدّث الصفحة لتأكيد النتيجة قبل محاولة جديدة.";
  }
  if (detail.includes("package link operation cannot be safely replayed")) {
    return "تعذر التأكد من نتيجة محاولة الربط السابقة. حدّث الصفحة قبل إعادة المحاولة.";
  }
  if (detail.includes("pulse-billed appointment cannot be linked") || detail.includes("pulse-billed additional service cannot be linked")) {
    return "الخدمة محسوبة من رصيد الـPulses، ومينفعش تتربط بباكيدج.";
  }
  if (detail.includes("primary appointment service")) {
    return "الخدمة الأساسية موجودة بالفعل في الموعد.";
  }
  if (detail.includes("already attached")) {
    return "الخدمة الإضافية موجودة بالفعل في الزيارة.";
  }
  if (detail.includes("existing appointment payment")) {
    return "يوجد مبلغ تم تحصيله على الزيارة. راجع الدفعة أو استردها أولًا قبل تحويل الجلسة إلى باكيدج.";
  }
  if (detail.includes("payment already applied to this additional service")) {
    return "تم تحصيل مبلغ على الخدمة الإضافية. راجع الدفعة أو استردها أولًا قبل تحويلها إلى باكيدج.";
  }
  if (detail.includes("selected package is for a different service") || detail.includes("different service")) {
    return "الباكيدج المختارة لا تخص الخدمة المحددة.";
  }
  if (detail.includes("selected package is for a different laser device") || detail.includes("different laser device")) {
    return "الباكيدج المختارة مرتبطة بجهاز ليزر مختلف.";
  }
  if (detail.includes("currency does not match")) {
    return "عملة الباكيدج لا تطابق عملة الخدمة الإضافية.";
  }
  if (detail.includes("package offer not found") || detail.includes("package offer not found or inactive")) {
    return "الباكيدج المختارة لم تعد متاحة. حدّث الصفحة واختار باكيدج أخرى.";
  }
  if (detail.includes("package is not active") || detail.includes("package offer is inactive")) {
    return "الباكيدج المختارة غير نشطة.";
  }
  if (detail.includes("laser device choice is required")) {
    return "اختار جهاز الليزر المطلوب للخدمة.";
  }
  if (detail.includes("laser device cannot be selected")) {
    return "الخدمة المختارة لا تستخدم جهاز ليزر.";
  }
  if (detail.includes("same-category laser services")) {
    return "لازم تستخدم نفس جهاز الليزر للخدمات التابعة لنفس الفئة داخل الزيارة.";
  }
  if (detail.includes("doctor cannot perform this additional service")) {
    return "الدكتور المحدد غير مضاف له هذه الخدمة. راجع إعدادات خدمات الأطباء.";
  }
  if (detail.includes("choose an existing package or a new package offer")) {
    return "اختار طريقة واحدة فقط: باكيدج موجودة أو شراء باكيدج جديدة.";
  }
  if (detail.includes("package billing cannot be combined with pulse billing")) {
    return "لا يمكن الجمع بين الباكيدج ورصيد الـPulses في نفس الخدمة.";
  }
  if (detail.includes("idempotency key was already used for a different additional service")) {
    return "تم استخدام طلب الإضافة السابق ببيانات مختلفة. حدّث الصفحة لتأكيد النتيجة قبل بدء محاولة جديدة.";
  }
  if (detail.includes("additional service operation cannot be safely replayed")) {
    return "تعذر التأكد من نتيجة المحاولة السابقة. حدّث الصفحة قبل إعادة المحاولة.";
  }
  if (detail.includes("already linked to a package")) {
    return "الخدمة مرتبطة بباكيدج بالفعل.";
  }
  if (detail.includes("package-backed additional service")) {
    return "لا يمكن حذف خدمة إضافية مرتبطة بباكيدج.";
  }
  if (detail.includes("pulse-billed additional service")) {
    return "لا يمكن تحويل خدمة محسوبة بالـPulses إلى باكيدج.";
  }
  if (detail.includes("package")) {
    return "تعذر تنفيذ إجراء الباكيدج. حدّث الصفحة وتأكد من توافق الخدمة والجهاز والرصيد.";
  }
  if (detail.includes("laser device")) {
    return "اختار جهاز الليزر الصحيح للخدمة.";
  }
  return error.message;
}

export async function addAppointmentAdditionalService(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const serviceId = String(formData.get("service_id") || "");
  const laserDeviceKey = String(formData.get("laser_device_key") || "").trim();
  const pulseMode = String(formData.get("pulse_mode") || "none");
  const pulsesUsedRaw = String(formData.get("pulses_used") || "").trim();
  const pulsePackOfferId = String(formData.get("pulse_pack_offer_id") || "").trim();
  const patientPackageId = String(formData.get("patient_package_id") || "").trim();
  const packageOfferId = String(formData.get("package_offer_id") || "").trim();
  if (!appointmentId || !serviceId) return;
  const pulsesUsed = pulsesUsedRaw ? Number(pulsesUsedRaw) : null;
  if (pulsesUsed !== null && (!Number.isInteger(pulsesUsed) || pulsesUsed <= 0)) {
    redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent("عدد الـPulses لازم يكون رقم صحيح أكبر من صفر.")}`);
  }
  let errorMessage: string | null = null;
  try {
    await tiaRequest(`/booking/appointments/${appointmentId}/additional-services`, {
      method: "POST",
      headers: { "Idempotency-Key": operationIdempotencyKey(formData, "appointment-extra-service") },
      body: JSON.stringify({
        service_id: serviceId,
        laser_device_key: laserDeviceKey || null,
        pulse_mode: pulseMode,
        pulses_used: pulsesUsed,
        pulse_pack_offer_id: pulsePackOfferId || null,
        patient_package_id: patientPackageId || null,
        package_offer_id: packageOfferId || null,
      }),
    });
  } catch (error) {
    unstable_rethrow(error);
    errorMessage = appointmentCommerceError(error);
  }
  if (errorMessage) redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(errorMessage)}`);
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

export async function removeAppointmentAdditionalService(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const lineId = String(formData.get("line_id") || "");
  if (!appointmentId || !lineId) return;
  let errorMessage: string | null = null;
  try {
    await tiaRequest(`/booking/appointments/${appointmentId}/additional-services/${lineId}`, { method: "DELETE" });
  } catch (error) {
    unstable_rethrow(error);
    errorMessage = appointmentCommerceError(error);
  }
  if (errorMessage) redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(errorMessage)}`);
  refreshAppointmentViews(appointmentId, patientId || undefined);
  redirect(`/appointments/${appointmentId}?visit_saved=service_removed`);
}

export async function purchasePackageFromAppointment(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const offerId = String(formData.get("offer_id") || "");
  if (!appointmentId || !offerId) return;
  let errorMessage: string | null = null;
  try {
    await tiaRequest(`/booking/appointments/${appointmentId}/package-offer`, {
      method: "POST",
      headers: { "Idempotency-Key": operationIdempotencyKey(formData, "appointment-package") },
      body: JSON.stringify({ offer_id: offerId }),
    });
  } catch (error) {
    unstable_rethrow(error);
    errorMessage = appointmentCommerceError(error);
  }
  if (errorMessage) redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(errorMessage)}`);
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

export async function purchasePackageForAdditionalService(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const lineId = String(formData.get("line_id") || "");
  const offerId = String(formData.get("offer_id") || "");
  if (!appointmentId || !lineId || !offerId) return;
  let errorMessage: string | null = null;
  try {
    await tiaRequest(
      `/booking/appointments/${appointmentId}/additional-services/${lineId}/package-offer`,
      {
        method: "POST",
        headers: { "Idempotency-Key": operationIdempotencyKey(formData, `appointment-extra-package:${lineId}`) },
        body: JSON.stringify({ offer_id: offerId }),
      },
    );
  } catch (error) {
    unstable_rethrow(error);
    errorMessage = appointmentCommerceError(error);
  }
  if (errorMessage) redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(errorMessage)}`);
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

async function linkExistingPackage(formData: FormData, lineId: string | null) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const packageId = String(formData.get("patient_package_id") || "");
  if (!appointmentId || !packageId) return;
  const path = lineId
    ? `/booking/appointments/${appointmentId}/additional-services/${lineId}/existing-package`
    : `/booking/appointments/${appointmentId}/existing-package`;
  let errorMessage: string | null = null;
  try {
    await tiaRequest(path, {
      method: "POST",
      headers: {
        "Idempotency-Key": operationIdempotencyKey(
          formData,
          lineId ? `existing-package-link:${lineId}` : "existing-package-link",
        ),
      },
      body: JSON.stringify({ patient_package_id: packageId }),
    });
  } catch (error) {
    unstable_rethrow(error);
    errorMessage = appointmentCommerceError(error);
  }
  if (errorMessage) redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(errorMessage)}`);
  refreshAppointmentViews(appointmentId, patientId || undefined);
}

export async function linkExistingPackageToAppointment(formData: FormData) {
  await linkExistingPackage(formData, null);
}

export async function linkExistingPackageToAdditionalService(formData: FormData) {
  const lineId = String(formData.get("line_id") || "");
  if (!lineId) return;
  await linkExistingPackage(formData, lineId);
}

export async function refundAppointmentPayment(formData: FormData): Promise<FinancialOutcome> {
  const appointmentId = String(formData.get("appointment_id") || "");
  const patientId = String(formData.get("patient_id") || "");
  const paymentTransactionId = String(formData.get("payment_transaction_id") || "");
  const amount = String(formData.get("amount") || "");
  const reason = String(formData.get("reason") || "").trim();
  const replay = formData.get("replay_uncertain") === "true";
  if (!appointmentId || !paymentTransactionId || !amount || !reason) {
    return { status: replay ? "uncertain" : "rejected", message: "حدد الدفعة والمبلغ وسبب الاسترداد." };
  }
  try {
    return await submitFinancialOperation(formData, "/payments/appointments/" + appointmentId + "/refunds", "dashboard-refund", {
      payment_transaction_id: paymentTransactionId, amount_minor: moneyToMinor(amount), reason,
    }, appointmentId, patientId, true);
  } catch (error) {
    unstable_rethrow(error);
    return financialFailure(error, replay);
  }
}

export async function rescheduleAppointment(formData: FormData) {
  const appointmentId = String(formData.get("appointment_id") || "");
  const startAt = String(formData.get("start_at") || "");
  if (!appointmentId || !startAt) return;
  let replacement: Appointment;
  try {
    replacement = await tiaRequest<Appointment>(`/booking/appointments/${appointmentId}/reschedule`, {
      method: "POST",
      headers: { "Idempotency-Key": `dashboard-reschedule:${appointmentId}:${new Date(startAt).toISOString()}` },
      body: JSON.stringify({
        start_at: startAt,
        reason: "appointment_rescheduled_from_operations",
      }),
    });
  } catch (error) {
    unstable_rethrow(error);
    redirect(`/appointments/${appointmentId}?visit_error=${encodeURIComponent(serviceChangeError(error))}`);
  }
  revalidatePath("/appointments");
  revalidatePath(`/appointments/${appointmentId}`);
  revalidatePath(`/patients/${replacement.patient_id}`);
  revalidatePath("/analytics");
  redirect(`/appointments/${replacement.id}`);
}
