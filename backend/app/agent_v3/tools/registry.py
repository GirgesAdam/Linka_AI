"""Closed dispatch table. No dynamic function or SQL names from model input."""

import hashlib
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.agent_v3.context import outbound_link, ref
from app.agent_v3.reply import (
    WEEKDAYS,
    ConfirmationButton,
    TrustedConfirmation,
    _money,
    eligible,
    epoch_key,
    sent_with_handoff,
)
from app.agent_v3.tools import find_availability_v3
from app.agent_v3.tools.branch_facts import branch_contact, branch_week
from app.agent_v3.tools.clinic_info import find_sections, has_general_text, services_with_text
from app.agent_v3.tools.schema_validation import load_contracts, validate_instance
from app.agent_v3.tools.staff_text import NEEDS_RECEPTION, SUPPORT_LABELS, without_references
from app.core.config import settings
from app.integrations.clinic.authority import (
    ClinicIntegrationAuthorityError,
    domain_authority_owner,
)
from app.integrations.clinic.registry import (
    ClinicAdapterConfigurationError,
    get_clinic_adapter,
)
from app.integrations.clinic.tia_database import TiaDatabaseClinicAdapter
from app.models.agent_v3_proposal import V3BookingProposal, V3BookingProposalDisplay
from app.models.appointment import Appointment
from app.models.appointment_additional_service import AppointmentAdditionalService
from app.models.branch import Branch
from app.models.clinic_integration import ClinicIntegration
from app.models.clinic_inventory import ClinicLaserDevice
from app.models.conversation import Conversation
from app.models.crm_task import CRMTask
from app.models.doctor import Doctor
from app.models.doctor_branch import DoctorBranch
from app.models.doctor_service import DoctorService
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.patient_package import PatientPackage
from app.models.service import Service
from app.models.service_package_offer import ServicePackageOffer
from app.models.staff import Staff
from app.models.working_hours import BranchWorkingHour
from app.services.activity import record_activity_event
from app.services.appointment_commerce import AppointmentCommerceError, add_additional_service
from app.services.appointment_confirmation import can_customer_confirm_appointment
from app.services.appointment_creation import create_appointment_operation
from app.services.appointment_operations import (
    AppointmentOperationError,
    confirm_appointment_operation,
)
from app.services.booking import resolve_timezone
from app.services.campaign_attribution import record_direct_campaign_booking_conversion
from app.services.clinic_knowledge_base import (
    SINGLE_KNOWLEDGE_TITLE,
    read_runtime_knowledge_text,
)
from app.services.conversation_ownership import lock_conversation_ownership
from app.services.crm_tasks import create_crm_task
from app.services.device_resolution import choose_device, compatible_devices, device_reference
from app.services.handoffs import create_handoff, reason_for_agent, task_after_return
from app.services.patient_packages import list_patient_packages
from app.services.pulse_billing import (
    list_patient_pulse_balances,
    list_patient_pulse_packs,
    list_pulse_billing_settings,
    list_pulse_pack_offers,
)

CONTRACTS = {t["name"]: t for t in load_contracts()["tools"]}
READ = {
    "get_customer_context",
    "search_clinic_knowledge",
    "quote_services",
    "find_availability",
    "list_appointments",
    "get_package_status",
    "get_request_status",
}
PLAN = {"plan_booking"}
PROPOSAL_WRITES = {"execute_proposal"}
INDEPENDENT_WRITES = {
    "confirm_attendance",
    "create_support_request",
    "record_contact_preference",
}
HANDOFF = "handoff_to_reception"
SEARCH_TOPICS = {"service": "services", "device": "devices", "doctor": "doctors", "branch": "branches"}
# UTF-8 bytes of catalog names in the model context. About 100 names.
MAX_CATALOG_BYTES = 8_000
TOOL_TIERS = {
    **{name: "read" for name in READ},
    "plan_booking": "plan",
    "execute_proposal": "write_high",
    **{name: "write_medium" for name in INDEPENDENT_WRITES},
    HANDOFF: "safety_handoff",
}


# BL IN-02: these never read or change clinic source data, so they stay
# available when the clinic source cannot be used. Everything else is checked.
SOURCE_INDEPENDENT = frozenset({
    "get_request_status",
    "create_support_request",
    "record_contact_preference",
    HANDOFF,
})
# BL IN-06/IN-08: these need Linka to own the appointments domain. Listing is one of
# them because the reply can state its dates, and a copied calendar may be out of date.
APPOINTMENT_AUTHORITY = frozenset({
    "list_appointments",
    "find_availability",
    "plan_booking",
    "execute_proposal",
    "confirm_attendance",
})

# BL I5: only recorded attendance proves a visit. New check-in and in-progress
# transitions are no longer written, but older rows still carry them.
ATTENDED_STATUSES = frozenset({"completed", "checked_in", "in_progress"})
# historical_import stores every visit on the clinic's primary branch, so an
# imported row does not show which branch the customer attended.
IMPORTED_VISIT_PREFIX = "historical:"


# RD-16: said beside the facts it is about, because an hour was offered from them alone.
NOT_A_FREE_TIME = "This does not show any free day or hour. Only find_availability does."
# A summary holds 1200 characters.
MAX_LISTED_SERVICES = 600
MAX_SUMMARY = 1200  # What the contract takes.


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


def patient_inbounds(workspace_id, conversation_id):
    return select(Message).filter_by(
        workspace_id=workspace_id, conversation_id=conversation_id,
        sender_type="patient", direction="inbound", delivery_status="received",
    )


def inbound_fingerprint(ids):
    # Arrival order can differ from message timestamps. Bind the set, without text.
    return _fingerprint(sorted(str(value) for value in ids))


def _strip_price_fields(value):
    if isinstance(value, dict):
        return {key: _strip_price_fields(child) for key, child in value.items() if key != "price_minor"}
    if isinstance(value, list):
        return [_strip_price_fields(child) for child in value]
    return value


def clock_text(value):
    """A spoken clock with its stated period as HH:MM. Anything else stays as it is."""
    if not isinstance(value, dict) or value.get("kind") != "exact" or value.get("period") not in {"am", "pm"}:
        return value
    hour = value["hour"] % 12 + (12 if value["period"] == "pm" else 0)
    return f"{hour:02d}:{value['minute']:02d}"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class UnknownReference(KeyError):
    """A reference that is not in this clinic's active catalog."""


class OwnershipLost(Exception):
    """Stop this turn without triggering failure recovery."""


def owns_turn(db, workspace_id, conversation_id, patient_id, epoch, inbound, now, *, write):
    # Never take a dependent row lock through autoflush before the conversation.
    active = select(Patient.id).filter_by(workspace_id=workspace_id, id=patient_id, status="active")
    with db.no_autoflush:
        if write:
            current = lock_conversation_ownership(
                db, workspace_id=workspace_id, conversation_id=conversation_id
            )
            if current is None or db.scalar(active) is None:
                return False
        else:
            current = db.scalar(
                select(Conversation)
                .filter_by(workspace_id=workspace_id, id=conversation_id)
                .where(active.exists())
                .execution_options(populate_existing=True)
            )
        return (
            current is not None
            and current.patient_id == patient_id
            and eligible(current, epoch, inbound, now)
            and not (
                current.agent_processing_token
                and current.agent_processing_lease_expires_at
                and current.agent_processing_lease_expires_at > now
            )
        )


# What the model reads when it plans a time that no lookup of an exact time has confirmed.
_LOOK_UP_FIRST = (
    "Call find_availability first for one of these services, with the same branch, device, doctor and date and "
    "with this exact time as requested_time. Free windows are not enough. Then call plan_booking again."
)


def _same_booking(terms, other):
    """Whether two proposals are the same visit to the customer. A doctor counts only when named."""

    def visit(of):
        lines = of.get("items") or [of]
        services = sorted((line["service_ref"], line.get("device_ref") or "") for line in lines)
        doctor = of["doctor_ref"] if of.get("doctor_named_by_customer") else None
        return services, of["branch_ref"], doctor, of["local_date"], of["local_time"]

    return visit(terms) == visit(other)


def waiting_proposal(db, c, now):
    """The booking details that the customer was shown last and has not confirmed, or None.

    A change of the request replaces or retires them, and so does the end of its task. Planning
    the same visit again does not: the new plan replaces the row, and the customer still saw
    this booking and confirmed nothing.
    """
    from app.agent_v3.tasks import Task

    proposal = db.scalars(
        select(V3BookingProposal)
        .join(V3BookingProposalDisplay, V3BookingProposalDisplay.proposal_id == V3BookingProposal.id)
        .join(Task, Task.id == V3BookingProposal.task_id)
        .where(
            V3BookingProposal.workspace_id == c.workspace_id,
            V3BookingProposal.conversation_id == c.id,
            V3BookingProposal.patient_id == c.patient_id,
            V3BookingProposal.status.in_(("ready_for_approval", "superseded")),
            Task.status == "open",
            Task.last_activity > now - timedelta(hours=settings.agent_v3_task_ttl_hours),
        )
        .order_by(V3BookingProposalDisplay.displayed_at.desc(), V3BookingProposal.id.desc())
        .limit(1)
    ).first()
    if (
        proposal is None
        or proposal.terms.get("ownership_epoch") != epoch_key(c.ownership_changed_at)
        or datetime.fromisoformat(proposal.terms["start_at"]) <= now
    ):
        return None
    if proposal.status == "superseded":
        replaced_by = db.scalars(
            select(V3BookingProposal).where(
                V3BookingProposal.workspace_id == c.workspace_id,
                V3BookingProposal.conversation_id == c.id,
                V3BookingProposal.task_id == proposal.task_id,
                V3BookingProposal.status == "ready_for_approval",
            )
        ).first()
        if replaced_by is None or not _same_booking(proposal.terms, replaced_by.terms):
            return None
    return proposal


def waiting_booking_note(proposal):
    """For reception: a question about a booking that was only shown reads as a booking otherwise."""
    if proposal is None:
        return None
    terms = proposal.terms
    # True also when the customer has turned the booking down in words since.
    services = " + ".join(line["service_name"] for line in terms.get("items") or [terms])
    day = date.fromisoformat(terms["local_date"])
    note = (
        f"اتعرض على العميل حجز وما اتأكدش: {services}، {terms['branch_name']}، "
        f"يوم {WEEKDAYS['ar'][day.weekday()]} {day:%d/%m/%Y} الساعة {terms['local_time']}"
    )
    return f"{note}، مع {terms['doctor_name']}." if terms.get("doctor_name") else f"{note}."


def plan_again(terms, task):
    """The plan_booking arguments that lead to these terms. Every term is checked again.

    The task keeps the devices that the customer chose and the backend derives the others.
    Only a visit with several services does not save the device of the task's own service.
    A doctor that the backend picked is picked again. A doctor that the customer named stays.
    """
    keep_doctor = terms.get("doctor_named_by_customer", True)
    own = task.entities.get("service_ref") if terms.get("items") else None
    return dict(
        service_items=[
            dict(
                service_ref=line["service_ref"],
                device_ref=line["device_ref"] if line["service_ref"] == own else None,
                doctor_preference_ref=terms["doctor_ref"] if keep_doctor else None,
            )
            for line in terms.get("items") or [terms]
        ],
        branch_ref=terms["branch_ref"],
        requested_date=terms["local_date"],
        requested_time=terms["local_time"],
        customer_note=terms.get("customer_note"),
    )


