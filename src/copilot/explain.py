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


def verify_numbers(text: str, *sources) -> tuple[bool, list[str]]:
    """True if every number in `text` appears somewhere in the JSON of `sources`.

    Returns (ok, unsupported_numbers). Words like "one"/"two" are not digits, so they pass.
    """
    allowed = set()
    for src in sources:
        if src is not None:
            allowed |= numbers_in(json.dumps(src))
    bad = sorted({n for n in NUMBER_RE.findall(THOUSANDS_RE.sub("", text)) if float(n) not in allowed},
                 key=float)
    return (not bad, bad)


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


# ----------------------------------------------------------------------------- LLM + verifier
def _default_llm():
    """The LLM from .env, or None if it is not configured (then the template is used)."""
    from .llm import LLMClient, LLMError
    try:
        return LLMClient()
    except LLMError:
        return None


def explain_result(result: dict, diff: dict | None = None, llm=None, max_attempts: int = 2) -> dict:
    """Verified plain-English explanation of a compute_bounds result.

    Returns {"status", "text", "verified", "fallback_used", "attempts", "rejected_numbers"}.
    """
    from .llm import LLMError
    llm = llm if llm is not None else _default_llm()
    payload = {"result": result, "diff": diff} if diff else {"result": result}
    rejected: list[str] = []
    attempts = 0
    if llm is not None:
        user = f"{EXPLAIN_PROMPT}\n\nINPUT_JSON:\n{json.dumps(payload, indent=1)}"
        for attempts in range(1, max_attempts + 1):
            try:
                text = llm.chat([{"role": "user", "content": user}])["text"].strip()
            except LLMError:
                break
            ok, bad = verify_numbers(text, result, diff)
            if ok and text:
                return {"status": "SUCCESS", "text": text, "verified": True, "fallback_used": False,
                        "attempts": attempts, "rejected_numbers": rejected}
            rejected += bad
    return {"status": "SUCCESS", "text": template_explanation(result, diff), "verified": True,
            "fallback_used": True, "attempts": attempts, "rejected_numbers": rejected}
