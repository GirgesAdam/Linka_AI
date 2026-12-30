"""What happens around a booking that was shown and not confirmed (run 51638511456).

TEXT-02 stays: any message retires the button and only a press on a current one books.
These tests are about what the customer and reception are told, and about what the backend
gives the model. FakeModel scripts the answers, so how the model uses them is not measured here.
"""

from datetime import datetime, timedelta
from uuid import UUID

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import INSTRUCTIONS, Call, Claim, Reply
from app.agent_v3.reply import HANDOFF_AR, HOLD, MEDICAL_HANDOFF, NOT_BOOKED_YET
from app.agent_v3.tasks import Task, Update
from app.agent_v3.tools.registry import waiting_booking_note
from app.core.config import settings
from app.models.doctor import Doctor
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.service import Service
from app.services.conversation_ownership import return_to_ai, transfer_to_human
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_multi_service import (
    _block,
    _device,
    _display,
    _items,
    _latest,
    _make_laser,
    _task,
)
from tools.agent_v3_eval.integrated.test_text03_knowledge import items, search
from tools.agent_v3_eval.integrated.test_w1 import (
    _appointment_count,
    _booking_task,
    _confirmation_messages,
    _display_booking_proposal,
    _latest_booking_proposal,
    availability,
    handoff,
)
from tools.agent_v3_eval.pilot_grading import unclear_for_reception

OK = Reply("تمام.")
RETIRED = "الحجز لسه ما اتأكدش، لأن الزر بيقف لما توصلنا رسالة بعده."
AGAIN = "دي التفاصيل من جديد، ومعاها زر جديد:"
TAKEN = "الحجز ما اتأكدش، لأن الميعاد ده ما بقاش فاضي. ممكن نشوف مع حضرتك ميعاد تاني؟"


@pytest.fixture
def shown(booking_chat):
    """Booking details with a button are on the customer's screen. Thursday 17 December, 20:00."""
    h = booking_chat
    h.task = _booking_task(h)
    h.proposal = _display_booking_proposal(h)
    h.old = h.sink.buttons[-1]
    h.count = _appointment_count(h)
    return h


def codes(h):
    return [(call["name"], call["result"]) for call in h.run.calls]


def request(h):
    return h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one()


# ------------------------------------------------------------- a press that books nothing


def test_a_press_after_a_message_says_why_and_brings_a_new_button(shown):
    h = shown
    assert h.send("ثواني أشوف حد", OK) == "ok"
    assert h.click(h.old) == "ok"
    assert codes(h) == [("execute_proposal", "conflict"), ("plan_booking", "ok")]
    text = h.sink.messages[-1]
    assert text.startswith(f"{RETIRED} {AGAIN}\n") and "الموعد: الخميس ١٧/١٢/٢٠٢٦ الساعة ٢٠:٠٠" in text
    assert _appointment_count(h) == h.count and not _confirmation_messages(h)
    fresh = _latest_booking_proposal(h)
    assert fresh.id != h.proposal.id and h.sink.buttons[-1] != h.old
    assert not h.model.contexts
    # Only the new button books, and it books once.
    assert h.click() == "ok"
    h.db.refresh(fresh)
    assert fresh.appointment_id is not None and _appointment_count(h) == h.count + 1


def test_the_reason_is_in_the_customers_language(shown):
    h = shown
    h.db.get(Patient, h.c.patient_id).preferred_language = "en"
    h.db.commit()
    assert h.send("one second", OK) == "ok"
    assert h.click(h.old) == "ok"
    assert h.sink.messages[-1].startswith(
        "Nothing is booked yet, because a button stops when we get a message after it. "
        "Here are the details again, with a new button:\n"
    )
    assert "Date and time: Thursday 17/12/2026 at 20:00" in h.sink.messages[-1]


def test_an_expired_button_says_so(shown):
    h = shown
    h.now += timedelta(hours=25)
    assert h.click() == "ok"
    assert h.sink.messages[-1].startswith("الحجز لسه ما اتأكدش، لأن الزر ده وقته خلص. " + AGAIN)
    assert _appointment_count(h) == h.count


def test_a_changed_price_is_shown_before_the_booking(shown):
    h = shown
    h.db.get(Service, UUID(h.proposal.terms["service_id"])).price_minor = 175000
    h.db.commit()
    assert h.click() == "ok"
    text = h.sink.messages[-1]
    assert text.startswith("الحجز لسه ما اتأكدش، لأن في تفاصيل اتغيّرت من ساعة ما الزر ظهر.") and "١٧٥٠ جنيه" in text
    assert _appointment_count(h) == h.count


