# Linka Agent V3 — status | 14 December 2026

## Current status

**Plan alignment:** in progress on the draft documentation PR.

The owner-approved scope reset is documented. This branch is updating the active plans, target 13-tool inventory, scope-aware traceability and revised 24-case pilot target. This is documentation only; runtime contracts and code have not been changed.

## Actual runtime versus approved target

| Area | Actual state | Approved target |
|---|---|---|
| Reasoning architecture | One Agent; MuseGateway is the prior Ember 1.1 gateway | One Muse Ember 1.1 reasoning loop; no sub-agents/fallback |
| Tool contract | Old 18-tool JSON contract; current gateway exposes 8 tools | Exactly 13 tools |
| Runtime handlers | 8 executable handlers: get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, plan_booking, execute_proposal, handoff_to_reception | 13 tools; five target handlers still missing: get_package_status, get_request_status, confirm_attendance, create_support_request, record_contact_preference |
| Booking | W2 single-service/single-appointment vertical slice | Multi-service, one Appointment, one common doctor, atomic execution |
| Packages/Pulse | Prior W2 code and old pilot fixture include package-coverage/usage assumptions | Read-only facts for Agent; reception owns all assignment, usage and financial writes |
| Lifecycle | Old contract includes lifecycle plan tools | Agent list/attendance only; reschedule/cancel/service changes go to reception |
| Follow-ups | Old contract includes schedule_follow_up | Staff-owned; approved template reminders/confirmations remain |
| Voice | Fake audio ingress seam; no selected real transcription path implemented | Muse Voice Transcribe → same Muse Ember 1.1 runtime |
| Resource gaps | No first-class verified room occupancy/ad-hoc doctor-leave source identified | Do not add; hand off when source data is insufficient |

## Acceptance and pilot state

- Original traceability.csv contains 318 source rows: 20 evidence_fake_model and 298 not_implemented. It remains the historical baseline for the current scorer.
- traceability_scope_reset.csv is the new planning crosswalk. It classifies the 318 source cases by amended Agent, staff, template and rewrite scope and adds new BL-A02–BL-A12 cases.
- The current wp4_integrated_pilot_24.json and #388/#389 assumptions are old 8-tool/package-auto-use artifacts. Do not dispatch.
- PHASE3_PILOT_MATRIX.md and wp4_scope_reset_pilot_24.json define the new 24-case target, but are preparation-only and not yet runnable.
- No integrated Muse pilot has been run on the amended 13-tool runtime. No Voice Transcribe provider call has been made for this target.
- The earlier 90-case plan is not the current pilot target. The 600-case benchmark remains No-Go unless separately reopened.

## Pull request status — last verified before this documentation batch

| PR | State | Base / head | Notes |
|---|---|---|---|
| #390 | Open, Draft, mergeable | base fix/v3-pilot-package-approval-evidence at 154a1700f14d50d5c8b0e95d0b22faf305aa78fd; branch docs/v3-owner-scope-amendment-2026-12-14 | The current draft covers the full active planning set, target inventory, traceability crosswalk and pilot preparation artifacts. |
| CI | Passed on prior head | CI run 49377856552; Vault run 49377856978 | New commit will trigger fresh checks. |
| Vercel | Queued on prior head | Check suite was queued | Recheck after the new head. |

The PR head and CI status change with each documentation commit. Read the live PR/checks before relying on this status page.

## Required next work

1. Finish and verify this documentation/target alignment in #390.
2. WP-13: implement the active 13-tool contract, loader, MuseGateway, registry and tests together. Do not edit the active 18-tool JSON alone.
3. WP-RECEPTION-PACKAGE: implement staff-only assignment of an already-owned package to an existing primary service and an existing additional-service line.
4. WP-MULTI-SERVICE: one Appointment with one common doctor; no common doctor means full reception handoff.
5. WP-AGENT-PERMISSIONS and WP-VOICE: lifecycle handoff, staff-owned follow-ups, Path B transcription, one active task.
6. WP-ACCEPTANCE: migrate the scorer and pilot runner to scope-aware traceability and the revised 24-case manifest.
7. Only after offline evidence, ask the owner for separate provider dispatch/spend authorization. No W3 before report review and explicit Go.

## Safety and authorization gates

No merge, Railway/Vercel change, deployment, secret change, Muse/Voice Transcribe dispatch, API spend, WhatsApp send, clinic activation, W3 or 600-case benchmark is authorized by this status page. Runtime must remain disabled and clinic allow-list empty unless separately approved and verified.
