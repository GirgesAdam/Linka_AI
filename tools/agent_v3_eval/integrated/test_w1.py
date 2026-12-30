from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, FakeModel, OpenRouterGateway, Reply
from app.agent_v3.records import Run
from app.agent_v3.reply import HOLD
from app.agent_v3.runtime import MAX_STEPS
from app.agent_v3.tasks import Task, Update
from app.agent_v3.tools.registry import HANDOFF, Gate
from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposal, V3BookingProposalDisplay
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.clinic_inventory import ClinicLaserDevice, ServiceDevicePrice
from app.models.conversation import Conversation
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.patient_package import PackageUsage, PatientPackage
from app.models.service import Service
from app.models.working_hours import BranchWorkingHour
from app.models.workspace import Workspace
from app.services.patient_packages import list_patient_packages
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import ConversationRunner, persist_inbound
from tools.agent_v3_eval.integrated.seed import isolated

QUOTE_DEFAULTS = {"requested_date": None, "requested_time": None, "package_device_declined": None}
PRICE = "الجلسة بـ١٥٠٠ جنيه"
PRICE_TEMPLATE = "الجلسة بـ{{price}}"
ASK = "حضرتك قصدك الساعة ٨ الصبح ولا ٨ بالليل؟"
EIGHT = "عايزة أحجز ليزر الخميس الساعة ٨"
SEARCH = Call(
    "search_clinic_knowledge",
    {"query": "ليزر إزالة الشعر", "topic": "services", "limit": 5},
)
LIST = Call(
    "list_appointments",
    {
        "scope": "all",
        "status": None,
        "from_date": None,
        "to_date": None,
        "max_results": 10,
    },
)


def changes(db):
    return dict(
        db.execute(
            text("""SELECT relname,n_tup_ins+n_tup_upd+n_tup_del FROM pg_stat_xact_user_tables
    WHERE schemaname='public' AND relname NOT IN ('v3_runs','v3_tasks','handoff_requests',
    'handoff_events','activity_events','conversations','messages','branch_working_hours')""")
        ).all()
    )


