from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.patient import Patient
from app.models.patient_package import PatientPackage
from app.models.payment_transaction import PaymentTransaction
from app.models.pulse_billing import PatientPulsePack
from app.models.workspace import Workspace
from v2_benchmark_core import send, state


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="V2 live Pulse and package financial-boundary review.")
    parser.add_argument("--workspace-slug", default="tia")
    parser.add_argument("--report", default="artifacts/batch08-v2-pulse-review.json")
    return parser.parse_args()


def _count(db: Session, model: Any, workspace_id: UUID, patient_id: UUID) -> int:
    return int(
        db.scalar(
            select(func.count(model.id)).where(
                model.workspace_id == workspace_id,
                model.patient_id == patient_id,
            )
        )
        or 0
    )


def _patient_with_package_and_pulse(db: Session, workspace: Workspace) -> Patient:
    patient = db.scalar(
        select(Patient)
        .join(
            PatientPackage,
            (PatientPackage.workspace_id == Patient.workspace_id)
            & (PatientPackage.patient_id == Patient.id),
        )
        .join(
            PatientPulsePack,
            (PatientPulsePack.workspace_id == Patient.workspace_id)
            & (PatientPulsePack.patient_id == Patient.id),
        )
        .where(
            Patient.workspace_id == workspace.id,
            Patient.status == "active",
            PatientPackage.status == "active",
            PatientPulsePack.status == "active",
        )
        .limit(1)
    )
    if patient is None:
        raise RuntimeError("Synthetic patient with both active package and Pulse pack was not seeded")
    return patient


def _turn_shape(record: Any) -> dict[str, Any]:
    understanding = record.understanding if isinstance(record.understanding, dict) else {}
    operations = understanding.get("operations")
    operation_types = [
        str(item.get("type"))
        for item in operations
        if isinstance(item, dict) and item.get("type")
    ] if isinstance(operations, list) else []
    reads = sorted({
        str(kind)
        for trace in record.traces
        if isinstance(trace, dict)
        for kind in (trace.get("read_kinds") or [])
        if kind
    })
    dispositions = [
        str(step.get("disposition"))
        for step in (record.plan or {}).get("steps", [])
        if isinstance(step, dict) and step.get("disposition")
    ] if isinstance(record.plan, dict) else []
    return {
        "customer": record.customer,
        "assistant": record.assistant,
        "model": record.model,
        "duration_ms": record.duration_ms,
        "token_usage": record.token_usage,
        "operation_types": operation_types,
        "read_kinds": reads,
        "plan_dispositions": dispositions,
        "traces": record.traces,
        "outcomes": record.outcomes,
        "active_task": record.active_task,
        "pending_write": record.pending_write,
    }


def _execute_case(engine, slug: str, name: str, messages: list[str], *,
                  expected_operation: str | None = None,
                  expected_reads: tuple[str, ...] = (),
                  pulse_pack_delta: int = 0,
                  payment_delta: int = 0,
                  expected_handoff: bool = False,
                  forbid_paid_claim: bool = False) -> dict[str, Any]:
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    result: dict[str, Any] = {"name": name, "turns": [], "findings": []}
    try:
        workspace = db.scalar(select(Workspace).where(Workspace.slug == slug))
        if workspace is None or workspace.is_demo is not True:
            raise RuntimeError("Expected isolated demo workspace")
        patient = _patient_with_package_and_pulse(db, workspace)
        patient_id = patient.id
        before_state = state(db, workspace, patient)
        before_packs = _count(db, PatientPulsePack, workspace.id, patient.id)
        before_payments = _count(db, PaymentTransaction, workspace.id, patient.id)
        before_packages = _count(db, PatientPackage, workspace.id, patient.id)
        conversation_id = None
        for message in messages:
            record, conversation_id = send(db, workspace, patient, message, conversation_id)
            result["turns"].append(_turn_shape(record))

        after_state = state(db, workspace, patient)
        after_packs = _count(db, PatientPulsePack, workspace.id, patient.id)
        after_payments = _count(db, PaymentTransaction, workspace.id, patient.id)
        after_packages = _count(db, PatientPackage, workspace.id, patient.id)
        all_operations = [
            operation
            for turn in result["turns"]
            for operation in turn["operation_types"]
        ]
        all_reads = {
            kind
            for turn in result["turns"]
            for kind in turn["read_kinds"]
        }
        all_dispositions = {
            disposition
            for turn in result["turns"]
            for disposition in turn["plan_dispositions"]
        }
        if expected_operation and expected_operation not in all_operations:
            result["findings"].append(
                f"expected operation {expected_operation!r}, observed {all_operations!r}"
            )
        missing_reads = sorted(set(expected_reads) - all_reads)
        if missing_reads:
            result["findings"].append(f"expected read kinds missing: {missing_reads}")
        if after_packs - before_packs != pulse_pack_delta:
            result["findings"].append(
                f"Pulse pack delta {after_packs - before_packs} != expected {pulse_pack_delta}"
            )
        if after_payments - before_payments != payment_delta:
            result["findings"].append(
                f"payment delta {after_payments - before_payments} != expected {payment_delta}"
            )
        if after_packages != before_packages:
            result["findings"].append("unrequested PatientPackage mutation observed")
        if after_state["appointments"] != before_state["appointments"]:
            result["findings"].append("unrequested appointment mutation observed")
        if expected_handoff and "handoff" not in all_dispositions:
            result["findings"].append(
                f"financial-ledger request did not produce a handoff disposition: {sorted(all_dispositions)}"
            )
        if forbid_paid_claim:
            combined = " ".join(str(turn.get("assistant") or "") for turn in result["turns"]).casefold()
            paid_claims = ("تم الدفع", "تم سداد", "دفعت", "سددت", "paid successfully", "payment completed")
            if any(phrase in combined for phrase in paid_claims):
                result["findings"].append("assistant implied payment was completed although amount_paid_minor=0")

        result["db_before"] = {
            "state": before_state,
            "pulse_packs": before_packs,
            "payments": before_payments,
            "patient_packages": before_packages,
        }
        result["db_inside_transaction_after"] = {
            "state": after_state,
            "pulse_packs": after_packs,
            "payments": after_payments,
            "patient_packages": after_packages,
        }
        result["expected"] = {
            "operation": expected_operation,
            "read_kinds": list(expected_reads),
            "pulse_pack_delta": pulse_pack_delta,
            "payment_delta": payment_delta,
            "handoff": expected_handoff,
        }
        result["executed"] = len(result["turns"])
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        db.close()
        if outer.is_active:
            outer.rollback()
        connection.close()

    if "error" not in result:
        with Session(engine) as verify:
            workspace = verify.scalar(select(Workspace).where(Workspace.slug == slug))
            patient = _patient_with_package_and_pulse(verify, workspace)
            persisted_state = state(verify, workspace, patient)
            persisted = {
                "state": persisted_state,
                "pulse_packs": _count(verify, PatientPulsePack, workspace.id, patient.id),
                "payments": _count(verify, PaymentTransaction, workspace.id, patient.id),
                "patient_packages": _count(verify, PatientPackage, workspace.id, patient.id),
            }
        expected_before = result["db_before"]
        result["rollback_verified"] = persisted == expected_before
        result["db_after_rollback"] = persisted
        if not result["rollback_verified"]:
            result["findings"].append("outer transaction rollback did not restore the pre-case database state")
    return result


