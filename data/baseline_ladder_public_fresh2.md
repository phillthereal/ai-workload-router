# Baseline ladder: tasks_public_fresh2.json

Status: **LIVE**  
Router and frontier arms: run group `20261125T100819-172ebd73`  
Single-model arms: run group `20261125T112519-7e7a0b1a`

## What this shows

Claude Haiku 5.5 alone cost less ($0.0396 vs $0.2404) and its quality cannot be told apart from the router's on these 300 tasks (router minus Claude Haiku 5.5: +0.005, 99% range -0.038 to +0.048). Claude Opus 4.8, the best-scoring model that costs more than the router ($1.8119 vs $0.2404): their quality cannot be told apart (0.886 vs 0.872; router minus Claude Opus 4.8: -0.014, 99% range -0.052 to +0.023). At the same cost, a coin toss between Claude Haiku 5.5 and Claude Sonnet 5.5 scores 0.871 against the router's 0.872: their quality cannot be told apart (router minus the coin toss: +0.001, 99% range -0.038 to +0.039).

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

Router cost is net: answers plus routing calls. Random is the exact expectation of picking one of the 5 models per task. Truncated = answers that used the whole 1,024-token output cap. Each single model runs the way the router's default rule calls it: Claude Haiku 5.5 and Claude Sonnet 5.5 with thinking off, the others (and Opus 4.8) with no effort config, so no baseline is handicapped by thinking under the 1,024-token cap.

## Router versus each single model

| model | its cost | router cost minus its cost | its quality | router quality minus its quality (99% range) | quality call | verdict |
|---|---:|---:|---:|---|---|---|
| Claude Haiku 5.5 | $0.0396 | +$0.2008 | 0.867 | +0.005 (-0.038 to +0.048) | not-separable | dearer-but-better |
| GPT-4o mini | $0.0310 | +$0.2094 | 0.792 | +0.079 (+0.031 to +0.129) | router-better | dearer-but-better |
| DeepSeek Chat | $0.0687 | +$0.1717 | 0.819 | +0.053 (+0.013 to +0.097) | router-better | dearer-but-better |
| Claude Sonnet 5.5 | $0.8690 | -$0.6286 | 0.882 | -0.010 (-0.051 to +0.030) | not-separable | cheaper-but-worse |
| Claude Opus 4.8 | $1.8119 | -$1.5715 | 0.886 | -0.014 (-0.052 to +0.023) | not-separable | cheaper-but-worse |

Quality call uses the 99% range: router-better or single-better only when the whole range is on one side of 0, otherwise not-separable. Verdicts compare point estimates only; ties count against the router. Best single model at the router's price ($0.2404): Claude Haiku 5.5.

## No-skill line

Upper convex hull of the single models (cost, mean quality). Any point on it is reached by tossing a coin between two models, with no routing skill.

| model | cost | mean quality |
|---|---:|---:|
| GPT-4o mini | $0.0310 | 0.792 |
| Claude Haiku 5.5 | $0.0396 | 0.867 |
| Claude Sonnet 5.5 | $0.8690 | 0.882 |
| Claude Opus 4.8 | $1.8119 | 0.886 |

At the router's cost ($0.2404) the line is Claude Haiku 5.5 with probability 0.758 and Claude Sonnet 5.5 otherwise: expected quality 0.871. Router 0.872, difference +0.001 (99% range -0.038 to +0.039): not-separable.

## Oracles

Hindsight bounds, not reachable policies: each picks per task after seeing every score.

- Cheapest model scoring at least Opus's score: $0.0684, mean quality 0.921. Tasks won: Claude Haiku 5.5 68, Claude Opus 4.8 4, Claude Sonnet 5.5 5, DeepSeek Chat 15, GPT-4o mini 208.
- Best score any model got, cheapest among ties: $0.0717, mean quality 0.951. Tasks won: Claude Haiku 5.5 68, Claude Opus 4.8 4, Claude Sonnet 5.5 6, DeepSeek Chat 17, GPT-4o mini 205.

## Mean quality by task type

| arm | classification | extraction | reasoning | short_generation |
|---|---:|---:|---:|---:|
| single:claude-haiku-5-5 | 0.844 | 0.881 | 0.917 | 0.850 |
| single:gpt-4o-mini | 0.760 | 0.786 | 0.750 | 0.872 |
| single:deepseek-chat | 0.781 | 0.810 | 0.833 | 0.869 |
| single:claude-sonnet-5-5 | 0.854 | 0.917 | 0.938 | 0.841 |
| frontier:claude-opus-4-8 | 0.823 | 0.893 | 0.958 | 0.913 |
| router | 0.833 | 0.893 | 0.917 | 0.869 |
| random | 0.812 | 0.857 | 0.879 | 0.869 |
| oracle:match-frontier | 0.865 | 0.929 | 0.958 | 0.961 |
| oracle:best-answer | 0.906 | 0.964 | 0.979 | 0.976 |

Per-task rows (to rebuild every number here): the `_per_task.csv` file next to this one.
