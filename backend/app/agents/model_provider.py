from __future__ import annotations

import json
from functools import lru_cache

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.core.config import settings

BASE_URL = "https://openrouter.ai/api/v1"
# The routing of Agent V3 (BL-A35): the lowest price first, and nobody above these USD for a million
# tokens. It is repeated because the application must not load V3; a test keeps the two the same.
PROVIDER_ROUTING = {
    "sort": "price",
    "require_parameters": True,
    "max_price": {"prompt": 0.075, "completion": 0.3},
}
# Tests put a scripted transport here.
_TRANSPORT: httpx.BaseTransport | None = None


class LLMConfigurationError(RuntimeError):
    pass


def _require_api_key() -> str:
    if not settings.openrouter_api_key:
        raise LLMConfigurationError(
            "OPENROUTER_API_KEY is not configured. Add it to the backend environment."
        )
    return settings.openrouter_api_key


def _use_status_of_inner_error(response: httpx.Response) -> None:
    """OpenRouter can report a failed provider inside an answer with status 200."""
    if response.status_code != 200:
        return
    response.read()
    try:
        error = response.json().get("error")
    except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
        return
    if error:
        code = error.get("code") if isinstance(error, dict) else None
        response.status_code = code if isinstance(code, int) and 400 <= code <= 599 else 502


@lru_cache(maxsize=32)
def _cached_model(
    *,
    api_key: str,
    model: str,
    max_tokens: int,
    timeout_seconds: int,
    max_retries: int,
) -> BaseChatModel:
    """Reuse stateless clients. Conversation state stays in Linka's own database."""
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=BASE_URL,
        use_responses_api=False,
        timeout=timeout_seconds,
        max_retries=max_retries,
        streaming=False,
        http_client=httpx.Client(
            transport=_TRANSPORT,
            timeout=timeout_seconds,
            event_hooks={"response": [_use_status_of_inner_error]},
        ),
        # In the form that OpenRouter documents, and the same routing as Agent V3.
        extra_body={
            "max_tokens": max_tokens,
            "reasoning": {"effort": "low"},
            "provider": PROVIDER_ROUTING,
        },
    )


def _build_model(*, max_tokens: int, max_retries: int | None = None) -> BaseChatModel:
    return _cached_model(
        api_key=_require_api_key(),
        model=settings.openai_model,
        max_tokens=max_tokens,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries if max_retries is None else max_retries,
    )


def build_realtime_interpreter_model() -> BaseChatModel:
    return _build_model(
        max_tokens=settings.agent_router_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_realtime_interpreter_fallback_model() -> BaseChatModel | None:
    return None


def build_realtime_interpreter_emergency_model() -> BaseChatModel | None:
    return None


def build_realtime_composer_model() -> BaseChatModel:
    return _build_model(
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_realtime_composer_fallback_model() -> BaseChatModel | None:
    return None


def build_chat_model() -> BaseChatModel:
    return _build_model(
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_chat_fallback_model() -> BaseChatModel | None:
    return None


def build_semantic_router_model() -> BaseChatModel:
    return _build_model(
        max_tokens=settings.agent_router_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_semantic_router_fallback_model() -> BaseChatModel | None:
    return None


def build_flow_interpreter_model() -> BaseChatModel:
    return _build_model(
        max_tokens=settings.agent_flow_interpreter_max_output_tokens,
        max_retries=settings.llm_realtime_max_retries,
    )


def build_flow_interpreter_fallback_model() -> BaseChatModel | None:
    return None


def build_onboarding_model(*, max_retries: int | None = None) -> BaseChatModel:
    return _build_model(
        max_tokens=settings.onboarding_max_output_tokens,
        max_retries=max_retries,
    )


def build_onboarding_fallback_model(*, max_retries: int | None = None) -> BaseChatModel | None:
    del max_retries
    return None


def build_utility_model() -> BaseChatModel:
    return _build_model(
        max_tokens=1024,
    )


def model_label(model_name: str) -> str:
    return f"openrouter:{model_name}"


def active_model_name() -> str:
    return settings.openai_model


def active_model_label() -> str:
    return model_label(active_model_name())
