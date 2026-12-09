"use client";

import { useState } from "react";

import { PackagePlus, Plus, Zap } from "lucide-react";

import { IdempotentMutationForm, PendingSubmitButton } from "@/components/idempotent-mutation-form";
import { formatMoney } from "@/lib/format";
import type { PatientPackage, PulseBalance, PulseBillingSettings, PulsePackOffer } from "@/lib/types";

import { addAppointmentAdditionalService } from "./actions";
import type { AppointmentDevicePrice, AppointmentServiceOption } from "./service-editor";

type PulseResolution = "purchase_pack" | "overage";

type AppointmentPackageOffer = {
  id: string;
  service_id: string;
  service_name: string;
  device_key: string | null;
  device_name: string | null;
  sessions_count: number;
  price_minor: number;
  currency: string;
};

export function AdditionalServiceForm({
  appointmentId,
  patientId,
  primaryServiceId,
  primaryLaserDeviceKey,
  appointmentStartAt,
  patientPackages,
  packageLoadFailed,
  services,
  packageOffers,
  devicePrices,
  devicePricesLoadFailed = false,
  pulseDataLoadFailed = false,
  packageOffersLoadFailed = false,
  pulseBalances,
  pulsePackOffers,
  pulseSettings,
}: {
  appointmentId: string;
  patientId: string;
  primaryServiceId: string;
  primaryLaserDeviceKey: string | null;
  appointmentStartAt: string;
  patientPackages: PatientPackage[];
  packageLoadFailed: boolean;
  services: AppointmentServiceOption[];
  packageOffers: AppointmentPackageOffer[];
  devicePrices: AppointmentDevicePrice[];
  devicePricesLoadFailed?: boolean;
  pulseDataLoadFailed?: boolean;
  packageOffersLoadFailed?: boolean;
  pulseBalances: PulseBalance[];
  pulsePackOffers: PulsePackOffer[];
  pulseSettings: PulseBillingSettings[];
}) {
  const [serviceId, setServiceId] = useState("");
  const [billingMethod, setBillingMethod] = useState<"standard" | "package" | "new_package" | "pulse">("standard");
  const [pulsesUsed, setPulsesUsed] = useState("");
  const [resolution, setResolution] = useState<PulseResolution>("purchase_pack");
  const [offerId, setOfferId] = useState("");
  const [patientPackageId, setPatientPackageId] = useState("");
  const [packageOfferId, setPackageOfferId] = useState("");
  const [deviceChoice, setDeviceChoice] = useState<string | null>(null);

  function resetBilling() {
    setBillingMethod("standard");
    setPulsesUsed("");
    setResolution("purchase_pack");
    setOfferId("");
    setPatientPackageId("");
    setPackageOfferId("");
  }

  const availableServices = services.filter(
    (service) => service.is_active && service.id !== primaryServiceId,
  );
  const service = availableServices.find((item) => item.id === serviceId) ?? null;
  const compatibleDevices = devicePrices.filter(
    (row) => row.service_id === serviceId && row.configured && row.price_minor != null,
  );
  const deviceKey = service?.requires_laser_device
    ? (deviceChoice ?? (compatibleDevices.some((row) => row.device_key === primaryLaserDeviceKey)
        ? primaryLaserDeviceKey : compatibleDevices.length === 1 ? compatibleDevices[0].device_key : null))
    : null;
  const selectedDevice = compatibleDevices.find((row) => row.device_key === deviceKey) ?? null;
  const compatiblePackageOffers = packageOffers.filter((offer) => {
    if (offer.service_id !== serviceId || !service) return false;
    if (service.requires_laser_device && (!deviceKey || offer.device_key !== deviceKey)) {
      return false;
    }
    if (!service.requires_laser_device && offer.device_key !== null) return false;
    const serviceCurrency = service.requires_laser_device
      ? selectedDevice?.currency
      : service.currency;
    return !serviceCurrency || offer.currency.toUpperCase() === serviceCurrency.toUpperCase();
  });
  const selectedPackageOffer =
    compatiblePackageOffers.find((offer) => offer.id === packageOfferId) ?? null;
  const numericPulses = /^\d+$/.test(pulsesUsed) ? Number(pulsesUsed) : 0;
  const balance =
    pulseBalances.find((item) => item.device_key === deviceKey)?.pulses_remaining ?? 0;
  const deficit = Math.max(numericPulses - balance, 0);
  const setting =
    pulseSettings.find((item) => item.device_key === deviceKey) ?? null;
  const compatibleOffers = pulsePackOffers.filter(
    (offer) => offer.device_key === deviceKey && offer.pulses_count >= deficit,
  );

  const appointmentInstant = new Date(appointmentStartAt);
  const appointmentDate = appointmentStartAt.slice(0, 10);
  const eligiblePackages = patientPackages.filter(
    (pkg) =>
      pkg.service_id === serviceId &&
      pkg.status === "active" &&
      pkg.sessions_remaining > 0 &&
      (!pkg.laser_device_key || pkg.laser_device_key === deviceKey) &&
      new Date(pkg.purchased_at) <= appointmentInstant &&
      (!pkg.expires_at || pkg.expires_at >= appointmentDate),
  );
  const selectedPackage = eligiblePackages.find((pkg) => pkg.id === patientPackageId) ?? null;
  const usePackage = billingMethod === "package";
  const useNewPackage = billingMethod === "new_package";
  const usePulse = billingMethod === "pulse";
  const pulseMode =
    !usePulse
      ? "none"
      : deficit === 0
        ? "use_balance"
        : resolution;
  const needsPack = usePulse && deficit > 0 && resolution === "purchase_pack";
  const validPulse =
    !usePulse ||
    (!pulseDataLoadFailed && Boolean(service?.requires_laser_device) &&
      Boolean(selectedDevice) &&
      numericPulses > 0 && numericPulses <= 10_000_000 &&
      (!needsPack || compatibleOffers.some((offer) => offer.id === offerId)) &&
      (deficit === 0 || resolution !== "overage" || Boolean(setting?.overage_price_minor)));
  const deviceReady = !service?.requires_laser_device || (!devicePricesLoadFailed && Boolean(deviceKey && selectedDevice));
  const validPackage = !usePackage || (!packageLoadFailed && Boolean(selectedPackage));
  const validNewPackage = !useNewPackage || (!packageOffersLoadFailed && Boolean(selectedPackageOffer));
  const successKind = useNewPackage
    ? "extra_package"
    : usePackage
      ? "existing_package_service"
      : "service";
  const successMessage =
    useNewPackage && selectedPackageOffer && service
      ? "تمت إضافة " + service.name + " وشراء باكيدج " +
        selectedPackageOffer.sessions_count.toLocaleString("ar-EG") +
        " جلسات. الجلسة الحالية محسوبة منها، وسعر الباكيدج ظاهر ضمن إجمالي الحساب دون تسجيل دفعة."
      : usePackage && selectedPackage && service
        ? "تمت إضافة جلسة " + service.name + " من باكيدج " + selectedPackage.name + " وخصم جلسة واحدة من الرصيد."
        : usePulse
          ? "تمت إضافة الخدمة الإضافية وحفظ طريقة حساب الـPulses."
          : "تمت إضافة الخدمة الإضافية بنجاح.";

  return (
    <IdempotentMutationForm
      action={addAppointmentAdditionalService}
      storageKey={`linka:operation:appointment-extra-service:${appointmentId}`}
      successHref={"/appointments/" + appointmentId + "?visit_saved=" + successKind}
      successMessage={successMessage}
      className="space-y-3 rounded-xl border border-slate-200 bg-white p-3"
    >
      <input type="hidden" name="appointment_id" value={appointmentId} />
      <input type="hidden" name="patient_id" value={patientId} />
      <input type="hidden" name="pulse_mode" value={pulseMode} />
      <input type="hidden" name="patient_package_id" value={usePackage ? patientPackageId : ""} />
      <input type="hidden" name="package_offer_id" value={useNewPackage ? packageOfferId : ""} />
      <input
        type="hidden"
        name="pulse_pack_offer_id"
        value={needsPack ? offerId : ""}
      />

      <div className="grid gap-3">
        <label className="text-xs font-bold">
          الخدمة
          <select
            name="service_id"
            required
            value={serviceId}
            onChange={(event) => {
              setServiceId(event.target.value);
              setDeviceChoice(null);
              resetBilling();
            }}
            className="form-control mt-1.5 h-10 min-h-10"
          >
            <option value="" disabled>اختار خدمة إضافية</option>
            {availableServices.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            ))}
          </select>
        </label>

        {service?.requires_laser_device && (
          <label className="text-xs font-bold">
            جهاز الليزر
            <select
              name="laser_device_key"
              required
              value={selectedDevice?.device_key ?? ""}
              onChange={(event) => {
                setDeviceChoice(event.target.value);
                resetBilling();
              }}
              className="form-control mt-1.5 h-10 min-h-10"
            >
              <option value="" disabled>اختر جهاز الليزر</option>
              {compatibleDevices.map((row) => (
                <option key={row.device_key} value={row.device_key}>
                  {row.device_name}{row.device_key === primaryLaserDeviceKey ? " (جهاز الموعد)" : ""}
                </option>
              ))}
            </select>
            {compatibleDevices.length === 0 && (
              <p role="alert" className="mt-1 font-semibold text-amber-800">
                {devicePricesLoadFailed ? "تعذر تحميل الأجهزة. حدّث الصفحة." : "لا يوجد جهاز مُسعّر لهذه الخدمة."}
              </p>
            )}
          </label>
        )}

      </div>

      {service && deviceReady && (
        <div className="rounded-xl bg-slate-50 p-3">
          <div className="text-xs font-black text-slate-800">طريقة حساب الخدمة الإضافية</div>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            <label className={"flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm " + (billingMethod === "standard" ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-slate-200 bg-white")}>
              <input
                type="radio"
                name="billing_method"
                checked={billingMethod === "standard"}
                onChange={() => setBillingMethod("standard")}
              />
              <span>
                <b className="block">سعر الخدمة العادي</b>
                <span className="text-xs text-[var(--muted)]">
                  {service.requires_laser_device && selectedDevice
                    ? formatMoney(selectedDevice.price_minor ?? 0, selectedDevice.currency)
                    : "السعر النهائي يُحدَّد عند الحفظ حسب تسعير الطبيب."}
                </span>
              </span>
            </label>
            <label className={"flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm " + (billingMethod === "package" ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-slate-200 bg-white")}>
              <input
                type="radio"
                name="billing_method"
                checked={billingMethod === "package"}
                onChange={() => setBillingMethod("package")}
              />
              <span>
                <b className="block">استخدام باكيدج موجودة</b>
                <span className="text-xs text-[var(--muted)]">جلسة من رصيد العميل · 0 EGP إضافية</span>
              </span>
            </label>
            <label className={"flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm " + (billingMethod === "new_package" ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-slate-200 bg-white") + (compatiblePackageOffers.length ? " cursor-pointer" : " cursor-not-allowed opacity-60")}>
              <input
                type="radio"
                name="billing_method"
                checked={billingMethod === "new_package"}
                disabled={packageOffersLoadFailed || compatiblePackageOffers.length === 0}
                onChange={() => setBillingMethod("new_package")}
              />
              <span>
                <b className="flex items-center gap-1"><PackagePlus size={14} /> شراء باكيدج جديدة</b>
                <span className="text-xs text-[var(--muted)]">
                  {packageOffersLoadFailed ? "تعذر تحميل عروض الباقات. حدّث الصفحة." : compatiblePackageOffers.length
                    ? "شراء وربط أول جلسة بالزيارة الحالية"
                    : "لا توجد باكيدجات متاحة للخدمة وجهاز الخدمة الأساسية"}
                </span>
              </span>
            </label>
            {service.requires_laser_device && (
              <label className={"flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm " + (billingMethod === "pulse" ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-slate-200 bg-white")}>
                <input
                  type="radio"
                  name="billing_method"
                  checked={billingMethod === "pulse"}
                  disabled={pulseDataLoadFailed}
                  onChange={() => setBillingMethod("pulse")}
                />
                <span>
                  <b className="flex items-center gap-1"><Zap size={14} /> الحساب بالـPulses</b>
                  <span className="text-xs text-[var(--muted)]">
                    المتاح: {pulseDataLoadFailed ? "تعذر تحميل الرصيد أو إعدادات البلسات" : balance.toLocaleString("ar-EG") + " Pulse"}
                  </span>
                </span>
              </label>
            )}
          </div>
        </div>
      )}

      {useNewPackage && service && deviceReady && (
        <div className="space-y-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3">
          {compatiblePackageOffers.length === 0 ? (
            <div role="status" className="text-sm font-semibold text-amber-800">
              لا توجد باكيدجات نشطة ومتوافقة مع الخدمة وجهاز الخدمة الأساسية.
            </div>
          ) : (
            <>
              <label className="block text-xs font-bold">
                اختار الباكيدج
                <select
                  value={packageOfferId}
                  onChange={(event) => setPackageOfferId(event.target.value)}
                  required
                  className="form-control mt-1.5 h-10 min-h-10"
                >
                  <option value="">اختار الباكيدج</option>
                  {compatiblePackageOffers.map((offer) => (
                    <option key={offer.id} value={offer.id}>
                      {offer.sessions_count.toLocaleString("ar-EG")} جلسات
                      {offer.device_name ? " · " + offer.device_name : ""}
                      {" · " + formatMoney(offer.price_minor, offer.currency)}
                    </option>
                  ))}
                </select>
              </label>
              {selectedPackageOffer && (
                <div className="space-y-2 rounded-lg border border-[var(--accent-border)] bg-white p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold">
                      باكيدج {selectedPackageOffer.sessions_count.toLocaleString("ar-EG")} جلسات
                    </span>
                    <b>{formatMoney(selectedPackageOffer.price_minor, selectedPackageOffer.currency)}</b>
                  </div>
                  <p className="text-xs leading-5 text-[var(--muted)]">
                    الجلسة الحالية هتتحسب كأول جلسة من الباكيدج، وباقي الجلسات هتضاف لرصيد العميل.
                  </p>
                  <p className="text-xs font-bold leading-5 text-[var(--accent-strong)]">
                    سعر الباكيدج هيضاف لإجمالي حساب الزيارة. مش هيتسجل أي دفع تلقائيًا؛ التحصيل من قسم الحساب والتحصيل.
                  </p>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {usePackage && service && deviceReady && (
        <div className="space-y-2 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3">
          {packageLoadFailed ? (
            <div role="alert" className="text-sm font-bold text-red-700">
              تعذر تحميل باكيدجات العميل. حاول إعادة فتح الصفحة.
              <a className="ms-2 underline" href={"/appointments/" + appointmentId}>إعادة المحاولة</a>
            </div>
          ) : eligiblePackages.length === 0 ? (
            <div role="status" className="text-sm font-semibold text-amber-800">
              لا توجد باكيدج صالحة لهذه الخدمة وجهاز الخدمة الأساسية في تاريخ الموعد، أو أن الجلسات المتاحة غير كافية.
            </div>
          ) : (
            <label className="block text-xs font-bold">
              باكيدجات العميل المتوافقة مع الخدمة وجهاز الخدمة الأساسية
              <select
                value={patientPackageId}
                onChange={(event) => setPatientPackageId(event.target.value)}
                required
                className="form-control mt-1.5 h-10 min-h-10"
              >
                <option value="">اختار الباكيدج الموجودة</option>
                {eligiblePackages.map((pkg) => (
                  <option key={pkg.id} value={pkg.id}>
                    {pkg.name} · {pkg.sessions_remaining.toLocaleString("ar-EG")} جلسة · {pkg.laser_device_name ?? pkg.laser_device_key ?? "بدون جهاز"}
                  </option>
                ))}
              </select>
            </label>
          )}
          {selectedPackage && (
            <p className="text-sm font-semibold text-slate-900">
              سيتم خصم جلسة واحدة من {selectedPackage.name}، والمتبقي بعدها {selectedPackage.sessions_remaining - 1} جلسة.
              سعر الخدمة الإضافية = 0 EGP.
            </p>
          )}
        </div>
      )}

      {usePulse && service?.requires_laser_device && selectedDevice && (
        <div className="space-y-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3">
          <label className="block text-xs font-bold">
            عدد الـPulses المستخدمة فعليًا
            <input
              name="pulses_used"
              type="number"
              min="1"
              step="1"
              required
              value={pulsesUsed}
              onChange={(event) => {
                setPulsesUsed(event.target.value);
                setOfferId("");
              }}
              className="form-control mt-1.5 h-10 min-h-10"
              placeholder="مثال: 450"
            />
          </label>

          {numericPulses > 0 && (
            <div className="grid gap-2 text-xs sm:grid-cols-3">
              <div className="rounded-lg bg-white p-2">
                <span className="text-[var(--muted)]">الرصيد الحالي</span>
                <b className="mt-1 block">{balance.toLocaleString("ar-EG")} Pulse</b>
              </div>
              <div className="rounded-lg bg-white p-2">
                <span className="text-[var(--muted)]">الاستهلاك</span>
                <b className="mt-1 block">{numericPulses.toLocaleString("ar-EG")} Pulse</b>
              </div>
              <div className="rounded-lg bg-white p-2">
                <span className="text-[var(--muted)]">العجز</span>
                <b className="mt-1 block">{deficit.toLocaleString("ar-EG")} Pulse</b>
              </div>
            </div>
          )}

          {numericPulses > 0 && deficit === 0 && (
            <div className="rounded-lg bg-white p-3 text-xs font-semibold text-slate-900">
              الرصيد يكفي. سيتم خصم الاستهلاك من Pulses العميل، ولن يضاف سعر الخدمة الإضافية للحساب.
            </div>
          )}

          {deficit > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-black text-slate-900">تغطية العجز</div>
              <label className="flex cursor-pointer items-start gap-2 rounded-lg bg-white p-3 text-sm">
                <input
                  type="radio"
                  checked={resolution === "purchase_pack"}
                  onChange={() => setResolution("purchase_pack")}
                />
                <span>
                  <b className="block">شراء باقة Pulses</b>
                  <span className="text-xs text-[var(--muted)]">
                    الرصيد القديم يُستخدم أولًا والباقي يُخصم من الباقة الجديدة.
                  </span>
                </span>
              </label>
              {resolution === "purchase_pack" && (
                <select
                  value={offerId}
                  onChange={(event) => setOfferId(event.target.value)}
                  className="form-control h-10 min-h-10"
                  required
                >
                  <option value="">اختار باقة تغطي العجز</option>
                  {compatibleOffers.map((offer) => (
                    <option key={offer.id} value={offer.id}>
                      {offer.pulses_count.toLocaleString("ar-EG")} Pulse · {formatMoney(offer.price_minor, offer.currency)}
                    </option>
                  ))}
                </select>
              )}
              {!compatibleOffers.length && resolution === "purchase_pack" && (
                <div className="text-xs font-semibold text-amber-800">
                  مفيش باقة متاحة على الجهاز تغطي العجز الحالي.
                </div>
              )}

              <label className={"flex items-start gap-2 rounded-lg bg-white p-3 text-sm " + (setting?.overage_price_minor ? "cursor-pointer" : "opacity-70")}>
                <input
                  type="radio"
                  checked={resolution === "overage"}
                  disabled={!setting?.overage_price_minor}
                  onChange={() => setResolution("overage")}
                />
                <span>
                  <b className="block">دفع الـPulses الإضافية</b>
                  <span className="text-xs text-[var(--muted)]">
                    {setting?.overage_price_minor
                      ? deficit.toLocaleString("ar-EG") + " Pulse × " + formatMoney(setting.overage_price_minor, setting.currency)
                      : "سعر الـPulse الإضافية غير محدد للجهاز."}
                  </span>
                </span>
              </label>
            </div>
          )}
        </div>
      )}

      <PendingSubmitButton
        disabled={!serviceId || !deviceReady || !validPulse || !validPackage || !validNewPackage}
        pendingLabel="جارٍ إضافة الخدمة..."
      >
        <Plus size={14} /> {useNewPackage ? "إضافة الخدمة وشراء الباكيدج" : "إضافة للخدمة والحساب"}
      </PendingSubmitButton>
    </IdempotentMutationForm>
  );
}
