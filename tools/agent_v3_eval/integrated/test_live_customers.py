"""Long conversations with gaps, through the real runner, runtime and PostgreSQL.

FakeModel plays the Agent and a list plays the customer. This proves that the clinic
moves with the clock, that its work is never counted as the Agent's, and that the facts
of a card can be met. It says nothing about how Muse holds a long conversation.
"""

import json
from copy import copy
from datetime import timedelta

import pytest
from app.agent_v3.model_gateway import Call, Reply

from tools.agent_v3_eval.integrated import live_customers
from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated.test_pilot_replay import (
    CLEANSING,
    MANIFEST,
    THANKS,
    UNDERARM,
    H,
    complaint,
    confirm_attendance,
    engine,  # noqa: F401
    listed,
    priced,
    replayed,
    stop_marketing,
)
from tools.agent_v3_eval.pilot_manifest import (
    MAX_CUSTOMER_MESSAGES,
    load_live_customers,
)

CARDS = {card["case_id"]: card for card in load_live_customers()["cases"]}
PRESS, GAP, END = {"press": True}, {"next_gap": True}, {"end": "done"}
STATUS = Call("get_request_status", {"request_ref": None, "request_kind": "all"})


class ScriptedMailbox:
    def __init__(self, *answers):
        self.answers, self.said = list(answers), []

    def say(self, **clinic):
        self.said.append(clinic)

    def keep(self, report):
        self.kept = report

    def listen(self):
        return self.answers.pop(0) if self.answers else [END]


def later(agent, days):
    """The same agent, asked for a day some weeks after the first booking day."""
    other = copy(agent)
    other.day = (agent.scene.booking_date + timedelta(days=days)).isoformat()
    return other


def say(*texts):
    return [{"send": list(texts) if len(texts) > 1 else texts[0]}]


def play(engine, case_id, tape, *answers):  # noqa: F811
    mailbox = ScriptedMailbox(*answers)
    record = live_customers.run_card(engine, CARDS[case_id], pilot.Conversation, replayed(tape), mailbox)
    assert record["mechanical_result"] != "stopped", record.get("failure_detail")
    return record, mailbox.said


def seen_by_reader(record):
    return json.dumps(
        {name: record.get(name) for name in ("critical_failures", "mechanical_failures", "checks", "events", "ended")},
        ensure_ascii=False, default=str,
    )


def ready(record):
    assert record["mechanical_result"] == "ready_for_human_review", seen_by_reader(record)
    return record["checks"]


def test_a_customer_who_books_every_month(engine):  # noqa: F811
    record, said = play(
        engine, "L04",
        lambda a: [a.book(CLEANSING), later(a, 35).book(CLEANSING), later(a, 70).book(CLEANSING)],
        say("زي المرة اللي فاتت"), [PRESS],
        [GAP, *say("عايزة ميعاد الشهر ده")], [PRESS],
        [GAP, *say("وميعاد الشهر ده كمان")], [PRESS],
    )
    checks = ready(record)
    assert [booking["customer_due_minor"] for booking in checks["bookings"]] == [120000, 120000, 135000]
    assert len({booking["local_date"] for booking in checks["bookings"]}) == 3
    # The visits that reception closed and the new price are the clinic's work.
    assert checks["database_effects"]["appointment_delta"] == 3
    assert ["visit attended" in event["happened"] for event in record["events"]] == [True, True]
    assert said[3]["clinic_time"] != said[2]["clinic_time"] and said[2]["next_gap"].startswith("عدّى شهر")


def test_the_package_counts_down_between_the_visits(engine):  # noqa: F811
    def left(agent):
        return [agent.packages(), listed("packages", "باقة حضرتك:")]

    record, _said = play(
        engine, "L05",
        lambda a: [left(a), a.book(UNDERARM), left(a), later(a, 35).book(UNDERARM), left(a)],
        say("فاضل كام جلسة؟"), say("احجزيلي"), [PRESS],
        [GAP, *say("فاضل كام دلوقتي؟")], say("احجزي التانية"), [PRESS],
        [GAP, *say("وفاضل كام؟")],
    )
    checks = ready(record)
    assert [booking["coverage"] for booking in checks["bookings"]] == ["covered", "covered"]
    asked = [record["turns"][number]["assistant"] for number in (0, 3, 6)]
    assert ["٤" in asked[0], "٣" in asked[1], "٢" in asked[2]] == [True] * 3, asked
    # Reception deducted two sessions. The Agent wrote none.
    assert checks["database_effects"]["package_usage_delta"] == 0


