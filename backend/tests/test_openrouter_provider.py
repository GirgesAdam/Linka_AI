"""Every model request of the backend goes to OpenRouter, to the one model the owner chose (BL-A35)."""

import json
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from app.agent_v3.model_gateway import CHAT_COMPLETIONS_URL, MODEL_ID, PROVIDER_ROUTING
from app.agents import model_provider
from app.agents.llm_runtime import LLMProviderError, invoke_model
from app.agents.structured_output import StructuredOutputError, invoke_typed_structured_output
from app.core.config import Settings, settings

BASE = {
    "database_url": "postgresql+psycopg://user:pass@localhost:5432/test",
    "migration_database_url": "postgresql+psycopg://user:pass@localhost:5432/test",
    "supabase_url": "https://example.supabase.co",
    "supabase_publishable_key": "sb_publishable_test",
    "supabase_secret_key": "sb_secret_test",
}


class Answer(BaseModel):
    city: str


def completion(content: str, finish_reason: str = "stop") -> dict:
    return {
        "id": "gen-1",
        "object": "chat.completion",
        "created": 1,
        "model": MODEL_ID,
        "choices": [
            {
                "index": 0,
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content},
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


@pytest.fixture
def provider(monkeypatch):
    """Answer each request from a list. Nothing leaves the machine."""
    requests: list[httpx.Request] = []
    answers: list[tuple[int, dict]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        status, body = answers.pop(0) if len(answers) > 1 else answers[0]
        return httpx.Response(status, json=body)

    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-test-not-a-real-key")
    monkeypatch.setattr(model_provider, "_TRANSPORT", httpx.MockTransport(respond))
    model_provider._cached_model.cache_clear()
    yield requests, answers
    model_provider._cached_model.cache_clear()


def ask(max_retries: int = 0) -> Answer:
    return invoke_typed_structured_output(
        model=model_provider.build_onboarding_model(max_retries=max_retries),
        schema=Answer,
        messages=[HumanMessage(content="Where?")],
    )


def test_a_request_goes_to_openrouter_with_the_model_and_routing_of_v3(provider) -> None:
    requests, answers = provider
    answers.append((200, completion('{"city": "Cairo"}')))

    assert ask() == Answer(city="Cairo")

    (request,) = requests
    body = json.loads(request.content)
    assert str(request.url) == CHAT_COMPLETIONS_URL
    assert request.headers["authorization"] == "Bearer sk-or-test-not-a-real-key"
    assert body["model"] == settings.openai_model == MODEL_ID
    assert body["provider"] == PROVIDER_ROUTING
    assert body["reasoning"] == {"effort": "low"}
    assert body["max_tokens"] == settings.onboarding_max_output_tokens
    assert body["response_format"]["type"] == "json_schema"
    # require_parameters leaves out every provider that does not know a parameter.
    assert set(body) - {"stream"} == {
        "model", "messages", "provider", "reasoning", "max_tokens", "response_format",
    }


def test_an_error_inside_a_200_answer_is_a_provider_error(provider) -> None:
    _, answers = provider
    answers.append((200, {"error": {"code": 502, "message": "Provider returned error"}}))

    with pytest.raises(LLMProviderError) as caught:
        ask()

    assert caught.value.status_code == 502
    assert caught.value.retryable is True


def test_an_error_inside_a_200_answer_is_tried_again(provider) -> None:
    requests, answers = provider
    answers += [
        (200, {"error": {"code": 503, "message": "busy"}}),
        (200, completion('{"city": "Giza"}')),
    ]

    assert ask(max_retries=1) == Answer(city="Giza")
    assert len(requests) == 2


def test_an_answer_cut_at_the_limit_is_a_provider_error(provider) -> None:
    _, answers = provider
    answers.append((200, completion('{"city": "Ca', finish_reason="length")))

    with pytest.raises(LLMProviderError):
        ask()


def test_an_answer_that_is_not_json_is_a_structured_output_error(provider) -> None:
    _, answers = provider
    answers.append((200, completion("I cannot say.")))

    with pytest.raises(StructuredOutputError):
        ask()


def test_plain_text_works_too(provider) -> None:
    _, answers = provider
    answers.append((200, completion("أهلاً")))

    model = model_provider.build_realtime_composer_model()

    assert invoke_model(lambda: model.invoke([HumanMessage(content="hi")])).content == "أهلاً"


def test_there_is_no_fallback_model() -> None:
    assert settings.openai_fallback_model is None
    assert model_provider.build_onboarding_fallback_model() is None
    assert model_provider.build_realtime_composer_fallback_model() is None
    assert model_provider.build_realtime_interpreter_fallback_model() is None


def test_a_missing_key_is_named(monkeypatch) -> None:
    monkeypatch.setattr(settings, "openrouter_api_key", None)

    with pytest.raises(model_provider.LLMConfigurationError, match="OPENROUTER_API_KEY"):
        model_provider.build_onboarding_model()


def test_old_openai_variables_change_nothing_and_stop_nothing(monkeypatch) -> None:
    """A deployment that still has them starts, and does not send their model to OpenRouter."""
    for name, value in {
        "LLM_PROVIDER": "openai",
        "OPENAI_API_KEY": "sk-old",
        "OPENAI_MODEL": "gpt-6-luna",
        "OPENAI_FALLBACK_MODEL": "gpt-5-mini",
        "OPENAI_REASONING_EFFORT": "high",
        "OPENAI_ONBOARDING_MAX_OUTPUT_TOKENS": "4096",
        "OPENROUTER_API_KEY": "",
    }.items():
        monkeypatch.setenv(name, value)

    configured = Settings(_env_file=None, **BASE)

    assert configured.llm_provider == "openrouter"
    assert configured.openai_model == MODEL_ID
    assert configured.openai_fallback_model is None
    assert configured.openrouter_api_key is None
    assert configured.onboarding_max_output_tokens == 8192


def test_no_backend_code_names_another_provider_address_or_key() -> None:
    app = Path(__file__).resolve().parent.parent / "app"
    source = "\n".join(path.read_text(encoding="utf-8") for path in app.rglob("*.py"))

    for name in ("api.openai.com", "openai_api_key", "OPENAI_API_KEY", "groq", "generativelanguage"):
        assert name not in source
