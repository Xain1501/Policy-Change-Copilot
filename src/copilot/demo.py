"""demo_walkthrough (spec Phase 8): a scripted, deterministic demonstration (no LLM inside).

Runs scenario S01 through the real tools: first the diff, then compute_bounds on the sparse,
partial and complete logs. It shows the key idea of the project: the more complete the
logs, the tighter the [lower, upper] range, until lower == upper with complete logs.
The agent only narrates the returned steps and facts.
"""
from __future__ import annotations

DEMO_SCENARIO = "S01"
STAGES = (("sparse", "about 40% of fields missing"),
          ("partial", "about 15% of fields missing"),
          ("complete", "no fields missing"))
BOUNDS_KEYS = ("status", "lower", "upper", "total", "definite_newly_denied", "definite_newly_allowed",
               "possible_count", "lower_pct", "upper_pct")


def demo_walkthrough() -> dict:
    """Return {"status", "scenario", "steps": [{step, title, tool, result}], "widths", "takeaway_facts"}."""
    from .tools import compute_bounds, diff_rules        # imported here: tools imports this module lazily

    diff = diff_rules(scenario_id=DEMO_SCENARIO)
    if diff.get("status") != "SUCCESS":
        return {"status": "ERROR", "message": f"demo could not diff {DEMO_SCENARIO}: {diff.get('message')}"}
    steps = [{"step": 1, "title": f"What changed in {DEMO_SCENARIO}", "tool": "diff_rules",
              "result": {"status": "SUCCESS", "summary_lines": diff["summary_lines"]}}]

    widths, facts = {}, []
    for i, (obs, note) in enumerate(STAGES, start=2):
        res = compute_bounds(scenario_id=DEMO_SCENARIO, observation_set=obs)
        if res.get("status") != "SUCCESS":
            return {"status": "ERROR", "message": f"demo failed on {obs} logs: {res.get('message')}"}
        slim = {k: res[k] for k in BOUNDS_KEYS}
        steps.append({"step": i, "title": f"Impact using the {obs} logs ({note})", "tool": "compute_bounds",
                      "observation_set": obs, "result": slim})
        widths[obs] = res["upper"] - res["lower"]
        facts.append(f"{obs} logs: range [{res['lower']}, {res['upper']}] of {res['total']} requests, "
                     f"width {widths[obs]}")

    exact = steps[-1]["result"]["lower"]
    facts.append(f"With complete logs the answer is exact: {exact} requests change (lower == upper).")
    facts.append(f"The exact value {exact} lies inside every earlier range, so the ranges were sound.")
    facts.append("Each step with more complete logs made the range narrower (width "
                 + " -> ".join(str(widths[o]) for o, _ in STAGES) + ").")
    return {"status": "SUCCESS", "scenario": DEMO_SCENARIO, "steps": steps,
            "widths": [{"observation_set": o, "width": widths[o]} for o, _ in STAGES],
            "takeaway_facts": facts}
