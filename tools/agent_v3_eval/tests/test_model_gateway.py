from __future__ import annotations

import inspect
import json
import sys
import unittest
from contextlib import nullcontext
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
from app.agent_v3 import model_gateway
from app.agent_v3.model_gateway import (
    _REPLY_SCHEMA,
    CLAIM_KINDS,
    INSTRUCTIONS,
    MAX_INPUT_PRICE,
    MAX_OUTPUT_PRICE,
    MODEL_ID,
    MODEL_NAMES,
    REPLY_CALL,
    SUPPORTED_TOOL_NAMES,
    Call,
    GatewayError,
    OpenRouterGateway,
    Reply,
)
from app.agent_v3.tools.schema_validation import load_contracts
from app.core.config import settings

from tools.agent_v3_eval.integrated.spend_guard import SpendGuard, SpendGuardError
from tools.agent_v3_eval.pilot_manifest import load_manifest

# The default of the gateway is smaller than the instructions and tools alone.
PILOT_INPUT_LIMIT = load_manifest()["limits"]["max_input_tokens_per_request"]


USED = {
    "prompt_tokens": 100,
    "completion_tokens": 30,
    "total_tokens": 130,
    "prompt_tokens_details": {"cached_tokens": 10},
    "cost": 0.000003,
}
REASONING = [{"type": "reasoning.text", "text": "synthetic reasoning", "format": "unknown", "index": 0}]


def tool_call(name="get_customer_context", arguments="{}", call_id="call_synthetic_001"):
    """One call as an answer holds it. Arguments travel as JSON text."""
    text = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {"id": call_id, "type": "function", "index": 0, "function": {"name": name, "arguments": text}}


def response(*calls, content=None, usage=None, model=MODEL_ID, finish=None, **message):
    """A Chat Completions answer of OpenRouter: these calls, or this text, or one call by default."""
    if not calls and content is None and not message:
        calls = (tool_call(),)
    said = {"role": "assistant", "content": content, "refusal": None, "reasoning": "synthetic reasoning",
            "reasoning_details": deepcopy(REASONING), **message}
    if calls:
        said["tool_calls"] = list(calls)
    return {
        "id": "gen-synthetic-001",
        "object": "chat.completion",
        "model": model,
        "provider": "Cheapest",
        "choices": [{"index": 0, "finish_reason": finish or ("tool_calls" if calls else "stop"), "message": said}],
        "usage": usage if usage is not None else USED,
    }


def reply_call(text="أهلاً بحضرتك", call_id="call_reply", **changes):
    """The reply to the customer, as the model writes it."""
    return tool_call(REPLY_CALL, {"text": text, "claims": [], "update": None, "proposal_ref": None, **changes}, call_id)


# The arguments that stopped P06 in run 51342278311, as the model of that day wrote them.
REFUSED_IN_RUN_51342278311 = (
    r'{"service_ref":"service_aa063c44c468f7b2","branch_ref":"branch_0a8d50378b42abc8",'
    r'"device_ref":null,"doctor_ref":null,"requested_date":"2026-12-31",'
    r'"requested_time":"{\"kind\": \"exact\", \"hour\": 6, \"minute\": 0, \"period\": \"pm\"}",'
    r'"date_range":null,"package_device_declined":null}'
)
# The call of run 52046986199 that ended a booking. The date is text inside text.
REFUSED_IN_RUN_52046986199 = (
    r'{"service_ref":"service_0f85319ff6dae294","branch_ref":"branch_8bc5c63f52328d5e",'
    r'"device_ref":null,"doctor_ref":null,"requested_date":"\"2026-12-27\"",'
    r'"requested_time":"{\"kind\": \"exact\", \"hour\": 6, \"minute\": 0, \"period\": \"unspecified\"}",'
    r'"date_range":null,"package_device_declined":null}'
)


class FakeTransport:
    def __init__(self, result=None, error=None):
        self.result = result or response()
        self.error = error
        self.payloads = []

    def __call__(self, payload):
        self.payloads.append(payload)
        if self.error is not None:
            raise self.error
        return self.result


