# Owner-approved V3 scope amendment — 14 December 2026

**Status:** Owner decisions recorded. This document remains the controlling product-scope authority; implementation progress is tracked in STATUS.md and the WP-13 branch.

**Authority:** The owner's answers to the D1–D9 scope cards and the explicit package/Pulse billing instruction on 14 December 2026. This amendment takes precedence over conflicting earlier V3 interpretations and over Business Logic v1.7 only for the clauses identified below. The original source handover remains unchanged.

**Delivery constraint:** Keep one independent Agent V3 architecture and Muse Ember 1.1 as its only reasoning model. Do not add sub-agents or a GPT fallback. Voice transcription is a separate speech-to-text step, not a second reasoning model.

## 1. Approved product decisions

### BL-A02 — Reception owns billing and entitlement writes

- The Agent books appointments; it does not decide the final accounting method.
- The Agent must never choose or apply Pulse billing, consume Pulse balance, reserve or consume a package session, buy a package, record a payment, issue a refund, or settle an account.
- Reception selects and applies the actual billing treatment when the customer attends.
- Package and Pulse information is read-only for the Agent. It may answer customer-scoped questions about owned packages, remaining sessions, expiry/status, service/device applicability, available package offers and prices, and Pulse balances/packs when asked.
- Read-only refund/settlement estimates may be explained only when backed by a verified backend result. Any purchase, payment, refund, reconciliation or entitlement change remains a staff operation.
- The booking execution path must not create PackageUsage or PulseUsage records or set a package/Pulse billing context. A successful booking is not evidence of payment or entitlement consumption.

**Important distinction:** The backend may establish a factual package-coverage result for each requested service. Muse may communicate that result but may not select a package or write usage. Reception performs the actual package assignment/deduction.

### BL-A03 — Price and package disclosure

Apply this policy independently to each service in a multi-service request:

1. If the backend confirms that the customer owns an active package that is compatible with the service/device/date and has a sufficient remaining session, do **not** show the standalone session price during booking. Tell the customer that the session is covered and will be deducted from their package when reception processes the visit.
2. This is a verified coverage statement only. Do not reserve a session, select between multiple eligible packages, or consume a session during booking.
3. If no customer-owned package is eligible, show the current verified service price.
4. If an active package offer exists for that service, ask whether the customer wants to know the package prices. Show the offer details only if requested.
5. If package eligibility cannot be verified, never claim the service is covered. Use a verified standalone price where available and state that reception must verify any package question. (Since 23 December 2026, BL-A16: only to a customer who has a package for that service or who asked.)
6. In a mixed multi-service booking, show a coverage statement for covered items and a price for uncovered items. Never present a covered item as an amount due.

The Agent's approval request must display the correct per-service price/coverage facts. Approval is for the appointment terms, not a choice of billing method.

### BL-A04 — Package inquiries remain read-only

Keep customer context and package information capabilities. The Agent may answer package questions, including customer-owned package details and available package offers. It may also report Pulse details when the customer asks. It cannot recommend/select a billing method, purchase an offer, change entitlements, or perform financial actions.

### BL-A05 — Multi-service booking remains in scope

- Do not reduce V3 booking to one service.
- Preserve the current contract's multi-item request shape (up to five service items) until a separate limit is approved.
- Quote and validate each service independently, including its service/device/doctor availability and any factual package coverage.
- Do not allow Muse to choose package/Pulse billing per item.
- Preserve the ability to book multiple services in the same customer visit.

**Owner decision confirmed 14 December 2026 — option A:** A multi-service booking must be represented by **one Appointment record**, with **one doctor who is eligible and available for every requested service**. Validate and quote each service independently, then create the single appointment with all approved service items. If no single doctor can perform all requested services, the Agent must hand off the complete request to reception. It must not create consecutive appointments, create a visit group, split the visit automatically, or silently substitute a doctor. Reception may coordinate the required arrangement manually outside the Agent flow. This decision explicitly supersedes the consecutive multi-doctor behavior in OD-14 and OD-22 for Agent V3.

### BL-A06 — Deterministic doctor selection

- If the customer names a doctor, respect that preference when the doctor is eligible and available. If not, explain and ask/hand off; never silently substitute.
- If no doctor is named, the backend selects the first eligible and available doctor using a stable deterministic ordering.
- Do not rank doctors by the customer's historical visits, historical execution counts, daily workload balancing, or estimated utilization.
- For multi-service booking, the common-doctor rule above must be resolved before applying the deterministic tie-break.

This supersedes the historical-priority and workload-ranking requirements in OD-09, OD-12 and OD-15 for V3.

### BL-A07 — Appointment lifecycle permissions

