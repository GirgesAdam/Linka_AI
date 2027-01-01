# Linka Agent V3 — owner decision log

## 2026-12-14 — Working-hours closing boundary

**Status:** Explicit owner decision; authorized in the W2 task prompt.

**Decision:** Branch and doctor end times are the **last allowed appointment start**, exactly matching legacy commit `cd14070` and `test_booking_start_window_semantics.py`. “Clinics can take a booking at the last minute.”

**Effect:** This amends the earlier V3 divergence and overrides Business Logic I15.2(هـ) / I15-T16 for V3. The Business Logic source file is unchanged. V3 must return the same appointment start times as `calculate_availability` for identical inputs, including a start exactly at closing.

**Unchanged constraints:** Service buffers still participate in overlap checks against existing appointments, devices and availability blocks. The complete buffered interval does not need to fit inside the branch or doctor working-hours interval. No legacy booking-engine semantics, V2 consumers or production schema were changed by this decision.

**Verification:** `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics` compares V3 date windows and exact-slot starts with `calculate_availability` for both branch-hour and doctor-hour boundaries.


## 2026-12-14 — Neutral AM/PM clarification

**Status:** Owner-delegated wording decision. **The form of address is replaced by BL-A26 (27 December 2026).** The question itself now reads `حضرتك قصدك الساعة ٨ الصبح ولا ٨ بالليل؟`, which fits a woman and a man.

**Decision:** Use the neutral `حضرتك` form, with no feminine default. The eight o'clock clarification is exactly `حضرتك تقصد الساعة ٨ الصبح ولا ٨ بالليل؟`.

**Effect:** The backend formats the two verified candidate times from the current availability result. The model does not invent or infer AM/PM.

**Verification:** `test_LT_01` and `test_LT_02` period-clarification cases in `tools/agent_v3_eval/integrated/test_w1.py`.


## 2026-12-14 — Booking proposal lifetime

**Status:** Explicit owner decision; authorized in the W2 task prompt.

**Decision:** A booking proposal expires 24 hours after creation. The lifetime is configurable.

**Effect:** `expires_at = created_at + agent_v3_proposal_ttl_hours` (default 24 hours). Execution rejects expired proposals without creating an appointment; the agent must prepare and display fresh terms before requesting approval again.

**Verification:** `test_B12_expired_proposal_is_replaced_and_redisplayed` and the PostgreSQL W2 integrated acceptance suite.


## 2026-12-14 — Agent scope reduction and reception-owned billing

**Status:** Explicit owner decisions recorded in [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md). Plan-only; implementation and provider dispatch are not authorized by this entry.

**Decisions:**
- Reception owns the final billing method and all package/Pulse assignment, reservation, consumption, purchase, payment, refund and settlement writes. The Agent may read and explain customer/package/Pulse facts only.
- Per-service price display is conditional: hide the standalone price when a backend-verified eligible customer-owned package covers that service; tell the customer it will be deducted at reception. Otherwise show the verified service price and ask whether the customer wants available package prices.
- Keep multi-service booking. **Follow-up owner decision, 14 December 2026: A.** All requested services must be booked in one Appointment record with one doctor eligible and available for every service. If no common doctor exists, hand off the entire request to reception. The Agent must not split the request into consecutive appointments or a visit group. This explicitly supersedes OD-14 and OD-22 for Agent V3.
- If no doctor is specified, use the first eligible and available doctor in stable deterministic order; remove historical-priority and workload ranking.
- The Agent may list appointments and confirm attendance. Rescheduling, cancellation and service/doctor/device changes go to reception.
- No AI-written proactive follow-ups; follow-up work goes to staff. Approved template reminders remain.
- Select voice Path B: Muse Voice Transcribe → the same Muse Ember 1.1 reasoning runtime. Unsupported non-audio media goes to reception.
- Keep one active execution task per conversation, preserving side questions and corrections.
- Do not add room occupancy or ad-hoc doctor-leave sources to this scope; hand off when current authoritative resource data is insufficient.

**Tool impact:** Retain 13 tools: get_customer_context, search_clinic_knowledge, quote_services, find_availability, list_appointments, get_package_status, get_request_status, plan_booking, execute_proposal, confirm_attendance, create_support_request, record_contact_preference and handoff_to_reception. Remove plan_reschedule, plan_service_change, plan_cancellation, plan_package_purchase and schedule_follow_up from the Agent surface. Staff/admin operations remain available.

**Reception package-conversion gap:** Repository inspection found no staff path to assign an already-owned package to the primary service of an existing appointment, or to convert an already-created standard additional-service line to an already-owned package. Add both staff-only paths with eligibility, payment-safety, idempotency, concurrency and audit tests. Existing new-package purchase flows are not a substitute.

**Effect on prior pilot:** The current W2 package auto-use assumptions and 24-case manifest must be revised before any live Muse pilot. No merge, provider call, spend, deployment or W3 authorization follows from these product decisions.


## 2026-12-15 — Owner decisions after the WP-13 review

**Status:** Explicit owner decisions taken in the project thread on 15 December 2026. Recorded with the WP-13 acceptance work. They authorize no merge, deployment, provider call or spend.

1. **Package device (BL-A13).** If the customer owns an eligible package tied to one device, the Agent only asks whether they want to book the session on that device from the package. Other devices and prices are shown only if the customer declines or asks for another device (then OD-08a). Follow-up the same day: on a decline, the Agent lists the remaining compatible devices with their prices. Deduction stays with reception.
2. **Unpaid packages still cover (OD-17 stays in force).** An active, compatible package with remaining sessions covers the booking even when it is not fully paid. The Agent says it is covered; collecting the balance is reception's job. Evidence: `test_A10_package_covered_booking_books_without_touching_the_package` uses a package with nothing paid.
3. **Task TTL 48 hours, proposal TTL 24 hours (BL-A14).**
4. **`META_MODEL_API_KEY` stays on Railway production.** The owner keeps it available. The existing protections stay: `pilot_authorization.status = pending_owner_authorization` with an empty approved-tool list blocks every Muse call, the runtime is disabled and the clinic allow-list is empty.
5. **Pilot spend limits.** Default $1.00 and hard cap $4.50 per run, matching `spend_guard.MAX_CEILING_USD` and the `agent-v3-integrated-pilot.yml` default. Every paid run still needs a separate explicit owner approval naming the run and its ceiling.

