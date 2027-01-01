"""Carry one live conversation between the protected workflow and the person who plays the customer.

Each lane has one scratch branch, and the two sides take turns on it:

- `clinic.json` is what the clinic side says: the reply, whether the button showed, the clinic's time.
- `customer.json` is the next step of the customer.

The relay is a process of its own. It holds the repository token and never the model
key. The runner holds the key and never the token. They share a local folder only.
Nobody without write access to this repository can push to the branch, and the runner
treats what arrives as words of a customer, never as a command. Synthetic text only:
the repository is public.

Standard library only, so that it starts before anything is installed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import time
from pathlib import Path

CLINIC, CUSTOMER, REPORT, REFUSED = "clinic.json", "customer.json", "report.json", "refused.json"
RUNNER_DONE, RELAY_DONE = "runner_done", "relay_done"
LIVE_ID = re.compile(r"[a-z0-9]{8,20}")
# Four bursts of five texts at their longest, also when every letter is escaped.
MAX_CUSTOMER_BYTES = 128_000
MAX_MESSAGE_CHARACTERS = 1_000
MAX_BURST = 5
# One answer for everyone who waits, in a clinic where several people write at once.
WHO = re.compile(r"T\d{2}")
MAX_WAITING, MAX_STEPS = 30, 6
# What reception can do. The names are those of the clinic's story. Nothing here is a command of the machine.
WORK_KEYS = {
    "resolve": {"conversation", "note"},
    "move": {"visit", "day", "time", "branch", "doctor"},
    "cancel": {"visit", "reason"},
    "book": {"service", "branch", "doctor", "day", "time", "for"},
    "sell_package": {"service", "sessions"},
    "look": {"service", "branch", "doctor", "day"},
}
SILENCE_SECONDS = 600
MAX_FAILURES = 5  # In a row. One slow answer of GitHub must not end a paid lane.


class RelayError(RuntimeError):
    pass


def branch_name(live_id: str, lane: int) -> str:
    if not LIVE_ID.fullmatch(live_id or ""):
        raise RelayError("invalid_live_id")
    return f"live-customer/{live_id}-{int(lane)}"


def as_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=1, default=str) + "\n").encode()


def write_whole(path: Path, body: bytes) -> None:
    """The other process never sees half a file."""
    part = path.with_suffix(".part")
    part.write_bytes(body)
    part.replace(path)


def _is_text(value: object) -> bool:
    """Words that PostgreSQL and UTF-8 can hold. The runner would read double braces as a template."""
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_MESSAGE_CHARACTERS or any(mark in value for mark in ("\0", "{{", "}}")):
        return False
    return not any("\ud800" <= character <= "\udfff" for character in value)


def _are_texts(content: object) -> bool:
    texts = content if isinstance(content, list) else [content]
    return 0 < len(texts) <= MAX_BURST and all(map(_is_text, texts))


def _fits_a_round(kind: str, content: object) -> bool:
    """One step of a customer or of reception, in a clinic where several people wait."""
    if kind == "send":
        return _are_texts(content)
    if kind in {"end", "reply", "finish_task"}:
        return _is_text(content)
    if kind in {"press", "wait", "done"}:
        return content is True or (kind == "press" and content == "old")
    return (
        kind in WORK_KEYS
        and isinstance(content, dict)
        and set(content) <= WORK_KEYS[kind]
        and all(type(item) is int if name == "sessions" else _is_text(item) for name, item in content.items())
    )


def _read_round(value: dict) -> dict:
    """What several people do at once: customers in one round, or reception in another."""
    if set(value) != {"answers", "by"} or type(value["answers"]) is not int or not isinstance(value["by"], dict):
        raise RelayError("round_unknown_shape")
    if not 0 < len(value["by"]) <= MAX_WAITING:
        raise RelayError("round_count")
    for who, steps in value["by"].items():
        if not WHO.fullmatch(who) or not isinstance(steps, list) or not 0 < len(steps) <= MAX_STEPS:
            raise RelayError("round_unknown_shape")
        for step in steps:
            if not isinstance(step, dict) or len(step) != 1 or not _fits_a_round(*next(iter(step.items()))):
                raise RelayError(f"round_step_invalid_{who}")
    return value


def wants_a_round(clinic: dict) -> bool | None:
    """Whether everybody who waits is asked at once, or one customer. The last word of a run takes either."""
    return None if clinic.get("state") == "closed" else "to" in clinic


def read_customer(body: bytes, a_round: bool | None = None) -> dict:
    """The customer's step, or RelayError. Everything unknown is refused, and so is the answer of the other exchange."""
    if len(body) > MAX_CUSTOMER_BYTES:
        raise RelayError("customer_step_too_large")
    try:
        value = json.loads(body.decode("utf-8"))
    except ValueError as exc:
        raise RelayError("customer_step_not_json") from exc
    if a_round is not None and isinstance(value, dict) and ("by" in value) is not a_round:
        raise RelayError("this_exchange_needs_by" if a_round else "this_exchange_needs_steps")
    if isinstance(value, dict) and "by" in value:
        return _read_round(value)
    if not isinstance(value, dict) or set(value) != {"answers", "steps"} or type(value["answers"]) is not int:
        raise RelayError("customer_step_unknown_shape")
    if not isinstance(value["steps"], list) or not 0 < len(value["steps"]) <= 4:
        raise RelayError("customer_step_count")
    for step in value["steps"]:
        if not isinstance(step, dict) or len(step) != 1:
            raise RelayError("customer_step_unknown_shape")
        ((kind, content),) = step.items()
        if kind == "send":
            valid = _are_texts(content)
        elif kind == "end":
            valid = _is_text(content)
        elif kind == "press":
            # "old" is the button that was on the screen when the customer last wrote.
            valid = content is True or content == "old"
        else:
            valid = kind == "next_gap" and content is True
        if not valid:
            raise RelayError("customer_step_invalid")
    return value


