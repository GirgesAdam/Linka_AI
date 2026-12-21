"""WP-MULTI-SERVICE: several services in one Appointment with one common doctor.

Owner decisions BL-A05, BL-A06 and BL-A12 (14 Dec 2026): every requested
service is booked on one Appointment with one doctor who is eligible and
available for all of them; with no common doctor the complete request goes to
reception before any write; execution is atomic. Every test runs the real
runtime facade against the seeded disposable PostgreSQL database.

Seeded Nasr City facts used here: laser-hair-removal (45 min) is done by
Mariam and Ahmed, hydrafacial (60 min) only by Mariam, laser-hair-removal-
underarm (15 min) by Mariam and Ahmed, botox only by Nour. Mariam and Ahmed
never share a seeded working day, so tests that need both add a shift.
"""

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, FakeModel, Reply
from app.agent_v3.tasks import Update
from app.agent_v3.tools import registry
from app.models.agent_v3_proposal import V3BookingProposal
from app.models.appointment import Appointment
from app.models.appointment_additional_service import AppointmentAdditionalService
from app.models.clinic_inventory import ClinicLaserDevice, ServiceDevicePrice
from app.models.doctor import Doctor
from app.models.doctor_service import DoctorService
from app.models.patient import Patient
from app.models.patient_package import PatientPackage
from app.models.service import Service
from app.models.staff import Staff
from app.models.working_hours import DoctorWorkingHour
from app.services.appointment_commerce import AppointmentCommerceError
from sqlalchemy import func, select, text

from tools.agent_v3_eval.integrated.test_w1 import (
    _appointment_count,
    _confirmation_messages,
    _execute_call,
    _outbound_messages,
    _package_usage_count,
    _reply_to_execution,
    availability,
    financial_rows,
    handoff_count,
)

# Wednesday: Mariam works 10:00-17:00 at Nasr City; Ahmed only when a test adds a shift.
DATE = "2026-12-16"
TIME = "11:00"


def _service(chat, slug):
    return chat.db.scalars(
        select(Service).filter_by(workspace_id=chat.c.workspace_id, slug=slug)
    ).one()


def _doctor(chat, first_name):
    return chat.db.scalars(
        select(Doctor)
        .join(Staff, Doctor.staff_id == Staff.id)
        .where(Doctor.workspace_id == chat.c.workspace_id, Staff.first_name == first_name)
    ).one()


def _items(chat, *slugs, doctor=None, device=None):
    return [
        {
            "service_ref": ref("service", _service(chat, slug)),
            "device_ref": device,
            "doctor_preference_ref": doctor,
        }
        for slug in slugs
    ]


def _plan(chat, items, note=None):
    return Call(
        "plan_booking",
        {
            "service_items": items,
            "branch_ref": chat.base["branch_ref"],
            "requested_date": DATE,
            "requested_time": TIME,
            "customer_note": note,
        },
    )


def _task(chat, slug="laser-hair-removal", doctor_ref=None, device_ref=None, expected="ok"):
    args = availability(chat, TIME).arguments
    args["requested_date"] = DATE
    args["service_ref"] = ref("service", _service(chat, slug))
    args["doctor_ref"] = doctor_ref
    args["device_ref"] = device_ref
    assert chat.send(
        "عايزة أحجز كذا خدمة الأربع الساعة ١١ الصبح",
        Call("find_availability", args),
        Reply("الموعد متاح.", update=Update(source=0)),
    ) == "ok"
    assert chat.run.calls[-1]["result"] == expected


def _proposals(chat):
    return list(
        chat.db.scalars(
            select(V3BookingProposal).where(
                V3BookingProposal.workspace_id == chat.c.workspace_id,
                V3BookingProposal.conversation_id == chat.c.id,
            )
        )
    )


def _latest(chat):
    return chat.db.scalars(
        select(V3BookingProposal)
        .where(V3BookingProposal.conversation_id == chat.c.id)
        .order_by(V3BookingProposal.created_at.desc(), V3BookingProposal.id.desc())
        .limit(1)
    ).one()


