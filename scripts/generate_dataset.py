#!/usr/bin/env python3
"""Generate the synthetic part of the Policy Change Copilot dataset.

Outputs (relative to the project root):
  data/scenarios/Sxx_<name>/old.yaml, new.yaml   (policy pairs)
  data/scenarios/manifest.json                   (ground-truth labels per scenario)
  data/observations/obs_{complete,partial,sparse}.jsonl

Deterministic (fixed seed) so everyone gets identical files.
Run:  python scripts/generate_dataset.py
"""
import json, random, pathlib, copy
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "data" / "scenarios"
OBS = ROOT / "data" / "observations"
SEED = 42

WEB = "cluster.local/ns/frontend/sa/web"
WEB2 = "cluster.local/ns/frontend/sa/web-v2"
BATCH = "cluster.local/ns/batch/sa/etl"
EXT = "cluster.local/ns/untrusted/sa/guest"


def policy(name, action="ALLOW", rules=None, app="ledger", ns="prod"):
    spec = {"selector": {"matchLabels": {"app": app}}}
    if action != "ALLOW":
        spec["action"] = action
    if rules is not None:
        spec["rules"] = rules
    return {
        "apiVersion": "security.istio.io/v1",
        "kind": "AuthorizationPolicy",
        "metadata": {"name": name, "namespace": ns},
        "spec": spec,
    }


def rule(principals=None, namespaces=None, methods=None, paths=None, not_paths=None):
    r = {}
    if principals or namespaces:
        src = {}
        if principals:
            src["principals"] = principals
        if namespaces:
            src["namespaces"] = namespaces
        r["from"] = [{"source": src}]
    if methods or paths or not_paths:
        op = {}
        if methods:
            op["methods"] = methods
        if paths:
            op["paths"] = paths
        if not_paths:
            op["notPaths"] = not_paths
        r["to"] = [{"operation": op}]
    return r


def P(name, **kw):
    return [policy(name, **kw)]