class Gate:
    def __init__(self, db, workspace, c, patient, now, inbound=None, *, confirmation=None):
        self.db, self.workspace, self.c, self.patient, self.now = db, workspace, c, patient, now
        self.inbound = inbound
        self.confirmation = confirmation
        self.epoch = c.ownership_changed_at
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
        self.waiting = waiting_proposal(db, c, now)
        # What the customer reads with a handoff. The runtime knows it before the tool runs.
        self.sent_with_handoff = sent_with_handoff([])
        self.packages = {
            ref("package", package): package
            for package in db.scalars(
                select(PatientPackage).where(
                    PatientPackage.workspace_id == workspace.id,
                    PatientPackage.patient_id == patient.id,
                )
            )
        }

    def _authorize_write(self):
        if not owns_turn(
            self.db, self.workspace.id, self.c.id, self.patient.id,
            self.epoch, self.inbound, self.now, write=True,
        ):
            raise OwnershipLost
        # Direct Gate callers must supply the persisted patient inbound, too.
        message = self.db.scalar(
            select(Message).filter_by(
                id=self.inbound.id, workspace_id=self.workspace.id, conversation_id=self.c.id,
                sender_type="patient", direction="inbound", delivery_status="received",
            ).execution_options(populate_existing=True)
        )
        if message is None or not eligible(self.c, self.epoch, message, self.now):
            raise OwnershipLost

    def resolve(self, kind, key):
        if key is None:
            return None
        if key not in self.catalog[kind]:
            raise UnknownReference(kind)
        return self.catalog[kind][key]

    def _name(self, kind, key):
        return self.names[key] if kind == "doctor" else self.catalog[kind][key].name

    def _record_name(self, key):
        """How reception calls the record behind a reference, or None."""
        for kind, rows in self.catalog.items():
            if key in rows:
                return self._name(kind, key)
        if key in self.packages:
            return self.packages[key].name
        if key in self.appointments:
            appointment = self.appointments[key]
            zone = resolve_timezone(self.workspace, self.db.get(Branch, appointment.branch_id))
            return f"ميعاد يوم {appointment.start_at.astimezone(zone):%d/%m/%Y}"
        return None

    def _staff_text(self, text):
        return without_references(text, self._record_name)

    def catalog_names(self, budget=MAX_CATALOG_BYTES):
        """Active names with their references, for the model to match the customer's words.

        Understanding "الهيدرافيشل" or "HydraFacial" belongs to the model (CORE-02), so it
        gets the real names. A kind that does not fit is left out whole and named in
        search_only. A partial list would read as complete.
        """
        if self._source_refusal("search_clinic_knowledge"):
            # Another system owns the catalog, so Linka's copy is not shown (IN-02).
            return dict(search_only=[*SEARCH_TOPICS.values()])
        listed, search_only = {}, []
        for kind in ("branch", "device", "doctor", "service"):
            topic = SEARCH_TOPICS[kind]
            names = {key: self._name(kind, key) for key in self.catalog[kind]}
            size = len(json.dumps(names, ensure_ascii=False).encode())
            if size > budget:
                search_only.append(topic)
                continue
            budget -= size
            listed[topic] = dict(sorted(names.items(), key=lambda item: item[1]))
        if "services" in listed and (written := self._clinic_text_to_search()):
            if written["services"] and len(json.dumps(written, ensure_ascii=False).encode()) > budget:
                written["services"] = "too many to list"
            listed["clinic_text_to_search"] = written
        return dict(**listed, search_only=search_only)

    def execute(self, call):
        name, args = call.name, call.arguments
        contract = CONTRACTS.get(name)
        if contract is None:
            raise ValueError("tool_not_supported")
        expected_tier = TOOL_TIERS.get(name)
        if expected_tier is None:
            rejected = envelope(None, "not_supported", error_code="tool_not_supported")
            validate_instance(rejected, contract["result_schema"])
            return rejected
        validate_instance(args, contract["input_schema"])
        if (
            contract["risk_tier"] != expected_tier
            or not contract["capability_ids"]
            or not contract["business_logic_refs"]
        ):
            raise ValueError("invalid registration")
        try:
            result = self._source_refusal(name) or getattr(self, name)(**args)
        except UnknownReference as exc:
            # Nothing ran. An invented reference and another clinic's read the same.
            # A read or a plan may be corrected and tried again. A write may not.
            if name not in READ | PLAN:
                raise
            result = envelope(
                None,
                "not_found",
                error_code="reference_not_found",
                error_message=f"This {exc.args[0]} reference does not exist. Copy one from the context or a tool result.",
                summary="The reference is unknown, so nothing was checked.",
            )
        validate_instance(result, contract["result_schema"])
        return result

    def _source_refusal(self, name):
        """Hand off when Linka's own tables are not the authorized source (E-T12 to E-T14)."""
        if name in SOURCE_INDEPENDENT:
            return None
        # Refresh first: ownership can change between display and confirmation.
        with self.db.no_autoflush:
            integration = self.db.get(ClinicIntegration, self.workspace.id, populate_existing=True)
        try:
            adapter = get_clinic_adapter(db=self.db, workspace=self.workspace)
            local = getattr(adapter, "native_delegate", adapter)
            if not isinstance(local, TiaDatabaseClinicAdapter):
                code = "clinic_source_not_local"
            elif (
                name in APPOINTMENT_AUTHORITY
                and integration is not None
                and domain_authority_owner(integration, "appointments") != "tia"
            ):
                code = "appointments_owned_externally"
            else:
                return None
        except ClinicAdapterConfigurationError:
            code = "clinic_source_unavailable"
        except ClinicIntegrationAuthorityError:
            code = "clinic_authority_invalid"
        return envelope(
            None,
            "handoff_required",
            error_code=code,
            summary="Linka cannot verify or change this in the clinic's own system. Hand off to reception.",
        )

    def _payments_are_local(self):
        integration = self.db.get(ClinicIntegration, self.workspace.id)
        return integration is None or domain_authority_owner(integration, "payments") == "tia"

    def _branch_facts(self, query, topic, limit):
        """Address and phone, or weekly hours, of the named branch or of every branch."""
        wanted = query.strip().casefold()
        branches = list(self.catalog["branch"].items())
        rows = (
            branches
            if wanted == "all"
            # A full name can be part of a longer one, and then only the full name is meant.
            else [row for row in branches if row[1].name.strip().casefold() == wanted]
            or [row for row in branches if wanted in row[1].name.casefold()]
        )
        rows = sorted(rows, key=lambda row: (len(row[1].name), row[1].name))
        if len(rows) > limit:
            # A partial list would read as complete.
            return envelope(
                None,
                "needs_clarification",
                error_code="branch_required",
                summary="More branches match than the limit. Raise the limit or ask which branch the customer means.",
            )
        language = self.patient.preferred_language
        if topic == "branches":
            found = [(key, "branch", branch, branch_contact(branch, language)) for key, branch in rows]
        else:
            hours = {}
            for row in self.db.scalars(
                select(BranchWorkingHour).where(
                    BranchWorkingHour.workspace_id == self.workspace.id,
                    BranchWorkingHour.branch_id.in_([branch.id for _key, branch in rows]),
                )
            ):
                hours.setdefault(row.branch_id, []).append(row)
            found = [
                (key, "hours", branch, branch_week(branch, hours.get(branch.id), language)) for key, branch in rows
            ]
        # Never cut a fact short, and never offer text that imitates a reply placeholder.
        # A branch with nothing to state keeps its name, so that no list reads as complete.
        return envelope(
            dict(
                items=[
                    dict(
                        ref=key,
                        kind=kind,
                        name=branch.name[:160],
                        summary=text
                        if text and len(text) <= 1000 and "{{" not in text and "}}" not in text
                        else branch.name,
                    )
                    for key, kind, branch, text in found
                ]
            )
        )

    def search_clinic_knowledge(self, query, topic, limit):
        if topic in {"branches", "hours"}:
            return self._branch_facts(query, topic, limit)
        matches = []
        for kind, rows in self.catalog.items():
            if topic not in (None, "general", SEARCH_TOPICS[kind]):
                continue
            for key in rows:
                name = self._name(kind, key)
                if query.casefold() in name.casefold():
                    matches.append(dict(ref=key, kind=kind, name=name, summary=name))
        matches.sort(key=lambda m: (len(m["name"]), m["name"]))
        if topic == "doctors" and not matches:
            return self._doctors_by_service(query, limit)
        texts, held_back = self._clinic_text(query, topic)
        # Keep room for the approved text when many catalog names match.
        matches = matches[: max(1, limit - len(texts))]
        for match in matches:
            if match["kind"] == "doctor":
                match["summary"] = self._doctor_summary(match["ref"])
        doctors = any(match["kind"] == "doctor" for match in matches)
        return envelope(dict(items=(matches + texts)[:limit]), summary=NOT_A_FREE_TIME if doctors else held_back)

    def _doctors_by_service(self, query, limit):
        """KN-09: every doctor who takes bookings for the named service, in name order and never ranked."""
        wanted = query.strip().casefold()
        services = list(self.catalog["service"].values())
        # A full name can be part of a longer one, and then only the full name is meant.
        named = [row for row in services if row.name.strip().casefold() == wanted] or [
            row for row in services if wanted in row.name.casefold()
        ]
        done = {}
        for doctor_id, name in self.db.execute(
            select(DoctorService.doctor_id, Service.name)
            .join(Service, Service.id == DoctorService.service_id)
            .where(
                DoctorService.workspace_id == self.workspace.id,
                DoctorService.service_id.in_([row.id for row in named]),
                DoctorService.is_active.is_(True),
            )
            .order_by(Service.name)
        ):
            key = self.ids["doctor"].get(doctor_id)
            if key and self.catalog["doctor"][key].booking_enabled:
                done.setdefault(key, []).append(name)
        found = sorted(done, key=lambda key: (self.names[key], key))
        items = [
            dict(ref=key, kind="doctor", name=self.names[key], summary=self._doctor_summary(key, done[key]))
            for key in found[:limit]
        ]
        summary = NOT_A_FREE_TIME
        if len(found) > len(items):
            # A short list would read as complete.
            summary = f"{len(found)} doctors match and only {len(items)} are listed. Raise the limit, or say that there are others. {NOT_A_FREE_TIME}"
        elif not named:
            summary = "No doctor and no service has this name. Use the exact name from context.catalog."
        elif not found:
            summary = "No doctor takes bookings for this service."
        return envelope(dict(items=items), summary=summary)

    def _clinic_text_to_search(self):
        """What the clinic wrote about, without the text. A name alone does not say that an answer exists."""
        content = read_runtime_knowledge_text(self.db, workspace_id=self.workspace.id)
        if not content:
            return None
        names = self._every_service_name()
        # Beside the services, because a list of them alone would read as all that the clinic wrote.
        written = dict(services=self._services_with_text(content, names), general=has_general_text(content, names))
        return written if any(written.values()) else None

    def _every_service_name(self):
        """Inactive services too, so that their text never reads as general text."""
        return self.db.scalars(select(Service.name).where(Service.workspace_id == self.workspace.id)).all()

    def _services_with_text(self, content, names, query=""):
        """The active services that have their own text and that this query did not reach."""
        active = {row.name for row in self.catalog["service"].values()}
        return sorted(active.intersection(services_with_text(content, names, query)))

    def _clinic_text(self, query, topic):
        """The clinic's own text for this query, and what to say about text that it could not reach."""
        if topic not in (None, "general", "policies", "services"):
            return [], None
        content = read_runtime_knowledge_text(self.db, workspace_id=self.workspace.id)
        if not content:
            return [], None
        names = self._every_service_name()
        found = [
            dict(
                ref="info_" + hashlib.sha256(f"{section.heading}\n{section.body}".encode()).hexdigest()[:16],
                kind="clinic_info",
                name=section.heading or SINGLE_KNOWLEDGE_TITLE,
                summary=section.body,
            )
            for section in find_sections(content, names, query)
        ]
        theirs = [] if found else self._services_with_text(content, names, query)
        if not theirs:
            return found, None
        # An empty result would read as "the clinic has no such text".
        listed = ", ".join(theirs)
        if len(listed) > MAX_LISTED_SERVICES:
            listed = "some of those in context.catalog"
        return found, (
            "No clinic text was found for these words. The text of a service is found only by its exact name."
            f" Services that have their own text: {listed}. If the question is about one of them, search again"
            " with its exact name. The text of one service never answers for another."
        )

    def _doctor_summary(self, key, searched=()):
        """Specialization, branches and offered services only: no biography, contact or ranking."""
        doctor = self.catalog["doctor"][key]
        services = self.db.scalars(
            select(Service.name)
            .join(DoctorService, DoctorService.service_id == Service.id)
            .where(
                DoctorService.workspace_id == self.workspace.id,
                DoctorService.doctor_id == doctor.id,
                DoctorService.is_active.is_(True),
                Service.is_active.is_(True),
            )
            .order_by(Service.name)
        ).all()
        parts = [self.names[key]]
        if searched:
            # First, because a long list of services is cut at the end.
            parts.append("Does the searched service: " + ", ".join(searched))
        if doctor.specialization:
            parts.append(f"Specialization: {doctor.specialization}")
        branches = self.db.scalars(
            select(Branch.name)
            .join(DoctorBranch, DoctorBranch.branch_id == Branch.id)
            .where(
                DoctorBranch.workspace_id == self.workspace.id,
                DoctorBranch.doctor_id == doctor.id,
                DoctorBranch.is_active.is_(True),
                Branch.is_active.is_(True),
            )
            .order_by(Branch.name)
        ).all()
        # Before the services, because a long list of services is cut at the end.
        parts.append("Branches: " + (", ".join(branches) or "none"))
        if services:
            parts.append("Services: " + ", ".join(services))
        return "\n".join(parts)[:1000]

    def _package_coverage(self, service, device, appointment_start):
        if appointment_start is None:
            return "unknown"
        packages = list_patient_packages(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=self.patient.id,
            service_id=service.id,
            usable_only=True,
            on_date=appointment_start.date(),
        )
        device_key = getattr(device, "device_key", None)
        for package in packages:
            if package.laser_device_key is not None and package.laser_device_key != device_key:
                continue
            if _as_utc(package.purchased_at) > _as_utc(appointment_start):
                continue
            return "covered"
        return "not_covered"

    def _has_package(self, service):
        """BL-A16: only the owner of a usable package for this service hears about the package check."""
        return bool(
            list_patient_packages(
                self.db,
                workspace_id=self.workspace.id,
                patient_id=self.patient.id,
                service_id=service.id,
                usable_only=True,
                on_date=self.now.astimezone(ZoneInfo(self.workspace.timezone)).date(),
            )
        )

    def _package_device_keys(self, service, on_date, appointment_start=None):
        """Device keys of the customer's usable packages for this service.

        BL-A13 (owner decision 2026-12-15): when the customer owns an eligible
        package that is tied to a specific device, the agent offers that device
        first instead of listing every compatible device and its price. Payment
        status does not matter (OD-17); deduction stays with reception (BL-A02).
        Returns an empty set when no package applies, and None when a usable
        package covers any device (there is then no single device to prefer).
        """
        keys = set()
        for package in list_patient_packages(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=self.patient.id,
            service_id=service.id,
            usable_only=True,
            on_date=on_date,
        ):
            if appointment_start is not None and _as_utc(package.purchased_at) > _as_utc(appointment_start):
                continue
            if package.laser_device_key is None:
                return None
            keys.add(package.laser_device_key)
        return keys

    def _preferred_package_device(self, service, branch, requested_date, appointment_start=None):
        """The single compatible device the customer's package is tied to, if any."""
        if service is None or branch is None or not service.requires_laser_device:
            return None
        on_date = None
        if isinstance(requested_date, str):
            try:
                on_date = date.fromisoformat(requested_date)
            except ValueError:
                on_date = None
        if on_date is None:
            on_date = self.now.astimezone(ZoneInfo(self.workspace.timezone)).date()
        keys = self._package_device_keys(service, on_date, appointment_start)
        if not keys or len(keys) != 1:
            return None
        (key,) = keys
        for candidate, _price in compatible_devices(self.db, service, branch):
            if candidate.device_key == key:
                return candidate
        return None

    def quote_services(
        self, branch_ref, items, requested_date=None, requested_time=None, package_device_declined=False
    ):
        branch = self.resolve("branch", branch_ref)
        if branch_ref is not None and branch is None:
            return envelope(None, "not_found", error_code="branch_not_found")
        quote_start = None
        requested_time = clock_text(requested_time)
        if isinstance(requested_time, dict):
            # Never guess the period, and never price a session whose coverage it could change.
            return envelope(
                None,
                "needs_clarification",
                error_code="exact_date_and_time_required",
                summary="Send the exact HH:MM that find_availability resolved, or null when the time is unknown.",
            )
        if requested_date is not None and requested_time is not None:
            zone = resolve_timezone(self.workspace, branch)
            quote_start = datetime.combine(
                date.fromisoformat(requested_date),
                time.fromisoformat(requested_time),
                tzinfo=zone,
            )

        quotes = []
        for item in items:
            service = self.resolve("service", item["service_ref"])
            if service is None:
                return envelope(None, "not_found", error_code="service_not_found")
            device = self.resolve("device", item["device_ref"])
            doctor = self.resolve("doctor", item["doctor_ref"])
            if item["device_ref"] is not None and device is None:
                return envelope(None, "not_found", error_code="device_not_found")
            if item["doctor_ref"] is not None and doctor is None:
                return envelope(None, "not_found", error_code="doctor_not_found")

            candidates = [(None, service)]
            if service.requires_laser_device:
                # A device price belongs to the clinic and not to a branch, so any active branch reads it.
                anywhere = branch or next(iter(self.catalog["branch"].values()), None)
                if anywhere is None:
                    return envelope(None, "needs_clarification", error_code="branch_required")
                preferred = (
                    self._preferred_package_device(service, anywhere, requested_date, quote_start)
                    if device is None
                    else None
                )
                # BL-A13: with no explicit device, quote only the package device;
                # after the customer declines it, quote every other device.
                declined = preferred if package_device_declined else None
                wanted = device or (None if package_device_declined else preferred)
                candidates = [
                    (device_reference(candidate_device), candidate_price)
                    for candidate_device, candidate_price in compatible_devices(self.db, service, anywhere)
                    if (wanted is None or candidate_device.id == wanted.id)
                    and (declined is None or candidate_device.id != declined.id)
                ]
            elif device is not None:
                return envelope(None, "conflict", error_code="unexpected_device")

            if not candidates:
                return envelope(None, "not_available", error_code="service_device_not_available")

            active_offers = list(
                self.db.scalars(
                    select(ServicePackageOffer).where(
                        ServicePackageOffer.workspace_id == self.workspace.id,
                        ServicePackageOffer.service_id == service.id,
                        ServicePackageOffer.is_active.is_(True),
                    )
                ).all()
            )
            has_package = self._has_package(service)
            for device_ref_value, price in candidates:
                selected_device = self.resolve("device", device_ref_value)
                coverage = self._package_coverage(service, selected_device, quote_start)
                price_minor = getattr(price, "price_minor", None)
                if price_minor is None and coverage != "covered":
                    return envelope(
                        None,
                        "not_available",
                        error_code="verified_price_unavailable",
                        summary="A verified standalone price is not available for this service/device.",
                    )
                has_offer = any(
                    offer.device_key is None
                    or selected_device is None
                    or offer.device_key == selected_device.device_key
                    for offer in active_offers
                )
                quotes.append(
                    dict(
                        service_ref=item["service_ref"],
                        service_name=service.name,
                        device_ref=device_ref_value,
                        doctor_ref=item["doctor_ref"],
                        price_minor=None if coverage == "covered" else int(price_minor),
                        currency=price.currency,
                        duration_minutes=int(price.duration_minutes),
                        package_coverage=coverage,
                        customer_has_package=has_package or coverage == "covered",
                        has_active_package_offer=has_offer,
                    )
                )
        priced = {quote["service_ref"] for quote in quotes}
        notes = [note for key in dict.fromkeys(quote["service_ref"] for quote in quotes) if (note := self._narrower(key, priced))]
        summary = " ".join([NOT_A_FREE_TIME, *notes])[:MAX_SUMMARY]
        result = envelope(dict(quotes=quotes[:10], quoted_at=self.now.isoformat()), summary=summary)
        if settings.agent_v3_model_writes_numbers:
            # The amount as a customer reads it, so that the model copies it and divides nothing.
            pounds = "EGP" if self.patient.preferred_language == "en" else "جنيه"
            result["customer_visible"]["facts"] = [
                dict(
                    label=" - ".join(filter(None, [quote["service_name"], quote["device_ref"] and self._name("device", quote["device_ref"])]))[:80],
                    value=f"{_money(quote['price_minor'])} {pounds}",
                )
                for quote in quotes[:10]
                if quote["price_minor"] is not None and quote["currency"] == "EGP"
            ]
        return result

    def _narrower(self, service_ref, beside=()):
        """What the model reads when the clinic also lists narrower services under the name of this one.

        «ليزر - وجه» stands under «ليزر». Only the clinic's own names are compared here. Which one the
        customer means stays with the model (CORE-02), and nothing is refused.
        """
        own = self._name("service", service_ref)
        under = {
            key: name for key, name in ((key, row.name) for key, row in self.catalog["service"].items())
            if re.match(rf"{re.escape(own)}\s*[-–—:(]", name)
        }
        if not under or under.keys() & set(beside):
            return None  # Quoted together, they are a choice that the model has seen.
        listed = ", ".join(sorted(under.values()))
        if len(listed) > MAX_LISTED_SERVICES:
            listed = "those in context.catalog that begin with this name"
        return (
            f"This is only for «{own}» as a whole. The clinic lists narrower services under this name, each with its own"
            f" price and length: {listed}. When the customer named one of them, this is not the answer: use that one."
        )

    def _named_doctor_refusal(self, doctor, branch, service, args):
        """DR-01: a doctor who never does the service must not read as a busy one."""
        if doctor is None or not doctor.booking_enabled or (branch is None and args["branch_ref"] is not None):
            return None
        does_it = [
            row
            for row in self.catalog["branch"].values()
            if args["doctor_ref"] in self._common_doctor_refs(row, [service])
        ]
        if branch in does_it or (branch is None and does_it):
            return None
        if does_it:
            names = ", ".join(row.name[:60] for row in does_it[:2])
            more = " and other branches" if len(does_it) > 2 else ""
            return envelope(
                None,
                "not_available",
                error_code="named_doctor_only_at_other_branch",
                summary=f"This doctor does not take this service at this branch, but does at: {names}{more}. "
                "Say so and ask which the customer prefers, the doctor or the branch.",
            )
        return envelope(
            None,
            "not_available",
            error_code="named_doctor_does_not_do_service",
            summary="This doctor takes no bookings for this service on any date or time. Say so. Do not offer "
            "another time with this doctor, and never substitute another doctor silently.",
        )

    def _find_availability(self, package_device_declined=False, **args):
        objects = {kind: self.resolve(kind, args[kind + "_ref"]) for kind in self.catalog}
        if objects["service"] is None:
            return envelope(None, "not_found", error_code="service_not_found")
        refusal = self._named_doctor_refusal(objects["doctor"], objects["branch"], objects["service"], args)
        if refusal is not None:
            return refusal
        preferred = None
        if objects["device"] is None and args.get("device_ref") is None:
            preferred = self._preferred_package_device(
                objects["service"], objects["branch"], args.get("requested_date")
            )
        # BL-A13: after a decline, leave the package device out of the choice.
        declined_key = getattr(preferred, "device_key", None) if package_device_declined else None
        return find_availability_v3(
            self.db,
            self.workspace,
            **args,
            reference_device_key=None if package_device_declined else getattr(preferred, "device_key", None),
            exclude_device_keys=frozenset({declined_key} - {None}),
            now=self.now,
            service_id=objects["service"].id,
            branch_id=getattr(objects["branch"], "id", None),
            doctor_id=getattr(objects["doctor"], "id", None),
            laser_device_key=getattr(objects["device"], "device_key", None),
            device_key_by_ref={key: device.device_key for key, device in self.catalog["device"].items()},
            branch_ref_by_id=self.ids["branch"],
            service_ref_by_id=self.ids["service"],
            doctor_ref_by_id=self.ids["doctor"],
        )

    def find_availability(self, **args):
        result = _strip_price_fields(self._find_availability(**args))
        shown = result["customer_visible"]
        if args["service_ref"] in self.catalog["service"] and (note := self._narrower(args["service_ref"])):
            shown["summary"] = f"{shown['summary']} {note}"[:MAX_SUMMARY]
        slots = (result["data"] or {}).get("available_slots") or []
        if doctors := dict.fromkeys(self._name("doctor", slot["doctor_ref"]) for slot in slots if slot["doctor_ref"] in self.names):
            # A slot gives the doctor by reference, and a reply says a name.
            shown["facts"] = [dict(label="Doctors free at this exact time", value=", ".join(doctors)[:500])]
        return result

    def list_appointments(self, scope, status=None, from_date=None, to_date=None, max_results=5):
        rows = []
        for key, appointment in self.appointments.items():
            if status and status != appointment.status:
                continue
            if scope == "upcoming" and (
                appointment.start_at < self.now
                or appointment.status not in ("pending", "confirmed")
            ):
                continue
            if scope == "past" and appointment.start_at >= self.now:
                continue
            branch = self.catalog["branch"].get(self.ids["branch"].get(appointment.branch_id))
            if branch is None:
                branch = self.db.scalar(
                    select(Branch).where(
                        Branch.workspace_id == self.workspace.id,
                        Branch.id == appointment.branch_id,
                    )
                )
            if branch is None:
                continue
            service = self.catalog["service"].get(self.ids["service"].get(appointment.service_id))
            if service is None:
                service = self.db.scalar(
                    select(Service).where(
                        Service.workspace_id == self.workspace.id,
                        Service.id == appointment.service_id,
                    )
                )
            if service is None:
                continue
            zone = resolve_timezone(self.workspace, branch)
            local = appointment.start_at.astimezone(zone)
            day = local.date().isoformat()
            if scope == "today" and local.date() != self.now.astimezone(zone).date():
                continue
            if (from_date and day < from_date) or (to_date and day > to_date):
                continue
            allowed_actions = []
            if appointment.status == "pending" and can_customer_confirm_appointment(
                self.db,
                workspace_id=self.workspace.id,
                branch_id=appointment.branch_id,
                start_at=appointment.start_at,
                now=self.now,
            ):
                allowed_actions = ["confirm_attendance"]
            rows.append(
                dict(
                    appointment_ref=key,
                    service_name=service.name,
                    doctor_name=self.names.get(self.ids["doctor"].get(appointment.doctor_id)),
                    branch_name=branch.name,
                    local_date=day,
                    local_start=local.strftime("%H:%M"),
                    status=appointment.status,
                    allowed_actions=allowed_actions,
                )
            )
        if scope == "past":
            rows.reverse()
        rows = rows[:max_results]
        services_by_id = {}
        for row in rows:
            visit = self.appointments[row["appointment_ref"]]
            row["services"] = [dict(service_name=row["service_name"], device_name=visit.laser_device_name)]
            services_by_id[visit.id] = row["services"]
        if services_by_id:
            line = AppointmentAdditionalService
            for item in self.db.scalars(
                select(line).where(
                    line.workspace_id == self.workspace.id, line.appointment_id.in_(services_by_id),
                ).order_by(line.created_at, line.id)
            ):
                services_by_id[item.appointment_id].append(
                    dict(service_name=item.service_name, device_name=item.laser_device_name)
                )
        return envelope(dict(appointments=rows, timezone=self.workspace.timezone))

    def _last_attended_branch(self):
        """OD-18/OD-23: branch of the latest attended visit, or None to make the Agent ask.

        An inactive branch also returns None. An older branch is never substituted
        and preferred_branch_id is not evidence of a visit.
        """
        visits = [
            row
            for row in self.appointments.values()
            if row.status in ATTENDED_STATUSES
            and not (row.idempotency_key or "").startswith(IMPORTED_VISIT_PREFIX)
        ]
        if not visits:
            return None
        key = self.ids["branch"].get(max(visits, key=lambda row: row.start_at).branch_id)
        if key is None:
            return None
        return dict(branch_ref=key, name=self.catalog["branch"][key].name[:120])

    def _last_requested_branch(self):
        """The branch of the newest booking request in this conversation, finished or not.

        It is not evidence of a visit. The Agent only asks about it by its name.
        """
        from app.agent_v3.tasks import Task

        entities = self.db.scalars(
            select(Task.entities)
            .where(Task.workspace_id == self.workspace.id, Task.conversation_id == self.c.id)
            .order_by(Task.last_activity.desc(), Task.id.desc())
        )
        key = next((row["branch_ref"] for row in entities if row.get("branch_ref")), None)
        if key not in self.catalog["branch"]:
            return None
        return dict(branch_ref=key, name=self.catalog["branch"][key].name[:120])

    def has_upcoming_appointment(self):
        """False when another system owns the appointments, because Linka cannot vouch for them."""
        if self._source_refusal("list_appointments") is not None:
            return False
        return bool(self.list_appointments("upcoming")["data"]["appointments"])

    def _recent_outbound_messages(self):
        """Templates already sent in this conversation, newest first."""
        refs = {str(row.id): key for key, row in self.appointments.items()}
        rows = self.db.scalars(
            select(Message)
            .where(
                Message.workspace_id == self.workspace.id,
                Message.conversation_id == self.c.id,
                Message.direction == "outbound",
                Message.delivery_status.in_(("sent", "delivered", "read")),
                Message.metadata_json["whatsapp_template"]["name"].astext != "",
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(10)
        )
        return [dict(sent_at=row.created_at.isoformat(), **outbound_link(row, refs)) for row in rows]

    def unconfirmed_booking(self):
        """For the model: details that were shown and booked nothing. Its button stopped with this message."""
        if self.waiting is None:
            return None
        terms = self.waiting.terms
        return dict(
            booked=False,
            button="stopped",
            services=[line["service_name"] for line in terms.get("items") or [terms]],
            branch=terms["branch_name"],
            doctor=terms.get("doctor_name"),
            local_date=terms["local_date"],
            local_time=terms["local_time"],
            plan_booking=plan_again(terms, self._latest_task()),
        )

    def refreshed_plan(self, proposal_ref):
        """The plan that shows a refused button's booking again, or None when its request is over.

        A task past its 48 hours closes at the end of this turn, so a new button would be dead.
        """
        proposal, task = self._proposal_by_ref(proposal_ref), self._latest_task()
        if (
            proposal is None
            or task is None
            or task.id != proposal.task_id
            or self.now - task.last_activity >= timedelta(hours=settings.agent_v3_task_ttl_hours)
        ):
            return None
        # A newer plan of the same visit may hold a note that the customer has changed since.
        newest = self._newest_proposal(task.id)
        return plan_again(newest.terms if newest is not None else proposal.terms, task)

    def _complete_task(self, proposal, now):
        # A finished booking must not stay open as the customer's current request.
        from app.agent_v3.tasks import Task

        task = self.db.get(Task, proposal.task_id) if proposal.task_id is not None else None
        if task is not None:
            task.status = "completed"
            task.last_activity = now

    def get_customer_context(self):
        local_date = self.now.astimezone(ZoneInfo(self.workspace.timezone)).date()
        packages = list_patient_packages(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=self.patient.id,
            on_date=local_date,
        )
        services_by_id = {
            service.id: service
            for service in self.db.scalars(
                select(Service).where(Service.workspace_id == self.workspace.id)
            ).all()
        }
        handoffs = list(
            self.db.scalars(
                select(HandoffRequest)
                .where(
                    HandoffRequest.workspace_id == self.workspace.id,
                    HandoffRequest.patient_id == self.patient.id,
                    HandoffRequest.conversation_id == self.c.id,
                    HandoffRequest.status.in_(("pending", "claimed")),
                )
                .limit(5)
            ).all()
        )
        support_tasks = list(
            self.db.scalars(
                select(CRMTask)
                .where(
                    CRMTask.workspace_id == self.workspace.id,
                    CRMTask.patient_id == self.patient.id,
                    CRMTask.conversation_id == self.c.id,
                    CRMTask.status.in_(("pending", "in_progress")),
                )
                .limit(5)
            ).all()
        )
        open_requests = [
            dict(
                request_ref=ref("handoff", row),
                kind="handoff",
                status=row.status,
                created_at=row.created_at.isoformat(),
                updated_at=row.updated_at.isoformat(),
                summary=row.category,
            )
            for row in handoffs
        ] + [
            dict(
                request_ref=ref("support", row),
                kind="support_task",
                status=row.status,
                created_at=row.created_at.isoformat(),
                updated_at=row.updated_at.isoformat(),
                summary=row.title,
            )
            for row in support_tasks
        ]
        open_requests.sort(key=lambda item: item["created_at"], reverse=True)
        return envelope(
            dict(
                display_name=self.patient.first_name,
                preferred_language=self.patient.preferred_language,
                upcoming_appointments=self.list_appointments("upcoming")["data"]["appointments"],
                packages=[
                    dict(
                        package_ref=ref("package", package),
                        name=package.name,
                        service_name=services_by_id.get(package.service_id).name
                        if services_by_id.get(package.service_id) is not None
                        else "Service",
                        sessions_remaining=package.sessions_remaining,
                        status=package.effective_status,
                        expires_on=package.expires_at.isoformat() if package.expires_at else None,
                    )
                    for package in packages[:5]
                ],
                last_attended_branch=self._last_attended_branch(),
                last_requested_branch=self._last_requested_branch(),
                open_requests=open_requests[:10],
                recent_outbound_messages=self._recent_outbound_messages(),
            )
        )

    def get_package_status(
        self,
        service_ref,
        include_offers,
        include_refund_quotes,
        include_pulse_details,
    ):
        service = self.resolve("service", service_ref) if service_ref is not None else None
        if service_ref is not None and service is None:
            return envelope(None, "not_found", error_code="service_not_found")
        local_date = self.now.astimezone(ZoneInfo(self.workspace.timezone)).date()
        package_reads = list_patient_packages(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=self.patient.id,
            service_id=service.id if service is not None else None,
            on_date=local_date,
            include_financials=include_refund_quotes,
        )
        services_by_id = {
            row.id: row
            for row in self.db.scalars(
                select(Service).where(Service.workspace_id == self.workspace.id)
            ).all()
        }
        devices_by_key = {
            row.device_key: row
            for row in self.db.scalars(
                select(ClinicLaserDevice).where(
                    ClinicLaserDevice.workspace_id == self.workspace.id
                )
            ).all()
        }
        device_refs_by_key = {key: ref("device", row) for key, row in devices_by_key.items()}
        packages = [
            dict(
                package_ref=ref("package", package),
                name=package.name,
                service_name=services_by_id[package.service_id].name
                if package.service_id in services_by_id
                else "Service",
                sessions_remaining=int(package.sessions_remaining),
                status=package.effective_status,
                expires_on=package.expires_at.isoformat() if package.expires_at else None,
            )
            for package in package_reads[:30]
        ]
        offers = []
        if include_offers:
            offer_rows = list(
                self.db.scalars(
                    select(ServicePackageOffer).where(
                        ServicePackageOffer.workspace_id == self.workspace.id,
                        ServicePackageOffer.is_active.is_(True),
                    )
                ).all()
            )
            for offer in offer_rows:
                offer_service = services_by_id.get(offer.service_id)
                service_key = self.ids["service"].get(offer.service_id)
                if offer_service is None or service_key is None:
                    continue
                if service is not None and offer.service_id != service.id:
                    continue
                device_ref_value = (
                    device_refs_by_key.get(offer.device_key)
                    if offer.device_key is not None
                    else None
                )
                if offer.device_key is not None and device_ref_value is None:
                    continue
                offers.append(
                    dict(
                        offer_ref=ref("offer", offer),
                        service_ref=service_key,
                        service_name=offer_service.name,
                        device_ref=device_ref_value,
                        sessions_count=int(offer.sessions_count),
                        price_minor=int(offer.price_minor),
                        currency=offer.currency,
                    )
                )
        refund_quotes = []
        if include_refund_quotes:
            payments_are_local = self._payments_are_local()
            for package in package_reads[:10]:
                target = package.cancellation_default_charge_minor
                pending_payments = int(package.pending_vault_payment_count or 0)
                reliable = (
                    payments_are_local
                    and target is not None
                    and package.sessions_total_known
                    and pending_payments == 0
                )
                net_collected = max(
                    int(package.amount_paid_minor or 0) - int(package.amount_refunded_minor or 0),
                    0,
                )
                estimated_refund = max(net_collected - int(target), 0) if reliable else None
                refund_quotes.append(
                    dict(
                        package_ref=ref("package", package),
                        settlement_target_minor=int(target) if reliable else None,
                        estimated_refund_minor=estimated_refund,
                        currency=package.currency,
                        quote_status="available" if reliable else "requires_human_review",
                    )
                )

        pulse_balances = []
        pulse_packs = []
        pulse_pack_offers = []
        pulse_overage_prices = []
        if include_pulse_details:
            for balance in list_patient_pulse_balances(
                self.db,
                workspace_id=self.workspace.id,
                patient_id=self.patient.id,
            )[:20]:
                device_ref_value = device_refs_by_key.get(balance.device_key)
                if device_ref_value is not None:
                    pulse_balances.append(
                        dict(
                            device_ref=device_ref_value,
                            device_name=balance.device_name,
                            remaining_pulses=int(balance.pulses_remaining),
                        )
                    )
            for pack in list_patient_pulse_packs(
                self.db,
                workspace_id=self.workspace.id,
                patient_id=self.patient.id,
            )[:20]:
                device_ref_value = device_refs_by_key.get(pack.device_key)
                if device_ref_value is None:
                    continue
                pulse_packs.append(
                    dict(
                        pulse_pack_ref=ref("pulse_pack", pack),
                        device_ref=device_ref_value,
                        device_name=pack.device_name,
                        pulses_purchased=int(pack.pulses_purchased),
                        pulses_consumed=int(pack.pulses_consumed),
                        pulses_remaining=int(pack.pulses_remaining),
                        expires_on=pack.expires_at.isoformat() if pack.expires_at else None,
                        effective_status=pack.effective_status,
                    )
                )
            for offer in list_pulse_pack_offers(
                self.db,
                workspace_id=self.workspace.id,
                active_only=True,
            )[:30]:
                device_ref_value = device_refs_by_key.get(offer.device_key)
                if device_ref_value is None:
                    continue
                pulse_pack_offers.append(
                    dict(
                        offer_ref=ref("pulse_offer", offer),
                        device_ref=device_ref_value,
                        device_name=offer.device_name,
                        pulses_count=int(offer.pulses_count),
                        price_minor=int(offer.price_minor),
                        currency=offer.currency,
                        is_active=bool(offer.is_active),
                    )
                )
            for setting in list_pulse_billing_settings(
                self.db,
                workspace_id=self.workspace.id,
            )[:20]:
                device_ref_value = device_refs_by_key.get(setting.device_key)
                if device_ref_value is None:
                    continue
                pulse_overage_prices.append(
                    dict(
                        device_ref=device_ref_value,
                        device_name=setting.device_name,
                        overage_price_minor=(
                            int(setting.overage_price_minor)
                            if setting.overage_price_minor is not None
                            else None
                        ),
                        currency=setting.currency,
                    )
                )
        return envelope(
            dict(
                packages=packages,
                pulse_balances=pulse_balances,
                offers=offers[:30],
                refund_quotes=refund_quotes,
                pulse_packs=pulse_packs,
                pulse_pack_offers=pulse_pack_offers,
                pulse_overage_prices=pulse_overage_prices,
            )
        )

    def get_request_status(self, request_ref, request_kind):
        rows = []
        if request_kind in {"all", "handoff"}:
            query = (
                select(HandoffRequest)
                .where(
                    HandoffRequest.workspace_id == self.workspace.id,
                    HandoffRequest.patient_id == self.patient.id,
                    HandoffRequest.conversation_id == self.c.id,
                )
                .order_by(HandoffRequest.created_at.desc(), HandoffRequest.id.desc())
            )
            if request_ref is None:
                query = query.limit(20)
            handoffs = list(self.db.scalars(query).all())
            for row in handoffs:
                if task_after_return(self.db, row) is not None:
                    continue  # Closed but not done (BL-A30). The task below holds its state.
                row_ref = ref("handoff", row)
                if request_ref is None or request_ref == row_ref:
                    rows.append(
                        dict(
                            request_ref=row_ref,
                            kind="handoff",
                            status=row.status,
                            created_at=row.created_at.isoformat(),
                            updated_at=row.updated_at.isoformat(),
                            summary=(reason_for_agent(self.db, row) or row.category)[:500],
                        )
                    )
        if request_kind in {"all", "support_task"}:
            query = (
                select(CRMTask)
                .where(
                    CRMTask.workspace_id == self.workspace.id,
                    CRMTask.patient_id == self.patient.id,
                    CRMTask.conversation_id == self.c.id,
                )
                .order_by(CRMTask.created_at.desc(), CRMTask.id.desc())
            )
            if request_ref is None:
                query = query.limit(20)
            tasks = list(self.db.scalars(query).all())
            for row in tasks:
                row_ref = ref("support", row)
                if request_ref is None or request_ref == row_ref:
                    rows.append(
                        dict(
                            request_ref=row_ref,
                            kind="support_task",
                            status=row.status,
                            created_at=row.created_at.isoformat(),
                            updated_at=row.updated_at.isoformat(),
                            summary=row.title[:500],
                        )
                    )
        rows.sort(key=lambda item: item["created_at"], reverse=True)
        if request_ref is not None and not rows:
            return envelope(None, "not_found", error_code="request_not_found")
        return envelope(dict(requests=rows[:20]))

    def _proposal_by_ref(self, proposal_ref):
        rows = self.db.scalars(
            select(V3BookingProposal).execution_options(populate_existing=True).where(
                V3BookingProposal.workspace_id == self.workspace.id,
                V3BookingProposal.conversation_id == self.c.id,
                V3BookingProposal.patient_id == self.patient.id,
            )
        ).all()
        return next((row for row in rows if ref("proposal", row) == proposal_ref), None)

    def _newest_proposal(self, task_id):
        """The booking details that count now. Planning the same request again supersedes the older ones."""
        return self.db.scalars(
            select(V3BookingProposal)
            .where(
                V3BookingProposal.workspace_id == self.workspace.id,
                V3BookingProposal.conversation_id == self.c.id,
                V3BookingProposal.task_id == task_id,
                V3BookingProposal.status != "superseded",
            )
            .order_by(V3BookingProposal.created_at.desc(), V3BookingProposal.id.desc())
            .limit(1)
        ).first()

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
        requested_time = clock_text(requested_time)
        # Reception reads the note, and the proposal shows it to the customer (BL-A22, BL-A28).
        customer_note = (customer_note and self._staff_text(customer_note)) or None
        if len(service_items) > 1:
            return self._plan_multi_booking(
                service_items, branch_ref, requested_date, requested_time, customer_note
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
                summary=_LOOK_UP_FIRST,
            )
        if (
            task.entities.get("service_ref") != service_ref
            or task.entities.get("branch_ref") != branch_ref
            or task.constraints.get("requested_date") != requested_date
            or clock_text(task.constraints.get("requested_time")) != requested_time
        ):
            return envelope(
                None,
                "conflict",
                error_code="booking_request_changed",
                summary=_LOOK_UP_FIRST,
            )

        selected_device_ref = item["device_ref"] or task.entities.get("device_ref")
        selected_doctor_ref = item["doctor_preference_ref"] or task.entities.get("doctor_ref")
        if task.entities.get("device_ref") and selected_device_ref != task.entities.get("device_ref"):
            return envelope(None, "conflict", error_code="device_selection_changed")
        if task.entities.get("doctor_ref") and selected_doctor_ref != task.entities.get("doctor_ref"):
            return envelope(None, "conflict", error_code="doctor_selection_changed")
        device_options = compatible_devices(self.db, service, branch)
        option_refs = {device_reference(device) for device, _price in device_options}
        package_device_ref = None
        if not task.entities.get("device_ref") and len(device_options) > 1:
            preferred = self._preferred_package_device(service, branch, requested_date)
            if preferred is not None and task.constraints.get("package_device_declined"):
                # The customer declined the package device; the one remaining
                # device (if exactly one) is the grounded choice, else ask.
                others = [d for d, _price in device_options if d.id != preferred.id]
                if len(others) == 1:
                    package_device_ref = device_reference(others[0])
            elif preferred is not None:
                # BL-A13: the displayed proposal names the package device and
                # asks for approval; declining lets the customer pick another.
                package_device_ref = device_reference(preferred)
            # The plan may leave it out or name it, because the quote returns it by name.
            selected_device_ref = selected_device_ref or package_device_ref
        if device_options and selected_device_ref is None:
            if len(device_options) > 1:
                return envelope(
                    None,
                    "needs_clarification",
                    error_code="device_choice_required",
                    summary="Select one compatible device from the current availability choices before planning.",
                )
            selected_device_ref = device_reference(device_options[0][0])
        if (
            len(device_options) > 1
            and task.entities.get("device_ref") != selected_device_ref
            and selected_device_ref != package_device_ref
        ):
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

        availability = self._find_availability(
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
        coverage = self._package_coverage(service, device, appointment_start)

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
            "doctor_named_by_customer": selected_doctor_ref is not None,
            "device_key": getattr(device, "device_key", None),
            "device_ref": device_ref,
            "device_name": getattr(device, "name", None),
            "local_date": exact["local_date"],
            "local_time": exact["local_start"],
            "timezone": timezone_name,
            "start_at": appointment_start.astimezone(ZoneInfo("UTC")).isoformat(),
            "duration_minutes": int(exact["duration_minutes"]),
            "price_minor": int(exact["price_minor"]),
            "customer_due_minor": 0 if coverage == "covered" else int(exact["price_minor"]),
            "currency": exact["currency"],
            "coverage": coverage,
            "customer_note": customer_note,
        }
        return self._store_proposal(task, terms, unknown=coverage == "unknown")

    def execute_proposal(self, proposal_ref, approval_message_ref):
        self._authorize_write()
        self.db.flush()
        proposal = self._proposal_by_ref(proposal_ref)
        if proposal is None:
            return envelope(None, "conflict", error_code="proposal_not_found")
        if (
            proposal.workspace_id != self.workspace.id
            or proposal.conversation_id != self.c.id
            or proposal.patient_id != self.patient.id
        ):
            return envelope(None, "conflict", error_code="proposal_scope_mismatch")

        if proposal.terms.get("ownership_epoch") != epoch_key(self.epoch):
            return envelope(None, "conflict", error_code="proposal_ownership_changed")

        if _fingerprint(proposal.terms) != proposal.fingerprint:
            proposal.status = "conflict"
            return envelope(
                None,
                "conflict",
                error_code="proposal_terms_changed",
                summary="The immutable proposal terms no longer match their recorded fingerprint.",
            )

        inbound_messages = self.db.scalars(
            patient_inbounds(self.workspace.id, self.c.id)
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
        if not eligible(self.c, self.epoch, approval, self.now):
            return envelope(None, "conflict", error_code="approval_not_current")
        if approval.created_at <= display.displayed_at:
            return envelope(
                None,
                "conflict",
                error_code="approval_predates_display",
                summary="The approval message must arrive after the exact proposal was displayed.",
            )

        event = self.confirmation
        if (
            type(event) is not TrustedConfirmation
            or type(event.button) is not ConfirmationButton
            or event.inbound_id != approval.id
            or approval.id != self.inbound.id
            or event.button.proposal_ref != proposal_ref
            or event.button.display_id != display.id
            or event.button.message_id != display.message_id
            or approval.in_reply_to_message_id != display.message_id
        ):
            return envelope(None, "conflict", error_code="trusted_confirmation_required")
        outbound = self.db.scalar(
            select(Message).filter_by(
                id=display.message_id, workspace_id=self.workspace.id, conversation_id=self.c.id,
                sender_type="ai", direction="outbound", delivery_status="sent",
            )
        )
        if outbound is None or (outbound.metadata_json or {}).get("confirmation_button") != str(display.id):
            return envelope(None, "conflict", error_code="confirmation_not_displayed")

        if proposal.task_id is not None:
            latest = self._newest_proposal(proposal.task_id)
            if latest is None or latest.id != proposal.id:
                # The same visit was shown again after a message, so the details are not old.
                same = latest is not None and _same_booking(proposal.terms, latest.terms)
                open_again = same and latest.status == "ready_for_approval"
                return envelope(
                    None, "conflict", error_code="button_retired_by_message" if open_again else "proposal_not_latest"
                )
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
        # Even a missed refusal retires this display. The request that produced
        # it can share its timestamp. Duplicate delivery reuses the same inbound.
        prior = [m for m in inbound_messages if m.id != approval.id]
        if (
            outbound.metadata_json.get("inbound_fingerprint") != inbound_fingerprint(m.id for m in prior)
            or any(m.id != outbound.in_reply_to_message_id and m.created_at >= display.displayed_at for m in prior)
        ):
            return envelope(None, "conflict", error_code="button_retired_by_message")
        task = self._latest_task()
        if (
            task is None or task.id != proposal.task_id
            or self.now - task.last_activity >= timedelta(hours=settings.agent_v3_task_ttl_hours)
        ):
            return envelope(None, "conflict", error_code="proposal_task_not_current")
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
        terms = proposal.terms
        if terms.get("items"):
            return self._execute_multi_booking(proposal, approval, now)
        try:
            service = self.resolve("service", terms["service_ref"])
            branch = self.resolve("branch", terms["branch_ref"])
            doctor = self.resolve("doctor", terms["doctor_ref"])
            device = (
                self.resolve("device", terms["device_ref"])
                if terms["device_ref"] is not None
                else None
            )
            if terms["device_ref"] is not None and device is None:
                proposal.status = "conflict"
                return envelope(None, "conflict", error_code="device_not_found")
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
            current = self._find_availability(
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

        appointment_start = datetime.fromisoformat(terms["start_at"])
        current_coverage = self._package_coverage(service, device, appointment_start)
        if current_coverage != terms.get("coverage"):
            proposal.status = "conflict"
            return envelope(
                None,
                "conflict",
                error_code="package_coverage_changed",
                summary="Package coverage changed after display. Refresh the quote and display new terms before asking for approval.",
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
                error_code="slot_revalidation_failed",
                summary="The exact slot or package eligibility changed before execution. No appointment was created.",
            )

        proposal.status = "executed"
        proposal.appointment_id = appointment.id
        proposal.approval_message_id = approval.id
        proposal.executed_at = now
        self._complete_task(proposal, now)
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

    # ------------------------------------------------------------------
    # WP-MULTI-SERVICE (BL-A05/BL-A06/BL-A12): one Appointment, one common
    # doctor, atomic execution. The representative service (longest effective
    # duration, customer order on ties: MS-12) becomes the Appointment service;
    # every other service becomes an additional service line on the same
    # Appointment. Same-category laser services share one device, which is the
    # constraint the canonical additional-service write enforces today.

    def _common_doctor_refs(self, branch, services):
        """Doctors eligible for every service at the branch, in stable backend order.

        The order is the doctor id order used by calculate_availability's tie
        break. Customer history, workload and occupancy never rank doctors.
        """
        service_ids = {service.id for service in services}
        doctor_ids = self.db.scalars(
            select(DoctorService.doctor_id)
            .join(
                DoctorBranch,
                (DoctorBranch.workspace_id == DoctorService.workspace_id)
                & (DoctorBranch.doctor_id == DoctorService.doctor_id),
            )
            .join(
                Doctor,
                (Doctor.workspace_id == DoctorService.workspace_id)
                & (Doctor.id == DoctorService.doctor_id),
            )
            .where(
                DoctorService.workspace_id == self.workspace.id,
                DoctorService.service_id.in_(service_ids),
                DoctorService.is_active.is_(True),
                DoctorBranch.branch_id == branch.id,
                DoctorBranch.is_active.is_(True),
                Doctor.is_active.is_(True),
                Doctor.booking_enabled.is_(True),
            )
            .group_by(DoctorService.doctor_id)
            .having(func.count(func.distinct(DoctorService.service_id)) == len(service_ids))
        ).all()
        return [
            self.ids["doctor"][doctor_id]
            for doctor_id in sorted(doctor_ids, key=str)
            if doctor_id in self.ids["doctor"]
        ]

    def _device_price(self, service, branch, device):
        for candidate, price in compatible_devices(self.db, service, branch):
            if device is not None and candidate.id == device.id:
                return price
        return None

    def _item_duration(self, service, branch, device):
        if service.requires_laser_device:
            price = self._device_price(service, branch, device)
            return int(price.duration_minutes) if price is not None else 0
        return int(service.duration_minutes)

    def _line_price(self, service, branch, device):
        """Verified price of an additional line, as the canonical line write prices it."""
        if service.requires_laser_device:
            price = self._device_price(service, branch, device)
            if price is None or price.price_minor is None:
                return None, None
            return int(price.price_minor), price.currency
        if service.price_minor is None:
            return None, None
        return int(service.price_minor), service.currency

    def _multi_devices(self, services, service_items, branch, task, requested_date, requested_time):
        """BL-A15: resolve commercial choices before selecting the one scheduled service."""
        start = datetime.combine(
            date.fromisoformat(requested_date), time.fromisoformat(requested_time),
            tzinfo=resolve_timezone(self.workspace, branch),
        )
        devices = [None] * len(services)
        unresolved = {}
        saved = task.constraints.get("device_choices", {})
        declines = task.constraints.get("declined_package_services", [])
        for index, (service, item) in enumerate(zip(services, service_items, strict=True)):
            key = item["service_ref"]
            current = key == task.entities.get("service_ref")
            prior = task.entities.get("device_ref") if current else saved.get(key)
            if prior and item["device_ref"] and prior != item["device_ref"]:
                return None, envelope(None, "conflict", error_code="device_selection_changed")
            explicit = item["device_ref"] or prior
            if not service.requires_laser_device:
                if explicit:
                    return None, envelope(None, "conflict", error_code="unexpected_device")
                continue
            options = compatible_devices(self.db, service, branch)
            preferred = self._preferred_package_device(service, branch, requested_date, start)
            declined = key in declines or (current and task.constraints.get("package_device_declined"))
            if preferred and declined:
                options = [(d, price) for d, price in options if d.id != preferred.id]
                preferred = None
            by_ref = {device_reference(d): d for d, _ in options}
            if explicit and explicit not in by_ref:
                return None, envelope(
                    None, "needs_clarification", error_code="device_not_compatible",
                    summary="Quote compatible devices for the affected service. Never replace an explicit choice.",
                )
            if not options:
                return None, envelope(None, "not_available", error_code="service_device_not_available")
            if explicit:
                devices[index] = by_ref[explicit]
            elif preferred:
                devices[index] = preferred
            elif len(options) == 1:
                devices[index] = options[0][0]
            else:
                unresolved[index] = options

        # Only a resolved service can supply a default. Never pick an arbitrary
        # device from the intersection or overwrite another explicit selection.
        if unresolved:
            known = [i for i in range(len(services)) if i not in unresolved]
            anchor = max(known, key=lambda i: self._item_duration(services[i], branch, devices[i]), default=None)
            reference = getattr(devices[anchor], "device_key", None) if anchor is not None else None
            for index, options in unresolved.items():
                selected = choose_device(options, reference=reference)
                if selected is None:
                    return None, envelope(
                        None, "needs_clarification", error_code="device_choice_required",
                        summary="Quote compatible devices and prices for the unresolved service and ask for a choice.",
                    )
                devices[index] = next(d for d, _ in options if d.device_key == selected)
        return devices, None

    def _plan_multi_booking(self, service_items, branch_ref, requested_date, requested_time, customer_note):
        refs = [item["service_ref"] for item in service_items]
        if len(set(refs)) != len(refs):
            return envelope(None, "conflict", error_code="duplicate_service_item")
        services = [self.resolve("service", key) for key in refs]
        branch = self.resolve("branch", branch_ref)
        if branch is None or any(service is None for service in services):
            return envelope(None, "not_found", error_code="service_or_branch_not_found")
        categories = {(service.operational_category or "").strip().casefold() for service in services}
        if len(categories) != 1 or "" in categories:
            return envelope(
                None,
                "handoff_required",
                error_code="multi_service_cross_category",
                summary="Services from different operational categories cannot share one appointment. Hand off the complete request; do not split it.",
            )
        task = self._latest_task()
        if task is None:
            return envelope(
                None,
                "needs_clarification",
                error_code="booking_task_required",
                summary=_LOOK_UP_FIRST,
            )
        if (
            task.entities.get("service_ref") not in refs
            or task.entities.get("branch_ref") != branch_ref
            or task.constraints.get("requested_date") != requested_date
            or clock_text(task.constraints.get("requested_time")) != requested_time
        ):
            return envelope(
                None,
                "conflict",
                error_code="booking_request_changed",
                summary=_LOOK_UP_FIRST,
            )
        if requested_date is None or not isinstance(requested_time, str):
            return envelope(
                None,
                "needs_clarification",
                error_code="exact_date_and_time_required",
                summary="A single exact local date and time are required for a booking proposal.",
            )

        named = {item["doctor_preference_ref"] for item in service_items} - {None}
        if task.entities.get("doctor_ref") is not None:
            named.add(task.entities["doctor_ref"])
        if len(named) > 1:
            return envelope(None, "conflict", error_code="doctor_preference_conflict")
        named_ref = next(iter(named), None)
        if named_ref is not None and named_ref not in self.catalog["doctor"]:
            return envelope(None, "not_found", error_code="doctor_not_found")

        devices, problem = self._multi_devices(services, service_items, branch, task, requested_date, requested_time)
        if problem is not None:
            return problem

        common = self._common_doctor_refs(branch, services)
        if named_ref is not None:
            if named_ref not in common:
                return envelope(
                    None,
                    "needs_clarification",
                    error_code="named_doctor_not_eligible_for_all_services",
                    summary="The requested doctor cannot perform every requested service. Tell the customer and ask, or hand off. Never substitute another doctor silently.",
                )
            candidates = [named_ref]
        elif not common:
            return envelope(
                None,
                "handoff_required",
                error_code="no_common_doctor",
                summary="No single doctor can perform every requested service. Hand off the complete request before any write; do not split it.",
            )
        else:
            candidates = common

        durations = [
            self._item_duration(service, branch, device)
            for service, device in zip(services, devices, strict=True)
        ]
        primary_index = max(range(len(services)), key=lambda index: (durations[index], -index))
        primary = services[primary_index]
        device = devices[primary_index]
        device_ref = device_reference(device) if device else None
        exact = None
        availability_data = None
        for doctor_ref in candidates:
            availability = self._find_availability(
                service_ref=refs[primary_index],
                branch_ref=branch_ref,
                doctor_ref=doctor_ref,
                device_ref=device_ref if primary.requires_laser_device else None,
                requested_date=requested_date,
                requested_time=requested_time,
                date_range=None,
            )
            data = availability.get("data") or {}
            if (
                availability["outcome"] == "ok"
                and data.get("exact_slot_available")
                and (data.get("exact_slot") or {}).get("doctor_ref") == doctor_ref
            ):
                exact, availability_data = data["exact_slot"], data
                break
        if exact is None:
            return envelope(
                None,
                "not_available",
                error_code="named_doctor_unavailable" if named_ref is not None else "multi_service_slot_unavailable",
                summary="No common doctor is free for all requested services at this exact start. Offer another time; do not split the visit.",
            )

        doctor_ref = exact["doctor_ref"]
        doctor = self.resolve("doctor", doctor_ref)
        timezone_name = availability_data["timezone"]
        appointment_start = datetime.combine(
            date.fromisoformat(exact["local_date"]),
            time.fromisoformat(exact["local_start"]),
            tzinfo=ZoneInfo(timezone_name),
        )
        items = []
        for index, service in enumerate(services):
            item_device = devices[index]
            if index == primary_index:
                price_minor, currency = int(exact["price_minor"]), exact["currency"]
            else:
                price_minor, currency = self._line_price(service, branch, item_device)
            coverage = self._package_coverage(service, item_device, appointment_start)
            if price_minor is None:
                return envelope(
                    None,
                    "not_available",
                    error_code="verified_price_unavailable",
                    summary="A verified price is not available for one of the requested services.",
                )
            items.append(
                {
                    "role": "primary" if index == primary_index else "additional",
                    "service_id": str(service.id),
                    "service_ref": refs[index],
                    "service_name": service.name,
                    "device_key": getattr(item_device, "device_key", None),
                    "device_ref": device_reference(item_device) if item_device else None,
                    "duration_minutes": durations[index],
                    "device_name": getattr(item_device, "name", None),
                    "price_minor": price_minor,
                    "currency": currency,
                    "coverage": coverage,
                    "customer_due_minor": 0 if coverage == "covered" else price_minor,
                }
            )
        if len({item["currency"] for item in items}) != 1:
            return envelope(
                None,
                "handoff_required",
                error_code="multi_service_currency_mismatch",
                summary="The requested services are priced in different currencies. Hand off the complete request.",
            )
        coverages = {item["coverage"] for item in items}
        terms = {
            "booking_kind": "multi_service",
            "service_id": str(primary.id),
            "service_ref": refs[primary_index],
            "service_name": primary.name,
            "branch_id": str(branch.id),
            "branch_ref": branch_ref,
            "branch_name": branch.name,
            "doctor_id": str(doctor.id),
            "doctor_ref": doctor_ref,
            "doctor_name": self.names.get(doctor_ref, ""),
            "doctor_named_by_customer": named_ref is not None,
            "device_key": getattr(device, "device_key", None),
            "device_ref": device_ref,
            "device_name": getattr(device, "name", None),
            "local_date": exact["local_date"],
            "local_time": exact["local_start"],
            "timezone": timezone_name,
            "start_at": appointment_start.astimezone(ZoneInfo("UTC")).isoformat(),
            "duration_minutes": int(exact["duration_minutes"]),
            "price_minor": int(exact["price_minor"]),
            "customer_due_minor": sum(item["customer_due_minor"] for item in items),
            "currency": items[0]["currency"],
            "coverage": next(iter(coverages)) if len(coverages) == 1 else "mixed",
            "customer_note": customer_note,
            "items": items,
        }
        result = self._store_proposal(task, terms, unknown=("unknown" in coverages))
        # Keep only validated explicit references on the task, never auto-selected
        # defaults, old prices, slot evidence or consent.
        choices = dict(task.constraints.get("device_choices", {}))
        for item in service_items:
            if item["device_ref"] and item["service_ref"] != task.entities["service_ref"]:
                choices[item["service_ref"]] = item["device_ref"]
        if choices:
            task.constraints = {**task.constraints, "device_choices": choices}
        return result

    def _store_proposal(self, task, terms, *, unknown):
        self._authorize_write()
        terms["ownership_epoch"] = epoch_key(self.epoch)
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
                    warnings=(["Package eligibility needs reception verification."] if unknown else []),
                )
            ),
            summary="Immutable booking terms created. No appointment has been created or reserved.",
        )

    def _execute_multi_booking(self, proposal, approval, now):
        self._authorize_write()
        terms = proposal.terms
        items = terms["items"]

        def conflict(code, outcome="conflict", summary=None):
            proposal.status = "conflict"
            return envelope(None, outcome, error_code=code, summary=summary)

        branch = self.catalog["branch"].get(terms["branch_ref"])
        doctor = self.catalog["doctor"].get(terms["doctor_ref"])
        devices = [self.catalog["device"].get(item["device_ref"]) for item in items]
        services = [self.catalog["service"].get(item["service_ref"]) for item in items]
        if (
            branch is None
            or doctor is None
            or any(service is None for service in services)
            or any(str(service.id) != item["service_id"] for service, item in zip(services, items, strict=True))
        ):
            return conflict("resource_inactive")
        if len({(service.operational_category or "").strip().casefold() for service in services}) != 1:
            return conflict("resource_changed")
        if terms["doctor_ref"] not in self._common_doctor_refs(branch, services):
            return conflict("doctor_no_longer_eligible")
        for service, device, item in zip(services, devices, items, strict=True):
            if (
                service.requires_laser_device != (device is not None)
                or getattr(device, "device_key", None) != item["device_key"]
                or getattr(device, "name", None) != item["device_name"]
                or service.name != item["service_name"]
            ):
                return conflict("device_inactive_or_changed")
            duration = self._item_duration(service, branch, device)
            if duration <= 0 or duration != item.get("duration_minutes"):
                return conflict("price_or_duration_changed")

        primary_index = max(range(len(items)), key=lambda i: items[i]["duration_minutes"])
        if (
            items[primary_index]["role"] != "primary"
            or items[primary_index]["service_ref"] != terms["service_ref"]
            or items[primary_index]["device_ref"] != terms["device_ref"]
            or items[primary_index]["device_key"] != terms["device_key"]
            or items[primary_index]["duration_minutes"] != terms["duration_minutes"]
        ):
            return conflict("booking_resource_changed")
        primary = services[primary_index]
        try:
            current = self._find_availability(
                service_ref=terms["service_ref"],
                branch_ref=terms["branch_ref"],
                doctor_ref=terms["doctor_ref"],
                device_ref=terms["device_ref"] if primary.requires_laser_device else None,
                requested_date=terms["local_date"],
                requested_time=terms["local_time"],
                date_range=None,
            )
        except (KeyError, ValueError):
            return conflict("resource_changed")
        data = current.get("data") or {}
        exact = data.get("exact_slot")
        if current["outcome"] != "ok" or not data.get("exact_slot_available") or not exact:
            return conflict(
                "slot_unavailable",
                "not_available",
                "The displayed start is no longer available. Refresh and offer current windows; do not create an appointment.",
            )
        if (
            int(exact["price_minor"]) != int(terms["price_minor"])
            or exact["currency"] != terms["currency"]
            or int(exact["duration_minutes"]) != int(terms["duration_minutes"])
        ):
            return conflict(
                "price_or_duration_changed",
                summary="The price or duration changed after display. Create and display a new proposal before asking for approval.",
            )
        if (
            exact.get("doctor_ref") != terms["doctor_ref"]
            or exact.get("local_date") != terms["local_date"]
            or exact.get("local_start") != terms["local_time"]
            or (primary.requires_laser_device and exact.get("device_ref") != terms["device_ref"])
        ):
            return conflict("booking_resource_changed")

        appointment_start = datetime.fromisoformat(terms["start_at"])
        for index, (service, item) in enumerate(zip(services, items, strict=True)):
            item_device = devices[index]
            if index != primary_index:
                price_minor, currency = self._line_price(service, branch, item_device)
                if price_minor != item["price_minor"] or currency != item["currency"]:
                    return conflict(
                        "price_or_duration_changed",
                        summary="A service price changed after display. Create and display a new proposal before asking for approval.",
                    )
            if self._package_coverage(service, item_device, appointment_start) != item["coverage"]:
                return conflict(
                    "package_coverage_changed",
                    summary="Package coverage changed after display. Refresh the quote and display new terms before asking for approval.",
                )

        if self.inbound is None:
            return envelope(None, "conflict", error_code="inbound_context_missing")
        idempotency_key = "v3:" + hashlib.sha256(
            f"{self.inbound.id}:{ref('proposal', proposal)}".encode()
        ).hexdigest()
        try:
            with self.db.begin_nested():
                appointment = create_appointment_operation(
                    self.db,
                    workspace=self.workspace,
                    patient_id=self.patient.id,
                    branch_id=branch.id,
                    doctor_id=doctor.id,
                    service_id=primary.id,
                    requested_start_at=appointment_start,
                    created_by_user_id=None,
                    use_pulse_balance=False,
                    source="ai",
                    customer_note=terms.get("customer_note"),
                    laser_device_key=terms["device_key"] if primary.requires_laser_device else None,
                    idempotency_key=idempotency_key,
                    actor_type="ai",
                    now=now,
                )
                for index, (service, item) in enumerate(zip(services, items, strict=True)):
                    if index == primary_index:
                        continue
                    line = add_additional_service(
                        self.db,
                        workspace_id=self.workspace.id,
                        appointment_id=appointment.id,
                        service_id=service.id,
                        created_by_user_id=None,
                        laser_device_key=item["device_key"],
                        actor_type="ai",
                        idempotency_key=f"{idempotency_key}:{index}",
                    )
                    if (
                        int(line.unit_price_minor) != int(item["price_minor"])
                        or line.currency != item["currency"]
                        or line.laser_device_key != item["device_key"]
                    ):
                        raise AppointmentCommerceError("The written service line differs from the approved terms.")
                record_direct_campaign_booking_conversion(
                    self.db,
                    workspace_id=self.workspace.id,
                    patient_id=self.patient.id,
                    conversation_id=self.c.id,
                    appointment_id=appointment.id,
                    booked_at=now,
                )
        except IntegrityError:
            return conflict(
                "slot_taken_concurrently",
                "not_available",
                "Another booking took this start concurrently. Refresh availability and offer new windows.",
            )
        except (AppointmentOperationError, AppointmentCommerceError):
            return conflict(
                "slot_revalidation_failed",
                "not_available",
                "A service, the slot or the doctor changed before execution. No appointment or service line was created.",
            )

        proposal.status = "executed"
        proposal.appointment_id = appointment.id
        proposal.approval_message_id = approval.id
        proposal.executed_at = now
        self._complete_task(proposal, now)
        return envelope(
            dict(
                execution_status="executed",
                affected_refs=[ref("appointment", appointment)],
                completed_at=now.isoformat(),
                summary="One appointment with every approved service was created. Payment was not collected.",
                payment_status="not_collected",
            ),
            summary="The approved multi-service booking was created.",
        )

    def confirm_attendance(self, appointment_ref, customer_request_message_ref):
        self._authorize_write()
        if self.inbound is None or ref("message", self.inbound) != customer_request_message_ref:
            return envelope(None, "conflict", error_code="customer_request_message_not_current")
        appointment = self.appointments.get(appointment_ref)
        if appointment is None:
            return envelope(None, "not_found", error_code="appointment_not_found")
        if appointment.status == "confirmed":
            return envelope(
                dict(
                    appointment_ref=appointment_ref,
                    status="already_confirmed",
                    confirmed_at=(appointment.confirmed_at or appointment.updated_at or self.now).isoformat(),
                )
            )
        try:
            confirmed = confirm_appointment_operation(
                self.db,
                workspace_id=self.workspace.id,
                appointment_id=appointment.id,
                patient_id=self.patient.id,
                changed_by_user_id=None,
                reason="customer_confirmed_attendance",
                actor_type="ai",
                now=self.now,
                enforce_customer_window=True,
            )
        except AppointmentOperationError as exc:
            if "previous calendar day" in str(exc):
                return envelope(
                    None,
                    "not_available",
                    error_code="attendance_confirmation_window_closed",
                    summary="Attendance can only be confirmed on the previous local calendar day or the appointment day.",
                )
            return envelope(
                None,
                "conflict",
                error_code="appointment_not_confirmable",
                summary="This appointment is not in a state that allows customer attendance confirmation.",
            )
        return envelope(
            dict(
                appointment_ref=appointment_ref,
                status="confirmed",
                confirmed_at=(confirmed.confirmed_at or self.now).isoformat(),
            )
        )

    def create_support_request(
        self,
        topic,
        summary,
        details,
        related_ref,
        customer_message_ref,
    ):
        self._authorize_write()
        if self.inbound is None or ref("message", self.inbound) != customer_message_ref:
            return envelope(None, "conflict", error_code="customer_request_message_not_current")
        valid_refs = (
            set(self.appointments)
            | set(self.packages)
            | set(self.catalog["service"])
            | set(self.catalog["branch"])
            | set(self.catalog["doctor"])
            | set(self.catalog["device"])
        )
        if related_ref is not None and related_ref not in valid_refs:
            return envelope(None, "not_found", error_code="related_record_not_found")
        # One message can hold a complaint and another request. Neither may hide the other.
        dedupe_key = f"agent-v3-support:{self.c.id}:{self.inbound.id}:{topic}"
        existing = self.db.scalar(
            select(CRMTask).where(
                CRMTask.workspace_id == self.workspace.id,
                CRMTask.dedupe_key == dedupe_key,
            )
        )
        # BL-A22: reception reads the title and the description, so both are in Arabic.
        title = ": ".join(filter(None, (SUPPORT_LABELS[topic], self._staff_text(summary))))[:200]
        description = self._staff_text(details or summary) or title
        if related_ref is not None:
            description += f"\nبخصوص: {self._record_name(related_ref)}"
        task = create_crm_task(
            self.db,
            workspace_id=self.workspace.id,
            patient_id=self.patient.id,
            title=title,
            due_at=self.now,
            task_type="general",
            # HF-01: the priority comes from the code, never from the model.
            priority="high" if topic == "complaint" else "normal",
            description=description,
            conversation_id=self.c.id,
            source="ai",
            execution_mode="human",
            dedupe_key=dedupe_key,
            commit=False,
        )
        return envelope(
            dict(
                request_ref=ref("support", task),
                status="already_exists" if existing is not None else "pending",
                created_at=(task.created_at or self.now).isoformat(),
                summary=task.title,
            )
        )

    def record_contact_preference(self, preference, value, customer_request_message_ref):
        self._authorize_write()
        if preference != "marketing_consent":
            return envelope(None, "not_supported", error_code="preference_not_supported")
        if self.inbound is None or ref("message", self.inbound) != customer_request_message_ref:
            return envelope(None, "conflict", error_code="customer_request_message_not_current")
        patient = self.db.scalar(
            select(Patient)
            .where(
                Patient.workspace_id == self.workspace.id,
                Patient.id == self.patient.id,
                Patient.status == "active",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if patient is None:
            return envelope(None, "not_found", error_code="patient_not_found")
        same_timestamp = (
            patient.marketing_consent_at is not None
            and _as_utc(patient.marketing_consent_at) == _as_utc(self.now)
        )
        if bool(patient.marketing_consent) != bool(value) or not same_timestamp:
            patient.marketing_consent = bool(value)
            patient.marketing_consent_at = self.now
            record_activity_event(
                self.db,
                workspace_id=self.workspace.id,
                actor_type="ai",
                actor_user_id=None,
                action="patient.marketing_consent_updated",
                entity_type="patient",
                entity_id=patient.id,
                summary="Customer marketing preference updated",
                metadata={
                    "value": bool(value),
                    "source": "explicit_customer_request",
                    "inbound_message_ref": customer_request_message_ref,
                },
            )
            self.db.flush()
        return envelope(
            dict(
                preference="marketing_consent",
                value=bool(patient.marketing_consent),
                recorded_at=(patient.marketing_consent_at or self.now).isoformat(),
            )
        )

    def handoff_to_reception(self, category, reason, summary, missing_information, linked_ref, answers=None):
        self._authorize_write()
        # The runtime puts the answers in the reply. A saved request keeps the last few texts,
        # so what the code adds is one of them.
        waiting = waiting_booking_note(waiting_proposal(self.db, self.c, self.now))
        added = " ".join(filter(None, [self.sent_with_handoff, waiting]))
        valid_refs = (
            set(self.appointments)
            | set(self.packages)
            | set(self.catalog["service"])
            | set(self.catalog["branch"])
            | set(self.catalog["doctor"])
            | set(self.catalog["device"])
        )
        if linked_ref not in valid_refs:
            # The link is only a pointer for staff. A wrong one is dropped, because
            # refusing it would cost the customer the handoff itself.
            linked_ref = None
        row = create_handoff(
            self.db,
            workspace_id=self.workspace.id,
            conversation=self.c,
            patient=self.patient,
            reason=self._staff_text(reason) or NEEDS_RECEPTION,
            category=category,
            # HF-01: the priority comes from the code, never from the model.
            priority="high" if category in {"medical", "complaint"} else "normal",
            source="ai",
            commit=False,
            handoff_context=dict(
                summaries=[self._staff_text(summary), added],
                missing_information=[self._staff_text(item) for item in missing_information],
                linked_records=[self._record_name(linked_ref)] if linked_ref else [],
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
