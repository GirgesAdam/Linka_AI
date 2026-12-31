"""Pure, deterministic V3 time semantics.

This module deliberately has no database imports and never reads the wall clock.
Callers must supply the branch-local schedule, date, timezone and current instant.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

TimePeriod = Literal["am", "pm", "unspecified"]
ResolutionStatus = Literal[
    "resolved", "clarify_period", "outside_hours", "needs_date", "needs_branch"
]
RelativeDateAnchor = Literal["today", "appointment", "alternative"]


@dataclass(frozen=True)
class ExactTimeExpression:
    """A customer-stated clock, not a backend-selected appointment slot."""

    hour: int
    minute: int = 0
    period: TimePeriod = "unspecified"

    def __post_init__(self) -> None:
        if isinstance(self.hour, bool) or not isinstance(self.hour, int) or not 1 <= self.hour <= 12:
            raise ValueError("hour must be an integer from 1 through 12")
        if isinstance(self.minute, bool) or not isinstance(self.minute, int) or not 0 <= self.minute <= 59:
            raise ValueError("minute must be an integer from 0 through 59")
        if self.period not in {"am", "pm", "unspecified"}:
            raise ValueError("period must be am, pm or unspecified")


@dataclass(frozen=True)
class TimeQuery:
    """An exact clock or a before/after search anchor."""

    kind: Literal["exact", "before", "after"]
    exact: ExactTimeExpression | None = None
    anchor: ExactTimeExpression | None = None

    def __post_init__(self) -> None:
        if self.kind == "exact" and self.exact is None:
            raise ValueError("exact query requires an exact time expression")
        if self.kind in {"before", "after"} and self.anchor is None:
            raise ValueError("before/after query requires an exact anchor")


@dataclass(frozen=True)
class TimeResolution:
    status: ResolutionStatus
    candidate_times: tuple[str, ...] = ()
    resolved_time: str | None = None
    branch_hours: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class BranchDay:
    """Synthetic or real branch hours for one local date."""

    branch: str
    day: str
    shifts: tuple[tuple[str, str], ...]
    timezone_name: str = "Africa/Cairo"

    def permits(self, start: str, duration_minutes: int = 1) -> bool:
        if duration_minutes <= 0:
            raise ValueError("duration_minutes must be positive")
        start_minute = clock_minute(start)
        finish = start_minute + duration_minutes
        return any(
            clock_minute(left) <= start_minute and finish <= clock_minute(right)
            for left, right in self.shifts
        )


def clock_minute(value: str) -> int:
    """Convert a strict local HH:MM clock (or 24:00 boundary) to minutes."""

    if value == "24:00":
        return 24 * 60
    parsed = time.fromisoformat(value)
    if parsed.strftime("%H:%M") != value:
        raise ValueError("clock must use local HH:MM")
    return parsed.hour * 60 + parsed.minute


def _clock_from_minutes(value: int) -> str:
    normalized = value % (24 * 60)
    return f"{normalized // 60:02d}:{normalized % 60:02d}"


def normalize_eastern_arabic_digits(value: str) -> str:
    """Normalize numeral glyphs only; this does not interpret customer language."""

    return value.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))


def parse_exact_time(value: str | Mapping[str, object] | ExactTimeExpression) -> ExactTimeExpression | str:
    """Accept a typed 12-hour expression or an already explicit 24-hour clock."""

    if isinstance(value, ExactTimeExpression):
        return value
    if isinstance(value, str):
        normalized = normalize_eastern_arabic_digits(value)
        clock_minute(normalized)
        if normalized == "24:00":
            raise ValueError("24:00 is a day boundary, not an appointment start")
        return normalized
    if not isinstance(value, Mapping) or value.get("kind") != "exact":
        raise ValueError("expected HH:MM or a kind=exact time expression")
    return ExactTimeExpression(
        hour=value.get("hour"),  # type: ignore[arg-type]
        minute=value.get("minute", 0),  # type: ignore[arg-type]
        period=value.get("period", "unspecified"),  # type: ignore[arg-type]
    )


def candidate_clocks(expression: ExactTimeExpression) -> tuple[str, ...]:
    """Return only clock candidates supported by the typed expression.

    Explicit 12 AM is midnight; explicit 12 PM is noon. Unspecified 12 retains
    both possibilities and is resolved against this branch's working hours.
    For 1–11, an unspecified period likewise retains both choices.
    """

    minute = expression.minute
    if expression.hour == 12:
        if expression.period == "am":
            return (f"00:{minute:02d}",)
        if expression.period == "pm":
            return (f"12:{minute:02d}",)
        return (f"00:{minute:02d}", f"12:{minute:02d}")
    if expression.period == "am":
        return (f"{expression.hour:02d}:{minute:02d}",)
    if expression.period == "pm":
        return (f"{expression.hour + 12:02d}:{minute:02d}",)
    return (
        f"{expression.hour:02d}:{minute:02d}",
        f"{expression.hour + 12:02d}:{minute:02d}",
    )


def _hours_contain(candidate: str, intervals: Sequence[tuple[str, str]]) -> bool:
    minute = clock_minute(candidate)
    return any(clock_minute(start) <= minute <= clock_minute(end) for start, end in intervals)


def resolve_time_expression(
    requested_time: str | Mapping[str, object] | ExactTimeExpression | TimeQuery | None,
    *,
    requested_date: date | str | None,
    branch_id: str | None,
    branch_hours: Sequence[tuple[str, str]],
) -> TimeResolution:
    """Resolve a typed clock against one branch and one local date.

    Availability is intentionally not an input: opening hours resolve AM/PM first;
    the caller then checks the exact slot against the booking engine.
    """

    if branch_id is None:
        expression = _expression_for_display(requested_time)
        if isinstance(requested_time, str):
            candidates = (normalize_eastern_arabic_digits(requested_time),)
        else:
            candidates = () if expression is None else candidate_clocks(expression)
        return TimeResolution(status="needs_branch", candidate_times=candidates)
    if requested_date is None:
        if requested_time is None:
            return TimeResolution(status="needs_date")
        expression = _expression_for_display(requested_time)
        if isinstance(requested_time, str):
            candidates = (normalize_eastern_arabic_digits(requested_time),)
        else:
            candidates = () if expression is None else candidate_clocks(expression)
        return TimeResolution(status="needs_date", candidate_times=candidates)
    if requested_time is None:
        return TimeResolution(status="resolved")

    if isinstance(requested_time, TimeQuery):
        if requested_time.kind == "exact":
            raw: str | ExactTimeExpression = requested_time.exact  # type: ignore[assignment]
        else:
            raw = requested_time.anchor  # type: ignore[assignment]
    elif isinstance(requested_time, Mapping) and requested_time.get("kind") in {"before", "after"}:
        anchor = requested_time.get("anchor")
        raw = parse_exact_time(anchor)  # type: ignore[arg-type]
    else:
        raw = parse_exact_time(requested_time)  # type: ignore[arg-type]

    if isinstance(raw, str):
        if _hours_contain(raw, branch_hours):
            return TimeResolution(status="resolved", candidate_times=(raw,), resolved_time=raw,
                                  branch_hours=tuple(branch_hours))
        return TimeResolution(status="outside_hours", candidate_times=(raw,),
                              branch_hours=tuple(branch_hours))

    candidates = candidate_clocks(raw)
    valid = tuple(candidate for candidate in candidates if _hours_contain(candidate, branch_hours))
    if len(valid) == 1:
        return TimeResolution(status="resolved", candidate_times=valid,
                              resolved_time=valid[0], branch_hours=tuple(branch_hours))
    if len(valid) == 2:
        return TimeResolution(status="clarify_period", candidate_times=valid,
                              branch_hours=tuple(branch_hours))
    return TimeResolution(status="outside_hours", candidate_times=candidates,
                          branch_hours=tuple(branch_hours))


def _range_readings(
    start: str | Mapping[str, object] | ExactTimeExpression,
    end: str | Mapping[str, object] | ExactTimeExpression,
) -> list[tuple[str, str]]:
    """Every pair of clocks that a start and an end can mean, whatever the working hours are."""

    starts, ends = (
        (parsed,) if isinstance(parsed, str) else candidate_clocks(parsed)
        for parsed in (parse_exact_time(start), parse_exact_time(end))
    )
    half_day = 12 * 60
    readings = []
    for first in starts:
        for last in ends:
            left, right = clock_minute(first), clock_minute(last)
            if right == 0 or (right <= left and right + 24 * 60 - left < half_day):
                # An end at midnight, or soon after it, is not a backwards range. This day holds it until midnight.
                last, right = "24:00", 24 * 60
            if right <= left or (len(starts) + len(ends) > 2 and right - left > half_day):
                continue
            readings.append((first, last))
    return readings


def range_ends_before_it_starts(
    start: str | Mapping[str, object] | ExactTimeExpression,
    end: str | Mapping[str, object] | ExactTimeExpression,
) -> bool:
    """Whether no reading of the two hours is a range, as in 5 PM to 1 PM. Nothing can be looked up."""

    return not _range_readings(start, end)


def resolve_time_range(
    start: str | Mapping[str, object] | ExactTimeExpression,
    end: str | Mapping[str, object] | ExactTimeExpression,
    branch_hours: Sequence[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    """The readings of a start and an end that fit one branch day.

    None means that nothing of the range is in the working hours, and two that the customer must
    say which half of the day. The two hours are read together, so that «from 11 to 3» is not a
    question. As for one hour, availability is not an input.
    """

    readings: list[tuple[str, str, float]] = []
    for first, last in _range_readings(start, end):
        left, right = clock_minute(first), clock_minute(last)
        shared = [
            min(right, clock_minute(closing)) - max(left, clock_minute(opening))
            for opening, closing in branch_hours
        ]
        if any(minutes >= 0 for minutes in shared):
            readings.append((first, last, sum(max(minutes, 0) for minutes in shared) / (right - left)))
    # A half of the day in which the branch is closed for most of the range is not a question.
    likely = [reading for reading in readings if reading[2] >= 0.5]
    return tuple((first, last) for first, last, _open in likely or readings)


def _expression_for_display(
    value: str | Mapping[str, object] | ExactTimeExpression | TimeQuery | None,
) -> ExactTimeExpression | None:
    if value is None:
        return None
    if isinstance(value, TimeQuery):
        return value.exact or value.anchor
    if isinstance(value, Mapping) and value.get("kind") == "between":
        return None
    if isinstance(value, Mapping) and value.get("kind") in {"before", "after"}:
        anchor = value.get("anchor")
        return parse_exact_time(anchor) if anchor is not None else None  # type: ignore[arg-type]
    parsed = parse_exact_time(value)  # type: ignore[arg-type]
    return parsed if isinstance(parsed, ExactTimeExpression) else None


def resolve_relative_date(
    offset_days: int,
    *,
    now: datetime,
    timezone_name: str,
    relative_to: RelativeDateAnchor = "today",
    reference_date: date | None = None,
) -> date:
    """Resolve a relative date from today or an active reschedule reference.

    LT-11: appointment/alternative-relative dates never fall back to today.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if isinstance(offset_days, bool) or not isinstance(offset_days, int):
        raise ValueError("offset_days must be an integer")
    if relative_to == "today":
        base = now.astimezone(ZoneInfo(timezone_name)).date()
    elif relative_to in {"appointment", "alternative"}:
        if reference_date is None:
            raise ValueError("active reschedule relative date requires its reference date")
        base = reference_date
    else:
        raise ValueError("unsupported relative date anchor")
    return base + timedelta(days=offset_days)


