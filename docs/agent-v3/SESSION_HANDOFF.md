# Pre-pilot follow-up | 14 December 2026

Owner requested a self-review and the next engineering step. Base #388 at 2e7f411e5e76aa657dd193496021690f5469e2cf. No merge, provider call, spend, deployment or W3 approval. #386 remains outside the stack. Its cash-only grading conflicts with OD-04. Its package snapshot idea is retained in adapted form.

Pilot manifest v0.2 retains 24 conversations. BOOKING-EN and REFUSAL-EN now have a compatible five-session package. Check the displayed coverage, zero due, original terms, usage count and appointment linkage. One reservation after approval, none on refusal. The W2 standalone test covers explicit opt-out. PU-04 prohibits Pulse selection separately. New writes reject historical approval references. A blocked attempt is graded separately from a write. Current-turn semantic consent still requires model evaluation and human transcript review. No scripted approval flag goes into the runtime.

Verify this draft's own CI, review [the contracts](W2_CONTRACT_REVIEW.md), and include this follow-up after #388 in the merge sequence if approved. Keep the reviewer, Railway and dispatch gates below.

## Earlier checkpoint

# Linka handoff | 14 December 2026

The integrated Muse pilot was required before Phase 4. W1 and W2 proceeded with FakeModel first. This is a gate deviation. #383 implemented dispatch safeguards and #384 added fake audio ingress. #387 prepared the 24-case text pilot. It has not run on Muse. No W3 before the owner reviews the report and explicitly gives Go. The six-clip audio decision, 600-case benchmark and ADR-001/002 acceptance remain separate.

Eight of 18 tools have runtime handlers. `get_customer_context`, `search_clinic_knowledge`, `quote_services`, `find_availability`, `list_appointments`, `plan_booking`, `execute_proposal`, `handoff_to_reception`. The other ten remain blocked. Booking notifications, consecutive visit planning and full doctor ranking are outstanding. The [acceptance register](traceability.csv) has 318 unique cases, 20 `evidence_fake_model` and 298 `not_implemented`. All 13 audio/media cases remain unpassed. No integrated acceptance is claimed.

[Current stack, CI, closures and rollback](STATUS.md). Main 96c8d83deb19454c15284afe9a62a5c50ceefc27 contains #379. Both services skipped that commit. #366, #371 and #374 are closed. #386 stays open outside the stack. See the [earlier test history](https://github.com/GirgesAdam/Linka_AI/blob/8994b9a9815a2796dd243a49831570a01ee7904f/docs/agent-v3/SESSION_HANDOFF.md) for prior runs.

#387 reconciled at 79c47b51246083dfbece5be284353bbe19dead1f. [CI](https://github.com/GirgesAdam/Linka_AI/actions/runs/49341969365) and [Vault](https://github.com/GirgesAdam/Linka_AI/actions/runs/49341969315) passed. Main is its verified ancestor. Scratch merge-tree returned 2d59396d237f3266cd8cf02e0d2cd37ed7879c2a with no conflicts. Links, tables, 28 decisions, 18 tools and 318 IDs checked.

The [contract review](W2_CONTRACT_REVIEW.md) proposes exact eight-tool authorization on this draft only. Owner approval is pending. Verify the draft's own checks and use the PR body for final head and run IDs. Keep the remaining ten tools blocked. Confirm the environment reviewer, discard the staged Railway credential change and obtain separate owner approvals for merges and a single USD 1 dispatch. No dispatch or W3 approval is implied.
# Owner scope reset | 14 December 2026

The owner has approved the simplified Agent scope. Read [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md) first, then [BL_AMENDMENTS.md](BL_AMENDMENTS.md), [DECISION_LOG.md](DECISION_LOG.md) and [DELIVERY_PLAN.md](DELIVERY_PLAN.md).

**Do not run the current 24-case Muse pilot yet.** The #388/#389 contract and pilot still reflect the earlier package auto-use/coverage assumptions. Update the contracts, per-service price/coverage display, traceability and pilot manifest first. No merge, model/provider call, spend, deployment or W3 is authorized by the scope decision.

**Repository inspection:** the reception UI can assign an existing package when creating an appointment and when adding a new additional-service line. It can purchase a new package offer for an existing primary service or existing additional-service line. It cannot assign an already-owned package to an existing primary appointment or convert an already-created standard additional-service line to an already-owned package. Add both staff-only paths; do not expose them as Agent tools.

**Approved scope:** reception owns package/Pulse selection and all billing writes; Agent package/Pulse knowledge remains read-only. Do not show a standalone service price for a backend-verified package-covered item; otherwise show the service price and ask if package prices are wanted. Multi-service booking remains required. Keep 13 Agent tools, deterministic first-eligible doctor selection, list appointments/confirm attendance only, staff-owned follow-ups, Voice Transcribe → Ember 1.1, one active task, and existing resource sources only.

**Multi-service doctor rule — resolved by owner, 14 December 2026 (A):** one Appointment record and one common doctor eligible and available for every requested service. If no common doctor exists, hand off the complete request to reception. The Agent must not create consecutive appointments or a visit group. This supersedes OD-14/OD-22 for Agent V3.

**Next action:** complete WP-SCOPE documentation/contract realignment, then WP-RECEPTION-PACKAGE. Keep the current branches and draft PR stack intact. No code changes were made in this plan-only step.

---

