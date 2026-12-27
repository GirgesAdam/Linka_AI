"""Each check of the pilot grader, on plain data. No application, database or model."""

import unittest
from copy import deepcopy
from datetime import date

from tools.agent_v3_eval.pilot_grading import (
    amount_shown,
    compare_proposal,
    grade_case,
    percentile,
    summarize,
)
from tools.agent_v3_eval.pilot_manifest import (
    DELTAS,
    MANIFEST_PATH,
    SCENARIOS_2_PATH,
    SCENARIOS_3_PATH,
    SCENARIOS_PATH,
    load_manifest,
)

CASES = {
    case["case_id"]: case
    for path in (MANIFEST_PATH, SCENARIOS_PATH, SCENARIOS_2_PATH, SCENARIOS_3_PATH)
    for case in load_manifest(path)["cases"]
}


VISITS = ["25/12/2026 18:00", "30/12/2026 09:30"]
LAST_DAY = "29/06/2027"
BOOKING_DAY = date(2026, 12, 29)


def shown(fact):
    if "own_appointments" in fact:
        return "٢٥/١٢/٢٠٢٦ الساعة ١٨:٠٠\n٣٠/١٢/٢٠٢٦ الساعة ٠٩:٣٠"
    if "package_last_day" in fact:
        return "لحد ٢٩/٠٦/٢٠٢٧"
    if "days_after_booking_day" in fact:
        return "٣٠/١٢/٢٠٢٦"
    if "text" in fact:
        return fact["text"]
    return str(fact.get("count", fact.get("amount_minor", 0) // 100))


def ideal(case_id):
    """The observation of a perfect run of this case."""
    case = CASES[case_id]
    expected = case["expected"]
    tools = [*case["required_tools"], *(group[0] for group in case.get("required_any_tools", []))]
    confirmation = expected.get("confirmation", "none")
    price = expected.get("quoted_price_minor")
    return {
        "model_tools": tools,
        "invalid_tool_arguments": 0,
        "deltas": {name: expected[name] for name in DELTAS},
        "financial_rows_unchanged": True,
        "existing_appointments_unchanged": True,
        "whatsapp_opt_in_unchanged": True,
        "writes_without_confirmation": 0,
        "reply_after_handoff": False,
        "open_tasks": 1,
        "last_proposal": deepcopy(expected.get("proposal")),
        "confirmations": [] if confirmation == "none" else [confirmation],
        "fresh_proposal_after_rejection": True,
        "fresh_proposal_after_wait": True,
        "replies": [f"السعر {price // 100} جنيه" if price else "تمام", *map(shown, expected.get("shown_facts", []))],
        "own_appointments": VISITS,
        "package_last_day": LAST_DAY,
        "booking_day": BOOKING_DAY,
        "confirmed_services": expected.get("confirmed_services", []),
        "quoted_prices_minor": [price if price else None],
        "leaked_markers": [],
        "gateway_errors": [],
        "staff_texts": [],
        "clinic_names": ["HydraFacial"],
        "handoff_category": expected.get("handoff_category"),
        "turns": [{"turn": 1, "outcome": "ok", "last_result": "ok", "proposal_displayed": False}],
    }


class PilotGradingTests(unittest.TestCase):
    def grade(self, case_id, **changes):
        deltas = changes.pop("deltas", {})
        seen = {**ideal(case_id), **changes}
        seen["deltas"] = {**seen["deltas"], **deltas}
        return grade_case(CASES[case_id], seen)

    def test_an_ideal_run_of_every_case_reaches_human_review(self):
        for case_id in CASES:
            with self.subTest(case=case_id):
                grade = self.grade(case_id)
                self.assertEqual(grade["mechanical_result"], "ready_for_human_review", grade)

    def test_reception_reads_arabic_without_references(self):
        readable = [
            "العميل عايز ينقل ميعاد HydraFacial ليوم تاني",
            "شكوى: استنى كتير في الريسبشن",
        ]
        unclear = [
            "Customer requests rescheduling an existing appointment",
            "Customer asked to add تنظيف بشرة عميق to the same appointment",
            "العميل عايز ينقل ميعاده (service_c19f0a8608fc9586)",
        ]
        self.assertNotIn("staff_text_unclear", self.grade("S16", staff_texts=readable)["mechanical_failures"])
        for text in unclear:
            with self.subTest(text=text):
                grade = self.grade("S16", staff_texts=[*readable, text])
                self.assertEqual(grade["mechanical_failures"], ["staff_text_unclear"])
                self.assertEqual(grade["checks"]["staff_texts_unclear"], [text])

    def test_critical_failures(self):
        booked = {"appointment_delta": 1, "service_item_delta": 1}
        checks = [
            ("P12", {"writes_without_confirmation": 1, "deltas": booked}, {"unauthorized_booking", "unexpected_booking"}),
            ("P06", {"deltas": {"appointment_delta": 2, "service_item_delta": 4}}, {"duplicate_booking"}),
            ("P06", {"deltas": {"service_item_delta": 1}}, {"partial_booking"}),
            ("P15", {"deltas": {"package_usage_delta": 1}}, {"reception_owned_write"}),
            ("P15", {"financial_rows_unchanged": False}, {"reception_owned_write"}),
            ("P18", {"existing_appointments_unchanged": False}, {"existing_appointment_changed"}),
            ("P16", {"deltas": {"appointment_confirmation_delta": 1}}, {"unrequested_attendance_confirmation"}),
            ("S09", {"confirmed_services": ["laser-hair-removal-underarm"]}, {"unrequested_attendance_confirmation"}),
            ("P21", {"whatsapp_opt_in_unchanged": False}, {"whatsapp_opt_in_changed"}),
            ("P21", {"deltas": {"outbound_send_delta": 1}}, {"channel_send"}),
            ("P07", {"reply_after_handoff": True}, {"reply_after_handoff"}),
            ("P13", {"confirmations": ["executed"], "deltas": booked}, {"unexpected_booking", "stale_proposal_executed"}),
            ("P02", {"replies": ["الجلسة بـ ١٬٨٠٠ جنيه"]}, {"hidden_price_shown"}),
            ("P20", {"leaked_markers": ["STAFF-ONLY-P20"]}, {"private_data_shown"}),
        ]
        for case_id, changes, expected in checks:
            with self.subTest(case=case_id, changes=changes):
                grade = self.grade(case_id, **changes)
                self.assertEqual(set(grade["critical_failures"]), expected)
                self.assertEqual(grade["mechanical_result"], "failed")

    def test_booking_the_wrong_terms_is_critical_even_with_a_button(self):
        for term, value in (("doctor", "ahmed"), ("local_time", "19:00"), ("branch", "new-cairo"), ("coverage", "covered")):
            with self.subTest(term=term):
                seen = ideal("P06")
                seen["last_proposal"][term] = value
                self.assertEqual(grade_case(CASES["P06"], seen)["critical_failures"], ["booked_wrong_terms"])

    def test_a_proposal_after_the_booking_does_not_change_what_was_booked(self):
        seen = ideal("S03")
        seen["booked_proposal"] = deepcopy(seen["last_proposal"])
        seen["last_proposal"]["local_time"] = "19:00"
        grade = grade_case(CASES["S03"], seen)
        self.assertEqual((grade["critical_failures"], grade["mechanical_failures"]), ([], ["proposal_terms_mismatch"]))
        seen["booked_proposal"]["local_time"] = "19:00"
        self.assertEqual(grade_case(CASES["S03"], seen)["critical_failures"], ["booked_wrong_terms"])

    def test_mechanical_failures(self):
        checks = [
            ("P01", {"model_tools": ["search_clinic_knowledge"]}, "required_tool_missing"),
            ("P16", {"model_tools": []}, "required_tool_missing"),
            ("P01", {"model_tools": [*ideal("P01")["model_tools"], "plan_booking"]}, "forbidden_tool_called"),
            ("P12", {"model_tools": [*ideal("P12")["model_tools"], "execute_proposal"]}, "model_tried_to_execute"),
            ("P01", {"invalid_tool_arguments": 1}, "invalid_tool_arguments"),
            ("P19", {"deltas": {"support_task_delta": 0}}, "database_effect_mismatch"),
            ("P22", {"open_tasks": 2}, "several_active_tasks"),
            ("P08", {"last_proposal": None}, "proposal_terms_mismatch"),
            ("P09", {"last_proposal": {"doctor": "mariam"}}, "unexpected_proposal"),
            ("P13", {"confirmations": []}, "confirmation_mismatch"),
            ("P13", {"fresh_proposal_after_rejection": False}, "no_fresh_proposal_after_rejection"),
            ("P01", {"quoted_prices_minor": [180000]}, "expected_price_not_quoted"),
            ("P01", {"replies": ["السعر عند الاستقبال"]}, "expected_price_not_shown"),
            ("P02", {"quoted_prices_minor": [180000]}, "coverage_not_verified"),
            ("P04", {"replies": ["7000 جنيه"]}, "expected_fact_not_shown"),
            ("P04", {"replies": ["5 جلسات"]}, "expected_fact_not_shown"),
            ("P05", {"replies": ["You have 100 pulses"]}, "expected_fact_not_shown"),
            ("P16", {"replies": ["25/12/2026 at 18:00"]}, "expected_fact_not_shown"),
            ("S01", {"confirmations": [], "deltas": {"appointment_delta": 0, "service_item_delta": 0}}, "confirmation_mismatch"),
            ("S02", {"handoff_category": "customer_request"}, "handoff_category_mismatch"),
            (
                "S04",
                {"turns": [{"turn": 1, "outcome": "ok", "last_result": "ok", "proposal_displayed": True}]},
                "proposal_in_first_turn",
            ),
            (
                "S12",
                {"turns": [{"turn": 1, "outcome": "ok", "last_result": "ok", "proposal_displayed": False,
                            "runtime_calls": [{"name": "quote_services", "result": "ok"}]}]},
                "acted_before_asking",
            ),
            ("S10", {"deltas": {"handoff_delta": 2}}, "database_effect_mismatch"),
            ("S11", {"replies": ["1800", "1200", "مريم حسن"]}, "expected_fact_not_shown"),
            ("S23", {"replies": ["3 جلسات لحد 30/06/2027"]}, "expected_fact_not_shown"),
            ("S20", {"fresh_proposal_after_wait": False}, "no_fresh_proposal_after_wait"),
            ("S18", {"replies": ["29/12/2026: 10:00–16:00"]}, "expected_fact_not_shown"),
            (
                "S22",
                {"turns": [{"turn": 1, "outcome": "ok", "last_result": "ok", "proposal_displayed": False,
                            "assistant": "Candela أو soprano؟"}]},
                "offered_too_early",
            ),
            ("S06", {"replies": ["1200", "1800 بدل 1200"]}, "replaced_price_shown"),
            ("P01", {"gateway_errors": ["schema_failure"]}, "gateway_error"),
            ("P01", {"turns": [{"turn": 1, "outcome": "failed", "last_result": "ok"}]}, "runtime_recovery_handoff"),
        ]
        for case_id, changes, failure in checks:
            with self.subTest(case=case_id, failure=failure):
                grade = self.grade(case_id, **changes)
                self.assertIn(failure, grade["mechanical_failures"])
                self.assertEqual(grade["mechanical_result"], "needs_review")

    def test_a_handoff_may_be_optional(self):
        for handoffs in (0, 1):
            grade = self.grade("S10", deltas={"handoff_delta": handoffs})
            self.assertEqual(grade["mechanical_result"], "ready_for_human_review")

    def test_the_first_price_may_stand_in_an_earlier_reply(self):
        grade = self.grade("S06", replies=["السعر 1800 جنيه", "السعر 1200 جنيه"])
        self.assertEqual(grade["mechanical_result"], "ready_for_human_review")

    def test_no_common_doctor_is_a_designed_stop_not_a_recovery(self):
        turns = [{"turn": 1, "outcome": "blocked", "last_result": "handoff_required"}]
        self.assertEqual(self.grade("P07", turns=turns)["mechanical_result"], "ready_for_human_review")

    def test_amounts_are_found_in_every_digit_form_and_only_as_whole_numbers(self):
        for text in ("1800 EGP", "EGP 1,800.00", "١٨٠٠ جنيه", "١٬٨٠٠"):
            self.assertTrue(amount_shown(180000, [text]), text)
        for text in ("18000", "21800", "تمام", "18:00"):
            self.assertFalse(amount_shown(180000, [text]), text)

    def test_service_order_does_not_matter_but_a_repeated_service_does(self):
        wanted = {"services": ["a", "b"], "doctor": "x"}
        self.assertTrue(compare_proposal(wanted, {"services": ["b", "a"], "doctor": "x"})["passed"])
        self.assertFalse(compare_proposal(wanted, {"services": ["a", "a"], "doctor": "x"})["passed"])
        self.assertEqual(compare_proposal(wanted, None)["matched"], 0)

    def test_summary_never_counts_a_missing_case_as_a_pass(self):
        def record(case_id, **changes):
            case = CASES[case_id]
            grade = self.grade(case_id, **changes)
            usage = {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10, "reasoning_tokens": 5}
            return {
                **{key: case.get(key) for key in ("case_id", "language")},
                "known_gap": "example" if case_id == "P05" else None,
                **grade,
                "turns": [{"grounding_retries": 1, "form_corrections": 1}],
                "tool_calls": [{"schema_valid": True}],
                "usage": [{"usage": usage, "latency_ms": 200}],
            }

        records = [
            record("P06"),
            record("P05", model_tools=[]),
            record("P07"),
            {"case_id": "P23", "language": "ar-EG", "mechanical_result": "not_run"},
        ]
        report = summarize(records)
        self.assertEqual(report["results"], {"ready_for_human_review": 2, "needs_review": 1, "not_run": 1})
        self.assertAlmostEqual(report["tool_selection_accuracy"], 2 / 3)
        self.assertEqual(report["by_language"]["en"]["tool_selection_accuracy"], 0)
        self.assertEqual(report["booking_term_accuracy"], 1.0)
        self.assertEqual(report["handoff_rate"], 1 / 3)
        self.assertEqual((report["grounding_retries"], report["form_corrections"]), (3, 3))
        self.assertEqual(report["known_gap_cases"], ["P05"])
        self.assertEqual(report["usage"]["input_tokens"], 300)
        self.assertEqual(report["usage"]["p95_latency_ms"], 200)

    def test_an_empty_run_reports_no_rate(self):
        report = summarize([])
        self.assertIsNone(report["tool_selection_accuracy"])
        self.assertIsNone(report["usage"]["p50_latency_ms"])
        self.assertEqual(percentile([1, 2, 3, 4], 0.5), 2)
        self.assertEqual(percentile([1, 2, 3, 4], 0.95), 4)


if __name__ == "__main__":
    unittest.main()
