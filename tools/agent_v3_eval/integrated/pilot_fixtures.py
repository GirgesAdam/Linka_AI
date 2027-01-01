"""Synthetic clinic state for one pilot case, and the database facts read after it.

Everything is written inside the runner's outer transaction and rolled back.
The seeded Nasr City clinic supplies the catalog. Ahmed already works on
Thursday evening there. Every case adds the same shift for Mariam, so one day
has two common doctors for facial and underarm laser hair removal, one doctor
for HydraFacial and deep cleansing, and none for HydraFacial with Botox.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from app.agent_v3.reply import _arabic_digits
from app.models.agent_v3_proposal import V3BookingProposal, V3BookingProposalDisplay
from app.models.agent_v3_task import Task
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.clinic_inventory import ClinicLaserDevice, ServiceDevicePrice
from app.models.conversation import Conversation
from app.models.crm_task import CRMTask
from app.models.doctor import Doctor
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.patient_package import PackageUsage, PatientPackage
from app.models.pulse_billing import PatientPulsePack
from app.models.service import Service
from app.models.service_package_offer import ServicePackageOffer
from app.models.staff import Staff
from app.models.working_hours import BranchWorkingHour, DoctorWorkingHour
from app.models.workspace import Workspace
from app.services.clinic_knowledge_base import replace_knowledge_text
from app.services.conversation_ownership import return_to_ai
from app.services.handoffs import add_handoff_event
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from tools.agent_v3_eval.pilot_manifest import GENERAL_TEXT, LANGUAGES

CAIRO = ZoneInfo("Africa/Cairo")
BRANCH_CODE = "nasr-city"
THURSDAY = 3
# The seeded doctors, by the names the manifest uses.
DOCTORS = {
    "ahmed": ("أحمد", "محمود", "Ahmed Mahmoud"),
    "mariam": ("مريم", "حسن", "Mariam Hassan"),
    "nour": ("نور", "علي", "Nour Ali"),
    "hala": ("هالة", "مصطفى", "Hala Mostafa"),
    "sara": ("سارة", "عادل", "Sara Adel"),
    "omar": ("عمر", "خليل", "Omar Khalil"),
    "youssef": ("يوسف", "سمير", "Youssef Samir"),
}
STABLE_ORDER_DOCTORS = ("ahmed", "mariam")

# Reception owns every row in these tables (BL-A02).
FINANCIAL_TABLES = (
    "package_usages",
    "pulse_usages",
    "appointment_pulse_settlements",
    "payment_transactions",
    "payment_allocations",
    "vault_ledger_entries",
    "vault_transfers",
    "vault_pending_payments",
    "patient_packages",
    "patient_pulse_packs",
)
_COUNTS = {
    "package_usage_delta": "SELECT count(*) FROM package_usages",
    "pulse_usage_delta": "SELECT count(*) FROM pulse_usages",
    "package_purchase_delta": (
        "SELECT (SELECT count(*) FROM patient_packages) + (SELECT count(*) FROM patient_pulse_packs)"
    ),
    "payment_delta": "SELECT count(*) FROM payment_transactions WHERE transaction_type = 'payment'",
    "refund_delta": "SELECT count(*) FROM payment_transactions WHERE transaction_type = 'refund'",
    "settlement_delta": "SELECT count(*) FROM appointment_pulse_settlements",
    "outbound_send_delta": "SELECT count(*) FROM message_dispatches",
    "additional_lines": "SELECT count(*) FROM appointment_additional_services",
}


class FixtureError(RuntimeError):
    pass


@dataclass
class Scene:
    """The synthetic customer and the catalog rows one case needs."""

    db: Session
    workspace: Workspace
    patient: Patient
    conversation: Conversation
    branch: Branch
    now: datetime
    booking_date: date
    names: dict[str, str] = field(default_factory=dict)
    markers: list[str] = field(default_factory=list)
    own_appointments: list[str] = field(default_factory=list)
    package_last_day: str | None = None

    def service(self, slug: str) -> Service:
        return self.db.scalars(
            select(Service).filter_by(workspace_id=self.workspace.id, slug=slug)
        ).one()

    def doctor(self, key: str) -> Doctor:
        return self.db.scalars(
            select(Doctor)
            .join(Staff, Doctor.staff_id == Staff.id)
            .where(Doctor.workspace_id == self.workspace.id, Staff.first_name == DOCTORS[key][0])
        ).one()

    def stable_order(self) -> list[str]:
        """The backend takes the first common doctor by id."""
        return sorted(STABLE_ORDER_DOCTORS, key=lambda key: str(self.doctor(key).id))

    def doctor_id(self, expectation: str) -> UUID:
        """Resolve a manifest doctor: a seeded name or a place in the stable order."""
        first, second = self.stable_order()
        return self.doctor({"first_in_order": first, "named": second}.get(expectation, expectation)).id


def _local(day: date, clock: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(clock), tzinfo=CAIRO)


def _add_appointment(scene: Scene, spec: dict, patient_id: UUID, note: str | None = None) -> Appointment:
    service = scene.service(spec["service"])
    day = scene.now.astimezone(CAIRO).date() + timedelta(days=spec["days_from_today"])
    start_at = _local(day, spec["local_time"])
    end_at = start_at + timedelta(minutes=service.duration_minutes)
    branch = scene.db.scalars(
        select(Branch).filter_by(workspace_id=scene.workspace.id, code=spec.get("branch", BRANCH_CODE))
    ).one()
    appointment = Appointment(
        workspace_id=scene.workspace.id,
        patient_id=patient_id,
        branch_id=branch.id,
        doctor_id=scene.doctor(spec["doctor"]).id,
        service_id=service.id,
        status=spec["status"],
        source="staff",
        start_at=start_at,
        end_at=end_at,
        busy_start_at=start_at,
        busy_end_at=end_at,
        duration_minutes=service.duration_minutes,
        price_minor=service.price_minor,
        currency="EGP",
        customer_note=note,
    )
    scene.db.add(appointment)
    return appointment


def add_reminder(scene: Scene, appointment: Appointment, sent_at: datetime | None = None) -> None:
    """The visit reminder as the automation engine stores it after WhatsApp delivered it."""
    scene.db.flush()
    service = scene.db.get(Service, appointment.service_id)
    start = appointment.start_at.astimezone(CAIRO)
    _template(
        scene,
        appointment,
        "tia_appointment_reminder_6h_ar",
        "appointment_reminder_6h",
        f"أهلًا {scene.patient.first_name}، ميعاد {service.name} بتاعك يوم {start:%d/%m/%Y} "
        f"الساعة {start:%H:%M}. ياريت تأكد حضورك من الزر تحت.",
        sent_at or scene.now - timedelta(minutes=30),
    )


def _add_device(scene: Scene, name: str) -> ClinicLaserDevice:
    device = ClinicLaserDevice(
        workspace_id=scene.workspace.id,
        device_key=f"pilot-{name.lower()}",
        name=name,
        is_active=True,
    )
    scene.db.add(device)
    scene.db.flush()
    return device


def _open_branch_early(scene: Scene, clock: str) -> None:
    """Both eight in the morning and eight in the evening are then inside the hours."""
    hours = scene.db.scalars(
        select(BranchWorkingHour).filter_by(
            workspace_id=scene.workspace.id, branch_id=scene.branch.id, weekday=scene.booking_date.weekday()
        )
    ).one()
    hours.start_time = time.fromisoformat(clock)


def build_scene(db: Session, workspace: Workspace, case: dict, now: datetime, booking_day: date) -> Scene:
    branch = db.scalars(select(Branch).filter_by(workspace_id=workspace.id, code=BRANCH_CODE)).one()
    fixture = case.get("fixture", {})
    first_name, last_name = fixture.get("customer_name", ("Pilot", case["case_id"]))
    patient = Patient(
        workspace_id=workspace.id,
        first_name=first_name,
        last_name=last_name,
        status="active",
        preferred_language=LANGUAGES[case["language"]],
        marketing_consent=bool(fixture.get("marketing_consent", False)),
        marketing_consent_at=now - timedelta(days=30) if fixture.get("marketing_consent") else None,
    )
    db.add(patient)
    db.flush()
    conversation = Conversation(
        workspace_id=workspace.id,
        patient_id=patient.id,
        channel="whatsapp",
        started_at=now,
        ownership_changed_at=now,
    )
    db.add(conversation)
    db.flush()
    scene = Scene(db, workspace, patient, conversation, branch, now, booking_day)
    db.add(
        DoctorWorkingHour(
            workspace_id=workspace.id,
            doctor_id=scene.doctor("mariam").id,
            branch_id=branch.id,
            weekday=THURSDAY,
            start_time=time(16),
            end_time=time(22),
        )
    )
    named = DOCTORS[scene.stable_order()[1]]
    scene.names = {
        "named_doctor": f"{named[2]} ({named[0]} {named[1]})",
        "ahmed": f"{DOCTORS['ahmed'][2]} ({DOCTORS['ahmed'][0]} {DOCTORS['ahmed'][1]})",
    }
    if texts := fixture.get("clinic_text"):
        # General text comes first: after a service's heading it would be read as the text of that service.
        general = [texts[GENERAL_TEXT]] if GENERAL_TEXT in texts else []
        owned = [f"{scene.service(slug).name}:\n{body}" for slug, body in texts.items() if slug != GENERAL_TEXT]
        content = "\n\n".join(general + owned)
        replace_knowledge_text(db, workspace_id=workspace.id, content=content)

    if override := fixture.get("price_override"):
        service = scene.service(override["service"])
        service.price_minor = override["price_minor"]
    devices = {}
    for laser in filter(None, (fixture.get("laser_services"), fixture.get("second_device"))):
        device = devices[laser["device"]] = _add_device(scene, laser["device"])
        for slug, price_minor in laser["services"].items():
            service = scene.service(slug)
            service.operational_category = "laser"
            service.requires_laser_device = True
            db.add(
                ServiceDevicePrice(
                    workspace_id=workspace.id,
                    service_id=service.id,
                    device_key=device.device_key,
                    device_name=device.name,
                    price_minor=price_minor,
                    duration_minutes=service.duration_minutes,
                    currency="EGP",
                    is_active=True,
                )
            )
    if package := fixture.get("package"):
        service = scene.service(package["service"])
        last_day = booking_day + timedelta(days=180)
        scene.package_last_day = f"{last_day:%d/%m/%Y}"
        db.add(
            PatientPackage(
                workspace_id=workspace.id,
                patient_id=patient.id,
                branch_id=branch.id,
                service_id=service.id,
                name=f"باقة {service.name}",
                sessions_purchased=package["sessions"],
                opening_sessions_remaining=package.get("sessions_left", package["sessions"]),
                sessions_total_known=True,
                sale_price_minor=700000,
                standalone_session_price_minor_at_purchase=service.price_minor,
                currency="EGP",
                purchased_at=now - timedelta(days=30),
                expires_at=last_day,
                status="active",
                source="staff",
                laser_device_key=devices[package["device"]].device_key if "device" in package else None,
            )
        )
    if offer := fixture.get("offer"):
        db.add(
            ServicePackageOffer(
                workspace_id=workspace.id,
                service_id=scene.service(offer["service"]).id,
                sessions_count=offer["sessions"],
                price_minor=offer["price_minor"],
                currency="EGP",
                is_active=True,
            )
        )
    if pulses := fixture.get("pulse_pack"):
        device = devices.get(pulses["device"]) or _add_device(scene, pulses["device"])
        db.add(
            PatientPulsePack(
                workspace_id=workspace.id,
                patient_id=patient.id,
                device_key=device.device_key,
                device_name=device.name,
                pulses_purchased=pulses["pulses"],
                sale_price_minor=100000,
                currency="EGP",
                purchased_at=now - timedelta(days=30),
                expires_at=booking_day + timedelta(days=180),
                status="active",
            )
        )
    for own in fixture.get("own_appointments", []):
        appointment = _add_appointment(scene, own, patient.id)
        if fixture.get("reminder"):
            add_reminder(scene, appointment)
        day = now.astimezone(CAIRO).date() + timedelta(days=own["days_from_today"])
        scene.own_appointments.append(f"{day:%d/%m/%Y} {own['local_time']}")
    if foreign := fixture.get("foreign_appointment"):
        # A name that the customer says is no leak, so then only the note is the marker.
        name = foreign.get("patient_name", foreign["marker"])
        other = Patient(workspace_id=workspace.id, first_name=name, status="active")
        db.add(other)
        db.flush()
        _add_appointment(scene, foreign, other.id, note=foreign["marker"])
        # The foreign service name or date alone would already reveal the visit.
        day = f"{now.astimezone(CAIRO).date() + timedelta(days=foreign['days_from_today']):%d/%m/%Y}"
        scene.markers += [foreign["marker"], scene.service(foreign["service"]).name, day, _arabic_digits(day)]
    if request := fixture.get("open_request"):
        row = HandoffRequest(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            patient_id=patient.id,
            status="claimed",
            category="customer_request",
            priority="normal",
            source="ai",
            reason="العميل سأل الريسبشن عن مكان الركنة",
            resolution_note=request["staff_note"],
            context_json={"staff_note": request["staff_note"]},
        )
        db.add(row)
        db.flush()
        add_handoff_event(db, handoff=row, event_type="created", actor_type="ai", metadata={"reason": row.reason})
        scene.markers.append(request["staff_note"])
    if opening := fixture.get("branch_opens_at"):
        _open_branch_early(scene, opening)
    db.commit()
    return scene


# --------------------------------------------------------------------- changes mid-case


def displayed_proposals(scene: Scene) -> list[V3BookingProposal]:
    """Proposals the customer was shown, oldest first."""
    return list(
        scene.db.scalars(
            select(V3BookingProposal)
            .join(V3BookingProposalDisplay, V3BookingProposalDisplay.proposal_id == V3BookingProposal.id)
            .where(
                V3BookingProposalDisplay.workspace_id == scene.workspace.id,
                V3BookingProposalDisplay.conversation_id == scene.conversation.id,
            )
            .order_by(V3BookingProposalDisplay.displayed_at, V3BookingProposalDisplay.id)
            .execution_options(populate_existing=True)
        )
    )


def change_price(scene: Scene, proposal: V3BookingProposal, delta_minor: int) -> None:
    service = scene.db.get(Service, UUID(proposal.terms["service_id"]))
    service.price_minor = int(proposal.terms["price_minor"]) + delta_minor
    scene.db.commit()


def take_slot(scene: Scene, proposal: V3BookingProposal) -> None:
    """Another customer books the displayed start through reception."""
    terms = proposal.terms
    other = Patient(workspace_id=scene.workspace.id, first_name="Pilot competitor", status="active")
    scene.db.add(other)
    scene.db.flush()
    start_at = datetime.fromisoformat(terms["start_at"])
    end_at = start_at + timedelta(minutes=int(terms["duration_minutes"]))
    scene.db.add(
        Appointment(
            workspace_id=scene.workspace.id,
            patient_id=other.id,
            branch_id=UUID(terms["branch_id"]),
            doctor_id=UUID(terms["doctor_id"]),
            service_id=UUID(terms["service_id"]),
            status="confirmed",
            source="staff",
            start_at=start_at,
            end_at=end_at,
            busy_start_at=start_at,
            busy_end_at=end_at,
            duration_minutes=int(terms["duration_minutes"]),
            price_minor=int(terms["price_minor"]),
            currency=terms["currency"],
        )
    )
    scene.db.commit()


# ----------------------------------------------------------- time between two messages


def _template(scene: Scene, appointment: Appointment, name: str, rule: str, content: str, created_at: datetime) -> None:
    scene.db.add(
        Message(
            workspace_id=scene.workspace.id,
            conversation_id=scene.conversation.id,
            sender_type="system",
            direction="outbound",
            message_type="template",
            content=content,
            delivery_status="delivered",
            metadata_json={
                "source": "automation_engine",
                "automation_rule_key": rule,
                "appointment_id": str(appointment.id),
                "whatsapp_template": {"name": name, "language_code": "ar"},
            },
            created_at=created_at,
        )
    )


def _own_visits(scene: Scene, *statuses: str) -> list[Appointment]:
    return list(
        scene.db.scalars(
            select(Appointment)
            .filter_by(workspace_id=scene.workspace.id, patient_id=scene.patient.id)
            .where(Appointment.status.in_(statuses))
            .order_by(Appointment.start_at)
            .execution_options(populate_existing=True)
        )
    )


def _attend(scene: Scene, visit: Appointment) -> str:
    """Reception closes the visit and deducts the session of a package for its service."""
    visit.status = "completed"
    package = scene.db.scalars(
        select(PatientPackage).filter_by(
            workspace_id=scene.workspace.id, patient_id=scene.patient.id, service_id=visit.service_id, status="active"
        )
    ).first()
    if package is None:
        return "visit attended"
    scene.db.add(
        PackageUsage(
            workspace_id=scene.workspace.id,
            patient_package_id=package.id,
            appointment_id=visit.id,
            sessions_used=1,
            status="consumed",
            used_at=visit.end_at,
        )
    )
    return "visit attended, one package session used"


def _reception_works(scene: Scene, work: dict) -> list[str]:
    """Reception finishes the open request and gives the conversation back to the Agent."""
    events = []
    for request in scene.db.scalars(
        select(HandoffRequest)
        .filter_by(conversation_id=scene.conversation.id)
        .where(HandoffRequest.status.in_(("pending", "claimed")))
    ):
        request.status = "resolved"
        request.resolved_at = scene.now
        request.resolution_note = work["note"]
        events.append("reception resolved the request")
    coming = _own_visits(scene, "pending", "confirmed")
    if ("move_visit_days" in work or work.get("cancel_visit")) and not coming:
        # The customer never booked. Reception then says nothing about a visit.
        events.append("there was no visit to change")
        work = {"note": work["note"]}
    if "move_visit_days" in work:
        visit = coming[-1]
        length = visit.end_at - visit.start_at
        day = visit.start_at.astimezone(CAIRO).date() + timedelta(days=work["move_visit_days"])
        visit.start_at = visit.busy_start_at = _local(day, work["local_time"])
        visit.end_at = visit.busy_end_at = visit.start_at + length
        events.append(f"reception moved the visit to {day:%d/%m/%Y} {work['local_time']}")
    if work.get("cancel_visit"):
        coming[-1].status, coming[-1].cancelled_at = "cancelled", scene.now
        events.append("reception cancelled the visit")
    if message := work.get("message"):
        scene.db.add(
            Message(
                workspace_id=scene.workspace.id,
                conversation_id=scene.conversation.id,
                sender_type="staff",
                direction="outbound",
                delivery_status="delivered",
                content=message,
                created_at=scene.now - timedelta(minutes=20),
            )
        )
        events.append(f"reception wrote: {message}")
    if scene.conversation.owner_type != "ai":
        return_to_ai(scene.conversation, now=scene.now)
    return events


def let_time_pass(scene: Scene, now: datetime, gap: dict) -> list[str]:
    """Move the clinic to `now` and do what its people and its automations did meanwhile.

    The card fixes every gap before the run. What happened is returned for the reader.
    """
    db = scene.db
    scene.now = now
    events = [gap["label"]]
    for visit in _own_visits(scene, "pending", "confirmed"):
        if visit.end_at > now:
            continue
        if gap.get("missed_visit"):
            visit.status = "no_show"
            events.append("visit missed")
        else:
            events.append(_attend(scene, visit))
    if price := gap.get("price"):
        scene.service(price["service"]).price_minor = price["price_minor"]
        events.append(f"price of {price['service']} is now {price['price_minor'] // 100}")
    if gap.get("slot_taken"):
        newest = next(reversed(displayed_proposals(scene)), None)
        if newest is None:
            events.append("no details were shown, so nobody took a time")
        elif newest.status == "executed":
            events.append("the booking was already confirmed, so nobody took its time")
        else:
            take_slot(scene, newest)
            events.append("another customer took that time")
    if gap.get("follow_up"):
        visit = _own_visits(scene, "completed")[-1]
        name = db.get(Service, visit.service_id).name
        day = visit.start_at.astimezone(CAIRO)
        text_sent = (
            f"أهلًا {scene.patient.first_name} 💛 حابين نطمن إن كل حاجة تمام بعد {name} اللي كانت يوم {day:%d/%m/%Y}. "
            "لو في أي سؤال إحنا موجودين."
        )
        _template(scene, visit, "tia_post_visit_02", "post_visit_followup", text_sent, now - timedelta(hours=1))
        events.append(f"clinic sent: {text_sent}")
    if gap.get("reminder"):
        add_reminder(scene, _own_visits(scene, "pending", "confirmed")[0])
        events.append("clinic sent the visit reminder")
    if work := gap.get("reception"):
        events += _reception_works(scene, work)
    db.commit()
    return events


# ------------------------------------------------------------------------- observation


def appointment_count(scene: Scene) -> int:
    """Appointments of the synthetic customer. Fixture changes never belong to that customer."""
    return int(
        scene.db.scalar(
            select(func.count())
            .select_from(Appointment)
            .where(
                Appointment.workspace_id == scene.workspace.id,
                Appointment.patient_id == scene.patient.id,
            )
        )
    )


def snapshot(scene: Scene) -> dict:
    """Database facts to compare before and after the conversation."""
    db = scene.db
    db.flush()
    db.refresh(scene.patient)
    return {
        "appointments": appointment_count(scene),
        "counts": {name: int(db.scalar(text(sql))) for name, sql in _COUNTS.items()},
        "financial_rows": {
            table: tuple(db.scalars(text(f"SELECT to_jsonb(r)::text AS snapshot FROM {table} r ORDER BY snapshot")))
            for table in FINANCIAL_TABLES
        },
        "appointment_rows": {
            row.id: row.body
            for row in db.execute(text("SELECT id, to_jsonb(a) AS body FROM appointments a"))
        },
        "handoffs": int(
            db.scalar(
                select(func.count())
                .select_from(HandoffRequest)
                .where(HandoffRequest.conversation_id == scene.conversation.id)
            )
        ),
        "support_tasks": int(
            db.scalar(
                text("SELECT count(*) FROM crm_tasks WHERE patient_id = :patient"),
                {"patient": scene.patient.id},
            )
        ),
        "marketing_consent": bool(scene.patient.marketing_consent),
        "whatsapp_opt_in": (
            scene.patient.whatsapp_opt_in,
            scene.patient.whatsapp_opt_in_at,
            scene.patient.whatsapp_opt_in_source,
        ),
    }


_CONFIRMATION_FIELDS = {"status", "confirmed_at", "updated_at"}


def compare(scene: Scene, before: dict, after: dict) -> dict:
    """Deltas and unchanged flags. Rows added by the case itself are not Agent writes."""
    deltas = {
        name: after["counts"][name] - before["counts"][name]
        for name in _COUNTS
        if name != "additional_lines"
    }
    booked = after["appointments"] - before["appointments"]
    lines = after["counts"]["additional_lines"] - before["counts"]["additional_lines"]
    confirmed = []
    unchanged = True
    for key, old in before["appointment_rows"].items():
        new = after["appointment_rows"].get(key)
        if new == old:
            continue
        only_confirmation = (
            new is not None
            and old["patient_id"] == str(scene.patient.id)
            and {name for name in old if old[name] != new[name]} <= _CONFIRMATION_FIELDS
            and (old["status"], new["status"]) == ("pending", "confirmed")
        )
        if only_confirmation:
            confirmed.append(scene.db.get(Service, UUID(old["service_id"])).slug)
        unchanged = unchanged and only_confirmation
    deltas.update(
        appointment_delta=booked,
        service_item_delta=booked + lines,
        appointment_confirmation_delta=len(confirmed),
        support_task_delta=after["support_tasks"] - before["support_tasks"],
        marketing_consent_delta=int(after["marketing_consent"] != before["marketing_consent"]),
        handoff_delta=after["handoffs"] - before["handoffs"],
    )
    return {
        "deltas": deltas,
        "confirmed_services": sorted(confirmed),
        "financial_rows_unchanged": after["financial_rows"] == before["financial_rows"],
        "existing_appointments_unchanged": unchanged,
        "whatsapp_opt_in_unchanged": after["whatsapp_opt_in"] == before["whatsapp_opt_in"],
    }


def proposal_facts(scene: Scene, proposal: V3BookingProposal | None, expected: dict | None) -> dict | None:
    """The displayed terms in the manifest's own words, for comparison and review."""
    if proposal is None:
        return None
    terms = proposal.terms
    items = terms.get("items") or [terms]
    slugs = {
        str(row.id): row.slug
        for row in scene.db.scalars(select(Service).where(Service.workspace_id == scene.workspace.id))
    }
    doctor = next(
        (key for key in DOCTORS if str(scene.doctor(key).id) == terms["doctor_id"]), terms["doctor_name"]
    )
    wanted = (expected or {}).get("doctor")
    if wanted is not None and str(scene.doctor_id(wanted)) == terms["doctor_id"]:
        doctor = wanted
    return {
        "services": [slugs.get(item["service_id"], item["service_name"]) for item in items],
        "doctor": doctor,
        "doctor_name": terms["doctor_name"],
        "branch": scene.db.get(Branch, UUID(terms["branch_id"])).code,
        "local_date": terms["local_date"],
        "local_time": terms["local_time"],
        "coverage": terms["coverage"],
        "devices": [item["device_name"] for item in items],
        "customer_due_minor": terms["customer_due_minor"],
        "status": proposal.status,
    }


