# Linka Agent V3 delivery plan review

Draft for owner review · Decisions recorded 13 December 2026 · English edition 14 December 2026 · [Reviewed main revision 37e1a11](https://github.com/GirgesAdam/Linka_AI/tree/37e1a1105d1e629188ca058da38344035d1e2419)

**Revision of 14 December 2026 following independent review.** Keep one agent and five slices. Repair the evaluator before paying for further evidence. Use small controlled diagnostics to isolate causes, then evaluate real behavior on an isolated runtime. The reviewed baseline has no V3 runtime. This proposal changes the engineering sequence only. No new spending, build, merge or deployment permission follows.

- [Build work packages, dependencies and exit tests](BUILD_WORK_PACKAGES.md)
- [Acceptance plan and expected outcomes](ACCEPTANCE_PLAN.md)
- [Current status and pull requests](STATUS.md) and [acceptance register](traceability.csv)

## Which documents govern delivery?

1. [Business Logic v1.7](source/Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md) governs product behavior. Apply all 28 decisions, including OD-08a and OD-27. Consult §0.1 and Appendix I when older wording conflicts. The 318 cases include voice and media tests.
2. [Engineering Plan v1.0](source/Linka_Agent_V3_Complete_Engineering_Execution_Plan_AR_v1.0.md) defines delivery obligations. Its §16.3 PR numbers are provisional. The [approved specification](ARCHITECTURE_SPECIFICATION.md) defines the current phases and architecture decisions. ADR-001 and ADR-002 still require evidence and owner acceptance of the single agent with 18 tools and the Muse provider.
3. This review records the delivery order and the owner's UX-01 clarification. The schedule in the specification, index and status page changes in the same draft. Both original source documents remain intact. Implementation, spending and merges each require separate authorization.

## Findings and required evidence

| Finding | Practical risk | Proposed change and proof |
|---|---|---|
| Model evaluation precedes integration. The simulator persists only the first service on execution. | A simulated success can hide a lost service or duplicate package deduction. | Separate Muse evaluation from isolated database tests. Fail the second visit component and inspect every row and balance. |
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
| 0 and 1, inventory and legacy shutdown | 0, 1A and 1B (001–002) | Removal and shutdown complete. S0 still needs permanent legacy dispatch protection after V3 activation. |
| 2, specification | 2 and 3 | Architecture approved. Tool implementation contracts stay in draft pending domain adapter tests. |
| 3, model suitability | 4 | Compatibility and ten-case smoke complete. Offline corrections, versioned prompt and targeted diagnostics precede isolated integration. Review provisional suitability after S1 and final suitability after transactional tests. |
| 4 / S0, foundation | 5 and parts of 6 and 12 (003–010 and 016) | Disabled-by-default runtime with a fake model, isolation, tracing and dispatch protection. |
| 4 / S1, reads and planning | 7 and parts of 8 and 10 (011 and parts of 012 and 014) | Verify reads first. Separately test proposal persistence in an isolated sandbox with execution disabled. No appointment, package, financial or CRM mutations. |
| 4 / S2, booking | 8 and 10 (012 and 014) | One proposal, valid approval and atomic execution even under repeated messages. |
| 4 / S3, appointments | 9 and 10 (013 and 014) | Changes, cancellations and attendance respect visit groups and financial state. |
| 4 / S4, customer lifecycle | Remaining 6, 10 and 11 (010, 014 and 015) | Templates, complaints, follow-ups, marketing consent and package purchases without payment collection. |
| 5, integrated verification | 12 and 13 (016 and 017) | Evidence for every acceptance case, consistency and security checks, language evaluation and transcript review. |
| 6, readiness and activation | 14 and 15 (017) | Readiness report followed by independent deployment, key and single-clinic activation decisions. |
| 7, V2 removal | 16 | Documented production success and separate permission to remove V2. |

## Decision log

| Decision | Status | Delivery impact |
|---|---|---|
| D1 Build order | Revised engineering proposal on 14 December 2026. Suspend the old scripted 90 and 600 sequence. Repair offline tests, validate contracts and prompt, run authorized small diagnostics, then separately authorize S0 and S1. | Review the integrated pilot before an isolated S2. Extend coverage with S3 and S4. Decide final model and tool suitability from integrated transactional evidence before release. |
| D2 Arabizi replies | Owner decision on 13 December 2026 under UX-01. Reply to “3ayza a7gez” in natural Egyptian Arabic using Arabic script. Use Arabizi on explicit request. | Test the default, explicit requests and mid-conversation switches. Language choice never changes authorization. |
| D3 Numeric thresholds | **Provisional; not owner-approved.** Critical errors block progression. Proposed text targets are p95 at most 10 seconds per reply and mean model cost below USD 0.01 per conversation. These are planning hypotheses only, not acceptance gates and not spending authority. | Measure end-to-end latency and report cost distribution, failures and cached usage. Obtain an explicit owner decision on limits and consistency criteria before any decision run. |
| D4 Open product choices | Confirm wording for resumed booking, unambiguous short acknowledgements, emoji and proposal lifetime. | Until settled, leave uncertain replies unapproved. A fixture timeout never sets production policy. |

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

The current booking engine supports branch working hours, doctor weekly hours and eligibility, existing appointment conflicts, device conflicts, and the currently implemented branch/service/resource availability blocks. No first-class ad hoc doctor-leave source or room/shared-resource occupancy source was identified in the reviewed code. These are unresolved acceptance dependencies, not permission to invent a storage convention or alter Business Logic. Record an owner decision or identify the authoritative existing data source before claiming those cases pass.


Relative-date anchoring is backend-owned: the model sends only a typed offset. The active reschedule context supplies whether the reference is the appointment or the selected alternative, plus its date. Missing reference is a clarification, never a fallback to today. This is covered by the LT-11 PostgreSQL adapter test.


### Explicit owner questions — unresolved I15.2(c) sources

1. **Ad hoc doctor leave:** `DoctorAvailabilityWindow` is marked deprecated and the current `calculate_availability` path does not consume it. The existing `DoctorLaserWeekdayExclusion` is limited to weekday/device exclusions and is not a dated leave calendar. Which authoritative current source represents a doctor's dated leave?
2. **Rooms:** the reviewed model and booking-engine path expose no authoritative room inventory or room-occupancy source. Which existing table/service owns those conflicts? Do not add a guessed table or treat device/category blocks as room occupancy. Existing shared service-category blocks are supported through `AvailabilityBlockTarget` and are covered by a PostgreSQL test.

Both corresponding PostgreSQL tests are intentionally marked skipped/unverified until the owner answers. Weekly doctor working hours, device blocks and existing appointments are tested separately and are not substitutes.


3. **Device-required services without a selected device:** the current `calculate_availability` engine requires a concrete `laser_device_key`; it does not enumerate all compatible devices when the customer has not selected one. The adapter returns `needs_clarification/device_required` rather than misreporting no availability. Should the future caller ask the customer to select a compatible device, or should a separately approved adapter enumerate all compatible devices? The current behavior is fail-closed and read-only.


4. **"Nearest" request to concrete date range:** the owner decision removes the `nearest` mode and defines “nearest appointment” as a normal window query starting from branch-local today, bounded by `max_days`. The v0.3 tool schema currently requires concrete ISO `start_date`/`end_date` values. This implementation assumes the caller derives those dates from the selected branch timezone and injected `now`. Confirm whether that caller is the orchestration layer or whether the adapter should accept a typed relative date range. Do not reintroduce a `nearest` mode or individual-start ranking.

## Resource backlog

Dated doctor leave and room occupancy have no authoritative product source (owner review, 14 December 2026). Revisit the two inapplicable tests when a source exists. Use weekly hours, targeted availability blocks and existing appointments today. Device compatibility uses active clinic inventory and service pricing. Each device's schedule is checked in the selected branch.

### Accepted end-of-hours divergence

The owner accepted I15.2(e) / I15-T16 for V3 on 14 December. The complete busy interval including both buffers must fit a single interval in each of the branch and doctor schedules. Legacy cd14070 permits a start at closing time (test_booking_start_window_semantics.py). Preserve that engine and its V2 consumers.
