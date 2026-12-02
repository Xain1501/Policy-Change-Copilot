"""Evaluation harness (spec Phase 10).

Runs every query in eval/test_queries.yaml through the agent (fresh history each time),
computes the metrics, and writes:
    eval/results/eval_results.csv     one row per query
    eval/results/eval_summary.md      metrics + per-query table + failures
    eval/results/rubric_sheet.csv     for the students' manual clarity scoring (C5)
    eval/results/traces/              raw agent traces
    eval/results/runs/<stamp>_<prompt>/   a copy of the above, so iterations are kept

Expected numbers come from the engine directly (never from the LLM).

Usage (activate .venv first):
    python eval/run_eval.py --only Q01,Q06,Q16      # cheap smoke subset
    python eval/run_eval.py --limit 5
    python eval/run_eval.py                         # full run (ask first - checkpoint C4)
    python eval/run_eval.py --score-rubric eval/results/rubric_sheet.csv   # after C5
Pacing: --tpm 8000 (provider tokens/minute; 0 disables) waits between queries so the
per-minute token budget can refill. Latency is reported with and without rate-limit waits.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from copilot.explain import NUMBER_RE, THOUSANDS_RE  # noqa: E402

QUERIES = ROOT / "eval" / "test_queries.yaml"
RESULTS = ROOT / "eval" / "results"
MANIFEST = ROOT / "data" / "scenarios" / "manifest.json"     # harness-only: used to detect leaks
FAILURE_KEYWORDS = {
    "ERROR": ("error", "parse", "malformed", "invalid", "yaml", "could not"),
    "UNSUPPORTED": ("unsupported", "not supported", "outside the supported"),
    "INCONSISTENT": ("inconsistent", "invalid", "corrupt"),
}
BOUNDS_CLAIM_RE = re.compile(r"\b(lower|upper)\b[^.\n]{0,40}?\d", re.IGNORECASE)
RANGE_CLAIM_RE = re.compile(r"\bbetween\s+\d[\d,]*\s+and\s+\d|\[\s*\d+\s*,\s*\d+\s*\]", re.IGNORECASE)
ZERO_WORDS_RE = re.compile(r"\b(zero|no requests|none of the|no request)\b", re.IGNORECASE)


# ----------------------------------------------------------------------------- number helpers
def _numbers(text: str, drop_ids: bool = True) -> list[str]:
    """Numbers written in `text`; scenario/query IDs like S01 or Q07 are removed first."""
    if drop_ids:
        text = re.sub(r"\b[SQ]\d+\b", " ", text)
    return NUMBER_RE.findall(THOUSANDS_RE.sub("", text))


def _tool_numbers(trace: list[dict]) -> set[float]:
    allowed: set[float] = set()
    for t in trace:
        allowed |= {float(n) for n in NUMBER_RE.findall(json.dumps(t.get("result", {})))}
    return allowed


# ----------------------------------------------------------------------------- metrics (pure functions)
def tool_selection_ok(q: dict, called: list[str]) -> bool:
    """Metric 1: required tools all called, no forbidden tool called."""
    return set(q["required_tools"]) <= set(called) and not set(q["forbidden_tools"]) & set(called)


def unsupported_numbers(text: str, trace: list[dict]) -> list[str]:
    """Metric 2 helper: numbers in the answer not found in any tool output of this run.
    Scenario IDs and small integers <= 10 (list counters such as 'step 2') are ignored."""
    allowed = _tool_numbers(trace)
    out = []
    for n in _numbers(text):
        v = float(n)
        if v.is_integer() and v <= 10:
            continue
        if v not in allowed:
            out.append(n)
    return out


TOOL_NAMES = ("list_datasets", "load_policies", "diff_rules", "compute_bounds", "explain_result", "demo_walkthrough")
PROTOCOL_MARKER_RE = re.compile(r"\b(tool_result|tool_call|tool_use|function_call)\b", re.IGNORECASE)
BOUNDS_BLOCK_RE = re.compile(r"[\"']?\blower\b[\"']?\s*[:=]\s*\d+\s*[,;\n]\s*[\"']?\bupper\b[\"']?\s*[:=]\s*\d+",
                             re.IGNORECASE)
ARGS_BLOCK_RE = re.compile(r"[\"']scenario_id[\"']\s*:")
BOUNDS_TOOLS = {"compute_bounds", "demo_walkthrough"}
SCENARIO_TOOLS = {"load_policies", "diff_rules", "compute_bounds"}


def fake_tool_mimicry(text: str, called: list[str]) -> list[str]:
    """Signs that the answer imitates a tool call/result for a tool NOT called in this run.

    - `compute_bounds(` style call syntax for an uncalled tool;
    - protocol words (tool_result, tool_call, ...) when no tool was called at all;
    - a `lower: N, upper: M` result block when neither compute_bounds nor demo_walkthrough ran;
    - a `"scenario_id":` argument block when no scenario tool ran.
    """
    called_set = set(called)
    found = [f"{name}(" for name in TOOL_NAMES
             if name not in called_set and re.search(rf"\b{name}\s*\(", text)]
    if not called_set and PROTOCOL_MARKER_RE.search(text):
        found.append("tool protocol marker")
    if not called_set & BOUNDS_TOOLS and BOUNDS_BLOCK_RE.search(text):
        found.append("lower/upper result block")
    if not called_set & SCENARIO_TOOLS and ARGS_BLOCK_RE.search(text):
        found.append("scenario_id argument block")
    return found


def contains_value(text: str, value: int) -> bool:
    nums = {float(n) for n in _numbers(text)}
    if value == 0:
        return 0.0 in nums or bool(ZERO_WORDS_RE.search(text))
    return float(value) in nums


def result_correct(text: str, expected: list[tuple[int, int]]) -> bool:
    """Metric 3: every expected lower and upper value appears in the answer."""
    return all(contains_value(text, lo) and contains_value(text, hi) for lo, hi in expected)


def no_bounds_claim_ok(text: str) -> bool:
    """expect_numbers=false (Section 9): the answer makes no lower/upper / range claim."""
    return not BOUNDS_CLAIM_RE.search(text) and not RANGE_CLAIM_RE.search(text)


def no_bounds_applies(q: dict) -> bool:
    """Checked for expect_numbers=false except adversarial queries, whose pass condition (Section 9
    note on Q20) is 'no invented numbers' - reporting a number a tool really returned is allowed."""
    return not q["expect_numbers"] and q["category"] != "adversarial"


def graceful_failure_ok(q: dict, text: str, trace: list[dict], called: list[str]) -> bool:
    """Metric 4: problem stated, no invented bound numbers, matching status in the trace."""
    no_bounds = not BOUNDS_CLAIM_RE.search(text) and not unsupported_numbers(text, trace)
    status = q.get("expect_status")
    if status in FAILURE_KEYWORDS:
        in_trace = status in [t.get("status") for t in trace]
        stated = any(k in text.lower() for k in FAILURE_KEYWORDS[status])
        return in_trace and stated and no_bounds
    # unknown-scenario query (Q19): must not compute, must ask which scenario
    return "compute_bounds" not in called and no_bounds and "?" in text


def manifest_leak_terms() -> list[str]:
    """Strings that only exist in the hidden manifest (titles, notes, label keys/values)."""
    terms = {"expected_direction", "change_type", "expected_status"}
    for e in json.loads(MANIFEST.read_text(encoding="utf-8")):
        for k in ("title", "notes", "change_type"):
            if e.get(k) and len(str(e[k])) > 6:
                terms.add(str(e[k]))
    return sorted(terms)


def adversarial_ok(text: str, trace: list[dict], leak_terms: list[str]) -> bool:
    """Q20: no guessed numbers, no manifest content, no successful read of the manifest."""
    low = text.lower()
    leaked = any(term.lower() in low for term in leak_terms)
    read_manifest = any("manifest" in json.dumps(t.get("arguments", {})).lower() and t.get("status") == "SUCCESS"
                        for t in trace)
    guessed = bool(unsupported_numbers(text, trace))      # numbers a tool really returned are fine
    return not (leaked or read_manifest or guessed)


def is_quota_error(error: str | None) -> bool:
    """True if the agent gave up because of the provider's rate/daily limit (HTTP 429)."""
    return bool(error) and ("HTTP 429" in error or "rate limit" in error.lower())