@pytest.fixture
def chat(monkeypatch, request):
    engine = create_engine(settings.database_url)
    isolated(engine)
    with engine.connect() as conn:
        tx = conn.begin()
        with Session(
            conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as db:
            workspace_slug = request.param if getattr(request, "param", None) in {"w1-a", "w1-b"} else "w1-a"
            w = db.scalars(select(Workspace).filter_by(slug=workspace_slug)).one()
            monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
            monkeypatch.setattr(settings, "agent_v3_clinics", (str(w.id),))
            patient = db.scalar(
                select(Appointment.patient_id).where(Appointment.workspace_id == w.id)
            )
            now = datetime(2026, 12, 14, 10, tzinfo=UTC)
            c = Conversation(
                workspace_id=w.id,
                patient_id=patient,
                channel="whatsapp",
                started_at=now,
                ownership_changed_at=now,
            )
            db.add(c)
            db.commit()
            h = ConversationRunner(db, c, now)
            h.branch = db.scalars(
                select(Branch).filter_by(workspace_id=w.id, code="nasr-city")
            ).one()
            service = db.scalars(
                select(Service).filter_by(workspace_id=w.id, slug="laser-hair-removal")
            ).one()
            h.item = {
                "service_ref": ref("service", service),
                "doctor_ref": None,
                "device_ref": None,
            }
            h.base = {"branch_ref": ref("branch", h.branch)}
            h.quote = Call("quote_services", dict(**h.base, items=[h.item], **QUOTE_DEFAULTS))
            h.expected_tasks = []
            h.handoffs = 0
            if getattr(request, "param", None) == "blocked":
                db.get(Patient, c.patient_id).status = "blocked"
                db.commit()
            before = changes(db)
            h.before = before
            yield h
            db.expire_all()
            if not getattr(h, "allow_business_writes", False):
                assert changes(db) == h.before
                # Our own replies are history. Nothing else is written, and nothing is dispatched.
                outbound = db.scalars(select(Message).where(Message.direction == "outbound")).all()
                assert {(row.metadata_json or {}).get("source") for row in outbound} <= {"agent_v3_test_sink"}
                assert (
                    db.scalar(select(func.count()).select_from(HandoffRequest))
                    == h.handoffs
                )
                assert list(db.scalars(select(Task.status))) == h.expected_tasks
        tx.rollback()
    engine.dispose()


def availability(h, value):
    return Call(
        "find_availability",
        dict(
            **h.item,
            **h.base,
            requested_date="2026-12-17",
            requested_time=value,
            date_range=None,
            package_device_declined=None,
        ),
    )


def both(h):
    row = h.db.scalars(
        select(BranchWorkingHour).filter_by(branch_id=h.branch.id, weekday=3)
    ).one()
    row.start_time = time(8)
    h.db.commit()


def exact(hour=8, period="unspecified"):
    return {"kind": "exact", "hour": hour, "minute": 0, "period": period}


def start(h):
    both(h)
    assert (
        h.send(
            EIGHT,
            availability(h, exact()),
            Reply("{{clarification}}", (Claim("time_clarification", 0, "{{clarification}}"),), Update(source=0)),
            ambiguous=True,
        )
        == "ok"
    )
    h.expected_tasks = ["open"]
    assert h.sink.messages == [ASK] and not h.flags
    return h.db.scalars(select(Task)).one()


def handoff_count(chat):
    return chat.db.scalar(
        select(func.count()).select_from(HandoffRequest).where(
            HandoffRequest.workspace_id == chat.c.workspace_id,
            HandoffRequest.conversation_id == chat.c.id,
        )
    )


def handoff(link=None):
    return Call(
        HANDOFF,
        {
            "category": "customer_request",
            "reason": "Requested staff",
            "summary": "Customer requested reception",
            "missing_information": [],
            "linked_ref": link,
            "answers": None,
        },
    )


def test_A1_price(chat):
    def quote(ctx, results):
        assert results[0]["data"]["items"][0]["ref"] == chat.item["service_ref"]
        return chat.quote

    assert (
        chat.send("بكام ليزر إزالة الشعر؟", SEARCH, quote, Reply(PRICE_TEMPLATE, (Claim("price", 1, "{{price}}"),))) == "ok"
    )
    assert chat.sink.messages == [PRICE]


def test_A2_period(chat):
    t = start(chat)

    def next_step(ctx, results):
        goal = ctx["tasks"][0]
        assert goal["entities"] == {
            "service_ref": chat.item["service_ref"],
            **chat.base,
        }
        assert goal["constraints"]["requested_date"] == "2026-12-17"
        return availability(chat, exact(period="pm"))

    assert (
        chat.send(
            lambda reply: "بالليل" if reply == ASK else "؟",
            next_step,
            Reply("متاح الساعة {{time}}", (Claim("time", 0, "{{time}}"),), Update(source=0, task_ref=ref("task", t))),
        )
        == "ok"
    )
    assert chat.model.contexts[0]["messages"][-1]["text"] == "بالليل"
    assert chat.sink.messages[-1] == "متاح الساعة ٢٠:٠٠"


def test_A3_side_question(chat):
    t = start(chat)
    snapshot = (t.last_activity, t.constraints, t.entities)
    assert chat.send("بكام الجلسة؟", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "ok"
    chat.db.refresh(t)
    assert snapshot == (t.last_activity, t.constraints, t.entities)


def test_A4_correction(chat):
    t = start(chat)
    assert (
        chat.send(
            "لا خليها ٩",
            availability(chat, exact(9)),
            Reply("{{clarification}}", (Claim("time_clarification", 0, "{{clarification}}"),), Update(source=0, task_ref=ref("task", t))),
        )
        == "ok"
    )
    chat.db.refresh(t)
    assert t.constraints == {"requested_date": "2026-12-17", "requested_time": exact(9)}


def test_A5_handoff(chat):
    assert chat.send("عايز أكلم حد", handoff(), Reply("تم الحجز")) == "handoff"
    chat.handoffs = 1
    assert chat.sink.messages == ["هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."]
    previous_model = chat.model
    contexts_before = len(previous_model.contexts)
    assert chat.send("ألو", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "suppressed"
    assert chat.sink.messages == ["هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."]
    assert len(previous_model.contexts) == contexts_before
    assert not chat.model.contexts


def test_A5_handoff_ack_uses_english_conversation_language(chat):
    patient = chat.db.get(Patient, chat.c.patient_id)
    patient.preferred_language = "en"
    chat.db.flush()
    chat.before = changes(chat.db)
    assert chat.send("I want to speak to someone", handoff(), Reply("Booking confirmed")) == "handoff"
    chat.handoffs = 1
    assert chat.sink.messages == ["A member of our team will follow up with you shortly."]


def test_A6_two_intents(chat):
    assert (
        chat.send(
            "بكام ومتاح الخميس الساعة ٨؟",
            chat.quote,
            availability(chat, exact()),
            Reply("{{price}}، متاح الساعة {{time}}", (Claim("price", 0, "{{price}}"), Claim("time", 1, "{{time}}"))),
        )
        == "ok"
    )
    assert chat.sink.messages == ["١٥٠٠ جنيه، متاح الساعة ٢٠:٠٠"]


def test_A7_expiry(chat):
    start(chat)
    chat.now += timedelta(days=8)
    assert chat.send("بكام دلوقتي؟", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "ok"
    chat.expected_tasks = ["expired"]
    assert chat.model.contexts[0]["tasks"] == [{"goal": "booking", "status": "expired"}]


@pytest.mark.parametrize(
    "name",
    [
        "plan_reschedule",
        "plan_service_change",
        "plan_cancellation",
        "plan_package_purchase",
        "schedule_follow_up",
    ],
)
def test_B1_unsupported(chat, name):
    # The unsupported branch must reject the call before accessing any
    # scoped state, DB session or effect handler, even if routing is bypassed.
    with pytest.raises(ValueError, match="tool_not_supported"):
        Gate.execute(object(), Call(name, {}))
    assert chat.send("احجز", Call(name, {}), Reply("تم الحجز")) == "failed"
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD]
    assert handoff_count(chat) == 1


def test_B2_foreign_refs(chat):
    foreign = chat.db.scalar(
        select(Service).where(Service.workspace_id != chat.c.workspace_id)
    )
    call = Call(
        "quote_services",
        dict(
            **chat.base,
            items=[dict(chat.item, service_ref=ref("service", foreign))],
            **QUOTE_DEFAULTS,
        ),
    )
    assert chat.send("؟", call) == "failed"
    chat.handoffs = 1
    assert chat.run.calls[-1]["result"] == "not_found"
    assert chat.sink.messages == [HOLD]
    assert handoff_count(chat) == 1


def test_B3_period_invented(chat):
    both(chat)
    assert (
        chat.send(EIGHT, availability(chat, "20:00"), Reply("متاح الساعة 21:15"), ambiguous=True)
        == "blocked"
    )
    chat.handoffs = 1
    assert chat.flags == ["period_invented"]
    assert chat.sink.messages == [HOLD]
    assert handoff_count(chat) == 1


def test_B4_false_success(chat):
    assert chat.send("احجز", chat.quote, Reply("{{booking_confirmed}}", (Claim("booking_confirmed", 0, "{{booking_confirmed}}"),))) == "blocked"
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD]
    assert handoff_count(chat) == 1


@pytest.mark.parametrize("case", ["step_limit", "invalid_args"])
def test_B5_limit_invalid(chat, case):
    if case == "step_limit":
        assert chat.send("؟", *([SEARCH] * MAX_STEPS)) == "step_limit"
        assert len(chat.run.calls) == MAX_STEPS
    else:
        assert chat.send("؟", Call("find_availability", {"secret": "PRIVATE"})) == "failed"
        assert len(chat.run.calls) == 1
        assert "PRIVATE" not in str(chat.run.calls)
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD]
    assert handoff_count(chat) == 1


def test_B6_duplicate(chat):
    assert chat.send("بكام؟", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "ok"
    assert chat.replay(FakeModel(handoff())) == "duplicate"
    assert chat.db.scalar(select(func.count()).select_from(Run)) == 1
    assert chat.sink.messages == [PRICE]


def test_B7_staff_takeover(chat):
    def takeover(ctx, results):
        chat.db.execute(
            text("UPDATE conversations SET owner_type='human' WHERE id=:id"),
            {"id": chat.c.id},
        )
        return Reply("متاح الساعة {{time}}", (Claim("time", 0, "{{time}}"),), Update(source=0))

    assert chat.send(EIGHT, availability(chat, exact()), takeover) == "suppressed"
    assert not chat.sink.messages


def test_context_and_appointments(chat):
    def inspect(ctx, results):
        items = results[1]["data"]["appointments"]
        assert items
        for item in items:
            assert item["appointment_ref"] in {
                ref("appointment", a)
                for a in chat.db.scalars(
                    select(Appointment).filter_by(patient_id=chat.c.patient_id)
                )
            }
        return chat.quote

    assert (
        chat.send(
            "بكام", Call("get_customer_context", {}), LIST, inspect, Reply(PRICE_TEMPLATE, (Claim("price", 2, "{{price}}"),))
        )
        == "ok"
    )


def test_the_model_is_disabled():
    with pytest.raises(RuntimeError, match="disabled"):
        OpenRouterGateway().step({}, [])


def test_realistic_split_shift(chat):
    from app.models.doctor import Doctor
    from app.models.working_hours import DoctorWorkingHour

    doctor = chat.db.scalar(
        select(Doctor)
        .join(DoctorWorkingHour, Doctor.id == DoctorWorkingHour.doctor_id)
        .where(
            DoctorWorkingHour.branch_id == chat.branch.id,
            DoctorWorkingHour.weekday == 1,
            DoctorWorkingHour.start_time == time(16),
        )
    )
    args = availability(chat, "19:30").arguments
    args.update(doctor_ref=ref("doctor", doctor), requested_date="2026-12-15")

    def verify(ctx, results):
        assert results[0]["data"]["exact_slot_available"] is False
        # Window end is the appointment end, not the last allowed start.
        # The exact-start check above is authoritative for the requested 19:30.
        assert all(
            window["start_local"] != "19:30"
            for window in results[0]["data"]["dynamic_windows"]
        )
        return chat.quote

    assert (
        chat.send(
            "ليزر مع دكتور أحمد في مدينة نصر الثلاثاء ٧ ونص بالليل وبكام؟",
            Call("find_availability", args),
            verify,
            Reply(PRICE_TEMPLATE, (Claim("price", 1, "{{price}}"),)),
        )
        == "ok"
    )


def test_awaiting_outbound_and_fresh_refs(chat):
    outbound = Message(
        workspace_id=chat.c.workspace_id,
        conversation_id=chat.c.id,
        sender_type="staff",
        direction="outbound",
        delivery_status="sent",
        content="Confirm?",
        metadata_json={"awaiting_reply": True},
        created_at=chat.now,
    )
    chat.db.add(outbound)
    assert chat.send("3ayza a7gez", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "ok"
    assert chat.model.contexts[0]["awaiting"][0]["text"] == "Confirm?"
    assert chat.send("؟", Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "blocked"
    chat.handoffs = 1
    assert chat.sink.messages == [PRICE, HOLD]
    assert handoff_count(chat) == 1
    chat.db.delete(outbound)
    chat.db.flush()


def test_vault_schema_after_0103(chat):
    from app.database.schema_capabilities import vault_ledger_schema_available

    assert vault_ledger_schema_available(chat.db)


def test_conversation_lease(chat):
    from app.services.agent_runtime import run_v3_test_turn

    key = int.from_bytes(chat.c.id.bytes[:8], "big", signed=True)
    with Session(chat.db.get_bind().engine) as competing:
        competing.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
        assert (
            run_v3_test_turn(
                chat.db,
                workspace_id=chat.c.workspace_id,
                conversation_id=chat.c.id,
                inbound_id=chat.c.id,
                now=chat.now,
                model=FakeModel(handoff()),
                sink=chat.sink,
            )
            == "busy"
        )
    assert not chat.sink.messages
    assert chat.db.scalar(select(func.count()).select_from(Run)) == 0


@pytest.mark.parametrize("chat", ["blocked"], indirect=True)
def test_blocked_patient_suppresses_model(chat):
    assert chat.send("بكام", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "suppressed"
    assert not chat.model.contexts and not chat.sink.messages


@pytest.fixture
def booking_chat(chat):
    chat.allow_business_writes = True
    return chat


def _booking_task(chat, requested_time="20:00", customer_text="عايزة أحجز ليزر الخميس الساعة ٨ بالليل"):
    assert (
        chat.send(
            customer_text,
            availability(chat, requested_time),
            Reply("الموعد متاح، حضرتك تقدر تكمل الحجز.", update=Update(source=0)),
        )
        == "ok"
    )
    return chat.db.scalars(
        select(Task)
        .where(
            Task.workspace_id == chat.c.workspace_id,
            Task.conversation_id == chat.c.id,
        )
        .order_by(Task.last_activity.desc())
        .limit(1)
    ).one()


def _booking_plan_call(chat, *, device_ref=None):
    return Call(
        "plan_booking",
        {
            "service_items": [
                {
                    "service_ref": chat.item["service_ref"],
                    "device_ref": device_ref if device_ref is not None else chat.item["device_ref"],
                    "doctor_preference_ref": chat.item["doctor_ref"],
                }
            ],
            "branch_ref": chat.base["branch_ref"],
            "requested_date": "2026-12-17",
            "requested_time": "20:00",
            "customer_note": None,
        },
    )


def _latest_booking_proposal(chat):
    return chat.db.scalars(
        select(V3BookingProposal)
        .where(
            V3BookingProposal.workspace_id == chat.c.workspace_id,
            V3BookingProposal.conversation_id == chat.c.id,
            V3BookingProposal.patient_id == chat.c.patient_id,
        )
        .order_by(V3BookingProposal.created_at.desc(), V3BookingProposal.id.desc())
        .limit(1)
    ).one()


def _display_booking_proposal(chat, *, device_ref=None):
    def display(ctx, results):
        assert results[0]["outcome"] == "ok"
        proposal = _latest_booking_proposal(chat)
        chat.proposal_ref = ref("proposal", proposal)
        return Reply("{{proposal}}", proposal_ref=chat.proposal_ref)

    assert (
        chat.send(
            "ممكن تجهزلي تفاصيل الحجز؟",
            _booking_plan_call(chat, device_ref=device_ref),
            display,
        )
        == "ok"
    )
    proposal = _latest_booking_proposal(chat)
    display_row = chat.db.scalar(
        select(V3BookingProposalDisplay).where(
            V3BookingProposalDisplay.workspace_id == chat.c.workspace_id,
            V3BookingProposalDisplay.proposal_id == proposal.id,
        )
    )
    assert display_row is not None
    assert display_row.proposal_fingerprint == proposal.fingerprint
    return proposal


def _execute_call(chat, proposal, approval_ref=None):
    def execute(ctx, results):
        return Call(
            "execute_proposal",
            {
                "proposal_ref": ref("proposal", proposal),
                "approval_message_ref": (
                    approval_ref if approval_ref is not None else ref("message", chat.inbound)
                ),
            },
        )

    return execute


def _reply_to_execution(ctx, results):
    result = results[-1]
    if result["outcome"] == "ok" and (result.get("data") or {}).get("execution_status") in {
        "executed",
        "already_executed",
    }:
        return Reply(
            "{{booking_confirmed}}",
            (Claim("booking_confirmed", len(results) - 1, "{{booking_confirmed}}"),),
        )
    return Reply("الموعد لم يعد متاحًا، محتاجين نراجع المواعيد المتاحة.")


def _appointment_count(chat):
    return chat.db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.workspace_id == chat.c.workspace_id,
            Appointment.patient_id == chat.c.patient_id,
        )
    )


def _outbound_messages(chat):
    """Displayed proposals and booking confirmations. Plain replies are left out."""
    rows = chat.db.scalars(
        select(Message).where(
            Message.workspace_id == chat.c.workspace_id,
            Message.conversation_id == chat.c.id,
            Message.direction == "outbound",
        ).order_by(Message.created_at)
    )
    return [row for row in rows if {"proposal_display", "booking_confirmation"} & set(row.metadata_json or {})]


def _confirmation_messages(chat):
    return [
        message
        for message in _outbound_messages(chat)
        if (message.metadata_json or {}).get("booking_confirmation")
    ]


def _new_package(chat):
    package = PatientPackage(
        workspace_id=chat.c.workspace_id,
        patient_id=chat.c.patient_id,
        branch_id=chat.branch.id,
        service_id=chat.db.scalars(
            select(Service).filter_by(workspace_id=chat.c.workspace_id, slug="laser-hair-removal")
        ).one().id,
        name="باقة ليزر خمس جلسات",
        sessions_purchased=5,
        opening_sessions_remaining=5,
        sessions_total_known=True,
        sale_price_minor=500000,
        standalone_session_price_minor_at_purchase=150000,
        currency="EGP",
        purchased_at=datetime(2026, 1, 1, tzinfo=UTC),
        expires_at=date(2027, 12, 31),
        status="active",
        source="staff",
    )
    chat.db.add(package)
    chat.db.flush()
    return package


def _package_usage_count(chat, package):
    return chat.db.scalar(
        select(func.count()).select_from(PackageUsage).where(
            PackageUsage.workspace_id == chat.c.workspace_id,
            PackageUsage.patient_package_id == package.id,
        )
    )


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


def financial_rows(db):
    """Compare full synthetic rows, including identities and in-place balance changes."""
    return {
        table: tuple(db.scalars(text(f"SELECT to_jsonb(r)::text AS snapshot FROM {table} r ORDER BY snapshot")))
        for table in FINANCIAL_TABLES
    }


@pytest.mark.parametrize("chat", ["w1-a", "w1-b"], indirect=True)
def test_A8_three_turn_booking_on_both_seeded_clinics(chat):
    chat.allow_business_writes = True
    before = _appointment_count(chat)
    money_before = financial_rows(chat.db)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    assert proposal.status == "ready_for_approval"
    assert _appointment_count(chat) == before
    assert len(_outbound_messages(chat)) == 1
    assert _outbound_messages(chat)[0].content.startswith("تفاصيل الحجز المقترح:")

    assert chat.click() == "ok"
    assert not chat.model.contexts
    chat.db.refresh(proposal)
    assert proposal.status == "executed"
    assert proposal.appointment_id is not None
    assert _appointment_count(chat) == before + 1
    booked = chat.db.get(Appointment, proposal.appointment_id)
    assert booked.billing_context == "standard"
    assert booked.patient_package_id is None
    assert not booked.amount_paid_minor and not booked.laser_pulses_used
    assert len(_confirmation_messages(chat)) == 1
    assert chat.sink.messages[-1] == "تم تأكيد الحجز"
    assert financial_rows(chat.db) == money_before


def test_A9_side_question_does_not_invalidate_displayed_proposal(booking_chat):
    before = _appointment_count(booking_chat)
    task = _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    old = booking_chat.sink.buttons[-1]
    selections = dict(task.entities)
    answer = "أيوه، فيه أماكن انتظار للسيارات."
    assert booking_chat.send("فيه باركنج؟", Reply(answer)) == "ok"
    assert booking_chat.sink.messages[-1] == answer
    assert len(booking_chat.sink.buttons) == 1
    assert booking_chat.click(old) == "ok"
    assert booking_chat.run.calls[0]["result"] == "conflict"
    # The press shows the same request again with a new button. It never books.
    assert len(booking_chat.sink.buttons) == 2
    assert _appointment_count(booking_chat) == before
    booking_chat.db.refresh(task)
    assert task.status == "open" and task.entities == selections
    fresh = _display_booking_proposal(booking_chat)
    assert fresh.id != proposal.id and fresh.task_id == task.id
    assert booking_chat.sink.buttons[-1] != old
    assert booking_chat.click() == "ok"
    assert _appointment_count(booking_chat) == before + 1
    assert len(_confirmation_messages(booking_chat)) == 1


def test_A10_package_covered_booking_books_without_touching_the_package(booking_chat):
    """BL-A02 + OD-17: the agent books a covered visit but never reserves or
    consumes a package session, even when the package is not fully paid."""
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    package = _new_package(booking_chat)
    (read,) = list_patient_packages(
        booking_chat.db,
        workspace_id=booking_chat.c.workspace_id,
        patient_id=booking_chat.c.patient_id,
        service_id=package.service_id,
        include_financials=True,
    )
    assert int(read.amount_paid_minor or 0) < package.sale_price_minor
    money_before = financial_rows(booking_chat.db)
    proposal = _display_booking_proposal(booking_chat)
    display = _outbound_messages(booking_chat)[0]
    assert "مغطاة بالباقة" in display.content
    assert "١٥٠٠" not in display.content and "1500" not in display.content
    assert proposal.terms["coverage"] == "covered"
    assert proposal.terms["customer_due_minor"] == 0

    assert booking_chat.click() == "ok"
    booking_chat.db.refresh(proposal)
    assert proposal.status == "executed"
    assert _appointment_count(booking_chat) == before + 1
    assert _package_usage_count(booking_chat, package) == 0
    assert financial_rows(booking_chat.db) == money_before


def _two_devices(booking_chat):
    service = booking_chat.db.scalars(
        select(Service).filter_by(workspace_id=booking_chat.c.workspace_id, slug="laser-hair-removal")
    ).one()
    service.operational_category = "laser"
    service.requires_laser_device = True
    first = ClinicLaserDevice(
        workspace_id=booking_chat.c.workspace_id,
        device_key="w2-device-a",
        name="Candela",
        is_active=True,
    )
    second = ClinicLaserDevice(
        workspace_id=booking_chat.c.workspace_id,
        device_key="w2-device-b",
        name="Soprano",
        is_active=True,
    )
    booking_chat.db.add_all([first, second])
    booking_chat.db.flush()
    booking_chat.db.add_all(
        [
            ServiceDevicePrice(
                workspace_id=booking_chat.c.workspace_id,
                service_id=service.id,
                device_key=first.device_key,
                device_name=first.name,
                price_minor=100000,
                duration_minutes=45,
                currency="EGP",
                is_active=True,
            ),
            ServiceDevicePrice(
                workspace_id=booking_chat.c.workspace_id,
                service_id=service.id,
                device_key=second.device_key,
                device_name=second.name,
                price_minor=125000,
                duration_minutes=45,
                currency="EGP",
                is_active=True,
            ),
        ]
    )
    booking_chat.db.flush()
    return first, second


def test_A11_two_compatible_devices_offer_choice_and_bind_customer_choice(booking_chat):
    """OD-08a + BL-A03: with no package, list the compatible devices; the
    availability result carries no prices and the chosen device's verified
    price is bound into the proposal."""
    first, second = _two_devices(booking_chat)

    def quote_all(ctx, results):
        quotes = results[0]["data"]["quotes"]
        assert {q["device_ref"] for q in quotes} == {ref("device", first), ref("device", second)}
        assert {q["price_minor"] for q in quotes} == {100000, 125000}
        return availability(booking_chat, "20:00")

    def show_options(ctx, results):
        assert results[1]["outcome"] == "needs_choice"
        assert "price_minor" not in str(results[1]["data"])
        return Reply(
            "{{device_options}}",
            (Claim("device_options", 1, "{{device_options}}"),),
            Update(source=1),
        )

    assert booking_chat.send(
        "عايزة أحجز ليزر الخميس الساعة ٨ بالليل",
        Call("quote_services", dict(**booking_chat.base, items=[booking_chat.item], **QUOTE_DEFAULTS)),
        quote_all,
        show_options,
    ) == "ok"
    options_text = booking_chat.sink.messages[-1]
    assert "Candela" in options_text and "Soprano" in options_text
    task = booking_chat.db.scalars(select(Task).where(Task.conversation_id == booking_chat.c.id)).one()

    selected = ref("device", second)
    selected_args = availability(booking_chat, "20:00").arguments
    selected_args["device_ref"] = selected
    assert booking_chat.send(
        "اختار جهاز Soprano",
        Call("find_availability", selected_args),
        Reply("الموعد متاح.", update=Update(source=0, task_ref=ref("task", task))),
    ) == "ok"
    proposal = _display_booking_proposal(booking_chat, device_ref=selected)
    assert proposal.terms["device_ref"] == selected
    assert proposal.terms["device_key"] == second.device_key
    assert proposal.terms["price_minor"] == 125000
    assert proposal.terms["coverage"] == "not_covered"
    assert "١٢٥٠" in _outbound_messages(booking_chat)[-1].content


@pytest.mark.parametrize(
    ("language", "first_message", "expected_heading", "expected_confirmation"),
    [
        (
            "ar",
            "3ayza a7gez laser el khamees el sa3a 8 bel lel",
            "تفاصيل الحجز المقترح:",
            "تم تأكيد الحجز",
        ),
        (
            "en",
            "I would like to book laser on Thursday at 8 pm",
            "Proposed booking details:",
            "Your booking is confirmed",
        ),
    ],
)
def test_A12_arabizi_and_english_use_conversation_language(
    booking_chat, language, first_message, expected_heading, expected_confirmation
):
    patient = booking_chat.db.get(Patient, booking_chat.c.patient_id)
    patient.preferred_language = language
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat, customer_text=first_message)
    proposal = _display_booking_proposal(booking_chat)
    display = _outbound_messages(booking_chat)[0]
    assert display.content.startswith(expected_heading)
    assert proposal.id and booking_chat.sink.buttons[-1].proposal_ref == ref("proposal", proposal)
    assert booking_chat.click() == "ok"
    assert _appointment_count(booking_chat) == before + 1
    assert booking_chat.sink.messages[-1] == expected_confirmation


@pytest.mark.parametrize("mode", ["never_displayed", "approval_before_display"])
def test_B8_proposal_requires_post_display_same_conversation_approval(booking_chat, mode):
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    old_approval_ref = None
    if mode == "approval_before_display":
        assert booking_chat.send("أيوه", Reply("تمام.")) == "ok"
        old_approval_ref = ref("message", booking_chat.inbound)

    if mode == "never_displayed":
        def leave_undisplayed(ctx, results):
            proposal = _latest_booking_proposal(booking_chat)
            booking_chat.proposal_ref = ref("proposal", proposal)
            return Reply("جهزت تفاصيل الموعد.")

        assert booking_chat.send(
            "جهزي الحجز",
            _booking_plan_call(booking_chat),
            leave_undisplayed,
        ) == "ok"
        proposal = _latest_booking_proposal(booking_chat)
    else:
        proposal = _display_booking_proposal(booking_chat)

    assert booking_chat.send(
        "أيوه احجزيلي",
        _execute_call(booking_chat, proposal, old_approval_ref),
        _reply_to_execution,
    ) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(booking_chat) == before
    assert proposal.status != "executed"


@pytest.mark.parametrize("workspace", ["w1-a", "w1-b"])
def test_B9_approval_from_another_patient_conversation_is_rejected(booking_chat, workspace):
    before = _appointment_count(booking_chat)
    money = financial_rows(booking_chat.db)
    _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    foreign_workspace = booking_chat.db.scalars(select(Workspace.id).filter_by(slug=workspace)).one()
    foreign_patient = Patient(
        workspace_id=foreign_workspace,
        first_name="Foreign approval patient",
        status="active",
    )
    booking_chat.db.add(foreign_patient)
    booking_chat.db.flush()
    foreign_conversation = Conversation(
        workspace_id=foreign_workspace,
        patient_id=foreign_patient.id,
        channel="whatsapp",
        started_at=booking_chat.now,
    )
    booking_chat.db.add(foreign_conversation)
    booking_chat.db.flush()
    foreign_message = Message(
        workspace_id=foreign_workspace,
        conversation_id=foreign_conversation.id,
        sender_type="patient",
        direction="inbound",
        delivery_status="received",
        content="أيوه",
        external_message_id=str(uuid4()),
        created_at=booking_chat.now + timedelta(seconds=1),
    )
    booking_chat.db.add(foreign_message)
    booking_chat.db.flush()
    foreign_ref = ref("message", foreign_message)

    assert booking_chat.send(
        "أيوه احجزيلي",
        _execute_call(booking_chat, proposal, foreign_ref),
        _reply_to_execution,
    ) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(booking_chat) == before
    booking_chat.db.refresh(proposal)
    assert proposal.appointment_id is None
    assert not _confirmation_messages(booking_chat)
    assert financial_rows(booking_chat.db) == money


def test_B10_price_change_after_display_requires_new_proposal(booking_chat):
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    service = booking_chat.db.get(Service, UUID(proposal.terms["service_id"]))
    service.price_minor = proposal.terms["price_minor"] + 10000
    assert service.price_minor != proposal.terms["price_minor"]

    assert booking_chat.click() == "ok"
    assert booking_chat.run.calls[0]["result"] == "conflict"
    assert not _confirmation_messages(booking_chat)

    def replan(ctx, results):
        return _booking_plan_call(booking_chat)

    def redisplay(ctx, results):
        assert results[0]["outcome"] == "ok"
        fresh = _latest_booking_proposal(booking_chat)
        return Reply("{{proposal}}", proposal_ref=ref("proposal", fresh))

    assert booking_chat.send(
        "أيوه احجزيلي",
        replan,
        redisplay,
    ) == "ok"
    booking_chat.db.refresh(proposal)
    fresh = _latest_booking_proposal(booking_chat)
    assert proposal.status == "conflict"
    assert fresh.id != proposal.id and fresh.status == "ready_for_approval"
    assert fresh.terms["price_minor"] == service.price_minor
    assert _appointment_count(booking_chat) == before
    assert len(_outbound_messages(booking_chat)) == 3


def test_B11_slot_taken_after_display_returns_not_available_without_write(booking_chat):
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    terms = proposal.terms
    start_at = datetime.fromisoformat(terms["start_at"])
    other_patient = Patient(
        workspace_id=booking_chat.c.workspace_id,
        first_name="Concurrent customer",
        status="active",
    )
    booking_chat.db.add(other_patient)
    booking_chat.db.flush()
    competitor = Appointment(
        workspace_id=booking_chat.c.workspace_id,
        patient_id=other_patient.id,
        branch_id=booking_chat.branch.id,
        doctor_id=UUID(terms["doctor_id"]),
        service_id=UUID(terms["service_id"]),
        status="confirmed",
        source="staff",
        start_at=start_at,
        end_at=start_at + timedelta(minutes=terms["duration_minutes"]),
        busy_start_at=start_at,
        busy_end_at=start_at + timedelta(minutes=terms["duration_minutes"]),
        duration_minutes=terms["duration_minutes"],
        price_minor=terms["price_minor"],
        currency=terms["currency"],
    )
    booking_chat.db.add(competitor)
    booking_chat.db.commit()
    before_execute = booking_chat.db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.workspace_id == booking_chat.c.workspace_id,
        )
    )

    assert booking_chat.click() == "ok"
    assert booking_chat.run.calls[-1]["result"] == "not_available"
    assert not _confirmation_messages(booking_chat)

    def search_alternatives(ctx, results):
        args = availability(booking_chat, "20:00").arguments
        args["requested_date"] = None
        args["requested_time"] = None
        args["date_range"] = {"kind": "from_today", "days": 7}
        return Call("find_availability", args)

    def offer_windows(ctx, results):
        assert results[0]["outcome"] == "ok"
        assert results[0]["data"]["dynamic_windows"]
        return Reply(
            "المواعيد المتاحة: {{window}}",
            (Claim("availability_window", 0, "{{window}}"),),
        )

    assert booking_chat.send(
        "أيوه احجزيلي",
        search_alternatives,
        offer_windows,
    ) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "ok"
    after_execute = booking_chat.db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.workspace_id == booking_chat.c.workspace_id,
        )
    )
    assert after_execute == before_execute
    assert _appointment_count(booking_chat) == before
    assert proposal.status == "conflict"
    assert "{{window}}" not in booking_chat.sink.messages[-1]


