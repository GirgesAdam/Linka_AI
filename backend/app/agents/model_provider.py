from __future__ import annotations

from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.core.config import settings


class LLMConfigurationError(RuntimeError):
    pass


def _require_provider_key() -> str:
    if settings.llm_provider == "meta":
        if not settings.meta_model_api_key:
            raise LLMConfigurationError(
                "META_MODEL_API_KEY is not configured. Add it to the backend environment."
            )
        return settings.meta_model_api_key
    if not settings.openai_api_key:
        raise LLMConfigurationError(
            "OPENAI_API_KEY is not configured. Add it to the backend environment."
        )
    return settings.openai_api_key


def active_model_name() -> str:
    return settings.active_llm_model


def _provider_base_url() -> str | None:
    return settings.meta_model_base_url.rstrip("/") if settings.llm_provider == "meta" else None


def _fallback_model_name() -> str | None:
    return settings.active_llm_fallback_model


@lru_cache(maxsize=32)
def _cached_openai_model(
    *,
    api_key: str,
    model: str,
    reasoning_effort: str,
    max_tokens: int,
    timeout_seconds: int,
    max_retries: int,
    base_url: str | None = None,
    prompt_cache_mode: str | None = None,
    prompt_cache_ttl: str | None = None,
) -> BaseChatModel:
    """Reuse stateless OpenAI-compatible Responses API clients across turns.

    Linka owns conversation and workflow state. Provider response storage stays
    disabled; Meta Model API and OpenAI share the Responses API client contract.
    """
    prompt_cache_options = None
    if prompt_cache_mode is not None:
        prompt_cache_options = {"mode": prompt_cache_mode}
        if prompt_cache_ttl is not None:
            prompt_cache_options["ttl"] = prompt_cache_ttl

    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        use_responses_api=True,
        output_version="v0",
        reasoning={"effort": reasoning_effort},
        max_tokens=max_tokens,
        timeout=timeout_seconds,
        max_retries=max_retries,
        streaming=False,
        store=False,
        prompt_cache_options=prompt_cache_options,
    )


def _reasoning_effort_for(model: str) -> str:
    if settings.llm_provider == "meta":
        return settings.meta_reasoning_effort
    if settings.openai_fallback_model and model == settings.openai_fallback_model:
        return settings.openai_fallback_reasoning_effort
    return settings.openai_reasoning_effort


def _supports_explicit_prompt_cache(model: str) -> bool:
    """Return whether the configured GPT family supports explicit breakpoints."""

    normalized = str(model).strip().lower()
    if not normalized.startswith("gpt-"):
        return False
    version = normalized.removeprefix("gpt-").split("-", 1)[0]
    parts = version.split(".", 1)
    try:
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) == 2 else 0
    except ValueError:
        return False
    return (major, minor) >= (5, 6)


def _build_openai_model(
    *,
    model: str,
    max_tokens: int,
    max_retries: int | None = None,
    prompt_cache_mode: str | None = None,
    prompt_cache_ttl: str | None = None,
) -> BaseChatModel:
    retries = settings.llm_max_retries if max_retries is None else max_retries
    return _cached_openai_model(
        api_key=_require_provider_key(),
        model=model,
        reasoning_effort=_reasoning_effort_for(model),
        max_tokens=max_tokens,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=retries,
        base_url=_provider_base_url(),
        prompt_cache_mode=prompt_cache_mode,
        prompt_cache_ttl=prompt_cache_ttl,
    )


def _build_optional_fallback_model(
    *,
    max_tokens: int,
    max_retries: int | None = None,
) -> BaseChatModel | None:
    fallback = _fallback_model_name()
    if not fallback or fallback == active_model_name():
        return None
    return _build_openai_model(
        model=fallback,
        max_tokens=max_tokens,
        max_retries=max_retries,
    )


def build_realtime_interpreter_model() -> BaseChatModel:
    primary_model = active_model_name()
    explicit_cache = _supports_explicit_prompt_cache(primary_model)
    return _build_openai_model(
        model=primary_model,
        max_tokens=settings.agent_router_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
        prompt_cache_mode="explicit" if explicit_cache else None,
        prompt_cache_ttl="30m" if explicit_cache else None,
    )


def build_realtime_interpreter_fallback_model() -> BaseChatModel | None:
    fallback = _fallback_model_name()
    if not fallback or fallback == active_model_name():
        return None
    explicit_cache = _supports_explicit_prompt_cache(fallback)
    return _build_openai_model(
        model=fallback,
        max_tokens=settings.agent_router_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
        prompt_cache_mode="explicit" if explicit_cache else None,
        prompt_cache_ttl="30m" if explicit_cache else None,
    )


def build_realtime_interpreter_emergency_model() -> BaseChatModel | None:
    return None


def build_realtime_composer_model() -> BaseChatModel:
    return _build_openai_model(
        model=active_model_name(),
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_realtime_composer_fallback_model() -> BaseChatModel | None:
    return _build_optional_fallback_model(
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_chat_model() -> BaseChatModel:
    return _build_openai_model(
        model=active_model_name(),
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_chat_fallback_model() -> BaseChatModel | None:
    return _build_optional_fallback_model(
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_semantic_router_model() -> BaseChatModel:
    return _build_openai_model(
        model=active_model_name(),
        max_tokens=settings.agent_router_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_semantic_router_fallback_model() -> BaseChatModel | None:
    return _build_optional_fallback_model(
        max_tokens=settings.agent_router_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_flow_interpreter_model() -> BaseChatModel:
    return _build_openai_model(
        model=active_model_name(),
        max_tokens=settings.agent_flow_interpreter_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_flow_interpreter_fallback_model() -> BaseChatModel | None:
    return _build_optional_fallback_model(
        max_tokens=settings.agent_flow_interpreter_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_onboarding_model(*, max_retries: int | None = None) -> BaseChatModel:
    return _build_openai_model(
        model=active_model_name(),
        max_tokens=settings.openai_onboarding_max_output_tokens,
        max_retries=max_retries,
    )


def build_onboarding_fallback_model(
    *,
    max_retries: int | None = None,
) -> BaseChatModel | None:
    return _build_optional_fallback_model(
        max_tokens=settings.openai_onboarding_max_output_tokens,
        max_retries=max_retries,
    )


def build_utility_model() -> BaseChatModel:
    return _build_openai_model(
        model=active_model_name(),
        max_tokens=1024,
    )


def model_label(model_name: str) -> str:
    provider = "meta" if settings.llm_provider == "meta" else "openai"
    return f"{provider}:{model_name}"


def active_model_label() -> str:
    return model_label(active_model_name())
