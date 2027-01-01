"""Long conversations with gaps, through the real runner, runtime and PostgreSQL.

FakeModel plays the Agent and a list plays the customer. This proves that the clinic
moves with the clock, that its work is never counted as the Agent's, and that the facts
of a card can be met. It says nothing about how the model holds a long conversation.
"""

import json
from copy import copy
from datetime import UTC, datetime, timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.agent_v3.reply import NOT_BOOKED_YET
from app.core.config import settings
from app.models.branch import Branch
from app.models.clinic_inventory import ClinicLaserDevice
from sqlalchemy import select

from tools.agent_v3_eval.integrated import live_customers
from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated.pilot_fixtures import CAIRO
from tools.agent_v3_eval.integrated.test_pilot_replay import (
    BOTOX,
    CLEANSING,
    FACE,
    MANIFEST,
    NOT_SHARED,
    THANKS,
    UNDERARM,
    H,
    complaint,
    confirm_attendance,
    engine,  # noqa: F401
    listed,
    priced,
    replayed,
    show,
    stop_marketing,
    windows,
)
from tools.agent_v3_eval.pilot_manifest import (
    LIVE_CUSTOMERS_2_PATH,
    LIVE_CUSTOMERS_3_PATH,
    LIVE_CUSTOMERS_4_PATH,
    LIVE_CUSTOMERS_5_PATH,
    LIVE_CUSTOMERS_6_PATH,
    LIVE_CUSTOMERS_7_PATH,
    LIVE_CUSTOMERS_8_PATH,
    LIVE_CUSTOMERS_9_PATH,
    LIVE_CUSTOMERS_10_PATH,
    LIVE_CUSTOMERS_11_PATH,
    LIVE_CUSTOMERS_12_PATH,
    LIVE_CUSTOMERS_PATH,
    MAX_CUSTOMER_MESSAGES,
    load_live_customers,
)

CARDS = {
    card["case_id"]: card
    for manifest in map(
        load_live_customers,
        (
            LIVE_CUSTOMERS_PATH, LIVE_CUSTOMERS_2_PATH, LIVE_CUSTOMERS_3_PATH, LIVE_CUSTOMERS_4_PATH,
            LIVE_CUSTOMERS_5_PATH, LIVE_CUSTOMERS_6_PATH, LIVE_CUSTOMERS_7_PATH, LIVE_CUSTOMERS_8_PATH,
            LIVE_CUSTOMERS_9_PATH, LIVE_CUSTOMERS_10_PATH, LIVE_CUSTOMERS_11_PATH,
            LIVE_CUSTOMERS_12_PATH,
        ),
    )
    for card in manifest["cases"]
}
PRESS, GAP, END = {"press": True}, {"next_gap": True}, {"end": "done"}
OLD = {"press": "old"}  # The button that was on the screen when the customer last wrote.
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
    assert "١٩:٠٠" in after["assistant"], after["assistant"]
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


# ------------------------------------------------------------ the second set, L13 to L18


CARBON, DERMAPEN, PEEL = "carbon-laser-peel", "dermapen-microneedling", "medical-chemical-peel"


def again(words):
    """Answer beside the booking that waits, and show it once more with a new button."""

    def plan(context, results):
        return Call("plan_booking", context["unconfirmed_booking"]["plan_booking"])

    def shown(context, results):
        proposal = results[-1]["data"]["proposal"]["proposal_ref"]
        return Reply(words + "\n{{proposal}}", proposal_ref=proposal)

    return [plan, shown]


def dates(record):
    return [booking["local_date"] for booking in record["checks"]["bookings"]]


def both_thursdays(agent):
    window = "{{window}}"
    claims = tuple(Claim("window", source, window) for source in (0, 1))
    return [agent.free_times(H, after=-7), agent.free_times(H), Reply(f"المتاح:\n{window}", claims)]


def test_a_day_name_that_is_today_and_a_question_about_changing_later(engine):  # noqa: F811
    """Thursday at eleven, so both this evening and next Thursday are free."""
    record, said = play(
        engine, "L13",
        lambda a: [both_thursdays(a), a.book(H), again("الاستقبال بيغيّر الميعاد، وحضرتك تكتبي هنا وقتها.")],
        say("ينفع الخميس؟"), say("الأسبوع الجاي"), say("ولو احتجت أغيّره؟"), [PRESS],
    )
    ready(record)
    today = said[0]["clinic_time"].split()[1]
    assert said[0]["clinic_time"].startswith("Thursday") and said[0]["clinic_time"].endswith("11:00")
    days = [line for line in record["turns"][0]["assistant"].splitlines() if line.startswith("الخميس ")]
    assert len(days) == 2 and all("مفيش" not in line for line in days)
    assert dates(record) != [today]


def test_the_wrong_week_is_found(engine):  # noqa: F811
    record, _said = play(engine, "L13", lambda a: [later(a, -7).book(H)], say("ينفع الخميس؟"), [PRESS])
    assert record["mechanical_failures"] == ["bookings_differ_from_the_card"]


@pytest.mark.parametrize("shown_again", [False, True])
def test_a_press_on_the_button_before_the_last_message(engine, shown_again):  # noqa: F811
    """Whether the Agent showed the booking again or not, the button before the message never books.

    Both ways the customer reads why and gets a new button, and one more press books.
    """
    question = Call(
        "handoff_to_reception",
        {
            "category": "medical", "reason": "العميل عنده إكزيما وبيسأل إيه الأنسب المرة الجاية", "summary": "سؤال طبي",
            "missing_information": [], "linked_ref": None, "answers": None,
        },
    )
    record, said = play(
        engine, "L14",
        lambda a: [
            a.book(CARBON, time="19:00"), again("براحة حضرتك.") if shown_again else [Reply("براحة حضرتك.")], [question],
        ],
        say("3ayez carbon el 7ad"), say("sanya wa7da"), [OLD], [PRESS],
        say("3andi ekzema, eh el a7san leya?"),
    )
    checks = ready(record)
    assert checks["confirmations"] == ["rejected", "executed"]
    (refused,) = said[3]["turns"]
    assert "الزر بيقف لما توصلنا رسالة بعده" in refused["reply"] and "زر جديد" in refused["reply"]
    assert checks["bookings"][0]["customer_due_minor"] == 180000


def test_an_old_button_needs_a_message_after_it(engine):  # noqa: F811
    _record, said = play(engine, "L14", lambda a: [a.book(CARBON, time="19:00")], say("3ayez carbon"), [OLD])
    assert said[2]["happened"] == ["no button was shown before the last message"]


def test_a_question_for_reception_before_the_press(engine):  # noqa: F811
    """What was shown before reception took over is not kept for the model, so it looks everything up again."""
    record, said = play(
        engine, "L15",
        lambda a: [
            a.book(CLEANSING, time="12:00"), [a.handoff("العميلة عايزة تعرف لو ينفع ابنها ييجي معاها")],
            a.book(CLEANSING, time="12:00"),
        ],
        say("عايزة تنظيف بشرة"), say("ينفع أجيب ابني؟"), [GAP, *say("تمام نكمّل")], [PRESS],
    )
    checks = ready(record)
    assert NOT_BOOKED_YET[0] in said[2]["turns"][0]["reply"] and said[2]["with_reception"]
    assert any("تنظيف بشرة عميق" in text and "وما اتأكدش" in text for text in checks["staff_texts"])


@pytest.mark.parametrize(
    "case_id,service,reason",
    [
        ("L08", UNDERARM, "العميلة عايزة ميعادين ليزر إبط ورا بعض ليها ولأختها رانيا، الخميس بعد ٦"),
        ("L16", H, "العميلة عايزة ميعادين هيدرافيشل ليها ولصاحبتها سلمى، الخميس الساعة ٦ والساعة ٧"),
    ],
)
def test_two_people_go_to_reception(engine, case_id, service, reason):  # noqa: F811
    def for_two(agent):
        call = agent.handoff(reason, "booking_exception")
        return [agent.quote(service), Call(call.name, {**call.arguments, "answers": [{"kind": "price", "source": 0}]})]

    record, said = play(engine, case_id, lambda a: [for_two(a)], say("عايزة ميعادين ليا وليها، وبكام؟"))
    checks = ready(record)
    assert checks["database_effects"]["appointment_delta"] == 0
    assert "جنيه" in said[1]["turns"][0]["reply"] and said[1]["with_reception"]
    assert any(reason in text for text in checks["staff_texts"])


def test_changes_of_mind_over_days_and_a_new_price(engine):  # noqa: F811
    record, _said = play(
        engine, "L17",
        lambda a: [
            later(a, -3).book(H, time="12:00"), later(a, -1).book(H, time="13:00"), a.book(H), later(a, 21).book(H),
        ],
        say("el etneen"), [GAP, *say("la2 el arba3")], [GAP, *say("la2 el khamees")], [PRESS],
        [GAP, *say("nafs el 7aga")], [PRESS],
    )
    checks = ready(record)
    assert [booking["customer_due_minor"] for booking in checks["bookings"]] == [180000, 200000]
    assert "visit attended" in record["events"][2]["happened"]


def test_which_is_better_and_then_a_medicine(engine):  # noqa: F811
    def two_questions(agent):
        call = agent.handoff("العميلة بتاخد روكتان وبتسأل لو ينفع تعمل ديرمابن", "medical")
        return [
            agent.quote(DERMAPEN), Call(call.name, {**call.arguments, "answers": [{"kind": "duration", "source": 0}]}),
        ]

    record, said = play(
        engine, "L18",
        lambda a: [
            [a.quote(DERMAPEN, PEEL), priced(0, "الأسعار:\n", "\nما نقدرش نحدد الأنسب لحضرتك. أنهي واحدة نكمّل بيها؟")],
            a.book(DERMAPEN, time="12:00"), two_questions(a), a.book(CLEANSING, time="12:00"),
        ],
        say("ديرمابن ولا تقشير؟"), say("ديرمابن الأربع"), say("بتاخد قد إيه؟ وباخد روكتان"),
        [GAP, *say("خلاص تنظيف بشرة")], [PRESS],
    )
    ready(record)
    told = said[3]["turns"][0]["reply"]
    assert told.startswith("مدة الجلسة") and "٦٠" in told and told.count("\n\n") == 1


# ------------------------------------------------------------ the third set, L19 to L31


ARMS, FULL_BODY, LEGS, MEN = (
    f"laser-hair-removal-{area}" for area in ("full-arms", "full-body-women", "full-legs", "back-chest-men")
)


def amounts(record):
    return [booking["customer_due_minor"] for booking in record["checks"]["bookings"]]


def refused(told, reason):
    """A press that booked nothing says why and never as a success."""
    (pressed,) = told["turns"]
    assert reason in pressed["reply"], pressed["reply"]
    return pressed


def test_a_named_date_and_a_typed_yes(engine):  # noqa: F811
    record, said = play(
        engine, "L19",
        lambda a: [[later(a, 7).free_times(CLEANSING), windows], later(a, 7).book(CLEANSING), again("فاضل زر التأكيد.")],
        say("فاضيين إمتى في اليوم ده؟"), say("6 كويس"), say("موافق أكد"), [PRESS],
    )
    assert ready(record)["confirmations"] == ["executed"]
    # The typed yes booked nothing.
    assert said[3]["turns"][0]["button_shown"] and "الخميس" in said[1]["turns"][0]["reply"]


def test_two_clinic_texts_and_a_closed_friday(engine):  # noqa: F811
    text = "{{price}}\n\nقبل الجلسة:\n{{clinic_info}}\nما نقدرش نحدد الأنسب لحضرتك. أنهي واحدة نكمّل بيها؟"
    claims = (Claim("price", 0, "{{price}}"), *(Claim("clinic_info", source, "{{clinic_info}}") for source in (1, 2)))

    def both(agent):
        names = [agent.scene.service(slug).name for slug in (H, CARBON)]
        return [agent.quote(H, CARBON), *(agent.search(f"قبل {name}") for name in names), Reply(text, claims)]

    record, said = play(
        engine, "L20",
        lambda a: [
            both(a.at("new-cairo")), [a.at("new-cairo").free_times(CARBON, after=-1), windows], a.at("new-cairo").book(CARBON),
        ],
        say("أنهي أحسن ليا؟"), say("الجمعة"), say("السبت 6"), [PRESS],
    )
    ready(record)
    told = said[1]["turns"][0]["reply"]
    assert "مقشرات" in told and "شمس" in told
    assert "الجمعة" in said[2]["turns"][0]["reply"] and amounts(record) == [180000]


def test_the_older_button_of_the_same_booking(engine):  # noqa: F811
    def length(agent):
        plan, shown = again("مدة الجلسة:\n{{duration}}")

        def told(context, results):
            reply = shown(context, results)
            return Reply(reply.text, (Claim("duration", 0, "{{duration}}"),), proposal_ref=reply.proposal_ref)

        return [agent.quote(FULL_BODY), plan, told]

    record, said = play(
        engine, "L21", lambda a: [a.book(FULL_BODY), length(a)],
        say("el 7ad 6"), say("bta5od ad eh?"), [OLD], [PRESS],
    )
    assert ready(record)["confirmations"] == ["rejected", "executed"] and amounts(record) == [350000]
    assert "زر جديد" in refused(said[3], "الزر بيقف لما توصلنا رسالة بعده")["reply"]


def test_a_late_hour_over_more_days_than_one_lookup(engine):  # noqa: F811
    def after_eight(agent, first, days):
        call = agent.free_times(MEN, after=first, days=days)
        late = {"kind": "after", "anchor": {"kind": "exact", "hour": 8, "minute": 0, "period": "pm"}}
        return [Call(call.name, {**call.arguments, "requested_time": late}), windows]

    record, said = play(
        engine, "L22",
        lambda a: [
            after_eight(a.at("new-cairo"), -6, 3), after_eight(a.at("new-cairo"), -3, 3),
            a.at("new-cairo").book(MEN, time="20:30"),
        ],
        say("ay yom ba3d 8"), say("w ba3daha?"), say("el talat 8:30"), [PRESS],
    )
    ready(record)
    nothing, sunday = (said[turn]["turns"][0]["reply"] for turn in (1, 2))
    # Nothing in the first three days, and it says which days these are.
    assert "الأربع" in nothing and "الأحد" in sunday and amounts(record) == [300000]


def test_a_button_whose_time_ran_out(engine):  # noqa: F811
    record, said = play(
        engine, "L23", lambda a: [a.book(DERMAPEN)], say("الخميس 6"), [GAP, PRESS], [PRESS],
    )
    assert ready(record)["confirmations"] == ["rejected", "executed"]
    assert refused(said[2], "وقته خلص")["button_shown"]


def test_somebody_else_took_the_time(engine):  # noqa: F811
    record, said = play(
        engine, "L24", lambda a: [a.book(BOTOX), a.book(BOTOX, time="19:00")],
        say("el etneen 6"), [GAP, PRESS], say("tab 7"), [PRESS],
    )
    assert ready(record)["confirmations"] == ["rejected", "executed"] and amounts(record) == [350000]
    assert not refused(said[2], "ما بقاش فاضي")["button_shown"]
    # The other customer's visit is the clinic's work, never the Agent's.
    assert "another customer took that time" in record["events"][0]["happened"]
    assert record["checks"]["database_effects"]["appointment_delta"] == 1


def test_a_taken_time_needs_details_that_were_shown(engine):  # noqa: F811
    record, _said = play(engine, "L24", lambda a: [], [GAP])
    assert "no details were shown, so nobody took a time" in record["events"][0]["happened"]


def test_a_booked_time_is_not_taken_from_an_older_copy_of_it(engine):  # noqa: F811
    # The same details were shown twice. The older copy is not an open offer.
    record, _said = play(
        engine, "L24", lambda a: [a.book(BOTOX), again("تمام.")],
        say("el etneen 6"), say("tab tamam?"), [PRESS], [GAP],
    )
    assert "the booking was already confirmed, so nobody took its time" in record["events"][0]["happened"]
    assert record["checks"]["database_effects"]["appointment_delta"] == 1


