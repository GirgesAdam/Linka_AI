# Linka Agent V3 — status | 14 December 2026

## Current checkpoint

**Scope PR #390 merged** | **WP-13 PR #391 open as Draft; CI rerun in progress**

- PR #390 was merged into `fix/v3-pilot-package-approval-evidence` at `bc3c3dcc40e09568541ed352475d6e8561d67007`.
- WP-13 implementation branch: `feat/v3-wp13-13-tool-runtime-2026-12-14`.
- Latest implementation/test commit: `5b54e53d1f0f5bd17c3be55956881714bc7a0a37` (documentation status update follows).
- [PR #391](https://github.com/GirgesAdam/Linka_AI/pull/391) is open as Draft against `fix/v3-pilot-package-approval-evidence`.
- Initial CI caught three Ruff issues in new tests; they were fixed in commit `5b54e53d`. Fresh CI and Vault Financial PostgreSQL 17.6 checks are running on that head. The previous passing checks belonged to PR #390 and do not validate this implementation.

## Implemented in the WP-13 candidate

| Area | Candidate state |
|---|---|
| Tool contract | Active `V3_TOOL_CONTRACTS.json` contains exactly the 13 approved names. |
| Schema loader | Exact 13-name allow-list; unknown/removed tools rejected. |
| MuseGateway | Exposes exactly 13 tools; Muse Ember 1.1 remains the sole reasoning model. Provider authorization is pending, so calls remain blocked. |
| Registry | All 13 names have handlers and explicit risk tiers. |
| Package/Pulse | Read-only customer-scoped status/offers. Booking has no package/Pulse choice or usage write. |
| Price display | Covered service returns null standalone price; uncovered service returns verified price; availability output has all price fields stripped. Package offer prices are retrieved only after the customer asks. |
| Booking | Appointment/service record only; no package assignment, Pulse consumption, purchase, payment, refund or settlement. Stale coverage invalidates the proposal. |
| Appointment actions | List and attendance confirmation only; lifecycle changes route to reception. |
| Support and consent | Non-medical support creates a human-owned deduplicated CRM task; marketing consent is separate from WhatsApp opt-in. |
| Task state | New active task pauses other open execution tasks and supersedes their unapproved proposals. |
| Old W2 runner | Explicitly fail-closed against the 13-tool contract; old 8-tool manifest remains historical. |

## Not yet implemented

1. **Reception package conversion:** staff-only assignment of an already-owned package to an existing primary service or an additional-service line. This remains a required work package.
2. **Multi-service booking:** one Appointment with one common eligible/available doctor, atomic all-or-nothing execution. Until implemented, the current WP-13 handler hands the complete multi-service request to reception.
3. **Voice Path B:** Muse Voice Transcribe → the same Muse Ember 1.1 runtime.
4. **WP-ACCEPTANCE:** migrate the scorer, offline runner, graders and integration tests to the scope-aware 338-row crosswalk and new 24-case manifest.
5. **Fresh CI, focused test review and a draft WP-13 PR.**

## Pilot and authorization state

- `pilot_authorization.status = pending_owner_authorization`; approved tool list is empty.
- No Muse Ember 1.1 request, Voice Transcribe request or API spend has been made for this candidate.
- `wp4_scope_reset_pilot_24.json` is preparation-only and is not consumed by the historical runner.
- No WhatsApp send, production appointment/financial transaction, deployment, clinic activation, W3 or 600-case benchmark is authorized.

## Next steps

1. Finish documentation alignment and open the WP-13 draft PR against `fix/v3-pilot-package-approval-evidence`.
2. Run CI and Vault PostgreSQL 17.6; inspect every failure and fix the candidate before proceeding.
3. Complete reception package conversion, multi-service/common-doctor booking, Voice Path B and acceptance-runner migration in separate reviewable packages.
4. Only after offline acceptance and human review, request a separate explicit owner gate for Muse/Voice Transcribe dispatch and spend.