def _display(chat, items):
    def show(ctx, results):
        assert results[0]["outcome"] == "ok", results[0]
        return Reply("{{proposal}}", proposal_ref=results[0]["data"]["proposal"]["proposal_ref"])

    assert chat.send("جهزيلي تفاصيل الحجز", _plan(chat, items), show) == "ok"
    return _latest(chat)


def _lines(chat, appointment_id):
    return list(
        chat.db.scalars(
            select(AppointmentAdditionalService)
            .where(AppointmentAdditionalService.appointment_id == appointment_id)
            .order_by(AppointmentAdditionalService.service_name)
        )
    )


def _all_lines(chat):
    return chat.db.scalar(select(func.count()).select_from(AppointmentAdditionalService))


@pytest.fixture
def multi_chat(chat):
    chat.allow_business_writes = True
    return chat


# ------------------------------------------------------------------ success


def test_five_services_commit_once_with_one_doctor(multi_chat):
    chat = multi_chat
    doctor = _doctor(chat, "مريم")
    services = [
        Service(workspace_id=chat.c.workspace_id, name=f"Batch service {i}",
                slug=f"batch-service-{i}", duration_minutes=15 + i, price_minor=10000 + i)
        for i in range(5)
    ]
    chat.db.add_all(services)
    chat.db.flush()
    for service in services:
        chat.db.add(DoctorService(workspace_id=chat.c.workspace_id,
                                  doctor_id=doctor.id, service_id=service.id))
    chat.db.commit()
    before = _appointment_count(chat)
    money = financial_rows(chat.db)
    _task(chat, services[0].slug)
    proposal = _display(chat, _items(chat, *(s.slug for s in services)))
    assert _appointment_count(chat) == before
    assert proposal.terms["customer_due_minor"] == sum(s.price_minor for s in services)
    assert chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution) == "ok"
    chat.db.refresh(proposal)
    appointment = chat.db.get(Appointment, proposal.appointment_id)
    assert _appointment_count(chat) == before + 1
    assert appointment.doctor_id == doctor.id
    lines = _lines(chat, appointment.id)
    assert len(lines) == 4
    assert {appointment.service_id, *(line.service_id for line in lines)} == {s.id for s in services}
    assert financial_rows(chat.db) == money
    assert len(_confirmation_messages(chat)) == 1


def test_common_doctor_books_one_appointment_with_every_service(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    money_before = financial_rows(chat.db)
    lines_before = _all_lines(chat)
    mariam = _doctor(chat, "مريم")
    _task(chat)
    items = _items(chat, "laser-hair-removal", "hydrafacial", "laser-hair-removal-underarm")
    proposal = _display(chat, items)

    terms = proposal.terms
    assert terms["booking_kind"] == "multi_service"
    assert terms["doctor_id"] == str(mariam.id)
    # MS-12: the longest service (hydrafacial, 60 min) carries the visit time.
    assert terms["service_name"] == _service(chat, "hydrafacial").name
    assert terms["duration_minutes"] == 60
    assert [item["service_ref"] for item in terms["items"]] == [i["service_ref"] for i in items]
    assert [item["role"] for item in terms["items"]] == ["additional", "primary", "additional"]
    assert terms["customer_due_minor"] == sum(item["price_minor"] for item in terms["items"])
    assert _appointment_count(chat) == before

    display = _outbound_messages(chat)[-1].content
    assert display.startswith("تفاصيل الحجز المقترح (موعد واحد):")
    for slug in ("laser-hair-removal", "hydrafacial", "laser-hair-removal-underarm"):
        assert _service(chat, slug).name in display
    assert "أساسية" not in display and "إضافية" not in display  # MS-01

    assert chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution) == "ok"
    chat.db.refresh(proposal)
    assert proposal.status == "executed"
    assert _appointment_count(chat) == before + 1
    appointment = chat.db.get(Appointment, proposal.appointment_id)
    assert appointment.doctor_id == mariam.id
    assert appointment.service_id == _service(chat, "hydrafacial").id
    assert appointment.source == "ai" and appointment.visit_group_id is None
    lines = _lines(chat, appointment.id)
    assert {line.service_id for line in lines} == {
        _service(chat, "laser-hair-removal").id,
        _service(chat, "laser-hair-removal-underarm").id,
    }
    assert all(line.billing_context == "standard" and line.patient_package_id is None for line in lines)
    assert _all_lines(chat) == lines_before + 2
    assert financial_rows(chat.db) == money_before
    assert len(_confirmation_messages(chat)) == 1


