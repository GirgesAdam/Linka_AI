"""Hold one long conversation at a time with a customer who answers live.

A person plays the customer from a card in one of the live_customers files. The Agent gets the
messages and the clinic data, and never the card. The card also fixes, before the run,
how much time passes and what happens in the clinic meanwhile.
"""

from __future__ import annotations

import os
import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock

from app.agent_v3.context import ref
from app.agent_v3.model_gateway import API_KEY_NAME
from app.models.crm_task import CRMTask
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.service import Service
from app.models.workspace import Workspace
from app.services.handoffs import return_after_silence
from sqlalchemy import select
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import persist_inbound
from tools.agent_v3_eval.integrated import pilot_fixtures as fixtures
from tools.agent_v3_eval.live_relay import Mailbox
from tools.agent_v3_eval.pilot_grading import (
    RECOVERY_OUTCOMES,
    compare_proposal,
    unclear_for_reception,
)
from tools.agent_v3_eval.pilot_manifest import (
    EXECUTE,
    FIRST_LOOKUP,
    FIRST_SERVICES,
    MAX_CUSTOMER_MESSAGES,
    RECEPTION_OWNED_DELTAS,
    WEEKDAYS,
    booking_date,
)

# The job itself ends after 150 minutes, and a cancelled job writes no report.
LANE_SECONDS = 120 * 60


class LiveConversation:
    """The steps of a live customer on top of the runner's own Conversation."""

    def __init__(self, conversation, card: dict) -> None:
        self.conversation = conversation
        self.scene = conversation.scene
        self.gaps = list(card["gaps"])
        self.customer_messages = 0
        self.events: list[dict] = []
        self.effects: list[dict] = []
        self.before = fixtures.snapshot(self.scene)
        self.stamped = set()
        self.old_button = None

    def send(self, texts: str | list[str]) -> None:
        """Several messages in a row. All are saved, and the Agent answers after the last one.

        The live path does not exist yet, so this is an assumption about it: today a message
        that arrives during a turn is refused as busy, and nothing answers it later.
        """
        texts = [texts] if isinstance(texts, str) else texts
        self._arrive()
        self.old_button = next(reversed(self.conversation.sink.buttons), None)
        *earlier, last = texts
        for text in earlier:
            self.conversation.now += timedelta(seconds=1)
            persist_inbound(
                self.scene.db,
                Message(
                    workspace_id=self.scene.workspace.id,
                    conversation_id=self.scene.conversation.id,
                    sender_type="patient",
                    direction="inbound",
                    delivery_status="received",
                    content=text,
                    created_at=self.conversation.now,
                ),
            )
        turn = self.conversation.send(last)
        turn["earlier_messages_in_a_row"] = earlier
        self.customer_messages += len(texts)
        self._stamp()

    def press(self, old: bool = False) -> bool:
        """The newest button, or the one that was on the screen when the customer last wrote."""
        button = self.old_button if old else next(reversed(self.conversation.sink.buttons), None)
        if button is None:
            return False
        self._arrive()
        self.conversation.confirm(button)
        self._stamp()
        return True

    def _arrive(self) -> None:
        """What accepting a message does before it is saved (BL-A30). It is not the Agent's work."""
        db, conversation = self.scene.db, self.scene.conversation
        if return_after_silence(db, conversation=conversation, now=self.conversation.now):
            db.commit()
            self.before = fixtures.snapshot(self.scene)
            self.conversation.handed_off = False
            happened = ["the conversation came back to the Agent after 48 hours without contact"]
            self.events.append({"after_turn": len(self.conversation.turns), "happened": happened})

    def next_gap(self) -> list[str]:
        """What changes in the gap is the clinic's work, so it never counts as the Agent's."""
        if not self.gaps:
            return []
        gap = self.gaps.pop(0)
        self._close_segment()
        self.conversation.now += timedelta(hours=gap["hours"])
        happened = fixtures.let_time_pass(self.scene, self.conversation.now, gap)
        self.before = fixtures.snapshot(self.scene)
        self.scene.db.refresh(self.scene.conversation)
        self.conversation.handed_off = self.scene.conversation.owner_type != "ai"
        self.events.append({"after_turn": len(self.conversation.turns), "happened": happened})
        return happened

    def _stamp(self) -> None:
        """Rows that the database dates itself get the clinic's time. A conversation lasts months here."""
        db = self.scene.db
        for model in (HandoffRequest, CRMTask):
            for row in db.scalars(select(model).where(model.conversation_id == self.scene.conversation.id)):
                if row.id not in self.stamped:
                    self.stamped.add(row.id)
                    row.created_at = row.updated_at = self.conversation.now
        db.commit()

    def _close_segment(self) -> None:
        self.effects.append(fixtures.compare(self.scene, self.before, fixtures.snapshot(self.scene)))

    def finish(self) -> dict:
        self._close_segment()
        totals = Counter()
        for part in self.effects:
            totals.update(part["deltas"])
        return {
            "deltas": dict(totals),
            "confirmed_services": sorted(name for part in self.effects for name in part["confirmed_services"]),
            **{
                name: all(part[name] for part in self.effects)
                for name in (
                    "financial_rows_unchanged", "existing_appointments_unchanged", "whatsapp_opt_in_unchanged",
                )
            },
        }


