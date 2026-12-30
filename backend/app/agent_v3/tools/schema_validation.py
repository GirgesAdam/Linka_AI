from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
CONTRACTS_PATH = REPOSITORY_ROOT / "docs" / "agent-v3" / "V3_TOOL_CONTRACTS.json"

EXPECTED_TOOL_NAMES = frozenset(
    {
        "get_customer_context", "search_clinic_knowledge", "quote_services",
        "find_availability", "list_appointments", "get_package_status",
        "get_request_status", "plan_booking", "execute_proposal",
        "confirm_attendance", "create_support_request",
        "record_contact_preference", "handoff_to_reception",
    }
)


class SchemaValidationError(ValueError):
    """Raised when a value does not satisfy the supported strict JSON Schema subset."""


def load_contracts(path: Path = CONTRACTS_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    tools = payload.get("tools")
    if not isinstance(tools, list) or len(tools) != 13:
        raise SchemaValidationError("The V3 scope-reset contract must declare exactly 13 tools.")
    names = [item.get("name") for item in tools if isinstance(item, dict)]
    if len(names) != 13 or len(set(names)) != 13 or set(names) != EXPECTED_TOOL_NAMES:
        raise SchemaValidationError("The V3 contract must contain exactly the 13 owner-approved unique tool names.")
    return payload


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    raise SchemaValidationError(f"Unsupported JSON Schema type: {expected}")


def _allows_null(schema: dict[str, Any]) -> bool:
    kind = schema.get("type")
    return (
        kind == "null"
        or (isinstance(kind, list) and "null" in kind)
        or any(_allows_null(branch) for branch in schema.get("anyOf", []))
    )


def _decoded(value: Any, schema: dict[str, Any]) -> Any:
    """Read a value that arrived as JSON text where the schema does not accept that text.

    An object or a list may come as text, and a text may come in one more pair of quotes. A
    text that the schema accepts stays as it is, quotes included: it may be the customer's.
    """
    kind = schema.get("type")
    if not isinstance(value, str) or kind not in ("object", "array", "string"):
        return value
    if kind == "string" and _satisfies(value, schema):
        return value
    try:
        decoded = json.loads(value)
    except (ValueError, RecursionError):
        return value
    return decoded if _matches_type(decoded, kind) else value


def _satisfies(value: Any, schema: dict[str, Any]) -> bool:
    try:
        validate_instance(value, schema)
    except SchemaValidationError:
        return False
    return True


def normalize_arguments(value: Any, schema: dict[str, Any]) -> Any:
    """Repair the two forms a model gives a value that is otherwise right.

    An omitted property that may be null becomes null. A value written as JSON text is
    read. A property that needs a value stays missing, and a field that accepts the
    text keeps it. The caller still validates the whole result.
    """
    for branch in schema.get("anyOf", []):
        normalized = normalize_arguments(value, branch)
        if _satisfies(normalized, branch):
            return normalized
    value = _decoded(value, schema)
    if isinstance(value, dict):
        normalized = dict(value)
        for name, child in schema.get("properties", {}).items():
            if name in value:
                normalized[name] = normalize_arguments(value[name], child)
            elif _allows_null(child):
                normalized[name] = None
        return normalized
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return [normalize_arguments(item, schema["items"]) for item in value]
    return value


def validate_instance(value: Any, schema: dict[str, Any], path: str = "$") -> None:
    """Validate the deliberately small keyword subset used by V3_TOOL_CONTRACTS.json."""
    any_of = schema.get("anyOf")
    if any_of is not None:
        failures: list[str] = []
        for candidate in any_of:
            try:
                validate_instance(value, candidate, path)
                return
            except SchemaValidationError as exc:
                failures.append(str(exc))
        raise SchemaValidationError(f"{path}: no anyOf branch matched ({'; '.join(failures)})")

    expected_type = schema.get("type")
    if isinstance(expected_type, list):
        if not any(_matches_type(value, item) for item in expected_type):
            raise SchemaValidationError(f"{path}: expected one of {expected_type}")
    elif expected_type is not None and not _matches_type(value, expected_type):
        raise SchemaValidationError(f"{path}: expected {expected_type}")

    if "enum" in schema and value not in schema["enum"]:
        raise SchemaValidationError(f"{path}: value is not in enum {schema['enum']}")

    if isinstance(value, dict):
        # Every problem is named, since the model gets one try to correct them (BL-A27).
        problems: list[str] = []
        required = schema.get("required", [])
        missing = sorted(set(required) - set(value))
        if missing:
            problems.append(f"{path}: missing required properties {missing}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            unexpected = sorted(set(value) - set(properties))
            if unexpected:
                # The model reads this, so it names what is allowed and not the names that came.
                problems.append(f"{path}: only the properties {sorted(properties)} are allowed")
        for key, child in properties.items():
            if key in value:
                try:
                    validate_instance(value[key], child, f"{path}.{key}")
                except SchemaValidationError as exc:
                    problems.append(str(exc))
        if problems:
            raise SchemaValidationError("; ".join(problems))

    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise SchemaValidationError(f"{path}: fewer than {schema['minItems']} items")
        if len(value) > schema.get("maxItems", float("inf")):
            raise SchemaValidationError(f"{path}: more than {schema['maxItems']} items")
        item_schema = schema.get("items")
        if item_schema is not None:
            problems = []
            for index, item in enumerate(value):
                try:
                    validate_instance(item, item_schema, f"{path}[{index}]")
                except SchemaValidationError as exc:
                    problems.append(str(exc))
            if problems:
                raise SchemaValidationError("; ".join(problems))

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaValidationError(f"{path}: shorter than {schema['minLength']} characters")
        if len(value) > schema.get("maxLength", float("inf")):
            raise SchemaValidationError(f"{path}: longer than {schema['maxLength']} characters")
        pattern = schema.get("pattern")
        if pattern and re.fullmatch(pattern, value) is None:
            raise SchemaValidationError(f"{path}: value does not match the pattern {pattern}")
        value_format = schema.get("format")
        if value_format == "date":
            try:
                parsed = date.fromisoformat(value)
            except ValueError as exc:
                raise SchemaValidationError(f"{path}: date must use YYYY-MM-DD") from exc
            if parsed.isoformat() != value:
                raise SchemaValidationError(f"{path}: date must use YYYY-MM-DD")
        elif value_format == "date-time":
            try:
                parsed_datetime = datetime.fromisoformat(value)
            except ValueError as exc:
                raise SchemaValidationError(f"{path}: invalid ISO date-time") from exc
            if parsed_datetime.tzinfo is None or parsed_datetime.utcoffset() is None:
                raise SchemaValidationError(f"{path}: date-time must include an offset")
        elif value_format is not None:
            raise SchemaValidationError(f"{path}: unsupported format {value_format}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaValidationError(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaValidationError(f"{path}: above {schema['maximum']}")