def test_mixed_package_coverage_shows_coverage_and_price_per_service(multi_chat):
    chat = multi_chat
    package = PatientPackage(
        workspace_id=chat.c.workspace_id,
        patient_id=chat.c.patient_id,
        branch_id=chat.branch.id,
        service_id=_service(chat, "laser-hair-removal").id,
        name="باقة ليزر",
        sessions_purchased=5,
        opening_sessions_remaining=5,
        sessions_total_known=True,
        sale_price_minor=500000,
        standalone_session_price_minor_at_purchase=150000,
        currency="EGP",
        purchased_at=datetime(2026, 1, 1, tzinfo=UTC),
        expires_at=date(2027, 12, 31),
        status="active",
        source="staff",  # nothing paid: OD-17, an owned unpaid package still covers
    )
    chat.db.add(package)
    chat.db.flush()
    money_before = financial_rows(chat.db)
    _task(chat)
    proposal = _display(chat, _items(chat, "laser-hair-removal", "hydrafacial"))
    by_ref = {item["service_ref"]: item for item in proposal.terms["items"]}
    laser = by_ref[ref("service", _service(chat, "laser-hair-removal"))]
    hydra = by_ref[ref("service", _service(chat, "hydrafacial"))]
    assert laser["coverage"] == "covered" and laser["customer_due_minor"] == 0
    assert hydra["coverage"] == "not_covered"
    assert proposal.terms["coverage"] == "mixed"
    assert proposal.terms["customer_due_minor"] == hydra["price_minor"]
    display = _outbound_messages(chat)[-1].content
    assert "مغطاة بالباقة" in display
    assert "١٥٠٠" not in display  # the covered standalone price is never shown

    assert chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution) == "ok"
    chat.db.refresh(proposal)
    assert proposal.status == "executed"
    assert _package_usage_count(chat, package) == 0  # reception deducts at the visit
    assert financial_rows(chat.db) == money_before


# ---------------------------------------------------------- doctor selection


