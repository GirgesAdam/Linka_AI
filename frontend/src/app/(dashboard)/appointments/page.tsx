import { PermissionLink as Link } from "@/components/permission-link";
import { Ban, CalendarDays, ChevronLeft, ChevronRight, Plus, Search } from "lucide-react";

import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/ui/status-badge";
import { formatDateTime } from "@/lib/format";
import { appointmentLabels } from "@/lib/status";
import { tiaRequest } from "@/lib/tia/api";
import type {
  Appointment,
  AppointmentPatientLookup,
  BookingBranchSchedule,
  BookingBranchSchedulesResponse,
  ClinicLaserDevice,
  Doctor,
  PatientPackage,
  PulseBalance,
  Service,
  Staff,
} from "@/lib/types";
import { ManualAppointmentForm } from "./manual-appointment-form";
import { QuickAppointmentDialog } from "./quick-appointment-dialog";
import {
  PatientAppointmentIdentity,
  type AppointmentPatientDisplay,
} from "./patient-appointment-identity";
import {
  AvailabilityBlockControls,
  ReopenAvailabilityBlockButton,
} from "./availability-block-controls";
import { buildSchedulePeriods, isBookableFreePeriod } from "./schedule-periods";
import { ResourceFilter } from "./resource-filter";

type SearchParams = {
  patient_id?: string;
  book?: string;
  date?: string;
  branch_id?: string;
  manual_phone?: string;
  quick_phone?: string;
  quick_column?: string;
  quick_start?: string;
  quick_end?: string;
  book_time?: string;
  book_start?: string;
  book_end?: string;
  book_column?: string;
  booking_date?: string;
  column?: string | string[];
  view?: string;
};

type AvailabilityBlock = {
  id: string;
  branch_id: string;
  start_at: string;
  end_at: string;
  scope: "all_services" | "selected_services" | "selected_resources";
  service_ids: string[];
  target_keys: string[];
  reason: string | null;
};

type BookingBranchHour = BookingBranchSchedule["working_hours"][number];

const scheduleStatuses = new Set([
  "pending",
  "confirmed",
  "checked_in",
  "in_progress",
  "completed",
]);

function normalizePhoneIdentity(value: string | null | undefined) {
  if (!value) return "";
  let normalized = value.trim().replace(/[\s().-]/g, "");
  if (normalized.startsWith("0020") && normalized.length === 14) normalized = `+${normalized.slice(2)}`;
  else if (normalized.startsWith("01") && normalized.length === 11) normalized = `+20${normalized.slice(1)}`;
  else if (normalized.startsWith("20") && normalized.length === 12) normalized = `+${normalized}`;
  return normalized;
}

function phoneSearchVariants(value: string) {
  const identity = normalizePhoneIdentity(value);
  const variants = new Set([value.trim(), identity]);
  if (identity.startsWith("+20") && identity.length === 13) {
    variants.add(`0${identity.slice(3)}`);
    variants.add(identity.slice(1));
    variants.add(`00${identity.slice(1)}`);
  }
  return [...variants].filter(Boolean);
}

async function findPatientByPhone(value: string) {
  if (!value.trim()) return null;
  const resultSets = await Promise.all(
    phoneSearchVariants(value).map((variant) =>
      tiaRequest<AppointmentPatientLookup[]>(
        `/crm/patients/lookup?q=${encodeURIComponent(variant)}&limit=20&include_phone=true`,
      ).catch(() => []),
    ),
  );
  const identity = normalizePhoneIdentity(value);
  const candidates = [...new Map(resultSets.flat().map((patient) => [patient.id, patient])).values()];
  return candidates.find((patient) => normalizePhoneIdentity(patient.phone) === identity) || null;
}

function lookupPatientsByIds(patientIds: string[], includePhone = false) {
  return tiaRequest<AppointmentPatientLookup[]>("/crm/patients/lookup/batch", {
    method: "POST",
    body: JSON.stringify({
      patient_ids: [...new Set(patientIds)],
      include_phone: includePhone,
    }),
  });
}

function patientDisplayName(patient: AppointmentPatientLookup) {
  return `${patient.first_name} ${patient.last_name || ""}`.trim();
}

