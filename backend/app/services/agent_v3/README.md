# Linka Agent V3 — Runtime Architecture

**Status:** Foundation only. Live execution is disabled.

## Non-negotiable runtime rules

1. `AGENT_RUNTIME_MODE` defaults to `disabled`. It may become `v3` only after the V3 acceptance gates pass, and `AGENT_V3_LIVE_READY` must also be explicitly true.
2. There is no fallback to Agent V1 or Agent V2. A disabled or unavailable V3 runtime must fail closed.
3. Channel ingress may persist an inbound message and complete its transport event while the agent is disabled. It must not interpret, write, send an AI reply, replay a legacy reply, or execute legacy WhatsApp quick actions.
4. The HTTP agent endpoint returns a controlled 503 while disabled. It must not create an inbound turn or mutate CRM data.
5. V2 remains in the repository as a reference until V3 is accepted. Its public live entrypoints are disabled. V2 is not a fallback or a second selectable runtime.

## Target turn pipeline

`Channel/API ingress → Turn envelope → Context snapshot → Semantic interpretation → Deterministic policy → Read plan → Canonical read execution → Write authorization → Transactional write execution → Verified outcomes → Response contract → Delivery`

### Responsibility boundaries

- **Ingress:** authenticate, normalize, deduplicate, persist the inbound message, and establish the processing lease. No business interpretation.
- **Context snapshot:** load only workspace-scoped, permission-safe conversation state and relevant operational facts.
- **Interpreter:** produce a strict typed intent contract. It cannot choose database IDs, grant write permission, call tools, or mutate state.
- **Policy:** deterministic server-owned rules decide which operations are permitted and what evidence is required.
- **Read executor:** performs canonical availability, appointment, service, package, device, and pricing reads. Returned references must remain tied to the exact read that produced them.
- **Write authorization:** explicit customer intent plus verified target, current ownership, and all required preconditions. Language-model output alone is never authorization.
- **Write executor:** the only path to business mutations. It uses existing domain operations, transaction boundaries, idempotency, and concurrency protections.
- **Outcome/response:** compose customer-visible claims only from verified outcomes. A failed or unverified write must never be described as completed.
- **Delivery:** send only a durable, authorized outbound message that still belongs to the current conversation ownership epoch. Every V3 conversational outbound must carry `agent_runtime_version: v3`; legacy V1/V2 outbounds remain blocked even after V3 is enabled.

## Business logic preservation gates

V3 must reuse or deliberately replace existing domain operations; it must not recreate financial or scheduling rules inside prompts or model tools.

- Booking, cancellation, rescheduling, and customer confirmation remain server-authorized operations.
- Availability references are scoped to the exact service, device, doctor, branch, and search that produced them.
- Rescheduling distinguishes the source appointment from replacement constraints and preserves the original booking's financial integrity.
- Package, Pulse, additional-service, device association, pricing, payment allocation, and refund rules remain owned by the existing backend domain services.
- Conversation continuity, active-task state, human ownership, handoff, idempotency, and stale-outbound suppression remain deterministic.
- Cross-workspace isolation and clinic-local timezone handling are mandatory.

## Build sequence

### Phase 0 — Runtime isolation (this change)

- Retire V1 and V2 public live entrypoints.
- Route API and channel ingress through one runtime facade.
- Default the facade to disabled; no legacy fallback.
- Block stale V1/V2 conversational outbounds.
- Add an empty V3 package and architecture contract.

### Phase 1 — Contracts and context

- Define strict inbound, context, intent, plan, authorization, outcome, and response contracts. The first strict inbound envelope and language-only interpretation contract are now scaffolded in `contracts.py`.
- Build a deterministic context assembler with explicit provenance and size limits.
- Add multi-turn state fixtures without connecting live writes.

### Phase 2 — Read-only vertical slice

- Implement service, pricing, package/device, appointment-history, and availability reads.
- Validate reference scoping, ambiguity handling, and exact-time interpretation.
- Keep all customer turns read-only.

### Phase 3 — Authorized write vertical slices

- Add booking, rescheduling, cancellation, and package/Pulse operations one at a time.
- Reuse the existing domain services and test PostgreSQL transaction, retry, and concurrency behavior.
- Require explicit authorization and verified canonical targets before every write.

### Phase 4 — Response and delivery

- Build a response contract from verified outcomes.
- Add ownership-aware outbox dispatch and replay protection.
- Test WhatsApp interactive payloads as V3-owned behavior, not as a V2 side path.

### Phase 5 — Acceptance and cutover

- Run deterministic unit, PostgreSQL integration, multi-turn, regression, and full CI suites.
- Compare V3 against the verified V2 behavior and business invariants.
- Keep V3 disabled until explicit owner approval and deployment.
- Only after V3 is stable in production should V2 source and V2-only tests be deleted.

## Baseline and scope

- Start from the current `main` after Batch 7 / PR #356.
- Do not merge, modify, or cherry-pick the open Draft PR #349.
- Do not assume unmerged Batch 8 / PR #365 changes are present.
- V2 is a reference corpus only during V3 development; each behavior must be revalidated against current `main`.
