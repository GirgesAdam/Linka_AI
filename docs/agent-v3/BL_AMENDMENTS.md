# Business Logic v1.7 — explicit owner amendments

This file records explicit owner amendments to the Business Logic v1.7 handover. It does not edit, replace or silently reinterpret the source file under source/.

## BL-A01 — Last allowed appointment start may equal closing time

- **Date:** 14 December 2026
- **Authority:** Explicit owner decision recorded for Linka Agent V3.
- **Supersedes for V3:** The start-time boundary in Business Logic v1.7, I15.2(هـ) and I15-T16, only to the extent that those clauses require an appointment to finish within branch/doctor working hours.
- **Decision:** Branch and doctor end times are the **last allowed appointment start**, matching the legacy booking engine semantics. A clinic may accept a booking whose start time is exactly the branch/doctor closing time.
- **Session end:** The booked session may finish after the branch or doctor's closing time. Working-hours end is not a required session-finish boundary.
- **Unchanged protections:** The amendment does not permit overlap with existing appointments, devices, availability blocks, buffers or other occupied resources. All eligibility, duration, tenant-scope and authorization checks remain in force.
- **Implementation evidence:** W1/W2 parity test on the isolated PostgreSQL database: `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics`, comparing V3 availability/exact-slot starts with legacy `calculate_availability`, including a start exactly at closing.
- **Source handling:** Do not edit Business Logic v1.7 source. This explicit amendment is linked from STATUS.md and DELIVERY_PLAN.md.

Any broader change to working-hours semantics requires a separate explicit owner decision.


## BL-A02–BL-A11 — Owner-approved V3 scope reset | 14 December 2026

The owner approved a simplified Agent scope and reception-owned billing model on 14 December 2026. The full, controlling amendment and implementation plan are recorded in [OWNER_SCOPE_AMENDMENT_2026-12-14.md](OWNER_SCOPE_AMENDMENT_2026-12-14.md).

In summary: the Agent may report verified per-service package coverage and answer read-only package/Pulse questions, but it cannot select or apply billing, reserve/consume entitlements, buy packages, collect payments or refund. Reception owns those operations. Multi-service booking remains in scope; service prices are hidden for items covered by an eligible customer-owned package, and package offer prices are shown only after the customer asks. The Agent retains a 13-tool surface, deterministic first-eligible doctor selection, read/list and attendance-confirmation scope, staff-owned follow-ups, transcription Path B, one active task, and the existing verified resource sources.

The same amendment records the confirmed reception UI/API gap for assigning an already-owned package to an existing primary appointment or an already-created additional-service line. These are required staff-only implementation items.

This amendment does not edit the Business Logic v1.7 source. Where its scope decisions conflict with older OD wording or the earlier 18-tool contract, this dated owner amendment governs V3. The consolidated architecture, delivery/build/acceptance plans, 13-tool target inventory, scope-aware traceability crosswalk and revised 24-case pilot target are tracked in draft PR #390. Active runtime contract, schema loader, gateway, registry, scorer, runner and application implementation remain separate follow-on work.


## BL-A12 — Multi-service booking requires one common doctor | 14 December 2026

- **Authority:** Explicit owner selection of option A on 14 December 2026.
- **Decision:** All services requested for one visit must be represented by one Appointment record and assigned to one doctor who is eligible and available for every requested service.
- **No common doctor:** If no single doctor can perform all requested services, the Agent must hand off the complete request to reception. It must not split the request into consecutive appointments, create a visit group, or silently substitute a doctor.
- **Service validation:** Validate and quote each requested service independently before presenting the complete proposal. Execute all approved service items as one atomic appointment operation.
- **Supersedes for Agent V3:** The multi-doctor consecutive-appointment behavior in OD-14 and OD-22. Reception may coordinate a different arrangement manually outside the Agent flow.
- **Unchanged:** Multi-service booking remains in scope. A single appointment is not permission to bypass service, doctor, device, branch, time, availability, approval, tenant or idempotency checks.
- **Source handling:** Business Logic v1.7 remains unchanged; this dated owner amendment controls the V3 Agent behavior.


## BL-A13 — Offer the package device first | 15 December 2026

