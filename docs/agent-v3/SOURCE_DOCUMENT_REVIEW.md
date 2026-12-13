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

## 3. OD-13 source-of-truth correction — architecture defect, not product ambiguity

Business Logic v1.7 explicitly approves OD-13: incoming WhatsApp voice notes must be converted to text and understood under the same conversation rules as typed messages; other media (images, video, documents and stickers) goes to reception. Appendix F1 (VO-01 and VO-10), E4 (CH-12 and CH-13), and F6 state that OD-13 is approved and that no new product decision is required.

The canonical architecture had incorrectly turned this product requirement into an owner-approved deferral. That is a lower-authority architecture error, not an unresolved product decision. The documented source-of-truth order is Business Logic v1.7 first, then owner decisions, approved ADRs, Engineering Plan v1.0, existing code and external references.

The architecture and traceability corrections in this PR therefore:
- put **all 318/318 acceptance tests in scope**;
- change the 13 affected rows (F-T01..F-T12 and E-T25) from `deferred_owner_decision` to `not_implemented`;
- preserve voice-note transcription/understanding as required, with unsupported non-audio media and unsafe/failed transcription handed to reception;
- keep the original Business Logic v1.7 file byte-identical.

One test-mapping nuance is retained explicitly: F-T07 is the non-audio image/video/document/sticker handoff case. E-T25 uses mixed-media wording that mentions image/audio/document; under the more specific OD-13 rule, audio is transcribed when safe, while unsupported non-audio media and audio that cannot be safely retrieved/transcribed are handed off. The source document is not silently edited.

The product scope is settled. The technical provider is not: no speech-to-text provider has been selected, and no audio API call has been made. Provider choice, Egyptian-Arabic and clinic-vocabulary accuracy, privacy/retention, latency and cost remain engineering gates.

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
- The V3 runtime package is not present on `main`; this is consistent with Phase 4 implementation not having started. The 18 tool schemas therefore cannot be claimed as implemented V3 contracts.
- All 318 Business Logic v1.7 tests are in scope. The 13 voice/media cases are not deferred; their implementation and evidence remain outstanding.
- The current 15-task pilot matrix is a proposed coverage set. Engineering Plan v1.0 separately lists 18 benchmark dimensions, while the canonical architecture refers to the owner's 15 categories. The source files do not enumerate that authoritative 15-category list, so the matrix needs an explicit crosswalk/owner validation before a live run.
- Keep the 90-case pilot, 600-case benchmark, Phase 4/Slice 0, merge, production deployment, and clinic activation behind their existing separate owner gates.

## 8. Recommended next actions

1. Keep both original source documents under `docs/agent-v3/source/` unchanged; their SHA-256 values are recorded above.
2. Keep the corrected architecture and traceability aligned with OD-13 and the 318-test acceptance denominator.
3. Evaluate a transcription path using synthetic Egyptian-Arabic and English audio. Meta's dedicated `muse-voice-transcribe-1.0` is a candidate, not an approved selection; also test whether native Muse Ember audio input meets the required accuracy. No provider call is authorized by this review.
4. Produce a separate versioned `V3_TOOL_CONTRACTS.md` plus machine-readable schemas for all 18 tools; derive and verify them against domain interfaces rather than guessing. Keep final contracts behind explicit architecture approval.
5. Reconcile the proposed 15 pilot tasks against the owner's authoritative 15 categories and map them to the 18 benchmark dimensions in Engineering Plan v1.0.
6. Verify the `muse-eval` environment protection and establish an owner-approved spend cap using published standard rates; then prepare the separate pilot workflow PR.
7. Keep PR #372 Draft and preparation-only until architecture approval, tool schemas, voice-provider evaluation, pilot category crosswalk, workflow boundary and spend guard are reviewed.

## 9. Verification boundary

The original pilot-matrix head passed CI and Vault Financial PostgreSQL 17.6. The first source-document/status/matrix update heads also triggered fresh CI and Vault runs, but the latest report/index follow-up head has no completed workflow result attached at review time. Treat checks on the current head as unverified and require fresh green results before merge. Even a green result verifies documentation and repository checks only; it does not validate the missing tool schemas, resolve OD-13, authorize the Muse pilot, or authorize any deployment.

## 10. Current Meta audio and pricing research (documentation only)

Meta's current public Model API documentation now lists two relevant capabilities:

- Muse Ember 1.1's model page lists text, image, video, audio and PDF as input modalities. The four-request Linka compatibility probe tested text, structured output, function calling and stateless replay only; it did **not** test audio input or Egyptian-Arabic transcription quality.
- Meta offers a dedicated speech-to-text model, `muse-voice-transcribe-1.0`, with file and realtime endpoints. Its documentation lists Arabic among 25 supported languages, code-switching and vocabulary biasing. Published pricing is **$0.18 per hour of audio processed**. This makes it a practical candidate to evaluate, but Arabic language support does not prove Egyptian-dialect, doctor/service-name, device-name, date/time or number accuracy.

Meta's published Standard-mode rates for Muse Ember 1.1 are **$0.07 per 1M input tokens, $0.35 per 1M output tokens and $0.002 per 1M cached input tokens**. Use these standard rates for conservative spend planning; do not assume a temporary introductory offer. Actual account billing and access to the transcription endpoint have not been verified.

No API request was made for this research. Before evaluating either native audio input or the dedicated transcription model, use synthetic recordings only, compare transcripts with ground truth, test critical-entity accuracy (service, device, branch, date, time, amount and approval language), review data-retention/privacy settings, and obtain explicit approval for the provider call and spend cap.

Official references:
- [Muse Ember 1.1 model and supported input modalities](https://dev.meta.ai/docs/muse-ember)
- [Muse Voice Transcribe: endpoints, Arabic language support and constraints](https://dev.meta.ai/docs/speech-to-text)
- [Meta Model API pricing and rate limits](https://dev.meta.ai/docs/pricing-rate-limits)
