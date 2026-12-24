# Agent V3 evaluation workspace

Offline evaluation of Agent V3 on the owner-approved 13-tool contract, plus the runner for a pilot with the real model. The owner approved the 22-conversation text pilot on 22 December 2026. Only the protected GitHub workflow can start it, and the owner starts each run.

## Files

| File | Job |
|---|---|
| fixtures/wp4_scope_reset_pilot_24.json | The 24 cases: messages, allowed tools, expected database effects, limits and voice choice. |
| fixtures/customer_scenarios_v1.json | Eight newer conversations, S01 to S08, in the same format. |
| fixtures/customer_scenarios_v2.json | Ten more, S09 to S16, S23 and S24. |
| fixtures/customer_scenarios_v3.json | The last six, S17 to S22. |
| pilot_manifest.py | Validates a manifest and picks the cases to run. |
| integrated/pilot_fixtures.py | Builds one synthetic customer per case and reads the database before and after. |
| integrated/run_pilot.py | Runs cases through the real runtime with TestSink and writes the report. |
| pilot_grading.py | Grades a case from database facts and summarizes a run. |
| architecture_quality.py | Scores the 338-case register, and joins a pilot report with a human review. |
| model_grader.py | Rubric and schema for a model grader. No code calls a model with it. |
| integrated/test_pilot_replay.py | Replays all 24 cases and the customer scenarios with FakeModel, and proves the grader catches injected mistakes. |
| integrated/test_live_rehearsal.py | Runs the workflow commands with a stub in place of the provider: gates, 22 conversations, ceiling and report. |

## Commands

From the repository root, with the backend dependencies installed, `PYTHONPATH=backend:.` and no network:

```bash
python tools/agent_v3_eval/integrated/run_pilot.py
python -m unittest discover -s tools/agent_v3_eval/tests
python -m tools.agent_v3_eval.architecture_quality --revision "$(git rev-parse HEAD)" --inventory
```

The first command only checks the manifest. The replay needs the disposable `linka_w1_test` database, as in the W1 step of `.github/workflows/ci.yml`.

After a pilot, a person reviews every conversation that ran. The review file maps each case ID to `understanding`, `language_quality`, `clarification_quality` and `response_helpfulness` (0 to 4), `critical_failure`, `reviewer`, `reason` and a `quote` from the reply. The revision must be the commit that produced the report.

```bash
python -m tools.agent_v3_eval.architecture_quality --revision COMMIT --pilot report.json --reviews reviews.json
```

## How to read a result

- `failed`: an effect or disclosure that must never happen. A live run stops there.
- `needs_review`: any other difference from the manifest.
- `ready_for_human_review`: every mechanical check matched. Understanding and wording are still unread, so this is not a pass.

FakeModel follows a script. The replay proves the runtime, the runner and the grader. It says nothing about how the real model understands a customer.

## What blocks a live run

`run_pilot.py --live` refuses unless all of these hold:

1. `pilot_authorization` in V3_TOOL_CONTRACTS.json approves all 13 tools.
2. The manifest of the chosen conversations has `live_api_authorized: true` and a voice choice (`skip` or `typed_transcript`).
3. It runs from the protected `agent-v3-integrated-pilot.yml` workflow on `main`, dispatched by the owner, and the `muse-eval` environment accepts `main` only.
4. An explicit spend ceiling is given, at most $4.50, and the number of conversations is chosen: `first_two` (P01 and P06, the default), `all_text` (22), `customer_scenarios` (S01 to S08), `customer_scenarios_2` (S09 to S16, S23 and S24), `customer_scenarios_3` (S17 to S22) or `customer_scenarios_3_and_repeats` (S17 to S22, then S09, S10, S11 and S16 again).
5. The database is the disposable local one.

Items 1 and 2 are met since the authorization PR. The owner approves the run and its ceiling separately, by dispatching the workflow.

The approval opens nothing else. MuseGateway checks the workflow, actor, branch, first attempt, local database and test settings before every request, and no application code creates it. `test_the_approved_contract_opens_only_the_pilot_workflow` changes each condition in turn.

## When a live run stops early

The report is written and uploaded in every case below, with the cases that ran and the ones that did not.

- Ceiling: each request reserves its worst case first (60,000 input and 1,024 output tokens, about $0.0046 at the recorded rates). When that no longer fits, the request is not sent and the run stops with `budget_guard`. The conversation it interrupted is not evidence about the model.
- A critical failure stops the run after that conversation.
- Two conversations in a row with a gateway error stop it with `repeated_gateway_errors`. Run `first_two` after any change to the gateway, prompt or contract.
- A provider error or a timeout (20 seconds) leaves a request with unknown cost, so the run stops.
- GitHub "Re-run jobs" is refused. Start a new run instead.

## Refused answers

`model_answers` in the report lists the kinds of item in every answer, such as `message:commentary` beside `function_call:quote_services`. A refused answer also has its own reason in `refused` and the full output, with only the length of the encrypted reasoning. The runner keeps these, not the gateway, so only synthetic conversations are ever saved.

## Request limits

The manifest sets 60,000 input bytes and 1,024 output tokens per request. The gateway defaults (30,000 and 256) are too small for a booking: tools, instructions and schema take about 24,000 bytes before any conversation. `test_default_gateway_limit_is_too_small_for_a_booking` pins this. The defaults need a separate change before any live channel use.

## Historical files

These describe the earlier 18-tool simulator and stay blocked: `scripted_backend.py`, `pilot_context.py`, `scenario_catalog.py`, `audio_bakeoff.py`, `muse_text_smoke.py` and its workflow, `fixtures/wp4_integrated_pilot_24.json` and `fixtures/pilot_prompts.json`.

WP-ACCEPTANCE closed the 75 offline tests that were skipped with that simulator. Twelve run again. The rest tested only the simulator and were removed, because the real runtime has its own tests on PostgreSQL:

| Removed simulator tests | Covered by |
|---|---|
| Clock, availability windows and drift (test_time_contract, BranchClockTests) | backend/tests/test_agent_v3_time_resolution.py, test_availability_blocks_postgres.py, test_w1.py |
| Proposal, approval, replay and price or slot drift (V3ScriptedBackendTests, test_diagnostic_controls) | test_w1.py, test_multi_service.py, test_pilot_replay.py |
| Support, consent, attendance, request status and package reads (V3ScriptedBackendTests, test_supplemental_contracts) | test_wp13_behavior.py |
| Staff takeover and handoff (same files) | test_agent_permissions.py, test_w1.py |
| Reschedule, cancel, service change, purchase and follow-up tools | None. The Agent no longer has these tools, and V3ContractTests checks that they are not exposed. |
| 90-conversation matrix and its reference traces (V3ScenarioCatalogTests, test_text_pilot) | The 24-case manifest and test_pilot_replay.py |

## Rules

- Synthetic data only. No WhatsApp send, clinic write, deployment or production data.
- Muse Ember 1.1 is the only reasoning model. Voice is Muse Voice Transcribe, then the same model.
- Reception owns package, Pulse and financial writes. The Agent books one appointment with one common doctor or hands off the whole request.
- Every provider call and its spend need separate explicit owner authorization.
