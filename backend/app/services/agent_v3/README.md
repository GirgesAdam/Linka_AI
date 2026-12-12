# Linka Agent V3 — Runtime Isolation & Build Notes

**Status:** Phase 0 foundation only. V3 live execution is disabled. The architecture is not yet approved.

## Architecture status

This document records safety invariants and a candidate responsibility decomposition. It does **not** lock in a final V3 architecture or require a fixed multi-stage workflow.

Phase 1 must compare the simplest viable agent patterns against the approved product scope, the current backend boundaries, and current professional agent-engineering guidance. No fixed intent taxonomy, turn schema, capability schema, or conversation workflow is approved in Phase 0. The owner must review the Architecture Decision Records before implementation beyond this isolation foundation.

V3 must not inherit V1/V2 orchestration, prompt chains, intent routing, task state, or internal agent abstractions merely because they exist. Reuse of a domain operation is allowed only after its ownership, correctness, and independence from the old agent runtime are verified.

## Non-negotiable runtime rules

1. `AGENT_RUNTIME_MODE` defaults to `disabled`. It may become `v3` only after V3 acceptance gates pass, and `AGENT_V3_LIVE_READY` must also be explicitly true.
2. There is no fallback to Agent V1 or Agent V2. A disabled or unavailable V3 runtime must fail closed.
3. The V1 customer-agent runtime module `app/services/agent_chat.py` has been removed. V1-origin utility modules are not automatically deleted until a dependency audit proves they are exclusive to V1 and safe to remove.
4. V2 implementation code remains temporarily for historical reference and test-case discovery only. Its public live entrypoints are disabled. V2 is not a fallback, selectable runtime, or architecture template.
5. The legacy `AGENT_V2_LIVE_ENABLED` setting may remain in existing environments for compatibility, but no live entrypoint may read it or use it to select V2.
6. Channel ingress may authenticate, normalize, deduplicate, persist an inbound message, and complete its transport event while the agent is disabled. It must not interpret the message, execute a booking quick reply, write business data, send an AI reply, or replay a legacy reply.
7. The HTTP agent endpoint returns a controlled 503 while disabled. It must not create an inbound turn or mutate CRM data.
8. Legacy V1/V2 conversational outbounds remain blocked at the final dispatch authorization gate, including after V3 is later enabled. Only a verified V3-owned conversational outbound may pass.

## Candidate responsibility decomposition — not yet an approved architecture

The following responsibilities must be addressed somehow, but Phase 1 may combine, split, or simplify them after research:

- **Ingress:** authenticate, normalize, deduplicate, persist the inbound message, and establish the processing lease.
- **Conversation context:** load workspace-scoped, permission-safe conversation state and relevant operational facts.
- **Understanding:** interpret the customer's meaning, multiple intents, references, and template-reply context into a validated contract.
- **Policy and authorization:** server-owned business policies decide which operations are permitted and what evidence and consent are required.
- **Capabilities and tools:** expose the smallest useful set of typed capabilities to the model and keep side effects behind authorized server operations.
- **Domain execution:** use verified domain operations, transaction boundaries, idempotency, and concurrency protections.
- **Outcome and response:** make customer-visible claims only from verified outcomes. A failed or unverified write must never be described as completed.
- **Delivery and observability:** send only durable, authorized outbound messages and record enough traces to explain decisions, tool calls, outcomes, and handoffs.

Do not create one service, agent, or workflow node per responsibility unless measurement and maintainability justify it. Start with the smallest design that satisfies the product requirements.

## Business Logic preservation gates

The authoritative product contract is the owner-approved Linka V3 Business Logic handover (version 1.7), maintained as a separate project handover artifact. Its controlled canonical copy must be added to the repository documentation before implementation begins. V2 runtime behavior is not the source of truth; it may be consulted only as historical evidence and must be revalidated against the approved business rules.

