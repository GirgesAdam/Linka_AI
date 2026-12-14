# Linka Agent V3 — live status

Engineering review updated 14 December 2026. The earlier approval record remains historical.

## Phase and approval status

| Phase | State | Evidence / gate |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in Production | PR #367 merged as `f75198553d05`; V1 removed, V2 frozen, customer-facing AI-agent replies disabled. |
| 2 Architecture | **Approved 2026-12-13** | Owner approved the corrected canonical specification. ADR-003..ADR-012 Accepted; ADR-001 (single-agent/tool-set reliability) and ADR-002 (Muse model gateway) remain Conditional pending Phase 3 evidence and owner acceptance. |
| 3 Muse compatibility and benchmark | **Compatibility and ten-conversation smoke complete; integrated W2-runtime pilot NOT RUN** | [Run 49144832139](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139): 10 synthetic conversations, 39 Muse requests, 6/10 strict tool traces. The integrated Muse pilot required before Phase 4 was missed: W1/W2 were implemented with FakeModel first. Record this as a gate deviation, not a pass. The 90 and 600 have not run. |
| 4 Vertical slices 0–4 | **In progress on Draft PRs #381/#382; gate deviation recorded** | W1 (#381) combines S0 runtime foundation and S1 read/planning subset. W2 (#382) delivers part of S2 booking. Both use isolated PostgreSQL, FakeModel and TestSink only. S0 work packages 0.2 dispatch safeguard and 0.5 audio seam remain open. No W3 until WP2/WP3 and owner Go after the integrated Muse pilot report. |
| 5 Verification | Not started | All 318 Business Logic v1.7 cases remain in scope, including 13 voice/media cases. W1/W2 FakeModel evidence is not integrated Muse evidence and must not be marked passed. The traceability register is still stale at 318/318 not_implemented; WP5 will add evidence_fake_model references without passing them. |
| 6 Release readiness | Not started | No V3 Production activation; per-clinic allow-list remains empty by default. |
| 7 V2 removal | Not started | Requires V3 success in Production and separate owner approval. |

## Actual state, 14 December 2026

**Gate deviation — not a pass:** the approved architecture required Muse evaluation before Phase 4. The integrated Muse pilot has not run. W1 and W2 were implemented and tested with FakeModel only before that gate was satisfied.

- **W1 / #381:** initial S0 runtime foundation plus an S1 read/planning subset; open Draft, stacked on #380. PostgreSQL acceptance is FakeModel-only.
- **W2 / #382:** part of S2, including single-service booking plan, immutable proposal/display evidence, approval-bound execution, campaign attribution and idempotent appointment creation; open Draft, stacked on #381. Acceptance A1–A12 and B1–B17 pass on isolated PostgreSQL with FakeModel and TestSink only.
- **Open S0:** 0.2 permanent message-provenance dispatch safeguard and 0.5 fake audio-ingress seam.
- **Open S1/S2:** get_package_status, get_request_status, booking notifications, visit_planning for consecutive appointments and full doctor_selection ranking. W2 does validate package eligibility/coverage within booking planning, but does not expose get_package_status. Its planner rejects multi-service requests and does not implement visit_planning or the full doctor-history ranking policy.
- **Runtime-supported tools: 8/18:** get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, plan_booking, execute_proposal, handoff_to_reception. The remaining ten are contract-only in the current W2 runtime and are not pilot-supported.
- **MuseGateway is still a stub.** No real Muse request has driven the W2 runtime. The historical 10-conversation smoke (6/10 strict traces) is the only live model evidence.
- **Next gate:** finish WP2 and WP3, prepare WP4's integrated Muse pilot on the W2 runtime, obtain the required owner approvals before dispatch, then present the pilot report for owner review. No W3/S3 work before an explicit owner Go.

See [Business Logic amendments](BL_AMENDMENTS.md) for the 14 December owner decision that a booking may start exactly at closing and finish after closing. The Business Logic v1.7 source file remains unchanged.
## Canonical documents