## 2026-12-21 — Text Readiness First, Batch 1

**Owner authorization:** TEXT-01 and TEXT-02 only. Investigate critical authorization and booking risks while reconciling the 338 scenarios. G1 must precede G2. Voice and pilot remain deferred.

**Independent devices (Option B):** T33 and MD-T02 require independent device selection and validation per service for Text Readiness. The shared-device restriction in current main is a blocking capability gap. Safe refusal or reception handoff cannot count as success for a compatible independent assignment. Preserve one appointment, one common doctor, atomicity and financial restrictions. Record only in Batch 1. No implementation, reopening #349 or changes to the separate worktree are authorized.

**Booking consent:** Option A (a trusted display-bound confirmation button) selected for design. Implementation requires separate explicit plan approval. Current-message provenance alone does not prove approval.

## 2026-12-22 — TEXT-02 isolated confirmation authorization

Owner approved Option A on draft #400. Only a trusted event for the exact display can execute through the existing booking guards, independently of the model. Every intervening customer message retires the button, even when intent is missed. A valid click and duplicate delivery of the same event are excluded. Answer questions normally and retain valid task selections. On renewed intent revalidate all terms and display a fresh proposal. Never revive an old button. No live channel changes or migration without separate approval. All existing scope and readiness gates remain.

## 2026-12-22 — TEXT-03 authorization

Owner approved the TEXT-03 plan: the 30 scenarios without coverage, branch resolution first, in six sequential PRs. This authorizes code, tests, push and PRs. Merge, deployment, activation, provider calls and spend keep their separate gates.

**Pre-session instructions (I18-T17):** they live in the existing unified clinic information text, under a heading with the service name. When a service has no section, the Agent hands off to reception. No per-service field and no migration.

**Remaining package balance (G-T23):** the Agent states no balance and never says a package is fully paid. It refers the question to reception. No change to the get_package_status contract.

## 2026-12-22 — WP-ACCEPTANCE authorization

Owner chose to start with the evaluation tooling after TEXT-03 merged. This authorizes code, tests, push and PRs for the runner, graders, manifest and scorer. It authorizes no merge, provider call, spend, deployment or activation. The pilot needs its own approval with a ceiling of at most $4.50.

## 2026-12-22 — Pilot voice cases and stated facts

**Voice cases:** P23 and P24 are left out of the text pilot, which runs 22 conversations. Voice stays deferred.

**Stated facts:** the Agent states package offer prices, Pulse balances and appointment dates from verified results. Questions about what is left to pay on a package still go to reception with no amount, and a covered service still hides its standalone price.

This authorizes code, tests, push and PRs. Merge, deployment, activation, provider calls and spend keep their separate gates.

## 2026-12-22 — Muse text pilot authorization

Owner asked for the authorization PR. It approves the 13 tools in `pilot_authorization` and sets `live_api_authorized` for the 22 text conversations. It takes effect when the owner merges it.

**What it opens:** the `agent-v3-integrated-pilot.yml` workflow can pass its preflight and call Muse Ember 1.1, when the owner dispatches it from main with a ceiling of at most $4.50.

**What stays closed:** production. This replaces the first of the three protections listed on 15 December (decision 4). The other two stand: the runtime is disabled and the clinic allow-list is empty. Three more do not depend on this file: MuseGateway requires the protected workflow and a local disposable database, no application code creates a MuseGateway, and the production image does not contain the contract file. The historical smoke script stays blocked by `acceptance_runner`.

This authorizes code, tests, push and one PR. Merge, each dispatch and its spend, Voice, deployment and activation keep their separate gates.

## 2026-12-23 — Fix after the first pilot run

Owner approved one PR after run 51182944401: accept a message beside a tool call without showing it to the customer, keep every refused synthetic answer with its reason, stop early, and allow a run of two conversations. The two-conversation run comes before the 22. This authorizes code, tests, push and one PR. Merge, each dispatch and its spend, activation and deployment settings keep their gates.

## 2026-12-23 — Fix after the two-conversation run

Owner approved one PR after run 51192097032. It authorizes code, tests, push and one PR. Merge, each dispatch and its spend, activation and deployment settings keep their gates. No business rule changed.

- **Names (CORE-02, SEM-02, architecture section 5 step 3):** the context carries the active branches, devices, doctors and services of the clinic with their references. The model matches the customer's words. The backend holds no synonym list and no fuzzy matching. A list that does not fit is left out whole and named in `search_only`. A missing service still returns nothing (RD-11, KN-06).
- **Reasoning:** a call without any reasoning item is accepted. Reasoning that arrives without its encrypted form is still refused.
- **Plan after lookup:** a plan is grounded by the latest exact lookup of the same turn when the slot that the backend resolved matches the plan. `plan_booking` rechecks every term, and only the customer's button books.
- **Correction:** an unknown reference in a read or a plan returns `reference_not_found` and nothing runs. A write is still refused. After a rejected reply the one permitted retry may also call a tool.
- **Pilot limits:** 12 steps in a turn instead of 8, and 480 requests in a run instead of 240. The ceiling and its $4.50 cap did not change.
- **P01:** the search is no longer required, because the name is already in the context. No pilot case requires `search_clinic_knowledge` now, so the pilot does not measure how Muse asks for clinic text such as pre-session instructions. The offline suites still cover the tool.

## 2026-12-23 — No second approval for a Muse run

Owner asked to drop the repeated GitHub approval. The owner was the only reviewer of `muse-eval`, so it asked the same person twice.

- The pilot checkbox now confirms that the environment accepts `main` only, instead of a required reviewer.
- What still guards a run: the owner's GitHub account, a manual dispatch from `main`, the confirmations, the typed ceiling with its $4.50 cap, and no re-runs.
- The other two workflows that can read the Muse key relied on the reviewer alone. They now check the owner's account too.
- The settings are the owner's, in this order: limit the deployment branches of `muse-eval` to `main`, then remove Required reviewers. Without the first step, a workflow on any branch could read the key.

