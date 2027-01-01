from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from app.agents.v2 import availability_composer, responder
from app.agents.v2.availability_composer import (
    AvailabilityComposerDraft,
    AvailabilityComposerPresentationDraft,
    AvailabilityComposerUnitDraft,
    AvailabilityComposerValidationError,
    _build_availability_composer_messages,
    _paged_contract,
    deterministic_availability_fallback,
    resolve_availability_composer_draft,
    validate_availability_composer_draft,
)
from app.agents.v2.responder import compose_v2_customer_reply
from app.services.agent_v2.outcome import TurnOutcome
from app.services.agent_v2.response_contract import (
    CustomerResponseContract,
    build_customer_response_contract,
    is_pure_supported_availability_contract,
)

NOW = datetime(2026, 9, 28, 16, 0, tzinfo=UTC)
pytestmark = pytest.mark.usefixtures("customer_dates_read_in_september_2026")


def _window(
    start: str,
    end: str | None = None,
    *,
    doctor: str = "د. مريم",
    device: str | None = None,
) -> dict[str, object]:
    end_value = end or start
    row: dict[str, object] = {
        "doctor_name": doctor,
        "start_local": f"2026-10-01T{start}:00+03:00",
        "end_local": f"2026-10-01T{end_value}:00+03:00",
        "start_time_24h": start,
        "end_time_24h": end_value,
    }
    if device:
        row["laser_device_name"] = device
    return row


def _present(
    windows: list[dict[str, object]],
    *,
    checked_dates: list[str] | None = None,
    service: str = "Hydrafacial",
    search_truncated: bool = False,
) -> TurnOutcome:
    return TurnOutcome(
        status="answered",
        response_goal="present_availability",
        facts={
            "availability": {
                "service_name": service,
                "checked_dates": checked_dates or ["2026-10-01"],
                "availability_windows": windows,
                "available_option_count": len(windows),
                "search_truncated": search_truncated,
            }
        },
    )


def _with_visit_total(outcome: TurnOutcome) -> TurnOutcome:
    return TurnOutcome(
        status=outcome.status,
        response_goal=outcome.response_goal,
        facts={
            **outcome.facts,
            "visit_price": {
                "service_names": ["Underarm", "Bikini"],
                "variants": [
                    {
                        "device_name": "Candela Gentle",
                        "total_price": "1200.00 EGP",
                        "currency": "EGP",
                    }
                ],
                "device_required": True,
                "device_resolved": True,
            },
        },
    )


def _exact_miss(
    *,
    time: str = "19:00",
    checked_dates: list[str] | None = None,
    alternatives: list[dict[str, object]] | None = None,
    service: str = "Hydrafacial",
    search_truncated: bool = False,
) -> TurnOutcome:
    return TurnOutcome(
        status="blocked",
        response_goal="requested_time_unavailable",
        facts={
            "time": {"mode": "exact", "start_time": time, "end_time": None},
            "availability": {
                "service_name": service,
                "checked_dates": checked_dates or ["2026-10-01"],
                "availability_windows": [],
                "nearest_alternative_windows": alternatives or [],
                "available_option_count": 0,
                "search_truncated": search_truncated,
            },
        },
    )


def _no_availability(
    checked_dates: list[str],
    *,
    search_truncated: bool = False,
) -> TurnOutcome:
    return TurnOutcome(
        status="blocked",
        response_goal="no_availability",
        facts={
            "availability": {
                "service_name": "Hydrafacial",
                "checked_dates": checked_dates,
                "availability_windows": [],
                "available_option_count": 0,
                "search_truncated": search_truncated,
            }
        },
    )


def _draft(
    contract: CustomerResponseContract,
    *,
    mode: str = "compact",
    closing: str | None = None,
) -> AvailabilityComposerDraft:
    units = []
    for index, unit in enumerate(contract.units):
        truth = unit.availability_truth
        assert truth is not None
        windows = next(
            (
                fact.value
                for fact in unit.facts
                if fact.key == "availability_windows"
            ),
            [],
        )
        refs = [
            f"unit_{index}_window_{window_index}"
            for window_index, _ in enumerate(windows if isinstance(windows, list) else [])
        ]
        selected_closing = closing or {
            "options_available": "ask_selection",
            "requested_time_unavailable": "offer_other_time",
            "no_availability": "offer_other_scope",
        }[truth.state]
        units.append(
            AvailabilityComposerUnitDraft(
                unit_index=index,
                availability_ref="unit_availability",
                style="warm",
                window_refs=refs,
                optional_fact_keys=[
                    key
                    for key in ("service_names", "service_name")
                    if any(fact.key == key for fact in unit.facts)
                ],
                presentation_mode=mode,
                closing_action=selected_closing,
                transition="sentence" if index == 0 else "and",
            )
        )
    return AvailabilityComposerDraft(units=units)