def test_no_common_doctor_hands_off_the_whole_request_before_any_write(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    _task(chat)
    outcome = chat.send(
        "عايزة ليزر وبوتوكس في نفس الزيارة",
        _plan(chat, _items(chat, "laser-hair-removal", "botox")),
        Reply("تمام."),
    )
    assert outcome == "blocked"
    assert chat.run.calls[-1]["result"] == "handoff_required"
    assert _proposals(chat) == []
    assert _appointment_count(chat) == before
    assert handoff_count(chat) == 1


def test_no_common_doctor_error_code(multi_chat):
    chat = multi_chat
    _task(chat)
    gate_result = _gate(chat).execute(_plan(chat, _items(chat, "laser-hair-removal", "botox")))
    assert gate_result["outcome"] == "handoff_required"
    assert gate_result["error"]["code"] == "no_common_doctor"


def _gate(chat):
    from app.models.workspace import Workspace

    workspace = chat.db.get(Workspace, chat.c.workspace_id)
    patient = chat.db.get(Patient, chat.c.patient_id)
    return registry.Gate(chat.db, workspace, chat.c, patient, chat.now, getattr(chat, "inbound", None))


def test_named_doctor_eligible_for_every_service_is_respected(multi_chat):
    chat = multi_chat
    ahmed = _doctor(chat, "أحمد")
    mariam = _doctor(chat, "مريم")
    # Name the doctor who would NOT win the stable order without a preference.
    _first, second = sorted((mariam, ahmed), key=lambda doctor: str(doctor.id))
    _wednesday_shift(chat, ahmed)
    _task(chat)
    items = _items(chat, "laser-hair-removal", "laser-hair-removal-underarm", doctor=ref("doctor", second))
    proposal = _display(chat, items)
    assert proposal.terms["doctor_id"] == str(second.id)
    assert proposal.terms["doctor_named_by_customer"] is True


def test_named_doctor_not_eligible_for_every_service_is_never_substituted(multi_chat):
    chat = multi_chat
    ahmed = _doctor(chat, "أحمد")
    _task(chat)
    result = _gate(chat).execute(
        _plan(chat, _items(chat, "laser-hair-removal", "hydrafacial", doctor=ref("doctor", ahmed)))
    )
    assert result["outcome"] == "needs_clarification"
    assert result["error"]["code"] == "named_doctor_not_eligible_for_all_services"
    assert _proposals(chat) == []


def test_conflicting_named_doctors_are_rejected(multi_chat):
    chat = multi_chat
    ahmed, mariam = _doctor(chat, "أحمد"), _doctor(chat, "مريم")
    _task(chat)
    items = _items(chat, "laser-hair-removal", "laser-hair-removal-underarm")
    items[0]["doctor_preference_ref"] = ref("doctor", ahmed)
    items[1]["doctor_preference_ref"] = ref("doctor", mariam)
    result = _gate(chat).execute(_plan(chat, items))
    assert result["outcome"] == "conflict"
    assert result["error"]["code"] == "doctor_preference_conflict"


def _wednesday_shift(chat, doctor):
    chat.db.add(
        DoctorWorkingHour(
            workspace_id=chat.c.workspace_id,
            doctor_id=doctor.id,
            branch_id=chat.branch.id,
            weekday=2,
            start_time=time(10),
            end_time=time(17),
        )
    )
    chat.db.commit()


def _block(chat, doctor, start_at, minutes=60):
    other = Patient(workspace_id=chat.c.workspace_id, first_name="Other", status="active")
    chat.db.add(other)
    chat.db.flush()
    row = Appointment(
        workspace_id=chat.c.workspace_id,
        patient_id=other.id,
        branch_id=chat.branch.id,
        doctor_id=doctor.id,
        service_id=_service(chat, "laser-hair-removal").id,
        status="confirmed",
        source="staff",
        start_at=start_at,
        end_at=start_at + timedelta(minutes=minutes),
        busy_start_at=start_at,
        busy_end_at=start_at + timedelta(minutes=minutes),
        duration_minutes=minutes,
        price_minor=150000,
        currency="EGP",
    )
    chat.db.add(row)
    chat.db.commit()
    return row


def test_selection_is_stable_and_takes_the_next_common_doctor_when_the_first_is_busy(multi_chat):
    chat = multi_chat
    mariam, ahmed = _doctor(chat, "مريم"), _doctor(chat, "أحمد")
    # Stable backend order is doctor id order, which differs per seeded database.
    leader, runner_up = sorted((mariam, ahmed), key=lambda doctor: str(doctor.id))
    _wednesday_shift(chat, ahmed)
    _task(chat)
    items = _items(chat, "laser-hair-removal", "laser-hair-removal-underarm")
    gate = _gate(chat)
    first = gate.execute(_plan(chat, items))
    second = gate.execute(_plan(chat, items))
    assert first["outcome"] == second["outcome"] == "ok"
    assert {row.terms["doctor_id"] for row in _proposals(chat)} == {str(leader.id)}

    start_at = datetime.fromisoformat(_proposals(chat)[0].terms["start_at"])
    _block(chat, leader, start_at)
    third = _gate(chat).execute(_plan(chat, items))
    assert third["outcome"] == "ok"
    (row,) = [
        proposal
        for proposal in _proposals(chat)
        if ref("proposal", proposal) == third["data"]["proposal"]["proposal_ref"]
    ]
    assert row.terms["doctor_id"] == str(runner_up.id)


def test_common_doctors_all_busy_offers_another_time_without_handoff(multi_chat):
    chat = multi_chat
    mariam = _doctor(chat, "مريم")
    _task(chat)
    items = _items(chat, "laser-hair-removal", "hydrafacial")
    assert _gate(chat).execute(_plan(chat, items))["outcome"] == "ok"
    _block(chat, mariam, datetime.fromisoformat(_latest(chat).terms["start_at"]))
    result = _gate(chat).execute(_plan(chat, items))
    assert result["outcome"] == "not_available"
    assert result["error"]["code"] == "multi_service_slot_unavailable"


# --------------------------------------------------------- service and device


def test_duplicate_and_cross_category_services_are_refused(multi_chat):
    chat = multi_chat
    _task(chat)
    duplicate = _gate(chat).execute(
        _plan(chat, _items(chat, "laser-hair-removal", "laser-hair-removal"))
    )
    assert duplicate["error"]["code"] == "duplicate_service_item"
    _make_laser(chat, "laser-hair-removal", [("w2-device-a", "Candela", 100000)])
    cross = _gate(chat).execute(_plan(chat, _items(chat, "laser-hair-removal", "hydrafacial")))
    assert cross["outcome"] == "handoff_required"
    assert cross["error"]["code"] == "multi_service_cross_category"
    assert _proposals(chat) == []


def _make_laser(chat, slug, devices):
    service = _service(chat, slug)
    service.operational_category = "laser"
    service.requires_laser_device = True
    for key, name, price in devices:
        device = chat.db.scalars(
            select(ClinicLaserDevice).filter_by(workspace_id=chat.c.workspace_id, device_key=key)
        ).first()
        if device is None:
            device = ClinicLaserDevice(
                workspace_id=chat.c.workspace_id, device_key=key, name=name, is_active=True
            )
            chat.db.add(device)
            chat.db.flush()
        chat.db.add(
            ServiceDevicePrice(
                workspace_id=chat.c.workspace_id,
                service_id=service.id,
                device_key=key,
                device_name=name,
                price_minor=price,
                duration_minutes=service.duration_minutes,
                currency="EGP",
                is_active=True,
            )
        )
    chat.db.flush()
    return service


def _device(chat, key):
    return chat.db.scalars(
        select(ClinicLaserDevice).filter_by(workspace_id=chat.c.workspace_id, device_key=key)
    ).one()


def test_laser_services_share_the_one_common_device(multi_chat):
    chat = multi_chat
    _make_laser(chat, "laser-hair-removal", [("w2-device-a", "Candela", 100000), ("w2-device-b", "Soprano", 125000)])
    _make_laser(chat, "laser-hair-removal-underarm", [("w2-device-b", "Soprano", 40000)])
    soprano = _device(chat, "w2-device-b")
    _task(chat, device_ref=ref("device", soprano))
    proposal = _display(chat, _items(chat, "laser-hair-removal", "laser-hair-removal-underarm"))
    assert proposal.terms["device_ref"] == ref("device", soprano)
    assert {item["device_ref"] for item in proposal.terms["items"]} == {ref("device", soprano)}
    assert [item["price_minor"] for item in proposal.terms["items"]] == [125000, 40000]
    assert chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution) == "ok"
    chat.db.refresh(proposal)
    appointment = chat.db.get(Appointment, proposal.appointment_id)
    assert appointment.laser_device_key == "w2-device-b"
    (line,) = _lines(chat, appointment.id)
    assert line.laser_device_key == "w2-device-b" and line.unit_price_minor == 40000


