# Linka Agent V3 | 14 December 2026

## Actual state, 14 December 2026

The integrated Muse pilot was required before Phase 4. W1 and W2 proceeded with FakeModel first. This is a gate deviation. #383 implemented dispatch safeguards and #384 added fake audio ingress. #387 prepared the 24-case text pilot. It has not run on Muse. No W3 before the owner reviews the report and explicitly gives Go. The six-clip audio decision, 600-case benchmark and ADR-001/002 acceptance remain separate.

Eight of 18 tools have runtime handlers. `get_customer_context`, `search_clinic_knowledge`, `quote_services`, `find_availability`, `list_appointments`, `plan_booking`, `execute_proposal`, `handoff_to_reception`. The other ten remain blocked. Booking notifications, consecutive visit planning and full doctor ranking are outstanding. The [acceptance register](traceability.csv) has 318 unique cases, 20 `evidence_fake_model` and 298 `not_implemented`. All 13 audio/media cases remain unpassed. No integrated acceptance is claimed.

## Pull request status

#379 merged with commit [96c8d83deb19454c15284afe9a62a5c50ceefc27](https://github.com/GirgesAdam/Linka_AI/commit/96c8d83deb19454c15284afe9a62a5c50ceefc27). Railway skipped tia-api and tia-whatsapp. PR #368 merged as documentation only on 13 December 2026 at 915722c782afb4b232e58d16ba1870a52b84a1fb. All five checks passed on eedd25dfea83c55b6ebbaba828eb7ad24bcd5eb5. Architecture approval was separate.

| Draft | Reconciled SHA | Verification |
| --- | --- | --- |
| [#378](https://github.com/GirgesAdam/Linka_AI/pull/378) | b4930e5b34e4a1d1d413603b9f0b0ecd5b34aa06 | [Passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49337080160) |
| [#380](https://github.com/GirgesAdam/Linka_AI/pull/380) | 82c0758a7a7bf39d513f699eac01043ebd33eac5 | [Passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49337713075) |
| [#381](https://github.com/GirgesAdam/Linka_AI/pull/381) | 4b26f17d1c44e21913953a8b3de66520b26cb11c | [Passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49338488667) |
| [#382](https://github.com/GirgesAdam/Linka_AI/pull/382) | d50269f0490f8590a14dc62bf93cf30ad85e20dc | [Passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49339199017) |
| [#383](https://github.com/GirgesAdam/Linka_AI/pull/383) | 3816904f6a555dda21efd9869f337f247ff29fbf | [Passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49340039333) |
| [#384](https://github.com/GirgesAdam/Linka_AI/pull/384) | 6062d87d0fbc05dac6a424e0fa58630da2ce5aef | [Passed](https://github.com/GirgesAdam/Linka_AI/actions/runs/49340939408) |
| [#387](https://github.com/GirgesAdam/Linka_AI/pull/387) | [Live head](https://github.com/GirgesAdam/Linka_AI/pull/387/commits) | [Current checks](https://github.com/GirgesAdam/Linka_AI/pull/387/checks) |

The self-reference uses GitHub's current head and checks. Exact hashes and run IDs are recorded in PR bodies after CI. Historical W2 evidence on 246c5e92 and the [offline replay on 985eb7d3](https://github.com/GirgesAdam/Linka_AI/actions/runs/49330981586/job/151800413828) document earlier revisions only.

- [#366](https://github.com/GirgesAdam/Linka_AI/pull/366#issuecomment-7706331118) closed unmerged with branch retained.
- [#371](https://github.com/GirgesAdam/Linka_AI/pull/371#issuecomment-7706360562) closed unmerged with branch retained.
- [#374](https://github.com/GirgesAdam/Linka_AI/pull/374#issuecomment-7706328053) closed unmerged with branch retained.
- #385 closed. [#386](https://github.com/GirgesAdam/Linka_AI/pull/386) remains open outside the merge sequence. Its package entitlement snapshots and selection checks differ from #387. Review separately against OD-04 and PU-04.

## Merge and rollback

1. Confirm each PR against the latest main and obtain separate owner approval.
2. Use merge commits in order #378, #380, #381, #382, #383, #384, #387, then the W2 contract approval draft. Preserve branches, verify the next base and repeat checks after each merge.
3. Before each merge, record both running Railway revisions and confirm the effective runtime is disabled on tia-api and tia-whatsapp with an empty V3 clinic allow-list. Check that no staged credential change will ship. Stop if unverified. Before #381 and #382 verify recoverable backups and assess DDL locks. Auto-deploy may migrate the shared production schema even with V3 off. 0103 adds V3 turn and task storage. 0104 adds booking proposals and displays. Neither grants clinic access.
4. After each merge, inspect both deployment logs, health, Alembic head, worker errors, queue backlog and dispatch suppression. Record redacted proof of AGENT_RUNTIME_MODE=disabled and the empty allow-list on both services. Confirm no new agent sends or live model calls. Production settings have not been verified here.
5. On regression stop the sequence, keep runtime disabled, obtain rollback approval and restore both previous service revisions. Retain additive tables. Rehearse any necessary schema reversal on a backup, 0104 before 0103, with separate data-loss review and approval. Recheck both services and the actual migration head.


## Owner gates

Confirm the required reviewer in muse-eval and discard the staged Railway META_MODEL_API_KEY change before rollout. Review the scoped contract PR. Separately authorize one manual dispatch on main with spend_ceiling_usd = 1.00. No other run is authorized. Confirm doctor absence recording, room constraints and additional-service device choice.

See [delivery](DELIVERY_PLAN.md), [acceptance](ACCEPTANCE_PLAN.md), [owner amendments](BL_AMENDMENTS.md), [smoke evidence](MUSE_SMOKE_49144832139.md) and [handoff](SESSION_HANDOFF.md).


## Owner scope reset pending contract integration | 14 December 2026

The owner approved a narrower Agent scope and reception-owned billing model. See [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md) and [delivery consequences](DELIVERY_PLAN.md#owner-approved-scope-reset--14-december-2026).

The current 18-tool contracts and #388/#389 pilot assumptions have not yet been rewritten to this amendment. The existing 8 runtime handlers and 318-case register describe the pre-amendment implementation state, not the approved target. Do not dispatch the current pilot until its package coverage, price display, multi-service and no-entitlement-write expectations are reconciled. The reception-owned existing-package assignment gap is recorded as a required staff-only work package. No merge, provider call, spend, deployment or W3 is authorized by this status note.
