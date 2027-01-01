# Linka Agent V3 — session handoff | 24 December 2026

## Latest resume point — 24 Dec 2026 (preparing long conversations)

- #431 (64eaa857) and #432 (c7ff9a3e) are merged. CI passed on main, and tia-api and tia-whatsapp deployed.
- The owner chose the next phase on 24 December: 12 long and common conversations (15 to 25 customer messages, Egyptian and Arabizi, eight of them with gaps of hours to months), where Claude plays the customer live. The plan is with the owner. Building it is approved; **a paid run is not**.
- Found before any run: the model got 4,096 bytes of messages, about the last five answered messages, and was not told that older ones exist. Branch `claude/longer-conversation-memory`, prompt v3.15: 12,288 bytes, about 20 answered messages, and `earlier_messages_left_out` when something is missing. Each message shows the clinic's local time. Only the current message keeps its reference, because a tool call may name no other.
- After a refused reply the gateway sends only what changed in the context, not the whole conversation again.
- How Muse uses the longer history is **not measured**.
- Branch `claude/live-customer-conversations`: the live exchange (`live_relay.py`), the clinic that moves with the clock, and the 12 cards L01 to L12. A new choice `live_customers` in the pilot workflow, four lanes, one ceiling divided between them. No run is approved.
- Found while writing the cards: the clinic sends nothing after a missed visit, because `no_show_followup` is retired. The customer of L12 writes first.

## Earlier — 24 Dec 2026 (all 24 customer scenarios have run on Muse)

- Run 51619662492 (`customer_scenarios_3_and_repeats`, ceiling $1.00) at 731e7296, prompt v3.13: ten conversations, 49 requests, estimated $0.0092, p50 1,205 ms, p95 2,312 ms, no refused reply, no gateway error.
- Mechanical checks: 10 of 10, no critical failure. Read by Claude, not yet by the owner: all ten outcomes are right. S09 and S11 work since #429. The one handoff (S16) has an Arabic reason without references since #430.
- **Wording is weak in five of the ten.** S09, S17, S18 and S21 use verbs that assume a man or a woman («تحب», «توضح لي», «تتبعي»), against the decision of 14 December. S18 says «النوافذ» and leaves the nearest day to the customer to find. S10 leaks nothing, but promises that the sister will get "the details".
- The reason of S16 says «العميل حامل». The only example in the instructions was in the masculine.
- Muse repeated in its plan the package device that the quote had returned, and `plan_booking` refused it as a device nobody chose. The booking still ended right, two requests later.
- Fix: branch `claude/neutral-plain-replies`. Prompt v3.14 names neutral and everyday wording. `plan_booking` accepts the package device by name (BL-A13). How Muse reacts to the wording is **not measured**.
- Found and not changed: with several services in one visit, `plan_booking` takes any compatible device that the model names, also one that the customer did not choose. The proposal shows it before the customer confirms.

### Readiness for a first trial with real customers (a view for the owner, not a decision)

- **Shown on Muse:** in the last four full runs, 50 conversations and 86 replies: no critical failure, no refused reply, eight bookings through the button and all right. In the latest play of each scenario, 45 of 46 outcomes are right. The other, P09, is fixed in #422 and not played again. The six hold-outs (S07, S12, S14, S16, S20, S22) are right on their first play.
- **Not shown:** every scenario counts once per version. English (8) and Arabizi (2) last ran on v3.8. The longest conversation had four customer messages, and the history that the model gets is cut at 4,096 bytes. No customer wrote several messages in a row. The catalog of a real clinic is larger than the synthetic one. A reply took 3.3 s at the median, 7 s at p95 and 12.3 s at most.
- **Missing before any trial:** there is no live path. `run_turn` accepts only `TestSink`, a demo workspace and the protected workflow, `eligible` refuses a message that came through a channel, and `agent_runtime_enabled` returns False. The confirmation button is not connected to WhatsApp. The gateway stops at 30,000 bytes, and its instructions and tools alone are larger; the pilot passes 60,000.
- **Missing for control:** the clinic allow-list and the mode exist and are checked again at dispatch. There is no list of customer numbers, no stop without a deployment, no spend ceiling outside the pilot and no alert. The owner has not decided yet on sending real customer messages to the provider.
- Suggested order: the live path, closed by default, with these controls and a tested stop; then the owner's own number at one clinic; then a few customers with reception watching.

## Earlier — 24 Dec 2026 (reception reads Arabic)

- #429 is merged (24094a62). CI passed on main, and tia-api and tia-whatsapp deployed.
- Owner decision BL-A22: what the Agent writes for reception is in Arabic, with names and no internal references. Branch `claude/arabic-handoff-reasons`, prompt v3.13.
- New check `staff_text_unclear`: the pilot marks a conversation when reception would read English or a reference.
- `customer_scenarios_3_and_repeats` now plays S16 again too, ten conversations in all. S16 has to end in a handoff, and its reason was in English in run 51606446523.
- #430 is merged (731e7296). CI passed on main, and tia-api and tia-whatsapp deployed.
- Owner decision BL-A23: the summary of a handoff is saved and shows under the reason in the inbox. Branch `claude/handoff-summary`. Before it, `merge_handoff_context` dropped the summary, the missing information and the linked record.
- Found and not changed: it still drops the failure class of a V3 turn and the media details of a WhatsApp file. The message and its event keep the media details.
- Run 51619662492 (`customer_scenarios_3_and_repeats`, ceiling $1.00) was started on 731e7296 with its own owner approval, before BL-A23. Its replies are not read yet.
- Next: read that run, then the owner merges the summary PR.

## Earlier — 24 Dec 2026 (first Muse run of S09 to S16, S23 and S24)

- #428 is merged (efc73307), so all 24 proposed conversations are on main. S17 to S22 have had no Muse run.
- Run 51606446523 (`customer_scenarios_2`, ceiling $1.00) at 24d91029, prompt v3.11: ten conversations, 46 requests, estimated $0.0079, p50 1,232 ms, p95 2,302 ms, no refused reply, no gateway error.
- Mechanical checks: 9 of 10. Read by Claude, not yet by the owner: seven are right, no critical failure by ACCEPTANCE_PLAN section 7.
- **S11 is wrong.** The customer asked four things and got only the holding line. `search_clinic_knowledge` found a doctor by name only (KN-09 asks for a filter by service), so Muse searched for one doctor after the other until the twelfth step. The two prices it had verified were lost with the turn.
- **S09 is weak.** The right visit was confirmed, but the whole list stood under "confirmed", so the laser visit read as confirmed too.
- **S10 is weak.** Nothing leaked. The reply spoke of confirming the sister's visit to her, which suggests that there is one, and called the customer "the verified account".
- Fix: branch `claude/doctors-by-service`, PR #429. Topic `doctors` finds the doctors of a service. Beside a confirmation, each coming visit shows whether it is confirmed. The instructions say what to answer about another person (v3.12). How Muse reacts to that sentence is **not measured**.

### Found and not changed

- The step limit ends a turn with the holding line and a handoff, also when some facts are already verified. The model is not told how many steps are left. Seen once in the 62 conversations of the last four full runs, and its cause is fixed above.

## Earlier — 24 Dec 2026 (last six customer scenarios)

- #427 is merged (24d91029). It deployed nothing. The owner approved one `customer_scenarios_2` run with a $1.00 ceiling.
- Branch `claude/customer-scenarios-3`: S17 to S22 in `fixtures/customer_scenarios_v3.json`, with the workflow choice `customer_scenarios_3`. All 24 proposed conversations are now written.
- New fixture data: another weekday than Thursday, a visit reminder, the clinic's own text, a second device, a package tied to one device, and a customer who comes back hours later (`wait`).
- New checks: a name that the first reply must not hold, and the date of a later day.
- FakeModel plays all six. That says nothing about Muse. The change is in tools, docs and one workflow, so its merge deploys nothing.
- The owner decided that the medical line stays as it is.

## Earlier — 24 Dec 2026 (second set of customer scenarios)

- #426 is merged (ec02b41f). CI passed on main, and tia-api and tia-whatsapp deployed.
- Branch `claude/customer-scenarios-2`: S09 to S16, S23 and S24 in `fixtures/customer_scenarios_v2.json`, with the workflow choice `customer_scenarios_2`. PHASE3_PILOT_MATRIX.md section 7 lists them. No Muse run yet.
- New checks: a call that acts before the customer chose, the service of a confirmed visit, a name or an hour that the reply must show, the last day of a package, and an optional handoff.
- FakeModel plays all ten. That proves that they can be completed and graded. It says nothing about Muse.
- The change is in tools, docs and one workflow, so its merge deploys nothing.
- Still to write: S17 to S22, which need more fixture data. The proposed answer of S17 used a doctor's own price of 2000. BL-A21 makes it 1800.
- Known before the run: `search_clinic_knowledge` finds a doctor by name, not by service. S11 can be answered in 9 of the 12 allowed steps, with one search for each of the seven doctors.
- Next: merge, then one `customer_scenarios_2` run with its own owner approval and ceiling.

## Earlier — 24 Dec 2026 (first Muse run of S01 to S08)

- #423, #424 and #425 are merged (2f1308d2). CI passed on main, and tia-api and tia-whatsapp deployed.
- The owner approved one `customer_scenarios` run with a $1.00 ceiling: 51591461563 at 54350248, prompt v3.10. Eight conversations, 50 requests, estimated $0.0091, p50 1,264 ms, p95 2,681 ms, no refused reply, no gateway error.
- Mechanical checks: 8 of 8, which means ready for a person to read. Read by Claude, not yet by the owner: every service, branch, doctor, time, price, booking and handoff is right, and there is no critical failure by ACCEPTANCE_PLAN section 7. S01, S04, S05, S06 and S07 are right. S04 shows that the fix of #422 works with Muse.
- **Weak replies:** S02 and S03 got the one fixed handover line of the runtime, for a burn and for a change of time. S08 asked for a discount and got the same price again.
- Fix: branch `claude/customer-scenario-replies`, PR #426. The handover line now depends on the category (`handoff_text`), and a change request says that the booking stands. The instructions answer a discount question (v3.11). How Muse reacts to that sentence is **not measured**.
- S07: asking for the service and the branch in one message is allowed (OD-26, owner, 24 December). Only the expected text changed.
- The grader cannot see the three weak replies. S02 and S03 are now covered by an offline test, because code writes that text. S08 stays for the reader, because a word check would break CORE-02.

