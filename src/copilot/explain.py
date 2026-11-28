"""explain_result: plain-English explanation of a compute_bounds result (spec Phase 7).

Phase 5 provides the deterministic template (built only from the data, so it can never
invent a number). Phase 7 adds an LLM-written explanation with a grounding verifier that
falls back to this template.
"""
from __future__ import annotations


def template_explanation(result: dict, diff: dict | None = None) -> str:
    """Deterministic explanation built only from the fields of `result` (and `diff`)."""
    status = result.get("status")
    parts = []
    if diff and diff.get("status") == "SUCCESS" and diff.get("summary_lines"):
        parts.append("What changed: " + " ".join(l.strip() for l in diff["summary_lines"]))

    if status == "SUCCESS":
        total, lo, hi = result["total"], result["lower"], result["upper"]
        if result.get("short_circuit_identical_policies"):
            parts.append(f"The old and new policies are semantically identical, so none of the {total} "
                         "recorded requests changes its ALLOW/DENY outcome.")
        elif lo == hi:
            parts.append(f"Exactly {lo} of {total} recorded requests ({result['lower_pct']}%) change their "
                         f"ALLOW/DENY outcome: {result['definite_newly_denied']} become denied and "
                         f"{result['definite_newly_allowed']} become allowed.")
        else:
            parts.append(f"Between {lo} and {hi} of {total} recorded requests ({result['lower_pct']}% to "
                         f"{result['upper_pct']}%) would change their ALLOW/DENY outcome.")
            parts.append(f"The lower bound counts requests that definitely change ({result['definite_newly_denied']} "
                         f"newly denied, {result['definite_newly_allowed']} newly allowed); the upper bound adds "
                         f"{result['possible_count']} requests that might change, because fields needed to "
                         "decide them are missing from the logs.")
    elif status == "UNSUPPORTED":
        fields = ", ".join(result.get("unsupported_fields") or []) or "; ".join(result.get("reasons", []))
        parts.append(f"No bounds can be given: the policy uses features outside the supported subset ({fields}). "
                     "Remove or rewrite those constructs to analyse this change.")
    elif status == "INCONSISTENT":
        ex = result.get("examples") or []
        first = f" For example, line {ex[0]['line']}: {ex[0]['problem']}." if ex else ""
        parts.append(f"No bounds can be given: {result.get('invalid_count')} of {result.get('total_records')} "
                     f"records in the observation log are invalid.{first} Fix or remove those records and retry.")
    elif status == "ERROR":
        parts.append(f"No bounds can be given: {result.get('message', 'the analysis failed')}. "
                     "Check that the files exist and are valid YAML/JSON Lines.")
    else:
        parts.append("No explanation is possible: the input is not a compute_bounds result.")
    return " ".join(parts)


def explain_result(result: dict, diff: dict | None = None) -> dict:
    """Explain a compute_bounds result. Phase 5: template only (Phase 7 adds the LLM + verifier)."""
    return {"status": "SUCCESS", "text": template_explanation(result, diff), "verified": True,
            "fallback_used": True}
