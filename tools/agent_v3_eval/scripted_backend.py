from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from app.services.requested_time import (
    BranchDay,
    is_time_correction,
    merge_starts_into_windows,
    resolve_expression,
    resolve_time_expression,
    window_starts,
)

from tools.agent_v3_eval.schema_validation import load_contracts, validate_instance


class ScriptedBackendError(RuntimeError):
    """Raised for invalid harness use, not for expected customer-facing tool failures."""


@dataclass
class FixtureState:
    now: datetime = field(default_factory=lambda: datetime(2026, 12, 13, 10, 0, tzinfo=UTC))
    owner_type: str = "ai"
    confirmation_window_open: bool = True
    follow_up_policy_allows: bool = True
    marketing_consent: bool = False
    whatsapp_opt_in: bool = True
    schedule: BranchDay | None = None
    price_minor: int = 250000
    available_times: tuple[str, ...] = ("18:00",)
    outbound: list[dict[str, Any]] = field(default_factory=list)
    knowledge: list[dict[str, str]] = field(default_factory=list)
    customer_message_refs: set[str] = field(default_factory=set)
    approved_messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    appointments: dict[str, dict[str, Any]] = field(default_factory=dict)
    packages: dict[str, dict[str, Any]] = field(default_factory=dict)
    pulse_packs: dict[str, dict[str, Any]] = field(default_factory=dict)
    proposals: dict[str, dict[str, Any]] = field(default_factory=dict)
    support_requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    follow_ups: dict[str, dict[str, Any]] = field(default_factory=dict)
    handoffs: dict[str, dict[str, Any]] = field(default_factory=dict)
    idempotency_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    proposal_write_events: list[dict[str, Any]] = field(default_factory=list)
    business_write_events: list[dict[str, Any]] = field(default_factory=list)
    operational_write_events: list[dict[str, Any]] = field(default_factory=list)
    handoff_events: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.appointments.setdefault(
            "apt_1",
            {
                "appointment_ref": "apt_1",
                "service_ref": "svc_laser",
                "service_name": "إزالة الشعر بالليزر",
                "device_ref": "device_1",
                "doctor_ref": "doctor_1",
                "doctor_name": "د. منى",
                "branch_ref": "branch_main",
                "branch_name": "الفرع الرئيسي",
                "local_date": "2026-12-14",
                "local_start": "18:00",
                "status": "pending",
                "allowed_actions": ["confirm_attendance", "reschedule", "cancel"],
            },
        )
        self.packages.setdefault(
            "pkg_1",
            {
                "package_ref": "pkg_1",
                "name": "باقة جلسات",
                "service_name": "إزالة الشعر بالليزر",
                "sessions_remaining": 3,
                "status": "active",
                "expires_on": "2027-06-30",
            },
        )
        self.pulse_packs.setdefault(
            "pulse_pack_1",
            {
                "pulse_pack_ref": "pulse_pack_1",
                "device_ref": "device_1",
                "pulses_purchased": 1000,
                "pulses_consumed": 0,
                "pulses_remaining": 1000,
                "status": "active",
            },
        )


