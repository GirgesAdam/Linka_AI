# Linka Agent V3 — status | 21 December 2026

## Current checkpoint (21 Dec 2026)

- **Main:** `c2716c0820460f03f0258e7f249b79fb7ef98390`; PR #396 (booking clock propagation) is merged. CI run `50692138141` and Vault Financial PostgreSQL run `50692138359` passed.
- **WP-AGENT-PERMISSIONS:** PR #397, branch `feat/v3-agent-permissions`, head `363b0d64ca930a61d6814d5c4bdc26813c08d6a3`, base `main`. It remains Draft at this checkpoint. CI and Vault checks passed; independent review found no blocking defect and recommends merge. The owner explicitly authorized a merge decision for #397 only.
- **CI #50703087937:** Backend 3,810 passed, 69 skipped, 71 warnings; Frontend passed; Python vulnerability audit passed; Read-only Attestation PostgreSQL 17.6 passed.
- **Vault #50703087950:** PostgreSQL 17.6 passed. Additional isolated gates: billing 16/16; package/rescheduling 74/74; unified checkout 26/26; doctor-weekly/laser 31/31.
- **Implementation:** 24 new permission tests passed locally on isolated PostgreSQL 18 before synchronization. Six V3 write paths are guarded; no schema migration or dependency was added. No V2-specific runtime logic or activation path changed; the shared ownership transition timestamp helper now guarantees strictly increasing epochs.
- **PR #395:** Linka Decision Workflow remains Draft and independent; untouched.
- **Remaining gates:** real channel ingress must supply trusted timestamp/provenance evidence; delayed external-provider evidence remains unverified. An already-running atomic write can hold the Conversation lock until commit/rollback.
- **Next:** convert #397 to Ready for Review and merge it using a merge commit. No deployment, Muse/provider call, pilot, clinic activation, or production operation is authorized.

## Historical checkpoint (15 Dec 2026)

**WP-SCOPE complete (PR #390)** | **WP-13 runtime in Draft PR #391; WP-13 acceptance in a Draft PR stacked on #391**

- PR #390 was merged into `fix/v3-pilot-package-approval-evidence` at `bc3c3dcc40e09568541ed352475d6e8561d67007`. It is **not** on `main`.
- [PR #391](https://github.com/GirgesAdam/Linka_AI/pull/391) (Draft, `feat/v3-wp13-13-tool-runtime-2026-12-14`, head `692479e9`) implements the 13-tool runtime. CI run 49442647305 and Vault run 49442647303 passed on that head, but 17 core PostgreSQL booking-journey tests were skipped and the five new handlers had no database tests.
- [PR #392](https://github.com/GirgesAdam/Linka_AI/pull/392) (Draft, branch `claude/project-thread-kqmjd8`, base `feat/v3-wp13-13-tool-runtime-2026-12-14`) restores those tests on the 13-tool contract, adds behavior tests for the new handlers, and implements the 15 December owner decisions. Nothing is merged into `main`.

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

## Remaining skips (documented, not booking-journey)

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

## Not yet implemented

1. **WP-RECEPTION-PACKAGE:** staff-only assignment of an owned package to an existing primary service or additional-service line.
2. **WP-MULTI-SERVICE:** implemented in a Draft PR stacked on the V3 stack (see the WP-MULTI-SERVICE section below). Owner review pending.
3. **WP-AGENT-PERMISSIONS:** handoff-without-write tests for lifecycle changes and more takeover races (B15 is the first).
4. **WP-VOICE:** Voice Transcribe → the same Ember 1.1 runtime.
5. **WP-ACCEPTANCE:** scorer, runner and graders on the 338-row crosswalk and the new 24-case manifest.

## Pilot and authorization state

- `pilot_authorization.status = pending_owner_authorization`; approved tool list is empty. No Muse or Voice Transcribe request has been made on the 13-tool runtime.
- `META_MODEL_API_KEY` stays on Railway production by owner decision (15 Dec). The runtime is disabled and the clinic allow-list is empty.
- Pilot spend: default $1.00, hard cap $4.50 per run. Each paid run still needs separate explicit owner approval.
- No merge, deployment, WhatsApp send, real appointment or financial transaction, clinic activation, W3 or 600-case benchmark is authorized.

## Next steps

1. Owner review of the WP-13 acceptance PR, then of #391 with it.
2. WP-RECEPTION-PACKAGE (can start from `main` in parallel if the owner prefers; see master plan section 9).
3. Owner review of WP-MULTI-SERVICE, then WP-AGENT-PERMISSIONS, WP-VOICE, WP-ACCEPTANCE and the separately approved pilot.
