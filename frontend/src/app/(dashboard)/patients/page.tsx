import { PermissionLink as Link } from "@/components/permission-link";
import { ArrowLeft, ArrowRight, CalendarPlus, Phone, PhoneCall, Search, UsersRound } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { StatusBadge } from "@/components/ui/status-badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { formatDateTime } from "@/lib/format";
import { labelForSource, labelForStatus } from "@/lib/status";
import { tiaRequest } from "@/lib/tia/api";
import type { ClinicLaserDevice, Patient, Service, ServicePackageOffer } from "@/lib/types";
import { PatientRegistrationForm } from "./patient-registration-form";
import { patientDisplayName } from "./patient-utils";

const PAGE_SIZE = 25;

const patientStatuses = [
  { value: "", label: "كل العملاء" },
  { value: "active", label: "نشط" },
  { value: "inactive", label: "غير نشط" },
  { value: "blocked", label: "محظور" },
] as const;

const patientSources = [
  { value: "", label: "كل المصادر" },
  { value: "whatsapp", label: "واتساب" },
  { value: "instagram", label: "إنستجرام" },
  { value: "facebook", label: "فيسبوك" },
  { value: "website", label: "الموقع" },
  { value: "referral", label: "ترشيح" },
  { value: "walk_in", label: "زيارة مباشرة" },
  { value: "campaign", label: "حملة" },
  { value: "phone", label: "اتصال" },
  { value: "email", label: "بريد إلكتروني" },
  { value: "other", label: "أخرى" },
] as const;

function statusDescription(patient: Patient) {
  if (patient.status === "active") return "نشط";
  if (patient.status === "inactive") return "غير نشط";
  if (patient.status === "blocked") return "محظور";
  return labelForStatus(patient.status);
}

type SearchState = {
  q: string;
  status: string;
  source: string;
  page: number;
};

function patientsHref(current: SearchState, changes: Partial<SearchState>) {
  const next = { ...current, ...changes };
  const params = new URLSearchParams();
  if (next.q) params.set("q", next.q);
  if (next.status) params.set("status", next.status);
  if (next.source) params.set("source", next.source);
  if (next.page > 1) params.set("page", String(next.page));
  const query = params.toString();
  return query ? "/patients?" + query : "/patients";
}

function PhoneAction({ phone }: { phone: string | null }) {
  if (!phone) return null;
  const dial = phone.replace(/[^\d+]/g, "");
  if (!dial) return null;
  return (
    <a
      href={"tel:" + dial}
      className={buttonVariants({ variant: "outline", size: "sm" })}
      aria-label="اتصال بالعميل"
    >
      <PhoneCall size={14} /> اتصال
    </a>
  );
}

