from __future__ import annotations

import ast
import inspect
import textwrap
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.agent_v3.reply import _device_options_text
from app.agent_v3.tools.registry import TOOL_TIERS, Gate, _strip_price_fields
from app.agent_v3.tools.schema_validation import EXPECTED_TOOL_NAMES, load_contracts


class ScopeResetContractTests(unittest.TestCase):
    def test_exact_tool_surface_and_implementation_handlers(self):
        contracts = load_contracts()
        names = {tool["name"] for tool in contracts["tools"]}
        self.assertEqual(names, EXPECTED_TOOL_NAMES)
        self.assertEqual(set(TOOL_TIERS), EXPECTED_TOOL_NAMES)
        for name in EXPECTED_TOOL_NAMES:
            self.assertTrue(callable(getattr(Gate, name, None)), name)

    def test_every_tool_input_schema_is_valid_for_strict_function_calling(self):
        # The gateway sends no strict flag, because the cheapest providers do not take it. The
        # contract keeps the strict form, so a provider that enforces it can take it as it is:
        # every object property is required (use null for "absent") and no other is allowed.
        def objects(schema, path):
            if isinstance(schema, dict):
                if schema.get("type") == "object" and "properties" in schema:
                    yield path, schema
                for key, child in schema.items():
                    yield from objects(child, f"{path}/{key}")
            elif isinstance(schema, list):
                for index, child in enumerate(schema):
                    yield from objects(child, f"{path}[{index}]")

        for tool in load_contracts()["tools"]:
            for path, node in objects(tool["input_schema"], tool["name"]):
                with self.subTest(path=path):
                    self.assertEqual(set(node.get("required", [])), set(node["properties"]))
                    self.assertIs(node.get("additionalProperties"), False)

    def test_pilot_authorization_names_exactly_the_thirteen_tools(self):
        authorization = load_contracts()["pilot_authorization"]
        self.assertEqual(authorization["status"], "approved_for_phase3")
        self.assertEqual(authorization["approved_tools"], sorted(EXPECTED_TOOL_NAMES))

    def test_availability_price_fields_are_redacted_recursively(self):
        raw = {
            "exact_slot": {"price_minor": 12000, "currency": "EGP"},
            "available_slots": [{"price_minor": 9000, "currency": "EGP"}],
            "device_options": [{"price_minor": 15000, "nested": {"price_minor": 8000}}],
        }
        self.assertEqual(
            _strip_price_fields(raw),
            {
                "exact_slot": {"currency": "EGP"},
                "available_slots": [{"currency": "EGP"}],
                "device_options": [{"nested": {}}],
            },
        )

    def _quote_gate(self):
        gate = Gate.__new__(Gate)
        service = SimpleNamespace(
            id="service-id",
            name="Test service",
            requires_laser_device=False,
            price_minor=12500,
            duration_minutes=45,
            currency="EGP",
        )
        gate.db = SimpleNamespace(scalars=lambda _stmt: SimpleNamespace(all=list))
        gate.workspace = SimpleNamespace(id="workspace-id", timezone="Africa/Cairo")
        gate.patient = SimpleNamespace(id="patient-id", preferred_language="ar")
        gate.now = datetime(2026, 12, 14, 20, 0, tzinfo=UTC)
        gate.catalog = {
            "service": {"service_abc": service},
            "branch": {},
            "doctor": {},
            "device": {},
        }
        gate.resolve = lambda kind, key: gate.catalog[kind].get(key)
        return gate

    def test_device_options_can_render_without_exposing_prices(self):
        rendered = _device_options_text(
            [
                {"name": "Device A", "device_ref": "device_a"},
                {"name": "Device B", "device_ref": "device_b"},
            ],
            "en",
        )
        self.assertIn("Device A", rendered)
        self.assertIn("Device B", rendered)
        self.assertNotIn("EGP", rendered)

    def test_covered_quote_does_not_return_standalone_price(self):
        gate = self._quote_gate()
        owned_package = SimpleNamespace(
            laser_device_key=None,
            purchased_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        )
        with (
            patch("app.agent_v3.tools.registry.resolve_timezone", return_value=ZoneInfo("Africa/Cairo")),
            patch("app.agent_v3.tools.registry.list_patient_packages", return_value=[owned_package]),
        ):
            result = gate.quote_services(
                None,
                [{"service_ref": "service_abc", "device_ref": None, "doctor_ref": None}],
                "2026-12-20",
                "18:00",
            )
        quote = result["data"]["quotes"][0]
        self.assertEqual(quote["package_coverage"], "covered")
        self.assertIsNone(quote["price_minor"])
        self.assertEqual(result["customer_visible"]["facts"], [])

    def test_uncovered_quote_returns_only_the_verified_standalone_price(self):
        gate = self._quote_gate()
        with (
            patch("app.agent_v3.tools.registry.resolve_timezone", return_value=ZoneInfo("Africa/Cairo")),
            patch("app.agent_v3.tools.registry.list_patient_packages", return_value=[]),
        ):
            result = gate.quote_services(
                None,
                [{"service_ref": "service_abc", "device_ref": None, "doctor_ref": None}],
                "2026-12-20",
                "18:00",
            )
        quote = result["data"]["quotes"][0]
        self.assertEqual(quote["package_coverage"], "not_covered")
        self.assertEqual(quote["price_minor"], 12500)
        self.assertEqual(result["customer_visible"]["facts"], [{"label": "Test service", "value": "125 جنيه"}])

    def test_booking_execution_cannot_assign_packages_or_consume_pulse(self):
        source = inspect.getsource(Gate.execute_proposal)
        tree = ast.parse(textwrap.dedent(source))
        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "create_appointment_operation"
        ]
        self.assertEqual(len(calls), 1)
        keywords = {item.arg: item.value for item in calls[0].keywords}
        self.assertNotIn("patient_package_id", keywords)
        self.assertIsInstance(keywords["use_pulse_balance"], ast.Constant)
        self.assertIs(keywords["use_pulse_balance"].value, False)
        for forbidden in ("PackageUsage", "PulseUsage", "settle_appointment_pulses"):
            self.assertNotIn(forbidden, source)

    def test_package_status_is_read_only(self):
        source = inspect.getsource(Gate.get_package_status)
        for forbidden in ("db.add(", "db.flush(", "db.commit(", "reserve_package_usage"):
            self.assertNotIn(forbidden, source)

    def test_marketing_preference_does_not_touch_whatsapp_opt_in(self):
        source = inspect.getsource(Gate.record_contact_preference)
        self.assertIn("marketing_consent", source)
        self.assertNotIn("whatsapp_opt_in", source)

    def test_support_request_is_a_human_owned_general_crm_task(self):
        source = inspect.getsource(Gate.create_support_request)
        self.assertIn('task_type="general"', source)
        self.assertIn('execution_mode="human"', source)
        self.assertIn('source="ai"', source)


if __name__ == "__main__":
    unittest.main()
