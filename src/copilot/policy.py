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
- Dry-run policies (annotation `istio.io/dry-run: "true"`) are NOT enforced by Istio, so by
  default they are left out (with a warning). `simulate_dry_run=True` analyses them as enforced.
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
UNSUPPORTED_NOTE = (
    "These features are valid Istio AuthorizationPolicy syntax, but they are NOT supported by this analysis tool, "
    "which only models ALLOW/DENY policies using principals, namespaces, methods and paths. The policy itself may "
    "be perfectly correct. Do not edit or remove these fields just to get around this limitation - that would "
    "change what the policy does. No bounds can be computed for this policy with this tool.")


class _Issues:
    """Collects unsupported constructs: a readable reason plus the specific field name."""

    def __init__(self):
        self.reasons: list[str] = []
        self.fields: set[str] = set()

    def add(self, reason: str, field: str) -> None:
        self.reasons.append(reason)
        self.fields.add(field)


def _canon(obj) -> str:
    """Canonical JSON string, used for sorting / de-duplication / equality."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _norm_values(where: str, wrapper: str, field: str, value, issues: _Issues) -> list[str] | None:
    """Validate a pattern list and return it sorted and de-duplicated (None if empty)."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        issues.add(f"{where}: '{field}' must be a list of strings", f"{wrapper}.{field} (not a list of strings)")
        return None
    if field in ("paths", "notPaths") and any("{" in v for v in value):
        issues.add(f"{where}: '{field}' uses path templates ('{{...}}'), which are not supported",
                   f"{wrapper}.{field} (path template {{...}})")
        return None
    return sorted(set(value)) or None


def _norm_entries(where: str, entries, wrapper: str, allowed: tuple, issues: _Issues) -> list[dict]:
    """Normalize a `from` (wrapper='source') or `to` (wrapper='operation') list."""
    list_name = "from" if wrapper == "source" else "to"
    if entries is None:
        return []
    if not isinstance(entries, list):
        issues.add(f"{where}: must be a list", f"rule.{list_name} (not a list)")
        return []
    out = []
    for j, entry in enumerate(entries, 1):
        loc = f"{where}[{j}]"
        if not isinstance(entry, dict):
            issues.add(f"{loc}: must be a mapping", f"rule.{list_name}[] (not a mapping)")
            continue
        for key in entry:
            if key != wrapper:
                issues.add(f"{loc}: unsupported field '{key}'", f"{list_name}[].{key}")
        body = entry.get(wrapper) or {}
        if not isinstance(body, dict):
            issues.add(f"{loc}.{wrapper}: must be a mapping", f"{wrapper} (not a mapping)")
            continue
        norm = {}
        for field, value in body.items():
            if field not in allowed:
                issues.add(f"{loc}.{wrapper}: unsupported field '{field}'", f"{wrapper}.{field}")
                continue
            vals = _norm_values(f"{loc}.{wrapper}", wrapper, field, value, issues)
            if vals:
                norm[field] = vals
        out.append(norm)
    return [json.loads(s) for s in sorted({_canon(e) for e in out})]


