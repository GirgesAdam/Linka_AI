# Linka Agent V3 — build work packages

**Status (15 Dec 2026):** WP-SCOPE complete (PR #390). WP-13 runtime in Draft PR #391; WP-13 acceptance tests and the BL-A13/BL-A14 owner decisions in Draft PR #392 stacked on it. Sequence: WP-13 → WP-RECEPTION-PACKAGE → WP-MULTI-SERVICE → WP-AGENT-PERMISSIONS → WP-VOICE → WP-ACCEPTANCE → WP-PILOT. No provider dispatch, spend, deployment or clinic activation is authorized.  
**Controlling scope:** OWNER_SCOPE_AMENDMENT_2026-12-14.md and BL_AMENDMENTS.md.  
**Rule:** one Agent V3 reasoning loop, Muse Ember 1.1 only; Voice Transcribe is a separate transcription step.

## WP-SCOPE — documentation and target contracts

**Status:** Complete. The owner-approved scope/plan reset was merged through PR #390 into `fix/v3-pilot-package-approval-evidence` at `bc3c3dcc40e09568541ed352475d6e8561d67007`.

**Purpose:** make every active plan and evaluation artifact agree with the owner-approved scope before changing runtime behavior.

Deliverables:
- Canonical architecture, delivery, build, acceptance, status and handoff documents aligned.
- Target 13-tool inventory in V3_TOOL_SURFACE_TARGET_13.json.
- Target contract requirements in V3_TOOL_CONTRACTS.md.
- Scope-aware 318-row crosswalk plus new acceptance cases in traceability_scope_reset.csv. Preserve the original traceability.csv as the historical 318-row baseline until the scorer is migrated.
- Revised 24-case pilot matrix and preparation-only manifest. Preserve the current 8-tool W2 fixture as historical offline evidence; do not dispatch it.
- Explicit supersession notes in older contract reviews and architecture-quality notes.

**Exit:** no active plan tells an engineer to expose 18 tools, auto-reserve package usage, create consecutive multi-doctor Agent appointments, let the Agent reschedule/cancel/change services, schedule proactive AI follow-ups, or run the old audio bakeoff.

## WP-13 — 13-tool contract and runtime realignment

**Dependency:** WP-SCOPE merged.  
**Status:** Runtime in #391; acceptance tests in the stacked PR (see STATUS.md). Owner review pending.  
**Current code reality:** the active JSON contract, exact-name schema loader, MuseGateway and registry have been updated to the 13-tool surface. All 13 names have registry handlers, including the five previously missing customer/package/support/consent/attendance handlers. The former W2 integrated runner remains historical and fail-closed.

### Tool inventory

Read: get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, get_package_status, get_request_status.

Plan: plan_booking only.

Proposal-gated booking write: execute_proposal only.

Independently authorized: confirm_attendance, create_support_request, record_contact_preference, handoff_to_reception.

Remove from the model-facing contract: plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase, schedule_follow_up. Do not delete staff/admin services merely because the Agent no longer has a tool for them.

### Required contract/runtime changes

1. **Implemented in the WP-13 candidate:** active JSON contract is exactly 13 tools; schema loader enforces the exact allow-list; MuseGateway exposes 13 tools and remains blocked by pending owner authorization; registry contains all 13 handlers and risk tiers. Contract/runtime tests have been added; fresh CI is pending.
2. Remove coverage_choice and package_ref from plan_booking inputs. The model cannot choose cash, an existing package or Pulse.
3. quote_services must return backend-verified per-service package coverage and the correct customer-display price. A covered item has no standalone amount due in the booking proposal. An uncovered item shows the verified service price. Unknown eligibility never becomes a coverage claim. Package offer prices are shown only after the customer asks.
4. Keep get_package_status read-only. It may answer explicit questions about owned packages, remaining sessions, expiry/status, service/device applicability, package offers, Pulse balances/packs and read-only refund/settlement estimates when asked.
5. **Implemented:** execute_proposal creates the appointment/service record only. It does not pass a package ID, reserve/consume a package session, consume Pulse, buy a package, write payment/refund/settlement rows or choose billing. The canonical appointment service retains its existing standard default context; reception applies the actual package/billing treatment at the visit.
6. Keep the exact display → explicit same-conversation approval → write-time revalidation sequence. Price, coverage, doctor, device, branch, time, service list, ownership or availability changes invalidate the old approval.
7. Appointment lookup exposes only Agent-allowed actions. Remove reschedule/cancel/service-change actions from model-facing output; those requests route to reception.
8. Implement confirm_attendance with the existing owner and time-window checks. Implement bounded non-medical create_support_request and scoped get_request_status. record_contact_preference changes marketing_consent only, never WhatsApp channel opt-in.
9. Keep handoff_to_reception idempotent and preserve staff ownership. Unsupported or uncertain operations fail closed.
10. Enforce one active execution task per conversation; side questions and corrections preserve the current task, while separate execution goals are sequential.
11. Keep the 24-hour configurable proposal TTL and the approved time/availability v0.3 behavior, including last-allowed-start closing semantics.

12. **BL-A13 / BL-A14 (15 Dec):** prefer the single package device when the customer names none; booking task TTL 48 hours.

**Exit (evidence in the acceptance PR; owner review pending):** exact 13 names and handlers are implemented in the candidate; fresh CI and focused tests must pass; verify tenant/patient ownership, approval, idempotency and races; confirm no forbidden package/Pulse/payment/lifecycle/follow-up write is reachable. WP-ACCEPTANCE still must migrate the scorer and integrated runner.

## WP-RECEPTION-PACKAGE — existing package assignment by reception

**Dependency:** separate staff-only implementation; never expose as an Agent tool.

Add two staff operations:
1. Assign an already-owned package to the primary service of an existing appointment.
2. Convert an already-created standard additional-service line to an already-owned package.

Backend:
- Lock appointment/service line and package within one transaction.
- Verify workspace and patient ownership, exact service/device/date, package active status, purchase time and remaining sessions.
- Reuse existing eligibility/reservation primitives; do not duplicate package rules.
- Prevent concurrent last-session allocation and support idempotent retry.
- If money is already applied to the service, require explicit staff refund/reconciliation first. Never rewrite or discard payment history.
- Upcoming appointment: reserve one session. Completed visit: consume exactly one session only when retrospective application is valid. Do both atomically with the assignment.
- Record staff actor and audit event; refresh financial snapshots.
- No new package purchase, payment collection, Pulse choice or unrelated service-line mutation.

UI:
- Show only packages owned by the same patient and compatible with that service/device/date.
- Keep existing-package assignment distinct from purchasing a new offer.
- Show validation failures and payment/reconciliation blockers clearly.

Tests:
valid primary/additional assignment; wrong patient/workspace; wrong service/device; expired/inactive package; package purchased after appointment; insufficient sessions; already-linked package; released/consumed usage; completed visit; existing payment/allocation; idempotent retry; concurrent last-session attempts; audit actor; UI selection and failure states.

## WP-MULTI-SERVICE — one Appointment, one common doctor

**Status (15 Dec 2026):** implemented in a Draft PR on branch `claude/project-thread-ikoz2q`, stacked on the V3 stack. 21 PostgreSQL behavior tests cover every exit test below. Owner review pending.

**Implementation constraints to review (not new owner decisions):**
- Same-category laser services share one device. The canonical additional-service write (`add_additional_service`) inherits the Appointment device and refuses another one; MS-14/MS-15 describe independent per-service devices, which depends on the unmerged #349. When no single device serves every laser service the Agent hands off the complete request.
- Services from different operational categories hand off in full. MS-06/MS-13 used visit groups for that case, which BL-A12 forbids for the Agent.
- The exact availability check runs on the longest service with the common doctor; additional lines do not extend the reserved time (MS-10/MS-12).

Extend the W2 single-service vertical slice. Preserve up to five service items unless separately changed by the owner.

- Quote and validate each service independently.
- Resolve devices independently where applicable.
- Resolve one common doctor who can perform every requested service.
- Respect a customer-named doctor if eligible and available for all services. Never silently substitute.
- With no named doctor, select the first common eligible/available doctor in stable backend order. Do not use customer history or daily workload ranking.
- Check all requested services and required resources against the same branch/date/start and the common doctor.
- Persist all approved service items on one Appointment record. Do not create visit groups or consecutive Agent appointments.
- If there is no common doctor, hand off the entire request before any appointment write.
- Execute atomically: a failure in any service leaves no partial Appointment or service item.
- Approval binds the exact full service list, common doctor, devices, branch, date/time and per-service price/coverage facts.

**Exit tests:** common-doctor success; no-common-doctor handoff; named-doctor success/failure; stable deterministic selection; device conflict; service conflict; price/coverage drift; slot loss; partial-write rollback; duplicate webhook; repeated execute; staff takeover; one appointment with all service items.

## WP-AGENT-PERMISSIONS — staff-owned lifecycle and follow-up

- Agent may list appointments and confirm attendance only.
- Reschedule, cancellation, existing-appointment service changes, doctor/device changes and package assignment are reception/staff operations.
- Agent may create non-medical support requests, read request status, record marketing consent/withdrawal and hand off.
- Medical concerns route to reception.
- Agent does not schedule proactive follow-ups. Staff tasks and approved template reminders/confirmations remain in their existing systems.
- Marketing consent and WhatsApp channel opt-in remain separate.
- Verify staff ownership wins every race; no delayed AI reply or write after takeover.

## WP-VOICE — selected Path B

- Retrieve and transcribe incoming voice notes with Muse Voice Transcribe.
- Pass the transcript to the same Muse Ember 1.1 Agent/tool loop.
- Attach transcript/metadata to the original inbound message; do not create a second customer message or bypass idempotency/order.
- Treat transcript as untrusted text. Critical ambiguity in service, device, date, time or approval means clarification/handoff, never a write.
- Apply the same tenant, identity, task, grounding, approval and ownership checks as typed messages.
- Images, video, documents and stickers go to reception without Agent analysis.
- Remove the native-Ember-audio vs transcription bakeoff from the plan; Path B is the owner-selected path. Test Path B accuracy and critical booking entities directly.

## WP-ACCEPTANCE — traceability and pilot reset

- Reclassify all 318 source acceptance rows in traceability_scope_reset.csv as Agent runtime, Agent rewrite, Agent handoff-only, staff workflow, template automation or unsupported resource-source cases.
- Keep original source IDs and historical evidence; do not inherit a pass where the expected behavior changed.
- Add the new BL-A02–BL-A12 cases, especially price/coverage disclosure, no entitlement writes, one common doctor, no split booking, reception package assignment, lifecycle handoff, Path B and one active task.
- Replace the old 24-case pilot assumptions with the 13-tool 24-case target in PHASE3_PILOT_MATRIX.md and wp4_scope_reset_pilot_24.json.
- Keep the current wp4_integrated_pilot_24.json and 8-tool runner as historical W2 offline evidence. It is not a valid dispatch manifest for the amended scope.
- Run FakeModel/PostgreSQL tests first. Paid Muse/Voice Transcribe calls require separate owner authorization, environment protection, reviewer, spend ceiling and synthetic-only checks.

## Release gates

1. WP-SCOPE reviewed and complete.
2. WP-13, WP-RECEPTION-PACKAGE, WP-MULTI-SERVICE, WP-AGENT-PERMISSIONS and WP-VOICE implemented in separate reviewable PRs with tests.
3. Acceptance and pilot artifacts match the implemented 13-tool revision.
4. Offline PostgreSQL and FakeModel tests pass on one exact candidate SHA.
5. Owner separately authorizes any integrated Muse/Voice Transcribe dispatch and spend.
6. Owner reviews report and transcripts, then separately decides Go/No-Go for W3.
7. No production merge, deployment, clinic allow-list or V2 removal without separate authorization.
