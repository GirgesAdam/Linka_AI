"""Rehearse the approved pilot workflow with a stub in place of the provider.

Each test starts the runner the way agent-v3-integrated-pilot.yml does: same
environment, taken from the workflow file, same commands and a process without
pytest. httpx.stream is replaced and any non-local connection fails, so nothing
can leave the machine. This proves the path from the gates to the report. It
says nothing about the model.
"""

import json
import os
import subprocess
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from app.core.config import settings

from tools.agent_v3_eval import live_relay
from tools.agent_v3_eval.clinic_story import STAGE_SCOPES, load_story
from tools.agent_v3_eval.integrated.run_pilot import LIVE_LANES, LIVE_SCOPES

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_PATH = ROOT / ".github/workflows/agent-v3-integrated-pilot.yml"
WORKFLOW = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
(JOB_NAME, JOB), = WORKFLOW["jobs"].items()
STEPS = {step["name"]: step for step in JOB["steps"] if "name" in step}
PREFLIGHT = STEPS["Offline pilot and contract preflight (no model credential)"]
LIVE = STEPS["Run approved integrated pilot and scan report"]
FAKE_KEY = "synthetic-key-that-must-never-reach-a-report"
USAGE = {"prompt_tokens": 10_000, "completion_tokens": 200, "total_tokens": 10_200, "cost": 0.00077}
REQUEST_USD = Decimal("0.00077")

# Every turn asks for the customer context, then answers. That is enough to walk
# all 22 conversations through the real gateway, spend guard, runtime and report.
# The tool call comes with text beside it, and every second call without reasoning,
# because a real model did both and an earlier stub did not (runs 51182944401 and 51192097032).
STUBBED_RUN = """
import contextlib, json as codec, os, runpy, socket, sys
import httpx

connect = socket.socket.connect
def local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        raise RuntimeError("The rehearsal must not leave this machine")
    return connect(self, address)
socket.socket.connect = local_only

sent = []
def stream(method, url, *, headers, json, timeout):
    assert url == "https://openrouter.ai/api/v1/chat/completions"
    assert headers["Authorization"] == "Bearer " + os.environ["OPENROUTER_API_KEY"]
    assert len(json["tools"]) == 14 and json["model"] == "deepseek/deepseek-v4.1-flash-1214"
    assert json["provider"]["sort"] == "price"
    sent.append(1)
    answered = json["messages"][-1]["role"] == "tool"
    assert "response_format" not in json and json["tool_choice"] == "auto"
    text = {"text": "تمام.", "claims": [], "update": None, "proposal_ref": None}
    name = "no_such_tool" if os.environ.get("REHEARSAL_UNUSABLE_ANSWER") else "get_customer_context"
    call = {"id": f"call_{len(sent)}", "type": "function", "function": {"name": name, "arguments": "{}"}}
    reply = {"id": f"call_{len(sent)}", "type": "function", "function": {
        "name": "reply_to_customer", "arguments": codec.dumps(text),
    }}
    message = {"role": "assistant", "content": None, "tool_calls": [reply]} if answered else {
        "role": "assistant", "content": "Checking.", "reasoning": "The customer greets.", "tool_calls": [call],
    }
    if len(sent) % 4 == 3:
        message.pop("reasoning", None)
    return contextlib.nullcontext(httpx.Response(200, json={
        "id": f"gen-{len(sent)}", "model": json["model"], "provider": "Rehearsal",
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}],
        "usage": codec.loads(os.environ["REHEARSAL_USAGE"]),
    }))
httpx.stream = stream

script = sys.argv[1]
sys.argv = sys.argv[1:]
try:
    runpy.run_path(script, run_name="__main__")
finally:
    print(f"REHEARSAL_REQUESTS={len(sent)}")
"""