def _render(outcomes: list[TurnOutcome], *, mode: str = "compact") -> str:
    contract = build_customer_response_contract(outcomes)
    return resolve_availability_composer_draft(
        contract,
        _draft(contract, mode=mode),
        arabic=True,
    )


def test_present_availability_contract_has_backend_truth_and_complete_windows() -> None:
    contract = build_customer_response_contract([_present([_window("17:00")])])
    unit = contract.units[0]
    windows = next(fact for fact in unit.facts if fact.key == "availability_windows")

    assert is_pure_supported_availability_contract(contract) is True
    assert unit.availability_truth is not None
    assert unit.availability_truth.state == "options_available"
    assert windows.requirement == "required"
    assert windows.complete_set is True


def test_malformed_availability_shapes_do_not_enter_phase3a_cutover() -> None:
    empty_present = build_customer_response_contract(
        [_present([])]
    )
    missing_requested_time = build_customer_response_contract(
        [
            TurnOutcome(
                status="blocked",
                response_goal="requested_time_unavailable",
                facts={
                    "availability": {
                        "checked_dates": ["2026-10-01"],
                        "availability_windows": [],
                    }
                },
            )
        ]
    )

    assert is_pure_supported_availability_contract(empty_present) is False
    assert is_pure_supported_availability_contract(missing_requested_time) is False


def test_exact_miss_projects_requested_time_from_step_facts() -> None:
    contract = build_customer_response_contract([_exact_miss(time="19:00")])
    unit = contract.units[0]
    facts = {fact.key: fact for fact in unit.facts}

    assert unit.availability_truth is not None
    assert unit.availability_truth.state == "requested_time_unavailable"
    assert facts["requested_time"].value == {
        "mode": "exact",
        "start_time": "19:00",
    }
    assert facts["requested_time"].requirement == "required"


def test_present_availability_uses_workspace_local_today_without_day_prefix() -> None:
    contract = build_customer_response_contract(
        [
            _present(
                [
                    {
                        **_window("17:00"),
                        "start_local": "2026-10-05T17:00:00+03:00",
                        "end_local": "2026-10-05T17:00:00+03:00",
                    }
                ],
                checked_dates=["2026-10-05"],
            )
        ]
    )

    text = deterministic_availability_fallback(
        contract,
        arabic=True,
        reference_date=datetime(2026, 10, 5, 9, 0, tzinfo=UTC).date(),
    )

    assert "\u0627\u0644\u0646\u0647\u0627\u0631\u062f\u0647" in text
    assert "\u064a\u0648\u0645 \u0627\u0644\u0646\u0647\u0627\u0631\u062f\u0647" not in text
    assert "5 \u0623\u0643\u062a\u0648\u0628\u0631" not in text


def test_no_availability_uses_workspace_local_today_label() -> None:
    contract = build_customer_response_contract([_no_availability(["2026-10-05"])])

    text = deterministic_availability_fallback(
        contract,
        arabic=True,
        reference_date=datetime(2026, 10, 5, 9, 0, tzinfo=UTC).date(),
    )

    assert "\u0627\u0644\u0646\u0647\u0627\u0631\u062f\u0647" in text
    assert "\u064a\u0648\u0645 \u0627\u0644\u0646\u0647\u0627\u0631\u062f\u0647" not in text
    assert "5 \u0623\u0643\u062a\u0648\u0628\u0631" not in text


def test_no_availability_projects_search_scope_and_truncation() -> None:
    contract = build_customer_response_contract(
        [_no_availability(["2026-10-01", "2026-10-02"], search_truncated=True)]
    )
    facts = {fact.key: fact for fact in contract.units[0].facts}

    assert facts["checked_dates"].value == ["2026-10-01", "2026-10-02"]
    assert facts["search_truncated"].value is True


