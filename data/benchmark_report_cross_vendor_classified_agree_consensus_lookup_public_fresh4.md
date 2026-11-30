# AI Workload Router — Benchmark Report

**LIVE RESULTS** — every model in this run made real provider API calls (Anthropic/OpenAI/DeepSeek), cached to disk under `.cache/` for free, reproducible re-runs. The `rubric_judge` scores came from the real claude-opus-4-8 judge.

Run group: `20261125T115927-4ae66304`

## Strategy comparison

| Strategy | Total cost (USD) | Mean quality | N |
|---|---|---|---|
| router | $0.226129 | 0.833 | 300 |
| frontier_only (baseline) | $1.912395 | 0.846 | 300 |

## Headline

- **Cost reduction vs baseline:** 86.9% (net of routing overhead)
- **Quality retention:** 98.5% of baseline
- **Hypothesis (>= 40% cost reduction, >= 95% quality retention): PASSED**

## Routing overhead

This run predicted each task's `(task_type, difficulty)` from the prompt, rather than reading a hand-authored label. That is what a real deployment has — and it means the router costs money to run. That cost is charged against the savings below, not excluded from them.

| Metric | Value |
|---|---|
| Router model spend | $0.226129 |
| Routing spend (classifier and discarded answers) | $0.025242 |
| **Router total, net** | **$0.251370** |
| Cost reduction, gross | 88.2% |
| **Cost reduction, net** | **86.9%** |
| **Routing overhead as % of savings** | **1.5%** |
| Classifier agreement with hand labels | 99.0% |

*Agreement is measured against labels authored by one person for this task set. It is a sanity check, not an accuracy benchmark: a disagreement means the classifier and the author differ, not that the classifier is wrong.*

## Latency

Wall-clock latency per run — real on live calls, the stored value on cache replays (see router.adapters.cache).

| Strategy | Mean latency (ms) | Median latency (ms) | N |
|---|---|---|---|
| router | 2851.4 | 2232.5 | 300 |
| frontier_only (baseline) | 3684.6 | 1670.8 | 300 |

- **Router is 22.6% faster** than the frontier_only baseline on average (mean latency).

## At-scale cost projection

Cost per task in this run: router $0.000838, frontier_only (baseline) $0.006375. Projected monthly cost at scale, extrapolating linearly from that per-task rate:

| Volume (requests/month) | Baseline monthly $ | Router monthly $ | Savings/month $ |
|---|---|---|---|
| 100,000 | $637.47 | $83.79 | $553.67 |
| 1,000,000 | $6,374.65 | $837.90 | $5,536.75 |

*Caveat: this projection assumes production traffic resembles this benchmark's task-type/difficulty mix — real traffic will differ, so treat it as directional, not a committed forecast.*

## By task type

| task_type | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| classification | frontier_only | $0.498210 | 0.719 | 96 |
| classification | router | $0.154308 | 0.698 | 96 |
| extraction | frontier_only | $0.187060 | 0.893 | 84 |
| extraction | router | $0.021335 | 0.893 | 84 |
| reasoning | frontier_only | $0.185465 | 0.917 | 48 |
| reasoning | router | $0.015893 | 0.917 | 48 |
| short_generation | frontier_only | $1.041660 | 0.912 | 72 |
| short_generation | router | $0.034592 | 0.888 | 72 |

## By difficulty

| difficulty | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| easy | frontier_only | $0.187060 | 0.893 | 84 |
| easy | router | $0.021335 | 0.893 | 84 |
| hard | frontier_only | $0.122705 | 0.917 | 24 |
| hard | router | $0.012939 | 0.875 | 24 |
| medium | frontier_only | $1.602630 | 0.816 | 192 |
| medium | router | $0.191854 | 0.802 | 192 |