class Mailbox:
    """The runner's side. It only touches the local folder."""

    def __init__(self, folder: Path, silence_seconds: float = SILENCE_SECONDS, secret: str = "") -> None:
        self.folder = Path(folder)
        self.silence_seconds = silence_seconds
        self.secret = secret
        self.turn = 0
        self.a_round: bool | None = None

    def _publish(self, name: str, value: dict) -> None:
        if self.secret and self.secret in json.dumps(value, ensure_ascii=False, default=str):
            raise RelayError("message_contains_the_model_credential")
        write_whole(self.folder / name, as_bytes(value))

    def say(self, **clinic) -> None:
        self.turn += 1
        self.a_round = wants_a_round(clinic)
        self._publish(CLINIC, {"turn": self.turn, "state": "waiting", **clinic})

    def listen(self) -> list[dict] | dict[str, list[dict]]:
        """The next steps, of one customer or of everyone who waits. Silence ends the conversation, not the run."""
        deadline = time.monotonic() + self.silence_seconds
        path = self.folder / CUSTOMER
        while time.monotonic() < deadline:
            if path.exists():
                value = read_customer(path.read_bytes(), self.a_round)
                if value["answers"] == self.turn:
                    return value["by"] if "by" in value else value["steps"]
            if (self.folder / RELAY_DONE).exists():
                raise RelayError("relay_stopped")
            time.sleep(0.2)
        return [{"end": "no answer in time"}]

    def keep(self, report: dict) -> None:
        """What is finished so far. It reaches the branch with the next turn."""
        self._publish(REPORT, report)

    def close(self, report: dict) -> None:
        self.keep(report)
        self.say(state="closed")


