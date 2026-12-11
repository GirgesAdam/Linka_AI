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
        service_name = service.name if service is not None else "Ø§Ù„Ø®Ø¯Ù…Ø©"
        before = _appointment_count(db, workspace, patient)
        first = f"Ø¨Ø§Ù„Ù†Ø³Ø¨Ø© Ù„Ù€{service_name} Ø£Ø­Ø¬Ø² Ø¬Ù„Ø³Ø© ÙˆØ§Ø­Ø¯Ø© ÙˆÙ„Ø§ Ø£Ø³ØªØ®Ø¯Ù… Ø§Ù„Ø¨Ø§ÙƒÙŠØ¯Ø¬ Ø§Ù„Ù„ÙŠ Ø¹Ù†Ø¯ÙŠØŸ"
        second = "Ø£Ù†Ø§ Ø¨Ø³ Ø¨Ø³Ø£Ù„ØŒ Ù…ØªØ­Ø¬Ø²Ø´ Ø­Ø§Ø¬Ø©"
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
            f"\u0641\u064a \u0641\u0631\u0639 {branch_name}. \u0625\u064a\u0647 \u0627\u0644\u0645\u0648\u0627\u0639\u064a\u062f \u0627\u0644\u0645\u062a\u0627\u062d\u0629\u061f"
        )
        second = (
            f"\u062a\u0645\u0627\u0645 \u0627\u062d\u062c\u0632\u0644\u064a \u0627\u0644\u0633\u0627\u0639\u0629 "
            f"{local_slot.strftime('%H:%M')} \u0644\u0646\u0641\u0633 \u0627\u0644\u062e\u062f\u0645\u0629 "
            f"\u0648\u0627\u0644\u062f\u0643\u062a\u0648\u0631 \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639."
        )
        checks.extend([f"appointments_before={_appointment_count(db, workspace, patient)}", "branch_scoped_fixture=true"])
        return patient, first, second, checks
    first, second, _legacy_check = base._case_messages(name, db, workspace, patient)
    checks.append(f"appointments_before={_appointment_count(db, workspace, patient)}")
    return patient, first, second, checks
