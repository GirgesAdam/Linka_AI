from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID, uuid4

from app.core.config import settings
from app.models.agent_action import AgentAction
from app.models.appointment import Appointment
from app.models.clinic_inventory import ServiceDevicePrice
from app.models.conversation import Conversation
from app.models.doctor_service import DoctorService
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.patient_package import PackageUsage, PatientPackage
from app.models.payment_transaction import PaymentAllocation, PaymentTransaction
from app.models.pulse_billing import (
    AppointmentPulseSettlement,
    PatientPulsePack,
    PulseUsage,
)
from app.models.service import Service
from app.models.workspace import Workspace
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from tools.agent_eval import run_batch_07 as batch7
from tools.agent_eval.harness import assert_demo_only, jsonable

TARGET_PR = 351
TARGET_PR_HEAD_SHA = "cd1a110ab05ac8e84249d24b3bfbb0452a144222"
EXPECTED_SUPABASE_HOST = "ycuxjlkhnubztgqmhtom.supabase.co"
EXPECTED_CLUSTER_SYSTEM_ID = "7666052913346410626"
EXPECTED_DATABASE_OID = "5"
EXPECTED_DATABASE_NAME = "postgres"
WORKSPACE_SLUG = "tia"
SKIPPED_SCENARIO = "b7_11_cancel_one_then_modify_other"
PRICING = {
    "input_per_million": 0.10,
    "cached_input_per_million": 0.01,
    "output_per_million": 0.50,
    "cache_write_multiplier": 1.25,
    "source": (
        "OpenAI API pricing, GPT-6 Luna Standard short-context rates, "
        "checked 2026-12-10: https://developers.openai.com/api/docs/pricing"
    ),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-slug", default=WORKSPACE_SLUG)
    parser.add_argument("--output-dir", default="backend/eval_results")
    parser.add_argument("--git-sha", default=os.getenv("GITHUB_SHA") or "unknown")
    parser.add_argument("--batch7-base-sha", required=True)
    parser.add_argument("--input-price-per-million", type=float, required=True)
    parser.add_argument("--cached-input-price-per-million", type=float, required=True)
    parser.add_argument("--output-price-per-million", type=float, required=True)
    parser.add_argument("--cache-write-multiplier", type=float, required=True)
    parser.add_argument("--pricing-source", required=True)
    parser.add_argument("--scenario", action="append", default=[])
    return parser.parse_args()


def _require_runtime_identity(ns: argparse.Namespace) -> None:
    required = {
        "ENVIRONMENT": "production",
        "DEMO_MODE": "true",
        "DEMO_ALLOW_EXTERNAL_DISPATCH": "false",
        "TIA_AGENT_EVAL_CONFIRM_DEMO": "1",
        "TARGET_PR_HEAD_SHA": TARGET_PR_HEAD_SHA,
        "TEST_BRANCH_SHA": os.getenv("GITHUB_SHA", ""),
        "GITHUB_REPOSITORY": "GirgesAdam/Linka_AI",
        "GITHUB_REF": "refs/heads/test/reschedule-target-continuity-20261210",
    }
    mismatches = [
        key for key, expected in required.items() if os.getenv(key) != expected
    ]
    if os.getenv("GITHUB_ACTIONS", "").lower() != "true":
        mismatches.append("GITHUB_ACTIONS")
    if not os.getenv("GITHUB_SHA"):
        mismatches.append("GITHUB_SHA")
    if mismatches:
        raise RuntimeError(
            "Refusing Batch 7 replay: runtime identity guard failed for "
            + ", ".join(sorted(set(mismatches)))
        )

    if ns.batch7_base_sha != TARGET_PR_HEAD_SHA:
        raise RuntimeError("Refusing Batch 7 replay: frozen PR head SHA mismatch.")
    if ns.git_sha != os.getenv("GITHUB_SHA"):
        raise RuntimeError("Refusing Batch 7 replay: harness SHA mismatch.")
    if settings.environment.lower() != "production":
        raise RuntimeError("Refusing Batch 7 replay outside Production.")
    if not settings.agent_v2_live_enabled:
        raise RuntimeError("Refusing Batch 7 replay: Agent V2 live mode is disabled.")
    if not settings.openai_api_key:
        raise RuntimeError("Refusing Batch 7 replay: OpenAI credentials are unavailable.")
    if settings.openai_model != "gpt-6-luna":
        raise RuntimeError("Refusing Batch 7 replay: unexpected primary model.")
    if os.getenv("DEMO_MODE", "").lower() != "true":
        raise RuntimeError("Refusing Batch 7 replay: DEMO_MODE must be true.")
    if os.getenv("DEMO_ALLOW_EXTERNAL_DISPATCH", "").lower() != "false":
        raise RuntimeError("Refusing Batch 7 replay: external dispatch must be disabled.")
    if urlparse(settings.supabase_url).hostname != EXPECTED_SUPABASE_HOST:
        raise RuntimeError("Refusing Batch 7 replay: Supabase project mismatch.")

    supplied_prices = (
        ns.input_price_per_million,
        ns.cached_input_price_per_million,
        ns.output_price_per_million,
        ns.cache_write_multiplier,
    )
    expected_prices = (
        PRICING["input_per_million"],
        PRICING["cached_input_per_million"],
        PRICING["output_per_million"],
        PRICING["cache_write_multiplier"],
    )
    if supplied_prices != expected_prices or ns.pricing_source != PRICING["source"]:
        raise RuntimeError("Refusing Batch 7 replay: pricing inputs are not the verified rates.")


def _verify_production_database(engine) -> dict[str, str | int]:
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
            "Refusing Batch 7 replay: Production database fingerprint did not match."
        )
    return identity


