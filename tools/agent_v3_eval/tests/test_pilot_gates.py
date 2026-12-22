"""The pilot runner stays closed until the owner opens every gate. No network."""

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

APPROVED = {
    "pilot_authorization": {
        "status": "approved_for_phase3",
        "approved_tools": sorted(run_pilot.SUPPORTED_TOOL_NAMES),
    }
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
        self.assertIs(summary["live_api_authorized"], False)
        self.assertEqual(summary["voice_policy"], "skip")

    def test_live_and_preflight_are_refused_today(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(run_pilot.PilotError, "protected_manual_workflow_required"):
                self.run_main("--live")
            with self.assertRaisesRegex(run_pilot.PilotError, "contracts_not_approved"):
                self.run_main("--preflight")

    def test_each_owner_decision_is_needed(self):
        with self.assertRaisesRegex(run_pilot.PilotError, "contracts_not_approved"):
            run_pilot.require_authorization(self.manifest)
        manifest = deepcopy(self.manifest)
        with patch.object(run_pilot, "load_contracts", return_value=APPROVED):
            with self.assertRaisesRegex(run_pilot.PilotError, "manifest_not_authorized"):
                run_pilot.require_authorization(manifest)
            manifest["live_api_authorized"] = True
            manifest["voice"]["owner_policy"] = None
            with self.assertRaisesRegex(run_pilot.PilotError, "voice_policy_undecided"):
                run_pilot.require_authorization(manifest)
            manifest["voice"]["owner_policy"] = "skip"
            self.assertEqual(run_pilot.require_authorization(manifest), APPROVED)

    def test_a_partial_tool_approval_is_not_enough(self):
        partial = deepcopy(APPROVED)
        partial["pilot_authorization"]["approved_tools"].pop()
        with (
            patch.object(run_pilot, "load_contracts", return_value=partial),
            self.assertRaisesRegex(run_pilot.PilotError, "contracts_not_approved"),
        ):
            run_pilot.require_authorization(self.manifest)

    def test_manifest_limits_reach_the_gateway_and_errors_are_kept(self):
        guard = run_pilot.SpendGuard("1.00")
        limits = self.manifest["limits"]

        conversation = SimpleNamespace(gateway_errors=[])
        gateway = run_pilot.muse_factory(guard, limits)(conversation)
        self.assertEqual(gateway.max_input_tokens, limits["max_input_tokens_per_request"])
        self.assertEqual(gateway.max_output_tokens, limits["max_output_tokens_per_request"])
        # The runtime accepts only the exact gateway type.
        self.assertIs(type(gateway), run_pilot.MuseGateway)
        with self.assertRaises(run_pilot.MuseGatewayError):
            gateway.step({}, [])
        self.assertEqual(conversation.gateway_errors, ["isolated_eval_required"])
        self.assertEqual(guard.snapshot()["settled_requests"], 0)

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
