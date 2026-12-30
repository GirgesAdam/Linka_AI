# Linka Agent V3 — architecture specification and owner-approved scope

**Revision:** 14 December 2026  
**Status:** The single-agent architecture remains approved. Product scope is controlled by the owner amendments dated 14 December 2026. Runtime/contract implementation and integrated acceptance remain incomplete.

## 1. Architecture summary

Linka Agent V3 is one reasoning agent using DeepSeek V4.1 Flash through OpenRouter (BL-A35, which replaced Muse Ember 1.1). The model interprets customer language and selects among a small, typed tool surface. Deterministic backend services own identity, tenant scope, branch/service/device/doctor eligibility, price, availability, package coverage facts, authorization, transactions and audit.

Do not add sub-agents, another reasoning model or a GPT fallback. OpenRouter may send a request to another provider of this same model, and never to another model. A transcriber is used only for voice notes, and its transcript is passed to the same reasoning loop. Which transcriber is open again since BL-A35.

V2 remains frozen. V3 imports no V2 runtime or agent helpers. Runtime remains disabled by default and clinic allow-list remains empty unless separately authorized.

## 2. Authority and source handling

1. Business Logic v1.7 remains the immutable product source under source/.
2. Explicit owner decisions BL-A01–BL-A12 in BL_AMENDMENTS.md and OWNER_SCOPE_AMENDMENT_2026-12-14.md control V3 wherever they amend or supersede earlier wording.
3. This specification and the delivery/acceptance documents define the current V3 target.
4. Older architecture exports, the original Engineering Plan v1.0, 18-tool schemas and previous pilot artifacts are preserved as historical source/evidence, not implementation authority where they conflict with the 14 December scope.
5. Do not edit the original Business Logic v1.7 or Engineering Plan v1.0 files.

## 3. Approved product rules

### 3.1 Billing, packages and price disclosure

Reception owns all billing and entitlement writes. The Agent may read and explain verified customer-scoped package/Pulse facts and package offers, but cannot choose a billing method, select a package, select Pulse, reserve or consume sessions, purchase packages, collect payment, refund, settle or reconcile.

For each service:
- Verified eligible owned package with sufficient remaining session: suppress the standalone session price; say the service is covered and reception will apply the package.
- No eligible owned package: show the verified service price. If an active package offer exists, ask whether the customer wants its price; reveal offer details only after the customer asks.
- Unknown eligibility: never claim or deny coverage; use a verified standalone price if available. Say that reception must verify package status only to a customer who has a package for that service or who asked (BL-A16).
- Mixed visit: show coverage for covered services and the price for uncovered services separately.

Package coverage is a factual backend result, not a package selection or entitlement reservation. Approval is for the appointment and its displayed service/price/coverage terms, not a billing-method choice.

### 3.2 Multi-service booking — owner option A

All services requested for one visit are stored in one Appointment record. One doctor must be eligible and available for every requested service.

- Independently validate/quote every service and its device/resource requirements.
- Respect a named doctor only if that doctor can perform every requested service and is available for the requested slot.
- If a named doctor cannot perform all services, do not silently substitute.
- If no doctor is named, backend selects the first common eligible/available doctor in stable deterministic order.
- Do not rank by historical visits, historical execution counts, daily workload or utilization.
- If no common doctor exists, hand off the complete request to reception. Create no partial appointment, consecutive appointment, visit group or automatic split.
- Commit the complete approved service list atomically. Any failure leaves no partial Appointment or service item.

This supersedes consecutive multi-doctor Agent behavior under OD-14/OD-22 and historical/workload doctor ranking under OD-09/OD-12/OD-15 for V3. Reception may coordinate an alternate arrangement manually outside the Agent.

### 3.3 Appointment lifecycle and staff ownership

Agent permissions:
- Read/list the verified customer's appointments.
- Confirm attendance on explicit customer request within the approved window.
- Create a new appointment using proposal → display → explicit approval → execute.

Reception/staff permissions:
- Reschedule, cancel, add/remove services on an existing appointment, change doctor/device, assign an existing package, buy a package, apply billing, take payment, refund and reconcile.
- Proactive follow-up tasks and manual follow-up.
- Package conversion for an existing primary service or existing additional-service line.

