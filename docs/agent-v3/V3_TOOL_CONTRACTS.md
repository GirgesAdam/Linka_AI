# Linka Agent V3 — active 13-tool contract

**Status:** WP-13 implementation candidate committed on `feat/v3-wp13-13-tool-runtime-2026-12-14`; CI/review pending.  
**Authority:** `OWNER_SCOPE_AMENDMENT_2026-12-14.md` and `BL_AMENDMENTS.md`.  
**Runtime model:** one reasoning loop on DeepSeek V4.1 Flash through OpenRouter (BL-A35). Voice Path B is a transcription, then the same loop.

## 1. Implemented tool surface

The active `V3_TOOL_CONTRACTS.json`, production schema loader, model gateway and registry now agree on exactly these 13 tools:

| Group | Tool | Purpose and authority |
|---|---|---|
| Read | `get_customer_context` | Verified current-customer context, upcoming appointments, package summary and open reception/support requests. |
| Read | `search_clinic_knowledge` | Approved active clinic catalog and customer-visible content. |
| Read | `quote_services` | Verified per-service standalone price and date-specific owned-package coverage. Covered price is null. |
| Read | `find_availability` | Verified exact slot/windows only; customer-facing prices are deliberately omitted. |
| Read | `list_appointments` | Current customer's appointments; only attendance confirmation may be offered. |
| Read | `get_package_status` | Customer-owned packages and explicitly requested offers/Pulse/refund estimates; read-only. |
| Read | `get_request_status` | Current customer's handoff/support-task status without private staff notes. |
| Plan | `plan_booking` | Prepare a new booking proposal; no billing choice or package/Pulse mutation. |
| Proposal-gated write | `execute_proposal` | Exact displayed and approved new booking; appointment/service rows only. |
| Independent write | `confirm_attendance` | Explicit customer confirmation of own eligible appointment. |
| Independent write | `create_support_request` | Deduplicated, staff-owned non-medical CRM task. |
| Independent write | `record_contact_preference` | Explicit marketing consent only; never WhatsApp channel opt-in. |
| Safety | `handoff_to_reception` | Transfer unsupported, lifecycle, billing and uncertain cases to reception. |

Removed from the model-facing surface: `plan_reschedule`, `plan_service_change`, `plan_cancellation`, `plan_package_purchase`, and `schedule_follow_up`. Staff/admin operations remain separate; removing an Agent tool does not delete staff capabilities.

## 2. Booking price and package rules

- `find_availability` also takes a start and an end hour together, as `kind=between` with two typed clocks. It returns the free starts from the first to the second, both included (BL-A33). An end at midnight is the end of that day. When the end is not after the start in any reading, such as 5 PM to 1 PM, nothing is searched and the result is `needs_clarification` with `range_ends_before_it_starts`, never "nothing free". `quote_services` and `plan_booking` take one hour only.
- The description of `requested_time` in `find_availability` says that one number right after a weekday is the hour, unless it has a month, starts a range or counts something (run 53043582943). The schema is the same.
- `quote_services` receives an exact local `requested_date`/`requested_time` when known. If not known, pass null (every field is required for strict function calling); coverage remains unknown until date/time can be checked. The time may also be the typed clock that `find_availability` and `plan_booking` take. With an unspecified period nothing is quoted and the tool asks for the exact time.
- If an owned package is verified as active, compatible with the service/device/date and has a remaining session, `package_coverage=covered` and `price_minor=null`. The Agent must not reveal the standalone session price. It tells the customer reception will deduct/apply the session from the package at the visit.
- If the service is not covered, show only the verified standalone price. `has_active_package_offer` is a boolean; offer prices are retrieved with `get_package_status` only after the customer asks.
- If coverage is unknown, never claim or deny that the service is covered. Show a verified standalone price when available. `customer_has_package` says whether the customer has an active package with a remaining session for that service. Explain that reception must verify package eligibility only when it is true or the customer asked (BL-A16).
- **BL-A13 (15 Dec 2026):** with no `device_ref`, `quote_services` and `find_availability` prefer the one device the customer's eligible package is tied to. If the customer declines it, call them with `package_device_declined: true`: that device is left out, `quote_services` returns the other devices with their verified prices (render with the `device_options` claim), and `find_availability` offers the others or picks the only remaining one. The decline is stored on the booking task so planning never falls back to the package device. `plan_booking` may leave the device out or name the one that the quote returned.
- `find_availability` strips all nested `price_minor` fields. Price/coverage claims must come from `quote_services` or the approved booking proposal renderer.
- The model has no `coverage_choice` or `package_ref` input. It cannot choose standard/package/Pulse billing.
- `get_package_status` is read-only. Package assignment, session reservation/consumption, Pulse assignment/consumption, purchases, payments, refunds and settlement remain reception-owned.
- Refund estimates are explicitly estimates. If package history is incomplete or there are unresolved vault payments, the tool returns `requires_human_review` and null amounts.

