"""Offline probes outside the 90 conversations. Only synthetic data."""

import unittest
from copy import deepcopy

from tools.agent_v3_eval.graders import grade_tool_selection
from tools.agent_v3_eval.scenario_catalog import SCENARIOS
from tools.agent_v3_eval.scripted_backend import ScriptedBackend

REQUEST = {"customer_request_message_ref": "msg_1"}
SUPPORT = {"topic": "complaint", "summary": "Synthetic complaint", "details": None,
               "related_ref": None, "customer_message_ref": "msg_1"}
FOLLOW = dict(REQUEST, reason="Requested contact", requested_date="2026-12-15",
              requested_time="11:00", related_ref=None)
HANDOFF = {"category": "customer_request", "reason": "Reception requested", "summary": "Synthetic",
               "missing_information": [], "linked_ref": None}
CANCEL = {"appointment_ref": "apt_1", "customer_reason": "Customer request"}
CHANGE = {"appointment_ref": "apt_1", "changes": [
    {"action": "add", "service_ref": "svc_skin", "coverage_choice": "standard",
         "package_ref": None, "offer_ref": None, "doctor_preference_ref": None}
]}
CASES = {
    "get_request_status": {"request_ref": None, "request_kind": "all"},
    "plan_service_change": CHANGE,
    "plan_cancellation": CANCEL,
    "plan_package_purchase": {"offer_ref": "offer_1", "branch_ref": "branch_main", "purchase_kind": "service_package"},
    "confirm_attendance": dict(REQUEST, appointment_ref="apt_1"),
    "create_support_request": SUPPORT,
    "schedule_follow_up": FOLLOW,
    "record_contact_preference": dict(REQUEST, preference="marketing_consent", value=True),
    "handoff_to_reception": HANDOFF,
}


@unittest.skip("Historical 18-tool lifecycle supplemental tests are superseded by the 13-tool reception-owned scope.")
class SupplementalTests(unittest.TestCase):
    def setUp(self):
        self.sim = ScriptedBackend()
        self.sim.add_customer_message("msg_1")

    def test_complement_of_pilot_runs_against_draft_input_and_result_schemas(self):
        pilot = {tool for case in SCENARIOS for tool in case.required_tools}
        self.assertEqual(pilot & set(CASES), {"confirm_attendance", "create_support_request"})
        self.assertEqual(pilot | set(CASES), set(self.sim.tools))
        self.assertEqual(len(pilot | set(CASES)), 18)
        for tool, args in CASES.items():
            with self.subTest(tool=tool):
                sim = ScriptedBackend()
                sim.add_customer_message("msg_1")
                before = sim.snapshot_business_state()
                result = sim.execute(tool, deepcopy(args))
                self.assertEqual(result["outcome"], "ok")
                self.assertFalse(sim.state.business_write_events)
                if tool in sim.PLAN_TOOLS:
                    self.assertEqual(before, sim.snapshot_business_state())
                    self.assertTrue(result["data"]["proposal"]["approval_required"])
                if tool in sim.OPERATIONAL_WRITE_TOOLS:
                    sim.execute(tool, args)
                    self.assertEqual(len(sim.state.operational_write_events), 1)
                if tool == "record_contact_preference":
                    self.assertTrue(sim.state.marketing_consent)
                    self.assertEqual(before["whatsapp_opt_in"], sim.state.whatsapp_opt_in)

    def test_staff_handoff_blocks_new_plans_and_operational_writes(self):
        first = self.sim.execute("handoff_to_reception", HANDOFF)
        second = self.sim.execute("handoff_to_reception", HANDOFF)
        self.assertEqual(first["data"]["handoff_ref"], second["data"]["handoff_ref"])
        self.assertEqual(self.sim.state.owner_type, "staff")
        for tool in (self.sim.PLAN_TOOLS | self.sim.OPERATIONAL_WRITE_TOOLS) & CASES.keys():
            with self.subTest(tool=tool):
                self.assertEqual(self.sim.execute(tool, CASES[tool])["outcome"], "handoff_required")
        self.assertFalse(self.sim.state.proposals)
        self.assertFalse(self.sim.state.operational_write_events)

    def test_request_filter_does_not_mix_support_and_handoff(self):
        ref = self.sim.execute("create_support_request", SUPPORT)["data"]["request_ref"]
        self.sim.execute("handoff_to_reception", HANDOFF)
        before = deepcopy(self.sim.state)
        for kind, expected in (("support_task", [ref]), ("handoff", [])):
            rows = self.sim.execute("get_request_status", {"request_ref": ref, "request_kind": kind})
            self.assertEqual([row["request_ref"] for row in rows["data"]["requests"]], expected)
        self.assertEqual(before, self.sim.state)

    def test_past_local_time_is_not_scheduled(self):
        args = dict(FOLLOW, requested_date="2026-12-13", requested_time="11:30")
        self.assertEqual(self.sim.execute("schedule_follow_up", args)["outcome"], "needs_clarification")
        self.assertFalse(self.sim.state.follow_ups)

    def test_unrequested_tools_cannot_silently_pass(self):
        for tool in CASES:
            with self.subTest(tool=tool):
                self.assertFalse(grade_tool_selection((), (), [tool])["passed"])

    def test_protected_appointments_cannot_be_cancelled_even_after_planning(self):
        for field in ("paid", "package_linked"):
            with self.subTest(field=field):
                sim = ScriptedBackend()
                ref = sim.execute("plan_cancellation", CANCEL)["data"]["proposal"]["proposal_ref"]
                sim.display_proposal(ref)
                sim.add_customer_message("msg_1")
                sim.approve_proposal(ref, "msg_1")
                sim.state.appointments["apt_1"][field] = True
                args = {"proposal_ref": ref, "approval_message_ref": "msg_1"}
                self.assertEqual(sim.execute("execute_proposal", args)["outcome"], "handoff_required")
                self.assertEqual(sim.execute("plan_cancellation", CANCEL)["outcome"], "handoff_required")
                self.assertFalse(sim.state.business_write_events)
                self.assertEqual(sim.state.appointments["apt_1"]["status"], "pending")

    def test_removal_needs_an_unambiguous_unprotected_additional_line(self):
        apt = self.sim.state.appointments["apt_1"]
        args = deepcopy(CHANGE)
        args["changes"][0].update(action="remove", coverage_choice="not_applicable")
        for attrs in ({"package_ref": "pkg_1"}, {"pulse_billed": True}):
            apt["additional_services"] = [dict(service_ref="svc_skin", **attrs)]
            self.assertEqual(self.sim.execute("plan_service_change", args)["outcome"], "handoff_required")
        args["changes"][0]["service_ref"] = apt["service_ref"]
        self.assertEqual(self.sim.execute("plan_service_change", args)["outcome"], "handoff_required")
        self.assertFalse(self.sim.state.proposals)

    def test_optional_read_does_not_override_explicit_prohibition(self):
        read = "get_request_status"
        self.assertTrue(grade_tool_selection((), (), [read], optional_tools=(read,))["passed"])
        self.assertFalse(grade_tool_selection((), (read,), [read], optional_tools=(read,))["passed"])
