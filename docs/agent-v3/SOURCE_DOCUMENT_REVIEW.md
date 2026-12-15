# Linka Agent V3 — Source Document Review

> **Source review snapshot — 13 December 2026:** The source-document and 18-tool findings below are retained as historical research. The owner-approved 14 December amendments control V3 where they explicitly change the original Business Logic or Engineering Plan interpretation. See section 7 and OWNER_SCOPE_AMENDMENT_2026-12-14.md before using any earlier recommendation.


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

The product scope is settled. On 2026-12-13 the owner approved evaluating both native Muse Ember 1.1 audio input and the dedicated Muse Voice Transcribe → Muse Ember path. Neither path is selected and no audio API call has been made. The paired evaluation must compare Egyptian-Arabic and clinic-vocabulary accuracy, transcript evidence, privacy/retention, latency and total cost.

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
- The current repository status records Phase 0, legacy closure and Phase 2 architecture approval as complete; ADR-003..ADR-012 are Accepted and ADR-001/ADR-002 remain Conditional. The four-request Muse compatibility probe passed, and the 90-conversation pilot has not started.
- The V3 runtime package is not present on `main`; this is consistent with Phase 4 implementation not having started. Draft strict input/result schemas now exist for all 18 tools, but they are not implemented V3 contracts and still need exact domain-adapter, authorization, transaction and test review.
- All 318 Business Logic v1.7 tests are in scope. The 13 voice/media cases are not deferred; their implementation and evidence remain outstanding.
- The current 15-task pilot matrix is a proposed coverage set. Engineering Plan v1.0 separately lists 18 benchmark dimensions, while the canonical architecture refers to the owner's 15 categories. The source files do not enumerate that authoritative 15-category list, so the matrix needs an explicit crosswalk/owner validation before a live run.
- Keep the 90-case pilot, 600-case benchmark, Phase 4/Slice 0, merge, production deployment, and clinic activation behind their existing separate owner gates.

## 8. Recommended next actions

1. Keep both original source documents under `docs/agent-v3/source/` unchanged; their SHA-256 values are recorded above.
2. Keep the corrected architecture and traceability aligned with OD-13 and the 318-test acceptance denominator.
3. Run a paired synthetic-audio bakeoff on 6 recordings (3 Egyptian Arabic, 1 English, 2 code-switched): (A) native `muse-ember-1.1` audio input with auditable text transcript/evidence, and (B) `muse-voice-transcribe-1.0` → `muse-ember-1.1`. The owner approved evaluating both; neither is selected. No live call until the workflow environment and spend guard are verified.
4. Review and refine the existing versioned `V3_TOOL_CONTRACTS.md` and `V3_TOOL_CONTRACTS.json` against exact Pydantic/domain interfaces, authorization boundaries, transaction semantics and tests. Do not freeze draft contracts or expose them to Muse until those checks pass.
5. Reconcile the proposed 15 pilot tasks against the owner's authoritative 15 categories and map them to the 18 benchmark dimensions in Engineering Plan v1.0.
6. Verify the `muse-eval` environment protection and establish an owner-approved spend cap using published standard rates; then prepare the separate pilot workflow PR.
7. Keep PR #372 Draft and preparation-only until tool-schema review, paired voice-path evaluation, pilot category crosswalk, workflow boundary and spend guard are reviewed.

## 9. Verification boundary

The original pilot-matrix head passed CI and Vault Financial PostgreSQL 17.6. Subsequent documentation commits trigger new checks; a prior green run must never be carried forward to a later head. Read the live PR #372 head SHA and its own workflow runs before any merge decision, and wait for both CI and Vault Financial PostgreSQL 17.6 to complete successfully.

Even green repository checks verify repository tests and migration/financial regressions only. They do not validate or freeze the 18 draft tool schemas, live voice-path quality, the 90-case pilot, the 600-case benchmark, or any deployment authorization.

## 10. Current Meta audio and pricing research (documentation only)

Meta's current public Model API documentation now lists two relevant capabilities:

- Muse Ember 1.1's model page and the models overview list audio among its input modalities. However, Meta's Choose a Model guide identifies audio understanding specifically with Muse Spark 1.2 and Muse Voice Transcribe, while its generic media-understanding audio examples are explicitly described as Muse Spark 1.2 examples. Therefore direct Ember audio input is a valid experimental candidate to probe, not a documented production recommendation. The exact Responses API audio payload, transcript quality and auditable text output for Ember must be proven with synthetic audio. The four-request Linka compatibility probe tested text, structured output, function calling and stateless replay only; it did **not** test audio input or Egyptian-Arabic transcription quality.
- Meta offers a dedicated speech-to-text model, `muse-voice-transcribe-1.0`, with file and realtime endpoints. Its documentation lists Arabic among 25 supported languages, code-switching and vocabulary biasing. Published pricing is **$0.18 per hour of audio processed**. This makes it a practical candidate to evaluate, but Arabic language support does not prove Egyptian-dialect, doctor/service-name, device-name, date/time or number accuracy.

