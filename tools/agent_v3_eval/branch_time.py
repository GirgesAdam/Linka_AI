"""Offline oracle over annotated inputs. No parsing of replies or customer language."""

from dataclasses import dataclass
from datetime import time


def minute(value: str) -> int:
    if value == "24:00":
        return 1440
    stamp = time.fromisoformat(value)
    if stamp.strftime("%H:%M") != value:
        raise ValueError("Use local HH:MM")
    return stamp.hour * 60 + stamp.minute


@dataclass(frozen=True)
class BranchDay:
    branch: str
    day: str
    shifts: tuple[tuple[str, str], ...]

    def permits(self, start: str, duration: int = 1) -> bool:
        at = minute(start)
        if duration <= 0:
            raise ValueError("Duration must be positive")
        return any(minute(left) <= at and at + duration <= minute(right) for left, right in self.shifts)


def resolve_clock(schedule: BranchDay | None, branch, day, clock: str, *, explicit: bool):
    """LT-01..03. Orthogonal to slot inventory. Split overnight hours by local date."""
    if not schedule or (branch, day) != (schedule.branch, schedule.day):
        return "need_schedule", None
    at = minute(clock)
    if explicit:
        return ("check_availability", clock) if schedule.permits(clock) else ("closed", None)
    if not 1 <= at // 60 <= 12:
        raise ValueError("A spoken hour must be between one and twelve")
    hour, mins = divmod(at % 720, 60)
    candidates = [f"{h:02d}:{mins:02d}" for h in (hour, hour + 12)]
    valid = [value for value in candidates if schedule.permits(value)]
    if len(valid) == 1:
        return "check_availability", valid[0]
    return ("clarify_period" if valid else "closed"), None


def resolve_expression(schedule, branch, day, expression):
    """Resolve an already schema-validated 12-hour expression against one local day."""
    hour = expression["hour"]
    period = expression["period"]
    explicit = period != "unspecified"
    if explicit:
        hour = hour % 12 + (12 if period == "pm" else 0)
    return resolve_clock(schedule, branch, day, f"{hour:02d}:{expression['minute']:02d}", explicit=explicit)


def window_starts(starts, request):
    """Synthetic slot starts only. A window query never selects a slot."""
    times = sorted(set(starts))
    kind = request["kind"]
    if kind == "before":
        return [t for t in reversed(times) if t < request["anchor"]]
    if kind == "after":
        return [t for t in times if t > request["anchor"]]
    if kind == "range":
        return [t for t in times if request["start"] <= t <= request["end"]]
    if kind == "nearest":
        anchor = minute(request["anchor"])
        return sorted(times, key=lambda t: (abs(minute(t) - anchor), t))
    return times
