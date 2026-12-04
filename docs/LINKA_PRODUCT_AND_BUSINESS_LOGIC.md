# Linka Product and Business Logic

**Purpose:** Maintained product reference for the Linka team and its specialist agents.  
**Repository:** GirgesAdam/Linka_AI  
**Snapshot reviewed:** PR #344 branch based on main d789e580, 2026-12-04.  
**Important:** This document records repository-backed contracts and explicit owner decisions. It does not certify live Production configuration or database state.

## 1. Product definition

Linka is an AI-native operating platform for aesthetic/cosmetic clinics. It connects patient conversations to reception, booking, doctors, patients/CRM, services, packages, payments, finance, inventory, automation, integrations and analytics.

The product must feel like one coherent clinic workspace rather than a collection of disconnected tools. The most important quality is that a staff member can complete real work correctly and confidently with minimal friction.

Primary architecture boundary:

**AI interprets. Domain services validate. PostgreSQL records the truth.**

The AI layer interprets natural language and produces constrained structured intent. Deterministic backend services own authorization, availability, pricing, patient identity, booking/payment/package writes, inventory conversion and analytics. Do not replace semantic interpretation with keyword/regex routing, and do not let an LLM invent transactional facts.

Repository overview: README.md and docs/ARCHITECTURE.md.

## 2. Workspace, tenant and authorization model

- A workspace is the tenant boundary. Tenant-owned entities and queries must be scoped by workspace_id.
- Users act through an active workspace membership. Cross-workspace IDs must not disclose or mutate another tenant's records.
- The current membership role model contains only admin and member; do not invent a manager role.
- Member access is controlled through the existing section permissions, currently clinic_operations and administration. Admin has the existing administrative bypass. Use the existing dependency/service guards rather than inventing new permission systems.
- Keep public/customer-facing reads separate from administrative knowledge/configuration access.
- Appointment and patient lookup endpoints intentionally return limited, workspace-scoped fields. Do not widen their data projection without a clear need and authorization review.

Sources: backend/app/models/workspace_member.py, backend/app/api/dependencies/section_access.py, docs/MEMBER_ROLES_APPOINTMENT_LOOKUP_ATTESTATION_20261111.md.

## 3. Clinic configuration, branches and time

The domain model supports workspaces, branches, services, doctors, doctor/service relationships, working hours, booking settings, availability blocks and laser devices.

- Availability is calculated from the clinic's actual state: active branch opening hours, doctor working hours/visiting windows, doctor-service compatibility, service duration and configured buffers, existing appointments, booking notice/horizon settings, availability blocks and required physical-device availability.
- Branch timezone takes precedence, then workspace timezone, then Africa/Cairo as the final booking fallback.
- Never infer a bookable slot from a doctor's general working hours. A doctor working at a time does not prove the service/device slot is bookable.
- A doctor supporting a service does not prove the doctor has an available slot. Do not rank or recommend a "best" doctor unless the product has verified ranking data and policy.
- The README describes the V1 customer experience as intentionally single-location while backend models retain branch references. Inspect the actual surface before claiming that every customer journey supports branch selection.

Sources: backend/app/services/booking.py, backend/app/models/branch.py, backend/app/models/doctor_service.py, docs/AGENT_AVAILABILITY_CONTRACT_MIGRATION_20260928.md, docs/AGENT_DOCTOR_PROVIDER_CONTRACT_AUDIT_20260928.md.

## 4. Patient identity and CRM

- One canonical patient record is shared by appointments, conversations, CRM, payments, packages and imports.
- Identity resolution must be conservative. Strong external identifiers and normalized phone numbers can establish identity; never merge patients by name alone.
- Historical imports must retain provenance and explicit append/replace semantics. Runtime records are not disposable import output.
- CRM includes notes, tags, leads, tasks, cohorts, campaigns and conversion attribution.
- Human handoff and reception ownership are first-class conversation states. Do not force every conversation through automation.

Sources: README.md, backend/app/services/patient_opening_data.py, backend/app/services/historical_import.py, backend/app/services/conversation_ownership.py.

## 5. Services, doctors and laser devices

- A service has canonical duration, price/currency and operational attributes. Doctor/service compatibility is an explicit relationship, not a UI assumption.
- Laser services may require a physical device. Device-specific price is a service/device pair; never substitute a base price or a different device price for a required device-specific price.
- Availability for a laser service is the intersection of clinic hours, doctor availability and selected physical-device availability. The backend prevents overlapping use of the same physical device and overlapping appointments for the same doctor.
- Current README device examples include Prime Lase and Candela Gentle. The active device registry is dynamic; do not hard-code the example list as the complete catalog.
- Verified doctor names/specializations may be presented only when present in the canonical catalog. Do not invent qualifications, degrees, experience, medical recommendations or "best doctor" rankings.