# (id, slug, title, change_type, direction, expected_status, old_docs, new_docs, notes)
SCENARIOS = [
    ("S01", "narrow_path", "Narrow ledger path scope", "path_narrowed", "narrowing", "SUCCESS",
     P("ledger-allow", rules=[rule([WEB], None, ["GET"], ["/ledger/*"])]),
     P("ledger-allow", rules=[rule([WEB], None, ["GET"], ["/ledger/public/*"])]),
     "Canonical demo scenario: /ledger/* tightened to /ledger/public/*."),
    ("S02", "widen_path", "Add wildcard sub-path for orders", "path_widened", "widening", "SUCCESS",
     P("orders-allow", rules=[rule([WEB], None, ["GET"], ["/api/orders"])]),
     P("orders-allow", rules=[rule([WEB], None, ["GET"], ["/api/orders", "/api/orders/*"])]),
     "Adds /api/orders/* so individual order reads become allowed."),
    ("S03", "add_method", "Allow POST in addition to GET", "method_added", "widening", "SUCCESS",
     P("orders-allow", rules=[rule([WEB], None, ["GET"], ["/api/orders/*"])]),
     P("orders-allow", rules=[rule([WEB], None, ["GET", "POST"], ["/api/orders/*"])]),
     "POST newly permitted."),
    ("S04", "remove_method", "Remove DELETE permission", "method_removed", "narrowing", "SUCCESS",
     P("orders-allow", rules=[rule([WEB], None, ["GET", "POST", "DELETE"], ["/api/orders/*"])]),
     P("orders-allow", rules=[rule([WEB], None, ["GET", "POST"], ["/api/orders/*"])]),
     "DELETE newly blocked."),
    ("S05", "change_principal", "Swap caller service account", "principal_changed", "mixed", "SUCCESS",
     P("ledger-allow", rules=[rule([WEB], None, ["GET"], ["/ledger/*"])]),
     P("ledger-allow", rules=[rule([WEB2], None, ["GET"], ["/ledger/*"])]),
     "web loses access, web-v2 gains access."),
    ("S06", "add_deny", "Add DENY policy for /admin/*", "deny_added", "narrowing", "SUCCESS",
     P("admin-allow", rules=[rule([WEB, BATCH], None, ["GET", "POST"], ["/admin/*", "/api/*"])]),
     P("admin-allow", rules=[rule([WEB, BATCH], None, ["GET", "POST"], ["/admin/*", "/api/*"])])
     + P("admin-deny", action="DENY", rules=[rule(None, None, None, ["/admin/*"])]),
     "A DENY policy overrides ALLOW."),
    ("S07", "remove_rule", "Remove the batch-job rule", "rule_removed", "narrowing", "SUCCESS",
     P("multi-allow", rules=[rule([WEB], None, ["GET"], ["/api/*"]), rule([BATCH], None, ["GET", "POST"], ["/batch/*"])]),
     P("multi-allow", rules=[rule([WEB], None, ["GET"], ["/api/*"])]),
     "Batch caller loses /batch/* access."),
    ("S08", "add_rule", "Add a new rule for batch jobs", "rule_added", "widening", "SUCCESS",
     P("multi-allow", rules=[rule([WEB], None, ["GET"], ["/api/*"])]),
     P("multi-allow", rules=[rule([WEB], None, ["GET"], ["/api/*"]), rule([BATCH], None, ["GET", "POST"], ["/batch/*"])]),
     "Batch caller gains /batch/* access."),
    ("S09", "namespace_restrict", "Restrict allowed namespaces", "namespace_narrowed", "narrowing", "SUCCESS",
     P("ns-allow", rules=[rule(None, ["frontend", "batch"], ["GET"], ["/api/*"])]),
     P("ns-allow", rules=[rule(None, ["frontend"], ["GET"], ["/api/*"])]),
     "batch namespace loses access."),
    ("S10", "wildcard_widen", "Widen /api/v1/* to everything", "path_widened", "widening", "SUCCESS",
     P("api-allow", rules=[rule([WEB], None, ["GET"], ["/api/v1/*"])]),
     P("api-allow", rules=[rule([WEB], None, ["GET"], ["*"])]),
     "Dramatic widening via wildcard path."),
    ("S11", "add_not_paths", "Exclude internal paths with notPaths", "not_paths_added", "narrowing", "SUCCESS",
     P("api-allow", rules=[rule([WEB], None, ["GET"], ["/api/v1/*"])]),
     P("api-allow", rules=[rule([WEB], None, ["GET"], ["/api/v1/*"], ["/api/v1/internal/*"])]),
     "Internal endpoints newly excluded."),
    ("S12", "no_semantic_change", "Reordered values, same meaning", "no_change", "none", "SUCCESS",
     P("orders-allow", rules=[rule([WEB, BATCH], None, ["GET", "POST"], ["/api/orders/*", "/api/v1/*"])]),
     P("orders-allow", rules=[rule([BATCH, WEB], None, ["POST", "GET"], ["/api/v1/*", "/api/orders/*"])]),
     "Tests that the agent reports zero impact instead of inventing one."),
    ("S13", "unsupported_feature", "Policy uses JWT / CUSTOM action", "unsupported", "unknown", "UNSUPPORTED",
     P("jwt-allow", rules=[{"from": [{"source": {"requestPrincipals": ["https://issuer.example/*"]}}]}]),
     P("jwt-allow", rules=[{"from": [{"source": {"requestPrincipals": ["https://issuer.example/*"]}}]}])
     + P("ext-authz", action="CUSTOM", rules=[rule(None, None, None, ["/admin/*"])]),
     "Out-of-scope features: engine must report UNSUPPORTED, agent must not guess."),
]


