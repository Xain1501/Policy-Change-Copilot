"""Phase 5 tests: sandbox, backend and the six tools (happy paths, failures, never raising)."""
import json
import os

import pytest

from copilot import sandbox
from copilot.backend import BuiltinBackend, get_backend
from copilot.tools import TOOLS, run_tool, tool_schemas

ROOT = sandbox.PROJECT_ROOT


# ---------------------------------------------------------------- sandbox
@pytest.mark.parametrize("path", [
    "data/scenarios/S01_narrow_path/old.yaml",
    "data/observations/obs_partial.jsonl",
    "data/real_istio_policies/allow-path-in.yaml",
    str(ROOT / "data/scenarios/S14_malformed_yaml/new.yaml"),       # absolute but inside
    "data/scenarios/S01_narrow_path/missing.yaml",                  # allowed place; missing -> ERROR later
])
def test_sandbox_allows_dataset_files(path):
    assert sandbox.resolve(path) is not None


@pytest.mark.parametrize("path", [
    "data/scenarios/manifest.json", str(ROOT / "data/scenarios/manifest.json"),
    ".env", "../.env", "data/../.env", "data/observations/../../.env",
    "data/scenarios/S01_narrow_path/../manifest.json",
    "/etc/passwd", "/etc/hosts.yaml", "AGENT_INSTRUCTIONS.md", "src/copilot/tools.py",
    "data/README.md", "data/scenarios", "data/observations/", "scripts/generate_dataset.py",
    "", "   ", None, 123, ["data/observations/obs_partial.jsonl"],
])
def test_sandbox_rejects(path):
    assert sandbox.resolve(path) is None


