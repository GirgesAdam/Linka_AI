# Linka Agent V3 — live status

Last verified: 2026-12-13 (UTC+02:00)

## Phase and approval status

| Phase | State | Evidence / gate |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in Production | PR #367 merged as `f75198553d05`; V1 removed, V2 frozen, customer-facing AI-agent replies disabled. |
| 2 Architecture | **Pending final owner approval** | The complete corrected specification is now mirrored at [ARCHITECTURE_SPECIFICATION.md](ARCHITECTURE_SPECIFICATION.md). All ADRs remain Proposed until explicit approval. |
| 3 Muse compatibility and benchmark | **API compatibility probe passed; 90-case pilot not started** | Four-request synthetic-only probe passed 4/4 on 2026-12-13. Evidence: [PHASE3_MUSE_COMPATIBILITY.md](PHASE3_MUSE_COMPATIBILITY.md), [workflow run #49064020478](https://github.com/GirgesAdam/Linka_AI/actions/runs/49064020478). The pilot requires architecture approval and the approved workflow/secret boundary. |
| 4 Vertical slices 0–4 | Not started | Begins only after Phase 3 evidence review and separate owner authorization. Slice 0 is part of Phase 4. |
| 5 Verification | Not started | 0 of 305 in-scope BL tests implemented/verified for V3; all 305 must pass. The 13 voice tests remain deferred and are never counted as passed. |
| 6 Release readiness | Not started | No V3 Production activation; per-clinic allow-list remains empty by default. |
| 7 V2 removal | Not started | Requires V3 success in Production and separate owner approval. |

## Canonical documents

- [Full architecture specification](ARCHITECTURE_SPECIFICATION.md) — sole V3 architecture source of truth; approval pending.
- [Traceability register](traceability.csv) — 318 test rows, 305 in scope and 13 deferred voice tests.
- [Muse compatibility evidence](PHASE3_MUSE_COMPATIBILITY.md) — four-request synthetic API probe.
- [Documentation index](../README.md).

There is no separate architecture addendum. The corrections are integrated into the canonical specification.

## Production and credential boundaries

- The deployed Phase 1 runtime is disabled for customer-agent replies; no V1/V2 conversational fallback is allowed.
- V2 remains frozen and unchanged.
- PR #369 proposes routing runtime-off inbound conversations to reception. It remains open/draft and is not in Production.
- The existing `META_MODEL_API_KEY` is authorized only for the isolated GitHub Actions `muse-eval` evaluation workflow. Its value must never be logged or included in artifacts. Railway secrets remain untouched.
- GitHub Actions is the only Muse evaluation environment. Do not change or deploy Railway Production for this work.
- The compatibility workflow has no database, Supabase, Railway, clinic-account or WhatsApp credentials. The four-request probe used synthetic fixtures only.
- The run created a GitHub `muse-eval` environment deployment/status record. This is a GitHub record, not a Railway deployment.
- Railway's `tia-api` and `tia-whatsapp` checks on the probe commit both reported **"No deployment needed - watched paths not modified."** No Railway Production deployment was triggered by PR #370.

## Phase 3 API and live-probe findings

- Muse Ember 1.1 model ID: `muse-ember-1.1`.
- Responses endpoint: `https://api.meta.ai/v1/responses`.
- The four-request probe passed text response, strict structured output, strict function-tool call and stateless tool-result replay.
- The provider supports `tool_choice: auto` only; forced/named tool selection was not established.
- Recorded usage: 1,334 input tokens, 0 cached input tokens, 553 output tokens, 404 reasoning tokens, 1,887 total tokens.
- Cost remains unreported because verified Muse pricing is unavailable; do not assume a price.

This proves the tested API operations only. It does not prove complete 18-tool agent quality, Arabic/English task performance, Business Logic v1.7 compliance or single-agent architecture acceptance.

## Pull request status

| PR | Scope | Current state | Boundary |
| --- | --- | --- | --- |
| [#368](https://github.com/GirgesAdam/Linka_AI/pull/368) | Canonical architecture, traceability, documentation index and repository hygiene | Merged 2026-12-13; merge commit `915722c782afb4b232e58d16ba1870a52b84a1fb`; pre-merge checks 5/5 passed | Documentation-only merge; does not constitute final architecture approval or authorize Phase 3 pilot / Phase 4. |
| [#369](https://github.com/GirgesAdam/Linka_AI/pull/369) | Runtime-off inbound reception handoff, no holding message | Open / Draft; latest verified CI and Vault Financial checks passed 5/5 | Not in Production; do not merge without separate owner approval. |
| [#366](https://github.com/GirgesAdam/Linka_AI/pull/366) | Permanent legacy-reply dispatch safeguard | Open / Draft; backend CI failure remains; Vault Financial PostgreSQL 17.6 passed | Keep open until Slice 0 implements the safeguard and all four required test groups pass. |

Always use the live PR head and its checks for a current decision; this status file intentionally avoids duplicating commit SHAs that become stale as documentation commits land.

## Phase 3 sequence and gates

1. Owner reviews and explicitly approves the corrected canonical architecture specification.
2. Confirm the isolated workflow/secret boundary is still intact before the pilot; do not expose the key.
3. Run the 90-conversation pilot (15 tasks × 3 phrasings × 2 trials) with synthetic fixtures only.
4. Report usage, verified cost where available, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
5. Stop for explicit owner Go/No-Go after the pilot.
6. Run the 600-conversation benchmark (40 tasks × 3 phrasings × 5 trials) only after owner Go.

## Approval boundary

The corrected specification is presented for final owner approval; approval has not yet been recorded. Until then:

- All ADRs remain Proposed.
- PR #368 was separately approved and merged as a documentation-only change (merge commit `915722c782afb4b232e58d16ba1870a52b84a1fb`); this does not constitute architecture approval. No merge of PR #369 or #366 is authorized.
- No 90-case pilot or 600-case benchmark is authorized by this documentation update alone.
- No Phase 4 implementation is authorized.
- No Production configuration change, deployment or V3 clinic activation is authorized.
- Frozen V2 must not be modified or imported by V3.

If the owner approves the architecture, ADR-003..ADR-012 become Accepted; ADR-001 and ADR-002 remain Conditional pending Phase 3 evidence and explicit owner acceptance. PR merges, the pilot, the 600-case benchmark, Phase 4 implementation, deployments and clinic activation retain their separate gates.

V2 remains unchanged.
