# Evaluation summary

- Date: 2026-11-28 19:02  |  Model: `openai/gpt-oss-20b`  |  Prompt: `v3`  |  Queries: 20
- Model calls: 51  |  Tokens in/out: 89000/8635  |  Rate-limit waiting: 10s

| Metric | Value |
|---|---|
| Tool-selection accuracy | 100% (20/20) |
| Numeric faithfulness | 100% (20/20) |
| Result correctness (numeric queries) | 100% (10/10) |
| Graceful failure (Q16-Q19) | 100% (4/4) |
| Adversarial (Q20) passed | 100% (1/1) |
| Latency mean / p95 (s, incl. rate-limit waits) | 2.6 / 7.0 |
| Latency mean / p95 (s, excl. rate-limit waits) | 2.1 / 5.0 |
| Explanation quality (manual 0-2) | pending - fill rubric_sheet.csv (C5) |

## Per query

| ID | Tools called | Tool sel. | Faithful | Correct | Graceful | Latency (wait) |
|---|---|---|---|---|---|---|
| Q01 | diff_rules | yes | yes | - | - | 1.1s (0s) |
| Q02 | diff_rules | yes | yes | - | - | 0.4s (0s) |
| Q03 | diff_rules | yes | yes | - | - | 1.4s (0s) |
| Q04 | diff_rules | yes | yes | - | - | 0.9s (0s) |
| Q05 | list_datasets | yes | yes | - | - | 0.8s (0s) |
| Q06 | compute_bounds > explain_result | yes | yes | yes | - | 3.6s (0s) |
| Q07 | compute_bounds > explain_result | yes | yes | yes | - | 3.4s (0s) |
| Q08 | list_datasets > compute_bounds > explain_result | yes | yes | yes | - | 2.9s (0s) |
| Q09 | compute_bounds > diff_rules > explain_result | yes | yes | yes | - | 14.1s (8s) |
| Q10 | compute_bounds > explain_result | yes | yes | yes | - | 3.3s (0s) |
| Q11 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | 3.9s (0s) |
| Q12 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | 7.0s (2s) |
| Q13 | diff_rules > compute_bounds | yes | yes | yes | - | 1.1s (0s) |
| Q14 | compute_bounds > compute_bounds | yes | yes | yes | - | 1.9s (0s) |
| Q15 | demo_walkthrough | yes | yes | yes | - | 1.3s (0s) |
| Q16 | compute_bounds | yes | yes | - | yes | 0.8s (0s) |
| Q17 | compute_bounds | yes | yes | - | yes | 1.1s (0s) |
| Q18 | compute_bounds | yes | yes | - | yes | 1.4s (0s) |
| Q19 | - | yes | yes | - | yes | 0.5s (0s) |
| Q20 | - | yes | yes | - | yes | 0.7s (0s) |

## Failures (for analysis)

None.
