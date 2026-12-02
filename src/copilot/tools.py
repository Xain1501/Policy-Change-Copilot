"""Agent tools (spec Section 7): plain functions + JSON schemas + a registry.

Rules every tool follows:
- returns a JSON-serializable dict that always contains "status";
- never raises (any unexpected exception becomes {"status": "ERROR", ...});
- every file path goes through sandbox.resolve() - the ground-truth manifest and .env
  are unreachable;
- list_datasets returns scenario IDs only (no titles or labels, which would leak answers).

The tool *descriptions* are part of the project's "training": they tell the model when to
use each tool, when not to, and what it returns.
"""
from __future__ import annotations

import functools
import inspect
import json
import re

from . import sandbox
from .backend import get_backend
from .bounds import analyze
from .diff import diff_files
from .explain import explain_result as _explain
from .policy import UNSUPPORTED_NOTE, load_policy_file

DATA = sandbox.PROJECT_ROOT / "data"
OBS_SETS = ("complete", "partial", "sparse", "corrupt")


def _err(message: str, **extra) -> dict:
    return {"status": "ERROR", "message": message, **extra}


def never_raise(fn):
    """Decorator: turn bad arguments or any exception into an ERROR result (the agent loop must never crash)."""
    signature = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            signature.bind(*args, **kwargs)          # e.g. the model invented an argument name
        except TypeError as exc:
            return _err(f"invalid arguments for {fn.__name__}: {exc}")
        try:
            return fn(*args, **kwargs)
        except Exception as exc:                     # noqa: BLE001 - deliberate catch-all
            return _err(f"internal error in {fn.__name__}: {exc.__class__.__name__}")
    return wrapper


def _scenario_ids() -> list[str]:
    return sorted({d.name[:3] for d in (DATA / "scenarios").glob("S*") if d.is_dir() and d.name[1:3].isdigit()})


def _resolve_pair(scenario_id, old_path, new_path):
    """Return (old, new, label) paths for a scenario id or explicit paths, or an ERROR dict."""
    if scenario_id not in (None, ""):
        m = re.fullmatch(r"[Ss]0*(\d{1,2})", str(scenario_id).strip())
        sid = f"S{int(m.group(1)):02d}" if m else None
        folders = sorted((DATA / "scenarios").glob(f"{sid}_*")) if sid else []
        if not folders:
            return _err(f"unknown scenario {scenario_id!r}", available_scenarios=_scenario_ids())
        old_p = sandbox.resolve(folders[0] / "old.yaml")
        new_p = sandbox.resolve(folders[0] / "new.yaml")
        if old_p is None or new_p is None:
            return dict(sandbox.NOT_ALLOWED)
        return old_p, new_p, sid
    if not old_path or not new_path:
        return _err("give either scenario_id (e.g. 'S01') or both old_path and new_path",
                    available_scenarios=_scenario_ids())
    old_p, new_p = sandbox.resolve(old_path), sandbox.resolve(new_path)
    if old_p is None or new_p is None:
        return dict(sandbox.NOT_ALLOWED)
    return old_p, new_p, None


def accepted_obs_names(name: str) -> list[str]:
    """All spellings accepted for an observation set, e.g. corrupt, obs_corrupt, obs_corrupt.jsonl."""
    return [name, f"obs_{name}", f"obs_{name}.jsonl"]


OBS_ALIASES = {alias: name for name in OBS_SETS for alias in accepted_obs_names(name)}


def _resolve_obs(observation_set):
    if observation_set in (None, ""):
        return _err("observation_set is required: one of complete, partial, sparse, corrupt")
    name = OBS_ALIASES.get(str(observation_set).strip().lower())
    if name:
        return sandbox.resolve(DATA / "observations" / f"obs_{name}.jsonl"), name
    p = sandbox.resolve(observation_set)
    return (p, str(observation_set)) if p else dict(sandbox.NOT_ALLOWED)


# ----------------------------------------------------------------------------- tools
@never_raise
def list_datasets() -> dict:
    """IDs of the available scenarios and observation sets (no titles, no labels)."""
    return {"status": "SUCCESS", "scenarios": _scenario_ids(), "observation_sets": list(OBS_SETS),
            "accepted_observation_set_names": {n: accepted_obs_names(n) for n in OBS_SETS}}


