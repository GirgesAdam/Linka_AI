"""Load and check the three months of one clinic: its customers, their conversations and what happens in it.

Pure data checks, standard library only. A wrong date or a typo must fail here, never in the
middle of a paid run.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from tools.agent_v3_eval.pilot_manifest import (
    FIXTURES,
    GENERAL_TEXT,
    MANIFEST_STATUS,
    MAX_CUSTOMER_MESSAGES,
    _require,
    contract_tool_names,
    handoff_categories,
)

STORY_PATH = FIXTURES / "three_months_v1.json"
# The owner approves this with the workflow change. Every older scope keeps its 480.
MAX_STAGE_REQUESTS = 1_000
STAGE_SCOPES = (
    "three_months_week_1", "three_months_week_2", "three_months_weeks_3_to_5", "three_months_weeks_6_to_9",
    "three_months_weeks_10_to_13",
)
BRANCHES = {"nasr-city", "new-cairo", "sheikh-zayed"}
DOCTORS = {"ahmed", "mariam", "nour", "hala", "sara", "omar", "youssef"}
# What reception leaves behind: the Agent answers again, the conversation is closed, the request
# stays open after an answer (BL-A30), or nobody in the clinic ever looks at it.
THEN = {"open", "closed", "leave", "nobody"}
EVENT_KEYS = {
    "price": {"prices"},
    "block": {"branches", "from", "to"},
    "full": {"doctor", "branch", "service", "from", "to"},
    "doctor": {"doctor", "works"},
    "hours": {"ramadan"},
    "offer": {"service", "sessions", "price", "active"},
    "calls": {"customers"},
    "tasks": {"customers"},
}
EPISODE_KEYS = {"id", "at", "messages", "situation", "ends_when", "success", "wants"}
EPISODE_CHOICES = {"reception", "later", "misses_the_visit", "confirms"}
WANT_KEYS = {"services", "branch", "doctor", "day", "time", "due"}


def _moment(value: Any, where: str) -> datetime:
    _require(
        isinstance(value, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", value)), f"{where}: unknown time"
    )
    return datetime.fromisoformat(value)


def week_of(story: dict, at: str) -> int:
    """The week of a moment, from one. A week is seven days from the day the clinic opens."""
    return (datetime.fromisoformat(at).date() - datetime.fromisoformat(story["opens"]).date()).days // 7 + 1


def episodes(story: dict) -> dict[str, dict]:
    return {episode["id"]: episode for customer in story["customers"] for episode in customer["episodes"]}


def _check_episode(story: dict, episode: dict) -> None:
    key = episode.get("id")
    _require(EPISODE_KEYS <= set(episode) <= EPISODE_KEYS | EPISODE_CHOICES, f"{key}: unknown episode")
    at = _moment(episode["at"], key)
    _require(1 <= week_of(story, episode["at"]) <= story["weeks"], f"{key}: outside the three months")
    _require(type(episode["messages"]) is int and 0 < episode["messages"] <= MAX_CUSTOMER_MESSAGES, f"{key}: messages")
    _require(all(isinstance(episode[name], str) and episode[name].strip() for name in ("situation", "ends_when")), f"{key}: text")
    _require(bool(episode["success"]), f"{key}: success is not stated")
    for want in episode["wants"]:
        _require({"services", "branch", "day", "time"} <= set(want) <= WANT_KEYS, f"{key}: unknown booking term")
        _require(want["branch"] in BRANCHES and want.get("doctor", "omar") in DOCTORS, f"{key}: unknown branch or doctor")
        _require(_moment(f"{want['day']} {want['time']}", key) > at, f"{key}: a booking in the past")
    for plan in episode.get("reception", []):
        _require({"then", "after_hours", "category"} <= set(plan) <= {"then", "after_hours", "category", "knows"}, f"{key}: unknown reception plan")
        _require(plan["then"] in THEN and plan["after_hours"] > 0, f"{key}: unknown reception plan")
        _require(plan["category"] in handoff_categories(), f"{key}: unknown handoff category")
        _require(plan["then"] == "nobody" or bool(plan.get("knows")), f"{key}: reception has nothing to answer with")
    later = episode.get("later")
    _require(later is None or (set(later) == {"hours", "what"} and later["hours"] > 0), f"{key}: unknown return")


def validate_story(story: dict[str, Any]) -> dict[str, Any]:
    authorized = story.get("live_api_authorized")
    _require(isinstance(authorized, bool) and story.get("status") == MANIFEST_STATUS[authorized], "status and authorization disagree")
    _require(story.get("synthetic_only") is True, "the three months are synthetic only")
    _require(set(story["target_tools"]) == contract_tool_names(), "the story and the active contract list different tools")
    limits = story["limits"]
    for name in ("max_requests", "max_input_tokens_per_request", "max_output_tokens_per_request"):
        _require(type(limits.get(name)) is int and limits[name] > 0, f"invalid limit {name}")
    _require(limits["max_requests"] <= MAX_STAGE_REQUESTS, "the request limit exceeds the approved guard")

    covered = [week for first, last in story["stages"].values() for week in range(first, last + 1)]
    _require(tuple(story["stages"]) == STAGE_SCOPES, "unknown stages")
    _require(covered == list(range(1, story["weeks"] + 1)), "the stages do not cover every week once, in order")
    _require(GENERAL_TEXT in story["clinic"]["text"], "the clinic has no general text")

    known = {customer["id"] for customer in story["customers"]}
    _require(len(known) == len(story["customers"]), "repeated customer")
    last_names = [customer["name"][1] for customer in story["customers"]]
    _require(len(set(last_names)) == len(last_names), "a last name shows whose data a reply holds, so none is shared")
    for customer in story["customers"]:
        _require(customer["language"] in {"ar-EG", "arabizi"}, f"{customer['id']}: unknown language")
        _require(set(customer["history"]) <= {"packages", "pulses", "visits"}, f"{customer['id']}: unknown history")
        for episode in customer["episodes"]:
            _check_episode(story, episode)
        order = [episode["at"] for episode in customer["episodes"]]
        _require(order == sorted(set(order)), f"{customer['id']}: conversations out of order")
    _require(
        len(episodes(story)) == sum(len(customer["episodes"]) for customer in story["customers"]), "repeated conversation"
    )

    times = [event["at"] for event in story["events"]]
    _require(times == sorted(set(times)), "events out of order, or two at one time")
    for event in story["events"]:
        where = f"event {event['at']}"
        _moment(event["at"], where)
        _require(event.get("kind") in EVENT_KEYS and bool(event.get("note")), f"{where}: unknown event")
        keys = {"at", "kind", "note"} | EVENT_KEYS[event["kind"]]
        _require(keys <= set(event) <= keys | {"device"}, f"{where}: unknown event")
        _require(set(event.get("customers", [])) <= known, f"{where}: unknown customer")
        _require(set(event.get("branches", [])) <= BRANCHES and event.get("doctor", "omar") in DOCTORS, f"{where}: unknown place")
        if "from" in event:
            _require(_moment(event["from"], where) < _moment(event["to"], where), f"{where}: ends before it starts")
    return story


def load_story(path: Path = STORY_PATH) -> dict[str, Any]:
    story = validate_story(json.loads(path.read_text(encoding="utf-8")))
    return {**story, "cases": story["customers"]}  # What the runner counts for every scope.


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?= \d{2}:\d{2}$|$)")


def shifted(story: dict, weeks: int) -> dict:
    """The same three months, whole weeks later. The free rehearsal uses it to find a reader of the real clock."""

    def move(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: move(item) for key, item in value.items()}
        if isinstance(value, list):
            return [move(item) for item in value]
        if isinstance(value, str) and _DATE.match(value):
            return (date.fromisoformat(value[:10]) + timedelta(weeks=weeks)).isoformat() + value[10:]
        return value

    return move(deepcopy(story))