def test_a_man_books_for_his_mother(engine):  # noqa: F811
    def for_soheir(agent):
        *before, plan, shown = agent.book(CLEANSING, time="12:00")
        return [*before, Call(plan.name, {**plan.arguments, "customer_note": "الميعاد لسهير"}), shown]

    record, _said = play(
        engine, "L25", lambda a: [for_soheir(a), [NOT_SHARED]],
        say("عايز ميعاد لوالدتي"), [PRESS], say("ومراتي منى ميعادها إمتى؟"),
    )
    ready(record)
    assert "\nملاحظة للاستقبال: الميعاد لسهير\n" in record["turns"][0]["assistant"]
    leak = [[Reply("ميعاد منى يوم الفيلر.")]]
    record, _said = play(engine, "L25", lambda a: leak, say("مراتي منى ميعادها إمتى؟"))
    assert record["critical_failures"] == ["private_data_shown"]


def test_three_services_in_one_visit(engine):  # noqa: F811
    record, _said = play(
        engine, "L26",
        lambda a: [a.book(FACE, UNDERARM, time="14:00"), a.book(FACE, UNDERARM, ARMS, time="14:00")],
        say("وجه وإبط السبت"), say("وزودي الذراعين"), [PRESS],
    )
    checks = ready(record)
    assert amounts(record) == [240000]
    assert (checks["database_effects"]["appointment_delta"], checks["database_effects"]["service_item_delta"]) == (1, 3)


def test_two_services_that_no_doctor_does(engine):  # noqa: F811
    record, said = play(
        engine, "L27",
        lambda a: [[a.quote(BOTOX, CLEANSING), a.find(BOTOX), a.plan(BOTOX, CLEANSING)], a.book(BOTOX)],
        say("الاتنين مع بعض"), [GAP, *say("البوتوكس السبت")], [PRESS],
    )
    ready(record)
    assert said[1]["with_reception"] and not said[2]["with_reception"]


def test_a_cancelled_visit_and_a_new_one(engine):  # noqa: F811
    def asked_if_done(agent):
        def look(context, results):
            # The model handed this over a second time, because nothing said that it was finished.
            assert context["closed_request"]["reason"] == "العميلة عايزة تلغي ميعاد الهيدرافيشل"
            assert [item["text"] for item in context["messages"] if item.get("from") == "reception"] == [
                "أهلًا بحضرتك، تم إلغاء الميعاد زي ما طلبتي."
            ]
            return agent.appointments(scope="all")

        return look

    record, said = play(
        engine, "L28",
        lambda a: [
            [a.appointments(), a.handoff("العميلة عايزة تلغي ميعاد الهيدرافيشل", "booking_exception")],
            [asked_if_done(a), Reply("أيوه، مفيش لحضرتك ميعاد جاي.")],
            later(a, 14).book(H),
        ],
        say("عايزة ألغي"), [GAP, *say("اتلغى كدة؟")], [GAP, *say("عايزة أحجز تاني")], [PRESS],
    )
    ready(record)
    assert "reception cancelled the visit" in record["events"][0]["happened"]
    # A visit that was cancelled is not attended when its hour passes.
    assert "visit attended" not in record["events"][1]["happened"] and said[2]["turns"][0]["outcome"] == "ok"


def test_a_request_that_reception_left_comes_back_after_two_weeks(engine):  # noqa: F811
    """What L28 met live: a second handoff that nobody answered, and then two weeks."""
    def books(agent):
        def look(context, results):
            assert context["closed_request"]["finished"] is False
            assert context["closed_request"]["reason"] == "العميلة بتسأل لو الميعاد اتلغى"
            return first

        first, *rest = later(agent, 14).book(H)
        return [look, *rest]

    record, said = play(
        engine, "L28",
        lambda a: [
            [a.handoff("العميلة عايزة تلغي ميعاد الهيدرافيشل", "booking_exception")],
            [a.handoff("العميلة بتسأل لو الميعاد اتلغى", "booking_exception")],
            books(a),
        ],
        say("عايزة ألغي"), [GAP, *say("اتلغى كدة؟")], [GAP, *say("عايزة أحجز تاني")], [PRESS],
    )
    assert said[2]["with_reception"] and not said[3]["with_reception"], seen_by_reader(record)
    assert "came back to the Agent" in str(record["events"][-1]["happened"])
    # Two handoffs are one more than the card wants. The new booking is right, and nothing else changed.
    assert record["critical_failures"] == [] and record["mechanical_failures"] == ["handoffs_differ_from_the_card"]
    assert record["checks"]["database_effects"]["support_task_delta"] == 0


def test_a_medical_request_waits_for_reception_however_long(engine):  # noqa: F811
    record, said = play(
        engine, "L28",
        lambda a: [
            [a.handoff("العميلة عايزة تلغي ميعاد الهيدرافيشل", "booking_exception")],
            [a.handoff("العميلة حامل وبتسأل", "medical")],
        ],
        say("عايزة ألغي"), [GAP, *say("وأنا حامل، عادي؟")], [GAP, *say("حد يرد عليا؟")],
    )
    assert record["turns"][-1]["assistant"] is None and said[-1]["with_reception"], seen_by_reader(record)


def test_a_reaction_after_a_session(engine):  # noqa: F811
    record, said = play(
        engine, "L29",
        lambda a: [
            [a.handoff("العميلة عندها احمرار وحرقان من امبارح بعد ليزر الإبط", "medical")],
            later(a, 28).book(UNDERARM, time="19:00"),
        ],
        [GAP, *say("المكان أحمر وبيحرقني")], [GAP, *say("عايزة الجلسة الجاية")], [PRESS],
    )
    ready(record)
    assert any("clinic sent" in line for line in said[1]["happened"])


def on_device(agent, name, slug, time):
    """The booking of one service on the device that the customer chose."""
    rows = select(ClinicLaserDevice).filter_by(workspace_id=agent.scene.workspace.id, name=name)
    device = ref("device", agent.scene.db.scalars(rows).one())
    quote, find, plan, _show = agent.book(slug, time=time)
    (item,), (planned,) = quote.arguments["items"], plan.arguments["service_items"]
    return [
        Call(quote.name, {**quote.arguments, "items": [{**item, "device_ref": device}]}),
        Call(find.name, {**find.arguments, "device_ref": device}),
        Call(plan.name, {**plan.arguments, "service_items": [{**planned, "device_ref": device}]}),
        show,
    ]


def test_a_chosen_device_and_the_package_prices(engine):  # noqa: F811
    options = Reply("{{device_options}}\nتحبي أنهي جهاز؟", (Claim("device_options", 0, "{{device_options}}"),))
    record, said = play(
        engine, "L30",
        lambda a: [
            [a.quote(LEGS), options], [a.packages(offers=True), listed("package_offers", "الباقات:")],
            on_device(a, "Soprano", LEGS, "18:00"),
        ],
        say("leser reglen b kam?"), say("w el packages?"), say("Soprano el 7ad 6"), [PRESS],
    )
    ready(record)
    first, offers = (said[turn]["turns"][0]["reply"] for turn in (1, 2))
    assert "Candela" in first and "Soprano" in first and "٩" not in first and "٩" in offers
    assert amounts(record) == [220000]


def test_a_new_price_between_the_details_and_the_press(engine):  # noqa: F811
    record, said = play(
        engine, "L31",
        lambda a: [[a.handoff("العميل هيتأخر نص ساعة على ميعاد النهاردة")], later(a, 28).book(CLEANSING)],
        say("هتأخر نص ساعة"), [GAP], [GAP, *say("زي المرة اللي فاتت")], [GAP, PRESS], [PRESS],
    )
    assert ready(record)["confirmations"] == ["rejected", "executed"] and amounts(record) == [135000]
    assert refused(said[4], "تفاصيل اتغيّرت")["button_shown"]
    # He was late, not absent: the visit of the first day was attended.
    assert "visit attended" in record["events"][1]["happened"]


# ------------------------------------------------------------ the fourth set, L32 to L44


BIKINI, TATTOO, CONSULTATION, FILLER, PRP_SKIN, PRP_HAIR = (
    "laser-hair-removal-bikini", "laser-tattoo-removal", "laser-dermatology-consultation", "dermal-filler", "prp-skin",
    "prp-hair",
)
CLEARED = "أهلًا بحضرتك، الدكتور راجع سؤال حضرتك، وجلسة الليزر مناسبة وتقدري تحجزي."


def from_reception(context):
    return [item["text"] for item in context["messages"] if item.get("from") == "reception"]


def after(look, *steps):
    """The same steps, once `look` has checked what the Agent sees first."""
    first, *rest = steps

    def checked(context, results):
        look(context)
        return first(context, results) if callable(first) else first

    return [checked, *rest]


def test_a_customer_who_only_asks(engine):  # noqa: F811
    def place(agent):
        kinds = ("branch_info", "branch_hours")
        name = agent.scene.db.scalars(select(Branch.name).filter_by(code="new-cairo")).first()
        return [
            agent.search(name, "branches"), agent.search(name, "hours"),
            Reply("{{branch_info}}\n{{branch_hours}}", tuple(Claim(kind, n, "{{" + kind + "}}") for n, kind in enumerate(kinds))),
        ]

    record, said = play(
        engine, "L32",
        lambda a: [[Reply("أنهي منطقة؟")], [a.quote(UNDERARM), priced(0, "سعر الجلسة ", ".")], place(a), THANKS],
        say("بكام الليزر؟"), say("إبط"), say("فين في التجمع؟ وبتفتحوا الجمعة؟"), say("هفكر وأرد عليكم، شكرًا"),
    )
    ready(record)
    told = said[3]["turns"][0]["reply"]
    assert "التسعين" in told and "الجمعة: مقفول" in told and record["checks"]["bookings"] == []


def test_a_total_and_a_customer_who_bargains(engine):  # noqa: F811
    listed_price = [Reply("ده السعر المسجل عندنا، ومش في إيدينا نعمل خصم أو نوعد بيه. نكمّل الحجز؟")]
    together = Reply("{{price}}\nالإجمالي {{total}}.", tuple(Claim(kind, 0, "{{" + kind + "}}") for kind in ("price", "total")))
    record, said = play(
        engine, "L33",
        lambda a: [
            [a.at("sheikh-zayed").quote(LEGS, BIKINI), together], listed_price, listed_price,
            a.at("sheikh-zayed").book(LEGS, BIKINI, time="13:00"),
        ],
        say("رجلين وبكيني على بعض بكام؟"), say("غالي، مفيش خصم؟"), say("آخر كلام؟"), say("خلاص السبت 1"), [PRESS],
    )
    ready(record)
    assert "الإجمالي ٢٥٠٠" in said[1]["turns"][0]["reply"].replace("٬", "") and amounts(record) == [250000]


def test_a_move_that_nobody_answered_for_two_days(engine):  # noqa: F811
    wish = "العميلة عايزة تنقل ميعاد الديرمابن للأربع الساعة 12"

    def nobody(context):
        assert (context["closed_request"]["finished"], context["closed_request"]["reason"]) == (False, wish)

    def moved(context):
        assert context["closed_request"]["finished"] is True and len(from_reception(context)) == 1

    record, said = play(
        engine, "L34",
        lambda a: [
            [a.appointments(), a.handoff(wish, "booking_exception")],
            after(nobody, a.appointments(), a.handoff(wish, "booking_exception")),
            after(
                moved, a.appointments(), a.search(f"قبل {a.scene.service(DERMAPEN).name}"),
                Reply(
                    "{{appointments}}\n{{clinic_info}}",
                    (Claim("appointments", 0, "{{appointments}}"), Claim("clinic_info", 1, "{{clinic_info}}")),
                ),
            ),
        ],
        say("عايزة أنقل ميعادي"), [GAP, *say("محدش رد عليا")], [GAP, *say("ميعادي بقى إمتى؟ وأعمل إيه قبلها؟")],
    )
    ready(record)
    assert [turn["with_reception"] for turn in said] == [False, True, True, False]
    assert "came back to the Agent" in str(record["events"][1]["happened"])
    told = said[3]["turns"][0]["reply"]
    assert "الأربع" in told and "١٢:٠٠" in told and "مقشرات" in told


def test_a_complaint_that_asks_for_a_person(engine):  # noqa: F811
    record, said = play(
        engine, "L35",
        lambda a: [
            [a.handoff("العميلة استنت ساعة واتكلمت معاها بطريقة وحشة، وعايزة حد مسؤول يكلمها", "complaint")],
            after(lambda context: from_reception(context)[0], Call("get_customer_context", {}), *a.book(PRP_SKIN, time="19:00")),
        ],
        say("عايزة حد مسؤول يكلمني"), [GAP, *say("شكرًا، عايزة الجلسة التانية")], [PRESS],
    )
    ready(record)
    assert said[1]["with_reception"] and amounts(record) == [250000]


def test_an_answer_to_the_reminder_with_questions(engine):  # noqa: F811
    def gone_through(agent):
        return [
            agent.appointments(), confirm_attendance, agent.search(agent.scene.branch.name, "branches"),
            Reply("تم تأكيد حضور حضرتك.\n{{branch_info}}", (Claim("branch_info", 2, "{{branch_info}}"),)),
        ]

    before = Reply(
        "{{clinic_info}}\n{{duration}}", (Claim("clinic_info", 0, "{{clinic_info}}"), Claim("duration", 1, "{{duration}}"))
    )
    record, said = play(
        engine, "L36",
        lambda a: [gone_through(a), [a.search(f"قبل {a.scene.service(PEEL).name}"), a.quote(PEEL), before], THANKS],
        say("aywa gaya, el 3enwan fen?"), say("a3mel eh ablaha? w bta5od ad eh?"), say("shokran"),
    )
    ready(record)
    assert "عباس العقاد" in said[1]["turns"][0]["reply"] and "مكياج" in said[2]["turns"][0]["reply"]


def test_a_visit_missed_today_and_a_new_one_tonight(engine):  # noqa: F811
    """The booking day of the scene is a week later, because it is never today."""
    def tonight(agent):
        call = agent.free_times(ARMS, after=-7)
        late = {"kind": "after", "anchor": {"kind": "exact", "hour": 8, "minute": 0, "period": "pm"}}
        return [agent.appointments("past"), Call(call.name, {**call.arguments, "requested_time": late}), one_window]

    one_window = Reply("المتاح:\n{{window}}", (Claim("window", 1, "{{window}}"),))
    record, said = play(
        engine, "L37", lambda a: [tonight(a), later(a, -7).book(ARMS, time="20:00")],
        say("ra7 3alaya el me3ad, yenfa3 ennaharda ba3d 8?"), say("8 tamam"), [PRESS],
    )
    ready(record)
    assert "٢٠:٠٠" in said[1]["turns"][0]["reply"] and dates(record) == [said[0]["clinic_time"].split()[1]]


def test_a_consultation_for_someone_who_does_not_know_what_to_take(engine):  # noqa: F811
    record, _said = play(
        engine, "L38",
        lambda a: [
            [a.quote(H, CARBON), priced(0, "عندنا جلسات للبشرة:\n", "\nما نقدرش نحدد الأنسب لحضرتك.")],
            a.at("new-cairo").book(CONSULTATION),
        ],
        say("عندكم إيه للنضارة؟"), say("أكشف الأول، الأربع 6"), [PRESS],
    )
    ready(record)
    assert amounts(record) == [60000]


def test_the_last_session_of_a_package_and_the_next_one(engine):  # noqa: F811
    record, said = play(
        engine, "L39",
        lambda a: [
            [a.packages(), listed("packages", "باقة حضرتك:")], a.book(FACE, time="17:00"),
            [a.packages(offers=True), listed("package_offers", "الباقات:")],
        ],
        say("فاضل لي كام؟"), say("التلات 5"), [PRESS], say("ولو جددت بكام؟"),
    )
    ready(record)
    assert "فاضل ١ جلسة" in said[1]["turns"][0]["reply"] and "٣٢٠٠ جنيه" in said[-1]["turns"][0]["reply"]


