"""Existing patient package -> additional appointment service on disposable PG17.

This suite NEVER connects to a configured application, Supabase, or shared DB.
Provide an isolated localhost-only EXISTING_PACKAGE_TEST_DATABASE_URL manually.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.api.dependencies.security import WorkspaceAccess, get_workspace_access
from app.api.routes import appointment_commerce as appointment_route
from app.api.routes import payments as payment_route
from app.database.base import Base
from app.database.session import get_db
from app.models import (
    Appointment,
    AppointmentAdditionalService,
    AppointmentProductLine,
    Branch,
    ClinicLaserDevice,
    ClinicProduct,
    Doctor,
    DoctorService,
    PackageUsage,
    Patient,
    PatientPackage,
    PaymentAllocation,
    PaymentTransaction,
    PulseBillingSettings,
    Service,
    ServiceDevicePrice,
    ServicePackageOffer,
    Staff,
    User,
    VaultAccount,
    VaultLedgerEntry,
    Workspace,
    WorkspaceMember,
)
from app.models.clinic_integration import ClinicIntegration, ClinicIntegrationEntityLink
from app.models.pulse_billing import (
    AppointmentPulseSettlement,
    PatientPulsePack,
    PulsePackOffer,
    PulseUsage,
)
from app.services import appointment_commerce as commerce
from app.services import appointment_operations as operations
from app.services import clinic_integration_sync as sync_service
from app.services import inventory as inventory_service
from app.services.patient_packages import consume_visit_package_usages, package_read


@pytest.fixture(scope="module")
def engine():
    migration_raw = os.environ.get("VAULT_MIGRATION_TEST_DATABASE_URL")
    raw = migration_raw or os.environ.get("EXISTING_PACKAGE_TEST_DATABASE_URL")
    if not raw:
        if os.environ.get("CI"):
            pytest.fail("CI must provision a disposable PG17 package-service database; skipping is forbidden")
        pytest.skip("Requires explicitly configured disposable PG17 test DB")
    url = make_url(raw)
    assert url.host in {"127.0.0.1", "localhost"}
    assert url.port == 55432
    expected_database = "package_migration_ci" if migration_raw else "package_service_ci"
    assert url.database == expected_database
    assert url.username == "package_ci_user"
    db_engine = create_engine(raw, pool_pre_ping=True)
    tables = {
        "workspaces", "users", "workspace_members", "staff", "doctors",
        "doctor_services", "branches", "patients", "services", "appointments", "booking_settings",
        "patient_packages", "package_usages", "appointment_additional_services",
        "clinic_laser_devices", "service_device_prices", "activity_events",
        "payment_transactions", "payment_allocations",
        "appointment_product_lines", "patient_pulse_packs",
        "appointment_pulse_settlements", "pulse_billing_settings", "pulse_usages",
        "clinic_integrations", "clinic_integration_entity_links",
        "vault_ledger_entries",
    }
    while True:
        before = len(tables)
        for name in tuple(tables):
            tables.update(fk.column.table.name for fk in Base.metadata.tables[name].foreign_keys)
        if len(tables) == before:
            break
    Base.metadata.create_all(db_engine, tables=[Base.metadata.tables[name] for name in tables])
    try:
        yield db_engine
    finally:
        db_engine.dispose()


@pytest.fixture()
def ctx(engine, monkeypatch):
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    purchased = start - timedelta(days=10)
    with sessions() as db:
        suffix = uuid4().hex[:10]
        workspace = Workspace(name="Package Regression Workspace", slug="pkg-reg-" + suffix)
        user = User(email="pkg-" + suffix + "@example.invalid")
        db.add_all([workspace, user])
        db.flush()
        member = WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="admin")
        patient = Patient(workspace_id=workspace.id, first_name="Synthetic Patient")
        branch = Branch(workspace_id=workspace.id, name="Synthetic Clinic", code="S1")
        staff = Staff(workspace_id=workspace.id, first_name="Synthetic", last_name="Doctor")
        primary = Service(
            workspace_id=workspace.id, name="Full Body", slug="full-body",
            operational_category="laser", requires_laser_device=True,
            duration_minutes=30, price_minor=50000, currency="EGP",
        )
        face = Service(
            workspace_id=workspace.id, name="Face", slug="face",
            operational_category="laser", requires_laser_device=True,
            duration_minutes=20, price_minor=20000, currency="EGP",
        )
        device = ClinicLaserDevice(
            workspace_id=workspace.id, device_key="candela", name="Candela"
        )
        other_device = ClinicLaserDevice(
            workspace_id=workspace.id, device_key="other", name="Other"
        )
        db.add_all([member, patient, branch, staff, primary, face, device, other_device])
        db.flush()
        doctor = Doctor(workspace_id=workspace.id, staff_id=staff.id)
        db.add(doctor)
        db.flush()
        db.add_all([
            DoctorService(workspace_id=workspace.id, doctor_id=doctor.id, service_id=primary.id),
            DoctorService(workspace_id=workspace.id, doctor_id=doctor.id, service_id=face.id),
            ServiceDevicePrice(
                workspace_id=workspace.id, service_id=primary.id, device_key="candela",
                device_name="Candela", duration_minutes=30, price_minor=50000, currency="EGP",
            ),
            ServiceDevicePrice(
                workspace_id=workspace.id, service_id=face.id, device_key="candela",
                device_name="Candela", duration_minutes=20, price_minor=20000, currency="EGP",
            ),
        ])
        db.flush()
        face_offer = ServicePackageOffer(
            workspace_id=workspace.id,
            service_id=face.id,
            device_key="candela",
            device_name="Candela",
            sessions_count=3,
            price_minor=30000,
            currency="EGP",
            is_active=True,
        )
        db.add(face_offer)
        main_pkg = PatientPackage(
            workspace_id=workspace.id, patient_id=patient.id, service_id=primary.id,
            name="Full Body Package", sessions_purchased=2, sale_price_minor=100000,
            purchased_at=purchased, laser_device_key="candela",
            laser_device_name="Candela",
        )
        face_pkg = PatientPackage(
            workspace_id=workspace.id, patient_id=patient.id, service_id=face.id,
            name="Face Package", sessions_purchased=2, sale_price_minor=40000,
            purchased_at=purchased, laser_device_key="candela", laser_device_name="Candela",
        )
        db.add_all([main_pkg, face_pkg])
        db.flush()
        appt = Appointment(
            workspace_id=workspace.id, patient_id=patient.id,
            branch_id=branch.id, doctor_id=doctor.id, service_id=primary.id,
            patient_package_id=main_pkg.id, billing_context="package_prepaid",
            laser_device_key="candela", laser_device_name="Candela",
            start_at=start, end_at=start + timedelta(minutes=30),
            busy_start_at=start, busy_end_at=start + timedelta(minutes=30),
            duration_minutes=30, price_minor=50000, currency="EGP",
            status="completed",
        )
        db.add(appt)
        db.flush()
        db.add(PackageUsage(
            workspace_id=workspace.id, patient_package_id=main_pkg.id,
            appointment_id=appt.id, sessions_used=1, status="consumed", used_at=start,
        ))
        db.commit()

    app = FastAPI()
    app.include_router(appointment_route.router, prefix="/booking")
    app.include_router(payment_route.router, prefix="/payments")
    access = WorkspaceAccess(user=user, workspace=workspace, membership=member)
    app.dependency_overrides[get_workspace_access] = lambda: access

    def override_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    # The synthetic workspace has no external integration; retain the real
    # FastAPI handler, auth scope, SQL, commerce checks, and transaction path.
    monkeypatch.setattr(appointment_route, "_require_local_write", lambda *_args: None)

    with TestClient(app) as client:
        yield {
            "client": client, "app": app, "sessions": sessions, "workspace": workspace,
            "user": user, "member": member, "patient": patient, "start": start,
            "appointment": appt, "primary": primary, "face": face,
            "main_pkg": main_pkg, "face_pkg": face_pkg, "face_offer": face_offer, "doctor": doctor,
        }


def post(ctx, *, key="existing-face-1", package_id=None, service_id=None, device="candela", **fields):
    payload = {
        "service_id": str(service_id or ctx["face"].id),
        "laser_device_key": device,
        "pulse_mode": "none",
        "patient_package_id": str(package_id or ctx["face_pkg"].id),
    }
    payload.update(fields)
    return ctx["client"].post(
        "/booking/appointments/" + str(ctx["appointment"].id) + "/additional-services",
        json=payload, headers={"Idempotency-Key": key} if key else {},
    )


def state(ctx):
    with ctx["sessions"]() as db:
        appointment = db.get(Appointment, ctx["appointment"].id)
        face = package_read(db, db.get(PatientPackage, ctx["face_pkg"].id))
        main = package_read(db, db.get(PatientPackage, ctx["main_pkg"].id))
        lines = list(db.scalars(select(AppointmentAdditionalService).where(
            AppointmentAdditionalService.appointment_id == appointment.id,
        )).all())
        usages = list(db.scalars(select(PackageUsage).where(
            PackageUsage.appointment_id == appointment.id,
        )).all())
        tx_count = db.scalar(select(func.count(PaymentTransaction.id)).where(
            PaymentTransaction.workspace_id == ctx["workspace"].id,
        ))
        return {
            "appt_status": appointment.status, "price": appointment.price_minor,
            "face_remaining": face.sessions_remaining,
            "main_remaining": main.sessions_remaining,
            "lines": [(str(x.id), str(x.patient_package_id), x.billing_context) for x in lines],
            "usages": [(str(x.patient_package_id), x.status, str(x.appointment_additional_service_id)) for x in usages],
            "transactions": tx_count,
        }


def summary(ctx):
    r = ctx["client"].get(
        "/payments/appointments/" + str(ctx["appointment"].id)
    )
    assert r.status_code == 200, r.text
    return r.json()


def assert_no_new_usage(ctx, *, expected_face_remaining=2):
    s = state(ctx)
    assert s["face_remaining"] == expected_face_remaining
    assert s["main_remaining"] == 1
    assert len(s["lines"]) == 0
    assert len(s["usages"]) == 1
    assert s["transactions"] == 0
    assert s["price"] == 50000


def test_completed_two_existing_packages_consume_face_once_without_charge(ctx):
    before = summary(ctx)
    assert before["price_minor"] == 0
    r = post(ctx)
    assert r.status_code == 201, r.text
    line = r.json()
    assert line["service_id"] == str(ctx["face"].id)
    assert line["patient_package_id"] == str(ctx["face_pkg"].id)
    assert line["billing_context"] == "package_prepaid"
    s = state(ctx)
    assert (s["face_remaining"], s["main_remaining"]) == (1, 1)
    assert s["appt_status"] == "completed"
    assert len(s["lines"]) == 1 and len(s["usages"]) == 2
    assert len([u for u in s["usages"] if u[1] == "consumed"]) == 2
    assert s["price"] == 50000 and s["transactions"] == 0
    due = summary(ctx)
    assert due["price_minor"] == 0 and due["additional_services_total_minor"] == 0
    assert due["balance_minor"] == 0




def test_completed_additional_service_can_buy_new_package_atomically_without_payment(ctx):
    before = summary(ctx)
    assert before["price_minor"] == 0
    assert before["net_paid_minor"] == 0

    first = post(
        ctx,
        key="additional-service-new-package",
        patient_package_id=None,
        package_offer_id=str(ctx["face_offer"].id),
    )
    assert first.status_code == 201, first.text
    line = first.json()
    assert line["service_id"] == str(ctx["face"].id)
    assert line["patient_package_id"]
    assert line["billing_context"] == "package_prepaid"

    current = state(ctx)
    assert current["appt_status"] == "completed"
    assert current["face_remaining"] == 2
    assert current["main_remaining"] == 1
    assert len(current["lines"]) == 1
    assert len(current["usages"]) == 2
    assert len([usage for usage in current["usages"] if usage[1] == "consumed"]) == 2
    assert current["transactions"] == 0

    with ctx["sessions"]() as db:
        package = db.get(PatientPackage, UUID(line["patient_package_id"]))
        usage = db.scalar(select(PackageUsage).where(
            PackageUsage.patient_package_id == package.id,
            PackageUsage.appointment_id == ctx["appointment"].id,
            PackageUsage.appointment_additional_service_id == UUID(line["id"]),
        ))
        assert package.package_offer_id == ctx["face_offer"].id
        assert package.origin_appointment_id == ctx["appointment"].id
        assert package.branch_id == ctx["appointment"].branch_id
        assert package.sessions_purchased == 3
        assert package.sale_price_minor == 30000
        assert package.status == "active"
        assert usage is not None
        assert usage.status == "consumed"
        assert usage.sessions_used == 1
        assert usage.used_at is not None

    due = summary(ctx)
    assert due["package_sales_total_minor"] == 30000
    assert due["additional_services_total_minor"] == 0
    assert due["price_minor"] == 30000
    assert due["balance_minor"] == 30000
    assert due["net_paid_minor"] == 0
    assert due["transactions"] == []

    replay = post(
        ctx,
        key="additional-service-new-package",
        patient_package_id=None,
        package_offer_id=str(ctx["face_offer"].id),
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == line["id"]
    after_replay = state(ctx)
    assert after_replay == current
    with ctx["sessions"]() as db:
        packages = list(db.scalars(select(PatientPackage).where(
            PatientPackage.origin_appointment_id == ctx["appointment"].id,
        )))
        assert len(packages) == 1


def test_completed_same_key_replay_returns_existing_line_no_second_usage(ctx):
    first = post(ctx, key="replay-1")
    second = post(ctx, key="replay-1")
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    s = state(ctx)
    assert s["face_remaining"] == 1 and len(s["usages"]) == 2
    assert len(s["lines"]) == 1


def test_same_key_different_package_rejected_without_extra_usage(ctx):
    r = post(ctx, key="same-key-different")
    assert r.status_code == 201, r.text
    with ctx["sessions"]() as db:
        pkg = PatientPackage(
            workspace_id=ctx["workspace"].id, patient_id=ctx["patient"].id,
            service_id=ctx["face"].id, name="Face Spare Package", sessions_purchased=2,
            sale_price_minor=40000, purchased_at=ctx["start"] - timedelta(days=5),
            laser_device_key="candela", laser_device_name="Candela",
        )
        db.add(pkg)
        db.commit()
    replay = post(ctx, key="same-key-different", package_id=pkg.id)
    assert replay.status_code == 409, replay.text
    assert state(ctx)["face_remaining"] == 1


def test_new_key_cannot_duplicate_additional_service(ctx):
    assert post(ctx, key="first").status_code == 201
    replay = post(ctx, key="second")
    assert replay.status_code == 409
    assert state(ctx)["face_remaining"] == 1


@pytest.mark.parametrize("status", ["pending", "confirmed", "checked_in", "in_progress"])
def test_incomplete_appointment_reserves_then_consumes_once(ctx, status):
    with ctx["sessions"]() as db:
        db.get(Appointment, ctx["appointment"].id).status = status
        db.commit()
    r = post(ctx)
    assert r.status_code == 201, r.text
    s = state(ctx)
    assert s["face_remaining"] == 1
    face_use = [row for row in s["usages"] if row[0] == str(ctx["face_pkg"].id)]
    assert len(face_use) == 1 and face_use[0][1] == "reserved"
    with ctx["sessions"]() as db:
        appt = db.get(Appointment, ctx["appointment"].id)
        appt.status = "completed"
        consume_visit_package_usages(db, appointment=appt)
        consume_visit_package_usages(db, appointment=appt)
        db.commit()
    final = state(ctx)
    assert len(final["usages"]) == 2
    assert final["face_remaining"] == 1
    assert all(u[1] == "consumed" for u in final["usages"])


@pytest.mark.parametrize(
    "condition",
    ["other_patient", "wrong_service", "wrong_device", "expired", "cancelled", "exhausted", "after_appointment"],
)
def test_invalid_entitlements_rejected_without_partial_mutation(ctx, condition):
    with ctx["sessions"]() as db:
        pkg = db.get(PatientPackage, ctx["face_pkg"].id)
        if condition == "other_patient":
            stranger = Patient(workspace_id=ctx["workspace"].id, first_name="Synthetic Stranger")
            db.add(stranger)
            db.flush()
            pkg.patient_id = stranger.id
        elif condition == "wrong_service":
            pkg.service_id = ctx["primary"].id
        elif condition == "wrong_device":
            pkg.laser_device_key = "other"
        elif condition == "expired":
            pkg.expires_at = date(2026, 11, 9)
        elif condition == "cancelled":
            pkg.status = "cancelled"
        elif condition == "exhausted":
            pkg.opening_sessions_remaining = 0
        elif condition == "after_appointment":
            pkg.purchased_at = ctx["start"] + timedelta(days=1)
        db.commit()
    response = post(ctx)
    assert response.status_code == 409, response.text
    assert_no_new_usage(
        ctx, expected_face_remaining=0 if condition == "exhausted" else 2
    )


def test_cross_workspace_package_not_visible_or_consumed(ctx):
    with ctx["sessions"]() as db:
        other_workspace = Workspace(
            name="Other synthetic workspace", slug="other-pkg-" + uuid4().hex[:12]
        )
        db.add(other_workspace)
        db.flush()
        other_patient = Patient(
            workspace_id=other_workspace.id, first_name="Other synthetic patient"
        )
        other_service = Service(
            workspace_id=other_workspace.id, name="Other Face", slug="face-other",
            operational_category="dermatology", requires_laser_device=False,
            duration_minutes=20, price_minor=10000,
        )
        db.add_all([other_patient, other_service])
        db.flush()
        foreign = PatientPackage(
            workspace_id=other_workspace.id, patient_id=other_patient.id,
            service_id=other_service.id, name="Foreign Package",
            sessions_purchased=3, sale_price_minor=30000,
            purchased_at=ctx["start"] - timedelta(days=2),
        )
        db.add(foreign)
        db.commit()
    response = post(ctx, package_id=foreign.id)
    assert response.status_code == 409
    assert_no_new_usage(ctx)


def test_duplicate_primary_service_rejected(ctx):
    response = post(ctx, service_id=ctx["primary"].id)
    assert response.status_code == 409
    assert_no_new_usage(ctx)


def test_doctor_without_service_assignment_rejected(ctx):
    with ctx["sessions"]() as db:
        assignment = db.scalar(select(DoctorService).where(
            DoctorService.workspace_id == ctx["workspace"].id,
            DoctorService.doctor_id == ctx["doctor"].id,
            DoctorService.service_id == ctx["face"].id,
        ))
        assignment.is_active = False
        db.commit()
    assert post(ctx).status_code == 409
    assert_no_new_usage(ctx)


def test_mismatched_operational_category_rejected(ctx):
    with ctx["sessions"]() as db:
        service = db.get(Service, ctx["face"].id)
        service.operational_category = "dermatology"
        service.requires_laser_device = False
        db.commit()
    assert post(ctx).status_code == 409
    assert_no_new_usage(ctx)


def test_longer_additional_service_keeps_original_appointment_interval(ctx):
    with ctx["sessions"]() as db:
        appt = db.get(Appointment, ctx["appointment"].id)
        appt.status = "confirmed"
        original_start = appt.start_at
        original_end = appt.end_at
        original_busy_start = appt.busy_start_at
        original_busy_end = appt.busy_end_at
        original_duration = appt.duration_minutes
        price = db.scalar(select(ServiceDevicePrice).where(
            ServiceDevicePrice.workspace_id == ctx["workspace"].id,
            ServiceDevicePrice.service_id == ctx["face"].id,
        ))
        price.duration_minutes = 40
        db.commit()

    result = post(ctx)
    assert result.status_code == 201, result.text

    with ctx["sessions"]() as db:
        appt = db.get(Appointment, ctx["appointment"].id)
        assert appt.start_at == original_start
        assert appt.end_at == original_end
        assert appt.busy_start_at == original_busy_start
        assert appt.busy_end_at == original_busy_end
        assert appt.duration_minutes == original_duration == 30


def test_snapshot_error_rolls_back_line_and_entitlement(ctx, monkeypatch):
    def fail_snapshot(*_args, **_kwargs):
        raise RuntimeError("synthetic snapshot failure")

    monkeypatch.setattr(commerce, "refresh_appointment_payment_snapshots", fail_snapshot)
    with pytest.raises(RuntimeError, match="synthetic snapshot failure"):
        post(ctx)
    assert_no_new_usage(ctx)


def test_additional_service_standard_pricing_path_unchanged(ctx):
    result = post(ctx, package_id=None, key="standard-path", patient_package_id=None)
    assert result.status_code == 201, result.text
    due = summary(ctx)
    assert due["additional_services_total_minor"] == 20000
    assert due["price_minor"] == 20000
    assert state(ctx)["face_remaining"] == 2


def test_pulse_and_package_combination_rejected_without_mutation(ctx):
    r = post(ctx, pulse_mode="use_balance", pulses_used=20)
    assert r.status_code == 422
    assert_no_new_usage(ctx)

def test_existing_product_and_payment_remain_unchanged(ctx):
    with ctx["sessions"]() as db:
        product = ClinicProduct(
            workspace_id=ctx["workspace"].id,
            name="Synthetic Product",
            quantity_on_hand=12,
        )
        db.add(product)
        db.flush()
        db.add(AppointmentProductLine(
            workspace_id=ctx["workspace"].id,
            appointment_id=ctx["appointment"].id,
            product_id=product.id,
            product_name=product.name,
            quantity=1,
            unit_price_minor=10000,
            currency="EGP",
        ))
        payment = PaymentTransaction(
            workspace_id=ctx["workspace"].id,
            appointment_id=ctx["appointment"].id,
            patient_id=ctx["patient"].id,
            transaction_type="payment",
            amount_minor=5000,
            currency="EGP",
            payment_method="cash",
            source="staff",
        )
        db.add(payment)
        db.flush()
        db.add(PaymentAllocation(
            workspace_id=ctx["workspace"].id,
            appointment_id=ctx["appointment"].id,
            transaction_id=payment.id,
            amount_minor=5000,
        ))
        db.commit()
    before = summary(ctx)
    assert (before["price_minor"], before["balance_minor"]) == (10000, 5000)
    response = post(ctx)
    assert response.status_code == 201, response.text
    after = summary(ctx)
    assert (after["price_minor"], after["balance_minor"]) == (10000, 5000)
    assert after["products_total_minor"] == 10000
    assert after["additional_services_total_minor"] == 0
    assert state(ctx)["transactions"] == 1
    with ctx["sessions"]() as db:
        assert db.scalar(select(func.count(AppointmentProductLine.id)).where(
            AppointmentProductLine.appointment_id == ctx["appointment"].id,
        )) == 1

def _another_authorized_service(ctx):
    """A genuinely different, doctor-authorized laser service on this visit."""
    with ctx["sessions"]() as db:
        other = Service(
            workspace_id=ctx["workspace"].id,
            name="Arms", slug="synthetic-arms",
            operational_category="laser", requires_laser_device=True,
            duration_minutes=15, price_minor=8000, currency="EGP",
        )
        db.add(other)
        db.flush()
        db.add_all([
            DoctorService(
                workspace_id=ctx["workspace"].id,
                doctor_id=ctx["doctor"].id, service_id=other.id,
            ),
            ServiceDevicePrice(
                workspace_id=ctx["workspace"].id,
                service_id=other.id, device_key="candela",
                device_name="Candela", duration_minutes=15,
                price_minor=8000, currency="EGP",
            ),
        ])
        db.commit()
        return other.id


def _assert_rejected_without_side_effects(ctx, response, before):
    assert response.status_code == 409, response.text
    assert "Idempotency key was already used" in response.text
    assert state(ctx) == before["state"]
    after_summary = summary(ctx)
    assert (
        after_summary["price_minor"],
        after_summary["balance_minor"],
        after_summary["additional_services_total_minor"],
        after_summary["pulse_overage_total_minor"],
    ) == before["financial"]


def _financial_snapshot(ctx):
    charge = summary(ctx)
    return {
        "state": state(ctx),
        "financial": (
            charge["price_minor"],
            charge["balance_minor"],
            charge["additional_services_total_minor"],
            charge["pulse_overage_total_minor"],
        ),
    }


@pytest.mark.parametrize("second_intent", ["standard", "pulse"])
def test_f01_package_first_rejects_same_key_other_service_intent(ctx, second_intent):
    other_service_id = _another_authorized_service(ctx)
    key = "f01-package-first-" + second_intent
    original = post(ctx, key=key)
    assert original.status_code == 201, original.text
    before = _financial_snapshot(ctx)
    replacement = (
        {"patient_package_id": None, "pulse_mode": "none"}
        if second_intent == "standard"
        else {"patient_package_id": None, "pulse_mode": "overage", "pulses_used": 10}
    )
    attempted = post(
        ctx, key=key, service_id=other_service_id, **replacement
    )
    _assert_rejected_without_side_effects(ctx, attempted, before)


def test_f01_standard_first_rejects_package_with_same_key(ctx):
    other_service_id = _another_authorized_service(ctx)
    key = "f01-standard-first"
    standard = post(
        ctx, key=key, service_id=other_service_id, patient_package_id=None,
    )
    assert standard.status_code == 201, standard.text
    before = _financial_snapshot(ctx)
    assert before["financial"][0] == 8000
    attempted = post(ctx, key=key)
    _assert_rejected_without_side_effects(ctx, attempted, before)
    assert state(ctx)["face_remaining"] == 2


def test_f01_standard_same_key_replays_its_line_and_does_not_double_charge(ctx):
    other_service_id = _another_authorized_service(ctx)
    first = post(
        ctx, key="f01-standard-replay", service_id=other_service_id,
        patient_package_id=None,
    )
    assert first.status_code == 201, first.text
    before = _financial_snapshot(ctx)
    again = post(
        ctx, key="f01-standard-replay", service_id=other_service_id,
        patient_package_id=None,
    )
    assert again.status_code == 201, again.text
    assert again.json()["id"] == first.json()["id"]
    assert _financial_snapshot(ctx) == before


def _configure_synthetic_pulse_overage(ctx):
    with ctx["sessions"]() as db:
        db.add(PulseBillingSettings(
            workspace_id=ctx["workspace"].id, device_key="candela",
            overage_price_minor=100, currency="EGP",
        ))
        db.commit()


def test_f01_pulse_first_rejects_package_with_same_key(ctx):
    other_service_id = _another_authorized_service(ctx)
    _configure_synthetic_pulse_overage(ctx)
    key = "f01-pulse-first"
    pulse = post(
        ctx, key=key, service_id=other_service_id,
        patient_package_id=None, pulse_mode="overage", pulses_used=10,
    )
    assert pulse.status_code == 201, pulse.text
    assert pulse.json()["billing_context"] == "pulse_prepaid"
    before = _financial_snapshot(ctx)
    assert before["financial"][0] == 1000
    attempted = post(ctx, key=key)
    _assert_rejected_without_side_effects(ctx, attempted, before)
    assert state(ctx)["face_remaining"] == 2


def test_f01_pulse_replay_and_changed_pulse_quantity(ctx):
    other_service_id = _another_authorized_service(ctx)
    _configure_synthetic_pulse_overage(ctx)
    request = {
        "key": "f01-pulse-replay", "service_id": other_service_id,
        "patient_package_id": None, "pulse_mode": "overage", "pulses_used": 8,
    }
    first = post(ctx, **request)
    assert first.status_code == 201, first.text
    before = _financial_snapshot(ctx)
    identical = post(ctx, **request)
    assert identical.status_code == 201, identical.text
    assert identical.json()["id"] == first.json()["id"]
    assert _financial_snapshot(ctx) == before
    different = post(ctx, **(request | {"pulses_used": 9}))
    _assert_rejected_without_side_effects(ctx, different, before)


def test_f01_different_valid_keys_allow_genuinely_distinct_services(ctx):
    other_service_id = _another_authorized_service(ctx)
    first = post(ctx, key="f01-first-valid-service")
    assert first.status_code == 201, first.text
    second = post(
        ctx, key="f01-second-valid-service",
        service_id=other_service_id, patient_package_id=None,
    )
    assert second.status_code == 201, second.text
    assert first.json()["id"] != second.json()["id"]
    current = state(ctx)
    assert current["face_remaining"] == 1
    assert current["main_remaining"] == 1
    assert current["price"] == 50000
    assert current["transactions"] == 0
    assert len(current["lines"]) == 2
    assert len(current["usages"]) == 2
    financial = summary(ctx)
    assert financial["price_minor"] == 8000
    assert financial["additional_services_total_minor"] == 8000
    assert financial["balance_minor"] == 8000


def test_pg17_product_line_reschedule_guard_preserves_product_and_line(ctx):
    workspace_id = ctx["workspace"].id
    appointment_id = ctx["appointment"].id
    with ctx["sessions"]() as db:
        commerce.ensure_no_appointment_product_lines_before_rescheduling(
            db, workspace_id=workspace_id, appointment_id=appointment_id
        )

        product = ClinicProduct(
            workspace_id=workspace_id,
            name="Reschedule Guard Product",
            quantity_on_hand=12,
        )
        db.add(product)
        db.flush()
        product_id = product.id
        db.add(
            AppointmentProductLine(
                workspace_id=workspace_id,
                appointment_id=appointment_id,
                product_id=product.id,
                product_name=product.name,
                quantity=1,
                unit_price_minor=10000,
                currency="EGP",
            )
        )
        db.commit()

    with ctx["sessions"]() as db:
        with pytest.raises(commerce.AppointmentCommerceError, match="product line items"):
            commerce.ensure_no_appointment_product_lines_before_rescheduling(
                db, workspace_id=workspace_id, appointment_id=appointment_id
            )
        assert db.scalar(
            select(func.count(AppointmentProductLine.id)).where(
                AppointmentProductLine.workspace_id == workspace_id,
                AppointmentProductLine.appointment_id == appointment_id,
            )
        ) == 1
        assert db.get(ClinicProduct, product_id).quantity_on_hand == 12


def test_pg17_primary_service_change_validates_existing_additional_service_snapshot(ctx):
    workspace_id = ctx["workspace"].id
    appointment_id = ctx["appointment"].id
    with ctx["sessions"]() as db:
        db.add(
            AppointmentAdditionalService(
                workspace_id=workspace_id,
                appointment_id=appointment_id,
                service_id=ctx["face"].id,
                service_name="Face",
                unit_price_minor=20000,
                currency="EGP",
                laser_device_key="candela",
                laser_device_name="Candela",
                billing_context="standard",
            )
        )
        db.commit()

    with ctx["sessions"]() as db:
        commerce.validate_additional_services_for_primary_change(
            db,
            workspace_id=workspace_id,
            appointment_id=appointment_id,
            primary_service_id=ctx["primary"].id,
            doctor_id=ctx["doctor"].id,
            laser_device_key="candela",
            currency="EGP",
        )
        commerce.validate_additional_services_for_primary_change(
            db,
            workspace_id=workspace_id,
            appointment_id=appointment_id,
            primary_service_id=ctx["primary"].id,
            doctor_id=ctx["doctor"].id,
            laser_device_key="other",
            currency="EGP",
        )
        assert db.scalar(
            select(AppointmentAdditionalService.laser_device_key).where(
                AppointmentAdditionalService.workspace_id == workspace_id,
                AppointmentAdditionalService.appointment_id == appointment_id,
            )
        ) == "candela"
        assert db.scalar(
            select(func.count(AppointmentAdditionalService.id)).where(
                AppointmentAdditionalService.workspace_id == workspace_id,
                AppointmentAdditionalService.appointment_id == appointment_id,
            )
        ) == 1



def _add_package_backed_additional_visit(ctx, db, *, start_offset_days=40, device="candela"):
    if device != "candela":
        package = db.get(PatientPackage, ctx["face_pkg"].id)
        package.laser_device_key = device
        package.laser_device_name = device.title()
    start = ctx["start"] + timedelta(days=start_offset_days)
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
        currency="EGP",
        laser_device_key="candela",
        laser_device_name="Candela",
        status="confirmed",
        billing_context="standard",
    )
    db.add(appointment)
    db.flush()
    line = AppointmentAdditionalService(
        workspace_id=ctx["workspace"].id,
        appointment_id=appointment.id,
        service_id=ctx["face"].id,
        service_name="Face",
        unit_price_minor=20_000,
        currency="EGP",
        laser_device_key=device,
        laser_device_name=device.title(),
        patient_package_id=ctx["face_pkg"].id,
        billing_context="package_prepaid",
    )
    db.add(line)
    db.flush()
    usage = PackageUsage(
        workspace_id=ctx["workspace"].id,
        patient_package_id=ctx["face_pkg"].id,
        appointment_id=appointment.id,
        appointment_additional_service_id=line.id,
        sessions_used=1,
        status="reserved",
    )
    db.add(usage)
    db.flush()
    return appointment, line, usage


@pytest.mark.parametrize("device", ["candela", "other"])
def test_pg17_internal_reschedule_moves_additional_service_package_usage_and_consumes_on_replacement(
    ctx, monkeypatch, device
):
    start = ctx["start"] + timedelta(days=40)
    replacement_start = start + timedelta(days=2)
    with ctx["sessions"]() as db:
        appointment, line, usage = _add_package_backed_additional_visit(ctx, db, device=device)
        appointment_id, line_id, usage_id = appointment.id, line.id, usage.id
        db.commit()

    slot = SimpleNamespace(
        branch_id=ctx["appointment"].branch_id,
        doctor_id=ctx["doctor"].id,
        service_id=ctx["primary"].id,
        start_at=replacement_start,
        end_at=replacement_start + timedelta(minutes=30),
        busy_start_at=replacement_start,
        busy_end_at=replacement_start + timedelta(minutes=30),
        duration_minutes=30,
        price_minor=50_000,
        currency="EGP",
        laser_device_key="candela",
        laser_device_name="Candela",
    )
    monkeypatch.setattr(operations, "find_exact_slot", lambda **_kwargs: slot)
    monkeypatch.setattr(
        operations,
        "initial_confirmation_decision",
        lambda *_args, **_kwargs: SimpleNamespace(status="confirmed", confirmed_at=None),
    )
    monkeypatch.setattr(operations, "reallocate_appointment_payments_on_reschedule", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "release_appointment_pulse_usage", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "transfer_campaign_booking_conversion", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "add_appointment_history", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "cancel_pending_appointment_jobs", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "record_activity_event", lambda *_a, **_k: None)

    with ctx["sessions"]() as db:
        replacement, previous = operations.reschedule_appointment_operation(
            db,
            workspace=ctx["workspace"],
            appointment_id=appointment_id,
            requested_start_at=replacement_start,
            changed_by_user_id=ctx["user"].id,
            now=start - timedelta(days=1),
        )
        replacement_id = replacement.id
        assert previous.id == appointment_id
        db.commit()

        consume_visit_package_usages(
            db,
            appointment=replacement,
            used_at=replacement_start + timedelta(minutes=30),
        )
        db.commit()

    with ctx["sessions"]() as db:
        moved_line = db.get(AppointmentAdditionalService, line_id)
        moved_usage = db.get(PackageUsage, usage_id)
        assert moved_line.appointment_id == replacement_id
        assert moved_line.patient_package_id == ctx["face_pkg"].id
        assert moved_line.billing_context == "package_prepaid"
        assert moved_line.laser_device_key == device
        assert db.get(Appointment, replacement_id).laser_device_key == "candela"
        assert moved_line.unit_price_minor == 20_000
        assert moved_usage.appointment_id == replacement_id
        assert moved_usage.appointment_additional_service_id == line_id
        assert moved_usage.patient_package_id == ctx["face_pkg"].id
        assert moved_usage.sessions_used == 1
        assert moved_usage.status == "consumed"
        assert moved_usage.used_at == replacement_start + timedelta(minutes=30)
        assert db.scalar(
            select(func.count(PackageUsage.id)).where(
                PackageUsage.workspace_id == ctx["workspace"].id,
                PackageUsage.appointment_additional_service_id == line_id,
            )
        ) == 1


@pytest.mark.parametrize("device", ["candela", "other"])
def test_pg17_external_reschedule_moves_additional_service_package_usage_and_consumes_on_replacement(
    ctx, monkeypatch, device
):
    start = ctx["start"] + timedelta(days=40)
    replacement_start = start + timedelta(days=3)
    with ctx["sessions"]() as db:
        appointment, line, usage = _add_package_backed_additional_visit(ctx, db, device=device)
        line_id, usage_id = line.id, usage.id
        desired = {
            "patient_id": appointment.patient_id,
            "branch_id": appointment.branch_id,
            "doctor_id": appointment.doctor_id,
            "service_id": appointment.service_id,
            "status": "confirmed",
            "start_at": replacement_start,
            "end_at": replacement_start + timedelta(minutes=30),
            "busy_start_at": replacement_start,
            "busy_end_at": replacement_start + timedelta(minutes=30),
            "duration_minutes": 30,
            "price_minor": appointment.price_minor,
            "currency": appointment.currency,
            "status_at": start - timedelta(days=1),
        }
        monkeypatch.setattr(sync_service, "reallocate_appointment_payments_on_reschedule", lambda *_a, **_k: None)
        monkeypatch.setattr(sync_service, "add_appointment_history", lambda *_a, **_k: None)
        monkeypatch.setattr(sync_service, "cancel_pending_appointment_jobs", lambda *_a, **_k: None)
        monkeypatch.setattr(sync_service, "record_activity_event", lambda *_a, **_k: None)

        replacement = sync_service._replace_external_appointment(
            db,
            workspace=ctx["workspace"],
            current=appointment,
            desired=desired,
            external_id="pg17-external-additional-package",
            run_id=uuid4(),
        )
        replacement_id = replacement.id
        db.commit()

        consume_visit_package_usages(
            db,
            appointment=replacement,
            used_at=replacement_start + timedelta(minutes=30),
        )
        db.commit()

    with ctx["sessions"]() as db:
        moved_line = db.get(AppointmentAdditionalService, line_id)
        moved_usage = db.get(PackageUsage, usage_id)
        assert moved_line.appointment_id == replacement_id
        assert moved_line.patient_package_id == ctx["face_pkg"].id
        assert moved_line.billing_context == "package_prepaid"
        assert moved_line.laser_device_key == device
        assert db.get(Appointment, replacement_id).laser_device_key == "candela"
        assert moved_usage.appointment_id == replacement_id
        assert moved_usage.appointment_additional_service_id == line_id
        assert moved_usage.patient_package_id == ctx["face_pkg"].id
        assert moved_usage.sessions_used == 1
        assert moved_usage.status == "consumed"
        assert moved_usage.used_at == replacement_start + timedelta(minutes=30)
        assert db.scalar(
            select(func.count(PackageUsage.id)).where(
                PackageUsage.workspace_id == ctx["workspace"].id,
                PackageUsage.appointment_additional_service_id == line_id,
            )
        ) == 1


def test_pg17_product_addition_serializes_with_reschedule_and_does_not_deduct_stock(ctx):
    with ctx["sessions"]() as db:
        appointment = db.get(Appointment, ctx["appointment"].id)
        appointment.status = "confirmed"
        product = ClinicProduct(
            workspace_id=ctx["workspace"].id,
            name="Concurrent Product Guard",
            quantity_on_hand=12,
        )
        db.add(product)
        db.commit()
        product_id = product.id

    with ctx["sessions"]() as reschedule_db:
        locked = reschedule_db.scalar(
            select(Appointment)
            .where(Appointment.id == ctx["appointment"].id)
            .with_for_update()
        )
        locked.status = "rescheduled"
        with ctx["sessions"]() as product_db:
            product_db.execute(text("SET LOCAL lock_timeout = '150ms'"))
            with pytest.raises(DBAPIError):
                inventory_service.add_appointment_product(
                    product_db,
                    workspace_id=ctx["workspace"].id,
                    appointment_id=ctx["appointment"].id,
                    product_id=product_id,
                    quantity=1,
                    unit_price_minor=1_000,
                    created_by_user_id=ctx["user"].id,
                )
            product_db.rollback()
        reschedule_db.commit()

    with ctx["sessions"]() as db:
        with pytest.raises(inventory_service.InventoryOperationError, match="status"):
            inventory_service.add_appointment_product(
                db,
                workspace_id=ctx["workspace"].id,
                appointment_id=ctx["appointment"].id,
                product_id=product_id,
                quantity=1,
                unit_price_minor=1_000,
                created_by_user_id=ctx["user"].id,
            )
        assert db.get(ClinicProduct, product_id).quantity_on_hand == 12
        assert db.scalar(
            select(func.count(AppointmentProductLine.id)).where(
                AppointmentProductLine.workspace_id == ctx["workspace"].id,
                AppointmentProductLine.appointment_id == ctx["appointment"].id,
            )
        ) == 0


def test_pg17_external_sync_waits_for_appointment_lock_and_rechecks_idempotency(ctx, monkeypatch):
    external_id = "pg17-appointment-lock"
    with ctx["sessions"]() as db:
        appointment = db.get(Appointment, ctx["appointment"].id)
        integration = ClinicIntegration(
            workspace_id=ctx["workspace"].id,
            mode="external_api",
            adapter_key="tia_database",
            status="active",
        )
        db.add(integration)
        db.flush()
        db.add(
            ClinicIntegrationEntityLink(
                workspace_id=ctx["workspace"].id,
                entity_type="appointment",
                canonical_id=str(appointment.id),
                external_id=external_id,
                metadata_json={
                    "ownership": "external_sync",
                    "sync_fingerprint": "same-fingerprint",
                    "applied_model_fingerprint": "same-fingerprint",
                    "source_updated_at": None,
                },
            )
        )
        db.commit()

    monkeypatch.setattr(sync_service, "_appointment_payload", lambda *_a, **_k: ({}, {}, None))
    monkeypatch.setattr(sync_service, "_appointment_desired_model_payload", lambda _desired: {})
    monkeypatch.setattr(sync_service, "_appointment_model_payload", lambda _appointment: {})
    monkeypatch.setattr(sync_service, "_fingerprint", lambda _payload: "same-fingerprint")
    record = SimpleNamespace(external_id=external_id)

    with ctx["sessions"]() as appointment_writer:
        appointment_writer.scalar(
            select(Appointment)
            .where(Appointment.id == ctx["appointment"].id)
            .with_for_update()
        )
        with ctx["sessions"]() as sync_db:
            sync_db.execute(text("SET LOCAL lock_timeout = '150ms'"))
            with pytest.raises(DBAPIError):
                sync_service._sync_appointment(
                    sync_db,
                    workspace=ctx["workspace"],
                    record=record,
                    run_id=uuid4(),
                )
            sync_db.rollback()
        appointment_writer.commit()

    with ctx["sessions"]() as db:
        assert sync_service._sync_appointment(
            db,
            workspace=ctx["workspace"],
            record=record,
            run_id=uuid4(),
        ) == "skipped"



def test_pg17_additional_service_addition_serializes_with_reschedule_and_rechecks_status(ctx):
    with ctx["sessions"]() as db:
        appointment = db.get(Appointment, ctx["appointment"].id)
        appointment.status = "confirmed"
        db.commit()

    with ctx["sessions"]() as reschedule_db:
        locked = reschedule_db.scalar(
            select(Appointment)
            .where(Appointment.id == ctx["appointment"].id)
            .with_for_update()
        )
        locked.status = "rescheduled"
        with ctx["sessions"]() as service_db:
            service_db.execute(text("SET LOCAL lock_timeout = '150ms'"))
            with pytest.raises(DBAPIError):
                commerce.add_additional_service(
                    service_db,
                    workspace_id=ctx["workspace"].id,
                    appointment_id=ctx["appointment"].id,
                    service_id=ctx["face"].id,
                    created_by_user_id=ctx["user"].id,
                    laser_device_key="candela",
                )
            service_db.rollback()
        reschedule_db.commit()

    with ctx["sessions"]() as db:
        with pytest.raises(commerce.AppointmentCommerceError, match="rescheduled appointment"):
            commerce.add_additional_service(
                db,
                workspace_id=ctx["workspace"].id,
                appointment_id=ctx["appointment"].id,
                service_id=ctx["face"].id,
                created_by_user_id=ctx["user"].id,
                laser_device_key="candela",
            )
        assert db.scalar(
            select(func.count(AppointmentAdditionalService.id)).where(
                AppointmentAdditionalService.workspace_id == ctx["workspace"].id,
                AppointmentAdditionalService.appointment_id == ctx["appointment"].id,
            )
        ) == 0
        assert package_read(db, db.get(PatientPackage, ctx["face_pkg"].id)).sessions_remaining == 2


def _reschedule_integrity_snapshot(db, workspace_id):
    snapshot = {}
    for model in (Appointment, AppointmentAdditionalService, PackageUsage):
        rows = db.scalars(
            select(model).where(model.workspace_id == workspace_id)
        ).all()
        values = [
            (
                str(row.id),
                tuple(
                    (column.name, repr(getattr(row, column.name)))
                    for column in model.__table__.columns
                ),
            )
            for row in rows
        ]
        snapshot[model.__tablename__] = tuple(
            sorted(values, key=lambda item: item[0])
        )
    return snapshot


def _corrupt_additional_package_usage(ctx, db, *, corruption, usage):
    if corruption == "missing_usage":
        db.delete(usage)
    elif corruption == "package_mismatch":
        usage.patient_package_id = ctx["main_pkg"].id
    elif corruption == "appointment_mismatch":
        decoy, _, _ = _add_package_backed_additional_visit(
            ctx, db, start_offset_days=41
        )
        usage.appointment_id = decoy.id
    elif corruption == "service_mismatch":
        _, decoy_line, decoy_usage = _add_package_backed_additional_visit(
            ctx, db, start_offset_days=41
        )
        db.delete(decoy_usage)
        db.flush()
        usage.appointment_additional_service_id = decoy_line.id
    else:
        raise AssertionError(f"Unknown package-usage corruption: {corruption}")
    db.flush()


@pytest.mark.parametrize(
    "corruption",
    [
        "missing_usage",
        "package_mismatch",
        "appointment_mismatch",
        "service_mismatch",
    ],
)
@pytest.mark.parametrize("reschedule_path", ["internal", "external"])
def test_pg17_inconsistent_additional_package_usage_rejects_reschedule_atomically(
    ctx, monkeypatch, corruption, reschedule_path
):
    start = ctx["start"] + timedelta(days=40)
    with ctx["sessions"]() as db:
        appointment, _, usage = _add_package_backed_additional_visit(ctx, db)
        appointment_id = appointment.id
        _corrupt_additional_package_usage(
            ctx,
            db,
            corruption=corruption,
            usage=usage,
        )
        db.commit()

    with ctx["sessions"]() as db:
        before = _reschedule_integrity_snapshot(db, ctx["workspace"].id)
        original = db.get(Appointment, appointment_id)
        if reschedule_path == "internal":
            replacement_start = start + timedelta(days=2)
            slot = SimpleNamespace(
                branch_id=original.branch_id,
                doctor_id=original.doctor_id,
                service_id=original.service_id,
                start_at=replacement_start,
                end_at=replacement_start + timedelta(minutes=30),
                busy_start_at=replacement_start,
                busy_end_at=replacement_start + timedelta(minutes=30),
                duration_minutes=30,
                price_minor=original.price_minor,
                currency=original.currency,
                laser_device_key=original.laser_device_key,
                laser_device_name=original.laser_device_name,
            )
            monkeypatch.setattr(operations, "find_exact_slot", lambda **_kwargs: slot)
            monkeypatch.setattr(
                operations,
                "initial_confirmation_decision",
                lambda *_args, **_kwargs: SimpleNamespace(
                    status="confirmed", confirmed_at=None
                ),
            )
            monkeypatch.setattr(
                operations,
                "reallocate_appointment_payments_on_reschedule",
                lambda *_args, **_kwargs: None,
            )
            monkeypatch.setattr(
                operations, "release_appointment_pulse_usage", lambda *_args, **_kwargs: None
            )
            monkeypatch.setattr(
                operations,
                "transfer_campaign_booking_conversion",
                lambda *_args, **_kwargs: None,
            )
            monkeypatch.setattr(
                operations, "add_appointment_history", lambda *_args, **_kwargs: None
            )
            monkeypatch.setattr(
                operations,
                "cancel_pending_appointment_jobs",
                lambda *_args, **_kwargs: None,
            )
            monkeypatch.setattr(
                operations, "record_activity_event", lambda *_args, **_kwargs: None
            )

            with pytest.raises(operations.AppointmentOperationError):
                operations.reschedule_appointment_operation(
                    db,
                    workspace=ctx["workspace"],
                    appointment_id=appointment_id,
                    requested_start_at=replacement_start,
                    changed_by_user_id=ctx["user"].id,
                    now=start - timedelta(days=1),
                )
            # Match the booking route's explicit rollback on operation errors.
            db.rollback()
        else:
            replacement_start = start + timedelta(days=3)
            desired = {
                "patient_id": original.patient_id,
                "branch_id": original.branch_id,
                "doctor_id": original.doctor_id,
                "service_id": original.service_id,
                "status": "confirmed",
                "start_at": replacement_start,
                "end_at": replacement_start + timedelta(minutes=30),
                "busy_start_at": replacement_start,
                "busy_end_at": replacement_start + timedelta(minutes=30),
                "duration_minutes": original.duration_minutes,
                "price_minor": original.price_minor,
                "currency": original.currency,
                "status_at": start - timedelta(days=1),
            }
            with pytest.raises(sync_service.ClinicSyncRecordError) as error:
                # External sync wraps each record in a savepoint; preserve that
                # transaction boundary while allowing the page to record failure.
                with db.begin_nested():
                    sync_service._replace_external_appointment(
                        db,
                        workspace=ctx["workspace"],
                        current=original,
                        desired=desired,
                        external_id=f"pg17-invalid-package-{corruption}",
                        run_id=uuid4(),
                    )
            assert error.value.code == "additional_service_transfer_conflict"
            db.commit()

    with ctx["sessions"]() as db:
        after = _reschedule_integrity_snapshot(db, ctx["workspace"].id)
        assert after == before
        assert db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.rescheduled_from_appointment_id == appointment_id,
            )
        ) == 0
        assert db.get(Appointment, appointment_id).status == "confirmed"


def test_pg17_external_sync_refreshes_preloaded_appointment_after_lock_wait(ctx, monkeypatch):
    external_id = "pg17-stale-identity-map-refresh"
    with ctx["sessions"]() as db:
        appointment = db.get(Appointment, ctx["appointment"].id)
        appointment.status = "confirmed"
        initial_price = appointment.price_minor
        db.add(
            ClinicIntegration(
                workspace_id=ctx["workspace"].id,
                mode="external_api",
                adapter_key="tia_database",
                status="active",
            )
        )
        db.flush()
        db.add(
            ClinicIntegrationEntityLink(
                workspace_id=ctx["workspace"].id,
                entity_type="appointment",
                canonical_id=str(appointment.id),
                external_id=external_id,
                metadata_json={
                    "ownership": "external_sync",
                    "sync_fingerprint": "source:unchanged",
                    "applied_model_fingerprint": f"model:{initial_price}",
                    "source_updated_at": None,
                },
            )
        )
        db.commit()
        appointment_id = appointment.id

    desired = {
        "patient_id": ctx["appointment"].patient_id,
        "branch_id": ctx["appointment"].branch_id,
        "doctor_id": ctx["appointment"].doctor_id,
        "service_id": ctx["appointment"].service_id,
        "status": "confirmed",
        "start_at": ctx["appointment"].start_at,
        "end_at": ctx["appointment"].end_at,
        "busy_start_at": ctx["appointment"].busy_start_at,
        "busy_end_at": ctx["appointment"].busy_end_at,
        "duration_minutes": ctx["appointment"].duration_minutes,
        "price_minor": initial_price,
        "currency": ctx["appointment"].currency,
        "status_at": ctx["start"],
    }

    monkeypatch.setattr(
        sync_service,
        "_appointment_payload",
        lambda *_args, **_kwargs: ({"source_revision": "unchanged"}, desired, None),
    )
    monkeypatch.setattr(
        sync_service,
        "_appointment_desired_model_payload",
        lambda _desired: {"price_minor": initial_price},
    )
    monkeypatch.setattr(
        sync_service,
        "_appointment_model_payload",
        lambda row: {"price_minor": row.price_minor},
    )
    monkeypatch.setattr(
        sync_service,
        "_fingerprint",
        lambda payload: (
            f"model:{payload['price_minor']}"
            if "price_minor" in payload
            else "source:unchanged"
        ),
    )

    writer_db = ctx["sessions"]()
    writer_pid = writer_db.scalar(text("SELECT pg_backend_pid()"))
    writer_appointment = writer_db.scalar(
        select(Appointment)
        .where(Appointment.id == appointment_id)
        .with_for_update()
    )
    changed_price = initial_price + 12_345
    writer_appointment.price_minor = changed_price

    preload_complete = threading.Event()
    start_sync = threading.Event()
    appointment_lock_query_started = threading.Event()
    worker_state = {}
    engine = ctx["sessions"].kw["bind"]

    def before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _many):
        normalized = " ".join(statement.lower().split())
        if "from appointments" in normalized and "for update" in normalized:
            appointment_lock_query_started.set()

    event.listen(engine, "before_cursor_execute", before_cursor_execute)

    def run_sync():
        try:
            with ctx["sessions"]() as sync_db:
                stale_appointment = sync_db.get(Appointment, appointment_id)
                worker_state["preloaded_price"] = stale_appointment.price_minor
                worker_state["sync_pid"] = sync_db.scalar(
                    text("SELECT pg_backend_pid()")
                )
                preload_complete.set()
                if not start_sync.wait(timeout=10):
                    raise AssertionError("Timed out waiting to start external sync.")
                worker_state["outcome"] = sync_service._sync_appointment(
                    sync_db,
                    workspace=ctx["workspace"],
                    record=SimpleNamespace(external_id=external_id),
                    run_id=uuid4(),
                )
                sync_db.commit()
        except BaseException as exc:
            worker_state["error"] = exc

    worker = threading.Thread(target=run_sync, daemon=True)
    blocked_by_writer = False
    try:
        worker.start()
        assert preload_complete.wait(timeout=10)
        assert worker_state["preloaded_price"] == initial_price
        start_sync.set()
        assert appointment_lock_query_started.wait(timeout=10)

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with ctx["sessions"]() as observer:
                blockers = observer.scalar(
                    text("SELECT pg_blocking_pids(:pid)"),
                    {"pid": worker_state["sync_pid"]},
                )
            if writer_pid in blockers:
                blocked_by_writer = True
                break
            time.sleep(0.02)
        assert blocked_by_writer, "External sync did not wait on the writer's appointment lock."

        writer_db.commit()
        worker.join(timeout=10)
        assert not worker.is_alive(), "External sync worker did not finish after lock release."
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)
        if writer_db.in_transaction():
            writer_db.rollback()
        writer_db.close()
        if worker.is_alive():
            worker.join(timeout=10)

    error = worker_state.get("error")
    assert isinstance(error, sync_service.ClinicSyncRecordError)
    assert error.code == "source_authority_conflict"
    assert "outcome" not in worker_state

    with ctx["sessions"]() as db:
        persisted = db.get(Appointment, appointment_id)
        link = db.scalar(
            select(ClinicIntegrationEntityLink).where(
                ClinicIntegrationEntityLink.workspace_id == ctx["workspace"].id,
                ClinicIntegrationEntityLink.entity_type == "appointment",
                ClinicIntegrationEntityLink.external_id == external_id,
            )
        )
        assert persisted.price_minor == changed_price
        assert link.metadata_json["applied_model_fingerprint"] == f"model:{initial_price}"
        assert db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.rescheduled_from_appointment_id == appointment_id,
            )
        ) == 0


def _make_pg17_pulse_pack(ctx, db, *, origin_appointment_id=None, device="candela"):
    offer = PulsePackOffer(
        workspace_id=ctx["workspace"].id,
        device_key=device,
        device_name=device.title(),
        pulses_count=1000,
        price_minor=10_000,
        currency="EGP",
        is_active=True,
    )
    db.add(offer)
    db.flush()
    pack = PatientPulsePack(
        workspace_id=ctx["workspace"].id,
        patient_id=ctx["patient"].id,
        pulse_pack_offer_id=offer.id,
        origin_appointment_id=origin_appointment_id,
        purchase_transaction_id=None,
        created_by_user_id=ctx["user"].id,
        device_key=device,
        device_name=device.title(),
        pulses_purchased=1000,
        sale_price_minor=10_000,
        standalone_pulse_price_minor_at_purchase=100,
        currency="EGP",
        purchased_at=ctx["start"] - timedelta(days=5),
        status="active",
    )
    db.add(pack)
    db.flush()
    return pack


def _external_reschedule_desired(appointment, replacement_start):
    duration = int(appointment.duration_minutes)
    return {
        "patient_id": appointment.patient_id,
        "branch_id": appointment.branch_id,
        "doctor_id": appointment.doctor_id,
        "service_id": appointment.service_id,
        "status": "confirmed",
        "start_at": replacement_start,
        "end_at": replacement_start + timedelta(minutes=duration),
        "busy_start_at": replacement_start,
        "busy_end_at": replacement_start + timedelta(minutes=duration),
        "duration_minutes": duration,
        "price_minor": appointment.price_minor,
        "currency": appointment.currency,
        "status_at": replacement_start - timedelta(days=1),
    }


def _stub_external_reschedule_side_effects(monkeypatch):
    monkeypatch.setattr(sync_service, "add_appointment_history", lambda *_a, **_k: None)
    monkeypatch.setattr(sync_service, "cancel_pending_appointment_jobs", lambda *_a, **_k: None)
    monkeypatch.setattr(sync_service, "record_activity_event", lambda *_a, **_k: None)


def _stub_internal_reschedule_side_effects(monkeypatch, ctx, replacement_start):
    slot = SimpleNamespace(
        branch_id=ctx["appointment"].branch_id,
        doctor_id=ctx["doctor"].id,
        service_id=ctx["primary"].id,
        start_at=replacement_start,
        end_at=replacement_start + timedelta(minutes=30),
        busy_start_at=replacement_start,
        busy_end_at=replacement_start + timedelta(minutes=30),
        duration_minutes=30,
        price_minor=50_000,
        currency="EGP",
        laser_device_key="candela",
        laser_device_name="Candela",
    )
    monkeypatch.setattr(operations, "find_exact_slot", lambda **_kwargs: slot)
    monkeypatch.setattr(
        operations,
        "initial_confirmation_decision",
        lambda *_args, **_kwargs: SimpleNamespace(status="confirmed", confirmed_at=None),
    )
    monkeypatch.setattr(operations, "transfer_campaign_booking_conversion", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "add_appointment_history", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "cancel_pending_appointment_jobs", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "record_activity_event", lambda *_a, **_k: None)


@pytest.mark.parametrize("device", ["candela", "other"])
def test_pg17_internal_reschedule_moves_additional_service_pulse_usage_with_line(ctx, monkeypatch, device):
    start = ctx["start"] + timedelta(days=40)
    replacement_start = start + timedelta(days=2)
    used_at = start - timedelta(hours=1)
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
            discount_minor=2_500,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
            billing_context="standard",
        )
        db.add(appointment)
        db.flush()
        line = AppointmentAdditionalService(
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            service_id=ctx["face"].id,
            service_name="Face",
            unit_price_minor=20_000,
            currency="EGP",
            laser_device_key=device,
            laser_device_name=device.title(),
            billing_context="pulse_prepaid",
            laser_pulses_used=120,
            pulse_resolution="balance",
            pulse_overage_charge_minor=0,
        )
        db.add(line)
        db.flush()
        pack = _make_pg17_pulse_pack(ctx, db, device=device)
        usage = PulseUsage(
            workspace_id=ctx["workspace"].id,
            patient_pulse_pack_id=pack.id,
            appointment_id=appointment.id,
            appointment_additional_service_id=line.id,
            pulses_used=100,
            status="consumed",
            used_at=used_at,
        )
        line.pulse_resolution = "overage"
        line.pulse_overage_unit_price_minor = 100
        line.pulse_overage_charge_minor = 2_000
        db.add(usage)
        db.commit()
        appointment_id, line_id, usage_id = appointment.id, line.id, usage.id

    slot = SimpleNamespace(
        branch_id=ctx["appointment"].branch_id,
        doctor_id=ctx["doctor"].id,
        service_id=ctx["primary"].id,
        start_at=replacement_start,
        end_at=replacement_start + timedelta(minutes=30),
        busy_start_at=replacement_start,
        busy_end_at=replacement_start + timedelta(minutes=30),
        duration_minutes=30,
        price_minor=50_000,
        currency="EGP",
        laser_device_key="candela",
        laser_device_name="Candela",
    )
    monkeypatch.setattr(operations, "find_exact_slot", lambda **_kwargs: slot)
    monkeypatch.setattr(
        operations,
        "initial_confirmation_decision",
        lambda *_args, **_kwargs: SimpleNamespace(status="confirmed", confirmed_at=None),
    )
    monkeypatch.setattr(operations, "transfer_campaign_booking_conversion", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "add_appointment_history", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "cancel_pending_appointment_jobs", lambda *_a, **_k: None)
    monkeypatch.setattr(operations, "record_activity_event", lambda *_a, **_k: None)

    with ctx["sessions"]() as db:
        replacement, previous = operations.reschedule_appointment_operation(
            db,
            workspace=ctx["workspace"],
            appointment_id=appointment_id,
            requested_start_at=replacement_start,
            changed_by_user_id=ctx["user"].id,
            now=start - timedelta(days=1),
        )
        replacement_id = replacement.id
        assert previous.id == appointment_id
        db.commit()

    with ctx["sessions"]() as db:
        moved_line = db.get(AppointmentAdditionalService, line_id)
        moved_usage = db.get(PulseUsage, usage_id)
        replacement = db.get(Appointment, replacement_id)
        assert moved_line.appointment_id == replacement_id
        assert moved_line.billing_context == "pulse_prepaid"
        assert moved_line.laser_device_key == device
        assert replacement.laser_device_key == "candela"
        assert db.get(PatientPulsePack, moved_usage.patient_pulse_pack_id).device_key == device
        assert moved_line.laser_pulses_used == 120
        assert moved_line.pulse_resolution == "overage"
        assert moved_line.pulse_overage_unit_price_minor == 100
        assert moved_line.pulse_overage_charge_minor == 2_000
        assert moved_usage.appointment_id == replacement_id
        assert moved_usage.appointment_additional_service_id == line_id
        assert moved_usage.pulses_used == 100
        assert moved_usage.status == "consumed"
        assert moved_usage.used_at == used_at
        assert replacement.discount_minor == 0
        assert db.get(Appointment, appointment_id).discount_minor == 2_500


def test_pg17_external_reschedule_transfers_primary_package_usage(ctx, monkeypatch):
    start = ctx["start"] + timedelta(days=50)
    with ctx["sessions"]() as db:
        appointment = Appointment(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            branch_id=ctx["appointment"].branch_id,
            doctor_id=ctx["doctor"].id,
            service_id=ctx["primary"].id,
            patient_package_id=ctx["main_pkg"].id,
            package_external_id="LOCAL-PACKAGE-PRIMARY",
            billing_context="package_prepaid",
            start_at=start,
            end_at=start + timedelta(minutes=30),
            busy_start_at=start,
            busy_end_at=start + timedelta(minutes=30),
            duration_minutes=30,
            price_minor=50_000,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
            payment_status="paid",
        )
        db.add(appointment)
        db.flush()
        usage = PackageUsage(
            workspace_id=ctx["workspace"].id,
            patient_package_id=ctx["main_pkg"].id,
            appointment_id=appointment.id,
            sessions_used=1,
            status="reserved",
        )
        db.add(usage)
        db.commit()
        appointment_id, usage_id = appointment.id, usage.id
        desired = _external_reschedule_desired(appointment, start + timedelta(days=1))

    _stub_external_reschedule_side_effects(monkeypatch)
    with ctx["sessions"]() as db:
        current = db.get(Appointment, appointment_id)
        replacement = sync_service._replace_external_appointment(
            db,
            workspace=ctx["workspace"],
            current=current,
            desired=desired,
            external_id="pg17-primary-package-transfer",
            run_id=uuid4(),
        )
        replacement_id = replacement.id
        db.commit()

    with ctx["sessions"]() as db:
        replacement = db.get(Appointment, replacement_id)
        moved_usage = db.get(PackageUsage, usage_id)
        assert replacement.patient_package_id == ctx["main_pkg"].id
        assert replacement.billing_context == "package_prepaid"
        assert replacement.package_external_id == "LOCAL-PACKAGE-PRIMARY"
        assert moved_usage.appointment_id == replacement_id
        assert moved_usage.patient_package_id == ctx["main_pkg"].id
        assert moved_usage.status == "reserved"


def test_pg17_external_reschedule_preserves_primary_pulse_completion_state(ctx, monkeypatch):
    start = ctx["start"] + timedelta(days=55)
    used_at = start - timedelta(hours=1)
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
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            laser_pulses_used=120,
            billing_context="pulse_prepaid",
            status="confirmed",
        )
        db.add(appointment)
        db.flush()
        pack = _make_pg17_pulse_pack(ctx, db)
        usage = PulseUsage(
            workspace_id=ctx["workspace"].id,
            patient_pulse_pack_id=pack.id,
            appointment_id=appointment.id,
            pulses_used=120,
            status="consumed",
            used_at=used_at,
        )
        settlement = AppointmentPulseSettlement(
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            pulses_used=120,
            pulses_from_balance=120,
            deficit_pulses=0,
            resolution="balance",
            overage_charge_minor=0,
            resolved_at=used_at,
        )
        db.add_all([usage, settlement])
        db.commit()
        appointment_id, usage_id, settlement_id = appointment.id, usage.id, settlement.id
        desired = _external_reschedule_desired(appointment, start + timedelta(days=1))

    _stub_external_reschedule_side_effects(monkeypatch)
    with ctx["sessions"]() as db:
        current = db.get(Appointment, appointment_id)
        replacement = sync_service._replace_external_appointment(
            db,
            workspace=ctx["workspace"],
            current=current,
            desired=desired,
            external_id="pg17-primary-pulse-transfer",
            run_id=uuid4(),
        )
        replacement_id = replacement.id
        db.commit()

    from app.services.pulse_billing import require_pulse_settlement_before_completion

    with ctx["sessions"]() as db:
        replacement = db.get(Appointment, replacement_id)
        moved_usage = db.get(PulseUsage, usage_id)
        moved_settlement = db.get(AppointmentPulseSettlement, settlement_id)
        assert replacement.billing_context == "pulse_prepaid"
        assert replacement.laser_pulses_used == 120
        assert moved_usage.appointment_id == replacement_id
        assert moved_usage.status == "consumed"
        assert moved_usage.used_at == used_at
        assert moved_settlement.appointment_id == replacement_id
        assert moved_settlement.resolution == "balance"
        require_pulse_settlement_before_completion(db, appointment=replacement)


@pytest.mark.parametrize("discount_minor", [0, 5_000])
@pytest.mark.parametrize("replacement_price", [50_000, 60_000])
def test_pg17_external_reschedule_does_not_transfer_discount(ctx, monkeypatch, discount_minor, replacement_price):
    start = ctx["start"] + timedelta(days=60)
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
            discount_minor=discount_minor,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(appointment)
        db.commit()
        appointment_id = appointment.id
        desired = _external_reschedule_desired(appointment, start + timedelta(days=1))

    desired["price_minor"] = replacement_price
    _stub_external_reschedule_side_effects(monkeypatch)
    with ctx["sessions"]() as db:
        current = db.get(Appointment, appointment_id)
        replacement = sync_service._replace_external_appointment(
            db,
            workspace=ctx["workspace"],
            current=current,
            desired=desired,
            external_id="pg17-discount-transfer",
            run_id=uuid4(),
        )
        replacement_id = replacement.id
        db.commit()

    with ctx["sessions"]() as db:
        replacement = db.get(Appointment, replacement_id)
        assert replacement.discount_minor == 0
        assert db.get(Appointment, appointment_id).discount_minor == discount_minor
        assert replacement.price_minor == replacement_price
        assert replacement.amount_paid_minor == 0
        assert replacement.payment_status == "unpaid"


def test_pg17_reschedule_moves_service_payments_but_keeps_package_and_pulse_sales_on_origin(ctx):
    from app.services.payments import reallocate_appointment_payments_on_reschedule

    start = ctx["start"] + timedelta(days=65)
    with ctx["sessions"]() as db:
        old = Appointment(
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
            status="rescheduled",
        )
        db.add(old)
        db.flush()
        replacement_start = start + timedelta(days=2)
        replacement = Appointment(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            branch_id=old.branch_id,
            doctor_id=old.doctor_id,
            service_id=old.service_id,
            rescheduled_from_appointment_id=old.id,
            start_at=replacement_start,
            end_at=replacement_start + timedelta(minutes=30),
            busy_start_at=replacement_start,
            busy_end_at=replacement_start + timedelta(minutes=30),
            duration_minutes=30,
            price_minor=50_000,
            discount_minor=0,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(replacement)
        db.flush()

        package = PatientPackage(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            service_id=ctx["primary"].id,
            origin_appointment_id=old.id,
            name="Visit package sale",
            sessions_purchased=3,
            sale_price_minor=10_000,
            laser_device_key="candela",
            laser_device_name="Candela",
            purchased_at=start - timedelta(days=2),
            currency="EGP",
            status="active",
        )
        db.add(package)
        db.flush()
        pulse_pack = _make_pg17_pulse_pack(ctx, db, origin_appointment_id=old.id)

        def make_transaction(
            amount,
            *,
            transaction_type="payment",
            package_id=None,
            pulse_pack_id=None,
            reference_id=None,
        ):
            return PaymentTransaction(
                workspace_id=ctx["workspace"].id,
                appointment_id=old.id,
                origin_appointment_id=old.id,
                patient_id=ctx["patient"].id,
                created_by_user_id=ctx["user"].id,
                reference_transaction_id=reference_id,
                patient_package_id=package_id,
                patient_pulse_pack_id=pulse_pack_id,
                transaction_type=transaction_type,
                amount_minor=amount,
                currency="EGP",
                payment_method="cash",
                source="legacy_backfill",
                created_at=start,
            )

        service_payment = make_transaction(20_000)
        package_payment = make_transaction(10_000, package_id=package.id)
        pulse_payment = make_transaction(10_000, pulse_pack_id=pulse_pack.id)
        db.add_all([service_payment, package_payment, pulse_payment])
        db.flush()
        package.purchase_transaction_id = package_payment.id
        pulse_pack.purchase_transaction_id = pulse_payment.id
        assert pulse_pack.purchase_transaction_id == pulse_payment.id
        assert pulse_payment.patient_pulse_pack_id == pulse_pack.id

        service_refund = make_transaction(
            5_000, transaction_type="refund", reference_id=service_payment.id
        )
        package_refund = make_transaction(
            2_000, transaction_type="refund", reference_id=package_payment.id
        )
        pulse_refund = make_transaction(
            1_000, transaction_type="refund", reference_id=pulse_payment.id
        )
        db.add_all([service_refund, package_refund, pulse_refund])
        db.flush()

        transactions = [
            service_payment,
            package_payment,
            pulse_payment,
            service_refund,
            package_refund,
            pulse_refund,
        ]
        amounts = [20_000, 10_000, 10_000, 5_000, 2_000, 1_000]
        for transaction, amount in zip(transactions, amounts, strict=True):
            db.add(
                PaymentAllocation(
                    workspace_id=ctx["workspace"].id,
                    transaction_id=transaction.id,
                    appointment_id=old.id,
                    amount_minor=amount,
                    created_at=start,
                )
            )
        db.flush()

        reallocate_appointment_payments_on_reschedule(
            db,
            workspace_id=ctx["workspace"].id,
            from_appointment_id=old.id,
            to_appointment_id=replacement.id,
        )
        replacement_id = replacement.id
        old_id = old.id

        def allocation_appointment(transaction):
            return db.scalar(
                select(PaymentAllocation.appointment_id).where(
                    PaymentAllocation.workspace_id == ctx["workspace"].id,
                    PaymentAllocation.transaction_id == transaction.id,
                )
            )

        assert allocation_appointment(service_payment) == replacement_id
        assert allocation_appointment(service_refund) == replacement_id
        assert allocation_appointment(package_payment) == old_id
        assert allocation_appointment(package_refund) == old_id
        assert allocation_appointment(pulse_payment) == old_id
        assert allocation_appointment(pulse_refund) == old_id
        assert service_payment.appointment_id == replacement_id
        assert service_refund.appointment_id == replacement_id
        assert package_payment.appointment_id == old_id
        assert package_refund.appointment_id == old_id
        assert pulse_payment.appointment_id == old_id
        assert pulse_refund.appointment_id == old_id
        assert replacement.amount_paid_minor == 15_000
        assert replacement.payment_status == "partial"
        assert replacement.payment_method == "cash"
        assert replacement.discount_minor == 0
        assert package.origin_appointment_id == old_id
        assert pulse_pack.origin_appointment_id == old_id
        from app.services.payments import _appointment_charge_breakdown

        old_breakdown = _appointment_charge_breakdown(
            db, workspace_id=ctx["workspace"].id, appointment=old
        )
        assert old_breakdown[-1] == 20_000
        assert old.amount_paid_minor == 17_000
        db.commit()


@pytest.mark.parametrize("reschedule_path", ["internal", "external"])
def test_pg17_posted_service_payment_blocks_reschedule_before_replacement(
    ctx, monkeypatch, reschedule_path
):
    start = ctx["start"] + timedelta(days=75)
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
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(appointment)
        db.flush()
        payment = PaymentTransaction(
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            origin_appointment_id=appointment.id,
            patient_id=ctx["patient"].id,
            created_by_user_id=ctx["user"].id,
            transaction_type="payment",
            amount_minor=10_000,
            currency="EGP",
            payment_method="cash",
            source="legacy_backfill",
            created_at=start,
        )
        db.add(payment)
        db.flush()
        allocation = PaymentAllocation(
            workspace_id=ctx["workspace"].id,
            transaction_id=payment.id,
            appointment_id=appointment.id,
            amount_minor=10_000,
            created_at=start,
        )
        db.add(allocation)
        account = db.scalar(
            select(VaultAccount).where(
                VaultAccount.workspace_id == ctx["workspace"].id,
                VaultAccount.branch_id == appointment.branch_id,
                VaultAccount.kind == "reception",
                VaultAccount.currency == "EGP",
            )
        )
        if account is None:
            account = VaultAccount(
                workspace_id=ctx["workspace"].id,
                branch_id=appointment.branch_id,
                kind="reception",
                currency="EGP",
            )
            db.add(account)
            db.flush()
        existing_entry = db.scalar(
            select(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == ctx["workspace"].id,
                VaultLedgerEntry.payment_transaction_id == payment.id,
            )
        )
        if existing_entry is None:
            db.add(
                VaultLedgerEntry(
                    workspace_id=ctx["workspace"].id,
                    account_id=account.id,
                    kind="payment",
                    amount_minor=10_000,
                    payment_transaction_id=payment.id,
                    actor_user_id=ctx["user"].id,
                )
            )
        db.commit()
        appointment_id = appointment.id
        allocation_id = allocation.id
        desired = _external_reschedule_desired(
            appointment, replacement_start
        )

    if reschedule_path == "internal":
        slot = SimpleNamespace(
            branch_id=ctx["appointment"].branch_id,
            doctor_id=ctx["doctor"].id,
            service_id=ctx["primary"].id,
            start_at=replacement_start,
            end_at=replacement_start + timedelta(minutes=30),
            busy_start_at=replacement_start,
            busy_end_at=replacement_start + timedelta(minutes=30),
            duration_minutes=30,
            price_minor=50_000,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
        )
        monkeypatch.setattr(operations, "find_exact_slot", lambda **_kwargs: slot)
        monkeypatch.setattr(
            operations,
            "initial_confirmation_decision",
            lambda *_args, **_kwargs: SimpleNamespace(status="confirmed", confirmed_at=None),
        )
        with ctx["sessions"]() as db:
            with pytest.raises(
                operations.AppointmentOperationError,
                match="posted service payment",
            ):
                operations.reschedule_appointment_operation(
                    db,
                    workspace=ctx["workspace"],
                    appointment_id=appointment_id,
                    requested_start_at=replacement_start,
                    changed_by_user_id=ctx["user"].id,
                    now=start - timedelta(days=1),
                )
            db.rollback()
    else:
        with ctx["sessions"]() as db:
            current = db.get(Appointment, appointment_id)
            with pytest.raises(sync_service.ClinicSyncRecordError) as error:
                with db.begin_nested():
                    sync_service._replace_external_appointment(
                        db,
                        workspace=ctx["workspace"],
                        current=current,
                        desired=desired,
                        external_id="pg17-posted-payment-reschedule",
                        run_id=uuid4(),
                    )
            assert error.value.code == "posted_payment_allocation_immutable"
            db.commit()

    with ctx["sessions"]() as db:
        assert db.get(Appointment, appointment_id).status == "confirmed"
        assert db.get(PaymentAllocation, allocation_id).appointment_id == appointment_id
        assert db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.rescheduled_from_appointment_id == appointment_id,
            )
        ) == 0




def test_pg17_ambiguous_external_payment_with_independent_sales_blocks_reschedule(ctx):
    from app.services.payments import (
        PaymentOperationError,
        ensure_appointment_payments_reallocatable,
    )

    start = ctx["start"] + timedelta(days=80)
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
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(appointment)
        db.flush()
        package = PatientPackage(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            service_id=ctx["primary"].id,
            origin_appointment_id=appointment.id,
            name="Independent package sale",
            sessions_purchased=3,
            sale_price_minor=10_000,
            laser_device_key="candela",
            laser_device_name="Candela",
            purchased_at=start - timedelta(days=1),
            currency="EGP",
            status="active",
        )
        payment = PaymentTransaction(
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            origin_appointment_id=appointment.id,
            patient_id=ctx["patient"].id,
            created_by_user_id=ctx["user"].id,
            transaction_type="payment",
            amount_minor=10_000,
            currency="EGP",
            payment_method="visa",
            source="integration",
            created_at=start,
        )
        db.add_all([package, payment])
        db.flush()
        db.add(
            PaymentAllocation(
                workspace_id=ctx["workspace"].id,
                transaction_id=payment.id,
                appointment_id=appointment.id,
                amount_minor=10_000,
                created_at=start,
            )
        )
        db.flush()
        with pytest.raises(PaymentOperationError, match="cannot be classified"):
            ensure_appointment_payments_reallocatable(
                db,
                workspace_id=ctx["workspace"].id,
                appointment_id=appointment.id,
            )


@pytest.mark.parametrize("reschedule_path", ["internal", "external"])
@pytest.mark.parametrize(
    "discount_minor,package_refund_minor,pulse_refund_minor,should_block",
    [
        (5_000, 2_000, 1_000, True),   # 17,000 retained vs 15,000 due
        (3_000, 2_000, 1_000, False),  # exact 17,000 retained vs 17,000 due
        (5_000, 3_000, 2_000, False),  # exact 15,000 retained vs 15,000 due
    ],
)
def test_pg17_reschedule_guards_package_pulse_overpayment_after_discount(
    ctx,
    monkeypatch,
    reschedule_path,
    discount_minor,
    package_refund_minor,
    pulse_refund_minor,
    should_block,
):
    from app.services.patient_packages import create_patient_package
    from app.services.payments import record_payment, record_refund
    from app.services.pulse_billing import purchase_pulse_pack_offer, upsert_pulse_pack_offer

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
            discount_minor=discount_minor,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(appointment)
        db.flush()

        # Create the Package and Pulse sales through their production services.
        package = create_patient_package(
            db,
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            service_id=ctx["primary"].id,
            name="Visit package sale",
            sessions_purchased=3,
            sale_price_minor=10_000,
            amount_paid_minor=0,
            payment_method="cash",
            created_by_user_id=ctx["user"].id,
            purchased_at=start - timedelta(days=1),
            origin_appointment_id=appointment.id,
            branch_id=appointment.branch_id,
            laser_device_key="candela",
            laser_device_name="Candela",
        )
        pulse_offer = upsert_pulse_pack_offer(
            db,
            workspace_id=ctx["workspace"].id,
            device_key="candela",
            pulses_count=1000,
            price_minor=10_000,
            currency="EGP",
            is_active=True,
        )
        pulse_pack = purchase_pulse_pack_offer(
            db,
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            offer_id=pulse_offer.id,
            amount_paid_minor=10_000,
            payment_method="cash",
            created_by_user_id=ctx["user"].id,
            origin_appointment_id=appointment.id,
        )
        db.flush()

        # Appointment checkout separately records the Package sale. The primary
        # service remains unpaid before the appointment is rescheduled.
        record_payment(
            db,
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            amount_minor=10_000,
            payment_method="cash",
            created_by_user_id=ctx["user"].id,
        )
        db.flush()

        package_payment = db.scalar(
            select(PaymentTransaction).where(
                PaymentTransaction.workspace_id == ctx["workspace"].id,
                PaymentTransaction.patient_package_id == package.id,
                PaymentTransaction.transaction_type == "payment",
            )
        )
        pulse_payment = db.scalar(
            select(PaymentTransaction).where(
                PaymentTransaction.workspace_id == ctx["workspace"].id,
                PaymentTransaction.patient_pulse_pack_id == pulse_pack.id,
                PaymentTransaction.transaction_type == "payment",
            )
        )
        assert package_payment is not None
        assert pulse_payment is not None
        assert package.purchase_transaction_id == package_payment.id
        assert pulse_pack.purchase_transaction_id == pulse_payment.id

        package_refund = record_refund(
            db,
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            payment_transaction_id=package_payment.id,
            amount_minor=package_refund_minor,
            reason="Package sale refund before reschedule",
            created_by_user_id=ctx["user"].id,
        )
        pulse_refund = record_refund(
            db,
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            payment_transaction_id=pulse_payment.id,
            amount_minor=pulse_refund_minor,
            reason="Pulse sale refund before reschedule",
            created_by_user_id=ctx["user"].id,
        )
        db.flush()

        assert package_payment.patient_package_id == package.id
        assert pulse_payment.patient_pulse_pack_id == pulse_pack.id
        assert package_refund.reference_transaction_id == package_payment.id
        assert pulse_refund.reference_transaction_id == pulse_payment.id
        assert package_refund.patient_package_id is None
        assert package_refund.patient_pulse_pack_id is None
        assert pulse_refund.patient_package_id is None
        assert pulse_refund.patient_pulse_pack_id is None

        original_id = appointment.id
        sale_transaction_ids = {
            package_payment.id,
            pulse_payment.id,
            package_refund.id,
            pulse_refund.id,
        }
        desired = _external_reschedule_desired(appointment, replacement_start)
        db.commit()

    if reschedule_path == "internal":
        _stub_internal_reschedule_side_effects(monkeypatch, ctx, replacement_start)
        with ctx["sessions"]() as db:
            if should_block:
                with pytest.raises(
                    operations.AppointmentOperationError,
                    match="Package/Pulse sale payments retained",
                ):
                    operations.reschedule_appointment_operation(
                        db,
                        workspace=ctx["workspace"],
                        appointment_id=original_id,
                        requested_start_at=replacement_start,
                        changed_by_user_id=ctx["user"].id,
                        now=start - timedelta(days=1),
                    )
                db.rollback()
            else:
                replacement, _ = operations.reschedule_appointment_operation(
                    db,
                    workspace=ctx["workspace"],
                    appointment_id=original_id,
                    requested_start_at=replacement_start,
                    changed_by_user_id=ctx["user"].id,
                    now=start - timedelta(days=1),
                )
                replacement_id = replacement.id
                db.commit()
    else:
        _stub_external_reschedule_side_effects(monkeypatch)
        with ctx["sessions"]() as db:
            current = db.get(Appointment, original_id)
            if should_block:
                with pytest.raises(sync_service.ClinicSyncRecordError) as error:
                    with db.begin_nested():
                        sync_service._replace_external_appointment(
                            db,
                            workspace=ctx["workspace"],
                            current=current,
                            desired=desired,
                            external_id="pg17-sale-overpayment-reschedule",
                            run_id=uuid4(),
                        )
                assert error.value.code == "package_pulse_sale_overpayment"
                db.commit()
            else:
                replacement = sync_service._replace_external_appointment(
                    db,
                    workspace=ctx["workspace"],
                    current=current,
                    desired=desired,
                    external_id="pg17-sale-overpayment-reschedule",
                    run_id=uuid4(),
                )
                replacement_id = replacement.id
                db.commit()

    with ctx["sessions"]() as db:
        original = db.get(Appointment, original_id)
        replacement_count = db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.rescheduled_from_appointment_id == original_id,
            )
        )
        retained_allocations = db.execute(
            select(PaymentAllocation.transaction_id, PaymentAllocation.appointment_id).where(
                PaymentAllocation.workspace_id == ctx["workspace"].id,
                PaymentAllocation.transaction_id.in_(sale_transaction_ids),
            )
        ).all()
        assert {transaction_id for transaction_id, _ in retained_allocations} == (
            sale_transaction_ids
        )
        assert all(appointment_id == original_id for _, appointment_id in retained_allocations)

        transactions = list(
            db.scalars(
                select(PaymentTransaction).where(
                    PaymentTransaction.workspace_id == ctx["workspace"].id,
                    PaymentTransaction.id.in_(sale_transaction_ids),
                )
            )
        )
        assert {transaction.id for transaction in transactions} == sale_transaction_ids
        assert all(transaction.appointment_id == original_id for transaction in transactions)

        if should_block:
            assert original.status == "confirmed"
            assert original.discount_minor == discount_minor
            assert replacement_count == 0
            assert original.amount_paid_minor == (
                20_000 - package_refund_minor - pulse_refund_minor
            )
        else:
            replacement = db.get(Appointment, replacement_id)
            assert original.status == "rescheduled"
            assert original.discount_minor == discount_minor
            assert replacement.discount_minor == 0
            assert replacement_count == 1
            assert original.amount_paid_minor == (
                20_000 - package_refund_minor - pulse_refund_minor
            )
            assert original.payment_status == "paid"
            assert replacement.amount_paid_minor == 0
            assert replacement.payment_status == "unpaid"



@pytest.mark.parametrize("reschedule_path", ["internal", "external"])
@pytest.mark.parametrize(
    "discount_minor,package_refund_minor,pulse_refund_minor,should_block",
    [
        (5_000, 2_000, 1_000, True),   # 17,000 retained vs 15,000 due
        (3_000, 2_000, 1_000, False),  # exact 17,000 retained vs 17,000 due
    ],
)
def test_pg17_reschedule_classifies_purchase_transaction_only_package_pulse_sales(
    ctx,
    monkeypatch,
    reschedule_path,
    discount_minor,
    package_refund_minor,
    pulse_refund_minor,
    should_block,
):
    from app.services.payments import record_refund

    start = ctx["start"] + timedelta(days=112)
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
            discount_minor=discount_minor,
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(appointment)
        db.flush()

        package = PatientPackage(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            service_id=ctx["primary"].id,
            origin_appointment_id=appointment.id,
            name="Legacy purchase-link-only package",
            sessions_purchased=3,
            sale_price_minor=10_000,
            laser_device_key="candela",
            laser_device_name="Candela",
            purchased_at=start - timedelta(days=1),
            currency="EGP",
            status="active",
        )
        db.add(package)
        db.flush()
        pulse_pack = _make_pg17_pulse_pack(
            ctx, db, origin_appointment_id=appointment.id
        )

        def make_purchase(amount_minor):
            return PaymentTransaction(
                workspace_id=ctx["workspace"].id,
                appointment_id=appointment.id,
                origin_appointment_id=appointment.id,
                patient_id=ctx["patient"].id,
                created_by_user_id=ctx["user"].id,
                reference_transaction_id=None,
                patient_package_id=None,
                patient_pulse_pack_id=None,
                transaction_type="payment",
                amount_minor=amount_minor,
                currency="EGP",
                payment_method="cash",
                source="legacy_backfill",
                created_at=start,
            )

        package_payment = make_purchase(10_000)
        pulse_payment = make_purchase(10_000)
        db.add_all([package_payment, pulse_payment])
        db.flush()

        # These legacy/incomplete rows are linked to their sale only through
        # purchase_transaction_id; both direct transaction FKs are absent.
        package.purchase_transaction_id = package_payment.id
        pulse_pack.purchase_transaction_id = pulse_payment.id
        assert package_payment.patient_package_id is None
        assert package_payment.patient_pulse_pack_id is None
        assert pulse_payment.patient_package_id is None
        assert pulse_payment.patient_pulse_pack_id is None

        for payment in (package_payment, pulse_payment):
            db.add(
                PaymentAllocation(
                    workspace_id=ctx["workspace"].id,
                    transaction_id=payment.id,
                    appointment_id=appointment.id,
                    amount_minor=payment.amount_minor,
                    created_at=start,
                )
            )
        db.flush()

        package_refund = record_refund(
            db,
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            payment_transaction_id=package_payment.id,
            amount_minor=package_refund_minor,
            reason="Legacy package sale refund",
            created_by_user_id=ctx["user"].id,
        )
        pulse_refund = record_refund(
            db,
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            payment_transaction_id=pulse_payment.id,
            amount_minor=pulse_refund_minor,
            reason="Legacy pulse sale refund",
            created_by_user_id=ctx["user"].id,
        )
        db.flush()

        assert package_refund.reference_transaction_id == package_payment.id
        assert pulse_refund.reference_transaction_id == pulse_payment.id
        assert package_refund.patient_package_id is None
        assert package_refund.patient_pulse_pack_id is None
        assert pulse_refund.patient_package_id is None
        assert pulse_refund.patient_pulse_pack_id is None

        original_id = appointment.id
        sale_transaction_ids = {
            package_payment.id,
            pulse_payment.id,
            package_refund.id,
            pulse_refund.id,
        }
        desired = _external_reschedule_desired(appointment, replacement_start)
        db.commit()

    if reschedule_path == "internal":
        _stub_internal_reschedule_side_effects(monkeypatch, ctx, replacement_start)
        with ctx["sessions"]() as db:
            if should_block:
                with pytest.raises(
                    operations.AppointmentOperationError,
                    match="Package/Pulse sale payments retained",
                ):
                    operations.reschedule_appointment_operation(
                        db,
                        workspace=ctx["workspace"],
                        appointment_id=original_id,
                        requested_start_at=replacement_start,
                        changed_by_user_id=ctx["user"].id,
                        now=start - timedelta(days=1),
                    )
                db.rollback()
            else:
                replacement, _ = operations.reschedule_appointment_operation(
                    db,
                    workspace=ctx["workspace"],
                    appointment_id=original_id,
                    requested_start_at=replacement_start,
                    changed_by_user_id=ctx["user"].id,
                    now=start - timedelta(days=1),
                )
                replacement_id = replacement.id
                db.commit()
    else:
        _stub_external_reschedule_side_effects(monkeypatch)
        with ctx["sessions"]() as db:
            current = db.get(Appointment, original_id)
            if should_block:
                with pytest.raises(sync_service.ClinicSyncRecordError) as error:
                    with db.begin_nested():
                        sync_service._replace_external_appointment(
                            db,
                            workspace=ctx["workspace"],
                            current=current,
                            desired=desired,
                            external_id="pg17-purchase-link-only-reschedule",
                            run_id=uuid4(),
                        )
                assert error.value.code == "package_pulse_sale_overpayment"
                db.commit()
            else:
                replacement = sync_service._replace_external_appointment(
                    db,
                    workspace=ctx["workspace"],
                    current=current,
                    desired=desired,
                    external_id="pg17-purchase-link-only-reschedule",
                    run_id=uuid4(),
                )
                replacement_id = replacement.id
                db.commit()

    with ctx["sessions"]() as db:
        original = db.get(Appointment, original_id)
        replacement_count = db.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.rescheduled_from_appointment_id == original_id,
            )
        )
        retained_allocations = db.execute(
            select(PaymentAllocation.transaction_id, PaymentAllocation.appointment_id).where(
                PaymentAllocation.workspace_id == ctx["workspace"].id,
                PaymentAllocation.transaction_id.in_(sale_transaction_ids),
            )
        ).all()
        assert {transaction_id for transaction_id, _ in retained_allocations} == (
            sale_transaction_ids
        )
        assert all(appointment_id == original_id for _, appointment_id in retained_allocations)

        transactions = list(
            db.scalars(
                select(PaymentTransaction).where(
                    PaymentTransaction.workspace_id == ctx["workspace"].id,
                    PaymentTransaction.id.in_(sale_transaction_ids),
                )
            )
        )
        assert {transaction.id for transaction in transactions} == sale_transaction_ids
        assert all(transaction.appointment_id == original_id for transaction in transactions)

        if should_block:
            assert original.status == "confirmed"
            assert original.discount_minor == discount_minor
            assert replacement_count == 0
        else:
            replacement = db.get(Appointment, replacement_id)
            assert original.status == "rescheduled"
            assert original.discount_minor == discount_minor
            assert replacement.discount_minor == 0
            assert replacement_count == 1
            assert original.amount_paid_minor == (
                20_000 - package_refund_minor - pulse_refund_minor
            )
            assert original.payment_status == "paid"
            assert replacement.amount_paid_minor == 0
            assert replacement.payment_status == "unpaid"


def test_pg17_split_service_payment_compatibility_appointment_becomes_null(ctx):
    from app.services.payments import reallocate_appointment_payments_on_reschedule

    start = ctx["start"] + timedelta(days=81)
    with ctx["sessions"]() as db:
        old = Appointment(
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
            currency="EGP",
            status="rescheduled",
        )
        other = Appointment(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            branch_id=ctx["appointment"].branch_id,
            doctor_id=ctx["doctor"].id,
            service_id=ctx["primary"].id,
            start_at=start + timedelta(days=3),
            end_at=start + timedelta(days=3, minutes=30),
            busy_start_at=start + timedelta(days=3),
            busy_end_at=start + timedelta(days=3, minutes=30),
            duration_minutes=30,
            price_minor=50_000,
            currency="EGP",
            status="confirmed",
        )
        replacement = Appointment(
            workspace_id=ctx["workspace"].id,
            patient_id=ctx["patient"].id,
            branch_id=ctx["appointment"].branch_id,
            doctor_id=ctx["doctor"].id,
            service_id=ctx["primary"].id,
            rescheduled_from_appointment_id=old.id,
            start_at=start + timedelta(days=1),
            end_at=start + timedelta(days=1, minutes=30),
            busy_start_at=start + timedelta(days=1),
            busy_end_at=start + timedelta(days=1, minutes=30),
            duration_minutes=30,
            price_minor=50_000,
            currency="EGP",
            status="confirmed",
        )
        db.add_all([old, other, replacement])
        db.flush()
        payment = PaymentTransaction(
            workspace_id=ctx["workspace"].id,
            appointment_id=old.id,
            origin_appointment_id=old.id,
            patient_id=ctx["patient"].id,
            created_by_user_id=ctx["user"].id,
            transaction_type="payment",
            amount_minor=20_000,
            currency="EGP",
            payment_method="cash",
            source="legacy_backfill",
            created_at=start,
        )
        db.add(payment)
        db.flush()
        first = PaymentAllocation(
            workspace_id=ctx["workspace"].id,
            transaction_id=payment.id,
            appointment_id=old.id,
            amount_minor=10_000,
            created_at=start,
        )
        second = PaymentAllocation(
            workspace_id=ctx["workspace"].id,
            transaction_id=payment.id,
            appointment_id=other.id,
            amount_minor=10_000,
            created_at=start,
        )
        db.add_all([first, second])
        db.flush()
        reallocate_appointment_payments_on_reschedule(
            db,
            workspace_id=ctx["workspace"].id,
            from_appointment_id=old.id,
            to_appointment_id=replacement.id,
        )
        db.flush()
        db.refresh(payment)
        db.refresh(first)
        db.refresh(second)
        assert first.appointment_id == replacement.id
        assert second.appointment_id == other.id
        assert payment.appointment_id is None
        assert payment.origin_appointment_id == old.id


def test_pg17_external_payment_sync_waiting_on_reschedule_retries_against_replacement(ctx, engine, monkeypatch):
    from app.integrations.clinic.sync_contract import (
        ExternalPaymentAllocationSyncRecord,
        ExternalPaymentSyncRecord,
    )
    from app.services.clinic_integration_sync import ClinicSyncRecordError, _sync_payment

    external_patient_id = "pg17-payment-patient"
    external_appointment_id = "pg17-payment-appointment"
    application_name = "linka-p0-02-payment-sync-race"
    start = ctx["start"] + timedelta(days=82)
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
            currency="EGP",
            status="confirmed",
        )
        db.add(appointment)
        db.execute(
            text(
                "INSERT INTO clinic_integrations "
                "(workspace_id, mode, adapter_key, status, config, authority_policy) "
                "VALUES (:workspace_id, 'external_api', 'tia_database', 'active', '{}', '{}')"
            ),
            {"workspace_id": ctx["workspace"].id},
        )
        db.flush()
        db.add_all(
            [
                ClinicIntegrationEntityLink(
                    workspace_id=ctx["workspace"].id,
                    entity_type="patient",
                    canonical_id=str(ctx["patient"].id),
                    external_id=external_patient_id,
                    metadata_json={},
                ),
                ClinicIntegrationEntityLink(
                    workspace_id=ctx["workspace"].id,
                    entity_type="appointment",
                    canonical_id=str(appointment.id),
                    external_id=external_appointment_id,
                    metadata_json={},
                ),
            ]
        )
        db.commit()
        appointment_id = appointment.id

    record = ExternalPaymentSyncRecord(
        external_id="pg17-payment-race",
        patient_external_id=external_patient_id,
        transaction_type="payment",
        amount_minor=10_000,
        currency="EGP",
        payment_method="cash",
        created_at=start,
        allocations=(
            ExternalPaymentAllocationSyncRecord(
                appointment_external_id=external_appointment_id,
                amount_minor=10_000,
            ),
        ),
    )
    lock_query_started = threading.Event()
    worker_state = {}

    def before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _many):
        if (
            threading.current_thread().name == "external-payment-sync-race"
            and "FROM appointments" in statement
            and "FOR UPDATE" in statement
        ):
            lock_query_started.set()

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    writer_db = ctx["sessions"]()
    try:
        writer_db.execute(
            select(ClinicIntegrationEntityLink)
            .where(
                ClinicIntegrationEntityLink.workspace_id == ctx["workspace"].id,
                ClinicIntegrationEntityLink.entity_type == "appointment",
                ClinicIntegrationEntityLink.external_id == external_appointment_id,
            )
            .with_for_update()
        ).scalar_one()
        writer_db.execute(
            select(Appointment)
            .where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.id == appointment_id,
            )
            .with_for_update()
        ).scalar_one()

        def sync_worker():
            try:
                with ctx["sessions"]() as worker_db:
                    worker_db.execute(text(f"SET application_name = '{application_name}'"))
                    _sync_payment(
                        worker_db,
                        workspace=ctx["workspace"],
                        record=record,
                        run_id=uuid4(),
                    )
                    worker_db.commit()
                    worker_state["outcome"] = "created"
            except Exception as exc:
                worker_state["error"] = exc

        worker = threading.Thread(target=sync_worker, name="external-payment-sync-race")
        worker.start()
        assert lock_query_started.wait(timeout=10)

        blocking = []
        for _attempt in range(100):
            with engine.connect() as observer:
                blocking = observer.execute(
                    text(
                        "SELECT pg_blocking_pids(pid) FROM pg_stat_activity "
                        "WHERE application_name = :name"
                    ),
                    {"name": application_name},
                ).scalar_one_or_none() or []
            if blocking:
                break
            time.sleep(0.05)
        assert blocking

        _stub_internal_reschedule_side_effects(
            monkeypatch, ctx, replacement_start
        )
        replacement, previous = operations.reschedule_appointment_operation(
            writer_db,
            workspace=ctx["workspace"],
            appointment_id=appointment_id,
            requested_start_at=replacement_start,
            changed_by_user_id=ctx["user"].id,
            now=start - timedelta(days=1),
        )
        replacement_id = replacement.id
        assert previous.id == appointment_id
        writer_db.commit()
        worker.join(timeout=10)
        assert not worker.is_alive()
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)
        if writer_db.in_transaction():
            writer_db.rollback()
        writer_db.close()

    error = worker_state.get("error")
    assert isinstance(error, ClinicSyncRecordError)
    assert error.code == "appointment_rescheduled_during_payment_sync"
    assert error.retryable is True
    assert "outcome" not in worker_state
    with ctx["sessions"]() as db:
        assert db.scalar(
            select(func.count(PaymentTransaction.id)).where(
                PaymentTransaction.workspace_id == ctx["workspace"].id,
                PaymentTransaction.source == "integration",
            )
        ) == 0
        link = db.scalar(
            select(ClinicIntegrationEntityLink).where(
                ClinicIntegrationEntityLink.workspace_id == ctx["workspace"].id,
                ClinicIntegrationEntityLink.entity_type == "appointment",
                ClinicIntegrationEntityLink.external_id == external_appointment_id,
            )
        )
        assert link.canonical_id == str(replacement_id)
        assert _sync_payment(
            db,
            workspace=ctx["workspace"],
            record=record,
            run_id=uuid4(),
        ) == "created"
        db.commit()

    with ctx["sessions"]() as db:
        payment_link = db.scalar(
            select(ClinicIntegrationEntityLink).where(
                ClinicIntegrationEntityLink.workspace_id == ctx["workspace"].id,
                ClinicIntegrationEntityLink.entity_type == "payment",
                ClinicIntegrationEntityLink.external_id == record.external_id,
            )
        )
        assert payment_link is not None
        payment = db.get(PaymentTransaction, UUID(payment_link.canonical_id))
        allocation = db.scalar(
            select(PaymentAllocation).where(
                PaymentAllocation.workspace_id == ctx["workspace"].id,
                PaymentAllocation.transaction_id == payment.id,
            )
        )
        assert payment.source == "integration"
        assert payment.appointment_id == replacement_id
        assert allocation.appointment_id == replacement_id
        assert db.scalar(
            select(func.count(PaymentAllocation.id)).where(
                PaymentAllocation.workspace_id == ctx["workspace"].id,
                PaymentAllocation.appointment_id == appointment_id,
            )
        ) == 0


def test_pg17_internal_reschedule_transfers_fully_paid_service_payment(ctx, monkeypatch):
    start = ctx["start"] + timedelta(days=83)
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
        )
        db.add(appointment)
        db.flush()
        payment = PaymentTransaction(
            workspace_id=ctx["workspace"].id,
            appointment_id=appointment.id,
            origin_appointment_id=appointment.id,
            patient_id=ctx["patient"].id,
            created_by_user_id=ctx["user"].id,
            transaction_type="payment",
            amount_minor=50_000,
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
                amount_minor=50_000,
                created_at=start,
            )
        )
        payment_id = payment.id
        appointment_id = appointment.id
        db.commit()

    _stub_internal_reschedule_side_effects(monkeypatch, ctx, replacement_start)
    with ctx["sessions"]() as db:
        replacement, previous = operations.reschedule_appointment_operation(
            db,
            workspace=ctx["workspace"],
            appointment_id=appointment_id,
            requested_start_at=replacement_start,
            changed_by_user_id=ctx["user"].id,
            now=start - timedelta(days=1),
        )
        replacement_id = replacement.id
        assert previous.id == appointment_id
        db.commit()

    with ctx["sessions"]() as db:
        replacement = db.get(Appointment, replacement_id)
        previous = db.get(Appointment, appointment_id)
        payment = db.get(PaymentTransaction, payment_id)
        allocation = db.scalar(
            select(PaymentAllocation).where(
                PaymentAllocation.workspace_id == ctx["workspace"].id,
                PaymentAllocation.transaction_id == payment_id,
            )
        )
        assert allocation.appointment_id == replacement_id
        assert payment.appointment_id == replacement_id
        assert payment.origin_appointment_id == appointment_id
        assert replacement.amount_paid_minor == 50_000
        assert replacement.payment_status == "paid"
        from app.services.payments import _appointment_charge_breakdown

        assert _appointment_charge_breakdown(
            db, workspace_id=ctx["workspace"].id, appointment=previous
        )[-1] == 0
        assert previous.amount_paid_minor == 0
        assert previous.status == "rescheduled"


@pytest.mark.parametrize("operation", ["payment", "refund"])
def test_pg17_staff_payment_and_refund_wait_for_reschedule_lock(
    ctx, monkeypatch, engine, operation
):
    from app.services import payments as payment_service
    from app.services.payments import PaymentOperationError

    monkeypatch.setattr(
        payment_service, "require_tia_workspace_domain_write", lambda *_a, **_k: None
    )
    start = ctx["start"] + timedelta(days=84)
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
            currency="EGP",
            laser_device_key="candela",
            laser_device_name="Candela",
            status="confirmed",
        )
        db.add(appointment)
        db.flush()
        payment_id = None
        if operation == "refund":
            payment = PaymentTransaction(
                workspace_id=ctx["workspace"].id,
                appointment_id=appointment.id,
                origin_appointment_id=appointment.id,
                patient_id=ctx["patient"].id,
                created_by_user_id=ctx["user"].id,
                transaction_type="payment",
                amount_minor=10_000,
                currency="EGP",
                payment_method="visa",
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
                    amount_minor=10_000,
                    created_at=start,
                )
            )
            payment_id = payment.id
        db.commit()
        appointment_id = appointment.id

    _stub_internal_reschedule_side_effects(monkeypatch, ctx, replacement_start)
    application_name = f"linka-p0-02-staff-{operation}-race"
    lock_query_started = threading.Event()
    worker_state = {}

    def before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _many):
        if (
            threading.current_thread().name == f"staff-{operation}-race"
            and "FROM appointments" in statement
            and "FOR UPDATE" in statement
        ):
            lock_query_started.set()

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    writer_db = ctx["sessions"]()
    try:
        writer_db.execute(
            select(Appointment)
            .where(
                Appointment.workspace_id == ctx["workspace"].id,
                Appointment.id == appointment_id,
            )
            .with_for_update()
        ).scalar_one()

        def payment_worker():
            try:
                with ctx["sessions"]() as worker_db:
                    worker_db.execute(text(f"SET application_name = '{application_name}'"))
                    if operation == "payment":
                        payment_service.record_payment(
                            worker_db,
                            workspace_id=ctx["workspace"].id,
                            appointment_id=appointment_id,
                            amount_minor=1_000,
                            payment_method="cash",
                            created_by_user_id=ctx["user"].id,
                        )
                    else:
                        payment_service.record_refund(
                            worker_db,
                            workspace_id=ctx["workspace"].id,
                            appointment_id=appointment_id,
                            payment_transaction_id=payment_id,
                            amount_minor=1_000,
                            reason="Concurrent refund regression",
                            created_by_user_id=ctx["user"].id,
                        )
                    worker_db.commit()
                    worker_state["outcome"] = "created"
            except Exception as exc:
                worker_state["error"] = exc

        worker = threading.Thread(
            target=payment_worker,
            name=f"staff-{operation}-race",
        )
        worker.start()
        assert lock_query_started.wait(timeout=10)

        blocking = []
        for _attempt in range(100):
            with engine.connect() as observer:
                blocking = observer.execute(
                    text(
                        "SELECT pg_blocking_pids(pid) FROM pg_stat_activity "
                        "WHERE application_name = :name"
                    ),
                    {"name": application_name},
                ).scalar_one_or_none() or []
            if blocking:
                break
            time.sleep(0.05)
        assert blocking

        replacement, previous = operations.reschedule_appointment_operation(
            writer_db,
            workspace=ctx["workspace"],
            appointment_id=appointment_id,
            requested_start_at=replacement_start,
            changed_by_user_id=ctx["user"].id,
            now=start - timedelta(days=1),
        )
        replacement_id = replacement.id
        assert previous.id == appointment_id
        writer_db.commit()
        worker.join(timeout=10)
        assert not worker.is_alive()
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)
        if writer_db.in_transaction():
            writer_db.rollback()
        writer_db.close()

    error = worker_state.get("error")
    assert isinstance(error, PaymentOperationError)
    assert "outcome" not in worker_state
    if operation == "payment":
        assert "Payments cannot be recorded" in str(error)
    else:
        assert "Refunds must be recorded on the replacement appointment" in str(error)

    with ctx["sessions"]() as db:
        assert db.get(Appointment, appointment_id).status == "rescheduled"
        if operation == "payment":
            assert db.scalar(
                select(func.count(PaymentTransaction.id)).where(
                    PaymentTransaction.workspace_id == ctx["workspace"].id,
                    PaymentTransaction.appointment_id == replacement_id,
                )
            ) == 0
        else:
            moved_payment = db.get(PaymentTransaction, payment_id)
            moved_allocation = db.scalar(
                select(PaymentAllocation).where(
                    PaymentAllocation.workspace_id == ctx["workspace"].id,
                    PaymentAllocation.transaction_id == payment_id,
                )
            )
            assert moved_payment.appointment_id == replacement_id
            assert moved_allocation.appointment_id == replacement_id
            assert db.scalar(
                select(func.count(PaymentTransaction.id)).where(
                    PaymentTransaction.workspace_id == ctx["workspace"].id,
                    PaymentTransaction.transaction_type == "refund",
                )
            ) == 0


@pytest.mark.parametrize("omitted", [False, True])
def test_pg17_independent_additional_device_price_time_and_replay(ctx, omitted):
    appointment_id = ctx["appointment"].id
    workspace_id = ctx["workspace"].id

    def schedule_snapshot(db):
        appt = db.get(Appointment, appointment_id)
        return (
            appt.laser_device_key, appt.start_at, appt.end_at,
            appt.busy_start_at, appt.busy_end_at, appt.duration_minutes,
            db.scalar(select(func.count(Appointment.id)).where(
                Appointment.workspace_id == workspace_id
            )),
        )

    with ctx["sessions"]() as db:
        before = schedule_snapshot(db)
        if omitted:
            inherited = db.scalars(select(ServiceDevicePrice).filter_by(
                workspace_id=workspace_id, service_id=ctx["face"].id, device_key="candela"
            )).one()
            inherited.is_active = False
        db.add(ServiceDevicePrice(
            workspace_id=workspace_id, service_id=ctx["face"].id,
            device_key="other", device_name="Other",
            duration_minutes=65, price_minor=32000, currency="EGP",
        ))
        db.commit()

    request = dict(key="cross-device-standard", device=None if omitted else "other", patient_package_id=None)
    first = post(ctx, **request)
    assert first.status_code == 201, first.text
    assert first.json()["laser_device_key"] == "other"
    assert first.json()["unit_price_minor"] == 32000
    assert summary(ctx)["additional_services_total_minor"] == 32000
    financial = _financial_snapshot(ctx)
    replay = post(ctx, **request)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == first.json()["id"]
    wrong = post(ctx, **(request | {"device": "candela"}))
    _assert_rejected_without_side_effects(ctx, wrong, financial)

    with ctx["sessions"]() as db:
        assert schedule_snapshot(db) == before
        assert db.scalar(select(func.count(AppointmentAdditionalService.id)).where(
            AppointmentAdditionalService.appointment_id == appointment_id
        )) == 1


def _configure_other_device_price(ctx, db):
    db.add(ServiceDevicePrice(
        workspace_id=ctx["workspace"].id, service_id=ctx["face"].id,
        device_key="other", device_name="Other",
        duration_minutes=25, price_minor=32000, currency="EGP",
    ))
    db.flush()


def test_pg17_independent_device_concurrent_retries_charge_one_line(ctx):
    from concurrent.futures import ThreadPoolExecutor

    with ctx["sessions"]() as db:
        _configure_other_device_price(ctx, db)
        db.commit()
    barrier = threading.Barrier(2)

    def add_line():
        barrier.wait(timeout=10)
        return post(ctx, key="same-independent-device", device="other", patient_package_id=None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(add_line) for _ in range(2)]
        responses = [future.result(timeout=20) for future in requests]
    assert [response.status_code for response in responses] == [201, 201]
    assert len({response.json()["id"] for response in responses}) == 1
    assert summary(ctx)["additional_services_total_minor"] == 32000
    with ctx["sessions"]() as db:
        line = db.scalars(select(AppointmentAdditionalService).filter_by(
            appointment_id=ctx["appointment"].id
        )).one()
        assert line.laser_device_key == "other" and line.billing_context == "standard"


def test_pg17_independent_device_new_package_isolated(ctx):
    with ctx["sessions"]() as db:
        _configure_other_device_price(ctx, db)
        offer = ServicePackageOffer(
            workspace_id=ctx["workspace"].id, service_id=ctx["face"].id,
            device_key="other", device_name="Other", sessions_count=3,
            price_minor=72000, currency="EGP", is_active=True,
        )
        db.add(offer)
        db.flush()
        offer_id = offer.id
        db.commit()
    before = _financial_snapshot(ctx)
    wrong = post(ctx, key="wrong-new-device-package", device="other",
        patient_package_id=None, package_offer_id=str(ctx["face_offer"].id))
    assert wrong.status_code == 409, wrong.text
    assert _financial_snapshot(ctx) == before

    params = dict(key="other-new-package", device="other", patient_package_id=None,
                  package_offer_id=str(offer_id))
    result = post(ctx, **params)
    assert result.status_code == 201, result.text
    line = result.json()
    assert line["laser_device_key"] == "other" and line["billing_context"] == "package_prepaid"
    with ctx["sessions"]() as db:
        package = db.get(PatientPackage, UUID(line["patient_package_id"]))
        assert package.laser_device_key == "other"
        assert package.package_offer_id == offer_id and package.sale_price_minor == 72000
        assert package_read(db, package).sessions_remaining == 2
    assert summary(ctx)["package_sales_total_minor"] == 72000
    assert summary(ctx)["additional_services_total_minor"] == 0
    assert summary(ctx)["balance_minor"] == 72000
    assert state(ctx)["face_remaining"] == 2 and state(ctx)["main_remaining"] == 1
    after = _financial_snapshot(ctx)
    replay = post(ctx, **params)
    assert replay.status_code == 201 and replay.json()["id"] == line["id"]
    assert _financial_snapshot(ctx) == after


def test_pg17_independent_device_existing_package_isolated(ctx):
    with ctx["sessions"]() as db:
        _configure_other_device_price(ctx, db)
        pack = PatientPackage(
            workspace_id=ctx["workspace"].id, patient_id=ctx["patient"].id,
            service_id=ctx["face"].id, name="Other Device Face Package",
            sessions_purchased=3, sale_price_minor=90000,
            purchased_at=ctx["start"] - timedelta(days=10),
            laser_device_key="other", laser_device_name="Other",
        )
        db.add(pack)
        db.flush()
        pack_id = pack.id
        db.commit()
    before = _financial_snapshot(ctx)
    rejected = post(ctx, key="wrong-device-package", device="other")
    assert rejected.status_code == 409, rejected.text
    assert "different laser device" in rejected.text
    assert _financial_snapshot(ctx) == before
    result = post(ctx, key="correct-other-package", device="other", package_id=pack_id)
    assert result.status_code == 201, result.text
    assert result.json()["laser_device_key"] == "other"
    assert result.json()["patient_package_id"] == str(pack_id)
    assert state(ctx)["face_remaining"] == 2
    assert state(ctx)["main_remaining"] == 1
    assert summary(ctx)["balance_minor"] == 0
    with ctx["sessions"]() as db:
        assert package_read(db, db.get(PatientPackage, pack_id)).sessions_remaining == 2


def test_pg17_independent_device_pulse_balance_overage_and_release(ctx):
    from app.services.pulse_billing import release_appointment_pulse_usage

    with ctx["sessions"]() as db:
        _configure_other_device_price(ctx, db)
        primary = _make_pg17_pulse_pack(ctx, db)
        secondary = _make_pg17_pulse_pack(ctx, db, device="other")
        primary_id, secondary_id = primary.id, secondary.id
        for device, rate in [("candela", 100), ("other", 250)]:
            db.add(PulseBillingSettings(
                workspace_id=ctx["workspace"].id, device_key=device,
                overage_price_minor=rate, currency="EGP",
            ))
        db.commit()

    before = _financial_snapshot(ctx)
    rejected = post(ctx, key="other-balance-short", device="other",
                    patient_package_id=None, pulse_mode="use_balance", pulses_used=1100)
    assert rejected.status_code == 409, rejected.text
    assert "short by 100 pulses" in rejected.text
    assert _financial_snapshot(ctx) == before
    result = post(ctx, key="other-overage", device="other",
                  patient_package_id=None, pulse_mode="overage", pulses_used=1100)
    assert result.status_code == 201, result.text
    line_id = UUID(result.json()["id"])
    assert result.json()["laser_device_key"] == "other"
    assert result.json()["laser_pulses_used"] == 1100
    assert result.json()["pulse_overage_charge_minor"] == 25000
    with ctx["sessions"]() as db:
        rows = list(db.scalars(select(PulseUsage).where(
            PulseUsage.appointment_additional_service_id == line_id
        )))
        assert len(rows) == 1
        assert rows[0].patient_pulse_pack_id == secondary_id
        assert rows[0].pulses_used == 1000
        assert rows[0].status == "consumed"
        assert db.scalar(select(func.count(PulseUsage.id)).where(
            PulseUsage.patient_pulse_pack_id == primary_id
        )) == 0
        appointment = db.get(Appointment, ctx["appointment"].id)
        release_appointment_pulse_usage(db, appointment=appointment,
            changed_by_user_id=ctx["user"].id, reason="test-release")
        db.commit()
        assert rows[0].status == "reversed"
        line = db.get(AppointmentAdditionalService, line_id)
        assert line.laser_pulses_used == 0
        assert line.pulse_overage_charge_minor == 0
        assert appointment.laser_device_key == "candela"
        assert appointment.duration_minutes == 30


@pytest.mark.parametrize("action", ["external_reschedule", "cancel", "no_show"])
def test_pg17_two_device_pulse_lifecycle(ctx, monkeypatch, action):
    start = ctx["start"] + timedelta(days=55)
    used_at = start - timedelta(hours=1)
    with ctx["sessions"]() as db:
        appointment = Appointment(
            workspace_id=ctx["workspace"].id, patient_id=ctx["patient"].id,
            branch_id=ctx["appointment"].branch_id, doctor_id=ctx["doctor"].id,
            service_id=ctx["primary"].id, start_at=start,
            end_at=start + timedelta(minutes=30), busy_start_at=start,
            busy_end_at=start + timedelta(minutes=30), duration_minutes=30,
            price_minor=50000, currency="EGP", laser_device_key="candela",
            laser_device_name="Candela", laser_pulses_used=120,
            billing_context="pulse_prepaid", status="confirmed",
        )
        db.add(appointment)
        db.flush()
        primary_pack = _make_pg17_pulse_pack(ctx, db)
        other_pack = _make_pg17_pulse_pack(ctx, db, device="other")
        line = AppointmentAdditionalService(
            workspace_id=appointment.workspace_id, appointment_id=appointment.id,
            service_id=ctx["face"].id, service_name="Face", unit_price_minor=32000,
            currency="EGP", laser_device_key="other", laser_device_name="Other",
            billing_context="pulse_prepaid", laser_pulses_used=80,
            pulse_resolution="balance", pulse_overage_charge_minor=0,
        )
        db.add(line)
        db.flush()
        rows = [
            PulseUsage(workspace_id=appointment.workspace_id,
                       patient_pulse_pack_id=primary_pack.id, appointment_id=appointment.id,
                       pulses_used=120, status="consumed", used_at=used_at),
            PulseUsage(workspace_id=appointment.workspace_id,
                       patient_pulse_pack_id=other_pack.id, appointment_id=appointment.id,
                       appointment_additional_service_id=line.id,
                       pulses_used=80, status="consumed", used_at=used_at),
        ]
        settlement = AppointmentPulseSettlement(
            workspace_id=appointment.workspace_id, appointment_id=appointment.id,
            pulses_used=120, pulses_from_balance=120, deficit_pulses=0,
            resolution="balance", overage_charge_minor=0, resolved_at=used_at,
        )
        db.add_all([*rows, settlement])
        db.commit()
        appointment_id, line_id, settlement_id = appointment.id, line.id, settlement.id
        usage_ids = [row.id for row in rows]
        pack_ids = [primary_pack.id, other_pack.id]
        desired = _external_reschedule_desired(appointment, start + timedelta(days=1))

    with ctx["sessions"]() as db:
        appointment = db.get(Appointment, appointment_id)
        if action == "external_reschedule":
            _stub_external_reschedule_side_effects(monkeypatch)
            result = sync_service._replace_external_appointment(
                db, workspace=ctx["workspace"], current=appointment,
                desired=desired, external_id="two-device-pulse-transfer", run_id=uuid4(),
            )
        else:
            for name in ("add_appointment_history", "cancel_pending_appointment_jobs"):
                monkeypatch.setattr(operations, name, lambda *_a, **_k: None)
            if action == "cancel":
                result = operations.cancel_appointment_operation(
                    db, workspace=ctx["workspace"], appointment_id=appointment_id,
                    changed_by_user_id=ctx["user"].id, reason="synthetic cancellation",
                    now=start - timedelta(days=2),
                )
            else:
                result = operations.update_operational_status_operation(
                    db, workspace_id=ctx["workspace"].id, appointment_id=appointment_id,
                    changed_by_user_id=ctx["user"].id, target_status="no_show",
                    now=start + timedelta(hours=1),
                )
        result_id = result.id
        db.commit()

    with ctx["sessions"]() as db:
        result = db.get(Appointment, result_id)
        line = db.get(AppointmentAdditionalService, line_id)
        settlement = db.get(AppointmentPulseSettlement, settlement_id)
        usages = [db.get(PulseUsage, uid) for uid in usage_ids]
        assert result.laser_device_key == "candela"
        assert result.duration_minutes == 30
        assert line.laser_device_key == "other"
        assert line.appointment_id == settlement.appointment_id == result_id
        assert [row.patient_pulse_pack_id for row in usages] == pack_ids
        assert [row.appointment_additional_service_id for row in usages] == [None, line_id]
        assert [row.appointment_id for row in usages] == [result_id, result_id]
        if action == "external_reschedule":
            assert db.get(Appointment, appointment_id).status == "rescheduled"
            assert [row.status for row in usages] == ["consumed", "consumed"]
            assert (result.laser_pulses_used, line.laser_pulses_used) == (120, 80)
            assert settlement.pulses_used == 120
        else:
            assert result.status == ("cancelled" if action == "cancel" else "no_show")
            assert [row.status for row in usages] == ["reversed", "reversed"]
            assert (result.laser_pulses_used, line.laser_pulses_used) == (0, 0)
            assert settlement.pulses_used == 0
        assert db.scalar(select(func.count(PulseUsage.id)).where(
            PulseUsage.patient_pulse_pack_id.in_(pack_ids)
        )) == 2
