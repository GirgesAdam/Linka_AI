from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID, uuid4

from app.core.config import settings
from app.models.agent_action import AgentAction
from app.models.appointment import Appointment
from app.models.conversation import Conversation
from app.models.patient import Patient
from app.models.service import Service
from app.models.workspace import Workspace
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from tools.agent_eval import run_batch_07 as batch7
from tools.agent_eval.harness import assert_demo_only, jsonable

TARGET_PR = 351
TARGET_PR_HEAD_SHA = "cd1a110ab05ac8e84249d24b3bfbb0452a144222"
EXPECTED_RAILWAY_PROJECT_ID = "f862f881-e39f-47d1-81e1-bc79caf370de"
EXPECTED_RAILWAY_ENVIRONMENT_ID = "c11d143a-9d4b-4565-8bce-d2b27aa8e663"
EXPECTED_RAILWAY_SERVICE_ID = "6a15007f-5730-4bf7-8ba6-0ea083919486"
EXPECTED_SUPABASE_HOST = "ycuxjlkhnubztgqmhtom.supabase.co"
EXPECTED_CLUSTER_SYSTEM_ID = "7666052913346410626"
EXPECTED_DATABASE_OID = "5"
EXPECTED_DATABASE_NAME = "postgres"
WORKSPACE_SLUG = "tia"


def _require_runtime_identity() -> None:
    # The API key lives in GitHub Actions Secrets. Run this isolated evaluator
    # there so the test consumes the authoritative secret instead of a stale
    # copy in Railway Variables. The production DB fingerprint below remains
    # mandatory before any write is attempted.
    required = {
        "ENVIRONMENT": "production",
        "TIA_AGENT_EVAL_CONFIRM_DEMO": "1",
        "TARGET_PR_HEAD_SHA": TARGET_PR_HEAD_SHA,
    }
    if os.getenv("GITHUB_ACTIONS", "").lower() == "true":
        required.update(
            {
                "GITHUB_REPOSITORY": "GirgesAdam/Linka_AI",
                "GITHUB_REF": (
                    "refs/heads/test/reschedule-target-continuity-20261210"
                ),
                "TEST_BRANCH_SHA": os.getenv("GITHUB_SHA", ""),
            }
        )
        if not os.getenv("GITHUB_SHA"):
            raise RuntimeError(
                "Refusing S11 replay: GitHub Actions commit identity is missing."
            )
        if os.getenv("GITHUB_SHA") != os.getenv("TEST_BRANCH_SHA"):
            raise RuntimeError(
                "Refusing S11 replay: TEST_BRANCH_SHA does not match GITHUB_SHA."
            )
    else:
        required.update(
            {
                "RAILWAY_PROJECT_ID": EXPECTED_RAILWAY_PROJECT_ID,
                "RAILWAY_ENVIRONMENT_ID": EXPECTED_RAILWAY_ENVIRONMENT_ID,
                "RAILWAY_ENVIRONMENT_NAME": "production",
                "RAILWAY_SERVICE_ID": EXPECTED_RAILWAY_SERVICE_ID,
                "RAILWAY_SERVICE_NAME": "tia-agent-eval",
                "RAILWAY_PROJECT_NAME": "Linka",
            }
        )

    mismatches = [
        key for key, expected in required.items()
        if os.getenv(key) != expected
    ]
    if mismatches:
        raise RuntimeError(
            "Refusing S11 replay: execution/database identity guard failed for "
            + ", ".join(mismatches)
        )

    if os.getenv("DEMO_MODE", "").lower() != "true":
        raise RuntimeError("Refusing S11 replay: DEMO_MODE must be true.")
    if os.getenv("DEMO_ALLOW_EXTERNAL_DISPATCH", "").lower() != "false":
        raise RuntimeError(
            "Refusing S11 replay: external dispatch must be explicitly disabled."
        )
    if settings.environment.lower() != "production":
        raise RuntimeError("Refusing S11 replay outside Production.")
    if not settings.agent_v2_live_enabled:
        raise RuntimeError("Refusing S11 replay: Agent V2 live mode is disabled.")
    if not settings.openai_api_key:
        raise RuntimeError("Refusing S11 replay: OpenAI credentials are unavailable.")

    supabase_host = urlparse(settings.supabase_url).hostname
    if supabase_host != EXPECTED_SUPABASE_HOST:
        raise RuntimeError("Refusing S11 replay: Supabase project identity mismatch.")


