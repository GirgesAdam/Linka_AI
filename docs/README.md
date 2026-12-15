# Documentation index

Start here for current guidance. Historical records are retained for audit context and are not current implementation authority where they conflict with dated owner decisions.

## Active sources of truth

### Linka Agent V3
- [Canonical Agent V3 architecture specification](agent-v3/ARCHITECTURE_SPECIFICATION.md) — current single-agent architecture and the 14 December owner-approved scope.
- [Owner scope amendment](agent-v3/OWNER_SCOPE_AMENDMENT_2026-12-14.md) and [BL amendments](agent-v3/BL_AMENDMENTS.md) — controlling product decisions and overrides.
- [Agent V3 documentation hub](agent-v3/README.md) — current navigation and boundaries.
- [Delivery plan](agent-v3/DELIVERY_PLAN.md) and [build work packages](agent-v3/BUILD_WORK_PACKAGES.md) — implementation sequence and exit criteria.
- [Acceptance plan](agent-v3/ACCEPTANCE_PLAN.md) and [revised 24-case pilot matrix](agent-v3/PHASE3_PILOT_MATRIX.md) — evidence and release gates.
- [Target 13-tool inventory](agent-v3/V3_TOOL_SURFACE_TARGET_13.json) and [tool contract plan](agent-v3/V3_TOOL_CONTRACTS.md) — planning-only target. The active V3_TOOL_CONTRACTS.json remains the old 18-tool runtime-loaded draft until WP-13 updates the contract and code together.
- [Scope-reset traceability crosswalk](agent-v3/traceability_scope_reset.csv) — 318 source acceptance cases classified under the amended Agent/staff/template scope plus 20 new owner-scope cases.
- [Original traceability baseline](agent-v3/traceability.csv) — historical 318-row source register used by the current legacy scorer; not the revised Agent-only denominator.
- [Live V3 status](agent-v3/STATUS.md) and [session handoff](agent-v3/SESSION_HANDOFF.md) — actual implementation state, PRs, evidence and next authorized work.
- [Muse compatibility evidence](agent-v3/PHASE3_MUSE_COMPATIBILITY.md) — historical four-request text/API probe only; not acceptance of the amended runtime or Voice Transcribe path.

The source Business Logic v1.7 and Engineering Plan v1.0 are preserved byte-for-byte under agent-v3/source/. The dated owner amendments control where they explicitly change earlier Agent behavior. The original eight-tool W2 runner and pilot fixture remain historical offline evidence and must not be dispatched against the amended target.

### Platform and operations
- [Platform architecture](ARCHITECTURE.md)
- [Local development](LOCAL_DEVELOPMENT.md)
- [Production domain migration notes](PRODUCTION_DOMAIN_MIGRATION.md)
- [Supabase signup confirmation flow](SUPABASE_SIGNUP_EMAIL_CONFIRMATION.md)
- [Manual Production database attestation runbook](SUPABASE_MANUAL_PRODUCTION_ATTESTATION_RUNBOOK.md) — review-only; not Production execution approval.
- [Recruiter/demo guide](RECRUITER_DEMO.md)

Operationally important runbooks and integration guides also remain beside the code they govern, including .github/scripts/, backend/, frontend/ and n8n/. Verify their baseline and approvals before use.

## Historical archive

The archive/ tree is retained for audit/history only:
- archive/agent-v2/ — historical V2 investigations, regression audits and evaluation summaries. These are not V3 requirements or current architecture.
- archive/ui-milestones/ — completed UI design/capture snapshots.
- archive/operations/ — old deployment, staging, migration and dated access-attestation snapshots. Revalidate before any operational use.

Superseded pre-V3 provider/orchestrator documents and duplicate V2 architecture blueprints are historical only. Archived material is not current implementation guidance and does not authorize changes to frozen V2.

## Documentation rule

Keep current project decisions, architecture, test evidence and approval boundaries in docs/agent-v3/. The full architecture specification is the canonical architecture source; update it when an approved decision changes. Keep live execution state in STATUS.md and resume guidance in SESSION_HANDOFF.md. Preserve immutable source documents and historical evidence; label superseded assumptions instead of silently rewriting their historical findings.
