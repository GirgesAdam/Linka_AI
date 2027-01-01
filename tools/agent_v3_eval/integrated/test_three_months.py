"""The whole three months, free: the real runtime, services and PostgreSQL, with a script in place of every person.

The calendar is moved so that it starts months after the real day. Whatever still reads the real clock
then leaves a date that stands out. This proves that the clinic, its events, its reception and its file
work, and that every booking of the story can be made. It says nothing about the model.
"""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from app.agent_v3.model_gateway import FakeModel, Reply
from app.core.config import settings
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from tools.agent_v3_eval.clinic_story import STAGE_SCOPES, episodes, load_story, shifted
from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated import three_months
from tools.agent_v3_eval.integrated.seed import isolated
from tools.agent_v3_eval.integrated.test_pilot_replay import (
    Agent,
    confirm_attendance,
    show,
)

NEW_CAIRO, HYDRAFACIAL = "new-cairo", "hydrafacial"


def move(day, time):
    return lambda screen: {
        "move": {"visit": [row for row in screen["visits"] if row["status"] in {"pending", "confirmed"}][-1]["visit"], "day": day, "time": time}
    }


def cancel(screen):
    return {"cancel": {"visit": screen["visits"][-1]["visit"]}}


def sell(service):
    return lambda screen: {"sell_package": {"service": service, "sessions": 6}}


def book(time, **more):
    visit = {"service": HYDRAFACIAL, "branch": NEW_CAIRO, "doctor": "mariam", "day": "2027-02-14", "time": time, **more}
    return lambda screen: {"book": visit}


# What the person at reception decides in the live stages. In the order of the requests of each customer.
WORK = {
    "T01": [[sell("laser-hair-removal-underarm")]],
    "T02": [[move("2027-02-11", "13:00")]],
    "T03": [[move("2027-03-30", "18:00")]],
    "T06": [[move("2027-03-07", "21:00")]],
    "T08": [[cancel]],
    "T09": [[move("2027-03-30", "19:00")]],
    "T10": [[sell("laser-hair-removal-bikini")]],
    "T15": [[move("2027-01-23", "18:00")]],
    "T16": [[move("2027-02-10", "13:00")]],
    "T18": [[book("13:00"), book("14:00", **{"for": "مروان"})]],
}


class Everybody:
    """All the people of the clinic, and the Agent's model. Nobody reads a reply."""

    def __init__(self, story, weeks, silent_at=None):
        self.episodes, self.weeks, self.silent_at = episodes(story), weeks, silent_at
        self.left = {key: self.script(episode) for key, episode in self.episodes.items()}
        self.work = {who: list(steps) for who, steps in WORK.items()}
        self.said, self.kept, self.refused = [], None, []

    @staticmethod
    def script(episode):
        plans = [("handoff", plan) for plan in episode.get("reception", [])]
        confirms = [("confirm", None)] if "confirms" in episode else []
        return [*confirms, *plans[:1], *[("book", want) for want in episode["wants"]], *plans[1:]]

    # -- the mailbox

    def say(self, **clinic):
        self.said.append(json.loads(json.dumps(clinic, ensure_ascii=False, default=str)))

    def keep(self, report):
        self.kept = report

    def listen(self):
        if len(self.said) == self.silent_at:
            return [{"end": "no answer in time"}]
        said = self.said[-1]
        play = self.customer if said["to"] == "customers" else self.reception
        return {who: play(who, told) for who, told in said["waiting"].items()}

    def customer(self, _who, told):
        episode = self.episodes[told["conversation"]]
        if told["turns"] and told["turns"][-1]["button_shown"]:
            return [{"press": True}]
        if episode.get("later", {}).get("what") in told["happened"]:
            return [{"send": "لسه مستنية"}, {"wait": True}]
        if told["with_reception"]:
            answered = any(line.startswith("الاستقبال رد") for line in told["happened"])
            return [{"end": "answered"}] if answered else [{"wait": True}]
        # An episode without a booking or a request is one question.
        return [{"send": "السلام عليكم"}] if self.left[told["conversation"]] or not told["turns"] else [{"end": "done"}]

    def reception(self, who, screen):
        if screen["kind"] == "tasks":
            return [{"finish_task": screen["note"]}]
        if screen["kind"] == "conversation" and screen["messages"][-1]["from"] == "staff":
            return [{"done": True}]
        if not screen["note"]:
            self.refused.append((who, screen["request"], screen["messages"][-2:]))  # No plan of the story sent it here.
            return [{"reply": "هنراجع ونرد عليك"}, {"resolve": {"conversation": "open", "note": "خلص"}}]
        work = [self.dated(step(screen)) for step in self.work[who].pop(0)] if self.work.get(who) else []
        if screen["kind"] == "calls":
            return work
        answer = [*work, {"reply": screen["note"]}]
        return answer if screen["then"] == "leave" else [*answer, {"resolve": {"conversation": screen["then"], "note": "خلص"}}]

    def dated(self, step):
        return shifted(step, self.weeks)

    # -- the model

    def model(self, conversation):
        if conversation.inbound.in_reply_to_message_id is not None:
            return FakeModel()  # A button. Any model call would fail the turn.
        left = self.left[conversation.case["id"]]
        if not left or conversation.handed_off:
            return FakeModel(Reply("تحت أمر حضرتك."))
        agent, (kind, wanted) = Agent(conversation), left.pop(0)
        if kind == "confirm":
            return FakeModel(agent.appointments(), confirm_attendance, Reply("تم تأكيد حضور حضرتك."))
        if kind == "handoff":
            return FakeModel(agent.handoff("العميل محتاج رد من العيادة", wanted["category"]))
        agent = agent.at(wanted["branch"])
        agent.day = wanted["day"]

        def shown(context, results):
            if results[-1]["outcome"] != "ok":
                self.refused.append((conversation.case["id"], results[-1]))
            return show(context, results)

        terms = {"time": wanted["time"], "doctor": wanted.get("doctor")}
        return FakeModel(agent.find(wanted["services"][0], **terms), agent.plan(*wanted["services"], **terms), shown)