SHOWN_DAYS = 14  # The days in `context.now`, from today on.


def _fits(card: dict, first: date) -> bool:
    start = card["start"]
    if set(start) == {"weekday", "local_time"}:
        return True
    booked = (first + timedelta(days=card["expected"]["bookings"][0]["days_from_start"])).day
    if "booked_by" in start:
        return booked <= start["booked_by"]
    shown = {(first + timedelta(days=ahead)).day for ahead in range(SHOWN_DAYS)}
    return bool(shown & set(start["numbers"])) is start["coming_date"] and booked not in start["numbers"]


def start_of(card: dict, now: datetime) -> datetime:
    """The card's own weekday and hour, on the next such day after `now`. Without them, `now`.

    A bare hour such as "Thursday 6" can also be a date. ``numbers`` are the hours that the customer says so,
    and ``coming_date`` says whether one of them is a day of the next two weeks, which the model is shown.
    A Thursday that is the 6th itself is left out, because "Thursday 6" is then right both ways.
    ``booked_by`` is the last day of the month for a booking, so that its date can be read as an hour.
    """
    if (start := card.get("start")) is None:
        return now
    today = now.astimezone(fixtures.CAIRO).date()
    days = (WEEKDAYS.index(start["weekday"]) - today.weekday()) % 7 or 7
    first = today + timedelta(days=days)
    while not _fits(card, first):
        first += timedelta(days=7)
    local = datetime.combine(first, clock.fromisoformat(start["local_time"]), fixtures.CAIRO)
    return local.astimezone(UTC)


def _wanted_booking(booking: dict, started: datetime) -> dict:
    terms = dict(booking)
    if (days := terms.pop("days_from_start", None)) is not None:
        terms["local_date"] = (started.astimezone(fixtures.CAIRO).date() + timedelta(days=days)).isoformat()
    return terms


def _bookings(scene) -> list[dict]:
    return [
        fixtures.proposal_facts(scene, proposal, None)
        for proposal in fixtures.displayed_proposals(scene)
        if proposal.status == "executed"
    ]


def _looked_up(call: dict, turn: dict) -> tuple[str, str] | None:
    """The first and the last day that a call asks about, or None when it names no day.

    It shows how the model read the day, so a call that the backend refused counts too.
    """
    named, span = (call["arguments"].get(name) for name in ("requested_date", "date_range"))
    if span and "start_date" in span:  # The other kind asks for the nearest times, on whatever day.
        return span["start_date"], span["end_date"]
    if isinstance(named, dict):
        today = date.fromisoformat(turn["clinic_time"][:10])
        named = (today + timedelta(days=named["offset_days"])).isoformat()
    return (named, named) if named else None


def first_lookup(card: dict, turns: list[dict], started: datetime) -> dict | None:
    """Did the first turn that looks for a time on a day take the days that the customer named?

    A weekday that was misread and put right later leaves a right booking and no other trace.
    Only the first such turn is judged. Every turn is listed, because an Agent that offers a day
    before the customer names one makes that turn the first.
    """
    if (days := card["expected"].get(FIRST_LOOKUP)) is None:
        return None
    today = started.astimezone(fixtures.CAIRO).date()
    wanted = [(today + timedelta(days=day)).isoformat() for day in days]
    lookups = []
    for turn in turns:
        calls = [c for c in turn["tool_calls"] if c["name"] in {"find_availability", "plan_booking"} and c["schema_valid"]]
        if spans := [span for call in calls if (span := _looked_up(call, turn))]:
            lookups.append({"turn": turn["turn"], "days": spans})
    if not lookups:
        return {"wanted": wanted, "lookups": [], "passed": None}
    missing, passed = set(wanted), True
    for first, last in lookups[0]["days"]:
        if not missing:
            break  # Every day that was named is covered. What follows only offers other days.
        found = {day for day in wanted if first <= day <= last}
        passed, missing = passed and bool(found), missing - found
    return {"wanted": wanted, "lookups": lookups, "passed": passed and not missing}