The Agent hands lifecycle/financial requests to reception and cannot invoke plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase or schedule_follow_up. Removing a tool does not remove staff/admin business services.

### 3.4 Support, contact preference and templates

The Agent may create a deduplicated support request for non-medical complaints/unresolved customer issues, read request status, record explicit marketing consent/withdrawal only, and hand off to reception. Medical concerns hand off. Marketing consent is separate from WhatsApp channel opt-in.

Approved appointment confirmations and reminders remain in the existing template/automation path. They are not Agent-authored proactive follow-ups.

### 3.5 Voice, task and resources

- Voice path B is selected: a transcription, then the same reasoning model. The transcriber is open again since BL-A35.
- Attach transcript and processing metadata to the original inbound message. Do not create a second message or bypass ordering/idempotency.
- Transcript is untrusted customer content. Apply the same identity, grounding, ambiguity, approval and ownership controls as typed text.
- Critical transcription ambiguity means clarification or handoff, never execution.
- Images, video, documents and stickers go to reception; no Agent analysis.
- Maintain one active execution task per conversation. Side questions/corrections preserve valid facts; separate execution goals are sequential.
- Do not add room occupancy or dated/ad-hoc doctor leave. Use only verified weekly hours, doctor/service eligibility, existing appointments, device/resource conflicts and availability blocks. If required facts cannot be verified, hand off.
- Branch and doctor end times are the last allowed appointment start. A session may finish after closing. Preserve explicit AM/PM; an unqualified 8 o'clock resolves to 20:00 when only evening is valid and requires clarification when both periods are valid.
- Proposal TTL is configurable, default 24 hours. Changed price/coverage/doctor/device/slot or expired proposal requires fresh display and approval.

## 4. Target tool surface — exactly 13

The target inventory is V3_TOOL_SURFACE_TARGET_13.json. Its planning-only status is intentional; active runtime schemas are not changed by this documentation PR.

| Category | Tools |
|---|---|
| Read (7) | get_customer_context; search_clinic_knowledge; quote_services; find_availability; list_appointments; get_package_status; get_request_status |
| Plan (1) | plan_booking |
| Proposal-gated booking write (1) | execute_proposal |
| Independent/safety operations (4) | confirm_attendance; create_support_request; record_contact_preference; handoff_to_reception |

Remove from the Agent-facing contract: plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase, schedule_follow_up.

### Contract invariants

- Runtime injects workspace, patient, conversation, ownership epoch, current message and trusted clock. The model cannot supply raw database IDs or identity.
- References are opaque, current-turn and tenant/patient scoped.
- quote_services returns per-service verified coverage and customer-display price facts. A covered item does not expose a standalone amount due.
- plan_booking accepts service items but no coverage_choice or package_ref. The backend resolves facts and one common doctor.
- find_availability must validate the complete service list against the same common doctor and resources.
- execute_proposal writes the Appointment and requested service items only. No PackageUsage, PulseUsage, package purchase, payment, refund, settlement or billing-context write.
- All writes are idempotent, tenant/patient scoped, approval-bound where applicable and recheck staff ownership immediately before mutation.
- Unknown/removed tools fail closed and route to reception where appropriate.

**Runtime compatibility note:** V3_TOOL_CONTRACTS.json currently remains the old 18-tool runtime-loaded draft because schema_validation.load_contracts and the model gateway still expect it. Do not reduce that file alone. WP-13 must update the active JSON, loader, gateway, registry, tests and runner in one implementation PR. V3_TOOL_SURFACE_TARGET_13.json is not imported by runtime.

## 5. Runtime data flow

