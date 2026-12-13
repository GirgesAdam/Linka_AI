# Linka Agent V3 — documentation hub

**Architecture status:** final owner approval pending. No ADR has been accepted yet.

## Canonical source of truth

[`ARCHITECTURE_SPECIFICATION.md`](ARCHITECTURE_SPECIFICATION.md) is the single complete V3 architecture specification. It contains the full capability catalog, all 28 owner decisions, traceability matrix, runtime architecture, tool contracts, write categories and authorization rules, security controls, evaluation plan, ADR-001..ADR-012 and delivery phases.

All requested review corrections are integrated inline in that file. There is no separate architecture addendum. The original Claude artifact is retained only as source provenance; it is not a competing live specification. If a historical document conflicts with the canonical specification, the canonical specification and the approved Business Logic/owner decisions govern.

## Supporting records

| File | Purpose |
| --- | --- |
| `STATUS.md` | Live phase, PR, CI, evaluation and approval status. |
| `traceability.csv` | All 318 documented Business Logic v1.7 acceptance tests mapped to one V3 capability and, where applicable, the owner decisions they prove. 305 are in scope. The 13 voice tests (F-T01..F-T12, E-T25) remain `deferred_owner_decision`, are never counted as passed, and are excluded from the acceptance pass rate. |
| `PHASE3_MUSE_COMPATIBILITY.md` | Evidence from the four-request synthetic Muse compatibility probe. It proves only the tested API operations, not full 18-tool agent quality or architecture acceptance. |

## Architecture in brief

- One Muse Ember 1.1 agent loop (`muse-ember-1.1`, Meta Responses API, no vendor fallback), subject to Phase 3 evaluation and owner approval.
- 18 typed tools. Read operations do not persist state; planning tools persist proposal records only; `execute_proposal` is the only proposal-gated tool for core transactional business mutations. Independently authorized operational writes and the bounded reception handoff have their own contracts and do not require a booking proposal.
- The model interprets intent; deterministic domain services own availability, pricing, authorization, tenant scope, package/Pulse accounting and transactions.
- Code is planned for `backend/app/agent_v3/` and must not import `app.services.agent_v2` or `app.services.agent_v2.runtime_helpers`.
- V3 remains disabled. V2 remains frozen and unchanged.

## Traceability interpretation

All 28 owner decisions map to a capability, the applicable domain rule or state/response mechanism, and acceptance evidence. Dedicated tools are mapped where they exist; OD-11 is enforced through the response contract and OD-26 through the task store/turn interpretation, with no dedicated tools by design.

## Approval status

- Phase 2 architecture approval: **Pending owner decision**.
- ADR-001..ADR-012: **Proposed** pending explicit approval of the canonical specification.
- If the owner approves the architecture, ADR-003..ADR-012 become Accepted; ADR-001 (single-agent/tool boundary) and ADR-002 (Muse provider) remain Conditional until the applicable Phase 3 evidence is reviewed and accepted.
- The successful four-request API compatibility probe is evidence only. It does not itself approve the architecture, ADRs, pilot, full benchmark or Phase 4.

## Delivery gates

1. Review and explicitly approve the corrected canonical architecture specification.
2. After that approval, run the 90-conversation Muse pilot (15 tasks × 3 phrasings × 2 trials) using the isolated GitHub Actions `muse-eval` environment and synthetic fixtures only.
3. Report actual usage, verified cost where available, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
4. Stop for an explicit owner Go/No-Go decision. Do not automatically begin the 600-conversation benchmark.
5. Run the 600-conversation evaluation (40 tasks × 3 phrasings × 5 trials) only after separate owner Go.
6. Phase 4 vertical slices 0–4 require separate authorization. Slice 0 belongs to Phase 4, not Phase 3.

No PR merge, production deployment, V3 clinic activation, Phase 4 implementation or modification/import of frozen V2 is authorized by the compatibility probe or documentation updates.
