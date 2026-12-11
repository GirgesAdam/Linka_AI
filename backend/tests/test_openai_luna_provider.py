from pathlib import Path

import pytest
from langchain_openai import ChatOpenAI

from app.agents.model_provider import (
    LLMConfigurationError,
    active_model_label,
    build_chat_fallback_model,
    build_chat_model,
    build_flow_interpreter_fallback_model,
    build_flow_interpreter_model,
    build_onboarding_fallback_model,
    build_onboarding_model,
    build_realtime_composer_fallback_model,
    build_realtime_composer_model,
    build_realtime_interpreter_fallback_model,
    build_realtime_interpreter_model,
    build_semantic_router_fallback_model,
    build_semantic_router_model,
    build_utility_model,
)
from app.core.config import Settings, settings


def _settings_kwargs() -> dict[str, str]:
    return {
        "database_url": "postgresql+psycopg://user:pass@localhost:5432/test",
        "migration_database_url": "postgresql+psycopg://user:pass@localhost:5432/test",
        "supabase_url": "https://example.supabase.co",
        "supabase_publishable_key": "sb_publishable_test",
        "supabase_secret_key": "sb_secret_test",
    }


def test_openai_only_settings_use_luna_with_gpt5_mini_fallback() -> None:
    configured = Settings(
        _env_file=None,
        **_settings_kwargs(),
        llm_provider="openai",
        openai_api_key="sk-test-not-a-real-key",
    )

    assert configured.llm_provider == "openai"
    assert configured.openai_model == "gpt-6-luna"
    assert configured.openai_fallback_model == "gpt-5-mini"
    assert configured.openai_reasoning_effort == "low"
    assert configured.openai_fallback_reasoning_effort == "low"
    assert configured.agent_max_tool_rounds == 2
    assert configured.agent_recursion_limit == 8


def test_openai_provider_builds_responses_api_primary_and_fallback(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test-not-a-real-key")
    monkeypatch.setattr(settings, "openai_model", "gpt-6-luna")
    monkeypatch.setattr(settings, "openai_fallback_model", "gpt-5-mini")
    monkeypatch.setattr(settings, "openai_reasoning_effort", "low")
    monkeypatch.setattr(settings, "openai_fallback_reasoning_effort", "low")

    primary = build_chat_model()
    fallback = build_chat_fallback_model()

    assert isinstance(primary, ChatOpenAI)
    assert primary.model_name == "gpt-6-luna"
    assert primary.use_responses_api is True
    assert primary.store is False
    assert primary.reasoning == {"effort": "low"}

    assert isinstance(fallback, ChatOpenAI)
    assert fallback.model_name == "gpt-5-mini"
    assert fallback.use_responses_api is True
    assert fallback.store is False
    assert fallback.reasoning == {"effort": "low"}


def test_meta_provider_uses_responses_api_and_never_falls_back_to_openai(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "meta")
    monkeypatch.setattr(settings, "meta_model_api_key", "meta-test-not-a-real-key")
    monkeypatch.setattr(settings, "meta_model", "muse-ember-1.1")
    monkeypatch.setattr(settings, "meta_model_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "meta_reasoning_effort", "low")
    # An OpenAI key and fallback may still exist in the environment, but Meta
    # evaluation must not use either when its own key or endpoint fails.
    monkeypatch.setattr(settings, "openai_api_key", "sk-test-not-a-real-key")
    monkeypatch.setattr(settings, "openai_fallback_model", "gpt-5-mini")

    primary = build_chat_model()

    assert isinstance(primary, ChatOpenAI)
    assert primary.model_name == "muse-ember-1.1"
    assert primary.openai_api_base.rstrip("/") == "https://api.meta.ai/v1"
    assert primary.use_responses_api is True
    assert primary.store is False
    assert primary.reasoning == {"effort": "low"}
    assert build_chat_fallback_model() is None
    assert active_model_label() == "meta:muse-ember-1.1"


def test_all_agent_model_builders_use_muse_without_openai_fallback(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "meta")
    monkeypatch.setattr(settings, "meta_model_api_key", "meta-test-not-a-real-key")
    monkeypatch.setattr(settings, "meta_model", "muse-ember-1.1")
    monkeypatch.setattr(settings, "meta_model_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "meta_reasoning_effort", "low")
    monkeypatch.setattr(settings, "openai_fallback_model", "gpt-5-mini")

    primary_builders = (
        build_chat_model,
        build_realtime_interpreter_model,
        build_realtime_composer_model,
        build_semantic_router_model,
        build_flow_interpreter_model,
        build_onboarding_model,
        build_utility_model,
    )
    fallback_builders = (
        build_chat_fallback_model,
        build_realtime_interpreter_fallback_model,
        build_realtime_composer_fallback_model,
        build_semantic_router_fallback_model,
        build_flow_interpreter_fallback_model,
        build_onboarding_fallback_model,
    )

    for build in primary_builders:
        model = build()
        assert model.model_name == "muse-ember-1.1"
        assert model.openai_api_base.rstrip("/") == "https://api.meta.ai/v1"

    assert all(build() is None for build in fallback_builders)


def test_meta_provider_does_not_use_openai_key_when_meta_secret_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "meta")
    monkeypatch.setattr(settings, "meta_model_api_key", None)
    monkeypatch.setattr(settings, "openai_api_key", "sk-test-not-a-real-key")

    with pytest.raises(LLMConfigurationError, match="META_MODEL_API_KEY"):
        build_chat_model()


def test_openai_base_models_are_process_cached() -> None:
    backend = Path(__file__).resolve().parent.parent
    source = (backend / "app/agents/model_provider.py").read_text(encoding="utf-8")
    assert "@lru_cache(maxsize=32)" in source
    assert "def _cached_openai_model" in source


def test_runtime_has_no_groq_dependency() -> None:
    backend = Path(__file__).resolve().parent.parent
    files = (
        "app/core/config.py",
        "app/agents/model_provider.py",
        "app/agents/structured_output.py",
        "app/agents/llm_runtime.py",
    )
    source = "\n".join(
        (backend / relative).read_text(encoding="utf-8") for relative in files
    ).lower()

    assert "chatgroq" not in source
    assert "langchain_groq" not in source
    assert "groq_api_key" not in source


def test_v2_runtime_model_selection_uses_active_provider_settings() -> None:
    backend = Path(__file__).resolve().parent.parent
    paths = (
        "app/agents/v2/turn_interpreter.py",
        "app/agents/v2/responder.py",
        "app/agents/v2/terminal_composer.py",
        "app/agents/v2/availability_reference_interpreter.py",
        "app/agents/v2/availability_composer.py",
        "app/agents/v2/price_device_composer.py",
        "app/services/agent_v2/live_chat.py",
    )
    for path in paths:
        source = (backend / path).read_text(encoding="utf-8")
        assert "settings.openai_model" not in source, path
        assert "settings.openai_fallback_model" not in source, path
        assert "settings.active_llm_model" in source, path
        assert "settings.active_llm_fallback_model" in source, path
