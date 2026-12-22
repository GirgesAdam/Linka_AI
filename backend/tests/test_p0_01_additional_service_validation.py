from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import appointment_operations
from app.services import staff_appointment_edits as staff_edits
from app.services.appointment_commerce import (
    AppointmentCommerceError,
    ensure_no_appointment_product_lines_before_rescheduling,
    validate_additional_services_for_primary_change,
)
from app.services.booking import SlotCandidate


class _Result:
    def __init__(self, values):
        self._values = values

    def all(self):
        return self._values


class _ValidationDb:
    def __init__(self, *, lines, scalar_values=()):
        self.lines = lines
        self.scalar_values = iter(scalar_values)

    def scalars(self, _statement):
        return _Result(self.lines)

    def scalar(self, _statement):
        return next(self.scalar_values)


def _line(*, service_id=None, currency="EGP", device="candela_gentle"):
    return SimpleNamespace(
        id=uuid4(),
        service_id=service_id or uuid4(),
        currency=currency,
        laser_device_key=device,
    )


def _service(service_id, *, category="laser", requires_device=True):
    return SimpleNamespace(
        id=service_id,
        operational_category=category,
        requires_laser_device=requires_device,
    )


def _validate(db, line, *, primary_service_id=None, doctor_id=None, device="candela_gentle", currency="EGP"):
    validate_additional_services_for_primary_change(
        db,
        workspace_id=uuid4(),
        appointment_id=uuid4(),
        primary_service_id=primary_service_id or uuid4(),
        doctor_id=doctor_id or uuid4(),
        laser_device_key=device,
        currency=currency,
    )


def test_product_line_guard_rejects_rescheduling_when_products_exist():
    product_line_id = uuid4()
    db = _ValidationDb(lines=[], scalar_values=(product_line_id,))
    with pytest.raises(AppointmentCommerceError, match="product line items"):
        ensure_no_appointment_product_lines_before_rescheduling(
            db, workspace_id=uuid4(), appointment_id=uuid4()
        )


def test_product_line_guard_allows_rescheduling_without_products():
    db = _ValidationDb(lines=[], scalar_values=(None,))
    ensure_no_appointment_product_lines_before_rescheduling(
        db, workspace_id=uuid4(), appointment_id=uuid4()
    )


def test_internal_reschedule_rejects_product_lines_before_slot_lookup_or_mutation(monkeypatch):
    now = datetime.now(UTC)
    appointment = SimpleNamespace(
        id=uuid4(), status="confirmed", start_at=now + timedelta(days=2)
    )
    monkeypatch.setattr(
        appointment_operations, "_locked_appointment", lambda *_args, **_kwargs: appointment
    )
    monkeypatch.setattr(
        appointment_operations,
        "ensure_no_appointment_product_lines_before_rescheduling",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AppointmentCommerceError(
                "This appointment contains product line items that require staff review before rescheduling."
            )
        ),
    )
    monkeypatch.setattr(
        appointment_operations,
        "find_exact_slot",
        lambda *_args, **_kwargs: pytest.fail("slot lookup must not run after product-line rejection"),
    )

    with pytest.raises(appointment_operations.AppointmentOperationError, match="product line items"):
        appointment_operations.reschedule_appointment_operation(
            _ValidationDb(lines=[], scalar_values=(None,)),
            workspace=SimpleNamespace(id=uuid4()),
            appointment_id=appointment.id,
            requested_start_at=now + timedelta(days=3),
            changed_by_user_id=None,
            now=now,
        )

    assert appointment.status == "confirmed"


def test_primary_service_cannot_duplicate_existing_additional_service():
    line = _line()
    with pytest.raises(AppointmentCommerceError, match="already attached"):
        _validate(_ValidationDb(lines=[line]), line, primary_service_id=line.service_id)


def test_primary_service_rejects_additional_service_category_conflict():
    line = _line()
    primary = _service(uuid4(), category="laser")
    additional = _service(line.service_id, category="dermatology", requires_device=False)
    db = _ValidationDb(lines=[line], scalar_values=(primary, additional))
    with pytest.raises(AppointmentCommerceError, match="category"):
        _validate(db, line, primary_service_id=primary.id)