def test_no_shared_device_hands_off(multi_chat):
    chat = multi_chat
    _make_laser(chat, "laser-hair-removal", [("w2-device-a", "Candela", 100000)])
    _make_laser(chat, "laser-hair-removal-underarm", [("w2-device-c", "GentleMax", 40000)])
    _task(chat, device_ref=ref("device", _device(chat, "w2-device-a")))
    result = _gate(chat).execute(_plan(chat, _items(chat, "laser-hair-removal", "laser-hair-removal-underarm")))
    assert result["outcome"] == "handoff_required"
    assert result["error"]["code"] == "multi_service_no_common_device"


def test_device_choice_is_required_when_several_devices_serve_every_service(multi_chat):
    chat = multi_chat
    _make_laser(chat, "laser-hair-removal", [("w2-device-a", "Candela", 100000), ("w2-device-b", "Soprano", 125000)])
    _make_laser(chat, "laser-hair-removal-underarm", [("w2-device-a", "Candela", 30000), ("w2-device-b", "Soprano", 40000)])
    _task(chat, device_ref=None, expected="needs_choice")
    result = _gate(chat).execute(_plan(chat, _items(chat, "laser-hair-removal", "laser-hair-removal-underarm")))
    assert result["outcome"] == "needs_clarification"
    assert result["error"]["code"] == "device_choice_required"