- **Authority:** Explicit owner decision recorded on 15 December 2026.
- **Decision:** When the customer asks for a service and owns an eligible package for that service that is tied to one specific device, the Agent asks only whether the customer wants to book the session on that device from their package. It does not list the other compatible devices and their prices in that case.
- **Decline or other device (owner follow-up, 15 December 2026):** If the customer declines the package device, the Agent lists the **other** compatible devices with their verified prices (OD-08a) and binds the customer's choice. If only one other device exists, it is offered directly. If the customer names another device, that device is used. The decline is remembered on the booking task, so the Agent does not offer the package device again for that request.
- **Meaning of approval:** Approving the displayed proposal means the customer wants the booking on that device. The actual package deduction stays with reception (BL-A02). The Agent never reserves or consumes the package session.
- **Implementation:** `Gate._preferred_package_device` in `backend/app/agent_v3/tools/registry.py`. `quote_services` and `find_availability` prefer the package device when no device is named; `plan_booking` uses it when the task has no device and the displayed proposal names it. The plan may leave the device out or name this one, because the quote returned it. Any other device that nobody chose is refused. The optional `package_device_declined` input on both read tools excludes that device after a decline. Packages that cover any device, or several different devices, do not steer the choice.
- **Evidence:** `test_package_device_is_offered_first_and_booked_without_using_the_package`, `test_customer_can_decline_package_device_and_choose_another`, `test_decline_lists_the_other_devices_with_prices`, `test_decline_with_one_other_device_books_that_device` `test_the_plan_may_name_the_package_device` and `test_inactive_package_does_not_steer_device` in `tools/agent_v3_eval/integrated/test_wp13_behavior.py`.

## BL-A14 — Booking task lives 48 hours, proposal lives 24 hours | 15 December 2026

- **Authority:** Explicit owner decision recorded on 15 December 2026.
- **Supersedes for V3:** The 168-hour booking-flow lifetime in ST-05, only for the V3 booking task.
- **Decision:** The booking task (service, device, date, time and other details the customer gave) expires 48 hours after its last activity. After that the customer starts the booking again. The booking proposal (the final summary awaiting approval) still expires 24 hours after creation.
- **On return within the window:** availability and price are verified again at planning and at execution, as before.
- **Implementation:** `agent_v3_task_ttl_hours` (default 48, configurable 1–168) in `backend/app/core/config.py`, used by `load_tasks`; `agent_v3_proposal_ttl_hours` stays 24.
- **Evidence:** `test_task_ttl_is_48_hours`, `test_proposal_ttl_is_24_hours` and `test_B12_expired_proposal_is_replaced_and_redisplayed`.

## BL-A15 — Independent devices and primary-only scheduling | 22 December 2026

Owner clarification for OD-08, OD-08a, MS-03, MS-10, T33 and MD-T02. This supersedes shared-device requirements and any inference that every device must have a free slot.

- Resolve device assignments independently. Respect an explicit compatible choice for its service only. Apply BL-A13 per service. Otherwise inherit the reference device when compatible, select a sole compatible alternative or present priced choices. Never silently replace an explicit incompatible choice. Device-free services have no device.
- On creation, the longest effective duration (including the chosen device variant) determines the primary service. Customer order breaks ties. Only that service determines duration, buffers and scheduling occupancy. Only its device reserves capacity. Additional devices can be busy elsewhere and create no reservation. No extra time or slot is added. Later additional-service edits preserve original timing.
- Keep one appointment, one common eligible doctor, category rules, primary resource checks and atomic execution. MD-T06 concerns primary resource conflicts and doctor eligibility. Secondary-device occupancy alone is never a conflict. Preserve independent compatibility, per-line pricing, package and Pulse validation, staff-only financial writes, immutable display and trusted confirmation.

## BL-A16 — The package check is mentioned only to its owner or on request | 23 December 2026

- **Authority:** Explicit owner decision recorded on 23 December 2026, after reading the 22-conversation pilot run 51364255185 (P01 and P03).
- **Supersedes for V3:** The last part of BL-A03 rule 5, "state that reception must verify any package question", when nobody raised a package question.
- **Decision:** When package coverage is unknown, usually because the price has no date yet, the reply says that reception must verify the package only in two cases: the customer owns a package for that service, or the customer asked about a package. For everyone else the reply gives the price and does not mention package coverage.
- **Owns a package:** an active package for the same service, not expired or cancelled, with a remaining session, on any device.
- **Unchanged:** A price without a date never confirms and never denies coverage. A covered session still shows no price (rule 1). The question about package-offer prices when an active offer exists stays for a customer with no eligible package (rule 4). The rule applies to each service separately.
- **Implementation:** `quote_services` returns `customer_has_package` for each service. The price list uses it, and the instructions tell the model when to mention the check. Whether the customer asked is for the model to understand (CORE-02).
- **Evidence:** `test_a_price_without_a_date_says_if_the_customer_has_a_package`, `test_a_price_list_mentions_the_package_check_only_to_its_owner`, `test_a_customer_who_asks_about_a_package_gets_no_guess` and `test_the_package_answer_can_stand_beside_a_price_list` in `tools/agent_v3_eval/integrated/test_full_pilot_findings.py`.

