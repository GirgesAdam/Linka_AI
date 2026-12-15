"""WP-RECEPTION-PACKAGE: link a package the patient already owns to an existing
visit item (primary service or an additional service line) on disposable PG17.

This suite NEVER connects to a configured application, Supabase, or shared DB.
Provide an isolated localhost-only EXISTING_PACKAGE_TEST_DATABASE_URL manually.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.api.dependencies.security import WorkspaceAccess, get_workspace_access
from app.api.routes import appointment_commerce as appointment_route
from app.api.routes import payments as payment_route
from app.database.base import Base
from app.database.session import get_db
from app.models import (
    ActivityEvent,
    Appointment,
    AppointmentAdditionalService,
    Branch,
    ClinicLaserDevice,
    Doctor,
    DoctorService,
    PackageUsage,
    Patient,
    PatientPackage,
    PaymentAllocation,
    PaymentTransaction,
    Service,
    ServiceDevicePrice,
    Staff,
    User,
    Workspace,
    WorkspaceMember,
)
from app.models.pulse_billing import PulseUsage
from app.services import appointment_commerce as commerce
from app.services.patient_packages import package_read

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
PURCHASED = START - timedelta(days=10)


@pytest.fixture(scope="module")
def engine():
    raw = os.environ.get("EXISTING_PACKAGE_TEST_DATABASE_URL")
    if not raw:
        if os.environ.get("CI"):
            pytest.fail("CI must provision a disposable PG17 package-service database; skipping is forbidden")
        pytest.skip("Requires explicitly configured disposable PG17 test DB")
    url = make_url(raw)
    assert url.host in {"127.0.0.1", "localhost"}
    assert url.port == 55432
    assert url.database == "package_service_ci"
    assert url.username == "package_ci_user"
    db_engine = create_engine(raw, pool_pre_ping=True)
    tables = {
        "workspaces", "users", "workspace_members", "staff", "doctors",
        "doctor_services", "branches", "patients", "services", "appointments",
        "patient_packages", "package_usages", "appointment_additional_services",
        "clinic_laser_devices", "service_device_prices", "activity_events",
        "payment_transactions", "payment_allocations", "appointment_product_lines",
        "patient_pulse_packs", "appointment_pulse_settlements",
        "pulse_billing_settings", "pulse_usages", "vault_ledger_entries",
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


def _package(workspace_id, patient_id, service_id, **overrides):
    values = dict(
        workspace_id=workspace_id, patient_id=patient_id, service_id=service_id,
        name="Synthetic Package", sessions_purchased=2, sale_price_minor=100000,
        purchased_at=PURCHASED, laser_device_key="candela", laser_device_name="Candela",
    )
    values.update(overrides)
    return PatientPackage(**values)


def _appointment(ctx_ids, *, start=START, status="confirmed", **overrides):
    values = dict(
        workspace_id=ctx_ids["workspace_id"], patient_id=ctx_ids["patient_id"],
        branch_id=ctx_ids["branch_id"], doctor_id=ctx_ids["doctor_id"],
        service_id=ctx_ids["primary_id"], billing_context="standard",
        laser_device_key="candela", laser_device_name="Candela",
        start_at=start, end_at=start + timedelta(minutes=30),
        busy_start_at=start, busy_end_at=start + timedelta(minutes=30),
        duration_minutes=30, price_minor=50000, currency="EGP", status=status,
    )
    values.update(overrides)
    return Appointment(**values)


@pytest.fixture()
def ctx(engine, monkeypatch):
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with sessions() as db:
        suffix = uuid4().hex[:10]
        workspace = Workspace(name="Reception Package Workspace", slug="rcp-pkg-" + suffix)
        other_workspace = Workspace(name="Other Workspace", slug="rcp-other-" + suffix)
        user = User(email="rcp-" + suffix + "@example.invalid")
        db.add_all([workspace, other_workspace, user])
        db.flush()
        member = WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="admin")
        patient = Patient(workspace_id=workspace.id, first_name="Synthetic Patient")
        other_patient = Patient(workspace_id=workspace.id, first_name="Other Patient")
        foreign_patient = Patient(workspace_id=other_workspace.id, first_name="Foreign Patient")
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
        foreign_service = Service(
            workspace_id=other_workspace.id, name="Full Body", slug="full-body",
            operational_category="laser", requires_laser_device=True,
            duration_minutes=30, price_minor=50000, currency="EGP",
        )
        devices = [
            ClinicLaserDevice(workspace_id=workspace.id, device_key="candela", name="Candela"),
            ClinicLaserDevice(workspace_id=workspace.id, device_key="other", name="Other"),
            ClinicLaserDevice(workspace_id=other_workspace.id, device_key="candela", name="Candela"),
        ]
        db.add_all([
            member, patient, other_patient, foreign_patient, branch, staff,
            primary, face, foreign_service, *devices,
        ])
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
        main_pkg = _package(workspace.id, patient.id, primary.id, name="Full Body Package")
        face_pkg = _package(workspace.id, patient.id, face.id, name="Face Package", sale_price_minor=40000)
        foreign_pkg = _package(other_workspace.id, foreign_patient.id, foreign_service.id)
        db.add_all([main_pkg, face_pkg, foreign_pkg])
        db.flush()
        ids = {
            "workspace_id": workspace.id, "patient_id": patient.id, "branch_id": branch.id,
            "doctor_id": doctor.id, "primary_id": primary.id,
        }
        appt = _appointment(ids)
        db.add(appt)
        db.flush()
        line = AppointmentAdditionalService(
            workspace_id=workspace.id, appointment_id=appt.id, service_id=face.id,
            service_name="Face", unit_price_minor=20000, currency="EGP",
            laser_device_key="candela", laser_device_name="Candela",
            created_by_user_id=user.id,
        )
        db.add(line)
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
    monkeypatch.setattr(appointment_route, "_require_local_write", lambda *_args: None)

    with TestClient(app) as client:
        yield {
            "client": client, "sessions": sessions, "workspace": workspace, "user": user,
            "patient": patient, "other_patient": other_patient, "ids": ids,
            "appointment": appt, "line": line, "primary": primary, "face": face,
            "main_pkg": main_pkg, "face_pkg": face_pkg, "foreign_pkg": foreign_pkg,
        }


def link_primary(ctx, package_id, *, key="link-primary-1", appointment_id=None):
    return ctx["client"].post(
        f"/booking/appointments/{appointment_id or ctx['appointment'].id}/existing-package",
        json={"patient_package_id": str(package_id)},
        headers={"Idempotency-Key": key} if key else {},
    )


def link_line(ctx, package_id, *, key="link-line-1", line_id=None):
    return ctx["client"].post(
        f"/booking/appointments/{ctx['appointment'].id}/additional-services/"
        f"{line_id or ctx['line'].id}/existing-package",
        json={"patient_package_id": str(package_id)},
        headers={"Idempotency-Key": key} if key else {},
    )


def add_package(ctx, service=None, **overrides):
    with ctx["sessions"]() as db:
        package = _package(
            ctx["workspace"].id, overrides.pop("patient_id", ctx["patient"].id),
            (service or ctx["primary"]).id, **overrides,
        )
        db.add(package)
        db.commit()
        return package


def remaining(ctx, package):
    with ctx["sessions"]() as db:
        return package_read(db, db.get(PatientPackage, package.id)).sessions_remaining


def summary(ctx, appointment_id=None):
    response = ctx["client"].get(f"/payments/appointments/{appointment_id or ctx['appointment'].id}")
    assert response.status_code == 200, response.text
    return response.json()


def snapshot(ctx):
    """Every row this feature could touch, for no-partial-mutation checks."""
    with ctx["sessions"]() as db:
        ws = ctx["workspace"].id
        appt = db.get(Appointment, ctx["appointment"].id)
        line = db.get(AppointmentAdditionalService, ctx["line"].id)
        return {
            "appointment": (appt.patient_package_id, appt.billing_context, appt.package_external_id),
            "line": (line.patient_package_id, line.billing_context),
            "usages": sorted(
                (str(u.id), str(u.patient_package_id), u.status, str(u.appointment_additional_service_id))
                for u in db.scalars(select(PackageUsage).where(PackageUsage.workspace_id == ws))
            ),
            "transactions": db.scalar(select(func.count(PaymentTransaction.id)).where(
                PaymentTransaction.workspace_id == ws)),
            "allocations": db.scalar(select(func.count(PaymentAllocation.id)).where(
                PaymentAllocation.workspace_id == ws)),
            "pulse_usages": db.scalar(select(func.count(PulseUsage.id)).where(PulseUsage.workspace_id == ws)),
            "packages": db.scalar(select(func.count(PatientPackage.id)).where(PatientPackage.workspace_id == ws)),
            "link_events": db.scalar(select(func.count(ActivityEvent.id)).where(
                ActivityEvent.workspace_id == ws,
                ActivityEvent.action.in_((
                    "appointment.existing_package_linked",
                    "appointment.additional_service_existing_package_linked",
                )),
            )),
        }


def assert_rejected_unchanged(ctx, response, before, *, status_code=409, contains=None):
    assert response.status_code == status_code, response.text
    if contains:
        assert contains in response.json()["detail"]
    assert snapshot(ctx) == before


def pay(ctx, amount_minor):
    with ctx["sessions"]() as db:
        payment = PaymentTransaction(
            workspace_id=ctx["workspace"].id, appointment_id=ctx["appointment"].id,
            patient_id=ctx["patient"].id, transaction_type="payment", amount_minor=amount_minor,
            currency="EGP", payment_method="cash", source="staff",
        )
        db.add(payment)
        db.flush()
        db.add(PaymentAllocation(
            workspace_id=ctx["workspace"].id, appointment_id=ctx["appointment"].id,
            transaction_id=payment.id, amount_minor=amount_minor,
        ))
        db.commit()


# --------------------------------------------------------------------- success


def test_primary_link_reserves_one_session_records_staff_and_drops_service_charge(ctx):
    assert summary(ctx)["price_minor"] == 70000
    response = link_primary(ctx, ctx["main_pkg"].id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["patient_package_id"] == str(ctx["main_pkg"].id)
    assert body["line_id"] is None
    assert body["usage_status"] == "reserved"
    assert body["package"]["sessions_remaining"] == 1
    snap = snapshot(ctx)
    assert snap["appointment"][0] == ctx["main_pkg"].id
    assert snap["appointment"][1] == "package_prepaid"
    assert snap["line"] == (None, "standard")
    assert snap["transactions"] == 0 and snap["packages"] == 2  # nothing purchased
    assert summary(ctx)["price_minor"] == 20000  # only the face line remains due
    with ctx["sessions"]() as db:
        event = db.scalar(select(ActivityEvent).where(
            ActivityEvent.action == "appointment.existing_package_linked",
            ActivityEvent.entity_id == ctx["appointment"].id,
        ))
        assert event.actor_type == "staff"
        assert event.actor_user_id == ctx["user"].id
        assert event.metadata_json["package_id"] == str(ctx["main_pkg"].id)


def test_additional_line_link_touches_only_that_line(ctx):
    response = link_line(ctx, ctx["face_pkg"].id)
    assert response.status_code == 200, response.text
    assert response.json()["line_id"] == str(ctx["line"].id)
    snap = snapshot(ctx)
    assert snap["line"] == (ctx["face_pkg"].id, "package_prepaid")
    assert snap["appointment"] == (None, "standard", None)
    assert remaining(ctx, ctx["face_pkg"]) == 1
    assert remaining(ctx, ctx["main_pkg"]) == 2
    assert summary(ctx)["price_minor"] == 50000
    assert snap["transactions"] == 0


def test_unpaid_owned_package_is_usable(ctx):
    # Owner decision: package payment balance never gates usage.
    response = link_primary(ctx, ctx["main_pkg"].id)
    assert response.status_code == 200, response.text
    with ctx["sessions"]() as db:
        pkg = package_read(db, db.get(PatientPackage, ctx["main_pkg"].id), include_financials=True)
        assert pkg.sale_price_minor == 100000


def test_completed_visit_consumes_exactly_one_session_for_the_linked_item(ctx):
    with ctx["sessions"]() as db:
        db.get(Appointment, ctx["appointment"].id).status = "completed"
        db.commit()
    assert link_line(ctx, ctx["face_pkg"].id).status_code == 200
    assert link_primary(ctx, ctx["main_pkg"].id).status_code == 200
    with ctx["sessions"]() as db:
        usages = db.scalars(select(PackageUsage).where(
            PackageUsage.appointment_id == ctx["appointment"].id)).all()
        assert sorted(u.status for u in usages) == ["consumed", "consumed"]
        assert all(u.sessions_used == 1 and u.used_at is not None for u in usages)
    assert remaining(ctx, ctx["face_pkg"]) == 1
    assert remaining(ctx, ctx["main_pkg"]) == 1


# ------------------------------------------------------------------ idempotency


def test_same_key_replay_returns_same_link_without_second_usage(ctx):
    first = link_primary(ctx, ctx["main_pkg"].id)
    after_first = snapshot(ctx)
    second = link_primary(ctx, ctx["main_pkg"].id)
    assert first.status_code == second.status_code == 200
    assert first.json()["usage_id"] == second.json()["usage_id"]
    assert snapshot(ctx) == after_first
    assert after_first["link_events"] == 1


def test_retry_without_key_is_a_no_op_for_the_same_package(ctx):
    assert link_line(ctx, ctx["face_pkg"].id, key=None).status_code == 200
    before = snapshot(ctx)
    again = link_line(ctx, ctx["face_pkg"].id, key=None)
    assert again.status_code == 200
    assert snapshot(ctx) == before


def test_same_key_with_a_different_package_is_rejected(ctx):
    other = add_package(ctx, name="Second Full Body")
    assert link_primary(ctx, ctx["main_pkg"].id).status_code == 200
    before = snapshot(ctx)
    assert_rejected_unchanged(
        ctx, link_primary(ctx, other.id), before,
        contains="Idempotency key was already used",
    )


def test_already_linked_to_another_package_is_rejected(ctx):
    other = add_package(ctx, name="Second Full Body")
    assert link_primary(ctx, ctx["main_pkg"].id).status_code == 200
    before = snapshot(ctx)
    assert_rejected_unchanged(
        ctx, link_primary(ctx, other.id, key="new-key"), before, contains="already linked",
    )


# ------------------------------------------------------------- eligibility


@pytest.mark.parametrize(
    "case",
    [
        "other_patient", "foreign_workspace", "wrong_service", "wrong_device",
        "expired", "cancelled", "purchased_after_visit", "no_sessions_left",
    ],
)
def test_ineligible_packages_rejected_without_mutation(ctx, case):
    if case == "other_patient":
        package_id = add_package(ctx, patient_id=ctx["other_patient"].id).id
    elif case == "foreign_workspace":
        package_id = ctx["foreign_pkg"].id
    elif case == "wrong_service":
        package_id = ctx["face_pkg"].id
    elif case == "wrong_device":
        package_id = add_package(ctx, laser_device_key="other", laser_device_name="Other").id
    elif case == "expired":
        package_id = add_package(ctx, expires_at=date(2026, 11, 1)).id
    elif case == "cancelled":
        package_id = add_package(ctx, status="cancelled").id
    elif case == "purchased_after_visit":
        package_id = add_package(ctx, purchased_at=START + timedelta(hours=1)).id
    else:
        package_id = add_package(ctx, opening_sessions_remaining=0).id
    before = snapshot(ctx)
    response = link_primary(ctx, package_id)
    assert_rejected_unchanged(ctx, response, before)


def test_line_rejects_package_for_the_primary_service(ctx):
    before = snapshot(ctx)
    assert_rejected_unchanged(
        ctx, link_line(ctx, ctx["main_pkg"].id), before, contains="different service",
    )


def test_cancelled_visit_is_rejected(ctx):
    with ctx["sessions"]() as db:
        db.get(Appointment, ctx["appointment"].id).status = "cancelled"
        db.commit()
    before = snapshot(ctx)
    assert_rejected_unchanged(ctx, link_primary(ctx, ctx["main_pkg"].id), before)
    assert_rejected_unchanged(ctx, link_line(ctx, ctx["face_pkg"].id), before)


def test_pulse_billed_items_are_rejected(ctx):
    with ctx["sessions"]() as db:
        db.get(Appointment, ctx["appointment"].id).billing_context = "pulse_prepaid"
        db.get(AppointmentAdditionalService, ctx["line"].id).billing_context = "pulse_prepaid"
        db.commit()
    before = snapshot(ctx)
    assert_rejected_unchanged(ctx, link_primary(ctx, ctx["main_pkg"].id), before, contains="pulse")
    assert_rejected_unchanged(ctx, link_line(ctx, ctx["face_pkg"].id), before, contains="pulse")


def test_released_usage_slot_is_reused_for_the_new_package(ctx):
    old = add_package(ctx, name="Old Full Body")
    with ctx["sessions"]() as db:
        db.add(PackageUsage(
            workspace_id=ctx["workspace"].id, patient_package_id=old.id,
            appointment_id=ctx["appointment"].id, sessions_used=1, status="released",
        ))
        db.commit()
    response = link_primary(ctx, ctx["main_pkg"].id)
    assert response.status_code == 200, response.text
    with ctx["sessions"]() as db:
        usages = db.scalars(select(PackageUsage).where(
            PackageUsage.appointment_id == ctx["appointment"].id)).all()
        assert [(u.patient_package_id, u.status) for u in usages] == [(ctx["main_pkg"].id, "reserved")]
        event = db.scalar(select(ActivityEvent).where(
            ActivityEvent.action == "appointment.existing_package_linked",
            ActivityEvent.entity_id == ctx["appointment"].id,
        ))
        assert event.metadata_json["previous_released_package_id"] == str(old.id)
    assert remaining(ctx, old) == 2 and remaining(ctx, ctx["main_pkg"]) == 1


def test_consumed_usage_on_unlinked_item_is_refused(ctx):
    with ctx["sessions"]() as db:
        db.add(PackageUsage(
            workspace_id=ctx["workspace"].id, patient_package_id=ctx["main_pkg"].id,
            appointment_id=ctx["appointment"].id, sessions_used=1, status="consumed",
            used_at=START,
        ))
        db.commit()
    before = snapshot(ctx)
    assert_rejected_unchanged(ctx, link_primary(ctx, ctx["main_pkg"].id), before, contains="already linked")


# ------------------------------------------------------------ money protection


def test_payment_covering_the_primary_service_blocks_link_and_keeps_history(ctx):
    pay(ctx, 30000)  # more than the 20000 that would remain due after linking
    before = snapshot(ctx)
    assert_rejected_unchanged(
        ctx, link_primary(ctx, ctx["main_pkg"].id), before, contains="Refund or reconcile",
    )
    assert summary(ctx)["net_paid_minor"] == 30000


def test_payment_that_still_fits_remaining_due_allows_link(ctx):
    pay(ctx, 20000)  # exactly the face line, which stays due
    response = link_primary(ctx, ctx["main_pkg"].id)
    assert response.status_code == 200, response.text
    after = summary(ctx)
    assert (after["price_minor"], after["net_paid_minor"], after["balance_minor"]) == (20000, 20000, 0)
    assert snapshot(ctx)["transactions"] == 1


def test_payment_covering_the_line_blocks_line_link(ctx):
    pay(ctx, 60000)
    before = snapshot(ctx)
    assert_rejected_unchanged(
        ctx, link_line(ctx, ctx["face_pkg"].id), before, contains="Refund or reconcile",
    )


# ----------------------------------------------------------------- concurrency


def test_concurrent_links_cannot_double_book_the_last_session(ctx):
    last = add_package(ctx, name="Last Session", opening_sessions_remaining=1)
    with ctx["sessions"]() as db:
        second = _appointment(ctx["ids"], start=START + timedelta(days=1))
        db.add(second)
        db.commit()
    sessions = ctx["sessions"]
    first_db = sessions()
    commerce.link_existing_package_to_appointment(
        first_db, workspace_id=ctx["workspace"].id, appointment_id=ctx["appointment"].id,
        patient_package_id=last.id, created_by_user_id=ctx["user"].id, idempotency_key="race-a",
    )
    outcome: dict = {}

    def contender():
        with sessions() as db:
            try:
                commerce.link_existing_package_to_appointment(
                    db, workspace_id=ctx["workspace"].id, appointment_id=second.id,
                    patient_package_id=last.id, created_by_user_id=ctx["user"].id,
                    idempotency_key="race-b",
                )
                db.commit()
                outcome["result"] = "linked"
            except commerce.AppointmentCommerceError as exc:
                db.rollback()
                outcome["result"] = str(exc)

    thread = threading.Thread(target=contender)
    thread.start()
    time.sleep(0.5)
    assert thread.is_alive(), "second request must wait on the package row lock"
    first_db.commit()
    first_db.close()
    thread.join(timeout=10)
    assert "0 session(s) remaining" in outcome["result"]
    assert remaining(ctx, last) == 0
    with sessions() as db:
        assert db.scalar(select(func.count(PackageUsage.id)).where(
            PackageUsage.patient_package_id == last.id,
            PackageUsage.status.in_(("reserved", "consumed")),
        )) == 1


# ------------------------------------------------------------------ list API


def test_linkable_packages_lists_only_own_compatible_packages(ctx):
    add_package(ctx, patient_id=ctx["other_patient"].id, name="Other patient")
    add_package(ctx, laser_device_key="other", laser_device_name="Other", name="Other device")
    add_package(ctx, expires_at=date(2026, 11, 1), name="Expired")
    response = ctx["client"].get(f"/booking/appointments/{ctx['appointment'].id}/linkable-packages")
    assert response.status_code == 200, response.text
    targets = {item["target"]: item for item in response.json()}
    assert [p["id"] for p in targets["primary"]["packages"]] == [str(ctx["main_pkg"].id)]
    assert [p["id"] for p in targets["additional_service"]["packages"]] == [str(ctx["face_pkg"].id)]
    assert targets["additional_service"]["line_id"] == str(ctx["line"].id)
    assert targets["primary"]["payment_block"] is None


def test_linkable_packages_reports_payment_block_and_drops_linked_items(ctx):
    pay(ctx, 60000)
    response = ctx["client"].get(f"/booking/appointments/{ctx['appointment'].id}/linkable-packages")
    targets = {item["target"]: item for item in response.json()}
    assert "Refund or reconcile" in targets["primary"]["payment_block"]
    with ctx["sessions"]() as db:
        db.query(PaymentAllocation).filter(PaymentAllocation.workspace_id == ctx["workspace"].id).delete()
        db.query(PaymentTransaction).filter(PaymentTransaction.workspace_id == ctx["workspace"].id).delete()
        db.commit()
    assert link_primary(ctx, ctx["main_pkg"].id).status_code == 200
    response = ctx["client"].get(f"/booking/appointments/{ctx['appointment'].id}/linkable-packages")
    assert [item["target"] for item in response.json()] == ["additional_service"]