# ------------------------------------------------------------ revalidation


def _display_two(chat):
    _task(chat)
    return _display(chat, _items(chat, "laser-hair-removal", "hydrafacial"))


def test_additional_service_price_drift_requires_a_new_proposal(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    proposal = _display_two(chat)
    mariam = _doctor(chat, "مريم")
    laser_line = chat.db.scalars(
        select(DoctorService).filter_by(
            doctor_id=mariam.id, service_id=_service(chat, "laser-hair-removal").id
        )
    ).one()
    laser_line.custom_price_minor = 99900
    chat.db.commit()
    chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution)
    assert chat.run.calls[-1]["result"] == "conflict"
    chat.db.refresh(proposal)
    assert proposal.status == "conflict" and proposal.appointment_id is None
    assert _appointment_count(chat) == before


def test_coverage_drift_requires_a_new_proposal(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    proposal = _display_two(chat)
    chat.db.add(
        PatientPackage(
            workspace_id=chat.c.workspace_id,
            patient_id=chat.c.patient_id,
            branch_id=chat.branch.id,
            service_id=_service(chat, "hydrafacial").id,
            name="باقة هيدرافيشيال",
            sessions_purchased=3,
            opening_sessions_remaining=3,
            sessions_total_known=True,
            sale_price_minor=400000,
            standalone_session_price_minor_at_purchase=180000,
            currency="EGP",
            purchased_at=datetime(2026, 1, 1, tzinfo=UTC),
            expires_at=date(2027, 12, 31),
            status="active",
            source="staff",
        )
    )
    chat.db.commit()
    chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution)
    assert chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(chat) == before


def test_slot_loss_after_display_writes_nothing(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    proposal = _display_two(chat)
    _block(chat, _doctor(chat, "مريم"), datetime.fromisoformat(proposal.terms["start_at"]))
    chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution)
    assert chat.run.calls[-1]["result"] == "not_available"
    assert _appointment_count(chat) == before


def test_partial_write_failure_rolls_back_the_appointment_and_every_line(multi_chat, monkeypatch):
    chat = multi_chat
    money = financial_rows(chat.db)
    before = _appointment_count(chat)
    lines_before = _all_lines(chat)
    _task(chat)
    proposal = _display(
        chat, _items(chat, "laser-hair-removal", "hydrafacial", "laser-hair-removal-underarm")
    )
    real = registry.add_additional_service
    calls = []

    def fail_on_second(*args, **kwargs):
        calls.append(kwargs["service_id"])
        if len(calls) == 2:
            raise AppointmentCommerceError("simulated line failure")
        return real(*args, **kwargs)

    monkeypatch.setattr(registry, "add_additional_service", fail_on_second)
    chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution)
    assert len(calls) == 2  # the first line was written before the failure
    assert chat.run.calls[-1]["result"] == "not_available"
    assert _appointment_count(chat) == before
    assert _all_lines(chat) == lines_before
    chat.db.refresh(proposal)
    assert proposal.appointment_id is None
    assert financial_rows(chat.db) == money