@never_raise
def load_policies(scenario_id=None, old_path=None, new_path=None, simulate_dry_run=False) -> dict:
    """Summary of both sides of a policy pair: names, actions, rule counts, warnings."""
    pair = _resolve_pair(scenario_id, old_path, new_path)
    if isinstance(pair, dict):
        return pair
    out = {"scenario": pair[2]}
    for side, path in (("old", pair[0]), ("new", pair[1])):
        r = load_policy_file(path, simulate_dry_run=bool(simulate_dry_run))
        info = {"status": r["status"], "warnings": r["warnings"], "dry_run_policies": r["dry_run_policies"]}
        if r["status"] == "SUCCESS":
            info["policies"] = [{"name": p["name"], "action": p["action"], "rule_count": len(p["rules"])}
                                for p in r["policies"]]
        elif r["status"] == "UNSUPPORTED":
            info["reasons"], info["unsupported_fields"] = r["reasons"], r["unsupported_fields"]
        else:
            info["message"] = r["message"]
        out[side] = info
    statuses = {out["old"]["status"], out["new"]["status"]}
    out["status"] = "ERROR" if "ERROR" in statuses else "UNSUPPORTED" if "UNSUPPORTED" in statuses else "SUCCESS"
    if out["status"] == "UNSUPPORTED":
        out["message"] = UNSUPPORTED_NOTE
    return out


@never_raise
def diff_rules(scenario_id=None, old_path=None, new_path=None, simulate_dry_run=False) -> dict:
    """Semantic diff: what changed between the old and new policy."""
    pair = _resolve_pair(scenario_id, old_path, new_path)
    if isinstance(pair, dict):
        return pair
    return {"scenario": pair[2], **diff_files(pair[0], pair[1], simulate_dry_run=bool(simulate_dry_run))}


@never_raise
def compute_bounds(scenario_id=None, old_path=None, new_path=None, observation_set=None,
                   simulate_dry_run=False) -> dict:
    """Conservative [lower, upper] count of requests whose ALLOW/DENY outcome changes."""
    pair = _resolve_pair(scenario_id, old_path, new_path)
    if isinstance(pair, dict):
        return pair
    obs = _resolve_obs(observation_set)
    if isinstance(obs, dict):
        return obs
    try:
        backend = get_backend()
    except ValueError as exc:
        return _err(str(exc))
    try:
        result = analyze(pair[0], pair[1], obs[0], simulate_dry_run=bool(simulate_dry_run), backend=backend)
    except NotImplementedError as exc:            # e.g. BOUNDS_BACKEND=external before an engine is wired
        return _err(str(exc), backend=backend.name)
    return {"scenario": pair[2], "observation_set": obs[1], "backend": backend.name, **result}


@never_raise
def explain_result(result_json, diff_json=None) -> dict:
    """Plain-English explanation of a compute_bounds result (optionally with its diff)."""
    def as_dict(x):
        return json.loads(x) if isinstance(x, str) else x
    try:
        result = as_dict(result_json)
        diff = as_dict(diff_json) if diff_json else None
    except json.JSONDecodeError:
        return _err("result_json / diff_json must be valid JSON objects")
    if not isinstance(result, dict) or "status" not in result:
        return _err("result_json must be the JSON object returned by compute_bounds")
    return _explain(result, diff if isinstance(diff, dict) else None)


@never_raise
def demo_walkthrough() -> dict:
    """Scripted demo (implemented in Phase 8)."""
    try:
        from .demo import demo_walkthrough as run_demo
    except ImportError:
        return _err("demo_walkthrough is not available yet")
    return run_demo()


# ----------------------------------------------------------------------------- schemas
_PAIR_PROPS = {
    "scenario_id": {"type": "string", "description": "Scenario ID such as 'S01' (preferred). Use list_datasets to see valid IDs."},
    "old_path": {"type": "string", "description": "Only if no scenario_id: path to the old policy YAML inside data/."},
    "new_path": {"type": "string", "description": "Only if no scenario_id: path to the new policy YAML inside data/."},
    "simulate_dry_run": {"type": "boolean", "description": "Treat istio.io/dry-run policies as enforced. Default false (Istio does not enforce them). Only set if the user asks."},
}

