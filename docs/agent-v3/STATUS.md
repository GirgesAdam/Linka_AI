# Linka Agent V3 — live status

Last updated: 2026-12-13

| Phase | State | Evidence |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in production | PR #367 merged as `f75198553d05`; Railway tia-api and tia-whatsapp deploys SUCCESS, `/api/v1/health/ready` 200 |
| 2 Architecture | Awaiting owner approval | Main spec: https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te; corrected repo addendum: [ARCHITECTURE_REVIEW_ADDENDUM.md](ARCHITECTURE_REVIEW_ADDENDUM.md); all 12 ADRs remain Proposed |
| 3 Muse compatibility and benchmark | Not started | Owner approval of manual workflow and non-production secret required; verify API compatibility, run 90-conversation pilot, report actual cost/results, then stop for explicit owner Go/No-Go before the 600 run |
| 4 Vertical slices 0–4 | Not started | Begins only after Phase 3 gate and separate owner approval; Slice 0 is part of Phase 4 |
| 5 Verification | Not started | 0 of 305 in-scope BL tests automated; all 305 must pass. 13 voice tests deferred, never counted as passed |
| 6 Release readiness | Not started | Production Muse key is not deployed; per-clinic allow-list remains empty by default |
| 7 V2 removal | Not started | Requires V3 success in production and separate owner approval |

## Production facts

- The deployed Phase 1 runtime is disabled for customer-agent replies; no V1/V2 conversational fallback is allowed.
- PR #369 proposes routing runtime-off inbound conversations to reception through an explicit handoff. It remains open/draft and is **not** in production.
- V2 remains frozen and unchanged.
- The staged, undeployed `META_MODEL_API_KEY` patch must not be deployed without owner approval.

## Architecture review corrections

The targeted corrections are documented in [ARCHITECTURE_REVIEW_ADDENDUM.md](ARCHITECTURE_REVIEW_ADDENDUM.md):

- Proposal persistence is distinguished from core transactional business mutations and independently authorized operational writes.
- `create_support_request` is assigned to Slice 4; Slice 1 is read-only for business data, with reception handoff as its bounded safety-write exception.
- All 28 owner decisions map to capabilities, applicable domain/state/response mechanisms and tests; dedicated tools are mapped where they exist, not forced onto OD-11 or OD-26.
- ADR-001 and ADR-002 remain conditional Phase 3 gates; the pilot must be reviewed by the owner before the full benchmark.
- Slice 0 belongs to Phase 4. PR #366 remains open until its safeguard is implemented there and all four test groups pass.

## Pull request log

| PR | Branch | Base SHA | Head / evidence | Scope | Merge | Deploy |
| --- | --- | --- | --- | --- | --- | --- |
| #367 | `claude/project-thread-a0alq0` | `3010e594` | Merge commit `f7519855` | V1 removal, V2 freeze, disabled runtime facade | Merged 2026-12-12 with owner approval | tia-api and tia-whatsapp SUCCESS |
| #368 | `claude/project-thread-a0alq0` | `f7519855` | Updated by this documentation review; use the live PR head SHA. Prior reviewed head `c143e222` had 5/5 CI checks; CI must be checked again on the updated head. | Docs, traceability and architecture review addendum | Open / Draft; not approved or merged | None |
| #369 | `claude/v3-runtime-off-handoff` | `f7519855` | `15f42e6c`; CI 5/5 green, including PostgreSQL 17.6 | Runtime-off inbound routed to reception handoff, no holding message | Open / Draft; not approved or merged | None |
| #366 | Original V3-boundary branch | See PR #366 | Open / Draft; safeguard still awaits Slice 0 implementation and four test groups | Legacy-reply dispatch safeguard and V3 boundary | Open / Draft; do not merge or close yet | None |

## Approval boundary

This status page and the review addendum are documentation only. They do not authorize merging PR #368, #369 or #366, running Muse evaluations, adding/deploying secrets, starting Phase 4, changing production configuration, deploying, enabling V3 for a clinic, or modifying V2. Each remains subject to the owner's separate explicit approval.