- Offer prices, Pulse balances and appointment dates reach the customer through three claims: `package_offers`, `pulse_balances` and `appointments`. Each one renders the whole list that the tool returned. More than ten items are refused, never cut. A number typed by the model is refused, as before.
- Pulse balances are not stated when another system owns payments. `list_appointments` hands off when another system owns appointments, because the reply can now state its dates.
- BL-A17 adds four claims. `packages` states the sessions left and the last day of the customer's packages, and never a payment. `duration` states the session length from `quote_services`. `branch_info` and `branch_hours` state the saved address, phone and weekly hours from `search_clinic_knowledge` with topic `branches` or `hours`. The query is then the exact branch name, or `all`. More branches than the limit return `branch_required`, never a cut list.
- `search_clinic_knowledge` with topic `doctors` finds a doctor by name, or every doctor who takes bookings for the named service (KN-09). The exact service name wins over a longer one. A list that the limit cut says so. It says nothing about free time.
- `search_clinic_knowledge` finds the text of a service only by the exact service name. A search that finds no text says so, and names the services that have their own. When it named a service without a text, only the longer names of that service are listed.
- When `confirm_attendance` succeeds in the same turn, the `appointments` claim shows for each coming visit whether it is confirmed.
- What is left to pay on a package is still never stated. It goes to reception.

- The model context carries `catalog`: active names with their references, for this clinic only. It shows no name when another system owns the catalog. `clinic_text_to_search` names the services that have their own text and says whether there is a general one. It is absent when the clinic wrote nothing. Names that do not fit are left out whole, and it says so. An unknown reference in a read or a plan returns `not_found` with `reference_not_found`.

## 3. Booking execution boundary

- `plan_booking` accepts up to five services (WP-MULTI-SERVICE, BL-A05/BL-A06/BL-A12). Several services become **one Appointment** with **one doctor** eligible (branch + every service) and available at the exact start. A customer-named doctor is used only when eligible for every service; otherwise the result is `needs_clarification` (`named_doctor_not_eligible_for_all_services`) and no other doctor is substituted. With no named doctor the backend takes the first common doctor in stable doctor-id order (the same tie break as availability); no history or workload ranking.
- `find_availability` with a named doctor who takes no bookings for the service returns `not_available` with `named_doctor_does_not_do_service`, or `named_doctor_only_at_other_branch` with the branch names. Neither is a busy hour, so the reply offers no other time with that doctor there.
- The longest service (effective duration; customer order on ties, MS-12) is the Appointment service and sets the visit time; every other service becomes an additional service line on the same Appointment. The customer never sees a primary/additional label (MS-01).
- BL-A15 applies OD-08, OD-08a and BL-A13 independently per service. Only the longest effective service and its device determine scheduling occupancy. The proposal binds each item’s device and effective duration. Appointment reads retain service_name and include services with each service_name and device_name.
- Fail-closed results before any write: `no_common_doctor` and `multi_service_cross_category` return `handoff_required`, so the runtime hands the complete request to reception. `multi_service_slot_unavailable` means common doctors exist but none is free at that start. No partial, split or consecutive Agent bookings are created.
- Multi-service proposal terms bind the full ordered service list, the common doctor, the device, branch, date/time, duration and each service's price and coverage. Execution revalidates all of them and writes the Appointment and its lines inside one savepoint; any failure rolls back every row.
- Proposal creation persists proposal metadata only; it does not reserve a slot or mutate appointment, package, Pulse or financial records.
- `execute_proposal` requires the exact displayed proposal and its trusted same-conversation confirmation button event (dispatched by the isolated runtime independently of model output, invalid after any intervening customer message), then revalidates patient/conversation ownership, slot, service, doctor, device, branch, time, price and package coverage.
- Execution creates the appointment/service record only. It does not pass a package ID, consume Pulse, create package usage, buy a package, record a payment, issue a refund, settle an account or change the billing context.
- The canonical appointment creation service retains its existing default `standard` billing context when no package/Pulse is supplied. This is not a model choice or a payment record. Reception must apply the actual package/billing treatment at the visit.
- A stale package-coverage result invalidates the proposal and requires refreshed terms and fresh approval.

