# Linka Agent V3 — Phase 3 Muse compatibility evidence

> **Historical compatibility evidence:** The 4/4 probe below tested the earlier Muse Ember text/API path only. It does not approve the amended 13-tool runtime, the selected Voice Transcribe path, the revised 24-case pilot or any spend. The 14 December owner scope and current delivery/acceptance plans control the next gate.


**Result:** 4/4 checks passed  
**Run date:** 2026-12-13 (UTC)  
**Model:** `muse-ember-1.1`  
**Environment:** GitHub Actions `muse-eval`  
**Workflow run:** [49064020478](https://github.com/GirgesAdam/Linka_AI/actions/runs/49064020478)  
**Commit:** [`4ca7c400c7ad3a19210b40a680a5e13c89003424`](https://github.com/GirgesAdam/Linka_AI/commit/4ca7c400c7ad3a19210b40a680a5e13c89003424)  
**Job:** `150922012253`  
**Artifact:** [`muse-compatibility-49064020478-1`](https://github.com/GirgesAdam/Linka_AI/actions/runs/49064020478/artifacts/16655340831) (artifact ID `16655340831`; expires 2026-12-27)

## 1. Executed checks

| Check | Result | Latency |
| --- | --- | ---: |
| `responses_api_text` | Passed | 1,912.11 ms |
| `strict_structured_output` | Passed | 1,750.80 ms |
| `strict_function_tool_call` | Passed | 2,287.73 ms |
| `stateless_tool_result_replay` | Passed | 1,711.37 ms |

The run report returned `result: passed`, model identity `muse-ember-1.1`, and `error: null`.

The function-tool test uses the documented `tool_choice: "auto"` behavior. It does not establish support for forced or named tool selection; the current provider contract remains auto-only.

## 2. Usage recorded

| Metric | Value |
| --- | ---: |
| Input tokens | 1,334 |
| Cached input tokens | 0 |
| Output tokens | 553 |
| Reasoning tokens | 404 |
| Total tokens | 1,887 |
| Actual billed cost | Not independently verified |

Meta's current published Muse Ember 1.1 Standard-mode rates are $0.07 per 1M input tokens, $0.35 per 1M output tokens and $0.002 per 1M cached input tokens. Applying those rates to this run's recorded usage (1,334 input, 553 output, 0 cached input) gives a **standard-list-price equivalent of $0.00028693**. This is a transparent rate-based estimate, not a verified invoice amount; the actual billed cost for the historical run is not independently available from the workflow artifact. Use standard rates, not temporary promotions, for future spend guards.

Source: [Meta Model API pricing and rate limits](https://dev.meta.ai/docs/pricing-rate-limits).

## 3. Isolation and secret handling

- The workflow used the existing owner-authorized GitHub Actions secret `META_MODEL_API_KEY`; logs confirmed availability while masking its value.
- The report was scanned for the API-key value before artifact upload. The sanitized artifact upload completed successfully.
- The workflow uses synthetic fixtures only.
- The workflow has no database, Supabase, Railway, clinic-account or WhatsApp credentials and does not call Linka business services.
- No appointment, package, Pulse, payment, refund, CRM or customer-message operation was executed.
- The run created a GitHub `muse-eval` environment deployment/status record. This is a GitHub record, not a Railway deployment.
- Railway's `tia-api` and `tia-whatsapp` checks on the same commit both reported: **"No deployment needed - watched paths not modified."** No Railway Production deployment was triggered by this change.

## 4. What this evidence proves — and does not prove

This successful probe demonstrates that the configured key and pinned Muse model completed the four tested Responses API operations: text response, strict structured output, function-tool call and stateless tool-result replay.

It does **not** establish:

- the quality or reliability of the complete 18-tool agent across real conversation tasks;
- correct tool selection and argument accuracy across Arabic and English user journeys;
- compliance with every Business Logic v1.7 rule;
- single-agent architecture acceptance under ADR-001;
- actual billed monetary cost for this historical run;
- readiness for Phase 4 implementation, Production deployment or clinic activation.

## 5. Next gate

1. The full corrected architecture is mirrored in [`ARCHITECTURE_SPECIFICATION.md`](ARCHITECTURE_SPECIFICATION.md) and was explicitly approved by the owner on 2026-12-13. ADR-003..ADR-012 are Accepted; ADR-001/ADR-002 remain Conditional pending Phase 3 evidence.
2. Complete the 18-tool schemas, paired synthetic audio bakeoff (native Muse Ember audio vs Muse Voice Transcribe → Muse Ember), category crosswalk, and spend/environment checks. Then prepare and run the 90-conversation pilot: 15 tasks × 3 phrasings × 2 trials, using synthetic fixtures and approved contracts.
3. Report actual usage, verified cost where available, tool-call/argument accuracy, Arabic and English results, critical failures and reviewed transcripts.
4. Stop for explicit owner Go/No-Go.
5. Do not run the 600-conversation benchmark (40 tasks × 3 phrasings × 5 trials) without that separate Go decision.

## 6. ADR status

- The owner approved the corrected canonical architecture on 2026-12-13. **ADR-003..ADR-012 are Accepted**.
- **ADR-001 and ADR-002 remain Conditional** until the Phase 3 evidence is reviewed and accepted by the owner.

The successful four-request compatibility probe is evidence only. It did not test audio input, the OD-13 transcription path or the complete 18-tool schemas. It is not a pilot result, a Go decision for the full benchmark or permission to start Phase 4.

## Owner scope reset — current interpretation | 14 December 2026

The 4/4 result above is historical compatibility evidence for the Muse Ember 1.1 text Responses API and the former contract probe. It does not approve the amended 13-tool runtime, the revised 24-case pilot, Voice Transcribe integration, or any provider spend.

The current owner-approved voice path is Muse Voice Transcribe → Muse Ember 1.1. The former native-Ember-audio versus transcription bakeoff is no longer required. The amended 13-tool contract/runtime and synthetic pilot must be implemented and reviewed before a separately authorized dispatch.

