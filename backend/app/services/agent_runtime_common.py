from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.schemas.agent import AgentChatRequest, AgentChatResponse
from app.services.conversation_ownership import OWNER_HUMAN, return_to_ai


class AgentRuntimeError(ValueError):
    """A customer-agent request violates a runtime/domain precondition."""


class AgentRuntimeDisabledError(RuntimeError):
    """No approved customer-agent runtime is currently available."""


def _uuid_from_metadata(value: object) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _workspace_clock(workspace: Workspace) -> tuple[str, datetime]:
    timezone_name = (workspace.timezone or "Africa/Cairo").strip()
    try:
        tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        timezone_name = "Africa/Cairo"
        tz = ZoneInfo(timezone_name)
    return timezone_name, datetime.now(tz)


def _get_or_create_conversation(
    db: Session,
    *,
    workspace: Workspace,
    patient: Patient,
    payload: AgentChatRequest,
    now: datetime,
) -> Conversation:
    if payload.conversation_id is not None:
        conversation = db.scalar(
            select(Conversation)
            .where(
                Conversation.workspace_id == workspace.id,
                Conversation.id == payload.conversation_id,
                Conversation.patient_id == patient.id,
            )
            .with_for_update()
        )
        if conversation is None:
            raise AgentRuntimeError("Conversation not found for this patient.")
        if conversation.status == "closed":
            return_to_ai(conversation, now=datetime.now(UTC))
        return conversation

    conversation = Conversation(
        workspace_id=workspace.id,
        patient_id=patient.id,
        channel=payload.channel,
        status="open",
        owner_type="ai",
        unread_count=0,
        ownership_changed_at=now,
        started_at=now,
        last_message_at=now,
    )
    db.add(conversation)
    db.flush()
    return conversation


def _history_from_db(
    db: Session,
    conversation: Conversation,
    limit: int | None = None,
) -> list[BaseMessage]:
    limit = limit or settings.agent_history_messages
    rows = list(
        db.scalars(
            select(Message)
            .where(
                Message.workspace_id == conversation.workspace_id,
                Message.conversation_id == conversation.id,
                Message.content.is_not(None),
                Message.sender_type.in_(("patient", "ai", "staff")),
            )
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
    )
    rows.reverse()
    history: list[BaseMessage] = []
    for row in rows:
        if not row.content:
            continue
        if row.sender_type == "patient":
            history.append(HumanMessage(content=row.content))
        else:
            history.append(AIMessage(content=row.content))
    return history


def _existing_agent_response_for_inbound(
    db: Session,
    *,
    conversation: Conversation,
    inbound: Message,
    run_id: UUID,
) -> AgentChatResponse | None:
    """Recover an already-committed correlated reply without replaying its writes."""
    outbound = db.scalar(
        select(Message).where(
            Message.workspace_id == conversation.workspace_id,
            Message.conversation_id == conversation.id,
            Message.in_reply_to_message_id == inbound.id,
            Message.sender_type == "ai",
            Message.direction == "outbound",
        )
    )
    if outbound is None:
        return None
    metadata = outbound.metadata_json or {}
    return AgentChatResponse(
        run_id=_uuid_from_metadata(metadata.get("agent_run_id")) or run_id,
        conversation_id=conversation.id,
        inbound_message_id=inbound.id,
        outbound_message_id=outbound.id,
        reply=outbound.content,
        handoff_required=conversation.owner_type == OWNER_HUMAN,
        agent_paused=False,
        model=metadata.get("model"),
    )
