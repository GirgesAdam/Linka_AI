---
name: linka-agent-rules
description: Use to find what Linka's Agent V3 must do in a situation before judging a reply, naming a failure, writing an expectation or changing behavior. Maps each situation to its rules in the Business Logic and to the later owner decision that changed them.
---

# Find Linka's rule

This is a map, not a rulebook. It says where a rule is and what replaced it. Open the rule and read it before you use it. If this map and a document differ, the document is right: correct the map.

## Which document wins

ARCHITECTURE_SPECIFICATION section 2 sets the order:

1. The latest owner decision: `docs/agent-v3/DECISION_LOG.md`, `docs/agent-v3/BL_AMENDMENTS.md` and `docs/agent-v3/OWNER_SCOPE_AMENDMENT_2026-12-14.md`.
2. The Business Logic v1.7, where no decision above changes it: `docs/agent-v3/source/Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md`. Inside it, Annex I closes what older sections left open. A line marked `[OA]` is approved by the owner. `[R]`, `[P]` and `[V]` are proposals or points to verify, not settled rules.
3. `docs/agent-v3/ARCHITECTURE_SPECIFICATION.md` and `docs/agent-v3/V3_TOOL_CONTRACTS.md`.

Never take a rule from another project, from V2, from a prompt or from a test. The list of V2 expectations that must not be carried over is in section F3 of the Business Logic.

## The map

"Changed by" means that the older text no longer holds as written.

