"""What a real model sends, with customers' real wording and real orders of calls.

Runs 51182944401 and 51192097032 stopped on differences between the backend and
its own instructions. The older tapes used exact catalog names, HH:MM and one
order of calls, so they never met them. FakeModel scripts the answers here too:
these tests prove what the backend supplies and accepts, not how the model understands.
"""

from uuid import uuid4

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.agent_v3.tasks import Task, Update
from app.models.branch import Branch
from app.models.patient import Patient
from app.models.service import Service
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_multi_service import (
    DATE,
    _items,
    _latest,
    _plan,
    _proposals,
)
from tools.agent_v3_eval.integrated.test_text03_authority import integrate
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE_TEMPLATE,
    _appointment_count,
    _booking_plan_call,
    availability,
    exact,
    handoff,
    handoff_count,
)

EIGHT_PM = exact(8, "pm")
OK = Reply("تمام.")


def price(source):
    return Reply(PRICE_TEMPLATE, (Claim("price", source, "{{price}}"),))


def show(ctx, results):
    assert results[-1]["outcome"] == "ok", results[-1]
    return Reply("{{proposal}}", proposal_ref=results[-1]["data"]["proposal"]["proposal_ref"])


def with_args(call, **changes):
    return Call(call.name, {**call.arguments, **changes})


def clinic_rows(h, model, **filters):
    return h.db.scalars(select(model).filter_by(workspace_id=h.c.workspace_id, is_active=True, **filters)).all()


# ----------------------------------------------------- the clinic's names reach the model


@pytest.mark.parametrize(
    "customer",
    ["بكام جلسة الهيدرافيشل؟", "How much is a HydraFacial session?", "el hydrafacial bkam?"],
)
def test_the_model_can_match_a_name_the_customer_wrote_differently(chat, customer):
    def quote(ctx, results):
        (key,) = [key for key, name in ctx["catalog"]["services"].items() if name == "هيدرافيشل"]
        (branch,) = [key for key, name in ctx["catalog"]["branches"].items() if name == "فرع مدينة نصر"]
        assert key == ref("service", clinic_rows(chat, Service, slug="hydrafacial")[0])
        item = {"service_ref": key, "device_ref": None, "doctor_ref": None}
        return with_args(chat.quote, branch_ref=branch, items=[item])

    assert chat.send(customer, quote, price(0)) == "ok"
    assert chat.sink.messages == ["الجلسة بـ١٨٠٠ جنيه"]


def test_the_catalog_holds_every_active_name_of_this_clinic_only(booking_chat):
    h = booking_chat
    hidden = clinic_rows(h, Service, slug="botox")[0]
    hidden.is_active = False
    h.db.commit()
    seen = {}

    def look(ctx, results):
        seen.update(ctx["catalog"])
        return OK

    assert h.send("عندكم إيه؟", look) == "ok"
    assert seen["services"] == {ref("service", row): row.name for row in clinic_rows(h, Service)}
    assert seen["branches"] == {ref("branch", row): row.name for row in clinic_rows(h, Branch)}
    assert ref("service", hidden) not in seen["services"]
    foreign = h.db.scalars(select(Service).where(Service.workspace_id != h.c.workspace_id)).all()
    assert foreign and not {ref("service", row) for row in foreign} & set(seen["services"])
    assert "أحمد محمود" in seen["doctors"].values() and "devices" in seen
    assert seen["search_only"] == []


def test_a_long_list_is_left_out_whole_and_says_so(booking_chat):
    h = booking_chat
    sample = clinic_rows(h, Service, slug="hydrafacial")[0]
    h.db.add_all(
        Service(
            workspace_id=h.c.workspace_id,
            name=f"خدمة تجريبية طويلة الاسم رقم {number}",
            slug=f"long-{number}-{uuid4().hex[:6]}",
            operational_category=sample.operational_category,
            duration_minutes=30,
            price_minor=1000,
        )
        for number in range(200)
    )
    h.db.commit()

    def look(ctx, results):
        # A partial list would read as complete, so there is none.
        assert "services" not in ctx["catalog"]
        assert ctx["catalog"]["search_only"] == ["services"]
        assert len(ctx["catalog"]["branches"]) == len(clinic_rows(h, Branch))
        return Call("search_clinic_knowledge", {"query": "هيدرافيشل", "topic": "services", "limit": 5})

    def found(ctx, results):
        assert results[0]["data"]["items"][0]["ref"] == ref("service", sample)
        return OK

    assert h.send("بكام الهيدرافيشل؟", look, found) == "ok"


def test_an_external_catalog_is_not_shown_from_the_local_copy(booking_chat):
    h = booking_chat
    integrate(h, mode="external_api", adapter="prototype_external", config={"prototype_dataset": {}})

    def look(ctx, results):
        assert ctx["catalog"] == {"search_only": ["services", "devices", "doctors", "branches"]}
        return OK

    assert h.send("عندكم إيه؟", look) == "ok"


