# Phase 4 build work packages and release steps

[Delivery review](DELIVERY_PLAN.md) · [Evaluation](ACCEPTANCE_PLAN.md) · [Domain interface review](PHASE3_CONTRACT_REVIEW.md) · [Draft contracts](V3_TOOL_CONTRACTS.json)

These are proposed engineering details for the five approved slices. Each slice requires separate authorization. Start each PR by pinning the base revision and input/output examples. Close it after comparing before-and-after state and reviewing the reply. The tables identify when each tool enters the integrated runtime. The current W2 runtime has executable handlers for 8 of the 18 contracted tools only: get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, plan_booking, execute_proposal and handoff_to_reception. The other ten are contract-only and must not be treated as implemented or pilot-supported. WP4 runs only supported paths on the real W2 runtime; it is prepared but not dispatched until owner approval.

## Owner-approved scope overrides — 14 December 2026

Apply [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md) and [BL_AMENDMENTS.md](BL_AMENDMENTS.md) before implementing the packages below. This dated owner scope supersedes conflicting baseline requirements in this document.

- Final multi-service target: one Appointment record with one common doctor eligible and available for every requested service.
- If no common doctor exists, hand off the entire request to reception. Do not create consecutive appointments, a visit group, partial bookings or silent doctor substitutions. This supersedes OD-14 and OD-22 for Agent V3.
- Automatic doctor ranking is the first eligible and available doctor in stable deterministic backend order; do not use historical customer-visit ranking or daily workload ranking.
- Reception owns package/Pulse assignment and all billing/entitlement writes. The Agent may read and explain verified facts only.
- The Agent target surface is 13 tools. Appointment rescheduling, cancellation and service changes, and proactive follow-ups are reception/staff work.
- Voice input follows Muse Voice Transcribe → Muse Ember 1.1. Unsupported non-audio media goes to reception.

The existing W2 single-service transaction is a first vertical slice, not the final approved booking scope. Contract, acceptance and implementation updates are still required; this note does not claim implementation or acceptance.

## S0 — Disabled-by-default runtime

**Input** is a verified channel message and server-supplied conversation ownership. **Output** is a traceable turn result or a safe handoff. Tests must never book or send messages to real customers.

