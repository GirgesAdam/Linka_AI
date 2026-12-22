from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import appointment_commerce as commerce
from app.services import payments as payment_service


class _Db:
    def scalar(self, _stmt):
        return None


def _appointment(*, status: str = "confirmed"):
    return SimpleNamespace(
        id=uuid4(),
        workspace_id=uuid4(),
        patient_id=uuid4(),
        service_id=uuid4(),
        patient_package_id=None,
        laser_device_key="candela_gentle",
        price_minor=100000,
        status=status,
    )


def test_package_purchase_from_completed_appointment_consumes_first_session(
    monkeypatch,
) -> None:
    appointment = _appointment(status="completed")
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=appointment.service_id,
        device_key=appointment.laser_device_key,
        price_minor=480000,
    )
    package = SimpleNamespace(id=uuid4())
    calls: list[str] = []

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )
    monkeypatch.setattr(
        commerce,
        "get_appointment_payment_summary",
        lambda *args, **kwargs: SimpleNamespace(net_paid_minor=0, price_minor=100000),
    )
    purchase_kwargs: dict[str, object] = {}

    def _purchase(*args, **kwargs):
        purchase_kwargs.update(kwargs)
        return package

    monkeypatch.setattr(commerce, "purchase_package_offer", _purchase)
    monkeypatch.setattr(
        commerce,
        "reserve_package_usage",
        lambda *args, **kwargs: calls.append("reserved"),
    )
    monkeypatch.setattr(
        commerce,
        "consume_package_usage",
        lambda *args, **kwargs: calls.append("consumed"),
    )
    monkeypatch.setattr(
        commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "record_activity_event", lambda *args, **kwargs: None
    )

    result = commerce.purchase_package_for_appointment(
        _Db(),
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        offer_id=offer.id,
        created_by_user_id=uuid4(),
        idempotency_key="appointment-package-test",
    )

    assert result is package
    assert calls == ["reserved", "consumed"]
    assert purchase_kwargs["amount_paid_minor"] == 0
    assert purchase_kwargs["payment_method"] == "unknown"
    assert purchase_kwargs["origin_appointment_id"] == appointment.id


def test_package_conversion_rejects_existing_appointment_payment(
    monkeypatch,
) -> None:
    appointment = _appointment()
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=appointment.service_id,
        device_key=appointment.laser_device_key,
        price_minor=480000,
    )
    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )
    monkeypatch.setattr(
        commerce,
        "get_appointment_payment_summary",
        lambda *args, **kwargs: SimpleNamespace(net_paid_minor=100000, price_minor=100000),
    )

    with pytest.raises(
        commerce.AppointmentCommerceError, match="payment already applied to this service"
    ):
        commerce.purchase_package_for_appointment(
            _Db(),
            workspace_id=appointment.workspace_id,
            appointment_id=appointment.id,
            offer_id=offer.id,
            created_by_user_id=uuid4(),
            idempotency_key=None,
        )


def test_additional_service_package_is_added_unpaid_and_consumed_when_visit_completed(
    monkeypatch,
) -> None:
    appointment = _appointment(status="completed")
    line = SimpleNamespace(
        id=uuid4(),
        service_id=uuid4(),
        laser_device_key="candela_gentle",
        patient_package_id=None,
        billing_context="standard",
        unit_price_minor=100000,
    )
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=line.service_id,
        device_key=line.laser_device_key,
        price_minor=350000,
    )
    package = SimpleNamespace(id=uuid4())
    calls: list[str] = []
    purchase_kwargs: dict[str, object] = {}

    class _LineDb:
        def scalar(self, _stmt):
            return line

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce,
        "get_appointment_payment_summary",
        lambda *args, **kwargs: SimpleNamespace(net_paid_minor=0, price_minor=100000),
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )

    def _purchase(*args, **kwargs):
        purchase_kwargs.update(kwargs)
        return package

    monkeypatch.setattr(commerce, "purchase_package_offer", _purchase)
    monkeypatch.setattr(
        commerce,
        "reserve_additional_service_package_usage",
        lambda *args, **kwargs: calls.append("reserved"),
    )
    monkeypatch.setattr(
        commerce,
        "consume_visit_package_usages",
        lambda *args, **kwargs: calls.append("consumed"),
    )
    monkeypatch.setattr(
        commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "record_activity_event", lambda *args, **kwargs: None
    )

    result = commerce.purchase_package_for_additional_service(
        _LineDb(),
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        line_id=line.id,
        offer_id=offer.id,
        created_by_user_id=uuid4(),
        idempotency_key="extra-package-test",
    )

    assert result is package
    assert calls == ["reserved", "consumed"]
    assert purchase_kwargs["amount_paid_minor"] == 0
    assert purchase_kwargs["payment_method"] == "unknown"
    assert purchase_kwargs["origin_appointment_id"] == appointment.id