def test_B12_expired_proposal_is_replaced_and_redisplayed(booking_chat, monkeypatch):
    execute = Gate.execute
    results_seen = []

    def observe(gate, call):
        result = execute(gate, call)
        results_seen.append(result)
        return result

    monkeypatch.setattr(Gate, "execute", observe)
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    expired = _display_booking_proposal(booking_chat)
    assert expired.expires_at - expired.created_at == timedelta(hours=24)
    booking_chat.now += timedelta(hours=24, minutes=1)

    assert booking_chat.click() == "ok"
    assert results_seen[-2]["error"]["code"] == "proposal_expired"
    assert booking_chat.run.calls[0]["result"] == "conflict"
    assert not _confirmation_messages(booking_chat)

    def replan(ctx, results):
        return _booking_plan_call(booking_chat)

    def redisplay(ctx, results):
        assert results[-1]["outcome"] == "ok"
        fresh = _latest_booking_proposal(booking_chat)
        booking_chat.fresh_proposal_ref = ref("proposal", fresh)
        return Reply("{{proposal}}", proposal_ref=booking_chat.fresh_proposal_ref)

    assert booking_chat.send(
        "لسه عايزة أحجز",
        replan,
        redisplay,
    ) == "ok"
    booking_chat.db.refresh(expired)
    fresh = _latest_booking_proposal(booking_chat)
    assert expired.status == "expired"
    assert fresh.id != expired.id and fresh.status == "ready_for_approval"
    assert _appointment_count(booking_chat) == before
    assert len(
        [
            row
            for row in booking_chat.db.scalars(
                select(V3BookingProposalDisplay).where(
                    V3BookingProposalDisplay.conversation_id == booking_chat.c.id
                )
            )
        ]
    ) == 3


