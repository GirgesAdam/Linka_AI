from pathlib import Path

ACTIVE_ROUTING_FILES = ("app/agents/clinic_grounding.py",)
LEGACY_ROUTING_FILES = (
    "app/agents/semantic_router.py",
    "app/agents/flow_interpreter.py",
    "app/agents/tool_selection.py",
    # Agent V1 was removed during legacy closure and must not return.
    "app/services/agent_chat.py",
    "app/agents/turn_models.py",
    "app/agents/turn_interpreter.py",
    "app/agents/grounded_response.py",
    "app/agents/capability_policy.py",
)


def test_routing_architecture_has_no_legacy_lexical_rule_tables() -> None:
    backend = Path(__file__).resolve().parent.parent
    for relative in LEGACY_ROUTING_FILES:
        assert not (backend / relative).exists()

    source = "\n".join(
        (backend / relative).read_text(encoding="utf-8") for relative in ACTIVE_ROUTING_FILES
    )
    forbidden = (
        "_MEDICAL",
        "_BOOKING",
        "_CANCEL",
        "_CONFIRM",
        "_RESCHEDULE",
        "explicit_booking_intent",
        "select_offered_booking_slot",
        'if "حجز" in',
        "if 'حجز' in",
    )
    for token in forbidden:
        assert token not in source


def test_grounded_runtime_does_not_use_regex_or_lexical_matching() -> None:
    backend = Path(__file__).resolve().parent.parent
    grounding = (backend / "app/agents/clinic_grounding.py").read_text(encoding="utf-8").lower()
    for token in ("re.compile", "re.search", "re.match", "difflib."):
        assert token not in grounding
