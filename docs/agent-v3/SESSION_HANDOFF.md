# Linka Agent V3 — session handoff | 22 December 2026

## Latest resume point — 22 Dec 2026

- Owner authorized MD-01–06 only on codex/multi-device-v3 from b6854e0a (#400 merged). BL-A15 governs primary-only occupancy. No secondary reservations, migration, frozen V2 changes or edits to #349 worktree (17 local files). No TEXT-03, dispatch, expenditure, merge or deployment.
- Draft #402 head 618e33d8 (MD-02–04 reception and BL-A15) passed all five checks. Main 529cd092 added README only. Prior #400 post-merge CI 50958839359 and Vault 50958839369 passed.
- MD-05 implemented locally. MD-06 local PG18 W1 238 passed, 26 skipped, six warnings. Package 86 and checkout 26 passed including concurrent independent-device retries. Offline 162 including 75 skips. Frontend 78 unit tests, 15 focused checks, 10 Chrome iterations, lint, typecheck, Ruff and diff checks passed. Both disposable clusters stopped. Self-review only.
- T33/MD-T02 pass locally but remain partial pending exact-head verification. MD-T07 partial because constraint 0095 requires laser category iff device required. Mixed categories hand off without writes.
- Blocked before git commit by repeated automatic approval timeouts, including after explicit owner retry permission. Sixteen tracked files remain local. Check working tree and remote again. Commit and push only MD changes to #402 when permitted, verify PG17.6 CI and Vault on that SHA, pin traceability and record evidence. Do not infer success from the earlier checks.

## Prior Batch 1 evidence

- Draft #400, codex/text-batch1 from 50ff3d68. Main 2e7ab80a (#401 instructions only). Latest owner amendment in DECISION_LOG.md. TEXT-02 only, no migration or live integration. No TEXT-03, Voice, provider dispatch, production changes, activation or merge.
- Before fix, draft 9aa32871 CI 50837846196 W1 reproduced five unauthorized bookings. 2f831773 added deterministic display-bound confirmation through Gate. Additional late-arrival regression exposed a stale timestamp gap. The follow-up binds persisted inbound history and deduplicates external event IDs at synthetic acceptance.
- PG18 local W1 223 passed, 26 skipped (24 historical W2, two unavailable resource checks), six deprecation warnings. Offline 162 tests including 75 skips. Ruff and migration round trip passed. No schema changes. Self-review only.
- Verified implementation a5c7983287295ef2c0ef903872db803f59cf77bc. CI 50954852208 on PG17.6 W1 223 passed, 26 skipped, six warnings. Billing 16, package 74, checkout 26 and doctor scheduling 31 passed without skips. Backend 3,810 passed, 69 skipped, 71 warnings. Vault 50954852112 passed including missing configuration. Check #400 for the final evidence-only revision.
- Stop at TEXT-02 for owner review. The isolated confirmation regressions pass. No live-channel result or general Text Readiness approval is implied.
- Preserve valid task selections across questions. Never reuse a button after intervening customer input. T33 and MD-T02 remain mandatory readiness blockers outside Batch 1. Do not touch #349.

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
- Multi-service booking is one Appointment with one common eligible/available doctor (implemented in WP-MULTI-SERVICE). With no common doctor or common category, hand off the entire request; never split or create a partial Agent booking.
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
