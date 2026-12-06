"""P0-02 legacy payment snapshot rescheduling guards on disposable PostgreSQL 17.6."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
import test_existing_package_additional_service_pg17 as package_tests
from sqlalchemy import func, select

from app.models import Appointment, PaymentAllocation, PaymentTransaction

engine = package_tests.engine
ctx = package_tests.ctx


@pytest.mark.parametrize(
    ("snapshot_paid_minor", "allocated_paid_minor", "allocated_refunded_minor", "should_block"),
    [
        (50_000, 0, 0, True),
        (50_000, 20_000, 0, True),
        (50_000, 50_000, 0, False),
        (40_000, 50_000, 10_000, False),
        (50_000, 50_000, 10_000, True),
    ],
)
@pytest.mark.parametrize("reschedule_path", ["internal", "external"])
def test_pg17_reschedule_requires_legacy_snapshot_to_match_allocated_payments(
    ctx,
    monkeypatch,
    snapshot_paid_minor,
    allocated_paid_minor,
    allocated_refunded_minor,
    should_block,
    reschedule_path,
):
    start = ctx["start"] + timedelta(days=86)
    replacement_start = start + timedelta(days=2)
    with ctx["sessions"]() as db:
        appointment = Appointment(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            branch_id=ctx["appointment"].branch_id,
            doctor_id=ctx["doctor"].id,
            service_id=ctx["primary"].id,
            start_at=start,
            end_at=start + timedelta(minutes=30),
            busy_start_at=start,
            busy_end_at=start + timedelta(minutes=30),
            duration_minutes=30,
            price_minor=50_000,
            discount_minor=0,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
            payment_status="paid" if snapshot_paid_minor >= 50_000 else "partial",
            amount_paid_minor=snapshot_paid_minor,
            payment_method="cash",
        )
        db.add(appointment)
        db.flush()
        appointment_id = appointment.id
        if allocated_paid_minor:
            payment = PaymentTransaction(
                workspace_id=ctx["workspace"].id,
                appointment_id=appointment.id,
                origin_appointment_id=appointment.id,
                patient_id=ctx["patient"].id,
                created_by_user_id=ctx["user"].id,
                transaction_type="payment",
                amount_minor=allocated_paid_minor,
                currency="EGP",
                payment_method="cash",
                source="legacy_backfill",
                created_at=start,
            )
            db.add(payment)
            db.flush()
            db.add(
                PaymentAllocation(
                    workspace_id=ctx["workspace"].id,
                    transaction_id=payment.id,
                    appointment_id=appointment.id,
                    amount_minor=allocated_paid_minor,
                    created_at=start,
                )
            )
            if allocated_refunded_minor:
                refund = PaymentTransaction(
                    workspace_id=ctx["workspace"].id,
                    appointment_id=appointment.id,
                    origin_appointment_id=appointment.id,
                    patient_id=ctx["patient"].id,
                    created_by_user_id=ctx["user"].id,
                    reference_transaction_id=payment.id,
                    transaction_type="refund",
                    amount_minor=allocated_refunded_minor,
                    currency="EGP",
                    payment_method="cash",
                    source="legacy_backfill",
                    created_at=start,
                )
                db.add(refund)
                db.flush()
                db.add(
                    PaymentAllocation(
                        workspace_id=ctx["workspace"].id,
                        transaction_id=refund.id,
                        appointment_id=appointment.id,
                        amount_minor=allocated_refunded_minor,
                        created_at=start,
                    )
                )
        db.commit()

    if reschedule_path == "internal":
        package_tests._stub_internal_reschedule_side_effects(monkeypatch, ctx, replacement_start)
        with ctx["sessions"]() as db:
            if should_block:
                with pytest.raises(
                    package_tests.operations.AppointmentOperationError,
                    match="legacy payment snapshot",
                ):
                    package_tests.operations.reschedule_appointment_operation(
                        db,
                        workspace=ctx["workspace"],
                        appointment_id=appointment_id,
                        requested_start_at=replacement_start,
                        changed_by_user_id=ctx["user"].id,
                        now=start - timedelta(days=1),
                    )
                db.rollback()
            else:
                replacement, previous = package_tests.operations.reschedule_appointment_operation(
                    db,
                    workspace=ctx["workspace"],
                    appointment_id=appointment_id,
                    requested_start_at=replacement_start,
                    changed_by_user_id=ctx["user"].id,
                    now=start - timedelta(days=1),
                )
                assert previous.id == appointment_id
                replacement_id = replacement.id
                db.commit()
    else:
        package_tests._stub_external_reschedule_side_effects(monkeypatch)
        with ctx["sessions"]() as db:
            current = db.get(Appointment, appointment_id)
            desired = package_tests._external_reschedule_desired(current, replacement_start)
            if should_block:
                with pytest.raises(package_tests.sync_service.ClinicSyncRecordError) as error:
                    with db.begin_nested():
                        package_tests.sync_service._replace_external_appointment(
                            db,
                            workspace=ctx["workspace"],
                            current=current,
                            desired=desired,
                            external_id="pg17-legacy-snapshot-reschedule",
                            run_id=uuid4(),
                        )
                assert error.value.code == "legacy_payment_snapshot_requires_review"
                db.commit()
            else:
                replacement = package_tests.sync_service._replace_external_appointment(
                    db,
                    workspace=ctx["workspace"],
                    current=current,
                    desired=desired,
                    external_id="pg17-allocated-snapshot-reschedule",
                    run_id=uuid4(),
                )
                replacement_id = replacement.id
                db.commit()

    with ctx["sessions"]() as db:
        previous = db.get(Appointment, appointment_id)
        replacement_count = db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.rescheduled_from_appointment_id == appointment_id,
            )
        )
        assert replacement_count == (0 if should_block else 1)
        if should_block:
            assert previous.amount_paid_minor == snapshot_paid_minor
            assert previous.status == "confirmed"
            assert previous.payment_status == (
                "paid" if snapshot_paid_minor >= 50_000 else "partial"
            )
        else:
            replacement = db.get(Appointment, replacement_id)
            assert previous.amount_paid_minor == 0
            assert previous.status == "rescheduled"
            assert replacement.amount_paid_minor == snapshot_paid_minor
            assert replacement.payment_status == (
                "paid" if snapshot_paid_minor >= 50_000 else "partial"
            )
        assert db.scalar(
            select(func.count(PaymentTransaction.id)).where(
                PaymentTransaction.workspace_id == ctx["workspace"].id,
            )
        ) == int(bool(allocated_paid_minor)) + int(bool(allocated_refunded_minor))