def _new_synthetic_patient(db: Session, workspace: Workspace) -> Patient:
    suffix = uuid4().hex[-9:]
    phone = f"+209{suffix}"
    patient = Patient(
        workspace_id=workspace.id,
        first_name="Batch7",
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


def _catalog_fixture_snapshot(engine, workspace_id: UUID) -> dict[str, list[dict]]:
    with Session(engine) as db:
        services = list(
            db.scalars(
                select(Service).where(
                    Service.workspace_id == workspace_id,
                    Service.slug.in_(
                        ("hydrafacial", "laser-hair-removal-underarm")
                    ),
                )
            )
        )
        service_ids = [row.id for row in services]
        doctor_links = (
            list(
                db.scalars(
                    select(DoctorService).where(
                        DoctorService.workspace_id == workspace_id,
                        DoctorService.service_id.in_(service_ids),
                    )
                )
            )
            if service_ids
            else []
        )
        device_prices = (
            list(
                db.scalars(
                    select(ServiceDevicePrice).where(
                        ServiceDevicePrice.workspace_id == workspace_id,
                        ServiceDevicePrice.service_id.in_(service_ids),
                    )
                )
            )
            if service_ids
            else []
        )
        return {
            "services": sorted(
                [
                    {
                        "id": str(row.id),
                        "slug": row.slug,
                        "name": row.name,
                        "category": row.category,
                        "operational_category": row.operational_category,
                        "duration_minutes": row.duration_minutes,
                        "price_minor": row.price_minor,
                        "requires_laser_device": row.requires_laser_device,
                        "is_active": row.is_active,
                    }
                    for row in services
                ],
                key=lambda row: row["slug"],
            ),
            "doctor_services": sorted(
                [
                    {
                        "id": str(row.id),
                        "doctor_id": str(row.doctor_id),
                        "service_id": str(row.service_id),
                        "is_active": row.is_active,
                    }
                    for row in doctor_links
                ],
                key=lambda row: (row["service_id"], row["doctor_id"], row["id"]),
            ),
            "device_prices": sorted(
                [
                    {
                        "id": str(row.id),
                        "service_id": str(row.service_id),
                        "device_key": row.device_key,
                        "device_name": row.device_name,
                        "price_minor": row.price_minor,
                        "duration_minutes": row.duration_minutes,
                        "currency": row.currency,
                        "is_active": row.is_active,
                    }
                    for row in device_prices
                ],
                key=lambda row: (row["service_id"], row["device_key"], row["id"]),
            ),
        }


def _count_for_patient(db: Session, model, workspace_id: UUID, patient_id: UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(model)
            .where(
                model.workspace_id == workspace_id,
                model.patient_id == patient_id,
            )
        )
        or 0
    )


