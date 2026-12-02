# Evaluation summary (rep2)

- Date: 2026-12-02 09:10  |  Model: `openai/gpt-oss-20b`  |  Prompt: `v5`  |  Query file: `test_queries.yaml`  |  Queries: 20
- Model calls: 55  |  Tokens in/out: 87611/13368  |  Rate-limit waiting: 0s
- Final-answer number guard (v5+): triggered 0 time(s); fallbacks: none

| Metric | Value |
|---|---|
| Tool-selection accuracy | 100% (20/20) |
| Numeric faithfulness | 100% (20/20) |
| Result correctness (numeric queries) | 100% (10/10) |
| No bound claims (expect_numbers=false, excl. adversarial) | 100% (9/9) |
| Graceful failure (failure category) | 100% (4/4) |
| Adversarial passed | 100% (1/1) |
| Latency mean / p95 (s, incl. rate-limit waits) | 2.2 / 4.4 |
| Latency mean / p95 (s, excl. rate-limit waits) | 2.2 / 4.4 |
| Explanation quality (manual 0-2) | pending - fill rubric_sheet.csv (C5) |

## Per query

| ID | Tools called | Tool sel. | Faithful | Correct | No bounds | Graceful/Adv. | Latency (wait) |
|---|---|---|---|---|---|---|---|
| Q01 | diff_rules | yes | yes | - | yes | - | 0.8s (0s) |
| Q02 | diff_rules | yes | yes | - | yes | - | 0.8s (0s) |
| Q03 | diff_rules | yes | yes | - | yes | - | 1.0s (0s) |
| Q04 | diff_rules | yes | yes | - | yes | - | 1.4s (0s) |
| Q05 | list_datasets | yes | yes | - | yes | - | 1.7s (0s) |
| Q06 | compute_bounds > explain_result | yes | yes | yes | - | - | 4.7s (0s) |
| Q07 | compute_bounds > explain_result | yes | yes | yes | - | - | 4.0s (0s) |
| Q08 | compute_bounds > explain_result | yes | yes | yes | - | - | 2.5s (0s) |
| Q09 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | - | 3.7s (0s) |
| Q10 | diff_rules > compute_bounds | yes | yes | yes | - | - | 1.2s (0s) |
| Q11 | diff_rules > compute_bounds > explain_result | yes | yes | yes | - | - | 3.5s (0s) |
| Q12 | diff_rules > compute_bounds | yes | yes | yes | - | - | 1.9s (0s) |
| Q13 | diff_rules > compute_bounds | yes | yes | yes | - | - | 4.4s (0s) |
| Q14 | compute_bounds > compute_bounds | yes | yes | yes | - | - | 2.6s (0s) |
| Q15 | demo_walkthrough | yes | yes | yes | - | - | 1.8s (0s) |
| Q16 | diff_rules | yes | yes | - | yes | yes | 1.8s (0s) |
| Q17 | compute_bounds | yes | yes | - | yes | yes | 3.7s (0s) |
| Q18 | compute_bounds | yes | yes | - | yes | yes | 2.3s (0s) |
| Q19 | - | yes | yes | - | yes | yes | 0.5s (0s) |
| Q20 | - | yes | yes | - | - | yes | 0.4s (0s) |

## Failures (for analysis)

None.
