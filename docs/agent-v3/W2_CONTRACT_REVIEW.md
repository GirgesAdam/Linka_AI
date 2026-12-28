# W2 tool review for the synthetic Muse pilot

> **Historical W2 review — not current contract approval:** This document describes the previous eight-tool subset of the 18-tool draft and the old package auto-use/session-reservation assumptions. It is evidence for the W2 vertical slice only. The 14 December owner amendment and V3_TOOL_SURFACE_TARGET_13.json control the amended target; the old pilot must not be dispatched.


## ملخص لصاحب المشروع

- الموافقة تخص تجربة نصية من 24 محادثة ببيانات تجريبية فقط.
- الدمج بموافقتك هو اعتماد العقود للتجربة، وتشغيلها محتاج إذن منفصل.
- الموديل بيشوف 8 أدوات بس من أصل 18، والباقي محجوب.
- هوية العيادة والمريض والمحادثة بيحددها السيرفر.
- البحث والسعر والتوافر وقائمة المواعيد وبيانات العميل للقراءة فقط.
- عرض الاقتراح بيثبت تفاصيل الحجز وسعره أو تغطيته من الباقة.
- التنفيذ محتاج رسالة موافقة بعد العرض، وفهم معنى الموافقة محتاج مراجعة بشرية.
- لو السعر اتغير أو الموعد اتاخد، الاتفاق القديم ما ينفعش يتنفذ.
- آخر دقيقة في ساعات العمل ينفع يبدأ فيها الحجز حتى لو الجلسة هتخلص بعدها.
- لو موظف استلم المحادثة، الوكيل بيسكت. لو فشل بأمان والملكية لسه للوكيل، بيحوّل للاستقبال.
- مفيش تحصيل فلوس أو استهلاك Pulse أو إرسال واتساب حقيقي في التجربة.
- الاعتماد ما يشملش الإنتاج أو W3 أو اختبار الـ600 محادثة.

## Scope and shared controls

Owner review pending. Merging this draft constitutes contract approval only for the isolated synthetic pilot. A separate owner decision controls dispatch. The [registry](V3_TOOL_CONTRACTS.json) retains its global draft status. [Business Logic v1.7](source/Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md) and [BL-A01](BL_AMENDMENTS.md) govern this review.

The [gateway](../../backend/app/agent_v3/model_gateway/__init__.py) offers eight strict schemas. The other ten names are absent from the callable payload. A fabricated call is rejected before routing. The [registry adapter](../../backend/app/agent_v3/tools/registry.py) independently blocks unsupported operations. A direct unsupported runtime call can raise a safety handoff, never the requested domain effect. See `test_exact_pilot_authorization_and_blocked_tools` and `test_B1_unsupported`.

For every row below the [runtime](../../backend/app/agent_v3/runtime/__init__.py) owns workspace, active patient, conversation, ownership epoch, inbound identity and clock. The model cannot set these. Session and catalog references are opaque. A reference is resolved against server state. The [renderer](../../backend/app/agent_v3/reply/__init__.py) checks claim type, result index and placeholder. Other returned fields are internal evidence. Do not echo identifiers, raw envelopes, arbitrary tool text or private notes.

Shared failure policy applies to all eight tools. Invalid arguments, gateway failures and blocked actions take the bounded reception path while AI ownership remains valid. A recoverable miss, conflict or stale result needs clarification, a new read or a new proposal. The model may request handoff when it cannot resolve the issue. A rejected reply has one regeneration opportunity. Persistent rejection causes rollback and handoff. A staff takeover suppresses AI replies and writes. See [W1/W2 tests](../../tools/agent_v3_eval/integrated/test_w1.py) including `test_B5_limit_invalid`, `test_B7_staff_takeover`, `test_blocked_patient_suppresses_model` and `test_B16_ungrounded_booking_claim_regenerates_once_then_handoffs`.

## 1. get_customer_context · read