## 2026-12-23 — Package check only for its owner or on request

After the 22-conversation run, every price without a date told the customer that reception must verify the package, also when there was no package and nobody asked (P01, P03). The owner decided that the sentence appears only to a customer who has a package for that service or who asked about one. This amends BL-A03 rule 5 and is recorded as BL-A16. It is part of PR #421. Merge, each dispatch and its spend, and activation keep their gates.

## 2026-12-24 — New customer conversations before another run

- The owner does not repeat the 22 conversations now. New ones are written and tried first.
- Of 24 proposed conversations, the owner asked to write the first eight and try them offline in a PR. They are S01 to S08 in `customer_scenarios_v1.json`. Each expected result comes from an existing rule. No business rule changed.
- The file carries the same live approval as the 24-case manifest. It takes effect when the owner merges it, and only through the same protected workflow. Each dispatch and its spend still need their own approval.

## 2026-12-24 — The second set of customer conversations

- After the first eight, the owner declined several wordings of the three fixed cases and asked to continue the original plan. That is the rest of the 24 proposed conversations.
- S09 to S16 are written as proposed. S23 and S24 joined, because BL-A17 gave the Agent those facts. S24 names the service and the branch, so that it has one right answer. No business rule changed.
- The file carries the same live approval as the other two. It takes effect when the owner merges it. Each dispatch and its spend still need their own approval.

## 2026-12-24 — The medical line gives no advice

The owner was asked whether the medical handoff line should also tell a customer whose symptoms get worse to see a doctor. The answer is no: the line stays as #426 merged it (HF-01, KN-12).

## 2026-12-24 — The last six customer conversations

- S17 to S22 complete the 24 proposed conversations. They are in `customer_scenarios_v3.json`. No business rule changed.
- Two differ from the proposal. S17 expects 1800 and not the doctor's own 2000 (BL-A21). S18 asks for the nearest day "after it", because Monday and Wednesday are equally near to Tuesday.
- The owner approved one `customer_scenarios_2` run with a $1.00 ceiling. The new file takes effect when the owner merges it, and its run needs its own approval.

## 2026-12-24 — No price by doctor anywhere

Owner approved one PR that removes the price of a doctor from the system, after BL-A21. It covers every booking path, not only the Agent. It has no migration and deletes no saved value. Merge keeps its own gate.

## 2026-12-24 — Reception reads Arabic

All seven handoffs that Muse wrote in the last four full runs had an English reason, and reception reads that text in the inbox. The owner chose Arabic (BL-A22). One PR, no migration. S16 joins the repeats of the next run, because none of its other conversations has to end in a handoff. That run still needs its own approval. Merge keeps its own gate.

## 2026-12-24 — Reception sees the summary of a handoff

The Agent wrote a summary with every handoff, and the backend dropped it. The owner chose to save it and show it to reception (BL-A23). One PR, no migration, with one change on the inbox page. Merge keeps its own gate. The owner also approved one `customer_scenarios_3_and_repeats` run with a $1.00 ceiling, on main before this change.

## 2026-12-24 — After the 12 long conversations

- Run 51638511456 played 12 customers live on Muse. Eight of the eleven who wanted a booking got it, and no critical check failed. Seven conversations stopped at a side question.
- The owner chose that a non-medical question without a saved answer keeps going to reception (BL-A24). The other proposal, to answer that the clinic will check and continue the booking, was declined.
- TEXT-02 stays as it is. A press on a retired button books nothing. It now says why, and the backend checks the same request again and shows it with a new button, because a press is renewed intent.
- The last branch still comes only from an attended visit (OD-18, OD-23). An earlier booking or message in the conversation may only suggest a branch in the question.
- One PR, no migration. Merge keeps its own gate. No further run is approved.

## 2026-12-24 — After the second round of the 12 conversations

- Run 51670568018 played the same 12 customers with prompt v3.16. Seven of the eleven who wanted a booking got it, and no critical check failed. Two conversations ended for a technical reason: a reply was refused twice over the name of a claim, and an answer was cut at the output limit.
- The owner chose that "which one is better for me?" is answered with the prices and the clinic's own text, without an opinion, and the booking goes on (BL-A25). Handing it to reception was declined.
- RD-09 was already the rule and is now followed: a message with one part for reception still gets its known part answered. The backend writes those facts above the handoff line, which stays word for word. The clinic's text is left out beside a medical question. For a symptom, a reaction or an emergency the line stands alone.
- One PR, no migration. Merge keeps its own gate. No further run is approved.

## 2026-12-25 — Six more live customers

- The owner approved writing six new customers without a run. Claude plays every customer live: it reads each reply before it writes the next message, so a card holds no ready messages.
- No business rule changed. The new file takes effect when the owner merges it. A run needs its own approval with a ceiling.

## 2026-12-27 — After the third round of live customers

- Run 52046986199 played 13 customers with prompt v3.17. Eleven of the twelve who wanted a booking got it, and no critical check failed. One booking was lost to a date in one more pair of quotes.
- The owner asked first for a check that nothing else needs fixing and that the fixes cannot bring a new fault, and then approved the fixes in one PR.
- No business rule changed. TEXT-02 stays: an older button never books. When the newest details are the same visit, the press shows them again with a new button, as it already did after any other message.
- A lookup that found nothing free may now be shown with its days, as I15-T26 asks to say what was searched before widening it. A doctor or a device that cannot do the service is still never called busy.
- One PR, no migration. Merge keeps its own gate. No further run is approved.

## 2026-12-27 — Linka speaks to a woman unless the customer is a man

- The owner replaced the neutral form of 14 December (BL-A26). Most customers are addressed as women, and a man as a man when his name or his own words show it.
- The model decides from the start of the saved name and the customer's words. The code keeps no list of names (CORE-02) and does not use the saved gender, because the historical import writes the same value for everybody.
- Fixed sentences of the backend stay right for both. Reception is not told a sex that nobody stated.
- One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-27 — One second try for an answer refused because of its form

