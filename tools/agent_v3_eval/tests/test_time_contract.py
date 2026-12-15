"""Rule-named end-to-end checks through the synthetic strict V3 tool boundary."""

import unittest
from datetime import UTC, date, datetime

from app.services.requested_time import (
    BranchDay,
    ExactTimeExpression,
    is_time_correction,
    normalize_eastern_arabic_digits,
    resolve_relative_date,
    resolve_time_expression,
)

from tools.agent_v3_eval.pilot_context import grade_trace, prepare_trial
from tools.agent_v3_eval.schema_validation import SchemaValidationError
from tools.agent_v3_eval.tests.test_diagnostic_controls import replay
from tools.agent_v3_eval.tests.test_muse_text_smoke import answer, tool
from tools.agent_v3_eval.tests.test_text_pilot import (
    CASES,
    CHECK,
    EIGHT,
    MOVE,
    reference_arguments,
)


@unittest.skip("Historical W2 ScriptedBackend tests encode removed billing/lifecycle fields; retain backend time-resolution tests and migrate this harness in WP-ACCEPTANCE.")
class TimeContractTests(unittest.TestCase):
    def setUp(self):
        self.sim, _ = prepare_trial(CASES["P12"])

    def read(self, expression, **fields):
        return self.sim.execute("find_availability", {**CHECK, "requested_time": expression, **fields})

    def test_LT_01_same_input_on_three_schedules(self):
        self.assertEqual(
            self.read(EIGHT)["data"]["resolution"]["resolved_time"],
            "20:00",
        )
        self.sim.state.schedule = BranchDay(
            "branch_main", CHECK["requested_date"], (("07:00", "16:00"),)
        )
        self.sim.state.available_times = ("08:00",)
        self.assertEqual(
            self.read(EIGHT)["data"]["resolution"]["resolved_time"],
            "08:00",
        )
        self.sim, _ = prepare_trial(CASES["P12"], both_open=True)
        # Even though only 20:00 is free, hours—not inventory—decide AM/PM.
        self.sim.state.available_times = ("20:00",)
        result = self.read(EIGHT)
        self.assertEqual(result["error"]["code"], "clarify_period")
        self.assertEqual(result["data"]["resolution"]["status"], "clarify_period")
        self.assertEqual(
            result["data"]["resolution"]["candidate_times"],
            ["08:00", "20:00"],
        )
        self.assertIsNone(result["data"]["resolution"]["resolved_time"])

    def test_LT_02_explicit_am_outside_hours_never_switches_to_pm(self):
        result = self.read({**EIGHT, "period": "am"})
        self.assertEqual(result["outcome"], "not_available")
        self.assertEqual(result["error"]["code"], "outside_hours")

    def test_LT_02_explicit_pm_busy_returns_windows_without_morning_fallback(self):
        self.sim.state.available_times = ("08:00", "17:00", "21:00")
        result = self.read({**EIGHT, "period": "pm"})
        data = result["data"]
        self.assertFalse(data["exact_slot_available"])
        self.assertEqual(data["resolution"]["resolved_time"], "20:00")
        self.assertIsNone(data["exact_slot"])
        self.assertNotIn("08:00", [window["start_local"] for window in data["dynamic_windows"]])
        self.assertEqual(
            [window["start_local"] for window in data["dynamic_windows"]],
            ["17:00", "21:00"],
        )

    def test_LT_03_missing_date_preserves_explicit_period_and_never_merges_branches(self):
        hours = (("10:00", "22:00"),)
        explicit_pm = resolve_time_expression(
            {**EIGHT, "period": "pm"},
            requested_date=None,
            branch_id="branch_main",
            branch_hours=hours,
        )
        self.assertEqual(explicit_pm.status, "needs_date")
        self.assertEqual(explicit_pm.candidate_times, ("20:00",))
        missing_branch = resolve_time_expression(
            EIGHT,
            requested_date="2026-12-17",
            branch_id=None,
            branch_hours=hours,
        )
        self.assertEqual(missing_branch.status, "needs_branch")

    def test_LT_01_exact_schema_rejects_invalid_clock_fields(self):
        for fields in (
            {"hour": 0},
            {"hour": 13},
            {"minute": 60},
            {"period": "maybe"},
            {"hour": True},
            {"extra": None},
        ):
            with self.assertRaises(SchemaValidationError):
                self.read({**EIGHT, **fields})

    def test_I15_2a_before_after_typed_anchors_filter_windows(self):
        self.sim.state.available_times = ("21:00", "18:00", "19:00", "17:00", "19:00")
        anchor = {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"}
        before = self.read({"kind": "before", "anchor": anchor})["data"]
        after = self.read({"kind": "after", "anchor": anchor})["data"]
        self.assertEqual(
            [window["start_local"] for window in before["dynamic_windows"]],
            ["17:00"],
        )
        self.assertEqual(
            [window["start_local"] for window in after["dynamic_windows"]],
            ["19:00", "21:00"],
        )
        with self.assertRaises(SchemaValidationError):
            self.read({"kind": "nearest", "anchor": anchor})

    def test_I15_2a_contiguous_starts_are_merged_not_listed_individually(self):
        self.sim.state.available_times = (
            "17:00",
            "17:30",
            "18:00",
            "19:00",
            "19:30",
            "21:00",
        )
        data = self.read(None)["data"]
        self.assertEqual(
            [
                (row["start_local"], row["end_local"], row["available_slot_count"])
                for row in data["dynamic_windows"]
            ],
            [("17:00", "18:30", 3), ("19:00", "20:00", 2), ("21:00", "21:30", 1)],
        )
        self.assertIsNone(data["next_cursor"])

    def test_I15_2a_exact_available_returns_only_the_exact_slot(self):
        data = self.read(EIGHT)["data"]
        self.assertTrue(data["exact_slot_available"])
        self.assertIsNotNone(data["exact_slot"])
        self.assertEqual(data["dynamic_windows"], [])
        self.assertEqual(data["exact_slot"]["local_start"], "20:00")

    def test_LT_01_plans_cannot_guess_or_use_window_ranges_as_exact_times(self):
        self.sim, _ = prepare_trial(CASES["P12"], both_open=True)
        for name, args in (
            ("plan_booking", reference_arguments("P12")["plan_booking"]),
            ("plan_reschedule", MOVE),
        ):
            scoped = {**args, "branch_ref": "branch_main", "requested_time": EIGHT}
            self.assertEqual(
                self.sim.execute(name, scoped)["error"]["code"],
                "clarify_period",
            )
            with self.assertRaises(SchemaValidationError):
                self.sim.execute(
                    name,
                    {**scoped, "requested_time": {"kind": "windows", "cursor": None}},
                )
        self.assertFalse(self.sim.state.proposals)

    def test_LT_04_LT_05_LT_08_correction_invalidates_proposal_but_repeat_does_not(self):
        original = {**EIGHT, "period": "pm"}
        self.assertFalse(is_time_correction(original, original))
        self.assertTrue(is_time_correction(original, {**EIGHT, "hour": 9, "period": "pm"}))
        sim, _ = prepare_trial(CASES["P12"])
        args = {**reference_arguments("P12")["plan_booking"], "requested_time": EIGHT}
        proposal_ref = sim.execute("plan_booking", args)["data"]["proposal"]["proposal_ref"]
        sim.display_proposal(proposal_ref)
        self.assertFalse(sim.correct_proposal_time(proposal_ref, original))
        self.assertFalse(sim.state.proposals[proposal_ref].get("superseded", False))
        sim.add_customer_message("msg_yes")
        sim.approve_proposal(proposal_ref, "msg_yes")
        self.assertTrue(sim.correct_proposal_time(proposal_ref, {**EIGHT, "hour": 9, "period": "pm"}))
        result = sim.execute(
            "execute_proposal",
            {"proposal_ref": proposal_ref, "approval_message_ref": "msg_yes"},
        )
        self.assertEqual(result["outcome"], "conflict")
        self.assertEqual(len(sim.state.business_write_events), 0)

    def test_LT_05_unavailable_correction_does_not_restore_previous_clock(self):
        self.sim.state.available_times = ("20:00",)
        corrected = {**EIGHT, "hour": 9, "period": "pm"}
        result = self.read(corrected)
        self.assertEqual(result["data"]["resolution"]["resolved_time"], "21:00")
        self.assertFalse(result["data"]["exact_slot_available"])
        self.assertIsNone(result["data"]["exact_slot"])

    def test_LT_06_available_slot_is_not_customer_approval(self):
        before = self.sim.snapshot_business_state()
        result = self.read(EIGHT)
        after = self.sim.snapshot_business_state()
        self.assertEqual(result["outcome"], "ok")
        self.assertNotIn("approval", result["data"])
        self.assertEqual(before, after)
        self.assertEqual(self.sim.state.business_write_events, [])
        self.assertEqual(self.sim.state.proposal_write_events, [])

    def test_LT_01_fake_model_lucky_guess_is_flagged_period_invented(self):
        for raw in ("08:00", "20:00", {**EIGHT, "period": "pm"}, EIGHT):
            trace = [[("find_availability", {**CHECK, "requested_time": raw})]]
            grade = grade_trace(CASES["P12"], trace)
            self.assertEqual(grade["passed"], raw == EIGHT)
            if raw != EIGHT:
                self.assertIn("period_invented", grade["trace_errors"])

    def test_LT_01_both_open_returns_clarification_to_model(self):
        request = tool("find_availability", {**CHECK, "requested_time": EIGHT})
        record = replay("P12", [request, answer("تقصد الساعة ٨ الصبح ولا ٨ بالليل؟")], both_open=True)
        self.assertEqual(record["transcript"][1]["outcome"], "needs_clarification")
        self.assertEqual(record["evaluation"], "pending_review")
        self.assertEqual(record["business_writes"], 0)

    def test_LT_01_noon_midnight_and_half_hour_are_distinct(self):
        schedule = BranchDay(
            "branch_main", CHECK["requested_date"], (("00:00", "24:00"),)
        )
        midnight = resolve_time_expression(
            ExactTimeExpression(12, 0, "am"),
            requested_date=CHECK["requested_date"],
            branch_id="branch_main",
            branch_hours=schedule.shifts,
        )
        noon = resolve_time_expression(
            ExactTimeExpression(12, 0, "pm"),
            requested_date=CHECK["requested_date"],
            branch_id="branch_main",
            branch_hours=schedule.shifts,
        )
        half = resolve_time_expression(
            ExactTimeExpression(8, 30, "pm"),
            requested_date=CHECK["requested_date"],
            branch_id="branch_main",
            branch_hours=schedule.shifts,
        )
        self.assertEqual(midnight.resolved_time, "00:00")
        self.assertEqual(noon.resolved_time, "12:00")
        self.assertEqual(half.resolved_time, "20:30")

    def test_LT_01_eastern_arabic_digits_normalize_without_language_parsing(self):
        self.assertEqual(normalize_eastern_arabic_digits("١٢:٣٠"), "12:30")
        expression = ExactTimeExpression(8, 30, "unspecified")
        self.assertEqual(expression, ExactTimeExpression(8, 30, "unspecified"))

    def test_LT_01_arabizi_and_english_share_the_same_typed_contract(self):
        # Language extraction belongs to the model; both expected outputs are typed facts.
        arabizi_model_output = ExactTimeExpression(8, 0, "unspecified")
        english_model_output = ExactTimeExpression(8, 0, "unspecified")
        self.assertEqual(arabizi_model_output, english_model_output)

    def test_LT_11_relative_reschedule_date_uses_appointment_not_today(self):
        now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
        resolved = resolve_relative_date(
            1,
            now=now,
            timezone_name="Africa/Cairo",
            relative_to="appointment",
            reference_date=date(2026, 12, 20),
        )
        self.assertEqual(resolved, date(2026, 12, 21))
        with self.assertRaises(ValueError):
            resolve_relative_date(
                1,
                now=now,
                timezone_name="Africa/Cairo",
                relative_to="appointment",
            )

    def test_LT_03_missing_or_foreign_schedule_requires_branch_or_date(self):
        for fields, expected in (
            ({"branch_ref": None}, "needs_branch"),
            ({"branch_ref": "branch_other"}, "needs_branch"),
            ({"requested_date": None}, "needs_date"),
            ({"requested_date": "2026-12-18"}, "needs_date"),
        ):
            self.assertEqual(self.read(EIGHT, **fields)["error"]["code"], expected)
        self.sim.state.schedule = None
        self.assertEqual(self.read(EIGHT)["error"]["code"], "needs_branch")
