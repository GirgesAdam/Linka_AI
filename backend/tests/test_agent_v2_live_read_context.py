from __future__ import annotations

from types import SimpleNamespace

from app.services.agent_v2.live_chat import (
    _availability_reference_context_from_turn,
    _verified_read_context_from_turn,
)
from app.services.agent_v2.orchestrator import _completed_package_ids_by_service


def _turn(*, steps: list[object], outcomes: list[object] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        plan=SimpleNamespace(steps=steps),
        outcomes=list(outcomes or []),
        traces=[],
        active_task=None,
    )


def test_branch_clarification_persists_pending_availability_scope() -> None:
    step = SimpleNamespace(
        operation_type="availability",
        disposition="clarify",
        clarification_field="branch",
        write_intent=None,
        reads=[],
        facts={
            "service_id": "service-underarm",
            "requested_service_ids": ["service-underarm", "service-bikini"],
            "doctor_id": "doctor-sarah",
            "date": {"date": "2026-12-14"},
            "time": {"mode": "after", "start_time": "19:00"},
            "branch_resolution_reason": "multiple_compatible_branches",
            "_verified_candidate_refs": ["B1", "B2"],
        },
    )

    context = _verified_read_context_from_turn(None, workspace=None, turn=_turn(steps=[step]))

    assert context is not None
    assert context["operation_type"] == "availability"
    assert context["status"] == "needs_branch"
    assert context["service_id"] == "service-underarm"
    assert context["requested_service_ids"] == ["service-underarm", "service-bikini"]
    assert context["doctor_id"] == "doctor-sarah"
    assert context["date"] == {"date": "2026-12-14"}
    assert context["time"] == {"mode": "after", "start_time": "19:00"}
    assert context["branch_candidate_refs"] == ["B1", "B2"]


def test_successful_availability_read_preserves_branch_id() -> None:
    step = SimpleNamespace(
        operation_type="availability",
        disposition="read",
        write_intent=None,
        operation_index=0,
        reads=[SimpleNamespace(kind="availability", parameters={})],
        facts={
            "service_id": "service-underarm",
            "doctor_id": "doctor-sarah",
            "branch_id": "branch-nasr-city",
            "date": {"date": "2026-12-14"},
            "time": {"mode": "after", "start_time": "19:00"},
        },
    )

    context = _verified_read_context_from_turn(None, workspace=None, turn=_turn(steps=[step]))

    assert context is not None
    assert context["branch_id"] == "branch-nasr-city"
    assert context["date"] == {"date": "2026-12-14"}


def test_availability_reference_context_preserves_branch_id() -> None:
    turn = _turn(
        steps=[],
        outcomes=[SimpleNamespace(status="answered", response_goal="present_availability", facts={})],
    )
    verified_read_context = {
        "operation_type": "availability",
        "service_id": "service-underarm",
        "branch_id": "branch-nasr-city",
        "date": {"date": "2026-12-14"},
        "availability_reference_options": [
            {"option_ref": "A1", "label": "7:00 PM", "concrete": True}
        ],
        "availability_reference_total_count": 1,
        "availability_reference_has_more": False,
    }

    context = _availability_reference_context_from_turn(
        turn,
        previous_context=None,
        verified_read_context=verified_read_context,
    )

    assert context is not None
    assert context["branch_id"] == "branch-nasr-city"
    assert context["service_id"] == "service-underarm"



def test_completed_package_mapping_uses_only_unambiguous_service_packages() -> None:
    context = {
        "package_actions": [
            {"service_id": "service-a", "patient_package_id": "package-a"},
            {"service_id": "service-b", "patient_package_id": "package-b1"},
            {"service_id": "service-b", "patient_package_id": "package-b2"},
            {"service_id": None, "patient_package_id": "package-without-service"},
        ]
    }

    assert _completed_package_ids_by_service(context) == {
        "service-a": "package-a",
    }
