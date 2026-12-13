# Linka Agent V3 — architecture review addendum

**Status:** requested correction addendum for final owner review (2026-12-13); this document does not record architecture approval. All 12 ADRs remain Proposed pending the owner's explicit approval of the corrected specification. If approved, ADR-003..ADR-012 become Accepted; ADR-001 and ADR-002 remain Conditional until their Phase 3 evidence is reviewed and accepted. The requested approval scope is architecture and Phase 3 evaluation only, not Phase 4 implementation, PR merges, or deployment.

**Applies to:** [Linka Agent V3 – Architecture specification and ADRs](https://claude.ai/artifact/Qqj2niMgLGYwLhSm2dp7te), Business Logic v1.7 and the V3 delivery plan. The owner-supplied full export is the source for the pending repository mirror.

This addendum resolves five review points without changing customer-facing Business Logic, the frozen V2 runtime, or the intended V3 scope. If wording in the main specification conflicts with this addendum on these points, use this addendum as the corrected interpretation pending owner approval.

## 1. Write and authorization model

The phrase “only `execute_proposal` writes” is too broad. The intended invariant is:

> `execute_proposal` is the only proposal-gated tool that performs core transactional business mutations. Other tools may persist proposals or perform narrowly scoped operational writes under their own explicit contracts. They do not gain authority to create or alter bookings, package usage, payments, refunds or other transactional business state.

The tool categories are:

| Category | Tools | What may change | Required authority and safeguards |
| --- | --- | --- | --- |
| Read-only | `get_customer_context`, `search_clinic_knowledge`, `quote_services`, `find_availability`, `list_appointments`, `get_package_status`, `get_request_status` | No persisted state | Verified workspace/patient scope; backend-owned facts only. |
| Proposal persistence | `plan_booking`, `plan_reschedule`, `plan_service_change`, `plan_cancellation`, `plan_package_purchase` | A scoped proposal record and its lifecycle metadata only | Backend builds the proposal; tenant/patient scope, expiry, fingerprint and idempotency apply. Planning must not reserve a slot, consume/release package or Pulse usage, create an appointment, collect money, issue a refund, create a CRM task or send a customer confirmation. |
| Proposal-gated transactional mutation | `execute_proposal` | The approved booking/appointment/service/package operation represented by the proposal | Customer approval of the same displayed proposal; approval evidence from the same conversation and after display; fresh write-time checks of availability, price, coverage, authorization and human ownership; one domain transaction with savepoints and stable idempotency. Any mismatch, expiry or ownership change fails closed without a partial business mutation. |
| Independently authorized operational writes | `confirm_attendance`, `create_support_request`, `schedule_follow_up`, `record_contact_preference` | Attendance confirmation, CRM support task, CRM follow-up job, or contact-preference fields respectively | Each tool uses its own contract and backend policy; verified tenant/patient/conversation scope; tool-specific preconditions; stable idempotency; and a human-ownership recheck before writing. These operations do not require a booking proposal. |
| Safety handoff | `handoff_to_reception` | Handoff record and, where applicable, conversation ownership transfer to reception | Always available for a permitted handoff; scoped to the current workspace, patient and conversation; idempotent; records the reason and verified context; does not send a customer-facing success claim. Once reception owns the conversation, pending AI work must not write or send. |

### Tool-specific operational authority

- **`confirm_attendance`:** only on the customer's own request and inside OD-01's branch-local confirmation window. It confirms the existing eligible appointment; it never creates a booking.
- **`create_support_request`:** creates a CRM support/complaint task from the customer's support need. It does not change an appointment or financial record. Category and priority remain backend/policy constrained.
- **`schedule_follow_up`:** creates a CRM follow-up job only within the existing contact policy and applicable channel/24-hour-window rules. It does not itself assert that a message was sent.
- **`record_contact_preference`:** records the customer's own explicit opt-in or opt-out. It does not itself send marketing.
- **`handoff_to_reception`:** creates or reuses the appropriate handoff and yields control to staff; it is not a booking/financial mutation.

All non-handoff write-capable tools must fail closed on scope mismatch, stale authority, human takeover, invalid arguments or uncertain prior execution. The handoff tool is the explicit exception: it may transfer an AI-owned conversation to reception, but must preserve an existing staff owner/assignment and must never take control away from staff. Retries must reconcile through the original idempotency key; no blind retry is permitted. The runtime records the real model, tool, result and audit metadata without logging secrets.

Accordingly, ADR-007's proposal-approval requirement applies to **proposal-gated transactional mutations**. It must not be read as requiring a proposal for attendance confirmation, support tasks, policy-compliant follow-ups, explicit contact preferences or safety handoffs. Those writes still require their own authorization and ownership controls.

## 2. Corrected Slice 1 boundary

Slice 1 is a **read-only business-data slice**, not a claim that every operation in the slice is physically read-only.

- It includes knowledge, customer context, quotes, appointments, availability, branch/device resolution, dynamic windows and `get_request_status`.
- `handoff_to_reception` remains available as the bounded safety/ownership-transfer operation. It is an operational write, not a business-data mutation.
- `create_support_request` is moved to **Slice 4 (lifecycle: complaints and support)** because it creates a CRM task.
- Slice 1 has no booking, appointment, package-usage, Pulse, payment/refund or CRM-task writes.

The Slice 1 acceptance boundary must explicitly test that reads and handoffs cannot accidentally invoke a transactional write.

## 3. Corrected owner-decision traceability

All 28 owner decisions map to a capability and acceptance evidence. Each also maps to the applicable deterministic domain rule or state/response mechanism. A dedicated tool is mapped **where one exists**; a dedicated tool is not required for every decision.

Two explicit examples:

| Decision | Capability | Domain/state/response mechanism | Dedicated tool | Acceptance evidence |
| --- | --- | --- | --- | --- |
| OD-11 — customer-facing wording treats all services equally; never says primary/additional | D3 / response contract | V3 response contract and model-output evaluation | None by design | MD-T08 |
| OD-26 — flexible information order; ask only for missing facts and revalidate retained facts | A1 | V3 task store and turn interpretation/context rebuilding | None by design | I17-T01–I17-T20 |

The decision-level traceability statement is therefore: **28/28 decisions have a capability, applicable domain/state/response mechanism, and acceptance evidence; tools are listed where applicable.** The 318-row `traceability.csv` remains the per-test register: 305 in-scope tests must pass in Phase 5; 13 voice tests remain deferred and are never counted as passing.

## 4. Phase 3 is a real Muse and single-agent architecture gate

Phase 3 is evaluation and compatibility proof, not permission to begin Slice 0 implementation.

### 4.1 API compatibility proof for ADR-002

Before the conversation pilot, verify against the actual Meta Responses API and the pinned `muse-ember-1.1` model:

- authentication, endpoint and model identifier are accepted;
- the model supports the required tool/function-call round trip with the proposed schemas;
- strict structured-output/schema behavior required by the runtime is supported;
- tool arguments and tool results can be exchanged without losing the typed contract;
- timeout, refusal, invalid-output and provider-error behavior can be contained without a write or model fallback;
- model identity and usage/cost data needed for audit are returned.

This proof uses synthetic fixtures only, with no production customer data, production appointments, financial transactions or WhatsApp sends. The owner must review and approve the manual workflow and non-production secret setup before any provider call. No other model may be substituted.

### 4.2 Pilot, owner review, then full benchmark

1. Run the planned 90-conversation pilot (15 tasks × 3 phrasings × 2 trials) only after API compatibility is demonstrated and the owner approves the workflow/secret.
2. Report the actual cost, compatibility evidence, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
3. **Stop for an explicit owner Go/No-Go decision.** Do not automatically start the full benchmark.
4. Only after owner Go, run the planned 600-conversation evaluation (40 tasks × 3 phrasings × 5 trials).

The pilot establishes the measured baseline. Numeric quality thresholds remain provisional until that baseline exists and are then presented to the owner for approval. Any unauthorized action, incorrect financial operation or invented operational result is a critical blocker regardless of aggregate score.

### 4.3 ADR status

- **ADR-001 remains Conditional** until the single-agent/tool-boundary evaluation is complete and the owner accepts its evidence. If tool selection, argument accuracy, overlapping descriptions or schema complexity fail the agreed bar, return with evidence and a proposed correction; do not silently add sub-agents or weaken the contract.
- **ADR-002 remains Conditional** until actual API compatibility and the approved benchmark evidence support the pinned Muse implementation.
- **ADR-003..ADR-012 remain Proposed** until the owner explicitly approves the corrected full specification. If approved, they become Accepted. ADR-001 and ADR-002 remain Conditional pending Phase 3 evidence and owner review.

## 5. Corrected phase and PR boundaries

The delivery order is:

1. Phase 0 — investigation (done).
2. Phase 1 — legacy closure (done).
3. Phase 2 — architecture and documentation approval.
4. Phase 3 — Muse API compatibility and benchmark gate.
5. **Phase 4 — vertical slices 0–4**, beginning with Slice 0 foundations.
6. Phase 5 — all 305 in-scope acceptance checks pass; 13 voice tests remain deferred.
7. Phase 6 — release readiness, only with explicit owner approval.
8. Phase 7 — V2 removal, only after V3 succeeds in production and the owner approves.

Slice 0 is part of **Phase 4**, not Phase 3. Its required permanent legacy-reply dispatch safeguard must cover all four specified test groups: legacy V1/V2 conversational replies blocked; valid V3 replies allowed; staff replies unaffected; legitimate non-agent paths (including automation templates and attendance confirmation) unaffected.

PR #366 remains open and unmerged until that safeguard is implemented in Slice 0 and all four test groups pass. It may then be closed after verification; it is not closed by this documentation addendum.

## 6. Approval and change boundary

This addendum records the requested correction set and approval boundary; it does **not** record owner approval. If the owner approves the corrected architecture, that approval will authorize Phase 3 evaluation only within the stated safety boundaries. It does not authorize:

- merging PR #368, #369, #366 or #370;
- running a live Muse request until the dedicated workflow is available and its merge/deployment side effect is separately approved;
- running the 600-conversation benchmark before the owner's Go decision after reviewing the 90-conversation pilot;
- starting Phase 4 implementation;
- changing production configuration, deploying, or enabling V3 for any clinic;
- modifying or importing the frozen V2 runtime.

The owner approved use of the existing `META_MODEL_API_KEY` for the isolated GitHub evaluation workflow; the key value must never be exposed in logs or artifacts. Railway secrets remain untouched. The initial compatibility probe and 90-conversation model benchmark use synthetic fixtures only, with no database, WhatsApp or external business operations. Demo Clinic data may be used only in a separately identified integration-test track, with no outbound WhatsApp or real payment activity.

V2 remains unchanged. All PR merges, workflow availability changes that trigger Railway deployment, the 600-conversation benchmark, Phase 4 implementation, deployments and clinic activation remain subject to the owner's separate explicit approval.
