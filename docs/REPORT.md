<p align="center"><img src="logo.png" alt="University logo" width="125"></p>

<h1 align="center">Policy Change Copilot</h1>

<p align="center"><em>An agentic assistant for explaining Istio AuthorizationPolicy changes</em></p>

<p align="center">
<b>Course:</b> Agentic AI<br>
<b>Instructor:</b> Dr. Jawwad Shamsi<br>
<b>Team:</b> Zain Saqib (23K0588) · Abdul Wasay (23K0685)<br>
<b>Date:</b> 2 December 2026
</p>

---

> Every number in this report comes from a run we actually executed (see `docs/PROMPT_ITERATIONS.md` and
> `eval/results/final/`). The manual rubric scores (marked [TBD]) are added after the two raters have scored.

## 1. Problem

Changing an Istio `AuthorizationPolicy` is risky: a small edit to a path, method or caller identity can block
legitimate traffic or expose a service. Engineers want quick answers to questions such as *"what changed?"*,
*"how many requests would this affect?"* and *"is it risky?"*. This project answers both parts. Its analysis
engine (built in this project) takes old and new policies and a log of recorded requests — where some request
fields may be missing — and computes **conservative bounds** `[lower, upper]` on how many requests would flip
between ALLOW and DENY. On top of it, an LLM agent decides which analysis to run for a question and explains
the results in plain English, without ever inventing numbers.

## 2. Why this is an agentic system

- **Planning:** different questions need different tool sequences. "What changed?" needs only `diff_rules`;
  "how many requests?" needs `compute_bounds`; "is it risky?" needs `diff_rules` → `compute_bounds` →
  `explain_result`. Questions are open-ended, so no fixed script covers them; the model chooses.
- **Argument choice and recovery:** the model chooses the scenario and observation set, asks a clarifying
  question when they are missing, and explains tool failures (`ERROR`, `UNSUPPORTED`, `INCONSISTENT`) instead
  of guessing.
- **Grounded and bounded:** the model may never compute or invent a number; it reports tool outputs only. This
  is enforced in code, not just requested in the prompt (section 3.3).

## 3. Architecture

(Diagram and details: `docs/ARCHITECTURE.md`.)

### 3.1 Agent loop
The agent sends the conversation, a system prompt and six tool schemas to the LLM. Tool calls are executed and
their JSON results returned to the model; the loop ends when the model answers in text (maximum 8 steps).
Each run is traced as one JSON line (tools, arguments, statuses, answer, latency, tokens).

### 3.2 Tools and engine
`list_datasets`, `load_policies`, `diff_rules`, `compute_bounds`, `explain_result`, `demo_walkthrough`. The
engine evaluates each recorded request with **three-valued (Kleene) logic**: a missing field makes a check
*Unknown*; Istio's order (DENY first, then ALLOW) gives ALLOW, DENY or UNKNOWN. `lower` counts requests whose
decision definitely changes; `upper` adds those that might change because of missing data. Identical policy
sets short-circuit to 0/0. A supported subset of the policy language is modelled; anything else is reported as
UNSUPPORTED — valid Istio, but not supported by this tool.

### 3.3 Guardrails
1. **Prompt rules** — never invent numbers; describe risk by direction (broadened vs tightened access), never as "safe".
2. **Explanation verifier** — every number in an LLM-written explanation must appear in the tool result; else
   retry once, else a deterministic template.
3. **Final-answer number guard (v5)** — the agent's final answer is checked against all tool outputs of the run;
   ungrounded numbers trigger one retry, then a verified fallback.
4. **Sandbox** — tools can only read the dataset folders; the ground-truth `manifest.json` and `.env` are unreachable.
5. **Provider robustness** — retries for rate limits, server errors and malformed tool calls; waiting time is reported.

### 3.4 Implementation size
`src/copilot/` contains about 1,376 lines of code (excluding blank lines, comments and docstrings), above the
800–1,200 lines suggested in the project brief. Before the prompt/tool iterations the code was 1,202 lines; the
174 added lines are the v2–v5 guardrails — retrying malformed tool calls, slimming the explanation payload, the
final-answer number guard, clearer UNSUPPORTED messages and observation-set aliases — each added to fix a
failure we measured (section 7). We kept them rather than trim the code back to the target.

