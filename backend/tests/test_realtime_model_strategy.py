from pathlib import Path


def test_realtime_model_chain_source_has_no_customer_text_heuristics() -> None:
    backend = Path(__file__).resolve().parent.parent
    runtime = (backend / "app/agents/llm_runtime.py").read_text(encoding="utf-8").lower()

    # Regex in llm_runtime is allowed only for provider-secret redaction; customer
    # language interpretation remains semantic/LLM-owned rather than lexical.
    assert "_sensitive_provider_patterns" in runtime
    for token in ("re.search", "re.match", "difflib."):
        assert token not in runtime
