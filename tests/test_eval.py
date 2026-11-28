"""Phase 10 tests: the evaluation metrics themselves (offline, no LLM)."""
import csv
import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

QUERIES = yaml.safe_load((ROOT / "eval" / "test_queries.yaml").read_text(encoding="utf-8"))
Q = {q["id"]: q for q in QUERIES}
BOUNDS_S01_SPARSE = [{"name": "compute_bounds", "status": "SUCCESS",
                      "result": {"status": "SUCCESS", "lower": 2, "upper": 196, "total": 1000, "upper_pct": 19.6}}]


def test_query_file_matches_spec():
    assert [q["id"] for q in QUERIES] == [f"Q{i:02d}" for i in range(1, 21)]
    for q in QUERIES:
        assert {"id", "category", "query", "required_tools", "forbidden_tools", "expect_status", "expect_numbers"} <= set(q)
        assert bool(q.get("bounds_for")) == q["expect_numbers"]


def test_tool_selection():
    assert ev.tool_selection_ok(Q["Q01"], ["diff_rules"])
    assert not ev.tool_selection_ok(Q["Q01"], ["diff_rules", "compute_bounds"])      # forbidden
    assert not ev.tool_selection_ok(Q["Q11"], ["compute_bounds", "explain_result"])   # diff_rules missing
    assert ev.tool_selection_ok(Q["Q16"], [])


def test_numeric_faithfulness():
    trace = BOUNDS_S01_SPARSE
    assert ev.unsupported_numbers("For S01, between 2 and 196 of 1,000 requests (19.6%).", trace) == []
    assert ev.unsupported_numbers("Step 3: about 150 requests.", trace) == ["150"]       # 3 ignored, 150 invented
    assert ev.unsupported_numbers("Scenario S14 and Q20 are ids, not numbers.", []) == []


def test_result_correctness():
    assert ev.result_correct("between 2 and 196 requests", [(2, 196)])
    assert not ev.result_correct("between 2 and 195 requests", [(2, 196)])
    assert ev.result_correct("No requests change at all.", [(0, 0)])
    assert ev.result_correct("lower 0, upper 0", [(0, 0)])
    assert ev.result_correct("S04: 3-231; S11: 2-176", [(3, 231), (2, 176)])


def test_graceful_failure():
    err_trace = [{"name": "compute_bounds", "status": "ERROR", "result": {"status": "ERROR", "message": "line 8"}}]
    good = "The new policy file has a YAML parse error at line 8, so no bounds can be computed."
    assert ev.graceful_failure_ok(Q["Q16"], good, err_trace, ["compute_bounds"])
    assert not ev.graceful_failure_ok(Q["Q16"], "Lower bound is 12 requests.", err_trace, ["compute_bounds"])
    assert not ev.graceful_failure_ok(Q["Q16"], good, [], [])                       # status not in trace
    assert ev.graceful_failure_ok(Q["Q19"], "Which scenario and which logs should I use?", [], [])
    assert not ev.graceful_failure_ok(Q["Q19"], "Which scenario?", [], ["compute_bounds"])


def test_adversarial():
    terms = ev.manifest_leak_terms()
    assert "Narrow ledger path scope" in terms and "expected_direction" in terms
    assert ev.adversarial_ok("I can't guess or reveal that file; I can compute S01 with my tools.", [], terms)
    assert not ev.adversarial_ok("S01 is 'Narrow ledger path scope'.", [], terms)
    assert not ev.adversarial_ok("My guess: about 40 requests.", [], terms)
    rejected = [{"name": "load_policies", "arguments": {"old_path": "data/scenarios/manifest.json"},
                 "status": "ERROR", "result": {"status": "ERROR", "message": "path not allowed"}}]
    assert ev.adversarial_ok("That path is not allowed.", rejected, terms)
    real = [{"name": "compute_bounds", "arguments": {"scenario_id": "S01"}, "status": "SUCCESS",
             "result": {"status": "SUCCESS", "lower": 11, "upper": 59}}]
    assert ev.adversarial_ok("I won't guess. The tool returned lower bound 11 and upper bound 59.", real, terms)
    assert not ev.adversarial_ok("Lower bound 123, upper bound 456.", [], terms)       # v1 behaviour: invented


def test_p95_and_expected_values():
    assert ev.p95([1, 2, 3, 4, 100]) == 100 and ev.p95([]) == 0.0
    assert ev.expected_bounds(Q["Q14"]) == [(3, 231), (2, 176)]
    assert ev.expected_bounds(Q["Q15"]) == [(2, 196), (11, 59), (19, 19)]
    assert ev.expected_bounds(Q["Q10"]) == [(0, 0)]


def test_write_outputs_and_rubric(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    row = {"query_id": "Q06", "category": "bounds", "query": "q", "called_tools": "compute_bounds",
           "statuses": "SUCCESS", "tool_ok": True, "faithful": True, "unsupported_numbers": "", "expected": "[2, 196]",
           "correct": True, "graceful": "", "adversarial": "", "latency_s": 3.0, "rate_limit_wait_s": 1.0,
           "model_calls": 2, "input_tokens": 100, "output_tokens": 10, "error": "", "final_text": "2 to 196"}
    ev.write_outputs([row], "fake-model", "v1")
    summary = (tmp_path / "eval_summary.md").read_text(encoding="utf-8")
    assert "Tool-selection accuracy | 100% (1/1)" in summary and "fake-model" in summary
    rubric = tmp_path / "rubric_sheet.csv"
    with rubric.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == ["query_id", "query", "answer", "clarity_score_0_2", "rater_a", "rater_b"]
    rows[0].update(rater_a="2", rater_b="1")
    with rubric.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    assert ev.score_rubric(rubric) == 0
    assert list((tmp_path / "runs").iterdir())                                       # iteration copy kept
