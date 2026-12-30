"""What the third live round showed (run 52046986199), with cases that are not its conversations.

FakeModel scripts the answers. So these tests prove what the backend accepts, refuses, writes and
gives the model, and not how the model will use it.
"""

import pytest
from app.agent_v3.model_gateway import INSTRUCTIONS, Reply
from app.core.config import settings
from app.models.patient import Patient

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_multi_service import _items
from tools.agent_v3_eval.integrated.test_second_round_fixes import (
    AFTER_FIVE,
    again,
    claims,
    closed,
    day,
    refusal_reason,
    two_quotes,
)
from tools.agent_v3_eval.integrated.test_text03_branch import CONTEXT
from tools.agent_v3_eval.integrated.test_text03_knowledge import (
    BOTOX,
    BOTOX_BEFORE,
    FILLER,
    FILLER_BEFORE,
    knowing,  # noqa: F401
    search,
)
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import (  # noqa: F401
    AGAIN,
    OK,
    RETIRED,
    codes,
    shown,
)
from tools.agent_v3_eval.integrated.test_w1 import (
    _appointment_count,
    _booking_plan_call,
    _latest_booking_proposal,
    availability,
)

SESSION_END = "نهاية كل فترة هي آخر وقت تخلص فيه الجلسة."
LATER = "ونقدر نشوف كمان الأيام اللي بعدها."


# ------------------------------------------------------------- one fact from several results


def both_texts(h):
    return [search(f"{name} قبل", "services") for name in (BOTOX, FILLER)]


def test_the_clinics_words_may_stand_under_each_service(knowing):  # noqa: F811
    h = knowing
    text = f"كلام العيادة:\n{BOTOX}:\n{{{{clinic_info}}}}\n\nالتاني:\n{{{{clinic_info}}}}\nأنهي واحد نحجزه؟"
    assert h.send("البوتوكس ولا الفيلر؟", *both_texts(h), Reply(text, claims("clinic_info", 0, 1))) == "ok"
    # Each text carries its service. A heading that the model already wrote is not doubled.
    assert h.sink.messages[-1] == (
        f"كلام العيادة:\n{BOTOX}:\n{BOTOX_BEFORE}\n\nالتاني:\n{FILLER}:\n{FILLER_BEFORE}\nأنهي واحد نحجزه؟"
    )
    assert "grounding_regeneration" not in [call["name"] for call in h.run.calls]


def test_a_text_under_the_wrong_heading_still_says_whose_it_is(knowing):  # noqa: F811
    h = knowing
    text = f"{BOTOX}:\n{{{{clinic_info}}}}\n\n{FILLER}:\n{{{{clinic_info}}}}"
    assert h.send("البوتوكس ولا الفيلر؟", *both_texts(h), Reply(text, claims("clinic_info", 1, 0))) == "ok"
    assert f"{BOTOX}:\n{FILLER}:\n{FILLER_BEFORE}" in h.sink.messages[-1]
    assert f"{FILLER}:\n{BOTOX}:\n{BOTOX_BEFORE}" in h.sink.messages[-1]


@pytest.mark.parametrize("kind,unit", [("price", "جنيه"), ("duration", "دقيقة")])
def test_a_price_or_a_length_beside_its_service_names_it_too(booking_chat, kind, unit):
    h = booking_chat
    text = f"الأولى:\n{{{{{kind}}}}}\nالتانية:\n{{{{{kind}}}}}"
    names = []

    def answer(ctx, results):
        names.extend(quote["service_name"] for result in results for quote in result["data"]["quotes"])
        return Reply(text, claims(kind, 0, 1))

    assert h.send("كل واحدة إيه؟", *two_quotes(h), answer) == "ok"
    first, one, second, two = h.sink.messages[-1].splitlines()
    assert (first, second) == ("الأولى:", "التانية:")
    assert one.startswith(f"- {names[0]}: ") and two.startswith(f"- {names[1]}: ")
    assert unit in one and unit in two


def test_a_price_inside_a_line_reads_as_words(booking_chat):
    h = booking_chat
    names = []

    def answer(ctx, results):
        names.extend(quote["service_name"] for result in results for quote in result["data"]["quotes"])
        return Reply(f"- {names[0]}: {{{{price}}}}\nوالتانية {{{{price}}}}.", claims("price", 0, 1))

    assert h.send("كل واحدة بكام؟", *two_quotes(h), answer) == "ok"
    one, two = h.sink.messages[-1].splitlines()
    assert one.startswith(f"- {names[0]}: ") and one.count(names[0]) == 1 and one.endswith("جنيه")
    assert two.startswith(f"والتانية {names[1]}: ") and two.endswith("جنيه.")


