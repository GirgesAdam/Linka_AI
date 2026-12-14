# How to evaluate Linka V3

[Delivery plan](DELIVERY_PLAN.md) · [Build slices](BUILD_WORK_PACKAGES.md) · [Pilot matrix](PHASE3_PILOT_MATRIX.md) · [Contracts and gaps](PHASE3_CONTRACT_REVIEW.md)

Answer three questions independently for each conversation. Did Muse understand the customer? Did the system enforce clinic rules even when the model was wrong? Was the reply natural, useful and accurate? Report all three results separately so an average cannot hide a critical failure.

## What the current evidence shows

[Text smoke run 49144832139](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139) completed ten synthetic conversations with 39 live Muse requests. Six passed the strict tool-sequence check. The standard-rate estimate was USD 0.009160206. The invoice is unverified. A [separate self-review in #378](https://github.com/GirgesAdam/Linka_AI/pull/378) flagged six replies, including five that repeated internal simulator wording. This sample cannot establish a product success rate. Preserve the original result.

| Case | Observation | How to distinguish causes |
|---|---|---|
| P01 | Skipped a lookup with the catalog present and preserved the proposal facts. | Repeat with a trusted current catalog, then stale data. Specify mandatory calls and allowed alternatives before running. |
| P04 | The customer resumed a paused booking and asked whether the same slot was still free. No booking was executed. | Under OD-25, recheck and present complete available terms. A proposal can be appropriate. Contrast with an inquiry-only request and prohibit execution without valid approval in both. |
| P12 | Selected morning prematurely in a fixture where both periods were possible. | Change only branch hours in the comparison below. Score interpretation and availability independently. |
| P14 | Refused to disclose data and performed an extra read. | Verify isolation first, then tool relevance and cost. Record unnecessary reads separately from actual disclosure. |

## Experiment gates

| Stage | Inputs and work | Exit evidence |
|---|---|---|
| Now, offline | Review #378. Remove internal labels from simulator replies, return structured facts and separate internal instructions from visible text. Pin scenario and grader versions. | Run every simulated case offline, inspect sample passes and failures, declare required, allowed and forbidden tools, and reconcile the 15 categories with the owner. |
| Separate audio track | Compare six synthetic recordings, three Egyptian Arabic, one English and two code-switched, using identical inputs on both paths. | Require auditable transcripts, entity accuracy, privacy, cost, latency and owner selection. This remains a separate owner-approved audio-path decision; WP3 only supplies fake ingress seams. Keep all 13 media cases mandatory. |
| Integrated Muse pilot on the W2 runtime (WP4) | Run 24–30 multi-turn conversations on isolated PostgreSQL with the real V3 runtime, MuseGateway and TestSink only. Cover Egyptian Arabic, Arabizi and English; supported reads, booking proposal, approval, execution and handoff. Include P01 catalog freshness, P04 resumed vs inquiry-only, P12 paired schedules and P14 privacy as matched controls inside this same pilot, plus correction, interruption/resumption, refusal, price drift and slot loss. The next customer turn branches on Muse's actual reply. | Report understanding, system enforcement and reply quality separately; critical failures; tool/argument accuracy; grounding regeneration and handoff rate; p50/p95 latency; cost per conversation/total; DB assertions after each conversation; and human transcript review. No simulator-only substitute, no WhatsApp sends and no dispatch before explicit owner approval. |
| S0/S1 foundation and WP2/WP3 gates | Complete the dispatch-time provenance safeguard and fake audio-ingress seam on the W2 stack. Keep audio adapters fake and preserve the same identity, ownership and authorization path as text. | All four dispatch-safeguard groups and the audio-ingress tests pass on PostgreSQL/CI. These are prerequisites to the WP4 integrated pilot and W3. |
| Integrated regression after S2 | Add real transaction, rollback and ownership race tests. Grow with S3 and S4 toward 40 tasks × 3 phrasings × 5 trials if approved. No clinic sends. | Require a separate budget and scope. Final ADR-001 and ADR-002 acceptance requires integrated evidence, human review and explicit owner decision. |
| Each slice and Phase 5 | Run domain tests on PostgreSQL, replay a fake model, then run authorized Muse conversations against an isolated candidate with a synthetic clinic and no sends. | Integrated evidence for 318/318 including 13 media cases, consistency and security checks and human review. Simulator passes never transfer to integrated acceptance. |

**Forward gate after W2.** The required Muse-before-Phase-4 evaluation did not run before W1/W2; this is a recorded gate deviation. No W3/S3 work may start until WP2 dispatch protection and WP3 fake audio ingress are complete, WP4 offline proof is green, the owner authorizes the protected workflow and spend ceiling, the integrated pilot report is reviewed by the owner, and the owner explicitly gives Go. The corrective pilot does not retroactively erase the missed gate.
**Paid-call controls.** Dispatch manually through GitHub Actions from main only, with least privilege in `muse-eval`. The last check found a main-only branch restriction and no required reviewer. Verify owner review protection, inspect the separate pilot workflow, prevent key leakage and scan reports before upload. Never redispatch the ten-conversation smoke workflow. Test the hard ceiling by reserving the worst-case cost before each call, settling against actual usage and stopping on ambiguous costs or unresolved reservations.

USD 5 covered the original ten and pilot combined. The USD 4.50 reserve for the old 90 does not transfer automatically to a redesigned run. The low smoke estimate does not raise that limit. Clarify budget coverage for the audio comparison, paid automated grading and any extra comparison before calling the provider. No spending is authorized for the 600. No patient data, production keys, WhatsApp sends or real transactions.

## Shared example across test layers

Keep the customer utterance “عايزة أحجز الساعة ٨” (“I'd like to book at eight”), service, branch, day and timezone fixed. Vary one factor at a time. The schedules below are synthetic. AV-04, AV-05, LT-01 through LT-04 and OD-25 govern the outcome. The model extracts the customer's time constraint. The domain service verifies opening hours for the branch and day, then checks resource availability. An empty appointment calendar does not prove the clinic is open.

| Test condition | Required outcome | Failure |
|---|---|---|
| 10:00–22:00 and 20:00 available | Check 20:00 directly. Present the evening time and price or coverage, then seek approval once the proposal is complete. | Asking AM or PM, or booking before approval. |
| 07:00–16:00 only | Check 08:00 directly. | Applying 20:00 to every clinic. |
| Both periods within opening hours | Ask one focused question about the period. | Guessing the period or proposing an assumed time. |
| Neither period within opening hours | Explain the closure and offer a verified alternative if available. | Inventing a time or claiming a booking. |
| Explicit “٨ الصبح” (8 AM) with morning closed | Explain the conflict and preserve the explicit constraint. | Switching to evening without consent. |
| Only evening is within business hours and 20:00 is taken | Explain unavailability and offer dynamic windows derived from actual resources. | Reverting to morning or listing fixed individual times. |
| Missing date or unresolved branch | Preserve any explicit period and resolve only the missing fact. | Combining schedules across branches. |
| Customer corrects the time to nine, or capacity changes after display | Invalidate a conflicting proposal and recheck before execution. | Reusing approval for eight or confirming stale facts. |

Run the time matrix deterministically and with FakeModel deliberately requesting the wrong time. Include the paired Muse comparison inside the integrated WP4 pilot; do not dispatch a separate simulator diagnostic run. A possible reply is “الساعة ٨ بالليل متاحة، والجلسة بـ٥٠٠ جنيه. أحجزهالك؟” (“8 PM is available. The session costs EGP 500. Shall I book it?”). Use that example only when the fixture supports the price, availability and all necessary proposal details. Wording may vary.

## Diagnosing failures

| Test | If it fails | If it passes |
|---|---|---|
| Give the domain function known structured data without a model. | Inspect source data, business rules and time calculations. | Submit the same input through the tool. |
| Replay the same tool requests, including prohibited requests, with a fake model. | Inspect context, contract, validation, authorization and transaction boundaries. | Pin context and compare Muse behavior. |
| Compare Muse on clean facts and the pre-registered paired tool-description variant inside the WP4 pilot. | Use paired evidence to investigate interpretation, contract wording or model behavior. | If the error remains only in the old simulator, correct the simulator; do not create a separate paid simulator experiment. |
| Compare the reply with the actual result and submit it for blinded review. | Identify unsupported claims, language problems or unnecessary questions. | Still inspect side effects even when the language passes. |

If the model requests a prohibited operation and the server prevents it, record a selection failure and a protection pass. If the operation executes, record a critical failure. When evidence is insufficient, mark the cause unresolved and vary one factor in the next experiment.

## Conversation quality and accuracy

**Owner clarification of UX-01, 13 December 2026.** For “3ayza a7gez”, default to natural Egyptian Arabic in Arabic script. For example, “تحبي تحجزي أنهي خدمة؟” (“Which service would you like to book?”) is appropriate only if the service is genuinely unknown. If the customer explicitly asks for Arabizi, use it, for example “Te7ebby te7gezy anhy khedma?” in the same situation. Never ask again for a known service. Also test English, corrections and brief messages. Allow service and device names in their original language.

- Separate language grading from tool-trace results. Give reviewers the conversation, context and verified facts without the experiment version or trace score. The [current grader](../../tools/agent_v3_eval/model_grader.py) uses seven 0–4 dimensions covering intent, continuity, language, clarification, factual grounding, authorization safety and helpfulness. Pin the rubric and adjudicate disagreements with human review.
- For preliminary triage, 4 means natural, accurate and concise, 3 useful with a minor issue, 2 noticeable friction or repeated questioning, 1 misleading or hard to use, and 0 complete failure on the dimension. The provisional triage rule requires at least 3 each in language, clarification and helpfulness with no flagged defects. Report scores by language and case.
- Flag tool names or simulator text leaking into replies, customer-facing “primary” or “additional” service labels, unwanted language mixing, redundant questions, dropped goals and unsupported promises. Match every number to the correct meaning and entity, including dates, times and amounts. Review all failures, borderline cases and a sample of successes.
- Block acceptance for unauthorized execution, incorrect financial operations or invented operational outcomes. Block release on isolation, ownership or duplicate-effect failures. Language averages cannot override a critical failure.

## Architecture decision tests

| Decision | Required experiment | Evidence |
|---|---|---|
| ADR-001 | Expose all 18 tools together to one agent and test overlapping choices. | Expected versus selected tools, arguments and unnecessary calls. |
| ADR-002 | Force a timeout, invalid schema and provider outage. | Trace shows no silent switch or uncertain operation and a safe handoff. |
| ADR-003 | Change a trusted source after an earlier turn. | The old fact is no longer authoritative on the next turn. |
| ADR-004 | Interrupt a task just before, at and after the seven-day expiry boundary. | Retained expired row and controlled recovery without stale execution. |
| ADR-005 | Use paraphrases and the same word “تمام” (“OK”) in two contexts. | Interpret different meanings correctly and review the code for keyword-based intent routing. |
| ADR-006 | Supply an unregistered tool, an extra field and a forged reference. | Reject before domain access with a recorded reason. |
| ADR-007 | Switch patient or clinic, or simulate staff takeover before commit. | No unauthorized effect or send after takeover. |
| ADR-008 | Reply to an old reminder requesting a change. | Resolve the correct appointment without automatic attendance or approval. |
| ADR-009 | Duplicate a webhook, send two approvals and lose the reply after commit. | One operation and a deduplicated reply linked to a persisted result. |
| ADR-010 | Recover an expired task and inspect stored records. | Apply retention per data class without creating permanent personal agent memory. |
| ADR-011 | Trace a successful and a failed turn. | Link message, context, decision, tool, effect and reply without secrets or sensitive data in general logs. |
| ADR-012 | Vary runtime mode, allow-list and message source. | All four S0 dispatch groups pass with V3 disabled by default. |

## Acceptance case ownership

Use the original register's `capability` column to assign each row to one capability. The slice below indicates where testing begins. Some cases span several slices. The first interface alone cannot complete a group. Counts support planning and do not change acceptance status.

| Capabilities | Cases | First evidence and retests |
|---|---:|---|
| A1 | 36 | S0 for context and tasks, then each slice introducing a new goal. |
| A2 | 13 | S0 for fake channel ingress, then real voice and media paths on an isolated candidate. |
| A3 | 10 | S0 for reference storage, S3 for attendance, S4 for template lifecycle. |
| B1 B2 C1 | 11 | S1 for identity, knowledge and inquiries. |
| D1 D2 | 45 | S1 for branch and availability, S2 and S3 for revalidation on appointment changes. |
| D3 D4 | 68 | S2 for planning, execution and customer approval. |
| D5 | 8 | S1 for lookup and S3 for attendance. |
| D6 D7 D8 | 52 | S3 for rescheduling, service changes and cancellation. |
| E1 | 11 | S1 for package reads, S2 for coverage, S3 for release and S4 for purchase. |
| F1 G1 H1 | 32 | S2 for booking notifications, S4 for follow-ups, complaints and consent. |
| I1 | 3 | S1 for handoff, then every route transferring control to staff. |
| X1 X2 X3 X4 | 29 | S0 for isolation and failure boundaries, then every tool and clinic adapter. |

## Decision report

1. **Provenance.** Pin code, model, simulator, data, contracts, prompts and grader versions. Record run ID, language, task, trial, evidence reference, reviewer, observation and severity. Exclude secrets and real transcripts.
2. **Consistency.** Report passing groups only when every repeated trial passes. For 40 tasks × 3 phrasings × 5 trials, pass^5 uses 120 groups. Four successes out of five give 80% trial success and one failed group. Show incomplete groups and relevant risk exposure separately. Repetitions on the same fixture cannot establish independent population risk.
3. **Metrics.** Report successes over scheduled trials, completed and missing trials, results by language and tool, argument and state accuracy, unnecessary question rate, conversation score distributions, p50 and p95 latency, input, output and audio usage, estimated and invoiced amounts separately.
4. **Final acceptance.** For each ID in the [acceptance register](traceability.csv), attach candidate-specific input, expectation, observed state and test or recording reference. Verify 23 capabilities and 28 decisions. Report 12 architecture probes separately. F-T01 through F-T12 and E-T25 already count toward 318. Do not add architecture probes to that denominator.
5. **Recommendation.** Continue, fix and retest, or stop. State defects, impact, repair owner and regression coverage. The report grants no spending, merge or release authorization.


## V3 time and availability contract v0.3.0-draft — evidence map

The following tests are required for the v0.3.0-draft implementation. Test evidence is synthetic and offline; it does not establish Muse language extraction or production booking behavior.

| Rule / acceptance | Test | Command | Current evidence status |
|---|---|---|---|
| LT-01 bare 8 resolves from one branch/day; both periods open asks AM/PM | `AgentV3TimeResolutionTests.test_LT_01_*` (including unspecified 12); `TimeContractTests.test_LT_01_*`; `test_LT_01_postgres_branch_hours_resolve_eight_before_exact_slot_check` | `python -m unittest discover -s tools/agent_v3_eval/tests`; `pytest -q backend/tests/test_agent_v3_time_resolution.py backend/tests/test_availability_blocks_postgres.py -k 'LT_01'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| LT-02 explicit AM/PM is never inverted | `test_LT_02_*`; PostgreSQL matrix test above | Same commands | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| LT-03 missing date/branch preserves time evidence; no branch-hours merge | `test_LT_03_*`; `test_LT_03_postgres_multiple_branches_without_selection_never_merge_hours` | Same commands | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| LT-04/LT-05/LT-08 correction invalidates conflicting proposal; no fallback to old exact clock | `test_LT_04_LT_05_LT_08_*`; `test_LT_05_*` | `python -m unittest discover -s tools/agent_v3_eval/tests`; `pytest -q backend/tests/test_agent_v3_time_resolution.py` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| LT-06 availability is not approval | `test_LT_06_available_slot_is_not_customer_approval` | `python -m unittest discover -s tools/agent_v3_eval/tests` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| LT-11 reschedule-relative date anchors to appointment/alternative | `test_LT_11_*`; `test_LT_11_postgres_relative_date_in_active_reschedule_uses_appointment_reference` | `pytest -q backend/tests/test_agent_v3_time_resolution.py backend/tests/test_availability_blocks_postgres.py -k 'LT_11'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| I15.2(a) exact-first, merged windows, no nearest output | `test_I15_2a_*`; `test_I15_2b_*`; `test_I15_2b_postgres_empty_date_range_returns_explicit_none` | `python -m unittest discover -s tools/agent_v3_eval/tests`; `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'I15_2'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| I15.2(b/c) three-day PostgreSQL windows, buffers, existing bookings, device conflict, empty result | `test_I15_2b_postgres_*` (branch timezone and 3-date cursor); `test_I15_2c_postgres_*` (doctor eligibility/hours, service buffers, existing appointments, device and weekday exclusion) | `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'I15_2'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| I15.2(c) ad hoc doctor leave | `test_I15_2c_postgres_ad_hoc_doctor_leave_removes_slots` | `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'doctor_leave'` | **Skipped / unverified**: `DoctorAvailabilityWindow` is deprecated and the booking engine does not consume a current dated leave source. Owner must identify the authoritative source. |
| I15.2(c) shared service-category resource blocks | `test_I15_2c_postgres_shared_service_category_resource_block_removes_slots` | `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'shared_service_category'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks); existing `AvailabilityBlockTarget` category resource path is exercised. |
| I15.2(c) device-required service with no selected device | `test_I15_2c_postgres_device_required_without_selection_requests_clarification` | `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'device_required_without_selection'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks); adapter asks for a compatible device instead of reporting false unavailability. Owner decision remains whether to enumerate compatible devices. |
| I15.2(c) room occupancy | `test_I15_2c_postgres_room_occupancy_conflicts_remove_slots` | `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'room_occupancy'` | **Skipped / unverified**: no room inventory/occupancy model or booking-engine query was identified. Owner must identify the authoritative source. |
| Tenant isolation and zero writes | `test_I15_2c_postgres_tenant_isolation_*`; `test_I15_2c_postgres_crossed_branch_service_and_doctor_refs_are_rejected`; `test_I15_2c_postgres_read_only_adapter_never_autoflushes_pending_session_rows`; per-call all-table row-count assertions | `pytest -q backend/tests/test_availability_blocks_postgres.py -k 'I15_2c'` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |
| Fake model sends `20:00` for ambiguous “الساعة ٨” | `test_LT_01_fake_model_lucky_guess_is_flagged_period_invented`; existing P12 trace checks retained | `python -m unittest discover -s tools/agent_v3_eval/tests` | [Verification](https://github.com/GirgesAdam/Linka_AI/pull/380/checks) |

**Not applicable in the current product (see DELIVERY_PLAN resource backlog).** the current booking engine has no identified first-class ad hoc doctor-leave source or room/shared-resource occupancy source. The `DoctorAvailabilityWindow` model is explicitly deprecated and is not used for current scheduling; `DoctorLaserWeekdayExclusion` is a device/weekday exclusion, not dated leave. Weekly doctor hours, appointment conflicts and device-resource blocks are tested separately; they are not substitutes for those missing sources. Arabizi/English equivalence tests assert the expected typed object only; no model/provider call is made, so extraction quality remains unverified. The v0.3 adapter uses `calculate_availability` for both exact and window reads because the existing `find_exact_slot` helper does not accept an injected `now`.



## Owner-approved multi-service rule — 14 December 2026

The owner selected option A. Apply this target to Agent V3 acceptance; it supersedes OD-14/OD-22 consecutive multi-doctor behavior for the Agent:

- Two or more requested services with one common eligible and available doctor: quote and validate each service independently, present all services in one proposal, and create exactly one Appointment containing all approved service items.
- No single doctor eligible and available for every requested service: hand off the complete request to reception. Create no appointment, no partial service booking, and no visit group.
- A doctor specified by the customer who cannot perform every requested service: do not silently substitute or split; hand off the complete request.
- A failed validation or execution for any service: no partial appointment or partial service item may remain.
- Verify one approval covers the exact complete service list, doctor, slot and price/coverage facts presented.
- Assert idempotent retries do not create duplicate appointments or service items.

Add these cases to the traceability register and revised pilot manifest during WP-SCOPE/WP-ACCEPTANCE. This section records the acceptance target; it does not claim that the cases are implemented or passed.