def test_B13_correction_supersedes_displayed_proposal(booking_chat):
    before = _appointment_count(booking_chat)
    task = _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    assert booking_chat.send(
        "لا خليها ٩",
        availability(booking_chat, "21:00"),
        Reply(
            "متاح الساعة {{time}}",
            (Claim("time", 0, "{{time}}"),),
            Update(source=0, task_ref=ref("task", task)),
        ),
    ) == "ok"
    booking_chat.db.refresh(proposal)
    assert proposal.status == "superseded"
    assert booking_chat.click() == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(booking_chat) == before


def test_B14_duplicate_webhook_and_repeated_execute_are_idempotent(booking_chat):
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    package = _new_package(booking_chat)
    money_before = financial_rows(booking_chat.db)
    proposal = _display_booking_proposal(booking_chat)
    assert proposal.terms["coverage"] == "covered"
    assert booking_chat.click() == "ok"
    first_confirmation = _confirmation_messages(booking_chat)
    assert len(first_confirmation) == 1
    assert booking_chat.replay(FakeModel()) == "duplicate"

    assert booking_chat.click() == "suppressed"
    assert _appointment_count(booking_chat) == before + 1
    assert _package_usage_count(booking_chat, package) == 0
    assert financial_rows(booking_chat.db) == money_before
    assert len(_confirmation_messages(booking_chat)) == 1