def workflow_env(step, tmp_path, ceiling="1.00", scope="all_text"):
    """The environment that GitHub gives this step, on a dispatch by the owner from main."""
    values = {**JOB["env"], **step["env"]}
    filled_in_by_github = {
        "OPENROUTER_API_KEY": FAKE_KEY,
        "PILOT_REPORT_PATH": str(tmp_path / "report.json"),
        "SPEND_CEILING_USD": ceiling,
        "PILOT_SCOPE": scope,
        "LIVE_LANE": "1",
        "LIVE_FOLDER": str(tmp_path / "live"),
        "EARLIER_FOLDER": str(tmp_path / "earlier"),
    }
    values.update({key: value for key, value in filled_in_by_github.items() if key in values})
    # The database of the calling suite. It has to be the same disposable one.
    values.update(DATABASE_URL=settings.database_url, MIGRATION_DATABASE_URL=settings.database_url)
    assert not [key for key, value in values.items() if "${{" in str(value)]
    kept = {key: os.environ[key] for key in ("PATH", "HOME", "LANG", "LD_LIBRARY_PATH") if key in os.environ}
    return {
        **kept,
        **{key: str(value) for key, value in values.items()},
        "GITHUB_ACTIONS": "true",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REPOSITORY": "GirgesAdam/Linka_AI",
        "GITHUB_ACTOR": "GirgesAdam",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW": WORKFLOW["name"],
        "GITHUB_JOB": JOB_NAME,
        "REHEARSAL_USAGE": json.dumps(USAGE),
        "PYTHONIOENCODING": "utf-8",
    }


def run(step, flag, env):
    command = f"python ../tools/agent_v3_eval/integrated/run_pilot.py {flag}"
    assert command in step["run"]
    result = subprocess.run(
        [sys.executable, "-c", STUBBED_RUN, *command.split()[1:]],
        cwd=ROOT / JOB["defaults"]["run"]["working-directory"],
        env=env,
        capture_output=True,
        check=False,
        encoding="utf-8",
        timeout=600,
    )
    requests = int(result.stdout.rsplit("REHEARSAL_REQUESTS=", 1)[1])
    return result, requests


def read_report(tmp_path):
    body = (tmp_path / "report.json").read_text(encoding="utf-8")
    assert FAKE_KEY not in body
    return json.loads(body)


def test_only_the_owner_can_start_a_workflow_that_reads_the_model_key():
    """The muse-eval environment has no required reviewer, so each workflow checks the actor."""
    found = []
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        body = path.read_text(encoding="utf-8")
        if "OPENROUTER_API_KEY }}" not in body and "muse-eval" not in body:
            continue
        found.append(path.name)
        workflow = yaml.safe_load(body)
        assert list(workflow[True]) == ["workflow_dispatch"], path.name  # YAML reads "on" as true.
        for job in workflow["jobs"].values():
            environment = job["environment"]
            assert (environment if isinstance(environment, str) else environment["name"]) == "muse-eval"
            for condition in (
                "github.actor == 'GirgesAdam'",
                "github.ref == 'refs/heads/main'",
                "github.event_name == 'workflow_dispatch'",
            ):
                assert condition in job["if"], (path.name, condition)
            assert "||" not in job["if"], path.name
    assert found == [WORKFLOW_PATH.name]
    confirmation = WORKFLOW[True]["workflow_dispatch"]["inputs"]["confirm_environment_protection"]["description"]
    assert "main branch only" in confirmation and "reviewer" not in confirmation


def test_preflight_passes_with_the_committed_approval(tmp_path):
    result, requests = run(PREFLIGHT, "--preflight", workflow_env(PREFLIGHT, tmp_path))
    assert result.returncode == 0, result.stderr
    assert '"database_preflight": "passed"' in result.stdout
    assert requests == 0


def test_the_approved_run_covers_22_conversations_and_writes_the_report(tmp_path):
    result, requests = run(LIVE, "--live", workflow_env(LIVE, tmp_path))
    assert result.returncode == 0, result.stderr or result.stdout
    report = read_report(tmp_path)
    assert (report["status"], report["stopped"]) == ("completed_requires_owner_review", None)
    assert report["conversation_count_run"] == 22
    assert [case["case_id"] for case in report["cases"] if case["mechanical_result"] == "not_run"] == ["P23", "P24"]
    answers = [answer for case in report["cases"] for answer in case.get("model_answers", [])]
    assert len(answers) == requests and not [answer for answer in answers if "refused" in answer]
    call = ["message", "function_call:get_customer_context"]
    assert answers[0]["items"] == ["reasoning", *call]
    assert call in [answer["items"] for answer in answers]
    # Every reply is kept as the model wrote it. Run 51364255185 could not show why P06 was refused.
    replies = [answer["reply"] for answer in answers if "reply" in answer]
    assert replies and all(reply == {"text": "تمام.", "claims": [], "proposal_ref": None} for reply in replies)
    assert not [case["case_id"] for case in report["cases"] if case.get("gateway_errors")]
    spend = report["spend"]
    assert spend["settled_requests"] == requests > 22
    assert Decimal(spend["actual_cost_usd"]) == requests * REQUEST_USD
    assert spend["unresolved_reservations"] == []
    # The provider of every request, and what OpenRouter charged for it.
    assert report["model"] == "deepseek/deepseek-v4.1-flash-1214"
    assert report["providers"] == {
        "Rehearsal": {
            "requests": requests, "input_tokens": requests * 10_000, "cached_input_tokens": 0,
            "output_tokens": requests * 200, "cost_usd": str(requests * REQUEST_USD),
        }
    }
    assert Decimal(report["actual_billed_usd"]) == requests * REQUEST_USD


