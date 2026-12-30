from __future__ import annotations

import unittest
from decimal import Decimal

from tools.agent_v3_eval.integrated.spend_guard import SpendGuard, SpendGuardError


class FakeUsageMeter:
    """Offline stand-in for provider usage returned after a completed request."""

    def __init__(self, guard: SpendGuard) -> None:
        self.guard = guard

    def complete(self, *, input_tokens: int, cached_input_tokens: int, output_tokens: int, billed_usd: Decimal):
        reservation = self.guard.reserve(max_input_tokens=10_000, max_output_tokens=1_000)
        actual = self.guard.settle(
            reservation.reservation_id,
            {
                "input_tokens": input_tokens,
                "cached_input_tokens": cached_input_tokens,
                "output_tokens": output_tokens,
            },
            billed_usd,
        )
        return reservation, actual


class SpendGuardTests(unittest.TestCase):
    def test_fake_meter_reserves_worst_case_then_settles_what_was_charged(self):
        guard = SpendGuard("1.00")
        meter = FakeUsageMeter(guard)

        reservation, actual = meter.complete(
            input_tokens=1_000,
            cached_input_tokens=200,
            output_tokens=100,
            billed_usd=Decimal("0.0000914"),
        )

        # 10,000 tokens at $0.075 and 1,000 at $0.30 a million, the highest prices a request accepts.
        self.assertEqual(reservation.reserved_cost_usd, Decimal("0.00105"))
        self.assertEqual(actual, Decimal("0.0000914"))
        self.assertEqual(guard.actual_cost_usd, Decimal("0.0000914"))
        snapshot = guard.snapshot()
        self.assertEqual(snapshot["settled_requests"], 1)
        self.assertEqual(snapshot["reserved_cost_usd"], "0")
        self.assertEqual(snapshot["unresolved_reservations"], [])

    def test_ceiling_cannot_exceed_remaining_phase_three_budget(self):
        with self.assertRaises(SpendGuardError) as raised:
            SpendGuard("4.51")
        self.assertEqual(raised.exception.code, "invalid_ceiling")

    def test_unresolved_reservation_blocks_every_later_request(self):
        guard = SpendGuard("1.00")
        reservation = guard.reserve(max_input_tokens=10_000, max_output_tokens=1_000)
        guard.mark_unresolved(reservation.reservation_id, "provider_timeout")

        with self.assertRaises(SpendGuardError) as raised:
            guard.reserve(max_input_tokens=10_000, max_output_tokens=1_000)

        self.assertEqual(raised.exception.code, "unresolved_reservation")
        self.assertEqual(guard.snapshot()["unresolved_reservations"][0]["reason"], "provider_timeout")

    def test_usage_exceeding_reservation_is_unresolved_and_stops(self):
        guard = SpendGuard("1.00")
        reservation = guard.reserve(max_input_tokens=100, max_output_tokens=100)

        with self.assertRaises(SpendGuardError) as raised:
            guard.settle(
                reservation.reservation_id,
                {"input_tokens": 101, "cached_input_tokens": 0, "output_tokens": 10},
                Decimal("0.000001"),
            )

        self.assertEqual(raised.exception.code, "usage_exceeded_reservation")
        self.assertEqual(guard.unresolved_count, 1)
        with self.assertRaises(SpendGuardError):
            guard.ensure_no_unresolved()

    def test_cached_tokens_must_be_a_subset_of_input_tokens(self):
        guard = SpendGuard("1.00")
        reservation = guard.reserve(max_input_tokens=100, max_output_tokens=100)

        with self.assertRaises(SpendGuardError) as raised:
            guard.settle(
                reservation.reservation_id,
                {"input_tokens": 10, "cached_input_tokens": 11, "output_tokens": 1},
                Decimal("0.000001"),
            )

        self.assertEqual(raised.exception.code, "invalid_usage")
        self.assertEqual(guard.unresolved_count, 1)

    def test_a_charge_that_is_wrong_or_above_the_reservation_is_unresolved(self):
        usage = {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 1}
        for billed, code in (
            (Decimal("0.01"), "actual_cost_exceeded_reservation"),
            (Decimal(-1), "invalid_usage"),
            (Decimal("NaN"), "invalid_usage"),
            (0.000001, "invalid_usage"),
            (None, "invalid_usage"),
        ):
            with self.subTest(billed=billed):
                guard = SpendGuard("1.00")
                reservation = guard.reserve(max_input_tokens=100, max_output_tokens=100)
                with self.assertRaises(SpendGuardError) as raised:
                    guard.settle(reservation.reservation_id, usage, billed)
                self.assertEqual((raised.exception.code, guard.unresolved_count), (code, 1))

    def test_worst_case_reservation_cannot_cross_ceiling(self):
        guard = SpendGuard("0.001")
        with self.assertRaises(SpendGuardError) as raised:
            guard.reserve(max_input_tokens=10_000, max_output_tokens=1_000)
        self.assertEqual(raised.exception.code, "ceiling_reached")


if __name__ == "__main__":
    unittest.main()
