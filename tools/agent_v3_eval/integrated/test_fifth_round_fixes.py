"""What live run 52381277465 showed, with cases that are not its conversations.

FakeModel and a scripted provider write the answers. So these tests prove what the backend accepts,
refuses, finds and shows, and not how Muse will use it.
"""

import json
from datetime import UTC, datetime, time, timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import MuseGateway, Reply
from app.models.patient_package import PatientPackage
from app.models.service import Service
from app.models.working_hours import BranchWorkingHour
from sqlalchemy import select

from tools.agent_v3_eval.integrated import ConversationRunner
from tools.agent_v3_eval.integrated.spend_guard import SpendGuard
from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_second_round_fixes import claims, day
from tools.agent_v3_eval.integrated.test_second_try import called, replied
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import OK
from tools.agent_v3_eval.integrated.test_w1 import availability, both

THURSDAY = "2026-12-17"

# ------------------------------------------------------------- a clinic name that holds a digit


def named(h, service="HIFU 4D للوجه", branch="فرع 6 أكتوبر"):
    h.db.scalars(select(Service).filter_by(workspace_id=h.c.workspace_id, slug="laser-hair-removal")).one().name = service
    h.branch.name = branch
    h.db.commit()


@pytest.mark.parametrize(
    "text",
    [
        "جلسة HIFU 4D للوجه موجودة عندنا",
        "أيوه، الـ4D موجود",  # Shortened, with the article.
        "hifu 4d موجود",
        "موجودة في فرع 6 أكتوبر",
        "موجودة في فرع ٦ أكتوبر",
    ],
)
def test_the_clinics_own_names_may_hold_a_digit(booking_chat, text):
    h = booking_chat
    named(h)
    assert h.send("عندكم إيه؟", Reply(text)) == "ok"
    assert h.sink.messages[-1] == text


@pytest.mark.parametrize(
    "text",
    [
        "جلسة HIFU 5D موجودة",
        "جلسة HIFU 14D موجودة",
        "جلسة HIFU 4DX موجودة",
        "الجلسة 4 دقايق",
        "ميعادك الساعة 6",
        "ميعادك يوم 6 أكتوبر",  # Part of a name, and a date by itself.
        "موجودة في فرع 60 أكتوبر",
        "جلسة 4D بـ 900",
        "جلسة 4D بتسعميت جنيه",
    ],
)
def test_a_number_beside_a_name_is_still_a_value(booking_chat, text):
    h = booking_chat
    named(h)
    assert h.send("عندكم إيه؟", Reply(text), Reply(text)) == "blocked"


def test_a_name_that_the_clinic_does_not_have_is_no_excuse(booking_chat):
    text = "جلسة HIFU 4D موجودة"
    assert booking_chat.send("عندكم إيه؟", Reply(text), Reply(text)) == "blocked"


@pytest.mark.parametrize(
    "name,text",
    [
        ("6", "ميعادك 6"),
        ("6 جلسات", "فاضل لك 6 جلسات"),
        ("ليزر 6", "ميعاد الليزر 6"),
        ("6 أكتوبر", "ميعادك يوم 6 أكتوبر"),
        ("6جلسات ليزر", "فاضل لك 6جلسات ليزر"),
        # Not at the edge, and still a count or a length by itself.
        ("باقة 6جلسات ليزر", "فاضل لك 6جلسات"),
        ("مساج 30min للوجه", "الجلسة 30min"),
    ],
)
def test_a_name_never_excuses_a_count(booking_chat, name, text):
    h = booking_chat
    named(h, service=name)
    assert h.send("عندكم إيه؟", Reply(text), Reply(text)) == "blocked"


def test_a_package_of_a_patient_is_not_a_name_of_the_clinic(booking_chat):
    h = booking_chat
    h.db.scalars(select(PatientPackage).filter_by(workspace_id=h.c.workspace_id)).first().name = "باقة 12 جلسة ليزر"
    h.db.commit()
    text = "عندك باقة 12 جلسة ليزر"
    assert h.send("عندي باقة؟", Reply(text), Reply(text)) == "blocked"


# ------------------------------------------------------------- a turn of many small steps


def test_nine_prices_read_one_by_one_reach_the_customer(chat, monkeypatch):
    """The answer is the tenth request. The byte limit is set so that a few steps would reach it."""
    h = chat
    monkeypatch.setattr(MuseGateway, "assert_isolated_eval_environment", lambda _self: None)
    services = h.db.scalars(
        select(Service)
        .filter_by(workspace_id=h.c.workspace_id, is_active=True, requires_laser_device=False)
        .order_by(Service.slug)
        .limit(9)
    ).all()
    assert len(services) == 9
    prices = [{"kind": "price", "source": source, "placeholder": "{{price}}"} for source in range(9)]
    answers = [
        *(
            called(with_args(h.quote, items=[{**h.item, "service_ref": ref("service", service)}]), number)
            for number, service in enumerate(services)
        ),
        replied("الأسعار:\n{{price}}", *prices),
    ]
    sizes = []

    def transport(payload):
        sizes.append(MuseGateway._size(payload))
        if len(sizes) == 1:
            gateway.max_input_tokens = sizes[0] + 2_000
        return answers.pop(0)

    gateway = MuseGateway(SpendGuard("1.00"), transport=transport, max_input_tokens=80_000)
    h.replay = lambda _model: ConversationRunner.replay(h, gateway)
    assert h.send("ممكن قايمة الأسعار؟") == "ok"
    assert len(sizes) == 10 and sizes[-1] > gateway.max_input_tokens
    for service in services:
        assert service.name in h.sink.messages[-1]