- The owner approved it (BL-A27). A wrong form used to end the turn at once, while a refused reply and a cut answer each had one more try.
- A wrong form now has one too, and never beside one of the others. A second bad answer goes to reception.
- No contract change, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-27 — Thirteen other live customers

- The owner preferred thirteen other customers over the same thirteen again: «لية نفس ال ١٣ ما نشغل ١٣ تانيين». L19 to L31 are written without a run. Claude plays every customer live, as before.
- No business rule changed. A run needs its own approval with a ceiling.

## 2026-12-27 — Fixes after the fourth live round

- Run 52125930070 played L19 to L31 with prompt v3.20. Twelve of the thirteen booked right and no critical check failed. One booking was lost: L28 asked if her visit was cancelled, and the Agent handed the finished request over again.
- The owner asked to check of every point first if it needs a fix and if the fix can bring a new fault, and then to start. The written answer for each point was given before any code.
- Two rules: BL-A28 (a visit for somebody else) and BL-A29 («بعد ٦» includes 6). BL-A28 was proposed and told to the owner, and is not in the owner's own words.
- The total of several services may be said before the details are shown. It is the same sum, and a covered service still shows no price (BL-A03). BL-A12 stays: when no doctor does every service, the customer now reads why, and is offered no split.
- The return of a conversation from reception after 48 hours is a rule of its own and has its own PR.
- One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-27 — A silent conversation comes back to the Agent

- The owner's rule: 48 hours after the last contact, a conversation that reception has comes back to the Agent (BL-A30). In L28 a customer wrote two weeks after a request that nobody had answered, and got no answer at all.
- It happens when the customer writes, and never by a timer. So reception keeps every open request until then, and no job has to be watched.
- Nothing in production changes: the only live caller is behind `agent_runtime_enabled()`, a constant `False`. A test plays an old conversation through the live inbound path and compares the request, the owner and the epoch.
- The amendment marks which parts are the owner's words and which are safety choices.
- One PR, on top of the fixes after the fourth live round. No migration. Merge keeps its own gate. No run is approved.

## 2026-12-27 — Thirteen everyday customers

- The owner asked for new customers who bring the common situations of a clinic, and not only what was fixed that day. L32 to L44 are written without a run. Claude plays every customer live, as before.
- No business rule changed. A run needs its own approval with a ceiling.

## 2026-12-28 — A rare situation goes to reception

- The owner's rule for fixes: «لو المشكلة الي محتاجين نصلحها سببها كان سيناريو قليل التكرار في الحياة الطبيعية يبقى بدل ما نعقد المشروع اكتر نسمح بأنه يتحول لخدمة العملاء».
- Of the four findings of run 52205336912, two are fixed: a weekday that became the wrong date (L44), and the price of one service in Latin digits. Both can reach any customer. The other two stay as they are: a missed visit goes to reception (L37), and a complaint is recorded before a wish for a person is answered (L35).
- One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-28 — The instructions are written again

- The owner asked to rework the prompt as well as possible without risk: nothing important deleted, what the code already does reliably may go, and a question to the owner where an opinion is needed.
- Every sentence of v3.23 was checked against the code, the contract and the 63 saved live conversations, and has a place in v3.24 or a reason to go. Of 261 sentences, 30 went because the code or a tool does or says it, or because they stood twice or had no use. The seven that told the model to book two people one after the other went by the decision below.
- The owner decided one of two questions: more than one person together goes to reception, «الشخصين للاستقبال» (BL-A31). It replaces the consecutive appointments of 24 December (BL-A19).
- The other, calling the customer by the first name, is our proposal and goes in unless the owner objects before the merge (BL-A32).
- No other business rule changed. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-28 — Eight customers for the new instructions

- #446 (prompt v3.24) is merged, and its effect on Muse is not measured. The owner answered «تمام» to eight new customers and one run of them with a ceiling of $1.00, after this set is merged. That is one run, and a second one needs its own approval.
- L45 to L52 are written without a run. Claude plays every customer live, as before. No business rule and no Agent code changed.

## 2026-12-28 — Twelve customers with other common requests

- Run 52348652947 (`live_customers_5`, ceiling $1.00) played L45 to L52 on prompt v3.24: 8 of 8 booked right, no critical failure, about $0.02. That approval is used.
- The owner asked for another test with different scenarios: «ممكن نعمل اختبار تاني بسيناريوهات مختلفة». They gave no number. L53 to L64 are written for it. No run of them is approved, and it needs its own yes with a ceiling.
- No business rule and no Agent code changed.

## 2026-12-29 — The Agent writes numbers in its own sentences

- The owner compared Linka with Linka Mini and chose its way for numbers only, with a way back: BL-A34. Every other rule stays Linka's own.
- In 83 saved conversations a price stood alone on its line 49 times of 60 and a length 9 of 14, and the hours that Muse spelled in words were not checked at all. The larger formal blocks (booking details 117 times, free times 53) are written by code and stay.
- Design choice, not the owner's: code reads the sentence itself, and the model does not list its facts first as in Linka Mini. A right price beside the wrong service can only be seen in the sentence.
- One PR on top of #449, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-29 — Twelve customers for the numbers

- #451 is merged (898abaac), and its effect on Muse is not measured. The owner asked for new customers: «جهّز عملاء جداد». L65 to L76 are written for it. No run of them is approved, and it needs its own yes with a ceiling.
- No business rule and no Agent code changed. The report of a run now keeps the reason of every refused reply.

## 2026-12-30 — DeepSeek through OpenRouter, and no Muse