@pytest.mark.parametrize("topic", ["branches", "general", None])
def test_a_branch_is_found_under_its_own_topic(booking_chat, topic):
    call = Call("search_clinic_knowledge", {"query": "مدينة نصر", "topic": topic, "limit": 5})
    items = gate(booking_chat).execute(call)["data"]["items"]
    assert [(row["kind"], row["ref"]) for row in items] == [("branch", booking_chat.base["branch_ref"])]


def test_a_missing_service_does_not_become_a_similar_one(booking_chat):
    """RD-11 and KN-06."""
    call = Call("search_clinic_knowledge", {"query": "حقن السالمون", "topic": "services", "limit": 5})
    assert gate(booking_chat).execute(call)["data"]["items"] == []


def test_the_model_gets_the_clinic_date_and_two_weeks_of_days(chat):
    """L44 of run 52205336912: Wednesday was worked out from today's weekday and became Thursday."""
    chat.now = chat.now.replace(hour=22, minute=30)  # Half past midnight in Cairo, the next day.

    def look(ctx, results):
        days = ctx["now"].pop("days")
        assert ctx["now"] == {"local": "2026-12-15T00:30", "timezone": "Africa/Cairo"}
        # Today is first, and the same weekday comes once more.
        assert (days[0], days[1], days[7], len(days)) == (
            "Tuesday التلات 2026-12-15", "Wednesday الأربع 2026-12-16", "Tuesday التلات 2026-12-22", 14,
        )
        assert sorted(day.split()[0] for day in days[:7]) == sorted(day.split()[0] for day in days[7:])
        return OK

    assert chat.send("صباح الخير", look) == "ok"


# ------------------------------------------------- from the exact lookup to the proposal


def _single(h, order):
    doctor = lambda results: results[0]["data"]["exact_slot"]["doctor_ref"]
    spoken, plan = availability(h, EIGHT_PM), _booking_plan_call(h)
    relative = with_args(spoken, requested_date={"kind": "relative", "offset_days": 3})
    named = lambda ctx, results: with_args(
        plan, service_items=[{**plan.arguments["service_items"][0], "doctor_preference_ref": doctor(results)}]
    )
    return {
        "typed_clock": [spoken, plan],
        "typed_clock_in_both": [spoken, with_args(plan, requested_time=EIGHT_PM)],
        "quote_between": [spoken, h.quote, plan],
        "relative_date": [relative, plan],
        "repeats_the_found_doctor": [spoken, named],
        "corrected_in_the_same_turn": [availability(h, exact(7, "pm")), spoken, plan],
        "planned_the_old_time_first": [
            availability(h, exact(7, "pm")), with_args(plan, requested_time="19:00"), spoken, plan,
        ],
    }[order]


@pytest.mark.parametrize(
    "order",
    [
        "typed_clock", "typed_clock_in_both", "quote_between", "relative_date", "repeats_the_found_doctor",
        "corrected_in_the_same_turn", "planned_the_old_time_first",
    ],
)
def test_every_documented_order_reaches_the_proposal(booking_chat, order):
    h = booking_chat
    before = _appointment_count(h)
    assert h.send("احجزيلي ليزر الخميس الساعة ٨ بالليل", *_single(h, order), show) == "ok", h.run.calls
    # Only the proposal for the last time can still be confirmed.
    (terms,) = [row.terms for row in _proposals(h) if row.status == "ready_for_approval"]
    assert (terms["local_date"], terms["local_time"]) == ("2026-12-17", "20:00")
    # One open task, and nothing is booked before the button.
    tasks = h.db.scalars(select(Task.status).filter_by(conversation_id=h.c.id)).all()
    assert tasks == ["open"]
    assert _appointment_count(h) == before
    assert h.click() == "ok"
    assert _appointment_count(h) == before + 1


@pytest.mark.parametrize("planned", ["11:00", exact(11, "am")])
def test_two_services_follow_the_order_of_the_instructions(booking_chat, planned):
    h = booking_chat
    items = _items(h, "hydrafacial", "deep-facial-cleansing")
    lookup = with_args(
        availability(h, exact(11, "am")), service_ref=items[0]["service_ref"], requested_date=DATE,
    )
    quoted = [{"service_ref": item["service_ref"], "device_ref": None, "doctor_ref": None} for item in items]
    quote = with_args(h.quote, items=quoted, requested_date=DATE, requested_time="11:00")
    plan = with_args(_plan(h, items), requested_time=planned)
    assert h.send("هيدرافيشل وتنظيف بشرة الأربع ١١ الصبح", lookup, quote, plan, show) == "ok", h.run.calls
    assert len(_latest(h).terms["items"]) == 2


