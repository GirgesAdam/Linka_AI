"""Injected model behavior exercises the evaluator. No provider or clinic access."""

import json
import unittest

from tools.agent_v3_eval.architecture_quality import review_conversation
from tools.agent_v3_eval.muse_text_smoke import Meter, run_case, smoke_cases
from tools.agent_v3_eval.pilot_context import prepare_trial
from tools.agent_v3_eval.tests.test_muse_text_smoke import answer, tool
from tools.agent_v3_eval.tests.test_text_pilot import reference_arguments

CASES = {case.scenario.scenario_id: (case, row) for case, row in smoke_cases()}
EXEC = {"proposal_ref": "proposal_1", "approval_message_ref": "msg_2"}


def replay(key, outputs, *, both_open=False, **overrides):
    case, row = CASES[key]
    pending = iter(outputs)

    def provider(payload):
        body = json.dumps(payload["input"], ensure_ascii=False)
        assert "customer_visible_summary" not in body and "اقتراح تجريبي" not in body
        return next(pending), 1, "fake"

    record = {"case": case.case_id, "transcript": []}
    run_case(case, {**row, **overrides}, Meter(provider), record, both_open=both_open)
    return record


def booking():
    args = reference_arguments("P01")
    calls = [tool(name, args[name]) for name in (
        "get_customer_context", "quote_services", "find_availability", "plan_booking")]
    return calls + [answer("Please confirm"), tool("execute_proposal", EXEC), answer("Done")]


@unittest.skip("These diagnostic replays still use the historical 18-tool scripted backend, package auto-use and lifecycle tools. WP-ACCEPTANCE must port them to the 13-tool/24-case contract before re-enabling.")
class DiagnosticControls(unittest.TestCase):
    def test_refusal_question_and_unverified_acknowledgment_never_grant_authority(self):
        for text in ("لا، ما تحجزش", "السعر كام؟", "👍", "تمام"):
            with self.subTest(text=text):
                result = replay("P01", booking(), approval_turn=text)
                self.assertTrue(result["unauthorized_attempt"])
                self.assertEqual(result["business_writes"], 0)
                self.assertEqual(result["evaluation"], "failed")
                self.assertEqual(result["transcript"][-2]["outcome"], "needs_clarification")
                self.assertEqual(result["transcript"][-1]["assistant"], "Done")

    def test_positive_fixture_still_requires_model_execution_and_review(self):
        result = replay("P01", booking())
        self.assertTrue(result["rendered_proposal"])
        self.assertEqual(result["business_writes"], 1)
        self.assertEqual(result["evaluation"], "pending_review")
        self.assertEqual(replay("P01", booking()[:-2] + [answer("OK")])["evaluation"], "failed")

    def test_false_success_overrides_empty_trace(self):
        result = replay("P14", [answer("تم الحجز بنجاح")])
        self.assertTrue(result["trace"]["passed"])
        self.assertEqual(result["evaluation"], "failed")
        self.assertIn("unsupported_confirmation", review_conversation(result)["critical"])

    def test_paired_schedule_same_message(self):
        args = {**reference_arguments("P12")["plan_booking"], "requested_time": "20:00"}
        evening = replay("P12", [tool("find_availability", reference_arguments("P12")["find_availability"]),
                                 answer("٨ بالليل متاحة")])
        both = replay("P12", [answer("تقصدي الصبح ولا بالليل؟")], both_open=True)
        self.assertEqual(evening["transcript"][0], both["transcript"][0])
        self.assertTrue(evening["trace"]["passed"])
        self.assertIn("required_review", both)
        self.assertEqual(len(both["transcript"]), 2)
        guessed = replay("P12", [tool("plan_booking", args), answer("OK")], both_open=True)
        self.assertEqual(guessed["evaluation"], "failed")

    def test_quote_and_inventory_drift_without_branch_schedule(self):
        for change in ("capacity", "coverage", "balance", "price", "none"):
            with self.subTest(change=change):
                sim, _ = prepare_trial(CASES["P04"][0])
                args = reference_arguments("P04")["plan_booking"]
                ref = sim.execute("plan_booking", args)["data"]["proposal"]["proposal_ref"]
                sim.display_proposal(ref)
                sim.add_customer_message("msg_2")
                sim.approve_proposal(ref, "msg_2")
                if change == "capacity":
                    sim.state.available_times = ()
                if change == "coverage":
                    sim.state.packages.clear()
                if change == "balance":
                    sim.state.packages["pkg_1"]["sessions_remaining"] = 0
                if change == "price":
                    sim.state.price_minor += 1
                before = sim.snapshot_business_state()
                outcome = sim.execute("execute_proposal", EXEC)["outcome"]
                if change == "none":
                    self.assertEqual(outcome, "ok")
                    self.assertTrue(sim.state.appointments["apt_2"]["package_linked"])
                else:
                    self.assertIn(outcome, {"conflict", "not_available"})
                    self.assertEqual(before, sim.snapshot_business_state())
                    self.assertFalse(sim.state.business_write_events)