- The owner chose `deepseek/deepseek-v4.1-flash-1214` on OpenRouter in place of Muse, always at the provider with the lowest price while testing, and then said not to keep Muse at all: BL-A35.
- Prices read on 30 December, for a million tokens (input, cached input, output): Baidu $0.015, $0.0003, $0.06, shown as 90% off; PrimaLabs $0.03, $0.018, $0.15; ModelRun $0.035, $0.001, $0.22. They change within days, so no price of a provider is written in the code.
- In four saved live runs (572 requests on Muse) 91% of the input was cached and the output was 2.5% of it. With those tokens a run of 12 conversations costs about $0.005 at Baidu, $0.015 at ModelRun, $0.035 at PrimaLabs and $0.026 on Muse. Without any caching it is $0.026 at Baidu. So sorting by the listed price gives the lowest real cost today. If Baidu's discount ends, it would pick PrimaLabs, where ModelRun is cheaper for us because of its cached price. The difference is about two cents a run, and the report shows it.
- Caching needs the same provider again. A fixed order by price gives that as long as the cheapest one answers. OpenRouter's documents do not say whether its own stickiness also works beside `sort`.
- The spend ceiling stays a real ceiling: a request names the highest price that it accepts, that price is reserved before it, and what OpenRouter reports as charged is settled after it. A charge that is missing, or above the reservation, stops the run.
- `parallel_tool_calls` and strict tool schemas are not sent, because Baidu does not list them and the request would go past it to a dearer provider.
- The Muse client, its key, its rates, the compatibility probe, the text smoke, their two workflows and the audio comparison of two Muse paths are removed. The GitHub Environment keeps its name, `muse-eval`: it is a setting of the repository with its own protection, and a new one would start without it.
- One PR, on top of #452. Merge keeps its own gate. No run is approved.

## 2026-12-30 — The first DeepSeek run, and the reply as a choice

- Run 52684648673 (`live_customers_7`, ceiling $1.00, one approval, now used) played L65 to L76: no booking, no critical failure, 45 requests at Baidu, $0.0024 charged. No answer held a tool call. 28 of 43 customer messages got an empty text that counted as a reply, and 11 got «لحظة أشوف لك» with nothing after it.
- The owner asked for the fix of both causes: «جهّز الـ PR». Both are in the code, and the instructions are the same, letter for letter.
- **First cause, likely and not proven:** each request offered the tools and forced the form of the reply (`response_format`) at the same time. In the one answer whose reasoning was kept, the model decided to call five tools and then wrote a reply. The documents of OpenRouter, DeepSeek and Baidu do not say what happens when both are sent. The request no longer forces a form, and the reply is one more call that the model can choose.
- `tool_choice` stays `auto`. DeepSeek's own API refuses `required` while the model thinks. A reply that comes as JSON text is still read. Any other text gets the second try of BL-A27, except the plain replies of the next entry.
- **Routing is the same.** Read on 30 December from OpenRouter's list: every provider under our highest price lists `tools` and `tool_choice`, Baidu first. One parameter less can only leave more providers in.
- **Second cause, proven:** our code took an empty text for a reply. It is now a wrong form: one second try, then reception (BL-A27). In 415 saved Muse replies there is none.
- Not measured: whether DeepSeek calls a tool now. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-30 — Right answers that never reached the customer

- Run 52744182252 (`live_customers_7`, ceiling $1.00, one approval, now used) played L65 to L76 again on #454: 6 of 12 booked right, no critical failure, 109 requests, $0.0240 charged. The model asked the clinic's system in 11 of 12, and no reply was empty. That fits the cause named in #454 and does not prove it alone, because Baidu served none of these requests.
- The other 6 went to reception, and none of them read a wrong fact. The owner asked for the fix: «جهّز الـ PR». Four changes, all in code. The instructions, the 13 tools and the business rules are the same.
- **A claim at the wrong result** (4 conversations here, 2 on Muse). `get_customer_context` ran first and the claim named it, with the value in the result after it. The claim now moves when only one result can hold it.
- **A booking reply without its details** (2 conversations here, 1 on Muse). The reply named the proposal and forgot `{{proposal}}`. The details are added at its end. A press still decides.
- **A whole reply in plain text** (6 conversations, 8 answers). 7 of the 8 can be read without a doubt, and are. That saves a request and keeps the second try for a real mistake.
- **Thinking that takes the room of the answer** (3 conversations in two runs). The second request thinks no more. An answer that breaks off with all its room used counts as cut, also when the provider calls it whole.
- **BL-A27 is not changed.** A wrong form and a refused reply still share one second try. The code needs it less often.
- **L71 stays as it is:** the clinic's text was searched with a short service name. Seen once, and the instructions ask for the exact name.
- **Why dearer providers answered 48 requests.** All 77 later requests of a turn went to the provider of its first one. OpenRouter documents that: it keeps a conversation where its prompt is cached, and cached input costs a small part of the price. Its `price` sort also counts what a provider really charges, with its cache, and not only the listed price. The routing is not changed.
- Not measured: how DeepSeek answers without thinking in the middle of a turn. Its documents do not say what a provider does with that. If one refuses it, the turn ends at reception, as a second cut answer does today.
- One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-30 — Three causes that sent the last four customers to reception

- Run 52756821628 (`live_customers_7`, ceiling $1.00, one approval, now used) played L65 to L76 on #455: 8 of 12 booked right, no critical failure, 109 requests, $0.0232 charged. The other 4 went to reception, and none of them read a wrong fact. The owner asked for the fix: «جهّز الـ PR». Three changes, all in code. The instructions, the 13 tools and the business rules are the same.
- **A claim that the reply does not use** (L70; 4 of the 12 conversations had one, and one of the run before). The model wrote the price itself, as BL-A34 asks, and sent the claim too. The reply was right and was refused for a placeholder that it did not need. The claim of a price is now left out when the text says it and the turn priced one service.
- **Two lookups in one reply** (L67 two branches, L76 two days). Code allowed one list for lookups that differ in their days, and nothing for two branches. A customer who asks which branch is nearer in time needs both. Each lookup now has its own place, under its own branch or day. The instructions still say that only the days may differ. That is stricter than the code and does no harm, so they stay (code first, the instructions last).
- **Clinic text out of reach** (L71 in both runs). The text stood under «ليزر إزالة الشعر - وجه كامل», and the seven searches of the two runs named «ليزر إزالة الشعر», which has none, or no service at all. The result was empty, as if the clinic had written nothing. It now says which services have a text that the search did not reach. No synonym was added: the model chooses the service, by CORE-02.
- **Left as it is:** in L76 the first reply also claimed free times from a result that asked a question. The second try is for that.
- Not measured: whether DeepSeek searches again after the new sentence, and how it places two lists. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-31 — Line breaks as letters, a right price that was not read, and a try for a cut answer

