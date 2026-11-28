"""Bounds engine (spec 5.4-5.5): how many recorded requests could flip ALLOW <-> DENY.

lower = requests whose decision DEFINITELY changes (both decisions known and different)
upper = lower + requests whose decision MIGHT change (at least one decision UNKNOWN)
"""
from __future__ import annotations

import json
from pathlib import Path

from .evaluator import decide
from .policy import UNSUPPORTED_NOTE, load_policy_file, semantic_key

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

    records, examples, invalid, seen = [], [], 0, 0
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        seen += 1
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
                "total_records": seen, "examples": examples,
                "message": (f"{invalid} of {seen} records in {p.name} are invalid "
                            f"(showing {len(examples)} example(s)); no bounds computed")}
    return {"status": "SUCCESS", "records": records, "total": len(records)}


def _pct(n: int, total: int) -> float:
    return round(100.0 * n / total, 1) if total else 0.0


NEWLY_DENIED, NEWLY_ALLOWED, POSSIBLE, UNCHANGED = "newly_denied", "newly_allowed", "possible", "unchanged"


def classify_requests(old_policies: list[dict], new_policies: list[dict],
                      observations: list[dict]) -> list[str]:
    """Classify every request as newly_denied / newly_allowed / possible / unchanged.

    `compute_bounds` counts these labels, so per-request tests check the same code path.
    """
    if semantic_key(old_policies) == semantic_key(new_policies):
        # Identical policy sets give identical decisions for every request, even when
        # fields are missing. Evaluating old/new independently would wrongly treat the
        # same unknown twice and inflate the upper bound (e.g. S12 on partial -> 146).
        return [UNCHANGED] * len(observations)
    labels = []
    for req in observations:
        d_old, d_new = decide(old_policies, req), decide(new_policies, req)
        if "UNKNOWN" in (d_old, d_new):
            labels.append(POSSIBLE)                # (UNKNOWN, UNKNOWN) counts as possible
        elif d_old != d_new:
            labels.append(NEWLY_DENIED if d_old == "ALLOW" else NEWLY_ALLOWED)
        else:
            labels.append(UNCHANGED)
    return labels


def compute_bounds(old_policies: list[dict], new_policies: list[dict], observations: list[dict]) -> dict:
    """Compute [lower, upper] for already-validated policies and observation records."""
    total = len(observations)
    labels = classify_requests(old_policies, new_policies, observations)
    newly_denied, newly_allowed = labels.count(NEWLY_DENIED), labels.count(NEWLY_ALLOWED)
    possible, unchanged = labels.count(POSSIBLE), labels.count(UNCHANGED)
    lower = newly_denied + newly_allowed
    upper = lower + possible
    return {
        "status": "SUCCESS", "lower": lower, "upper": upper, "total": total,
        "definite_newly_denied": newly_denied, "definite_newly_allowed": newly_allowed,
        "possible_count": possible, "unchanged_known": unchanged,
        "lower_pct": _pct(lower, total), "upper_pct": _pct(upper, total),
        "short_circuit_identical_policies": semantic_key(old_policies) == semantic_key(new_policies),
    }


def analyze(old_path, new_path, obs_path, simulate_dry_run: bool = False, backend=None) -> dict:
    """File-level wrapper: load both policy files and the observations, then compute bounds.

    Dry-run policies are left out unless `simulate_dry_run=True`. `backend` is any object
    with `.compute(old, new, observations)` (see backend.py); default is the built-in engine.
    Status precedence: ERROR (either policy file) > UNSUPPORTED > INCONSISTENT/ERROR
    (observations) > SUCCESS. Never raises.
    """
    old = load_policy_file(old_path, simulate_dry_run=simulate_dry_run)
    new = load_policy_file(new_path, simulate_dry_run=simulate_dry_run)
    warnings = [f"old: {w}" for w in old["warnings"]] + [f"new: {w}" for w in new["warnings"]]

    errors = [f"{side}: {r['message']}" for side, r in (("old", old), ("new", new)) if r["status"] == "ERROR"]
    if errors:
        return {"status": "ERROR", "message": "; ".join(errors), "warnings": warnings}
    reasons = [f"{side}: {x}" for side, r in (("old", old), ("new", new))
               if r["status"] == "UNSUPPORTED" for x in r["reasons"]]
    if reasons:
        fields = sorted({f for r in (old, new) for f in r.get("unsupported_fields", [])})
        return {"status": "UNSUPPORTED", "message": UNSUPPORTED_NOTE, "reasons": reasons,
                "unsupported_fields": fields, "warnings": warnings}

    obs = validate_observations(obs_path)
    if obs["status"] != "SUCCESS":
        return {**obs, "warnings": warnings}

    if backend is None:
        result = compute_bounds(old["policies"], new["policies"], obs["records"])
    else:
        result = dict(backend.compute(old["policies"], new["policies"], obs["records"]))
    result["warnings"] = warnings
    result["dry_run_policies"] = {"old": old["dry_run_policies"], "new": new["dry_run_policies"]}
    result["simulate_dry_run"] = simulate_dry_run
    return result
