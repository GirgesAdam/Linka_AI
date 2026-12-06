from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from app.services import staff_appointment_edits as edits
from app.services.booking import SlotCandidate


class _Db:
    def __init__(self, *, package_device_key: str | None = None) -> None:
        self.flush_count = 0
        self.package_device_key = package_device_key

    def flush(self) -> None:
        self.flush_count += 1

    def scalars(self, _stmt):
        return SimpleNamespace(all=lambda: [])

    def scalar(self, _stmt):
        if self.package_device_key is None:
            raise AssertionError("unexpected scalar lookup")
        return SimpleNamespace(laser_device_key=self.package_device_key)


def _appointment(*, service_id, package_backed: bool = True):
    start = datetime.now(UTC) + timedelta(days=2)
    return SimpleNamespace(
        id=uuid4(),
        workspace_id=uuid4(),
        status="confirmed",
        branch_id=uuid4(),
        doctor_id=uuid4(),
        service_id=service_id,
        start_at=start,
        end_at=start + timedelta(minutes=30),
        busy_start_at=start,
        busy_end_at=start + timedelta(minutes=30),
        duration_minutes=30,
        price_minor=100_000,
        currency="EGP",
        laser_device_key="candela_gentle" if package_backed else None,
        laser_device_name="Candela Gentle" if package_backed else None,
        patient_package_id=uuid4() if package_backed else None,
        billing_context="package_prepaid" if package_backed else "standard",
        package_external_id="PKG-1" if package_backed else None,
    )


