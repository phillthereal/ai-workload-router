# Baseline ladder: tasks_public_fresh4.json

Status: **LIVE**  
Router and frontier arms: run group `20261125T115927-4ae66304`  
Single-model arms: run group `20261125T122431-113f9706`

## What this shows

No single model was at least as good as the router at the same or lower cost: every one that costs no more scored lower, with the 99% range of the difference entirely above 0. Claude Opus 4.8, the best-scoring model that costs more than the router ($1.9124 vs $0.2514): their quality cannot be told apart (0.846 vs 0.833; router minus Claude Opus 4.8: -0.013, 99% range -0.053 to +0.027). At the same cost, a coin toss between Claude Haiku 5.5 and Claude Opus 4.8 scores 0.784 against the router's 0.833: the router scored higher (router minus the coin toss: +0.049, 99% range +0.009 to +0.090).

## Every arm

| arm | effort | cost | cost cut vs Opus | mean quality | quality kept | n | truncated |
|---|---|---:|---:|---:|---:|---:|---:|
| single:claude-haiku-5-5 | off | $0.0424 | 97.8% | 0.776 | 91.8% | 300 | 17 |
| frontier:claude-opus-4-8 | none | $1.9124 | 0.0% | 0.846 | 100.0% | 300 | 8 |
| router | per rule | $0.2514 | 86.9% | 0.833 | 98.5% | 300 | 4 |
| random |  | $0.9774 | 48.9% | 0.811 | 95.9% | 300 |  |
| oracle:match-frontier |  | $0.5552 | 71.0% | 0.880 | 104.0% | 300 |  |
| oracle:best-answer |  | $0.5552 | 71.0% | 0.880 | 104.0% | 300 |  |

Router cost is net: answers plus routing calls. Random is the exact expectation of picking one of the 2 models per task. Truncated = answers that used the whole 1,024-token output cap. Each single model runs the way the router's default rule calls it: Claude Haiku 5.5 and Claude Sonnet 5.5 with thinking off, the others (and Opus 4.8) with no effort config, so no baseline is handicapped by thinking under the 1,024-token cap.

## Router versus each single model

| model | its cost | router cost minus its cost | its quality | router quality minus its quality (99% range) | quality call | verdict |
|---|---:|---:|---:|---|---|---|
| Claude Haiku 5.5 | $0.0424 | +$0.2090 | 0.776 | +0.057 (+0.013 to +0.101) | router-better | dearer-but-better |
| Claude Opus 4.8 | $1.9124 | -$1.6610 | 0.846 | -0.013 (-0.053 to +0.027) | not-separable | cheaper-but-worse |

Quality call uses the 99% range: router-better or single-better only when the whole range is on one side of 0, otherwise not-separable. Verdicts compare point estimates only; ties count against the router. Best single model at the router's price ($0.2514): Claude Haiku 5.5.

## No-skill line

Upper convex hull of the single models (cost, mean quality). Any point on it is reached by tossing a coin between two models, with no routing skill.

| model | cost | mean quality |
|---|---:|---:|
| Claude Haiku 5.5 | $0.0424 | 0.776 |
| Claude Opus 4.8 | $1.9124 | 0.846 |

At the router's cost ($0.2514) the line is Claude Haiku 5.5 with probability 0.888 and Claude Opus 4.8 otherwise: expected quality 0.784. Router 0.833, difference +0.049 (99% range +0.009 to +0.090): router-better.

## Oracles

Hindsight bounds, not reachable policies: each picks per task after seeing every score.

- Cheapest model scoring at least Opus's score: $0.5552, mean quality 0.880. Tasks won: Claude Haiku 5.5 252, Claude Opus 4.8 48.
- Best score any model got, cheapest among ties: $0.5552, mean quality 0.880. Tasks won: Claude Haiku 5.5 252, Claude Opus 4.8 48.

## Mean quality by task type

| arm | classification | extraction | reasoning | short_generation |
|---|---:|---:|---:|---:|
| single:claude-haiku-5-5 | 0.667 | 0.821 | 0.917 | 0.775 |
| frontier:claude-opus-4-8 | 0.719 | 0.893 | 0.917 | 0.913 |
| router | 0.698 | 0.893 | 0.917 | 0.888 |
| random | 0.693 | 0.857 | 0.917 | 0.844 |
| oracle:match-frontier | 0.760 | 0.917 | 0.938 | 0.956 |
| oracle:best-answer | 0.760 | 0.917 | 0.938 | 0.956 |

Per-task rows (to rebuild every number here): the `_per_task.csv` file next to this one.