1. Inbound text or voice note is stored under the original message identity and deduplicated.
2. For voice, the channel adapter transcribes the voice note and attaches the transcript to the same message.
3. Context builder loads verified patient, recent messages, one active task, current catalog references and relevant outbound-template context.
4. The model interprets the request and may call only the approved 13 tools.
5. Tool gate validates schema, risk tier, current refs, workspace/patient identity and conversation ownership.
6. Deterministic services resolve service/device/doctor/branch, per-service quotes/coverage and complete multi-service availability.
7. plan_booking persists proposal/display lifecycle only; it does not reserve a slot or entitlement.
8. The renderer displays the exact appointment, service list, doctor, branch, date/time and correct per-service price/coverage.
9. execute_proposal requires explicit current same-conversation approval and revalidates all mutable facts under transaction/lock.
10. Appointment and service items are committed atomically. Reception later applies package/billing treatment.
11. Reply sender rechecks ownership and channel policy. Run records retain redacted evidence; no raw secrets or unnecessary audio/transcript content is logged.

Any timeout, invalid tool call, unsupported operation, grounding failure, stale term or staff takeover fails closed. No hidden model fallback and no claimed success without a verified result.

## 6. Reception package conversion — required staff capability

Current repository inspection found that reception can assign an existing package during new appointment creation and when creating a new additional-service line, and can purchase a new offer for existing lines. It cannot assign an already-owned package to an existing primary appointment or convert an already-created standard additional-service line to an already-owned package.

Implement both staff-only paths. Validate workspace/patient, exact service/device/date, package status, purchase time and remaining sessions. Lock the appointment/line and package; prevent concurrent last-session allocation; preserve payment/reconciliation safety; support idempotency; audit the staff actor; refresh financial snapshots. Upcoming appointment reserves one session; a completed visit consumes exactly one only when valid. No Agent tool is added.

## 7. Evaluation and acceptance

- Keep domain/PostgreSQL tests, FakeModel runtime tests, integrated tests with the real model and human transcript review separate.
- Use traceability_scope_reset.csv for the new scope classification of the 318 source cases plus BL-A02–BL-A12 acceptance additions.
- The revised integrated target is the 24-case synthetic pilot in PHASE3_PILOT_MATRIX.md and wp4_scope_reset_pilot_24.json.
- The old 90-case plan, old 8-tool 24-case fixture and 600-case benchmark are not current dispatch targets. The 600 benchmark remains No-Go unless separately reopened.
- No provider dispatch or spend until active 13-tool contracts/runtime are implemented, offline tests pass on one exact SHA, environment, owner-only dispatch and spend protections are verified and the owner separately authorizes the exact run.

Critical failures include unauthorized/partial booking, no-common-doctor split, wrong doctor, false coverage/price, any entitlement/financial write by Agent, unsupported success claim, privacy breach, unsafe transcription action or AI action after staff takeover.

## 8. Architecture decisions

- One Agent and one reasoning model: DeepSeek V4.1 Flash (BL-A35). No sub-agents and no fallback.
- Deterministic services own business decisions; model language understanding never overrides backend rules.
- Proposal-gated booking only; appointment execution is atomic and idempotent.
- One active task per conversation; no long-term model memory.
- Human ownership always wins. Runtime disabled by default; empty clinic allow-list until separate activation approval.
- V2 stays frozen and unchanged.

ADR-001 and ADR-002 remain conditional on integrated evidence under the amended 13-tool scope. The earlier 18-tool evaluation cannot close them. ADR-003–ADR-012 remain accepted only to the extent they do not conflict with the dated owner amendments.

## 9. Delivery order

1. WP-SCOPE documentation/target alignment (PR #390, complete).
2. WP-13 active 13-tool contract/runtime (#391) and its PostgreSQL acceptance tests.
3. WP-RECEPTION-PACKAGE staff-only package conversion.
4. WP-MULTI-SERVICE single-Appointment/common-doctor booking.
5. WP-AGENT-PERMISSIONS.
6. WP-VOICE.
7. WP-ACCEPTANCE and revised 24-case pilot preparation.
8. Separately authorized integrated pilot; owner Go/No-Go.
9. W3, production readiness, deployment and clinic activation only after separate approval.

See DELIVERY_PLAN.md, BUILD_WORK_PACKAGES.md, ACCEPTANCE_PLAN.md, STATUS.md and SESSION_HANDOFF.md for sequencing and actual evidence.