def test_the_first_run_covers_two_conversations(tmp_path):
    choice = WORKFLOW[True]["workflow_dispatch"]["inputs"]["conversations"]  # YAML reads "on" as true.
    assert (choice["default"], choice["options"]) == (
        "first_two",
        ["first_two", "all_text", "customer_scenarios", "customer_scenarios_2", "customer_scenarios_3",
         "customer_scenarios_3_and_repeats", "live_customers", "live_customers_2_and_repeats", "live_customers_3",
         "live_customers_4", "live_customers_5", "live_customers_6", "live_customers_7",
         "live_customers_8", "live_customers_9", "live_customers_10", "live_customers_11",
         "live_customers_12", *STAGE_SCOPES],
    )
    result, requests = run(LIVE, "--live", workflow_env(LIVE, tmp_path, scope="first_two"))
    assert result.returncode == 0, result.stderr or result.stdout
    report = read_report(tmp_path)
    assert (report["scope"], report["stopped"], report["conversation_count_run"]) == ("first_two", None, 2)
    ran = [case["case_id"] for case in report["cases"] if case["mechanical_result"] != "not_run"]
    assert ran == ["P01", "P06"]
    reasons = [case["not_run_reason"] for case in report["cases"] if case["mechanical_result"] == "not_run"]
    assert (reasons.count("not_in_this_run"), reasons.count("voice_deferred")) == (20, 2)
    assert 2 < requests < 12


@pytest.mark.parametrize(
    "scope,version,numbers",
    [
        ("customer_scenarios", "customer-scenarios-v1.0", [*range(1, 9)]),
        ("customer_scenarios_2", "customer-scenarios-v2.0", [*range(9, 17), 23, 24]),
        ("customer_scenarios_3", "customer-scenarios-v3.0", [*range(17, 23)]),
        (
            "customer_scenarios_3_and_repeats",
            "customer-scenarios-v3.0 + customer-scenarios-v2.0 S09, S10, S11, S16",
            [*range(17, 23), 9, 10, 11, 16],
        ),
    ],
)
def test_the_customer_scenarios_run_from_their_own_file(tmp_path, scope, version, numbers):
    env = workflow_env(PREFLIGHT, tmp_path, scope=scope)
    result, requests = run(PREFLIGHT, "--preflight", env)
    assert result.returncode == 0, result.stderr
    assert f'"cases": {len(numbers)}' in result.stdout and requests == 0
    result, requests = run(LIVE, "--live", workflow_env(LIVE, tmp_path, scope=scope))
    assert result.returncode == 0, result.stderr or result.stdout
    report = read_report(tmp_path)
    assert (report["scope"], report["stopped"], report["conversation_count_run"]) == (scope, None, len(numbers))
    assert report["pilot_manifest_version"] == version
    assert [case["case_id"] for case in report["cases"]] == [f"S{number:02}" for number in numbers]
    assert requests > len(numbers)


def test_two_conversations_without_a_usable_answer_stop_the_run(tmp_path):
    env = {**workflow_env(LIVE, tmp_path), "REHEARSAL_UNUSABLE_ANSWER": "1"}
    result, requests = run(LIVE, "--live", env)
    assert result.returncode == 1, result.stderr or result.stdout
    report = read_report(tmp_path)
    assert (report["status"], report["stopped"]) == ("stopped_for_review", "repeated_gateway_errors")
    # Each customer's message has its one correction (BL-A27), and both answers stay in the report.
    assert (report["conversation_count_run"], requests) == (2, 4)
    for case in report["cases"][:2]:
        assert [answer["refused"] for answer in case["model_answers"]] == ["unknown_tool"] * 2
        assert [answer["output"]["content"] for answer in case["model_answers"]] == ["Checking."] * 2