Sources: backend/app/services/booking.py, backend/app/services/inventory.py, backend/app/models/doctor_service.py, docs/AGENT_PRICE_DEVICE_CONTRACT_MIGRATION_20260928.md, docs/AGENT_DOCTOR_PROVIDER_CONTRACT_AUDIT_20260928.md.

## 6. Booking journey and availability truth

For a normal paid standalone service, the accepted customer journey is:

**service → required device and verified commercial truth → date/time availability → doctor only when needed → validated booking write.**

Existing-package use is a distinct commercial path: show verified package coverage/session truth instead of presenting a misleading standalone cash price.

Rules:
- Read and verify the exact availability before offering or writing a slot. The write path must revalidate the slot because availability can change between display and submission.
- Exact-time unavailability is not the same as a general no-availability search. Do not invent alternative times in an exact-miss response; alternatives require a separate verified read.
- A no-availability statement must be scoped to the dates actually checked. Never claim there is no future availability globally when only a bounded search was run.
- When a single compatible device is already unambiguous, avoid an unnecessary device question.
- Present verified price/device pairs and availability windows without allowing a model to rewrite their values, order or completeness.
- Preserve the active booking task across harmless side questions and require fresh verified availability before a subsequent write.

Sources: docs/AGENT_BOOKING_JOURNEY_CONTRACT_20261004.md, docs/AGENT_AVAILABILITY_CONTRACT_MIGRATION_20260928.md, backend/app/services/booking.py, backend/app/services/appointment_creation.py.

## 7. Appointment lifecycle

Canonical appointment states in the model include pending, confirmed, legacy checked_in/in_progress, completed, cancelled, no_show and rescheduled.

- Booking existence and attendance confirmation are separate events. The documented reception copy maps pending to "محجوز" and confirmed to "مؤكد"; "محجوز" means the slot is reserved, not that the patient confirmed attendance.
- Explicit confirmation is a distinct operation. Customer confirmation is subject to the configured local-date confirmation window.
- New checked_in/in_progress transitions are not part of the current workflow; those values remain readable for legacy records and can be closed under limited compatibility rules.
- Completion and no-show cannot occur before the appointment start time.
- Cancellation is for pending/confirmed appointments before start time. If inside the configured cancellation-notice window, an admin override is required.
- Rescheduling is limited to pending/confirmed appointments before their start time. It creates a replacement appointment and marks the previous row rescheduled; payment allocations and primary package usage have explicit transfer logic.
- Do not infer attendance confirmation from a successful booking response.

Sources: docs/ARCHITECTURE.md, backend/app/models/appointment.py, backend/app/services/appointment_operations.py.

### Owner-approved primary-service time rule

When staff manually replaces the primary service on an existing appointment, preserve the original primary-service time anchor as instructed by the owner. Do not silently shift or recalculate the original appointment start time merely because the service selection changed. Before modifying this area, inspect the exact edit path and tests; if implementation and this owner rule differ, report the discrepancy and propose a focused correction.

## 8. Additional services

The current backend contract for adding an additional service includes:

- The appointment must be in an editable visit state.
- The additional service must be active, different from the primary service and not already attached.
- It must belong to the same operational category as the primary service.
- The appointment's doctor must be configured to perform the additional service.
- Currency must match the appointment currency.
- A laser additional service inherits the primary appointment's laser device. The legacy request device argument is intentionally ignored; there is no independent device choice for an additional service.
- The inherited device must be configured and priced for the additional service.
- Billing can use standard payment, an existing patient package, a newly purchased package offer, or pulse billing where eligible. Package and pulse billing cannot be combined for the same additional-service line.
- Package usage is reserved against the additional-service line and must match its patient, service and device. Pulse billing is restricted to eligible laser services and the matching device.
- Idempotency receipts protect retries from creating duplicate additional-service lines or package purchases.
- Package-backed and pulse-prepaid additional-service lines have specific removal restrictions. Do not assume every line can be deleted like a standard unpaid line.

Sources: backend/app/services/appointment_commerce.py, backend/app/services/patient_packages.py, backend/app/services/pulse_billing.py, backend/tests/test_existing_package_additional_service_pg17.py.

## 9. Packages and entitlements