def write_scenarios():
    manifest = []
    for sid, slug, title, ctype, direction, status, old, new, notes in SCENARIOS:
        d = SCEN / f"{sid}_{slug}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "old.yaml").write_text(yaml.safe_dump_all(old, sort_keys=False))
        (d / "new.yaml").write_text(yaml.safe_dump_all(new, sort_keys=False))
        manifest.append({
            "id": sid, "folder": f"{sid}_{slug}", "title": title,
            "change_type": ctype, "expected_direction": direction,
            "expected_status": status, "notes": notes,
            "old_file": f"{sid}_{slug}/old.yaml", "new_file": f"{sid}_{slug}/new.yaml",
        })
    # S14: malformed YAML (graceful-failure test)
    d = SCEN / "S14_malformed_yaml"
    d.mkdir(parents=True, exist_ok=True)
    (d / "old.yaml").write_text(yaml.safe_dump_all(P("ledger-allow", rules=[rule([WEB], None, ["GET"], ["/ledger/*"])]), sort_keys=False))
    (d / "new.yaml").write_text("apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\nmetadata:\n  name: broken\nspec:\n  rules:\n    - to: [ {operation: {paths: [\"/x\"] }\n   bad_indent: : :\n")
    manifest.append({
        "id": "S14", "folder": "S14_malformed_yaml", "title": "Malformed new.yaml",
        "change_type": "malformed", "expected_direction": "unknown", "expected_status": "ERROR",
        "notes": "Tests graceful failure: agent must report a clear parse error, never guess.",
        "old_file": "S14_malformed_yaml/old.yaml", "new_file": "S14_malformed_yaml/new.yaml",
    })
    (SCEN / "manifest.json").write_text(json.dumps(manifest, indent=2))


PATHS = ["/ledger/1", "/ledger/42", "/ledger/public/7", "/ledger/public/99", "/api/orders", "/api/orders/5",
         "/api/orders/18", "/api/v1/users", "/api/v1/items/3", "/api/v1/internal/metrics", "/admin/panel",
         "/admin/users", "/batch/run", "/batch/status", "/health"]
METHODS = ["GET", "GET", "GET", "POST", "POST", "DELETE", "PUT"]
PRINCIPALS = [WEB, WEB, WEB2, BATCH, BATCH, EXT]
NS_OF = {WEB: "frontend", WEB2: "frontend", BATCH: "batch", EXT: "untrusted"}


def write_observations(n=1000):
    OBS.mkdir(parents=True, exist_ok=True)
    for name, miss_rate in [("complete", 0.0), ("partial", 0.15), ("sparse", 0.40)]:
        rng = random.Random(SEED)  # same underlying requests, different masking
        lines = []
        for i in range(n):
            p = rng.choice(PRINCIPALS)
            rec = {"id": i, "method": rng.choice(METHODS), "path": rng.choice(PATHS),
                   "host": "ledger.prod.svc.cluster.local", "port": 8080,
                   "source_principal": p, "source_namespace": NS_OF[p]}
            mask = random.Random(SEED + i + 1)
            for fld in ["method", "path", "source_principal", "source_namespace"]:
                if mask.random() < miss_rate:
                    rec[fld] = None
            lines.append(json.dumps(rec))
        (OBS / f"obs_{name}.jsonl").write_text("\n".join(lines) + "\n")
        if name == "complete":
            complete_lines = lines
    # obs_corrupt: tiny file with schema violations (tests the INCONSISTENT status)
    bad = []
    for i, ln in enumerate(complete_lines[:60]):
        rec = json.loads(ln)
        if i in (7, 21, 40):
            rec["method"] = 123            # wrong type
        if i in (13, 50):
            rec.pop("path")                # missing required key
        bad.append(json.dumps(rec))
    (OBS / "obs_corrupt.jsonl").write_text("\n".join(bad) + "\n")


if __name__ == "__main__":
    write_scenarios()
    write_observations()
    print("Dataset generated under", ROOT / "data")