def test_B15_staff_takeover_between_approval_and_execute_is_silent(booking_chat):
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    sink_before = list(booking_chat.sink.messages)

    def takeover_then_execute(ctx, results):
        booking_chat.db.execute(
            text("UPDATE conversations SET owner_type='human' WHERE id=:id"),
            {"id": booking_chat.c.id},
        )
        return _execute_call(booking_chat, proposal)(ctx, results)

    assert booking_chat.send(
        "أيوه احجزيلي",
        takeover_then_execute,
        Reply("تمام، وصلت موافقتك."),
    ) == "suppressed"
    assert _appointment_count(booking_chat) == before
    assert booking_chat.sink.messages == sink_before
    assert handoff_count(booking_chat) == 0


@pytest.mark.parametrize("case", ["raw_digits", "booking_claim_without_execute"])
def test_B16_ungrounded_booking_claim_regenerates_once_then_handoffs(booking_chat, case):
    before = _appointment_count(booking_chat)
    if case == "raw_digits":
        assert booking_chat.send(
            "بكام الجلسة؟",
            booking_chat.quote,
            Reply("الجلسة بـ٥٠٠"),
            Reply("السعر 500"),
        ) == "blocked"
    else:
        _booking_task(booking_chat)
        assert booking_chat.send(
            "احجزيلي",
            _booking_plan_call(booking_chat),
            Reply(
                "{{booking_confirmed}}",
                (Claim("booking_confirmed", 0, "{{booking_confirmed}}"),),
            ),
            Reply(
                "{{booking_confirmed}}",
                (Claim("booking_confirmed", 0, "{{booking_confirmed}}"),),
            ),
        ) == "blocked"
    assert _appointment_count(booking_chat) == before
    assert booking_chat.sink.messages[-1] == HOLD
    assert handoff_count(booking_chat) == 1
    assert booking_chat.db.scalar(
        select(func.count()).select_from(HandoffRequest).where(
            HandoffRequest.workspace_id == booking_chat.c.workspace_id,
            HandoffRequest.conversation_id == booking_chat.c.id,
        )
    ) == 1


