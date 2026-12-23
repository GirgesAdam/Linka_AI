# Business Logic v1.7 — explicit owner amendments

This file records explicit owner amendments to the Business Logic v1.7 handover. It does not edit, replace or silently reinterpret the source file under source/.

## BL-A01 — Last allowed appointment start may equal closing time

- **Date:** 14 December 2026
- **Authority:** Explicit owner decision recorded for Linka Agent V3.
- **Supersedes for V3:** The start-time boundary in Business Logic v1.7, I15.2(هـ) and I15-T16, only to the extent that those clauses require an appointment to finish within branch/doctor working hours.
- **Decision:** Branch and doctor end times are the **last allowed appointment start**, matching the legacy booking engine semantics. A clinic may accept a booking whose start time is exactly the branch/doctor closing time.
- **Session end:** The booked session may finish after the branch or doctor's closing time. Working-hours end is not a required session-finish boundary.
- **Unchanged protections:** The amendment does not permit overlap with existing appointments, devices, availability blocks, buffers or other occupied resources. All eligibility, duration, tenant-scope and authorization checks remain in force.
- **Implementation evidence:** W1/W2 parity test on the isolated PostgreSQL database: `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics`, comparing V3 availability/exact-slot starts with legacy `calculate_availability`, including a start exactly at closing.
- **Source handling:** Do not edit Business Logic v1.7 source. This explicit amendment is linked from STATUS.md and DELIVERY_PLAN.md.

Any broader change to working-hours semantics requires a separate explicit owner decision.


## BL-A02–BL-A11 — Owner-approved V3 scope reset | 14 December 2026

The owner approved a simplified Agent scope and reception-owned billing model on 14 December 2026. The full, controlling amendment and implementation plan are recorded in [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md).

In summary: the Agent may report verified per-service package coverage and answer read-only package/Pulse questions, but it cannot select or apply billing, reserve/consume entitlements, buy packages, collect payments or refund. Reception owns those operations. Multi-service booking remains in scope; service prices are hidden for items covered by an eligible customer-owned package, and package offer prices are shown only after the customer asks. The Agent retains a 13-tool surface, deterministic first-eligible doctor selection, read/list and attendance-confirmation scope, staff-owned follow-ups, transcription Path B, one active task, and the existing verified resource sources.

The same amendment records the confirmed reception UI/API gap for assigning an already-owned package to an existing primary appointment or an already-created additional-service line. These are required staff-only implementation items.

This amendment does not edit the Business Logic v1.7 source. Where its scope decisions conflict with older OD wording or the earlier 18-tool contract, this dated owner amendment governs V3. The consolidated architecture, delivery/build/acceptance plans, 13-tool target inventory, scope-aware traceability crosswalk and revised 24-case pilot target are tracked in draft PR #390. Active runtime contract, schema loader, gateway, registry, scorer, runner and application implementation remain separate follow-on work.


## BL-A12 — Multi-service booking requires one common doctor | 14 December 2026

- **Authority:** Explicit owner selection of option A on 14 December 2026.
- **Decision:** All services requested for one visit must be represented by one Appointment record and assigned to one doctor who is eligible and available for every requested service.
- **No common doctor:** If no single doctor can perform all requested services, the Agent must hand off the complete request to reception. It must not split the request into consecutive appointments, create a visit group, or silently substitute a doctor.
- **Service validation:** Validate and quote each requested service independently before presenting the complete proposal. Execute all approved service items as one atomic appointment operation.
- **Supersedes for Agent V3:** The multi-doctor consecutive-appointment behavior in OD-14 and OD-22. Reception may coordinate a different arrangement manually outside the Agent flow.
- **Unchanged:** Multi-service booking remains in scope. A single appointment is not permission to bypass service, doctor, device, branch, time, availability, approval, tenant or idempotency checks.
- **Source handling:** Business Logic v1.7 remains unchanged; this dated owner amendment controls the V3 Agent behavior.


## BL-A13 — Offer the package device first | 15 December 2026