- Booking, cancellation, rescheduling, and customer confirmation remain server-authorized operations.
- Availability references are scoped to the exact service, device, doctor, branch, and search that produced them.
- Rescheduling distinguishes the source appointment from replacement constraints and preserves the original booking's financial integrity.
- Package, Pulse, additional-service, device association, pricing, payment allocation, and refund rules remain owned by verified domain services.
- Conversation continuity, active-task state, human ownership, handoff, idempotency, and stale-outbound suppression must have explicit, testable invariants.
- Cross-workspace isolation and clinic-local timezone handling are mandatory.
- No hardcoded keyword or regex rules may determine customer intent or the next conversational question. Deterministic server-side business and authorization policies remain required.

## Build sequence

### Phase 0 — Runtime isolation (this change)

- Remove the V1 customer-agent runtime module.
- Disable V2 public live entrypoints without deleting the V2 implementation yet.
- Route HTTP and channel ingress through one disabled-by-default runtime facade.
- Remove the legacy WhatsApp quick-reply execution path from live channel processing.
- Block stale V1/V2 conversational outbounds.
- Add only a disabled V3 runtime stub and fail-closed regression tests; defer intent and task contracts until Architecture Approval.

### Phase 1 — Research, requirements, and architecture

- Translate Business Logic V1.7 into a complete capability inventory and acceptance criteria.
- Audit current backend/domain operations for reuse; do not copy V1/V2 agent internals.
- Compare simple single-agent, router, workflow, and other appropriate patterns using current professional references.
- Design conversation context, active tasks, template-reply correlation, tool contracts, authorization, handoff, and observability.
- Record material choices as ADRs, including rejected alternatives and why.
- Submit the Architecture Specification for owner review before building the runtime.

### Phase 2 — Evaluation and model benchmarking

- Build a representative dataset across the complete customer lifecycle, not booking alone.
- Benchmark Muse Ember 1.1 for intent understanding, multi-intent turns, context continuity, template replies, structured outputs, tool selection, and response quality.
- Measure latency, reliability, token usage, and cost.
- Separate model limitations from context, tool-contract, domain, and orchestration defects.
- Establish regression and safety gates before live-capable writes.

### Phase 3 — Read-only capability slice

- Implement the minimum approved runtime and a small set of read-only customer capabilities.
- Validate source grounding, tenant isolation, ambiguity handling, and context continuity.
- Keep all customer turns read-only.

### Phase 4 — Authorized write capabilities

- Add booking, rescheduling, cancellation, package/Pulse, and appointment-edit capabilities one at a time.
- Reuse verified domain operations and test PostgreSQL transaction, retry, idempotency, and concurrency behavior.
- Require explicit customer authorization and verified canonical targets before every write.

### Phase 5 — Customer lifecycle, response, and delivery

- Add template-reply correlation, reminders, follow-ups, support, complaints, and approved proactive communications.
- Build responses only from verified facts and operation outcomes.
- Add ownership-aware outbox dispatch, consent/frequency controls, and human handoff.
- Test WhatsApp interactive payloads as V3-owned behavior, not as a V2 side path.

### Phase 6 — Acceptance and cutover

- Run deterministic unit, PostgreSQL integration, multi-turn, regression, security, model-evaluation, and full CI suites.
- Compare V3 against the approved Business Logic and domain invariants, not unverified V2 behavior.
- Keep V3 disabled until explicit owner approval and deployment.
- Only after V3 is accepted and stable in production should V2 source and V2-only tests be physically deleted.

## Baseline and scope

- Base commit: `3010e5945bfcc7b11b909fbcb9f31729088836a2` (main after Batch 7 / PR #356).
- Do not merge, modify, or cherry-pick the open Draft PR #349.
- Do not assume unmerged Batch 8 / PR #365 changes are present.
- No Production database or clinic data is used for these isolation tests.
- This PR is a draft foundation. It does not merge, deploy, or enable V3.
