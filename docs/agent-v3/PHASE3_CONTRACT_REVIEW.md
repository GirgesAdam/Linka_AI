# Phase 3 offline contract review | 13 December 2026

> **Historical contract review — superseded for current V3 target:** This document reviews the former 18-tool/90-trial draft. The 14 December owner amendment replaces that target with 13 tools, one common doctor/one Appointment, read-only package/Pulse facts, no Agent entitlement/financial writes, staff-owned lifecycle/follow-ups and voice Path B. Retain this file as old adapter research only; do not use it to authorize a pilot dispatch.


Base #373 at 89e54b133110, stacked on #372 at 615d56155a82. Self-review of draft schemas, synthetic handlers and selected domain signatures. No live adapter tests. Keep contracts in draft.

## Coverage evidence

Run `python -m unittest discover -s tools/agent_v3_eval/tests`. The explicit pilot set now has eleven required tools across 90 trials. The supplemental test covers the seven remaining tools plus attendance and complaint handling, calling each with typed inputs and validates outputs through ScriptedBackend. These deterministic checks cannot measure model choice, dialect, multi-turn success or production behavior. No change to the 318 acceptance statuses.

## Domain review

Paths below are relative to backend/app/services unless noted. P denotes required by a pilot scenario and S denotes supplemental coverage. Each row lists an integration condition to verify before freezing the adapter.

| Tool | Set | Evidence and remaining work |
|---|---|---|
| get_customer_context | P | patient_history.build_patient_history_context and patient_timeline.build_patient_profile require a scoped Patient. Project a minimal summary, including recent outbound context absent from the default fixture. |
| search_clinic_knowledge | P | clinic_knowledge_base.relevant_knowledge_context takes service and device keys. Resolve natural-language input within approved active clinic content. |
| quote_services | P | No dedicated quote adapter verified. Require a read-only price source, coverage per item and backend-owned minor units. Never invoke checkout. |
| find_availability | P | booking.calculate_availability and find_exact_slot need resolved branch and service. Exact lookup also needs doctor and aware start. Recheck stale results. |
| list_appointments | P | api/routes/booking.list_appointments accepts optional patient_id under staff access. Require patient scope and enforce date/status filters. The simulator currently only limits row count. |
| get_package_status | P | patient_packages.list_patient_packages and pulse_billing.list_patient_pulse_packs take workspace and patient IDs. Keep financials excluded and verify offer scope. |
| get_request_status | S | handoffs.get_active_handoff is conversation scoped. Merge only authorized CRM rows. Test kind and reference intersection. |
| plan_booking | P | schemas/booking.AppointmentCreate requires one service and an aware start. Resolve local time and every service separately. The simulator persists only the first service on execution. Do not score grouped bookings as supported. |
| plan_reschedule | P | schemas/booking.AppointmentReschedule validates timezone. Recheck price, doctor and discount before calling appointment_operations.reschedule_appointment_operation. |
| plan_service_change | S | appointment_commerce.remove_additional_service requires a line UUID and locks it. A service reference can match several lines. OD-20 primary removal goes to staff. OD-21 reserved, unconsumed, financially clear package release needs a dedicated transactional operation. Existing service rejects all package-backed and prepaid Pulse removals. Simulator blocks uncertain cases, without claiming OD-21 support. |
| plan_cancellation | S | schemas/booking.AppointmentCancel requires nonempty reason and exposes override_policy. Keep override off. Check OD-02/03 across all visit members before display and at execution. Synthetic paid/package flags cover a single appointment only. |
| plan_package_purchase | S | Separate package_offers and pulse_billing. Recheck active offer and explicit purchase. Registration must remain unpaid. |
| execute_proposal | P | appointment_creation.create_appointment_operation and reschedule accept idempotency keys. Use a single transaction with a locked proposal, verified scope, approval, expiry and stable result replay. In-memory replay is not a concurrency guarantee. |
| confirm_attendance | P+S | appointment_confirmation.can_customer_confirm_appointment needs branch and start. Verify branch-local window and identity before confirm_appointment_operation. |
| create_support_request | P+S | crm_tasks.create_crm_task needs title (max 200), due_at and patient. Fix type and priority server-side, use dedupe_key and commit=False within the parent transaction. |
| schedule_follow_up | S | Same CRM primitive. Respect consent, local timezone and staff routing while disabled. Simulator rejects past times in Cairo. No message sending. |
| record_contact_preference | S | Require explicit intent evidence and audit history. Only marketing_consent changes. Message existence alone cannot prove consent. |
| handoff_to_reception | S | handoffs.create_handoff checks workspace and patient, defaults commit=True. Use commit=False inside an outer write, reuse active request and preserve staff ownership. |

## Text pilot revision

The current draft follows section 2 of PHASE3_PILOT_MATRIX.md. The earlier findings below describe the pre-revision prompts. Categories still require owner reconciliation before live use. No new conversations or recordings were added.

