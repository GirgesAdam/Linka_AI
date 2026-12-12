from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AgentV3TurnEnvelope(BaseModel):
    """Trusted, workspace-scoped envelope created by backend ingress."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_id: UUID
    patient_id: UUID
    conversation_id: UUID
    inbound_message_id: UUID
    channel: str = Field(min_length=1, max_length=40)
    received_at: datetime
    customer_text: str = Field(min_length=1, max_length=4000)


class AgentV3Entities(BaseModel):
    """Language-level references only; never database identifiers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    service_query: str | None = Field(default=None, max_length=160)
    doctor_query: str | None = Field(default=None, max_length=160)
    branch_query: str | None = Field(default=None, max_length=160)
    device_query: str | None = Field(default=None, max_length=160)
    requested_date_text: str | None = Field(default=None, max_length=120)
    requested_time_text: str | None = Field(default=None, max_length=120)
    appointment_reference_text: str | None = Field(default=None, max_length=160)


class AgentV3Interpretation(BaseModel):
    """Strict model output. It expresses intent, never authorization or execution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: Literal[
        "greeting",
        "service_information",
        "pricing_information",
        "availability_search",
        "booking_request",
        "reschedule_request",
        "cancellation_request",
        "attendance_confirmation",
        "handoff_request",
        "unclear",
        "other",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    entities: AgentV3Entities = Field(default_factory=AgentV3Entities)
    needs_clarification: bool = False
    clarification_reason: str | None = Field(default=None, max_length=500)
    ambiguities: list[str] = Field(default_factory=list, max_length=8)
