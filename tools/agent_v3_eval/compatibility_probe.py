from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_BASE_URL = "https://api.meta.ai/v1"
DEFAULT_MODEL = "muse-ember-1.1"

class ProbeError(RuntimeError):
    pass


def extract_output_text(response: dict[str, Any]) -> str:
    chunks: list[str] = []
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                text = content.get("text")
                if isinstance(text, str):
                    chunks.append(text)
    return "\n".join(chunks).strip()


def extract_function_calls(response: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in response.get("output", []) if item.get("type") == "function_call"]


def extract_usage(response: dict[str, Any]) -> dict[str, int]:
    usage = response.get("usage") or {}
    input_details = usage.get("input_tokens_details") or {}
    output_details = usage.get("output_tokens_details") or {}
    return {
        "input_tokens": int(usage.get("input_tokens") or 0),
        "cached_input_tokens": int(input_details.get("cached_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "reasoning_tokens": int(output_details.get("reasoning_tokens") or 0),
        "total_tokens": int(usage.get("total_tokens") or 0),
    }


def estimate_standard_cost(
    usage: dict[str, int],
    input_price: float,
    cached_input_price: float,
    output_price: float,
) -> float:
    input_tokens = usage["input_tokens"]
    cached_tokens = min(input_tokens, usage["cached_input_tokens"])
    uncached_tokens = max(0, input_tokens - cached_tokens)
    return (
        uncached_tokens * input_price
        + cached_tokens * cached_input_price
        + usage["output_tokens"] * output_price
    ) / 1_000_000


def _redact_secret(value: str, api_key: str) -> str:
    return value.replace(api_key, "[REDACTED]") if api_key else value


def _safe_error_message(raw: bytes, api_key: str) -> str:
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        error = payload.get("error") or payload
        message = error.get("message") or error.get("code") or "Provider request failed"
    except (json.JSONDecodeError, AttributeError, TypeError):
        message = "Provider returned a non-JSON error response"
    return _redact_secret(str(message), api_key)[:500]


def post_response(
    payload: dict[str, Any],
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    timeout_seconds: int = 90,
) -> tuple[dict[str, Any], float, str | None]:
    url = f"{base_url.rstrip('/')}/responses"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    started = time.monotonic()
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read()
            elapsed_ms = (time.monotonic() - started) * 1000
            request_id = response.headers.get("x-request-id") or response.headers.get("request-id")
    except HTTPError as exc:
        message = _safe_error_message(exc.read(), api_key)
        raise ProbeError(f"HTTP {exc.code}: {message}") from None
    except URLError as exc:
        raise ProbeError(f"Network error: {exc.reason}") from None
    except TimeoutError:
        raise ProbeError(f"Request timed out after {timeout_seconds}s") from None

    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProbeError("Provider returned a non-JSON success response") from None
    if not isinstance(result, dict):
        raise ProbeError("Provider response was not a JSON object")
    if result.get("status") == "failed" or result.get("error"):
        error = result.get("error") or {}
        raise ProbeError(str(error.get("message") or "Provider response failed"))
    return result, elapsed_ms, request_id


def _base_payload(input_value: Any) -> dict[str, Any]:
    return {
        "model": os.getenv("MUSE_MODEL", DEFAULT_MODEL),
        "input": input_value,
        "reasoning": {"effort": os.getenv("MUSE_REASONING_EFFORT", "low")},
        "max_output_tokens": 512,
        "store": False,
        "include": ["reasoning.encrypted_content"],
    }


def _assert_model(response: dict[str, Any]) -> None:
    expected_model = os.getenv("MUSE_MODEL", DEFAULT_MODEL)
    returned_model = response.get("model")
    if returned_model != expected_model:
        raise ProbeError(
            f"Unexpected model identity: expected {expected_model!r}, got {returned_model!r}"
        )


def _record(
    name: str,
    response: dict[str, Any],
    elapsed_ms: float,
    request_id: str | None,
) -> dict[str, Any]:
    return {
        "name": name,
        "status": "passed",
        "model": response.get("model"),
        "response_id": response.get("id"),
        "request_id": request_id,
        "latency_ms": round(elapsed_ms, 2),
        "usage": extract_usage(response),
    }


def build_stateless_replay_input(
    user_text: str,
    response_output: list[dict[str, Any]],
    call_id: str,
    tool_output: dict[str, Any],
) -> list[dict[str, Any]]:
    replay_items: list[dict[str, Any]] = [
        {"role": "user", "content": [{"type": "input_text", "text": user_text}]}
    ]
    for item in response_output:
        item_type = item.get("type")
        if item_type == "reasoning":
            encrypted_content = item.get("encrypted_content")
            if not encrypted_content:
                continue
            reasoning_item: dict[str, Any] = {
                "type": "reasoning",
                "summary": item.get("summary") or [],
                "encrypted_content": encrypted_content,
            }
            if item.get("id"):
                reasoning_item["id"] = item["id"]
            replay_items.append(reasoning_item)
        elif item_type == "function_call":
            replay_items.append({
                "type": "function_call",
                "call_id": item.get("call_id"),
                "name": item.get("name"),
                "arguments": item.get("arguments"),
            })
    replay_items.append({
        "type": "function_call_output",
        "call_id": call_id,
        "output": json.dumps(tool_output, ensure_ascii=False),
    })
    return replay_items


def run_probe(output_path: Path) -> dict[str, Any]:
    api_key = os.getenv("META_MODEL_API_KEY", "").strip()
    if not api_key:
        raise ProbeError("META_MODEL_API_KEY is not available to this workflow.")

    base_url = os.getenv("MUSE_API_BASE_URL", DEFAULT_BASE_URL)
    price_values = [
        os.getenv("MUSE_INPUT_USD_PER_MILLION", "").strip(),
        os.getenv("MUSE_CACHED_INPUT_USD_PER_MILLION", "").strip(),
        os.getenv("MUSE_OUTPUT_USD_PER_MILLION", "").strip(),
    ]
    pricing_configured = all(price_values)
    if any(price_values) and not pricing_configured:
        raise ProbeError("All three Muse pricing rates must be configured together.")
    if pricing_configured:
        try:
            input_price, cached_price, output_price = (float(value) for value in price_values)
        except ValueError:
            raise ProbeError("Muse pricing environment variables must be numeric.") from None
        if min(input_price, cached_price, output_price) < 0:
            raise ProbeError("Muse pricing rates cannot be negative.")
    else:
        input_price = cached_price = output_price = None

    report: dict[str, Any] = {
        "schema_version": 1,
        "run_id": os.getenv("GITHUB_RUN_ID", "local"),
        "run_attempt": os.getenv("GITHUB_RUN_ATTEMPT", "1"),
        "commit_sha": os.getenv("GITHUB_SHA", "local"),
        "started_at": datetime.now(UTC).isoformat(),
        "provider": "Meta Model API",
        "endpoint": f"{base_url.rstrip('/')}/responses",
        "model": os.getenv("MUSE_MODEL", DEFAULT_MODEL),
        "data_scope": "synthetic fixtures only",
        "server_side_storage": False,
        "checks": [],
        "result": "failed",
    }
    totals = {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "total_tokens": 0,
    }

    def execute_check(name: str, payload: dict[str, Any]) -> dict[str, Any]:
        response, latency_ms, request_id = post_response(payload, api_key, base_url)
        _assert_model(response)
        record = _record(name, response, latency_ms, request_id)
        report["checks"].append(record)
        for key, value in record["usage"].items():
            totals[key] += value
        return response

    try:
        basic_payload = _base_payload(
            "Reply with exactly this token and nothing else: LINKA_MUSE_COMPATIBILITY_OK"
        )
        basic = execute_check("responses_api_text", basic_payload)
        if "LINKA_MUSE_COMPATIBILITY_OK" not in extract_output_text(basic):
            raise ProbeError("Basic Responses API call returned no expected text marker.")

        schema = {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": ["booking", "reschedule", "cancel"]},
                "service_name": {"type": "string"},
                "needs_clarification": {"type": "boolean"},
            },
            "required": ["intent", "service_name", "needs_clarification"],
            "additionalProperties": False,
        }
        structured_payload = _base_payload(
            "A customer writes in Egyptian Arabic: عايزة احجز ليزر إزالة شعر. "
            "Classify the intent as booking, set service_name to laser hair removal, "
            "and set needs_clarification to false. Return only the requested schema."
        )
        structured_payload["text"] = {
            "format": {
                "type": "json_schema",
                "name": "linka_intent_probe",
                "strict": True,
                "schema": schema,
            }
        }
        structured = execute_check("strict_structured_output", structured_payload)
        try:
            structured_value = json.loads(extract_output_text(structured))
        except json.JSONDecodeError:
            raise ProbeError("Strict structured-output response was not valid JSON.") from None
        if not isinstance(structured_value, dict) or (
            structured_value.get("intent") != "booking"
            or not isinstance(structured_value.get("service_name"), str)
            or not isinstance(structured_value.get("needs_clarification"), bool)
            or set(structured_value) != set(schema["required"])
        ):
            raise ProbeError("Structured-output response did not satisfy the expected contract.")

        tool_name = "lookup_demo_service_price"
        tool_schema = {
            "type": "object",
            "properties": {"service_name": {"type": "string"}},
            "required": ["service_name"],
            "additionalProperties": False,
        }
        tool_prompt = (
            "Use the lookup_demo_service_price tool exactly once to look up "
            "the price of laser hair removal. Do not guess or answer before using the tool. "
            "Pass service_name as 'laser hair removal'."
        )
        tool_definition = {
            "type": "function",
            "name": tool_name,
            "description": "Looks up a price in a synthetic test fixture. Does not access any real system.",
            "parameters": tool_schema,
            "strict": True,
        }
        tool_payload = _base_payload(tool_prompt)
        tool_payload.update({
            "tools": [tool_definition],
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        })
        tool_response = execute_check("strict_function_tool_call", tool_payload)
        calls = extract_function_calls(tool_response)
        if len(calls) != 1 or calls[0].get("name") != tool_name:
            raise ProbeError("Muse did not return exactly one call to the expected function tool.")
        call = calls[0]
        try:
            arguments = json.loads(call.get("arguments") or "{}")
        except json.JSONDecodeError:
            raise ProbeError("Function tool arguments were not valid JSON.") from None
        if not isinstance(arguments, dict) or (
            set(arguments) != {"service_name"}
            or not isinstance(arguments["service_name"], str)
            or arguments["service_name"].strip().casefold() != "laser hair removal"
        ):
            raise ProbeError("Function tool arguments did not satisfy the expected contract.")
        call_id = call.get("call_id")
        if not isinstance(call_id, str) or not call_id:
            raise ProbeError("Function tool call did not include a valid call_id.")

        reasoning_items = [
            item for item in tool_response.get("output", [])
            if item.get("type") == "reasoning" and item.get("encrypted_content")
        ]
        if not reasoning_items:
            raise ProbeError("No encrypted reasoning item was returned for stateless replay.")

        fixture_result = {
            "service_name": "laser hair removal",
            "price": 2500,
            "currency": "EGP",
            "source": "synthetic_fixture",
        }
        replay_input = build_stateless_replay_input(
            tool_prompt,
            tool_response.get("output", []),
            call_id,
            fixture_result,
        )
        followup_payload = _base_payload(replay_input)
        followup_payload.update({
            "tools": [tool_definition],
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        })
        followup = execute_check("stateless_tool_result_replay", followup_payload)
        final_text = extract_output_text(followup)
        normalized = final_text.replace(",", "").replace("٬", "").replace("٫", ".")
        if not final_text or "2500" not in normalized:
            raise ProbeError("Final response did not correctly use the synthetic tool result.")

        report["result"] = "passed"
    except ProbeError as exc:
        report["error"] = _redact_secret(str(exc), api_key)
    except (ValueError, TypeError, KeyError) as exc:
        report["error"] = f"Invalid provider response or configuration: {type(exc).__name__}"
    except Exception as exc:  # noqa: BLE001 - never expose an unexpected exception payload in the report
        report["error"] = f"Unexpected probe error: {type(exc).__name__}"

    report["completed_at"] = datetime.now(UTC).isoformat()
    report["totals"] = totals
    report["estimated_standard_list_cost_usd"] = (
        round(estimate_standard_cost(totals, input_price, cached_price, output_price), 8)
        if pricing_configured
        else None
    )
    report["pricing"] = {
        "status": "configured" if pricing_configured else "unconfirmed",
        "input_usd_per_million": input_price,
        "cached_input_usd_per_million": cached_price,
        "output_usd_per_million": output_price,
        "source": os.getenv("MUSE_PRICING_SOURCE") if pricing_configured else None,
        "note": (
            "Cost estimate uses explicitly supplied rates; verify them against the Meta account before relying on the estimate."
            if pricing_configured
            else "Muse pricing is not yet confirmed. Token usage is recorded, but no cost estimate is produced."
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a synthetic-only Muse Ember 1.1 API compatibility probe."
    )
    parser.add_argument("--output", default="artifacts/muse_compatibility_report.json")
    args = parser.parse_args()
    try:
        report = run_probe(Path(args.output))
    except ProbeError as exc:
        print(f"COMPATIBILITY PROBE BLOCKED: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "result": report["result"],
        "model": report["model"],
        "checks": [
            {"name": item["name"], "status": item["status"], "latency_ms": item["latency_ms"]}
            for item in report["checks"]
        ],
        "totals": report["totals"],
        "estimated_standard_list_cost_usd": report["estimated_standard_list_cost_usd"],
        "report": args.output,
        "error": report.get("error"),
    }, ensure_ascii=False, indent=2))
    return 0 if report["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