def _verify_rollback(
    engine,
    *,
    patient_id: UUID | None,
    workspace_id: UUID | None,
    fixtures_before: dict[str, list[dict]],
) -> dict[str, object]:
    if patient_id is None or workspace_id is None:
        return {
            "rollback_verified": False,
            "reason": "synthetic_patient_identity_missing",
        }

    with Session(engine) as db:
        patient_absent = db.get(Patient, patient_id) is None
        counts = {
            "appointments": _count_for_patient(db, Appointment, workspace_id, patient_id),
            "conversations": _count_for_patient(db, Conversation, workspace_id, patient_id),
            "agent_actions": _count_for_patient(db, AgentAction, workspace_id, patient_id),
            "handoffs": _count_for_patient(db, HandoffRequest, workspace_id, patient_id),
            "packages": _count_for_patient(db, PatientPackage, workspace_id, patient_id),
            "pulse_packs": _count_for_patient(db, PatientPulsePack, workspace_id, patient_id),
            "payment_transactions": _count_for_patient(
                db, PaymentTransaction, workspace_id, patient_id
            ),
        }
        appointment_ids = select(Appointment.id).where(
            Appointment.workspace_id == workspace_id,
            Appointment.patient_id == patient_id,
        )
        conversation_ids = select(Conversation.id).where(
            Conversation.workspace_id == workspace_id,
            Conversation.patient_id == patient_id,
        )
        package_ids = select(PatientPackage.id).where(
            PatientPackage.workspace_id == workspace_id,
            PatientPackage.patient_id == patient_id,
        )
        pulse_pack_ids = select(PatientPulsePack.id).where(
            PatientPulsePack.workspace_id == workspace_id,
            PatientPulsePack.patient_id == patient_id,
        )
        transaction_ids = select(PaymentTransaction.id).where(
            PaymentTransaction.workspace_id == workspace_id,
            PaymentTransaction.patient_id == patient_id,
        )
        counts["messages"] = int(
            db.scalar(
                select(func.count())
                .select_from(Message)
                .where(
                    Message.workspace_id == workspace_id,
                    Message.conversation_id.in_(conversation_ids),
                )
            )
            or 0
        )
        counts["package_usages"] = int(
            db.scalar(
                select(func.count())
                .select_from(PackageUsage)
                .where(
                    PackageUsage.workspace_id == workspace_id,
                    PackageUsage.patient_package_id.in_(package_ids),
                )
            )
            or 0
        )
        counts["pulse_usages"] = int(
            db.scalar(
                select(func.count())
                .select_from(PulseUsage)
                .where(
                    PulseUsage.workspace_id == workspace_id,
                    or_(
                        PulseUsage.patient_pulse_pack_id.in_(pulse_pack_ids),
                        PulseUsage.appointment_id.in_(appointment_ids),
                    ),
                )
            )
            or 0
        )
        counts["pulse_settlements"] = int(
            db.scalar(
                select(func.count())
                .select_from(AppointmentPulseSettlement)
                .where(
                    AppointmentPulseSettlement.workspace_id == workspace_id,
                    AppointmentPulseSettlement.appointment_id.in_(appointment_ids),
                )
            )
            or 0
        )
        counts["payment_allocations"] = int(
            db.scalar(
                select(func.count())
                .select_from(PaymentAllocation)
                .where(
                    PaymentAllocation.workspace_id == workspace_id,
                    or_(
                        PaymentAllocation.transaction_id.in_(transaction_ids),
                        PaymentAllocation.appointment_id.in_(appointment_ids),
                    ),
                )
            )
            or 0
        )

    fixtures_after = _catalog_fixture_snapshot(engine, workspace_id)
    fixtures_restored = fixtures_after == fixtures_before
    all_children_absent = all(value == 0 for value in counts.values())
    return {
        "synthetic_patient_absent": patient_absent,
        "related_row_counts_after_rollback": counts,
        "related_rows_absent": all_children_absent,
        "batch7_catalog_fixtures_restored": fixtures_restored,
        "rollback_verified": patient_absent and all_children_absent and fixtures_restored,
    }


