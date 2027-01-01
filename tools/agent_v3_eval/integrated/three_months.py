"""Play some weeks of one clinic that stays: the same customers, calendar and reception, for three months.

The story holds the dates. A person plays the customers and another person plays reception, both live,
and each sees only what that side sees in the real clinic. The Agent sees the messages and the clinic
data, never the story. One run plays one stage. It hands the whole clinic to the next one as a file.
"""

from __future__ import annotations

import hashlib
import json
import time
import traceback
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

from app.agent_v3.context import ref
from app.agent_v3.reply import ConfirmationButton
from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposal
from app.models.appointment import Appointment
from app.models.handoff_request import HandoffRequest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tools.agent_v3_eval.clinic_story import episodes, week_of
from tools.agent_v3_eval.integrated import pilot_fixtures as fixtures
from tools.agent_v3_eval.integrated.clinic_clock import ClinicClock, clinic_time
from tools.agent_v3_eval.integrated.clinic_life import (
    CAIRO,
    COMING,
    Clinic,
    ReceptionProblem,
    buttons,
    local,
    shown,
)
from tools.agent_v3_eval.integrated.live_customers import (
    LiveConversation,
    critical_failures,
    runtime_failures,
)
from tools.agent_v3_eval.live_relay import Mailbox
from tools.agent_v3_eval.pilot_grading import compare_proposal, unclear_for_reception
from tools.agent_v3_eval.pilot_manifest import MAX_CUSTOMER_MESSAGES

# The job ends after 300 minutes, and a cancelled job hands nothing over. What is left holds the setup,
# one silent round that began at the last moment, the ten minutes in which the report is read, and the upload.
STAGE_SECONDS = 250 * 60
# Several customers are written in one round, so the silence that pauses a stage is longer than a lane's.
ROUND_SILENCE_SECONDS = 25 * 60
REQUESTS_KEPT = 30  # A stage pauses between two conversations, not in the middle of a turn that has no request left.
WRITING_SECONDS = 40  # The clinic's time between two messages of a round.
REMINDER = timedelta(hours=6)
ROUNDS_BEFORE_GIVING_UP = 6
UNPLANNED = {"then": "open", "after_hours": 0.5}


class StageError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------------- the clinic as one file


def _tables(db: Session) -> list[str]:
    return list(
        db.scalars(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
                "AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version' ORDER BY table_name"
            )
        )
    )


def save_tables(db: Session) -> dict[str, list[str]]:
    """Every row of the disposable database, as PostgreSQL writes it. It holds synthetic people only."""
    db.flush()
    return {
        table: list(db.scalars(text(f'SELECT to_jsonb(r)::text AS body FROM "{table}" r ORDER BY body')))
        for table in _tables(db)
    }


def restore_tables(db: Session, saved: dict[str, list[str]]) -> None:
    """Put the saved clinic in place of the seeded one. The rules of the tables rest meanwhile."""
    tables = _tables(db)
    if set(tables) != set(saved):
        raise StageError("the_saved_clinic_has_other_tables")
    db.execute(text("SET LOCAL session_replication_role = replica"))
    db.execute(text("TRUNCATE " + ", ".join(f'"{table}"' for table in tables)))
    for table, rows in saved.items():
        if rows:
            insert = text(f'INSERT INTO "{table}" SELECT * FROM jsonb_populate_record(NULL::"{table}", CAST(:body AS jsonb))')
            db.execute(insert, [{"body": row} for row in rows])
    db.execute(text("SET LOCAL session_replication_role = origin"))
    db.expire_all()


