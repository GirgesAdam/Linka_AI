"""The single customer-agent entrypoint for every live path.

Every inbound customer turn (WhatsApp transport, generic channel processing) and
the dashboard HTTP agent route call this module and nothing else. Until Agent V3
passes its acceptance gates and the owner approves cutover, the only live runtime
mode is ``disabled``: inbound messages are stored and handed to reception, no AI
reply is created, and there is no fallback to V1, V2 or any other legacy agent.
"""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.schemas.agent import AgentChatRequest, AgentChatResponse
from app.services.agent_runtime_common import (
    AgentChatError,
    AgentRuntimeDisabledError,
    uuid_from_metadata,
)
from app.services.conversation_ownership import OWNER_AI
from app.services.handoffs import create_handoff

RUNTIME_DISABLED = "disabled"
RUNTIME_DISABLED_HANDOFF_REASON = "الرد الآلي متوقف حاليًا، والرسالة تحتاج رد من الريسبشن."
DISABLED_DETAIL = "The customer agent is disabled until Agent V3 passes its acceptance gates."


def agent_runtime_enabled() -> bool:
    """Whether any customer-agent runtime may create conversational AI replies."""
    return False  # W1 never enables live replies or legacy dispatch.


def _v3_serves(workspace_id: UUID | str | None) -> bool:
    return (
        settings.agent_runtime_mode == "v3"
        and workspace_id is not None
        and str(workspace_id) in settings.agent_v3_clinics
    )


def agent_answers(workspace_id: UUID | str) -> bool:
    """Whether a customer of this clinic gets an answer from the Agent. False everywhere today."""
    return agent_runtime_enabled() and _v3_serves(workspace_id)


def run_agent_chat(
    *,
    db: Session,
    workspace: Workspace,
    payload: AgentChatRequest,
) -> AgentChatResponse:
    """HTTP agent turn. Refused while disabled; nothing is written."""
    del db, workspace, payload
    raise AgentRuntimeDisabledError(DISABLED_DETAIL)


def run_agent_for_existing_inbound(
    *,
    db: Session,
    workspace: Workspace,
    patient: Patient,
    conversation: Conversation,
    inbound: Message,
    source: str = "channel_adapter",
) -> AgentChatResponse:
    """Channel inbound turn.

    While the runtime is disabled no AI reply is produced. An AI-owned conversation
    is handed to reception through the existing handoff queue so staff see it in the
    Team Inbox; no message is sent to the customer. A conversation that staff
    already own is left as it is.
    """
    if inbound.workspace_id != workspace.id:
        raise AgentChatError("Inbound message belongs to another workspace.")
    if inbound.conversation_id != conversation.id:
        raise AgentChatError("Inbound message belongs to another conversation.")
    if conversation.patient_id != patient.id:
        raise AgentChatError("Conversation belongs to another patient.")
    if inbound.sender_type != "patient" or inbound.direction != "inbound":
        raise AgentChatError("Only inbound patient messages can be processed by the customer agent.")

    metadata = dict(inbound.metadata_json or {})
    run_id = uuid_from_metadata(metadata.get("agent_run_id")) or uuid4()
    metadata["agent_run_id"] = str(run_id)
    metadata["agent_runtime"] = {"mode": settings.agent_runtime_mode, "source": source}
    inbound.metadata_json = metadata

    handoff_required = False
    if not agent_runtime_enabled():
        if conversation.owner_type == OWNER_AI:
            # source="ai" lets an already in-flight provider send finish instead of
            # failing the inbound event; queued legacy AI replies are cancelled.
            create_handoff(
                db,
                workspace_id=workspace.id,
                conversation=conversation,
                patient=patient,
                reason=RUNTIME_DISABLED_HANDOFF_REASON,
                category="other",
                priority="normal",
                source="ai",
                handoff_context={
                    "latest_customer_message": (inbound.content or "")[:1000],
                    "agent_runtime": "disabled",
                },
                commit=False,
            )
        handoff_required = True
    db.commit()

    return AgentChatResponse(
        run_id=run_id,
        conversation_id=conversation.id,
        inbound_message_id=inbound.id,
        outbound_message_id=None,
        reply=None,
        handoff_required=handoff_required,
        agent_paused=True,
        model=None,
    )


# Deterministic, non-agent replies that stay live while the agent is disabled.
# Attendance confirmation (OD-01) is a domain operation triggered by a structured
# Meta button; it is window-enforced and never routed through an LLM.
_DETERMINISTIC_INTERACTIVE_ACTIONS = frozenset({"attendance_confirm"})


def is_deterministic_interactive_reply(message: Message) -> bool:
    metadata = message.metadata_json or {}
    return (
        metadata.get("source") == "whatsapp_interactive"
        and metadata.get("interactive_action") in _DETERMINISTIC_INTERACTIVE_ACTIONS
    )


def legacy_agent_dispatch_blocked(
    message: Message,
    *,
    workspace_id: UUID | str | None = None,
) -> bool:
    """Block legacy customer-agent outbounds at dispatch in every runtime mode.

    A queued V1/V2 reply remains legacy even if the runtime is later switched to
    V3. The only conversational AI outbound admitted here must carry a backend-
    written V3 provenance marker, with V3 explicitly enabled and the workspace
    present in the V3 allow-list. Staff, deterministic automation templates and
    the attendance-confirmation quick reply remain outside this agent gate.
    """
    if message.sender_type != "ai":
        return False
    if is_deterministic_interactive_reply(message):
        return False

    metadata = message.metadata_json or {}
    is_customer_agent_output = bool(
        getattr(message, "in_reply_to_message_id", None) is not None
        or metadata.get("in_reply_to_message_id")
        or metadata.get("handoff_ack") is True
        or metadata.get("handoff_continuation") is True
        or metadata.get("source") == "ai_followup"
        or metadata.get("v2_booking_proposal") is not None
        or metadata.get("agent_run_id")
    )
    if not is_customer_agent_output:
        return False

    has_v3_provenance = metadata.get("agent_runtime_version") == "v3"
    return not (has_v3_provenance and _v3_serves(workspace_id))


def run_v3_test_turn(db, *, workspace_id, **turn):
    """Opt-in W1 test facade. Real channels retain the reception path."""
    if (
        settings.agent_runtime_mode != "v3"
        or settings.environment != "test"
        or str(workspace_id) not in settings.agent_v3_clinics
    ):
        return "disabled"
    url = db.get_bind().engine.url
    if url.database != "linka_w1_test" or url.host not in ("localhost", "127.0.0.1") or url.query:
        raise RuntimeError("Expected isolated W1 database")
    from app.agent_v3.runtime import run_turn

    return run_turn(db, workspace_id=workspace_id, **turn)
