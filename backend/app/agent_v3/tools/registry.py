"""Closed dispatch table. No dynamic function or SQL names from model input."""

import hashlib
import json
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.agent_v3.context import ref
from app.agent_v3.tools import find_availability_v3
from app.agent_v3.tools.schema_validation import load_contracts, validate_instance
from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposal, V3BookingProposalDisplay
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.clinic_inventory import ClinicLaserDevice
from app.models.doctor import Doctor
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.patient_package import PatientPackage
from app.models.service import Service
from app.models.staff import Staff
from app.services.appointment_creation import create_appointment_operation
from app.services.appointment_operations import AppointmentOperationError
from app.services.booking import resolve_timezone
from app.services.campaign_attribution import record_direct_campaign_booking_conversion
from app.services.device_resolution import compatible_devices, device_reference
from app.services.handoffs import create_handoff
from app.services.patient_packages import (
    PackageOperationError,
    list_patient_packages,
    validate_package_for_booking,
)

CONTRACTS = {t["name"]: t for t in load_contracts()["tools"]}
READ = {
    "get_customer_context",
    "search_clinic_knowledge",
    "quote_services",
    "find_availability",
    "list_appointments",
}
HANDOFF = "handoff_to_reception"


def envelope(data, outcome="ok", *, error_code=None, error_message=None, summary=None):
    message = summary or ("Verified clinic response" if outcome == "ok" else "The requested operation needs attention.")
    error = (
        {"code": error_code, "message": error_message or message, "retryable": False}
        if error_code
        else None
    )
    return dict(
        outcome=outcome,
        data=data,
        error=error,
        customer_visible=dict(summary=message, facts=[], next_question=None),
    )


