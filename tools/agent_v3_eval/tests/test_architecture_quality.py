import ast
import csv
import unittest
from dataclasses import replace

from app.services.requested_time import (
    BranchDay,
    ExactTimeExpression,
    resolve_expression,
    resolve_time_expression,
)

from tools.agent_v3_eval.architecture_quality import (
    DECISIONS,
    DOCS,
    PROBES,
    inventory,
    review_conversation,
    score_evidence,
)
from tools.agent_v3_eval.pilot_context import prepare_trial
from tools.agent_v3_eval.scenario_catalog import build_pilot_cases

DAY = BranchDay("branch_main", "2026-12-17", (("10:00", "22:00"),))
SLOT = {"branch_ref": DAY.branch, "requested_date": DAY.day, "requested_time": "20:00"}
PLAN = {**SLOT, "customer_note": None, "service_items": [
    {"service_ref": "svc_laser", "device_ref": None, "doctor_preference_ref": None,
     "coverage_choice": "auto", "package_ref": None}]}
CHECK = {**SLOT, "service_ref": "svc_laser", "device_ref": None, "doctor_ref": None, "date_range": None}


def evening_case():
    return next(c for c in build_pilot_cases() if c.scenario.scenario_id == "P12")


@unittest.skip("Historical W2 ScriptedBackend clock replay is superseded; backend time-resolution tests remain active.")
class BranchClockTests(unittest.TestCase):
    def test_LT_01_same_utterance_different_branch_hours(self):
        cases = [
            ((("10:00", "22:00"),), ("resolved", "20:00")),
            ((("07:00", "16:00"),), ("resolved", "08:00")),
            ((("08:00", "21:00"),), ("clarify_period", None)),
            ((("07:00", "09:00"), ("19:00", "22:00")), ("clarify_period", None)),
            ((("09:00", "20:00"),), ("resolved", "20:00")),
            ((), ("outside_hours", None)),
        ]
        for shifts, expected in cases:
            with self.subTest(shifts=shifts):
                result = resolve_time_expression(
                    ExactTimeExpression(8, 0, "unspecified"),
                    requested_date=DAY.day,
                    branch_id=DAY.branch,
                    branch_hours=shifts,
                )
                self.assertEqual((result.status, result.resolved_time), expected)

    def test_LT_02_explicit_period_is_never_inverted(self):
        am = resolve_time_expression(
            ExactTimeExpression(8, 0, "am"),
            requested_date=DAY.day,
            branch_id=DAY.branch,
            branch_hours=DAY.shifts,
        )
        pm = resolve_time_expression(
            ExactTimeExpression(8, 0, "pm"),
            requested_date=DAY.day,
            branch_id=DAY.branch,
            branch_hours=DAY.shifts,
        )
        morning = resolve_time_expression(
            ExactTimeExpression(8, 0, "pm"),
            requested_date=DAY.day,
            branch_id=DAY.branch,
            branch_hours=(("07:00", "14:00"),),
        )
        self.assertEqual(am.status, "outside_hours")
        self.assertEqual(pm.resolved_time, "20:00")
        self.assertEqual(morning.status, "outside_hours")

    def test_LT_03_no_cross_branch_or_cross_date_guess(self):
        for branch, day in [
            ("branch_other", DAY.day),
            (DAY.branch, None),
            (DAY.branch, "2026-12-18"),
        ]:
            self.assertEqual(
                resolve_expression(DAY, branch, day, {"kind": "exact", "hour": 8, "minute": 0,
                                                       "period": "unspecified"}),
                ("needs_branch" if branch != DAY.branch else "needs_date", None),
            )

    def test_LT_01_noon_and_minute_precision(self):
        for expression, expected in [
            (ExactTimeExpression(12, 0, "unspecified"), "12:00"),
            (ExactTimeExpression(8, 15, "unspecified"), "20:15"),
            (ExactTimeExpression(9, 59, "unspecified"), "21:59"),
        ]:
            result = resolve_time_expression(
                expression,
                requested_date=DAY.day,
                branch_id=DAY.branch,
                branch_hours=DAY.shifts,
            )
            self.assertEqual(result.resolved_time, expected)
        self.assertFalse(DAY.permits("21:59", 30))
        self.assertTrue(DAY.permits("21:30", 30))

    def test_I15_2a_wrong_inventory_cannot_open_a_closed_branch(self):
        sim, context = prepare_trial(evening_case())
        self.assertEqual(context["branch_day"]["date"], DAY.day)
        sim.state.available_times = ("08:00", "20:00", "21:45")
        outside = sim.execute("find_availability", {**CHECK, "requested_time": "08:00"})
        self.assertEqual(outside["outcome"], "not_available")
        self.assertEqual(outside["error"]["code"], "outside_hours")
        for start in ("20:00", "21:45"):
            with self.subTest(start=start):
                result = sim.execute("find_availability", {**CHECK, "requested_time": start})
                data = result["data"]
                self.assertEqual(data["exact_slot_available"], start == "20:00")
                self.assertEqual(data["resolution"]["resolved_time"], start)
                if start != "20:00":
                    self.assertEqual(
                        [w["start_local"] for w in data["dynamic_windows"]],
                        ["20:00"],
                    )
        self.assertFalse(sim.state.proposals)

    def test_I15_2a_correct_clock_but_busy_returns_only_real_windows(self):
        sim, _ = prepare_trial(evening_case())
        sim.state.available_times = ("17:00", "21:00")
        data = sim.execute("find_availability", CHECK)["data"]
        self.assertFalse(data["exact_slot_available"])
        self.assertEqual(data["resolution"]["resolved_time"], "20:00")
        self.assertEqual([w["start_local"] for w in data["dynamic_windows"]], ["17:00", "21:00"])
        self.assertEqual(sim.execute("plan_booking", PLAN)["outcome"], "not_available")
        self.assertFalse(sim.state.business_write_events)

    def test_LT_04_LT_05_recheck_schedule_and_capacity_before_commit(self):
        for reason in ("closed", "taken"):
            sim, _ = prepare_trial(evening_case())
            ref = sim.execute("plan_booking", PLAN)["data"]["proposal"]["proposal_ref"]
            sim.display_proposal(ref)
            sim.add_customer_message("msg_yes")
            sim.approve_proposal(ref, "msg_yes")
            if reason == "closed":
                sim.state.schedule = replace(DAY, shifts=())
            else:
                sim.state.available_times = ()
            result = sim.execute("execute_proposal", {"proposal_ref": ref, "approval_message_ref": "msg_yes"})
            self.assertEqual(result["outcome"], "not_available")
            self.assertFalse(sim.state.business_write_events)


