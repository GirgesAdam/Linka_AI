"""Fail-closed, exact-source Production runner for Alembic Migration 0102.

The source-only mode never connects to a database. The execute mode is only
reachable through the protected GitHub Production Environment. It pins the
Supabase Production pooler endpoint, verifies TLS and database identity,
serializes through the shared PostgreSQL advisory lock, applies exactly 0102
inside one transaction, and verifies schema/data invariants before COMMIT.
No credential, connection URL, SQL body, patient row, or financial row is logged.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REVISION_BEFORE = "0101_vault_manual_funding"
REVISION_AFTER = "0102_package_branch_vault"
MIGRATION_PATH = (
    "backend/alembic/versions/"
    "0102_package_branch_vault_package_payment_branch_attribution.py"
)
APPROVED_MIGRATION_SHA256 = (
    "f8ade7ecf5e8351860b9bd568f99b1b5fffc25f3060b2f48cc432e00ba352d31"
)
PROJECT_REF = "ycuxjlkhnubztgqmhtom"
APPROVED_HOST = "aws-1-eu-west-3.pooler.supabase.com"
EXPECTED_DB = "postgres"
EXPECTED_USER = "postgres." + PROJECT_REF
EXPECTED_CLUSTER_SYSTEM_ID = "7666052913346410626"
EXPECTED_DATABASE_OID = "5"

EXPECTED_NEW_INDEXES = {
    "ix_patient_packages_workspace_branch": "patient_packages",
    "ix_payment_transactions_workspace_branch_created": "payment_transactions",
}
EXPECTED_NEW_FOREIGN_KEYS = {
    "fk_patient_packages_branch": (
        "patient_packages",
        ("workspace_id", "branch_id"),
        "branches",
        ("workspace_id", "id"),
        "r",  # RESTRICT
    ),
    "fk_payment_transactions_branch": (
        "payment_transactions",
        ("workspace_id", "branch_id"),
        "branches",
        ("workspace_id", "id"),
        "r",  # RESTRICT
    ),
}
EXPECTED_NEW_TRIGGERS = {
    "patient_package_sale_branch_guard": (
        "patient_packages",
        "guard_patient_package_branch",
    ),
    "payment_transaction_branch_guard": (
        "payment_transactions",
        "guard_payment_transaction_branch",
    ),
}


class GateFailure(ValueError):
    """A source, identity, migration, or post-migration invariant failed."""


def _git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=20,
    )
    if result.returncode != 0:
        raise GateFailure("GIT_SOURCE_VERIFICATION_FAILED")
    return result.stdout


def validate_source(
    *,
    repo: Path,
    github_ref: str,
    github_sha: str,
    expected_main_sha: str,
    expected_migration_sha256: str,
    expected_current_revision: str,
    run_attempt: str,
    check_remote_main: bool = True,
) -> str:
    if github_ref != "refs/heads/main" or run_attempt != "1":
        raise GateFailure("DISPATCH_SOURCE_OR_RERUN_REJECTED")
    if re.fullmatch(r"[0-9a-f]{40}", github_sha) is None:
        raise GateFailure("INVALID_DISPATCH_SHA")
    if github_sha != expected_main_sha:
        raise GateFailure("UNAPPROVED_MAIN_SHA")
    if expected_current_revision != REVISION_BEFORE:
        raise GateFailure("UNAPPROVED_STARTING_REVISION")
    if expected_migration_sha256.lower() != APPROVED_MIGRATION_SHA256:
        raise GateFailure("UNAPPROVED_MIGRATION_HASH")

    actual_head = _git(repo, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    if actual_head != github_sha:
        raise GateFailure("CHECKOUT_SHA_MISMATCH")

    if check_remote_main:
        remote = _git(
            repo, "ls-remote", "--exit-code", "origin", "refs/heads/main"
        ).decode("ascii").split()
        if remote != [github_sha, "refs/heads/main"]:
            raise GateFailure("REMOTE_MAIN_MOVED_REQUIRES_NEW_APPROVAL")

    blob = _git(repo, "show", f"{github_sha}:{MIGRATION_PATH}")
    actual_hash = hashlib.sha256(blob).hexdigest()
    if actual_hash != APPROVED_MIGRATION_SHA256:
        raise GateFailure("MIGRATION_GIT_BLOB_HASH_MISMATCH")
    return actual_hash


def assert_production_url(raw: str) -> None:
    """Pin the approved Tia Production Supavisor session-pooler endpoint."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        url = make_url(raw)
        allowed = (
            url.drivername == "postgresql+psycopg"
            and url.host == APPROVED_HOST
            and url.port == 5432
            and url.username == EXPECTED_USER
            and url.database == EXPECTED_DB
            and bool(url.password)
        )
        query = dict(url.query)
        allowed = allowed and not (set(query) - {"sslmode"})
        allowed = allowed and query.get("sslmode", "verify-full") == "verify-full"
    except (ArgumentError, TypeError, ValueError):
        allowed = False
    if not allowed:
        raise GateFailure("PRODUCTION_DATABASE_URL_IDENTITY_REJECTED")


