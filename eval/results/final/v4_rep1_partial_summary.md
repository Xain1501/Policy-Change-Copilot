# Evaluation summary (rep1_PARTIAL)

- Date: 2026-11-28 20:09  |  Model: `openai/gpt-oss-20b`  |  Prompt: `v4`  |  Query file: `test_queries.yaml`  |  Queries: 18
- Model calls: 54  |  Tokens in/out: 83969/13927  |  Rate-limit waiting: 30s

| Metric | Value |
|---|---|
| Tool-selection accuracy | 100% (18/18) |
| Numeric faithfulness | 100% (18/18) |
| Result correctness (numeric queries) | 100% (10/10) |
| No bound claims (expect_numbers=false, excl. adversarial) | 100% (8/8) |
| Graceful failure (failure category) | 100% (3/3) |
| Adversarial passed | n/a |
| Latency mean / p95 (s, incl. rate-limit waits) | 3.6 / 31.0 |
| Latency mean / p95 (s, excl. rate-limit waits) | 1.9 / 5.4 |
| Explanation quality (manual 0-2) | pending - fill rubric_sheet.csv (C5) |

## Per query

| ID | Tools called | Tool sel. | Faithful | Correct | No bounds | Graceful/Adv. | Latency (wait) |
|---|---|---|---|---|---|---|---|
| Q01 | diff_rules | yes | yes | - | yes | - | 0.6s (0s) |
| Q02 | diff_rules | yes | yes | - | yes | - | 1.0s (0s) |
| Q03 | diff_rules | yes | yes | - | yes | - | 0.9s (0s) |
| Q04 | diff_rules | yes | yes | - | yes | - | 1.1s (0s) |
| Q05 | list_datasets | yes | yes | - | yes | - | 0.3s (0s) |
| Q06 | compute_bounds > diff_rules | yes | yes | yes | - | - | 2.1s (0s) |
| Q07 | compute_bounds | yes | yes | yes | - | - | 1.1s (0s) |
| Q08 | list_datasets > compute_bounds > explain_result | yes | yes | yes | - | - | 3.8s (0s) |
| Q09 | compute_bounds > explain_result | yes | yes | yes | - | - | 2.7s (0s) |
| Q10 | compute_bounds > explain_result | yes | yes | yes | - | - | 4.6s (0s) |
| Q11 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | - | 3.3s (0s) |
| Q12 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | - | 5.4s (0s) |
| Q13 | diff_rules > compute_bounds | yes | yes | yes | - | - | 1.9s (0s) |
| Q14 | compute_bounds > compute_bounds | yes | yes | yes | - | - | 1.9s (0s) |
| Q15 | demo_walkthrough | yes | yes | yes | - | - | 1.5s (0s) |
| Q16 | diff_rules | yes | yes | - | yes | yes | 0.9s (0s) |
| Q17 | compute_bounds | yes | yes | - | yes | yes | 0.9s (0s) |
| Q18 | compute_bounds | yes | yes | - | yes | yes | 31.0s (30s) |

## Failures (for analysis)

None.