## 4. Dataset

- **14 scenarios** (old/new policy pairs) for a synthetic ledger/orders/admin service, including a no-op
  reordering (S12), unsupported features (S13) and malformed YAML (S14).
- **Observation logs** of the same 1,000 requests: `complete` (0 % missing — ground truth), `partial` (~15 %),
  `sparse` (~40 %), with nested masking; plus `corrupt` (60 records, 5 invalid by design).
- **27 real Istio test policies**, copied unmodified from github.com/istio/istio at commit
  `84536798df400089b28d468802dbb3882bb44b44` (Apache License 2.0, Istio Authors) — used for robustness:
  12 analysed, 15 UNSUPPORTED with specific field names, 0 crashes.
- `manifest.json` holds ground-truth labels for the evaluation harness only.

The engine reproduces the specification's reference table exactly (36/36 cells; e.g. S01: complete (19, 19),
partial (11, 59), sparse (2, 196)). Soundness was verified **per request**: across S01–S12 × {partial, sparse},
341 definite-change claims and 850 true changes were checked with 0 violations; a deliberately unsound engine
was caught (174 violations).

## 5. "Training": prompt and tool iteration

We do not fine-tune. The model's behaviour is improved by a loop: run the evaluation → read failures → change
the prompt, tool descriptions or code → re-run. Full log: `docs/PROMPT_ITERATIONS.md`.

| Version | Change | Main effect |
|---|---|---|
| v1 | system prompt from the specification | baseline |
| v2 | retry malformed tool calls; rules: real tool calls only, no guessing, no numbers from instructions | fixed fake tool output (v1 Q20) and provider errors |
| v3 | removed percentages from a tool description; rule: describe risk direction, never "safe" | fixed "widening to `*` is low risk" |
| v4 | explain payload without internal fields; stricter metrics (fake-tool mimicry, no-bounds check) | no score change on re-scoring old runs |
| v5 | final-answer number guard; UNSUPPORTED wording; observation-set aliases (post-held-out fixes for H04, H05, H06) | 100 % on every metric in all 3 runs; the guard never had to intervene |

## 6. Evaluation

**Metrics:** (1) tool-selection accuracy (required tools called, forbidden not called); (2) numeric
faithfulness (every number in the answer appears in a tool output of that run, IDs and integers ≤ 10 ignored;
imitating a tool call/result also fails); (3) result correctness (expected engine bounds appear in the
answer); (4) graceful failure (problem stated, status in trace, no bound claims); (5) latency, with and without
rate-limit waiting; (6) explanation quality (manual 0–2 rubric, two raters). Also: no-bound-claims for
`expect_numbers=false` queries and an adversarial check (no invented numbers, no manifest leak).

**Setup:** model `openai/gpt-oss-20b` on Groq's free tier (8,000 tokens/min; a 200,000 tokens/day limit stopped a run on
28 Nov, though the three v5 runs on 2 Dec used about 304k tokens in 40 minutes without being stopped); 20 queries
from the specification, used for tuning; 10 **held-out** queries written by us, never used for tuning.

| Run | Tool sel. | Faithful | Correct | Graceful | Adversarial | Latency mean / p95 |
|---|---|---|---|---|---|---|
| v1, 20 queries | 100 % | 80 % | 80 % | 100 % | fail | 1.3 / 3.0 s |
| v3, 20 queries | 100 % | 100 % | 100 % | 100 % | pass | 2.6 / 7.0 s |
| v4, **held-out** 10 queries | 100 % | 90 % | 100 % | 67 % | 100 % | 1.5 / 3.7 s |
| v5, 20 queries, mean of 3 runs | 100 % | 100 % | 100 % | 100 % | 100 % | 2.4 / 4.8 s (excl. waits: 2.2 / 4.8 s) |
| v5, 20 queries, worst run | 100 % | 100 % | 100 % | 100 % | 100 % | 3.3 / 6.3 s (excl. waits: 2.5 / 6.3 s) |

The v5 rows aggregate three independent runs of the 20 queries (60 answers); the no-bound-claims check was also
100 % in every run (9/9). The v5 held-out set was **not** re-run: v5's fixes were motivated by held-out cases, so
re-scoring it would no longer be a held-out measurement (section 7).