@pytest.mark.parametrize("message_first", [False, True])
def test_a_taken_time_is_never_offered_again(shown, message_first):
    h = shown
    doctor = h.db.get(Doctor, UUID(h.proposal.terms["doctor_id"]))
    _block(h, doctor, datetime.fromisoformat(h.proposal.terms["start_at"]))
    count = _appointment_count(h)
    if message_first:
        assert h.send("ثواني", OK) == "ok"
    assert h.click(h.old) == "ok"
    assert h.sink.messages[-1] == TAKEN
    assert len(h.sink.buttons) == 1 and _appointment_count(h) == count


def test_a_button_of_another_hour_does_not_bring_its_hour_back(shown):
    """The customer moved to nine o'clock, so eight is not shown again."""
    h = shown
    nine = Reply("متاح الساعة {{time}}", (Claim("time", 0, "{{time}}"),), Update(source=0, task_ref=ref("task", h.task)))
    assert h.send("خليها ٩", availability(h, "21:00"), nine) == "ok"
    assert h.click(h.old) == "ok"
    assert codes(h) == [("execute_proposal", "conflict")]
    assert h.sink.messages[-1].startswith("الحجز ما اتأكدش، لأن الزر ده لتفاصيل قديمة.")
    assert len(h.sink.buttons) == 1 and _appointment_count(h) == h.count


def test_a_request_past_its_two_days_gets_no_dead_button(shown):
    """BL-A14. The task closes in this turn, so a button shown now could never book."""
    h = shown
    h.now += timedelta(hours=30)
    assert h.send("ثواني", OK) == "ok"
    h.now += timedelta(hours=19)
    assert h.click(h.old) == "ok"
    assert codes(h) == [("execute_proposal", "conflict")]
    assert h.sink.messages[-1] == f"{RETIRED} ممكن نراجع مع حضرتك تفاصيل الحجز من جديد؟"
    assert len(h.sink.buttons) == 1 and _appointment_count(h) == h.count


def test_a_doctor_that_nobody_named_is_not_kept(shown):
    h = shown
    assert h.proposal.terms["doctor_named_by_customer"] is False

    def look(ctx, results):
        (line,) = ctx["unconfirmed_booking"]["plan_booking"]["service_items"]
        assert line["doctor_preference_ref"] is None
        return OK

    assert h.send("ثواني", look) == "ok"


def test_a_missing_device_is_not_called_a_taken_time(booking_chat):
    h = booking_chat
    _make_laser(h, "laser-hair-removal", [("w2-device-a", "Candela", 100000)])
    _task(h)
    _display(h, _items(h, "laser-hair-removal"))
    old = h.sink.buttons[-1]
    assert h.send("ثواني", OK) == "ok"
    _device(h, "w2-device-a").is_active = False
    h.db.commit()
    assert h.click(old) == "ok"
    assert h.sink.messages[-1].startswith(RETIRED)
    assert "ما بقاش فاضي" not in h.sink.messages[-1]


def test_a_press_keeps_the_device_of_every_service(booking_chat):
    h = booking_chat
    devices = [("w2-device-a", "Candela", 100000), ("w2-device-c", "GentleMax", 40000)]
    for slug in ("laser-hair-removal", "laser-hair-removal-underarm"):
        _make_laser(h, slug, devices)
    a, c = (ref("device", _device(h, key)) for key, *_ in devices)
    _task(h, expected="needs_choice")
    chosen = _items(h, "laser-hair-removal", "laser-hair-removal-underarm")
    chosen[0]["device_ref"], chosen[1]["device_ref"] = c, a
    _display(h, chosen)
    old = h.sink.buttons[-1]
    assert h.send("ثواني", OK) == "ok"
    assert h.click(old) == "ok"
    assert codes(h)[-1] == ("plan_booking", "ok")
    assert [line["device_ref"] for line in _latest(h).terms["items"]] == [c, a]


# ------------------------------------------------------------- what the model is given


def test_a_question_can_be_answered_with_the_booking_shown_again(shown):
    h = shown

    def answer(ctx, results):
        waiting = ctx["unconfirmed_booking"]
        assert waiting["booked"] is False and waiting["button"] == "stopped"
        assert (waiting["local_date"], waiting["local_time"]) == ("2026-12-17", "20:00")
        return Call("plan_booking", waiting["plan_booking"])

    def both(ctx, results):
        return Reply(
            "الجلسة بـ{{price}}، ودي تفاصيل الحجز:\n{{proposal}}",
            (Claim("price", 0, "{{price}}"),),
            proposal_ref=results[0]["data"]["proposal"]["proposal_ref"],
        )

    assert h.send("هو السعر كام تاني؟", answer, both) == "ok"
    assert len(h.sink.buttons) == 2
    assert h.click() == "ok" and _appointment_count(h) == h.count + 1

    def after(ctx, results):
        assert ctx["unconfirmed_booking"] is None
        return OK

    assert h.send("شكرًا", after) == "ok"


