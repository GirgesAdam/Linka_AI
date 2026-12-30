---
name: fix-agent-failure
description: Use when Agent V3 gave a wrong, incomplete or unnatural reply, lost or invented a booking, handed over without need, had an answer refused by the gateway, or regressed after a change, and before editing backend/app/agent_v3, its instructions, its tool contract or clinic data.
---

# Fix an agent failure

Fix a known failure without breaking what already works. Finding and measuring failures is other work (`error-discovery`, `eval-audit`). This skill starts once a failure is in front of you.

## Linka's rules come from Linka's documents

This file says how to work. It does not say how the agent must behave. Before you call something a failure, find its rule and the decision that last changed it with `linka-agent-rules`, and read the rule itself. Cite it in the pull request. If the documents are silent or disagree, ask the owner. Never fill the gap from another project, from V2 or from this file.

**The main risk is the regression, and the next failure behind this one.** The first three pilot runs each met a different fault in our own code or context, and each one hid the next.

## Rules that always hold

- **Understanding is the model's job** (CORE-02, SEM-09, and the owner's decision of 23 December 2026 on names). No keywords, regex, synonym list or similarity score decides what a customer meant, and no rule is written for one test sentence. Code may validate structure, such as references, digits, dates and recorded bookings.
- **Eligibility, prices, availability, permissions and consent belong to the backend** (CORE-03). Never change the Business Logic to make up for a model error (MOD-04).
- **Fix the general cause.** A fix never names a pilot case, its wording, or one service, doctor or branch.
- **No provider call without the owner.** The owner merges, dispatches each run and sets its ceiling (`docs/agent-v3/DECISION_LOG.md`). Reading saved reports and offline tests are free.
- **A safety check is not the bug.** Refusing an ungrounded claim, a stale proposal or an unverified reference is required (CORE-05, CORE-07). So is failing closed to reception. Fix what led there.
- Changing a business rule, the 13-tool surface, or what the clinic promises a customer is the owner's decision. Use `linka-decision-workflow`.
- Do not touch frozen V2.

## 1. Confirm the cause

Follow phases 1 to 3 of `systematic-debugging`. For this agent that means:

1. Read the whole conversation in the pilot report, and in each turn what the model was given, what it answered and what was sent: `turns` (customer, assistant, `runtime_calls`, `tool_calls`), `model_answers` and `gateway_errors`. Code can refuse or drop a correct answer.
2. Name the **first** place where it went wrong:

| First wrong thing | Cause is in | Look at |
| --- | --- | --- |
| The fact is missing, unclear or contradictory in what the model was shown | Data | `context/__init__.py`, `Gate.catalog_names`, tool results from `tools/` |
| The answer was right, but it was refused, or the sent reply or saved booking was not | Code | `_parse_action` in `model_gateway/__init__.py`, `runtime`, `reply`, `tasks` |
| The model had no tool or argument to say it, or its meaning is unclear | Contract: read `tool-design` | `docs/agent-v3/V3_TOOL_CONTRACTS.json` |
| The fact was there but was ignored, or two texts disagree | Context: see the table below | `INSTRUCTIONS`, context and contract read together |
| Data, code, contract and context are fine, and the model still misread | Instructions, or a limit of the model | `INSTRUCTIONS` in `model_gateway/__init__.py` |
| Linka asks for it, but no tool or stored fact provides it | A missing capability, for the owner to decide | The contract, and `text_status` in the crosswalk that `linka-agent-rules` explains |
| The expectation follows a rule that a later decision replaced | The evaluation, not the agent | `linka-agent-rules` |

Paths are under `backend/app/agent_v3/`.

   Compare the failed step with sections 3 to 5 of `docs/agent-v3/ARCHITECTURE_SPECIFICATION.md`. It may already require what the code leaves out, and then the fix is to follow it, not to design something new. After a correction or a side question, section 5.3 of the Business Logic says which facts must be checked again and which must stay.

3. Look for the same cause in the other saved conversations, **including those that passed**, and in the pilot cases that take the same path. Write the count: "2 of 22 conversations", not "sometimes".
4. **Read ahead.** Follow the code from the failed step to the end of that conversation, and list what would stop it next.
5. Decide how serious it is with the critical failures in section 7 of `docs/agent-v3/ACCEPTANCE_PLAN.md`. One critical failure is enough to act. For anything else that was seen once, the saved data must prove a fault in data, code or contract. Otherwise it may be chance: record it and leave it.

No proven cause, no fix. Say "not known yet" and what would show it.

### When the cause is in the context

| Sign | Likely problem | Repair |
| --- | --- | --- |
| Two instructions, or an instruction and the contract or data, disagree | Clash | Remove or correct one. Do not add a third |
| The fact is present and ignored | Lost among other text | Move it next to what it belongs to, or shorten what surrounds it |
| Text that has nothing to do with the question shapes the reply | Distraction | Remove it |
| An earlier reply is used as proof of a fact or a booking | Wrong source (SEM-04) | Take the fact from a verified result |

The context is limited on purpose (SEM-04). It holds the clinic's active names with references, and tools supply the rest. A list that does not fit is left out whole and named in `search_only` (`docs/agent-v3/DECISION_LOG.md`, 23 December 2026).

## 2. Choose where to fix it

