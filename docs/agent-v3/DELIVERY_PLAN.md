# Linka Agent V3 — authoritative delivery plan

**Revision:** 15 December 2026, owner decisions BL-A13/BL-A14 recorded; WP-AGENT-PERMISSIONS added to the sequence  
**Status:** WP-SCOPE is complete (PR #390, merged into the stacked base, not `main`). WP-13 runtime is in Draft PR #391 (CI 49442647305 and Vault 49442647303 passed on `692479e9`). WP-13 acceptance (restored PostgreSQL booking-journey tests and new handler tests) is in Draft PR #392, stacked on #391. This plan does not authorize provider dispatch, spend, deployment, clinic activation or W3.  
**Current base:** `fix/v3-pilot-package-approval-evidence` at `bc3c3dcc40e09568541ed352475d6e8561d67007`.

Read this plan together with [the controlling owner amendment](OWNER_SCOPE_AMENDMENT_2026-12-14.md), [the owner decision log](DECISION_LOG.md), [build work packages](BUILD_WORK_PACKAGES.md), [acceptance plan](ACCEPTANCE_PLAN.md), [the target 13-tool surface](V3_TOOL_SURFACE_TARGET_13.json), [scope-reset traceability](traceability_scope_reset.csv), [the revised 24-case pilot matrix](PHASE3_PILOT_MATRIX.md) and [current status](STATUS.md).

## 1. Authority and scope

The Business Logic v1.7 source under source/ remains unchanged. BL-A01 through BL-A14 in BL_AMENDMENTS.md and OWNER_SCOPE_AMENDMENT_2026-12-14.md are the controlling owner amendments for V3. Where earlier architecture exports, OD wording, Engineering Plan v1.0 or the previous 18-tool draft conflict with those amendments, the dated owner decisions control V3.

The product remains one independent Agent V3 reasoning loop using Muse Ember 1.1 only. Do not add sub-agents, a GPT fallback or a second reasoning model. Incoming voice notes use Muse Voice Transcribe for speech-to-text, then the same Muse Ember 1.1 runtime. Unsupported non-audio media goes to reception.

V2 remains frozen. The existing W1/W2 code is a disabled-by-default vertical slice, not production authorization and not proof that the amended scope is implemented.

## 2. Approved Agent behavior

### Booking and service pricing

- Multi-service booking remains in scope, with up to five service items unless a later owner decision changes the limit.
- Quote and validate every requested service independently: current catalog price, device compatibility, eligibility, duration, resource availability and factual package coverage.
- If a backend-verified active customer-owned package is compatible with the exact service/device/date and has a sufficient remaining session, do not display the standalone session price. Explain that the service is covered and reception will apply the package when processing the visit.
- **BL-A13:** if the eligible owned package is tied to one specific device, ask only whether the customer wants the session on that device from the package. On a decline, list the other compatible devices with their verified prices (OD-08a); if the customer names another device, use it. A package that is not fully paid still covers (OD-17).
- If no owned package is eligible, show the verified standalone service price. If an active package offer exists, ask whether the customer wants to know its prices; show those offer details only after the customer asks.
- If package eligibility is unknown, do not claim coverage. Use a verified standalone price when available and state that reception must verify the package question.
- In mixed bookings, disclose coverage for covered items and the price for uncovered items. Never show a covered item as an amount due.
- The Agent does not choose a billing method or package. It does not reserve/consume package sessions, consume Pulse, purchase packages, record payments, issue refunds or settle accounts. Reception owns all such writes.

### One appointment and one common doctor

The owner selected option A. All services in one customer visit must be stored in one Appointment record and assigned to one doctor who is eligible and available for every requested service.

- If the customer names a doctor, respect that preference when eligible and available for all requested services.
- If the named doctor cannot perform all services, do not silently substitute another doctor.
- If no doctor is named, the backend selects the first common eligible and available doctor in stable deterministic order. Do not rank by customer history, execution counts, daily workload or estimated utilization.
- If no common doctor exists, hand off the complete request to reception. Do not create a partial booking, consecutive appointments, a visit group or an automatic split.
- Validate all services and resources before presenting the proposal. Execute the complete approved booking atomically. Any service failure leaves no partial appointment.

This supersedes the consecutive multi-doctor Agent behavior described by OD-14/OD-22 and the historical/workload ranking described by OD-09/OD-12/OD-15. Reception may coordinate another arrangement manually outside the Agent flow.

### Appointment permissions and customer operations

The Agent may read/list the customer's appointments and confirm attendance when the customer explicitly asks. It may create a new booking through the exact proposal-display-approval-execute flow.

Rescheduling, cancellation, adding/removing services on an existing appointment, changing doctor/device, package assignment, payment, refund and reconciliation are reception/staff operations. The Agent must hand these requests to reception and must not expose plan_reschedule, plan_service_change or plan_cancellation.

The Agent may create a bounded support request for a non-medical complaint or unresolved customer issue, read request status, record explicit marketing consent/withdrawal only, and hand off to reception. Medical questions/concerns use reception handoff. Marketing consent is not WhatsApp channel opt-in.

Proactive follow-up creation is staff-owned. Remove schedule_follow_up from the Agent. Approved appointment confirmations and reminders using approved templates continue through the existing template/automation path; they are not Agent-authored follow-ups.

### Conversation, voice and resources

- Maintain at most one active execution task per conversation. Preserve valid booking facts across a side question or correction; process a separate execution request sequentially.
- Keep natural-language information collection flexible; do not force a fixed question order.
- Voice path is Muse Voice Transcribe → Muse Ember 1.1. The transcript is untrusted customer input and reuses the original inbound message identity, ordering, authorization and approval checks.
- Images, video, documents and stickers are handed to reception; the Agent does not analyze them.
- Do not add room occupancy or dated/ad-hoc doctor-leave sources to this scope. Use weekly schedules, doctor/service eligibility, existing appointments, device/resource conflicts and availability blocks that the system can verify. If a required fact is unavailable, hand off; never infer availability.
- Preserve the existing time decisions: branch/doctor closing time is the last allowed appointment start; an appointment may finish after closing. Resolve an unqualified 8 o'clock against verified branch hours; choose 20:00 when only the evening interpretation is valid, and clarify when both periods remain valid. Preserve an explicit AM/PM period.
- Booking proposals expire after the configured TTL (default 24 hours). The booking task expires 48 hours after its last activity (BL-A14, configurable). A stale proposal, price or slot requires fresh verification and approval.

## 3. Target Agent tool surface — 13 tools

The target surface is defined in V3_TOOL_SURFACE_TARGET_13.json:

**Read (7):** get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, get_package_status, get_request_status.

**Plan (1):** plan_booking.

**Proposal-gated booking write (1):** execute_proposal.

**Independently authorized operations (4):** confirm_attendance, create_support_request, record_contact_preference, handoff_to_reception.

Remove these five from the model-facing Agent contract: plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase and schedule_follow_up. Their underlying staff/admin business services are not deleted.

Implementation checkpoint: the WP-13 candidate has now updated the active V3_TOOL_CONTRACTS.json to exactly 13 tools, the exact-name schema loader, MuseGateway and the registry together. The target inventory JSON remains a reference document and is not imported by runtime. MuseGateway authorization is still pending and blocks all provider calls. The historical W2 integrated runner is explicitly fail-closed against this new contract.

## 4. Reception-owned package assignment gap

Repository inspection found no receptionist path to assign an already-owned package to (a) the primary service of an existing appointment or (b) an already-created standard additional-service line. The current new-package purchase flow is not a substitute.

Add staff-only UI/API paths for both conversions. Validate workspace/patient ownership, exact service/device/date, active status, purchase time and sufficient remaining sessions. Lock appointment/line and package in one transaction; prevent concurrent last-session allocation; support idempotent retries; preserve payment/reconciliation safety; audit the real staff actor; refresh financial snapshots. Reserve one session for an upcoming appointment, or consume exactly one session for a legitimately completed visit, in the same transaction. Never select Pulse, collect payment or alter unrelated service lines.

## 5. Delivery sequence

1. **WP-SCOPE — documentation and target alignment. Complete** (PR #390, merged into `fix/v3-pilot-package-approval-evidence`).
2. **WP-13 — 13-tool contract and runtime.** Runtime in Draft PR #391; acceptance in Draft PR #392 stacked on it. The 17 previously skipped PostgreSQL booking-journey tests run again on the new contract, the five new handlers have database tests, and every booking test audits that no package, Pulse, payment, vault or settlement row changes. Exit: CI and Vault green on one SHA and no booking-journey test skipped without a written replacement.
3. **WP-RECEPTION-PACKAGE — staff-only package conversion.** Implement the two existing-package assignment paths and the UI, audit, payment, concurrency and idempotency tests. May be built from `main` in parallel if the owner chooses.
4. **WP-MULTI-SERVICE — full booking path.** Multi-service single-Appointment planning, common-doctor availability, per-service quote/coverage and atomic execution. No common doctor means full reception handoff.
5. **WP-AGENT-PERMISSIONS — staff-owned lifecycle.** Prove that reschedule, cancel and service/doctor/device change requests are handed off with no database write; no AI follow-ups; medical complaint means handoff; staff wins every race with no late reply or write (B15 plus more cases, HF-11 and HF-14).
6. **WP-VOICE — selected audio path.** Voice Transcribe → Ember 1.1, preserve the original inbound message and apply normal text safety/authorization. Unsupported non-audio media remains human-reviewed.
7. **WP-ACCEPTANCE — evidence realignment.** Implement the scope-reset acceptance cases, reconcile all 338 rows in traceability_scope_reset.csv, replace the stale 24-case fixture/runner assumptions and the remaining offline skips, and run offline FakeModel/PostgreSQL checks.
8. **WP-PILOT — corrective integrated evidence.** Revised 24-case synthetic pilot on the 13-tool runtime. Spend default $1.00, hard cap $4.50. No dispatch until contracts, tests, environment protection, human review and a separate owner dispatch/spend approval are confirmed.
9. **W3 and later slices.** No W3 start until the owner reviews the integrated report and explicitly gives Go. The 600-conversation benchmark and transactional S2 remain No-Go unless the owner separately reopens them.

## 6. Current evidence and gates

- WP-13 acceptance evidence is listed in STATUS.md (47/47 W1 PostgreSQL tests, 18 new behavior tests, financial row audit).
- WP-13 candidate runtime now contains all 13 approved tool handlers. The old integrated W2 runner/fixture remain 8-tool historical artifacts and are blocked from dispatch. Multi-service common-doctor booking, reception package conversion, Voice Path B and the scope-aware integrated runner remain separate work packages.
- W2 is a single-service/single-appointment vertical slice; it does not prove the final multi-service or reception-owned package workflow.
- The current #388/#389 and wp4_integrated_pilot_24.json artifacts reflect the old package auto-use/coverage assumptions and old 8-tool runtime. Do not dispatch them.
- Historical ten-conversation Muse smoke and four-request compatibility results remain historical evidence only. They do not establish acceptance of the amended tool surface.
- Keep the current runtime disabled and the clinic allow-list empty unless separately authorized and verified.
- Every implementation PR must report exact base/head SHAs, tests, CI run IDs, database effects, failure cases and remaining gaps. No combining evidence from different revisions into one pass claim.

## 7. Explicit non-authorizations

This plan and PR #390 authorize documentation/plan updates only. They do not authorize merging any PR, changing Railway/Vercel settings, dispatching Muse or Voice Transcribe, spending API budget, changing secrets, enabling a clinic, deploying, sending WhatsApp messages, creating real appointments or financial transactions, starting W3, or running the 600-case benchmark. Each requires separate explicit owner authorization.