- [Full architecture specification](ARCHITECTURE_SPECIFICATION.md) — sole V3 architecture source of truth; owner-approved 2026-12-13.
- [Traceability register](traceability.csv) — 318 test rows remain in scope. The current 318/318 `not_implemented` snapshot is stale against W1/W2 FakeModel tests; WP5 will add `evidence_fake_model` references, never `passed`.
- [Muse compatibility evidence](PHASE3_MUSE_COMPATIBILITY.md) — four-request synthetic API probe.
- [Phase 3 pilot matrix](PHASE3_PILOT_MATRIX.md) — preparation-only mapping of 15 pilot categories to traceability evidence and readiness gates; it does not authorize a live pilot.
- [Source document review](SOURCE_DOCUMENT_REVIEW.md) — review of owner-supplied Business Logic v1.7 and Engineering Plan v1.0, including OD-13 correction, audio-provider research and domain-interface inventory.
- [18 tool contracts](V3_TOOL_CONTRACTS.md) and [machine-readable schemas](V3_TOOL_CONTRACTS.json) — strict draft input/result schemas for all 18 tools, pending exact adapter review.
- [Business Logic owner amendments](BL_AMENDMENTS.md) — explicit amendments only; source Business Logic v1.7 remains unchanged.
- [Historical Muse smoke report](MUSE_SMOKE_49144832139.md) — 10 conversations, 39 requests, 6/10 strict tool traces; not an integrated pilot.
- [AGENTS.md](../../AGENTS.md) — checkpoint, resume and repository operating rules.
- [Session handoff](SESSION_HANDOFF.md) — verified stack state, gates and resume instructions.
- [Documentation index](../README.md).

There is no separate architecture addendum. The corrections are integrated into the canonical specification.

## Production and credential boundaries

- The deployed Phase 1 runtime is disabled for customer-agent replies; no V1/V2 conversational fallback is allowed.
- V2 remains frozen and unchanged.
- PR #369 was merged on 2026-12-13 as `39515de1cd20012696eb053e15290b154d3087b6`. Its scope is runtime-off inbound routing to reception with no customer holding message. The merge commit has successful GitHub status checks for the Railway `tia-api` and `tia-whatsapp` production URLs. Those statuses are service-check evidence; consult Railway's deployment history for a definitive rollout record. This was separate from Phase 3 Muse evaluation.
- The existing owner-authorized `META_MODEL_API_KEY` is used only by the isolated GitHub Actions `muse-eval` workflow for evaluation. Its value must never be logged or included in artifacts. Phase 3 work does not read, copy, change or deploy Railway secrets.
- GitHub Actions is the only Muse evaluation environment. Do not change or deploy Railway Production for Phase 3.
- The compatibility workflow has no database, Supabase, Railway, clinic-account or WhatsApp credentials. The four-request probe used synthetic fixtures only.
- The compatibility run created a GitHub `muse-eval` environment deployment/status record. This is a GitHub record, not a Railway deployment.
- Railway's `tia-api` and `tia-whatsapp` checks on the compatibility-probe commit both reported **"No deployment needed - watched paths not modified."** No Railway Production deployment was triggered by PR #370.

## Phase 3 API and live-probe findings

