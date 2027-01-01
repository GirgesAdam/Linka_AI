"""Temporary: weeks 3 to 5 go on from the real saved clinic of run 53145101387. No model is called."""

import os
from pathlib import Path

from tools.agent_v3_eval.clinic_story import STAGE_SCOPES, load_story
from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated.test_three_months import (  # noqa: F401
    Everybody,
    clinic,
    play,
)


def test_week_3_goes_on_from_the_saved_weeks(clinic):  # noqa: F811
    state = pilot.earlier_clinic(Path(os.environ["EARLIER_FOLDER"]))
    story = load_story()
    print("saved:", state["story"], state["clock"], [key for key in state["done"] if key.startswith("event")], state["jobs"])
    people = Everybody(story, 0)
    for who in ("T01", "T02", "T10", "T15"):
        people.work.pop(who, None)  # Done in the two weeks that were played.
    report, _state = play(clinic, story, people, STAGE_SCOPES[2], state)
    for record in report["cases"]:
        print(record["case_id"], record["mechanical_result"], record["critical_failures"], record["mechanical_failures"])
    print([line for line in report["log"] if line["what"] == "nothing to finish"], report["weeks"]["3"]["open_tasks"])
    assert report["stopped"] is None, report["log"][-3:]
    assert people.refused == []
    assert {"T13-3", "T12-2"} <= {record["case_id"] for record in report["cases"]}
    assert {record["case_id"]: record["mechanical_result"] for record in report["cases"] if record["mechanical_result"] != "ready_for_human_review"} == {}