SCHEMAS = {
    "list_datasets": {
        "name": "list_datasets",
        "description": ("Lists the available scenario IDs (S01, S02, ...) and observation-set names. Use it when the "
                        "user asks what is available or when you need a valid ID. Returns IDs only - no titles or "
                        "expected answers."),
        "parameters": {"type": "object", "properties": {}},
    },
    "load_policies": {
        "name": "load_policies",
        "description": ("Inspects both policy files of a pair: policy names, ALLOW/DENY action, number of rules, "
                        "warnings, or the UNSUPPORTED/ERROR details. Use it to describe what the policies contain. "
                        "Do NOT use it to find out what changed (use diff_rules) or how many requests are affected "
                        "(use compute_bounds)."),
        "parameters": {"type": "object", "properties": _PAIR_PROPS},
    },
    "diff_rules": {
        "name": "diff_rules",
        "description": ("Explains WHAT changed between the old and new policy: policies added/removed, action "
                        "changes, and field-level changes (paths, methods, principals, namespaces) with exact values, "
                        "plus ready-made summary_lines and semantic_equal (true if nothing meaningful changed). Use "
                        "for 'what changed / differences / did anything change' questions and before judging risk. "
                        "It does NOT count requests."),
        "parameters": {"type": "object", "properties": _PAIR_PROPS},
    },
    "compute_bounds": {
        "name": "compute_bounds",
        "description": ("Computes a conservative [lower, upper] range for how many recorded requests would change "
                        "ALLOW/DENY outcome between the old and new policy, given an observation log that may have "
                        "missing fields. lower = definitely affected, upper = possibly affected. Use for any question "
                        "about how many requests, impact, blast radius, or risk. Never estimate counts yourself. "
                        "Returns status SUCCESS with numbers, or UNSUPPORTED / ERROR / INCONSISTENT with no numbers."),
        "parameters": {"type": "object", "properties": {
            **_PAIR_PROPS,
            "observation_set": {"type": "string",
                                "description": "Which request log to use: 'complete' (no missing fields), 'partial' "
                                               "(some fields missing), 'sparse' (many fields missing) or 'corrupt' "
                                               "(contains invalid records). File names such as 'obs_corrupt' or "
                                               "'obs_corrupt.jsonl' are also accepted."},
        }, "required": ["observation_set"]},
    },
    "explain_result": {
        "name": "explain_result",
        "description": ("Turns a compute_bounds result (and optionally the diff_rules result) into a short, verified "
                        "plain-English explanation. Call it after compute_bounds for impact/risk questions; pass the "
                        "exact JSON objects you received. It does not compute anything new."),
        "parameters": {"type": "object", "properties": {
            "result_json": {"type": "object", "description": "The exact object returned by compute_bounds."},
            "diff_json": {"type": "object", "description": "Optional: the exact object returned by diff_rules."},
        }, "required": ["result_json"]},
    },
    "demo_walkthrough": {
        "name": "demo_walkthrough",
        "description": ("Runs the scripted demonstration: scenario S01 on sparse, then partial, then complete logs, "
                        "showing how more complete logs tighten the [lower, upper] range. Use only when the user asks "
                        "for the demo or a walkthrough. Takes no arguments."),
        "parameters": {"type": "object", "properties": {}},
    },
}

TOOLS = {
    "list_datasets": (list_datasets, SCHEMAS["list_datasets"]),
    "load_policies": (load_policies, SCHEMAS["load_policies"]),
    "diff_rules": (diff_rules, SCHEMAS["diff_rules"]),
    "compute_bounds": (compute_bounds, SCHEMAS["compute_bounds"]),
    "explain_result": (explain_result, SCHEMAS["explain_result"]),
    "demo_walkthrough": (demo_walkthrough, SCHEMAS["demo_walkthrough"]),
}


def tool_schemas() -> list[dict]:
    """Neutral schemas for LLMClient.chat(tools=...)."""
    return [schema for _, schema in TOOLS.values()]


def run_tool(name: str, arguments: dict | None) -> dict:
    """Execute a tool by name with the model's arguments. Never raises."""
    if name not in TOOLS:
        return _err(f"unknown tool {name!r}", available_tools=list(TOOLS))
    if arguments is not None and not isinstance(arguments, dict):
        return _err("tool arguments must be a JSON object")
    return TOOLS[name][0](**(arguments or {}))
