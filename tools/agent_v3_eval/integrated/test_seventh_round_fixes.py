"""What live run 52756821628 showed, with cases that are not its conversations.

FakeModel writes the answers. So these tests prove what the backend shows, finds and refuses, and not
how the model will write.
"""

from datetime import date

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.agent_v3.reply import _SESSION_END, numbers
from app.agent_v3.tools import registry
from app.core.config import settings
from app.models.branch import Branch
from app.models.working_hours import BranchWorkingHour
from sqlalchemy import delete, select

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_multi_service import _items
from tools.agent_v3_eval.integrated.test_second_round_fixes import (
    claims,
    closed,
    day,
    refusal_reason,
)
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_text03_knowledge import (
    BOTOX,
    FILLER,
    doctor,
    items,
    knowing,  # noqa: F401
    search,
    service,
)
from tools.agent_v3_eval.integrated.test_w1 import QUOTE_DEFAULTS

PRICE_IN_WORDS = "الجلسة بـ 1500 جنيه، تحبي أحجزلك؟"
TUESDAY, SATURDAY = "2026-12-15", "2026-12-19"
WINDOW = "{{window}}"


@pytest.fixture
def numbers_by_the_model(monkeypatch):
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", True)


# ------------------------------------------------------------- a claim that the text does not use


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_claim_is_left_out_when_the_text_says_its_number(booking_chat):
    h = booking_chat
    assert h.send("بكام؟", h.quote, Reply(PRICE_IN_WORDS, claims("price", 0))) == "ok"
    assert h.sink.messages[-1].translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")) == PRICE_IN_WORDS
    assert "grounding_regeneration" not in [call["name"] for call in h.run.calls]


@pytest.mark.usefixtures("numbers_by_the_model")
@pytest.mark.parametrize("text", ["ده سعر الجلسة:", "الجلسة بـ 1400 جنيه."], ids=["no number", "another number"])
def test_a_claim_whose_number_the_text_does_not_say_is_still_missing(booking_chat, text):
    h = booking_chat
    assert "Check: price" in refusal_reason(h, h.quote, Reply(text, claims("price", 0)))


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_wrong_number_beside_the_right_one_is_still_refused(booking_chat):
    h = booking_chat
    text = "الجلسة بـ 1500 جنيه بدل 1900 جنيه."
    assert "1900" in refusal_reason(h, h.quote, Reply(text, claims("price", 0)))


@pytest.mark.usefixtures("numbers_by_the_model")
def test_one_price_of_two_is_not_enough(booking_chat):
    h = booking_chat
    item = h.item | {"service_ref": _items(h, "hydrafacial")[0]["service_ref"]}
    other = Call("quote_services", dict(**h.base, items=[item], **QUOTE_DEFAULTS))
    reason = refusal_reason(h, h.quote, other, Reply(PRICE_IN_WORDS, claims("price", 0, 1)))
    assert "Check: price" in reason


def test_nothing_changes_while_code_writes_the_numbers(booking_chat, monkeypatch):
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", False)
    h = booking_chat
    assert "Check: price" in refusal_reason(h, h.quote, Reply(PRICE_IN_WORDS, claims("price", 0)))


@pytest.mark.usefixtures("numbers_by_the_model")
def test_the_clinics_own_text_is_never_replaced_by_other_words(knowing):  # noqa: F811
    h = knowing
    text = "بلاش مسكنات قبلها بـ 24 ساعة."
    reason = refusal_reason(h, search(BOTOX), Reply(text, claims("clinic_info", 0)))
    assert "Check: clinic_info" in reason


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ("الجلسة بـ 1,500 جنيه", "١٥٠٠ جنيه", True),
        ("الجلسة بتاخد ساعة", "٦٠ دقيقة", True),
        ("الجلسة 45 دقيقة", "٤٥ جنيه", False),
        ("بوتوكس بـ 1500 جنيه", "- بوتوكس: ١٥٠٠ جنيه\n- فيلر: ١٥٠٠ جنيه", False),
        ("ميعادك الساعة 3، ورصيدك:", "باقة: فاضل ٣ جلسات", False),
        ("تمام", "مغطاة بالباقة", False),
    ],
)
def test_only_a_value_that_is_one_number_can_be_said_by_the_text(text, value, expected):
    assert numbers.says_the_fact(text, value, date(2026, 12, 14)) is expected


# ------------------------------------------------------------- free times of two branches or two days


@pytest.fixture
def two(booking_chat):
    h = booking_chat
    h.other = h.db.scalars(select(Branch).filter_by(workspace_id=h.c.workspace_id, code="new-cairo")).one()

    def there(value):
        return with_args(day(h, value), branch_ref=ref("branch", h.other))

    def alone(call):
        """What one lookup shows by itself, without the line about the end of a window."""
        assert h.send("فاضي؟", call, Reply(WINDOW, claims("window", 0))) == "ok"
        return "\n".join(line for line in h.sink.messages[-1].split("\n") if line != _SESSION_END["ar"])

    h.there, h.alone = there, alone
    return h


