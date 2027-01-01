"""The whole three months, free: the real runtime, services and PostgreSQL, with a script in place of every person.

The calendar is moved so that it starts months after the real day. Whatever still reads the real clock
then leaves a date that stands out. This proves that the clinic, its events, its reception and its file
work, and that every booking of the story can be made. It says nothing about the model.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace

import pytest
from app.agent_v3.model_gateway import Call, FakeModel, Reply
from app.agent_v3.tools.registry import Gate
from app.core.config import settings
from app.models.appointment import Appointment
from app.models.crm_task import CRMTask
from sqlalchemy import create_engine, select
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


def test_the_report_says_when_a_conversation_came_back(whole):
    _story, _people, reports, _state = whole
    events = {
        record["case_id"]: [event["happened"] for event in record["events"]] for report in reports for record in report["cases"]
    }
    back = {key for key, lines in events.items() if any("48 hours" in line for line in lines)}
    assert {"T05-3", "T13-2", "T17-3"} <= back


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


def test_a_fault_stops_the_stage_once_and_keeps_the_plan_of_reception(clinic, later_story):
    """T02 needs reception. The Agent fails first, and the run ends on the error of the gateway."""
    story, weeks = later_story
    people, first = Everybody(story, weeks), STAGE_SCOPES[0]
    good, failed = people.model, []

    def model(conversation):
        plans = people.left[conversation.case["id"]]
        if not failed and plans and plans[0][0] == "handoff":
            failed.append(conversation.case["id"])
            conversation.gateway_errors.append("usage_missing")
            return FakeModel()  # No answer at all.
        return good(conversation)

    people.model, saved = model, []
    options = {"save": saved.append, "broken": {"usage_missing"}}
    report = three_months.run_stage(clinic, story, first, pilot.Conversation, people.model, people, **options)
    assert (report["stopped"], len(failed)) == ("usage_missing", 1)
    (stopped,) = [case for case in report["open_cases"] if case["case_id"] == failed[0]]
    assert stopped["gateway_errors"] == ["usage_missing"] and stopped["turns"]
    rest = three_months.run_stage(
        clinic, story, first, pilot.Conversation, people.model, people, earlier=json.loads(json.dumps(saved[-1], default=str)), **options,
    )
    assert rest["stopped"] is None and rest["open_cases"] == []
    (record,) = [case for case in rest["cases"] if case["case_id"] == failed[0]]
    assert record["turns_of_an_earlier_run"] == len(stopped["turns"])
    assert record["checks"]["handoff_categories"][0] == "agent_uncertain" and len(record["checks"]["handoff_categories"]) == 2
    screens = [said["waiting"][failed[0][:3]] for said in people.said if said["to"] == "reception" and failed[0][:3] in said["waiting"]]
    assert screens[0]["note"] is None and any(screen["note"] for screen in screens)


def test_a_full_day_is_filled_around_what_is_booked(clinic, later_story):
    story, weeks = later_story
    people = Everybody(story, weeks)
    (event,) = [event for event in story["events"] if event["kind"] == "full"]
    with clinic.connect() as connection:
        outer = connection.begin()
        db = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        clock = three_months.ClinicClock(three_months.local(story["opens"]))
        stage = three_months.Stage(db, story, clock, pilot.Conversation, people.model, people, 1)
        stage.open()
        start = three_months.local(event["from"]) + timedelta(hours=1)
        stage.clinic._visit(stage._scene("T01").patient.id, event, start, "confirmed")
        stage.clinic.happen(event, [])
        visits = sorted(
            (visit.start_at, visit.end_at)
            for visit in db.scalars(select(Appointment).where(Appointment.start_at >= three_months.local(event["from"])))
            if visit.end_at <= three_months.local(event["to"])
        )
        db.close()
        outer.rollback()
    assert len(visits) == 3 and visits[0][0] == three_months.local(event["from"])
    assert all(before[1] == after[0] for before, after in pairwise(visits))


@pytest.fixture
def opened(clinic, later_story):
    """A stage on its first day, outside the play."""
    story, weeks = later_story
    people = Everybody(story, weeks)
    with clinic.connect() as connection:
        outer = connection.begin()
        db = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        clock = three_months.ClinicClock(three_months.local(story["opens"]))
        with three_months.clinic_time(clock):
            stage = three_months.Stage(db, story, clock, pilot.Conversation, people.model, people, 1)
            stage.open()
            yield stage
        db.close()
        outer.rollback()


def test_a_full_day_has_no_time_left_until_the_branch_closes(opened):
    """Closing time is the last start (BL-A01), so a day that is filled until closing still has one."""
    (event,) = [event for event in opened.story["events"] if event["kind"] == "full"]
    scene = opened._scene("T12")
    day, clock = event["from"].split()
    args = Agent(SimpleNamespace(scene=scene)).at(event["branch"]).find(event["service"], time=None).arguments

    def last_start():
        gate = Gate(opened.db, scene.workspace, scene.conversation, scene.patient, opened.clock.now)
        found = gate.execute(Call("find_availability", {**args, "requested_date": day}))
        return max((window["end_local"][-5:] for window in found["data"]["dynamic_windows"]), default="")

    assert last_start() > clock
    opened.clinic.happen(event, [])
    assert last_start() <= clock


def test_a_task_that_reception_closed_before_is_not_given_again(opened):
    """In the second week reception answered T13 eight days before the event that closes her task."""
    (key,) = [f"event {index}" for index, event in enumerate(opened.story["events"]) if event["kind"] == "tasks"]
    scene = opened._scene("T13")
    opened._on_event(key)
    assert opened.jobs == [] and [line["what"] for line in opened.log] == ["nothing to finish"]
    opened.db.add(
        CRMTask(
            workspace_id=scene.workspace.id, patient_id=scene.patient.id, conversation_id=scene.conversation.id,
            title="طلب ما اتقفلش", status="pending", due_at=opened.clock.now,
        )
    )
    opened.db.flush()
    opened._on_event(key)
    assert [(job["who"], job["kind"]) for job in opened.jobs] == [("T13", "tasks")]


def test_the_time_of_a_stage_ends_it_with_its_file(clinic, later_story):
    story, weeks = later_story
    people, saved = Everybody(story, weeks), []
    report = three_months.run_stage(
        clinic, story, STAGE_SCOPES[0], pilot.Conversation, people.model, people, save=saved.append, seconds=-1,
    )
    assert report["stopped"] == "stage_time_is_over" and saved and people.said == []