## BL-A17 — The Agent states package sessions, address, hours and session length | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026.
- **Decision:** The Agent answers from the clinic's own tables: sessions left and the last day of the customer's packages (PK-01, BL-A04), the address, phone and weekly opening hours of a branch (KN-07, RD-14), and how long a session takes (RD-01).
- **Unchanged:** It never states what was paid or what is left to pay on a package. A field that the clinic did not save is never invented. Weekly hours do not prove a free appointment.
- **Limits:** Sessions left do not count a session that is reserved for a coming visit. Packages are not stated when another system owns payments. Weekly hours do not show a one-off closure. The session length is the one that booking uses. It does not read the optional length of a doctor, which booking ignores.
- **Implementation:** the claims `packages`, `branch_info`, `branch_hours` and `duration` in `backend/app/agent_v3/reply/__init__.py`, `backend/app/agent_v3/tools/branch_facts.py`, the topics `branches` and `hours` of `search_clinic_knowledge`, and `duration_minutes` in `quote_services`. No new tool.

## BL-A18 — A complaint is recorded and the booking goes on | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026: record it and complete the booking.
- **Supersedes for V3:** The complaint handoff in HF-01, for a complaint that is not medical. It confirms ARCHITECTURE_SPECIFICATION section 3.4.
- **Decision:** The Agent records the complaint once with `create_support_request`, says that it is recorded, and continues the booking in the same reply. A customer who asks for a person still gets a handoff. A medical concern still goes to reception at once.
- **Priority (HF-01):** a complaint, and a medical handoff, reach reception with high priority. The code sets it. Before this, every request of the Agent was saved as normal. The contract has no category for an urgent medical case, so that one is high too.

## BL-A19 — Two people at the same time get consecutive appointments | 24 December 2026

> **Replaced by BL-A31 on 28 December 2026.** More than one person now goes to reception. The text below is the history.

- **Authority:** Explicit owner decision recorded on 24 December 2026.
- **Decision:** When a customer books for more than one person, each person gets an appointment and the appointments follow one another.
- **Not affected:** BL-A12. Several services for one person are still one appointment with one common doctor.
- **How it works:** each appointment has its own proposal and its own button. The second is looked up after the first is confirmed. Both are on the record of the customer who writes, because only that customer is verified. The other person's name is in the appointment note.
- **Limits:** the Agent checks first that the day has room for everyone in a row. The second time is not held while the first is waiting, and the reply says so. A package of the customer who writes can show as covering the second appointment too. Reception decides that at the visit (BL-A02).

## BL-A20 — What the Agent calls itself | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026.
- **Decision:** When a customer asks, the Agent says that it is the smart assistant of the clinic, by the clinic's name. It never says or suggests that it is a person.

## BL-A21 — The price of a service does not depend on the doctor | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026.
- **Supersedes for V3:** BK-17 and DR-07 where they expect a doctor to change the price.
- **Decision:** The Agent gives the price of the service, and never offers or compares a price by doctor.
- **Everywhere, not only the Agent (owner approval, 24 December 2026):** reception booking, additional services and a service change by staff use the price of the service too. Laser services keep their price per device.
- **What stays:** the `custom_price_minor` column of `doctor_services`, like the unused length beside it. Nothing reads it, and the API accepts only null. A price saved there before is not deleted by this change, but no booking uses it. Saving that doctor and service again clears it. An existing appointment keeps its price until staff move it, because a move already takes the current price.

## BL-A22 — Reception reads Arabic | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026: write it in Arabic.
- **Decision:** What the Agent writes for reception is in short, plain Arabic, whatever language the customer uses. It names services, doctors, branches and visits. It never holds an internal reference, a tool name or an error code.
- **Where:** the reason and summary of a handoff, the title and description of a support request, the reasons that the backend writes when a turn cannot finish, and the reason for a WhatsApp picture, file or voice note that goes to reception.
- **How it works:** the model writes the Arabic, because the instructions ask for it. The code writes the labels and its own reasons, and puts a name in place of a reference or drops it. The code never refuses a handoff because of its wording: a customer who needs reception gets it.
- **Not affected:** requests saved before this change keep their text. What staff write themselves stays as it is.
- **Evidence:** `tools/agent_v3_eval/integrated/test_reception_text.py`. The pilot marks a conversation for review when reception would read English or a reference. The Arabic of Muse is not measured yet.

## BL-A23 — Reception sees the summary of a handoff | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026: save the summary.
- **Decision:** The summary that the Agent writes with a handoff is saved and shows under the reason in the inbox. The missing information and the name of the linked record are saved with it. BL-A22 applies to all of them.
- **Who sees it:** staff only. It is not in the reply to the customer or in the answer about a request's status.
- **A second handoff on an open request** adds its summary and never replaces the first. The last five stay. The missing information is replaced by the latest list.
- **Before this:** `merge_handoff_context` kept only the fields it knew, so these were lost. Requests saved then have no summary.
- **Evidence:** `backend/tests/test_handoff_intelligence.py` and `tools/agent_v3_eval/integrated/test_reception_text.py`.