def resolve_requested_date(
    value: date | str | Mapping[str, object] | None,
    *,
    now: datetime,
    timezone_name: str,
    active_reschedule: bool = False,
    active_reschedule_reference_kind: Literal["appointment", "alternative"] | None = None,
    active_reschedule_reference_date: date | None = None,
) -> date | None:
    """Resolve an absolute or typed relative local date.

    The model supplies only the relative offset. Active task context supplies the
    appointment/alternative anchor; if that reference is missing, resolution fails
    instead of falling back to today's date.
    """

    if value is None:
        return None
    if isinstance(value, datetime):
        raise ValueError("datetime is not accepted where a local date is required")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    if not isinstance(value, Mapping) or value.get("kind") != "relative":
        raise ValueError("requested_date must be an ISO date or a typed relative date")
    offset_days = value.get("offset_days")
    if isinstance(offset_days, bool) or not isinstance(offset_days, int):
        raise ValueError("relative date offset_days must be an integer")
    if active_reschedule and active_reschedule_reference_kind is None:
        raise ValueError("active reschedule requires an appointment or alternative date anchor")
    relative_to = active_reschedule_reference_kind or "today"
    return resolve_relative_date(
        offset_days,
        now=now,
        timezone_name=timezone_name,
        relative_to=relative_to,
        reference_date=active_reschedule_reference_date,
    )


