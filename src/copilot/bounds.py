"""Bounds engine (spec 5.4-5.5): how many recorded requests could flip ALLOW <-> DENY.

lower = requests whose decision DEFINITELY changes (both decisions known and different)
upper = lower + requests whose decision MIGHT change (at least one decision UNKNOWN)
"""
from __future__ import annotations

import json
from pathlib import Path

from .evaluator import decide
from .policy import load_policy_file, semantic_key

REQUIRED_KEYS = ("id", "method", "path", "source_principal", "source_namespace")
NULLABLE_STR_KEYS = REQUIRED_KEYS[1:]
MAX_EXAMPLES = 5


def _record_problem(rec) -> str | None:
    """Return a description of what is wrong with one record, or None if it is valid."""
    if not isinstance(rec, dict):
        return "record is not a JSON object"
    missing = [k for k in REQUIRED_KEYS if k not in rec]
    if missing:
        return f"missing key(s): {', '.join(missing)}"
    for k in NULLABLE_STR_KEYS:
        if rec[k] is not None and not isinstance(rec[k], str):
            return f"'{k}' must be a string or null, got {type(rec[k]).__name__}"
    return None


def validate_observations(path) -> dict:
    """Load and validate a JSON Lines observation file.

    SUCCESS -> {"status", "records", "total"}; INCONSISTENT -> {"status", "invalid_count",
    "valid_count", "examples": [{"line", "problem"}]}; ERROR -> {"status", "message"}.
    """
    p = Path(path)
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {"status": "ERROR", "message": f"observation file not found: {p.name}"}
    except (OSError, UnicodeDecodeError) as exc:
        return {"status": "ERROR", "message": f"cannot read {p.name}: {exc.__class__.__name__}"}

    records, examples, invalid = [], [], 0
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            problem = _record_problem(rec)
        except json.JSONDecodeError as exc:
            problem = f"invalid JSON ({exc.msg})"
        if problem:
            invalid += 1
            if len(examples) < MAX_EXAMPLES:
                examples.append({"line": lineno, "problem": problem})
        else:
            records.append(rec)

    if invalid:
        return {"status": "INCONSISTENT", "invalid_count": invalid, "valid_count": len(records),
                "examples": examples,
                "message": f"{invalid} invalid record(s) in {p.name}; no bounds computed"}
    return {"status": "SUCCESS", "records": records, "total": len(records)}


def _pct(n: int, total: int) -> float:
    return round(100.0 * n / total, 1) if total else 0.0


def compute_bounds(old_policies: list[dict], new_policies: list[dict], observations: list[dict]) -> dict:
    """Compute [lower, upper] for already-validated policies and observation records."""
    total = len(observations)
    if semantic_key(old_policies) == semantic_key(new_policies):
        # Identical policy sets give identical decisions for every request, even when
        # fields are missing. Evaluating old/new independently would wrongly treat the
        # same unknown twice and inflate the upper bound (e.g. S12 on partial -> 146).
        lower = possible = newly_denied = newly_allowed = 0
        unchanged = total
        short_circuit = True
    else:
        lower = possible = newly_denied = newly_allowed = unchanged = 0
        short_circuit = False
        for req in observations:
            d_old, d_new = decide(old_policies, req), decide(new_policies, req)
            if "UNKNOWN" in (d_old, d_new):
                possible += 1                      # (UNKNOWN, UNKNOWN) counts as possible
            elif d_old != d_new:
                lower += 1
                if d_old == "ALLOW":
                    newly_denied += 1
                else:
                    newly_allowed += 1
            else:
                unchanged += 1
    upper = lower + possible
    return {
        "status": "SUCCESS", "lower": lower, "upper": upper, "total": total,
        "definite_newly_denied": newly_denied, "definite_newly_allowed": newly_allowed,
        "possible_count": possible, "unchanged_known": unchanged,
        "lower_pct": _pct(lower, total), "upper_pct": _pct(upper, total),
        "short_circuit_identical_policies": short_circuit,
    }


def analyze(old_path, new_path, obs_path) -> dict:
    """File-level wrapper: load both policy files and the observations, then compute bounds.

    Status precedence: ERROR (either policy file) > UNSUPPORTED > INCONSISTENT/ERROR
    (observations) > SUCCESS. Never raises.
    """
    old, new = load_policy_file(old_path), load_policy_file(new_path)
    warnings = [f"old: {w}" for w in old["warnings"]] + [f"new: {w}" for w in new["warnings"]]

    errors = [f"{side}: {r['message']}" for side, r in (("old", old), ("new", new)) if r["status"] == "ERROR"]
    if errors:
        return {"status": "ERROR", "message": "; ".join(errors), "warnings": warnings}
    reasons = [f"{side}: {x}" for side, r in (("old", old), ("new", new))
               if r["status"] == "UNSUPPORTED" for x in r["reasons"]]
    if reasons:
        return {"status": "UNSUPPORTED", "reasons": reasons, "warnings": warnings}

    obs = validate_observations(obs_path)
    if obs["status"] != "SUCCESS":
        return {**obs, "warnings": warnings}

    result = compute_bounds(old["policies"], new["policies"], obs["records"])
    result["warnings"] = warnings
    return result
