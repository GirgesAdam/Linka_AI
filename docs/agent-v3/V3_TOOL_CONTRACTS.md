# Linka Agent V3 — 18 Tool Contracts

**Version:** 0.3.0-draft
**Architecture:** Owner-approved 2026-12-13  
**Status:** Draft for domain-adapter and security review  
**Machine-readable schemas:** [V3_TOOL_CONTRACTS.json](V3_TOOL_CONTRACTS.json)

## Purpose and boundary

This file explains the model-facing contracts. The JSON file contains strict input and result schemas for all 18 tools. The result envelope carries a typed outcome and error; find_availability may return its structured resolution and branch-hours evidence with a clarification or outside-hours outcome. These are adapter contracts, not permission to execute a booking or any write path. They must be reconciled against exact Pydantic models, service preconditions, transaction boundaries, authorization and tests before the schemas are frozen for a future pilot.

The 18-tool surface and risk tiers are approved in Architecture Specification. ADR-003..ADR-012 are Accepted; ADR-001 and ADR-002 remain Conditional pending Phase 3 evidence.

## Tool inventory

| Tool | Risk tier | Operation category | Main domain evidence on main | Implementation gap / review point |
|---|---|---|---|---|
| get_customer_context | Read | Read-only | patient_history.build_patient_history_context, patient_timeline.build_patient_profile | New scoped aggregator; return only relevant customer-visible fields, not the full timeline or financial ledger. |
| search_clinic_knowledge | Read | Read-only | clinic_knowledge_base.read_runtime_knowledge_text, agent_knowledge.build_agent_knowledge_snapshot | New catalog-only search adapter. Do not pass the full snapshot: it currently loads patients and appointments as well as catalog entities. |
| quote_services | Read | Read-only | Service/device catalog and package coverage validators | New deterministic quote service. Never call checkout or create a package while quoting. |
| find_availability | Read | Read-only | booking.calculate_availability, booking.find_exact_slot | New adapter and availability_windows; branch timezone, resource buffers and dynamic windows stay backend-owned. |
| list_appointments | Read | Read-only | api/routes/booking.py::list_appointments | Extract a domain read adapter; it must always inject the verified patient ID. Omitting patient scope from the existing route lists workspace appointments. |
| get_package_status | Read | Read-only | patient_packages.list_patient_packages, package_offers.list_package_offers, pulse_billing, package_refund_quotes | Compose read-only service-package balances/offers, patient Pulse packs/balances, active Pulse-pack offers, device overage prices and refund quotes. Pulse data stays patient/device-scoped; never consume balance or expose a financial ledger. |
| get_request_status | Read | Read-only | handoffs.get_active_handoff, CRM task reads | New consolidated patient/conversation-scoped read adapter. |
| plan_booking | Plan | Proposal persistence | booking, appointment_creation, package validators | New proposal store and planner. Resolve package coverage independently per service under OD-04; no Pulse billing/balance choice under PU-04. No reservation, appointment or entitlement write. |
| plan_reschedule | Plan | Proposal persistence | appointment_operations.reschedule_appointment_operation | New proposal planner; financial-integrity guards must route unsafe cases to reception. |
| plan_service_change | Plan | Proposal persistence | appointment_commerce.add_additional_service, remove_additional_service, package validators | New proposal planner. Resolve package coverage per service under OD-04; no Pulse billing/balance choice under PU-04. Additional service device is resolved under OD-08/OD-08a; no model device argument. Different-doctor services follow OD-22. OD-20/OD-21 removal guards require a dedicated safe domain path; the current remove_additional_service blocks both package-backed and Pulse-billed lines. |
| plan_cancellation | Plan | Proposal persistence | appointment_operations.cancel_appointment_operation, cancellation policy | New proposal planner; paid/package/Pulse and restricted cases require the documented handoff path. |
| plan_package_purchase | Plan | Proposal persistence | package_offers, pulse_billing.purchase_pulse_pack_offer | New proposal planner for an explicitly requested service package or Pulse pack. No payment is collected during planning or execution; the pack remains unpaid for reception to collect. A Pulse-pack purchase never applies appointment Pulse billing or consumes balance, and the agent must never claim payment. |
| execute_proposal | Write / High | Proposal-gated transaction | Existing appointment/package/commerce transactional services | New V3 executor; verify exact proposal fingerprint, display event, customer approval message, scope, expiry, current availability/pricing/coverage and human ownership immediately before the domain transaction. Return `payment_status=not_collected`; no payment operation is available to the agent. |
| confirm_attendance | Write / Medium | Independent operational write | appointment_confirmation.can_customer_confirm_appointment, appointment_operations.confirm_appointment_operation | Use enforce_customer_window=True; require the current customer's request and patient scope. |
| create_support_request | Write / Medium | Independent operational write | crm_tasks.create_crm_task | Use a bounded general human task; backend owns priority/assignment; never expose arbitrary assignee or AI execution mode. |
| schedule_follow_up | Write / Medium | Independent operational write | crm_tasks.create_crm_task, follow-up job reconciliation in automations.py | New narrow policy adapter. Enforce explicit request/approved policy, contact consent, channel window, timing, dedupe and ownership; never expose generic job/template dispatch. |
| record_contact_preference | Write / Medium | Independent operational write | Patient.marketing_consent, marketing_consent_at | New audited consent service. Only marketing consent; never update whatsapp_opt_in from this tool. |
| handoff_to_reception | Safety | Bounded handoff | handoffs.get_active_handoff, handoffs.create_handoff | Reuse active handoff, preserve staff ownership, quiesce pending AI work and avoid business/financial writes. |