function dateInTimezone(timezone: string) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function addDays(value: string, days: number) {
  const date = new Date(`${value}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function weekdayFor(value: string) {
  const sundayBased = new Date(`${value}T12:00:00Z`).getUTCDay();
  return (sundayBased + 6) % 7;
}

function toMinutes(value: string) {
  const [hour, minute] = value.slice(0, 5).split(":").map(Number);
  return hour * 60 + minute;
}

function minuteInTimezone(value: string, timezone: string) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(value));
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return Number(values.hour) * 60 + Number(values.minute);
}

function minuteLabel(total: number) {
  const hour = Math.floor(total / 60);
  const minute = total % 60;
  return new Intl.DateTimeFormat("ar-EG", {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone: "UTC",
  }).format(new Date(Date.UTC(2026, 0, 1, hour, minute)));
}

function appointmentTime(value: string, timezone: string) {
  return new Intl.DateTimeFormat("ar-EG", {
    timeZone: timezone,
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(new Date(value));
}

type ScheduleColumnId = string;

type ScheduleColumn = {
  id: ScheduleColumnId;
  label: string;
  deviceKey?: string;
  operationalCategory?: "laser" | "dermatology" | "slimming";
};

type AppointmentDevicePrice = {
  service_id: string;
  device_key: string;
  device_name: string;
  price_minor: number | null;
  duration_minutes: number | null;
  currency: string;
  configured: boolean;
};

function buildScheduleColumns(devices: ClinicLaserDevice[]): ScheduleColumn[] {
  return [
    ...devices
      .filter((device) => device.is_active)
      .map((device) => ({
        id: `device:${device.device_key}`,
        label: device.name,
        deviceKey: device.device_key,
        operationalCategory: "laser" as const,
      })),
    { id: "dermatology", label: "جلدية", operationalCategory: "dermatology" },
    { id: "slimming", label: "تخسيس", operationalCategory: "slimming" },
    { id: "quick", label: "حجوزات سريعة" },
  ];
}

function requestedColumns(
  value: SearchParams["column"],
  scheduleColumns: ScheduleColumn[],
) {
  const raw = Array.isArray(value)
    ? value
    : value
      ? [value]
      : scheduleColumns.map((item) => item.id);
  const allowed = new Set(scheduleColumns.map((item) => item.id));
  const selected = raw.filter((item) => allowed.has(item));
  return selected.length ? selected : scheduleColumns.map((item) => item.id);
}

function appointmentColumn(
  appointment: Appointment,
  serviceById: Map<string, Service>,
): ScheduleColumnId {
  if (appointment.is_quick_booking) return "quick";
  if (appointment.laser_device_key) {
    return `device:${appointment.laser_device_key}`;
  }
  const category = serviceById.get(appointment.service_id)?.operational_category;
  if (category === "slimming") return "slimming";
  return "dermatology";
}

function appointmentsForColumn(
  appointments: Appointment[],
  column: ScheduleColumnId,
  serviceById: Map<string, Service>,
) {
  if (column === "quick") {
    return appointments.filter((appointment) => appointment.is_quick_booking === true);
  }
  return appointments.filter(
    (appointment) =>
      appointment.is_quick_booking !== true &&
      appointmentColumn(appointment, serviceById) === column,
  );
}

function scheduleHref(current: SearchParams, date: string, branchId: string) {
  const query = new URLSearchParams({ date, branch_id: branchId });
  if (current.patient_id) query.set("patient_id", current.patient_id);
  if (current.view) query.set("view", current.view);
  const columns = Array.isArray(current.column) ? current.column : current.column ? [current.column] : [];
  columns.forEach((column) => query.append("column", column));
  return `/appointments?${query.toString()}`;
}

function ScheduleViewToggle({ currentParams, date, branchId }: { currentParams: SearchParams; date: string; branchId: string }) {
  const groups = currentParams.view
    ? [{ active: currentParams.view, visibility: "flex" }]
    : [{ active: "agenda", visibility: "flex lg:hidden" }, { active: "grid", visibility: "hidden lg:flex" }];
  return (
    <>
      {groups.map(({ active, visibility }) => (
        <nav key={active} className={visibility + " flex-wrap gap-2"} aria-label="طريقة عرض المواعيد">
          {(["agenda", "grid"] as const).map((view) => (
            <Link key={view} href={scheduleHref({ ...currentParams, view }, date, branchId)} aria-current={active === view ? "true" : undefined} className={"inline-flex min-h-11 items-center rounded-lg border px-3 text-xs font-bold focus-visible:outline-2 focus-visible:outline-[var(--accent)] " + (active === view ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent-strong)]" : "border-slate-200 text-slate-700")}>
              {view === "agenda" ? "قائمة" : "جدول الموارد"}
            </Link>
          ))}
        </nav>
      ))}
    </>
  );
}

function resourceFilterHref(current: SearchParams, date: string, branchId: string, column?: ScheduleColumnId) {
  const query = new URLSearchParams({ date, branch_id: branchId });
  if (current.patient_id) query.set("patient_id", current.patient_id);
  if (current.view) query.set("view", current.view);
  if (column) query.append("column", column);
  return `/appointments?${query.toString()}`;
}

function quickBookingHref(
  current: SearchParams,
  date: string,
  branchId: string,
  column: ScheduleColumnId,
  start: number,
  end: number,
) {
  const query = new URLSearchParams({ date, branch_id: branchId });
  const columns = Array.isArray(current.column) ? current.column : current.column ? [current.column] : [];
  columns.forEach((value) => query.append("column", value));
  if (current.view) query.set("view", current.view);
  query.set("quick_column", column);
  query.set("quick_start", String(start));
  query.set("quick_end", String(end));
  return `/appointments?${query.toString()}`;
}

function availabilityBlockScopeLabel(
  block: AvailabilityBlock,
  serviceById: Map<string, Service>,
  scheduleColumns: ScheduleColumn[],
) {
  if (block.scope === "all_services") return "كل التخصصات";
  if (block.scope === "selected_services") {
    const names = block.service_ids.map((id) => serviceById.get(id)?.name).filter(Boolean) as string[];
    if (names.length <= 2 && names.length) return `قفل قديم: ${names.join(" + ")}`;
    return `قفل قديم: ${block.service_ids.length.toLocaleString("ar-EG")} خدمات`;
  }
  const labels = block.target_keys.map(
    (key) => scheduleColumns.find((column) => column.id === key)?.label || key,
  );
  if (labels.length <= 2) return labels.join(" + ") || "تخصصات محددة";
  return `${labels.length.toLocaleString("ar-EG")} تخصصات`;
}

function blocksForColumn(blocks: AvailabilityBlock[], column: ScheduleColumnId) {
  if (column === "quick") return [];
  return blocks.filter((block) => {
    if (block.scope === "all_services") return true;
    if (block.scope === "selected_resources") return block.target_keys.includes(column);
    // Legacy selected-service scopes remain enforced by canonical availability, but a
    // partial service scope must not be painted as if the whole resource column is closed.
    return false;
  });
}

function MobileAgenda({ appointments, blocks, hours, timezone, patientDetails, serviceById, scheduleColumns, visibleColumns, selectedDate, branchId, currentParams, allowQuickBooking, availabilityTruthAvailable, minimumInlineStartMinutes }: {
  appointments: Appointment[];
  blocks: AvailabilityBlock[];
  hours: BookingBranchHour[];
  timezone: string;
  patientDetails: Map<string, AppointmentPatientDisplay>;
  serviceById: Map<string, Service>;
  scheduleColumns: ScheduleColumn[];
  visibleColumns: ScheduleColumnId[];
  selectedDate: string;
  branchId: string;
  currentParams: SearchParams;
  allowQuickBooking: boolean;
  availabilityTruthAvailable: boolean;
  minimumInlineStartMinutes?: number;
}) {
  const visible = appointments
    .filter((appointment) => visibleColumns.includes(appointmentColumn(appointment, serviceById)))
    .slice()
    .sort((a, b) => a.start_at.localeCompare(b.start_at));
  const quickVisible = visibleColumns.includes("quick");
  const quickIntervals = hours
    .slice()
    .sort((a, b) => a.start_time.localeCompare(b.start_time))
    .map((hour) => ({ start: toMinutes(hour.start_time), end: toMinutes(hour.end_time) }));
  const inlineBookingColumns = availabilityTruthAvailable
    ? scheduleColumns
        .filter((column) => column.id !== "quick" && visibleColumns.includes(column.id))
        .map((column) => ({
          column,
          periods: hours
            .slice()
            .sort((a, b) => a.start_time.localeCompare(b.start_time))
            .flatMap((interval) =>
              buildSchedulePeriods(
                appointmentsForColumn(appointments, column.id, serviceById),
                interval,
                timezone,
                blocksForColumn(blocks, column.id),
              ).filter((period) => isBookableFreePeriod(period, minimumInlineStartMinutes)),
            ),
        }))
        .filter((item) => item.periods.length > 0)
    : [];

  return (
    <div className={currentParams.view === "grid" ? "hidden" : currentParams.view === "agenda" ? "space-y-3" : "space-y-3 lg:hidden"} aria-label="mobile appointment agenda">
      {allowQuickBooking && quickVisible && quickIntervals.length > 0 && (
        <section aria-label="exception quick booking" className="rounded-2xl border border-amber-200 bg-amber-50/70 p-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 text-sm font-black text-amber-950">الحجز السريع الاستثنائي <span className="rounded-full border border-amber-300 bg-white px-2 py-0.5 text-xs font-black text-amber-800">استثناء</span></div>
              <div className="mt-1 text-[11px] font-semibold text-amber-800">للحالات الضرورية فقط. يمكن إضافة موعد حتى لو الوقت مشغول.</div>
            </div>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {quickIntervals.map((period) => (
              <Link key={`${period.start}-${period.end}`} href={quickBookingHref(currentParams, selectedDate, branchId, "quick", period.start, period.end)} className="flex min-h-11 items-center justify-between gap-3 rounded-xl border border-amber-200 bg-white px-3 py-2 text-sm font-black text-amber-900 transition hover:border-amber-300 focus:outline-none focus:ring-2 focus:ring-amber-200">
                <span>حجز سريع</span><span className="text-xs font-bold text-amber-700">{minuteLabel(period.start)} – {minuteLabel(period.end)}</span>
              </Link>
            ))}
          </div>
        </section>
      )}
      {blocks.map((block) => <div key={block.id} className="rounded-2xl border border-rose-200 bg-rose-50 p-3"><div className="flex items-center justify-between gap-3"><div><div className="text-sm font-black text-rose-950">فترة غير متاحة</div><div className="mt-1 text-xs font-bold text-rose-800">{appointmentTime(block.start_at, timezone)} – {appointmentTime(block.end_at, timezone)}{block.reason ? ` · ${block.reason}` : ""}</div><div className="mt-1 text-[11px] font-black text-rose-700">{availabilityBlockScopeLabel(block, serviceById, scheduleColumns)}</div></div><ReopenAvailabilityBlockButton blockId={block.id} /></div></div>)}
      <h3 className="text-sm font-bold text-slate-900">مواعيد اليوم</h3>
      {!visible.length && <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm font-semibold text-slate-500">لا توجد مواعيد مسجلة في الأعمدة الظاهرة لهذا اليوم.</div>}
      {visible.map((appointment) => {
        const service = serviceById.get(appointment.service_id);
        const resource = scheduleColumns.find((item) => item.id === appointmentColumn(appointment, serviceById));
        return (
          <Link key={appointment.id} href={`/appointments/${appointment.id}`} className="interactive-surface grid grid-cols-[4.5rem_minmax(0,1fr)] gap-3 rounded-2xl border border-slate-200 bg-white p-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]">
            <div className="border-l border-slate-100 pl-3 text-left" dir="ltr">
              <div className="text-sm font-black text-slate-950">{appointmentTime(appointment.start_at, timezone)}</div>
              <div className="mt-1 text-xs font-semibold text-slate-600">{appointmentTime(appointment.end_at, timezone)}</div>
            </div>
            <div className="min-w-0">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <PatientAppointmentIdentity patient={patientDetails.get(appointment.patient_id)} />
                  <div className="mt-0.5 truncate text-xs font-semibold text-slate-600">{service?.name || "خدمة"}</div>
                </div>
                <StatusBadge domain="appointment" status={appointment.status} showIcon={false} className="shrink-0" />
              </div>
              <div className="mt-2 text-[11px] font-bold text-[var(--accent-strong)]">{resource?.label || "موعد"}</div>
            </div>
          </Link>
        );
      })}
      {allowQuickBooking && inlineBookingColumns.length > 0 && (
        <section aria-label="inline appointment booking" className="rounded-2xl border border-slate-200 bg-white p-3">
          <div className="text-sm font-black text-slate-900">الفترات المتاحة</div>
          <div className="mt-1 text-[11px] font-semibold text-slate-500">كل فترة فاضية لها نقطة حجز واحدة. اختيار الوقت النهائي يتم من التوفر الفعلي داخل نموذج الحجز.</div>
          <div className="mt-3 space-y-3">
            {inlineBookingColumns.map(({ column, periods }) => (
              <div key={column.id}>
                <div className="mb-1.5 text-[11px] font-black text-slate-600">{column.label}</div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {periods.map((period) => {
                    return (
                      <Link
                        key={`${column.id}-${period.start}-${period.end}`}
                        href={quickBookingHref(currentParams, selectedDate, branchId, column.id, period.start, period.end)}
                        className="group flex min-h-12 items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 px-3 py-2 text-xs font-black text-slate-700 transition active:bg-[var(--accent-soft)] focus:outline-none focus:ring-2 focus:ring-[var(--accent-ring)]"
                        aria-label={`حجز في الفترة من ${minuteLabel(period.start)} إلى ${minuteLabel(period.end)} - ${column.label}`}
                      >
                        <span dir="ltr">{minuteLabel(period.start)} – {minuteLabel(period.end)}</span>
                        <span className="grid size-8 shrink-0 place-items-center rounded-full border border-[var(--accent-border)] bg-white text-[var(--accent-strong)] shadow-sm transition group-hover:scale-105 group-hover:border-[var(--accent)]">
                          <Plus size={16} />
                        </span>
                      </Link>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

    </div>
  );
}

function DailySchedule({
  appointments,
  blocks,
  hours,
  timezone,
  patientDetails,
  serviceById,
  scheduleColumns,
  visibleColumns,
  selectedDate,
  branchId,
  currentParams,
  allowQuickBooking,
  availabilityTruthAvailable,
  minimumInlineStartMinutes,
}: {
  appointments: Appointment[];
  blocks: AvailabilityBlock[];
  hours: BookingBranchHour[];
  timezone: string;
  patientDetails: Map<string, AppointmentPatientDisplay>;
  serviceById: Map<string, Service>;
  scheduleColumns: ScheduleColumn[];
  visibleColumns: ScheduleColumnId[];
  selectedDate: string;
  branchId: string;
  currentParams: SearchParams;
  allowQuickBooking: boolean;
  availabilityTruthAvailable: boolean;
  minimumInlineStartMinutes?: number;
}) {
  if (!hours.length) {
    return (
      <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-5 py-12 text-center">
        <CalendarDays className="mx-auto text-slate-400" size={28} />
        <div className="mt-3 font-black text-slate-900">العيادة مغلقة في اليوم ده</div>
        <div className="mt-1 text-sm text-[var(--muted)]">اختار يوم تاني لعرض جدول المواعيد.</div>
      </div>
    );
  }

  const rendered = new Set<string>();
  const columns = scheduleColumns.filter((column) => visibleColumns.includes(column.id));

  return (
    <>
      <MobileAgenda appointments={appointments} blocks={blocks} hours={hours} timezone={timezone} patientDetails={patientDetails} serviceById={serviceById} scheduleColumns={scheduleColumns} visibleColumns={visibleColumns} selectedDate={selectedDate} branchId={branchId} currentParams={currentParams} allowQuickBooking={allowQuickBooking} availabilityTruthAvailable={availabilityTruthAvailable} minimumInlineStartMinutes={minimumInlineStartMinutes} />
      <div className={currentParams.view === "agenda" ? "hidden" : currentParams.view === "grid" ? "min-w-0 space-y-4" : "hidden min-w-0 space-y-4 lg:block"}>
      {hours
        .slice()
        .sort((a, b) => a.start_time.localeCompare(b.start_time))
        .map((interval, intervalIndex) => {
          const start = toMinutes(interval.start_time);
          const end = toMinutes(interval.end_time);
          return (
            <div key={`${interval.start_time}-${interval.end_time}-${intervalIndex}`} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="جدول المواعيد حسب الموارد">
                <div className="grid" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(230px, 1fr))`, minWidth: columns.length * 230 }}>
                  {columns.map((column) => {
                    const columnAppointments = appointmentsForColumn(
                      appointments,
                      column.id,
                      serviceById,
                    );
                    const periods = buildSchedulePeriods(
                      columnAppointments,
                      interval,
                      timezone,
                      blocksForColumn(blocks, column.id),
                    );
                    periods.forEach((period) => period.appointments.forEach((appointment) => rendered.add(appointment.id)));

                    return (
                      <div key={column.id} className={`min-w-0 border-l first:border-l-0 ${column.id === "quick" ? "border-amber-200 bg-amber-50/20" : "border-slate-200"}`}>
                        <div className={`sticky top-0 z-10 border-b px-3 py-3 text-center text-sm font-black ${column.id === "quick" ? "border-amber-200 bg-amber-50 text-amber-950" : "border-slate-200 bg-white text-slate-900"}`}>
                          <div className="flex items-center justify-center gap-2">
                            <span>
                              {column.label}
                              <span className={`mr-2 text-[11px] font-bold ${column.id === "quick" ? "text-amber-700" : "text-slate-400"}`}>
                                {columnAppointments.length.toLocaleString("ar-EG")}
                              </span>
                            </span>
                            {column.id === "quick" && <span className="rounded-full border border-amber-300 bg-white px-2 py-0.5 text-xs font-black text-amber-800">استثناء</span>}
                          </div>
                          {column.id === "quick" && <div className="mt-1 text-xs font-semibold text-amber-700">للحالات الضرورية فقط · يسمح بالتداخل المقصود</div>}
                          {allowQuickBooking && column.id === "quick" && (
                            <Link
                              href={quickBookingHref(currentParams, selectedDate, branchId, "quick", start, end)}
                              className="mt-2 inline-flex items-center gap-1 rounded-full border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-black text-amber-900 transition hover:bg-amber-100 focus:outline-none focus:ring-2 focus:ring-amber-200"
                            >
                              <Plus size={13} />
                              حجز سريع
                            </Link>
                          )}
                        </div>
                        <div className="divide-y divide-slate-100">
                          {periods.map((period, periodIndex) => {
                            const isBlocked = Boolean(period.block);
                            const isAvailable = period.appointments.length === 0 && !isBlocked;
                            const availabilityUnknown = isAvailable && !availabilityTruthAvailable;
                            return (
                              <div key={`${column.id}-${period.start}-${period.end}-${periodIndex}`} className={isBlocked ? "bg-rose-50 p-2" : availabilityUnknown ? "bg-amber-50/60 p-2" : isAvailable ? "bg-emerald-50/40 p-2" : "bg-white p-2"}>
                                <div className="mb-2 flex items-center justify-between gap-2 text-[11px] font-bold">
                                  <span className="text-slate-700">{minuteLabel(period.start)} – {minuteLabel(period.end)}</span>
                                  {isBlocked ? <span className="inline-flex items-center gap-1 text-rose-700"><Ban size={12} /> غير متاحة</span> : availabilityUnknown ? <span className="text-amber-700">حالة التوفر غير مؤكدة</span> : isAvailable && column.id !== "quick" ? <span className="text-emerald-700">متاح</span> : null}
                                  {isAvailable && !availabilityUnknown && column.id === "quick" && <span className="text-slate-600">لا توجد حجوزات سريعة</span>}
                                </div>
                                {isBlocked ? (
                                  <div className="space-y-2">
                                    <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-bold text-rose-900">{period.block?.reason || "الفترة مقفولة للحجوزات الجديدة"}{period.appointments.length ? " · المواعيد الموجودة بالفعل لم تتغير" : ""}</div>
                                    {period.block && <div className="flex items-center justify-between gap-2"><div className="text-[11px] font-black text-rose-700">{availabilityBlockScopeLabel(period.block, serviceById, scheduleColumns)}</div><ReopenAvailabilityBlockButton blockId={period.block.id} compact /></div>}
                                    {period.appointments.map((appointment) => {
                                      const service = serviceById.get(appointment.service_id);
                                      return <Link key={appointment.id} href={`/appointments/${appointment.id}`} className="interactive-surface block rounded-xl border border-slate-200 bg-white px-3 py-2.5 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"><div className="flex items-start justify-between gap-2"><div className="min-w-0"><PatientAppointmentIdentity patient={patientDetails.get(appointment.patient_id)} /><div className="mt-0.5 truncate text-xs font-semibold text-slate-600">{service?.name || "خدمة"}</div></div><StatusBadge domain="appointment" status={appointment.status} showIcon={false} className="shrink-0" /></div><div className="mt-2 text-xs font-bold text-[var(--accent-strong)]">{appointmentTime(appointment.start_at, timezone)} – {appointmentTime(appointment.end_at, timezone)}</div></Link>;
                                    })}
                                  </div>
                                ) : isAvailable ? (
                                  !allowQuickBooking || column.id === "quick" || availabilityUnknown || !isBookableFreePeriod(period, minimumInlineStartMinutes) ? (
                                    <div className="min-h-12 rounded-xl border border-dashed border-slate-200 bg-white/80" />
                                  ) : (
                                    <div className="group relative min-h-12 rounded-xl border border-dashed border-slate-200 bg-white/80">
                                      <Link
                                        href={quickBookingHref(
                                          currentParams,
                                          selectedDate,
                                          branchId,
                                          column.id,
                                          period.start,
                                          period.end,
                                        )}
                                        aria-label={`حجز في الفترة من ${minuteLabel(period.start)} إلى ${minuteLabel(period.end)} - ${column.label}`}
                                        className="absolute inset-0 grid place-items-center rounded-xl text-[var(--accent-strong)] outline-none transition hover:bg-[var(--accent-soft)] focus:bg-[var(--accent-soft)] focus:ring-2 focus:ring-[var(--accent-ring)]"
                                      >
                                        <span className="grid size-8 place-items-center rounded-full border border-[var(--accent-border)] bg-white shadow-sm transition-colors group-hover:border-[var(--accent)]">
                                          <Plus size={17} />
                                        </span>
                                      </Link>
                                    </div>
                                  )
                                ) : (
                                  <div className="space-y-2">
                                    {period.appointments.map((appointment) => {
                                      const service = serviceById.get(appointment.service_id);
                                      return (
                                        <Link
                                          key={appointment.id}
                                          href={`/appointments/${appointment.id}`}
                                          className="block rounded-xl border border-slate-200 bg-white px-3 py-2.5 shadow-sm transition hover:border-[var(--accent)] hover:shadow-md focus:outline-none focus:ring-2 focus:ring-[var(--accent-ring)]"
                                        >
                                          <div className="flex items-start justify-between gap-2">
                                            <div className="min-w-0">
                                              <PatientAppointmentIdentity patient={patientDetails.get(appointment.patient_id)} />
                                              <div className="mt-0.5 truncate text-xs font-semibold text-slate-600">{service?.name || "خدمة"}</div>
                                            </div>
                                            <StatusBadge domain="appointment" status={appointment.status} showIcon={false} className="shrink-0" />
                                          </div>
                                          <div className="mt-2 text-xs font-bold text-[var(--accent-strong)]">
                                            {appointmentTime(appointment.start_at, timezone)} – {appointmentTime(appointment.end_at, timezone)}
                                          </div>
                                        </Link>
                                      );
                                    })}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          );
        })}

      {appointments.some((appointment) => !rendered.has(appointment.id) && visibleColumns.includes(appointmentColumn(appointment, serviceById))) && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
          <div className="text-sm font-black text-amber-950">مواعيد خارج ساعات العمل الحالية</div>
          <div className="mt-2 grid gap-2 md:grid-cols-2">
            {appointments
              .filter((appointment) => !rendered.has(appointment.id) && visibleColumns.includes(appointmentColumn(appointment, serviceById)))
              .map((appointment) => (
                <Link key={appointment.id} href={`/appointments/${appointment.id}`} className="interactive-surface rounded-xl border border-transparent bg-white p-3 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]">
                  <PatientAppointmentIdentity patient={patientDetails.get(appointment.patient_id)} />
                  <div className="mt-1 text-xs text-slate-600">
                    {serviceById.get(appointment.service_id)?.name || "خدمة"} · {appointmentTime(appointment.start_at, timezone)} – {appointmentTime(appointment.end_at, timezone)}
                  </div>
                </Link>
              ))}
          </div>
        </div>
      )}
      </div>
    </>
  );
}

export default async function AppointmentsPage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const raw = await searchParams;
  const patientId = raw.patient_id;
  const manualPhone = (raw.manual_phone || "").trim();
  const quickPhone = (raw.quick_phone || "").trim();

  const [branchScheduleResponse, services, doctors, staff, laserDevices, devicePrices] = await Promise.all([
    tiaRequest<BookingBranchSchedulesResponse>("/booking/branch-schedules"),
    tiaRequest<Service[]>("/clinic/services"),
    tiaRequest<Doctor[]>("/clinic/doctors"),
    tiaRequest<Staff[]>("/clinic/staff"),
    tiaRequest<ClinicLaserDevice[]>("/inventory/laser-devices").catch(() => []),
    tiaRequest<AppointmentDevicePrice[]>("/inventory/laser-prices").catch(() => []),
  ]);
  const branchSchedules = branchScheduleResponse.branches;
  const scheduleColumns = buildScheduleColumns(laserDevices);
  const visibleColumns = requestedColumns(raw.column, scheduleColumns);
  const quickColumn = scheduleColumns.find((item) => item.id === raw.quick_column) || null;
  const quickStart = Number(raw.quick_start);
  const quickEnd = Number(raw.quick_end);
  const quickWindow =
    quickColumn &&
    visibleColumns.includes(quickColumn.id) &&
    Number.isInteger(quickStart) &&
    Number.isInteger(quickEnd) &&
    quickStart >= 0 &&
    quickEnd > quickStart &&
    quickEnd <= 24 * 60
      ? { column: quickColumn.id, start: quickStart, end: quickEnd }
      : null;

  const activeBranches = branchSchedules.filter((branch) => branch.is_active);
  const selectedBranch =
    activeBranches.find((branch) => branch.id === raw.branch_id) ||
    activeBranches[0] ||
    null;
  const timezone = selectedBranch?.timezone || branchScheduleResponse.workspace_timezone || "Africa/Cairo";
  const today = dateInTimezone(timezone);
  const currentMinute = minuteInTimezone(new Date().toISOString(), timezone);
  const selectedDate = /^\d{4}-\d{2}-\d{2}$/.test(raw.date || "") ? raw.date! : today;
  const bookingDateForForm = /^\d{4}-\d{2}-\d{2}$/.test(raw.booking_date || "")
    ? raw.booking_date!
    : selectedDate;
  const inlineBookingColumn = raw.book === "1"
    ? scheduleColumns.find((column) => column.id !== "quick" && column.id === raw.book_column) || null
    : null;
  const rawInlineWindowStart = Number(raw.book_start);
  const rawInlineWindowEnd = Number(raw.book_end);
  const inlineBookingWindow =
    raw.book === "1" &&
    bookingDateForForm === selectedDate &&
    Number.isInteger(rawInlineWindowStart) &&
    Number.isInteger(rawInlineWindowEnd) &&
    rawInlineWindowStart >= 0 &&
    rawInlineWindowEnd > rawInlineWindowStart &&
    rawInlineWindowEnd <= 24 * 60
      ? { start: rawInlineWindowStart, end: rawInlineWindowEnd }
      : undefined;
  const rawInlineStart = Number(raw.book_time);
  const inlineBookingStartMinutes =
    raw.book === "1" &&
    bookingDateForForm === selectedDate &&
    Number.isInteger(rawInlineStart) &&
    rawInlineStart >= 0 &&
    rawInlineStart < 24 * 60 &&
    (!inlineBookingWindow || (rawInlineStart >= inlineBookingWindow.start && rawInlineStart < inlineBookingWindow.end))
      ? rawInlineStart
      : undefined;
  const weekday = weekdayFor(selectedDate);
  const workingHours = (selectedBranch?.working_hours || []).filter((hour) => hour.weekday === weekday);

  const query = new URLSearchParams({
    limit: "200",
    scope: "all",
    date: selectedDate,
  });
  if (selectedBranch) query.set("branch_id", selectedBranch.id);
  if (patientId) query.set("patient_id", patientId);

  const [allAppointments, selectedPatient, availabilityBlockState] = await Promise.all([
    tiaRequest<Appointment[]>(`/booking/appointments?${query.toString()}`),
    patientId
      ? lookupPatientsByIds([patientId], true)
          .then((patients) => patients[0] ?? null)
          .catch(() => null)
      : Promise.resolve(null),
    selectedBranch
      ? tiaRequest<AvailabilityBlock[]>(`/booking/availability-blocks?branch_id=${selectedBranch.id}&date=${selectedDate}`)
          .then((blocks) => ({ blocks, failed: false }))
          .catch(() => ({ blocks: [] as AvailabilityBlock[], failed: true }))
      : Promise.resolve({ blocks: [] as AvailabilityBlock[], failed: false }),
  ]);
  const availabilityBlocks = availabilityBlockState.blocks;
  const availabilityTruthAvailable = !availabilityBlockState.failed;
  const appointments = allAppointments.filter((appointment) => scheduleStatuses.has(appointment.status));
  const appointmentPatientIds = appointments.map((appointment) => appointment.patient_id);

  const [appointmentPatients, manualPatient, quickPatient] = await Promise.all([
    appointmentPatientIds.length
      ? lookupPatientsByIds(appointmentPatientIds, true).catch(() => [])
      : Promise.resolve([] as AppointmentPatientLookup[]),
    findPatientByPhone(manualPhone),
    quickWindow ? findPatientByPhone(quickPhone) : Promise.resolve(null),
  ]);

  const [selectedPackages, selectedPulseBalances] = selectedPatient
    ? await Promise.all([
        tiaRequest<PatientPackage[]>(`/booking/patients/${selectedPatient.id}/packages?usable_only=true`).catch(() => []),
        tiaRequest<PulseBalance[]>(`/booking/patients/${selectedPatient.id}/pulse-balance`).catch(() => []),
      ])
    : [[], []];

  const [manualPackages, manualHistory, manualPulseBalances] = manualPatient
    ? await Promise.all([
        tiaRequest<PatientPackage[]>(`/booking/patients/${manualPatient.id}/packages?usable_only=true`).catch(() => []),
        tiaRequest<Appointment[]>(`/booking/appointments?patient_id=${manualPatient.id}&scope=all&limit=20`).catch(() => []),
        tiaRequest<PulseBalance[]>(`/booking/patients/${manualPatient.id}/pulse-balance`).catch(() => []),
      ])
    : [[], [], []];

  const [quickPackages, quickHistory, quickPulseBalances] = quickPatient
    ? await Promise.all([
        tiaRequest<PatientPackage[]>(`/booking/patients/${quickPatient.id}/packages?usable_only=true`).catch(() => []),
        tiaRequest<Appointment[]>(`/booking/appointments?patient_id=${quickPatient.id}&scope=all&limit=20`).catch(() => []),
        tiaRequest<PulseBalance[]>(`/booking/patients/${quickPatient.id}/pulse-balance`).catch(() => []),
      ])
    : [[], [], []];

  const defaultBranchId = selectedBranch?.id;

  const patientDetails = new Map<string, AppointmentPatientDisplay>(
    appointmentPatients.map((patient) => [
      patient.id,
      { name: patientDisplayName(patient), phone: patient.phone },
    ]),
  );
  if (selectedPatient) {
    patientDetails.set(selectedPatient.id, {
      name: patientDisplayName(selectedPatient),
      phone: selectedPatient.phone,
    });
  }
  const serviceNames = new Map(services.map((service) => [service.id, service.name]));
  const serviceById = new Map(services.map((service) => [service.id, service]));
  const currentParams: SearchParams = {
    patient_id: patientId,
    date: selectedDate,
    branch_id: selectedBranch?.id,
    column: visibleColumns,
    view: raw.view === "agenda" || raw.view === "grid" ? raw.view : undefined,
  };

  return (
    <>
      <PageHeader
        title="المواعيد"
        description={
          selectedPatient
            ? `جدول مواعيد ${patientDetails.get(selectedPatient.id)?.name || "العميل"} حسب اليوم.`
            : "جدول يومي واضح مبني على ساعات عمل العيادة."
        }
        action={
          selectedPatient ? (
            <Link href={`/patients/${selectedPatient.id}`} className="inline-flex items-center gap-1 text-sm font-bold text-[var(--accent-strong)] hover:text-[var(--accent-strong)]">
              الرجوع إلى ملف العميل <ChevronLeft size={15} />
            </Link>
          ) : undefined
        }
      />

      {selectedPatient && selectedBranch && (
        <details open={raw.book === "1"} className="group mb-3 overflow-hidden rounded-xl border border-slate-200 bg-white">
          <summary className="flex min-h-11 cursor-pointer items-center gap-2 bg-[var(--accent)] px-4 py-2.5 text-sm font-bold text-white focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-white group-open:bg-[var(--accent-strong)]">
            <Plus size={17} /> حجز موعد جديد للعميل
          </summary>
          <div className="border-t border-slate-100 p-4">
            <ManualAppointmentForm
              key={`patient-booking-${selectedBranch.id}-${bookingDateForForm}-${inlineBookingColumn?.id || "any"}-${inlineBookingWindow?.start ?? "none"}-${inlineBookingWindow?.end ?? "none"}-${inlineBookingStartMinutes ?? "none"}`}
              mode="existing"
              phone={selectedPatient.phone || ""}
              bookingDate={bookingDateForForm}
              branchId={selectedBranch.id}
              patientId={selectedPatient.id}
              patientName={`${selectedPatient.first_name} ${selectedPatient.last_name || ""}`.trim()}
              services={services}
              doctors={doctors}
              staff={staff}
              packages={selectedPackages}
              pulseBalances={selectedPulseBalances}
              devicePrices={devicePrices}
              timezone={timezone}
              preferredStartMinutes={inlineBookingStartMinutes}
              windowStartMinutes={inlineBookingWindow?.start}
              windowEndMinutes={inlineBookingWindow?.end}
              fixedLaserDeviceKey={inlineBookingColumn?.deviceKey}
              allowedOperationalCategory={inlineBookingColumn?.operationalCategory}
            />
          </div>
        </details>
      )}

      {!selectedPatient && (
        <details open={raw.book === "1" || Boolean(manualPhone)} className="group mb-3 overflow-hidden rounded-xl border border-slate-200 bg-white">
          <summary className="flex min-h-11 cursor-pointer items-center gap-2 bg-[var(--accent)] px-4 py-2.5 text-sm font-bold text-white focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-white group-open:bg-[var(--accent-strong)]">
            <Plus size={17} /> إضافة موعد
          </summary>
          <div className="border-t border-slate-100 p-4">
            <form method="get" className="grid max-w-2xl gap-2 sm:grid-cols-[minmax(150px,0.8fr)_minmax(220px,1fr)_auto]">
              <input type="hidden" name="date" value={selectedDate} />
               {currentParams.view && <input type="hidden" name="view" value={currentParams.view} />}
              {selectedBranch && <input type="hidden" name="branch_id" value={selectedBranch.id} />}
              {raw.book === "1" && <input type="hidden" name="book" value="1" />}
              {typeof inlineBookingStartMinutes === "number" && <input type="hidden" name="book_time" value={String(inlineBookingStartMinutes)} />}
              {inlineBookingWindow && <input type="hidden" name="book_start" value={String(inlineBookingWindow.start)} />}
              {inlineBookingWindow && <input type="hidden" name="book_end" value={String(inlineBookingWindow.end)} />}
              {inlineBookingColumn && <input type="hidden" name="book_column" value={inlineBookingColumn.id} />}
              {visibleColumns.map((column) => <input key={`booking-${column}`} type="hidden" name="column" value={column} />)}
              <label className="min-w-0">
                <span className="mb-1.5 block text-xs font-bold text-slate-600">تاريخ الموعد</span>
                <Input name="booking_date" type="date" defaultValue={bookingDateForForm} required />
              </label>
              <label className="min-w-0">
                <span className="mb-1.5 block text-xs font-bold text-slate-600">رقم هاتف العميل</span>
                <Input name="manual_phone" defaultValue={manualPhone} required inputMode="numeric" minLength={11} maxLength={11} pattern="01[0125][0-9]{8}" title={"رقم الهاتف لازم يكون 11 رقم ويبدأ بـ 010 أو 011 أو 012 أو 015."} dir="ltr" placeholder="01xxxxxxxxx" />
              </label>
              <Button type="submit" variant="outline" className="sm:self-end"><Search size={16} /> بحث</Button>
            </form>

            {manualPhone && (
              <div className="mt-5 border-t border-slate-100 pt-5">
                {manualPatient && (
                  <div className="mb-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="text-sm font-black text-slate-950">الحجوزات السابقة لـ {manualPatient.first_name} {manualPatient.last_name || ""}</div>
                        <div className="mt-1 text-xs text-[var(--muted)]">آخر {Math.min(manualHistory.length, 20).toLocaleString("ar-EG")} موعد مسجل لهذا الرقم.</div>
                      </div>
                      <Link href={`/patients/${manualPatient.id}`} className="text-xs font-bold text-[var(--accent-strong)] hover:underline">فتح ملف العميل</Link>
                    </div>
                    {manualHistory.length ? (
                      <div className="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                        {manualHistory.slice(0, 6).map((appointment) => (
                          <Link href={`/appointments/${appointment.id}`} key={appointment.id} className="interactive-surface rounded-xl border border-transparent bg-white px-3 py-2 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]">
                            <div className="font-black text-slate-900">{serviceNames.get(appointment.service_id) || "خدمة"}</div>
                            <div className="mt-1 text-[var(--accent-strong)]">{formatDateTime(appointment.start_at)}</div>
                            <div className="mt-1 font-bold text-slate-700">{appointmentLabels[appointment.status] || appointment.status}</div>
                          </Link>
                        ))}
                      </div>
                    ) : <div className="mt-3 text-xs text-[var(--muted)]">لا توجد حجوزات سابقة لهذا العميل.</div>}
                  </div>
                )}

                <ManualAppointmentForm
                  key={`manual-booking-${defaultBranchId || "none"}-${bookingDateForForm}-${manualPhone}-${inlineBookingColumn?.id || "any"}-${inlineBookingWindow?.start ?? "none"}-${inlineBookingWindow?.end ?? "none"}-${inlineBookingStartMinutes ?? "none"}`}
                  mode={manualPatient ? "existing" : "new"}
                  phone={manualPhone}
                  bookingDate={bookingDateForForm}
                  branchId={defaultBranchId || ""}
                  patientId={manualPatient?.id}
                  patientName={manualPatient ? `${manualPatient.first_name} ${manualPatient.last_name || ""}`.trim() : undefined}
                  services={services}
                  doctors={doctors}
                  staff={staff}
                  packages={manualPackages}
                  pulseBalances={manualPulseBalances}
                  devicePrices={devicePrices}
                  timezone={timezone}
                  preferredStartMinutes={inlineBookingStartMinutes}
                  windowStartMinutes={inlineBookingWindow?.start}
                  windowEndMinutes={inlineBookingWindow?.end}
                  fixedLaserDeviceKey={inlineBookingColumn?.deviceKey}
                  allowedOperationalCategory={inlineBookingColumn?.operationalCategory}
                />
              </div>
            )}
          </div>
        </details>
      )}

      <Card className="min-w-0">
        <CardHeader className="gap-3 border-b border-slate-100 p-3 sm:p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-black text-slate-950">{selectedBranch?.name || "العيادة"}</h2>
              <div className="mt-1 text-sm font-semibold text-[var(--muted)]">
                {new Intl.DateTimeFormat("ar-EG", { dateStyle: "full", timeZone: "UTC" }).format(new Date(`${selectedDate}T12:00:00Z`))}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">{selectedBranch && <AvailabilityBlockControls
              branchId={selectedBranch.id}
              date={selectedDate}
              timezone={timezone}
              workingHours={selectedBranch.working_hours}
              targets={scheduleColumns.filter((column) => column.id !== "quick").map((column) => ({ key: column.id, label: column.label }))}
              services={services}
              blocks={availabilityBlocks}
            />}<div className="rounded-full bg-slate-100 px-3 py-1.5 text-xs font-black text-slate-700">{appointments.length.toLocaleString("ar-EG")} موعد</div></div>
          </div>

          <div className="grid min-w-0 gap-2 xl:grid-cols-[minmax(0,1fr)_auto] xl:items-end">
            <form method="get" className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">
              {patientId && <input type="hidden" name="patient_id" value={patientId} />}
              {currentParams.view && <input type="hidden" name="view" value={currentParams.view} />}
              {visibleColumns.map((column) => <input key={column} type="hidden" name="column" value={column} />)}
              <label className="min-w-0 text-xs font-bold text-slate-700">
                اليوم
                <Input name="date" type="date" defaultValue={selectedDate} className="mt-1 w-full min-w-0" />
              </label>
              <label className="min-w-0 text-xs font-bold text-slate-700">
                الفرع
                <select name="branch_id" defaultValue={selectedBranch?.id || ""} className="form-control mt-1 h-11 w-full min-w-0">
                  {activeBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
                </select>
              </label>
              <Button type="submit" className="col-span-2 min-h-11 sm:col-span-1 sm:self-end">عرض اليوم</Button>
            </form>
            {selectedBranch && (
              <div className="flex flex-wrap items-center gap-2">
                <Link href={scheduleHref(currentParams, addDays(selectedDate, -1), selectedBranch.id)} className="inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-xl border border-slate-200 px-3 text-xs font-black text-slate-700 transition-[background-color,border-color,transform] duration-150 hover:border-slate-300 hover:bg-slate-50 active:translate-y-px motion-reduce:transform-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]">
                  <ChevronRight size={15} /> السابق
                </Link>
                <Link href={scheduleHref(currentParams, today, selectedBranch.id)} className="inline-flex min-h-11 cursor-pointer items-center rounded-xl border border-slate-200 px-3 text-xs font-black text-[var(--accent-strong)] transition-[background-color,border-color,transform] duration-150 hover:border-[var(--accent-border)] hover:bg-[var(--accent-soft)] active:translate-y-px motion-reduce:transform-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]">
                  اليوم
                </Link>
                <Link href={scheduleHref(currentParams, addDays(selectedDate, 1), selectedBranch.id)} className="inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-xl border border-slate-200 px-3 text-xs font-black text-slate-700 transition-[background-color,border-color,transform] duration-150 hover:border-slate-300 hover:bg-slate-50 active:translate-y-px motion-reduce:transform-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]">
                  التالي <ChevronLeft size={15} />
                </Link>
              </div>
            )}

          </div>
          {selectedBranch && (
            <div className="grid min-w-0 gap-2 border-t border-slate-100 pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-bold text-slate-700">التخصص / الجهاز</span>
                <ScheduleViewToggle currentParams={currentParams} date={selectedDate} branchId={selectedBranch.id} />
              </div>
              <div className="flex flex-wrap gap-2" aria-label="اختيارات الموارد السريعة">
                <Link href={resourceFilterHref(currentParams, selectedDate, selectedBranch.id)} aria-current={visibleColumns.length === scheduleColumns.length ? "true" : undefined} className={"inline-flex min-h-11 items-center rounded-xl border px-3 text-xs font-bold focus-visible:outline-2 focus-visible:outline-[var(--accent)] " + (visibleColumns.length === scheduleColumns.length ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent-strong)]" : "border-slate-200 text-slate-700")}>الكل</Link>
                {scheduleColumns.slice(0, 4).map((column) => {
                  const active = visibleColumns.length === 1 && visibleColumns[0] === column.id;
                  return <Link key={column.id} href={resourceFilterHref(currentParams, selectedDate, selectedBranch.id, column.id)} aria-current={active ? "true" : undefined} className={"inline-flex min-h-11 items-center rounded-xl border px-3 text-xs font-bold focus-visible:outline-2 focus-visible:outline-[var(--accent)] " + (active ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent-strong)]" : "border-slate-200 text-slate-700")}>{column.label}</Link>;
                })}
              </div>
              <ResourceFilter key={selectedDate + selectedBranch.id + visibleColumns.join(",")} resources={scheduleColumns.map(({ id, label }) => ({ id, label }))} selected={visibleColumns} date={selectedDate} branchId={selectedBranch.id} patientId={patientId} view={currentParams.view} />
            </div>
          )}
        </CardHeader>

        <CardContent className="min-w-0 p-3 sm:p-4">
          <div className="mb-3 flex flex-wrap gap-x-4 gap-y-2 text-xs font-semibold text-slate-700" aria-label="دليل حالات الجدول">
            <span className="text-[var(--accent-strong)]">● موعد مسجل</span><span className="text-emerald-700">● فترة متاحة</span><span className="text-rose-700">● فترة مقفولة</span><span className="text-slate-600">● التوافر غير مؤكد</span><span className="text-amber-800">● حجز استثنائي</span>
          </div>
          {availabilityBlockState.failed && (
            <div role="alert" className="mb-4 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm font-bold text-amber-950">
              تعذر تحميل الفترات غير المتاحة. حدّث الصفحة قبل إنشاء حجز جديد.
            </div>
          )}
          {selectedBranch ? (
            <DailySchedule
              appointments={appointments}
              blocks={availabilityBlocks}
              hours={workingHours}
              timezone={timezone}
              patientDetails={patientDetails}
              serviceById={serviceById}
              scheduleColumns={scheduleColumns}
              visibleColumns={visibleColumns}
              selectedDate={selectedDate}
              branchId={selectedBranch.id}
              currentParams={currentParams}
              allowQuickBooking={!patientId}
              availabilityTruthAvailable={availabilityTruthAvailable}
              minimumInlineStartMinutes={selectedDate === today ? currentMinute : undefined}
            />
          ) : (
            <div className="py-12 text-center text-sm font-semibold text-[var(--muted)]">لا يوجد فرع نشط لعرض جدول المواعيد.</div>
          )}
        </CardContent>
      </Card>

      {quickWindow && selectedBranch && !patientId && availabilityTruthAvailable && (
        <QuickAppointmentDialog
          branchId={selectedBranch.id}
          bookingDate={selectedDate}
          column={quickWindow.column}
          windowStartMinutes={quickWindow.start}
          windowEndMinutes={quickWindow.end}
          phone={quickPhone}
          patient={quickPatient}
          history={quickHistory}
          packages={quickPackages}
          pulseBalances={quickPulseBalances}
          devicePrices={devicePrices}
          fixedLaserDeviceKey={scheduleColumns.find((item) => item.id === quickWindow.column)?.deviceKey}
          allowedOperationalCategory={scheduleColumns.find((item) => item.id === quickWindow.column)?.operationalCategory}
          services={services}
          doctors={doctors}
          staff={staff}
          visibleColumns={visibleColumns}
          view={currentParams.view}
          closeHref={scheduleHref(currentParams, selectedDate, selectedBranch.id)}
          timezone={timezone}
        />
      )}
    </>
  );
}