def _fingerprint(terms):
    return hashlib.sha256(
        json.dumps(terms, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


class Gate:
    def __init__(self, db, workspace, c, patient, now, inbound=None):
        self.db, self.workspace, self.c, self.patient, self.now = db, workspace, c, patient, now
        self.inbound = inbound
        self.catalog = {}
        for kind, model in (
            ("service", Service),
            ("branch", Branch),
            ("doctor", Doctor),
            ("device", ClinicLaserDevice),
        ):
            self.catalog[kind] = {
                ref(kind, row): row
                for row in db.scalars(
                    select(model).where(model.workspace_id == workspace.id, model.is_active)
                )
            }
        self.names = {
            ref("doctor", doctor): f"{staff.first_name} {staff.last_name}"
            for doctor, staff in db.execute(
                select(Doctor, Staff)
                .join(Staff, Doctor.staff_id == Staff.id)
                .where(
                    Doctor.workspace_id == workspace.id,
                    Staff.workspace_id == workspace.id,
                    Doctor.is_active,
                )
            )
        }
        self.appointments = {
            ref("appointment", a): a
            for a in db.scalars(
                select(Appointment)
                .where(
                    Appointment.workspace_id == workspace.id, Appointment.patient_id == patient.id
                )
                .order_by(Appointment.start_at)
            )
        }
        self.ids = {
            kind: {o.id: key for key, o in rows.items()} for kind, rows in self.catalog.items()
        }
        self.packages = {
            ref("package", package): package
            for package in db.scalars(
                select(PatientPackage).where(
                    PatientPackage.workspace_id == workspace.id,
                    PatientPackage.patient_id == patient.id,
                )
            )
        }

    def resolve(self, kind, key):
        return self.catalog[kind][key] if key is not None else None

    def execute(self, call):
        name, args = call.name, call.arguments
        contract = CONTRACTS[name]
        supported_plans = {"plan_booking"}
        supported_writes = {"execute_proposal"}
        if name not in READ and name != HANDOFF and name not in supported_plans | supported_writes:
            rejected = envelope(None, "not_supported", error_code="tool_not_supported")
            validate_instance(rejected, contract["result_schema"])
            return rejected
        validate_instance(args, contract["input_schema"])
        tier = (
            "safety_handoff" if name == HANDOFF
            else "plan" if name in supported_plans
            else "write_high" if name in supported_writes
            else "read"
        )
        if (
            contract["risk_tier"] != tier
            or not contract["capability_ids"]
            or not contract["business_logic_refs"]
        ):
            raise ValueError("invalid registration")
        result = getattr(self, name)(**args)
        validate_instance(result, contract["result_schema"])
        return result

    def search_clinic_knowledge(self, query, topic, limit):
        matches = []
        for kind, rows in self.catalog.items():
            if topic not in (None, "general", kind + "s"):
                continue
            for key, row in rows.items():
                name = self.names[key] if kind == "doctor" else row.name
                if query.casefold() in name.casefold():
                    matches.append(dict(ref=key, kind=kind, name=name, summary=name))
        return envelope(
            dict(items=sorted(matches, key=lambda m: (len(m["name"]), m["name"]))[:limit])
        )

    def quote_services(self, branch_ref, items):
        branch = self.resolve("branch", branch_ref)
        quotes = []
        for item in items:
            service = self.resolve("service", item["service_ref"])
            device = self.resolve("device", item["device_ref"])
            self.resolve("doctor", item["doctor_ref"])
            prices = [(None, service)]
            if service.requires_laser_device:
                if not branch:
                    return envelope(None, "needs_clarification")
                prices = [
                    (ref("device", d), p)
                    for d, p in compatible_devices(self.db, service, branch)
                    if device is None or device == d
                ]
            elif device:
                raise ValueError("unexpected device")
            if not prices:
                return envelope(None, "not_available")
            for key, price in prices:
                quotes.append(
                    dict(
                        service_ref=item["service_ref"],
                        service_name=service.name,
                        device_ref=key,
                        doctor_ref=item["doctor_ref"],
                        price_minor=price.price_minor,
                        currency=price.currency,
                        package_coverage="unknown",
                        eligible_package_refs=[],
                    )
                )
        return envelope(dict(quotes=quotes, quoted_at=self.now.isoformat()))

    def find_availability(self, **args):
        objects = {k: self.resolve(k, args[k + "_ref"]) for k in self.catalog}
        return find_availability_v3(
            self.db,
            self.workspace,
            **args,
            now=self.now,
            service_id=objects["service"].id,
            branch_id=getattr(objects["branch"], "id", None),
            doctor_id=getattr(objects["doctor"], "id", None),
            laser_device_key=getattr(objects["device"], "device_key", None),
            device_key_by_ref={k: d.device_key for k, d in self.catalog["device"].items()},
            branch_ref_by_id=self.ids["branch"],
            service_ref_by_id=self.ids["service"],
            doctor_ref_by_id=self.ids["doctor"],
        )

    def list_appointments(self, scope, status=None, from_date=None, to_date=None, max_results=5):
        rows = []
        for key, a in self.appointments.items():
            if status and status != a.status:
                continue
            if scope == "upcoming" and (
                a.start_at < self.now or a.status not in ("pending", "confirmed")
            ):
                continue
            if scope == "past" and a.start_at >= self.now:
                continue
            branch = self.catalog["branch"][self.ids["branch"][a.branch_id]]
            zone = resolve_timezone(self.workspace, branch)
            local = a.start_at.astimezone(zone)
            day = local.date().isoformat()
            if scope == "today" and local.date() != self.now.astimezone(zone).date():
                continue
            if (from_date and day < from_date) or (to_date and day > to_date):
                continue
            rows.append(
                dict(
                    appointment_ref=key,
                    service_name=self.catalog["service"][self.ids["service"][a.service_id]].name,
                    doctor_name=self.names.get(self.ids["doctor"].get(a.doctor_id)),
                    branch_name=branch.name,
                    local_date=day,
                    local_start=local.strftime("%H:%M"),
                    status=a.status,
                    allowed_actions=[],
                )
            )
        if scope == "past":
            rows.reverse()
        return envelope(dict(appointments=rows[:max_results], timezone=self.workspace.timezone))

    def get_customer_context(self):
        packages = list_patient_packages(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=self.patient.id,
            on_date=self.now.astimezone(ZoneInfo(self.workspace.timezone)).date(),
        )
        requests = self.db.scalars(
            select(HandoffRequest)
            .where(
                HandoffRequest.workspace_id == self.workspace.id,
                HandoffRequest.patient_id == self.patient.id,
                HandoffRequest.status.in_(("pending", "claimed")),
            )
            .limit(5)
        )
        return envelope(
            dict(
                display_name=self.patient.first_name,
                preferred_language=self.patient.preferred_language,
                upcoming_appointments=self.list_appointments("upcoming")["data"]["appointments"],
                packages=[
                    dict(
                        package_ref=ref("package", p),
                        name=p.name,
                        service_name=self.catalog["service"][
                            self.ids["service"][p.service_id]
                        ].name,
                        sessions_remaining=p.sessions_remaining,
                        status=p.status,
                        expires_on=p.expires_at.isoformat() if p.expires_at else None,
                    )
                    for p in packages[:5]
                ],
                last_attended_branch=None,
                open_requests=[
                    dict(
                        request_ref=ref("request", r),
                        kind="handoff",
                        status=r.status,
                        created_at=r.created_at.isoformat(),
                        updated_at=r.updated_at.isoformat(),
                        summary=r.category,
                    )
                    for r in requests
                ],
                recent_outbound_messages=[],
            )
        )

    def _proposal_by_ref(self, proposal_ref):
        rows = self.db.scalars(
            select(V3BookingProposal).where(
                V3BookingProposal.workspace_id == self.workspace.id,
                V3BookingProposal.conversation_id == self.c.id,
                V3BookingProposal.patient_id == self.patient.id,
            )
        ).all()
        return next((row for row in rows if ref("proposal", row) == proposal_ref), None)

    def _latest_task(self):
        from app.agent_v3.tasks import Task

        return self.db.scalars(
            select(Task)
            .where(
                Task.workspace_id == self.workspace.id,
                Task.conversation_id == self.c.id,
                Task.status == "open",
            )
            .order_by(Task.last_activity.desc(), Task.id.desc())
            .limit(1)
        ).first()

    def plan_booking(
        self,
        service_items,
        branch_ref,
        requested_date,
        requested_time,
        customer_note,
    ):
        if len(service_items) != 1:
            return envelope(
                None,
                "not_supported",
                error_code="single_service_only",
                summary="W2 can plan one service in one appointment only.",
            )
        item = service_items[0]
        service_ref = item["service_ref"]
        service = self.resolve("service", service_ref)
        branch = self.resolve("branch", branch_ref)
        if service is None or branch is None:
            return envelope(None, "not_found", error_code="service_or_branch_not_found")
        task = self._latest_task()
        if task is None:
            return envelope(
                None,
                "needs_clarification",
                error_code="booking_task_required",
                summary="Run a grounded availability check and save its task before planning a booking.",
            )
        if (
            task.entities.get("service_ref") != service_ref
            or task.entities.get("branch_ref") != branch_ref
            or task.constraints.get("requested_date") != requested_date
            or task.constraints.get("requested_time") != requested_time
        ):
            return envelope(
                None,
                "conflict",
                error_code="booking_request_changed",
                summary="The booking request differs from the latest availability task. Refresh availability and task evidence first.",
            )

        selected_device_ref = item["device_ref"] or task.entities.get("device_ref")
        selected_doctor_ref = item["doctor_preference_ref"] or task.entities.get("doctor_ref")
        if task.entities.get("device_ref") and selected_device_ref != task.entities.get("device_ref"):
            return envelope(None, "conflict", error_code="device_selection_changed")
        if task.entities.get("doctor_ref") and selected_doctor_ref != task.entities.get("doctor_ref"):
            return envelope(None, "conflict", error_code="doctor_selection_changed")
        device_options = compatible_devices(self.db, service, branch)
        option_refs = {device_reference(device) for device, _price in device_options}
        if device_options and selected_device_ref is None:
            if len(device_options) > 1:
                return envelope(
                    None,
                    "needs_clarification",
                    error_code="device_choice_required",
                    summary="Select one compatible device from the current availability choices before planning.",
                )
            selected_device_ref = device_reference(device_options[0][0])
        if len(device_options) > 1 and task.entities.get("device_ref") != selected_device_ref:
            return envelope(None, "conflict", error_code="device_choice_not_grounded")
        if selected_device_ref is not None and selected_device_ref not in option_refs:
            return envelope(None, "conflict", error_code="device_not_compatible")
        if requested_date is None or requested_time is None:
            return envelope(
                None,
                "needs_clarification",
                error_code="exact_date_and_time_required",
                summary="A single exact local date and time are required for a booking proposal.",
            )
        if selected_device_ref is not None and selected_device_ref not in self.catalog["device"]:
            return envelope(None, "not_found", error_code="device_not_found")
        if selected_doctor_ref is not None and selected_doctor_ref not in self.catalog["doctor"]:
            return envelope(None, "not_found", error_code="doctor_not_found")

        availability = self.find_availability(
            service_ref=service_ref,
            branch_ref=branch_ref,
            doctor_ref=selected_doctor_ref,
            device_ref=selected_device_ref,
            requested_date=requested_date,
            requested_time=requested_time,
            date_range=None,
        )
        if availability["outcome"] != "ok":
            return envelope(
                None,
                availability["outcome"],
                error_code=(availability.get("error") or {}).get("code", "availability_unverified"),
                error_message=(availability.get("error") or {}).get("message", "The exact booking slot is not verified."),
            )
        availability_data = availability["data"]
        exact = availability_data.get("exact_slot")
        if not availability_data.get("exact_slot_available") or exact is None:
            return envelope(
                None,
                "not_available",
                error_code="exact_slot_unavailable",
                summary="The exact requested start is not available. Offer verified alternative windows.",
            )

        doctor_ref = exact.get("doctor_ref") or selected_doctor_ref
        device_ref = exact.get("device_ref") or selected_device_ref
        doctor = self.resolve("doctor", doctor_ref)
        device = self.resolve("device", device_ref)
        if doctor is None:
            return envelope(None, "not_available", error_code="doctor_unavailable")
        if device_ref is not None and device is None:
            return envelope(None, "not_available", error_code="device_unavailable")

        local_day = date.fromisoformat(exact["local_date"])
        local_clock = time.fromisoformat(exact["local_start"])
        timezone_name = availability_data["timezone"]
        appointment_start = datetime.combine(
            local_day, local_clock, tzinfo=ZoneInfo(timezone_name)
        )
        coverage_choice = item["coverage_choice"]
        package_ref = item["package_ref"]
        if coverage_choice == "cash" and package_ref is not None:
            return envelope(None, "conflict", error_code="cash_with_package_reference")
        if coverage_choice == "auto" and package_ref is not None:
            return envelope(None, "conflict", error_code="auto_with_package_reference")

        package = None
        if coverage_choice == "existing_package":
            if package_ref is None:
                return envelope(
                    None,
                    "needs_clarification",
                    error_code="package_selection_required",
                    summary="An existing package must be explicitly selected before using package coverage.",
                )
            package = self.packages.get(package_ref)
            if package is None:
                return envelope(None, "not_found", error_code="package_not_found")
            try:
                package = validate_package_for_booking(
                    self.db,
                    workspace_id=self.workspace.id,
                    package_id=package.id,
                    patient_id=self.patient.id,
                    service_id=service.id,
                    appointment_start_at=appointment_start,
                    laser_device_key=getattr(device, "device_key", None),
                )
            except PackageOperationError:
                return envelope(
                    None,
                    "conflict",
                    error_code="package_not_eligible",
                    summary="The selected package is not eligible for this patient, service, device, date or remaining balance.",
                )
        elif coverage_choice == "auto":
            candidates = list_patient_packages(
                self.db,
                workspace_id=self.workspace.id,
                patient_id=self.patient.id,
                service_id=service.id,
                usable_only=True,
                on_date=local_day,
            )
            candidate_ids = {row.id for row in candidates}
            ordered = sorted(
                (p for p in self.packages.values() if p.id in candidate_ids),
                key=lambda p: (p.expires_at or date.max, p.purchased_at, str(p.id)),
            )
            for candidate in ordered:
                try:
                    package = validate_package_for_booking(
                        self.db,
                        workspace_id=self.workspace.id,
                        package_id=candidate.id,
                        patient_id=self.patient.id,
                        service_id=service.id,
                        appointment_start_at=appointment_start,
                        laser_device_key=getattr(device, "device_key", None),
                    )
                    break
                except PackageOperationError:
                    continue

        terms = {
            "service_id": str(service.id),
            "service_ref": service_ref,
            "service_name": service.name,
            "branch_id": str(branch.id),
            "branch_ref": branch_ref,
            "branch_name": branch.name,
            "doctor_id": str(doctor.id),
            "doctor_ref": doctor_ref,
            "doctor_name": self.names.get(doctor_ref, ""),
            "device_key": getattr(device, "device_key", None),
            "device_ref": device_ref,
            "device_name": getattr(device, "name", None),
            "local_date": exact["local_date"],
            "local_time": exact["local_start"],
            "timezone": timezone_name,
            "start_at": appointment_start.astimezone(ZoneInfo("UTC")).isoformat(),
            "duration_minutes": int(exact["duration_minutes"]),
            "price_minor": int(exact["price_minor"]),
            "customer_due_minor": 0 if package is not None else int(exact["price_minor"]),
            "currency": exact["currency"],
            "coverage": "covered" if package is not None else "cash",
            "package_id": str(package.id) if package is not None else None,
            "package_ref": ref("package", package) if package is not None else None,
            "package_name": package.name if package is not None else None,
            "customer_note": customer_note,
        }
        fingerprint = _fingerprint(terms)
        now = self.now.astimezone(ZoneInfo("UTC"))
        prior = self.db.scalars(
            select(V3BookingProposal)
            .where(
                V3BookingProposal.workspace_id == self.workspace.id,
                V3BookingProposal.conversation_id == self.c.id,
                V3BookingProposal.task_id == task.id,
                V3BookingProposal.status == "ready_for_approval",
            )
            .with_for_update()
        ).all()
        for existing in prior:
            existing.status = "superseded"
            existing.superseded_at = now
        proposal = V3BookingProposal(
            workspace_id=self.workspace.id,
            conversation_id=self.c.id,
            patient_id=self.patient.id,
            task_id=task.id,
            proposal_type="booking",
            status="ready_for_approval",
            terms=terms,
            fingerprint=fingerprint,
            created_at=now,
            expires_at=now + timedelta(hours=settings.agent_v3_proposal_ttl_hours),
        )
        self.db.add(proposal)
        self.db.flush()
        return envelope(
            dict(
                proposal=dict(
                    proposal_ref=ref("proposal", proposal),
                    proposal_type="booking",
                    proposal_status="ready_for_approval",
                    expires_at=proposal.expires_at.isoformat(),
                    approval_required=True,
                    warnings=[],
                )
            ),
            summary="Immutable booking terms created. No appointment has been created or reserved.",
        )

    def execute_proposal(self, proposal_ref, approval_message_ref):
        proposal = self._proposal_by_ref(proposal_ref)
        if proposal is None:
            return envelope(None, "conflict", error_code="proposal_not_found")
        if (
            proposal.workspace_id != self.workspace.id
            or proposal.conversation_id != self.c.id
            or proposal.patient_id != self.patient.id
        ):
            return envelope(None, "conflict", error_code="proposal_scope_mismatch")

        inbound_messages = self.db.scalars(
            select(Message).where(
                Message.workspace_id == self.workspace.id,
                Message.conversation_id == self.c.id,
                Message.sender_type == "patient",
                Message.direction == "inbound",
                Message.delivery_status == "received",
            )
        ).all()
        approval = next(
            (m for m in inbound_messages if ref("message", m) == approval_message_ref),
            None,
        )
        if approval is None:
            return envelope(
                None,
                "conflict",
                error_code="approval_message_not_in_conversation",
                summary="Approval evidence must be an inbound customer message from this same conversation.",
            )

        display = self.db.scalar(
            select(V3BookingProposalDisplay).where(
                V3BookingProposalDisplay.workspace_id == self.workspace.id,
                V3BookingProposalDisplay.conversation_id == self.c.id,
                V3BookingProposalDisplay.proposal_id == proposal.id,
            )
        )
        if display is None or display.proposal_fingerprint != proposal.fingerprint:
            return envelope(
                None,
                "conflict",
                error_code="proposal_not_displayed",
                summary="This proposal cannot be approved because its exact terms were not displayed.",
            )
        if approval.created_at <= display.displayed_at:
            return envelope(
                None,
                "conflict",
                error_code="approval_predates_display",
                summary="The approval message must arrive after the exact proposal was displayed.",
            )

        if proposal.task_id is not None:
            latest = self.db.scalars(
                select(V3BookingProposal)
                .where(
                    V3BookingProposal.workspace_id == self.workspace.id,
                    V3BookingProposal.conversation_id == self.c.id,
                    V3BookingProposal.task_id == proposal.task_id,
                    V3BookingProposal.status != "superseded",
                )
                .order_by(V3BookingProposal.created_at.desc(), V3BookingProposal.id.desc())
                .limit(1)
            ).first()
            if latest is None or latest.id != proposal.id:
                return envelope(None, "conflict", error_code="proposal_not_latest")
        if proposal.status == "executed":
            appointment = self.db.scalar(
                select(Appointment).where(
                    Appointment.workspace_id == self.workspace.id,
                    Appointment.id == proposal.appointment_id,
                    Appointment.patient_id == self.patient.id,
                )
            )
            if appointment is None:
                return envelope(None, "conflict", error_code="executed_appointment_missing")
            return envelope(
                dict(
                    execution_status="already_executed",
                    affected_refs=[ref("appointment", appointment)],
                    completed_at=(proposal.executed_at or self.now).isoformat(),
                    summary="This proposal was already executed. The recorded appointment is returned; no second appointment was created.",
                    payment_status="not_collected",
                ),
                summary="The original booking execution was already recorded.",
            )
        # An older post-display message cannot authorize a new write after
        # the patient has moved on. Replays above return the existing effect.
        if (
            self.inbound is None
            or approval.id != self.inbound.id
            or any(m.id != approval.id and m.created_at >= approval.created_at for m in inbound_messages)
        ):
            return envelope(None, "conflict", error_code="approval_not_current")
        if proposal.status != "ready_for_approval":
            return envelope(None, "conflict", error_code="proposal_not_approvable")
        now = self.now.astimezone(ZoneInfo("UTC"))
        if proposal.expires_at <= now:
            proposal.status = "expired"
            return envelope(
                None,
                "conflict",
                error_code="proposal_expired",
                summary="The proposal expired. Prepare and display fresh terms before requesting approval again.",
            )
        if _fingerprint(proposal.terms) != proposal.fingerprint:
            proposal.status = "conflict"
            return envelope(
                None,
                "conflict",
                error_code="proposal_terms_changed",
                summary="The immutable proposal terms no longer match their recorded fingerprint.",
            )

        current_conversation = self.db.scalars(
            select(type(self.c))
            .where(
                type(self.c).workspace_id == self.workspace.id,
                type(self.c).id == self.c.id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        ).one()
        current_patient = self.db.scalar(
            select(Patient).where(
                Patient.workspace_id == self.workspace.id,
                Patient.id == self.patient.id,
                Patient.status == "active",
            )
        )
        if current_conversation.owner_type != "ai" or current_conversation.status == "closed":
            return envelope(None, "conflict", error_code="ai_ownership_lost")
        if current_patient is None:
            return envelope(None, "conflict", error_code="patient_inactive")

        terms = proposal.terms
        try:
            service = self.resolve("service", terms["service_ref"])
            branch = self.resolve("branch", terms["branch_ref"])
            doctor = self.resolve("doctor", terms["doctor_ref"])
            if terms["device_ref"] is not None:
                self.resolve("device", terms["device_ref"])
        except KeyError:
            proposal.status = "conflict"
            return envelope(None, "conflict", error_code="resource_changed")
        if service is None or branch is None or doctor is None:
            proposal.status = "conflict"
            return envelope(None, "conflict", error_code="resource_inactive")
        current_device_options = compatible_devices(self.db, service, branch)
        current_device_refs = {
            device_reference(current_device) for current_device, _price in current_device_options
        }
        if (
            (terms["device_ref"] is not None and terms["device_ref"] not in current_device_refs)
            or (terms["device_ref"] is None and current_device_options and len(current_device_options) > 1)
        ):
            proposal.status = "conflict"
            return envelope(None, "conflict", error_code="device_inactive_or_changed")

        try:
            current = self.find_availability(
                service_ref=terms["service_ref"],
                branch_ref=terms["branch_ref"],
                doctor_ref=terms["doctor_ref"],
                device_ref=terms["device_ref"],
                requested_date=terms["local_date"],
                requested_time=terms["local_time"],
                date_range=None,
            )
        except (KeyError, ValueError):
            proposal.status = "conflict"
            return envelope(None, "conflict", error_code="resource_changed")
        if (
            current["outcome"] != "ok"
            or not (current.get("data") or {}).get("exact_slot_available")
            or not (current.get("data") or {}).get("exact_slot")
        ):
            proposal.status = "conflict"
            return envelope(
                None,
                "not_available",
                error_code="slot_unavailable",
                summary="The displayed start is no longer available. Refresh and offer current windows; do not create an appointment.",
            )
        exact = current["data"]["exact_slot"]
        if (
            int(exact["price_minor"]) != int(terms["price_minor"])
            or exact["currency"] != terms["currency"]
            or int(exact["duration_minutes"]) != int(terms["duration_minutes"])
        ):
            proposal.status = "conflict"
            return envelope(
                None,
                "conflict",
                error_code="price_or_duration_changed",
                summary="The price or duration changed after display. Create and display a new proposal before asking for approval.",
            )
        if (
            exact.get("doctor_ref") != terms["doctor_ref"]
            or exact.get("device_ref") != terms["device_ref"]
            or exact.get("local_date") != terms["local_date"]
            or exact.get("local_start") != terms["local_time"]
        ):
            proposal.status = "conflict"
            return envelope(None, "conflict", error_code="booking_resource_changed")

        package = None
        if terms.get("package_id"):
            package = self.db.scalar(
                select(PatientPackage)
                .where(
                    PatientPackage.workspace_id == self.workspace.id,
                    PatientPackage.id == UUID(terms["package_id"]),
                    PatientPackage.patient_id == self.patient.id,
                    PatientPackage.service_id == service.id,
                )
                .with_for_update()
            )
            if package is None:
                proposal.status = "conflict"
                return envelope(None, "conflict", error_code="package_not_found")
            try:
                package = validate_package_for_booking(
                    self.db,
                    workspace_id=self.workspace.id,
                    package_id=package.id,
                    patient_id=self.patient.id,
                    service_id=service.id,
                    appointment_start_at=datetime.fromisoformat(terms["start_at"]),
                    laser_device_key=terms.get("device_key"),
                )
            except PackageOperationError:
                proposal.status = "conflict"
                return envelope(
                    None,
                    "conflict",
                    error_code="package_eligibility_changed",
                    summary="Package coverage is no longer eligible. Prepare and display new terms.",
                )

        if self.inbound is None:
            return envelope(None, "conflict", error_code="inbound_context_missing")
        idempotency_key = "v3:" + hashlib.sha256(
            f"{self.inbound.id}:{proposal_ref}".encode()
        ).hexdigest()
        appointment_start = datetime.fromisoformat(terms["start_at"])
        try:
            with self.db.begin_nested():
                appointment = create_appointment_operation(
                    self.db,
                    workspace=self.workspace,
                    patient_id=self.patient.id,
                    branch_id=branch.id,
                    doctor_id=doctor.id,
                    service_id=service.id,
                    requested_start_at=appointment_start,
                    created_by_user_id=None,
                    patient_package_id=package.id if package is not None else None,
                    use_pulse_balance=False,
                    source="ai",
                    customer_note=terms.get("customer_note"),
                    laser_device_key=terms.get("device_key"),
                    idempotency_key=idempotency_key,
                    actor_type="ai",
                    now=now,
                )
                record_direct_campaign_booking_conversion(
                    self.db,
                    workspace_id=self.workspace.id,
                    patient_id=self.patient.id,
                    conversation_id=self.c.id,
                    appointment_id=appointment.id,
                    booked_at=now,
                )
        except IntegrityError:
            proposal.status = "conflict"
            return envelope(
                None,
                "not_available",
                error_code="slot_taken_concurrently",
                summary="Another booking took this start concurrently. Refresh availability and offer new windows.",
            )
        except AppointmentOperationError:
            proposal.status = "conflict"
            return envelope(
                None,
                "not_available",
                error_code="slot_or_package_revalidation_failed",
                summary="The exact slot or package eligibility changed before execution. No appointment was created.",
            )

        proposal.status = "executed"
        proposal.appointment_id = appointment.id
        proposal.approval_message_id = approval.id
        proposal.executed_at = now
        return envelope(
            dict(
                execution_status="executed",
                affected_refs=[ref("appointment", appointment)],
                completed_at=now.isoformat(),
                summary="Booking created successfully. Payment was not collected.",
                payment_status="not_collected",
            ),
            summary="The approved booking was created.",
        )

    def handoff_to_reception(self, category, reason, summary, missing_information, linked_ref):
        if linked_ref and linked_ref not in self.appointments:
            raise ValueError("unverified appointment")
        row = create_handoff(
            self.db,
            workspace_id=self.workspace.id,
            conversation=self.c,
            patient=self.patient,
            reason=reason,
            category=category,
            source="ai",
            commit=False,
            handoff_context=dict(
                summary=summary, missing_information=missing_information, linked_ref=linked_ref
            ),
        )
        return envelope(
            dict(
                handoff_ref=ref("handoff", row),
                status="pending",
                category=category,
                priority=row.priority,
                staff_ownership_preserved=True,
            )
        )
