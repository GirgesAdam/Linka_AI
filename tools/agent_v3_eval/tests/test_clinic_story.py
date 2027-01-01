"""The three months of one clinic, their checks and the rounds of their exchange. No database and no model."""

import json
import unittest
from copy import deepcopy
from datetime import date

from tools.agent_v3_eval import live_relay
from tools.agent_v3_eval.clinic_story import (
    episodes,
    load_story,
    shifted,
    validate_story,
    week_of,
)
from tools.agent_v3_eval.pilot_manifest import ManifestError

DAYS = ("الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الأحد")
DAYS_ARABIZI = ("etneen", "talat", "arba3", "khamees", "gom3a", "sabt", "7ad")


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.story = load_story()

    def test_the_size_that_the_owner_approved(self):
        played = episodes(self.story).values()
        self.assertEqual((len(self.story["customers"]), len(played)), (28, 89))
        self.assertEqual(sum(episode["messages"] for episode in played), 708)
        self.assertEqual(sum(len(episode.get("reception", [])) for episode in played), 20)
        calls = [who for event in self.story["events"] if event["kind"] == "calls" for who in event["customers"]]
        self.assertEqual(sorted(calls), ["T06", "T09", "T15", "T16"])
        self.assertEqual({week_of(self.story, episode["at"]) for episode in played}, set(range(1, 14)))

    def test_every_named_day_is_the_day_of_its_date(self):
        for customer in self.story["customers"]:
            names = DAYS_ARABIZI if customer["language"] == "arabizi" else DAYS
            for episode in customer["episodes"]:
                for want in episode["wants"]:
                    with self.subTest(episode=episode["id"]):
                        self.assertIn(names[date.fromisoformat(want["day"]).weekday()], episode["situation"])

    def test_a_whole_number_of_weeks_later_every_weekday_stays(self):
        later = validate_story(shifted(self.story, 52))
        self.assertEqual(later["opens"], "2028-01-08 09:00")
        for key, episode in episodes(later).items():
            before = date.fromisoformat(episodes(self.story)[key]["at"][:10])
            self.assertEqual((date.fromisoformat(episode["at"][:10]) - before).days, 364)
            self.assertEqual(episode["situation"], episodes(self.story)[key]["situation"])

    def test_a_typo_is_found_before_a_run(self):
        def broken(change):
            story = deepcopy(self.story)
            change(story)
            return story

        first = lambda story: story["customers"][0]["episodes"][0]
        changes = {
            "a booking in the past": lambda s: first(s)["wants"][0].update(day="2027-01-01"),
            "unknown branch": lambda s: first(s)["wants"][0].update(branch="maadi"),
            "outside the three months": lambda s: first(s).update(at="2027-05-01 10:00"),
            "unknown event": lambda s: s["events"][0].update(kind="party"),
            "events out of order": lambda s: s["events"].reverse(),
            "the approved guard": lambda s: s["limits"].update(max_requests=1_001),
            "a last name": lambda s: s["customers"][1]["name"].__setitem__(1, s["customers"][0]["name"][1]),
            "do not cover every week": lambda s: s["stages"].update(three_months_week_2=[2, 3]),
            "nothing to answer with": lambda s: s["customers"][0]["episodes"][2]["reception"][0].pop("knows"),
            "status and authorization": lambda s: s.update(live_api_authorized=False),
        }
        for problem, change in changes.items():
            with self.subTest(problem=problem), self.assertRaisesRegex(ManifestError, problem):
                validate_story(broken(change))


def in_a_round(**by):
    return json.dumps({"answers": 3, "by": by}, ensure_ascii=False).encode()


class RoundTests(unittest.TestCase):
    def test_every_known_step_of_both_sides_is_read(self):
        customer = [{"send": ["أهلا", "بكام؟"]}, {"press": True}, {"press": "old"}, {"wait": True}, {"end": "done"}]
        reception = [
            {"look": {"service": "hydrafacial", "branch": "new-cairo", "day": "2027-02-14"}},
            {"move": {"visit": "1a2b3c4d", "day": "2027-02-14", "time": "13:00"}},
            {"sell_package": {"service": "hydrafacial", "sessions": 2}},
            {"reply": "تمام"}, {"resolve": {"conversation": "open", "note": "خلص"}}, {"done": True},
        ]
        value = live_relay.read_customer(in_a_round(T01=customer, T02=reception))
        self.assertEqual(value, {"answers": 3, "by": {"T01": customer, "T02": reception}})

    def test_everything_else_is_refused(self):
        refused = [
            in_a_round(), in_a_round(T01=[]), in_a_round(Ahmed=[{"wait": True}]), in_a_round(T01=[{"wait": "yes"}]),
            in_a_round(T01=[{"run": "ls"}]), in_a_round(T01=[{"press": "new"}]), in_a_round(T01=[{"reply": "{{price}}"}]),
            in_a_round(T01=[{"move": {"visit": 5}}]), in_a_round(T01=[{"move": {"sql": "x"}}]), in_a_round(T01=[{"move": "x"}]),
            in_a_round(T01=[{"sell_package": {"sessions": "6"}}]), in_a_round(T01=[{"wait": True}] * 7),
            in_a_round(T01=[{"send": "a", "wait": True}]), json.dumps({"by": {"T01": [{"wait": True}]}}).encode(),
            json.dumps({"answers": 1, "by": {"T01": [{"wait": True}]}, "steps": []}).encode(),
        ]
        for body in refused:
            with self.subTest(body=body[:80]), self.assertRaises(live_relay.RelayError):
                live_relay.read_customer(body)

    def test_the_answer_of_the_other_exchange_is_refused(self):
        round_, one = in_a_round(T01=[{"wait": True}]), json.dumps({"answers": 3, "steps": [{"send": "أهلا"}]}).encode()
        for body, a_round in ((one, True), (round_, False)):
            with self.subTest(a_round=a_round), self.assertRaises(live_relay.RelayError):
                live_relay.read_customer(body, a_round)
            live_relay.read_customer(body, not a_round)
            live_relay.read_customer(body, live_relay.wants_a_round({"state": "closed"}))


if __name__ == "__main__":
    unittest.main()
