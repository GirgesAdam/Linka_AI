import { ChevronDown, Cpu, PackageCheck, PackagePlus, Settings2 } from "lucide-react";

import { ActionFeedbackForm } from "@/components/action-feedback-form";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { formatMoney } from "@/lib/format";
import { canAccessSection } from "@/lib/section-access";
import type { ClinicLaserDevice, PulseBillingSettings, PulsePackOffer } from "@/lib/types";
import { tiaRequest } from "@/lib/tia/api";
import { getAppContext } from "@/lib/tia/workspace";

import { updatePackageOffer } from "./actions";
import { PulsePricingPanel } from "./pulse-pricing-panel";
import { ServiceCreateForm } from "./service-create-form";
import { ServicePricingForm } from "./service-pricing-form";
import { ServiceCatalogFilters } from "./service-catalog-filters";

type Service = {
  id: string;
  name: string;
  category: string | null;
  operational_category: "laser" | "dermatology" | "slimming";
  duration_minutes: number;
  price_minor: number;
  currency: string;
  requires_laser_device: boolean;
  is_active: boolean;
};
type DevicePrice = {
  service_id: string;
  device_key: string;
  device_name: string;
  price_minor: number | null;
  duration_minutes: number | null;
  currency: string;
  configured: boolean;
};
type PackageOffer = {
  id: string;
  service_id: string;
  service_name: string;
  device_key: string | null;
  device_name: string | null;
  sessions_count: number;
  price_minor: number;
  currency: string;
  is_active: boolean;
  standalone_session_price_minor: number;
  savings_minor: number;
};

function categoryLabel(value: Service["operational_category"]) {
  return value === "laser" ? "ليزر" : value === "slimming" ? "تخسيس" : "جلدية";
}

function major(minor: number | null) {
  return minor == null ? "" : String(minor / 100);
}