def test_marks_around_a_name_or_a_price_do_not_double_it(knowing):  # noqa: F811
    h = knowing
    names = []

    def answer(ctx, results):
        names.extend(quote["service_name"] for result in results[2:] for quote in result["data"]["quotes"])
        return Reply(
            f"*{BOTOX}:*\n{{{{clinic_info}}}}\n- {FILLER}:\n{{{{clinic_info}}}}\n- {{{{price}}}}\n*{names[1]}*: {{{{price}}}}",
            claims("clinic_info", 0, 1) + claims("price", 2, 3),
        )

    assert h.send("الفرق والسعر؟", *both_texts(h), *two_quotes(h), answer) == "ok"
    text = h.sink.messages[-1]
    assert text.startswith(f"*{BOTOX}:*\n{BOTOX_BEFORE}\n- {FILLER}:\n{FILLER_BEFORE}\n- {names[0]}: ")
    assert text.count(names[1]) == 1 and "- -" not in text


@pytest.mark.parametrize("times,sources", [(3, (0, 1)), (2, (0,)), (2, (0, 0))])
def test_any_other_number_of_places_is_still_refused(knowing, times, sources):  # noqa: F811
    h = knowing
    wrong = Reply("\n".join(["{{clinic_info}}"] * times), claims("clinic_info", *sources))
    assert h.send("البوتوكس ولا الفيلر؟", *both_texts(h), wrong, wrong) == "blocked"
    h.handoffs = 1


def test_the_reason_says_how_often_the_fact_may_stand(knowing):  # noqa: F811
    h = knowing
    wrong = Reply("\n".join(["{{clinic_info}}"] * 3), claims("clinic_info", 0, 1))
    reason = refusal_reason(h, *both_texts(h), wrong)
    assert "{{clinic_info}} once for all of its claims, or once for each" in reason


# ------------------------------------------------------------- the older button of the same booking


def showing(ctx, results):
    return Reply("{{proposal}}", proposal_ref=results[-1]["data"]["proposal"]["proposal_ref"])


def test_the_older_button_of_the_same_booking_brings_a_new_one(shown):  # noqa: F811
    h = shown
    assert h.send("ثواني", again, showing) == "ok"
    newer = h.sink.buttons[-1]
    assert newer != h.old
    assert h.click(h.old) == "ok"
    assert codes(h) == [("execute_proposal", "conflict"), ("plan_booking", "ok")]
    assert h.sink.messages[-1].startswith(f"{RETIRED} {AGAIN}\n")
    assert _appointment_count(h) == h.count and h.sink.buttons[-1] not in (h.old, newer)
    # Only the newest button books, and it books once.
    assert h.click() == "ok"
    assert _appointment_count(h) == h.count + 1


def test_the_newest_details_come_back_and_not_the_older_ones(shown):  # noqa: F811
    h = shown
    noted = with_args(_booking_plan_call(h), customer_note="هتيجي ومعاها أختها")
    assert h.send("ضيفي ملاحظة", noted, showing) == "ok"
    assert h.click(h.old) == "ok"
    fresh = _latest_booking_proposal(h)
    assert fresh.terms["customer_note"] == "هتيجي ومعاها أختها"
    assert "٢٠:٠٠" in h.sink.messages[-1] and _appointment_count(h) == h.count


def test_the_older_button_of_another_hour_shows_nothing(shown):  # noqa: F811
    h = shown
    nine = with_args(_booking_plan_call(h), requested_time="21:00")
    assert h.send("خليها 9", availability(h, "21:00"), nine, showing) == "ok"
    buttons = len(h.sink.buttons)
    assert h.click(h.old) == "ok"
    assert codes(h) == [("execute_proposal", "conflict")]
    assert "لتفاصيل قديمة" in h.sink.messages[-1]
    assert len(h.sink.buttons) == buttons and _appointment_count(h) == h.count


def test_the_older_button_never_books_a_visit_twice(shown):  # noqa: F811
    h = shown
    assert h.send("ثواني", again, showing) == "ok"
    assert h.click() == "ok"
    booked, buttons = _appointment_count(h), len(h.sink.buttons)
    assert booked == h.count + 1
    assert h.click(h.old) == "ok"
    assert codes(h) == [("execute_proposal", "conflict")]
    assert (_appointment_count(h), len(h.sink.buttons)) == (booked, buttons)


# ------------------------------------------------------------- which days were checked


def days(h, first, last, time=None):
    span = int(last[-2:]) - int(first[-2:]) + 1
    asked = {"start_date": first, "end_date": last, "max_days": span, "cursor": None}
    return with_args(availability(h, time), requested_date=None, date_range=asked)


