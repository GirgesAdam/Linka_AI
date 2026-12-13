# Linka Agent V3 — live status

Last updated: 2026-12-13

| Phase | State | Evidence |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in production | PR #367 merged as `f75198553d05`; Railway tia-api and tia-whatsapp deploys SUCCESS, `/api/v1/health/ready` 200 |
| 2 Architecture | **Full source supplied; final owner approval pending** | The owner-supplied full source export has been inspected. The complete corrected mirror is not yet committed. Final architecture approval has not been recorded; ADR-001..ADR-012 remain Proposed. If approved, ADR-003..ADR-012 become Accepted while ADR-001/002 remain Conditional on Phase 3 evidence. |
| 3 Muse compatibility and benchmark | **Compatibility probe passed; 90-case pilot not started** | Four-request live synthetic-only probe passed 4/4 on 2026-12-13 using `muse-ember-1.1` in GitHub Actions `muse-eval`. Evidence: [PHASE3_MUSE_COMPATIBILITY.md](PHASE3_MUSE_COMPATIBILITY.md), [workflow run #49064020478](https://github.com/GirgesAdam/Linka_AI/actions/runs/49064020478). |
| 4 Vertical slices 0–4 | Not started | Begins only after Phase 3 evidence review and separate owner approval; Slice 0 is part of Phase 4 |
| 5 Verification | Not started | 0 of 305 in-scope BL tests automated; all 305 must pass. 13 voice tests deferred, never counted as passed |
| 6 Release readiness | Not started | No V3 production activation; per-clinic allow-list remains empty by default |
| 7 V2 removal | Not started | Requires V3 success in production and separate owner approval |

## Production and credential facts

- The deployed Phase 1 runtime is disabled for customer-agent replies; no V1/V2 conversational fallback is allowed.
- V2 remains frozen and unchanged.
- PR #369 proposes routing runtime-off inbound conversations to reception. It remains open/draft and is not in production.
- The owner authorized using the existing GitHub `META_MODEL_API_KEY` secret for the isolated Phase 3 evaluation workflow. The value is not readable through the repository integration and must never be logged. Railway secrets have not been changed.
- The owner designated GitHub Actions as the only Muse evaluation environment and prohibited changes or deployments to Railway Production.
- The compatibility workflow has no database, Supabase, Railway, clinic-account or WhatsApp credentials. The four-request probe used synthetic fixtures only.
- The 2026-12-13 probe confirmed the secret was available and masked, scanned the report for the key before upload, and uploaded the sanitized artifact. No customer/business data or business mutation was involved.
- The workflow created a GitHub `muse-eval` environment deployment/status record. This is a GitHub record, not a Railway deployment.
- On the same `main` commit, Railway's `tia-api` and `tia-whatsapp` checks both reported **"No deployment needed - watched paths not modified."** No Railway Production deployment was triggered by PR #370.

## Phase 3 API and live-probe findings

Documentation-level findings for the pinned Meta Model API:

- Muse Ember 1.1 model ID: `muse-ember-1.1`.
- Responses endpoint: `https://api.meta.ai/v1/responses`.
- Function tools are supported on Responses API, using flat tool definitions.
- `tool_choice` supports `auto` only; forced/named tool selection is not supported.
- Strict JSON Schema output uses `text.format` on the Responses API.
- Stateless multi-turn replay can use `store: false` plus `include: ["reasoning.encrypted_content"]`.

The live probe then passed all four checks:

| Check | Result | Latency |
| --- | --- | ---: |
| `responses_api_text` | Passed | 1,912.11 ms |
| `strict_structured_output` | Passed | 1,750.80 ms |
| `strict_function_tool_call` | Passed | 2,287.73 ms |
| `stateless_tool_result_replay` | Passed | 1,711.37 ms |

Recorded usage: 1,334 input tokens, 0 cached input tokens, 553 output tokens, 404 reasoning tokens, 1,887 total tokens. Cost remains unreported because verified Muse pricing is unavailable; no price assumption is permitted.

This is API compatibility evidence only. It does not prove the complete 18-tool agent, Arabic/English task quality, Business Logic v1.7 compliance or single-agent capability. ADR-001 and ADR-002 remain Conditional pending the agreed Phase 3 evaluation and owner review.

## Architecture review corrections

The requested final-review corrections are documented in [ARCHITECTURE_REVIEW_ADDENDUM.md](ARCHITECTURE_REVIEW_ADDENDUM.md); they are not an owner approval:

- Proposal persistence is distinguished from core transactional business mutations and independently authorized operational writes.
- `create_support_request` is assigned to Slice 4; Slice 1 is read-only for business data, with reception handoff as its bounded safety-write exception.
- All 28 owner decisions map to capabilities, applicable domain/state/response mechanisms and tests; dedicated tools are mapped where they exist, not forced onto OD-11 or OD-26.
- ADR-001 and ADR-002 remain conditional Phase 3 gates.
- Slice 0 belongs to Phase 4. PR #366 remains open until its safeguard is implemented there and all four test groups pass.

## Pull request log

| PR | Branch | Base / head evidence | Scope | Merge | Deploy |
| --- | --- | --- | --- | --- | --- |
| #367 | `claude/project-thread-a0alq0` | Merge commit `f7519855` | V1 removal, V2 freeze, disabled runtime facade | Merged 2026-12-12 with owner approval | tia-api and tia-whatsapp SUCCESS |
| #368 | `claude/project-thread-a0alq0` | Base `4ca7c400c7ad`; last verified head before this update `d76897288fd5` (CI 5/5 and Vault 17.6 passed); this correction commit advances the head, so recheck fresh CI. | Architecture documentation, traceability, current-doc index and repository hygiene | Open / Draft; not approved for merge | None |
| #369 | `claude/v3-runtime-off-handoff` | Head `15f42e6c01c2`; CI 5/5 and Vault 17.6 passed | Runtime-off inbound routed to reception handoff, no holding message | Open / Draft; not approved for merge | None |
| #366 | `feat/agent-v3-runtime-isolation-20261212` | Head `03a538f7650a`; backend CI job failed, other CI jobs passed, Vault 17.6 passed | Legacy-reply dispatch safeguard and V3 boundary | Open / Draft; safeguard awaits Slice 0 implementation and four test groups | None |
| #370 | `claude/v3-muse-compatibility-probe` | Merge commit `4ca7c400c7ad` | Isolated Muse API compatibility probe and manual GitHub workflow | Merged 2026-12-13 | Railway reported no deployment needed; watched application paths were unchanged |

PR #370's merge commit passed CI and Vault Financial PostgreSQL 17.6 checks. The manual live compatibility job also passed. PR #368 has been synchronized with `main` and cleaned up: active documentation is indexed in `docs/README.md`, historical V2/provider/UI/operations reports are grouped under `docs/archive/`, and obsolete raw evaluation outputs, patch artifacts and generated test results were removed. The owner-supplied full architecture export is now available for this final correction pass; its full repository mirror remains pending. Root and frontend READMEs state the current runtime boundary. These are documentation/repository-hygiene changes only; no runtime source or business logic changed. PR #368 and #369 were verified 5/5 green at their prior heads; #366 remains open/draft with its backend CI job failing and Vault passing. Recheck live PR heads after this update. None of these PRs is approved for merge.

## Phase 3 sequence and gates

1. The owner-supplied source export has been inspected; commit its complete corrected mirror as `ARCHITECTURE_SPECIFICATION.md` without reconstructing missing sections.
2. Reconcile the corrected 18-tool contracts and owner-decision matrix against the addendum and traceability register; keep all 12 ADRs Proposed until explicit owner approval.
3. After owner approval of architecture and the isolated pilot workflow/secret setup, prepare and run the 90-conversation pilot (15 tasks × 3 phrasings × 2 trials) using synthetic fixtures only.
4. Report actual token usage, verified actual cost (or explicitly state that it cannot be verified), tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
5. Stop for explicit owner Go/No-Go after the 90-case pilot.
6. Run the 600-conversation benchmark (40 tasks × 3 phrasings × 5 trials) only after owner Go.

## Approval boundary

Final architecture approval is pending. If granted, it will authorize Phase 3 evaluation only within the stated safety boundaries. It will not authorize:

- merging PR #368, #369 or #366;
- running the 600-conversation benchmark before the owner's Go decision;
- starting Phase 4 implementation, including Slice 0;
- changing production configuration, deploying, or enabling V3 for any clinic;
- modifying or importing the frozen V2 runtime.

The owner-approved existing `META_MODEL_API_KEY` may be used only by the isolated GitHub Actions `muse-eval` workflow. The key value must never appear in logs or artifacts. Railway secrets remain untouched. Demo Clinic data is reserved for a separately identified integration-test track; no outbound WhatsApp or real payment activity is permitted.

V2 remains unchanged. All remaining PR merges, the 90-case pilot, the 600-case benchmark, Phase 4 implementation, deployments and clinic activation remain subject to their stated gates and approvals.