def test_a_reached_ceiling_stops_the_run_and_keeps_the_report(tmp_path):
    ceiling = Decimal("0.02")
    result, requests = run(LIVE, "--live", workflow_env(LIVE, tmp_path, str(ceiling)))
    assert result.returncode == 1, result.stderr or result.stdout
    report = read_report(tmp_path)
    assert (report["status"], report["stopped"]) == ("stopped_for_review", "budget_guard")
    assert 0 < report["conversation_count_run"] < 22
    left = [case for case in report["cases"] if case.get("not_run_reason") == "run_stopped"]
    assert report["conversation_count_run"] + len(left) == 22
    # The next worst-case request no longer fitted, so the ceiling was never passed.
    assert Decimal(report["spend"]["actual_cost_usd"]) == requests * REQUEST_USD <= ceiling


@pytest.mark.parametrize(
    "changed",
    [
        {"GITHUB_RUN_ATTEMPT": "2"},
        {"GITHUB_ACTOR": "someone-else"},
        {"GITHUB_REF": "refs/heads/feature"},
        {"SPEND_CEILING_USD": "4.51"},
        {"OPENROUTER_API_KEY": ""},
        {"PILOT_SCOPE": "everything"},
    ],
    ids=lambda changed: next(iter(changed)),
)
def test_a_run_outside_the_approval_sends_nothing(tmp_path, changed):
    result, requests = run(LIVE, "--live", {**workflow_env(LIVE, tmp_path), **changed})
    assert result.returncode != 0
    assert requests == 0


# ------------------------------------------------------------------------ live customers


RELAY = STEPS["Start the live relay (no model credential)"]


def test_the_relay_and_the_model_key_never_share_a_step():
    assert "OPENROUTER_API_KEY" not in json.dumps(RELAY)
    with_token = [name for name, step in STEPS.items() if "github.token" in json.dumps(step)]
    # Only to read what an earlier stage left. This step is over before the relay or the model starts.
    assert with_token.pop(0) == "Take the clinic of the earlier stage"
    with_key = [name for name, step in STEPS.items() if "secrets." in json.dumps(step)]
    assert with_token == [RELAY["name"]] and with_key == [LIVE["name"]]
    assert WORKFLOW["permissions"] == {} and JOB["permissions"] == {"contents": "write", "actions": "read"}
    checkout = next(step for step in JOB["steps"] if str(step.get("uses", "")).startswith("actions/checkout"))
    assert checkout["with"]["persist-credentials"] is False


def test_the_workflow_starts_every_lane_and_only_for_who_is_played_live():
    lanes = JOB["strategy"]["matrix"]["lane"]
    assert str(list(range(1, LIVE_LANES + 1))) in lanes and "|| '[1]'" in lanes
    live = "startsWith(inputs.conversations, 'live_customers')"
    stage = "startsWith(inputs.conversations, 'three_months')"
    assert RELAY["if"] == STEPS["Check the name of the scratch branches"]["if"] == f"{live} || {stage}"
    assert live in lanes and live in JOB["timeout-minutes"] and stage in JOB["timeout-minutes"]
    assert stage not in lanes  # One clinic has one lane.
    choices = WORKFLOW[True]["workflow_dispatch"]["inputs"]["conversations"]["options"]
    assert {choice for choice in choices if choice.startswith("live_customers")} == set(LIVE_SCOPES)
    assert [choice for choice in choices if choice.startswith("three_months")] == list(STAGE_SCOPES)


