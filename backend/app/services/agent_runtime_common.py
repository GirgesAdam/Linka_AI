"""Runtime-neutral primitives shared by the customer-agent facade.

Nothing here belongs to a specific agent generation. V3 and the frozen V2
reference may both import these names; neither V1 nor V2 orchestration lives here.
"""

from __future__ import annotations

from uuid import UUID


class AgentChatError(ValueError):
    """A customer-agent request violates a runtime or domain precondition."""


class AgentRuntimeDisabledError(RuntimeError):
    """No approved customer-agent runtime is available for this request."""


def uuid_from_metadata(value: object) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None
