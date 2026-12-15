# Linka Agent V3 — status | 15 December 2026

## Current checkpoint

**WP-SCOPE complete (PR #390)** | **WP-13 runtime in Draft PR #391; WP-13 acceptance in a Draft PR stacked on #391**

- PR #390 was merged into `fix/v3-pilot-package-approval-evidence` at `bc3c3dcc40e09568541ed352475d6e8561d67007`. It is **not** on `main`.
- [PR #391](https://github.com/GirgesAdam/Linka_AI/pull/391) (Draft, `feat/v3-wp13-13-tool-runtime-2026-12-14`, head `692479e9`) implements the 13-tool runtime. CI run 49442647305 and Vault run 49442647303 passed on that head, but 17 core PostgreSQL booking-journey tests were skipped and the five new handlers had no database tests.
- The WP-13 acceptance PR (branch `claude/project-thread-kqmjd8`, base `feat/v3-wp13-13-tool-runtime-2026-12-14`) restores those tests on the 13-tool contract, adds behavior tests for the new handlers, and implements the 15 December owner decisions. Nothing is merged into `main`.

## WP-13 acceptance evidence (local PostgreSQL 16, same steps as the CI W1 job)

| Suite | Result |
|---|---|
| `tools/agent_v3_eval/integrated/test_w1.py` | 47 passed, 0 skipped (was 30 passed, 17 skipped) |
| `tools/agent_v3_eval/integrated/test_wp13_behavior.py` (new) | 16 passed |
| Whole CI W1 step (integrated + runtime-disabled + availability + time resolution) | 154 passed, 26 skipped |
| `tools/agent_v3_eval/tests` (offline) | 160 ran, OK |
| Backend `pytest -q` | 3,638 passed, 0 failed |

Restored on the new contract: A8 (both seeded clinics), A9, A10 (rewritten: covered booking creates the appointment with **zero** package usage, even for an unpaid package), A11 (rewritten: device options without prices, price bound from the chosen device), A12 (Arabizi and English), B8–B17 including the staff takeover between approval and execution (B15) and the two-conversation race for one slot (B17), and the stale-approval test. `test_explicit_standalone_booking_preserves_eligible_package` was removed because the Agent no longer chooses the payment method (BL-A02).

New behavior tests: `confirm_attendance` (in window, outside window, another patient, cancelled, already confirmed, stale message ref), `create_support_request` (created once per message, human-owned), `get_request_status` (one customer only, no staff notes), `record_contact_preference` (marketing consent changes, WhatsApp opt-in does not and is rejected), `get_package_status` (no writes), one active task (old task paused, its proposal superseded and no longer executable), task TTL 48h, proposal TTL 24h, and BL-A13.

Financial audit: every booking test compares row counts of `package_usages`, `pulse_usages`, `appointment_pulse_settlements`, `payment_transactions`, `payment_allocations`, `vault_ledger_entries`, `vault_transfers`, `vault_pending_payments`, `patient_packages` and `patient_pulse_packs` before and after. None changes.

Mutation check: reverting the BL-A13 code, the 48h TTL, or letting consent write WhatsApp opt-in makes the matching tests fail.

## Remaining skips (documented, not booking-journey)

- 24 cases in `test_wp4_replay.py` replay the historical 8-tool W2 manifest. WP-ACCEPTANCE replaces them with the scope-reset 24-case manifest.
- 2 cases in `test_availability_blocks_postgres.py` cover a resource source that is out of scope (room occupancy / ad-hoc leave).
- Offline: diagnostic controls, supplemental and architecture-quality clock tests remain skipped until WP-ACCEPTANCE.

## Not yet implemented

1. **WP-RECEPTION-PACKAGE:** staff-only assignment of an owned package to an existing primary service or additional-service line.
2. **WP-MULTI-SERVICE:** one Appointment with one common doctor; until then the whole multi-service request is handed to reception.
3. **WP-AGENT-PERMISSIONS:** handoff-without-write tests for lifecycle changes and more takeover races (B15 is the first).
4. **WP-VOICE:** Voice Transcribe → the same Ember 1.1 runtime.
5. **WP-ACCEPTANCE:** scorer, runner and graders on the 338-row crosswalk and the new 24-case manifest.
6. Known gap: after a customer declines the package device without naming another, the Agent lists devices through `search_clinic_knowledge` and quotes each by `device_ref`. There is no single "all devices with prices" call yet.

## Pilot and authorization state

- `pilot_authorization.status = pending_owner_authorization`; approved tool list is empty. No Muse or Voice Transcribe request has been made on the 13-tool runtime.
- `META_MODEL_API_KEY` stays on Railway production by owner decision (15 Dec). The runtime is disabled and the clinic allow-list is empty.
- Pilot spend: default $1.00, hard cap $4.50 per run. Each paid run still needs separate explicit owner approval.
- No merge, deployment, WhatsApp send, real appointment or financial transaction, clinic activation, W3 or 600-case benchmark is authorized.

## Next steps

1. Owner review of the WP-13 acceptance PR, then of #391 with it.
2. WP-RECEPTION-PACKAGE (can start from `main` in parallel if the owner prefers; see master plan section 9).
3. WP-MULTI-SERVICE, WP-AGENT-PERMISSIONS, WP-VOICE, WP-ACCEPTANCE, then the separately approved pilot.