class OpenRouterGatewayTests(unittest.TestCase):
    def make_gateway(self, transport, guard=None, *, contract_status="approved_for_phase3"):
        document = load_contracts()
        document["pilot_authorization"] = {
            "status": contract_status,
            "approved_tools": (
                sorted(SUPPORTED_TOOL_NAMES)
                if contract_status == "approved_for_phase3"
                else []
            ),
        }
        with patch("app.agent_v3.model_gateway.load_contracts", return_value=document):
            gateway = OpenRouterGateway(
                guard or SpendGuard("0.10"),
                transport=transport,
                max_input_tokens=PILOT_INPUT_LIMIT,
            )
        return gateway

    def test_exact_pilot_authorization_and_removed_tools_are_blocked(self):
        document = load_contracts()
        self.assertEqual(document["status"], "scope_reset_implementation_candidate")
        approved = sorted(SUPPORTED_TOOL_NAMES)
        self.assertEqual(document["pilot_authorization"]["status"], "approved_for_phase3")
        self.assertEqual(document["pilot_authorization"]["approved_tools"], approved)
        self.assertTrue(OpenRouterGateway().contracts_approved)
        blocked = {
            "plan_reschedule", "plan_service_change", "plan_cancellation",
            "plan_package_purchase", "schedule_follow_up",
        }

        def gateway_for(**updates):
            authorization = updates.get(
                "pilot_authorization",
                {"status": "pending_owner_authorization", "approved_tools": []},
            )
            with patch(
                "app.agent_v3.model_gateway.load_contracts",
                return_value={**document, "pilot_authorization": authorization},
            ):
                return OpenRouterGateway(
                    SpendGuard("0.10"), transport=FakeTransport(), max_input_tokens=PILOT_INPUT_LIMIT
                )

        pending = gateway_for()
        self.assertFalse(pending.contracts_approved)
        gateway = gateway_for(
            pilot_authorization={"status": "approved_for_phase3", "approved_tools": approved}
        )
        self.assertTrue(gateway.contracts_approved)
        for status in (None, "pending_owner_authorization", "approved", "approved_for_phase3 "):
            self.assertFalse(gateway_for(
                pilot_authorization={"status": status, "approved_tools": approved}
            ).contracts_approved)
        for missing in approved:
            with self.subTest(missing=missing):
                names = [name for name in approved if name != missing]
                self.assertFalse(gateway_for(
                    pilot_authorization={"status": "approved_for_phase3", "approved_tools": names}
                ).contracts_approved)
        for invalid in (None, [], approved + [approved[0]], approved + sorted(blocked), [{}]):
            self.assertFalse(gateway_for(
                pilot_authorization={"status": "approved_for_phase3", "approved_tools": invalid}
            ).contracts_approved)

        offered = {tool["function"]["name"] for tool in gateway._build_payload({"language": "ar"}, [])["tools"]}
        self.assertTrue(blocked.isdisjoint(offered))
        for name in sorted(blocked):
            with self.subTest(blocked=name):
                result = response(tool_call(name))
                with self.assertRaisesRegex(GatewayError, "schema_failure"):
                    gateway._parse_action(result, [])
                self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_payload_exposes_the_thirteen_scope_reset_tools_and_the_reply(self):
        gateway = self.make_gateway(FakeTransport())
        payload = gateway._build_payload({"language": "ar"}, [])

        self.assertEqual(
            [tool["function"]["name"] for tool in payload["tools"]], [*sorted(SUPPORTED_TOOL_NAMES), REPLY_CALL]
        )
        self.assertEqual(len(SUPPORTED_TOOL_NAMES), 13)
        self.assertNotIn(REPLY_CALL, SUPPORTED_TOOL_NAMES)
        self.assertEqual(payload["model"], MODEL_ID)
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["max_tokens"], gateway.max_output_tokens)
        self.assertEqual([message["role"] for message in payload["messages"]], ["system", "user"])
        self.assertEqual(payload["messages"][0]["content"], gateway._instructions)

    def test_the_time_field_says_that_a_number_after_a_weekday_is_an_hour(self):
        """The list of coming days puts a date beside each weekday, and nothing else says what such a number is."""
        payload = self.make_gateway(FakeTransport())._build_payload({"language": "ar"}, [])
        (find,) = [tool["function"] for tool in payload["tools"] if tool["function"]["name"] == "find_availability"]
        said = find["parameters"]["properties"]["requested_time"]["description"]
        self.assertIn("right after a weekday", said)
        self.assertIn("is the hour", said)
        self.assertIn("stays a date", said)  # «الخميس 7 يناير» and «يوم 12».

    def test_the_cheapest_provider_that_can_do_the_job_is_asked_for(self):
        """The owner's rule of 30 December 2026, and nothing that would leave the cheapest one out."""
        payload = self.make_gateway(FakeTransport())._build_payload({"language": "ar"}, [])
        self.assertEqual(
            payload["provider"],
            {"sort": "price", "require_parameters": True, "max_price": {"prompt": 0.075, "completion": 0.3}},
        )
        # require_parameters drops a provider that lacks one of these. Baidu, the cheapest on that
        # day, lists all of them. It lists neither parallel_tool_calls nor strict tool schemas.
        settings_of_the_model = set(payload) - {"model", "messages", "provider"}
        self.assertEqual(settings_of_the_model, {"tools", "tool_choice", "reasoning", "max_tokens"})
        self.assertFalse([tool for tool in payload["tools"] if "strict" in tool["function"]])

    def test_the_worst_case_is_the_highest_price_that_a_request_accepts(self):
        payload = self.make_gateway(FakeTransport())._build_payload({"language": "ar"}, [])
        accepted = payload["provider"]["max_price"]
        self.assertEqual(Decimal(str(accepted["prompt"])), MAX_INPUT_PRICE)
        self.assertEqual(Decimal(str(accepted["completion"])), MAX_OUTPUT_PRICE)
        worst = SpendGuard("1.00").reserve(max_input_tokens=1_000_000, max_output_tokens=1_000_000)
        self.assertEqual(worst.reserved_cost_usd, MAX_INPUT_PRICE + MAX_OUTPUT_PRICE)

    def test_real_step_is_blocked_outside_protected_workflow_before_transport(self):
        transport = FakeTransport()
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)

        with self.assertRaises(GatewayError) as raised:
            gateway.step({"language": "ar"}, [])

        self.assertEqual(raised.exception.code, "isolated_eval_required")
        self.assertEqual(transport.payloads, [])
        self.assertEqual(guard.snapshot()["reserved_cost_usd"], "0")

    def test_the_approved_contract_opens_only_the_pilot_workflow(self):
        """Every condition of the protected run is needed. Production meets none of them."""
        workflow = {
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
        local = {
            "environment": "test",
            "agent_runtime_mode": "v3",
            "agent_v3_clinics": ("synthetic",),
            "database_url": "postgresql+psycopg://user:password@localhost:5432/linka_w1_test",
        }

        def opens(env, configured):
            transport, guard = FakeTransport(), SpendGuard("0.10")
            gateway = OpenRouterGateway(guard, transport=transport, max_input_tokens=PILOT_INPUT_LIMIT)
            self.assertTrue(gateway.contracts_approved)
            with (
                patch.dict("os.environ", {**env, "OPENROUTER_API_KEY": "synthetic"}, clear=True),
                patch.dict(sys.modules),
                patch.multiple(settings, **configured),
            ):
                sys.modules.pop("pytest", None)  # The gateway also refuses to run under pytest.
                try:
                    gateway.step({"language": "ar"}, [])
                except GatewayError as exc:
                    self.assertEqual(exc.code, "isolated_eval_required")
                    self.assertEqual(transport.payloads, [])
                    self.assertEqual(guard.snapshot()["reserved_cost_usd"], "0")
                    return False
            return len(transport.payloads) == 1

        self.assertTrue(opens(workflow, local))
        for key in workflow:
            with self.subTest(changed=key):
                self.assertFalse(opens({**workflow, key: "other"}, local))
        production = {
            "environment": "production",
            "agent_runtime_mode": "disabled",
            "agent_v3_clinics": (),
            "database_url": "postgresql+psycopg://user:password@db.example.com:5432/postgres",
        }
        for key, value in production.items():
            with self.subTest(production=key):
                self.assertFalse(opens(workflow, {**local, key: value}))
        self.assertFalse(opens({}, production))

    def test_no_application_code_creates_the_gateway(self):
        """Only the evaluation runner does, so a deployed service has no model client to call."""
        application = Path(inspect.getfile(OpenRouterGateway)).parents[2]
        self.assertEqual(application.name, "app")
        creators = [
            str(path.relative_to(application))
            for path in application.rglob("*.py")
            if "OpenRouterGateway(" in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(creators, [])

    def test_draft_contracts_block_before_budget_reservation_or_provider_call(self):
        transport = FakeTransport()
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(
            transport,
            guard,
            contract_status="pending_owner_authorization",
        )
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(GatewayError, "contracts_not_approved"),
        ):
            gateway.step({"language": "ar"}, [])

        self.assertEqual(transport.payloads, [])
        self.assertEqual(guard.snapshot()["reserved_cost_usd"], "0")

    def test_fake_transport_tool_call_settles_usage_and_records_request(self):
        transport = FakeTransport()
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)
        with patch.object(gateway, "assert_isolated_eval_environment"):
            action = gateway.step({"language": "ar"}, [])

        self.assertEqual(action.name, "get_customer_context")
        self.assertEqual(action.arguments, {})
        self.assertEqual(len(transport.payloads), 1)
        payload = transport.payloads[0]
        # Not "required": DeepSeek refuses that while it thinks.
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(guard.unresolved_count, 0)
        self.assertEqual(guard.snapshot()["settled_requests"], 1)
        usage = gateway.drain_usage_records()
        self.assertEqual(usage[0]["status"], "settled")
        self.assertEqual(usage[0]["usage"]["input_tokens"], 100)
        self.assertEqual(usage[0]["usage"]["output_tokens"], 30)
        self.assertEqual((usage[0]["provider"], usage[0]["cost_usd"]), ("Cheapest", "0.000003"))
        self.assertEqual(guard.snapshot()["actual_cost_usd"], "0.000003")
        calls = gateway.drain_tool_call_records()
        self.assertEqual(calls[0]["name"], "get_customer_context")
        self.assertEqual(calls[0]["arguments"], {})

    def test_text_beside_a_tool_call_is_accepted_and_never_used(self):
        """The model may write a note, or a first answer, before the tool has run."""
        early_answer = json.dumps({"text": "Booked!", "claims": [], "update": None, "proposal_ref": None})
        for text in ("Checking.", early_answer):
            with self.subTest(text=text):
                transport = FakeTransport(response(tool_call(), content=text))
                gateway = self.make_gateway(transport)
                with patch.object(gateway, "assert_isolated_eval_environment"):
                    action = gateway.step({"language": "ar"}, [])
                    self.assertIsInstance(action, Call)
                    self.assertEqual((action.name, action.arguments), ("get_customer_context", {}))
                    gateway.step({"language": "ar"}, [{"outcome": "ok"}])
                # The next request replays the call and its result, not the early text.
                replay = json.dumps(transport.payloads[1]["messages"][1:], ensure_ascii=False)
                self.assertNotIn("Booked!", replay)
                self.assertNotIn("Checking.", replay)

    def test_the_first_of_several_calls_runs_and_the_model_hears_what_did_not(self):
        """The cheapest providers have no setting for one call at a time."""
        first = tool_call("search_clinic_knowledge", {"query": "all", "topic": "hours", "limit": 5}, "call_1")
        others = tool_call("create_support_request", call_id="call_2"), tool_call("سارة", call_id="call_3")
        transport = FakeTransport(response(first, *others))
        gateway = self.make_gateway(transport)
        with patch.object(gateway, "assert_isolated_eval_environment"):
            action = gateway.step({"language": "ar"}, [])
            gateway.step({"language": "ar"}, [{"outcome": "ok"}])
        self.assertEqual((action.name, action.call_id), ("search_clinic_knowledge", "call_1"))
        self.assertFalse(gateway.form_corrected)
        *_, said, result, told = transport.payloads[1]["messages"]
        self.assertEqual([call["id"] for call in said["tool_calls"]], ["call_1"])
        self.assertEqual((result["role"], result["tool_call_id"]), ("tool", "call_1"))
        # A note and not a second result, because a claim counts the results of the turn.
        self.assertEqual(told["role"], "user")
        self.assertIn("create_support_request", json.loads(told["content"])["context"]["calls_not_run"])
        self.assertNotIn("سارة", told["content"])
        # The last answer had one call, so nothing more is said after it.
        later = gateway._build_payload({"language": "ar"}, [{"outcome": "ok"}] * 2)["messages"]
        self.assertEqual(sum("calls_not_run" in str(message["content"]) for message in later[1:]), 2)

    def test_the_note_about_other_calls_keeps_a_made_up_name_out(self):
        transport = FakeTransport(response(tool_call(), tool_call("سارة", call_id="call_2")))
        gateway = self.make_gateway(transport)
        with patch.object(gateway, "assert_isolated_eval_environment"):
            gateway.step({"language": "ar"}, [])
            gateway.step({"language": "ar"}, [{"outcome": "ok"}])
        said = json.loads(transport.payloads[1]["messages"][-1]["content"])["context"]["calls_not_run"]
        self.assertEqual(
            said, "Only the first tool call of your last answer ran. The rest did not. Call what is still needed again."
        )

    def test_a_handoff_before_other_calls_is_asked_for_again(self):
        """It ends the turn, so a complaint beside it would be recorded nowhere."""
        handoff = tool_call(
            "handoff_to_reception",
            {"category": "customer_request", "reason": "r", "summary": "s", "missing_information": []},
        )
        complaint = tool_call("create_support_request", call_id="call_2")
        action, sent, _gateway = self._ask(response(handoff, complaint), response())
        self.assertEqual(action.name, "get_customer_context")
        self.assertIn("handoff_to_reception ends the turn", self._correction(sent))
        action, sent, _gateway = self._ask(response(handoff))
        self.assertEqual((action.name, len(sent)), ("handoff_to_reception", 1))

    def test_no_form_is_forced_on_an_answer_that_may_need_a_tool(self):
        """Run 52684648673: with a forced reply form beside the tools, 45 answers held no tool call."""
        gateway = self.make_gateway(FakeTransport())
        for results in ([], [{"outcome": "ok"}]):
            if results:
                gateway._pending_message = gateway._answer_to_send_back({"tool_calls": [tool_call()]})
            payload = gateway._build_payload({"language": "ar"}, results)
            self.assertNotIn("response_format", payload)
            (reply,) = [tool["function"] for tool in payload["tools"] if tool["function"]["name"] == REPLY_CALL]
            self.assertEqual(reply["parameters"], _REPLY_SCHEMA)

    def test_the_reply_is_read_from_its_call_and_is_no_tool_call(self):
        claim = {"kind": "price", "source": 0, "placeholder": "{{price}}"}
        gateway = self.make_gateway(FakeTransport())
        answer = response(reply_call("الأسعار {{price}}", claims=[claim]), content="ignored")
        reply = gateway._parse_action(answer, [{"outcome": "ok"}])
        self.assertEqual((reply.text, reply.claims[0].kind, reply.update), ("الأسعار {{price}}", "price", None))
        self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_a_list_or_an_object_in_a_reply_call_may_arrive_as_text(self):
        gateway = self.make_gateway(FakeTransport())
        claim = {"kind": "price", "source": 0, "placeholder": "{{price}}"}
        update = {"goal": "booking", "status": "open", "source": 0, "task_ref": None}
        sent = reply_call("الأسعار {{price}}", claims=json.dumps([claim]), update=json.dumps(update))
        reply = gateway._parse_action(response(sent), [{"outcome": "ok"}])
        self.assertEqual((len(reply.claims), reply.update.status), (1, "open"))

    def test_a_field_that_a_reply_leaves_out_is_asked_for(self):
        """Filled in as null, a missing update would lose the open booking and nobody would see it."""
        gateway = self.make_gateway(FakeTransport())
        whole = json.loads(reply_call()["function"]["arguments"])
        for field in whole:
            left = {key: value for key, value in whole.items() if key != field}
            with self.subTest(left_out=field), self.assertRaises(GatewayError) as raised:
                gateway._parse_action(response(tool_call(REPLY_CALL, left)), [])
            self.assertEqual(raised.exception.reason, "reply_keys")

    def test_a_reply_without_its_call_is_still_read(self):
        written = {"text": "أهلاً", "claims": [], "update": None, "proposal_ref": None}
        gateway = self.make_gateway(FakeTransport())
        text = json.dumps(written)
        for content in (text, f"```json\n{text}\n```", f"```\n{text}\n```\n"):
            self.assertEqual(gateway._parse_action(response(content=content), []), Reply("أهلاً"))

    def test_a_reply_beside_a_tool_call_was_written_too_early(self):
        """It is not sent, and the model hears that, wherever it stands beside the tool."""
        for calls in ((reply_call("لحظة أشوف لك"), tool_call()), (tool_call(), reply_call("لحظة أشوف لك"))):
            with self.subTest(first=calls[0]["function"]["name"]):
                transport = FakeTransport(response(*calls))
                gateway = self.make_gateway(transport)
                with patch.object(gateway, "assert_isolated_eval_environment"):
                    action = gateway.step({"language": "ar"}, [])
                    gateway.step({"language": "ar"}, [{"outcome": "ok"}])
                self.assertEqual((action.name, action.call_id), ("get_customer_context", "call_synthetic_001"))
                self.assertFalse(gateway.form_corrected)
                *_, said, result, told = transport.payloads[1]["messages"]
                self.assertEqual([call["id"] for call in said["tool_calls"]], ["call_synthetic_001"])
                self.assertEqual(result["tool_call_id"], "call_synthetic_001")
                self.assertIn(REPLY_CALL, json.loads(told["content"])["context"]["calls_not_run"])
                self.assertNotIn("لحظة", json.dumps(transport.payloads[1]["messages"], ensure_ascii=False))

    def test_a_handoff_with_a_reply_beside_it_loses_no_fact(self):
        """Only the handoff's own text and its answers reach the customer."""
        handoff = tool_call(
            "handoff_to_reception",
            {"category": "customer_request", "reason": "r", "summary": "s", "missing_information": []},
        )
        for calls in ((handoff, reply_call()), (reply_call(), handoff)):
            action, sent, _gateway = self._ask(response(*calls))
            self.assertEqual((action.name, len(sent)), ("handoff_to_reception", 1))
            # Once something was read, the reply can hold a verified price that nobody would get.
            with self.assertRaises(GatewayError) as raised:
                self.make_gateway(FakeTransport())._parse_action(response(*calls), [{"outcome": "ok"}])
            self.assertEqual(raised.exception.reason, "handoff_beside_a_reply")
            self.assertIn("answers of handoff_to_reception", raised.exception.correction)

    def test_two_replies_in_one_answer_are_asked_for_again(self):
        """Taking one would lose what the other says."""
        two = response(reply_call("السعر كذا"), reply_call("والمدة كذا", "call_2"))
        action, sent, _gateway = self._ask(two, response(reply_call()))
        self.assertEqual(action, Reply("أهلاً بحضرتك"))
        self.assertIn("one reply", self._correction(sent))

    def test_a_line_break_that_came_as_letters_is_a_line_break(self):
        """Run 52969963347: 5 of 39 replies showed the customer a backslash and an n."""
        whole = "مواعيد العمل:\nفرع التجمع: من 10 لـ 10\n\nتحبي أحجزلك؟"
        for letters in (whole.replace("\n", r"\n"), whole.replace("\n", r"\r\n"), whole.replace("\n", r"\n", 1)):
            for answer in (response(reply_call(letters)), response(content=reply_call(letters)["function"]["arguments"])):
                with self.subTest(text=letters, called="tool_calls" in str(answer)):
                    action, sent, _gateway = self._ask(answer)
                    self.assertEqual((action.text, len(sent)), (whole, 1))
        self.assertEqual(self._after(r"السعر:\n{{price}}", ("quote_services", {"outcome": "ok"})).text, "السعر:\n{{price}}")
        # Any other backslash is what the model wrote, and letters alone are no words.
        self.assertEqual(self._ask(response(reply_call("جهاز A\\B")))[0].text, "جهاز A\\B")
        self.assertIn("no words", self._correction(self._ask(response(reply_call(r"\n\n")), response())[1]))

    def test_a_reply_without_words_is_asked_for_again(self):
        """Run 52684648673: 28 of 43 customer messages got an empty text that counted as a reply."""
        for silent in ("", "  \n", "...", "؟", "\u200f"):
            for bad in (response(reply_call(silent)), response(content=reply_call(silent)["function"]["arguments"])):
                with self.subTest(text=silent, called="tool_calls" in str(bad)):
                    action, sent, gateway = self._ask(bad, response(reply_call()))
                    self.assertEqual((action, gateway.form_corrected), (Reply("أهلاً بحضرتك"), True))
                    self.assertIn("call the tool", self._correction(sent))
        # A second one ends the turn, and the runtime then goes to reception.
        outcome, sent, _gateway = self._ask(response(reply_call("")), response(reply_call("")), response())
        self.assertEqual((outcome, len(sent)), ("schema_failure", 2))

    def test_a_short_reply_is_still_a_reply(self):
        gateway = self.make_gateway(FakeTransport())
        # The last one is an emoji that is newer than the tables of this Python.
        for text in ("تمام", "🌸", "{{proposal}}", "7", "\U0001faef"):
            self.assertEqual(gateway._parse_action(response(reply_call(text)), []).text, text)

    def test_a_call_with_blank_arguments_has_none(self):
        """A tool without parameters is often called like this over Chat Completions."""
        for blank in ("", "  ", None):
            call = tool_call()
            call["function"]["arguments"] = blank
            transport = FakeTransport(response(call))
            gateway = self.make_gateway(transport)
            with patch.object(gateway, "assert_isolated_eval_environment"):
                self.assertEqual(gateway.step({"language": "ar"}, []).arguments, {})
                gateway.step({"language": "ar"}, [{"outcome": "ok"}])
            said = transport.payloads[1]["messages"][2]
            self.assertEqual(json.loads(said["tool_calls"][0]["function"]["arguments"]), {})
        with self.assertRaises(GatewayError) as raised:
            self._arguments("quote_services", "")
        self.assertEqual(raised.exception.reason, "arguments_do_not_match_the_contract")

    def test_a_call_without_any_reasoning_is_accepted_and_replayed(self):
        gateway = self.make_gateway(FakeTransport(response(tool_call(), reasoning=None, reasoning_details=None)))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            action = gateway.step({"language": "ar"}, [])
        self.assertEqual((action.name, action.call_id), ("get_customer_context", "call_synthetic_001"))
        said, result = gateway._build_payload({"language": "ar"}, [{"outcome": "ok"}])["messages"][2:]
        self.assertEqual(set(said), {"role", "content", "tool_calls"})
        self.assertEqual(result, {"role": "tool", "tool_call_id": "call_synthetic_001", "content": '{"source":0,"outcome":"ok"}'})

    def test_the_instructions_name_what_the_runtime_sends(self):
        for name in ("context.catalog", "catalog.search_only", "context.now", "context.unconfirmed_booking", "context.earlier_messages_left_out", "grounding_rejection_reason", "form_rejection_reason", "Reply.update"):
            self.assertIn(name, INSTRUCTIONS)
        self.assertNotIn("grounding_regeneration", INSTRUCTIONS)

    def test_every_refused_answer_names_its_own_reason(self):
        call = tool_call()

        def answer(payload):
            return response(content=payload if isinstance(payload, str) else json.dumps(payload))

        def changed(**function):
            return response({**call, "function": {**call["function"], **function}})

        reply = {"text": "Hi", "claims": [], "update": None, "proposal_ref": None}
        claim = {"kind": "price", "source": 0, "placeholder": "{{price}}"}
        for reason, data in (
            ("message_missing", {}),
            ("message_missing", {"choices": []}),
            ("message_missing", {"choices": [{"message": None}]}),
            ("call_not_an_object", response(tool_calls="get_customer_context")),
            ("call_not_an_object", response("get_customer_context")),
            ("call_not_an_object", response({"id": "call_1"})),
            ("unknown_tool", changed(name="plan_cancellation")),
            ("call_id_missing", response({**call, "id": ""})),
            ("arguments_not_json", changed(arguments="{")),
            ("arguments_not_an_object", changed(arguments="[]")),
            ("arguments_do_not_match_the_contract", changed(arguments='{"workspace_id": "x"}')),
            ("no_answer", response(content="")),
            ("content_not_text", response(content=[{"type": "text", "text": "Hi"}])),
            ("reply_not_json", answer("Hi")),
            ("reply_keys", answer({"text": "Hi"})),
            ("reply_types", answer({**reply, "text": None})),
            ("claim_keys", answer({**reply, "claims": [{"kind": "price"}]})),
            ("claim_format", answer({**reply, "claims": [{**claim, "placeholder": "price"}]})),
            ("claim_without_a_tool_result", answer({**reply, "claims": [claim]})),
            ("task_update", answer({**reply, "update": {"goal": "refund"}})),
            ("proposal_ref", answer({**reply, "proposal_ref": " "})),
            ("reply_without_words", answer({**reply, "text": ""})),
            ("reply_without_words", response(reply_call("..."))),
            ("reply_not_json", response(tool_call(REPLY_CALL, "{"))),
            ("reply_keys", response(tool_call(REPLY_CALL, ""))),
            ("reply_keys", response(reply_call(price="x"))),
            ("claim_without_a_tool_result", response(reply_call(claims=[claim]))),
            ("several_replies", response(reply_call(), reply_call())),
            ("call_not_an_object", response(reply_call(), "get_customer_context")),
        ):
            with self.subTest(reason=reason):
                gateway = self.make_gateway(FakeTransport())
                with self.assertRaises(GatewayError) as raised:
                    gateway._parse_action(data, [])
                self.assertEqual((raised.exception.code, raised.exception.reason), ("schema_failure", reason))
                self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_a_refusal_of_the_model_is_the_reply(self):
        gateway = self.make_gateway(FakeTransport())
        self.assertEqual(gateway._parse_action(response(refusal="I cannot."), []), Reply("I cannot."))
        with self.assertRaises(GatewayError) as raised:
            gateway._parse_action(response(refusal=" "), [])
        self.assertEqual(raised.exception.reason, "no_answer")

    def test_an_omitted_unknown_value_becomes_null_and_nothing_else_is_repaired(self):
        """The contract says "null or omit" for a value the model does not know."""
        gateway = self.make_gateway(FakeTransport())

        def call(name, arguments):
            return gateway._parse_action(response(tool_call(name, arguments)), []).arguments

        self.assertEqual(
            call("quote_services", {"items": [{"service_ref": "service_a"}], "requested_date": "2026-12-31"}),
            {
                "branch_ref": None,
                "items": [{"service_ref": "service_a", "device_ref": None, "doctor_ref": None}],
                "requested_date": "2026-12-31",
                "requested_time": None,
                "package_device_declined": None,
            },
        )
        spoken = {"kind": "exact", "hour": 6, "minute": 0, "period": "unspecified"}
        found = call("find_availability", {"service_ref": "service_a", "requested_time": spoken})
        self.assertEqual(found["requested_time"], spoken)
        for name, arguments in (
            ("quote_services", {}),
            ("quote_services", {"items": [{"device_ref": None}]}),
            ("list_appointments", {"scope": "upcoming"}),
            ("get_package_status", {"include_offers": True}),
            ("find_availability", {"service_ref": "service_a", "requested_time": {"kind": "exact", "hour": 6}}),
            ("confirm_attendance", {"appointment_ref": "appointment_a"}),
            ("record_contact_preference", {"preference": "marketing_consent"}),
            ("quote_services", {"items": [{"service_ref": "service_a", "price_minor": 1}]}),
        ):
            with self.subTest(tool=name, arguments=arguments), self.assertRaises(GatewayError) as raised:
                call(name, arguments)
            self.assertEqual(raised.exception.reason, "arguments_do_not_match_the_contract")

    def test_the_booking_call_that_stopped_run_51342278311_is_read(self):
        """The model chose the right tool and values, but wrote the clock object as text."""
        gateway = self.make_gateway(FakeTransport())
        action = gateway._parse_action(response(tool_call("find_availability", REFUSED_IN_RUN_51342278311)), [])
        self.assertEqual(action.name, "find_availability")
        self.assertEqual(
            action.arguments,
            {
                "service_ref": "service_aa063c44c468f7b2",
                "branch_ref": "branch_0a8d50378b42abc8",
                "device_ref": None,
                "doctor_ref": None,
                "requested_date": "2026-12-31",
                "requested_time": {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"},
                "date_range": None,
                "package_device_declined": None,
            },
        )
        (record,) = gateway.drain_tool_call_records()
        self.assertEqual(record["arguments"], action.arguments)
        # The report shows that the value came as text, so the repair stays visible.
        self.assertEqual(record["read_from_text"], ["requested_time"])

    def test_the_booking_call_that_stopped_run_52046986199_is_read(self):
        """The same call with one more pair of quotes around the date."""
        gateway = self.make_gateway(FakeTransport())
        action = gateway._parse_action(response(tool_call("find_availability", REFUSED_IN_RUN_52046986199)), [])
        self.assertEqual(action.arguments["requested_date"], "2026-12-27")
        self.assertEqual(
            action.arguments["requested_time"], {"kind": "exact", "hour": 6, "minute": 0, "period": "unspecified"}
        )
        (record,) = gateway.drain_tool_call_records()
        self.assertEqual(record["read_from_text"], ["requested_date", "requested_time"])

    def test_any_plain_text_value_may_arrive_in_one_more_pair_of_quotes(self):
        find = {"service_ref": "service_a"}
        days = {"start_date": "2026-12-28", "end_date": "2026-12-31", "max_days": 4, "cursor": None}
        for name, others, field, value in (
            ("find_availability", find, "requested_date", "2026-12-31"),
            ("find_availability", find, "requested_time", "18:00"),
            ("find_availability", {}, "service_ref", "service_a"),
            ("find_availability", find, "branch_ref", "branch_a"),
            ("quote_services", {"items": [{"service_ref": "service_a"}]}, "requested_date", "2026-12-31"),
            ("list_appointments", {"max_results": 5}, "scope", "upcoming"),
        ):
            with self.subTest(tool=name, field=field):
                self.assertEqual(
                    self._arguments(name, {**others, field: json.dumps(value)}),
                    self._arguments(name, {**others, field: value}),
                )
        inside = json.dumps({**days, "start_date": json.dumps(days["start_date"])})
        self.assertEqual(self._arguments("find_availability", {**find, "date_range": inside})["date_range"], days)

    def _arguments(self, name, arguments):
        return self.make_gateway(FakeTransport())._parse_action(response(tool_call(name, arguments)), []).arguments

    def test_every_nested_argument_may_arrive_as_text(self):
        clock = {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"}
        days = {"start_date": "2026-12-28", "end_date": "2026-12-31", "max_days": 4, "cursor": None}
        find, plan = {"service_ref": "service_a"}, {"service_items": [{"service_ref": "service_a"}]}
        nested = [
            ("quote_services", {}, "items", [{"service_ref": "service_a", "device_ref": None, "doctor_ref": None}]),
            ("quote_services", {"items": [{"service_ref": "service_a"}]}, "requested_time", clock),
            ("find_availability", find, "requested_date", {"kind": "relative", "offset_days": 3}),
            ("find_availability", find, "requested_time", clock),
            ("find_availability", find, "requested_time", {"kind": "after", "anchor": clock}),
            ("find_availability", find, "date_range", days),
            ("find_availability", find, "date_range", {"kind": "from_today", "days": 7}),
            ("plan_booking", plan, "requested_time", clock),
            (
                "plan_booking",
                {},
                "service_items",
                [{"service_ref": "service_a", "device_ref": None, "doctor_preference_ref": None}],
            ),
            (
                "handoff_to_reception",
                {"category": "customer_request", "reason": "r", "summary": "s"},
                "missing_information",
                ["phone"],
            ),
            (
                "handoff_to_reception",
                {"category": "medical", "reason": "r", "summary": "s", "missing_information": []},
                "answers",
                [{"kind": "price", "source": 0}],
            ),
        ]
        for name, others, field, value in nested:
            with self.subTest(tool=name, field=field, value=value):
                sent = self._arguments(name, {**others, field: value})
                self.assertEqual(sent[field], value)
                self.assertEqual(self._arguments(name, {**others, field: json.dumps(value)}), sent)
        # One element, and one object inside another, may be text as well.
        item = json.dumps({"service_ref": "service_a"})
        self.assertEqual(
            self._arguments("quote_services", {"items": [item]}),
            self._arguments("quote_services", {"items": [{"service_ref": "service_a"}]}),
        )
        after = {"kind": "after", "anchor": json.dumps(clock)}
        self.assertEqual(
            self._arguments("find_availability", {**find, "requested_time": json.dumps(after)})["requested_time"],
            {"kind": "after", "anchor": clock},
        )

        # A new nested argument in any of the 13 tools has to be added above.
        def nests(schema):
            branches = schema.get("anyOf", [schema])
            return any(branch.get("type") in ("object", "array") for branch in branches)

        self.assertEqual(
            {(name, field) for name, _, field, _ in nested},
            {
                (tool["name"], field)
                for tool in load_contracts()["tools"]
                for field, schema in tool["input_schema"]["properties"].items()
                if nests(schema)
            },
        )

    def test_the_report_names_every_argument_that_came_as_text(self):
        clock = {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"}
        item = {"service_ref": "service_a"}
        for name, arguments, expected in (
            ("find_availability", {**item, "requested_time": {"kind": "after", "anchor": json.dumps(clock)}}, "requested_time"),
            ("quote_services", {"items": [item, json.dumps(item)]}, "items"),
            ("find_availability", {**item, "requested_time": clock, "requested_date": "2026-12-31"}, None),
            ("quote_services", {"items": [item]}, None),
        ):
            with self.subTest(tool=name, arguments=arguments):
                gateway = self.make_gateway(FakeTransport())
                gateway._parse_action(response(tool_call(name, arguments)), [])
                (record,) = gateway.drain_tool_call_records()
                self.assertEqual(record["read_from_text"], [expected] if expected else [])

    def test_reading_text_does_not_loosen_the_contract(self):
        clock = {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"}
        find = {"service_ref": "service_a"}
        refused = [
            ("find_availability", find, "requested_time", text)
            for text in (
                "6 pm",
                "6:00",
                "null",
                "6",
                "[]",
                "{",
                "",
                "[" * 100_000,
                json.dumps(json.dumps(clock)),
                json.dumps([clock]),
                json.dumps({**clock, "hour": 18}),
                json.dumps({**clock, "hour": "6"}),
                json.dumps({**clock, "period": "evening"}),
                json.dumps({**clock, "timezone": "UTC"}),
                json.dumps({"kind": "exact", "hour": 6, "minute": 0}),
                json.dumps({"kind": "after", "anchor": {**clock, "hour": 0}}),
            )
        ]
        refused += [
            # A range of times is a search. plan_booking takes one exact time.
            (
                "plan_booking",
                {"service_items": [{"service_ref": "service_a"}]},
                "requested_time",
                json.dumps({"kind": "after", "anchor": clock}),
            ),
            ("quote_services", {}, "items", "[]"),
            ("quote_services", {}, "items", json.dumps({"service_ref": "service_a"})),
            ("quote_services", {}, "items", json.dumps([{"service_ref": "service_a", "price_minor": 1}])),
            ("find_availability", find, "date_range", json.dumps({"kind": "from_today", "days": 30})),
            ("get_customer_context", {}, "workspace_id", json.dumps({"id": "x"})),
        ]
        # Quotes around a value do not make another value right, and they are taken off once.
        refused += [
            ("find_availability", find, field, text)
            for field, text in (
                ("requested_date", json.dumps("2026-02-30")),
                ("requested_date", json.dumps("31/12/2026")),
                ("requested_date", json.dumps("2026-12-31T18:00")),
                ("requested_date", json.dumps(" 2026-12-31")),
                ("requested_date", json.dumps("")),
                ("requested_date", json.dumps(json.dumps("2026-12-31"))),
                ("requested_date", "'2026-12-31'"),
                ("requested_date", "20261231"),
                ("requested_date", "null"),
                ("requested_time", json.dumps("25:00")),
                ("branch_ref", json.dumps("Nasr City")),
                ("branch_ref", "null"),
                ("package_device_declined", "true"),
                ("package_device_declined", json.dumps("true")),
            )
        ]
        for name, others, field, text in refused:
            with self.subTest(tool=name, field=field, text=text), self.assertRaises(GatewayError) as raised:
                self._arguments(name, {**others, field: text})
            self.assertEqual(raised.exception.reason, "arguments_do_not_match_the_contract")

    def test_words_that_look_like_json_stay_the_words_of_the_customer(self):
        for name, others, field in (
            ("search_clinic_knowledge", {"topic": None, "limit": 5}, "query"),
            ("plan_booking", {"service_items": [{"service_ref": "service_a"}]}, "customer_note"),
            (
                "handoff_to_reception",
                {"category": "customer_request", "reason": "r", "missing_information": []},
                "summary",
            ),
        ):
            for text in ('{"kind": "exact"}', '["a"]', "18:00", '"2026-12-31"', '"عايزة أختي معايا"'):
                with self.subTest(tool=name, field=field, text=text):
                    self.assertEqual(self._arguments(name, {**others, field: text})[field], text)
        at_six = self._arguments("find_availability", {"service_ref": "service_a", "requested_time": "18:00"})
        self.assertEqual(at_six["requested_time"], "18:00")

    def test_malformed_tool_arguments_fail_closed_after_known_cost_is_settled(self):
        transport = FakeTransport(response(tool_call("get_customer_context", {"workspace_id": "forbidden"})))
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(GatewayError, "schema_failure"),
        ):
            gateway.step({"language": "ar"}, [])

        # Asked for once more, refused again, and both are paid for.
        self.assertEqual(guard.unresolved_count, 0)
        self.assertEqual(guard.snapshot()["settled_requests"], 2)

    def test_usage_or_cost_that_is_missing_or_wrong_leaves_an_unresolved_reservation(self):
        for changed in (
            {"total_tokens": 999},
            {"prompt_tokens": None},
            {"cost": None},
            {"cost": -0.1},
            {"cost": float("nan")},
            {"cost": "free"},
            {"cost": True},
            # The bill of a provider key of our own is not in the cost.
            {"is_byok": True},
        ):
            with self.subTest(changed=changed):
                transport = FakeTransport(response(usage={**USED, **changed}))
                guard = SpendGuard("0.10")
                gateway = self.make_gateway(transport, guard)
                with (
                    patch.object(gateway, "assert_isolated_eval_environment"),
                    self.assertRaisesRegex(GatewayError, "usage_missing"),
                ):
                    gateway.step({"language": "ar"}, [])
                self.assertEqual(guard.unresolved_count, 1)
                with self.assertRaises(SpendGuardError):
                    guard.reserve(max_input_tokens=100, max_output_tokens=100)

    def test_a_charge_above_the_reservation_stops_the_run(self):
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(FakeTransport(response(usage={**USED, "cost": 0.05})), guard)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(GatewayError, "budget_guard"),
        ):
            gateway.step({"language": "ar"}, [])
        self.assertEqual(guard.snapshot()["unresolved_reservations"][0]["reason"], "actual_cost_exceeded_reservation")

    def test_a_doubtful_count_of_reasoning_tokens_does_not_stop_a_run(self):
        action, _sent, gateway = self._ask(
            response(usage={**USED, "completion_tokens_details": {"reasoning_tokens": 31}})
        )
        self.assertEqual(action.name, "get_customer_context")
        (row,) = gateway.drain_usage_records()
        self.assertEqual((row["status"], row["usage"]["reasoning_tokens"]), ("settled", None))

    def test_the_provider_that_served_the_request_is_named(self):
        available = [{"provider": "Baidu", "selected": False}, {"provider": "ModelRun", "selected": True}]
        routed = {**response(), "openrouter_metadata": {"attempt": 2, "endpoints": {"available": available}}}
        unnamed = response()
        del unnamed["provider"]
        for answer, provider in ((response(), "Cheapest"), (routed, "ModelRun"), (unnamed, None)):
            _action, _sent, gateway = self._ask(answer)
            self.assertEqual(gateway.drain_usage_records()[0]["provider"], provider)

    def _post(self, *answers, key="synthetic-key"):
        """One step over the real HTTP path, with httpx.stream replaced."""
        waiting, posted = list(answers), []

        def stream(method, url, **request):
            posted.append((url, request))
            self.assertEqual(method, "POST")
            return nullcontext(waiting.pop(0))

        gateway = self.make_gateway(None)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            patch.dict("os.environ", {"OPENROUTER_API_KEY": key}),
            patch("app.agent_v3.model_gateway.httpx.stream", stream),
        ):
            try:
                outcome = gateway.step({"language": "ar"}, [])
            except GatewayError as exc:
                outcome = exc.code
        return outcome, posted, gateway

    def test_the_request_goes_to_openrouter_with_the_key_in_its_header_only(self):
        action, ((url, request),), _gateway = self._post(httpx.Response(200, json=response()))
        self.assertEqual(action.name, "get_customer_context")
        self.assertEqual(url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(request["headers"]["Authorization"], "Bearer synthetic-key")
        self.assertEqual(request["headers"]["X-OpenRouter-Metadata"], "enabled")
        self.assertNotIn("synthetic-key", json.dumps(request["json"], ensure_ascii=False))

    def test_a_missing_key_sends_and_reserves_nothing(self):
        outcome, posted, gateway = self._post(key="")
        self.assertEqual((outcome, posted), ("missing_api_key", []))
        self.assertEqual(gateway.spend_guard.snapshot()["reserved_cost_usd"], "0")

    def test_blank_bytes_do_not_keep_a_slow_request_alive(self):
        class Waiting:
            status_code = 200

            def __init__(self, byte):
                self.byte, self.read = byte, 0

            def iter_bytes(self):
                for self.read in range(1, 1_000):
                    yield self.byte

        # Each byte takes 25 seconds. An answer that has begun may take twice as long, and no more.
        for byte, read in ((b" ", 3), (b"{", 5)):
            with self.subTest(byte=byte):
                clock, slow = iter(range(0, 100_000, 25)), Waiting(byte)
                with patch("app.agent_v3.model_gateway.time.monotonic", lambda clock=clock: next(clock)):
                    outcome, _posted, gateway = self._post(slow)
                self.assertEqual((outcome, gateway.spend_guard.unresolved_count, slow.read), ("timeout", 1, read))
                self.assertEqual(gateway.drain_usage_records()[0]["http_status"], 200)

    def test_an_answer_that_ends_late_is_still_used_and_paid(self):
        body = json.dumps(response()).encode()

        class Late:
            status_code = 200

            def iter_bytes(self):
                yield from (b"  ", body[:50], body[50:])

        clock = iter(range(0, 1_000, 40))
        with patch("app.agent_v3.model_gateway.time.monotonic", lambda: next(clock)):
            action, _posted, gateway = self._post(Late())
        self.assertEqual((action.name, gateway.spend_guard.unresolved_count), ("get_customer_context", 0))

    def test_an_error_inside_the_answer_is_kept_too(self):
        failed = response(finish="error")
        failed["choices"][0]["error"] = {"code": 502, "message": "Upstream failed"}
        outcome, _sent, gateway = self._ask(failed)
        (row,) = gateway.drain_usage_records()
        self.assertEqual((outcome, row["status"]), ("provider_incomplete", "settled"))
        self.assertIn("Upstream failed", row["provider_message"])

    def test_a_failed_request_keeps_the_reason_of_the_provider_for_the_report(self):
        """Without it, a first run on another provider would say only that something failed."""
        error = {"code": 404, "message": "No endpoints found", "metadata": {"provider_name": "Baidu", "raw": "bad schema"}}
        for answer, status, said in (
            (httpx.Response(404, json={"error": error, "user_id": "user_private"}), 404, "bad schema"),
            (httpx.Response(200, json={"error": error}), 200, "No endpoints found"),
            (httpx.Response(502, text="<html>"), 502, None),
        ):
            with self.subTest(status=status):
                outcome, _posted, gateway = self._post(answer)
                self.assertEqual((outcome, gateway.spend_guard.unresolved_count), ("provider_error", 1))
                (row,) = gateway.drain_usage_records()
                self.assertEqual(row["http_status"], status)
                if said is None:
                    self.assertIsNone(row["provider_message"])
                else:
                    self.assertIn(said, row["provider_message"])
                    self.assertNotIn("user_private", row["provider_message"])

    def test_timeout_is_unresolved_and_does_not_retry(self):
        transport = FakeTransport(error=httpx.TimeoutException("synthetic timeout"))
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(GatewayError, "timeout"),
        ):
            gateway.step({"language": "ar"}, [])

        self.assertEqual(len(transport.payloads), 1)
        self.assertEqual(guard.unresolved_count, 1)
        record = gateway.drain_usage_records()[0]
        self.assertEqual(record["status"], "unresolved")
        self.assertNotIn("synthetic timeout", json.dumps(record))

    def test_provider_model_mismatch_and_incomplete_response_are_rejected(self):
        for name in MODEL_NAMES:
            self.assertIsInstance(self._ask(response(model=name))[0], Call)
        for model, finish, expected in [
            ("unexpected-model", None, "provider_model_mismatch"),
            (MODEL_ID, "error", "provider_incomplete"),
        ]:
            with self.subTest(expected=expected):
                guard = SpendGuard("0.10")
                gateway = self.make_gateway(
                    FakeTransport(response(model=model, finish=finish)),
                    guard,
                )
                with (
                    patch.object(gateway, "assert_isolated_eval_environment"),
                    self.assertRaisesRegex(GatewayError, expected),
                ):
                    gateway.step({"language": "ar"}, [])
                self.assertEqual(guard.unresolved_count, 0)
                self.assertEqual(guard.snapshot()["settled_requests"], 1)

    def _cut(self):
        return response(content='{"text": "', finish="length")

    def _ask(self, *answers, guard=None):
        """The outcome of one step, and what was sent for it."""
        waiting, sent = list(answers), []

        def transport(payload):
            sent.append(deepcopy(payload))
            return waiting.pop(0)

        gateway = self.make_gateway(transport, guard)
        with patch.object(gateway, "assert_isolated_eval_environment"):
            try:
                outcome = gateway.step({"language": "ar"}, [])
            except GatewayError as exc:
                outcome = exc.code
        return outcome, sent, gateway

    def test_an_answer_cut_at_the_limit_is_asked_for_once_more(self):
        guard = SpendGuard("0.10")
        action, sent, gateway = self._ask(self._cut(), response(), guard=guard)
        self.assertEqual(action.name, "get_customer_context")
        # The same question, and nothing of the cut answer. Its thinking took the room of the reply.
        self.assertEqual([payload.pop("reasoning") for payload in sent], [{"effort": "low"}, {"effort": "none"}])
        self.assertEqual(sent[0], sent[1])
        self.assertEqual((guard.snapshot()["settled_requests"], guard.unresolved_count), (2, 0))
        self.assertEqual([row["cut_off"] for row in gateway.drain_usage_records()], [True, False])

    def test_the_rest_of_the_turn_stays_without_thinking(self):
        """A cut answer has one try in a turn, so another one that thinks to the limit would end it."""
        answers, sent = [self._cut(), response(), response(reply_call())], []
        gateway = self.make_gateway(lambda payload: sent.append(deepcopy(payload)) or answers.pop(0))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            gateway.step({"language": "ar"}, [])
            gateway.step({"language": "ar"}, [{"outcome": "ok"}])
        self.assertEqual([payload["reasoning"]["effort"] for payload in sent], ["low", "none", "none"])

    def test_an_answer_that_used_all_its_room_was_cut_whatever_the_provider_says(self):
        """The arguments stop in the middle, and the finish reason is the one of a whole call."""
        gateway = self.make_gateway(FakeTransport())
        full = {**USED, "completion_tokens": gateway.max_output_tokens, "total_tokens": 100 + gateway.max_output_tokens}
        broken = response(tool_call(REPLY_CALL, '{"text": "عندنا جلسات كتير'), usage=full)
        action, sent, gateway = self._ask(broken, response())
        self.assertEqual((action.name, gateway.form_corrected), ("get_customer_context", False))
        self.assertEqual(sent[1]["messages"], sent[0]["messages"])
        self.assertEqual(sent[1]["reasoning"], {"effort": "none"})
        self.assertEqual([row["used_all_its_room"] for row in gateway.drain_usage_records()], [True, False])
        for blank in (tool_call(REPLY_CALL, ""), tool_call("find_availability", "")):
            sent = self._ask(response(blank, usage=full), response())[1]
            self.assertEqual(sent[1]["reasoning"], {"effort": "none"})
        # A whole answer keeps its own correction, and a good one is used.
        wrong = {**self._wrong(), "usage": full}
        self.assertIn("requested_date", self._correction(self._ask(wrong, response())[1]))
        whole = response(reply_call("تمام"), usage=full)
        outcome, sent, _gateway = self._ask(whole, response())
        self.assertEqual((outcome.text, len(sent)), ("تمام", 1))

    def test_a_correction_of_the_form_still_thinks(self):
        _action, sent, _gateway = self._ask(self._wrong(), response())
        self.assertEqual([payload["reasoning"] for payload in sent], [{"effort": "low"}] * 2)

    def _after(self, content, *ran):
        """What the gateway reads from this text after these calls and their outcomes."""
        gateway = self.make_gateway(FakeTransport())
        gateway._ran = [name for name, _result in ran]
        return gateway._parse_action(response(content=content), [result for _name, result in ran])

    def test_plain_text_with_a_placeholder_is_a_reply(self):
        """Run 52744182252: 7 of 106 answers were whole replies that no call carried."""
        ok = {"outcome": "ok"}
        planned = {"outcome": "ok", "data": {"proposal": {"proposal_ref": "proposal_a"}}}
        context, quote = ("get_customer_context", ok), ("quote_services", ok)
        reply = self._after("السعر {{price}}\n\nتحبي تحجزي؟", context, quote)
        self.assertEqual(reply.text, "السعر {{price}}\n\nتحبي تحجزي؟")
        self.assertEqual([(c.kind, c.source, c.placeholder) for c in reply.claims], [("price", 1, "{{price}}")])
        self.assertEqual((reply.update, reply.proposal_ref), (None, None))
        both = self._after("العروض:\n{{package_offers}}\n{{branch_hours}}", ("search_clinic_knowledge", ok), ("get_package_status", ok))
        self.assertEqual({(c.kind, c.source) for c in both.claims}, {("package_offers", 1), ("branch_hours", 0)})
        self.assertEqual(self._after("السعر:\n{{price}}\nلجلسة CO2", quote).claims[0].source, 0)
        reply = self._after("تمام:\n{{proposal}}", ("find_availability", ok), quote, ("plan_booking", planned))
        self.assertEqual((reply.claims, reply.proposal_ref), ((), "proposal_a"))

    def test_plain_text_that_says_what_a_quote_holds_is_a_reply(self):
        """Runs 52756821628 and 52969963347: three right answers held the number itself and no placeholder."""
        ok = {"outcome": "ok"}
        quote = ("quote_services", self._quoted((180000, 60)))
        two = ("quote_services", self._quoted((180000, 60), (120000, 45)))
        for text, *ran in (
            ("الهيدرافيشل بـ 1800 جنيه، تحبي أحجزلك؟", quote),
            ("الجلسة بـ ١٨٠٠ جنيه", ("get_customer_context", ok), quote),
            ("الجلسة بـ 1,800 جنيه", quote),
            ("الجلسة بـ 1800ج", quote),
            ("El session b 1800 EGP، تحبي أحجزلك ميعاد في فرع مدينة نصر؟", quote),
            ("الجلسة بتاخد 60 دقيقة", quote),
            ("الأول 60 دقيقة والتاني 45 دقيقة", two),
            ("الجلسة بتاخد 60 دقيقة", quote, ("search_clinic_knowledge", ok)),
        ):
            with self.subTest(text):
                self.assertEqual(self._after(text, *ran), Reply(text))

    @staticmethod
    def _quoted(*quotes):
        return {"outcome": "ok", "data": {"quotes": [{"price_minor": price, "duration_minutes": length} for price, length in quotes]}}

    def test_plain_text_that_proves_nothing_is_asked_for_again(self):
        ok = {"outcome": "ok"}
        quote, covered = ("quote_services", self._quoted((180000, 60))), ("quote_services", self._quoted((None, 60)))
        two = ("quote_services", self._quoted((180000, 60), (120000, 45)))
        for why, text, *ran in (
            ("a promise", "لحظة أشوف لك السعر", quote),
            ("a promise with the customer's hour", "لحظة أشوف لك الساعة 6", quote),
            ("a promise with an hour like the length", "لحظة أشوف لك مواعيد الساعة 6:45", two),
            ("a promise with a date like the length", "لحظة أشوف لك 45/1", two),
            ("a promise with a count like the length", "لحظة أشوف لك 60 ميعاد", quote),
            ("the length read as a price", "الجلسة بـ 60 جنيه", quote),
            ("another number", "الجلسة بـ 1900 جنيه", quote),
            ("a part of the number", "الجلسة بـ 11800 جنيه", quote),
            ("the number has no price behind it", "الجلسة بـ 1800 جنيه", covered),
            ("the quote was refused", "الجلسة بـ 1800 جنيه", ("quote_services", {"outcome": "conflict", "data": None})),
            ("nothing was priced", "الجلسة بـ 1800 جنيه", ("get_customer_context", ok)),
            ("the open booking would be lost", "الجلسة بـ 1800 جنيه", ("find_availability", ok), quote),
            ("the booking would have no button", "الجلسة بـ 1800 جنيه", quote, ("plan_booking", ok)),
            ("a plan in English", "The session is 1800 EGP. I will answer now.", quote),
            ("a call written as text", "<invoke>الجلسة بـ 1800 جنيه</invoke>", quote),
        ):
            with self.subTest(why), self.assertRaises(GatewayError) as raised:
                self._after(text, *ran)
            self.assertEqual(raised.exception.reason, "reply_not_json")
        with patch.object(model_gateway.settings, "agent_v3_model_writes_numbers", False), self.assertRaises(GatewayError):
            self._after("الجلسة بـ 1800 جنيه", quote)

    def test_other_plain_text_is_no_reply(self):
        ok = {"outcome": "ok"}
        planned = {"outcome": "ok", "data": {"proposal": {"proposal_ref": "proposal_a"}}}
        quote, plan = ("quote_services", ok), ("plan_booking", planned)
        for why, content, ran in (
            ("a promise", "لحظة أشوف لك السعر", [quote]),
            ("nothing was looked up", "السعر {{price}}", []),
            ("two results could hold it", "السعر {{price}}", [quote, quote]),
            ("no result can hold it", "{{appointments}}", [quote]),
            ("no such fact", "{{refund}}", [quote]),
            ("only a press says it", "{{booking_confirmed}}", [("execute_proposal", ok)]),
            ("the open booking would be lost", "{{window}}", [("find_availability", ok)]),
            ("two plans", "{{proposal}}", [plan, plan]),
            ("the plan was refused", "{{proposal}}", [("plan_booking", {"outcome": "conflict", "data": None})]),
            ("a call written as text", '<｜DSML｜ invoke name="reply_to_customer">{{price}}</｜DSML｜ invoke>', [quote]),
            ("thinking", "</think>السعر {{price}}", [quote]),
            ("a plan in English", "The quote is ready. I will give {{price}} and ask.", [quote]),
            ("a plan in English before it", "I will answer now.\n\nأسعار الجلسات عندنا لحضرتك:\n{{price}}\nتحبي ميعاد؟", [quote]),
            ("the booking would have no button", "تمام، الجلسة {{coverage}} واضغطي على الزر", [plan]),
            ("the price of an offer reads like it", "الباقة بـ {{price}}", [("get_package_status", ok), quote]),
            ("the hour of a visit reads like it", "ميعادك {{time}}", [("list_appointments", ok), plan]),
            ("broken JSON", '{"text": "السعر {{price}}"', [quote]),
            ("a block of code", "```\nالسعر {{price}}\n```", [quote]),
        ):
            with self.subTest(why=why), self.assertRaises(GatewayError) as raised:
                self._after(content, *ran)
            self.assertEqual(raised.exception.reason, "reply_not_json")

    def test_plain_text_that_used_all_its_room_is_no_reply(self):
        """It may stop in the middle of a sentence, and nothing in plain text shows that."""
        gateway = self.make_gateway(FakeTransport())
        gateway._ran = ["quote_services"]
        full = {**USED, "completion_tokens": gateway.max_output_tokens, "total_tokens": 100 + gateway.max_output_tokens}
        with self.assertRaises(GatewayError) as raised:
            gateway._parse_action(response(content="السعر {{price}}\nولو حابة تعرفي عن الباق", usage=full), [{"outcome": "ok"}])
        self.assertEqual(raised.exception.reason, "reply_not_json")

    def test_each_result_says_its_own_number(self):
        """A claim names its result by number. In 29 of 129 saved claims the model had counted wrong."""
        answers = [response(tool_call("get_customer_context", {}, f"call_{number}")) for number in range(3)]
        sent = []

        def transport(payload):
            sent.append(json.loads(json.dumps(payload)))
            return answers.pop(0)

        gateway = self.make_gateway(transport)
        results = []
        with patch.object(gateway, "assert_isolated_eval_environment"):
            for _step in range(3):
                gateway.step({"language": "ar"}, results)
                results.append({"outcome": "ok", "data": {"items": []}})
        read = [json.loads(message["content"]) for message in sent[-1]["messages"] if message["role"] == "tool"]
        self.assertEqual([result.pop("source") for result in read], [0, 1])
        self.assertEqual(read, results[:2])
        self.assertTrue(all("source" not in result for result in results))

    def test_the_one_result_that_can_hold_a_fact(self):
        ok, refused = {"outcome": "ok"}, {"outcome": "not_found", "data": None}
        doctors = {"outcome": "ok", "data": {"items": [{"kind": "doctor", "summary": "أحمد"}]}}
        text = {"outcome": "ok", "data": {"items": [{"kind": "clinic_info", "summary": "الباقة بـ 900 جنيه"}]}}
        search, quote, look = "search_clinic_knowledge", "quote_services", "find_availability"
        for why, kind, ran, results, expected in (
            ("a list of doctors has no price", "price", [search, quote], [doctors, ok], 1),
            ("the clinic's text can hold one", "price", [search, quote], [text, ok], None),
            ("an offer has one too", "price", ["get_package_status", quote], [ok, ok], None),
            ("a refused quote holds nothing", "price", [quote, quote], [refused, ok], 1),
            ("both hold one", "price", [quote, quote], [ok, ok], None),
            ("a lookup that found nothing says so", "window", [look, look], [{"outcome": "not_available"}, ok], None),
            ("a lookup that asked back shows no times", "window", [look, look], [{"outcome": "needs_clarification"}, ok], 1),
        ):
            with self.subTest(why):
                self.assertEqual(model_gateway.only_source(kind, ran, results), expected)

    def test_every_claim_has_the_tools_that_can_hold_it(self):
        tools = model_gateway.CLAIM_TOOLS
        self.assertEqual(set(tools), set(CLAIM_KINDS) - {"booking_confirmed"})
        self.assertTrue(all(names and names <= SUPPORTED_TOOL_NAMES for names in tools.values()))
        self.assertTrue(model_gateway.holds_no_claim("get_customer_context"))
        self.assertFalse(any(map(model_gateway.holds_no_claim, set().union(*tools.values()))))

    def test_a_second_cut_answer_ends_the_turn(self):
        outcome, sent, _gateway = self._ask(self._cut(), self._cut(), response())
        self.assertEqual((outcome, len(sent)), ("provider_incomplete", 2))

    def test_the_second_request_is_used_once_in_a_turn(self):
        again = [self._cut(), response(), self._cut(), response()]
        gateway = self.make_gateway(lambda _payload: again.pop(0))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            gateway.step({"language": "ar"}, [])
            with self.assertRaisesRegex(GatewayError, "provider_incomplete"):
                gateway.step({"language": "ar"}, [{"outcome": "ok"}])

    def test_an_answer_stopped_for_another_reason_is_not_repeated(self):
        for stopped in (response(finish="content_filter"), response(finish="error"), {**response(), "choices": []}):
            outcome, sent, _gateway = self._ask(stopped, response())
            self.assertEqual((outcome, len(sent)), ("provider_incomplete", 1))

    def test_the_second_request_never_passes_the_ceiling(self):
        # Room for one worst case. What the first request really cost leaves too little for another.
        worst = SpendGuard("4.50")._worst_case_cost(PILOT_INPUT_LIMIT, 256)
        guard = SpendGuard(worst)
        outcome, sent, _gateway = self._ask(self._cut(), response(), guard=guard)
        self.assertEqual((outcome, len(sent)), ("budget_guard", 1))
        self.assertLessEqual(guard.actual_cost_usd, guard.ceiling_usd)

    def _wrong(self, name="find_availability", **arguments):
        """A call whose form the contract refuses."""
        sent = arguments or {"service_ref": "service_a", "requested_date": "بكرة يا نورا"}
        return response(tool_call(name, sent))

    @staticmethod
    def _correction(sent):
        """What the second request adds to the first."""
        first, second = (payload["messages"] for payload in sent)
        assert second[:-1] == first
        assert {**sent[0], "messages": None} == {**sent[1], "messages": None}
        assert second[-1]["role"] == "user"
        return json.loads(second[-1]["content"])["context"]["form_rejection_reason"]

    def test_an_answer_with_a_wrong_form_is_asked_for_once_more(self):
        """BL-A27. The model reads the field and the rule, and nothing of the refused answer."""
        guard = SpendGuard("0.10")
        action, sent, gateway = self._ask(self._wrong(), response(), guard=guard)
        self.assertEqual(action.name, "get_customer_context")
        said = self._correction(sent)
        for part in ("find_availability", "requested_date", "YYYY-MM-DD"):
            self.assertIn(part, said)
        for private in ("بكرة", "نورا", "service_a"):
            self.assertNotIn(private, json.dumps(sent[1]["messages"], ensure_ascii=False))
        self.assertEqual((guard.snapshot()["settled_requests"], guard.unresolved_count), (2, 0))
        self.assertEqual([row["form_correction"] for row in gateway.drain_usage_records()], [False, True])
        self.assertEqual([call["name"] for call in gateway.drain_tool_call_records()], ["get_customer_context"])

    def test_a_field_name_that_the_model_made_up_is_not_repeated(self):
        for arguments in ({"01001234567": 1}, {"items": [{"service_ref": "service_a", "سارة": 1}]}):
            name = "quote_services" if "items" in arguments else "get_customer_context"
            _action, sent, _gateway = self._ask(self._wrong(name, **arguments), response())
            said = self._correction(sent)
            self.assertIn(name, said)
            self.assertFalse("0100" in said or "سارة" in said, said)
        made_up = response(tool_call("book_for_sara"))
        self.assertNotIn("sara", self._correction(self._ask(made_up, response())[1]))

    def test_a_second_wrong_form_ends_the_turn(self):
        outcome, sent, gateway = self._ask(self._wrong(), self._wrong(), response())
        self.assertEqual((outcome, len(sent)), ("schema_failure", 2))
        self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_only_what_the_model_wrote_is_asked_for_again(self):
        call = tool_call()
        for bad, requests in (
            (response(tool_call("plan_cancellation")), 2),
            (response(tool_call(arguments="{")), 2),
            (response(content=""), 2),
            (response(content="Hi"), 2),
            # The provider writes these, so asking the model again says nothing to it.
            (response({**call, "id": ""}), 1),
            (response("get_customer_context"), 1),
            (response(content=[{"type": "text", "text": "Hi"}]), 1),
        ):
            with self.subTest(message=str(bad["choices"])[:160]):
                self.assertEqual(len(self._ask(bad, bad, response())[1]), requests)

    def test_a_cut_answer_leaves_the_correction_of_a_form(self):
        """BL-A37. Each of the two has one try of its own in a turn, in either order."""
        for first, second, efforts, corrections in (
            (self._cut(), self._wrong(), ["low", "none", "none"], [False, False, True]),
            (self._wrong(), self._cut(), ["low", "low", "none"], [False, True, False]),
        ):
            action, sent, gateway = self._ask(first, second, response())
            self.assertEqual((action.name, gateway.form_corrected), ("get_customer_context", True))
            self.assertEqual([payload["reasoning"]["effort"] for payload in sent], efforts)
            self.assertEqual([row["form_correction"] for row in gateway.drain_usage_records()], corrections)
            # What the last request asks still holds the rule that the wrong answer broke.
            self.assertIn("requested_date", json.loads(sent[2]["messages"][-1]["content"])["context"]["form_rejection_reason"])

    def test_the_two_tries_of_a_turn_may_come_in_two_steps(self):
        answers, sent = [self._cut(), response(), self._wrong(), response(reply_call())], []
        gateway = self.make_gateway(lambda payload: sent.append(deepcopy(payload)) or answers.pop(0))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            gateway.step({"language": "ar"}, [])
            self.assertEqual(gateway.step({"language": "ar"}, [{"outcome": "ok"}]).text, "أهلاً بحضرتك")
        self.assertEqual(len(sent), 4)

    def test_neither_try_comes_twice(self):
        for third in (self._cut(), self._wrong()):
            for first, second in ((self._cut(), self._wrong()), (self._wrong(), self._cut())):
                outcome, sent, _gateway = self._ask(first, second, third, response())
                self.assertEqual(len(sent), 3)
                self.assertIn(outcome, ("provider_incomplete", "schema_failure"))

    def test_the_two_tries_never_pass_the_ceiling(self):
        # One worst case, and what one request really cost. So the second has room, and the third has none.
        worst = SpendGuard("4.50")._worst_case_cost(PILOT_INPUT_LIMIT, 256)
        guard = SpendGuard(worst + Decimal(str(USED["cost"])))
        outcome, sent, _gateway = self._ask(self._cut(), self._wrong(), response(), guard=guard)
        self.assertEqual((outcome, len(sent)), ("budget_guard", 2))
        self.assertLessEqual(guard.actual_cost_usd, guard.ceiling_usd)

    def test_a_correction_never_comes_beside_a_refused_reply(self):
        """BL-A27. The two share one try. A cut answer keeps its own beside both."""
        for bad, requests in ((self._wrong(), 1), (self._cut(), 2)):
            transport = FakeTransport(bad)
            gateway = self.make_gateway(transport)
            with patch.object(gateway, "assert_isolated_eval_environment"), self.assertRaises(GatewayError):
                gateway.step({"language": "ar", "grounding_rejection_reason": "why"}, [])
            self.assertEqual((len(transport.payloads), gateway.form_corrected), (requests, False))

    def test_a_correction_names_every_problem_and_the_exact_rule(self):
        item = {"service_ref": "service_a"}
        said = self._correction(self._ask(self._wrong("quote_services", item=[item]), response())[1])
        self.assertIn("missing required properties ['items']", said)
        self.assertIn("only the properties", said)
        said = self._correction(self._ask(self._wrong(service_ref="ليزر", requested_date="بكرة"), response())[1])
        self.assertIn("arguments.service_ref: value does not match the pattern ^[a-z][a-z0-9]*_[A-Za-z0-9_-]{1,48}$", said)
        self.assertIn("arguments.requested_date", said)
        items = [{"service_ref": "ليزر"}, {"service_ref": "تنظيف"}]
        said = self._correction(self._ask(self._wrong("quote_services", items=items), response())[1])
        self.assertTrue("items[0].service_ref" in said and "items[1].service_ref" in said, said)

    def test_a_second_try_that_is_lost_is_marked_in_the_usage(self):
        def transport(_payload, sent=[]):  # noqa: B006
            sent.append(1)
            if len(sent) > 1:
                raise RuntimeError("lost")
            return self._wrong()

        gateway = self.make_gateway(transport)
        with patch.object(gateway, "assert_isolated_eval_environment"), self.assertRaises(GatewayError):
            gateway.step({"language": "ar"}, [])
        rows = gateway.drain_usage_records()
        self.assertEqual([(row["status"], row["form_correction"]) for row in rows], [("settled", False), ("unresolved", True)])

    def test_the_second_try_is_used_once_in_a_turn(self):
        answers = [self._wrong(), response(), self._wrong(), response()]
        gateway = self.make_gateway(lambda _payload: answers.pop(0))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            gateway.step({"language": "ar"}, [])
            self.assertTrue(gateway.form_corrected)
            # The rule was for one request. The newest answer is now a good one.
            later = gateway._build_payload({"language": "ar"}, [{"outcome": "ok"}])["messages"][1:]
            self.assertNotIn("form_rejection_reason", json.dumps(later))
            with self.assertRaisesRegex(GatewayError, "schema_failure"):
                gateway.step({"language": "ar"}, [{"outcome": "ok"}])

    def test_a_correction_keeps_to_the_ceiling_and_to_the_input_limit(self):
        worst = SpendGuard("4.50")._worst_case_cost(PILOT_INPUT_LIMIT, 256)
        outcome, sent, _gateway = self._ask(self._wrong(), response(), guard=SpendGuard(worst))
        self.assertEqual((outcome, len(sent)), ("budget_guard", 1))
        sent = []
        gateway = self.make_gateway(lambda payload: sent.append(payload) or self._wrong())
        payload = gateway._build_payload({"language": "ar"}, [])
        size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
        full = self._used(size)
        gateway = self.make_gateway(lambda payload: sent.append(payload) or {**self._wrong(), "usage": full})
        gateway.max_input_tokens = size + 10
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(GatewayError, "schema_failure"),
        ):
            gateway.step({"language": "ar"}, [])
        self.assertEqual(len(sent), 1)

    def _steps(self, gateway, *results):
        """The requests of one turn, each after one more tool result."""
        context = {"language": "ar"}
        with patch.object(gateway, "assert_isolated_eval_environment"):
            for count in range(len(results) + 1):
                action = gateway.step(context, list(results[:count]))
        return action

    @staticmethod
    def _used(input_tokens, output_tokens=30):
        total = input_tokens + output_tokens
        return {"prompt_tokens": input_tokens, "completion_tokens": output_tokens, "total_tokens": total, "cost": 0.0001}

    def test_what_was_sent_counts_as_the_provider_measured_it(self):
        """Bytes are several times the tokens. A turn of small steps is not stopped by them."""
        sent, limits = [], []
        guard = SpendGuard("0.10")
        reserve = guard.reserve
        guard.reserve = lambda **limit: limits.append(limit["max_input_tokens"]) or reserve(**limit)

        def transport(payload):
            sent.append(payload)
            if len(sent) == 1:
                gateway.max_input_tokens = gateway._size(payload) + 1_000
            answer = self._wrong() if len(sent) == 9 else response()
            return {**answer, "usage": self._used(10_000 + 300 * len(sent))}

        gateway = self.make_gateway(transport, guard)
        action = self._steps(gateway, *({"outcome": "ok", "data": "س" * 400} for _ in range(9)))
        self.assertEqual(action.name, "get_customer_context")
        # Ten requests, and the ninth got its second try although it is over the limit in bytes.
        self.assertEqual((len(sent), gateway.form_corrected), (11, True))
        self.assertGreater(gateway._size(sent[8]), gateway.max_input_tokens)
        # The worst case is reserved for every request, as before.
        self.assertEqual(limits, [PILOT_INPUT_LIMIT] + [gateway.max_input_tokens] * 10)
        self.assertEqual((guard.snapshot()["settled_requests"], guard.unresolved_count), (11, 0))

    def test_a_request_that_can_be_too_large_is_not_sent(self):
        size = self.make_gateway(response())
        size = size._size(size._build_payload({"language": "ar"}, []))
        limit = size + 100  # In bytes, every second request is over it.
        for used, result, reaches in (
            # What is new is large by itself, or the turn was already near the limit.
            (self._used(100), "x" * limit, False),
            (self._used(limit - 2_000), "x" * 2_000, False),
            # The answer goes back too.
            (self._used(limit - 2_000, 1_900), "x", False),
            (self._used(limit - 2_000, 100), "x", True),
        ):
            sent = []
            gateway = self.make_gateway(lambda payload, sent=sent, used=used: sent.append(payload) or response(usage=used))
            gateway.max_input_tokens, gateway.max_output_tokens = limit, 2_000
            if reaches:
                self._steps(gateway, {"outcome": "ok", "data": result})
            else:
                with self.assertRaisesRegex(GatewayError, "input_limit_exceeded"):
                    self._steps(gateway, {"outcome": "ok", "data": result})
            self.assertEqual(len(sent), 2 if reaches else 1)

    def test_nothing_is_measured_before_the_first_request(self):
        sent = []
        gateway = self.make_gateway(lambda payload: sent.append(payload) or response())
        gateway.max_input_tokens = 1_000
        with self.assertRaisesRegex(GatewayError, "input_limit_exceeded"):
            self._steps(gateway)
        self.assertEqual(sent, [])

    def test_a_correction_that_is_not_kept_is_not_counted_as_sent(self):
        """The rule of the second try leaves the turn, so its size must not hide what comes after it."""
        answers = [{**self._wrong(), "usage": self._used(5_000)}, response(usage=self._used(5_100, 40))]
        sent = []
        gateway = self.make_gateway(lambda payload: sent.append(payload) or answers.pop(0))
        self._steps(gateway)
        later = gateway._build_payload({"language": "ar"}, [{"outcome": "ok"}])
        added = gateway._size(later) - gateway._size(sent[0])
        self.assertEqual(gateway._input_bound(later), 5_000 + 40 + added)

    def test_the_model_can_only_name_a_real_claim(self):
        kinds = _REPLY_SCHEMA["properties"]["claims"]["items"]["properties"]["kind"]["enum"]
        self.assertEqual(set(CLAIM_KINDS) - set(kinds), {"booking_confirmed"})

    def test_reply_claim_source_must_reference_current_turn_results(self):
        invalid = {
            "text": "السعر {{price}}",
            "claims": [
                {"kind": "price", "source": 1, "placeholder": "{{price}}"}
            ],
            "update": None,
            "proposal_ref": None,
        }
        with self.assertRaisesRegex(GatewayError, "schema_failure"):
            OpenRouterGateway._parse_reply(invalid, [{"outcome": "ok"}])

    def test_reply_parser_returns_typed_reply(self):
        payload = {
            "text": "السعر {{price}}",
            "claims": [
                {"kind": "price", "source": 0, "placeholder": "{{price}}"}
            ],
            "update": None,
            "proposal_ref": None,
        }
        parsed = OpenRouterGateway._parse_reply(payload, [{"outcome": "ok"}])
        self.assertIsInstance(parsed, Reply)
        self.assertEqual(parsed.claims[0].source, 0)


    def test_the_reasoning_the_call_and_its_result_go_back(self):
        """DeepSeek refuses a request with tools when its earlier reasoning is missing."""
        final_reply = {"text": "أهلاً بحضرتك", "claims": [], "update": None, "proposal_ref": None}
        for reasoning, key, value in (
            ({}, "reasoning_details", REASONING),
            ({"reasoning_details": None}, "reasoning", "synthetic reasoning"),
        ):
            with self.subTest(sent_back=key):
                answers = [response(tool_call(), **reasoning), response(content=json.dumps(final_reply))]
                sent, guard = [], SpendGuard("0.10")
                gateway = self.make_gateway(lambda payload, sent=sent, answers=answers: sent.append(payload) or answers.pop(0), guard)
                with patch.object(gateway, "assert_isolated_eval_environment"):
                    self.assertEqual(gateway.step({"language": "ar"}, []).name, "get_customer_context")
                    reply = gateway.step({"language": "ar"}, [{"outcome": "ok", "data": {"display_name": "Synthetic Patient"}}])

                self.assertEqual(reply, Reply("أهلاً بحضرتك"))
                self.assertEqual(sent[1]["messages"][:2], sent[0]["messages"])
                said, result = sent[1]["messages"][2:]
                self.assertEqual(said[key], value)
                self.assertEqual(
                    {name: said[name] for name in said if name != key},
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_synthetic_001",
                                "type": "function",
                                "function": {"name": "get_customer_context", "arguments": "{}"},
                            }
                        ],
                    },
                )
                self.assertEqual((result["role"], result["tool_call_id"]), ("tool", "call_synthetic_001"))
                self.assertIn("Synthetic Patient", result["content"])
                self.assertEqual(guard.snapshot()["settled_requests"], 2)

    def test_request_count_cap_stops_before_an_extra_reservation(self):
        guard = SpendGuard("0.10", max_requests=1)
        first = guard.reserve(max_input_tokens=100, max_output_tokens=100)
        guard.settle(
            first.reservation_id,
            {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 10},
            Decimal("0.000001"),
        )
        with self.assertRaises(SpendGuardError) as raised:
            guard.reserve(max_input_tokens=100, max_output_tokens=100)

        self.assertEqual(raised.exception.code, "request_limit")


    def test_grounding_retry_replays_the_updated_context_without_repeating_tools(self):
        gateway = self.make_gateway(FakeTransport())
        first_context = {"language": "ar", "current_turn": "customer request"}
        retry_context = {
            "language": "ar",
            "current_turn": "customer request",
            "grounding_rejection_reason": "unsupported_claim",
        }

        first = gateway._build_payload(first_context, [])
        retry = gateway._build_payload(retry_context, [])

        self.assertEqual(len(first["messages"]), 2)
        self.assertEqual(len(retry["messages"]), 3)
        retry_text = retry["messages"][2]["content"]
        self.assertIn("grounding_rejection_reason", retry_text)
        self.assertIn("unsupported_claim", retry_text)
        self.assertEqual(retry["messages"][:2], first["messages"])
        # The conversation is already in the first message. Only the change follows it.
        self.assertNotIn("customer request", retry_text)
        self.assertEqual(len(gateway._build_payload(retry_context, [])["messages"]), 3)

    def test_spend_guard_requires_an_explicit_ceiling(self):
        with self.assertRaises(TypeError):
            SpendGuard()


if __name__ == "__main__":
    unittest.main()
