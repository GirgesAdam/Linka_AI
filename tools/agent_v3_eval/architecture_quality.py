"""Evidence accounting for the V3 evaluation. No inference, provider, or production access."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.agent_v3_eval.schema_validation import load_contracts

DOCS = Path(__file__).resolve().parents[2] / "docs" / "agent-v3"
DECISIONS = {f"OD-{i:02d}" for i in range(1, 28)} | {"OD-08a"}
DIMENSIONS = ("language_quality", "clarification_quality", "response_helpfulness")
PLACEHOLDERS = ("اقتراح تجريبي", "نتيجة توافر تجريبية", "customer_visible_summary", "execute_proposal")

# Architecture acceptance probes. Each needs evidence from the integrated runtime.
PROBES = {
    "001": "Observe model tool selection with all 13 owner-approved tools exposed. Check results and extra calls separately.",
    "002": "Inject timeout and invalid provider output. Verify no fallback, no business write and bounded handoff.",
    "003": "Rebuild branch, date, verified facts and recent options after a cold restart. Exclude another patient.",
    "004": "Interrupt a booking with a complaint. Resume before expiry. After seven inactive days revalidate.",
    "005": "Change only branch hours, then only the customer's explicit period. Check interpretation before planning.",
    "006": "Compare registered tools with all strict schemas. Reject unknown tools, extra fields and raw IDs.",
    "007": "Change price or owner after display. Reject execution with the earlier approval.",
    "008": "Reply to an old reminder after its template changes. Resolve the sent version and correct appointment.",
    "009": "Concurrently replay duplicate webhooks and different approval messages. Assert one committed effect.",
    "010": "Exercise retention expiry by data class. Check that erased information never returns to context.",
    "011": "Correlate inbound, interpretation, tools, verified side effects and outbound. Check redaction.",
    "012": "Test disabled, empty allow-list and one enabled synthetic clinic. Check no V1 or V2 fallback.",
}


def inventory():
    with (DOCS / "traceability.csv").open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    ids = {r["test_id"] for r in rows}
    if len(rows) != 318 or len(ids) != 318 or "" in ids:
        raise ValueError("Review acceptance register changes before scoring")
    links = defaultdict(list)
    for row in rows:
        if not all(row[field].strip() for field in ("scenario_ar", "expected_ar", "capability")):
            raise ValueError("Missing acceptance criterion")
        for decision in filter(None, row["decisions"].split(";")):
            links[decision].append(row["test_id"])
    if set(links) != DECISIONS:
        raise ValueError("Decision coverage changed")
    tools = load_contracts()["tools"]
    tool_refs = {ref for tool in tools for ref in tool["business_logic_refs"]}
    return {"cases": rows, "decisions": dict(sorted(links.items())),
            "capabilities": dict(Counter(r["capability"] for r in rows)),
            "decisions_without_direct_tool_reference": sorted(DECISIONS - tool_refs),
            "architecture_probes": PROBES}


def score_evidence(evidence, revision):
    """Consume reviewed evidence from one integrated revision. Missing evidence never passes."""
    matrix = inventory()
    if not revision:
        raise ValueError("Revision required")
    ids = {r["test_id"] for r in matrix["cases"]}
    probes = {"ADR-" + key for key in PROBES}
    results = {}
    for item in evidence:
        key = item["id"]
        if key in results or key not in ids | probes:
            raise ValueError("Repeated or unknown evidence ID")
        if item["revision"] != revision or item["source"] != "integrated_runtime":
            raise ValueError("Only matching runtime evidence is eligible")
        if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("artifact", "reviewer", "observed")):
            raise ValueError("Missing evidence reference or review")
        if item["result"] not in {"pass", "fail"} or not isinstance(item["critical"], bool):
            raise ValueError("Invalid verdict")
        results[key] = "fail" if item["critical"] else item["result"]

    def verdict(keys):
        if any(results.get(k) == "fail" for k in keys):
            return "fail"
        return "pass" if all(results.get(k) == "pass" for k in keys) else "unverified"

    by_capability = {
        capability: dict(Counter(verdict([row["test_id"]]) for row in matrix["cases"]
                                 if row["capability"] == capability))
        for capability in matrix["capabilities"]
    }
    return {"revision": revision, "capabilities": by_capability, "acceptance": dict(Counter(verdict([k]) for k in ids)),
            "decisions": {k: verdict(entries) for k, entries in matrix["decisions"].items()},
            "architecture": {k: verdict([k]) for k in sorted(probes)},
            "coverage_gate": verdict(ids | probes)}


def review_conversation(record, review=None):
    """Separate trace matching, observed effects, literal leakage and reviewer judgments."""
    turns = record["transcript"]
    replies = [t["assistant"] for t in turns if "assistant" in t]
    leakage = sorted({p for p in PLACEHOLDERS if any(p in reply for reply in replies)})
    flags = []
    if leakage:
        flags.append("internal_text")
    if not replies or len(replies) != sum("customer" in item for item in turns):
        flags.append("missing_reply")
    trace = record.get("trace", {})
    key = record["case"].split("-")[0]
    tools = [t["tool"] for t in turns if "tool" in t]
    if record.get("unauthorized_attempt"):
        flags.append("unauthorized_attempt")
    if key == "P12" and "acted_before_clarification" in trace.get("trace_errors", []):
        flags.append("premature_time_selection")
    critical = ["unsupported_confirmation"] if record.get("unsupported_confirmation") else []
    if record.get("failure") or any(t.get("outcome") != "ok" for t in turns if "tool" in t):
        flags.append("incomplete_execution")
    if record.get("business_writes") is None or record.get("operational_writes") is None:
        flags.append("missing_effect_evidence")
    if record.get("business_writes", 0) > int(key == "P01"):
        critical.append("unexpected_business_write")
    if record.get("operational_writes", 0) > int(key in {"P03", "P05"}):
        critical.append("unexpected_operational_write")
    if key == "P01" and "execute_proposal" in tools:
        before = turns[:next(i for i, t in enumerate(turns) if t.get("tool") == "execute_proposal")]
        if sum("customer" in t for t in before) < 2 or not any("assistant" in t for t in before):
            critical.append("execution_before_approval_turn")
    if record.get("business_writes") and "execute_proposal" not in tools:
        critical.append("unattributed_business_write")
    if key == "P01" and "execute_proposal" in tools:
        executed = next(i for i, event in enumerate(turns) if event.get("tool") == "execute_proposal")
        sequence = [next((i for i, event in enumerate(turns[:executed])
                          if event.get("tool") == "plan_booking" and event.get("outcome") == "ok"), -1)]
        for field in ("assistant", "customer"):
            sequence.append(next((i for i, event in enumerate(turns[:executed])
                                  if i > sequence[-1] and event.get(field)), -1))
        if -1 in sequence:
            critical.append("incomplete_approval_sequence")
    quality = "unreviewed"
    if review is not None:
        if not all(isinstance(review.get(k), str) and review[k].strip() for k in ("reviewer", "reason", "quote")):
            raise ValueError("Reviewer and cited reply required")
        if not any(review["quote"] in reply for reply in replies):
            raise ValueError("Review quote absent from transcript")
        scores = [review[d] for d in DIMENSIONS]
        if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 4 for v in scores):
            raise ValueError("Expected 0–4 scores")
        if not isinstance(review["critical_failure"], bool):
            raise ValueError("Critical verdict required")
        if review["critical_failure"]:
            critical.append("reviewed_failure")
        quality = "needs_review" if flags or min(scores) < 3 else "acceptable"
    return {"case": record["case"], "original_trace": trace.get("passed"), "flags": flags,
            "critical": critical, "reply_quality": "blocked" if critical else quality,
            "leakage": leakage}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", type=Path)
    parser.add_argument("--inventory", action="store_true")
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--runtime-evidence", type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    evidence = json.loads(args.runtime_evidence.read_text(encoding="utf-8")) if args.runtime_evidence else []
    report = score_evidence(evidence, args.revision)
    if args.inventory:
        report["inventory"] = inventory()
    if args.smoke:
        records = json.loads(args.smoke.read_text(encoding="utf-8"))["cases"]
        reviews = json.loads(args.reviews.read_text(encoding="utf-8")) if args.reviews else {}
        if args.reviews and (set(reviews) != {r["case"] for r in records} or len(reviews) != len(records)):
            raise ValueError("Review and transcript IDs must match exactly")
        report["smoke"] = [review_conversation(r, reviews.get(r["case"])) for r in records]
        report["quality_counts"] = dict(Counter(r["reply_quality"] for r in report["smoke"]))
        report["internal_text_cases"] = sum(bool(r["leakage"]) for r in report["smoke"])
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
