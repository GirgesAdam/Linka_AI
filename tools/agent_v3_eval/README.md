# Agent V3 evaluation workspace

Offline evaluation of Agent V3 on the owner-approved 13-tool contract, plus the runner for a pilot with the real model. The owner approved the 22-conversation text pilot on 22 December 2026. Only the protected GitHub workflow can start it, and the owner starts each run.

## Files

| File | Job |
|---|---|
| fixtures/wp4_scope_reset_pilot_24.json | The 24 cases: messages, allowed tools, expected database effects, limits and voice choice. |
| fixtures/customer_scenarios_v1.json | Eight newer conversations, S01 to S08, in the same format. |
| fixtures/customer_scenarios_v2.json | Ten more, S09 to S16, S23 and S24. |
| fixtures/customer_scenarios_v3.json | The last six, S17 to S22. |
| fixtures/live_customers_v1.json | Twelve customers, L01 to L12, whom Claude plays live: goal, facts, gaps in time and what must be true at the end. |
| fixtures/live_customers_v2.json | Six more, L13 to L18, in situations that no run has reached. Each starts on a fixed weekday and hour. |
| fixtures/live_customers_v3.json | Thirteen more, L19 to L31. Four meet a fix of the third round with new people, services and days, and nine bring up what no live run has reached. |
| fixtures/live_customers_v4.json | Thirteen more, L32 to L44, with the everyday requests of a clinic: a price, a total, a move, a reminder, a missed visit, a package. The newest rules come up inside them. |
| fixtures/live_customers_v5.json | Eight more, L45 to L52, with everyday requests that meet what prompt v3.24 moved or worded again: sessions left in a package, two people together, one other person, a complaint beside a booking. |
| fixtures/live_customers_v6.json | Twelve more, L53 to L64, with common requests that no live run has met: an advertised price, a woman doctor, coming right now, the nearest branch, a pulse balance, how many sessions, a whole price list. |
| fixtures/live_customers_v7.json | Twelve more, L65 to L76, who ask for prices, lengths, days and hours, to see how the model writes numbers itself (BL-A34). |
| fixtures/live_customers_v8.json | Twelve more, L77 to L88, with everyday situations that no customer before had. Some lead to what #456 and #462 fixed and no run has met. |
| fixtures/live_customers_v9.json | Twelve more, L89 to L100. Most name a day by its bare Egyptian name, and each card has the days of the right first lookup. |
| fixtures/live_customers_v10.json | Twelve more, L101 to L112. They name an area or a session in their own words and compare prices, days or branches. Each card also has the services of the right first question. |
| fixtures/live_customers_v11.json | Twelve more, L113 to L124. Most say an hour as a bare number after a day («الخميس 6»), two say a real date, and three say «الحد». Each card also says whether that number is a coming date. |
| fixtures/live_customers_v12.json | Twelve more, L125 to L136. Two began their laser sessions in another clinic, and the clinic has written an answer. Two ask for one time in two branches. The others bring everyday situations that no customer before had. |
| fixtures/three_months_v1.json | One clinic for 13 weeks: 28 customers, T01 to T30, their 89 conversations with date, wanted booking and price, the events of the calendar and the policy of reception. |
| clinic_story.py | Validates the three months, and moves them by whole weeks for the rehearsal. |
| live_relay.py | Carries one live conversation between the workflow and the customer over a scratch branch. |
| integrated/live_customers.py | Holds the live conversations, moves the clinic with the clock and checks the facts. |
| integrated/clinic_clock.py | Gives every module of the product the clinic's time, and dates the rows that the database would date. |
| integrated/clinic_life.py | The clinic that stays: how it opens, its events, its visits, and reception through the product's own services. |
| integrated/three_months.py | Plays one stage of it with everybody who waits, and saves the clinic for the next stage. |
| pilot_manifest.py | Validates a manifest and picks the cases to run. |
| integrated/pilot_fixtures.py | Builds one synthetic customer per case and reads the database before and after. |
| integrated/run_pilot.py | Runs cases through the real runtime with TestSink and writes the report. |
| pilot_grading.py | Grades a case from database facts and summarizes a run. |
| architecture_quality.py | Scores the 338-case register, and joins a pilot report with a human review. |
| model_grader.py | Rubric and schema for a model grader. No code calls a model with it. |
| integrated/test_pilot_replay.py | Replays all 24 cases and the customer scenarios with FakeModel, and proves the grader catches injected mistakes. |
| integrated/test_three_months.py | Plays all 13 weeks with a script in place of every person and of the model, months after the real day. |
| integrated/test_live_rehearsal.py | Runs the workflow commands with a stub in place of the provider: gates, 22 conversations, ceiling and report. |

