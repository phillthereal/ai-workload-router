# The router against the newest Opus alone

This compares my router with Claude Opus 5.5 used alone, because the published numbers use an older, dearer Opus (4.8) as the baseline. **It is not a like-for-like comparison with the Opus 4.8 arm.** Opus 5.5 cannot be run without thinking. Anthropic's documentation says: "Claude Opus 5.5 ... reject `thinking: {type: "disabled"}`. Thinking can't be turned off on these models" (https://platform.claude.com/docs/en/build-with-claude/thinking, read 25 Nov 2026). So the Opus 5.5 arm thinks (adaptive thinking at its default effort, medium), has a higher output ceiling of 8,192 tokens (thinking counts against it; Opus 4.8 ran with 1,024 and no thinking), and its cost includes the thinking tokens. One run, 300 public tasks, real API calls.

## Setup

- Newest Opus: `claude-opus-5-5`, list price $4 input / $20 output per million tokens (https://platform.claude.com/docs/en/about-claude/pricing, 25 Nov 2026). Opus 4.8 is $5 / $25. The prices of Haiku 5.5, Sonnet 5.5 and Opus 4.8 in this repo's config match the documentation.
- Same 300 tasks (`tasks_public_fresh2.json`), same scorer, same judge for the 72 short-writing tasks (Claude Opus 4.8, kept so scores stay comparable; it may favour its own style).
- Router and Opus 4.8 rows: run group `20261125T100819-172ebd73` (the 25 Nov run; the README's 86.4% / 98.7% is the earlier 5 Nov run). Opus 5.5 rows: run group `20261125T115253-edfcede0`, 300 rows, 0 simulated. Prepared in a 24-task pilot (run group `20261125T114556-cd33c322`, $0.3155), whose answers were reused by the full run and whose cost is counted below.
- Spend for this experiment: $3.4191 (the program's "Real spend" for the full run) plus the $0.3155 pilot = **$3.7346**.

## What came out worse than hoped

1. **The newest Opus, as it comes, costs more than Opus 4.8 on these tasks: $3.2893 against $1.8119 (1.8 times), even though its list price is lower.** Thinking tokens are billed as output. Mean output tokens per task: 467 against 160. By task type (Opus 4.8 / Opus 5.5): classification 47 / 165, extraction 14 / 153, reasoning 116 / 267, short writing 512 / 1,368.
2. **Quality kept against it is lower.** Opus 5.5 scores 0.909 against Opus 4.8's 0.886, so the router keeps 95.9% of Opus 5.5's quality (99% range 90.9 to 101.0), against 98.4% (94.2 to 102.6) of Opus 4.8's on the same run group.
3. **The 95% quality bar is met by the point estimate but not with 99% certainty.** The low end is 90.9%. In this run group the low end against Opus 4.8 is also under the bar (94.2%). The 40% cost-cut bar is met either way: the low end is 89.5% against Opus 5.5.
4. Classification is the weak spot against Opus 5.5: 92.0% kept (81.1 to 102.5). The router scored 0.833 there, Opus 5.5 0.906, Opus 4.8 0.823 (so most of that gap is Opus 5.5 being better than Opus 4.8 at classification, not the router getting worse).

## The two baselines side by side

| Arm | Total cost | Mean quality | Mean output tokens | Answers with at least 1,024 output tokens |
|---|---:|---:|---:|---:|
| Router (net of routing), `20261125T100819-172ebd73` | $0.2404 | 0.872 | 116 | 6 |
| Opus 4.8 alone (no thinking, 1,024 ceiling), same group | $1.8119 | 0.886 | 160 | 10 |
| Opus 5.5 alone (thinking, 8,192 ceiling), `20261125T115253-edfcede0` | $3.2893 | 0.909 | 467 | 38 |

The last column is not comparable across the two Opus arms: it counts answers of 1,024 tokens or more, which for Opus 5.5 includes thinking tokens and which Opus 4.8 could not exceed (its ceiling). No Opus 5.5 answer reached 8,192 (longest 5,772).

Router against each baseline, 99% ranges (paired by task, 10,000 resamples):

| Tasks | Number | Cost cut vs Opus 4.8 | Quality kept vs Opus 4.8 | Cost cut vs Opus 5.5 | Quality kept vs Opus 5.5 |
|---|---|---|---|---|---|
| All | 300 | 86.7% [81.4, 90.9] | 98.4% [94.2, 102.6] | 92.7% [89.5, 95.1] | 95.9% [90.9, 101.0] |
| Reasoning | 48 | 82.0% [65.0, 92.6] | 95.7% [83.3, 106.8] | 88.4% [79.1, 95.0] | 97.8% [87.2, 107.3] |
| Extraction | 84 | 86.1% [81.1, 90.3] | 100.0% [91.9, 109.0] | 93.5% [91.4, 95.4] | 100.0% [93.2, 107.2] |
| Classification | 96 | 73.2% [62.0, 83.5] | 101.3% [93.9, 109.6] | 78.7% [70.2, 86.6] | 92.0% [81.1, 102.5] |
| Short writing | 72 | 94.9% [88.4, 97.3] | 95.1% [87.8, 101.9] | 97.6% [94.4, 98.7] | 95.1% [84.8, 106.3] |
| Hard | 24 | 76.4% [50.8, 92.5] | 90.9% [68.2, 115.8] | 87.3% [75.3, 95.7] | 95.2% [73.9, 117.6] |

Mean quality by task type (classification / extraction / reasoning / short writing): router 0.833 / 0.893 / 0.917 / 0.869; Opus 4.8 0.823 / 0.893 / 0.958 / 0.913; Opus 5.5 0.906 / 0.893 / 0.938 / 0.914.

## What changes

Against the newest Opus used as it comes, the saving gets bigger (92.7% instead of 86.7%) because Opus 5.5 with thinking is the dearer arm here, not a cheaper frontier. The price of that is quality kept: 95.9% instead of 98.4%, because Opus 5.5 answers better (0.909). The router still passes the 40% cost-cut bar with room (low end 89.5%). It reaches the 95% quality bar on the point estimate (95.9%), but the low end of the 99% range is 90.9%, so I cannot say with 99% certainty that it clears it. Nothing here says what a cheaper non-thinking setting of Opus 5.5 would do (I did not run one).

The generated ladder report (`data/baseline_ladder_public_fresh2_opus55.md`) says "No single model costs as little as the router". That is true only inside that one-model file. The four cheaper single models are in `docs/BASELINES.md`, and there Haiku 5.5 alone cost less than the router ($0.0396 against $0.2404, quality not separable).

## Caveats

- One run per arm; the 99% ranges cover task sampling only, not run-to-run variation of the models.
- The router itself still escalates to Opus 4.8 on some tasks. It was not rerun with Opus 5.5 inside it.
- The judge is Opus 4.8, which may favour its own style. Judge calls are in the real-spend figure but not in the arm costs above.
- List prices; no discounts, caching or batch pricing.

Rebuild the tables: `python experiments/t21_current_frontier.py --router-run-group 20261125T100819-172ebd73 --baseline-run-group 20261125T115253-edfcede0 --model claude-opus-5-5`. Files: `data/baseline_ladder_public_fresh2_opus55.{md,json}` and `_per_task.csv`.