- Muse Ember 1.1 model ID: `muse-ember-1.1`.
- Responses endpoint: `https://api.meta.ai/v1/responses`.
- The four-request probe passed text Responses API, strict structured output, strict function-tool call and stateless tool-result replay.
- The provider supports `tool_choice: auto` only; forced/named tool selection was not established.
- Recorded usage: 1,334 input tokens, 0 cached input tokens, 553 output tokens, 404 reasoning tokens, 1,887 total tokens.
- Published Muse Ember 1.1 Standard rates: $0.07/1M input tokens, $0.35/1M output tokens, $0.002/1M cached input tokens. Actual billed cost for the historical probe is not independently verified; use standard rates for planning and do not assume a temporary promotion.
- Meta's dedicated `muse-voice-transcribe-1.0` supports Arabic among 25 languages and is listed at $0.18/audio hour. Native Muse Ember audio input is also listed in Meta docs. The owner approved evaluating both paths, but neither has been tested or selected by Linka.
- Offline V3 preparation now includes the 18-tool strict schema draft, a proposed 90-case scenario catalog (15 × 3 × 2, four audio cases), an in-memory scripted backend, code graders and a blinded model-grader rubric. These preparation components have offline tests. A separate live text smoke used a synthetic backend. The current draft scenarios directly require 11/18 tools; the remaining 7 stay exposed but are not directly exercised by this representative pilot and need separate acceptance evidence.
- Corrected the draft tool schemas against Business Logic v1.7: package coverage is per service (OD-04); Agent booking/service changes cannot select Pulse billing or consume Pulse balance (PU-04); an explicitly requested Pulse-pack purchase is proposal-gated under PU-03 and does not apply usage. `get_package_status` now exposes read-only patient Pulse packs/balances, active offers and device overage prices; `execute_proposal` always returns `payment_status=not_collected`.
- A separate 6-recording matched-pair audio bakeoff is specified for direct Ember audio input versus Voice Transcribe → Ember. The 6-case ground-truth transcript manifest and offline paired-path scorer are prepared; WAV audio assets and the live API runner are not yet built or run.

This proves the tested API operations only. It does not prove complete 18-tool agent quality, Arabic/English task performance, Business Logic v1.7 compliance, or ADR-001/ADR-002 acceptance.

## Pull request status

Live GitHub state checked 14 December 2026. SHAs are abbreviated for readability; links resolve to each PR's current checks.