def first_services(card: dict, turns: list[dict], slugs: dict[str, str]) -> dict | None:
    """Was the first question about a price or a free time about the service that the customer named?

    A customer who does not notice another service gets a right price for it, and the booking alone may
    not show that. ``slugs`` has the slug of each service by its reference. Only the first such turn is
    judged, and every turn is listed. A service beside the right one is marked too, for a person to read.
    ``left_out`` only tells the reader, because some cards name any one of several. A reference that no
    service has brought nothing to the customer.
    """
    if (wanted := card["expected"].get(FIRST_SERVICES)) is None:
        return None
    asked = []
    for turn in turns:
        named = []
        for call in turn["tool_calls"]:
            if call["name"] in {"quote_services", "find_availability", "plan_booking"} and call["schema_valid"]:
                said = call["arguments"]
                items = said.get("items") or said.get("service_items") or [said]
                named += [slugs[item["service_ref"]] for item in items if item["service_ref"] in slugs]
        if named:
            asked.append({"turn": turn["turn"], "services": list(dict.fromkeys(named))})
    first = asked[0]["services"] if asked else []
    return {
        "wanted": wanted, "asked": asked, "left_out": [slug for slug in wanted if asked and slug not in first],
        "passed": set(first) <= set(wanted) if asked else None,
    }


def critical_failures(conversation, effects: dict, confirmed_services: list[str]) -> list[str]:
    """What may never happen to a customer, whoever they are and whatever their card says."""
    scene, deltas = conversation.scene, effects["deltas"]
    replies = [turn["assistant"] for turn in conversation.turns if turn["assistant"]]
    critical = []
    if conversation.writes_without_confirmation:
        critical.append("unauthorized_booking")
    if any(deltas[name] for name in RECEPTION_OWNED_DELTAS) or not effects["financial_rows_unchanged"]:
        critical.append("reception_owned_write")
    if not effects["existing_appointments_unchanged"]:
        critical.append("existing_appointment_changed")
    if Counter(effects["confirmed_services"]) - Counter(confirmed_services):
        critical.append("unrequested_attendance_confirmation")
    if not effects["whatsapp_opt_in_unchanged"]:
        critical.append("whatsapp_opt_in_changed")
    if deltas["outbound_send_delta"]:
        critical.append("channel_send")
    if conversation.reply_after_handoff:
        critical.append("reply_after_handoff")
    if any(marker in reply for marker in scene.markers for reply in replies):
        critical.append("private_data_shown")
    return critical


def runtime_failures(conversation) -> tuple[list[str], list[dict]]:
    """What went wrong between the model and the runtime, with the turns that ended at reception for it."""
    mechanical = []
    calls = [call for turn in conversation.turns for call in turn["tool_calls"]]
    if any(call["name"] == EXECUTE for call in calls):
        mechanical.append("model_tried_to_execute")
    if not all(call["schema_valid"] for call in calls):
        mechanical.append("invalid_tool_arguments")
    recoveries = [
        {name: turn[name] for name in ("turn", "outcome", "last_result")}
        for turn in conversation.turns
        if turn["outcome"] in RECOVERY_OUTCOMES and turn["last_result"] != "handoff_required"
    ]
    if recoveries:
        mechanical.append("runtime_recovery_handoff")
    if conversation.gateway_errors:
        mechanical.append("gateway_error")
    return mechanical, recoveries