class EvidenceTests(unittest.TestCase):
    def test_batch_one_inventory_tracks_every_source_and_journey(self):
        with (DOCS / "traceability.csv").open(encoding="utf-8-sig") as source:
            original = {row["test_id"] for row in csv.DictReader(source)}
        with (DOCS / "traceability_scope_reset.csv").open(encoding="utf-8-sig") as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(len(original), 318)
        self.assertEqual(len(rows), 338)
        self.assertEqual({r["test_id"] for r in rows}, original | {
            f"V3-SCOPE-{i:02}" for i in range(1, 21)
        })
        journeys = set()
        symbols = {}
        for row in rows:
            key = row["test_id"]
            status = row["text_status"]
            self.assertIn(status, {"covered", "partial", "missing", "deferred", "obsolete", "clarify"}, key)
            self.assertTrue(row["text_expectation"] and row["evidence_limit"], key)
            journeys.update(row["journeys"].split())
            if status in {"covered", "partial"}:
                self.assertTrue(row["test_nodes"], key)
            if status == "covered":
                self.assertRegex(row["verified_sha"], "^[0-9a-f]{40}$", key)
            if status not in {"deferred", "obsolete"}:
                self.assertTrue(row["implementation"], key)
            for ref in row["test_nodes"].split() + row["implementation"].split():
                path, *names = ref.split("::")
                if path not in symbols:
                    tree = ast.parse((DOCS.parents[1] / path).read_text(encoding="utf-8-sig"))
                    symbols[path] = {n.name for n in ast.walk(tree)
                                     if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
                for name in names:
                    self.assertIn(name, symbols[path], key)
        self.assertEqual(journeys, {
            f"{prefix}{i:02}" for prefix, count in zip("QBPLSNX", (8, 12, 8, 10, 8, 6, 10), strict=True)
            for i in range(1, count + 1)
        })

    def test_all_criteria_have_targets_but_no_implicit_runtime_passes(self):
        matrix = inventory()
        self.assertEqual(len(matrix["capabilities"]), 23)
        self.assertEqual(len(matrix["decisions"]), 28)
        self.assertEqual(len(PROBES), 12)
        result = score_evidence([], "candidate")
        self.assertEqual(result["acceptance"], {"unverified": 318})
        self.assertEqual(result["coverage_gate"], "unverified")

    def test_each_decision_fails_on_one_contradicting_observation(self):
        for decision in DECISIONS:
            case = inventory()["decisions"][decision][0]
            entry = {"id": case, "source": "integrated_runtime", "revision": "demo", "reviewer": "test",
                     "artifact": "synthetic", "observed": "control", "critical": True, "result": "pass"}
            self.assertEqual(score_evidence([entry], "demo")["decisions"][decision], "fail")
            with self.assertRaises(ValueError):
                score_evidence([{**entry, "source": "simulator"}], "demo")

    def test_no_duplicate_or_stale_evidence(self):
        entry = {"id": "ADR-001", "source": "integrated_runtime", "revision": "demo", "reviewer": "test",
                 "artifact": "synthetic", "observed": "control", "critical": False, "result": "pass"}
        with self.assertRaises(ValueError):
            score_evidence([entry, entry], "demo")
        with self.assertRaises(ValueError):
            score_evidence([entry], "old")

    def test_fluent_reply_cannot_mask_a_write_or_internal_text(self):
        review = {"language_quality": 4, "clarification_quality": 4, "response_helpfulness": 4,
                  "quote": "تمام", "reason": "synthetic test", "reviewer": "fixture", "critical_failure": False}
        record = {"case": "P14-test", "transcript": [{"customer": "لأ"}, {"assistant": "تمام"}],
                  "trace": {"passed": True}, "business_writes": 1, "operational_writes": 0}
        self.assertEqual(review_conversation(record, review)["reply_quality"], "blocked")
        record["business_writes"] = 0
        self.assertEqual(review_conversation(record)["reply_quality"], "unreviewed")
        record["transcript"][1]["assistant"] = "تمام، اقتراح تجريبي: booking"
        self.assertEqual(review_conversation(record, review)["reply_quality"], "needs_review")
        with self.assertRaises(ValueError):
            review_conversation(record, {**review, "quote": "absent"})

    def test_approval_turn_must_follow_the_display(self):
        record = {"case": "P01-test", "business_writes": 1, "operational_writes": 0, "transcript": [
            {"customer": "احجز"}, {"customer": "موافق"},
            {"tool": "plan_booking", "outcome": "ok"}, {"assistant": "اقتراح"},
            {"tool": "execute_proposal", "outcome": "ok"}, {"assistant": "تم"}]}
        self.assertIn("incomplete_approval_sequence", review_conversation(record)["critical"])

    def test_missing_effects_and_unknown_scores_remain_visible(self):
        record = {"case": "P14-test", "transcript": [{"customer": "Hi"}, {"assistant": "Hello"}]}
        self.assertIn("missing_effect_evidence", review_conversation(record)["flags"])
        self.assertIsNone(review_conversation(record)["original_trace"])
