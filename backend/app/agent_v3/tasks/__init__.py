"""Only validated availability requests may supply W1 booking constraints."""

from datetime import timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposal
from app.models.agent_v3_task import Task


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    goal: Literal["booking"] = "booking"
    status: Literal["open", "paused", "completed"] = "open"
    source: int = Field(ge=0)
    task_ref: str | None = None


def load_tasks(db, c, now):
    rows = db.scalars(
        select(Task)
        .where(
            Task.workspace_id == c.workspace_id,
            Task.conversation_id == c.id,
            Task.status.in_(("open", "paused", "expired")),
        )
        .order_by(Task.last_activity.desc())
    ).all()
    ttl = timedelta(hours=settings.agent_v3_task_ttl_hours)
    expired = [
        row
        for row in rows
        if row.status != "expired" and now - row.last_activity >= ttl
    ]
    return rows, expired


def _pause_other_open_tasks(db, c, *, keep_task_id, now):
    other_tasks = db.scalars(
        select(Task)
        .where(
            Task.workspace_id == c.workspace_id,
            Task.conversation_id == c.id,
            Task.status == "open",
        )
        .with_for_update()
    ).all()
    for other in other_tasks:
        if keep_task_id is not None and other.id == keep_task_id:
            continue
        other.status = "paused"
        other.last_activity = now
        proposals = db.scalars(
            select(V3BookingProposal)
            .where(
                V3BookingProposal.workspace_id == c.workspace_id,
                V3BookingProposal.conversation_id == c.id,
                V3BookingProposal.task_id == other.id,
                V3BookingProposal.status == "ready_for_approval",
            )
            .with_for_update()
        ).all()
        for existing in proposals:
            existing.status = "superseded"
            existing.superseded_at = now


def valid_update(proposal, active, requests):
    """Whether the update points at a verified lookup of this turn and a known task."""
    if proposal.source >= len(requests):
        return False
    name, _args, result = requests[proposal.source]
    if name != "find_availability" or result["outcome"] not in {
        "ok",
        "needs_choice",
        "needs_clarification",
        "not_available",
    }:
        return False
    return proposal.status == "open" if proposal.task_ref is None else proposal.task_ref in active


def apply_update(db, c, proposal, active, requests, now):
    if not valid_update(proposal, active, requests):
        raise ValueError("invalid task update")
    _name, args, _result = requests[proposal.source]
    if proposal.task_ref is not None:
        task = active[proposal.task_ref]
        if proposal.status == "open":
            _pause_other_open_tasks(db, c, keep_task_id=task.id, now=now)
    else:
        _pause_other_open_tasks(db, c, keep_task_id=None, now=now)
        task = Task(workspace_id=c.workspace_id, conversation_id=c.id, goal=proposal.goal)
        db.add(task)
    new_entities = {k: v for k, v in args.items() if k.endswith("_ref") and v is not None}
    new_constraints = {
        k: args[k]
        for k in ("requested_date", "requested_time", "date_range")
        if args[k] is not None
    }
    # Retain scoped selections across corrections to another service. Only
    # validated availability inputs may supply choices, never model metadata.
    if task.id is not None and task.entities.get("branch_ref") == new_entities.get("branch_ref"):
        choices = dict(task.constraints.get("device_choices", {}))
        declines = set(task.constraints.get("declined_package_services", []))
        previous = task.entities.get("service_ref")
        if previous and task.entities.get("device_ref"):
            choices[previous] = task.entities["device_ref"]
        if previous and task.constraints.get("package_device_declined"):
            declines.add(previous)
        current = new_entities.get("service_ref")
        if args.get("package_device_declined"):
            choices.pop(current, None)
        elif current in choices and not new_entities.get("device_ref"):
            new_entities["device_ref"] = choices[current]
        if new_entities.get("device_ref"):
            declines.discard(current)
        choices.pop(current, None)
        if choices:
            new_constraints["device_choices"] = choices
        if declines:
            new_constraints["declined_package_services"] = sorted(declines)
    if args.get("package_device_declined") or (
        task.id is not None
        and task.constraints.get("package_device_declined")
        and task.entities.get("service_ref") == new_entities.get("service_ref")
    ):
        # BL-A13: remember the decline so planning never re-offers that device.
        new_constraints["package_device_declined"] = True
    if (
        task.id is not None
        and (
            task.entities != new_entities
            or task.constraints != new_constraints
            or task.status != proposal.status
        )
    ):
        active_proposals = db.scalars(
            select(V3BookingProposal)
            .where(
                V3BookingProposal.workspace_id == c.workspace_id,
                V3BookingProposal.conversation_id == c.id,
                V3BookingProposal.task_id == task.id,
                V3BookingProposal.status == "ready_for_approval",
            )
            .with_for_update()
        ).all()
        for existing in active_proposals:
            existing.status = "superseded"
            existing.superseded_at = now
    task.status = proposal.status
    task.last_activity = now
    task.entities = new_entities
    task.constraints = new_constraints
    return task