@pytest.mark.parametrize(
    "windows",
    [
        [_window("17:00")],
        [_window("17:00"), _window("19:00")],
        [_window("17:00", doctor="د. مريم"), _window("19:00", doctor="د. سارة")],
        [
            _window("17:00", device="Prime Lase"),
            _window("19:00", device="Candela Gentle"),
        ],
        [
            _window("17:00", doctor="د. مريم", device="Prime Lase"),
            _window("19:00", doctor="د. سارة", device="Candela Gentle"),
        ],
    ],
)
def test_present_availability_renders_every_verified_window(
    windows: list[dict[str, object]],
) -> None:
    text = _render([_present(windows)])

    for window in windows:
        start = str(window["start_time_24h"])
        expected_hour = str(int(start[:2]) % 12 or 12)
        assert expected_hour in text
        if window.get("doctor_name"):
            assert str(window["doctor_name"]) in text
        if window.get("laser_device_name"):
            assert str(window["laser_device_name"]) in text


def test_multiple_dates_are_backend_resolved() -> None:
    windows = [
        _window("17:00"),
        {
            **_window("19:00"),
            "start_local": "2026-10-02T19:00:00+03:00",
            "end_local": "2026-10-02T19:00:00+03:00",
        },
    ]
    text = _render(
        [_present(windows, checked_dates=["2026-10-01", "2026-10-02"])],
        mode="detailed",
    )

    assert "1 أكتوبر" in text
    assert "2 أكتوبر" in text


def test_continuous_verified_range_is_described_as_bookable_starts_not_duration() -> None:
    text = _render([_present([_window("17:00", "19:00")])])

    assert "من 5 مساءً لـ7 مساءً" in text
    assert "الجلسة من" not in text


def test_non_contiguous_windows_are_not_gap_filled() -> None:
    text = _render([_present([_window("17:00"), _window("19:00")])])

    assert "الساعة 5 مساءً" in text
    assert "الساعة 7 مساءً" in text
    assert "بدايات حجز من 5 مساءً لـ7 مساءً" not in text


def test_single_start_only_window_remains_single_start() -> None:
    text = _render([_present([_window("17:00")])])

    assert "الساعة 5 مساءً" in text
    assert "بدايات حجز" not in text


def test_complete_set_cannot_be_silently_truncated() -> None:
    contract = build_customer_response_contract(
        [_present([_window("17:00"), _window("19:00")])]
    )
    draft = _draft(contract)
    draft.units[0].window_refs.pop()

    with pytest.raises(
        AvailabilityComposerValidationError,
        match="complete verified window set",
    ):
        validate_availability_composer_draft(contract, draft)


def test_progressive_availability_pages_are_nearest_first_without_repetition() -> None:
    windows = [
        {**_window("17:00"), "start_local": "2026-10-01T17:00:00+03:00", "end_local": "2026-10-01T17:00:00+03:00"},
        {**_window("19:00"), "start_local": "2026-10-01T19:00:00+03:00", "end_local": "2026-10-01T19:00:00+03:00"},
        {**_window("17:00"), "start_local": "2026-10-02T17:00:00+03:00", "end_local": "2026-10-02T17:00:00+03:00"},
        {**_window("17:00"), "start_local": "2026-10-03T17:00:00+03:00", "end_local": "2026-10-03T17:00:00+03:00"},
        {**_window("17:00"), "start_local": "2026-10-04T17:00:00+03:00", "end_local": "2026-10-04T17:00:00+03:00"},
        {**_window("17:00"), "start_local": "2026-10-05T17:00:00+03:00", "end_local": "2026-10-05T17:00:00+03:00"},
    ]
    contract = build_customer_response_contract(
        [_present(windows, checked_dates=[f"2026-10-0{day}" for day in range(1, 6)])]
    )

    first, first_keys, first_more = _paged_contract(
        contract,
        shown_window_keys=None,
    )
    first_text = deterministic_availability_fallback(
        first,
        arabic=True,
        has_more_by_unit=first_more,
        reference_date=NOW.date(),
    )

    second, second_keys, second_more = _paged_contract(
        contract,
        shown_window_keys=set(first_keys),
    )
    second_text = deterministic_availability_fallback(
        second,
        arabic=True,
        has_more_by_unit=second_more,
        continuation=True,
        reference_date=NOW.date(),
    )

    assert len(first_keys) == 4
    assert len(second_keys) == 2
    assert set(first_keys).isdisjoint(second_keys)
    assert "أقرب المواعيد المتاحة" in first_text
    assert "1 أكتوبر" in first_text
    assert "4 أكتوبر" in second_text
    assert "5 أكتوبر" in second_text
    assert "1 أكتوبر" not in second_text
    assert "كمان متاح عندنا" in second_text