def is_time_correction(
    previous: str | Mapping[str, object] | ExactTimeExpression | None,
    latest: str | Mapping[str, object] | ExactTimeExpression | None,
) -> bool:
    """A repeated value is not a correction; a different or cleared value is."""

    if previous is None or latest is None:
        return previous != latest
    return _expression_key(previous) != _expression_key(latest)


def _expression_key(
    value: str | Mapping[str, object] | ExactTimeExpression,
) -> tuple[object, ...]:
    parsed = parse_exact_time(value)
    if isinstance(parsed, str):
        return ("clocks", (parsed,))
    return ("clocks", candidate_clocks(parsed))


def filter_time_starts(
    starts: Sequence[str],
    *,
    kind: Literal["before", "after"] | None = None,
    anchor: str | None = None,
) -> list[str]:
    """Filter already verified starts around a resolved anchor; never ranks nearest.

    "After" includes the anchor and "before" does not (BL-A29).
    """

    values = sorted(set(starts))
    if kind is None:
        return values
    if anchor is None:
        raise ValueError("before/after filtering requires a resolved anchor")
    clock_minute(anchor)
    if kind == "before":
        return [value for value in values if value < anchor]
    if kind == "after":
        return [value for value in values if value >= anchor]
    raise ValueError("unsupported time filter")