def test_two_branches_stand_in_one_list_under_their_names(two):
    h = two
    calls = day(h, TUESDAY), h.there(TUESDAY)
    here, there = map(h.alone, calls)
    assert here != there
    assert h.send("أنهي فرع فاضي؟", *calls, Reply(f"المتاح:\n{WINDOW}", claims("window", 0, 1))) == "ok"
    assert h.sink.messages[-1] == (
        f"المتاح:\n{h.branch.name}:\n{here}\n\n{h.other.name}:\n{there}\n{_SESSION_END['ar']}"
    )


def test_each_branch_gets_its_own_times_under_the_name_in_the_text(two):
    h = two
    calls = day(h, TUESDAY), h.there(TUESDAY)
    here, there = map(h.alone, calls)
    text = f"في {h.branch.name}:\n{WINDOW}\n\nوفي {h.other.name}:\n{WINDOW}\n\nتحبي أنهي؟"
    assert h.send("أنهي فرع فاضي؟", *calls, Reply(text, claims("window", 0, 1))) == "ok"
    assert h.sink.messages[-1] == (
        f"في {h.branch.name}:\n{here}\n\nوفي {h.other.name}:\n{there}\n{_SESSION_END['ar']}\n\nتحبي أنهي؟"
    )


def test_a_branch_that_the_text_did_not_name_is_named(two):
    h = two
    calls = day(h, TUESDAY), h.there(TUESDAY)
    here, there = map(h.alone, calls)
    assert h.send("فاضي؟", *calls, Reply(f"الأول:\n{WINDOW}\n\nوالتاني:\n{WINDOW}", claims("window", 0, 1))) == "ok"
    message = h.sink.messages[-1]
    assert f"الأول:\n{h.branch.name}:\n{here}" in message and f"والتاني:\n{h.other.name}:\n{there}" in message


def test_the_times_of_one_branch_never_stand_under_the_other(two):
    h = two
    text = f"في {h.other.name}:\n{WINDOW}\n\nوفي {h.branch.name}:\n{WINDOW}"
    reason = refusal_reason(h, day(h, TUESDAY), h.there(TUESDAY), Reply(text, claims("window", 0, 1)))
    assert "would stand under another branch or day" in reason


def test_two_days_of_one_branch_may_each_have_their_place(two):
    h = two
    calls = day(h, TUESDAY), day(h, SATURDAY)
    tuesday, saturday = map(h.alone, calls)
    text = f"يوم التلات:\n{WINDOW}\n\nويوم السبت:\n{WINDOW}"
    assert h.send("التلات ولا السبت؟", *calls, Reply(text, claims("window", 0, 1))) == "ok"
    assert h.sink.messages[-1] == f"يوم التلات:\n{tuesday}\n\nويوم السبت:\n{saturday}\n{_SESSION_END['ar']}"


def test_the_times_of_one_day_never_stand_under_another(two):
    h = two
    text = f"يوم السبت:\n{WINDOW}\n\nويوم التلات:\n{WINDOW}"
    reason = refusal_reason(h, day(h, TUESDAY), day(h, SATURDAY), Reply(text, claims("window", 0, 1)))
    assert "would stand under another branch or day" in reason


def test_two_days_of_one_branch_never_stand_under_a_branch_that_was_not_looked_up(two):
    h = two
    text = f"في {h.branch.name}:\n{WINDOW}\n\nوفي {h.other.name}:\n{WINDOW}"
    reason = refusal_reason(h, day(h, TUESDAY), day(h, SATURDAY), Reply(text, claims("window", 0, 1)))
    assert "would stand under another branch or day" in reason


def test_a_day_that_was_not_looked_up_never_heads_the_times_of_another(two):
    h = two
    text = f"يوم التلات:\n{WINDOW}\n\nويوم الأحد:\n{WINDOW}"
    reason = refusal_reason(h, day(h, TUESDAY), day(h, SATURDAY), Reply(text, claims("window", 0, 1)))
    assert "would stand under another branch or day" in reason


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("والفرع التاني بعد 6:", set()),
        ("وفي المعادي بعد 6:", {"المعادي"}),
        ("في فرع ٦ أكتوبر:", {"6 أكتوبر"}),
        ("في أكتوبر:", {"6 أكتوبر"}),
    ],
)
def test_an_hour_never_names_a_branch(text, expected):
    assert numbers.names_in(text, ["المعادي", "6 أكتوبر"]) == expected


