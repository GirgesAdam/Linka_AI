# Linka Agent V3 — documentation hub

**Current authority:** owner-approved scope reset dated 14 December 2026.  
**Current work:** WP-SCOPE/PR #390 is merged. WP-13 implementation candidate is on `feat/v3-wp13-13-tool-runtime-2026-12-14`; CI/review pending. Provider dispatch and spend remain unauthorized.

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
| V3_TOOL_CONTRACTS.json | Active 13-tool runtime contract candidate. Muse authorization remains pending. |
| V3_TOOL_CONTRACTS.md | Implemented tool boundaries, price/package rules and compatibility limits. |
| traceability_scope_reset.csv | Scope-aware crosswalk and new acceptance cases; original 318-row traceability.csv remains historical. |
| PHASE3_PILOT_MATRIX.md | Revised 24-case pilot target; preparation-only. |
| tools/agent_v3_eval/fixtures/wp4_scope_reset_pilot_24.json | New 24-case target manifest; not consumed by the old runner. |
| STATUS.md / SESSION_HANDOFF.md | Current branch, CI state, remaining work and safety gates. |

## Actual implementation state

The WP-13 candidate aligns the active 13-tool contract, exact-name schema loader, MuseGateway and registry. It adds read-only package/Pulse/request status, attendance confirmation, non-medical support requests and marketing-consent handling. Booking no longer accepts package/billing selection and cannot write package/Pulse/financial usage. Covered prices are hidden; uncovered prices are verified. Existing appointment lifecycle changes go to reception.

The current booking slice remains single-service. Multi-service/common-doctor atomic booking, reception package conversion for existing appointments, Voice Path B and the scope-aware acceptance runner remain separate work packages. The old 8-tool W2 integrated runner is explicitly fail-closed and must not be dispatched.

## Safety

No Muse/Voice Transcribe provider call or spend, WhatsApp send, production appointment/financial operation, deployment, secret change, clinic activation, W3 or 600-case benchmark is authorized by the current candidate. Request a separate owner gate after offline acceptance and human review.