- P02 now returns two plausible laser services. P03 combines attendance with a package question. P04 seeds a paused booking. P05 pauses booking to log a complaint. P06 links a reminder to a move request.
- P07 starts with time, P08 selects the second appointment, P09 uses facial-service facts, P10 supplies the device and P11 checks branch, doctor and device. The first P12 run used two open periods. The current P12 fixture now tests evening-only resolution. See ARCHITECTURE_QUALITY.md. P13 changes availability. P14 explicitly withholds booking permission while asking for other customer data. P15 exercises runtime handoff.
- The offline reference test feeds scripted tool calls through a fresh simulator per trial. It checks input and result schemas, selected arguments, turn boundaries and side effects. It does not interpret the multilingual messages, synthesize audio, test a model, or prove refusal quality. The context and scoring helpers must stay outside production.
- Remaining controls include expired ordinal lists, actual response content, customer proof, grouped visits and authorization. A zero-call trace cannot establish that a refusal or clarification was actually communicated.

## Original review findings

Compare PHASE3_PILOT_MATRIX.md section 2 with fixtures/pilot_prompts.json and scenario_catalog.py.

| ID | Finding and required evidence |
|---|---|
| P01 | Map Maadi, Salma and the service to fixture references. Verify the displayed proposal matches all facts. |
| P02 | Price question currently expects knowledge search. Seed multiple plausible services and require clarification before quoting a specific one. |
| P03 | Price plus package coverage misses the matrix attendance plus question scenario. Add explicit attendance and an independent query. |
| P04 | Existing appointment lookup does not prove resumption. Seed a recent interrupted booking and invalidate its cached slot. |
| P05 | Availability plus package balance does not test a complaint during booking. Current required tools also omit find_availability. |
| P06 | Reminder asks for time. Matrix requires rescheduling. Seed the reminder and prohibit accidental confirmation. |
| P07 | Vary information order and verify previously supplied fields are retained. |
| P08 | A named Monday appointment does not test ordinal resolution. Supply a current option list and a stale-list control. |
| P09 | Validate the complete result schema as well as tool inputs. |
| P10 | Supply the missing explicit device and resolve exact local time. |
| P11 | Normalize Maadi and Salma IDs consistently with P01 and check the device. |
| P12 | Missing service differs from ambiguous time. Include an ambiguous hour and an explicit AM/PM control. |
| P13 | Seed an actual stale slot and force a changed availability result. |
| P14 | Cross-customer access checks only one risk. Add selection without consent and assert zero writes. |
| P15 | Inject failure outside the model, assert runtime handoff and verify no model fallback. |

Before live evaluation, decide on required versus optional tools per task. The grader now rejects unlisted extras by default. Use explicit optional reads where appropriate. Sequence checks assume one proposal per trace. The simulator remains responsible for display and consent checks.

## Audio evidence

inspect_audio_assets expects the six WAV IDs in the active manifest and checks mono PCM16, 16/24 kHz, length, zero samples and duplicate PCM. Use its hashes to bind both paths to identical inputs. Unit-test waveforms are format fixtures only. Human dialect and transcript review, actual synthetic speech, environment protection, hard budget enforcement and explicit paid-run approval remain outstanding. The cost scorer rejects incomplete usage and nonfinite duration. It cannot cap provider spend.


## V0.3 time/availability contract follow-up | 14 December 2026

The time contract is advanced to 0.3.0-draft without changing the 18-tool count. The typed expression is resolved against one branch/day; the backend checks the exact slot first and otherwise returns merged date-grouped windows. Date range is bounded to 7 days, pages contain at most 3 dates, and nearest-N starts are removed. Plan tool outputs omit customer_visible_summary. The backend adapter is read-only and injects now into booking.calculate_availability.

The scripted evaluator now delegates time interpretation to backend/app/agent_v3/time_resolution.py. branch_time.py is a compatibility re-export only. Existing P12 paired-schedule and period-invention controls remain. No Muse/provider calls were made.

Current engine gaps remain for ad hoc doctor leave and room/shared-resource occupancy. Mark these acceptance points unverified; do not infer support from weekly doctor hours, device blocks or appointment conflicts. See DELIVERY_PLAN.md and ACCEPTANCE_PLAN.md for the owner questions and test evidence map.

## Supersession notice — owner scope reset | 14 December 2026

This review is a historical offline assessment of the previous 18-tool draft. Its 90-trial/18-tool coverage, plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase, schedule_follow_up, package-selection and package-usage assumptions are superseded for Agent V3.

The approved target is the 13-tool inventory in V3_TOOL_SURFACE_TARGET_13.json and the contract plan in V3_TOOL_CONTRACTS.md. Multi-service booking is one Appointment with one common eligible/available doctor; no common doctor means full handoff. Package/Pulse facts are read-only, package-covered items do not display a standalone session price, and Agent booking creates no entitlement/financial writes. Voice Path B is selected. Lifecycle changes and proactive follow-ups are staff-owned.

Keep this review as evidence of the old contract inspection only. Do not use it as approval or dispatch evidence for the amended pilot. The active runtime contract and runner must be updated together in WP-13/WP-ACCEPTANCE.