function PackageOffersEditor({
  serviceId,
  deviceKey,
  offers,
  canManageClinic,
  enabled = true,
  disabledMessage,
}: {
  serviceId: string;
  deviceKey: string | null;
  offers: PackageOffer[];
  canManageClinic: boolean;
  enabled?: boolean;
  disabledMessage?: string;
}) {
  if (!enabled) {
    return (
      <div className="rounded-xl bg-amber-50 p-3 text-xs font-semibold text-amber-900">
        {disabledMessage || "حدد سعر الخدمة أولًا قبل تفعيل باكيدجاتها."}
      </div>
    );
  }

  const sortedOffers = [...offers].sort((left, right) => left.sessions_count - right.sessions_count);
  const activeOffers = sortedOffers.filter((offer) => offer.is_active);

  if (!canManageClinic) {
    return activeOffers.length ? (
      <div className="space-y-2">
        {activeOffers.map((offer) => (
          <div key={offer.id} className="flex items-center justify-between rounded-xl bg-slate-50 px-3 py-2 text-sm">
            <b>{offer.sessions_count} جلسات</b>
            <span>{formatMoney(offer.price_minor, offer.currency)}</span>
          </div>
        ))}
      </div>
    ) : (
      <div className="rounded-xl bg-slate-50 p-3 text-xs font-semibold text-slate-500">
        لا توجد باكيدجات مفعلة حاليًا.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {sortedOffers.map((offer) => (
        <ActionFeedbackForm key={offer.id} action={updatePackageOffer} className="grid gap-2 rounded-xl bg-slate-50 p-3 sm:grid-cols-[110px_minmax(120px,1fr)_auto]" submitLabel="حفظ" pendingLabel="..." size="sm" variant="outline"
        >
          <input type="hidden" name="service_id" value={serviceId} />
          {deviceKey ? <input type="hidden" name="device_key" value={deviceKey} /> : null}
          <input type="hidden" name="sessions_count" value={offer.sessions_count} />
          <label className="flex h-10 items-center gap-2 text-xs font-black">
            <input type="checkbox" name="is_active" value="1" defaultChecked={offer.is_active} />
            {offer.sessions_count} جلسات
          </label>
          <label>
            <span className="mb-1 block text-[11px] font-bold text-slate-600">سعر الباكيدج</span>
            <Input
              name="price"
              type="number"
              min="0"
              step="0.01"
              required
              defaultValue={major(offer.price_minor)}
            />
          </label>

          {offer.is_active && (
            <div className="text-[11px] font-semibold text-slate-500 sm:col-span-3">
              {offer.savings_minor > 0
                ? `توفير ${formatMoney(offer.savings_minor, offer.currency)} مقارنة بـ ${offer.sessions_count} جلسات منفصلة.`
                : "لا يوجد خصم مقارنة بسعر الجلسات المنفصلة."}
            </div>
          )}
        </ActionFeedbackForm>
      ))}

      <ActionFeedbackForm action={updatePackageOffer} className="grid gap-2 rounded-xl border border-dashed border-slate-300 bg-white p-3 sm:grid-cols-[110px_minmax(120px,1fr)_auto_auto]" submitLabel="إضافة" pendingLabel="جاري الإضافة..."
      >
        <input type="hidden" name="service_id" value={serviceId} />
        {deviceKey ? <input type="hidden" name="device_key" value={deviceKey} /> : null}
        <label>
          <span className="mb-1 block text-[11px] font-bold text-slate-600">عدد الجلسات</span>
          <Input
            name="sessions_count"
            type="number"
            min="1"
            step="1"
            inputMode="numeric"
            required
            placeholder="مثلاً 4"
          />
        </label>
        <label>
          <span className="mb-1 block text-[11px] font-bold text-slate-600">سعر الباكيدج</span>
          <Input name="price" type="number" min="0" step="0.01" required placeholder="السعر الإجمالي" />
        </label>
        <label className="flex h-10 items-center gap-2 text-xs font-black">
          <input type="checkbox" name="is_active" value="1" defaultChecked />
          مفعلة
        </label>

      </ActionFeedbackForm>
    </div>
  );
}

export default async function ServicesPage() {
  const [{ workspace }, services, devices, devicePrices, packageOffers, pulseSettings, pulseOffers] = await Promise.all([
    getAppContext(),
    tiaRequest<Service[]>("/clinic/services"),
    tiaRequest<ClinicLaserDevice[]>("/inventory/laser-devices"),
    tiaRequest<DevicePrice[]>("/inventory/laser-prices").catch(() => []),
    tiaRequest<PackageOffer[]>("/booking/package-offers").catch(() => []),
    tiaRequest<PulseBillingSettings[]>("/booking/pulse-device-prices"),
    tiaRequest<PulsePackOffer[]>("/booking/pulse-pack-offers"),
  ]);
  const canManageClinic = canAccessSection(workspace, "clinic_operations");
  const activeDevices = devices.filter((device) => device.is_active);
  const byService = new Map<string, DevicePrice[]>();
  for (const price of devicePrices) byService.set(price.service_id, [...(byService.get(price.service_id) || []), price]);

  const pricesFor = (serviceId: string) => byService.get(serviceId) || [];
  const configuredDeviceCountFor = (service: Service) => {
    if (!service.requires_laser_device) return 0;
    const prices = pricesFor(service.id);
    return activeDevices.filter((device) => {
      const row = prices.find((item) => item.device_key === device.device_key);
      return Boolean(row?.configured && row.price_minor != null && row.duration_minutes != null);
    }).length;
  };
  const isReady = (service: Service) => {
    if (!service.is_active) return false;
    if (!service.requires_laser_device) {
      return Number.isFinite(service.price_minor) && service.duration_minutes > 0;
    }
    return configuredDeviceCountFor(service) > 0;
  };
  const readinessFor = (service: Service) => {
    if (!service.is_active) return "inactive";
    return isReady(service) ? "ready" : "incomplete";
  };

  const categoryGroups = [
    { value: "laser", label: "خدمات الليزر" },
    { value: "dermatology", label: "خدمات الجلدية" },
    { value: "slimming", label: "خدمات التخسيس" },
  ].map((category) => ({
    ...category,
    services: services.filter((service) => service.operational_category === category.value),
  })).filter((group) => group.services.length > 0);

  const readyCount = services.filter((service) => readinessFor(service) === "ready").length;
  const incompleteCount = services.filter((service) => readinessFor(service) === "incomplete").length;
  const inactiveCount = services.filter((service) => readinessFor(service) === "inactive").length;

  return (
    <>
      <PageHeader
        title="الخدمات والأسعار"
        description="كتالوج منظم يوضح حالة كل خدمة وجاهزيتها للحجز، مع الوصول لإعداداتها عند الحاجة."
      />

      {canManageClinic ? (
        <div className="mb-5 grid gap-3 lg:grid-cols-2">
          <details className="group rounded-2xl border border-[var(--border)] bg-white shadow-sm">
            <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
              <span className="flex items-center gap-2 text-sm font-black text-slate-900">
                <PackagePlus size={17} className="text-[var(--interactive)]" />
                إضافة خدمة جديدة
              </span>
              <ChevronDown size={17} className="transition-transform group-open:rotate-180" />
            </summary>
            <div className="border-t border-[var(--border)] p-4">
              <ServiceCreateForm devices={devices} />
              <p className="mt-3 text-xs leading-5 text-[var(--muted)]">
                خدمات الليزر لها سعر ومدة مستقلان لكل جهاز. لن تظهر الخدمة كجاهزة للحجز قبل استكمال إعداد جهاز واحد على الأقل.
              </p>
            </div>
          </details>

          <details className="group rounded-2xl border border-[var(--border)] bg-white shadow-sm">
            <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
              <span className="flex items-center gap-2 text-sm font-black text-slate-900">
                <Settings2 size={17} className="text-[var(--interactive)]" />
                تسعير الـPulses وباقاتها
              </span>
              <ChevronDown size={17} className="transition-transform group-open:rotate-180" />
            </summary>
            <div className="border-t border-[var(--border)] p-4">
              <PulsePricingPanel settings={pulseSettings} offers={pulseOffers} />
            </div>
          </details>
        </div>
      ) : null}

      <div className="mb-5 grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <div className="text-xs font-bold text-[var(--muted)]">إجمالي الخدمات</div>
            <div className="mt-1 text-2xl font-black text-slate-950">{services.length.toLocaleString("ar-EG")}</div>
            <div className="mt-1 text-[11px] text-[var(--muted)]">كل الفئات</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="text-xs font-bold text-[var(--muted)]">جاهزة للحجز</div>
            <div className="mt-1 text-2xl font-black text-emerald-700">{readyCount.toLocaleString("ar-EG")}</div>
            <div className="mt-1 text-[11px] text-[var(--muted)]">خدمات مفعلة وإعدادها مكتمل</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="text-xs font-bold text-[var(--muted)]">إعداد ناقص</div>
            <div className="mt-1 text-2xl font-black text-amber-700">{incompleteCount.toLocaleString("ar-EG")}</div>
            <div className="mt-1 text-[11px] text-[var(--muted)]">تحتاج استكمال الإعداد</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="text-xs font-bold text-[var(--muted)]">متوقفة</div>
            <div className="mt-1 text-2xl font-black text-slate-500">{inactiveCount.toLocaleString("ar-EG")}</div>
            <div className="mt-1 text-[11px] text-[var(--muted)]">غير متاحة إدارياً</div>
          </CardContent>
        </Card>
      </div>

      <ServiceCatalogFilters>
        {categoryGroups.length ? categoryGroups.map((group) => (
          <section key={group.value} data-service-group className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-base font-black text-slate-950">{group.label}</h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-bold text-slate-600">
                {group.services.length.toLocaleString("ar-EG")} خدمة
              </span>
            </div>

            <div className="grid gap-3 xl:grid-cols-2">
              {group.services.map((service) => {
                const prices = pricesFor(service.id);
                const configuredDeviceCount = configuredDeviceCountFor(service);
                const readiness = readinessFor(service);
                const readinessLabel = readiness === "ready"
                  ? "جاهزة للحجز"
                  : readiness === "inactive" ? "متوقفة" : "إعداد ناقص";
                const serviceOffers = packageOffers.filter(
                  (offer) => offer.service_id === service.id && offer.device_key === null,
                );
                const searchText = [
                  service.name,
                  categoryLabel(service.operational_category),
                  ...prices.map((price) => price.device_name),
                ].join(" ").toLocaleLowerCase();

                return (
                  <details
                    key={service.id}
                    data-service-card
                    data-category={service.operational_category}
                    data-readiness={readiness}
                    data-search={searchText}
                    className="group overflow-hidden rounded-2xl border border-[var(--border)] bg-white shadow-sm transition-shadow open:shadow-md"
                  >
                    <summary className="flex min-h-24 cursor-pointer list-none items-center justify-between gap-3 px-4 py-4 sm:px-5">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-black text-slate-950">{service.name}</h3>
                          <span className={
                            "rounded-full px-2.5 py-1 text-[10px] font-black " +
                            (readiness === "ready"
                              ? "bg-emerald-50 text-emerald-700"
                              : readiness === "inactive"
                                ? "bg-slate-100 text-slate-500"
                                : "bg-amber-50 text-amber-800")
                          }>
                            {readinessLabel}
                          </span>
                          <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-bold text-slate-600">
                            {service.is_active ? "مفعلة إدارياً" : "غير مفعلة"}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs font-semibold text-[var(--muted)]">
                          <span>{categoryLabel(service.operational_category)}</span>
                          {service.requires_laser_device ? (
                            <span>{configuredDeviceCount} من {activeDevices.length} أجهزة جاهزة</span>
                          ) : (
                            <span>{service.duration_minutes} دقيقة</span>
                          )}
                          <span>
                            {service.requires_laser_device
                              ? "السعر حسب الجهاز"
                              : formatMoney(service.price_minor, service.currency)}
                          </span>
                        </div>
                      </div>
                      <ChevronDown size={18} className="shrink-0 text-slate-500 transition-transform group-open:rotate-180" />
                    </summary>

                    <div className="space-y-3 border-t border-[var(--border)] bg-slate-50/50 p-3 sm:p-4">
                      {canManageClinic ? (
                        <details className="group/settings rounded-xl border border-[var(--border)] bg-white">
                          <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
                            <span className="flex items-center gap-2 text-sm font-black text-slate-900">
                              <Settings2 size={15} /> تعديل بيانات الخدمة والأسعار
                            </span>
                            <ChevronDown size={15} className="transition-transform group-open/settings:rotate-180" />
                          </summary>
                          <div className="border-t border-[var(--border)] p-3">
                            <ServicePricingForm service={service} devicePrices={prices} devices={devices} />
                          </div>
                        </details>
                      ) : null}

                      {service.requires_laser_device ? (
                        <div className="space-y-2">
                          <div className="text-xs font-black text-slate-700">إعداد كل جهاز</div>
                          {activeDevices.length ? activeDevices.map((device) => {
                            const row = prices.find((item) => item.device_key === device.device_key);
                            const configured = Boolean(row?.configured && row.price_minor != null && row.duration_minutes != null);
                            const deviceOffers = packageOffers
                              .filter((offer) => offer.service_id === service.id && offer.device_key === device.device_key)
                              .sort((left, right) => left.sessions_count - right.sessions_count);
                            const activeOfferCount = deviceOffers.filter((offer) => offer.is_active).length;

                            return (
                              <details key={device.id} className="group/device rounded-xl border border-[var(--border)] bg-white">
                                <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-3 py-3 sm:px-4">
                                  <div className="flex min-w-0 items-center gap-2">
                                    <Cpu size={15} className="shrink-0 text-[var(--interactive)]" />
                                    <div className="min-w-0">
                                      <div className="truncate text-sm font-black text-slate-900">{device.name}</div>
                                      <div className="mt-1 text-[11px] text-[var(--muted)]">
                                        {configured && row?.price_minor != null
                                          ? formatMoney(row.price_minor, row.currency) + " · " + (row.duration_minutes ?? service.duration_minutes) + " دقيقة · " + activeOfferCount + " باكيدج مفعلة"
                                          : "يلزم تحديد سعر ومدة"}
                                      </div>
                                    </div>
                                  </div>
                                  <span className={
                                    "shrink-0 rounded-full px-2 py-1 text-[10px] font-black " +
                                    (configured ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800")
                                  }>
                                    {configured ? "مكتمل" : "ناقص"}
                                  </span>
                                </summary>
                                <div className="border-t border-[var(--border)] p-3 sm:p-4">
                                  <div className="mb-3 flex items-center gap-2 text-sm font-black text-slate-900">
                                    <PackageCheck size={15} /> الباكيدجات
                                  </div>
                                  <PackageOffersEditor
                                    serviceId={service.id}
                                    deviceKey={device.device_key}
                                    offers={deviceOffers}
                                    canManageClinic={canManageClinic}
                                    enabled={configured}
                                    disabledMessage="حدد سعر الجلسة والمدة لهذا الجهاز أولاً قبل تفعيل باكيدجاته."
                                  />
                                </div>
                              </details>
                            );
                          }) : (
                            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
                              لا توجد أجهزة ليزر نشطة. أضف جهازاً نشطاً لاستكمال إعداد الخدمة.
                            </div>
                          )}
                        </div>
                      ) : (
                        <details className="group/packages rounded-xl border border-[var(--border)] bg-white">
                          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
                            <span className="flex items-center gap-2 text-sm font-black text-slate-900">
                              <PackageCheck size={15} /> الباكيدجات
                              <span className="text-xs font-semibold text-[var(--muted)]">
                                ({serviceOffers.filter((offer) => offer.is_active).length} مفعلة)
                              </span>
                            </span>
                            <ChevronDown size={15} className="transition-transform group-open/packages:rotate-180" />
                          </summary>
                          <div className="border-t border-[var(--border)] p-3 sm:p-4">
                            <PackageOffersEditor
                              serviceId={service.id}
                              deviceKey={null}
                              offers={serviceOffers}
                              canManageClinic={canManageClinic}
                            />
                          </div>
                        </details>
                      )}
                    </div>
                  </details>
                );
              })}
            </div>
          </section>
        )) : (
          <div className="rounded-2xl border border-dashed border-[var(--border)] bg-white px-5 py-12 text-center">
            <div className="font-black text-slate-900">لا توجد خدمات مسجلة</div>
            <p className="mt-1 text-sm text-[var(--muted)]">أضف أول خدمة للبدء في إعداد كتالوج العيادة.</p>
          </div>
        )}
      </ServiceCatalogFilters>
    </>
  );
}
