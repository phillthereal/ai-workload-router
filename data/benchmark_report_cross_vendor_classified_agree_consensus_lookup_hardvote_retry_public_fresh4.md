# AI Workload Router — Benchmark Report

**LIVE RESULTS** — every model in this run made real provider API calls (Anthropic/OpenAI/DeepSeek), cached to disk under `.cache/` for free, reproducible re-runs. The `rubric_judge` scores came from the real claude-opus-4-8 judge.

Run group: `20261125T120300-4ac70616`

## Strategy comparison

| Strategy | Total cost (USD) | Mean quality | N |
|---|---|---|---|
| router | $0.237701 | 0.838 | 300 |
| frontier_only (baseline) | $2.186800 | 0.853 | 300 |

## Headline

- **Cost reduction vs baseline:** 87.6% (net of routing overhead)
- **Quality retention:** 98.2% of baseline
- **Hypothesis (>= 40% cost reduction, >= 95% quality retention): PASSED**

## Routing overhead

This run predicted each task's `(task_type, difficulty)` from the prompt, rather than reading a hand-authored label. That is what a real deployment has — and it means the router costs money to run. That cost is charged against the savings below, not excluded from them.

| Metric | Value |
|---|---|
| Router model spend | $0.237701 |
| Routing spend (classifier and discarded answers) | $0.033323 |
| **Router total, net** | **$0.271024** |
| Cost reduction, gross | 89.1% |
| **Cost reduction, net** | **87.6%** |
| **Routing overhead as % of savings** | **1.7%** |
| Classifier agreement with hand labels | 99.0% |

*Agreement is measured against labels authored by one person for this task set. It is a sanity check, not an accuracy benchmark: a disagreement means the classifier and the author differ, not that the classifier is wrong.*

## Latency

Wall-clock latency per run — real on live calls, the stored value on cache replays (see router.adapters.cache).

| Strategy | Mean latency (ms) | Median latency (ms) | N |
|---|---|---|---|
| router | 3248.1 | 2264.1 | 300 |
| frontier_only (baseline) | 4268.0 | 1670.8 | 300 |

- **Router is 23.9% faster** than the frontier_only baseline on average (mean latency).

## At-scale cost projection

Cost per task in this run: router $0.000903, frontier_only (baseline) $0.007289. Projected monthly cost at scale, extrapolating linearly from that per-task rate:

| Volume (requests/month) | Baseline monthly $ | Router monthly $ | Savings/month $ |
|---|---|---|---|
| 100,000 | $728.93 | $90.34 | $638.59 |
| 1,000,000 | $7,289.33 | $903.41 | $6,385.92 |

*Caveat: this projection assumes production traffic resembles this benchmark's task-type/difficulty mix — real traffic will differ, so treat it as directional, not a committed forecast.*

## By task type

| task_type | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| classification | frontier_only | $0.498210 | 0.719 | 96 |
| classification | router | $0.154308 | 0.698 | 96 |
| extraction | frontier_only | $0.187060 | 0.893 | 84 |
| extraction | router | $0.021335 | 0.893 | 84 |
| reasoning | frontier_only | $0.185465 | 0.917 | 48 |
| reasoning | router | $0.024171 | 0.917 | 48 |
| short_generation | frontier_only | $1.316065 | 0.944 | 72 |
| short_generation | router | $0.037888 | 0.909 | 72 |

## By difficulty

| difficulty | strategy | cost | mean_quality | n |
|---|---|---|---|---|
| easy | frontier_only | $0.187060 | 0.893 | 84 |
| easy | router | $0.021335 | 0.893 | 84 |
| hard | frontier_only | $0.122705 | 0.917 | 24 |
| hard | router | $0.021217 | 0.875 | 24 |
| medium | frontier_only | $1.877035 | 0.828 | 192 |
| medium | router | $0.195149 | 0.810 | 192 |
