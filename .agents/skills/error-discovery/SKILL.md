---
name: error-discovery
description: Use after an Agent V3 pilot run, or with any set of saved conversations, to read every conversation, name what went wrong and group it by general cause before anything is fixed. Not for repairing a failure that is already understood (use fix-agent-failure).
---

> Adapted for Linka from `error-discovery` in [ai-evals-course/evals-skills](https://github.com/ai-evals-course/evals-skills) (Apache License 2.0, see `../EVALS_SKILLS_LICENSE.txt`). Changed: rewritten for the pilot report and a small set. The review app, clustering and subagent scans were removed.

# Find what goes wrong

The person notices, you organize. Work on saved conversations. A new run is the owner's to dispatch.

Linka's documents decide what is right. Find the rule with `linka-agent-rules`. This file only says how to work.

## 1. Check that the run measured something

Read `status`, `stopped`, `scope`, `summary` and the `gateway_errors` of every case first. A conversation that ended at a refused answer, a ceiling or a provider error says nothing about how the model understands customers. Count those apart and never report them as understanding failures or as passes.

`ready_for_human_review` only means that the mechanical checks matched. It is not a pass.

## 2. Read every conversation that ran

Read each one whole and in order: customer message, tool calls with arguments, tool results, model answers, sent reply, button presses and database effects. Do not start from the failed ones only, and do not judge by the last reply.

For each, write one free-text note on the **first** thing that went wrong, with the case ID, the turn and a quote. Write "nothing" where nothing did. Judge by Linka's own lists, and do not invent a standard:

- What this case requires and forbids: the case matrix and the language policy in section 3 of `docs/agent-v3/PHASE3_PILOT_MATRIX.md`, and the manifest.
- What to grade: section 5 of the same file, and section I18.8 of the Business Logic.
- What the situation requires: the row for it in `linka-agent-rules`. Check a later decision before you call a reply wrong, and who owns the request before you call a handoff needless.
- How a reply should read: UX-01 to UX-10 in the Business Logic.

Also note what the mechanical checks do not see: a part of the message that got no answer (RD-09), a question about something the customer already said (OD-26), options that were found but not shown (UX-02), and a success or a handoff stated in words that did not happen (CORE-07, HF-02).

Do not search for words or run a regex to decide what a message means (CORE-02).

## 3. Group by cause

Group the notes only after reading everything. Name a group for its general cause, such as "loses the branch after a correction", never for a word, a service or one case. Separate:

- our code, contract or context,
- the model's understanding,
- something Linka asks for that no tool provides yet,
- the evaluation itself: fixture, expectation or grader.

For each group give a count over the conversations that ran, the case IDs, two quotes, and whether it is a critical failure in section 7 of `docs/agent-v3/ACCEPTANCE_PLAN.md`. Then read the earlier conversations again with the full list in mind, because the first ones were read before you knew what to look for.

## 4. Review with the owner

Show the conversations in plain language, a few at a time, with your note as a suggestion. The owner accepts, changes or drops it. Ask about wording and helpfulness: those are their judgment, not yours.

For the release decision, write the review file that `python -m tools.agent_v3_eval.architecture_quality --pilot report.json --reviews reviews.json` expects. `tools/agent_v3_eval/README.md` lists its fields. `reviewer` names who really read the conversation. Never enter the owner's name for scores that you gave.

## 5. Hand over

Report the groups in order of harm to a customer, what the run could not show, and which group to take first. Then use `fix-agent-failure` for one group at a time.

Keep reports and transcripts out of the repository. Only synthetic data belongs in this work.
