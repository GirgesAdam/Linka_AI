# Linka Agent V3 — session handoff | 21 December 2026

## Latest resume point (21 Dec 2026, WP-AGENT-PERMISSIONS)

- **Owner decision:** Option C — layered Human-Takeover protection — approved. The owner has now explicitly authorized an independent review and merge decision for PR #397 only.
- **Main:** PR #396 (booking clock propagation) merged at `c2716c082046`; its CI and Vault Financial PostgreSQL checks passed.
- **PR #397:** `feat/v3-agent-permissions`, head `363b0d64ca93`, base `main` at `c2716c082046`. It remains Draft at this checkpoint; CI is green and independent review found no blocking defect. Recommendation: convert to Ready for Review and merge. PR #395 remains a separate Draft and is untouched.
- **Implemented:** Runtime ownership checks around model/retry/tool/reply boundaries; six V3 write paths protected at the backend boundary; conversation-first locking; monotonic ownership epochs; stale inbound/proposal rejection; rollback and suppression after ownership loss.
- **Verified on synchronized head:** CI run `50703087937` passed: Backend `3,810 passed, 69 skipped, 71 warnings`; Frontend passed; Python vulnerability audit passed; Read-only Attestation on PostgreSQL 17.6 passed. Vault Financial PostgreSQL 17.6 run `50703087950` passed. Additional isolated PostgreSQL 17.6 gates passed: billing 16/16, package/rescheduling 74/74, unified checkout 26/26, doctor-weekly/laser 31/31. The 24 new permission tests also passed locally on isolated PostgreSQL 18 before synchronization.
- **Scope:** 10 changed files; no schema migration or new dependency. No V2-specific runtime logic or activation path changed; the shared ownership transition timestamp helper now guarantees strictly increasing epochs.
- **Remaining limits:** an already-running atomic turn can hold the conversation lock until commit/rollback. The current runtime still accepts only isolated inbound provenance (`channel_connection_id is null`); real channel ingress and delayed external-provider evidence remain separately gated. These checks do not authorize live activation.
- **Next:** merge #397 after converting it from Draft, then update the main-branch status/handoff. Keep #395 untouched. No deployment, Muse/provider dispatch, pilot, clinic activation, or production activity is authorized.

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

## Historical next work (15 Dec 2026)

1. Open a new draft PR for the WP-13 branch against `fix/v3-pilot-package-approval-evidence`; do not merge it.
2. Run and inspect CI plus Vault PostgreSQL 17.6; fix failures in isolated commits.
3. Implement reception package conversion, multi-service/common-doctor booking, Voice Path B and acceptance-runner migration as separate reviewable packages.
4. Keep FakeModel/PostgreSQL/TestSink only until offline gates pass. No Muse or Voice Transcribe call or spend without a separate explicit owner authorization.

## Do not do

No additional PR merge, Railway/Vercel change, deployment, secret change, provider dispatch/spend, WhatsApp send, production appointment/financial transaction, clinic activation, W3 or 600-case benchmark without a separate explicit owner gate. The current explicit merge gate covers PR #397 only.


## Backend CI diagnosis and approved clock-propagation repair — 21 December 2026

- **Diagnostic branch:** `debug/backend-w1-failure-20261221`; PR #396 was merged into `main` at `c2716c082046` (merge commit). It was based on `40220d23` and remained separate from PR #395.
- **Evidence:** the original isolated W1 CI step reported 14 failed, 163 passed, 26 skipped. Temporary test-only logging captured 15 `slot_revalidation_failed` execution results; one later `proposal_not_approvable` was a follow-on after an earlier failed execution marked its proposal conflicted.
- **Root cause:** the integrated tests inject a fixed clock and request slots relative to it. The final write path lost that clock: `create_appointment_operation(..., now=...)` called `find_exact_slot(...)` without `now`; `find_exact_slot` called `calculate_availability` without `now`; availability then fell back to real `datetime.now(UTC)`. This made valid test dates appear to be in the past and surfaced as `slot_revalidation_failed`.
- **Approved repair implemented on this branch:** `find_exact_slot` now accepts optional `now` and passes it to `calculate_availability`. `create_appointment_operation` captures one normalized `occurred_at` and uses it for both exact-slot revalidation and the initial confirmation decision. The reschedule path also passes its already-normalized `now` through exact-slot revalidation. Callers without an injected clock retain the existing real-clock default.
- **Regression coverage:** `backend/tests/test_booking_timezone_fallback_regression.py` now uses a fixed 2020 clock and a slot two days later, deliberately historical relative to the real test-runner clock. Creation and rescheduling tests prove the injected clock reaches final exact-slot revalidation; the direct availability timezone test uses the same deterministic clock.
- **Preserved contracts:** no fixture-date workaround, no change to booking eligibility, no change to the last-allowed-start semantics, and no business-logic or billing changes.
- **Verification and gate:** PR #396 is merged; CI run `50692138141` and Vault Financial PostgreSQL run `50692138359` passed. This repair does not authorize a #397 merge, deployment, provider call, pilot, or production action.


## WP-AGENT-PERMISSIONS — implementation and revalidation | 21 December 2026

- **Decision:** the owner approved Option C (central Runtime guard plus backend write-boundary guards), retaining the existing turn transaction and requiring minimal changes.
- **Implementation:** Draft PR #397 on `feat/v3-agent-permissions`. Four implementation commits: `92d2cc9` (reproduction tests), `f562fc7` (monotonic ownership epoch and evidence binding), `021cdec` (Runtime/write guards and concurrency tests), and `bab8507` (documentation/status).
- **Protection:** Runtime checks around model calls, retries, tool dispatch/results and reply delivery; six write paths use conversation-first locking; stale inbound evidence and proposals are rejected; ownership loss suppresses the stale turn and rolls back staged writes.
- **Scope:** 10 changed files; no schema migration, new dependency, V2 change, provider call, pilot, deployment or production operation.
- **Local evidence before synchronization:** 24 permission tests passed on isolated PostgreSQL 18. The regression suite had 14 known booking-clock failures on the original base; the same selected suite with the three #396 clock-fix files in a disposable archive returned 233 passed and 2 skipped. These results are local evidence, not the final synchronized CI result.
- **Clock dependency:** PR #396 fixed injected-clock propagation through exact-slot revalidation and deterministic creation/rescheduling tests; it is merged to `main` at `c2716c0820460f03f0258e7f249b79fb7ef98390`.
- **Operational limitations:** reception can wait for a write transaction already holding the Conversation lock; the local 140 ms lock / 62 ms reception-wait sample is not a production latency guarantee. Real channel ingress must still provide trusted timestamp/provenance evidence before activation.
- **Current gate:** synchronize #397 with the updated `main`, inspect the merged diff, and rerun the permission and booking regressions plus GitHub CI. Keep #397 Draft pending review and separate owner approval for merge. No Muse, pilot, deployment, clinic activation, or production actions.