Separate these concepts:
- A package offer is a clinic-configured sellable offer for a service, optional laser device, session count, price and currency.
- A patient package is an owned entitlement snapshot for one patient/service, with purchased sessions, remaining/used session accounting, status, expiry and purchase facts.
- An offer existing in the clinic catalog does not mean a patient owns it.
- Disabling or changing an offer must not rewrite the commercial facts already snapshotted into a patient-owned package.
- Package use is validated against workspace, patient ownership, service, device when specified, effective active status on the appointment date, purchase time and remaining sessions.
- Package payment balance is accounting information; it does not gate whether a valid reserved session can be used.
- Package usage has reserved, consumed and released states. Completion consumes reserved entitlement; cancellation/no-show releases eligible reserved usage. Consumed usage cannot be released as if it were unused.
- A package-backed appointment/additional service must not be charged its standalone service price again.
- Package cancellation refund accounting is deterministic: consumed sessions are repriced at the normal standalone session price and the remaining paid value is the refundable amount. Verify the current refund quote/service before changing this rule.

### Cross-branch package rule

Owner decision: packages must be usable at any eligible branch and must not be locked to the branch where they were sold.

The current model/migration adds patient_packages.branch_id for sale/origin-branch attribution. Migration 0102 backfills it from an origin appointment and makes a populated sale-branch value immutable. The current package booking validator checks patient, service, device, status/date, purchase time and remaining sessions; it does not compare the package sale branch with the appointment branch. Treat branch_id as attribution, not a redemption restriction. Do not add a branch restriction without explicit owner approval.

Sources: backend/app/models/patient_package.py, backend/app/models/service_package_offer.py, backend/app/services/patient_packages.py, backend/app/services/package_offers.py, backend/alembic/versions/0102_package_branch_vault_package_payment_branch_attribution.py.

## 10. Payments, checkout and Pulse billing

- Staff-entered payment methods are Cash, Visa and InstaPay. Older methods may remain readable for historical records; do not offer them as new staff choices without approval.
- Payments are explicit transactions with allocations to appointments. Use integer minor units and the existing payment summary/ledger logic; do not calculate financial truth in the frontend or LLM.
- A payment amount must be positive and cannot exceed the verified outstanding balance. Payment writes use idempotency keys and appointment locking to make retries safe.
- Checkout calculates the visit charge from the primary service, products, standard additional services, package/pulse sales and applicable overage. A package- or pulse-prepaid primary service is not charged again as a standalone service. New package/pulse sales during a visit are charged once.
- A zero-amount checkout is valid only when no outstanding balance remains; it must not create a fictional payment.
- A future appointment may accept a legitimate prepayment and remain booked. Checkout of an elapsed open visit completes it after payment/discount and required Pulse settlement checks. Completing an appointment consumes eligible package usage.
- Pulse billing is a separate laser entitlement system. Supported resolution modes include using existing balance, purchasing a matching pulse pack or applying a configured overage. Actual pulse usage must be recorded first. Do not mix package-session billing and pulse billing for the same appointment/additional-service line.

### Known checkout compatibility discrepancy

The current checkout service accepts legacy checked_in/in_progress statuses in its initial guard, while the lower-level staff payment service accepts only pending, confirmed and completed. Treat this as a code-level compatibility mismatch to investigate with focused tests before changing status policy. Do not reintroduce new checked_in/in_progress workflow transitions as a shortcut.

Sources: backend/app/services/appointment_checkout.py, backend/app/services/payments.py, backend/app/services/pulse_billing.py, backend/app/services/appointment_commerce.py, backend/app/models/payment_transaction.py.

## 11. Finance, expenses and Vault

Keep accounting/reporting separate from physical or recorded cash custody.

### Reception Vault
- Reception accounts are branch-scoped and are automatically provisioned for active branches in non-demo workspaces.
- New opening-balance entries are prohibited by the current migration policy. Do not ask a clinic to enter an opening balance as an activation prerequisite.
- Reception cash expenses create a linked finance expense and a negative Vault ledger movement.
- Reception-to-main transfer moves the full reviewed reception balance to main cash; use the existing freshness and idempotency protections.
- Branch access requires the existing clinic_operations permission.

### Main Treasury
- Main accounts are workspace-scoped and automatically provisioned for active non-demo workspaces.
- The backend stores main_cash, main_bank, main_visa and main_instapay separately. The summary's bank amount aggregates main_bank + main_visa + main_instapay; cash remains separate.
- Depositing cash into the bank is a two-sided transfer from main_cash to main_bank.
- Vault balances are derived from signed ledger entries. Transfers have equal/opposite ledger sides. Do not edit balances directly or treat an internal transfer as revenue.
- Manual funding is a distinct ledger kind and is explicitly not patient revenue.
- Pending/unattributed payments require the existing evidence/review/posting workflow; never silently include a pending payment in a posted balance.

