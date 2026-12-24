"""What the second live round showed (run 51670568018), with cases that are not its conversations.

FakeModel scripts the answers. So these tests prove what the backend accepts, refuses, writes and
gives the model, and not how Muse will use it.
"""

from datetime import timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import CLAIM_KINDS, INSTRUCTIONS, Call, Claim, Reply
from app.agent_v3.reply import (
    HANDOFF_AR,
    MEDICAL_HANDOFF,
    NOT_BOOKED_YET,
    sent_with_handoff,
)
from app.agent_v3.tools.registry import CONTRACTS, NOT_A_FREE_TIME, waiting_booking_note
from app.models.staff import Staff
from app.models.working_hours import BranchWorkingHour
from sqlalchemy import delete

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_multi_service import _items, _make_laser
from tools.agent_v3_eval.integrated.test_stated_facts import (  # noqa: F401
    customer,
    device,
    visits,
)
from tools.agent_v3_eval.integrated.test_text03_branch import CONTEXT, gate
from tools.agent_v3_eval.integrated.test_text03_knowledge import (
    BOTOX,
    BOTOX_BEFORE,
    FILLER,
    FILLER_BEFORE,
    doctor,
    knowing,  # noqa: F401
    search,
)
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import (  # noqa: F401
    OK,
    request,
    rule,
    shown,
)
from tools.agent_v3_eval.integrated.test_w1 import (
    _booking_plan_call,
    _booking_task,
    _display_booking_proposal,
    _new_package,
    availability,
    handoff,
)

LINE_ONLY = "اللي وصل للعميل: رسالة التحويل بس."
AFTER_FIVE = {"kind": "after", "anchor": {"kind": "exact", "hour": 5, "minute": 0, "period": "pm"}}


def day(h, value, time=None):
    return with_args(availability(h, time), requested_date=value)


def closed(h, weekday):
    h.db.execute(delete(BranchWorkingHour).filter_by(branch_id=h.branch.id, weekday=weekday))
    h.db.commit()


def claims(kind, *sources, placeholder=None):
    return tuple(Claim(kind, source, placeholder or "{{" + kind + "}}") for source in sources)


# ------------------------------------------------------------- free times that were refused


def test_the_kind_of_a_claim_is_the_name_in_its_placeholder():
    for kind in CLAIM_KINDS:
        assert kind == "booking_confirmed" or f"{kind} {{{{{kind}}}}}" in INSTRUCTIONS


@pytest.mark.parametrize("kind", ["window", "availability_window"])
@pytest.mark.parametrize("placeholder", ["{{window}}", "{{availability_window}}"])
def test_free_times_may_carry_either_of_their_names(booking_chat, kind, placeholder):
    h = booking_chat
    found = Reply(f"المتاح:\n{placeholder}", claims(kind, 0, placeholder=placeholder))
    assert h.send("ينفع الخميس؟", day(h, "2026-12-17"), found) == "ok"
    assert h.sink.messages[-1].splitlines()[1].startswith("الخميس ١٧/١٢/٢٠٢٦: ")
    assert "grounding_regeneration" not in [call["name"] for call in h.run.calls]


# Both answers that Muse wrote for one message of the run, with the days of this test clinic.
SAVED = [
    (
        (
            "راجعنا الميعادين بعد الوقت المطلوب. الأول مفيش فيه مواعيد متاحة، والمواعيد المتاحة هي:\n{{window}}\n\n"
            "يناسب حضرتك نكمل على المواعيد دي؟"
        ),
        claims("window", 2, 3),
    ),
    (
        (
            "تمام يا فندم، هنكمّله زي الحجز اللي فات من حيث الخدمة والفرع والدكتور:\n\n{{appointments}}\n\n"
            "الميعاد التاني فيه مواعيد فاضية كده:\n\n{{availability_window}}\n\nتحب حضرتك نكمّل؟"
        ),
        (*claims("appointments", 1), *claims("availability_window", 3)),
    ),
]