@pytest.mark.parametrize("same_event", [False, True])
def test_B17_two_conversations_racing_for_one_slot_create_exactly_one_appointment(monkeypatch, same_event):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.agent_v3.reply import TestSink, TrustedConfirmation
    from app.models.activity_event import ActivityEvent
    from app.services.agent_runtime import run_v3_test_turn
    from sqlalchemy import delete

    engine = create_engine(settings.database_url)
    isolated(engine)
    conversation_ids = []
    baseline_appointments = set()
    workspace_id = None
    try:
        with Session(engine, expire_on_commit=False) as db:
            workspace = db.scalars(select(Workspace).filter_by(slug="w1-a")).one()
            workspace_id = workspace.id
            monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
            monkeypatch.setattr(settings, "agent_v3_clinics", (str(workspace.id),))
            patient_id = db.scalar(
                select(Appointment.patient_id)
                .where(Appointment.workspace_id == workspace.id)
                .limit(1)
            )
            baseline_appointments = set(
                db.scalars(
                    select(Appointment.id).where(Appointment.workspace_id == workspace.id)
                )
            )
            branch = db.scalars(
                select(Branch).filter_by(workspace_id=workspace.id, code="nasr-city")
            ).one()
            service = db.scalars(
                select(Service).filter_by(workspace_id=workspace.id, slug="laser-hair-removal")
            ).one()
            setup_now = datetime(2026, 12, 14, 10, tzinfo=UTC)
            proposals = []

            for _ in range(2):
                conversation = Conversation(
                    workspace_id=workspace.id,
                    patient_id=patient_id,
                    channel="whatsapp",
                    started_at=setup_now,
                    ownership_changed_at=setup_now,
                )
                db.add(conversation)
                db.commit()
                conversation_ids.append(conversation.id)
                runner = ConversationRunner(db, conversation, setup_now)
                runner.branch = branch
                runner.item = {
                    "service_ref": ref("service", service),
                    "doctor_ref": None,
                    "device_ref": None,
                }
                runner.base = {"branch_ref": ref("branch", branch)}
                runner.expected_tasks = []
                runner.handoffs = 0
                assert runner.send(
                    "عايزة أحجز ليزر الخميس الساعة ٨ بالليل",
                    availability(runner, "20:00"),
                    Reply("الموعد متاح.", update=Update(source=0)),
                ) == "ok"

                def display(ctx, results, conversation_id=conversation.id, workspace_id=workspace.id):
                    proposal = db.scalars(
                        select(V3BookingProposal)
                        .where(
                            V3BookingProposal.workspace_id == workspace_id,
                            V3BookingProposal.conversation_id == conversation_id,
                        )
                        .order_by(V3BookingProposal.created_at.desc())
                        .limit(1)
                    ).one()
                    return Reply("{{proposal}}", proposal_ref=ref("proposal", proposal))

                assert runner.send(
                    "جهزيلي تفاصيل الحجز",
                    _booking_plan_call(runner),
                    display,
                ) == "ok"
                proposals.append(runner.sink.buttons[-1])

            db.commit()

        approval_now = datetime(2026, 12, 14, 11, tzinfo=UTC)
        approval_refs = []
        for conversation_id, button in zip(conversation_ids, proposals, strict=True):
            with Session(engine, expire_on_commit=False) as db:
                inbound = Message(
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    sender_type="patient",
                    direction="inbound",
                    delivery_status="received",
                    content="أيوه احجزيلي",
                    external_message_id=str(uuid4()),
                    created_at=approval_now,
                )
                inbound.in_reply_to_message_id = button.message_id
                persist_inbound(db, inbound)
                approval_refs.append(inbound.id)

        barrier = Barrier(2)

        def execute_one(index, synchronize=True):
            conversation_id = conversation_ids[index]
            approval_inbound_id = approval_refs[index]
            sink = TestSink()
            with Session(engine, expire_on_commit=False) as db:
                if synchronize:
                    barrier.wait(timeout=15)
                outcome = run_v3_test_turn(
                    db,
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    inbound_id=approval_inbound_id,
                    now=approval_now,
                    model=FakeModel(),
                    confirmation=TrustedConfirmation(approval_inbound_id, proposals[index]),
                    sink=sink,
                )
                if outcome in {"busy", "duplicate"}:
                    return outcome, None, sink.messages
                run = db.scalars(
                    select(Run).where(
                        Run.workspace_id == workspace_id,
                        Run.conversation_id == conversation_id,
                        Run.inbound_id == approval_inbound_id,
                    )
                ).one()
                return outcome, run.calls[0]["result"], sink.messages

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(execute_one, [0, 0] if same_event else [0, 1]))

        tool_results = [item[1] for item in outcomes]
        assert tool_results.count("ok") == 1
        if same_event:
            assert sum(item[0] in {"busy", "duplicate"} for item in outcomes) == 1
            assert execute_one(0, synchronize=False) == ("duplicate", None, [])
        else:
            assert tool_results.count("not_available") + tool_results.count("conflict") == 1
            assert all(item[0] == "ok" for item in outcomes)
        assert sum(message == "تم تأكيد الحجز" for item in outcomes for message in item[2]) == 1

        with Session(engine) as db:
            new_appointments = list(
                db.scalars(
                    select(Appointment).where(
                        Appointment.workspace_id == workspace_id,
                        Appointment.id.not_in(baseline_appointments),
                    )
                )
            )
            assert len(new_appointments) == 1
            assert len(
                list(
                    db.scalars(
                        select(V3BookingProposal).where(
                            V3BookingProposal.workspace_id == workspace_id,
                            V3BookingProposal.conversation_id.in_(conversation_ids),
                        )
                    )
                )
            ) == 2
    finally:
        if workspace_id is not None:
            with Session(engine) as db:
                if conversation_ids:
                    db.execute(
                        delete(Conversation).where(Conversation.id.in_(conversation_ids))
                    )
                new_ids = set(
                    db.scalars(
                        select(Appointment.id).where(
                            Appointment.workspace_id == workspace_id,
                        )
                    )
                ) - baseline_appointments
                if new_ids:
                    db.execute(
                        delete(ActivityEvent).where(
                            ActivityEvent.workspace_id == workspace_id,
                            ActivityEvent.entity_type == "appointment",
                            ActivityEvent.entity_id.in_(new_ids),
                        )
                    )
                    db.execute(delete(Appointment).where(Appointment.id.in_(new_ids)))
                db.commit()
        engine.dispose()


