from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent




def test_legacy_interpreter_modules_are_removed_and_unified_owns_llm() -> None:
    for relative in (
        "app/agents/semantic_router.py",
        "app/agents/flow_interpreter.py",
        "app/agents/tool_selection.py",
        # Agent V1's unified interpreter was removed during V3 legacy closure.
        "app/agents/turn_models.py",
        "app/agents/turn_interpreter.py",
    ):
        assert not (BACKEND / relative).exists()
