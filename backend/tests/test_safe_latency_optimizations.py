from __future__ import annotations

from uuid import uuid4

from pydantic import BaseModel

from app.agents import clinic_grounding
from app.agents.structured_output import _cached_provider_schema
from app.services.booking import calculate_availability


class _TinySchema(BaseModel):
    value: str


def test_catalog_cache_is_signature_guarded_and_copy_safe() -> None:
    workspace_id = uuid4()
    signature = (1, "v1")
    catalog = {"services": [{"id": "service-1"}], "branches": [], "doctors": []}

    with clinic_grounding._catalog_cache_lock:
        clinic_grounding._catalog_cache.clear()

    clinic_grounding._catalog_cache_put(workspace_id, signature, catalog)
    first = clinic_grounding._catalog_cache_get(workspace_id, signature)
    assert first == catalog
    assert first is not catalog

    first["services"][0]["id"] = "mutated"
    second = clinic_grounding._catalog_cache_get(workspace_id, signature)
    assert second["services"][0]["id"] == "service-1"
    assert clinic_grounding._catalog_cache_get(workspace_id, (2, "v2")) is None


def test_availability_accepts_verified_preloaded_rows() -> None:
    names = calculate_availability.__code__.co_varnames
    assert "preloaded_branch" in names
    assert "preloaded_service" in names




def test_structured_schema_compilation_is_cached() -> None:
    _cached_provider_schema.cache_clear()
    first = _cached_provider_schema(_TinySchema)
    second = _cached_provider_schema(_TinySchema)
    assert first is second
    info = _cached_provider_schema.cache_info()
    assert info.misses == 1
    assert info.hits == 1
