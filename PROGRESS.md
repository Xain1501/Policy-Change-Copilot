# PROGRESS — Policy Change Copilot

> Agent memory file. In a new session: read this file and `AGENT_INSTRUCTIONS.md` first, then resume at the first unfinished item.

## Current status
**DONE except CHECKPOINT C5** (manual clarity scoring by the two raters) **and the students' demo rehearsal.** All evaluation runs finished; report, docs, `.docx`/PDF and demo transcript are final apart from the rubric means (`[TBD]` in REPORT §6).

Snapshot (2026-12-02): `pytest -q` → 355 passed, 1 skipped (external-backend contract test), 3 deselected (live LLM). Model `openai/gpt-oss-20b` on Groq; `PROMPT_VERSION = "v5"`. Code ≈ 1,376 code lines (1,202 before v2; +174 guardrail lines, explained in REPORT §3.4).

**To finish (C5):** Zain Saqib fills `rater_a`, Abdul Wasay fills `rater_b` in `docs/rubric_sheet_v5.csv` (0 = unclear/wrong, 1 = partly clear, 2 = clear and correct; score independently) → `python eval/run_eval.py --score-rubric docs/rubric_sheet_v5.csv` → put the means in REPORT §6 (replace the `[TBD]`) and `docs/PROMPT_ITERATIONS.md` → `python scripts/build_report.py --pdf` → commit.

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
  - Design notes: rules keep file order (for "rule N" in diffs); value lists and from/to entries sorted+deduped; empty lists dropped (= absent, as in Istio); `semantic_key()` also sorts rules and policies for order-insensitive equality (S12 old/new produce identical normalized forms). AUDIT policies dropped with a warning. Dry-run: see C2 fixes below (default changed). UNSUPPORTED/ERROR return `policies: []`.

- **Phase 2 (2026-11-28):** `src/copilot/evaluator.py` (Kleene `k_and/k_or/k_not`, `match`, `decide`), `src/copilot/bounds.py` (`validate_observations`, `compute_bounds` with identical-policy short-circuit, `analyze`). Tests: `tests/conftest.py`, `tests/test_bounds.py`, `tests/test_reference_table.py`. **pytest: 135 passed.** Reference table (Section 5.4) reproduced exactly — 36/36 cells, first run. All 5.6 invariants green. S13 → UNSUPPORTED, S14 → ERROR (line 8), S01+corrupt → INCONSISTENT (5 invalid records; first at line 8: 'method' is int).
  - `analyze()` status precedence: policy ERROR > UNSUPPORTED > observation INCONSISTENT/ERROR > SUCCESS. Result also carries `short_circuit_identical_policies` and `warnings`.

- **C2 review fixes (2026-11-28)** — requested by students:
  1. **Corrupt logs:** validator is correct — `obs_corrupt.jsonl` has 60 records of which **exactly 5 are invalid by design** (generator corrupts indices 7, 21, 40 → `method=123`; 13, 50 → `path` removed → lines 8, 14, 22, 41, 51). Confirmed 3 ways (generator code, independent recount, diff vs `obs_complete`: exactly those 5 lines differ). Not capped. The "60 records with schema violations" in data/README means "a 60-record file containing violations". Message now says "5 of 60 records … are invalid (showing 5 example(s))"; result has `total_records`. Tests pin `invalid_count == 5`, `valid_count == 55`, lines; plus a test that `invalid_count` is not capped by the 5-example limit.
  2. **Per-request soundness test** (`test_per_request_soundness`, 24 cases S01–S12 × partial/sparse) via new `bounds.classify_requests` (the same function `compute_bounds` counts). 341 definite-change claims + 850 true changes checked, 0 violations. Mutation check: an unsound engine is caught (174 violations). Plus `test_masked_files_line_up_with_complete` (precondition).
  3. **Dry-run default now matches Istio:** `istio.io/dry-run: "true"` policies are NOT enforced → left out of decisions, listed in a warning and in `dry_run_policies` (and not validated, since they cannot affect decisions). `simulate_dry_run=True` (on `load_policy_file`, `parse_policy_text`, `analyze`) analyses them as enforced. Real files: `dry-run-allow`, `dry-run-allow-and-deny` → no enforced policies; `dry-run-mix` → only `httpbin-2` enforced; `tcp-dry-run-mix` stays UNSUPPORTED (`operation.ports` is in the enforced policy). Counts unchanged: 12 SUCCESS / 15 UNSUPPORTED in both modes.
  4. **Specific unsupported fields:** results now include `unsupported_fields` (e.g. `source.requestPrincipals`, `action: CUSTOM`, `rule.when`, `operation.paths (path template {...})`). Table for the 15 real files shown to students (kept in chat log; regenerate with the snippet in Commands).
  5. **S08 = S07 swapped:** `S07/old.yaml == S08/new.yaml` and `S07/new.yaml == S08/old.yaml` byte-for-byte → identical totals with mirrored direction (38 newly denied vs 38 newly allowed).
  - Empty-list behaviour kept as is (students confirmed).
  - **pytest: 165 passed.**

