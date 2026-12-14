# Linka Agent V3 — documentation hub

**Current authority:** owner-approved scope reset dated 14 December 2026.  
**Current work:** documentation and target-plan alignment in draft PR #390. No merge, provider dispatch, spend, deployment, clinic activation or W3 authorization.

## Start here

1. [Owner scope amendment](OWNER_SCOPE_AMENDMENT_2026-12-14.md) — controlling product decisions.
2. [BL amendments](BL_AMENDMENTS.md) and [decision log](DECISION_LOG.md) — dated owner overrides and decision history.
3. [Architecture specification](ARCHITECTURE_SPECIFICATION.md) — current architecture and 13-tool target.
4. [Delivery plan](DELIVERY_PLAN.md) and [build work packages](BUILD_WORK_PACKAGES.md) — implementation sequence and exit criteria.
5. [Acceptance plan](ACCEPTANCE_PLAN.md) — evidence requirements and release gates.
6. [Session handoff](SESSION_HANDOFF.md) and [status](STATUS.md) — actual repository state and next authorized work.

## Canonical planning artifacts

| File | Purpose |
|---|---|
| OWNER_SCOPE_AMENDMENT_2026-12-14.md | Controlling BL-A02–BL-A12 scope decisions and reception package-assignment gap. |
| V3_TOOL_SURFACE_TARGET_13.json | Planning-only target inventory of the 13 Agent tools. Not loaded by runtime. |
| V3_TOOL_CONTRACTS.md | Contract changes required for the 13-tool implementation. |
| V3_TOOL_CONTRACTS.json | Historical 18-tool runtime-loaded draft. Do not reduce it outside the WP-13 implementation PR. |
| traceability_scope_reset.csv | 318 source acceptance rows classified under the amended Agent/staff/template scope, plus new scope cases. |
| traceability.csv | Original 318-row baseline retained for the current historical scorer; not the revised Agent-only denominator. |
| PHASE3_PILOT_MATRIX.md | Revised 24-case synthetic pilot target for the 13-tool scope. |
| tools/agent_v3_eval/fixtures/wp4_scope_reset_pilot_24.json | Preparation-only 24-case target manifest; not yet consumed by the current runner. |
| tools/agent_v3_eval/fixtures/wp4_integrated_pilot_24.json | Old 8-tool W2 fixture. Keep for historical offline tests; do not dispatch. |
| PHASE3_CONTRACT_REVIEW.md / W2_CONTRACT_REVIEW.md | Historical reviews of the earlier contract/runtime. Superseded for the amended scope. |
| SOURCE_DOCUMENT_REVIEW.md | Source-document findings and dated owner-scope reconciliation. |

## Approved product boundaries

- One Agent, Muse Ember 1.1 only; Voice Transcribe → the same Ember runtime for voice notes.
- Exactly 13 target Agent tools. No sub-agents or fallback model.
- Reception owns billing, package/Pulse assignment and all entitlement/financial writes.
- The Agent reports verified package coverage and read-only package/Pulse facts only.
- Covered service: hide standalone price. Uncovered service: show verified price and ask whether package-offer prices are wanted.
- Multi-service booking: one Appointment, one common eligible/available doctor. No common doctor means full handoff; never split or create consecutive appointments.
- Doctor choice is stable deterministic first eligible/available; no history/workload ranking.
- Agent can list appointments and confirm attendance only; lifecycle changes are reception-owned.
- Proactive follow-ups are staff-owned; approved template reminders/confirmations remain.
- One active execution task per conversation.
- No room occupancy or ad-hoc doctor-leave scope without authoritative sources; hand off when facts are unavailable.

## Actual implementation versus target

The current W2 runtime implements eight handlers from the old 18-tool contract. Five target tools remain to be implemented, and existing handlers require behavior changes. W2 is single-service and does not implement the final package, multi-service or lifecycle boundaries.

The current 24-case W2 fixture and #388/#389 pilot assumptions reflect the old package auto-use behavior and must not be dispatched. No integrated Muse pilot has been run on the amended 13-tool runtime. Historical Muse smoke and compatibility evidence remain historical only.

## Delivery gates

1. Complete WP-SCOPE documentation/target alignment in #390.
2. Implement WP-13 and staff/multi-service/voice work packages with isolated tests.
3. Reconcile acceptance and pilot artifacts to one exact candidate SHA.
4. Obtain separate owner authorization for any Muse/Voice Transcribe dispatch and spend.
5. Owner reviews report/transcripts and separately gives or withholds Go for W3.
6. Merge, deploy, clinic activation, 600-case benchmark and V2 removal remain separate decisions.
