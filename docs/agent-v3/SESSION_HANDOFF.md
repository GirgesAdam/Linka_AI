# Linka Agent V3 — session handoff | 21 December 2026

## Latest resume point — 22 Dec 2026

- Draft #400 at 9aa32871 from 50ff3d68, main 2e7ab80a (#401, instructions only). CI 50837846196 W1 5 failed, 204 passed, 26 skipped. Vault 50837846215 passed.
- Owner approved isolated Option A implementation for TEXT-02 only. Use existing display/message IDs and execution transaction, no migration or live channel changes. Deterministic click must use existing Gate without model interpretation. Any migration or live change requires separate approval.
- Local PG18 migration round trip passed. Before fix, five nonapprovals and three typed approvals reproduced unauthorized execution. Isolated guard and deterministic click implemented. PG18 W1 221 passed, 26 skipped, 6 warnings. Offline 162 including 75 skips. Ruff clean. Exact-head CI and Vault pending. Self-review only. Retire on every intervening customer message except the valid click, preserve task and answer questions, redisplay only on renewed intent. Test stale clicks, concurrency and rollback. Preserve T33/MD-T02 as mandatory blockers outside Batch 1. No TEXT-03, merge, dispatch, deployment or activation.

## Earlier evidence — 21 Dec 2026

- Owner approved TEXT-01 and TEXT-02 only. Draft #400 on codex/text-batch1 from 50ff3d68 (#399). No merge, activation, provider calls or Voice. Self-review only.
- 338 dispositions, 52 journeys and 10 supplemental links validated. Owner decision B recorded in DECISION_LOG.md. T33 and MD-T02 are mandatory missing capabilities, not handoff passes. G1 inventory verified separately from readiness. Do not touch #349 worktree. Keep covered-price exception.
- G2 blocked. CI 50836125521 at 5cd4d423 reproduced five unauthorized bookings, Vault 50836125639 passed. PG18 locally after adding five-item and cross-clinic cases: 204 passed, 26 skipped, same five failed. Offline 162 tests including 75 skips. PG18 package/checkout 127 and billing 16 passed separately. Local PG18 general backend at 5cd4d423 passed 3,638 with 241 skips. Doctor scheduling passed 31 separately. See #400 for final revision checks and remaining PG17 gaps.
- Repeat suite and check same-SHA CI and Vault after fixes.

## Read first

1. `OWNER_SCOPE_AMENDMENT_2026-12-14.md`
2. `BL_AMENDMENTS.md` and `DECISION_LOG.md`
3. `DELIVERY_PLAN.md` and `BUILD_WORK_PACKAGES.md`
4. `V3_TOOL_CONTRACTS.json`, `V3_TOOL_CONTRACTS.md` and `V3_TOOL_SURFACE_TARGET_13.json`
5. `traceability_scope_reset.csv` and `PHASE3_PILOT_MATRIX.md`
6. `STATUS.md` and live main/PR state

## Owner-approved scope to preserve

- One Agent, Muse Ember 1.1 only; no sub-agents and no fallback model.
- Voice Path B: Muse Voice Transcribe → the same Muse Ember 1.1 runtime.
- Exactly 13 Agent tools. Removed: `plan_reschedule`, `plan_service_change`, `plan_cancellation`, `plan_package_purchase`, `schedule_follow_up`.
- Reception owns all package/Pulse assignment, entitlement usage, purchases, payments, refunds, settlement and reconciliation writes.
- Covered service: hide standalone session price and tell the customer reception will deduct/apply the package session at the visit. Uncovered service: show verified standalone price and ask whether the customer wants package-offer prices. Unknown coverage is never asserted.
- Multi-service booking is one Appointment with one common eligible/available doctor (implemented in WP-MULTI-SERVICE). With no common doctor, shared device or common category, hand off the entire request; never split or create a partial Agent booking.
- Named doctor preference is respected only when valid for all requested services. Without a preference, backend chooses first common eligible/available doctor in stable order; no history/workload ranking.
- Agent can list appointments and confirm attendance only. Existing-appointment lifecycle changes go to reception.
- Follow-ups are staff-owned; approved template reminders/confirmations remain.
- Non-medical support creates a human-owned CRM task. Marketing consent never changes WhatsApp channel opt-in.
- One active execution task per conversation.
- Last-allowed-start closing semantics and 24-hour configurable proposal TTL remain. Booking task TTL is 48 hours (BL-A14).
- If the eligible package is tied to one device, offer only that device first (BL-A13). On a decline, list the other devices with prices.

## Important implementation boundaries

- Active contract and schema loader now require exactly 13 names.
- MuseGateway exposes 13 tools but `pilot_authorization` remains pending and blocks provider dispatch.
- Package/Pulse reads are read-only. Booking creates appointment/service rows only; it does not assign a package, consume Pulse, buy a package or record financial transactions.
- Multi-service booking writes one Appointment plus additional service lines atomically; it never writes package, Pulse or financial rows.
- The old W2 integrated runner and `wp4_integrated_pilot_24.json` are historical 8-tool artifacts. The runner now fails closed against the new contract.
- The new `wp4_scope_reset_pilot_24.json` is preparation-only. WP-ACCEPTANCE must migrate the runner, graders and tests before it can run.

## Do not do

No additional PR merge, Railway/Vercel change, deployment, secret change, provider dispatch/spend, WhatsApp send, production appointment/financial transaction, clinic activation, W3 or 600-case benchmark without a separate explicit owner gate.
