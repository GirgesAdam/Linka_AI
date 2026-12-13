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

The report contains response model identity, request IDs where supplied, per-call latency, and input/output/cached/reasoning token usage. It never contains the API key. Muse pricing is not yet confirmed in the Phase 3 handover, so the report deliberately records token usage without estimating cost until verified rates and a pilot budget are approved.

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
