# Linka Agent V3 — Source Document Review

**Review date:** 2026-12-13  
**Scope:** Review of the owner-supplied Business Logic v1.7 and Engineering Plan v1.0 against the canonical V3 architecture and the current Phase 3 pilot preparation.  
**Status:** Review completed; both original source files are committed byte-for-byte under `docs/agent-v3/source/` on PR #372's branch. No product, runtime, V2, database, secret, or deployment changes were made.

## 1. Source documents reviewed

| Document | Version | Lines | Bytes | SHA-256 |
| --- | ---: | ---: | ---: | --- |
| `Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md` | 1.7 | 6,617 | 480,503 | `61a1c61e2ab0b2b98491e3dad2345f2bf52e6b218fee4a3155e58c98b4d3bc3e` |
| `Linka_Agent_V3_Complete_Engineering_Execution_Plan_AR_v1.0.md` | 1.0 | 1,894 | 74,613 | `739deadad72da88a9ae39bf41f40daa69b0271d125ed7e1b7e1ea1cb2619d196` |

Both original files are committed in this PR under `docs/agent-v3/source/`. Their GitHub copies were read back and matched the source SHA-256 values shown above.

## 2. Verified contents

- Business Logic v1.7 records 28 owner decisions: OD-01 through OD-27 plus OD-08a.
- It contains 318 acceptance-test IDs across the documented test families.
- It contains 9 execution rules (EX-01..EX-09), 7 model rules (MOD-01..MOD-07), and a 29-entry legacy `OperationType` inventory.
- Engineering Plan v1.0 defines the V1 removal / V2 shutdown / V3 build sequence, capability contract, architecture principles, model evaluation, security, test strategy, Git/PR workflow, deployment boundaries, and V2 final-removal gate.
- The canonical architecture names 18 V3 tools: 7 read, 5 plan, 1 proposal-gated transactional write, 4 independently authorized operational writes, and 1 safety handoff.

## 3. Blocking consistency issue — OD-13 voice scope

Business Logic v1.7 defines incoming WhatsApp voice notes as a supported V3 capability: transcribe to text and interpret under the same conversation, authorization, and approval rules as text (OD-13; Appendix F, F1).

The canonical architecture's owner-decision section instead says speech-to-text is deferred, routes voice notes to reception, and classifies F-T01..F-T12 plus E-T25 (13 cases) as deferred rather than in-scope tests.

These statements conflict. The architecture also states that Business Logic v1.7 is the highest-authority source. Therefore the deferral must not silently override OD-13. Before finalizing the acceptance denominator or running the 90-conversation pilot, the owner must either:
1. reaffirm OD-13 and include the voice capability/tests in scope; or
2. explicitly approve a Business Logic amendment that defers speech-to-text and reclassifies the 13 cases.

Until then, report the voice scope as unresolved; do not count those cases as passed or permanently deferred.

## 4. Blocking contract gap — 18 tool JSON schemas

Neither supplied source document contains complete JSON input schemas for the 18 architecture tools. Business Logic v1.7 contains the 29 legacy V2 operation types and product behavior; Engineering Plan v1.0 defines a generic capability-contract checklist and calls for a final structured-output schema, but neither defines the 18 tool argument objects.

The canonical architecture supplies the 18 tool names, purposes, risk tiers, and authorization boundaries, but not complete per-tool JSON Schema definitions.

Do not invent or approximate schemas for the argument-accuracy benchmark. The next engineering artifact must define each tool's exact input schema, required/optional fields, enums, reference semantics, constraints, and result contract from the approved architecture plus verified domain-service interfaces. Version and validate those schemas before the pilot.

## 5. Phase-numbering crosswalk required

The numbering in Engineering Plan v1.0 differs from the current repository status:

| Current repository status | Engineering Plan v1.0 |
| --- | --- |
| Phase 0 — Investigation | Phase 0 — Repository Baseline |
| Phase 1 — Legacy closure | Phase 1 — V1 Removal and V2 Shutdown |
| Phase 2 — Architecture | Phase 3 — Architecture Research & Design. Plan Phase 2 (Product Requirements & Capability Specification) is supplied by the approved Business Logic contract and is not a separate current-status phase. |
| Phase 3 — Muse compatibility / pilot | Plan Phase 6 — Muse Ember 1.1 & Model Provider Layer (API compatibility) **and** Plan Phase 10 — Evaluation & Testing (90-case pilot). |
| Phase 4 — Vertical slices | Re-grouped implementation work from Plan Phases 4–5 and 7–9, plus Phase 11–12 (task understanding, templates, domain/data/security capabilities, observability and implementation workflow). |
| Phase 5 — Verification | Plan Phase 10 — Evaluation & Testing, expanded to the full V3 regression and acceptance suite; this is separate from the Phase 3 Muse pilot. |
| Phase 6 — Release readiness | Plan §18 (V3 success conditions), §15 (operations) and §21 (Definition of Done). |
| Phase 7 — V2 final removal | Plan Phase 19 — V2 final removal after V3 success and owner approval. |

The numbering is not one-to-one. In particular, Engineering Plan Phase 3 is architecture, Phase 6 is the Muse provider layer, and Phase 10 is evaluation/testing; current repository status calls architecture Phase 2 and the Muse pilot Phase 3. Use both the phase name and the source-document phase number in handovers.

## 6. Editorial consistency items in Business Logic v1.7

These do not change product behavior, but should be corrected in a later controlled revision:

- Appendix I, I1 repeats list number “8”; the following item should be numbered sequentially.
- I2 is titled “the 27 decisions” although its register includes OD-08a and therefore 28 decisions; I19 correctly states 28.
- I14 preserves the historical v1.5 “final version” wording; I19 later establishes v1.7 as the current superseding version. Make the historical nature explicit to avoid competing-version ambiguity.

Do not edit the approved source document silently. Apply these as an owner-reviewed editorial revision.

## 7. Baseline and execution implications

- Business Logic v1.7's code-evidence baseline (main SHA `3010e594...`, PR #365 and PR #349 states) is historical. Current implementation decisions must use the live repository baseline, not those historical status snapshots.
- The current repository status records Phase 0 and legacy closure as complete, architecture approval as pending, the four-request Muse compatibility probe as passed, and the 90-conversation pilot as not started.
- The V3 runtime package is not present on `main`; this is consistent with Phase 4 implementation not having started. Tool schemas therefore cannot be claimed as implemented V3 contracts.
- Keep the 90-case pilot, 600-case benchmark, Phase 4/Slice 0, merge, production deployment, and clinic activation behind their existing separate owner gates.

## 8. Recommended next actions

1. Keep both original source documents under `docs/agent-v3/source/` unchanged; their SHA-256 values are recorded above.
2. Resolve the OD-13 voice-scope conflict in the authoritative Business Logic source and align the architecture/traceability register.
3. Produce a separate versioned `V3_TOOL_CONTRACTS.md` plus machine-readable schemas for all 18 tools; derive and verify them against domain interfaces rather than guessing.
4. Add the phase-numbering crosswalk to the live documentation index/status.
5. Keep PR #372 Draft and preparation-only until the source documents, schemas, voice scope, workflow boundary, and spend guard are reviewed.

## 9. Verification boundary

The original pilot-matrix head passed CI and Vault Financial PostgreSQL 17.6. The first source-document/status/matrix update heads also triggered fresh CI and Vault runs, but the latest report/index follow-up head has no completed workflow result attached at review time. Treat checks on the current head as unverified and require fresh green results before merge. Even a green result verifies documentation and repository checks only; it does not validate the missing tool schemas, resolve OD-13, authorize the Muse pilot, or authorize any deployment.