## Non-negotiable schema rules

1. No model-supplied workspace, patient, user or conversation IDs. The runtime injects verified identity and tenant scope.
2. No raw database UUIDs. The model uses short opaque references exposed in the current verified context; the backend resolves them within the tenant and patient.
3. All times are local branch wall-clock date/time values. The backend resolves the branch timezone and UTC instants.
4. No model-supplied prices, payment methods, financial amounts, arbitrary status transitions, assignees or raw automation/template commands.
5. Read tools are read-only. Planning tools persist proposal records and lifecycle metadata only.
6. execute_proposal is the only proposal-gated tool for core transactional mutations. It requires explicit customer approval of the exact displayed proposal and a write-time recheck.
7. Independent operational writes have their own authorization and idempotency rules; they do not inherit booking-proposal approval.
8. Additional-service device selection is backend-owned under OD-08/OD-08a; plan_service_change deliberately has no device field. A different required doctor follows OD-22.
9. Pulse balances, packs, active offers and overage prices are read-only. Agent booking and service changes must never select Pulse billing or consume Pulse balance (PU-04). An explicitly requested, documented Pulse-pack purchase may be proposal-gated under PU-03; it does not apply appointment usage and is recorded with zero payment for reception collection.
10. record_contact_preference changes marketing consent only. WhatsApp channel opt-in is separate.
11. Medical questions/concerns must use handoff_to_reception, not create_support_request.
12. Handoff is the safety/ownership-transfer path. Existing staff ownership always wins.
13. V3 never collects payment. Every executed proposal returns `payment_status=not_collected`; never claim that a payment was made.

## Voice evaluation interaction

The owner approved a paired synthetic-audio evaluation:
- Path A: native muse-ember-1.1 audio input, requiring auditable transcript text/evidence as well as intent interpretation.
- Path B: muse-voice-transcribe-1.0 transcript followed by the same muse-ember-1.1 conversation/tool loop.

Neither path is selected. The 18 tool schemas are independent of the audio ingress path; both paths must feed the same untrusted customer-message and authorization pipeline.

## Required review before schema freeze

- Inspect exact Pydantic request/response models and service signatures for each adapter.
- Confirm patient/workspace scope and current-conversation ownership for every read and write.
- Confirm all plan_* operations write proposals only, never domain state.
- Confirm execute_proposal fingerprint, expiry, approval-message provenance, idempotency and transaction semantics.
- Verify output fields are sourced from domain results, not model-generated values.
- Add contract tests for every input/result schema, authorization failure, tenant isolation, stale reference, duplicate retry, human takeover and provider failure.
- Only then pin these schemas into the pilot runner and expose all 18 tools to Muse.

**No runtime code, Phase 4 implementation, pilot API call, merge or deployment is authorized by this document.**

## Time and availability requests in 0.3.0-draft

The contract still contains exactly 18 tools. The model extracts the customer's time expression; the backend resolves it against one selected branch and one local date. Availability is checked only after the period is resolved. The resolver does not inspect inventory to choose AM/PM.