def _verify_production_database(engine) -> dict[str, str | int]:
    # Read-only identity query. The cluster fingerprint is the same one used by
    # the repository's Production DB attestation; no writes happen before it passes.
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT
                    current_database() AS database_name,
                    (
                        SELECT oid::text
                        FROM pg_catalog.pg_database
                        WHERE datname = current_database()
                    ) AS database_oid,
                    (
                        SELECT system_identifier::text
                        FROM pg_catalog.pg_control_system()
                    ) AS cluster_system_id,
                    current_setting('server_version_num')::integer AS server_version_num
                """
            )
        ).mappings().one()

    identity = {
        "database_name": str(row["database_name"]),
        "database_oid": str(row["database_oid"]),
        "cluster_system_id": str(row["cluster_system_id"]),
        "server_version_num": int(row["server_version_num"]),
    }
    if (
        identity["database_name"] != EXPECTED_DATABASE_NAME
        or identity["database_oid"] != EXPECTED_DATABASE_OID
        or identity["cluster_system_id"] != EXPECTED_CLUSTER_SYSTEM_ID
        or identity["server_version_num"] // 10000 != 17
    ):
        raise RuntimeError(
            "Refusing S11 replay: Production database fingerprint did not match."
        )
    return identity


def _new_synthetic_patient(db: Session, workspace: Workspace) -> Patient:
    suffix = uuid4().hex[-9:]
    phone = f"+209{suffix}"
    patient = Patient(
        workspace_id=workspace.id,
        first_name="S11",
        last_name="PR350RollbackProbe",
        phone=phone,
        phone_normalized=phone,
        preferred_language="ar",
        source="other",
        status="active",
        marketing_consent=False,
    )
    db.add(patient)
    db.flush()
    return patient


def case_11_cancel_one_then_modify_other(db: Session, workspace: Workspace):
    patient = _new_synthetic_patient(db, workspace)
    _created_patient["id"] = patient.id
    _created_patient["workspace_id"] = workspace.id

    # Batch 2's canonical Hydrafacial fixture is explicitly non-laser. Some
    # Production Demo rows predate that fixture and are incorrectly flagged as
    # laser services without any ServiceDevicePrice rows. Correct that catalog
    # flag only inside this rollback-only transaction so the original S11
    # appointment-targeting scenario can exercise its intended service flow.
    service = db.scalar(
        select(Service).where(
            Service.workspace_id == workspace.id,
            Service.slug == "hydrafacial",
        )
    )
    if service is None:
        raise RuntimeError("S11 fixture missing: Hydrafacial service was not found.")
    _created_patient["service_id"] = service.id
    _created_patient["service_requires_laser_before"] = service.requires_laser_device
    _created_patient["service_operational_category_before"] = service.operational_category
    if service.requires_laser_device or service.operational_category == "laser":
        service.requires_laser_device = False
        service.operational_category = "dermatology"
        db.flush()

    original_quiet_patient = batch7.quiet_patient
    batch7.quiet_patient = lambda _db, _workspace: patient
    try:
        # Run the original Batch 7 S11 scenario against the synthetic patient.
        return batch7.case_11_cancel_one_then_modify_other(db, workspace)
    finally:
        batch7.quiet_patient = original_quiet_patient


_created_patient: dict[str, UUID] = {}


def _verify_rollback(engine, result) -> dict[str, object]:
    patient_id = _created_patient.get("id")
    workspace_id = _created_patient.get("workspace_id")
    service_id = _created_patient.get("service_id")
    if patient_id is None or workspace_id is None or service_id is None:
        return {"rollback_verified": False, "reason": "synthetic_identity_missing"}

    with Session(engine) as db:
        patient_absent = db.get(Patient, patient_id) is None
        appointment_count = int(
            db.scalar(
                select(func.count())
                .select_from(Appointment)
                .where(
                    Appointment.workspace_id == workspace_id,
                    Appointment.patient_id == patient_id,
                )
            )
            or 0
        )
        conversation_count = int(
            db.scalar(
                select(func.count())
                .select_from(Conversation)
                .where(
                    Conversation.workspace_id == workspace_id,
                    Conversation.patient_id == patient_id,
                )
            )
            or 0
        )
        action_count = int(
            db.scalar(
                select(func.count())
                .select_from(AgentAction)
                .where(
                    AgentAction.workspace_id == workspace_id,
                    AgentAction.patient_id == patient_id,
                )
            )
            or 0
        )
        restored_service = db.get(Service, service_id)
        service_configuration_restored = (
            restored_service is not None
            and restored_service.requires_laser_device
            == _created_patient.get("service_requires_laser_before")
            and restored_service.operational_category
            == _created_patient.get("service_operational_category_before")
        )

    checks = {
        "synthetic_patient_absent": patient_absent,
        "appointments_for_synthetic_patient": appointment_count,
        "appointments_absent": appointment_count == 0,
        "conversations_for_synthetic_patient": conversation_count,
        "conversations_absent": conversation_count == 0,
        "agent_actions_for_synthetic_patient": action_count,
        "agent_actions_absent": action_count == 0,
        "temporary_service_fixture_reverted": service_configuration_restored,
    }
    checks["rollback_verified"] = all(
        (
            patient_absent,
            appointment_count == 0,
            conversation_count == 0,
            action_count == 0,
            service_configuration_restored,
        )
    )
    return checks


def main() -> int:
    _require_runtime_identity()
    engine = __import__("sqlalchemy").create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={
            "options": "-c statement_timeout=120000 -c lock_timeout=10000"
        },
    )
    try:
        database_identity = _verify_production_database(engine)
        with Session(engine) as db:
            workspace = db.scalar(
                select(Workspace).where(Workspace.slug == WORKSPACE_SLUG)
            )
            if workspace is None:
                raise RuntimeError("Demo workspace 'tia' was not found.")
            assert_demo_only(workspace)
            workspace_id = str(workspace.id)

        _created_patient.clear()
        # Batch 7's _run_case owns one outer PostgreSQL transaction. The agent's
        # Session commits become savepoints; the outer transaction is always rolled
        # back in its finally block, including exceptions and failed assertions.
        result = batch7._run_case(
            engine,
            WORKSPACE_SLUG,
            case_11_cancel_one_then_modify_other,
        )
        rollback = _verify_rollback(engine, result)
        turns = [
            {
                "turn_number": turn.turn_number,
                "user_message": turn.user_message,
                "agent_response": turn.agent_response,
                "model": turn.model,
                "latency_ms": turn.latency_ms,
                "token_usage": turn.token_usage,
                "verified_reads": turn.verified_reads,
                "actions": turn.actions,
                "write_attempted": turn.write_attempted,
                "write_result": turn.write_result,
                "handoff_state": turn.handoff_state,
                "structured_trace": turn.structured_trace,
                "context_metrics": turn.context_metrics,
            }
            for turn in result.turns
        ]

        status = (
            "INFRASTRUCTURE_FAILURE"
            if result.execution_error
            else "ROLLBACK_VERIFICATION_FAILED"
            if not rollback["rollback_verified"]
            else "INCOMPLETE_REPLAY"
            if len(turns) != 6
            else "FAIL"
            if result.issues
            else "PASS"
        )
        payload = {
            "run_metadata": {
                "target_pr": TARGET_PR,
                "target_pr_head_sha": TARGET_PR_HEAD_SHA,
                "test_branch_sha": os.getenv("TEST_BRANCH_SHA"),
                "execution_runner": (
                    "github-actions"
                    if os.getenv("GITHUB_ACTIONS", "").lower() == "true"
                    else "railway"
                ),
                "railway_project": (
                    None
                    if os.getenv("GITHUB_ACTIONS", "").lower() == "true"
                    else "Linka"
                ),
                "railway_environment": "production",
                "railway_service": (
                    None
                    if os.getenv("GITHUB_ACTIONS", "").lower() == "true"
                    else "tia-agent-eval"
                ),
                "workspace_slug": WORKSPACE_SLUG,
                "workspace_id": workspace_id,
                "database_identity": database_identity,
                "model": settings.openai_model,
                "fallback_model": settings.openai_fallback_model,
                "reasoning_effort": settings.openai_reasoning_effort,
                "database_policy": (
                    "Production DB; Demo workspace only; original S11 scenario; "
                    "single outer PostgreSQL transaction rolled back and verified"
                ),
                "external_dispatch": "blocked by workspace_runtime_policy + process guard",
                "schema_or_migration_changes": False,
            },
            "status": status,
            "rollback_verification": rollback,
            "scenario": {
                "id": result.id,
                "category": result.category,
                "purpose": result.purpose,
                "execution_error": result.execution_error,
                "evaluation": result.evaluation,
                "issues": result.issues,
                "token_usage": result.token_usage,
                "db_verification": result.db_verification,
                "turns": turns,
            },
        }
        raw = json.dumps(jsonable(payload), ensure_ascii=False, separators=(",", ":"))
        output_dir = Path(
            os.getenv("TIA_AGENT_EVAL_OUTPUT_DIR", "/app/backend/eval_results")
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        report_path = output_dir / "s11-pr350-production-rollback-report.json"
        report_path.write_text(
            json.dumps(jsonable(payload), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        print(f"S11_STATUS={status}", flush=True)
        print(f"S11_SCENARIO={result.id}", flush=True)
        print(f"S11_TURNS={len(turns)}", flush=True)
        print(f"S11_TOTAL_TOKENS={result.token_usage.get('total_tokens', 0)}", flush=True)
        print(f"S11_LLM_CALLS={result.token_usage.get('calls', 0)}", flush=True)
        print(f"S11_ROLLBACK_VERIFIED={rollback['rollback_verified']}", flush=True)
        print(f"S11_REPORT_PATH={report_path}", flush=True)

        encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
        print("S11_REPORT_BASE64_BEGIN", flush=True)
        for offset in range(0, len(encoded), 2800):
            print("S11_REPORT_BASE64=" + encoded[offset:offset + 2800], flush=True)
        print("S11_REPORT_BASE64_END", flush=True)

        if result.execution_error:
            print(f"S11_EXECUTION_ERROR={result.execution_error}", flush=True)
        if result.issues:
            print(
                "S11_ISSUES=" + json.dumps(result.issues, ensure_ascii=False),
                flush=True,
            )
        return 0 if status == "PASS" else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