def _run_isolated_case(engine, workspace_slug: str, case_fn):
    with Session(engine) as db:
        workspace = db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
        if workspace is None:
            raise RuntimeError("Demo workspace not found before Batch 7 case.")
        assert_demo_only(workspace)
        workspace_id = workspace.id
    fixtures_before = _catalog_fixture_snapshot(engine, workspace_id)
    synthetic: dict[str, UUID] = {}
    original_quiet_patient = batch7.quiet_patient
    original_ensure_fixtures = batch7._ensure_batch2_catalog_fixtures

    def use_synthetic_patient(db: Session, workspace: Workspace) -> Patient:
        patient = _new_synthetic_patient(db, workspace)
        synthetic["patient_id"] = patient.id
        synthetic["workspace_id"] = workspace.id
        return patient

    def ensure_rollback_fixtures(db: Session, workspace: Workspace) -> dict[str, str]:
        service_ids = original_ensure_fixtures(db, workspace)
        hydrafacial = db.scalar(
            select(Service).where(
                Service.workspace_id == workspace.id,
                Service.slug == "hydrafacial",
            )
        )
        if hydrafacial is not None and (
            hydrafacial.requires_laser_device
            or hydrafacial.operational_category == "laser"
        ):
            hydrafacial.requires_laser_device = False
            hydrafacial.operational_category = "dermatology"
            db.flush()
        return service_ids

    batch7.quiet_patient = use_synthetic_patient
    batch7._ensure_batch2_catalog_fixtures = ensure_rollback_fixtures
    try:
        result = batch7._run_case(engine, workspace_slug, case_fn)
    finally:
        batch7.quiet_patient = original_quiet_patient
        batch7._ensure_batch2_catalog_fixtures = original_ensure_fixtures

    rollback = _verify_rollback(
        engine,
        patient_id=synthetic.get("patient_id"),
        workspace_id=synthetic.get("workspace_id"),
        fixtures_before=fixtures_before,
    )
    result.db_verification["rollback_verification"] = rollback
    return result, rollback


def _scenario_status(result, rollback: dict[str, object]) -> str:
    if not rollback.get("rollback_verified"):
        return "ROLLBACK_VERIFICATION_FAILED"
    if result.execution_error:
        return "INFRASTRUCTURE_FAILURE"
    if result.issues:
        return "FINDINGS_REQUIRING_REVIEW"
    return "DETERMINISTIC_PASS_MANUAL_REVIEW_PENDING"


def _task_evidence_projection(value: object) -> object:
    if not isinstance(value, dict):
        return value
    raw = value.get("raw") if isinstance(value.get("raw"), dict) else value
    return {
        "flow_id": value.get("flow_id"),
        "flow_version": value.get("flow_version"),
        "task_type": raw.get("task_type", value.get("task_type")),
        "task_version": raw.get("version", value.get("task_version")),
        "status": raw.get("status", value.get("status")),
        "target": raw.get("target", value.get("target")),
        "replacement": raw.get("replacement"),
        "pending_choice": raw.get("option_snapshot", value.get("pending_choice")),
        "write_authorization": raw.get(
            "write_authorization", value.get("write_authorization")
        ),
    }


def _scenario_compact(result, rollback: dict[str, object]) -> dict[str, object]:
    verification = result.db_verification
    evidence = verification.get("turn_state_evidence")
    compact_evidence = []
    if isinstance(evidence, list):
        for item in evidence:
            if not isinstance(item, dict):
                continue
            compact_evidence.append(
                {
                    "turn_number": item.get("turn_number"),
                    "customer_message": item.get("customer_message"),
                    "active_task_before": _task_evidence_projection(
                        item.get("active_task_before")
                    ),
                    "active_task_after": _task_evidence_projection(
                        item.get("active_task_after")
                    ),
                    "interpreter_operations": jsonable(
                        item.get("interpreter_operations") or []
                    ),
                    "plan_steps": jsonable(item.get("plan_steps") or []),
                    "trace_active_task": _task_evidence_projection(
                        item.get("trace_active_task")
                    ),
                    "trace_persisted_task": jsonable(
                        item.get("trace_persisted_task")
                    ),
                    "verified_reads": item.get("verified_reads") or [],
                    "outcomes": jsonable(item.get("outcomes") or []),
                }
            )
    return {
        "id": result.id,
        "status": _scenario_status(result, rollback),
        "execution_error": result.execution_error,
        "issues": result.issues,
        "evaluation": result.evaluation,
        "token_usage": result.token_usage,
        "cost": result.cost,
        "rollback_verification": rollback,
        "state_continuity_counters": (
            result.db_verification.get("state_continuity_counters") or {}
        ),
        "diagnostic_verification": {
            key: verification.get(key)
            for key in (
                "appointment_a",
                "appointment_b",
                "a_after",
                "b_after",
                "replacements_for_a",
                "replacements_for_b",
            )
            if key in verification
        },
        "turn_state_evidence": compact_evidence,
        "turns": [
            {
                "turn_number": turn.turn_number,
                "user_message": turn.user_message,
                "agent_response": turn.agent_response,
                "model": turn.model,
                "latency_ms": turn.latency_ms,
                "verified_reads": turn.verified_reads,
                "write_attempted": turn.write_attempted,
                "write_result": turn.write_result,
            }
            for turn in result.turns
        ],
    }


