# AI Workload Router — Benchmark Report

**LIVE RESULTS** — every model in this run made real provider API calls (Anthropic/OpenAI/DeepSeek), cached to disk under `.cache/` for free, reproducible re-runs. The `rubric_judge` scores came from the real claude-opus-4-8 judge.

Run group: `20261125T100819-172ebd73`

## Strategy comparison

| Strategy | Total cost (USD) | Mean quality | N |
|---|---|---|---|
| router | $0.210929 | 0.872 | 300 |
| frontier_only (baseline) | $1.811910 | 0.886 | 300 |

## Headline

- **Cost reduction vs baseline:** 86.7% (net of routing overhead)
- **Quality retention:** 98.4% of baseline
- **Hypothesis (>= 40% cost reduction, >= 95% quality retention): PASSED**

## Routing overhead

This run predicted each task's `(task_type, difficulty)` from the prompt, rather than reading a hand-authored label. That is what a real deployment has — and it means the router costs money to run. That cost is charged against the savings below, not excluded from them.

| Metric | Value |
|---|---|
| Router model spend | $0.210929 |
| Routing spend (classifier and discarded answers) | $0.029479 |
| **Router total, net** | **$0.240408** |
| Cost reduction, gross | 88.4% |
| **Cost reduction, net** | **86.7%** |
| **Routing overhead as % of savings** | **1.8%** |
| Classifier agreement with hand labels | 98.3% |

*Agreement is measured against labels authored by one person for this task set. It is a sanity check, not an accuracy benchmark: a disagreement means the classifier and the author differ, not that the classifier is wrong.*

## Latency

Wall-clock latency per run — real on live calls, the stored value on cache replays (see router.adapters.cache).

| Strategy | Mean latency (ms) | Median latency (ms) | N |
|---|---|---|---|
| router | 2908.0 | 2090.4 | 300 |
| frontier_only (baseline) | 3613.4 | 1625.5 | 300 |

- **Router is 19.5% faster** than the frontier_only baseline on average (mean latency).

## At-scale cost projection

Cost per task in this run: router $0.000801, frontier_only (baseline) $0.006040. Projected monthly cost at scale, extrapolating linearly from that per-task rate:

| Volume (requests/month) | Baseline monthly $ | Router monthly $ | Savings/month $ |
|---|---|---|---|
| 100,000 | $603.97 | $80.14 | $523.83 |
| 1,000,000 | $6,039.70 | $801.36 | $5,238.34 |

*Caveat: this projection assumes production traffic resembles this benchmark's task-type/difficulty mix — real traffic will differ, so treat it as directional, not a committed forecast.*

## By task type

| task_type | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| classification | frontier_only | $0.497015 | 0.823 | 96 |
| classification | router | $0.121810 | 0.833 | 96 |
| extraction | frontier_only | $0.173365 | 0.893 | 84 |
| extraction | router | $0.019126 | 0.893 | 84 |
| reasoning | frontier_only | $0.193515 | 0.958 | 48 |
| reasoning | router | $0.022151 | 0.917 | 48 |
| short_generation | frontier_only | $0.948015 | 0.913 | 72 |
| short_generation | router | $0.047842 | 0.869 | 72 |

## By difficulty

| difficulty | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| easy | frontier_only | $0.173365 | 0.893 | 84 |
| easy | router | $0.019126 | 0.893 | 84 |
| hard | frontier_only | $0.122555 | 0.917 | 24 |
| hard | router | $0.018972 | 0.833 | 24 |
| medium | frontier_only | $1.515990 | 0.879 | 192 |
| medium | router | $0.172831 | 0.867 | 192 |
