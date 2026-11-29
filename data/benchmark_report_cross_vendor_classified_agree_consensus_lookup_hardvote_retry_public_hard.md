# AI Workload Router — Benchmark Report

**LIVE RESULTS** — every model in this run made real provider API calls (Anthropic/OpenAI/DeepSeek), cached to disk under `.cache/` for free, reproducible re-runs. The `rubric_judge` scores came from the real claude-opus-4-8 judge.

Run group: `20261125T113027-522b9f94`

## Strategy comparison

| Strategy | Total cost (USD) | Mean quality | N |
|---|---|---|---|
| router | $0.049932 | 0.900 | 40 |
| frontier_only (baseline) | $0.303635 | 0.975 | 40 |

## Headline

- **Cost reduction vs baseline:** 68.7% (net of routing overhead)
- **Quality retention:** 92.3% of baseline
- **Hypothesis (>= 40% cost reduction, >= 95% quality retention): NOT MET**

## Routing overhead

This run predicted each task's `(task_type, difficulty)` from the prompt, rather than reading a hand-authored label. That is what a real deployment has — and it means the router costs money to run. That cost is charged against the savings below, not excluded from them.

| Metric | Value |
|---|---|
| Router model spend | $0.049932 |
| Routing spend (classifier and discarded answers) | $0.045175 |
| **Router total, net** | **$0.095107** |
| Cost reduction, gross | 83.6% |
| **Cost reduction, net** | **68.7%** |
| **Routing overhead as % of savings** | **17.8%** |
| Classifier agreement with hand labels | 75.0% |

*Agreement is measured against labels authored by one person for this task set. It is a sanity check, not an accuracy benchmark: a disagreement means the classifier and the author differ, not that the classifier is wrong.*

## Latency

Wall-clock latency per run — real on live calls, the stored value on cache replays (see router.adapters.cache).

| Strategy | Mean latency (ms) | Median latency (ms) | N |
|---|---|---|---|
| router | 8753.0 | 5345.1 | 40 |
| frontier_only (baseline) | 3983.6 | 2123.8 | 40 |

- **Router is 119.7% slower** than the frontier_only baseline on average (mean latency).

## At-scale cost projection

Cost per task in this run: router $0.002378, frontier_only (baseline) $0.007591. Projected monthly cost at scale, extrapolating linearly from that per-task rate:

| Volume (requests/month) | Baseline monthly $ | Router monthly $ | Savings/month $ |
|---|---|---|---|
| 100,000 | $759.09 | $237.77 | $521.32 |
| 1,000,000 | $7,590.87 | $2,377.67 | $5,213.20 |

*Caveat: this projection assumes production traffic resembles this benchmark's task-type/difficulty mix — real traffic will differ, so treat it as directional, not a committed forecast.*

## By task type

| task_type | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| classification | frontier_only | $0.002855 | 1.000 | 2 |
| classification | router | $0.000039 | 0.500 | 2 |
| extraction | frontier_only | $0.006700 | 1.000 | 3 |
| extraction | router | $0.000171 | 1.000 | 3 |
| reasoning | frontier_only | $0.292785 | 0.971 | 34 |
| reasoning | router | $0.049672 | 0.912 | 34 |
| short_generation | frontier_only | $0.001295 | 1.000 | 1 |
| short_generation | router | $0.000050 | 1.000 | 1 |

## By difficulty

| difficulty | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| hard | frontier_only | $0.303635 | 0.975 | 40 |
| hard | router | $0.049932 | 0.900 | 40 |
