# Pre-pilot checkpoint | 14 December 2026

#379 merged into main at 96c8d83deb19454c15284afe9a62a5c50ceefc27. Both Railway services skipped it. Propagate main through the stack using merge commits and check each new head. #366 and #374 closed with branches retained. Preserve the package entitlement review from #386 pending owner decision. No live dispatch or W3 approval.

PR #368 merged as documentation only on 13 December 2026 at 915722c782afb4b232e58d16ba1870a52b84a1fb. All five checks passed on eedd25dfea83c55b6ebbaba828eb7ad24bcd5eb5. Architecture approval was separate.

## Prior history

# Linka Agent V3 — SESSION HANDOFF

**Last updated:** 14 December 2026  
**Repository:** GirgesAdam/Linka_AI  
**Timezone for timestamps:** UTC+02:00

## Resume rule

Always read this file and the root AGENTS.md, compare with live GitHub PR heads/checks, and resume the first unfinished authorized work package. Follow the AGENTS.md checkpoint rule: update the active handoff after each material decision, discovery, implementation or verification, before changing phases or pausing, and at least every five user turns. Do not infer that a Draft PR is merged or that green FakeModel tests are Muse acceptance.

## Verified repository baseline

- Main: `37e1a1105d1e629188ca058da38344035d1e2419`.
- PR #379 documentation branch: `docs/v3-delivery-plan-review`, based on main. Main already matched the base, so no rebase was required.
- W1 PR #381: open Draft, base #380 head `2c1e00f8495bc02bd88cd62a9fde030843dca711`, head `90ec7d7c78b0d75a8c9ab53b128fc44b1b1907c2`. CI [49200255812](https://github.com/GirgesAdam/Linka_AI/actions/runs/49200255812) and Vault [49200255825](https://github.com/GirgesAdam/Linka_AI/actions/runs/49200255825) passed.
- W2 PR #382: open Draft, base #381 head `90ec7d7c78b0d75a8c9ab53b128fc44b1b1907c2`, head `246c5e92174504095a6000b00a85d0bb75583db1`. CI [49215890756](https://github.com/GirgesAdam/Linka_AI/actions/runs/49215890756) and Vault [49215890759](https://github.com/GirgesAdam/Linka_AI/actions/runs/49215890759) passed.
- PRs #380, #381 and #382 remain stacked Drafts. Do not merge, close or retarget them before the W5 gate and owner approval.
- #366 remains open Draft with CI failure on its stale head; #371 remains open and not Draft; #374 remains open Draft; #378 remains open Draft. See STATUS.md for live SHAs and checks.

## Actual implementation state — 14 December 2026

