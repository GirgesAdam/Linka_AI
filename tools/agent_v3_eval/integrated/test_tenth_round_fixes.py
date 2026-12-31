"""What live run 53014050411 showed, with cases that are not its conversations.

FakeModel and a scripted provider write the answers. So these tests prove what the backend shows the
model, reads, sends and refuses, and not how the model will use it.
"""

from datetime import date, timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Reply
from app.core.config import settings
from app.models.branch import Branch
from app.services.availability_windows import _days_without_a_time
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_fifth_round_fixes import (
    THURSDAY,
    clock,
    looked,
)
from tools.agent_v3_eval.integrated.test_multi_service import _service
from tools.agent_v3_eval.integrated.test_second_round_fixes import (
    claims,
    day,
    refusal_reason,
    two_quotes,
)
from tools.agent_v3_eval.integrated.test_text03_knowledge import search
from tools.agent_v3_eval.integrated.test_third_round_fixes import closed, days
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE,
    PRICE_TEMPLATE,
    _booking_plan_call,
    availability,
)

READ_CUSTOMER = Call("get_customer_context", {})
LASER = "ليزر إزالة الشعر"
TUESDAY, WEDNESDAY = "2026-12-15", "2026-12-16"
WINDOW = "{{window}}"
AFTER_FOUR = {"kind": "after", "anchor": clock(4)}
NOTHING_FREE = "مفيش مواعيد فاضية"


@pytest.fixture
def numbers_by_the_model(monkeypatch):
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", True)


def tried_again(h):
    return "grounding_regeneration" in [call["name"] for call in h.run.calls]


def priced(h, slug):
    return with_args(h.quote, items=[{**h.item, "service_ref": ref("service", _service(h, slug))}])


# ------------------------------------------------------------- a claim at the result that holds its fact


def test_as_many_claims_as_results_stand_for_all_of_them(booking_chat):
    """The model counted the quotes and not the results before them."""
    h = booking_chat
    both = Reply("الأسعار:\n{{price}}", claims("price", 0, 1))
    assert h.send("بكام الاتنين؟", READ_CUSTOMER, *two_quotes(h), both) == "ok"
    message = h.sink.messages[-1]
    assert "هيدرافيشل: ١٨٠٠ جنيه" in message and "تنظيف بشرة عميق: ١٢٠٠ جنيه" in message
    assert not tried_again(h)


def test_one_claim_for_two_quotes_is_still_not_guessed(booking_chat):
    h = booking_chat
    one = Reply("الأسعار:\n{{price}}", claims("price", 0))
    assert "Claim price has no value in result 0" in refusal_reason(h, READ_CUSTOMER, *two_quotes(h), one)


def test_a_search_for_doctors_leaves_no_doubt_about_a_price(booking_chat):
    h = booking_chat
    steps = [READ_CUSTOMER, search(LASER, "doctors"), h.quote]
    assert h.send("بكام؟ ومين الدكتور؟", *steps, Reply(PRICE_TEMPLATE, claims("price", 0))) == "ok"
    assert h.sink.messages == [PRICE] and not tried_again(h)


def test_a_lookup_that_was_refused_leaves_no_doubt_about_the_next_one(booking_chat):
    h = booking_chat
    no_day = availability(h, clock(8))
    steps = [READ_CUSTOMER, with_args(no_day, requested_date=None), day(h, THURSDAY)]
    assert h.send("الخميس فاضي؟", *steps, Reply(f"المتاح:\n{WINDOW}", claims("window", 0))) == "ok"
    assert "الخميس" in h.sink.messages[-1] and not tried_again(h)


# ------------------------------------------------------------- free times under their own day and branch


@pytest.fixture
def full_tuesday(booking_chat):
    h = booking_chat
    closed(h, 1)
    h.first, h.more = day(h, TUESDAY, AFTER_FOUR), days(h, TUESDAY, THURSDAY, AFTER_FOUR)
    return h