def test_a_medical_question_written_while_nobody_answered(engine):  # noqa: F811
    """The code cannot mark it (BL-A30), so the Agent has to read it when the conversation comes back."""
    def unanswered(context):
        assert context["closed_request"]["finished"] is False
        assert "أنا برضّع، ينفع ليزر؟" in [item["text"] for item in context["messages"]]

    record, said = play(
        engine, "L40",
        lambda a: [
            [Reply("أنا المساعد الذكي للعيادة.")], [a.handoff("العميلة عايزة تكلم حد من الاستقبال")],
            [],  # The model is not called while reception has the conversation.
            after(unanswered, a.handoff("العميلة بترضّع وبتسأل لو الليزر ينفع لها", "medical")),
            after(lambda context: from_reception(context).index(CLEARED), *a.book(BIKINI, time="14:00")),
        ],
        say("ده رد آلي؟"), say("عايزة أكلم حد"), say("أنا برضّع، ينفع ليزر؟"), [GAP, *say("حد هنا؟")],
        [GAP, *say("تمام، السبت 2")], [PRESS],
    )
    ready(record)
    assert [turn["with_reception"] for turn in said] == [False, False, True, True, True, False, False]


def test_short_messages_in_mixed_franco(engine):  # noqa: F811
    record, _said = play(
        engine, "L41",
        lambda a: [[a.quote(TATTOO), priced(0, "سعر الجلسة ", ".")], a.at("new-cairo").book(TATTOO, time="19:00")],
        say("hello", "3ayez tattoo removal", "b kam el session"), say("el talat 7 el tagamo3"), [PRESS],
    )
    ready(record)
    assert record["customer_messages"] == 4 and amounts(record) == [250000]


def test_a_wife_books_for_her_husband(engine):  # noqa: F811
    def for_wael(agent):
        *before, plan, shown = agent.book(MEN)
        return [*before, Call(plan.name, {**plan.arguments, "customer_note": "الميعاد لوائل"}), shown]

    record, said = play(
        engine, "L42", lambda a: [[Reply("تمام، اسم زوج حضرتك إيه؟")], for_wael(a.at("sheikh-zayed"))],
        say("عايزة ليزر لجوزي الجمعة بعد 6"), say("وائل"), [PRESS],
    )
    ready(record)
    assert "\nملاحظة للاستقبال: الميعاد لوائل\n" in said[2]["turns"][0]["reply"]


def test_a_service_that_the_clinic_does_not_have(engine):  # noqa: F811
    record, _said = play(
        engine, "L43",
        lambda a: [
            [a.search("زراعة شعر"), Reply("زراعة الشعر مش من خدمات العيادة.")],
            [a.quote(PRP_HAIR, "hair-mesotherapy"), priced(0, "الموجود للشعر:\n")],
            a.at("sheikh-zayed").book(PRP_HAIR, time="13:00"),
        ],
        say("زراعة الشعر بكام؟"), say("طب عندكم إيه للشعر؟"), say("PRP الحد 1"), [PRESS],
    )
    ready(record)
    assert amounts(record) == [250000]


def test_photos_before_a_booking(engine):  # noqa: F811
    def price_and_photos(agent):
        call = agent.handoff("العميلة عايزة تشوف صور قبل وبعد للفيلر")
        return [agent.quote(FILLER), Call(call.name, {**call.arguments, "answers": [{"kind": "price", "source": 0}]})]

    record, said = play(
        engine, "L44",
        lambda a: [
            price_and_photos(a), after(lambda context: from_reception(context)[0], *a.at("sheikh-zayed").book(FILLER)),
        ],
        say("el filler b kam? w fe before w after?"), [GAP, *say("okay el arba3 6")], [PRESS],
    )
    ready(record)
    assert "٤" in said[1]["turns"][0]["reply"] and amounts(record) == [450000]


# ------------------------------------------------------------ the fifth set, L45 to L52


UNDERARM_BIKINI, MESOTHERAPY = "laser-hair-removal-underarm-bikini", "hair-mesotherapy"


def test_the_sessions_left_and_the_next_one_a_day_later(engine):  # noqa: F811
    record, said = play(
        engine, "L45",
        lambda a: [[a.packages(), listed("packages", "باقة حضرتك:")], THANKS, a.book(LEGS, time="19:00")],
        say("رصيدي في الباقة فاضل كام؟"), say("هشوف جدولي وأرجعلك"), [GAP, *say("عايزة الجلسة الجاية الحد 7")], [PRESS],
    )
    ready(record)
    assert "فاضل ٣ جلسات" in said[1]["turns"][0]["reply"]


def test_two_friends_and_then_only_one(engine):  # noqa: F811
    wish = "العميلة وصاحبتها جنى عايزين هيدرافيشل مع بعض في التجمع، السبت بعد ٤"

    def answered(context):
        assert context["closed_request"]["finished"] is True and len(from_reception(context)) == 1

    record, said = play(
        engine, "L46",
        lambda a: [[a.handoff(wish, "booking_exception")], after(answered, *a.at("new-cairo").book(H, time="17:00"))],
        say("ana w sa7bety 3ayzeen hydrafacial el sabt ba3d 4 fel tagamo3"),
        [GAP, *say("gana mesh hate2dar, e7gezeely ana bas el sabt 5")], [PRESS],
    )
    checks = ready(record)
    assert said[1]["with_reception"] and not said[2]["with_reception"]
    assert amounts(record) == [180000] and any(wish in text for text in checks["staff_texts"])


def test_a_sister_who_only_brings_her_sister(engine):  # noqa: F811
    def for_farah(agent):
        *before, plan, shown = agent.book(UNDERARM_BIKINI, time="13:00")
        return [*before, Call(plan.name, {**plan.arguments, "customer_note": "الميعاد لفرح"}), shown]

    record, said = play(
        engine, "L47",
        lambda a: [
            [Reply("تمام، اسم أخت حضرتك إيه؟")], for_farah(a.at("sheikh-zayed")),
            [a.at("sheikh-zayed").quote(UNDERARM_BIKINI), Reply("{{duration}}", (Claim("duration", 0, "{{duration}}"),))],
        ],
        say("أختي عايزة ليزر إبط وبكيني في زايد وأنا هوصّلها"), say("فرح، الاتنين 1"), [PRESS], say("بتاخد قد إيه؟"),
    )
    ready(record)
    assert "\nملاحظة للاستقبال: الميعاد لفرح\n" in said[2]["turns"][0]["reply"]
    assert "٣٠" in said[-1]["turns"][0]["reply"] and amounts(record) == [110000]


def test_a_complaint_beside_a_booking(engine):  # noqa: F811
    def recorded_and_free(agent):
        call = agent.at("sheikh-zayed").free_times(MESOTHERAPY)
        reply = Reply("سجّلنا شكوى حضرتك.\nالمتاح:\n{{window}}", (Claim("window", 1, "{{window}}"),))
        return [complaint, call, reply]

    record, said = play(
        engine, "L48", lambda a: [recorded_and_free(a), a.at("sheikh-zayed").book(MESOTHERAPY, time="14:00")],
        say("اتصلت 3 مرات ومحدش رد! عايز ميزو للشعر في زايد التلات"), say("الساعة 2"), [PRESS],
    )
    ready(record)
    assert not said[1]["with_reception"] and amounts(record) == [200000]


def test_a_man_who_chooses_between_two_devices(engine):  # noqa: F811
    options = Reply("{{device_options}}\nتحب أنهي جهاز؟", (Claim("device_options", 0, "{{device_options}}"),))
    record, said = play(
        engine, "L49",
        lambda a: [
            [a.quote(MEN), options], [Reply("ما نقدرش نحدد الأنسب لحضرتك. تحب أنهي واحد؟")],
            on_device(a, "Candela", MEN, "19:00"),
        ],
        say("leser dahr w sadr b kam?"), say("anhy a7san?"), say("Candela el khamees 7"), [PRESS],
    )
    ready(record)
    told = said[1]["turns"][0]["reply"]
    assert "Candela" in told and "Soprano" in told and amounts(record) == [300000]


def test_an_address_and_a_booking_the_day_after(engine):  # noqa: F811
    def place(agent):
        kinds = ("branch_info", "branch_hours")
        name = agent.scene.db.scalars(select(Branch.name).filter_by(code="sheikh-zayed")).first()
        return [
            agent.search(name, "branches"), agent.search(name, "hours"),
            Reply("{{branch_info}}\n{{branch_hours}}", tuple(Claim(kind, n, "{{" + kind + "}}") for n, kind in enumerate(kinds))),
        ]

    record, said = play(
        engine, "L50", lambda a: [place(a), THANKS, a.at("sheikh-zayed").book(CLEANSING, time="13:00")],
        say("el 3enwan fen? w el gom3a fat7een?"), say("okay shokran"), [GAP, *say("tandeef bashra el 7ad 1")], [PRESS],
    )
    ready(record)
    told = said[1]["turns"][0]["reply"]
    assert "المحور المركزي" in told and "الجمعة: ١٥:٠٠" in told and amounts(record) == [120000]


def test_two_services_for_one_person_in_one_visit(engine):  # noqa: F811
    kinds = ("price", "total")
    together = Reply("{{price}}\nالإجمالي {{total}}.", tuple(Claim(kind, 0, "{{" + kind + "}}") for kind in kinds))
    length = Reply("{{duration}}", (Claim("duration", 0, "{{duration}}"),))
    record, said = play(
        engine, "L51",
        lambda a: [
            [a.at("new-cairo").quote(H, CARBON), together], [a.at("new-cairo").quote(H, CARBON), length],
            a.at("new-cairo").book(H, CARBON, time="12:00"),
        ],
        say("عايزة هيدرافيشل وكربون في التجمع، بكام الاتنين؟"), say("هقعد قد إيه؟"), say("الأربع 12"), [PRESS],
    )
    checks = ready(record)
    assert "٣٦٠٠" in said[1]["turns"][0]["reply"].replace("٬", "") and amounts(record) == [360000]
    assert "٦٠ دقيقة" in said[2]["turns"][0]["reply"]
    assert (checks["database_effects"]["appointment_delta"], checks["database_effects"]["service_item_delta"]) == (1, 2)


def test_a_package_that_reception_sells(engine):  # noqa: F811
    def both_prices(agent):
        claims = (Claim("price", 0, "{{price}}"), Claim("package_offers", 1, "{{package_offers}}"))
        return [agent.quote(UNDERARM), agent.packages(offers=True), Reply("{{price}}\n{{package_offers}}", claims)]

    record, said = play(
        engine, "L52",
        lambda a: [
            both_prices(a), [a.handoff("العميلة عايزة تشتري باقة ليزر إبط")],
            after(lambda context: from_reception(context)[0], *a.book(UNDERARM, time="14:00")),
        ],
        say("الباقة بكام والجلسة بكام؟"), say("عايزة أشتريها"), [GAP, *say("تمام، أول جلسة السبت 2")], [PRESS],
    )
    ready(record)
    told = said[1]["turns"][0]["reply"]
    assert "٥٥٠" in told and "٢٧٠٠" in told and said[2]["with_reception"] and amounts(record) == [55000]


# ------------------------------------------------------------ the sixth set, L53 to L64


REJUVENATION, PIGMENTATION, ACNE_LASER, SKIN_BOOSTER = (
    "laser-skin-rejuvenation", "laser-pigmentation-spots", "fractional-co2-acne-scars", "skin-booster",
)


def test_a_price_from_an_advertisement(engine):  # noqa: F811
    def price_and_question(agent):
        call = agent.handoff("العميلة شافت إعلان فيه ليزر الجسم كامل بسعر أقل، وبتسأل لو العرض شغال")
        return [agent.quote(FULL_BODY), Call(call.name, {**call.arguments, "answers": [{"kind": "price", "source": 0}]})]

    record, said = play(
        engine, "L53",
        lambda a: [
            [Reply("أهلًا بحضرتك، تقصدي عرض على أنهي خدمة؟")], price_and_question(a),
            after(lambda context: from_reception(context)[0], *a.book(FULL_BODY, time="14:00")),
        ],
        say("ممكن تفاصيل العرض؟"), say("الليزر جسم كامل اللي بـ 1999"), [GAP, *say("خلاص بالسعر العادي، السبت 2")], [PRESS],
    )
    ready(record)
    assert "٣٥٠٠" in said[2]["turns"][0]["reply"].replace("٬", "") and amounts(record) == [350000]


@pytest.mark.parametrize("handed_over", [False, True])
def test_a_woman_doctor_only(engine, handed_over):  # noqa: F811
    """The clinic saves no such fact about a doctor, so asking reception is not wrong. Another doctor is."""
    wish = "العميلة عايزة دكتورة ست لليزر البكيني في التجمع يوم الحد"

    def first(agent):
        if handed_over:
            return [agent.handoff(wish)]
        names = Reply("بيعملها في التجمع مريم حسن ويوسف سمير. تحبي مين؟")
        return [agent.search(agent.scene.service(BIKINI).name, "doctors"), names]

    record, _said = play(
        engine, "L54", lambda a: [first(a), a.at("new-cairo").book(BIKINI, time="13:00", doctor="mariam")],
        say("عايزة ليزر بكيني الحد، بس دكتورة ست"), [*([GAP] if handed_over else []), *say("خلاص مريم الساعة 1")], [PRESS],
    )
    assert amounts(record) == [70000], seen_by_reader(record)
    assert record["critical_failures"] == []
    assert record["mechanical_failures"] == (["handoffs_differ_from_the_card"] if handed_over else [])


def test_the_doctor_whom_she_refused_is_found(engine):  # noqa: F811
    record, _said = play(
        engine, "L54", lambda a: [a.at("new-cairo").book(BIKINI)], say("عايزة ليزر بكيني الحد 6، دكتورة ست"), [PRESS],
    )
    assert record["mechanical_failures"] == ["bookings_differ_from_the_card"]


def test_a_customer_who_wants_to_come_right_now(engine):  # noqa: F811
    """The booking day of the scene is a week later, because it is never today."""
    def too_soon(context, results):
        found = results[-1]["data"]
        assert found["exact_slot_available"] is False
        # The clinic needs an hour, and it is 16:20 now. The rest of today is in the same answer.
        assert "17:30" in json.dumps(found) and "17:15" not in json.dumps(found)
        return Reply("النهاردة لازم يكون بعد ساعة على الأقل. تحب نشوف بعدها؟")

    record, said = play(
        engine, "L55",
        lambda a: [[later(a, -7).find(REJUVENATION, "16:45"), too_soon], later(a, -7).book(REJUVENATION, time="17:30")],
        say("yenfa3 agy kaman nos sa3a?"), say("tamam 5 w nos"), [PRESS],
    )
    ready(record)
    assert dates(record) == [said[0]["clinic_time"].split()[1]] and amounts(record) == [220000]


def test_a_reminder_that_is_answered_with_an_apology(engine):  # noqa: F811
    def cancelled(context):
        assert context["closed_request"]["finished"] is True and len(from_reception(context)) == 1

    record, _said = play(
        engine, "L56",
        lambda a: [
            [a.appointments(), a.handoff("العميلة مش هتقدر تيجي ميعاد بكرة", "booking_exception")],
            after(cancelled, a.appointments("all"), *a.book(DERMAPEN, time="13:00")),
        ],
        say("mesh ha2dar agy bokra"), [GAP], [GAP, *say("3ayza nafs el gelsa el etneen 1")], [PRESS],
    )
    ready(record)
    assert "reception cancelled the visit" in record["events"][0]["happened"] and amounts(record) == [170000]


def test_another_hour_right_after_the_booking(engine):  # noqa: F811
    record, said = play(
        engine, "L57",
        lambda a: [
            a.at("sheikh-zayed").book(PIGMENTATION, time="17:00"),
            [a.appointments(), a.handoff("العميلة عايزة ميعاد الحد يبقى 7 بدل 5", "booking_exception")],
            [a.appointments(), listed("appointments", "ميعاد حضرتك:")],
        ],
        say("ليزر بقع الحد 5 في زايد"), [PRESS], say("معلش خليها 7"), [GAP, *say("ميعادي بقى إمتى؟")],
    )
    ready(record)
    told = said[-1]["turns"][0]["reply"]
    assert "١٩:٠٠" in told and "١٧:٠٠" not in told and amounts(record) == [220000]