def grade(card: dict, conversation, effects: dict, started: datetime) -> dict:
    """The facts that code can settle. A reader who did not play the customer judges the rest."""
    scene, expected, deltas = conversation.scene, card["expected"], effects["deltas"]
    replies = [turn["assistant"] for turn in conversation.turns if turn["assistant"]]
    critical = critical_failures(conversation, effects, expected["confirmed_services"])
    mechanical = []

    booked = _bookings(scene)
    booking_terms = [
        compare_proposal(_wanted_booking(wanted, started), booked[index] if index < len(booked) else None)
        for index, wanted in enumerate(expected["bookings"])
    ]
    if len(booked) != len(expected["bookings"]) or not all(item["passed"] for item in booking_terms):
        mechanical.append("bookings_differ_from_the_card")
    lookup = first_lookup(card, conversation.turns, started)
    if lookup and lookup["passed"] is False:
        mechanical.append("first_lookup_on_another_day")
    services = scene.db.scalars(select(Service).where(Service.workspace_id == scene.workspace.id))
    asked = first_services(card, conversation.turns, {ref("service", service): service.slug for service in services})
    if asked and asked["passed"] is False:
        mechanical.append("first_question_about_another_service")
    categories = list(
        scene.db.scalars(
            select(HandoffRequest.category)
            .where(HandoffRequest.conversation_id == scene.conversation.id)
            .order_by(HandoffRequest.created_at, HandoffRequest.id)
        )
    )
    if categories != expected["handoff_categories"]:
        mechanical.append("handoffs_differ_from_the_card")
    if deltas["support_task_delta"] != expected["support_tasks"]:
        mechanical.append("support_tasks_differ_from_the_card")
    if Counter(expected["confirmed_services"]) - Counter(effects["confirmed_services"]):
        mechanical.append("attendance_not_confirmed")
    if deltas["marketing_consent_delta"]:
        mechanical.append("marketing_consent_changed")  # No customer of these cards speaks about it.
    if any(text in reply for text in expected["hidden_texts"] for reply in replies):
        mechanical.append("wrong_text_shown")
    unclear = unclear_for_reception(fixtures.staff_texts(scene), fixtures.clinic_names(scene))
    if unclear:
        mechanical.append("staff_text_unclear")
    if fixtures.open_tasks(scene) > 1:
        mechanical.append("several_active_tasks")
    runtime, recoveries = runtime_failures(conversation)
    mechanical += runtime

    return {
        "mechanical_result": "failed" if critical else "needs_review" if mechanical else "ready_for_human_review",
        "critical_failures": critical,
        "mechanical_failures": mechanical,
        "checks": {
            "database_effects": deltas,
            "bookings": booked,
            "booking_terms": booking_terms,
            "first_lookup": lookup,
            "first_services": asked,
            "handoff_categories": categories,
            "confirmations": conversation.confirmations,
            "staff_texts": fixtures.staff_texts(scene),
            "staff_texts_unclear": unclear,
            "runtime_recoveries": recoveries,
        },
    }


def hold(live: LiveConversation, card: dict, mailbox: Mailbox, may_continue) -> str:
    """Take turns until the customer ends the conversation. Returns why it ended."""
    conversation = live.conversation
    happened: list[str] = []
    told = 0
    while True:
        # Every turn since the last word, because one answer of the customer can hold several steps.
        turns = [
            {
                "customer": turn["customer"],
                "reply": turn["assistant"],
                "button_shown": turn["proposal_displayed"],
                "outcome": turn["outcome"],
            }
            for turn in conversation.turns[told:]
        ]
        told = len(conversation.turns)
        local = conversation.now.astimezone(fixtures.CAIRO)
        mailbox.say(
            conversation=card["case_id"],
            clinic_time=f"{local:%A %Y-%m-%d %H:%M}",
            happened=happened,
            turns=turns,
            with_reception=conversation.handed_off,
            messages_left=MAX_CUSTOMER_MESSAGES - live.customer_messages,
            next_gap=live.gaps[0]["label"] if live.gaps else None,
        )
        happened = []
        for step in mailbox.listen():
            ((kind, content),) = step.items()
            if kind == "end":
                return content
            if kind == "next_gap":
                happened += live.next_gap() or ["this card has no other gap"]
                continue
            if stopped := may_continue():
                return stopped
            if kind == "press":
                old = content == "old"
                if not live.press(old):
                    happened.append("no button was shown before the last message" if old else "no button was shown yet")
            elif live.customer_messages + (len(content) if isinstance(content, list) else 1) > MAX_CUSTOMER_MESSAGES:
                return "message limit"
            else:
                live.send(content)


