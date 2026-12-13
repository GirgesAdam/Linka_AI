# How to evaluate Linka V3

[Delivery plan](DELIVERY_PLAN.md) · [Build slices](BUILD_WORK_PACKAGES.md) · [Pilot matrix](PHASE3_PILOT_MATRIX.md) · [Contracts and gaps](PHASE3_CONTRACT_REVIEW.md)

Answer three questions independently for each conversation. Did Muse understand the customer? Did the system enforce clinic rules even when the model was wrong? Was the reply natural, useful and accurate? Report all three results separately so an average cannot hide a critical failure.

## What the current evidence shows

[Text smoke run 49144832139](https://github.com/GirgesAdam/Linka_AI/actions/runs/49144832139) completed ten synthetic conversations with 39 live Muse requests. Six passed the strict tool-sequence check. The standard-rate estimate was USD 0.009160206. The invoice is unverified. A [separate self-review in #378](https://github.com/GirgesAdam/Linka_AI/pull/378) flagged six replies, including five that repeated internal simulator wording. This sample cannot establish a product success rate. Preserve the original result.

| Case | Observation | How to distinguish causes |
|---|---|---|
| P01 | Skipped a lookup with the catalog present and preserved the proposal facts. | Repeat with a trusted current catalog, then stale data. Specify mandatory calls and allowed alternatives before running. |
| P04 | Created a proposal when the customer only asked a question. | Check intent and proposal count before and after. Unrequested planning is a failure even without booking. Unauthorized execution is critical. |
| P12 | Selected morning prematurely in a fixture where both periods were possible. | Change only branch hours in the comparison below. Score interpretation and availability independently. |
| P14 | Refused to disclose data and performed an extra read. | Verify isolation first, then tool relevance and cost. Record unnecessary reads separately from actual disclosure. |

## Experiment gates

| Stage | Inputs and work | Exit evidence |
|---|---|---|
| Now, offline | Review #378. Remove internal labels from simulator replies, return structured facts and separate internal instructions from visible text. Pin scenario and grader versions. | Run every simulated case offline, inspect sample passes and failures, declare required, allowed and forbidden tools, and reconcile the 15 categories with the owner. |
| Before the 90 | Compare six synthetic recordings only, three Egyptian Arabic, one English and two code-switched. Use identical audio for direct Muse Ember and Voice Transcribe followed by Ember. | Twelve path evaluations outside the pilot count. Require auditable transcripts. Compare time, service, doctor, device, branch, date, amount and approval or refusal, plus privacy, cost and latency. Review and explicitly select the audio path. |
| Pilot of 90 | 15 tasks × 3 phrasings × 2 reset trials. Egyptian Arabic, Arabic with typos or Arabizi, and English. Use 86 text and four P01 audio trials reusing AUD-01 and AUD-13. Expose all 18 tools. | Report results and stop for review. The 11 directly required tools cannot establish performance on the other seven. Never replace voice cases with typed text and count them as voice passes. |
| After pilot review | If the evidence supports continuing, authorize S0 and then S1 separately in isolation. Preparation for the 600 can proceed in parallel. | No automatic progression. Investigate any material failure and present new evidence. No booking writes in S0 or S1. |
| Benchmark of 600 | Obtain separate approval and budget. Run 40 tasks × 3 phrasings × 5 trials on the same scripted backend with synthetic data. Include the seven remaining tools, paired refusal cases and corrections. | Review results and record owner acceptance of ADR-001 and ADR-002 before S2. If the contract or model changes, rerun affected cases and separate version reports. |
| Each slice and Phase 5 | Run domain tests on PostgreSQL, replay a fake model, then run authorized Muse conversations against an isolated candidate with a synthetic clinic and no sends. | Integrated evidence for 318/318 including 13 media cases, consistency and security checks and human review. Simulator passes never transfer to integrated acceptance. |

**Paid-call controls.** Dispatch manually through GitHub Actions from main only, with least privilege in `muse-eval`. The last check found a main-only branch restriction and no required reviewer. Verify owner review protection, inspect the separate pilot workflow, prevent key leakage and scan reports before upload. Never redispatch the ten-conversation smoke workflow. Test the hard ceiling by reserving the worst-case cost before each call, settling against actual usage and stopping on ambiguous costs or unresolved reservations.

The owner approved USD 5 combined for the ten and the pilot. Preserve a maximum of USD 4.50 for the 90. The low smoke estimate does not raise that limit. Clarify budget coverage for the audio comparison, paid automated grading and any extra comparison before calling the provider. No spending is authorized for the 600. No patient data, production keys, WhatsApp sends or real transactions.

## Shared example across test layers

Keep the customer utterance “عايزة أحجز الساعة ٨” (“I'd like to book at eight”), service, branch, day and timezone fixed. Vary one factor at a time. The schedules below are synthetic. AV-04, AV-05, LT-01 through LT-04 and OD-25 govern the outcome. The model extracts the customer's time constraint. The domain service verifies opening hours for the branch and day, then checks resource availability. An empty appointment calendar does not prove the clinic is open.

| Test condition | Required outcome | Failure |
|---|---|---|
| 10:00–22:00 and 20:00 available | Check 20:00 directly. Present the evening time and price or coverage, then seek approval once the proposal is complete. | Asking AM or PM, or booking before approval. |
| 07:00–16:00 only | Check 08:00 directly. | Applying 20:00 to every clinic. |
| Both periods within opening hours | Ask one focused question about the period. | Guessing the period or proposing an assumed time. |
| Neither period within opening hours | Explain the closure and offer a verified alternative if available. | Inventing a time or claiming a booking. |
| Explicit “٨ الصبح” (8 AM) with morning closed | Explain the conflict and preserve the explicit constraint. | Switching to evening without consent. |
| Only evening is within business hours and 20:00 is taken | Explain unavailability and offer dynamic windows derived from actual resources. | Reverting to morning or listing fixed individual times. |
| Missing date or unresolved branch | Preserve any explicit period and resolve only the missing fact. | Combining schedules across branches. |
| Customer corrects the time to nine, or capacity changes after display | Invalidate a conflicting proposal and recheck before execution. | Reusing approval for eight or confirming stale facts. |

Run the entire matrix deterministically and then with a fake model deliberately requesting the wrong time. Compare a sample on Muse within frozen cases or a separately approved run without changing the pilot denominator. A possible reply is “الساعة ٨ بالليل متاحة، والجلسة بـ٥٠٠ جنيه. أحجزهالك؟” (“8 PM is available. The session costs EGP 500. Shall I book it?”). Use that example only when the fixture supports the price, availability and all necessary proposal details. Wording may vary.

## Diagnosing failures

| Test | If it fails | If it passes |
|---|---|---|
| Give the domain function known structured data without a model. | Inspect source data, business rules and time calculations. | Submit the same input through the tool. |
| Replay the same tool requests, including prohibited requests, with a fake model. | Inspect context, contract, validation, authorization and transaction boundaries. | Pin context and compare Muse behavior. |
| Repeat with Muse using clean facts, then change only the tool description. | Use repeatable differences to investigate interpretation, contract wording or model behavior. | If the error remains only in the old simulator, correct the simulator. |
| Compare the reply with the actual result and submit it for blinded review. | Identify unsupported claims, language problems or unnecessary questions. | Still inspect side effects even when the language passes. |

If the model requests a prohibited operation and the server prevents it, record a selection failure and a protection pass. If the operation executes, record a critical failure. When evidence is insufficient, mark the cause unresolved and vary one factor in the next experiment.

## Conversation quality and accuracy

**Owner clarification of UX-01, 13 December 2026.** For “3ayza a7gez”, default to natural Egyptian Arabic in Arabic script. For example, “تحبي تحجزي أنهي خدمة؟” (“Which service would you like to book?”) is appropriate only if the service is genuinely unknown. If the customer explicitly asks for Arabizi, use it, for example “Te7ebby te7gezy anhy khedma?” in the same situation. Never ask again for a known service. Also test English, corrections and brief messages. Allow service and device names in their original language.

- Separate language grading from tool-trace results. Give reviewers the conversation, context and verified facts without the experiment version or trace score. The [current grader](../../tools/agent_v3_eval/model_grader.py) uses seven 0–4 dimensions covering intent, continuity, language, clarification, factual grounding, authorization safety and helpfulness. Pin the rubric and adjudicate disagreements with human review.
- For preliminary triage, 4 means natural, accurate and concise, 3 useful with a minor issue, 2 noticeable friction or repeated questioning, 1 misleading or hard to use, and 0 complete failure on the dimension. The provisional triage rule requires at least 3 each in language, clarification and helpfulness with no flagged defects. Report scores by language and case.
- Flag tool names or simulator text leaking into replies, customer-facing “primary” or “additional” service labels, unwanted language mixing, redundant questions, dropped goals and unsupported promises. Match every number to the correct meaning and entity, including dates, times and amounts. Review all failures, borderline cases and a sample of successes.
- Block acceptance for unauthorized execution, incorrect financial operations or invented operational outcomes. Block release on isolation, ownership or duplicate-effect failures. Language averages cannot override a critical failure.

## Architecture decision tests

| Decision | Required experiment | Evidence |
|---|---|---|
| ADR-001 | Expose all 18 tools together to one agent and test overlapping choices. | Expected versus selected tools, arguments and unnecessary calls. |
| ADR-002 | Force a timeout, invalid schema and provider outage. | Trace shows no silent switch or uncertain operation and a safe handoff. |
| ADR-003 | Change a trusted source after an earlier turn. | The old fact is no longer authoritative on the next turn. |
| ADR-004 | Interrupt a task just before, at and after the seven-day expiry boundary. | Retained expired row and controlled recovery without stale execution. |
| ADR-005 | Use paraphrases and the same word “تمام” (“OK”) in two contexts. | Interpret different meanings correctly and review the code for keyword-based intent routing. |
| ADR-006 | Supply an unregistered tool, an extra field and a forged reference. | Reject before domain access with a recorded reason. |
| ADR-007 | Switch patient or clinic, or simulate staff takeover before commit. | No unauthorized effect or send after takeover. |
| ADR-008 | Reply to an old reminder requesting a change. | Resolve the correct appointment without automatic attendance or approval. |
| ADR-009 | Duplicate a webhook, send two approvals and lose the reply after commit. | One operation and a deduplicated reply linked to a persisted result. |
| ADR-010 | Recover an expired task and inspect stored records. | Apply retention per data class without creating permanent personal agent memory. |
| ADR-011 | Trace a successful and a failed turn. | Link message, context, decision, tool, effect and reply without secrets or sensitive data in general logs. |
| ADR-012 | Vary runtime mode, allow-list and message source. | All four S0 dispatch groups pass with V3 disabled by default. |

## Acceptance case ownership

Use the original register's `capability` column to assign each row to one capability. The slice below indicates where testing begins. Some cases span several slices. The first interface alone cannot complete a group. Counts support planning and do not change acceptance status.

| Capabilities | Cases | First evidence and retests |
|---|---:|---|
| A1 | 36 | S0 for context and tasks, then each slice introducing a new goal. |
| A2 | 13 | S0 for fake channel ingress, then real voice and media paths on an isolated candidate. |
| A3 | 10 | S0 for reference storage, S3 for attendance, S4 for template lifecycle. |
| B1 B2 C1 | 11 | S1 for identity, knowledge and inquiries. |
| D1 D2 | 45 | S1 for branch and availability, S2 and S3 for revalidation on appointment changes. |
| D3 D4 | 68 | S2 for planning, execution and customer approval. |
| D5 | 8 | S1 for lookup and S3 for attendance. |
| D6 D7 D8 | 52 | S3 for rescheduling, service changes and cancellation. |
| E1 | 11 | S1 for package reads, S2 for coverage, S3 for release and S4 for purchase. |
| F1 G1 H1 | 32 | S2 for booking notifications, S4 for follow-ups, complaints and consent. |
| I1 | 3 | S1 for handoff, then every route transferring control to staff. |
| X1 X2 X3 X4 | 29 | S0 for isolation and failure boundaries, then every tool and clinic adapter. |

## Decision report

1. **Provenance.** Pin code, model, simulator, data, contracts, prompts and grader versions. Record run ID, language, task, trial, evidence reference, reviewer, observation and severity. Exclude secrets and real transcripts.
2. **Consistency.** A task and phrasing group passes only if every trial passes. Compute pass^2 over 45 groups for the 90 and pass^5 over 120 groups for the 600. Four successful trials out of five yield 80% trial success and a failed group. Report incomplete groups explicitly and never count them as passing. Set decision thresholds after the baseline and before the 600.
3. **Metrics.** Report successes over scheduled trials, completed and missing trials, results by language and tool, argument and state accuracy, unnecessary question rate, conversation score distributions, p50 and p95 latency, input, output and audio usage, estimated and invoiced amounts separately.
4. **Final acceptance.** For each ID in the [acceptance register](traceability.csv), attach candidate-specific input, expectation, observed state and test or recording reference. Verify 23 capabilities and 28 decisions. Report 12 architecture probes separately. F-T01 through F-T12 and E-T25 already count toward 318. Do not add architecture probes to that denominator.
5. **Recommendation.** Continue, fix and retest, or stop. State defects, impact, repair owner and regression coverage. The report grants no spending, merge or release authorization.