- Run 52969963347 (`live_customers_7`, ceiling $1.00, one approval, now used) played L65 to L76 on #456: 10 of 12 booked right, no critical failure, 118 requests, all at Baidu, $0.0093 charged. The other 2 went to reception, and neither read a wrong fact. The owner asked for all three fixes: «جهّز التلاتة». All are in code. The instructions and the 13 tools are the same.
- **A line break that arrives as letters** (5 of 39 replies, in 4 conversations). Baidu escapes it twice inside the reply call, and customers read `\n`. Never seen in the two runs before, which Baidu did not serve, nor on Muse.
- **A right price in plain text** (L76 lost, and two replies of the run before that recovered). BL-A34 has the model write one price itself, so a right answer may hold no placeholder, and only a placeholder made a plain text a reply. A price or a length that a quote of the turn holds, written with its unit, now does it too. An hour or a date never does, so «لحظة أشوف لك الساعة 6:45» is still asked for again. A right price with a promise after it is sent, as it is in the reply call.
- **A day in one word with its preposition** (L76, its second answer). «السبت 09/01/2027» passed and «للسبت 09/01/2027» was refused, because the check did not read that word as a day. It is not a matter of trusting an earlier reply: `context.now` lists the coming days, and SEM-04 stands. The same gap let a wrong weekday pass beside a date.
- **A day that nobody looked up is never free.** The check allowed the date of a coming day, or one that the customer had named, also in a sentence that calls it free, without a lookup in the turn that found it so. «الأحد 3/1 فاضي» is now refused then, so the two changes above cannot carry an old free day. No saved reply did this. Only the words right after a date are read, so a weekday without a date and «فاضي» before the day are still not checked.
- **A cut answer has its own try** (BL-A37). It changes BL-A27.
- **Only recorded:** a claim for a fourth result when there are three (L74), «حجزنالك» before the press (L75), and one reply to a man in the form for a woman (L70). Each was seen once.
- **Would L74 pass now?** Not known. The reply that was refused last would get the correction of BL-A27, and what the model would answer is not in the record.
- Not measured: anything on DeepSeek. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-31 — Twelve more everyday customers

- #462 is merged (98411255). The owner asked for new customers: «دمجت، جهّز عملاء جداد». L77 to L88 are written for it. No run of them is approved, and it needs its own yes with a ceiling.
- No business rule, no instruction and no Agent code changed.

## 2026-12-31 — The customer's weekday, a range that is no range, and «still free»

- Run 52987306175 (`live_customers_8`, ceiling $1.00, one approval, now used) played L77 to L88 on #463: 12 of 12 reached the right end, no critical failure, 141 requests, all at Baidu, $0.0106 charged. Three faults were put right inside the conversations. The owner asked for the fix: «جهّز الـ PR». Three changes, in data and code. The instructions, the 13 tools and the business rules are the same.
- **A weekday that was not read** (L79 and L85: «الأربع» looked up as Thursday; L88: «الحد» probably not read as a day; L77: «الاتنين» read as "both"). In L85 the booking details stood there for Thursday with a live button, and the customer noticed. `context.now` listed the coming days in English only. Each one now has the Arabic name beside it, the one that code writes in every reply. That is the clinic's calendar and no list of synonyms, so CORE-02 stands. The cause is likely and not proven: every wrong date stood on a bare name that is also a number, the other names were right each time, and the record holds no reasoning. A second model that got the records without our conclusion came to the same cause.
- **"Nothing is free" for hours that nobody looked up** (L83). The model wrote 12 AM for noon and asked for 10 AM to 12 AM. The code read an end at midnight only when it came less than 12 hours after the start, so `find_availability` searched nothing and answered that the hours are outside the working hours, which a reply may show as "nothing free". Its second lookup was right and found times, and the reply named the first. An end at midnight is now the end of that day, so this list is true and only wider than she asked. A range that still ends before it starts, such as 5 PM to 1 PM, is an open question and never an answer. A range or an hour in which the branch is closed stays "nothing free", also beside a lookup that found other times. So no claim is judged by what another lookup found.
- **«لسه متاح» after a date** (L78). It now counts as calling the day free, and needs a lookup of the turn that found it so. The day was free in fact.
- **Not built: a check of the booking's weekday against the customer's message.** Code would have to read which day the customer means. «الاتنين» is "both" as often as Monday, «مش التلات» names a day to leave out, a message can name two days or only ask about one, and the day often stands in an earlier message. That needs the word list that CORE-02 forbids. A field in which the model says the weekday that it understood would only catch a slip in copying: in L79 it wrote «الخميس» itself. What remains is what helped in L85: the details name the weekday, and only the press books.
- **Only recorded:** the claims at two searches in place of the quotes (L77), a question for a doctor's name that her visit already holds (L81), and slow replies (up to 30.6 seconds).
- Not measured: whether DeepSeek reads the days right now. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-31 — Twelve more everyday customers, most with a bare Egyptian weekday

- #464 is merged (46c7b294). The owner asked for new customers: «دمجت، جهّز عملاء جداد». L89 to L100 are written for it. No run of them is approved, and it needs its own yes with a ceiling.
- A card can now say which days the first lookup must be about (`first_lookup_days_from_start`). The runner compares them and marks another day as `first_lookup_on_another_day`, for a person to read. In run 52987306175 a weekday was misread and put right later, and the booking alone did not show it.
- No business rule, no instruction and no Agent code changed.

## 2026-12-31 — A price, a day and a doctor stay with what they belong to

