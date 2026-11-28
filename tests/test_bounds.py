"""Phase 2 tests: matching, Kleene logic, decisions, bounds and the spec 5.6 invariants."""
import json

import pytest
from conftest import OBS_SETS, SUCCESS_IDS, SCEN_DIRS, obs_path, run

from copilot.bounds import (NEWLY_ALLOWED, NEWLY_DENIED, POSSIBLE, UNCHANGED, analyze,
                            classify_requests, compute_bounds, validate_observations)
from copilot.evaluator import F, T, U, decide, k_and, k_not, k_or, match
from copilot.policy import load_policy_file


# ---------- matching (5.2) ----------
@pytest.mark.parametrize("pattern, value, expected", [
    ("*", "anything", True), ("/api/*", "/api/v1", True), ("/api/*", "/apix", False),
    ("*/admin", "/x/admin", True), ("*/admin", "/admin/x", False),
    ("GET", "GET", True), ("GET", "get", False),             # case-sensitive
    ("/api/*", "/api/", True),
])
def test_match(pattern, value, expected):
    assert match(pattern, value) is expected


# ---------- Kleene truth tables (5.3) ----------
def test_kleene_tables():
    assert k_not(T) is F and k_not(F) is T and k_not(U) is U
    assert k_and([T, T]) is T and k_and([T, U]) is U and k_and([U, F]) is F and k_and([]) is T
    assert k_or([F, F]) is F and k_or([F, U]) is U and k_or([U, T]) is T and k_or([]) is F


# ---------- hand-checked mini example ----------
ALLOW_GET_API = [{"name": "a", "action": "ALLOW",
                  "rules": [{"from": [], "to": [{"methods": ["GET"], "paths": ["/api/*"]}]}]}]
ALLOW_API_ANY = [{"name": "a", "action": "ALLOW",
                  "rules": [{"from": [], "to": [{"paths": ["/api/*"]}]}]}]


def req(i, method, path):
    return {"id": i, "method": method, "path": path, "source_principal": None, "source_namespace": None}


def test_mini_example_three_requests():
    """old allows only GET /api/*; new allows any method on /api/*.

    r0 GET  /api/x -> ALLOW / ALLOW  (unchanged)
    r1 POST /api/x -> DENY  / ALLOW  (definite change, newly allowed)
    r2 ?    /api/x -> UNKNOWN / ALLOW (possible change)
    """
    obs = [req(0, "GET", "/api/x"), req(1, "POST", "/api/x"), req(2, None, "/api/x")]
    assert [decide(ALLOW_GET_API, r) for r in obs] == ["ALLOW", "DENY", "UNKNOWN"]
    res = compute_bounds(ALLOW_GET_API, ALLOW_API_ANY, obs)
    assert (res["lower"], res["upper"]) == (1, 2)
    assert res["definite_newly_allowed"] == 1 and res["definite_newly_denied"] == 0
    assert res["possible_count"] == 1 and res["unchanged_known"] == 1
    assert res["lower_pct"] == 33.3 and res["upper_pct"] == 66.7


def test_deny_wins_and_no_allow_policy_means_allow():
    deny_admin = [{"name": "d", "action": "DENY", "rules": [{"from": [], "to": [{"paths": ["/admin/*"]}]}]}]
    assert decide(deny_admin, req(0, "GET", "/admin/x")) == "DENY"
    assert decide(deny_admin, req(0, "GET", "/public")) == "ALLOW"       # no ALLOW policy exists
    assert decide(deny_admin, req(0, "GET", None)) == "UNKNOWN"
    assert decide([], req(0, "GET", "/x")) == "ALLOW"


def test_not_fields_and_empty_rule():
    pol = [{"name": "a", "action": "ALLOW",
            "rules": [{"from": [], "to": [{"paths": ["/api/*"], "notPaths": ["/api/internal/*"]}]}]}]
    assert decide(pol, req(0, "GET", "/api/x")) == "ALLOW"
    assert decide(pol, req(0, "GET", "/api/internal/x")) == "DENY"
    allow_all = [{"name": "a", "action": "ALLOW", "rules": [{"from": [], "to": []}]}]
    assert decide(allow_all, req(0, None, None)) == "ALLOW"               # rule {} matches everything
    allow_none = [{"name": "a", "action": "ALLOW", "rules": []}]
    assert decide(allow_none, req(0, "GET", "/x")) == "DENY"              # no rules matches nothing


# ---------- observation validation ----------
def test_observation_counts():
    for name, n in [("complete", 1000), ("partial", 1000), ("sparse", 1000)]:
        res = validate_observations(obs_path(name))
        assert res["status"] == "SUCCESS" and res["total"] == n


def test_corrupt_observations_inconsistent():
    """obs_corrupt has 60 records; the generator corrupts exactly 5 of them
    (indices 7, 21, 40: method=123; indices 13, 50: 'path' removed) -> lines 8, 14, 22, 41, 51."""
    res = validate_observations(obs_path("corrupt"))
    assert res["status"] == "INCONSISTENT"
    assert res["total_records"] == 60
    assert res["invalid_count"] == 5 and res["valid_count"] == 55
    assert [e["line"] for e in res["examples"]] == [8, 14, 22, 41, 51]
    assert "5 of 60" in res["message"]


def test_invalid_count_is_not_capped_by_examples(tmp_path):
    """invalid_count is the true total even when only 5 examples are listed."""
    f = tmp_path / "o.jsonl"
    f.write_text("\n".join(json.dumps({"id": i, "method": 1}) for i in range(12)) + "\n", encoding="utf-8")
    res = validate_observations(f)
    assert res["invalid_count"] == 12 and len(res["examples"]) == 5 and "12 of 12" in res["message"]


