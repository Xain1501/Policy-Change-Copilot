"""Shared test helpers: dataset paths and a cached analyze() over every scenario/observation set."""
from functools import lru_cache
from pathlib import Path

from copilot.bounds import analyze

DATA = Path(__file__).resolve().parent.parent / "data"
SCEN_DIRS = {d.name[:3]: d for d in sorted((DATA / "scenarios").glob("S*")) if d.is_dir()}
OBS_SETS = ("complete", "partial", "sparse")
SUCCESS_IDS = [f"S{i:02d}" for i in range(1, 13)]   # S13 = UNSUPPORTED, S14 = ERROR


def obs_path(name: str) -> Path:
    return DATA / "observations" / f"obs_{name}.jsonl"


@lru_cache(maxsize=None)
def run(sid: str, obs: str) -> dict:
    """analyze() for scenario `sid` against observation set `obs` (cached across tests)."""
    d = SCEN_DIRS[sid]
    return analyze(d / "old.yaml", d / "new.yaml", obs_path(obs))
