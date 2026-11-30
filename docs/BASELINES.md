# Does the router beat just using one model?

**Short answer: not on these tasks, but yes on the held-out ones (see "The same check on the held-out tasks" below).** Claude Haiku 5.5 on its own, with thinking off, answered all 300 tasks
for $0.0396. The router spent $0.2404, about six times as much. On quality I cannot tell the two apart: the router
scored 0.872 and Haiku 5.5 scored 0.867. The router's lead is +0.005, and its 99% range runs from -0.038 to
+0.048, so the true lead could be zero or a small loss. At this price, using one model for everything works as
well as my router does and costs less.

![Scatter of cost against quality for the router and its baselines: Claude Haiku 5.5 alone costs a sixth of the router and scores about the same, while the router sits on the no-skill line between Haiku and Sonnet. This is the older task set; on the held-out set the router beat Haiku.](img/cost_quality_public_fresh2.svg)

Regenerate the chart with `python scripts/make_cost_quality_chart.py data/baseline_ladder_public_fresh2.json docs/img/cost_quality_public_fresh2.svg`.

Two 2026 studies of LLM routers found that most routers do not beat simply using the best single model. Until
now I only compared mine with "send everything to Claude Opus 4.8". This page adds the comparisons that sink most
routers, all run on the same 300 public tasks.

Source for every number below, unless I name another: `data/baseline_ladder_public_fresh2.md` (the generated
report). Its machine-readable twin is `data/baseline_ladder_public_fresh2.json`, and every row behind it is in
`data/baseline_ladder_public_fresh2_per_task.csv`.

- Router and Opus 4.8 arms: run group `20261125T100819-172ebd73`
- Single-model arms: run group `20261125T112519-7e7a0b1a`

Both groups are in my local run log, `data/runs.db`, which is not committed.

## Every arm

| arm | effort | cost | cost cut vs Opus | mean quality | quality kept | n | truncated |
|---|---|---:|---:|---:|---:|---:|---:|
| single:claude-haiku-5-5 | off | $0.0396 | 97.8% | 0.867 | 97.9% | 300 | 12 |
| single:gpt-4o-mini | none | $0.0310 | 98.3% | 0.792 | 89.5% | 300 | 1 |
| single:deepseek-chat | none | $0.0687 | 96.2% | 0.819 | 92.4% | 300 | 11 |
| single:claude-sonnet-5-5 | off | $0.8690 | 52.0% | 0.882 | 99.5% | 300 | 19 |
| frontier:claude-opus-4-8 | none | $1.8119 | 0.0% | 0.886 | 100.0% | 300 | 10 |
| router | per rule | $0.2404 | 86.7% | 0.872 | 98.4% | 300 | 6 |
| random |  | $0.5640 | 68.9% | 0.849 | 95.9% | 300 |  |
| oracle:match-frontier |  | $0.0684 | 96.2% | 0.921 | 103.9% | 300 |  |
| oracle:best-answer |  | $0.0717 | 96.0% | 0.951 | 107.4% | 300 |  |

How to read the columns:
- "Cost" is the list price of the answers over the 300 tasks. For the router it includes the calls it makes to
  decide where a task goes.
- "Quality kept" is mean quality as a share of Opus 4.8's.
- "Truncated" counts answers that used the whole 1,024-token output limit.
- "Random" means picking one of the five models at random for each task. Its row is the exact expected value,
  not a sample.

## Against each single model

The router clearly beats the two cheapest models outside Anthropic: GPT-4o mini by +0.079 (99% range +0.031 to
+0.129) and DeepSeek Chat by +0.053 (+0.013 to +0.097). Against everything else it cannot be told apart on
quality:
- Haiku 5.5, as above.
- Sonnet 5.5: -0.010 (-0.051 to +0.030), while Sonnet costs $0.8690.
- Opus 4.8: -0.014 (-0.052 to +0.023), while Opus costs $1.8119.

The router is much cheaper than the last two. But Haiku 5.5 is cheaper than the router and just as good.

## The no-skill line

Picture each single model as a point (cost, quality). Any point on a straight line between two of them can be
reached by tossing a weighted coin between those two models for each task. That takes no routing skill at all.
At the router's cost, the best such coin toss is Haiku 5.5 with probability 0.758 and Sonnet 5.5 otherwise. Its
expected quality is 0.871. The router scored 0.872, a difference of +0.001 (99% range -0.038 to +0.039). The
router is not distinguishable from a coin toss that has no skill.

## The oracles

An oracle sees every model's score on every task and picks afterwards. It is a ceiling, not something a real
router can do.
- Cheapest model that scores at least as well as Opus 4.8 on each task: $0.0684, quality 0.921.
- Best score any model got on each task (cheapest model among ties): $0.0717, quality 0.951.

Both cost less than a third of the router and score higher. GPT-4o mini "wins" 205 to 208 of the 300 tasks because it is the
cheapest model that gets them right. So the five models together hold far more skill than the router finds: it
does not yet know, before answering, which cheap model will get a task right. Part of that gap is luck rather
than skill, though. On 300 tasks with right-or-wrong scores, some model gets many tasks right by chance, and an
oracle collects every lucky hit.

