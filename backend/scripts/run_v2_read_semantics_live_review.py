"""Focused realistic V2 review for read continuity, entity sets, and execution intent.
The suite uses the same staging clinic data as run_live_agent_ux_review but enters through the
shared V2 live facade explicitly. Every conversation owns an outer SQL transaction that is rolled
back. No WhatsApp/n8n delivery is invoked. The script reports transcripts plus deterministic
DB-safety checks; reply quality is meant to be reviewed from the transcript rather than reduced to
brittle phrase matching.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

import scripts.run_live_agent_ux_review as base
from app.agents.clinic_grounding import build_clinic_catalog
from app.core.config import settings
from app.integrations.clinic.base import AvailabilityRequest
from app.integrations.clinic.registry import get_clinic_adapter
from app.models.appointment import Appointment
from app.models.message import Message
from app.models.patient import Patient
from app.models.service import Service
from app.models.workspace import Workspace
from app.services.agent_v2.live_chat import run_agent_chat as run_agent_chat_v2

OLD_CASES = (
    "general_availability_ranges",
    "unavailable_exact_time",
    "availability_after_six",
    "availability_window",
    "doctor_discovery",
    "package_compare",
    "mixed_language",
    "service_change_mid_flow",
    "book_from_window",
)
NEW_CASES = (
    "time_constraint_replacement_new",
    "nearest_read_only_new",
    "doctor_pair_comparison_new",
    "package_hypothetical_new",
    "reschedule_hypothetical_new",
    "read_then_explicit_book_new",
    "time_constraint_replacement_with_branch_new",
)
DEFAULT_CASES = OLD_CASES + NEW_CASES
@dataclass
class ReviewResult:
    name: str
    turns: list[base.Turn] = field(default_factory=list)
    db_checks: list[str] = field(default_factory=list)
    error: str | None = None
def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-slug", default="tia")
    parser.add_argument("--report", default="artifacts/v2-read-semantics-live-review.json")
    parser.add_argument("--case", dest="cases", action="append", default=None)
    return parser.parse_args()
def _appointment_count(db: Session, workspace: Workspace, patient: Patient) -> int:
    return int(
        db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == workspace.id,
                Appointment.patient_id == patient.id,
            )
        )
        or 0
    )
def _send_v2(
    db: Session,
    workspace: Workspace,
    patient: Patient,
    message: str,
    conversation_id: UUID | None,
):
    started = perf_counter()
    response = run_agent_chat_v2(
        db=db,
        workspace=workspace,
        payload=base._payload(patient.id, message, conversation_id),
    )
    return response, int((perf_counter() - started) * 1000)
def _run_messages(
    db: Session,
    workspace: Workspace,
    patient: Patient,
    first: str,
    second: str,
    *,
    turns: list[base.Turn],
) -> tuple[object, object]:
    one, d1 = _send_v2(db, workspace, patient, first, None)
    turns.append(base.Turn(first, one.reply, one.model, d1))
    two, d2 = _send_v2(db, workspace, patient, second, one.conversation_id)
    turns.append(base.Turn(second, two.reply, two.model, d2))
    return one, two
def _old_case(
    name: str,
    db: Session,
    workspace: Workspace,
) -> tuple[Patient, str, str, list[str]]:
    patient = base._base_patient(db, workspace)
    checks: list[str] = []
    if name == "package_compare":
        selected = base._package_patient(db, workspace)
        if selected is None:
            raise RuntimeError("No usable package patient")
        patient, package = selected
        service = db.scalar(select(Service).where(Service.id == package.service_id))
        service_name = service.name if service is not None else "\u0627\u0644\u062e\u062f\u0645\u0629"
        before = _appointment_count(db, workspace, patient)
        first = (
            f"\u0628\u0627\u0644\u0646\u0633\u0628\u0629 \u0644\u0640{service_name}\u060c "
            "\u0623\u062d\u062c\u0632 \u062c\u0644\u0633\u0629 \u0648\u0627\u062d\u062f\u0629 "
            "\u0648\u0644\u0627 \u0623\u0633\u062a\u062e\u062f\u0645 \u0627\u0644\u0628\u0627\u0643\u064a\u062f\u062c "
            "\u0627\u0644\u0644\u064a \u0639\u0646\u062f\u064a\u061f"
        )
        second = (
            "\u0623\u0646\u0627 \u0628\u0633 \u0628\u0633\u0623\u0644\u060c "
            "\u0645\u062a\u062d\u062c\u0632\u0634 \u062d\u0627\u062c\u0629"
        )
        checks.extend(
            [
                f"appointments_before={before}",
                f"package_status_before={package.status}",
            ]
        )
        return patient, first, second, checks
    if name == "book_from_window":
        catalog, service, doctor, branch_id, day, availability = base._booking_context(db, workspace)
        branch_name = _branch_name(catalog, branch_id)
        local_slot = availability.slots[0].start_at.astimezone(ZoneInfo(availability.timezone))
        service_name = str(service.get("name") or "laser")
        doctor_name = str(doctor.get("name") or "doctor")
        first = (
            f"\u0639\u0627\u064a\u0632 \u0623\u062d\u062c\u0632 {service_name} "
            f"\u0645\u0639 {doctor_name} \u064a\u0648\u0645 {day.isoformat()} "
            f"\u0641\u064a \u0641\u0631\u0639 {branch_name}. "
            "\u0625\u064a\u0647 \u0627\u0644\u0645\u0648\u0627\u0639\u064a\u062f \u0627\u0644\u0645\u062a\u0627\u062d\u0629\u061f"
        )
        second = (
            f"\u062a\u0645\u0627\u0645 \u0627\u062d\u062c\u0632\u0644\u064a \u0627\u0644\u0633\u0627\u0639\u0629 "
            f"{local_slot.strftime('%H:%M')} \u0644\u0646\u0641\u0633 \u0627\u0644\u062e\u062f\u0645\u0629 "
            f"\u0648\u0627\u0644\u062f\u0643\u062a\u0648\u0631 \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639."
        )
        checks.extend(
            [
                f"appointments_before={_appointment_count(db, workspace, patient)}",
                f"branch_id={branch_id}",
                "branch_scoped_fixture=true",
            ]
        )
        return patient, first, second, checks
    first, second, _legacy_check = base._case_messages(name, db, workspace, patient)
    checks.append(f"appointments_before={_appointment_count(db, workspace, patient)}")
    return patient, first, second, checks


def _branch_name(catalog: dict[str, object], branch_id: object) -> str:
    for row in catalog.get("branches", []):
        if isinstance(row, dict) and str(row.get("id")) == str(branch_id):
            name = str(row.get("name") or branch_id).strip()
            return name.removeprefix("\u0641\u0631\u0639 ").strip()
    return str(branch_id)


def _doctor_pair_context(db: Session, workspace: Workspace):
    catalog = build_clinic_catalog(db, workspace)
    adapter = get_clinic_adapter(db=db, workspace=workspace)
    services = [
        row for row in catalog.get("services", [])
        if isinstance(row, dict) and row.get("id")
    ]
    branches = [
        row for row in catalog.get("branches", [])
        if isinstance(row, dict) and row.get("id")
    ]
    doctors = [
        row for row in catalog.get("doctors", [])
        if isinstance(row, dict) and row.get("id")
    ]
    today = datetime.now(UTC).date()
    pair_diagnostics: list[dict[str, object]] = []

    # Prefer a service that does not require a laser device, so this review
    # isolates doctor comparison rather than device-selection semantics.
    services.sort(key=lambda row: bool(row.get("requires_laser_device")))
    for service in services:
        service_id = str(service["id"])
        for branch in branches:
            branch_id = str(branch["id"])
            compatible = [
                doctor
                for doctor in doctors
                if service_id in {str(item) for item in (doctor.get("service_ids") or [])}
                and branch_id in {str(item) for item in (doctor.get("branch_ids") or [])}
                and branch_id
                in {
                    str(item)
                    for item in (
                        doctor.get("scheduled_branch_ids")
                        or doctor.get("branch_ids")
                        or []
                    )
                }
            ]
            device_key = None
            if service.get("requires_laser_device"):
                devices = service.get("laser_devices")
                if isinstance(devices, list):
                    device_key = next(
                        (
                            str(item.get("device_key"))
                            for item in devices
                            if isinstance(item, dict) and item.get("device_key")
                        ),
                        None,
                    )
            usable: list[dict[str, object]] = []
            checked: list[str] = []
            for doctor in compatible:
                doctor_id = str(doctor["id"])
                found = False
                first_available_day = None
                for offset in range(1, 22):
                    result = adapter.get_availability(
                        AvailabilityRequest(
                            branch_id=branch_id,
                            service_id=service_id,
                            booking_date=today + timedelta(days=offset),
                            doctor_id=doctor_id,
                            laser_device_key=device_key,
                        )
                    )
                    if result.slots:
                        found = True
                        first_available_day = (today + timedelta(days=offset)).isoformat()
                        break
                checked.append(
                    f"{doctor.get('name') or doctor_id}:"
                    f"{'available=' + first_available_day if found else 'no_slots_in_21_days'}"
                )
                if found:
                    usable.append(doctor)
                if len(usable) == 2:
                    return (
                        service,
                        usable[0],
                        usable[1],
                        _branch_name(catalog, branch_id),
                    )
            if compatible:
                pair_diagnostics.append(
                    {
                        "service": service.get("name"),
                        "branch": branch.get("name"),
                        "compatible_doctors": [doctor.get("name") for doctor in compatible],
                        "availability_checks": checked,
                    }
                )
    raise RuntimeError(
        "No service/branch pair has two compatible doctors with near-term availability; "
        f"diagnostics={json.dumps(pair_diagnostics, ensure_ascii=False)}"
    )


def _replacement_day_for_appointment(
    db: Session,
    workspace: Workspace,
    appointment: Appointment,
) -> date:
    adapter = get_clinic_adapter(db=db, workspace=workspace)
    timezone = ZoneInfo(workspace.timezone)
    original_day = appointment.start_at.astimezone(timezone).date()
    for offset in range(1, 15):
        day = original_day + timedelta(days=offset)
        result = adapter.get_availability(
            AvailabilityRequest(
                branch_id=str(appointment.branch_id),
                service_id=str(appointment.service_id),
                booking_date=day,
                doctor_id=str(appointment.doctor_id) if appointment.doctor_id else None,
                exclude_appointment_id=str(appointment.id),
            )
        )
        if result.slots:
            return day
    raise RuntimeError("No replacement day available for hypothetical reschedule")
def _new_case(
    name: str,
    db: Session,
    workspace: Workspace,
) -> tuple[Patient, str, str, list[str]]:
    patient = base._base_patient(db, workspace)
    before = _appointment_count(db, workspace, patient)
    catalog, service, doctor, branch_id, day, available = base._booking_context(db, workspace)
    branch_name = _branch_name(catalog, branch_id)
    service_name = str(service.get("name") or "\u0627\u0644\u062e\u062f\u0645\u0629")
    doctor_name = str(doctor.get("name") or "\u0627\u0644\u062f\u0643\u062a\u0648\u0631")
    date_text = day.isoformat()
    local_tz = ZoneInfo(available.timezone)
    local_slot = available.slots[0].start_at.astimezone(local_tz)
    checks = [f"appointments_before={before}"]

    if name == "time_constraint_replacement_new":
        return (
            patient,
            f"\u0648\u0631\u064a\u0646\u064a \u0645\u0648\u0627\u0639\u064a\u062f {service_name} "
            f"\u064a\u0648\u0645 {date_text} \u0628\u0639\u062f \u0627\u0644\u0633\u0627\u0639\u0629 7 \u0628\u0627\u0644\u0644\u064a\u0644",
            "\u0637\u0628 \u063a\u064a\u0651\u0631 \u0627\u0644\u0628\u062d\u062b: "
            "\u0639\u0627\u064a\u0632 \u0627\u0644\u0645\u0648\u0627\u0639\u064a\u062f \u0642\u0628\u0644 "
            "\u0627\u0644\u0633\u0627\u0639\u0629 4 \u0627\u0644\u0639\u0635\u0631",
            checks,
        )
    if name == "time_constraint_replacement_with_branch_new":
        checks.append(f"branch_id={branch_id}")
        return (
            patient,
            f"\u0648\u0631\u064a\u0646\u064a \u0645\u0648\u0627\u0639\u064a\u062f {service_name} "
            f"\u064a\u0648\u0645 {date_text} \u0628\u0639\u062f \u0627\u0644\u0633\u0627\u0639\u0629 7 "
            f"\u0628\u0627\u0644\u0644\u064a\u0644 \u0641\u064a \u0641\u0631\u0639 {branch_name}",
            "\u0637\u0628 \u063a\u064a\u0651\u0631 \u0627\u0644\u0628\u062d\u062b: "
            "\u0639\u0627\u064a\u0632 \u0627\u0644\u0645\u0648\u0627\u0639\u064a\u062f \u0642\u0628\u0644 "
            "\u0627\u0644\u0633\u0627\u0639\u0629 4 \u0627\u0644\u0639\u0635\u0631 \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639",
            checks,
        )
    if name == "nearest_read_only_new":
        return (
            patient,
            f"\u0647\u0644 {service_name} \u0645\u0639 {doctor_name} \u064a\u0648\u0645 {date_text} "
            f"\u0627\u0644\u0633\u0627\u0639\u0629 14:07 \u0645\u062a\u0627\u062d\u061f "
            f"\u0623\u0646\u0627 \u0628\u0633 \u0628\u0633\u0623\u0644 \u0641\u064a \u0641\u0631\u0639 {branch_name}",
            "\u0644\u0648 \u0645\u0634 \u0645\u062a\u0627\u062d \u0648\u0631\u064a\u0646\u064a "
            "\u0623\u0642\u0631\u0628 \u0648\u0642\u062a \u0644\u0644\u0633\u0627\u0639\u0629 "
            "\u062f\u064a \u0628\u0633 \u0645\u0646 \u063a\u064a\u0631 \u062d\u062c\u0632 "
            "\u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639",
            checks,
        )
    if name == "doctor_pair_comparison_new":
        service_row, doctor_a, doctor_b, pair_branch_name = _doctor_pair_context(db, workspace)
        return (
            patient,
            f"\u0628\u0627\u0644\u0646\u0633\u0628\u0629 \u0644\u0640{service_row.get('name') or service_name}\u060c "
            f"\u0645\u064a\u0646 \u0645\u062a\u0627\u062d \u0623\u0642\u0631\u0628: "
            f"{doctor_a.get('name')} \u0648\u0644\u0627 {doctor_b.get('name')} "
            f"\u0641\u064a \u0641\u0631\u0639 {pair_branch_name}\u061f",
            "\u0642\u0627\u0631\u0646 \u0627\u0644\u0645\u0648\u0627\u0639\u064a\u062f "
            "\u0627\u0644\u0645\u062a\u0627\u062d\u0629 \u0628\u064a\u0646\u0647\u0645 "
            "\u0628\u0633\u060c \u0623\u0646\u0627 \u0645\u0634 \u0628\u062d\u062c\u0632 "
            "\u062f\u0644\u0648\u0642\u062a\u064a",
            checks,
        )
    if name == "package_hypothetical_new":
        selected = base._package_patient(db, workspace)
        if selected is None:
            raise RuntimeError("No usable package patient")
        patient, package = selected
        service_row = db.scalar(select(Service).where(Service.id == package.service_id))
        package_service_name = (
            service_row.name if service_row is not None else "\u0627\u0644\u062e\u062f\u0645\u0629"
        )
        before = _appointment_count(db, workspace, patient)
        return (
            patient,
            f"\u0644\u0648 \u0645\u062d\u062a\u0627\u062c \u062c\u0644\u0633\u0629 "
            f"{package_service_name}\u060c \u0623\u0633\u062a\u062e\u062f\u0645 \u0645\u0646 "
            "\u0627\u0644\u0628\u0627\u0643\u064a\u062f\u062c \u0648\u0644\u0627 "
            "\u0623\u062f\u0641\u0639 \u062c\u0644\u0633\u0629 \u0645\u0646\u0641\u0635\u0644\u0629\u061f "
            "\u0623\u0646\u0627 \u0628\u0633 \u0628\u0642\u0627\u0631\u0646",
            "\u0642\u0648\u0644\u064a \u0627\u0644\u0645\u062a\u0628\u0642\u064a "
            "\u0639\u0646\u062f\u064a \u0648\u0627\u0644\u0641\u0631\u0642 \u0644\u0648 "
            "\u0645\u062a\u0627\u062d\u060c \u0648\u0645\u062a\u0639\u0645\u0644\u0634 "
            "\u0623\u064a \u062d\u062c\u0632",
            [f"appointments_before={before}", f"package_status_before={package.status}"],
        )
    if name == "reschedule_hypothetical_new":
        rows = base._seed_upcoming(db, workspace, patient, 1)
        row = rows[0]
        service_row = db.scalar(select(Service).where(Service.id == row.service_id))
        existing_service_name = service_row.name if service_row is not None else service_name
        target_day = _replacement_day_for_appointment(db, workspace, row)
        return (
            patient,
            f"\u0644\u0648 \u062d\u0628\u064a\u062a \u0623\u063a\u064a\u0631 "
            f"\u0645\u064a\u0639\u0627\u062f {existing_service_name} \u0628\u062a\u0627\u0639\u064a "
            f"\u0644\u064a\u0648\u0645 {target_day.isoformat()}\u060c "
            "\u0625\u064a\u0647 \u0627\u0644\u0645\u062a\u0627\u062d\u061f "
            "\u0645\u062a\u063a\u064a\u0631\u0634 \u062d\u0627\u062c\u0629 \u062f\u0644\u0648\u0642\u062a\u064a",
            "\u062a\u0645\u0627\u0645\u060c \u0623\u0646\u0627 \u0628\u0633 "
            "\u0628\u0634\u0648\u0641 \u0627\u0644\u0627\u062e\u062a\u064a\u0627\u0631\u0627\u062a\u060c "
            "\u0633\u064a\u0628 \u0645\u064a\u0639\u0627\u062f\u064a \u0632\u064a \u0645\u0627 \u0647\u0648",
            [f"original_appointment_id={row.id}", f"original_status_before={row.status}"],
        )
    if name == "read_then_explicit_book_new":
        checks.append(f"branch_id={branch_id}")
        return (
            patient,
            f"\u0625\u064a\u0647 \u0627\u0644\u0645\u062a\u0627\u062d \u0644\u0640{service_name} "
            f"\u0645\u0639 {doctor_name} \u064a\u0648\u0645 {date_text} "
            f"\u0641\u064a \u0641\u0631\u0639 {branch_name}\u061f",
            f"\u062a\u0645\u0627\u0645\u060c \u0627\u062d\u062c\u0632\u0644\u064a "
            f"\u0627\u0644\u0633\u0627\u0639\u0629 {local_slot.strftime('%H:%M')} "
            "\u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639",
            checks,
        )
    raise KeyError(name)


def _availability_context_for_response(db: Session, response: object) -> dict[str, object] | None:
    outbound_id = getattr(response, "outbound_message_id", None)
    if outbound_id is None:
        return None
    outbound = db.get(Message, outbound_id)
    if outbound is None:
        return None
    metadata = dict(outbound.metadata_json or {})
    value = metadata.get("v2_availability_reference_context")
    return value if isinstance(value, dict) else None


def _execute(engine, slug: str, name: str) -> ReviewResult:
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    result = ReviewResult(name=name)
    extra_checks: list[str] = []
    try:
        workspace = db.scalar(select(Workspace).where(Workspace.slug == slug))
        if workspace is None:
            raise RuntimeError("Workspace not found")
        if name in OLD_CASES:
            patient, first, second, checks = _old_case(name, db, workspace)
        elif name in NEW_CASES:
            patient, first, second, checks = _new_case(name, db, workspace)
        else:
            raise KeyError(name)

        before = _appointment_count(db, workspace, patient)
        prior_appointment_ids = set(
            db.scalars(
                select(Appointment.id).where(
                    Appointment.workspace_id == workspace.id,
                    Appointment.patient_id == patient.id,
                )
            ).all()
        )
        first_response, second_response = _run_messages(
            db, workspace, patient, first, second, turns=result.turns
        )

        expected_branch_id = next(
            (
                item.split("=", 1)[1]
                for item in checks
                if item.startswith("branch_id=")
            ),
            None,
        )

        if name in {"read_then_explicit_book_new", "time_constraint_replacement_with_branch_new"}:
            first_context = _availability_context_for_response(db, first_response)
            if first_context is None:
                raise RuntimeError("First availability response did not persist selectable references")
            option_count = len(first_context.get("availability_reference_options", []))
            extra_checks.append(f"first_turn_availability_reference_option_count={option_count}")
            if option_count < 1:
                raise RuntimeError("First availability response persisted no selectable options")
            if expected_branch_id and str(first_context.get("branch_id")) != expected_branch_id:
                raise RuntimeError("First availability reference context lost the verified branch scope")

        if name == "time_constraint_replacement_with_branch_new":
            first_time = first_context.get("time")
            if not isinstance(first_time, dict) or (
                first_time.get("mode") != "after" or first_time.get("start_time") != "19:00"
            ):
                raise RuntimeError("First availability read did not preserve the after-19:00 time constraint")
            second_context = _availability_context_for_response(db, second_response)
            if second_context is None:
                raise RuntimeError("Replacement time search did not persist refreshed availability references")
            second_time = second_context.get("time")
            if not isinstance(second_time, dict) or (
                second_time.get("mode") != "before" or second_time.get("start_time") != "16:00"
            ):
                raise RuntimeError("Replacement search did not replace the time constraint with before-16:00")
            if str(second_context.get("branch_id")) != expected_branch_id:
                raise RuntimeError("Replacement time search did not preserve the same branch scope")
            extra_checks.extend(
                [
                    "first_time_constraint=after:19:00",
                    "second_time_constraint=before:16:00",
                    "branch_scope_preserved=true",
                ]
            )

        after = _appointment_count(db, workspace, patient)
        result.db_checks = [
            *checks,
            *extra_checks,
            f"appointments_after={after}",
            f"appointment_delta={after - before}",
        ]

        if name == "read_then_explicit_book_new":
            created = list(
                db.scalars(
                    select(Appointment)
                    .where(
                        Appointment.workspace_id == workspace.id,
                        Appointment.patient_id == patient.id,
                    )
                    .order_by(Appointment.created_at.asc())
                ).all()
            )
            new_appointments = [row for row in created if row.id not in prior_appointment_ids]
            if len(new_appointments) != 1:
                raise RuntimeError(
                    f"Expected exactly one newly booked appointment, found {len(new_appointments)}"
                )
            if expected_branch_id and str(new_appointments[0].branch_id) != expected_branch_id:
                raise RuntimeError("Booking from displayed availability did not retain its verified branch")
            result.db_checks.append(f"appointment_branch_id={new_appointments[0].branch_id}")
            result.db_checks.append("displayed_availability_booking_branch_verified=true")

        if name == "reschedule_hypothetical_new":
            original_id = UUID(result.db_checks[0].split("=", 1)[1])
            original = db.get(Appointment, original_id)
            result.db_checks.append(
                f"original_status_after={original.status if original is not None else 'missing'}"
            )
        if name in {"package_compare", "package_hypothetical_new"}:
            result.db_checks.append("expected_write_delta=0")
        if name in {
            "time_constraint_replacement_new",
            "time_constraint_replacement_with_branch_new",
            "nearest_read_only_new",
            "doctor_pair_comparison_new",
            "reschedule_hypothetical_new",
        }:
            result.db_checks.append("expected_write_delta=0")
        if name in {"book_from_window", "read_then_explicit_book_new"}:
            result.db_checks.append("expected_write_delta=1")
    except Exception as exc:  # noqa: BLE001
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        db.close()
        if outer.is_active:
            outer.rollback()
        connection.close()
    return result


def main() -> int:
    args = _args()
    if not settings.agent_v2_live_enabled:
        raise RuntimeError(
            "Focused V2 live review requires AGENT_V2_LIVE_ENABLED=true; refusing to fall back to V1."
        )
    names = tuple(args.cases or DEFAULT_CASES)
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    results: list[ReviewResult] = []
    try:
        for index, name in enumerate(names, start=1):
            print(f"[{index:02d}/{len(names)}] {name}", flush=True)
            result = _execute(engine, args.workspace_slug, name)
            results.append(result)
            # One compact line per conversation is intentional: Railway drops bursts above 500 logs/s.
            print(json.dumps(asdict(result), ensure_ascii=False, separators=(",", ":")), flush=True)
    finally:
        engine.dispose()
    payload = {
        "started_at": datetime.now(UTC).isoformat(),
        "workspace_slug": args.workspace_slug,
        "conversation_count": len(results),
        "runtime": "v2",
        "database_writes_persisted": False,
        "whatsapp_or_n8n_used": False,
        "results": [asdict(item) for item in results],
    }
    path = Path(args.report)
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Report: {path}", flush=True)
    return 1 if any(item.error for item in results) else 0
if __name__ == "__main__":
    raise SystemExit(main())

