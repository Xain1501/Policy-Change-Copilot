"""Phase 8 tests: the scripted demo shows tightening and is deterministic."""
import json

from copilot.demo import demo_walkthrough
from copilot.tools import run_tool


def test_demo_tightens_to_exact():
    d = demo_walkthrough()
    assert d["status"] == "SUCCESS" and d["scenario"] == "S01"
    widths = [w["width"] for w in d["widths"]]
    assert [w["observation_set"] for w in d["widths"]] == ["sparse", "partial", "complete"]
    assert all(a >= b for a, b in zip(widths, widths[1:])), widths      # non-increasing
    assert widths[-1] == 0                                              # complete: lower == upper
    assert widths == [194, 48, 0]


def test_demo_steps_and_soundness():
    d = demo_walkthrough()
    assert [s["tool"] for s in d["steps"]] == ["diff_rules", "compute_bounds", "compute_bounds", "compute_bounds"]
    assert [s["step"] for s in d["steps"]] == [1, 2, 3, 4]
    exact = d["steps"][-1]["result"]["lower"]
    for s in d["steps"][1:]:
        assert s["result"]["lower"] <= exact <= s["result"]["upper"]
    assert "194 -> 48 -> 0" in " ".join(d["takeaway_facts"])


def test_demo_via_tool_registry_is_json_and_deterministic():
    a, b = run_tool("demo_walkthrough", {}), run_tool("demo_walkthrough", {})
    assert a == b and len(json.dumps(a)) < 6000          # fits in one tool message, no truncation