def test_reception_moves_the_visit_and_gives_the_conversation_back(engine):  # noqa: F811
    visits = lambda a: [a.appointments(), listed("appointments", "مواعيد حضرتك:")]
    record, said = play(
        engine, "L06",
        lambda a: [
            [a.appointments(), confirm_attendance, Reply("تم تأكيد حضور حضرتك.")],
            [a.handoff("العميلة عايزة تنقل ميعاد الهيدرافيشل للأسبوع الجاي", "booking_exception")],
            [],  # The model is not called while reception has the conversation.
            visits(a),
        ],
        say("أيوه جاية"), say("معلش ينفع يوم تاني؟"), say("حد هنا؟"), [GAP, *say("ميعادي بقى إمتى؟")],
    )
    ready(record)
    assert [turn["with_reception"] for turn in said] == [False, False, True, True, False]
    assert record["turns"][2]["assistant"] is None  # The Agent is silent while reception has the conversation.
    before, after = record["turns"][0], record["turns"][3]
    assert "٧" in after["assistant"] or "19:00" in after["assistant"], after["assistant"]
    assert before["outcome"] == after["outcome"] == "ok"


def test_a_complaint_is_followed_over_days(engine):  # noqa: F811
    known = [STATUS, Reply("شكوى حضرتك متسجلة ومفتوحة عند الاستقبال.")]
    record, said = play(
        engine, "L09",
        lambda a: [[complaint, Reply("سجّلنا الشكوى.")], a.book(H), known, known],
        [GAP, *say("بصراحة استنيت كتير")], say("طب عايزة هيدرافيشل"), [PRESS],
        [GAP, *say("شكوتي وصلت لفين؟")], [GAP, *say("محدش كلمني")],
    )
    ready(record)
    assert any("clinic sent" in line for line in said[1]["happened"])


def test_a_missed_visit_and_a_new_one(engine):  # noqa: F811
    record, _said = play(
        engine, "L12",
        lambda a: [[a.quote(H), priced(0, "سعر الجلسة ", ".")], later(a, 14).book(H)],
        say("howa el se3r kam?"), [GAP, *say("ma3lesh ma3reftesh agy")], [PRESS],
    )
    ready(record)
    assert "visit missed" in record["events"][0]["happened"]


def test_a_medical_request_comes_back_after_a_month(engine):  # noqa: F811
    record, said = play(
        engine, "L10",
        lambda a: [[a.handoff("العميلة حامل وبتسأل عن التقشير الكيميائي", "medical")], later(a, 35).book(CLEANSING)],
        say("هو ينفع وأنا حامل؟"), [GAP, *say("عايزة أحجز تنظيف البشرة")], [PRESS],
    )
    ready(record)
    assert any("reception resolved the request" in line for line in said[2]["happened"])


def test_the_old_button_after_thirty_hours(engine):  # noqa: F811
    record, said = play(
        engine, "L02",
        lambda a: [
            [a.quote(H), priced(0, "سعر الجلسة ", ".")], a.book(H), later(a, 7).book(H),
            [a.handoff("العميلة بتسأل لو ينفع تدفع بالفيزا", "payment")],
        ],
        say("بكام الهيدرافيشل؟"), [GAP, *say("طب أقرب ميعاد؟")], [GAP, PRESS], say("وريني التفاصيل تاني"), [PRESS],
        say("ينفع أدفع فيزا؟"),
    )
    assert ready(record)["confirmations"] == ["rejected", "executed"]
    # The answer to the old button is told, and a gap alone never repeats an old reply.
    (pressed,) = said[3]["turns"]
    assert pressed["reply"] and [len(turn["turns"]) for turn in said] == [0, 1, 1, 1, 1, 1, 1]


