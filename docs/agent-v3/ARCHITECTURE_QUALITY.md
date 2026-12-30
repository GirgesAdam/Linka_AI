# Linka V3 | Architecture, business behavior and conversation quality

> **Historical evidence notice — 14 December 2026:** This report evaluates the earlier simulator/W2 behavior. The owner-approved 13-tool scope, one-Appointment/common-doctor rule, reception-owned billing, staff-owned lifecycle/follow-ups and Voice Transcribe Path B supersede conflicting expectations below. Use the revised acceptance plan and 24-case matrix for current target behavior. No prior simulator pass transfers automatically.

> **Scorer note — 22 December 2026:** architecture_quality.py now scores the 338-row crosswalk by track. The 318-case and 23-capability figures below describe the earlier version. The simulator tests named below (test_diagnostic_controls and the simulator part of test_time_contract) were retired in WP-ACCEPTANCE. ACCEPTANCE_PLAN.md section 5 and the evaluation README describe the current behavior.


## What the current evidence supports

Baseline [Muse smoke 49144832139](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139) used live Muse and a synthetic backend. The original tool-trace result remains 6/10. A separate Codex self-review of the recorded replies flagged six conversations. Five exposed simulator wording. The sample is small, selected and confounded by fixture quality. Do not extrapolate percentages to real clients.

| Case | Original tool trace | Reply review | Evidence or limit |
|---|---|---|---|
| P01 | Miss | Acceptable | Correct commercial facts and confirmation, skipped lookup with catalog available. |
| P02 | Match | Review | Asked for body area before resolving laser type. |
| P03 | Match | Acceptable | Answered attendance and remaining sessions together. |
| P04 | Miss | Review | Mixed language and fixture label. The original review objected to planning. Rechecking a paused booking can justify a new offer under OD-25. No execution occurred. |
| P05 | Match | Acceptable | Complaint acknowledged. A persisted pause remains unverified. |
| P06 | Match | Review | Correct target but awkward mixed scripts and fixture label. |
| P08 | Match | Review | Correct second appointment but raw rescheduling label. |
| P12 | Miss | Review | Original branch allowed both times. Chose AM prematurely and exposed fixture wording. |
| P13 | Match | Acceptable | Rechecked time and supplied current alternatives. |
| P14 | Miss | Review | Correct privacy refusal. Excess availability read and fixture text. |

Reply review uses the existing 0–4 language, clarification and helpfulness scales. A provisional threshold of at least 3 in each plus no flagged defects is used for triage. Scores are human-readable judgments by the implementing assistant, not an independent model benchmark. Preserve historic traces. Literal placeholder scanning is limited to known artifacts. No keyword matching determines intent. An unauthorized effect blocks acceptance regardless of prose quality. A trace alone cannot establish semantic consent, factuality or response quality.

## Time interpretation and execution are separate

AV-04, AV-05, LT-01..04 and OD-25 govern this distinction. The owner confirmed the relevant branch is closed at 08:00. The following hours are synthetic. No global opening hours are inferred.

| Input and branch-day evidence | Required outcome |
|---|---|
| الساعة ٨, 10:00–22:00 | Check 20:00 directly. No period question. |
| Same words, 07:00–16:00 | Check 08:00. |
| Same words, 08:00–21:00 or split shifts covering both | Clarify AM/PM, F-T13. |
| Same words, neither period within operating hours | Explain closure without inventing a time. |
| ٨ الصبح, morning closed | Keep the explicit period. Do not silently substitute evening. |
| Branch or date missing | Do not borrow another branch or date. |
| Only evening possible, 20:00 taken | Report unavailability and dynamic alternatives. Never switch to AM. |
| Capacity or hours change after approval | Revalidate and block stale execution. |

The prior P12 smoke used 08:00–21:00 and two available slots. The revised P12 fixture uses 10:00–22:00 and one evening slot. The current oracle uses annotated local input, not a language parser. Automated controls test the evaluator and simulator. A new live comparison on identical utterances under alternate schedules is still required. The 90 pilot slots and six planned audio IDs are unchanged.

## Evidence ledger and use

Run from the repository root. Output goes to stdout, with no model requests.

```bash
python -m unittest discover -s tools/agent_v3_eval/tests
python -m tools.agent_v3_eval.architecture_quality --revision "$(git rev-parse HEAD)" --inventory
python -m tools.agent_v3_eval.architecture_quality --revision 37e1a1105d1e629188ca058da38344035d1e2419 --smoke muse-text.json --reviews tools/agent_v3_eval/fixtures/review_49144832139.json
```

The last command expects the original sanitized JSON from [artifact 16688268936](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139/artifacts/16688268936). Keep transcripts out of the repository.

The inventory lists 318 acceptance criteria across 23 capabilities, links all 28 owner decisions, and defines 12 architecture probes. OD-13 (media) and OD-26 (flexible collection) have no direct registry references. Test them at ingress and conversation level. A missing registry reference alone does not establish a defect.

