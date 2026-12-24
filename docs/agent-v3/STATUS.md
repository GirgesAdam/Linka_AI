# Linka Agent V3 — status | 24 December 2026

## Customer scenarios — 24 Dec 2026

Run 51591461563: 8 of 8 passed the mechanical checks, with no critical failure. Read conversation by conversation, every booking, price and handoff is right, and three replies are weak (S02, S03, S08). The fix is #426.

Run 51606446523 (S09 to S16, S23 and S24): 9 of 10 passed, with no critical failure. By reading, seven are right, S11 is wrong and S09 and S10 are weak. The fix is #429. S17 to S22 replay offline and have had no Muse run. No scenario changed status until the owner has reviewed the conversations. SESSION_HANDOFF.md has the details.

## Second full 22-conversation run — 23 Dec 2026

Run 51386386814 on #421: 21 of 22 passed the mechanical checks and 21 are right by reading. No critical failure. P09 explained a doctor who does not do the service as a busy one. No scenario changed status until the owner has reviewed the conversations. SESSION_HANDOFF.md has the details.

## First full 22-conversation run — 23 Dec 2026

Run 51364255185: 19 of 22 passed the mechanical checks. Read conversation by conversation, 17 are right, and P13 showed a wrong price beside the right one. Every cause but the wording is in our code. The fix is #421. No scenario changed status until the owner has reviewed the conversations. SESSION_HANDOFF.md has the details.

## Second two-conversation run — 23 Dec 2026

Run 51342278311: P01 passed the mechanical checks. P06 went to reception because Muse wrote the clock object as text and our gateway refused it. The fix is in `claude/muse-nested-arguments`. No scenario changed status. SESSION_HANDOFF.md has the details.

## Two-conversation run — 23 Dec 2026

Run 51192097032: P01 and P06 went to reception because of our code, so Muse's understanding is still not measured. The fix is #415. No scenario changed status. SESSION_HANDOFF.md has the details.

## First pilot run — 23 Dec 2026

Run 51182944401: Muse answered all 22 first requests and our gateway refused every answer, so nothing was measured. The fix and a two-conversation first run are in `claude/muse-reply-parsing`. No scenario changed status. SESSION_HANDOFF.md has the details.

## Pilot authorization — 22 Dec 2026

The contract and the manifest approve the 22-conversation Muse text pilot. The protected workflow was rehearsed in CI from its own commands and environment with a stub in place of the provider. Production stays closed.

## Stated facts — 22 Dec 2026

#412 (merged at 49525053) lets the Agent state package offer prices, Pulse balances and appointment dates from verified results, so P04, P05 and P16 end in an answer. The two voice cases are left out of the pilot. Checked at 7bc423b6: CI 51170327220, Vault 51170327244, W1 382 passed and 2 skipped. No scenario changed status: the model's own understanding is still unverified. No provider call.

## WP-ACCEPTANCE — 22 Dec 2026

Evaluation tooling moved to the 13-tool contract in #411 (tools and docs only). No provider call or spend. Checked at eb8dadee: CI 51165186313, Vault 51165186258.

| Suite | Before (main f0c289d3) | Now |
|---|---|---|
| W1 integrated on PostgreSQL | 24 historical replay cases skipped | 361 passed, 2 skipped |
| Offline `tools/agent_v3_eval/tests` | 75 skipped | 120 passed, 0 skipped |
| Backend | 69 skipped | 3,832 passed, 69 skipped |

All 24 pilot cases replay with a scripted model. The register inventory did not change: 28 covered, 269 partial, 40 deferred, one obsolete. No case became a pass because of this work. The pilot was not authorized at that point.

## Independent devices — 22 Dec 2026

#402 merged at 39cd7d60. CI 51079091078 and Vault 51079090894 passed on main. T33 and MD-T02 are implemented and pinned under BL-A15. See SESSION_HANDOFF.md for counts.

## TEXT-03 — 22 Dec 2026

Merged to main at f0c289d3. Owner approved the plan for the 30 scenarios without coverage. Inventory after #404 to #410: 28 covered, 269 partial, 0 missing, 40 deferred, one obsolete. Partial means the scripted backend checks pass and the model's own understanding is unverified. No readiness or activation approval.

| PR | Scenarios | Checked at |
|---|---|---|
| #405 last attended branch | G-T24 to G-T28, H-T25 to H-T28 | fe33e7b |
| #406 external clinic authority | E-T12, E-T13, E-T14 | 14dd02c |
| #407 reminder replies and task closure | I18-T07, T09, T10, T33, T35, T54 | 6b28dc1 |
| #408 clinic text and doctor facts | T01, T14, E-T08, E-T09, E-T11, I18-T17 | e928dba |
| #409 existing limits | T29, G-T23, I15-T15, V3-SCOPE-20 | fc90e0d |
| #410 one WhatsApp send at a time | E-T22 | PR CI |

## Historical Batch 1 baseline (21 Dec 2026)