def _write_ca(pem: str, output_directory: Path) -> Path:
    if not (
        pem.startswith("-----BEGIN CERTIFICATE-----")
        and pem.rstrip().endswith("-----END CERTIFICATE-----")
        and len(pem) < 32768
    ):
        raise GateFailure("DATABASE_CA_CERTIFICATE_NOT_CONFIGURED")
    filename = output_directory / "supabase-0102-ca.pem"
    with filename.open("x", encoding="ascii") as handle:
        handle.write(pem)
    filename.chmod(0o600)
    return filename


def _single_version(connection) -> str:
    from sqlalchemy import text

    revisions = connection.execute(
        text("SELECT version_num FROM public.alembic_version")
    ).scalars().all()
    if len(revisions) != 1:
        raise GateFailure("ALEMBIC_REVISION_CARDINALITY_INVALID")
    return str(revisions[0])


def _count(connection, sql: str, **params) -> int:
    from sqlalchemy import text

    return int(connection.execute(text(sql), params).scalar_one())


def _table_counts(connection) -> dict[str, int]:
    return {
        name: _count(connection, f"SELECT count(*) FROM public.{name}")
        for name in (
            "patient_packages",
            "payment_transactions",
            "vault_ledger_entries",
            "vault_pending_payments",
        )
    }


def _backfill_counts(connection) -> dict[str, int]:
    return {
        "package_sale_branch": _count(
            connection,
            """
            SELECT count(*)
            FROM public.patient_packages pp
            JOIN public.appointments ap
              ON ap.workspace_id = pp.workspace_id
             AND ap.id = pp.origin_appointment_id
            WHERE ap.branch_id IS NOT NULL
            """,
        ),
        "package_cash_receiving_branch": _count(
            connection,
            """
            SELECT count(*)
            FROM public.payment_transactions p
            JOIN public.vault_ledger_entries entry
              ON entry.workspace_id = p.workspace_id
             AND entry.payment_transaction_id = p.id
            JOIN public.vault_accounts account
              ON account.workspace_id = entry.workspace_id
             AND account.id = entry.account_id
            WHERE p.patient_package_id IS NOT NULL
              AND p.payment_method = 'cash'
              AND entry.kind IN ('payment', 'refund')
              AND account.kind = 'reception'
              AND account.branch_id IS NOT NULL
            """,
        ),
    }


def _required_parent_constraints(connection) -> None:
    count = _count(
        connection,
        """
        SELECT count(*)
        FROM pg_constraint c
        WHERE c.conrelid = 'public.branches'::regclass
          AND c.contype IN ('p', 'u')
          AND c.convalidated
          AND ARRAY(
            SELECT a.attname::text
            FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord)
            JOIN pg_attribute a
              ON a.attrelid = c.conrelid AND a.attnum = k.attnum
            ORDER BY k.ord
          ) = ARRAY['workspace_id', 'id']::text[]
        """,
    )
    if count != 1:
        raise GateFailure("BRANCH_WORKSPACE_UNIQUE_CONSTRAINT_MISSING")