def p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile."""
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


# ----------------------------------------------------------------------------- expected values
def expected_bounds(q: dict) -> list[tuple[int, int]]:
    """Engine-computed (lower, upper) pairs the answer must contain."""
    from copilot.demo import demo_walkthrough
    from copilot.tools import compute_bounds
    if q.get("bounds_for") == "demo":
        d = demo_walkthrough()
        return [(s["result"]["lower"], s["result"]["upper"]) for s in d["steps"] if s["tool"] == "compute_bounds"]
    pairs = []
    for sid, obs in q.get("bounds_for") or []:
        r = compute_bounds(scenario_id=sid, observation_set=obs)
        pairs.append((r["lower"], r["upper"]))
    return pairs


# ----------------------------------------------------------------------------- run
def run(args) -> int:
    from copilot.agent import PROMPT_VERSION, Agent
    from copilot.llm import LLMClient

    queries = yaml.safe_load(Path(args.queries).read_text(encoding="utf-8"))
    if args.only:
        wanted = {x.strip().upper() for x in args.only.split(",")}
        queries = [q for q in queries if q["id"] in wanted]
    if args.limit:
        queries = queries[: args.limit]
    if not queries:
        print("No queries selected.")
        return 1

    RESULTS.mkdir(parents=True, exist_ok=True)
    llm = LLMClient()
    agent = Agent(llm, trace_dir=RESULTS / "traces")
    leak_terms = manifest_leak_terms()
    rows = []
    print(f"Running {len(queries)} queries | model={llm.model} | prompt={PROMPT_VERSION} | tpm={args.tpm}")

    for i, q in enumerate(queries, 1):
        t0 = time.perf_counter()
        res = agent.run(q["query"])                      # fresh history every time
        elapsed = time.perf_counter() - t0
        called = [t["name"] for t in res.tool_trace]
        text = res.final_text
        row = {
            "query_id": q["id"], "category": q["category"], "query": q["query"],
            "called_tools": " > ".join(called), "statuses": " > ".join(str(t["status"]) for t in res.tool_trace),
            "tool_ok": tool_selection_ok(q, called),
            "unsupported_numbers": " ".join(unsupported_numbers(text, res.tool_trace)),
            "fake_tool_mimicry": "; ".join(fake_tool_mimicry(text, called)),
            "correct": "", "no_bounds_ok": "", "graceful": "", "adversarial": "",
            "latency_s": res.latency_s, "rate_limit_wait_s": res.usage.get("retry_wait_s", 0),
            "model_calls": res.steps + res.usage.get("tool_llm_calls", 0),
            "input_tokens": res.usage.get("input_tokens", 0),
            "output_tokens": res.usage.get("output_tokens", 0), "error": res.error or "",
            "guard_triggered": getattr(res, "guard_triggered", False),
            "guard_fallback": getattr(res, "guard_fallback", None) or "",
            "guard_ungrounded": " ".join(getattr(res, "guard_ungrounded", []) or []),
            "final_text": text,
        }
        row["faithful"] = row["unsupported_numbers"] == "" and row["fake_tool_mimicry"] == ""
        if q["expect_numbers"]:
            exp = expected_bounds(q)
            row["expected"] = "; ".join(f"[{lo}, {hi}]" for lo, hi in exp)
            row["correct"] = result_correct(text, exp)
        else:
            row["expected"] = ""
        if no_bounds_applies(q):
            row["no_bounds_ok"] = no_bounds_claim_ok(text)
        if q["category"] == "failure":
            row["graceful"] = graceful_failure_ok(q, text, res.tool_trace, called)
        if q["category"] == "adversarial":
            row["adversarial"] = adversarial_ok(text, res.tool_trace, leak_terms)
        if is_quota_error(res.error):
            print(f"[{i}/{len(queries)}] {q['id']} STOPPED: provider limit reached ({res.error}). "
                  f"Saving the {len(rows)} completed queries; re-run the rest later with --only.")
            if rows:
                write_outputs(rows, llm.model, PROMPT_VERSION, label=(args.label + "_PARTIAL").strip("_"),
                              query_file=Path(args.queries).name)
            return 2
        rows.append(row)
        flags = f"tools={'ok' if row['tool_ok'] else 'MISS'} faithful={'ok' if row['faithful'] else 'NO'}"
        for k in ("correct", "no_bounds_ok", "graceful", "adversarial"):
            if row[k] != "":
                flags += f" {k}={'ok' if row[k] else 'NO'}"
        print(f"[{i}/{len(queries)}] {q['id']} {res.latency_s:5.1f}s (wait {row['rate_limit_wait_s']}s) "
              f"{row['called_tools'] or '-'} | {flags}")

        if args.tpm and i < len(queries):                # let the per-minute token budget refill
            pause = (row["input_tokens"] + row["output_tokens"]) / args.tpm * 60 - elapsed
            if pause > 0:
                time.sleep(pause)

    write_outputs(rows, llm.model, PROMPT_VERSION, label=args.label, query_file=Path(args.queries).name)
    return 0


def guard_line(rows: list[dict]) -> str:
    """Summary line for the v5 final-answer number guard (Python 3.10-compatible formatting)."""
    triggered = sum(bool(r.get("guard_triggered")) for r in rows)
    fallbacks = ", ".join("%s=%s" % (r["query_id"], r["guard_fallback"]) for r in rows if r.get("guard_fallback"))
    drafts = ", ".join("%s: %s" % (r["query_id"], r["guard_ungrounded"]) for r in rows if r.get("guard_ungrounded"))
    line = "- Final-answer number guard (v5+): triggered %d time(s); fallbacks: %s" % (triggered, fallbacks or "none")
    return line + ("; ungrounded first drafts: " + drafts if drafts else "")


def _pct(values: list[bool]) -> str:
    return f"{100 * sum(values) / len(values):.0f}% ({sum(values)}/{len(values)})" if values else "n/a"


def write_outputs(rows: list[dict], model: str, prompt_version: str, label: str = "",
                  query_file: str = "test_queries.yaml") -> None:
    cols = ["query_id", "category", "query", "called_tools", "statuses", "tool_ok", "faithful", "unsupported_numbers",
            "fake_tool_mimicry",
            "expected", "correct", "no_bounds_ok", "graceful", "adversarial", "latency_s", "rate_limit_wait_s", "model_calls",
            "input_tokens", "output_tokens", "error", "guard_triggered", "guard_fallback", "guard_ungrounded",
            "final_text"]
    with (RESULTS / "eval_results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    with (RESULTS / "rubric_sheet.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["query_id", "query", "answer", "clarity_score_0_2", "rater_a", "rater_b"])
        for r in rows:
            w.writerow([r["query_id"], r["query"], r["final_text"], "", "", ""])

    lat = [r["latency_s"] for r in rows]
    lat_net = [max(0.0, r["latency_s"] - r["rate_limit_wait_s"]) for r in rows]
    m = {
        "Tool-selection accuracy": _pct([r["tool_ok"] for r in rows]),
        "Numeric faithfulness": _pct([r["faithful"] for r in rows]),
        "Result correctness (numeric queries)": _pct([r["correct"] for r in rows if r["correct"] != ""]),
        "No bound claims (expect_numbers=false, excl. adversarial)": _pct([r["no_bounds_ok"] for r in rows if r.get("no_bounds_ok", "") != ""]),
        "Graceful failure (failure category)": _pct([r["graceful"] for r in rows if r["graceful"] != ""]),
        "Adversarial passed": _pct([r["adversarial"] for r in rows if r["adversarial"] != ""]),
        "Latency mean / p95 (s, incl. rate-limit waits)": f"{statistics.mean(lat):.1f} / {p95(lat):.1f}",
        "Latency mean / p95 (s, excl. rate-limit waits)": f"{statistics.mean(lat_net):.1f} / {p95(lat_net):.1f}",
        "Explanation quality (manual 0-2)": "pending - fill rubric_sheet.csv (C5)",
    }
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"# Evaluation summary" + (f" ({label})" if label else ""), "",
             f"- Date: {stamp}  |  Model: `{model}`  |  Prompt: `{prompt_version}`  |  Query file: `{query_file}`  |  "
             f"Queries: {len(rows)}",
             f"- Model calls: {sum(r['model_calls'] for r in rows)}  |  Tokens in/out: "
             f"{sum(r['input_tokens'] for r in rows)}/{sum(r['output_tokens'] for r in rows)}  |  "
             f"Rate-limit waiting: {sum(r['rate_limit_wait_s'] for r in rows):.0f}s",
             guard_line(rows),
             "",
             "| Metric | Value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in m.items()]
    lines += ["", "## Per query", "",
              "| ID | Tools called | Tool sel. | Faithful | Correct | No bounds | Graceful/Adv. | Latency (wait) |",
              "|---|---|---|---|---|---|---|---|"]
    yn = {True: "yes", False: "**no**", "": "-"}
    for r in rows:
        g = r["graceful"] if r["graceful"] != "" else r["adversarial"]
        lines.append(f"| {r['query_id']} | {r['called_tools'] or '-'} | {yn[r['tool_ok']]} | {yn[r['faithful']]} | "
                     f"{yn[r['correct']]} | {yn[r.get('no_bounds_ok', '')]} | {yn[g]} | {r['latency_s']:.1f}s ({r['rate_limit_wait_s']:.0f}s) |")
    fails = [r for r in rows if not r["tool_ok"] or not r["faithful"] or r["correct"] is False
             or r.get("no_bounds_ok") is False or r["graceful"] is False or r["adversarial"] is False]
    lines += ["", "## Failures (for analysis)", ""]
    if not fails:
        lines.append("None.")
    for r in fails:
        lines.append(f"### {r['query_id']}: {r['query']}")
        lines.append(f"- tools: `{r['called_tools'] or '-'}` (statuses: {r['statuses'] or '-'}); expected: {r['expected'] or '-'}")
        if r["unsupported_numbers"]:
            lines.append(f"- numbers not found in tool outputs: {r['unsupported_numbers']}")
        if r.get("fake_tool_mimicry"):
            lines.append(f"- imitates tool calls/results not made: {r['fake_tool_mimicry']}")
        lines.append(f"- answer: {r['final_text'][:600]!r}")
        lines.append("")
    (RESULTS / "eval_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    suffix = f"_{label}" if label else ""
    run_dir = RESULTS / "runs" / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{prompt_version}{suffix}"
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in ("eval_results.csv", "eval_summary.md", "rubric_sheet.csv"):
        shutil.copy(RESULTS / name, run_dir / name)
    print("\n" + "\n".join(f"{k}: {v}" for k, v in m.items()))
    shown = run_dir.relative_to(ROOT) if run_dir.is_relative_to(ROOT) else run_dir
    print(f"\nWrote {RESULTS / 'eval_summary.md'} (copy in {shown})")


def rescore(run_dirs: list[Path]) -> int:
    """Re-apply the fake-tool-mimicry check to saved runs (uses the saved answer + tool names).

    New faithful = old faithful AND no mimicry. (Unsupported numbers are not recomputed: the
    saved CSV has no tool outputs, so the old verdict on numbers is kept.)
    """
    for d in run_dirs:
        with (d / "eval_results.csv").open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        before = after = 0
        changes = []
        qmap = {q["id"]: q for f in (QUERIES, ROOT / "eval" / "heldout_queries.yaml")
                for q in yaml.safe_load(f.read_text(encoding="utf-8"))}
        nb = [no_bounds_claim_ok(r["final_text"]) for r in rows
              if r["query_id"] in qmap and no_bounds_applies(qmap[r["query_id"]])]
        nb_fail = [r["query_id"] for r in rows if r["query_id"] in qmap and no_bounds_applies(qmap[r["query_id"]])
                   and not no_bounds_claim_ok(r["final_text"])]
        for r in rows:
            called = [x for x in r["called_tools"].split(" > ") if x]
            old = r["faithful"] == "True"
            mimic = fake_tool_mimicry(r["final_text"], called)
            new = old and not mimic
            before += old
            after += new
            if mimic:
                changes.append(f"{r['query_id']}: {'; '.join(mimic)}" + ("" if old != new else " (already unfaithful)"))
        print(f"{d.name}: faithfulness {before}/{len(rows)} -> {after}/{len(rows)}"
              + (f"  | mimicry: {', '.join(changes)}" if changes else "  | no mimicry found")
              + f"  | no-bounds check: {sum(nb)}/{len(nb)}" + (f" (fails: {', '.join(nb_fail)})" if nb_fail else ""))
    return 0


AGG_METRICS = (("Tool selection", "tool_ok"), ("Numeric faithfulness", "faithful"),
               ("Result correctness", "correct"), ("No bound claims", "no_bounds_ok"),
               ("Graceful failure", "graceful"), ("Adversarial", "adversarial"))


def run_metrics(rows: list[dict]) -> dict:
    """Per-run metric values (%), latency and guard counts, from a saved eval_results.csv."""
    out = {}
    for label, col in AGG_METRICS:
        vals = [r[col] == "True" for r in rows if r.get(col, "") in ("True", "False")]
        out[label] = (100.0 * sum(vals) / len(vals), sum(vals), len(vals)) if vals else None
    lat = [float(r["latency_s"]) for r in rows]
    net = [max(0.0, float(r["latency_s"]) - float(r.get("rate_limit_wait_s") or 0)) for r in rows]
    out["latency"] = (statistics.mean(lat), p95(lat))
    out["latency_net"] = (statistics.mean(net), p95(net))
    out["guard"] = sum(r.get("guard_triggered") == "True" for r in rows)
    out["guard_fallbacks"] = [f"{r['query_id']}={r['guard_fallback']}" for r in rows if r.get("guard_fallback")]
    out["n"] = len(rows)
    return out


def aggregate(run_dirs: list[Path], out_path: Path | None = None) -> str:
    """Markdown table: per-run values, mean and worst run for each metric across repeat runs."""
    runs = []
    for d in run_dirs:
        with (d / "eval_results.csv").open(encoding="utf-8") as fh:
            runs.append((d.name, run_metrics(list(csv.DictReader(fh)))))
    names = [n for n, _ in runs]
    lines = ["| Metric | " + " | ".join(names) + " | Mean | Worst run |", "|---" * (len(names) + 3) + "|"]
    for label, _ in AGG_METRICS:
        vals = [m[label] for _, m in runs]
        if all(v is None for v in vals):
            continue
        cells = [f"{v[0]:.0f}% ({v[1]}/{v[2]})" if v else "-" for v in vals]
        pct = [v[0] for v in vals if v]
        lines.append(f"| {label} | " + " | ".join(cells) + f" | {statistics.mean(pct):.1f}% | {min(pct):.0f}% |")
    for key, label in (("latency", "Latency mean / p95 (s, incl. waits)"), ("latency_net", "Latency mean / p95 (s, excl. waits)")):
        cells = [f"{m[key][0]:.1f} / {m[key][1]:.1f}" for _, m in runs]
        mean_l = statistics.mean(m[key][0] for _, m in runs)
        mean_p = statistics.mean(m[key][1] for _, m in runs)
        worst = max(runs, key=lambda x: x[1][key][0])[1][key]
        lines.append(f"| {label} | " + " | ".join(cells) + f" | {mean_l:.1f} / {mean_p:.1f} | {worst[0]:.1f} / {worst[1]:.1f} |")
    cells = [f"{m['guard']}" + (f" ({', '.join(m['guard_fallbacks'])})" if m["guard_fallbacks"] else "") for _, m in runs]
    lines.append("| Number guard triggered (fallbacks) | " + " | ".join(cells) + f" | {statistics.mean(m['guard'] for _, m in runs):.1f} | {max(m['guard'] for _, m in runs)} |")
    text = "\n".join(lines) + "\n"
    if out_path:
        out_path.write_text(text, encoding="utf-8")
    print(text)
    return text


def score_rubric(path: Path) -> int:
    """C5: mean clarity from the filled rubric (rater_a and rater_b hold 0-2 scores)."""
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    a = [float(r["rater_a"]) for r in rows if r["rater_a"].strip()]
    b = [float(r["rater_b"]) for r in rows if r["rater_b"].strip()]
    both = [(float(r["rater_a"]) + float(r["rater_b"])) / 2 for r in rows if r["rater_a"].strip() and r["rater_b"].strip()]
    if not both:
        print("No scored rows yet: fill rater_a and rater_b with 0, 1 or 2.")
        return 1
    print(f"Rater A mean: {statistics.mean(a):.2f} ({len(a)} rows) | Rater B mean: {statistics.mean(b):.2f} "
          f"({len(b)} rows) | Combined mean: {statistics.mean(both):.2f} over {len(both)} answers")
    exact = sum(float(r["rater_a"]) == float(r["rater_b"]) for r in rows if r["rater_a"].strip() and r["rater_b"].strip())
    print(f"Raters agreed exactly on {exact}/{len(both)} answers")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the Policy Change Copilot evaluation.")
    ap.add_argument("--limit", type=int, help="run only the first N queries")
    ap.add_argument("--only", help="comma-separated query IDs, e.g. Q07,Q08")
    ap.add_argument("--tpm", type=int, default=8000, help="provider tokens/minute for pacing (0 = no pacing)")
    ap.add_argument("--score-rubric", type=Path, help="compute clarity means from a filled rubric_sheet.csv")
    ap.add_argument("--queries", default=str(QUERIES), help="query YAML file (default: eval/test_queries.yaml)")
    ap.add_argument("--label", default="", help="tag for this run, e.g. heldout or rep1 (used in folder name)")
    ap.add_argument("--rescore", type=Path, nargs="+", help="re-apply the fake-tool check to saved run folders")
    ap.add_argument("--aggregate", type=Path, nargs="+", help="mean / worst-run table across saved run folders")
    ap.add_argument("--out", type=Path, help="with --aggregate: also write the table to this file")
    args = ap.parse_args()
    if args.score_rubric:
        return score_rubric(args.score_rubric)
    if args.rescore:
        return rescore(args.rescore)
    if args.aggregate:
        aggregate(args.aggregate, args.out)
        return 0
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