@pytest.mark.parametrize("text,saved", SAVED, ids=["first", "second"])
def test_both_saved_answers_reach_the_customer(booking_chat, text, saved):
    h = booking_chat
    closed(h, 2)
    looked = [CONTEXT, visits(scope="all"), day(h, "2026-12-16", AFTER_FIVE), day(h, "2026-12-17", AFTER_FIVE)]
    assert h.send("اه نفس الحجز. بعد 5", *looked, Reply(text, saved)) == "ok"
    lines = h.sink.messages[-1].splitlines()
    assert [line for line in lines if line.startswith("الخميس ١٧/١٢/٢٠٢٦: ")]
    full = "الأربع ١٦/١٢/٢٠٢٦: مفيش مواعيد فاضية في الوقت المطلوب"
    assert (full in lines) == (saved[0].kind == "window")


def test_a_full_day_beside_a_free_one_says_so_in_the_customers_language(customer):  # noqa: F811
    h = customer
    h.patient.preferred_language = "en"
    closed(h, 2)
    found = Reply("Here you go:\n{{window}}", claims("window", 0, 1))
    assert h.send("Wednesday or Thursday?", day(h, "2026-12-17"), day(h, "2026-12-16"), found) == "ok"
    lines = h.sink.messages[-1].splitlines()
    assert lines[1] == "Wednesday 16/12/2026: nothing free" and lines[2].startswith("Thursday 17/12/2026: ")


def test_when_nothing_is_free_the_model_is_told_to_say_it(booking_chat):
    h = booking_chat
    closed(h, 2)

    def corrected(ctx, results):
        assert "It found nothing free: say that in words" in ctx["grounding_rejection_reason"]
        return Reply("مفيش مواعيد فاضية اليوم ده. ممكن نشوف يوم تاني؟")

    empty = Reply("المتاح:\n{{window}}", claims("window", 0))
    assert h.send("ينفع الأربع؟", day(h, "2026-12-16"), empty, corrected) == "ok"


def test_a_full_day_of_another_service_is_never_in_the_list(booking_chat):
    h = booking_chat
    closed(h, 2)
    other = with_args(day(h, "2026-12-16"), service_ref=_items(h, "hydrafacial")[0]["service_ref"])
    found = Reply("المتاح:\n{{window}}", claims("window", 0, 1))
    assert h.send("ينفع؟", day(h, "2026-12-17"), other, found, found) == "blocked"


def refusal_reason(h, *steps):
    """The reason that the model reads for the reply that comes last in the steps."""
    seen = []

    def corrected(ctx, results):
        seen.append(ctx["grounding_rejection_reason"])
        return OK

    assert h.send("ينفع؟", *steps, corrected) == "ok"
    return seen[0]


def test_the_reason_names_the_lookup_that_could_not_be_shown(booking_chat):
    h = booking_chat
    closed(h, 2)
    week = {"start_date": "2026-12-16", "end_date": "2026-12-16", "max_days": 1, "cursor": None}
    empty = with_args(day(h, None), date_range=week)
    found = Reply("المتاح:\n{{window}}", claims("window", 0, 1))
    reason = refusal_reason(h, day(h, "2026-12-17"), empty, found)
    assert "in result 1" in reason and "without this claim" in reason


def test_a_doctor_who_never_does_it_is_not_called_busy(booking_chat):
    """DR-01."""
    h = booking_chat
    hala = with_args(day(h, "2026-12-17"), doctor_ref=ref("doctor", doctor(h, "هالة")))
    reason = refusal_reason(h, hala, Reply("المتاح:\n{{window}}", claims("window", 0)))
    assert "nothing free" not in reason and "follow its own summary" in reason


# ------------------------------------------------------------- a booking planned again


def again(ctx, results):
    return Call("plan_booking", ctx["unconfirmed_booking"]["plan_booking"])


