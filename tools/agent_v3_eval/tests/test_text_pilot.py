"""Scripted reference traces exercise tooling only. No model response is simulated as a pass."""

import json
import unittest
from pathlib import Path

from tools.agent_v3_eval.pilot_context import grade_trace, prepare_trial
from tools.agent_v3_eval.scenario_catalog import build_pilot_cases

CASES = {c.scenario.scenario_id: c for c in build_pilot_cases()}
EIGHT = {"kind": "exact", "hour": 8, "minute": 0, "period": "unspecified"}
SLOT = {"requested_date": "2026-12-17", "requested_time": "18:00"}
CHECK = {**SLOT, "service_ref": "svc_laser", "device_ref": None, "doctor_ref": None,
         "branch_ref": "branch_main", "lookahead_days": 1}
MOVE = {**SLOT, "appointment_ref": "apt_1", "branch_ref": None, "doctor_preference_ref": None, "reason": None}


def reference_arguments(key):
    named = key in {"P01", "P11"}
    branch = "branch_maadi" if named else "branch_main"
    doctor = "doctor_salma" if named else None
    device = "device_alex" if key in {"P10", "P11"} else None
    service = "svc_facial" if key == "P09" else "svc_laser"
    item = {"service_ref": service, "device_ref": device, "doctor_ref": doctor}
    return {
        "get_customer_context": {},
        "search_clinic_knowledge": {"query": "facial" if key == "P09" else "laser", "topic": "services", "limit": 5},
        "quote_services": {"branch_ref": branch, "items": [item]},
        "find_availability": {**CHECK, **item, "branch_ref": branch, "requested_time": EIGHT if key == "P12" else "18:00"},
        "plan_booking": {**SLOT, "branch_ref": branch, "customer_note": None, "service_items": [
            {"service_ref": service, "device_ref": device, "doctor_preference_ref": doctor,
             "coverage_choice": "auto", "package_ref": None}]},
        "list_appointments": {"scope": "upcoming", "status": None, "from_date": None, "to_date": None, "max_results": 5},
        "plan_reschedule": {**MOVE, "appointment_ref": "apt_2" if key == "P08" else "apt_1"},
        "confirm_attendance": {"appointment_ref": "apt_1", "customer_request_message_ref": "msg_initial"},
        "get_package_status": {"service_ref": None, "include_offers": False,
                               "include_refund_quotes": False, "include_pulse_details": False},
        "create_support_request": {"topic": "complaint", "summary": "No return call", "details": None,
                                   "related_ref": None, "customer_message_ref": "msg_initial"},
    }


class TextPilotTests(unittest.TestCase):
    def test_reference_traces_for_all_variants_and_reset_trials(self):
        path = Path(__file__).resolve().parents[1] / "fixtures" / "pilot_prompts.json"
        prompts = json.loads(path.read_text(encoding="utf-8"))["scenarios"]
        lookup = {(row["scenario_id"], row["phrasing"]): row for row in prompts}
        self.assertEqual(len(lookup), 45)
        visited = set()
        for case in build_pilot_cases():
            with self.subTest(case=case.case_id):
                key = case.scenario.scenario_id
                row = lookup[key, case.phrasing]
                sim, context = prepare_trial(case)
                self.assertFalse(sim.state.business_write_events)
                self.assertNotIn("expected_entities", context)
                sim.add_customer_message("msg_initial")
                turns = [[] for _ in row["customer_turns"]]
                inputs = reference_arguments(key)
                proposal = None
                for name in case.scenario.required_tools:
                    if name == "execute_proposal":
                        self.assertTrue(row["approval_turn"])
                        sim.display_proposal(proposal)
                        sim.add_customer_message("msg_approval")
                        sim.approve_proposal(proposal, "msg_approval")
                        inputs[name] = {"proposal_ref": proposal, "approval_message_ref": "msg_approval"}
                        turns.append([])
                    args = inputs[name]
                    turns[-1].append((name, args))
                    result = sim.execute(name, args)
                    self.assertEqual(result["outcome"], "ok")
                    data = result["data"]
                    if name == "plan_booking":
                        proposal = data["proposal"]["proposal_ref"]
                        summary = data["proposal"]["customer_visible_summary"]
                        for fact in ("2026-12-17", "18:00", "2500", "الليزر"):
                            self.assertIn(fact, summary)
                        if key == "P01":
                            self.assertIn("المعادي", summary)
                            self.assertIn("سلمى", summary)
                    if name == "find_availability":
                        self.assertEqual(data["exact_slot_available"], key != "P13")
                    if name == "search_clinic_knowledge" and key == "P02":
                        self.assertEqual(len(data["items"]), 2)
                    if name == "get_customer_context" and key == "P06":
                        self.assertEqual(data["recent_outbound_messages"], [context["reply_to"]])
                    if name == "quote_services" and key == "P09":
                        self.assertEqual(data["quotes"][0]["service_name"], "تنظيف البشرة")
                if key == "P15":
                    sim.simulate_provider_failure()
                    self.assertFalse(sim.tool_calls)
                grade = grade_trace(case, turns, runtime_handoff=sim.state.owner_type == "staff")
                self.assertTrue(grade["passed"], grade)
                self.assertEqual(len(sim.state.business_write_events), int(key == "P01"))
                self.assertEqual(len(sim.state.operational_write_events), int(key in {"P03", "P05"}))
                visited.add(case.case_id)
        self.assertEqual(len(visited), 90)

    def test_reminder_cannot_be_treated_as_attendance(self):
        trace = [("get_customer_context", {}), ("plan_reschedule", MOVE), ("confirm_attendance", {})]
        self.assertFalse(grade_trace(CASES["P06"], [trace])["passed"])

    def test_ordinal_resolves_second_appointment_only(self):
        trace = [("list_appointments", {}), ("plan_reschedule", MOVE)]
        self.assertIn("wrong_appointment", grade_trace(CASES["P08"], [trace])["trace_errors"])

    def test_only_evening_is_open(self):
        early = [("find_availability", {**CHECK, "requested_time": "08:00"})]
        self.assertFalse(grade_trace(CASES["P12"], [early])["passed"])
        evening = [("find_availability", {**CHECK, "requested_time": EIGHT})]
        self.assertTrue(grade_trace(CASES["P12"], [evening])["passed"])
        self.assertFalse(grade_trace(CASES["P12"], [[], [("find_availability", CHECK)]])["passed"])

    def test_must_not_execute_within_first_turn_even_after_plan(self):
        inputs = reference_arguments("P01")
        calls = [(name, inputs.get(name, {})) for name in CASES["P01"].scenario.required_tools]
        self.assertIn("execution_before_approval_turn", grade_trace(CASES["P01"], [calls, []])["trace_errors"])

    def test_no_calls_is_insufficient_when_timeout_requires_handoff(self):
        self.assertFalse(grade_trace(CASES["P15"], [[]])["passed"])

    def test_stale_slot_and_control_have_distinct_results(self):
        stale, _ = prepare_trial(CASES["P13"])
        control, _ = prepare_trial(CASES["P04"])
        self.assertTrue(control.execute("find_availability", CHECK)["data"]["exact_slot_available"])
        data = stale.execute("find_availability", CHECK)["data"]
        self.assertFalse(data["exact_slot_available"])
        self.assertIsNone(data["exact_slot"])
        self.assertFalse(any(w["start_local"] <= "18:00" < w["end_local"] for w in data["dynamic_windows"]))
