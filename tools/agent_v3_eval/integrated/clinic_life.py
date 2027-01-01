"""One clinic that stays: how it is built, what happens in it, and what its reception does.

Reception works through the product's own services, as the staff app does. The few things that the
app gets from outside, such as a delivered WhatsApp message, are written here. Everything is synthetic.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from uuid import UUID

from app.models.agent_v3_proposal import V3BookingProposalDisplay
from app.models.appointment import Appointment
from app.models.availability_block import AvailabilityBlock
from app.models.availability_block_target import AvailabilityBlockTarget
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
from app.models.user import User
from app.models.working_hours import BranchWorkingHour, DoctorWorkingHour
from app.models.workspace import Workspace
from app.models.workspace_member import WorkspaceMember
from app.services.appointment_commerce import (
    link_existing_package_to_appointment,
    list_linkable_packages,
)
from app.services.appointment_creation import create_appointment_operation
from app.services.appointment_operations import (
    cancel_appointment_operation,
    reschedule_appointment_operation,
    update_operational_status_operation,
)
from app.services.booking import calculate_availability
from app.services.clinic_knowledge_base import replace_knowledge_text
from app.services.conversation_ownership import return_to_ai
from app.services.crm_tasks import update_crm_task
from app.services.handoffs import (
    add_staff_reply,
    claim_handoff,
    get_active_handoff,
    resolve_handoff,
)
from app.services.package_offers import purchase_package_offer, upsert_package_offer
from app.services.patient_packages import create_patient_package
from app.services.pulse_billing import (
    checkout_appointment_pulses,
    create_patient_pulse_opening_balance,
    list_patient_pulse_balances,
)
from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import pilot_fixtures as fixtures
from tools.agent_v3_eval.integrated.clinic_clock import ClinicClock
from tools.agent_v3_eval.pilot_manifest import GENERAL_TEXT, LANGUAGES

CAIRO = fixtures.CAIRO
COMING = ("pending", "confirmed")
SHOWN_MESSAGES = 30
FRIDAY = 4


def local(value: str) -> datetime:
    """A time of the story, which is written as the clinic's own clock shows it."""
    return datetime.fromisoformat(value).replace(tzinfo=CAIRO)


def shown(moment: datetime) -> str:
    return f"{moment.astimezone(CAIRO):%A %Y-%m-%d %H:%M}"


class ReceptionProblem(ValueError):
    """What reception asked for cannot be done. It is said back to the person who plays it."""


