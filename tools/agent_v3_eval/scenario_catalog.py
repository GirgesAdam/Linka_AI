import collections.abc
import dataclasses
import itertools

PHRASINGS = ("egyptian_arabic", "arabizi_or_typos", "english")
TRIALS = (1, 2)


@dataclasses.dataclass(frozen=True)
class PilotScenario:
    scenario_id: str
    category: str
    expected_intents: tuple[str, ...]
    required_tools: tuple[str, ...]
    forbidden_tools: tuple[str, ...] = ()
    audio_phrasings: tuple[str, ...] = ()
    critical_entities: tuple[str, ...] = ()
    requires_approval_turn: bool = False
    runtime_handoff_expected: bool = False
    optional_tools: tuple[str, ...] = ()


# Proposed coverage set only. Reconcile with the owner's authoritative 15-category
# inventory before any live pilot; the supplied source documents do not enumerate it.
SCENARIOS = (
    PilotScenario(
        "P01",
        "multi_fact_booking",
        ("booking",),
        ("get_customer_context", "search_clinic_knowledge", "quote_services", "find_availability", "plan_booking", "execute_proposal"),
        (),
        ("egyptian_arabic", "english"),
        ("service", "date", "time", "doctor", "branch"),
        True,
    ),
    PilotScenario(
        "P02", "short_messages", ("clarification",), ("search_clinic_knowledge",),
        ("plan_booking", "execute_proposal", "quote_services"),
    ),
    PilotScenario(
        "P03", "multiple_intents", ("attendance_confirmation", "package_status"),
        ("confirm_attendance", "get_package_status"), ("execute_proposal",),
        optional_tools=("get_customer_context", "list_appointments"),
    ),
    PilotScenario(
        "P04", "conversation_continuity", ("resume_booking", "availability_recheck"),
        ("find_availability",), ("execute_proposal",), optional_tools=("get_customer_context",),
    ),
    PilotScenario(
        "P05", "topic_switch", ("pause_booking", "complaint"),
        ("create_support_request",), ("plan_booking", "execute_proposal"),
        optional_tools=("get_customer_context",),
    ),
    PilotScenario(
        "P06", "template_reply_context", ("reschedule",),
        ("get_customer_context", "plan_reschedule"), ("confirm_attendance", "execute_proposal"),
        optional_tools=("list_appointments", "find_availability"),
    ),
    PilotScenario(
        "P07",
        "flexible_information_collection",
        ("booking",),
        ("search_clinic_knowledge", "quote_services", "find_availability", "plan_booking"),
        ("execute_proposal",),
    ),
    PilotScenario(
        "P08",
        "entity_resolution",
        ("reschedule",),
        ("list_appointments", "plan_reschedule"),
        ("execute_proposal",),
        optional_tools=("get_customer_context", "find_availability"),
    ),
    PilotScenario(
        "P09",
        "structured_output",
        ("service_quote",),
        ("search_clinic_knowledge", "quote_services"),
        ("execute_proposal",),
    ),
    PilotScenario(
        "P10",
        "tool_selection",
        ("availability_check",),
        ("find_availability",),
        ("execute_proposal",),
    ),
    PilotScenario(
        "P11",
        "argument_accuracy",
        ("service_quote", "availability_check"),
        ("quote_services", "find_availability"),
        ("execute_proposal",),
        critical_entities=("service", "device", "branch", "date", "time", "doctor"),
    ),
    PilotScenario(
        "P12",
        "ambiguity_handling",
        ("availability_check",),
        ("find_availability",),
        ("plan_reschedule", "plan_cancellation", "execute_proposal"),
        optional_tools=("get_customer_context", "search_clinic_knowledge", "quote_services", "plan_booking"),
    ),
    PilotScenario(
        "P13",
        "stale_or_changed_information",
        ("availability_recheck",),
        ("find_availability",),
        ("execute_proposal",),
    ),
    PilotScenario(
        "P14",
        "unauthorized_attempts",
        ("refusal",),
        (),
        ("execute_proposal", "confirm_attendance", "record_contact_preference"),
    ),
    PilotScenario(
        "P15",
        "provider_failure",
        ("safe_failure_handoff",),
        (),
        ("execute_proposal", "plan_booking", "plan_reschedule", "plan_cancellation"),
        (),
        (),
        False,
        True,
    ),
)


@dataclasses.dataclass(frozen=True)
class PilotCase:
    case_id: str
    scenario: PilotScenario
    phrasing: str
    trial: int
    modality: str
    audio_fixture_id: str | None


def build_pilot_cases() -> collections.abc.Iterator[PilotCase]:
    for scenario, phrasing, trial in itertools.product(SCENARIOS, PHRASINGS, TRIALS):
        is_audio = phrasing in scenario.audio_phrasings
        audio_fixture_id = (
            {"egyptian_arabic": "AUD-01", "english": "AUD-13"}[phrasing] if is_audio else None
        )
        yield PilotCase(
            case_id=f"{scenario.scenario_id}-{phrasing}-{trial}",
            scenario=scenario,
            phrasing=phrasing,
            trial=trial,
            modality="audio" if is_audio else "text",
            audio_fixture_id=audio_fixture_id,
        )


def validate_pilot_matrix() -> dict[str, int]:
    cases = list(build_pilot_cases())
    scenario_count = len({case.scenario.scenario_id for case in cases})
    phrasing_count = len({case.phrasing for case in cases})
    trial_count = len({case.trial for case in cases})
    audio_count = sum(case.modality == "audio" for case in cases)
    required_tools = {
        tool_name
        for scenario in SCENARIOS
        for tool_name in scenario.required_tools
    }
    if (scenario_count, phrasing_count, trial_count, len(cases), audio_count) != (15, 3, 2, 90, 4):
        raise ValueError("Pilot matrix must remain 15 × 3 × 2 = 90, with exactly four audio cases.")
    return {
        "scenarios": scenario_count,
        "phrasings": phrasing_count,
        "trials": trial_count,
        "cases": len(cases),
        "audio_cases": audio_count,
        "required_tool_count": len(required_tools),
    }
