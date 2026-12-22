# Agent V3 evaluation workspace

Offline evaluation of Agent V3 on the owner-approved 13-tool contract, plus the runner for a later pilot with the real model. Nothing here is authorized to call a provider.

## Files

| File | Job |
|---|---|
| fixtures/wp4_scope_reset_pilot_24.json | The 24 cases: messages, allowed tools, expected database effects, limits and voice choice. |
| pilot_manifest.py | Validates the manifest and picks the cases to run. |
| integrated/pilot_fixtures.py | Builds one synthetic customer per case and reads the database before and after. |
| integrated/run_pilot.py | Runs cases through the real runtime with TestSink and writes the report. |
| pilot_grading.py | Grades a case from database facts and summarizes a run. |
| architecture_quality.py | Scores the 338-case register, and joins a pilot report with a human review. |
| model_grader.py | Rubric and schema for a model grader. No code calls a model with it. |
| integrated/test_pilot_replay.py | Replays all 24 cases with FakeModel, and proves the grader catches injected mistakes. |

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
2. The manifest has `live_api_authorized: true` and a voice choice (`skip` or `typed_transcript`).
3. It runs from the protected `agent-v3-integrated-pilot.yml` workflow on `main`, with the environment reviewer confirmed.
4. An explicit spend ceiling is given, at most $4.50.
5. The database is the disposable local one.

Items 1 and 2 need a reviewed PR. The owner approves the run and its ceiling separately.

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
