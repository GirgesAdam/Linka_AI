"""Allowlisted trace fields only. Never store model arguments, free text or exceptions."""

from app.models.agent_v3_run import Run as Run


def summarize(name, result):
    """Store only calculated values and counts, never arbitrary model or customer text."""
    data = result["data"] or {}
    if name == "find_availability":
        return dict(
            resolution=data.get("resolution", {}).get("status"),
            exact=data.get("exact_slot_available"),
            windows=len(data.get("dynamic_windows", [])),
            choices=len(data.get("device_options", [])),
        )
    if name == "quote_services":
        return dict(prices_minor=[q["price_minor"] for q in data.get("quotes", [])])
    if name == "handoff_to_reception":
        return dict(status=data.get("status"))
    return {key: len(value) for key, value in data.items() if isinstance(value, list)}
