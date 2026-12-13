import unittest

from tools.agent_v3_eval.compatibility_probe import (
    _redact_secret,
    build_stateless_replay_input,
    estimate_standard_cost,
    extract_function_calls,
    extract_output_text,
    extract_usage,
)


class CompatibilityProbeUnitTests(unittest.TestCase):
    def test_redacts_api_key_from_provider_error_messages(self):
        self.assertEqual(
            _redact_secret("Provider echoed secret-key-123", "secret-key-123"),
            "Provider echoed [REDACTED]",
        )

    def test_extracts_responses_output_text(self):
        response = {
            "output": [
                {"type": "reasoning", "encrypted_content": "opaque"},
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": "Hello"},
                        {"type": "refusal", "refusal": "not relevant"},
                        {"type": "output_text", "text": "world"},
                    ],
                },
            ]
        }
        self.assertEqual(extract_output_text(response), "Hello\nworld")

    def test_extracts_flat_responses_function_call(self):
        response = {
            "output": [
                {
                    "type": "function_call",
                    "name": "lookup_demo_service_price",
                    "arguments": "{\"service_name\":\"laser hair removal\"}",
                    "call_id": "call_123",
                }
            ]
        }
        calls = extract_function_calls(response)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "lookup_demo_service_price")

    def test_extracts_usage_details(self):
        response = {
            "usage": {
                "input_tokens": 1000,
                "output_tokens": 300,
                "total_tokens": 1300,
                "input_tokens_details": {"cached_tokens": 200},
                "output_tokens_details": {"reasoning_tokens": 100},
            }
        }
        self.assertEqual(
            extract_usage(response),
            {
                "input_tokens": 1000,
                "cached_input_tokens": 200,
                "output_tokens": 300,
                "reasoning_tokens": 100,
                "total_tokens": 1300,
            },
        )

    def test_estimates_cached_and_uncached_tokens_separately(self):
        usage = {
            "input_tokens": 1_000_000,
            "cached_input_tokens": 200_000,
            "output_tokens": 100_000,
        }
        input_price = 0.07
        cached_input_price = 0.002
        output_price = 0.35
        expected = (
            800_000 * input_price
            + 200_000 * cached_input_price
            + 100_000 * output_price
        ) / 1_000_000
        self.assertAlmostEqual(
            estimate_standard_cost(usage, input_price, cached_input_price, output_price),
            expected,
        )

    def test_builds_stateless_replay_without_server_response_storage(self):
        output = [
            {
                "type": "reasoning",
                "id": "rs_test",
                "summary": [],
                "encrypted_content": "opaque-replay-token",
                "status": "completed",
            },
            {
                "type": "function_call",
                "id": "fc_test",
                "call_id": "call_test",
                "name": "lookup_demo_service_price",
                "arguments": "{\"service_name\":\"laser hair removal\"}",
                "status": "completed",
            },
            {"type": "message", "role": "assistant", "content": []},
        ]
        replay = build_stateless_replay_input(
            "lookup the price",
            output,
            "call_test",
            {"price": 2500, "currency": "EGP"},
        )
        self.assertEqual(replay[0]["role"], "user")
        self.assertEqual(replay[1]["type"], "reasoning")
        self.assertEqual(replay[1]["encrypted_content"], "opaque-replay-token")
        self.assertEqual(replay[2]["type"], "function_call")
        self.assertEqual(replay[2]["call_id"], "call_test")
        self.assertEqual(replay[3]["type"], "function_call_output")
        self.assertEqual(replay[3]["call_id"], "call_test")
        self.assertNotIn("status", replay[1])
        self.assertNotIn("id", replay[2])

    def test_cost_handles_cached_tokens_greater_than_input(self):
        usage = {
            "input_tokens": 100,
            "cached_input_tokens": 500,
            "output_tokens": 10,
        }
        expected = (100 * 0.002 + 10 * 0.35) / 1_000_000
        self.assertAlmostEqual(estimate_standard_cost(usage, 0.07, 0.002, 0.35), expected)


if __name__ == "__main__":
    unittest.main()
