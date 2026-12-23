# Linka development with Codex

Owner decision, 2026-12-13. Codex leads engineering, planning, implementation, coordination, testing and review. Use GitHub for durable project state. The owner decides product behavior, expenditure, merges, releases and activation. Respect explicit project gates. Do not infer authorization from a green check, a prior approval for a different run, or a merged document.

## Starting or resuming Agent V3 work

1. Resolve current main SHA and inspect open PRs, their bases, heads, checks and merge state. Locate the newest relevant continuity PR (search for "Linka continuity" including drafts). Read docs/agent-v3/SESSION_HANDOFF.md and STATUS.md, comparing main with active work. Treat draft work as unmerged. Read the applicable Business Logic, architecture, contracts and tests before editing.
2. Respect approved product decisions and record subsequent explicit amendments. Report discrepancies between sources. Check current code for actual behavior and deployment records for rollout. Never substitute a PR description for verification.
3. Resume the first authorized unfinished task. Use a focused feature branch, check for concurrent changes, respect existing work, and test before reporting results. Record any independent review separately from self-review. Do not edit frozen V2 or activate production as part of evaluation.

## Checkpoint while working

Update the active handoff on the working branch immediately after a material decision, discovery, implementation or verification, before changing phases or pausing, and review at least every five user turns during active work. Commit and push substantive updates to GitHub without waiting for a closing message. Use a draft PR for discoverability. Do not create empty commits. If blocked, state what remains local. Never store secrets, patient data or full chat logs.

Keep the latest resume point short. Include date, owner decisions, base and relevant PRs, verified evidence, unverified work, blockers, next action and approvals. Keep project milestones in STATUS.md and durable design decisions in the canonical ADRs. Preserve history through Git. Reconcile stale status before merging. Do not duplicate product rules into competing documents.

## Context-efficient engineering

- Use Context Mode when available. Resume prior work with `ctx_resume`. Index frequently reused project references with `ctx_index`, labeling each clean source with its Git SHA and path. Use `ctx_search` for relevant passages. Keep secrets, patient data and private logs out of the index.
- Recheck live GitHub state as required above. Before reusing indexed material, compare its revision with HEAD and check local changes, including untracked files. Refresh changed sources and inspect affected dependencies. Verify consequential details against the current source. Reuse prior test evidence only for its verified revision and scope.
- Analyze large files, inventories and CI logs with `ctx_execute`. Return relevant findings, counts, skips, failures and evidence references. Inspect full failure details when needed. Preserve safety checks, business rules, test coverage and traceability regardless of context cost.
- Apply the `ponytail` skill at level `full` by default. Reuse existing components and prefer the smallest complete change. Load only the skills a phase needs: `linka-decision-workflow` for open choices and plans (with Superpowers brainstorming and writing plans where they are installed), `test-driven-development` for behavior changes, `systematic-debugging` for unexpected failures, `requesting-code-review` for the final diff and `verification-before-completion` before any claim. The named ones are in `.agents/skills`. Avoid rereading unchanged instructions already in context. Follow the Linka decision workflow below.
- Keep progress updates brief. Report changes, verification, remaining risks and decisions. Provide full reports at milestones or on request. Review `ctx_stats` after each work package, tracking bytes returned alongside savings. Treat these as tool-output metrics, not total token usage or a savings quota.

### Token Efficiency Rules

- At a work package boundary, save the verified handoff before suggesting a fresh chat. Continue authorized work without requiring a restart. On resume, load only the relevant evidence alongside mandatory project checks.
- Reuse indexed sources after revision and working tree checks. Filter inside `ctx_execute` before returning output. Start with counts, affected paths, failure IDs and evidence links. Expand ambiguous results and inspect full failures as needed.
- Load only task-relevant skills and integrations. Keep routine work concise. Give safety, financial, authorization and architectural decisions the analysis they require. Leave user settings and plugins unchanged unless requested.
- Combine independent read-only checks where practical. Prefer completion notifications or spaced CI polling. Recheck the exact candidate before reporting. Aim for 30 words per routine update, with more detail for risks, decisions and final evidence.
- Never trade accuracy for token savings. Run every required test, review and verification step. Preserve original acceptance criteria, skip reporting and traceability. Never infer a pass from a summary or a prior revision.

## Repository skills

Repository skills live once in `.agents/skills`. `.claude/skills` holds a pointer to each, so Claude Code finds them too. Edit the skill, then keep the same `name` and `description` in its pointer. `tools/agent_v3_eval/tests/test_agent_skills.py` checks this.

| Task | Skill |
|---|---|
| Find what the Agent must do in a situation, and which decision changed it last | `linka-agent-rules` |
| Repair a wrong reply, booking, handoff or refused answer | `fix-agent-failure` |
| Read the conversations of a run and group what went wrong | `error-discovery` |
| Change a tool description, argument, result or error | `tool-design` |
| Add an automatic check for a known failure, or a test conversation | `write-code-eval` |
| Check whether an evaluation result can be trusted | `eval-audit` |
| Keep any code change as small as it can be and still complete | `ponytail` |
| Find the cause of any other bug or failing test | `systematic-debugging` |
| Write the failing test first, then the code | `test-driven-development` |
| Get the final diff reviewed | `requesting-code-review` |
| Prove a claim before making it | `verification-before-completion` |

`ponytail` is adapted from Ponytail and the last four from Superpowers. If one of those plugins is installed too, use the version in this repository, because it holds Linka's limits. This file wins over any skill.

These skills describe how to work, not how the Agent must behave. Product rules stay in the owner's decisions, the Business Logic and the contract, and the skills cite them. After an owner decision that changes a rule, update its row in `linka-agent-rules`. No skill authorizes a provider call, spend, merge or deployment.

## Interactive decision workflow for material changes

Use `.agents/skills/linka-decision-workflow/SKILL.md` for requests involving meaningful product, business-logic, architecture, API/data-contract, security/privacy, integration, or significant UX choices. Follow its sequence: inspect current evidence, frame the decision, present viable options and trade-offs, gather owner choices, prepare an implementation plan, obtain explicit plan approval, then implement within the approved scope.

Do not force this workflow onto typos, mechanical edits, narrow deterministic fixes, or requests whose requirements leave no meaningful choice. Keep simple work simple. Do not ask for information already present in the repository or conversation. Owner selection of an option is not, by itself, authorization to implement; wait for explicit approval of the plan unless the owner has already explicitly approved that exact plan and requested execution.

The skill supplements this file; it does not override owner decisions, project gates, safety rules, or the restrictions above. Never expose hidden chain-of-thought: provide concise rationale, assumptions, evidence, decisions, and verification results instead.