def test_two_days_in_two_branches_stand_under_their_branch(two):
    h = two
    calls = day(h, TUESDAY), h.there(TUESDAY), day(h, SATURDAY)
    tuesday, there, saturday = map(h.alone, calls)
    assert h.send("فاضي؟", *calls, Reply(f"المتاح:\n{WINDOW}", claims("window", 0, 1, 2))) == "ok"
    message = h.sink.messages[-1]
    assert f"{h.branch.name}:\n{tuesday}\n{saturday}" in message and f"{h.other.name}:\n{there}" in message


def test_a_branch_with_nothing_free_says_so_under_its_own_name(two):
    h = two
    closed(h, 1)
    calls = day(h, TUESDAY), h.there(TUESDAY)
    assert h.send("فاضي؟", *calls, Reply(f"المتاح:\n{WINDOW}", claims("window", 0, 1))) == "ok"
    message = h.sink.messages[-1]
    assert f"{h.branch.name}:\nالتلات ١٥/١٢/٢٠٢٦: مفيش مواعيد فاضية\n\n{h.other.name}:\nالتلات" in message


def test_another_service_in_another_branch_is_still_never_beside_it(two):
    h = two
    other = with_args(h.there(TUESDAY), service_ref=_items(h, "hydrafacial")[0]["service_ref"])
    h.db.execute(delete(BranchWorkingHour).filter_by(branch_id=h.other.id, weekday=1))
    h.db.commit()
    reason = refusal_reason(h, day(h, TUESDAY), other, Reply(f"المتاح:\n{WINDOW}", claims("window", 0, 1)))
    assert "may differ only in their days or their branch" in reason


def test_one_place_too_many_is_still_refused(two):
    h = two
    text = "\n\n".join([WINDOW] * 3)
    reason = refusal_reason(h, day(h, TUESDAY), h.there(TUESDAY), Reply(text, claims("window", 0, 1)))
    assert "Check: window" in reason and "Write {{window}} once for all of its claims" in reason


# ------------------------------------------------------------- clinic text that the search could not reach


def said(h, *args, **kwargs):
    return gate(h).execute(search(*args, **kwargs))["customer_visible"]["summary"]


HELD_BACK = "The text of a service was not searched"


@pytest.mark.parametrize("topic", [None, "general", "policies", "services"])
def test_an_empty_search_says_which_services_have_text(knowing, topic):  # noqa: F811
    h = knowing
    query = "تعليمات بعد حقن التجاعيد"
    assert items(h, query, topic) == []
    summary = said(h, query, topic)
    assert HELD_BACK in summary and f"{BOTOX}, {FILLER}." in summary


@pytest.mark.parametrize(
    ("query", "topic"),
    [
        ("تعليمات قبل البوتوكس", None),  # Found.
        ("تعليمات قبل هيدرافيشل", None),  # Named exactly, and the clinic wrote nothing for it.
        ("سياسة التأخير", "policies"),  # A general text answers it.
        ("سياسة التقسيط", "hours"),  # This topic holds no clinic text.
    ],
)
def test_a_search_that_held_nothing_back_says_nothing(knowing, query, topic):  # noqa: F811
    assert HELD_BACK not in said(knowing, query, topic)


def test_a_clinic_without_service_text_says_nothing(knowing):  # noqa: F811
    knowing.write("سياسة التأخير:\nلو اتأخرتي كلمي الاستقبال.")
    assert HELD_BACK not in said(knowing, "تعليمات بعد حقن التجاعيد")


def test_a_service_that_is_switched_off_is_not_named(knowing):  # noqa: F811
    h = knowing
    service(h, "botox").is_active = False
    h.db.commit()
    summary = said(h, "تعليمات بعد حقن التجاعيد")
    assert FILLER in summary and BOTOX not in summary


def test_a_long_list_of_services_is_never_cut(knowing, monkeypatch):  # noqa: F811
    monkeypatch.setattr(registry, "MAX_LISTED_SERVICES", 5)
    summary = said(knowing, "تعليمات بعد حقن التجاعيد")
    assert BOTOX not in summary and FILLER not in summary and "context.catalog" in summary


def test_a_doctor_who_was_found_keeps_the_note_about_free_times(knowing):  # noqa: F811
    h = knowing
    assert ref("doctor", doctor(h, "أحمد")) in [row["ref"] for row in items(h, "أحمد")]
    assert said(h, "أحمد") == registry.NOT_A_FREE_TIME


def test_the_second_search_finds_the_text(knowing):  # noqa: F811
    h = knowing
    steps = search("تعليمات بعد حقن التجاعيد"), search(f"تعليمات {BOTOX}")
    found = Reply("{{clinic_info}}", (Claim("clinic_info", 1, "{{clinic_info}}"),))
    assert h.send("أعمل إيه؟", *steps, found) == "ok"
    assert "مكياج" in h.sink.messages[-1]