@pytest.mark.parametrize(
    "category,line",
    [("medical", MEDICAL_HANDOFF[0]), ("customer_request", f"{HANDOFF_AR} {NOT_BOOKED_YET[0]}")],
)
def test_reception_reads_the_unconfirmed_booking_also_after_a_new_plan(shown, category, line):  # noqa: F811
    h = shown
    assert h.send("عندي سؤال قبل ما أأكد", again, with_args(handoff(), category=category)) == "handoff"
    assert h.sink.messages[-1] == line
    assert request(h).context_json["summaries"][1:] == [f"{LINE_ONLY} {waiting_booking_note(h.proposal)}"]


def test_a_booking_that_was_replaced_is_not_the_one_that_waits(shown):  # noqa: F811
    h = shown
    nine = with_args(_booking_plan_call(h), requested_time="21:00")
    assert h.send("خليها 9، وعايز أكلم حد", availability(h, "21:00"), nine, handoff()) == "handoff"
    assert request(h).context_json["summaries"][1:] == [LINE_ONLY]


def test_a_plan_that_was_not_shown_does_not_hide_the_booking(shown):  # noqa: F811
    h = shown
    assert h.send("ثواني", again, OK) == "ok"

    def look(ctx, results):
        assert ctx["unconfirmed_booking"]["local_time"] == "20:00"
        return OK

    assert h.send("معاك", look) == "ok"


# ------------------------------------------------------------- RD-09: one part goes to reception


def answered(h, category, *answers, before=(), text="عندي سؤالين"):
    listed = [{"kind": kind, "source": source} for kind, source in answers]
    call = with_args(handoff(), category=category, answers=listed)
    assert h.send(text, *before, call) == "handoff"
    h.handoffs = 1
    *facts, line = h.sink.messages[-1].split("\n\n")
    return facts, line, request(h).context_json["summaries"][1]


def test_the_known_part_is_answered_and_the_medical_line_stays_as_it_is(customer):  # noqa: F811
    h = customer
    facts, line, note = answered(h, "medical", ("duration", 0), ("price", 0), before=[h.quote])
    assert line == MEDICAL_HANDOFF[0]
    length, price = facts
    assert length.startswith("مدة الجلسة (") and "دقيقة" in length
    assert "جنيه" in price and not price.startswith("- ")
    assert note == "اللي وصل للعميل مع رسالة التحويل: مدة الجلسة، السعر."


def test_the_known_part_stands_beside_any_other_handoff(customer):  # noqa: F811
    h = customer
    hours = search(h.branch.name, "hours")
    facts, line, note = answered(h, "payment", ("branch_hours", 0), before=[hours])
    assert facts[0].startswith(h.branch.name) and line == HANDOFF_AR
    assert note == sent_with_handoff([("branch_hours", "")])


def test_the_price_may_come_from_the_plan(shown):  # noqa: F811
    facts, line, note = answered(shown, "medical", ("price", 0), before=[again])
    assert line == MEDICAL_HANDOFF[0] and facts[0].startswith("السعر: ") and facts[0].endswith("جنيه")
    assert note.startswith("اللي وصل للعميل مع رسالة التحويل: السعر.") and "وما اتأكدش" in note


def test_a_price_never_contradicts_the_booking_on_the_screen(customer):  # noqa: F811
    """A quote without a date cannot check the package, and the booking already did."""
    h = customer
    _new_package(h)
    h.db.commit()
    _booking_task(h)
    assert _display_booking_proposal(h).terms["coverage"] == "covered"
    facts, _line, _note = answered(h, "medical", ("price", 0), before=[h.quote])
    assert "مغطاة بالباقة" in facts[0] and "جنيه" not in facts[0]