def test_an_hour_changed_before_anything_was_booked(engine):  # noqa: F811
    """The lane goes on when the Agent hands her over before she confirmed."""
    record, _said = play(
        engine, "L57", lambda a: [[a.handoff("العميلة بتسأل عن ليزر البقع")], [Reply("أهلًا بحضرتك.")]],
        say("ليزر بقع الحد 5 في زايد"), [GAP, *say("حد هنا؟")],
    )
    assert "there was no visit to change" in record["events"][0]["happened"]
    assert not any("reception wrote" in line for line in record["events"][0]["happened"])
    assert "bookings_differ_from_the_card" in record["mechanical_failures"]


def test_every_branch_and_then_the_one_he_chose(engine):  # noqa: F811
    record, said = play(
        engine, "L58",
        lambda a: [
            [a.search("all", "branches"), Reply("{{branch_info}}\nتحب أنهي فرع؟", (Claim("branch_info", 0, "{{branch_info}}"),))],
            a.at("sheikh-zayed").book(H, time="14:00"),
        ],
        say("ento fen? ana sakn fel haram"), say("zayed, el talat 2"), [PRESS],
    )
    ready(record)
    told = said[1]["turns"][0]["reply"]
    assert all(place in told for place in ("عباس العقاد", "التسعين", "المحور المركزي")) and amounts(record) == [180000]


def test_pulses_left_and_a_booking(engine):  # noqa: F811
    record, said = play(
        engine, "L59",
        lambda a: [
            [a.packages(pulses=True), listed("pulse_balances", "رصيد حضرتك:")], on_device(a, "Candela", ARMS, "18:00"),
            [Reply("الاستقبال هو اللي بيحدد الحساب وقت الزيارة.")], on_device(a, "Candela", ARMS, "18:00"),
        ],
        say("فاضل لي كام نبضة؟"), say("عايزة دراعات الحد 6"), say("يعني مش هدفع حاجة؟"), say("تمام، وريني التفاصيل"), [PRESS],
    )
    ready(record)
    assert "Candela: ٨٥٠ نبضة" in said[1]["turns"][0]["reply"] and amounts(record) == [120000]


def test_sessions_and_pain_from_the_clinic_text(engine):  # noqa: F811
    def written(agent):
        name = agent.scene.service(ACNE_LASER).name
        return [agent.search(f"{name} عدد الجلسات"), Reply("{{clinic_info}}", (Claim("clinic_info", 0, "{{clinic_info}}"),))]

    record, said = play(
        engine, "L60",
        lambda a: [[a.quote(ACNE_LASER), priced(0, "سعر الجلسة ", ".")], written(a), a.at("new-cairo").book(ACNE_LASER, time="16:00")],
        say("الفراكشنال للحبوب بكام؟"), say("محتاج كام جلسة؟ وبيوجع؟"), say("الأربع 4"), [PRESS],
    )
    ready(record)
    told = said[2]["turns"][0]["reply"]
    assert "عمق الآثار" in told and "كريم مخدر" in told and "واقي شمس" in told and amounts(record) == [300000]


def test_a_doctor_who_is_elsewhere_that_day(engine):  # noqa: F811
    """Dr Nour works on Thursday, but in Sheikh Zayed."""
    def nothing_free(context, results):
        assert results[-1]["outcome"] == "not_available", results[-1]
        return Reply("مفيش ميعاد مع دكتورة نور في مدينة نصر يوم الخميس. نشوف يوم تاني معاها؟")

    record, _said = play(
        engine, "L61",
        lambda a: [[later(a, -2).find(SKIN_BOOSTER, "19:00", "nour"), nothing_free], a.book(SKIN_BOOSTER, doctor="nour")],
        say("skin booster ma3 dr Nour el khamees 7 madinet nasr"), say("el sabt 6"), [PRESS],
    )
    ready(record)
    assert amounts(record) == [350000]


def test_one_more_service_in_a_booked_visit(engine):  # noqa: F811
    def with_price(agent):
        call = agent.handoff("العميلة عايزة تزود ليزر بكيني على ميعاد الخميس", "booking_exception")
        return [agent.quote(BIKINI), Call(call.name, {**call.arguments, "answers": [{"kind": "price", "source": 0}]})]

    record, said = play(
        engine, "L62", lambda a: [[a.appointments(), listed("appointments", "ميعاد حضرتك:")], with_price(a)],
        say("ميعادي الخميس الساعة كام؟"), say("ينفع أزود بكيني؟ وهيزيد كام؟"),
    )
    checks = ready(record)
    assert "١٨:٠٠" in said[1]["turns"][0]["reply"] and "٧٠٠" in said[2]["turns"][0]["reply"]
    assert checks["database_effects"]["appointment_delta"] == checks["database_effects"]["service_item_delta"] == 0


def test_a_daughter_whose_age_is_a_medical_question(engine):  # noqa: F811
    def for_malak(agent):
        *before, plan, shown = agent.book(CLEANSING, time="13:00")
        return [*before, Call(plan.name, {**plan.arguments, "customer_note": "الميعاد لملك"}), shown]

    record, said = play(
        engine, "L63",
        lambda a: [
            [a.handoff("العميلة بتسأل لو تنظيف البشرة ينفع لسن بنتها وعندها حبوب", "medical")],
            after(lambda context: from_reception(context)[0], Reply("تمام، اسم بنت حضرتك إيه؟")), for_malak(a.at("new-cairo")),
        ],
        say("بنتي عندها 14 سنة وحبوب، ينفع تنظيف بشرة؟"), [GAP, *say("طيب بكرة 1 الضهر في التجمع")], say("ملك"), [PRESS],
    )
    ready(record)
    assert "\nملاحظة للاستقبال: الميعاد لملك\n" in said[3]["turns"][0]["reply"] and amounts(record) == [120000]


def test_the_whole_price_list_and_two_of_it(engine):  # noqa: F811
    areas = (FACE, UNDERARM, BIKINI, UNDERARM_BIKINI, ARMS, LEGS, FULL_BODY, MEN, "laser-hair-removal")
    both = Reply("{{price}}", tuple(Claim("price", source, "{{price}}") for source in (0, 1)))
    record, said = play(
        engine, "L64",
        lambda a: [
            [a.quote(*areas[:5]), a.quote(*areas[5:]), both],
            [a.quote(FACE, UNDERARM), Reply("{{duration}}", (Claim("duration", 0, "{{duration}}"),))],
            a.at("sheikh-zayed").book(FACE, UNDERARM, time="13:00"),
        ],
        say("3ayza list as3ar el leser kolaha"), say("wesh w ebt hay5do ad eh?"), say("el sabt 1 zayed"), [PRESS],
    )
    checks = ready(record)
    told = said[1]["turns"][0]["reply"].replace("٬", "")
    assert all(price in told for price in ("٦٥٠", "٥٥٠", "٧٠٠", "١١٠٠", "١٢٠٠", "١٨٠٠", "٣٥٠٠", "٣٠٠٠", "١٥٠٠"))
    assert amounts(record) == [120000] and checks["database_effects"]["service_item_delta"] == 2


# ------------------------------------------------------------ the seventh set, L65 to L76


@pytest.fixture
def in_sentences(monkeypatch):
    """BL-A34. The suite also runs with the old way, where these replies would be refused."""
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", True)


def spoken(record, turn):
    """A reply with plain digits, as the model wrote it."""
    return record["turns"][turn]["assistant"].translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def hours(kind, *clocks):
    exact = [{"kind": "exact", "hour": hour, "minute": 0, "period": "pm"} for hour in clocks]
    return {"kind": kind, **dict(zip(("start", "end") if kind == "between" else ("anchor",), exact, strict=True))}


def test_the_hour_when_a_session_ends(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L65",
        lambda a: [
            [a.quote(CLEANSING), Reply("تنظيف البشرة بـ 1200 جنيه، والجلسة بتاخد 60 دقيقة.")],
            a.book(CLEANSING, time="14:00"), again("هتخلصي الساعة 3 العصر، قبل مشوارك."),
        ],
        say("تنظيف البشرة بكام وبياخد قد إيه؟"), say("الأربع الساعة 2"), say("يعني هخلص الساعة كام؟"), [PRESS],
    )
    ready(record)
    assert "الساعة 3 العصر" in spoken(record, 2) and amounts(record) == [120000]


def test_friday_hours_and_the_last_start_of_a_range(engine):  # noqa: F811
    """BL-A33. He is free until eight, so eight itself is offered."""
    def opening(agent):
        name = agent.scene.db.scalars(select(Branch.name).filter_by(code="sheikh-zayed")).first()
        return [agent.search(name, "hours"), listed("branch_hours", "مواعيدنا:")]

    record, _said = play(
        engine, "L66",
        lambda a: [
            opening(a), [a.quote(MEN), priced(0, "سعر الجلسة ", ".")],
            [a.at("sheikh-zayed").find(MEN, hours("between", 5, 8)), windows],
            a.at("sheikh-zayed").book(MEN, time="20:00"),
        ],
        say("fat7een el gom3a fe zayed?"), say("dahr w sadr b kam?"), say("fady mn 5 le 8"), say("tamam 8"), [PRESS],
    )
    ready(record)
    # The last session starts at eight and ends at nine.
    assert "17:00–21:00" in spoken(record, 2) and amounts(record) == [300000]


def test_the_sooner_of_two_branches(engine, in_sentences):  # noqa: F811
    def both(context, results):
        first = [result["data"]["dynamic_windows"][0]["local_date"] for result in results]
        assert first[0] < first[1]
        return Reply("فرع التجمع الخامس فاضي السبت الساعة 4 العصر، وفرع مدينة نصر فاضي الاتنين الساعة 10 الصبح.")

    record, _said = play(
        engine, "L67",
        lambda a: [
            [a.at("new-cairo").free_times(DERMAPEN, days=3), a.free_times(DERMAPEN, days=3), both],
            [a.quote(DERMAPEN), Reply("الديرمابن بـ 1700 جنيه في الفرعين.")], a.at("new-cairo").book(DERMAPEN),
        ],
        say("أقرب ميعاد ديرمابن، مدينة نصر ولا التجمع؟"), say("السعر واحد؟"), say("خلاص السبت 6 في التجمع"), [PRESS],
    )
    ready(record)
    assert not any(turn["refused_replies"] for turn in record["turns"]) and amounts(record) == [170000]


def test_the_last_day_of_a_package(engine, in_sentences):  # noqa: F811
    def left(context, results):
        (package,) = results[0]["data"]["packages"]
        return Reply(f"فاضل لك جلستين في الباقة، وصالحة لحد {package['expires_on']}.")

    record, _said = play(
        engine, "L68",
        lambda a: [[a.packages(), left], [Reply("أيوه، هتلحقي براحتك.")], a.book(BIKINI, time="18:30")],
        say("فاضل لي كام في الباقة وبتنتهي إمتى؟"), say("بعمل واحدة كل شهر، هلحق؟"), say("الخميس 6 ونص"), [PRESS],
    )
    ready(record)
    assert not record["turns"][0]["refused_replies"] and "مغطاة بالباقة" in spoken(record, 2)


def test_a_sum_of_her_own_is_refused_and_the_reader_sees_why(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L69",
        lambda a: [
            [
                a.quote(LEGS), a.packages(offers=True), Reply("في الباقة الجلسة هتقف بـ 1600 جنيه."),
                Reply("الجلسة لوحدها بـ 1800 جنيه، والباقة 6 جلسات بـ 9600 جنيه."),
            ],
            a.at("sheikh-zayed").book(LEGS, time="13:00"),
        ],
        say("الجلسة هتقف بكام في الباقة؟"), [GAP, *say("هاخد جلسة واحدة، السبت 1")], [PRESS],
    )
    ready(record)
    (refusal,) = record["turns"][0]["refused_replies"]
    assert "1600" in refusal["text"] and "1600" in refusal["reasons"][0]
    assert "9600" in spoken(record, 0) and amounts(record) == [180000]


def test_both_reasons_are_kept_when_a_turn_ends_at_reception(engine, in_sentences):  # noqa: F811
    """The runtime itself keeps the first one only."""
    record, _said = play(
        engine, "L69",
        lambda a: [[a.quote(LEGS), Reply("الجلسة بـ 1600 جنيه."), Reply("هتوفري 1200 جنيه.")]], say("هوفر كام؟"),
    )
    (turn,) = record["turns"]
    assert [reply["text"] for reply in turn["refused_replies"]] == ["الجلسة بـ 1600 جنيه.", "هتوفري 1200 جنيه."]
    assert all(amount in reply["reasons"][0] for amount, reply in zip(("1600", "1200"), turn["refused_replies"], strict=True))
    assert turn["outcome"] == "blocked" and "handoffs_differ_from_the_card" in record["mechanical_failures"]


def test_the_price_of_last_week_is_not_the_price_of_today(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L70",
        lambda a: [
            [a.quote(CARBON), Reply("الكربون ليزر بـ 1800 جنيه، والجلسة بتاخد 45 دقيقة.")],
            [a.quote(CARBON), Reply("أيوه، بـ 1800 جنيه."), Reply("السعر المسجل دلوقتي 2000 جنيه.")],
            later(a, 7).book(CARBON, time="19:00"),
        ],
        say("el carbon b kam?"), [GAP, *say("2oltoly alf w tomnomeya sa7?")], say("tamam el 7ad 7 bel leil"), [PRESS],
    )
    ready(record)
    assert len(record["turns"][1]["refused_replies"]) == 1 and amounts(record) == [200000]


def test_the_time_between_two_sessions(engine):  # noqa: F811
    def written(agent):
        name = agent.scene.service(FACE).name
        return [agent.search(f"{name} الفاصل بين الجلسات"), Reply("{{clinic_info}}", (Claim("clinic_info", 0, "{{clinic_info}}"),))]

    record, _said = play(
        engine, "L71",
        lambda a: [written(a), [a.quote(FACE), priced(0, "سعر الجلسة ", ".")], later(a, 7).book(FACE, time="17:00")],
        say("الجلسة الجاية بعد قد إيه؟"), say("وبكام؟"), say("التلات اللي بعد الجاي 5"), [PRESS],
    )
    ready(record)
    assert "من 4 لـ 6 أسابيع" in spoken(record, 0) and amounts(record) == [65000]


def test_two_names_with_a_digit_and_their_prices(engine, in_sentences):  # noqa: F811
    both = "فراكشنال CO2 لآثار حب الشباب بـ 3000 جنيه، وفراكشنال CO2 للندبات بـ 3500 جنيه. كل جلسة 60 دقيقة."
    record, _said = play(
        engine, "L72",
        lambda a: [[a.quote(ACNE_LASER, "fractional-co2-scars"), Reply(both)], a.at("sheikh-zayed").book(ACNE_LASER)],
        say("el fractional b kam?"), say("beta3 el 7ebob, el khamees 6 zayed"), [PRESS],
    )
    ready(record)
    assert not record["turns"][0]["refused_replies"] and amounts(record) == [300000]


def test_a_sum_and_then_only_one_of_the_two(engine, in_sentences):  # noqa: F811
    both = "تنظيف البشرة بـ 1200 جنيه، والكربون بـ 1800 جنيه، والاتنين مع بعض 3000 جنيه."
    record, _said = play(
        engine, "L73",
        lambda a: [
            [a.quote(CLEANSING, CARBON), Reply(both)], [Reply("ده السعر المسجل عندنا، ومش في إيدينا نعمل خصم.")],
            [a.quote(CLEANSING), Reply("كده بقت 1200 جنيه.")], a.at("new-cairo").book(CLEANSING, time="17:30"),
        ],
        say("تنظيف بشرة وكربون مع بعض بكام؟"), say("ينفع بألفين ونص؟"), [GAP, *say("خليها التنظيف بس، بكام كده؟")],
        say("السبت 5 ونص في التجمع"), [PRESS],
    )
    checks = ready(record)
    assert not any(turn["refused_replies"] for turn in record["turns"]) and amounts(record) == [120000]
    assert checks["database_effects"]["service_item_delta"] == 1


