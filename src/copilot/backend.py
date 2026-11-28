"""Bounds backend interface (spec Phase 5 / Phase 12).

Tools never call the engine directly; they ask `get_backend()`. Today the only backend
is the built-in simplified engine (`bounds.compute_bounds`). Phase 12 adds an optional
adapter for the students' FYP engine, selected with BOUNDS_BACKEND=fyp in .env.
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
    """The simplified engine shipped with this project (independent unknowns, conservative)."""

    name = "builtin"

    def compute(self, old_policies, new_policies, observations):
        return compute_bounds(old_policies, new_policies, observations)


def get_backend() -> BoundsBackend:
    """Backend chosen by BOUNDS_BACKEND in the environment (default: builtin)."""
    choice = os.getenv("BOUNDS_BACKEND", "builtin").strip().lower() or "builtin"
    if choice == "builtin":
        return BuiltinBackend()
    raise ValueError(f"unknown BOUNDS_BACKEND {choice!r} (available: builtin)")
