# Linka development with Codex

Owner decision, 2026-12-13. Codex leads engineering, planning, implementation, coordination, testing and review. Use GitHub for durable project state. The owner decides product behavior, expenditure, merges, releases and activation. Respect explicit project gates. Do not infer authorization from a green check, a prior approval for a different run, or a merged document.

## Starting or resuming Agent V3 work

1. Resolve current main SHA and inspect open PRs, their bases, heads, checks and merge state. Locate the newest relevant continuity PR (search for "Linka continuity" including drafts). Read docs/agent-v3/SESSION_HANDOFF.md and STATUS.md, comparing main with active work. Treat draft work as unmerged. Read the applicable Business Logic, architecture, contracts and tests before editing.
2. Respect approved product decisions and record subsequent explicit amendments. Report discrepancies between sources. Check current code for actual behavior and deployment records for rollout. Never substitute a PR description for verification.
3. Resume the first authorized unfinished task. Use a focused feature branch, check for concurrent changes, respect existing work, and test before reporting results. Record any independent review separately from self-review. Do not edit frozen V2 or activate production as part of evaluation.

## Checkpoint while working

Update the active handoff on the working branch immediately after a material decision, discovery, implementation or verification, before changing phases or pausing, and review at least every five user turns during active work. Commit and push substantive updates to GitHub without waiting for a closing message. Use a draft PR for discoverability. Do not create empty commits. If blocked, state what remains local. Never store secrets, patient data or full chat logs.

Keep the latest resume point short. Include date, owner decisions, base and relevant PRs, verified evidence, unverified work, blockers, next action and approvals. Keep project milestones in STATUS.md and durable design decisions in the canonical ADRs. Preserve history through Git. Reconcile stale status before merging. Do not duplicate product rules into competing documents.

## Interactive decision workflow for material changes

Use `.agents/skills/linka-decision-workflow/SKILL.md` for requests involving meaningful product, business-logic, architecture, API/data-contract, security/privacy, integration, or significant UX choices. Follow its sequence: inspect current evidence, frame the decision, present viable options and trade-offs, gather owner choices, prepare an implementation plan, obtain explicit plan approval, then implement within the approved scope.

Do not force this workflow onto typos, mechanical edits, narrow deterministic fixes, or requests whose requirements leave no meaningful choice. Keep simple work simple. Do not ask for information already present in the repository or conversation. Owner selection of an option is not, by itself, authorization to implement; wait for explicit approval of the plan unless the owner has already explicitly approved that exact plan and requested execution.

The skill supplements this file; it does not override owner decisions, project gates, safety rules, or the restrictions above. Never expose hidden chain-of-thought: provide concise rationale, assumptions, evidence, decisions, and verification results instead.