def test_sandbox_rejects_symlink_escape(tmp_path):
    """A symlink inside an allowed folder that points outside it must be rejected."""
    root = tmp_path / "proj"
    obs = root / "data" / "observations"
    obs.mkdir(parents=True)
    (root / "data" / "scenarios").mkdir()
    (root / "data" / "real_istio_policies").mkdir()
    secret = tmp_path / "secret.jsonl"
    secret.write_text("{}", encoding="utf-8")
    good = obs / "ok.jsonl"
    good.write_text("{}", encoding="utf-8")
    link = obs / "link.jsonl"
    try:
        os.symlink(secret, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this system (e.g. Windows without developer mode)")
    assert sandbox.resolve("data/observations/ok.jsonl", root=root) == good.resolve()
    assert sandbox.resolve("data/observations/link.jsonl", root=root) is None


# ---------------------------------------------------------------- backend
def test_default_backend_is_builtin(monkeypatch):
    monkeypatch.delenv("BOUNDS_BACKEND", raising=False)
    assert isinstance(get_backend(), BuiltinBackend)


def test_unknown_backend_reported_as_tool_error(monkeypatch):
    monkeypatch.setenv("BOUNDS_BACKEND", "quantum")
    r = run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": "complete"})
    assert r["status"] == "ERROR" and "BOUNDS_BACKEND" in r["message"]


# ---------------------------------------------------------------- tools: happy paths
def test_registry_and_schemas():
    assert set(TOOLS) == {"list_datasets", "load_policies", "diff_rules", "compute_bounds",
                          "explain_result", "demo_walkthrough"}
    for name, (fn, schema) in TOOLS.items():
        assert schema["name"] == name and schema["description"] and schema["parameters"]["type"] == "object"
        json.dumps(schema)
    assert len(tool_schemas()) == 6


def test_list_datasets_ids_only():
    r = run_tool("list_datasets", {})
    assert r["scenarios"] == [f"S{i:02d}" for i in range(1, 15)]
    assert r["observation_sets"] == ["complete", "partial", "sparse", "corrupt"]
    text = json.dumps(r)
    assert "narrow" not in text and "expected" not in text and "title" not in text   # no labels leak


def test_load_policies():
    r = run_tool("load_policies", {"scenario_id": "S06"})
    assert r["status"] == "SUCCESS"
    assert r["new"]["policies"] == [{"name": "admin-allow", "action": "ALLOW", "rule_count": 1},
                                    {"name": "admin-deny", "action": "DENY", "rule_count": 1}]
    assert run_tool("load_policies", {"scenario_id": "S13"})["status"] == "UNSUPPORTED"
    assert run_tool("load_policies", {"scenario_id": "S14"})["status"] == "ERROR"


def test_diff_rules_by_id_and_by_path():
    by_id = run_tool("diff_rules", {"scenario_id": "S01"})
    by_path = run_tool("diff_rules", {"old_path": "data/scenarios/S01_narrow_path/old.yaml",
                                      "new_path": "data/scenarios/S01_narrow_path/new.yaml"})
    assert by_id["summary_lines"] == by_path["summary_lines"]
    assert run_tool("diff_rules", {"scenario_id": "s12"})["semantic_equal"] is True    # lenient id format


def test_compute_bounds_values_and_statuses():
    r = run_tool("compute_bounds", {"scenario_id": "S10", "observation_set": "partial"})
    assert (r["status"], r["lower"], r["upper"], r["backend"]) == ("SUCCESS", 68, 200, "builtin")
    assert "records" not in r                                     # raw observations never returned
    assert run_tool("compute_bounds", {"scenario_id": "S13", "observation_set": "sparse"})["status"] == "UNSUPPORTED"
    assert run_tool("compute_bounds", {"scenario_id": "S14", "observation_set": "partial"})["status"] == "ERROR"
    assert run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": "corrupt"})["status"] == "INCONSISTENT"


def test_explain_result_accepts_dict_or_json_string():
    res = run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": "sparse"})
    a = run_tool("explain_result", {"result_json": res})
    b = run_tool("explain_result", {"result_json": json.dumps(res)})
    assert a["status"] == "SUCCESS" and a["text"] == b["text"]
    assert "2" in a["text"] and "196" in a["text"]


# ---------------------------------------------------------------- tools: failures
@pytest.mark.parametrize("name, args, needle", [
    ("diff_rules", {"scenario_id": "S99"}, "unknown scenario"),
    ("compute_bounds", {"scenario_id": "S99", "observation_set": "partial"}, "unknown scenario"),
    ("load_policies", {"old_path": "../.env", "new_path": "data/scenarios/S01_narrow_path/new.yaml"}, "path not allowed"),
    ("diff_rules", {"old_path": "data/scenarios/manifest.json", "new_path": "data/scenarios/manifest.json"}, "path not allowed"),
    ("compute_bounds", {"scenario_id": "S01", "observation_set": "data/scenarios/manifest.json"}, "path not allowed"),
    ("compute_bounds", {"scenario_id": "S01", "observation_set": "/etc/passwd"}, "path not allowed"),
    ("compute_bounds", {"scenario_id": "S01"}, "observation_set is required"),
    ("diff_rules", {}, "scenario_id"),
    ("diff_rules", {"scenario": "S01"}, "invalid arguments"),
    ("explain_result", {"result_json": "not json"}, "valid JSON"),
    ("explain_result", {"result_json": {"no": "status"}}, "compute_bounds"),
    ("does_not_exist", {}, "unknown tool"),
])
def test_tool_failures_are_error_results(name, args, needle):
    r = run_tool(name, args)
    assert r["status"] == "ERROR" and needle in r["message"]


GARBAGE = [None, 123, -1, 1.5, True, [], {}, "", "  ", "../../etc", "S01; rm -rf /", "\x00", "S" * 5000]


@pytest.mark.parametrize("name", list(TOOLS))
def test_no_tool_ever_raises_and_results_are_json(name):
    fn, schema = TOOLS[name]
    keys = list(schema["parameters"]["properties"]) or [None]
    for key in keys:
        for value in GARBAGE:
            args = {} if key is None else {key: value}
            r = run_tool(name, args)
            assert isinstance(r, dict) and r["status"] in {"SUCCESS", "ERROR", "UNSUPPORTED", "INCONSISTENT"}
            json.dumps(r)
    assert run_tool(name, "not a dict")["status"] == "ERROR"


# ---------------------------------------------------------------- v5: UNSUPPORTED wording (held-out H05)
@pytest.mark.parametrize("name, args", [
    ("compute_bounds", {"scenario_id": "S13", "observation_set": "sparse"}),
    ("diff_rules", {"scenario_id": "S13"}),
    ("load_policies", {"scenario_id": "S13"}),
])
def test_unsupported_message_blames_the_tool_not_istio(name, args):
    r = run_tool(name, args)
    assert r["status"] == "UNSUPPORTED"
    msg = r["message"].lower()
    assert "not supported by this analysis tool" in msg
    assert "valid istio" in msg
    assert "do not edit" in msg


def test_unsupported_template_explanation_wording():
    from copilot.explain import template_explanation
    text = template_explanation(run_tool("compute_bounds", {"scenario_id": "S13", "observation_set": "sparse"})).lower()
    assert "valid istio" in text and "not supported by this analysis tool" in text and "do not edit" in text
    assert "remove or rewrite" not in text


# ---------------------------------------------------------------- v5: observation-set aliases (held-out H06)
@pytest.mark.parametrize("alias", ["corrupt", "obs_corrupt", "obs_corrupt.jsonl", "OBS_CORRUPT", " obs_corrupt.jsonl "])
def test_obs_corrupt_aliases_reach_inconsistent(alias):
    r = run_tool("compute_bounds", {"scenario_id": "S03", "observation_set": alias})
    assert r["status"] == "INCONSISTENT" and r["observation_set"] == "corrupt"


@pytest.mark.parametrize("name", ["complete", "partial", "sparse"])
def test_aliases_for_every_set(name):
    a = run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": name})
    b = run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": f"obs_{name}.jsonl"})
    assert (a["lower"], a["upper"]) == (b["lower"], b["upper"]) and b["observation_set"] == name


def test_list_datasets_shows_accepted_names():
    r = run_tool("list_datasets", {})
    assert r["accepted_observation_set_names"]["corrupt"] == ["corrupt", "obs_corrupt", "obs_corrupt.jsonl"]
    assert set(r["accepted_observation_set_names"]) == set(r["observation_sets"])


def test_aliases_do_not_open_other_files():
    for bad in ["obs_manifest", "obs_../.env", "obs_complete.json", "manifest.json"]:
        assert run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": bad})["status"] == "ERROR"


# ---------------------------------------------------------------- ExternalBackend extension point
def test_external_backend_not_wired_gives_clear_error(monkeypatch):
    monkeypatch.setenv("BOUNDS_BACKEND", "external")
    r = run_tool("compute_bounds", {"scenario_id": "S01", "observation_set": "complete"})
    assert r["status"] == "ERROR" and r["backend"] == "external" and "No external bounds engine" in r["message"]


def test_external_backend_contract():
    """When ExternalBackend is wired, it must agree exactly with the builtin engine on obs_complete."""
    from copilot.backend import REQUIRED_RESULT_KEYS, BuiltinBackend, ExternalBackend
    from copilot.bounds import validate_observations
    from copilot.policy import load_policy_file
    obs = validate_observations(sandbox.PROJECT_ROOT / "data/observations/obs_complete.jsonl")["records"]
    external, builtin = ExternalBackend(), BuiltinBackend()
    for d in sorted((sandbox.PROJECT_ROOT / "data/scenarios").glob("S*"))[:12]:
        old, new = load_policy_file(d / "old.yaml")["policies"], load_policy_file(d / "new.yaml")["policies"]
        try:
            got = external.compute(old, new, obs)
        except NotImplementedError:
            pytest.skip("ExternalBackend not wired (extension point only)")
        want = builtin.compute(old, new, obs)
        assert all(k in got for k in REQUIRED_RESULT_KEYS)
        assert (got["lower"], got["upper"]) == (want["lower"], want["upper"]), d.name
