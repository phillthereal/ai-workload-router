# Jev on classification: a first look (plan)

Fixed before any Jev call on these tasks. This is a small first look, not a test with a pass bar: 96 tasks cannot settle anything, and the plan says so up front.

## The question

On the 96 classification tasks of `data/public/benchmark/tasks_public_fresh6.json`, how does Jev compare with Claude Haiku 5.5 alone, and does Jev's confidence tell us which answers to trust?

## What is already known about these tasks

Haiku 5.5 alone and the default router have already answered these 96 tasks (run group `20261125T205207-42d07f17`, see [the classification-only test](HAIKU_CLASSIFICATION_ONLY_TEST.md)): Haiku alone 0.927 for $0.0105, the router 0.865 for $0.1538. I have seen those numbers. I have not run Jev on these tasks, and nothing about Jev is chosen from them: every Jev setting below was fixed earlier, for other work.

## Jev's settings (none chosen here)

- Model: `jev-1.14.0`, the version pinned in `src/router/adapters/typesafe.py`.
- Rulebook: `data/rulebooks/banking77_base.json`, the untuned base rulebook (77 intents, one line each). The earlier learning loop on Banking77 accepted no edit, so this is also its final version.
- Confidence bar: 0.90, the bar calibrated in `docs/JEV_CALIBRATION.md`.
- Input: the customer message only, taken from the task prompt (the text after `Message:`). Jev gets the label list through the rulebook, not through the prompt.
- One decision per task, with one retry if the call fails. Decisions are saved, so a rerun replays them for free. Jev is not perfectly repeatable between runs; the saved decisions are the result.

An earlier calibration on 800 other Banking77 messages used the `jev-latest` alias, not this pinned version: 84.1% right overall, 94.2% right when at least 0.90 sure, covering 71.5%.

## What is compared

All on the same 96 tasks. Haiku's and the router's answers, scores and costs come from the run log; only Jev is called.

1. **Jev alone.** Right if its choice is the task's reference label.
2. **Jev first, Haiku when unsure.** Jev's answer is kept when its top probability is at least 0.90; otherwise Haiku's logged answer is used. Cost is Jev on all 96 plus Haiku on the unsure ones.
3. **Does Jev flag Haiku's mistakes?** A Haiku answer counts as flagged when Jev picks a different label or is under 0.90 sure. Reported: how many of Haiku's wrong answers are flagged, and how many of its right answers are flagged too (false alarms).

## What will be reported

- Accuracy and cost of 1 and 2, beside Haiku alone and the router.
- Jev at the 0.90 bar: how many tasks it covers and how often it is right there.
- The difference in accuracy against Haiku alone for 1 and 2, with a 99% paired-bootstrap range (`router.benchmark.stats.bootstrap`, `alpha=0.01`, fixed seed).
- The counts for 3.

## How it will be read

No pass rule. "Better" or "worse" than Haiku alone is claimed only if the 99% range excludes zero. Otherwise the result is "no difference shown on 96 tasks". Whatever it shows, nothing changes in the router from this.

## Run once

One run. Stops, with no report, if a Jev decision fails after its retry, if any decision is simulated, or if the spend would pass the cap.

## Budget

Hard cap $0.05, approved by the owner on 26 Nov 2026. Expected cost about $0.01 (about 1,500 input tokens per call at $0.042 per million; Jev's output is free).

## Known limits

- 96 tasks, one dataset (Banking77), one run.
- Not like-for-like: Jev gets a one-line description of each label, Haiku gets only the label names.
- Haiku's answers on these tasks were seen before this plan was written.
- Public data; the models may have seen it in training.
- Idea 3 only counts flags. What a flagged task would cost to fix (a stronger model) is not measured here.

## Result

Run once on 26 Nov 2026: 96 Jev decisions, none failed, none simulated. Jev spend $0.0089 of the $0.05 cap (211,137 input tokens, about 2,200 per call, more than the 1,500 I guessed above). Decisions are saved in `data/jev_classification_first_look_decisions.json`; full report in `data/jev_classification_first_look_public_fresh6.md`.

**No difference shown between Jev and Haiku on these 96 tasks.**

| | Right | Cost, 96 tasks | Difference vs Haiku alone (99% range) |
|---|---|---|---|
| Haiku 5.5 alone | 89 (0.927) | $0.0105 | - |
| Jev alone | 88 (0.917) | $0.0089 | -0.010 [-0.062, +0.031] |
| Jev first, Haiku when unsure | 89 (0.927) | $0.0112 | 0.000 [0.000, 0.000] |
| Default router | 83 (0.865) | $0.1538 | -0.062 [-0.156, +0.021] |

- **Jev alone** got one task fewer right than Haiku alone and cost about 15% less. Both gaps are too small to mean anything on 96 tasks.
- **Jev first, Haiku when unsure** scored exactly what Haiku alone scored, task by task, and cost slightly more. Where Jev was sure, Haiku gave the same verdict; so adding Jev in front of Haiku bought nothing here.
- **Jev's confidence held up.** It was at least 0.90 sure on 77 of 96 tasks (80.2%) and right on 75 of those (97.4%). The earlier calibration on other messages read 94.2% at 71.5% coverage.
- **Jev flagged 6 of Haiku's 7 mistakes.** It also flagged 14 of Haiku's 89 right answers. So a rule "trust Haiku unless Jev disagrees or is unsure" would send 20 of 96 tasks for a second look and leave 1 known mistake uncaught. On the 76 tasks where Jev was sure and agreed with Haiku, 75 were right.
- The two models mostly miss the same tasks: 6 tasks were wrong for both.

What this does not say:

- That the flag is worth acting on. A flagged task needs a stronger model, and whether that model would fix it is not measured here. On these same tasks the router sent 24 to Opus 4.8 and Opus was right on 19 of them (0.792), so a second look is no guarantee.
- Anything beyond Banking77 and 96 tasks. The counts above (6 of 7, 14 of 89) are small numbers.

Nothing in the router changes from this.