def _branch_name(catalog: dict[str, object], branch_id: object) -> str:
    for row in catalog.get("branches", []):
        if isinstance(row, dict) and str(row.get("id")) == str(branch_id):
            name = str(row.get("name") or branch_id).strip()
            return name.removeprefix("??? ").strip()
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

    # Prefer a service that does not require a laser device, so the scenario
    # isolates doctor comparison rather than testing device-selection semantics.
    services.sort(key=lambda row: bool(row.get("requires_laser_device")))
    for service in services:
        service_id = str(service["id"])
        for branch in branches:
            branch_id = str(branch["id"])
            compatible = [
                doctor for doctor in doctors
                if service_id in {str(item) for item in (doctor.get("service_ids") or [])}
                and branch_id in {str(item) for item in (doctor.get("branch_ids") or [])}
                and branch_id in {str(item) for item in (doctor.get("scheduled_branch_ids") or [])}
            ]
            usable: list[dict[str, object]] = []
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
            for doctor in compatible:
                doctor_id = str(doctor["id"])
                found = False
                for offset in range(1, 15):
                    result = adapter.get_availability(
                        AvailabilityRequest(
                            branch_id=branch_id,
                            service_id=service_id,
                            booking_date=today + timedelta(days=offset),
                            doctor_id=doctor_id,
                            device_key=device_key,
                        )
                    )
                    if result.slots:
                        found = True
                        break
                if found:
                    usable.append(doctor)
                if len(usable) == 2:
                    return service, usable[0], usable[1], str(branch.get("name") or branch_id)
    raise RuntimeError("No service/branch pair has two compatible doctors with near-term availability")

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
    service_name = str(service.get("name") or "Ø§Ù„Ø®Ø¯Ù…Ø©")
    doctor_name = str(doctor.get("name") or "Ø§Ù„Ø¯ÙƒØªÙˆØ±")
    date_text = day.isoformat()
    local_tz = ZoneInfo(available.timezone)
    local_slot = available.slots[0].start_at.astimezone(local_tz)
    checks = [f"appointments_before={before}"]
    if name == "time_constraint_replacement_new":
        return (
            patient,
            f"ÙˆØ±ÙŠÙ†ÙŠ Ù…ÙˆØ§Ø¹ÙŠØ¯ {service_name} ÙŠÙˆÙ… {date_text} Ø¨Ø¹Ø¯ Ø§Ù„Ø³Ø§Ø¹Ø© 7 Ø¨Ø§Ù„Ù„ÙŠÙ„",
            "Ø·Ø¨ ØºÙŠØ±Ù‡Ø§: Ø¹Ø§ÙŠØ² Ø§Ù„Ù„ÙŠ Ù‚Ø¨Ù„ Ø§Ù„Ø³Ø§Ø¹Ø© 4 Ø§Ù„Ø¹ØµØ± Ø¨Ø¯Ù„ ÙƒØ¯Ù‡",
            checks,
        )
    if name == "time_constraint_replacement_with_branch_new":
        return (
            patient,
            f"ÙˆØ±ÙŠÙ†ÙŠ Ù…ÙˆØ§Ø¹ÙŠØ¯ {service_name} ÙŠÙˆÙ… {date_text} Ø¨Ø¹Ø¯ Ø§Ù„Ø³Ø§Ø¹Ø© 7 Ø¨Ø§Ù„Ù„ÙŠÙ„ ÙÙŠ ÙØ±Ø¹ {branch_name}",
            "Ø·Ø¨ ØºÙŠØ±Ù‡Ø§: Ø¹Ø§ÙŠØ² Ø§Ù„Ù„ÙŠ Ù‚Ø¨Ù„ Ø§Ù„Ø³Ø§Ø¹Ø© 4 Ø§Ù„Ø¹ØµØ± ÙÙŠ Ù†ÙØ³ Ø§Ù„ÙØ±Ø¹",
            checks,
        )
    if name == "nearest_read_only_new":
        return (
            patient,
            f"Ù‡Ù„ {service_name} Ù…Ø¹ {doctor_name} ÙŠÙˆÙ… {date_text} Ø§Ù„Ø³Ø§Ø¹Ø© 14:07 Ù…ØªØ§Ø­ØŸ Ø£Ù†Ø§ Ø¨Ø³ Ø¨Ø³Ø£Ù„ \u0641\u064a \u0641\u0631\u0639 {branch_name}",
            "Ù„Ùˆ Ù…Ø´ Ù…ØªØ§Ø­ ÙˆØ±ÙŠÙ†ÙŠ Ø£Ù‚Ø±Ø¨ ÙˆÙ‚Øª Ù„Ù„Ø³Ø§Ø¹Ø© Ø¯ÙŠ Ø¨Ø³ØŒ Ù…Ù† ØºÙŠØ± Ø­Ø¬Ø² \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639",
            checks,
        )
    if name == "doctor_pair_comparison_new":
        service_row, doctor_a, doctor_b, pair_branch_name = _doctor_pair_context(db, workspace)
        return (
            patient,
            f"Ø¨Ø§Ù„Ù†Ø³Ø¨Ø© Ù„Ù€{service_row.get('name') or service_name}ØŒ Ù…ÙŠÙ† Ù…ØªØ§Ø­ Ø£Ù‚Ø±Ø¨: {doctor_a.get('name')} ÙˆÙ„Ø§ {doctor_b.get('name')}ØŸ \u0641\u064a \u0641\u0631\u0639 {pair_branch_name}",
            "Ù‚ÙˆÙ„ÙŠ Ø§Ù„Ø£Ù‚Ø±Ø¨ ÙÙŠÙ‡Ù… Ø¨Ø³ØŒ Ø£Ù†Ø§ Ù…Ø´ Ø¨Ø­Ø¬Ø² Ø¯Ù„ÙˆÙ‚ØªÙŠ \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639",
            checks,
        )
    if name == "package_hypothetical_new":
        selected = base._package_patient(db, workspace)
        if selected is None:
            raise RuntimeError("No usable package patient")
        patient, package = selected
        service_row = db.scalar(select(Service).where(Service.id == package.service_id))
        package_service_name = service_row.name if service_row is not None else "Ø§Ù„Ø®Ø¯Ù…Ø©"
        before = _appointment_count(db, workspace, patient)
        return (
            patient,
            f"Ù„Ùˆ Ù…Ø­ØªØ§Ø¬ Ø¬Ù„Ø³Ø© {package_service_name}ØŒ Ø£Ø³ØªØ®Ø¯Ù… Ù…Ù† Ø§Ù„Ø¨Ø§ÙƒÙŠØ¯Ø¬ ÙˆÙ„Ø§ Ø£Ø¯ÙØ¹ Ø¬Ù„Ø³Ø© Ù…Ù†ÙØµÙ„Ø©ØŸ Ø£Ù†Ø§ Ø¨Ø³ Ø¨Ù‚Ø§Ø±Ù†",
            "Ù‚ÙˆÙ„ÙŠ Ø§Ù„Ù…ØªØ¨Ù‚ÙŠ Ø¹Ù†Ø¯ÙŠ ÙˆØ§Ù„ÙØ±Ù‚ Ù„Ùˆ Ù…ØªØ§Ø­ØŒ ÙˆÙ…ØªØ­Ø¬Ø²Ø´ Ø£ÙŠ Ø­Ø§Ø¬Ø©",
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
            f"Ù„Ùˆ Ø­Ø¨ÙŠØª Ø£ØºÙŠØ± Ù…Ø¹Ø§Ø¯ {existing_service_name} Ø¨ØªØ§Ø¹ÙŠ Ù„ÙŠÙˆÙ… {target_day.isoformat()}ØŒ Ø¥ÙŠÙ‡ Ø§Ù„Ù…ØªØ§Ø­ØŸ Ù…ØªØºÙŠØ±Ø´ Ø­Ø§Ø¬Ø© Ø¯Ù„ÙˆÙ‚ØªÙŠ",
            "ØªÙ…Ø§Ù… Ø£Ù†Ø§ Ø¨Ø³ Ø¨Ø´ÙˆÙ Ø§Ù„Ø§Ø®ØªÙŠØ§Ø±Ø§ØªØŒ Ø³ÙŠØ¨ Ù…Ø¹Ø§Ø¯ÙŠ Ø²ÙŠ Ù…Ø§ Ù‡Ùˆ",
            [f"original_appointment_id={row.id}", f"original_status_before={row.status}"],
        )
    if name == "read_then_explicit_book_new":
        return (
            patient,
            f"Ø¥ÙŠÙ‡ Ø§Ù„Ù…ØªØ§Ø­ Ù„Ù€{service_name} Ù…Ø¹ {doctor_name} ÙŠÙˆÙ… {date_text}ØŸ \u0641\u064a \u0641\u0631\u0639 {branch_name}",
            f"ØªÙ…Ø§Ù…ØŒ Ø§Ø­Ø¬Ø²Ù„ÙŠ Ø§Ù„Ø³Ø§Ø¹Ø© {local_slot.strftime('%H:%M')} \u0641\u064a \u0646\u0641\u0633 \u0627\u0644\u0641\u0631\u0639",
            checks,
        )
    raise KeyError(name)


def _execute(engine, slug: str, name: str) -> ReviewResult:
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    result = ReviewResult(name=name)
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
        first_response, second_response = _run_messages(
            db, workspace, patient, first, second, turns=result.turns
        )
        if name == "read_then_explicit_book_new":
            first_outbound = (
                db.get(Message, first_response.outbound_message_id)
                if first_response.outbound_message_id is not None
                else None
            )
            metadata = dict(first_outbound.metadata_json or {}) if first_outbound else {}
            reference_context = metadata.get("v2_availability_reference_context")
            option_count = (
                len(reference_context.get("availability_reference_options", []))
                if isinstance(reference_context, dict)
                and isinstance(reference_context.get("availability_reference_options"), list)
                else 0
            )
            result.db_checks.append(f"first_turn_availability_reference_option_count={option_count}")
            if option_count < 1:
                raise RuntimeError("Availability read did not persist any selectable verified option references")
        after = _appointment_count(db, workspace, patient)
        result.db_checks = [*checks, f"appointments_after={after}", f"appointment_delta={after - before}"]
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