def test_nothing_waits_before_a_booking_is_shown(booking_chat):
    h = booking_chat

    def look(ctx, results):
        assert ctx["unconfirmed_booking"] is None
        return OK

    assert h.send("مساء الخير", look) == "ok"
    _booking_task(h)
    assert h.send("ثواني", look) == "ok"


@pytest.mark.parametrize("change", ["day_passed", "staff_had_the_conversation", "task_closed"])
def test_an_old_booking_does_not_wait_forever(shown, change):
    h = shown
    if change == "day_passed":
        h.now += timedelta(days=4)
        h.db.get(Task, h.task.id).last_activity = h.now
    elif change == "staff_had_the_conversation":
        transfer_to_human(h.c, now=h.now)
        return_to_ai(h.c, now=h.now)
    else:
        h.db.get(Task, h.task.id).status = "completed"
    h.db.commit()

    def look(ctx, results):
        assert ctx["unconfirmed_booking"] is None
        return OK

    assert h.send("مساء الخير", look) == "ok"


# ------------------------------------------------------------- the handoff to reception


def test_reception_and_the_customer_learn_that_nothing_is_booked(shown):
    h = shown
    assert h.send("ينفع حد يكلمني؟", with_args(handoff(), summary="العميل طلب مكالمة")) == "handoff"
    assert h.sink.messages[-1] == f"{HANDOFF_AR} {NOT_BOOKED_YET[0]}"
    terms = h.proposal.terms
    assert request(h).context_json["summaries"] == [
        "العميل طلب مكالمة",
        (
            "اللي وصل للعميل: رسالة التحويل بس. "
            f"اتعرض على العميل حجز وما اتأكدش: {terms['service_name']}، {terms['branch_name']}، "
            f"يوم الخميس 17/12/2026 الساعة 20:00، مع {terms['doctor_name']}."
        ),
    ]


def test_a_medical_answer_keeps_its_own_words(shown):
    """BL HF-01. Reception still learns about the booking."""
    h = shown
    assert h.send("عندي حساسية، ينفع؟", with_args(handoff(), category="medical")) == "handoff"
    assert h.sink.messages[-1] == MEDICAL_HANDOFF[0]
    assert request(h).context_json["summaries"][-1].endswith(waiting_booking_note(h.proposal))


def test_a_confirmed_booking_is_not_called_unconfirmed(shown):
    h = shown
    assert h.click() == "ok"
    assert h.send("عايز أكلم حد", with_args(handoff(), summary="العميل طلب مكالمة")) == "handoff"
    assert h.sink.messages[-1] == HANDOFF_AR
    assert request(h).context_json["summaries"] == ["العميل طلب مكالمة", "اللي وصل للعميل: رسالة التحويل بس."]


def test_a_turn_that_fails_still_tells_reception_what_was_asked(shown):
    h = shown
    guess = Reply("بـ 900 جنيه")
    assert h.send("momken a3raf 7aga?", guess, guess) == "blocked"
    assert h.sink.messages[-1] == f"{HOLD} {NOT_BOOKED_YET[0]}"
    asked, waiting = request(h).context_json["summaries"]
    assert asked == "رسالة العميل اللي ما اتردش عليها: «momken a3raf 7aga?»"
    assert waiting == waiting_booking_note(h.proposal)
    names = [h.proposal.terms[key] for key in ("service_name", "branch_name", "doctor_name")]
    assert unclear_for_reception([asked, waiting], names) == []


def test_a_message_that_was_answered_is_not_called_unanswered(chat):
    """The reply to the first message can leave after the second one arrived."""
    h = chat
    assert h.send("بكام؟", OK) == "ok"
    first = h.inbound
    reply = h.db.scalars(select(Message).filter_by(in_reply_to_message_id=first.id)).one()
    reply.created_at = h.now + timedelta(minutes=1)
    h.db.commit()
    guess = Reply("بـ 900 جنيه")
    assert h.send("طب والفرع؟", guess, guess) == "blocked"
    h.handoffs = 1
    assert request(h).context_json["summaries"] == ["رسالة العميل اللي ما اتردش عليها: «طب والفرع؟»"]


