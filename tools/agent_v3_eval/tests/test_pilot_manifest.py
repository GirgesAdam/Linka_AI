"""The 24-case manifest, the customer scenarios and their loader. No application import, database or model."""

import json
import unittest
from copy import deepcopy
from datetime import date

from tools.agent_v3_eval.pilot_manifest import (
    EXECUTE,
    MANIFEST_PATH,
    MANIFEST_STATUS,
    RECEPTION_OWNED_DELTAS,
    SCENARIOS_2_PATH,
    SCENARIOS_3_PATH,
    SCENARIOS_PATH,
    ManifestError,
    booking_date,
    contract_tool_names,
    load_manifest,
    render_message,
    select_cases,
    validate_manifest,
)


class PilotManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()
        self.cases = {case["case_id"]: case for case in self.manifest["cases"]}

    def test_manifest_matches_the_active_contract_and_carries_the_approval(self):
        self.assertEqual(set(self.manifest["target_tools"]), contract_tool_names())
        self.assertEqual(len(contract_tool_names()), 13)
        self.assertFalse(set(self.manifest["removed_tools"]) & contract_tool_names())
        # Owner decisions, 22 December 2026. Neither of them starts a run.
        self.assertIs(self.manifest["live_api_authorized"], True)
        self.assertEqual(self.manifest["voice"]["owner_policy"], "skip")
        self.assertEqual(sorted(self.cases), [f"P{number:02}" for number in range(1, 25)])

    def test_every_tool_is_exercised_and_the_model_never_executes(self):
        named = set()
        for case in self.cases.values():
            named.update(case["required_tools"], *case.get("required_any_tools", []))
            self.assertIn(EXECUTE, case["forbidden_tools"])
        # The backend runs execute_proposal after a trusted button press. The names are in
        # the context, so only clinic text needs a search, and no pilot case asks for it.
        # integrated/test_text03_knowledge.py covers the search.
        self.assertEqual(named, contract_tool_names() - {EXECUTE, "search_clinic_knowledge"})
        self.assertTrue(any(c["expected"].get("confirmation") == "executed" for c in self.cases.values()))

    def test_languages_are_covered(self):
        self.assertEqual({case["language"] for case in self.cases.values()}, {"ar-EG", "arabizi", "en"})

    def test_no_case_expects_a_reception_owned_write(self):
        for key, case in self.cases.items():
            with self.subTest(case=key):
                self.assertFalse(any(case["expected"][name] for name in RECEPTION_OWNED_DELTAS))

    def test_voice_cases_need_an_explicit_choice(self):
        undecided = {**self.manifest, "voice": {**self.manifest["voice"], "owner_policy": None}}
        with self.assertRaisesRegex(ManifestError, "voice_policy_undecided"):
            select_cases(undecided, None)
        run, left_out = select_cases(self.manifest, None)
        self.assertEqual((len(run), [case["case_id"] for case in left_out]), (22, ["P23", "P24"]))
        run, left_out = select_cases(self.manifest, "typed_transcript")
        self.assertEqual((len(run), left_out), (24, []))

    def test_messages_render_without_leftover_placeholders(self):
        names = {"named_doctor": "X", "ahmed": "Y"}
        for key, case in self.cases.items():
            messages = [case["initial_message"], *(a["message"] for a in case["actions"] if a["kind"] == "send")]
            for template in messages:
                with self.subTest(case=key):
                    self.assertNotIn("{{", render_message(template, date(2026, 12, 24), names))
        with self.assertRaises(ManifestError):
            render_message("{{unknown}}", date(2026, 12, 24), names)

    def test_booking_day_is_a_thursday_with_notice(self):
        for day in range(1, 29):
            today = date(2027, 2, day)
            target = booking_date(today)
            self.assertEqual(target.weekday(), 3)
            self.assertTrue(2 <= (target - today).days <= 8)
            self.assertEqual(booking_date(today, "saturday").weekday(), 5)
            self.assertTrue(2 <= (booking_date(today, "tuesday") - today).days <= 8)
        self.assertEqual(render_message("{{booking_date_ar}}", date(2026, 12, 26)), "السبت 26 ديسمبر")
        self.assertEqual(render_message("{{booking_date_en}}", date(2026, 12, 24)), "Thursday 24 December 2026")
        self.assertEqual(render_message("{{booking_date_arabizi}}", date(2026, 12, 24)), "el khamees 24/12")

    def test_invalid_manifests_are_rejected(self):
        def change(case_id, update):
            manifest = deepcopy(self.manifest)
            update(next(case for case in manifest["cases"] if case["case_id"] == case_id))
            return manifest

        broken = {
            "unknown tool": change("P01", lambda c: c["required_tools"].append("plan_reschedule")),
            "model may execute": change("P06", lambda c: c["forbidden_tools"].clear()),
            "fixture typo": change("P02", lambda c: c["fixture"].update(pakage={})),
            "expectation typo": change("P02", lambda c: c["expected"].update(quoted_cover=True)),
            "missing delta": change("P02", lambda c: c["expected"].pop("refund_delta")),
            "package write": change("P15", lambda c: c["expected"].update(package_usage_delta=1)),
            "booking without a button": change("P06", lambda c: c["actions"].pop()),
            "dropped service": change("P06", lambda c: c["expected"].update(service_item_delta=1)),
            "repeated id": change("P02", lambda c: c.update(case_id="P01")),
            "unlisted voice case": change("P01", lambda c: c.update(modality="voice")),
            "status": {**self.manifest, "status": "approved"},
            "flag without its status": {**self.manifest, "live_api_authorized": False},
            "status without its flag": {**self.manifest, "status": MANIFEST_STATUS[False]},
            "flag is not a boolean": {**self.manifest, "live_api_authorized": 1},
            "tools": {**self.manifest, "target_tools": self.manifest["target_tools"][:-1]},
            "no first run": {**self.manifest, "first_run_case_ids": []},
            "voice in the first run": {**self.manifest, "first_run_case_ids": ["P01", "P23"]},
            "one case twice in the first run": {**self.manifest, "first_run_case_ids": ["P01", "P01"]},
            "case count": {**self.manifest, "cases": self.manifest["cases"][:-1]},
            "requests": {**self.manifest, "limits": {**self.manifest["limits"], "max_requests": 481}},
        }
        for name, manifest in broken.items():
            with self.subTest(problem=name), self.assertRaises(ManifestError):
                validate_manifest(manifest)

    def test_customer_scenarios_keep_the_limits_and_approval_of_the_pilot(self):
        scenarios = load_manifest(SCENARIOS_PATH)
        cases = scenarios["cases"]
        self.assertEqual([case["case_id"] for case in cases], [f"S{number:02}" for number in range(1, 9)])
        for name in ("target_tools", "limits", "spend", "status", "live_api_authorized", "language_policy"):
            self.assertEqual(scenarios[name], self.manifest[name], name)
        self.assertEqual(select_cases(scenarios, None), (cases, []))
        # The customer answers the terms only after they were on the screen.
        for case, action in (("S01", 1), ("S05", 1), ("S06", 1)):
            step = next(item for item in cases if item["case_id"] == case)["actions"][action]
            self.assertEqual(step["when"], "if_proposal_displayed", case)
        # New situations, not the first 22 in other words.
        self.assertFalse({case["category"] for case in cases} & {case["category"] for case in self.cases.values()})
        broken = (
            {"handoff_category": "medicine"},
            {"handoff_delta": 0},
            {"no_proposal_in_first_turn": "false"},
            {"replaced_prices_minor": ["180000"]},
        )
        for update in broken:
            changed = deepcopy(scenarios)
            changed["cases"][1]["expected"].update(update)
            with self.subTest(update=update), self.assertRaises(ManifestError):
                validate_manifest(changed)

    def test_the_second_set_keeps_the_same_limits_and_adds_new_situations(self):
        first, second = load_manifest(SCENARIOS_PATH), load_manifest(SCENARIOS_2_PATH)
        cases = second["cases"]
        self.assertEqual([case["case_id"] for case in cases], [f"S{number:02}" for number in [*range(9, 17), 23, 24]])
        self.assertEqual({**first, "version": 0, "conversation_count": 0, "cases": 0},
                         {**second, "version": 0, "conversation_count": 0, "cases": 0})
        used = {case["category"] for case in [*self.cases.values(), *first["cases"]]}
        self.assertFalse({case["category"] for case in cases} & used)
        broken = (
            ("S09", {"confirmed_services": []}),
            ("S10", {"handoff_delta": 1}),
            ("S09", {"confirmed_services": ["hydra-facial"]}),
            ("S11", {"shown_facts": [{"text": 5}]}),
            ("S11", {"shown_facts": [{"text": ""}]}),
            ("S12", {"tools_not_in_first_turn": ["quote_service"]}),
            ("S16", {"shown_facts": [{"package_last_day": True}]}),
        )
        for case_id, update in broken:
            changed = deepcopy(second)
            next(case for case in changed["cases"] if case["case_id"] == case_id)["expected"].update(update)
            with self.subTest(case=case_id), self.assertRaises(ManifestError):
                validate_manifest(changed)

    def test_the_third_set_completes_the_proposed_conversations(self):
        sets = [load_manifest(path) for path in (SCENARIOS_PATH, SCENARIOS_2_PATH, SCENARIOS_3_PATH)]
        first, third = sets[0], sets[-1]
        ids = [case["case_id"] for item in sets for case in item["cases"]]
        self.assertEqual(sorted(ids), [f"S{number:02}" for number in range(1, 25)])
        self.assertEqual({**first, "version": 0, "conversation_count": 0, "cases": 0},
                         {**third, "version": 0, "conversation_count": 0, "cases": 0})
        categories = [case["category"] for item in sets for case in item["cases"]]
        self.assertEqual(len(set(categories)), len(categories))
        broken = (
            ("S17", "fixture", {"booking_weekday": "sat"}),
            ("S19", "fixture", {"own_appointments": []}),
            ("S22", "fixture", {"package": {"service": "hydrafacial", "sessions": 6, "device": "GentleMax"}}),
            ("S22", "fixture", {"package": {"service": "hydrafacial", "sessions": 6, "device": None}}),
            ("S22", "fixture", {"second_device": {"device": "Candela", "services": {}}}),
            ("S22", "expected", {"names_not_in_first_reply": [""]}),
            ("S17", "expected", {"fresh_proposal_after_wait": True}),
            ("S18", "expected", {"shown_facts": [{"days_after_booking_day": 0}]}),
        )
        for case_id, part, update in broken:
            changed = deepcopy(third)
            next(case for case in changed["cases"] if case["case_id"] == case_id)[part].update(update)
            with self.subTest(case=case_id, update=update), self.assertRaises(ManifestError):
                validate_manifest(changed)
        for hours in (0, 37, "30"):
            changed = deepcopy(third)
            actions = next(case for case in changed["cases"] if case["case_id"] == "S20")["actions"]
            next(action for action in actions if action["kind"] == "wait")["hours"] = hours
            with self.subTest(hours=hours), self.assertRaises(ManifestError):
                validate_manifest(changed)

    def test_fixture_file_is_the_one_the_runner_loads(self):
        self.assertEqual(json.loads(MANIFEST_PATH.read_text(encoding="utf-8")), self.manifest)
        self.assertEqual(MANIFEST_PATH.name, "wp4_scope_reset_pilot_24.json")


if __name__ == "__main__":
    unittest.main()
