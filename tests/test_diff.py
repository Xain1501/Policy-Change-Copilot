"""Phase 3 tests: semantic diff."""
import json

from conftest import SCEN_DIRS

from copilot.diff import diff_files, diff_policies
from copilot.policy import parse_policy_text


def d(sid):
    s = SCEN_DIRS[sid]
    return diff_files(s / "old.yaml", s / "new.yaml")


def test_s01_paths_changed():
    r = d("S01")
    assert r["status"] == "SUCCESS" and r["semantic_equal"] is False
    ch = r["policy_changes"][0]["rule_changes"][0]["changes"]
    assert ch == [{"field": "paths", "added": ["/ledger/public/*"], "removed": ["/ledger/*"]}]
    assert r["summary_lines"] == [
        "Policy 'ledger-allow', rule 1: paths: removed ['/ledger/*'], added ['/ledger/public/*']"]


def test_s06_admin_deny_added():
    r = d("S06")
    assert r["policies_added"] == ["admin-deny"] and r["policies_removed"] == []
    assert any("admin-deny" in l and "DENY" in l and "added" in l for l in r["summary_lines"])


def test_s07_rule_removed_and_s08_rule_added():
    r7, r8 = d("S07"), d("S08")
    assert r7["policy_changes"][0]["rules_removed"][0]["rule"] == 2
    assert r7["policy_changes"][0]["rules_added"] == []
    assert r8["policy_changes"][0]["rules_added"][0]["rule"] == 2
    assert r7["policy_changes"][0]["rules_removed"][0]["rule_text"] == \
        r8["policy_changes"][0]["rules_added"][0]["rule_text"]          # S08 = S07 swapped


def test_s12_semantic_equal():
    r = d("S12")
    assert r["semantic_equal"] is True and r["policy_changes"] == []
    assert r["summary_lines"][0].startswith("No semantic change")


def test_other_scenarios_field_changes():
    def changes(sid):
        """Field-level changes of the first changed rule in scenario `sid`."""
        return d(sid)["policy_changes"][0]["rule_changes"][0]["changes"]
    assert changes("S03") == [{"field": "methods", "added": ["POST"], "removed": []}]
    assert changes("S04") == [{"field": "methods", "added": [], "removed": ["DELETE"]}]
    assert changes("S09") == [{"field": "namespaces", "added": [], "removed": ["batch"]}]
    assert changes("S10") == [{"field": "paths", "added": ["*"], "removed": ["/api/v1/*"]}]
    assert changes("S11") == [{"field": "notPaths", "added": ["/api/v1/internal/*"], "removed": []}]


def test_failures_pass_through():
    assert d("S13")["status"] == "UNSUPPORTED"
    assert d("S14")["status"] == "ERROR"


def _pols(yaml_text):
    return parse_policy_text(yaml_text)["policies"]


BASE = """apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: p}
spec:
  action: %s
  rules:
  - to: [{operation: {paths: ["/a"]}}]
  - to: [{operation: {paths: ["/b"]}}]
"""


def test_action_change_and_rule_reorder():
    allow = _pols(BASE % "ALLOW")
    deny = _pols(BASE % "DENY")
    r = diff_policies(allow, deny)
    assert r["policy_changes"][0]["action_changed"] == {"old": "ALLOW", "new": "DENY"}
    assert r["policy_changes"][0]["rule_changes"] == []           # rules themselves unchanged
    reordered = [{**allow[0], "rules": list(reversed(allow[0]["rules"]))}]
    r2 = diff_policies(allow, reordered)
    assert r2["semantic_equal"] is True and r2["policy_changes"] == []


def test_policy_removed_and_output_is_json_serializable():
    r = diff_policies(_pols(BASE % "ALLOW"), [])
    assert r["policies_removed"] == ["p"]
    json.dumps(r)