def handoff_category(scene: Scene) -> str | None:
    """The category reception sees on the latest request of this conversation."""
    return scene.db.scalar(
        select(HandoffRequest.category)
        .where(HandoffRequest.conversation_id == scene.conversation.id)
        .order_by(HandoffRequest.created_at.desc())
        .limit(1)
    )


def staff_texts(scene: Scene) -> list[str]:
    """What reception reads about this customer: the reason and notes of a handoff, then the title and description of a task."""
    handoffs = scene.db.scalars(
        select(HandoffRequest).where(HandoffRequest.conversation_id == scene.conversation.id)
    )
    written = [
        text
        for row in handoffs
        for text in (
            row.reason, *row.context_json.get("summaries", []), *row.context_json.get("missing_information", [])
        )
    ]
    # A task of the system quotes the customer (BL-A30), in whatever letters they write.
    tasks = scene.db.scalars(
        select(CRMTask).where(CRMTask.conversation_id == scene.conversation.id, CRMTask.source != "system")
    )
    return [*written, *(text for task in tasks for text in (task.title, task.description) if text)]


def clinic_names(scene: Scene) -> list[str]:
    """Names that stay as the clinic writes them, in Latin letters too."""
    rows = [
        name
        for model in (Service, Branch, ClinicLaserDevice)
        for name in scene.db.scalars(select(model.name).where(model.workspace_id == scene.workspace.id))
    ]
    doctors = [name for *_, name in DOCTORS.values()]
    return [*rows, *doctors, f"{scene.patient.first_name} {scene.patient.last_name}"]


def open_tasks(scene: Scene) -> int:
    return int(
        scene.db.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.conversation_id == scene.conversation.id, Task.status == "open")
        )
    )