class Side:
    """One checkout of the scratch branch. Both sides of the exchange use it."""

    def __init__(self, checkout: Path, remote: str, branch: str, token: str = "") -> None:
        self.checkout, self.remote, self.branch = Path(checkout), remote, branch
        self.env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        if token:
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            self.env.update(
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}",
            )
        self.checkout.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q")

    def git(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess:
        command = ["git", "-c", "user.name=live-customer", "-c", "user.email=live-customer@example.invalid", *arguments]
        try:
            result = subprocess.run(
                command, cwd=self.checkout, env=self.env, capture_output=True, check=False, encoding="utf-8", timeout=60,
            )
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess(command, 124, "", "")
        if check and result.returncode:
            # The command only. Its output could repeat a header.
            raise RelayError(f"git_{arguments[0]}_failed")
        return result

    def fetch(self) -> bool:
        """Take the newest state of the branch. False when it does not exist."""
        if self.git("fetch", "-q", "--depth=1", self.remote, self.branch, check=False).returncode:
            return False
        self.git("reset", "-q", "--hard", "FETCH_HEAD")
        return True

    def read(self, name: str) -> bytes | None:
        path = self.checkout / name
        return path.read_bytes() if path.is_file() and not path.is_symlink() else None

    def push(self, files: dict[str, bytes], *, new: bool = False) -> None:
        for attempt in range(5):
            if not new:
                self.fetch()
            for name, body in files.items():
                (self.checkout / name).write_bytes(body)
            self.git("add", "-A")
            self.git("commit", "-q", "--allow-empty", "-m", "live customer conversation")
            if not self.git("push", "-q", self.remote, f"HEAD:refs/heads/{self.branch}", check=False).returncode:
                return
            time.sleep(attempt + 1)
        raise RelayError("push_failed")

    def exists(self) -> bool:
        return bool(self.git("ls-remote", self.remote, f"refs/heads/{self.branch}").stdout.strip())

    def delete(self) -> None:
        self.git("push", "-q", self.remote, f":refs/heads/{self.branch}", check=False)


def _is_sent(folder: Path, sent: bytes | None) -> bool:
    clinic = folder / CLINIC
    return not clinic.exists() or clinic.read_bytes() == sent


def serve(folder: Path, side: Side, *, poll_seconds: float = 1.5, silence_seconds: float = SILENCE_SECONDS) -> None:
    """Run beside the runner until the lane is closed and read, then remove the branch."""
    if side.exists():
        raise RelayError("live_branch_already_exists")
    sent, seen, closed_at, failures = None, None, None, 0
    try:
        while closed_at is None or time.monotonic() - closed_at < silence_seconds:
            if closed_at is None and (folder / RUNNER_DONE).exists() and _is_sent(folder, sent):
                return  # The runner stopped before it could close the lane.
            clinic = folder / CLINIC
            body = clinic.read_bytes() if clinic.exists() else None
            try:
                if body is not None and body != sent:
                    files = {CLINIC: body}
                    if (folder / REPORT).exists():
                        files[REPORT] = (folder / REPORT).read_bytes()
                    side.push(files, new=sent is None)
                    sent = body
                    if json.loads(body)["state"] == "closed":
                        closed_at = time.monotonic()
                elif sent is not None and side.fetch():
                    customer = side.read(CUSTOMER)
                    if customer is not None and customer != seen:
                        try:
                            value = read_customer(customer, wants_a_round(json.loads(sent)))
                        except RelayError as exc:
                            # Said back, so that the customer does not wait for an answer.
                            reason = {"reason": str(exc), "after_turn": json.loads(sent)["turn"]}
                            side.push({REFUSED: as_bytes(reason)})
                        else:
                            write_whole(folder / CUSTOMER, customer)
                            if closed_at is not None and value["answers"] == json.loads(sent)["turn"]:
                                return
                        seen = customer
                failures = 0
            except RelayError:
                failures += 1
                if failures == MAX_FAILURES:
                    raise
            time.sleep(poll_seconds)
    finally:
        if sent is not None:
            side.delete()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    options = parser.parse_args()
    if os.getenv("OPENROUTER_API_KEY"):
        raise RelayError("the_relay_must_not_hold_the_model_credential")
    branch = branch_name(os.environ["LIVE_ID"], int(os.environ["LIVE_LANE"]))
    remote = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
    options.folder.mkdir(parents=True, exist_ok=True)
    side = Side(options.folder / "branch", remote, branch, os.environ["LIVE_RELAY_TOKEN"])
    try:
        serve(options.folder, side)
    finally:
        (options.folder / RELAY_DONE).touch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
