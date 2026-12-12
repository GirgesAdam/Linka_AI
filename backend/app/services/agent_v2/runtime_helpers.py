from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.workspace import Workspace


def _workspace_clock(workspace: Workspace) -> tuple[str, datetime]:
    timezone_name = (workspace.timezone or "Africa/Cairo").strip()
    try:
        tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        timezone_name = "Africa/Cairo"
        tz = ZoneInfo(timezone_name)
    return timezone_name, datetime.now(tz)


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
