"""Phase 2 tests: matching, Kleene logic, decisions, bounds and the spec 5.6 invariants."""
import json

import pytest
from conftest import OBS_SETS, SUCCESS_IDS, SCEN_DIRS, obs_path, run

from copilot.bounds import compute_bounds, validate_observations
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
    res = validate_observations(obs_path("corrupt"))
    assert res["status"] == "INCONSISTENT"
    assert res["invalid_count"] > 0 and 1 <= len(res["examples"]) <= 5
    assert all({"line", "problem"} <= set(e) for e in res["examples"])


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


def test_inv5_failure_statuses():
    for obs in OBS_SETS:
        assert run("S13", obs)["status"] == "UNSUPPORTED"
        assert run("S14", obs)["status"] == "ERROR"
    assert run("S01", "corrupt")["status"] == "INCONSISTENT"


def test_result_fields_consistent():
    for sid in SUCCESS_IDS:
        for obs in OBS_SETS:
            r = run(sid, obs)
            assert r["lower"] == r["definite_newly_denied"] + r["definite_newly_allowed"]
            assert r["upper"] == r["lower"] + r["possible_count"]
            assert r["upper"] + r["unchanged_known"] == r["total"]