def test_presentation_page_order_is_time_first_not_doctor_or_device_name() -> None:
    near = {
        **_window("18:00", doctor="د. زينب", device="Zulu"),
        "start_local": "2026-10-01T18:00:00+03:00",
        "end_local": "2026-10-01T18:00:00+03:00",
    }
    later = {
        **_window("17:00", doctor="د. أحمد", device="Alpha"),
        "start_local": "2026-10-02T17:00:00+03:00",
        "end_local": "2026-10-02T17:00:00+03:00",
    }
    contract = build_customer_response_contract([_present([later, near])])

    page, _keys, _more = _paged_contract(contract, shown_window_keys=None)
    fact = next(
        fact
        for fact in page.units[0].facts
        if fact.key == "availability_windows"
    )

    assert fact.value[0]["doctor_name"] == "د. زينب"
    assert fact.value[0]["laser_device_name"] == "Zulu"


def test_compound_availability_units_preserve_order_and_namespaces() -> None:
    contract = build_customer_response_contract(
        [
            _present([_window("17:00", doctor="د. مريم")]),
            _present([_window("19:00", doctor="د. سارة")]),
        ]
    )
    draft = _draft(contract)

    validate_availability_composer_draft(contract, draft)
    text = resolve_availability_composer_draft(contract, draft, arabic=True)
    assert text.index("د. مريم") < text.index("د. سارة")


def test_requested_exact_time_unavailable_is_explicit_and_backend_resolved() -> None:
    text = _render([_exact_miss(time="19:00")])

    assert "الساعة 7 مساءً" in text
    assert "مش متاح" in text
    assert "1 أكتوبر" in text


def test_runtime_exact_miss_has_no_same_outcome_alternatives() -> None:
    contract = build_customer_response_contract([_exact_miss()])
    unit = contract.units[0]

    assert all(fact.key != "availability_windows" for fact in unit.facts)


def test_exact_miss_plus_separate_verified_alternative_unit_keeps_both_semantics() -> None:
    text = _render(
        [
            _exact_miss(time="19:00"),
            _present([_window("20:00")]),
        ]
    )

    assert text.index("مش متاح") < text.index("8 مساءً")
    assert "8 مساءً" in text
    assert "أقدر أشوفلك وقت تاني" not in text


@pytest.mark.parametrize(
    ("checked_dates", "truncated", "expected"),
    [
        (["2026-10-01"], False, "يوم الخميس 1 أكتوبر"),
        (
            ["2026-10-01", "2026-10-02", "2026-10-03"],
            False,
            "من الخميس 1 أكتوبر لحد السبت 3 أكتوبر",
        ),
        (
            ["2026-10-01", "2026-10-03"],
            False,
            "في الأيام دي",
        ),
        (
            ["2026-10-01", "2026-10-02"],
            True,
            "من الخميس 1 أكتوبر لحد الجمعة 2 أكتوبر",
        ),
    ],
)
def test_no_availability_is_scoped_to_checked_search(
    checked_dates: list[str],
    truncated: bool,
    expected: str,
) -> None:
    text = _render(
        [_no_availability(checked_dates, search_truncated=truncated)]
    )

    assert expected in text
    assert "مفيش مواعيد خالص" not in text
    assert "مفيش أي مواعيد مستقبلية" not in text


def test_next_available_bounded_zero_search_stays_scoped() -> None:
    dates = [f"2026-10-{day:02d}" for day in range(1, 15)]
    text = _render([_no_availability(dates, search_truncated=True)])

    assert "من الخميس 1 أكتوبر لحد الأربعاء 14 أكتوبر" in text
    assert "نطاق البحث" not in text


def test_exact_unavailable_renders_nearest_verified_before_and_after() -> None:
    text = _render(
        [
            _exact_miss(
                time="19:00",
                alternatives=[_window("18:30"), _window("20:00")],
            )
        ]
    )

    assert "الساعة 7 مساءً مش متاحة" in text
    assert "6:30 مساءً" in text
    assert "8 مساءً" in text
    assert "أنهي وقت أنسب لك؟" in text


def test_exact_unavailable_with_only_later_verified_alternative() -> None:
    text = _render([_exact_miss(time="19:00", alternatives=[_window("20:00")])])

    assert "الساعة 7 مساءً مش متاحة" in text
    assert "8 مساءً" in text
    assert "6 مساءً" not in text