Meta's published Standard-mode rates for Muse Ember 1.1 are **$0.07 per 1M input tokens, $0.35 per 1M output tokens and $0.002 per 1M cached input tokens**. Use these standard rates for conservative spend planning; do not assume a temporary introductory offer. Actual account billing and access to the transcription endpoint have not been verified.

No API request was made for this research. Before evaluating either native audio input or the dedicated transcription model, use synthetic recordings only, compare transcripts with ground truth, test critical-entity accuracy (service, device, branch, date, time, amount and approval language), review data-retention/privacy settings, and obtain explicit approval for the provider call and spend cap.

Official references:
- [Muse Ember 1.1 model and supported input modalities](https://dev.meta.ai/docs/muse-ember)
- [Meta media understanding: audio content format and model-specific examples](https://dev.meta.ai/docs/media-understanding)
- [Muse Voice Transcribe: endpoints, Arabic language support and constraints](https://dev.meta.ai/docs/speech-to-text)
- [Meta Model API pricing and rate limits](https://dev.meta.ai/docs/pricing-rate-limits)

## 11. Read-only domain-interface inventory (main baseline)

A read-only pass over `main` at the PR base commit confirms that several deterministic services already exist, but there is no V3 tool registry, proposal store or V3 tool-contract package. The following are implementation evidence, not permission to import frozen V2 runtime code.

| V3 tool / capability | Existing domain evidence on `main` | Contract implication |
| --- | --- | --- |
| `get_customer_context` | `patient_history.build_patient_history_context`; `patient_timeline.build_patient_profile` | Compose a patient-scoped read model; do not expose patient/workspace IDs as model arguments. |
| `search_clinic_knowledge` | `clinic_knowledge_base.relevant_knowledge_context`; `agent_knowledge.build_agent_knowledge_snapshot` | Read only approved active knowledge; return source-backed snippets/refs, not arbitrary database content. |
| `quote_services` | No single customer-facing quote service was identified in this pass. `appointment_checkout.checkout_appointment` is a payment operation, not a quote API. | Build a new deterministic read-only quote service; never call checkout while quoting. |
| `find_availability` | `booking.calculate_availability`; `booking.find_exact_slot` | Reuse deterministic booking logic behind a patient/workspace-scoped adapter; keep branch timezone and local wall-clock semantics backend-owned. |
| `list_appointments` | `api/routes/booking.py::list_appointments` | Route-level query exists; extract/reuse a scoped domain read function rather than invoking an API route from the agent. |
| `get_package_status` | `patient_packages.list_patient_packages` / `package_read`; `pulse_billing.list_patient_pulse_packs`, `list_patient_pulse_balances`, `list_pulse_pack_offers`, `list_pulse_billing_settings`; `package_offers.list_package_offers`; `package_refund_quotes.list_patient_package_refund_quotes` | Compose read-only package, Pulse, offer and refund-quote data; never mutate balances during reads. |
| `get_request_status` | `handoffs.get_active_handoff`; CRM task list/read paths in `api/routes/crm.py` | Add a scoped consolidated read adapter for handoffs and support tasks. |
| `plan_booking`, `plan_reschedule`, `plan_service_change`, `plan_cancellation`, `plan_package_purchase` | No V3 proposal service/store exists. Relevant domain validators and operations exist in `booking.py`, `appointment_operations.py`, `appointment_commerce.py`, `patient_packages.py`, `package_offers.py` and `pulse_billing.py`. | New proposal persistence, fingerprint, expiry, idempotency and customer-display lifecycle are required. Package eligibility is per service (OD-04). Pulse billing/balance use is prohibited for Agent booking/service changes (PU-04); only an explicit Pulse-pack purchase proposal is allowed under PU-03. OD-21 package-backed additional-service removal requires a new guarded path because current `remove_additional_service` blocks both package-backed and Pulse-billed lines. |
| `execute_proposal` | Existing transactional primitives include `appointment_creation.create_appointment_operation`, `appointment_operations.reschedule_appointment_operation` / `cancel_appointment_operation`, `appointment_commerce`, `appointment_checkout.checkout_appointment`, `patient_packages` and `pulse_billing`. | New V3 executor must revalidate the displayed proposal and invoke only the exact authorized domain operation inside the appropriate transaction. No model-supplied price or raw database ID. |
| `confirm_attendance` | `appointment_confirmation.can_customer_confirm_appointment`; `appointment_operations.confirm_appointment_operation` | Reuse the customer confirmation window and operation-specific authorization; keep this separate from proposal approval. |
| `create_support_request` | `crm_tasks.create_crm_task` | Use a bounded support-task adapter with fixed task type/priority policy and stable idempotency. |
| `schedule_follow_up` | `crm_tasks.create_crm_task`; follow-up scheduling/reconciliation in `automations.py` | Define a narrow AI follow-up policy; do not expose generic automation-job creation or template sending. |
| `record_contact_preference` | `Patient` has separate `marketing_consent` and `whatsapp_opt_in` fields; no dedicated customer-facing consent service was identified. | Add a dedicated consent service. Do not treat an inbound WhatsApp message or channel opt-in as marketing consent; require explicit customer intent and audit evidence. |
| `handoff_to_reception` | `handoffs.get_active_handoff`; `handoffs.create_handoff` | Reuse active handoff and staff-ownership protections; preserve staff ownership and quiesce AI before yielding. |

### Existing WhatsApp media ingestion relevant to OD-13

`backend/app/services/meta_whatsapp_media.py` already normalizes inbound media, preserves the external message ID and WhatsApp media ID/type (including the `voice` flag), stores the original inbound `Message` and metadata, and deduplicates through `ChannelInboundEvent`. It also contains the Meta media download-stream abstraction. This is useful channel infrastructure, but it does **not** transcribe voice notes or prove the audio download/transcription path is integrated.

The V3 design should attach a transcript to the existing inbound message identity after safe retrieval/transcription; it should not create a second customer message or a second webhook-ingestion path. The existing inbound WhatsApp opt-in field is distinct from the patient's `marketing_consent` field and must not be reused as marketing consent.

### Package, Pulse and service-change boundaries

- Business Logic v1.7 OD-04 requires package eligibility and auto-use to be resolved **per service line**, not once for an entire multi-service booking. The draft `plan_booking` schema has been corrected so each service item carries its own coverage choice and optional package reference.
- PU-03 permits a Pulse-pack purchase only on an explicit customer request against a documented offer. `pulse_billing.purchase_pulse_pack_offer` records zero payment and unknown payment; the agent must never claim the pack was paid.
- PU-04 is a hard write boundary: Agent booking and service changes must not choose Pulse billing, consume Pulse balance or set `pulses_used`. `appointment_commerce.add_additional_service` and `pulse_billing.apply_additional_service_pulse_billing` expose those domain capabilities for staff workflows, but V3 must not pass them through as model authority.
- The draft `plan_package_purchase` schema now distinguishes `service_package` from an explicitly requested `pulse_pack`; both remain proposal-gated. `purchase_pulse_pack_offer` creates the pack with zero payment/unknown method; reception collects the balance and the agent must never claim payment. A Pulse-pack purchase must not create appointment Pulse usage.
- `appointment_commerce.remove_additional_service` currently rejects package-backed and Pulse-billed lines. OD-21 permits release of a reserved, unconsumed package usage only after checking payment/reconciliation state, service lifecycle, package validity and patient/workspace ownership under locks. V3 needs a dedicated transaction for this; it must not call the current remove function as if OD-21 were implemented.
- OD-22 requires a separate sequential Appointment in the same `visit_group_id` when the added service needs a different doctor. The V3 service-change planner must build and display that complete plan before one customer approval; it cannot silently attach the service to an unqualified doctor.

This inventory is a first-pass code map. Before freezing JSON Schemas, inspect the exact Pydantic request/response models, route-level authorization, transaction boundaries and tests for each referenced service. Final contracts remain Draft until exact domain adapters, authorization boundaries, transaction semantics and tests are reviewed. The canonical architecture was owner-approved on 2026-12-13.

## 7. Owner scope reset reconciliation | 14 December 2026

The owner approved BL-A02–BL-A12 on 14 December 2026. The source documents reviewed above remain immutable and retain their historical OD wording. The dated owner amendment controls V3 where it explicitly changes that behavior.

- The earlier 18-tool inventory is replaced by the 13-tool target in V3_TOOL_SURFACE_TARGET_13.json.
- Agent booking does not select or write package/Pulse billing or entitlement usage. quote/coverage is factual and read-only; reception owns assignment, deduction, purchase, payment, refund and settlement.
- Price disclosure is per service: covered owned package suppresses standalone session price; uncovered service displays verified price and asks whether package-offer prices are wanted.
- Multi-service booking is one Appointment and one common eligible/available doctor. No common doctor means complete reception handoff, not consecutive appointments or visit groups.
- Historical/workload doctor ranking is replaced by first common eligible/available doctor in stable deterministic order.
- Agent appointment permissions are list and attendance confirmation only; reschedule/cancel/service changes are reception-owned.
- Proactive Agent follow-up scheduling is removed; approved template reminders/confirmations remain.
- Voice Path B is selected: Muse Voice Transcribe → the same Muse Ember 1.1 reasoning runtime.
- One active execution task per conversation. No new room occupancy or dated/ad-hoc doctor-leave source is added.

The old 18-tool JSON and old 8-tool W2 runner remain in the repository for compatibility/history and are not the amended target. They must be migrated together in WP-13/WP-ACCEPTANCE; changing the active contract alone would break the current schema loader and gateway.

