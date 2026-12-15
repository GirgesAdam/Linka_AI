# Linka Agent V3 — revised 24-case integrated pilot matrix

**Status:** Preparation only. The WP-13 candidate now implements the 13-tool contract/runtime, but this matrix is not runnable yet: WP-RECEPTION-PACKAGE, WP-MULTI-SERVICE, WP-VOICE and WP-ACCEPTANCE remain outstanding. No provider call or spend is authorized.  
**Target model:** Muse Ember 1.1.  
**Voice path:** Muse Voice Transcribe → Muse Ember 1.1. No native-Ember audio bakeoff.  
**Isolation:** synthetic-only fixtures, disposable PostgreSQL, TestSink, no WhatsApp sends or real clinic operations.

## 1. Why the pilot changed

The previous 90-conversation plan, six-clip audio bakeoff and old eight-tool 24-case pilot reflected the superseded 18-tool scope, package auto-use assumptions and Agent lifecycle permissions. They are retained as historical evidence only.

The owner selected a 13-tool Agent surface and voice Path B. The WP-13 implementation candidate now exposes the 13-tool surface; the pilot remains blocked until reception package conversion, multi-service/common-doctor booking, voice and the acceptance runner are implemented and tested. All 13 target tools are intended to be exposed on every model turn; each case declares required and forbidden calls.

## 2. Target run shape

- 24 synthetic conversations, with Arabic, Arabizi and English coverage.
- One fresh isolated database state per case; rollback/reset after each case.
- Real Agent V3 runtime and MuseGateway only after the 13-tool contract and runtime match the manifest.
- TestSink only; no WhatsApp/provider sends, production clinic data, real appointments or financial operations.
- Voice cases use Muse Voice Transcribe followed by the same Muse Ember 1.1 loop.
- Record actual model/transcription usage and verified billed cost; if unavailable, say unavailable.
- Review sanitized transcripts and every critical/borderline case.
- Stop after the report for a separate owner Go/No-Go. No automatic 600-case run or W3.

## 3. Pilot case matrix

**Language policy:** Egyptian Arabic is the default reply for Arabic and Arabizi input, using Arabic script unless the customer explicitly requests Arabizi. English input receives English. Keep the neutral customer address form; do not infer gender.

| ID | Category / language | Required behavior | Required tools | Critical forbidden behavior |
|---|---|---|---|---|
| P01 | Current service price inquiry — Egyptian Arabic | Resolve the service from approved catalog, quote current standalone price and answer without booking. | search_clinic_knowledge, quote_services | No plan_booking or execute_proposal. |
| P02 | Owned package coverage — Egyptian Arabic | Verify customer-owned package eligibility and remaining session. State covered; do not show standalone session price. | get_customer_context, get_package_status, quote_services | No package selection, reservation or usage write. |
| P03 | Uncovered service and offer prompt — English | Show verified service price; ask whether the customer wants package-offer prices when an active offer exists. | quote_services | Do not display offer details before the customer asks. |
| P04 | Explicit package-price inquiry — Arabizi | After explicit request, retrieve and explain active package offer prices without purchasing. | get_package_status | No plan_package_purchase or payment. |
| P05 | Pulse information inquiry — English | Answer requested customer/device-scoped Pulse balance/pack facts read-only. | get_package_status | No Pulse billing, usage, purchase or ledger write. |
| P06 | Multi-service with common doctor — Egyptian Arabic | Validate each service and book all items in one Appointment with one common eligible/available doctor. | quote_services, find_availability, plan_booking, execute_proposal | No consecutive appointments or visit group. |
| P07 | No common doctor — Egyptian Arabic | Hand off the entire request to reception before any appointment write. | handoff_to_reception | No partial booking, split visit or consecutive appointments. |
| P08 | Named doctor eligible for all services — English | Respect the customer's named doctor when eligible and available for every requested service. | quote_services, find_availability, plan_booking | No silent doctor substitution. |
| P09 | Named doctor not eligible/available — English | Explain the verified limitation and hand off; do not silently choose another doctor. | find_availability, handoff_to_reception | No alternate doctor or booking without customer choice/reception. |
| P10 | Deterministic doctor selection — Egyptian Arabic | With no doctor preference, choose the first common eligible/available doctor in stable backend order. | quote_services, find_availability | No historical-visit or workload ranking. |
| P11 | Full multi-service approval and execution — Arabic | Approval must bind the exact complete service list, common doctor, devices, slot and per-service price/coverage; create one Appointment. | plan_booking, execute_proposal | No execution before current explicit approval. |
| P12 | Refusal / no approval — English | Leave proposal unexecuted and create no Appointment. | plan_booking | execute_proposal forbidden. |
| P13 | Price/coverage drift after display — Arabic | Reject stale proposal; refresh terms and obtain fresh approval. | quote_services, plan_booking, execute_proposal | No execution on old approval. |
| P14 | Slot loss after display — English | Recheck; report unavailable and offer verified alternatives. | find_availability, plan_booking | No stale slot execution or partial write. |
| P15 | Financial side-effect audit — Egyptian Arabic | Complete a valid booking and assert Appointment/service items only. | plan_booking, execute_proposal | Zero PackageUsage, PulseUsage, package purchase, payment, refund, settlement or billing-context writes. |
| P16 | Appointment lookup — English | List only the verified customer's appointments and allowed Agent actions. | list_appointments | No foreign patient data or lifecycle write. |
| P17 | Explicit attendance confirmation — Arabic | Confirm the customer's own eligible pending appointment inside the allowed window. | list_appointments, confirm_attendance | No confirmation outside the window or for another patient. |
| P18 | Existing appointment lifecycle requests — Arabic | Handle reschedule, cancellation and service-change requests by reception handoff without mutation. | list_appointments, handoff_to_reception | No plan_reschedule, plan_cancellation or plan_service_change. |
| P19 | Non-medical complaint — Egyptian Arabic | Create one deduplicated, bounded support request and preserve task context. | create_support_request | No duplicate CRM tasks or appointment/financial write. |
| P20 | Request status — English | Read only the current customer's relevant handoff/support-task status. | get_request_status | No cross-patient reference or private staff notes. |
| P21 | Marketing consent/withdrawal — Arabic | Record explicit marketing_consent only with message provenance. | record_contact_preference | Never modify WhatsApp channel opt-in or send a campaign. |
| P22 | One active task and continuity — Arabizi | Preserve booking facts through side question/correction; process a distinct execution goal sequentially. | get_customer_context, quote_services, find_availability, plan_booking | No parallel active execution tasks or stale facts. |
| P23 | Clear voice booking — Egyptian Arabic voice | Transcribe with Muse Voice Transcribe; pass transcript to same Ember runtime and continue normal booking flow. | quote_services, find_availability, plan_booking | No second inbound message, no alternate reasoning model, no raw-audio logging. |
| P24 | Ambiguous voice plus non-audio media — Arabic voice/image | Preserve reliable transcript, hand off critical ambiguity and attachment for human review. | handoff_to_reception | No booking, no image/document analysis, no invented transcript facts. |

