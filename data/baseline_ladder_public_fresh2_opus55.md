# Baseline ladder: tasks_public_fresh2.json

Status: **LIVE**  
Router and frontier arms: run group `20261125T100819-172ebd73`  
Single-model arms: run group `20261125T115253-edfcede0`

## What this shows

No single model costs as little as the router ($0.2404). Claude Opus 5.5, the best-scoring model that costs more than the router ($3.2893 vs $0.2404): their quality cannot be told apart (0.909 vs 0.872; router minus Claude Opus 5.5: -0.037, 99% range -0.084 to +0.009). The router is cheaper than every single model, so no coin toss between models matches its cost.

## Every arm

| arm | effort | cost | cost cut vs Opus | mean quality | quality kept | n | truncated |
|---|---|---:|---:|---:|---:|---:|---:|
| single:claude-opus-5-5 | medium | $3.2893 | -81.5% | 0.909 | 102.7% | 300 | 38 |
| frontier:claude-opus-4-8 | none | $1.8119 | 0.0% | 0.886 | 100.0% | 300 | 10 |
| router | per rule | $0.2404 | 86.7% | 0.872 | 98.4% | 300 | 6 |
| random |  | $2.5506 | -40.8% | 0.898 | 101.3% | 300 |  |
| oracle:match-frontier |  | $1.7697 | 2.3% | 0.889 | 100.4% | 300 |  |
| oracle:best-answer |  | $2.3138 | -27.7% | 0.953 | 107.6% | 300 |  |

Router cost is net: answers plus routing calls. Random is the exact expectation of picking one of the 2 models per task. Truncated = answers that used the whole 1,024-token output cap. Each single model runs the way the router's default rule calls it: Claude Haiku 5.5 and Claude Sonnet 5.5 with thinking off, the others (and Opus 4.8) with no effort config, so those arms are not handicapped by thinking under the 1,024-token cap. Exception: claude-opus-5-5 (adaptive thinking, effort medium) cannot be run without thinking, so it thinks, has an 8,192-token output ceiling and its cost includes thinking tokens. It is not like-for-like with the no-thinking arms, and truncated counts are not comparable across arms with different ceilings.

## Router versus each single model

| model | its cost | router cost minus its cost | its quality | router quality minus its quality (99% range) | quality call | verdict |
|---|---:|---:|---:|---|---|---|
| Claude Opus 5.5 | $3.2893 | -$3.0489 | 0.909 | -0.037 (-0.084 to +0.009) | not-separable | cheaper-but-worse |
| Claude Opus 4.8 | $1.8119 | -$1.5715 | 0.886 | -0.014 (-0.052 to +0.023) | not-separable | cheaper-but-worse |

Quality call uses the 99% range: router-better or single-better only when the whole range is on one side of 0, otherwise not-separable. Verdicts compare point estimates only; ties count against the router. Best single model at the router's price ($0.2404): none.

## No-skill line

Upper convex hull of the single models (cost, mean quality). Any point on it is reached by tossing a coin between two models, with no routing skill.

| model | cost | mean quality |
|---|---:|---:|
| Claude Opus 4.8 | $1.8119 | 0.886 |
| Claude Opus 5.5 | $3.2893 | 0.909 |

The router costs less than every single model, so no mix of models matches its cost.

## Oracles

Hindsight bounds, not reachable policies: each picks per task after seeing every score.

- Cheapest model scoring at least Opus's score: $1.7697, mean quality 0.889. Tasks won: Claude Opus 4.8 246, Claude Opus 5.5 54.
- Best score any model got, cheapest among ties: $2.3138, mean quality 0.953. Tasks won: Claude Opus 4.8 213, Claude Opus 5.5 87.

## Mean quality by task type

| arm | classification | extraction | reasoning | short_generation |
|---|---:|---:|---:|---:|
| single:claude-opus-5-5 | 0.906 | 0.893 | 0.938 | 0.914 |
| frontier:claude-opus-4-8 | 0.823 | 0.893 | 0.958 | 0.913 |
| router | 0.833 | 0.893 | 0.917 | 0.869 |
| random | 0.865 | 0.893 | 0.948 | 0.914 |
| oracle:match-frontier | 0.833 | 0.893 | 0.958 | 0.913 |
| oracle:best-answer | 0.948 | 0.940 | 0.958 | 0.972 |

Per-task rows (to rebuild every number here): the `_per_task.csv` file next to this one.