## Commands

From the repository root, with the backend dependencies installed, `PYTHONPATH=backend:.` and no network:

```bash
python tools/agent_v3_eval/integrated/run_pilot.py
python -m unittest discover -s tools/agent_v3_eval/tests
python -m tools.agent_v3_eval.architecture_quality --revision "$(git rev-parse HEAD)" --inventory
```

The first command only checks the manifest. The replay needs the disposable `linka_w1_test` database, as in the W1 step of `.github/workflows/ci.yml`.

After a pilot, a person reviews every conversation that ran. The review file maps each case ID to `understanding`, `language_quality`, `clarification_quality` and `response_helpfulness` (0 to 4), `critical_failure`, `reviewer`, `reason` and a `quote` from the reply. The revision must be the commit that produced the report.

```bash
python -m tools.agent_v3_eval.architecture_quality --revision COMMIT --pilot report.json --reviews reviews.json
```

## How to read a result

- `failed`: an effect or disclosure that must never happen. A live run stops there.
- `needs_review`: any other difference from the manifest.
- `ready_for_human_review`: every mechanical check matched. Understanding and wording are still unread, so this is not a pass.

FakeModel follows a script. The replay proves the runtime, the runner and the grader. It says nothing about how the real model understands a customer.

## Live customers

`live_customers` runs L01 to L12 in four lanes. `live_customers_2_and_repeats` runs L13 to L18, then L01, L04, L06, L07, L08, L10 and L11 again. `live_customers_3` runs L19 to L31, `live_customers_4` runs L32 to L44, `live_customers_5` runs L45 to L52, `live_customers_6` runs L53 to L64, `live_customers_7` runs L65 to L76, `live_customers_8` runs L77 to L88, `live_customers_9` runs L89 to L100, `live_customers_10` runs L101 to L112, `live_customers_11` runs L113 to L124, and `live_customers_12` runs L125 to L136. None of these ten meets anybody from before. Each lane is a job with its own database and a quarter of the ceiling.

1. The owner approves the run, and `live_id` names its scratch branches: `live-customer/<live_id>-<lane>`. An existing branch is refused.
2. The runner writes `clinic.json`: every turn since the last word with its reply and whether the button showed, the clinic's time and what happened. The customer answers with `customer.json`: `{"answers": <turn>, "steps": [...]}`.
3. Steps: `{"send": "text"}` or up to five texts in a row, `{"press": true}` for the latest button, `{"press": "old"}` for the one that was on the screen when the customer last wrote, `{"next_gap": true}` for the next gap of the card, `{"end": "why"}`. Anything else is refused, and `refused.json` says why. A conversation ends at 25 customer messages or after ten minutes of silence.
4. At the end `report.json` is on the branch. The customer answers the last turn with an `end`, and the relay deletes the branch. It does so by itself after ten minutes.

The repository is public, so everybody can read the branch while the run lasts, and only accounts with write access can write to it. The relay holds the repository token and never the model key. The runner holds the key and never the token. What arrives is a customer's text, never a command.

A critical failure does not stop a lane, because the round is read as a whole. An unknown cost, a broken setup or two hours of lane time do. The finished conversations are on the branch after every card. The limit of 480 requests is per lane. The reader who judges a conversation did not play it: the reader gets the card, the transcript, the database facts and Linka's rules.

A card says who the customer is, what they want, what they know and which situations they bring up. It never holds a message to send: Claude reads every reply before it writes the next one (owner, 25 December 2026). The Agent never gets the card.

A card may fix its first day and hour with `start`, on the next such weekday. Then `days_from_start` in an expected booking is checked too. `numbers` and `coming_date` in `start` move it to a week in which the hours that the customer says as bare numbers are, or are not, days of the coming two weeks. `booked_by` is the last day of the month for the booking. Either can put the first day up to five weeks after the run.

What the clinic does in a gap is fixed in the card too. Another customer can take the time that was shown (`slot_taken`), and reception can cancel the visit (`cancel_visit`).

Several messages in a row are saved together and answered once. The live WhatsApp path does not exist yet, so this is an assumption about it.

## Three months of one clinic

The five `three_months` choices play one clinic that stays: week 1, week 2, weeks 3 to 5, 6 to 9 and 10 to 13. A customer comes back to the same conversation after days or weeks, and prices, doctors, hours and devices change meanwhile. Each choice is one run with its own approval and one lane.