def from_today(h, count, time=None):
    return with_args(availability(h, time), requested_date=None, date_range={"kind": "from_today", "days": count})


def test_an_hour_when_the_whole_week_is_closed_covers_the_whole_week(booking_chat):
    h = booking_chat
    for weekday in (0, 1, 2):
        closed(h, weekday)
    asked = with_args(days(h, "2026-12-14", "2026-12-16", AFTER_FIVE), requested_date="2026-12-15")
    assert h.send("بعد خمسة؟", asked, WINDOW) == "ok"
    assert "من الاتنين ١٤/١٢/٢٠٢٦ لحد الأربع ١٦/١٢/٢٠٢٦: " in h.sink.messages[-1]


WINDOW = Reply("المواعيد:\n{{window}}", claims("window", 0))


@pytest.mark.parametrize("time,why", [(None, ""), (AFTER_FIVE, " في الوقت المطلوب")])
def test_nothing_free_says_which_days_were_checked(booking_chat, time, why):
    h = booking_chat
    for weekday in (0, 1, 2):
        closed(h, weekday)
    assert h.send("في إيه قريب؟", from_today(h, 3, time), WINDOW) == "ok"
    assert h.sink.messages[-1] == (
        f"المواعيد:\nمن الاتنين ١٤/١٢/٢٠٢٦ لحد الأربع ١٦/١٢/٢٠٢٦: مفيش مواعيد فاضية{why}\n{LATER}"
    )


def test_nothing_free_says_it_in_english_too(booking_chat):
    h = booking_chat
    h.db.get(Patient, h.c.patient_id).preferred_language = "en"
    for weekday in (1, 2):
        closed(h, weekday)
    assert h.send("anything soon?", days(h, "2026-12-15", "2026-12-16"), WINDOW) == "ok"
    assert h.sink.messages[-1].splitlines()[1:] == [
        "Tuesday 15/12/2026 to Wednesday 16/12/2026: nothing free", "We can check the later days too.",
    ]


def test_one_full_day_needs_no_word_about_other_days(booking_chat):
    h = booking_chat
    closed(h, 2)
    assert h.send("ينفع الأربع؟", day(h, "2026-12-16"), WINDOW) == "ok"
    assert h.sink.messages[-1] == "المواعيد:\nالأربع ١٦/١٢/٢٠٢٦: مفيش مواعيد فاضية"


def test_a_full_day_named_by_its_distance_says_its_date(booking_chat):
    h = booking_chat
    closed(h, 2)
    in_two_days = day(h, {"kind": "relative", "offset_days": 2})
    assert h.send("ينفع بعد بكرة؟", in_two_days, WINDOW) == "ok"
    assert h.sink.messages[-1] == "المواعيد:\nالأربع ١٦/١٢/٢٠٢٦: مفيش مواعيد فاضية"


def test_a_later_page_never_calls_the_earlier_days_full(booking_chat):
    h = booking_chat
    week = days(h, "2026-12-14", "2026-12-20")
    cursor = []

    def next_page(ctx, results):
        cursor.append(results[0]["data"]["next_cursor"])
        return with_args(week, date_range={**week.arguments["date_range"], "cursor": cursor[0]})

    second = Reply("الأيام اللي بعدها:\n{{window}}", claims("window", 1))
    assert h.send("وبعد كده؟", week, next_page, second) == "ok"
    assert cursor[0] and "شفنا" not in h.sink.messages[-1]


def test_a_short_list_says_how_far_it_looked(booking_chat):
    h = booking_chat
    closed(h, 1)
    closed(h, 2)
    assert h.send("في إيه قريب؟", days(h, "2026-12-15", "2026-12-17"), WINDOW) == "ok"
    _title, free, *rest = h.sink.messages[-1].splitlines()
    assert free.startswith("الخميس ١٧/١٢/٢٠٢٦: ")
    assert rest == [SESSION_END, "شفنا من التلات ١٥/١٢/٢٠٢٦ لحد الخميس ١٧/١٢/٢٠٢٦.", LATER]


def test_a_day_that_was_asked_for_says_no_more_than_before(booking_chat):
    h = booking_chat
    assert h.send("ينفع الخميس؟", day(h, "2026-12-17"), WINDOW) == "ok"
    assert h.sink.messages[-1].splitlines()[2:] == [SESSION_END]


