# Learned router test (T41)

Status: LIVE  
Plan: `docs/LEARNED_ROUTER_TEST.md`  
Tasks: `tasks_public_fresh7.json` (265 tasks)  
Default rule and Opus 4.8: run group `20261130T080056-28a98709`  
Single models: run group `20261130T081206-5474ee66`  
Task file SHA-256: `86008ee7afe18ced812595af63a2e25733c218ec02c94347394604e3cf2a4b9c`  
Model file SHA-256: `c04f6043941ff591422650f736f3c2c408f2432052bd0daf1960ae006736dcef` (both equal the picks file's)

Costs are totals at list prices; the default rule's include routing cost. Ranges are 99%, paired bootstrap over tasks (`router.benchmark.stats.bootstrap`, alpha 0.01, default seed).

## Every arm

| Arm | Total cost | Mean quality | n | truncated |
|---|---:|---:|---:|---:|
| Primary (logistic, delta 0.02) | $0.1232 | 0.822 | 265 | 3 |
| Secondary (per-type table) | $0.0689 | 0.820 | 265 | 1 |
| default rule | $0.2232 | 0.833 | 265 | 4 |
| DeepSeek | $0.0530 | 0.788 | 265 | 4 |
| Claude Haiku 5.5 | $0.0307 | 0.788 | 265 | 3 |
| GPT-4o mini | $0.0245 | 0.726 | 265 | 1 |
| Claude Sonnet 5.5 | $0.6499 | 0.853 | 265 | 9 |
| Claude Opus 4.8 | $1.3851 | 0.832 | 265 | 4 |
| Oracle (hindsight ceiling) | $0.0374 | 0.855 | 265 | 1 |

Truncated = answers that used the whole 1,024-token output cap (as run_baselines.py counts them), for each arm's own rows.

## Primary (logistic, delta 0.02): difference in mean quality

| Comparison | Difference | 99% range |
|---|---:|---|
| primary minus default rule | -0.0109 | [-0.0500, +0.0274] |
| primary minus DeepSeek | +0.0343 | [-0.0209, +0.0932] |
| primary minus Claude Haiku 5.5 | +0.0349 | [+0.0023, +0.0719] |
| primary minus GPT-4o mini | +0.0968 | [+0.0368, +0.1581] |
| primary minus Claude Sonnet 5.5 | -0.0304 | [-0.0755, +0.0130] |
| oracle minus selector | +0.0323 | [-0.0057, +0.0719] |

## Secondary (per-type table): difference in mean quality

| Comparison | Difference | 99% range |
|---|---:|---|
| secondary minus default rule | -0.0134 | [-0.0442, +0.0155] |
| secondary minus DeepSeek | +0.0319 | [-0.0253, +0.0892] |
| secondary minus Claude Haiku 5.5 | +0.0325 | [-0.0109, +0.0774] |
| secondary minus GPT-4o mini | +0.0943 | [+0.0377, +0.1509] |
| secondary minus Claude Sonnet 5.5 | -0.0328 | [-0.0838, +0.0179] |
| oracle minus selector | +0.0347 | [-0.0068, +0.0770] |

## Pass rule (primary selector only)

1. Against the default rule: cost 55.2% of the default rule (at most 60%: yes); difference -0.0109 [-0.0500, +0.0274] (low end above -0.03: no). **Does not hold up.**
2. Against Claude Haiku 5.5 alone: +0.0349 [+0.0023, +0.0719]. **Worth its extra cost.**
3. Against the best single model at or below its cost: DeepSeek: +0.0343 [-0.0209, +0.0932], low end above 0: not passed.
4. Oracle minus primary: +0.0323 [-0.0057, +0.0719] (no pass rule).

**The learned router works (rules 1 and 2 both passed): NO.** Nothing becomes the default on this test.

Secondary, same rules, for reference only (not the verdict): rule 1 not passed, rule 2 not passed, rule 3 not passed.

## How often each choice was picked

| Selector | DeepSeek | Claude Haiku 5.5 | GPT-4o mini | Claude Sonnet 5.5 | default rule |
|---|---:|---:|---:|---:|---:|
| Primary (logistic, delta 0.02) | 6 | 152 | 25 | 50 | 32 |
| Secondary (per-type table) | 0 | 96 | 40 | 0 | 129 |
| Oracle (hindsight ceiling) | 8 | 56 | 196 | 3 | 2 |

## Run log checks

Checked on every row used (the score refuses otherwise):

- every row: run log columns present, success = 1, quality_source NULL or 'judge' (no user/verifier/pending score)
- every row: roster = 'cross_vendor' (the default roster)
- single:<model> rows: answered by that model, with the effort baselines.single_model_effort sends (Haiku 5.5 and Sonnet 5.5 thinking off, the others none)
- frontier_only rows: model claude-opus-4-8, no effort, and cost equal to the list price of the logged tokens (a --retry-truncated run logs a discarded cut-off answer's cost on top)
- router rows: strategy 'router', no Jev fields and no shadow field (so no Jev or shadow policy)

Not checkable from the run log:

- judge fallbacks: the run log does not record them; a --max-spend run (run_benchmark.py and run_baselines.py) stops on one instead of logging it, as run_baselines.py --from-run-group also assumes
- --haiku-classification and --hard-vote on the router run: no run log column records them (strategy stays 'router'); the router run group must be arm (a) of docs/HAIKU_DEFAULT_TEST.md, the default rule
