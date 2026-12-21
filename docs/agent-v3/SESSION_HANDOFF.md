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

## WP-AGENT-PERMISSIONS · 21 December 2026

Owner approved layered guards, one turn transaction, conversation-first writes and a monotonic ownership timestamp subject to PostgreSQL verification. Base 40220d23 (#394), independent of draft #395 and clock repair #396. No provider, pilot, activation, merge or deployment. Local PostgreSQL 18 W1 baseline excluding pilot replay had 72 passes and 14 booking failures. New regression tests reproduced equal/regressing epochs and a late support call continuing into the next model step. Next verify epoch binding and write serialization.

PostgreSQL 18 round trips with repeated and regressing clocks and synthetic inbound/proposal binding passed with the ownership suites (23 passed, delayed-support test pending runtime guard). The isolated runner stamps the backend-generated message ID, patient and UTC epoch. No schema change required by these tests. External channel admission remains disabled.

Runtime now rechecks at model, tool and reply boundaries. Direct Gate writes serialize on the same Conversation row as reception. PostgreSQL lock-graph tests cover six entry points, both transaction orders, timeout rollback, sink cleanup and independent reads. A local FakeModel sample measured approximately 140 ms held / 62 ms reception wait on success and 125 ms / 62 ms on rollback, including test synchronization. These are observations, not latency limits. Next verify the full regression against the base and the separate #396 clock fix.
## WP-AGENT-PERMISSIONS � 21 December 2026

Owner approved layered protection in a single turn transaction, conversation-first writes and a monotonic ownership timestamp subject to PostgreSQL verification. Base 40220d23 (#394). Draft #395 supplies the decision workflow. No V2, migration, provider, pilot, deployment, merge or activation.

The isolated runner binds backend-generated inbound ID, patient and UTC ownership epoch at acceptance. Immutable proposal terms include that epoch. Runtime suppresses stale turns and rolls back staged effects. Six V3 write paths serialize on the same conversation as reception. A takeover request can wait for an already authorized write and subsequent model steps until commit or rollback.

Local PostgreSQL 18 with FakeModel and TestSink passed all 24 permission cases, including equal/regressing clocks, stale evidence, independent lock probes and rollback. A sample measured about 140 ms held / 62 ms reception wait on success and 125 ms / 62 ms on rollback, including test synchronization. These are observations, not latency limits.

At 021cdec the selected regression (excluding pilot replay) returned 219 passed, 2 skipped and the 14 booking failures reproduced on the base. A temporary archive with only appointment_creation.py, appointment_operations.py and booking.py from #396 (2758878e) returned 233 passed and 2 skipped. No clock fix included here. Next check live CI, then revalidate after the clock fix lands. Real channels still need trusted ingress evidence and delayed-provider approval handling before any activation.
