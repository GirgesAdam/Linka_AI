# Linka Agent V3 — live status

## Actual state, 14 December 2026

The integrated Muse gate was missed before W2. W1 and single-booking W2 have synthetic FakeModel evidence only. The 24-case integrated text pilot has not run on Muse. No W3 until the owner reviews that report and gives Go. The 600-case benchmark and ADR-001/002 acceptance require separate decisions.

| Draft | Head | CI |
| --- | --- | --- |
| [#379](https://github.com/GirgesAdam/Linka_AI/pull/379) | `8d0a4a1d` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49287793671) |
| [#378](https://github.com/GirgesAdam/Linka_AI/pull/378) | `95b6ef19` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49187596705) |
| [#380](https://github.com/GirgesAdam/Linka_AI/pull/380) | `2c1e00f8` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49197176141) |
| [#381](https://github.com/GirgesAdam/Linka_AI/pull/381) | `90ec7d7c` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49200255812) |
| [#382](https://github.com/GirgesAdam/Linka_AI/pull/382) | `246c5e92` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49215890756) |
| [#383](https://github.com/GirgesAdam/Linka_AI/pull/383) | `85aa8e0c` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49291352174) |
| [#384](https://github.com/GirgesAdam/Linka_AI/pull/384) | `ef26d213` | [Green](https://github.com/GirgesAdam/Linka_AI/actions/runs/49296267183) |
| [#387](https://github.com/GirgesAdam/Linka_AI/pull/387) | [Current head](https://github.com/GirgesAdam/Linka_AI/pull/387/commits) | [Check before approval](https://github.com/GirgesAdam/Linka_AI/pull/387/checks) |

[PostgreSQL replay at 985eb7d3](https://github.com/GirgesAdam/Linka_AI/actions/runs/49330981586/job/151800413828) passed the integrated step with 24 synthetic FakeModel cases. The test runs the actual case driver and checks mechanical failures, critical failures, DB deltas and zero settled provider requests. Scripted calls do not measure language understanding or prove Muse quality. The runtime can now stage a matching exact availability lookup immediately before planning. A proposal still requires display and separate approval before execution. The updated workflow is `agent-v3-integrated-pilot.yml`. Review the final PR checks after documentation and customer-language cleanup.

WP2 covers dispatch provenance across mode changes. WP3 covers fake audio adapters only. WP4 uses eight W2 tools. Package and request status, booking notifications, consecutive visit planning and full doctor ranking remain outside this pilot. Closing time is the last allowed start, including sessions ending after closing. See the owner amendment on #379. Of 318 cases, 20 have partial FakeModel evidence and 298 remain not_implemented. Zero integrated passes.

### Merge plan for owner review

1. Review #379 separately. Preserve the formal amendment and reconcile overlapping status, handoff and delivery documents before merging code. Check every diff against current main. Each approval covers one PR only.
2. Use merge commits in order #378 (tests), #380 (time), #381 (W1), #382 (W2), #383 (dispatch), #384 (fake audio), #387 (pilot). Preserve ancestry and branches. After each parent merges, verify the child base and diff, reconcile conflicts, rerun checks and obtain fresh approval before proceeding. Avoid squash merges that obscure stack ancestry.
3. Before each merge, record both running Railway revisions and confirm the effective runtime is disabled on tia-api and tia-whatsapp with an empty V3 clinic allow-list. Check that no staged credential change will ship. Stop if unverified. Before #381 and #382 verify recoverable backups and assess DDL locks. Auto-deploy may migrate the shared production schema even with V3 off. 0103 adds V3 turn and task storage. 0104 adds booking proposals and displays. Neither grants clinic access.
4. After each merge, inspect both deployment logs, health, Alembic head, worker errors, queue backlog and dispatch suppression. Record redacted proof of AGENT_RUNTIME_MODE=disabled and the empty allow-list on both services. Confirm no new agent sends or live model calls. Production settings have not been verified here.
5. On regression stop the sequence, keep runtime disabled, obtain rollback approval and restore both previous service revisions. Retain additive tables. Rehearse any necessary schema reversal on a backup, 0104 before 0103, with separate data-loss review and approval. Recheck both services and the actual migration head.

### Owner gates

Review eight tool contracts, confirm a required reviewer on muse-eval and approve the workflow merge separately. Only then consider one explicit dispatch on main at USD 1.00 (hard maximum USD 4.50). No approval is inferred from CI. Keep production credentials unstaged until Phase 6. Confirm how one-day doctor absence, room occupancy and additional-service device choice work.

Recommend closing #366 unmerged with branch retained after safeguard review. Check #371 and #374 for unique decisions before closing as superseded. #385 is closed. #386 is an older failed alternative, exclude it from the merge order.

## Archived snapshot from 13 December 2026

The following historical statements are superseded by the checkpoint above.

### Phase and approval status

| Phase | State | Evidence / gate |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in Production | PR #367 merged as `f75198553d05`; V1 removed, V2 frozen, customer-facing AI-agent replies disabled. |
| 2 Architecture | **Approved 2026-12-13** | Owner approved the corrected canonical specification. ADR-003..ADR-012 Accepted; ADR-001 (single-agent/tool-set reliability) and ADR-002 (Muse model gateway) remain Conditional pending Phase 3 evidence and owner acceptance. |
| 3 Muse compatibility and benchmark | **API compatibility probe passed; 90-case pilot not started** | Four-request synthetic-only probe passed 4/4. PR #372 remains preparation-only; source review is recorded in [SOURCE_DOCUMENT_REVIEW.md](SOURCE_DOCUMENT_REVIEW.md). Draft strict input/result JSON schemas for all 18 tools are now present in V3_TOOL_CONTRACTS.json; exact domain-adapter review and contract tests remain outstanding. OD-13 is confirmed in scope by Business Logic v1.7; the corrected architecture/traceability now put all 318 tests in scope. Owner approved evaluating both native Muse Ember 1.1 audio input and Muse Voice Transcribe → Muse Ember. Neither path has been tested or selected; no new pilot/audio API calls have been made. |
| 4 Vertical slices 0–4 | Not started | Begins only after Phase 3 evidence review and separate owner authorization. Slice 0 is part of Phase 4. |
| 5 Verification | Not started | All 318 Business Logic v1.7 tests are in scope, including the 13 voice/media cases. None is counted as passed without automated or recorded evidence; the OD-13 audio path is not yet implemented or evaluated. |
| 6 Release readiness | Not started | No V3 Production activation; per-clinic allow-list remains empty by default. |
| 7 V2 removal | Not started | Requires V3 success in Production and separate owner approval. |

### Canonical documents

- [Full architecture specification](ARCHITECTURE_SPECIFICATION.md) — sole V3 architecture source of truth; owner-approved 2026-12-13.
- [Traceability register](traceability.csv) — 318 test rows; all 318 in scope, including 13 voice/media cases, all currently `not_implemented`.
- [Muse compatibility evidence](PHASE3_MUSE_COMPATIBILITY.md) — four-request synthetic API probe.
- [Phase 3 pilot matrix](PHASE3_PILOT_MATRIX.md) — preparation-only mapping of 15 pilot categories to traceability evidence and readiness gates; it does not authorize a live pilot.
- [Source document review](SOURCE_DOCUMENT_REVIEW.md) — review of owner-supplied Business Logic v1.7 and Engineering Plan v1.0, including OD-13 correction, audio-provider research and domain-interface inventory.
- [18 tool contracts](V3_TOOL_CONTRACTS.md) and [machine-readable schemas](V3_TOOL_CONTRACTS.json) — strict draft input/result schemas for all 18 tools, pending exact adapter review.
- [Documentation index](../README.md).

There is no separate architecture addendum. The corrections are integrated into the canonical specification.

### Production and credential boundaries

- The deployed Phase 1 runtime is disabled for customer-agent replies; no V1/V2 conversational fallback is allowed.
- V2 remains frozen and unchanged.
- PR #369 was merged on 2026-12-13 as `39515de1cd20012696eb053e15290b154d3087b6`. Its scope is runtime-off inbound routing to reception with no customer holding message. The merge commit has successful GitHub status checks for the Railway `tia-api` and `tia-whatsapp` production URLs. Those statuses are service-check evidence; consult Railway's deployment history for a definitive rollout record. This was separate from Phase 3 Muse evaluation.
- The existing owner-authorized `META_MODEL_API_KEY` is used only by the isolated GitHub Actions `muse-eval` workflow for evaluation. Its value must never be logged or included in artifacts. Phase 3 work does not read, copy, change or deploy Railway secrets.
- GitHub Actions is the only Muse evaluation environment. Do not change or deploy Railway Production for Phase 3.
- The compatibility workflow has no database, Supabase, Railway, clinic-account or WhatsApp credentials. The four-request probe used synthetic fixtures only.
- The compatibility run created a GitHub `muse-eval` environment deployment/status record. This is a GitHub record, not a Railway deployment.
- Railway's `tia-api` and `tia-whatsapp` checks on the compatibility-probe commit both reported **"No deployment needed - watched paths not modified."** No Railway Production deployment was triggered by PR #370.

### Phase 3 API and live-probe findings

- Muse Ember 1.1 model ID: `muse-ember-1.1`.
- Responses endpoint: `https://api.meta.ai/v1/responses`.
- The four-request probe passed text Responses API, strict structured output, strict function-tool call and stateless tool-result replay.
- The provider supports `tool_choice: auto` only; forced/named tool selection was not established.
- Recorded usage: 1,334 input tokens, 0 cached input tokens, 553 output tokens, 404 reasoning tokens, 1,887 total tokens.
- Published Muse Ember 1.1 Standard rates: $0.07/1M input tokens, $0.35/1M output tokens, $0.002/1M cached input tokens. Actual billed cost for the historical probe is not independently verified; use standard rates for planning and do not assume a temporary promotion.
- Meta's dedicated `muse-voice-transcribe-1.0` supports Arabic among 25 languages and is listed at $0.18/audio hour. Native Muse Ember audio input is also listed in Meta docs. The owner approved evaluating both paths, but neither has been tested or selected by Linka.
- Offline V3 preparation now includes the 18-tool strict schema draft, a proposed 90-case scenario catalog (15 × 3 × 2, four audio cases), an in-memory scripted backend, code graders and a blinded model-grader rubric. These components are offline-only and are covered by the repository CI suite. The current draft scenarios directly require 11/18 tools; the remaining 7 stay exposed but are not directly exercised by this representative pilot and need separate acceptance evidence.
- Corrected the draft tool schemas against Business Logic v1.7: package coverage is per service (OD-04); Agent booking/service changes cannot select Pulse billing or consume Pulse balance (PU-04); an explicitly requested Pulse-pack purchase is proposal-gated under PU-03 and does not apply usage. `get_package_status` now exposes read-only patient Pulse packs/balances, active offers and device overage prices; `execute_proposal` always returns `payment_status=not_collected`.
- A separate 6-recording matched-pair audio bakeoff is specified for direct Ember audio input versus Voice Transcribe → Ember. The 6-case ground-truth transcript manifest and offline paired-path scorer are prepared; WAV audio assets and the live API runner are not yet built or run.

This proves the tested API operations only. It does not prove complete 18-tool agent quality, Arabic/English task performance, Business Logic v1.7 compliance, or ADR-001/ADR-002 acceptance.

### Pull request status

| PR | Scope | Current state | Boundary |
| --- | --- | --- | --- |
| [#368](https://github.com/GirgesAdam/Linka_AI/pull/368) | Canonical architecture, traceability, documentation index and repository hygiene | Merged 2026-12-13 as documentation-only change (`915722c782afb4b232e58d16ba1870a52b84a1fb`) | Documentation-only; the corrected architecture was separately approved by the owner on 2026-12-13. |
| [#369](https://github.com/GirgesAdam/Linka_AI/pull/369) | Runtime-off inbound reception handoff, no holding message | Merged 2026-12-13 (`39515de1cd20012696eb053e15290b154d3087b6`) | Separate runtime-off change; production service checks are successful. |
| [#370](https://github.com/GirgesAdam/Linka_AI/pull/370) | Isolated Muse Ember 1.1 compatibility probe | Merged 2026-12-13 | Four-request API compatibility proof only; not the 90-case pilot. |
| [#366](https://github.com/GirgesAdam/Linka_AI/pull/366) | Permanent legacy-reply dispatch safeguard | Open / Draft; stale branch, backend CI failure on its current head | Keep open until Slice 0 implements the safeguard and all four required test groups pass. |
| [#371](https://github.com/GirgesAdam/Linka_AI/pull/371) | Documentation follow-up recording PR #368 merge | Open | Documentation-only; no architecture approval or pilot authorization. |
| [#372](https://github.com/GirgesAdam/Linka_AI/pull/372) | Phase 3 pilot preparation matrix and readiness gates | Open / Draft | Preparation only; no 90-case pilot or new audio API calls, no merge or deployment. |

Always use the live PR head and its checks for a current decision; this status file is a snapshot and must be refreshed when PR or workflow states change.

### Phase 3 sequence and gates

1. **Architecture approval is complete** (2026-12-13). ADR-003..ADR-012 are Accepted; ADR-001/ADR-002 remain Conditional pending Phase 3 evidence.
2. Keep the byte-verified Business Logic v1.7 and Engineering Plan v1.0 originals committed under `source/`; OD-13 remains in scope. Evaluate native Muse Ember audio input and Muse Voice Transcribe → Muse Ember with synthetic Arabic/English audio. Review the draft 18-tool input/result schemas against verified domain interfaces; do not freeze or benchmark them until that review and contract tests are complete.
3. Confirm the `muse-eval` environment still has the required owner reviewer and `main`-only deployment rule; the GitHub connection used for this review cannot independently inspect environment protection settings.
4. Build and review the separate V3-only pilot harness and workflow: 15 tasks × 3 phrasings × 2 trials, all 18 tools exposed, synthetic fixtures and scripted backend only, with synthetic voice-note cases through the audio path selected by the paired bakeoff (direct Ember or Voice Transcribe → Ember).
5. Establish an owner-approved maximum spend or provider-side spending cap using published standard rates for Muse Ember 1.1 and Muse Voice Transcribe; report actual usage and actual billed cost separately.
6. Obtain separate owner approval of the pilot workflow and live 90-case run. Report usage, cost status, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
7. Stop for explicit owner Go/No-Go after the pilot. Run the 600-conversation benchmark (40 × 3 × 5) only after that separate Go.

### Approval boundary

- PR #368, #369 and #370 have been merged as recorded above; those merges do not constitute final architecture approval.
- The corrected architecture was explicitly approved on 2026-12-13. ADR-003..ADR-012 are Accepted; ADR-001 and ADR-002 remain Conditional pending Phase 3 evidence and owner acceptance.
- No 90-case pilot or 600-case benchmark has been run. PR #372 is preparation-only and does not authorize either run. The owner approved including native Ember audio input in the pre-pilot paired evaluation alongside Voice Transcribe → Ember.
- No Phase 4 implementation, including Slice 0, is authorized.
- No Phase 3 work may change Railway Production, Production secrets, clinic configuration or V3 activation.
- Frozen V2 must not be modified or imported by V3.

V2 remains unchanged.