@pytest.fixture(scope="module")
def clinic():
    engine = create_engine(settings.database_url)
    isolated(engine)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "agent_runtime_mode", "v3")
        patch.setattr(settings, "agent_v3_clinics", settings.agent_v3_clinics)  # The stage names its own clinic.
        yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def later_story():
    story, weeks = load_story(), 52
    while datetime.fromisoformat(shifted(story, weeks)["opens"]).replace(tzinfo=UTC) < datetime.now(UTC) + timedelta(days=200):
        weeks += 52
    return shifted(story, weeks), weeks


def play(engine, story, people, scope, earlier=None):
    saved = []
    report = three_months.run_stage(
        engine, story, scope, pilot.Conversation, people.model, people, earlier=earlier, save=saved.append,
    )
    return report, json.loads(json.dumps(saved[-1], ensure_ascii=False))


@pytest.fixture(scope="module")
def whole(clinic, later_story):
    story, weeks = later_story
    people, reports, state = Everybody(story, weeks), [], None
    for scope in STAGE_SCOPES:
        report, state = play(clinic, story, people, scope, state)
        assert report["stopped"] is None, f"{scope}: {report['stopped']} {report['log'][-3:]}"
        assert people.refused == [], f"{scope}: {len(people.refused)} {people.refused[:3]}"
        reports.append(report)
    return story, people, reports, state


def test_every_conversation_of_the_story_can_be_played(whole):
    story, people, reports, _state = whole
    records = {record["case_id"]: record for report in reports for record in report["cases"]}
    assert set(records) == set(episodes(story)) and len(records) == 89
    wrong = {
        key: (record["critical_failures"], record["mechanical_failures"], record["checks"]["booking_terms"], record["checks"]["handoff_categories"])
        for key, record in records.items()
        if record["mechanical_result"] != "ready_for_human_review"
    }
    assert wrong == {}, json.dumps(wrong, ensure_ascii=False, default=str)
    assert sum(len(left) for left in people.left.values()) == 0
    assert sum(len(record["checks"]["bookings"]) for record in records.values()) == sum(
        len(episode["wants"]) for episode in episodes(story).values()
    )


