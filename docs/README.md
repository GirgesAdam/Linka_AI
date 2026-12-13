# Documentation index

This folder has one active entry point for each subject. Start here instead of browsing old task reports.

## Active sources of truth

### Linka Agent V3
- [Agent V3 documentation hub](agent-v3/README.md) — current architecture overview and document map.
- [Live V3 status and approval gates](agent-v3/STATUS.md) — current phase, PRs, evidence and explicit owner boundaries.
- [Architecture source export](https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te) — owner-supplied full specification; its repository mirror is pending.
- [Architecture review addendum](agent-v3/ARCHITECTURE_REVIEW_ADDENDUM.md) — requested final-review corrections to write authority, slices, decision traceability and Phase 3; not an approval record.
- [Muse compatibility evidence](agent-v3/PHASE3_MUSE_COMPATIBILITY.md) — the isolated 4/4 synthetic API probe.
- [Business Logic v1.7 traceability register](agent-v3/traceability.csv) — canonical acceptance-test mapping.

**Important:** the owner has supplied the exact full source export in the current project conversation, and it has been inspected. The complete repository mirror is still pending; do not reconstruct missing source sections from summaries. Final architecture approval has not been recorded.

### Platform and operations
- [Platform architecture](ARCHITECTURE.md)
- [Local development](LOCAL_DEVELOPMENT.md)
- [Production domain migration notes](PRODUCTION_DOMAIN_MIGRATION.md)
- [Supabase signup confirmation flow](SUPABASE_SIGNUP_EMAIL_CONFIRMATION.md)
- [Manual Production database attestation runbook](SUPABASE_MANUAL_PRODUCTION_ATTESTATION_RUNBOOK.md) — review-only; not Production execution approval.
- [Recruiter/demo guide](RECRUITER_DEMO.md)
- Historical member-role/appointment lookup attestation is retained under `archive/operations/`.

Operationally important runbooks and integration guides also remain beside the code they govern, including `.github/scripts/`, `backend/`, `frontend/` and `n8n/`. Verify their baseline and approvals before use.

## Historical archive

The `archive/` tree is retained for audit/history only:
- `archive/agent-v2/` — retired V2 investigations, response-contract audits and evaluation summaries.
- `archive/legacy-backend/` — superseded provider/orchestrator and milestone notes.
- `archive/ui-milestones/` — completed UI design/capture snapshots.
- `archive/operations/` — old deployment/staging/migration procedures whose baselines must not be assumed current.

Archived material is **not** current implementation guidance, not a V3 requirement, and not authority to change frozen V2. Do not copy old V2 architecture, Gemini provider assumptions, historical task branches or old migration baselines into V3.

## Documentation rule

Keep current project decisions, architecture, test evidence and approval boundaries in `docs/agent-v3/`. Add a historical report to the archive only when it preserves useful audit evidence; do not add another dated status snapshot when the live `STATUS.md` can be updated.
