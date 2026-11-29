# Haiku-for-classification test plan

Fixed before any run of these tasks, so the test can't be chosen after seeing a number. Same idea as [the public benchmark plan](BENCHMARK_PLAN.md) and [the held-out exam](HELD_OUT_EXAM.md).

## The question

On 300 new public tasks, does the mix cost much less than the default rule without losing quality?

## The mix

"The mix" is Claude Haiku 5.5 alone (thinking off) for classification and reasoning tasks, and the unchanged default rule for extraction and short writing.

Which tasks count as classification or reasoning is decided by the `task_type` field in the task file, the benchmark's own labels. That is a limit: a live system would use the free lookup's predicted type instead. In earlier runs the lookup agreed with the labels on about 98% of tasks.

## Where the idea came from

Honestly: from a replay of logged answers on two task sets I had already looked at. Nothing was run for it. On the older set the mix replayed at $0.088 and quality 0.875, against the router's $0.240 and 0.872. On the held-out set it replayed at $0.077 and 0.823, against the router's $0.251 and 0.833. I chose the mix after seeing both sets, so the replay proves nothing. This test checks it on tasks nobody has looked at.

## The file

`data/public/benchmark/tasks_public_fresh5.json`: 300 tasks, built by `python build_public_tasks.py --fresh=5`. It is the next unused batch in each dataset's seeded order: Banking77 96, SQuAD v2 84, IFEval 72, GSM8K 24 and MMLU-Pro 24, the same shares as the other 300-task files (96 classification, 84 extraction, 72 short writing, 48 reasoning). The build stops if a dataset has moved from its pinned version, and calls no model. I built it twice and got identical bytes.

Before freezing it I checked that its 300 ids are not used in any other task file in `data/` or `data/public/benchmark/`, that none of its prompts matches another task file exactly (after whitespace is normalised), that none of its 84 SQuAD questions matches another file's question, and that none of its prompts or ids is in `src/router/lookup_tasks.json`. All overlaps were 0. No model was called and I did not look at any answer or at which tasks look hard.

Frozen in commit: 0c3b0f47766f3ba19689f29856d49b609f2e3e85

## Arms

Both arms run once, on the same tasks.

- (a) The default rule, exactly as it is in this branch, on all 300 tasks.
- (b) Claude Haiku 5.5 alone, thinking off, on the 96 classification and 48 reasoning tasks only.

The mix's result is assembled from (b) for those 144 tasks and from (a)'s own rows for the 156 extraction and short-writing tasks. Those 156 tasks have identical answers in both, so they can only tie.

There is no all-Opus arm. This test compares the mix with the router. It says nothing about quality kept versus Opus.

## What will be reported

- Total cost of the router and of the mix (the router's cost is net of routing cost; list prices).
- Mean quality of each.
- The difference in mean quality (mix minus router) with a 99% paired-bootstrap range over tasks (`router.benchmark.stats.bootstrap`, `alpha=0.01`), overall and split by classification and by reasoning.
- Answers at the 1,024-token limit, per arm.

## Pass rule

Fixed now. The mix "holds up" if it costs at most half of the router AND the low end of the 99% range of the quality difference is above -0.03. If the low end is below -0.03 it "does not hold up", whatever the point estimate. If it holds up, the next step is to consider it as an opt-in policy; nothing becomes the default on one test.

## Run once

I run it once. No retuning, and no second run to get a better number. The stop rules of [`BENCHMARK_PLAN.md`](BENCHMARK_PLAN.md) apply. A capped run stops, and writes no report, when:

- less than $0.10 of the cap is left
- a classifier call falls back to the keyword heuristic
- a judge call fails or its reply has no line that is just a score
- a provider returns an error
- any answer is marked simulated

A run stopped by a guard rail is reported as stopped. A restart reuses cached answers and is named as a restart.

## Budget

Hard cap $0.80, approved by the owner on 25 Nov 2026.

## Known limits

- Public tasks. The models may have seen them in training, so scores may look better than on private work.
- One run per arm.
- The judge (Claude Opus 4.8) scores short writing, but those 156 tasks are identical in both arms here, so the judge cannot move the difference.
- The task labels are used for the split, not the lookup's predictions.
- Answers are capped at 1,024 tokens. A cut-off answer loses its `Answer:` line and scores 0.
- The mix was chosen after seeing two earlier sets (see above); this file is the only fair test of it.
- The free lookup was built from sibling batches of the same datasets, so these tasks are new but their kind is familiar.

## Result

Run once on 25 Nov 2026, run group `20261125T171723-eecec8a7`, `--workers 1 --max-spend 0.80`. It completed without a stop or restart. Real spend $0.5250. No simulated answer, no classifier fallback. Full report: `data/haiku_classification_test_public_fresh5.md`.

**The mix does not hold up, by the rule fixed above.** It passed the cost part and missed the quality part by the smallest possible margin.

| | Router | Mix |
|---|---|---|
| Cost, 300 tasks | $0.1982 | $0.0695 (35.1% of the router) |
| Mean quality | 0.874 | 0.871 |

Quality difference, mix minus router: -0.003, 99% range -0.030 to +0.023. The rule needs the low end to be above -0.03. It is exactly -0.03, so it fails. The range is computed with a fixed seed, so rerunning the script on these rows gives the same number. I am not rounding it into a pass.

By type, on the 144 tasks where the two differ:

| Type | Tasks | Router | Haiku alone | Difference (99% range) | Cost router / Haiku |
|---|---|---|---|---|---|
| Classification | 96 | 0.823 | 0.854 | +0.031 [-0.031, +0.104] | $0.1081 / $0.0108 |
| Reasoning | 48 | 0.917 | 0.833 | -0.083 [-0.208, 0.000] | $0.0363 / $0.0049 |

- Classification: Haiku alone was right on 5 tasks the router got wrong and wrong on 2 the router got right, at a tenth of the cost. The range includes zero, so "better" is not shown, only "not clearly worse".
- Reasoning: Haiku alone lost 4 tasks the router got right (3 of the 24 hard MMLU-Pro tasks and 1 GSM8K task) and won none. That is what pulled the mix down.
- No answer hit the 1,024-token limit on these 144 tasks in either arm, so cut-off answers explain nothing here.

What this says: the earlier replay was too kind to Haiku on reasoning. The router's cross-check on reasoning tasks is doing real work, as it did on the held-out set.

What it does not say: that "Haiku for classification only" is proven. From these rows that variant would cost about $0.101 (51% of the router) with quality +0.010, but I am reading that off after seeing the result, on the same tasks. It is an idea for a new test on new tasks, not a finding. The default rule stays unchanged.
