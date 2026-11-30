# Should Haiku-for-classification become the default? Test plan

Fixed before any model has answered these tasks, so the test can't be chosen after seeing a number. It follows [the Haiku-for-classification-only test](HAIKU_CLASSIFICATION_ONLY_TEST.md), which held up on 300 tasks but compared only with the router, used the task file's own labels, and had no Opus arm.

## The question

On new public tasks, does the default rule with the opt-in `haiku_classification` setting turned on still clear the project's bar against Claude Opus 4.8, cost clearly less than the default rule, and lose no quality against it?

If yes, the setting becomes the default. If no, it stays opt-in.

## What is different from the earlier test

- The setting itself is tested, as built (`RulesPolicy`, `run_benchmark.py --haiku-classification`). It decides what counts as classification from the free lookup's predicted type, not from the task file's label.
- Both arms are compared with Claude Opus 4.8 alone on the same tasks, so "quality kept" and "% cheaper" can be stated for each.

## The file

`data/public/benchmark/tasks_public_fresh7.json`: **265 tasks, not 300.** Built by `python build_public_tasks.py --fresh=7 --allow-short-ifeval`. It is the next unused batch in each dataset's seeded order: Banking77 96, SQuAD v2 84, GSM8K 24, MMLU-Pro 24, and the last 37 unused IFEval rows. IFEval has 541 usable rows and the earlier files used 504 of them, so a full batch of 72 does not exist. I did not top the file up from another dataset. Short writing is therefore 14% of this file instead of 24%, and IFEval is now used up: no further batch can be built this way.

The new `--allow-short-ifeval` flag is opt-in. Without it the build stops as before, and rebuilding batch 6 with the changed script gives a byte-identical file.

Checked before freezing, with no model called and no answer looked at: its 265 ids appear in no other task file in `data/` or `data/public/benchmark/`; none of its prompts matches another task file exactly (after whitespace is normalised); none of its 84 SQuAD questions matches another file's question; none of its prompts or ids is in `src/router/lookup_tasks.json`; there are no duplicates inside the file. All overlaps were 0.

SHA-256 of the file: `86008ee7afe18ced812595af63a2e25733c218ec02c94347394604e3cf2a4b9c`

Frozen in the commit that adds this plan, on 29 Nov 2026. The file hash above is the durable proof: commit hashes change when a branch is rebuilt for publishing.

## One thing seen before the run

The free lookup was run on the file (no model call, no cost). It predicted the file's own type label on 260 of 265 tasks. All 96 classification tasks were predicted as classification, and no other task was. So the setting will change the route of exactly those 96 tasks. The other 169 tasks get identical answers in both arms and can only tie.

## Arms

Each runs once, in the same checkout, one after the other, so the second reuses the first's stored answers.

- (a) The default rule: `python run_benchmark.py --tasks data/public/benchmark/tasks_public_fresh7.json --workers 4 --max-spend 3.00`. This also pays for the Opus 4.8 answers and the judge scores.
- (b) The default rule with the setting on: the same command with `--haiku-classification --max-spend 0.50`.

## What will be reported

By `experiments/t40_haiku_default.py`, from the run log:

- Per arm, against Opus 4.8: total cost (routing cost included, list prices), % cheaper (net) and quality kept, each with a 99% range, and whether the project bar is met.
- Between the arms: the difference in mean quality, (b) minus (a), with a 99% paired-bootstrap range over tasks (`router.benchmark.stats.bootstrap`, `alpha=0.01`, fixed seed), overall and on the 96 classification tasks; the cost of (b) as a share of (a); how many tasks changed route.

## Pass rule

Fixed now. The setting becomes the default only if all three hold:

1. Arm (b) meets the project bar against Opus 4.8 at the point estimate, the same bar the default rule is held to: at least 40% cheaper (net) and at least 95% of quality kept.
2. Arm (b) costs at most 60% of arm (a).
3. The low end of the 99% range of the overall quality difference, (b) minus (a), is above -0.03.

If any one fails, the setting stays opt-in and this page says which one failed. Rules 2 and 3 are the earlier test's rules, unchanged.

If it passes, the default changes in a separate commit after the result, and the headline is restated with both figures: the default rule as it was, and the default rule with the setting on.

## Run once

I run each arm once. No retuning, and no second run to get a better number. The stop rules of [`BENCHMARK_PLAN.md`](BENCHMARK_PLAN.md) apply: a capped run stops, and writes no report, when too little of the cap is left, a classifier call falls back to the keyword heuristic, a judge call fails, a provider returns an error, or any answer is marked simulated. A stopped run is reported as stopped. A restart reuses stored answers and is named as a restart.

## Budget

Hard caps: $3.00 for arm (a) and $0.50 for arm (b). Expected about $2.30 and $0.03. The owner approved up to $4.00 for this test on 29 Nov 2026.

## Known limits

- 265 tasks, with fewer short-writing tasks than the earlier files. The overall figures are not directly comparable with the 300-task runs.
- One run per arm. The ranges cover the choice of tasks, not run-to-run variation in the answers.
- Only the 96 Banking77 tasks differ between the arms, and they are one kind of classification (77 banking intents). The result says little about other classification work.
- Public tasks. The models may have seen them in training.
- The same file is used by [the learned-router test](LEARNED_ROUTER_TEST.md). Both plans were fixed before any model answered it.

## Result (30 Nov 2026)

**The setting stays opt-in. It failed rule 3 by a small margin.**

Both arms ran once, with no stop and no restart. Run groups: default rule `20261130T080056-28a98709`, with the setting on `20261130T081124-db52c63f`. Real spend $1.7752 and $0.0111, $1.7863 in all. No classifier fallback; 4 answers hit the 1,024-token limit in each arm. Full table: [`data/t40_haiku_default_20261130T080056-28a98709_20261130T081124-db52c63f.md`](../data/t40_haiku_default_20261130T080056-28a98709_20261130T081124-db52c63f.md).

| Arm | Cost | % cheaper than Opus 4.8 (net) | Quality kept |
|---|---|---|---|
| Default rule | $0.2232 | 83.9% [78.1, 88.5] | 100.1% [95.0, 105.4] |
| Setting on | $0.0773 | 94.4% [92.9, 95.5] | 99.2% [93.5, 105.0] |

Opus 4.8 alone cost $1.3851 on these tasks. Ranges are 99%.

| Rule | Needed | Got | |
|---|---|---|---|
| 1. Bar against Opus 4.8, setting on | at least 40% cheaper and 95% kept | 94.4% and 99.2% | passed |
| 2. Cost against the default rule | at most 60% | 34.6% [24.1, 49.6] | passed |
| 3. Quality against the default rule, low end of the 99% range | above -0.03 | -0.034 (difference -0.0075, range -0.034 to +0.015) | **failed** |

What happened on the 96 classification tasks, the only ones that changed: Haiku 5.5 alone was right where the default rule was wrong on 2, wrong where it was right on 4, and the same on 90. Mean quality 0.740 against 0.760. The other 169 tasks tied, as they had to.

Read plainly: the setting cut the router's cost to about a third and the measured quality loss is small (under one point overall), but this test cannot rule out a loss of more than three points, and that was the rule. The earlier test on `fresh6` went the other way (+0.020). Two tests, opposite signs, both inside each other's ranges: the honest summary is "much cheaper, quality about the same, not shown to be safe as a default". The default rule is unchanged.

The default rule scored 0.760 on classification here, and Opus 4.8 alone scored the same 0.760, so the lower classification scores in this file come from this batch of Banking77 messages, not from the setting.
