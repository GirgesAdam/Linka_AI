"""What the fourth live round showed (run 52125930070), with cases that are not its conversations.

FakeModel scripts the answers. So these tests prove what the backend accepts, refuses, writes and
gives the model, and not how Muse will use it.
"""

from datetime import UTC, datetime, timedelta

import pytest
from app.agent_v3.model_gateway import INSTRUCTIONS, Reply
from app.agent_v3.reply import HANDOFF_AR, HOLD, HOLD_EN
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.service import Service
from app.services.conversation_ownership import return_to_ai
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_full_pilot_findings import _quote as together
from tools.agent_v3_eval.integrated.test_long_history import seen_after
from tools.agent_v3_eval.integrated.test_multi_service import (  # noqa: F401
    _display,
    _items,
    _plan,
    _task,
    multi_chat,
)
from tools.agent_v3_eval.integrated.test_second_round_fixes import (
    claims,
    day,
    refusal_reason,
)
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import OK, rule
from tools.agent_v3_eval.integrated.test_w1 import (
    _booking_plan_call,
    _booking_task,
    _latest_booking_proposal,
    _new_package,
    availability,
    handoff,
)

FACE, HYDRA, BOTOX = "deep-facial-cleansing", "hydrafacial", "botox"


def english(h):
    h.db.get(Patient, h.c.patient_id).preferred_language = "en"
    h.db.commit()


# ------------------------------------------------------------- after reception gives it back


def closes(h, *, wrote=None, minutes=60, source=None):
    """Reception finishes the open request and gives the conversation back."""
    h.now += timedelta(minutes=minutes)
    (request,) = h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id, status="pending"))
    request.status, request.resolved_at, request.resolution_note = "resolved", h.now, "ملاحظة خاصة بالفريق"
    request.source = source or request.source
    if wrote:
        h.db.add(
            Message(
                workspace_id=h.c.workspace_id, conversation_id=h.c.id, sender_type="staff", direction="outbound",
                delivery_status="delivered", content=wrote, created_at=h.now - timedelta(minutes=5),
            )
        )
    h.c.ownership_changed_at = h.now - timedelta(seconds=1)  # The handoff itself took the real clock.
    return_to_ai(h.c, now=h.now)
    h.db.commit()
    return request


@pytest.fixture
def returned(booking_chat):
    h = booking_chat
    asked = with_args(handoff(), category="booking_exception", reason="العميلة عايزة تنقل ميعاد البوتوكس")
    assert h.send("ممكن أنقل ميعادي؟", asked) == "handoff"
    return h


def test_the_model_knows_who_wrote_and_what_is_finished(returned):
    h = returned
    closes(h, wrote="اتنقل ليوم الحد يا فندم.")
    context = seen_after(h, "يعني اتنقل خلاص؟")
    ours, theirs = [item for item in context["messages"] if item["direction"] == "outbound"]
    assert "from" not in ours and theirs["from"] == "reception" and theirs["text"] == "اتنقل ليوم الحد يا فندم."
    assert all("from" not in item for item in context["messages"] if item["direction"] == "inbound")
    assert context["closed_request"] == {
        "category": "booking_exception",
        "reason": "العميلة عايزة تنقل ميعاد البوتوكس",
        "closed_at": "2026-12-14T13:00",
        "finished": True,
    }
    # The staff note is private, and nothing else of the request is given.
    assert "ملاحظة خاصة" not in str(context)


def test_an_open_request_is_not_called_finished(booking_chat):
    assert seen_after(booking_chat, "صباح الخير")["closed_request"] is None


def test_only_the_newest_finished_request_counts(returned):
    h = returned
    closes(h)
    again = with_args(handoff(), category="payment", reason="العميلة بتسأل على اللي فاضل عليها")
    assert h.send("وفاضل عليا كام؟", again) == "handoff"
    closes(h)
    assert seen_after(h, "شكرًا")["closed_request"]["category"] == "payment"


def test_a_reason_that_staff_wrote_stays_with_staff(returned):
    closes(returned, source="staff")
    closed = seen_after(returned, "أهلًا")["closed_request"]
    assert closed["reason"] is None and closed["category"] == "booking_exception"


def test_the_model_is_told_not_to_hand_a_finished_request_over_again():
    line = rule("context.closed_request is the last request that left reception")
    assert "do not hand the same thing over again" in line and "when the tool shows that it was not done" in line
    assert "from=reception" in rule("context.messages is the conversation so far")


# ------------------------------------------------------------- a visit for one other person


NOTE = "الميعاد لنادية"


