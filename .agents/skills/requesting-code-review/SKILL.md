---
name: requesting-code-review
description: Use when a Linka change is complete, before a pull request is given to the owner to merge, to verify that it meets requirements
---

# Requesting Code Review

Get a review of the final diff to catch issues before they cascade. The reviewer gets precisely crafted context for evaluation — never your session's history.

> Adapted for Linka from `requesting-code-review` in [obra/superpowers](https://github.com/obra/superpowers) 7.1.0 (MIT License, see `../SUPERPOWERS_LICENSE.txt`). Changed: the section below was added, the built-in review command comes before a subagent, and steps that belong to other Superpowers skills were removed.

## In Linka, this comes first

- `AGENTS.md`, the owner's decisions and Linka's documents win over this skill.
- **Use what the tool has, in this order:** `/code-review` in Claude Code or `/review` in Codex. Then a reviewer subagent with [code-reviewer.md](code-reviewer.md), if the tool and the person's instructions allow one. Otherwise do the review yourself as a separate pass with the same template.
- **Say which one it was.** `AGENTS.md` asks to record an independent review separately from a self-review.
- **A review never authorizes a merge.** "Ready to merge" is advice. The owner merges.
- Check each finding against the code and Linka's rules before you act on it. A finding that would change a business rule, the contract or the scope goes to the owner.

**Core principle:** Review early, review often.

## When to Request Review

**Mandatory:**
- After completing major feature
- Before the owner is asked to merge
- After every Agent V3 fix, however small (`fix-agent-failure`, step 5)

**Optional but valuable:**
- When stuck (fresh perspective)
- Before refactoring (baseline check)
- After fixing complex bug

## How to Request

**1. Get git SHAs:**
```bash
BASE_SHA=$(git merge-base origin/main HEAD)
HEAD_SHA=$(git rev-parse HEAD)
```

**2. Start the review:**

Run the built-in command on that range, or fill the template at [code-reviewer.md](code-reviewer.md)

**Placeholders:**
- `[DESCRIPTION]` - Brief summary of what you built
- `[PLAN_OR_REQUIREMENTS]` - What it should do
- `[BASE_SHA]` - Starting commit
- `[HEAD_SHA]` - Ending commit

**3. Act on feedback:**
- Fix Critical issues immediately
- Fix Important issues before proceeding
- Note Minor issues for later
- Push back if reviewer is wrong (with reasoning)
- After a fix, run the tests again and review the new part of the diff

## Common Rationalizations

| Excuse | Reality |
|--------|---------|
| "I wrote it, so I know it is right" | That is why someone else reads it. If only you can, do it as a separate pass, from the diff and not from memory, and report it as a self-review. |
| "The reviewer needs my whole session history to understand the change" | Hand it precisely crafted context, never your session's history. That keeps the reviewer on the work product, not your thought process. |

## Red Flags

**Never:**
- Skip review because "it's simple"
- Ignore Critical issues
- Proceed with unfixed Important issues
- Argue with valid technical feedback

**If reviewer wrong:**
- Push back with technical reasoning
- Show code/tests that prove it works
- Request clarification

See template at: [code-reviewer.md](code-reviewer.md)