def play_the_customer(remote, tmp_path, seen, first_steps):
    """The customer's side, in place of Claude. It answers every turn and ends after a few."""
    side = live_relay.Side(tmp_path / "customer", remote, live_relay.branch_name("rehearsal1", 1))
    answered, spoken, deadline = 0, {}, time.monotonic() + 300
    while time.monotonic() < deadline:
        time.sleep(0.3)
        if not side.fetch():
            continue
        clinic = json.loads(side.read(live_relay.CLINIC))
        if clinic["turn"] == answered:
            continue
        answered = clinic["turn"]
        seen.append(clinic)
        if clinic["state"] == "closed":
            seen.append(json.loads(side.read(live_relay.REPORT)))
            steps = [{"end": "read"}]
        else:
            number = spoken[clinic["conversation"]] = spoken.get(clinic["conversation"], 0) + 1
            steps = first_steps[number - 1] if number <= len(first_steps) else [{"end": "enough"}]
        body = json.dumps({"answers": answered, "steps": steps}, ensure_ascii=False).encode()
        side.push({live_relay.CUSTOMER: body})
        if clinic["state"] == "closed":
            return


@pytest.mark.parametrize(
    "scope,cases",
    [
        ("live_customers", ["L01", "L05", "L09"]),
        ("live_customers_2_and_repeats", ["L13", "L17", "L06", "L11"]),
        ("live_customers_3", ["L19", "L23", "L27", "L31"]),
        ("live_customers_4", ["L32", "L36", "L40", "L44"]),
        ("live_customers_5", ["L45", "L49"]),
        ("live_customers_6", ["L53", "L57", "L61"]),
        ("live_customers_7", ["L65", "L69", "L73"]),
        ("live_customers_8", ["L77", "L81", "L85"]),
        ("live_customers_9", ["L89", "L93", "L97"]),
        ("live_customers_10", ["L101", "L105", "L109"]),
        ("live_customers_11", ["L113", "L117", "L121"]),
        ("live_customers_12", ["L125", "L129", "L133"]),
    ],
)
def test_a_live_lane_talks_to_its_customer_and_leaves_no_branch(tmp_path, scope, cases):
    """The whole path without a model: workflow command, relay, git branch, customer, report."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    remote, folder, seen, failures = f"file://{bare}", tmp_path / "live", [], []
    folder.mkdir()
    relay_side = live_relay.Side(folder / "branch", remote, live_relay.branch_name("rehearsal1", 1))

    def guarded(work, *arguments, **options):
        try:
            work(*arguments, **options)
        except BaseException as exc:  # noqa: BLE001 - a thread must not hide its failure
            failures.append(exc)

    threads = [
        threading.Thread(target=guarded, args=(live_relay.serve, folder, relay_side), kwargs={"poll_seconds": 0.2}, daemon=True),
        threading.Thread(
            target=guarded,
            args=(play_the_customer, remote, tmp_path, seen, [[{"send": ["السلام عليكم", "بكام الجلسة؟"]}], [{"press": True}, {"send": "تمام"}]]),
            daemon=True,
        ),
    ]
    for thread in threads:
        thread.start()
    result, requests = run(LIVE, "--live", workflow_env(LIVE, tmp_path, scope=scope))
    for thread in threads:
        thread.join(timeout=60)
    assert result.returncode == 0, result.stderr or result.stdout
    assert failures == [] and not any(thread.is_alive() for thread in threads)

    report = read_report(tmp_path)
    assert (report["scope"], report["lane"], report["stopped"]) == (scope, 1, None)
    assert [case["case_id"] for case in report["cases"]] == cases
    assert [case["ended"] for case in report["cases"]] == ["enough"] * len(cases)
    assert [case["customer_messages"] for case in report["cases"]] == [3] * len(cases)
    assert report["cases"][0]["turns"][0]["earlier_messages_in_a_row"] == ["السلام عليكم"]
    # A quarter of the approved ceiling, because the lanes cannot see each other.
    assert Decimal(report["spend"]["ceiling_usd"]) == Decimal("0.25") and report["spend"]["settled_requests"] == requests
    *turns, closed, on_the_branch = seen
    assert turns[0]["turns"] == [] and turns[1]["turns"][0]["reply"] == "تمام." and closed["state"] == "closed"
    assert ["no button was shown yet"] in [turn["happened"] for turn in turns]
    assert on_the_branch == report
    # The card stays with the reader. Neither the branch before the end nor the Agent gets it.
    assert all("goal" not in json.dumps(turn) for turn in turns)
    refs = subprocess.run(["git", "ls-remote", str(bare)], capture_output=True, check=True, encoding="utf-8").stdout
    assert refs == ""


def test_the_whole_ceiling_is_checked_before_it_is_divided(tmp_path):
    result, requests = run(LIVE, "--live", workflow_env(LIVE, tmp_path, "4.51", scope="live_customers"))
    assert result.returncode != 0 and requests == 0


# ------------------------------------------------------------------ the clinic that stays


def play_everybody(remote, tmp_path, name, seen):
    """Claude's side of a stage: every customer says one thing and leaves, and reception has nothing to do."""
    side = live_relay.Side(tmp_path / name, remote, live_relay.branch_name("rehearsal1", 1))
    answered, deadline = 0, time.monotonic() + 300
    while time.monotonic() < deadline:
        time.sleep(0.1)
        if not side.fetch():
            continue
        clinic = json.loads(side.read(live_relay.CLINIC))
        if clinic["turn"] == answered:
            continue
        answered = clinic["turn"]
        seen.append(clinic)
        if clinic["state"] == "closed":
            answer = {"steps": [{"end": "read"}]}
        elif clinic["to"] == "customers":
            answer = {"by": {
                who: [{"end": "enough"}] if told["turns"] else [{"send": "السلام عليكم"}]
                for who, told in clinic["waiting"].items()
            }}
        else:
            answer = {"by": {who: [{"done": True}] for who in clinic["waiting"]}}
        side.push({live_relay.CUSTOMER: json.dumps({"answers": answered, **answer}, ensure_ascii=False).encode()})
        if clinic["state"] == "closed":
            return