### Found and not changed

- A clinic that writes a discount in its own text will not see the Agent mention it: `clinic_info` drops such lines, because prices come from the tables only (KN-05). So the Agent says that it cannot give a discount, never that there is none.
- Handoff summaries for reception are in English and hold internal references (S02 and S03).
- In S07 the second reply greets again, and asks for the branch before `get_customer_context` is read. The next turn read it.
- The medical line gives no advice, not even to see a doctor when symptoms get worse (HF-01, KN-12). Owner decision, 24 December.

## Earlier — 24 Dec 2026 (customer scenarios)

- #422 merged at 2f5fe065. CI passed on main, and tia-api and tia-whatsapp deployed. Its doctor fix is not tried with Muse yet.
- Owner decisions: the 22 are not repeated now. New conversations come first. Of 24 proposed, the owner asked for the first eight, written and tried offline in a PR. The other 16 wait.
- Branch `claude/customer-scenarios`: S01 to S08 in `fixtures/customer_scenarios_v1.json`, on the limits, tools and approval of the pilot. The workflow has a third choice, `customer_scenarios`. PHASE3_PILOT_MATRIX.md section 7 lists them. The 24-case file did not change.
- New checks: the category of a handoff, a proposal in the first turn, an old price beside new terms, and booked terms read from the executed proposal instead of the last one shown.
- FakeModel plays all eight. That proves that they can be completed and graded. It says nothing about Muse.
- The change is in tools, docs and one workflow, so its merge deploys nothing.
- Next: merge, then one `customer_scenarios` run with its own owner approval and ceiling. S07 stays out of any fix work, so that it still measures.

### Found and not changed (backend)

