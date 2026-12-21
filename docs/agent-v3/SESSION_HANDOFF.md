# Linka Agent V3 — session handoff | 15 December 2026

## Latest resume point (15 Dec 2026, WP-MULTI-SERVICE)

- **Owner decisions:** BL-A05/BL-A06/BL-A12 (one Appointment, one common doctor, full handoff otherwise), BL-A13, OD-17, BL-A14. No new owner decision was taken in this package.
- **Base:** top of the V3 stack at `ac17cc56` (#381–#392 merged; #381 merged into `feat/agent-v3-time-availability-v0.3.0`). Work branch `claude/project-thread-ikoz2q`, Draft PR targets #380's branch. Merge order: #380 → #378 → this PR (retarget to `main` once #378 lands).
- **Done:** `plan_booking` accepts up to five services; common doctor in stable order; named doctor respected only when valid for all; shared laser device; longest service is the Appointment service, the others are additional lines; atomic execution in one savepoint; per-service price/coverage in the proposal; prompt `v3.1-multi-service-common-doctor`.
- **Verified locally:** `test_multi_service.py` 21/21; CI W1 step 177 passed, 26 skipped; offline 161 OK. CI on the PR head must confirm.
- **Unverified:** real Muse behavior on multi-service; WP-ACCEPTANCE manifest rows for multi-service.
- **Review points:** shared-device constraint (MS-14 vs current additional-line write), cross-category handoff (BL-A12 forbids visit groups). See BUILD_WORK_PACKAGES.md.
- **Next:** owner review; then WP-AGENT-PERMISSIONS.
- **Approvals needed:** any merge, deploy, provider call or spend.

## Read first

1. `OWNER_SCOPE_AMENDMENT_2026-12-14.md`
2. `BL_AMENDMENTS.md` and `DECISION_LOG.md`
3. `DELIVERY_PLAN.md` and `BUILD_WORK_PACKAGES.md`
4. `V3_TOOL_CONTRACTS.json`, `V3_TOOL_CONTRACTS.md` and `V3_TOOL_SURFACE_TARGET_13.json`
5. `traceability_scope_reset.csv` and `PHASE3_PILOT_MATRIX.md`
6. `STATUS.md` and the live WP-13 branch/PR state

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

## Repository state

- Scope/plan PR #390 is merged into `fix/v3-pilot-package-approval-evidence` at `bc3c3dcc40e09568541ed352475d6e8561d67007`.
- WP-13 branch: `feat/v3-wp13-13-tool-runtime-2026-12-14`.
- Candidate commits: contract/gateway/schema loader, production registry/reply/task state, and focused 13-tool tests. Check the live branch head; it will advance with documentation and CI fixes.
- WP-13 draft PR #391 is open against `fix/v3-pilot-package-approval-evidence`.
- The first CI run found three Ruff issues in new tests; they were fixed in commit `5b54e53d`. Fresh CI and Vault Financial PostgreSQL 17.6 are running. The previous passing CI belonged to PR #390 and is not WP-13 evidence.

## Important implementation boundaries

- Active contract and schema loader now require exactly 13 names.
- MuseGateway exposes 13 tools but `pilot_authorization` remains pending and blocks provider dispatch.
- Package/Pulse reads are read-only. Booking creates appointment/service rows only; it does not assign a package, consume Pulse, buy a package or record financial transactions.
- Multi-service booking writes one Appointment plus additional service lines atomically; it never writes package, Pulse or financial rows.
- The old W2 integrated runner and `wp4_integrated_pilot_24.json` are historical 8-tool artifacts. The runner now fails closed against the new contract.
- The new `wp4_scope_reset_pilot_24.json` is preparation-only. WP-ACCEPTANCE must migrate the runner, graders and tests before it can run.
- Reception package conversion for an existing primary service and an existing additional-service line is required but not yet implemented.

## Next work

1. Open a new draft PR for the WP-13 branch against `fix/v3-pilot-package-approval-evidence`; do not merge it.
2. Run and inspect CI plus Vault PostgreSQL 17.6; fix failures in isolated commits.
3. Implement reception package conversion, multi-service/common-doctor booking, Voice Path B and acceptance-runner migration as separate reviewable packages.
4. Keep FakeModel/PostgreSQL/TestSink only until offline gates pass. No Muse or Voice Transcribe call or spend without a separate explicit owner authorization.

## Do not do

No merge, Railway/Vercel change, deployment, secret change, provider dispatch/spend, WhatsApp send, production appointment/financial transaction, clinic activation, W3 or 600-case benchmark without a separate explicit owner gate.


## Backend CI diagnosis and approved clock-propagation repair — 21 December 2026

- **Diagnostic branch:** `debug/backend-w1-failure-20261221`; **draft PR:** #396. Based on `main` at `40220d23`, separate from PR #395.
- **Evidence:** the original isolated W1 CI step reported 14 failed, 163 passed, 26 skipped. Temporary test-only logging captured 15 `slot_revalidation_failed` execution results; one later `proposal_not_approvable` was a follow-on after an earlier failed execution marked its proposal conflicted.
- **Root cause:** the integrated tests inject a fixed clock and request slots relative to it. The final write path lost that clock: `create_appointment_operation(..., now=...)` called `find_exact_slot(...)` without `now`; `find_exact_slot` called `calculate_availability` without `now`; availability then fell back to real `datetime.now(UTC)`. This made valid test dates appear to be in the past and surfaced as `slot_revalidation_failed`.
- **Approved repair implemented on this branch:** `find_exact_slot` now accepts optional `now` and passes it to `calculate_availability`. `create_appointment_operation` captures one normalized `occurred_at` and uses it for both exact-slot revalidation and the initial confirmation decision. The reschedule path also passes its already-normalized `now` through exact-slot revalidation. Callers without an injected clock retain the existing real-clock default.
- **Regression coverage:** `backend/tests/test_booking_timezone_fallback_regression.py` now uses a fixed 2020 clock and a slot two days later, deliberately historical relative to the real test-runner clock. Creation and rescheduling tests prove the injected clock reaches final exact-slot revalidation; the direct availability timezone test uses the same deterministic clock.
- **Preserved contracts:** no fixture-date workaround, no change to booking eligibility, no change to the last-allowed-start semantics, and no business-logic or billing changes.
- **Gate:** implementation and regression tests are on the isolated diagnostic branch only. Await CI verification and owner review. Do not merge, deploy, invoke providers, or touch production.
