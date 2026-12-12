from pathlib import Path


def test_clinic_knowledge_table_is_not_exposed_through_supabase_data_api() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0066_clinic_knowledge_entries.py"
    ).read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in migration
    assert "REVOKE ALL ON TABLE public.clinic_knowledge_entries FROM anon, authenticated" in migration
