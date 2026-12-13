# Linka Agent V3 — live status

Last verified: 2026-12-13 (UTC+02:00)

## Phase and approval status

| Phase | State | Evidence / gate |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in Production | PR #367 merged as `f75198553d05`; V1 removed, V2 frozen, customer-facing AI-agent replies disabled. |
| 2 Architecture | **Pending final owner approval** | The complete corrected specification is mirrored at [ARCHITECTURE_SPECIFICATION.md](ARCHITECTURE_SPECIFICATION.md). The repository still records final owner approval as pending; all ADRs remain Proposed until explicit approval. |
| 3 Muse compatibility and benchmark | **API compatibility probe passed; 90-case pilot not started** | Four-request synthetic-only probe passed 4/4. PR #372 remains preparation-only; source review is recorded in [SOURCE_DOCUMENT_REVIEW.md](SOURCE_DOCUMENT_REVIEW.md). Complete 18-tool JSON schemas are still missing. OD-13 is confirmed in scope by Business Logic v1.7; the corrected architecture/traceability now put all 318 tests in scope. Voice-provider selection/evaluation and pilot audio coverage remain open; no new pilot API calls have been made. |
| 4 Vertical slices 0–4 | Not started | Begins only after Phase 3 evidence review and separate owner authorization. Slice 0 is part of Phase 4. |
| 5 Verification | Not started | All 318 Business Logic v1.7 tests are in scope, including the 13 voice/media cases. None is counted as passed without automated or recorded evidence; the voice transcription path is not yet implemented or evaluated. |
| 6 Release readiness | Not started | No V3 Production activation; per-clinic allow-list remains empty by default. |
| 7 V2 removal | Not started | Requires V3 success in Production and separate owner approval. |

## Canonical documents

- [Full architecture specification](ARCHITECTURE_SPECIFICATION.md) — sole V3 architecture source of truth; final owner approval pending.
- [Traceability register](traceability.csv) — 318 test rows; all 318 in scope, including 13 voice/media cases, all currently `not_implemented`.
- [Muse compatibility evidence](PHASE3_MUSE_COMPATIBILITY.md) — four-request synthetic API probe.
- [Phase 3 pilot matrix](PHASE3_PILOT_MATRIX.md) — preparation-only mapping of 15 pilot categories to traceability evidence and readiness gates; it does not authorize a live pilot.
- [Source document review](SOURCE_DOCUMENT_REVIEW.md) — review of owner-supplied Business Logic v1.7 and Engineering Plan v1.0, including OD-13 correction, audio-provider research and schema blockers.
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
- Meta's dedicated `muse-voice-transcribe-1.0` supports Arabic among 25 languages and is listed at $0.18/audio hour; it is only a candidate and has not been called or approved. Native Muse Ember audio input is listed in Meta docs but was not tested in the Linka compatibility probe.

This proves the tested API operations only. It does not prove complete 18-tool agent quality, Arabic/English task performance, Business Logic v1.7 compliance or single-agent architecture acceptance.

## Pull request status

| PR | Scope | Current state | Boundary |
| --- | --- | --- | --- |
| [#368](https://github.com/GirgesAdam/Linka_AI/pull/368) | Canonical architecture, traceability, documentation index and repository hygiene | Merged 2026-12-13 as documentation-only change (`915722c782afb4b232e58d16ba1870a52b84a1fb`) | Does not constitute final architecture approval or authorize the pilot. |
| [#369](https://github.com/GirgesAdam/Linka_AI/pull/369) | Runtime-off inbound reception handoff, no holding message | Merged 2026-12-13 (`39515de1cd20012696eb053e15290b154d3087b6`) | Separate runtime-off change; production service checks are successful. |
| [#370](https://github.com/GirgesAdam/Linka_AI/pull/370) | Isolated Muse Ember 1.1 compatibility probe | Merged 2026-12-13 | Four-request API compatibility proof only; not the 90-case pilot. |
| [#366](https://github.com/GirgesAdam/Linka_AI/pull/366) | Permanent legacy-reply dispatch safeguard | Open / Draft; stale branch, backend CI failure on its current head | Keep open until Slice 0 implements the safeguard and all four required test groups pass. |
| [#371](https://github.com/GirgesAdam/Linka_AI/pull/371) | Documentation follow-up recording PR #368 merge | Open | Documentation-only; no architecture approval or pilot authorization. |
| [#372](https://github.com/GirgesAdam/Linka_AI/pull/372) | Phase 3 pilot preparation matrix and readiness gates | Open / Draft | Preparation only; no live Muse calls, no merge or deployment. |

Always use the live PR head and its checks for a current decision; this status file is a snapshot and must be refreshed when PR or workflow states change.

## Phase 3 sequence and gates

1. Owner explicitly approves the corrected canonical architecture specification. The repository currently records this approval as pending.
2. Keep the byte-verified Business Logic v1.7 and Engineering Plan v1.0 originals committed under `source/`; OD-13 remains in scope. Evaluate the transcription path with synthetic Arabic/English audio, then define the complete 18 tool input schemas from approved contracts and verified domain interfaces. Do not invent schemas for a benchmark measuring argument accuracy.
3. Confirm the `muse-eval` environment still has the required owner reviewer and `main`-only deployment rule; the GitHub connection used for this review cannot independently inspect environment protection settings.
4. Build and review the separate V3-only pilot harness and workflow: 15 tasks × 3 phrasings × 2 trials, all 18 tools exposed, synthetic fixtures and scripted backend only, with at least one synthetic voice-note case through the approved transcription adapter.
5. Establish an owner-approved maximum spend or provider-side spending cap using published standard rates for Muse Ember 1.1 and Muse Voice Transcribe; report actual usage and actual billed cost separately.
6. Obtain separate owner approval of the pilot workflow and live 90-case run. Report usage, cost status, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
7. Stop for explicit owner Go/No-Go after the pilot. Run the 600-conversation benchmark (40 × 3 × 5) only after that separate Go.

## Approval boundary

- PR #368, #369 and #370 have been merged as recorded above; those merges do not constitute final architecture approval.
- All ADRs remain Proposed until the owner explicitly approves the corrected architecture. If approved, ADR-003..ADR-012 become Accepted; ADR-001 and ADR-002 remain Conditional pending Phase 3 evidence and owner acceptance.
- No 90-case pilot or 600-case benchmark has been run. PR #372 is preparation-only and does not authorize either run.
- No Phase 4 implementation, including Slice 0, is authorized.
- No Phase 3 work may change Railway Production, Production secrets, clinic configuration or V3 activation.
- Frozen V2 must not be modified or imported by V3.

V2 remains unchanged.
