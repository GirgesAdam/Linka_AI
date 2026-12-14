# Agent V3 evaluation tooling

This package is deliberately separate from the legacy V2 evaluation harness.

## Compatibility probe

`compatibility_probe.py` verifies four provider/runtime assumptions against Meta Model API:

1. Muse Ember 1.1 is reachable through the Responses API.
2. Strict JSON Schema output works through `text.format`.
3. Strict flat-format function tools can be selected and produce valid arguments.
4. A tool result can be replayed statelessly with encrypted reasoning items and `store: false`.

The tool function is a local synthetic fixture. It does not call Linka domain services, a clinic database, Supabase, Railway, WhatsApp, or any external business system.

Meta's current tool-calling contract supports only `tool_choice: "auto"`; `required`, `none`, and named-tool selection are rejected. The probe therefore measures whether Muse selects the requested tool from its description and the prompt rather than relying on forced tool selection.

The report contains response model identity, request IDs where supplied, per-call latency, and input/output/cached/reasoning token usage. It never contains the API key. Published Muse Ember 1.1 Standard rates are $0.07/1M input tokens, $0.35/1M output tokens and $0.002/1M cached input tokens. The historical probe's standard-rate equivalent is recorded in the compatibility report; actual billed cost is not independently verified.

## Offline V3 preparation

- V3_TOOL_CONTRACTS.json contains draft strict input/result schemas for all 18 tools; V3_TOOL_CONTRACTS.md documents risk tiers, side effects and the remaining domain-adapter review.
- Booking package coverage is represented per service under OD-04. Agent booking/service changes cannot select Pulse billing or consume Pulse balance (PU-04); only an explicit Pulse-pack purchase proposal is allowed under PU-03.
- Every successful `execute_proposal` result explicitly reports `payment_status=not_collected`; package and Pulse-pack registrations are unpaid until reception collects payment.
- schema_validation.py validates the deliberately limited JSON Schema keyword set used by the contract file. It is a test helper, not a general JSON Schema implementation.
- scenario_catalog.py defines the proposed 15 × 3 × 2 = 90 case matrix, including four synthetic audio cases. The proposed 15 categories still need reconciliation with the owner's authoritative category list.
- fixtures/audio_bakeoff_manifest.json contains 6 synthetic ground-truth utterances (3 Egyptian Arabic, 1 English, 2 code-switched). It is a transcript manifest only; WAV assets have not yet been generated.
- scripted_backend.py is an in-memory synthetic backend. It never imports Linka domain services or connects to a database, clinic account, Supabase, Railway or WhatsApp.
- graders.py provides code graders for tool selection, arguments, write boundaries, transcript WER/CER and critical entities.
- audio_bakeoff.py scores the paired 6-recording results, reports critical-entity and intent/tool accuracy, p50/p95 latency and standard-rate cost equivalents. It treats cached input tokens as a subset of total input tokens (not an extra charge), adds Voice Transcribe's per-hour charge only for Path B, never auto-selects a model path, and never reports an estimate as an invoice.
- Normalize each Responses usage object as `ember_input_tokens = usage.input_tokens` (total, including cached), `ember_cached_input_tokens = usage.input_tokens_details.cached_tokens`, and `ember_output_tokens = usage.output_tokens`. Supply actual WAV duration as `transcription_audio_seconds` for Path B only.
- model_grader.py defines a blinded quality rubric and strict output schema. It does not call Muse.
- The paired pre-pilot audio bakeoff compares native Muse Ember 1.1 audio input with Muse Voice Transcribe → Muse Ember on the same 6 synthetic recordings. Neither path is selected.

All of the above is offline-only. The four-request compatibility probe does not establish Ember audio compatibility. Do not send audio or run the 90-case pilot until the exact Ember audio payload, GitHub Environment protection and a hard spend guard are verified and separately approved.

## Running locally

```bash
META_MODEL_API_KEY=... python tools/agent_v3_eval/compatibility_probe.py
```

## GitHub Actions

`.github/workflows/agent-v3-muse-compatibility.yml`:

- The Muse workflow itself is `workflow_dispatch` only: no pull-request, push, or scheduled trigger.
- The ordinary repository CI runs offline compilation, lint and unit tests for this package; it never receives the Muse key.
- The live job targets the GitHub Environment `muse-eval`. GitHub may create an environment deployment/status record for the run; that record is only in GitHub and does not deploy or modify Railway or the Linka application.
- Before any live run, create/configure `muse-eval`: add the repository owner `GirgesAdam` as a required reviewer and restrict deployment branches to `main`. Do not enable "Prevent self-review" if the owner is the only reviewer and will approve runs they initiate.
- Use the existing owner-authorized GitHub Actions secret named `META_MODEL_API_KEY`; no new Meta key or separate Meta project is required for this approved test. Prefer storing it as an environment secret on `muse-eval` so it is only available to this gated job. If it currently exists only as a repository secret, the owner may add the same existing key value to the environment secret without changing or copying anything to Railway.
- The workflow passes `META_MODEL_API_KEY` only to the single API-call step. It never prints the key, and the report is scanned for it before artifact upload.
- Railway is not used by this workflow. Do not read, copy, update, or deploy any Railway variables or services.
- The live job has no database, Supabase, Railway or WhatsApp credentials.

The workflow file must be available on the default branch before GitHub exposes it for manual dispatch. The PR remains unmerged until the owner approves the merge separately. No Railway configuration or deployment is part of this phase.

## Not reused

Do not reuse `tools/agent_eval`, `.github/workflows/agent-eval-batch-01.yml`, or `.github/workflows/agent-eval-batch-02.yml` for V3. Those are V2-oriented workflows: they enable V2 runtime flags, use the OpenAI provider, and connect to a database. V3 evaluation must not inherit those runtime paths or side effects.

## Backend imports

Run from the repository root with backend dependencies installed, as in CI.

`PYTHONPATH=backend:. python -m unittest discover -s tools/agent_v3_eval/tests`