def test_primary_package_conversion_allows_payments_that_only_cover_other_visit_items(
    monkeypatch,
) -> None:
    appointment = _appointment()
    appointment.price_minor = 100000
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=appointment.service_id,
        device_key=appointment.laser_device_key,
        price_minor=480000,
    )
    package = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )
    monkeypatch.setattr(
        commerce,
        "get_appointment_payment_summary",
        lambda *args, **kwargs: SimpleNamespace(
            net_paid_minor=50000,
            price_minor=150000,
        ),
    )
    monkeypatch.setattr(
        commerce, "purchase_package_offer", lambda *args, **kwargs: package
    )
    monkeypatch.setattr(
        commerce, "reserve_package_usage", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "record_activity_event", lambda *args, **kwargs: None
    )

    result = commerce.purchase_package_for_appointment(
        _Db(),
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        offer_id=offer.id,
        created_by_user_id=uuid4(),
        idempotency_key="primary-package-other-charge-paid",
    )

    assert result is package


def test_additional_service_package_allows_original_appointment_to_be_paid(
    monkeypatch,
) -> None:
    appointment = _appointment()
    line = SimpleNamespace(
        id=uuid4(),
        service_id=uuid4(),
        laser_device_key="candela_gentle",
        patient_package_id=None,
        billing_context="standard",
        unit_price_minor=100000,
    )
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=line.service_id,
        device_key=line.laser_device_key,
        price_minor=350000,
    )
    package = SimpleNamespace(id=uuid4())

    class _LineDb:
        def scalar(self, _stmt):
            return line

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce,
        "get_appointment_payment_summary",
        lambda *args, **kwargs: SimpleNamespace(
            net_paid_minor=100000,
            price_minor=200000,
        ),
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )
    monkeypatch.setattr(
        commerce, "purchase_package_offer", lambda *args, **kwargs: package
    )
    monkeypatch.setattr(
        commerce,
        "reserve_additional_service_package_usage",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "record_activity_event", lambda *args, **kwargs: None
    )

    result = commerce.purchase_package_for_additional_service(
        _LineDb(),
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        line_id=line.id,
        offer_id=offer.id,
        created_by_user_id=uuid4(),
        idempotency_key="extra-package-primary-paid",
    )

    assert result is package


def test_additional_service_package_rejects_when_that_line_was_already_paid(
    monkeypatch,
) -> None:
    appointment = _appointment()
    line = SimpleNamespace(
        id=uuid4(),
        service_id=uuid4(),
        laser_device_key="candela_gentle",
        patient_package_id=None,
        billing_context="standard",
        unit_price_minor=100000,
    )
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=line.service_id,
        device_key=line.laser_device_key,
        price_minor=350000,
    )

    class _LineDb:
        def scalar(self, _stmt):
            return line

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce,
        "get_appointment_payment_summary",
        lambda *args, **kwargs: SimpleNamespace(
            net_paid_minor=150000,
            price_minor=200000,
        ),
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )

    with pytest.raises(
        commerce.AppointmentCommerceError,
        match="payment already applied to this additional service",
    ):
        commerce.purchase_package_for_additional_service(
            _LineDb(),
            workspace_id=appointment.workspace_id,
            appointment_id=appointment.id,
            line_id=line.id,
            offer_id=offer.id,
            created_by_user_id=uuid4(),
            idempotency_key=None,
        )