def test_staff_service_change_releases_old_package_and_reprices(monkeypatch) -> None:
    old_service_id = uuid4()
    new_service_id = uuid4()
    appointment = _appointment(service_id=old_service_id, package_backed=True)
    workspace = SimpleNamespace(id=appointment.workspace_id)
    db = _Db()
    new_slot = SlotCandidate(
        branch_id=appointment.branch_id,
        doctor_id=appointment.doctor_id,
        service_id=new_service_id,
        start_at=appointment.start_at,
        end_at=appointment.start_at + timedelta(minutes=60),
        busy_start_at=appointment.start_at,
        busy_end_at=appointment.start_at + timedelta(minutes=60),
        duration_minutes=60,
        price_minor=250_000,
        currency="EGP",
        laser_device_key=None,
        laser_device_name=None,
    )
    released: list[str] = []
    refreshed: list[set] = []

    monkeypatch.setattr(edits, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(
        edits,
        "_validated_slot_for_existing_appointment",
        lambda *args, **kwargs: new_slot,
    )
    monkeypatch.setattr(
        edits,
        "release_package_usage",
        lambda *args, **kwargs: released.append(kwargs["reason"]),
    )
    monkeypatch.setattr(
        edits,
        "refresh_appointment_payment_snapshots",
        lambda *args, **kwargs: refreshed.append(kwargs["appointment_ids"]),
    )
    monkeypatch.setattr(edits, "record_activity_event", lambda *args, **kwargs: None)

    result = edits.change_appointment_service(
        db,
        workspace=workspace,
        appointment_id=appointment.id,
        service_id=new_service_id,
        laser_device_key=None,
        changed_by_user_id=uuid4(),
    )

    assert result is appointment
    assert appointment.service_id == new_service_id
    assert appointment.duration_minutes == 30
    assert appointment.end_at == appointment.start_at + timedelta(minutes=30)
    assert appointment.busy_end_at == appointment.start_at + timedelta(minutes=30)
    assert appointment.price_minor == 250_000
    assert appointment.patient_package_id is None
    assert appointment.billing_context == "standard"
    assert appointment.package_external_id is None
    assert released == ["staff_service_changed"]
    assert refreshed == [{appointment.id}]


def test_staff_device_change_releases_incompatible_device_package(monkeypatch) -> None:
    service_id = uuid4()
    appointment = _appointment(service_id=service_id, package_backed=True)
    workspace = SimpleNamespace(id=appointment.workspace_id)
    db = _Db(package_device_key="candela_gentle")
    new_slot = SlotCandidate(
        branch_id=appointment.branch_id,
        doctor_id=appointment.doctor_id,
        service_id=service_id,
        start_at=appointment.start_at,
        end_at=appointment.end_at,
        busy_start_at=appointment.busy_start_at,
        busy_end_at=appointment.busy_end_at,
        duration_minutes=appointment.duration_minutes,
        price_minor=120_000,
        currency="EGP",
        laser_device_key="prime_lase",
        laser_device_name="Prime Lase",
    )
    released: list[str] = []

    monkeypatch.setattr(edits, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(
        edits,
        "_validated_slot_for_existing_appointment",
        lambda *args, **kwargs: new_slot,
    )
    monkeypatch.setattr(
        edits,
        "release_package_usage",
        lambda *args, **kwargs: released.append(kwargs["reason"]),
    )
    monkeypatch.setattr(
        edits,
        "refresh_appointment_payment_snapshots",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(edits, "record_activity_event", lambda *args, **kwargs: None)

    edits.change_appointment_service(
        db,
        workspace=workspace,
        appointment_id=appointment.id,
        service_id=service_id,
        laser_device_key="prime_lase",
        changed_by_user_id=uuid4(),
    )

    assert appointment.patient_package_id is None
    assert appointment.billing_context == "standard"
    assert appointment.package_external_id is None
    assert appointment.laser_device_key == "prime_lase"
    assert released == ["staff_laser_device_changed"]



def test_staff_device_change_is_rejected_after_actual_pulse_usage(monkeypatch) -> None:
    service_id = uuid4()
    appointment = _appointment(service_id=service_id, package_backed=False)
    appointment.laser_device_key = "candela_gentle"
    appointment.laser_device_name = "Candela Gentle"
    appointment.laser_pulses_used = 1250
    monkeypatch.setattr(edits, "_locked_appointment", lambda *args, **kwargs: appointment)

    with pytest.raises(edits.StaffAppointmentEditError, match="after actual pulse usage"):
        edits.change_appointment_service(
            _Db(),
            workspace=SimpleNamespace(id=appointment.workspace_id),
            appointment_id=appointment.id,
            service_id=service_id,
            laser_device_key="prime_lase",
            changed_by_user_id=uuid4(),
        )


def test_completed_appointment_service_cannot_be_rewritten(monkeypatch) -> None:
    service_id = uuid4()
    appointment = _appointment(service_id=service_id, package_backed=False)
    appointment.status = "completed"
    monkeypatch.setattr(edits, "_locked_appointment", lambda *args, **kwargs: appointment)

    with pytest.raises(edits.StaffAppointmentEditError, match="pending, confirmed"):
        edits.change_appointment_service(
            _Db(),
            workspace=SimpleNamespace(id=appointment.workspace_id),
            appointment_id=appointment.id,
            service_id=uuid4(),
            laser_device_key=None,
            changed_by_user_id=uuid4(),
        )


def test_staff_service_change_can_use_explicit_compatible_doctor(monkeypatch) -> None:
    old_service_id = uuid4()
    new_service_id = uuid4()
    new_doctor_id = uuid4()
    appointment = _appointment(service_id=old_service_id, package_backed=False)
    workspace = SimpleNamespace(id=appointment.workspace_id)
    db = _Db()
    new_slot = SlotCandidate(
        branch_id=appointment.branch_id,
        doctor_id=new_doctor_id,
        service_id=new_service_id,
        start_at=appointment.start_at,
        end_at=appointment.start_at + timedelta(minutes=60),
        busy_start_at=appointment.start_at,
        busy_end_at=appointment.start_at + timedelta(minutes=60),
        duration_minutes=60,
        price_minor=100_000,
        currency="EGP",
        laser_device_key="candela_gentle",
        laser_device_name="Candela Gentle",
    )
    validated: list[UUID] = []

    monkeypatch.setattr(edits, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(
        edits,
        "_validated_slot_for_existing_appointment",
        lambda *args, **kwargs: validated.append(kwargs["doctor_id"]) or new_slot,
    )
    monkeypatch.setattr(edits, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None)
    monkeypatch.setattr(edits, "record_activity_event", lambda *args, **kwargs: None)

    edits.change_appointment_service(
        db,
        workspace=workspace,
        appointment_id=appointment.id,
        service_id=new_service_id,
        doctor_id=new_doctor_id,
        laser_device_key="candela_gentle",
        changed_by_user_id=uuid4(),
    )

    assert validated == [new_doctor_id]
    assert appointment.doctor_id == new_doctor_id
    assert appointment.duration_minutes == 30
    assert appointment.end_at == appointment.start_at + timedelta(minutes=30)
    assert appointment.service_id == new_service_id


def test_manual_time_change_validates_with_original_duration_and_buffers(monkeypatch) -> None:
    appointment = _appointment(service_id=uuid4(), package_backed=False)
    appointment.busy_start_at = appointment.start_at - timedelta(minutes=5)
    appointment.busy_end_at = appointment.end_at + timedelta(minutes=10)
    workspace = SimpleNamespace(id=appointment.workspace_id)
    target_start = appointment.start_at + timedelta(days=1, hours=1)
    branch = SimpleNamespace(
        id=appointment.branch_id,
        workspace_id=workspace.id,
        is_active=True,
        timezone="UTC",
    )
    captured = {}
    target_slot = SlotCandidate(
        branch_id=appointment.branch_id,
        doctor_id=uuid4(),
        service_id=appointment.service_id,
        start_at=target_start,
        end_at=target_start + timedelta(minutes=30),
        busy_start_at=target_start - timedelta(minutes=5),
        busy_end_at=target_start + timedelta(minutes=40),
        duration_minutes=30,
        price_minor=appointment.price_minor,
        currency=appointment.currency,
        laser_device_key=None,
        laser_device_name=None,
    )

    class BranchDb:
        def scalar(self, _stmt):
            return branch

    def fake_availability(**kwargs):
        captured.update(kwargs)
        return "UTC", [target_slot]

    monkeypatch.setattr(edits, "resolve_timezone", lambda *_args, **_kwargs: UTC)
    monkeypatch.setattr(edits, "calculate_availability", fake_availability)
    monkeypatch.setattr(
        edits, "_ensure_operational_category_available", lambda *args, **kwargs: None
    )

    result = edits._validated_slot_for_existing_appointment(
        BranchDb(),
        workspace=workspace,
        appointment=appointment,
        service_id=appointment.service_id,
        doctor_id=target_slot.doctor_id,
        laser_device_key=None,
        requested_start_at=target_start,
    )

    assert captured["duration_override_minutes"] == 30
    assert captured["busy_before_override"] == timedelta(minutes=5)
    assert captured["busy_after_override"] == timedelta(minutes=10)
    assert result.duration_minutes == 30
    assert result.end_at == target_start + timedelta(minutes=30)
    assert result.busy_start_at == target_start - timedelta(minutes=5)
    assert result.busy_end_at == target_start + timedelta(minutes=40)
