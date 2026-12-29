from __future__ import annotations

import inspect
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import httpx
from app.agent_v3.model_gateway import (
    _REPLY_SCHEMA,
    CLAIM_KINDS,
    INSTRUCTIONS,
    MUSE_MODEL_ID,
    SUPPORTED_TOOL_NAMES,
    Call,
    MuseGateway,
    MuseGatewayError,
    Reply,
)
from app.agent_v3.tools.schema_validation import load_contracts
from app.core.config import settings

from tools.agent_v3_eval.integrated.spend_guard import SpendGuard, SpendGuardError
from tools.agent_v3_eval.pilot_manifest import load_manifest

# The default of the gateway is smaller than the instructions and tools alone.
PILOT_INPUT_LIMIT = load_manifest()["limits"]["max_input_tokens_per_request"]


def response(*, output=None, usage=None, model=MUSE_MODEL_ID, status="completed"):
    return {
        "id": "resp_synthetic_001",
        "model": model,
        "status": status,
        "usage": usage
        if usage is not None
        else {
            "input_tokens": 100,
            "output_tokens": 30,
            "total_tokens": 130,
            "input_tokens_details": {"cached_tokens": 10},
        },
        "output": output
        if output is not None
        else [
            {
                "type": "reasoning",
                "id": "rs_synthetic_001",
                "summary": [],
                "encrypted_content": "synthetic-encrypted-reasoning",
            },
            {
                "id": "fc_synthetic_001",
                "type": "function_call",
                "call_id": "call_synthetic_001",
                "name": "get_customer_context",
                "arguments": "{}",
            }
        ],
    }


# The answer that stopped P06, as the report of run 51342278311 holds it. The report
# keeps only the length of the encrypted reasoning, so a placeholder stands in here.
REFUSED_IN_RUN_51342278311 = [
    {
        "type": "reasoning",
        "id": "rs_6b2bcae0ef0c808d1d1f450c:rs_537b5bd7-5048-4cfb-859c-30c24d23c5dd",
        "encrypted_content": "synthetic-encrypted-reasoning",
        "summary": [],
        "status": "completed",
    },
    {
        "type": "message",
        "id": "rs_34fb666b-7c97-4717-93b0-dc9cf888998e",
        "role": "assistant",
        "content": [
            {
                "type": "output_text",
                "text": (
                    "سأتحقق من توفر موعدك لخدمتَي الهيدرافيشل وتنظيف البشرة العميق "
                    "في فرع مدينة نصر يوم الخميس."
                ),
                "annotations": [],
                "logprobs": [],
            }
        ],
        "phase": "commentary",
        "status": "completed",
    },
    {
        "type": "function_call",
        "id": "fc_2055af8e-624d-4e21-b372-55cbd12cef3e",
        "call_id": "call_2055af8e-624d-4e21-b372-55cbd12cef3e",
        "name": "find_availability",
        "arguments": (
            r'{"service_ref":"service_aa063c44c468f7b2","branch_ref":"branch_0a8d50378b42abc8",'
            r'"device_ref":null,"doctor_ref":null,"requested_date":"2026-12-31",'
            r'"requested_time":"{\"kind\": \"exact\", \"hour\": 6, \"minute\": 0, \"period\": \"pm\"}",'
            r'"date_range":null,"package_device_declined":null}'
        ),
        "status": "completed",
    },
]

# The call of run 52046986199 that ended a booking, as Muse wrote it. The date is text inside text.
REFUSED_IN_RUN_52046986199 = [
    REFUSED_IN_RUN_51342278311[0],
    {
        "type": "function_call",
        "id": "fc_a9cd0a80-8b1c-48ff-b24e-0977883e7720",
        "call_id": "call_a9cd0a80-8b1c-48ff-b24e-0977883e7720",
        "name": "find_availability",
        "arguments": (
            r'{"service_ref":"service_0f85319ff6dae294","branch_ref":"branch_8bc5c63f52328d5e",'
            r'"device_ref":null,"doctor_ref":null,"requested_date":"\"2026-12-27\"",'
            r'"requested_time":"{\"kind\": \"exact\", \"hour\": 6, \"minute\": 0, \"period\": \"unspecified\"}",'
            r'"date_range":null,"package_device_declined":null}'
        ),
        "status": "completed",
    },
]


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


