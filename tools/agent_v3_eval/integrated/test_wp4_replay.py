"""Synthetic call tapes only. Exercise the real pilot driver, runtime and rollback."""

from unittest.mock import patch

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, FakeModel, Reply
from app.core.config import settings
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated.seed import isolated
from tools.agent_v3_eval.integrated.test_w1 import SEARCH, _reply_to_execution, handoff


SCOPE_RESET_ACCEPTANCE_PENDING = pytest.mark.skip(
    reason=(
        "This replay suite consumes the historical 8-tool W2 manifest and package "
        "auto-use expectations. WP-ACCEPTANCE must migrate the runner, graders and "
        "24-case scope-reset manifest before it can run."
    )
)


def tape(runner, approval):
    db = runner.db
    case = runner.case_record["case_id"]
    turn = runner.turn_index + 1
    if approval:
        proposal = runner.latest_proposal()

        def execute(ctx, results):
            inbound = db.scalars(
                select(pilot.Message)
                .filter_by(conversation_id=runner.conversation.id, direction="inbound")
                .order_by(pilot.Message.created_at.desc())
            ).first()
            return Call(
                "execute_proposal",
                {
                    "proposal_ref": ref("proposal", proposal),
                    "approval_message_ref": ref("message", inbound),
                },
            )

        return FakeModel(execute, _reply_to_execution)
    if case.startswith("HANDOFF") and turn == 1:
        return FakeModel(handoff())
    ask = FakeModel(Reply("Can you clarify?"))
    if case.startswith(("P14", "HANDOFF")):
        return ask
    branch = db.scalars(
        select(pilot.Branch).filter_by(
            workspace_id=runner.workspace.id, code=pilot.BRANCH_CODE
        )
    ).one()
    service = db.scalars(
        select(pilot.Service).filter_by(
            workspace_id=runner.workspace.id, slug=pilot.SERVICE_SLUG
        )
    ).one()
    item = {"service_ref": ref("service", service), "doctor_ref": None, "device_ref": None}
    base = {"branch_ref": ref("branch", branch)}
    if case.startswith(("P01", "P04-INQUIRY")):
        return FakeModel(
            SEARCH,
            Call("quote_services", dict(**base, items=[item])),
            Reply("{{price}}", (Claim("price", 1, "{{price}}"),)),
        )
    plan_turn = (
        3 if case.startswith("SHORT") else 2 if case.startswith("P12-BOTH") else 1
    )
    corrected = case.startswith("CORRECTION") and turn == 2
    if turn != plan_turn and not corrected:
        return ask
    base.update(
        requested_date=pilot.PILOT_BOOKING_DATE.isoformat(),
        requested_time="21:00" if corrected else "20:00",
    )
    find = Call("find_availability", dict(**item, **base, date_range=None))
    plan = Call(
        "plan_booking",
        dict(
            **base,
            customer_note=None,
            service_items=[
                {
                    "service_ref": item["service_ref"],
                    "device_ref": None,
                    "doctor_preference_ref": None,
                    "coverage_choice": "auto",
                    "package_ref": None,
                }
            ],
        ),
    )

    def display(ctx, results):
        proposal = db.scalars(
            select(pilot.V3BookingProposal)
            .filter_by(
                conversation_id=runner.conversation.id, status="ready_for_approval"
            )
            .order_by(pilot.V3BookingProposal.created_at.desc())
        ).first()
        return Reply("{{proposal}}", proposal_ref=ref("proposal", proposal))

    return FakeModel(find, plan, display)


@pytest.mark.parametrize(
    "case", pilot.load_manifest()["cases"], ids=lambda c: c["case_id"]
)
@SCOPE_RESET_ACCEPTANCE_PENDING
def test_offline_pilot(case, monkeypatch):
    engine = create_engine(settings.database_url)
    isolated(engine)
    original = pilot.LiveConversation.send_turn

    def replay(self, customer_text, *, explicit_approval=False):
        with patch.object(
            pilot, "MuseGateway", return_value=tape(self, explicit_approval)
        ):
            return original(self, customer_text, explicit_approval=explicit_approval)

    try:
        with Session(engine) as db:
            workspace = db.scalars(select(pilot.Workspace).filter_by(slug="w1-a")).one()
            monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
            monkeypatch.setattr(settings, "agent_v3_clinics", (str(workspace.id),))
        monkeypatch.setattr(pilot.LiveConversation, "send_turn", replay)
        guard = pilot.SpendGuard("1.00", max_requests=240)
        record = pilot.run_case(engine, guard, case)
        assert record["mechanical_result"] == "completed_for_human_review", (
            record.get("failure_class"),
            record.get("mechanical_failures"),
            record["critical_failures"],
            record.get("runtime_call_traces"),
        )
        if case["case_id"] in {"BOOKING-EN", "REFUSAL-EN"}:
            assert record["db_assertions"]["package_terms_intact"]
            assert record["db_assertions"]["displayed_coverage_matches"]
            assert record["db_assertions"]["reservation_matches_appointment"]
            assert record["package_usage_delta"] == int(case["case_id"] == "BOOKING-EN")
        assert guard.snapshot()["settled_requests"] == 0
    finally:
        engine.dispose()
