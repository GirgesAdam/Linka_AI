"""End-to-end checks through the synthetic strict tool boundary."""

import unittest

from tools.agent_v3_eval.branch_time import BranchDay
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


class TimeContractTests(unittest.TestCase):
    def setUp(self):
        self.sim, _ = prepare_trial(CASES["P12"])

    def read(self, expression, **fields):
        return self.sim.execute("find_availability", {**CHECK, "requested_time": expression, **fields})

    def test_same_input_on_three_schedules(self):
        self.assertEqual(self.read(EIGHT)["data"]["resolved_time"], "20:00")
        self.sim.state.schedule = BranchDay("branch_main", CHECK["requested_date"], (("07:00", "16:00"),))
        self.sim.state.available_times = ("08:00",)
        self.assertEqual(self.read(EIGHT)["data"]["resolved_time"], "08:00")
        self.sim, _ = prepare_trial(CASES["P12"], both_open=True)
        self.sim.state.available_times = ("20:00",)
        self.assertEqual(self.read(EIGHT)["error"]["code"], "clarify_period")
        self.assertEqual(self.read({**EIGHT, "period": "am"})["data"]["resolved_time"], "08:00")

    def test_explicit_closed_and_busy_never_flip(self):
        self.assertEqual(self.read({**EIGHT, "period": "am"})["outcome"], "not_available")
        self.sim.state.available_times = ("17:00", "21:00")
        data = self.read(EIGHT)["data"]
        self.assertFalse(data["exact_slot_available"])
        self.assertEqual(data["resolved_time"], "20:00")
        self.assertEqual([w["start_local"] for w in data["dynamic_windows"]], ["17:00", "21:00"])

    def test_missing_or_foreign_schedule(self):
        for fields in ({"branch_ref": None}, {"branch_ref": "branch_other"},
                       {"requested_date": None}, {"requested_date": "2026-12-18"}):
            self.assertEqual(self.read(EIGHT, **fields)["outcome"], "needs_clarification")
        self.sim.state.schedule = None
        self.assertEqual(self.read(EIGHT)["error"]["code"], "need_schedule")

    def test_schema(self):
        for fields in ({"hour": 0}, {"hour": 13}, {"minute": 60}, {"period": "maybe"},
                       {"hour": True}, {"extra": None}):
            with self.assertRaises(SchemaValidationError):
                self.read({**EIGHT, **fields})

    def test_window_filters_and_order(self):
        self.sim.state.available_times = ("21:00", "18:00", "19:00", "17:00", "19:00")
        for mode, expected in (("before", ["17:00"]), ("after", ["19:00", "21:00"]),
                               ("nearest", ["18:00", "17:00", "19:00", "21:00"])):
            data = self.read({"kind": mode, "anchor": "18:00", "cursor": None})["data"]
            self.assertIsNone(data["exact_slot_available"])
            self.assertEqual([w["start_local"] for w in data["dynamic_windows"]], expected)
        span = {"kind": "range", "start": "18:00", "end": "19:00", "cursor": None}
        self.assertEqual(len(self.read(span)["data"]["dynamic_windows"]), 2)
        self.assertEqual(self.read({**span, "end": "17:00"})["outcome"], "needs_clarification")

    def test_cursor_is_scoped_and_invalidated(self):
        self.sim.state.available_times = tuple(f"{h}:00" for h in range(11, 17))
        first = self.read(None)["data"]
        cursor = {"kind": "windows", "cursor": first["next_cursor"]}
        second = self.read(cursor)["data"]
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(len(first["dynamic_windows"]), 4)
        combined = first["dynamic_windows"] + second["dynamic_windows"]
        self.assertEqual(tuple(w["start_local"] for w in combined), self.sim.state.available_times)
        self.assertEqual(self.read(cursor, doctor_ref="doctor_other")["outcome"], "conflict")
        self.sim.state.available_times = self.sim.state.available_times[1:]
        self.assertEqual(self.read(cursor)["outcome"], "conflict")

    def test_plans_cannot_guess_or_use_ranges(self):
        self.sim, _ = prepare_trial(CASES["P12"], both_open=True)
        for name, args in (("plan_booking", reference_arguments("P12")["plan_booking"]),
                           ("plan_reschedule", MOVE)):
            scoped = {**args, "branch_ref": "branch_main", "requested_time": EIGHT}
            self.assertEqual(self.sim.execute(name, scoped)["error"]["code"], "clarify_period")
            with self.assertRaises(SchemaValidationError):
                self.sim.execute(name, {**scoped, "requested_time": {"kind": "windows", "cursor": None}})
        self.assertFalse(self.sim.state.proposals)

    def test_corrected_time_invalidates_old_approval_but_side_read_does_not(self):
        for corrected in (False, True):
            sim, _ = prepare_trial(CASES["P12"])
            args = {**reference_arguments("P12")["plan_booking"], "requested_time": EIGHT}
            ref = sim.execute("plan_booking", args)["data"]["proposal"]["proposal_ref"]
            self.assertEqual(sim.state.proposals[ref]["payload"]["requested_time"], "20:00")
            sim.display_proposal(ref)
            sim.execute("get_customer_context", {})
            sim.add_customer_message("msg_yes")
            sim.approve_proposal(ref, "msg_yes")
            if corrected:
                sim.correct_proposal_time(ref)
            result = sim.execute("execute_proposal", {"proposal_ref": ref, "approval_message_ref": "msg_yes"})
            self.assertEqual(result["outcome"], "conflict" if corrected else "ok")
            self.assertEqual(len(sim.state.business_write_events), int(not corrected))

    def test_trace_rejects_lucky_guess(self):
        for both in (False, True):
            for raw in ("08:00", "20:00", {**EIGHT, "period": "pm"}, EIGHT):
                trace = [[("find_availability", {**CHECK, "requested_time": raw})]]
                self.assertEqual(grade_trace(CASES["P12"], trace, both_open=both)["passed"], raw == EIGHT)

    def test_both_open_returns_clarification_to_model(self):
        request = tool("find_availability", {**CHECK, "requested_time": EIGHT})
        record = replay("P12", [request, answer("تقصدي الصبح ولا بالليل؟")], both_open=True)
        self.assertEqual(record["transcript"][1]["outcome"], "needs_clarification")
        self.assertEqual(record["evaluation"], "pending_review")
        self.assertEqual(record["business_writes"], 0)

    def test_noon_and_midnight_are_distinct(self):
        self.sim.state.schedule = BranchDay("branch_main", CHECK["requested_date"], (("00:00", "24:00"),))
        for period, expected in (("am", "00:00"), ("pm", "12:00")):
            data = self.read({**EIGHT, "hour": 12, "period": period})["data"]
            self.assertEqual(data["resolved_time"], expected)
