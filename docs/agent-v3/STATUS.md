# Linka Agent V3 — live status

Engineering review updated 14 December 2026. The earlier approval record remains historical.

## Phase and approval status

| Phase | State | Evidence / gate |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in Production | PR #367 merged as `f75198553d05`; V1 removed, V2 frozen, customer-facing AI-agent replies disabled. |
| 2 Architecture | **Approved 2026-12-13** | Owner approved the corrected canonical specification. ADR-003..ADR-012 Accepted; ADR-001 (single-agent/tool-set reliability) and ADR-002 (Muse model gateway) remain Conditional pending Phase 3 evidence and owner acceptance. |
| 3 Muse compatibility and benchmark | **4/4 compatibility and ten text conversations completed** | [Run 49144832139](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139) completed 10/10 with 6/10 strict tool traces. The 90 and 600 have not run. No audio path selected. Contracts remain drafts pending integration tests. |
| 4 Vertical slices 0–4 | Not started | Revised proposal following independent review. Diagnostics before S0, integrated pilot before S2, transactional regression before final acceptance. |
| 5 Verification | Not started | All 318 Business Logic v1.7 tests are in scope, including the 13 voice/media cases. None is counted as passed without automated or recorded evidence; the OD-13 audio path is not yet implemented or evaluated. |
| 6 Release readiness | Not started | No V3 Production activation; per-clinic allow-list remains empty by default. |
| 7 V2 removal | Not started | Requires V3 success in Production and separate owner approval. |

## Canonical documents

- [Full architecture specification](ARCHITECTURE_SPECIFICATION.md) — sole V3 architecture source of truth; owner-approved 2026-12-13.
- [Traceability register](traceability.csv) — 318 test rows; all 318 in scope, including 13 voice/media cases, all currently `not_implemented`.
- [Muse compatibility evidence](PHASE3_MUSE_COMPATIBILITY.md) — four-request synthetic API probe.
- [Phase 3 pilot matrix](PHASE3_PILOT_MATRIX.md) — preparation-only mapping of 15 pilot categories to traceability evidence and readiness gates; it does not authorize a live pilot.
- [Source document review](SOURCE_DOCUMENT_REVIEW.md) — review of owner-supplied Business Logic v1.7 and Engineering Plan v1.0, including OD-13 correction, audio-provider research and domain-interface inventory.
- [18 tool contracts](V3_TOOL_CONTRACTS.md) and [machine-readable schemas](V3_TOOL_CONTRACTS.json) — strict draft input/result schemas for all 18 tools, pending exact adapter review.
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

