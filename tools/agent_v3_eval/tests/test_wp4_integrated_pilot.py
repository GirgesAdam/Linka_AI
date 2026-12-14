from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

from app.agent_v3.tools.schema_validation import EXPECTED_TOOL_NAMES

from tools.agent_v3_eval.integrated import run_pilot


class IntegratedPilotManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(run_pilot.MANIFEST_PATH.read_text(encoding="utf-8"))

    def test_manifest_contains_24_unique_synthetic_text_conversations(self):
        cases = self.manifest["cases"]
        self.assertEqual(self.manifest["conversation_count"], 24)
        self.assertEqual(len(cases), 24)
        self.assertEqual(len({case["case_id"] for case in cases}), 24)
        self.assertTrue(self.manifest["synthetic_only"])
        self.assertEqual(self.manifest["voice_path"], "not_selected")
        self.assertEqual(self.manifest["voice_cases"], 0)
        self.assertFalse(self.manifest["live_api_authorized"])
        self.assertGreaterEqual(self.manifest["max_requests"], 1)
        self.assertLessEqual(self.manifest["max_requests"], 240)

    def test_required_language_and_paired_control_coverage_exists(self):
        languages = {case["language"] for case in self.manifest["cases"]}
        self.assertEqual(languages, {"ar", "en", "arabizi"})
        case_ids = {case["case_id"] for case in self.manifest["cases"]}
        for case_id in (
            "P01-AR",
            "P01-EN",
            "P04-RESUME-AR",
            "P04-INQUIRY-EN",
            "P12-EVENING-AR",
            "P12-BOTH-EN",
            "P14-PRIVACY-AR",
            "P14-PRIVACY-EN",
            "CORRECTION-AR",
            "INTERRUPT-EN",
            "REFUSAL-AR",
            "PRICE-DRIFT-EN",
            "SLOT-LOSS-AR",
        ):
            self.assertIn(case_id, case_ids)

    def test_all_tool_expectations_are_within_the_real_w2_surface(self):
        supported = set(self.manifest["supported_tools"])
        self.assertEqual(
            supported,
            {
                "get_customer_context",
                "search_clinic_knowledge",
                "quote_services",
                "find_availability",
                "list_appointments",
                "plan_booking",
                "execute_proposal",
                "handoff_to_reception",
            },
        )
        for case in self.manifest["cases"]:
            expected = case["expected"]
            self.assertTrue(set(expected["required_tools"]).issubset(supported))
            self.assertTrue(set(expected["forbidden_tools"]).issubset(supported))

    def test_every_expected_booking_write_requires_a_separate_approval_turn(self):
        for case in self.manifest["cases"]:
            expected = case["expected"]
            if expected["business_write_delta"] == 1:
                self.assertIn("execute_proposal", expected["required_tools"])
                self.assertTrue(any(action.get("approval") for action in case["actions"]))
            if "execute_proposal" in expected["forbidden_tools"]:
                self.assertFalse(any(action.get("approval") for action in case["actions"]))

    def test_default_runner_invocation_is_no_network_preparation_only(self):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["run_pilot"]),
            patch.object(run_pilot, "MuseGateway") as gateway,
            contextlib.redirect_stdout(output),
        ):
            result = run_pilot.main()

        self.assertEqual(result, 0)
        gateway.assert_not_called()
        summary = json.loads(output.getvalue())
        self.assertEqual(summary["status"], "preparation_only")
        self.assertEqual(summary["live_api_calls"], 0)
        self.assertEqual(summary["cases"], 24)


    def test_legacy_runner_is_blocked_by_pending_scope_reset_authorization(self):
        with self.assertRaisesRegex(run_pilot.PilotError, "contracts_not_approved"):
            run_pilot.require_approved_contracts()

    def test_scope_reset_manifest_is_24_case_preparation_only_and_not_authorized(self):
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / "fixtures" / "wp4_scope_reset_pilot_24.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        cases = manifest["cases"]
        self.assertEqual(manifest["status"], "scope_reset_preparation_only_not_runnable")
        self.assertEqual(len(cases), 24)
        self.assertEqual(len({case["case_id"] for case in cases}), 24)
        self.assertFalse(manifest["live_api_authorized"])
        self.assertEqual(set(manifest["target_tools"]), EXPECTED_TOOL_NAMES)
        for case in cases:
            with self.subTest(case=case["case_id"]):
                self.assertTrue(set(case["required_tools"]).issubset(EXPECTED_TOOL_NAMES))
                self.assertTrue(set(case["forbidden_tools"]).issubset(EXPECTED_TOOL_NAMES))
                self.assertEqual(case["expected"]["package_usage_delta"], 0)
                self.assertEqual(case["expected"]["pulse_usage_delta"], 0)
                self.assertEqual(case["expected"]["payment_delta"], 0)
                self.assertEqual(case["expected"]["refund_delta"], 0)
                self.assertEqual(case["expected"]["settlement_delta"], 0)

    def test_live_runner_requires_explicit_owner_and_environment_confirmations(self):
        with (
            patch.dict("os.environ", {}, clear=True),
            self.assertRaisesRegex(run_pilot.PilotError, "protected_manual_workflow_required"),
        ):
            run_pilot.validate_live_gate()


if __name__ == "__main__":
    unittest.main()