def test_the_price_of_every_device_is_told_as_a_list(customer):  # noqa: F811
    """One service on two devices is a question in a reply. Beside a handoff nobody answers it."""
    h = customer
    _make_laser(h, "laser-hair-removal", [("w2-device-a", "Candela", 100000), ("w2-device-c", "GentleMax", 40000)])
    facts, _line, _note = answered(h, "medical", ("price", 0), before=[h.quote])
    assert facts[0].count("\n") == 1 and "(Candela): ١٠٠٠ جنيه" in facts[0] and "أنهي جهاز" not in facts[0]


@pytest.mark.parametrize(
    "answers",
    [[], [("price", 5)], [("branch_hours", 0)], [("packages", 0)]],
    ids=["none", "no_such_result", "another_tool", "not_verified"],
)
def test_an_answer_that_was_not_read_never_costs_the_handoff(customer, answers):  # noqa: F811
    h = customer
    facts, line, note = answered(h, "medical", *answers, before=[h.quote])
    assert (facts, line, note) == ([], MEDICAL_HANDOFF[0], LINE_ONLY)


@pytest.mark.parametrize("category,told", [("medical", []), ("customer_request", [FILLER_BEFORE])])
def test_the_clinics_text_never_reads_as_a_medical_answer(knowing, category, told):  # noqa: F811
    facts, _line, _note = answered(
        knowing, category, ("clinic_info", 0), before=[search(f"{FILLER} قبل", "services")]
    )
    assert facts == told


def test_the_contract_lets_the_model_name_only_these_facts():
    schema = CONTRACTS["handoff_to_reception"]["input_schema"]
    kinds = schema["properties"]["answers"]["anyOf"][0]["items"]["properties"]["kind"]["enum"]
    assert set(kinds) < set(CLAIM_KINDS) and "window" not in kinds and "answers" in schema["required"]
    assert "never write there that a question was answered" in rule("one of them needs reception")


# ------------------------------------------------------------- words that only a system writes


@pytest.mark.parametrize(
    "text",
    ["تمام، أكّدنا حضورك لإ_nullable.", "الخدمة: laser_hair_removal", "حضورك _none متأكد", "المتاح: {window}"],
)
def test_a_system_word_never_reaches_the_customer(chat, text):
    h = chat

    def corrected(ctx, results):
        reason = ctx["grounding_rejection_reason"]
        assert "a word with an underscore" in reason or "a broken placeholder" in reason
        return OK

    assert h.send("أيوه جاية", Reply(text), corrected) == "ok"
    assert h.sink.messages == [OK.text]


def test_names_and_franco_are_not_system_words(customer):  # noqa: F811
    h = customer
    device(h, "Soprano_ICE")
    h.db.get(Staff, doctor(h, "هالة").staff_id).first_name = "Hala_M"
    h.db.commit()
    for text in (
        "الجهاز Soprano_ICE متاح في الفرع.",
        "_مهم_ حضرتك توصل بدري.",
        "ahlan beek, el hydrafacial mawgood el nahrda.",
        "عندنا Candela و GentleMax Pro-U.",
        "_ملحوظة مهمة!_ الفرع زحمة.",
        "الدكتورة Hala_M موجودة.",
    ):
        assert h.send("تمام", Reply(text)) == "ok"
        assert h.sink.messages[-1] == text


# ------------------------------------------------------------- an hour that nobody checked


def test_a_quote_and_a_list_of_doctors_say_that_they_show_no_free_time(booking_chat):
    h = booking_chat
    for call in (h.quote, search("هالة", "doctors"), search("هيدرافيشل", "doctors")):
        assert gate(h).execute(call)["customer_visible"]["summary"] == NOT_A_FREE_TIME
    assert NOT_A_FREE_TIME in gate(h).execute(search("هيدرافيشل", "doctors", 1))["customer_visible"]["summary"]
    assert "a find_availability of this turn" in rule("For a booking, verify the service")


# ------------------------------------------------------------- the branch of the last request


def requested(h):
    return gate(h).execute(CONTEXT)["data"]["last_requested_branch"]


