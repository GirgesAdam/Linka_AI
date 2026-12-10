"""Synthetic, in-memory live-model checks; never uses real clinic data or writes."""
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage

from app.services.agent_v2.state import BookingTaskState
from app.services.agent_v2.state_rules import booking_commercial_basis_key
from app.services.agent_v2.stateful_test_harness import run_v2_stateful_fixture_turn
from app.services.agent_v2.test_harness import V2FixtureEnvironment

TZ = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 12, 10, 12, tzinfo=TZ)
A = "synthetic-underarm"
B = "synthetic-bikini"
BRANCH = "synthetic-branch"
DOCTOR = "synthetic-doctor"
C = "synthetic-dermatology"
DERM_DOCTOR = "synthetic-derm-doctor"
EXPECTED = {A: "candela", B: "deka"}


def fixture(*, compound=False, same_device=False):
    def service(sid, name, key, label, price, minutes):
        return {
            "id": sid, "name": name, "operational_category": "laser",
            "requires_laser_device": True, "currency": "EGP",
            "duration_minutes": minutes, "laser_devices": [{
                "device_key": key, "device_name": label, "configured": True,
                "price_minor": price, "currency": "EGP", "duration_minutes": minutes,
            }],
        }

    second_device_key = "candela" if same_device else "deka"
    second_device_name = "Candela" if same_device else "Deka"
    catalog = {
        "services": [
            service(A, "Underarm", "candela", "Candela", 30000, 15),
            service(B, "Bikini", second_device_key, second_device_name, 47000, 30),
        ],
        "doctors": [{"id": DOCTOR, "name": "Dr. Test", "service_ids": [A, B],
                     "branch_ids": [BRANCH]}],
        "branches": [{
            "id": BRANCH, "name": "Test Branch",
            "working_hours": [{"weekday": day, "start": "08:00", "end": "22:00"}
                              for day in range(7)],
        }],
        "appointments": [],
    }
    slot = {
        "service_id": B, "branch_id": BRANCH, "doctor_id": DOCTOR,
        "device_key": second_device_key, "laser_device_key": second_device_key,
        "laser_device_name": second_device_name,
        "start_local": "2026-12-11T20:00:00+02:00", "start_time_24h": "20:00",
        "start_at": "2026-12-11T20:00:00+02:00", "end_at": "2026-12-11T20:30:00+02:00",
        "doctor_name": "Dr. Test", "branch_name": "Test Branch",
        "duration_minutes": 30, "price_minor": 47000, "currency": "EGP",
    }
    slots = [slot]
    if compound:
        catalog["services"].append({
            "id": C, "name": "Dermatology", "operational_category": "dermatology",
            "requires_laser_device": False, "duration_minutes": 20,
            "price_minor": 20000, "currency": "EGP",
        })
        catalog["doctors"].append({"id": DERM_DOCTOR, "name": "Dr. Skin",
                                   "service_ids": [C], "branch_ids": [BRANCH]})
        slots.append({
            **slot, "service_id": C, "doctor_id": DERM_DOCTOR, "doctor_name": "Dr. Skin",
            "device_key": None, "laser_device_key": None, "laser_device_name": None,
            "start_at": "2026-12-11T20:30:00+02:00", "start_local": "2026-12-11T20:30:00+02:00",
            "start_time_24h": "20:30", "end_at": "2026-12-11T20:50:00+02:00",
            "duration_minutes": 20, "price_minor": 20000,
        })
    return V2FixtureEnvironment(catalog=catalog, slots=slots)


def run(message, *, name, history=None, previous=None, compound=False):
    messages = list(history or []) + [HumanMessage(content=message)]
    result = run_v2_stateful_fixture_turn(
        history=messages, local_now=NOW, env=fixture(compound=compound),
        active_task=previous.active_task if previous else None,
        recent_read_context=previous.recent_read_context if previous else None,
        availability_reference_context=previous.availability_reference_context if previous else None,
        simulate_writes=True, turn_id=name,
    )
    print(name, result.understanding.model_dump_json(), flush=True)
    print("clock period hints:", [
        op.entities.time.spoken_period_hint for op in result.understanding.operations
        if op.entities.time is not None
    ], flush=True)
    print("reply:", result.reply, flush=True)
    print("traces:", [(t.operation_type, t.read_kinds, t.simulated_write, t.outcome.status)
                      for t in result.traces], flush=True)
    if isinstance(result.active_task, BookingTaskState):
        print("state:", result.active_task.status, result.active_task.service_device_keys, flush=True)
    return result, messages + [AIMessage(content=result.reply)]