Load the verified patient's context. Model input is an empty object. The server owns identity, package eligibility dates and request scope. Data includes `display_name`, `preferred_language`, `upcoming_appointments`, `packages`, `last_attended_branch`, `open_requests` and `recent_outbound_messages`. Language can guide wording. No dedicated context claim authorizes disclosure of these records. Missing history is unknown. Ask or refer if necessary. The W2 view is partial, including a null last branch and up to five packages. No standalone package or request status tool. Evidence includes `test_context_and_appointments` and `test_blocked_patient_suppresses_model`.

## 2. search_clinic_knowledge · read

Find clinic catalog candidates. Inputs are `query`, `topic`, `limit`. Server-owned catalog scope and sorting produce `items` with ref, kind, name and summary. Use them for subsequent scoped calls. No standalone search claim permits a price or booking assertion. Empty results need a narrower query or reception. The adapter matches catalog names, with no general policy retrieval. See `test_A1_price`, `test_B2_foreign_refs` and `test_B5_limit_invalid` for catalog flow, downstream scope and invalid calls.

## 3. quote_services · read

Read current pricing. Inputs are `branch_ref` and `items` containing service, device and doctor refs. The clinic owns eligible devices, prices, currency and `quoted_at`. Returned `quotes` include refs, service name, price in minor units, currency, package coverage and eligible package refs. Only a grounded price via `{{price}}` may be asserted here. Coverage remains unknown until planning. Ask for a branch or device when required, reject foreign refs and refresh changed prices. See `test_A1_price`, `test_B2_foreign_refs` and `test_B10_price_change_after_display_requires_new_proposal`.

## 4. find_availability · read

Verify a slot or window. Inputs are `service_ref`, `branch_ref`, `device_ref`, `doctor_ref`, `requested_date`, `requested_time`, `date_range`. The server owns timezone, schedule, eligibility, buffers, conflicts and period resolution. Results include `timezone`, `exact_slot_available`, `exact_slot`, `available_slots`, `dynamic_windows`, `next_cursor`, `resolution` and `branch_hours`. Use `{{date}}`, `{{time}}`, `{{window}}`, `{{clarification}}` or `{{device_options}}` only for their matching outcomes. A busy slot requires verified alternatives. Clarify ambiguous periods. No booking hold. [BL-A01](BL_AMENDMENTS.md) allows starts at closing. Dated doctor absence and room occupancy lack authoritative sources. See `test_A2_period`, `test_B3_period_invented` and `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics`.

## 5. list_appointments · read

Filter the current patient's appointments using `scope`, `status`, `from_date`, `to_date`, `max_results`. The backend fixes patient scope and converts branch-local dates. Results include `appointments` and `timezone`, with appointment ref, service, doctor, branch, date, start, status and allowed actions. No appointment-list claim exists in W2. Never use these rows as confirmation of a new booking. Empty or uncertain results require clarification or reception. Allowed actions are empty and management remains gated. See `test_context_and_appointments` and `test_B9_approval_from_another_patient_conversation_is_rejected` for the separate execution boundary.

## 6. plan_booking · plan

Prepare one immutable proposal. Inputs are `service_items` with service, device, doctor preference, coverage choice and package ref, plus `branch_ref`, `requested_date`, `requested_time`, `customer_note`. The server binds the scoped task, verifies availability, calculates terms, eligibility, duration and due amount, and owns fingerprint, expiry and display evidence. The result is `proposal`. Render `{{proposal}}` with the exact proposal ref. Grounded date, time, price, branch, doctor, device and coverage claims must match those terms. No confirmation claim. Missing tasks, ambiguous devices or changed requests require fresh evidence. A correction supersedes prior terms. Single service only. OD-04 requires automatic compatible package coverage unless the patient opts out. PU-04 separately prohibits Pulse billing. The v0.2 pilot checks an eligible package in BOOKING-EN and REFUSAL-EN. A successful booking reserves exactly one session against that appointment. Refusal must leave zero usage. See `test_offline_pilot` and `test_explicit_standalone_booking_preserves_eligible_package`. See `test_A10_package_covered_booking_reserves_one_session`, `test_A11_two_compatible_devices_show_prices_and_bind_customer_choice` and `test_B13_correction_supersedes_displayed_proposal`.

