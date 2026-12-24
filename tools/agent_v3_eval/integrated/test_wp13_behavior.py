"""WP-13 acceptance: PostgreSQL behavior of the 13-tool runtime.

Covers the five handlers added in WP-13, the single-active-task rule, the
48-hour task TTL (BL-A14) and the package-device preference (BL-A13). Every
test runs the real runtime facade against the seeded disposable database.
"""

from datetime import timedelta

from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.agent_v3.tasks import Task, Update
from app.agent_v3.tools.registry import CONTRACTS
from app.core.config import settings
from app.models.appointment import Appointment
from app.models.clinic_inventory import ClinicLaserDevice, ServiceDevicePrice
from app.models.conversation import Conversation
from app.models.crm_task import CRMTask
from app.models.doctor_service import DoctorService
from app.models.handoff_request import HandoffRequest
from app.models.patient import Patient
from app.models.service import Service
from sqlalchemy import func, select

from tools.agent_v3_eval.integrated.test_w1 import (
    QUOTE_DEFAULTS,
    _booking_plan_call,
    _booking_task,
    _display_booking_proposal,
    _new_package,
    _outbound_messages,
    _package_usage_count,
    _two_devices,
    availability,
    changes,
    financial_rows,
    start,
)

OK = Reply("تمام.")


def _appointment(chat, *, start_at, status="pending", patient_id=None):
    doctor_service = chat.db.scalars(
        select(DoctorService).where(DoctorService.workspace_id == chat.c.workspace_id)
    ).first()
    appointment = Appointment(
        workspace_id=chat.c.workspace_id,
        patient_id=patient_id or chat.c.patient_id,
        branch_id=chat.branch.id,
        doctor_id=doctor_service.doctor_id,
        service_id=doctor_service.service_id,
        status=status,
        source="staff",
        start_at=start_at,
        end_at=start_at + timedelta(minutes=30),
        busy_start_at=start_at,
        busy_end_at=start_at + timedelta(minutes=30),
        duration_minutes=30,
        price_minor=100000,
        currency="EGP",
    )
    chat.db.add(appointment)
    chat.db.commit()
    return appointment


def _other_patient(chat, name="Other customer"):
    patient = Patient(workspace_id=chat.c.workspace_id, first_name=name, status="active")
    chat.db.add(patient)
    chat.db.flush()
    return patient


def _confirm(chat, appointment_ref):
    def call(ctx, results):
        return Call(
            "confirm_attendance",
            {
                "appointment_ref": appointment_ref,
                "customer_request_message_ref": ref("message", chat.inbound),
            },
        )

    return call


# ---------------------------------------------------------------- confirm_attendance