| PR | Scope | Current state | Boundary |
| --- | --- | --- | --- |
| [#368](https://github.com/GirgesAdam/Linka_AI/pull/368) | Canonical architecture, traceability, documentation index and repository hygiene | Merged 2026-12-13 as documentation-only change (`915722c782afb4b232e58d16ba1870a52b84a1fb`) | Documentation-only; the corrected architecture was separately approved by the owner on 2026-12-13. |
| [#369](https://github.com/GirgesAdam/Linka_AI/pull/369) | Runtime-off inbound reception handoff, no holding message | Merged 2026-12-13 (`39515de1cd20012696eb053e15290b154d3087b6`) | Separate runtime-off change; production service checks are successful. |
| [#370](https://github.com/GirgesAdam/Linka_AI/pull/370) | Isolated Muse Ember 1.1 compatibility probe | Merged 2026-12-13 | Four-request API compatibility proof only; not the 90-case pilot. |
| [#366](https://github.com/GirgesAdam/Linka_AI/pull/366) | Permanent legacy-reply dispatch safeguard | Open / Draft; stale branch, backend CI failure on its current head | Keep open until Slice 0 implements the safeguard and all four required test groups pass. |
| [#371](https://github.com/GirgesAdam/Linka_AI/pull/371) | Documentation follow-up recording PR #368 merge | Open | Documentation-only; no architecture approval or pilot authorization. |
| [#372](https://github.com/GirgesAdam/Linka_AI/pull/372), [#373](https://github.com/GirgesAdam/Linka_AI/pull/373), [#375](https://github.com/GirgesAdam/Linka_AI/pull/375), [#376](https://github.com/GirgesAdam/Linka_AI/pull/376), [#377](https://github.com/GirgesAdam/Linka_AI/pull/377) | Pilot preparation, contracts, six-audio design, scenarios, one-shot smoke | Merged through [37e1a11](https://github.com/GirgesAdam/Linka_AI/commit/37e1a1105d1e629188ca058da38344035d1e2419) | The ten-conversation smoke is complete. Do not re-dispatch it. |
| [#374](https://github.com/GirgesAdam/Linka_AI/pull/374) | Codex continuity and smoke record | Draft | Check session handoff when resuming. |
| [#378](https://github.com/GirgesAdam/Linka_AI/pull/378) | Offline quality ledger and schedule controls | Draft | Offline repair at b684d5b passed 97 local tests. Corrections cover approval, changed booking terms and paired schedules. No integrated acceptance claim. |

### Delivery documentation snapshot

[Draft #379](https://github.com/GirgesAdam/Linka_AI/pull/379) on `docs/v3-delivery-plan-review` from `37e1a1105d1e629188ca058da38344035d1e2419`. The owner requested the English edition on 14 December 2026. The original source documents and customer-language fixtures are preserved. See [live checks](https://github.com/GirgesAdam/Linka_AI/pull/379/checks) for current head and CI. No merge or deploy.

Three English documents covering delivery, build work packages and acceptance accompany README, architecture and status updates. The owner's UX-01 clarification and delegated test/build order are recorded. Source originals and acceptance statuses are unchanged. Local self-review passed 79/79 via `python -m unittest discover -s tools/agent_v3_eval/tests`, relative link and table checks, contract and coverage inventory checks, and whitespace validation. The pilot workflow, reviewer protection, audio selection, assessment thresholds and integrated evidence remain open.

Always use the live PR head and its checks for a current decision; this status file is a snapshot and must be refreshed when PR or workflow states change.

## Phase 3 sequence and gates

The [delivery review](DELIVERY_PLAN.md) records the delegated sequencing decision and the owner’s Arabizi clarification. The [build packages](BUILD_WORK_PACKAGES.md) and [acceptance plan](ACCEPTANCE_PLAN.md) describe proposed work. The baseline at 37e1a11 passed 79 offline evaluation tests. No integrated V3 runtime exists at that revision.

1. The smoke used 39 Muse requests. USD 0.009160206 is a standard-rate estimate. Actual invoiced cost is unknown. The owner approved USD 5 combined for the ten and the pilot. Preserve a USD 4.50 ceiling for the 90. The 600 has no spending authorization.
2. Review #378, separate fixture wording from verified facts, reconcile the 15 scenarios, review the [domain gaps](PHASE3_CONTRACT_REVIEW.md) and freeze the simulator contracts for evaluation. Runtime adapter verification remains a separate slice obligation.
3. Last environment check recorded main-only branches and no required reviewer. Verify the owner reviewer, manual workflow, spend guard and budget scope before further provider calls. Establish paired audio evidence and owner path selection before P01 voice trials.
4. Suspend the old scripted 90 and 600 sequence. No transfer of budget to diagnostics. Review the independent findings and replay tests in #378 before a new run.
5. Use the scripted backend only for diagnostic checks. Move decisive testing to the isolated integrated runtime, including real database effects.

## Approval boundary

- PR #368, #369 and #370 have been merged as recorded above; those merges do not constitute final architecture approval.
- The corrected architecture was explicitly approved on 2026-12-13. ADR-003..ADR-012 are Accepted; ADR-001 and ADR-002 remain Conditional pending Phase 3 evidence and owner acceptance.
- No 90-case pilot or 600-case benchmark has been run. Native Ember audio input and Voice Transcribe → Ember remain candidates for paired evaluation.
- No Phase 4 implementation, including Slice 0, is authorized.
- No Phase 3 work may change Railway Production, Production secrets, clinic configuration or V3 activation.
- Frozen V2 must not be modified or imported by V3.

V2 remains unchanged.
