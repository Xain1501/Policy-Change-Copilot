"""explain_result with a grounding verifier (spec Phase 7).

1. Ask the LLM for a short explanation that may use ONLY the facts and numbers in INPUT_JSON.
2. Verify: every number in the text must also appear in the input JSON. If not, retry once.
3. If it still fails (or no LLM is available), return a deterministic template explanation
   built from the data (`fallback_used=True`). The template cannot invent numbers.
"""
from __future__ import annotations

import json
import re

NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")     # "1,000" -> "1000"

EXPLAIN_PROMPT = (
    "Write 3-6 plain-English sentences for a security engineer. Use ONLY the facts and numbers in "
    "INPUT_JSON. Explain what lower/upper bounds mean in one sentence. If status is not SUCCESS, explain "
    "why no numbers exist and what the user can do. Do not give recommendations beyond what the data shows. "
    "Do not use any number that is not written in INPUT_JSON (write small counts as words if you must). "
    "Reply with the explanation text only."
)


# ----------------------------------------------------------------------------- verifier
def numbers_in(text: str) -> set[float]:
    """All numbers written in `text` (thousands separators allowed), as floats."""
    return {float(n) for n in NUMBER_RE.findall(THOUSANDS_RE.sub("", text))}


ID_RE = re.compile(r"\b[SQH]\d+\b")          # scenario / query IDs such as S01, Q07, H04


def verify_numbers(text: str, *sources, ignore_ids: bool = False, small_int_max: int | None = None
                   ) -> tuple[bool, list[str]]:
    """True if every number in `text` appears somewhere in the JSON of `sources`.

    Returns (ok, unsupported_numbers). Words like "one"/"two" are not digits, so they pass.
    `ignore_ids` skips IDs like S01; `small_int_max` skips integers up to that value (list counters).
    """
    allowed = set()
    for src in sources:
        if src is not None:
            allowed |= numbers_in(json.dumps(src))
    if ignore_ids:
        text = ID_RE.sub(" ", text)
    bad = set()
    for n in NUMBER_RE.findall(THOUSANDS_RE.sub("", text)):
        v = float(n)
        if small_int_max is not None and v.is_integer() and v <= small_int_max:
            continue
        if v not in allowed:
            bad.add(n)
    bad_sorted = sorted(bad, key=float)
    return (not bad_sorted, bad_sorted)


# ----------------------------------------------------------------------------- template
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
        parts.append(f"No bounds can be given: the policy uses {fields}. These are valid Istio features, but they "
                     "are not supported by this analysis tool. The policy may be correct as it is - do not edit or "
                     "remove these fields just to get around the tool's limitation, because that would change what "
                     "the policy does.")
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


# ----------------------------------------------------------------------------- LLM + verifier
def _default_llm():
    """The LLM from .env, or None if it is not configured (then the template is used)."""
    from .llm import LLMClient, LLMError
    try:
        return LLMClient()
    except LLMError:
        return None


INTERNAL_FIELDS = ("backend", "short_circuit_identical_policies")      # always removed
DROP_IF_EMPTY = ("dry_run_policies", "warnings")                       # removed when empty
DROP_IF_FALSE = ("simulate_dry_run",)                                  # removed when False (the default)


def _is_empty(value) -> bool:
    if isinstance(value, dict):
        return all(_is_empty(v) for v in value.values())
    return value in (None, [], "", {})


def slim_for_explain(obj: dict | None) -> dict | None:
    """Copy of a tool result without internal bookkeeping fields (v4).

    The explain LLM previously turned these into misleading sentences, e.g. "the backend used is
    builtin" or "no dry run was performed" (from an empty dry_run_policies list).
    """
    if not isinstance(obj, dict):
        return obj
    out = {}
    for key, value in obj.items():
        if key in INTERNAL_FIELDS:
            continue
        if key in DROP_IF_EMPTY and _is_empty(value):
            continue
        if key in DROP_IF_FALSE and value is False:
            continue
        out[key] = value
    return out


def explain_result(result: dict, diff: dict | None = None, llm=None, max_attempts: int = 2) -> dict:
    """Verified plain-English explanation of a compute_bounds result.

    The LLM sees, and the verifier checks against, the SAME slimmed payload (`slim_for_explain`).
    The deterministic template fallback still uses the full result.
    Returns {"status", "text", "verified", "fallback_used", "attempts", "rejected_numbers", "_usage"}.
    `_usage` (LLM calls/tokens spent inside this tool) is internal: the agent adds it to its totals
    and strips it before the result reaches the model or the trace.
    """
    from .llm import LLMError
    usage = {"llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "retries": 0, "retry_wait_s": 0.0}
    llm = llm if llm is not None else _default_llm()
    slim_result, slim_diff = slim_for_explain(result), slim_for_explain(diff) if diff else None
    payload = {"result": slim_result, "diff": slim_diff} if slim_diff else {"result": slim_result}
    rejected: list[str] = []
    attempts = 0
    if llm is not None:
        user = f"{EXPLAIN_PROMPT}\n\nINPUT_JSON:\n{json.dumps(payload, indent=1)}"
        for attempts in range(1, max_attempts + 1):
            try:
                resp = llm.chat([{"role": "user", "content": user}])
            except LLMError:
                break
            usage["llm_calls"] += 1
            for k in ("input_tokens", "output_tokens", "retries", "retry_wait_s"):
                usage[k] += (resp.get("usage") or {}).get(k) or 0
            text = resp["text"].strip()
            ok, bad = verify_numbers(text, slim_result, slim_diff)
            if ok and text:
                return {"status": "SUCCESS", "text": text, "verified": True, "fallback_used": False,
                        "attempts": attempts, "rejected_numbers": rejected, "_usage": usage}
            rejected += bad
    return {"status": "SUCCESS", "text": template_explanation(result, diff), "verified": True,
            "fallback_used": True, "attempts": attempts, "rejected_numbers": rejected, "_usage": usage}
