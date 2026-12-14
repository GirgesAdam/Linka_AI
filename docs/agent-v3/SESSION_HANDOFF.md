# Linka Agent V3 — session handoff | 14 December 2026

## Read first

1. OWNER_SCOPE_AMENDMENT_2026-12-14.md
2. BL_AMENDMENTS.md and DECISION_LOG.md
3. DELIVERY_PLAN.md and BUILD_WORK_PACKAGES.md
4. V3_TOOL_SURFACE_TARGET_13.json and V3_TOOL_CONTRACTS.md
5. traceability_scope_reset.csv and PHASE3_PILOT_MATRIX.md
6. STATUS.md and the live PR #390 page

## Owner-approved scope to preserve

- One Agent, Muse Ember 1.1 only; no sub-agents and no fallback model.
- Voice Path B: Muse Voice Transcribe → the same Muse Ember 1.1 runtime.
- Exactly 13 target tools; remove plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase and schedule_follow_up from the Agent surface.
- Reception owns all billing, package/Pulse assignment, entitlement usage, purchases, payments, refunds and reconciliation writes. Agent reads/explains verified facts only.
- Per-service pricing: covered owned package means hide standalone session price; uncovered means show verified price and ask whether the customer wants package-offer prices; unknown coverage is never asserted.
- Multi-service booking is one Appointment record with one common doctor eligible/available for all requested services. No common doctor means full handoff to reception; never split, create consecutive appointments or a visit group.
- Named doctor preference is respected only when valid for all requested services. Without a preference, backend chooses first common eligible/available doctor in stable deterministic order; no history/workload ranking.
- Agent can list appointments and confirm attendance only. Reschedule, cancel and existing-appointment service/doctor/device changes go to reception.
- Follow-ups are staff-owned; approved template reminders/confirmations remain.
- One active execution task per conversation.
- No room occupancy or ad-hoc doctor-leave scope; missing authoritative resource facts mean handoff.
- Last allowed start semantics and 24-hour configurable proposal TTL remain.

## Actual state

W2 remains a single-service/single-appointment vertical slice with eight handlers from the old 18-tool contract. Five target tools are not implemented, and existing handlers need amended behavior. The old 24-case W2 fixture and #388/#389 assumptions are stale for this scope. Do not dispatch.

The current traceability.csv and architecture_quality.py scorer still enforce the old 318-row/18-tool baseline. Use traceability_scope_reset.csv as the planning crosswalk; migrate the scorer and runner only in the WP-ACCEPTANCE implementation PR.

## Current authorized work

Review the completed documentation and target-plan alignment in PR #390 on branch docs/v3-owner-scope-amendment-2026-12-14. The next planned engineering package is WP-13, subject to separate implementation authorization. Its base is fix/v3-pilot-package-approval-evidence at 154a1700f14d50d5c8b0e95d0b22faf305aa78fd. Recheck the live PR head and CI after every documentation commit; do not rely on an earlier SHA copied into this handoff.

After #390 is reviewed and separately approved for merge, the next engineering package is WP-13 active contract/runtime realignment, followed by staff package conversion, full multi-service booking, voice Path B and acceptance/pilot migration. Do not merge #390 or any other PR without separate owner approval.

## Do not do

No active 18-tool JSON reduction by itself; no runtime code in this documentation-only step; no merge; no Railway/Vercel changes; no secret changes; no provider dispatch or spend; no WhatsApp send; no production appointment/financial transaction; no clinic activation; no W3; no 600-case benchmark. Ask for separate explicit owner authorization at each gate.
