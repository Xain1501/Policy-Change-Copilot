"""Three-valued evaluation of ALLOW/DENY policy sets against one request (spec 5.2-5.3).

Truth values (Kleene logic): T = True, F = False, U = None (unknown, because a request
field is missing). A missing field can make a match result unknown, and unknown
propagates up to the final decision as "UNKNOWN".
"""
from __future__ import annotations

from typing import Iterable, Optional

T, F, U = True, False, None
Tri = Optional[bool]

# Which request field each policy field is checked against.
FIELD_TO_REQUEST = {
    "principals": "source_principal", "notPrincipals": "source_principal",
    "namespaces": "source_namespace", "notNamespaces": "source_namespace",
    "methods": "method", "notMethods": "method",
    "paths": "path", "notPaths": "path",
}


def k_and(values: Iterable[Tri]) -> Tri:
    """Kleene AND: any F -> F; else any U -> U; else T (empty -> T)."""
    vals = list(values)
    if F in vals:
        return F
    return U if U in vals else T


def k_or(values: Iterable[Tri]) -> Tri:
    """Kleene OR: any T -> T; else any U -> U; else F (empty -> F)."""
    vals = list(values)
    if T in vals:
        return T
    return U if U in vals else F


def k_not(value: Tri) -> Tri:
    """Kleene NOT: swaps T/F, keeps U."""
    return U if value is U else (not value)


def match(pattern: str, value: str) -> bool:
    """Istio-style string match: '*', 'prefix*', '*suffix', or exact (case-sensitive)."""
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return value.startswith(pattern[:-1])
    if pattern.startswith("*"):
        return value.endswith(pattern[1:])
    return value == pattern


def field_predicate(field: str, patterns: list[str], request: dict) -> Tri:
    """Evaluate one policy field (e.g. `paths` or `notPaths`) against the request."""
    x = request.get(FIELD_TO_REQUEST[field])
    if x is None:
        return U
    if field.startswith("not"):
        return k_and(not match(p, x) for p in patterns)
    return k_or(match(p, x) for p in patterns)


def entry_match(entry: dict, request: dict) -> Tri:
    """A `source` or `operation` entry: AND of its fields (empty entry -> T)."""
    return k_and(field_predicate(f, pats, request) for f, pats in entry.items())


def rule_match(rule: dict, request: dict) -> Tri:
    """A rule matches if its `from` AND `to` match; an absent/empty list counts as T."""
    from_m = k_or(entry_match(e, request) for e in rule["from"]) if rule["from"] else T
    to_m = k_or(entry_match(e, request) for e in rule["to"]) if rule["to"] else T
    return k_and([from_m, to_m])


def policy_match(policy: dict, request: dict) -> Tri:
    """A policy matches if any rule matches (no rules -> F, i.e. matches nothing)."""
    return k_or(rule_match(r, request) for r in policy["rules"])


def decide(policies: list[dict], request: dict) -> str:
    """Istio decision order: DENY wins; then, if any ALLOW policy exists, one must match.

    Returns "ALLOW", "DENY" or "UNKNOWN".
    """
    deny_hit = k_or(policy_match(p, request) for p in policies if p["action"] == "DENY")
    allows = [p for p in policies if p["action"] == "ALLOW"]
    allow_ok = k_or(policy_match(p, request) for p in allows) if allows else T
    final = k_and([k_not(deny_hit), allow_ok])
    return {T: "ALLOW", F: "DENY", U: "UNKNOWN"}[final]