## BL-A24 — A question without a saved answer goes to reception | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026: keep handing over as now.
- **Decision:** When a customer asks something that is not medical and the clinic saved no answer to it, the whole conversation goes to reception and the Agent stops answering until staff give it back. The Agent does not guess, and does not keep the booking going beside the question.
- **Not affected:** a question that a tool or the clinic's text answers is answered. That includes a doctor's specialization, services and branches (KN-09, never a ranking), and how a booked visit is changed later: reception does it (RS-03, BL-A07). A complaint is recorded and the booking goes on (BL-A18).
- **An unconfirmed booking:** reception reads that nothing is booked and which booking the customer saw. The customer reads that it is not confirmed yet. The medical line keeps its own words.
- **Evidence:** `tools/agent_v3_eval/integrated/test_unconfirmed_booking.py`. FakeModel scripts the wording, so the effect on Muse is not measured.

## BL-A25 — "Which one is better for me?" is answered and the booking goes on | 24 December 2026

- **Authority:** Explicit owner decision recorded on 24 December 2026: continue.
- **Narrows:** BL-A24, for this one question. It is not a question without a saved answer.
- **Decision:** When a customer asks which of several services is better for them, the Agent gives the prices and what the clinic's own text says about them, says that it cannot decide which one suits the customer, and continues the booking.
- **Never:** it does not rank the services, recommend one or describe an effect that the clinic did not write (KN-12).
- **Medical:** when the customer mentions a pregnancy, an illness, a symptom or a medicine, the conversation goes to reception as medical, as before (HF-01). The medical line keeps its own words.
- **How it works:** the model understands which of the two it is (CORE-02). The code lets one reply hold the price, length or clinic text of several services, also when they were read one after the other.
- **Evidence:** `tools/agent_v3_eval/integrated/test_second_round_fixes.py`. FakeModel scripts the wording, so the effect on Muse is not measured.

## BL-A26 — Linka speaks to a woman unless the customer is a man | 27 December 2026

- **Authority:** Explicit owner decision recorded on 27 December 2026, in these words: «خليه يخاطب بصيغة ست ويبقى دة الغالب الا لو اسم الي بيكلمه راجل او واثق انه بيكلم راجل.»
- **Replaces:** the neutral form of address in the decision log, 14 December 2026.
- **Decision:** In Arabic the Agent addresses the customer as a woman. It addresses a man as a man when the first name is a man's name, or when the customer's own words make it certain.
- **How the cases fall:** a missing name, a phone number or a name that both have means a woman. The customer's own words win over the name. The one who writes counts, not the person they book for. The form stays the same through the conversation unless the customer's words change it. When those words are too old to be shown, the form of the last replies stays.
- **How it works:** the model decides (CORE-02). The code shows it how the saved name starts, from the first message: two words at most, and never a word without letters, such as a phone number. One word is not enough, because it can be a title or half a name («المهندس كريم», «نور الدين»). The word after a first name can be the father's, and the instructions say so. It keeps no list of names, and it does not use the saved gender: the historical import writes "female" for every new customer, and nobody checks the other sources.
- **Fixed sentences:** the line about the confirmation button, the question about the hour and the message sent when a turn stops at reception now fit both. No other sentence that the backend writes to a customer takes a side.
- **Reception:** this is a form of address and not a fact. In what the Agent writes for reception, «العميلة» still needs the customer's own words, and otherwise it is «العميل» (BL-A22).
- **Not affected:** English replies, the clinic's own text, and message templates.
- **Evidence:** `tools/agent_v3_eval/integrated/test_form_of_address.py`. FakeModel scripts the wording, so the effect on Muse is not measured.
- **Known gap:** the import saves the first word of a name apart from the rest. When that word is whole but not enough («نور» and «الدين», «المهندس» and «كريم»), only that word is shown, and the customer is addressed as a woman until their own words show a man. The family name of every customer is not sent to the provider to close this.

## BL-A27 — One second try for an answer refused because of its form | 27 December 2026

- **Authority:** Explicit owner decision recorded on 27 December 2026, in these words: «ضيف المحاولة التانية».
- **Decision:** When the backend refuses Muse's answer because of its form, Muse is told which rule it broke and may answer once more. A second bad answer goes to reception, as before.
- **Which answers:** only what Muse writes and can write again: a value or a field that the contract does not accept, a missing field, an unknown tool, arguments that are not one JSON object, several calls at once, no answer or several, and a reply with a wrong form. Not a budget or spend stop, a timeout, a provider error, the input limit, contracts that are not approved, or a provider envelope that Muse does not write. Since BL-A35 several calls at once are a wrong form only when a handoff comes first: otherwise the first one runs. A reply without words counts too since 30 December 2026: an empty text, or only spaces and punctuation.
- **Changed by BL-A37 (31 December 2026):** a cut answer has a try of its own, before or after this one. The rest of this rule stands.
- **Once, and alone:** a customer's message gets one correction of a form at most, and only when no other second try was used in it. After it, a refused reply and a cut answer get none. So it adds no request to a message that already had one, and nothing loops. The older two keep the one try that each of them had, because taking one away could end a booking that goes on today. Since 30 December 2026 a cut answer is asked for without thinking, because the thinking had taken its room, and the rest of that turn does not think either.
- **What does not change:** nothing of a refused answer runs, is kept as a call or is sent. A call that ran in the turn does not run again. The contracts and what is read from an answer are the same. The second request has its own reservation, so the ceiling holds and the refused request is paid for and counted.
- **What Muse reads:** the tool, the field and the rule of the contract. Never the value, and never a field or tool name that it made up.
- **Evidence:** `tools/agent_v3_eval/integrated/test_second_try.py` and `tools/agent_v3_eval/tests/test_model_gateway.py`. Provider answers are scripted, so whether Muse corrects itself is not measured.

