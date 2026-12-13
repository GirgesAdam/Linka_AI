# Linka Agent V3 — architecture (owner-approved; ADR-001/002 conditional on Phase 3)

## Canonical specification status

The complete source specification, including the capability catalog, decision traceability, tool contracts, security mapping, evaluation strategy and ADR-001..ADR-012, is currently held in the Claude artifact:

https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te

**This repository does not yet contain a complete verbatim mirror of that source specification.** This README, the review addendum and the traceability register are the repository's available reviewed materials; they must not be mistaken for the full architecture document.

The consolidation target is `docs/agent-v3/ARCHITECTURE_SPECIFICATION.md`. It must be populated from an exact export of the source artifact, preserving all ADRs, capabilities, tool contracts, security rules, evaluation design and decision records. The owner-approved corrections in `ARCHITECTURE_REVIEW_ADDENDUM.md` override only the specific points they explicitly correct. Do not reconstruct missing source sections from summaries or assumptions.

The repo's targeted corrections to write authority, Slice 1, decision traceability, the Muse gate and phase boundaries are recorded in [`ARCHITECTURE_REVIEW_ADDENDUM.md`](ARCHITECTURE_REVIEW_ADDENDUM.md). The owner approved the architecture on 2026-12-13. ADR-003..ADR-012 are Accepted; ADR-001 and ADR-002 remain conditional on Phase 3 evidence.

## Repository documents

| File | Purpose |
| --- | --- |
| `ARCHITECTURE_SPECIFICATION.md` | Target canonical full specification; pending exact source export. |
| `traceability.csv` | All 318 documented Business Logic v1.7 acceptance tests, each mapped to one V3 capability and, where applicable, the owner decisions (OD-01..OD-27, OD-08a) it proves. 305 are in scope: their `status` moves from `not_implemented` to `automated` or `manual_recorded` as slices land, and Phase 5 requires all 305 to pass. The 13 voice tests (F-T01..F-T12, E-T25) have status `deferred_owner_decision`: speech-to-text is deferred, incoming voice notes are routed to reception, and these tests are never counted as passed or included in the acceptance pass rate. Their `scenario_ar`/`expected_ar` text is kept verbatim from the BL document. |
| `STATUS.md` | Live project status, updated with every V3 pull request and verified evaluation run. |
| `ARCHITECTURE_REVIEW_ADDENDUM.md` | Corrected interpretation of write categories, operational authorization, Slice 1, decision traceability, Phase 3 gates and phase/PR boundaries. |
| `PHASE3_MUSE_COMPATIBILITY.md` | Recorded evidence from the four-request synthetic Muse compatibility probe. |

## Architecture in brief

- One Muse Ember 1.1 agent loop (`muse-ember-1.1`, Meta Responses API, no vendor fallback) that interprets natural language and acts only through typed tools. The actual API compatibility and single-agent capability remain Phase 3 gates.
- 18 tools in four risk tiers. Read tools do not persist state; plan tools persist proposal records only; `execute_proposal` is the only proposal-gated tool for core transactional business mutations. Separately authorized operational writes (attendance, support tasks, follow-ups, contact preferences and reception handoff) have their own narrow contracts and do not require a booking proposal. See the addendum for the complete classification.
- A tool gate maps context references to real IDs inside the workspace and verified patient, enforces risk tiers, and rechecks proposal facts, approval evidence and human ownership before proposal execution.
- Deterministic domain modules own availability, money, policy and transactions. New modules: `doctor_selection` (I4), `branch_selection` (I5), `device_resolution` (OD-08/08a), `availability_windows` (OD-25), `visit_planning` (OD-14/22), `visit_groups` (rebuilt as a new service; V2's own code is left unchanged).
- Code lives in `backend/app/agent_v3/` and never imports `app.services.agent_v2` or `app.services.agent_v2.runtime_helpers`.
- Rollout through `AGENT_RUNTIME_MODE` (today `disabled`) plus a per-workspace allow-list; V2 stays frozen and unchanged until Phase 7.

## Capability IDs used in `traceability.csv`

A1 turn understanding and task state · A2 voice notes and media (voice routed to reception; speech-to-text deferred) · A3 template and outbound replies · B1 customer identity and history · B2 clinic knowledge · C1 inquiry and service discovery · D1 branch resolution · D2 availability · D3 booking plan · D4 booking execution · D5 appointment lookup and attendance · D6 reschedule · D7 service change · D8 cancellation · E1 packages, Pulse and finance · F1 reminders, notifications, follow-ups · G1 complaints and support · H1 consent and outreach · I1 reception handoff · X1 tenant and patient isolation · X2 idempotency, single flight, ownership races · X3 model failure and injection defence · X4 external clinic authority.

## Traceability interpretation

All 28 owner decisions map to a capability, an applicable domain rule or state/response mechanism, and acceptance evidence. A dedicated tool is mapped where one exists; not every decision requires a dedicated tool. In particular, OD-11 is enforced by the response contract (MD-T08), and OD-26 by the V3 task store/turn interpretation (I17-T01–I17-T20). The decision-level matrix and write/authorization details are in the addendum.

## Approval status

- Architecture approved by the owner on 2026-12-13.
- ADR-003..ADR-012: Accepted.
- ADR-001 (Single Agent / 18 tools) and ADR-002 (Muse provider): Conditional until Phase 3 evidence is reviewed and accepted.

## Delivery gates

Phase 3 is the Muse API-compatibility and evaluation gate. Its order is:

1. Complete the four-request live API compatibility probe using synthetic fixtures only. **Completed successfully on 2026-12-13;** see [`PHASE3_MUSE_COMPATIBILITY.md`](PHASE3_MUSE_COMPATIBILITY.md).
2. Use the compatibility evidence and the exact approved 18-tool contracts from the full source specification to prepare the 90-conversation pilot (15 tasks × 3 phrasings × 2 trials). The pilot has not yet run.
3. Report actual token usage, verified pricing/cost where available, tool-call and argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
4. Stop for an explicit owner Go/No-Go decision. Do not automatically begin the 600-conversation benchmark.
5. Run the 600-conversation evaluation (40 tasks × 3 phrasings × 5 trials) only after explicit owner Go.

The manual compatibility workflow is available on `main` through PR #370 and is restricted to GitHub Actions and the `muse-eval` environment. It is workflow-dispatch only, requires explicit confirmation inputs, uses synthetic fixtures, and has no database, Supabase, Railway or WhatsApp credentials. The 2026-12-13 run did not trigger a Railway deployment; Railway reported that the watched application paths were not modified.

Phase 4 contains vertical slices 0–4, beginning with Slice 0. Phase 4 implementation, the 600-conversation benchmark, production deployment and clinic activation each remain subject to their own explicit owner approval. Neither the successful four-request probe nor this documentation PR authorizes them.