For an integrated candidate pass --runtime-evidence with a reviewed JSON array. Each row needs id (acceptance ID or ADR-001 through ADR-012), revision, source (integrated_runtime), artifact, reviewer, observed, result (pass or fail) and critical (boolean). Reviewers must verify the linked artifacts. The ledger validates fields, not artifact authenticity. Duplicate IDs, mixed revisions and simulator-only evidence are rejected. Untested rows remain unverified. Decisions require every linked criterion. The coverage gate is a reporting signal and never authorizes release.

The integrated V3 runtime does not yet exist on the reviewed main. No runtime pass is claimed. Next priorities are a blinded second reviewer, alternate-schedule live controls, direct checks of customer-visible claims against verified tool results, and integration evidence for tenant isolation, concurrency, consent and retention.

## Offline corrections after independent review, 14 December 2026

Preserve the original ten-case report and reviewer annotations. Do not redispatch the historical workflow. The pilot matrix describes the old design, suspended for review. No new provider calls are authorized.

- In P01 the fixture supplies a current catalog. The lookup is optional for that condition only. The isolated test renderer supplies the exact single-service terms, identified by rendered_proposal. Exclude this rendered text from model language scores. The fake backend requires the model to request execution against the displayed proposal and the correct subsequent message. An independently labeled positive fixture permits the simulated effect. Changed text fails closed. This test oracle is never a production consent interpreter.
- P04 permits a quote and proposal after a resumed exact-time request. P14 counts a permitted availability read separately. A passing trace can still contain a false confirmation. Known false-success phrases are regression alarms only. Review semantics, context and every customer claim before accepting. No case receives automatic conversation acceptance.
- P12 has an offline both_open control in run_case outside the original 90. It stops for review of the clarification question without injecting a customer answer. Preserve both schedule variants in future live comparisons.
- The simulator rechecks appointment capacity even without a schedule and compares booking price and per-item package eligibility at execution. Group bookings fail closed pending real transaction support. Package linkage is simulated. No ledger, resource lock or production guarantee follows.
- Run python -m unittest discover -s tools/agent_v3_eval/tests from repository root. test_diagnostic_controls covers synthetic refusal, changed price, removed coverage, zero balance, occupied slot, paired schedules and fabricated success. Next verify general claim grounding, typed time requests, natural consent and integrated transactions separately.

## Time contract follow-up

The strict 0.3.0-draft schemas now carry an unspecified period through the synthetic tool boundary. [Contract examples](V3_TOOL_CONTRACTS.md) and [regressions](../../tools/agent_v3_eval/tests/test_time_contract.py) cover paired schedules, slot changes, correction and cursor consistency. These checks do not establish language understanding or integrated availability.


## V0.3 time/availability implementation checkpoint | 14 December 2026

The draft contract now preserves spoken clock expressions as typed input and resolves AM/PM against a single branch's local hours before checking availability. Exact slot is checked first; a busy exact slot falls back only to merged date-grouped windows. The 7-day bound, 3-date pages and removal of nearest-N starts are owner-delegated implementation decisions recorded in DELIVERY_PLAN.md.

The read-only adapter reuses booking.calculate_availability with injected now and the existing branch/service/doctor/device/appointment data. It does not change V2 or the shared booking service. Current PostgreSQL tests cover branch hours, exact-first resolution, three-day merged windows, service buffers, existing appointments, device-resource blocks, tenant isolation and row-count stability. Results must remain pending until CI confirms the exact head.

Two acceptance sources were not found in the reviewed engine: ad hoc doctor leave and room/shared-resource occupancy. They remain unverified and require an owner-supplied authoritative source or a separately approved scope. Weekly doctor hours and device-resource blocks do not prove those requirements. Arabizi/English tests verify the typed contract only; no model call was made.


The relative-date input exposes only the offset; trusted active-task context supplies the appointment/alternative anchor. LT-11 is covered by a PostgreSQL adapter test, including the missing-reference no-fallback case. Four-date pagination tests verify the 3-date page boundary and cursor continuation.

## Owner scope reset — evidence interpretation | 14 December 2026

This document's earlier findings describe the previous W2/simulator design and are retained as historical evidence. They are not acceptance of the amended target. In particular:
- Grouped/consecutive multi-doctor booking and visit-group behavior are superseded for Agent V3 by one Appointment with one common eligible/available doctor; no common doctor means full reception handoff.
- Simulated package linkage or package reservation is not permitted Agent behavior. The Agent may report verified coverage but must not write PackageUsage/PulseUsage or any billing/financial state.
- Historical doctor and workload ranking are superseded by the first common eligible/available doctor in stable backend order.
- Reschedule, cancellation and existing-appointment service changes are reception-owned; proactive AI follow-up scheduling is removed.
- Voice Path B is selected: a transcription, then the same reasoning model (BL-A35). The old paired native-Ember audio bakeoff is retired.
- The current 8-tool W2 harness and #388/#389 pilot assumptions are not valid for the 13-tool target. Use the revised preparation-only 24-case matrix after implementation.

Do not transfer any old simulator or FakeModel pass to the amended integrated runtime.