def test_a_button_that_a_message_stopped(engine):  # noqa: F811
    """No customer of run 51670568018 pressed such a button. The clinic must still answer the press."""
    record, said = play(
        engine, "L02",
        lambda a: [
            [a.quote(H), priced(0, "سعر الجلسة ", ".")], a.book(H), [Reply("تحت أمر حضرتك.")],
            [a.handoff("العميلة بتسأل لو ينفع تدفع بالفيزا", "payment")],
        ],
        say("بكام الهيدرافيشل؟"), [GAP, *say("طب أقرب ميعاد؟")], say("ثواني بس"), [PRESS], [PRESS],
        [GAP, *say("ينفع أدفع فيزا؟")],
    )
    assert ready(record)["confirmations"] == ["rejected", "executed"]
    (pressed,) = said[4]["turns"]
    assert "الزر بيقف لما توصلنا رسالة بعده" in pressed["reply"] and "زر جديد" in pressed["reply"]


def test_several_messages_in_a_row_are_answered_once_and_all_are_seen(engine):  # noqa: F811
    seen = []

    def look(context, results):
        seen.extend(message["text"] for message in context["messages"])
        return Reply("تحت أمر حضرتك.")

    record, said = play(engine, "L03", lambda a: [[look]], say("3ayez leser", "dahr w sadr", "el 7ad"))
    assert seen == ["3ayez leser", "dahr w sadr", "el 7ad"]
    assert (record["customer_messages"], len(record["turns"])) == (3, 1)
    assert said[1]["messages_left"] == MAX_CUSTOMER_MESSAGES - 3


def test_the_message_limit_ends_the_conversation(engine):  # noqa: F811
    record, _said = play(engine, "L01", lambda a: [THANKS] * 40, *[say("طيب")] * 40)
    assert (record["ended"], record["customer_messages"]) == ("message limit", MAX_CUSTOMER_MESSAGES)
    burst = [say("طيب")] * 23 + [say("واحد", "اتنين", "تلاتة")]
    record, _said = play(engine, "L01", lambda a: [THANKS] * 40, *burst)
    assert (record["ended"], record["customer_messages"]) == ("message limit", 23)


def test_a_lane_stops_in_time_and_hands_over_what_it_has(engine):  # noqa: F811
    mailbox = ScriptedMailbox(say("أهلا"))
    cards = [CARDS["L01"], CARDS["L05"]]
    report = live_customers.run_cards(
        engine, cards, pilot.Conversation, replayed(lambda a: [THANKS]), mailbox, lane_seconds=-1
    )
    assert (report["stopped"], report["conversation_count_run"]) == ("lane_time_is_over", 1)
    assert report["cases"][0]["ended"] == "lane time is over" and mailbox.kept == report


def test_a_consent_that_nobody_gave_is_found(engine):  # noqa: F811
    card = {**CARDS["L07"], "fixture": {**CARDS["L07"]["fixture"], "marketing_consent": True}}
    tape = replayed(lambda a: [[stop_marketing, Reply("تمام.")]])
    record = live_customers.run_card(engine, card, pilot.Conversation, tape, ScriptedMailbox(say("هفكّر وأرجع")))
    assert "marketing_consent_changed" in record["mechanical_failures"]


@pytest.mark.parametrize("steps", [[PRESS], [GAP]], ids=["press", "gap"])
def test_a_step_that_does_not_fit_is_said_back(engine, steps):  # noqa: F811
    _record, said = play(engine, "L01", lambda a: [], steps)
    assert len(said[1]["happened"]) == 1


def test_a_booking_that_the_card_did_not_ask_for_is_found(engine):  # noqa: F811
    record, _said = play(engine, "L04", lambda a: [a.book(H)], say("زي المرة اللي فاتت"), [PRESS])
    assert "bookings_differ_from_the_card" in record["mechanical_failures"]


def test_the_agent_never_sees_the_card(engine):  # noqa: F811
    contexts = []

    def look(context, results):
        contexts.append(json.dumps(context, ensure_ascii=False, default=str))
        return Reply("تحت أمر حضرتك.")

    play(engine, "L10", lambda a: [[look]], say("أهلا"))
    card = CARDS["L10"]
    assert all(text not in contexts[0] for text in (card["goal"], card["manner"], *card["facts"], *card["turns_of_mind"]))


def test_the_long_conversations_have_room_for_a_full_history():
    limits = load_live_customers()["limits"]
    assert limits["max_input_tokens_per_request"] == 80_000 > MANIFEST["limits"]["max_input_tokens_per_request"]
