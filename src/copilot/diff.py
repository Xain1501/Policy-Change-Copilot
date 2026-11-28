"""Semantic diff of two normalized policy sets (spec Phase 3).

Answers "WHAT changed?" (not "how many requests"). Policies are keyed by name. For a
policy present on both sides: compare the action, match identical rules first (so rule
reordering is not reported), pair the remaining rules in order and report field-level
changes, and list leftover rules as added/removed. Output includes deterministic
English `summary_lines`, so explanations never depend on the LLM inventing details.
"""
from __future__ import annotations

import json

from .policy import UNSUPPORTED_NOTE, load_policy_file, semantic_key

ENTRY_KINDS = (("from", "source"), ("to", "operation"))


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _keyed(policies: list[dict]) -> dict[str, dict]:
    """Policies by name; a repeated name gets a ' (#2)' suffix so nothing is lost."""
    out: dict[str, dict] = {}
    for p in policies:
        key, n = p["name"], 2
        while key in out:
            key, n = f"{p['name']} (#{n})", n + 1
        out[key] = p
    return out


def describe_rule(rule: dict) -> str:
    """Compact one-line description of a rule, e.g. "from principals [a] to methods [GET] paths [/x/*]"."""
    parts = []
    for list_name, _ in ENTRY_KINDS:
        entries = [" ".join(f"{f} {v}" for f, v in sorted(e.items())) or "(any)" for e in rule[list_name]]
        if entries:
            parts.append(f"{list_name} " + " OR ".join(entries))
    return " ".join(parts) if parts else "matches every request"


def _entry_changes(old_rule: dict, new_rule: dict) -> list[dict]:
    """Field-level changes between two paired rules."""
    changes = []
    for list_name, _ in ENTRY_KINDS:
        olds, news = old_rule[list_name], new_rule[list_name]
        single = len(olds) <= 1 and len(news) <= 1
        for i in range(max(len(olds), len(news))):
            o = olds[i] if i < len(olds) else {}
            n = news[i] if i < len(news) else {}
            for field in sorted(set(o) | set(n)):
                added = sorted(set(n.get(field, [])) - set(o.get(field, [])))
                removed = sorted(set(o.get(field, [])) - set(n.get(field, [])))
                if added or removed:
                    label = field if single else f"{list_name}[{i + 1}].{field}"
                    changes.append({"field": label, "added": added, "removed": removed})
    return changes


def _diff_rules(old_rules: list[dict], new_rules: list[dict]) -> tuple[list, list, list]:
    """Return (paired rule changes, rules_added, rules_removed). Rule numbers are 1-based file order."""
    old_left = list(enumerate(old_rules, 1))
    new_left = list(enumerate(new_rules, 1))
    for oi, orule in list(old_left):                      # 1) identical rules cancel out
        for pair in new_left:
            if _canon(pair[1]) == _canon(orule):
                new_left.remove(pair)
                old_left.remove((oi, orule))
                break
    changed = []
    for (oi, orule), (ni, nrule) in zip(old_left, new_left):  # 2) pair the rest in order
        changed.append({"old_rule": oi, "new_rule": ni, "changes": _entry_changes(orule, nrule)})
    k = min(len(old_left), len(new_left))
    added = [{"rule": ni, "rule_text": describe_rule(r)} for ni, r in new_left[k:]]
    removed = [{"rule": oi, "rule_text": describe_rule(r)} for oi, r in old_left[k:]]
    return changed, added, removed


def _fmt(values: list[str]) -> str:
    return "[" + ", ".join(f"'{v}'" for v in values) + "]"


def diff_policies(old_policies: list[dict], new_policies: list[dict]) -> dict:
    """Semantic diff of two normalized policy sets (from `policy.load_policy_file`)."""
    old, new = _keyed(old_policies), _keyed(new_policies)
    added = [n for n in new if n not in old]
    removed = [n for n in old if n not in new]
    lines, policy_changes = [], []

    for name in added:
        p = new[name]
        lines.append(f"Policy '{name}' ({p['action']}) added with {len(p['rules'])} rule(s).")
        for i, r in enumerate(p["rules"], 1):
            lines.append(f"  rule {i}: {describe_rule(r)}")
    for name in removed:
        p = old[name]
        lines.append(f"Policy '{name}' ({p['action']}) removed (it had {len(p['rules'])} rule(s)).")

    for name in (n for n in old if n in new):
        o, n = old[name], new[name]
        changed, r_added, r_removed = _diff_rules(o["rules"], n["rules"])
        action_change = None if o["action"] == n["action"] else {"old": o["action"], "new": n["action"]}
        if not (action_change or changed or r_added or r_removed):
            continue
        policy_changes.append({"policy": name, "action_changed": action_change, "rule_changes": changed,
                               "rules_added": r_added, "rules_removed": r_removed})
        if action_change:
            lines.append(f"Policy '{name}': action changed from {o['action']} to {n['action']}.")
        for c in changed:
            where = f"rule {c['new_rule']}" if c["old_rule"] == c["new_rule"] else \
                f"rule {c['old_rule']} (now rule {c['new_rule']})"
            for ch in c["changes"]:
                bits = []
                if ch["removed"]:
                    bits.append(f"removed {_fmt(ch['removed'])}")
                if ch["added"]:
                    bits.append(f"added {_fmt(ch['added'])}")
                lines.append(f"Policy '{name}', {where}: {ch['field']}: {', '.join(bits)}")
        for r in r_added:
            lines.append(f"Policy '{name}': rule {r['rule']} added: {r['rule_text']}")
        for r in r_removed:
            lines.append(f"Policy '{name}': rule {r['rule']} removed: {r['rule_text']}")

    equal = semantic_key(old_policies) == semantic_key(new_policies)
    if equal:
        lines = ["No semantic change: the old and new policies are equivalent "
                 "(differences in ordering or duplicates, if any, do not affect decisions)."]
    return {"status": "SUCCESS", "semantic_equal": equal, "policies_added": added,
            "policies_removed": removed, "policy_changes": policy_changes, "summary_lines": lines}


def diff_files(old_path, new_path, simulate_dry_run: bool = False) -> dict:
    """Load both files and diff them; passes through ERROR/UNSUPPORTED from parsing. Never raises."""
    old = load_policy_file(old_path, simulate_dry_run=simulate_dry_run)
    new = load_policy_file(new_path, simulate_dry_run=simulate_dry_run)
    warnings = [f"old: {w}" for w in old["warnings"]] + [f"new: {w}" for w in new["warnings"]]
    errors = [f"{side}: {r['message']}" for side, r in (("old", old), ("new", new)) if r["status"] == "ERROR"]
    if errors:
        return {"status": "ERROR", "message": "; ".join(errors), "warnings": warnings}
    if "UNSUPPORTED" in (old["status"], new["status"]):
        reasons = [f"{side}: {x}" for side, r in (("old", old), ("new", new)) for x in r.get("reasons", [])]
        fields = sorted({f for r in (old, new) for f in r.get("unsupported_fields", [])})
        return {"status": "UNSUPPORTED", "message": UNSUPPORTED_NOTE, "reasons": reasons,
                "unsupported_fields": fields, "warnings": warnings}
    result = diff_policies(old["policies"], new["policies"])
    result["warnings"] = warnings
    return result
