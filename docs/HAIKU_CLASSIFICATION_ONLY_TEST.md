# Haiku-for-classification-only test plan

Fixed before any run of these tasks, so the test can't be chosen after seeing a number. Same idea as [the Haiku-for-classification test](HAIKU_CLASSIFICATION_TEST.md), which this follows.

## The question

On 300 new public tasks, does sending classification tasks to Claude Haiku 5.5 alone cost clearly less than the default rule without losing quality?

## The mix

"The mix" here is Claude Haiku 5.5 alone (thinking off) for classification tasks only, and the unchanged default rule for reasoning, extraction and short writing.

Which tasks count as classification is decided by the `task_type` field in the task file, the benchmark's own labels. A live system would use the free lookup's predicted type instead. That is a limit.

## Where the idea came from

From the result of the earlier test, after I had seen it. That test tried Haiku alone on classification and reasoning together and failed its quality rule by the smallest margin. Its own rows showed Haiku alone doing fine on classification (0.854 against the router's 0.823, at a tenth of the cost) and losing 4 reasoning tasks. Read off those same rows, a classification-only mix would have cost $0.101 against the router's $0.198 (51%) with quality +0.010. I chose this variant after seeing those tasks, so that reading proves nothing. This test checks it on tasks nobody has looked at.

## The file

`data/public/benchmark/tasks_public_fresh6.json`: 300 tasks, built by `python build_public_tasks.py --fresh=6`. It is the next unused batch in each dataset's seeded order: Banking77 96, SQuAD v2 84, IFEval 72, GSM8K 24 and MMLU-Pro 24, the same shares as the other 300-task files. The build stops if a dataset has moved from its pinned version, and calls no model.

Before freezing it I checked that its 300 ids are not used in any other task file in `data/` or `data/public/benchmark/`, that none of its prompts matches another task file exactly (after whitespace is normalised), that none of its 84 SQuAD questions matches another file's question, and that none of its prompts or ids is in `src/router/lookup_tasks.json`. All overlaps were 0. No model was called and I did not look at any answer.

Frozen in commit: 5a1d42f09b9cae9903f887a2c5873ffe9ea65dbe

## Arms

Both arms run once, on the same tasks, with `experiments/t25_haiku_classification.py --mix-types classification`.

- (a) The default rule, exactly as it is in this branch, on all 300 tasks.
- (b) Claude Haiku 5.5 alone, thinking off, on the 96 classification tasks only.

The mix's result is assembled from (b) for those 96 tasks and from (a)'s own rows for the other 204. Those 204 tasks have identical answers in both, so they can only tie.

There is no all-Opus arm. This test compares the mix with the router. It says nothing about quality kept versus Opus.

## What will be reported

- Total cost of the router and of the mix (the router's cost includes routing cost; list prices).
- Mean quality of each.
- The difference in mean quality (mix minus router) with a 99% paired-bootstrap range over tasks (`router.benchmark.stats.bootstrap`, `alpha=0.01`, fixed seed), overall and on the 96 classification tasks.

## Pass rule

Fixed now. The mix "holds up" if it costs at most 60% of the router AND the low end of the 99% range of the overall quality difference is above -0.03. If the low end is at or below -0.03 it "does not hold up", whatever the point estimate.

The cost bar is 60%, not the 50% of the earlier test, because this mix changes fewer tasks and so can save less. I set it knowing the earlier rows read 51%. The quality bar is the same as before.

If it holds up, the next step is to consider it as an opt-in policy; nothing becomes the default on one test.

## Run once

I run it once. No retuning, and no second run to get a better number. The stop rules of [`BENCHMARK_PLAN.md`](BENCHMARK_PLAN.md) apply. A capped run stops, and writes no report, when:

- less than $0.10 of the cap is left
- a classifier call falls back to the keyword heuristic
- a judge call fails or its reply has no line that is just a score
- a provider returns an error
- any answer is marked simulated

A run stopped by a guard rail is reported as stopped. A restart reuses cached answers and is named as a restart.

## Budget

Hard cap $0.75. The owner approved about $0.55 on 25 Nov 2026; the earlier test, with one more arm, spent $0.5250.

## Known limits

- Public tasks. The models may have seen them in training, so scores may look better than on private work.
- One run per arm.
- Only 96 tasks differ between the two, all from one dataset (Banking77, 77 intent labels). "Classification" here means that one kind of classification.
- The task labels are used for the split, not the lookup's predictions.
- The variant was chosen after seeing the earlier test's tasks (see above); this file is the only fair test of it.
- The free lookup was built from sibling batches of the same datasets, so these tasks are new but their kind is familiar.

## Result

Run once on 25 Nov 2026, run group `20261125T205207-42d07f17`, `--mix-types classification --workers 1 --max-spend 0.75`. It completed without a stop or restart. Real spend $0.5242. No simulated answer, no classifier fallback. Full report: `data/haiku_classification_test_classification_only_public_fresh6.md`.

**The mix holds up, by the rule fixed above.**

| | Router | Mix |
|---|---|---|
| Cost, 300 tasks | $0.2331 | $0.0899 (38.6% of the router) |
| Mean quality | 0.890 | 0.910 |

Quality difference, mix minus router: +0.020, 99% range -0.007 to +0.050. The rule needs the low end above -0.03; it is -0.007. The cost bar was 60%; the mix came in at 38.6%, so it would also have passed the earlier test's 50% bar.

On the 96 classification tasks, the only ones that differ:

| | Router | Haiku alone |
|---|---|---|
| Mean quality | 0.865 | 0.927 |
| Cost | $0.1538 | $0.0105 |

- Haiku alone was right on 9 tasks the router got wrong and wrong on 3 the router got right; the other 84 scored the same. The difference is +0.063 with a 99% range of -0.021 to +0.156. The range includes zero, so this does not show Haiku is better at classification. It shows it is not clearly worse, at about a fifteenth of the cost.
- Most of the router's cost on this set was classification ($0.154 of $0.233), because a disagreement between its two cheap models sends the task to Opus 4.8. That is where the saving comes from.

A note on the report file: the script printed "at most 50%" in its pass-rule line at run time, because the 60% bar of this plan was not yet an option of the script. I added `--cost-bar` and rebuilt the report from the run log with `--from-run-group` (no model call). Every number is unchanged, and the verdict is the same under either bar.

What this does not say:

- It is one run on one kind of classification (Banking77 intent labels). Other classification work may behave differently.
- The split used the task file's labels. A live system would use the free lookup's guess of the type, which is occasionally wrong.
- It compares the mix with the router, not with all-Opus.

Next step, as fixed above: this is a candidate for an opt-in policy. It is not built, and the default rule is unchanged.

## The opt-in setting (added after the result)

Built on 26 Nov 2026, with no paid call:

- `run_benchmark.py --haiku-classification`, or `default_policy(haiku_classification=True)` in Python.
- A task typed classification is answered by Claude Haiku 5.5 alone, thinking off, with the prompt unchanged. No second model and no Opus. Every other task type is routed exactly as before. A pin to the frontier model still wins.
- It is off by default. Reports from a run with it on get `haikucls` in their file name.

One difference from the test: the test split tasks by the file's own labels, and this setting uses the type the router itself predicts (the free lookup). So the setting as built has only been checked offline with fake models (`tests/test_haiku_classification_option.py`). It has not had a paid run of its own.

**Update, 30 Nov 2026:** the setting as built has since had a paid run of its own, and it was tested as a possible default on 265 other new tasks. It cost 34.6% of the default rule with a quality difference of -0.0075 (99% range -0.034 to +0.015), failed the rule fixed beforehand, and stays opt-in. See [`HAIKU_DEFAULT_TEST.md`](HAIKU_DEFAULT_TEST.md).
