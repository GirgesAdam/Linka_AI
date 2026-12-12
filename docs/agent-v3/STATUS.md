# Linka Agent V3 — live status

Last updated: 2026-12-12

| Phase | State | Evidence |
| --- | --- | --- |
| 0 Investigation | Done | Phase 0 report: https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq |
| 1 Legacy closure | Done, in production | PR #367 merged as `f75198553d05`; Railway tia-api and tia-whatsapp deploys SUCCESS, `/api/v1/health/ready` 200 |
| 2 Architecture | Awaiting owner approval | Spec: https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te; `traceability.csv` (318 tests) |
| 3 Muse benchmark | Not started | Needs a non-production Muse key |
| 4 Vertical slices 0–4 | Not started | — |
| 5 Verification | Not started | 0 of 318 BL tests automated |
| 6 Release readiness | Not started | Production Muse key still staged, not deployed |
| 7 V2 removal | Not started | Requires owner approval after V3 succeeds |

## Production facts

- `AGENT_RUNTIME_MODE=disabled`: no AI replies are sent in production.
- V2 refuses to run unless `AGENT_V2_LIVE_ENABLED` is set (offline benchmarks only).
- Railway has a staged, undeployed `META_MODEL_API_KEY` patch; it is not to be
  deployed without owner approval.

## Pull request log

| PR | Branch | Base SHA | Final SHA | Scope | Tests | Merge | Deploy |
| --- | --- | --- | --- | --- | --- | --- | --- |
| #367 | `claude/project-thread-a0alq0` | `3010e594` | `3b08529d` (merge `f7519855`) | V1 removal, V2 freeze, disabled runtime facade | Local: 3577 passed, 212 skipped, 0 failed; CI: 5/5 green | Merged 2026-12-12 with owner approval | tia-api and tia-whatsapp SUCCESS |
