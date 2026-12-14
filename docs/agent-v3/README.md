# Linka Agent V3 — documentation hub

**Architecture status:** owner-approved 2026-12-13. ADR-003..ADR-012 Accepted; ADR-001 and ADR-002 Conditional pending Phase 3 evidence.

## Canonical source of truth

The source documents under [`source/`](source/) define the authoritative product and engineering inputs:

- [Business Logic v1.7](source/Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md) is the highest-authority product-behavior contract: 28 owner decisions and the acceptance suite. The technical architecture must not silently override it.
- [Engineering Plan v1.0](source/Linka_Agent_V3_Complete_Engineering_Execution_Plan_AR_v1.0.md) defines the engineering delivery plan and remains subordinate to Business Logic v1.7.
- [`ARCHITECTURE_SPECIFICATION.md`](ARCHITECTURE_SPECIFICATION.md) is the canonical technical architecture: capability catalog, runtime design, tool surface, write categories, authorization rules, security controls, evaluation plan, ADR-001..ADR-012 and delivery phases. It must remain consistent with the higher-authority product contract.

All requested architecture review corrections are integrated inline in that file. There is no separate architecture addendum. The original Claude artifact is retained only as source provenance, not as a competing live specification. Cross-document conflicts are recorded in [`SOURCE_DOCUMENT_REVIEW.md`](SOURCE_DOCUMENT_REVIEW.md) and must be resolved explicitly rather than silently choosing a lower-authority source.

## Supporting records

| File | Purpose |
| --- | --- |
| `STATUS.md` | Live phase, PR, CI, evaluation and approval status. |
| `traceability.csv` | All 318 Business Logic v1.7 acceptance tests are in scope and mapped to a V3 capability. The 13 voice/media cases (F-T01..F-T12, E-T25) are not deferred; they remain `not_implemented` until verified evidence exists. |
| `PHASE3_MUSE_COMPATIBILITY.md` | Evidence from the four-request synthetic Muse compatibility probe. It proves only the tested API operations, not full 18-tool agent quality or architecture acceptance. |
| `PHASE3_PILOT_MATRIX.md` | Preparation-only 90-conversation pilot design; it does not authorize a live run. |
| `SOURCE_DOCUMENT_REVIEW.md` | Cross-document findings, OD-13 correction, audio-provider research, domain-interface inventory and remaining review gates. |
| `V3_TOOL_CONTRACTS.md` / `V3_TOOL_CONTRACTS.json` | Draft human-readable and machine-readable input/result schemas for all 18 tools; pending exact adapter/domain review. |

## Architecture in brief

- One Muse Ember 1.1 agent loop (`muse-ember-1.1`, Meta Responses API, no vendor fallback), subject to Phase 3 evidence for ADR-001/ADR-002 acceptance.
- 18 typed tools with draft strict input/result schemas in V3_TOOL_CONTRACTS.json. Read operations do not persist state; planning tools persist proposal records only; `execute_proposal` is the only proposal-gated tool for core transactional business mutations. Independently authorized operational writes and the bounded reception handoff have their own contracts and do not require a booking proposal.
- The model interprets intent; deterministic domain services own availability, pricing, authorization, tenant scope, package/Pulse accounting and transactions.
- OD-13 voice-note transcription is in scope. The owner approved evaluating native Muse Ember 1.1 audio input alongside Muse Voice Transcribe → Muse Ember; neither path is selected yet. Unsupported non-audio media goes to reception.
- Code is planned for `backend/app/agent_v3/` and must not import `app.services.agent_v2` or `app.services.agent_v2.runtime_helpers`.
- V3 remains disabled. V2 remains frozen and unchanged.

## Traceability interpretation

All 28 owner decisions map to a capability, the applicable domain rule or state/response mechanism, and acceptance evidence. Dedicated tools are mapped where they exist; OD-11 is enforced through the response contract and OD-26 through the task store/turn interpretation, with no dedicated tools by design.

## Approval status

- Phase 2 architecture approval: **Approved 2026-12-13**.
- ADR-003..ADR-012: **Accepted**.
- ADR-001 (single-agent/tool boundary) and ADR-002 (Muse provider): **Conditional** until the applicable Phase 3 evidence is reviewed and accepted.
- The successful four-request API compatibility probe is evidence only. Architecture approval is recorded separately; the probe does not approve ADR-001/ADR-002 acceptance, the 90-case pilot, the 600-case benchmark or Phase 4.

## Delivery gates

