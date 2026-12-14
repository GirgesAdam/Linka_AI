# Linka Agent V3 delivery plan review

Draft for owner review · Decisions recorded 13 December 2026 · English edition 14 December 2026 · [Reviewed main revision 37e1a11](https://github.com/GirgesAdam/Linka_AI/tree/37e1a1105d1e629188ca058da38344035d1e2419)

**Revision of 14 December 2026 following independent review and live W1/W2 implementation.** Keep one agent and five slices. The integrated Muse pilot required before Phase 4 has not run; W1 and W2 were nevertheless implemented with FakeModel only. Record this as a gate deviation, not a pass. The corrective integrated Muse pilot on the W2 runtime is the next model-evidence gate. No separate 160-trial simulator experiment will run. No new spending, provider dispatch, merge or deployment permission follows.

- [Build work packages, dependencies and exit tests](BUILD_WORK_PACKAGES.md)
- [Acceptance plan and expected outcomes](ACCEPTANCE_PLAN.md)
- [Current status and pull requests](STATUS.md) and [acceptance register](traceability.csv)

## Actual state, 14 December 2026

**Gate deviation — not a pass:** the approved architecture placed Muse evaluation before Phase 4. The integrated Muse pilot has not run. W1 and W2 were built and tested first with FakeModel only. Their passing PostgreSQL tests establish deterministic backend/runtime behavior under FakeModel; they do not establish that Muse can select tools, supply correct arguments or produce acceptable customer replies.

- **W1 / PR #381:** combined the initial S0 runtime foundation and S1 read/planning subset. It is an open Draft stacked on #380. Its integrated acceptance coverage is FakeModel-only.
- **W2 / PR #382:** delivered part of S2: single-service single-appointment plan_booking, immutable proposal/display evidence, approval-bound execute_proposal, atomic appointment creation, idempotency and campaign attribution. Acceptance A1–A12 and B1–B17 pass on isolated PostgreSQL with FakeModel and TestSink only. PR #382 is an open Draft stacked on #381.
- **S0 evidence.** #383 covers dispatch protection and #384 covers the fake audio seam.
- **S1/S2 still open:** get_package_status, get_request_status, booking notifications, visit_planning for consecutive appointments and full doctor_selection ranking. W2 checks package eligibility/coverage inside booking planning, but it does not expose get_package_status; it supports only one service and does not implement visit_planning or the full doctor-history ranking policy.
- **Runtime tool support today: 8 of 18.** Implemented handlers: get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, plan_booking, execute_proposal and handoff_to_reception. The other ten remain contract entries without an executable W2 handler and must not be treated as pilot-supported.
- **MuseGateway remains a stub.** No Muse model has driven the W2 runtime. The only live model evidence remains the [historical ten-conversation smoke report](MUSE_SMOKE_49144832139.md): 6/10 strict tool traces. The integrated 24–30 conversation pilot is not run.
- **Traceability.** 20 evidence_fake_model and 298 not_implemented. No integrated passes.

**Forward gate:** no W3/S3 appointment-management work until WP2 dispatch protection and WP3 audio-ingress seam are complete, WP4's integrated Muse pilot is prepared and explicitly authorized, the owner reviews its report, and the owner gives Go. The pilot is corrective evidence for the next gate; it does not erase the historical Phase 3 → Phase 4 gate deviation.

Owner amendment: [BL_AMENDMENTS.md](BL_AMENDMENTS.md) records the 14 December closing-time decision without changing the Business Logic v1.7 source.


## Which documents govern delivery?

1. [Business Logic v1.7](source/Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md) governs product behavior. Apply all 28 decisions, including OD-08a and OD-27. Consult §0.1 and Appendix I when older wording conflicts. The 318 cases include voice and media tests.
2. [Engineering Plan v1.0](source/Linka_Agent_V3_Complete_Engineering_Execution_Plan_AR_v1.0.md) defines delivery obligations. Its §16.3 PR numbers are provisional. The [approved specification](ARCHITECTURE_SPECIFICATION.md) defines the current phases and architecture decisions. ADR-001 and ADR-002 still require evidence against the owner-approved single-agent architecture, the amended 13-tool target and the Muse Ember 1.1 reasoning path (with Voice Transcribe for audio input). The earlier 18-tool target is superseded by the 14 December scope amendment.
3. This review records the delivery order and the owner's UX-01 clarification. The schedule in the specification, index and status page changes in the same draft. Both original source documents remain intact. Implementation, spending and merges each require separate authorization.

## Findings and required evidence

| Finding | Practical risk | Proposed change and proof |
|---|---|---|
| The integrated Muse evaluation required before Phase 4 did not run before W1/W2 implementation. W1/W2 backend acceptance used FakeModel only. | Backend correctness does not prove Muse tool selection, argument accuracy or reply quality. | Record the gate deviation. Prepare one 24–30 conversation integrated Muse pilot on the W2 runtime; place P01/P04/P12/P14 paired controls inside that pilot. Do not run a separate simulator diagnostic experiment. |
| Exact availability and quotes depend on device and clinician facts before booking. | S1 could return the wrong price or a slot with no eligible clinician. | Define read contracts and test candidate eligibility in S1. Keep ranking and booking in S2. Report any unresolved dependency in the S1 results. |
| A reminder reply can ask a question or request a change. | Unrequested attendance confirmation or a lost task. | Store the outbound message reference and template version early. Test interpretation before any effect. Complete the template lifecycle in S4. |
| Some services commit internally. Current removal logic rejects every package-backed service. | Partial bookings or rejection of a valid OD-21 case. | Use one outer transaction and real concurrency tests. Add a guarded path for releasing an unused reservation in S3. |
| The strict trace check passed 6/10. Simulator wording appeared in five replies. | Grading can confuse language problems, simulator defects and tool ordering. | Grade effects, factual support and language separately. Keep the historical score and run controlled comparisons. |
| Security and observability appear late in the original schedule. | Isolation and duplication defects may survive until the final build. | Introduce isolation and tracing in S0, repeat checks with each new permission and verify the integrated candidate in Phase 5. |
| Some PR states in the documentation were stale. | A new session might repeat completed work or treat drafts as shipped. | Check live GitHub state on resumption and bind evidence to a revision. Do not rerun the ten-conversation smoke workflow. |

## Crosswalk from the original plan

The middle column refers to §17 phases, followed in parentheses by the provisional PR-V3 numbers from §16.3. Use the current phase labels in new requests. Each work package belongs to its slice's dedicated PR. Agree on any further split separately.

| Current phase | Original scope | Exit evidence |
|---|---|---|
| 0 and 1, inventory and legacy shutdown | 0, 1A and 1B (001–002) | Removal and shutdown complete. #383 verifies permanent legacy dispatch protection across cutover. |
| 2, specification | 2 and 3 | Architecture approved. Tool implementation contracts stay in draft pending domain adapter tests. |
| 3, model suitability | 4 | Compatibility probe and ten-conversation smoke complete (6/10 strict traces). The integrated Muse pilot required before Phase 4 did not run before W1/W2; record this as a gate deviation. WP4 prepares corrective integrated evidence on the W2 runtime before W3. |
| 4 / S0, foundation | 5 and parts of 6 and 12 (003–010 and 016) | W1 (#381) provides the disabled-by-default runtime foundation with FakeModel, isolation and tracing. WP2 and WP3 supplied dispatch protection and fake audio ingress. |
| 4 / S1, reads and planning | 7 and parts of 8 and 10 (011 and parts of 012 and 014) | W1 (#381) delivered a read/planning subset. Runtime-supported tools are listed in Actual state. get_package_status and get_request_status remain unimplemented; package eligibility is used internally by W2 booking planning. |
| 4 / S2, booking | 8 and 10 (012 and 014) | W2 (#382) delivered a single-service/single-appointment booking path with plan_booking, proposal display/approval, execute_proposal and campaign attribution. It is FakeModel-only and does not satisfy the missed integrated Muse gate. Booking notifications, visit_planning and full doctor_selection ranking remain open. |
| 4 / S3, appointments | 9 and 10 (013 and 014) | Changes, cancellations and attendance respect visit groups and financial state. |
| 4 / S4, customer lifecycle | Remaining 6, 10 and 11 (010, 014 and 015) | Templates, complaints, follow-ups, marketing consent and package purchases without payment collection. |
| 5, integrated verification | 12 and 13 (016 and 017) | Evidence for every acceptance case, consistency and security checks, language evaluation and transcript review. |
| 6, readiness and activation | 14 and 15 (017) | Readiness report followed by independent deployment, key and single-clinic activation decisions. |
| 7, V2 removal | 16 | Documented production success and separate permission to remove V2. |

## Decision log

| Decision | Status | Delivery impact |
|---|---|---|
| D1 Build order | **Gate realignment, 14 December 2026.** W1/W2 were implemented with FakeModel before the required integrated Muse pilot; this is a recorded gate deviation, not a pass. The former controlled text diagnostics / 160-trial simulator stage is removed. | WP2 and WP3 are implemented. WP4 is prepared for owner review. P01/P04/P12/P14 are paired controls inside that pilot. No W3 until the owner reviews the pilot report and gives Go. Keep the 600-conversation run and final ADR-001/ADR-002 acceptance as separately budgeted and separately authorized gates. |
| D2 Arabizi replies | Owner decision on 13 December 2026 under UX-01. Reply to “3ayza a7gez” in natural Egyptian Arabic using Arabic script. Use Arabizi on explicit request. | Test the default, explicit requests and mid-conversation switches. Language choice never changes authorization. |
| D3 Numeric thresholds | Critical errors block progression. Proposed text targets are p95 at most 10 seconds per reply and mean model cost below USD 0.01 per conversation. Neither target authorizes spending. | Measure end-to-end latency and report cost distribution, failures and cached usage. Agree limits and consistency criteria before the decision run. |
| D4 Open product choices | **Owner decision, 14 December 2026:** booking proposals expire 24 hours after creation; the TTL is configurable. Remaining choices: resumed-booking wording, unambiguous short acknowledgements and emoji. | Enforce the configured 24-hour TTL at execution. Leave the remaining uncertain replies unapproved until separately decided. |

## Working and resuming across sessions

Codex leads implementation and review. When needed, divide engineering responsibilities among domain and transaction work, runtime and contracts, and an independent test and conversation reviewer. Label any review by the implementer as self-review. These are engineering roles. The product continues to use a single agent subject to evaluation.

- Start each PR from an up-to-date dedicated branch. Document the problem, cause, scope, exclusions, files, input and output contracts, and implications for architecture, product decisions, security and migrations. Include added tests, commands, actual results, risks, rollback and deployment state.
- Before moving on, record the verification date, branch, base and head revisions, CI results, evidence links and untested items. Check deployment history separately from CI. Each slice start, merge, expenditure, deployment and activation requires its own explicit authorization.
- Update the [continuity PR #374](https://github.com/GirgesAdam/Linka_AI/pull/374) immediately after a material decision, test result or blocker while it remains open. After merge, use the repository handoff record. At the start of a new chat, compare that record with main and open PRs, then resume the first authorized unfinished task. Keep secrets and customer transcripts out of the record.


## Time and availability contract decisions | 14 December 2026

Owner-delegated implementation choices for V3 time and availability contract v0.3.0-draft:

- `max_days = 7`; a request cannot extend beyond seven local dates.
- A result page contains at most **3 dates**, with a cursor that advances by date, not by individual start time.
- The `nearest` mode is removed. “Nearest appointment” is expressed as a window query beginning today and bounded by the seven-day limit.
- Dynamic windows are merged contiguous intervals grouped by local date. Do not return a ranked list of the nearest 3–4 individual starts.
- Exact requested slot is checked first. If available, return only that slot. If busy, return verified date-grouped windows. Do not switch an explicit AM/PM request.
- D3 remains provisional. These delivery decisions do not make its numeric latency/cost thresholds approved.

The current booking engine supports weekly hours, doctor eligibility, appointment and device conflicts, and targeted availability blocks. See the owner decisions below.


Relative-date anchoring is backend-owned: the model sends only a typed offset. The active reschedule context supplies whether the reference is the appointment or the selected alternative, plus its date. Missing reference is a clarification, never a fallback to today. This is covered by the LT-11 PostgreSQL adapter test.

### Availability decisions on 14 December 2026

The backend converts `from_today` to a bounded window using the selected branch timezone and injected clock. For device-dependent services it auto-selects a sole compatible device, returns priced windows per device when a choice is needed, and prefers the reference device for additional services unless explicitly overridden. No compatible device means no availability.

## Resource backlog

Dated doctor leave and room occupancy have no authoritative product source (owner review, 14 December 2026). Revisit the two inapplicable tests when a source exists. Use weekly hours, targeted availability blocks and existing appointments today. Device compatibility uses active clinic inventory and service pricing. Each device's schedule is checked in the selected branch.


See [the closing-time amendment](BL_AMENDMENTS.md). `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics` compares V3 date windows and every exact start against `calculate_availability` for both branch-hour and doctor-hour closing boundaries.



## Owner-approved scope reset | 14 December 2026

The owner has approved the product decisions in [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md). This amendment supersedes conflicting earlier V3 scope assumptions while the architecture, tool contracts and acceptance artifacts are brought into alignment.

### Delivery consequences

1. **Reception owns billing.** Remove Agent selection of cash/package/Pulse coverage and all Agent package/Pulse/payment/refund writes. Package and Pulse reads remain available. The backend may return factual per-service package coverage; Muse only communicates it. Reception performs the actual assignment/deduction.
2. **Pricing is coverage-aware.** Do not show the standalone service price for a service covered by a verified, active, compatible customer-owned package with a remaining session. Otherwise show the verified service price and ask whether the customer wants active package-offer prices.
3. **Multi-service stays.** Do not keep W2's single-service implementation as the final scope. Preserve multi-item planning and atomic booking as one Appointment with one common eligible and available doctor. If no common doctor exists, hand off the complete request to reception; do not create consecutive appointments or a visit group. This is the owner's confirmed option A and supersedes OD-14/OD-22 for Agent V3.
4. **Doctor selection is simplified.** First eligible and available doctor in stable backend order; no historical visit ranking or workload balancing.
5. **Appointment management is staff-owned.** Agent can list appointments and confirm attendance; reschedule, cancellation and service changes are reception-only.
6. **Follow-ups are staff-owned.** Remove Agent proactive follow-up scheduling. Approved appointment reminders and template-based communications remain.
7. **Voice uses Path B.** Muse Voice Transcribe produces text for the same Muse Ember 1.1 Agent. Images, video, documents and stickers go to reception.
8. **One active task.** Preserve side-question and correction continuity without parallel active execution tasks.
9. **Resource scope stays bounded.** Do not invent room or dated doctor-leave availability. Use current verified sources and hand off when they are insufficient.

### Required next work packages

- **WP-SCOPE:** Update ARCHITECTURE_SPECIFICATION, V3_TOOL_CONTRACTS, acceptance plan, traceability, pilot matrix and handoff. Reduce the Agent surface from 18 to 13 tools. Remove model-controlled coverage_choice/package_ref from plan_booking. Make quote_services return per-service coverage and customer-display price facts. Ensure execute_proposal creates appointments only, without entitlement or financial writes.
- **WP-RECEPTION-PACKAGE:** Add staff-only assignment of an already-owned package to an existing primary appointment and to an already-created additional-service line. Reuse the existing eligibility/reservation domain logic; validate ownership, service/device/date/status/purchase time/remaining sessions; guard existing payments; support idempotency and concurrency; audit the staff actor; add the receptionist UI and tests.
- **WP-MULTI-SERVICE:** Extend the current single-service W2 implementation to the approved multi-service booking scope, with per-service quotes, eligibility and resource checks, all service items on one Appointment record, one common doctor and atomic execution. Test the no-common-doctor handoff; never split the Agent booking into multiple appointments.
- **WP-AGENT-SCOPE:** Remove lifecycle planning and proactive follow-up tools from the Agent; implement deterministic doctor selection and single-active-task behavior.
- **WP-VOICE:** Implement and test Muse Voice Transcribe → Muse Ember 1.1. Keep non-audio media on human handoff.
- **WP-ACCEPTANCE:** Reconcile the 318-case register and 24-case pilot with the amended rules. Add explicit no-package-write/no-Pulse-write assertions, coverage-aware pricing, multi-service, reception conversion, voice transcription, staff handoff and task-continuity cases.

### Gate and sequencing

The current #388/#389 drafts and pilot artifacts still reflect parts of the earlier package auto-use/coverage model. Do not dispatch the existing pilot until its contracts, manifest and expected database effects have been reconciled with this amendment. Continue FakeModel and isolated database tests first. Any Muse Ember 1.1 provider call/spend, PR merge, deployment, clinic activation or W3 start requires its own explicit owner authorization. No code or runtime behavior is changed by this plan-only amendment.