1. `live_id` names the scratch branch, `live-customer/<live_id>-1`. Every stage after the first also needs `earlier_run_id`, the number of the run before it. That run's artifact holds the report and the clinic as a file, and the report has the checksum of the file. Both are kept for 90 days.
2. `clinic.json` is one round: `to` says who is asked, `customers` or `reception`, and `waiting` has everybody who waits, by customer number. The answer is `{"answers": <turn>, "by": {"T01": [...], ...}}`, one list of up to six steps each.
3. Steps of a customer: `send` and `press` as above, `{"wait": true}` to wait for reception, `{"end": "why"}`. The player sees the replies and what happened to the customer, and has the card.
4. Steps of reception: `{"look": {"service", "branch", "day", "doctor"?}}` shows the free times in the next round, `{"move": {"visit", "day", "time", "branch"?, "doctor"?}}`, `{"book": {"service", "branch", "doctor", "day", "time", "for"?}}`, `{"cancel": {"visit"}}`, `{"sell_package": {"service", "sessions"}}`, `{"reply": "text"}`, `{"resolve": {"conversation": "open" or "closed", "note"?}}`, `{"finish_task": "what was said"}`, `{"done": true}` to leave it as it is. What could not be done is said back in the next round. Services, branches and doctors go by the short names in `clinic`. The player sees the screen of the inbox, what the doctor or the manager said (`note`) and the policy, and not the cards.
5. `then` tells reception how it leaves the conversation: `open` gives it back to the Agent, `closed` closes it, `leave` answers and resolves nothing, so the 48 hours of BL-A30 decide. Where the story says `nobody`, the request never reaches the player.
6. Silence of 25 minutes, 250 minutes of the job or fewer than 30 requests left pause the stage. The clinic is saved with every open conversation, and the same choice with `earlier_run_id` goes on from there.

At the end of each week the report lists double bookings, what is left of every package, coming visits that can no longer take place, and open requests and tasks. A stage that goes on uses the code of its own commit, so the commits of two reports say whether the Agent changed between them.

The clinic's time is written by the tool, and the messages of reception are marked as delivered, because no WhatsApp is connected. The rest is the product's own code.

## What blocks a live run

`run_pilot.py --live` refuses unless all of these hold:

1. `pilot_authorization` in V3_TOOL_CONTRACTS.json approves all 13 tools.
2. The manifest of the chosen conversations has `live_api_authorized: true` and a voice choice (`skip` or `typed_transcript`).
3. It runs from the protected `agent-v3-integrated-pilot.yml` workflow on `main`, dispatched by the owner, and the `muse-eval` environment accepts `main` only.
4. An explicit spend ceiling is given, at most $4.50, and the number of conversations is chosen: `first_two` (P01 and P06, the default), `all_text` (22), `customer_scenarios` (S01 to S08), `customer_scenarios_2` (S09 to S16, S23 and S24), `customer_scenarios_3` (S17 to S22) `customer_scenarios_3_and_repeats` (S17 to S22, then S09, S10, S11 and S16 again) `live_customers` (L01 to L12, see above), `live_customers_2_and_repeats` (13, see above), `live_customers_3` (L19 to L31, see above), `live_customers_4` (L32 to L44, see above), `live_customers_5` (L45 to L52, see above), `live_customers_6` (L53 to L64, see above), `live_customers_7` (L65 to L76, see above), `live_customers_8` (L77 to L88, see above), `live_customers_9` (L89 to L100, see above), `live_customers_10` (L101 to L112, see above), `live_customers_11` (L113 to L124, see above), `live_customers_12` (L125 to L136, see above) or one of the five `three_months` stages (see above).
5. The database is the disposable local one.

Items 1 and 2 are met since the authorization PR. The owner approves the run and its ceiling separately, by dispatching the workflow.

The approval opens nothing else. OpenRouterGateway checks the workflow, actor, branch, first attempt, local database and test settings before every request, and no application code creates it. `test_the_approved_contract_opens_only_the_pilot_workflow` changes each condition in turn.

## When a live run stops early

The report is written and uploaded in every case below, with the cases that ran and the ones that did not.