def main():
    price, _ = run(
        "عايزة أعرف سعر الاندر ارم على كانديلا والبيكيني على ديكا في نفس الجلسة، السعر بس مش حجز",
        name="pricing",
    )
    assert all(t.simulated_write is None for t in price.traces), "pricing must not book"
    assert any("service_catalog_set" in t.read_kinds for t in price.traces), "missing combined price read"
    assert price.active_task is None, "pricing created a booking task"
    # Check verified commercial facts, not just a plausible generated message.
    variants = [
        variant
        for outcome in price.outcomes
        for variant in (outcome.facts.get("visit_price") or {}).get("variants", [])
    ]
    assert len(variants) == 1 and variants[0].get("total_price") == "770.00 EGP", variants

    first, history = run(
        "عايزة احجز اندر ارم على كانديلا وبيكيني على ديكا في نفس الجلسة مع Dr. Test في Test Branch",
        name="booking-start",
    )
    assert isinstance(first.active_task, BookingTaskState), "booking task missing"
    assert first.active_task.service_device_keys == EXPECTED, "service/device choice lost"
    assert first.active_task.constraints.service_id == B
    assert first.active_task.derived.commercial_basis_presented_key == booking_commercial_basis_key(first.active_task)
    assert all(t.simulated_write is None for t in first.traces)

    completed, history = run(
        "احجزي يوم الجمعة 11 ديسمبر 2026 الساعة 8 بالليل",
        name="booking-complete", history=history, previous=first,
    )
    writes = [t.simulated_write for t in completed.traces if t.simulated_write is not None]
    if not writes:
        assert isinstance(completed.active_task, BookingTaskState)
        assert completed.active_task.status == "awaiting_confirmation"
        proposal = completed.active_task.proposal
        assert proposal is not None
        assert proposal.additional_service_device_keys == {A: "candela"}
        assert proposal.main_service_id == B and proposal.device_key == "deka"
        assert proposal.start_at.astimezone(TZ).isoformat() == "2026-12-11T20:00:00+02:00"
        completed, _ = run(
            "أيوه أكدي الحجز",
            name="booking-confirm", history=history, previous=completed,
        )
        writes = [t.simulated_write for t in completed.traces if t.simulated_write is not None]
    assert writes == ["booking_proposal"], writes
    assert completed.active_task is None
    outcomes = [outcome for outcome in completed.outcomes if outcome.status == "completed"]
    assert len(outcomes) == 1
    assert outcomes[0].facts.get("service_name") == "Underarm (Candela) + Bikini (Deka)", outcomes[0].facts
    assert outcomes[0].facts.get("start_local") == "2026-12-11T20:00:00+02:00"
    for label in ("Underarm", "Bikini", "Candela", "Deka"):
        assert label.casefold() in completed.reply.casefold(), completed.reply
    print("INDEPENDENT DEVICE LIVE REVIEW PASSED", flush=True)
    compound_review()


def compound_review():
    first, history = run(
        "عايزة احجز Underarm على Candela و Bikini على Deka في نفس جلسة الليزر مع Dr. Test، وبعدها كشف Dermatology مع Dr. Skin في نفس الزيارة في Test Branch",
        name="compound-start", compound=True,
    )
    assert all(t.simulated_write is None for t in first.traces)
    task = first.active_task
    assert isinstance(task, BookingTaskState) and task.grouped is not None, task
    assert set(task.requested_service_ids) == {A, B, C}
    assert task.service_device_keys == EXPECTED
    assert task.proposal is None and not task.write_authorization.authorized
    second, history = run(
        "يوم الجمعة 11 ديسمبر 2026 الساعة 20:00",
        name="compound-anchor", compound=True, history=history, previous=first,
    )
    assert all(t.simulated_write is None for t in second.traces)
    task = second.active_task
    assert isinstance(task, BookingTaskState) and task.proposal is not None, task
    assert task.status == "awaiting_confirmation"
    proposal = task.proposal
    assert set(proposal.service_ids) == {A, B, C}
    assert len(proposal.visits) == 2
    assert proposal.visits[0].main_service_id == B
    assert proposal.visits[0].additional_service_device_keys == {A: "candela"}
    assert proposal.visits[0].start_at.astimezone(TZ).isoformat() == "2026-12-11T20:00:00+02:00"
    assert proposal.visits[1].main_service_id == C
    assert proposal.visits[1].start_at.astimezone(TZ).isoformat() == "2026-12-11T20:30:00+02:00"
    completed, _ = run(
        "أيوه أكدي الحجز كله زي ما هو",
        name="compound-confirm", compound=True, history=history, previous=second,
    )
    assert [t.simulated_write for t in completed.traces if t.simulated_write] == ["booking_proposal"]
    assert completed.active_task is None
    assert any(o.status == "completed" for o in completed.outcomes)
    for label in ("Underarm", "Bikini", "Dermatology", "Candela", "Deka", "Dr. Test", "Dr. Skin", "8:30"):
        assert label.casefold() in completed.reply.casefold(), completed.reply
    confirmed = completed.outcomes[-1].facts["confirmed_visits"]
    assert [v["doctor_name"] for v in confirmed] == ["Dr. Test", "Dr. Skin"]
    assert [v["start_local"] for v in confirmed] == [
        "2026-12-11T20:00:00+02:00", "2026-12-11T20:30:00+02:00",
    ]
    print("COMPOUND DEVICE LIVE REVIEW PASSED", flush=True)


if __name__ == "__main__":
    main()