## 4. Other customer operations

- Appointment lookup exposes only the backend-computed `confirm_attendance` action. Reschedule, cancellation and changes to an existing appointment's services/doctor/device go to reception.
- Attendance confirmation requires the current inbound customer message and the existing confirmation window.
- Support requests create deduplicated `general` CRM tasks with human execution ownership. A complaint is recorded there and the booking goes on (BL-A18). A complaint, and a medical handoff, have high priority, which the code sets. Medical questions/concerns go to reception.
- `handoff_to_reception` has `answers` (RD-09): facts that a tool of this turn returned and the same message asked for. The backend renders them above the fixed handoff line. An answer that was not verified is dropped, and never refuses the handoff. `clinic_info` is dropped beside a medical handoff. Free times are not in the list, because the Agent answers nobody after a handoff.
- `get_customer_context` returns `last_requested_branch`, the branch of the newest booking request in this conversation. It is not a visit. The Agent only asks about it by name (OD-18, OD-23).
- `get_request_status` returns status and customer-safe summaries only.
- `record_contact_preference` changes `marketing_consent` only and records its source message; it never touches `whatsapp_opt_in`.
- There is no Agent proactive-follow-up tool. Approved appointment reminders/confirmations remain template-owned.
- Task updates pause other open execution tasks and supersede their unapproved proposals so one active execution task remains per conversation.

## 5. Authorization and compatibility

- The contract contains exactly 13 unique names; the schema loader rejects any other inventory.
- The model gateway exposes those 13 tools. Beside them the request offers `reply_to_customer`, the form of the reply itself (BL-A35). It is no clinic tool and no part of this contract. `pilot_authorization` approves all 13 for the integrated text pilot only (owner decision, 22 December 2026; the model since 30 December is DeepSeek, BL-A35). The gateway still refuses every request outside the protected workflow. Voice Transcribe is not authorized.
- `wp4_integrated_pilot_24.json` is a historical 8-tool file that no code reads. The runner, graders and offline replay use `wp4_scope_reset_pilot_24.json`.
- A live run needs `pilot_authorization` for all 13 names, `live_api_authorized: true` and a voice choice in the manifest. These are committed. It also needs a dispatch of the protected workflow by the owner and an explicit spend ceiling. The gateway writes null for a nullable argument that the model omits, as the contract text allows. It also reads an object or a list that arrives as JSON text, then validates it like any other value. A missing required value or an unknown property is refused. To withdraw the approval, set the status back to `pending_owner_authorization` and empty the list.
- `acceptance_runner` in the JSON still reads `pending_wp_acceptance`. The historical ten-case smoke script read it. That script is gone since BL-A35, and no code reads it now.
- WP-RECEPTION-PACKAGE, WP-MULTI-SERVICE and WP-VOICE remain separate implementation packages. No production data, WhatsApp send, deployment or clinic activation is permitted.
