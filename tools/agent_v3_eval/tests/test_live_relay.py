"""The exchange with a live customer, on a local git repository. No network."""

import json
import re
import subprocess
import tempfile
import threading
import time
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from tools.agent_v3_eval import live_relay
from tools.agent_v3_eval.live_relay import CLINIC, CUSTOMER, Mailbox, RelayError, Side
from tools.agent_v3_eval.pilot_manifest import (
    GENERAL_TEXT,
    LIVE_CUSTOMERS_2_PATH,
    LIVE_CUSTOMERS_3_PATH,
    LIVE_CUSTOMERS_4_PATH,
    LIVE_CUSTOMERS_5_PATH,
    LIVE_CUSTOMERS_6_PATH,
    LIVE_CUSTOMERS_7_PATH,
    LIVE_CUSTOMERS_8_PATH,
    LIVE_CUSTOMERS_9_PATH,
    LIVE_CUSTOMERS_10_PATH,
    LIVE_CUSTOMERS_11_PATH,
    LIVE_CUSTOMERS_12_PATH,
    LIVE_CUSTOMERS_PATH,
    MAX_CUSTOMER_MESSAGES,
    WEEKDAYS,
    ManifestError,
    load_live_customers,
    validate_live_customers,
)


def step(answers, *steps):
    return json.dumps({"answers": answers, "steps": list(steps)}, ensure_ascii=False).encode()


class CustomerStepTests(unittest.TestCase):
    def test_every_known_step_is_read(self):
        for one in ({"send": "أهلا"}, {"send": ["أهلا", "بكام؟"]}, {"press": True}, {"press": "old"}, {"next_gap": True}, {"end": "done"}):
            self.assertEqual(live_relay.read_customer(step(3, one)), {"answers": 3, "steps": [one]})

    def test_everything_else_is_refused(self):
        refused = [
            b"not json", b"[]", step(1), step(1, *[{"press": True}] * 5), step(1, {"press": "yes"}),
            step(1, {"run": "ls"}), step(1, {"next_gap": "old"}), step(1, {"send": ""}), step(1, {"send": []}), step(1, {"send": ["a"] * 6}),
            step(1, {"send": "a" * 1_001}), step(1, {"send": 5}), step(1, {"send": "a", "press": True}),
            step("1", {"press": True}), step(True, {"press": True}), b" " * 128_001,
            step(1, {"send": "أهلا\0"}), step(1, {"send": "{{window}}"}), b'{"answers": 1, "steps": [{"send": "\\ud83d"}]}',
            json.dumps({"answers": 1, "steps": [{"press": True}], "more": 1}).encode(),
        ]
        for body in refused:
            with self.subTest(body=body[:60]), self.assertRaises(RelayError):
                live_relay.read_customer(body)

    def test_the_longest_permitted_burst_fits(self):
        burst = {"send": ["ا" * 1_000] * 5}
        escaped = json.dumps({"answers": 1, "steps": [burst] * 4}).encode()
        self.assertEqual(live_relay.read_customer(escaped)["steps"], [burst] * 4)

    def test_a_branch_name_comes_only_from_a_plain_id(self):
        self.assertEqual(live_relay.branch_name("abcd1234", 2), "live-customer/abcd1234-2")
        for bad in ("", "short", "ABCD1234", "abcd1234/../main", "abcd1234 --force", "a" * 21, "abcd1234\n"):
            with self.subTest(bad=bad), self.assertRaises(RelayError):
                live_relay.branch_name(bad, 1)


class MailboxTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_only_the_answer_to_the_current_turn_counts(self):
        mailbox = Mailbox(self.folder, silence_seconds=0.5)
        mailbox.say(reply="أهلا")
        (self.folder / CUSTOMER).write_bytes(step(1, {"send": "بكام؟"}))
        self.assertEqual(mailbox.listen(), [{"send": "بكام؟"}])
        mailbox.say(reply="1500")
        self.assertEqual(mailbox.listen(), [{"end": "no answer in time"}])

    def test_a_relay_that_stopped_stops_the_lane(self):
        mailbox = Mailbox(self.folder)
        mailbox.say(turns=[])
        (self.folder / live_relay.RELAY_DONE).touch()
        with self.assertRaisesRegex(RelayError, "relay_stopped"):
            mailbox.listen()

    def test_the_model_key_never_leaves_through_the_branch(self):
        mailbox = Mailbox(self.folder, secret="very-secret")
        with self.assertRaisesRegex(RelayError, "credential"):
            mailbox.say(reply="the key is very-secret")
        self.assertFalse((self.folder / CLINIC).exists())


class RelayTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        subprocess.run(["git", "init", "-q", "--bare", str(self.root / "remote.git")], check=True)
        self.remote = f"file://{self.root / 'remote.git'}"
        self.folder = self.root / "live"
        self.folder.mkdir()

    def side(self, name):
        return Side(self.root / name, self.remote, "live-customer/abcd1234-1")

    def start(self):
        thread = threading.Thread(
            target=live_relay.serve, args=(self.folder, self.side("relay")),
            kwargs={"poll_seconds": 0.05, "silence_seconds": 20}, daemon=True,
        )
        thread.start()
        return thread

    def wait_for(self, condition):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail("nothing arrived")

    def test_a_broken_step_is_skipped_and_the_next_one_arrives(self):
        mailbox, customer, thread = Mailbox(self.folder, silence_seconds=20), self.side("customer"), self.start()
        mailbox.say(reply=None)
        self.wait_for(customer.fetch)
        customer.push({CUSTOMER: b"broken"})
        self.wait_for(lambda: customer.fetch() and customer.read(live_relay.REFUSED) is not None)
        self.assertIn(b"customer_step_not_json", customer.read(live_relay.REFUSED))
        self.assertFalse((self.folder / CUSTOMER).exists())
        customer.push({CUSTOMER: step(1, {"send": "أهلا"})})
        self.assertEqual(mailbox.listen(), [{"send": "أهلا"}])
        mailbox.close({"cases": []})
        self.wait_for(lambda: customer.fetch() and customer.read(live_relay.REPORT) is not None)
        customer.push({CUSTOMER: step(2, {"end": "read"})})
        thread.join(timeout=20)
        self.assertFalse(thread.is_alive() or customer.exists())

    def test_a_short_outage_does_not_end_the_lane(self):
        relay = self.side("relay")
        fetch, broken = relay.fetch, [RelayError("git_reset_failed")] * (live_relay.MAX_FAILURES - 1)

        def unreliable():
            if broken:
                raise broken.pop()
            return fetch()

        relay.fetch = unreliable
        mailbox, customer = Mailbox(self.folder, silence_seconds=20), self.side("customer")
        thread = threading.Thread(target=live_relay.serve, args=(self.folder, relay), kwargs={"poll_seconds": 0.05}, daemon=True)
        thread.start()
        mailbox.say(turns=[])
        self.wait_for(customer.fetch)
        customer.push({CUSTOMER: step(1, {"send": "أهلا"})})
        self.assertEqual(mailbox.listen(), [{"send": "أهلا"}])
        (self.folder / live_relay.RUNNER_DONE).touch()
        thread.join(timeout=20)
        self.assertFalse(thread.is_alive())

    def test_a_slow_git_is_a_failure_and_not_a_crash(self):
        with patch.object(live_relay.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 60)):
            side = object.__new__(Side)
            side.checkout, side.env = self.root, {}
            self.assertEqual(side.git("fetch", check=False).returncode, 124)

    def test_a_runner_that_stopped_early_leaves_no_branch(self):
        thread = self.start()
        Mailbox(self.folder).say(reply=None)
        self.wait_for(self.side("customer").exists)
        (self.folder / live_relay.RUNNER_DONE).touch()
        thread.join(timeout=20)
        self.assertFalse(thread.is_alive() or self.side("customer").exists())

    def test_an_old_branch_is_never_continued(self):
        self.side("somebody").push({CLINIC: b"{}"}, new=True)
        with self.assertRaisesRegex(RelayError, "already_exists"):
            live_relay.serve(self.folder, self.side("relay"))
        self.assertTrue(self.side("customer").exists())


class CardTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_live_customers()

    def test_the_round_is_what_the_owner_approved(self):
        cards = self.manifest["cases"]
        self.assertEqual(len(cards), 12)
        self.assertEqual(sum(card["language"] == "arabizi" for card in cards), 3)
        self.assertEqual(sum(bool(card["gaps"]) for card in cards), 8)
        self.assertGreaterEqual(max(gap["hours"] for card in cards for gap in card["gaps"]), 24 * 28)
        self.assertEqual(MAX_CUSTOMER_MESSAGES, 25)

    def test_a_card_with_a_mistake_is_refused(self):
        mistakes = {
            "no goal": lambda card: card.update(goal=" "),
            "unknown key": lambda card: card.update(hint="book it"),
            "gap without a label": lambda card: card.update(gaps=[{"hours": 5}]),
            "gap that is too long": lambda card: card.update(gaps=[{"hours": 24 * 71, "label": "x"}]),
            "unknown category": lambda card: card["expected"].update(handoff_categories=["angry"]),
            "no name": lambda card: card["fixture"].pop("customer_name"),
            "half a moved visit": lambda card: card.update(
                gaps=[{"hours": 5, "label": "x", "reception": {"note": "x", "move_visit_days": 2}}]
            ),
        }
        for name, change in mistakes.items():
            manifest = deepcopy(self.manifest)
            change(manifest["cases"][0])
            with self.subTest(mistake=name), self.assertRaises(ManifestError):
                validate_live_customers(manifest)

    def test_the_second_set_starts_on_fixed_days(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_2_PATH)
        cards = manifest["cases"]
        self.assertEqual([card["case_id"] for card in cards], [f"L{number}" for number in range(13, 19)])
        self.assertTrue(all("start" in card for card in cards))
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        mistakes = {
            "unknown day": lambda card: card["start"].update(weekday="someday"),
            "nothing": lambda card: card.update(start=None),
            "an hour that is a number": lambda card: card["start"].update(local_time=11),
            "no hour": lambda card: card["start"].pop("local_time"),
            "impossible hour": lambda card: card["start"].update(local_time="24:00"),
            "a booking day without a start": lambda card: card.pop("start"),
            "a booking before the start": lambda card: card["expected"]["bookings"][0].update(days_from_start=-1),
        }
        for name, change in mistakes.items():
            broken = deepcopy(manifest)
            change(broken["cases"][0])
            with self.subTest(mistake=name), self.assertRaises(ManifestError):
                validate_live_customers(broken)

    def test_the_third_set_and_what_the_clinic_does_in_its_gaps(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_3_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(19, 32)])
        self.assertTrue(all("start" in card for card in cards.values()))
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        # A person is never met twice, so what a fix did is seen with somebody new.
        names = [
            card["fixture"]["customer_name"][0]
            for path in (
                LIVE_CUSTOMERS_PATH, LIVE_CUSTOMERS_2_PATH, LIVE_CUSTOMERS_3_PATH, LIVE_CUSTOMERS_4_PATH,
                LIVE_CUSTOMERS_5_PATH, LIVE_CUSTOMERS_6_PATH, LIVE_CUSTOMERS_7_PATH, LIVE_CUSTOMERS_8_PATH,
                LIVE_CUSTOMERS_9_PATH, LIVE_CUSTOMERS_10_PATH, LIVE_CUSTOMERS_11_PATH,
                LIVE_CUSTOMERS_12_PATH,
            )
            for card in load_live_customers(path)["cases"]
        ]
        self.assertEqual(len(set(names)), len(names))
        mistakes = {
            "a taken time that is a number": ("L24", lambda card: card["gaps"][0].update(slot_taken=1)),
            "cancelled without a visit": ("L28", lambda card: card["fixture"].pop("own_appointments")),
            "cancelled in words": ("L28", lambda card: card["gaps"][0]["reception"].update(cancel_visit="yes")),
            "cancelled and moved": (
                "L28", lambda card: card["gaps"][0]["reception"].update(move_visit_days=7, local_time="19:00"),
            ),
        }
        for name, (case_id, change) in mistakes.items():
            broken = deepcopy(manifest)
            change(next(card for card in broken["cases"] if card["case_id"] == case_id))
            with self.subTest(mistake=name), self.assertRaises(ManifestError):
                validate_live_customers(broken)

    def test_the_fourth_set_is_everyday_work(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_4_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(32, 45)])
        self.assertTrue(all("start" in card for card in cards.values()))
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        # Not every customer books. These three only ask, move a visit or answer a reminder.
        self.assertEqual([key for key, card in cards.items() if not card["expected"]["bookings"]], ["L32", "L34", "L36"])
        # More than 48 hours without an answer of reception (BL-A30).
        silent = [key for key, card in cards.items() if any(gap["hours"] > 48 and "reception" not in gap for gap in card["gaps"])]
        self.assertEqual(silent, ["L34", "L40"])

    def test_the_fifth_set_meets_the_rewritten_instructions(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_5_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(45, 53)])
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        # Everybody ends with one visit, on the day that the card says.
        self.assertTrue(all("start" in card and len(card["expected"]["bookings"]) == 1 for card in cards.values()))
        # Two people (BL-A31) and buying a package are the only requests for reception.
        handed_over = {key: card["expected"]["handoff_categories"] for key, card in cards.items() if card["expected"]["handoff_categories"]}
        self.assertEqual(handed_over, {"L46": ["booking_exception"], "L52": ["customer_request"]})
        self.assertEqual([key for key, card in cards.items() if card["gaps"]], ["L45", "L46", "L50", "L52"])

    def test_the_sixth_set_brings_common_requests_that_no_live_run_met(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_6_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(53, 65)])
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        self.assertTrue(all("start" in card for card in cards.values()))
        # Everybody ends with one new visit, but L62 only wants more in the visit she has.
        self.assertEqual([key for key, card in cards.items() if len(card["expected"]["bookings"]) != 1], ["L62"])
        handed_over = {key: card["expected"]["handoff_categories"] for key, card in cards.items() if card["expected"]["handoff_categories"]}
        self.assertEqual(
            handed_over,
            {
                "L53": ["customer_request"], "L56": ["booking_exception"], "L57": ["booking_exception"],
                "L62": ["booking_exception"], "L63": ["medical"],
            },
        )
        # The gaps of L54 and L58 are only for a run that hands the question over. The others belong to the story.
        self.assertEqual([key for key, card in cards.items() if card["gaps"]], ["L53", "L54", "L56", "L57", "L58", "L63"])

    def test_the_seventh_set_asks_for_numbers_and_never_for_reception(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_7_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(65, 77)])
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        # One visit each, on a known day and hour. No handoff is right here, so each one in a run needs a reason.
        for key, card in cards.items():
            with self.subTest(card=key):
                (booking,) = card["expected"]["bookings"]
                self.assertTrue("start" in card and {"days_from_start", "local_time"} <= set(booking))
                self.assertEqual(card["expected"]["handoff_categories"], [])
        self.assertEqual([key for key, card in cards.items() if card["gaps"]], ["L69", "L70", "L73", "L75"])

    def test_the_eighth_set_hands_over_only_for_the_deposit(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_8_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(77, 89)])
        self.assertEqual(manifest["limits"], self.manifest["limits"])
        for key, card in cards.items():
            with self.subTest(card=key):
                self.assertEqual(len(card["expected"]["bookings"]), 2 if key == "L82" else 1)
                self.assertTrue(
                    all({"days_from_start", "local_time"} <= set(booking) for booking in card["expected"]["bookings"])
                )
                self.assertEqual(card["expected"]["handoff_categories"], ["customer_request"] if key == "L88" else [])
        self.assertEqual([key for key, card in cards.items() if card["gaps"]], ["L78", "L82", "L85", "L88"])

    def test_the_ninth_set_says_which_day_is_looked_up_first(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_9_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(89, 101)])
        # Its answers have twice the room, because thinking alone filled 2,048 tokens in 14 answers.
        self.assertEqual(manifest["limits"], {**self.manifest["limits"], "max_output_tokens_per_request": 4096})
        for key, card in cards.items():
            with self.subTest(card=key):
                (booking,) = card["expected"]["bookings"]
                first = card["expected"]["first_lookup_days_from_start"]
                # L92 asks for a day on which nothing is free, and books the day after it.
                self.assertIn(booking["days_from_start"], [3] if key == "L92" else first)
                start = WEEKDAYS.index(card["start"]["weekday"])
                self.assertEqual(WEEKDAYS[(start + booking["days_from_start"]) % 7], card["fixture"]["booking_weekday"])
                self.assertEqual(card["expected"]["handoff_categories"], ["customer_request"] if key == "L94" else [])
        self.assertEqual({key: card["expected"]["first_lookup_days_from_start"] for key, card in cards.items() if key in {"L90", "L92"}}, {"L90": [2, 3], "L92": [2]})
        self.assertEqual([key for key, card in cards.items() if card["gaps"]], ["L94", "L96", "L97", "L98"])
        mistakes = {
            "no day": lambda card: card["expected"].update(first_lookup_days_from_start=[]),
            "a day in words": lambda card: card["expected"].update(first_lookup_days_from_start=["tuesday"]),
            "a day before the start": lambda card: card["expected"].update(first_lookup_days_from_start=[-1]),
            "a day with no start to count from": lambda card: (
                card.pop("start"), card["expected"]["bookings"][0].pop("days_from_start"),
            ),
        }
        for name, change in mistakes.items():
            broken = deepcopy(manifest)
            change(broken["cases"][0])
            with self.subTest(mistake=name), self.assertRaises(ManifestError):
                validate_live_customers(broken)

    def test_the_tenth_set_says_which_service_is_asked_about_first(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_10_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(101, 113)])
        self.assertEqual(manifest["limits"], load_live_customers(LIVE_CUSTOMERS_9_PATH)["limits"])
        seed = Path(__file__).resolve().parents[3] / "backend/scripts/seed_realistic_aesthetic_clinic.py"
        catalog = set(re.findall(r'"slug": "([a-z0-9-]+)"', seed.read_text(encoding="utf-8")))
        for key, card in cards.items():
            with self.subTest(card=key):
                (booking,) = card["expected"]["bookings"]
                # What is booked was a right answer to the first question.
                self.assertLessEqual(set(booking["services"]), set(card["expected"]["first_services"]))
                self.assertLessEqual(set(card["expected"]["first_services"]), catalog)
                # The general service is never what any of them means.
                self.assertNotIn("laser-hair-removal", card["expected"]["first_services"])
                # L103 asks for a day on which nothing is free, and books the day after it.
                self.assertIn(
                    booking["days_from_start"],
                    [3] if key == "L103" else card["expected"]["first_lookup_days_from_start"],
                )
                start = WEEKDAYS.index(card["start"]["weekday"])
                self.assertEqual(WEEKDAYS[(start + booking["days_from_start"]) % 7], card["fixture"]["booking_weekday"])
                self.assertEqual(card["expected"]["handoff_categories"], [])
        self.assertEqual([key for key, card in cards.items() if card["gaps"]], ["L106", "L109", "L111"])
        for name, services in {"no service": [], "one text": "botox", "no name": [""]}.items():
            broken = deepcopy(manifest)
            broken["cases"][0]["expected"]["first_services"] = services
            with self.subTest(mistake=name), self.assertRaises(ManifestError):
                validate_live_customers(broken)

    def test_the_eleventh_set_says_which_bare_numbers_are_a_coming_date(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_11_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(113, 125)])
        self.assertEqual(manifest["limits"], load_live_customers(LIVE_CUSTOMERS_10_PATH)["limits"])
        seed = Path(__file__).resolve().parents[3] / "backend/scripts/seed_realistic_aesthetic_clinic.py"
        catalog = set(re.findall(r'"slug": "([a-z0-9-]+)"', seed.read_text(encoding="utf-8")))
        for key, card in cards.items():
            with self.subTest(card=key):
                (booking,) = card["expected"]["bookings"]
                self.assertLessEqual(set(booking["services"]), set(card["expected"]["first_services"]))
                self.assertLessEqual(set(card["expected"]["first_services"]), catalog)
                # L115 asks for a day on which nothing is free, and books the day before it.
                self.assertIn(
                    booking["days_from_start"], [4] if key == "L115" else card["expected"]["first_lookup_days_from_start"],
                )
                start = WEEKDAYS.index(card["start"]["weekday"])
                self.assertEqual(WEEKDAYS[(start + booking["days_from_start"]) % 7], card["fixture"]["booking_weekday"])
                self.assertEqual(card["expected"]["handoff_categories"], [])
        said = {key: card["start"].get("numbers") for key, card in cards.items()}
        self.assertEqual([key for key, numbers in said.items() if numbers is None], ["L118"])
        coming = [key for key, card in cards.items() if card["start"].get("coming_date")]
        self.assertEqual(coming, ["L113", "L114", "L115", "L124"])
        mistakes = {
            "no number": {"numbers": []}, "a number in words": {"numbers": ["6"]}, "no hour": {"numbers": [13]},
            "numbers that no two weeks are without": {"numbers": [1, 11]}, "not a yes or no": {"coming_date": 1},
            "two rules": {"booked_by": 12},
        }
        for name, change in mistakes.items():
            broken = deepcopy(manifest)
            broken["cases"][0]["start"].update(change)
            with self.subTest(mistake=name), self.assertRaises(ManifestError):
                validate_live_customers(broken)

    def test_the_twelfth_set_books_on_the_day_that_was_asked_for(self):
        manifest = load_live_customers(LIVE_CUSTOMERS_12_PATH)
        cards = {card["case_id"]: card for card in manifest["cases"]}
        self.assertEqual(list(cards), [f"L{number}" for number in range(125, 137)])
        self.assertEqual(manifest["limits"], load_live_customers(LIVE_CUSTOMERS_11_PATH)["limits"])
        seed = Path(__file__).resolve().parents[3] / "backend/scripts/seed_realistic_aesthetic_clinic.py"
        catalog = set(re.findall(r'"slug": "([a-z0-9-]+)"', seed.read_text(encoding="utf-8")))
        for key, card in cards.items():
            with self.subTest(card=key):
                (booking,) = card["expected"]["bookings"]
                self.assertLessEqual(set(booking["services"]) | set(card["expected"]["first_services"]), catalog)
                # L130 asks about one session and books another.
                self.assertEqual(set(booking["services"]) <= set(card["expected"]["first_services"]), key != "L130")
                self.assertIn(booking["days_from_start"], card["expected"]["first_lookup_days_from_start"])
                start = WEEKDAYS.index(card["start"]["weekday"])
                self.assertEqual(WEEKDAYS[(start + booking["days_from_start"]) % 7], card["fixture"]["booking_weekday"])
                self.assertEqual(card["expected"]["handoff_categories"], [])
        # Without the clinic's sentence their question belongs to reception (BL-A24).
        texts = {key: list(card["fixture"]["clinic_text"]) for key, card in cards.items() if "clinic_text" in card["fixture"]}
        self.assertEqual(texts, {"L125": [GENERAL_TEXT], "L126": ["laser-hair-removal-back-chest-men"]})


class CredentialTests(unittest.TestCase):
    def test_the_relay_does_not_start_with_the_model_key(self):
        """It can write to a public repository, so it never holds the key that the runner reads."""
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict("os.environ", {"OPENROUTER_API_KEY": "synthetic"}),
            patch("sys.argv", ["live_relay", folder]),
            self.assertRaisesRegex(RelayError, "the_relay_must_not_hold_the_model_credential"),
        ):
            live_relay.main()


if __name__ == "__main__":
    unittest.main()