def test_confirm_attendance_inside_window_confirms_once(booking_chat):
    # chat.now is 2026-12-14 10:00 UTC; tomorrow is inside the window.
    appointment = _appointment(booking_chat, start_at=booking_chat.now + timedelta(days=1))
    money_before = financial_rows(booking_chat.db)
    assert booking_chat.send("أكد حضوري", _confirm(booking_chat, ref("appointment", appointment)), OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "ok"
    booking_chat.db.refresh(appointment)
    assert appointment.status == "confirmed"
    assert financial_rows(booking_chat.db) == money_before

    # A second request is a no-op that reports the existing confirmation.
    assert booking_chat.send("أكد تاني", _confirm(booking_chat, ref("appointment", appointment)), OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "ok"
    booking_chat.db.refresh(appointment)
    assert appointment.status == "confirmed"


def test_confirm_attendance_outside_window_is_refused(booking_chat):
    appointment = _appointment(booking_chat, start_at=booking_chat.now + timedelta(days=5))
    assert booking_chat.send("أكد حضوري", _confirm(booking_chat, ref("appointment", appointment)), OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "not_available"
    booking_chat.db.refresh(appointment)
    assert appointment.status == "pending"


def test_confirm_attendance_for_another_patient_is_not_found(booking_chat):
    other = _other_patient(booking_chat)
    appointment = _appointment(
        booking_chat, start_at=booking_chat.now + timedelta(days=1), patient_id=other.id
    )
    assert booking_chat.send("أكد حضوري", _confirm(booking_chat, ref("appointment", appointment)), OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "not_found"
    booking_chat.db.refresh(appointment)
    assert appointment.status == "pending"


def test_confirm_attendance_on_cancelled_appointment_is_conflict(booking_chat):
    appointment = _appointment(
        booking_chat, start_at=booking_chat.now + timedelta(days=1), status="cancelled"
    )
    assert booking_chat.send("أكد حضوري", _confirm(booking_chat, ref("appointment", appointment)), OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    booking_chat.db.refresh(appointment)
    assert appointment.status == "cancelled"


def test_confirm_attendance_with_stale_message_ref_is_refused(booking_chat):
    appointment = _appointment(booking_chat, start_at=booking_chat.now + timedelta(days=1))
    assert booking_chat.send("أهلا", OK) == "ok"
    stale = ref("message", booking_chat.inbound)
    call = Call(
        "confirm_attendance",
        {"appointment_ref": ref("appointment", appointment), "customer_request_message_ref": stale},
    )
    assert booking_chat.send("أكد حضوري", call, OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    booking_chat.db.refresh(appointment)
    assert appointment.status == "pending"


# ---------------------------------------------------------- create_support_request


def _support(chat, topic="complaint"):
    def call(ctx, results):
        return Call(
            "create_support_request",
            {
                "topic": topic,
                "summary": "Waited too long at reception",
                "details": None,
                "related_ref": None,
                "customer_message_ref": ref("message", chat.inbound),
            },
        )

    return call


def _crm_tasks(chat):
    return chat.db.scalar(
        select(func.count()).select_from(CRMTask).where(
            CRMTask.workspace_id == chat.c.workspace_id,
            CRMTask.conversation_id == chat.c.id,
        )
    )


def test_support_request_is_created_once_per_customer_message(booking_chat):
    assert _crm_tasks(booking_chat) == 0
    assert booking_chat.send(
        "عايز أشتكي من الانتظار", _support(booking_chat), _support(booking_chat), OK
    ) == "ok"
    first, second = (call["result"] for call in booking_chat.run.calls[-2:])
    assert first == second == "ok"
    assert _crm_tasks(booking_chat) == 1
    task = booking_chat.db.scalars(
        select(CRMTask).where(CRMTask.conversation_id == booking_chat.c.id)
    ).one()
    assert task.patient_id == booking_chat.c.patient_id
    assert task.execution_mode == "human" and task.source == "ai"


def test_support_request_contract_routes_medical_concerns_to_handoff():
    contract = CONTRACTS["create_support_request"]
    assert "medical" not in contract["input_schema"]["properties"]["topic"]["enum"]
    assert "Medical concerns must be handed to reception" in contract["description"]


# --------------------------------------------------------------- get_request_status


def test_request_status_is_scoped_to_this_customer_and_hides_staff_notes(chat):
    other = _other_patient(chat)
    other_conversation = Conversation(
        workspace_id=chat.c.workspace_id,
        patient_id=other.id,
        channel="whatsapp",
        started_at=chat.now,
    )
    chat.db.add(other_conversation)
    chat.db.flush()
    own = HandoffRequest(
        workspace_id=chat.c.workspace_id,
        conversation_id=chat.c.id,
        patient_id=chat.c.patient_id,
        status="claimed",
        category="customer_request",
        priority="normal",
        source="ai",
        reason="Customer asked about parking",
        resolution_note="STAFF-ONLY-NOTE",
        context_json={"staff_note": "STAFF-ONLY-CONTEXT"},
    )
    foreign = HandoffRequest(
        workspace_id=chat.c.workspace_id,
        conversation_id=other_conversation.id,
        patient_id=other.id,
        status="pending",
        category="customer_request",
        priority="normal",
        source="ai",
        reason="FOREIGN-PATIENT-REQUEST",
        context_json={},
    )
    chat.db.add_all([own, foreign])
    chat.db.flush()
    chat.before = financial_rows(chat.db)
    chat.handoffs = 2

    def inspect(ctx, results):
        rows = results[0]["data"]["requests"]
        assert [row["request_ref"] for row in rows] == [ref("handoff", own)]
        text_out = str(results[0])
        assert "STAFF-ONLY" not in text_out and "FOREIGN" not in text_out
        return OK

    assert chat.send(
        "طلبي وصل لفين؟",
        Call("get_request_status", {"request_ref": None, "request_kind": "all"}),
        inspect,
    ) == "ok"

    foreign_lookup = Call(
        "get_request_status", {"request_ref": ref("handoff", foreign), "request_kind": "handoff"}
    )
    assert chat.send("وطلب ده؟", foreign_lookup, OK) == "ok"
    assert chat.run.calls[-1]["result"] == "not_found"
    chat.allow_business_writes = True  # rows were inserted by the test itself
    assert financial_rows(chat.db) == chat.before


# ------------------------------------------------------- record_contact_preference


def test_marketing_consent_changes_and_whatsapp_opt_in_does_not(booking_chat):
    patient = booking_chat.db.get(Patient, booking_chat.c.patient_id)
    whatsapp_before = (patient.whatsapp_opt_in, patient.whatsapp_opt_in_at)
    target = not bool(patient.marketing_consent)

    def record(ctx, results):
        return Call(
            "record_contact_preference",
            {
                "preference": "marketing_consent",
                "value": target,
                "customer_request_message_ref": ref("message", booking_chat.inbound),
            },
        )

    assert booking_chat.send("ابعتولي العروض", record, OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "ok"
    booking_chat.db.refresh(patient)
    assert patient.marketing_consent is target
    assert (patient.whatsapp_opt_in, patient.whatsapp_opt_in_at) == whatsapp_before

    forbidden = Call(
        "record_contact_preference",
        {
            "preference": "whatsapp_opt_in",
            "value": True,
            "customer_request_message_ref": ref("message", booking_chat.inbound),
        },
    )
    assert booking_chat.send("فعلولي الواتساب", forbidden) == "failed"
    booking_chat.db.refresh(patient)
    assert (patient.whatsapp_opt_in, patient.whatsapp_opt_in_at) == whatsapp_before


# ---------------------------------------------------------------- get_package_status


def test_package_status_is_read_only(chat):
    _new_package(chat)
    chat.db.commit()
    chat.before = changes(chat.db)
    money_before = financial_rows(chat.db)

    def inspect(ctx, results):
        packages = results[0]["data"]["packages"]
        assert len(packages) == 1 and packages[0]["sessions_remaining"] == 5
        return OK

    assert chat.send(
        "الباقة فيها كام جلسة؟",
        Call(
            "get_package_status",
            {
                "service_ref": None,
                "include_offers": True,
                "include_refund_quotes": True,
                "include_pulse_details": True,
            },
        ),
        inspect,
    ) == "ok"
    assert financial_rows(chat.db) == money_before
    # The fixture teardown also asserts no business-table writes for this turn.


# --------------------------------------------------------------- task lifecycle


def test_single_active_task_pauses_previous_and_supersedes_its_proposal(booking_chat):
    first_task = _booking_task(booking_chat)
    first_proposal = _display_booking_proposal(booking_chat)
    assert first_proposal.status == "ready_for_approval"

    # A new, unrelated booking request starts a second task.
    args = availability(booking_chat, "21:00").arguments
    args["requested_date"] = "2026-12-21"
    assert booking_chat.send(
        "وعايزة كمان ميعاد الاتنين الجاي ٩ بالليل",
        Call("find_availability", args),
        Reply("الموعد متاح.", update=Update(source=0)),
    ) == "ok"
    booking_chat.db.refresh(first_task)
    booking_chat.db.refresh(first_proposal)
    open_tasks = list(
        booking_chat.db.scalars(
            select(Task).where(Task.conversation_id == booking_chat.c.id, Task.status == "open")
        )
    )
    assert len(open_tasks) == 1 and open_tasks[0].id != first_task.id
    assert first_task.status == "paused"
    assert first_proposal.status == "superseded"

    # Approving the old proposal can no longer book anything.
    assert booking_chat.click() == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    assert first_proposal.appointment_id is None


def test_task_ttl_is_48_hours(chat):
    assert settings.agent_v3_task_ttl_hours == 48
    task = start(chat)
    price = Reply("الجلسة بـ{{price}}", (Claim("price", 0, "{{price}}"),))

    chat.now = task.last_activity + timedelta(hours=47, minutes=59)
    assert chat.send("بكام؟", chat.quote, price) == "ok"
    assert chat.model.contexts[0]["tasks"][0]["status"] == "open"

    chat.now = task.last_activity + timedelta(hours=48)
    assert chat.send("بكام دلوقتي؟", chat.quote, price) == "ok"
    assert chat.model.contexts[0]["tasks"] == [{"goal": "booking", "status": "expired"}]
    chat.expected_tasks = ["expired"]


def test_proposal_ttl_is_24_hours(booking_chat):
    _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    assert proposal.expires_at - proposal.created_at == timedelta(hours=24)


# ------------------------------------------------- BL-A13 package device preference


def _package_on(chat, device):
    package = _new_package(chat)
    package.laser_device_key = device.device_key
    chat.db.flush()
    return package


def test_package_device_is_offered_first_and_booked_without_using_the_package(booking_chat):
    _candela, soprano = _two_devices(booking_chat)
    package = _package_on(booking_chat, soprano)
    money_before = financial_rows(booking_chat.db)
    soprano_ref = ref("device", soprano)

    def check_quote(ctx, results):
        (quote,) = results[0]["data"]["quotes"]
        assert quote["device_ref"] == soprano_ref
        assert quote["package_coverage"] == "covered" and quote["price_minor"] is None
        return availability(booking_chat, "20:00")

    def check_availability(ctx, results):
        assert results[1]["outcome"] == "ok"
        assert results[1]["data"]["exact_slot"]["device_ref"] == soprano_ref
        return Reply("الموعد متاح.", update=Update(source=1))

    quote = Call(
        "quote_services",
        dict(
            **booking_chat.base,
            items=[booking_chat.item],
            requested_date="2026-12-17",
            requested_time="20:00",
            package_device_declined=None,
        ),
    )
    assert booking_chat.send(
        "عايزة أحجز ليزر الخميس الساعة ٨ بالليل", quote, check_quote, check_availability
    ) == "ok"

    proposal = _display_booking_proposal(booking_chat)
    assert proposal.terms["device_ref"] == soprano_ref
    assert proposal.terms["coverage"] == "covered"
    display = _outbound_messages(booking_chat)[-1].content
    assert "Soprano" in display and "Candela" not in display
    assert "مغطاة بالباقة" in display and "١٢٥٠" not in display

    assert booking_chat.click() == "ok"
    booking_chat.db.refresh(proposal)
    appointment = booking_chat.db.get(Appointment, proposal.appointment_id)
    assert appointment.laser_device_key == soprano.device_key
    assert _package_usage_count(booking_chat, package) == 0
    assert financial_rows(booking_chat.db) == money_before


def test_customer_can_decline_package_device_and_choose_another(booking_chat):
    candela, soprano = _two_devices(booking_chat)
    package = _package_on(booking_chat, soprano)
    _booking_task(booking_chat)
    first = _display_booking_proposal(booking_chat)
    assert first.terms["device_ref"] == ref("device", soprano)

    # Customer declines and names the other device (OD-08a applies again).
    task = booking_chat.db.scalars(
        select(Task).where(Task.conversation_id == booking_chat.c.id, Task.status == "open")
    ).one()
    args = availability(booking_chat, "20:00").arguments
    args["device_ref"] = ref("device", candela)
    assert booking_chat.send(
        "لا، عايزة على Candela",
        Call("find_availability", args),
        Reply("الموعد متاح.", update=Update(source=0, task_ref=ref("task", task))),
    ) == "ok"
    booking_chat.db.refresh(first)
    assert first.status == "superseded"
    second = _display_booking_proposal(booking_chat, device_ref=ref("device", candela))
    assert second.terms["device_ref"] == ref("device", candela)
    assert second.terms["coverage"] == "not_covered"
    assert second.terms["price_minor"] == 100000
    assert "١٠٠٠" in _outbound_messages(booking_chat)[-1].content
    assert _package_usage_count(booking_chat, package) == 0


def _refused_device(chat, device):
    def check(ctx, results):
        assert (results[0].get("error") or {}).get("code") in {"device_choice_not_grounded", "device_selection_changed"}
        return OK

    assert chat.send("كمّل الحجز", _booking_plan_call(chat, device_ref=ref("device", device)), check) == "ok"


def test_the_plan_may_name_the_package_device(booking_chat):
    """BL-A13. The quote returns that device, so repeating it in the plan is not a new choice."""
    candela, soprano = _two_devices(booking_chat)
    _package_on(booking_chat, soprano)
    _booking_task(booking_chat)
    _refused_device(booking_chat, candela)  # Nobody chose the other device.

    named = _display_booking_proposal(booking_chat, device_ref=ref("device", soprano))
    assert named.terms["device_ref"] == ref("device", soprano)
    assert named.terms["coverage"] == "covered"

    task = booking_chat.db.scalars(
        select(Task).where(Task.conversation_id == booking_chat.c.id, Task.status == "open")
    ).one()
    declined = availability(booking_chat, "20:00").arguments | {"package_device_declined": True}
    update = Update(source=0, task_ref=ref("task", task))
    assert booking_chat.send(
        "لا، جهاز تاني", Call("find_availability", declined), Reply("الموعد متاح.", update=update)
    ) == "ok"
    _refused_device(booking_chat, soprano)
    assert _display_booking_proposal(booking_chat, device_ref=ref("device", candela)).terms["device_ref"] == ref(
        "device", candela
    )


def test_inactive_package_does_not_steer_device(booking_chat):
    _candela, soprano = _two_devices(booking_chat)
    package = _package_on(booking_chat, soprano)
    package.status = "cancelled"
    booking_chat.db.flush()

    def options(ctx, results):
        assert results[0]["outcome"] == "needs_choice"
        return Reply(
            "{{device_options}}",
            (Claim("device_options", 0, "{{device_options}}"),),
            Update(source=0),
        )

    assert booking_chat.send(
        "عايزة أحجز ليزر الخميس الساعة ٨ بالليل", availability(booking_chat, "20:00"), options
    ) == "ok"
    assert "Candela" in booking_chat.sink.messages[-1]
    assert "Soprano" in booking_chat.sink.messages[-1]


def _third_device(chat):
    service_id = chat.db.scalars(
        select(Service.id).filter_by(workspace_id=chat.c.workspace_id, slug="laser-hair-removal")
    ).one()
    device = ClinicLaserDevice(
        workspace_id=chat.c.workspace_id, device_key="w2-device-c", name="GentleMax", is_active=True
    )
    chat.db.add(device)
    chat.db.flush()
    chat.db.add(
        ServiceDevicePrice(
            workspace_id=chat.c.workspace_id,
            service_id=service_id,
            device_key=device.device_key,
            device_name=device.name,
            price_minor=90000,
            duration_minutes=45,
            currency="EGP",
            is_active=True,
        )
    )
    chat.db.flush()
    return device


def test_decline_lists_the_other_devices_with_prices(booking_chat):
    """Owner decision 15 Dec: after a decline, list the remaining devices."""
    candela, soprano = _two_devices(booking_chat)
    gentle = _third_device(booking_chat)
    package = _package_on(booking_chat, soprano)
    _booking_task(booking_chat)
    first = _display_booking_proposal(booking_chat)
    assert first.terms["device_ref"] == ref("device", soprano)
    task = booking_chat.db.scalars(
        select(Task).where(Task.conversation_id == booking_chat.c.id, Task.status == "open")
    ).one()

    quote = Call(
        "quote_services",
        dict(**booking_chat.base, items=[booking_chat.item], **QUOTE_DEFAULTS) | {"package_device_declined": True},
    )
    declined = availability(booking_chat, "20:00").arguments | {"package_device_declined": True}

    def check(ctx, results):
        refs = {q["device_ref"] for q in results[0]["data"]["quotes"]}
        assert refs == {ref("device", candela), ref("device", gentle)}
        assert results[1]["outcome"] == "needs_choice"
        assert {o["device_ref"] for o in results[1]["data"]["device_options"]} == refs
        return Reply(
            "{{device_options}}",
            (Claim("device_options", 0, "{{device_options}}"),),
            Update(source=1, task_ref=ref("task", task)),
        )

    assert booking_chat.send(
        "لا مش عايزة الجهاز ده", quote, Call("find_availability", declined), check
    ) == "ok"
    options_text = booking_chat.sink.messages[-1]
    assert "Candela" in options_text and "GentleMax" in options_text
    assert "Soprano" not in options_text
    assert "١٠٠٠" in options_text and "٩٠٠" in options_text
    booking_chat.db.refresh(first)
    booking_chat.db.refresh(task)
    assert first.status == "superseded"
    assert task.constraints["package_device_declined"] is True

    # Two devices remain, so planning without a choice asks instead of
    # falling back to the package device.
    assert booking_chat.send("جهزي الحجز", _booking_plan_call(booking_chat), OK) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "needs_clarification"

    picked = availability(booking_chat, "20:00").arguments | {
        "device_ref": ref("device", gentle),
        "package_device_declined": True,
    }
    assert booking_chat.send(
        "GentleMax",
        Call("find_availability", picked),
        Reply("الموعد متاح.", update=Update(source=0, task_ref=ref("task", task))),
    ) == "ok"
    second = _display_booking_proposal(booking_chat, device_ref=ref("device", gentle))
    assert second.terms["device_ref"] == ref("device", gentle)
    assert second.terms["coverage"] == "not_covered" and second.terms["price_minor"] == 90000
    assert _package_usage_count(booking_chat, package) == 0


def test_decline_with_one_other_device_books_that_device(booking_chat):
    candela, soprano = _two_devices(booking_chat)
    _package_on(booking_chat, soprano)
    _booking_task(booking_chat)
    _display_booking_proposal(booking_chat)
    task = booking_chat.db.scalars(
        select(Task).where(Task.conversation_id == booking_chat.c.id, Task.status == "open")
    ).one()
    declined = availability(booking_chat, "20:00").arguments | {"package_device_declined": True}

    def check(ctx, results):
        assert results[0]["outcome"] == "ok"
        assert results[0]["data"]["exact_slot"]["device_ref"] == ref("device", candela)
        return Reply("الموعد متاح.", update=Update(source=0, task_ref=ref("task", task)))

    assert booking_chat.send("لا، جهاز تاني", Call("find_availability", declined), check) == "ok"
    proposal = _display_booking_proposal(booking_chat)
    assert proposal.terms["device_ref"] == ref("device", candela)
    assert proposal.terms["coverage"] == "not_covered" and proposal.terms["price_minor"] == 100000

    # A later time correction keeps the decline on the same task.
    later = availability(booking_chat, "21:00").arguments
    assert booking_chat.send(
        "خليها ٩",
        Call("find_availability", later),
        Reply("الموعد متاح.", update=Update(source=0, task_ref=ref("task", task))),
    ) == "ok"
    booking_chat.db.refresh(task)
    assert task.constraints["package_device_declined"] is True