@pytest.mark.parametrize("language,label", [("ar", "ملاحظة للاستقبال"), ("en", "Note for reception")])
def test_the_customer_sees_the_note_that_reception_reads(booking_chat, language, label):
    h = booking_chat
    if language == "en":
        english(h)
    _booking_task(h)
    plan = with_args(_booking_plan_call(h), customer_note=NOTE)
    assert h.send("ده لماما نادية", plan, shows) == "ok"
    lines = h.sink.messages[-1].split("\n")
    assert f"{label}: {NOTE}" in lines and lines.index(f"{label}: {NOTE}") == len(lines) - 2
    assert _latest_booking_proposal(h).terms["customer_note"] == NOTE


def shows(ctx, results):
    return Reply("التفاصيل:\n{{proposal}}", proposal_ref=results[-1]["data"]["proposal"]["proposal_ref"])


def test_a_visit_with_several_services_shows_its_note(multi_chat):  # noqa: F811
    h = multi_chat
    _task(h, HYDRA)
    assert h.send("الاتنين لماما", _plan(h, _items(h, HYDRA, FACE), note=NOTE), shows) == "ok"
    assert f"\nملاحظة للاستقبال: {NOTE}\n" in h.sink.messages[-1]


def test_a_booking_without_a_note_looks_as_before(booking_chat):
    h = booking_chat
    _booking_task(h)
    assert h.send("كمّلي", _booking_plan_call(h), shows) == "ok"
    assert "ملاحظة" not in h.sink.messages[-1]


@pytest.mark.parametrize("note", ["السعر 500 جنيه", "الميعاد لنادية {{price}}", "patient_note لنادية"])
def test_a_note_never_carries_what_the_reply_itself_may_not(booking_chat, note):
    """The model writes the note, so it is no way around the rule on numbers."""
    h = booking_chat
    _booking_task(h)
    assert h.send("ده لماما", with_args(_booking_plan_call(h), customer_note=note), shows) == "ok"
    assert "ملاحظة" not in h.sink.messages[-1] and "500" not in h.sink.messages[-1]


def test_a_note_holds_no_reference(booking_chat):
    h = booking_chat
    _booking_task(h)
    note = f"الميعاد لنادية ({h.item['service_ref']})"
    assert h.send("ده لماما", with_args(_booking_plan_call(h), customer_note=note), shows) == "ok"
    assert "service_" not in _latest_booking_proposal(h).terms["customer_note"]
    assert "ملاحظة للاستقبال: الميعاد لنادية" in h.sink.messages[-1]


def test_the_model_asks_whose_visit_it_is():
    line = rule("When the visit is for somebody else")
    assert "ask for that person's name" in line and "customer_note" in line and "own record" in line


# ------------------------------------------------------------- what the handoff says


def test_the_handoff_line_answers_no_question():
    assert HANDOFF_AR == "هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."


@pytest.mark.parametrize("language", ["ar", "en"])
def test_no_common_doctor_says_why(multi_chat, language):  # noqa: F811
    h = multi_chat
    if language == "en":
        english(h)
    _task(h)
    assert h.send("الاتنين مع بعض", _plan(h, _items(h, "laser-hair-removal", BOTOX))) == "blocked"
    why = {
        "ar": f"مفيش في الفرع ده دكتور واحد بيعمل الخدمات دي كلها في زيارة واحدة. {HOLD}",
        "en": f"No single doctor at this branch does all of these services in one visit. {HOLD_EN}",
    }[language]
    assert h.sink.messages[-1] == why


def test_services_that_share_no_visit_say_why(multi_chat):  # noqa: F811
    h = multi_chat
    _task(h, HYDRA)
    h.db.scalars(select(Service).filter_by(workspace_id=h.c.workspace_id, slug=FACE)).one().operational_category = "slimming"
    h.db.commit()
    assert h.send("الاتنين مع بعض", _plan(h, _items(h, HYDRA, FACE))) == "blocked"
    assert h.sink.messages[-1] == f"الخدمات دي ما بتتحجزش مع بعض في ميعاد واحد. {HOLD}"


def test_any_other_stop_gives_no_reason(booking_chat):
    h = booking_chat
    assert h.send("ينفع؟", Reply("السعر 500"), Reply("السعر 500")) == "blocked"
    assert h.sink.messages[-1] == HOLD


# ------------------------------------------------------------- what several services cost together


def amount(h, *slugs):
    rows = h.db.scalars(select(Service).where(Service.workspace_id == h.c.workspace_id, Service.slug.in_(slugs)))
    return sum(row.price_minor for row in rows) // 100