def test_the_times_that_were_found_stand_beside_the_full_day(full_tuesday):
    """The claim names the first lookup. The same question was asked again for more days, and found times."""
    h = full_tuesday
    text = f"يوم التلات {NOTHING_FREE}، إنما يوم الخميس فيه مواعيد فاضية:\n{WINDOW}"
    assert h.send("التلات ولا الخميس بعد 4؟", h.first, h.more, Reply(text, claims("window", 0))) == "ok"
    message = h.sink.messages[-1]
    assert f"التلات ١٥/١٢/٢٠٢٦: {NOTHING_FREE}" in message and "الخميس ١٧/١٢/٢٠٢٦: ١٦:٠٠" in message
    assert not tried_again(h)


def test_another_question_is_never_shown_as_the_answer(full_tuesday):
    """Another hour or another branch is what the customer did not ask for. Only the claim can bring it."""
    h = full_tuesday
    morning = days(h, TUESDAY, THURSDAY)
    assert h.send("التلات بعد 4؟", h.first, morning, Reply(f"للأسف:\n{WINDOW}", claims("window", 0))) == "ok"
    assert h.sink.messages[-1] == f"للأسف:\nالتلات ١٥/١٢/٢٠٢٦: {NOTHING_FREE} في الوقت المطلوب"


def test_an_empty_list_never_stands_under_a_day_that_the_text_calls_free(full_tuesday):
    h = full_tuesday
    thursday = day(h, THURSDAY)
    wrong = Reply(f"يوم الخميس فيه مواعيد فاضية:\n{WINDOW}", claims("window", 0))
    assert "under a day that has none in them" in refusal_reason(h, h.first, thursday, wrong)
    right = Reply(wrong.text, claims("window", 1))
    assert h.send("الخميس؟", h.first, thursday, right) == "ok" and not tried_again(h)


def test_a_full_day_above_the_next_free_ones_is_right(full_tuesday):
    h = full_tuesday
    text = f"للأسف يوم التلات {NOTHING_FREE}. دي أقرب المواعيد:\n{WINDOW}"
    assert h.send("التلات؟", h.first, days(h, WEDNESDAY, THURSDAY), Reply(text, claims("window", 1))) == "ok"
    assert not tried_again(h)


def test_one_list_never_stands_under_the_name_of_another_branch(booking_chat):
    h = booking_chat
    other = h.db.scalars(select(Branch).filter_by(workspace_id=h.c.workspace_id, code="new-cairo")).one()
    wrong = Reply(f"في {other.name}:\n{WINDOW}", claims("window", 0))
    assert "under another branch" in refusal_reason(h, day(h, THURSDAY), wrong)
    right = Reply(f"في {h.branch.name}:\n{WINDOW}", claims("window", 0))
    assert h.send("الخميس؟", day(h, THURSDAY), right) == "ok" and not tried_again(h)


def test_the_model_reads_which_of_the_days_are_full(full_tuesday):
    h = full_tuesday
    closed(h, 2)
    (found, thursday, empty) = looked(h, h.more, day(h, THURSDAY), days(h, TUESDAY, WEDNESDAY))
    said = [result["customer_visible"]["summary"] for result in (found, thursday, empty)]
    assert "with nothing free for this request: Tuesday, Wednesday." in said[0]
    assert "nothing free for this request" not in said[1]
    assert empty["outcome"] == "not_available" and "Only Tuesday to Wednesday were checked" in said[2]


def test_a_page_speaks_only_of_the_days_that_it_reaches(booking_chat):
    h = booking_chat
    closed(h, 1)
    week = days(h, "2026-12-14", "2026-12-20")
    pages = []

    def next_page(_ctx, results):
        pages.append(results[0])
        return with_args(week, date_range={**week.arguments["date_range"], "cursor": results[0]["data"]["next_cursor"]})

    def look(_ctx, results):
        pages.append(results[1])
        return Reply("تمام")

    assert h.send("الأسبوع ده؟", week, next_page, look) == "ok"
    first, second = (page["customer_visible"]["summary"] for page in pages)
    assert "Tuesday" in first and "Tuesday" not in second


