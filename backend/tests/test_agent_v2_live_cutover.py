from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.services.agent_runtime_common import AgentRuntimeDisabledError
from app.services.agent_v2 import live_chat


def test_agent_v2_live_cutover_defaults_off() -> None:
    assert Settings.model_fields["agent_v2_live_enabled"].default is False


def test_frozen_v2_refuses_without_explicit_opt_in_and_has_no_v1_fallback(monkeypatch) -> None:
    monkeypatch.setattr(live_chat.settings, "agent_v2_live_enabled", False)
    assert not hasattr(live_chat, "run_agent_chat_v1")
    assert not hasattr(live_chat, "run_agent_for_existing_inbound_v1")

    with pytest.raises(AgentRuntimeDisabledError):
        live_chat.run_agent_chat(db="db", workspace="workspace", payload="payload")
    with pytest.raises(AgentRuntimeDisabledError):
        live_chat.run_agent_for_existing_inbound(
            db="db",
            workspace="workspace",
            patient="patient",
            conversation="conversation",
            inbound="inbound",
            source="test-channel",
        )


def test_opted_in_v2_reference_runs_v2_only(monkeypatch) -> None:
    monkeypatch.setattr(live_chat.settings, "agent_v2_live_enabled", True)

    def fail_after_v2_selection(*args, **kwargs):
        raise RuntimeError("v2-started")

    monkeypatch.setattr(live_chat, "_get_patient_v2", fail_after_v2_selection)

    with pytest.raises(RuntimeError, match="v2-started"):
        live_chat.run_agent_chat(
            db="db",
            workspace=SimpleNamespace(id="workspace-id"),
            payload=SimpleNamespace(patient_id="patient-id"),
        )