def test_only_the_quoted_message_of_the_customer_may_be_in_another_script():
    assert unclear_for_reception(["العميل «wants to move the visit to another day»"], [])


# ------------------------------------------------------------- days, dates and devices


def test_a_booking_without_a_device_does_not_speak_of_one(shown):
    lines = shown.sink.messages[-1].splitlines()
    assert "الموعد: الخميس ١٧/١٢/٢٠٢٦ الساعة ٢٠:٠٠" in lines
    assert not [line for line in lines if line.startswith("الجهاز")]


def test_the_same_weekday_of_two_weeks_fits_in_one_reply(booking_chat):
    h = booking_chat
    days = [with_args(availability(h, None), requested_date=day) for day in ("2026-12-24", "2026-12-17")]
    found = Reply("المتاح:\n{{window}}", tuple(Claim("availability_window", n, "{{window}}") for n in (0, 1)))
    assert h.send("ينفع الخميس؟", *days, found) == "ok"
    lines = h.sink.messages[-1].splitlines()
    assert lines[1].startswith("الخميس ١٧/١٢/٢٠٢٦: ") and lines[2].startswith("الخميس ٢٤/١٢/٢٠٢٦: ")
    assert sum(line.startswith("نهاية كل فترة") for line in lines) == 1


def test_free_times_of_two_services_are_never_one_list(booking_chat):
    h = booking_chat
    day = with_args(availability(h, None), requested_date="2026-12-17")
    other = with_args(day, service_ref=_items(h, "hydrafacial")[0]["service_ref"])
    found = Reply("المتاح:\n{{window}}", tuple(Claim("availability_window", n, "{{window}}") for n in (0, 1)))
    assert h.send("ينفع الخميس؟", day, other, found, found) == "blocked"


def test_two_lookups_never_hide_that_one_is_not_a_free_time(booking_chat):
    h = booking_chat
    found = Reply("المتاح:\n{{window}}", tuple(Claim("availability_window", n, "{{window}}") for n in (0, 1)))
    day = with_args(availability(h, None), requested_date="2026-12-17")
    assert h.send("ينفع الخميس؟", day, h.quote, found, found) == "blocked"


# ------------------------------------------------------------- a refused reply says why


@pytest.mark.parametrize(
    "bad,reason",
    [
        (Reply("{{doctor_info}}", (Claim("doctor_info", 0, "{{doctor_info}}"),)), "There is no claim kind doctor_info."),
        (Reply("{{clinic_info}}", (Claim("clinic_info", 0, "{{clinic_info}}"),)), "Facts about a doctor need no claim"),
        (
            Reply("الدكتورة عندها خبرة 9 سنين"),
            "«9»: no result of this turn holds it"
            if settings.agent_v3_model_writes_numbers
            else "a digit or a currency outside a placeholder",
        ),
        (Reply("الدكتورة موجودة: {{doctor}}"), "Check: doctor."),
    ],
)
def test_the_second_try_knows_what_was_wrong(booking_chat, bad, reason):
    h = booking_chat

    def corrected(ctx, results):
        assert reason in ctx["grounding_rejection_reason"]
        return Reply("دكتورة هالة تخصصها جلدية.")

    assert h.send("مين دكتورة هالة؟", search("هالة", "doctors"), bad, corrected) == "ok"


def test_a_doctor_comes_with_the_branches_they_work_in(booking_chat):
    h = booking_chat
    hala = items(h, "هالة", "doctors")[0]["summary"]
    ahmed = items(h, "أحمد", "doctors")[0]["summary"]
    assert "Branches: " in hala and "التجمع" in hala and "مدينة نصر" not in hala.split("Services:")[0]
    assert "مدينة نصر" in ahmed.split("Services:")[0]


# ------------------------------------------------------------- what the model is told


def rule(part):
    (line,) = [line for line in INSTRUCTIONS.splitlines() if part in line]
    return line


def test_a_question_without_a_saved_answer_goes_to_reception():
    """BL-A24, the owner's decision."""
    assert "agrees in words" in rule("context.unconfirmed_booking holds")
    line = rule("When the clinic saved no answer")
    assert "handoff_to_reception" in line and "do not guess" in line
    assert "ask about that one by its name" in rule("A branch the customer names always wins")
    assert "do not hand off" in rule("how a visit can be changed or cancelled later")
    assert "Never promise that somebody will call" in rule("Say that the team was told only in the turn")
