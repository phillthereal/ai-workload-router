# Baseline ladder: tasks_public_fresh7.json

Status: **LIVE**  
Router and frontier arms: run group `20261130T080056-28a98709`  
Single-model arms: run group `20261130T081206-5474ee66`

## What this shows

DeepSeek Chat alone cost less ($0.0530 vs $0.2232) and its quality cannot be told apart from the router's on these 265 tasks (router minus DeepSeek Chat: +0.045, 99% range +0.000 to +0.094). Claude Sonnet 5.5, the best-scoring model that costs more than the router ($0.6499 vs $0.2232): their quality cannot be told apart (0.853 vs 0.833; router minus Claude Sonnet 5.5: -0.019, 99% range -0.065 to +0.024). At the same cost, a coin toss between Claude Haiku 5.5 and Claude Sonnet 5.5 scores 0.808 against the router's 0.833: their quality cannot be told apart (router minus the coin toss: +0.026, 99% range -0.014 to +0.066).

## Every arm

| arm | effort | cost | cost cut vs Opus | mean quality | quality kept | n | truncated |
|---|---|---:|---:|---:|---:|---:|---:|
| single:claude-haiku-5-5 | off | $0.0307 | 97.8% | 0.788 | 94.6% | 265 | 3 |
| single:gpt-4o-mini | none | $0.0245 | 98.2% | 0.726 | 87.2% | 265 | 1 |
| single:deepseek-chat | none | $0.0530 | 96.2% | 0.788 | 94.7% | 265 | 4 |
| single:claude-sonnet-5-5 | off | $0.6499 | 53.1% | 0.853 | 102.4% | 265 | 9 |
| frontier:claude-opus-4-8 | none | $1.3851 | 0.0% | 0.832 | 100.0% | 265 | 4 |
| router | per rule | $0.2232 | 83.9% | 0.833 | 100.1% | 265 | 4 |
| random |  | $0.4286 | 69.1% | 0.797 | 95.8% | 265 |  |
| oracle:match-frontier |  | $0.0702 | 94.9% | 0.867 | 104.1% | 265 |  |
| oracle:best-answer |  | $0.0827 | 94.0% | 0.920 | 110.6% | 265 |  |

Router cost is net: answers plus routing calls. Random is the exact expectation of picking one of the 5 models per task. Truncated = answers that used the whole 1,024-token output cap. Each single model runs the way the router's default rule calls it: Claude Haiku 5.5 and Claude Sonnet 5.5 with thinking off, the others (and Opus 4.8) with no effort config, so no baseline is handicapped by thinking under the 1,024-token cap.

## Router versus each single model

| model | its cost | router cost minus its cost | its quality | router quality minus its quality (99% range) | quality call | verdict |
|---|---:|---:|---:|---|---|---|
| Claude Haiku 5.5 | $0.0307 | +$0.1925 | 0.788 | +0.046 (+0.000 to +0.093) | router-better | dearer-but-better |
| GPT-4o mini | $0.0245 | +$0.1987 | 0.726 | +0.108 (+0.053 to +0.164) | router-better | dearer-but-better |
| DeepSeek Chat | $0.0530 | +$0.1702 | 0.788 | +0.045 (+0.000 to +0.094) | not-separable | dearer-but-better |
| Claude Sonnet 5.5 | $0.6499 | -$0.4266 | 0.853 | -0.019 (-0.065 to +0.024) | not-separable | cheaper-but-worse |
| Claude Opus 4.8 | $1.3851 | -$1.1619 | 0.832 | +0.001 (-0.042 to +0.044) | not-separable | dominates |

Quality call uses the 99% range: router-better or single-better only when the whole range is on one side of 0, otherwise not-separable. Verdicts compare point estimates only; ties count against the router. Best single model at the router's price ($0.2232): DeepSeek Chat.

## No-skill line

Upper convex hull of the single models (cost, mean quality). Any point on it is reached by tossing a coin between two models, with no routing skill.

| model | cost | mean quality |
|---|---:|---:|
| GPT-4o mini | $0.0245 | 0.726 |
| Claude Haiku 5.5 | $0.0307 | 0.788 |
| Claude Sonnet 5.5 | $0.6499 | 0.853 |

At the router's cost ($0.2232) the line is Claude Haiku 5.5 with probability 0.689 and Claude Sonnet 5.5 otherwise: expected quality 0.808. Router 0.833, difference +0.026 (99% range -0.014 to +0.066): not-separable.

## Oracles

Hindsight bounds, not reachable policies: each picks per task after seeing every score.

- Cheapest model scoring at least Opus's score: $0.0702, mean quality 0.867. Tasks won: Claude Haiku 5.5 56, Claude Opus 4.8 6, Claude Sonnet 5.5 4, DeepSeek Chat 6, GPT-4o mini 193.
- Best score any model got, cheapest among ties: $0.0827, mean quality 0.920. Tasks won: Claude Haiku 5.5 59, Claude Opus 4.8 6, Claude Sonnet 5.5 10, DeepSeek Chat 12, GPT-4o mini 178.

## Mean quality by task type

| arm | classification | extraction | reasoning | short_generation |
|---|---:|---:|---:|---:|
| single:claude-haiku-5-5 | 0.740 | 0.774 | 0.938 | 0.749 |
| single:gpt-4o-mini | 0.698 | 0.667 | 0.771 | 0.873 |
| single:deepseek-chat | 0.760 | 0.679 | 0.958 | 0.888 |
| single:claude-sonnet-5-5 | 0.802 | 0.857 | 0.958 | 0.838 |
| frontier:claude-opus-4-8 | 0.760 | 0.821 | 0.958 | 0.881 |
| router | 0.760 | 0.833 | 0.938 | 0.888 |
| random | 0.752 | 0.760 | 0.917 | 0.846 |
| oracle:match-frontier | 0.802 | 0.845 | 0.958 | 0.964 |
| oracle:best-answer | 0.865 | 0.940 | 0.958 | 0.970 |

Per-task rows (to rebuild every number here): the `_per_task.csv` file next to this one.