Base 50ff3d688a3c10bc027072fc26acfe2fa34b47c8 (#399). G0 verified, main CI 50722878096 and Vault 50722877954 passed. No open PRs at baseline. Continuity #374 closed unmerged.
WP-SCOPE and WP-13 (#390–392) reached main through #378 (329cdf0ab is an ancestor). Reception package assignment #393, multi-service #394, clock propagation #396, takeover #397, decision workflow #395 and handoff #398 are merged.
Owner authorized TEXT-01 and TEXT-02 only. Draft #400. Inventory test passed for 338 rows and 52+10 journey IDs. G1 inventory reconciled. T33 and MD-T02 are required and missing (owner decision B). On 22 Dec, draft #400 added trusted isolated confirmation for TEXT-02. The five unauthorized booking regressions now pass in isolation on PG18 and PG17.6 (a5c79832, CI 50954852208, Vault 50954852112). Stop at TEXT-02 for owner review. No readiness or activation approval. See SESSION_HANDOFF.md for current evidence and gates.

## Historical evidence (15 Dec, superseded where expectations changed)

## WP-13 acceptance evidence (local PostgreSQL 16, same steps as the CI W1 job)

| Suite | Result |
|---|---|
| `tools/agent_v3_eval/integrated/test_w1.py` | 47 passed, 0 skipped (was 30 passed, 17 skipped) |
| `tools/agent_v3_eval/integrated/test_wp13_behavior.py` (new) | 18 passed |
| Whole CI W1 step (integrated + runtime-disabled + availability + time resolution) | 156 passed, 26 skipped |
| `tools/agent_v3_eval/tests` (offline) | 160 ran, OK |
| Backend `pytest -q` | 3,638 passed, 0 failed |

Restored on the new contract: A8 (both seeded clinics), A9, A10 (rewritten: covered booking creates the appointment with **zero** package usage, even for an unpaid package), A11 (rewritten: device options without prices, price bound from the chosen device), A12 (Arabizi and English), B8–B17 including the staff takeover between approval and execution (B15) and the two-conversation race for one slot (B17), and the stale-approval test. `test_explicit_standalone_booking_preserves_eligible_package` was removed because the Agent no longer chooses the payment method (BL-A02).

New behavior tests: `confirm_attendance` (in window, outside window, another patient, cancelled, already confirmed, stale message ref), `create_support_request` (created once per message, human-owned), `get_request_status` (one customer only, no staff notes), `record_contact_preference` (marketing consent changes, WhatsApp opt-in does not and is rejected), `get_package_status` (no writes), one active task (old task paused, its proposal superseded and no longer executable), task TTL 48h, proposal TTL 24h, and BL-A13 including the decline path (other devices listed with prices; one remaining device offered directly; decline kept on the task).

Financial audit: every booking test compares row counts of `package_usages`, `pulse_usages`, `appointment_pulse_settlements`, `payment_transactions`, `payment_allocations`, `vault_ledger_entries`, `vault_transfers`, `vault_pending_payments`, `patient_packages` and `patient_pulse_packs` before and after. None changes.

Mutation check: reverting the BL-A13 code or its decline path, the 48h TTL, or letting consent write WhatsApp opt-in makes the matching tests fail.

## Review notes (15 Dec, Claude review of the stack; not an independent human review)

- **Fixed:** `quote_services` (since #391) and `find_availability` (since the BL-A13 decline flag) had input properties missing from `required`. MuseGateway sends tools with `strict: true`, which requires every property to be required, so a real Muse request would likely have been rejected. All fields are now required and nullable, and `test_every_tool_input_schema_is_valid_for_strict_function_calling` guards every tool.
- **Fixed:** the `device_options` claim from `quote_services` renders only for quotes of a single service.
- **Landing on `main` with the Agent off:** `agent_runtime_enabled()` always returns False; legacy and unauthorized V3 outbounds are cancelled at dispatch; Muse needs `approved_for_phase3` plus the protected `muse-eval` workflow on `main`; production media ingest passes no audio adapter, so behavior is unchanged. Migrations 0103/0104 only add new tables and run only through the manual protected migration workflow. Code that touches V3 tables either runs in the test facade only or checks the tables exist first, so a deploy before the migration is safe.

## Remaining skips on 15 Dec (the first and third items were closed in #411)

- 24 cases in `test_wp4_replay.py` replay the historical 8-tool W2 manifest. WP-ACCEPTANCE replaces them with the scope-reset 24-case manifest.
- 2 cases in `test_availability_blocks_postgres.py` cover a resource source that is out of scope (room occupancy / ad-hoc leave).
- Offline: diagnostic controls, supplemental and architecture-quality clock tests remain skipped until WP-ACCEPTANCE.

## WP-MULTI-SERVICE evidence (local PostgreSQL 16, CI W1 steps)

| Suite | Result |
|---|---|
| `tools/agent_v3_eval/integrated/test_multi_service.py` (new) | 21 passed |
| Whole CI W1 step | 177 passed, 26 skipped |
| `tools/agent_v3_eval/tests` (offline) | 161 ran, OK |

Covered: common-doctor success with three services on one Appointment (longest service as the Appointment service, two additional lines, no visit group), mixed package coverage (covered item shows no price and no amount due; package untouched), no common doctor → full handoff with no proposal or write, named doctor success, named doctor not eligible → ask without substitution, conflicting named doctors, stable selection and next common doctor when the first is busy, all common doctors busy → another time, duplicate and cross-category services, shared device success, no shared device → handoff, device choice required, BL-A13 package device across services, price drift on an additional line, coverage drift, slot loss, partial-write rollback (second line fails → no Appointment and no line), duplicate webhook and repeated execute, staff takeover, and the proposal binding the full service list. Mutation checks: dropping the all-services doctor filter fails 3 tests; removing the savepoint fails the rollback test.

## Deferred

Voice, the remaining TEXT work, production changes and activation remain deferred. The pilot is approved and waits for the owner to dispatch it.
