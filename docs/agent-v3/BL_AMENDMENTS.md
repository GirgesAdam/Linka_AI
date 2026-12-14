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
