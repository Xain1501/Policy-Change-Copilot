"""Safe path resolution for tools (spec Section 7.5).

Every path a tool touches goes through `resolve()`. Only files inside these folders
are allowed:
    data/scenarios/<Sxx_*>/      (policy pairs - NOT data/scenarios/manifest.json)
    data/observations/
    data/real_istio_policies/
Everything else is rejected: the ground-truth manifest, .env, `..` traversal, absolute
paths elsewhere, symlinks that point outside, and unexpected file types. This protects
secrets and keeps the evaluation honest (the agent can never peek at the answers).
"""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ALLOWED_SUFFIXES = {".yaml", ".yml", ".jsonl"}
BLOCKED_NAMES = {"manifest.json", ".env"}
NOT_ALLOWED = {"status": "ERROR", "message": "path not allowed"}


def _allowed_dirs(root: Path) -> list[Path]:
    data = root / "data"
    scen = sorted(p.resolve() for p in (data / "scenarios").glob("S*") if p.is_dir())
    return scen + [(data / "observations").resolve(), (data / "real_istio_policies").resolve()]


def resolve(path, root: Path | None = None) -> Path | None:
    """Return the absolute, symlink-free path if it is allowed, otherwise None.

    Relative paths are interpreted from the project root. The file need not exist
    (a missing file is reported later as ERROR "file not found").
    """
    root = (root or PROJECT_ROOT).resolve()
    if not isinstance(path, (str, Path)) or not str(path).strip():
        return None
    raw = Path(str(path).strip())
    if ".." in raw.parts or raw.name in BLOCKED_NAMES:
        return None
    candidate = raw if raw.is_absolute() else root / raw
    try:
        real = candidate.resolve()                 # follows symlinks
    except (OSError, RuntimeError):
        return None
    if real.name in BLOCKED_NAMES or real.suffix.lower() not in ALLOWED_SUFFIXES:
        return None
    if any(real.parent == d for d in _allowed_dirs(root)):
        return real
    return None
