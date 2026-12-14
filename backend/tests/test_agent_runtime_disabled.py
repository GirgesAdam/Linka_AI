"""Legacy closure gates: no V1/V2 runtime path and no legacy-agent send while disabled."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.routes import agent as agent_route
from app.core.config import Settings, settings
from app.core.whatsapp_booking_actions import (
    ATTENDANCE_CONFIRM_PREFIX,
    RESCHEDULE_PREFIX,
)
from app.models.automation_job import AutomationJob
from app.models.crm_task import CRMTask
from app.services import agent_runtime, automations, whatsapp_interactions
from app.services.agent_runtime_common import AgentChatError, AgentRuntimeDisabledError

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent


def test_runtime_mode_defaults_to_disabled_with_empty_allowlist() -> None:
    field = Settings.model_fields["agent_runtime_mode"]
    assert field.default == "disabled"
    assert field.annotation.__args__ == ("disabled", "v3")
    assert Settings.model_fields["agent_v3_clinics"].default == ()
    assert agent_runtime.agent_runtime_enabled() is False


# ---------------------------------------------------------------- facade


class _RecordingDb:
    def __init__(self) -> None:
        self.commits = 0
        self.added: list[object] = []

    def commit(self) -> None:
        self.commits += 1

    def add(self, row: object) -> None:  # pragma: no cover - must never happen
        self.added.append(row)


def _turn(**overrides):
    workspace_id = uuid4()
    conversation_id = uuid4()
    patient_id = uuid4()
    values = {
        "workspace": SimpleNamespace(id=workspace_id),
        "patient": SimpleNamespace(id=patient_id, status="active"),
        "conversation": SimpleNamespace(id=conversation_id, patient_id=patient_id, owner_type="ai"),
        "inbound": SimpleNamespace(
            id=uuid4(),
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            sender_type="patient",
            direction="inbound",
            content="عايز احجز",
            metadata_json={"source": "meta"},
        ),
    }
    values.update(overrides)
    return values


@pytest.fixture
def handoff_calls(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(agent_runtime, "create_handoff", lambda db, **kwargs: calls.append(kwargs))
    return calls


def test_channel_inbound_is_stored_for_staff_with_no_ai_reply(handoff_calls) -> None:
    db = _RecordingDb()
    turn = _turn()
    response = agent_runtime.run_agent_for_existing_inbound(db=db, source="meta_whatsapp", **turn)

    assert response.outbound_message_id is None
    assert response.reply is None
    assert response.agent_paused is True
    assert response.model is None
    assert db.added == []
    metadata = turn["inbound"].metadata_json
    assert metadata["agent_runtime"] == {"mode": "disabled", "source": "meta_whatsapp"}
    assert metadata["agent_run_id"] == str(response.run_id)
    assert metadata["source"] == "meta"


def test_disabled_runtime_hands_ai_owned_conversation_to_reception(handoff_calls) -> None:
    db = _RecordingDb()
    turn = _turn()
    response = agent_runtime.run_agent_for_existing_inbound(db=db, **turn)

    assert response.handoff_required is True
    assert response.outbound_message_id is None
    assert len(handoff_calls) == 1
    call = handoff_calls[0]
    assert call["conversation"] is turn["conversation"]
    assert call["patient"] is turn["patient"]
    assert call["workspace_id"] == turn["workspace"].id
    assert call["reason"] == agent_runtime.RUNTIME_DISABLED_HANDOFF_REASON
    assert call["commit"] is False
    assert db.commits == 1


def test_disabled_runtime_leaves_staff_owned_conversation_alone(handoff_calls) -> None:
    turn = _turn()
    turn["conversation"].owner_type = "human"
    response = agent_runtime.run_agent_for_existing_inbound(db=_RecordingDb(), **turn)

    assert response.handoff_required is True
    assert handoff_calls == []


def test_channel_inbound_keeps_tenant_and_ownership_preconditions(handoff_calls) -> None:
    turn = _turn()
    turn["inbound"].workspace_id = uuid4()
    with pytest.raises(AgentChatError):
        agent_runtime.run_agent_for_existing_inbound(db=_RecordingDb(), **turn)

    turn = _turn()
    turn["inbound"].sender_type = "staff"
    with pytest.raises(AgentChatError):
        agent_runtime.run_agent_for_existing_inbound(db=_RecordingDb(), **turn)


def test_http_agent_turn_is_refused_without_writes() -> None:
    with pytest.raises(AgentRuntimeDisabledError):
        agent_runtime.run_agent_chat(db=None, workspace=None, payload=None)


def test_http_route_returns_503_agent_runtime_disabled(monkeypatch) -> None:
    monkeypatch.setattr(agent_route, "_enforce_demo_agent_budget", lambda *a, **k: None)
    access = SimpleNamespace(workspace=SimpleNamespace(id=uuid4()))
    with pytest.raises(HTTPException) as raised:
        agent_route.chat_with_tia_agent(payload=SimpleNamespace(), access=access, db=None)
    assert raised.value.status_code == 503
    assert raised.value.detail["code"] == "agent_runtime_disabled"


# ------------------------------------------------- no legacy runtime reachable


def test_application_import_graph_loads_no_v1_v2_or_v3_runtime() -> None:
    code = (
        "import sys, app.main\n"
        "bad = sorted(m for m in sys.modules if m.startswith(("
        "'app.services.agent_v2', 'app.agents.v2', 'app.services.agent_chat', "
        "'app.agents.followup_composer', 'app.agent_v3')))\n"
        "print(','.join(bad))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == ""


def test_v1_runtime_is_deleted_and_not_imported_anywhere() -> None:
    assert not (BACKEND / "app/services/agent_chat.py").exists()
    offenders = []
    for path in [*BACKEND.joinpath("app").rglob("*.py"), *REPO.joinpath("tools").rglob("*.py")]:
        text = path.read_text(encoding="utf-8")
        if "app.services.agent_chat" in text or "services import agent_chat" in text:
            offenders.append(str(path.relative_to(REPO)))
    assert offenders == []


def test_live_entrypoints_route_only_through_the_runtime_facade() -> None:
    channels = (BACKEND / "app/services/channels.py").read_text(encoding="utf-8")
    route = (BACKEND / "app/api/routes/agent.py").read_text(encoding="utf-8")
    for source in (channels, route):
        assert "agent_v2" not in source
        assert "from app.services.agent_runtime import" in source


# ------------------------------------------------------- WhatsApp buttons


class _ExplodingDb:
    def __getattr__(self, name):  # pragma: no cover - failure path
        raise AssertionError(f"button handler touched the database: {name}")


def _button(button_id: str):
    return SimpleNamespace(
        metadata_json={"interactive_reply": {"type": "button_reply", "id": button_id}}
    )


@pytest.mark.parametrize(
    "button_id",
    [
        f"tia.booking.proposal.confirm:{uuid4()}",
        f"tia.booking.proposal.edit:{uuid4()}",
        f"{RESCHEDULE_PREFIX}{uuid4()}",
    ],
)
def test_legacy_booking_buttons_never_execute(button_id: str) -> None:
    result = whatsapp_interactions.process_whatsapp_booking_action(
        _ExplodingDb(),
        workspace=SimpleNamespace(id=uuid4()),
        patient=SimpleNamespace(id=uuid4()),
        conversation=SimpleNamespace(owner_type="ai", status="open"),
        inbound=_button(button_id),
    )
    assert result is None


def test_attendance_confirmation_button_is_still_recognised() -> None:
    action = whatsapp_interactions.parse_whatsapp_booking_action(
        _button(f"{ATTENDANCE_CONFIRM_PREFIX}{uuid4()}").metadata_json
    )
    assert action is not None and action.action == "attendance_confirm"


def test_whatsapp_interactions_has_no_v2_or_agent_tool_dependency() -> None:
    source = (BACKEND / "app/services/whatsapp_interactions.py").read_text(encoding="utf-8")
    for token in ("agent_v2", "agents.tools", "execute_booking_proposal", "start_flow("):
        assert token not in source


# ------------------------------------------------------------- dispatch gate


def _message(*, sender_type="ai", in_reply=False, **metadata):
    return SimpleNamespace(
        sender_type=sender_type,
        in_reply_to_message_id=uuid4() if in_reply else None,
        metadata_json=metadata,
    )


@pytest.mark.parametrize(
    "message",
    [
        _message(in_reply=True),
        _message(in_reply_to_message_id=str(uuid4())),
        _message(handoff_ack=True),
        _message(handoff_continuation=True, handoff_id=str(uuid4())),
        _message(source="ai_followup"),
        _message(source="ai_followup", whatsapp_template={"name": "tia_ai_followup_ar"}),
        _message(v2_booking_proposal={"proposal_id": "p"}),
        _message(agent_run_id=str(uuid4())),
        _message(in_reply=True, source="whatsapp_interactive", interactive_action="proposal_confirm"),
        _message(in_reply=True, source="whatsapp_interactive", interactive_action="reschedule"),
    ],
)
def test_legacy_agent_output_is_refused_at_dispatch(message) -> None:
    assert agent_runtime.legacy_agent_dispatch_blocked(message) is True


@pytest.mark.parametrize(
    "message",
    [
        _message(sender_type="staff", in_reply=True),
        _message(sender_type="system", source="automation"),
        _message(source="automation", automation_rule_key="appointment_reminder"),
        _message(
            in_reply=True,
            source="whatsapp_interactive",
            interactive_action="attendance_confirm",
            agent_run_id=str(uuid4()),
        ),
    ],
)
def test_non_agent_messages_pass_the_dispatch_gate(message) -> None:
    assert agent_runtime.legacy_agent_dispatch_blocked(message) is False


def test_dispatch_gate_runs_before_provider_claim() -> None:
    source = (BACKEND / "app/services/channels.py").read_text(encoding="utf-8")
    claim = source.split("def claim_dispatches(", 1)[1]
    gate = claim.index("legacy_agent_dispatch_blocked(message, workspace_id=workspace.id)")
    append = claim.index("claimed.append(")
    assert gate < append


def test_v3_runtime_stamps_outbound_provenance_in_backend() -> None:
    from app.agent_v3.runtime import _outbound_message

    class FakeDb:
        message = None

        def add(self, message):
            self.message = message

        def flush(self):
            return None

    db = FakeDb()
    workspace = SimpleNamespace(id=uuid4())
    conversation = SimpleNamespace(id=uuid4())
    inbound = SimpleNamespace(id=uuid4())
    message = _outbound_message(
        db,
        workspace=workspace,
        conversation=conversation,
        inbound=inbound,
        now=datetime.now(UTC),
        content="grounded reply",
        metadata={"source": "agent_v3_test_sink"},
    )

    assert message is db.message
    assert message.metadata_json == {
        "source": "agent_v3_test_sink",
        "agent_runtime_version": "v3",
    }


def test_v3_dispatch_requires_backend_provenance_runtime_readiness_and_allowlist(monkeypatch) -> None:
    workspace_id = uuid4()
    reply = _message(in_reply=True, agent_runtime_version="v3")

    monkeypatch.setattr(settings, "agent_runtime_mode", "disabled")
    monkeypatch.setattr(settings, "agent_v3_live_ready", False)
    monkeypatch.setattr(settings, "agent_v3_clinics", (str(workspace_id),))
    assert agent_runtime.legacy_agent_dispatch_blocked(reply, workspace_id=workspace_id) is True

    monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
    monkeypatch.setattr(settings, "agent_v3_live_ready", False)
    assert agent_runtime.legacy_agent_dispatch_blocked(reply, workspace_id=workspace_id) is True

    monkeypatch.setattr(settings, "agent_v3_live_ready", True)
    monkeypatch.setattr(settings, "agent_v3_clinics", ())
    assert agent_runtime.legacy_agent_dispatch_blocked(reply, workspace_id=workspace_id) is True

    monkeypatch.setattr(settings, "agent_v3_clinics", (str(workspace_id),))
    assert agent_runtime.legacy_agent_dispatch_blocked(reply, workspace_id=workspace_id) is False

    untagged = _message(in_reply=True)
    assert agent_runtime.legacy_agent_dispatch_blocked(untagged, workspace_id=workspace_id) is True




# ------------------------------------------------------------- AI follow-ups


class _FollowupDb:
    def __init__(self, task, patient, workspace) -> None:
        self.task, self.patient, self.workspace = task, patient, workspace
        self.commits = 0

    def scalar(self, _statement):
        return self.task

    def get(self, model, _id):
        return self.patient if model.__name__ == "Patient" else self.workspace

    def commit(self) -> None:
        self.commits += 1


def test_due_ai_followup_becomes_staff_task_without_llm_or_send(monkeypatch) -> None:
    now = datetime.now(UTC)
    workspace_id = uuid4()
    task = CRMTask(
        id=uuid4(),
        workspace_id=workspace_id,
        patient_id=uuid4(),
        lead_id=None,
        task_type="follow_up",
        title="Check in",
        status="pending",
        execution_mode="ai",
        due_at=now - timedelta(minutes=1),
    )
    job = AutomationJob(
        id=uuid4(),
        workspace_id=workspace_id,
        crm_task_id=task.id,
        patient_id=task.patient_id,
        job_kind="crm_follow_up",
        status="processing",
        result_json={},
    )
    patient = SimpleNamespace(id=task.patient_id, status="active", whatsapp_opt_in=True)
    db = _FollowupDb(task, patient, SimpleNamespace(id=workspace_id))

    def forbidden(*_a, **_k):  # pragma: no cover - failure path
        raise AssertionError("AI follow-up reached routing or composition while disabled")

    monkeypatch.setattr(automations, "_resolve_followup_route", forbidden)

    result = automations._execute_crm_followup_job(db, workspace_id=workspace_id, job=job, now=now)

    assert result.reason == "agent_runtime_disabled"
    assert job.status == "skipped"
    assert job.result_json == {"reason": "agent_runtime_disabled", "fallback": "human_task"}
    assert task.execution_mode == "human"
    assert task.status == "pending"
    assert db.commits == 1


def test_disabled_channels_never_reach_v3(monkeypatch, handoff_calls):
    def unexpected(*args, **kwargs):
        pytest.fail("disabled channel reached V3")

    monkeypatch.setattr(agent_runtime, "run_v3_test_turn", unexpected)
    for source in ("meta_whatsapp", "channel"):
        result = agent_runtime.run_agent_for_existing_inbound(db=_RecordingDb(),source=source,**_turn())
        assert result.reply is None
    monkeypatch.setattr(agent_runtime.settings, "agent_runtime_mode", "v3")
    assert not agent_runtime.agent_runtime_enabled()
    assert agent_runtime.legacy_agent_dispatch_blocked(_message(in_reply=True))
