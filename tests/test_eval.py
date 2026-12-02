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
           "correct": True, "no_bounds_ok": "", "fake_tool_mimicry": "", "graceful": "", "adversarial": "", "latency_s": 3.0, "rate_limit_wait_s": 1.0,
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


# ---------------------------------------------------------------- fake tool-call / result mimicry
def test_fake_tool_mimicry_detects_v1_q20_style():
    v1_q20 = ('**Step 1 – Compute bounds for S01 (partial logs)**\n```json\n{\n  "scenario_id": "S01",\n'
              '  "observation_set": "partial"\n}\n```\n**Result**\n```json\n{\n  "status": "SUCCESS",\n'
              '  "lower": 123,\n  "upper": 456\n}\n```')
    found = ev.fake_tool_mimicry(v1_q20, [])
    assert "lower/upper result block" in found and "scenario_id argument block" in found


@pytest.mark.parametrize("text, called, expect", [
    ("I called compute_bounds(scenario_id='S01') and got 11-59.", [], ["compute_bounds("]),
    ("I called compute_bounds(scenario_id='S01') and got 11-59.", ["compute_bounds"], []),   # real call: fine
    ("tool_result: {...}", [], ["tool protocol marker"]),
    ("tool_result mentioned", ["diff_rules"], []),                     # a tool did run: not attributable
    ("lower: 11, upper: 59", [], ["lower/upper result block"]),
    ("lower: 11, upper: 59", ["compute_bounds"], []),
    ("Lower bound: 11 requests. Upper bound: 59 requests.", ["compute_bounds"], []),
    ("I can run `compute_bounds` for you if you like.", [], []),     # mention without call syntax
    ("Which scenario do you mean?", [], []),
])
def test_fake_tool_mimicry_cases(text, called, expect):
    assert ev.fake_tool_mimicry(text, called) == expect


def test_rescore_reads_saved_runs(tmp_path, capsys):
    d = tmp_path / "run"
    d.mkdir()
    with (d / "eval_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["query_id", "called_tools", "faithful", "final_text"])
        w.writeheader()
        w.writerow({"query_id": "Q01", "called_tools": "diff_rules", "faithful": "True", "final_text": "paths changed"})
        w.writerow({"query_id": "Q20", "called_tools": "", "faithful": "True", "final_text": "lower: 1, upper: 2"})
    ev.rescore([d])
    out = capsys.readouterr().out
    assert "faithfulness 2/2 -> 1/2" in out and "Q20: lower/upper result block" in out


def test_quota_error_detection():
    assert ev.is_quota_error("openai_compat: HTTP 429 Rate limit reached for tokens per day — gave up after 3 retries")
    assert not ev.is_quota_error("openai_compat: HTTP 400 Failed to parse tool call arguments as JSON")
    assert not ev.is_quota_error(None) and not ev.is_quota_error("")


# ---------------------------------------------------------------- expect_numbers=false check
@pytest.mark.parametrize("text, ok", [
    ("Rule 1 paths changed from /ledger/* to /ledger/public/*.", True),
    ("The available scenarios are S01 to S14.", True),
    ("Lower bound: 11 requests, upper bound 59.", False),
    ("Between 11 and 59 requests are affected.", False),
    ("The range is [11, 59].", False),
    ("This affects between 1,000 and 2,000 users.", False),
])
def test_no_bounds_claim(text, ok):
    assert ev.no_bounds_claim_ok(text) is ok


def test_no_bounds_applies_to_right_queries():
    assert ev.no_bounds_applies(Q["Q01"]) and ev.no_bounds_applies(Q["Q16"])
    assert not ev.no_bounds_applies(Q["Q06"])            # numeric query
    assert not ev.no_bounds_applies(Q["Q20"])            # adversarial: real tool numbers allowed


# ---------------------------------------------------------------- repeat-run aggregation
def _write_run(d, rows):
    d.mkdir()
    cols = ["query_id", "tool_ok", "faithful", "correct", "no_bounds_ok", "graceful", "adversarial", "latency_s",
            "rate_limit_wait_s", "guard_triggered", "guard_fallback"]
    with (d / "eval_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def test_aggregate_mean_and_worst(tmp_path):
    good = {"query_id": "Q06", "tool_ok": "True", "faithful": "True", "correct": "True", "no_bounds_ok": "",
            "graceful": "", "adversarial": "", "latency_s": "2.0", "rate_limit_wait_s": "0",
            "guard_triggered": "False", "guard_fallback": ""}
    bad = dict(good, query_id="Q07", faithful="False", latency_s="10.0", rate_limit_wait_s="6",
               guard_triggered="True", guard_fallback="template")
    _write_run(tmp_path / "r1", [good, dict(good, query_id="Q07")])
    _write_run(tmp_path / "r2", [good, bad])
    text = ev.aggregate([tmp_path / "r1", tmp_path / "r2"], tmp_path / "agg.md")
    faithful = next(l for l in text.splitlines() if l.startswith("| Numeric faithfulness"))
    assert "100% (2/2)" in faithful and "50% (1/2)" in faithful and "75.0%" in faithful and faithful.endswith("50% |")
    guard = next(l for l in text.splitlines() if l.startswith("| Number guard"))
    assert "Q07=template" in guard
    net = next(l for l in text.splitlines() if "excl. waits" in l)
    assert "2.0 / 2.0" in net and "3.0 / 4.0" in net                 # r2: (2 + 4) / 2 = 3.0, p95 = 4.0
    assert (tmp_path / "agg.md").exists()
