"""Closed dispatch table. No dynamic function or SQL names from model input."""

from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.agent_v3.context import ref
from app.agent_v3.tools import find_availability_v3
from app.agent_v3.tools.schema_validation import load_contracts, validate_instance
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.clinic_inventory import ClinicLaserDevice
from app.models.doctor import Doctor
from app.models.handoff_request import HandoffRequest
from app.models.service import Service
from app.models.staff import Staff
from app.services.booking import resolve_timezone
from app.services.device_resolution import compatible_devices
from app.services.handoffs import create_handoff
from app.services.patient_packages import list_patient_packages

CONTRACTS = {t["name"]: t for t in load_contracts()["tools"]}
READ = {
    "get_customer_context",
    "search_clinic_knowledge",
    "quote_services",
    "find_availability",
    "list_appointments",
}
HANDOFF = "handoff_to_reception"


def envelope(data, outcome="ok"):
    return dict(
        outcome=outcome,
        data=data,
        error=None,
        customer_visible=dict(
            summary="Verified clinic response" if outcome == "ok" else "Unavailable in W1",
            facts=[],
            next_question=None,
        ),
    )


class Gate:
    def __init__(self, db, workspace, c, patient, now):
        self.db, self.workspace, self.c, self.patient, self.now = db, workspace, c, patient, now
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

    def resolve(self, kind, key):
        return self.catalog[kind][key] if key is not None else None

    def execute(self, call):
        name, args = call.name, call.arguments
        contract = CONTRACTS[name]
        if name not in READ and name != HANDOFF:
            rejected = envelope(None, "not_supported")
            validate_instance(rejected, contract["result_schema"])
            return rejected
        validate_instance(args, contract["input_schema"])
        tier = "safety_handoff" if name == HANDOFF else "read"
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