def test_the_total_is_the_sum_of_the_listed_prices(multi_chat):  # noqa: F811
    h = multi_chat
    asked = Reply("الأسعار:\n{{price}}\nيعني الإجمالي {{total}}.", claims("price", 0) + claims("total", 0))
    assert h.send("الاتنين بكام على بعض؟", together(h, HYDRA, FACE), asked) == "ok", h.run.calls
    expected = str(amount(h, HYDRA, FACE)).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    assert h.sink.messages[-1].endswith(f"يعني الإجمالي {expected} جنيه.")


def test_the_total_in_english(multi_chat):  # noqa: F811
    h = multi_chat
    english(h)
    assert h.send("both?", together(h, HYDRA, FACE), Reply("Together: {{total}}", claims("total", 0))) == "ok"
    assert h.sink.messages[-1] == f"Together: {amount(h, HYDRA, FACE)} EGP"


def test_the_total_equals_the_total_of_the_proposal(multi_chat):  # noqa: F811
    """The same visit has one sum, before the details are shown and in them. The package counts in neither."""
    h = multi_chat
    package = _new_package(h)
    package.service_id = h.db.scalar(select(Service.id).filter_by(workspace_id=h.c.workspace_id, slug=HYDRA))
    h.db.commit()
    _task(h, HYDRA)
    assert h.send("على بعض؟", together(h, HYDRA, FACE), Reply("الإجمالي {{total}}", claims("total", 0))) == "ok", h.run.calls
    said = h.sink.messages[-1]
    proposal = _display(h, _items(h, HYDRA, FACE))
    due = str(proposal.terms["customer_due_minor"] // 100).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    assert said == f"الإجمالي {due} جنيه للخدمات غير المغطاة بباقة"
    assert f"إجمالي الخدمات غير المغطاة بباقة: {due} جنيه" in h.sink.messages[-1]


def test_one_service_has_a_price_and_no_total(multi_chat):  # noqa: F811
    h = multi_chat
    reason = refusal_reason(h, together(h, HYDRA), Reply("الإجمالي {{total}}", claims("total", 0)))
    assert "one quote with every service once" in reason


def test_two_quotes_are_not_added_up(multi_chat):  # noqa: F811
    h = multi_chat
    apart = [together(h, HYDRA), together(h, FACE)]
    reason = refusal_reason(h, *apart, Reply("الإجمالي {{total}}", claims("total", 0, 1)))
    assert "Claim total" in reason


@pytest.mark.parametrize("kind", ["price", "total"])
def test_one_service_on_several_devices_names_the_claim_that_fits(booking_chat, kind):
    h = booking_chat
    wrong = Reply("الأسعار:\n{{" + kind + "}}", claims(kind, 0))
    assert "use {{device_options}}" in refusal_reason(h, with_args(h.quote, items=[h.item, h.item]), wrong)


# ------------------------------------------------------------- «بعد ٦» includes ٦


def free(h, kind, hour):
    """The free windows of Thursday around an hour of the evening."""
    found = []
    asked = {"kind": kind, "anchor": {"kind": "exact", "hour": hour, "minute": 0, "period": "pm"}}

    def look(ctx, results):
        found.extend(results[0]["data"]["dynamic_windows"])
        return OK

    assert h.send("في إيه فاضي؟", day(h, "2026-12-17", asked), look) == "ok"
    return found


def test_after_an_hour_starts_at_that_hour(booking_chat):
    assert free(booking_chat, "after", 6)[0]["start_local"] == "18:00"


def test_before_an_hour_leaves_that_hour_out(booking_chat):
    h = booking_chat
    seen = []

    def look(ctx, results):
        seen.append(results[0]["data"]["exact_slot"])
        return OK

    last = free(h, "before", 6)[-1]
    exact = {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"}
    assert h.send("و٦ بالظبط؟", availability(h, exact), look) == "ok"
    # 18:00 is free. "Before 6" still ends with a session that started earlier than that.
    assert seen[0]["local_start"] == "18:00"
    end = datetime(2026, 12, 17, 18, tzinfo=UTC) + timedelta(minutes=seen[0]["duration_minutes"])
    assert last["end_local"] < f"{end:%H:%M}"


# ------------------------------------------------------------- Franco with English words


def test_franco_is_answered_in_arabic_whatever_stands_beside_it():
    line = rule("Default to natural Egyptian Arabic")
    assert "is Arabizi, whatever English words stand beside them" in line
    assert "Use English when the customer writes in or explicitly requests English." in line


def test_no_live_message_became_an_example():
    assert "laser full body" not in INSTRUCTIONS
