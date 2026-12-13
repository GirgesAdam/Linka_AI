# Linka development with Codex

Owner decision, 2026-12-13. Codex leads engineering, planning, implementation, coordination, testing and review. Use GitHub for durable project state. The owner decides product behavior, expenditure, merges, releases and activation. Respect explicit project gates. Do not infer authorization from a green check, a prior approval for a different run, or a merged document.

## Starting or resuming Agent V3 work

1. Resolve current main SHA and inspect open PRs, their bases, heads, checks and merge state. Locate the newest relevant continuity PR (search for "Linka continuity" including drafts). Read docs/agent-v3/SESSION_HANDOFF.md and STATUS.md, comparing main with active work. Treat draft work as unmerged. Read the applicable Business Logic, architecture, contracts and tests before editing.
2. Respect approved product decisions and record subsequent explicit amendments. Report discrepancies between sources. Check current code for actual behavior and deployment records for rollout. Never substitute a PR description for verification.
3. Resume the first authorized unfinished task. Use a focused feature branch, check for concurrent changes, respect existing work, and test before reporting results. Record any independent review separately from self-review. Do not edit frozen V2 or activate production as part of evaluation.

## Checkpoint while working

Update the active handoff on the working branch immediately after a material decision, discovery, implementation or verification, before changing phases or pausing, and review at least every five user turns during active work. Commit and push substantive updates to GitHub without waiting for a closing message. Use a draft PR for discoverability. Do not create empty commits. If blocked, state what remains local. Never store secrets, patient data or full chat logs.

Keep the latest resume point short. Include date, owner decisions, base and relevant PRs, verified evidence, unverified work, blockers, next action and approvals. Keep project milestones in STATUS.md and durable design decisions in the canonical ADRs. Preserve history through Git. Reconcile stale status before merging. Do not duplicate product rules into competing documents.