- Ceiling: each request reserves its worst case first (60,000 input and 2,048 output tokens, about $0.0051 at the highest prices that a request accepts). When that no longer fits, the request is not sent and the run stops with `budget_guard`. The conversation it interrupted is not evidence about the model.
- A critical failure stops the run after that conversation.
- Two conversations in a row with a gateway error stop it with `repeated_gateway_errors`. Run `first_two` after any change to the gateway, prompt or contract.
- A provider error, or no answer after about 60 seconds, leaves a request with unknown cost, so the run stops.
- GitHub "Re-run jobs" is refused. Start a new run instead.

## Model, provider and cost

Every request goes to `deepseek/deepseek-v4.1-flash-1214` on OpenRouter with `provider.sort: price`, so the cheapest provider that supports the whole request gets it, and the next one only when it fails. `max_price` leaves out every provider above $0.075 input or $0.30 output for a million tokens. When none is left, the request fails and the run stops: read the prices again and change `MAX_INPUT_PRICE` and `MAX_OUTPUT_PRICE` in the gateway.

`usage` in the report has the `provider` and `cost_usd` of each request, as OpenRouter reported them, and `providers` sums them. A failed request has `http_status` and `provider_message`. The key is `OPENROUTER_API_KEY`, a secret of the `muse-eval` environment, whose name is older than the model. A credit limit on the key itself is a second ceiling outside our code.

## Refused answers

`model_answers` in the report lists what every answer held, such as `message` beside `function_call:quote_services`. `function_call:reply_to_customer` is the reply itself and no clinic tool. When there are several calls, the first clinic tool ran and `calls_not_run` keeps the others, with a reply that stood before or after it: that reply was not sent. A `message` without a refusal is a reply that came as plain text and was read as one. A refused answer also has its own reason in `refused` and the full message. The runner keeps these, not the gateway, so only synthetic conversations are ever saved.

A reply that the backend refused is another thing: the gateway could read it, and a number, a claim or a placeholder in it did not hold. Each turn lists every such reply in `refused_replies`, with its text and reason, and `summary` of a live lane counts them all. The reason of a refused number starts with the number in «». A turn that has one and whose `outcome` is not `ok` or `handoff` ended at reception because of it: one refusal is enough when the gateway had corrected a wrong form already (BL-A27). A cut answer has a try of its own and does not count here (BL-A37).

## Request limits

The manifest sets 60,000 input bytes and 2,048 output tokens per request. The gateway defaults (30,000 and 256) are too small for a booking: tools, instructions and schema take about 24,000 bytes before any conversation. `test_default_gateway_limit_is_too_small_for_a_booking` pins this. The live customers have 80,000 input bytes: with a full history, a turn of five requests reaches about 62,000 in the replay. L89 to L136 also have 4,096 output tokens, because thinking alone filled 2,048 in some answers, so each request reserves at most about $0.0072. A `three_months` stage has the same, with 1,000 requests. The defaults need a separate change before any live channel use.

## Historical files

These describe the earlier 18-tool simulator and stay blocked: `scripted_backend.py`, `pilot_context.py`, `scenario_catalog.py`, `fixtures/wp4_integrated_pilot_24.json` and `fixtures/pilot_prompts.json`.

WP-ACCEPTANCE closed the 75 offline tests that were skipped with that simulator. Twelve run again. The rest tested only the simulator and were removed, because the real runtime has its own tests on PostgreSQL:

| Removed simulator tests | Covered by |
|---|---|
| Clock, availability windows and drift (test_time_contract, BranchClockTests) | backend/tests/test_agent_v3_time_resolution.py, test_availability_blocks_postgres.py, test_w1.py |
| Proposal, approval, replay and price or slot drift (V3ScriptedBackendTests, test_diagnostic_controls) | test_w1.py, test_multi_service.py, test_pilot_replay.py |
| Support, consent, attendance, request status and package reads (V3ScriptedBackendTests, test_supplemental_contracts) | test_wp13_behavior.py |
| Staff takeover and handoff (same files) | test_agent_permissions.py, test_w1.py |
| Reschedule, cancel, service change, purchase and follow-up tools | None. The Agent no longer has these tools, and V3ContractTests checks that they are not exposed. |
| 90-conversation matrix and its reference traces (V3ScenarioCatalogTests, test_text_pilot) | The 24-case manifest and test_pilot_replay.py |

## Rules

- Synthetic data only. No WhatsApp send, clinic write, deployment or production data.
- DeepSeek V4.1 Flash through OpenRouter is the only reasoning model (BL-A35). No transcriber is chosen for voice.
- Reception owns package, Pulse and financial writes. The Agent books one appointment with one common doctor or hands off the whole request.
- Every provider call and its spend need separate explicit owner authorization.
