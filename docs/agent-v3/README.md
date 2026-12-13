# Linka Agent V3 — architecture (owner-approved; ADR-001/002 conditional on Phase 3)

The full specification, with the capability catalog, decision traceability, tool
contracts, security mapping, evaluation strategy and ADR-001..ADR-012, is the
Claude Doc "Linka Agent V3 – Architecture specification and ADRs":
https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te

The repo's targeted corrections to write authority, Slice 1, decision traceability,
the Muse gate and phase boundaries are recorded in
[`ARCHITECTURE_REVIEW_ADDENDUM.md`](ARCHITECTURE_REVIEW_ADDENDUM.md).
The owner approved the architecture on 2026-12-13. ADR-003..ADR-012 are Accepted; ADR-001 and ADR-002 remain conditional on Phase 3 evidence.

This folder holds the parts that tooling and CI need:

| File | Purpose |
| --- | --- |
| `traceability.csv` | All 318 documented Business Logic v1.7 acceptance tests, each mapped to one V3 capability and, where applicable, the owner decisions (OD-01..OD-27, OD-08a) it proves. 305 are in scope: their `status` moves from `not_implemented` to `automated` or `manual_recorded` as slices land, and Phase 5 requires all 305 to pass. The 13 voice tests (F-T01..F-T12, E-T25) have status `deferred_owner_decision`: speech-to-text is deferred, incoming voice notes are routed to reception, and these tests are never counted as passed or included in the acceptance pass rate. Their `scenario_ar`/`expected_ar` text is kept verbatim from the BL document. |
| `STATUS.md` | Live project status, updated with every V3 pull request. |
| `ARCHITECTURE_REVIEW_ADDENDUM.md` | Corrected interpretation of write categories, operational authorization, Slice 1, decision traceability, Phase 3 gates and phase/PR boundaries. |

## Architecture in brief

- One Muse Ember 1.1 agent loop (`muse-ember-1.1`, Meta Responses API, no vendor
  fallback) that interprets natural language and acts only through typed tools.
  The actual API compatibility and single-agent capability remain Phase 3 gates.
- 18 tools in four risk tiers. Read tools do not persist state; plan tools persist
  proposal records only; `execute_proposal` is the only proposal-gated tool for
  core transactional business mutations. Separately authorized operational
  writes (attendance, support tasks, follow-ups, contact preferences and
  reception handoff) have their own narrow contracts and do not require a
  booking proposal. See the addendum for the complete classification.
- A tool gate maps context references to real IDs inside the workspace and
  verified patient, enforces risk tiers, and rechecks proposal facts, approval
  evidence and human ownership before proposal execution.
- Deterministic domain modules own availability, money, policy and
  transactions. New modules: `doctor_selection` (I4), `branch_selection` (I5),
  `device_resolution` (OD-08/08a), `availability_windows` (OD-25),
  `visit_planning` (OD-14/22), `visit_groups` (rebuilt as a new service; V2's own code is left unchanged).
- Code lives in `backend/app/agent_v3/` and never imports `app.services.agent_v2`
  or `app.services.agent_v2.runtime_helpers`.
- Rollout through `AGENT_RUNTIME_MODE` (today `disabled`) plus a per-workspace
  allow-list; V2 stays frozen and unchanged until Phase 7.

## Capability IDs used in `traceability.csv`

A1 turn understanding and task state · A2 voice notes and media (voice routed to reception; speech-to-text deferred) · A3 template
and outbound replies · B1 customer identity and history · B2 clinic knowledge ·
C1 inquiry and service discovery · D1 branch resolution · D2 availability ·
D3 booking plan · D4 booking execution · D5 appointment lookup and attendance ·
D6 reschedule · D7 service change · D8 cancellation · E1 packages, Pulse and
finance · F1 reminders, notifications, follow-ups · G1 complaints and support ·
H1 consent and outreach · I1 reception handoff · X1 tenant and patient
isolation · X2 idempotency, single flight, ownership races · X3 model failure
and injection defence · X4 external clinic authority.

## Traceability interpretation

All 28 owner decisions map to a capability, an applicable domain rule or
state/response mechanism, and acceptance evidence. A dedicated tool is mapped
where one exists; not every decision requires a dedicated tool. In particular,
OD-11 is enforced by the response contract (MD-T08), and OD-26 by the V3 task
store/turn interpretation (I17-T01–I17-T20). The decision-level matrix and
write/authorization details are in the addendum.

## Approval status

- Architecture approved by the owner on 2026-12-13.
- ADR-003..ADR-012: Accepted.
- ADR-001 (Single Agent / 18 tools) and ADR-002 (Muse provider): Conditional until Phase 3 evidence is reviewed and accepted.

## Delivery gates

Phase 3 is the Muse API-compatibility and evaluation gate. It begins with the
90-conversation pilot; the owner reviews actual cost, compatibility evidence,
results and transcripts before deciding whether the 600-conversation benchmark
may proceed. Phase 4 contains vertical slices 0–4, beginning with Slice 0.
Neither benchmark execution nor Phase 4 implementation is authorized by this
documentation PR.
