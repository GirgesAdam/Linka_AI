from __future__ import annotations

from uuid import uuid4

from app.core.config import settings
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.schemas.agent import AgentChatRequest, AgentChatResponse
from app.services.agent_runtime_common import (
    AgentRuntimeDisabledError,
    AgentRuntimeError,
    _uuid_from_metadata,
)


def _paused_response(conversation: Conversation, inbound: Message) -> AgentChatResponse:
    run_id = _uuid_from_metadata((inbound.metadata_json or {}).get("agent_run_id")) or uuid4()
    return AgentChatResponse(
        run_id=run_id,
        conversation_id=conversation.id,
        inbound_message_id=inbound.id,
        outbound_message_id=None,
        reply=None,
        handoff_required=False,
        agent_paused=True,
        model=None,
    )


def run_agent_chat(
    *,
    db,
    workspace: Workspace,
    payload: AgentChatRequest,
) -> AgentChatResponse:
    """Single HTTP entrypoint; V3 is the only runtime that may be selected."""
    if settings.agent_runtime_mode != "v3" or not settings.agent_v3_live_ready:
        raise AgentRuntimeDisabledError(
            "Customer agent is disabled until Agent V3 passes its acceptance gates."
        )
    from app.services.agent_v3.live_chat import (
        V3_RUNTIME_READY,
        run_agent_chat as run_v3_agent_chat,
    )

    if not V3_RUNTIME_READY:
        raise AgentRuntimeDisabledError(
            "Agent V3 is not ready for live execution. Keep AGENT_RUNTIME_MODE=disabled."
        )
    return run_v3_agent_chat(db=db, workspace=workspace, payload=payload)


def run_agent_for_existing_inbound(
    *,
    db,
    workspace: Workspace,
    patient: Patient,
    conversation: Conversation,
    inbound: Message,
    source: str = "channel_adapter",
) -> AgentChatResponse:
    """Persist-only behavior while disabled; no legacy agent or quick reply is invoked."""
    if inbound.workspace_id != workspace.id:
        raise AgentRuntimeError("Inbound message belongs to another workspace.")
    if inbound.conversation_id != conversation.id:
        raise AgentRuntimeError("Inbound message belongs to another conversation.")
    if conversation.patient_id != patient.id:
        raise AgentRuntimeError("Conversation belongs to another patient.")
    if inbound.sender_type != "patient" or inbound.direction != "inbound":
        raise AgentRuntimeError(
            "Only inbound patient messages can be processed by the customer agent."
        )
    if patient.status == "blocked":
        raise AgentRuntimeError("Blocked patients cannot use the automated customer agent.")

    if settings.agent_runtime_mode != "v3" or not settings.agent_v3_live_ready:
        return _paused_response(conversation, inbound)

    from app.services.agent_v3.live_chat import (
        V3_RUNTIME_READY,
        run_agent_for_existing_inbound as run_v3_for_existing_inbound,
    )

    if not V3_RUNTIME_READY:
        return _paused_response(conversation, inbound)

    return run_v3_for_existing_inbound(
        db=db,
        workspace=workspace,
        patient=patient,
        conversation=conversation,
        inbound=inbound,
        source=source,
    )
