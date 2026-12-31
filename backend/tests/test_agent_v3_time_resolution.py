import unittest
from datetime import UTC, date, datetime
from types import SimpleNamespace

from app.services.requested_time import (
    ExactTimeExpression,
    filter_time_starts,
    is_time_correction,
    merge_slot_candidates,
    normalize_eastern_arabic_digits,
    parse_exact_time,
    range_ends_before_it_starts,
    resolve_relative_date,
    resolve_time_expression,
    resolve_time_range,
)


class AgentV3TimeResolutionTests(unittest.TestCase):
    def test_LT_01_bare_eight_resolves_against_one_branch_day(self):
        evening = resolve_time_expression(
            ExactTimeExpression(8),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("10:00", "22:00"),),
        )
        morning = resolve_time_expression(
            ExactTimeExpression(8),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("07:00", "16:00"),),
        )
        self.assertEqual(evening.resolved_time, "20:00")
        self.assertEqual(morning.resolved_time, "08:00")

    def test_LT_01_both_periods_open_requires_clarification_even_if_inventory_is_not_an_input(self):
        result = resolve_time_expression(
            ExactTimeExpression(8),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("08:00", "21:00"),),
        )
        self.assertEqual(result.status, "clarify_period")
        self.assertEqual(result.candidate_times, ("08:00", "20:00"))
        self.assertIsNone(result.resolved_time)

    def test_LT_01_neither_period_open_never_invents_a_clock(self):
        result = resolve_time_expression(
            ExactTimeExpression(8),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("09:00", "19:00"),),
        )
        self.assertEqual(result.status, "outside_hours")
        self.assertIsNone(result.resolved_time)

    def test_LT_02_explicit_am_never_switches_to_open_pm(self):
        result = resolve_time_expression(
            ExactTimeExpression(8, 0, "am"),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("10:00", "22:00"),),
        )
        self.assertEqual(result.status, "outside_hours")
        self.assertEqual(result.candidate_times, ("08:00",))
        self.assertIsNone(result.resolved_time)

    def test_LT_03_missing_date_preserves_explicit_period(self):
        result = resolve_time_expression(
            ExactTimeExpression(8, 0, "pm"),
            requested_date=None,
            branch_id="branch_a",
            branch_hours=(("10:00", "22:00"),),
        )
        self.assertEqual(result.status, "needs_date")
        self.assertEqual(result.candidate_times, ("20:00",))

    def test_LT_03_missing_branch_preserves_typed_candidates_without_merging_hours(self):
        result = resolve_time_expression(
            ExactTimeExpression(8),
            requested_date=date(2026, 12, 17),
            branch_id=None,
            branch_hours=(),
        )
        self.assertEqual(result.status, "needs_branch")
        self.assertEqual(result.candidate_times, ("08:00", "20:00"))

    def test_LT_01_twelve_midnight_noon_and_half_hour_are_distinct(self):
        hours = (("00:00", "24:00"),)
        midnight = resolve_time_expression(
            ExactTimeExpression(12, 0, "am"),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=hours,
        )
        noon = resolve_time_expression(
            ExactTimeExpression(12, 0, "pm"),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=hours,
        )
        half_hour = resolve_time_expression(
            ExactTimeExpression(8, 30, "pm"),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=hours,
        )
        self.assertEqual(midnight.resolved_time, "00:00")
        self.assertEqual(noon.resolved_time, "12:00")
        self.assertEqual(half_hour.resolved_time, "20:30")

    def test_LT_01_unspecified_twelve_is_resolved_by_branch_hours(self):
        midnight_branch = resolve_time_expression(
            ExactTimeExpression(12),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("00:00", "06:00"),),
        )
        noon_branch = resolve_time_expression(
            ExactTimeExpression(12),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("10:00", "18:00"),),
        )
        both_periods = resolve_time_expression(
            ExactTimeExpression(12),
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("00:00", "02:00"), ("11:00", "14:00")),
        )
        self.assertEqual(midnight_branch.resolved_time, "00:00")
        self.assertEqual(noon_branch.resolved_time, "12:00")
        self.assertEqual(both_periods.status, "clarify_period")
        self.assertEqual(both_periods.candidate_times, ("00:00", "12:00"))

    def test_LT_01_exact_clock_rejects_day_boundary_and_non_integer_components(self):
        with self.assertRaises(ValueError):
            parse_exact_time("24:00")
        with self.assertRaises(ValueError):
            ExactTimeExpression(8.5)
        with self.assertRaises(ValueError):
            ExactTimeExpression(8, 1.5)

    def test_LT_01_eastern_arabic_digits_are_normalized_without_semantic_parsing(self):
        self.assertEqual(normalize_eastern_arabic_digits("١٢:٣٠"), "12:30")
        self.assertEqual(normalize_eastern_arabic_digits("۲۰:۱۵"), "20:15")

    def test_LT_01_arabizi_and_english_expected_outputs_share_one_typed_contract(self):
        arabizi_output = ExactTimeExpression(8, 30, "unspecified")
        english_output = ExactTimeExpression(8, 30, "unspecified")
        self.assertEqual(arabizi_output, english_output)

    def test_LT_04_LT_05_LT_08_same_clock_is_not_a_correction_but_changed_clock_is(self):
        self.assertFalse(
            is_time_correction("20:00", ExactTimeExpression(8, 0, "pm"))
        )
        self.assertFalse(
            is_time_correction(
                ExactTimeExpression(8, 0, "pm"),
                ExactTimeExpression(8, 0, "pm"),
            )
        )
        self.assertTrue(
            is_time_correction(
                ExactTimeExpression(8, 0, "pm"),
                ExactTimeExpression(9, 0, "pm"),
            )
        )

    def test_LT_11_relative_reschedule_date_can_use_alternative_reference(self):
        now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
        result = resolve_relative_date(
            2,
            now=now,
            timezone_name="Africa/Cairo",
            relative_to="alternative",
            reference_date=date(2026, 12, 22),
        )
        self.assertEqual(result, date(2026, 12, 24))

    def test_LT_11_relative_reschedule_date_uses_appointment_reference(self):
        now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
        result = resolve_relative_date(
            1,
            now=now,
            timezone_name="Africa/Cairo",
            relative_to="appointment",
            reference_date=date(2026, 12, 20),
        )
        self.assertEqual(result, date(2026, 12, 21))

    def test_I15_2a_before_after_anchors_are_typed_and_never_rank_nearest(self):
        before = resolve_time_expression(
            {"kind": "before", "anchor": {"kind": "exact", "hour": 5, "minute": 0, "period": "pm"}},
            requested_date=date(2026, 12, 17),
            branch_id="branch_a",
            branch_hours=(("10:00", "22:00"),),
        )
        self.assertEqual(before.resolved_time, "17:00")
        self.assertEqual(filter_time_starts(("18:00", "16:00", "17:00"), kind="before", anchor="17:00"), ["16:00"])
        # BL-A29: «بعد ٥» includes 17:00, and «قبل ٥» does not.
        after = filter_time_starts(("18:00", "16:45", "17:00"), kind="after", anchor="17:00")
        self.assertEqual(after, ["17:00", "18:00"])
        with self.assertRaises(ValueError):
            filter_time_starts(("16:00", "17:00"), kind="nearest", anchor="17:00")

    def test_BL_A33_two_hours_are_read_as_one_range_of_the_branch_day(self):
        def clock(hour, period="unspecified"):
            return {"kind": "exact", "hour": hour, "minute": 0, "period": period}

        day = (("10:00", "22:00"),)
        for first, last, hours, expected in (
            (clock(1), clock(4), day, [("13:00", "16:00")]),
            (clock(11), clock(3), day, [("11:00", "15:00")]),
            (clock(12), clock(4), day, [("12:00", "16:00")]),
            (clock(10), clock(10), day, [("10:00", "22:00")]),
            # One end stands outside the hours, and the day still holds part of the range.
            (clock(12), clock(4), (("14:00", "22:00"),), [("12:00", "16:00")]),
            (clock(6), clock(10), day, [("18:00", "22:00")]),
            # What the customer said about one end is kept.
            (clock(8), clock(10, "pm"), (("08:00", "22:00"),), [("20:00", "22:00")]),
            (clock(9, "am"), clock(1), day, [("09:00", "13:00")]),
            (clock(8, "pm"), clock(12), day, [("20:00", "24:00")]),
            ("13:00", "16:00", day, [("13:00", "16:00")]),
            # Two shifts: the range may cross the break.
            (clock(1), clock(6), (("10:00", "14:00"), ("17:00", "22:00")), [("13:00", "18:00")]),
            # Both halves of the day fit, so the customer is asked.
            (clock(8), clock(10), (("08:00", "22:00"),), [("08:00", "10:00"), ("20:00", "22:00")]),
            (clock(8), clock(11), (("08:00", "22:00"),), [("08:00", "11:00"), ("20:00", "23:00")]),
            # The branch is closed for most of the other half, so there is nothing to ask.
            (clock(6), clock(11), day, [("18:00", "23:00")]),
            (clock(9), clock(12), day, [("09:00", "12:00")]),
            (clock(10), clock(2), day, [("10:00", "14:00")]),
            # Past midnight: this day holds the part before it.
            (clock(10, "pm"), clock(1, "am"), (("14:00", "23:59"),), [("22:00", "24:00")]),
            (clock(10), clock(1), (("14:00", "23:59"),), [("22:00", "24:00")]),
            # An end at midnight is the end of this day, also twelve hours and more after the start.
            (clock(12, "pm"), clock(12, "am"), day, [("12:00", "24:00")]),
            (clock(10, "am"), clock(12, "am"), day, [("10:00", "24:00")]),
            ("10:00", "00:00", day, [("10:00", "24:00")]),
            (clock(12), clock(12), day, [("12:00", "24:00")]),
            (clock(10, "am"), clock(12), day, [("10:00", "12:00")]),
            # Never read in the other half of the day, and never backwards.
            (clock(1, "am"), clock(3, "am"), day, []),
            (clock(5, "pm"), clock(1, "pm"), day, []),
            (clock(1), clock(4), (), []),
        ):
            with self.subTest(first=first, last=last, hours=hours):
                self.assertEqual(list(resolve_time_range(first, last, hours)), expected)

    def test_BL_A33_a_range_that_ends_before_it_starts_is_not_a_closed_hour(self):
        def clock(hour, period="unspecified"):
            return {"kind": "exact", "hour": hour, "minute": 0, "period": period}

        for first, last, expected in (
            (clock(10, "am"), clock(8, "am"), True),
            (clock(5, "pm"), clock(1, "pm"), True),
            (clock(10, "am"), clock(2, "am"), True),
            (clock(4, "pm"), clock(4, "pm"), True),
            ("18:00", "10:00", True),
            # A range, also when no branch is open then.
            (clock(1, "am"), clock(3, "am"), False),
            (clock(10, "am"), clock(12, "pm"), False),
            (clock(10, "am"), clock(12), False),
            (clock(8, "pm"), clock(12, "am"), False),
            (clock(10, "am"), clock(12, "am"), False),  # Midnight ends the day, however long the range is.
            (clock(12, "pm"), clock(12, "am"), False),
            ("12:00", "00:00", False),
            (clock(10, "pm"), clock(1, "am"), False),
            (clock(6), clock(2), False),
            (clock(10), clock(10), False),
        ):
            with self.subTest(first=first, last=last):
                self.assertEqual(range_ends_before_it_starts(first, last), expected)

    def test_I15_2a_contiguous_real_slot_intervals_merge_by_local_date(self):
        slots = [
            SimpleNamespace(
                start_at=datetime(2026, 12, 17, 9, minute, tzinfo=UTC),
                end_at=datetime(2026, 12, 17, 10, minute, tzinfo=UTC),
            )
            for minute in (0, 30)
        ]
        slots.append(
            SimpleNamespace(
                start_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
                end_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
            )
        )
        grouped = merge_slot_candidates(slots, timezone_name="UTC")
        self.assertEqual(grouped["2026-12-17"], [{
            "local_date": "2026-12-17",
            "start_local": "09:00",
            "end_local": "10:30",
            "available_slot_count": 2,
        }])
        self.assertEqual(grouped["2026-12-18"][0]["local_date"], "2026-12-18")


if __name__ == "__main__":
    unittest.main()
