import type { AppointmentPatientLookup } from "@/lib/types";

export type PhoneLookupState = "idle" | "matched" | "new" | "ambiguous" | "unavailable" | "invalid";
export type PhoneLookupResult = { state: PhoneLookupState; patient: AppointmentPatientLookup | null };

export function normalizePhoneIdentity(value: string | null | undefined) {
  if (!value) return "";
  let normalized = value.trim().replace(/[\s().-]/g, "");
  if (normalized.startsWith("0020") && normalized.length === 14) normalized = "+" + normalized.slice(2);
  else if (normalized.startsWith("01") && normalized.length === 11) normalized = "+20" + normalized.slice(1);
  else if (normalized.startsWith("20") && normalized.length === 12) normalized = "+" + normalized;
  return normalized;
}
export function phoneSearchVariants(value: string) {
  const identity = normalizePhoneIdentity(value);
  const variants = new Set([value.trim(), identity]);
  if (identity.startsWith("+20") && identity.length === 13) {
    variants.add("0" + identity.slice(3));
    variants.add(identity.slice(1));
    variants.add("00" + identity.slice(1));
  }
  return [...variants].filter(Boolean);
}
export function classifyPhoneLookup(value: string, resultSets: AppointmentPatientLookup[][] | null): PhoneLookupResult {
  if (!value.trim()) return { state: "idle", patient: null };
  if (!/^01[0125][0-9]{8}$/.test(value.trim())) return { state: "invalid", patient: null };
  if (!resultSets || resultSets.some((set) => set.length >= 100)) return { state: "unavailable", patient: null };
  const candidates = [...new Map(resultSets.flat().map((patient) => [patient.id, patient])).values()];
  const identity = normalizePhoneIdentity(value);
  const exact = candidates.filter((patient) => normalizePhoneIdentity(patient.phone) === identity);
  if (exact.length > 1) return { state: "ambiguous", patient: null };
  if (exact.length === 1) return { state: "matched", patient: exact[0] };
  return { state: "new", patient: null };
}