export default async function PatientsPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; status?: string; source?: string; page?: string }>;
}) {
  const params = await searchParams;
  const q = (params.q || "").trim();
  const status = patientStatuses.some((item) => item.value === params.status) ? params.status || "" : "";
  const source = patientSources.some((item) => item.value === params.source) ? params.source || "" : "";
  const parsedPage = Number.parseInt(params.page || "1", 10);
  const page = Number.isFinite(parsedPage) ? Math.max(1, Math.min(parsedPage, 100_000)) : 1;
  const searchState = { q, status, source, page };

  const query = new URLSearchParams({
    limit: String(PAGE_SIZE + 1),
    offset: String((page - 1) * PAGE_SIZE),
  });
  if (q) query.set("q", q);
  if (status) query.set("status", status);
  if (source) query.set("source", source);

  const hasActiveFilters = Boolean(q || status || source);
  const [patientRows, packageOffers, laserDevices, services] = await Promise.all([
    tiaRequest<Patient[]>(`/crm/patients?${query.toString()}`),
    tiaRequest<ServicePackageOffer[]>("/booking/package-offers?active_only=true").catch(() => [] as ServicePackageOffer[]),
    tiaRequest<ClinicLaserDevice[]>("/inventory/laser-devices").catch(() => [] as ClinicLaserDevice[]),
    tiaRequest<Service[]>("/clinic/services").catch(() => [] as Service[]),
  ]);

  const hasNextPage = patientRows.length > PAGE_SIZE;
  const patients = patientRows.slice(0, PAGE_SIZE);
  const rangeStart = patients.length ? (page - 1) * PAGE_SIZE + 1 : 0;
  const rangeEnd = (page - 1) * PAGE_SIZE + patients.length;

  return (
    <>
      <PageHeader
        title="إدارة العملاء"
        description="ابحث عن العميل، صفِّ النتائج، وافتح ملفه أو ابدأ إجراءً سريعًا من نفس المكان."
        action={
          <PatientRegistrationForm
            offers={packageOffers.filter((offer) => offer.is_active)}
            devices={laserDevices.filter((device) => device.is_active)}
            services={services.filter((service) => service.is_active)}
          />
        }
      />

      <Card className="mb-4">
        <CardContent className="space-y-4 p-4 sm:p-5">
          <form method="get" action="/patients" className="grid gap-2 md:grid-cols-[minmax(220px,1fr)_210px_auto] md:items-end">
            <label className="block min-w-0 text-xs font-bold text-slate-700">
              البحث عن عميل
              <span className="relative mt-1.5 block">
                <Search className="absolute right-3 top-3 text-slate-400" size={16} />
                <Input
                  name="q"
                  defaultValue={q}
                  placeholder="الاسم أو رقم الهاتف..."
                  className="pr-9"
                  aria-label="ابحث بالاسم أو رقم الهاتف"
                />
              </span>
            </label>
            <label className="block text-xs font-bold text-slate-700">
              مصدر العميل
              <select name="source" defaultValue={source} className="form-control mt-1.5 h-10 min-h-10 w-full">
                {patientSources.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </label>
            <Button type="submit" className="w-full md:w-auto md:px-6"><Search size={15} /> بحث</Button>
            {status ? <input type="hidden" name="status" value={status} /> : null}
          </form>

          <div className="flex flex-wrap items-center gap-2" aria-label="فلترة حسب حالة العميل">
            <span className="ml-1 text-xs font-bold text-slate-500">الحالة</span>
            {patientStatuses.map((item) => {
              const active = status === item.value;
              return (
                <Link
                  key={item.value || "all"}
                  href={patientsHref(searchState, { status: item.value, page: 1 })}
                  aria-current={active ? "page" : undefined}
                  className={buttonVariants({
                    variant: active ? "default" : "outline",
                    size: "sm",
                    className: active ? "shadow-sm" : "bg-white",
                  })}
                >
                  {item.label}
                </Link>
              );
            })}
          </div>

          {hasActiveFilters ? (
            <div className="flex flex-wrap items-center gap-2 border-t border-[var(--border)] pt-3 text-xs text-[var(--muted)]">
              <span>الفلاتر الحالية:</span>
              {q ? <span className="rounded-full bg-slate-100 px-2.5 py-1">بحث: {q}</span> : null}
              {status ? <span className="rounded-full bg-slate-100 px-2.5 py-1">{patientStatuses.find((item) => item.value === status)?.label}</span> : null}
              {source ? <span className="rounded-full bg-slate-100 px-2.5 py-1">{patientSources.find((item) => item.value === source)?.label}</span> : null}
              <Link href="/patients" className="font-bold text-[var(--interactive)] underline underline-offset-2">مسح الفلاتر</Link>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-black text-slate-900">قائمة العملاء</div>
        <div className="text-xs text-[var(--muted)]" aria-live="polite">
          {patients.length ? `عرض ${rangeStart}–${rangeEnd}` : "لا توجد نتائج"} · الصفحة {page}
        </div>
      </div>

      <Card>
        <CardContent className="p-0 sm:p-0">
          {patients.length ? (
            <>
              <div className="divide-y divide-[var(--border)] lg:hidden">
                {patients.map((patient) => (
                  <article key={patient.id} className="p-4">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <Link
                          href={`/patients/${patient.id}`}
                          className="block truncate text-sm font-black text-slate-950 hover:text-[var(--interactive)]"
                        >
                          {patientDisplayName(patient)}
                        </Link>
                        <div className="mt-1 inline-flex items-center gap-1.5 text-xs text-[var(--muted)]">
                          <Phone size={13} />
                          <span dir="ltr">{patient.phone || "بدون رقم هاتف"}</span>
                        </div>
                      </div>
                      <StatusBadge domain="patient" status={patient.status} label={statusDescription(patient)} showIcon={false} />
                    </div>

                    <div className="mt-3 grid grid-cols-2 gap-3 rounded-xl bg-slate-50 p-3 text-xs">
                      <div>
                        <div className="text-[var(--muted)]">المصدر</div>
                        <div className="mt-1 font-bold text-slate-800">{labelForSource(patient.source)}</div>
                      </div>
                      <div>
                        <div className="text-[var(--muted)]">آخر تواصل</div>
                        <div className="mt-1 font-bold text-slate-800">{formatDateTime(patient.last_contact_at)}</div>
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap gap-2">
                      <Link href={`/patients/${patient.id}`} className={buttonVariants({ size: "sm" })}>
                        فتح الملف
                      </Link>
                      <Link
                        href={`/appointments?patient_id=${patient.id}&book=1`}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        <CalendarPlus size={14} /> حجز موعد
                      </Link>
                      <PhoneAction phone={patient.phone} />
                    </div>
                  </article>
                ))}
              </div>

              <div className="hidden lg:block">
                <div className="table-shell">
                  <table className="data-table min-w-[780px]">
                    <thead>
                      <tr>
                        <th>العميل</th>
                        <th>رقم الهاتف</th>
                        <th>مصدر العميل</th>
                        <th>الحالة</th>
                        <th>آخر تواصل</th>
                        <th>إجراءات</th>
                      </tr>
                    </thead>
                    <tbody>
                      {patients.map((patient) => (
                        <tr key={patient.id}>
                          <td className="font-bold">
                            <Link href={`/patients/${patient.id}`} className="interactive-link font-semibold text-[var(--interactive-strong)]">
                              {patientDisplayName(patient)}
                            </Link>
                          </td>
                          <td dir="ltr" className="text-right">{patient.phone || "—"}</td>
                          <td>{labelForSource(patient.source)}</td>
                          <td><StatusBadge domain="patient" status={patient.status} label={statusDescription(patient)} showIcon={false} /></td>
                          <td>{formatDateTime(patient.last_contact_at)}</td>
                          <td>
                            <div className="flex flex-wrap gap-1.5">
                              <Link href={`/patients/${patient.id}`} className={buttonVariants({ variant: "outline", size: "sm" })}>الملف</Link>
                              <Link href={`/appointments?patient_id=${patient.id}&book=1`} className={buttonVariants({ size: "sm" })}>حجز موعد</Link>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            <EmptyState
              icon={UsersRound}
              title={hasActiveFilters ? "لا توجد نتائج مطابقة" : "لا يوجد عملاء بعد"}
              description={hasActiveFilters ? "جرّب تغيير عبارة البحث أو الفلاتر الحالية." : "سيظهر العملاء هنا بعد إضافتهم أو استيراد بيانات العيادة."}
              action={hasActiveFilters ? <Link href="/patients" className={buttonVariants({ variant: "outline" })}>عرض كل العملاء</Link> : undefined}
            />
          )}
        </CardContent>
      </Card>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div className="text-xs text-[var(--muted)]">
          {patients.length ? `تم تحميل ${patients.length} من نتائج هذه الصفحة` : "لا توجد نتائج في هذه الصفحة"}
        </div>
        <nav className="flex items-center gap-2" aria-label="التنقل بين صفحات العملاء">
          {page > 1 ? (
            <Link href={patientsHref(searchState, { page: page - 1 })} className={buttonVariants({ variant: "outline", size: "sm" })}>
              <ArrowRight size={14} /> السابق
            </Link>
          ) : (
            <span className={buttonVariants({ variant: "outline", size: "sm", className: "pointer-events-none opacity-45" })}>
              <ArrowRight size={14} /> السابق
            </span>
          )}
          <span className="rounded-lg bg-[var(--interactive-soft)] px-3 py-2 text-xs font-black text-[var(--interactive-strong)]">
            {page.toLocaleString("ar-EG")}
          </span>
          {hasNextPage ? (
            <Link href={patientsHref(searchState, { page: page + 1 })} className={buttonVariants({ variant: "outline", size: "sm" })}>
              التالي <ArrowLeft size={14} />
            </Link>
          ) : (
            <span className={buttonVariants({ variant: "outline", size: "sm", className: "pointer-events-none opacity-45" })}>
              التالي <ArrowLeft size={14} />
            </span>
          )}
        </nav>
      </div>
    </>
  );
}
