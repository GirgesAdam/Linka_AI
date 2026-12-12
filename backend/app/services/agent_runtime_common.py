from __future__ import annotations

from uuid import UUID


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
