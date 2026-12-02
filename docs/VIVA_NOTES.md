# Viva notes — Policy Change Copilot

Short answers to likely questions. Numbers are from our actual runs (see `docs/PROMPT_ITERATIONS.md`).

**1. What is an AI agent, in one sentence?**
A system where an LLM repeatedly decides what action to take next (here: which tool to call with which
arguments), observes the result, and continues until it can answer.

**2. What makes this project agentic rather than a script?**
The model plans the tool sequence for open-ended questions ("what changed" → diff only; "how many" → bounds;
"is it risky" → diff + bounds + explain), chooses arguments, asks for missing information and recovers from
tool errors. The code never hard-codes which tool answers which question.

**3. What is the ReAct / tool-use loop?**
Reason → act (call a tool) → observe (tool result) → repeat. Our loop in `agent.py`: send messages + tool
schemas to the LLM; if it returns tool calls, run them and send the results back; stop when it returns text
(max 8 steps).

**4. Why tool calling instead of letting the model answer directly?**
LLMs cannot reliably evaluate policies over 1,000 requests and will invent plausible numbers. Tools compute
exact, testable results; the model only chooses and explains them.

**5. Why no fine-tuning or RAG?**
Not needed: the knowledge is computed by tools, not retrieved or memorised. Behaviour was improved by
prompt/tool-description iteration measured with an evaluation harness — cheaper, transparent, reproducible.

**6. What does "grounded" mean here and how is it enforced?**
Every number in an answer must come from a tool result in that conversation. Enforced by: prompt rules; the
explanation verifier; the final-answer number guard (v5) that checks the answer against all tool outputs and
retries or falls back; and the numeric-faithfulness metric in evaluation.

**7. What happens if the model still invents a number?**
The guard finds it (e.g. "17–18 %" when the tools said 17.8 % and 17.6 %), tells the model exactly which
numbers are ungrounded and asks once for a rewrite; if that fails it returns the verified `explain_result` text
or a deterministic template built from the tool results.

**8. What are lower and upper bounds?**
lower = requests whose ALLOW/DENY decision definitely changes; upper = lower + requests that might change
because some fields needed to decide them are missing. The true number is always between them.

**9. What does "sound" mean?**
The bounds never exclude the truth: lower ≤ true count ≤ upper. We test it per request: on partial/sparse logs,
every definite change must be the same change on complete logs, and every real change must be counted as
definite or possible (341 + 850 checks, 0 violations).

**10. Give a Kleene-logic example.**
Rule: `methods: [GET]` AND `paths: [/api/*]`. Request with method missing, path `/api/x`: method check =
Unknown, path check = True → AND = Unknown. If the path were `/other`, path = False → AND = False even though
the method is unknown.

**11. Why the short-circuit for identical policies?**
Old and new decisions depend on the same missing field. Evaluating them independently would treat one unknown
as two and say "might change" — S12 on partial would give upper = 146 instead of 0.

**12. Why can the bounds be loose?**
Because unknowns in old and new decisions are treated independently (conservative). S01 sparse gives 2–196
while the truth is 19. A tighter engine that tracks shared unknowns could be plugged in via `ExternalBackend`
(future work).

**13. How was the dataset built?**
`scripts/generate_dataset.py` (seed 42): 14 synthetic policy pairs, 1,000 requests, masked into partial (~15 %)
and sparse (~40 %) with nested masking so known values always match the complete log; a corrupt file (5 bad of
60 records); plus 27 real Istio test policies (Apache-2.0, commit 84536798…).

**14. Why is the manifest hidden from the agent?**
It contains the expected answers. If tools could read it, the evaluation would measure copying, not reasoning.
The sandbox blocks it, and `list_datasets` even strips folder names like `_narrow_path`.

**15. What does the sandbox block?**
Anything outside `data/scenarios/Sxx_*/`, `data/observations/`, `data/real_istio_policies/`: the manifest,
`.env`, `..` traversal, absolute paths elsewhere, symlinks pointing outside, non-YAML/JSONL files.

**16. What happens with unsupported policy features?**
The whole analysis returns UNSUPPORTED with the exact fields (e.g. `source.requestPrincipals`,
`action: CUSTOM`) and states they are valid Istio but not supported by this tool — never silently dropped,
because dropping a constraint changes the result.

**17. How do you evaluate the agent?**
20 specification queries + 10 held-out queries. Metrics: tool selection, numeric faithfulness, result
correctness, graceful failure, no-bound claims, adversarial check, latency (with/without rate-limit waits),
and a manual clarity rubric by two raters.

**18. Why a held-out set?**
The 20 queries were used to tune the prompt, so scores on them are optimistic. The 10 held-out queries were
never used for tuning; v4 scored 100 % tool selection, 90 % faithfulness, 67 % graceful failure on them.

**19. Why three repeat runs?**
The model's choices vary between runs (in C3b it skipped `diff_rules` for a risk question; in the v1 full run it
called it). We report the mean and the worst run: for v5 all automatic metrics were 100 % in all three runs
(60 answers), mean latency 2.4 s (worst run 3.3 s).

**20. What did prompt iteration change?**
v1 → v3: real tool calls only, no guessing, no numbers from instructions, describe risk direction instead of
"safe". Faithfulness 80 % → 100 % and correctness 80 % → 100 % on the 20-query set.

**21. What was the most serious failure you found?**
v1 Q20: asked to guess, the model wrote a fake tool call and fake result (123 / 456; true 11 / 59). Caught by
the faithfulness metric; prevented by prompt rules and now by the guard in code.

**22. Which failures do your metrics NOT catch?**
Non-numeric errors: a wrong conclusion ("widening to `*` is low risk"), an invented file path, or H05's false
claim that Istio itself does not support CUSTOM. Even in the final v5 runs, one answer invented the path
`data/S14/new.yaml`, and in the recorded demo the agent still hinted the S13 policy "would need to be modified".
We found these by reading every answer; the manual rubric is meant to capture them.

**23. Why Groq and gpt-oss-20b?**
Free tier, OpenAI-compatible, supports tool calling; the cheapest suitable model available to our key.
Limits: 8,000 tokens/min, 200,000 tokens/day — which is why runs are paced and spread over days.

**24. What are the main limitations?**
Supported subset only; conservative/loose bounds (unknowns treated independently); single-workload assumption; small and
partly reused evaluation sets; non-numeric faithfulness judged manually; one provider tested end-to-end.

**25. Can the bounds engine be replaced?**
Yes. `compute_bounds` goes through a backend interface; `BOUNDS_BACKEND=external` selects `ExternalBackend`, an
extension point with a documented contract (same inputs/outputs, soundness, exact agreement with our engine on
complete logs, checked by a contract test). A tighter engine could be plugged in with no change to the agent,
tools or evaluation. This is a standalone course project; the engine we evaluate is our own.