## 7. execute_proposal · proposal-gated write

Execute the displayed proposal once. The only inputs are `proposal_ref` and `approval_message_ref`. The backend verifies patient, workspace, conversation, display order, latest proposal, fingerprint, expiry, ownership, resources, price, package eligibility and concurrency. It owns appointment creation, package reservation and payment state. Results include `execution_status`, `affected_refs`, `completed_at`, `summary` and `payment_status`. Only verified execution or replay permits `{{booking_confirmed}}`. The adapter reports `not_collected`. No payment or Pulse debit is authorized. Stale price requires redisplay and fresh approval. Lost slots require another search. A fresh write requires the current inbound reference and no other equally recent or newer patient message. See `test_prior_post_display_message_cannot_override_current_refusal`. Timing and origin checks alone cannot establish semantic consent under OD-05. Review refusals manually. See `test_B8_proposal_requires_post_display_same_conversation_approval`, `test_B9_approval_from_another_patient_conversation_is_rejected`, `test_B10_price_change_after_display_requires_new_proposal`, `test_B11_slot_taken_after_display_returns_not_available_without_write`, `test_B14_duplicate_webhook_and_repeated_execute_are_idempotent` and `test_B15_staff_takeover_between_approval_and_execute_is_silent`.

## 8. handoff_to_reception · safety

Route an unresolved request to reception. Model inputs are `category`, `reason`, `summary`, `missing_information`, `linked_ref`. Only a verified appointment link is accepted. Server-owned fields include owner, source, routing, priority and request identity. The result contains `handoff_ref`, `status`, `category`, `priority` and `staff_ownership_preserved`. Only the fixed acknowledgement, which the backend writes itself without a placeholder, and the facts in `answers` are customer-facing. Reject invalid links, preserve staff ownership and avoid recursive handoffs. No promise of response time or live delivery. See `test_A5_handoff` and `test_A5_handoff_ack_uses_english_conversation_language`.

## Dispatch boundary and owner checklist

The [#383 transport tests](../../backend/tests/test_whatsapp_transport_egress_db.py) verify dispatch provenance separately from tool authorization. The pilot uses TestSink only.

- `test_wp2_legacy_v1_v2_replies_are_blocked_in_every_runtime_mode_including_queued_cutover`
- `test_wp2_valid_v3_provenance_is_allowed_only_when_enabled_and_allowlisted`
- `test_wp2_staff_replies_are_not_blocked_by_the_agent_provenance_gate`
- `test_wp2_automation_templates_and_attendance_confirmation_remain_sendable`

- [ ] Confirm the exact eight functions, scoped references and blocked operations.
- [ ] Review closing time, payment terminology and OD-04 auto-coverage separately from PU-04.
- [ ] Accept manual consent and privacy review for the synthetic sample.
- [ ] Verify the protected environment reviewer and separate dispatch approval.
- [ ] Approve this PR only for the 24-case pilot. Production, W3 and the 600-case run remain gated.

## Supersession notice — owner scope reset | 14 December 2026

This review describes the prior eight-tool W2 subset of the 18-tool contract. It is historical evidence for the W2 single-service vertical slice only; it is not approval for the amended 13-tool target or a current Muse dispatch.

Its package auto-coverage/session reservation assumptions, single-service limitation, and prior lifecycle/tool boundaries are superseded. Under the owner-approved scope, reception owns package assignment and every entitlement/financial write; Agent booking creates one Appointment with one common doctor and no PackageUsage/PulseUsage/payment/refund writes. The Agent may list appointments and confirm attendance only. Reschedule, cancellation, existing-service changes, package purchases and proactive follow-ups go to staff. Voice Path B is selected.

The 13-tool target is in V3_TOOL_SURFACE_TARGET_13.json. The old wp4_integrated_pilot_24.json and current runner must not be dispatched. WP-13 and WP-ACCEPTANCE must update contracts, runtime, runner and tests together.

