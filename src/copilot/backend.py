"""Bounds backend interface: a pluggable engine behind compute_bounds.

Tools never call the engine directly; they ask `get_backend()`. The default is this project's
own engine (`bounds.compute_bounds`). `ExternalBackend` is an extension point for plugging in a
different bounds engine (for example a tighter one) without changing the agent, tools or
evaluation; select it with BOUNDS_BACKEND=external in .env.
"""
from __future__ import annotations

import os
from typing import Protocol

from .bounds import compute_bounds


class BoundsBackend(Protocol):
    """Anything that turns (old policies, new policies, observations) into a bounds result dict."""

    name: str

    def compute(self, old_policies: list[dict], new_policies: list[dict], observations: list[dict]) -> dict:
        """Return the spec 5.4 result: status, lower, upper, total, definite_newly_denied, ..."""
        ...


class BuiltinBackend:
    """This project's engine (three-valued evaluation, independent unknowns, conservative)."""

    name = "builtin"

    def compute(self, old_policies, new_policies, observations):
        return compute_bounds(old_policies, new_policies, observations)


REQUIRED_RESULT_KEYS = ("status", "lower", "upper", "total", "definite_newly_denied", "definite_newly_allowed",
                        "possible_count", "unchanged_known", "lower_pct", "upper_pct")


class ExternalBackend:
    """Extension point for another bounds engine. NOT WIRED: raises NotImplementedError until implemented.

    How to plug an engine in (keep this class thin - the real logic lives in the external engine):

    1. Import the external engine inside `compute` (so the project still runs without it installed).
    2. Inputs you receive (already validated by this project - the engine never sees raw YAML):
       - `old_policies`, `new_policies`: lists of normalized policies, each
         {"name": str, "action": "ALLOW"|"DENY",
          "rules": [{"from": [{"principals"|"notPrincipals"|"namespaces"|"notNamespaces": [str, ...]}],
                     "to":   [{"methods"|"notMethods"|"paths"|"notPaths": [str, ...]}]}]}
         (value lists sorted/de-duplicated; dry-run policies already removed unless simulated).
       - `observations`: list of records {"id", "method", "path", "source_principal", "source_namespace", ...}
         where any of the four fields may be None (= unknown).
       Convert these to the engine's own input types here.
    3. Return a dict with at least REQUIRED_RESULT_KEYS and "status": "SUCCESS", using the SAME meaning as
       spec Section 5.4: lower = requests whose decision definitely flips, upper = lower + requests that may
       flip; *_pct = percent of total rounded to 1 decimal. An engine may be tighter (smaller upper) than the
       builtin one, but it must stay sound: lower <= true count <= upper.
    4. Map engine failures to {"status": "ERROR", "message": ...} instead of raising.
    5. Contract test (tests/test_tools.py::test_external_backend_contract): on obs_complete (no unknowns) the
       external and builtin engines must agree exactly for S01-S12.
    Select it with BOUNDS_BACKEND=external in .env.
    """

    name = "external"

    def compute(self, old_policies, new_policies, observations):
        raise NotImplementedError(
            "No external bounds engine is wired: implement ExternalBackend.compute in src/copilot/backend.py "
            "(see its docstring), or set BOUNDS_BACKEND=builtin.")


def get_backend() -> BoundsBackend:
    """Backend chosen by BOUNDS_BACKEND in the environment (default: builtin)."""
    choice = os.getenv("BOUNDS_BACKEND", "builtin").strip().lower() or "builtin"
    if choice == "builtin":
        return BuiltinBackend()
    if choice == "external":
        return ExternalBackend()
    raise ValueError(f"unknown BOUNDS_BACKEND {choice!r} (available: builtin, external)")
