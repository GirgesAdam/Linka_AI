"""The approved pilot still runs only through the protected workflow. No network."""

import contextlib
import io
import json
import sys
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from tools.agent_v3_eval.integrated import run_pilot
from tools.agent_v3_eval.integrated.spend_guard import MAX_CEILING_USD
from tools.agent_v3_eval.pilot_manifest import load_manifest

TOOLS = sorted(run_pilot.SUPPORTED_TOOL_NAMES)
REFUSED_APPROVALS = {
    "missing": None,
    "pending": {"status": "pending_owner_authorization", "approved_tools": TOOLS},
    "no tools": {"status": "approved_for_phase3", "approved_tools": []},
    "one tool short": {"status": "approved_for_phase3", "approved_tools": TOOLS[:-1]},
    "removed tool added": {"status": "approved_for_phase3", "approved_tools": [*TOOLS, "plan_cancellation"]},
    "removed tool swapped in": {"status": "approved_for_phase3", "approved_tools": [*TOOLS[:-1], "plan_cancellation"]},
    "repeated tool": {"status": "approved_for_phase3", "approved_tools": [*TOOLS, TOOLS[0]]},
    "not a list": {"status": "approved_for_phase3", "approved_tools": "all"},
}


class PilotGateTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()

    def run_main(self, *flags):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["run_pilot", *flags]),
            patch.object(run_pilot, "MuseGateway") as gateway,
            contextlib.redirect_stdout(output),
        ):
            try:
                return run_pilot.main(), output.getvalue(), gateway
            finally:
                gateway.assert_not_called()

    def test_default_command_checks_the_manifest_only(self):
        code, output, _gateway = self.run_main()
        summary = json.loads(output)
        self.assertEqual(code, 0)
        self.assertEqual((summary["cases"], summary["live_api_calls"]), (24, 0))
        self.assertIs(summary["live_api_authorized"], True)
        self.assertEqual(summary["voice_policy"], "skip")
        with patch.dict("os.environ", {"PILOT_SCOPE": "customer_scenarios"}):
            _code, output, _gateway = self.run_main()
        summary = json.loads(output)
        self.assertEqual((summary["cases"], summary["manifest_version"]), (8, "customer-scenarios-v1.0"))
        for number in (2, 3):
            with patch.dict("os.environ", {"PILOT_SCOPE": f"customer_scenarios_{number}"}):
                _code, output, _gateway = self.run_main()
            self.assertEqual(json.loads(output)["manifest_version"], f"customer-scenarios-v{number}.0")
        with (
            patch.dict("os.environ", {"PILOT_SCOPE": "customer_scenario"}),
            self.assertRaisesRegex(run_pilot.PilotError, "pilot_scope_required"),
        ):
            self.run_main()

    def test_the_approval_alone_starts_nothing(self):
        """Outside the workflow a live run is refused, and a preflight wants the disposable database."""
        with (
            patch.dict("os.environ", {}, clear=True),
            self.assertRaisesRegex(run_pilot.PilotError, "protected_manual_workflow_required"),
        ):
            self.run_main("--live")
        shared = "postgresql+psycopg://user:password@db.example.com:5432/linka_w1_test"
        with (
            patch.object(run_pilot.settings, "environment", "test"),
            patch.object(run_pilot.settings, "database_url", shared),
            self.assertRaisesRegex(run_pilot.PilotError, "database_must_be_local_disposable_linka_w1_test"),
        ):
            self.run_main("--preflight")

    def test_the_committed_contract_and_manifest_are_approved(self):
        for path in set(run_pilot.SCOPES.values()):
            run_pilot.require_authorization(load_manifest(path))
        document = run_pilot.require_authorization(self.manifest)
        self.assertEqual(document["pilot_authorization"]["approved_tools"], TOOLS)

    def test_each_owner_decision_is_needed(self):
        manifest = deepcopy(self.manifest)
        manifest["live_api_authorized"] = False
        with self.assertRaisesRegex(run_pilot.PilotError, "manifest_not_authorized"):
            run_pilot.require_authorization(manifest)
        manifest = deepcopy(self.manifest)
        manifest["voice"]["owner_policy"] = None
        with self.assertRaisesRegex(run_pilot.PilotError, "voice_policy_undecided"):
            run_pilot.require_authorization(manifest)

    def test_a_partial_or_altered_approval_is_refused(self):
        document = run_pilot.load_contracts()
        for name, authorization in REFUSED_APPROVALS.items():
            changed = {**document, "pilot_authorization": authorization}
            with (
                self.subTest(approval=name),
                patch.object(run_pilot, "load_contracts", return_value=changed),
                self.assertRaisesRegex(run_pilot.PilotError, "contracts_not_approved"),
            ):
                run_pilot.require_authorization(self.manifest)

    def test_manifest_limits_reach_the_gateway_and_errors_are_kept(self):
        guard = run_pilot.SpendGuard("1.00")
        limits = self.manifest["limits"]

        conversation = SimpleNamespace(gateway_errors=[], model_answers=[], turns=[])
        gateway = run_pilot.muse_factory(guard, limits)(conversation)
        self.assertEqual(gateway.max_input_tokens, limits["max_input_tokens_per_request"])
        self.assertEqual(gateway.max_output_tokens, limits["max_output_tokens_per_request"])
        # The runtime accepts only the exact gateway type.
        self.assertIs(type(gateway), run_pilot.MuseGateway)
        with self.assertRaises(run_pilot.MuseGatewayError):
            gateway.step({}, [])
        self.assertEqual(conversation.gateway_errors, ["isolated_eval_required"])
        self.assertEqual(guard.snapshot()["settled_requests"], 0)

    def test_a_refused_answer_is_kept_with_its_reason_and_without_the_reasoning(self):
        conversation = SimpleNamespace(gateway_errors=[], model_answers=[], turns=[])
        gateway = run_pilot.muse_factory(run_pilot.SpendGuard("1.00"), self.manifest["limits"])(conversation)
        reasoning = {"type": "reasoning", "summary": [], "encrypted_content": "opaque" * 100}
        call = {"type": "function_call", "call_id": "c1", "name": "get_customer_context", "arguments": "{}"}
        said = {"type": "message", "phase": "commentary", "content": []}

        gateway._parse_action({"output": [reasoning, said, call]}, [])
        with self.assertRaises(run_pilot.MuseGatewayError):
            gateway._parse_action({"output": [reasoning, call, call]}, [])

        used, refused = conversation.model_answers
        self.assertEqual(used, {
            "turn": 1, "items": ["reasoning", "message:commentary", "function_call:get_customer_context"],
        })
        self.assertEqual(refused["refused"], "several_function_calls")
        self.assertEqual(refused["output"][1:], [call, call])
        self.assertEqual(refused["output"][0]["encrypted_content"], "<600 characters>")
        self.assertNotIn("opaque", json.dumps(conversation.model_answers))

    def test_worst_case_request_fits_the_default_ceiling(self):
        limits, spend = self.manifest["limits"], self.manifest["spend"]
        guard = run_pilot.SpendGuard(spend["default_ceiling_usd"], max_requests=limits["max_requests"])
        reservation = guard.reserve(
            max_input_tokens=limits["max_input_tokens_per_request"],
            max_output_tokens=limits["max_output_tokens_per_request"],
        )
        self.assertLess(reservation.reserved_cost_usd * 100, guard.ceiling_usd)
        self.assertEqual(spend["hard_cap_usd"], str(MAX_CEILING_USD))


if __name__ == "__main__":
    unittest.main()
