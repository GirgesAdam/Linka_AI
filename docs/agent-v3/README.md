# Linka Agent V3 — documentation hub

**Current authority:** owner-approved scope reset dated 14 December 2026.  
**Current work:** see [status](STATUS.md) and the [session handoff](SESSION_HANDOFF.md). Provider dispatch and spend remain unauthorized.

## Start here

1. [Owner scope amendment](OWNER_SCOPE_AMENDMENT_2026-12-14.md) — controlling product decisions.
2. [BL amendments](BL_AMENDMENTS.md) and [decision log](DECISION_LOG.md) — dated owner overrides and decision history.
3. [Architecture specification](ARCHITECTURE_SPECIFICATION.md) — current architecture and 13-tool target.
4. [Delivery plan](DELIVERY_PLAN.md) and [build work packages](BUILD_WORK_PACKAGES.md) — implementation sequence and exit criteria.
5. [Acceptance plan](ACCEPTANCE_PLAN.md) — evidence requirements and release gates.
6. [Session handoff](SESSION_HANDOFF.md) and [status](STATUS.md) — actual repository state and next work.

## Canonical artifacts

| File | Purpose |
|---|---|
| OWNER_SCOPE_AMENDMENT_2026-12-14.md | Controlling BL-A02–BL-A12 scope decisions and reception package-assignment gap. |
| V3_TOOL_SURFACE_TARGET_13.json | Reference inventory for the owner-approved 13 Agent tools; not imported by runtime. |
| V3_TOOL_CONTRACTS.json | Active 13-tool runtime contract candidate. Approved for the text pilot only. |
| V3_TOOL_CONTRACTS.md | Implemented tool boundaries, price/package rules and compatibility limits. |
| traceability_scope_reset.csv | Scope-aware crosswalk and new acceptance cases; original 318-row traceability.csv remains historical. |
| PHASE3_PILOT_MATRIX.md | The 24-case pilot target. Runs offline. The owner dispatches a live run of 22. |
| tools/agent_v3_eval/fixtures/wp4_scope_reset_pilot_24.json | The 24-case manifest that the runner, graders and offline replay read. |
| STATUS.md / SESSION_HANDOFF.md | Current branch, CI state, remaining work and safety gates. |

## Actual implementation state

Main has the 13-tool contract, schema loader, model gateway and registry, reception package assignment, multi-service booking on one appointment with one common doctor, independent devices per service, and isolated trusted confirmation. Booking accepts no package or billing selection and writes no package, Pulse or financial usage. Existing appointment lifecycle changes go to reception.

The acceptance runner, graders and scorer use the 13-tool contract, and all 24 pilot cases replay offline in CI. Voice Path B is not implemented. See [the evaluation workspace](../../tools/agent_v3_eval/README.md).

## Safety

The one approved provider use is the text pilot on DeepSeek V4.1 Flash through OpenRouter (BL-A35), dispatched by the owner with a ceiling. No Voice Transcribe call, other provider call or spend, WhatsApp send, production appointment/financial operation, deployment, secret change, clinic activation, W3 or 600-case benchmark is authorized by the current candidate. Request a separate owner gate after offline acceptance and human review.