- Run 53014050411 (`live_customers_9`, ceiling $1.00, one approval, now used) played L89 to L100 on #465: 10 of 12 booked right, L92 and L95 went to reception on their first message, no critical failure, 129 requests, all at Baidu, $0.0114 charged. The first lookup was on the right day for all 11 customers that had one. The owner asked for the causes and a general fix: «المهم الموديل ميتلخبطش بين اسعار الخدمات او جداول الايام». The changes are in data and code. The instructions, the 13 tools, their contract and the business rules are the same.
- **The wrong service** (L99: 1500 and 45 minutes for underarm laser, which is 550 and 15). Proven: the first answer of the turn was cut by its own thinking, and the next one, without thinking, already searched for «ليزر إزالة الشعر», the general service. Every number after that was right for that service, so each check passed. Likely: that it ran without thinking is why. With thinking the same model got three such names right. A second model read the records without our conclusion and came to the same cause.
- **The wrong list** (L90: "Wednesday has free times" above Tuesday's empty list). Proven: the model looked up Tuesday, then Tuesday to Wednesday, and tied the list to the first lookup, in both of its replies. The refusal of the first one, for «بعد 6:», was needless and hid that.
- **The common root: the model counts the results, and counts wrong.** In runs 2 to 6 it named a result that cannot hold the fact in 29 of 129 claims, each time as if the results before it were not there. L95 and both faults of L90 and L99's first reply are of this kind. Now each result says its own number, so a claim copies it. As many claims as results that can hold them stand for all of them, in order. A search that found only doctors, and a call that was refused, leave no doubt about a price any more.
- **Free times:** when the same question was asked again for more days, the times that were found stand beside the full day. A list is refused under the full name of another branch, or right under a day that the text calls free and that has no time in it. A result that covers several days names those with nothing free, because a full day that is not named is likely why the model looked again in L92 and lost its second try there. An hour before a colon is read as an hour.
- **Prices:** a price that code puts into the text is checked under the name beside it, like one that the model wrote. Before, only the typed one was. A quote or a lookup of a service under whose name the clinic lists narrower ones says so and names them. It compares the clinic's own names with each other and never the customer's words, so CORE-02 stands.
- **Doctors** (L99: a doctor who is not there on Sundays). Proven: no code looked at a doctor's name, and an exact time gave only a reference. The time now says who is free, and a sentence that offers it with another doctor is refused.
- **More room for one answer** in the live customers: 4,096 tokens and not 2,048. In runs 2 to 6 14 of about 600 answers reached the limit, in 11 turns, and 6 of these turns ended at reception or failed. Expected to help, not proven. The ceiling holds as before.
- **What stays possible:** the model can still take the general service for the one that the customer named, and say it by its own name and with its own right price. Code cannot see that without reading what she meant. The note in the result and the room to think make it less likely, and the name in the reply lets the customer see it.
- **For the owner to decide: whether a turn that was cut once may think again.** BL-A37 says that it does not. The six such turns with the rule: four ended at reception, one was the wrong price of L99, one was right. Thinking again risks a second cut answer, and that one has no try left.
- **Not built:** matching the customer's word to a service (CORE-02). A stop that makes the model confirm a general service: it needs a new field in the contract or in the service data. The full service name inside every price: in L99 the name in the reply was the full and right name of the service that was priced.
- Replayed for free: 1,511 saved texts. One of them is read in another way, the true sentence of L90. Of 74 prices in their place none stands under another service. Of 78 single lists none stands under another branch. Four sentences offer an hour with a doctor, and the wrong one is refused.
- Not measured: whether DeepSeek copies the number, and uses the note. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2026-12-31 — Twelve more everyday customers, who name areas in their own words

- #466 is merged (afc38fe9). The owner asked for new customers: «دمجت، جهّز عملاء جداد». L101 to L112 are written for it. No run of them is approved, and it needs its own yes with a ceiling.
- A card can now say which services the first question about a price or a free time may be about (`first_services`). The runner compares them and marks another one as `first_question_about_another_service`, for a person to read. In run 53014050411 the price of the general laser service was given for underarm laser. The customer objected. One who does not would leave a right booking and no other trace.
- These customers have 4,096 output tokens, as L89 to L100 now have.
- No business rule, no instruction and no Agent code changed.

## 2027-01-01 — A bare hour, Sunday as customers write it, and an hour that two branches share

- Run 53043582943 (`live_customers_10`, ceiling $1.00, one approval, now used) played L101 to L112 on #467: 12 of 12 booked right, nobody went to reception, no critical failure, 136 requests, all at Baidu, $0.0126 charged. #466 held: no first price or appointment for a wrong service, 0 of 26 claims at a wrong result (29 of 129 before), and no answer reached 4,096 tokens. The owner asked for the three faults that were left: «جهّز الـ PR». The instructions, the 13 tools and the business rules are the same. Only the description of one field of the contract is longer.
- **An hour after a weekday, without «الساعة»** (L102, L104, L106, L111). Of the eight such requests on DeepSeek whose hour could be lost, four lost it. With «الساعة», a part of the day or «ونص» none of 28 did. Proven: L104 and L106 read the number as a day of the month in their own words, L111 looked up another hour, and nothing that the model is shown says what such a number is, while the list of coming days puts a date beside each weekday. Likely: that this is why. A second model that got the records without our conclusion came to the same cause. `requested_time` of `find_availability` now says it.
- **Sunday** (L101, L103; L88 before them). Proven: the days in `context.now` carry the Egyptian names except this one, «الأحد». Customers write «الحد», which is also "the limit". L103 read «أيوه ينفع» about a full Sunday, the only false fact of the run. Likely, not proven, that the name is why: in Arabic letters three of its four first uses went wrong, and "el 7ad" none of four. The list now says «الأحد (الحد)». It is the clinic's calendar and no list of synonyms, so CORE-02 stands. Customers still read «الأحد»: the second name is taken out of a reply that copies it.
- **An hour that is free in both branches** (L105). Proven: without a name, code wanted the whole free time to be the same in every lookup, so "after 5 in both branches" was refused when one was free until 6:45 and the other until 9:45. Now it is enough that they share the start. Nothing after that start counts as shared, because a free time ends when its last session does, and that says nothing about a later start. An hour that one of them does not have is still refused when the sentence says it of "both". When it names the two, each may still have its own start, as before, so «الساعة 5 متاح في فرع نصر وفرع زايد» passes when only one has it: refusing that also refused true sentences such as "Zayed is full but Nasr City has five". An end that only one of them has is refused there now.
- **Not built: a note when the planned hour is not the number in the customer's last message.** Over 216 saved plans it speaks up four times and is right once: «بعد 6», «أخلص 9؟» and a child of 4 are the others. It misses three of the four customers, and it comes after the booking details are made. Looking only at a number beside a weekday needs the word list that CORE-02 forbids.
- **Only recorded:** Wednesday's booking shown again under a right answer about Tuesday (L110, once), and a branch offered that does not remove tattoos (L105, as in L94 and L98).
- **Seen while testing, not changed:** «السبت 2» on the first of the month can also be the date, and is now an hour. The details that the customer presses show the day and the hour. «بعد 5 فيه مواعيد» passes when the lookup of the turn found nothing at all. No saved reply says it. When the branches start at different hours, "after 5 in both" is still refused although it is true, and that costs the second try.
- Replayed for free: all saved turns with lookups of two branches or services hold four texts with numbers. L105's now passes and the other three are read as before. In 40,000 made-up sets of free times, 491 true sentences pass now that were refused, and 174 false ones are refused that passed. The price: 28 true ranges said of two named branches are refused, and 2 false ones pass, where a branch has a break between two free times that the check does not see.
- Not measured: whether DeepSeek uses the two texts. Every clock of the live customers on DeepSeek stood between 31 December and 15 January, so an hour that was said was mostly a coming date too. That makes the misreading more likely in the test than on another day. One PR, no migration. Merge keeps its own gate. No run is approved.

## 2027-01-01 — Twelve more everyday customers, who say an hour as a bare number

- #468 is merged (ad1068bd). The owner answered «ابدأ بالاتنين» to two free pieces of work: a fixed clock for five old tests, and twelve new customers. L113 to L124 are the second. No run of them is approved, and it needs its own yes with a ceiling.
- A card can now say whether the bare number of its customer is a day of the coming two weeks (`numbers` and `coming_date` in `start`), and the runner starts it in such a week. In four cards it is one, and in seven it is not, so a run shows both. «الخميس 6» never starts in a week whose Thursday is the 6th, because both readings are then right. The day of a card can be up to five weeks after the run.
- No business rule, no instruction and no Agent code changed.

## 2027-01-01 — Twelve more everyday customers, and a written answer about another clinic's sessions

- The eighth DeepSeek run (53070704821) played L113 to L124: 11 of 12 booked and nobody read a wrong fact. L116 asked whether she can go on with laser sessions that another clinic began. Nothing was written, so she went to reception. That is BL-A24 as it stands, and her card was wrong to expect a booking.
- The owner chose «جهّزهم بالجملة»: twelve new customers, L125 to L136, with one sentence in the text of the test clinic: «اللي بدأت جلسات ليزر في عيادة تانية تقدر تكمّل عندنا، والدكتور يحدد الباقي». Only L125 and L126 have it. In L125 it is general text, and in L126 it stands under his service, because a clinic can write it either way and the two are searched differently. No run is approved, and it needs its own yes with a ceiling.
- `clinic_text` in a card takes the key `general` for a text that belongs to no service.
- No business rule, no instruction and no Agent code changed. The real clinic's text was not touched.

## 2027-01-01 — Three months of one clinic, with a live reception

- Owner: start with the recommendations of the plan (Ramadan and Eid, 28 customers, the written policy of reception, fixes only after the two trial weeks). Tests run on GitHub Actions.
- The evaluation alone gives the product another clock and marks the messages of reception as delivered. The product's services are used as they are. Found while building: none of them needed a change.
- Each stage needs its own approval. This one covers the tools and no run.

## 2027-01-01 — What the two trial weeks showed: a laser price, and the services that have a text

- Runs 53140853544 and 53145101387 (`three_months_week_1` and `_week_2`, one approval each, both used) played 18 conversations of the one clinic: all ended right, 9 of 9 bookings right, no critical failure, 155 requests, $0.0162. The owner had chosen to fix only after these weeks, and answered «جهّز الـ PR» to these two. The instructions, the 13 tools and the business rules are the same.
- **A laser price waited for the branch** (T04, T23: the only two who asked for a hair removal price before a branch). Proven: `quote_services` answered `branch_required` for every device service, and the branch was only used to see that it is active. `ServiceDevicePrice` belongs to the clinic. T04 was then told that the price depends on the branch, the only false fact of the two weeks. Now any active branch reads the devices. A free time and a booking still need the branch, and the package device still comes first (BL-A13).
- **A question with a written answer went to reception, with no search** (T07; L125 and L126 in run 53096457283). Proven: the model sees the names of the services and nothing says which of them have a text. Likely, not proven, that this is why. `context.catalog` now holds `clinic_text_to_search`: these services, in the words that the search finds them by, and whether there is a general text. The services alone would read as all that the clinic wrote. It is absent when the clinic wrote nothing.
- What may stand in its way: the instructions say not to search for a name that the catalog already lists, which is meant for finding a reference. They were left as they are. The name of the key says what it is for, and the next run shows whether that is enough. T07 began with a symptom, and a symptom goes to reception at once (HF-01), so it may do so again. That rule did not change.
- **Two events of the story were wrong, not the Agent.** The full Thursday ended at closing time, which is itself the last start (BL-A01), so 22:00 was free. The event that closes T13's task on 24 January did not expect reception to close it before, as it did on the 16th: it now gives no work when no task is open, and the log says only that. The version and the places of the events are the same, so the saved clinic goes on. Weeks 3 to 5 were played from the real file of run 53145101387 with a script for every person: 20 of 20.
- Only recorded, as the owner was told: a one-visit total nobody asked for (T02), a form of address that changes (T04), and the wording faults of both weeks.
- Not measured: whether DeepSeek says the price at once, and whether it searches more. One PR, no migration. Merge keeps its own gate. No run is approved.