## The same check on the held-out tasks: the answer flipped

Added later on 25 Nov 2026. The result above comes from one task set, so I ran Claude Haiku 5.5 alone (thinking off, same settings) on the 300 held-out exam tasks (`data/public/benchmark/tasks_public_fresh4.json`), which no rule was tuned on. Only Haiku was run there, not the other single models. Router and Opus 4.8 rows: run group `20261125T115927-4ae66304`. Haiku rows: run group `20261125T122431-113f9706`. Source: `data/baseline_ladder_public_fresh4.md`. Real spend $0.3411.

| arm | cost | mean quality | answers at the 1,024-token limit |
|---|---:|---:|---:|
| Claude Haiku 5.5 alone | $0.0424 | 0.776 | 17 |
| Router | $0.2514 | 0.833 | 4 |
| Claude Opus 4.8 alone | $1.9124 | 0.846 | 8 |

**Here the router clearly beat Haiku alone.** Its lead is +0.057, with a 99% range of +0.013 to +0.101, so the range does not include zero. It also beat a coin toss between Haiku and Opus at the same cost (+0.049, range +0.009 to +0.090). Haiku is still about a sixth of the router's cost.

By task type, mean quality for Haiku / router / Opus: classification 0.667 / 0.698 / 0.719, extraction 0.821 / 0.893 / 0.893, reasoning 0.917 / 0.917 / 0.917, short writing 0.775 / 0.888 / 0.913. Haiku fell behind on short writing and extraction. On the older set its short-writing score was 0.850. I have not checked how much of the drop comes from its 17 cut-off answers.

**What I can and cannot say now.** On one set of 300 tasks Haiku alone matched the router. On another it lost by a clear margin. Each arm ran once on each set. So "one cheap model is enough" is not established, and neither is "the router beats the best cheap model". The honest reading is that Haiku alone is much cheaper and sometimes as good, and that the router's extra cost bought quality on one set of two. The chart above shows the older set only.

## A third data point: 265 new tasks (30 Nov 2026)

The same question on a third file, `tasks_public_fresh7.json`: 265 tasks, not 300 (IFEval ran out; short writing is 14% of it), so it is not directly comparable with the two above. Fresh2: Haiku alone matched the router. Fresh4: the router clearly beat Haiku. Fresh7: the default rule led Haiku 5.5 alone and DeepSeek alone by about 4.5 points (0.833 against 0.788 for both), but the low end of the 99% range is at zero in both cases, so the lead is borderline, not clear. It matched Opus 4.8 alone (0.833 against 0.832) at 16% of its cost. Single-model run group `20261130T081206-5474ee66`; full ladder in [`data/baseline_ladder_public_fresh7.md`](../data/baseline_ladder_public_fresh7.md). Three sets, three answers, one run each; the question is still not settled. The same run also tested a learned selector, which did not pass ([`LEARNED_ROUTER_TEST.md`](LEARNED_ROUTER_TEST.md)).

## Caveats

- **One run.** Each arm ran once. The 99% ranges cover the choice of tasks, not run-to-run variation in the
  models' answers.
- **Public tasks.** The task set is `data/public/benchmark/tasks_public_fresh2.json`: 96 classification, 84
  extraction, 72 short writing and 48 reasoning tasks, 24 of them hard (from MMLU-Pro). Other traffic could give
  a different answer.
- **1,024-token output limit.** Every arm answered under the same limit. Answers that hit it: Sonnet 5.5 19,
  Haiku 5.5 12, DeepSeek Chat 11, Opus 4.8 10, router 6, GPT-4o mini 1. A cut-off answer usually scores lower, so
  this slightly penalises Sonnet and Haiku.
- **Thinking off.** Haiku 5.5 and Sonnet 5.5 ran with thinking off, which is how the router's default rule calls
  them (`src/router/api.py`, consensus step). The other models, and Opus 4.8, ran with no effort setting.
- **Prices.** All costs are list prices from `src/router/config.py`. DeepSeek is priced at its peak rate on
  purpose, so its cost is an upper bound.
- **The judge.** The 72 short-writing answers were scored by Claude Opus 4.8 acting as judge. That is the softest
  score here; every other task is scored against a fixed final answer.
- **Fresh and replayed answers.** Before the run, the local answer cache already held some single-model answers
  in exactly this request shape (from the pre-run estimate): DeepSeek Chat 219, GPT-4o mini 104, Haiku 5.5 51,
  Sonnet 5.5 2. Those replayed free and are priced at list price like the fresh ones. All other single-model
  answers were fresh calls. The router and Opus 4.8 rows come from the earlier run group named above.
- **What it cost.** The single-model run itself really spent $1.8058 in total, for fresh answers, judge calls and
  the pre-run model checks (the program's own "Real spend" line).

To rebuild the three files from the run log with no model call:

```
python run_baselines.py --tasks data/public/benchmark/tasks_public_fresh2.json \
    --router-run-group 20261125T100819-172ebd73 --from-run-group 20261125T112519-7e7a0b1a
```