The Agent may:
- Read/list the customer's appointments.
- Confirm attendance when the customer explicitly confirms it.
- Create a new booking through the approved proposal/approval flow.

The Agent may not:
- Reschedule an existing appointment.
- Cancel an existing appointment.
- Change, add or remove services on an existing appointment.
- Change doctor, device or other existing appointment terms.

Those operations are handed to reception. This supersedes the Agent-facing lifecycle scope for OD-02 and OD-16–OD-22 where it would otherwise expose these operations to the Agent; staff workflows remain available.

### BL-A08 — Follow-ups and outbound communication

- Do not let the Agent create or write proactive follow-ups.
- If a customer needs follow-up, create/route a staff task rather than an AI-written follow-up.
- Keep approved appointment confirmations and reminders using approved templates.
- Keep explicit contact-preference recording and opt-out handling.
- Marketing campaigns and proactive sales follow-ups remain outside the Agent's scope.

Remove schedule_follow_up from the Agent tool surface. Existing staff and template-based automation paths are not disabled by this Agent restriction.

### BL-A09 — Voice and media

- Select Path B: transcribe an incoming voice note with Muse Voice Transcribe, then pass the transcript to the same Muse Ember 1.1 Agent runtime.
- Muse Ember 1.1 remains the only reasoning model. Do not use a different LLM for transcription output interpretation, planning or response generation.
- Treat transcripts as untrusted customer input; apply the same identity, ambiguity, grounding, approval and authorization checks as typed text.
- Images, video, documents and stickers are handed to reception for human review; they are not analyzed by the Agent in this scope.
- The previous native-Ember-audio versus transcription-path bakeoff is no longer required for selecting the path. Test the selected transcription path for transcription accuracy and critical booking entities instead.

This records the owner's selection of Path B under OD-13.

### BL-A10 — One active task at a time

- Maintain at most one active execution task per conversation.
- Preserve valid booking facts when the customer asks a side question, corrects a field, or returns to the booking.
- Process separate execution requests sequentially, not as parallel active tasks.
- Do not remove natural-language flexibility or require customers to provide booking details in a fixed order.

### BL-A11 — Resource scope

- Do not add room occupancy or dated/ad-hoc doctor-leave scheduling to this V3 scope.
- Use the authoritative sources that exist today: weekly schedules, doctor/service eligibility, existing appointments, device/resource conflicts and availability blocks.
- If a booking depends on a resource or leave fact the system cannot verify, stop and hand off to reception. Never infer that a room or doctor is available.

## 2. Agent tool surface after the scope reset

Retain these 13 tools:

1. get_customer_context
2. search_clinic_knowledge
3. quote_services
4. find_availability
5. list_appointments
6. get_package_status
7. get_request_status
8. plan_booking
9. execute_proposal
10. confirm_attendance
11. create_support_request
12. record_contact_preference
13. handoff_to_reception

Remove these five from the Agent's exposed contract:

- plan_reschedule
- plan_service_change
- plan_cancellation
- plan_package_purchase
- schedule_follow_up

Removing an Agent tool does not remove the underlying staff/admin business service.

## 3. Required contract and runtime changes

1. Remove model-supplied coverage_choice and package_ref from plan_booking. The model must not choose cash, an existing package, or Pulse.
2. Make quote_services return backend-verified per-service coverage facts and the customer-display price appropriate to BL-A03. Do not expose a standalone price for a package-covered service in the customer-facing proposal.
3. Keep package/Pulse reads in get_package_status; do not give it write authority.
4. Ensure execute_proposal creates the requested appointment/service visit only. It must not create package usage, Pulse usage, package purchases, payments or refunds.
5. Implement the multi-service visit path without moving billing choices into Muse. The visit-planning and transaction layer must validate every service and commit all booking records atomically.
6. Replace historical/workload doctor ranking with the deterministic policy in BL-A06.
7. Remove Agent lifecycle planning tools and proactive follow-up scheduling; retain the staff operations and approved template reminders.
8. Implement the selected voice transcription path B and keep the same Ember reasoning loop.
9. Enforce one active execution task and preserve side-question/correction continuity.
10. Keep unsupported resource sources out of the runtime; use safe handoff when authoritative data is absent.

## 4. Reception-owned conversion of a booked service to an existing package

### Repository inspection result

Inspected the current fix/v3-pilot-package-approval-evidence branch, including:

- backend/app/api/routes/booking.py
- backend/app/api/routes/appointment_commerce.py
- backend/app/services/appointment_commerce.py
- backend/app/services/patient_packages.py
- frontend/src/app/(dashboard)/appointments/[appointmentId]/page.tsx
- frontend/src/app/(dashboard)/appointments/[appointmentId]/actions.ts
- frontend/src/app/(dashboard)/appointments/[appointmentId]/additional-service-form.tsx

