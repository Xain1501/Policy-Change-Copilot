# Policy Change Copilot

A chat agent that answers natural-language questions about a change to an Istio `AuthorizationPolicy`
(old vs new YAML). It **decides itself which analysis tools to call**, then explains the results in plain
English. Every number it reports comes from a tool — never from the model's imagination — and a final-answer
guard enforces that.

A standalone course project for *Agentic AI*. Its analysis engine — built in this project — computes
conservative lower/upper bounds on how many recorded HTTP requests would flip ALLOW↔DENY under a policy change
when some request fields are missing; the agent decides when to use it and explains the results.

> Report: [`docs/REPORT.md`](docs/REPORT.md) · Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) ·
> Viva Q&A: [`docs/VIVA_NOTES.md`](docs/VIVA_NOTES.md) · Prompt iterations: [`docs/PROMPT_ITERATIONS.md`](docs/PROMPT_ITERATIONS.md)

## 1. Install

Requires Python 3.10+.

| Step | Linux / macOS (bash) | Windows (PowerShell) |
|---|---|---|
| Create venv | `python3 -m venv .venv` | `python -m venv .venv` |
| Activate | `source .venv/bin/activate` | `.venv\Scripts\Activate.ps1` (cmd: `.venv\Scripts\activate.bat`) |
| Install deps | `pip install -r requirements.txt` | `pip install -r requirements.txt` |
| Install package | `pip install -e .` | `pip install -e .` |

## 2. Configure the LLM (`.env`)

Copy the template and fill in **one** provider. `.env` is git-ignored — never commit it or paste the key anywhere.

```
cp .env.example .env        # Windows: copy .env.example .env
```

We use Groq's free tier (OpenAI-compatible):

```
LLM_PROVIDER=openai_compat
OPENAI_BASE_URL=https://api.groq.com/openai/v1
OPENAI_API_KEY=<your Groq key>
LLM_MODEL=openai/gpt-oss-20b
```

Anthropic is also supported (`LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, `LLM_MODEL`). Check the setup with
`python -m copilot.llm` (3 small API calls).

**Free-tier limits we measured (Groq, gpt-oss-20b):** 8,000 tokens/minute, 1,000 requests/day,
200,000 tokens/day. One full evaluation run uses ≈ 100k tokens.

## 3. Chat

```
python -m copilot.cli
```

Try: `What changed in S01?` · `How many requests does S10 affect with the sparse logs, and is it risky?` ·
`Walk me through the demo.`

Commands: `/trace on|off` (show each tool call and its status), `/scenarios` (IDs and titles), `/reset`,
`/help`, `/quit`. Each answer shows its latency, and how much of it was spent waiting for the provider's rate limit.

## 4. Tests

```
python -m pytest -q            # offline; never calls the LLM
python -m pytest -q -m llm     # the few tests that call the real LLM (uses quota)
```

## 5. Evaluation

```
python eval/run_eval.py --only Q01,Q06,Q16          # cheap smoke subset
python eval/run_eval.py --label rep1                # full 20-query run (~100k tokens)
python eval/run_eval.py --queries eval/heldout_queries.yaml --label heldout   # held-out set
python eval/run_eval.py --score-rubric docs/rubric_sheet_v5.csv              # after manual scoring
python eval/run_eval.py --rescore eval/results/runs/<run folder>             # re-apply metric checks
```

Outputs go to `eval/results/` (git-ignored); the evidence we keep is in `eval/results/final/`. `--tpm 8000`
(default) paces queries for the provider's tokens-per-minute limit; the harness stops and saves if a daily
limit is reached.

## 6. Repository map

```
src/copilot/
  policy.py     parse + validate + normalize AuthorizationPolicy YAML (supported subset; UNSUPPORTED/ERROR)
  evaluator.py  three-valued (Kleene) evaluation of ALLOW/DENY policy sets for one request
  bounds.py     observation validation + [lower, upper] bounds engine + analyze()
  diff.py       semantic diff with deterministic summary lines
  backend.py    BoundsBackend interface: builtin engine + ExternalBackend extension point (BOUNDS_BACKEND)
  sandbox.py    path allow-list for tools (blocks manifest.json, .env, traversal, symlinks)
  llm.py        provider-agnostic LLM adapter (Anthropic / OpenAI-compatible), retries, usage
  tools.py      the 6 tools + JSON schemas + registry
  explain.py    explain_result: LLM explanation + number verifier + template fallback
  demo.py       scripted demo (S01 sparse -> partial -> complete)
  agent.py      agent loop, system prompt, final-answer number guard, tracing
  cli.py        rich chat CLI
tests/          pytest suite (offline)
eval/           test_queries.yaml (20), heldout_queries.yaml (10), run_eval.py, results/final/
data/           dataset (provided; do not modify) - see data/README.md
docs/           REPORT, ARCHITECTURE, VIVA_NOTES, PROMPT_ITERATIONS, rubric sheets
scripts/        generate_dataset.py (provided), check_dataset.py
```

## 7. Dataset and licence note

`data/real_istio_policies/` contains test policies copied unmodified from the Istio project
(github.com/istio/istio, commit `84536798df400089b28d468802dbb3882bb44b44`), Apache License 2.0 — see
`data/real_istio_policies/LICENSE-Apache-2.0.txt`. All other data is synthetic (fixed seed 42).
