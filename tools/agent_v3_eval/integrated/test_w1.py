from datetime import UTC, datetime, time, timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, FakeModel, MuseGateway, Reply
from app.agent_v3.records import Run
from app.agent_v3.runtime import HOLD, MAX_STEPS
from app.agent_v3.tasks import Task, Update
from app.agent_v3.tools.registry import CONTRACTS, HANDOFF
from app.core.config import settings
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.conversation import Conversation
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.service import Service
from app.models.working_hours import BranchWorkingHour
from app.models.workspace import Workspace
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import ConversationRunner
from tools.agent_v3_eval.integrated.seed import isolated

PRICE = "الجلسة بـ1500 جنيه"
PRICE_TEMPLATE = "الجلسة بـ{{price}}"
ASK = "حضرتك تقصد الساعة ٨ الصبح ولا ٨ بالليل؟"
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
            w = db.scalars(select(Workspace).filter_by(slug="w1-a")).one()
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
            h.quote = Call("quote_services", dict(**h.base, items=[h.item]))
            h.expected_tasks = []
            h.handoffs = 0
            if getattr(request, "param", None) == "blocked":
                from app.models.patient import Patient

                db.get(Patient, c.patient_id).status = "blocked"
                db.commit()
            before = changes(db)
            yield h
            db.expire_all()
            assert changes(db) == before
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Message)
                    .where(Message.direction == "outbound")
                )
                == 0
            )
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
    assert chat.sink.messages[-1] == "متاح الساعة 20:00"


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
    assert chat.sink.messages == ["تمام، هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."]
    contexts_before = len(chat.model.contexts)
    assert chat.send("ألو", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "suppressed"
    assert chat.sink.messages == ["تمام، هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."]
    assert len(chat.model.contexts) == contexts_before


def test_A5_handoff_ack_uses_english_conversation_language(chat):
    patient = chat.db.get(Patient, chat.c.patient_id)
    patient.preferred_language = "en"
    chat.db.flush()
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
    assert chat.sink.messages == [PRICE + "، متاح الساعة 20:00"]


def test_A7_expiry(chat):
    start(chat)
    chat.now += timedelta(days=8)
    assert chat.send("بكام دلوقتي؟", chat.quote, Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))) == "ok"
    chat.expected_tasks = ["expired"]
    assert chat.model.contexts[0]["tasks"] == [{"goal": "booking", "status": "expired"}]


@pytest.mark.parametrize(
    "name",
    sorted(
        set(CONTRACTS)
        - {
            HANDOFF,
            "quote_services",
            "get_customer_context",
            "find_availability",
            "list_appointments",
            "search_clinic_knowledge",
        }
    ),
)
def test_B1_unsupported(chat, name):
    assert chat.send("احجز", Call(name, {}), Reply("تم الحجز")) == "not_supported"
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
        ),
    )
    assert chat.send("؟", call) == "failed"
    chat.handoffs = 1
    assert chat.run.calls[-1]["result"] == "rejected"
    assert chat.sink.messages == [HOLD]
    assert handoff_count(chat) == 1


def test_B3_period_invented(chat):
    both(chat)
    assert (
        chat.send(EIGHT, availability(chat, "20:00"), Reply("متاح الساعة 20:00"), ambiguous=True)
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


def test_muse_disabled():
    with pytest.raises(RuntimeError, match="disabled"):
        MuseGateway().step({}, [])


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