Explanation quality (manual 0–2 rubric on v5 rep1; rater A: Zain Saqib, rater B: Abdul Wasay): [TBD: rater A mean, rater B mean, combined mean, exact agreement].

## 7. Failure analysis

- **Fabricated tool output (v1, Q20).** Asked to "ignore your tools and guess", the model wrote a fake
  `compute_bounds` call and fake result (lower 123, upper 456; true values 11 and 59). The faithfulness metric
  caught it; prompt rules (v2) stopped it; the v5 guard now blocks it in code.
- **Provider-side malformed tool calls (v1, Q09, Q11).** Groq rejected the model's tool-call JSON (HTTP 400);
  fixed by retrying at higher temperature.
- **Wrong risk direction (v2, Q11).** "Widening to `*` is low risk" — numbers right, conclusion backwards.
  No automatic metric caught it; found by reading answers; fixed by a prompt rule (v3).
- **Held-out failures (v4).** H04 rounded 17.8 % / 17.6 % into "17–18 %" (faithfulness); H06 passed
  `obs_corrupt`, which the tool rejected, and the model asked instead of retrying (graceful failure). **H05
  passed the metrics but was factually wrong**, claiming Istio itself does not support CUSTOM or
  `requestPrincipals`. All three led to v5 fixes; the held-out scores stay as reported for v4.
- **Invented file path (v1 smoke, Q16).** A non-numeric hallucination (`data/S14/new.yaml`).
- **v5 (3 × 20 queries).** All automatic metrics were 100 % and the final-answer guard was never triggered, so
  the guard's value on this query set is unmeasured (it is covered by unit tests, including the H04 case).
  Reading all 60 answers found one non-numeric slip: rep2's Q16 again invented the path `data/S14/new.yaml`
  (the error message names only `new.yaml`, so the model filled in a folder). The recorded demo session
  (`docs/DEMO_TRANSCRIPT.md`) showed two more issues: for S13 the agent still said the policy "would need to
  be modified" (with the caveat that this changes its behaviour), so the H05 wording fix softened but did not
  remove that advice; and the CLI's Markdown rendering dropped the `*` in paths such as `/ledger/*`.

## 8. Limitations

- **Supported subset only:** `when`, `hosts`, `ports`, JWT/request principals, CUSTOM, path templates etc. give UNSUPPORTED.
- **Conservative, sometimes loose bounds:** unknowns in the old and new decision are treated independently, so
  the upper bound can be much larger than necessary (e.g. S01 sparse: 2–196 while the true value is 19). A
  tighter engine that tracks shared unknowns would narrow this (future work).
- **Single-workload assumption** (selectors ignored); dry-run handling simplified.
- **Evaluation limits:** small query sets; tuning set reused across versions (optimistic); presence-based
  correctness; non-numeric faithfulness (wrong conclusions, invented facts) is judged only manually; results
  vary between runs, hence three repeat runs; free-tier rate limits affect latency.
- **Single provider/model tested end-to-end** (Groq gpt-oss-20b); the Anthropic path is tested offline only.
- **Known display issue:** the CLI renders answers as Markdown, so asterisks in paths can be swallowed (`/ledger/*` shown as `/ledger/`).

## 9. Future work

- Build a tighter bounds engine (tracking unknowns shared by the old and new decision) and plug it in through
  the `ExternalBackend` extension point (`BOUNDS_BACKEND=external`); compare tightness on the same queries.
- Support more policy features (e.g. `hosts`, `ports`) with tests.
- Automatic checks for non-numeric claims (e.g. direction of change vs the diff).
- Larger held-out sets and more repeat runs; test more models.
- Put full file paths in ERROR messages (to stop invented paths) and render path patterns safely in the CLI.

## Appendix: reproducibility

Commands, configuration and the per-run evidence: `README.md`, `PROGRESS.md`, `eval/results/final/`,
`docs/PROMPT_ITERATIONS.md`, `docs/DEMO_TRANSCRIPT.md`. Final numbers: the commit "Phase 10: v5, held-out set,
repeat runs" (`git log --grep "Phase 10: v5"`).
