# ruff: noqa: F401, F811
"""Actual frontend server actions through FastAPI on the additive 0102 PG17 CI DB."""
from __future__ import annotations

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event, Lock, Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from test_appointment_checkout_completion_pg17 import checkout_tables, make_standard, visit
from test_existing_package_additional_service_pg17 import ctx, engine

from app.api.dependencies.security import WorkspaceAccess, get_workspace_access
from app.api.routes import booking, crm, inventory
from app.database.session import get_db
from app.models import (
    ActivityEvent,
    Appointment,
    AppointmentAdditionalService,
    AppointmentProductLine,
    AppointmentStatusHistory,
    BranchWorkingHour,
    ClinicProduct,
    DoctorBranch,
    DoctorWorkingHour,
    PackageUsage,
    Patient,
    PaymentTransaction,
    User,
    Workspace,
    WorkspaceMember,
)
from app.models.pulse_billing import (
    AppointmentPulseSettlement,
    PatientPulsePack,
    PulseBillingSettings,
    PulseUsage,
)
from app.models.vault import VaultAccount, VaultLedgerEntry

pytestmark = pytest.mark.skipif(
    os.environ.get("VISIT_RUNTIME_PG17_REQUIRED") != "1",
    reason="Dedicated 0102 vault workflow runs this against its disposable migrated database.",
)