def test_primary_service_rejects_doctor_without_additional_service_assignment():
    line = _line()
    primary = _service(uuid4())
    additional = _service(line.service_id)
    db = _ValidationDb(lines=[line], scalar_values=(primary, additional, None))
    with pytest.raises(AppointmentCommerceError, match="doctor cannot perform"):
        _validate(db, line, primary_service_id=primary.id)


def test_primary_service_change_preserves_independent_additional_device():
    line = _line(device="candela_gentle")
    primary = _service(uuid4())
    additional = _service(line.service_id)
    db = _ValidationDb(lines=[line], scalar_values=(primary, additional, uuid4()))
    _validate(db, line, primary_service_id=primary.id, device="prime_lase")
    assert line.laser_device_key == "candela_gentle"


def test_primary_service_change_rejects_missing_additional_device():
    line = _line(device=None)
    primary = _service(uuid4())
    additional = _service(line.service_id)
    db = _ValidationDb(lines=[line], scalar_values=(primary, additional, uuid4()))
    with pytest.raises(AppointmentCommerceError, match="missing its laser device"):
        _validate(db, line, primary_service_id=primary.id, device="prime_lase")


def test_primary_service_rejects_currency_conflict():
    line = _line(currency="USD", device=None)
    primary = _service(uuid4(), category="dermatology", requires_device=False)
    additional = _service(line.service_id, category="dermatology", requires_device=False)
    db = _ValidationDb(lines=[line], scalar_values=(primary, additional, uuid4()))
    with pytest.raises(AppointmentCommerceError, match="currency"):
        _validate(db, line, primary_service_id=primary.id, device=None, currency="EGP")


def test_primary_service_validation_accepts_compatible_existing_additional_service():
    line = _line()
    primary = _service(uuid4())
    additional = _service(line.service_id)
    db = _ValidationDb(lines=[line], scalar_values=(primary, additional, uuid4()))
    _validate(db, line, primary_service_id=primary.id)


def test_staff_edit_rejection_happens_before_package_release_or_appointment_mutation(monkeypatch):
    appointment = SimpleNamespace(
        id=uuid4(),
        workspace_id=uuid4(),
        status="confirmed",
        branch_id=uuid4(),
        doctor_id=uuid4(),
        service_id=uuid4(),
        start_at=datetime.now(UTC) + timedelta(days=2),
        end_at=datetime.now(UTC) + timedelta(days=2, minutes=30),
        busy_start_at=datetime.now(UTC) + timedelta(days=2),
        busy_end_at=datetime.now(UTC) + timedelta(days=2, minutes=30),
        duration_minutes=30,
        price_minor=100_000,
        currency="EGP",
        laser_device_key=None,
        laser_device_name=None,
        patient_package_id=uuid4(),
        billing_context="package_prepaid",
        package_external_id="PKG-1",
    )
    slot = SlotCandidate(
        branch_id=appointment.branch_id,
        doctor_id=appointment.doctor_id,
        service_id=uuid4(),
        start_at=appointment.start_at,
        end_at=appointment.start_at + timedelta(minutes=60),
        busy_start_at=appointment.busy_start_at,
        busy_end_at=appointment.busy_end_at,
        duration_minutes=60,
        price_minor=250_000,
        currency="EGP",
        laser_device_key=None,
        laser_device_name=None,
    )
    original = (
        appointment.service_id,
        appointment.duration_minutes,
        appointment.price_minor,
        appointment.patient_package_id,
        appointment.billing_context,
    )
    released = []
    monkeypatch.setattr(staff_edits, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(staff_edits, "_validated_slot_for_existing_appointment", lambda *args, **kwargs: slot)
    monkeypatch.setattr(
        staff_edits,
        "validate_additional_services_for_primary_change",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AppointmentCommerceError("The proposed primary service is already attached as an additional service.")
        ),
    )
    monkeypatch.setattr(staff_edits, "release_package_usage", lambda *args, **kwargs: released.append(True))

    with pytest.raises(staff_edits.StaffAppointmentEditError, match="already attached"):
        staff_edits.change_appointment_service(
            SimpleNamespace(),
            workspace=SimpleNamespace(id=appointment.workspace_id),
            appointment_id=appointment.id,
            service_id=slot.service_id,
            laser_device_key=None,
            changed_by_user_id=uuid4(),
        )

    assert (
        appointment.service_id,
        appointment.duration_minutes,
        appointment.price_minor,
        appointment.patient_package_id,
        appointment.billing_context,
    ) == original
    assert released == []