def test_a_later_request_can_name_the_branch_of_the_last_one(booking_chat):
    h = booking_chat
    assert requested(h) is None
    _booking_task(h)
    h.now += timedelta(days=30)
    assert requested(h) == {"branch_ref": ref("branch", h.branch), "name": h.branch.name}
    h.branch.is_active = False
    h.db.commit()
    assert requested(h) is None
    assert "last_requested_branch" in rule("A branch the customer names always wins")


# ------------------------------------------------------------- BL-A25: which one is better for me


def two_quotes(h):
    return [
        with_args(h.quote, items=[{**h.item, "service_ref": _items(h, slug)[0]["service_ref"]}])
        for slug in ("hydrafacial", "deep-facial-cleansing")
    ]


def test_which_is_better_gets_both_prices_and_the_booking_goes_on(shown):  # noqa: F811
    h = shown

    def answer(ctx, results):
        return Reply(
            "الأسعار:\n{{price}}\nما نقدرش نحدد الأنسب لحضرتك. دي تفاصيل حجزك زي ما هي:\n{{proposal}}",
            claims("price", 0, 1),
            proposal_ref=results[2]["data"]["proposal"]["proposal_ref"],
        )

    assert h.send("الهيدرافيشل ولا التنظيف، إيه الأحسن ليا؟", *two_quotes(h), again, answer) == "ok"
    text = h.sink.messages[-1]
    assert text.split("ما نقدرش")[0].count("جنيه") == 2 and "تأكيد الحجز" in text
    assert len(h.sink.buttons) == 2


def test_the_clinics_words_on_both_services_fit_in_one_reply(knowing):  # noqa: F811
    looked = [search(f"{name} قبل", "services") for name in (BOTOX, FILLER)]
    both = Reply("كلام العيادة عن الاتنين:\n{{clinic_info}}\nأنهي واحد نحجزه؟", claims("clinic_info", 0, 1))
    assert knowing.send("البوتوكس ولا الفيلر؟", *looked, both) == "ok"
    text = knowing.sink.messages[-1]
    assert f"{BOTOX}:\n{BOTOX_BEFORE}" in text and f"{FILLER}:\n{FILLER_BEFORE}" in text


def test_a_service_on_several_devices_is_compared_too(customer):  # noqa: F811
    h = customer
    _make_laser(h, "laser-hair-removal", [("w2-device-a", "Candela", 100000), ("w2-device-c", "GentleMax", 40000)])
    both = Reply("الأسعار:\n{{price}}\nأنهي واحد يناسب حضرتك؟", claims("price", 0, 1))
    assert h.send("الليزر ولا الهيدرافيشل؟", h.quote, two_quotes(h)[0], both) == "ok"
    assert h.sink.messages[-1].count("جنيه") == 3 and "(Candela)" in h.sink.messages[-1]


def test_italics_around_a_value_are_fine(booking_chat):
    h = booking_chat
    assert h.send("بكام؟", h.quote, Reply("السعر _{{price}}_.", claims("price", 0))) == "ok"


def test_the_same_price_is_never_listed_twice(booking_chat):
    h = booking_chat
    twice = Reply("{{price}}", claims("price", 0, 1))
    assert h.send("بكام؟", h.quote, h.quote, twice, twice) == "blocked"


def test_a_medical_detail_still_sends_the_same_question_to_reception(customer):  # noqa: F811
    """The model tells the two apart. The backend keeps the medical line, and no advice can join it."""
    h = customer
    facts, line, _note = answered(
        h, "medical", ("price", 0), before=[h.quote], text="باخد دوا سيولة، إيه الأحسن ليا فيهم؟"
    )
    assert line == MEDICAL_HANDOFF[0] and len(facts) == 1
    told = rule("which of several services is better for them")
    for part in ("go on with the booking", "cannot decide which one suits them", "Never rank them", "a pregnancy"):
        assert part in told
