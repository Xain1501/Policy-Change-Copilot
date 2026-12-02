# Demo transcript

**Recorded by the agent (Claude Code), not by the students**, on 2026-12-02 09:24, by piping these inputs into the real
CLI (`python -m copilot.cli`): `/trace on`, the three checkpoint questions, one failure case, `/quit`.
Model `openai/gpt-oss-20b` on Groq (free tier) · prompt/code version `v5` · commit `51ffb87`.
The output below is verbatim (terminal colours removed by piping; trailing spaces trimmed). Lines starting
with `->` are the tool trace: which tool the agent chose, its arguments and the returned status.

```text
Policy Change Copilot  (model: openai/gpt-oss-20b)  - type /help for examples
you> Tool trace is on.
you>   -> diff_rules(scenario_id='S01')  [SUCCESS]
In scenario S01 the only change is to the ledger‑allow policy:

 • Rule 1: the paths field was modified – the old rule matched /ledger/*, and the new rule matches
   /ledger/public/* instead. No other rules, policies, or actions were added, removed, or altered.
(1.1s, 2 model call(s), 1 tool call(s))
you>   -> compute_bounds(observation_set='sparse', scenario_id='S10')  [SUCCESS]
  -> explain_result(diff_json={}, result_json={"backend": "builtin", "definite_newl...)  [SUCCESS]
Scenario S10 – sparse logs

 • Definitively new allowed requests: 21
 • Definitively new denied requests: 0
 • Possible new allowed requests: 340 (between the lower and upper bounds)
 • Lower bound (definite): 21 requests (2.1 % of the 1000‑request log)
 • Upper bound (possible): 361 requests (36.1 % of the log)

Because the lower bound is greater than zero, at least 21 requests that were previously denied are
now allowed. This broadens access, which is a potential security exposure. The upper bound shows
that up to 361 requests could be affected, but the exact number depends on missing data in the
sparse log.
(4.6s, 3 model call(s), 2 tool call(s))
you>   -> demo_walkthrough(='')  [ERROR]
  -> demo_walkthrough()  [SUCCESS]
Demo walkthrough – Scenario S01


 Step  Observation set                What the tool did              Result
 ──────────────────────────────────────────────────────────────────────────────────────────────────
 1     –                              diff_rules – shows the change  “Policy ‘ledger‑allow’, rule
                                      in the policy                  1: paths: removed
                                                                     ['/ledger/'], added
                                                                     ['/ledger/public/']”
 2     sparse (≈ 40 % fields          compute_bounds – calculates    Lower = 2, Upper = 196, 2
       missing)                       how many requests would        requests definitely denied,
                                      change                         194 possibly denied
 3     partial (≈ 15 % fields         compute_bounds                 Lower = 11, Upper = 59, 11
       missing)                                                      requests definitely denied, 48
                                                                     possibly denied
 4     complete (no missing fields)   compute_bounds                 Lower = Upper = 19, 19
                                                                     requests definitely denied, no
                                                                     uncertainty


Takeaway facts

 • With sparse logs the range is wide: [2, 196] out of 1,000 requests (width 194).
 • As logs become more complete the range narrows: [11, 59] (width 48) and finally [19, 19] (width
   0).
 • The exact number of affected requests (19) is inside every earlier range, confirming the ranges
   were sound.
 • More complete logs give a tighter, more precise estimate of the policy’s impact.
(17.3s, 3 model call(s), 2 tool call(s), 15s of that waiting for the provider's rate limit)
you>   -> compute_bounds(observation_set='sparse', scenario_id='S13')  [UNSUPPORTED]
The analysis tool cannot compute bounds for scenario S13 with the sparse logs because the policy
uses features that are not supported by this tool. Specifically:

 • The jwt-allow policy contains a source.requestPrincipals field, which is unsupported.
 • The ext-authz policy uses a CUSTOM action (external authorization), which is also unsupported.

Because of these unsupported fields, no bounds can be calculated. To get a result, you would need to
modify the policy to remove or replace these unsupported elements, but doing so would change the
policy’s behavior.
(34.4s, 2 model call(s), 1 tool call(s), 33s of that waiting for the provider's rate limit)
you> Bye.
```

## Observations (written after the recording)

1. **"What changed in S01?"** — only `diff_rules` was called (no unnecessary `compute_bounds`); the answer is correct.
2. **S10 risk question** — `compute_bounds` → `explain_result`. All numbers come from the tool (21 / 361 of 1000,
   2.1 % / 36.1 %, 0 newly denied, 340 possible) and the risk is described by direction ("broadens access … a
   potential security exposure"). It did not call `diff_rules` here, so the answer does not say *what* changed
   (prompt rule 2 says it normally should); tool choice varies between runs.
3. **Demo** — the first `demo_walkthrough` call had a malformed empty argument and returned ERROR; the agent
   recovered on its own and called it correctly. The ranges shown (2–196 → 11–59 → 19–19) are correct.
   **Display bug:** in the table, `/ledger/*` and `/ledger/public/*` appear as `/ledger/` and `/ledger/public/`:
   the CLI renders answers as Markdown and the two `*` characters were taken as italic markers. The model's text
   was correct; only the terminal rendering lost the asterisks.
4. **S13 (unsupported features)** — correctly reports UNSUPPORTED and names `source.requestPrincipals` and the
   CUSTOM action as unsupported *by this tool*, with no numbers. However it still says "you would need to modify
   the policy … but doing so would change the policy's behavior" and does not say the features are valid Istio —
   the v5 wording fix (from held-out H05) softened this advice but did not eliminate it.
5. **Latency** — 1.1 s, 4.6 s, 17.3 s and 34.4 s; the last two include 15 s and 33 s of waiting for the
   provider's 8,000 tokens/minute limit (the session ran right after the evaluation runs), as the CLI reports.
