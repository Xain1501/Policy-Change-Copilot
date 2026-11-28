"""Parse, validate and normalize Istio AuthorizationPolicy YAML (spec Section 5.1).

Only a small subset of the Istio policy language is supported. Anything outside it
makes the whole file UNSUPPORTED (with human-readable reasons) instead of being
silently dropped, because dropping a constraint would change the analysis result.

Normalized policy shape (plain dicts, JSON-serializable):
    {"name": str, "action": "ALLOW" | "DENY",
     "rules": [ {"from": [ {"principals": [...], ...} ], "to": [ {"methods": [...], ...} ]} ]}

- Value lists are sorted and de-duplicated; empty lists are dropped (Istio treats an
  empty list the same as an absent field).
- `from`/`to` entries are sorted and de-duplicated (they are OR-ed, order is irrelevant).
- Rules keep their file order so the diff can say "rule 1", "rule 2"; use
  `semantic_key()` for order-insensitive comparison.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

SUPPORTED_API_VERSIONS = {"security.istio.io/v1", "security.istio.io/v1beta1"}
SOURCE_FIELDS = ("principals", "notPrincipals", "namespaces", "notNamespaces")
OPERATION_FIELDS = ("methods", "notMethods", "paths", "notPaths")
SPEC_IGNORED = {"selector"}          # accepted but ignored (single-workload assumption)
DRY_RUN_ANNOTATION = "istio.io/dry-run"


def _canon(obj) -> str:
    """Canonical JSON string, used for sorting / de-duplication / equality."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _norm_values(where: str, field: str, value, reasons: list[str]) -> list[str] | None:
    """Validate a pattern list and return it sorted and de-duplicated (None if empty)."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        reasons.append(f"{where}: '{field}' must be a list of strings")
        return None
    if field in ("paths", "notPaths") and any("{" in v for v in value):
        reasons.append(f"{where}: '{field}' uses path templates ('{{...}}'), which are not supported")
        return None
    return sorted(set(value)) or None


def _norm_entries(where: str, entries, wrapper: str, allowed: tuple, reasons: list[str]) -> list[dict]:
    """Normalize a `from` (wrapper='source') or `to` (wrapper='operation') list."""
    if entries is None:
        return []
    if not isinstance(entries, list):
        reasons.append(f"{where}: must be a list")
        return []
    out = []
    for j, entry in enumerate(entries, 1):
        loc = f"{where}[{j}]"
        if not isinstance(entry, dict):
            reasons.append(f"{loc}: must be a mapping")
            continue
        for key in entry:
            if key != wrapper:
                reasons.append(f"{loc}: unsupported field '{key}'")
        body = entry.get(wrapper) or {}
        if not isinstance(body, dict):
            reasons.append(f"{loc}.{wrapper}: must be a mapping")
            continue
        norm = {}
        for field, value in body.items():
            if field not in allowed:
                reasons.append(f"{loc}.{wrapper}: unsupported field '{field}'")
                continue
            vals = _norm_values(f"{loc}.{wrapper}", field, value, reasons)
            if vals:
                norm[field] = vals
        out.append(norm)
    return [json.loads(s) for s in sorted({_canon(e) for e in out})]


def _norm_policy(doc: dict, idx: int, warnings: list[str], reasons: list[str]) -> dict | None:
    """Normalize one AuthorizationPolicy document; returns None if it is ignored."""
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    name = str(meta.get("name") or f"<unnamed-doc-{idx}>")
    here = f"policy '{name}'"
    annotations = meta.get("annotations") if isinstance(meta.get("annotations"), dict) else {}
    if str(annotations.get(DRY_RUN_ANNOTATION, "")).lower() == "true":
        warnings.append(f"{here}: has the '{DRY_RUN_ANNOTATION}' annotation; it is analysed as if enforced")

    spec = doc.get("spec")
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        reasons.append(f"{here}: 'spec' must be a mapping")
        return None

    action = spec.get("action", "ALLOW") or "ALLOW"
    if action == "AUDIT":
        warnings.append(f"{here}: AUDIT policies do not affect ALLOW/DENY decisions; ignored")
        return None
    if action == "CUSTOM":
        reasons.append(f"{here}: action CUSTOM (external authorization) is not supported")
    elif action not in ("ALLOW", "DENY"):
        reasons.append(f"{here}: unknown action {action!r}")

    for key in spec:
        if key not in ("action", "rules") and key not in SPEC_IGNORED:
            reasons.append(f"{here}: unsupported field 'spec.{key}'")

    raw_rules = spec.get("rules")
    if raw_rules is None:
        raw_rules = []
    if not isinstance(raw_rules, list):
        reasons.append(f"{here}: 'spec.rules' must be a list")
        raw_rules = []
    rules = []
    for r, rule in enumerate(raw_rules, 1):
        loc = f"{here}, rule {r}"
        if rule is None:
            rule = {}
        if not isinstance(rule, dict):
            reasons.append(f"{loc}: must be a mapping")
            continue
        for key in rule:
            if key not in ("from", "to"):
                reasons.append(f"{loc}: unsupported field '{key}'")
        rules.append({
            "from": _norm_entries(f"{loc} from", rule.get("from"), "source", SOURCE_FIELDS, reasons),
            "to": _norm_entries(f"{loc} to", rule.get("to"), "operation", OPERATION_FIELDS, reasons),
        })
    return {"name": name, "action": action, "rules": rules}


def parse_policy_text(text: str, label: str = "<text>") -> dict:
    """Parse YAML text (possibly multi-document). See `load_policy_file` for the result shape."""
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        return {"status": "ERROR", "message": f"YAML parse error in {label}{where}: {problem}",
                "policies": [], "warnings": []}

    warnings: list[str] = []
    reasons: list[str] = []
    policies = []
    for idx, doc in enumerate(docs, 1):
        if doc is None:
            continue
        if not isinstance(doc, dict):
            warnings.append(f"document {idx} in {label} is not a mapping; ignored")
            continue
        kind, api = doc.get("kind"), doc.get("apiVersion")
        if kind != "AuthorizationPolicy" or api not in SUPPORTED_API_VERSIONS:
            warnings.append(f"document {idx} in {label} (kind={kind!r}, apiVersion={api!r}) is not a "
                            "supported AuthorizationPolicy; ignored")
            continue
        pol = _norm_policy(doc, idx, warnings, reasons)
        if pol is not None:
            policies.append(pol)

    if reasons:
        return {"status": "UNSUPPORTED", "reasons": reasons, "policies": [], "warnings": warnings}
    if not policies:
        warnings.append(f"no analysable AuthorizationPolicy found in {label}")
    return {"status": "SUCCESS", "policies": policies, "warnings": warnings}


def load_policy_file(path) -> dict:
    """Load a policy YAML file.

    Returns a dict with `status` in {SUCCESS, UNSUPPORTED, ERROR}, `policies` (normalized,
    empty unless SUCCESS), `warnings`, plus `reasons` (UNSUPPORTED) or `message` (ERROR).
    Never raises.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"status": "ERROR", "message": f"file not found: {p.name}", "policies": [], "warnings": []}
    except (OSError, UnicodeDecodeError) as exc:
        return {"status": "ERROR", "message": f"cannot read {p.name}: {exc.__class__.__name__}",
                "policies": [], "warnings": []}
    return parse_policy_text(text, label=p.name)


def canonical_rules(rules: list[dict]) -> list[dict]:
    """Rules sorted and de-duplicated (rules are OR-ed, so order and repeats do not matter)."""
    return [json.loads(s) for s in sorted({_canon(r) for r in rules})]


def semantic_key(policies: list[dict]) -> str:
    """Order-insensitive canonical form of a policy set; equal keys => identical decisions."""
    items = sorted(_canon({"name": p["name"], "action": p["action"], "rules": canonical_rules(p["rules"])})
                   for p in policies)
    return _canon(items)