def test_missing_observation_file_is_error(tmp_path):
    assert validate_observations(tmp_path / "nope.jsonl")["status"] == "ERROR"


def test_bad_json_line_is_inconsistent(tmp_path):
    f = tmp_path / "o.jsonl"
    good = {"id": 1, "method": "GET", "path": "/", "source_principal": None, "source_namespace": None}
    f.write_text(json.dumps(good) + "\n{not json\n", encoding="utf-8")
    res = validate_observations(f)
    assert res["status"] == "INCONSISTENT" and res["examples"][0]["line"] == 2


# ---------- spec 5.6 invariants ----------
def test_inv1_s12_zero_everywhere():
    for obs in OBS_SETS:
        r = run("S12", obs)
        assert r["status"] == "SUCCESS" and r["lower"] == r["upper"] == 0


def test_s12_short_circuit_is_necessary():
    """Without the short-circuit, S12 on partial would wrongly give upper=146 (spec 5.4)."""
    d = SCEN_DIRS["S12"]
    old = load_policy_file(d / "old.yaml")["policies"]
    recs = validate_observations(obs_path("partial"))["records"]
    unknown_either = sum(1 for r in recs if "UNKNOWN" in (decide(old, r),))
    assert unknown_either == 146


@pytest.mark.parametrize("sid", SUCCESS_IDS)
def test_inv2_complete_is_exact(sid):
    r = run(sid, "complete")
    assert r["status"] == "SUCCESS" and r["lower"] == r["upper"]


@pytest.mark.parametrize("sid", SUCCESS_IDS)
def test_inv3_soundness(sid):
    exact = run(sid, "complete")["lower"]
    for obs in ("partial", "sparse"):
        r = run(sid, obs)
        assert r["lower"] <= exact <= r["upper"], (sid, obs, r["lower"], exact, r["upper"])


@pytest.mark.parametrize("sid", SUCCESS_IDS)
def test_inv4_tightening(sid):
    s, p, c = run(sid, "sparse"), run(sid, "partial"), run(sid, "complete")
    assert s["lower"] <= p["lower"] <= c["lower"] == c["upper"] <= p["upper"] <= s["upper"]


def _labels(sid: str, obs: str) -> dict:
    """{request id: label} using the real classifier used by compute_bounds."""
    d = SCEN_DIRS[sid]
    old = load_policy_file(d / "old.yaml")["policies"]
    new = load_policy_file(d / "new.yaml")["policies"]
    recs = validate_observations(obs_path(obs))["records"]
    return dict(zip((r["id"] for r in recs), classify_requests(old, new, recs)))


def test_masked_files_line_up_with_complete():
    """Precondition for the per-request test: same ids; every known masked value equals complete."""
    full = {r["id"]: r for r in validate_observations(obs_path("complete"))["records"]}
    for obs in ("partial", "sparse"):
        recs = validate_observations(obs_path(obs))["records"]
        assert {r["id"] for r in recs} == set(full)
        for r in recs:
            for k in ("method", "path", "source_principal", "source_namespace"):
                assert r[k] is None or r[k] == full[r["id"]][k]


@pytest.mark.parametrize("obs", ["partial", "sparse"])
@pytest.mark.parametrize("sid", SUCCESS_IDS)
def test_per_request_soundness(sid, obs):
    """Request-level soundness, not just totals:
    (a) a definite change on masked logs is the same definite change on complete logs;
    (b) every change on complete logs is a definite or possible change on masked logs."""
    exact, masked = _labels(sid, "complete"), _labels(sid, obs)
    assert POSSIBLE not in exact.values()                       # complete logs have no unknowns
    for rid, lab in masked.items():
        if lab in (NEWLY_DENIED, NEWLY_ALLOWED):
            assert exact[rid] == lab, (sid, obs, rid, lab, exact[rid])
    for rid, lab in exact.items():
        if lab != UNCHANGED:
            assert masked[rid] in (lab, POSSIBLE), (sid, obs, rid, lab, masked[rid])


def test_inv5_failure_statuses():
    for obs in OBS_SETS:
        assert run("S13", obs)["status"] == "UNSUPPORTED"
        assert run("S14", obs)["status"] == "ERROR"
    assert run("S01", "corrupt")["status"] == "INCONSISTENT"


DRY_RUN_DENY = """apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: block-admin-dry, annotations: {"istio.io/dry-run": "true"}}
spec:
  action: DENY
  rules: [{to: [{operation: {paths: ["/admin/*"]}}]}]
"""


def test_dry_run_policy_not_enforced_by_default(tmp_path):
    """Adding a dry-run DENY changes nothing (Istio does not enforce it) unless simulated."""
    old = tmp_path / "old.yaml"
    new = tmp_path / "new.yaml"
    old.write_text("", encoding="utf-8")
    new.write_text(DRY_RUN_DENY, encoding="utf-8")
    default = analyze(old, new, obs_path("complete"))
    assert default["status"] == "SUCCESS" and default["lower"] == default["upper"] == 0
    assert default["dry_run_policies"]["new"] == ["block-admin-dry"]
    assert any("not enforced" in w and "block-admin-dry" in w for w in default["warnings"])
    simulated = analyze(old, new, obs_path("complete"), simulate_dry_run=True)
    assert simulated["lower"] > 0 and simulated["definite_newly_denied"] == simulated["lower"]
    assert any("AS IF ENFORCED" in w for w in simulated["warnings"])


def test_result_fields_consistent():
    for sid in SUCCESS_IDS:
        for obs in OBS_SETS:
            r = run(sid, obs)
            assert r["lower"] == r["definite_newly_denied"] + r["definite_newly_allowed"]
            assert r["upper"] == r["lower"] + r["possible_count"]
            assert r["upper"] + r["unchanged_known"] == r["total"]