## BL-A28 — A visit booked for somebody else | 27 December 2026

- **Authority:** Proposed to the owner on 27 December 2026 with the findings of run 52125930070. The owner answered the list with «شوف النقط دي هل فعلا محتاجة تتصلح ... وابدا», was then told that this rule goes in, and did not object. It is not a decision in the owner's own words.
- **Extends:** BL-A19, which was about more than one person, to one other person. BL-A31 replaced BL-A19, and this rule stays.
- **Decision:** When the visit is not for the customer who writes, the Agent asks for that person's name, puts it in the note of the visit and says that the visit is saved on the record of the customer who writes, because only that customer is verified.
- **The note is shown:** the booking details show it under «ملاحظة للاستقبال», so the customer sees before the press what reception will read. This holds for every note that the Agent writes. A note with a number, a currency or a system word of its own is saved and not shown, because the Agent may not write those to a customer. A long note is shown short. A reference is taken out of it (BL-A22).
- **Not affected:** the other person's own file and visits stay private (CORE-06). A package of the customer who writes can show as covering the visit, and reception decides that at the visit (BL-A02).
- **Evidence:** `tools/agent_v3_eval/integrated/test_fourth_round_fixes.py`. FakeModel scripts the wording, so the effect on Muse is not measured.

## BL-A29 — "After six" includes six | 27 December 2026

- **Authority:** Explicit owner decision recorded on 27 December 2026, in these words: «بعد ٦ سيبها تشمل ٦ عادي».
- **Decision:** A search for free times after an hour starts at that hour. Before this it started at the next free start, 18:15.
- **Not changed:** "before six" still leaves 18:00 out. The owner spoke only of "after".
- **Where:** `backend/app/services/availability_windows.py` and `filter_time_starts` in `backend/app/services/requested_time.py`. Only Agent V3 reads them. Reception's own calendar and the older agent code do not use this comparison.
- **Evidence:** `backend/tests/test_agent_v3_time_resolution.py` and `tools/agent_v3_eval/integrated/test_fourth_round_fixes.py`.

## BL-A30 — A silent conversation comes back to the Agent after 48 hours | 27 December 2026

- **Authority:** Explicit owner decision recorded on 27 December 2026, in these words: «مش المفروض لما المحادثة تتحول لخدمة العملاء ترجع تاني لل agent بعد ٤٨ ساعة من بعد ارخ تواصل».
- **Extends:** HF-13, where only a person gives a conversation back.
- **Decision:** When a customer writes and the last contact in a conversation that reception has was more than 48 hours ago, the conversation comes back to the Agent and the Agent answers.
- **When:** only when a customer message arrives. Before that nothing moves, and reception sees the open request as today.
- **Safety choices, not the owner's words.** The first two were told to the owner on 27 December 2026. The others are the reading of "contact" and what keeps a request from being lost:
  - A medical request or a complaint, and any request with a high priority, stays with reception until a person's reply has reached the customer and nothing came after it. A template or a campaign is no reply. The same holds for a picture or a file that nobody answered, because the Agent cannot look at it.
  - While Agent replies are off nothing comes back, because nobody would answer. The same holds for a clinic that the Agent does not serve.
  - Contact is a message from the customer or from a person of the clinic, or a person taking or being assigned the conversation. A reminder, an automatic follow-up and a campaign are no contact.
  - A staff reply that is still waiting to be sent goes first (HF-13).
  - The request is closed by the system, with a note that says so. Unless a person of the clinic had the last word, it becomes a task for reception with the reason, the summary and the customer's messages that got no reply. The person who had taken it keeps it.
