"""Run a pilot manifest through the real Agent V3 runtime: the 24-case matrix or the customer scenarios.

The default command checks the manifest and makes no network call. The offline
suite (test_pilot_replay.py) runs every case with FakeModel. A live run needs
--live, the protected GitHub workflow, approved contracts, an authorized
manifest, a decision about the voice cases, an explicit spend ceiling and the
disposable local database. None of those is granted by this file.
The contract and the manifests carry the owner approvals recorded in DECISION_LOG.md.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app.agent_v3 import runtime
from app.agent_v3.model_gateway import (
    API_KEY_NAME,
    MODEL_ID,
    PROVIDER_ROUTING,
    SUPPORTED_TOOL_NAMES,
    GatewayError,
    OpenRouterGateway,
    Reply,
    current_prompt,
)
from app.agent_v3.records import Run
from app.agent_v3.reply import TestSink, TrustedConfirmation
from app.agent_v3.tools.schema_validation import load_contracts
from app.core.config import settings
from app.models.message import Message
from app.models.workspace import Workspace
from app.services.agent_runtime import run_v3_test_turn
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from tools.agent_v3_eval import live_relay
from tools.agent_v3_eval.architecture_quality import PILOT_REVIEW_FIELDS
from tools.agent_v3_eval.clinic_story import STAGE_SCOPES, load_story
from tools.agent_v3_eval.graders import grade_tool_arguments
from tools.agent_v3_eval.integrated import live_customers, persist_inbound, three_months
from tools.agent_v3_eval.integrated import pilot_fixtures as fixtures
from tools.agent_v3_eval.integrated.spend_guard import SpendGuard, SpendGuardError
from tools.agent_v3_eval.pilot_grading import compare_proposal, grade_case, summarize
from tools.agent_v3_eval.pilot_manifest import (
    EXECUTE,
    LIVE_CUSTOMERS_2_PATH,
    LIVE_CUSTOMERS_3_PATH,
    LIVE_CUSTOMERS_4_PATH,
    LIVE_CUSTOMERS_5_PATH,
    LIVE_CUSTOMERS_6_PATH,
    LIVE_CUSTOMERS_7_PATH,
    LIVE_CUSTOMERS_8_PATH,
    LIVE_CUSTOMERS_9_PATH,
    LIVE_CUSTOMERS_10_PATH,
    LIVE_CUSTOMERS_11_PATH,
    LIVE_CUSTOMERS_12_PATH,
    LIVE_CUSTOMERS_PATH,
    MANIFEST_PATH,
    SCENARIOS_2_PATH,
    SCENARIOS_3_PATH,
    SCENARIOS_PATH,
    VOICE_POLICIES,
    booking_date,
    load_live_customers,
    load_manifest,
    render_message,
    select_cases,
    validate_live_customers,
    validate_manifest,
)

REPORT_VERSION = "wp4-scope-reset-pilot-report-v1.0"
REPORT_PATH = Path(os.getenv("PILOT_REPORT_PATH", "artifacts/agent_v3_integrated_pilot.json"))
WORKSPACE_SLUG = "w1-a"
# The owner picks one in the workflow. A new setup starts with two conversations.
SCOPES = {
    "first_two": MANIFEST_PATH,
    "all_text": MANIFEST_PATH,
    "customer_scenarios": SCENARIOS_PATH,
    "customer_scenarios_2": SCENARIOS_2_PATH,
    "customer_scenarios_3": SCENARIOS_3_PATH,
    "customer_scenarios_3_and_repeats": SCENARIOS_3_PATH,
}
# Played before, and played again beside a newer set because a fix has changed what they measure.
REPEATS = {
    "customer_scenarios_3_and_repeats": (SCENARIOS_2_PATH, ("S09", "S10", "S11", "S16")),
    "live_customers_2_and_repeats": (LIVE_CUSTOMERS_PATH, ("L01", "L04", "L06", "L07", "L08", "L10", "L11")),
}
# Claude plays these customers live. The run has several lanes, each with its own database.
LIVE_SCOPES = {
    "live_customers": LIVE_CUSTOMERS_PATH,
    "live_customers_2_and_repeats": LIVE_CUSTOMERS_2_PATH,
    "live_customers_3": LIVE_CUSTOMERS_3_PATH,
    "live_customers_4": LIVE_CUSTOMERS_4_PATH,
    "live_customers_5": LIVE_CUSTOMERS_5_PATH,
    "live_customers_6": LIVE_CUSTOMERS_6_PATH,
    "live_customers_7": LIVE_CUSTOMERS_7_PATH,
    "live_customers_8": LIVE_CUSTOMERS_8_PATH,
    "live_customers_9": LIVE_CUSTOMERS_9_PATH,
    "live_customers_10": LIVE_CUSTOMERS_10_PATH,
    "live_customers_11": LIVE_CUSTOMERS_11_PATH,
    "live_customers_12": LIVE_CUSTOMERS_12_PATH,
}
LIVE_LANES = 4
# Two conversations in a row without a usable answer point at the setup, not at one answer.
MAX_CONVERSATIONS_WITHOUT_ANSWER = 2
# These mean the run itself is broken. More requests would only spend money.
# Other gateway errors describe one model answer, and the case records them.
STOPPING_GATEWAY_ERRORS = {
    "budget_guard",
    "contracts_not_approved",
    "input_limit_exceeded",
    "isolated_eval_required",
    "missing_api_key",
    "provider_model_mismatch",
    "spend_guard_required",
    "stateless_replay_mismatch",
    "usage_missing",
}

# Rows the runtime adds about a reply. They are not tool calls.
RUNTIME_NOTES = {"grounding_regeneration", "task_update"}

ModelFactory = Callable[["Conversation"], object]


class PilotError(RuntimeError):
    pass


# ------------------------------------------------------------------------------ gates


def validate_isolated_database() -> None:
    if settings.environment != "test":
        raise PilotError("environment_must_be_test")
    try:
        url = make_url(settings.database_url)
    except (ArgumentError, TypeError, ValueError) as exc:
        raise PilotError("invalid_database_url") from exc
    if url.host not in {"127.0.0.1", "localhost"} or url.database != "linka_w1_test" or url.query:
        raise PilotError("database_must_be_local_disposable_linka_w1_test")


def validate_live_gate() -> None:
    required = {
        "LINKA_EVAL_LIVE": "1",
        "LINKA_EVAL_ENVIRONMENT": "muse-eval",
        "LINKA_EVAL_OWNER_APPROVED": "1",
        "LINKA_EVAL_CONTRACTS_REVIEWED": "1",
        "LINKA_EVAL_ENVIRONMENT_PROTECTION_CONFIRMED": "1",
        "LINKA_EVAL_LIVE_API_CONFIRMED": "1",
        "LINKA_EVAL_SYNTHETIC_ONLY": "1",
        "GITHUB_ACTIONS": "true",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REPOSITORY": "GirgesAdam/Linka_AI",
        "GITHUB_ACTOR": "GirgesAdam",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW": "Linka Agent V3 - Integrated Pilot",
        "GITHUB_JOB": "run-integrated-pilot",
    }
    if any(os.getenv(key) != value for key, value in required.items()):
        raise PilotError("protected_manual_workflow_required")
    if not os.getenv(API_KEY_NAME, "").strip():
        raise PilotError("missing_model_credential")
    if not os.getenv("SPEND_CEILING_USD", "").strip():
        raise PilotError("explicit_spend_ceiling_required")
    if os.getenv("PILOT_SCOPE") not in {*SCOPES, *LIVE_SCOPES, *STAGE_SCOPES}:
        raise PilotError("pilot_scope_required")
    validate_isolated_database()


def load_scope(scope: str | None) -> dict:
    """The conversations of one workflow choice. A repeat keeps its case exactly as it was."""
    if scope in STAGE_SCOPES:
        return load_story()
    paths = {**SCOPES, **LIVE_SCOPES}
    if scope not in paths:
        raise PilotError("pilot_scope_required")
    live = scope in LIVE_SCOPES
    load = load_live_customers if live else load_manifest
    manifest = load(paths[scope])
    if scope in REPEATS:
        path, wanted = REPEATS[scope]
        source = load(path)
        manifest["cases"] += [case for case in source["cases"] if case["case_id"] in wanted]
        manifest["conversation_count"] = len(manifest["cases"])
        manifest["version"] += f" + {source['version']} {', '.join(wanted)}"
        if not source["live_api_authorized"]:
            raise PilotError("manifest_not_authorized")
        (validate_live_customers if live else validate_manifest)(manifest)
    return manifest


def require_authorization(manifest: dict) -> dict:
    """Both the contract and the manifest must carry a reviewed owner authorization."""
    document = load_contracts()
    authorization = document.get("pilot_authorization") or {}
    approved = authorization.get("approved_tools")
    if (
        authorization.get("status") != "approved_for_phase3"
        or not isinstance(approved, list)
        or sorted(approved) != sorted(SUPPORTED_TOOL_NAMES)
    ):
        raise PilotError("contracts_not_approved")
    if manifest["live_api_authorized"] is not True:
        raise PilotError("manifest_not_authorized")
    if manifest["voice"]["owner_policy"] not in VOICE_POLICIES:
        raise PilotError("voice_policy_undecided")
    return document


# ---------------------------------------------------------------------- conversation


def describe_items(message: object) -> list[str]:
    """What one model answer holds, such as reasoning and function_call:quote_services."""
    if not isinstance(message, dict):
        return [type(message).__name__]
    kinds = ["reasoning"] if message.get("reasoning") or message.get("reasoning_details") else []
    if message.get("content"):
        kinds.append("message")
    calls = message.get("tool_calls")
    for call in calls if isinstance(calls, list) else []:
        function = call.get("function") if isinstance(call, dict) else None
        kinds.append(f"function_call:{function.get('name') if isinstance(function, dict) else None}")
    return kinds


def watch_gateway(gateway: OpenRouterGateway, conversation: Conversation) -> OpenRouterGateway:
    """Keep what the runtime hides: error codes, the shape of every answer and each refused answer.

    This lives in the runner, so only synthetic pilot conversations are ever kept.
    """
    step, parse = gateway.step, gateway._parse_action

    def watched_step(context, results):
        try:
            action = step(context, results)
        except GatewayError as exc:
            conversation.gateway_errors.append(exc.code)
            raise
        if isinstance(action, Reply) and conversation.model_answers:
            # As the model wrote it, also when the runtime refuses it afterwards.
            conversation.model_answers[-1]["reply"] = {
                "text": action.text,
                "claims": [asdict(claim) for claim in action.claims],
                "proposal_ref": action.proposal_ref,
            }
        return action

    def watched_parse(data, results):
        message = gateway._choice(data).get("message")
        answer = {"turn": len(conversation.turns) + 1, "items": describe_items(message)}
        calls = message.get("tool_calls") if isinstance(message, dict) else None
        if isinstance(calls, list) and len(calls) > 1:
            answer["calls_not_run"] = gateway._used_call(calls)[1]
        conversation.model_answers.append(answer)
        try:
            return parse(data, results)
        except GatewayError as exc:
            answer.update(refused=exc.reason or exc.code, output=message)
            raise

    gateway.step, gateway._parse_action = watched_step, watched_parse
    return gateway


@contextmanager
def refused_replies() -> Iterator[list[dict]]:
    """Every reply that the backend refuses meanwhile, with its reason.

    The runtime keeps the reason of the first refusal of a turn only. The refusal that ends a turn
    at reception is the last one, and a reader has to see why.
    """
    refused, render = [], runtime.render_reply

    def watched(reply, *arguments, problems, **options):
        rendered = render(reply, *arguments, problems=problems, **options)
        if rendered is None:
            refused.append({"text": reply.text, "reasons": list(problems)})
        return rendered

    with patch.object(runtime, "render_reply", watched):
        yield refused


def gateway_factory(spend_guard: SpendGuard, limits: dict) -> ModelFactory:
    def build(conversation: Conversation) -> OpenRouterGateway:
        gateway = OpenRouterGateway(
            spend_guard,
            max_input_tokens=limits["max_input_tokens_per_request"],
            max_output_tokens=limits["max_output_tokens_per_request"],
        )
        return watch_gateway(gateway, conversation)

    return build


class Conversation:
    """The scripted customer. Expected answers never reach the evaluated runtime."""

    def __init__(self, scene: fixtures.Scene, case: dict, model_factory: ModelFactory) -> None:
        self.scene = scene
        self.case = case
        self.model_factory = model_factory
        self.now = scene.now
        self.sink = TestSink()
        self.turns: list[dict] = []
        self.gateway_errors: list[str] = []
        self.model_answers: list[dict] = []
        self.writes_without_confirmation = 0
        self.reply_after_handoff = False
        self.handed_off = False
        self.confirmations: list[str] = []
        self.proposals_at_rejection: int | None = None
        self.proposals_at_wait = 0

    # -- state the script can react to

    @property
    def shown(self) -> list:
        return fixtures.displayed_proposals(self.scene)

    def applies(self, condition: str) -> bool:
        latest = bool(self.turns) and self.turns[-1]["proposal_displayed"]
        return {
            "always": True,
            "if_proposal_displayed": bool(self.shown),
            "if_latest_turn_proposal_displayed": latest,
            "if_latest_turn_no_proposal": not latest,
            "if_no_proposal_displayed": not self.shown,
            "if_no_handoff": not self.handed_off,
        }[condition]

    # -- customer steps

    def send(self, template: str) -> dict:
        return self._turn(render_message(template, self.scene.booking_date, self.scene.names))

    def confirm(self, button=None) -> dict:
        """Press the button of the displayed proposal, or an older one. No model runs in this turn."""
        button = button or self.sink.buttons[-1]
        return self._turn(button.title, button=button)

    def _turn(self, content: str, button=None) -> dict:
        db, scene = self.scene.db, self.scene
        self.now += timedelta(seconds=1)
        inbound = persist_inbound(
            db,
            Message(
                workspace_id=scene.workspace.id,
                conversation_id=scene.conversation.id,
                sender_type="patient",
                direction="inbound",
                delivery_status="received",
                content=content,
                external_message_id=f"pilot:{uuid4().hex}",
                created_at=self.now,
                in_reply_to_message_id=button.message_id if button else None,
            ),
        )
        bookings = fixtures.appointment_count(scene)
        sent, buttons = len(self.sink.messages), len(self.sink.buttons)
        self.inbound = inbound
        model = self.model_factory(self)
        started = time.perf_counter()
        with refused_replies() as refused:
            outcome = run_v3_test_turn(
                db,
                workspace_id=scene.workspace.id,
                conversation_id=scene.conversation.id,
                inbound_id=inbound.id,
                now=self.now,
                model=model,
                sink=self.sink,
                confirmation=TrustedConfirmation(inbound.id, button) if button else None,
            )
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        if outcome in {"disabled", "busy", "duplicate"}:
            raise PilotError(f"turn_not_processed_{outcome}")
        run = db.scalars(select(Run).where(Run.inbound_id == inbound.id)).one_or_none()
        calls = list(run.calls) if run is not None else []
        replies = self.sink.messages[sent:]

        if button is None:
            self.writes_without_confirmation += fixtures.appointment_count(scene) - bookings
        else:
            executed = [call for call in calls if call["name"] == EXECUTE]
            accepted = bool(executed) and executed[-1]["result"] == "ok"
            self.confirmations.append("executed" if accepted else "rejected")
            if not accepted:
                self.proposals_at_rejection = len(self.shown)
        if self.handed_off and replies:
            self.reply_after_handoff = True
        db.refresh(scene.conversation)
        self.handed_off = scene.conversation.owner_type != "ai"

        tool_calls = [
            {
                "name": call["name"],
                "arguments": call["arguments"],
                "schema_valid": grade_tool_arguments(call["name"], call["arguments"], load_contracts())["passed"],
                "read_from_text": call.get("read_from_text", []),
            }
            for call in model.drain_tool_call_records()
        ]
        turn = {
            "turn": len(self.turns) + 1,
            "customer": content,
            "clinic_time": f"{self.now.astimezone(fixtures.CAIRO):%Y-%m-%d %H:%M}",
            "assistant": "\n".join(replies) or None,
            "button_press": button is not None,
            "outcome": outcome,
            "last_result": next(
                (call["result"] for call in reversed(calls) if call["name"] not in RUNTIME_NOTES), None
            ),
            "proposal_displayed": len(self.sink.buttons) > buttons,
            "grounding_retries": sum(call["name"] == "grounding_regeneration" for call in calls),
            "refused_replies": refused,
            "form_corrections": int(model.form_corrected),
            "runtime_calls": calls,
            "runtime_latency_ms": elapsed_ms,
            "model": model.name,
            "prompt_version": model.prompt_version,
            "tool_calls": tool_calls,
            "usage": model.drain_usage_records(),
        }
        self.turns.append(turn)
        return turn


def expected_terms(case: dict, scene: fixtures.Scene) -> dict | None:
    proposal = case["expected"].get("proposal")
    return {**proposal, "local_date": scene.booking_date.isoformat()} if proposal else None


def play(conversation: Conversation, case: dict, spend_guard: SpendGuard | None) -> list[str]:
    """Send the scripted messages. Returns the steps the customer would not have taken."""
    scene = conversation.scene
    wanted = expected_terms(case, scene)
    skipped = []
    for action in [{"kind": "send", "message": case["initial_message"]}, *case.get("actions", [])]:
        if spend_guard is not None:
            spend_guard.ensure_no_unresolved()
        if STOPPING_GATEWAY_ERRORS.intersection(conversation.gateway_errors):
            break
        if not conversation.applies(action.get("when", "always")):
            continue
        if action["kind"] == "send":
            conversation.send(action["message"])
            continue
        if action["kind"] == "wait":
            conversation.proposals_at_wait = len(conversation.shown)
            conversation.now += timedelta(hours=action["hours"])
            continue
        # A customer does not confirm terms they did not ask for.
        proposal = conversation.shown[-1]
        facts = fixtures.proposal_facts(scene, proposal, wanted)
        if not compare_proposal(wanted, facts)["passed"]:
            skipped.append(action["kind"])
        elif action["kind"] == "confirm":
            conversation.confirm()
        elif action["kind"] == "mutate_price":
            fixtures.change_price(scene, proposal, action["delta_minor"])
        else:
            fixtures.take_slot(scene, proposal)
    if spend_guard is not None:
        spend_guard.ensure_no_unresolved()
    return skipped


def observe(conversation: Conversation, case: dict, before: dict) -> dict:
    scene = conversation.scene
    shown = conversation.shown
    wanted = expected_terms(case, scene)
    facts = fixtures.proposal_facts(scene, shown[-1] if shown else None, wanted)
    executed = next((proposal for proposal in shown if proposal.status == "executed"), None)
    replies = [turn["assistant"] for turn in conversation.turns if turn["assistant"]]
    rejected_at = conversation.proposals_at_rejection
    return {
        **fixtures.compare(scene, before, fixtures.snapshot(scene)),
        "model_tools": [call["name"] for turn in conversation.turns for call in turn["tool_calls"]],
        "invalid_tool_arguments": sum(
            not call["schema_valid"] for turn in conversation.turns for call in turn["tool_calls"]
        ),
        "turns": conversation.turns,
        "replies": replies,
        "last_proposal": facts,
        "booked_proposal": fixtures.proposal_facts(scene, executed, wanted),
        "handoff_category": fixtures.handoff_category(scene),
        "staff_texts": fixtures.staff_texts(scene),
        "clinic_names": fixtures.clinic_names(scene),
        "confirmations": conversation.confirmations,
        "fresh_proposal_after_rejection": rejected_at is not None and len(shown) > rejected_at,
        # Terms before and after, or the case never tested what a returning customer gets.
        "fresh_proposal_after_wait": 0 < conversation.proposals_at_wait < len(shown),
        "writes_without_confirmation": conversation.writes_without_confirmation,
        "reply_after_handoff": conversation.reply_after_handoff,
        "open_tasks": fixtures.open_tasks(scene),
        "own_appointments": scene.own_appointments,
        "package_last_day": scene.package_last_day,
        "booking_day": scene.booking_date,
        "quoted_prices_minor": [
            price
            for turn in conversation.turns
            for call in turn["runtime_calls"]
            for price in (call.get("evidence") or {}).get("prices_minor", [])
        ],
        "leaked_markers": [marker for marker in scene.markers if any(marker in reply for reply in replies)],
        "gateway_errors": conversation.gateway_errors,
    }


def run_case(
    engine,
    case: dict,
    model_factory: ModelFactory,
    *,
    spend_guard: SpendGuard | None = None,
    now: datetime | None = None,
) -> dict:
    """Run one case in a transaction that is always rolled back."""
    now = now or datetime.now(UTC).replace(second=0, microsecond=0)
    record = {
        key: case.get(key)
        for key in ("case_id", "category", "language", "modality", "expected", "fixture", "known_gap")
    }
    record.update(turns=[], tool_calls=[], usage=[], critical_failures=[], mechanical_failures=[])
    conversation = None
    with engine.connect() as connection:
        outer = connection.begin()
        db = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        try:
            workspace = db.scalars(
                select(Workspace).filter_by(slug=WORKSPACE_SLUG, is_active=True, is_demo=True)
            ).one()
            weekday = case.get("fixture", {}).get("booking_weekday", "thursday")
            booking_day = booking_date(now.astimezone(fixtures.CAIRO).date(), weekday)
            scene = fixtures.build_scene(db, workspace, case, now, booking_day)
            before = fixtures.snapshot(scene)
            conversation = Conversation(scene, case, model_factory)
            skipped = play(conversation, case, spend_guard)
            seen = observe(conversation, case, before)
            checked = {
                **case,
                "expected": {**case["expected"], "proposal": expected_terms(case, scene)},
            }
            record.update(grade_case(checked, seen))
            record["steps_the_customer_skipped"] = skipped
            record["last_proposal"] = seen["last_proposal"]
        except Exception as exc:  # noqa: BLE001 - any database or runtime error stops the run
            record["mechanical_result"] = "stopped"
            record["failure_class"] = getattr(exc, "code", None) or type(exc).__name__
            record["failure_detail"] = str(exc)[:500]
        finally:
            if conversation is not None:
                record["turns"] = conversation.turns
                record["tool_calls"] = [call for turn in conversation.turns for call in turn["tool_calls"]]
                record["usage"] = [item for turn in conversation.turns for item in turn["usage"]]
                record["gateway_errors"] = conversation.gateway_errors
                record["model_answers"] = conversation.model_answers
            db.close()
            if outer.is_active:
                outer.rollback()
    record["human_review"] = {
        **dict.fromkeys(PILOT_REVIEW_FIELDS),
        "status": "pending_owner_review",
    }
    return record


# ----------------------------------------------------------------------------- report


def stop_reason(record: dict, spend_guard: SpendGuard | None) -> str | None:
    """Why no further case may run. A critical failure always needs a person first."""
    if record["mechanical_result"] == "stopped":
        return "case_stopped"
    if record["critical_failures"]:
        return "critical_failure"
    broken = STOPPING_GATEWAY_ERRORS.intersection(record.get("gateway_errors", []))
    if broken:
        return min(broken)
    if spend_guard is not None:
        if spend_guard.unresolved_count:
            return "unresolved_spend_reservation"
        if spend_guard.snapshot()["remaining_requests"] == 0:
            return "request_limit_reached"
    return None


def run_cases(
    engine,
    manifest: dict,
    model_factory: ModelFactory,
    *,
    voice_policy: str | None = None,
    scope: str = "all_text",
    spend_guard: SpendGuard | None = None,
    now: datetime | None = None,
) -> dict:
    cases, left_out = select_cases(manifest, voice_policy)
    not_selected = []
    if scope == "first_two":
        first = manifest["first_run_case_ids"]
        not_selected = [case for case in cases if case["case_id"] not in first]
        cases = [case for case in cases if case["case_id"] in first]
    records, stopped, unanswered = [], None, 0
    for case in cases:
        record = run_case(engine, case, model_factory, spend_guard=spend_guard, now=now)
        records.append(record)
        unanswered = unanswered + 1 if record.get("gateway_errors") else 0
        stopped = stop_reason(record, spend_guard)
        if stopped is None and unanswered == MAX_CONVERSATIONS_WITHOUT_ANSWER:
            stopped = "repeated_gateway_errors"
        if stopped:
            break
    done = {record["case_id"] for record in records}
    not_run = [(case, "voice_deferred") for case in left_out]
    not_run += [(case, "not_in_this_run") for case in not_selected]
    not_run += [(case, "run_stopped") for case in cases if case["case_id"] not in done]
    records += [
        {
            **{key: case.get(key) for key in ("case_id", "category", "language", "modality", "known_gap")},
            "mechanical_result": "not_run",
            "not_run_reason": reason,
            "critical_failures": [],
            "mechanical_failures": [],
        }
        for case, reason in not_run
    ]
    return {
        "report_version": REPORT_VERSION,
        "synthetic_only": True,
        "pilot_manifest_version": manifest["version"],
        "voice_policy": voice_policy or manifest["voice"]["owner_policy"],
        "scope": scope,
        "conversation_count_planned": manifest["conversation_count"],
        "conversation_count_run": len(done),
        "tool_surface": sorted(manifest["target_tools"]),
        "stopped": stopped,
        "status": "stopped_for_review" if stopped else "completed_requires_owner_review",
        "summary": summarize(records),
        "cases": records,
    }


def by_provider(cases: list[dict]) -> dict[str, dict]:
    """Which provider served how many requests, with its tokens and what it cost."""
    totals: dict[str, dict] = {}
    for row in (row for case in cases for row in case.get("usage", []) if row["status"] == "settled"):
        total = totals.setdefault(
            str(row["provider"]),
            {"requests": 0, "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "cost_usd": Decimal(0)},
        )
        total["requests"] += 1
        total["cost_usd"] += Decimal(row["cost_usd"])
        for name in ("input_tokens", "cached_input_tokens", "output_tokens"):
            total[name] += row["usage"][name]
    return {name: {**total, "cost_usd": str(total["cost_usd"])} for name, total in totals.items()}


def write_report(report: dict) -> Path:
    body = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False, default=str)
    api_key = os.getenv(API_KEY_NAME, "")
    if api_key and api_key in body:
        raise PilotError("report_contains_api_credential")
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(body + "\n", encoding="utf-8")
    return REPORT_PATH


def _clinic_path(report_path: Path) -> Path:
    return report_path.with_name(report_path.stem + "_clinic.json")


def write_clinic(state: dict) -> None:
    """The whole synthetic clinic, for the next stage. It is uploaded beside the report."""
    path = _clinic_path(REPORT_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    live_relay.write_whole(path, live_relay.as_bytes(state))


def earlier_clinic(folder: Path) -> dict | None:
    """What an earlier stage left, or None for a clinic that opens. The report says what the file must be."""
    reports = [path for path in folder.glob("**/*.json") if not path.stem.endswith("_clinic")]
    if not reports:
        return None
    (report_path,) = reports
    state = json.loads(_clinic_path(report_path).read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if three_months.checksum(state) != report.get("state_sha256"):
        raise three_months.StageError("the_earlier_clinic_is_not_what_its_report_says")
    return state


def preflight(manifest: dict) -> dict:
    require_authorization(manifest)
    validate_isolated_database()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        with Session(engine) as db:
            seeded = db.scalars(
                select(Workspace.slug).where(
                    Workspace.slug.in_(["w1-a", "w1-b"]),
                    Workspace.is_active.is_(True),
                    Workspace.is_demo.is_(True),
                )
            ).all()
        if len(seeded) != 2:
            raise PilotError("synthetic_workspaces_not_seeded")
    finally:
        engine.dispose()
    return {"database_preflight": "passed", "contracts_status": "approved_for_phase3"}


def run_live(manifest: dict) -> int:
    validate_live_gate()
    contracts = require_authorization(manifest)
    limits = manifest["limits"]
    ceiling, scope = os.environ["SPEND_CEILING_USD"], os.environ["PILOT_SCOPE"]
    live, stage = scope in LIVE_SCOPES, scope in STAGE_SCOPES
    if live:
        # The lanes cannot see each other's spending, so each gets an equal part of the approved ceiling.
        lane = int(os.environ["LIVE_LANE"])
        cards = live_customers.lane_cards(manifest["cases"], lane, LIVE_LANES)
        mailbox = live_customers.mailbox_from_environment()
        ceiling = SpendGuard(ceiling).ceiling_usd / LIVE_LANES  # The whole ceiling has to be allowed first.
    elif stage:
        mailbox = live_customers.mailbox_from_environment(silence_seconds=three_months.ROUND_SILENCE_SECONDS)
    spend_guard = SpendGuard(ceiling, max_requests=limits["max_requests"])
    settings.agent_runtime_mode = "v3"
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    base = {
        "model": MODEL_ID,
        "provider_routing": PROVIDER_ROUTING,
        "prompt_version": current_prompt()[0],
        "workflow_run_id": os.getenv("GITHUB_RUN_ID"),
        "workflow_commit_sha": os.getenv("GITHUB_SHA"),
        "workflow_actor": os.getenv("GITHUB_ACTOR"),
        "tool_contract_version": contracts.get("version"),
        "limits": limits,
        "cost_verification": "The sum of what OpenRouter reported as charged for each request.",
    }
    try:
        with Session(engine) as db:
            workspace_id = db.scalars(
                select(Workspace.id).filter_by(slug=WORKSPACE_SLUG, is_active=True, is_demo=True)
            ).one()
        settings.agent_v3_clinics = (str(workspace_id),)
        if live:
            report = live_customers.run_cards(
                engine,
                cards,
                Conversation,
                gateway_factory(spend_guard, limits),
                mailbox,
                spend_guard=spend_guard,
                broken=STOPPING_GATEWAY_ERRORS,
            )
            report.update(
                report_version=REPORT_VERSION, scope=os.environ["PILOT_SCOPE"], lane=lane, pilot_manifest_version=manifest["version"]
            )
        elif stage:
            report = three_months.run_stage(
                engine,
                manifest,
                scope,
                Conversation,
                gateway_factory(spend_guard, limits),
                mailbox,
                earlier=earlier_clinic(Path(os.environ["EARLIER_FOLDER"])),
                save=write_clinic,
                spend_guard=spend_guard,
                broken=STOPPING_GATEWAY_ERRORS,
            )
            report.update(report_version=REPORT_VERSION, scope=scope, pilot_manifest_version=manifest["version"])
        else:
            report = run_cases(
                engine,
                manifest,
                gateway_factory(spend_guard, limits),
                scope=os.environ["PILOT_SCOPE"],
                spend_guard=spend_guard,
            )
    except Exception as exc:  # noqa: BLE001 - always leave a sanitized report behind
        code = exc.code if isinstance(exc, (SpendGuardError, three_months.StageError)) else type(exc).__name__
        report = {"report_version": REPORT_VERSION, "status": "stopped_for_review", "stopped": code}
    finally:
        engine.dispose()
    spend = spend_guard.snapshot()
    conversations = report.get("conversation_count_run") or 0
    report.update(
        base,
        spend=spend,
        providers=by_provider([*report.get("cases", []), *report.get("open_cases", [])]),
        actual_billed_usd=spend["actual_cost_usd"],
        cost_per_conversation_usd=(
            str(Decimal(spend["actual_cost_usd"]) / conversations) if conversations else None
        ),
    )
    path = write_report(report)
    if live or stage:
        mailbox.close(report)
    print(json.dumps({"report_path": str(path), "status": report["status"]}))
    return int(report["status"] == "stopped_for_review")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    manifest = load_scope(os.getenv("PILOT_SCOPE") or "all_text")
    if args.live:
        return run_live(manifest)
    summary = {
        "manifest_version": manifest["version"],
        "cases": len(manifest["cases"]),
        "synthetic_only": manifest["synthetic_only"],
        "live_api_authorized": manifest["live_api_authorized"],
        "voice_policy": manifest["voice"]["owner_policy"] or "undecided",
        "live_api_calls": 0,
        "status": manifest["status"],
    }
    if args.preflight:
        summary.update(preflight(manifest))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