def test_the_clinic_stays_right_for_three_months(whole):
    _story, people, reports, _state = whole
    weeks = reports[-1]["weeks"]
    assert list(weeks) == [str(week) for week in range(1, 14)]
    for week, facts in weeks.items():
        assert facts["double_bookings"] == [] and facts["packages_below_zero"] == [], week
    # A visit that the clinic can no longer keep is found, and reception moved each of them in time.
    assert weeks["13"]["visits_that_cannot_happen"] == []
    left = {(row["package"], row["bought"], row["left"]) for row in weeks["13"]["packages"]}
    assert {(name.split(" · ")[0].split("باقة ")[-1], bought, rest) for name, bought, rest in left} == {
        ("ليزر إزالة الشعر - إبط", 6, 0), ("ليزر إزالة الشعر - إبط", 6, 5),
        ("ليزر إزالة الشعر - بكيني", 6, 3), ("كربون ليزر بيل", 4, 3),
    }
    screens = [said["waiting"] for said in people.said if said["to"] == "reception"]
    assert not [line for screen in screens for told in screen.values() for line in told["results"] if "not done" in line]
    log = [line["what"] for report in reports for line in report["log"]]
    assert log.count("no show") == 2 and not [line for line in log if "nothing deducted" in line or "did not finish" in line]
    assert sum("350 pulses used" in line for line in log) == 2


def test_nobody_answers_and_the_request_becomes_a_task(whole):
    _story, people, reports, _state = whole
    assert [row["customer"] for row in reports[0]["weeks"]["1"]["open_requests"]] == ["دنيا المنياوي"]
    assert [row["customer"] for row in reports[1]["weeks"]["2"]["open_tasks"]] == ["دنيا المنياوي"]
    assert reports[2]["weeks"]["3"]["open_tasks"] == []
    shown = [who for said in people.said if said["to"] == "reception" and said["week"] == 1 for who in said["waiting"]]
    assert "T13" not in shown and "T27" in shown


def test_each_side_sees_only_its_own(whole):
    story, people, _reports, _state = whole
    situations = [episode["situation"] for episode in episodes(story).values()]
    for said in people.said:
        body = json.dumps(said, ensure_ascii=False)
        assert not [text for text in situations if text in body]
        for told in said["waiting"].values():
            assert ("request" in told) is (said["to"] == "reception")


def real_times(tables):
    """Where a saved clinic holds the real day, by table and column."""
    now, found = datetime.now(UTC), set()
    for table, rows in tables.items():
        for row in rows:
            for name, value in re.findall(r'"(\w+)": "(\d{4}-\d\d-\d\d[T ][\d:.]+(?:[+-]\d\d:\d\d)?)"', row):
                moment = datetime.fromisoformat(value)
                moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
                if abs(moment - now) < timedelta(days=3):
                    found.add((table, name))
    return found


def test_nothing_reads_the_real_clock(whole, clinic):
    with Session(clinic) as db:
        seeded = real_times(three_months.save_tables(db))
    # A trigger of the database dates this note for the accounts. Neither the Agent nor this reception reads it.
    by_the_database = {("vault_pending_payments", "created_at")}
    assert sorted(real_times(whole[3]["tables"]) - seeded - by_the_database) == []


def test_the_file_is_the_whole_clinic(whole, clinic):
    _story, _people, reports, state = whole
    assert three_months.checksum(state) == reports[-1]["state_sha256"]
    with Session(clinic) as db:
        three_months.restore_tables(db, state["tables"])
        assert three_months.save_tables(db) == state["tables"]
        db.rollback()


def test_a_silent_round_pauses_the_stage_and_nothing_is_played_twice(clinic, later_story):
    story, weeks = later_story
    first = STAGE_SCOPES[0]
    people = Everybody(story, weeks, silent_at=9)
    report, state = play(clinic, story, people, first)
    assert (report["stopped"], report["status"]) == ("nobody_answered_the_round", "stopped_for_review")
    assert any(customer["episode"] for customer in state["customers"].values())
    people.silent_at = None
    with pytest.raises(three_months.StageError, match="does_not_lead"):
        play(clinic, story, people, STAGE_SCOPES[1], state)
    rest, _state = play(clinic, story, people, first, state)
    assert rest["stopped"] is None
    records = [*report["cases"], *rest["cases"]]
    assert sorted(record["case_id"] for record in records) == sorted(
        key for key, episode in episodes(story).items() if episode["at"] < (
            datetime.fromisoformat(story["opens"]) + timedelta(days=7)
        ).isoformat(" ")[:10]
    )
    assert [record["case_id"] for record in records if record["mechanical_result"] != "ready_for_human_review"] == []


def test_the_time_of_a_stage_ends_it_with_its_file(clinic, later_story):
    story, weeks = later_story
    people, saved = Everybody(story, weeks), []
    report = three_months.run_stage(
        clinic, story, STAGE_SCOPES[0], pilot.Conversation, people.model, people, save=saved.append, seconds=-1,
    )
    assert report["stopped"] == "stage_time_is_over" and saved and people.said == []
