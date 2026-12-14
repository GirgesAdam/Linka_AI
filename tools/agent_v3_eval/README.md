# Agent V3 evaluation workspace

This folder contains historical W1/W2 offline harnesses and the preparation artifacts for the next integrated evaluation.

## Current owner-approved target

The current target is a 13-tool Agent V3 scope and a 24-case synthetic pilot. Read:
- ../../docs/agent-v3/OWNER_SCOPE_AMENDMENT_2026-12-14.md
- ../../docs/agent-v3/V3_TOOL_SURFACE_TARGET_13.json
- ../../docs/agent-v3/ACCEPTANCE_PLAN.md
- ../../docs/agent-v3/PHASE3_PILOT_MATRIX.md
- ../../docs/agent-v3/traceability_scope_reset.csv

## Important compatibility warning

The current runtime evaluator and integrated runner still use the previous 8-tool W2 subset from the 18-tool contract. The existing fixture tools/agent_v3_eval/fixtures/wp4_integrated_pilot_24.json and current run_pilot.py are historical W2 artifacts. They encode the earlier package auto-use/coverage assumptions and are not valid for the amended 13-tool pilot. Do not dispatch them.

The target manifest tools/agent_v3_eval/fixtures/wp4_scope_reset_pilot_24.json is preparation-only and is not consumed by the current runner. It must not be treated as a runnable manifest until WP-13 and WP-ACCEPTANCE update the active contract, schema loader, MuseGateway, registry, runner, graders and tests together.

## Evaluation rules

- FakeModel/PostgreSQL first; no live provider call in offline tests.
- Use isolated disposable PostgreSQL, synthetic fixtures and TestSink for any later integrated pilot.
- Muse Ember 1.1 is the only reasoning model. Voice uses Muse Voice Transcribe → Ember 1.1.
- No package/Pulse/financial write from Agent booking. Reception owns package assignment and billing.
- Multi-service booking must be one Appointment with one common doctor; no common doctor means full handoff.
- No Agent lifecycle writes or proactive follow-up scheduling.
- One active execution task per conversation.
- No WhatsApp sends, real clinic writes, deployment or production data.
- Any Muse/Voice Transcribe dispatch and spend requires separate explicit owner authorization, verified environment protection and a bounded spend ceiling.
