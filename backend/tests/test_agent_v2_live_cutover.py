from __future__ import annotations

import pytest

from app.core.config import Settings
from app.services.agent_chat import (
    run_agent_chat as run_agent_chat_v1,
    run_agent_for_existing_inbound as run_agent_for_existing_inbound_v1,
)
from app.services.agent_runtime_common import AgentRuntimeDisabledError
from app.services.agent_v2 import live_chat


def test_customer_agent_runtime_defaults_to_disabled() -> None:
    assert Settings.model_fields["agent_runtime_mode"].default == "disabled"


def test_v1_public_entrypoints_are_retired() -> None:
    with pytest.raises(AgentRuntimeDisabledError, match="Agent V1 has been retired"):
        run_agent_chat_v1(db=object(), workspace=object(), payload=object())
    with pytest.raises(AgentRuntimeDisabledError, match="Agent V1 has been retired"):
        run_agent_for_existing_inbound_v1(
            db=object(),
            workspace=object(),
            patient=object(),
            conversation=object(),
            inbound=object(),
        )


def test_v2_public_entrypoints_are_retired_without_v1_fallback() -> None:
    with pytest.raises(AgentRuntimeDisabledError, match="Agent V2 is retired"):
        live_chat.run_agent_chat(db=object(), workspace=object(), payload=object())
    with pytest.raises(AgentRuntimeDisabledError, match="Agent V2 is retired"):
        live_chat.run_agent_for_existing_inbound(
            db=object(),
            workspace=object(),
            patient=object(),
            conversation=object(),
            inbound=object(),
        )