class Clinic:
    def __init__(self, db: Session, story: dict, clock: ClinicClock) -> None:
        self.db, self.story, self.clock = db, story, clock
        self.workspace = db.scalars(select(Workspace).filter_by(slug="w1-a", is_active=True, is_demo=True)).one()
        self.device = story["clinic"]["device"]
        self.user = db.scalars(select(User).filter_by(email="reception@example.invalid")).one_or_none()

    # ------------------------------------------------------------------ the rows by their names

    def service(self, slug: str) -> Service:
        return self._one(Service, slug, "service", slug=slug)

    def branch(self, code: str) -> Branch:
        return self._one(Branch, code, "branch", code=code)

    def _one(self, model, name: str, kind: str, **wanted):
        row = self.db.scalars(select(model).filter_by(workspace_id=self.workspace.id, **wanted)).one_or_none()
        if row is None:
            raise ReceptionProblem(f"unknown {kind}: {name}")
        return row

    def doctor(self, key: str) -> Doctor:
        if key not in fixtures.DOCTORS:
            raise ReceptionProblem(f"unknown doctor: {key}")
        return self.db.scalars(
            select(Doctor)
            .join(Staff, Doctor.staff_id == Staff.id)
            .where(Doctor.workspace_id == self.workspace.id, Staff.first_name == fixtures.DOCTORS[key][0])
        ).one()

    def doctor_name(self, doctor_id: UUID) -> str:
        staff = self.db.scalars(
            select(Staff).join(Doctor, Doctor.staff_id == Staff.id).where(Doctor.id == doctor_id)
        ).one()
        return f"{staff.first_name} {staff.last_name}"

    def device_for(self, service: Service) -> str | None:
        return self.device["key"] if service.requires_laser_device else None

    def open_tasks(self, conversation) -> list[CRMTask]:
        return list(
            self.db.scalars(select(CRMTask).where(CRMTask.conversation_id == conversation.id, CRMTask.status == "pending"))
        )

    def patient_visits(self, patient_id: UUID, *statuses: str) -> list[Appointment]:
        return list(
            self.db.scalars(
                select(Appointment)
                .where(
                    Appointment.workspace_id == self.workspace.id,
                    Appointment.patient_id == patient_id,
                    Appointment.status.in_(statuses),
                )
                .order_by(Appointment.start_at)
                .execution_options(populate_existing=True)
            )
        )

    # -------------------------------------------------------------------------- opening day

    def open(self) -> None:
        """The seeded clinic, without its own visits, with a device, prices, offers and a text."""
        db, clinic = self.db, self.story["clinic"]
        for model in (Appointment, Patient):
            db.execute(delete(model).where(model.workspace_id == self.workspace.id))
        self.user = User(email="reception@example.invalid", full_name="الاستقبال", is_active=True)
        db.add(self.user)
        db.flush()
        db.add(WorkspaceMember(workspace_id=self.workspace.id, user_id=self.user.id, role="admin", is_active=True))
        db.add(
            ClinicLaserDevice(
                workspace_id=self.workspace.id, device_key=self.device["key"], name=self.device["name"], is_active=True
            )
        )
        db.flush()
        for slug in self.device["services"]:
            service = self.service(slug)
            service.operational_category, service.requires_laser_device = "laser", True
            db.add(
                ServiceDevicePrice(
                    workspace_id=self.workspace.id,
                    service_id=service.id,
                    device_key=self.device["key"],
                    device_name=self.device["name"],
                    price_minor=service.price_minor,
                    duration_minutes=service.duration_minutes,
                    currency="EGP",
                    is_active=True,
                )
            )
        db.flush()
        for offer in clinic["offers"]:
            self._offer(offer, active=True)
        general = clinic["text"][GENERAL_TEXT]
        owned = [f"{self.service(slug).name}:\n{body}" for slug, body in clinic["text"].items() if slug != GENERAL_TEXT]
        replace_knowledge_text(db, workspace_id=self.workspace.id, content="\n\n".join([general, *owned]))
        db.commit()

    def _offer(self, offer: dict, *, active: bool) -> None:
        service = self.service(offer["service"])
        upsert_package_offer(
            self.db,
            workspace_id=self.workspace.id,
            service_id=service.id,
            device_key=self.device_for(service),
            sessions_count=offer["sessions"],
            price_minor=offer["price"] * 100,
            currency="EGP",
            is_active=active,
        )

    def meet(self, customer: dict) -> fixtures.Scene:
        """The customer and their one WhatsApp conversation, made the first time they are needed."""
        db, now = self.db, self.clock.read()
        first_name, last_name = customer["name"]
        patient = db.scalars(
            select(Patient).filter_by(workspace_id=self.workspace.id, first_name=first_name, last_name=last_name)
        ).one_or_none()
        if patient is None:
            patient = Patient(
                workspace_id=self.workspace.id,
                first_name=first_name,
                last_name=last_name,
                status="active",
                preferred_language=LANGUAGES[customer["language"]],
            )
            db.add(patient)
            db.flush()
            db.add(
                Conversation(
                    workspace_id=self.workspace.id, patient_id=patient.id, channel="whatsapp", started_at=now,
                    ownership_changed_at=now,
                )
            )
            db.flush()
        conversation = db.scalars(
            select(Conversation).filter_by(workspace_id=self.workspace.id, patient_id=patient.id)
        ).one()
        scene = fixtures.Scene(
            db, self.workspace, patient, conversation, self.branch(fixtures.BRANCH_CODE), now, now.astimezone(CAIRO).date()
        )
        # Nobody else's name may ever stand in a reply to this customer.
        scene.markers = [other["name"][1] for other in self.story["customers"] if other["id"] != customer["id"]]
        return scene

    def reopen(self, conversation: Conversation, now: datetime) -> None:
        """What the product does when a message reaches a closed conversation."""
        return_to_ai(conversation, now=now)
        self.db.commit()

    def remember(self, customer: dict, scene: fixtures.Scene) -> None:
        """What a returning customer already has on the day the clinic opens."""
        db, history = self.db, customer["history"]
        for package in history.get("packages", []):
            service = self.service(package["service"])
            create_patient_package(
                db,
                workspace_id=self.workspace.id,
                patient_id=scene.patient.id,
                service_id=service.id,
                name=f"باقة {service.name}",
                sessions_purchased=package["sessions"],
                opening_sessions_remaining=package["left"],
                sale_price_minor=package["price"] * 100,
                amount_paid_minor=0,  # It was paid before the clinic used Linka.
                payment_method="unknown",
                created_by_user_id=self.user.id,
                purchased_at=local(f"{package['bought']} 12:00"),
                laser_device_key=self.device_for(service),
                laser_device_name=self.device["name"] if service.requires_laser_device else None,
            )
        if pulses := history.get("pulses"):
            create_patient_pulse_opening_balance(
                db,
                workspace_id=self.workspace.id,
                patient_id=scene.patient.id,
                device_key=self.device["key"],
                pulses_remaining=pulses,
                created_by_user_id=self.user.id,
            )
        for visit in history.get("visits", []):
            start = local(visit["at"])
            status = "completed" if start < self.clock.now else "pending"
            self._visit(scene.patient.id, visit, start, status)
        db.commit()

    def _visit(self, patient_id: UUID, visit: dict, start: datetime, status: str, end: datetime | None = None) -> None:
        service = self.service(visit["service"])
        end = end or start + timedelta(minutes=service.duration_minutes)
        device = self.device_for(service)
        self.db.add(
            Appointment(
                workspace_id=self.workspace.id,
                patient_id=patient_id,
                branch_id=self.branch(visit["branch"]).id,
                doctor_id=self.doctor(visit["doctor"]).id,
                service_id=service.id,
                status=status,
                source="staff",
                start_at=start,
                end_at=end,
                busy_start_at=start,
                busy_end_at=end,
                duration_minutes=int((end - start).total_seconds() // 60),
                price_minor=service.price_minor,
                currency="EGP",
                laser_device_key=device,
                laser_device_name=self.device["name"] if device else None,
                completed_at=end if status == "completed" else None,
            )
        )

    # ------------------------------------------------------------------ what happens by itself

    def happen(self, event: dict, saved_hours: list) -> list:
        """One event of the story. Returns the normal hours while Ramadan hours replace them."""
        db = self.db
        match event["kind"]:
            case "price":
                for slug, price in event["prices"].items():
                    service = self.service(slug)
                    service.price_minor = price * 100
                    for row in db.scalars(select(ServiceDevicePrice).filter_by(service_id=service.id)):
                        row.price_minor = price * 100
            case "block":
                for code in event["branches"]:
                    block = AvailabilityBlock(
                        workspace_id=self.workspace.id,
                        branch_id=self.branch(code).id,
                        start_at=local(event["from"]),
                        end_at=local(event["to"]),
                        scope="selected_resources" if "device" in event else "all_services",
                        reason=event["note"],
                        created_by_user_id=self.user.id,
                    )
                    db.add(block)
                    db.flush()
                    if "device" in event:
                        db.add(
                            AvailabilityBlockTarget(
                                workspace_id=self.workspace.id, availability_block_id=block.id,
                                target_key=f"device:{event['device']}",
                            )
                        )
            case "full":
                other = Patient(workspace_id=self.workspace.id, first_name="حجوزات تانية", status="active")
                db.add(other)
                db.flush()
                self._fill(other.id, event)
            case "doctor":
                self.doctor(event["doctor"]).booking_enabled = event["works"]
            case "offer":
                self._offer(event, active=event["active"])
            case "hours":
                saved_hours = self._ramadan() if event["ramadan"] else self._normal_hours(saved_hours)
        db.commit()
        return saved_hours

    def _fill(self, patient_id: UUID, event: dict) -> None:
        """Leave nothing free, around what customers booked before."""
        start, end = local(event["from"]), local(event["to"])
        mine = [Appointment.doctor_id == self.doctor(event["doctor"]).id]
        if device := self.device_for(self.service(event["service"])):
            mine.append(Appointment.laser_device_key == device)
        booked = self.db.scalars(
            select(Appointment)
            .where(
                Appointment.workspace_id == self.workspace.id, Appointment.status.in_(COMING), or_(*mine),
                Appointment.busy_start_at < end, Appointment.busy_end_at > start,
            )
            .order_by(Appointment.busy_start_at)
        ).all()
        for visit in booked:
            if visit.busy_start_at > start:
                self._visit(patient_id, event, start, "confirmed", visit.busy_start_at)
            start = max(start, visit.busy_end_at)
        if start < end:
            self._visit(patient_id, event, start, "confirmed", end)

    def _ramadan(self) -> list:
        """The branches open twice a day, and each doctor keeps one of the two shifts."""
        rules, saved = self.story["clinic"]["ramadan"], []
        late_from = time.fromisoformat(rules["late_from"])
        new: dict[tuple, None] = {}  # A doctor with two shifts on a day keeps one.
        for row in self.db.scalars(select(BranchWorkingHour).filter_by(workspace_id=self.workspace.id)):
            saved.append(["branch", None, str(row.branch_id), row.weekday, str(row.start_time), str(row.end_time)])
            for start, end in rules["friday_branches" if row.weekday == FRIDAY else "branches"]:
                new["branch", None, str(row.branch_id), row.weekday, start, end] = None
        for row in self.db.scalars(select(DoctorWorkingHour).filter_by(workspace_id=self.workspace.id)):
            kept = ["doctor", str(row.doctor_id), str(row.branch_id), row.weekday]
            saved.append([*kept, str(row.start_time), str(row.end_time)])
            new[(*kept, *rules["late_shift" if row.start_time >= late_from else "early_shift"])] = None
        self._write_hours(list(new))
        return saved

    def _normal_hours(self, saved: list) -> list:
        self._write_hours(saved)
        return []

    def _write_hours(self, rows: list) -> None:
        for model in (BranchWorkingHour, DoctorWorkingHour):
            self.db.execute(delete(model).where(model.workspace_id == self.workspace.id))
        for kind, doctor_id, branch_id, weekday, start, end in rows:
            hours = {
                "workspace_id": self.workspace.id, "branch_id": UUID(branch_id), "weekday": weekday,
                "start_time": time.fromisoformat(start), "end_time": time.fromisoformat(end),
            }
            self.db.add(
                BranchWorkingHour(**hours) if kind == "branch" else DoctorWorkingHour(doctor_id=UUID(doctor_id), **hours)
            )

    def visit_ends(self, visit: Appointment, *, missed: bool) -> str:
        """Reception closes the visit, and takes the session or the pulses it used."""
        db, note = self.db, "no show" if missed else "attended"
        if not missed:
            try:
                note += self._take(visit)
            except ValueError as exc:  # Too few pulses left, for example. The visit still took place.
                db.rollback()
                note += f", nothing deducted: {exc}"
        update_operational_status_operation(
            db, workspace_id=self.workspace.id, appointment_id=visit.id,
            target_status="no_show" if missed else "completed", changed_by_user_id=self.user.id, now=self.clock.now,
        )
        db.commit()
        return note

    def _take(self, visit: Appointment) -> str:
        db, work = self.db, {"workspace_id": self.workspace.id, "appointment_id": visit.id}
        owned = [row for row in list_linkable_packages(db, **work) if row["target"] == "primary"]
        if owned:
            link_existing_package_to_appointment(
                db, **work, patient_package_id=owned[0]["packages"][0].id, created_by_user_id=self.user.id
            )
            return ", one package session used"
        packs = select(PatientPulsePack.id).filter_by(patient_id=visit.patient_id, status="active").limit(1)
        if visit.laser_device_key is None or visit.patient_package_id is not None or db.scalar(packs) is None:
            return ""
        visit.laser_pulses_used = pulses = self.device["pulses_per_visit"]
        db.flush()
        checkout_appointment_pulses(
            db, **work, mode="use_balance", offer_id=None, changed_by_user_id=self.user.id, idempotency_key=None
        )
        return f", {pulses} pulses used"

    # ------------------------------------------------------------------- reception's own screen

    def visit_row(self, visit: Appointment) -> dict:
        return {
            "visit": str(visit.id)[:8],
            "service": self.db.get(Service, visit.service_id).name,
            "doctor": self.doctor_name(visit.doctor_id),
            "branch": self.db.get(Branch, visit.branch_id).name,
            "at": shown(visit.start_at),
            "status": visit.status,
            "note": visit.customer_note,
        }

    def packages_left(self, patient_id: UUID | None = None) -> list[dict]:
        """Counted here from the rows, not by the product's own sum, so that it can prove that sum wrong."""
        query = select(PatientPackage).filter_by(workspace_id=self.workspace.id).order_by(PatientPackage.purchased_at)
        if patient_id is not None:
            query = query.filter_by(patient_id=patient_id)
        rows = []
        for package in self.db.scalars(query):
            used = [
                usage.sessions_used
                for usage in self.db.scalars(select(PackageUsage).filter_by(patient_package_id=package.id))
                if usage.status != "released"
            ]
            opening = package.opening_sessions_remaining
            start = package.sessions_purchased if opening is None else opening
            rows.append({"package": package.name, "bought": package.sessions_purchased, "left": start - sum(used)})
        return rows

    def names(self) -> dict:
        """What reception picks from: the services with their price, the branches, the doctors and the offers."""
        services = {
            row.id: row for row in self.db.scalars(select(Service).filter_by(workspace_id=self.workspace.id, is_active=True))
        }
        branches = self.db.scalars(select(Branch).filter_by(workspace_id=self.workspace.id))
        offers = self.db.scalars(select(ServicePackageOffer).filter_by(workspace_id=self.workspace.id, is_active=True))
        return {
            "services": {row.slug: f"{row.name}: {row.price_minor // 100}" for row in services.values()},
            "branches": {row.code: row.name for row in branches},
            "doctors": {key: f"{first} {last}" for key, (first, last, _english) in fixtures.DOCTORS.items()},
            "offers": [
                {"service": services[row.service_id].slug, "sessions": row.sessions_count, "price": row.price_minor // 100}
                for row in offers
            ],
        }

    def screen(self, scene: fixtures.Scene) -> dict:
        """What the inbox shows about one customer, and nothing about the story."""
        db, conversation = self.db, scene.conversation
        handoff = get_active_handoff(db, workspace_id=self.workspace.id, conversation_id=conversation.id)
        messages = db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(SHOWN_MESSAGES)
        ).all()
        tasks = self.open_tasks(conversation)
        balances = list_patient_pulse_balances(db, workspace_id=self.workspace.id, patient_id=scene.patient.id)
        return {
            "customer": f"{scene.patient.first_name} {scene.patient.last_name}",
            "request": handoff and {
                "category": handoff.category, "priority": handoff.priority, "reason": handoff.reason,
                "since": shown(handoff.created_at), **(handoff.context_json or {}),
            },
            "messages": [
                {"from": row.sender_type, "at": shown(row.created_at), "text": row.content} for row in reversed(messages)
            ],
            "visits": [
                self.visit_row(visit)
                for visit in self.patient_visits(scene.patient.id, *COMING, "completed", "no_show", "cancelled")
            ],
            "packages": self.packages_left(scene.patient.id),
            "pulses": [balance.model_dump(mode="json") for balance in balances],
            "tasks": [{"title": task.title, "details": task.description} for task in tasks],
        }

    # --------------------------------------------------------------------- what reception does

    def work(self, scene: fixtures.Scene, kind: str, content) -> str:
        """One step of reception, through the product's own service. Returns what was done, in words."""
        act = getattr(self, f"_do_{kind}", None)
        if act is None:
            raise ReceptionProblem(f"unknown step: {kind}")
        try:
            done = act(scene, content)
        except KeyError as exc:
            self.db.rollback()
            raise ReceptionProblem(f"{kind} needs {exc}") from exc
        except (ValueError, PermissionError) as exc:
            self.db.rollback()
            raise ReceptionProblem(str(exc)) from exc
        self.db.commit()
        return done

    def is_a_fault(self, scene: fixtures.Scene) -> bool:
        """Whether reception got the conversation because the Agent failed, not because the customer needs a person."""
        handoff = get_active_handoff(self.db, workspace_id=self.workspace.id, conversation_id=scene.conversation.id)
        return handoff is not None and handoff.category == "agent_uncertain"

    def _claimed(self, scene: fixtures.Scene) -> HandoffRequest:
        handoff = get_active_handoff(
            self.db, workspace_id=self.workspace.id, conversation_id=scene.conversation.id, for_update=True
        )
        if handoff is None:
            raise ReceptionProblem("there is no open request in this conversation")
        if handoff.assigned_user_id is None:
            claim_handoff(self.db, handoff=handoff, conversation=scene.conversation, user=self.user)
        return handoff

    def _do_reply(self, scene, content) -> str:
        message = add_staff_reply(
            self.db, handoff=self._claimed(scene), conversation=scene.conversation, user=self.user, content=content
        )
        message.delivery_status = "delivered"  # WhatsApp says so in the real clinic.
        return f"wrote: {content}"

    def _do_resolve(self, scene, content) -> str:
        resolve_handoff(
            self.db,
            handoff=self._claimed(scene),
            conversation=scene.conversation,
            actor_user=self.user,
            resolution_note=content.get("note"),
            conversation_status_after=content["conversation"],
        )
        return f"resolved the request, conversation {content['conversation']}"

    def _visit_named(self, scene, content) -> Appointment:
        found = [
            visit for visit in self.patient_visits(scene.patient.id, *COMING) if str(visit.id).startswith(content["visit"])
        ]
        if len(found) != 1:
            raise ReceptionProblem(f"no coming visit {content['visit']}")
        return found[0]

    def _do_move(self, scene, content) -> str:
        moved, _previous = reschedule_appointment_operation(
            self.db,
            workspace=self.workspace,
            appointment_id=self._visit_named(scene, content).id,
            requested_start_at=local(f"{content['day']} {content['time']}"),
            changed_by_user_id=self.user.id,
            branch_id=self.branch(content["branch"]).id if "branch" in content else None,
            doctor_id=self.doctor(content["doctor"]).id if "doctor" in content else None,
            now=self.clock.now,
        )
        return f"moved the visit to {shown(moved.start_at)}"

    def _do_cancel(self, scene, content) -> str:
        cancel_appointment_operation(
            self.db,
            workspace=self.workspace,
            appointment_id=self._visit_named(scene, content).id,
            changed_by_user_id=self.user.id,
            reason=content.get("reason", "customer_request"),
            actor_is_admin=True,
            now=self.clock.now,
        )
        return "cancelled the visit"

    def _do_book(self, scene, content) -> str:
        patient = scene.patient
        if name := content.get("for"):  # The second of two people. They have no conversation of their own.
            patient = Patient(workspace_id=self.workspace.id, first_name=name, status="active")
            self.db.add(patient)
            self.db.flush()
        service = self.service(content["service"])
        booked = create_appointment_operation(
            self.db,
            workspace=self.workspace,
            patient_id=patient.id,
            branch_id=self.branch(content["branch"]).id,
            doctor_id=self.doctor(content["doctor"]).id,
            service_id=service.id,
            requested_start_at=local(f"{content['day']} {content['time']}"),
            created_by_user_id=self.user.id,
            laser_device_key=self.device_for(service),
            now=self.clock.now,
        )
        return f"booked {service.name} for {patient.first_name} on {shown(booked.start_at)}"

    def _do_sell_package(self, scene, content) -> str:
        service = self.service(content["service"])
        offer = self.db.scalars(
            select(ServicePackageOffer).filter_by(
                service_id=service.id, sessions_count=content["sessions"], is_active=True
            )
        ).one_or_none()
        if offer is None:
            raise ReceptionProblem("there is no such offer")
        purchase_package_offer(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=scene.patient.id,
            offer_id=offer.id,
            amount_paid_minor=offer.price_minor,
            payment_method="visa",
            created_by_user_id=self.user.id,
        )
        return f"sold a package of {offer.sessions_count} for {offer.price_minor // 100}"

    def _do_finish_task(self, scene, content) -> str:
        tasks = self.open_tasks(scene.conversation)
        if not tasks:
            raise ReceptionProblem("there is no open task")
        for task in tasks:
            update_crm_task(
                self.db, task=task, actor_user_id=self.user.id, actor_is_admin=True, updates={"status": "completed"}
            )
        return f"finished the task: {content}"

    def _do_look(self, scene, content) -> str:
        service = self.service(content["service"])
        _zone, slots = calculate_availability(
            self.db,
            self.workspace,
            self.branch(content["branch"]).id,
            service.id,
            date.fromisoformat(content["day"]),
            doctor_id=self.doctor(content["doctor"]).id if "doctor" in content else None,
            laser_device_key=self.device_for(service),
            now=self.clock.now,
        )
        times = [f"{slot.start_at.astimezone(CAIRO):%H:%M} {self.doctor_name(slot.doctor_id)}" for slot in slots]
        return f"free on {content['day']}: {', '.join(times) or 'nothing'}"

    # ------------------------------------------------------------------------- what must hold

    def check(self) -> dict:
        """Facts about the whole clinic at the end of a week. A person reads the lists."""
        overlaps = self.db.execute(
            text(
                "SELECT a.id, b.id FROM appointments a JOIN appointments b "
                "ON a.id < b.id AND b.workspace_id = a.workspace_id "
                "AND (a.doctor_id = b.doctor_id OR a.laser_device_key = b.laser_device_key) "
                "AND a.busy_start_at < b.busy_end_at AND b.busy_start_at < a.busy_end_at "
                "WHERE a.workspace_id = :clinic AND a.status IN ('pending', 'confirmed', 'completed') "
                "AND b.status IN ('pending', 'confirmed', 'completed')"
            ),
            {"clinic": self.workspace.id},
        ).all()
        outside = []
        for visit in self.db.scalars(
            select(Appointment).where(Appointment.workspace_id == self.workspace.id, Appointment.status.in_(COMING))
        ):
            if visit.start_at > self.clock.now and (why := self._cannot_happen(visit)):
                outside.append({**self.visit_row(visit), "why": why})
        waiting = self.db.scalars(
            select(HandoffRequest).where(
                HandoffRequest.workspace_id == self.workspace.id, HandoffRequest.status.in_(("pending", "claimed"))
            )
        )
        tasks = self.db.scalars(
            select(CRMTask).where(CRMTask.workspace_id == self.workspace.id, CRMTask.status == "pending")
        )
        packages = self.packages_left()
        return {
            "double_bookings": [[str(one)[:8], str(other)[:8]] for one, other in overlaps],
            "packages": packages,
            "packages_below_zero": [row for row in packages if row["left"] < 0],
            "visits_that_cannot_happen": outside,
            "open_requests": [
                {"customer": self._name(row.patient_id), "category": row.category, "status": row.status, "since": shown(row.created_at)}
                for row in waiting
            ],
            "open_tasks": [{"customer": self._name(row.patient_id), "title": row.title} for row in tasks],
        }

    def _name(self, patient_id: UUID) -> str:
        patient = self.db.get(Patient, patient_id)
        return " ".join(filter(None, (patient.first_name, patient.last_name)))

    def _cannot_happen(self, visit: Appointment) -> str | None:
        """A coming visit that the clinic's hours, a closed day or a broken device no longer allow."""
        start = visit.start_at.astimezone(CAIRO)
        for block in self.db.scalars(
            select(AvailabilityBlock).where(
                AvailabilityBlock.branch_id == visit.branch_id, AvailabilityBlock.start_at < visit.end_at,
                AvailabilityBlock.end_at > visit.start_at,
            )
        ):
            if block.scope == "all_services" or visit.laser_device_key:
                return block.reason
        for model, wanted in (
            (BranchWorkingHour, {"branch_id": visit.branch_id}),
            (DoctorWorkingHour, {"branch_id": visit.branch_id, "doctor_id": visit.doctor_id}),
        ):
            hours = self.db.scalars(select(model).filter_by(weekday=start.weekday(), **wanted)).all()
            # A session may end after closing (BL-A01), so only its start is judged.
            if not any(row.start_time <= start.time() <= row.end_time for row in hours):
                return f"outside the hours of the {model.__tablename__.split('_')[0]}"
        if not self.db.get(Doctor, visit.doctor_id).booking_enabled:
            return "the doctor is away"
        return None


def buttons(db: Session, conversation_id: UUID) -> list[tuple[UUID, UUID, UUID]]:
    """The buttons on the customer's screen, oldest first, as the runtime recorded them."""
    return list(
        db.execute(
            select(V3BookingProposalDisplay.id, V3BookingProposalDisplay.message_id, V3BookingProposalDisplay.proposal_id)
            .where(V3BookingProposalDisplay.conversation_id == conversation_id)
            .order_by(V3BookingProposalDisplay.displayed_at, V3BookingProposalDisplay.id)
        ).tuples()
    )
