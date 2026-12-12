from __future__ import annotations

from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.schemas.agent import AgentChatRequest, AgentChatResponse
from app.services.agent_runtime_common import AgentRuntimeDisabledError

# Set to True only when the complete V3 runtime and acceptance suite are implemented.
V3_RUNTIME_READY = False


def run_agent_chat(
    *,
    db,
    workspace: Workspace,
    payload: AgentChatRequest,
) -> AgentChatResponse:
    raise AgentRuntimeDisabledError(
        "Agent V3 is not ready for live execution. Keep AGENT_RUNTIME_MODE=disabled."
    )


def run_agent_for_existing_inbound(
    *,
    db,
    workspace: Workspace,
    patient: Patient,
    conversation: Conversation,
    inbound: Message,
    source: str = "channel_adapter",
) -> AgentChatResponse:
    raise AgentRuntimeDisabledError(
        "Agent V3 is not ready for live execution. Keep AGENT_RUNTIME_MODE=disabled."
    )