@pytest.mark.parametrize(
    "changes",
    [{"requested_time": "19:00"}, {"requested_date": "2026-12-20"}, {"branch_ref": "other"}],
    ids=["time", "date", "branch"],
)
def test_a_plan_that_differs_from_the_lookup_is_still_refused(booking_chat, changes):
    h = booking_chat
    if "branch_ref" in changes:
        (other, *_) = [row for row in clinic_rows(h, Branch) if row.id != h.branch.id]
        changes = {"branch_ref": ref("branch", other)}
    plan = with_args(_booking_plan_call(h), **changes)
    h.send("احجزيلي ليزر الخميس الساعة ٨ بالليل", availability(h, EIGHT_PM), plan, OK)
    assert h.run.calls[1]["result"] == "needs_clarification"
    assert _proposals(h) == []


def test_an_unstated_period_is_never_guessed_in_a_plan(booking_chat):
    h = booking_chat
    items = _items(h, "hydrafacial", "deep-facial-cleansing")
    lookup = with_args(
        availability(h, exact(11, "am")), service_ref=items[0]["service_ref"], requested_date=DATE,
    )
    plan = with_args(_plan(h, items), requested_time=exact(11))
    assert h.send("الأربع الساعة ١١", lookup, plan, OK) == "ok"
    assert h.run.calls[1]["result"] == "needs_clarification"
    assert _proposals(h) == []


def test_a_quote_reads_the_spoken_clock_and_never_guesses_its_period(booking_chat):
    def quote(clock):
        call = with_args(booking_chat.quote, requested_date=DATE, requested_time=clock)
        return gate(booking_chat).execute(call)

    resolved = quote("11:00")["data"]["quotes"]
    assert quote(exact(11, "am"))["data"]["quotes"] == resolved
    assert resolved[0]["package_coverage"] != "unknown"
    # Coverage could depend on the hour, so no price is shown for half a clock.
    unstated = quote(exact(11))
    assert unstated["outcome"] == "needs_clarification" and unstated["data"] is None
    assert unstated["error"]["code"] == "exact_date_and_time_required"


# ---------------------------------------------------- one correction, never one free pass


def test_an_invented_reference_can_be_corrected(chat):
    invented = with_args(chat.quote, items=[{**chat.item, "service_ref": "service_hydrafacial"}])

    def corrected(ctx, results):
        assert results[0]["error"]["code"] == "reference_not_found" and results[0]["data"] is None
        return chat.quote

    assert chat.send("بكام؟", invented, corrected, price(1)) == "ok"
    assert [call["result"] for call in chat.run.calls] == ["not_found", "ok"]


def test_a_rejected_reply_may_fetch_its_missing_evidence_once(chat):
    guess = Reply("الجلسة بـ 1500 جنيه")

    def fetch(ctx, results):
        assert "call the tool" in ctx["grounding_rejection_reason"]
        return chat.quote

    assert chat.send("بكام؟", guess, fetch, price(0)) == "ok"
    assert chat.sink.messages == ["الجلسة بـ١٥٠٠ جنيه"]
    wrong = Reply("الجلسة بـ 1400 جنيه")
    assert chat.send("متأكدة؟", wrong, chat.quote, wrong, price(0)) == "blocked"
    chat.handoffs = 1
    assert not any(price in chat.sink.messages[-1] for price in ("1400", "١٤٠٠"))


@pytest.mark.parametrize(
    "update",
    [Update(source=0), Update(source=7), Update(source=1, task_ref="task_unknown"), Update(source=1, status="paused")],
    ids=["not_a_lookup", "no_such_result", "unknown_task", "nothing_to_pause"],
)
def test_an_unusable_update_does_not_cost_the_customer_the_answer(booking_chat, update):
    h = booking_chat
    free = Reply("متاح الساعة {{time}}", (Claim("time", 1, "{{time}}"),), update)
    assert h.send("متاح الخميس ٨ بالليل؟", h.quote, availability(h, EIGHT_PM), free) == "ok"
    assert h.sink.messages == ["متاح الساعة ٢٠:٠٠"]
    assert h.db.scalars(select(Task).filter_by(conversation_id=h.c.id)).all() == []


def test_an_update_beside_a_proposal_does_not_retire_its_button(booking_chat):
    h = booking_chat
    before = _appointment_count(h)

    def show_with_update(ctx, results):
        shown = show(ctx, results)
        return Reply(shown.text, update=Update(source=0), proposal_ref=shown.proposal_ref)

    assert h.send("احجزيلي", availability(h, EIGHT_PM), _booking_plan_call(h), show_with_update) == "ok"
    assert h.click() == "ok"
    assert _appointment_count(h) == before + 1


def test_a_wrong_link_does_not_cost_the_customer_the_handoff(chat):
    assert chat.send("عايزة أكلم حد", handoff("appointment_unknown")) == "handoff"
    chat.handoffs = 1
    assert handoff_count(chat) == 1


def test_an_english_reply_states_the_price_in_english(booking_chat):
    h = booking_chat
    h.db.get(Patient, h.c.patient_id).preferred_language = "en"
    h.db.commit()
    assert h.send("How much?", h.quote, Reply("One session is {{price}}.", (Claim("price", 0, "{{price}}"),))) == "ok"
    assert h.sink.messages == ["One session is 1500 EGP."]
