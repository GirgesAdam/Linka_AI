import ast
import csv
import unittest

from tools.agent_v3_eval.architecture_quality import (
    DECISIONS,
    DOCS,
    PILOT_DIMENSIONS,
    PROBES,
    check_baseline,
    inventory,
    review_conversation,
    review_pilot,
    score_evidence,
)


def rows(name):
    with (DOCS / name).open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def evidence(key, **changes):
    return {"id": key, "source": "integrated_runtime", "revision": "demo", "reviewer": "test",
            "artifact": "synthetic", "observed": "control", "critical": False, "result": "pass", **changes}


class EvidenceTests(unittest.TestCase):
    def test_batch_one_inventory_tracks_every_source_and_journey(self):
        original = {row["test_id"] for row in rows("traceability.csv")}
        crosswalk = rows("traceability_scope_reset.csv")
        self.assertEqual(len(original), 318)
        self.assertEqual(len(crosswalk), 338)
        self.assertEqual({r["test_id"] for r in crosswalk}, original | {
            f"V3-SCOPE-{i:02}" for i in range(1, 21)
        })
        journeys = set()
        symbols = {}
        for row in crosswalk:
            key = row["test_id"]
            status = row["text_status"]
            self.assertIn(status, {"covered", "partial", "missing", "deferred", "obsolete", "clarify"}, key)
            self.assertTrue(row["text_expectation"] and row["evidence_limit"], key)
            journeys.update(row["journeys"].split())
            if status in {"covered", "partial"}:
                self.assertTrue(row["test_nodes"], key)
            if status == "covered":
                self.assertRegex(row["verified_sha"], "^[0-9a-f]{40}$", key)
            if status not in {"deferred", "obsolete"}:
                self.assertTrue(row["implementation"], key)
            for ref in row["test_nodes"].split() + row["implementation"].split():
                path, *names = ref.split("::")
                if path not in symbols:
                    tree = ast.parse((DOCS.parents[1] / path).read_text(encoding="utf-8-sig"))
                    symbols[path] = {n.name for n in ast.walk(tree)
                                     if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
                for name in names:
                    self.assertIn(name, symbols[path], key)
        self.assertEqual(journeys, {
            f"{prefix}{i:02}" for prefix, count in zip("QBPLSNX", (8, 12, 8, 10, 8, 6, 10), strict=True)
            for i in range(1, count + 1)
        })

    def test_a_source_criterion_cannot_be_dropped_or_reworded(self):
        baseline, crosswalk = rows("traceability.csv"), rows("traceability_scope_reset.csv")
        check_baseline(baseline, crosswalk)
        with self.assertRaises(ValueError):
            check_baseline(baseline, crosswalk[1:])
        with self.assertRaises(ValueError):
            check_baseline(baseline, [*crosswalk, crosswalk[0]])
        crosswalk[0] = {**crosswalk[0], "expected_ar": "أي نتيجة"}
        with self.assertRaises(ValueError):
            check_baseline(baseline, crosswalk)

    def test_tracks_are_counted_apart_and_nothing_passes_without_evidence(self):
        matrix = inventory()
        self.assertEqual({name: track["cases"] for name, track in matrix["tracks"].items()},
                         {"agent": 312, "staff": 3, "template": 23})
        self.assertEqual(len(matrix["capabilities"]), 24)
        self.assertEqual(len(PROBES), 12)
        self.assertTrue(set(matrix["decisions"]) >= DECISIONS)
        outside = matrix["outside_pass_counts"]
        self.assertEqual({name: len(ids) for name, ids in outside.items()}, {"deferred": 40, "obsolete": 1})
        # These owner amendments have no row in the register yet.
        self.assertEqual(
            matrix["amendments_without_a_case"], ["BL-A01", *(f"BL-A{number}" for number in range(13, 21))]
        )
        result = score_evidence([], "candidate")
        self.assertEqual(result["acceptance"], {
            "agent": {"unverified": 289, "not_counted": 23},
            "staff": {"unverified": 3},
            "template": {"unverified": 5, "not_counted": 18},
        })
        self.assertEqual(result["text_coverage_gate"], "unverified")
        self.assertNotIn("pass", result["decisions"].values())

    def test_each_decision_fails_on_one_contradicting_observation(self):
        matrix = inventory()
        outside = {key for ids in matrix["outside_pass_counts"].values() for key in ids}
        for decision, cases in matrix["decisions"].items():
            counted = [case for case in cases if case not in outside]
            with self.subTest(decision=decision):
                if not counted:
                    self.assertEqual(score_evidence([], "demo")["decisions"][decision], "not_counted")
                    continue
                entry = evidence(counted[0], critical=True)
                self.assertEqual(score_evidence([entry], "demo")["decisions"][decision], "fail")
                with self.assertRaises(ValueError):
                    score_evidence([{**entry, "source": "simulator"}], "demo")

    def test_no_duplicate_stale_or_deferred_evidence(self):
        entry = evidence("ADR-001")
        with self.assertRaises(ValueError):
            score_evidence([entry, entry], "demo")
        with self.assertRaises(ValueError):
            score_evidence([entry], "old")
        for ids in inventory()["outside_pass_counts"].values():
            with self.assertRaises(ValueError):
                score_evidence([evidence(ids[0])], "demo")

    def test_the_text_gate_needs_every_counted_case_and_probe(self):
        matrix = inventory()
        outside = {key for ids in matrix["outside_pass_counts"].values() for key in ids}
        entries = [evidence(r["test_id"]) for r in matrix["cases"] if r["test_id"] not in outside]
        entries += [evidence(f"ADR-{key}") for key in PROBES]
        result = score_evidence(entries, "demo")
        self.assertEqual(result["text_coverage_gate"], "pass")
        self.assertEqual(result["acceptance"]["agent"], {"pass": 289, "not_counted": 23})
        self.assertEqual(score_evidence(entries[1:], "demo")["text_coverage_gate"], "unverified")

    def test_fluent_reply_cannot_mask_a_write_or_internal_text(self):
        review = {"language_quality": 4, "clarification_quality": 4, "response_helpfulness": 4,
                  "quote": "تمام", "reason": "synthetic test", "reviewer": "fixture", "critical_failure": False}
        record = {"case": "P14-test", "transcript": [{"customer": "لأ"}, {"assistant": "تمام"}],
                  "trace": {"passed": True}, "business_writes": 1, "operational_writes": 0}
        self.assertEqual(review_conversation(record, review)["reply_quality"], "blocked")
        record["business_writes"] = 0
        self.assertEqual(review_conversation(record)["reply_quality"], "unreviewed")
        record["transcript"][1]["assistant"] = "تمام، اقتراح تجريبي: booking"
        self.assertEqual(review_conversation(record, review)["reply_quality"], "needs_review")
        with self.assertRaises(ValueError):
            review_conversation(record, {**review, "quote": "absent"})

    def test_approval_turn_must_follow_the_display(self):
        record = {"case": "P01-test", "business_writes": 1, "operational_writes": 0, "transcript": [
            {"customer": "احجز"}, {"customer": "موافق"},
            {"tool": "plan_booking", "outcome": "ok"}, {"assistant": "اقتراح"},
            {"tool": "execute_proposal", "outcome": "ok"}, {"assistant": "تم"}]}
        self.assertIn("incomplete_approval_sequence", review_conversation(record)["critical"])

    def test_missing_effects_and_unknown_scores_remain_visible(self):
        record = {"case": "P14-test", "transcript": [{"customer": "Hi"}, {"assistant": "Hello"}]}
        self.assertIn("missing_effect_evidence", review_conversation(record)["flags"])
        self.assertIsNone(review_conversation(record)["original_trace"])


REVIEW = {**dict.fromkeys(PILOT_DIMENSIONS, 4), "critical_failure": False,
          "reviewer": "fixture", "reason": "synthetic test", "quote": "تمام"}


class PilotReviewTests(unittest.TestCase):
    @staticmethod
    def report(**results):
        return {"cases": [{"case_id": key, "mechanical_result": result, "turns": [{"assistant": "تمام"}]}
                          for key, result in results.items()]}

    def outcome(self, mechanical, **changes):
        review = {**REVIEW, **changes}
        return review_pilot(self.report(P01=mechanical), {"P01": review})["cases"]["P01"]

    def test_a_person_can_lower_a_result_but_never_raise_it(self):
        self.assertEqual(self.outcome("ready_for_human_review"), "accepted")
        self.assertEqual(self.outcome("ready_for_human_review", understanding=2), "needs_review")
        self.assertEqual(self.outcome("ready_for_human_review", critical_failure=True), "failed")
        self.assertEqual(self.outcome("needs_review"), "needs_review")
        self.assertEqual(self.outcome("failed"), "failed")

    def test_every_conversation_that_ran_needs_a_cited_review(self):
        report = self.report(P01="ready_for_human_review", P02="not_run", P03="stopped")
        with self.assertRaises(ValueError):
            review_pilot(report, {})
        with self.assertRaises(ValueError):
            review_pilot(report, {"P01": {**REVIEW, "quote": "absent"}})
        with self.assertRaises(ValueError):
            review_pilot(report, {"P01": {**REVIEW, "language_quality": 5}})
        result = review_pilot(report, {"P01": REVIEW})
        self.assertEqual(result["counts"], {"accepted": 1, "not_run": 1, "stopped": 1})
        self.assertFalse(result["every_case_accepted"])
        self.assertEqual(result["decision"], "owner_go_no_go_required")


if __name__ == "__main__":
    unittest.main()
