---
name: write-code-eval
description: Use to add or change an automatic check for a known Agent V3 failure when code can decide it from recorded data, or to write a new test conversation or wording, in tools/agent_v3_eval. Not for judging meaning, tone or wording, which a person reads.
---

> Adapted for Linka from `write-code-eval` in [ai-evals-course/evals-skills](https://github.com/ai-evals-course/evals-skills) (Apache License 2.0, see `../EVALS_SKILLS_LICENSE.txt`). Changed: Linka rules, files and examples; text matching was removed as a check of meaning.

# Write a code check

Start from a failure that was found by reading conversations (`error-discovery`). Write one check for it, like a unit test that says what must hold in every conversation.

Linka's documents decide what is right. Find the rule with `linka-agent-rules`. This file only says how to work.

## Rules

- **Compare data with data.** Never use keywords or regex to decide what a customer or the agent meant (CORE-02, and section I10 of the Business Logic). Matching text is allowed only for text that the backend writes itself, and for structure such as references, digits, dates and script.
- A check states a general rule. It never names one pilot case or its wording.
- If the rule needs interpretation, leave it to the human review and say so. An automatic model judge costs money on every run: owner decision.
- Reuse the existing harness. Add no evaluation framework.

## Steps

1. State the rule in one sentence, with its ID or document section, and the recorded fields it needs.
2. Put it where it belongs:

| What is checked | Where |
| --- | --- |
| Arguments against the contract | `grade_tool_arguments` in `tools/agent_v3_eval/graders.py` |
| Database effects, booking terms, shown facts, forbidden tools | `grade_case` in `tools/agent_v3_eval/pilot_grading.py` |
| A new expectation for a case | the manifest and its validation in `pilot_manifest.py` |
| Backend behavior with no model | a test in `tools/agent_v3_eval/integrated/` |
| A new test conversation | see the end of this file |

3. Decide whether it is **critical** or **mechanical**. Section 7 of `docs/agent-v3/ACCEPTANCE_PLAN.md` lists the critical ones, and they stop a paid run. Everything else is mechanical and leads to a review. If another kind seems critical, ask the owner.
4. Prove both directions in `tools/agent_v3_eval/tests/test_pilot_grading.py`: a correct conversation passes, an injected mistake is caught, and a borderline case goes the right way. `integrated/test_pilot_replay.py` does the same through the real runtime.
5. Try it on saved reports and read every conversation it flags. A check that flags good conversations is worse than none.

## Examples

| Failure | Check |
| --- | --- |
| Booking differs from what was asked | Compare the stored proposal with the expected services, doctor, branch, date and time |
| Price shown for a covered service (BL-A03) | Look for that amount from the clinic data in the replies |
| Booking without the trusted button (DECISION_LOG, TEXT-02) | Count appointments before and after each turn without a button press |
| Malformed tool call | Validate the arguments against the contract |

## When a new conversation or wording is needed

Our tests once used the clinic's exact names and one fixed order of steps, so they passed while real wording failed. To avoid that:

1. Start from a situation in `linka-agent-rules` that no case covers, or from a failure that was found. Take the expected result from the rule, not from what the agent does today.
2. Change one thing at a time: Egyptian Arabic, Arabizi or English, the order of the details (OD-26), a correction, a side question, several requests in one message (SEM-01), a relative date, or a request that belongs to reception.
3. Write as a customer writes. Do not copy catalog names, tool names or sentences from `INSTRUCTIONS`. Let someone who did not write the fix check the wording.
4. Keep some wordings out of the fix work, and say which ones. A case that was used to repair the agent no longer measures it.
5. Synthetic data only. Offline tests can grow freely. The pilot manifest is fixed at 24 cases. A newer conversation goes in a new `fixtures/customer_scenarios_vN.json` with its own workflow choice, once the owner has asked for it. A set that a real model has already played does not change. A paid run is the owner's decision.