For `find_availability`, `plan_booking` and `plan_reschedule`, `requested_time` accepts:
- An `HH:MM` string only for an explicit 24-hour clock or a value already resolved by the backend.
- A typed spoken clock: `{ "kind": "exact", "hour": 8, "minute": 0, "period": "unspecified" }`.
- `null` when the customer has not stated a time.

A before/after query carries the same typed expression as its anchor, for example:

```json
{
  "kind": "after",
  "anchor": { "kind": "exact", "hour": 5, "minute": 0, "period": "unspecified" }
}
```

Do not send a guessed `17:00` for “after 5”. The backend resolves the anchor separately for each requested local date. If the period remains ambiguous on a date, it returns `clarify_period` and both supported clock candidates. A missing date returns `needs_date` while preserving the typed period. A missing branch returns `needs_branch`; hours from separate branches are never combined.

For a relative date, `find_availability.requested_date` carries only `{ "kind": "relative", "offset_days": 1 }`. The backend—not the model—obtains the anchor from trusted task context. During an active reschedule it uses the referenced appointment or selected alternative; if that reference is absent, return `needs_date` and ask for clarification. Do not fall back to today. Outside an active reschedule, a relative date is anchored to the injected local `now`.

The `resolution` result is exactly `{status, candidate_times, resolved_time}`, with status `resolved`, `clarify_period`, `outside_hours`, `needs_date` or `needs_branch`. An `outside_hours` response includes that date's branch hours. Explicit AM/PM is never switched to the opposite period. Bare 12 retains the existing V2 noon convention; explicit 12 AM is midnight and explicit 12 PM is noon.

### Exact-slot-first policy

1. Resolve the requested time against the selected branch's working hours for the requested local date.
2. Check the exact requested slot first using the existing read-only booking availability engine.
3. If available, return only that exact start, including its doctor, branch, device when relevant, duration and price. Do not return generic windows.
4. If the exact slot is busy, return verified dynamic windows for the requested date or supplied bounded date range. Never switch to the other AM/PM candidate.
5. If no availability exists, return an explicit empty result and ask the customer to widen the search. Never invent a slot.

With no time stated, return dynamic windows grouped by local date. Windows are merged contiguous intervals, not a list of individual slot starts. The `available_slot_count` counts distinct available starts in that interval.

### Date ranges and pagination

For nearest availability send `date_range = {"kind":"from_today","days":7}` with 1–7 days. The backend derives the inclusive range from the selected branch timezone and injected clock. Absolute ranges use `{start_date, end_date, max_days, cursor}`. Each page covers at most three dates. No individual starts are ranked.

For multiple compatible devices, `needs_choice` carries `device_options` with device refs, prices, currencies and branch availability. A sole compatible device is selected automatically. The reference device for additional services is a verified backend argument only. W1 supports reads and bounded handoff. The remaining tools return `not_supported`.

### Approval and correction

An available time or selected option is not approval. The availability adapter is read-only and cannot create a proposal, reserve a slot, or write appointment, package, ledger, CRM, handoff or outbound records. The plan_* output schemas no longer include `customer_visible_summary`; the future backend renderer must derive customer-visible proposal text from typed fields. That renderer is out of scope here.

A changed customer time invalidates conflicting derived options and proposals; repeating the same time does not. An unavailable correction never falls back to the old time. A relative date during an active reschedule is anchored to the referenced appointment or alternative, not today. The Arabizi default remains natural Egyptian Arabic in Arabic script; English input receives English, unless the customer explicitly asks for Arabizi.

### Current engine limits (not assumed as passed)

The adapter passes an injected aware `now` to `booking.calculate_availability` and supplies service buffers. It reuses the current engine's branch hours, doctor weekly hours and eligibility, existing appointment conflicts, device conflicts and branch/service/resource blocks. It deliberately does not alter V2 or the shared booking engine. The current engine has no identified first-class source for ad hoc doctor leave or room/shared-resource occupancy; those acceptance points remain unverified and must not be represented as supported. The existing `find_exact_slot` helper does not accept an injected `now`, so the adapter uses `calculate_availability` for exact and window reads to keep the request deterministic.

The Arabizi/English examples and language choice describe the typed model input expected by the backend. This offline task does not run Muse or prove model extraction quality. No provider workflow, paid call, proposal write, live transaction, merge or deployment is authorized by these contracts.
