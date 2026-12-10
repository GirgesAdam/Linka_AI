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
EXPECTED = {A: "candela", B: "deka"}


def fixture():
    def service(sid, name, key, label, price, minutes):
        return {
            "id": sid, "name": name, "operational_category": "laser",
            "requires_laser_device": True, "currency": "EGP",
            "duration_minutes": minutes, "laser_devices": [{
                "device_key": key, "device_name": label, "configured": True,
                "price_minor": price, "currency": "EGP", "duration_minutes": minutes,
            }],
        }

    catalog = {
        "services": [
            service(A, "Underarm", "candela", "Candela", 30000, 15),
            service(B, "Bikini", "deka", "Deka", 47000, 30),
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
        "device_key": "deka", "laser_device_key": "deka", "laser_device_name": "Deka",
        "start_local": "2026-12-11T20:00:00+02:00", "start_time_24h": "20:00",
        "start_at": "2026-12-11T20:00:00+02:00", "end_at": "2026-12-11T20:30:00+02:00",
        "doctor_name": "Dr. Test", "branch_name": "Test Branch",
        "duration_minutes": 30, "price_minor": 47000, "currency": "EGP",
    }
    return V2FixtureEnvironment(catalog=catalog, slots=[slot])


def run(message, *, name, history=None, previous=None):
    messages = list(history or []) + [HumanMessage(content=message)]
    result = run_v2_stateful_fixture_turn(
        history=messages, local_now=NOW, env=fixture(),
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


if __name__ == "__main__":
    main()