- **Authority:** Explicit owner decision recorded on 15 December 2026.
- **Decision:** When the customer asks for a service and owns an eligible package for that service that is tied to one specific device, the Agent asks only whether the customer wants to book the session on that device from their package. It does not list the other compatible devices and their prices in that case.
- **Decline or other device (owner follow-up, 15 December 2026):** If the customer declines the package device, the Agent lists the **other** compatible devices with their verified prices (OD-08a) and binds the customer's choice. If only one other device exists, it is offered directly. If the customer names another device, that device is used. The decline is remembered on the booking task, so the Agent does not offer the package device again for that request.
- **Meaning of approval:** Approving the displayed proposal means the customer wants the booking on that device. The actual package deduction stays with reception (BL-A02). The Agent never reserves or consumes the package session.
- **Implementation:** `Gate._preferred_package_device` in `backend/app/agent_v3/tools/registry.py`. `quote_services` and `find_availability` prefer the package device when no device is named; `plan_booking` uses it when the task has no device and the displayed proposal names it. The optional `package_device_declined` input on both read tools excludes that device after a decline. Packages that cover any device, or several different devices, do not steer the choice.
- **Evidence:** `test_package_device_is_offered_first_and_booked_without_using_the_package`, `test_customer_can_decline_package_device_and_choose_another`, `test_decline_lists_the_other_devices_with_prices`, `test_decline_with_one_other_device_books_that_device` and `test_inactive_package_does_not_steer_device` in `tools/agent_v3_eval/integrated/test_wp13_behavior.py`.

## BL-A14 — Booking task lives 48 hours, proposal lives 24 hours | 15 December 2026

- **Authority:** Explicit owner decision recorded on 15 December 2026.
- **Supersedes for V3:** The 168-hour booking-flow lifetime in ST-05, only for the V3 booking task.
- **Decision:** The booking task (service, device, date, time and other details the customer gave) expires 48 hours after its last activity. After that the customer starts the booking again. The booking proposal (the final summary awaiting approval) still expires 24 hours after creation.
- **On return within the window:** availability and price are verified again at planning and at execution, as before.
- **Implementation:** `agent_v3_task_ttl_hours` (default 48, configurable 1–168) in `backend/app/core/config.py`, used by `load_tasks`; `agent_v3_proposal_ttl_hours` stays 24.
- **Evidence:** `test_task_ttl_is_48_hours`, `test_proposal_ttl_is_24_hours` and `test_B12_expired_proposal_is_replaced_and_redisplayed`.

## BL-A15 — Independent devices and primary-only scheduling | 22 December 2026

Owner clarification for OD-08, OD-08a, MS-03, MS-10, T33 and MD-T02. This supersedes shared-device requirements and any inference that every device must have a free slot.

- Resolve device assignments independently. Respect an explicit compatible choice for its service only. Apply BL-A13 per service. Otherwise inherit the reference device when compatible, select a sole compatible alternative or present priced choices. Never silently replace an explicit incompatible choice. Device-free services have no device.
- On creation, the longest effective duration (including the chosen device variant) determines the primary service. Customer order breaks ties. Only that service determines duration, buffers and scheduling occupancy. Only its device reserves capacity. Additional devices can be busy elsewhere and create no reservation. No extra time or slot is added. Later additional-service edits preserve original timing.
- Keep one appointment, one common eligible doctor, category rules, primary resource checks and atomic execution. MD-T06 concerns primary resource conflicts and doctor eligibility. Secondary-device occupancy alone is never a conflict. Preserve independent compatibility, per-line pricing, package and Pulse validation, staff-only financial writes, immutable display and trusted confirmation.

## BL-A16 — The package check is mentioned only to its owner or on request | 23 December 2026

- **Authority:** Explicit owner decision recorded on 23 December 2026, after reading the 22-conversation pilot run 51364255185 (P01 and P03).
- **Supersedes for V3:** The last part of BL-A03 rule 5, "state that reception must verify any package question", when nobody raised a package question.
- **Decision:** When package coverage is unknown, usually because the price has no date yet, the reply says that reception must verify the package only in two cases: the customer owns a package for that service, or the customer asked about a package. For everyone else the reply gives the price and does not mention package coverage.
- **Owns a package:** an active package for the same service, not expired or cancelled, with a remaining session, on any device.
- **Unchanged:** A price without a date never confirms and never denies coverage. A covered session still shows no price (rule 1). The question about package-offer prices when an active offer exists stays for a customer with no eligible package (rule 4). The rule applies to each service separately.
- **Implementation:** `quote_services` returns `customer_has_package` for each service. The price list uses it, and the instructions tell the model when to mention the check. Whether the customer asked is for the model to understand (CORE-02).
- **Evidence:** `test_a_price_without_a_date_says_if_the_customer_has_a_package`, `test_a_price_list_mentions_the_package_check_only_to_its_owner`, `test_a_customer_who_asks_about_a_package_gets_no_guess` and `test_the_package_answer_can_stand_beside_a_price_list` in `tools/agent_v3_eval/integrated/test_full_pilot_findings.py`.
