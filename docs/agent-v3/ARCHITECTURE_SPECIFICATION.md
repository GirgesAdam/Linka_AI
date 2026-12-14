# Linka Agent V3 – Architecture specification and ADRs

**Source export:** 2026-12-12 · **Revision:** 2026-12-13 · **Status:** **Owner-approved architecture** (2026-12-13); Phase 3 evidence gates remain open.

This is the canonical architecture specification mirrored from the supplied Claude export. The owner-approved [14 December scope amendment](OWNER_SCOPE_AMENDMENT_2026-12-14.md) is a dated controlling override for the product and tool-scope decisions it identifies; the original source export remains unchanged. Until the follow-on contract and architecture updates are complete, conflicting 18-tool, automatic package-use and lifecycle assumptions below are historical baseline text and must not be used to dispatch the pilot. The single-agent architecture and Muse Ember 1.1 reasoning model remain. ADR-003..ADR-012 remain accepted subject to the dated scope amendment; ADR-001/ADR-002 remain conditional on revised Phase 3 evidence.

## Summary and approval record

Linka Agent V3 is one Muse Ember 1.1 agent that reasons in natural language and acts only through typed tools. Each tool calls a deterministic domain service that owns availability, money, authorization, tenant scope and transactions. In short, the model proposes and the backend decides.

