# Documentation index

Start here for current guidance. Historical records are kept only where they provide useful audit context.

## Active sources of truth

### Linka Agent V3
- [Canonical Agent V3 architecture specification](agent-v3/ARCHITECTURE_SPECIFICATION.md) — full architecture, all 12 ADRs, tool contracts, write authorization, security, traceability approach, evaluation gates and delivery plan. **Final owner approval is pending.**
- [Agent V3 documentation hub](agent-v3/README.md) — concise navigation and architecture summary.
- [Live V3 status and approval gates](agent-v3/STATUS.md) — current phase, PRs, evidence and explicit owner boundaries.
- [Business Logic v1.7 traceability register](agent-v3/traceability.csv) — all 318 acceptance-test mappings, including the 13 explicitly deferred voice tests.
- [Muse compatibility evidence](agent-v3/PHASE3_MUSE_COMPATIBILITY.md) — isolated four-request synthetic API probe; not proof of full agent quality or architecture acceptance.

The canonical specification contains the corrections inline. There is no separate architecture addendum or parallel V3 architecture document. The original Claude artifact is source provenance only; use the repository copy for current implementation planning and review.

### Platform and operations
- [Platform architecture](ARCHITECTURE.md)
- [Local development](LOCAL_DEVELOPMENT.md)
- [Production domain migration notes](PRODUCTION_DOMAIN_MIGRATION.md)
- [Supabase signup confirmation flow](SUPABASE_SIGNUP_EMAIL_CONFIRMATION.md)
- [Manual Production database attestation runbook](SUPABASE_MANUAL_PRODUCTION_ATTESTATION_RUNBOOK.md) — review-only; not Production execution approval.
- [Recruiter/demo guide](RECRUITER_DEMO.md)

Operationally important runbooks and integration guides also remain beside the code they govern, including `.github/scripts/`, `backend/`, `frontend/` and `n8n/`. Verify their baseline and approvals before use.

## Historical archive

The `archive/` tree is retained for audit/history only:
- `archive/agent-v2/` — historical V2 investigations, regression audits and evaluation summaries. These are not V3 requirements or current architecture.
- `archive/ui-milestones/` — completed UI design/capture snapshots.
- `archive/operations/` — old deployment, staging, migration and dated access-attestation snapshots. Revalidate before any operational use.

Superseded pre-V3 Gemini/provider/orchestrator architecture documents and duplicate V2 architecture blueprints were removed to avoid competing guidance. Archived material is not current implementation guidance and does not authorize changes to frozen V2.

## Documentation rule

Keep current project decisions, architecture, test evidence and approval boundaries in `docs/agent-v3/`. The full architecture specification is the sole architecture source of truth; update it directly when an approved decision changes. Keep live execution state in `STATUS.md`, not in dated duplicate status documents.
