"""Read-only V3 availability adapter over the existing booking engine.

All identities passed here are already resolved to canonical UUIDs by the caller.
The adapter only reads. It never creates a proposal, reserves a slot or writes CRM data.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.branch import Branch
from app.models.doctor import Doctor
from app.models.service import Service
from app.models.working_hours import BranchWorkingHour
from app.services.booking import (
    BookingCompatibilityError,
    BookingRuleError,
    calculate_availability,
    resolve_timezone,
)
from app.services.device_resolution import choose_device, compatible_devices, device_reference
from app.services.requested_time import (
    TimeResolution,
    merge_slot_candidates,
    range_ends_before_it_starts,
    resolve_requested_date,
    resolve_time_expression,
    resolve_time_range,
)

MAX_LOOKAHEAD_DAYS = 7
DATES_PER_PAGE = 3
_CURSOR_RE = re.compile(r"^page_([a-f0-9]{16})_([1-9][0-9]*)$")


class AvailabilityAdapterError(ValueError):
    """A rejected V3 availability request; no domain state was changed."""


def _as_date(value: date | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        raise AvailabilityAdapterError("datetime is not accepted where a local date is required")
    return value if isinstance(value, date) else date.fromisoformat(value)


def _clock(value: time) -> str:
    return value.strftime("%H:%M")


def _branch_hours(
    db: Session, workspace_id: UUID, branch_id: UUID, day: date
) -> tuple[tuple[str, str], ...]:
    with db.no_autoflush:
        rows = list(
            db.scalars(
                select(BranchWorkingHour).where(
                    BranchWorkingHour.workspace_id == workspace_id,
                    BranchWorkingHour.branch_id == branch_id,
                    BranchWorkingHour.weekday == day.weekday(),
                ).order_by(BranchWorkingHour.start_time, BranchWorkingHour.end_time)
            )
        )
    return tuple((_clock(row.start_time), _clock(row.end_time)) for row in rows)


def _select_branch(
    db: Session, workspace, branch_id: UUID | None
) -> Branch | None:
    if branch_id is not None:
        with db.no_autoflush:
            branch = db.scalar(
                select(Branch).where(
                    Branch.id == branch_id,
                    Branch.workspace_id == workspace.id,
                    Branch.is_active.is_(True),
                )
            )
        if branch is None:
            raise AvailabilityAdapterError("branch_not_found_or_cross_tenant")
        return branch

    with db.no_autoflush:
        branches = list(
            db.scalars(
                select(Branch).where(
                    Branch.workspace_id == workspace.id,
                    Branch.is_active.is_(True),
                ).order_by(Branch.id)
            )
        )
    if len(branches) == 1:
        return branches[0]
    # Multiple branches are not collapsed into one synthetic schedule. The active
    # task/customer context must resolve the branch before availability is queried.
    return None


def _validate_service(db: Session, workspace, service_id: UUID) -> Service:
    with db.no_autoflush:
        service = db.scalar(
            select(Service).where(
                Service.id == service_id,
                Service.workspace_id == workspace.id,
                Service.is_active.is_(True),
            )
        )
    if service is None:
        raise AvailabilityAdapterError("service_not_found_or_cross_tenant")
    return service


def _validate_doctor(db: Session, workspace, doctor_id: UUID | None) -> None:
    if doctor_id is None:
        return
    with db.no_autoflush:
        doctor = db.scalar(
            select(Doctor).where(
                Doctor.id == doctor_id,
                Doctor.workspace_id == workspace.id,
                Doctor.is_active.is_(True),
                Doctor.booking_enabled.is_(True),
            )
        )
    if doctor is None:
        raise AvailabilityAdapterError("doctor_not_found_or_cross_tenant")


def _date_range(
    requested_date: date | None,
    date_range: Mapping[str, object] | None,
) -> tuple[list[date], str | None]:
    if date_range is None:
        return ([requested_date] if requested_date is not None else []), None

    start = _as_date(date_range.get("start_date"))  # type: ignore[arg-type]
    end = _as_date(date_range.get("end_date"))  # type: ignore[arg-type]
    max_days = date_range.get("max_days")
    cursor = date_range.get("cursor")
    if start is None or end is None:
        raise AvailabilityAdapterError("date_range_requires_start_and_end")
    if isinstance(max_days, bool) or not isinstance(max_days, int) or not 1 <= max_days <= MAX_LOOKAHEAD_DAYS:
        raise AvailabilityAdapterError("date_range_max_days_must_be_1_to_7")
    span = (end - start).days + 1
    if span <= 0 or span > max_days or span > MAX_LOOKAHEAD_DAYS:
        raise AvailabilityAdapterError("date_range_exceeds_max_days")
    if requested_date is not None and not start <= requested_date <= end:
        raise AvailabilityAdapterError("requested_date_outside_date_range")
    if cursor is not None and not isinstance(cursor, str):
        raise AvailabilityAdapterError("invalid_date_cursor")
    return [start + timedelta(days=offset) for offset in range(span)], cursor


def _envelope(
    outcome: str,
    *,
    timezone_name: str,
    resolution: TimeResolution,
    branch_hours: Sequence[tuple[str, str]] = (),
    exact_slot_available: bool | None = None,
    exact_slot: dict[str, object] | None = None,
    available_slots: list[dict[str, object]] | None = None,
    dynamic_windows: list[dict[str, object]] | None = None,
    next_cursor: str | None = None,
    error_code: str | None = None,
    summary: str = "Availability was checked. No reservation or other write was made.",
    next_question: str | None = None,
) -> dict[str, object]:
    data = {
        "timezone": timezone_name,
        "exact_slot_available": exact_slot_available,
        "exact_slot": exact_slot,
        "available_slots": available_slots or [],
        "dynamic_windows": dynamic_windows or [],
        "next_cursor": next_cursor,
        "resolution": {
            "status": resolution.status,
            "candidate_times": list(resolution.candidate_times),
            "resolved_time": resolution.resolved_time,
        },
        "branch_hours": [
            {"start_local": start, "end_local": end} for start, end in branch_hours
        ],
    }
    error = (
        {"code": error_code, "message": summary, "retryable": False}
        if error_code
        else None
    )
    return {
        "outcome": outcome,
        "data": data,
        "customer_visible": {"summary": summary, "facts": [], "next_question": next_question},
        "error": error,
    }


def _slot_ref(slot, *, service_id: UUID, branch_id: UUID) -> str:
    raw = "|".join(
        (
            str(service_id),
            str(branch_id),
            str(slot.doctor_id),
            slot.start_at.isoformat(),
            str(slot.duration_minutes),
            str(slot.price_minor),
            str(slot.currency),
            str(slot.laser_device_key or ""),
        )
    )
    return "slot_" + sha256(raw.encode("utf-8")).hexdigest()[:16]


def _slot_to_contract(
    slot,
    *,
    timezone_name: str,
    service_id: UUID,
    branch_id: UUID,
    service_ref: str,
    branch_ref: str,
    device_ref: str | None,
    doctor_ref: str | None,
    doctor_ref_by_id: Mapping[UUID, str] | None,
) -> dict[str, object]:
    local_start = slot.start_at.astimezone(ZoneInfo(timezone_name))
    resolved_doctor_ref = (
        doctor_ref
        if doctor_ref is not None
        else (doctor_ref_by_id or {}).get(slot.doctor_id)
    )
    if resolved_doctor_ref is None:
        # Opaque deterministic reference. Callers with a semantic catalogue should
        # pass doctor_ref_by_id so the result reuses the existing model-facing ref.
        resolved_doctor_ref = "doctor_" + slot.doctor_id.hex
    return {
        "slot_ref": _slot_ref(slot, service_id=service_id, branch_id=branch_id),
        "service_ref": service_ref,
        "branch_ref": branch_ref,
        "doctor_ref": resolved_doctor_ref,
        "local_date": local_start.date().isoformat(),
        "local_start": local_start.strftime("%H:%M"),
        "duration_minutes": int(slot.duration_minutes),
        "price_minor": int(slot.price_minor),
        "currency": slot.currency,
        "device_ref": device_ref or (
            "device_" + sha256(str(slot.laser_device_key).encode("utf-8")).hexdigest()[:16]
            if slot.laser_device_key else None
        ),
    }


def _date_pages(
    grouped: Mapping[str, list[dict[str, object]]],
    *,
    scope: Mapping[str, object],
    cursor: str | None,
) -> tuple[list[dict[str, object]], str | None]:
    dates = [day for day, windows in sorted(grouped.items()) if windows]
    digest = sha256(
        json.dumps({"scope": scope, "groups": grouped}, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]
    offset = 0
    if cursor:
        match = _CURSOR_RE.fullmatch(cursor)
        if match is None or match.group(1) != digest:
            raise AvailabilityAdapterError("stale_date_cursor")
        offset = int(match.group(2)) * DATES_PER_PAGE
        if offset >= len(dates):
            raise AvailabilityAdapterError("stale_date_cursor")
    page_dates = dates[offset : offset + DATES_PER_PAGE]
    page = [window for day in page_dates for window in grouped[day]]
    next_cursor = (
        f"page_{digest}_{offset // DATES_PER_PAGE + 1}"
        if offset + DATES_PER_PAGE < len(dates)
        else None
    )
    return page, next_cursor


def _days_without_a_time(days, grouped, windows) -> str:
    """The checked days that have no window, by name. Left unsaid, a full day reads like one that nobody checked.

    A page speaks of the days from its first date to the first one of the next page.
    """
    free = sorted(day for day, found in grouped.items() if found)
    shown = [day for day in free if day in {str(window["local_date"]) for window in windows}]
    start = "" if shown[0] == free[0] else shown[0]
    end = next((day for day in free if day > shown[-1]), None)
    empty = [day for day in days if start <= (key := day.isoformat()) and (end is None or key < end) and key not in free]
    if not empty:
        return ""
    return " Checked too, with nothing free for this request: " + ", ".join(f"{day:%A}" for day in empty) + "."


def _incompatible_summary(exc: BookingCompatibilityError) -> str:
    # The caller refuses a doctor who never does the service. What is left is a weekday exclusion.
    if exc.dimension == "doctor":
        return "This doctor is not available for this service on the requested date. Another date may be free."
    return str(exc)


def _calculate_day(
    db: Session,
    *,
    workspace,
    branch: Branch,
    service: Service,
    booking_date: date,
    doctor_id: UUID | None,
    laser_device_key: str | None,
    now: datetime,
    exclude_appointment_id: UUID | None,
):
    with db.no_autoflush:
        return calculate_availability(
            db=db,
            workspace=workspace,
            branch_id=branch.id,
            service_id=service.id,
            booking_date=booking_date,
            doctor_id=doctor_id,
            exclude_appointment_id=exclude_appointment_id,
            now=now.astimezone(UTC),
            preloaded_branch=branch,
            preloaded_service=service,
            laser_device_key=laser_device_key,
            busy_before_override=timedelta(minutes=max(int(service.buffer_before_minutes or 0), 0)),
            busy_after_override=timedelta(minutes=max(int(service.buffer_after_minutes or 0), 0)),
        )




def find_availability_v3(
    db: Session,
    workspace,
    *,
    service_id: UUID,
    service_ref: str,
    branch_id: UUID | None,
    branch_ref: str | None,
    requested_date: date | str | Mapping[str, object] | None,
    requested_time: str | Mapping[str, object] | None,
    date_range: Mapping[str, object] | None,
    now: datetime,
    branch_ref_by_id: Mapping[UUID, str] | None = None,
    service_ref_by_id: Mapping[UUID, str] | None = None,
    doctor_id: UUID | None = None,
    doctor_ref: str | None = None,
    doctor_ref_by_id: Mapping[UUID, str] | None = None,
    laser_device_key: str | None = None,
    device_ref: str | None = None,
    device_key_by_ref: Mapping[str, str] | None = None,
    reference_device_key: str | None = None,
    exclude_device_keys: frozenset[str] = frozenset(),
    exclude_appointment_id: UUID | None = None,
    active_reschedule: bool = False,
    active_reschedule_reference_date: date | None = None,
    active_reschedule_reference_kind: Literal["appointment", "alternative"] | None = None,
) -> dict[str, object]:
    """Resolve a typed time request and read verified availability.

    Exact requests are resolved against one branch/day before the exact start is
    checked. A failed exact check falls back to date-grouped windows, never to the
    opposite AM/PM candidate. All dates are bounded to seven local days and pages
    contain at most three dates.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise AvailabilityAdapterError("now_must_be_timezone_aware")
    requested_day = (
        _as_date(requested_date)
        if requested_date is None or isinstance(requested_date, (date, str))
        else None
    )
    try:
        branch = _select_branch(db, workspace, branch_id)
        service = _validate_service(db, workspace, service_id)
        _validate_doctor(db, workspace, doctor_id)
    except AvailabilityAdapterError as exc:
        code = str(exc)
        fallback_tz = getattr(workspace, "timezone", "UTC") or "UTC"
        resolution = TimeResolution(status="needs_branch" if "branch" in code else "needs_date")
        outcome = "not_found"
        return _envelope(
            outcome,
            timezone_name=fallback_tz,
            resolution=resolution,
            error_code=code,
            summary="The requested clinic resource could not be verified in this workspace.",
        )

    if service_ref_by_id is None or service_ref_by_id.get(service.id) != service_ref:
        return _envelope(
            "not_found",
            timezone_name=getattr(workspace, "timezone", "UTC") or "UTC",
            resolution=TimeResolution(status="needs_branch"),
            error_code="service_ref_mismatch",
            summary="The service reference does not identify the selected workspace service.",
        )
    if branch is not None and branch_ref is not None and (
        branch_ref_by_id is None or branch_ref_by_id.get(branch.id) != branch_ref
    ):
        return _envelope(
            "not_found",
            timezone_name=getattr(workspace, "timezone", "UTC") or "UTC",
            resolution=TimeResolution(status="needs_branch"),
            error_code="branch_ref_mismatch",
            summary="The branch reference does not identify the selected workspace branch.",
        )
    if doctor_ref is not None and (
        doctor_id is None
        or doctor_ref_by_id is None
        or doctor_ref_by_id.get(doctor_id) != doctor_ref
    ):
        return _envelope(
            "not_found",
            timezone_name=getattr(workspace, "timezone", "UTC") or "UTC",
            resolution=TimeResolution(status="needs_branch"),
            error_code="doctor_ref_mismatch",
            summary="The doctor reference does not identify the selected workspace doctor.",
        )
    if device_ref is not None and (
        laser_device_key is None
        or device_key_by_ref is None
        or device_key_by_ref.get(device_ref) != laser_device_key
    ):
        return _envelope(
            "not_found",
            timezone_name=getattr(workspace, "timezone", "UTC") or "UTC",
            resolution=TimeResolution(status="needs_branch"),
            error_code="device_ref_mismatch",
            summary="The device reference does not identify the selected compatible device.",
        )

    if branch is None:
        branch_resolution = resolve_time_expression(
            requested_time,
            requested_date=requested_day,
            branch_id=None,
            branch_hours=(),
        )
        return _envelope(
            "needs_clarification",
            timezone_name=getattr(workspace, "timezone", "UTC") or "UTC",
            resolution=branch_resolution,
            error_code="branch_required",
            summary="A single branch must be selected; branch hours are never combined.",
            next_question="Which branch would you like?",
        )

    timezone_value = resolve_timezone(workspace, branch)
    timezone_name = timezone_value.key
    if isinstance(requested_date, Mapping):
        try:
            requested_day = resolve_requested_date(
                requested_date,
                now=now,
                timezone_name=timezone_name,
                active_reschedule=active_reschedule,
                active_reschedule_reference_kind=active_reschedule_reference_kind,
                active_reschedule_reference_date=active_reschedule_reference_date,
            )
        except (ValueError, TypeError) as exc:
            return _envelope(
                "needs_clarification",
                timezone_name=timezone_name,
                resolution=TimeResolution(status="needs_date"),
                error_code="relative_date_needs_reference",
                summary=str(exc),
                next_question="Which appointment or alternative date should this reschedule be based on?",
            )
    if (
        isinstance(requested_time, Mapping)
        and requested_time.get("kind") == "between"
        and range_ends_before_it_starts(requested_time["start"], requested_time["end"])
    ):
        # Nothing was searched, so this must never read as "nothing is free".
        return _envelope(
            "needs_clarification",
            timezone_name=timezone_name,
            resolution=TimeResolution(status="clarify_period"),
            error_code="range_ends_before_it_starts",
            summary=(
                "The end hour is not after the start hour, so nothing was searched. "
                "Check AM and PM of both hours."
            ),
            next_question="From which hour to which hour?",
        )
    if service.requires_laser_device:
        options = [
            (device, price)
            for device, price in compatible_devices(db, service, branch)
            if device.device_key not in exclude_device_keys
        ]
        chosen = choose_device(options, laser_device_key, reference_device_key)
        if chosen is None:
            if not options or laser_device_key is not None:
                return _envelope(
                    "not_available",
                    timezone_name=timezone_name,
                    resolution=TimeResolution(status="needs_date"),
                    error_code="no_compatible_device",
                    summary="No compatible active device for this request.",
                )
            choices = []
            for device, price in options:
                ref = device_reference(device)
                result = find_availability_v3(
                    db,
                    workspace,
                    service_id=service_id,
                    service_ref=service_ref,
                    branch_id=branch.id,
                    branch_ref=branch_ref,
                    branch_ref_by_id=branch_ref_by_id,
                    service_ref_by_id=service_ref_by_id,
                    doctor_id=doctor_id,
                    doctor_ref=doctor_ref,
                    doctor_ref_by_id=doctor_ref_by_id,
                    laser_device_key=device.device_key,
                    device_ref=ref,
                    device_key_by_ref={ref: device.device_key},
                    now=now,
                    requested_date=requested_day,
                    requested_time=requested_time,
                    date_range=date_range,
                    exclude_appointment_id=exclude_appointment_id,
                    active_reschedule=active_reschedule,
                    active_reschedule_reference_date=active_reschedule_reference_date,
                    active_reschedule_reference_kind=active_reschedule_reference_kind,
                )
                choices.append(
                    dict(
                        device_ref=ref,
                        name=device.name,
                        price_minor=price.price_minor,
                        currency=price.currency,
                        availability=result["data"],
                        outcome=result["outcome"],
                    )
                )
            response = _envelope(
                "needs_choice",
                timezone_name=timezone_name,
                resolution=TimeResolution(status="needs_date"),
                summary="Choose a compatible device.",
                next_question="Which device would you prefer?",
            )
            response["data"] = {"device_options": choices}
            return response
        laser_device_key = chosen
        device_ref = device_ref or next(
            device_reference(d) for d, _ in options if d.device_key == chosen
        )

    is_anchor_query = isinstance(requested_time, Mapping) and requested_time.get("kind") in {
        "before",
        "after",
        "between",
    }
    if requested_day is None and requested_time is not None and not is_anchor_query:
        # Do not resolve an exact spoken period by merging weekday schedules across a range.
        result = resolve_time_expression(
            requested_time,
            requested_date=None,
            branch_id=str(branch.id),
            branch_hours=(),
        )
        return _envelope(
            "needs_clarification",
            timezone_name=timezone_name,
            resolution=result,
            error_code="date_required",
            summary="The requested time is preserved, but a local date is needed to check this branch's hours.",
            next_question="Which day should I check?",
        )

    try:
        if date_range is not None and date_range.get("kind") == "from_today":
            count = date_range.get("days")
            if (
                set(date_range) != {"kind", "days"}
                or type(count) is not int
                or not 1 <= count <= 7
                or requested_date is not None
            ):
                raise AvailabilityAdapterError("invalid_relative_range")
            today = now.astimezone(timezone_value).date()
            date_range = {
                "start_date": today,
                "end_date": today + timedelta(days=count - 1),
                "max_days": count,
                "cursor": None,
            }
        days, cursor = _date_range(requested_day, date_range)
    except AvailabilityAdapterError as exc:
        return _envelope(
            "needs_clarification",
            timezone_name=timezone_name,
            resolution=TimeResolution(status="needs_date"),
            error_code=str(exc),
            summary="The requested date range is invalid or exceeds the seven-day limit.",
            next_question="Please choose a date range of no more than seven days.",
        )

    if not days:
        return _envelope(
            "needs_clarification",
            timezone_name=timezone_name,
            resolution=TimeResolution(status="needs_date"),
            error_code="date_required",
            summary="A local date or bounded date range is required.",
            next_question="Which day should I check?",
        )

    if requested_time is not None and requested_day is not None and not is_anchor_query:
        hours = _branch_hours(db, workspace.id, branch.id, requested_day)
        resolution = resolve_time_expression(
            requested_time,
            requested_date=requested_day,
            branch_id=str(branch.id),
            branch_hours=hours,
        )
        if resolution.status == "clarify_period":
            candidates = resolution.candidate_times
            labels = " or ".join(candidates)
            return _envelope(
                "needs_clarification",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                error_code="clarify_period",
                summary="The spoken hour has two valid interpretations during this branch's working hours.",
                next_question=f"Did you mean {labels}?",
            )
        if resolution.status == "outside_hours":
            hours_text = ", ".join(f"{start}–{end}" for start, end in hours) or "no working hours recorded"
            return _envelope(
                "not_available",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                exact_slot_available=False,
                error_code="outside_hours",
                summary=f"The requested time is outside this branch's working hours ({hours_text}).",
            )
        if resolution.status in {"needs_branch", "needs_date"}:
            return _envelope(
                "needs_clarification",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                error_code=resolution.status,
                summary="The requested time needs more context before availability can be checked.",
                next_question="Which day should I check?" if resolution.status == "needs_date" else "Which branch?",
            )

        resolved_time = resolution.resolved_time
        if resolved_time is None:
            return _envelope(
                "needs_clarification",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                error_code="time_not_resolved",
                summary="The requested time could not be resolved safely.",
            )
        exact_timezone = timezone_value
        exact_start = datetime.combine(
            requested_day, time.fromisoformat(resolved_time), tzinfo=exact_timezone
        )
        try:
            _reported_timezone, exact_candidates = _calculate_day(
                db,
                workspace=workspace,
                branch=branch,
                service=service,
                booking_date=requested_day,
                doctor_id=doctor_id,
                laser_device_key=laser_device_key,
                now=now,
                exclude_appointment_id=exclude_appointment_id,
            )

        except BookingCompatibilityError as exc:
            return _envelope(
                "not_available",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                exact_slot_available=False,
                error_code="resource_incompatible",
                summary=_incompatible_summary(exc),
            )
        except BookingRuleError as exc:
            return _envelope(
                "not_available",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                exact_slot_available=False,
                error_code="availability_rejected",
                summary=str(exc),
            )

        exact_candidates = [slot for slot in exact_candidates if slot.start_at == exact_start.astimezone(UTC)]
        if exact_candidates:
            exact_rows = [
                _slot_to_contract(
                    slot,
                    timezone_name=timezone_name,
                    service_id=service_id,
                    branch_id=branch.id,
                    service_ref=service_ref,
                    branch_ref=branch_ref or ("branch_" + branch.id.hex),
                    device_ref=device_ref,
                    doctor_ref=doctor_ref,
                    doctor_ref_by_id=doctor_ref_by_id,
                )
                for slot in exact_candidates
            ]
            return _envelope(
                "ok",
                timezone_name=timezone_name,
                resolution=resolution,
                branch_hours=hours,
                exact_slot_available=True,
                exact_slot=exact_rows[0],
                available_slots=exact_rows,
                summary="The exact requested slot is available. No slot has been reserved.",
            )
        exact_slot_available: bool | None = False
    else:
        resolution = TimeResolution(status="resolved")
        exact_slot_available = None

    # A before/after/between request is a window filter. Its typed hours are resolved per
    # local date; an ambiguous date-specific period stops the search for clarification.
    if is_anchor_query:
        mode = str(requested_time["kind"])
        anchor = requested_time.get("anchor")
        resolved_anchors: dict[date, str | tuple[str, str]] = {}
        for day in days:
            day_hours = _branch_hours(db, workspace.id, branch.id, day)
            if mode == "between":
                ranges = resolve_time_range(requested_time["start"], requested_time["end"], day_hours)
                if len(ranges) == 1:
                    resolved_anchors[day] = ranges[0]
                anchor_result = TimeResolution(
                    status="clarify_period" if len(ranges) > 1 else "resolved",
                    candidate_times=tuple(first for first, _last in ranges),
                )
            else:
                anchor_result = resolve_time_expression(
                    anchor, requested_date=day, branch_id=str(branch.id), branch_hours=day_hours
                )
            if anchor_result.status == "clarify_period":
                return _envelope(
                    "needs_clarification",
                    timezone_name=timezone_name,
                    resolution=anchor_result,
                    branch_hours=day_hours,
                    error_code="clarify_period",
                    summary="The requested hours have two valid interpretations for the requested branch day.",
                    next_question=f"Did you mean { ' or '.join(anchor_result.candidate_times) }?",
                )
            if anchor_result.status == "resolved" and anchor_result.resolved_time:
                resolved_anchors[day] = anchor_result.resolved_time
        # A different schedule can resolve the same spoken anchor differently on
        # different days; filtering is applied independently to each local date.
        # A range has no single hour to report.
        unique_anchors = () if mode == "between" else tuple(sorted(set(resolved_anchors.values())))
        resolution = TimeResolution(
            status="resolved",
            candidate_times=unique_anchors,
            resolved_time=unique_anchors[0] if len(unique_anchors) == 1 else None,
        )
        if not resolved_anchors:
            first_day = days[0]
            first_hours = _branch_hours(db, workspace.id, branch.id, first_day)
            outside = TimeResolution(
                status="outside_hours",
                candidate_times=(),
                resolved_time=None,
            )
            return _envelope(
                "not_available",
                timezone_name=timezone_name,
                resolution=outside,
                branch_hours=first_hours,
                error_code="outside_hours",
                summary="The requested hours are outside the branch's working hours for the searched dates.",
            )
    else:
        mode = None
        resolved_anchors = {}

    try:
        grouped: dict[str, list[dict[str, object]]] = {}
        all_slots = []
        doctor_error = None
        doctor_can_work = False
        for day in days:
            day_hours = _branch_hours(db, workspace.id, branch.id, day)
            if mode is not None and day not in resolved_anchors:
                continue
            try:
                _reported_timezone, slots = _calculate_day(
                    db,
                    workspace=workspace,
                    branch=branch,
                    service=service,
                    booking_date=day,
                    doctor_id=doctor_id,
                    laser_device_key=laser_device_key,
                    now=now,
                    exclude_appointment_id=exclude_appointment_id,
                )
            except BookingCompatibilityError as exc:
                if exc.dimension != "doctor":
                    raise
                # The doctor can be excluded on one weekday only. Keep the other days.
                doctor_error = exc
                continue
            doctor_can_work = True
            if mode is not None:
                # «بعد ٦» includes 6:00, and «قبل ٦» does not (BL-A29). A range includes both of its
                # hours, because the end is the last start (BL-A33).
                anchor_time = resolved_anchors[day]
                first, last = anchor_time if mode == "between" else (anchor_time, "24:00")
                slots = [
                    slot for slot in slots
                    if (
                        slot.start_at.astimezone(timezone_value).strftime("%H:%M") < anchor_time
                        if mode == "before"
                        else first <= slot.start_at.astimezone(timezone_value).strftime("%H:%M") <= last
                    )
                ]
            all_slots.extend(slots)
        if doctor_error is not None and not doctor_can_work:
            raise doctor_error
        grouped = merge_slot_candidates(all_slots, timezone_name=timezone_name)
        scope = {
            "workspace_id": str(workspace.id),
            "branch_id": str(branch.id),
            "service_id": str(service.id),
            "doctor_id": str(doctor_id) if doctor_id else None,
            "device_key": laser_device_key,
            "days": [day.isoformat() for day in days],
            "requested_time": requested_time,
        }
        page_windows, next_cursor = _date_pages(grouped, scope=scope, cursor=cursor)
    except AvailabilityAdapterError as exc:
        return _envelope(
            "conflict",
            timezone_name=timezone_name,
            resolution=resolution,
            exact_slot_available=exact_slot_available,
            error_code=str(exc),
            summary="Availability changed since the previous date page. Please refresh the search.",
        )
    except BookingCompatibilityError as exc:
        return _envelope(
            "not_available",
            timezone_name=timezone_name,
            resolution=resolution,
            exact_slot_available=exact_slot_available,
            error_code="resource_incompatible",
            summary=_incompatible_summary(exc),
        )
    except BookingRuleError as exc:
        return _envelope(
            "not_available",
            timezone_name=timezone_name,
            resolution=resolution,
            exact_slot_available=exact_slot_available,
            error_code="availability_rejected",
            summary=str(exc),
        )

    if not page_windows:
        return _envelope(
            "not_available",
            timezone_name=timezone_name,
            resolution=resolution,
            exact_slot_available=exact_slot_available,
            error_code="no_availability",
            summary=(
                "No verified availability was found in the requested date range. "
                + (f"Only {days[0]:%A} to {days[-1]:%A} were checked, so say which days these are. " if len(days) > 1 else "")
                + "Nothing was reserved."
            ),
            next_question="Would you like me to widen the date range?",
        )
    return _envelope(
        "ok",
        timezone_name=timezone_name,
        resolution=resolution,
        exact_slot_available=exact_slot_available,
        dynamic_windows=page_windows,
        next_cursor=next_cursor,
        summary="Verified availability windows are shown by local date. No slot has been reserved."
        + _days_without_a_time(days, grouped, page_windows),
    )