@pytest.mark.parametrize(("scenario", "method", "expected"), [
    ("standard", "cash", [10000, 40000, -1000, -9000]),
    ("standard", "visa", [10000, 40000, -1000, -9000]),
    ("standard", "instapay", [10000, 40000, -1000, -9000]),
    ("lost_after", "cash", [10000]),
    ("refund_lost", "cash", [10000, -3000]),
    ("pulse", "cash", [4000]),
    ("stale", "cash", [5000]),
    ("package", "cash", []),
    ("future", "cash", [10000]),
    ("reception", "cash", [10000]),
    ("denied", "cash", []),
    ("phone", "cash", []),
    ("booking", "cash", []),
    ("commerce", "cash", [72000]),
])
def test_actual_visit_server_action_on_pg17(visit, scenario, method, expected):
    # The imported fixture verifies the exact disposable localhost DSN.
    with visit["sessions"]() as db:
        assert db.scalar(text("SELECT current_setting('server_version_num')")) == "170006"
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0102_package_branch_vault"
    if scenario != "package":
        make_standard(visit)
    extras = {}
    if scenario in {"booking", "commerce"}:
        with visit["sessions"].begin() as db:
            a = db.get(Appointment, visit["appointment"].id)
            extras = {"patient_id": str(a.patient_id), "branch_id": str(a.branch_id),
                      "doctor_id": str(a.doctor_id), "service_id": str(a.service_id),
                      "face_id": str(visit["face"].id)}
            if scenario == "booking":
                extras["date"] = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
                db.add(DoctorBranch(workspace_id=a.workspace_id, doctor_id=a.doctor_id, branch_id=a.branch_id))
                db.flush()
                for weekday in range(7):
                    db.add(BranchWorkingHour(workspace_id=a.workspace_id, branch_id=a.branch_id,
                                             weekday=weekday, start_time=time(9), end_time=time(18)))
                    db.add(DoctorWorkingHour(workspace_id=a.workspace_id, doctor_id=a.doctor_id,
                                             branch_id=a.branch_id, weekday=weekday,
                                             start_time=time(9), end_time=time(18)))
            else:
                product = ClinicProduct(workspace_id=a.workspace_id, name="Synthetic Product", quantity_on_hand=5)
                db.add(product)
                db.flush()
                extras["product_id"] = str(product.id)
        if scenario == "commerce":
            visit["app"].include_router(inventory.router, prefix="/inventory")
    if scenario == "pulse":
        with visit["sessions"].begin() as db:
            a = db.get(Appointment, visit["appointment"].id)
            a.laser_pulses_used = 100
            db.add(PatientPulsePack(
                workspace_id=a.workspace_id, patient_id=a.patient_id,
                device_key="candela", device_name="Candela",
                pulses_purchased=60, sale_price_minor=0, purchased_at=datetime.now(UTC),
            ))
            db.add(PulseBillingSettings(
                workspace_id=a.workspace_id, device_key="candela", overage_price_minor=100, currency="EGP",
            ))
    if scenario == "future":
        with visit["sessions"].begin() as db:
            a = db.get(Appointment, visit["appointment"].id)
            future = datetime.now(UTC) + timedelta(days=3)
            a.start_at = a.busy_start_at = future
            a.end_at = a.busy_end_at = future + timedelta(minutes=30)
    if scenario == "phone":
        with visit["sessions"].begin() as db:
            wid = visit["workspace"].id
            db.add_all([
                Patient(workspace_id=wid, first_name="Formatted Synthetic",
                        phone="+20 (150) 000-0001", phone_normalized="+201500000001"),
                Patient(workspace_id=wid, first_name="Local Synthetic",
                        phone="01000000002", phone_normalized="01000000002"),
                Patient(workspace_id=wid, first_name="International Synthetic",
                        phone="+201000000002", phone_normalized="+201000000002"),
            ])
        visit["app"].include_router(crm.router, prefix="/crm")
    if scenario in {"reception", "denied", "booking"}:
        visit["member"].role = "member"
        visit["member"].section_access = {
            "clinic_operations": scenario != "denied",
            "administration": False,
        }

    visit["app"].include_router(booking.router, prefix="/booking")
    aid = str(visit["appointment"].id)
    allowed = {
        "/booking/appointments/" + aid + "/operations",
        "/payments/appointments/" + aid,
        "/payments/appointments/" + aid + "/checkout",
        "/payments/appointments/" + aid + "/refunds",
        "/payments/appointments/" + aid + "/checkout/recovery",
        "/payments/appointments/" + aid + "/refunds/recovery",
    }

    if scenario == "commerce":
        allowed.update({f"/inventory/appointments/{aid}/products", f"/booking/appointments/{aid}/additional-services"})
    if scenario == "booking":
        allowed.update({"/booking/appointments", "/booking/appointments/quick"})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def forward(self):
            if (self.path not in allowed
                    and not (scenario == "phone" and self.path.startswith("/crm/patients?q="))
                    and not (scenario == "booking" and (self.path.startswith("/booking/availability?")
                             or re.fullmatch(r"/booking/appointments/[0-9a-f-]{36}/reschedule", self.path)))):
                self.send_error(403)
                return
            headers = {"Content-Type": "application/json"}
            key = self.headers.get("Idempotency-Key")
            if key:
                headers["Idempotency-Key"] = key
            review = self.headers.get("Financial-Review")
            if review:
                headers["Financial-Review"] = review
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            response = visit["client"].request(
                self.command, self.path, content=body, headers=headers,
            )
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        do_GET = forward
        do_POST = forward

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            runner = Path(__file__).resolve().parents[2] / "frontend/tests/visit-financial-runtime.mjs"
            result = subprocess.run(
                ["node", "--experimental-strip-types", str(runner),
                 f"http://127.0.0.1:{server.server_port}", aid, scenario, method, json.dumps(extras)],
                capture_output=True, text=True, timeout=60, check=False,
            )
            assert result.returncode == 0, result.stdout + result.stderr
            assert "VISIT_SERVER_ACTION_REAL_API_PASS" in result.stdout
        finally:
            server.shutdown()
            thread.join(timeout=5)

    with visit["sessions"]() as db:
        wid = visit["workspace"].id
        transactions = list(db.scalars(select(PaymentTransaction).where(
            PaymentTransaction.workspace_id == wid,
        )))
        rows = list(db.scalars(select(VaultLedgerEntry).where(
            VaultLedgerEntry.workspace_id == wid,
            VaultLedgerEntry.payment_transaction_id.is_not(None),
        )))
        assert sorted(row.amount_minor for row in rows) == sorted(expected)
        assert len(transactions) == len(rows) == len(expected)
        assert len({row.payment_transaction_id for row in rows}) == len(rows)
        assert {row.payment_transaction_id for row in rows} == {tx.id for tx in transactions}
        account_kind = {"cash": "reception", "visa": "main_visa", "instapay": "main_instapay"}[method]
        assert all(db.get(VaultAccount, row.account_id).kind == account_kind for row in rows)
        assert all(tx.payment_method == method for tx in transactions)
        if scenario == "booking":
            appointments = list(db.scalars(select(Appointment).where(Appointment.workspace_id == wid)))
            assert len(appointments) == 4
            assert len([a for a in appointments if a.is_quick_booking]) == 1
            old = next(a for a in appointments if a.status == "rescheduled")
            replacement = next(a for a in appointments if a.rescheduled_from_appointment_id == old.id)
            assert replacement.patient_id == old.patient_id
            assert replacement.start_at > old.start_at
        if scenario == "commerce":
            product = db.scalar(select(ClinicProduct).where(ClinicProduct.workspace_id == wid))
            assert product.quantity_on_hand == 3
            line = db.scalar(select(AppointmentProductLine).where(AppointmentProductLine.workspace_id == wid))
            assert (line.quantity, line.unit_price_minor) == (2, 1000)
            extra = db.scalar(select(AppointmentAdditionalService).where(AppointmentAdditionalService.workspace_id == wid))
            assert extra.service_id == visit["face"].id
        if scenario == "package":
            usage = db.scalar(select(PackageUsage).where(
                PackageUsage.appointment_id == visit["appointment"].id,
            ))
            assert usage.status == "consumed"
        if scenario == "future":
            assert db.get(Appointment, visit["appointment"].id).status == "completed"

        if scenario in {"package", "lost_after", "refund_lost", "pulse", "future"}:
            assert len(list(db.scalars(select(ActivityEvent).where(
                ActivityEvent.workspace_id == wid, ActivityEvent.action == "appointment.checkout",
            )))) == 1
            assert len(list(db.scalars(select(AppointmentStatusHistory).where(
                AppointmentStatusHistory.appointment_id == visit["appointment"].id,
            )))) == 1
        if scenario == "pulse":
            settlement = db.scalar(select(AppointmentPulseSettlement).where(
                AppointmentPulseSettlement.appointment_id == visit["appointment"].id,
            ))
            assert (settlement.pulses_from_balance, settlement.deficit_pulses, settlement.overage_charge_minor) == (60, 40, 4000)
            usages = list(db.scalars(select(PulseUsage).where(
                PulseUsage.appointment_id == visit["appointment"].id,
            )))
            assert len(usages) == 1 and usages[0].pulses_used == 60 and usages[0].status == "consumed"

