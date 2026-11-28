# PROGRESS — Policy Change Copilot

> Agent memory file. In a new session: read this file and `AGENT_INSTRUCTIONS.md` first, then resume at the first unfinished item.

## Current status
**Phase 1 DONE.** Next: Phase 2 — Evaluator & bounds (`evaluator.py`, `bounds.py`), then CHECKPOINT C2.

## Done
- Read `AGENT_INSTRUCTIONS.md` fully (416 lines), `README.md`, `data/README.md`, `requirements.txt`, `.env.example`, `.gitignore`.
- Inspected dataset layout: 14 scenarios (S01–S14) + `manifest.json`, 4 observation files, 27 real Istio policies + license. Matches Section 4.
- Environment check (2026-11-28):
  - OS: Linux Mint 22.3 (Ubuntu 24.04 base), MacBook Pro 2012
  - Python: 3.12.3 (meets 3.10+)
  - **Missing:** `git` and `python3.12-venv` (no `ensurepip`) → install in Phase 0 (needs admin password).

- **C1 answered:** Groq provider, Linux + Windows, title page TBD.
- **Phase 0 (2026-11-28):** installed git 2.43 + python3.12-venv; `git init -b main`; `.venv` with requirements (anthropic 2.14, openai 3.60, pytest 9.2, python-dotenv 1.2.4, PyYAML 6.0.4, rich 15.0); `pytest.ini` (pythonpath=src, `llm` marker skipped by default); `src/copilot/__init__.py`; `scripts/check_dataset.py` → 1000/1000/1000/60 records, 14 scenario pairs, manifest present, 27 real policies — DATASET OK. `pytest` runs (0 tests, exit 5 = "no tests collected", acceptable). VS Code auto-save enabled.

- **Phase 1 (2026-11-28):** `src/copilot/policy.py` — `load_policy_file`, `parse_policy_text`, `semantic_key`, `canonical_rules`. Tests `tests/test_policy.py`: 43 passed. Real Istio policies: 12 SUCCESS / 15 UNSUPPORTED / 0 crashes. S13 → UNSUPPORTED (names `jwt-allow`/`requestPrincipals` and `ext-authz`/CUSTOM); S14 new.yaml → ERROR with line number.
  - Design notes: rules keep file order (for "rule N" in diffs); value lists and from/to entries sorted+deduped; empty lists dropped (= absent, as in Istio); `semantic_key()` also sorts rules and policies for order-insensitive equality (S12 old/new produce identical normalized forms). AUDIT policies dropped with a warning; `istio.io/dry-run` policies analysed as enforced, with a warning. UNSUPPORTED/ERROR return `policies: []`.

## Next
1. Phase 2 — `evaluator.py` (Kleene T/F/U, matching, decision), `bounds.py` (`validate_observations`, `compute_bounds`, `analyze`); tests `test_bounds.py`, `test_reference_table.py` (must reproduce Section 5.4 table exactly). Then **CHECKPOINT C2**.

## Decisions
- **LLM provider: Groq free tier** (OpenAI-compatible) → `LLM_PROVIDER=openai_compat`, `OPENAI_BASE_URL=https://api.groq.com/openai/v1`. Model to be confirmed from the student's Groq console (must support tool calling). Free-tier rate limits matter for the Phase 10 eval (C4).

- **Platforms: Linux (this laptop) AND Windows** (a teammate). Keep everything Windows-safe: `pathlib`, no bash-only scripts, give both PowerShell/cmd and bash commands.
- `.env` pre-filled by agent with Groq settings (`llama-3.3-70b-versatile`); student pastes key into `OPENAI_API_KEY=`.

## Open questions
- Report title page: **TBD** — students will provide roll numbers, course and instructor later (needed by Phase 11).
- ~~`.env` key~~ → saved and format-checked (56-char `gsk_` key, quotes removed). Not yet tested against the API (that is Phase 4 / C3a).

## Phase checklist
- [x] C1 — environment & provider questions
- [x] Phase 0 — Setup
- [x] Phase 1 — Policy parsing
- [ ] Phase 2 — Evaluator & bounds → C2
- [ ] Phase 3 — Semantic diff
- [ ] Phase 4 — LLM adapter → C3a
- [ ] Phase 5 — Tools & sandbox
- [ ] Phase 6 — Agent loop
- [ ] Phase 7 — explain_result + verifier
- [ ] Phase 8 — demo_walkthrough
- [ ] Phase 9 — CLI → C3b
- [ ] Phase 10 — Evaluation → C4, C5
- [ ] Phase 11 — Docs & report → C6
- [ ] Phase 12 — FYP backend hook → C7
- [ ] Phase 13 — Final verification

## Commands
Activate the virtual environment first:
- Linux/macOS (bash): `source .venv/bin/activate`
- Windows (PowerShell): `.venv\Scripts\Activate.ps1`   (cmd: `.venv\Scripts\activate.bat`)

First-time setup on a new machine (e.g. the Windows teammate):
- `python -m venv .venv` then activate, then `pip install -r requirements.txt`
- copy `.env.example` → `.env` (bash: `cp .env.example .env`; Windows: `copy .env.example .env`) and fill the key

Checks:
- `python scripts/check_dataset.py`  — dataset sanity check
- `python -m pytest -q`               — run tests (LLM tests skipped by default; `-m llm` to include)
