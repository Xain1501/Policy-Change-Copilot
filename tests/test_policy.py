"""Phase 1 tests: policy parsing, normalization and UNSUPPORTED/ERROR detection."""
from pathlib import Path

import pytest

from copilot.policy import load_policy_file, parse_policy_text, semantic_key

DATA = Path(__file__).resolve().parent.parent / "data"
SCEN = DATA / "scenarios"
REAL = sorted((DATA / "real_istio_policies").glob("*.yaml"))


def test_s01_loads_and_normalizes():
    res = load_policy_file(SCEN / "S01_narrow_path" / "old.yaml")
    assert res["status"] == "SUCCESS"
    assert res["policies"] == [{
        "name": "ledger-allow", "action": "ALLOW",
        "rules": [{"from": [{"principals": ["cluster.local/ns/frontend/sa/web"]}],
                   "to": [{"methods": ["GET"], "paths": ["/ledger/*"]}]}],
    }]


def test_s06_new_has_allow_and_deny():
    res = load_policy_file(SCEN / "S06_add_deny" / "new.yaml")
    assert res["status"] == "SUCCESS"
    assert [(p["name"], p["action"]) for p in res["policies"]] == [("admin-allow", "ALLOW"), ("admin-deny", "DENY")]


def test_s13_unsupported_with_reasons():
    res = load_policy_file(SCEN / "S13_unsupported_feature" / "new.yaml")
    assert res["status"] == "UNSUPPORTED"
    text = " ".join(res["reasons"])
    assert "requestPrincipals" in text and "CUSTOM" in text
    assert "jwt-allow" in text and "ext-authz" in text      # reasons name the policy


def test_s14_malformed_is_error_with_line():
    res = load_policy_file(SCEN / "S14_malformed_yaml" / "new.yaml")
    assert res["status"] == "ERROR"
    assert "line" in res["message"]


def test_missing_file_is_error():
    res = load_policy_file(SCEN / "S99_nope" / "old.yaml")
    assert res["status"] == "ERROR" and "not found" in res["message"]


def test_s12_semantically_equal_despite_reordering():
    old = load_policy_file(SCEN / "S12_no_semantic_change" / "old.yaml")
    new = load_policy_file(SCEN / "S12_no_semantic_change" / "new.yaml")
    assert old["policies"] == new["policies"]
    assert semantic_key(old["policies"]) == semantic_key(new["policies"])


def test_s01_old_and_new_differ():
    old = load_policy_file(SCEN / "S01_narrow_path" / "old.yaml")
    new = load_policy_file(SCEN / "S01_narrow_path" / "new.yaml")
    assert semantic_key(old["policies"]) != semantic_key(new["policies"])


def test_rule_order_and_duplicates_do_not_change_semantic_key():
    a = parse_policy_text("""
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: p}
spec:
  rules:
  - to: [{operation: {paths: ["/a"]}}]
  - to: [{operation: {paths: ["/b", "/b"]}}]
""")
    b = parse_policy_text("""
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: p}
spec:
  rules:
  - to: [{operation: {paths: ["/b"]}}]
  - to: [{operation: {paths: ["/a"]}}]
  - to: [{operation: {paths: ["/a"]}}]
""")
    assert semantic_key(a["policies"]) == semantic_key(b["policies"])


@pytest.mark.parametrize("snippet, needle", [
    ("rules: [{when: [{key: a, values: [b]}]}]", "when"),
    ("rules: [{to: [{operation: {hosts: [x]}}]}]", "hosts"),
    ("rules: [{to: [{operation: {ports: ['80']}}]}]", "ports"),
    ("rules: [{from: [{source: {ipBlocks: [1.2.3.4]}}]}]", "ipBlocks"),
    ("rules: [{to: [{operation: {paths: ['/x/{*}']}}]}]", "template"),
    ("provider: {name: x}\n  action: CUSTOM", "CUSTOM"),
    ("targetRefs: [{kind: Service, name: x}]", "targetRefs"),
])
def test_unsupported_constructs(snippet, needle):
    res = parse_policy_text(f"apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\n"
                            f"metadata: {{name: t}}\nspec:\n  {snippet}\n")
    assert res["status"] == "UNSUPPORTED"
    assert needle in " ".join(res["reasons"])


def test_defaults_and_ignored_documents():
    res = parse_policy_text("""
apiVersion: v1
kind: ConfigMap
metadata: {name: cm}
---
apiVersion: security.istio.io/v1beta1
kind: AuthorizationPolicy
metadata: {name: allow-nothing}
---
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: audit}
spec: {action: AUDIT, rules: [{}]}
""")
    assert res["status"] == "SUCCESS"
    assert res["policies"] == [{"name": "allow-nothing", "action": "ALLOW", "rules": []}]
    assert any("ConfigMap" in w for w in res["warnings"])
    assert any("AUDIT" in w for w in res["warnings"])


def test_dry_run_left_out_by_default_and_listed():
    res = load_policy_file(DATA / "real_istio_policies" / "dry-run-allow-in.yaml")
    assert res["status"] == "SUCCESS" and res["policies"] == []
    assert res["dry_run_policies"] == ["httpbin-1"]
    assert any("not enforced" in w and "'httpbin-1'" in w for w in res["warnings"])


def test_dry_run_simulated_as_enforced():
    res = load_policy_file(DATA / "real_istio_policies" / "dry-run-allow-in.yaml", simulate_dry_run=True)
    assert res["status"] == "SUCCESS" and [p["name"] for p in res["policies"]] == ["httpbin-1"]
    assert any("AS IF ENFORCED" in w for w in res["warnings"])


def test_unsupported_fields_are_specific():
    res = load_policy_file(SCEN / "S13_unsupported_feature" / "new.yaml")
    assert res["unsupported_fields"] == ["action: CUSTOM", "source.requestPrincipals"]


@pytest.mark.parametrize("path", REAL, ids=lambda p: p.name)
def test_real_istio_policies_never_raise(path):
    res = load_policy_file(path)
    assert res["status"] in {"SUCCESS", "UNSUPPORTED", "ERROR"}
    if res["status"] == "UNSUPPORTED":
        assert res["reasons"]
