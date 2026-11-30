# Learned router test plan

Fixed before any model has answered the test tasks.

## The question

Can a selector trained on answers this project has already paid for pick, per task, a cheaper route than the hand-written default rule without losing quality, and does it beat simply using one cheap model for everything?

## The odds, stated first

Low. Two independent 2026 studies (LLMRouterBench, arXiv 2601.07206; AutoBench, "Do LLM Routers Pay for Themselves?") find that most learned routers do not beat the best single model. This project's own training data says the same: in cross-validation every design's 99% range against the default rule and against Claude Haiku 5.5 alone included zero. My estimate before the run: about a 50% chance of passing rule 1 below, about 25% for rule 2, and 15 to 20% for both. The result is published whichever way it lands.

## Training data

Only answers already paid for and graded, from the run logs and stored answers of earlier tests. No test task is in it.

- Pool A, 331 tasks (`tasks_public_fresh2` 300, hard set 31): every roster model (DeepSeek, Claude Haiku 5.5, GPT-4o mini, Claude Sonnet 5.5), the default rule and Claude Opus 4.8 graded on the same tasks.
- Wide pool, 1,371 tasks: pool A plus `tasks_public`, `fresh`, `fresh3`, `fresh4`, `fresh5` and `fresh6`, wherever a model answered every task of a type (answers that exist only because cheap models disagreed are left out, since they are not a fair sample).

Training calls no model and costs nothing.

## The two selectors

Both use only what is free before any model is called: the lookup's predicted type and difficulty, its neighbour similarities, prompt length, and simple prompt cues. Both choose among DeepSeek alone, Haiku 5.5 alone, GPT-4o mini alone, Sonnet 5.5 alone and "use the default rule". Both use the same decision rule: estimate each choice's quality for the task, then take the cheapest choice whose estimate is within δ of the best estimate, where "cheapest" is the lowest mean training cost for the predicted type.

**Primary: a per-task logistic regression.** One logistic regression per choice, predicting that choice's quality on the task from: lookup type (one-hot), lookup "hard" flag, log prompt length, top-1 and mean-of-7 neighbour similarity, share of neighbours agreeing on type, digit count, whether the prompt has lettered options, and type × length. Trained on pool A. δ = 0.02, fixed now from cross-validation on pool A (10 task-level folds, 5 repeats: quality 0.877 at 76% of the default rule's cost; δ = 0.03 scored 0.878). Standard library only; the fitting settings and seed are in the script, and the fitted weights are committed before the test run.

**Secondary: a per-type table.** Per predicted type, the cheapest choice that no other choice beats on their common training tasks (δ = 0.00, pairs with fewer than 30 common tasks ignored, Sonnet left out because it is dearer than the default rule on every type). Trained on the wide pool. It comes out as: classification to Haiku 5.5 alone, extraction and reasoning to the default rule, short writing to GPT-4o mini alone. This is nearly the `haiku_classification` setting tested in [the other plan](HAIKU_DEFAULT_TEST.md) plus one new cell (short writing), so it is the simple baseline a learned selector has to beat, not a new idea.

The primary is the one the verdict is about. The secondary is reported beside it. Scoring two selectors on one set of answers doubles the chance of a lucky pass; that is why only one is named primary.

## The test file

`data/public/benchmark/tasks_public_fresh7.json`, 265 tasks, SHA-256 `86008ee7afe18ced812595af63a2e25733c218ec02c94347394604e3cf2a4b9c`. How it was built and checked is in [the other plan](HAIKU_DEFAULT_TEST.md). No model has answered it, it is in no training pool, and it is not in the lookup.

## The run

Once. The default rule and Opus 4.8 answers come from the other plan's arm (a), run first in the same checkout. This test then pays for each of the four roster models alone on all 265 tasks with `run_baselines.py` (thinking off for Haiku and Sonnet, as the router calls them), passing arm (a)'s run group. Each selector's result is assembled from those rows: for each task, the row of the choice it picked. No new model call depends on what a selector picks, so both selectors and every comparison are scored from the same paid answers.

## What will be reported

For the primary and the secondary, the default rule, each single model, and the oracle: total cost (list prices; the default rule's includes routing cost) and mean quality. For each comparison, the difference in mean quality with a 99% paired-bootstrap range over tasks (`router.benchmark.stats.bootstrap`, `alpha=0.01`, fixed seed). How often each selector picked each choice.

The oracle is, per task, the cheapest of the five choices scoring at least Opus's score, otherwise the best-scoring one. It is a ceiling no real selector reaches.

## Pass rule, for the primary selector

Fixed now.

1. **Against the default rule.** It "holds up" if it costs at most 60% of the default rule AND the low end of the 99% range of (selector minus default rule) is above -0.03.
2. **Against Haiku 5.5 alone.** It is "worth its extra cost" only if the low end of the 99% range of (selector minus Haiku) is above 0. Otherwise the finding is that Haiku alone is not beaten.
3. **Against the best single model at or below its cost.** That is the roster model with the highest quality on the test file among those costing no more than the selector. Same rule as 2.
4. **Against the oracle.** Reported with its range. No pass rule.

"The learned router works" needs both 1 and 2. Passing 1 alone means it is a cheaper stand-in for the default rule that a single cheap model matches. Nothing becomes the default on this test.

## Added after training, before any model answered the test file

The selectors were trained and their picks on the test file were computed (free, no model call) and committed with this note: `data/learned_router_model.json`, `data/learned_router_picks_public_fresh7.json`. Nothing else in this plan was changed. (A later estimate for the 265-task file puts the expected spend nearer $1.20 to $1.50.)

- Primary picks on the 265 tasks: Haiku 5.5 on 152, Sonnet 5.5 on 50, the default rule on 32, GPT-4o mini on 25, DeepSeek on 6.
- Secondary picks: the default rule on 129, Haiku 5.5 on 96, GPT-4o mini on 40.
- A correction to my odds: the primary sends about a fifth of the tasks to Sonnet, and in cross-validation it cost 76% of the default rule. Rule 1 needs 60% or less. I wrote the 76% figure into this plan and still gave rule 1 about a 50% chance; that was too generous. On cost alone the primary will more likely fail rule 1 than pass it. I am leaving the 60% bar where it is: it is the bar the earlier tests used, and moving it now to fit the design would defeat the point of fixing it first.

## Budget

Hard cap $3.00, approved by the owner on 29 Nov 2026. Expected about $1.60, nearly all of it Sonnet's answers and the Opus judge on short writing.

## Known limits

- Training is thin. Only `fresh2` has every model on every task type, and it is the file where Haiku alone matched the router.
- The default rule was tuned on `fresh2`, `fresh3` and the hard set, so its training rows are kind to it.
- "Haiku for classification" was already chosen from these same files; the selectors re-derive it rather than discover it.
- One run per arm. The oracle gap mixes skill and luck.
- 265 tasks, public datasets the models may have seen, and the 1,024-token answer limit cuts some answers short.
- The test file is shared with the Haiku-default test. Both plans were fixed before any model answered it.