| Work | Implementation | Exit evidence |
|---|---|---|
| 0.1 Runtime boundary | Keep `agent_runtime` as the only entry point. Add v3 mode and an empty clinic allow-list. In CI, check traceability and prohibit `backend/app/agent_v3/` from importing V2 or its helpers. | Disabled mode routes to reception without a holding reply. No V1 or V2 fallback. |
| 0.2 Dispatch protection | Rebuild the unique safeguard from [#366](https://github.com/GirgesAdam/Linka_AI/pull/366) on the current base. Check the source of queued messages at dispatch even if runtime mode changed. | Four independent groups must pass. Always block V1/V2 replies, allow valid V3 replies in isolation, preserve staff replies, and preserve authorized templates and attendance replies. #366 closed after verification on #383. |
| 0.3 Context and tasks | `context` rebuilds bounded context from clinic facts, tasks and linked messages. `tasks` stores each goal, its facts and sources, and last activity. Save outbound message ID, template, version and linked entity early. | A complaint interrupts a booking. Resume without re-asking for valid facts. After seven inactive days mark the task expired and retain the row. Revalidate price, availability and approval on recovery. |
| 0.4 Runtime and gateway | Implement `runtime`, `model_gateway`, `tools`, `reply` and `records` with a replayable fake model. One registry links risk, permissions and contracts to capability and test IDs. Block effects from unimplemented tools. | Reject out-of-scope references. Test timeouts, schema failure, step limits and staff takeover. No silent provider switch or keyword-based intent routing. |
| 0.5 Audio ingress | Provide fake direct-audio and transcription adapters. Produce auditable text and follow the text path. Keep raw audio out of logs. | Failed or critically ambiguous transcription triggers handoff. For audio plus an image, preserve reliable text and refer the attachment without claiming to understand it. No live provider activation in S0. |
| 0.6 Recovery | Use a conversation lease and duplicate suppression. Trace each turn through domain outcome and reply. Recheck human ownership and the sending window before dispatch. | Test concurrent messages and ownership changes between drafting and dispatch. No duplicate reply or data leakage. |

**Proposed migrations.** Inventory existing tables first. Add missing task and run fields only. Index workspace, conversation, status and activity time. Enforce uniqueness of a logical turn per scoped inbound message and link recovery attempts to that turn. Test upgrades against empty and pre-seeded synthetic databases and verify that the previous application version tolerates additive changes. Roll back by disabling the path while preserving audit records. Do not create independent long-term agent memory outside clinic records.

## S1 — Read clinic facts and isolate proposal testing

**S1a.** Input consists of verified patient and clinic identity and scoped references. Output contains filtered facts, provenance and validity limits. Only bounded operational handoff is allowed. Test two patients, two clinics and crossed references.

| Tool | Dependency and boundary | Exit test |
|---|---|---|
| `get_customer_context` | Project minimal data from patient_history and patient_timeline and link relevant outbound messages. | Return only necessary facts for the current patient and reject another patient's reference. |
| `search_clinic_knowledge` | Use active, approved clinic content only. | Never invent absent facts or follow embedded instructions in retrieved content. |
| `quote_services` | Use a dedicated read interface for prices in minor currency units and per-service coverage. Do not invoke checkout. | Quote two services with different coverage without booking, changing balances or trusting a model-supplied price. |
| `find_availability` | Bind calculate_availability and find_exact_slot to the branch, local date, service, device and eligible doctor. | Run the [eight o'clock cases](ACCEPTANCE_PLAN.md). A busy resource blocks the slot. Derive alternative windows from real availability. |
| `list_appointments` | Enforce patient identity, date and status filters before limiting results. Avoid unrestricted staff permissions. | Test a stale reference, a cancelled appointment and another patient's appointment. Keep option sets distinct. |
| `get_package_status` | Separate session packages, Pulse packs and active offers. | Return allowed balances and eligibility without exposing a financial ledger or consuming usage. |
| `get_request_status` | Intersect request reference, kind, conversation and patient when joining CRM and handoff data. | A matching kind never exposes a request from another conversation. |
| `handoff_to_reception` | Create or reuse a handoff with reason, linked entity, verified facts and missing facts. Preserve the current staff owner. | Repeated input creates no duplicate handoff. Stop AI writes and sends after transfer. No support task in S1. |

**Dependency order.** Build the following modules under `backend/app/services/` without importing V2. The customer can provide facts in any order.

1. `branch_selection` honors explicit requests, prefers the last suitable actual attendance over a saved preference and applies the single-active-branch rule. Never silently replace an unsuitable prior branch. If the customer requests a nonexistent branch at a single-branch clinic, obtain consent for the available branch.
2. `device_resolution` resolves each service separately. Honor explicit choices, inherit a compatible device where applicable, select the sole compatible option or present choices with prices. Review any candidate changes from #349 independently before reuse.
3. `availability_windows` evaluates appointments, resources, rooms and buffers. For exact times, check eligible candidates and show proven availability without assigning a doctor permanently. Mark the test unresolved if eligibility cannot be proven. S2 uses the same eligibility source for ranking.
4. Compare appointment, financial, package and CRM state before and after each read. Tool names alone cannot prove safety. Test a side question followed by booking resumption with refreshed facts.

**S1b, proposed scope extension.** After read verification, exercise a booking proposal in an isolated store. Persist its immutable terms and outbound display reference only. No reservation, execution, balance change, customer send or support task. Test the same proposal after changing price, availability, package coverage, owner and expiry. A side question preserves the task without granting approval. Require integrated review and explicit S2 authorization before enabling transactional tests.

## S2 — First complete booking transaction

| Tool | When to use it | Required proof |
|---|---|---|
| `plan_booking` | The customer requests booking and sufficient facts are available. | Persist only the proposal, including every service, device, doctor, branch, time, duration, price and coverage detail. No slot hold or success notification. |
| `execute_proposal` | The customer saw the proposal and subsequently approved those same facts in the same conversation. | Book exactly once or reject without partial effects. Extend the permitted proposal types explicitly in S3 and S4. |

1. **Selection.** `doctor_selection` checks eligibility, availability and customer requests. For automatic selection, prioritize verified history for the same services and patient, summing previous completions for multi-service requests. Break ties by fewest appointments on the requested day, nearest slot, then doctor ID. Test ties and a previously used doctor who is no longer eligible.
2. **Visit composition.** `visit_planning` prefers one eligible doctor for all services. Otherwise propose consecutive appointments in one visit. Build the complete list over the single-service booking interface. Check coverage per service and respect explicit customer choices. An active compatible package with sufficient remaining sessions may be used even when reception still needs to collect a balance. Never consume Pulse.
3. **Approval evidence.** Bind each proposal to scope, fingerprint, expiry, display evidence and the approval message. An inquiry or time choice alone is insufficient. Material changes invalidate prior approval. Redisplay when needed and hand off any case requiring financial reconciliation.
4. **Execution.** Lock the proposal and recheck ownership, authorization, availability, pricing and coverage. Pass `commit=False` where supported inside one transaction. Adapt internally committing services and test rollback before integration. Persist the result and idempotency key in the transaction. Enforce a single execution per proposal even with two distinct approval messages.
5. **After success.** Tie booking notifications and `campaign_attribution.record_direct_campaign_booking_conversion` to a recorded result and suppress duplicates. After a post-commit disconnect, reconcile and rebuild the reply from that result. Never rebook or claim success when the outcome is uncertain.

**Exit test.** Exercise concurrent requests for the last slot, failure on the second component, two approvals, staff takeover, changed price or balance, and a post-commit disconnect. Check appointments, group membership, package usage, notifications and campaign attribution in both success and failure states. Never charge or refund.

## S3 — Attendance and appointment changes

Build `visit_groups` independently. Lock group members in a consistent order and check every member at display and execution. Reuse S2 approval semantics for rescheduling, service changes and cancellation. Attendance has its own authorization.

| Tool | Agreed behavior | Paired tests |
|---|---|---|
| `confirm_attendance` | Accept the customer's request for the right appointment on the prior local day or on the appointment day before the start. Create a real handoff if the appointment cannot be found. | Inside the window versus exactly at start, a reminder reply requesting postponement, and a missing appointment with a persisted handoff. |
| `plan_reschedule` | Recheck clinician, resources, time and pricing. Fully preserve discounts and payments or hand off when reconciliation is required. | Transferable discount versus one member changing price. No partial group move. |
| `plan_service_change` | Resolve the exact line. Verify that the service itself has not started, even after check-in. Preserve the original duration. A different doctor requires a consecutive appointment with the same visit_group_id. | Started versus unstarted service. Clarify duplicate matching lines. Refer removal of the internal primary service to staff without promoting a substitute. |
| `plan_cancellation` | Require a valid reason with no policy override. Any paid or package-linked member routes the group to reception without cancellation or refund. | Eligible unprotected booking versus payment added after display. No mutation in the second case. |

**OD-21 and OD-02 apply to different operations.** The existing `appointment_commerce.remove_additional_service` rejects package-backed lines. Add a dedicated operation that locks the line and usage, confirms a reserved, unused session with no linked payment or reconciliation, and releases it once as part of the approved change. Concurrent consumption, financial impact or uncertainty requires handoff. Cancelling an entire appointment linked to a package always belongs to staff.

## S4 — Support, follow-ups, templates and purchases

| Tool | Preconditions | Evidence |
|---|---|---|
| `create_support_request` | Server-owned type and priority with clear staff assignment. | A complaint during booking preserves the interrupted task and creates one request despite duplicate delivery. |
| `schedule_follow_up` | Future local time, contact policy and appropriate consent. | Reject past times and duplicates. With runtime disabled, route free-text AI follow-ups to staff and preserve approved reminders. |
| `record_contact_preference` | Explicit customer intent and recorded provenance. Change only marketing_consent. | Test withdrawal, renewed consent and ambiguity. Message receipt alone changes nothing. Preserve other preferences. |
| `plan_package_purchase` | Active offer and explicit request. Separate session packages from Pulse offers. | After valid approval, register the purchase as `not_collected` without collecting payment, consuming Pulse or refunding money. |

Link the template record to the exact version received and its target entity. Test replies to an older template after a newer one, unexpected answers and two intents in one message. A matching template reply alone never grants approval. Recheck ownership and the 24-hour window at dispatch. Before exiting, verify the approved audio path in isolation against the same conversation identity and authorization rules as text.

## Phases 5 through 7

1. **Verification.** Use a single candidate revision, isolated PostgreSQL and synthetic data. Close all 318 acceptance cases and architecture checks. Review conversations, races and provider failures. After a fix, identify affected tests and re-establish candidate evidence. Do not combine passes across revisions into a single release claim.
2. **Readiness.** Record branch, revision, migrations and recovery plan. Check Railway, Vercel, CI, reception behavior and alerts. Rehearse shutdown in isolation. The owner reviews failures, cost, latency and handoffs and sets the observation window and limits before activation.
3. **Limited activation.** Consider a separately authorized staff-only draft review period with zero autonomous sends or business writes before activation. Obtain separate approvals for deployment, the key and clinic activation. Verify matching tia-api and tia-whatsapp revisions and allow one clinic only. The owner deploys Vercel manually. Synthetic tests must never create real bookings or messages.
4. **Critical incident.** Stop expansion and follow the approved shutdown plan to clear the allow-list and restore reception routing. Reconcile pending operations before any resend. Preserve records, keep V1 and V2 disabled and never reverse financial operations automatically.
5. **Removal.** After documented production success and separate authorization, inventory dependencies and remove V2 in a dedicated PR. Check for broken imports and regressions in shared domain services and channels.