class _ChargeDb:
    def __init__(self, values):
        self.values = iter(values)

    def scalar(self, _stmt):
        return next(self.values)


def test_package_bought_from_visit_replaces_session_price_and_becomes_due() -> None:
    appointment = SimpleNamespace(
        id=uuid4(),
        price_minor=100000,
        billing_context="package_prepaid",
    )
    breakdown = payment_service._appointment_charge_breakdown(
        _ChargeDb([0, 0, 480000, 0, 0, 0]),
        workspace_id=uuid4(),
        appointment=appointment,
    )

    assert breakdown == (100000, 0, 0, 480000, 0, 0, 480000)


def test_additional_service_package_replaces_extra_service_price_but_keeps_primary_due() -> None:
    appointment = SimpleNamespace(
        id=uuid4(),
        price_minor=100000,
        billing_context="standard",
    )
    breakdown = payment_service._appointment_charge_breakdown(
        _ChargeDb([0, 0, 350000, 0, 0, 0]),
        workspace_id=uuid4(),
        appointment=appointment,
    )

    assert breakdown == (100000, 0, 0, 350000, 0, 0, 450000)


def test_pulse_billed_additional_service_excludes_line_price_and_keeps_overage() -> None:
    appointment = SimpleNamespace(
        id=uuid4(),
        price_minor=100000,
        billing_context="standard",
    )
    breakdown = payment_service._appointment_charge_breakdown(
        _ChargeDb([0, 0, 0, 0, 0, 90000]),
        workspace_id=uuid4(),
        appointment=appointment,
    )

    assert breakdown == (100000, 0, 0, 0, 0, 90000, 190000)


def _editable_appointment_for_service_edit(*, duration_minutes: int = 20):
    from datetime import UTC, datetime, timedelta

    appointment = _appointment(status="confirmed")
    appointment.branch_id = uuid4()
    appointment.doctor_id = uuid4()
    appointment.start_at = datetime(2026, 10, 20, 15, 0, tzinfo=UTC)
    appointment.duration_minutes = duration_minutes
    appointment.end_at = appointment.start_at + timedelta(minutes=duration_minutes)
    appointment.busy_start_at = appointment.start_at
    appointment.busy_end_at = appointment.end_at + timedelta(minutes=10)
    appointment.currency = "EGP"
    appointment.laser_device_key = None
    return appointment