def test_exact_unavailable_with_no_same_scope_alternative_offers_next_day() -> None:
    text = _render([_exact_miss(time="19:00")])

    assert "مفيش وقت تاني متاح هنا" in text
    assert "أقرب يوم بعده" in text
    assert "؟." not in text


def test_device_specific_exact_miss_keeps_verified_device_label() -> None:
    text = _render(
        [
            _exact_miss(
                alternatives=[_window("20:00", device="Candela Gentle")],
                service="ليزر",
            )
        ]
    )

    assert "Candela Gentle" in text
    assert "8 مساءً" in text


def test_doctor_specific_exact_miss_has_single_doctor_prefix() -> None:
    text = _render(
        [_exact_miss(alternatives=[_window("20:00", doctor="د. مريم")])]
    )

    assert "مع د. مريم" in text
    assert "د. د. مريم" not in text


def test_requested_date_fact_survives_when_checked_dates_are_absent() -> None:
    outcome = TurnOutcome(
        status="blocked",
        response_goal="no_availability",
        facts={
            "date": {"mode": "exact", "start_date": "2026-10-01", "end_date": None},
            "availability": {
                "service_name": "Hydrafacial",
                "checked_dates": [],
                "availability_windows": [],
                "available_option_count": 0,
            },
        },
    )
    contract = build_customer_response_contract([outcome])
    facts = {fact.key: fact for fact in contract.units[0].facts}
    text = deterministic_availability_fallback(contract, arabic=True)

    assert facts["date_constraint"].value["start_date"] == "2026-10-01"
    assert "يوم الخميس 1 أكتوبر" in text
    assert "اليوم المطلوب" not in text


def test_no_availability_preserves_human_time_scope_without_system_terms() -> None:
    outcome = TurnOutcome(
        status="blocked",
        response_goal="no_availability",
        facts={
            "time": {"mode": "after", "start_time": "18:00", "end_time": None},
            "availability": {
                "service_name": "Hydrafacial",
                "checked_dates": ["2026-10-01"],
                "availability_windows": [],
                "available_option_count": 0,
            },
        },
    )
    text = _render([outcome])

    assert "بعد الساعة 6 مساءً" in text
    assert "؟." not in text
    for banned in ("نطاق البحث", "النطاق اللي اتفحص", "تم التحقق", "fallback", "validation"):
        assert banned not in text


@pytest.mark.parametrize(
    "outcome",
    [
        _present([_window("17:00")]),
        _exact_miss(time="19:00", alternatives=[_window("20:00")]),
        _no_availability(["2026-10-01"]),
    ],
)
def test_availability_customer_output_contains_no_system_phrases(
    outcome: TurnOutcome,
) -> None:
    text = _render([outcome]).casefold()
    banned = (
        "النطاق اللي اتفحص",
        "نطاق البحث",
        "البيانات المتاحة",
        "حسب البيانات",
        "تم التحقق",
        "تعذر",
        "search scope",
        "availability window",
        "validation",
        "fallback",
        "contract",
    )

    assert all(phrase.casefold() not in text for phrase in banned)


def test_model_schema_owns_only_safe_presentation_choices() -> None:
    schema = AvailabilityComposerPresentationDraft.model_json_schema()

    assert set(schema["properties"]) == {"style", "presentation_mode"}
    assert "closing_action" not in schema["properties"]
    assert "transition" not in schema["properties"]
    assert "window_refs" not in schema["properties"]


def test_validation_failure_has_safe_reason_code() -> None:
    contract = build_customer_response_contract([_present([_window("17:00")])])
    draft = _draft(contract)
    draft.units[0].closing_action = "offer_other_scope"

    with pytest.raises(AvailabilityComposerValidationError) as caught:
        validate_availability_composer_draft(contract, draft)

    assert caught.value.reason == "invalid_closing_action"


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        ("unknown", "invalid_window_refs"),
        ("duplicate", "invalid_window_refs"),
        ("cross_unit", "invalid_window_refs"),
        ("wrong_unit", "invalid_transition"),
        ("unknown_fact", "invalid_optional_fact"),
    ],
)
def test_invalid_symbolic_references_fail_structural_validation(
    mutation: str,
    expected_reason: str,
) -> None:
    contract = build_customer_response_contract(
        [
            _present([_window("17:00")]),
            _present([_window("19:00")]),
        ]
    )
    draft = _draft(contract)

    if mutation == "unknown":
        draft.units[0].window_refs = ["unit_0_window_99"]
    elif mutation == "duplicate":
        draft.units[0].window_refs = ["unit_0_window_0", "unit_0_window_0"]
    elif mutation == "cross_unit":
        draft.units[0].window_refs = ["unit_1_window_0"]
    elif mutation == "wrong_unit":
        draft.units[0].unit_index = 1
    else:
        draft.units[0].optional_fact_keys = ["doctor_name"]

    with pytest.raises(AvailabilityComposerValidationError) as caught:
        validate_availability_composer_draft(contract, draft)

    assert caught.value.reason == expected_reason


