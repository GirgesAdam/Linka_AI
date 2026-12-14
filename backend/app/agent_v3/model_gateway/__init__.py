import json
import os
import sys
from dataclasses import dataclass
from typing import Protocol

from app.agent_v3.tasks import Update
from app.core.config import settings

PROMPT_VERSION = "w2.1-fake-only"
INSTRUCTIONS = "Answer Arabizi in Egyptian Arabic using Arabic script unless the customer explicitly asks for English. Use only current-turn tool evidence. Never type digits, dates, clock values or currency in free text; express factual values as typed claims with backend placeholders. When find_availability returns multiple compatible devices, use {{device_options}} from a device_options claim; never type device prices yourself. Include {{proposal}} only with the current plan_booking proposal_ref. Claim booking_confirmed only from a successful execute_proposal result. Never claim a booking before execution."


@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict


@dataclass(frozen=True)
class Claim:
    kind: str
    source: int
    placeholder: str


@dataclass(frozen=True)
class Reply:
    text: str
    claims: tuple[Claim, ...] = ()
    update: Update | None = None
    proposal_ref: str | None = None


class Gateway(Protocol):
    name: str

    def step(self, context: dict, results: list) -> Call | Reply: ...


class FakeModel:
    name = "fake"

    def __init__(self, *script):
        self.script = iter(script)
        self.contexts = []

    def step(self, context, results):
        self.contexts.append(context)
        item = next(self.script)
        return item(context, results) if callable(item) else item


class MuseGateway:
    name = "muse-ember-1.1"

    def step(self, context, results):
        if (
            os.getenv("CI")
            or os.getenv("GITHUB_ACTIONS")
            or "pytest" in sys.modules
            or settings.environment in {"test", "production"}
            or os.getenv("LINKA_MUSE_OPT_IN") != "1"
        ):
            raise RuntimeError("Muse is disabled")
        import httpx

        from app.agent_v3.tools.schema_validation import load_contracts

        tools = [
            dict(
                type="function",
                name=t["name"],
                description=t["description"],
                parameters=t["input_schema"],
                strict=True,
            )
            for t in load_contracts()["tools"]
        ]
        response = httpx.post(
            "https://api.meta.ai/v1/responses",
            timeout=15,
            headers={"Authorization": "Bearer " + os.environ["META_API_KEY"]},
            json=dict(
                model=self.name,
                instructions=INSTRUCTIONS,
                input=json.dumps([context, results]),
                tools=tools,
                parallel_tool_calls=False,
            ),
        )
        response.raise_for_status()
        for item in response.json()["output"]:
            if item["type"] == "function_call":
                return Call(item["name"], json.loads(item["arguments"]))
            if item["type"] == "message":
                return Reply(item["content"][0]["text"])
        raise ValueError("No model action")
