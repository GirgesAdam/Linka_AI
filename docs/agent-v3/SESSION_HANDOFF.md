# Linka continuity | 2026-12-13

## Owner decisions

Codex leads engineering and review. GitHub is the shared record. The owner retains product decisions, spending, merges and deployment. Changes below are proposals until merged. No live evaluation approval was granted by the operating agreement.

## Verified baseline

- Main 39515de1cd20012696eb053e15290b154d3087b6. PRs #367, #368, #369, #370 merged. Production rollout not independently checked here.
- Phase 3 preparation. Read #372 at 615d56155a8257139440ec75a64d85504f24abe3 alongside main. Its status records corrected architecture approval, ADR-003 through ADR-012 accepted and ADR-001/002 conditional. Main still lists approval pending. #371 predates the merge of #369. Reconcile these differences before merging documentation. Do not revive stale #344 team instructions or #366 code wholesale.
- #372 contains 318 in-scope acceptance cases, all not_implemented, including 13 voice/media cases. The 90-case matrix directly requires 9 of 18 tools. The historical four-request compatibility probe covers text only.
- #373 at 89e54b133110f602c31e9a28047b376c120a2531 targets #372's branch. Offline only. Reproduced duplicate simulated bookings for two approvals of one proposal and false-positive tool ordering. Added single-use proposal replay and sequence checks. Local command `python -m unittest discover -s tools/agent_v3_eval/tests` passed 54/54. No claim of live product coverage. Recheck PR heads and CI before continuing.

- #375 at bebf898a183d33cae7dffbe311bc603a21ffb819 is stacked on #373. See docs/agent-v3/PHASE3_CONTRACT_REVIEW.md on that branch. Self-reviewed the 18 interfaces and cross-checked the 15 proposed pilot tasks. Nine supplemental offline tool probes complement the nine pilot-required tools. No pilot prompts changed. Protected cancellations, past follow-ups, unexpected tool calls, WAV preflight and usage checks added. Owner reduced audio priority. Engineering selected six clips (3 Egyptian, 1 English, 2 mixed) with AUD-01 and AUD-13 reused for the four P01 trials. 66/66 offline tests passed locally on this head. Both GitHub workflows passed for #375 at bebf898a183d. No speech or live service tests. No merge or rollout.

- Draft #376 at f6f474a57a6566fe233c20317b67e15158b53ac1 targets #375. Updated multilingual text scenarios to match PHASE3_PILOT_MATRIX section 2. The pilot now directly requires 11 tools, with seven additional tools tested separately. Local self-review: 73/73 offline tests, compileall and whitespace checks passed. Scripted tool traces cover all 90 slots without calling a model. Six audio IDs remain unchanged. GitHub Validate agent eval tooling passed after simplifying the appointment target condition. Check full CI status separately.

## Muse spending authorization and next gate

On 2026-12-13 the owner explicitly approved a single USD 5 total for the first ten text conversations and the subsequent 90-case pilot combined. No merge approval. The engineering allocation is at most USD 0.50 for the ten, reserving USD 4.50 for the pilot. No approved spend for the 600-case benchmark. No new live requests sent as of this checkpoint.

Draft #377 at 66b65f032f5daebdc922e170365aee91d938c140 targets #376, which passed both GitHub checks. Local smoke harness tests passed (79 total offline). GitHub evaluation tooling and Vault PostgreSQL checks passed on the updated head. Check the complete CI result before merge. Separate merge approval requested for the five evaluation PRs. The manual workflow requires protected muse-eval on main and only accepts the first run and first attempt. Review #377 → #376 → #375 → #373 → #372 before requesting explicit owner merge approval. Do not merge #374 into the evaluation chain. Verify the current main SHA, environment protections, rates and dispatch permission before running. Inspect all prior runs and remaining spend before any attempt. A failed dispatch is not authorization for another one.

Review actual text transcripts, tool traces and costs before proceeding to the 90. Keep the six audio IDs and defer audio work. Confirm the category inventory before freezing the pilot. No Phase 4, deployment, activation, or V2 deletion authorized.
