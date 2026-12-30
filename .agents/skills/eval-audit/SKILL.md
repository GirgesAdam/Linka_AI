---
name: eval-audit
description: Use to check whether the Agent V3 evaluation itself can be trusted, before relying on a pilot result for a decision or after a large change to the runner, graders, manifest or contract. Reports problems and changes nothing. Not for building a new check (use write-code-eval).
---

> Adapted for Linka from `eval-audit` in [ai-evals-course/evals-skills](https://github.com/ai-evals-course/evals-skills) (Apache License 2.0, see `../EVALS_SKILLS_LICENSE.txt`). Changed: rewritten for Linka's runner, graders and human review. Advice on observability servers and similarity metrics was removed.

# Audit the evaluation

Answer one question: if this evaluation says the agent is ready, is that true? Look at real files and reports, not at the checklist alone. The audit is free, starts no run, and changes nothing until the owner approves a fix.

Linka's documents decide what is right. Find the rule with `linka-agent-rules`. This file only says how to work.

Read `tools/agent_v3_eval/README.md`, `docs/agent-v3/ACCEPTANCE_PLAN.md`, the manifest `tools/agent_v3_eval/fixtures/wp4_scope_reset_pilot_24.json`, `pilot_grading.py`, `architecture_quality.py` and the latest saved reports. Code decides what a grader does. A document only says what it should do.

## What to check

**Evidence**
- Is each layer in ACCEPTANCE_PLAN section 1 kept apart? A FakeModel pass is not evidence about the real model.
- Does every claim name the revision it was measured on? Evidence from two revisions is not one pass.
- Do counts leave out conversations that did not run or were cut short?

**Failures**
- Were the failure groups found by reading conversations, or invented? See `error-discovery`.
- Was that reading repeated after the last large change to the instructions, contract or gateway?

**Graders**
- Does each grader fail when the mistake is injected? Take one and try it.
- Does any check judge meaning by words or regex? That is a finding (CORE-02).
- Could the runner, a fixture or the script give the right answer for the agent? Could an expectation refuse a correct answer?
- Does the critical list in `pilot_grading.py` match section 7 of ACCEPTANCE_PLAN? Say which ones only a person can see, such as a false success stated in words.

**Human review**
- Did a person read every conversation that ran, in full, with its tool calls? Scores without a quote are not a review.
- Do two scores of the same kind of reply agree? The code accepts a conversation when every score is at least 3 of 4. ARCHITECTURE_QUALITY calls that line provisional, so never present it as an approved release bar.
- `model_grader.py` is a rubric that no code runs. If a model judge is ever proposed, first compare it with human labels, passes and failures counted separately, and get the owner's approval for its cost.

**Coverage**
- Which situations have no case? The Business Logic asks for the whole customer journey, not bookings only (section I18.8). The manifest has 24 cases, two of them voice and not run. A larger set is an owner decision.
- The Business Logic also asks for several wordings and repeated real runs to measure stability (section 18). One run of one wording does not show that.
- Have the cases been used so often to fix the agent that they no longer measure it?

## Report

Order the findings by how much they could mislead the owner's decision:

```markdown
### <problem>
Status: problem | fine | cannot tell
Evidence: <file and line, or report and case>
What it could hide: <one sentence>
Fix: <one action, and which skill does it>
```

End with one sentence: what the latest result does prove, and what it does not.