def play_stage(tmp_path, scope, name):
    bare = tmp_path / f"{name}.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    remote, seen, root = f"file://{bare}", [], tmp_path / name
    (root / "live").mkdir(parents=True)
    relay_side = live_relay.Side(root / "live" / "branch", remote, live_relay.branch_name("rehearsal1", 1))
    threads = [
        threading.Thread(target=live_relay.serve, args=(root / "live", relay_side), kwargs={"poll_seconds": 0.1}, daemon=True),
        threading.Thread(target=play_everybody, args=(remote, root, "players", seen), daemon=True),
    ]
    for thread in threads:
        thread.start()
    env = workflow_env(LIVE, root, scope=scope)
    env["EARLIER_FOLDER"] = str(tmp_path / "earlier")
    result, requests = run(LIVE, "--live", env)
    for thread in threads:
        thread.join(timeout=60)
    return result, requests, seen


def test_a_stage_goes_on_with_the_clinic_of_the_stage_before(tmp_path):
    """The workflow's own command, twice: the file of the first week opens the second."""
    story = load_story()
    result, requests = run(PREFLIGHT, "--preflight", workflow_env(PREFLIGHT, tmp_path, scope=STAGE_SCOPES[0]))
    assert result.returncode == 0 and '"cases": 28' in result.stdout and requests == 0, result.stderr

    weeks = [
        sum(episode["at"][:10] in days for customer in story["customers"] for episode in customer["episodes"])
        for days in ([f"2027-01-{day:02}" for day in range(9, 16)], [f"2027-01-{day}" for day in range(16, 23)])
    ]
    for name, scope, wanted in zip(("one", "two"), STAGE_SCOPES, weeks, strict=False):
        result, requests, seen = play_stage(tmp_path, scope, name)
        assert result.returncode == 0, result.stderr or result.stdout
        report = read_report(tmp_path / name)
        assert (report["scope"], report["stopped"], report["conversation_count_run"]) == (scope, None, wanted)
        assert report["spend"]["settled_requests"] == requests > wanted
        assert Decimal(report["spend"]["ceiling_usd"]) == Decimal("1.00")  # One lane has the whole ceiling.
        # The players see a conversation by its number. The story stays with them, not on the branch.
        assert all("situation" not in json.dumps(turn) for turn in seen[:-1])
        for kept in (tmp_path / name).glob("report*.json"):
            (tmp_path / "earlier").mkdir(exist_ok=True)
            (tmp_path / "earlier" / kept.name).write_bytes(kept.read_bytes())
    assert list(report["weeks"]) == ["1", "2"]

    result, requests, _seen = play_stage(tmp_path, STAGE_SCOPES[0], "again")
    assert result.returncode == 1 and requests == 0
    assert read_report(tmp_path / "again")["stopped"] == "the_earlier_run_does_not_lead_to_this_stage"