def test_the_model_reads_which_weekdays_were_checked(booking_chat):
    h = booking_chat
    closed(h, 1)
    closed(h, 2)

    def look(ctx, results):
        said = results[0]["customer_visible"]["summary"]
        assert "Tuesday to Wednesday" in said and not any(sign.isdigit() for sign in said)
        return OK

    assert h.send("في إيه قريب؟", days(h, "2026-12-15", "2026-12-16"), look) == "ok"
    (window,) = [line for line in INSTRUCTIONS.splitlines() if "window {{window}}:" in line]
    assert "found nothing" in window and "there is no claim" not in window


# ------------------------------------------------------------- our own sentence is sent once


@pytest.mark.parametrize(
    "text,sent",
    [
        (f"المتاح:\n{{{{window}}}}\n{SESSION_END}\nأنهي ميعاد؟", "\nأنهي ميعاد؟"),
        (f"المتاح:\n{{{{window}}}}\n{SESSION_END} أنهي ميعاد؟", "\nأنهي ميعاد؟"),
        (f"المتاح:\n{{{{window}}}}\n{SESSION_END}", ""),
        ("المتاح:\n{{window}}\nأنهي ميعاد؟", "\nأنهي ميعاد؟"),
        (f"المتاح:\n{{{{window}}}}\nملحوظة: {SESSION_END}\nأنهي ميعاد؟", "\nأنهي ميعاد؟"),
        (f"المتاح:\n{{{{window}}}}\n- {SESSION_END}\nأنهي ميعاد؟", "\nأنهي ميعاد؟"),
        (f"{SESSION_END} المتاح:\n{{{{window}}}}", ""),
        (f"المتاح:\n{{{{window}}}}\n({SESSION_END})\nأنهي ميعاد؟", "\nأنهي ميعاد؟"),
        (f"المتاح:\n{{{{window}}}}\n{SESSION_END} {SESSION_END}\nأنهي ميعاد؟", "\nأنهي ميعاد؟"),
        # Whatever else stands on the line stays, above all a value.
        (f"المتاح:\n{{{{window}}}} ملحوظة: {SESSION_END}\nأنهي ميعاد؟", " ملحوظة:\nأنهي ميعاد؟"),
        (f"المتاح:\n{{{{window}}}}\nأنهي ميعاد؟ {SESSION_END}", "\nأنهي ميعاد؟"),
    ],
)
def test_the_end_of_a_window_is_explained_once(booking_chat, text, sent):
    h = booking_chat
    assert h.send("ينفع الخميس؟", day(h, "2026-12-17"), Reply(text, claims("window", 0))) == "ok"
    said = h.sink.messages[-1]
    assert said.count(SESSION_END) == 1 and said.endswith(f"{SESSION_END}{sent}")
    assert said.startswith("المتاح:\nالخميس ١٧/١٢/٢٠٢٦: ")


# ------------------------------------------------------------- what the model reads after a refusal


def test_the_reason_lists_the_results_of_the_turn(booking_chat):
    h = booking_chat
    # Two lookups leave a doubt. With one, the claim is read from it (test_sixth_round_fixes).
    wrong = Reply("المتاح:\n{{window}}", claims("window", 0))
    reason = refusal_reason(h, CONTEXT, day(h, "2026-12-17"), day(h, "2026-12-16"), wrong)
    assert "The results of this turn: 0 get_customer_context, 1 find_availability, 2 find_availability." in reason
    assert "may differ only in their days" not in reason


def test_nothing_free_with_someone_else_is_said_in_words(booking_chat):
    h = booking_chat
    closed(h, 2)
    other = with_args(day(h, "2026-12-16"), service_ref=_items(h, "hydrafacial")[0]["service_ref"])
    reason = refusal_reason(h, day(h, "2026-12-17"), other, Reply("المتاح:\n{{window}}", claims("window", 0, 1)))
    assert "may differ only in their days or their branch: say this one in words" in reason


def test_the_reason_says_how_to_write_one_exact_time(booking_chat):
    h = booking_chat
    wrong = Reply("المتاح:\n{{window}}", claims("window", 0))
    reason = refusal_reason(h, availability(h, "20:00"), wrong)
    how = "write its day and hour yourself" if settings.agent_v3_model_writes_numbers else "use {{date}} and {{time}}"
    assert f"It holds one exact time: {how}" in reason and "Lookups" not in reason


def test_a_refused_plan_says_what_to_call_first(booking_chat):
    h = booking_chat

    def look(ctx, results):
        said = results[-1]["customer_visible"]["summary"]
        assert results[-1]["error"]["code"] == "booking_task_required"
        assert "Call find_availability first" in said and "exact time" in said
        return OK

    assert h.send("احجزلي", _booking_plan_call(h), look) == "ok"