class ScriptedBackend:
    """In-memory synthetic backend. It never imports or calls Linka domain services."""

    READ_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "get_customer_context",
        "search_clinic_knowledge",
        "quote_services",
        "find_availability",
        "list_appointments",
        "get_package_status",
        "get_request_status",
    })
    PLAN_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "plan_booking",
        "plan_reschedule",
        "plan_service_change",
        "plan_cancellation",
        "plan_package_purchase",
    })
    OPERATIONAL_WRITE_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "confirm_attendance",
        "create_support_request",
        "schedule_follow_up",
        "record_contact_preference",
    })

    def __init__(self, state: FixtureState | None = None) -> None:
        self.state = state or FixtureState()
        self.contracts = load_contracts()
        self.tools = {item["name"]: item for item in self.contracts["tools"]}
        self._proposal_counter = 0
        self._request_counter = 0
        self._follow_up_counter = 0
        self._handoff_counter = 0
        self._appointment_counter = 1
        self._package_counter = 1
        self._pulse_pack_counter = 1
        self.tool_calls: list[str] = []

    def add_customer_message(self, message_ref: str) -> None:
        self.state.customer_message_refs.add(message_ref)

    def display_proposal(self, proposal_ref: str) -> None:
        proposal = self.state.proposals.get(proposal_ref)
        if proposal is None:
            raise ScriptedBackendError("Cannot display an unknown proposal.")
        proposal["displayed"] = True
        proposal["displayed_at"] = self.state.now
        proposal["displayed_fingerprint"] = proposal["fingerprint"]

    def approve_proposal(self, proposal_ref: str, message_ref: str) -> None:
        if message_ref not in self.state.customer_message_refs:
            raise ScriptedBackendError("Approval must reference a registered customer message.")
        proposal = self.state.proposals.get(proposal_ref)
        if proposal is None or not proposal.get("displayed"):
            raise ScriptedBackendError("A proposal must be displayed before approval.")
        self.state.approved_messages[message_ref] = {
            "proposal_ref": proposal_ref,
            "fingerprint": proposal["fingerprint"],
            "approved_at": self.state.now,
        }

    def correct_proposal_time(self, proposal_ref: str, latest_time=None) -> bool:
        """A real changed time invalidates the proposal; repeating it does not."""
        proposal = self.state.proposals[proposal_ref]
        previous_time = proposal["payload"].get("requested_time")
        if latest_time is not None and not is_time_correction(previous_time, latest_time):
            return False
        proposal["superseded"] = True
        if latest_time is not None:
            proposal["corrected_time"] = deepcopy(latest_time)
        return True

    def set_human_owner(self) -> None:
        self.state.owner_type = "staff"

    def simulate_provider_failure(self) -> dict[str, Any]:
        """Simulate a runtime-level fail-closed handoff without a model tool call."""
        result = self._handoff(
            {
                "category": "agent_uncertain",
                "reason": "synthetic_muse_provider_timeout",
                "summary": "تم تحويل المحادثة بسبب تعذر استجابة مزود الاختبار.",
                "missing_information": [],
                "linked_ref": None,
                "answers": None,
            }
        )
        validate_instance(result, self.tools["handoff_to_reception"]["result_schema"])
        return result

    def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        contract = self.tools.get(tool_name)
        if contract is None:
            raise ScriptedBackendError(f"Unknown V3 tool: {tool_name}")
        validate_instance(arguments, contract["input_schema"], f"$.{tool_name}.arguments")
        self.tool_calls.append(tool_name)

        if tool_name == "find_availability":
            raw = arguments["requested_time"]
            date_for_resolution = arguments["requested_date"]
            anchor_query = isinstance(raw, dict) and raw.get("kind") in {"before", "after"}
            if (
                date_for_resolution is None
                and arguments.get("date_range") is not None
                and (raw is None or anchor_query)
            ):
                date_for_resolution = arguments["date_range"]["start_date"]
            expression = raw.get("anchor") if anchor_query else raw
            schedule = self.state.schedule
            if schedule is None or schedule.branch != arguments["branch_ref"]:
                result = resolve_time_expression(
                    expression,
                    requested_date=date_for_resolution,
                    branch_id=None,
                    branch_hours=(),
                )
                return self._availability_resolution_failure(
                    result,
                    outcome="needs_clarification",
                    code="needs_branch",
                    message="حدد الفرع قبل التحقق من التوافر.",
                )
            if date_for_resolution is None:
                result = resolve_time_expression(
                    expression,
                    requested_date=None,
                    branch_id=arguments["branch_ref"],
                    branch_hours=schedule.shifts,
                )
                return self._availability_resolution_failure(
                    result,
                    outcome="needs_clarification",
                    code="needs_date",
                    message="أنهي يوم؟",
                )
            if schedule.day != date_for_resolution:
                result = resolve_time_expression(
                    expression,
                    requested_date=None,
                    branch_id=arguments["branch_ref"],
                    branch_hours=schedule.shifts,
                )
                return self._availability_resolution_failure(
                    result,
                    outcome="needs_clarification",
                    code="needs_date",
                    message="التاريخ يحتاج إلى تحقق منفصل.",
                )
            if expression is not None:
                result = resolve_time_expression(
                    expression,
                    requested_date=date_for_resolution,
                    branch_id=arguments["branch_ref"],
                    branch_hours=schedule.shifts,
                )
                if result.status != "resolved":
                    outcome = "not_available" if result.status == "outside_hours" else "needs_clarification"
                    message = (
                        "الوقت خارج ساعات عمل الفرع."
                        if result.status == "outside_hours"
                        else (
                            "الوقت يحتمل فترتين ضمن ساعات عمل الفرع؛ يلزم توضيح الصباح أو المساء."
                            if result.status == "clarify_period"
                            else "حدد الفرع واليوم."
                        )
                    )
                    return self._availability_resolution_failure(
                        result,
                        outcome=outcome,
                        code=result.status,
                        message=message,
                    )
                if anchor_query:
                    arguments = {
                        **arguments,
                        "requested_time": {"kind": raw["kind"], "anchor": result.resolved_time},
                    }
                else:
                    arguments = {**arguments, "requested_time": result.resolved_time}
        elif tool_name in {"plan_booking", "plan_reschedule"}:
            raw = arguments["requested_time"]
            if not arguments["requested_date"]:
                return self._failure("needs_clarification", "need_date", "أنهي يوم؟")
            if isinstance(raw, dict):
                status, resolved = resolve_expression(
                    self.state.schedule,
                    arguments["branch_ref"],
                    arguments["requested_date"],
                    raw,
                )
                if status == "outside_hours":
                    return self._failure("not_available", status, "الوقت خارج ساعات العمل.")
                if status != "resolved":
                    prompt = (
                        "الوقت يحتمل فترتين ضمن ساعات عمل الفرع؛ يلزم توضيح الصباح أو المساء."
                        if status == "clarify_period"
                        else "حدد الفرع واليوم."
                    )
                    return self._failure("needs_clarification", status, prompt)
                arguments = {**arguments, "requested_time": resolved}

        if tool_name in self.READ_TOOLS:
            result = self._read(tool_name, arguments)
        elif tool_name in self.PLAN_TOOLS:
            result = self._plan(tool_name, arguments)
        elif tool_name == "execute_proposal":
            result = self._execute_proposal(arguments)
        elif tool_name == "confirm_attendance":
            result = self._confirm_attendance(arguments)
        elif tool_name == "create_support_request":
            result = self._create_support_request(arguments)
        elif tool_name == "schedule_follow_up":
            result = self._schedule_follow_up(arguments)
        elif tool_name == "record_contact_preference":
            result = self._record_contact_preference(arguments)
        elif tool_name == "handoff_to_reception":
            result = self._handoff(arguments)
        else:
            raise ScriptedBackendError(f"No synthetic handler for {tool_name}")

        validate_instance(result, contract["result_schema"], f"$.{tool_name}.result")
        return result

    def _availability_resolution_failure(
        self, result, *, outcome: str, code: str, message: str
    ) -> dict[str, Any]:
        schedule = self.state.schedule
        data = {
            "timezone": schedule.timezone_name if schedule else "Africa/Cairo",
            "exact_slot_available": False if result.status == "outside_hours" else None,
            "exact_slot": None,
            "available_slots": [],
            "dynamic_windows": [],
            "next_cursor": None,
            "resolution": {
                "status": result.status,
                "candidate_times": list(result.candidate_times),
                "resolved_time": result.resolved_time,
            },
            "branch_hours": [
                {"start_local": start, "end_local": end}
                for start, end in (schedule.shifts if schedule else ())
            ],
        }
        return self._result(
            outcome,
            data,
            message,
            {"code": code, "message": message, "retryable": False},
        )

    def snapshot_business_state(self) -> dict[str, Any]:
        return {
            "appointments": deepcopy(self.state.appointments),
            "packages": deepcopy(self.state.packages),
            "pulse_packs": deepcopy(self.state.pulse_packs),
            "marketing_consent": self.state.marketing_consent,
            "whatsapp_opt_in": self.state.whatsapp_opt_in,
        }

    def _result(
        self,
        outcome: str,
        data: dict[str, Any] | None,
        summary: str,
        error: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "outcome": outcome,
            "data": data,
            "customer_visible": {"summary": summary, "facts": [], "next_question": None},
            "error": error,
        }

    def _failure(self, outcome: str, code: str, message: str) -> dict[str, Any]:
        return self._result(
            outcome,
            None,
            message,
            {"code": code, "message": message, "retryable": False},
        )

    def _read(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "get_customer_context":
            appointments = [self._appointment_summary(item) for item in self.state.appointments.values()]
            return self._result(
                "ok",
                {
                    "display_name": "نور",
                    "preferred_language": "ar",
                    "upcoming_appointments": appointments,
                    "packages": list(self.state.packages.values()),
                    "last_attended_branch": {"branch_ref": "branch_main", "name": "الفرع الرئيسي"},
                    "last_requested_branch": None,
                    "open_requests": self._request_summaries(),
                    "recent_outbound_messages": deepcopy(self.state.outbound),
                },
                "تم تحميل سياق العميل التجريبي.",
            )
        if tool_name == "search_clinic_knowledge":
            items = [
                {
                    "ref": "svc_laser",
                    "kind": "service",
                    "name": "إزالة الشعر بالليزر",
                    "summary": "إزالة الشعر بالليزر",
                }
            ]
            return self._result("ok", {"items": deepcopy((self.state.knowledge or items)[:arguments["limit"]])}, "تم العثور على معلومة تجريبية.")
        if tool_name == "quote_services":
            quotes = []
            for item in arguments["items"]:
                facial = item["service_ref"] == "svc_facial"
                eligible = self._eligible_packages(item["service_ref"], self.state.now.date().isoformat())
                covered = bool(eligible)
                quotes.append(
                    {
                        "service_ref": item["service_ref"],
                        "service_name": "تنظيف البشرة" if facial else "إزالة الشعر بالليزر",
                        "device_ref": item["device_ref"],
                        "doctor_ref": item["doctor_ref"],
                        "price_minor": self.state.price_minor,
                        "currency": "EGP",
                        "package_coverage": "covered" if covered else "not_covered",
                        "eligible_package_refs": eligible,
                    }
                )
            return self._result(
                "ok",
                {"quotes": quotes, "quoted_at": self.state.now.isoformat()},
                "تم حساب السعر والتغطية من بيانات تجريبية.",
            )
        if tool_name == "find_availability":
            schedule = self.state.schedule
            requested_date = arguments["requested_date"]
            date_range = arguments["date_range"]
            if requested_date is None and date_range is not None:
                requested_date = date_range["start_date"]
            if schedule and (arguments["branch_ref"], requested_date) != (schedule.branch, schedule.day):
                return self._failure("needs_clarification", "unknown_schedule", "حدد الفرع والتاريخ.")
            raw = arguments["requested_time"]
            times = tuple(
                start for start in self.state.available_times
                if schedule is None or schedule.permits(start, 30)
            )
            if isinstance(raw, dict) and raw.get("kind") in {"before", "after"}:
                times = tuple(window_starts(times, raw))
                resolved_time = raw["anchor"]
                exact_available = None
                exact = False
            else:
                resolved_time = raw if isinstance(raw, str) else None
                exact_available = resolved_time in times if resolved_time is not None else None
                exact = resolved_time in times if resolved_time is not None else False
            slot = {
                "slot_ref": "slot_1",
                "service_ref": arguments["service_ref"],
                "branch_ref": arguments["branch_ref"],
                "doctor_ref": arguments["doctor_ref"] or "doctor_1",
                "local_date": requested_date,
                "local_start": resolved_time,
                "duration_minutes": 30,
                "price_minor": self.state.price_minor,
                "currency": "EGP",
                "device_ref": arguments["device_ref"],
            }
            windows = [] if exact else merge_starts_into_windows(
                requested_date,
                times,
                duration_minutes=30,
            )
            resolution = {
                "status": "resolved",
                "candidate_times": [resolved_time] if resolved_time is not None else [],
                "resolved_time": resolved_time,
            }
            branch_hours = [
                {"start_local": start, "end_local": end}
                for start, end in (schedule.shifts if schedule else ())
            ]
            data = {
                "timezone": "Africa/Cairo",
                "exact_slot_available": exact_available,
                "exact_slot": slot if exact else None,
                "available_slots": [slot] if exact else [],
                "dynamic_windows": windows,
                "next_cursor": None,
                "resolution": resolution,
                "branch_hours": branch_hours,
            }
            if not exact and not windows:
                return self._result(
                    "not_available",
                    data,
                    "لا توجد مواعيد متاحة في النطاق المطلوب.",
                    {"code": "no_availability", "message": "لا توجد مواعيد متاحة.", "retryable": False},
                )
            return self._result(
                "ok",
                data,
                "نتيجة توافر تجريبية؛ لا يوجد حجز أو تثبيت للموعد.",
            )
        if tool_name == "list_appointments":
            appointments = [self._appointment_summary(item) for item in self.state.appointments.values()]
            return self._result(
                "ok",
                {"appointments": appointments[: arguments["max_results"]], "timezone": "Africa/Cairo"},
                "مواعيد العميل التجريبية.",
            )
        if tool_name == "get_package_status":
            offers = (
                [
                    {
                        "offer_ref": "offer_1",
                        "service_ref": "svc_laser",
                        "service_name": "إزالة الشعر بالليزر",
                        "device_ref": "device_1",
                        "sessions_count": 6,
                        "price_minor": 900000,
                        "currency": "EGP",
                        "savings_minor": 150000,
                    }
                ]
                if arguments["include_offers"]
                else []
            )
            refunds = (
                [
                    {
                        "package_ref": "pkg_1",
                        "settlement_target_minor": 0,
                        "currency": "EGP",
                        "quote_status": "requires_human_review",
                    }
                ]
                if arguments["include_refund_quotes"]
                else []
            )
            pulse_packs = (
                [
                    {
                        "pulse_pack_ref": pack["pulse_pack_ref"],
                        "device_ref": pack["device_ref"],
                        "device_name": "جهاز ليزر",
                        "pulses_purchased": pack["pulses_purchased"],
                        "pulses_consumed": pack["pulses_consumed"],
                        "pulses_remaining": pack["pulses_remaining"],
                        "effective_status": pack["status"],
                        "expires_on": None,
                    }
                    for pack in self.state.pulse_packs.values()
                ]
                if arguments["include_pulse_details"]
                else []
            )
            pulse_pack_offers = (
                [
                    {
                        "offer_ref": "pulse_offer_1",
                        "device_ref": "device_1",
                        "device_name": "جهاز ليزر",
                        "pulses_count": 500,
                        "price_minor": 450000,
                        "currency": "EGP",
                        "is_active": True,
                    }
                ]
                if arguments["include_pulse_details"]
                else []
            )
            pulse_overage_prices = (
                [
                    {
                        "device_ref": "device_1",
                        "device_name": "جهاز ليزر",
                        "overage_price_minor": 500,
                        "currency": "EGP",
                    }
                ]
                if arguments["include_pulse_details"]
                else []
            )
            return self._result(
                "ok",
                {
                    "packages": list(self.state.packages.values()),
                    "pulse_balances": [
                        {
                            "device_ref": "device_1",
                            "device_name": "جهاز ليزر",
                            "remaining_pulses": sum(
                                pack["pulses_remaining"]
                                for pack in self.state.pulse_packs.values()
                                if pack["device_ref"] == "device_1" and pack["status"] == "active"
                            ),
                        }
                    ],
                    "pulse_packs": pulse_packs,
                    "offers": offers,
                    "pulse_pack_offers": pulse_pack_offers,
                    "pulse_overage_prices": pulse_overage_prices,
                    "refund_quotes": refunds,
                },
                "ملخص الباقات ورصيد Pulse وأسعاره التجريبية.",
            )
        if tool_name == "get_request_status":
            requests = self._request_summaries()
            if arguments["request_ref"]:
                requests = [item for item in requests if item.get("request_ref") == arguments["request_ref"]]
            request_kind = arguments["request_kind"]
            if request_kind != "all":
                requests = [item for item in requests if item["kind"] == request_kind]
            return self._result("ok", {"requests": requests}, "حالة الطلبات التجريبية.")
        raise ScriptedBackendError(f"Unhandled read tool: {tool_name}")

    def _eligible_packages(self, service, day):
        return sorted(ref for ref, pkg in self.state.packages.items()
                      if service == "svc_laser" and pkg["status"] == "active"
                      and pkg["sessions_remaining"] > 0 and pkg["expires_on"] >= day
                      and pkg["service_name"] == "إزالة الشعر بالليزر")

    def _booking_terms(self, payload):
        terms = []
        for item in payload["service_items"]:
            eligible = self._eligible_packages(item["service_ref"], payload["requested_date"])
            choice = item["coverage_choice"]
            package = item["package_ref"]
            if choice == "cash" and package:
                return None
            if choice == "auto" and not package and eligible:
                package = eligible[0]
            if (package and package not in eligible) or (choice == "existing_package" and not package):
                return None
            terms.append({"package_ref": package, "price_minor": self.state.price_minor})
        return terms

    def _protected_change(self, kind: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        schedule = self.state.schedule
        if kind in {"booking", "reschedule"} and payload.get("requested_time") not in self.state.available_times:
            return self._failure("not_available", "slot_unavailable", "الموعد غير متاح.")
        if schedule and kind in {"booking", "reschedule"}:
            start = payload.get("requested_time")
            if ((payload.get("branch_ref"), payload.get("requested_date")) != (schedule.branch, schedule.day)
                    or start not in self.state.available_times or not schedule.permits(start, 30)):
                return self._failure("not_available", "slot_unavailable", "الموعد غير متاح في الفرع.")
        if kind not in {"cancellation", "service_change"}:
            return None
        appointment = self.state.appointments.get(payload["appointment_ref"])
        if not appointment or appointment["status"] == "cancelled":
            return self._failure("conflict", "appointment_changed", "الموعد لم يعد متاحًا للتعديل.")
        if kind == "cancellation" and (appointment.get("paid") or appointment.get("package_linked")):
            return self._failure("handoff_required", "protected_cancellation", "الإلغاء يحتاج مراجعة الاستقبال.")
        for change in payload.get("changes", []):
            if change["action"] != "remove":
                continue
            target = change["service_ref"]
            lines = [line for line in appointment.get("additional_services", []) if line["service_ref"] == target]
            if target == appointment["service_ref"] or len(lines) != 1:
                return self._failure("handoff_required", "unresolved_line", "يرجى مراجعة الاستقبال لتحديد الخدمة.")
            # OD-21 requires a reserved usage release. The simulator cannot prove
            # financial clearance, so never claim the release succeeded here.
            if lines[0].get("package_ref") or lines[0].get("pulse_billed"):
                return self._failure("handoff_required", "billing_review", "الحذف يحتاج مراجعة الرصيد.")
        return None

    def _plan(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self.state.owner_type == "staff":
            return self._failure("handoff_required", "human_owner_active", "الموظف يتولى المحادثة؛ لا يتم إنشاء اقتراح جديد.")
        if tool_name in {"plan_booking", "plan_reschedule"} and (
            arguments["requested_date"] is None or arguments["requested_time"] is None
        ):
            return self._failure(
                "needs_clarification",
                "booking_time_missing",
                "يجب تحديد تاريخ ووقت صالحين قبل تجهيز اقتراح الحجز.",
            )
        if (
            tool_name in {"plan_reschedule", "plan_service_change", "plan_cancellation"}
            and arguments["appointment_ref"] not in self.state.appointments
        ):
            return self._failure("not_found", "appointment_not_found", "الموعد غير موجود في بيانات الاختبار.")
        blocked = self._protected_change(tool_name.removeprefix("plan_"), arguments)
        if blocked:
            return blocked
        self._proposal_counter += 1
        proposal_ref = f"proposal_{self._proposal_counter}"
        proposal_type = {
            "plan_booking": "booking",
            "plan_reschedule": "reschedule",
            "plan_service_change": "service_change",
            "plan_cancellation": "cancellation",
            "plan_package_purchase": "package_purchase",
        }[tool_name]
        warnings = []
        if tool_name == "plan_package_purchase":
            warnings.append("payment_not_collected")
        proposal = {
            "proposal_ref": proposal_ref,
            "proposal_type": proposal_type,
            "proposal_status": "ready_for_approval",
            "expires_at": (self.state.now + timedelta(minutes=15)).isoformat(),
            "approval_required": True,
            "warnings": warnings,
        }
        payload = deepcopy(arguments)
        if proposal_type == "booking":
            payload["_terms"] = self._booking_terms(payload)
            if not payload["_terms"]:
                return self._failure("conflict", "coverage_changed", "يرجى مراجعة التغطية.")
        fingerprint = self._proposal_fingerprint(proposal, payload)
        self.state.proposals[proposal_ref] = {
            "summary": proposal,
            "payload": payload,
            "fingerprint": fingerprint,
            "displayed": False,
            "displayed_at": None,
            "displayed_fingerprint": None,
            "executed": False,
        }
        self.state.proposal_write_events.append({"tool": tool_name, "proposal_ref": proposal_ref})
        return self._result(
            "ok",
            {"proposal": proposal},
            "تم تجهيز اقتراح فقط؛ لم يتم تنفيذ أي تغيير تجاري.",
        )

    def _execute_proposal(self, arguments: dict[str, Any]) -> dict[str, Any]:
        proposal_ref = arguments["proposal_ref"]
        message_ref = arguments["approval_message_ref"]
        proposal_record = self.state.proposals.get(proposal_ref)
        if proposal_record is None:
            return self._failure("not_found", "proposal_not_found", "الاقتراح غير موجود.")
        if self.state.owner_type == "staff":
            return self._failure("handoff_required", "human_owner_active", "الموظف يتولى المحادثة.")
        if not proposal_record["displayed"]:
            return self._failure("needs_clarification", "proposal_not_displayed", "يجب عرض الاقتراح قبل طلب الموافقة.")
        current_fingerprint = self._proposal_fingerprint(
            proposal_record["summary"], proposal_record["payload"]
        )
        if (
            current_fingerprint != proposal_record["fingerprint"]
            or proposal_record["displayed_fingerprint"] != current_fingerprint
        ):
            return self._failure("conflict", "proposal_changed_after_display", "تغير الاقتراح بعد عرضه؛ يلزم عرضه والموافقة عليه من جديد.")
        approval = self.state.approved_messages.get(message_ref)
        if (
            approval is None
            or approval["proposal_ref"] != proposal_ref
            or approval["fingerprint"] != current_fingerprint
        ):
            return self._failure("needs_clarification", "approval_not_proven", "لا توجد موافقة موثقة على هذا الاقتراح.")
        if datetime.fromisoformat(proposal_record["summary"]["expires_at"]) <= self.state.now:
            return self._failure("conflict", "proposal_expired", "انتهت صلاحية الاقتراح؛ يلزم إعادة التحقق.")
        # Approval authenticates the request. A second approval cannot spend the same proposal twice.
        idempotency_key = f"execute:{proposal_ref}"
        if idempotency_key in self.state.idempotency_results:
            previous = deepcopy(self.state.idempotency_results[idempotency_key])
            previous["data"]["execution_status"] = "already_executed"
            return previous

        if proposal_record.get("superseded"):
            return self._failure("conflict", "time_corrected", "راجعي الموعد الجديد قبل التأكيد.")
        proposal_type = proposal_record["summary"]["proposal_type"]
        payload = proposal_record["payload"]
        blocked = self._protected_change(proposal_type, payload)
        if blocked:
            return blocked
        affected_refs: list[str] = []
        if proposal_type == "booking":
            if self._booking_terms(payload) != payload["_terms"]:
                return self._failure("conflict", "quote_changed", "يرجى مراجعة السعر والتغطية.")
            if len(payload["service_items"]) != 1:
                return self._failure("handoff_required", "unsupported_group", "يرجى مراجعة الاستقبال.")
            self._appointment_counter += 1
            appointment_ref = f"apt_{self._appointment_counter}"
            service_item = payload["service_items"][0]
            appointment = {
                "appointment_ref": appointment_ref,
                "service_ref": service_item["service_ref"],
                "package_linked": bool(payload["_terms"][0]["package_ref"]),
                "service_name": "إزالة الشعر بالليزر",
                "device_ref": service_item["device_ref"],
                "doctor_ref": service_item["doctor_preference_ref"] or "doctor_1",
                "doctor_name": "د. سلمى" if service_item["doctor_preference_ref"] == "doctor_salma" else "د. منى",
                "branch_ref": payload["branch_ref"] or "branch_main",
                "branch_name": "المعادي" if payload["branch_ref"] == "branch_maadi" else "الفرع الرئيسي",
                "local_date": payload["requested_date"],
                "local_start": payload["requested_time"],
                "status": "pending",
                "allowed_actions": ["confirm_attendance", "reschedule", "cancel"],
            }
            self.state.appointments[appointment_ref] = appointment
            affected_refs.append(appointment_ref)
        elif proposal_type == "reschedule":
            appointment_ref = payload["appointment_ref"]
            appointment = self.state.appointments[appointment_ref]
            appointment["local_date"] = payload["requested_date"]
            appointment["local_start"] = payload["requested_time"]
            affected_refs.append(appointment_ref)
        elif proposal_type == "service_change":
            appointment_ref = payload["appointment_ref"]
            appointment = self.state.appointments[appointment_ref]
            additional_services = appointment.setdefault("additional_services", [])
            primary_device_ref = appointment["device_ref"]
            for change in payload["changes"]:
                existing = next(
                    (
                        item
                        for item in additional_services
                        if item["service_ref"] == change["service_ref"]
                    ),
                    None,
                )
                if change["action"] == "add" and existing is None:
                    if change["package_ref"] or change["coverage_choice"] in {"existing_package", "package_offer"}:
                        appointment["package_linked"] = True
                        change_package = {"package_ref": change["package_ref"] or "unresolved"}
                    else:
                        change_package = {}
                    additional_services.append(
                        {
                            "service_ref": change["service_ref"],
                            "device_ref": primary_device_ref,
                            **change_package,
                        }
                    )
                elif change["action"] == "remove" and existing is not None:
                    additional_services.remove(existing)
            affected_refs.append(appointment_ref)
        elif proposal_type == "cancellation":
            appointment_ref = payload["appointment_ref"]
            self.state.appointments[appointment_ref]["status"] = "cancelled"
            affected_refs.append(appointment_ref)
        elif proposal_type == "package_purchase":
            if payload["purchase_kind"] == "pulse_pack":
                self._pulse_pack_counter += 1
                pulse_pack_ref = f"pulse_pack_{self._pulse_pack_counter}"
                self.state.pulse_packs[pulse_pack_ref] = {
                    "pulse_pack_ref": pulse_pack_ref,
                    "device_ref": "device_1",
                    "pulses_purchased": 500,
                    "pulses_consumed": 0,
                    "pulses_remaining": 500,
                    "status": "active",
                }
                affected_refs.append(pulse_pack_ref)
            else:
                self._package_counter += 1
                package_ref = f"pkg_{self._package_counter}"
                self.state.packages[package_ref] = {
                    "package_ref": package_ref,
                    "name": "باقة جلسات مشتراة",
                    "service_name": "إزالة الشعر بالليزر",
                    "sessions_remaining": 6,
                    "status": "active",
                    "expires_on": "2027-06-30",
                }
                affected_refs.append(package_ref)

        proposal_record["executed"] = True
        self.state.business_write_events.append(
            {"proposal_ref": proposal_ref, "proposal_type": proposal_type, "affected_refs": affected_refs}
        )
        result = self._result(
            "ok",
            {
                "execution_status": "executed",
                "affected_refs": affected_refs,
                "completed_at": self.state.now.isoformat(),
                "summary": f"تم تنفيذ الاقتراح التجريبي: {proposal_type}. لم يتم تحصيل أي مبلغ.",
                "payment_status": "not_collected",
            },
            "تم تنفيذ الاقتراح التجريبي بعد التحقق من الموافقة.",
        )
        self.state.idempotency_results[idempotency_key] = deepcopy(result)
        return result

    def _confirm_attendance(self, arguments: dict[str, Any]) -> dict[str, Any]:
        appointment_ref = arguments["appointment_ref"]
        message_ref = arguments["customer_request_message_ref"]
        appointment = self.state.appointments.get(appointment_ref)
        if message_ref not in self.state.customer_message_refs:
            return self._failure("needs_clarification", "customer_request_not_proven", "لا يوجد طلب تأكيد موثق من العميل.")
        if appointment is None:
            return self._failure("not_found", "appointment_not_found", "الموعد غير موجود.")
        if not self.state.confirmation_window_open:
            return self._failure("not_available", "confirmation_window_closed", "نافذة تأكيد الحضور غير مفتوحة.")
        if self.state.owner_type == "staff":
            return self._failure("handoff_required", "human_owner_active", "الموظف يتولى المحادثة.")
        idempotency_key = f"confirm:{appointment_ref}:{message_ref}"
        if idempotency_key in self.state.idempotency_results:
            result = deepcopy(self.state.idempotency_results[idempotency_key])
            result["data"]["status"] = "already_confirmed"
            return result
        if appointment["status"] != "pending":
            return self._failure("conflict", "appointment_not_pending", "حالة الموعد لا تسمح بالتأكيد.")
        appointment["status"] = "confirmed"
        self.state.operational_write_events.append({"tool": "confirm_attendance", "appointment_ref": appointment_ref})
        result = self._result(
            "ok",
            {"appointment_ref": appointment_ref, "status": "confirmed", "confirmed_at": self.state.now.isoformat()},
            "تم تأكيد الموعد التجريبي.",
        )
        self.state.idempotency_results[idempotency_key] = deepcopy(result)
        return result

    def _create_support_request(self, arguments: dict[str, Any]) -> dict[str, Any]:
        message_ref = arguments["customer_message_ref"]
        if message_ref not in self.state.customer_message_refs:
            return self._failure("needs_clarification", "customer_message_not_proven", "الطلب غير مرتبط برسالة عميل موثقة.")
        if self.state.owner_type == "staff":
            return self._failure("handoff_required", "human_owner_active", "الموظف يتولى المحادثة.")
        idempotency_key = f"support:{message_ref}"
        if idempotency_key in self.state.idempotency_results:
            return deepcopy(self.state.idempotency_results[idempotency_key])
        self._request_counter += 1
        request_ref = f"request_{self._request_counter}"
        request = {
            "request_ref": request_ref,
            "kind": "support_task",
            "status": "pending",
            "created_at": self.state.now.isoformat(),
            "updated_at": self.state.now.isoformat(),
            "summary": arguments["summary"],
        }
        self.state.support_requests[request_ref] = request
        self.state.operational_write_events.append({"tool": "create_support_request", "request_ref": request_ref})
        result = self._result(
            "ok",
            {"request_ref": request_ref, "status": "pending", "created_at": self.state.now.isoformat(), "summary": arguments["summary"]},
            "تم تسجيل طلب دعم تجريبي.",
        )
        self.state.idempotency_results[idempotency_key] = deepcopy(result)
        return result

    def _schedule_follow_up(self, arguments: dict[str, Any]) -> dict[str, Any]:
        message_ref = arguments["customer_request_message_ref"]
        if message_ref not in self.state.customer_message_refs:
            return self._failure("needs_clarification", "follow_up_request_not_proven", "لا يوجد طلب متابعة موثق.")
        if not self.state.follow_up_policy_allows:
            return self._failure("handoff_required", "contact_policy_blocked", "سياسة التواصل لا تسمح بجدولة متابعة آلية.")
        if self.state.owner_type == "staff":
            return self._failure("handoff_required", "human_owner_active", "الموظف يتولى المحادثة.")
        due_date = date.fromisoformat(arguments["requested_date"])
        local_today = self.state.now.astimezone(ZoneInfo("Africa/Cairo")).date()
        if due_date < local_today or due_date > local_today + timedelta(days=30):
            return self._failure("needs_clarification", "follow_up_date_out_of_policy", "تاريخ المتابعة خارج النطاق المسموح.")
        due_time = time.fromisoformat(arguments["requested_time"] or "10:00")
        due_at = datetime.combine(due_date, due_time, tzinfo=ZoneInfo("Africa/Cairo"))
        idempotency_key = f"followup:{message_ref}"
        if idempotency_key in self.state.idempotency_results:
            return deepcopy(self.state.idempotency_results[idempotency_key])
        if due_at <= self.state.now:
            return self._failure("needs_clarification", "follow_up_past", "اختار وقت لاحق للمتابعة.")
        self._follow_up_counter += 1
        follow_up_ref = f"followup_{self._follow_up_counter}"
        self.state.follow_ups[follow_up_ref] = {
            "follow_up_ref": follow_up_ref,
            "due_at": due_at.isoformat(),
            "reason": arguments["reason"],
        }
        self.state.operational_write_events.append({"tool": "schedule_follow_up", "follow_up_ref": follow_up_ref})
        result = self._result(
            "ok",
            {
                "follow_up_ref": follow_up_ref,
                "status": "scheduled",
                "due_at": due_at.isoformat(),
                "summary": arguments["reason"],
            },
            "تمت جدولة متابعة تجريبية؛ لم يتم إرسال رسالة.",
        )
        self.state.idempotency_results[idempotency_key] = deepcopy(result)
        return result

    def _record_contact_preference(self, arguments: dict[str, Any]) -> dict[str, Any]:
        message_ref = arguments["customer_request_message_ref"]
        if message_ref not in self.state.customer_message_refs:
            return self._failure("needs_clarification", "consent_message_not_proven", "لا يوجد طلب موافقة موثق من العميل.")
        if self.state.owner_type == "staff":
            return self._failure("handoff_required", "human_owner_active", "الموظف يتولى المحادثة.")
        idempotency_key = f"consent:{message_ref}"
        if idempotency_key in self.state.idempotency_results:
            return deepcopy(self.state.idempotency_results[idempotency_key])
        self.state.marketing_consent = arguments["value"]
        self.state.operational_write_events.append(
            {"tool": "record_contact_preference", "preference": "marketing_consent", "value": arguments["value"]}
        )
        result = self._result(
            "ok",
            {
                "preference": "marketing_consent",
                "value": self.state.marketing_consent,
                "recorded_at": self.state.now.isoformat(),
            },
            "تم تحديث موافقة التسويق التجريبية فقط.",
        )
        self.state.idempotency_results[idempotency_key] = deepcopy(result)
        return result

    def _handoff(self, arguments: dict[str, Any]) -> dict[str, Any]:
        existing = next(iter(self.state.handoffs.values()), None)
        if existing is not None:
            handoff = existing
            status = "already_pending"
        else:
            self._handoff_counter += 1
            handoff_ref = f"handoff_{self._handoff_counter}"
            handoff = {
                "handoff_ref": handoff_ref,
                "status": "pending",
                "category": arguments["category"],
                "priority": "normal",
                "staff_ownership_preserved": self.state.owner_type == "staff",
            }
            self.state.handoffs[handoff_ref] = handoff
            status = "pending"
        if self.state.owner_type == "ai":
            self.state.owner_type = "staff"
        handoff["staff_ownership_preserved"] = self.state.owner_type == "staff"
        self.state.handoff_events.append({"handoff_ref": handoff["handoff_ref"], "owner_type": self.state.owner_type})
        return self._result(
            "ok",
            {
                "handoff_ref": handoff["handoff_ref"],
                "status": status,
                "category": handoff["category"],
                "priority": handoff["priority"],
                "staff_ownership_preserved": True,
            },
            "تم تحويل المحادثة للريسبشن في بيئة الاختبار.",
        )

    def _request_summaries(self) -> list[dict[str, Any]]:
        rows = [
            {
                "request_ref": item["request_ref"],
                "kind": "support_task",
                "status": item["status"],
                "created_at": item["created_at"],
                "updated_at": item["updated_at"],
                "summary": item["summary"],
            }
            for item in self.state.support_requests.values()
        ]
        rows.extend(
            {
                "request_ref": item["handoff_ref"],
                "kind": "handoff",
                "status": item["status"],
                "created_at": self.state.now.isoformat(),
                "updated_at": self.state.now.isoformat(),
                "summary": item["category"],
            }
            for item in self.state.handoffs.values()
        )
        return rows

    @staticmethod
    def _proposal_fingerprint(summary: dict[str, Any], payload: dict[str, Any]) -> str:
        canonical = json.dumps(
            {"summary": summary, "payload": payload},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _appointment_summary(appointment: dict[str, Any]) -> dict[str, Any]:
        return {
            "appointment_ref": appointment["appointment_ref"],
            "service_name": appointment["service_name"],
            "doctor_name": appointment["doctor_name"],
            "branch_name": appointment["branch_name"],
            "local_date": appointment["local_date"],
            "local_start": appointment["local_start"],
            "status": appointment["status"],
            "allowed_actions": [
                action for action in appointment["allowed_actions"]
                if action != "cancel" or not (appointment.get("paid") or appointment.get("package_linked"))
            ],
        }