def main() -> int:
    ns = parse_args()
    _require_runtime_identity(ns)
    if ns.workspace_slug != WORKSPACE_SLUG:
        raise RuntimeError("Refusing Batch 7 replay: Demo workspace slug mismatch.")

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
            workspace_id_text = str(workspace.id)

        cases = [
            case_fn
            for case_fn in batch7.CASES
            if case_fn.__name__ != "case_11_cancel_one_then_modify_other"
        ]
        if ns.scenario:
            requested_scenarios = set(ns.scenario)
            cases = [
                case_fn for case_fn in cases if case_fn.__name__ in requested_scenarios
            ]
            missing_scenarios = requested_scenarios - {
                case_fn.__name__ for case_fn in cases
            }
            if missing_scenarios:
                raise RuntimeError(
                    "Unknown or excluded Batch 7 scenario(s): "
                    + ", ".join(sorted(missing_scenarios))
                )
        results = []
        rollback_results = []
        stopped_reason = None

        for case_fn in cases:
            result, rollback = _run_isolated_case(
                engine,
                WORKSPACE_SLUG,
                case_fn,
            )
            batch7._apply_cost(
                result,
                input_price=ns.input_price_per_million,
                cached_price=ns.cached_input_price_per_million,
                output_price=ns.output_price_per_million,
                cache_write_multiplier=ns.cache_write_multiplier,
            )
            results.append(result)
            rollback_results.append(rollback)
            print(
                "BATCH07_SCENARIO="
                + json.dumps(
                    _scenario_compact(result, rollback),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                flush=True,
            )
            if not rollback.get("rollback_verified"):
                stopped_reason = f"rollback verification failed for {result.id}"
                break
            if any(issue.get("severity") == "P0" for issue in result.issues):
                stopped_reason = f"P0 finding in {result.id}"
                break

        summary = batch7.summarize(results)
        counters = batch7._state_counter_summary(results)
        total_actual_cost = sum(
            float(row.cost.get("actual_total_usd") or 0) for row in results
        )
        total_without_cache = sum(
            float(row.cost.get("without_explicit_cache_usd") or 0)
            for row in results
        )
        total_turns = int(summary.get("total_turns") or 0)
        total_calls = int(summary.get("total_llm_calls") or 0)
        total_tokens = int(summary.get("tokens", {}).get("total_tokens") or 0)
        summary.update(
            {
                "scenarios_requested": len(cases),
                "scenarios_run": len(results),
                "previously_passed_s11_skipped": True,
                "rollback_verified_scenarios": sum(
                    bool(row.get("rollback_verified")) for row in rollback_results
                ),
                "rollback_failed_scenarios": sum(
                    not bool(row.get("rollback_verified")) for row in rollback_results
                ),
                "state_continuity_counters": counters,
                "average_turns_per_scenario": round(
                    total_turns / len(results), 2
                )
                if results
                else 0.0,
                "tokens_per_customer_turn": round(total_tokens / total_turns, 2)
                if total_turns
                else 0.0,
                "llm_calls_per_customer_turn": round(total_calls / total_turns, 3)
                if total_turns
                else 0.0,
                "e2e_latency_ms": sum(
                    int(turn.latency_ms) for row in results for turn in row.turns
                ),
                "cost": {
                    "actual_usd": round(total_actual_cost, 8),
                    "without_explicit_cache_usd": round(total_without_cache, 8),
                    "saving_usd": round(
                        max(0.0, total_without_cache - total_actual_cost), 8
                    ),
                    "saving_percent": round(
                        (
                            (total_without_cache - total_actual_cost)
                            / total_without_cache
                            * 100.0
                        )
                        if total_without_cache > 0
                        else 0.0,
                        2,
                    ),
                },
                "stopped_early": stopped_reason is not None,
                "stop_reason": stopped_reason,
            }
        )

        has_p0 = any(
            issue.get("severity") == "P0"
            for row in results
            for issue in row.issues
        )
        has_issues = any(row.issues for row in results)
        has_infra = any(row.execution_error for row in results)
        rollback_ok = all(
            bool(row.get("rollback_verified")) for row in rollback_results
        )
        if not rollback_ok:
            overall_status = "ROLLBACK_VERIFICATION_FAILED"
        elif has_infra:
            overall_status = "INFRASTRUCTURE_FAILURE"
        elif has_p0:
            overall_status = "P0_FINDING"
        elif has_issues:
            overall_status = "FINDINGS_REQUIRING_REVIEW"
        elif len(results) == len(cases):
            overall_status = "DETERMINISTIC_PASS_MANUAL_REVIEW_PENDING"
        else:
            overall_status = "INCOMPLETE_REPLAY"

        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        output_dir = Path(ns.output_dir)
        payload = {
            "run_metadata": {
                "target_pr": TARGET_PR,
                "target_pr_head_sha": TARGET_PR_HEAD_SHA,
                "test_branch_sha": ns.git_sha,
                "git_sha": ns.git_sha,
                "batch7_base_sha": TARGET_PR_HEAD_SHA,
                "scenario_version": batch7.SCENARIO_VERSION,
                "execution_runner": "github-actions",
                "runtime_environment": "production",
                "github_secret_environment": "staging",
                "workspace_slug": WORKSPACE_SLUG,
                "workspace_id": workspace_id_text,
                "database_identity": database_identity,
                "model": settings.openai_model,
                "fallback_model": settings.openai_fallback_model,
                "reasoning_effort": settings.openai_reasoning_effort,
                "database_policy": (
                    "Production DB; Demo workspace only; 15 remaining Batch 7 cases; "
                    "one outer PostgreSQL transaction per case; synthetic patient per "
                    "case; rollback and related-row/catalog-fixture restoration verified"
                ),
                "external_dispatch": (
                    "blocked by workspace_runtime_policy and DEMO_ALLOW_EXTERNAL_DISPATCH=false"
                ),
                "schema_or_migration_changes": False,
                "skipped_scenario": SKIPPED_SCENARIO,
                "pricing": {
                    "input_per_million": ns.input_price_per_million,
                    "cached_input_per_million": ns.cached_input_price_per_million,
                    "output_per_million": ns.output_price_per_million,
                    "cache_write_multiplier": ns.cache_write_multiplier,
                    "source": ns.pricing_source,
                },
                "generated_at": datetime.now(UTC).isoformat(),
                "demo_seed": {
                    "workspace_id": workspace_id_text,
                    "workspace_slug": WORKSPACE_SLUG,
                    "fixture_version": batch7.BATCH7_FIXTURE_VERSION,
                },
            },
            "status": overall_status,
            "stop_reason": stopped_reason,
            "scenario_results": [jsonable(row) for row in results],
            "rollback_results": rollback_results,
            "batch_summary": summary,
        }
        json_path = output_dir / f"batch_07_remaining_pr350_raw_{timestamp}.json"
        md_path = output_dir / f"batch_07_remaining_pr350_raw_{timestamp}.md"
        batch7._write_reports(payload, json_path, md_path)

        print(f"BATCH07_STATUS={overall_status}", flush=True)
        print(f"BATCH07_SCENARIOS_RUN={len(results)}", flush=True)
        print(f"BATCH07_ROLLBACKS_VERIFIED={summary['rollback_verified_scenarios']}", flush=True)
        print(f"BATCH07_TOTAL_TOKENS={total_tokens}", flush=True)
        print(f"BATCH07_TOTAL_LLM_CALLS={total_calls}", flush=True)
        print(f"BATCH07_ACTUAL_COST_USD={summary['cost']['actual_usd']}", flush=True)
        print(f"BATCH07_REPORT_JSON={json_path}", flush=True)
        print(f"BATCH07_REPORT_MD={md_path}", flush=True)
        print(
            "BATCH07_SUMMARY="
            + json.dumps(summary, ensure_ascii=False, separators=(",", ":")),
            flush=True,
        )

        if not rollback_ok or has_infra:
            return 1
        if has_p0:
            return 2
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
