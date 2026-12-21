---
name: linka-decision-workflow
description: Use for material Linka product, business-logic, architecture, API or data-contract, security/privacy, integration, or significant UX decisions. Inspect current project evidence, present meaningful alternatives and trade-offs, gather the owner's choices, then prepare an implementation plan and wait for explicit plan approval before making changes. Do not use for trivial mechanical edits or fully specified changes with no meaningful decision.
---

# Linka Decision Workflow

## Purpose

Make consequential Linka changes owner-led and evidence-based. Help the owner choose the right outcome before implementation, without turning routine work into a questionnaire.

This is a decision workflow, not a request to reveal private reasoning. Share conclusions, concise rationale, assumptions, evidence, and trade-offs—not hidden chain-of-thought.

## When to use

Activate when the request contains a material unresolved choice or could materially change:
- Customer-facing behavior, booking or clinic business logic, or staff/customer responsibilities.
- Agent architecture, model/provider routing, tool surface, execution boundaries, or autonomy.
- API contracts, schemas, persistence, migrations, or cross-service behavior.
- Security, privacy, authorization, data handling, or operational risk.
- Significant UX flows, integrations, or a broad refactor with competing approaches.

Do not activate merely because a task is large. A clear, fully specified implementation request may proceed directly when there is no material unresolved decision.

## Workflow

### 1. Ground the work before asking

For repository work:

1. Read applicable `AGENTS.md` instructions first.
2. Inspect the current branch, working-tree state, base commit, relevant open/draft PRs, and recent changes before proposing edits.
3. Read the relevant source, tests, contracts, owner decisions, ADRs, and current status/handoff documents. For Agent V3, consult the current `docs/agent-v3/SESSION_HANDOFF.md`, `STATUS.md`, and the applicable canonical business-logic/contract documents.
4. Distinguish verified facts from assumptions and unresolved questions. Treat PR descriptions and old handoffs as leads, not proof of current implementation.
5. Do not write files, create commits, push, merge, deploy, or call external providers during exploration unless the user has separately authorized that exact action.

Use current evidence; do not ask the owner to repeat information already available in the repository or conversation.

### 2. Frame the decision

Briefly state:
- The outcome the request appears to seek.
- Relevant existing owner decisions and constraints.
- What is known, what is assumed, and what remains undecided.
- The smallest set of decisions that materially affects the solution.

If no meaningful decision remains, say so briefly and move to a proportionate implementation plan or the clearly requested task. Do not manufacture alternatives.

### 3. Present meaningful alternatives

Normally present 2–4 genuinely different, viable options. Use fewer when fewer are credible. For each option explain, concisely:
- What would change and how it would work.
- Main benefits.
- Costs, limitations, and risks.
- Compatibility or migration implications, where relevant.
- Important testing or operational consequences.

Then recommend one option with a short evidence-based reason. Include a hybrid/custom path when it is genuinely viable. Do not invent costs, performance gains, user behavior, or technical capabilities. Clearly label estimates and assumptions.

Do not make alternatives artificially equivalent. If one option is clearly unsafe or incompatible with an owner decision, explain why and do not present it as an equally valid choice.

### 4. Gather choices interactively

- Ask one high-impact question at a time.
- Prefer concise conversational questions with clearly labelled choices (A/B/C); do not create a long form or ask a bundle of unrelated questions.
- Explain the consequence of each choice so the owner can make an informed decision.
- Accept a custom answer, a combination of options, a request for another alternative, or a decision to defer.
- After each answer, update the decision summary and ask the next question only if another material choice remains.
- If a detail is non-critical, state a reasonable assumption instead of interrupting the flow.
- Do not repeat questions already answered or re-open settled owner decisions without new evidence that makes them relevant.

“Interactive” means a clear back-and-forth choice process. Do not imply that Codex will render native buttons, radio controls, or a graphical picker unless the active interface actually supports them.

### 5. Produce the implementation plan

Once the material choices are settled, present a reviewable plan before editing. Include the relevant items below; omit those that do not apply:

1. **Goal and chosen approach** — selected options and why.
2. **Behavior and scope** — intended user/staff/agent flows, invariants, and explicit non-goals.
3. **Files and components** — expected files/modules to add or change and the reason for each.
4. **Contracts and data** — API/schema changes, compatibility, migrations, and data ownership.
5. **Execution sequence** — small, reviewable implementation steps and dependencies.
6. **Verification** — focused tests, regression tests, static checks, manual checks, and measurable acceptance criteria.
7. **Risks and rollback** — failure modes, safeguards, and recovery where relevant.
8. **Authorization gates** — actions that remain separately gated, such as merge, deployment, provider calls/spend, messaging, production data changes, or clinic activation.

Make the plan specific enough that implementation can be checked against it. Identify which points are confirmed and which remain assumptions.

### 6. Obtain explicit owner authorization

- A choice of option is a product/technical decision, not automatic approval to implement.
- Wait for explicit approval of the implementation plan before making material changes.
- If the owner approves a plan and asks to execute it in the same instruction, proceed only within that approved plan.
- Approval applies only to the stated scope. New material decisions, unexpected scope expansion, or a newly required side effect must be brought back to the owner.
- Approval to implement, commit, or push does not authorize merge, deployment, production operations, external provider calls, spend, WhatsApp sends, or other separately gated actions.

### 7. Implement within the approved boundary

1. Re-check the live repository state immediately before the first write. Use a focused branch and an exact, verified base.
2. Change only the approved files and behavior. Do not bundle opportunistic refactors or unrelated fixes.
3. Preserve current owner decisions and frozen areas. For Agent V3, do not infer a change to the approved tool/model scope, reception ownership, booking rules, or pilot authorization from implementation convenience.
4. Add or update focused tests for changed behavior. Include regression tests for important invariants and negative paths.
5. Run the applicable checks and inspect the final diff. Report checks that could not be run; never claim they passed.
6. Keep durable project records in their canonical documents. Record a new owner decision only when it is explicitly made and belongs in the relevant decision log/ADR. Do not duplicate business rules across documents.
7. Stop and ask if implementation reveals a material choice not covered by the approved plan.

### 8. Report the result

Give a concise evidence-based report:
- Decisions made and plan followed.
- Files changed and the purpose of each.
- Tests/checks run, with exact outcomes.
- Commit, branch, and PR links when created.
- Remaining risks, blockers, and unverified behavior.
- Explicitly state what was not done (especially merge, deployment, provider calls, spend, and production actions).

Do not describe a draft PR as merged, a local test as CI evidence, or an unverified behavior as working.

## Linka-specific guardrails

- The owner is the final authority for product behavior, business logic, expenditure, merge, release, and activation.
- Follow the latest owner decisions and canonical project records. If sources conflict, surface the conflict; do not silently choose the convenient interpretation.
- Do not edit frozen V2 or activate production as part of evaluation.
- Do not merge, deploy, change Railway/Vercel configuration, change secrets, dispatch provider requests, incur model spend, send WhatsApp messages, create real appointments/financial transactions, activate clinics, or start W3/600-case work without the separate explicit owner gate required by the project.
- Keep FakeModel, isolated test databases, and test sinks where current project gates require them.
- Never use green CI, a previous approval, or a merged documentation-only change as authorization for a different operation.