### Expenses and reporting
- An expense already posted to the reception Vault ledger cannot be edited or deleted; use an approved reversal process. Ordinary unposted finance expenses follow the existing edit/delete service rules.
- Revenue, expenses, profitability and payment-method reporting come from canonical backend records. Do not derive them from UI totals or model-generated summaries.
- Transfers, opening/history corrections and manual funding are not patient revenue.

### Owner-approved Vault UX direction

For the Finance & Vault UI, the owner requested a simple experience:
- Reception Vault is active by default, without requesting an opening balance.
- Main Treasury presents cash separately and Visa/InstaPay together as one bank balance for the user-facing summary.
- Provide the cash-to-bank deposit action.
- Keep the Main Treasury surface focused on balances and movement history; do not add filter-heavy accounting controls without approval.
- Keep the approved reception full-balance transfer flow clear and explicit.

The backend may retain separate channels and query capabilities for accounting/audit. A simplified UI must not erase the underlying ledger distinctions.

Sources: backend/app/services/vault.py, backend/app/services/vault_pending.py, backend/app/services/finance.py, backend/app/models/vault.py, backend/alembic/versions/0099_reception_main_vault_ledger.py, backend/alembic/versions/0100_vault_bank_reception.py, backend/alembic/versions/0101_vault_manual_funding.py.

## 12. Inventory, integrations and analytics

- Clinic products attached to appointments carry explicit quantities and unit prices.
- Injectable stock is stored in milliliters; usage may be entered in milligrams and converted using configured concentration (mg/mL). The backend validates stock movement.
- External clinic data is mapped into canonical Linka records; do not leak source-system semantics into core domain models.
- WhatsApp/channel delivery, conversation ownership, automation jobs and integration sync state are durable domain records. n8n is an orchestration layer, not the authority for clinic business validity.
- Analytics is computed by backend analytics services over canonical records. Do not ask an LLM to calculate financial or operational metrics from raw conversation text.

Sources: README.md, backend/app/services/inventory.py, backend/app/services/analytics.py, backend/app/services/clinic_integration_sync.py, backend/app/services/automations.py.

## 13. Open verification items — not accepted behavior

These are investigation targets, not product rules to preserve:

1. **Rescheduling additional services:** the current reschedule operation explicitly reallocates appointment payment allocations and transfers the primary package usage, but does not itself copy/transfer AppointmentAdditionalService rows or their package usage. Trace the complete route/transaction behavior and add a regression test before claiming add-ons survive rescheduling.
2. **Legacy checkout statuses:** checkout's accepted status set and record_payment's accepted status set differ as described above. Decide the intended legacy behavior and make both layers consistent.
3. **Failed lookup vs empty result:** the appointment detail page converts several auxiliary API failures to empty arrays; patient package loading separately preserves a failure flag. Review each lookup so network/server failure is not displayed as "no offers", "zero balance" or genuine empty data.
4. **Full browser journey coverage:** the current committed appointment UX and idempotency specs provide useful contract/helper coverage, but do not by themselves prove a complete authenticated Chrome journey from booking through additional-service/package changes, payment and checkout.
5. **Dialog accessibility:** a prior source review flagged focus containment/restoration, Escape handling and live announcements in quick booking. Re-check the current implementation in Chrome and add focused tests; do not treat the source review as a runtime test.

For each item, confirm current code and test coverage before fixing. Keep findings separate from accepted business behavior.

## 14. Key source map

- Architecture: docs/ARCHITECTURE.md
- Booking contract: docs/AGENT_BOOKING_JOURNEY_CONTRACT_20261004.md
- Availability contract: docs/AGENT_AVAILABILITY_CONTRACT_MIGRATION_20260928.md
- Package information contract: docs/AGENT_PACKAGE_INFORMATION_CONTRACT_AUDIT_20260928.md
- Price/device contract: docs/AGENT_PRICE_DEVICE_CONTRACT_MIGRATION_20260928.md
- Doctor/provider contract: docs/AGENT_DOCTOR_PROVIDER_CONTRACT_AUDIT_20260928.md
- Booking/availability: backend/app/services/booking.py and backend/app/services/appointment_creation.py
- Appointment lifecycle/reschedule: backend/app/services/appointment_operations.py
- Additional services: backend/app/services/appointment_commerce.py
- Packages: backend/app/services/patient_packages.py and backend/app/services/package_offers.py
- Payments/checkout: backend/app/services/payments.py and backend/app/services/appointment_checkout.py
- Pulse: backend/app/services/pulse_billing.py
- Vault/expenses: backend/app/services/vault.py and backend/app/services/finance.py
