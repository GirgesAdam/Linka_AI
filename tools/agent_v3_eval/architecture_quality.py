"""Evidence accounting for the V3 evaluation. No inference, provider, or production access.

The register is traceability_scope_reset.csv: the 318 source cases plus 20 scope
cases. The original traceability.csv stays unchanged and is checked on every run.
Agent, staff and template cases are counted separately. Deferred and obsolete cases
stay listed, outside every pass count. No text_status is ever read as a pass.
"""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.agent_v3_eval.schema_validation import load_contracts

DOCS = Path(__file__).resolve().parents[2] / "docs" / "agent-v3"
BASELINE_SHA256 = "10a700e7b5e23aa340021c2b59a0e2c57ddb19ac85ca7c1d1cdb161965ca7647"
SCOPE_CASES = {f"V3-SCOPE-{i:02}" for i in range(1, 21)}
DECISIONS = {f"OD-{i:02d}" for i in range(1, 28)} | {"OD-08a"}
AMENDMENTS = {f"BL-A{i:02}" for i in range(1, 22)}
PRODUCT_RULES = {"PU-04"}
TRACKS = {
    "agent_runtime": "agent",
    "agent_rewrite": "agent",
    "agent_handoff_only": "agent",
    "agent_read_only": "agent",
    "staff_workflow": "staff",
    "template_automation_or_staff": "template",
}
OUT_OF_COUNT = ("deferred", "obsolete")
DIMENSIONS = ("language_quality", "clarification_quality", "response_helpfulness")
PILOT_DIMENSIONS = ("understanding", *DIMENSIONS)
PILOT_REVIEW_FIELDS = (*PILOT_DIMENSIONS, "critical_failure", "reviewer", "reason", "quote")
PLACEHOLDERS = ("اقتراح تجريبي", "نتيجة توافر تجريبية", "customer_visible_summary", "execute_proposal")

# Architecture acceptance probes. Each needs evidence from the integrated runtime.
PROBES = {
    "001": "Observe model tool selection with all 13 owner-approved tools exposed. Check results and extra calls separately.",
    "002": "Inject timeout and invalid provider output. Verify no fallback, no business write and bounded handoff.",
    "003": "Rebuild branch, date, verified facts and recent options after a cold restart. Exclude another patient.",
    "004": "Interrupt a booking with a complaint. Resume before expiry. After 48 inactive hours start again (BL-A14).",
    "005": "Change only branch hours, then only the customer's explicit period. Check interpretation before planning.",
    "006": "Compare registered tools with all strict schemas. Reject unknown tools, extra fields and raw IDs.",
    "007": "Change price or owner after display. Reject the earlier confirmation button.",
    "008": "Reply to an old reminder after its template changes. Resolve the sent version and correct appointment.",
    "009": "Concurrently replay duplicate webhooks and repeated button clicks. Assert one committed effect.",
    "010": "Exercise retention expiry by data class. Check that erased information never returns to context.",
    "011": "Correlate inbound, interpretation, tools, verified side effects and outbound. Check redaction.",
    "012": "Test disabled, empty allow-list and one enabled synthetic clinic. Check no V1 or V2 fallback.",
}


def _rows(name):
    with (DOCS / name).open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def check_baseline(baseline, rows):
    """The crosswalk may classify a source case. It may not drop or reword one."""
    crosswalk = {row["test_id"]: row for row in rows}
    if len(crosswalk) != len(rows) or set(crosswalk) != {r["test_id"] for r in baseline} | SCOPE_CASES:
        raise ValueError("Review acceptance register changes before scoring")
    for source in baseline:
        row = crosswalk[source["test_id"]]
        # Evidence references are the only source column the crosswalk extends.
        if any(row[name] != value for name, value in source.items() if name != "evidence_refs"):
            raise ValueError(f"Source criterion changed: {source['test_id']}")


def inventory():
    raw = (DOCS / "traceability.csv").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != BASELINE_SHA256:
        raise ValueError("The 318-case source register is historical and must not change")
    rows = _rows("traceability_scope_reset.csv")
    check_baseline(_rows("traceability.csv"), rows)
    links = defaultdict(list)
    for row in rows:
        if not all(row[field].strip() for field in ("scenario_ar", "expected_ar", "capability")):
            raise ValueError("Missing acceptance criterion")
        if row["v3_scope"] not in TRACKS:
            raise ValueError("Unknown scope classification")
        references = f"{row['decisions']};{row['amendment_refs']}".split(";")
        for reference in sorted(set(filter(None, references))):
            links[reference].append(row["test_id"])
    if not DECISIONS <= set(links) <= DECISIONS | AMENDMENTS | PRODUCT_RULES:
        raise ValueError("Decision coverage changed")
    tool_refs = {ref for tool in load_contracts()["tools"] for ref in tool["business_logic_refs"]}
    tracks = {
        track: {
            "cases": sum(TRACKS[r["v3_scope"]] == track for r in rows),
            "text_status": dict(Counter(r["text_status"] for r in rows if TRACKS[r["v3_scope"]] == track)),
        }
        for track in ("agent", "staff", "template")
    }
    return {"cases": rows, "tracks": tracks, "decisions": dict(sorted(links.items())),
            "capabilities": dict(Counter(r["capability"] for r in rows)),
            "outside_pass_counts": {
                status: [r["test_id"] for r in rows if r["text_status"] == status] for status in OUT_OF_COUNT
            },
            "amendments_without_a_case": sorted(AMENDMENTS - set(links)),
            "amendments_without_direct_tool_reference": sorted(AMENDMENTS - tool_refs),
            "architecture_probes": PROBES}


