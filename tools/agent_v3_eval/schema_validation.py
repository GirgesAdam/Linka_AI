"""Share the production contract validator with the evaluator."""

from app.agent_v3.tools.schema_validation import (
    CONTRACTS_PATH,
    REPOSITORY_ROOT,
    SchemaValidationError,
    load_contracts,
    validate_instance,
)

__all__ = [
    "CONTRACTS_PATH",
    "REPOSITORY_ROOT",
    "SchemaValidationError",
    "load_contracts",
    "validate_instance",
]