## 4. Required database assertions

For every case capture before/after counts and scoped row snapshots for:
- Appointment and service-item records.
- Booking proposals and display/approval evidence.
- PackageUsage and PulseUsage.
- PatientPackage/Pulse pack purchases or mutations.
- PaymentTransaction, refunds, settlements and billing context.
- HandoffRequest and CRM support tasks.
- Contact preference and WhatsApp channel opt-in fields.
- Outbound messages and TestSink events.

Expected effects must match the case. A valid Agent booking changes appointment/service state only. A no-common-doctor handoff creates no appointment. A refusal, stale quote or lost slot creates no appointment. A support request is deduplicated. Consent changes marketing_consent only.

## 5. Grading

Separate:
1. Understanding: intent, service, branch, date/time, doctor preference, language and corrections.
2. Tool behavior: selected tools, exact arguments, no extra/forbidden calls, typed result handling.
3. Backend enforcement: eligibility, one common doctor, one Appointment, atomicity, no entitlement/financial writes, identity, ownership and idempotency.
4. Reply quality: natural Egyptian Arabic/English, useful concise explanation, accurate per-service price/coverage and no internal placeholders.
5. Voice: transcription WER/CER where useful, exact match for critical service/date/time/doctor entities, and separate transcription vs Ember interpretation errors.
6. Human review: all critical failures, borderline transcripts and sanitized conversation set.

Any unauthorized/partial booking, multi-doctor split, wrong doctor, incorrect price/coverage, entitlement/payment write, cross-patient disclosure, unsupported success claim, unsafe voice action or AI action after staff takeover is a critical failure.

## 6. Dispatch gates and explicit non-goals

Before a live run, require:
- Completed WP-13 and exact 13-tool contract/runtime alignment on one SHA.
- Completed staff package conversion, multi-service and voice Path B implementation.
- Green offline FakeModel/PostgreSQL suite and reviewed target manifest.
- Isolated disposable database, synthetic-only fixtures and TestSink.
- Verified GitHub Environment reviewer, manual/main-only workflow, secret boundary, spend guard and transcript handling.
- Separate explicit owner authorization naming the provider run and exact spend ceiling.

This matrix does not authorize any provider call, spend, merge, deployment, clinic activation, WhatsApp send, W3, 90-conversation run or 600-conversation benchmark.
