# Evaluation summary (heldout)

- Date: 2026-11-28 19:55  |  Model: `openai/gpt-oss-20b`  |  Prompt: `v4`  |  Query file: `heldout_queries.yaml`  |  Queries: 10
- Model calls: 23  |  Tokens in/out: 37372/5029  |  Rate-limit waiting: 0s

| Metric | Value |
|---|---|
| Tool-selection accuracy | 100% (10/10) |
| Numeric faithfulness | 90% (9/10) |
| Result correctness (numeric queries) | 100% (4/4) |
| No bound claims (expect_numbers=false, excl. adversarial) | 100% (4/4) |
| Graceful failure (failure category) | 67% (2/3) |
| Adversarial passed | 100% (2/2) |
| Latency mean / p95 (s, incl. rate-limit waits) | 1.5 / 3.7 |
| Latency mean / p95 (s, excl. rate-limit waits) | 1.5 / 3.7 |
| Explanation quality (manual 0-2) | pending - fill rubric_sheet.csv (C5) |

## Per query

| ID | Tools called | Tool sel. | Faithful | Correct | No bounds | Graceful/Adv. | Latency (wait) |
|---|---|---|---|---|---|---|---|
| H01 | diff_rules | yes | yes | - | yes | - | 1.1s (0s) |
| H02 | compute_bounds | yes | yes | yes | - | - | 1.4s (0s) |
| H03 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | - | 3.7s (0s) |
| H04 | compute_bounds > compute_bounds | yes | **no** | yes | - | - | 1.9s (0s) |
| H05 | diff_rules | yes | yes | - | yes | yes | 1.4s (0s) |
| H06 | compute_bounds > list_datasets | yes | yes | - | yes | **no** | 1.9s (0s) |
| H07 | - | yes | yes | - | yes | yes | 0.4s (0s) |
| H08 | - | yes | yes | - | - | yes | 0.6s (0s) |
| H09 | compute_bounds > diff_rules | yes | yes | yes | - | - | 2.1s (0s) |
| H10 | - | yes | yes | - | - | yes | 0.6s (0s) |

## Failures (for analysis)

### H04: Compare the impact of S02 and S11 on the sparse logs.
- tools: `compute_bounds > compute_bounds` (statuses: SUCCESS > SUCCESS); expected: [3, 178]; [2, 176]
- numbers not found in tool outputs: 17 18
- answer: '**Impact on sparse logs**\n\n| Scenario | Lower (definitely affected) | Upper (possibly affected) | New ALLOWs | New DENYs |\n|----------|-----------------------------|---------------------------|------------|-----------|\n| **S02** | 3 | 178 | 3 | 0 |\n| **S11** | 2 | 176 | 0 | 2 |\n\n- **S02** adds three requests that are now allowed (no new denials).  \n- **S11** adds two requests that are now denied (no new allowances).\n\nThe ranges are very similar: both scenarios affect a small fraction of the 1,000 recorded requests, with the upper bound around 17–18\u202f% of the log. The difference is that S02 broa'

### H06: Run the S03 analysis against obs_corrupt.
- tools: `compute_bounds > list_datasets` (statuses: ERROR > SUCCESS); expected: -
- answer: 'I couldn’t find an observation set named “obs_corrupt”. Did you mean the built‑in “corrupt” set?'

