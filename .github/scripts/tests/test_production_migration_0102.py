"""Offline fail-closed tests; never use production credentials or connect."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

MODULE_FILE = Path(__file__).resolve().parents[1] / "production_migration_0102.py"
spec = importlib.util.spec_from_file_location("migration0102", MODULE_FILE)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

APPROVED_SHA = "a" * 40
MIGRATION_BLOB = b"approved migration 0102 test blob"
MIGRATION_HASH = hashlib.sha256(MIGRATION_BLOB).hexdigest()


class ProductionMigration0102Tests(unittest.TestCase):
    def _valid_git(self):
        return [
            APPROVED_SHA.encode("ascii"),
            f"{APPROVED_SHA} refs/heads/main\n".encode("ascii"),
            MIGRATION_BLOB,
        ]

    def _validate(self, **overrides):
        args = {
            "repo": Path("."),
            "github_ref": "refs/heads/main",
            "github_sha": APPROVED_SHA,
            "expected_main_sha": APPROVED_SHA,
            "expected_migration_sha256": MIGRATION_HASH,
            "expected_current_revision": migration.REVISION_BEFORE,
            "run_attempt": "1",
            "check_remote_main": True,
        }
        args.update(overrides)
        with (
            patch.object(migration, "APPROVED_MIGRATION_SHA256", MIGRATION_HASH),
            patch.object(migration, "_git", side_effect=self._valid_git()),
        ):
            return migration.validate_source(**args)

    def test_source_guard_accepts_exact_main_sha_revision_and_migration_blob(self):
        self.assertEqual(self._validate(), MIGRATION_HASH)

    def test_source_guard_rejects_non_main_dispatch(self):
        with self.assertRaisesRegex(migration.GateFailure, "DISPATCH_SOURCE_OR_RERUN_REJECTED"):
            self._validate(github_ref="refs/heads/feature")

    def test_source_guard_rejects_workflow_rerun(self):
        with self.assertRaisesRegex(migration.GateFailure, "DISPATCH_SOURCE_OR_RERUN_REJECTED"):
            self._validate(run_attempt="2")

    def test_source_guard_rejects_sha_mismatch(self):
        with self.assertRaisesRegex(migration.GateFailure, "UNAPPROVED_MAIN_SHA"):
            self._validate(expected_main_sha="b" * 40)

    def test_source_guard_rejects_wrong_previous_revision(self):
        with self.assertRaisesRegex(migration.GateFailure, "UNAPPROVED_STARTING_REVISION"):
            self._validate(expected_current_revision="0099_vault")

    def test_source_guard_rejects_wrong_migration_hash_input(self):
        with self.assertRaisesRegex(migration.GateFailure, "UNAPPROVED_MIGRATION_HASH"):
            self._validate(expected_migration_sha256="0" * 64)

    def test_source_guard_rejects_checkout_sha_mismatch(self):
        with (
            patch.object(migration, "APPROVED_MIGRATION_SHA256", MIGRATION_HASH),
            patch.object(
                migration, "_git",
                side_effect=[b"b" * 40],
            ),
            self.assertRaisesRegex(migration.GateFailure, "CHECKOUT_SHA_MISMATCH"),
        ):
            migration.validate_source(
                repo=Path("."),
                github_ref="refs/heads/main",
                github_sha=APPROVED_SHA,
                expected_main_sha=APPROVED_SHA,
                expected_migration_sha256=MIGRATION_HASH,
                expected_current_revision=migration.REVISION_BEFORE,
                run_attempt="1",
            )

    def test_source_guard_rejects_remote_main_moving(self):
        with (
            patch.object(migration, "APPROVED_MIGRATION_SHA256", MIGRATION_HASH),
            patch.object(
                migration, "_git",
                side_effect=[
                    APPROVED_SHA.encode("ascii"),
                    (("b" * 40) + " refs/heads/main\n").encode("ascii"),
                ],
            ),
            self.assertRaisesRegex(
                migration.GateFailure, "REMOTE_MAIN_MOVED_REQUIRES_NEW_APPROVAL"
            ),
        ):
            migration.validate_source(
                repo=Path("."),
                github_ref="refs/heads/main",
                github_sha=APPROVED_SHA,
                expected_main_sha=APPROVED_SHA,
                expected_migration_sha256=MIGRATION_HASH,
                expected_current_revision=migration.REVISION_BEFORE,
                run_attempt="1",
            )

    def test_production_url_accepts_only_the_pinned_supavisor_endpoint(self):
        url = (
            "postgresql+psycopg://postgres.ycuxjlkhnubztgqmhtom:dummy-password"
            "@aws-1-eu-west-3.pooler.supabase.com:5432/postgres"
            "?sslmode=verify-full"
        )
        migration.assert_production_url(url)

    def test_production_url_rejects_wrong_host_user_database_and_port(self):
        base = (
            "postgresql+psycopg://postgres.ycuxjlkhnubztgqmhtom:dummy-password"
            "@aws-1-eu-west-3.pooler.supabase.com:5432/postgres"
        )
        rejected = (
            base.replace("aws-1-eu-west-3.pooler.supabase.com", "wrong.pooler.supabase.com"),
            base.replace("postgres.ycuxjlkhnubztgqmhtom", "postgres.otherproject"),
            base.replace("/postgres", "/other_database"),
            base.replace(":5432/", ":6543/"),
            base + "?sslmode=disable",
            base + "?options=-csearch_path%3Dpublic",
        )
        for url in rejected:
            with (
                self.subTest(url=url.split("@")[-1]),
                self.assertRaisesRegex(
                    migration.GateFailure, "PRODUCTION_DATABASE_URL_IDENTITY_REJECTED"
                ),
            ):
                migration.assert_production_url(url)

    def test_main_never_prints_untrusted_exception_text(self):
        stderr = io.StringIO()
        with (
            patch.object(
                migration,
                "validate_source",
                side_effect=migration.GateFailure("password must-not-appear"),
            ),
            patch.dict("os.environ", {"GITHUB_WORKSPACE": "."}, clear=True),
            patch.object(sys, "argv", ["production_migration_0102.py", "source"]),
            redirect_stderr(stderr),
        ):
            self.assertEqual(migration.main(), 1)
        self.assertEqual(
            stderr.getvalue().strip(),
            "::error::0102_PRECONDITION_FAILED",
        )
        self.assertNotIn("must-not-appear", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
