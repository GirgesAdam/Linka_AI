"""Hard per-request spend reservations for the integrated Muse pilot."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import uuid4


MAX_CEILING_USD = Decimal("4.50")
DEFAULT_MAX_REQUESTS = 240
DEFAULT_INPUT_USD_PER_MILLION = Decimal("0.07")
DEFAULT_CACHED_INPUT_USD_PER_MILLION = Decimal("0.002")
DEFAULT_OUTPUT_USD_PER_MILLION = Decimal("0.35")


class SpendGuardError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class BudgetReservation:
    reservation_id: str
    reserved_cost_usd: Decimal


@dataclass
class _ReservationState:
    max_input_tokens: int
    max_output_tokens: int
    reserved_cost_usd: Decimal
    unresolved_reason: str | None = None


class SpendGuard:
    """Reserve worst-case cost before each request; settle only verified usage."""

    def __init__(
        self,
        ceiling_usd: str | Decimal,
        *,
        input_usd_per_million: str | Decimal = DEFAULT_INPUT_USD_PER_MILLION,
        cached_input_usd_per_million: str | Decimal = DEFAULT_CACHED_INPUT_USD_PER_MILLION,
        output_usd_per_million: str | Decimal = DEFAULT_OUTPUT_USD_PER_MILLION,
        max_requests: int = DEFAULT_MAX_REQUESTS,
    ) -> None:
        try:
            self.ceiling_usd = Decimal(str(ceiling_usd))
            self.input_rate = Decimal(str(input_usd_per_million))
            self.cached_input_rate = Decimal(str(cached_input_usd_per_million))
            self.output_rate = Decimal(str(output_usd_per_million))
        except (InvalidOperation, ValueError) as exc:
            raise SpendGuardError("invalid_budget", "Spend ceiling and rates must be decimals.") from exc

        if (
            not self.ceiling_usd.is_finite()
            or not Decimal("0") < self.ceiling_usd <= MAX_CEILING_USD
        ):
            raise SpendGuardError(
                "invalid_ceiling",
                f"Spend ceiling must be greater than zero and no more than {MAX_CEILING_USD}.",
            )
        rates = (self.input_rate, self.cached_input_rate, self.output_rate)
        if any(not rate.is_finite() or rate < 0 for rate in rates):
            raise SpendGuardError("invalid_rates", "Token rates must be finite and non-negative.")
        if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 1:
            raise SpendGuardError("invalid_request_limit", "The request limit must be a positive integer.")
        self.max_requests = max_requests

        self._reservations: dict[str, _ReservationState] = {}
        self._settled_cost_usd = Decimal("0")
        self._settled_usage: list[dict[str, int | str]] = []

    @staticmethod
    def _token_count(usage: dict, key: str) -> int:
        value = usage.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SpendGuardError("invalid_usage", f"Usage field {key} must be a non-negative integer.")
        return value

    def _cost(self, input_tokens: int, cached_input_tokens: int, output_tokens: int) -> Decimal:
        uncached = input_tokens - cached_input_tokens
        return (
            Decimal(uncached) * self.input_rate
            + Decimal(cached_input_tokens) * self.cached_input_rate
            + Decimal(output_tokens) * self.output_rate
        ) / Decimal(1_000_000)

    def _worst_case_cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        # Worst case assumes no cached input.
        return (
            Decimal(input_tokens) * self.input_rate
            + Decimal(output_tokens) * self.output_rate
        ) / Decimal(1_000_000)

    @property
    def unresolved_count(self) -> int:
        return sum(state.unresolved_reason is not None for state in self._reservations.values())

    @property
    def reserved_cost_usd(self) -> Decimal:
        return sum(
            (state.reserved_cost_usd for state in self._reservations.values()),
            Decimal("0"),
        )

    @property
    def actual_cost_usd(self) -> Decimal:
        return self._settled_cost_usd

    def reserve(self, *, max_input_tokens: int, max_output_tokens: int) -> BudgetReservation:
        if self.unresolved_count:
            raise SpendGuardError(
                "unresolved_reservation",
                "A prior request has unresolved spend; no further request is allowed.",
            )
        if (
            isinstance(max_input_tokens, bool)
            or not isinstance(max_input_tokens, int)
            or max_input_tokens <= 0
            or isinstance(max_output_tokens, bool)
            or not isinstance(max_output_tokens, int)
            or max_output_tokens <= 0
        ):
            raise SpendGuardError("invalid_reservation", "Token limits must be positive integers.")

        if len(self._settled_usage) + len(self._reservations) >= self.max_requests:
            raise SpendGuardError("request_limit", "The approved maximum request count has been reached.")

        worst_case = self._worst_case_cost(max_input_tokens, max_output_tokens)
        if self._settled_cost_usd + self.reserved_cost_usd + worst_case > self.ceiling_usd:
            raise SpendGuardError(
                "ceiling_reached",
                "The worst-case cost of the next request exceeds the remaining approved ceiling.",
            )

        reservation_id = uuid4().hex
        self._reservations[reservation_id] = _ReservationState(
            max_input_tokens=max_input_tokens,
            max_output_tokens=max_output_tokens,
            reserved_cost_usd=worst_case,
        )
        return BudgetReservation(reservation_id, worst_case)

    def settle(self, reservation_id: str, usage: dict) -> Decimal:
        state = self._reservations.get(reservation_id)
        if state is None:
            raise SpendGuardError("unknown_reservation", "The spend reservation does not exist.")
        if state.unresolved_reason is not None:
            raise SpendGuardError(
                "unresolved_reservation",
                "An unresolved request cannot be settled automatically.",
            )

        try:
            input_tokens = self._token_count(usage, "input_tokens")
            cached_tokens = self._token_count(usage, "cached_input_tokens")
            output_tokens = self._token_count(usage, "output_tokens")
        except SpendGuardError:
            state.unresolved_reason = "invalid_usage"
            raise

        if cached_tokens > input_tokens:
            state.unresolved_reason = "invalid_cached_usage"
            raise SpendGuardError("invalid_usage", "Cached input tokens cannot exceed total input tokens.")
        if input_tokens > state.max_input_tokens or output_tokens > state.max_output_tokens:
            state.unresolved_reason = "usage_exceeded_reservation"
            raise SpendGuardError(
                "usage_exceeded_reservation",
                "Actual token usage exceeded the request reservation.",
            )

        actual = self._cost(input_tokens, cached_tokens, output_tokens)
        if actual > state.reserved_cost_usd:
            state.unresolved_reason = "actual_cost_exceeded_reservation"
            raise SpendGuardError(
                "actual_cost_exceeded_reservation",
                "Actual request cost exceeded its worst-case reservation.",
            )

        self._settled_cost_usd += actual
        self._settled_usage.append(
            {
                "reservation_id": reservation_id,
                "input_tokens": input_tokens,
                "cached_input_tokens": cached_tokens,
                "output_tokens": output_tokens,
            }
        )
        del self._reservations[reservation_id]
        if self._settled_cost_usd + self.reserved_cost_usd > self.ceiling_usd:
            raise SpendGuardError("ceiling_breached", "Settled cost exceeded the approved ceiling.")
        return actual

    def mark_unresolved(self, reservation_id: str, reason_code: str) -> None:
        state = self._reservations.get(reservation_id)
        if state is not None and state.unresolved_reason is None:
            safe_reason = "".join(
                char for char in str(reason_code).lower() if char.isalnum() or char in "_-"
            )[:64]
            state.unresolved_reason = safe_reason or "unknown_error"

    def ensure_no_unresolved(self) -> None:
        if self.unresolved_count:
            raise SpendGuardError(
                "unresolved_reservation",
                "Pilot stopped because at least one request has unresolved spend.",
            )

    def snapshot(self) -> dict:
        reserved = self.reserved_cost_usd
        return {
            "ceiling_usd": str(self.ceiling_usd),
            "actual_cost_usd": str(self._settled_cost_usd),
            "reserved_cost_usd": str(reserved),
            "remaining_usd": str(self.ceiling_usd - self._settled_cost_usd - reserved),
            "settled_requests": len(self._settled_usage),
            "max_requests": self.max_requests,
            "remaining_requests": max(0, self.max_requests - len(self._settled_usage) - len(self._reservations)),
            "unresolved_reservations": [
                {
                    "reservation_id": reservation_id,
                    "reason": state.unresolved_reason,
                    "reserved_cost_usd": str(state.reserved_cost_usd),
                }
                for reservation_id, state in self._reservations.items()
                if state.unresolved_reason is not None
            ],
        }