- **The Agent afterwards:** it reads that nobody finished the request, says that it was done only when a tool or a message of reception shows it, and hands it over again only when the customer still needs it. The status of such a request is the one of its task, also when reception finishes it later.
- **Known limit:** the code knows the kind of a request from its handoff. A medical question that the customer wrote later, while reception had the conversation, is not marked. The Agent reads those messages first and hands such a question over at once (CORE-02). Prices and times are read again, an old button books nothing, and an unfinished booking is over by then (HF-15, BL-A14).
- **Not covered:** a picture or a file does not bring a conversation back, because reception answers those (BL-A09). A voice note comes with the voice path.
- **Evidence:** `backend/tests/test_return_after_silence_postgres.py`, `tools/agent_v3_eval/integrated/test_return_after_silence.py`, and L28 in `test_live_customers.py`. FakeModel scripts the wording, so the effect on Muse is not measured.

## BL-A31 — More than one person goes to reception | 28 December 2026

- **Authority:** Explicit owner decision recorded on 28 December 2026, in these words: «الشخصين للاستقبال». The question was whether the Agent keeps booking two people together, and the other answer was to keep it.
- **Replaces:** BL-A19, the owner's decision of 24 December 2026.
- **Why:** the owner's rule of the same day: a situation that is rare in daily life goes to reception instead of making the project more complex.
- **Decision:** when a customer wants to book for more than one person together, the whole request goes to reception and the Agent books none of it. That includes two appointments one after the other.
- **What reception reads:** how many people, which service and when, as far as the customer said it. The Agent does not ask for what is missing first. The category is `booking_exception`.
- **Not affected:** several services for one person are still one appointment (BL-A12). A visit for one other person is still booked, with that person's name in the note (BL-A28). A fact that the customer asked for in the same message is still given with the handoff (RD-09).
- **How it works:** the model understands which of these it is (CORE-02). Nothing in the backend counts people, so the instructions are the only guard. If the model books one of them anyway, that appointment is a normal one, shown first and booked only by the button.
- **Evidence:** `tools/agent_v3_eval/integrated/test_owner_answers.py` and `test_live_customers.py` (L08 and L16). FakeModel scripts the handoff, so the effect on Muse is not measured.

## BL-A32 — The customer may be called by the first name | 28 December 2026

- **Authority:** Proposed to the owner on 28 December 2026, with the note that it goes in unless the owner objects before the merge. The owner had not answered it when this was written. It is not a decision in the owner's own words.
- **Extends:** BL-A26, where the name served only to choose the form of address.
- **Decision:** the Agent may call the customer by the first name, alone or after a title («أستاذ حازم»). It never adds the father's or the family's name, and uses no name when none is saved, when it holds a digit or when it is not a person's name.
- **Why:** the instruction said that the name is for the form only, and Muse called the customer by it in 24 of the 83 replies since prompt v3.20. No reply went wrong because of it.
- **Known limit:** the name is the saved one. When the clinic saved it wrong, the customer sees that.
- **Evidence:** `tools/agent_v3_eval/integrated/test_form_of_address.py` proves the instruction and what the backend shows the model. The effect on Muse is not measured.

## BL-A33 — From an hour to an hour: the end is the last start | 29 December 2026

- **Authority:** Explicit owner decision recorded on 29 December 2026, 00:30 Cairo time, in these words: «تبدأ لحد 4». It answers the question whether a customer who is free from 1 to 4 can start at 4 or must be finished by 4.
- **Decision:** a search between two hours returns every free start from the first hour to the last, and both are included. A session may start at the last hour, so it can end after it.
- **Not changed:** "before six" alone still leaves 18:00 out, and "after six" includes it (BL-A29). Closing time stays the last start of a day (BL-A01).
- **How the hours are read:** the two together, inside the hours of the branch that day (I15.2). The customer is asked for the half of the day only when the branch is open for at least half of the range in both. A range that ends at midnight counts until midnight, and so does one that passes it and is shorter than 12 hours. Two hours of which the end is not after the start in any reading, such as 5 PM to 1 PM, are no range: nothing is searched, and the Agent corrects them or asks.
- **What the customer reads:** the end of a window is when the last session ends, as before. So the list for 1 to 4 can end at 5:00 for a session of one hour, and the line under the list says what the end means.
- **Where:** `resolve_time_range` in `backend/app/services/requested_time.py`, `find_availability_v3` in `backend/app/services/availability_windows.py`, and `kind=between` in the contract of `find_availability`.
- **Evidence:** `backend/tests/test_agent_v3_time_resolution.py` and `tools/agent_v3_eval/integrated/test_fifth_round_fixes.py`. FakeModel sends the range, so whether Muse will is not measured.

## BL-A34 — The Agent writes the numbers in its own sentences, and code checks them | 29 December 2026

