# Held-out exam plan

Fixed before any run of these tasks and before any paid run of the hard-task work, so the test can't be chosen after seeing a number. This is the same idea as [the public benchmark plan](BENCHMARK_PLAN.md), applied to tasks that no rule was ever tuned or chosen on.

## The question

Does the default rule's result hold on 300 public tasks that no rule was ever tuned or chosen on?

## The file

`data/public/benchmark/tasks_public_fresh4.json`: 300 tasks, built by `python build_public_tasks.py --fresh=4`. It is the next unused batch in each dataset's seeded order: Banking77 96, SQuAD v2 84, IFEval 72, GSM8K 24 and MMLU-Pro 24, the same shares as the other 300-task files. The build stops if a dataset has moved from its pinned version, and calls no model. I built it twice and got identical bytes.

Before freezing it I checked that its 300 ids are not used in any other task file in `data/`, that none of its prompts matches another task file exactly (after whitespace is normalised), and that none of its 84 SQuAD questions matches another file's question. No model was called and I did not look at any answer or at which tasks look hard.

Timing, exactly: it was committed at 11:25 on 25 Nov 2026. Six minutes earlier, at 11:19, the hard-task work had committed an offline note (`eb9a7d4` on its own branch) that replayed old answers on other task files and found nothing worth changing in the rule. So one offline finding existed when this file was frozen, and it changed no rule. The two optional switches in arm (b) had not been written yet, and no paid run of the hard-task work had started. Neither piece of work opened this file. The commit hash and its timestamp are the proof.

Frozen in commit: c18106888412a1d08e5df3c74182b3a6c3f55e54

The file is shared under CC-BY-SA-4.0 like the rest of that folder.

## Arms

Each arm is compared with sending every task to Claude Opus 4.8.

- (a) The default rule exactly as published on GitHub `main` at `65455c7`.
- (b) Exploratory: the default rule with both optional switches from the hard-task work turned on (`--retry-truncated`: a cut-off answer is asked for once more with a 4,096-token ceiling, in both arms; `--hard-vote`: on a reasoning task the lookup calls hard, GPT-4o mini must agree with the other two cheap models, otherwise Sonnet 5.5 decides). Its baseline is all-Opus with the same retry. The commit that holds these switches is written in below before the run.

## Final rule

Written on 25 Nov 2026 at 11:30, before the hard-task work had run its own test on the hard set, so that result could not sway this choice.

**The final rule is arm (a): the default rule as published at `65455c7`, unchanged.** The hard-task investigation could not justify changing it from the data it was allowed to tune on (see [`HARD_TASK_RULE.md`](HARD_TASK_RULE.md)). The pass bar applies to arm (a) only. Arm (b) is reported beside it and labelled exploratory. It cannot replace the headline, whatever it shows.

Written on 25 Nov 2026, before the run: arm (b) had not been run; it needed about $1.2 more than this exam's $3.00 share (the retry re-asks cut-off Opus answers at a higher ceiling). Update, after the arm (a) run: the owner has since funded it ($1.30). It will be run after this result is committed and reported in its own dated section. It is exploratory and cannot replace arm (a).

## Pass bar

Unchanged from the earlier plans: at least 40% cheaper and at least 95% of Opus quality on all 300 tasks. The 24 hard tasks (the MMLU-Pro ones) are reported separately and have no bar of their own. The result on them is stated whatever it is.

## Ranges

99% ranges, from a paired bootstrap, the same method as the published table.

## Run once

I run it once. No retuning after it, and no second run to get a better number. The stop rules of `docs/BENCHMARK_PLAN.md` apply. A capped run stops, and writes no report, when:

- less than $0.10 of the cap is left
- a classifier call falls back to the keyword heuristic
- a judge call fails or its reply has no line that is just a score
- a provider returns an error
- any answer is marked simulated

A run stopped by a guard rail is reported as stopped. A restart reuses cached answers and is named as a restart.

## Budget

Hard cap $3.00 for this exam, inside the owner's $20 cap for the wave. $2.6602 of the $3.00 was spent on arm (a).

## Known limits

- A separate test ([`BASELINES.md`](BASELINES.md)) found one cheap model alone matched the router on the sibling set. This exam did not include single-model arms, so it says nothing about that.
- These are public datasets, and the models may have seen them in training, so scores may look better than on private work.
- Answers are capped at 1,024 tokens. A cut-off answer loses its `Answer:` line and scores 0.
- The judge is the softest score: it reads IFEval's instructions but does not check them with code.
- The free lookup was built from sibling batches of the same datasets, so these tasks are new but their kind is familiar.

## Result

The run stopped once on its spend cap and was restarted from cached answers, as the stop rules allow. The restart is named as a restart.

- First attempt, 25 Nov 2026, run group `20261125T114359-b93d9c84`: `--workers 4 --max-spend 2.90`. The spend guard stopped it (its $0.10 reserve per worker). The router arm was complete (300 tasks) and the all-Opus arm was at 264 of 300. Real spend $2.5069. No report.
- Restart, run group `20261125T115927-4ae66304`: `--workers 1 --max-spend 0.49`. It replayed the 564 cached answers of the first attempt and paid for the 36 missing Opus answers, so no answer was asked twice and nothing was chosen between attempts. It completed. Real spend $0.1533, 0 classifier fallbacks, 8 truncated answers.
- Total real spend for the exam: $2.6602. Router $0.2261 for answers plus $0.0252 routing; all-Opus $1.9124.