V3 lives in a new package, `backend/app/agent_v3/`, and imports nothing from `agent_v2` or its runtime helpers. Phase 1 (PR #367, merged as `f7519855` on 2026-12-12) already removed V1 and froze V2. Production therefore sends no AI replies today.

The design covers all 28 owner decisions (OD-01..OD-27 and OD-08a) and all 318 documented acceptance tests in Business Logic v1.7. All 318 are in scope, including the 13 voice/media tests governed by OD-13; incoming voice notes must be converted to text and interpreted, while unsupported non-audio media is handed to reception. The approved evaluation compares experimental native Muse Ember 1.1 audio input with a separate Muse Voice Transcribe → Muse Ember path; neither path is selected until technical, dialect-quality, privacy and cost evaluation is complete. Meta's model chooser specifically recommends Muse Spark 1.2 or Voice Transcribe for audio understanding, so direct Ember audio must first pass a synthetic-only compatibility check. Three domain policies that V3 needs do not exist outside V2 today: doctor selection, branch selection and dynamic availability windows. They are built as new deterministic modules, not as prompt text.

**Owner approval — recorded 2026-12-13 (architecture baseline; amended by the 14 December 2026 scope decision):**

1. The owner approved the corrected runtime architecture, the 18-tool contract model, write categories, authorization boundaries and risk tiers.
2. ADR-003..ADR-012 are **Accepted**. ADR-001 (single-agent/tool-set reliability) and ADR-002 (Muse model gateway) remain **Conditional** until Phase 3 evidence is reviewed and accepted.
3. Phase 3 preparation and evaluation are authorized. The 90-conversation pilot remains behind its separate workflow/environment and spend-guard checks. Its results and actual cost must be reported before a separate owner Go/No-Go decision on the 600-conversation benchmark.
4. This approval does not authorize merging PR #372, starting Phase 4/Slice 0, changing frozen V2, Production deployment, or enabling V3 for any clinic.
5. The owner directed that native Muse Ember 1.1 audio input be evaluated alongside the dedicated Muse Voice Transcribe path; this selects neither path yet.

This decision authorizes the approved architecture and Phase 3 evaluation only. It does **not** authorize merging PR #372, #368, #369 or #366; starting Phase 4/Slice 0; modifying frozen V2; Production deployment; or enabling V3 for any clinic.

### Engineering revision after independent review (2026-12-14)

The approval record above is historical. The revised draft suspends the scripted 90 and 600 sequence. The owner delegated scheduling to engineering. The proposed changes below require separate authorization for each build slice, paid test, merge and rollout. Existing accepted ADRs and product rules remain in force.

The owner clarified UX-01 for Arabizi messages. Reply in natural Egyptian Arabic using Arabic script by default. Use Arabizi on explicit request. Evaluate both behaviors and changes of preference within a conversation.

## Owner-approved V3 scope overrides — 14 December 2026

The dated owner amendment [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md), together with [BL_AMENDMENTS.md](BL_AMENDMENTS.md), is controlling wherever this baseline specification conflicts with the approved 14 December scope.

**Multi-service rule (option A, explicitly confirmed):** one Appointment record, one doctor eligible and available for every requested service, and all requested services validated and quoted independently before one atomic booking. If no common doctor exists, hand off the whole request to reception. Agent V3 must not create consecutive appointments or a visit group and must not silently substitute a doctor. This supersedes the multi-doctor consecutive-appointment behavior in OD-14 and OD-22 for Agent V3. The original Business Logic source is not edited.

The same dated amendment supersedes the earlier 18-tool target, historical/workload doctor ranking, Agent lifecycle-write tools, Agent package/Pulse billing writes, proactive AI follow-ups and the earlier audio-path bakeoff. Until the follow-on contract and traceability updates are complete, baseline tables below that show those superseded behaviors are historical source context, not the implementation target.

## Sources, authority order and research findings

When sources disagree, the higher one wins: Business Logic v1.7, then owner decisions, then approved ADRs, then Engineering Plan v1.0, then existing code, then external references. External research shapes *how* V3 is built. It never changes *what* Linka does.

| Reference | What V3 adopts from it |
| --- | --- |
| [OpenAI, A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) | Maximise one agent before splitting into several. Tools are typed as data, action or orchestration. Every tool carries a risk rating, and high-risk actions or repeated failures go to a human. Build the eval baseline first. |
| [Anthropic, Building effective agents (2024-12-19)](https://www.anthropic.com/research/building-effective-agents) | Start with the simplest design that works. Use deterministic workflows where the path is known and agent autonomy only where it is not. Treat tool descriptions as an interface (ACI) and make wrong arguments impossible (poka-yoke). Keep the plan transparent. |
| [Anthropic, Demystifying evals for AI agents (2026-01-09)](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) | Evals are tasks, trials, graders and transcripts. Combine code graders (state checks), model graders (tone, dialect) and human review. Use pass^k for customer-facing consistency. Separate capability evals from regression evals and read the transcripts. |
| [OWASP Top 10 for Agentic Applications (2025-12-09)](https://genai.owasp.org/2025/12/09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/) | ASI01..ASI10 threat list, mapped to controls in *Security and safety controls*. |
| [OWASP Securing Agentic Applications v2](https://genai.owasp.org/resource/securing-agentic-applications-v2/) | Least-privilege identity per run, runtime protection, supply-chain pinning and assurance testing. The PDF's detailed controls were not read for this draft. |
| [NIST AI 600-1 Generative AI Profile (July 2024)](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf) | Risks that apply to Linka: confabulation, data privacy, information security, human-AI configuration and value chain. Actions used: MS-2.5-003, MP-2.3-005, MS-2.7-007, GV-1.7-001, MP-4.1-009, GV-6.1-007, GV-6.2-001. |

Internal sources: Business Logic v1.7 (§3, §14–§19, I2, I4, I5, I6, I15, I17, I18) and Engineering Plan v1.0 (§6 capability contract, §7 architecture principles and the ADR list), both in project files. Code baseline: `main` at `f7519855`.

## Requirements inventory

Business Logic v1.7 contains 28 binding owner decisions, 318 acceptance tests, 9 execution rules (EX-01..EX-09), 7 model rules (MOD-01..MOD-07) and 9 capability groups (A–I in I18.2). All 318 tests are in scope and require passing automated or recorded evidence. The 13 voice/media tests (F-T01–F-T12, E-T25) are not deferred: they must verify OD-13 voice transcription/understanding and the handoff of unsupported media or audio that cannot be safely transcribed.

| Test family | BL section | Tests | Main subject |
| --- | --- | --- | --- |
| T01–T60 | §18 | 60 | General behaviour: state, approval, packages, groups, safety, concurrency |
| OA-T01–OA-T18 | B1 | 18 | OD-01..OD-07: attendance window, cancellation, package eligibility, price approval, doctor auto-pick, reschedule money |
| MD-T01–MD-T10 | C3 | 10 | OD-08 and OD-11: one device per service |
| D-T01–D-T30 | D7 | 30 | OD-08a, OD-09, OD-10, confirmation channels, handoff races, follow-ups, 24-hour window |
| E-T01–E-T26 | E5 | 26 | OD-12 doctor load, knowledge, integrations, webhooks, single-flight, media |
| F-T01–F-T28 | F4 | 28 | OD-13 voice notes, time expressions, packages, outcome truth |
| G-T01–G-T28 | G6 | 28 | OD-14..OD-18: multi-doctor visits, service changes, partly paid packages, branch |
| H-T01–H-T32 | H9 | 32 | OD-19..OD-23 and the I4 doctor tie-break |
| I15-T01–I15-T30 | I15.4 | 30 | OD-24 single branch and OD-25 dynamic windows |
| I17-T01–I17-T20 | I17.7 | 20 | OD-26 flexible information order |
| I18-T01–I18-T36 | I18.7 | 36 | OD-27 full customer lifecycle: templates, notifications, complaints, marketing |

**Execution rules (§15) that every write must meet:** write only when ready and authorised, inside tenant and patient scope; one outer transaction with savepoints; stable idempotency keys; recheck human ownership before replying; no blind retry; audit with the real model name; contain model failures with no GPT fallback; the backend owns time, money and availability; prompt-injection audit.

**Model rules (§16):** Muse Ember 1.1 is the only customer model, through Meta's OpenAI-compatible Responses API. A model failure produces a safe state and no write. It never falls back to another vendor.

**Document conflicts and how this spec resolves them:** G-T17 still calls package-backed service removal an open owner question, but OD-21 closed it, so OD-21 governs. HF-08 conflicts with OD-27 on scope, so OD-27 governs. I2's heading says 27 decisions, but the register holds 28 (OD-08a included); all 28 are traced. The §19 open risks (11 items) are engineering proof items, not owner questions, and each is assigned to a phase in *Delivery plan and status*.

## Capability catalog A–I

V3 has 19 customer capabilities, grouped by the nine I18.2 groups, plus 4 platform guarantees that every capability inherits. Each acceptance test is assigned to exactly one primary capability; the count column sums to 318.

| ID | Capability | BL decisions | Domain services (status on `main`) | Tools | Tests |
| --- | --- | --- | --- | --- | --- |
| A1 | Turn understanding and task state: multiple intents, references, topic switches, flexible information order | OD-26 | New `agent_v3` task store | none (model + state) | 36 |
| A2 | Voice-note and media intake | OD-13 | **In scope**: transcribe incoming voice notes and pass the transcript through the same V3 conversation, authorization and approval flow; hand off unsupported non-audio media | New channel-level `audio_ingress` adapter (direct Ember vs transcription path pending) | 13 |
| A3 | Replies to templates and outbound messages | OD-27, I18.3 | `outbound_communications`, `channels` (exist) | `get_customer_context` | 10 |
| B1 | Customer identity, profile and history | OD-27 | `patient_history`, clinic adapter `get_patient` (exist) | `get_customer_context` | 2 |
| B2 | Clinic knowledge: services, prices, devices, doctors, branches, hours, policies, approved content | OD-27 | `clinic_knowledge_base`, `agent_knowledge`, adapter `build_catalog` (exist) | `search_clinic_knowledge` | 6 |
| C1 | Inquiry and service discovery, no diagnosis | OD-27 | as B2 | `search_clinic_knowledge`, `quote_services` | 3 |
| D1 | Branch resolution | OD-18, OD-23, OD-24, I5 | **Missing outside V2**: new `branch_selection` | inside `find_availability`, `plan_booking` | 20 |
| D2 | Availability: exact slot first, else dynamic windows | OD-25 | `booking.calculate_availability`, `find_exact_slot` (exist); new `availability_windows` | `find_availability` | 25 |
| D3 | Booking plan: device, doctor, multi-doctor visit, price and package coverage | OD-04, 05, 06, 08, 08a, 09, 11, 12, 14, 15, 17 | `patient_packages.validate_package_for_booking` (exists); new `doctor_selection`, `device_resolution`, `visit_planning` | `plan_booking`, `quote_services` | 55 |
| D4 | Booking execution after approval | OD-05, OD-14, OD-22 | `appointment_creation.create_appointment_operation` (exists); visit-group create in V2 only | `execute_proposal` | 13 |
| D5 | Appointment lookup and attendance confirmation | OD-01 | `appointment_confirmation`, `appointment_operations.confirm_appointment_operation` (exist) | `list_appointments`, `confirm_attendance` | 8 |
| D6 | Reschedule, single and grouped | OD-07, OD-10 | `reschedule_appointment_operation` (exists); `reschedule_visit_group_operation` lives in `agent_v2` | `plan_reschedule`, `execute_proposal` | 14 |
| D7 | Add or remove a service | OD-16, 19, 20, 21, 22 | `appointment_commerce.add_additional_service`, `remove_additional_service`, `patient_packages.release_package_usage`, `service_change_requires_human` (exist) | `plan_service_change`, `execute_proposal` | 28 |
| D8 | Cancellation, single and grouped | OD-02, OD-03 | `cancel_appointment_operation`, `cancellation_override_required` (exist); `cancel_visit_group_operation` lives in `agent_v2` | `plan_cancellation`, `execute_proposal` | 10 |
| E1 | Packages, Pulse and financial facts | OD-04, OD-17 | `package_offers`, `package_refund_quotes`, `patient_packages`, `pulse_billing` (exist) | `get_package_status`, `quote_services`, `plan_package_purchase`, `execute_proposal` | 11 |
| F1 | Reminders, notifications and follow-ups | OD-27 | `automations`, `crm_tasks`, `outbound_communications`, WhatsApp 24-hour window (exist) | `schedule_follow_up` | 22 |
| G1 | Complaints, support requests and medical-safety routing | OD-27 | `crm_tasks`, `handoffs` (exist) | `create_support_request`, `get_request_status` | 5 |
| H1 | Consent and authorised outreach | OD-27 | marketing consent fields, `campaign_attribution` (exist; V3 re-wires the booking conversion) | `record_contact_preference` | 5 |
| I1 | Reception handoff with summary | all | `handoffs.create_handoff` (exists) | `handoff_to_reception` | 3 |
| X1 | Tenant and patient isolation | EX-01 | clinic adapter `authority` (exists) | enforced in every tool | 3 |
| X2 | Idempotency, single flight, human-ownership races, delivery recovery | EX-03..05 | `channels`, `conversation_ownership`, `meta_whatsapp_transport` (exist) | enforced in the runtime | 18 |
| X3 | Model failure containment and prompt-injection defence | EX-07, EX-09, MOD-01..07 | new `agent_v3` model gateway | enforced in the runtime | 4 |
| X4 | External clinic system authority | EX-01 | `integrations/clinic/registry`, `authority` (exist) | enforced in every tool | 4 |

Each capability will carry the full Engineering Plan §6 contract (purpose, inputs, context, preconditions, authorization, outputs, failure modes, handoff rules, BL IDs, eval cases) in `docs/agent-v3/capabilities/`. The first strict 18-tool input/result schema draft is in `V3_TOOL_CONTRACTS.json`; exact adapter and transaction review remains a Phase 3 gate.

## Traceability matrix

All 28 owner decisions trace to a capability, the applicable deterministic domain rule or state/response mechanism, and at least one acceptance test. A dedicated tool is mapped **where one exists**; OD-11 and OD-26 intentionally have no dedicated tool. 215 of the 318 tests prove a specific decision. The other 103 prove the execution rules and platform guarantees (state, idempotency, isolation, model failure) and are traced through the capability catalog above.

| Decision | Rule in one line | Capability | Domain service | Tool | Tests |
| --- | --- | --- | --- | --- | --- |
| OD-01 | Confirm attendance only the day before or on the day before start, branch-local date | D5 | `appointment_confirmation.can_customer_confirm_appointment` | `confirm_attendance` | OA-T01–OA-T03, D-T12–D-T14, I18-T05 |
| OD-02 | Cancelling a package-linked appointment always goes to reception | D8 | `cancellation_override_required`, `handoffs.create_handoff` | `plan_cancellation` | OA-T04, OA-T06, G-T08, I18-T16, T39 |
| OD-03 | Cancelling a paid appointment goes to reception, no auto refund | D8 | as OD-02 | `plan_cancellation` | OA-T05–OA-T06, G-T07, F-T06, T39 |
| OD-04 | Package eligibility per service; auto-use a compatible package unless the customer says otherwise | D3 | `patient_packages.validate_package_for_booking` | `plan_booking` | OA-T08–OA-T10, T21–T24, MD-T05 |
| OD-05 | Show price or coverage first; book only after approval of those same facts | D3, D4 | proposal fingerprint in `agent_v3` + write-time recheck | `plan_booking`, `execute_proposal` | OA-T11–OA-T13, T04, T08, D-T08, F-T02–F-T03, I17-T16, I17-T18 |
| OD-06 | Auto-pick a compatible available doctor when none is requested | D3 | new `doctor_selection` | `plan_booking` | OA-T14–OA-T15, D-T07, I17-T09 |
| OD-07 | Reschedule goes to reception if price changes or money needs settling | D6 | `reschedule_appointment_operation` + money guard | `plan_reschedule` | OA-T16–OA-T18, T42 |
| OD-08 | One device per service; added service inherits the reference device if compatible | D3 | new `device_resolution` | `plan_booking` | MD-T01–MD-T10, T33 |
| OD-08a | Incompatible default device: auto-pick the only compatible one, else show options and prices | D3 | new `device_resolution` | `plan_booking`, `find_availability` | D-T01–D-T03, I15-T21 |
| OD-09 | A doctor who already did this service for the customer comes first | D3 | new `doctor_selection` | `plan_booking` | D-T04–D-T07, E-T02–E-T04 |
| OD-10 | A discount alone does not block a reschedule if money is fully preserved | D6 | reschedule money guard | `plan_reschedule` | D-T09–D-T11 |
| OD-11 | All services are equal to the customer; never say primary or additional | D3 | response contract | none | MD-T08 |
| OD-12 | Doctor load = number of appointments on the requested local day | D3 | new `doctor_selection` (I4.d count) | `plan_booking` | E-T01, E-T05, H-T22–H-T23 |
| OD-13 | Incoming voice notes are transcribed and interpreted under the same rules as text; unsupported non-audio media and unsafe/failed transcription go to reception. | A2 | New channel-level transcription adapter + existing V3 conversation/tool authorization flow | no dedicated model tool; channel intake | F-T01–F-T12, E-T25 (media/failure interpretation below) |
| OD-14 | No single doctor for all services: consecutive appointments, one approval for the whole plan | D3, D4 | new `visit_planning` | `plan_booking`, `execute_proposal` | G-T01–G-T06 |
| OD-15 | Multi-service: highest total verified executions, then lowest load | D3 | new `doctor_selection` (I4.c) | `plan_booking` | G-T09–G-T12, H-T21–H-T24 |
| OD-16 | Add or remove a service after checks and approval; appointment duration stays fixed | D7 | `appointment_commerce` | `plan_service_change` | G-T13–G-T19 |
| OD-17 | A package session can be used even if the package is not fully paid | D3, E1 | `patient_packages` | `plan_booking` | G-T20–G-T23 |
| OD-18 | No branch given: last visited branch if suitable, else ask | D1 | new `branch_selection` | `find_availability`, `plan_booking` | G-T24–G-T28 |
| OD-19 | A service may change after check-in while that service has not started | D7 | `service_change_requires_human` + service lifecycle | `plan_service_change` | H-T01–H-T05 |
| OD-20 | Removing the internal primary service goes to reception | D7 | `appointment_commerce` guard | `plan_service_change` | H-T06 |
| OD-21 | Release a reserved, unconsumed, unpaid package usage; else reception | D7 | `patient_packages.release_package_usage` | `plan_service_change` | H-T07–H-T14, G-T17 |
| OD-22 | A service needing another doctor becomes a consecutive appointment in the same visit group | D7, D4 | new `visit_planning` + visit-group domain ops | `plan_service_change` | H-T15–H-T20 |
| OD-23 | Last visited branch beats `preferred_branch_id` unless the customer asks otherwise | D1 | new `branch_selection` | `find_availability` | H-T25–H-T31, G-T27 |
| OD-24 | One active branch: pick it without asking | D1 | new `branch_selection` | `find_availability` | I15-T01–I15-T07, I17-T08 |
| OD-25 | Check a requested time first; if taken, show dynamic windows, not single nearest hours | D2 | `find_exact_slot` + new `availability_windows` | `find_availability` | I15-T08–I15-T30, T16–T17 |
| OD-26 | Any information order; ask only for what is missing; keep and revalidate what was given | A1 | `agent_v3` task store | none | I17-T01–I17-T20 |
| OD-27 | V3 manages the whole customer lifecycle within each operation's permissions | all | all | all | I18-T01–I18-T36 |

The per-test version (318 rows: test, capability, decisions, family) is maintained at `docs/agent-v3/traceability.csv`, so CI can check that every test ID has a passing eval or a recorded manual check.

## Runtime architecture and data flow

One inbound WhatsApp message produces one agent run. The run stops before any work if a human owns the conversation, and every path to business data passes through the tool gate.

&#91;embedded content: V3 runtime · 9 components, one write boundary\]

A turn runs in this order:

1. The channel adapter receives the message, takes the per-conversation lease and drops duplicates. For voice notes, the channel-level audio adapter supports two evaluated paths: (a) pass the original audio to Muse Ember 1.1 and require a text transcript/interpretation output, or (b) transcribe with Muse Voice Transcribe then pass the resulting text to Muse Ember. Attach the resulting transcript and processing metadata to the original inbound message; never create a second customer message. Images, video, documents and stickers go to reception.
2. The context builder reads, from the database only: recent messages, the verified customer, the open task, and outbound messages the customer may be replying to.
3. The Muse agent loop decides what the customer means and calls tools. It may call several read and plan tools in one turn, up to a fixed step limit.
4. The tool gate maps references to real IDs inside the workspace and patient, enforces the risk tier, and for `execute_proposal` rechecks availability, price, coverage, approval evidence and human ownership.
5. Domain services do the work in one transaction with savepoints and an idempotency key. Results come back to the loop as facts.
6. The reply sender rechecks human ownership and the 24-hour window, then sends text that states only facts from this turn's tool results. Confirmations go out only after a recorded success.
7. The run record stores model name, prompt version, tool calls, results, latency and cost for audit and evals.

**Failure behaviour:** a model timeout, invalid tool arguments or a step-limit hit ends the turn with no write. The customer gets a short holding reply or a reception handoff, and the run is marked failed. Nothing is retried blindly and no other model is called.

**Package layout:** `backend/app/agent_v3/` holds `runtime` (turn runner), `context`, `model_gateway`, `tools` (registry and one module per tool), `tasks`, `proposals`, `reply` and `records`. New deterministic policies live in `backend/app/services/`. The existing `agent_runtime` facade gains mode `v3` and is the only entry point from channels.

### OD-13 voice-note processing contract

- Voice notes are customer messages, not a separate task or a new inbound message. Reuse the existing `meta_whatsapp_media` ingestion and `ChannelInboundEvent` idempotency path; do not create a second webhook path. Keep the original provider message ID, conversation ordering, lease and ownership epoch; attach the transcript and transcription metadata to that original inbound record.
- The transcript is untrusted customer content. It receives no authority beyond the original message and is processed by the same context builder, intent interpretation, tool gate, authorization, approval and write-time revalidation as typed text.
- Do not infer consent, booking approval, service/device choice, date/time or financial authorization from unclear audio. If a critical entity or approval phrase is uncertain, ask a focused clarification or hand off; never write based on a guessed transcript.
- Preserve the original audio according to the approved retention policy, minimize provider payloads, and do not log raw audio or unnecessary transcript content. A transcription failure, unsafe/ambiguous result or provider timeout fails closed and hands off without a business write.
- Images, video, documents and stickers remain outside automatic interpretation and go to reception. If a message contains both audio and unsupported media, transcribe the audio and hand off the unsupported attachment without claiming to understand it.
- The audio path is not selected by this architecture. Evaluate native Muse Ember 1.1 audio input against Muse Voice Transcribe → Muse Ember using the same synthetic Egyptian-Arabic/English recordings and ground truth. Test transcript quality and critical-entity accuracy (service, device, branch, doctor, date, time, amount and approval language), privacy/retention, latency and total cost. The direct Ember path must produce an auditable text transcript or equivalent text evidence; do not treat audio understanding without traceable text as proof of OD-13. No live audio request is authorized until the GitHub Actions environment and spend guard are approved.

## Tool contracts

The model sees 18 tools in four risk tiers. The architecture distinguishes five operation categories: (1) read-only operations, which persist no state; (2) proposal persistence, which creates or updates only a scoped proposal record and lifecycle metadata; (3) proposal-gated transactional business mutations, performed only by `execute_proposal`; (4) independently authorized operational writes, each governed by its own tool-specific policy; and (5) the bounded safety handoff, which creates/reuses a handoff and transfers control to reception without changing booking or financial state.

`execute_proposal` is the only proposal-gated tool that performs core transactional business mutations. It accepts only the ID of a proposal built by the backend, shown to the customer and rechecked at write time. Other write-capable tools do not gain authority to create or alter bookings, package usage, Pulse usage, payments, refunds or other transactional business state.

| Tier | Tool | Does | Writes | Customer approval needed |
| --- | --- | --- | --- | --- |
| Read | `get_customer_context` | Verified identity, upcoming appointments, packages summary, last visited branch, open requests, recent outbound messages | No | No |
| Read | `search_clinic_knowledge` | Catalog and approved clinic content: services, prices, devices, doctors, branches, hours, policies | No | No |
| Read | `quote_services` | Price or package coverage per service, device and doctor | No | No |
| Read | `find_availability` | Resolves branch and device, checks an exact time, else returns dynamic windows | No | No |
| Read | `list_appointments` | The customer's appointments with allowed actions | No | No |
| Read | `get_package_status` | Packages, sessions, Pulse balance, offers, refund quotes | No | No |
| Read | `get_request_status` | Status of a handoff or support request | No | No |
| Plan | `plan_booking` | Builds a booking proposal: services, devices, doctors, branch, slots, price, coverage, expiry | Proposal row only | No |
| Plan | `plan_reschedule` | Proposal, or `handoff_required` with the money reason (OD-07, OD-10) | Proposal row only | No |
| Plan | `plan_service_change` | Proposal, or `handoff_required` (OD-16, OD-19..OD-22) | Proposal row only | No |
| Plan | `plan_cancellation` | Proposal, or `handoff_required` (OD-02, OD-03) | Proposal row only | No |
| Plan | `plan_package_purchase` | Offer proposal with zero payment collected | Proposal row only | No |
| Write, high | `execute_proposal` | Rechecks, then executes the approved proposal in one transaction | Yes | Yes |
| Write, medium | `confirm_attendance` | Confirms attendance inside the OD-01 window | Yes | The customer's own request |
| Write, medium | `create_support_request` | Complaint or support task with priority | CRM task | No |
| Write, medium | `schedule_follow_up` | Follow-up job within the contact policy | CRM job | No |
| Write, medium | `record_contact_preference` | Marketing opt-in or opt-out | Consent fields | The customer's own request |
| Always allowed | `handoff_to_reception` | Handoff with summary: who, what, linked entity, verified facts, missing facts, reason | Handoff | No |

**Authorization and failure rules by write category:**

- **Read-only operations:** require verified workspace and patient scope; return backend-owned facts only; perform no persisted write.
- **Proposal persistence:** may write only a proposal record and its lifecycle metadata. The backend owns the proposal contents, scope, expiry, fingerprint and idempotency. Planning must not reserve a slot, consume/release package or Pulse usage, create an appointment, collect money, issue a refund, create a CRM task or send a customer confirmation.
- **Proposal-gated transactional mutation (`execute_proposal`):** requires customer approval of the same proposal that was displayed, with approval evidence from the same conversation and after display. It rechecks availability, price, coverage, authorization and human ownership immediately before the domain transaction. Expiry, fingerprint mismatch, scope mismatch, takeover or uncertain execution fails closed without a partial business mutation.
- **Independently authorized operational writes:** `confirm_attendance`, `create_support_request`, `schedule_follow_up` and `record_contact_preference` use their own backend policy and preconditions. They require verified tenant/patient/conversation scope, tool-specific authorization, stable idempotency and a human-ownership recheck. They do not require a booking proposal.
- **Safety handoff (`handoff_to_reception`):** creates or reuses a scoped handoff and yields control to staff. It must preserve an existing staff owner/assignment and never take control away from staff. Once reception owns the conversation, pending AI work must not write or send.
- **Failure handling:** all non-handoff writes fail closed on invalid arguments, stale authority, scope mismatch, human takeover or uncertain prior execution. Retries reconcile through the original idempotency key; no blind retry is allowed. Every result is audited without logging secrets.

**Rules every tool follows (poka-yoke):**

1. Arguments use catalog keys and short references from the current context (`svc_3`, `apt_1`), never raw database IDs. The runtime maps references to real IDs inside the tenant and patient scope, and an unknown reference is an error.
2. Times are local wall-clock values with the branch timezone resolved by the backend. The model never sends UTC instants or prices.
3. Results carry facts plus a `customer_visible` block. The model may state only facts that appear in a tool result from this turn or in verified context.
4. A proposal has a fingerprint over every fact the customer must approve (services, devices, doctor, branch, start times, price, coverage). `execute_proposal` refuses if the proposal expired, if the fingerprint no longer matches after recheck, or if the proposal was never shown to the customer.
5. **Proposal approval applies only to `execute_proposal`.** The model interprets customer approval in natural language, with no keyword list. The backend still checks structure: the model must cite the customer message that approved, and that message must come from the customer, after the proposal was shown, in the same conversation. Independently authorized operational writes use their own tool-specific authorization and do not inherit a general proposal-approval requirement.
6. Every write uses a stable idempotency key derived from the inbound message and the specific operation/target (and the proposal ID for `execute_proposal`), so a repeated webhook or retry reconciles to the first result.

## Security and safety controls

V3 treats every model output, customer message, knowledge text and external tool result as untrusted input. Authority comes only from the backend: the verified channel identity, the workspace, and the domain services' own checks.

| Threat | Control in V3 | Proven by |
| --- | --- | --- |
| ASI01 Agent goal hijack (prompt injection in messages, knowledge or tool results) | Untrusted text is fenced in the prompt; tools cannot widen scope; proposal-gated transactional mutations require a backend-built proposal, while operational writes require their own backend policy; injection attempts are audited (EX-09) | T56, E-T11, F-T12 |
| ASI02 Tool misuse | Typed arguments, references instead of IDs, risk tiers, proposal fingerprint and write-time recheck for transactional mutations, plus explicit tool-level authorization for operational writes | T07, T08, T58, OA-T13 |
| ASI03 Identity and privilege abuse | Each run is bound to one workspace, one conversation and one verified patient; no tool takes a workspace or patient argument | T46, E-T07, E-T15, I18-T26 |
| ASI04 Agentic supply chain | One pinned model (`muse-ember-1.1`), no vendor fallback, prompt and tool schemas versioned in the repo and recorded per run | T60, MOD-01..07 |
| ASI05 Unexpected code execution | The model never produces code, SQL or URLs that are executed | Design rule, code review |
| ASI06 Memory and context poisoning | Task state stores only backend-verified facts and the customer's stated preferences; stale facts are rechecked before use | T05, T09, T18, I17-T13 |
| ASI07 Insecure inter-agent communication | Not applicable: one agent, no agent-to-agent messages (ADR-001) | n/a |
| ASI08 Cascading failures | Model timeout or invalid output leads to a safe holding reply or a handoff, never a write; per-conversation single flight | T55, E-T18, E-T19 |
| ASI09 Human-agent trust exploitation | Confirmations are sent only after the system records success; no claimed result without a domain result | D-T30, I18-T13, I18-T14, F-T28 |
| ASI10 Rogue agents | Human ownership is rechecked before every non-handoff write and every send; a handoff may transfer only an AI-owned conversation and must preserve any staff owner; staff takeover cancels pending AI work | T48, D-T16, E-T20, F-T10 |

**NIST AI 600-1 risks that apply:**

- Confabulation (MS-2.5-003): every price, time and policy in a reply must come from a tool result; a code grader checks this in evals.
- Data privacy (MP-2.3-005): the prompt holds only the current patient's data; transcripts in eval fixtures are synthetic.
- Information security (MS-2.7-007): red-team prompt-injection suite runs in CI before each release.
- Human-AI configuration (GV-1.7-001, MP-4.1-009): reception handoff is always available and carries a full summary.
- Value chain (GV-6.1-007, GV-6.2-001): Meta model version, region and data terms are recorded; a provider change requires a re-run of the eval suite.

**Medical safety:** V3 explains services but never diagnoses or recommends treatment for symptoms (I18-T18). Urgent medical, privacy and payment-dispute messages go to reception with a priority (T47).

## Evaluation strategy

V3 is released only when every in-scope BL test (318 of 318, including OD-13 voice/media cases) has a passing check and the customer-facing tests pass consistently across repeated Muse runs. Three test layers cover different risks, and each costs a different amount to run.

| Layer | What it proves | How it runs | When |
| --- | --- | --- | --- |
| 1. Deterministic domain tests | Doctor, branch, device and window policies; proposal fingerprint; write rechecks; idempotency; isolation; races | pytest with PostgreSQL, no model | Every PR (CI) |
| 2. Scripted-model runtime tests | Tool order, refusal paths, approval checks, failure containment, ownership rechecks | pytest with a fake model that replays fixed tool calls | Every PR (CI) |
| 3. Live Muse conversation evals | Understanding typed messages and voice-note transcripts in Egyptian Arabic and English, asking only for missing facts, natural replies, no invented facts | Eval harness against Muse Ember 1.1 with seeded fixture clinics and approved synthetic audio/transcription fixtures, no WhatsApp sends | Nightly and before each release, manual trigger only |

**Graders for layer 3:**

- Code graders check end state: database rows written, number of writes, proposal state, handoff created, and that every number in the reply matches a tool result.
- Independent reviewers assess tone, dialect, focused clarification and OD-11. Any model grader must be calibrated against blinded human judgments. No provider may approve its own release.
- Human review: the owner or reception reads a weekly sample of transcripts, starting with every failure.

**Metrics and release bar:**

- Freeze phrasings, sample sizes and repetitions before running. Report Egyptian Arabic, Arabizi or typos, and English separately.
- Numeric thresholds stay provisional until the Phase 3 pilot gives a measured baseline. Any unauthorised execution, incorrect financial operation or invented operational result is a critical blocker, whatever the aggregate scores.
- Capability evals start from the BL tests; regression evals add every real failure found later.
- Balanced cases: for each "should act" case there is a "should not act" case (for example T07 and T08).
- Acceptance pass rate = passing in-scope tests ÷ 318. Voice/media tests remain in the denominator and are never counted as passed without evidence.

**Phase 3 is a genuine architecture gate, not permission to begin Slice 0.** The four-request compatibility probe has already passed on 2026-12-13 in the isolated GitHub Actions `muse-eval` environment using synthetic fixtures: text Responses API, strict structured output, strict function-tool call and stateless tool-result replay all passed (4/4). The tested function-tool behavior uses `tool_choice: auto`; forced/named tool selection was not proven. Recorded usage was 1,334 input tokens, 553 output tokens, 404 reasoning tokens and 1,887 total tokens. Monetary cost remains unreported because verified Muse pricing was unavailable. See `PHASE3_MUSE_COMPATIBILITY.md`.

## Revised evaluation and implementation boundaries

1. Repair synthetic tests offline. Grade selection, arguments, state change, evidence for claims and naturalness separately. Collect first-party model responses for small, pre-registered diagnostics only after workflow, reviewer and spending approval. No automatic reuse of earlier funding.
2. After diagnostics, authorize S0 and S1 separately. Test the integrated runtime on isolated PostgreSQL with synthetic conversations. Permit proposal records only in a distinct S1b sandbox. Disable all transactional effects there. The provisional review assesses language, context, reads and proposals.
3. Require explicit permission for isolated S2 and each subsequent slice. Grow regression coverage across real transaction paths. Base final owner acceptance of ADR-001 and ADR-002 on the integrated candidate. A simulator alone cannot establish either decision.

### Proposed contracts for the next engineering review

- **Task updates.** A structured interpretation per turn identifies goal, candidate facts, references, source message and correction or pause. The runtime validates scope and records known, missing or stale facts with task version and provenance. Persist updates even if no tool runs. Reject stale versions, deduplicate messages and invalidate conflicting proposals. Task retention, option lifetime and approval expiry are distinct.
- **Local time.** Preserve hour, minute and period (unspecified, AM, PM or explicit 24-hour), requested date and branch. A domain resolver determines the valid periods from that local schedule before checking inventory. Support before, after, range, nearest, grouped service duration, window cursors and shown options. Return a clarification request when two periods remain possible. Never guess by filling a required clock field.
- **Display and authorization.** Render localized material terms from typed results with every affected appointment, service, device, clinician, time, price and coverage. Record successful dispatch, message ID and fingerprint. Resolve subsequent approval against this display even after a side question if unambiguous. A display or an execution request alone proves no consent. Revalidate facts under lock. A changed material term requires redisplay and new approval.
- **Reply verification.** Bind claims to the correct entity and verified evidence. Require a fresh check for mutable operational facts and a recorded effect for success. Block unsupported statements before dispatch. Synthetic phrase alarms cannot certify this property. Keep independent human grading separate from deterministic checks.

## ADR-001..ADR-012

The owner reviewed all twelve ADRs in principle on 2026-12-12 and explicitly approved this corrected specification on 2026-12-13. ADR-003..ADR-012 are **Accepted**. ADR-001 and ADR-002 remain **Conditional** until their Phase 3 evidence is reviewed and accepted by the owner.

| ADR | Decision (approved) | Owner clarifications built in | Trade-off accepted | Current status |
| --- | --- | --- | --- | --- |
| 001 Single agent | One Muse agent loop with all 18 tools; no router or sub-agents | Phase 3 measures tool selection, argument accuracy, overlapping descriptions, schema complexity and the effect of tool count, with all 18 tools available. If evidence shows a reliability problem, tool boundaries or the tool set change. Sub-agents are not added just to lower the tool count | One prompt covers the whole lifecycle  | Conditional |
| 002 Model gateway | One gateway interface, one implementation: Meta Responses API, `muse-ember-1.1` | Model code is kept apart from business logic. No silent fallback to another model. If Muse is unavailable: no write, no claimed success, reception handoff | A Muse outage means no AI replies  | Conditional |
| 003 Context | Context is rebuilt each turn from trusted persisted data, independently of V2 | Only relevant context is retrieved: recent turns within a token budget, the open tasks, linked entities and outbound messages awaiting a reply, never the whole history by default | More database reads per turn  | Accepted |
| 004 Active tasks | Typed task rows per open goal; a task expires after 7 days without activity | Expiry changes the status to `expired`; the row is never deleted. A returning customer's expired task can be recovered as context. Availability, prices and approvals from it are never reused without fresh validation | Tables and an expiry job to maintain  | Accepted |
| 005 Interpretation | Model-driven understanding of meaning, multiple intents, references, corrections and interrupted conversations | No keyword lists, regex intent routing or fixed scripts as the way to understand intent. Validation and business rules stay in backend services | Quality depends on the model, so evals are the safety net  | Accepted |
| 006 Tool registry | Each tool declared once with schema, risk tier, capability ID and BL IDs | Every tool has an explicit contract: input validation, authorisation requirement and defined failure behaviour, all checked by tests | Up-front structure per tool  | Accepted |
| 007 Authorisation | Tools run as the conversation's workspace and verified patient through the clinic adapter authority. Proposal-gated transactional mutations require an approved, rechecked proposal; independently authorized operational writes use their own tool-specific policy and do not require a booking proposal. Every write rechecks human ownership, with the bounded reception-handoff exception preserving staff ownership. | Automated tests for tenant and clinic isolation, customer identity, appointment ownership, proposal approval where applicable, financial permissions, tool-level authorization, human ownership and blocking unauthorized execution | Staff-only actions never reach the agent  | Accepted |
| 008 Template context | Outbound messages store template, version and linked entity; replies are read against what was sent | A reply that matches the expected template answer is never treated as approval by itself | More outbound metadata  | Accepted |
| 009 Idempotency | Existing lease and duplicate drop; each write has a stable key derived from the inbound message and operation/target (including proposal ID for `execute_proposal`); replies rebuilt from recorded results | Tests prove that duplicate webhooks, retries and repeated tool calls create no duplicate booking, operational task, transaction or outbound message | Some failures end in a handoff instead of a retry  | Accepted |
| 010 Memory and retention | Five separate data classes: conversation history (existing messages), active and resumable tasks, customer information (the clinic's own records), audit and run records, and no long-term agent memory | Long-term agent memory is not built unless a later need is proven and approved. Data minimisation, workspace-scoped access, and the clinic's retention policy apply | No preferences remembered outside clinic records  | Accepted |
| 011 Observability | One run record per turn, traced as: inbound message, context, interpretation, task, capability, tool, domain result, outbound response | Secrets are never logged. Customer text and personal data in records are access-controlled and redacted from application logs | More storage per message  | Accepted |
| 012 Deployment | V3 ships inside tia-api and tia-whatsapp; `AGENT_RUNTIME_MODE=v3` plus a per-clinic allow-list (empty by default) | Disabled V3 never activates V1 or V2. Legacy V1/V2 conversational replies stay blocked at dispatch permanently, even after V3 is enabled (a safeguard first written in PR #366). Owner controls every merge, deploy and clinic activation | V3 code reaches servers before use, so every PR keeps it inert by default  | Accepted |

## Domain gaps and new deterministic modules

Seven pieces of business logic that V3 needs are either missing or live only inside the frozen V2 package. V3 may not import `agent_v2`, so each one becomes a plain domain module under `backend/app/services/` with its own tests. V2 stays frozen and unchanged: logic is extracted, rebuilt or adapted from Business Logic and verified code into the new modules, V2 is never edited to call them, and V3 never imports V2.

| Module | Covers | Today on `main` | Plan |
| --- | --- | --- | --- |
| `doctor_selection` | OD-06, OD-09, OD-12, OD-15 and the I4 contract: eligibility gate, history first, then daily appointment count, then nearest slot, then doctor ID | Only fragments inside V2 (`multi_service_booking.common_doctor_ids`, `active_task_progress`) | New module, built from I4 directly |
| `branch_selection` | OD-18, OD-23, OD-24 and the I5 contract: explicit branch, last real attendance, single active branch, ask otherwise | Only `agent_v2/branch_resolution.py` (single branch) | New module, built from I5 directly |
| `device_resolution` | OD-08, OD-08a, OD-11: per-service device, inheritance, only-compatible auto-pick | V2 helpers and draft PR #349 | New module; #349's domain parts reviewed and reused where they match OD-08 |
| `availability_windows` | OD-25: windows derived from slots, resources, rooms and buffers | `app/agents/availability_presentation.availability_windows_from_slots` mixes logic with Arabic formatting | Rebuild the window maths as a new domain module; the existing file stays as it is; wording comes from the model's reply |
| `visit_planning` | OD-14, OD-22: consecutive multi-doctor plan, all or nothing | V2 only | New module on top of `doctor_selection` and `booking` |
| `visit_groups` | Grouped cancel and reschedule | `agent_v2/grouped_visit_operations.py` | Rebuild in `services/visit_groups.py` as a new module, rebuilt from Business Logic and the verified V2 code; V2 left unchanged |
| Voice transcription | OD-13 voice notes | No implementation on `main` | Required channel-level adapter; provider selection and evaluation remain open. Do not assume native Muse Ember audio input is accurate enough without Arabic synthetic-audio evidence; unsupported non-audio media remains a reception handoff. |

Two existing gaps carried from Phase 1 are also closed here: `campaign_attribution.record_direct_campaign_booking_conversion` is called again after a V3 booking, and the attendance "not found" reply that promises a follow-up is replaced by a real handoff.

The §19 engineering risks get proof tests in the phase that touches them: device policy (R1) and package truth (R2) in slice 2; grouped paid cancellation (R3) and discount reschedule (R4) in slice 3; state continuity (R5) and semantic ownership (R6) in slice 1; production reality (R7) at release; model capability (R8) in Phase 3; capability coverage (R9) through the traceability CSV; action and reply recovery (R10) in slice 2; long tail (R11) across all slices.

## Delivery plan and status

Phases 0 and 1 are done and in production. Phase 2 was completed when the owner explicitly approved this corrected specification on 2026-12-13. Every later step is one pull request; nothing merges or reaches production without the owner's explicit approval, and V3 stays switched off until Phase 6.

1. **Phase 0, investigation.** Done 2026-12-12 ([Phase 0 report](https://claude.ai/artifact/FrhQRUM3bJ6bpFn8seiiUq)).
2. **Phase 1, legacy closure.** Done: PR #367 merged as `f7519855` and deployed to tia-api and tia-whatsapp on 2026-12-12. V1 removed, V2 frozen, no AI replies in production.
3. **Phase 2, architecture.** **Complete and owner-approved on 2026-12-13.** ADR-003..ADR-012 Accepted; ADR-001 and ADR-002 Conditional pending Phase 3 evidence.
4. **Phase 3, model evaluation.** Compatibility passed 4/4. The historical smoke completed ten conversations. Follow the revised evidence stages above.
5. **Phase 4, vertical slices.** Each requires its own PR and explicit authorization. Apply the proposed S1b extension only in isolation before S2.
   1. Slice 0, foundations: `agent_v3` package, model gateway, tool registry, context builder, additive task and run tables, fake-model harness, runtime mode `v3` with a per-workspace allow-list (empty), a channel-level audio-ingress adapter interface with fake direct-audio and transcription-provider test seams (no live provider activation in Slice 0), the permanent legacy-reply dispatch safeguard from PR #366 with four test groups (legacy V1/V2 replies always blocked; valid V3 replies allowed; staff replies unaffected; other legitimate non-agent paths, such as automation templates and the attendance-confirmation reply, not blocked), and the CI checks for import boundaries and BL traceability. Slice 0 is part of Phase 4, not Phase 3. PR #366 remains open until this safeguard is implemented and all four test groups pass.
   2. Slice 1, read-only business-data scope: knowledge, quotes, customer context, appointments, availability with `branch_selection`, `device_resolution` and `availability_windows`, plus `get_request_status`. `handoff_to_reception` is available as a bounded safety/ownership-transfer operation, not a transactional business mutation. `create_support_request` is excluded because it creates a CRM task and moves to Slice 4. Slice 1 has no booking, appointment, package-usage, Pulse, payment/refund or CRM-task writes.
   3. Slice 2, booking: `doctor_selection`, `visit_planning`, `plan_booking`, `execute_proposal`, package coverage, booking notifications, campaign attribution.
   4. Slice 3, appointment management: attendance confirmation, reschedule, service changes, cancellation, `visit_groups` rebuilt as a new domain module (V2 unchanged).
   5. Slice 4, lifecycle: follow-ups, template reply context, complaints and support requests (`create_support_request`), contact preferences and package purchase. Voice transcription is a channel-level foundation capability; unsupported non-audio media continues to reception.
6. **Phase 5, verification.** All 318 in-scope acceptance tests, including the 13 voice/media cases, pass with an executed automated or recorded check. The release report must not mark any voice test complete without evidence from the transcription path. pass^5 bar met, injection red-team run, transcripts reviewed.
7. **Phase 6, release readiness.** Production Muse key deployed and one pilot clinic allow-listed, each only with owner approval.
8. **Phase 7, V2 removal.** Only after V3 succeeds in production and the owner approves.

The live status page is maintained at `docs/agent-v3/STATUS.md` and updated with every PR (number, branch, base and final SHA, files, BL impact, tests run, results, open issues, merge and deploy state). Current PR state and CI are deliberately not duplicated here because they change independently of the architecture; use the live PR pages and `STATUS.md` for the current verification snapshot. PRs #368 and #369 were subsequently merged under separate approvals. #366 closed unmerged after verification in #383.

## Owner decisions (2026-12-12)

The owner settled the listed delivery defaults and the task expiry period on 2026-12-12. These defaults do not override the higher-authority Business Logic v1.7 product contract; OD-13 voice-note support remains in scope.

1. **Voice notes: OD-13 remains in scope.** Incoming WhatsApp voice notes must be transcribed and interpreted through the same V3 conversation, authorization and approval rules as text. Images, video, documents and stickers are handed to reception. No audio path has yet been selected. Evaluate direct Muse Ember 1.1 audio input and Muse Voice Transcribe → Muse Ember with synthetic Egyptian-Arabic/English recordings, clinic vocabulary, critical entities, privacy/retention, latency and total cost. The 13 voice/media acceptance tests are in scope, not deferred. No real audio may be sent to either audio path until its data-handling terms, the GitHub Actions workflow and the spend guard are explicitly approved.
2. **Muse key: a GitHub Actions environment secret, for non-production evaluation only.** Conditions: manual dispatch only, synthetic data only, no production customer data, no WhatsApp messages, no production appointments or financial transactions, no key in logs or artifacts, and least-privilege permissions. The owner has approved evaluating native Muse Ember audio input alongside Muse Voice Transcribe → Muse Ember. The environment protection, workflow and spend guard must still be verified before any live provider request. A small pilot runs first and its actual cost and results are reported. Another model is never substituted silently.
3. **Runtime off: inbound conversations go to reception** through the existing handoff, with no automatic holding message. Before implementing it, reception's ability to see and manage these conversations is verified. It ships as a small separate PR that needs owner approval.
4. **#365 and #366 closed unmerged.** The permanent dispatch safeguard was rebuilt in #383. All four required test groups were verified before closing #366 and retaining its branch.
5. **Active task expiry: 7 days, as designed.** Expiry never deletes. History stays recoverable, and stale facts are revalidated before use.

Also decided on 2026-12-12: every PR uses its own `claude/v3-<topic>` branch. V2 stays frozen and unchanged. The benchmark workflow is a separate PR, merged only with the owner's explicit approval. Every merge needs the owner's approval, and nothing is deployed to production without explicit authorization.