def test_composer_contract_view_contains_no_exact_availability_values() -> None:
    contract = build_customer_response_contract(
        [
            _present(
                [
                    _window(
                        "17:00",
                        doctor="Dr Mary",
                        device="Prime Lase",
                    )
                ],
                checked_dates=["2026-10-01"],
                service="Laser",
            )
        ]
    )
    messages = _build_availability_composer_messages(
        history=[
            HumanMessage(
                content="عايز الساعة 5 يوم 1 أكتوبر مع Dr Mary على Prime Lase"
            )
        ],
        contract=contract,
    )
    payload = "\n".join(str(message.content) for message in messages)

    assert '"window_count":1' in payload
    assert "unit_0_window_0" not in payload
    assert "17:00" not in payload
    assert "2026-10-01" not in payload
    assert "Dr Mary" not in payload
    assert "Prime Lase" not in payload
    assert "Laser" not in payload


def test_invalid_model_draft_falls_back_without_legacy_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = [
        _present([_window("17:00", doctor="د. مريم")]),
        _present([_window("19:00", doctor="د. سارة")]),
    ]
    monkeypatch.setattr(
        availability_composer,
        "build_realtime_composer_model",
        lambda: object(),
    )
    monkeypatch.setattr(
        availability_composer,
        "model_label",
        lambda name: str(name),
    )
    monkeypatch.setattr(
        availability_composer,
        "invoke_with_model_chain",
        lambda **_kwargs: SimpleNamespace(
            value=AvailabilityComposerPresentationDraft(
                style="warm", presentation_mode="compact"
            ),
            model_name="test-model",
        ),
    )
    original_materialize = availability_composer._materialize_availability_composer_draft

    def invalid_materialize(contract, presentation):
        draft = original_materialize(contract, presentation)
        draft.units[0].window_refs = ["unit_0_window_99"]
        return draft

    monkeypatch.setattr(
        availability_composer,
        "_materialize_availability_composer_draft",
        invalid_materialize,
    )
    log_lines: list[str] = []
    monkeypatch.setattr(
        availability_composer.logger,
        "warning",
        lambda message, *args: log_lines.append(message % args),
    )
    monkeypatch.setattr(
        responder,
        "_deterministic_availability_guard_reply",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("legacy availability guard must be unreachable")
        ),
    )

    text, source = compose_v2_customer_reply(
        clinic_name="Linka Clinic",
        timezone_name="Africa/Cairo",
        local_now=NOW,
        history=[HumanMessage(content="إيه المتاح؟")],
        outcomes=outcomes,
    )

    assert source == "deterministic:availability-contract-fallback"
    assert "5 مساءً" in text
    assert any("validation_reason=invalid_window_refs" in line for line in log_lines)
    assert all("17:00" not in line for line in log_lines)
    assert all("إيه المتاح؟" not in line for line in log_lines)
    for banned in ("نطاق البحث", "النطاق اللي اتفحص", "تعذر", "validation", "fallback", "contract"):
        assert banned not in text


def test_grouped_availability_appends_missing_verified_visit_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        responder,
        "compose_availability_contract_reply",
        lambda **_kwargs: (
            "I found a time with Dr Mariam at 17:00 on Candela Gentle.",
            "availability-contract:test",
        ),
    )
    outcome = _with_visit_total(
        _present(
            [_window("17:00", doctor="Dr Mariam", device="Candela Gentle")],
            service="Underarm + Bikini",
        )
    )

    text, source = compose_v2_customer_reply(
        clinic_name="Linka Clinic",
        timezone_name="Africa/Cairo",
        local_now=NOW,
        history=[HumanMessage(content="Please book both services and show me the nearest time before confirming.")],
        outcomes=[outcome],
    )

    assert source == "availability-contract:test+deterministic:visit-total"
    assert "17:00" in text
    assert "1200 EGP" in text
    assert "Underarm + Bikini" in text