def test_a_branch_that_has_nothing_is_no_heading_of_the_other_list(booking_chat):
    h = booking_chat
    other = h.db.scalars(select(Branch).filter_by(workspace_id=h.c.workspace_id, code="new-cairo")).one()
    text = f"{other.name} مفيش فيه مواعيد فاضية، المتاح في الفرع التاني:\n{WINDOW}"
    assert h.send("الخميس؟", day(h, THURSDAY), Reply(text, claims("window", 0))) == "ok" and not tried_again(h)


def test_a_word_of_another_branch_over_the_list_is_no_name_of_it(booking_chat):
    h = booking_chat
    h.db.scalars(select(Branch).filter_by(workspace_id=h.c.workspace_id, code="new-cairo")).one().name = "فرع القاهرة الجديدة"
    h.db.commit()
    text = f"المواعيد الجديدة:\n{WINDOW}"
    assert h.send("الخميس؟", day(h, THURSDAY), Reply(text, claims("window", 0))) == "ok" and not tried_again(h)


def test_the_times_of_another_device_are_another_question(full_tuesday):
    h = full_tuesday
    declined = with_args(h.more, package_device_declined=True)
    assert h.send("التلات بعد 4؟", h.first, declined, Reply(f"للأسف:\n{WINDOW}", claims("window", 0))) == "ok"
    assert "الخميس" not in h.sink.messages[-1]


@pytest.mark.parametrize(
    "shown,said",
    [
        (("2026-12-14", "2026-12-15", "2026-12-16"), "Thursday"),
        (("2026-12-18", "2026-12-20"), "Saturday"),
    ],
    ids=["a full day between two pages", "the last page"],
)
def test_every_full_day_is_said_on_one_page(shown, said):
    week = [date(2026, 12, 14) + timedelta(days=ahead) for ahead in range(7)]
    free = {day.isoformat(): [{}] for day in week if day.isoformat() not in {"2026-12-17", "2026-12-19"}}
    text = _days_without_a_time(week, free, [{"local_date": day} for day in shown])
    assert text == f" Checked too, with nothing free for this request: {said}."


# ------------------------------------------------------------- a price under its own service


@pytest.mark.usefixtures("numbers_by_the_model")
@pytest.mark.parametrize("name", [f"{LASER} - إبط", "الهيدرافيشل"], ids=["a narrower service", "another service"])
def test_the_price_of_one_service_never_stands_under_another(booking_chat, name):
    h = booking_chat
    wrong = Reply(f"سعر جلسة {name}:\n{{{{price}}}}", claims("price", 0))
    assert "{{price}} is the price of one service" in refusal_reason(h, h.quote, wrong)


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_price_without_a_name_is_not_clear_when_two_were_quoted(booking_chat):
    h = booking_chat
    calls = two_quotes(h)
    assert "Write the name of the service" in refusal_reason(h, *calls, Reply("الجلسة بـ {{price}}", claims("price", 0)))
    named = Reply("الهيدرافيشل بـ {{price}}", claims("price", 0))
    assert h.send("بكام؟", *calls, named) == "ok" and "١٨٠٠ جنيه" in h.sink.messages[-1]


@pytest.mark.usefixtures("numbers_by_the_model")
@pytest.mark.parametrize("text", [f"سعر {LASER}:\n{{{{price}}}}", "الجلسة بـ {{price}}، ومدتها 45 دقيقة"])
def test_a_price_under_its_own_name_or_under_none_is_right(booking_chat, text):
    h = booking_chat
    assert h.send("بكام؟", h.quote, Reply(text, claims("price", 0))) == "ok"
    assert "١٥٠٠ جنيه" in h.sink.messages[-1] and not tried_again(h)


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_filled_price_may_stand_beside_the_word_package(booking_chat):
    h = booking_chat
    text = "لو برّه الباقة هتكون بـ {{price}}"
    assert h.send("بكام؟", h.quote, Reply(text, claims("price", 0))) == "ok" and not tried_again(h)