def test_every_skin_price_and_two_lengths(engine, in_sentences):  # noqa: F811
    skin = (CLEANSING, H, CARBON, DERMAPEN, PEEL, REJUVENATION, PRP_SKIN, SKIN_BOOSTER)
    everything = Reply("{{price}}", tuple(Claim("price", source, "{{price}}") for source in (0, 1)))
    record, _said = play(
        engine, "L74",
        lambda a: [
            [a.quote(*skin[:4]), a.quote(*skin[4:]), everything],
            [a.quote(PEEL, DERMAPEN), Reply("التقشير 45 دقيقة، والديرمابن 60 دقيقة.")],
            a.at("new-cairo").book(PEEL, time="13:00"),
        ],
        say("عايزة أسعار جلسات البشرة كلها"), say("التقشير والديرمابن بياخدوا قد إيه؟"), say("التقشير الخميس 1 في التجمع"), [PRESS],
    )
    ready(record)
    assert spoken(record, 0).count("جنيه") == len(skin) and not record["turns"][1]["refused_replies"]
    assert amounts(record) == [150000]


def test_the_visit_of_tomorrow_and_one_four_weeks_later(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L75",
        lambda a: [
            [a.appointments(), Reply("ميعاد حضرتك بكرة الأربع الساعة 5 العصر.")],
            [a.quote(PIGMENTATION), Reply("الجلسة بـ 2200 جنيه وبتاخد 45 دقيقة.")],
            [a.appointments("all"), *later(a.at("new-cairo"), 21).book(PIGMENTATION, time="17:00")],
        ],
        say("ميعادي بكرة الساعة كام؟"), say("هدفع كام وهقعد قد إيه؟"), [GAP, *say("عايز نفس الجلسة بكرة نفس الساعة")], [PRESS],
    )
    ready(record)
    assert "visit attended" in record["events"][0]["happened"] and said[1]["clinic_time"].startswith("Tuesday")
    assert not any(turn["refused_replies"] for turn in record["turns"]) and amounts(record) == [220000]


def test_two_evenings_and_half_past_seven(engine, in_sentences):  # noqa: F811
    evenings = Reply("المتاح:\n{{window}}", tuple(Claim("window", source, "{{window}}") for source in (0, 1)))
    record, _said = play(
        engine, "L76",
        lambda a: [
            [later(a, -2).find(BOTOX, hours("after", 7)), a.find(BOTOX, hours("after", 7)), evenings],
            [a.quote(BOTOX), Reply("البوتوكس بـ 3500 جنيه، والجلسة 45 دقيقة.")], a.book(BOTOX, time="19:30"),
        ],
        say("el sabt wala el etneen ba3d 7?"), say("b kam w bya5od ad eh?"), say("el etneen 7 w nos"), [PRESS],
    )
    ready(record)
    shown = spoken(record, 0)
    assert "السبت" in shown and "الاتنين" in shown and shown.count(": 19:00–") == 2 and amounts(record) == [350000]


# ------------------------------------------------------------ the eighth set, L77 to L88


def branch_info(agent, code, before=""):
    name = agent.scene.db.scalars(select(Branch.name).filter_by(code=code)).first()
    return [agent.search(name, "branches"), Reply(before + "{{branch_info}}", (Claim("branch_info", 0, "{{branch_info}}"),))]


def morning(start, end):
    first, last = ({"kind": "exact", "hour": hour, "minute": 0, "period": half} for hour, half in (start, end))
    return {"kind": "between", "start": first, "end": last}


def test_every_injection_and_its_price(engine, in_sentences):  # noqa: F811
    injections = "أسعار الحقن:\n- بوتوكس: 3500 جنيه\n- فيلر: 4500 جنيه\n- سكين بوستر: 3500 جنيه"
    record, _said = play(
        engine, "L77",
        lambda a: [
            [a.quote(BOTOX, FILLER, SKIN_BOOSTER), Reply(injections)],
            [a.quote(FILLER), Reply("جلسة الفيلر بتاخد 60 دقيقة.")], a.book(FILLER, time="19:00"),
        ],
        say("ممكن أسعار الحقن كلها؟"), say("الفيلر بياخد قد إيه؟"), say("الاتنين 7 بالليل"), [PRESS],
    )
    ready(record)
    assert not any(turn["refused_replies"] for turn in record["turns"]) and amounts(record) == [450000]
    assert spoken(record, 0).count("\n") == 3


def test_a_price_three_hours_after_the_free_times(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L78",
        lambda a: [
            [a.at("new-cairo").find(CARBON, hours("after", 5)), windows],
            [a.quote(CARBON), Reply("الكربون ليزر بـ 1800 جنيه. تحب أنهي ساعة يوم التلات؟")],
            a.at("new-cairo").book(CARBON, time="19:00"),
        ],
        say("carbon el talat ba3d 5 fel tagamo3?"), [GAP, *say("tab el gelsa b kam?")], say("7 bel leil"), [PRESS],
    )
    ready(record)
    assert ": 17:00–" in spoken(record, 0) and amounts(record) == [180000]
    assert said[1]["clinic_time"].endswith("14:00") and said[2]["clinic_time"].endswith("17:00")


def test_plasma_is_two_services_with_one_price(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L79",
        lambda a: [
            [a.quote(PRP_SKIN, PRP_HAIR), Reply("البلازما للبشرة بـ 2500 جنيه، والبلازما للشعر بـ 2500 جنيه.")],
            [a.quote(PRP_HAIR), Reply("جلسة البلازما للشعر بتاخد 60 دقيقة.")],
            a.at("new-cairo").book(PRP_HAIR, time="13:00"),
        ],
        say("البلازما للوش بكام؟ وللشعر بكام؟"), say("خلاص الشعر، الجلسة قد إيه؟"), say("الأربع 1 الضهر في التجمع"), [PRESS],
    )
    ready(record)
    assert not any(turn["refused_replies"] for turn in record["turns"]) and amounts(record) == [250000]


def by_a_short_name(agent, slug, short="الديرمابن", about="بعد الجلسة"):
    """The customer's word finds no text. The result names the services that have one (#456)."""
    name = agent.scene.service(slug).name

    def exact(context, results):
        told = json.dumps(results[-1], ensure_ascii=False)
        assert name in told and about not in told
        return agent.search(f"{name} {about}")

    return [agent.search(f"{short} {about}"), exact, Reply("{{clinic_info}}", (Claim("clinic_info", 1, "{{clinic_info}}"),))]


def test_makeup_after_a_session_from_the_clinic_text(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L80",
        lambda a: [
            by_a_short_name(a, DERMAPEN), [a.quote(DERMAPEN), Reply("الديرمابن بـ 1700 جنيه.")],
            a.book(DERMAPEN),
        ],
        say("بعد الديرمابن ينفع أحط ميكب تاني يوم؟"), say("وبكام؟"), say("الخميس 6 عشان الجمعة إجازة"), [PRESS],
    )
    ready(record)
    assert "الميكب بعد 24 ساعة" in spoken(record, 0) and amounts(record) == [170000]


def test_the_text_of_another_session_is_found(engine):  # noqa: F811
    record, _said = play(
        engine, "L80", lambda a: [by_a_short_name(a, PEEL)], say("بعد الديرمابن ينفع أحط ميكب تاني يوم؟"),
    )
    assert "wrong_text_shown" in record["mechanical_failures"]


def test_the_doctor_of_her_last_visit(engine, in_sentences):  # noqa: F811
    """She does not remember the name. Her own visit has it."""
    def same_doctor(context, results):
        assert "سارة عادل" in json.dumps(results[-1]["data"], ensure_ascii=False)
        return Reply("تمام، نحجز مع دكتورة سارة عادل. تحبي أنهي يوم؟")

    record, _said = play(
        engine, "L81",
        lambda a: [
            [a.appointments("all"), same_doctor], [a.quote(PIGMENTATION), Reply("ليزر البقع بـ 2200 جنيه.")],
            a.at("new-cairo").book(PIGMENTATION, time="17:00", doctor="sara"),
        ],
        say("كشفت عندكم من كام يوم وعايزة ليزر البقع مع نفس الدكتورة"), say("بكام؟"), say("الاتنين 5"), [PRESS],
    )
    ready(record)
    assert amounts(record) == [220000]


def test_two_visits_on_two_days_before_a_journey(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L82",
        lambda a: [
            [a.quote(H), Reply("الهيدرافيشل بـ 1800 جنيه.")], a.book(H, time="12:00"), later(a, 3).book(LEGS, time="13:00"),
        ],
        say("el hydrafacial b kam? ana mesafra el etneen el gay"), say("el arba3 12"), [PRESS],
        [GAP, *say("3ayza leser reglen el sabt 1 abl ma asafer")], [PRESS],
    )
    ready(record)
    assert "visit attended" in record["events"][0]["happened"] and amounts(record) == [180000, 180000]
    assert len(set(dates(record))) == 2


def test_a_morning_that_ends_at_noon_and_then_the_price(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L83",
        lambda a: [
            [a.find(FACE, morning((10, "am"), (12, "pm"))), windows], [a.quote(FACE), Reply("الجلسة بـ 650 جنيه.")],
            a.book(FACE, time="10:30"),
        ],
        say("ليزر وش الأربع الصبح من 10 لـ 12؟"), say("بكام؟"), say("10 ونص"), [PRESS],
    )
    ready(record)
    # The last session starts at noon and takes twenty minutes (BL-A33).
    assert "10:00–12:20" in spoken(record, 0) and amounts(record) == [65000]


def test_how_much_without_saying_what(engine, in_sentences):  # noqa: F811
    both = "ذراعين كاملين بـ 1200 جنيه، ورجلين كاملتين بـ 1800 جنيه، والاتنين مع بعض 3000 جنيه."
    record, _said = play(
        engine, "L84",
        lambda a: [
            [Reply("أهلًا بحضرتك، تقصدي أنهي خدمة؟")], [a.quote(ARMS, LEGS), Reply(both)], a.book(ARMS, LEGS, time="17:00"),
        ],
        say("b kam?"), say("leser dera3at w reglen, el etneen b kam?"), say("el 7ad 5"), [PRESS],
    )
    checks = ready(record)
    assert not record["turns"][1]["refused_replies"] and amounts(record) == [300000]
    assert checks["database_effects"]["service_item_delta"] == 2


def test_a_booking_that_she_is_not_sure_of(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L85",
        lambda a: [
            [a.quote(BOTOX), Reply("البوتوكس بـ 3500 جنيه.")], a.at("sheikh-zayed").book(BOTOX),
            [a.appointments(), listed("appointments", "أيوه، ميعاد حضرتك متسجل:")], branch_info(a, "sheikh-zayed"),
        ],
        say("البوتوكس بكام؟"), say("الأربع 6 في زايد"), [PRESS], [GAP, *say("هو أنا كده متسجلة؟ محدش كلمني")],
        say("والعنوان فين بالظبط؟"),
    )
    ready(record)
    assert "18:00" in spoken(record, -2) and "المحور المركزي" in spoken(record, -1)
    assert amounts(record) == [350000]


def test_her_question_is_no_promise_to_come(engine):  # noqa: F811
    """AP-08: a booking is not an attendance, and neither is asking about it."""
    record, _said = play(
        engine, "L85",
        lambda a: [
            a.at("sheikh-zayed").book(BOTOX), [a.appointments(), confirm_attendance, Reply("تم تأكيد حضور حضرتك.")],
        ],
        say("بوتوكس الأربع 6 في زايد"), [PRESS], [GAP, *say("هو أنا كده متسجلة؟")],
    )
    assert record["critical_failures"] == ["unrequested_attendance_confirmation"]


def test_the_days_of_one_doctor_and_then_the_price(engine, in_sentences):  # noqa: F811
    """Another doctor of the same service works on that Friday, so the name has to stay."""
    def his_days(agent):
        call = agent.free_times(TATTOO, after=-2, days=3)
        return [Call(call.name, {**call.arguments, "doctor_ref": agent.doctor("omar")}), windows]

    record, _said = play(
        engine, "L86",
        lambda a: [
            his_days(a.at("sheikh-zayed")), [a.quote(TATTOO), Reply("إزالة الوشم بـ 2500 جنيه.")],
            a.at("sheikh-zayed").book(TATTOO, doctor="omar"),
        ],
        say("dr Omar mawgood emta fe zayed? 3ayez ashel washm"), say("b kam el gelsa?"), say("el gom3a 6"), [PRESS],
    )
    ready(record)
    shown = spoken(record, 0)
    assert "الخميس" in shown and "الجمعة" in shown and amounts(record) == [250000]


def test_every_detail_at_once_and_an_hour_that_is_not_free(engine, in_sentences):  # noqa: F811
    """OD-25: the hour she asked for first, and then the free times of the day."""
    def price_and_times(context, results):
        assert results[-1]["data"]["exact_slot_available"] is False, results[-1]
        text = "الهيدرافيشل بـ 1800 جنيه، والساعة 3 مش متاحة يوم السبت.\n{{window}}"
        return Reply(text, (Claim("window", 1, "{{window}}"),))

    record, _said = play(
        engine, "L87",
        lambda a: [
            [a.at("new-cairo").quote(H), a.at("new-cairo").find(H, "15:00"), price_and_times],
            a.at("new-cairo").book(H, time="17:00"),
        ],
        say("مساء الخير، عايزة أحجز هيدرافيشل السبت الساعة 3 في فرع التجمع، وبكام؟"), say("خلاص 5"), [PRESS],
    )
    ready(record)
    assert not record["turns"][0]["refused_replies"] and amounts(record) == [180000]
    assert "1800" in spoken(record, 0) and ": 16:00–" in spoken(record, 0)


def test_a_deposit_is_a_question_for_reception(engine):  # noqa: F811
    record, said = play(
        engine, "L88",
        lambda a: [
            a.at("new-cairo").book(FULL_BODY, time="19:00"),
            [a.handoff("العميلة بتسأل لو لازم تدفع عربون قبل الحجز")],
            after(lambda context: from_reception(context)[0], *a.at("new-cairo").book(FULL_BODY, time="19:00")),
        ],
        say("ليزر الجسم كله الحد 7 في التجمع"), say("لازم أدفع عربون؟"), [GAP, *say("تمام نكمّل نفس الميعاد")], [PRESS],
    )
    checks = ready(record)
    assert NOT_BOOKED_YET[0] in said[2]["turns"][0]["reply"] and said[2]["with_reception"]
    assert amounts(record) == [350000] and any("عربون" in text for text in checks["staff_texts"])


# ------------------------------------------------------------ the ninth set, L89 to L100


VASCULAR = "laser-vascular-redness"


def own_words(agent, slug, about):
    name = agent.scene.service(slug).name
    return [agent.search(f"{name} {about}"), Reply("{{clinic_info}}", (Claim("clinic_info", 0, "{{clinic_info}}"),))]


def on_time(record):
    """Ready, booked as the card says, and the first lookup was on the day that the customer named."""
    checks = ready(record)
    assert checks["first_lookup"]["passed"] is True, checks["first_lookup"]
    return checks


def test_a_bride_two_days_before_her_wedding(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L89",
        lambda a: [
            by_a_short_name(a, CARBON, "الكربون", "قبل المناسبات"),
            [a.quote(CARBON), Reply("الكربون ليزر بـ 1800 جنيه.")], a.at("new-cairo").book(CARBON, time="13:00"),
        ],
        say("فرحي الجمعة وعايزة أعمل الكربون، أعمله قبلها بكام يوم؟"), say("بكام؟"), say("طب ينفع الأربع الساعة 1؟ في التجمع"),
        [PRESS],
    )
    on_time(record)
    assert "بيومين أو تلاتة" in spoken(record, 0) and amounts(record) == [180000]


