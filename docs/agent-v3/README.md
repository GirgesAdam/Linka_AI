# Linka Agent V3 — architecture (proposed, awaiting owner approval)

The full specification, with the capability catalog, decision traceability, tool
contracts, security mapping, evaluation strategy and ADR-001..ADR-012, is the
Claude Doc "Linka Agent V3 – Architecture specification and ADRs":
https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te

This folder holds the parts that tooling and CI need:

| File | Purpose |
| --- | --- |
| `traceability.csv` | All 318 documented Business Logic v1.7 acceptance tests, each mapped to one V3 capability and to the owner decisions (OD-01..OD-27, OD-08a) it proves. 305 are in scope: their `status` moves from `not_implemented` to `automated` or `manual_recorded` as slices land, and Phase 5 requires all 305 to pass. The 13 voice tests (F-T01..F-T12, E-T25) have status `deferred_owner_decision`: speech-to-text is deferred, incoming voice notes are routed to reception, and these tests are never counted as passed or included in the acceptance pass rate. Their `scenario_ar`/`expected_ar` text is kept verbatim from the BL document. |
| `STATUS.md` | Live project status, updated with every V3 pull request. |

## Architecture in brief

- One Muse Ember 1.1 agent loop (`muse-ember-1.1`, Meta Responses API, no vendor
  fallback) that interprets natural language and acts only through typed tools.
- 18 tools in four tiers: read, plan (builds a proposal, no business write),
  one high-risk write (`execute_proposal`), medium writes (attendance,
  support request, follow-up, contact preference) and the always-allowed
  reception handoff.
- A tool gate maps context references to real IDs inside the workspace and
  verified patient, enforces risk tiers, and rechecks proposal facts, approval
  evidence and human ownership before any write.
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