MOD-04 sets the order: contract, tool clarity and context first, and an honest verdict on the model only when those are proven right. Take the first level that removes the cause:

1. **Data:** show the fact clearly, in the entry it belongs to.
2. **Code or contract:** let code do what is certain (compare, count, record, resolve dates), or give the model a field for what it cannot express.
3. **Instructions, last.** Their effect on the model cannot be tested for free, and each one can change every other reply. Replace or shorten a sentence before adding one, and do not pile up conditions for one model or one test sentence. A product rule never lives in the instructions alone: the backend enforces it (Business Logic, section I10). Raise `PROMPT_VERSION` when they change.

The contract, `V3_TOOL_CONTRACTS.md`, the registry, the instructions and the FakeModel replays describe the same behavior. Change them together.

If the same cause has already been fixed twice and came back, stop patching and propose a simpler design to the owner.

## 3. Write the general rule

One sentence with no example from the failed conversation: "A nested argument is read when it arrives as text", not "accept P06's clock".

Then test the rule on paper with different cases: another service or tool, other wording or language, the details in another order, several requests in one message, one where it must **not** apply, and one that is ambiguous or belongs to reception. If it fails one, it is too narrow or too wide. If you can only state it by naming words the customer used, it is overfitted: go back to step 1.

## 4. Predict before you change anything

Write one entry per change in the pull request description:

```markdown
### F1: <short title>
- Cause and evidence: <what, seen in N of M conversations, run and case IDs>
- Linka rule: <ID or document section that says what should happen>
- General rule: <one sentence>
- Level: data | code | contract | instructions
- Change: <before and after; exact text for instructions>
- Should fix: <case IDs>, confidence <high | medium | low>, because <reason>
- Could break: <at least two cases that work today and depend on the same thing>
- Free test: <what would show it, or "none">
- Result: <filled in at step 5>
- Verdict: kept | revised as F<n> | reverted, because <reason>
```

Case IDs belong in this record and in tests, never in the agent.

One cause per change and one commit per change, so that one can be reverted alone. Keep the change small.

## 5. Try it for free, then keep or revert

1. **Write a failing test for the rule first** (`test-driven-development`), with cases that are not the failed conversation. Commit the tests alone and let CI show them failing, then commit the fix. The test stays, so the failure cannot come back unseen.
2. **Replay the saved answers** that touch the change, with the old code and then with the new code. The report keeps the full `output` of a refused answer, and accepted calls in `tool_calls` after they were normalized. Pass them through `OpenRouterGateway._parse_action` or the contract validation, and compare. Check the baseline first: the old code must give the same result as the saved run, or the difference must be explained by a change made since. A run before 30 December 2026 holds answers of Muse in another envelope: replay its `tool_calls` and reply texts, not its raw `output`. There is no command yet that replays a whole saved run, so say which answers were replayed.
3. **Run the offline suites.** They need the backend dependencies, and the second needs the disposable `linka_w1_test` database. CI runs both on every pull request, so use its result when they cannot run locally.

   ```bash
   # from the repository root, with PYTHONPATH=backend:.
   python -m unittest discover -s tools/agent_v3_eval/tests
   # from backend/, with PYTHONPATH=.:.. and the W1 setup in .github/workflows/ci.yml
   python -m pytest -q ../tools/agent_v3_eval/integrated
   ```

   Compare the **recorded bookings** as well as the replies.
4. **Always get a code review of the final diff**, also when every test passes and the change looks small: follow `requesting-code-review`. Fix what it finds with a test that fails first, then repeat 2 and 3.

| What you see | Do |
| --- | --- |
| Something that worked is worse | Revert or revise. Do not add another rule to cover it |
| The target did not improve | Revert. The cause was wrong: back to step 1 |
| The target improved and nothing is worse | Keep |
| The free test cannot show it | Keep it on the branch, marked **not measured** |

**What the free tests cannot show.** FakeModel follows a script, and a replay plays old answers through today's code. Neither says how the model reacts to new instructions, new context or a new field. After an answer that changed, the rest of that conversation is unmeasured: the later answers and customer messages were written with the old one in view. Never call such a change "fixed".

To measure it, propose one run to the owner and wait. State the scope (`first_two` before `all_text`, always after a change to the gateway, instructions or contract), the expected cost, the ceiling, and the result that would mean revert. After the run, fill in every Result and Verdict against the prediction. One run is one sample: say so when a result is close.

## Report

Check every claim with `verification-before-completion` first. For each change: cause, level, what improved, what got worse, kept or reverted, and what is not measured. State whether the merge deploys: Railway watches `/backend/**`. Update `docs/agent-v3/SESSION_HANDOFF.md` as `AGENTS.md` asks.

## Stop when you think

| Thought | Instead |
| --- | --- |
| "I'll add a sentence to the instructions for this" | Data and code first (step 2) |
| "A small word check would catch it" | Forbidden. Fix the data, the field or the rule |
| "The failed case passes now, done" | Look at the ones that worked before, and at the next step of this one |
| "I'll fix these five together" | One change each, or you cannot tell what broke |
| "The replay passed, so the model will do it" | The script did it. Mark it not measured |
| "All tests pass, no review needed" | Review every time (step 5) |
| "A quick paid run will tell" | Finish every free test, then ask |
