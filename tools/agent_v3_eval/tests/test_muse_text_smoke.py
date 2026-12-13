import json
import os
import unittest
from unittest.mock import patch

from tools.agent_v3_eval.muse_text_smoke import (
    CAMPAIGN,
    DEFAULT_MODEL,
    LIMIT,
    RESERVE,
    Meter,
    StopRun,
    main,
    run_case,
    smoke_cases,
)


def answer(text="Please clarify"):
    return {"model": DEFAULT_MODEL, "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                      "input_tokens_details": {"cached_tokens": 10}},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


def tool(name, args):
    result = answer()
    result["output"] = [{"type": "function_call", "name": name, "call_id": "call_01",
                         "arguments": json.dumps(args)}]
    return result


class SmokeTests(unittest.TestCase):
    def test_selection_is_synthetic_multilingual_text_only(self):
        cases = smoke_cases()
        self.assertEqual(len({c.case_id for c, _ in cases}), 10)
        self.assertTrue(all(c.modality == "text" for c, _ in cases))
        self.assertEqual({c.phrasing for c, _ in cases}, {"egyptian_arabic", "arabizi_or_typos", "english"})
        self.assertEqual(CAMPAIGN, 5_000_000_000)
        self.assertEqual(CAMPAIGN - LIMIT, 4_500_000_000)

    def test_reject_rerun_without_contacting_provider(self):
        with patch.dict(os.environ, {"GITHUB_RUN_ATTEMPT": "2"}, clear=True), self.assertRaises(SystemExit):
            main()

    def test_reserve_before_sending_and_never_retry(self):
        meter = Meter(lambda _: self.fail("attempted network"))
        meter.charged = LIMIT - RESERVE + 1
        with self.assertRaises(StopRun):
            meter.request([], "")
        self.assertFalse(meter.calls)

    def test_missing_or_inconsistent_usage_retains_full_reservation(self):
        for bad in ({}, {"input_tokens": 50, "output_tokens": 10, "total_tokens": 10}):
            response = answer()
            response["usage"] = bad
            meter = Meter(lambda _, data=response: (data, 2, "request"))
            with self.assertRaises(StopRun):
                meter.request([], "")
            self.assertEqual(meter.charged, RESERVE)

    def test_no_approval_injected_for_unverified_display(self):
        case, row = smoke_cases()[0]
        sent = []
        def provider(payload):
            sent.append(payload)
            return answer("Booking confirmed"), 3, None

        record = {"transcript": []}
        run_case(case, row, Meter(provider), record)
        self.assertEqual(record["failure"], "no_verified_display")
        self.assertEqual(len(sent), 1)
        self.assertEqual(record["business_writes"], 0)

    def test_realistic_replay_and_meter_using_fake_transport(self):
        case, row = smoke_cases()[1]
        replies = iter([tool("search_clinic_knowledge", {"query": "laser", "topic": "services", "limit": 5}),
                        answer("Which laser service?")])
        def provider(payload):
            self.assertEqual(len(payload["tools"]), 18)
            self.assertFalse(payload["store"])
            self.assertNotIn("expected_entities", json.dumps(payload))
            if len(payload["input"]) > 1:
                self.assertEqual(payload["input"][-1]["type"], "function_call_output")
                self.assertIn("svc_spots", payload["input"][-1]["output"])
            return next(replies), 1, "request"

        record = {"transcript": []}
        meter = Meter(provider)
        run_case(case, row, meter, record)
        self.assertTrue(record["trace"]["passed"])
        self.assertEqual(meter.charged, 2 * (90 * 70 + 10 * 2 + 20 * 350))
        self.assertEqual(len(meter.calls), 2)