- **Authority:** Explicit owner decision recorded on 29 December 2026, 06:06 Cairo time, in these words: «بس مش عايزين نخاطر باسلوب يكون مش طبيعي في الكلام فممكن نعتمد طريقة linka mini ولو ظهرت مشاكل بعد كدة نبقى نرجع للاسلوب بتاعنا». The owner said to start on the same day. It covers how a number is written and nothing else of Linka Mini.
- **Decision:** the model writes a price, a session length, a date, an hour and a number of sessions itself. The backend reads every number of the reply and lets it through only when a result of the same turn holds it, for the service or the day that stands beside it. A sentence puts each name before its number, or each name after it; anything else is refused, and the refusal names the list that code writes. In a list, the price of a package owner whose coverage is not known yet comes only from `{{price}}`, with the note of BL-A16. An hour is said to be free only when a lookup of the turn found it, also when the customer asked for it. A visit that is cancelled, moved or over comes only from `{{appointments}}`. CORE-05, CORE-07 and SEM-04 are not changed.
- **What the customer named:** an hour or a date may be repeated. An amount, a discount, a length or a number of sessions may not, because repeating it would confirm it.
- **What stands beside it:** a price that code fills in is checked under the service named beside it, and an hour that is offered with a doctor needs that doctor to be free then.
- **When a number does not hold:** the one second try of BL-A27, now with the number that was wrong, and then reception.
- **Still written by code:** the booking details, the free times, the visits, the address and phone, the weekly hours, the clinic's own text, the packages, the offers and balances as a list, the choice of devices, and the prices of several services as a list.
- **The way back:** `AGENT_V3_MODEL_WRITES_NUMBERS=false` brings back prompt v3.24, letter for letter, and the check that refuses every digit.
- **Known limits:** the check cannot tell "4 is free" from "4 is not free" when the customer asked for 4. A number in words is checked only as an hour after «الساعة», as a length («ساعة ونص») and as a package balance («فاضل لك جلستين»). A currency without digits is refused, and so is a number that the model works out itself, such as what an offer saves. So is a sentence that describes one service with the main word of another, such as «الهيدرافيشل تنظيف عميق», or «بيدي نضارة» in a clinic with «جلسة نضارة». A service named in a word that its saved name does not have, such as «فيلر الشفاه» for «فيلر شفايف», can pass with the price of the other filler. An amount in words («بخمسمية») is not checked when it stands without «جنيه». When a turn looked up times for two services, doctors or branches, an hour needs the name of its own beside it.
- **Where:** `backend/app/agent_v3/reply/numbers.py`, `_evidence` in `backend/app/agent_v3/reply/__init__.py`, `current_prompt` in the gateway.
- **Evidence:** `tools/agent_v3_eval/tests/test_reply_numbers.py` and `tools/agent_v3_eval/integrated/test_natural_numbers.py`. The integrated suite runs in both ways. How Muse writes with these instructions is not measured.

## BL-A35 — DeepSeek V4.1 Flash through OpenRouter is the only model | 30 December 2026

- **Authority:** Explicit owner decisions recorded on 30 December 2026. 05:54 Cairo time: «عايز ابدأ استخدمه مكان muse وخليك ديما مترجت ال provider الي بيدي اقل سعر عشان احنا في فترة tests». 05:57: «مش عايز muse تاني».
- **Decision:** `deepseek/deepseek-v4.1-flash-1214` replaces Muse Ember 1.1, and every request goes to the provider with the lowest price while Linka is being tested. Muse is not kept as a way back. This replaces the model named in MOD-01, and is the owner's decision that MOD-05 asks for before a request goes to another provider. There is still one model and no fallback to another one.
- **Lowest price:** OpenRouter sorts the providers by price for each request. A provider that cannot do tool calls, the reasoning level or the output limit is left out, and so is one above $0.075 input or $0.30 output for a million tokens. When the cheapest one fails, the next price is tried.
- **What does not change:** the instructions, the 13 tools, the business rules, the reply checks, the second try of BL-A27, and that the Agent's replies are off outside the protected pilot.
- **Several calls at once:** the cheapest providers have no setting for one call at a time. The first call runs, and the model is told which ones did not, so that it asks again for what it still needs and does not say that something was done. A handoff ends the turn, so an answer with a handoff first and other calls after it is refused and gets the second try. Before, such an answer was refused and used the second try.
- **The reply is a call too:** no form is forced on an answer. The model hands over its reply through `reply_to_customer`, which stands beside the 13 tools in the request and is none of them: the contract does not hold it, the runtime never runs it, and its text passes every check as before. A reply beside a tool call was written before the tool ran, so it is not sent and the model is told. Beside a handoff it is asked for again once the turn has a result, because a verified fact in it belongs in `answers` of the handoff. This changes how an answer travels, and no business rule.
- **A right answer in a loose form:** three things are read as they are meant, because the results of the turn leave no doubt. A claim that names a result from which no claim can come moves to the one result that can hold its fact, and as many claims as there are such results stand for all of them, in order. A reply that names the proposal of this turn, and left out {{proposal}}, gets the booking details at its end. An Arabic text that came without the reply call is a reply when it holds a placeholder and each one has one possible result, unless a lookup or a plan of the turn is not shown in it. Since 31 December 2026 it is a reply too when it says the price or the length that a quote of the turn holds, because the model writes these itself (BL-A34). A promise with nothing behind it is still asked for again. When there are two such results, or one with a fact that reads alike (an offer beside a session price), it is refused as before. A date, an hour, a branch, a doctor and a device never move, because a booked visit has them too. Every check of a reply is the same (BL-A34), and none of the three uses the second try of BL-A27.
- **A claim with nothing to fill:** when the model writes a price (BL-A34) and also sends its claim, the claim is left out if the text says that amount and the turn priced one service only. Each number in the text is checked as before. A list of prices needs its place, and so does every other kind of claim.
- **Free times of two branches or two days:** one reply can hold them, for the same service, doctor and device. Code writes the name of each branch over its times, unless the line above names it. One `{{window}}` holds them all, or one for each lookup holds its own, and a place under the name of another branch or another day is refused. A lookup that found nothing brings the later one that asked the same for more days and found times. OD-18 and OD-23 still say which branch is chosen when the customer names none.
- **A line break written as letters:** some providers escape it twice, and it arrives as a backslash and an n. It is read as a line break, in every form of a reply. What the clinic wrote is filled in later and keeps every sign.
- **Voice:** Muse Voice Transcribe goes with Muse. No other transcriber is chosen, voice is not built, and the two voice cases stay out of the runs.
- **Before a real customer's message:** the data policy of the providers is not checked. The cheapest one can change from one request to the next, and a provider may keep or train on what it gets. The test data is synthetic.
- **Records:** the runs, reports and evidence that name Muse stay as they are. They say nothing about DeepSeek.
- **Evidence:** `tools/agent_v3_eval/tests/test_model_gateway.py`, `test_spend_guard.py` and `tools/agent_v3_eval/integrated/test_live_rehearsal.py`. Every answer in them is scripted. **How DeepSeek understands, calls tools and writes is not measured.**