def checksum(state: dict) -> str:
    return hashlib.sha256(json.dumps(state, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------------------- one customer


class Visit(LiveConversation):
    """One conversation of a customer who comes back. The clinic's clock dates the rows itself."""

    # What an earlier run played and paid for, when this conversation was open at a pause.
    earlier_turns = earlier_errors = 0

    def _stamp(self) -> None:
        self.scene.db.commit()

    @property
    def with_reception(self) -> bool:
        """What the customer knows. Before they write, an old request may still hold the conversation (BL-A30)."""
        return self.conversation.handed_off and self.customer_messages > 0

    def finish(self) -> dict:
        """Every turn is already counted, and what the clinic did after the last one is not the Agent's."""
        self.before = fixtures.snapshot(self.scene)
        return super().finish()


@dataclass
class Customer:
    """What the stage knows about one customer. All of it can be written to the file."""

    id: str
    episode: str | None = None
    started: str | None = None
    waiting: bool = False  # The customer said that they wait for somebody.
    later_at: str | None = None  # They write again then, also when nobody answered.
    later_used: bool = False
    plans_used: int = 0
    plan: dict | None = None
    inbox_at: str | None = None  # When reception sees the conversation. Never, when nobody looks.
    rounds: int = 0
    results: list[str] = field(default_factory=list)
    news: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    told: int = 0
    unanswered: int = 0
    saved: dict | None = None  # The conversation that a pause interrupted.


class Stage:
    def __init__(
        self, db, story, clock, conversation_type, model_factory, mailbox, last_week: int, *,
        spend_guard=None, broken=(), save: Callable[[dict], None] = lambda state: None, until: float | None = None,
    ) -> None:
        self.db, self.story, self.clock, self.mailbox, self.last_week = db, story, clock, mailbox, last_week
        self.conversation_type, self.model_factory = conversation_type, model_factory
        self.spend_guard, self.broken, self.save, self.until = spend_guard, set(broken), save, until
        self.episodes = episodes(story)
        self.cards = {customer["id"]: customer for customer in story["customers"]}
        self.clinic = Clinic(db, story, clock)
        self.customers: dict[str, Customer] = {}
        self.scenes: dict[str, fixtures.Scene] = {}
        self.talks: dict[str, Visit] = {}
        self.records: list[dict] = []
        # Written to the file as they are.
        self.done: list[str] = []
        self.reminded: list[str] = []
        self.missed: list[str] = []
        self.hours: list = []
        self.jobs: list[dict] = []  # What an event gives reception to do, beside the inbox.
        self.weeks: dict[str, dict] = {}
        self.log: list[dict] = []
        settings.agent_v3_clinics = (str(self.clinic.workspace.id),)

    # ------------------------------------------------------------------- opening and the file

    def open(self) -> None:
        self.clinic.open()
        for card in self.cards.values():
            if card["history"]:
                self.clinic.remember(card, self._scene(card["id"]))

    def resume(self, state: dict) -> None:
        for name in ("done", "reminded", "missed", "hours", "jobs", "weeks"):
            setattr(self, name, state[name])
        self.customers = {key: Customer(**value) for key, value in state["customers"].items()}
        for customer in self.customers.values():
            self._scene(customer.id)
            if customer.episode is not None:
                self._talk(customer)

    def state(self) -> dict:
        for customer in self.customers.values():
            if talk := self.talks.get(customer.id):
                conversation = talk.conversation
                customer.saved = {
                    "turns": conversation.turns,
                    "gateway_errors": conversation.gateway_errors,
                    "model_answers": conversation.model_answers,
                    "confirmations": conversation.confirmations,
                    "writes_without_confirmation": conversation.writes_without_confirmation,
                    "reply_after_handoff": conversation.reply_after_handoff,
                    "customer_messages": talk.customer_messages,
                    "effects": talk.effects,
                }
        state = {
            "story": self.story["version"],
            "opens": self.story["opens"],
            "clock": self.clock.now.isoformat(),
            **{name: getattr(self, name) for name in ("done", "reminded", "missed", "hours", "jobs", "weeks")},
            "customers": {key: asdict(value) for key, value in self.customers.items()},
            "tables": save_tables(self.db),
        }
        return json.loads(json.dumps(state, ensure_ascii=False, default=str))

    # ------------------------------------------------------------------------- conversations

    def _scene(self, who: str) -> fixtures.Scene:
        if who not in self.scenes:
            self.scenes[who] = self.clinic.meet(self.cards[who])
            self.customers.setdefault(who, Customer(who))
        return self.scenes[who]

    def _talk(self, customer: Customer) -> Visit:
        """The runner's own conversation for this episode, with what the customer's screen still shows."""
        scene, episode = self._scene(customer.id), self.episodes[customer.episode]
        conversation = self.conversation_type(scene, episode, self.model_factory)
        for display_id, message_id, proposal_id in buttons(self.db, scene.conversation.id):
            proposal = ref("proposal", self.db.get(V3BookingProposal, proposal_id))
            conversation.sink.buttons.append(ConfirmationButton(display_id, message_id, proposal, "تأكيد الحجز"))
        conversation.handed_off = scene.conversation.owner_type != "ai"
        talk = self.talks[customer.id] = Visit(conversation, {"gaps": []})
        if saved := customer.saved:
            talk.effects, talk.customer_messages = saved.pop("effects"), saved.pop("customer_messages")
            for name, value in saved.items():
                setattr(conversation, name, value)
            customer.saved = None
            talk.earlier_turns, talk.earlier_errors = len(conversation.turns), len(conversation.gateway_errors)
        return talk

    def _begin(self, episode_id: str) -> None:
        who = episode_id.split("-")[0]
        self._scene(who)
        customer = self.customers[who]
        if customer.episode is not None:
            self._end(customer, "the next conversation began")
        customer.episode, customer.started = episode_id, self.clock.now.isoformat()
        customer.waiting, customer.later_at, customer.later_used = False, None, False
        customer.plans_used, customer.plan, customer.told, customer.unanswered = 0, None, 0, 0
        customer.events = []
        self._talk(customer)

    def _tell(self, customer: Customer, line: str) -> None:
        customer.news.append(line)
        self._record(customer, line)

    def _record(self, customer: Customer, line: str, after_turn: int | None = None) -> None:
        talk = self.talks.get(customer.id)
        turns = len(talk.conversation.turns) if talk else 0
        after = turns if after_turn is None else after_turn
        customer.events.append({"after_turn": after, "at": shown(self.clock.now), "happened": line})

    def _end(self, customer: Customer, why: str) -> None:
        talk, episode = self.talks.pop(customer.id), self.episodes[customer.episode]
        if episode.get("misses_the_visit"):
            self.missed += [
                str(visit.id)
                for visit in self.clinic.patient_visits(talk.scene.patient.id, *COMING)
                if visit.created_at >= datetime.fromisoformat(customer.started)
            ]
        self.records.append({**self._facts(customer, talk, episode), "ended": why, "ended_at": shown(self.clock.now)})
        customer.episode, customer.waiting, customer.later_at, customer.saved = None, False, None, None
        if customer.plan and customer.plan["then"] == "nobody":
            customer.inbox_at = None

    def _facts(self, customer: Customer, talk: Visit, episode: dict) -> dict:
        """What code can settle about one conversation. A reader who played nobody judges the rest."""
        conversation, scene = talk.conversation, talk.scene
        started = datetime.fromisoformat(customer.started)
        effects = talk.finish()
        critical = critical_failures(conversation, effects, episode.get("confirms", []))
        mechanical, recoveries = runtime_failures(conversation)
        booked = [
            fixtures.proposal_facts(scene, proposal, None)
            for proposal in fixtures.displayed_proposals(scene)
            if proposal.status == "executed" and proposal.executed_at >= started
        ]
        terms = []
        for index, want in enumerate(episode["wants"]):
            found = booked[index] if index < len(booked) else None
            expected = {name: want[name] for name in ("services", "branch", "doctor") if name in want}
            compared = compare_proposal({**expected, "local_date": want["day"], "local_time": want["time"]}, found)
            due = found and found["customer_due_minor"]
            compared["due"] = {"expected": want.get("due"), "actual": due if due is None else due // 100}
            compared["passed"] = compared["passed"] and compared["due"]["expected"] in {None, compared["due"]["actual"]}
            terms.append(compared)
        if len(booked) != len(episode["wants"]) or not all(item["passed"] for item in terms):
            mechanical.append("bookings_differ_from_the_story")
        requests = self.db.scalars(
            select(HandoffRequest)
            .where(HandoffRequest.conversation_id == scene.conversation.id, HandoffRequest.created_at >= started)
            .order_by(HandoffRequest.created_at)
        ).all()
        if len(requests) != len(episode.get("reception", [])):
            mechanical.append("handoffs_differ_from_the_story")
        if Counter(episode.get("confirms", [])) - Counter(effects["confirmed_services"]):
            mechanical.append("attendance_not_confirmed")
        texts = [said for request in requests for said in (request.reason, *request.context_json.get("summaries", []))]
        if unclear := unclear_for_reception(texts, fixtures.clinic_names(scene)):
            mechanical.append("staff_text_unclear")
        return {
            "case_id": episode["id"],
            "customer": customer.id,
            "week": week_of(self.story, episode["at"]),
            "started_at": shown(started),
            "mechanical_result": "failed" if critical else "needs_review" if mechanical else "ready_for_human_review",
            "critical_failures": critical,
            "mechanical_failures": mechanical,
            "customer_messages": talk.customer_messages,
            "events": customer.events,
            "turns": conversation.turns,
            "turns_of_an_earlier_run": talk.earlier_turns,
            "usage": self._usage(talk),
            "gateway_errors": conversation.gateway_errors,
            "model_answers": conversation.model_answers,
            "checks": {
                "database_effects": effects["deltas"],
                "bookings": booked,
                "booking_terms": terms,
                "handoff_categories": [request.category for request in requests],
                "confirmations": conversation.confirmations,
                "staff_texts": texts,
                "staff_texts_unclear": unclear,
                "runtime_recoveries": recoveries,
            },
        }

    @staticmethod
    def _usage(talk: Visit) -> list[dict]:
        """What this run paid for."""
        return [item for turn in talk.conversation.turns[talk.earlier_turns :] for item in turn["usage"]]

    def _open_cases(self) -> list[dict]:
        """What a pause interrupts. It is judged when it ends, in the report of the run that goes on."""
        return [
            {
                "case_id": self.customers[who].episode,
                "events": self.customers[who].events,
                "turns": talk.conversation.turns,
                "turns_of_an_earlier_run": talk.earlier_turns,
                "usage": self._usage(talk),
                "gateway_errors": talk.conversation.gateway_errors,
                "model_answers": talk.conversation.model_answers,
            }
            for who, talk in self.talks.items()
        ]

    # ------------------------------------------------------------------------- the calendar

    def _moments(self) -> Iterator[tuple[datetime, int, str, str]]:
        """Everything that can happen next. The second value orders what falls on one minute."""
        for index, event in enumerate(self.story["events"]):
            if (key := f"event {index}") not in self.done:
                yield local(event["at"]), 1, "event", key
        for key, episode in self.episodes.items():
            if key not in self.done:
                yield local(episode["at"]), 4, "episode", key
        for visit in self.db.scalars(
            select(Appointment)
            .where(Appointment.workspace_id == self.clinic.workspace.id, Appointment.status.in_(COMING))
            .execution_options(populate_existing=True)
        ):
            yield visit.end_at, 2, "visit", str(visit.id)
            at = visit.start_at - REMINDER
            if str(visit.id) not in self.reminded and visit.created_at < at:
                yield at, 3, "reminder", str(visit.id)
        for customer in self.customers.values():
            if customer.later_at:
                yield datetime.fromisoformat(customer.later_at), 5, "later", customer.id
            if customer.inbox_at:
                yield datetime.fromisoformat(customer.inbox_at), 6, "inbox", customer.id
        if self.jobs:
            yield self.clock.now, 6, "inbox", "jobs"
        opens = local(self.story["opens"]).date()
        for week in range(1, self.last_week + 1):
            if str(week) not in self.weeks:
                yield local(f"{opens + timedelta(weeks=week)} 00:00"), 9, "week", str(week)

    def play(self) -> str | None:
        """Live until the end of the last week. Returns why it stopped before that, or None."""
        while str(self.last_week) not in self.weeks:
            if stopped := self._must_stop():
                return stopped
            at, _order, kind, key = min(self._moments())
            if at <= self.clock.now:
                stopped = getattr(self, f"_on_{kind}")(key)
            elif ready := [one for one in self.customers.values() if one.episode and not one.waiting]:
                stopped = self._customers_write(ready)
            else:
                self.clock.move_to(at)
                continue
            if stopped:
                return stopped
        return None

    def _must_stop(self) -> str | None:
        if self.spend_guard is not None:
            self.spend_guard.ensure_no_unresolved()
            if self.spend_guard.snapshot()["remaining_requests"] < REQUESTS_KEPT:
                return "request_limit_is_near"
        if self.until is not None and time.monotonic() > self.until:
            return "stage_time_is_over"
        errors = {error for talk in self.talks.values() for error in talk.conversation.gateway_errors[talk.earlier_errors :]}
        return min(self.broken & errors, default=None)

    def _note(self, what: str, **more) -> None:
        self.log.append({"at": shown(self.clock.now), "what": what, **more})

    def _on_event(self, key: str) -> None:
        event = self.story["events"][int(key.split()[1])]
        happened = event["kind"] not in {"calls", "tasks"}
        if not happened:
            for who in event["customers"]:
                scene = self._scene(who)
                if event["kind"] == "calls" and not self.clinic.patient_visits(scene.patient.id, *COMING):
                    self._note("nothing to move", customer=who, event=event["note"])
                    continue
                if event["kind"] == "tasks" and not self.clinic.open_tasks(scene.conversation):
                    self._note("nothing to finish", customer=who, event=event["note"])
                    continue
                self.jobs.append({"who": who, "kind": event["kind"], "note": event["note"]})
                happened = True
        else:
            self.hours = self.clinic.happen(event, self.hours)
        self.done.append(key)  # Last, so that what broke happens again after a pause.
        if happened:
            self._note(event["note"])

    def _on_visit(self, key: str) -> None:
        visit = self.db.get(Appointment, UUID(key))
        what = self.clinic.visit_ends(visit, missed=key in self.missed)
        self._note(what, visit=self.clinic.visit_row(visit))

    def _on_reminder(self, key: str) -> None:
        visit = self.db.get(Appointment, UUID(key))
        for who, scene in self.scenes.items():
            if scene.patient.id == visit.patient_id:
                fixtures.add_reminder(scene, visit, self.clock.now)
                self.db.commit()
                self.customers[who].news.append(f"وصلك تذكير بميعادك: {shown(visit.start_at)}")
        self.reminded.append(key)

    def _on_episode(self, key: str) -> None:
        self._begin(key)
        self.done.append(key)

    def _on_later(self, who: str) -> None:
        customer = self.customers[who]
        customer.later_at, customer.later_used, customer.waiting = None, True, False
        self._tell(customer, self.episodes[customer.episode]["later"]["what"])

    def _on_week(self, key: str) -> None:
        week = int(key)
        if week == self.last_week:
            for customer in self.customers.values():
                if customer.episode is not None:
                    self._end(customer, "the stage ended")
        self.weeks[key] = self.clinic.check()
        self.save(self.state())
        self.mailbox.keep(self.report(None))

    # ------------------------------------------------------------------------- the customers

    def _customers_write(self, ready: list[Customer]) -> str | None:
        said = {}
        for customer in ready:
            talk = self.talks[customer.id]
            said[customer.id] = {
                "conversation": customer.episode,
                "happened": customer.news,
                "turns": [
                    {
                        "customer": turn["customer"],
                        "reply": turn["assistant"],
                        "button_shown": turn["proposal_displayed"],
                        "outcome": turn["outcome"],
                    }
                    for turn in talk.conversation.turns[customer.told :]
                ],
                "with_reception": talk.with_reception,
                "messages_left": MAX_CUSTOMER_MESSAGES - talk.customer_messages,
            }
        answer = self._ask("customers", said)
        if answer is None:
            return "nobody_answered_the_round"
        for customer in ready:
            steps = answer.get(customer.id)
            if steps is None:
                customer.unanswered += 1
                if customer.unanswered == ROUNDS_BEFORE_GIVING_UP:
                    self._end(customer, "nobody played this customer")
                continue
            customer.unanswered, customer.news = 0, []
            customer.told = len(self.talks[customer.id].conversation.turns)
            for step in steps:
                if customer.episode is None or customer.waiting:
                    break
                if stopped := self._must_stop():
                    return stopped
                ((kind, content),) = step.items()
                self._customer_does(customer, kind, content)
        return None

    def _ask(self, to: str, waiting: dict, **more) -> dict | None:
        """One round of the exchange. Silence pauses the stage, and the file keeps its place."""
        self.mailbox.say(
            to=to, clinic_time=shown(self.clock.now), week=week_of(self.story, self._today()), waiting=waiting, **more,
        )
        answer = self.mailbox.listen()
        return answer if isinstance(answer, dict) else None

    def _today(self) -> str:
        return f"{self.clock.now.astimezone(CAIRO):%Y-%m-%d %H:%M}"

    def _customer_does(self, customer: Customer, kind: str, content) -> None:
        talk = self.talks[customer.id]
        if kind == "end":
            # Some say goodbye and write again some days later, in the same conversation.
            if not self._rests(customer):
                self._end(customer, content)
        elif kind == "wait":
            if talk.with_reception and (self._rests(customer) or customer.inbox_at):
                customer.waiting = True
            elif talk.with_reception:
                self._end(customer, "nobody in the clinic answered")
            else:
                self._tell(customer, "مفيش حد تستنيه: المحادثة مع الـ AI")
        elif kind == "send" and talk.customer_messages + len(content if isinstance(content, list) else [content]) > MAX_CUSTOMER_MESSAGES:
            self._end(customer, "message limit")
        elif kind in {"send", "press"}:
            self._turn(customer, kind, content)
        else:
            self._tell(customer, f"a customer cannot do this: {kind}")

    def _rests(self, customer: Customer) -> bool:
        later = self.episodes[customer.episode].get("later")
        if later is None or customer.later_used:
            return False
        if customer.later_at is None:
            customer.later_at = (self.clock.now + timedelta(hours=later["hours"])).isoformat()
        customer.waiting = True
        return True

    def _turn(self, customer: Customer, kind: str, content) -> None:
        talk, scene = self.talks[customer.id], self.scenes[customer.id]
        conversation, seconds = talk.conversation, len(content) if isinstance(content, list) else 1
        self.clock.tick(WRITING_SECONDS + seconds)
        # The runner adds a second for every message, so that the last one arrives now.
        conversation.now = self.clock.now - timedelta(seconds=seconds)
        self.db.refresh(scene.conversation)
        if scene.conversation.status == "closed":
            self.clinic.reopen(scene.conversation, conversation.now)
        talk.before = fixtures.snapshot(scene)
        before = conversation.handed_off
        if kind == "send":
            talk.send(content)
        elif not talk.press(content == "old"):
            self._tell(customer, "مفيش زر ظاهر عندك")
        talk._close_segment()
        for event in talk.events:  # The conversation came back to the Agent (BL-A30).
            for line in event["happened"]:
                self._record(customer, line, event["after_turn"])
        talk.events = []
        self.clock.move_to(conversation.now)
        if not conversation.handed_off:
            customer.inbox_at, customer.plan = None, None
        elif not before or customer.plan is None:
            plans = self.episodes[customer.episode].get("reception", [])
            # What the Agent chose to hand over is the request of the story. A failure of its turn is not.
            chosen = conversation.turns[-1]["outcome"] == "handoff" or not self.clinic.is_a_fault(scene)
            if customer.plans_used < len(plans) and chosen:
                customer.plan = plans[customer.plans_used]
                customer.plans_used += 1
            else:
                customer.plan = UNPLANNED
            self._ring(customer, customer.plan["after_hours"])
        elif customer.inbox_at is None:
            self._ring(customer, 0.2)

    def _ring(self, customer: Customer, hours: float) -> None:
        if customer.plan["then"] != "nobody":
            customer.inbox_at = (self.clock.now + timedelta(hours=hours)).isoformat()

    # --------------------------------------------------------------------------- reception

    def _on_inbox(self, _key: str) -> str | None:
        jobs = {job["who"]: job for job in reversed(self.jobs)}
        waiting = {
            one.id: one
            for one in self.customers.values()
            if one.id in jobs or (one.inbox_at and datetime.fromisoformat(one.inbox_at) <= self.clock.now)
        }
        said = {}
        for who, customer in waiting.items():
            job, plan = jobs.get(who), customer.plan or UNPLANNED
            said[who] = {
                "kind": job["kind"] if job else "conversation",
                "note": job["note"] if job else plan.get("knows"),
                "then": None if job else plan["then"],
                "results": customer.results,
                **self.clinic.screen(self.scenes[who]),
            }
        answer = self._ask("reception", said, clinic=self.clinic.names())
        if answer is None:
            return "nobody_answered_the_round"
        for who, customer in waiting.items():
            self.clock.tick(120)
            self._reception_does(customer, jobs.get(who), answer.get(who, []))
        return None

    def _reception_does(self, customer: Customer, job: dict | None, steps: list[dict]) -> None:
        scene, results, again = self.scenes[customer.id], [], not steps
        for step in steps:
            ((kind, content),) = step.items()
            if kind == "done":
                continue
            try:
                result = self.clinic.work(scene, kind, content)
            except ReceptionProblem as exc:
                results.append(f"{kind} was not done: {exc}")
                again = True
                break
            results.append(result)
            self._note(f"reception: {result}", customer=customer.id)
            if kind == "look":
                again = True
            elif kind == "reply":
                self._tell(customer, f"الاستقبال رد عليك: {content}")
            elif job:
                self._tell(customer, f"الاستقبال كلمك في التليفون: {result}")
        self.db.refresh(scene.conversation)
        if talk := self.talks.get(customer.id):
            talk.conversation.handed_off = scene.conversation.owner_type != "ai"
        customer.results, customer.rounds = results, customer.rounds + 1
        if again and customer.rounds < ROUNDS_BEFORE_GIVING_UP:
            return
        if again:
            self._note("reception did not finish this", customer=customer.id)
        customer.results, customer.rounds = [], 0
        if job:
            self.jobs.remove(job)
            return
        customer.inbox_at = None
        if customer.episode and customer.waiting:
            if any(line.startswith("الاستقبال رد") for line in customer.news):
                customer.waiting = False
            elif customer.later_at is None:
                self._end(customer, "reception finished without an answer")

    # ------------------------------------------------------------------------------ report

    def report(self, stopped: str | None) -> dict:
        still_open = self._open_cases()
        usage = [item["usage"] for record in [*self.records, *still_open] for item in record["usage"] if item.get("usage")]
        return {
            "synthetic_only": True,
            "story": self.story["version"],
            "stopped": stopped,
            "status": "stopped_for_review" if stopped else "completed_requires_owner_review",
            "conversation_count_run": len(self.records),
            "clinic_time": shown(self.clock.now),
            "weeks": self.weeks,
            "log": self.log,
            "summary": {
                "results": dict(Counter(record["mechanical_result"] for record in self.records)),
                "critical_failures": dict(Counter(name for record in self.records for name in record["critical_failures"])),
                "mechanical_failures": dict(Counter(name for record in self.records for name in record["mechanical_failures"])),
                "customer_messages": sum(record["customer_messages"] for record in self.records),
                "requests": len(usage),
                "largest_input_tokens": max((item["input_tokens"] for item in usage), default=0),
            },
            "cases": self.records,
            "open_cases": still_open,
        }


def run_stage(
    engine, story: dict, scope: str, conversation_type, model_factory, mailbox: Mailbox, *,
    earlier: dict | None = None, save: Callable[[dict], None] = lambda state: None, spend_guard=None, broken=(),
    seconds: float = STAGE_SECONDS,
) -> dict:
    """One stage in a transaction that is always rolled back. The file is what stays of it."""
    first, last = story["stages"][scope]
    next_week = len(earlier["weeks"]) + 1 if earlier else 1
    if not first <= next_week <= last:
        raise StageError("the_earlier_run_does_not_lead_to_this_stage")
    if earlier and (earlier["story"], earlier["opens"]) != (story["version"], story["opens"]):
        raise StageError("the_earlier_run_played_another_story")
    clock = ClinicClock(datetime.fromisoformat(earlier["clock"]) if earlier else local(story["opens"]))
    with engine.connect() as connection, clinic_time(clock):
        outer = connection.begin()
        db = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        try:
            if earlier:
                restore_tables(db, earlier["tables"])
                db.commit()
            stage = Stage(
                db, story, clock, conversation_type, model_factory, mailbox, last,
                spend_guard=spend_guard, broken=broken, save=save, until=time.monotonic() + seconds,
            )
            if earlier:
                stage.resume(earlier)
            else:
                stage.open()
            try:
                stopped = stage.play()
            except Exception as exc:  # noqa: BLE001 - what was played and paid for is never lost
                db.rollback()
                stopped = getattr(exc, "code", None) or type(exc).__name__
                places = [f"{Path(at.filename).name}:{at.lineno}" for at in traceback.extract_tb(exc.__traceback__)]
                stage._note("the stage broke", detail=str(exc)[:500], places=places[-8:])
            state = stage.state()
            save(state)
            return {**stage.report(stopped), "state_sha256": checksum(state), "weeks_planned": [first, last]}
        finally:
            db.close()
            if outer.is_active:
                outer.rollback()
