---
name: verification-before-completion
description: Use when about to claim Linka work is complete, fixed, passing or deployed, before committing or creating PRs - requires running verification commands and confirming output before making any success claims; evidence before assertions always
---

# Verification Before Completion

> Adapted for Linka from `verification-before-completion` in [obra/superpowers](https://github.com/obra/superpowers) 7.1.0 (MIT License, see `../SUPERPOWERS_LICENSE.txt`). Changed: the section below was added, and evidence is tied to the exact revision instead of to the current message.

## In Linka, this comes first

- `AGENTS.md`, the owner's decisions and Linka's documents win over this skill.
- **Evidence belongs to one revision.** Give the commit it was measured on. After another push or a new `main`, it is old. An unchanged revision needs no second run.
- **A passed check authorizes nothing.** Merge, provider calls, spend, deployment and activation stay with the owner.
- Unfinished or failing work may be committed as a checkpoint, as `AGENTS.md` asks. Say in the commit or the pull request what is not verified.
- If a check cannot run here, write "not run" and why. Never replace it with a weaker one without saying so.

| Claim | Proof in Linka | Not proof |
| --- | --- | --- |
| "CI is green" | Every check run on the head commit finished with success | One job, or an earlier commit |
| "The Agent handles this" | A pilot conversation with the real model, read by a person | FakeModel, a replay, unit tests |
| "The model understood" | The model's own answer in the report | The final reply looks right |
| "The booking works" | The appointment rows before and after | The reply says it is booked |
| "It is deployed" | The deployment record for that commit | The pull request is merged |

## Overview

**Core principle:** Evidence before claims, always.

**Violating the letter of this rule is violating the spirit of this rule.**

## The Iron Law

```
NO COMPLETION CLAIMS WITHOUT FRESH VERIFICATION EVIDENCE
```

If you have no result of the verification command for this exact revision, you cannot claim it passes.

## The Gate Function

```
BEFORE claiming any status or expressing satisfaction:

1. IDENTIFY: What command proves this claim?
2. RUN: Execute the FULL command, or read its result for this exact revision
3. READ: Full output, check exit code, count failures
4. VERIFY: Does output confirm the claim?
   - If NO: State actual status with evidence
   - If YES: State claim WITH evidence
5. ONLY THEN: Make the claim

Skip any step = lying, not verifying
```

## Common Failures

| Claim | Requires | Not Sufficient |
|-------|----------|----------------|
| Tests pass | Test command output: 0 failures | Previous run, "should pass" |
| Linter clean | Linter output: 0 errors | Partial check, extrapolation |
| Build succeeds | Build command: exit 0 | Linter passing, logs look good |
| Bug fixed | Test original symptom: passes | Code changed, assumed fixed |
| Regression test works | Red-green cycle verified | Test passes once |
| Agent completed | VCS diff shows changes | Agent reports "success" |
| Requirements met | Line-by-line checklist | Tests passing |

## Red Flags - STOP

- Using "should", "probably", "seems to"
- Expressing satisfaction before verification ("Great!", "Perfect!", "Done!", etc.)
- About to commit/push/PR without verification
- Trusting agent success reports
- Relying on partial verification
- Thinking "just this once"
- Tired and wanting work over
- **ANY wording implying success without having run verification**

## Rationalization Prevention

| Excuse | Reality |
|--------|---------|
| "Should work now" | RUN the verification |
| "I'm confident" | Confidence ≠ evidence |
| "Just this once" | No exceptions |
| "Linter passed" | Linter ≠ compiler |
| "Agent said success" | Verify independently |
| "I'm tired" | Exhaustion ≠ excuse |
| "Partial check is enough" | Partial proves nothing |
| "Different words so rule doesn't apply" | Spirit over letter |

## Key Patterns

**Tests:**
```
✅ [Run test command] [See: 34/34 pass] "All tests pass"
❌ "Should pass now" / "Looks correct"
```

**Regression tests (TDD Red-Green):**
```
✅ Write → Run (pass) → Revert fix → Run (MUST FAIL) → Restore → Run (pass)
❌ "I've written a regression test" (without red-green verification)
```

**Build:**
```
✅ [Run build] [See: exit 0] "Build passes"
❌ "Linter passed" (linter doesn't check compilation)
```

**Requirements:**
```
✅ Re-read plan → Create checklist → Verify each → Report gaps or completion
❌ "Tests pass, phase complete"
```

**Agent delegation:**
```
✅ Agent reports success → Check VCS diff → Verify changes → Report actual state
❌ Trust agent report
```

## When To Apply

**ALWAYS before:**
- ANY variation of success/completion claims
- ANY expression of satisfaction
- ANY positive statement about work state
- Committing, PR creation, task completion
- Moving to next task
- Delegating to agents

**Rule applies to:**
- Exact phrases
- Paraphrases and synonyms
- Implications of success
- ANY communication suggesting completion/correctness