def merge_starts_into_windows(
    local_date: str,
    starts: Sequence[str],
    *,
    duration_minutes: int,
) -> list[dict[str, object]]:
    """Merge contiguous synthetic slot intervals into date-grouped windows."""

    if duration_minutes <= 0:
        raise ValueError("duration_minutes must be positive")
    unique = sorted(set(starts))
    windows: list[dict[str, object]] = []
    for start in unique:
        start_minute = clock_minute(start)
        end_minute = start_minute + duration_minutes
        if windows and start_minute <= clock_minute(str(windows[-1]["end_local"])):
            windows[-1]["end_local"] = _clock_from_minutes(
                max(clock_minute(str(windows[-1]["end_local"])), end_minute)
            )
            windows[-1]["available_slot_count"] = int(windows[-1]["available_slot_count"]) + 1
        else:
            windows.append(
                {
                    "local_date": local_date,
                    "start_local": start,
                    "end_local": _clock_from_minutes(end_minute),
                    "available_slot_count": 1,
                }
            )
    return windows


def merge_slot_candidates(
    slots: Sequence[object],
    *,
    timezone_name: str,
) -> dict[str, list[dict[str, object]]]:
    """Merge real booking-engine slots into contiguous windows grouped by local date."""

    timezone_value = ZoneInfo(timezone_name)
    by_date: dict[str, list[tuple[datetime, datetime]]] = {}
    for slot in slots:
        start_at = slot.start_at
        end_at = slot.end_at
        local_start = start_at.astimezone(timezone_value)
        local_end = end_at.astimezone(timezone_value)
        local_date = local_start.date().isoformat()
        by_date.setdefault(local_date, []).append((local_start, local_end))

    grouped: dict[str, list[dict[str, object]]] = {}
    for local_date, intervals in sorted(by_date.items()):
        intervals.sort(key=lambda pair: pair[0])
        windows: list[dict[str, object]] = []
        seen_starts: set[str] = set()
        for start_at, end_at in intervals:
            start = start_at.strftime("%H:%M")
            end = end_at.strftime("%H:%M")
            if windows and start_at <= datetime.fromisoformat(
                f"{local_date}T{windows[-1]['end_local']}"
            ).replace(tzinfo=timezone_value):
                previous_end = datetime.fromisoformat(
                    f"{local_date}T{windows[-1]['end_local']}"
                ).replace(tzinfo=timezone_value)
                windows[-1]["end_local"] = max(previous_end, end_at).strftime("%H:%M")
                if start not in seen_starts:
                    windows[-1]["available_slot_count"] = int(
                        windows[-1]["available_slot_count"]
                    ) + 1
                    seen_starts.add(start)
            else:
                windows.append(
                    {
                        "local_date": local_date,
                        "start_local": start,
                        "end_local": end,
                        "available_slot_count": 1,
                    }
                )
                seen_starts.add(start)
        grouped[local_date] = windows
    return grouped


def resolve_expression(
    schedule: BranchDay | None,
    branch: str | None,
    day: str | None,
    expression: Mapping[str, object] | ExactTimeExpression | str,
) -> tuple[str, str | None]:
    """Compatibility helper for the offline scripted backend."""

    if schedule is None or branch != schedule.branch:
        return "needs_branch", None
    if day is None or day != schedule.day:
        return "needs_date", None
    result = resolve_time_expression(
        expression,
        requested_date=day,
        branch_id=branch,
        branch_hours=schedule.shifts,
    )
    if result.status == "resolved":
        return "resolved", result.resolved_time
    return result.status, None


def window_starts(starts: Sequence[str], request: Mapping[str, object]) -> list[str]:
    """Compatibility helper for the offline simulator; 'nearest' is intentionally removed."""

    kind = request.get("kind")
    if kind in {"before", "after"}:
        return filter_time_starts(starts, kind=kind, anchor=str(request.get("anchor") or ""))
    if kind is None:
        return sorted(set(starts))
    raise ValueError("unsupported V3 time-window query")