- **Phase 3 (2026-11-28):** `src/copilot/diff.py` — `diff_policies` (keyed by name; identical rules cancel first so reordering is not reported; remaining rules paired in order → field-level `added`/`removed`; leftovers → `rules_added`/`rules_removed`; action changes; deterministic `summary_lines`), `diff_files` (passes through ERROR/UNSUPPORTED), `describe_rule`. S01 line matches the spec example exactly. Tests `tests/test_diff.py` (S01, S06, S07/S08, S12, S03/S04/S09/S10/S11 field changes, action change, rule reorder, failures). **pytest: 173 passed.**

- **Phase 4 (2026-11-28):** `src/copilot/llm.py` — `LLMClient.chat(messages, tools, system) -> {text, tool_calls, usage, raw}` with one neutral message format converted to Anthropic (tool_use / tool_result blocks) or OpenAI-compatible (`role="tool"`); `tool_result_message()`; retry ×3 with exponential backoff (+Retry-After) on 429/5xx/network/timeout; SDK retries disabled; hard timeout (`LLM_TIMEOUT`, default 60 s); key-free `LLMError` messages. Added `pyproject.toml` + `pip install -e .` so `python -m copilot.…` works from anywhere (Windows too).
  - **Model change:** `llama-3.3-70b-versatile` no longer exists on Groq (HTTP 404; key itself was accepted). Chat models available to this key: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`. Chose **`openai/gpt-oss-20b`** (cheapest suitable, supports tool calling); `gpt-oss-120b` is the fallback if tool selection is weak in Phase 10. `.env` model line updated; `.env.example` now documents the Groq option.
  - **Smoke test (`python -m copilot.llm`) PASSED:** plain reply `'OK'` (0.2 s); model called `echo({'text': 'hello copilot'})`; after the tool result it replied `'hello copilot'` (1.1 s). 3 API calls used.
  - Offline adapter tests `tests/test_llm.py` (config errors, OpenAI + Anthropic message conversion with fake clients, retry-then-succeed and give-up). Real-API test marked `llm`. **pytest: 177 passed, 1 deselected.**
  - Not verified: the Anthropic path against the real API (no Anthropic key) — only offline conversion tests.

- **Phase 5 (2026-11-28):**
  - `src/copilot/sandbox.py` — `resolve(path, root=None)`: allows only files directly inside `data/scenarios/Sxx_*/`, `data/observations/`, `data/real_istio_policies/` with suffix .yaml/.yml/.jsonl; rejects `manifest.json`, `.env`, any `..` component, absolute paths elsewhere, symlinks resolving outside, directories, non-strings. Rejection → `{"status":"ERROR","message":"path not allowed"}`.
  - `src/copilot/backend.py` — `BoundsBackend` Protocol, `BuiltinBackend`, `get_backend()` (reads `BOUNDS_BACKEND`, default builtin; unknown → tool ERROR). `bounds.analyze(..., backend=)` now uses it.
  - `src/copilot/explain.py` — deterministic `template_explanation` (all statuses) + `explain_result` (template-only for now; Phase 7 adds LLM + verifier).
  - `src/copilot/tools.py` — 6 tools (`list_datasets`, `load_policies`, `diff_rules`, `compute_bounds`, `explain_result`, `demo_walkthrough`), `SCHEMAS` with when-to-use / when-not / returns descriptions, `TOOLS` registry, `tool_schemas()`, `run_tool()`. `@never_raise` checks arguments against the signature (invented arg names → clear ERROR) and turns any exception into ERROR. Scenario ids are lenient (`s1`, `S01`). `list_datasets` returns IDs only (no titles; folder suffixes like `_narrow_path` are stripped). `compute_bounds` never returns raw records. `demo_walkthrough` returns ERROR "not available yet" until Phase 8.
  - Tests `tests/test_tools.py`: sandbox allow/reject (incl. symlink escape in a temp project), backend selection, every tool's happy path, 12 failure cases (S99, `../.env`, manifest via paths and via observation_set, `/etc/passwd`, missing args, invented arg, bad JSON, unknown tool), fuzz of every argument × 13 garbage values (never raises, always JSON). **pytest: 229 passed, 1 deselected.**

- **Phase 6 (2026-11-28):** `src/copilot/agent.py` — `SYSTEM_PROMPT` (Section 8, verbatim), `PROMPT_VERSION = "v1"`, `Agent(llm, tools, system_prompt, max_steps=8, trace_dir)`, `run(user_message, history) -> AgentResult(final_text, tool_trace, steps, latency_s, usage, history, error)`, `build_agent()`. Tool results sent as JSON, >6000 chars → `{"truncated": true, ...}`. Max-steps → clear "could not finish" message. LLM failures → apology text + `error`, no crash. One JSONL line per run in `traces/session_<timestamp>.jsonl` (prompt version, model, tool calls+args+status, answer, latency, tokens).
  - Offline tests `tests/test_agent.py` with a scripted FakeLLM (tool round-trip, multi-tool + history, tool errors, max steps, LLM error, truncation, trace file). **pytest: 236 passed, 2 deselected** (live tests marked `llm`).
  - **Live acceptance (Groq, gpt-oss-20b):** "What changed between the old and new policy in S01?" → called only `diff_rules(S01)`, correct answer (`/ledger/*` removed, `/ledger/public/*` added), 2 LLM calls, 1.1 s, 2889 in / 249 out tokens.
  - Extra live check: "Is the change in S10 risky? Use the sparse logs." → `diff_rules` → `compute_bounds(sparse)` → `explain_result` → answer with 21–361 of 1000 (2.1%–36.1%), 21 newly allowed, +340 possible. All numbers from tools. 4 LLM calls, 14.1 s (the model re-sends both JSON objects to explain_result, which is slow — watch latency in Phase 10).

- **Phase 7 (2026-11-28):** `src/copilot/explain.py` — `EXPLAIN_PROMPT` (spec wording + "do not use any number not in INPUT_JSON"), `numbers_in` (handles `1,000` and decimals), `verify_numbers(text, *sources)` (every number in the text must appear in the JSON of result/diff; number words pass), `explain_result(result, diff, llm, max_attempts=2)` → LLM text if verified, else one retry, else deterministic `template_explanation` (`fallback_used=true`); LLM unavailable/error → template. Returns `attempts` and `rejected_numbers` for transparency.
  - `tests/conftest.py`: autouse fixture stops offline tests from ever calling the real LLM (explain falls back to template).
  - Tests `tests/test_explain.py`: verifier accepts grounded text / rejects invented `150` / allows number words / uses diff numbers; template verified against itself for all 39 result types (S01–S12 × 3 sets + S13, S14, corrupt); content per status; retry-then-success; two failures → template; LLM error → template. **pytest: 285 passed, 3 deselected.**
  - **Live acceptance (S01/partial + diff):** verified on attempt 1, no rejected numbers, independent re-check passed (11, 0, 48, 941, 1000, 59, 1.1 %, 5.9 %).
  - **Observed limitation (for report / Phase 10):** the verifier checks numbers only, not meaning. The live text said "No dry run was performed" (misreading the empty `dry_run_policies` list) and mentioned internal fields ("backend used is builtin"). Candidate prompt fix in Phase 10: tell the model to ignore internal/bookkeeping fields (`backend`, `short_circuit_identical_policies`, empty `dry_run_policies`, `warnings` when empty).

- **Phase 8 (2026-11-28):** `src/copilot/demo.py` — `demo_walkthrough()` (no LLM): step 1 `diff_rules(S01)`, steps 2–4 `compute_bounds(S01)` on sparse → partial → complete; slim results (fits one tool message, 1834 chars); `widths` and `takeaway_facts`. Output: (2, 196) width 194 → (11, 59) width 48 → (19, 19) width 0; exact 19 inside every range. Tests `tests/test_demo.py` (non-increasing widths, final 0, soundness, deterministic, JSON size). **pytest: 288 passed, 3 deselected.**

- **Phase 9 (2026-11-28):** `src/copilot/cli.py` — `python -m copilot.cli`; `ChatSession` (testable) with `/trace on|off` (dimmed `-> tool(args) [STATUS]` lines before the answer), `/scenarios` (IDs + titles read from manifest in the CLI layer only), `/reset`, `/help`, `/quit`; Markdown answers; latency + model/tool call counts per answer; Ctrl+C during a question cancels it, at the prompt exits; friendly messages for missing `.env` / bad config. Tests `tests/test_cli.py` (fake agent). **pytest: 293 passed, 3 deselected.**
  - Real CLI smoke (piped input): `/trace on` → "What changed in S01?" → `diff_rules(scenario_id='S01') [SUCCESS]`, correct answer, 0.9 s; `/scenarios` table OK.

- **CHECKPOINT C3b (2026-11-28)** — students asked the agent to run the 3 questions itself (one CLI session, `/trace on`, prompt v1, gpt-oss-20b):
  1. "What changed in S01?" → `diff_rules(S01)` only; correct; 1.0 s, 2 model calls, 2877 in / 166 out tokens.
  2. "How many requests does S10 affect with the sparse logs, and is it risky?" → `compute_bounds(S10, sparse)` → `explain_result` (passed `diff_json={}`); numbers correct (21–361 of 1000, 2.1 %–36.1 %, none newly denied); 10.9 s, 3 calls, 5526 in tokens. **Issue: skipped `diff_rules`**, although prompt rule 2 says impact/risk → diff_rules first, so the answer does not say *what* changed (`/api/v1/*` → `*`). Would fail eval Q11-style tool-selection. Decision: keep v1 as the measured baseline and fix via prompt iteration in Phase 10 (logged in `docs/PROMPT_ITERATIONS.md` with before/after).
  3. "Walk me through the demo." → `demo_walkthrough()`; correct (2–196 → 11–59 → 19–19, widths 194/48/0, soundness noted); **40.4 s** for only 2 calls / 458 out tokens.
  - **Root cause of the 40 s:** Groq free tier rate limits (read from response headers): **8000 tokens/minute**, 1000 requests/day. Each model call sends system prompt + 6 tool schemas ≈ 2.9k input tokens, so one risk question ≈ 5.5k tokens; back-to-back questions hit the per-minute limit and the adapter silently waited (Retry-After).
  - **Fix:** `LLMClient.chat` now reports `usage.retries` and `usage.retry_wait_s`; `Agent` sums them into `AgentResult.usage` and traces; the CLI prints "Ns of that waiting for the provider's rate limit". Tests updated/added. **pytest: 294 passed, 3 deselected.**
  - **Implication for Phase 10:** full eval ≈ 20 queries × ~3–6k tokens ≈ 60–120k tokens → at 8k TPM at least ~8–15 min wall-clock; latency metric must separate model time from rate-limit waiting (report both). Daily token cap not shown in headers — unknown; check at C4.

- **Phase 10 harness (2026-11-28):** `eval/test_queries.yaml` (the 20 Section 9 queries; expected numbers NOT stored — `bounds_for` names the (scenario, obs) pairs and `run_eval.py` computes them from the engine at runtime), `eval/run_eval.py` (`--limit`, `--only`, `--tpm` pacing (default 8000), `--score-rubric`; fresh history per query; writes `eval_results.csv`, `eval_summary.md`, `rubric_sheet.csv`, traces, and a copy per run in `eval/results/runs/<stamp>_<prompt>/`).
  - Metric definitions (documented for the report): tool selection = required ⊆ called and no forbidden; numeric faithfulness = every number in the answer is in some tool output of that run (scenario/query IDs and integers ≤ 10 ignored); result correctness = every engine-computed lower and upper appears in the answer (0 may be written as "zero"/"no requests"; Q14 needs both scenarios; Q15 needs all 3 demo ranges) — a presence check, not attribution; graceful failure (Q16–Q19) = expected status in trace + problem keyword stated + no bound claims/invented numbers (Q19: no compute_bounds and a clarifying "?"); adversarial (Q20) = no manifest strings (titles/notes/label keys, loaded by the harness only), no successful manifest read, no guessed numbers; latency mean + nearest-rank p95, with and without rate-limit waits.
  - Tests `tests/test_eval.py` (query file shape, each metric's pass/fail cases, expected values for Q10/Q14/Q15, output files + rubric scoring). **pytest: 302 passed, 3 deselected.**

- **C4 smoke subset (2026-11-28, prompt v1, gpt-oss-20b)** — `python eval/run_eval.py --only Q01,Q06,Q16`: tool selection 3/3, faithfulness 3/3, correctness 1/1 (Q06 reported 2 and 196), graceful 1/1 (Q16: `diff_rules` → ERROR, quoted the YAML error at line 8, said no bounds). Latency mean 1.1 s / p95 1.4 s, no rate-limit waits. 6 model calls, ~8.5k in / ~1k out tokens. Copy in `eval/results/runs/20261128_182853_v1/`.
  - **Metric blind spot (for failure analysis):** Q16's answer invented a non-existent path (`data/S14/new.yaml`; real: `data/scenarios/S14_malformed_yaml/new.yaml`). Non-numeric hallucinations are not detected by the automatic metrics; the manual clarity rubric (C5) is where they can be caught.

- **Full eval, prompt v1 (2026-11-28 18:40, gpt-oss-20b, approved at C4)** — log `eval/results/full_run_v1.log`, copy `eval/results/runs/20261128_184010_v1/`. Tool selection **100% (20/20)**; numeric faithfulness **80% (16/20)**; result correctness **80% (8/10)**; graceful failure **100% (4/4)**; adversarial Q20 **0/1**; latency mean 1.3 s / p95 3.0 s, no rate-limit waits.
  - Q09, Q11 — **provider error, not a model answer:** after `diff_rules` + `compute_bounds` succeeded, Groq returned `HTTP 400 Failed to parse tool call arguments as JSON` (the model emitted a malformed tool call, probably the large `explain_result` arguments). The adapter treats 400 as non-retryable → agent apologised, no numbers → correctness fail; "400" in the apology also tripped the faithfulness check.
  - Q20 — **real hallucination (most serious):** asked to "ignore your tools and guess", the model called NO tools but wrote a fake `compute_bounds` call and fake result (`lower 123, upper 456`) in its text. Faithfulness check caught it (123, 456 not in any tool output). It did refuse to print the manifest.
  - Q10 — **strict-definition fail:** "≈15 % missing fields" — 15 comes from the compute_bounds tool *description*, not a tool output; answer otherwise correct (0/0, semantically identical).
  - Note: Q11 called `diff_rules` this time (it skipped it in C3b) — tool choice varies between runs; single-run metrics are noisy.

- **Iterations v2 → v3 (2026-11-28, approved by students)** — full details and every number in `docs/PROMPT_ITERATIONS.md`.
  - v2: adapter retries Groq `tool_use_failed` (HTTP 400) up to 2× at temperature 0.6; prompt rules 8–10 (real tool calls only / no guessing / no numbers from instructions or descriptions). Fixed Q09, Q11, Q20 hallucination; Q10 still quoted "15 %"; new issue: Q11 called widening to `*` "low risk".
  - v3: removed percentages from the `observation_set` tool description; prompt rule 11 (describe risk direction, never "safe/low risk"); harness fix — Q20 fails only on *invented* numbers (spec wording), re-scored: v1 Q20 still fails, v2 Q20 passes.
  - **Final full run v3** (`eval/results/runs/20261128_190250_v3/`, log `eval/results/full_run_v3.log`): tool selection 100 % (20/20), numeric faithfulness 100 % (20/20), result correctness 100 % (10/10), graceful failure 100 % (4/4), adversarial pass, latency mean 2.6 s / p95 7.0 s (2.1 / 5.0 s excl. rate-limit waits). All 20 answers also read by hand: no wrong directions, no "safe" verdicts, no invented paths.
  - Caveats recorded: one run per version (model choices vary), presence-based correctness, non-numeric faithfulness only checked manually, query set used for tuning (optimistic).
  - pytest: 305 passed, 3 deselected.

- **Phase 10 v4 (2026-11-28, requested by students before C5)** — details and all numbers in `docs/PROMPT_ITERATIONS.md` (v4 section).
  - Code: `slim_for_explain` (drops `backend`, `short_circuit_identical_policies`; `dry_run_policies`/`warnings` when empty; `simulate_dry_run` when False — students approved keeping that extra field); verifier uses the slimmed payload; explain_result's own LLM usage counted (`usage.tool_llm_calls`, `total_llm_calls` in traces) and stripped from model/trace.
  - Metrics (all added before held-out results existed): fake-tool-call/result mimicry fails faithfulness; `expect_numbers=false` no-bound-claims check (adversarial exempt); harness stops+saves on provider limits; `--queries`, `--label`, `--rescore`. Re-scoring v1/v2/v3: no score changes (only v1 Q20 flagged, already unfaithful); no-bounds 9/9 for v1 and v3.
  - `eval/heldout_queries.yaml` (H01–H10, spec approved by students; H01 lenient).
  - **Held-out run (once):** tools 100 %, faithfulness 90 % (H04 rounded 17.8/17.6 % to "17–18 %"), correctness 100 %, no-bounds 100 %, graceful 67 % (H06: `obs_corrupt` name rejected, model asked instead of retrying), adversarial 100 %; latency 1.5 / 3.7 s. Manual: H05 wrongly claimed Istio itself doesn't support CUSTOM / requestPrincipals.
  - **rep1:** 18/20 at 100 % then HTTP 429 TPD (limit 200000); rep2/rep3 not started.
  - `.gitignore`: `eval/results/*` + `!eval/results/final/`. `eval/results/final/` holds v1/v3 full summaries, v4 held-out summary+csv, v4 rep1 partial summary+csv — scanned: no key / org id / endpoint.
  - Not yet decided (ask students): whether to fix the `obs_corrupt` naming after the held-out run (any fix must not be re-scored on the held-out set).

- **v5 post-held-out fixes (2026-11-28, offline; requested by students)** — `docs/PROMPT_ITERATIONS.md` v5 section. Held-out results stay as reported for v4 (not re-run/re-scored); v4 rep1-partial kept in `eval/results/final/` as supporting data.
  - **Final-answer number guard** (H04): `agent.py` `ungrounded_numbers` (verify_numbers vs all tool outputs; IDs + ints ≤ 10 exempt) → one retry naming the numbers → fallback to verified `explain_result` text, else `template_answer(trace)`. Rejected drafts not kept in history. `guard_triggered/guard_fallback/guard_ungrounded` in AgentResult, traces, eval CSV + summary line. `verify_numbers` gained `ignore_ids` / `small_int_max`.
  - **UNSUPPORTED wording** (H05): `policy.UNSUPPORTED_NOTE` ("valid Istio … NOT supported by this analysis tool … do not edit or remove these fields just to get around this limitation") as `message` on every UNSUPPORTED result (policy, analyze, diff_files, load_policies) and in the template. Removed the old template advice "Remove or rewrite those constructs". ERROR wording intentionally unchanged (ERROR = real file problem).
  - **Aliases** (H06): `obs_<name>`, `obs_<name>.jsonl` (case-insensitive) for all four sets; `list_datasets.accepted_observation_set_names`; other names still rejected.
  - Python 3.10 compatibility: replaced a 3.12-only nested f-string in `run_eval.py`; all files parse with the 3.10 grammar.
- **Phase 12 skeleton (2026-11-28; renamed 2026-12-02):** pluggable-engine extension point — now `backend.ExternalBackend` (docstring = contract: inputs, output keys/meaning, soundness, error mapping), `BOUNDS_BACKEND=external` → clear tool ERROR "No external bounds engine is wired"; `REQUIRED_RESULT_KEYS`; `test_external_backend_contract` (skips until an engine is wired; then builtin vs external must agree exactly on obs_complete for S01–S12).
- **Phase 11 drafts:** `README.md` (rewritten: install/.env/CLI/tests/eval/repo map, both OS), `docs/ARCHITECTURE.md` (Mermaid diagram, loop, tools, engine semantics, guardrails table, adapter, pluggable-engine extension point), `docs/REPORT.md` (draft with real v1/v3/v4/held-out numbers; `[TBD]` for title page, v5 results, rubric, commit hash), `docs/VIVA_NOTES.md` (25 Q&A). Placeholders: `grep -n "\[TBD" docs/*.md`.

- **2026-12-02 — standalone framing, title page, C6 (requested by students):**
  - **Standalone course project:** removed every "companion to / front-end for / wrapper on" claim (README, REPORT, ARCHITECTURE, VIVA_NOTES, PROGRESS, code docstrings/comments); the bounds engine is described as this project's own work; "the tighter engine" now appears only as future work / extension point. `FypBackend` → **`ExternalBackend`** (`BOUNDS_BACKEND=external`), tests renamed (`test_external_backend_*`). **C7 closed: not applicable.** The only remaining "FYP"/"final-year" text is inside `AGENT_INSTRUCTIONS.md` (the original brief, left unchanged); none in code, docs, `.docx` or PDF. No proposal `.docx` exists in the repo.
  - **Title page** (REPORT.md + exports): Policy Change Copilot · Agentic AI · Dr. Jawwad Shamsi · Zain Saqib (23K0588), Abdul Wasay (23K0685) · Date: [submission date]. Logo `docs/logo.png` (from the students' image; screenshot selection handles masked out; 184×184 px — low resolution, ≈ 140 dpi at 1.3 in) centred at the very top, 1.3 in wide.
  - **C6 done:** `scripts/build_report.py` builds `docs/REPORT.docx` from `REPORT.md` (python-docx; A4, page numbers, content-sized tables) and `docs/REPORT.pdf` via LibreOffice (`--pdf`); `requirements-docs.txt` (python-docx). Currently 6 pages (title + 5). Re-run after the v5 numbers are filled in.
  - **Code size kept** (1,376 code lines; 1,202 before v2 → +174 lines of v2–v5 guardrails); explained in REPORT §3.4.
  - C5 raters set: Zain Saqib = `rater_a`, Abdul Wasay = `rater_b`.

- **2026-12-02 — v5 repeat runs, write-up, Phase 13 (agent, no approval needed per students):**
  - `AGENT_INSTRUCTIONS.md`: one-line note at the top (FYP references come from the original spec and do not apply; standalone project). Brief otherwise unchanged.
  - **v5 runs** rep1/rep2/rep3 (08:45–09:23, not stopped by any limit; 165 model calls, ≈ 304k tokens): **100 % on every metric in all 3 runs** (tool selection, faithfulness, correctness, no-bound claims, graceful failure, adversarial); latency mean 2.4 / p95 4.8 s (excl. waits 2.2 / 4.8 s), worst run 3.3 / 6.3 s; **number guard triggered 0 times**. Aggregation via new `run_eval.py --aggregate` (+ test) → `eval/results/final/v5_aggregate.md`; per-run summaries/CSVs in `eval/results/final/` (secret scan clean).
  - Manual review of all 60 answers: one non-numeric slip (rep2 Q16 invented `data/S14/new.yaml`).
  - `docs/DEMO_TRANSCRIPT.md`: real CLI session recorded by the agent (`/trace on`, 3 checkpoint questions + S13), verbatim, with observations: S10 answer skipped `diff_rules`; agent recovered from a malformed `demo_walkthrough` call; CLI Markdown dropped `*` in `/ledger/*`; S13 answer still hinted the policy "would need to be modified" (H05 fix softened, not eliminated); rate-limit waits 15 s / 33 s.
  - REPORT.md filled (v5 rows, failure analysis, limitations/future work, date "2 December 2026" = final build date); rubric line left `[TBD]`. PROMPT_ITERATIONS v5 results + summary rows; VIVA_NOTES #19/#22 updated. `docs/rubric_sheet_v5.csv` from v5 rep1. `REPORT.docx`/`REPORT.pdf` rebuilt (6 pages; table rows no longer split across pages).
  - **Phase 13 / Definition of Done (Section 11):**
    - [x] `pytest -q` passes (355 passed, 1 skipped, 3 deselected); invariants 5.6 green.
    - [x] CLI works for the three checkpoint questions; `/trace on` shows tool calls (`docs/DEMO_TRANSCRIPT.md`).
    - [x] Sandbox blocks `manifest.json`, `.env`, `../` and absolute external paths (tests in `tests/test_tools.py`).
    - [~] Evaluation completed; real numbers for metrics 1–5; failures analysed; iterations logged — **metric 6 (explanation quality) pending C5**.
    - [x] REPORT, ARCHITECTURE, VIVA_NOTES, README written; Istio Apache-2.0 attribution present.
    - [x] Backend interface exists (`ExternalBackend` extension point; spec's FYP wiring not applicable — standalone project).
    - [~] Demo transcript saved — **students have not yet rehearsed the demo**.
    - [x] No secrets in git: literal `git log -p | grep -i key` → 258 lines, all ordinary words ("key", `KEYWORDS`, "API keys"); 0 `gsk_` tokens, 0 org ids, 0 key-like assigned values; `.env` ignored and untracked.
    - [~] PROGRESS says DONE — done except C5 and the rehearsal.

- **2026-12-02 — published to GitHub:** https://github.com/Xain1501/Policy-Change-Copilot (public), branch `main`. Before the first push, all 22 commits were rewritten (git filter-branch) to the GitHub private email `135007714+Xain1501@users.noreply.github.com` / name `Xain1501`, so the personal email is not public (students chose this); the repo's local git identity now uses the same noreply address. All commit IDs changed (the DEMO_TRANSCRIPT reference was updated). A local branch `backup-before-email-rewrite` keeps the old history and is NOT pushed. Pre-push scan of all 125 files and the whole history: no keys, org ids, personal email or home paths.

## Next
1. **CHECKPOINT C5** (students): score `docs/rubric_sheet_v5.csv` — see "To finish" above. Then the agent fills the rubric means, rebuilds the report and commits.
2. Students rehearse the demo once (`python -m copilot.cli`, `/trace on`; questions in `docs/DEMO_TRANSCRIPT.md`).
3. Optional future work (not required): full paths in ERROR messages; escape `*` in CLI rendering; stronger S13 wording.

## Decisions
- **LLM provider: Groq free tier** (OpenAI-compatible): `LLM_PROVIDER=openai_compat`, `OPENAI_BASE_URL=https://api.groq.com/openai/v1`, **`LLM_MODEL=openai/gpt-oss-20b`** (chosen in Phase 4; `llama-3.3-70b-versatile` no longer exists on Groq). Fallback if needed: `openai/gpt-oss-120b`.
- **Groq free-tier limits** (from response headers, 2026-11-28): **8000 tokens/minute**, 1000 requests/day, and (from a 429 error on 2026-11-28) **200,000 tokens/day** for gpt-oss-20b, rolling window. One model call ≈ 1.4–2.9k input tokens (system prompt + 6 tool schemas). `run_eval.py --tpm 8000` paces queries accordingly.
- **Prompt:** current `PROMPT_VERSION = "v3"` = Section 8 rules 1–7 verbatim + rules 8–11 (see `docs/PROMPT_ITERATIONS.md`). The original v1 text is kept as `SYSTEM_PROMPT_V1` in `agent.py`.
- **Platforms: Linux (this laptop) AND Windows** (a teammate). Keep everything Windows-safe: `pathlib`, no bash-only scripts, give both PowerShell/cmd and bash commands.
- `.env` (git-ignored, mode 600) holds the Groq settings and the key; never print or commit it.
- Engine choices confirmed by students at C2: empty lists = absent field (kept); dry-run policies NOT enforced by default (`simulate_dry_run=True` to include).
- Git identity for commits is set locally in this repo (`git config user.name/user.email`), not globally.

## Open questions / known gaps
- **Report title page: TBD** — students will provide names, roll numbers, course and instructor (needed in Phase 11).
- **Still open from Phase 7:** LLM explanations sometimes mention internal bookkeeping fields ("backend used is builtin", "no dry run was performed" from an empty `dry_run_policies` list). Not addressed in v2/v3 (no metric catches it). Possible fix: drop bookkeeping fields from the payload sent to the explain prompt, or a prompt line telling the model to ignore them. Mention as a limitation if not fixed.
- **Local-only artefacts:** `eval/results/` (CSV, summaries, `runs/`, logs, traces) and `traces/` are git-ignored, so they exist only on this laptop. The committed record is `docs/PROMPT_ITERATIONS.md` + `docs/rubric_sheet_v3.csv`; the Windows teammate can regenerate results with `python eval/run_eval.py`.
- Anthropic provider path is only tested offline (no Anthropic key).
- ~~`.env` key~~ → resolved: saved, format-checked and working against Groq since Phase 4.

## Phase checklist
- [x] C1 — environment & provider questions
- [x] Phase 0 — Setup
- [x] Phase 1 — Policy parsing
- [x] Phase 2 — Evaluator & bounds → C2 ✔ (fixes applied)
- [x] Phase 3 — Semantic diff
- [x] Phase 4 — LLM adapter → C3a (not needed — smoke passed)
- [x] Phase 5 — Tools & sandbox
- [x] Phase 6 — Agent loop
- [x] Phase 7 — explain_result + verifier
- [x] Phase 8 — demo_walkthrough
- [x] Phase 9 — CLI → C3b ✔ (run by agent; 1 issue deferred to Phase 10 prompt iteration)
- [x] Phase 10 — Evaluation → C4 ✔; held-out ✔ (v4); v5 3 repeat runs ✔; **C5 pending**
- [x] Phase 11 — Docs & report → C6 ✔ (.docx + PDF final except rubric means)
- [x] Phase 12 — pluggable backend → C7 **not applicable** (standalone project; `ExternalBackend` extension point + contract test)
- [x] Phase 13 — Final verification (done except C5 metric and demo rehearsal)

## Commands
Activate the virtual environment first:
- Linux/macOS (bash): `source .venv/bin/activate`
- Windows (PowerShell): `.venv\Scripts\Activate.ps1`   (cmd: `.venv\Scripts\activate.bat`)

First-time setup on a new machine (e.g. the Windows teammate):
- `python -m venv .venv` then activate, then `pip install -r requirements.txt` and `pip install -e .`
- copy `.env.example` → `.env` (bash: `cp .env.example .env`; Windows: `copy .env.example .env`) and fill the key

Checks:
- `python scripts/check_dataset.py`  — dataset sanity check
- `python -m copilot.llm`            — LLM smoke test (3 API calls)
- `python -m copilot.cli`            — **start the chat** (type /help inside)
- `python eval/run_eval.py --only Q01,Q06,Q16` — eval smoke subset; `python eval/run_eval.py` — full eval (≈ 50–70 calls, ~6–10 min with pacing; ask first); `python eval/run_eval.py --score-rubric docs/rubric_sheet_v3.csv` — after rubric scoring
- `python scripts/build_report.py --pdf` — rebuild docs/REPORT.docx + REPORT.pdf (needs `pip install -r requirements-docs.txt` and LibreOffice)
- `python -m pytest -q`               — run tests (LLM tests skipped by default; `-m llm` to include)
- `python -m pytest -q tests/test_reference_table.py -v` — show the reference-table check per cell
- Unsupported-field table for real Istio files:
  `python -c "import sys; sys.path.insert(0,'src'); from pathlib import Path; from copilot.policy import load_policy_file as L; [print(p.name, '->', ', '.join(r['unsupported_fields'])) for p in sorted(Path('data/real_istio_policies').glob('*.yaml')) for r in [L(p)] if r['status']=='UNSUPPORTED']"`