@pytest.mark.parametrize("kind", ["checkout", "refunds"])
def test_independent_clients_commit_recovery_and_atomic_stale_rejection(visit, kind):
    """Hold a real transaction after all financial writes but before COMMIT."""
    make_standard(visit)
    app = visit["app"]
    client = visit["client"]
    aid = str(visit["appointment"].id)
    path = "/payments/appointments/" + aid
    payment_body = {"amount_minor": 10000, "payment_method": "cash", "discount_minor": 0}
    if kind == "refunds":
        payment = client.post(path + "/checkout", json=payment_body, headers={"Idempotency-Key": "seed"})
        assert payment.status_code == 200, payment.text
        body = {
            "amount_minor": 3000, "payment_transaction_id": payment.json()["transactions"][0]["id"],
            "reason": "Original refund intent",
        }
        expected = [10000, -3000]
    else:
        body = payment_body
        expected = [10000]
    review = client.get(path).json()["financial_review"]
    endpoint = path + "/" + kind
    headers = {"Idempotency-Key": "concurrent-key", "Financial-Review": review}
    receipt_headers = {"Idempotency-Key": "concurrent-key"}
    entered, release = Event(), Event()
    first = Lock()
    did_hold = False

    def held_db():
        nonlocal did_hold
        with visit["sessions"]() as db:
            original_commit = db.commit

            def commit():
                nonlocal did_hold
                with first:
                    hold = not did_hold
                    did_hold = True
                if hold:
                    entered.set()
                    assert release.wait(15), "test did not release commit"
                original_commit()

            db.commit = commit
            yield db

    app.dependency_overrides[get_db] = held_db
    with TestClient(app) as second, TestClient(app) as third, ThreadPoolExecutor(max_workers=3) as pool:
        original = pool.submit(client.post, endpoint, json=body, headers=headers)
        try:
            assert entered.wait(10), "original request did not reach COMMIT"
            unknown = second.post(endpoint + "/recovery", json=body, headers=receipt_headers)
            assert unknown.status_code == 200 and unknown.json() == {"status": "unknown"}
            replay = pool.submit(second.post, endpoint, json=body, headers=headers)
            stale = pool.submit(third.post, endpoint, json=body, headers={**headers, "Idempotency-Key": "different-key"})
        finally:
            release.set()
        assert original.result(timeout=15).status_code in {200, 201}
        assert replay.result(timeout=15).status_code in {200, 201}
        stale_result = stale.result(timeout=15)
        assert stale_result.status_code == 409, stale_result.text
        assert stale_result.json()["detail"]["code"] == "financial_review_stale"

    def counts():
        with visit["sessions"]() as db:
            wid = visit["workspace"].id
            tx = list(db.scalars(select(PaymentTransaction).where(PaymentTransaction.workspace_id == wid)))
            ledger = list(db.scalars(select(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == wid, VaultLedgerEntry.payment_transaction_id.is_not(None),
            )))
            history = list(db.scalars(select(AppointmentStatusHistory).where(
                AppointmentStatusHistory.appointment_id == visit["appointment"].id,
            )))
            checkout_events = list(db.scalars(select(ActivityEvent).where(
                ActivityEvent.workspace_id == wid, ActivityEvent.action == "appointment.checkout",
            )))
            assert sorted(e.amount_minor for e in ledger) == sorted(expected)
            assert len(tx) == len(ledger) == len(expected)
            assert {t.id for t in tx} == {e.payment_transaction_id for e in ledger}
            assert len(history) == len(checkout_events) == 1
            return ({t.id for t in tx}, {e.id for e in ledger}, {h.id for h in history}, {e.id for e in checkout_events})

    before = counts()
    response = client.post(endpoint + "/recovery", json=body, headers=receipt_headers)
    assert response.status_code == 200 and response.json() == {"status": "committed"}
    mismatched = client.post(endpoint + "/recovery", json={**body, "amount_minor": body["amount_minor"] + 1}, headers=receipt_headers)
    assert mismatched.status_code == 409
    absent = client.post(endpoint + "/recovery", json=body, headers={"Idempotency-Key": "absent"})
    assert absent.status_code == 200 and absent.json() == {"status": "unknown"}
    # Actual permission dependency; no fake financial route.
    visit["member"].role = "member"
    visit["member"].section_access = {"clinic_operations": kind == "refunds", "administration": False}
    denied = client.post(endpoint + "/recovery", json=body, headers=receipt_headers)
    assert denied.status_code == 403
    # A different authorized workspace must not disclose the receipt.
    with visit["sessions"].begin() as db:
        from uuid import uuid4
        ws = Workspace(name="Other synthetic", slug="other-recovery-" + uuid4().hex)
        user = User(email=uuid4().hex + "@example.invalid")
        db.add_all([ws, user])
        db.flush()
        member = WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="admin")
        db.add(member)
        db.flush()
    app.dependency_overrides[get_workspace_access] = lambda: WorkspaceAccess(user=user, workspace=ws, membership=member)
    foreign = client.post(endpoint + "/recovery", json=body, headers=receipt_headers)
    assert foreign.status_code == 404
    assert counts() == before
