# Linka Agent V3 — acceptance and evaluation plan

**Revision:** 14 December 2026 owner scope reset  
**Status:** The 22-conversation text pilot is approved, and the owner dispatches it (22 December 2026). No production acceptance is authorized here.

## 1. What counts as evidence

Keep four evidence layers separate:

1. **Domain and database tests:** deterministic backend behavior, eligibility, common-doctor selection, atomicity, idempotency, tenant isolation and financial side-effect checks on isolated PostgreSQL.
2. **Runtime contract tests:** FakeModel replays the exact 13-tool surface, strict arguments/results, approval binding, grounding, handoff, one-active-task behavior and blocked legacy tools.
3. **Integrated evaluation with the real model:** revised 24-case synthetic pilot against the amended runtime, DeepSeek V4.1 Flash through OpenRouter (BL-A35) and TestSink only. This is a separate paid/provider gate and requires explicit owner dispatch/spend authorization.
4. **Human review:** sanitized transcripts and selected voice transcripts reviewed for Egyptian Arabic, English, clarity, focused questions, price/coverage truth, refusal, handoff and no unsupported success claims.

A scripted simulator or FakeModel result is not evidence about the real model, and a run on Muse Ember 1.1, before 30 December 2026, is not evidence about DeepSeek. Evidence from a different candidate SHA cannot be combined into a single release pass.

## 2. Current evidence and blockers

- The four-request Muse compatibility probe and historical ten-conversation smoke remain historical evidence. They do not prove the amended 13-tool contract or Path B.
- W1/W2 tests use FakeModel and TestSink. W2 is a single-service/single-appointment vertical slice.
- Main includes the exact 13-tool active contract, schema loader, model gateway and registry handlers. See STATUS.md for current failures. As before, the old integrated W2 runner remains historical and fail-closed.
- The old `wp4_integrated_pilot_24.json` and #388/#389 assumptions still encode earlier package auto-use/coverage behavior and the old eight-tool runtime. Do not dispatch them. The new `wp4_scope_reset_pilot_24.json` is preparation-only and is not yet consumed by a compatible runner.
- The 318-row traceability.csv is the immutable source baseline for the previous scorer. The revised scope-aware crosswalk is traceability_scope_reset.csv. The scorer requires exactly 318 rows and loads tool references separately. Defer scorer migration to TEXT-06.
- No Muse or Voice Transcribe provider call or spend has been made for the WP-13 candidate. The pilot authorization was approved on 22 December 2026 and the first run (51182944401) measured nothing because the gateway refused every answer. The second (51192097032, two conversations) stopped on our own code again. No deployment, clinic activation, W3 or 600-case benchmark is authorized.

## 3. Amended Agent acceptance rules

### Price, package and Pulse truth

- Each requested service is quoted independently.
- If an active owned package is verified compatible with the service/device/date and has a sufficient remaining session, do not display the standalone session price. Explain that reception will apply the package.
- If no owned package is eligible, show the verified standalone service price. Ask whether the customer wants active package-offer prices; show those details only after the customer asks.
- If eligibility is unknown, do not claim or deny coverage. State that reception must verify the package question only if the customer has a package for that service or asked about one (BL-A16).
- In mixed bookings, disclose covered items and price uncovered items separately.
- Package/Pulse status and offers are read-only. No Agent tool chooses a package, selects Pulse, reserves/consumes sessions, buys packages, records payments, issues refunds or settles accounts.
- A successful Agent booking creates an appointment only. Assert zero PackageUsage, zero PulseUsage, zero package purchase, zero PaymentTransaction/refund/settlement writes and no billing-context mutation attributable to Agent execution.

### Multi-service and doctor

- A multi-service request is one Appointment record with every approved service item.
- One doctor must be eligible and available for all requested services.
- A named doctor is respected if eligible/available for all. Never silently substitute.
- Without a named doctor, use the first common eligible/available doctor in stable backend order. No historical-visit or daily-workload ranking.
- No common doctor means full reception handoff before any appointment write. No partial booking, consecutive appointment, visit group or automatic split.
- Any service/resource failure prevents the entire appointment transaction.
- Approval binds the exact complete service list, doctor, devices, branch, date/time and displayed per-service price/coverage facts.

### Lifecycle, support and consent

