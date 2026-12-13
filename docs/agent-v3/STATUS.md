# Linka Agent V3 — live status

Last updated: 2026-12-13

| Phase | State | Evidence |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in production | PR #367 merged as `f75198553d05`; Railway tia-api and tia-whatsapp deploys SUCCESS, `/api/v1/health/ready` 200 |
| 2 Architecture | **Owner-approved** | Owner approved final architecture on 2026-12-13. ADR-003..ADR-012 Accepted; ADR-001/002 Conditional on Phase 3 evidence. Main spec: https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te |
| 3 Muse compatibility and benchmark | **In progress — preparation** | PR #370 prepares an isolated synthetic-only compatibility probe. Static validation passed on the code commit; current full CI and Vault PostgreSQL checks are pending. No live Muse request has been sent yet. |
| 4 Vertical slices 0–4 | Not started | Begins only after Phase 3 evidence and separate owner approval; Slice 0 is part of Phase 4 |
| 5 Verification | Not started | 0 of 305 in-scope BL tests automated; all 305 must pass. 13 voice tests deferred, never counted as passed |
| 6 Release readiness | Not started | No V3 production activation; per-clinic allow-list remains empty by default |
| 7 V2 removal | Not started | Requires V3 success in production and separate owner approval |

## Production and credential facts

- The deployed Phase 1 runtime is disabled for customer-agent replies; no V1/V2 conversational fallback is allowed.
- V2 remains frozen and unchanged.
- PR #369 proposes routing runtime-off inbound conversations to reception. It remains open/draft and is not in production.
- The owner authorized using the existing GitHub `META_MODEL_API_KEY` secret for the isolated Phase 3 evaluation workflow. The value is not readable through the repository integration and must never be logged. Railway secrets have not been changed.
- The compatibility workflow does not access a database, Supabase, Railway, a clinic account or WhatsApp.
- The initial compatibility probe and model-only pilot use synthetic fixtures. Demo Clinic data is reserved for a separately identified integration-test track; no outbound WhatsApp or real payment activity is permitted.

## Phase 3 API findings

Current official Meta Model API documentation confirms:

- Muse Ember 1.1 model ID: `muse-ember-1.1`.
- Responses endpoint: `https://api.meta.ai/v1/responses`.
- Function tools are supported on Responses API, using flat tool definitions.
- `tool_choice` supports `auto` only; forced/named tool selection is not supported.
- Strict JSON Schema output uses `text.format` on the Responses API.
- Stateless multi-turn replay can use `store: false` plus `include: ["reasoning.encrypted_content"]`.

These are documentation-level compatibility findings only. Actual authentication, model availability for this key, tool round trips, strict schema behavior, usage and latency still require a live probe.

## Architecture review corrections

The approved architecture clarifications are documented in [ARCHITECTURE_REVIEW_ADDENDUM.md](ARCHITECTURE_REVIEW_ADDENDUM.md):

- Proposal persistence is distinguished from core transactional business mutations and independently authorized operational writes.
- `create_support_request` is assigned to Slice 4; Slice 1 is read-only for business data, with reception handoff as its bounded safety-write exception.
- All 28 owner decisions map to capabilities, applicable domain/state/response mechanisms and tests; dedicated tools are mapped where they exist, not forced onto OD-11 or OD-26.
- ADR-001 and ADR-002 remain conditional Phase 3 gates.
- Slice 0 belongs to Phase 4. PR #366 remains open until its safeguard is implemented there and all four test groups pass.

## Pull request log

| PR | Branch | Base SHA | Head / evidence | Scope | Merge | Deploy |
| --- | --- | --- | --- | --- | --- | --- |
| #367 | `claude/project-thread-a0alq0` | `3010e594` | Merge commit `f7519855` | V1 removal, V2 freeze, disabled runtime facade | Merged 2026-12-12 with owner approval | tia-api and tia-whatsapp SUCCESS |
| #368 | `claude/project-thread-a0alq0` | `f7519855` | Owner approval recorded in docs; latest CI must be checked on live PR head | Docs, traceability and architecture review addendum | Open / Draft; not approved for merge | None |
| #369 | `claude/v3-runtime-off-handoff` | `f7519855` | `15f42e6c`; prior CI 5/5 green, including PostgreSQL 17.6 | Runtime-off inbound routed to reception handoff, no holding message | Open / Draft; not approved for merge | None |
| #366 | `feat/agent-v3-runtime-isolation-20261212` | `3010e594` | `03a538f7` | Legacy-reply dispatch safeguard and V3 boundary | Open / Draft; safeguard awaits Slice 0 implementation and four test groups | None |
| #370 | `claude/v3-muse-compatibility-probe` | `f7519855` | `069027bc`; compatibility static-validation passed; full CI and Vault PostgreSQL checks pending | Isolated Muse API compatibility probe and manual GitHub workflow | Open / Draft; do not merge without explicit approval | None |

## Phase 3 sequence and gates

1. Complete CI on PR #370 and review the workflow/security boundary.
2. Make the manual workflow available only after the owner separately approves its merge and any resulting Railway redeployment.
3. Run the four-request compatibility probe using the existing GitHub secret and synthetic fixtures only.
4. Obtain the exact approved Phase 3 handover / 18-tool contracts, then prepare the 90-conversation pilot (15 tasks × 3 phrasings × 2 trials).
5. Stop for explicit owner Go/No-Go after reporting results and actual usage/cost.
6. Run the 600-conversation benchmark only after owner Go.

## Approval boundary

Architecture approval does not authorize merging PR #368, #369, #366 or #370. Phase 3 evaluation is authorized in principle, but no live Muse request has run yet. The workflow merge may trigger Railway auto-deployment and therefore needs separate explicit approval. No 600-conversation run before owner Go. No Phase 4 implementation, production deployment, V3 activation or modification of frozen V2 without separate explicit authorization.