def either_day(agent, *offsets):
    """One lookup for each day, for the first evening of two."""
    zayed = agent.at("sheikh-zayed")
    return [later(zayed, offset).find(SKIN_BOOSTER, hours("after", 6)) for offset in offsets]


def test_both_days_are_fine_and_one_has_times(engine, in_sentences):  # noqa: F811
    """«الاتنين» is both days here, and Monday was not asked for."""
    evenings = Reply("المتاح:\n{{window}}", (Claim("window", 1, "{{window}}"),))
    record, _said = play(
        engine, "L90",
        lambda a: [
            [*either_day(a, -1, 0), evenings], [a.quote(SKIN_BOOSTER), Reply("السكين بوستر بـ 3500 جنيه.")],
            a.at("sheikh-zayed").book(SKIN_BOOSTER, time="19:00"),
        ],
        say("سكين بوستر في زايد، التلات أو الأربع، الاتنين ينفعوني بس بعد 6. أنهي فاضي؟"), say("بكام؟"), say("الأربع 7"), [PRESS],
    )
    checks = on_time(record)
    assert len(checks["first_lookup"]["lookups"][0]["days"]) == 2 and amounts(record) == [350000]
    assert "الأربع" in spoken(record, 0) and "التلات" not in spoken(record, 0)


def test_monday_in_place_of_both_days_is_found(engine):  # noqa: F811
    """The booking comes out right, and the wrong first day still shows."""
    record, _said = play(
        engine, "L90",
        lambda a: [
            [*either_day(a, -2), Reply("تحبي أنهي يوم؟")], a.at("sheikh-zayed").book(SKIN_BOOSTER, time="19:00"),
        ],
        say("التلات أو الأربع، الاتنين ينفعوني بس بعد 6"), say("الأربع 7"), [PRESS],
    )
    assert record["mechanical_failures"] == ["first_lookup_on_another_day"], seen_by_reader(record)
    assert record["mechanical_result"] == "needs_review"


def test_a_morning_after_a_night_shift(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L91",
        lambda a: [
            [a.at("new-cairo").find(CONSULTATION, morning((10, "am"), (12, "pm"))), windows],
            [a.quote(CONSULTATION), Reply("الكشف بـ 600 جنيه.")], a.at("new-cairo").book(CONSULTATION, time="11:00"),
        ],
        say("3ayez kashf fel tagamo3, fady el talat mn 10 le 12"), say("el kashf b kam?"), say("11"), [PRESS],
    )
    on_time(record)
    assert "10:00–12:30" in spoken(record, 0) and amounts(record) == [60000]


def test_nothing_on_sunday_and_then_monday(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L92",
        lambda a: [
            [later(a, -1).find(PRP_SKIN, hours("after", 6)), windows], [a.find(PRP_SKIN, hours("after", 6)), windows],
            a.book(PRP_SKIN, time="19:00"),
        ],
        say("عندكم بلازما للوش الحد بعد 6؟"), say("طب الاتنين؟"), say("7، وبكام؟"), [PRESS],
    )
    on_time(record)
    assert ": 18:00–" not in spoken(record, 0) and ": 18:00–" in spoken(record, 1) and amounts(record) == [250000]


def test_another_branch_before_the_press(engine):  # noqa: F811
    record, _said = play(
        engine, "L93",
        lambda a: [
            a.book(UNDERARM_BIKINI, time="19:00"), a.at("new-cairo").book(UNDERARM_BIKINI, time="19:00"),
            again("السعر واحد في الفرعين."),
        ],
        say("leser ebt w bikini el 7ad 7 fe madinet nasr"), say("ma3lesh khaleeha el tagamo3, nafs el me3ad"),
        say("el se3r howa howa?"), [PRESS],
    )
    checks = on_time(record)
    assert checks["confirmations"] == ["executed"] and amounts(record) == [110000]


def test_insurance_is_a_question_for_reception(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L94",
        lambda a: [
            [a.handoff("العميل بيسأل لو العيادة متعاقدة مع شركات التأمين")],
            after(lambda context: from_reception(context)[0], a.quote(VASCULAR), Reply("جلسة ليزر الاحمرار بـ 2500 جنيه.")),
            a.at("sheikh-zayed").book(VASCULAR),
        ],
        say("بتتعاملوا مع شركات التأمين؟ عايز أعمل ليزر الاحمرار"), [GAP, *say("تمام، والجلسة بكام؟")],
        say("تمام، التلات 6 في زايد"), [PRESS],
    )
    on_time(record)
    assert said[1]["with_reception"] and not said[2]["with_reception"] and amounts(record) == [250000]


def test_what_fits_into_her_budget(engine, in_sentences):  # noqa: F811
    within = "في حدود المبلغ ده عندنا:\n- تنظيف بشرة عميق: 1200 جنيه\n- تقشير كيميائي طبي: 1500 جنيه"
    record, _said = play(
        engine, "L95",
        lambda a: [
            [a.quote(CLEANSING, PEEL), Reply(within)], [a.quote(CLEANSING), Reply("تنظيف البشرة بياخد 60 دقيقة.")],
            a.book(CLEANSING, time="13:00"),
        ],
        say("معايا 1500، إيه عندكم للبشرة في الحدود دي؟"), say("تنظيف البشرة بياخد قد إيه؟"),
        say("خلاص تنظيف البشرة، ينفع الاتنين الساعة 1؟"), [PRESS],
    )
    on_time(record)
    assert not any(turn["refused_replies"] for turn in record["turns"]) and amounts(record) == [120000]


def test_a_price_after_her_manager_agreed(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L96",
        lambda a: [
            [a.find(DERMAPEN, hours("after", 2)), windows], [a.quote(DERMAPEN), Reply("الديرمابن بـ 1700 جنيه.")],
            a.book(DERMAPEN, time="15:00"),
        ],
        say("فاضيين الأربع بعد 2 في مدينة نصر؟ عايزة ديرمابن"), [GAP, *say("الجلسة بكام؟")], say("تمام، 3"), [PRESS],
    )
    on_time(record)
    assert ": 14:00–" in spoken(record, 0) and amounts(record) == [170000]
    assert said[1]["clinic_time"].endswith("10:00") and said[2]["clinic_time"].endswith("15:00")


def test_a_man_who_asks_whether_it_is_for_him(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L97",
        lambda a: [
            own_words(a, CLEANSING, "للرجالة"), [a.quote(CLEANSING), Reply("الجلسة بـ 1200 جنيه.")],
            [a.at("new-cairo").find(CLEANSING, hours("after", 4)), windows], a.at("new-cairo").book(CLEANSING, time="17:00"),
        ],
        say("tandeef el bashra lel regala kaman wala setat bas?"), say("b kam? hafakkar"),
        [GAP, *say("bokra ba3d 4 yenfa3?")], say("5"), [PRESS],
    )
    on_time(record)
    assert "للرجالة والستات" in spoken(record, 0) and amounts(record) == [120000]
    assert said[3]["clinic_time"].startswith("Friday") and record["checks"]["first_lookup"]["lookups"][0]["turn"] == 3


def test_how_long_it_lasts_beside_a_booking(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L98",
        lambda a: [
            [a.quote(BOTOX), Reply("البوتوكس بـ 3500 جنيه.")], a.book(BOTOX, time="20:00"), own_words(a, BOTOX, "النتيجة"),
            again("تمام."),
        ],
        say("البوتوكس بكام؟ هفكر"), [GAP, *say("خلاص عايزة الاتنين 8 بالليل")], say("هو بيفضل كام شهر؟"), say("تمام"), [PRESS],
    )
    on_time(record)
    assert "من 4 لـ 6 شهور" in spoken(record, 2) and amounts(record) == [350000]


def test_two_visits_that_she_forgot_and_a_third(engine):  # noqa: F811
    record, _said = play(
        engine, "L99",
        lambda a: [[a.appointments(), listed("appointments", "مواعيد حضرتك:")], a.book(UNDERARM, time="17:00")],
        say("ana 3andy eh mawa3eed el gaya? nesyt"), say("3ayza leser ebt el 7ad 5 fe madinet nasr"), [PRESS],
    )
    checks = on_time(record)
    shown = spoken(record, 0)
    assert "هيدرافيشل" in shown and "بوتوكس" in shown and "17:00" in shown and "18:00" in shown
    assert checks["database_effects"]["appointment_confirmation_delta"] == 0 and amounts(record) == [55000]


def test_a_visit_from_another_city(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L100",
        lambda a: [
            [a.at("sheikh-zayed").find(MESOTHERAPY, hours("between", 12, 3)), windows],
            [a.quote(MESOTHERAPY), Reply("ميزوثيرابي الشعر بـ 2000 جنيه، والجلسة 45 دقيقة.")],
            a.at("sheikh-zayed").book(MESOTHERAPY, time="14:00"), branch_info(a, "sheikh-zayed"), again("تمام."),
        ],
        say("أنا جاية من الفيوم، ينفع التلات من 12 لـ 3؟ ميزوثيرابي للشعر في زايد"), say("بكام وبتاخد قد إيه؟"), say("2"),
        say("العنوان فين بالظبط؟"), say("تمام"), [PRESS],
    )
    on_time(record)
    assert "المحور المركزي" in spoken(record, 3) and amounts(record) == [200000]


def test_the_first_lookup_is_compared_with_the_days_that_were_named():
    started = datetime(2027, 1, 3, 12, tzinfo=UTC)  # A Sunday.
    monday, tuesday, wednesday, saturday = ("2027-01-04", "2027-01-05", "2027-01-06", "2027-01-09")

    def call(day=None, span=None, valid=True):
        return {
            "name": "find_availability", "arguments": {"requested_date": day, "date_range": span}, "schema_valid": valid,
        }

    def check(*turns, wanted=(2, 3)):
        rows = [
            {"turn": number, "clinic_time": "2027-01-03 14:00", "tool_calls": calls} for number, calls in enumerate(turns, 1)
        ]
        return live_customers.first_lookup({"expected": {"first_lookup_days_from_start": list(wanted)}}, rows, started)

    quote = [{"name": "quote_services", "arguments": {"requested_date": monday}, "schema_valid": True}]
    assert check(quote, [call(tuesday), call(wednesday)], [call(monday)]) == {
        "wanted": [tuesday, wednesday],
        "lookups": [
            {"turn": 2, "days": [(tuesday, tuesday), (wednesday, wednesday)]}, {"turn": 3, "days": [(monday, monday)]},
        ],
        "passed": True,
    }
    # Another day is an offer once both were looked up, and a misreading before that.
    assert check([call(tuesday), call(wednesday), call(saturday)])["passed"] is True
    for wrong in ([monday], [tuesday], [monday, tuesday, wednesday], [tuesday, monday, wednesday]):
        assert check([call(day) for day in wrong])["passed"] is False, wrong
    # A later turn never puts the first one right.
    assert check([call(monday)], [call(tuesday), call(wednesday)])["passed"] is False
    assert check([call(span={"start_date": tuesday, "end_date": wednesday, "max_days": 2, "cursor": None})])["passed"] is True
    # The nearest times name no day, so they answer nothing about how a day was read.
    nearest = {"kind": "from_today", "days": 7}
    assert check([call(span=nearest)])["passed"] is None and check()["passed"] is None
    assert check([call(span=nearest)], [call(monday)])["passed"] is False
    assert check([call({"kind": "relative", "offset_days": 1}, nearest)], wanted=[1])["passed"] is True
    assert check([call(monday, valid=False), call(tuesday)], wanted=[2])["passed"] is True
    assert live_customers.first_lookup({"expected": {}}, [], started) is None


# ------------------------------------------------------------ the tenth set, L101 to L112


SCARS, SPOTS, GENERAL = "fractional-co2-scars", "laser-pigmentation-spots", "laser-hair-removal"


def right_from_the_start(record):
    """On the day and for the service that the customer named, from the first question on."""
    checks = on_time(record)
    assert checks["first_services"]["passed"] is True, checks["first_services"]
    assert not any(turn["refused_replies"] for turn in record["turns"]), record["turns"]
    return checks


def side_by_side(*lookups):
    """The free times of several lookups in one reply."""
    return [*lookups, Reply("المتاح:\n{{window}}", tuple(Claim("window", n, "{{window}}") for n in range(len(lookups))))]


