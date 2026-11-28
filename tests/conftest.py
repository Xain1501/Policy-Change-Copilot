"""Shared test helpers: dataset paths and a cached analyze() over every scenario/observation set."""
from functools import lru_cache
from pathlib import Path

import pytest

import copilot.explain
from copilot.bounds import analyze


@pytest.fixture(autouse=True)
def _no_real_llm_in_offline_tests(request, monkeypatch):
    """Offline tests must never call the real LLM: explain_result then uses its template.
    Tests marked @pytest.mark.llm are left alone."""
    if "llm" not in request.keywords:
        monkeypatch.setattr(copilot.explain, "_default_llm", lambda: None)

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