## BL-A36 — Every other model request goes through OpenRouter too | 31 December 2026

- **Authority:** Explicit owner decisions recorded on 31 December 2026: «كل حاجة على OpenRouter», then the page of `deepseek/deepseek-v4.1-flash-1214` as the model, then approval of the plan.
- **Decision:** the clinic knowledge assistant, the setup planner, the follow-up writer and the frozen V2 no longer call OpenAI. They use the model, the price limits and the routing of BL-A35, without a fallback model. `OPENROUTER_API_KEY` replaces every `OPENAI_*` variable, and an old one that is still set changes nothing.
- **What does not change:** the code of V2 and the gate of V3, which still reads its key only in the protected workflow. Customer replies and AI follow-ups stay off.
- **What stops:** the old V2 review workflows that pass an OpenAI key.
- **Before the merge:** a merge deploys the backend, so `OPENROUTER_API_KEY` has to be in Railway first. Without it the clinic knowledge assistant answers that the model is not configured.
- **Data:** the assistants send the clinic's setup, with names, phones and emails of doctors, to the cheapest provider. Its data policy is not checked (BL-A35).
- **Evidence:** `backend/tests/test_openrouter_provider.py`. Every answer in it is scripted. **How DeepSeek fills the forms of these assistants is not measured.**

## BL-A37 — A cut answer has a try of its own | 31 December 2026

- **Authority:** Explicit owner decision recorded on 31 December 2026, 15:25 Cairo time, in these words: «جهّز التلاتة». It answers a proposal of three fixes. The third read: «أقترح الرد المقطوع ياخد محاولة لوحده، وده بيغيّر قاعدة «محاولة تانية واحدة» اللي وافقت عليها».
- **Decision:** an answer that stopped at the output limit is asked for once more in a turn, without thinking, and that no longer uses the one second try of BL-A27. A wrong form and a refused reply still share that one.
- **Bound:** one more try for a cut answer and one for a wrong form or a refused reply, so two at most for one customer message, in either order. A second cut answer goes to reception, and so does a second wrong form or refused reply.
- **Why:** the limit is a matter of room, and says nothing about the form of the next answer. In run 52969963347 (L74) thinking took all of it, and the first slip after it ended at reception.
- **How long and how much:** before, a cut answer and a refused reply could already come in one turn, so the most requests for one message is the same. What is new is the pair of a cut answer and a wrong form. In that run a request without thinking took 1.1 to 1.9 seconds. Each request reserves its own worst cost first, so the ceiling holds.
- **Not changed:** what is read from an answer, and every check of a reply. A turn that was cut once does not think again.
- **Evidence:** `tools/agent_v3_eval/integrated/test_eighth_round_fixes.py` and `tools/agent_v3_eval/tests/test_model_gateway.py`. Provider answers are scripted. **Whether DeepSeek uses the try well is not measured.**

**Evidence for BL-A17, BL-A18, BL-A20 and BL-A21:** `tools/agent_v3_eval/integrated/test_owner_answers.py`. FakeModel scripts the wording, so the effect on Muse is not measured.
