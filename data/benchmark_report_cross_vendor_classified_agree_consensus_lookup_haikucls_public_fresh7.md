# AI Workload Router — Benchmark Report

**LIVE RESULTS** — every model in this run made real provider API calls (Anthropic/OpenAI/DeepSeek), cached to disk under `.cache/` for free, reproducible re-runs. The `rubric_judge` scores came from the real claude-opus-4-8 judge.

Run group: `20261130T081124-db52c63f`

## Strategy comparison

| Strategy | Total cost (USD) | Mean quality | N |
|---|---|---|---|
| router | $0.066761 | 0.826 | 265 |
| frontier_only (baseline) | $1.385075 | 0.832 | 265 |

## Headline

- **Cost reduction vs baseline:** 94.4% (net of routing overhead)
- **Quality retention:** 99.2% of baseline
- **Hypothesis (>= 40% cost reduction, >= 95% quality retention): PASSED**

## Routing overhead

This run predicted each task's `(task_type, difficulty)` from the prompt, rather than reading a hand-authored label. That is what a real deployment has — and it means the router costs money to run. That cost is charged against the savings below, not excluded from them.

| Metric | Value |
|---|---|
| Router model spend | $0.066761 |
| Routing spend (classifier and discarded answers) | $0.010549 |
| **Router total, net** | **$0.077310** |
| Cost reduction, gross | 95.2% |
| **Cost reduction, net** | **94.4%** |
| **Routing overhead as % of savings** | **0.8%** |
| Classifier agreement with hand labels | 98.1% |

*Agreement is measured against labels authored by one person for this task set. It is a sanity check, not an accuracy benchmark: a disagreement means the classifier and the author differ, not that the classifier is wrong.*

## Latency

Wall-clock latency per run — real on live calls, the stored value on cache replays (see router.adapters.cache).

| Strategy | Mean latency (ms) | Median latency (ms) | N |
|---|---|---|---|
| router | 2360.3 | 1614.6 | 265 |
| frontier_only (baseline) | 2791.0 | 1519.2 | 265 |

- **Router is 15.4% faster** than the frontier_only baseline on average (mean latency).

## At-scale cost projection

Cost per task in this run: router $0.000292, frontier_only (baseline) $0.005227. Projected monthly cost at scale, extrapolating linearly from that per-task rate:

| Volume (requests/month) | Baseline monthly $ | Router monthly $ | Savings/month $ |
|---|---|---|---|
| 100,000 | $522.67 | $29.17 | $493.50 |
| 1,000,000 | $5,226.70 | $291.74 | $4,934.96 |

*Caveat: this projection assumes production traffic resembles this benchmark's task-type/difficulty mix — real traffic will differ, so treat it as directional, not a committed forecast.*

## By task type

| task_type | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| classification | frontier_only | $0.500725 | 0.760 | 96 |
| classification | router | $0.010913 | 0.740 | 96 |
| extraction | frontier_only | $0.186410 | 0.821 | 84 |
| extraction | router | $0.025834 | 0.833 | 84 |
| reasoning | frontier_only | $0.187140 | 0.958 | 48 |
| reasoning | router | $0.013847 | 0.938 | 48 |
| short_generation | frontier_only | $0.510800 | 0.881 | 37 |
| short_generation | router | $0.016167 | 0.888 | 37 |

## By difficulty

| difficulty | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| easy | frontier_only | $0.186410 | 0.821 | 84 |
| easy | router | $0.025834 | 0.833 | 84 |
| hard | frontier_only | $0.113850 | 0.958 | 24 |
| hard | router | $0.009677 | 0.917 | 24 |
| medium | frontier_only | $1.084815 | 0.819 | 157 |
| medium | router | $0.031249 | 0.808 | 157 |