| The conversation is about | Business Logic | Changed by |
| --- | --- | --- |
| Meaning, references, several requests in one message | CORE-02, SEM-01 to SEM-09, RD-09 | |
| Details in any order, no repeated question | OD-26 (section I17), BK-05 | |
| Correction, side question, return to a booking | ST-01 to ST-21, section 5.3 (what each change invalidates), LT-04 to LT-09 | One task: BL-A10. A task lives 48 hours: BL-A14 |
| Spoken time, AM or PM, relative dates | AV-04, AV-05, LT-01 to LT-03 | Exact question for 8 o'clock: DECISION_LOG, 14 December |
| Free times | OD-25 (section I15.2): the exact time first, then windows. AV-01 to AV-22, where AV-06 and AV-08 are older than OD-25 | Closing time is the last start: BL-A01. "After six" includes six and "before six" does not: BL-A29. "From one to four" includes a start at four: BL-A33. Rooms and one-off leave: BL-A11 |
| Branch | OD-18, OD-23, OD-24 (sections I5 and I15.1) | |
| Doctor | OD-06, BK-13, DR-01 (a named doctor is never replaced silently) | No history or workload ranking: BL-A06 replaces OD-09, OD-12, OD-15 and the ranking in section I4 |
| Several services | OD-11, UX-10, MS-07, MS-08 | One appointment and one common doctor, or reception: BL-A05 and BL-A12 replace OD-14, OD-22 and the part on several doctors in section I8. Duration and primary device: BL-A15 |
| Booking for other people | | More than one person together goes to reception: BL-A31, which replaced BL-A19. For one other person: ask the name, write it in the note, say whose record it is: BL-A28 |
| Device | OD-08, OD-08a, MS-22 to MS-29 | Package device first: BL-A13. Each service its own device: BL-A15 |
| Price and package coverage | OD-05, OD-17, BK-04, PK-06 | Covered service shows no price: BL-A03. The package check is mentioned only to its owner or on request: BL-A16. The price does not depend on the doctor: BL-A21 replaces that part of BK-17 and DR-07. The Agent never picks or uses a package: BL-A02 replaces the automatic use in OD-04 |
| Package and Pulse questions | PK-01, PK-02, PK-12 (an estimate is not a refund), PU-01, PU-02, PU-05, PU-11, PU-19 | Read only: BL-A02, BL-A04. Sessions left and last day are stated: BL-A17. Offer prices only when asked: BL-A03. Balance due goes to reception: DECISION_LOG, 22 December |
| Consent to book | CORE-04, OD-05, BK-08, BK-09, ST-20, CH-05 in section D2 | Only the trusted button on the exact proposal books: DECISION_LOG, TEXT-02. A proposal lives 24 hours: BL-A14 |
| Existing appointment | AP-01, AP-02, RD-06 | Reschedule, cancel and service changes go to reception: BL-A07 replaces what OD-02, OD-07, OD-10 and OD-16 to OD-21 let the Agent do itself, except OD-17 and OD-18 |
| Attendance confirmation | OD-01, AP-03, AP-08 (accepting a booking is not confirming attendance), CH-01 to CH-03 in section D2 | |
| Reply to a reminder or template | HF-07, section I18.3 | A change request goes to reception: BL-A07 |
| Clinic information | RD-01 to RD-03, RD-08, RD-11, KN-01, KN-05 to KN-07, KN-09 (doctors of a service) | Pre-session text: DECISION_LOG, 22 December. Address, hours and session length: BL-A17. No saved answer: reception, BL-A24. "Which service is better for me": prices and clinic text, no opinion, BL-A25 |
| Medical, urgent, privacy, payment dispute | HF-01 to HF-04, KN-12, section I18.6 | |
| Complaint or support request | HF-01, HF-10, section I18.2 G | Not medical: recorded with a support request, and the booking goes on: BL-A18 |
| What reception reads | HF-01, HF-02 | Arabic with names, never an internal reference: BL-A22. The summary of a handoff shows under its reason: BL-A23 |
| "Are you a bot?" | | The smart assistant of the clinic, never a person: BL-A20 |
| Follow-up and marketing | HF-06 | No follow-up by the Agent: BL-A08 replaces HF-05 |
| Staff has the conversation | HF-03, HF-14, HF-15, CH-04 in section D2, CH-07 to CH-09 | It comes back by itself 48 hours after the last contact, but not an unanswered medical request or complaint: BL-A30 |
| Another patient, clinic or source of truth | CORE-06, RD-04, LT-22, KN-10, KN-11, IN-02, IN-08 | |
| Success, failure, repeat, retry | CORE-05, CORE-07, BK-11, BK-12, UX-05, UX-08, EX-05 to EX-08, WA-04 | An answer of the model with a wrong form gets one second try, then reception: BL-A27. An answer that was cut at the output limit has a try of its own: BL-A37 |
| Wording and language | UX-01 to UX-10, SEM-08 | Language: PHASE3_PILOT_MATRIX section 3. Form of address: BL-A26, which replaced the neutral form of 14 December. The first name in a reply: BL-A32. The model writes numbers itself and code checks them: BL-A34 |
| Voice, images, files | Section F1 | BL-A09. Outside the text pilot: DECISION_LOG, 22 December |
| Which model answers, and its limits | MOD-01 to MOD-07, sections 17 and I10 | DeepSeek V4.1 Flash through OpenRouter, the lowest price first: BL-A35 replaces the model named in MOD-01. BL-A36 does the same for every other request of the backend |

## Check the current expectation

`docs/agent-v3/traceability_scope_reset.csv` lists the acceptance cases. `expected_ar` is what v1.7 asked for. Where they differ, `text_expectation` and `amendment_refs` win (ACCEPTANCE_PLAN, Batch 1 text inventory). BL-A13 to BL-A37 have no row yet. To find a case, from the repository root:

```bash
python -X utf8 - "طبيب" <<'PY'
import csv, sys
for row in csv.DictReader(open("docs/agent-v3/traceability_scope_reset.csv")):
    if sys.argv[1] in " ".join(row.values()):
        print(row["test_id"], row["scenario_ar"], "=>", row["text_expectation"], row["amendment_refs"], row["text_status"], sep=" | ")
PY
```

## Before you call it a failure

- **An older rule asked for it.** The Agent is right if it follows the later decision. A handoff is often the correct end.
- **The rule has no tool behind it.** Some rules describe the clinic's whole service, and the 13 tools do not cover all of it. That is a missing capability and the owner's decision, not a mistake of the model.
- **Two documents disagree or neither says.** Do not choose. Show the owner both texts with `linka-decision-workflow`, and record the answer in DECISION_LOG or BL_AMENDMENTS.
- **One ID can mean two rules.** CH-01 to CH-05 appear in section D2 and again in section E4 with other content. Cite the section too.

After a new owner decision, update the row here in the same pull request.