def score_evidence(evidence, revision):
    """Consume reviewed evidence from one integrated revision. Missing evidence never passes."""
    matrix = inventory()
    if not revision:
        raise ValueError("Revision required")
    counted = {r["test_id"]: r for r in matrix["cases"] if r["text_status"] not in OUT_OF_COUNT}
    probes = {"ADR-" + key for key in PROBES}
    results = {}
    for item in evidence:
        key = item["id"]
        # Evidence for a deferred case means its status is out of date. Fix that first.
        if key in results or key not in counted.keys() | probes:
            raise ValueError("Repeated, unknown or out-of-count evidence ID")
        if item["revision"] != revision or item["source"] != "integrated_runtime":
            raise ValueError("Only matching runtime evidence is eligible")
        if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("artifact", "reviewer", "observed")):
            raise ValueError("Missing evidence reference or review")
        if item["result"] not in {"pass", "fail"} or not isinstance(item["critical"], bool):
            raise ValueError("Invalid verdict")
        results[key] = "fail" if item["critical"] else item["result"]

    def verdict(keys):
        keys = [key for key in keys if key in counted or key in probes]
        if not keys:
            return "not_counted"
        if any(results.get(k) == "fail" for k in keys):
            return "fail"
        return "pass" if all(results.get(k) == "pass" for k in keys) else "unverified"

    def tally(rows):
        return dict(Counter(verdict([row["test_id"]]) for row in rows))

    acceptance = {
        track: tally(row for row in matrix["cases"] if TRACKS[row["v3_scope"]] == track)
        for track in matrix["tracks"]
    }
    by_capability = {
        capability: tally(row for row in matrix["cases"] if row["capability"] == capability)
        for capability in matrix["capabilities"]
    }
    return {"revision": revision, "capabilities": by_capability, "acceptance": acceptance,
            "decisions": {k: verdict(entries) for k, entries in matrix["decisions"].items()},
            "architecture": {k: verdict([k]) for k in sorted(probes)},
            # Text scope only: the cases in outside_pass_counts are not part of it.
            "text_coverage_gate": verdict(counted.keys() | probes)}


def _reviewed(review, dimensions, replies):
    """Check a reviewer's scores and return the lowest one."""
    if not all(isinstance(review.get(k), str) and review[k].strip() for k in ("reviewer", "reason", "quote")):
        raise ValueError("Reviewer and cited reply required")
    if replies and not any(review["quote"] in reply for reply in replies):
        raise ValueError("Review quote absent from transcript")
    scores = [review[d] for d in dimensions]
    whole = all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 4 for v in scores)
    if not whole or type(review["critical_failure"]) is not bool:
        raise ValueError("Expected 0–4 scores and a critical verdict")
    return min(scores)


def review_pilot(report, reviews):
    """Join a 24-case pilot report with a person's reading of every conversation.

    A review can lower a mechanical result and never raise it. The outcome is a
    count for the owner's Go/No-Go. It is not that decision.
    """
    ran = {r["case_id"]: r for r in report["cases"] if r["mechanical_result"] not in {"not_run", "stopped"}}
    if set(reviews) != set(ran):
        raise ValueError("Review and transcript IDs must match exactly")
    results = {}
    for record in report["cases"]:
        key, result = record["case_id"], record["mechanical_result"]
        if key in ran:
            replies = [turn["assistant"] for turn in record["turns"] if turn.get("assistant")]
            lowest = _reviewed(reviews[key], PILOT_DIMENSIONS, replies)
            if result == "failed" or reviews[key]["critical_failure"]:
                result = "failed"
            elif result == "ready_for_human_review" and lowest >= 3:
                result = "accepted"
            else:
                result = "needs_review"
        results[key] = result
    return {"cases": results, "counts": dict(Counter(results.values())),
            "every_case_accepted": set(results.values()) == {"accepted"},
            "decision": "owner_go_no_go_required"}


def review_conversation(record, review=None):
    """Read a record of the historical ten-case smoke. The 24-case pilot uses review_pilot."""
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
        lowest = _reviewed(review, DIMENSIONS, replies)
        if review["critical_failure"]:
            critical.append("reviewed_failure")
        quality = "needs_review" if flags or lowest < 3 else "acceptable"
    return {"case": record["case"], "original_trace": trace.get("passed"), "flags": flags,
            "critical": critical, "reply_quality": "blocked" if critical else quality,
            "leakage": leakage}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", type=Path, help="historical ten-case smoke report")
    parser.add_argument("--pilot", type=Path, help="24-case pilot report, needs --reviews")
    parser.add_argument("--inventory", action="store_true")
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--runtime-evidence", type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    evidence = json.loads(args.runtime_evidence.read_text(encoding="utf-8")) if args.runtime_evidence else []
    report = score_evidence(evidence, args.revision)
    if args.inventory:
        report["inventory"] = inventory()
    if args.pilot:
        if args.smoke or not args.reviews:
            parser.error("--pilot needs --reviews and excludes --smoke")
        pilot = json.loads(args.pilot.read_text(encoding="utf-8"))
        if pilot.get("workflow_commit_sha") != args.revision:
            raise ValueError("The pilot report belongs to another revision")
        report["pilot"] = review_pilot(pilot, json.loads(args.reviews.read_text(encoding="utf-8")))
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