def _norm_policy(doc: dict, idx: int, warnings: list[str], issues: _Issues,
                 dry_run_names: list[str], simulate_dry_run: bool) -> dict | None:
    """Normalize one AuthorizationPolicy document; returns None if it is left out."""
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    name = str(meta.get("name") or f"<unnamed-doc-{idx}>")
    here = f"policy '{name}'"
    annotations = meta.get("annotations") if isinstance(meta.get("annotations"), dict) else {}
    if str(annotations.get(DRY_RUN_ANNOTATION, "")).lower() == "true":
        dry_run_names.append(name)
        if not simulate_dry_run:
            return None        # not enforced by Istio -> no effect on decisions, not validated

    spec = doc.get("spec")
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        issues.add(f"{here}: 'spec' must be a mapping", "spec (not a mapping)")
        return None

    action = spec.get("action", "ALLOW") or "ALLOW"
    if action == "AUDIT":
        warnings.append(f"{here}: AUDIT policies do not affect ALLOW/DENY decisions; ignored")
        return None
    if action == "CUSTOM":
        issues.add(f"{here}: action CUSTOM (external authorization) is not supported", "action: CUSTOM")
    elif action not in ("ALLOW", "DENY"):
        issues.add(f"{here}: unknown action {action!r}", f"action: {action}")

    for key in spec:
        if key not in ("action", "rules") and key not in SPEC_IGNORED:
            issues.add(f"{here}: unsupported field 'spec.{key}'", f"spec.{key}")

    raw_rules = spec.get("rules")
    if raw_rules is None:
        raw_rules = []
    if not isinstance(raw_rules, list):
        issues.add(f"{here}: 'spec.rules' must be a list", "spec.rules (not a list)")
        raw_rules = []
    rules = []
    for r, rule in enumerate(raw_rules, 1):
        loc = f"{here}, rule {r}"
        if rule is None:
            rule = {}
        if not isinstance(rule, dict):
            issues.add(f"{loc}: must be a mapping", "rule (not a mapping)")
            continue
        for key in rule:
            if key not in ("from", "to"):
                issues.add(f"{loc}: unsupported field '{key}'", f"rule.{key}")
        rules.append({
            "from": _norm_entries(f"{loc} from", rule.get("from"), "source", SOURCE_FIELDS, issues),
            "to": _norm_entries(f"{loc} to", rule.get("to"), "operation", OPERATION_FIELDS, issues),
        })
    return {"name": name, "action": action, "rules": rules}


def parse_policy_text(text: str, label: str = "<text>", simulate_dry_run: bool = False) -> dict:
    """Parse YAML text (possibly multi-document). See `load_policy_file` for the result shape."""
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        return {"status": "ERROR", "message": f"YAML parse error in {label}{where}: {problem}",
                "policies": [], "warnings": [], "dry_run_policies": []}

    warnings: list[str] = []
    issues = _Issues()
    dry_run_names: list[str] = []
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
        pol = _norm_policy(doc, idx, warnings, issues, dry_run_names, simulate_dry_run)
        if pol is not None:
            policies.append(pol)

    if dry_run_names:
        names = ", ".join(f"'{n}'" for n in dry_run_names)
        if simulate_dry_run:
            warnings.append(f"dry-run policies analysed AS IF ENFORCED (simulate_dry_run=True): {names}")
        else:
            warnings.append(f"dry-run policies are not enforced by Istio and were left out of the "
                            f"decision: {names}")

    if issues.reasons:
        return {"status": "UNSUPPORTED", "message": UNSUPPORTED_NOTE, "reasons": issues.reasons,
                "unsupported_fields": sorted(issues.fields), "policies": [], "warnings": warnings,
                "dry_run_policies": dry_run_names}
    if not policies:
        warnings.append(f"no enforced AuthorizationPolicy found in {label}")
    return {"status": "SUCCESS", "policies": policies, "warnings": warnings, "dry_run_policies": dry_run_names}


def load_policy_file(path, simulate_dry_run: bool = False) -> dict:
    """Load a policy YAML file.

    Returns a dict with `status` in {SUCCESS, UNSUPPORTED, ERROR}, `policies` (normalized,
    empty unless SUCCESS), `warnings`, `dry_run_policies` (names), plus `reasons` and
    `unsupported_fields` (UNSUPPORTED) or `message` (ERROR). Never raises.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"status": "ERROR", "message": f"file not found: {p.name}", "policies": [], "warnings": [],
                "dry_run_policies": []}
    except (OSError, UnicodeDecodeError) as exc:
        return {"status": "ERROR", "message": f"cannot read {p.name}: {exc.__class__.__name__}",
                "policies": [], "warnings": [], "dry_run_policies": []}
    return parse_policy_text(text, label=p.name, simulate_dry_run=simulate_dry_run)


def canonical_rules(rules: list[dict]) -> list[dict]:
    """Rules sorted and de-duplicated (rules are OR-ed, so order and repeats do not matter)."""
    return [json.loads(s) for s in sorted({_canon(r) for r in rules})]


def semantic_key(policies: list[dict]) -> str:
    """Order-insensitive canonical form of a policy set; equal keys => identical decisions."""
    items = sorted(_canon({"name": p["name"], "action": p["action"], "rules": canonical_rules(p["rules"])})
                   for p in policies)
    return _canon(items)
