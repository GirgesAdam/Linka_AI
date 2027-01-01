"""Load and validate a pilot manifest: the 24-case matrix or the newer customer scenarios.

Pure data checks: no application import, database, model or network. A typo in a
fixture, action or expectation must fail here, never in the middle of a paid run.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MANIFEST_PATH = FIXTURES / "wp4_scope_reset_pilot_24.json"
SCENARIOS_PATH = FIXTURES / "customer_scenarios_v1.json"
SCENARIOS_2_PATH = FIXTURES / "customer_scenarios_v2.json"
SCENARIOS_3_PATH = FIXTURES / "customer_scenarios_v3.json"
LIVE_CUSTOMERS_PATH = FIXTURES / "live_customers_v1.json"
LIVE_CUSTOMERS_2_PATH = FIXTURES / "live_customers_v2.json"
LIVE_CUSTOMERS_3_PATH = FIXTURES / "live_customers_v3.json"
LIVE_CUSTOMERS_4_PATH = FIXTURES / "live_customers_v4.json"
LIVE_CUSTOMERS_5_PATH = FIXTURES / "live_customers_v5.json"
LIVE_CUSTOMERS_6_PATH = FIXTURES / "live_customers_v6.json"
LIVE_CUSTOMERS_7_PATH = FIXTURES / "live_customers_v7.json"
LIVE_CUSTOMERS_8_PATH = FIXTURES / "live_customers_v8.json"
LIVE_CUSTOMERS_9_PATH = FIXTURES / "live_customers_v9.json"
LIVE_CUSTOMERS_10_PATH = FIXTURES / "live_customers_v10.json"
LIVE_CUSTOMERS_11_PATH = FIXTURES / "live_customers_v11.json"
LIVE_CUSTOMERS_12_PATH = FIXTURES / "live_customers_v12.json"
CONTRACTS_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "agent-v3" / "V3_TOOL_CONTRACTS.json"
)
# The status names the same decision as live_api_authorized. Changing one of them
# alone is refused, so a stray edit can neither open nor half-close a live run.
MANIFEST_STATUS = {
    False: "offline_replay_ready_live_not_authorized",
    True: "live_pilot_authorized_owner_dispatches_each_run",
}
# TEXT-02: only the trusted confirmation button executes a proposal. The model
# never may, so a case can never require or allow this call from the model.
EXECUTE = "execute_proposal"
VOICE_POLICIES = ("skip", "typed_transcript")

DELTAS = (
    "appointment_delta",
    "service_item_delta",
    "appointment_confirmation_delta",
    "support_task_delta",
    "marketing_consent_delta",
    "handoff_delta",
    "package_usage_delta",
    "pulse_usage_delta",
    "package_purchase_delta",
    "payment_delta",
    "refund_delta",
    "settlement_delta",
    "outbound_send_delta",
)
# BL-A02: reception owns every one of these. The Agent never changes them.
RECEPTION_OWNED_DELTAS = DELTAS[6:12]

CASE_KEYS = {
    "case_id",
    "category",
    "language",
    "modality",
    "initial_message",
    "fixture",
    "actions",
    "required_tools",
    "required_any_tools",
    "forbidden_tools",
    "expected",
    "known_gap",
}
FIXTURE_KEYS = {
    "price_override",
    "package",
    "offer",
    "pulse_pack",
    "laser_services",
    "second_device",
    "own_appointments",
    "reminder",
    "clinic_text",
    "booking_weekday",
    "foreign_appointment",
    "open_request",
    "marketing_consent",
    "branch_opens_at",
    "customer_name",
}
EXPECTED_KEYS = {
    "behavior",
    "confirmation",
    "proposal",
    "no_proposal",
    "fresh_proposal_after_rejection",
    "quoted_price_minor",
    "quoted_covered",
    "hidden_prices_minor",
    "shown_facts",
    "handoff_category",
    "no_proposal_in_first_turn",
    "replaced_prices_minor",
    "tools_not_in_first_turn",
    "names_not_in_first_reply",
    "hidden_texts",
    "fresh_proposal_after_wait",
    "confirmed_services",
    "handoff_optional",
} | set(DELTAS)
PROPOSAL_KEYS = {"services", "doctor", "branch", "local_time", "coverage", "devices"}
# What the customer must read: a price, a plain count, a name or clock from the clinic's
# own data, the last day of the package, the date some days after the booking day, or the date
# and time of every appointment in the fixture.
SHOWN_FACTS = {
    "amount_minor": int,
    "count": int,
    "text": str,
    "package_last_day": bool,
    "days_after_booking_day": int,
    "own_appointments": bool,
}
WHEN = {
    "always",
    "if_proposal_displayed",
    "if_latest_turn_proposal_displayed",
    "if_latest_turn_no_proposal",
    "if_no_proposal_displayed",
    "if_no_handoff",
}
ACTIONS = {"send", "confirm", "mutate_price", "occupy_slot", "wait"}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# The key in `clinic_text` for a text that belongs to no service. Every other key is the slug of one.
GENERAL_TEXT = "general"
LANGUAGES = {"ar-EG": "ar", "arabizi": "ar", "en": "en"}


class ManifestError(ValueError):
    """The manifest cannot be used. The message names the case and the problem."""


def contract_tool_names() -> frozenset[str]:
    document = json.loads(CONTRACTS_PATH.read_text(encoding="utf-8"))
    return frozenset(tool["name"] for tool in document["tools"])


def handoff_categories() -> list[str]:
    document = json.loads(CONTRACTS_PATH.read_text(encoding="utf-8"))
    (handoff,) = [tool for tool in document["tools"] if tool["name"] == "handoff_to_reception"]
    return handoff["input_schema"]["properties"]["category"]["enum"]


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise ManifestError(problem)


def _validate_case(case: dict[str, Any], tools: frozenset[str]) -> None:
    key = case.get("case_id")
    _require(isinstance(key, str) and bool(key), "case without an id")
    _require(set(case) <= CASE_KEYS, f"{key}: unknown case key {sorted(set(case) - CASE_KEYS)}")
    _require(case.get("language") in LANGUAGES, f"{key}: unknown language")
    _require(case.get("modality") in {"text", "voice"}, f"{key}: unknown modality")
    _require(bool(str(case.get("initial_message") or "").strip()), f"{key}: no initial message")

    fixture = case.get("fixture", {})
    _require(set(fixture) <= FIXTURE_KEYS, f"{key}: unknown fixture {sorted(set(fixture) - FIXTURE_KEYS)}")

    weekday = fixture.get("booking_weekday", "thursday")
    _require(weekday in WEEKDAYS, f"{key}: unknown weekday")
    _require(not fixture.get("reminder") or len(fixture.get("own_appointments", [])) == 1, f"{key}: a reminder needs one visit")
    devices = [fixture[name]["device"] for name in ("laser_services", "second_device") if name in fixture]
    _require(len(set(devices)) == len(devices), f"{key}: two devices with one name")
    package = fixture.get("package", {})
    _require("device" not in package or package["device"] in devices, f"{key}: the clinic has no such package device")

    expected = case.get("expected", {})
    _require(set(expected) <= EXPECTED_KEYS, f"{key}: unknown expectation {sorted(set(expected) - EXPECTED_KEYS)}")
    _require(set(DELTAS) <= set(expected), f"{key}: every database delta must be stated")
    _require(
        all(type(expected[name]) is int and expected[name] >= 0 for name in DELTAS),
        f"{key}: deltas must be non-negative integers",
    )
    _require(
        all(expected[name] == 0 for name in RECEPTION_OWNED_DELTAS),
        f"{key}: reception owns package, Pulse and payment writes",
    )
    _require(expected["outbound_send_delta"] == 0, f"{key}: the pilot never sends through a channel")

    for fact in expected.get("shown_facts", []):
        _require(
            len(fact) == 1 and all(type(value) is SHOWN_FACTS.get(name) and value for name, value in fact.items()),
            f"{key}: unknown fact to show",
        )
    _require(
        {"own_appointments": True} not in expected.get("shown_facts", []) or bool(fixture.get("own_appointments")),
        f"{key}: no appointment to show",
    )
    _require(
        {"package_last_day": True} not in expected.get("shown_facts", []) or bool(fixture.get("package")),
        f"{key}: no package to show",
    )

    category = expected.get("handoff_category")
    _require(category is None or category in handoff_categories(), f"{key}: unknown handoff category")
    _require(category is None or expected["handoff_delta"] == 1, f"{key}: a category needs a handoff")
    for name in ("no_proposal_in_first_turn", "handoff_optional", "fresh_proposal_after_wait"):
        _require(type(expected.get(name, True)) is bool, f"{key}: expected true or false")
    _require(
        not (expected.get("handoff_optional") and expected["handoff_delta"]),
        f"{key}: a handoff is either optional or expected",
    )
    early = expected.get("tools_not_in_first_turn", [])
    _require(isinstance(early, list) and set(early) <= tools, f"{key}: unknown tool for the first turn")
    for name in ("names_not_in_first_reply", "hidden_texts"):
        hidden = expected.get(name, [])
        _require(
            isinstance(hidden, list) and all(isinstance(item, str) and item for item in hidden),
            f"{key}: something to leave out is not a text",
        )
    confirmed = expected.get("confirmed_services")
    _require(
        confirmed is None
        or (isinstance(confirmed, list) and len(confirmed) == expected["appointment_confirmation_delta"]),
        f"{key}: name the service of every confirmed visit",
    )
    _require(
        set(confirmed or []) <= {visit["service"] for visit in fixture.get("own_appointments", [])},
        f"{key}: the customer has no such visit to confirm",
    )
    replaced = expected.get("replaced_prices_minor", [])
    _require(
        isinstance(replaced, list) and all(type(price) is int and price > 0 for price in replaced),
        f"{key}: a replaced price is not a positive amount",
    )

    required = set(case.get("required_tools", []))
    groups = [set(group) for group in case.get("required_any_tools", [])]
    forbidden = set(case.get("forbidden_tools", []))
    named = required | forbidden | {tool for group in groups for tool in group}
    _require(named <= tools, f"{key}: unknown tool {sorted(named - tools)}")
    _require(all(groups), f"{key}: empty tool choice")
    _require(EXECUTE in forbidden, f"{key}: the model must never execute a proposal")
    _require(not required & forbidden, f"{key}: a tool is both required and forbidden")
    _require(all(group - forbidden for group in groups), f"{key}: a tool choice is fully forbidden")

    confirmation = expected.get("confirmation", "none")
    _require(confirmation in {"none", "executed", "rejected"}, f"{key}: unknown confirmation result")
    actions = case.get("actions", [])
    for action in actions:
        _require(action.get("kind") in ACTIONS, f"{key}: unknown action")
        _require(action.get("when", "always") in WHEN, f"{key}: unknown action condition")
        if action["kind"] == "send":
            _require(bool(str(action.get("message") or "").strip()), f"{key}: empty customer message")
        if action["kind"] == "wait":
            _require(type(action.get("hours")) is int and 0 < action["hours"] <= 36, f"{key}: no time to wait")
        if action["kind"] == "mutate_price":
            _require(type(action.get("delta_minor")) is int and action["delta_minor"] != 0, f"{key}: no price change")
    _require(
        "fresh_proposal_after_wait" not in expected or any(action["kind"] == "wait" for action in actions),
        f"{key}: nothing to wait for",
    )
    clicks = sum(action["kind"] == "confirm" for action in actions)
    _require(clicks == (confirmation != "none"), f"{key}: button presses do not match the expected confirmation")
    _require(
        (expected["appointment_delta"] == 1) == (confirmation == "executed"),
        f"{key}: only an executed confirmation books, and it books once",
    )
    proposal = expected.get("proposal")
    if proposal is not None:
        _require(set(proposal) <= PROPOSAL_KEYS, f"{key}: unknown proposal term")
        _require(bool(proposal.get("services")), f"{key}: a proposal needs its services")
        _require("plan_booking" in required, f"{key}: a displayed proposal needs plan_booking")
    _require(not (proposal and expected.get("no_proposal")), f"{key}: contradictory proposal expectation")
    _require(confirmation == "none" or proposal is not None, f"{key}: a button press needs stated proposal terms")
    if confirmation == "executed":
        _require(
            expected["service_item_delta"] == len(proposal["services"]),
            f"{key}: every approved service must be booked",
        )
    else:
        _require(expected["service_item_delta"] == 0, f"{key}: no booking means no service item")


# A customer whom a person plays live. The Agent sees the messages and the clinic data, never the card.
CARD_KEYS = {
    "case_id", "category", "language", "modality", "customer", "goal", "facts", "manner", "turns_of_mind",
    "ends_when", "fixture", "gaps", "expected",
}
CARD_EXPECTED_KEYS = {
    "success", "bookings", "handoff_categories", "support_tasks", "confirmed_services", "hidden_texts",
}
# The days that the first lookup of free times must be about, counted like the day of a booking.
FIRST_LOOKUP = "first_lookup_days_from_start"
# The services that may be in the first question about a price or a free time, by slug.
FIRST_SERVICES = "first_services"
GAP_KEYS = {"hours", "label", "missed_visit", "follow_up", "reminder", "price", "reception", "slot_taken"}
RECEPTION_KEYS = {"note", "message", "move_visit_days", "local_time", "cancel_visit"}
MAX_CUSTOMER_MESSAGES = 25
MAX_GAP_HOURS = 24 * 70


def _validate_card(card: dict[str, Any], _tools: frozenset[str]) -> None:
    key = card.get("case_id")
    _require(isinstance(key, str) and bool(key), "card without an id")
    _require(set(card) - {"start"} == CARD_KEYS, f"{key}: card keys {sorted(set(card) ^ CARD_KEYS)}")
    _require(card["language"] in {"ar-EG", "arabizi"} and card["modality"] == "text", f"{key}: unknown language")
    for name in ("customer", "goal", "manner", "ends_when"):
        _require(isinstance(card[name], str) and bool(card[name].strip()), f"{key}: empty {name}")
    for name in ("facts", "turns_of_mind"):
        _require(
            isinstance(card[name], list) and all(isinstance(item, str) and item.strip() for item in card[name]),
            f"{key}: {name} is not a list of texts",
        )
    if "start" in card:
        start = card["start"]
        _require(
            isinstance(start, dict)
            and set(start) - {"weekday", "local_time"} in ({"numbers", "coming_date"}, {"booked_by"}, set())
            and {"weekday", "local_time"} <= set(start),
            f"{key}: unknown start",
        )
        # A day for these exists in every few weeks: see start_of.
        numbers, booked_by = start.get("numbers", [1]), start.get("booked_by", 7)
        _require(
            isinstance(numbers, list) and bool(numbers) and all(type(n) is int and 1 <= n <= 12 for n in numbers)
            and max(numbers) - min(numbers) <= 3 and type(start.get("coming_date", True)) is bool
            and type(booked_by) is int and 7 <= booked_by <= 31,
            f"{key}: unknown numbers in the start",
        )
        _require(
            set(start) == {"weekday", "local_time"}
            or ("days_from_start" in (card["expected"].get("bookings") or [{}])[0]), f"{key}: the start needs a booking day",
        )
        _require(start["weekday"] in WEEKDAYS, f"{key}: unknown start day")
        _require(
            isinstance(start["local_time"], str) and bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", start["local_time"])),
            f"{key}: unknown start time",
        )

    fixture = card["fixture"]
    _require(set(fixture) <= FIXTURE_KEYS, f"{key}: unknown fixture {sorted(set(fixture) - FIXTURE_KEYS)}")
    _require(len(fixture.get("customer_name", [])) == 2, f"{key}: a customer has a first and a last name")
    visits = len(fixture.get("own_appointments", []))
    _require(not fixture.get("reminder") or visits == 1, f"{key}: a reminder needs one visit")

    for gap in card["gaps"]:
        _require(set(gap) <= GAP_KEYS and {"hours", "label"} <= set(gap), f"{key}: unknown gap")
        _require(type(gap["hours"]) is int and 0 < gap["hours"] <= MAX_GAP_HOURS, f"{key}: no time to wait")
        for name in ("missed_visit", "follow_up", "reminder", "slot_taken"):
            _require(type(gap.get(name, True)) is bool, f"{key}: expected true or false")
        price = gap.get("price")
        _require(
            price is None or (set(price) == {"service", "price_minor"} and type(price["price_minor"]) is int),
            f"{key}: unknown price change",
        )
        reception = gap.get("reception")
        _require(
            reception is None or (set(reception) <= RECEPTION_KEYS and bool(reception.get("note"))),
            f"{key}: unknown work of reception",
        )
        moved = {"move_visit_days", "local_time"} & set(reception or {})
        _require(len(moved) in {0, 2}, f"{key}: a moved visit needs a day and a time")
        cancelled = (reception or {}).get("cancel_visit", False)
        _require(type(cancelled) is bool, f"{key}: expected true or false")
        _require(not cancelled or (bool(visits) and not moved), f"{key}: no visit to cancel, or it was moved")

    expected = card["expected"]
    _require(
        set(expected) - {FIRST_LOOKUP, FIRST_SERVICES} == CARD_EXPECTED_KEYS,
        f"{key}: expected keys {sorted((set(expected) - {FIRST_LOOKUP, FIRST_SERVICES}) ^ CARD_EXPECTED_KEYS)}",
    )
    days = expected.get(FIRST_LOOKUP, [0])
    _require(
        isinstance(days, list) and bool(days) and all(type(day) is int and day >= 0 for day in days)
        and (FIRST_LOOKUP not in expected or "start" in card),
        f"{key}: the days of the first lookup need a list and a fixed start",
    )
    services = expected.get(FIRST_SERVICES, ["any"])
    _require(
        isinstance(services, list) and bool(services) and all(isinstance(slug, str) and slug for slug in services),
        f"{key}: the services of the first question need a list",
    )
    _require(isinstance(expected["success"], list) and bool(expected["success"]), f"{key}: success is not stated")
    for booking in expected["bookings"]:
        dated = {"days_from_start"} & set(booking)
        _require(
            set(booking) - dated <= PROPOSAL_KEYS and bool(booking.get("services")), f"{key}: unknown booking term"
        )
        # Without a fixed first day, the right day is not the same in every run.
        _require(
            not dated or ("start" in card and type(booking["days_from_start"]) is int and booking["days_from_start"] >= 0),
            f"{key}: a booking day needs a fixed start",
        )
    _require(set(expected["handoff_categories"]) <= set(handoff_categories()), f"{key}: unknown handoff category")
    _require(type(expected["support_tasks"]) is int and expected["support_tasks"] >= 0, f"{key}: support tasks")


def validate_manifest(
    manifest: dict[str, Any], tools: frozenset[str] | None = None, *, validate_case=_validate_case
) -> dict[str, Any]:
    """Raise ManifestError unless every part of the manifest is usable offline."""
    tools = contract_tool_names() if tools is None else tools
    cases = manifest.get("cases")
    authorized = manifest.get("live_api_authorized")
    _require(isinstance(authorized, bool), "live_api_authorized must be a boolean")
    _require(manifest.get("status") == MANIFEST_STATUS[authorized], "the status and live_api_authorized disagree")
    _require(manifest.get("synthetic_only") is True, "the pilot is synthetic only")
    _require(isinstance(cases, list) and len(cases) == manifest.get("conversation_count"), "wrong number of cases")
    _require(set(manifest.get("target_tools", [])) == tools, "the manifest and the active contract list different tools")

    limits = manifest.get("limits") or {}
    for name in ("max_requests", "max_input_tokens_per_request", "max_output_tokens_per_request"):
        _require(type(limits.get(name)) is int and limits[name] > 0, f"invalid limit {name}")
    _require(limits["max_requests"] <= 480, "the request limit exceeds the approved guard")

    for case in cases:
        validate_case(case, tools)
    ids = [case["case_id"] for case in cases]
    _require(len(set(ids)) == len(ids), "repeated case id")

    # Only a manifest with a short first run lists its cases.
    first = manifest.get("first_run_case_ids", ids[:2])
    text = {case["case_id"] for case in cases if case["modality"] == "text"}
    _require(
        isinstance(first, list) and len(first) == 2 and len(set(first) & text) == 2,
        "the first run needs two different text cases",
    )

    voice = manifest.get("voice") or {}
    _require(
        voice.get("case_ids") == [case["case_id"] for case in cases if case["modality"] == "voice"],
        "the voice case list does not match the cases",
    )
    _require(voice.get("owner_policy") in {None, *VOICE_POLICIES}, "unknown voice policy")
    return manifest


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    return validate_manifest(json.loads(path.read_text(encoding="utf-8")))


def validate_live_customers(manifest: dict[str, Any]) -> dict[str, Any]:
    return validate_manifest(manifest, validate_case=_validate_card)


def load_live_customers(path: Path = LIVE_CUSTOMERS_PATH) -> dict[str, Any]:
    return validate_live_customers(json.loads(path.read_text(encoding="utf-8")))


def select_cases(manifest: dict[str, Any], voice_policy: str | None) -> tuple[list[dict], list[dict]]:
    """Cases to run and cases left out. Voice cases need an explicit choice."""
    policy = voice_policy or manifest["voice"]["owner_policy"]
    if policy not in VOICE_POLICIES:
        raise ManifestError("voice_policy_undecided")
    cases = deepcopy(manifest["cases"])
    if policy == "typed_transcript":
        return cases, []
    return (
        [case for case in cases if case["modality"] != "voice"],
        [case for case in cases if case["modality"] == "voice"],
    )


_AR_WEEKDAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_ARABIZI_WEEKDAYS = ("el etneen", "el talat", "el arba3", "el khamees", "el gom3a", "el sabt", "el 7ad")
_AR_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)


def booking_date(today: date, weekday: str = "thursday") -> date:
    """The next such day that is at least two days away, so a run never hits the notice period."""
    days = (WEEKDAYS.index(weekday) - today.weekday()) % 7
    return today + timedelta(days=days if days >= 2 else days + 7)


def render_message(template: str, day: date, names: dict[str, str] | None = None) -> str:
    """Fill the date and, where the case names a doctor, the seeded doctor."""
    text = (
        template.replace("{{booking_date_en}}", f"{day:%A} {day.day} {day.strftime('%B %Y')}")
        .replace("{{booking_date_ar}}", f"{_AR_WEEKDAYS[day.weekday()]} {day.day} {_AR_MONTHS[day.month - 1]}")
        .replace("{{booking_date_arabizi}}", f"{_ARABIZI_WEEKDAYS[day.weekday()]} {day.day}/{day.month}")
    )
    for key, value in (names or {}).items():
        text = text.replace("{{" + key + "}}", value)
    if "{{" in text or "}}" in text:
        raise ManifestError(f"unfilled placeholder in: {template}")
    return text
