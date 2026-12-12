from pathlib import Path

from app.services.appointment_operations import service_change_requires_human


def test_unpaid_standard_booking_can_change_service() -> None:
    assert service_change_requires_human(
        payment_status="unknown",
        amount_paid_minor=None,
        billing_context="standard",
        patient_package_id=None,
        package_external_id=None,
        has_payment_allocation=False,
    ) is False
    assert service_change_requires_human(
        payment_status="unpaid",
        amount_paid_minor=0,
        billing_context="standard",
        patient_package_id=None,
        package_external_id=None,
        has_payment_allocation=False,
    ) is False


def test_paid_or_package_booking_service_change_requires_human() -> None:
    base = dict(
        payment_status="unknown",
        amount_paid_minor=None,
        billing_context="standard",
        patient_package_id=None,
        package_external_id=None,
        has_payment_allocation=False,
    )
    cases = [
        {"payment_status": "paid"},
        {"payment_status": "partial"},
        {"amount_paid_minor": 100},
        {"billing_context": "package_prepaid"},
        {"billing_context": "pulse_prepaid"},
        {"package_external_id": "PKG-1"},
        {"has_payment_allocation": True},
    ]
    for override in cases:
        payload = {**base, **override}
        assert service_change_requires_human(**payload) is True


def test_reschedule_service_id_flows_from_verified_slot_to_native_operation() -> None:
    backend = Path(__file__).resolve().parent.parent
    adapter = (backend / "app/integrations/clinic/tia_database.py").read_text(encoding="utf-8")
    operations = (backend / "app/services/appointment_operations.py").read_text(encoding="utf-8")

    assert 'service_id=new_service_id' in adapter
    assert 'service_id=new_service_id' in operations
    assert 'AppointmentServiceChangeRequiresHuman' in operations