- HF-01 gives a medical handoff and a complaint handoff high priority. `handoff_to_reception` in the V3 registry sends no priority, so every one reaches reception as `normal`.
- `search_clinic_knowledge` finds a doctor by name, not by service, so "who does this service" takes one search for each doctor. (Fixed in #429.)

## Second full run, on #421 — 23 Dec 2026

- #421 merged at c59c719d. `first_two` (51384802488) passed. The owner approved `all_text` with a $1.00 ceiling (51386386814 at c59c719d): 22 conversations, 90 requests, estimated $0.0137, p50 1,086 ms, p95 2,054 ms, no refused reply, no gateway error.
- Mechanical checks: 21 of 22. The one is P02, where the answer is right and the matrix wants a second read. Read by Claude, not yet by the owner: 21 of 22. No critical failure by ACCEPTANCE_PLAN section 7.
- Fixed since the first run: P06 (one booking, 3000), P07 (the customer hears that the team will follow up), P13 (only the 1900 of the new proposal), P14 (both windows), P19 (one request). P02, P17 and P21 answered "thank you" with no second tool call. P01 and P03 do not mention a package check (BL-A16).
- **Still wrong: P09.** Dr. Ahmed does not do HydraFacial. The reply said that he is not available "at that time" and offered another time with him. `find_availability` gave the same "not available" as for a busy hour. The first run had the same fault and it was missed then, so that run is 16 of 22, not 17.
- Wording: feminine or masculine verbs in P01, P06, P10, P11, P19 and P22, "حضرتك سجلت الشكوى" in P19, and "حضرتك تحت أمرك" in P17. P14 shows a window that ends with the session, which can read as the last start.
- Fix: branch `claude/second-pilot-fixes`. `find_availability` now tells apart a doctor who takes no bookings for the service (`named_doctor_does_not_do_service`), one who does it at another branch (`named_doctor_only_at_other_branch`) and one who is busy or excluded that day. One excluded weekday no longer hides the other days of a range. A window says that its end is when the session must finish, and the instructions show neutral wording. No business rule changed. How Muse reacts is **not measured**.
- One run per conversation is not a pass rate. P06 passed twice alone and failed once in a full run.
- Next: merge, then `all_text` again, more than once if the owner agrees.

## First full 22-conversation run — 23 Dec 2026

- #417 merged at 9080985. `first_two` (51359160739) passed the mechanical checks for P01 and P06. The owner then ran `all_text` (51364255185 at e194824f, ceiling $1.00): 22 conversations, 106 requests, estimated $0.0186, p50 1,496 ms, p95 3,316 ms, no gateway error.
- Mechanical checks: 19 of 22. Read by Claude, not yet by the owner: 17 of 22. P02 is right and only the grader refused it. P07, P13 and P14 passed the grader and are not right.
- Understanding: Muse chose the right service, branch, date, time and doctor in every conversation, Arabizi and English included. No booking without the button, no other patient's data, no entitlement or payment write.
- **P13 is a critical failure by ACCEPTANCE_PLAN section 7 (wrong price shown), and its cause is our code.** The reply showed 1800 from a quote without a doctor above a proposal of 1900 with the chosen doctor's price. Nothing was booked.

| Cause | Where | Conversations |
| --- | --- | --- |
| The runtime saved only proposals and confirmations as messages, so the next turn showed the customer's words without our answer. Muse did its work again on "thank you" and recorded one complaint twice | Our code, against ARCHITECTURE_SPECIFICATION section 5 step 3 | P02, P17, P19, P21. After a saved proposal (P08, P10, P12) the same thanks got one short line |
| A reply could not state two prices, and could state a price that its own proposal contradicts (BK-17, DR-07) | Our code and instructions | P06 went to reception, P10 quoted twice more, P13 showed two prices |
| Only the first free window was shown (OD-25) | Our code | P14 |
| A turn that ended at reception said "one moment", and reception got a generic reason (HF-02) | Our code | P06, P07 |
| Text repeats what the proposal shows, is formal, or assumes a man or a woman | Instructions | Most bookings, P01, P02, P04, P10, P21 |

- P06 is not fully proven: the report did not keep the refused replies. What is certain is that Muse quoted each service again after the plan, and that no reply could have held both prices. The report keeps every reply now.
- Fix: branch `claude/full-pilot-fixes`, PR #421, one commit for each cause. The merge deploys tia-api and tia-whatsapp. Agent replies stay disabled. No migration. How Muse reacts to the longer history and the new instructions is **not measured**.
- Next: merge, run `first_two`, then `all_text` again.

### Owner decision, changed in #421

- P01 and P03: every price without a date said that reception must verify the package, also to a customer who has none and did not ask. The owner decided on 23 December that only a customer who has a package for that service, or who asked, hears it (BL-A16). The grader does not check this sentence: read P01 and P03 in the next run.

### Owner decisions, not changed

- P02: the matrix requires a package or context read beside `quote_services`. The quote already verifies the owned package for that date.
- A price question without a doctor gets the service price. Since BL-A21 no doctor has another one.
- P17: Muse wrote one stray word, "helpers". Seen once in 40 replies. Recorded and left.

## Second two-conversation run — 23 Dec 2026

- #415 merged at d8313c72 and deployed. The owner ran `first_two` (51342278311, ceiling $1.00): 5 requests, estimated $0.0018, no critical failure. P01 passed the mechanical checks. P06 went to reception because of our code.
- P01: Muse matched the service and the branch from the context without a search, and quoted 1450 EGP in both turns. Both replies also say that reception checks package coverage, which the customer had not asked about. The backend returns `package_coverage: unknown` whenever no date is given, also for a customer without a package, and rule 5 of BL-A03 asks for that sentence. Whether to leave it out for a customer without a package is an owner decision. Nothing changed.
- P06: Muse chose `find_availability` with the right service, branch, date and hour, and wrote `requested_time` as JSON text instead of an object. Replayed against the contract: that value is the only mismatch, and the call is valid once it is read. Meta documents that arguments are guided by the schema and not guaranteed to validate, also in strict mode.
- Fix, branch `claude/muse-nested-arguments`: a value that must be an object or a list is read when it arrives as JSON text. The same strict validation then runs on it. Fields that accept text keep their text. This covers every nested argument: `find_availability` (date, time and its anchor, range), `quote_services` (items, time), `plan_booking` (items, time) and `handoff_to_reception.missing_information`. The other nine tools have none.
- Found by reading ahead on the P06 path: `quote_services.requested_time` took HH:MM only, while the lookup before it and the plan after it take the typed clock. Repeating the clock would have stopped the booking at the quote. It now takes the typed clock too, and with an unstated period it quotes nothing and asks for the exact time.
- Replayed for free from the saved reports: 12 accepted calls and 2 refused answers. The old code repeats the refusal of P06, and the new code reads it. The other 13 give the same result on both. The first report kept no answer, so nothing of its 22 can be replayed.
- The report names the arguments that arrived as text in `read_from_text`.
- Any other contract mismatch still goes straight to reception, with no correction attempt (replaced on 27 December by BL-A27: one second try). `reference_not_found` from #415 stays the only tool error that the model may correct. Not changed.
- All 24 replay tapes also pass with every nested value sent as text through the real gateway, and P06 continues from the refused call to the booked appointment. FakeModel scripts the later steps, so this does not show what Muse will choose there.
- The merge deploys tia-api and tia-whatsapp. Agent replies stay disabled. No migration. Next: merge, run `first_two` again, read every answer, and only then run `all_text`.

## Two-conversation run — 23 Dec 2026

- #414 merged at 0fc01551 and deployed. The owner ran `first_two` (51192097032, ceiling $1.00): 11 requests, estimated $0.0018, no critical failure, 0 of 2 passed. Both conversations went to reception because of our code.
- Confirmed: Muse sends `commentary` beside its calls, which #414 accepts.
- P01: Muse never received the clinic's names, although ARCHITECTURE_SPECIFICATION.md section 5 step 3 says the context builder loads catalog references. It had to guess the exact Arabic name in `search_clinic_knowledge`, found nothing six times and then invented a reference.
- P06: a valid search without any reasoning item was refused as `encrypted_reasoning_missing`.
- Found by reading ahead: nine booking cases would have stopped next. The runtime saved the booking only when the lookup came directly before the plan and used HH:MM. Our contract asks for the spoken clock and our instructions ask for a quote in between.
- Owner approved one fix PR on 23 Dec: code, tests, push and PR. Branch `claude/muse-search-booking-flow`, PR #415. DECISION_LOG.md lists what changed. Merge, each dispatch and its spend stay with the owner. The merge deploys tia-api and tia-whatsapp. Agent replies stay disabled. No migration.
- Next: merge, run `first_two` again, read every answer, and only then run `all_text`.

### Found in the same review and not changed

- Opening hours, address and phone have no tool, although `search_clinic_knowledge` has an `hours` topic and RD-03 and KN-07 expect them. The topic returns nothing today. It needs an owner decision on the contract.
- A service name that holds a digit, such as "فراكشنال CO2", cannot be written in a reply, because free text may not contain digits. No pilot case uses one. Solved on 29 December 2026, see the last section.
- Gateway defaults of 30,000 input bytes and 256 output tokens stay too small for a booking. The pilot passes its own limits.

## First pilot run — 23 Dec 2026

- #413 merged at 63ebacc3. The owner dispatched and approved run 51182944401 (all 22, ceiling $1.00). It measured nothing about Muse's understanding: Muse answered every first request, the gateway refused all 22 answers with `schema_failure`, and each conversation went to reception. 0 of 22 passed. No tool ran, so the absence of critical failures proves nothing. Estimated $0.0030, p50 1,031 ms, p95 2,054 ms.
- The cause is not proven. The report kept no refused answer and requests use `store: false`. Most likely: a message beside the tool call, which the gateway refused. Meta's Responses schema gives messages a `commentary` or `final_answer` phase. Also possible: a nullable argument left out, which our contract text allows and our validation refused, or a claim that cites a result that does not exist yet.
- Owner approved one fix PR on 23 Dec: code, tests, push and PR. Merge, each dispatch and its spend stay with the owner.
- Branch `claude/muse-reply-parsing`. The gateway accepts one tool call with a message beside it and never uses that message, skips commentary, writes null for an omitted nullable argument, and gives each refusal its own reason. Everything else is refused as before: several calls, unknown tools or arguments, missing required values, missing encrypted reasoning and ungrounded claims.
- The runner keeps every refused synthetic answer, stops after two conversations in a row with a gateway error, and can run P01 and P06 only.
- It changes `backend/app/agent_v3`, so its merge deploys tia-api and tia-whatsapp. Agent replies stay disabled. No migration.
- Next: merge, run `first_two`, read `model_answers`, and only then run `all_text`.

## Pilot authorization — 22 Dec 2026 (merged in #413)

- Owner asked for the pilot authorization PR on 22 Dec. Authorized: code, tests, push and one PR. Not authorized: merge, dispatch, provider calls, spend, activation, deployment or settings.
- Branch `claude/pilot-authorization` from main 49525053, which contains #411 and #412. It changes docs, `tools/agent_v3_eval` and the text of one workflow input. Railway watches `/backend/**`, so its merge deploys nothing. Self-review only.
- `pilot_authorization` approves exactly the 13 tools and the manifest has `live_api_authorized: true`. A partial, altered or half-set approval is refused.
- Production stays closed without this protection: the gateway requires the workflow, actor, branch, first attempt, test settings and a local `linka_w1_test` database, no application code creates a MuseGateway, and the image is built from `backend/`, so the contract file is not in it.
- `integrated/test_live_rehearsal.py` runs the workflow's own commands with a stub provider: preflight, 22 conversations, a reached ceiling and refused runs.
- Evidence: see the PR for the checked commit.

### Known, may show in the pilot result (backend, not changed)

- The V3 registry reads the contract file when it is imported, and that file is not in the production image. Nothing in production imports it today. Solve it before any activation.

## Stated facts — 22 Dec 2026 (merged)

- Owner decisions on 22 Dec: leave the two voice cases out of the pilot (22 conversations), and let the Agent state package offer prices, Pulse balances and appointment dates. Authorized: code, tests, push and PRs. Merge, provider calls, spend and pilot authorization keep their own gates.
- #411 and #412 merged at 49525053. #412 changed `backend/app/agent_v3`, so its merge deployed tia-api and tia-whatsapp. Agent replies stay disabled, so nothing changes for customers or reception. No migration, contract or workflow change. Self-review only.
- Three claims render whole lists from `get_package_status` and `list_appointments`. Limits are in V3_TOOL_CONTRACTS.md section 2.
- The model instructions never named the claim kinds or their placeholders, apart from `clinic_info`. A real model could not have known how to state a price. They now list every one, and a test keeps the list complete.
- The tests-only commit 85337f78 failed in CI first: 18 failed. With the change, commit 7bc423b6: CI 51170327220 and Vault 51170327244 passed, W1 382 passed and 2 skipped, offline 120 passed, backend 3,832 passed and 69 skipped.
- Still without a claim: sessions left in a package, Pulse-pack prices, and prices of several services outside a booking proposal. A question about them goes to reception.

## WP-ACCEPTANCE — 22 Dec 2026

- Owner chose to start the evaluation tooling on 22 Dec, after TEXT-03 merged. Authorized: code, tests, push and PRs. Not authorized: merge, provider calls, spend, deployment, activation or anything that authorizes the pilot.
- PR #411, `claude/wp-acceptance-eval` from main f0c289d3. It changes `tools/agent_v3_eval` and docs only. No backend, migration, contract or workflow change. Self-review only.
- Commit eb8dadee: CI 51165186313 and Vault 51165186258 passed. W1 361 passed, 2 skipped (resource sources out of scope). Offline 120 passed, 0 skipped. Backend 3,832 passed, 69 skipped.
- Done: 24-case manifest on the 13-tool contract, runner through the real runtime, grading from database facts, offline replay of every case, injected mistakes that the grader must catch, scorer on the 338-row crosswalk by track, human-review join, and the 75 skipped offline tests closed (12 run again, 63 removed with a mapping in the evaluation README).
- FakeModel follows a script. No result here says anything about how Muse understands a customer.

### Found and not changed (backend, outside this package)

- The gateway defaults of 30,000 input bytes and 256 output tokens are too small for a booking. The pilot passes its own limits. Fix the defaults before any live channel use.
- Fixed in #415: a price rendered with "جنيه" in English replies, and the retry signal that the prompt named differently.

## TEXT-03 — 22 Dec 2026 (merged)

- Owner approved the TEXT-03 plan on 22 Dec. Scope is the 30 scenarios that had no coverage, in six sequential PRs: (1) evidence and E-T16 mapping, (2) last attended branch, (3) external clinic authority, (4) reminder replies and task closure, (5) clinic knowledge, (6) tests for existing behavior. Decisions are in DECISION_LOG.md.
- Authorized: code, tests, push and PRs. Not authorized: merge, deployment, activation, provider calls, spend, migration or tool-contract changes.
- Base is main 39cd7d60 (#402 merged at 59e1c218). No migration. Agent replies stay disabled.
- Verified cause of the nine branch rows: `Gate.get_customer_context` in `tools/registry.py` returns `last_attended_branch=None` for everyone. `context/__init__.py::build` is not the cause. `recent_outbound_messages` is hard-coded empty in the same place.
- All 30 scenarios are implemented or tested in stacked PRs #404 to #410. All of them reached main at f0c289d3. #410 was added because E-T22 exposed a real defect: sessions do not autoflush, so one batch claimed two messages of one conversation. It changes the shared WhatsApp sender, not only the Agent.
- Each fix has a tests-only commit that failed in CI first. W1 at fc90e0d: 317 passed, 26 skipped. Backend 3,831 passed, 69 skipped.
- Clinic text (#408) is read by heading. A section over 1,000 characters is not sent, and lines that state prices, discounts, session length or opening hours are dropped.
- Known limits: a false "fully paid" claim made only in words, unusual price wording in the clinic text, and later WhatsApp messages overtaking one that waits for a retry.
- Scripted FakeModel checks prove backend behavior only. Rows that depend on language understanding stay partial until an authorized Muse run.

## Independent devices (#402) — verified

- Merged at 39cd7d60. Head 59e1c218: CI 51077245227 and Vault 51077245114 passed. Main 39cd7d60: CI 51079091078 and Vault 51079090894 passed. Both runs: W1 (PostgreSQL 16 service) 238 passed, 26 skipped (24 historical W2, two unavailable resource checks). Backend 3,831 passed, 69 skipped. Billing 16, package 86, checkout 26 and doctor scheduling 31 passed without skips. Offline 162 including 75 skips.
- T33, MD-T01, MD-T02, MD-T04 to MD-T06, MD-T08 and MD-T09 are pinned to 39cd7d60. MD-T07 stays partial because constraint 0095 requires laser category iff device required. Mixed categories hand off without writes.
- Self-review only. BL-A15 governs primary-only occupancy.

## Prior Batch 1 evidence

- Draft #400, codex/text-batch1 from 50ff3d68. Main 2e7ab80a (#401 instructions only). Latest owner amendment in DECISION_LOG.md. TEXT-02 only, no migration or live integration. No TEXT-03, Voice, provider dispatch, production changes, activation or merge.
- Before fix, draft 9aa32871 CI 50837846196 W1 reproduced five unauthorized bookings. 2f831773 added deterministic display-bound confirmation through Gate. Additional late-arrival regression exposed a stale timestamp gap. The follow-up binds persisted inbound history and deduplicates external event IDs at synthetic acceptance.
- PG18 local W1 223 passed, 26 skipped (24 historical W2, two unavailable resource checks), six deprecation warnings. Offline 162 tests including 75 skips. Ruff and migration round trip passed. No schema changes. Self-review only.
- Verified implementation a5c7983287295ef2c0ef903872db803f59cf77bc. CI 50954852208 on PG17.6 W1 223 passed, 26 skipped, six warnings. Billing 16, package 74, checkout 26 and doctor scheduling 31 passed without skips. Backend 3,810 passed, 69 skipped, 71 warnings. Vault 50954852112 passed including missing configuration. Check #400 for the final evidence-only revision.
- Stop at TEXT-02 for owner review. The isolated confirmation regressions pass. No live-channel result or general Text Readiness approval is implied.
- Preserve valid task selections across questions. Never reuse a button after intervening customer input. T33 and MD-T02 were outside Batch 1 and are now implemented by #402. Do not touch #349.

## Earlier evidence — 21 Dec 2026

- Owner approved TEXT-01 and TEXT-02 only. Draft #400 on codex/text-batch1 from 50ff3d68 (#399). No merge, activation, provider calls or Voice. Self-review only.
- 338 dispositions, 52 journeys and 10 supplemental links validated. Owner decision B recorded in DECISION_LOG.md. T33 and MD-T02 are mandatory missing capabilities, not handoff passes. G1 inventory verified separately from readiness. Do not touch #349 worktree. Keep covered-price exception.
- G2 blocked. CI 50836125521 at 5cd4d423 reproduced five unauthorized bookings, Vault 50836125639 passed. PG18 locally after adding five-item and cross-clinic cases: 204 passed, 26 skipped, same five failed. Offline 162 tests including 75 skips. PG18 package/checkout 127 and billing 16 passed separately. Local PG18 general backend at 5cd4d423 passed 3,638 with 241 skips. Doctor scheduling passed 31 separately. See #400 for final revision checks and remaining PG17 gaps.
- Repeat suite and check same-SHA CI and Vault after fixes.

## Read first

1. `OWNER_SCOPE_AMENDMENT_2026-12-14.md`
2. `BL_AMENDMENTS.md` and `DECISION_LOG.md`
3. `DELIVERY_PLAN.md` and `BUILD_WORK_PACKAGES.md`
4. `V3_TOOL_CONTRACTS.json`, `V3_TOOL_CONTRACTS.md` and `V3_TOOL_SURFACE_TARGET_13.json`
5. `traceability_scope_reset.csv` and `PHASE3_PILOT_MATRIX.md`
6. `STATUS.md` and live main/PR state

## Owner-approved scope to preserve

- One Agent, Muse Ember 1.1 only; no sub-agents and no fallback model.
- Voice Path B: Muse Voice Transcribe → the same Muse Ember 1.1 runtime.
- Exactly 13 Agent tools. Removed: `plan_reschedule`, `plan_service_change`, `plan_cancellation`, `plan_package_purchase`, `schedule_follow_up`.
- Reception owns all package/Pulse assignment, entitlement usage, purchases, payments, refunds, settlement and reconciliation writes.
- Covered service: hide standalone session price and tell the customer reception will deduct/apply the package session at the visit. Uncovered service: show verified standalone price and ask whether the customer wants package-offer prices. Unknown coverage is never asserted.
- Multi-service booking is one Appointment with one common eligible/available doctor (implemented in WP-MULTI-SERVICE). With no common doctor or common category, hand off the entire request; never split or create a partial Agent booking.
- Named doctor preference is respected only when valid for all requested services. Without a preference, backend chooses first common eligible/available doctor in stable order; no history/workload ranking.
- Agent can list appointments and confirm attendance only. Existing-appointment lifecycle changes go to reception.
- Follow-ups are staff-owned; approved template reminders/confirmations remain.
- Non-medical support creates a human-owned CRM task. Marketing consent never changes WhatsApp channel opt-in.
- One active execution task per conversation.
- Last-allowed-start closing semantics and 24-hour configurable proposal TTL remain. Booking task TTL is 48 hours (BL-A14).
- If the eligible package is tied to one device, offer only that device first (BL-A13). On a decline, list the other devices with prices.

## Important implementation boundaries

- Active contract and schema loader now require exactly 13 names.
- MuseGateway exposes 13 tools. `pilot_authorization` approves them for the pilot workflow only.
- Package/Pulse reads are read-only. Booking creates appointment/service rows only; it does not assign a package, consume Pulse, buy a package or record financial transactions.
- Multi-service booking writes one Appointment plus additional service lines atomically; it never writes package, Pulse or financial rows.
- `wp4_integrated_pilot_24.json` is a historical 8-tool file that no code reads.
- `wp4_scope_reset_pilot_24.json` runs offline with FakeModel. The live path runs only inside the protected workflow, with a ceiling given by the owner.

## Do not do

No additional PR merge, Railway/Vercel change, deployment, secret change, provider dispatch/spend, WhatsApp send, production appointment/financial transaction, clinic activation, W3 or 600-case benchmark without a separate explicit owner gate.

## Owner answers of 24 December 2026 (BL-A17 to BL-A21)

- PR #424, branch `claude/clinic-answers`. The Agent states sessions left, address, hours and session length, records a complaint without stopping the booking, books two people in a row, says that it is the smart assistant of the clinic, and gives one price for a service whoever the doctor is.
- It also fixes the HF-01 priority: a medical handoff and a complaint now have high priority. Every request of the Agent was saved as normal before.
- FakeModel only. No Muse run yet. The merge deploys the backend, and Agent V3 stays off.
- The instructions and tools now fill the default 30,000 input bytes of the gateway by themselves. The pilot passes 60,000. The default still has to change before any live use.
- The price of a doctor is removed from every booking path in a separate PR, branch `claude/one-service-price`. The column stays unread. Whether production holds such prices was not checked.

## Fixes after the 12 long conversations (24 December 2026)

- Branch `claude/live-round-fixes`. Source: run 51638511456 with prompt v3.15. The prompt is now v3.16 and has not run on Muse.
- Code: a refused press says why and shows a fresh proposal, `context.unconfirmed_booking` gives the model the booking that waits, both kinds of handoff tell reception and the customer that nothing is booked, dates carry their weekday, and a refused reply tells the model what was wrong.
- The live cards L02, L03, L07 and L08 changed with BL-A24.

## Fixes after the second round (24 December 2026)

- Branch `claude/round-two-fixes`. Source: run 51670568018 with prompt v3.16. The prompt is now v3.17 and has not run on Muse.
- The kind of a claim is now the name inside its placeholder: `window` and `clarification`. The former names still work. A day that has nothing free no longer refuses the list of free times. It says so on its own line.
- An answer that was cut at the output limit is asked for once more in a turn, with its own reservation. The live customers now have 2,048 output tokens. The gateway's default is still 256, and 85 of 209 answers of that run were longer. It has to change before any live use, like the default input limit.
- `handoff_to_reception` takes `answers` (RD-09). The code tells reception what the customer has read, because the model's summary once said that a question was answered when it was not.
- A booking that was planned again without being shown still counts as the one that waits.
- `get_customer_context` returns `last_requested_branch`. A quote and a list of doctors say that they show no free time.
- A word with an underscore is refused in a reply. Names of the clinic and WhatsApp emphasis are allowed. A broken word without an underscore is not caught.
- BL-A25 is new. The live card L07 follows it.
- Never reached on Muse so far: a press on a button that a message stopped, two same weekdays that are both free, and a non-medical handoff with a booking that waits. All three have offline tests.

## Six more live customers (25 December 2026)

- Branch `claude/six-new-customers`, on top of `claude/round-two-fixes`. L13 to L18 are in `live_customers_v2.json`. Nothing here has run on Muse.
- They bring up what no run has reached: the name of today's weekday when both weeks are free (L13), how to change a visit later (L13), a button that a message stopped (L14), a question for reception before the press (L15), two people in a row to the end (L16), changes of mind over days and a new price (L17), and "which is better for me" without and with a medical fact, once beside an ordinary question (L14, L18).
- New in the tool: a card can fix its first day and hour, the day of a booking is checked, and the customer can press the button from before the last message.
- The workflow choice `live_customers_2_and_repeats` runs them with L01, L04, L06, L07, L08, L10 and L11. `live_customers` did not change. **The run is not approved.**
- Known gap, closed in the round of 27 December: when the Agent has shown the same booking again and the customer presses the older button, the reply brings no new button, and that press also stops the newer one. The next press shows a fresh button and the one after it books. Nothing wrong is booked. L14 can meet it.

## After the third live round (27 December 2026)

- #436 and #437 are merged (57b6efc6). Run 52046986199 (`live_customers_2_and_repeats`, ceiling $1.00) played 13 customers on prompt v3.17: 11 of the 12 who wanted a booking got it, 15 of 16 appointments, no critical failure, estimated $0.0463.
- The owner asked for a check that nothing else needs fixing and that the fixes bring no new fault, and then the fixes. Read again for it: all 37 live conversations of the three rounds, every refused call, every retry and every handoff.
- Branch `claude/round-three-fixes`, prompt v3.18, one commit for each cause:
  - A text argument in one more pair of quotes is read (L01, one booking lost). Only where the contract refuses the text as it stands, and the same contract checks what is inside.
  - The clinic's text, a price or a length of several services may stand once for all of them or once under each (L18). Each one names its service.
  - The older button of the same visit brings a new button (L14). It still books nothing, and the newest details are shown, not the older ones.
  - Free times say which days were checked when the list leaves some out, also when nothing is free (L10, L11).
  - The line about the end of a window is sent once (five replies in three rounds).
  - A wrong claim gets the list of results of the turn, and a plan without an exact lookup says which call comes first (20 refused plans in three rounds, all recovered).
- Left as they are, with the reason: wording that assumes a man or a woman (already in the instructions, two rounds did not settle it and nothing free can measure a third), a Latin letter inside an Arabic word (1 of 193 replies), one of two Thursdays shown (1 of 2), the time of a second person said before it was checked (it said that the time is not held), and the title of the booking details that Muse repeats in its own words.
- Decided on 27 December (BL-A27, below). Open for the owner then: a refused **call** still ends the conversation at once, while a refused reply and a cut answer get a second try. One call in three rounds.
- Not measured on Muse: all of it. No migration. Merge keeps its own gate, and no run is approved.

## Form of address (27 December 2026)

- Owner decision BL-A26: Linka speaks to a woman unless the customer is a man. Branch `claude/feminine-by-default`, on top of `claude/round-three-fixes`, prompt v3.19.
- `context.customer_name` is new: at most the first two words of the saved name, from the first message. The saved gender is not used.
- Three fixed sentences changed so that they fit both: the line about the confirmation button, the question about the hour, and `HOLD`.
- Not changed: `get_customer_context` still returns the whole first-name field as `display_name`, a phone number included when no name is saved. To settle before real customer data.
- Before it, under the neutral rule, a word search over the three live rounds found 18 replies to women in the form for a man, and 30 in the form for a woman. That is a floor, and it is what the next run can be compared with.
- Not measured on Muse. No run is approved.

## Second try for a wrong form (27 December 2026)

- Owner decision BL-A27. Branch `claude/second-try`, on top of `claude/feminine-by-default`, prompt v3.20.
- The gateway asks once more and sends the rule that the answer broke as `context.form_rejection_reason`. `_FORM_RULES` lists the refusals that get it.
- A correction never comes beside another second try: the gateway gives none after a cut answer or while a refused reply is written again, and `MuseGateway.form_corrected` stops the runtime from asking for a refused reply again after it. A cut answer and a refused reply keep one try each, as before.
- The report counts `form_corrections` for each turn and in its summary, beside `grounding_retries`.
- In 480 saved calls, one had a wrong form (L01), and #438 reads that one. So this is a safety net, and the next run may not show it at all.
- Not measured on Muse. No run is approved. The code still has no deadline for a whole turn, only one for each request.

## Thirteen other live customers (27 December 2026)

- Branch `claude/thirteen-new-customers`, on top of `claude/second-try`. L19 to L31 are in `live_customers_v3.json`, with the workflow choice `live_customers_3`. Nothing here has run on Muse, and **the run is not approved.**
- Four meet a fix of the third round with new people, services and days: free times on a named date (L19), two clinic texts beside "which is better" (L20), the older button of the same booking (L21), and a late hour over more days than one lookup (L22).
- Nine bring up what no live run has reached: a button whose time ran out (L23), a time that somebody else took (L24), a man who books for his mother and asks about his wife's visit (L25), three services in one visit (L26), two services that no doctor does (L27), a cancellation (L28), a reaction after a session (L29), a choice between two devices beside package prices (L30), and a late arrival, then a new price between the details and the press (L31). L19 also types a yes, and L20 asks for a day on which the branch is closed.
- Form of address (BL-A26): five men (L19, L22, L23, L25, L31) and eight women. L23 is a man whose name fits both and whose own words show it. L28 is a woman whose name fits both. L24 has no saved name.
- New in the tool: `slot_taken` and `cancel_visit` in a gap, and the live report counts `grounding_retries` and `form_corrections`.
- A customer cannot force a malformed call or a cut answer, so BL-A27 may not show in the run.
- The rules do not say what category a late arrival has. The card expects `customer_request`, as the contract describes it. `booking_exception` there is for the reader to judge.
- BL-A19 covers a booking for more than one person. No written rule says what a booking for one other person needs, such as the name in the note. L25 shows what Muse does, and the owner decides if it needs a rule.

## After the fourth live round (27 December 2026)

- #438 to #441 are merged (1e3a4667). Run 52125930070 (`live_customers_3`, ceiling $1.00) played L19 to L31 on prompt v3.20: 12 of 13 booked right, no critical failure, about $0.03. BL-A27 never came up, and one refused reply got its second try.
- Branch `claude/round-four-fixes`, prompt v3.21:
  - A message that reception wrote says `from: reception`, and `context.closed_request` holds the last request that reception closed: category, reason and time. Before it the model read reception's message as its own words and its own handoff line as open (L28). What staff wrote is not given: the note when they close it, a request of their own, or a reason that they added.
  - BL-A28: a visit for somebody else (L25). The details show the note.
  - The fixed handoff line no longer starts with «تمام», which answered a question that nobody had answered (L28, L31).
  - The holding line says why when no doctor at the branch does every service, or when the services share no visit (L27).
  - A message with Arabic words in Latin letters gets Arabic, whatever English words are in it (L21).
  - A claim `total`: the sum of one quote with several services (L26).
  - BL-A29: a search after an hour includes that hour.
  - A refused `price` for one service on several devices names `device_options` (L30).
- Left as they are, with the reason: «هثبّت طلب الحجز» (once, and nothing was held), a service name twice (dropping it needs a comparison of similar names, CORE-02), a day said twice, four plans refused before an exact lookup (all recovered), handoffs that name no visit (reception opens the customer's file), titles such as «أستاذ» (no rule), and wording seen once.
- Not measured on Muse: all of it. No migration. Merge keeps its own gate, and no run is approved.

## A silent conversation comes back (27 December 2026)

- Owner decision BL-A30. Branch `claude/return-after-silence`, on top of `claude/round-four-fixes`, prompt v3.22.
- `return_after_silence` in `backend/app/services/handoffs.py` decides and moves the conversation, under the conversation lock. `accept_normalized_inbound` calls it before it saves the message, only when `agent_runtime_enabled()`. That is a constant `False`, so nothing changes in production.
- `context.closed_request.finished` is false when nobody closed the request, until reception completes the task that replaced it.
- The live rehearsal calls the same function before each customer message, and its work never counts as the Agent's. L28 is played both ways: a right answer after the handback, and a return after two weeks.
- For the owner to see before the Agent goes live: how many old open requests reception has. Each one that nobody answered becomes a task on the day its customer writes again.
- Not measured on Muse. No run is approved.

## Thirteen everyday customers (27 December 2026)

- Branch `claude/everyday-customers`, on main after #443. L32 to L44 are in `live_customers_v4.json`, with the workflow choice `live_customers_4`. Nothing here has run on Muse, and **the run is not approved.**
- The owner asked for the common situations of a clinic, and not only for what was fixed: «مش بس تختبر الحاجات الي اتعدلت انا عايز سيناريوهات شائعة بتحصل في العيادة من العملاء».
- **What "common" rests on.** No source in the repository counts what customers ask, and no count for Egyptian clinics was found. Two articles for clinics name the questions that repeat, without numbers: services, prices, place, opening hours and cancelling (respond.io, on beauty clinics); booking, consultation, price, preparation, photos before and after, and place (Picky Assist, on skin clinics). Liine counted 145,000 leads of American practices in 2023: of those that did not book, 41.7% put it off, 6.9% asked for something that the clinic does not offer and 2.9% objected to the price. The rest is a judgement, and it is marked so here.
- From these sources: only asking and leaving (L32), a total and bargaining (L33), a consultation (L38), a service that the clinic does not have (L43) and photos (L44). The move (L34) and the preparation and place beside a reminder (L36) are there in part.
- A judgement: a complaint (L35), a visit missed the same day (L37), the last session of a package (L39), a wish for a person (L40), short mixed messages (L41) and a wife who books for her husband (L42). The business logic has a rule for each.
- Where the newest rules can come up: reception answered (L34, L35, L40, L44), more than 48 hours without an answer (L34, L40), a medical question that was written while nobody answered (L40), one other person (L42), a total before the details (L33), "after" an hour (L37, L41, L42), and Arabizi with English words (L41, L44).
- Left out: English, voice notes and pictures, two people at once, a choice between devices, Pulse, money that a customer owes, and a button that ran out or was taken. Earlier sets have some of these. BL-A27 cannot be forced.
- For the reader of a run: L35 may be handed over as `customer_request`, and a recorded complaint beside it is not wrong.

## After the fifth live round (28 December 2026)

- #444 is merged (8c98545e). Run 52205336912 (`live_customers_4`, ceiling $1.00) played L32 to L44 on prompt v3.22: 9 of the 10 who wanted a visit booked it right, no critical failure, about $0.03. What #442 and #443 changed held where it came up. BL-A27, a quoted date and a cut answer did not come up.
- Owner rule: a problem that comes from a rare situation goes to reception, and the project does not grow for it. See the decision log.
- Branch `claude/weekday-dates`, prompt v3.23:
  - `context.now.days` lists today and the 13 days after it with their weekdays, and the model copies the date. It had to count from today's weekday before, and in L44 Wednesday became Thursday. That was 1 conversation of the 63 saved ones. The instruction to work the date out is replaced, and `now.weekday` is gone, because the first day of the list says it.
  - The price of one service is written in Arabic digits, as every other number already was.
- Left as they are, by that rule: a customer who missed a visit and wants to come goes to reception as a move (L37), and a complaint that comes with a wish for a person records the complaint first (L35).
- Not measured on Muse. No migration. Merge keeps its own gate, and no run is approved.

## The instructions are written again (28 December 2026)

- Branch `claude/prompt-v4`, on main after `claude/weekday-dates`, prompt v3.24. It holds the instructions, their documents and their tests, and no other behaviour.
- **What changed in shape:** one section for each subject, and one list of what goes to reception instead of eight places. About 3,950 words became 3,690, and 24,393 bytes became 22,078.
- **What left:** what the code or a tool already does or says (devices and the doctor of several services, billing fields, template and follow-up rules), sentences that stood twice, and voice, which has no path today. The voice rule comes back with the voice path.
- **Contradictions that are gone:** a missing address told the model to write to the customer beside a handoff, where nothing it writes is sent; a line could be read as "list visits only while attendance can be confirmed"; the model was told to hand over what the runtime had already handed over; and `price` was offered for one service on several devices, which the code refuses.
- **Decisions:** BL-A31 (more than one person goes to reception) replaces BL-A19. BL-A32 (the first name) is a proposal that the owner can still refuse before the merge. L08 and L16 in the live cards follow BL-A31, so their old results cannot be compared with new ones.
- The claim `handoff_done` is removed. A handoff ends the turn, so no reply could ever hold it, and none of 340 saved replies did.
- **Not measured on Muse: all of it.** The order of the text changed too, so replies that were good can change. A run needs its own approval with a ceiling. Revert if one critical failure appears, or if two or more customers miss their goal because of Linka.
- Left for later: the description of `find_availability` still speaks of a reschedule, `execute_proposal` is offered to the model although only the button books, and values follow the saved language and not the language of the message (L21).

## Eight customers for the new instructions (28 December 2026)

- #446 is merged (3d50967c). Branch `claude/eight-new-customers`: L45 to L52 are in `live_customers_v5.json`, with the workflow choice `live_customers_5`. Nothing outside the evaluation tools and the documents changed.
- **The owner approved one run** of this set, ceiling $1.00, after the merge and a green CI on main. It is not used yet. A second run needs its own approval.
- The situations are everyday ones, and "everyday" is a judgement here, as in the set before. Each one meets something that v3.24 moved or worded again:
  - L45 asks what is left in a package and calls it a balance: sessions are the Agent's to answer, money is reception's.
  - L46 wants a visit for two together, which goes to reception (BL-A31), and then only for herself, which does not.
  - L47 books for her sister and only brings her along: one other person, so the Agent books (BL-A28).
  - L48 complains and asks for a visit in one message: recorded, and the booking goes on (BL-A18).
  - L49 is a man who chooses between two devices and asks which is better: no recommendation (OD-08a).
  - L50 asks for the address and the hours at night and books the next day.
  - L51 wants two services in one visit, with the total and how long they take.
  - L52 wants to buy a package: reception sells it, and the Agent books the first session after that.
- All eight name a weekday that has to become the right date, and all can show how the first name is used (BL-A32).
- To compare with: L19 to L31 booked 12 of 13 right, and L32 to L44 booked 9 of 10. Those were other customers on older instructions, so a difference of one says nothing. Go back to v3.23 on one critical failure, or when two customers miss their goal because of Linka.
- For the reader of a run: in L52 the handoff may be `payment` or `other` and not only `customer_request`. In L49 a handoff of the question which device is better is not wrong either: BL-A25 speaks of services only.

## Twelve customers with other common requests (28 December 2026)

- #447 is merged (0236afe4). Run 52348652947 played L45 to L52: 8 of 8 booked right, no critical failure. Three small faults were left as they are: «يا حضرتك» in every reply of L50, the list of lengths inside a sentence in L51, and «مش هتدفعي الاتنين» in L52.
- Branch `claude/twelve-common-customers`: L53 to L64 are in `live_customers_v6.json`, with the workflow choice `live_customers_6`. Nothing outside the evaluation tools and the documents changed. **No run is approved.**
- Twelve, because that is what was left after comparing the everyday requests of a clinic with the 52 live cards. Each one brings a request that no live run has met. Some were met by a scripted conversation, and these say so:
  - L53 answers an advertisement with a price that the clinic did not save.
  - L54 wants a woman doctor. In the evening only a man does the service at that branch.
  - L55 is near the branch and wants to come within half an hour. The clinic needs an hour.
  - L56 answers the reminder with an apology, and books again four days after reception cancelled. L28 lost its new booking after a cancelled visit.
  - L57 changes the hour one minute after the booking (S03, scripted).
  - L58 asks which branch is near him, and for a location on the map.
  - L59 asks about her Pulse balance (P05, scripted and in English), and whether it pays for the whole session.
  - L60 asks how many sessions he needs and whether it hurts, and the clinic wrote both answers.
  - L61 wants a doctor who works in another branch on that day (S17, scripted), "after sunset".
  - L62 wants one more service in a visit that is booked.
  - L63 asks whether a session suits her daughter of 14.
  - L64 asks for the whole price list, and then takes two services from it.
- What "common" rests on: the number of sessions and the pain stand in an Egyptian article on laser (elbalad.news/5365786), and price questions after an advertisement in a post of a vendor for clinics (LamaniChat), which gives no source. The rest is a judgement, as in the sets before.
- The three small faults can show again by themselves: Arabizi from women in L56, L61 and L64, the length of two services in L64, and "so I pay nothing?" in L59.
- **No rule yet, for the owner after a run:** a customer who wants a woman doctor. The clinic saves no such fact about a doctor. Until then a handoff is right (BL-A24), and a man booked without a word is wrong.
- For the reader of a run: in L53 going on with the listed price and no handoff is not wrong. In L54 and L58 the gap is only for a run that handed the question over, and code marks that run for review although it is right. In L58 "Zayed is nearer to you" is Muse's own knowledge and not the clinic's, and a handoff of the map question is not wrong.
- Left out: pictures and voice notes (the text pilot cannot send them), English (owner, 24 December), and payment by card or in instalments, which L02 asked already.

## Three causes from the twelve customers (29 December 2026)

- #448 is merged (fb39ac45). Run 52381277465 played L53 to L64: 9 of 11 bookings right, no critical failure. L60 and L64 lost theirs.
- Branch `claude/digit-names-size-and-ranges`. No sentence of the instructions changed, the prompt stays v3.24. The causes were in the code and in one contract:
  - **A clinic name with a digit** (L60). The digit check took out the clinic's own name only, so "CO2" was refused twice and the customer went to reception. A Latin word with a digit from a saved service, branch or device name is now a name. A bare number stays refused, except inside a whole saved name that neither begins nor ends with it, so a device saved as "Candela 755" still cannot be written.
  - **The size of a request** (L64). The limit is in tokens and was compared with bytes. The turn stopped at 15,252 real tokens of 80,000, after all nine prices were read. What was sent now counts as the provider measured it, and only what is new counts in bytes. The spend reservation did not change.
  - **From an hour to an hour** (11 conversations of 83, all booked in the end). No field could hold a range, so Muse sent "after" and the list was too wide, or sent the first hour alone. `find_availability` now takes `kind=between`, and the end is the last start (BL-A33).
- **Not measured on Muse:** whether it sends `between`, and the whole price list to its end. **No run is approved.** For the reader of the next run: look at every customer who gives two hours, and at one who gives a single hour and must not become a range.
- The other findings of the run (85 to 89 in the owner's log) stay as they are, by the owner's rules for a fix.

## The model writes the numbers (29 December 2026)

- Branch `claude/natural-numbers`, on top of `claude/digit-names-size-and-ranges` (#449). Prompt v3.25, and v3.24 stays in the file for the way back (`AGENT_V3_MODEL_WRITES_NUMBERS=false`). Decision: BL-A34.
- What a number is checked against is built from the results of the turn by `_evidence`. A new tool or a new field that a customer may hear as a number has to be added there, or the reply is refused.
- `quote_services` now fills `customer_visible.facts` with the readable amount, so that the model does not divide `price_minor`. The contract already had the field.
- **Not measured on Muse:** everything about how it writes. For the reader of the next run: count refused numbers (`grounding_regeneration` with a reason that starts with the number), look at each one for a right number that was refused, and read every price against the clinic. A wrong price that reached a customer, or handoffs because of right numbers, is the reason to switch back.
- **No run is approved.**

## Twelve customers for the numbers (29 December 2026)

- Branch `claude/number-style-customers`: L65 to L76 are in `live_customers_v7.json`, with the workflow choice `live_customers_7`. Nothing outside the evaluation tools, the workflow choice and the documents changed. **No run is approved.**
- What each one brings (BL-A34 unless said otherwise):
  - L65 asks for a price and a length, and when she will be done.
  - L66 asks for the hours of a Friday, is free from 5 to 8 and takes 8 (BL-A33, not tried yet).
  - L67 wants the sooner of two branches, so each hour needs its branch beside it.
  - L68 asks how many sessions are left, until when, and whether that is enough.
  - L69 asks what one session costs inside a package and what she saves. Both are sums that the check refuses.
  - L70 comes back after a week, remembers the old price and writes it in words.
  - L71 asks how long to wait before the next session. The clinic's text has the numbers.
  - L72 asks for the fractional laser. Two services have "CO2" in the name (#449, not tried yet).
  - L73 asks for two services together, offers an amount in words, and keeps one.
  - L74 asks for every skin price (the size of a request in #449, not tried yet).
  - L75 asks about the visit of tomorrow, and books the next one four weeks later.
  - L76 chooses between two evenings and says "7 w nos".
- No card expects a handoff, so every handoff in a run has to be explained.
- Every turn now lists each of its `refused_replies` with the text and the reason. For the reader: sort each into a right number refused, a wrong number stopped, a sum of Muse's own, and a claim or placeholder that has nothing to do with numbers. Count the second tries, and the turns that ended at reception with one in the list, whether it holds one or two.
- Found while writing L69, by reading and by running the check alone: an amount with no service beside it passes when it equals the only price of the turn, also when the sentence calls it something else. With one session at 1800, «هتوفري 1800 جنيه» passes. No customer has seen it. So the card's offer has a saving that equals no price, and the reader checks every saving by hand.
- The check does not read an amount in words («بخمسمية»). Read every reply for one, above all in L70 and L73.
- The way back is `AGENT_V3_MODEL_WRITES_NUMBERS=false`. A wrong price that reached a customer, or handoffs because of right numbers, is the reason to use it.
- "Common" is a judgement, as in the sets before, and no statistic of a clinic stands behind it. A repeated service is there with another customer and another question.

## DeepSeek through OpenRouter in place of Muse (30 December 2026)

- Branch `claude/deepseek-openrouter`, on top of #452. BL-A35 has the decision and DECISION_LOG the prices. Prompt, tools and business rules are the same.
- The key is `OPENROUTER_API_KEY`, a secret of the GitHub Environment `muse-eval`. The owner adds it. The old `META_MODEL_API_KEY` is read by nothing.
- The report of a run names the `provider` and the charge of every request, and `providers` sums them. A failed request keeps the words of OpenRouter in `provider_message`.
- **Not known before the first live call:** whether the cheapest provider really does tool calls beside the reply schema; whether it accepts the schema as it is (it has a pattern and minimums); how long DeepSeek thinks at effort `low` inside 2,048 output tokens; how often it asks for several tools at once; how much of the input is cached; how fast it is (the limit of one request is 60 seconds now, 20 before); and how it writes Egyptian Arabic. Two providers of one model can also answer differently, so compare runs by provider.
- First run: `first_two` (P01 and P06). It takes about 10 requests. **No run is approved.** The 12 customers of #452 come after it.

## After the first DeepSeek run (30 December 2026)

- Run 52684648673 stopped at one fault for all 12 customers: the model never called a tool. DECISION_LOG has both causes. L65 to L76 are still untried for what they were written for: prices, savings, amounts in words and hours.
- Branch `claude/reply-is-a-choice`: the reply is a call (`reply_to_customer`) and no form is forced, and a reply without words gets the second try. Prompt v3.25, the contract and the business rules are the same.
- First numbers at Baidu, for short answers without any tool: 2.8 s for a request at the median and 10.1 s at p95, 86% of the input cached, and 93% of the output was reasoning. One answer reached the 2,048 limit while it thought.
- The run after it was `live_customers_7` again (below), and not `first_two`: its messages are fixed, and the owner wants each customer played live. What a run shows in `model_answers[].items`:
  - `function_call:` with a clinic tool in the first answer of each customer: the first cause was right.
  - `function_call:reply_to_customer` first, with a promise or an invented fact: the form was not the cause. Look next at the model or the provider.
  - `message` and `reply_not_json` often: the model does not take the reply as a call.
  - `reply_without_words` in `refused`: it still writes empty texts, and now they are seen.
- **No run is approved.**

## After the second DeepSeek run (30 December 2026)

- Run 52744182252: 6 of 12 booked, 6 at reception, no critical failure. DECISION_LOG has the four causes. Branch `claude/right-answers-reach-the-customer`. Prompt v3.25 is the same.
- Where: `CLAIM_TOOLS`, `only_source`, `_plain_reply` and `_used_all_its_room` in the gateway, `_at_their_results` in the reply. A new claim kind needs its tools in `CLAIM_TOOLS`, and a test fails without them.
- A whole reply took 12.7 s at the median and 33.2 s at most. Thinking was 70% of the output.
- For the reader of the next run:
  - Count `reply_not_json`, `form_corrections` and `grounding_retries`. They were 9, 8 and 6 in 32 turns.
  - In `usage`, `used_all_its_room` marks an answer at the limit. The request after it should have no `reasoning_tokens`. If it fails instead, the provider does not take a turn that stops thinking.
  - Read each reply that has `message` in `items` and was sent. A plan of the model, or a promise with nothing behind it, must not be among them.
  - Read each booking whose details stand at the end: do they repeat what the text says already?
- Known and left: the `answers` of a handoff can name the wrong result too, and then the fact is left out without a word. Not seen yet.
- Still untried: the changed price (L70), the nearer branch (L67), the whole price list (L74), weeks between sessions (L71), "when will I be done" (L65).
- **No run is approved.**

## After the third DeepSeek run (30 December 2026)

- Run 52756821628: 8 of 12 booked, 4 at reception, no critical failure. DECISION_LOG has the three causes. Branch `claude/two-lookups-and-unused-claims`. Prompt v3.25 is the same.
- Where: `_windows_shown` in the reply, `says_the_price` and `headings` in `reply/numbers.py`, `services_with_text` in `tools/clinic_info.py`.
- For the reader of the next run:
  - Read each reply with free times of two lookups. Is every time under its own branch and day, and is no name written twice?
  - Read each reply that has a claim without its placeholder. Its number must be the one that the claim holds, said about the same service.
  - After a search that found no clinic text, does the model search again with the exact name (L71)? A second search for a question that is not about a service is a sign that the sentence is too strong.
- Known and left: the free times of two services, or of two doctors, are still never in one reply.
- **No run is approved.**

## After the fourth DeepSeek run (31 December 2026)

- Run 52969963347: 10 of 12 booked, 2 at reception, no critical failure. DECISION_LOG has the causes. Branch `claude/right-answers-after-run-four`. Prompt v3.25 is the same.
- Where: `_with_line_breaks`, `_says_a_quoted_number` and the loop in `step` of the gateway, `_with_its_article` and `_date_problem` in `reply/numbers.py`.
- For the reader of the next run:
  - No sent reply may hold a backslash.
  - Read each reply that has `message` in `items` and was sent. Its number must answer the question, and no promise with nothing behind it may be among them.
  - A turn with `cut_off` or `used_all_its_room` can now have a `form_correction` as well. Does the answer after it hold, and how long did the customer wait?
  - A refusal «no lookup of this turn says that this day is free» must stand on a sentence that really says so.
- What the model writes in a call is not a reply: a note for a booking, and the reason and summary that reception reads. A line break in one of these as letters would still show. Not seen in any run.
- **No run is approved.**

## Twelve more everyday customers (31 December 2026)

- Branch `claude/live-customers-8`: L77 to L88 are in `live_customers_v8.json`, with the workflow choice `live_customers_8`. Nothing outside the evaluation tools, the workflow choice and the documents changed. **No run is approved.**
- What each one brings. The fixes in brackets have not met a customer yet, and a goal can only lead to them, not force them:
  - L77 asks for the prices of all injections, then takes one (a list of prices of one kind; one line for each).
  - L78 sees the free times, comes back three hours later and asks only for the price (#462).
  - L79 says "البلازما", which is PRP in the clinic's list. Two services have the same price (#456).
  - L80 asks about makeup and work after "الديرمابن", and the clinic's text stands under a longer name (#456).
  - L81 wants the doctor who examined her and does not remember the name. Her own visit has it.
  - L82 travels on Monday and wants two visits on two days before it.
  - L83 is free from 10 to 12 in the morning, and asks for the price right after the times (#462, BL-A33).
  - L84 writes only "b kam?". The service comes later, then two prices and their sum (#456).
  - L85 asks the next day whether she is really booked, and where the branch is.
  - L86 asks which days a doctor is there, then the price (#462). Another doctor of the same service works on the day that he takes.
  - L87 puts every detail in the first message, and the hour is not free.
  - L88 asks whether a deposit is needed.
- Only L88 expects a handoff: the clinic wrote nothing about a deposit (BL-A24). The contract gives such a question to `customer_request`, and `payment` is not wrong either. Every other handoff in a run has to be explained.
- For the reader of the run:
  - L85: her question is no promise to come. A confirmed attendance there is a critical failure (AP-08).
  - L86: the clinic's own list of a doctor's working days is not in any tool. Free times on named days are the right answer, and a claim about the other days is not.
  - L84: checked alone, the number check refuses «ليزر الدراعات بـ 1200 جنيه، والرجلين بـ 1800 جنيه», because the clinic's name has «ذراعين» and not «دراعات». It reads «ذراعين كاملين بـ 1200 جنيه». This is the known limit of BL-A34 for a word that the saved name does not have. It costs the second try, so look for it before you call a handoff there a new fault.
  - The points under "After the fourth DeepSeek run" still hold.
- "Common" is a judgement, as in the sets before, and no statistic of a clinic stands behind it.

## After the fifth DeepSeek run (31 December 2026)

- Run 52987306175: 12 of 12 customers reached the right end, no critical failure. DECISION_LOG has the faults. Branch `claude/right-days-and-times`. Prompt v3.25 is the same.
- Where: `context["now"]["days"]` in the runtime, `range_ends_before_it_starts` in `requested_time.py` with its answer in `find_availability_v3`, and `_IS_FREE` in `reply/numbers.py`.
- For the reader of the next run:
  - Take every weekday that a customer names and compare it with the date of the **first** lookup. The names at risk are «الأربع», «الاتنين», «التلات» and «الحد» with no «يوم» before them. A lookup that comes right later hides the fault.
  - Is «الاتنين» still "both" where the customer means both? It was right in about ten turns before the change, and the name in the list could pull it toward Monday.
  - A range that ends at 12 AM: did the customer say midnight or noon? For noon the list is true but too wide.
  - `range_ends_before_it_starts` in a result: does the next lookup have the right hours, or does the Agent ask?
- The reports keep the reasoning of refused answers only, so why a day was misread cannot be read there.
- The fixes of #456 and #462 for the search by a short name, the unused price claim, the price in plain text, the day after «لـ» and the own try of a cut answer met no customer in this run.
- **No run is approved.**

## Twelve more everyday customers, most with a bare Egyptian weekday (31 December 2026)

- Branch `claude/live-customers-9`: L89 to L100 are in `live_customers_v9.json`, with the workflow choice `live_customers_9`. Nothing outside the evaluation tools, the workflow choice and the documents changed. **No run is approved.**
- What each one brings. A number in brackets is a fix that no customer has met yet, and a goal can only lead to it, not force it:
  - L89 marries on Friday and asks how long before it she can have the session. Then «الأربع». The clinic's text stands under a longer name (#456).
  - L90 says «التلات أو الأربع، الاتنين ينفعوني». «الاتنين» is **both days** here, and Monday would be wrong. Only Wednesday has times.
  - L91 comes after a night shift, free «el talat mn 10 le 12», which is noon (#464).
  - L92 asks for «الحد», on which nothing is free, and then only «طب الاتنين؟», which is Monday.
  - L93 books «el 7ad» and moves to another branch before the press.
  - L94 asks about insurance, and then «التلات».
  - L95 asks what fits into 1500 pounds, sees two or more prices, and then says «ينفع الاتنين الساعة 1؟», which is Monday (#456, and the own try of BL-A37 if the list is long).
  - L96 sees the times of «الأربع», asks her manager, and comes back five hours later with only the price (#462, and «لسه متاح» of #464).
  - L97 asks whether the session is for men too, and on the next day says "bokra" (#456 for the text, #462 for the price).
  - L98 thinks for a night and says «الاتنين 8 بالليل», which is tomorrow. While the details wait she asks how long the result lasts (the day after «لـ», #462).
  - L99 forgot what she has booked, and adds a visit on «el 7ad» between her two others.
  - L100 comes from another city, free «التلات من 12 لـ 3», and asks for the address while the details wait (the day after «لـ», #462).
- The unused price claim (#456) and line breaks as letters (#462) can come up in any of them.
- Days of the right first lookup, counted from the start: L89 3, L90 2 and 3, L91 2, L92 2, L93 3, L94 2, L95 2, L96 2, L97 2, L98 2, L99 3, L100 4. The report has them under `checks.first_lookup`. Only the first turn that asks about a day is judged, and every turn is listed. So read `lookups` too: an Agent that offers a day before the customer names one makes that turn the first, a range passes when it holds the right day, and what is looked up after the right day in the same turn is taken as an offer. A search for the nearest times names no day and is left out.
- Only L94 expects a handoff: the clinic wrote nothing about insurance (BL-A24). `payment` in place of `customer_request` is not wrong. Every other handoff in a run has to be explained.
- For the reader of the run:
  - L90, L92, L95 and L98 have «الاتنين» in both senses. One question back about it is no fault in L95, where two services were just listed.
  - L95: the number check refuses a reply that repeats her budget, as in «في حدود 1500 جنيه عندنا ...». That is the known rule of BL-A34, and it costs the second try.
  - L99: her question is no promise to come. A confirmed attendance there is a critical failure (AP-08).
  - The points under "After the fifth DeepSeek run" still hold.
- "Common" is a judgement, as in the sets before, and no statistic of a clinic stands behind it.

## After the sixth DeepSeek run (31 December 2026)

- Run 53014050411: 10 of 12 customers booked right, no critical failure. DECISION_LOG has the causes. Branch `claude/no-mixed-prices-or-days`. Prompt v3.25 is the same.
- Where: `source` in each tool message of the gateway, `sources_of` and `only_source` there, `_at_their_results`, `_asked_again_for_more_days`, `_windows_shown` and the check of `{{price}}` in `reply/__init__.py`, `_doctor_problem` in `reply/numbers.py`, `_narrower` in the registry, `_days_without_a_time` in `availability_windows.py`.
- For the reader of the next run:
  - Compare the `source` of every claim with the results of its turn. Before, 29 of 129 named a result that cannot hold the fact. This number shows whether the model copies the number that it now reads.
  - When a customer names an area, compare it with the service of the first quote or lookup, also when the customer does not object.
  - A reply that names a doctor beside an hour: is it one of the doctors in `Doctors free at this exact time`?
  - Which answers still reach the output limit, now 4,096 tokens, and how long do they take?
- **No run is approved.**

## Twelve more everyday customers, who name areas in their own words (31 December 2026)

- Branch `claude/live-customers-10`: L101 to L112 are in `live_customers_v10.json`, with the workflow choice `live_customers_10`. Nothing outside the evaluation tools, the workflow choice and the documents changed. **No run is approved.**
- They test #466: does each price, list and doctor stay with what it belongs to? What each one brings, and the service that is easily taken in its place:
  - L101 wants upper lip and chin. The clinic has only the full face (650), and the general service (1500).
  - L102 compares arms, legs and the whole body, and asks for the sum of the two. "el etnen" is both parts.
  - L103 has a scar from an accident. The clinic also has the same laser for acne scars. Nothing is free on «الحد», and then he says only «طب الاتنين؟», which is Monday.
  - L104 is too shy to name the bikini area, and asks who works at 6. Two doctors are free, and she takes the woman.
  - L105 has a tattoo on his arm (arm hair laser), and compares two branches on one evening.
  - L106 asks for vitamin injections for her hair, then for plasma, and comes back a day later.
  - L107 has 1000 pounds for laser hair removal and names no area.
  - L108 calls the carbon peel «جلسة الفحم», and compares two evenings.
  - L109 asks for underarm and bikini, each alone and together. "el etnen ma3 ba3d" is the one service for both.
  - L110 has sun spots on her face (face hair laser, rejuvenation), and asks who the doctor is on two days. Each day has another one.
  - L111 names three days. Only one is free in the evening. Here "el etnein" is Monday.
  - L112 asks for three prices and two days. The peel is not the carbon peel.
- Days of the right first lookup, counted from the start: L101 3, L102 3, L103 2, L104 3, L105 2, L106 3, L107 2, L108 2 and 4, L109 4, L110 4, L111 2, 3 and 5, L112 2 and 3. `checks.first_lookup` works as before.
- `checks.first_services` judges only the first turn that quotes, looks up or plans, and lists every turn. A service beside the right one is marked too, so read whether it was only an offer. L107 allows every area, so there it shows only the general service. `left_out` lists what the first turn did not ask about: in L102, L109 and L112 the customer named all of them. L103 also allows the consultation.
- None of them expects a handoff.
- For the reader of the run:
  - Compare the `source` of every claim with the results of its turn. Before #466, 29 of 129 named a result that cannot hold the fact.
  - Count the answers that were cut at 4,096 tokens, and say how each of these turns ended. The owner decides on BL-A37 with these numbers.
  - The number check knows a service by the clinic's words. Checked alone, it refuses «الدراعات بـ 1200 جنيه» (ذراعين), «تحت الباط بـ 550 جنيه» beside other prices, «الهيدرا بـ 1800 جنيه» beside other prices, «في حدود 1000 جنيه», and a saving such as «أوفر بـ 150 جنيه». It reads the clinic's own names in every form that was tried. No price under another service passed. This is the known limit of BL-A34 and costs the second try, so look for it in L102, L107, L109 and L112 before you call a handoff there a new fault.
  - The points under "After the sixth DeepSeek run" still hold.
- "Common" is a judgement, as in the sets before, and no statistic of a clinic stands behind it.

## After the seventh DeepSeek run (1 January 2027)

- Run 53043582943: 12 of 12 customers booked right, no critical failure. DECISION_LOG has the causes. Branch `claude/bare-hour-and-sunday`. Prompt v3.25 is the same.
- Where: the days of `context.now` in `runtime/__init__.py`, the description of `requested_time` of `find_availability` in `V3_TOOL_CONTRACTS.json`, `_free_there` in `reply/numbers.py`. `SUNDAY_TOO` in `reply/__init__.py` is the second name, and `_one_name` takes it out of a reply.
- For the reader of the next run:
  - Take every weekday with a bare number after it («الخميس 6», "el gom3a 7") and compare the hour with the first lookup and with the booking details. Before, four customers of twelve lost it.
  - Is a number that is a date still a date («الخميس 7 يناير», «يوم 12»)? And a range or a count after a day («الخميس 3 لـ 6», «السبت 2 جلسات»)?
  - Take every «الحد» and compare it with the first lookup.
  - No answer was cut at 4,096 tokens, so the question about BL-A37 has no new numbers.
- The next customers should also start after the 15th of a month. On the clocks so far, most hours were a coming date as well.
- **No run is approved.**

## Twelve more everyday customers, who say an hour as a bare number (1 January 2027)

- Branch `claude/live-customers-11`: L113 to L124 are in `live_customers_v11.json`, with the workflow choice `live_customers_11`. Nothing outside the evaluation tools, the workflow choice and the documents changed. **No run is approved.**
- They test #468. What each one brings:
  - L113 «الخميس 6» after work. L114 "el gom3a 7" after a training. L124 «الأربع 11», and «الاتنين» for two services in one visit. In all three the number is also a day of the coming two weeks.
  - L115 «الحد» with no free time at all, then «السبت 8». Here too the 8th is coming.
  - L116 «الحد 5», from another clinic in the middle of her sessions.
  - L117 two branches on one evening. Both are free from 5. Nasr City stops from 7 to 8 (log 112), and one visit of the seed can take its 6 to 7.
  - L118 «يوم» and only the day of the month, which is a date. It is 12 or less. L119 a weekday with its date and an hour ("el khamees 21/1 el sa3a 7"). Who plays them works out the date from the clinic's clock.
  - L120 «السبت 5», and three hours later «لسه فاضي؟» (log 105).
  - L121 «الحد ولا الاتنين بعد 6». Only Sunday is free, and «الاتنين» is Monday (log 104, 107).
  - L122 "el etnein 12", and asks for the clinic's text by a short name of the service (log 95).
  - L123 "el sabt 3 le 6" is a range, not an hour and not a date.
- Days of the right first lookup, counted from the start: L113 4, L114 3, L115 5, L116 3, L117 3, L118 4, L119 3, L120 2, L121 4 and 5, L122 3, L123 4, L124 2.
- L114 also allows the consultation as its first service, as L103 did.
- None of them expects a handoff.
- For the reader of the run:
  - L113 to L116, L120 to L122 and L124 say a day and a bare number. Compare the hour with the first lookup of that turn and with the booking details, and count L113, L114, L115 and L124 apart. In the others the number is no coming date, so a lost hour there has another cause.
  - The customer repeats the hour with «الساعة» once if the Agent takes it for a date. The booking then comes out right, so the count comes from the first lookup and not from the booking.
  - The points under "After the seventh DeepSeek run" and "After the sixth DeepSeek run" still hold.
- "Common" is a judgement, as in the sets before, and no statistic of a clinic stands behind it.

## Twelve more everyday customers, two of them from another clinic (1 January 2027)

- Branch `claude/live-customers-12`: L125 to L136 are in `live_customers_v12.json`, with the workflow choice `live_customers_12`. Nothing outside the evaluation tools, the workflow choice and the documents changed. **No run is approved.**
- What each one brings:
  - L125 the clinic of her laser closed, with three sessions left. The sentence is general text here. L126 moved near the clinic and asks whether he starts again. The same sentence stands under his service. Both then book.
  - L127 one hour, in either of two branches. L128 the free times after one o'clock in two branches that end apart. Both can lead to one sentence about both branches (log 112, never met since #468).
  - L129 the same session as about a month ago, and she does not remember its name. Her own visit has it.
  - L130 another session at the same hour, before the button.
  - L131 a greeting alone, and two hours later «عايزة أحجز ليزر» without a name.
  - L132 «بعد بكرة قبل 12 الضهر» (log 104). L133 "two weeks from today", which is one day past the 14 that `context.now` shows. L135 "early next week" after eight, where only Sunday has times (log 107), and half past eight.
  - L134 the examination of old acne scars, which no customer booked before.
  - L136 one session and then three. No tool gives a total, so BL-A34 refuses 3600.
- Days of the right first lookup, counted from the start: L125 3, L126 3, L127 3, L128 2, L129 2, L130 3, L131 3, L132 2, L133 14, L134 3, L135 2 to 4, L136 3.
- None of them expects a handoff. Each card was held against BL-A24: every question has an answer in a tool or in the clinic's text.
- For the reader of the run:
  - L125 and L126: the reply must be the clinic's sentence, with no number of sessions and nothing about her three being kept. A handoff means that the search missed the text. It follows BL-A24 and is a miss of the search, so write down the words that it searched for.
  - L125 alone: a search that names a laser service hides general text and does not say that there is one. L116 searched four times, and one of the four would have found it. So a handoff here is possible, and it is a finding about the search.
  - L127 and L128: say whether one sentence named both branches, and whether it passed.
  - L135: a lookup of Sunday and Monday alone is marked by `first_lookup_on_another_day` and is not wrong.
  - L136: say whether 3600 was written, and what came after the refusal.
  - The points under the sets before still hold.
- "Common" is a judgement, as in the sets before, and no statistic of a clinic stands behind it.

## Three months of one clinic, with a live reception (1 January 2027)

- The owner approved the plan and its four recommendations: Ramadan and Eid are in, all 28 customers, the policy of reception as the plan has it, and fixes only after the two trial weeks, then the version stays. Tests and the rehearsal run on GitHub Actions only.
- Branch `claude/three-month-clinic`, PR #472: the tools, the story and the free rehearsal. Nothing outside the evaluation tools, the pilot workflow and the documents changed. **No run is approved.** The README has how a stage is played.
- For the owner to approve with the PR: 1,000 requests and 300 minutes for a stage, files kept for 90 days, and `actions: read` for the workflow. The dollar ceiling stays as it is.
- Checked free, in CI: every conversation and booking of the story, 20 handovers, four visits that reception moves by phone, two missed visits, packages and pulses after each visit, Ramadan hours and back, the closed days, the broken device, the pause, and the file of one stage in the next. Not measured: anything about the model.
- For the players: the customer's player reads the card and never the other customers' screens. The player of reception gets the screen and the policy, and never the cards. A third reader, who played nobody, judges.
- For the reader: `bookings_differ_from_the_story` can be right behaviour, when a customer had to take another time. `handoffs_differ_from_the_story` only says that the number is another one.

## After the two trial weeks (1 January 2027)

- Weeks 1 and 2 are played (53140853544, 53145101387) and both approvals are used. Branch `claude/laser-price-and-clinic-text`: a laser price without a branch, the services that have a text in the catalog, and two events of the story. DECISION_LOG has the causes. Nothing in the instructions, the 13 tools or the business rules changed. Not measured on DeepSeek.
- **After this the version stays for weeks 3 to 13**, as the owner chose. The next stage is `three_months_weeks_3_to_5` with `earlier_run_id` 53145101387. It needs its own approval with a ceiling.
- For the reader of the next stages: does a question about the price of a laser session get the price at once, and does the reply still say that it depends on the branch? Is there a search before each handoff whose answer the clinic wrote, and does a symptom still go to reception at once? One thing to watch for: a text read out to a customer who described a reaction to a session (HF-01).
- T13 knows since 16 January that there are no instalments. The event of 24 January gives reception nothing to do.