class MuseGatewayTests(unittest.TestCase):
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
            gateway = MuseGateway(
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
        self.assertTrue(MuseGateway().contracts_approved)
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
                return MuseGateway(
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

        offered = {tool["name"] for tool in gateway._build_payload({"language": "ar"}, [])["tools"]}
        self.assertTrue(blocked.isdisjoint(offered))
        for name in sorted(blocked):
            with self.subTest(blocked=name):
                result = response()
                result["output"][-1]["name"] = name
                with self.assertRaisesRegex(MuseGatewayError, "schema_failure"):
                    gateway._parse_action(result, [])
                self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_payload_exposes_only_the_thirteen_scope_reset_tools(self):
        gateway = self.make_gateway(FakeTransport())
        payload = gateway._build_payload({"language": "ar"}, [])

        self.assertEqual(
            {tool["name"] for tool in payload["tools"]},
            set(SUPPORTED_TOOL_NAMES),
        )
        self.assertEqual(len(payload["tools"]), 13)
        self.assertTrue(all(tool["strict"] is True for tool in payload["tools"]))
        self.assertFalse(payload["store"])
        self.assertFalse(payload["parallel_tool_calls"])
        self.assertEqual(payload["model"], MUSE_MODEL_ID)

    def test_real_step_is_blocked_outside_protected_workflow_before_transport(self):
        transport = FakeTransport()
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)

        with self.assertRaises(MuseGatewayError) as raised:
            gateway.step({"language": "ar"}, [])

        self.assertEqual(raised.exception.code, "isolated_eval_required")
        self.assertEqual(transport.payloads, [])
        self.assertEqual(guard.snapshot()["reserved_cost_usd"], "0")

    def test_the_approved_contract_opens_only_the_pilot_workflow(self):
        """Every condition of the protected run is needed. Production meets none of them."""
        workflow = {
            "LINKA_MUSE_EVAL": "1",
            "LINKA_MUSE_ENVIRONMENT": "muse-eval",
            "LINKA_MUSE_OWNER_APPROVED": "1",
            "LINKA_MUSE_CONTRACTS_REVIEWED": "1",
            "LINKA_MUSE_ENVIRONMENT_PROTECTION_CONFIRMED": "1",
            "LINKA_MUSE_LIVE_API_CONFIRMED": "1",
            "LINKA_MUSE_SYNTHETIC_ONLY": "1",
            "GITHUB_ACTIONS": "true",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REPOSITORY": "GirgesAdam/Linka_AI",
            "GITHUB_ACTOR": "GirgesAdam",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_WORKFLOW": "Linka Agent V3 - Integrated Pilot",
            "GITHUB_JOB": "run-integrated-muse-pilot",
        }
        local = {
            "environment": "test",
            "agent_runtime_mode": "v3",
            "agent_v3_clinics": ("synthetic",),
            "database_url": "postgresql+psycopg://user:password@localhost:5432/linka_w1_test",
        }

        def opens(env, configured):
            transport, guard = FakeTransport(), SpendGuard("0.10")
            gateway = MuseGateway(guard, transport=transport, max_input_tokens=PILOT_INPUT_LIMIT)
            self.assertTrue(gateway.contracts_approved)
            with (
                patch.dict("os.environ", {**env, "META_MODEL_API_KEY": "synthetic"}, clear=True),
                patch.dict(sys.modules),
                patch.multiple(settings, **configured),
            ):
                sys.modules.pop("pytest", None)  # The gateway also refuses to run under pytest.
                try:
                    gateway.step({"language": "ar"}, [])
                except MuseGatewayError as exc:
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

    def test_no_application_code_creates_the_muse_gateway(self):
        """Only the evaluation runner does, so a deployed service has no Muse client to call."""
        application = Path(inspect.getfile(MuseGateway)).parents[2]
        self.assertEqual(application.name, "app")
        creators = [
            str(path.relative_to(application))
            for path in application.rglob("*.py")
            if "MuseGateway(" in path.read_text(encoding="utf-8")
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
            self.assertRaisesRegex(MuseGatewayError, "contracts_not_approved"),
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
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(payload["text"]["format"]["type"], "json_schema")
        self.assertEqual(guard.unresolved_count, 0)
        self.assertEqual(guard.snapshot()["settled_requests"], 1)
        usage = gateway.drain_usage_records()
        self.assertEqual(usage[0]["status"], "settled")
        self.assertEqual(usage[0]["usage"]["input_tokens"], 100)
        self.assertEqual(usage[0]["usage"]["output_tokens"], 30)
        calls = gateway.drain_tool_call_records()
        self.assertEqual(calls[0]["name"], "get_customer_context")
        self.assertEqual(calls[0]["arguments"], {})

    def test_a_message_beside_a_tool_call_is_accepted_and_never_used(self):
        """Muse may write commentary, or a first answer, before the tool has run."""
        early_answer = json.dumps({"text": "Booked!", "claims": [], "update": None, "proposal_ref": None})
        for message in (
            {"type": "message", "phase": "commentary", "content": [{"type": "output_text", "text": "Checking."}]},
            {"type": "message", "content": [{"type": "output_text", "text": early_answer}]},
        ):
            for position in (0, 1, 2):
                with self.subTest(phase=message.get("phase"), position=position):
                    first = response()
                    first["output"].insert(position, message)
                    transport = FakeTransport(first)
                    gateway = self.make_gateway(transport)
                    with patch.object(gateway, "assert_isolated_eval_environment"):
                        action = gateway.step({"language": "ar"}, [])
                        self.assertIsInstance(action, Call)
                        self.assertEqual((action.name, action.arguments), ("get_customer_context", {}))
                        gateway.step({"language": "ar"}, [{"outcome": "ok"}])
                    # The next request replays the call and its result, not the early text.
                    replay = json.dumps(transport.payloads[1]["input"], ensure_ascii=False)
                    self.assertNotIn("Booked!", replay)
                    self.assertNotIn("Checking.", replay)

    def test_commentary_is_not_the_answer(self):
        def message(text, **extra):
            reply = {"text": text, "claims": [], "update": None, "proposal_ref": None}
            return {"type": "message", "content": [{"type": "output_text", "text": json.dumps(reply)}], **extra}

        gateway = self.make_gateway(FakeTransport())
        output = [message("Working on it", phase="commentary"), message("Hello", phase="final_answer")]
        self.assertEqual(gateway._parse_action({"output": output}, []).text, "Hello")
        with self.assertRaises(MuseGatewayError) as raised:
            gateway._parse_action({"output": output[:1]}, [])
        self.assertEqual(raised.exception.reason, "no_answer")

    def test_a_call_without_any_reasoning_is_accepted_and_replayed(self):
        """Run 51192097032 stopped here: a plain search with no reasoning item and 0 reasoning tokens."""
        call = response()["output"][-1]
        gateway = self.make_gateway(FakeTransport(response(output=[call])))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            action = gateway.step({"language": "ar"}, [])
        self.assertEqual((action.name, action.call_id), ("get_customer_context", call["call_id"]))
        replay = gateway._build_payload({"language": "ar"}, [{"outcome": "ok"}])["input"]
        self.assertEqual([item.get("type") for item in replay[1:]], ["function_call", "function_call_output"])

    def test_the_instructions_name_what_the_runtime_sends(self):
        for name in ("context.catalog", "catalog.search_only", "context.now", "context.unconfirmed_booking", "context.earlier_messages_left_out", "grounding_rejection_reason", "form_rejection_reason", "Reply.update"):
            self.assertIn(name, INSTRUCTIONS)
        self.assertNotIn("grounding_regeneration", INSTRUCTIONS)

    def test_the_request_asks_for_the_encrypted_reasoning_that_a_call_needs(self):
        payload = self.make_gateway(FakeTransport())._build_payload({"language": "ar"}, [])
        self.assertEqual(payload["include"], ["reasoning.encrypted_content"])

    def test_every_refused_answer_names_its_own_reason(self):
        reasoning, call = response()["output"]

        def answer(payload):
            text = payload if isinstance(payload, str) else json.dumps(payload)
            return [{"type": "message", "content": [{"type": "output_text", "text": text}]}]

        reply = {"text": "Hi", "claims": [], "update": None, "proposal_ref": None}
        claim = {"kind": "price", "source": 0, "placeholder": "{{price}}"}
        refused = {
            "output_not_a_list": None,
            "several_function_calls": [reasoning, call, {**call, "call_id": "call_2"}],
            "unknown_tool": [reasoning, {**call, "name": "plan_cancellation"}],
            "call_id_missing": [reasoning, {**call, "call_id": ""}],
            "encrypted_reasoning_missing": [{**reasoning, "encrypted_content": None}, call],
            "arguments_not_json": [reasoning, {**call, "arguments": "{"}],
            "arguments_not_an_object": [reasoning, {**call, "arguments": "[]"}],
            "arguments_do_not_match_the_contract": [reasoning, {**call, "arguments": '{"workspace_id": "x"}'}],
            "no_answer": [reasoning],
            "several_messages": answer(reply) * 2,
            "message_content_not_a_list": [{"type": "message", "content": "Hi"}],
            "message_without_text": [{"type": "message", "content": []}],
            "reply_not_json": answer("Hi"),
            "reply_keys": answer({"text": "Hi"}),
            "reply_types": answer({**reply, "text": None}),
            "claim_keys": answer({**reply, "claims": [{"kind": "price"}]}),
            "claim_format": answer({**reply, "claims": [{**claim, "placeholder": "price"}]}),
            "claim_without_a_tool_result": answer({**reply, "claims": [claim]}),
            "task_update": answer({**reply, "update": {"goal": "refund"}}),
            "proposal_ref": answer({**reply, "proposal_ref": " "}),
        }
        for reason, output in refused.items():
            with self.subTest(reason=reason):
                gateway = self.make_gateway(FakeTransport())
                with self.assertRaises(MuseGatewayError) as raised:
                    gateway._parse_action({"output": output}, [])
                self.assertEqual((raised.exception.code, raised.exception.reason), ("schema_failure", reason))
                self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_an_omitted_unknown_value_becomes_null_and_nothing_else_is_repaired(self):
        """The contract says "null or omit" for a value the model does not know."""
        gateway = self.make_gateway(FakeTransport())

        def call(name, arguments):
            output = response()["output"]
            output[-1].update(name=name, arguments=json.dumps(arguments))
            return gateway._parse_action({"output": output}, []).arguments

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
            with self.subTest(tool=name, arguments=arguments), self.assertRaises(MuseGatewayError) as raised:
                call(name, arguments)
            self.assertEqual(raised.exception.reason, "arguments_do_not_match_the_contract")

    def test_the_booking_call_that_stopped_run_51342278311_is_read(self):
        """Muse chose the right tool and values, but wrote the clock object as text."""
        gateway = self.make_gateway(FakeTransport())
        action = gateway._parse_action({"output": deepcopy(REFUSED_IN_RUN_51342278311)}, [])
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
        action = gateway._parse_action({"output": deepcopy(REFUSED_IN_RUN_52046986199)}, [])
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
        output = response()["output"]
        output[-1].update(name=name, arguments=json.dumps(arguments))
        return self.make_gateway(FakeTransport())._parse_action({"output": output}, []).arguments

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
                output = response()["output"]
                output[-1].update(name=name, arguments=json.dumps(arguments))
                gateway._parse_action({"output": output}, [])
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
            with self.subTest(tool=name, field=field, text=text), self.assertRaises(MuseGatewayError) as raised:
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
        transport = FakeTransport(
            response(
                output=[
                    {
                        "type": "reasoning",
                        "id": "rs_bad",
                        "summary": [],
                        "encrypted_content": "synthetic-encrypted-reasoning",
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_bad",
                        "name": "get_customer_context",
                        "arguments": json.dumps({"workspace_id": "forbidden"}),
                    }
                ]
            )
        )
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(MuseGatewayError, "schema_failure"),
        ):
            gateway.step({"language": "ar"}, [])

        # Asked for once more, refused again, and both are paid for.
        self.assertEqual(guard.unresolved_count, 0)
        self.assertEqual(guard.snapshot()["settled_requests"], 2)

    def test_usage_missing_or_inconsistent_leaves_unresolved_reservation(self):
        bad_usage = {
            "input_tokens": 100,
            "output_tokens": 30,
            "total_tokens": 999,
            "input_tokens_details": {"cached_tokens": 10},
        }
        transport = FakeTransport(response(usage=bad_usage))
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(MuseGatewayError, "usage_missing"),
        ):
            gateway.step({"language": "ar"}, [])

        self.assertEqual(guard.unresolved_count, 1)
        with self.assertRaises(SpendGuardError):
            guard.reserve(max_input_tokens=100, max_output_tokens=100)

    def test_timeout_is_unresolved_and_does_not_retry(self):
        transport = FakeTransport(error=httpx.TimeoutException("synthetic timeout"))
        guard = SpendGuard("0.10")
        gateway = self.make_gateway(transport, guard)
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(MuseGatewayError, "timeout"),
        ):
            gateway.step({"language": "ar"}, [])

        self.assertEqual(len(transport.payloads), 1)
        self.assertEqual(guard.unresolved_count, 1)
        record = gateway.drain_usage_records()[0]
        self.assertEqual(record["status"], "unresolved")
        self.assertNotIn("synthetic timeout", json.dumps(record))

    def test_provider_model_mismatch_and_incomplete_response_are_rejected(self):
        for model, status, expected in [
            ("unexpected-model", "completed", "provider_model_mismatch"),
            (MUSE_MODEL_ID, "incomplete", "provider_incomplete"),
        ]:
            with self.subTest(expected=expected):
                guard = SpendGuard("0.10")
                gateway = self.make_gateway(
                    FakeTransport(response(model=model, status=status)),
                    guard,
                )
                with (
                    patch.object(gateway, "assert_isolated_eval_environment"),
                    self.assertRaisesRegex(MuseGatewayError, expected),
                ):
                    gateway.step({"language": "ar"}, [])
                self.assertEqual(guard.unresolved_count, 0)
                self.assertEqual(guard.snapshot()["settled_requests"], 1)

    def _cut(self, output_tokens=256, **details):
        usage = {"input_tokens": 100, "output_tokens": output_tokens, "total_tokens": 100 + output_tokens}
        return {**response(status="incomplete", usage=usage), **details}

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
            except MuseGatewayError as exc:
                outcome = exc.code
        return outcome, sent, gateway

    def test_an_answer_cut_at_the_limit_is_asked_for_once_more(self):
        for cut in (self._cut(), self._cut(output_tokens=90, incomplete_details={"reason": "max_output_tokens"})):
            guard = SpendGuard("0.10")
            action, sent, gateway = self._ask(cut, response(), guard=guard)
            self.assertEqual(action.name, "get_customer_context")
            # The same question, and nothing of the cut answer.
            self.assertEqual(sent[0], sent[1])
            self.assertEqual((guard.snapshot()["settled_requests"], guard.unresolved_count), (2, 0))
            self.assertEqual([row["cut_off"] for row in gateway.drain_usage_records()], [True, False])

    def test_a_second_cut_answer_ends_the_turn(self):
        outcome, sent, _gateway = self._ask(self._cut(), self._cut(), response())
        self.assertEqual((outcome, len(sent)), ("provider_incomplete", 2))

    def test_the_second_request_is_used_once_in_a_turn(self):
        again = [self._cut(), response(), self._cut(), response()]
        gateway = self.make_gateway(lambda _payload: again.pop(0))
        with patch.object(gateway, "assert_isolated_eval_environment"):
            gateway.step({"language": "ar"}, [])
            with self.assertRaisesRegex(MuseGatewayError, "provider_incomplete"):
                gateway.step({"language": "ar"}, [{"outcome": "ok"}])

    def test_an_answer_stopped_for_another_reason_is_not_repeated(self):
        filtered = self._cut(incomplete_details={"reason": "content_filter"})
        for stopped in (filtered, response(status="incomplete"), response(status="failed")):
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
        reasoning, call = response()["output"]
        return response(output=[reasoning, {**call, "name": name, "arguments": json.dumps(sent)}])

    @staticmethod
    def _correction(sent):
        """What the second request adds to the first."""
        first, second = (payload["input"] for payload in sent)
        assert second[:-1] == first
        assert {**sent[0], "input": None} == {**sent[1], "input": None}
        (part,) = second[-1]["content"]
        return json.loads(part["text"])["context"]["form_rejection_reason"]

    def test_an_answer_with_a_wrong_form_is_asked_for_once_more(self):
        """BL-A27. Muse reads the field and the rule, and nothing of the refused answer."""
        guard = SpendGuard("0.10")
        action, sent, gateway = self._ask(self._wrong(), response(), guard=guard)
        self.assertEqual(action.name, "get_customer_context")
        said = self._correction(sent)
        for part in ("find_availability", "requested_date", "YYYY-MM-DD"):
            self.assertIn(part, said)
        for private in ("بكرة", "نورا", "service_a"):
            self.assertNotIn(private, json.dumps(sent[1]["input"], ensure_ascii=False))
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
        reasoning, call = response()["output"]
        made_up = response(output=[reasoning, {**call, "name": "book_for_sara"}])
        self.assertNotIn("sara", self._correction(self._ask(made_up, response())[1]))

    def test_a_second_wrong_form_ends_the_turn(self):
        outcome, sent, gateway = self._ask(self._wrong(), self._wrong(), response())
        self.assertEqual((outcome, len(sent)), ("schema_failure", 2))
        self.assertEqual(gateway.drain_tool_call_records(), [])

    def test_only_what_the_model_wrote_is_asked_for_again(self):
        reasoning, call = response()["output"]
        text = [{"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}]
        for output, requests in (
            ([reasoning, call, {**call, "call_id": "call_2"}], 2),
            ([reasoning], 2),
            (text, 2),
            (text * 2, 2),
            ([{"type": "message", "content": []}], 2),
            ([reasoning, {**call, "arguments": "{"}], 2),
            # The provider writes these, so asking Muse again says nothing to it.
            (None, 1),
            ([reasoning, {**call, "call_id": ""}], 1),
            ([{**reasoning, "encrypted_content": None}, call], 1),
            ([{"type": "message", "content": "Hi"}], 1),
        ):
            with self.subTest(output=str(output)[:60]):
                bad = {**response(), "output": output}
                self.assertEqual(len(self._ask(bad, bad, response())[1]), requests)

    def test_a_correction_never_comes_beside_another_second_try(self):
        """BL-A27. A cut answer and a refused reply keep the try that each of them had."""
        for first, second, code in (
            (self._cut(), self._wrong(), "schema_failure"),
            (self._wrong(), self._cut(), "provider_incomplete"),
        ):
            outcome, sent, gateway = self._ask(first, second, response())
            self.assertEqual((outcome, len(sent)), (code, 2))
            self.assertEqual(gateway.form_corrected, code == "provider_incomplete")
        for bad, requests in ((self._wrong(), 1), (self._cut(), 2)):
            transport = FakeTransport(bad)
            gateway = self.make_gateway(transport)
            with patch.object(gateway, "assert_isolated_eval_environment"), self.assertRaises(MuseGatewayError):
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
        with patch.object(gateway, "assert_isolated_eval_environment"), self.assertRaises(MuseGatewayError):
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
            later = gateway._build_payload({"language": "ar"}, [{"outcome": "ok"}])["input"]
            self.assertNotIn("form_rejection_reason", json.dumps(later))
            with self.assertRaisesRegex(MuseGatewayError, "schema_failure"):
                gateway.step({"language": "ar"}, [{"outcome": "ok"}])

    def test_a_correction_keeps_to_the_ceiling_and_to_the_input_limit(self):
        worst = SpendGuard("4.50")._worst_case_cost(PILOT_INPUT_LIMIT, 256)
        outcome, sent, _gateway = self._ask(self._wrong(), response(), guard=SpendGuard(worst))
        self.assertEqual((outcome, len(sent)), ("budget_guard", 1))
        sent = []
        gateway = self.make_gateway(lambda payload: sent.append(payload) or self._wrong())
        payload = gateway._build_payload({"language": "ar"}, [])
        size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
        full = {"input_tokens": size, "output_tokens": 30, "total_tokens": size + 30}
        gateway = self.make_gateway(lambda payload: sent.append(payload) or {**self._wrong(), "usage": full})
        gateway.max_input_tokens = size + 10
        with (
            patch.object(gateway, "assert_isolated_eval_environment"),
            self.assertRaisesRegex(MuseGatewayError, "schema_failure"),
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
        return {"input_tokens": input_tokens, "output_tokens": output_tokens, "total_tokens": total}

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
            # The answer goes back too, with reasoning that nobody can read here.
            (self._used(limit - 2_000, 1_900), "x", False),
            (self._used(limit - 2_000, 100), "x", True),
        ):
            sent = []
            gateway = self.make_gateway(lambda payload, sent=sent, used=used: sent.append(payload) or response(usage=used))
            gateway.max_input_tokens, gateway.max_output_tokens = limit, 2_000
            if reaches:
                self._steps(gateway, {"outcome": "ok", "data": result})
            else:
                with self.assertRaisesRegex(MuseGatewayError, "input_limit_exceeded"):
                    self._steps(gateway, {"outcome": "ok", "data": result})
            self.assertEqual(len(sent), 2 if reaches else 1)

    def test_nothing_is_measured_before_the_first_request(self):
        sent = []
        gateway = self.make_gateway(lambda payload: sent.append(payload) or response())
        gateway.max_input_tokens = 1_000
        with self.assertRaisesRegex(MuseGatewayError, "input_limit_exceeded"):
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
        with self.assertRaisesRegex(MuseGatewayError, "schema_failure"):
            MuseGateway._parse_reply(invalid, [{"outcome": "ok"}])

    def test_reply_parser_returns_typed_reply(self):
        payload = {
            "text": "السعر {{price}}",
            "claims": [
                {"kind": "price", "source": 0, "placeholder": "{{price}}"}
            ],
            "update": None,
            "proposal_ref": None,
        }
        parsed = MuseGateway._parse_reply(payload, [{"outcome": "ok"}])
        self.assertIsInstance(parsed, Reply)
        self.assertEqual(parsed.claims[0].source, 0)


    def test_stateless_replay_resends_encrypted_reasoning_call_and_tool_output(self):
        final_reply = {
            "text": "أهلاً بحضرتك",
            "claims": [],
            "update": None,
            "proposal_ref": None,
        }
        first = response()
        second = response(
            output=[
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(final_reply, ensure_ascii=False),
                        }
                    ],
                }
            ],
        )
        transport = FakeTransport()
        transport.responses = [first, second]

        def sequence(payload):
            transport.payloads.append(payload)
            return transport.responses.pop(0)

        guard = SpendGuard("0.10")
        gateway = self.make_gateway(sequence, guard)
        tool_result = {"outcome": "ok", "data": {"display_name": "Synthetic Patient"}}
        with patch.object(gateway, "assert_isolated_eval_environment"):
            action = gateway.step({"language": "ar"}, [])
            self.assertEqual(action.name, "get_customer_context")
            reply = gateway.step({"language": "ar"}, [tool_result])

        self.assertIsInstance(reply, Reply)
        self.assertEqual(len(transport.payloads), 2)
        replay = transport.payloads[1]["input"]
        self.assertTrue(any(item.get("type") == "reasoning" for item in replay))
        self.assertTrue(any(item.get("type") == "function_call" for item in replay))
        output_item = next(item for item in replay if item.get("type") == "function_call_output")
        self.assertEqual(output_item["call_id"], "call_synthetic_001")
        self.assertIn("Synthetic Patient", output_item["output"])
        self.assertEqual(guard.snapshot()["settled_requests"], 2)

    def test_request_count_cap_stops_before_an_extra_reservation(self):
        guard = SpendGuard("0.10", max_requests=1)
        first = guard.reserve(max_input_tokens=100, max_output_tokens=100)
        guard.settle(
            first.reservation_id,
            {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 10},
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

        self.assertEqual(len(first["input"]), 1)
        self.assertEqual(len(retry["input"]), 2)
        retry_text = retry["input"][1]["content"][0]["text"]
        self.assertIn("grounding_rejection_reason", retry_text)
        self.assertIn("unsupported_claim", retry_text)
        self.assertEqual(retry["input"][0], first["input"][0])
        # The conversation is already in the first item. Only the change follows it.
        self.assertNotIn("customer request", retry_text)
        self.assertEqual(len(gateway._build_payload(retry_context, [])["input"]), 2)

    def test_spend_guard_requires_an_explicit_ceiling(self):
        with self.assertRaises(TypeError):
            SpendGuard()


if __name__ == "__main__":
    unittest.main()