# ------------------------------------------------------------- from an hour to an hour


def clock(hour, period="pm"):
    return {"kind": "exact", "hour": hour, "minute": 0, "period": period}


def from_to(first, last, period="pm"):
    return {"kind": "between", "start": clock(first, period), "end": clock(last, period)}


def looked(h, *calls):
    """The results that the model reads for these lookups."""
    found = []

    def look(ctx, results):
        found.extend(results)
        return OK

    assert h.send("في إيه فاضي؟", *calls, look) == "ok"
    return found


@pytest.mark.parametrize("period", ["pm", "unspecified"])
def test_a_range_starts_at_its_first_hour_and_its_last_start_is_its_end(booking_chat, period):
    """BL-A33. A session may start at the end itself, so it can end later than that."""
    h = booking_chat
    ranged, at_end, after = looked(
        h,
        day(h, THURSDAY, from_to(6, 8, period)),
        availability(h, clock(8)),
        day(h, THURSDAY, {"kind": "after", "anchor": clock(6)}),
    )
    windows = ranged["data"]["dynamic_windows"]
    assert windows[0]["start_local"] == after["data"]["dynamic_windows"][0]["start_local"] == "18:00"
    slot = at_end["data"]["exact_slot"]
    assert slot["local_start"] == "20:00"
    end = datetime(2026, 12, 17, 20, tzinfo=UTC) + timedelta(minutes=slot["duration_minutes"])
    assert windows[-1]["end_local"] == f"{end:%H:%M}" < after["data"]["dynamic_windows"][-1]["end_local"]


def test_the_customer_reads_only_the_hours_of_the_range(booking_chat):
    h = booking_chat
    found = Reply("المتاح:\n{{window}}", claims("window", 0))
    ranged = day(h, THURSDAY, from_to(6, 8))
    windows = looked(h, ranged)[0]["data"]["dynamic_windows"]
    assert h.send("فاضية من ٦ لـ ٨", ranged, found) == "ok"
    shown = h.sink.messages[-1].translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    spans = "، ".join(f"{window['start_local']}–{window['end_local']}" for window in windows)
    assert shown.splitlines()[1] == f"الخميس 17/12/2026: {spans}"
    assert "نهاية كل فترة هي آخر وقت تخلص فيه الجلسة." in shown


def test_a_range_that_fits_the_morning_and_the_evening_is_asked_about(booking_chat):
    h = booking_chat
    both(h)  # The branch opens at eight that day.
    question = Reply("{{clarification}}", claims("clarification", 0))
    assert h.send("فاضية من ٨ لـ ١٠", day(h, THURSDAY, from_to(8, 10, "unspecified")), question) == "ok"
    assert h.sink.messages[-1] == "حضرتك قصدك الساعة ٨ الصبح ولا ٨ بالليل؟"


def test_a_range_is_read_for_each_day(booking_chat):
    h = booking_chat
    row = h.db.scalars(select(BranchWorkingHour).filter_by(branch_id=h.branch.id, weekday=4)).one()
    row.start_time = time(19)
    h.db.commit()
    dates = {"start_date": THURSDAY, "end_date": "2026-12-18", "max_days": 2, "cursor": None}
    call = with_args(availability(h, from_to(6, 8)), requested_date=None, date_range=dates)
    starts = {}
    for window in looked(h, call)[0]["data"]["dynamic_windows"]:
        starts.setdefault(window["local_date"], window["start_local"])
    assert starts[THURSDAY] == "18:00" and starts.get("2026-12-18", "19:00") >= "19:00"


def test_a_range_with_nothing_free_says_which_days_were_checked(booking_chat):
    h = booking_chat
    dates = {"start_date": THURSDAY, "end_date": "2026-12-18", "max_days": 2, "cursor": None}
    late = {"kind": "between", "start": clock(1, "am"), "end": clock(3, "am")}
    call = with_args(availability(h, late), date_range=dates)
    assert h.send("ينفع؟", call, Reply("للأسف:\n{{window}}", claims("window", 0))) == "ok"
    line = h.sink.messages[-1].splitlines()[1]
    assert line.startswith("من الخميس ١٧/١٢/٢٠٢٦ لحد الجمعة ١٨/١٢/٢٠٢٦")
    assert line.endswith("مفيش مواعيد فاضية في الوقت المطلوب")


def test_a_range_needs_a_branch_like_every_hour(booking_chat):
    h = booking_chat
    (result,) = looked(h, with_args(availability(h, from_to(6, 8)), branch_ref=None))
    assert result["error"]["code"] == "branch_required"
    json.dumps(result)
