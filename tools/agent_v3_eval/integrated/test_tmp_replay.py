"""Temporary: every quote that the model asked for in the two weeks, on the saved clinic, with the code that is checked out."""

import json
import os
from datetime import datetime
from pathlib import Path

from app.agent_v3.model_gateway import Call
from app.agent_v3.tools.registry import Gate
from sqlalchemy.orm import Session

from tools.agent_v3_eval.clinic_story import STAGE_SCOPES, load_story
from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated import three_months
from tools.agent_v3_eval.integrated.test_three_months import (  # noqa: F401
    Everybody,
    clinic,
)


def test_replay(clinic):  # noqa: F811
    folder = Path(os.environ["EARLIER_FOLDER"])
    state, story, out = pilot.earlier_clinic(folder), load_story(), {}
    reports = [json.loads(path.read_text(encoding="utf-8")) for root in (folder, Path(os.environ["FIRST_FOLDER"])) for path in root.glob("**/*.json") if not path.stem.endswith("_clinic")]
    clock = three_months.ClinicClock(datetime.fromisoformat(state["clock"]))
    with clinic.connect() as connection, three_months.clinic_time(clock):
        outer = connection.begin()
        db = Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        three_months.restore_tables(db, state["tables"])
        db.commit()
        people = Everybody(story, 0)
        stage = three_months.Stage(db, story, clock, pilot.Conversation, people.model, people, story["stages"][STAGE_SCOPES[2]][1])
        stage.resume(state)
        for report in reports:
            for case in report["cases"]:
                scene = stage._scene(case["case_id"].split("-")[0])
                gate = Gate(db, scene.workspace, scene.conversation, scene.patient, clock.now)
                for turn in case["turns"]:
                    for index, call in enumerate(turn["tool_calls"]):
                        if call["name"] == "quote_services":
                            result = gate.execute(Call(call["name"], call["arguments"]))
                            if result["data"]:
                                result["data"].pop("quoted_at")
                            out[f"{case['case_id']} turn {turn['turn']} call {index} branch {bool(call['arguments']['branch_ref'])}"] = result
        out["catalog"] = gate.catalog_names()
        db.close()
        outer.rollback()
    Path(os.environ["REPLAY_OUT"]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