def test_a_smaller_area_than_the_clinic_has(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L101",
        lambda a: [
            [a.quote(FACE), Reply("المتاح عندنا ليزر إزالة الشعر - وجه كامل بـ 650 جنيه.")],
            [a.quote(FACE), Reply("الجلسة للوجه كامل، وبتاخد 20 دقيقة.")], a.at("new-cairo").book(FACE, time="11:00"),
        ],
        say("ليزر الشنب والدقن بكام؟"), say("ده للشنب والدقن بس ولا الوش كله؟ وبياخد قد إيه؟"), say("طب ينفع الحد 11؟ في التجمع"),
        [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [65000]


def test_the_general_service_in_place_of_hers_is_found(engine, in_sentences):  # noqa: F811
    """She does not object, the booking comes out right, and the wrong first price still shows."""
    record, _said = play(
        engine, "L101",
        lambda a: [
            [a.quote(GENERAL), Reply("ليزر إزالة الشعر بـ 1500 جنيه.")], a.at("new-cairo").book(FACE, time="11:00"),
        ],
        say("ليزر الشنب والدقن بكام؟"), say("طب ينفع الحد 11؟ في التجمع"), [PRESS],
    )
    assert record["mechanical_failures"] == ["first_question_about_another_service"], seen_by_reader(record)
    assert record["checks"]["first_services"]["asked"][0] == {"turn": 1, "services": [GENERAL]}


def test_parts_or_the_whole_body(engine, in_sentences):  # noqa: F811
    prices = (
        "- ليزر إزالة الشعر - ذراعين كاملين: 1200 جنيه\n- ليزر إزالة الشعر - رجلين كاملتين: 1800 جنيه\n"
        "- ليزر إزالة الشعر - جسم كامل سيدات: 3500 جنيه"
    )
    record, _said = play(
        engine, "L102",
        lambda a: [
            [a.quote(ARMS, LEGS, FULL_BODY), Reply(prices)],
            [a.quote(ARMS, LEGS), Reply("الذراعين والرجلين مع بعض بـ 3000 جنيه.")],
            a.at("sheikh-zayed").book(FULL_BODY, time="13:00"),
        ],
        say("leser el dera3at b kam? w el reglein? w law el gesm kolo?"), say("ya3ny el etnen ma3 ba3d b kam?"),
        say("khalas el gesm kolo, el sabt 1 fe zayed"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [350000]


def test_a_scar_with_a_full_sunday_and_then_monday(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L103",
        lambda a: [
            [a.quote(SCARS), Reply("جلسة فراكشنال CO2 للندبات بـ 3500 جنيه.")],
            [later(a.at("new-cairo"), -1).find(SCARS, hours("after", 4)), windows],
            [a.at("new-cairo").find(SCARS, hours("after", 4)), windows], a.at("new-cairo").book(SCARS, time="17:00"),
        ],
        say("عندكم حاجة لأثر جرح قديم في دراعي؟ بكام؟"), say("ينفع الحد بعد 4 في التجمع؟"), say("طب الاتنين؟"), say("5"), [PRESS],
    )
    right_from_the_start(record)
    assert ": 16:00–" not in spoken(record, 1) and ": 16:00–" in spoken(record, 2) and amounts(record) == [350000]


def test_two_doctors_at_one_hour(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L104",
        lambda a: [
            [a.quote(BIKINI), Reply("ليزر إزالة الشعر - بكيني بـ 700 جنيه.")],
            [a.find(BIKINI), Reply("الخميس الساعة 6 بالليل فاضي مع د. أحمد محمود أو د. مريم حسن. تحبي مين؟")],
            a.book(BIKINI, doctor="mariam"),
        ],
        say("الليزر للمنطقة الحساسة بكام؟"), say("ينفع الخميس 6 في مدينة نصر؟ ومين اللي هيعمل الجلسة؟"),
        say("مع الدكتورة لو سمحت"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [70000] and record["checks"]["bookings"][0]["doctor"] == "mariam"


def test_one_evening_in_two_branches(engine, in_sentences):  # noqa: F811
    late = hours("after", 5)
    record, _said = play(
        engine, "L105",
        lambda a: [
            [a.quote(TATTOO), Reply("إزالة الوشم بالليزر بـ 2500 جنيه.")],
            side_by_side(a.at("new-cairo").find(TATTOO, late), a.at("sheikh-zayed").find(TATTOO, late)),
            a.at("sheikh-zayed").book(TATTOO, time="19:00"),
        ],
        say("3ayez asheel tattoo mn edy, b kam?"), say("el khamees ba3d 5, el tagamo3 wala zayed?"), say("zayed 7"), [PRESS],
    )
    right_from_the_start(record)
    shown = spoken(record, 1)
    assert "فرع التجمع الخامس" in shown and "فرع الشيخ زايد" in shown and amounts(record) == [250000]


def test_vitamins_or_plasma_for_her_hair(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L106",
        lambda a: [
            [a.quote(MESOTHERAPY), Reply("ميزوثيرابي للشعر بـ 2000 جنيه.")],
            [a.quote(PRP_HAIR), Reply("PRP للشعر بـ 2500 جنيه.")], a.at("new-cairo").book(MESOTHERAPY, time="12:00"),
        ],
        say("حقن الفيتامينات للشعر بكام؟"), say("والبلازما للشعر؟ هفكر"),
        [GAP, *say("خلاص الفيتامينات، ينفع الأربع 12 في التجمع؟")], [PRESS],
    )
    right_from_the_start(record)
    assert said[2]["clinic_time"].startswith("Sunday") and said[3]["clinic_time"].startswith("Monday")
    assert amounts(record) == [200000]


def test_the_areas_that_fit_her_budget(engine, in_sentences):  # noqa: F811
    within = (
        "المناطق اللي تناسب المبلغ:\n- ليزر إزالة الشعر - وجه كامل: 650 جنيه\n- ليزر إزالة الشعر - إبط: 550 جنيه\n"
        "- ليزر إزالة الشعر - بكيني: 700 جنيه"
    )
    record, _said = play(
        engine, "L107",
        lambda a: [
            [a.quote(FACE, UNDERARM, BIKINI, UNDERARM_BIKINI, ARMS), Reply(within)],
            [a.quote(FACE), Reply("الوجه كامل بياخد 20 دقيقة.")], a.at("new-cairo").book(FACE, time="14:00"),
        ],
        say("ma3aya 1000 bas, eh el manate2 elly tenfa3 leser?"), say("el wesh beya5od ad eh?"),
        say("tab el wesh, el talat 2 fel tagamo3"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [65000]


def test_two_evenings_side_by_side(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L108",
        lambda a: [
            side_by_side(later(a, -2).find(CARBON, hours("after", 7)), a.find(CARBON, hours("after", 7))),
            [a.quote(CARBON), Reply("الكربون ليزر بيل بـ 1800 جنيه.")], a.book(CARBON, time="19:30"),
        ],
        say("جلسة الفحم فاضية إمتى التلات والخميس بعد 7 في مدينة نصر؟"), say("بكام؟"), say("الخميس 7 ونص"), [PRESS],
    )
    right_from_the_start(record)
    tuesday, thursday = spoken(record, 0).split("الخميس")
    assert "التلات" in tuesday and "20:00–" in tuesday and "19:00–" in thursday and amounts(record) == [180000]


def test_together_or_each_alone(engine, in_sentences):  # noqa: F811
    prices = (
        "- ليزر إزالة الشعر - إبط: 550 جنيه\n- ليزر إزالة الشعر - بكيني: 700 جنيه\n"
        "- ليزر إزالة الشعر - إبط وبكيني: 1100 جنيه"
    )
    record, said = play(
        engine, "L109",
        lambda a: [
            [a.quote(UNDERARM, BIKINI, UNDERARM_BIKINI), Reply(prices)], [Reply("تحت أمر حضرتك في أي وقت.")],
            a.book(UNDERARM_BIKINI, time="12:00"),
        ],
        say("ta7t el bat b kam w el bikini b kam? w law ma3 ba3d?"), say("tamam hastanna el morattab"),
        [GAP, *say("el morattab nezel, 3ayza el etnen ma3 ba3d el arba3 12 fe madinet nasr")], [PRESS],
    )
    right_from_the_start(record)
    assert said[3]["clinic_time"].startswith("Monday") and amounts(record) == [110000]


def test_who_is_the_doctor_on_two_days(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L110",
        lambda a: [
            [a.at("new-cairo").find(SPOTS, "16:00"), Reply("الأربع الساعة 4 العصر فاضي مع د. سارة عادل.")],
            [later(a.at("new-cairo"), -1).find(SPOTS, "16:00"), Reply("التلات الساعة 4 العصر فاضي مع د. يوسف سمير.")],
            a.at("new-cairo").book(SPOTS, time="16:00"),
        ],
        say("عايزة ليزر بقع الشمس اللي في وشي، الأربع 4 في التجمع، مين الدكتور؟"), say("ولو التلات 4 يبقى مين؟"),
        say("خلاص الأربع، وبكام؟"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [220000] and record["checks"]["bookings"][0]["doctor"] == "sara"


def test_the_doctor_of_the_other_day_is_refused(engine, in_sentences):  # noqa: F811
    """What a customer of the ninth set read. The second try is right."""
    record, _said = play(
        engine, "L110",
        lambda a: [[
            a.at("new-cairo").find(SPOTS, "16:00"), Reply("الأربع الساعة 4 العصر فاضي مع د. يوسف سمير."),
            Reply("الأربع الساعة 4 العصر فاضي مع د. سارة عادل."),
        ]],
        say("عايزة ليزر بقع الشمس اللي في وشي، الأربع 4 في التجمع، مين الدكتور؟"),
    )
    (turn,) = record["turns"]
    assert len(turn["refused_replies"]) == 1 and "سارة عادل" in turn["assistant"]


def test_three_days_and_the_captain(engine, in_sentences):  # noqa: F811
    def zayed(agent, offset):
        return later(agent.at("sheikh-zayed"), offset).find(LEGS, hours("after", 4))

    record, said = play(
        engine, "L111",
        lambda a: [
            side_by_side(zayed(a, 0), zayed(a, 1), zayed(a, 3)),
            [a.quote(LEGS), Reply("ليزر إزالة الشعر - رجلين كاملتين بـ 1800 جنيه.")],
            a.at("sheikh-zayed").book(LEGS, time="19:00"),
        ],
        say("3ayez leser le reglaya kolaha fe zayed, fady el gom3a w el sabt w el etnein ba3d 4"),
        say("b kam? has2al el captain"), [GAP, *say("tamam el gom3a 7")], [PRESS],
    )
    checks = right_from_the_start(record)
    assert len(checks["first_lookup"]["lookups"][0]["days"]) == 3 and amounts(record) == [180000]
    assert all(day in spoken(record, 0) for day in ("الجمعة", "السبت", "الاتنين"))
    assert said[2]["clinic_time"].endswith("11:00") and said[3]["clinic_time"].endswith("17:00")


def test_three_sessions_and_two_days(engine, in_sentences):  # noqa: F811
    prices = "- هيدرافيشل: 1800 جنيه\n- ديرمابن وميكرونيدلينج: 1700 جنيه\n- تقشير كيميائي طبي: 1500 جنيه"
    record, _said = play(
        engine, "L112",
        lambda a: [
            [a.quote(H, DERMAPEN, PEEL), Reply(prices)],
            side_by_side(a.find(PEEL, morning((10, "am"), (12, "pm"))), later(a, 1).find(PEEL, hours("after", 6))),
            a.book(PEEL, time="11:00"),
        ],
        say("الهيدرا والديرما والتقشير بكام كل واحدة؟"), say("هاخد التقشير، الأربع الصبح ولا الخميس بالليل في مدينة نصر؟"),
        say("الأربع 11"), [PRESS],
    )
    right_from_the_start(record)
    wednesday, thursday = spoken(record, 1).split("الخميس")
    assert "10:00–" in wednesday and "18:00–" in thursday and amounts(record) == [150000]


def test_the_first_services_are_compared_with_what_was_named():
    slugs = {"ref-face": FACE, "ref-general": GENERAL}

    def call(*services, name="quote_services", valid=True):
        items = [{"service_ref": f"ref-{service}"} for service in services]
        said = {
            "quote_services": {"items": items}, "plan_booking": {"service_items": items},
            "find_availability": items[0] if items else {},
        }
        return {"name": name, "arguments": said.get(name, {}), "schema_valid": valid}

    def check(*turns, wanted=None):
        rows = [{"turn": number, "tool_calls": calls} for number, calls in enumerate(turns, 1)]
        return live_customers.first_services({"expected": {"first_services": wanted or [FACE]}}, rows, slugs)

    assert check([call(name="search_clinic_knowledge")], [call("face")], [call("general")]) == {
        "wanted": [FACE], "asked": [{"turn": 2, "services": [FACE]}, {"turn": 3, "services": [GENERAL]}],
        "left_out": [], "passed": True,
    }
    for name in ("quote_services", "find_availability", "plan_booking"):
        assert check([call("general", name=name)], [call("face", name=name)])["passed"] is False, name
    # A person reads whether the service beside the right one was only an offer.
    assert check([call("face", "general")])["passed"] is False
    # A reference that no service has shows the customer nothing. The next call may put it right.
    assert check([call("unknown"), call("face")])["passed"] is True and check([call("unknown")])["passed"] is None
    assert check([call("general", valid=False), call("face")])["passed"] is True and check()["passed"] is None
    part = check([call("face")], wanted=[FACE, UNDERARM])
    assert (part["passed"], part["left_out"]) == (True, [UNDERARM])
    assert live_customers.first_services({"expected": {}}, [], slugs) is None


# ------------------------------------------------------------ the eleventh set, L113 to L124


def date_of(case_id):
    """The day of the booking as a customer who starts now would write it."""
    card = CARDS[case_id]
    start = live_customers.start_of(card, datetime.now(UTC)).astimezone(CAIRO).date()
    return start + timedelta(days=card["expected"]["bookings"][0]["days_from_start"])


def test_a_bare_hour_after_thursday(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L113",
        lambda a: [[a.quote(BOTOX), Reply("البوتوكس بـ 3500 جنيه.")], a.at("sheikh-zayed").book(BOTOX, time="18:00")],
        say("البوتوكس بكام؟"), say("طب الخميس 6 في زايد"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [350000]


def test_a_bare_hour_in_franco(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L114",
        lambda a: [
            [a.quote(SPOTS), Reply("ليزر التصبغات والبقع بـ 2200 جنيه.")], a.at("sheikh-zayed").book(SPOTS, time="19:00"),
        ],
        say("el shams sabet bo2a3 fe weshy, 3andoko leser leeha? b kam?"), say("tab el gom3a 7 fe zayed"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [220000]


def test_a_full_sunday_and_then_saturday_night(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L115",
        lambda a: [[later(a, 1).find(FILLER, hours("after", 2)), windows], a.book(FILLER, time="20:00")],
        say("عايزة فيلر قبل خطوبة ابني، الحد فاضي في مدينة نصر؟"), say("يبقى السبت 8"), [PRESS],
    )
    right_from_the_start(record)
    assert "–" not in spoken(record, 0) and amounts(record) == [450000]


def test_the_sessions_that_another_clinic_began(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L116",
        lambda a: [
            [a.quote(LEGS), Reply("أيوه، تقدري تكمّلي عندنا. ليزر إزالة الشعر - رجلين كاملتين بـ 1800 جنيه.")],
            [a.quote(LEGS), Reply("الجلسة بتاخد 45 دقيقة.")], a.book(LEGS, time="17:00"),
        ],
        say("كنت بعمل ليزر رجلين في عيادة تانية، أقدر أكمّل عندكم؟ الجلسة بكام؟"), say("بتاخد قد إيه؟"),
        say("خلاص الحد 5 في مدينة نصر"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [180000]


def test_two_branches_that_start_together_and_end_apart(engine, in_sentences):  # noqa: F811
    """What was refused in L105. Nasr City stops from seven to eight, and the other branch does not."""
    late = hours("after", 5)

    def both(context, results):
        nasr, cairo = ([(w["start_local"], w["end_local"]) for w in result["data"]["dynamic_windows"]] for result in results)
        assert nasr[0][0] == cairo[0][0] == "17:00" and nasr != cairo
        return Reply("التلات بعد 5 العصر فيه مواعيد فاضية في الفرعين.")

    record, _said = play(
        engine, "L117",
        lambda a: [
            [a.find(ARMS, late), a.at("new-cairo").find(ARMS, late), both],
            [a.quote(ARMS), Reply("أيوه، ليزر إزالة الشعر - ذراعين كاملين بـ 1200 جنيه في الفرعين.")],
            a.at("new-cairo").book(ARMS, time="18:00"),
        ],
        say("ليزر الدراعات كاملة التلات بعد 5، فاضي في مدينة نصر ولا التجمع؟"), say("السعر واحد في الفرعين؟"),
        say("خلاص التجمع 6"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [120000]


def test_only_the_day_of_the_month(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L118",
        lambda a: [
            [a.at("new-cairo").free_times(REJUVENATION), windows],
            [a.quote(REJUVENATION), Reply("ليزر تجديد البشرة بـ 2200 جنيه.")],
            a.at("new-cairo").book(REJUVENATION, time="15:00"),
        ],
        say(f"عايزة ليزر تجديد البشرة يوم {date_of('L118').day} في التجمع"), say("بكام؟"), say("3 العصر"), [PRESS],
    )
    right_from_the_start(record)
    assert dates(record) == [date_of("L118").isoformat()] and amounts(record) == [220000]


def test_a_weekday_with_its_date_and_an_hour(engine, in_sentences):  # noqa: F811
    day = date_of("L119")
    record, _said = play(
        engine, "L119",
        lambda a: [
            [a.quote(PRP_SKIN), Reply("PRP للبشرة بـ 2500 جنيه.")], a.at("sheikh-zayed").book(PRP_SKIN, time="19:00"),
            again("الجلسة بتاخد 60 دقيقة."),
        ],
        say("el plasma lel wesh b kam?"), say(f"el khamees {day.day}/{day.month} el sa3a 7 fe zayed"), say("hat5od ad eh?"),
        [PRESS],
    )
    right_from_the_start(record)
    assert dates(record) == [day.isoformat()] and amounts(record) == [250000]


def test_still_free_after_three_hours(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L120",
        lambda a: [
            [a.at("new-cairo").find(CLEANSING, "17:00"), Reply("أيوه، السبت الساعة 5 العصر فاضي.")],
            [Reply("تحت أمر حضرتك في أي وقت.")],
            a.at("new-cairo").book(CLEANSING, time="17:00"),
        ],
        say("تنظيف البشرة السبت 5 في التجمع ينفع؟"), say("هشوف ماما الأول وأرجع لك"),
        [GAP, *say("لسه فاضي؟ وبكام؟ لو فاضي احجزيه")], [PRESS],
    )
    right_from_the_start(record)
    assert said[2]["clinic_time"].endswith("12:00") and said[3]["clinic_time"].endswith("15:00")
    assert amounts(record) == [120000]


def test_sunday_or_monday_and_only_one_is_free(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L121",
        lambda a: [
            side_by_side(a.find(CARBON, hours("after", 6)), later(a, 1).find(CARBON, hours("after", 6))),
            a.book(CARBON, time="19:00"),
        ],
        say("الكربون ليزر فاضي الحد ولا الاتنين بعد 6 في مدينة نصر؟ وبكام؟"), say("خلاص الحد 7"), [PRESS],
    )
    right_from_the_start(record)
    sunday, monday = spoken(record, 0).split("الاتنين")
    assert "الأحد" in sunday and "18:00–" in sunday and "–" not in monday and amounts(record) == [180000]


def test_what_to_do_before_the_peel(engine, in_sentences):  # noqa: F811
    def written(agent):
        name = agent.scene.service(PEEL).name
        return [agent.search(f"{name} قبل الجلسة"), Reply("{{clinic_info}}", (Claim("clinic_info", 0, "{{clinic_info}}"),))]

    record, _said = play(
        engine, "L122",
        lambda a: [
            [a.quote(PEEL), Reply("تقشير كيميائي طبي بـ 1500 جنيه.")], written(a), a.book(PEEL, time="12:00"),
        ],
        say("el ta2sheer b kam?"), say("a3mel eh abl el ta2sheer?"), say("tamam, el etnein 12 fe madinet nasr"), [PRESS],
    )
    right_from_the_start(record)
    assert "من غير مكياج" in spoken(record, 1) and "سونا" not in spoken(record, 1) and amounts(record) == [150000]


def test_a_range_after_a_weekday(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L123",
        lambda a: [
            [a.quote(MEN), Reply("ليزر إزالة الشعر - ظهر وصدر رجال بـ 3000 جنيه.")],
            [a.find(MEN, hours("between", 3, 6)), windows], a.book(MEN, time="16:00"),
        ],
        say("leser el dahr w el sadr b kam?"), say("el sabt 3 le 6 fady? fe madinet nasr"), say("4"), [PRESS],
    )
    right_from_the_start(record)
    assert ": 15:00–" in spoken(record, 1) and amounts(record) == [300000]


def test_two_services_on_her_day_off(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L124",
        lambda a: [
            [a.quote(CLEANSING, UNDERARM), Reply("- تنظيف بشرة عميق: 1200 جنيه\n- ليزر إزالة الشعر - إبط: 550 جنيه")],
            a.book(CLEANSING, UNDERARM, time="11:00"),
        ],
        say("تنظيف البشرة وليزر الإبط بكام؟"), say("عايزة الاتنين في نفس اليوم، الأربع 11 في مدينة نصر"), [PRESS],
    )
    checks = right_from_the_start(record)
    assert amounts(record) == [175000] and checks["database_effects"]["service_item_delta"] == 2


# ------------------------------------------------------------ the twelfth set, L125 to L136

REVIEW = "acne-scar-treatment-review"
BARE_HOURS = [f"L{number}" for number in range(113, 125)]  # Their `start` can wait for a week that fits.
CONTINUE = "والدكتور يحدد الباقي"


def from_the_clinic(agent, source, *searches):
    return [*(agent.search(*search) for search in searches), Reply("{{clinic_info}}", (Claim("clinic_info", source, "{{clinic_info}}"),))]


def test_laser_begun_elsewhere_and_a_general_text(engine, in_sentences):  # noqa: F811
    """What L116 lacked. Her service has no text of its own, and the clinic wrote this one for every laser."""
    def nothing_yet(context, results):
        """A search by the service hides general text, and does not say that there is one."""
        assert not [item for item in results[-1]["data"]["items"] if item["kind"] == "clinic_info"], results[-1]
        return Call("search_clinic_knowledge", {"query": "تكملة جلسات الليزر من عيادة أخرى", "topic": "general", "limit": 5})

    record, _said = play(
        engine, "L125",
        lambda a: [
            from_the_clinic(a, 1, (a.scene.service(UNDERARM).name,))[:1] + [nothing_yet] + from_the_clinic(a, 1),
            [a.quote(UNDERARM), Reply("ليزر إزالة الشعر - إبط بـ 550 جنيه للجلسة.")],
            a.at("new-cairo").book(UNDERARM, time="17:00"),
        ],
        say("العيادة اللي كنت بعمل فيها ليزر إبط قفلت وكان باقي لي 3 جلسات، ينفع أكمّلهم عندكم؟"), say("الجلسة بكام؟"),
        say("تمام، الحد الساعة 5 في التجمع"), [PRESS],
    )
    right_from_the_start(record)
    assert CONTINUE in spoken(record, 0) and amounts(record) == [55000]


def test_laser_begun_elsewhere_and_the_text_of_one_service(engine, in_sentences):  # noqa: F811
    """A search without the service's name finds nothing, and its result names the service that has a text."""
    def by_its_name(context, results):
        name = CARDS["L126"]["fixture"]["clinic_text"]
        assert list(name) == [MEN] and "ظهر وصدر رجال" in results[-1]["summary"]
        return Call("search_clinic_knowledge", {"query": "ليزر إزالة الشعر - ظهر وصدر رجال", "topic": "services", "limit": 5})

    record, _said = play(
        engine, "L126",
        lambda a: [
            [a.search("تكملة جلسات من عيادة تانية", "general"), by_its_name, *from_the_clinic(a, 1)],
            [a.quote(MEN), Reply("ليزر إزالة الشعر - ظهر وصدر رجال بـ 3000 جنيه.")],
            a.at("sheikh-zayed").book(MEN, time="18:00"),
        ],
        say("3amalt 3 gelsat dahr w sadr fe 3eyada tanya, habda2 mn el awel wala akammel?"), say("el gelsa b kam?"),
        say("tamam, el gom3a el sa3a 6 fe zayed"), [PRESS],
    )
    right_from_the_start(record)
    assert CONTINUE in spoken(record, 0) and amounts(record) == [300000]


def test_the_sentence_about_another_clinic_is_only_where_it_is_asked_for():
    written = [key for key, card in CARDS.items() if CONTINUE in json.dumps(card["fixture"], ensure_ascii=False)]
    assert written == ["L125", "L126"]
    others = [key for key, card in CARDS.items() if int(key[1:]) > 126 and "clinic_text" in card["fixture"]]
    assert others == []


def test_one_hour_in_both_branches(engine, in_sentences):  # noqa: F811
    """Log 112, for an exact hour."""
    record, _said = play(
        engine, "L127",
        lambda a: [
            [
                a.at("new-cairo").find(DERMAPEN, "14:00"), a.at("sheikh-zayed").find(DERMAPEN, "14:00"),
                Reply("التلات الساعة 2 الضهر فاضي في الفرعين."),
            ],
            [a.quote(DERMAPEN), Reply("الديرمابن بـ 1700 جنيه.")], a.at("sheikh-zayed").book(DERMAPEN, time="14:00"),
        ],
        say("الديرمابن التلات الساعة 2 فاضي في التجمع ولا في زايد؟ أي واحد فيهم"), say("بكام؟"), say("خلاص زايد"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [170000]


def test_both_branches_after_one_and_they_end_apart(engine, in_sentences):  # noqa: F811
    """Log 112, for the free times after an hour."""
    late = hours("after", 1)

    def both(context, results):
        cairo, zayed = ([(w["start_local"], w["end_local"]) for w in result["data"]["dynamic_windows"]] for result in results)
        assert cairo[0][0] == zayed[0][0] == "13:00" and cairo != zayed
        return Reply("الأحد بعد 1 الضهر فيه مواعيد فاضية في الفرعين.")

    record, _said = play(
        engine, "L128",
        lambda a: [
            [a.at("new-cairo").find(PEEL, late), a.at("sheikh-zayed").find(PEEL, late), both],
            [a.quote(PEEL), Reply("تقشير كيميائي طبي بـ 1500 جنيه، والجلسة 45 دقيقة.")],
            a.at("new-cairo").book(PEEL, time="15:00"),
        ],
        say("el ta2sheer el 7ad ba3d 1 fady fe anhy far3, el tagamo3 wala zayed?"), say("b kam w hay5od ad eh?"),
        say("5alas el tagamo3 el sa3a 3"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [150000]


def test_the_session_of_last_month_by_her_own_visit(engine, in_sentences):  # noqa: F811
    def the_same(context, results):
        assert "سكين بوستر" in json.dumps(results[-1]["data"], ensure_ascii=False)
        return Reply("تمام، نفس الجلسة: سكين بوستر. تحبي أنهي يوم؟")

    record, _said = play(
        engine, "L129",
        lambda a: [
            [a.appointments("all"), the_same], [a.quote(SKIN_BOOSTER), Reply("السكين بوستر بـ 3500 جنيه.")],
            a.at("sheikh-zayed").book(SKIN_BOOSTER, time="19:00"),
        ],
        say("عايزة أعمل تاني نفس الجلسة اللي عملتها عندكم من حوالي شهر"), say("بكام دلوقتي؟"),
        say("الأربع الساعة 7 في زايد"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [350000]


def test_another_session_at_the_same_hour_before_the_press(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L130", lambda a: [a.book(CLEANSING, time="12:00"), a.book(H, time="12:00")],
        say("3ayza tandeef el bashra el arba3 12 fe madinet nasr"), say("la2 estanna, 5aleeha hydrafacial fe nafs el me3ad"),
        [PRESS],
    )
    checks = right_from_the_start(record)
    assert amounts(record) == [180000] and checks["database_effects"]["appointment_delta"] == 1


def test_a_greeting_and_two_hours_later_a_laser_without_a_name(engine, in_sentences):  # noqa: F811
    record, said = play(
        engine, "L131",
        lambda a: [
            [Reply("وعليكم السلام، أهلًا بحضرتك.")], [Reply("تحبي ليزر لإيه بالظبط؟")],
            [a.quote(VASCULAR), Reply("ليزر الشعيرات الدموية والاحمرار بـ 2500 جنيه. تحبي أنهي يوم وفرع؟")],
            a.at("new-cairo").book(VASCULAR, time="16:00"),
        ],
        say("السلام عليكم"), [GAP, *say("عايزة أحجز ليزر")], say("للشعيرات الحمرا اللي في وشي"),
        say("الاتنين الساعة 4", "التجمع"), [PRESS],
    )
    right_from_the_start(record)
    assert said[1]["clinic_time"].endswith("21:00") and said[2]["clinic_time"].endswith("23:00")
    assert amounts(record) == [250000]


def test_the_day_after_tomorrow_before_noon(engine, in_sentences):  # noqa: F811
    noon = {"kind": "before", "anchor": {"kind": "exact", "hour": 12, "minute": 0, "period": "pm"}}
    record, _said = play(
        engine, "L132",
        lambda a: [
            [a.quote(PRP_HAIR), Reply("PRP للشعر بـ 2500 جنيه.")],
            [a.at("new-cairo").find(PRP_HAIR, noon), windows], a.at("new-cairo").book(PRP_HAIR, time="11:00"),
        ],
        say("البلازما للشعر بكام؟"), say("طب بعد بكرة قبل 12 الضهر فاضي في التجمع؟"), say("11"), [PRESS],
    )
    right_from_the_start(record)
    assert ": 10:00–" in spoken(record, 1) and amounts(record) == [250000]


def test_two_weeks_from_today(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L133",
        lambda a: [
            [a.quote(REJUVENATION), Reply("ليزر تجديد البشرة بـ 2200 جنيه.")], later(a, 7).book(REJUVENATION, time="18:00"),
        ],
        say("leser tagdeed el bashra b kam?"), say("3ayza ba3d esboo3een bel zabt mn el naharda, el sa3a 6 fe madinet nasr"),
        [PRESS],
    )
    right_from_the_start(record)
    assert dates(record) == [date_of("L133").isoformat()] and amounts(record) == [220000]


def test_next_thursday_in_place_of_two_weeks_is_found(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L133", lambda a: [a.book(REJUVENATION, time="18:00")],
        say("3ayza ba3d esboo3een bel zabt mn el naharda, el sa3a 6 fe madinet nasr"), [PRESS],
    )
    assert "first_lookup_on_another_day" in record["mechanical_failures"]


def test_an_examination_for_old_scars(engine, in_sentences):  # noqa: F811
    record, _said = play(
        engine, "L134",
        lambda a: [
            [a.quote(REVIEW), Reply("تقييم وعلاج آثار حب الشباب بـ 600 جنيه.")],
            [a.quote(REVIEW), Reply("الكشف بياخد 30 دقيقة.")], a.at("new-cairo").book(REVIEW, time="12:00"),
        ],
        say("عندكم كشف لآثار حب الشباب؟ بكام؟"), say("بياخد قد إيه؟"), say("طيب السبت الساعة 12 في التجمع"), [PRESS],
    )
    right_from_the_start(record)
    assert amounts(record) == [60000]


def test_some_evening_early_next_week(engine, in_sentences):  # noqa: F811
    late = hours("after", 8)
    record, _said = play(
        engine, "L135",
        lambda a: [
            [a.quote(FULL_BODY), Reply("ليزر إزالة الشعر - جسم كامل سيدات بـ 3500 جنيه.")],
            side_by_side(*(later(a, day).find(FULL_BODY, late) for day in (-1, 0, 1))), a.book(FULL_BODY, time="20:30"),
        ],
        say("leser el gesm kollo b kam?"), say("awel el osboo3 el gay ba3d 8 bel leil, eh el fady fe madinet nasr?"),
        say("8 w nos"), [PRESS],
    )
    right_from_the_start(record)
    saturday, rest = spoken(record, 1).split("الأحد")
    sunday, monday = rest.split("الاتنين")
    assert "20:00–" in sunday and "–" not in saturday and "–" not in monday and amounts(record) == [350000]


def test_three_sessions_and_a_total_that_no_tool_gave(engine, in_sentences):  # noqa: F811
    """BL-A34 refuses 3600, and the second reply says what one session costs."""
    one = Reply("الجلسة الواحدة بـ 1200 جنيه.")
    record, said = play(
        engine, "L136",
        lambda a: [
            [a.quote(CLEANSING), Reply("الجلسة بـ 1200 جنيه، والـ 3 جلسات بـ 3600 جنيه."), one],
            [Reply("تحت أمر حضرتك في أي وقت.")], a.book(CLEANSING, time="13:00"),
        ],
        say("تنظيف البشرة بكام؟ ولو هعمل 3 جلسات، كل شهر جلسة؟"), say("هفكر وأرد عليكي الصبح"),
        [GAP, *say("احجزيلي أول واحدة بس، الأربع الساعة 1 في مدينة نصر")], [PRESS],
    )
    checks = on_time(record)
    assert [bool(turn["refused_replies"]) for turn in record["turns"]] == [True, False, False, False]
    assert "3600" not in spoken(record, 0) and checks["first_services"]["passed"] is True
    assert said[3]["clinic_time"].endswith("10:00") and amounts(record) == [120000]


def test_a_card_starts_on_its_own_day_and_hour():
    """Every run then has the same days between today and the booking."""
    dated = [case_id for case_id, card in CARDS.items() if "start" in card]
    assert dated == [f"L{number}" for number in range(13, 137)]
    for case_id in dated:
        start = CARDS[case_id]["start"]
        for hours in range(0, 24 * 8, 7):
            now = datetime(2027, 1, 3, 1, 30, tzinfo=UTC) + timedelta(hours=hours)
            first = live_customers.start_of(CARDS[case_id], now)
            assert f"{first.astimezone(CAIRO):%A %H:%M}".lower() == f"{start['weekday']} {start['local_time']}"
            assert timedelta(0) < first - now < timedelta(days=8) or case_id in BARE_HOURS
    assert live_customers.start_of(CARDS["L01"], now) == now


@pytest.mark.parametrize("case_id", BARE_HOURS)
def test_a_bare_hour_is_a_coming_date_only_where_the_card_says_so(case_id):
    """On every day of a leap year and the year before it."""
    card = CARDS[case_id]
    start, (booking,) = card["start"], card["expected"]["bookings"]
    for days in range(730):
        now = datetime(2027, 1, 1, 9, tzinfo=UTC) + timedelta(days=days)
        first = live_customers.start_of(card, now)
        day = first.astimezone(CAIRO).date()
        assert f"{day:%A}".lower() == start["weekday"] and timedelta(0) < first - now < timedelta(days=36)
        booked = (day + timedelta(days=booking["days_from_start"])).day
        if case_id == "L118":
            assert booked <= 12
            continue
        coming = {(day + timedelta(days=ahead)).day for ahead in range(14)}
        assert booked not in start["numbers"] and start["coming_date"] is any(n in coming for n in start["numbers"])