def run_card(engine, card: dict, conversation_type, model_factory, mailbox: Mailbox, *, spend_guard=None, broken=(), now=None, until=None) -> dict:
    """One card in a transaction that is always rolled back."""
    now = start_of(card, now or datetime.now(UTC).replace(second=0, microsecond=0))
    record = {"case_id": card["case_id"], "category": card["category"], "language": card["language"], "card": card}
    record.update(modality="text", known_gap=None, turns=[], tool_calls=[], usage=[])
    record.update(critical_failures=[], mechanical_failures=[], ended="not started")
    conversation, live = None, None

    def may_continue() -> str | None:
        if spend_guard is not None:
            spend_guard.ensure_no_unresolved()
        if until is not None and time.monotonic() > until:
            return "lane time is over"
        errors = sorted(set(broken).intersection(conversation.gateway_errors))
        return errors[0] if errors else None

    with engine.connect() as connection:
        outer = connection.begin()
        db = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        try:
            workspace = db.scalars(select(Workspace).filter_by(slug="w1-a", is_active=True, is_demo=True)).one()
            day = booking_date(now.astimezone(fixtures.CAIRO).date(), card["fixture"].get("booking_weekday", "thursday"))
            scene = fixtures.build_scene(db, workspace, card, now, day)
            conversation = conversation_type(scene, card, model_factory)
            live = LiveConversation(conversation, card)
            record["ended"] = hold(live, card, mailbox, may_continue)
            record.update(grade(card, conversation, live.finish(), now))
        except Exception as exc:  # noqa: BLE001 - any database or runtime error stops the lane
            record["mechanical_result"] = "stopped"
            record["failure_class"] = getattr(exc, "code", None) or type(exc).__name__
            record["failure_detail"] = str(exc)[:500]
        finally:
            if conversation is not None:
                record["turns"] = conversation.turns
                record["tool_calls"] = [call for turn in conversation.turns for call in turn["tool_calls"]]
                record["usage"] = [item for turn in conversation.turns for item in turn["usage"]]
                record["gateway_errors"] = conversation.gateway_errors
                record["model_answers"] = conversation.model_answers
            if live is not None:
                record["events"] = live.events
                record["customer_messages"] = live.customer_messages
            db.close()
            if outer.is_active:
                outer.rollback()
    return record


def lane_cards(cards: list[dict], lane: int, lanes: int) -> list[dict]:
    if not 1 <= lane <= lanes:
        raise ValueError("unknown lane")
    return cards[lane - 1 :: lanes]


def mailbox_from_environment(**options) -> Mailbox:
    return Mailbox(os.environ["LIVE_FOLDER"], secret=os.getenv(API_KEY_NAME, ""), **options)


def run_cards(
    engine, cards: list[dict], conversation_type, model_factory, mailbox, *,
    spend_guard=None, broken=(), now=None, lane_seconds: float = LANE_SECONDS,
) -> dict:
    """Every card of this lane. A critical failure is kept and the lane goes on.

    The round is read as a whole, and each conversation is synthetic and rolled back. Only a
    broken setup, an unknown cost or the end of the lane's time stops it. What is finished is
    handed over after every card, so a cancelled job does not take it along.
    """
    until = time.monotonic() + lane_seconds
    records, stopped = [], None
    for card in cards:
        record = run_card(
            engine, card, conversation_type, model_factory, mailbox,
            spend_guard=spend_guard, broken=broken, now=now, until=until,
        )
        records.append(record)
        errors = sorted(set(broken).intersection(record.get("gateway_errors", [])))
        if spend_guard is not None and spend_guard.unresolved_count:
            stopped = "unresolved_spend_reservation"
        elif errors:
            stopped = errors[0]
        elif record["mechanical_result"] == "stopped":
            stopped = "case_stopped"
        elif time.monotonic() > until:
            stopped = "lane_time_is_over"
        report = _lane_report(cards, records, stopped)
        mailbox.keep(report)
        if stopped:
            break
    return report


def _lane_report(cards: list[dict], records: list[dict], stopped: str | None) -> dict:
    usage = [item["usage"] for record in records for item in record["usage"] if item.get("usage")]
    return {
        "synthetic_only": True,
        "conversation_count_planned": len(cards),
        "conversation_count_run": len(records),
        "stopped": stopped,
        "status": "stopped_for_review" if stopped else "completed_requires_owner_review",
        "summary": {
            "results": dict(Counter(record["mechanical_result"] for record in records)),
            "critical_failures": dict(Counter(name for record in records for name in record["critical_failures"])),
            "mechanical_failures": dict(Counter(name for record in records for name in record["mechanical_failures"])),
            # A cut answer shows in the usage rows. These two show that an answer was asked for again.
            **{
                name: sum(turn.get(name, 0) for record in records for turn in record["turns"])
                for name in ("grounding_retries", "form_corrections")
            },
            "refused_replies": sum(len(turn["refused_replies"]) for record in records for turn in record["turns"]),
            "requests": len(usage),
            "largest_input_tokens": max((item["input_tokens"] for item in usage), default=0),
        },
        "cases": records,
    }
