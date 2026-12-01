import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "../src/app/(dashboard)");
const patientsPage = readFileSync(join(root, "patients/page.tsx"), "utf8");
const patientProfile = readFileSync(join(root, "patients/[patientId]/page.tsx"), "utf8");
const crmRoute = readFileSync(join(root, "../../../../backend/app/api/routes/crm.py"), "utf8");
const crmSchema = readFileSync(join(root, "../../../../backend/app/schemas/crm.py"), "utf8");
const servicesPage = readFileSync(join(root, "services/page.tsx"), "utf8");
const serviceFilters = readFileSync(join(root, "services/service-catalog-filters.tsx"), "utf8");
const doctorManagement = readFileSync(join(root, "doctors/doctor-management.tsx"), "utf8");
const doctorsPage = readFileSync(join(root, "doctors/page.tsx"), "utf8");

test("patients list uses server-side search, status/source filters and bounded pagination", () => {
  assert.match(patientsPage, /const PAGE_SIZE = 25/);
  assert.match(patientsPage, /limit: String\(PAGE_SIZE \+ 1\)/);
  assert.match(patientsPage, /offset: String\(\(page - 1\) \* PAGE_SIZE\)/);
  assert.match(patientsPage, /query\.set\("status", status\)/);
  assert.match(patientsPage, /query\.set\("source", source\)/);
  assert.match(patientsPage, /const hasNextPage = patientRows\.length > PAGE_SIZE/);
  assert.match(patientsPage, /lg:hidden/);
  assert.match(patientsPage, /حجز موعد/);
  assert.match(patientsPage, /aria-label="التنقل بين صفحات العملاء"/);
});

test("patient quick actions are available in the list and patient profile without changing profile history", () => {
  assert.match(patientsPage, /PhoneAction/);
  assert.match(patientsPage, /\/appointments\?patient_id=/);
  assert.match(patientProfile, /tel:/);
  assert.match(patientProfile, /PatientPackagePanel/);
  assert.match(patientProfile, /PatientPulsePanel/);
  assert.match(patientProfile, /profile\.timeline\.map/);
});

test("phone search canonicalizes Egyptian representations for lookup only", () => {
  assert.match(crmSchema, /def patient_phone_search_variants/);
  assert.match(crmRoute, /Patient\.phone_normalized\.ilike\(phone_pattern\)/);
  assert.match(crmRoute, /patient_phone_search_variants\(q\)/);
  assert.match(crmSchema, /def normalize_phone/);
  assert.match(crmSchema, /def normalize_patient_identity_phone/);
  assert.match(crmSchema, /def patient_phone_search_variants/);
});

test("service catalog groups categories, collapses long configuration forms and distinguishes booking readiness", () => {
  assert.match(servicesPage, /خدمات الليزر/);
  assert.match(servicesPage, /خدمات الجلدية/);
  assert.match(servicesPage, /خدمات التخسيس/);
  assert.match(servicesPage, /جاهزة للحجز/);
  assert.match(servicesPage, /إعداد ناقص/);
  assert.match(servicesPage, /<ServiceCatalogFilters>/);
  assert.match(servicesPage, /<ServiceCreateForm devices=\{devices\} \/>/);
  assert.match(servicesPage, /<PulsePricingPanel settings=\{pulseSettings\}/);
  assert.match(servicesPage, /<ServicePricingForm service=\{service\}/);
});

test("service filters are interactive and use catalog metadata without a new backend contract", () => {
  assert.match(serviceFilters, /data-service-card/);
  assert.match(serviceFilters, /data-service-group/);
  assert.match(serviceFilters, /setQuery/);
  assert.match(serviceFilters, /setCategory/);
  assert.match(serviceFilters, /setReadiness/);
  assert.match(serviceFilters, /card\.style\.display/);
});

test("doctor weekly hours are responsive and active laser devices default to selected at weekday level", () => {
  assert.doesNotMatch(doctorManagement, /min-w-\[820px\]/);
  assert.match(doctorManagement, /lg:grid-cols-\[76px_minmax\(0,1fr\)_minmax\(210px,\.9fr\)\]/);
  assert.match(doctorManagement, /checked=\{!\(excluded\[day\.weekday\] \|\| \[\]\)\.includes\(device\.device_key\)\}/);
  assert.match(doctorManagement, /أجهزة الليزر لهذا اليوم/);
  assert.match(doctorManagement, /الأجهزة النشطة محددة افتراضياً/);
  assert.match(doctorsPage, /lg:hidden/);
  assert.match(doctorsPage, /hidden lg:block/);
});
