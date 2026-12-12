from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.integrations.clinic.base import (
    CancelAppointmentRequest,
    ClinicAdapter,
    ClinicCapabilities,
    ClinicCapability,
    ClinicCapabilityNotSupported,
    ConfirmAppointmentRequest,
    CreateAppointmentRequest,
    RescheduleAppointmentRequest,
)


class _ReadOnlyAdapter(ClinicAdapter):
    @property
    def capabilities(self) -> ClinicCapabilities:
        return ClinicCapabilities(frozenset({ClinicCapability.CATALOG_READ}))

    def build_catalog(self):
        return {"services": [], "branches": [], "doctors": []}

    def get_availability(self, request):
        raise NotImplementedError

    def get_patient_appointments(self, request):
        raise NotImplementedError


def test_unsupported_write_capability_is_blocked_at_adapter_boundary() -> None:
    adapter = _ReadOnlyAdapter()
    start = datetime(2026, 8, 25, 16, 0, tzinfo=UTC)

    with pytest.raises(ClinicCapabilityNotSupported):
        adapter.create_appointment(
            CreateAppointmentRequest(
                patient_id="PAT-1",
                branch_id="BR-1",
                service_id="SVC-1",
                doctor_id="DR-1",
                start_at=start,
                operation_id="RUN-1",
            )
        )

    with pytest.raises(ClinicCapabilityNotSupported):
        adapter.cancel_appointment(
            CancelAppointmentRequest(
                patient_id="PAT-1",
                appointment_id="BOOKING-99",
                operation_id="RUN-1",
            )
        )


def test_lifecycle_request_ids_are_source_agnostic_strings() -> None:
    start = datetime(2026, 8, 25, 16, 0, tzinfo=UTC)
    create = CreateAppointmentRequest(
        patient_id="EXCEL-PATIENT-7",
        branch_id="BR-TAGAMO3",
        service_id="LASER-FACE",
        doctor_id="DR-SARA-17",
        start_at=start,
        operation_id="wa-msg-991",
    )
    confirm = ConfirmAppointmentRequest(
        patient_id=create.patient_id,
        appointment_id="BOOKING-443",
        operation_id=create.operation_id,
    )
    cancel = CancelAppointmentRequest(
        patient_id=create.patient_id,
        appointment_id=confirm.appointment_id,
        operation_id=create.operation_id,
        reason="customer_requested",
    )
    reschedule = RescheduleAppointmentRequest(
        patient_id=create.patient_id,
        appointment_id=confirm.appointment_id,
        start_at=start + timedelta(days=1),
        operation_id=create.operation_id,
        branch_id="BR-ZAYED",
        doctor_id="DR-OMAR-2",
    )

    assert create.patient_id == "EXCEL-PATIENT-7"
    assert create.doctor_id == "DR-SARA-17"
    assert confirm.appointment_id == "BOOKING-443"
    assert cancel.appointment_id == "BOOKING-443"
    assert reschedule.branch_id == "BR-ZAYED"
    assert reschedule.doctor_id == "DR-OMAR-2"






def test_native_adapter_owns_lifecycle_policy_and_native_history() -> None:
    backend = Path(__file__).resolve().parent.parent
    adapter_source = (
        backend / "app/integrations/clinic/tia_database.py"
    ).read_text(encoding="utf-8")

    assert "def create_appointment(" in adapter_source
    assert "def confirm_appointment(" in adapter_source
    assert "def cancel_appointment(" in adapter_source
    assert "def reschedule_appointment(" in adapter_source
    assert "find_exact_slot(" in adapter_source
    assert "initial_confirmation_decision(" in adapter_source
    assert "AppointmentStatusHistory(" in adapter_source
    assert "Lead.status.notin_" in adapter_source
    assert "ClinicActionRequiresHuman(" in adapter_source
