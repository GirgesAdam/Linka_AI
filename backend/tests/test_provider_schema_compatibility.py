from pathlib import Path

from app.agents.structured_output import canonicalize_provider_json_schema
from app.schemas.onboarding_ai import OnboardingTurnDecision

LOCAL_ONLY = {
    "default",
    "examples",
    "pattern",
    "minLength",
    "maxLength",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "const",
}


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_onboarding_schema_contains_rich_local_pydantic_keywords() -> None:
    raw = OnboardingTurnDecision.model_json_schema()
    keys = set(_keys(raw))

    assert "default" in keys
    assert "pattern" in keys
    assert "minLength" in keys
    assert "exclusiveMinimum" in keys
    assert "$defs" in keys
    assert "$ref" in keys
    assert "anyOf" in keys


def test_provider_schema_removes_local_only_keywords_recursively() -> None:
    clean = canonicalize_provider_json_schema(OnboardingTurnDecision.model_json_schema())
    clean_keys = set(_keys(clean))

    assert not (LOCAL_ONLY & clean_keys)


def test_provider_schema_uses_portable_subset() -> None:
    clean = canonicalize_provider_json_schema(OnboardingTurnDecision.model_json_schema())
    keys = set(_keys(clean))

    assert "properties" in keys
    assert "required" in keys
    assert "additionalProperties" in keys
    assert "items" in keys
    assert "minimum" in keys
    assert "maximum" in keys
    assert "format" in keys

    assert "$defs" not in keys
    assert "$ref" not in keys
    assert "anyOf" not in keys


def test_nullable_fields_are_type_arrays_after_canonicalization() -> None:
    clean = canonicalize_provider_json_schema(OnboardingTurnDecision.model_json_schema())
    plan = clean["properties"]["plan"]
    branch = plan["properties"]["branches"]["items"]

    assert branch["properties"]["city"]["type"] == ["string", "null"]


def test_provider_schema_preserves_string_literal_as_single_value_enum() -> None:
    from app.schemas.analytics_composable import AnalyticsComposePlan

    clean = canonicalize_provider_json_schema(AnalyticsComposePlan.model_json_schema())
    business = clean["properties"]["business_plan"]
    audience = clean["properties"]["audience_plan"]

    assert business["properties"]["kind"]["enum"] == ["business_analytics"]
    assert audience["properties"]["kind"]["enum"] == ["patient_audience"]
    assert "const" not in set(_keys(clean))


def test_local_pydantic_validation_stays_strict_after_provider_sanitization() -> None:
    from pydantic import ValidationError

    from app.schemas.onboarding_ai import OnboardingServicePlan

    try:
        OnboardingServicePlan(
            key="laser",
            name="Laser",
            slug="INVALID SLUG",
            duration_minutes=30,
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("Local regex validation must remain active.")


def test_runtime_catches_openai_api_errors() -> None:
    backend = Path(__file__).resolve().parent.parent
    source = (backend / "app/agents/llm_runtime.py").read_text(encoding="utf-8")

    assert "openai.APIError" in source
    assert "_status_from_exception" in source
    assert "except (openai.APIError, openai.LengthFinishReasonError) as exc" in source


def test_provider_schema_keeps_only_root_title_for_function_name() -> None:
    clean = canonicalize_provider_json_schema(OnboardingTurnDecision.model_json_schema())

    assert clean["title"] == "OnboardingTurnDecision"
    nested = {key: value for key, value in clean.items() if key != "title"}
    assert "title" not in set(_keys(nested))