| PR | Scope | Live state (base → head) | Latest CI / Vault | Boundary |
| --- | --- | --- | --- | --- |
| [#366](https://github.com/GirgesAdam/Linka_AI/pull/366) | Permanent legacy-reply dispatch safeguard | Open / Draft; 3010e59 → 03a538f | [CI failed](https://github.com/GirgesAdam/Linka_AI/actions/runs/48935047512); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/48935047557) | Stale branch. WP2 rebuilds only the unique dispatch safeguard on the W2 base; do not merge or close #366. |
| [#371](https://github.com/GirgesAdam/Linka_AI/pull/371) | Documentation follow-up recording #368 merge | Open / Ready (not Draft); 915722c → 919772e | [CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49072770338); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49072770329) | Superseded documentation follow-up; WP5 recommends closure, owner decides. |
| [#374](https://github.com/GirgesAdam/Linka_AI/pull/374) | Codex continuity and smoke record | Open / Draft; 39515de → 38c51d4 | [CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49180150756); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49180150890) | Continuity record is superseded by the maintained SESSION_HANDOFF on the stack; WP5 recommends closure, owner decides. |
| [#378](https://github.com/GirgesAdam/Linka_AI/pull/378) | Offline quality ledger and schedule controls | Open / Draft; 37e1a11 → 95b6ef1 | [CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49187596705); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49187596791) | No integrated Muse acceptance claimed. |
| [#379](https://github.com/GirgesAdam/Linka_AI/pull/379) | Delivery order, work packages and acceptance evidence | Open / Draft; 37e1a11 → latest docs/v3-delivery-plan-review | [WP1 CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49284151049); [WP1 Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49284151094) | WP1 documentation realignment complete. Structural checks: 18 tools, 318 unique acceptance IDs, relative links and Markdown table widths passed. Offline unittest: 79/79. Refresh checks after the handoff/status checkpoint commit. |
| [#380](https://github.com/GirgesAdam/Linka_AI/pull/380) | V3 time contract and deterministic availability | Open / Draft; 95b6ef1 → 2c1e00f | [CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49197176141); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49197176107) | Keep stacked until W5; no merge. |
| [#381](https://github.com/GirgesAdam/Linka_AI/pull/381) | W1 isolated runtime and PostgreSQL suites | Open / Draft; 2c1e00f → 90ec7d7 | [CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49200255812); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49200255825) | W1 FakeModel-only evidence; S0 0.2 and 0.5 remain open. Keep stacked. |
| [#382](https://github.com/GirgesAdam/Linka_AI/pull/382) | W2 single-service booking end-to-end | Open / Draft; 90ec7d7 → 246c5e9 | [CI passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49215890756); [Vault passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49215890759) | W2 partial S2; FakeModel/TestSink only. Keep stacked. |
### Delivery documentation snapshot

[Draft #379](https://github.com/GirgesAdam/Linka_AI/pull/379) on docs/v3-delivery-plan-review, base main 37e1a1105d1e629188ca058da38344035d1e2419, current WP1 head b7571b52e50d752f57a90c092a1b00152c056b14. Main already equalled the PR base; no rebase or merge was needed. WP1 adds the actual W1/W2 state, explicitly records the missed Muse-before-Phase-4 gate, replaces separate controlled text diagnostics with the integrated W2-runtime Muse pilot, and records the closing-time amendment. [CI 49284151049](https://github.com/GirgesAdam/Linka_AI/actions/runs/49284151049) and [Vault 49284151094](https://github.com/GirgesAdam/Linka_AI/actions/runs/49284151094) both passed. The backend job ran python -m unittest discover -s tools/agent_v3_eval/tests -v: 79 tests, OK.
Always use the live PR head and its checks for a current decision; this status file is a snapshot and must be refreshed when PR or workflow states change.

## Phase 3 sequence and gates

The historical [ten-conversation smoke](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139) used 39 Muse requests and passed 6/10 strict tool traces. Preserve that result; do not rerun it. It is not the integrated W2-runtime pilot.

1. W1 (#381) and W2 (#382) now exist as stacked Draft PRs, tested with FakeModel and TestSink on isolated PostgreSQL. This is backend/runtime evidence only. It does not satisfy the Muse-before-Phase-4 gate.
2. Complete WP2: permanent dispatch-time provenance protection with all four required PostgreSQL test groups. Keep #366 open pending owner decision.
3. Complete WP3: fake audio-ingress seam and tests; no live audio provider and no audio-path selection.
4. Prepare WP4: real MuseGateway and the integrated 24–30 conversation W2-runtime pilot workflow, with paired P01/P04/P12/P14 controls inside the pilot. Prove the complete pilot offline with FakeModel replay and a fake spend meter. Do not dispatch it.
5. Stop for explicit owner approvals: required reviewer on muse-eval, workflow PR merge approval, spend ceiling approval and one manual dispatch. Only after the authorized run, submit the report for owner review.
6. **No W3/S3 appointment-management work until WP2 and WP3 are complete and the owner has reviewed the WP4 pilot report and explicitly given Go.** This corrective pilot does not erase the historical gate deviation.
7. Keep the 600-conversation run and final ADR-001/ADR-002 acceptance separate, with their own budget, integrated evidence and explicit Go.

No step authorizes a Railway change, Production secret change, clinic activation, WhatsApp send or PR merge.
## Approval boundary

- PR #368, #369 and #370 are merged as recorded above; those merges do not constitute final ADR-001/ADR-002 acceptance.
- W1 (#381) and W2 (#382) are open Drafts and have passing CI/Vault runs on their recorded heads. They use FakeModel/TestSink only and remain unmerged.
- The integrated Muse pilot on the W2 runtime has **not run**. The required Muse-before-Phase-4 gate was missed; this is a recorded deviation, not a pass.
- WP2 dispatch protection and WP3 fake audio ingress are the immediate build tasks. WP4 is preparation only; no provider call is authorized by this documentation.
- No W3/S3 work until WP2 and WP3 pass and the owner reviews the integrated Muse pilot report and gives Go.
- No 600-conversation benchmark or final ADR-001/ADR-002 acceptance without separate budget and owner Go.
- No Railway variable, Production secret, deployment, clinic configuration or V3 activation change. No paid provider dispatch.
- Frozen V2 must not be modified or imported by V3.

V2 remains unchanged.