- Agent can list appointments and confirm attendance only.
- Reschedule, cancellation, existing-appointment service changes and doctor/device changes must hand off to reception without mutation.
- Non-medical complaint/support request may create one deduplicated CRM support task. Medical concerns hand off.
- Request status is customer-scoped.
- Contact preference tool changes marketing_consent only; WhatsApp opt-in is separate.
- Agent proactive follow-up scheduling is prohibited. Approved appointment confirmations/reminders remain template/automation-owned.

### Voice, task and resource behavior

- Voice Path B only: a transcription, then the same reasoning model. The transcriber is open again since BL-A35. Same original inbound message, same identity and ordering.
- Critical transcript ambiguity: no plan/execute; clarify or hand off.
- Images, video, documents and stickers: handoff, no AI content analysis.
- One active execution task per conversation. Side questions and corrections preserve valid facts; distinct execution goals run sequentially.
- Room occupancy and dated/ad-hoc doctor leave are not added. Missing authoritative resource facts cause handoff.
- Branch/doctor end time is the last allowed appointment start. Preserve explicit AM/PM; resolve an unqualified 8 o'clock from verified branch hours, and clarify if both periods are possible.
- Proposal TTL is configurable, default 24 hours. Stale terms require redisplay and fresh approval.

## 4. Required deterministic test families

| Family | Required evidence |
|---|---|
| 13-tool contract | Exactly the 13 approved names exposed; five removed names rejected; strict schemas and risk tiers validated. |
| Quote/coverage | Covered service hides standalone price; uncovered service shows verified price; package offer prices only after explicit request; unknown eligibility never claims coverage. |
| No financial/entitlement writes | Booking execution creates appointment/service rows only; zero PackageUsage, PulseUsage, package purchase, payment, refund or settlement writes. |
| Multi-service | One common doctor, one Appointment, all service items; no common doctor means reception handoff and zero booking writes. |
| Atomicity | Any failed service, doctor, device, slot or concurrency check leaves no partial appointment. |
| Doctor selection | Named preference honored; unavailable preference not silently replaced; otherwise first eligible common doctor in stable backend order. |
| Approval | Exact proposal displayed, current same-conversation approval, write-time revalidation; price/coverage/slot changes require new approval. |
| Reception package conversion | Both primary and additional-service line conversions; patient/service/device/date checks; payment guard; concurrency, idempotency and audit. |
| Appointment lifecycle | List and attendance confirmation allowed; reschedule/cancel/service changes hand off without Agent mutation. |
| Support and consent | Non-medical support request deduplicated; request status scoped; marketing consent only; no WhatsApp opt-in mutation. |
| Conversation | One active execution task; side-question continuity and corrections; sequential distinct goals. |
| Voice/media | Path B transcription, transcript identity/order, critical entity accuracy, ambiguity fail-closed, non-audio handoff. |
| Resources | Existing authoritative sources only; unsupported room/dated leave facts cause handoff. |
| Security | Tenant/patient isolation, prompt injection, ownership takeover, duplicate webhook, retries, no fallback model, redacted logs. |

## 5. Scope-aware traceability

Use traceability_scope_reset.csv as the working crosswalk. It retains the 318 source IDs and adds owner-scope classification plus new BL-A02–BL-A12 cases.

The classifications are:
- agent_runtime: behavior remains directly in Agent V3 scope.
- agent_rewrite: source expectation must be rewritten to the amended behavior (for example, package coverage without usage writes, one common doctor, stable deterministic doctor selection).
- agent_handoff_only: Agent recognizes the request but hands lifecycle/financial operations to reception without performing them.
- staff_workflow: reception/admin operation remains required but is not an Agent tool.
- template_automation: approved reminders/confirmations remain outside Agent-authored follow-up scheduling.
- resource_out_of_scope: no new room or ad-hoc doctor-leave source; unsupported facts hand off.

Do not silently mark a changed source expectation as passed. The original traceability.csv stays unchanged as the historical source.

architecture_quality.py (WP-ACCEPTANCE, 22 December 2026) scores the 338-row crosswalk. It checks that the 318 source criteria are present and not reworded, and reports each track apart: Agent 312, staff 3, template 23. The 40 deferred and one obsolete case stay listed but are outside every pass count, so evidence for one is refused until its status changes. text_status is never read as a pass: only reviewed evidence from the integrated runtime on the same revision counts. BL-A13, BL-A14, BL-A15 and BL-A16 have tests but no row in the crosswalk yet, and the report names them.

### Batch 1 text inventory (21 December 2026)

