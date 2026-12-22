"""AM/PM comes from one branch's own hours. Pure clock rules, no database or model.

backend/tests/test_agent_v3_time_resolution.py holds the wider set. These cases
add paired schedules, split shifts and the closing minute.
"""

import unittest

from app.services.requested_time import (
    BranchDay,
    ExactTimeExpression,
    resolve_expression,
    resolve_time_expression,
)

DAY = BranchDay("branch_main", "2026-12-17", (("10:00", "22:00"),))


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


if __name__ == "__main__":
    unittest.main()
