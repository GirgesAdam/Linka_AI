# Linka Agent V3 — target 13-tool contract plan

**Status:** Owner-approved target inventory; planning-only. This is not the active runtime JSON contract.  
**Authority:** OWNER_SCOPE_AMENDMENT_2026-12-14.md and BL_AMENDMENTS.md.  
**Target runtime:** one Muse Ember 1.1 reasoning loop; Voice Transcribe is speech-to-text only.

## 1. Target tool inventory

| Group | Tool | Purpose and boundary |
|---|---|---|
| Read | get_customer_context | Verified customer context, active task and relevant outbound-message context. |
| Read | search_clinic_knowledge | Approved active clinic catalog and customer-visible content. |
| Read | quote_services | Current per-service price, verified owned-package coverage and customer-display price facts. |
| Read | find_availability | Exact slot/windows for all requested services using one common eligible/available doctor and verified resources. |
| Read | list_appointments | Only the verified customer's appointments and Agent-allowed actions. |
| Read | get_package_status | Customer-scoped owned packages, remaining sessions, status/expiry, active offers and read-only Pulse/refund estimates when explicitly asked. |
| Read | get_request_status | Current customer's handoff/support-task status. |
| Plan | plan_booking | Build/update a new-booking proposal for one to five services, one Appointment and one common doctor. No billing choice. |
| Proposal-gated write | execute_proposal | Execute the exact displayed and approved new booking atomically. Appointment/service items only. |
| Independent write | confirm_attendance | Confirm the verified customer's own appointment inside the allowed window. |
| Independent write | create_support_request | Create one deduplicated non-medical support task; medical concerns hand off. |
| Independent write | record_contact_preference | Explicit marketing_consent only; never WhatsApp channel opt-in. |
| Safety | handoff_to_reception | Route unsupported, lifecycle, billing, uncertain-resource and no-common-doctor cases to reception. |

Removed from the Agent surface: plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase and schedule_follow_up. Their staff/admin domain operations remain available outside Agent authority.

## 2. Contract changes required before implementation

### quote_services

- Input supports multiple requested service items and a single doctor preference/common-doctor context, not a separate doctor choice per service.
- Return one verified quote per service, including service/device refs, package coverage status, currency, quote timestamp and whether an active package offer exists.
- Return the customer-display amount according to BL-A03:
  - covered: no standalone amount due is exposed for customer display;
  - not covered: verified standalone price is displayed;
  - unknown: never claim covered; price only if independently verified and clearly flagged for reception verification.
- Do not expose package selection as a model decision. Package references may remain internal server evidence, not a model-selected package.
- Offer details are retrieved only after the customer explicitly asks.

### find_availability

- Must validate the complete service list against one branch, date/time, resource set and one common doctor.
- A customer-named doctor must cover every requested service; otherwise no silent substitution.
- With no preference, backend chooses the first common eligible/available doctor in stable deterministic order.
- If no common doctor exists, return a handoff-required result for the complete request. Do not offer consecutive Agent appointments or visit groups.
- Preserve the approved v0.3 time contract, including exact-slot-first behavior, bounded seven-day ranges, three-date pages, and last-allowed-start semantics.

### plan_booking

- Accept one to five service items, branch, requested local date/time, note and a single doctor preference/common doctor context.
- Remove model-supplied coverage_choice and package_ref entirely.
- Do not accept any Pulse, cash/package selection or payment instructions.
- Resolve/verify each service independently, but bind every item to one common doctor and one Appointment.
- Proposal persists proposal/lifecycle evidence only; it does not reserve a slot, reserve/consume a package session, write PackageUsage/PulseUsage or alter billing.

### execute_proposal

- Inputs remain the exact proposal reference and explicit same-conversation approval message reference.
- Revalidate patient/workspace/conversation, proposal display/fingerprint/expiry, exact service list, common doctor, branch, device, time, current price/coverage, resources and staff ownership.
- Create one Appointment record and all approved service items atomically.
- No package reservation/consumption, Pulse usage, package purchase, payment, refund, settlement or billing-context mutation.
- Any item failure rolls back the whole appointment operation. Retries are idempotent.

### Other tools

- list_appointments must not advertise Agent reschedule/cancel/service-change actions.
- get_package_status is read-only. Offers/refund estimates/Pulse detail are retrieved only when the customer asks.
- create_support_request is non-medical and deduplicated.
- record_contact_preference changes marketing_consent only.
- handoff_to_reception preserves staff ownership and handles lifecycle/billing/no-common-doctor/unsupported-resource cases.
- No Agent follow-up scheduling tool.

## 3. Shared schema and authorization invariants

- Runtime injects workspace, patient, conversation, inbound message, ownership epoch and trusted clock.
- No raw database UUID or caller-supplied patient/workspace identity.
- Opaque refs are current-context, tenant- and patient-scoped.
- Strict schemas reject unknown fields and removed tool names.
- Reads have no persisted side effects. Planning persists proposal metadata only.
- Every write is scoped, idempotent and audited; execute_proposal requires exact current approval.
- Staff takeover always wins. No model fallback. Errors fail closed.

## 4. Compatibility and implementation boundary

V3_TOOL_CONTRACTS.json remains the old 18-tool runtime-loaded draft in this documentation PR. The current schema loader enforces exactly 18 tools and MuseGateway expects the eight W2-approved names. Reducing that file alone would break the runtime and tests.

V3_TOOL_SURFACE_TARGET_13.json records the approved target inventory without being imported by runtime. WP-13 must update the active JSON contract, loader, MuseGateway, registry, schemas, tests, offline runner and pilot manifest together. The target is not implementation evidence and cannot be used to dispatch Muse.