**Headline (arm (a), the default rule, all 300 tasks):** 86.9% cheaper than all-Opus (99% range 82.2 to 90.5) and 98.5% of Opus quality (99% range 93.9 to 103.2). The pass bar (at least 40% cheaper and at least 95% of Opus quality) was met on the average. The low end of the quality range is 93.9%, below 95%, so the quality part is not shown with 99% certainty. Mean quality was 0.833 for the router and 0.846 for Opus. Routing overhead is 1.5% of the savings (gross cut 88.2%, net 86.9%).

| Group | Tasks | Cheaper (99% range) | Quality kept (99% range) | Mean quality router / Opus |
|---|---|---|---|---|
| All | 300 | 86.9% [82.2, 90.5] | 98.5% [93.9, 103.2] | 0.833 / 0.846 |
| Reasoning | 48 | 87.4% [72.4, 94.6] | 100.0% [91.1, 109.8] | 0.917 / 0.917 |
| Extraction | 84 | 85.8% [80.9, 90.2] | 100.0% [92.1, 109.7] | 0.893 / 0.893 |
| Classification | 96 | 66.5% [53.8, 77.3] | 97.1% [85.9, 107.8] | 0.698 / 0.719 |
| Short writing | 72 | 96.7% [96.3, 97.1] | 97.3% [88.4, 106.8] | 0.888 / 0.913 |
| Hard 24 | 24 | 84.5% [60.0, 95.3] | 95.5% [81.0, 100.0] | 0.875 / 0.917 |

Ranges come from `experiments/rerun_ranges.py` (paired bootstrap, alpha 0.01) on the restart's run group. Every group's quality range includes values below 95%, and every group's range is wide.

**Weakest group.** Classification is the weakest: quality kept 97.1% and the cheapest saving, 66.5%. Both arms score low there (0.698 router, 0.719 Opus), so this set's classification tasks were harder for every model I ran, not only the router. I do not have a supported cause beyond that.

**Hard 24.** They kept 95.5% of Opus quality here, against 90.9% on the sibling set's 25 Nov run. The range here is 81.0 to 100.0, so 24 tasks cannot settle the hard-task question.

**Against the sibling set.** The 5 Nov run there gave 86.4% cheaper and 98.7% quality kept. The 25 Nov run gave 86.7% [81.4, 90.9] cheaper and 98.4% [94.2, 102.6] kept. This exam gives 86.9% [82.2, 90.5] and 98.5% [93.9, 103.2]. All three ranges overlap heavily. The result on new tasks is in line with the earlier ones, and it has the same wide quality range.

This was run once (with the one restart above) and will not be rerun. Full report: `data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh4.md`.

## Exploratory arm (b), 25 Nov 2026

This is not the exam result. It is the default rule with both optional switches on (`--retry-truncated --hard-vote`), run once on the same 300 tasks after the result above was committed (`2724947`). The switches come from the hard-task work, merged into this branch in `78f9934`. Run group `20261125T120300-4ac70616`, `--workers 1 --max-spend 1.30`, real spend $0.4167. Its baseline is all-Opus with the same retry. Ranges are 99%, same method.

| Tasks | Number | Cost cut [99% range] | Quality kept [99% range] | Mean quality, router / Opus |
|---|---|---|---|---|
| All | 300 | 87.6% [82.9, 91.1] | 98.2% [93.7, 102.8] | 0.838 / 0.853 |
| Reasoning | 48 | 81.2% [63.8, 92.3] | 100.0% [91.1, 109.8] | 0.917 / 0.917 |
| Extraction | 84 | 85.8% [80.9, 90.2] | 100.0% [92.1, 109.7] | 0.893 / 0.893 |
| Classification | 96 | 66.5% [53.8, 77.3] | 97.1% [85.9, 107.8] | 0.698 / 0.719 |
| Short writing | 72 | 96.7% [95.8, 97.5] | 96.2% [88.3, 103.8] | 0.909 / 0.944 |
| Hard | 24 | 75.2% [46.7, 91.5] | 95.5% [81.0, 100.0] | 0.875 / 0.917 |

What the switches did, from the run's own lines and the run log:

- **The hard vote changed no score.** It was asked on 21 tasks and sent 4 to Sonnet 5.5. Every reasoning score is the same as in arm (a). It only added cost: the saving on reasoning fell from 87.4% to 81.2%, and on the 24 hard tasks from 84.5% to 75.2%.
- **The retry helped both sides, and all-Opus more.** The router retried 6 cut-off answers and 3 of its scores rose (all short writing). All-Opus retried 8 cut-off answers, all short writing, and 6 of its scores rose. So mean quality went up in both arms (router 0.833 to 0.838, Opus 0.846 to 0.853) and quality kept slipped from 98.5% to 98.2%.
- **The saving looks a little better (86.9% to 87.6%) only because the baseline got dearer.** The retried Opus answers cost more ($1.9124 to $2.1868), and the router's own cost rose too ($0.2513 to $0.2710 net).
- The low end of the quality range is 93.7%, below 95, as in arm (a).

So on unseen tasks neither switch earned its place. The retry is a fairer way to score long answers, since cut-off answers were hurting the all-Opus baseline more than the router. The hard vote did nothing useful here. Both stay off by default, as decided before the run.

Budget: arm (a) $2.6602 plus arm (b) $0.4167 is $3.0769. The owner raised this exam's allowance by $1.30 for arm (b) before it ran.
