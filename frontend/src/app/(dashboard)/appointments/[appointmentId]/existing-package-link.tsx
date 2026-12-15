import { Link2 } from "lucide-react";

import { IdempotentMutationForm, PendingSubmitButton } from "@/components/idempotent-mutation-form";
import type { LinkablePackageTarget } from "@/lib/types";
import {
  linkExistingPackageToAdditionalService,
  linkExistingPackageToAppointment,
} from "./actions";

/**
 * Reception: cover an item already on the visit with a package the patient owns.
 * The server decides eligibility (same patient, service, device, active on the
 * visit date, bought before it, sessions left); this only renders its answer.
 * Kept visibly separate from "buy a new package".
 */
export function ExistingPackageLink({
  appointmentId,
  patientId,
  target,
  serviceName,
}: {
  appointmentId: string;
  patientId: string;
  target: LinkablePackageTarget;
  serviceName: string;
}) {
  const isPrimary = target.target === "primary";
  const scope = isPrimary ? "primary" : `line:${target.line_id}`;
  const blocked = Boolean(target.payment_block);
  return (
    <details className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50/50 p-3" data-existing-package-link={scope}>
      <summary className="flex cursor-pointer items-center gap-2 text-xs font-black text-emerald-800">
        <Link2 size={14} /> ربط باكيدج موجودة عند المريض
      </summary>
      {blocked ? (
        <div role="alert" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
          تم تحصيل مبلغ على {serviceName}. استرد المبلغ أو سوّيه من قسم المدفوعات أولًا، وبعدها تقدر تربطها بباكيدج موجودة. سجل المدفوعات مش هيتعدل.
        </div>
      ) : (
        <IdempotentMutationForm
          action={isPrimary ? linkExistingPackageToAppointment : linkExistingPackageToAdditionalService}
          storageKey={`linka:operation:existing-package-link:${appointmentId}:${scope}`}
          successHref={`/appointments/${appointmentId}?visit_saved=existing_package_link`}
          successMessage={`تم ربط ${serviceName} بباكيدج موجودة وخصم جلسة واحدة من رصيدها.`}
        >
          <input type="hidden" name="appointment_id" value={appointmentId} />
          <input type="hidden" name="patient_id" value={patientId} />
          {!isPrimary && <input type="hidden" name="line_id" value={target.line_id ?? ""} />}
          <label className="text-xs font-bold">
            باكيدجات المريض المتوافقة
            <select name="patient_package_id" required defaultValue="" className="form-control mt-1.5 h-10 min-h-10">
              <option value="" disabled>اختار الباكيدج</option>
              {target.packages.map((pkg) => (
                <option key={pkg.id} value={pkg.id}>
                  {pkg.name}{pkg.laser_device_name ? ` · ${pkg.laser_device_name}` : ""} · {pkg.sessions_remaining.toLocaleString("ar-EG")} جلسة متبقية
                </option>
              ))}
            </select>
          </label>
          <div className="rounded-lg border border-emerald-200 bg-white p-3 text-xs leading-5 text-slate-900">
            هيتخصم جلسة واحدة من الباكيدج المختارة، وسعر {serviceName} هيتشال من حساب الزيارة. مفيش شراء ولا تحصيل في الخطوة دي.
          </div>
          <div>
            <PendingSubmitButton pendingLabel="جاري الربط..." size="sm">
              <Link2 size={14} /> ربط الباكيدج
            </PendingSubmitButton>
          </div>
        </IdempotentMutationForm>
      )}
    </details>
  );
}
