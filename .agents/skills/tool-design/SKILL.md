---
name: tool-design
description: Use before changing an Agent V3 tool description, input schema, result or error code in the 13-tool contract, or when the model picked the wrong tool, sent arguments that were refused, or could not recover from a tool error.
---

> Adapted for Linka from `tool-design` in [Agent Skills for Context Engineering](https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering) (MIT License, see `../CONTEXT_ENGINEERING_LICENSE.txt`). Changed: reduced to what applies to a fixed 13-tool contract. Advice on MCP naming, general-purpose shell or file tools, and agents that rewrite descriptions was removed.

# Design an agent tool

A tool is a contract between code that is certain and a model that is not. The model sees the name, description and input schema, and nothing else. What is ambiguous there becomes a wrong call.

Linka's documents decide what is right. Find the rule with `linka-agent-rules`. This file only says how to work.

## Boundaries

- The surface is exactly 13 tools. Adding, removing or merging one, or widening what one may do, is an owner decision (`linka-decision-workflow`).
- The model never passes SQL, an arbitrary method or a raw database ID (Business Logic, section 14, and SEM-03).
- The backend enforces permissions, prices, coverage and consent (CORE-03). A description explains them and is never the only guard.
- The model has no billing choice: no coverage choice and no package reference (BL-A02).
- Keep the schema as small as the job needs (MOD-03). Patterns are for structure: references, dates, digits. No enum or word list stands for what customers say (CORE-02).

## Check the tool against these questions

1. **What and when.** Does the description say what the tool does, when to use it, and when to use another one? If two tools fit the same request, say which one wins. A complaint is such a request: `create_support_request` and `handoff_to_reception` both accept it.
2. **Every argument.** One meaning, a type, a format, and what to send when the value is unknown. Can the model really have this value at that moment? A reference that it was never shown will be invented.
3. **Same thing, same shape.** A date, clock or reference has one form in every tool. If one tool returns a value that the next one takes, the forms must match, or the next call is refused.
4. **Everything it must be able to say.** A field for each fact that matters, such as a declined package device (BL-A13), and no two fields that can contradict each other.
5. **Nested values.** Tool schemas guide the model and do not guarantee its answer. The model may send an object as JSON text or omit a nullable value. The gateway repairs these two forms and refuses every other mismatch. Keep nesting shallow, and test each nested argument.
6. **Results.** Only what the next decision needs, with the references for the next call. A field that must not reach the customer should not be there.
7. **Errors.** Each one says what was wrong and what to change, with its own `error_code`. In a read or a plan, an unknown reference returns `reference_not_found` and the model may correct it. A write with one is refused. Changed terms need a fresh display and a new approval. A timeout, an invalid call or an unsupported operation fails closed to reception (`docs/agent-v3/ARCHITECTURE_SPECIFICATION.md`, section 5).

## Changing the contract

The same behavior is written in several places. Change them together:

- `docs/agent-v3/V3_TOOL_CONTRACTS.json`, the source that the gateway sends to the model,
- `docs/agent-v3/V3_TOOL_CONTRACTS.md`,
- the handler in `backend/app/agent_v3/tools/registry.py`,
- `INSTRUCTIONS` in `backend/app/agent_v3/model_gateway/__init__.py`, when they mention the tool,
- the replays in `tools/agent_v3_eval/integrated/test_pilot_replay.py`.

`tools/agent_v3_eval/tests/test_v3_scope_reset_contract.py` and `test_model_gateway.py` check the contract offline. They show that a call is accepted, not that the model will choose it. Follow `fix-agent-failure` for the prediction, the free tests and the review, and mark the effect on the model as not measured until the owner runs a pilot.