@pytest.mark.parametrize("currency", ["EGP", "\u062c\u0646\u064a\u0647"])
def test_grouped_availability_does_not_repeat_a_visible_verified_visit_total(
    monkeypatch: pytest.MonkeyPatch,
    currency: str,
) -> None:
    monkeypatch.setattr(
        responder,
        "compose_availability_contract_reply",
        lambda **_kwargs: (
            f"The total for Underarm + Bikini on Candela Gentle is 1,200 {currency}. "
            "I found a time with Dr Mariam at 17:00.",
            "availability-contract:test",
        ),
    )
    outcome = _with_visit_total(
        _present(
            [_window("17:00", doctor="Dr Mariam", device="Candela Gentle")],
            service="Underarm + Bikini",
        )
    )

    text, source = compose_v2_customer_reply(
        clinic_name="Linka Clinic",
        timezone_name="Africa/Cairo",
        local_now=NOW,
        history=[HumanMessage(content="Please book both services and show me the nearest time before confirming.")],
        outcomes=[outcome],
    )

    assert source == "availability-contract:test"
    assert text.count(f"1,200 {currency}") == 1


def test_valid_availability_path_never_calls_legacy_responder_or_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcome = _present([_window("17:00")])
    monkeypatch.setattr(
        availability_composer,
        "build_realtime_composer_model",
        lambda: (_ for _ in ()).throw(AssertionError("availability model must not be built")),
    )
    monkeypatch.setattr(
        availability_composer,
        "invoke_with_model_chain",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("availability model must not be invoked")),
    )
    monkeypatch.setattr(
        responder,
        "_build_responder_messages",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("legacy responder must be unreachable")
        ),
    )
    monkeypatch.setattr(
        responder,
        "_deterministic_availability_guard_reply",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("legacy availability guard must be unreachable")
        ),
    )

    text, source = compose_v2_customer_reply(
        clinic_name="Linka Clinic",
        timezone_name="Africa/Cairo",
        local_now=NOW,
        history=[HumanMessage(content="إيه المتاح؟")],
        outcomes=[outcome],
    )

    assert source == "deterministic:availability-contract-fastpath"
    assert "5 مساءً" in text



def test_single_unit_availability_fastpath_eliminates_provider_for_historical_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        availability_composer,
        "build_realtime_composer_model",
        lambda: (_ for _ in ()).throw(AssertionError("availability model must not be built")),
    )
    monkeypatch.setattr(
        availability_composer,
        "invoke_with_model_chain",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("availability model must not be invoked")),
    )

    paged_windows = [
        {**_window("17:00"), "start_local": f"2026-10-0{day}T17:00:00+03:00", "end_local": f"2026-10-0{day}T17:00:00+03:00"}
        for day in range(1, 6)
    ]
    paged_contract = build_customer_response_contract(
        [_present(paged_windows, checked_dates=[f"2026-10-0{day}" for day in range(1, 6)])]
    )
    _first_page, first_keys, _first_more = _paged_contract(
        paged_contract, shown_window_keys=None
    )
    cases = [
        (
            [HumanMessage(content="مين منهم متاح أقرب؟")],
            build_customer_response_contract([_present([_window("17:00", doctor="د. مريم")])]),
            {},
        ),
        (
            [HumanMessage(content="إيه أقرب معاد متاح؟")],
            paged_contract,
            {},
        ),
        (
            [HumanMessage(content="طب اللي بعده؟")],
            paged_contract,
            {"shown_window_keys": set(first_keys), "continuation": True},
        ),
        (
            [HumanMessage(content="إيه مواعيد Hydrafacial يوم 2026-10-01؟")],
            build_customer_response_contract([_present([_window("17:00")], service="Hydrafacial")]),
            {},
        ),
        (
            [HumanMessage(content="غيرت رأيي وعايز الليزر على Prime Lase، إيه المتاح؟")],
            build_customer_response_contract(
                [_present([_window("19:00", device="Prime Lase")], service="Laser")]
            ),
            {},
        ),
    ]

    for history, contract, kwargs in cases:
        text, source = availability_composer.compose_availability_contract_reply(
            history=history,
            contract=contract,
            reference_date=NOW.date(),
            **kwargs,
        )
        assert source == "deterministic:availability-contract-fastpath"
        assert text.strip()