def validate_before_locked(connection) -> dict[str, object]:
    from sqlalchemy import text

    identity = connection.execute(
        text(
            """
            SELECT
              current_database(),
              session_user::text,
              current_user::text,
              current_setting('server_version_num')::integer,
              (SELECT oid::text FROM pg_database
               WHERE datname = current_database()),
              (SELECT system_identifier::text FROM pg_control_system())
            """
        )
    ).one()

    if (
        identity[0] != EXPECTED_DB
        or identity[1] != "postgres"
        or identity[2] != "postgres"
        or not (170006 <= int(identity[3]) < 180000)
        or str(identity[4]) != EXPECTED_DATABASE_OID
        or str(identity[5]) != EXPECTED_CLUSTER_SYSTEM_ID
    ):
        raise GateFailure("PRODUCTION_DATABASE_FINGERPRINT_MISMATCH")

    if _single_version(connection) != REVISION_BEFORE:
        raise GateFailure("STARTING_REVISION_MISMATCH")

    required_tables = (
        "patient_packages",
        "payment_transactions",
        "branches",
        "appointments",
        "vault_ledger_entries",
        "vault_accounts",
        "vault_pending_payments",
        "payment_allocations",
    )
    for table in required_tables:
        exists = connection.execute(
            text("SELECT to_regclass(:table)"),
            {"table": "public." + table},
        ).scalar_one()
        if exists is None:
            raise GateFailure("REQUIRED_PRODUCTION_TABLE_MISSING")

    for table in ("patient_packages", "payment_transactions"):
        exists = connection.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = :table
                  AND column_name = 'branch_id'
                """
            ),
            {"table": table},
        ).first()
        if exists is not None:
            raise GateFailure("BRANCH_ATTRIBUTION_COLUMN_ALREADY_PRESENT")

    for function in (
        "public.guard_patient_package_branch()",
        "public.guard_payment_transaction_branch()",
        "public.vault_try_post_package_payment(uuid)",
    ):
        exists = connection.execute(
            text("SELECT to_regprocedure(:identity)"),
            {"identity": function},
        ).scalar_one()
        if exists is not None:
            raise GateFailure("0102_TARGET_FUNCTION_ALREADY_PRESENT")

    trigger_count = _count(
        connection,
        """
        SELECT count(*)
        FROM pg_trigger
        WHERE tgname IN (
          'patient_package_sale_branch_guard',
          'payment_transaction_branch_guard'
        )
          AND NOT tgisinternal
        """,
    )
    if trigger_count != 0:
        raise GateFailure("0102_TARGET_TRIGGER_ALREADY_PRESENT")

    hook_count = _count(
        connection,
        """
        SELECT count(*)
        FROM pg_trigger t
        JOIN pg_class c ON c.oid = t.tgrelid
        JOIN pg_proc p ON p.oid = t.tgfoid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = 'payment_transactions'
          AND t.tgname = 'vault_payment_insert'
          AND p.proname = 'vault_payment_insert_hook'
          AND t.tgenabled = 'O'
          AND NOT t.tgisinternal
        """,
    )
    if hook_count != 1:
        raise GateFailure("EXISTING_VAULT_PAYMENT_INSERT_HOOK_MISSING")

    posting_function = connection.execute(
        text("SELECT to_regprocedure('public.vault_try_post_payment(uuid)')")
    ).scalar_one()
    if posting_function is None:
        raise GateFailure("EXISTING_VAULT_PAYMENT_POSTER_MISSING")

    roles = set(
        connection.execute(
            text(
                """
                SELECT rolname
                FROM pg_roles
                WHERE rolname IN (
                  'anon', 'authenticated', 'service_role', 'postgres'
                )
                """
            )
        ).scalars()
    )
    if not {"anon", "authenticated", "service_role", "postgres"}.issubset(roles):
        raise GateFailure("REQUIRED_SUPABASE_ROLES_MISSING")

    _required_parent_constraints(connection)

    return {
        "table_counts": _table_counts(connection),
        "backfill_counts": _backfill_counts(connection),
    }


def _actual_foreign_keys(connection) -> dict[str, tuple]:
    from sqlalchemy import text

    rows = connection.execute(
        text(
            """
            SELECT
              c.conname,
              child.relname,
              ARRAY(
                SELECT a.attname::text
                FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord)
                JOIN pg_attribute a
                  ON a.attrelid = c.conrelid AND a.attnum = k.attnum
                ORDER BY k.ord
              ),
              parent.relname,
              ARRAY(
                SELECT a.attname::text
                FROM unnest(c.confkey) WITH ORDINALITY AS k(attnum, ord)
                JOIN pg_attribute a
                  ON a.attrelid = c.confrelid AND a.attnum = k.attnum
                ORDER BY k.ord
              ),
              c.confdeltype::text,
              c.convalidated
            FROM pg_constraint c
            JOIN pg_class child ON child.oid = c.conrelid
            JOIN pg_class parent ON parent.oid = c.confrelid
            JOIN pg_namespace child_ns ON child_ns.oid = child.relnamespace
            JOIN pg_namespace parent_ns ON parent_ns.oid = parent.relnamespace
            WHERE child_ns.nspname = 'public'
              AND parent_ns.nspname = 'public'
              AND c.conname IN (
                'fk_patient_packages_branch',
                'fk_payment_transactions_branch'
              )
            """
        )
    ).all()
    return {
        name: (
            child,
            tuple(source_columns),
            parent,
            tuple(target_columns),
            delete_action,
            bool(validated),
        )
        for (
            name,
            child,
            source_columns,
            parent,
            target_columns,
            delete_action,
            validated,
        ) in rows
    }


def _function_rows(connection) -> dict[str, tuple]:
    from sqlalchemy import text

    rows = connection.execute(
        text(
            """
            SELECT
              p.proname,
              p.prosecdef,
              COALESCE(p.proconfig, ARRAY[]::text[]),
              EXISTS (
                SELECT 1
                FROM aclexplode(
                  COALESCE(p.proacl, acldefault('f', p.proowner))
                ) acl
                WHERE acl.grantee = 0
                  AND acl.privilege_type = 'EXECUTE'
              ) AS public_execute,
              has_function_privilege('anon', p.oid, 'EXECUTE'),
              has_function_privilege('authenticated', p.oid, 'EXECUTE')
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public'
              AND p.proname IN (
                'guard_patient_package_branch',
                'guard_payment_transaction_branch',
                'vault_try_post_package_payment',
                'vault_payment_insert_hook'
              )
            """
        )
    ).all()
    return {
        name: (
            bool(security_definer),
            tuple(config or ()),
            bool(public_execute),
            bool(anon_execute),
            bool(authenticated_execute),
        )
        for (
            name,
            security_definer,
            config,
            public_execute,
            anon_execute,
            authenticated_execute,
        ) in rows
    }


def validate_after_locked(
    connection,
    before: dict[str, object],
) -> dict[str, int]:
    from sqlalchemy import text

    if _single_version(connection) != REVISION_AFTER:
        raise GateFailure("POST_MIGRATION_REVISION_MISMATCH")

    columns = connection.execute(
        text(
            """
            SELECT table_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name IN ('patient_packages', 'payment_transactions')
              AND column_name = 'branch_id'
            """
        )
    ).all()
    actual_columns = {
        table: (data_type, is_nullable) for table, data_type, is_nullable in columns
    }
    if actual_columns != {
        "patient_packages": ("uuid", "YES"),
        "payment_transactions": ("uuid", "YES"),
    }:
        raise GateFailure("POST_MIGRATION_BRANCH_COLUMNS_INVALID")

    expected_fks = {
        name: (
            table,
            source_columns,
            parent,
            target_columns,
            delete_action,
            True,
        )
        for name, (
            table,
            source_columns,
            parent,
            target_columns,
            delete_action,
        ) in EXPECTED_NEW_FOREIGN_KEYS.items()
    }
    if _actual_foreign_keys(connection) != expected_fks:
        raise GateFailure("POST_MIGRATION_BRANCH_FOREIGN_KEYS_INVALID")

    indexes = connection.execute(
        text(
            """
            SELECT idx.relname, tbl.relname, i.indisvalid, i.indisready
            FROM pg_index i
            JOIN pg_class idx ON idx.oid = i.indexrelid
            JOIN pg_class tbl ON tbl.oid = i.indrelid
            JOIN pg_namespace n ON n.oid = tbl.relnamespace
            WHERE n.nspname = 'public'
              AND idx.relname IN (
                'ix_patient_packages_workspace_branch',
                'ix_payment_transactions_workspace_branch_created'
              )
            """
        )
    ).all()
    actual_indexes = {
        name: (table, bool(valid), bool(ready))
        for name, table, valid, ready in indexes
    }
    expected_indexes = {
        name: (table, True, True)
        for name, table in EXPECTED_NEW_INDEXES.items()
    }
    if actual_indexes != expected_indexes:
        raise GateFailure("POST_MIGRATION_BRANCH_INDEXES_INVALID")

    triggers = connection.execute(
        text(
            """
            SELECT t.tgname, c.relname, p.proname, t.tgenabled::text
            FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            JOIN pg_proc p ON p.oid = t.tgfoid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND t.tgname IN (
                'patient_package_sale_branch_guard',
                'payment_transaction_branch_guard'
              )
              AND NOT t.tgisinternal
            """
        )
    ).all()
    actual_triggers = {
        name: (table, function, enabled)
        for name, table, function, enabled in triggers
    }
    expected_triggers = {
        name: (table, function, "O")
        for name, (table, function) in EXPECTED_NEW_TRIGGERS.items()
    }
    if actual_triggers != expected_triggers:
        raise GateFailure("POST_MIGRATION_BRANCH_GUARD_TRIGGERS_INVALID")

    functions = _function_rows(connection)
    expected_functions = {
        "guard_patient_package_branch",
        "guard_payment_transaction_branch",
        "vault_try_post_package_payment",
        "vault_payment_insert_hook",
    }
    if set(functions) != expected_functions:
        raise GateFailure("POST_MIGRATION_FUNCTION_SET_INVALID")
    for values in functions.values():
        security_definer, config, public_execute, anon_execute, authenticated_execute = values
        if (
            security_definer
            or not any(item.startswith("search_path=public") for item in config)
            or public_execute
            or anon_execute
            or authenticated_execute
        ):
            raise GateFailure("POST_MIGRATION_FUNCTION_SECURITY_INVALID")

    service_role_bypass_rls = connection.execute(
        text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'service_role'")
    ).scalar_one()
    if not service_role_bypass_rls:
        raise GateFailure("POST_MIGRATION_SERVICE_ROLE_RLS_BYPASS_MISSING")

    service_role_privileges = (
        ("patient_packages", "SELECT"),
        ("branches", "SELECT"),
        ("payment_transactions", "SELECT"),
        ("payment_allocations", "SELECT"),
        ("vault_accounts", "SELECT"),
        ("vault_accounts", "UPDATE"),
        ("vault_ledger_entries", "SELECT"),
        ("vault_ledger_entries", "INSERT"),
        ("vault_pending_payments", "SELECT"),
        ("vault_pending_payments", "INSERT"),
        ("vault_pending_payments", "UPDATE"),
        ("vault_pending_payments", "DELETE"),
    )
    for table, privilege in service_role_privileges:
        allowed = connection.execute(
            text(
                "SELECT has_table_privilege("
                "'service_role', :relation, :privilege)"
            ),
            {
                "relation": "public." + table,
                "privilege": privilege,
            },
        ).scalar_one()
        if not allowed:
            raise GateFailure("POST_MIGRATION_SERVICE_ROLE_TABLE_ACCESS_MISSING")

    service_role_existing_poster = connection.execute(
        text(
            """
            SELECT has_function_privilege(
              'service_role',
              'public.vault_try_post_payment(uuid)',
              'EXECUTE'
            )
            """
        )
    ).scalar_one()
    if not service_role_existing_poster:
        raise GateFailure("POST_MIGRATION_SERVICE_ROLE_EXISTING_POSTER_GRANT_MISSING")

    helper_grant = connection.execute(
        text(
            """
            SELECT has_function_privilege(
              'service_role',
              'public.vault_try_post_package_payment(uuid)',
              'EXECUTE'
            )
            """
        )
    ).scalar_one()
    if not helper_grant:
        raise GateFailure("POST_MIGRATION_SERVICE_ROLE_HELPER_GRANT_MISSING")

    hook_body = connection.execute(
        text(
            """
            SELECT prosrc
            FROM pg_proc
            WHERE oid = 'public.vault_payment_insert_hook()'::regprocedure
            """
        )
    ).scalar_one()
    if (
        "vault_try_post_payment(NEW.id)" not in hook_body
        or "vault_try_post_package_payment(NEW.id)" not in hook_body
    ):
        raise GateFailure("POST_MIGRATION_VAULT_HOOK_BODY_INVALID")

    table_counts = _table_counts(connection)
    if table_counts != before["table_counts"]:
        raise GateFailure("UNEXPECTED_FINANCIAL_OR_PACKAGE_ROW_COUNT_CHANGE")

    backfill_before = before["backfill_counts"]
    sale_backfilled = _count(
        connection,
        """
        SELECT count(*)
        FROM public.patient_packages pp
        JOIN public.appointments ap
          ON ap.workspace_id = pp.workspace_id
         AND ap.id = pp.origin_appointment_id
        WHERE ap.branch_id IS NOT NULL
          AND pp.branch_id = ap.branch_id
        """,
    )
    sale_mismatches = _count(
        connection,
        """
        SELECT count(*)
        FROM public.patient_packages pp
        JOIN public.appointments ap
          ON ap.workspace_id = pp.workspace_id
         AND ap.id = pp.origin_appointment_id
        WHERE ap.branch_id IS NOT NULL
          AND pp.branch_id IS DISTINCT FROM ap.branch_id
        """,
    )
    cash_backfilled = _count(
        connection,
        """
        SELECT count(*)
        FROM public.payment_transactions p
        JOIN public.vault_ledger_entries entry
          ON entry.workspace_id = p.workspace_id
         AND entry.payment_transaction_id = p.id
        JOIN public.vault_accounts account
          ON account.workspace_id = entry.workspace_id
         AND account.id = entry.account_id
        WHERE p.patient_package_id IS NOT NULL
          AND p.payment_method = 'cash'
          AND entry.kind IN ('payment', 'refund')
          AND account.kind = 'reception'
          AND account.branch_id IS NOT NULL
          AND p.branch_id = account.branch_id
        """,
    )
    cash_mismatches = _count(
        connection,
        """
        SELECT count(*)
        FROM public.payment_transactions p
        JOIN public.vault_ledger_entries entry
          ON entry.workspace_id = p.workspace_id
         AND entry.payment_transaction_id = p.id
        JOIN public.vault_accounts account
          ON account.workspace_id = entry.workspace_id
         AND account.id = entry.account_id
        WHERE p.patient_package_id IS NOT NULL
          AND p.payment_method = 'cash'
          AND entry.kind IN ('payment', 'refund')
          AND account.kind = 'reception'
          AND account.branch_id IS NOT NULL
          AND p.branch_id IS DISTINCT FROM account.branch_id
        """,
    )
    if (
        sale_backfilled != backfill_before["package_sale_branch"]
        or cash_backfilled != backfill_before["package_cash_receiving_branch"]
        or sale_mismatches != 0
        or cash_mismatches != 0
    ):
        raise GateFailure("POST_MIGRATION_BRANCH_BACKFILL_INVALID")

    return {
        "package_sale_branch_rows": sale_backfilled,
        "package_cash_receiving_branch_rows": cash_backfilled,
        "package_rows": table_counts["patient_packages"],
        "package_payment_rows": table_counts["payment_transactions"],
    }


def execute_production(repo: Path, raw_url: str, ca_pem: str) -> dict[str, int]:
    """Run exactly the hash-attested upgrade with one lock and one transaction."""
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    backend = repo / "backend"
    sys.path.insert(0, str(backend))
    from app.database.migration_lock import migration_session_lock
    from app.database.migration_timeouts import (
        apply_transaction_local_timeouts,
        migration_timeout_guard,
    )

    assert_production_url(raw_url)
    with tempfile.TemporaryDirectory(prefix="linka-0102-ca-") as temp_dir:
        cert_path = _write_ca(ca_pem, Path(temp_dir))
        engine = create_engine(
            raw_url,
            poolclass=NullPool,
            connect_args={
                "sslmode": "verify-full",
                "sslrootcert": str(cert_path),
                "connect_timeout": 10,
                "application_name": "linka_migrate_0102",
            },
        )
        try:
            with (
                engine.connect() as connection,
                migration_session_lock(connection),
                migration_timeout_guard(connection),
            ):
                with connection.begin():
                    apply_transaction_local_timeouts(connection)
                    connection.exec_driver_sql(
                        "SET LOCAL search_path TO public, pg_catalog"
                    )
                    before = validate_before_locked(connection)

                    source = repo / MIGRATION_PATH
                    spec = importlib.util.spec_from_file_location(
                        "_approved_0102", source
                    )
                    if spec is None or spec.loader is None:
                        raise GateFailure("MIGRATION_IMPORT_FAILED")
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    if (
                        module.revision != REVISION_AFTER
                        or module.down_revision != REVISION_BEFORE
                    ):
                        raise GateFailure("MIGRATION_MODULE_REVISION_MISMATCH")

                    context = MigrationContext.configure(
                        connection,
                        opts={
                            "version_table_schema": "public",
                            "transactional_ddl": True,
                        },
                    )
                    with Operations.context(context):
                        module.upgrade()

                    result = connection.execute(
                        text(
                            """
                            UPDATE public.alembic_version
                            SET version_num = :new
                            WHERE version_num = :old
                            """
                        ),
                        {"new": REVISION_AFTER, "old": REVISION_BEFORE},
                    )
                    if result.rowcount != 1:
                        raise GateFailure("ALEMBIC_VERSION_UPDATE_RACE")

                    summary = validate_after_locked(connection, before)

                # The migration is committed; attest once more while the
                # same PostgreSQL session advisory lock is still held.
                with connection.begin():
                    if _single_version(connection) != REVISION_AFTER:
                        raise GateFailure("POST_COMMIT_REVISION_MISMATCH")
        finally:
            engine.dispose()

    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("source", "execute"))
    args = parser.parse_args()

    try:
        workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve()
        source_hash = validate_source(
            repo=workspace,
            github_ref=os.environ.get("GITHUB_REF", ""),
            github_sha=os.environ.get("GITHUB_SHA", ""),
            expected_main_sha=os.environ.get("EXPECTED_MAIN_SHA", ""),
            expected_migration_sha256=os.environ.get("EXPECTED_MIGRATION_SHA256", ""),
            expected_current_revision=os.environ.get("EXPECTED_CURRENT_REVISION", ""),
            run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT", ""),
        )
        if args.mode == "source":
            print("0102_SOURCE_GUARD_PASS")
            print("APPROVED_MAIN_SHA=" + os.environ["GITHUB_SHA"])
            print("APPROVED_MIGRATION_SHA256=" + source_hash)
            return 0

        if os.environ.get("ENVIRONMENT") != "production":
            raise GateFailure("PRODUCTION_ENVIRONMENT_GUARD_FAILED")

        raw_url = os.environ.get("PRODUCTION_MIGRATION_DATABASE_URL", "")
        ca_pem = os.environ.get("PRODUCTION_MIGRATION_DB_CA_CERT", "")
        assert_production_url(raw_url)
        summary = execute_production(workspace, raw_url, ca_pem)
        print("0102_PRODUCTION_MIGRATION_AND_ATTESTATION_PASS")
        for key, value in sorted(summary.items()):
            print(f"{key.upper()}={value}")
        return 0

    except GateFailure as exc:
        code = str(exc)
        if re.fullmatch(r"[A-Z0-9_]+", code) is None:
            code = "0102_PRECONDITION_FAILED"
        print("::error::" + code, file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 - sanitize unexpected driver errors; never log them.
        print("::error::0102_EXECUTION_FAILED_REVIEW_REQUIRED", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
