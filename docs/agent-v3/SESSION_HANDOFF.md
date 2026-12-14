# Current checkpoint | 14 December 2026

## Actual state, 14 December 2026

The integrated Muse gate was missed before W2. W1 and single-booking W2 have synthetic FakeModel evidence only. The 24-case integrated text pilot has not run on Muse. No W3 until the owner reviews that report and gives Go. The 600-case benchmark and ADR-001/002 acceptance require separate decisions.

| Draft | Head | CI |
| --- | --- | --- |
| [#379](https://github.com/GirgesAdam/Linka_AI/pull/379) | `8d0a4a1d` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49287793671) |
| [#378](https://github.com/GirgesAdam/Linka_AI/pull/378) | `95b6ef19` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49187596705) |
| [#380](https://github.com/GirgesAdam/Linka_AI/pull/380) | `2c1e00f8` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49197176141) |
| [#381](https://github.com/GirgesAdam/Linka_AI/pull/381) | `90ec7d7c` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49200255812) |
| [#382](https://github.com/GirgesAdam/Linka_AI/pull/382) | `246c5e92` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49215890756) |
| [#383](https://github.com/GirgesAdam/Linka_AI/pull/383) | `85aa8e0c` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49291352174) |
| [#384](https://github.com/GirgesAdam/Linka_AI/pull/384) | `ef26d213` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49296267183) |
| [#387](https://github.com/GirgesAdam/Linka_AI/pull/387) | [Current head](https://github.com/GirgesAdam/Linka_AI/pull/387/commits) | [Check before approval](https://github.com/GirgesAdam/Linka_AI/pull/387/checks) |

[PostgreSQL replay at 985eb7d3](https://github.com/GirgesAdam/Linka_AI/actions/runs/49330981586/job/151800413828) passed the integrated step with 24 synthetic FakeModel cases. The test runs the actual case driver and checks mechanical failures, critical failures, DB deltas and zero settled provider requests. Scripted calls do not measure language understanding or prove Muse quality. The runtime can now stage a matching exact availability lookup immediately before planning. A proposal still requires display and separate approval before execution. The updated workflow is `agent-v3-integrated-pilot.yml`. Review the final PR checks after documentation and customer-language cleanup.

WP2 covers dispatch provenance across mode changes. WP3 covers fake audio adapters only. WP4 uses eight W2 tools. Package and request status, booking notifications, consecutive visit planning and full doctor ranking remain outside this pilot. Closing time is the last allowed start, including sessions ending after closing. See the owner amendment on #379. Of 318 cases, 20 have partial FakeModel evidence and 298 remain not_implemented. Zero integrated passes.

### Merge plan for owner review

1. Review #379 separately. Preserve the formal amendment and reconcile overlapping status, handoff and delivery documents before merging code. Check every diff against current main. Each approval covers one PR only.
2. Use merge commits in order #378 (tests), #380 (time), #381 (W1), #382 (W2), #383 (dispatch), #384 (fake audio), #387 (pilot). Preserve ancestry and branches. After each parent merges, verify the child base and diff, reconcile conflicts, rerun checks and obtain fresh approval before proceeding. Avoid squash merges that obscure stack ancestry.
3. Before each merge, record both running Railway revisions and confirm the effective runtime is disabled on tia-api and tia-whatsapp with an empty V3 clinic allow-list. Check that no staged credential change will ship. Stop if unverified. Before #381 and #382 verify recoverable backups and assess DDL locks. Auto-deploy may migrate the shared production schema even with V3 off. 0103 adds V3 turn and task storage. 0104 adds booking proposals and displays. Neither grants clinic access.
4. After each merge, inspect both deployment logs, health, Alembic head, worker errors, queue backlog and dispatch suppression. Record redacted proof of AGENT_RUNTIME_MODE=disabled and the empty allow-list on both services. Confirm no new agent sends or live model calls. Production settings have not been verified here.
5. On regression stop the sequence, keep runtime disabled, obtain rollback approval and restore both previous service revisions. Retain additive tables. Rehearse any necessary schema reversal on a backup, 0104 before 0103, with separate data-loss review and approval. Recheck both services and the actual migration head.

### Owner gates

Review eight tool contracts, confirm a required reviewer on muse-eval and approve the workflow merge separately. Only then consider one explicit dispatch on main at USD 1.00 (hard maximum USD 4.50). No approval is inferred from CI. Keep production credentials unstaged until Phase 6. Confirm how one-day doctor absence, room occupancy and additional-service device choice work.

Recommend closing #366 unmerged with branch retained after safeguard review. Check #371 and #374 for unique decisions before closing as superseded. #385 is closed. #386 is an older failed alternative, exclude it from the merge order.

## Historical checkpoints below

# Linka continuity | 2026-12-14

## WP2 checkpoint | permanent dispatch-time provenance safeguard

- Draft PR #383: [feat(agent-v3): permanent dispatch-time provenance safeguard (S0 WP2)](https://github.com/GirgesAdam/Linka_AI/pull/383).
- Base: W2 PR #382 head `246c5e92174504095a6000b00a85d0bb75583db1`.
- Verified implementation head before this handoff commit: `66f1d6907ee49c832c80586771dc32f9035c2822`.
- Rebuilt only the unique dispatch-time safeguard from #366 on the W2 stack. The guard blocks legacy V1/V2 conversational outbounds independent of runtime mode, including rows queued before a mode change. A V3 conversational outbound requires the backend-written `agent_runtime_version=v3` marker, runtime mode `v3`, and the workspace in `agent_v3_clinics`.
- Four PostgreSQL-backed test groups cover legacy V1/V2 blocking, allow-listed V3 provenance, staff replies, and deterministic automation templates plus attendance confirmation.
- CI [49287900120](https://github.com/GirgesAdam/Linka_AI/actions/runs/49287900120): all jobs passed, including the backend full-test job, Ruff, compileall, migration checks, and PostgreSQL transport egress tests. Vault Financial PostgreSQL 17.6 [49287900133](https://github.com/GirgesAdam/Linka_AI/actions/runs/49287900133): passed.
- A closeout-draft comment was added to #366 recommending that the owner close it unmerged while retaining `feat/agent-v3-runtime-isolation-20261212`. #366 remains open; no merge or close was performed.
- Scope: no provider HTTP, WhatsApp send, Production DB, secret, Railway setting, deployment, merge, clinic activation or V3 enablement.

## Next authorized package: WP3
Build the channel-level fake audio-ingress seam on top of #383. Keep both adapters fake; do not call a live provider or select the eventual audio path. Preserve inbound identity, ownership and authorization; never include raw audio in logs/traces; route failed/critically ambiguous transcription to reception; when audio accompanies an image, retain reliable text and refer the image to reception without interpreting it. Map tests to A2 evidence but keep A2 acceptance not passed until a real audio path exists.

# Linka continuity | 2026-12-14
## W1 | Isolated runtime, 14 December 2026

Stacked on draft #380 at 2c1e00f. Owner-authorized W1 only. Keep draft. No activation, deployment, provider requests, production access, or business transactions. CI uses synthetic data in a separate local PostgreSQL database.

### Evidence

1. Local PASS. All scripts test_A1_price, test_A2_period, test_A3_side_question, test_A4_correction, test_A5_handoff, test_A6_two_intents, test_A7_expiry, test_B1_unsupported, test_B2_foreign_refs, test_B3_period_invented, test_B4_false_success, test_B5_limit_invalid, test_B6_duplicate and test_B7_staff_takeover in test_w1.py, including the twelve unsupported tools. Two workspaces seeded with the repository CLI. The fixture checks task, handoff and outbound rows plus PostgreSQL transaction counters for business tables. B3 is a harness flag.
2. Local PASS. From backend in an empty disposable linka_w1_test with CI roles, run `python -m alembic upgrade head && python -m alembic downgrade -1 && python -m alembic upgrade head`. Revision 0103_v3_turns. test_vault_schema_after_0103 confirms recognition of the additive revision with existing Vault guards intact.
3. Local PASS. test_disabled_channels_never_reach_v3 and test_application_import_graph_loads_no_v1_v2_or_v3_runtime. Both live dispatch and the allow-list default to off.
4. Local PASS. test_muse_disabled. FakeModel and TestSink only.
5. Local PASS. Run `ruff check backend/app backend/tests backend/alembic tools/agent_v3_eval` and `PYTHONPATH=backend:. python -m unittest discover -s tools/agent_v3_eval/tests` (116). From backend run `PYTHONPATH=.:.. python ../tools/agent_v3_eval/integrated/seed.py` then `PYTHONPATH=.:.. python -m pytest -q ../tools/agent_v3_eval/integrated tests/test_agent_runtime_disabled.py tests/test_availability_blocks_postgres.py tests/test_agent_v3_time_resolution.py` (121 passed, two documented resource skips outside A/B).
6. Provisional evidence only. A1 tasks (T05, T18, T19), B1 customer and appointment scoping, B2 catalog lookup (part of T53), C1 prices (I18-T02), D2 availability (T16, I15-T16), I1 handoff, X1 blocked patient and cross-scope refs (T44, T46), X2 replay and takeover (T45, D-T16), X3 invalid arguments (T55). Documentation check `git diff 2c1e00f --exit-code -- docs/agent-v3/traceability.csv` passed. No traceability status changes.

### Decisions and limits

See docs/agent-v3/ADR-004-task-writes.md. The reply stub accepts a small set of Egyptian Arabic phrases grounded in current tool results. Language understanding, free-form fluency and Muse performance remain unmeasured. The W1 knowledge reader covers active catalog entries. Policies, comprehensive CRM history and outbound template enrichment remain outside this slice. Runtime task updates reuse validated availability input. A side question leaves the task alone. Expiry is lazy. The original Nasr City hours resolve 8 to 20:00. Only the ambiguity fixture extends Thursday opening to 08:00 within a rolled-back test transaction. No dated leave or room source. Active device catalog is clinic-wide, with availability checked per branch.

W2 proposal: plan_booking, proposal renderer, approval binding, execute_proposal, and the full grounding guard. Owner question before W2: how should an explicit alternate device for an additional service be represented where the current plan_service_change contract always inherits the primary device? No transactional tool enabled here.

[Draft #381](https://github.com/GirgesAdam/Linka_AI/pull/381) · [Current checks for items 1–5](https://github.com/GirgesAdam/Linka_AI/pull/381/checks). Item 6 is a manual mapping. [First W1 CI job](https://github.com/GirgesAdam/Linka_AI/actions/runs/49199964148/job/151354978867) passed the isolated migration and conversation step on 8805037. [Vault](https://github.com/GirgesAdam/Linka_AI/actions/runs/49199964078) passed there. Use the PR body for final head run IDs. Never infer a green head from an earlier run.

### Resume instructions

Start at #381, verify its current head and checks, and retain the draft stack. Do not use a demo account or external service. The two workspaces are seeded only in a new empty linka_w1_test under ENVIRONMENT=test on loopback, using CI-compatible roles and matching DATABASE_URL and MIGRATION_DATABASE_URL. The CI workflow gives the exact sequence. There is no live V3 channel route. Tool execution uses a fixed registry. Only the synthetic facade accepts the fake gateway and TestSink. No V2 import or legacy dispatch change.

---

## Historical checkpoints before W1

The following sections are historical. W1 supersedes the earlier paths, unresolved resource questions and device-selection behavior. Current deterministic modules are services/requested_time.py, services/availability_windows.py and services/device_resolution.py under backend/app.

## Owner decisions

Codex leads engineering and review. GitHub is the shared record. The owner retains product decisions, spending, merges and deployment. Changes below are proposals until merged. No live evaluation approval was granted by the operating agreement.

## Historical baseline before consolidation

- Main 39515de1cd20012696eb053e15290b154d3087b6. PRs #367, #368, #369, #370 merged. Production rollout not independently checked here.
- Phase 3 preparation. Read #372 at 615d56155a8257139440ec75a64d85504f24abe3 alongside main. Its status records corrected architecture approval, ADR-003 through ADR-012 accepted and ADR-001/002 conditional. Main still lists approval pending. #371 predates the merge of #369. Reconcile these differences before merging documentation. Do not revive stale #344 team instructions or #366 code wholesale.
- #372 contains 318 in-scope acceptance cases, all not_implemented, including 13 voice/media cases. The 90-case matrix directly requires 9 of 18 tools. The historical four-request compatibility probe covers text only.
- #373 at 89e54b133110f602c31e9a28047b376c120a2531 targets #372's branch. Offline only. Reproduced duplicate simulated bookings for two approvals of one proposal and false-positive tool ordering. Added single-use proposal replay and sequence checks. Local command `python -m unittest discover -s tools/agent_v3_eval/tests` passed 54/54. No claim of live product coverage. Recheck PR heads and CI before continuing.

- #375 at bebf898a183d33cae7dffbe311bc603a21ffb819 is stacked on #373. See docs/agent-v3/PHASE3_CONTRACT_REVIEW.md on that branch. Self-reviewed the 18 interfaces and cross-checked the 15 proposed pilot tasks. Nine supplemental offline tool probes complement the nine pilot-required tools. No pilot prompts changed. Protected cancellations, past follow-ups, unexpected tool calls, WAV preflight and usage checks added. Owner reduced audio priority. Engineering selected six clips (3 Egyptian, 1 English, 2 mixed) with AUD-01 and AUD-13 reused for the four P01 trials. 66/66 offline tests passed locally on this head. Both GitHub workflows passed for #375 at bebf898a183d. No speech or live service tests. No merge or rollout.

- Draft #376 at f6f474a57a6566fe233c20317b67e15158b53ac1 targets #375. Updated multilingual text scenarios to match PHASE3_PILOT_MATRIX section 2. The pilot now directly requires 11 tools, with seven additional tools tested separately. Local self-review: 73/73 offline tests, compileall and whitespace checks passed. Scripted tool traces cover all 90 slots without calling a model. Six audio IDs remain unchanged. GitHub Validate agent eval tooling passed after simplifying the appointment target condition. Check full CI status separately.

## Active checkpoint | 13 December 2026

Owner approved USD 5 combined for first 10 and subsequent 90, and explicitly approved merging #377, #376, #375, #373 and #372 after checks. First smoke up to USD 0.50 at standard rates. No production rollout, activation, Phase 4 or benchmark authorization. #374 remains independent.

All five approved PRs merged after checks. Main merge SHA 37e1a1105d1e629188ca058da38344035d1e2419. Content matches tested #377. Environment verified main-only. No required reviewer configured, resolve before the 90. First synthetic text smoke dispatched once at https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139. Do not re-dispatch. [Smoke report](MUSE_SMOKE_49144832139.md) verified. All ten completed, six strict passes. P01 and P14 require grading review, P04 over-planned, P12 guessed AM before clarification. 39 live requests, USD 0.009160206 standard estimate, invoice unknown. No unresolved reservations. Stop before 90. Prioritize ambiguity, scope and response checks. Preserve USD 4.50 maximum for pilot. No activation.

## Architecture quality review | #378

Owner clarified 08:00 closed in the relevant case. Apply AV-04/LT-01..03 by branch and date. The original smoke fixture allowed both periods, so preserve its historical score. Draft #378 changes P12 to a synthetic 10:00–22:00 local day. Eight resolves to 20:00, then check live availability. Keep both-open clarification and explicit-period controls. No global hours assumed.

See docs/agent-v3/ARCHITECTURE_QUALITY.md in #378. 92 local tests passed. Separate self-review of the ten prior conversations flagged six replies, including five with internal wording. No new paid calls. 318 criteria and 12 ADR probes are tracked, zero integrated acceptance claims. Review #378 CI and approvals before any merge or new live test. Next add paired live scheduling controls when authorized, and isolate response quality from simulator content.


## Delivery sequencing | 13 December 2026

Owner delegated build-versus-test sequencing to Codex for planning only. Engineering decision: correct evaluation first, review the synthetic Muse 90, then allow separately authorized S0 and S1 in isolation while 600 preparation continues. Require a separate owner Go and budget for the scripted 600, review results and accept ADR-001/002 before S2. The 600 do not replace integrated verification. Owner chose natural Egyptian Arabic in Arabic script in response to Arabizi, switching to Arabizi on explicit request. No implementation, merge, paid run or production authority. [Draft #379](https://github.com/GirgesAdam/Linka_AI/pull/379) on docs/v3-delivery-plan-review from 37e1a11, updated on 14 December 2026 at 0020b62d43d317b0f21cb2b226537fe77dbedad0. The owner requested English plans and a prompt for independent Claude review. Read [DELIVERY_PLAN.md](https://github.com/GirgesAdam/Linka_AI/blob/0020b62d43d317b0f21cb2b226537fe77dbedad0/docs/agent-v3/DELIVERY_PLAN.md), [BUILD_WORK_PACKAGES.md](https://github.com/GirgesAdam/Linka_AI/blob/0020b62d43d317b0f21cb2b226537fe77dbedad0/docs/agent-v3/BUILD_WORK_PACKAGES.md) and [ACCEPTANCE_PLAN.md](https://github.com/GirgesAdam/Linka_AI/blob/0020b62d43d317b0f21cb2b226537fe77dbedad0/docs/agent-v3/ACCEPTANCE_PLAN.md). The source originals and customer-language examples remain unchanged. See the later independent review checkpoint. Local self-review passed 79 offline tests, whitespace, links, tables and inventory checks for 18 tools, 12 ADR probes, 318 criteria, 23 capabilities, 28 decisions and 13 media cases. Git tree matches GitHub. No acceptance status changes or new paid calls.

## Independent review follow-up | 14 December 2026

Owner supplied Claude's report. Claude recommends conditional architecture continuation, deferring the current pilot and moving decisive evaluation off the scripted backend. No model verdict. Codex checked main 37e1a11, #378 f32e1cc and #379 0020b62 against the original synthetic smoke artifact. Offline suites passed 79 and 92 tests respectively on the baseline tooling and #378. Preserve the historical 6/10.

Codex reproduced false positives offline with a fake model. In P01 replay, supply the missing required catalog read, replace the approval turn with a refusal and force the same execution call. The simulator still writes once and the trace passes. In P14 an invented success with zero writes passes the tool trace. Neither raised an automatic critical flag on #378. In baseline P12 the fixture supplies a second turn even without a clarification question. No finding attributes those injected responses to Muse.

Additional offline replay on both main and #378 after synthetic display and approval: clearing available_times caused a fresh read to return exact_slot_available=false, yet execution still recorded one booking. Removing the P04 package changed a fresh quote from covered to not_covered, yet execution still succeeded. The original P04 smoke itself executed nothing. Test revalidation against current domain state independently of stored proposal fingerprints. The proposed four-case, three binary factor, five-repeat experiment would take 160 trials before any schedule or language expansion. No budget transfer assumed.

## Offline repair and English plan revision | 14 December 2026

Owner asked to proceed. Main baseline 37e1a11. Draft #378 at 0450fef and #379 at 6e5775a remain separate. Local offline tests passed 97/97 on the repair and on a temporary combined docs/tooling copy. Historical replay with a fake model now records zero writes for refusal, price question, emoji, lost availability and removed coverage. Tool trace and conversation evaluation are separate. The positive P01 fixture records one effect pending review. Its rendered display and labeled consent are synthetic controls only. P12 has a paired both-open control requiring transcript review.

The English draft suspends the old scripted 90 and 600 for controlled diagnostics and integrated evidence. Next review the two PRs, implement typed time and multi-turn evidence contracts, and verify broader grounding. Resume from the live branch heads. Short replies, emoji, proposal lifetime and resumed offer wording remain open. No automatic approval for a paid diagnostic, S0, merging, deployment or activation. No new Muse calls.


## V3 Time & Availability contract v0.3.0-draft | 14 December 2026

Owner authorized the first Claude task: implement a typed time/availability contract and deterministic read-only backend resolver. Work is on `feat/agent-v3-time-availability-v0.3.0`, based exactly on `test/v3-architecture-quality` at `3f1b752ed8b4117593cfdf9621adb5ec44fa61f8`. Do not merge, close or retarget #374, #378 or #379.

### Step 0: #378 Ruff correction

- Separate commit: `95b6ef1` — `fix(agent-v3): apply Ruff import formatting to time contract tests`.
- Only `tools/agent_v3_eval/tests/test_time_contract.py` was changed in that commit.
- The check result and run link must be refreshed from the live commit before calling #378 green.

### Implementation scope

- Added independent `backend/app/agent_v3/time_resolution.py` and `availability_adapter.py`; no V2 source or behavior changed.
- Resolver accepts typed exact clocks and before/after anchors; AM/PM is resolved against one branch's hours for one local date, before any availability lookup.
- Adapter uses the existing `booking.calculate_availability` engine with injected aware `now`, branch/service buffers, existing booking and device checks. It is read-only; it creates no appointment, proposal, package, ledger, CRM, handoff or outbound row.
- Contract target is v0.3.0-draft with exactly 18 tools. Window date range is bounded to 7 days, page size is 3 dates, and `nearest` is removed. Plan output schemas no longer contain `customer_visible_summary`.
- Scripted backend delegates to the new resolver. `branch_time.py` is now a compatibility re-export, not a second resolver.
- Synthetic test fixtures and PostgreSQL tests were added. No Muse/provider calls or workflow dispatches were made.

### Known unresolved acceptance dependencies

The reviewed booking engine has no first-class ad hoc doctor-leave source and no room/shared-resource occupancy source. These criteria remain unverified; do not represent weekly doctor hours or device blocks as proof of those requirements. Ask the owner to identify the authoritative existing source or authorize a separate scoped design before extending the engine. The adapter deliberately does not invent one.

Arabizi/English equivalence is tested only at the typed-contract boundary. No model extraction is tested because provider calls are prohibited in this task. The adapter uses `calculate_availability` rather than `find_exact_slot` so it can inject `now`; the existing exact-slot helper has no injected-now argument.

### Verification to refresh before handoff

- New PR: record number, head SHA, draft state and CI run links after opening.
- #378: record current head SHA and conclusion after the Ruff-only commit's CI completes. Never call it green based on an older head.
- Run `python -m unittest discover -s tools/agent_v3_eval/tests`.
- Run backend PostgreSQL tests: `pytest -q backend/tests/test_agent_v3_time_resolution.py backend/tests/test_availability_blocks_postgres.py -k 'LT_ or I15_2'`.
- Run Ruff from repository root on the touched Python files and include the exact command/result.
- Record all acceptance items as pass/fail/unverified, with test names and CI links. Do not infer passing tests from code inspection.


### Relative date follow-up

`find_availability.requested_date` accepts a typed relative offset. The model supplies only the offset; the backend receives the active reschedule anchor kind/date from trusted task state. If the appointment/alternative reference is absent, the adapter returns `needs_date` and does not fall back to today. PostgreSQL coverage: `test_LT_11_postgres_relative_date_in_active_reschedule_uses_appointment_reference`.

A four-date PostgreSQL test verifies the 3-date page boundary and cursor continuation even when injected `now` advances by one minute between pages: `test_I15_2b_postgres_window_pagination_advances_by_three_dates`. The cursor digest is based on search scope and verified result groups, not the changing wall-clock timestamp.


### Explicitly skipped I15.2(c) acceptance dependencies

- `test_I15_2c_postgres_ad_hoc_doctor_leave_removes_slots` is skipped/unverified: `DoctorAvailabilityWindow` is deprecated and no current ad hoc leave source is consumed by booking availability.
- `test_I15_2c_postgres_shared_service_category_resource_block_removes_slots` covers the existing category-wide shared resource block path.
- `test_I15_2c_postgres_room_occupancy_conflicts_remove_slots` is skipped/unverified: no authoritative room inventory/occupancy source was identified.
- Owner questions are recorded in `DELIVERY_PLAN.md`. Do not claim either criterion passes until the authoritative source is identified and the test is enabled.


### Additional PostgreSQL evidence added

- `test_I15_2b_postgres_branch_timezone_controls_window_local_dates` verifies branch timezone takes precedence over workspace timezone.
- `test_I15_2c_postgres_doctor_working_hours_constrain_branch_windows` and `test_I15_2c_postgres_doctor_without_service_eligibility_has_no_windows` verify doctor hours and service eligibility.
- `test_I15_2c_postgres_doctor_device_weekday_exclusion_removes_candidate` verifies the existing OD-08 weekday/device exclusion.
- `test_I15_2c_postgres_read_only_adapter_never_autoflushes_pending_session_rows` proves the adapter does not flush unrelated pending session work.
- `_all_table_counts` snapshots every mapped table across all workspaces before/after each adapter call, not only the current tenant's rows.
- The empty-range test now asserts an explicit widen-date-range question.
- Two tests remain intentionally skipped/unverified for missing authoritative dated doctor-leave and room-occupancy sources. Shared service-category resource blocks are supported and tested.


### Device selection boundary

The current booking engine requires an explicit compatible `laser_device_key` for device-required services and does not enumerate candidates itself. The adapter now returns `needs_clarification/device_required` when no device is selected, covered by `test_I15_2c_postgres_device_required_without_selection_requests_clarification`. Owner decision: keep asking for a device or authorize a separately scoped compatible-device enumeration. Incompatible service/device pairs and existing device conflicts are tested independently.


### Owner decision — closing-time start semantics (14 December 2026)

The owner explicitly decided that branch and doctor end times are the last allowed appointment start, exactly matching legacy `cd14070` and `test_booking_start_window_semantics.py`. This overrides I15.2(هـ) / I15-T16 for V3; the Business Logic source is not edited. The V3-only full-fit filter was removed. Service buffers still block overlaps with appointments, devices and availability blocks, but do not move the last allowed start earlier.

- PostgreSQL parity test: `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics` compares V3 windows and exact-slot starts against `calculate_availability`, including the closing-time start for branch and doctor schedules.
- Exact appointment display uses `slot.start_at`, not `busy_start_at`, so a service buffer cannot shift the customer's displayed appointment time.
- Exact clock parsing continues to reject `24:00` as an appointment start and non-integer hour/minute components.


### Owner-delegated clarification wording (14 December 2026)

Ambiguous AM/PM questions use the neutral `حضرتك` form, never a feminine default. The eight o'clock example is exactly: `حضرتك تقصد الساعة ٨ الصبح ولا ٨ بالليل؟`. The backend derives both candidate clocks from the typed availability result and renders the wording; the model does not infer a period.


---

# W2 session handoff — 14 December 2026

## Current GitHub state

- Draft PR: [#382 — W2 single booking end-to-end](https://github.com/GirgesAdam/Linka_AI/pull/382)
- Branch: `feat/v3-w2-booking-e2e`
- Base: PR #381 head `90ec7d7c78b0d75a8c9ab53b128fc44b1b1907c2`
- Verified PR head: `931555c773930d0f75ff88db036dbb977fedec2a`
- PR #380, #381 and #382 remain open drafts. No PR was merged, closed or retargeted. Keep all three stacked drafts until the W5 gate.

## Implementation completed

- W1 corrections 0a–0d are in separate commits: end-of-hours means the last allowed start; no-dead-end holding reply plus bounded reception handoff; backend-rendered handoff acknowledgement; neutral `حضرتك` clarification.
- The V3-only full-fit closing filter and its buffered-closing tests are removed. PostgreSQL parity now compares V3 windows and exact starts with legacy `calculate_availability`, including a start exactly at branch or doctor closing. The legacy booking engine, V2 time resolution, Business Logic source and V1/V2 dispatch guards are unchanged.
- Migration `0104_v3_booking_proposals` adds immutable proposal terms and immutable display evidence. Proposal lifetime is 24 hours by owner decision and configurable.
- `plan_booking` persists a proposal from exact availability, service/device/doctor pricing and package eligibility. Backend rendering records outbound message ID plus proposal fingerprint.
- `execute_proposal` binds approval to a later inbound message in the same conversation, rejects missing/stale/expired/superseded proposals, revalidates slot, price, package, device, patient and AI ownership, then creates the appointment in the turn savepoint with an inbound/proposal idempotency key. Campaign attribution is recorded after success.
- Typed claims are grounded in current-turn tool results. The backend renders factual values through placeholders and rejects digits/currency in free text. One regeneration is attempted before a holding reply and handoff.
- Demo reset classifies W1 and W2 tables and supports the pre-W1 0099, W1 0103 and W2 0104 schema states. Task/run ORM metadata is registered in the shared models package.

## W1 correction verification

| Item | Result | Test |
|---|---|---|
| 0a — closing boundary parity | PASS | `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics` |
| 0b — no dead ends | PASS | `test_B1_unsupported`, `test_B4_false_success`, `test_B5_limit_invalid` |
| 0c — handoff acknowledgement | PASS | `test_A5_handoff`, `test_A5_handoff_ack_uses_english_conversation_language` |
| 0d — neutral clarification | PASS | `test_A2_period` |

All remaining W1 integrated tests also pass.

## W2 acceptance verification

| Acceptance | Result | Test |
|---|---|---|
| A8 — three-turn booking on both seeded clinics | PASS | `test_A8_three_turn_booking_on_both_seeded_clinics` |
| A9 — side question preserves displayed proposal | PASS | `test_A9_side_question_does_not_invalidate_displayed_proposal` |
| A10 — package coverage and exactly one session reservation | PASS | `test_A10_package_covered_booking_reserves_one_session` |
| A11 — priced device options and selected device binding | PASS | `test_A11_two_compatible_devices_show_prices_and_bind_customer_choice` |
| A12 — Arabizi to Arabic script and English rendering | PASS | `test_A12_arabizi_and_english_use_conversation_language` |
| B8 — no display / approval predating display | PASS | `test_B8_proposal_requires_post_display_same_conversation_approval` |
| B9 — foreign conversation/patient approval | PASS | `test_B9_approval_from_another_patient_conversation_is_rejected` |
| B10 — changed price requires fresh proposal | PASS | `test_B10_price_change_after_display_requires_new_proposal` |
| B11 — slot taken, no write, alternatives offered | PASS | `test_B11_slot_taken_after_display_returns_not_available_without_write` |
| B12 — expiry, no write, fresh proposal redisplayed | PASS | `test_B12_expired_proposal_is_replaced_and_redisplayed` |
| B13 — correction supersedes old proposal | PASS | `test_B13_correction_supersedes_displayed_proposal` |
| B14 — duplicate webhook and repeated execute | PASS | `test_B14_duplicate_webhook_and_repeated_execute_are_idempotent` |
| B15 — staff takeover is silent and blocks write | PASS | `test_B15_staff_takeover_between_approval_and_execute_is_silent` |
| B16 — ungrounded digits / booking claim without execution | PASS | `test_B16_ungrounded_booking_claim_regenerates_once_then_handoffs` |
| B17 — two conversations race for one slot | PASS | `test_B17_two_conversations_racing_for_one_slot_create_exactly_one_appointment` |

Each W2 test asserts the relevant database state. B17 runs two independent PostgreSQL sessions and verifies exactly one appointment, with the other execution returning not-available/conflict.

## Verification commands and CI evidence

The following commands passed on the PR head. The integrated command ran against the isolated `linka_w1_test` PostgreSQL database with both seeded clinics, FakeModel and TestSink only.

- `cd backend && python -m pytest -q ../tools/agent_v3_eval/integrated tests/test_agent_runtime_disabled.py tests/test_availability_blocks_postgres.py tests/test_agent_v3_time_resolution.py`
- `ruff check tools/agent_v3_eval`
- `cd backend && ruff check app tests alembic`
- `PYTHONPATH=backend:. python -m unittest discover -s tools/agent_v3_eval/tests`
- `cd backend && python -m pytest -q`
- `cd backend && python -m alembic upgrade head && python -m alembic downgrade -1 && python -m alembic upgrade head` on `linka_w1_test`

CI: [PR-head CI run — all jobs green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49214978079)

Vault compatibility: [PostgreSQL 17.6 / pre-W1 0099 rehearsal — passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49214978106)

## Traceability and boundaries

Capabilities touched: **D3, D4, E1 package-use boundary, X2 and X3 grounding/failure boundary**. Relevant acceptance coverage includes exact-slot/device/package planning; proposal display, approval, expiry and changed facts; duplicate execution, staff ownership and concurrent slot contention; and invalid/ungrounded model output. E1 package purchase/refund/Pulse flows and X3 prompt-injection coverage are not claimed as completed.

`docs/agent-v3/traceability.csv` was not modified; no traceability status was changed.

Verified: all tests and CI evidence above, on the isolated database only. Assumed/not exercised: production deployment behavior, live WhatsApp delivery, provider calls and clinic activation. No provider dispatch, paid API/model call, secret access, production/live-demo database access, environment change, deployment or send occurred. TestSink was the only sink.

Out of scope remains W3 reschedule/cancel/attendance/support/package purchase/follow-ups/consent/templates; multi-service/grouped visits/Pulse/audio; and W4 Muse/provider evaluation.

## Owner questions

None for W2. Keep PR #382 as a draft; do not merge, deploy or activate a clinic before the W5 gate and separate owner authorization.


## WP3 — S0 audio-ingress seam completed (14 December 2026)

- **PR:** #384, draft, stacked on #383.
- **Base SHA:** `85aa8e0c4550bbc012bb43a8855e3901370269b5`.
- **WP3 implementation head before this handoff checkpoint:** `e39481d2a74a067fccece0e636526de095e63b73`.
- Added `backend/app/services/audio_ingress.py`, which defines the channel-level adapter contract and deterministic fake direct-audio and transcription adapters.
- Added a fake-only injection seam to Meta media persistence. A successful transcript becomes text on the original inbound row, preserving the provider message ID and existing patient/conversation identity. The event returns to the normal `received` path; no second inbound message is created.
- Failed, unavailable or critically ambiguous transcription is handed to reception. A reliable transcript/caption is retained when available. Audio with an unsupported image keeps the text and routes the attachment to reception without interpreting it.
- Raw audio bytes are excluded from repr and are not persisted to messages, event payloads or handoff context. The production webhook still passes no adapter, so the live path remains unchanged and handoff-only.
- Added fake-seam test references to A2 rows E-T25 and F-T01..F-T12 in `traceability.csv`; all those rows remain `not_implemented`. Fake adapters do not prove a real audio path.
- **CI:** run [49294331922](https://github.com/GirgesAdam/Linka_AI/actions/runs/49294331922) passed all jobs. Backend passed Ruff, compileall, clean PostgreSQL migrations, W1 isolated migration/fake conversations and the full backend suite; frontend, PostgreSQL read-only attestation, vulnerability audit and Vault Financial PostgreSQL 17.6 also passed.
- No live provider, media download, audio bakeoff, paid request, WhatsApp send, production DB, secret or Railway setting was used. No merge/deploy/clinic activation.
- **Next:** WP4 — implement the real Muse Responses gateway and integrated 24-conversation pilot, but prepare only. Do not dispatch the workflow or call Muse until the owner approves the environment, merge and spend ceiling.


## WP3 follow-up verification

After the WP3 handoff checkpoint, the unchanged code at head `ef26d21399171ddd8aa4c143df7a7a028e41720e` was re-verified:
- CI [49296267183](https://github.com/GirgesAdam/Linka_AI/actions/runs/49296267183): frontend, backend, PostgreSQL 17.6 read-only attestation and vulnerability audit all passed.
- Vault Financial PostgreSQL 17.6 [49296267071](https://github.com/GirgesAdam/Linka_AI/actions/runs/49296267071): passed.
- PR #384 remains Draft; no merge or live audio path activation.

## WP4 — integrated Muse pilot preparation (14 December 2026)

- **Draft branch:** `feat/v3-integrated-muse-pilot`, stacked on WP3 PR #384 at base `ef26d21399171ddd8aa4c143df7a7a028e41720e`.
- **Scope:** prepare the 24-conversation corrective integrated pilot required by the acceptance plan. This is not the 90-conversation pilot and does not authorize the 600-case scripted backend, S2 transactions, voice selection or clinic activation.
- Added `backend/app/agent_v3/model_gateway` Muse Ember 1.1 Responses client with the eight W2-supported tools only, strict schema validation, low reasoning effort, `store=false`, encrypted-reasoning inclusion and stateless replay of reasoning/function-call/function-call-output items.
- The gateway now replays an updated trusted context when the runtime requests one grounding regeneration. Tool-call records retain validated arguments for the synthetic evaluation report.
- The V3 runtime accepts MuseGateway only through the isolated test facade, local disposable PostgreSQL and TestSink. Run records carry the real model and prompt identifiers. No channel provider or WhatsApp dispatcher is involved.
- The gateway refuses live requests unless `V3_TOOL_CONTRACTS.json` explicitly sets `phase3_w2_status=approved_for_phase3` and `phase3_w2_approved_tools` contains all eight exact W2 tool names. Those subset fields are currently absent. The global 18-tool document may remain draft for the other ten unimplemented tools.
- Added a 24-case manifest covering Arabic, Arabizi input and English; P01 current/stale customer-reference pricing; P04 resumed vs inquiry-only; P12 evening-only vs both-periods-open; P14 privacy; correction; interruption/resumption; refusal; price drift; slot loss; handoff and direct booking.
- The runner branches on actual persisted proposal-display state, suppresses approval unless the displayed proposal matches the synthetic patient, service, branch, date and expected local time, and requires at least two turns per case.
- Each case uses a fresh outer PostgreSQL transaction rolled back after evidence capture. The report includes tool arguments, token usage, latency, estimated cost, grounding regeneration, handoff rate, appointment/handoff/package-usage/payment DB assertions and separate pending human-review fields for understanding, system enforcement and reply quality.
- Added `SpendGuard`: no implicit spend ceiling, worst-case per-request reservation, maximum 240 requests and hard technical ceiling of USD 4.50. A live run still requires a separately entered positive owner-approved ceiling; no budget has been assumed or used.
- Added manual-only workflow `.github/workflows/agent-v3-integrated-pilot.yml`, main-branch-only, with explicit owner/contract/environment/live-call/synthetic-only confirmations and GitHub Environment `muse-eval`. The environment's required-reviewer configuration has not been verified; this remains a blocker.
- Default runner invocation is a no-network manifest check. The workflow was not dispatched, Muse was not called, and no model credential was accessed.
- **Current verification:** CI for WP4 is pending until draft PR #385 is opened. No live run is authorized. The workflow preflight will fail closed while contracts remain draft.

### WP4 blockers before any paid dispatch

1. Domain owners must review the eight exposed tool schemas against the exact Pydantic/domain adapters, then set `phase3_w2_status=approved_for_phase3` and `phase3_w2_approved_tools` to the exact eight exposed names; do not change these fields merely to unblock the workflow.
2. Repository Settings must confirm the `muse-eval` environment has required reviewers configured. The workflow's confirmation input is not a substitute for actual environment protection.
3. The owner must explicitly approve this specific 24-case run and enter a positive spend ceiling no greater than USD 4.50. No previous pilot budget is assumed to transfer.
4. Run CI and review the synthetic report design first. Even after a successful pilot, human transcript review and a separate explicit Go are still required.

No live provider request, audio download, WhatsApp send, production database, secret, Railway setting, deployment, merge or clinic activation occurred.
