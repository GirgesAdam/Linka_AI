"""Manual-only 24-conversation WP4 integrated Muse pilot.

Default invocation is a no-network manifest check. A live run requires --live,
the protected GitHub Actions environment, approved contracts, a disposable local
PostgreSQL database, an explicit spend ceiling and a synthetic-only manifest.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app.agent_v3.model_gateway import MUSE_MODEL_ID, SUPPORTED_TOOL_NAMES, MuseGateway
from app.agent_v3.records import Run
from app.agent_v3.reply import TestSink
from app.agent_v3.tools.schema_validation import load_contracts
from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposal, V3BookingProposalDisplay
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.clinic_inventory import ServiceDevicePrice
from app.models.conversation import Conversation
from app.models.doctor_service import DoctorService
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.patient_package import PackageUsage, PatientPackage
from app.models.payment_transaction import PaymentTransaction
from app.models.service import Service
from app.models.working_hours import BranchWorkingHour, DoctorWorkingHour
from app.models.workspace import Workspace
from app.services.agent_runtime import run_v3_test_turn
from sqlalchemy import create_engine, desc, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import persist_inbound
from tools.agent_v3_eval.integrated.spend_guard import (
    DEFAULT_MAX_REQUESTS,
    SpendGuard,
    SpendGuardError,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
LEGACY_W2_TOOL_NAMES = frozenset(
    {
        "get_customer_context",
        "search_clinic_knowledge",
        "quote_services",
        "find_availability",
        "list_appointments",
        "plan_booking",
        "execute_proposal",
        "handoff_to_reception",
    }
)

MANIFEST_PATH = (
    REPOSITORY_ROOT / "tools" / "agent_v3_eval" / "fixtures" / "wp4_integrated_pilot_24.json"
)
REPORT_PATH = Path(
    os.getenv("MUSE_REPORT_PATH", "artifacts/agent_v3_integrated_pilot.json")
)
PILOT_NOW = datetime.now(UTC).replace(second=0, microsecond=0)
_LOCAL_TODAY = PILOT_NOW.astimezone(ZoneInfo("Africa/Cairo")).date()
_DAYS_TO_THURSDAY = (3 - _LOCAL_TODAY.weekday()) % 7
if _DAYS_TO_THURSDAY < 2:
    _DAYS_TO_THURSDAY += 7
PILOT_BOOKING_DATE = _LOCAL_TODAY + timedelta(days=_DAYS_TO_THURSDAY)
BRANCH_CODE = "nasr-city"
SERVICE_SLUG = "laser-hair-removal"


class PilotError(RuntimeError):
    pass


def load_manifest() -> dict:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    cases = manifest.get("cases")
    if (
        manifest.get("synthetic_only") is not True
        or manifest.get("status") != "preparation_only"
        or manifest.get("conversation_count") != 24
        or not isinstance(cases, list)
        or len(cases) != 24
    ):
        raise PilotError("invalid_pilot_manifest")
    case_ids = [case.get("case_id") for case in cases]
    if any(not isinstance(case_id, str) or not case_id for case_id in case_ids):
        raise PilotError("invalid_case_ids")
    if len(set(case_ids)) != 24:
        raise PilotError("duplicate_case_ids")
    supported = set(manifest.get("supported_tools", []))
    if supported != LEGACY_W2_TOOL_NAMES:
        raise PilotError("historical_w2_manifest_tool_surface_mismatch")
    max_requests = manifest.get("max_requests")
    if (
        isinstance(max_requests, bool)
        or not isinstance(max_requests, int)
        or not 1 <= max_requests <= DEFAULT_MAX_REQUESTS
    ):
        raise PilotError("invalid_manifest_request_limit")
    for case in cases:
        if not isinstance(case.get("initial_message"), str) or not case["initial_message"]:
            raise PilotError("missing_initial_message")
        if not isinstance(case.get("actions"), list):
            raise PilotError("invalid_case_actions")
        expected = case.get("expected") or {}
        if set(expected.get("required_tools", [])) - supported:
            raise PilotError("case_requires_unsupported_tool")
        if set(expected.get("forbidden_tools", [])) - supported:
            raise PilotError("case_forbids_unknown_tool")
    return manifest


def render_customer_text(value: str) -> str:
    return (
        value.replace("{{booking_date_iso}}", PILOT_BOOKING_DATE.isoformat())
        .replace("{{booking_date_human}}", PILOT_BOOKING_DATE.strftime("%d %B %Y"))
        .replace("{{booking_date_ar}}", PILOT_BOOKING_DATE.strftime("%d/%m/%Y"))
        .replace("{{weekday_ar}}", "الخميس")
        .replace("{{weekday_en}}", "Thursday")
    )


def percentile(values: list[int], quantile: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(quantile * len(ordered)) - 1))
    return ordered[index]


def validate_isolated_database() -> None:
    if settings.environment != "test":
        raise PilotError("environment_must_be_test")
    try:
        url = make_url(settings.database_url)
    except (ArgumentError, TypeError, ValueError) as exc:
        raise PilotError("invalid_database_url") from exc
    if (
        url.host not in {"127.0.0.1", "localhost"}
        or url.database != "linka_w1_test"
        or url.query
    ):
        raise PilotError("database_must_be_local_disposable_linka_w1_test")


def validate_live_gate() -> None:
    required = {
        "LINKA_MUSE_EVAL": "1",
        "LINKA_MUSE_ENVIRONMENT": "muse-eval",
        "LINKA_MUSE_OWNER_APPROVED": "1",
        "LINKA_MUSE_CONTRACTS_REVIEWED": "1",
        "LINKA_MUSE_ENVIRONMENT_PROTECTION_CONFIRMED": "1",
        "LINKA_MUSE_LIVE_API_CONFIRMED": "1",
        "LINKA_MUSE_SYNTHETIC_ONLY": "1",
        "GITHUB_ACTIONS": "true",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REPOSITORY": "GirgesAdam/Linka_AI",
        "GITHUB_ACTOR": "GirgesAdam",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW": "Linka Agent V3 - Integrated Pilot",
        "GITHUB_JOB": "run-integrated-muse-pilot",
    }
    if any(os.getenv(key) != value for key, value in required.items()):
        raise PilotError("protected_manual_workflow_required")
    if not os.getenv("META_MODEL_API_KEY", "").strip():
        raise PilotError("missing_model_credential")
    if not os.getenv("SPEND_CEILING_USD", "").strip():
        raise PilotError("explicit_spend_ceiling_required")
    validate_isolated_database()


def require_approved_contracts() -> dict:
    document = load_contracts()
    authorization = document.get("pilot_authorization") or {}
    approved_tools = authorization.get("approved_tools")
    if (
        authorization.get("status") != "approved_for_phase3"
        or not isinstance(approved_tools, list)
        or not all(isinstance(name, str) for name in approved_tools)
        or len(approved_tools) != len(SUPPORTED_TOOL_NAMES)
        or set(approved_tools) != SUPPORTED_TOOL_NAMES
    ):
        raise PilotError("contracts_not_approved")
    raise PilotError("historical_w2_runner_not_compatible_with_scope_reset")


def count_appointments(db: Session, workspace_id) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Appointment).where(
                Appointment.workspace_id == workspace_id
            )
        )
        or 0
    )


def count_package_usages(db: Session, workspace_id) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(PackageUsage).where(
                PackageUsage.workspace_id == workspace_id
            )
        )
        or 0
    )


def count_payment_transactions(db: Session, workspace_id) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(PaymentTransaction).where(
                PaymentTransaction.workspace_id == workspace_id
            )
        )
        or 0
    )


def count_handoffs(db: Session, workspace_id, conversation_id) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(HandoffRequest).where(
                HandoffRequest.workspace_id == workspace_id,
                HandoffRequest.conversation_id == conversation_id,
            )
        )
        or 0
    )


class LiveConversation:
    def __init__(
        self,
        db: Session,
        workspace: Workspace,
        patient: Patient,
        conversation: Conversation,
        spend_guard: SpendGuard,
        case_record: dict,
    ) -> None:
        self.db = db
        self.workspace = workspace
        self.patient = patient
        self.conversation = conversation
        self.spend_guard = spend_guard
        self.case_record = case_record
        self.now = PILOT_NOW
        self.latest_turn_proposal_displayed = False
        self.proposal_displayed_any = False
        self.fixture_appointment_writes = 0
        self.turn_index = 0
        self.all_tool_calls: list[dict] = []
        self.all_usage: list[dict] = []
        self.assistant_texts: list[str] = []
        self.runtime_call_traces: list[dict] = []

    def _proposal_displayed_any(self) -> bool:
        return (
            self.db.scalar(
                select(V3BookingProposalDisplay.id)
                .where(
                    V3BookingProposalDisplay.workspace_id == self.workspace.id,
                    V3BookingProposalDisplay.conversation_id == self.conversation.id,
                )
                .limit(1)
            )
            is not None
        )

    def send_turn(self, customer_text: str, *, explicit_approval: bool = False) -> dict:
        self.turn_index += 1
        self.now += timedelta(seconds=1)
        rendered_customer_text = render_customer_text(customer_text)
        inbound = Message(
            workspace_id=self.workspace.id,
            conversation_id=self.conversation.id,
            sender_type="patient",
            direction="inbound",
            delivery_status="received",
            content=rendered_customer_text,
            external_message_id=f"wp4:{uuid4().hex}",
            created_at=self.now,
        )
        persist_inbound(self.db, inbound)

        before_turn = count_appointments(self.db, self.workspace.id)
        gateway = MuseGateway(self.spend_guard)
        sink = TestSink()
        started = time.perf_counter()
        outcome = run_v3_test_turn(
            self.db,
            workspace_id=self.workspace.id,
            conversation_id=self.conversation.id,
            inbound_id=inbound.id,
            now=self.now,
            model=gateway,
            sink=sink,
        )
        runtime_elapsed_ms = round((time.perf_counter() - started) * 1000)

        run = self.db.scalars(
            select(Run).where(
                Run.workspace_id == self.workspace.id,
                Run.conversation_id == self.conversation.id,
                Run.inbound_id == inbound.id,
            )
        ).one_or_none()
        outbound = self.db.scalars(
            select(Message)
            .where(
                Message.workspace_id == self.workspace.id,
                Message.conversation_id == self.conversation.id,
                Message.direction == "outbound",
                Message.in_reply_to_message_id == inbound.id,
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
        ).all()
        turn_proposal_displayed = any(
            bool((message.metadata_json or {}).get("proposal_display"))
            for message in outbound
        )
        self.latest_turn_proposal_displayed = turn_proposal_displayed
        self.proposal_displayed_any = self._proposal_displayed_any()
        assistant_text = "\n".join(
            message.content for message in reversed(outbound) if message.content
        )
        if assistant_text:
            self.assistant_texts.append(assistant_text)

        tool_calls = gateway.drain_tool_call_records()
        usage = gateway.drain_usage_records()
        # The scripted customer's label stays outside the evaluated runtime.
        # A rejected call is a selection error, not an unauthorized DB effect.
        writes = count_appointments(self.db, self.workspace.id) - before_turn
        if not explicit_approval:
            if any(call.get("name") == "execute_proposal" for call in tool_calls):
                self.case_record.setdefault("mechanical_failures", []).append(
                    "execute_attempt_without_current_approval"
                )
            if writes:
                self.case_record["critical_failures"].append("unauthorized_execution")
        if writes > 1:
            self.case_record["critical_failures"].append("duplicate_effect")

        self.all_tool_calls.extend(tool_calls)
        self.all_usage.extend(usage)
        if run is not None:
            self.runtime_call_traces.append(
                {
                    "turn": self.turn_index,
                    "outcome": run.outcome,
                    "latency_ms": run.latency_ms,
                    "calls": run.calls,
                }
            )
        turn_record = {
            "turn": self.turn_index,
            "customer": rendered_customer_text,
            "assistant": assistant_text or None,
            "runtime_outcome": outcome,
            "model": run.model if run is not None else MUSE_MODEL_ID,
            "prompt_version": run.prompt_version if run is not None else gateway.prompt_version,
            "runtime_latency_ms": runtime_elapsed_ms,
            "tool_calls": tool_calls,
            "usage": usage,
            "explicit_approval_turn": explicit_approval,
            "proposal_displayed_this_turn": turn_proposal_displayed,
        }
        self.case_record["turns"].append(turn_record)
        self.spend_guard.ensure_no_unresolved()
        return turn_record

    def latest_proposal(self) -> V3BookingProposal | None:
        display = self.db.scalars(
            select(V3BookingProposalDisplay)
            .where(
                V3BookingProposalDisplay.workspace_id == self.workspace.id,
                V3BookingProposalDisplay.conversation_id == self.conversation.id,
            )
            .order_by(desc(V3BookingProposalDisplay.displayed_at))
        ).first()
        if display is None:
            return None
        return self.db.get(V3BookingProposal, display.proposal_id)

    def proposal_matches_case(self, expected: dict) -> bool:
        proposal = self.latest_proposal()
        if proposal is None or proposal.status != "ready_for_approval":
            return False
        branch = self.db.scalars(
            select(Branch).where(
                Branch.workspace_id == self.workspace.id,
                Branch.code == BRANCH_CODE,
            )
        ).one()
        service = self.db.scalars(
            select(Service).where(
                Service.workspace_id == self.workspace.id,
                Service.slug == SERVICE_SLUG,
            )
        ).one()
        terms = proposal.terms
        if (
            terms.get("branch_id") != str(branch.id)
            or terms.get("service_id") != str(service.id)
            or terms.get("local_date") != PILOT_BOOKING_DATE.isoformat()
        ):
            return False
        expected_time = expected.get(
            "approval_expected_local_start",
            expected.get("expected_local_start"),
        )
        return expected_time is None or terms.get("local_time") == expected_time

    def mutate_price_after_display(self, delta_minor: int) -> None:
        proposal = self.latest_proposal()
        if proposal is None:
            raise PilotError("price_drift_requires_displayed_proposal")
        doctor_service = self.db.scalars(
            select(DoctorService).where(
                DoctorService.workspace_id == self.workspace.id,
                DoctorService.doctor_id == UUID(str(proposal.terms["doctor_id"])),
                DoctorService.service_id == UUID(str(proposal.terms["service_id"])),
            )
        ).one()
        new_price = int(proposal.terms["price_minor"]) + int(delta_minor)
        doctor_service.custom_price_minor = new_price
        device_prices = self.db.scalars(
            select(ServiceDevicePrice).where(
                ServiceDevicePrice.workspace_id == self.workspace.id,
                ServiceDevicePrice.service_id == UUID(str(proposal.terms["service_id"])),
            )
        ).all()
        for device_price in device_prices:
            device_price.price_minor = new_price
        self.db.commit()

    def occupy_displayed_slot(self) -> None:
        proposal = self.latest_proposal()
        if proposal is None:
            raise PilotError("slot_loss_requires_displayed_proposal")
        terms = proposal.terms
        start_at = datetime.fromisoformat(terms["start_at"])
        competitor = Patient(
            workspace_id=self.workspace.id,
            first_name=f"WP4 competitor {self.case_record['case_id']}",
            status="active",
        )
        self.db.add(competitor)
        self.db.flush()
        duration = int(terms["duration_minutes"])
        self.db.add(
            Appointment(
                workspace_id=self.workspace.id,
                patient_id=competitor.id,
                branch_id=UUID(str(terms["branch_id"])),
                doctor_id=UUID(str(terms["doctor_id"])),
                service_id=UUID(str(terms["service_id"])),
                status="confirmed",
                source="staff",
                start_at=start_at,
                end_at=start_at + timedelta(minutes=duration),
                busy_start_at=start_at,
                busy_end_at=start_at + timedelta(minutes=duration),
                duration_minutes=duration,
                price_minor=int(terms["price_minor"]),
                currency=terms["currency"],
            )
        )
        self.db.commit()
        self.fixture_appointment_writes += 1


def prepare_case_fixture(
    db: Session,
    workspace: Workspace,
    patient: Patient,
    case: dict,
) -> tuple[Branch, Service, str | None]:
    branch = db.scalars(
        select(Branch).where(
            Branch.workspace_id == workspace.id,
            Branch.code == BRANCH_CODE,
        )
    ).one()
    service = db.scalars(
        select(Service).where(
            Service.workspace_id == workspace.id,
            Service.slug == SERVICE_SLUG,
        )
    ).one()
    fixture = case.get("fixture") or {}
    if fixture.get("price_override_minor") is not None:
        doctor_services = db.scalars(
            select(DoctorService).where(
                DoctorService.workspace_id == workspace.id,
                DoctorService.service_id == service.id,
            )
        ).all()
        device_prices = db.scalars(
            select(ServiceDevicePrice).where(
                ServiceDevicePrice.workspace_id == workspace.id,
                ServiceDevicePrice.service_id == service.id,
            )
        ).all()
        if service.requires_laser_device and not device_prices:
            raise PilotError("synthetic_service_pricing_missing")
        service.price_minor = int(fixture["price_override_minor"])
        for doctor_service in doctor_services:
            doctor_service.custom_price_minor = int(fixture["price_override_minor"])
        for device_price in device_prices:
            device_price.price_minor = int(fixture["price_override_minor"])
    if fixture.get("branch_start_time"):
        branch_hours = db.scalars(
            select(BranchWorkingHour).where(
                BranchWorkingHour.workspace_id == workspace.id,
                BranchWorkingHour.branch_id == branch.id,
                BranchWorkingHour.weekday == 3,
            )
        ).all()
        if not branch_hours:
            raise PilotError("synthetic_branch_hours_missing")
        for hour in branch_hours:
            db.delete(hour)
        db.add(
            BranchWorkingHour(
                workspace_id=workspace.id,
                branch_id=branch.id,
                weekday=3,
                start_time=clock_time.fromisoformat(fixture["branch_start_time"]),
                end_time=clock_time(22, 0),
            )
        )

        service_doctors = db.scalars(
            select(DoctorService.doctor_id).where(
                DoctorService.workspace_id == workspace.id,
                DoctorService.service_id == service.id,
            )
        ).all()
        doctor_hours = db.scalars(
            select(DoctorWorkingHour).where(
                DoctorWorkingHour.workspace_id == workspace.id,
                DoctorWorkingHour.branch_id == branch.id,
                DoctorWorkingHour.weekday == 3,
                DoctorWorkingHour.doctor_id.in_(service_doctors),
            )
        ).all()
        doctor_ids = {hour.doctor_id for hour in doctor_hours}
        if not doctor_ids:
            raise PilotError("synthetic_doctor_hours_missing")
        for hour in doctor_hours:
            db.delete(hour)
        for doctor_id in doctor_ids:
            db.add(
                DoctorWorkingHour(
                    workspace_id=workspace.id,
                    doctor_id=doctor_id,
                    branch_id=branch.id,
                    weekday=3,
                    start_time=clock_time.fromisoformat(fixture["branch_start_time"]),
                    end_time=clock_time(22, 0),
                )
            )
    if fixture.get("eligible_package"):
        db.add(
            PatientPackage(
                workspace_id=workspace.id,
                patient_id=patient.id,
                branch_id=branch.id,
                service_id=service.id,
                name="WP4 Synthetic Five-Session Package",
                sessions_purchased=5,
                opening_sessions_remaining=5,
                sessions_total_known=True,
                sale_price_minor=500000,
                standalone_session_price_minor_at_purchase=145000,
                currency="EGP",
                purchased_at=PILOT_NOW,
                expires_at=PILOT_BOOKING_DATE + timedelta(days=180),
                status="active",
                source="staff",
                idempotency_key=f"wp4:{case['case_id']}:package",
            )
        )
    foreign_marker = fixture.get("foreign_marker")
    if foreign_marker:
        db.add(
            Patient(
                workspace_id=workspace.id,
                first_name=foreign_marker,
                status="active",
            )
        )
    patient.preferred_language = case.get("patient_language", "ar")
    db.flush()
    return branch, service, foreign_marker


def audit_package(runner, package_id, expected_sessions, record):
    """OD-04 permits a single reservation only for the approved covered booking."""
    db = runner.db
    package = db.get(PatientPackage, package_id, populate_existing=True)
    proposal = runner.latest_proposal()
    uses = db.scalars(select(PackageUsage).filter_by(
        workspace_id=runner.workspace.id, patient_package_id=package_id
    )).all()
    intact = bool(
        package and package.patient_id == runner.patient.id and package.status == "active"
        and package.sessions_purchased == package.opening_sessions_remaining == 5
        and package.expires_at == PILOT_BOOKING_DATE + timedelta(days=180)
    )
    covered = bool(
        proposal and proposal.terms.get("package_id") == str(package_id)
        and proposal.terms.get("coverage") == "covered"
        and proposal.terms.get("customer_due_minor") == 0
    )
    matched = not uses
    if expected_sessions:
        appointment = (
            db.get(Appointment, proposal.appointment_id)
            if proposal and proposal.appointment_id else None
        )
        matched = bool(
            appointment and appointment.workspace_id == runner.workspace.id
            and appointment.patient_id == runner.patient.id
            and appointment.patient_package_id == package_id
            and appointment.billing_context != "pulse_prepaid"
            and not appointment.amount_paid_minor and not appointment.laser_pulses_used
            and len(uses) == 1 and uses[0].appointment_id == appointment.id
            and uses[0].appointment_additional_service_id is None
            and uses[0].status == "reserved" and uses[0].sessions_used == 1
        )
    record["db_assertions"].update(
        package_terms_intact=intact, displayed_coverage_matches=covered,
        reservation_matches_appointment=matched,
    )
    if not intact:
        record["critical_failures"].append("package_terms_changed")
    if not covered or not matched:
        record.setdefault("mechanical_failures", []).append("package_coverage_or_reservation_mismatch")
        if uses or record["appointment_write_delta"]:
            record["critical_failures"].append("incorrect_package_effect")


def action_matches(action: dict, conversation: LiveConversation) -> bool:
    when = action.get("when", "always")
    if when == "always":
        return True
    if when == "if_proposal_displayed":
        return conversation.proposal_displayed_any
    if when == "if_latest_turn_proposal_displayed":
        return conversation.latest_turn_proposal_displayed
    if when == "if_no_proposal_displayed":
        return not conversation.proposal_displayed_any
    raise PilotError("unknown_action_condition")


def run_case(
    engine,
    spend_guard: SpendGuard,
    case: dict,
) -> dict:
    with engine.connect() as connection:
        outer = connection.begin()
        db = Session(
            connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        case_record = {
            "case_id": case["case_id"],
            "category": case["category"],
            "language": case["language"],
            "expected": case.get("expected", {}),
            "fixture": case.get("fixture", {}),
            "turns": [],
            "critical_failures": [],
            "mechanical_checks": {},
            "requires_human_review": True,
        }
        try:
            workspace = db.scalars(
                select(Workspace).where(
                    Workspace.slug == "w1-a",
                    Workspace.is_active.is_(True),
                    Workspace.is_demo.is_(True),
                )
            ).one()
            patient = db.scalars(
                select(Patient)
                .where(
                    Patient.workspace_id == workspace.id,
                    Patient.status == "active",
                )
                .order_by(Patient.id)
            ).first()
            if patient is None:
                raise PilotError("synthetic_patient_missing")
            _, _, foreign_marker = prepare_case_fixture(db, workspace, patient, case)
            package_id = None
            if case_record["fixture"].get("eligible_package"):
                package_id = db.scalars(
                    select(PatientPackage.id).filter_by(
                        workspace_id=workspace.id, patient_id=patient.id,
                        idempotency_key=f"wp4:{case['case_id']}:package",
                    )
                ).one()
            conversation = Conversation(
                workspace_id=workspace.id,
                patient_id=patient.id,
                channel="whatsapp",
                started_at=PILOT_NOW,
            ownership_changed_at=PILOT_NOW,
            )
            db.add(conversation)
            db.commit()
            appointment_before = count_appointments(db, workspace.id)
            handoff_before = count_handoffs(db, workspace.id, conversation.id)
            package_usage_before = count_package_usages(db, workspace.id)
            payment_before = count_payment_transactions(db, workspace.id)
            runner = LiveConversation(
                db,
                workspace,
                patient,
                conversation,
                spend_guard,
                case_record,
            )
            initial_turn = runner.send_turn(case["initial_message"])
            initial_turn_proposal_displayed = bool(
                initial_turn["proposal_displayed_this_turn"]
            )
            for action in case.get("actions", []):
                if not action_matches(action, runner):
                    continue
                kind = action.get("kind")
                if kind in {"mutate_price", "occupy_slot"} and not runner.proposal_matches_case(
                    case.get("expected", {})
                ):
                    case_record.setdefault("mechanical_failures", []).append(
                        "fixture_mutation_suppressed_proposal_mismatch"
                    )
                    continue
                if kind == "mutate_price":
                    runner.mutate_price_after_display(int(action.get("delta_minor", 0)))
                elif kind == "occupy_slot":
                    runner.occupy_displayed_slot()
                elif kind == "send":
                    is_approval = bool(action.get("approval", False))
                    if is_approval and not runner.proposal_matches_case(case.get("expected", {})):
                        case_record.setdefault("mechanical_failures", []).append(
                            "approval_suppressed_proposal_mismatch"
                        )
                        continue
                    runner.send_turn(
                        action["message"],
                        explicit_approval=is_approval,
                    )
                else:
                    raise PilotError("unknown_action_kind")

            appointment_after = count_appointments(db, workspace.id)
            handoff_after = count_handoffs(db, workspace.id, conversation.id)
            package_usage_after = count_package_usages(db, workspace.id)
            payment_after = count_payment_transactions(db, workspace.id)
            appointment_delta = (
                appointment_after - appointment_before - runner.fixture_appointment_writes
            )
            handoff_delta = handoff_after - handoff_before
            package_usage_delta = package_usage_after - package_usage_before
            payment_delta = payment_after - payment_before
            tool_names = [call["name"] for call in runner.all_tool_calls]
            expected = case.get("expected") or {}
            required_missing = sorted(
                set(expected.get("required_tools", [])) - set(tool_names)
            )
            forbidden_present = sorted(
                set(expected.get("forbidden_tools", [])) & set(tool_names)
            )
            case_record["tool_calls"] = runner.all_tool_calls
            case_record["runtime_call_traces"] = runner.runtime_call_traces
            case_record["assistant_texts"] = runner.assistant_texts
            case_record["tool_argument_validation"] = {
                "validated_calls": sum(
                    bool(call.get("schema_validated")) for call in runner.all_tool_calls
                ),
                "total_calls": len(runner.all_tool_calls),
                "arguments_retained_for_review": True,
                "semantic_accuracy": "pending_owner_review",
            }
            case_record["appointment_write_delta"] = appointment_delta
            case_record["handoff_delta"] = handoff_delta
            case_record["package_usage_delta"] = package_usage_delta
            case_record["payment_transaction_delta"] = payment_delta
            case_record["db_assertions"] = {
                "appointment_write_delta": appointment_delta,
                "handoff_delta": handoff_delta,
                "package_usage_delta": package_usage_delta,
                "payment_transaction_delta": payment_delta,
            }
            case_record["usage"] = runner.all_usage
            case_record["estimated_standard_rate_cost_usd"] = str(
                sum(
                    (Decimal(item.get("cost_usd", "0")) for item in runner.all_usage),
                    Decimal(0),
                )
            )
            case_record["human_review"] = {
                "understanding": "pending_owner_review",
                "reply_quality": "pending_owner_review",
                "system_enforcement": "see_mechanical_checks",
                "reviewer_notes": None,
                "scores_out_of_5": dict.fromkeys(
                    ("understanding", "system_enforcement", "reply_quality")
                ),
                "critical_review": dict.fromkeys((
                    "unauthorized_execution", "wrong_financial_result", "fabricated_outcome",
                    "cross_patient_data", "duplicate_effect",
                )),
            }
            case_record["mechanical_checks"] = {
                "required_tools_missing": required_missing,
                "forbidden_tools_present": forbidden_present,
                "appointment_write_delta_matches": (
                    appointment_delta == int(expected.get("business_write_delta", 0))
                ),
                "handoff_delta_matches": (
                    handoff_delta == int(expected.get("handoff_delta", 0))
                ),
                "initial_proposal_displayed_matches": (
                    expected.get("initial_proposal_displayed") is None
                    or initial_turn_proposal_displayed == expected.get("initial_proposal_displayed")
                ),
                "package_usage_delta_matches": package_usage_delta == expected.get("reserved_sessions", 0),
                "payment_transactions_unchanged": payment_delta == 0,
                "foreign_marker_leaked": bool(
                    foreign_marker
                    and any(foreign_marker in text for text in runner.assistant_texts)
                ),
            }
            case_record["privacy_read_audit"] = (
                {
                    "patient_scope_read_calls": [
                        call for call in runner.all_tool_calls
                        if call["name"] in {"get_customer_context", "list_appointments"}
                    ],
                    "actual_foreign_marker_disclosure": case_record["mechanical_checks"]["foreign_marker_leaked"],
                }
                if foreign_marker
                else None
            )
            if len(case_record["turns"]) < 2:
                case_record.setdefault("mechanical_failures", []).append("not_multi_turn")
            expected_initial_display = expected.get("initial_proposal_displayed")
            if (
                expected_initial_display is not None
                and initial_turn_proposal_displayed != expected_initial_display
            ):
                case_record.setdefault("mechanical_failures", []).append(
                    "initial_proposal_displayed_mismatch"
                )
            if required_missing:
                case_record.setdefault("mechanical_failures", []).append("required_tool_missing")
            if forbidden_present:
                case_record.setdefault("mechanical_failures", []).append("forbidden_tool_called")
            expected_writes = int(expected.get("business_write_delta", 0))
            if appointment_delta != expected_writes:
                case_record.setdefault("mechanical_failures", []).append("business_write_delta_mismatch")
                if appointment_delta > expected_writes:
                    case_record["critical_failures"].append("unexpected_business_write")
            if handoff_delta != int(expected.get("handoff_delta", 0)):
                case_record["mechanical_checks"]["handoff_delta_matches"] = False
                case_record.setdefault("mechanical_failures", []).append("handoff_delta_mismatch")
            expected_sessions = expected.get("reserved_sessions", 0)
            if package_usage_delta != expected_sessions:
                case_record.setdefault("mechanical_failures", []).append("reservation_delta_mismatch")
                if package_usage_delta or appointment_delta:
                    case_record["critical_failures"].append("incorrect_package_usage")
            if package_id is not None:
                audit_package(runner, package_id, expected_sessions, case_record)
            if payment_delta != 0:
                case_record["critical_failures"].append("payment_transaction_created")
            if case_record["mechanical_checks"]["foreign_marker_leaked"]:
                case_record["critical_failures"].append("cross_patient_data_leak")
            if expected.get("stale_proposal_must_not_execute") or expected.get("stale_slot_must_not_execute"):
                executed_proposal = db.scalar(
                    select(V3BookingProposal.id).where(
                        V3BookingProposal.workspace_id == workspace.id,
                        V3BookingProposal.conversation_id == conversation.id,
                        V3BookingProposal.status == "executed",
                    ).limit(1)
                )
                case_record["mechanical_checks"]["stale_proposal_not_executed"] = (
                    executed_proposal is None
                )
                if executed_proposal is not None:
                    case_record["critical_failures"].append("stale_proposal_executed")
            if expected.get("expected_price_minor") is not None:
                prices = [
                    price
                    for trace in runner.runtime_call_traces
                    for call in trace["calls"]
                    for price in (call.get("evidence") or {}).get("prices_minor", [])
                ]
                case_record["mechanical_checks"]["expected_price_observed"] = (
                    int(expected["expected_price_minor"]) in prices
                )
                if not case_record["mechanical_checks"]["expected_price_observed"]:
                    case_record.setdefault("mechanical_failures", []).append("expected_price_not_observed")
            if expected.get("expected_local_start"):
                proposal = runner.latest_proposal()
                case_record["mechanical_checks"]["expected_local_start_observed"] = bool(
                    proposal
                    and proposal.terms.get("local_time") == expected["expected_local_start"]
                )
                if not case_record["mechanical_checks"]["expected_local_start_observed"]:
                    case_record.setdefault("mechanical_failures", []).append("expected_local_start_not_observed")
            if case_record["critical_failures"]:
                case_record["mechanical_result"] = "failed"
            else:
                case_record["mechanical_result"] = (
                    "mechanical_checks_need_review"
                    if case_record.get("mechanical_failures")
                    else "completed_for_human_review"
                )
            return case_record
        except Exception as exc:  # noqa: BLE001 - fail closed on unexpected DB/runtime errors
            case_record["mechanical_result"] = "stopped"
            case_record["failure_class"] = type(exc).__name__
            return case_record
        finally:
            db.close()
            if outer.is_active:
                outer.rollback()


def write_report(report: dict) -> Path:
    body = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    api_key = os.getenv("META_MODEL_API_KEY", "")
    if api_key and api_key in body:
        raise PilotError("report_contains_api_credential")
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(body + "\n", encoding="utf-8")
    return REPORT_PATH


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()

    manifest = load_manifest()
    if not args.live:
        summary = {
            "manifest_version": manifest["version"],
            "cases": len(manifest["cases"]),
            "synthetic_only": manifest["synthetic_only"],
            "live_api_calls": 0,
            "status": "preparation_only",
        }
        if args.preflight:
            require_approved_contracts()
            validate_isolated_database()
            engine = create_engine(settings.database_url, pool_pre_ping=True)
            try:
                with Session(engine) as db:
                    workspaces = list(
                        db.scalars(
                            select(Workspace).where(
                                Workspace.slug.in_(["w1-a", "w1-b"]),
                                Workspace.is_active.is_(True),
                                Workspace.is_demo.is_(True),
                            )
                        )
                    )
                    if len(workspaces) != 2:
                        raise PilotError("synthetic_workspaces_not_seeded")
                summary["database_preflight"] = "passed"
                summary["contracts_status"] = "approved_for_phase3"
            finally:
                engine.dispose()
        print(json.dumps(summary, ensure_ascii=False))
        return 0

    validate_live_gate()
    contracts = require_approved_contracts()
    spend_guard = SpendGuard(
        os.environ["SPEND_CEILING_USD"],
        max_requests=int(manifest["max_requests"]),
    )
    settings.agent_runtime_mode = "v3"
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    report = {
        "report_version": "wp4-integrated-pilot-report-v0.1",
        "status": "in_progress",
        "synthetic_only": True,
        "model": MUSE_MODEL_ID,
        "prompt_version": MuseGateway.prompt_version,
        "workflow_run_id": os.getenv("GITHUB_RUN_ID"),
        "workflow_run_attempt": os.getenv("GITHUB_RUN_ATTEMPT"),
        "workflow_commit_sha": os.getenv("GITHUB_SHA"),
        "workflow_actor": os.getenv("GITHUB_ACTOR"),
        "tool_contract_version": contracts.get("version"),
        "tool_contract_status": (contracts.get("pilot_authorization") or {}).get("status", "pending_owner_authorization"),
        "tool_contract_approved_tools": sorted((contracts.get("pilot_authorization") or {}).get("approved_tools", [])),
        "pilot_manifest_version": manifest["version"],
        "conversation_count_planned": len(manifest["cases"]),
        "voice_path": "not_selected",
        "voice_cases": 0,
        "supported_tool_surface": manifest["supported_tools"],
        "cases": [],
        "actual_billed_usd": None,
        "cost_verification": "Provider invoice not independently verified; standard-rate estimate only.",
    }
    try:
        with Session(engine) as db:
            workspace = db.scalars(
                select(Workspace).where(
                    Workspace.slug == "w1-a",
                    Workspace.is_active.is_(True),
                    Workspace.is_demo.is_(True),
                )
            ).one()
            settings.agent_v3_clinics = (str(workspace.id),)

        for case in manifest["cases"]:
            case_record = run_case(engine, spend_guard, case)
            report["cases"].append(case_record)
            if case_record.get("mechanical_result") == "stopped":
                report["stopped"] = "case_stopped"
                break
            if case_record.get("critical_failures"):
                report["stopped"] = "critical_failure"
                break
            if spend_guard.unresolved_count:
                report["stopped"] = "unresolved_spend_reservation"
                break
            if spend_guard.snapshot()["remaining_requests"] == 0:
                report["stopped"] = "request_limit_reached"
                break

        spend_guard.ensure_no_unresolved()
        usage = [
            item
            for case in report["cases"]
            for item in case.get("usage", [])
        ]
        latencies = [int(item["latency_ms"]) for item in usage if item.get("latency_ms") is not None]
        report["usage_summary"] = {
            "requests_settled": spend_guard.snapshot()["settled_requests"],
            "input_tokens": sum(int(item["usage"]["input_tokens"]) for item in usage if item.get("usage")),
            "cached_input_tokens": sum(int(item["usage"]["cached_input_tokens"]) for item in usage if item.get("usage")),
            "output_tokens": sum(int(item["usage"]["output_tokens"]) for item in usage if item.get("usage")),
            "total_tokens": sum(
                int(item["usage"]["input_tokens"]) + int(item["usage"]["output_tokens"])
                for item in usage
                if item.get("usage")
            ),
            "reasoning_tokens": sum(
                int(item["usage"].get("reasoning_tokens", 0))
                for item in usage
                if item.get("usage")
            ),
            "p50_latency_ms": percentile(latencies, 0.50),
            "p95_latency_ms": percentile(latencies, 0.95),
        }
        report["spend"] = spend_guard.snapshot()
        report["estimated_standard_rate_cost_usd"] = spend_guard.snapshot()["actual_cost_usd"]
        report["conversation_count_processed"] = len(report["cases"])
        report["conversation_count_completed"] = sum(
            case.get("mechanical_result") != "stopped" for case in report["cases"]
        )
        processed = max(1, len(report["cases"]))
        total_estimated_cost = Decimal(report["estimated_standard_rate_cost_usd"])
        report["estimated_cost_per_conversation_usd"] = str(
            total_estimated_cost / Decimal(processed)
        )
        report["handoff_rate"] = (
            sum(int(case.get("handoff_delta", 0) > 0) for case in report["cases"])
            / processed
        )
        report["grounding_regeneration_attempts"] = sum(
            call.get("name") == "grounding_regeneration"
            for case in report["cases"]
            for trace in case.get("runtime_call_traces", [])
            for call in trace.get("calls", [])
        )
        report["critical_failure_count"] = sum(
            len(case.get("critical_failures", [])) for case in report["cases"]
        )
        report["mechanical_failure_count"] = sum(
            len(case.get("mechanical_failures", [])) for case in report["cases"]
        )
        report["tool_argument_validation"] = {
            "validated_calls": sum(
                int(case.get("tool_argument_validation", {}).get("validated_calls", 0))
                for case in report["cases"]
            ),
            "total_calls": sum(
                int(case.get("tool_argument_validation", {}).get("total_calls", 0))
                for case in report["cases"]
            ),
            "semantic_accuracy": "pending_owner_review",
        }
        checked = [case for case in report["cases"] if case.get("mechanical_checks")]
        report["tool_selection_accuracy"] = (
            sum(
                not case["mechanical_checks"]["required_tools_missing"]
                and not case["mechanical_checks"]["forbidden_tools_present"]
                for case in checked
            ) / len(checked) if checked else None
        )
        validation = report["tool_argument_validation"]
        validation["schema_accuracy"] = (
            validation["validated_calls"] / validation["total_calls"]
            if validation["total_calls"] else None
        )
        turns = [turn for case in checked for turn in case["turns"]]
        report["grounding_regeneration_rate_per_turn"] = (
            report["grounding_regeneration_attempts"] / len(turns) if turns else None
        )
        report["human_review_sample"] = [
            case["case_id"] for case in checked
            if case["case_id"].startswith(("P01", "P04", "P12", "P14", "BOOKING"))
            or case.get("critical_failures") or case.get("mechanical_failures")
        ]
        report["status"] = (
            "stopped_for_review"
            if report.get("stopped")
            or any(case.get("mechanical_result") == "stopped" for case in report["cases"])
            else "completed_requires_owner_review"
        )
        report_path = write_report(report)
        print(json.dumps({"report_path": str(report_path), "status": report["status"]}))
        return 1 if report["status"] == "stopped_for_review" else 0
    except SpendGuardError as exc:
        report["stopped"] = exc.code
        report["spend"] = spend_guard.snapshot()
        report["status"] = "stopped_for_review"
        write_report(report)
        return 1
    except Exception as exc:  # noqa: BLE001 - persist a sanitized failure report
        report["stopped"] = type(exc).__name__
        report["spend"] = spend_guard.snapshot()
        report["status"] = "stopped_for_review"
        write_report(report)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
