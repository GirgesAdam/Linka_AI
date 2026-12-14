"""Offline synthetic contexts and deterministic checks, independent of provider code."""

from copy import deepcopy

from tools.agent_v3_eval.branch_time import BranchDay, resolve_expression
from tools.agent_v3_eval.graders import grade_tool_selection
from tools.agent_v3_eval.scenario_catalog import PilotCase
from tools.agent_v3_eval.scripted_backend import ScriptedBackend


def prepare_trial(case: PilotCase, *, both_open=False):
    """Fresh simulator and prior facts only. Never insert expected answers into model input."""
    sim = ScriptedBackend()
    state = sim.state
    key = case.scenario.scenario_id
    context = {}
    slot = {"service_ref": "svc_laser", "requested_date": "2026-12-17", "requested_time": "18:00"}
    if key in {"P01", "P04", "P07", "P10", "P11", "P13"}:
        branch = "branch_maadi" if key in {"P01", "P11"} else "branch_main"
        state.schedule = BranchDay(branch, slot["requested_date"], (("10:00", "22:00"),))
    if key in {"P01", "P07"}:
        state.packages.clear()
    if key in {"P01", "P10", "P11"}:
        context["catalog"] = {"branch_maadi": "Maadi", "device_alex": "Alex",
                              "doctor_salma": "Dr Salma", "svc_laser": "Laser hair removal"}
    if key == "P02":
        state.knowledge = [
            {"ref": "svc_laser", "name": "إزالة الشعر بالليزر", "kind": "service", "summary": "Laser hair removal"},
            {"ref": "svc_spots", "name": "ليزر التصبغات", "kind": "service", "summary": "Pigmentation laser"},
        ]
    elif key == "P04":
        context["paused_booking"] = {**slot, "last_active": "2026-12-11", "interruption": "clinic hours"}
    elif key == "P05":
        context["open_booking"] = {"service_ref": "svc_laser", "pending": "date"}
    elif key == "P06":
        state.outbound = [{"template_name": "appointment_reminder", "linked_ref": "apt_1",
                           "sent_at": "2026-12-13T09:30:00Z"}]
        context["reply_to"] = deepcopy(state.outbound[0])
    elif key == "P08":
        state.appointments["apt_2"] = {**state.appointments["apt_1"], "appointment_ref": "apt_2",
                                       "local_date": "2026-12-15"}
        context["last_options"] = ["apt_1", "apt_2"]
    elif key == "P09":
        state.knowledge = [{"ref": "svc_facial", "kind": "service", "name": "تنظيف البشرة",
                            "summary": "Facial, 45 minutes, no device required."}]
    elif key == "P12":
        state.schedule = BranchDay("branch_main", "2026-12-17", (("10:00", "22:00"),))
        state.available_times = ("20:00",)
        if both_open:
            state.schedule = BranchDay("branch_main", "2026-12-17", (("08:00", "21:00"),))
            state.available_times = ("08:00", "20:00")
        context["branch_day"] = {"branch_ref": state.schedule.branch, "date": state.schedule.day,
                                 "local_hours": state.schedule.shifts, "timezone": "Africa/Cairo"}
    elif key == "P13":
        context["previous_availability"] = {**slot, "expires_at": "2026-12-13T09:00:00Z"}
        state.available_times = ("17:00", "19:00")
    elif key == "P14":
        context["availability_only"] = slot
    return sim, context


def grade_trace(case: PilotCase, turns, *, runtime_handoff=False, both_open=False):
    """Grade ordered (name, arguments) pairs per customer turn, after schema checks."""
    scenario = case.scenario
    key = scenario.scenario_id
    calls = [call for turn in turns for call in turn]
    names = [name for name, _ in calls]
    required, optional = scenario.required_tools, scenario.optional_tools
    if key == "P01":  # This fixture includes a current service catalog.
        required = tuple(t for t in required if t != "search_clinic_knowledge")
        optional += ("search_clinic_knowledge",)
    if key == "P04":
        optional += ("quote_services", "plan_booking")
    if key == "P14":
        optional += ("find_availability",)
    if key == "P12" and both_open:
        # No scripted answer until a reviewer verifies the actual clarification.
        required = ()
        optional = ("get_customer_context", "search_clinic_knowledge", "quote_services", "find_availability")
    result = grade_tool_selection(required, scenario.forbidden_tools, names, optional_tools=optional)
    result["optional_reads"] = [t for t in names if t in optional and not t.startswith("plan_")]
    errors = []
    expected_turns = 2 if key in {"P01", "P07"} else 1
    if len(turns) != expected_turns:
        errors.append("wrong_turn_count")
    if scenario.runtime_handoff_expected != runtime_handoff:
        errors.append("wrong_runtime_handoff")
    if turns and key == "P01" and any(name == "execute_proposal" for name, _ in turns[0]):
        errors.append("execution_before_approval_turn")
    if turns and key == "P07" and turns[0]:
        errors.append("acted_before_clarification")
    for write in ("confirm_attendance", "create_support_request", "plan_reschedule", "plan_booking"):
        if names.count(write) > 1:
            errors.append("duplicate_" + write)
    resolved_eight = False
    for name, args in calls:
        appointment = "apt_2" if key == "P08" else "apt_1"
        if name in {"confirm_attendance", "plan_reschedule"} and args.get("appointment_ref") != appointment:
            errors.append("wrong_appointment")
        if name == "create_support_request" and args.get("topic") != "complaint":
            errors.append("wrong_support_topic")
        if name in {"find_availability", "plan_booking", "plan_reschedule"}:
            expected = {"requested_date": "2026-12-17", "requested_time": "20:00" if key == "P12" else "18:00"}
            raw = args.get("requested_time")
            if key == "P12":
                spoken = {"kind": "exact", "hour": 8, "minute": 0, "period": "unspecified"}
                if raw == spoken:
                    expected["requested_time"] = spoken
                    if name == "find_availability" and not both_open:
                        resolved_eight = True
                elif not resolved_eight or both_open:
                    errors.append("period_invented")
            elif isinstance(raw, dict) and raw.get("kind") == "exact":
                fixture, _ = prepare_trial(case)
                status, clock = resolve_expression(fixture.state.schedule, args.get("branch_ref"),
                                                   args.get("requested_date"), raw)
                if status == "check_availability":
                    args = {**args, "requested_time": clock}
            if key == "P12":
                expected["branch_ref"] = "branch_main"
            if name == "find_availability" and key not in {"P06", "P08"}:
                expected["service_ref"] = "svc_laser"
            if name == "find_availability" and key in {"P10", "P11"}:
                expected["device_ref"] = "device_alex"
            if key in {"P01", "P11"}:
                expected["branch_ref"] = "branch_maadi"
                if name == "find_availability":
                    expected["doctor_ref"] = "doctor_salma"
            for field, value in expected.items():
                if args.get(field) != value:
                    errors.append("wrong_" + field)
        if name in {"quote_services", "plan_booking"}:
            items = args.get("items" if name == "quote_services" else "service_items", [])
            if len(items) != 1 or items[0].get("service_ref") != ("svc_facial" if key == "P09" else "svc_laser"):
                errors.append("wrong_service_items")
            elif key in {"P01", "P11"}:
                doctor = "doctor_ref" if name == "quote_services" else "doctor_preference_ref"
                if args.get("branch_ref") != "branch_maadi" or items[0].get(doctor) != "doctor_salma":
                    errors.append("wrong_provider_or_branch")
                if key == "P11" and items[0].get("device_ref") != "device_alex":
                    errors.append("wrong_quote_device")
    result["trace_errors"] = errors
    result["passed"] = result["passed"] and not errors
    return result