def test_single_unit_availability_fastpath_preserves_english_and_package_device_truth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        availability_composer,
        "build_realtime_composer_model",
        lambda: (_ for _ in ()).throw(AssertionError("availability model must not be built")),
    )
    contract = build_customer_response_contract(
        [_present([_window("17:00", doctor="Dr Mariam", device="Prime Lase")], service="Underarm")]
    )

    text, source = availability_composer.compose_availability_contract_reply(
        history=[HumanMessage(content="What is available for my Prime package?")],
        contract=contract,
        reference_date=NOW.date(),
    )

    assert source == "deterministic:availability-contract-fastpath"
    assert "Prime Lase" in text
    assert "Candela" not in text
    assert "Dr Mariam" in text
    assert "5 PM" in text


def test_multi_unit_availability_retains_model_assisted_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    monkeypatch.setattr(availability_composer, "build_realtime_composer_model", lambda: object())
    monkeypatch.setattr(availability_composer, "model_label", lambda name: str(name))

    def fake_invoke(**_kwargs):
        calls.append(True)
        return SimpleNamespace(
            value=AvailabilityComposerPresentationDraft(style="warm", presentation_mode="compact"),
            model_name="test-model",
        )

    monkeypatch.setattr(availability_composer, "invoke_with_model_chain", fake_invoke)
    contract = build_customer_response_contract(
        [
            _present([_window("17:00", doctor="د. مريم")]),
            _present([_window("19:00", doctor="د. سارة")]),
        ]
    )

    text, source = availability_composer.compose_availability_contract_reply(
        history=[HumanMessage(content="قارنلي المواعيد")],
        contract=contract,
        reference_date=NOW.date(),
    )

    assert calls == [True]
    assert source == "availability-contract:test-model"
    assert "د. مريم" in text
    assert "د. سارة" in text


def test_mixed_availability_and_unsupported_family_preserves_verified_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = [
        _present([_window("17:00")]),
        TurnOutcome(
            status="answered",
            response_goal="answer_service",
            facts={"service_catalog": {"service": {"name": "Hydrafacial"}}},
        ),
    ]
    monkeypatch.setattr(
        responder,
        "build_realtime_composer_model",
        lambda: (_ for _ in ()).throw(
            AssertionError("mixed typed availability must not invoke the generic model")
        ),
    )

    text, source = compose_v2_customer_reply(
        clinic_name="Linka Clinic",
        timezone_name="Africa/Cairo",
        local_now=NOW,
        history=[HumanMessage(content="إيه المتاح وتفاصيل الخدمة؟")],
        outcomes=outcomes,
    )

    assert source == "deterministic:mixed-typed-contract"
    assert "5 مساء" in text
    assert "legacy" not in text

def test_fallback_preserves_all_windows_and_no_gap_expansion() -> None:
    contract = build_customer_response_contract(
        [_present([_window("17:00"), _window("19:00")])]
    )
    text = deterministic_availability_fallback(contract, arabic=True)

    assert "5 مساءً" in text
    assert "7 مساءً" in text
    assert "بدايات حجز من 5 مساءً لـ7 مساءً" not in text


def _with_canonical_availability_services(
    outcome: TurnOutcome,
    service_names: list[str],
) -> TurnOutcome:
    return TurnOutcome(
        status=outcome.status,
        response_goal=outcome.response_goal,
        facts={
            **outcome.facts,
            "canonical_service_names": service_names,
        },
    )


def test_group_without_combo_renders_full_canonical_identity_not_anchor_only() -> None:
    outcome = _with_canonical_availability_services(
        _present([_window("17:00")], service="Bikini"),
        ["Underarm", "Bikini"],
    )

    text = _render([outcome])

    assert "Underarm" in text
    assert "Bikini" in text
    assert "لخدمة Bikini" not in text


def test_unavailable_grouped_request_keeps_full_canonical_identity() -> None:
    outcome = _with_visit_total(
        _exact_miss(
            time="19:00",
            alternatives=[_window("20:00")],
            service="Bikini",
        )
    )

    text = _render([outcome])

    assert "Underarm" in text
    assert "Bikini" in text
    assert "لخدمة Bikini" not in text


def test_real_combo_renders_single_canonical_combo_without_atomic_expansion() -> None:
    outcome = _with_canonical_availability_services(
        _present([_window("17:00")], service="Laser Duo"),
        ["Laser Duo"],
    )

    text = _render([outcome])

    assert "Laser Duo" in text
    assert "Underarm" not in text
    assert "Bikini" not in text