def test_a_general_service_says_that_it_has_narrower_ones(booking_chat):
    """The clinic's names say it. Which one the customer meant stays with the model, so nothing is refused."""
    h = booking_chat
    quote, times, exact = looked(h, h.quote, day(h, THURSDAY), availability(h, clock(8)))
    for result in (quote, times, exact):
        said = result["customer_visible"]["summary"]
        assert result["outcome"] == "ok" and f"only for «{LASER}» as a whole" in said
        assert f"{LASER} - إبط," in said and f"{LASER} - وجه كامل" in said and "هيدرافيشل" not in said


def test_a_service_without_narrower_ones_says_nothing(booking_chat):
    h = booking_chat
    narrow, other = looked(h, priced(h, "laser-hair-removal-underarm"), priced(h, "hydrafacial"))
    for result in (narrow, other):
        assert result["outcome"] == "ok" and "as a whole" not in result["customer_visible"]["summary"]


def test_services_that_were_quoted_together_are_a_choice_already(booking_chat):
    h = booking_chat
    items = [h.item, {**h.item, "service_ref": ref("service", _service(h, "laser-hair-removal-underarm"))}]
    (result,) = looked(h, with_args(h.quote, items=items))
    assert result["outcome"] == "ok" and "as a whole" not in result["customer_visible"]["summary"]


# ------------------------------------------------------------- a doctor who is free at that time


def test_an_exact_time_names_its_doctors(booking_chat):
    h = booking_chat
    exact, windows = looked(h, availability(h, clock(8)), day(h, THURSDAY))
    assert exact["customer_visible"]["facts"] == [{"label": "Doctors free at this exact time", "value": "أحمد محمود"}]
    assert windows["customer_visible"]["facts"] == []


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_free_time_never_comes_with_another_doctor(booking_chat):
    h = booking_chat
    text = "الخميس 17/12 الساعة 8 بالليل متاح مع {}. تحبي نحجز؟"
    wrong = Reply(text.format("دكتورة مريم حسن"))
    assert "مريم حسن is not free then" in refusal_reason(h, availability(h, clock(8)), wrong)
    assert h.send("الخميس 8 بالليل؟", availability(h, clock(8)), Reply(text.format("د. أحمد محمود"))) == "ok"
    assert not tried_again(h)


@pytest.mark.usefixtures("numbers_by_the_model")
def test_the_doctor_of_the_booking_details_is_the_one_in_the_text(booking_chat):
    h = booking_chat

    def shown(name):
        return lambda _ctx, results: Reply(
            f"الساعة 8 بالليل مع {name}، ودي التفاصيل:\n{{{{proposal}}}}",
            proposal_ref=results[-1]["data"]["proposal"]["proposal_ref"],
        )

    steps = [availability(h, clock(8)), _booking_plan_call(h)]
    assert h.send("احجزيلي", *steps, shown("د. مريم حسن"), shown("د. أحمد محمود")) == "ok"
    assert tried_again(h) and "الطبيب: أحمد محمود" in h.sink.messages[-1] and "مريم" not in h.sink.messages[-1]


# ------------------------------------------------------------- an hour before a colon


@pytest.mark.usefixtures("numbers_by_the_model")
def test_an_hour_at_the_end_of_a_heading_is_an_hour(booking_chat):
    h = booking_chat
    asked = day(h, THURSDAY, AFTER_FOUR)
    text = f"الخميس فيه مواعيد فاضية بعد 4:\n{WINDOW}"
    assert h.send("الخميس بعد 4؟", asked, Reply(text, claims("window", 0))) == "ok"
    assert "بعد ٤:" in h.sink.messages[-1] and not tried_again(h)
