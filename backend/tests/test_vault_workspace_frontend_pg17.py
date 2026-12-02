# ruff: noqa: F401, F811
"""Exercise actual Vault Server Actions on the isolated 0101 CI database."""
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
from test_appointment_checkout_completion_pg17 import checkout_tables, visit
from test_existing_package_additional_service_pg17 import ctx, engine

from app.api.routes import vault
from app.models import Branch, PaymentAllocation, PaymentTransaction
from app.models.activity_event import ActivityEvent
from app.models.expense import Expense
from app.models.vault import VaultAccount, VaultLedgerEntry, VaultPendingPayment, VaultTransfer
from app.services.vault import (
    VaultError,
    record_bank_deposit,
    record_manual_funding,
    transfer_full_balance,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("VISIT_RUNTIME_PG17_REQUIRED") != "1",
    reason="Dedicated disposable 0101 PostgreSQL workflow only.",
)


@pytest.mark.parametrize("role", ["admin", "member"])
def test_vault_workspace_server_actions(visit, role):
    wid, uid = visit["workspace"].id, visit["user"].id
    appointment = visit["appointment"]
    branch = appointment.branch_id
    with visit["sessions"].begin() as db:
        assert db.scalar(text("SELECT current_setting('server_version_num')")) == "170006"
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0101_vault_manual_funding"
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