def test_cross_category_additional_service_is_rejected_by_commerce_guard(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit()
    candidate_id = uuid4()
    primary = SimpleNamespace(
        id=appointment.service_id,
        operational_category="laser",
        requires_laser_device=False,
    )
    candidate = SimpleNamespace(
        id=candidate_id,
        operational_category="dermatology",
        requires_laser_device=False,
        price_minor=50000,
        currency="EGP",
        name="Consultation",
    )
    monkeypatch.setattr(commerce, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(
        commerce,
        "_active_service",
        lambda _db, *, workspace_id, service_id: candidate if service_id == candidate_id else primary,
    )

    with pytest.raises(
        commerce.AppointmentCommerceError,
        match="Cross-category services require separate appointments",
    ):
        commerce.add_additional_service(
            _Db(),
            workspace_id=appointment.workspace_id,
            appointment_id=appointment.id,
            service_id=candidate_id,
            laser_device_key=None,
            created_by_user_id=None,
        )


def test_additional_service_does_not_change_original_appointment_duration(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit(duration_minutes=20)
    original_end = appointment.end_at
    original_busy_end = appointment.busy_end_at
    candidate = SimpleNamespace(
        id=uuid4(),
        operational_category="dermatology",
        requires_laser_device=False,
        price_minor=50000,
        currency="EGP",
        name="Long Consultation",
    )
    doctor_service = SimpleNamespace(custom_price_minor=None)

    class _EditDb:
        def __init__(self):
            self.scalar_calls = 0
            self.added = []
        def scalar(self, _stmt):
            self.scalar_calls += 1
            return doctor_service if self.scalar_calls == 1 else None
        def add(self, value):
            self.added.append(value)
        def flush(self):
            pass

    db = _EditDb()
    monkeypatch.setattr(commerce, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(commerce, "_active_service", lambda *args, **kwargs: candidate)
    monkeypatch.setattr(commerce, "_require_same_operational_category", lambda *args, **kwargs: "dermatology")
    monkeypatch.setattr(commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None)
    monkeypatch.setattr(commerce, "record_activity_event", lambda *args, **kwargs: None)

    commerce.add_additional_service(
        db,
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        service_id=candidate.id,
        laser_device_key=None,
        created_by_user_id=None,
    )

    assert len(db.added) == 1
    assert appointment.duration_minutes == 20
    assert appointment.end_at == original_end
    assert appointment.busy_end_at == original_busy_end


def test_removing_additional_service_does_not_shrink_original_appointment_duration(
    monkeypatch,
) -> None:
    appointment = _editable_appointment_for_service_edit(duration_minutes=20)
    original_end = appointment.end_at
    original_busy_end = appointment.busy_end_at
    line = SimpleNamespace(
        id=uuid4(),
        service_id=uuid4(),
        patient_package_id=None,
        billing_context="standard",
    )

    class _RemoveDb:
        def __init__(self):
            self.deleted = []
        def scalar(self, _stmt):
            return line
        def delete(self, value):
            self.deleted.append(value)
        def flush(self):
            pass

    db = _RemoveDb()
    monkeypatch.setattr(commerce, "_locked_appointment", lambda *args, **kwargs: appointment)
    monkeypatch.setattr(commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None)
    monkeypatch.setattr(commerce, "record_activity_event", lambda *args, **kwargs: None)

    commerce.remove_additional_service(
        db,
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        line_id=line.id,
        changed_by_user_id=None,
    )

    assert db.deleted == [line]
    assert appointment.duration_minutes == 20
    assert appointment.end_at == original_end
    assert appointment.busy_end_at == original_busy_end


def test_additional_service_can_be_added_with_new_package_offer_atomically(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit()
    appointment.status = "completed"
    service = SimpleNamespace(
        id=uuid4(),
        name="Additional Consultation",
        operational_category="dermatology",
        requires_laser_device=False,
        price_minor=100000,
        currency="EGP",
    )
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=service.id,
        device_key=None,
        currency="EGP",
    )
    package = SimpleNamespace(id=uuid4())
    doctor_service = SimpleNamespace(custom_price_minor=None)
    usage = SimpleNamespace(status="reserved", used_at=None)
    purchase_kwargs: dict[str, object] = {}
    events: list[dict[str, object]] = []

    class _AddDb:
        def __init__(self):
            self.values = iter([None, doctor_service, None])
            self.added = []

        def scalar(self, _stmt):
            return next(self.values)

        def add(self, value):
            self.added.append(value)

        def flush(self):
            for value in self.added:
                if getattr(value, "id", None) is None:
                    value.id = uuid4()

    db = _AddDb()
    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(commerce, "_active_service", lambda *args, **kwargs: service)
    monkeypatch.setattr(
        commerce, "_require_same_operational_category", lambda *args, **kwargs: "dermatology"
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )

    def _purchase(*args, **kwargs):
        purchase_kwargs.update(kwargs)
        return package

    def _reserve(_db, *, line, package, **kwargs):
        line.patient_package_id = package.id
        line.billing_context = "package_prepaid"
        return usage

    monkeypatch.setattr(commerce, "purchase_package_offer", _purchase)
    monkeypatch.setattr(commerce, "reserve_additional_service_package_usage", _reserve)
    monkeypatch.setattr(
        commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "record_activity_event", lambda *args, **kwargs: events.append(kwargs)
    )

    result = commerce.add_additional_service(
        db,
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        service_id=service.id,
        laser_device_key=None,
        created_by_user_id=uuid4(),
        package_offer_id=offer.id,
        idempotency_key="additional-service-new-package",
    )

    assert result is db.added[0]
    assert result.patient_package_id == package.id
    assert result.billing_context == "package_prepaid"
    assert purchase_kwargs["offer_id"] == offer.id
    assert purchase_kwargs["amount_paid_minor"] == 0
    assert purchase_kwargs["payment_method"] == "unknown"
    assert purchase_kwargs["origin_appointment_id"] == appointment.id
    assert purchase_kwargs["idempotency_key"] == "additional-service-new-package"
    assert usage.status == "consumed"
    assert usage.used_at is not None
    added_event = next(
        event for event in events if event.get("action") == "appointment.additional_service_added"
    )
    assert added_event["metadata"]["package_offer_id"] == str(offer.id)
    assert added_event["metadata"]["package_id"] == package.id


@pytest.mark.parametrize("selected, expected", [(None, "candela_gentle"), ("prime_lase", "prime_lase")])
def test_additional_laser_service_uses_selected_or_inherited_device(monkeypatch, selected, expected) -> None:
    appointment = _editable_appointment_for_service_edit()
    appointment.laser_device_key = "candela_gentle"
    service = SimpleNamespace(
        id=uuid4(),
        name="Additional Laser Service",
        operational_category="laser",
        requires_laser_device=True,
        price_minor=100000,
        currency="EGP",
    )
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=service.id,
        device_key=expected,
        currency="EGP",
    )
    package = SimpleNamespace(id=uuid4())
    device_price = SimpleNamespace(
        device_key=expected,
        device_name="Selected Device",
        price_minor=200000,
        currency="EGP",
    )
    doctor_service = SimpleNamespace(custom_price_minor=None)
    usage = SimpleNamespace(status="reserved", used_at=None)
    configured_devices: list[str] = []
    purchase_kwargs: dict[str, object] = {}

    class _AddDb:
        def __init__(self):
            self.values = iter([doctor_service, None])
            self.added = []

        def scalar(self, _stmt):
            return next(self.values)

        def add(self, value):
            self.added.append(value)

        def flush(self):
            for value in self.added:
                if getattr(value, "id", None) is None:
                    value.id = uuid4()

    def _configured_price(_db, *, workspace_id, service_id, device_key):
        configured_devices.append(device_key)
        assert service_id == service.id
        return device_price

    def _purchase(*args, **kwargs):
        purchase_kwargs.update(kwargs)
        return package

    def _reserve(_db, *, line, package, **kwargs):
        line.patient_package_id = package.id
        line.billing_context = "package_prepaid"
        return usage

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(commerce, "_active_service", lambda *args, **kwargs: service)
    monkeypatch.setattr(
        commerce, "_require_same_operational_category", lambda *args, **kwargs: "laser"
    )
    monkeypatch.setattr(commerce, "_default_additional_device", lambda db, appt, svc: appt.laser_device_key)
    monkeypatch.setattr(commerce, "configured_device_price", _configured_price)
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )
    monkeypatch.setattr(commerce, "purchase_package_offer", _purchase)
    monkeypatch.setattr(commerce, "reserve_additional_service_package_usage", _reserve)
    monkeypatch.setattr(
        commerce, "refresh_appointment_payment_snapshots", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        commerce, "record_activity_event", lambda *args, **kwargs: None
    )

    db = _AddDb()
    result = commerce.add_additional_service(
        db,
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        service_id=service.id,
        laser_device_key=selected,
        created_by_user_id=uuid4(),
        package_offer_id=offer.id,
    )

    assert configured_devices == [expected]
    assert result.laser_device_key == expected
    assert result.laser_device_name == "Selected Device"
    assert appointment.laser_device_key == "candela_gentle"
    assert result.unit_price_minor == 200000
    assert result.patient_package_id == package.id
    assert purchase_kwargs["offer_id"] == offer.id
    assert usage.status == "reserved"


def test_additional_laser_service_requires_device_when_no_primary_device(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit()
    service = SimpleNamespace(
        id=uuid4(),
        name="Additional Laser Service",
        operational_category="laser",
        requires_laser_device=True,
        price_minor=100000,
        currency="EGP",
    )
    doctor_service = SimpleNamespace(custom_price_minor=None)

    class _AddDb:
        def __init__(self):
            self.values = iter([doctor_service, None])

        def scalar(self, _stmt):
            return next(self.values)

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(commerce, "_active_service", lambda *args, **kwargs: service)
    monkeypatch.setattr(
        commerce, "_require_same_operational_category", lambda *args, **kwargs: "laser"
    )
    monkeypatch.setattr(
        commerce,
        "configured_device_price",
        lambda *args, **kwargs: pytest.fail("Missing device must fail before price lookup."),
    )

    monkeypatch.setattr(commerce, "_default_additional_device", lambda *_: None)
    with pytest.raises(
        commerce.AppointmentCommerceError,
        match="Select a laser device for the additional service",
    ):
        commerce.add_additional_service(
            _AddDb(),
            workspace_id=appointment.workspace_id,
            appointment_id=appointment.id,
            service_id=service.id,
            laser_device_key=None,
            created_by_user_id=uuid4(),
        )


def test_additional_service_rejects_package_offer_for_a_different_service(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit()
    service = SimpleNamespace(
        id=uuid4(),
        name="Additional Consultation",
        operational_category="dermatology",
        requires_laser_device=False,
        price_minor=100000,
        currency="EGP",
    )
    offer = SimpleNamespace(
        id=uuid4(),
        service_id=uuid4(),
        device_key=None,
        currency="EGP",
    )
    doctor_service = SimpleNamespace(custom_price_minor=None)

    class _AddDb:
        def __init__(self):
            self.values = iter([doctor_service, None])

        def scalar(self, _stmt):
            return next(self.values)

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(commerce, "_active_service", lambda *args, **kwargs: service)
    monkeypatch.setattr(
        commerce, "_require_same_operational_category", lambda *args, **kwargs: "dermatology"
    )
    monkeypatch.setattr(
        commerce, "get_active_package_offer", lambda *args, **kwargs: offer
    )
    monkeypatch.setattr(
        commerce,
        "purchase_package_offer",
        lambda *args, **kwargs: pytest.fail("A mismatched package must not be purchased."),
    )

    with pytest.raises(
        commerce.AppointmentCommerceError,
        match="selected package is for a different service",
    ):
        commerce.add_additional_service(
            _AddDb(),
            workspace_id=appointment.workspace_id,
            appointment_id=appointment.id,
            service_id=service.id,
            laser_device_key=None,
            created_by_user_id=uuid4(),
            package_offer_id=offer.id,
        )


def test_additional_service_create_contract_rejects_mixed_package_and_pulse_billing() -> None:
    from pydantic import ValidationError

    from app.api.routes.appointment_commerce import AdditionalServiceCreate

    service_id = uuid4()
    with pytest.raises(ValidationError):
        AdditionalServiceCreate(
            service_id=service_id,
            patient_package_id=uuid4(),
            package_offer_id=uuid4(),
        )

    with pytest.raises(ValidationError):
        AdditionalServiceCreate(
            service_id=service_id,
            package_offer_id=uuid4(),
            pulse_mode="use_balance",
            pulses_used=100,
        )

    valid = AdditionalServiceCreate(
        service_id=service_id,
        package_offer_id=uuid4(),
    )
    assert valid.laser_device_key is None
    selected = AdditionalServiceCreate(service_id=service_id, laser_device_key="prime_lase")
    assert selected.laser_device_key == "prime_lase"
    with pytest.raises(ValidationError):
        AdditionalServiceCreate(service_id=service_id, laser_device_key="x" * 41)
    assert valid.package_offer_id is not None


def test_additional_service_new_package_offer_idempotent_replay_does_not_repurchase(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit()
    service_id = uuid4()
    offer_id = uuid4()
    line_id = uuid4()
    package_id = uuid4()
    replay_line = SimpleNamespace(
        id=line_id,
        service_id=service_id,
        patient_package_id=package_id,
        billing_context="package_prepaid",
    )
    previous = SimpleNamespace(
        metadata_json={
            "service_id": str(service_id),
            "patient_package_id": None,
            "package_offer_id": str(offer_id),
            "laser_device_key": None,
            "billing_intent": "package_purchase",
            "pulse_mode": "none",
            "pulses_used": None,
            "pulse_pack_offer_id": None,
            "line_id": str(line_id),
            "package_id": str(package_id),
        }
    )

    class _ReplayDb:
        def __init__(self):
            self.values = iter([previous, replay_line])

        def scalar(self, _stmt):
            return next(self.values)

    monkeypatch.setattr(
        commerce, "_locked_appointment", lambda *args, **kwargs: appointment
    )
    monkeypatch.setattr(
        commerce,
        "purchase_package_offer",
        lambda *args, **kwargs: pytest.fail("An idempotent replay must not buy a second package."),
    )

    result = commerce.add_additional_service(
        _ReplayDb(),
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        service_id=service_id,
        laser_device_key=None,
        created_by_user_id=uuid4(),
        package_offer_id=offer_id,
        idempotency_key="additional-service-new-package-replay",
    )

    assert result is replay_line



@pytest.mark.parametrize(
    "stored_device, requested_device, persisted_device, accepted",
    [
        ("prime_lase", "prime_lase", "prime_lase", True),
        ("prime_lase", "candela_gentle", "prime_lase", False),
        ("candela_gentle", None, "candela_gentle", True),
        ("candela_gentle", None, None, True),  # legacy non-laser receipt
        ("candela_gentle", "candela_gentle", None, False),
    ],
)
def test_additional_service_device_bound_idempotency(
    monkeypatch, stored_device, requested_device, persisted_device, accepted
):
    appointment = _editable_appointment_for_service_edit()
    appointment.laser_device_key = "candela_gentle"
    service_id, line_id = uuid4(), uuid4()
    line = SimpleNamespace(id=line_id, service_id=service_id, laser_device_key=persisted_device)
    previous = SimpleNamespace(metadata_json={
        "service_id": str(service_id),
        "patient_package_id": None,
        "package_offer_id": None,
        "laser_device_key": stored_device,
        "billing_intent": "standard",
        "pulse_mode": "none",
        "pulses_used": None,
        "pulse_pack_offer_id": None,
        "line_id": str(line_id),
        "device_key": persisted_device,
    })

    class ReplayDb:
        def __init__(self):
            self.values = iter([previous, line])

        def scalar(self, _stmt):
            return next(self.values)

    monkeypatch.setattr(commerce, "_locked_appointment", lambda *a, **kw: appointment)
    monkeypatch.setattr(commerce, "_active_service", lambda *a, **kw: pytest.fail("Replay must not reprice."))
    kwargs = dict(
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        service_id=service_id,
        created_by_user_id=None,
        laser_device_key=requested_device,
        idempotency_key="device-retry",
    )
    if accepted:
        assert commerce.add_additional_service(ReplayDb(), **kwargs) is line
    else:
        with pytest.raises(commerce.AppointmentCommerceError, match="Idempotency key"):
            commerce.add_additional_service(ReplayDb(), **kwargs)


def test_omitted_device_idempotent_retry_survives_primary_device_edit(monkeypatch) -> None:
    appointment = _editable_appointment_for_service_edit()
    appointment.laser_device_key = "prime_lase"
    service_id, line_id = uuid4(), uuid4()
    line = SimpleNamespace(id=line_id, service_id=service_id, laser_device_key="candela_gentle")
    # A legacy receipt recorded the inherited primary device as though it had been explicit.
    previous = SimpleNamespace(metadata_json={
        "service_id": str(service_id),
        "patient_package_id": None,
        "package_offer_id": None,
        "laser_device_key": "candela_gentle",
        "billing_intent": "standard",
        "pulse_mode": "none",
        "pulses_used": None,
        "pulse_pack_offer_id": None,
        "line_id": str(line_id),
        "device_key": "candela_gentle",
    })

    class ReplayDb:
        def __init__(self):
            self.values = iter([previous, line])

        def scalar(self, _stmt):
            return next(self.values)

    monkeypatch.setattr(commerce, "_locked_appointment", lambda *a, **kw: appointment)
    monkeypatch.setattr(
        commerce, "_active_service",
        lambda *a, **kw: pytest.fail("An idempotent replay must not reprice."),
    )
    result = commerce.add_additional_service(
        ReplayDb(),
        workspace_id=appointment.workspace_id,
        appointment_id=appointment.id,
        service_id=service_id,
        created_by_user_id=None,
        laser_device_key=None,
        idempotency_key="omitted-device-after-primary-edit",
    )
    assert result is line