- W1 (#381) combines the S0 runtime foundation and S1 read/planning subset.
- W2 (#382) delivers part of S2: single-service/single-appointment plan_booking, immutable proposal and display evidence, approval-bound execute_proposal, appointment creation, idempotency and campaign attribution.
- W1/W2 acceptance A1–A12 and B1–B17 pass on isolated PostgreSQL using FakeModel and TestSink only. They do not establish real Muse tool selection, arguments or reply quality.
- The approved architecture required integrated Muse evaluation before Phase 4. That pilot did not run before W1/W2 were built. This is a **gate deviation**, not a pass.
- MuseGateway remains a stub; no real Muse model has driven the W2 runtime. Historical live evidence remains the [ten-conversation smoke report](MUSE_SMOKE_49144832139.md) (6/10 strict traces).
- Runtime-supported handlers are 8/18: get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, plan_booking, execute_proposal and handoff_to_reception.
- Not yet implemented in the W2 runtime: get_package_status, get_request_status, booking notifications, visit_planning for consecutive appointments and full doctor_selection ranking. Package eligibility/coverage is checked inside booking planning, but get_package_status is not exposed; W2 rejects multi-service plans.

## Work-package order and current gate

1. **WP1 — documentation realignment: COMPLETE in PR #379.** DELIVERY_PLAN, STATUS, ACCEPTANCE_PLAN, README, build-package scope, BL_AMENDMENTS and this handoff record actual state and the missed gate. The separate controlled text diagnostics / 160-trial stage is replaced with one integrated Muse pilot on the W2 runtime; P01/P04/P12/P14 are paired controls inside that pilot. Structural checks passed (18 tools, 318 unique IDs, relative links and Markdown table widths). CI 49284151049 and Vault 49284151094 passed on head b7571b52; the handoff/status refresh triggers the final WP1 CI rerun.
2. **WP2 — permanent dispatch safeguard:** branch `feat/v3-s0-dispatch-safeguard` from the current W2 head `246c5e92174504095a6000b00a85d0bb75583db1`. Rebuild only the unique safeguard from #366. Four test groups: always block V1/V2 conversational replies including queued messages across mode changes; allow valid V3 provenance when enabled/allow-listed in isolation; preserve staff replies; preserve automation templates and attendance confirmation. PostgreSQL and full backend suite. Do not close #366; provide a closure-comment draft for owner review.
3. **WP3 — fake audio ingress:** branch `feat/v3-s0-audio-seam`, stacked after WP2. Fake direct-audio and transcription adapters only; auditable transcript through the normal text authorization path; raw audio never logged; failed/ambiguous transcription handoff; audio+image preserves reliable text and refers attachment without claiming understanding. No live provider and no path selection.
4. **WP4 — prepare, do not run:** branch `feat/v3-integrated-muse-pilot`, stacked after WP3. Implement real MuseGateway and a workflow_dispatch-only integrated pilot workflow on main with protected environment, isolated disposable PostgreSQL, seeded synthetic clinics, TestSink, worst-case spend reservation/settlement and USD 1.00 default ceiling (configurable, never above USD 4.50). Build 24–30 multi-turn supported-path conversations. Offline proof uses FakeModel replay and fake spend meter. **Do not dispatch.** Stop for owner approval of environment reviewer, workflow PR merge, spend ceiling and one dispatch.
5. **WP5 — stack hygiene:** correct #382 body; update traceability to evidence_fake_model without any passed status; recommend whether to close #371 and #374 without doing so; write the merge/rollback/Railway-check plan. No merge.

**No W3/S3 until WP2 and WP3 are complete, WP4 pilot has been explicitly authorized and run, the owner reviews its report, and the owner gives Go.** The corrective pilot does not erase the historical gate deviation.

## Business Logic amendment

BL-A01 (14 December 2026): branch and doctor closing times are the last allowed appointment start; a session may finish after closing. This explicitly amends I15.2(هـ) and I15-T16 for V3. Overlaps with appointments, devices, blocks and buffers remain forbidden. See BL_AMENDMENTS.md; do not edit the source Business Logic v1.7 file.

## Owner questions — do not decide in engineering

1. How does the clinic currently record a one-day doctor absence (leave/sickness)? Weekly working days are supported; availability_blocks has no doctor scope. If no source exists, propose a doctor-scoped availability block as a separate PR for approval.
2. Do rooms constrain booking/occupancy? No authoritative source is identified.
3. How should device choice be resolved for an additional service when it differs from the primary service device (plan_service_change)?
4. The META_MODEL_API_KEY is staged on Railway Production services/shared variables since 11 December. Recommend discarding it until Phase 6 to prevent an unrelated accept-deploy from shipping it; owner decides. Do not read, change or deploy Railway secrets.

## Safety boundary

No merges, deploys, Railway variable changes, staged patch acceptance, clinic activation, paid workflow dispatch, real WhatsApp sends, real appointments/transactions, production database access or secrets. V2 remains frozen and V3 must not import V2. Synthetic data, isolated PostgreSQL, FakeModel and TestSink only until the owner separately authorizes the WP4 pilot.


## WP1 completion checkpoint — 14 December 2026

WP1 is complete on PR #379. The updated documentation records the W1/W2 FakeModel-only state, the missed Muse-before-Phase-4 gate, the 8/18 runtime tool boundary, remaining S0/S1/S2 gaps, the WP2→WP3→WP4 sequence, the no-W3 owner gate and BL-A01. CI run 49284151049 passed all jobs; the backend job reports `Ran 79 tests ... OK` for `python -m unittest discover -s tools/agent_v3_eval/tests -v`. Vault run 49284151094 passed. Structural checks found 18 contract tools, 318 unique traceability IDs, zero broken relative links and zero Markdown table-width mismatches. No traceability status was changed in WP1.
