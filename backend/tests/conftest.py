import os
from datetime import date

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://ci_user:ci_password@localhost:5432/ci_db",
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql+psycopg://ci_user:ci_password@localhost:5432/ci_db",
)
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_dummy")
os.environ.setdefault("SUPABASE_SECRET_KEY", "sb_secret_test_dummy")
# A key in the developer's own .env must never reach a test: a request with it is paid.
os.environ["OPENROUTER_API_KEY"] = ""
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DOCS_ENABLED", "false")
os.environ.setdefault("CORS_ORIGINS", "[]")


@pytest.fixture
def customer_dates_read_in_september_2026(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fix the day that a date without a given "today" is compared with.

    A reply leaves the year out of a date of this year. So a test that expects "5 October" for a day in 2026
    needs a clock in 2026, and the real one left it on 1 January 2027.
    """
    from app.agents.v2 import customer_datetime

    real = customer_datetime._customer_reference_date

    def fixed(*, reference_date, reference_datetime, timezone_name):
        if reference_date is None and reference_datetime is None:
            return date(2026, 9, 30)
        return real(
            reference_date=reference_date,
            reference_datetime=reference_datetime,
            timezone_name=timezone_name,
        )

    monkeypatch.setattr(customer_datetime, "_customer_reference_date", fixed)
