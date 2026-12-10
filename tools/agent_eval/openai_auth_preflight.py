"""Credential/model preflight for the isolated S11 production-demo evaluator.

This performs one minimal, non-persistent Responses API call. It never prints the
API key or authorization header; only a sanitized provider error is emitted.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings
from openai import APIStatusError, OpenAI


def main() -> int:
    if not settings.openai_api_key:
        print("OPENAI_AUTH_PREFLIGHT=FAIL reason=OPENAI_API_KEY_MISSING", flush=True)
        return 20

    client = OpenAI(
        api_key=settings.openai_api_key,
        max_retries=0,
        timeout=20,
    )
    try:
        client.responses.create(
            model=settings.openai_model,
            input="Reply OK.",
            max_output_tokens=16,
            store=False,
        )
    except APIStatusError as exc:
        body = exc.body if isinstance(exc.body, dict) else {}
        error = body.get("error", {}) if isinstance(body, dict) else {}
        if not isinstance(error, dict):
            error = {}
        raw_detail = str(
            getattr(exc.response, "text", "")
            or error.get("message", "")
            or exc.body
            or ""
        )
        raw_detail = re.sub(r"sk-[^\s,;\"']+", "[REDACTED]", raw_detail)
        raw_detail = re.sub(
            r"(?i)(api[_-]?key|authorization)\s*[=:]\s*[^\s,;]+",
            r"\1=[REDACTED]",
            raw_detail,
        )
        raw_detail = re.sub(
            r"(?i)bearer\s+[^\s,;]+",
            "Bearer [REDACTED]",
            raw_detail,
        )
        request_id = getattr(exc.response, "headers", {}).get("x-request-id")
        print(
            "OPENAI_AUTH_PREFLIGHT=FAIL "
            f"status={exc.status_code} "
            f"body_type={type(exc.body).__name__} "
            f"code={error.get('code')} "
            f"type={error.get('type')} "
            f"request_id={request_id} "
            f"detail={raw_detail[:700]}",
            flush=True,
        )
        return 20
    except Exception as exc:  # noqa: BLE001
        print(
            f"OPENAI_AUTH_PREFLIGHT=ERROR type={type(exc).__name__}",
            flush=True,
        )
        return 21

    print(
        f"OPENAI_AUTH_PREFLIGHT=PASS model={settings.openai_model}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