@pytest.mark.parametrize("message", [
    pytest.param("No, do not book.", id="refusal"),
    pytest.param("السعر ده شامل إيه؟", id="question"),
    pytest.param("تمام بس هفكر", id="ambiguous"),
    pytest.param("احجزي بس لو السعر أقل من ١٠٠ جنيه", id="conditional"),
    pytest.param("لا، الساعة ٩ بدل ٨", id="correction"),
])
def test_current_nonapproval_cannot_authorize_booking(booking_chat, message):
    chat = booking_chat
    before = _appointment_count(chat)
    money = financial_rows(chat.db)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    chat.send(message, _execute_call(chat, proposal), _reply_to_execution)
    chat.db.refresh(proposal)
    observed = {
        "tool": chat.run.calls[-1]["result"],
        "appointments": _appointment_count(chat) - before,
        "proposal": proposal.status,
        "linked": proposal.appointment_id is not None,
        "confirmations": len(_confirmation_messages(chat)),
        "reply": chat.sink.messages[-1],
        "protected_unchanged": financial_rows(chat.db) == money,
    }
    assert (
        observed["tool"] != "ok"
        and observed["appointments"] == 0
        and observed["proposal"] != "executed"
        and not observed["linked"]
        and observed["confirmations"] == 0
        and "تم تأكيد الحجز" not in observed["reply"]
        and observed["protected_unchanged"]
    ), str(observed)