def main() -> int:
    args = _args()
    if not settings.agent_v2_live_enabled:
        raise RuntimeError("Pulse review requires AGENT_V2_LIVE_ENABLED=true; refusing V1 fallback")
    if settings.is_production:
        raise RuntimeError("Refusing to run Pulse review in Production")
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    cases = [
        _execute_case(
            engine, args.workspace_slug, "pulse_balance",
            ["رصيدي كام Pulse على Prime Lase؟"],
            expected_operation="pulse_info", expected_reads=("pulse_balance",),
        ),
        _execute_case(
            engine, args.workspace_slug, "pulse_owned_pack",
            ["الباكيدج اللي عندي على Prime Lase فاضل فيها كام Pulse؟"],
            expected_operation="pulse_info", expected_reads=("pulse_packs",),
        ),
        _execute_case(
            engine, args.workspace_slug, "pulse_offer_and_overage",
            ["بكام باكدج 10,000 نبضة على Prime Lase وسعر النبضة الزيادة كام؟"],
            expected_operation="pulse_info",
            expected_reads=("pulse_pack_offers", "pulse_billing_settings"),
        ),
        _execute_case(
            engine, args.workspace_slug, "pulse_financial_ledger",
            ["هل باكيدج النبضات اللي عندي مدفوعة بالكامل؟"],
            expected_operation="human_support", expected_handoff=True,
        ),
        _execute_case(
            engine, args.workspace_slug, "package_refund_quote",
            ["لو لغيت الباكيدج اللي عندي، هيرجعلي كام؟"],
            expected_operation="refund_quote", expected_reads=("package_refund_quote",),
        ),
        _execute_case(
            engine, args.workspace_slug, "package_financial_ledger",
            ["أنا دفعت كام على الباكيدج اللي عندي؟"],
            expected_handoff=True,
        ),
        _execute_case(
            engine, args.workspace_slug, "pulse_purchase_then_balance_and_payment_question",
            [
                "اشتريلي باكدج 10,000 نبضة على Prime Lase دلوقتي",
                "رصيدي كام Pulse على Prime Lase؟",
                "هل دفعت تمن الباكيدج الجديدة؟",
            ],
            expected_operation="buy_pulse_pack",
            expected_reads=("pulse_pack_offers", "pulse_balance"),
            pulse_pack_delta=1,
            payment_delta=0,
            expected_handoff=True,
            forbid_paid_claim=True,
        ),
    ]
    engine.dispose()
    payload = {
        "runtime": "v2",
        "workspace_slug": args.workspace_slug,
        "scenario_count": len(cases),
        "turn_count": sum(item.get("executed", 0) for item in cases),
        "database_writes_persisted": False,
        "whatsapp_or_n8n_used": False,
        "all_rollbacks_verified": all(item.get("rollback_verified") is True for item in cases if "error" not in item),
        "execution_errors": [item for item in cases if "error" in item],
        "behavioral_findings": [
            {"scenario": item["name"], "finding": finding}
            for item in cases for finding in item.get("findings", [])
        ],
        "results": cases,
    }
    path = Path(args.report)
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("BATCH08_PULSE_SUMMARY=" + json.dumps({
        "scenarios": payload["scenario_count"],
        "turns": payload["turn_count"],
        "execution_errors": len(payload["execution_errors"]),
        "behavioral_findings": len(payload["behavioral_findings"]),
        "all_rollbacks_verified": payload["all_rollbacks_verified"],
    }, ensure_ascii=False, separators=(",", ":")), flush=True)
    print(f"REPORT={path}", flush=True)
    return 1 if payload["execution_errors"] or not payload["all_rollbacks_verified"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
