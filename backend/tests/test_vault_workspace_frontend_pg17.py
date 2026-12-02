# ruff: noqa: F401, F811
"""Exercise actual Vault Server Actions and package receipt posting on isolated 0102 PostgreSQL."""

from __future__ import annotations

import os
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Barrier, Thread
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from test_appointment_checkout_completion_pg17 import checkout_tables, visit
from test_existing_package_additional_service_pg17 import ctx, engine

from app.api.routes import vault
from app.models import Branch, PaymentAllocation, PaymentTransaction
from app.models.activity_event import ActivityEvent
from app.models.expense import Expense
from app.models.patient_package import PackageUsage, PatientPackage
from app.models.vault import VaultAccount, VaultLedgerEntry, VaultPendingPayment, VaultTransfer
from app.services import patient_packages as package_service
from app.services.patient_packages import PackageOperationError
from app.services.vault import (
    VaultError,
    record_bank_deposit,
    record_manual_funding,
    transfer_full_balance,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("VISIT_RUNTIME_PG17_REQUIRED") != "1",
    reason="Dedicated disposable 0102 PostgreSQL workflow only.",
)


@pytest.mark.parametrize("role", ["admin", "member"])
def test_vault_workspace_server_actions(visit, role):
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    branch = appointment.branch_id
    with visit["sessions"].begin() as db:
        assert db.scalar(text("SELECT current_setting('server_version_num')")) == "170006"
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0102_package_branch_vault"
        if role == "admin":
            # Reproduce historical/incomplete-posting fixtures on the disposable DB.
            # Turn off only the auto-posting triggers during fixture insertion;
            # every real API operation below runs with all triggers enabled.
            now = datetime.now(UTC) + timedelta(seconds=1)
            db.execute(text("ALTER TABLE payment_transactions DISABLE TRIGGER vault_payment_insert"))
            db.execute(text("ALTER TABLE payment_allocations DISABLE TRIGGER vault_payment_allocation_insert"))
            for method, amount, created, reason in (
                ("cash", 1500, now, "incomplete_payment_allocations"),
                ("instapay", 700, now - timedelta(days=2), "main_channel_not_activated"),
                ("visa", 800, now, "main_channel_not_activated"),
            ):
                txn = PaymentTransaction(
                    workspace_id=wid, patient_id=appointment.patient_id,
                    transaction_type="payment", amount_minor=amount, currency="EGP",
                    payment_method=method, source="integration", created_at=created,
                    created_by_user_id=uid,
                )
                db.add(txn)
                db.flush()
                db.add(VaultPendingPayment(workspace_id=wid, payment_transaction_id=txn.id, reason=reason))
                if method == "cash":
                    db.add(PaymentAllocation(workspace_id=wid, transaction_id=txn.id,
                                             appointment_id=appointment.id, amount_minor=amount))
                db.flush()
            db.execute(text("ALTER TABLE payment_allocations ENABLE TRIGGER vault_payment_allocation_insert"))
            db.execute(text("ALTER TABLE payment_transactions ENABLE TRIGGER vault_payment_insert"))
    if role == "member":
        visit["member"].role = "member"
        visit["member"].section_access = {"clinic_operations": True, "administration": False}
    visit["app"].include_router(vault.router, prefix="/vault")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def forward(self):
            if not self.path.startswith("/vault/"):
                self.send_error(403)
                return
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            response = visit["client"].request(
                self.command, self.path, content=body, headers={"Content-Type": "application/json"},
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
            runner = Path(__file__).resolve().parents[2] / "frontend/tests/vault-workspace-runtime.mjs"
            result = subprocess.run(
                ["node", "--experimental-strip-types", str(runner),
                 f"http://127.0.0.1:{server.server_port}", str(branch), str(wid), str(uid), role],
                capture_output=True, text=True, timeout=90, check=False,
            )
            assert result.returncode == 0, result.stdout + result.stderr
            assert "VAULT_SERVER_ACTION_REAL_API_PASS" in result.stdout
        finally:
            server.shutdown()
            thread.join(timeout=5)

    with visit["sessions"]() as db:
        entries = list(db.scalars(select(VaultLedgerEntry).where(VaultLedgerEntry.workspace_id == wid)))
        transfer_rows = list(db.scalars(select(VaultTransfer).where(VaultTransfer.workspace_id == wid)))
        accounts = {a.id: a.kind for a in db.scalars(select(VaultAccount).where(VaultAccount.workspace_id == wid))}
        assert len(entries) == (10 if role == "admin" else 4)
        assert len(transfer_rows) == (2 if role == "admin" else 1)
        assert sorted(e.amount_minor for e in entries if e.kind == "expense") == [-1200]
        assert sorted(e.amount_minor for e in entries if e.kind == "manual_funding") == (
            [2500, 3000, 10000] if role == "admin" else [10000]
        )
        for transfer in transfer_rows:
            sides = [e for e in entries if e.transfer_id == transfer.id]
            assert len(sides) == 2 and sum(e.amount_minor for e in sides) == 0
        assert sum(e.amount_minor for e in entries if accounts[e.account_id] == "reception") == (
            1500 if role == "admin" else 0
        )
        payment_entries = [e for e in entries if e.payment_transaction_id is not None]
        assert sorted(e.amount_minor for e in payment_entries) == ([800, 1500] if role == "admin" else [])
        assert len({e.payment_transaction_id for e in payment_entries}) == len(payment_entries)
        expenses = list(db.scalars(select(Expense).where(Expense.workspace_id == wid)))
        assert len(expenses) == 1
        events = list(db.scalars(select(ActivityEvent).where(ActivityEvent.workspace_id == wid)))
        event_counts = Counter(event.action for event in events)
        assert event_counts["vault.manual_funding"] == (3 if role == "admin" else 1)
        assert event_counts["vault.cash_transferred"] == 1
        assert event_counts["vault.cash_deposited_to_bank"] == (1 if role == "admin" else 0)
        assert event_counts["vault.pending_payment_resolved"] == (1 if role == "admin" else 0)
        assert event_counts["vault.electronic_preactivation_review"] == (1 if role == "admin" else 0)
        assert event_counts["vault.pending_electronic_posted"] == (1 if role == "admin" else 0)


def test_vault_transfer_atomic_idempotency_and_concurrent_devices(visit):
    wid, uid = visit["workspace"].id, visit["user"].id
    branch = visit["appointment"].branch_id
    sessions = visit["sessions"]

    def fund(amount, key):
        with sessions.begin() as db:
            return record_manual_funding(
                db, workspace_id=wid, kind="reception", branch_id=branch,
                actor_user_id=uid, amount_minor=amount, note=None, idempotency_key=key,
            ).id

    def balance():
        with sessions() as db:
            account = db.scalar(select(VaultAccount).where(
                VaultAccount.workspace_id == wid, VaultAccount.kind == "reception",
                VaultAccount.branch_id == branch,
            ))
            return int(db.scalar(select(func.coalesce(func.sum(VaultLedgerEntry.amount_minor), 0)).where(
                VaultLedgerEntry.workspace_id == wid, VaultLedgerEntry.account_id == account.id,
            )) or 0)

    def transfer(key, expected, actor=uid, branch_id=branch):
        with sessions.begin() as db:
            return transfer_full_balance(
                db, workspace_id=wid, branch_id=branch_id, actor_user_id=actor,
                idempotency_key=key, expected_balance_minor=expected,
            ).id

    fund(1000, uuid4().hex)
    # A collection/funding change after the UI review must fail atomically.
    fund(50, uuid4().hex)
    with pytest.raises(VaultError, match="balance changed"):
        transfer("atomic-stale-" + uuid4().hex, 1000)
    assert balance() == 1050

    # A request whose DB transaction rolls back before commit leaves no
    # financial effects; the same persisted intent can then be submitted.
    before_transfer_key = "atomic-before-commit-" + uuid4().hex
    with pytest.raises(RuntimeError, match="simulated process exit"):
        with sessions.begin() as db:
            transfer_full_balance(
                db, workspace_id=wid, branch_id=branch, actor_user_id=uid,
                idempotency_key=before_transfer_key, expected_balance_minor=1050,
            )
            raise RuntimeError("simulated process exit")
    assert balance() == 1050
    assert transfer(before_transfer_key, 1050)
    assert balance() == 0
    fund(1050, uuid4().hex)

    # Two devices replay the same intent concurrently. Both receive the same
    # committed transfer; the unique VaultTransfer and two ledger sides remain singular.
    same_key = "atomic-same-" + uuid4().hex
    barrier = Barrier(2)
    def same_request():
        barrier.wait(timeout=10)
        return transfer(same_key, 1050)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(same_request)
        second = pool.submit(same_request)
        transfer_ids = {first.result(timeout=30), second.result(timeout=30)}
    assert len(transfer_ids) == 1
    transfer_id = next(iter(transfer_ids))
    assert balance() == 0
    with sessions() as db:
        assert db.scalar(select(func.count(VaultTransfer.id)).where(
            VaultTransfer.workspace_id == wid, VaultTransfer.branch_id == branch,
        )) == 2

    # Simulate a committed transfer whose HTTP response was lost. Freshness
    # must not reject replay because the idempotency receipt is checked first.
    assert transfer(same_key, 1050) == transfer_id
    with pytest.raises(VaultError, match="different transfer details"):
        transfer(same_key, 1049)
    with pytest.raises(VaultError, match="different transfer details"):
        transfer(same_key, 1050, actor=uuid4())

    # The same key cannot be repurposed for a different branch or operation type.
    with sessions.begin() as db:
        other_branch = Branch(workspace_id=wid, name="Atomic other branch", code="atomic-" + uuid4().hex[:8])
        db.add(other_branch)
        db.flush()
        other_branch_id = other_branch.id
        assert db.scalar(select(VaultAccount.id).where(
            VaultAccount.workspace_id == wid, VaultAccount.kind == "reception",
            VaultAccount.branch_id == other_branch_id,
        )) is not None
    with pytest.raises(VaultError, match="different transfer details"):
        transfer(same_key, 200, branch_id=other_branch_id)
    with pytest.raises(VaultError, match="different transfer"):
        with sessions.begin() as db:
            record_bank_deposit(
                db, workspace_id=wid, actor_user_id=uid,
                amount_minor=1050, idempotency_key=same_key,
            )

    # Distinct keys racing against the same reviewed full balance: only one
    # may win. The second sees the post-transfer balance under the same locks.
    fund(500, uuid4().hex)
    race = Barrier(2)
    def distinct_request(key):
        race.wait(timeout=10)
        try:
            return ("committed", transfer(key, 500))
        except VaultError as exc:
            return ("rejected", str(exc))
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [
            pool.submit(distinct_request, "atomic-device-" + uuid4().hex),
            pool.submit(distinct_request, "atomic-device-" + uuid4().hex),
        ]
        results = [future.result(timeout=30) for future in outcomes]
    assert sorted(status for status, _ in results) == ["committed", "rejected"]
    with sessions() as db:
        rows = list(db.scalars(select(VaultTransfer).where(
            VaultTransfer.workspace_id == wid, VaultTransfer.branch_id == branch,
        )))
        assert len(rows) == 3
        assert sorted(row.amount_minor for row in rows) == [500, 1050, 1050]
        sides = list(db.scalars(select(VaultLedgerEntry).where(
            VaultLedgerEntry.workspace_id == wid,
            VaultLedgerEntry.transfer_id.is_not(None),
        )))
        assert len(sides) == 6
        assert sum(row.amount_minor for row in sides) == 0
        assert len({row.transfer_id for row in sides}) == 3


def test_vault_transfer_serializes_with_real_cash_collection_trigger(visit):
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    branch = appointment.branch_id
    sessions = visit["sessions"]
    with sessions.begin() as db:
        record_manual_funding(
            db, workspace_id=wid, kind="reception", branch_id=branch,
            actor_user_id=uid, amount_minor=1000, note=None,
            idempotency_key="race-seed-" + uuid4().hex,
        )

    barrier = Barrier(2)
    def transfer_worker():
        barrier.wait(timeout=10)
        try:
            with sessions.begin() as db:
                row = transfer_full_balance(
                    db, workspace_id=wid, branch_id=branch, actor_user_id=uid,
                    idempotency_key="race-transfer-" + uuid4().hex,
                    expected_balance_minor=1000,
                )
                return ("committed", row.id, row.amount_minor)
        except VaultError as exc:
            return ("stale", str(exc), 0)

    def collection_worker():
        barrier.wait(timeout=10)
        transaction_id = None
        with sessions.begin() as db:
            transaction = PaymentTransaction(
                workspace_id=wid, appointment_id=appointment.id,
                patient_id=appointment.patient_id, created_by_user_id=uid,
                transaction_type="payment", amount_minor=500, currency="EGP",
                payment_method="cash", source="staff",
                idempotency_key="race-payment-" + uuid4().hex,
            )
            db.add(transaction)
            db.flush()
            transaction_id = transaction.id
            db.add(PaymentAllocation(
                workspace_id=wid, transaction_id=transaction.id,
                appointment_id=appointment.id, amount_minor=500,
            ))
            db.flush()  # real 0099 allocation trigger calls vault_try_post_payment
        return transaction_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        transfer_future = pool.submit(transfer_worker)
        collection_future = pool.submit(collection_worker)
        outcome = transfer_future.result(timeout=30)
        payment_id = collection_future.result(timeout=30)
    assert payment_id is not None
    with sessions() as db:
        account = db.scalar(select(VaultAccount).where(
            VaultAccount.workspace_id == wid, VaultAccount.kind == "reception",
            VaultAccount.branch_id == branch,
        ))
        treasury = db.scalar(select(VaultAccount).where(
            VaultAccount.workspace_id == wid, VaultAccount.kind == "main_cash",
        ))
        reception_balance = int(db.scalar(select(func.coalesce(func.sum(VaultLedgerEntry.amount_minor), 0)).where(
            VaultLedgerEntry.workspace_id == wid, VaultLedgerEntry.account_id == account.id,
        )) or 0)
        treasury_balance = int(db.scalar(select(func.coalesce(func.sum(VaultLedgerEntry.amount_minor), 0)).where(
            VaultLedgerEntry.workspace_id == wid, VaultLedgerEntry.account_id == treasury.id,
        )) or 0)
        payment_rows = list(db.scalars(select(VaultLedgerEntry).where(
            VaultLedgerEntry.workspace_id == wid,
            VaultLedgerEntry.payment_transaction_id == payment_id,
        )))
        transfers = list(db.scalars(select(VaultTransfer).where(
            VaultTransfer.workspace_id == wid, VaultTransfer.branch_id == branch,
        )))
        assert len(payment_rows) == 1 and payment_rows[0].amount_minor == 500
        assert len(transfers) == (1 if outcome[0] == "committed" else 0)
        if outcome[0] == "committed":
            assert outcome[2] == 1000
            assert reception_balance == 500 and treasury_balance == 1000
        else:
            assert "balance changed" in outcome[1].lower()
            assert reception_balance == 1500 and treasury_balance == 0
        transfer_entries = list(db.scalars(select(VaultLedgerEntry).where(
            VaultLedgerEntry.workspace_id == wid,
            VaultLedgerEntry.transfer_id.is_not(None),
        )))
        assert len(transfer_entries) == (2 if transfers else 0)
        assert sum(row.amount_minor for row in transfer_entries) == 0


def test_package_cash_payments_post_to_the_actual_receiving_branch_and_preserve_balance(
    visit, monkeypatch
):
    monkeypatch.setattr(package_service, "require_tia_workspace_domain_write", lambda *a, **k: None)
    monkeypatch.setattr(package_service, "record_activity_event", lambda *a, **k: None)
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    sale_branch_id = appointment.branch_id
    sessions = visit["sessions"]

    with sessions.begin() as db:
        other_branch = Branch(
            workspace_id=wid,
            name="Package collection branch",
            code="pkg-" + uuid4().hex[:8],
            is_active=True,
        )
        db.add(other_branch)
        db.flush()
        collection_branch_id = other_branch.id
        collection_account = db.scalar(
            select(VaultAccount).where(
                VaultAccount.workspace_id == wid,
                VaultAccount.kind == "reception",
                VaultAccount.branch_id == collection_branch_id,
                VaultAccount.currency == "EGP",
            )
        )
        assert collection_account is not None, "new active branch must activate its reception vault"

        package = package_service.create_patient_package(
            db,
            workspace_id=wid,
            patient_id=appointment.patient_id,
            service_id=appointment.service_id,
            branch_id=sale_branch_id,
            payment_branch_id=collection_branch_id,
            name="Vault branch attribution · 3 sessions",
            sessions_purchased=3,
            sale_price_minor=400_000,
            amount_paid_minor=100_000,
            payment_method="cash",
            created_by_user_id=uid,
            idempotency_key="pkg-vault-sale-" + uuid4().hex,
        )
        package_id = package.id
        initial_payment_id = package.purchase_transaction_id

        payment = package_service.record_package_payment(
            db,
            workspace_id=wid,
            package_id=package_id,
            amount_minor=100_000,
            payment_method="cash",
            branch_id=sale_branch_id,
            created_by_user_id=uid,
            idempotency_key="pkg-vault-partial-" + uuid4().hex,
        )
        payment_id = payment.id
        replay = package_service.record_package_payment(
            db,
            workspace_id=wid,
            package_id=package_id,
            amount_minor=100_000,
            payment_method="cash",
            branch_id=sale_branch_id,
            created_by_user_id=uid,
            idempotency_key=payment.idempotency_key,
        )
        assert replay.id == payment_id
        with pytest.raises(PackageOperationError, match="different package payment"):
            package_service.record_package_payment(
                db,
                workspace_id=wid,
                package_id=package_id,
                amount_minor=100_000,
                payment_method="cash",
                branch_id=collection_branch_id,
                created_by_user_id=uid,
                idempotency_key=payment.idempotency_key,
            )

    with sessions() as db:
        package = db.get(PatientPackage, package_id)
        assert package is not None and package.branch_id == sale_branch_id
        transactions = list(
            db.scalars(
                select(PaymentTransaction).where(
                    PaymentTransaction.workspace_id == wid,
                    PaymentTransaction.patient_package_id == package_id,
                    PaymentTransaction.transaction_type == "payment",
                )
            )
        )
        by_id = {row.id: row for row in transactions}
        assert set(by_id) == {initial_payment_id, payment_id}
        assert by_id[initial_payment_id].branch_id == collection_branch_id
        assert by_id[payment_id].branch_id == sale_branch_id
        assert by_id[initial_payment_id].appointment_id is None
        assert by_id[payment_id].appointment_id is None
        assert db.scalar(
            select(func.count()).select_from(PaymentAllocation).where(
                PaymentAllocation.workspace_id == wid,
                PaymentAllocation.transaction_id.in_([initial_payment_id, payment_id]),
            )
        ) == 0

        entries = list(
            db.scalars(
                select(VaultLedgerEntry).where(
                    VaultLedgerEntry.workspace_id == wid,
                    VaultLedgerEntry.payment_transaction_id.in_([initial_payment_id, payment_id]),
                )
            )
        )
        assert len(entries) == 2
        account_by_id = {
            account.id: account
            for account in db.scalars(
                select(VaultAccount).where(VaultAccount.workspace_id == wid)
            )
        }
        entry_by_payment = {entry.payment_transaction_id: entry for entry in entries}
        assert account_by_id[entry_by_payment[initial_payment_id].account_id].branch_id == collection_branch_id
        assert account_by_id[entry_by_payment[payment_id].account_id].branch_id == sale_branch_id
        assert all(entry.kind == "payment" and entry.amount_minor == 100_000 for entry in entries)
        assert db.scalar(
            select(func.count()).select_from(VaultPendingPayment).where(
                VaultPendingPayment.workspace_id == wid,
                VaultPendingPayment.payment_transaction_id.in_([initial_payment_id, payment_id]),
            )
        ) == 0

        package_read = package_service.package_read(db, package, include_financials=True)
        assert package_read.amount_paid_minor == 200_000
        assert package_read.balance_due_minor == 200_000
        assert package_read.pending_vault_payment_count == 0
        assert package_read.latest_payment_vault_status == "posted"
        assert package_read.latest_payment_branch_id == sale_branch_id

    with pytest.raises(DBAPIError, match="PATIENT_PACKAGE_SALE_BRANCH_IMMUTABLE"):
        with sessions.begin() as db:
            package = db.get(PatientPackage, package_id)
            assert package is not None
            package.branch_id = collection_branch_id
            db.flush()

    with pytest.raises(DBAPIError, match="PAYMENT_TRANSACTION_BRANCH_IMMUTABLE"):
        with sessions.begin() as db:
            payment = db.get(PaymentTransaction, payment_id)
            assert payment is not None
            payment.branch_id = collection_branch_id
            db.flush()


def test_package_cash_payment_without_receiving_branch_fails_closed(visit, monkeypatch):
    monkeypatch.setattr(package_service, "require_tia_workspace_domain_write", lambda *a, **k: None)
    monkeypatch.setattr(package_service, "record_activity_event", lambda *a, **k: None)
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    sessions = visit["sessions"]

    with sessions.begin() as db:
        package = package_service.create_patient_package(
            db,
            workspace_id=wid,
            patient_id=appointment.patient_id,
            service_id=appointment.service_id,
            name="Unassigned branch package",
            sessions_purchased=2,
            sale_price_minor=200_000,
            amount_paid_minor=0,
            payment_method="unknown",
            created_by_user_id=uid,
        )
        package_id = package.id
        with pytest.raises(PackageOperationError, match="physically receives"):
            package_service.record_package_payment(
                db,
                workspace_id=wid,
                package_id=package_id,
                amount_minor=25_000,
                payment_method="cash",
                created_by_user_id=uid,
            )

        # Exercise the database trigger's fail-closed path as a defence-in-depth
        # check against a writer that bypasses the package service validation.
        transaction = PaymentTransaction(
            workspace_id=wid,
            patient_id=appointment.patient_id,
            patient_package_id=package_id,
            transaction_type="payment",
            amount_minor=25_000,
            currency="EGP",
            payment_method="cash",
            source="staff",
            created_by_user_id=uid,
            idempotency_key="pkg-no-branch-" + uuid4().hex,
            created_at=datetime.now(UTC),
        )
        db.add(transaction)
        db.flush()
        transaction_id = transaction.id

    with sessions() as db:
        pending = db.scalar(
            select(VaultPendingPayment).where(
                VaultPendingPayment.workspace_id == wid,
                VaultPendingPayment.payment_transaction_id == transaction_id,
            )
        )
        assert pending is not None
        assert pending.reason == "package_payment_branch_unassigned"
        assert db.scalar(
            select(func.count()).select_from(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == wid,
                VaultLedgerEntry.payment_transaction_id == transaction_id,
            )
        ) == 0
        package = db.get(PatientPackage, package_id)
        assert package is not None
        package_read = package_service.package_read(db, package, include_financials=True)
        assert package_read.pending_vault_payment_count == 1
        assert package_read.latest_payment_vault_status == "pending"
        assert package_read.latest_payment_vault_pending_reason == "package_payment_branch_unassigned"


@pytest.mark.parametrize(
    ("payment_method", "expected_account_kind"),
    [("visa", "main_visa"), ("instapay", "main_instapay")],
)
def test_package_electronic_payments_use_main_treasury_accounts(
    visit, monkeypatch, payment_method, expected_account_kind
):
    monkeypatch.setattr(package_service, "require_tia_workspace_domain_write", lambda *a, **k: None)
    monkeypatch.setattr(package_service, "record_activity_event", lambda *a, **k: None)
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    branch_id = appointment.branch_id
    sessions = visit["sessions"]

    with sessions.begin() as db:
        package = package_service.create_patient_package(
            db,
            workspace_id=wid,
            patient_id=appointment.patient_id,
            service_id=appointment.service_id,
            branch_id=branch_id,
            name=f"Electronic package · {payment_method}",
            sessions_purchased=2,
            sale_price_minor=200_000,
            amount_paid_minor=0,
            payment_method="unknown",
            created_by_user_id=uid,
        )
        payment_key = "pkg-electronic-" + uuid4().hex
        payment = package_service.record_package_payment(
            db,
            workspace_id=wid,
            package_id=package.id,
            amount_minor=50_000,
            payment_method=payment_method,
            branch_id=branch_id,
            created_by_user_id=uid,
            idempotency_key=payment_key,
        )
        payment_id = payment.id
        package_id = package.id
        assert payment.branch_id is None
        replay = package_service.record_package_payment(
            db,
            workspace_id=wid,
            package_id=package.id,
            amount_minor=50_000,
            payment_method=payment_method,
            branch_id=branch_id,
            created_by_user_id=uid,
            idempotency_key=payment_key,
        )
        assert replay.id == payment_id
        cancellation_key = "pkg-electronic-cancel-" + uuid4().hex
        (
            _cancelled_package,
            _collected_minor,
            _consumed_value_minor,
            _settlement_target_minor,
            _previously_refunded_minor,
            collected_now_minor,
            refundable_minor,
            created_refunds,
        ) = package_service.cancel_patient_package_with_refund(
            db,
            workspace_id=wid,
            package_id=package.id,
            reason="Electronic package refund test",
            created_by_user_id=uid,
            settlement_target_minor=0,
            payment_method=payment_method,
            branch_id=branch_id,
            idempotency_key=cancellation_key,
        )
        assert collected_now_minor == 0
        assert refundable_minor == 50_000
        assert len(created_refunds) == 1
        refund_payment_id = created_refunds[0].id

    with sessions() as db:
        entry = db.scalar(
            select(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == wid,
                VaultLedgerEntry.payment_transaction_id == payment_id,
            )
        )
        assert entry is not None and entry.amount_minor == 50_000
        account = db.get(VaultAccount, entry.account_id)
        assert account is not None and account.kind == expected_account_kind
        assert db.scalar(
            select(func.count()).select_from(VaultPendingPayment).where(
                VaultPendingPayment.workspace_id == wid,
                VaultPendingPayment.payment_transaction_id == payment_id,
            )
        ) == 0
        package = db.get(PatientPackage, package_id)
        assert package is not None
        package_read = package_service.package_read(db, package, include_financials=True)
        assert package_read.latest_payment_vault_status == "posted"
        assert package_read.latest_payment_method == payment_method
        assert package_read.latest_payment_branch_id is None
        assert package_read.pending_vault_payment_count == 0

        refund_entry = db.scalar(
            select(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == wid,
                VaultLedgerEntry.payment_transaction_id == refund_payment_id,
            )
        )
        refund_transaction = db.get(PaymentTransaction, refund_payment_id)
        assert refund_transaction is not None and refund_transaction.branch_id is None
        assert refund_entry is not None and refund_entry.kind == "refund"
        assert refund_entry.amount_minor == -50_000
        assert refund_entry.account_id == entry.account_id


def test_package_cancellation_cash_settlement_posts_to_selected_reception_branch(
    visit, monkeypatch
):
    monkeypatch.setattr(package_service, "require_tia_workspace_domain_write", lambda *a, **k: None)
    monkeypatch.setattr(package_service, "record_activity_event", lambda *a, **k: None)
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    sale_branch_id = appointment.branch_id
    sessions = visit["sessions"]

    with sessions.begin() as db:
        package = package_service.create_patient_package(
            db,
            workspace_id=wid,
            patient_id=appointment.patient_id,
            service_id=appointment.service_id,
            branch_id=sale_branch_id,
            payment_branch_id=sale_branch_id,
            name="Cancellation settlement branch test",
            sessions_purchased=3,
            sale_price_minor=400_000,
            amount_paid_minor=100_000,
            payment_method="cash",
            standalone_session_price_minor_at_purchase=250_000,
            created_by_user_id=uid,
            idempotency_key="pkg-cancel-sale-" + uuid4().hex,
        )
        package_id = package.id
        initial_payment_id = package.purchase_transaction_id

        collection_branch = Branch(
            workspace_id=wid,
            name="Cancellation collection branch",
            code="cancel-" + uuid4().hex[:8],
            is_active=True,
        )
        db.add(collection_branch)
        db.flush()
        collection_branch_id = collection_branch.id
        assert db.scalar(
            select(VaultAccount.id).where(
                VaultAccount.workspace_id == wid,
                VaultAccount.kind == "reception",
                VaultAccount.branch_id == collection_branch_id,
                VaultAccount.currency == "EGP",
            )
        ) is not None

        appointment_row = db.get(type(appointment), appointment.id)
        assert appointment_row is not None
        appointment_row.patient_package_id = package_id
        appointment_row.billing_context = "package_prepaid"
        appointment_row.status = "completed"
        usage = db.scalar(select(PackageUsage).where(
            PackageUsage.workspace_id == wid,
            PackageUsage.appointment_id == appointment.id,
            PackageUsage.appointment_additional_service_id.is_(None),
        ))
        assert usage is not None, "visit fixture must provide its primary package usage"
        usage.patient_package_id = package_id
        usage.sessions_used = 1
        usage.status = "consumed"
        usage.used_at = datetime.now(UTC)
        db.flush()

        settlement_key = "pkg-cancel-settlement-" + uuid4().hex
        settlement_payment_key = f"package-settlement:{settlement_key}"[:128]
        (
            _cancelled_package,
            _collected_minor,
            _consumed_value_minor,
            _settlement_target_minor,
            _previously_refunded_minor,
            collected_now_minor,
            _refundable_minor,
            _created_refunds,
        ) = package_service.cancel_patient_package_with_refund(
            db,
            workspace_id=wid,
            package_id=package_id,
            reason="PostgreSQL package cash settlement test",
            created_by_user_id=uid,
            settlement_target_minor=250_000,
            payment_method="cash",
            branch_id=collection_branch_id,
            idempotency_key=settlement_key,
        )
        assert collected_now_minor == 150_000
        settlement_payment = db.scalar(
            select(PaymentTransaction).where(
                PaymentTransaction.workspace_id == wid,
                PaymentTransaction.idempotency_key == settlement_payment_key,
            )
        )
        assert settlement_payment is not None
        settlement_payment_id = settlement_payment.id

    with sessions() as db:
        entries = list(
            db.scalars(
                select(VaultLedgerEntry).where(
                    VaultLedgerEntry.workspace_id == wid,
                    VaultLedgerEntry.payment_transaction_id.in_(
                        [initial_payment_id, settlement_payment_id]
                    ),
                )
            )
        )
        assert len(entries) == 2
        accounts = {
            account.id: account
            for account in db.scalars(
                select(VaultAccount).where(VaultAccount.workspace_id == wid)
            )
        }
        by_payment = {entry.payment_transaction_id: entry for entry in entries}
        assert accounts[by_payment[initial_payment_id].account_id].branch_id == sale_branch_id
        assert accounts[by_payment[settlement_payment_id].account_id].branch_id == collection_branch_id
        assert by_payment[initial_payment_id].amount_minor == 100_000
        assert by_payment[settlement_payment_id].amount_minor == 150_000
        assert db.scalar(
            select(func.count()).select_from(PaymentAllocation).where(
                PaymentAllocation.workspace_id == wid,
                PaymentAllocation.transaction_id.in_(
                    [initial_payment_id, settlement_payment_id]
                ),
            )
        ) == 0
        assert db.scalar(
            select(func.count()).select_from(VaultPendingPayment).where(
                VaultPendingPayment.workspace_id == wid,
                VaultPendingPayment.payment_transaction_id.in_(
                    [initial_payment_id, settlement_payment_id]
                ),
            )
        ) == 0
        package = db.get(PatientPackage, package_id)
        assert package is not None
        package_read = package_service.package_read(db, package, include_financials=True)
        assert package_read.pending_vault_payment_count == 0
        assert package_read.latest_payment_vault_status == "posted"
        assert package_read.latest_payment_branch_id == collection_branch_id


def test_package_cash_refund_returns_to_the_original_receiving_vault_without_appointment_allocation(
    visit, monkeypatch
):
    monkeypatch.setattr(package_service, "require_tia_workspace_domain_write", lambda *a, **k: None)
    monkeypatch.setattr(package_service, "record_activity_event", lambda *a, **k: None)
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    sale_branch_id = appointment.branch_id
    sessions = visit["sessions"]

    with sessions.begin() as db:
        collection_branch = Branch(
            workspace_id=wid,
            name="Package refund receiving branch",
            code="refund-" + uuid4().hex[:8],
            is_active=True,
        )
        db.add(collection_branch)
        db.flush()
        payment_branch_id = collection_branch.id

        package = package_service.create_patient_package(
            db,
            workspace_id=wid,
            patient_id=appointment.patient_id,
            service_id=appointment.service_id,
            branch_id=sale_branch_id,
            payment_branch_id=payment_branch_id,
            name="Package cash refund branch test",
            sessions_purchased=3,
            sale_price_minor=400_000,
            amount_paid_minor=300_000,
            payment_method="cash",
            standalone_session_price_minor_at_purchase=250_000,
            created_by_user_id=uid,
            idempotency_key="pkg-refund-sale-" + uuid4().hex,
        )
        package_id = package.id
        initial_payment_id = package.purchase_transaction_id

        appointment_row = db.get(type(appointment), appointment.id)
        assert appointment_row is not None
        appointment_row.patient_package_id = package_id
        appointment_row.billing_context = "package_prepaid"
        appointment_row.status = "completed"
        usage = db.scalar(select(PackageUsage).where(
            PackageUsage.workspace_id == wid,
            PackageUsage.appointment_id == appointment.id,
            PackageUsage.appointment_additional_service_id.is_(None),
        ))
        assert usage is not None, "visit fixture must provide its primary package usage"
        usage.patient_package_id = package_id
        usage.sessions_used = 1
        usage.status = "consumed"
        usage.used_at = datetime.now(UTC)
        db.flush()

        cancellation_key = "pkg-refund-cancel-" + uuid4().hex
        (
            _cancelled_package,
            _collected_minor,
            _consumed_value_minor,
            _settlement_target_minor,
            _previously_refunded_minor,
            collected_now_minor,
            refundable_minor,
            created_refunds,
        ) = package_service.cancel_patient_package_with_refund(
            db,
            workspace_id=wid,
            package_id=package_id,
            reason="PostgreSQL package cash refund test",
            created_by_user_id=uid,
            settlement_target_minor=250_000,
            payment_method="cash",
            idempotency_key=cancellation_key,
        )
        assert collected_now_minor == 0
        assert refundable_minor == 50_000
        assert len(created_refunds) == 1
        refund_payment_id = created_refunds[0].id

    with sessions() as db:
        initial_entry = db.scalar(
            select(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == wid,
                VaultLedgerEntry.payment_transaction_id == initial_payment_id,
            )
        )
        refund_entry = db.scalar(
            select(VaultLedgerEntry).where(
                VaultLedgerEntry.workspace_id == wid,
                VaultLedgerEntry.payment_transaction_id == refund_payment_id,
            )
        )
        refund_transaction = db.get(PaymentTransaction, refund_payment_id)
        assert refund_transaction is not None
        assert refund_transaction.branch_id == payment_branch_id
        assert initial_entry is not None and initial_entry.amount_minor == 300_000
        assert refund_entry is not None and refund_entry.kind == "refund"
        assert refund_entry.amount_minor == -50_000
        assert refund_entry.account_id == initial_entry.account_id
        account = db.get(VaultAccount, initial_entry.account_id)
        assert account is not None and account.branch_id == payment_branch_id
        assert db.scalar(
            select(func.count()).select_from(PaymentAllocation).where(
                PaymentAllocation.workspace_id == wid,
                PaymentAllocation.transaction_id.in_([initial_payment_id, refund_payment_id]),
            )
        ) == 0
        assert db.scalar(
            select(func.count()).select_from(VaultPendingPayment).where(
                VaultPendingPayment.workspace_id == wid,
                VaultPendingPayment.payment_transaction_id.in_([initial_payment_id, refund_payment_id]),
            )
        ) == 0
