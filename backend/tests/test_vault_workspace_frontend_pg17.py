# ruff: noqa: F401, F811
"""Exercise actual Vault Server Actions on the isolated 0101 CI database."""
from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest
from sqlalchemy import select, text
from test_appointment_checkout_completion_pg17 import checkout_tables, visit
from test_existing_package_additional_service_pg17 import ctx, engine

from app.api.routes import vault
from app.models import PaymentAllocation, PaymentTransaction
from app.models.vault import VaultAccount, VaultLedgerEntry, VaultPendingPayment, VaultTransfer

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
