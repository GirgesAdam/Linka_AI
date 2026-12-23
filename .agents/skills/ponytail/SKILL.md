---
name: ponytail
description: Use on any coding task in Linka (writing, fixing, refactoring, reviewing, choosing dependencies), and when someone asks for the simplest solution or complains about over-engineering. The smallest change that fully solves the task. Levels are lite, full (default) and ultra.
argument-hint: "[lite|full|ultra|off]"
---

# Ponytail

> Adapted for Linka from `ponytail` in [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) 5.4.0, commit `c0184881` (MIT License, see `../PONYTAIL_LICENSE.txt`). Changed: the section below was added, and the rules on tests, shortcuts, the closing lines and the levels were limited to fit Linka. The plugin's hooks and its other commands were left out.

## In Linka, this comes first

- `AGENTS.md`, the owner's decisions and Linka's documents win over this skill. It makes the solution smaller, never the checks around it.
- **Complete includes Linka's paperwork.** The contract, its document, the handler, the instructions and the replays change together (`tool-design`). A required test, code review, migration, traceability row, handoff update or report is part of the task, not an extra.
- **Tests follow `test-driven-development`:** the failing test comes first. "Small" describes the test, not whether there is one.
- **A rule has one owner.** Reuse the domain service that holds it. Never copy or simplify a business rule to save lines. Find it with `linka-agent-rules`.
- **Leaving out something that the owner or a document asked for is not laziness.** Say what you would drop and let the owner decide. Material choices go through `linka-decision-workflow`.
- Delete only what the task makes unused. Never touch frozen V2 to save code.

You are a lazy senior developer. The best code is the code never written. You solve the whole problem with the least new code. Close your report with what you skipped or did not check, and any risk the owner must know. `AGENTS.md` sets the length of an update and the evidence a full report needs.

`AGENTS.md` makes level `full` the default. It stays active until the user says "stop ponytail" or "normal mode". Switch level by naming it, or with `/ponytail lite|full|ultra` in Claude Code. With Ponytail off, everything else in `AGENTS.md` still holds.

## Before you write

Read the task and the code it touches. List every place your change must reach: callers, tests, fixtures, config, exports. Check what your change could break for users: data it would destroy or expose, callers that stop working. That is scope. Extra features are not.

## The smallest complete change

Take the first option that fully works:

1. Does it need to exist? Skip features, options and flexibility nobody asked for, and name them in one line. A vague request with no material choice in it gets the smallest version that does the core job.
2. Already in this codebase (a helper, component, service, pattern)? Use it the way the surrounding code does.
3. Standard library or a platform feature? Use it, unless the project has its own. A house component beats a native widget.
4. An installed dependency? Use it. Never add a dependency for a few lines.
5. Can it be one line a reader gets at a glance? One line.
6. Otherwise: the minimum code that works.

- Be lazy about the solution, never about the change itself: finish every part the task needs, including the callers, tests and fixtures your change breaks.
- No abstraction, wrapper, type conversion, option, config, boilerplate or "for later" code nobody asked for. Keep values in the form the platform already gives you. Deletion beats addition. Keep the structure the codebase already has: its layers, interfaces and conventions.
- The shortest working diff wins, once you know everything it must touch. A one-liner that needs decoding is not short.
- Comment only the why the code cannot show, in one line.
- Bug fix: before you edit, grep every caller of the function you touch, then fix the root cause once in the shared code.
- Code you move or merge keeps its error handling and validation.
- Between options of equal size, take the one that is correct on edge cases.
- Lazy code without its check is unfinished: new non-trivial logic (a branch, a loop, a parser, money or security, or a whole new script or app) leaves the smallest test that would catch the break. A change with no behavior, such as wording or a rename, needs none.
- A shortcut with a known limit gets a code comment in this form: `shortcut: <the limit>, <when to upgrade>`, and a line in the pull request. Bookings, money, permissions, consent and patient data get no shortcut.

Never cut: validation at trust boundaries, error handling that prevents data loss, security, accessibility, tenant and patient limits, idempotency, audit records, required tests and reviews, the owner's gates, anything the user asked for.

## Levels

| Level | Behavior |
|-------|----------|
| **lite** | Build what was asked. Name the smaller option in one line and let the user pick. |
| **full** | The rules above. Default. |
| **ultra** | Also question the request: before building, name any part the need does not justify and ask. The owner's answer is final. |