def test_duplicate_webhook_and_repeated_execute_create_one_appointment(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    proposal = _display_two(chat)
    assert chat.send("أيوه احجزيلي", _execute_call(chat, proposal), _reply_to_execution) == "ok"
    assert chat.replay(FakeModel()) == "duplicate"
    assert chat.send("أيوه كملي", _execute_call(chat, proposal), _reply_to_execution) == "suppressed"
    assert _appointment_count(chat) == before + 1
    chat.db.refresh(proposal)
    assert len(_lines(chat, proposal.appointment_id)) == 1
    assert len(_confirmation_messages(chat)) == 1


def test_staff_takeover_before_execute_writes_nothing(multi_chat):
    chat = multi_chat
    before = _appointment_count(chat)
    lines_before = _all_lines(chat)
    proposal = _display_two(chat)
    sink_before = list(chat.sink.messages)

    def takeover_then_execute(ctx, results):
        chat.db.execute(
            text("UPDATE conversations SET owner_type='human' WHERE id=:id"), {"id": chat.c.id}
        )
        return _execute_call(chat, proposal)(ctx, results)

    assert chat.send("أيوه احجزيلي", takeover_then_execute, Reply("تمام.")) == "suppressed"
    assert _appointment_count(chat) == before
    assert _all_lines(chat) == lines_before
    assert chat.sink.messages == sink_before


def test_proposal_binds_the_full_service_list(multi_chat):
    """Approval of a two-service proposal cannot be replayed after the list changes."""
    chat = multi_chat
    first = _display_two(chat)
    second = _display(chat, _items(chat, "laser-hair-removal", "hydrafacial", "laser-hair-removal-underarm"))
    chat.db.refresh(first)
    assert first.status == "superseded"
    assert first.fingerprint != second.fingerprint
    chat.send("أيوه احجزي الأول", _execute_call(chat, first), _reply_to_execution)
    assert chat.run.calls[-1]["result"] == "conflict"
    assert UUID(second.terms["doctor_id"]) == _doctor(chat, "مريم").id


def test_package_device_is_offered_first_for_a_multi_service_visit(multi_chat):
    """BL-A13 across services: the device the customer's package is tied to is
    proposed first when it serves every requested service."""
    chat = multi_chat
    _make_laser(chat, "laser-hair-removal", [("w2-device-a", "Candela", 100000), ("w2-device-b", "Soprano", 125000)])
    _make_laser(chat, "laser-hair-removal-underarm", [("w2-device-a", "Candela", 30000), ("w2-device-b", "Soprano", 40000)])
    soprano = _device(chat, "w2-device-b")
    package = PatientPackage(
        workspace_id=chat.c.workspace_id,
        patient_id=chat.c.patient_id,
        branch_id=chat.branch.id,
        service_id=_service(chat, "laser-hair-removal").id,
        name="باقة ليزر على Soprano",
        sessions_purchased=5,
        opening_sessions_remaining=5,
        sessions_total_known=True,
        sale_price_minor=500000,
        standalone_session_price_minor_at_purchase=125000,
        currency="EGP",
        purchased_at=datetime(2026, 1, 1, tzinfo=UTC),
        expires_at=date(2027, 12, 31),
        status="active",
        source="staff",
        laser_device_key=soprano.device_key,
    )
    chat.db.add(package)
    chat.db.commit()
    _task(chat)  # the package device is the availability reference
    proposal = _display(chat, _items(chat, "laser-hair-removal", "laser-hair-removal-underarm"))
    assert proposal.terms["device_ref"] == ref("device", soprano)
    laser, underarm = proposal.terms["items"]
    assert laser["coverage"] == "covered" and laser["customer_due_minor"] == 0
    assert underarm["coverage"] == "not_covered" and underarm["price_minor"] == 40000
    display = _outbound_messages(chat)[-1].content
    assert "Soprano" in display and "Candela" not in display
    assert _package_usage_count(chat, package) == 0