The original 15 columns are historical, including status and evidence_refs. The 20 old FakeModel labels are on source rows, not the 20 additions. Use text_expectation over conflicting source outcomes for this review. Read each row with its original scenario, amendments and evidence_limit. Never infer a missing implementation from missing evidence.

- covered means the mapped deterministic assertion passed at verified_sha, within the stated scope. See [W1 CI job](https://github.com/GirgesAdam/Linka_AI/actions/runs/50833474456/job/156886488701) for 11d9f226. This job is red on the five current non-approval cases. No whole-suite or model pass.
- partial identifies a related check only. Missing text interpretation, full variants, customer wording or evidence remain open. A failing node is a reproduction, never a pass.
- missing gives the nearest implementation boundary and the absent check. deferred retains non-text work. obsolete retains historical V2 cutover. clarify flags independent device decisions that the current shared-device implementation cannot settle.
- test_nodes and implementation are repository-relative paths and symbols. Shared nodes or journey IDs indicate overlap, not independent executions. Never sum overlapping rows as tests. No identical scenario strings were found. Preserve each source ID.

Journey key in numeric order (52 core, 10 supplemental). These are assessment links, not a runner manifest.

| IDs | Intents in order |
|---|---|
| Q01–08 | Address, active service, price, service comparison, ambiguous service, unknown policy, compound inquiry, price only |
| B01–12 | Display, approval, common doctor, no common doctor, named doctor, incompatible device, stable doctor, ambiguous clock, closing start, unavailable slot, branch, empty range |
| P01–08 | Offer invitation, coverage, balance, offer price, package device, decline device, mixed coverage, staff assignment |
| L01–10 | Lookup, eligible attendance, ineligible attendance, reschedule, cancel, correct proposal, refuse, ambiguous approval, replay, drift |
| S01–08 | Takeover, delayed inbound, delayed model, unauthorized payment, isolation, rollback, package debit, medical concern |
| N01–06 | Egyptian spelling, formal Arabic, English date, Arabizi, side question, branch correction |
| X01–10 | Request status, admin support, marketing withdrawal, Pulse balance, service change, task expiry, restart, changed terms after refusal, conflicting knowledge, unavailable resources |

T33 and MD-T02 were blocking gaps per DECISION_LOG.md (21 Dec) and are covered since #402. B06 links the device risk, without treating an incompatible-device rejection as proof of compatible independent selection. Room/leave inference and hypothetical standalone package pricing remain unverified. Use the current handoff for gate status. No Voice, runner migration, model dispatch or activation in Batch 1.

## 6. Revised integrated pilot

The current target is the 24-case synthetic matrix in PHASE3_PILOT_MATRIX.md and wp4_scope_reset_pilot_24.json. It exposes all 13 target tools on every model turn, while each scenario declares required and forbidden calls.

The old 90-conversation matrix and the old eight-tool wp4_integrated_pilot_24.json are not dispatch targets. The 600-conversation benchmark remains No-Go unless separately reopened by the owner.

The runner, graders and offline replay match this target since 22 December 2026. See the evaluation README for the commands. The items below still gate a live run.

Before any integrated run:
- WP-13 and related runtime work must be implemented and tested.
- The active contract, gateway, registry, schema loader, pilot runner and manifest must all describe the same 13-tool candidate SHA.
- Use isolated disposable PostgreSQL, synthetic fixtures and TestSink; no WhatsApp sends or real clinic writes.
- Verify that the GitHub Environment accepts `main` only, the owner-only manual workflow, secret boundary, spend guard and transcript handling.
- Obtain separate explicit owner authorization for provider dispatch and the exact spend ceiling. No prior budget transfers automatically.

## 7. Reporting and Go/No-Go

Report by language and case: completion, required/forbidden tool calls, argument accuracy, appointment and service row counts, PackageUsage/PulseUsage/payment/refund deltas, handoff count, grounding failures, critical failures, p50/p95 latency, actual input/output/audio usage, verified billed cost (or explicitly unavailable), and human transcript review.

Any unauthorized booking, partial multi-service appointment, wrong doctor, hidden/incorrect price or coverage claim, entitlement/billing write, unsupported success claim, privacy breach or unsafe voice action is a critical failure regardless of aggregate score.

Numeric latency and cost targets remain provisional until measured and separately approved. The report ends with an owner Go/No-Go. No W3, 600-case benchmark, production deployment or clinic activation follows automatically.