Confirmed current behavior:

| Reception workflow | Current state |
|---|---|
| Assign an existing package while creating a new appointment | Supported |
| Assign an existing package while adding a new additional-service line | Supported |
| Convert the primary service of an existing appointment to a newly purchased package offer | Supported |
| Convert the primary service of an existing appointment to an already-owned package | **Missing** |
| Convert an already-created standard additional-service line to an already-owned package | **Missing** |

The current purchase_package_for_appointment path purchases a new offer and reserves that newly created package. It is not an existing-package assignment path. The appointment detail UI displays package balances but does not offer an existing-package selector for the primary service. The additional-service form can use an existing package when creating a new line, but the existing-line conversion action only purchases a new offer.

### Required implementation

Add staff/reception-only operations for both:

1. Assigning an already-owned package to the primary service of an existing appointment.
2. Assigning an already-owned package to an already-created additional-service line.

The staff UI must expose only packages belonging to the same patient and compatible with that exact service/device/date. Keep the existing new-package purchase flow separate and clearly labeled.

Backend requirements:

- Lock the appointment/service line and package within one transaction.
- Validate workspace and patient ownership, service, device, active status on the appointment date, purchase time, and sufficient remaining sessions.
- Reuse the existing domain eligibility/reservation primitives where appropriate; do not duplicate their business rules.
- Prevent double reservation under concurrent requests and support idempotent retries.
- Preserve the current payment-safety rule: if money has already been applied to the service being converted, require an explicit staff refund/reconciliation first. Never silently rewrite or discard payments.
- Reserve one session for an upcoming appointment. If the appointment is already completed and the usage is legitimately being applied retrospectively, consume exactly one session in the same transaction.
- Record an auditable staff actor and activity event, then refresh appointment financial snapshots.
- Do not purchase a new package, collect payment, select Pulse, or mutate any unrelated service line.

Acceptance tests must cover valid conversion, wrong patient, wrong service/device, expired/inactive package, package purchased after the appointment, insufficient remaining sessions, existing package linkage, released usage, completed-visit consumption, payment/reconciliation guard, idempotent retry, concurrent last-session attempts, and both primary and additional-service lines. Add frontend tests for the reception selectors and failure states.

## 5. Revised delivery sequence

1. **Scope and contract realignment (documentation first):** update the architecture specification, tool contracts, BL crosswalk, acceptance plan, traceability register, pilot manifest and handoff. Explicitly mark the conflicting earlier requirements as superseded by this amendment.
2. **Reception package assignment:** implement the two staff-only existing-package conversion paths and their UI/tests. Keep this separate from Agent permissions.
3. **V3 booking behavior:** implement multi-service planning/atomic execution as one Appointment with one common eligible doctor, per-service quote/coverage display, no model billing choice, and deterministic doctor selection. If no common doctor exists, hand off the whole request to reception; never split it into multiple appointments.
4. **Agent scope reduction:** expose only the 13 tools above; remove lifecycle writes and AI follow-up scheduling from the Agent contract/runtime.
5. **Voice and conversation behavior:** implement Path B (Voice Transcribe → Ember 1.1), one active task, side-question continuity, and safe media handoff.
6. **Acceptance and pilot:** update the 318-case traceability suite and 24-case pilot to the amended scope. Add coverage/no-price, no-package-write, no-Pulse-write, multi-service, reception conversion, staff handoff, voice transcription and single-active-task cases.
7. **Owner gate:** run the isolated FakeModel tests first, then request explicit authorization for any Muse Ember 1.1 provider call/spend. Review actual transcripts and database effects before any later W3/activation decision.

## 6. Explicitly not authorized by this amendment

This amendment does not itself authorize arbitrary PR merges, provider dispatch/spend, deployment, Railway changes, secret changes, clinic activation or W3. PR #390 was merged only after separate explicit owner approval. WP-13 PR #391 remains a draft and must not be merged without a separate owner decision. Provider dispatch/spend and all production operations require their own explicit owner gate.

## Documentation alignment checkpoint | 14 December 2026

The scope/plan reset was merged through PR #390 into fix/v3-pilot-package-approval-evidence. A WP-13 implementation candidate now aligns the active 13-tool contract, schema loader, MuseGateway and registry on feat/v3-wp13-13-tool-runtime-2026-12-14. This amendment remains the product-scope authority; see STATUS.md for CI and implementation state. The historical W2 runner is fail-closed, and no Muse/Voice Transcribe dispatch, spend, deployment, clinic activation or W3 is authorized.

