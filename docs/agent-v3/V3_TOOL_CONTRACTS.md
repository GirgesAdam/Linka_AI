# Linka Agent V3 — 18 Tool Contracts

**Version:** 0.2.0-draft
**Architecture:** Owner-approved 2026-12-13  
**Status:** Draft for domain-adapter and security review  
**Machine-readable schemas:** [V3_TOOL_CONTRACTS.json](V3_TOOL_CONTRACTS.json)

## Purpose and boundary

This file explains the model-facing contracts. The JSON file contains strict input and result schemas for all 18 tools. On a non-success outcome, the result envelope returns data=null and a typed error; successful outcomes return the tool-specific data object. These are proposed adapter contracts, not implemented runtime functions and not permission to execute them. They must be reconciled against exact Pydantic models, service preconditions, transaction boundaries, authorization and tests before the schemas are frozen for the Muse pilot.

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

## Time requests in 0.2.0-draft

The contract keeps 18 tools. For find_availability, plan_booking and plan_reschedule, requested_time accepts an explicit 24-hour string or a typed spoken time. Preserve the customer's actual precision. For “الساعة ٨” send the following value.

```json
{"kind":"exact","hour":8,"minute":0,"period":"unspecified"}
```

Use am or pm only when the customer supplies that period. The synthetic adapter checks one branch and local date. Missing or mismatched evidence returns needs_clarification. When both periods fall in working shifts, clarify_period is mandatory even if only one slot remains. With one possible period the adapter checks that exact start and returns resolved_time independently of exact_slot_available. Neither period open gives not_available. The P12 trace checks the original argument so guessing 20:00 no longer earns credit. No proactive planning before disambiguation.

Only find_availability accepts window queries. Use kind before, after or nearest with a verified 24-hour anchor, range with inclusive start and end on one day, or windows with no time constraint. Each takes cursor, initially null. Before and after exclude the boundary. Results have at most four starts per page with stable ordering, no duplicate starts, and next_cursor null on the last page. Reuse the same query with the returned cursor. Changed query or inventory requires a fresh search. Synthetic cursors are test-only consistency markers, never authorization tokens.

Corrections must invalidate an affected proposal. The fixture exposes correct_proposal_time as an explicit event. A side read preserves the proposal and does not grant consent. Production task interpretation, multi-day lookahead, linked multi-service schedules, real resource windows and provider compatibility remain unverified. The synthetic inventory models one service and 30-minute slots.