1. Architecture approval is complete; preserve the corrected canonical specification as the build reference.
2. Preserve OD-13 as approved in Business Logic v1.7 and keep all 318 tests in scope. Compare native Muse Ember audio input with Muse Voice Transcribe → Muse Ember using synthetic audio and ground truth; no provider call until the GitHub Actions workflow and spend guard are verified.
3. Review the draft input/result contracts for all 18 tools in V3_TOOL_CONTRACTS.json against exact domain interfaces, authorization boundaries and transaction semantics; neither source document contains the complete schemas.
4. Approve the isolated GitHub Actions `muse-eval` workflow, environment protection and owner-approved spend guard using Meta's published standard rates.
5. Only after those gates, run the 90-conversation Muse pilot (15 tasks × 3 phrasings × 2 trials) against Muse using synthetic conversations and the scripted backend for all domain tools; no clinic database, real patient data or WhatsApp sends. Include synthetic voice-note cases through the audio path selected by the paired bakeoff.
6. Report actual usage, verified cost where available, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts. Stop for an explicit owner Go/No-Go; do not automatically begin the 600-conversation benchmark.
7. Run the 600-conversation evaluation (40 tasks × 3 phrasings × 5 trials) only after separate owner Go.
8. Phase 4 vertical slices 0–4 require separate authorization. Slice 0 belongs to Phase 4, not Phase 3.

No PR merge, production deployment, V3 clinic activation, Phase 4 implementation or modification/import of frozen V2 is authorized by the compatibility probe or documentation updates.


## Traceability evidence status

- `not_implemented`: the acceptance behavior has not yet been verified on its real supported path; no pass is claimed.
- `evidence_fake_model`: preliminary FakeModel-only evidence. It is not an integrated Muse pass.
- `evidence_fake_audio`: preliminary fake-adapter evidence only. It is not OD-13 acceptance evidence.
- `passed`: use only after the applicable end-to-end acceptance path has been verified and reviewed.

The `evidence_refs` column in `traceability.csv` records test names that exercise a seam or preparation step. It does not change the acceptance status. In particular, all A2 voice/media rows remain `not_implemented` until an owner-selected real audio path exists and the 13 acceptance cases pass. Fake adapters do not establish transcription quality, provider compatibility, retention compliance or real audio behavior.


## WP4 integrated Muse pilot — preparation only

The WP4 runner is a 24-conversation corrective sample using the real Agent V3 W2 runtime, MuseGateway and TestSink against a disposable local PostgreSQL database. It does not use FakeModel as the evaluated model, does not call a channel provider and does not send WhatsApp messages.

- Manifest: `tools/agent_v3_eval/fixtures/wp4_integrated_pilot_24.json`
- Runner: `tools/agent_v3_eval/integrated/run_pilot.py`
- Spend guard: `tools/agent_v3_eval/integrated/spend_guard.py`
- Offline tests: `tools/agent_v3_eval/tests/test_muse_gateway.py`, `test_spend_guard.py`, and `test_wp4_integrated_pilot.py`
- Manual workflow: `.github/workflows/agent-v3-integrated-muse-pilot.yml`

A default runner invocation only validates and prints the manifest summary; it makes no network request. The protected live workflow is manual-only, main-branch-only, requires explicit owner confirmations, and targets the `muse-eval` GitHub Environment. The environment must be configured with required reviewers in repository Settings before dispatch; a workflow checkbox alone is not protection.

**Hard gates:**
- The eight W2-exposed contracts must be reviewed against the real domain adapters. Set `phase3_w2_status=approved_for_phase3` and list all eight exact names in `phase3_w2_approved_tools`; the global 18-tool document status may remain draft while the other ten tools are unimplemented. These subset fields are currently absent, so the gateway and workflow preflight fail closed.
- A live run requires a separately entered positive spend ceiling, with a technical maximum of USD 4.50 and a 240-request cap. There is no default or inherited budget.
- The pilot is synthetic-only, text-only, and limited to the eight W2-supported tools. Audio remains unselected; all A2 voice/media acceptance rows remain `not_implemented`.
- Every case is isolated in a rollback-only PostgreSQL transaction. The report separates understanding, system enforcement and reply quality; human review remains mandatory.
- This corrective 24-case sample does not authorize the 90-conversation pilot, 600-case scripted backend, transactional S2, production deployment or clinic activation.

Do not dispatch the workflow until contract approval, actual GitHub Environment reviewer protection, explicit owner approval and the specific spend ceiling are all in place.