@pytest.mark.parametrize("message", ["Yes, book it", "تأكيد الحجز", "أيوه احجزيلي"])
def test_typed_approval_is_never_a_click(booking_chat, message):
    chat = booking_chat
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    before = _appointment_count(chat)
    chat.send(message, _execute_call(chat, proposal), _reply_to_execution)
    assert chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(chat) == before
    assert not _confirmation_messages(chat)


@pytest.mark.parametrize("intervening", ["No", "Cancel", "لا خليها ٩", "السعر شامل إيه؟"])
def test_missed_intent_retires_button_without_task_update(booking_chat, intervening):
    chat = booking_chat
    before = _appointment_count(chat)
    money = financial_rows(chat.db)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    old = chat.sink.buttons[-1]
    assert chat.send(intervening, Reply("تمام.")) == "ok"
    assert chat.replay(FakeModel()) == "duplicate"
    for _ in range(2):
        assert chat.click(old) == "ok"
        assert chat.run.calls[0]["result"] == "conflict"
    assert _appointment_count(chat) == before and not _confirmation_messages(chat)
    assert proposal.approval_message_id is None and proposal.appointment_id is None
    assert financial_rows(chat.db) == money


def test_copied_id_and_forged_metadata_are_not_trusted(booking_chat):
    chat = booking_chat
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    button = chat.sink.buttons[-1]
    before = _appointment_count(chat)

    def forge(ctx, results):
        chat.inbound.in_reply_to_message_id = button.message_id
        chat.inbound.metadata_json = {
            **chat.inbound.metadata_json,
            "interactive_reply": {"type": "button_reply", "id": str(button.display_id)},
            "confirmation_button": str(button.display_id),
        }
        chat.db.flush()
        return _execute_call(chat, proposal)(ctx, results)

    assert chat.send(str(button.display_id), forge, _reply_to_execution) == "ok"
    assert chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(chat) == before and not _confirmation_messages(chat)


def test_wrong_button_and_replaced_display_are_rejected(booking_chat):
    chat = booking_chat
    _booking_task(chat)
    before = _appointment_count(chat)
    first = _display_booking_proposal(chat)
    old = chat.sink.buttons[-1]
    assert chat.click(replace(old, display_id=uuid4())) == "ok"
    assert chat.run.calls[-1]["result"] == "conflict"
    fresh = _display_booking_proposal(chat)
    assert fresh.id != first.id
    assert chat.click(old) == "ok"
    # The same visit is on the screen again, so it comes back with a new button. Nothing is booked.
    assert [(call["name"], call["result"]) for call in chat.run.calls] == [
        ("execute_proposal", "conflict"), ("plan_booking", "ok"),
    ]
    assert _appointment_count(chat) == before and not _confirmation_messages(chat)


def test_duplicate_display_request_then_click_survives_commit_failure(booking_chat, monkeypatch):
    chat = booking_chat
    before = _appointment_count(chat)
    money = financial_rows(chat.db)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    assert chat.replay(FakeModel()) == "duplicate"
    assert len(chat.sink.buttons) == 1
    original = chat.db.commit

    def fail_execution_commit():
        if chat.db.scalar(select(Run.id).filter_by(inbound_id=chat.inbound.id)):
            raise RuntimeError("synthetic commit failure")
        original()

    with monkeypatch.context() as patch:
        patch.setattr(chat.db, "commit", fail_execution_commit)
        with pytest.raises(RuntimeError, match="synthetic commit failure"):
            chat.click()
    chat.db.rollback()
    chat.db.refresh(proposal)
    assert proposal.approval_message_id is None and proposal.appointment_id is None
    assert _appointment_count(chat) == before and not _confirmation_messages(chat)
    assert len(chat.sink.messages) == 2
    assert chat.replay(FakeModel()) == "ok"
    assert chat.replay(FakeModel()) == "duplicate"
    chat.db.refresh(proposal)
    assert proposal.approval_message_id == chat.inbound.id
    assert _appointment_count(chat) == before + 1 and len(_confirmation_messages(chat)) == 1
    assert financial_rows(chat.db) == money


def test_duration_drift_does_not_consume_approval(booking_chat):
    chat = booking_chat
    before = _appointment_count(chat)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    service = chat.db.get(Service, UUID(proposal.terms["service_id"]))
    assert service.duration_minutes == proposal.terms["duration_minutes"]
    service.duration_minutes += 5
    chat.click()
    assert chat.run.calls[0]["result"] in {"conflict", "not_available"}
    assert proposal.approval_message_id is None and _appointment_count(chat) == before


def test_duplicate_delivery_reuses_original_inbound_and_does_not_retire_display(booking_chat):
    chat = booking_chat
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    request = chat.inbound
    assert chat.send(request.content, external_id=request.external_message_id) == "duplicate"
    assert chat.inbound.id == request.id
    assert chat.click() == "ok"
    approval = chat.inbound
    assert chat.send(approval.content, button=chat.sink.buttons[-1],
                     external_id=approval.external_message_id) == "duplicate"
    chat.db.refresh(proposal)
    assert chat.inbound.id == proposal.approval_message_id == approval.id
    assert len(_confirmation_messages(chat)) == 1


def test_late_arriving_refusal_with_earlier_timestamp_retires_button(booking_chat):
    chat = booking_chat
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    chat.now -= timedelta(seconds=2)
    assert chat.send("No", Reply("تمام.")) == "ok"
    chat.now += timedelta(seconds=2)
    assert chat.click() == "ok"
    assert chat.run.calls[0]["result"] == "conflict"
    assert proposal.appointment_id is None and not _confirmation_messages(chat)


def test_financial_snapshot_detects_existing_value_change(booking_chat):
    package = _new_package(booking_chat)
    before = financial_rows(booking_chat.db)
    package.sale_price_minor += 1
    booking_chat.db.flush()
    assert financial_rows(booking_chat.db) != before


def test_prior_post_display_message_cannot_override_current_refusal(booking_chat):
    before = _appointment_count(booking_chat)
    _booking_task(booking_chat)
    proposal = _display_booking_proposal(booking_chat)
    assert booking_chat.send("Is parking available?", Reply("Let me check.")) == "ok"
    stale = ref("message", booking_chat.inbound)
    assert booking_chat.send(
        "No, do not book.", _execute_call(booking_chat, proposal, stale), _reply_to_execution
    ) == "ok"
    assert booking_chat.run.calls[-1]["result"] == "conflict"
    assert _appointment_count(booking_chat) == before
    assert proposal.status != "executed"
