from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import Settings, settings
from app.services.agent_runtime import run_agent_chat, run_agent_for_existing_inbound
from app.services.agent_runtime_common import AgentRuntimeDisabledError
from app.services.agent_v2 import live_chat as v2_live_chat
from app.services.conversation_ownership import ai_dispatch_is_sendable


def _channel_turn():
    workspace_id = uuid4()
    patient_id = uuid4()
    conversation_id = uuid4()
    inbound_id = uuid4()
    workspace = SimpleNamespace(id=workspace_id)
    patient = SimpleNamespace(id=patient_id, status="active")
    conversation = SimpleNamespace(
        id=conversation_id,
        workspace_id=workspace_id,
        patient_id=patient_id,
        owner_type="ai",
        status="open",
    )
    inbound = SimpleNamespace(
        id=inbound_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        sender_type="patient",
        direction="inbound",
        metadata_json={},
    )
    return workspace, patient, conversation, inbound


def test_agent_runtime_is_disabled_by_default() -> None:
    assert Settings.model_fields["agent_runtime_mode"].default == "disabled"
    assert Settings.model_fields["agent_v3_live_ready"].default is False


def test_http_agent_entrypoint_fails_closed_without_writing(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_mode", "disabled")
    with pytest.raises(AgentRuntimeDisabledError):
        run_agent_chat(db=object(), workspace=object(), payload=object())


def test_channel_inbound_is_persist_only_while_runtime_is_disabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_mode", "disabled")
    workspace, patient, conversation, inbound = _channel_turn()

    result = run_agent_for_existing_inbound(
        db=object(),
        workspace=workspace,
        patient=patient,
        conversation=conversation,
        inbound=inbound,
    )

    assert result.agent_paused is True
    assert result.reply is None
    assert result.outbound_message_id is None
    assert result.inbound_message_id == inbound.id
    assert result.conversation_id == conversation.id


def test_disabled_runtime_still_completes_persist_only_for_blocked_customer(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_mode", "disabled")
    workspace, patient, conversation, inbound = _channel_turn()
    patient.status = "blocked"

    result = run_agent_for_existing_inbound(
        db=object(),
        workspace=workspace,
        patient=patient,
        conversation=conversation,
        inbound=inbound,
    )

    assert result.agent_paused is True
    assert result.reply is None
    assert result.outbound_message_id is None


def test_v2_entrypoint_cannot_be_reenabled_by_legacy_flag(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_v2_live_enabled", True)
    monkeypatch.setattr(settings, "agent_runtime_mode", "disabled")

    with pytest.raises(AgentRuntimeDisabledError, match="Agent V2 is retired"):
        v2_live_chat.run_agent_chat(db=object(), workspace=object(), payload=object())


def test_v1_runtime_module_is_physically_removed() -> None:
    backend = Path(__file__).resolve().parent.parent
    assert not (backend / "app/services/agent_chat.py").exists()


def test_transport_never_dispatches_legacy_replies_even_after_v3_cutover(monkeypatch) -> None:
    conversation = SimpleNamespace(
        owner_type="ai",
        status="open",
        ownership_changed_at=None,
    )
    legacy_reply = SimpleNamespace(
        sender_type="ai",
        metadata_json={"in_reply_to_message_id": str(uuid4())},
        created_at=datetime.now(UTC),
    )

    for mode, ready in (("disabled", False), ("v3", False), ("v3", True)):
        monkeypatch.setattr(settings, "agent_runtime_mode", mode)
        monkeypatch.setattr(settings, "agent_v3_live_ready", ready)
        assert ai_dispatch_is_sendable(
            conversation=conversation,
            message=legacy_reply,
            active_handoff=None,
        ) is False

    legacy_reply_with_only_fk = SimpleNamespace(
        sender_type="ai",
        metadata_json={},
        in_reply_to_message_id=uuid4(),
        created_at=datetime.now(UTC),
    )
    for mode, ready in (("disabled", False), ("v3", False), ("v3", True)):
        monkeypatch.setattr(settings, "agent_runtime_mode", mode)
        monkeypatch.setattr(settings, "agent_v3_live_ready", ready)
        assert ai_dispatch_is_sendable(
            conversation=conversation,
            message=legacy_reply_with_only_fk,
            active_handoff=None,
        ) is False

    monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
    monkeypatch.setattr(settings, "agent_v3_live_ready", True)
    v3_reply = SimpleNamespace(
        sender_type="ai",
        in_reply_to_message_id=uuid4(),
        metadata_json={
            "in_reply_to_message_id": str(uuid4()),
            "agent_runtime_version": "v3",
        },
        created_at=datetime.now(UTC),
    )
    assert ai_dispatch_is_sendable(
        conversation=conversation,
        message=v3_reply,
        active_handoff=None,
    ) is True

    automated_notice = SimpleNamespace(sender_type="ai", metadata_json={})
    assert ai_dispatch_is_sendable(
        conversation=conversation,
        message=automated_notice,
        active_handoff=None,
    ) is True

    staff_reply = SimpleNamespace(sender_type="staff", metadata_json={})
    assert ai_dispatch_is_sendable(
        conversation=conversation,
        message=staff_reply,
        active_handoff=None,
    ) is True


def test_v3_mode_without_readiness_remains_persist_only(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
    monkeypatch.setattr(settings, "agent_v3_live_ready", False)
    workspace, patient, conversation, inbound = _channel_turn()

    result = run_agent_for_existing_inbound(
        db=object(),
        workspace=workspace,
        patient=patient,
        conversation=conversation,
        inbound=inbound,
    )
    assert result.agent_paused is True
    assert result.reply is None
    assert result.outbound_message_id is None


def test_v3_mode_still_fails_closed_until_v3_readiness_is_explicit(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
    monkeypatch.setattr(settings, "agent_v3_live_ready", False)
    workspace, patient, conversation, inbound = _channel_turn()

    result = run_agent_for_existing_inbound(
        db=object(),
        workspace=workspace,
        patient=patient,
        conversation=conversation,
        inbound=inbound,
    )
    assert result.agent_paused is True
    assert result.reply is None
    assert result.outbound_message_id is None

    with pytest.raises(AgentRuntimeDisabledError, match="Agent V3 is not ready"):
        run_agent_chat(db=object(), workspace=workspace, payload=object())


def test_live_channel_path_does_not_select_v1_v2_or_legacy_whatsapp_actions() -> None:
    backend = Path(__file__).resolve().parent.parent
    channels = (backend / "app/services/channels.py").read_text(encoding="utf-8")
    agent_route = (backend / "app/api/routes/agent.py").read_text(encoding="utf-8")

    assert "app.services.agent_runtime import run_agent_for_existing_inbound" in channels
    assert "app.services.agent_v2.live_chat" not in channels
    assert "process_whatsapp_booking_action" not in channels
    assert "whatsapp_booking_dispatch_metadata" not in channels
    assert "app.services.agent_runtime import run_agent_chat" in agent_route
    assert "app.services.agent_v2.live_chat" not in agent_route
