"""Rehearse the approved pilot workflow with a stub in place of the provider.

Each test starts the runner the way agent-v3-integrated-pilot.yml does: same
environment, taken from the workflow file, same commands and a process without
pytest. httpx.post is replaced and any non-local connection fails, so nothing
can leave the machine. This proves the path from the gates to the report. It
says nothing about Muse.
"""

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from app.core.config import settings

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = yaml.safe_load(
    (ROOT / ".github/workflows/agent-v3-integrated-pilot.yml").read_text(encoding="utf-8")
)
(JOB_NAME, JOB), = WORKFLOW["jobs"].items()
STEPS = {step["name"]: step for step in JOB["steps"] if "name" in step}
PREFLIGHT = STEPS["Offline pilot and contract preflight (no model credential)"]
LIVE = STEPS["Run approved integrated Muse pilot and scan report"]
FAKE_KEY = "synthetic-key-that-must-never-reach-a-report"
USAGE = {"input_tokens": 10_000, "output_tokens": 200}
REQUEST_USD = Decimal("0.00077")

# Every turn asks for the customer context, then answers. That is enough to walk
# all 22 conversations through the real gateway, spend guard, runtime and report.
STUBBED_RUN = """
import json as codec, os, runpy, socket, sys
import httpx

connect = socket.socket.connect
def local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        raise RuntimeError("The rehearsal must not leave this machine")
    return connect(self, address)
socket.socket.connect = local_only

sent = []
def post(url, *, headers, json, timeout):
    assert url == "https://api.meta.ai/v1/responses"
    assert headers["Authorization"] == "Bearer " + os.environ["META_MODEL_API_KEY"]
    assert len(json["tools"]) == 13 and json["model"] == "muse-ember-1.1"
    sent.append(1)
    answered = json["input"][-1].get("type") == "function_call_output"
    text = {"text": "تمام.", "claims": [], "update": None, "proposal_ref": None}
    output = (
        [{"type": "message", "content": [{"type": "output_text", "text": codec.dumps(text)}]}]
        if answered
        else [
            {"type": "reasoning", "id": "rs", "summary": [], "encrypted_content": "synthetic"},
            {"type": "function_call", "call_id": f"call_{len(sent)}", "name": "get_customer_context", "arguments": "{}"},
        ]
    )
    return httpx.Response(200, json={
        "id": f"resp_{len(sent)}", "model": json["model"], "status": "completed", "output": output,
        "usage": codec.loads(os.environ["REHEARSAL_USAGE"]),
    })
httpx.post = post

script = sys.argv[1]
sys.argv = sys.argv[1:]
try:
    runpy.run_path(script, run_name="__main__")
finally:
    print(f"REHEARSAL_REQUESTS={len(sent)}")
"""


def workflow_env(step, tmp_path, ceiling="1.00"):
    """The environment that GitHub gives this step, on a dispatch by the owner from main."""
    values = {**JOB["env"], **step["env"]}
    filled_in_by_github = {
        "META_MODEL_API_KEY": FAKE_KEY,
        "MUSE_REPORT_PATH": str(tmp_path / "report.json"),
        "SPEND_CEILING_USD": ceiling,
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
    assert not [case["case_id"] for case in report["cases"] if case.get("gateway_errors")]
    spend = report["spend"]
    assert spend["settled_requests"] == requests > 22
    assert Decimal(spend["actual_cost_usd"]) == requests * REQUEST_USD
    assert spend["unresolved_reservations"] == []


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
        {"META_MODEL_API_KEY": ""},
    ],
    ids=lambda changed: next(iter(changed)),
)
def test_a_run_outside_the_approval_sends_nothing(tmp_path, changed):
    result, requests = run(LIVE, "--live", {**workflow_env(LIVE, tmp_path), **changed})
    assert result.returncode != 0
    assert requests == 0
