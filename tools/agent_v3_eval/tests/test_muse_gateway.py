from __future__ import annotations

import inspect
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.agent_v3.model_gateway import (
    MUSE_MODEL_ID,
    SUPPORTED_TOOL_NAMES,
    MuseGateway,
    MuseGatewayError,
    Reply,
)
from app.agent_v3.tools.schema_validation import load_contracts
from app.core.config import settings

from tools.agent_v3_eval.integrated.spend_guard import SpendGuard, SpendGuardError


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
                return MuseGateway(SpendGuard("0.10"), transport=FakeTransport())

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
            gateway = MuseGateway(guard, transport=transport)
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

        self.assertEqual(guard.unresolved_count, 0)
        self.assertEqual(guard.snapshot()["settled_requests"], 1)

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
            "grounding_regeneration": True,
            "grounding_rejection_reason": "unsupported_claim",
        }

        first = gateway._build_payload(first_context, [])
        retry = gateway._build_payload(retry_context, [])

        self.assertEqual(len(first["input"]), 1)
        self.assertEqual(len(retry["input"]), 2)
        retry_text = retry["input"][1]["content"][0]["text"]
        self.assertIn("grounding_regeneration", retry_text)
        self.assertIn("unsupported_claim", retry_text)
        self.assertEqual(retry["input"][0], first["input"][0])

    def test_spend_guard_requires_an_explicit_ceiling(self):
        with self.assertRaises(TypeError):
            SpendGuard()


if __name__ == "__main__":
    unittest.main()
