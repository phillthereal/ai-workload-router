# Haiku-for-classification test (T25)

Status: LIVE
Run group: `20261125T171723-eecec8a7`
Tasks: `data/public/benchmark/tasks_public_fresh5.json` (300 tasks)
Plan: `docs/HAIKU_CLASSIFICATION_TEST.md`. Costs are list prices; the router's include routing cost.

## Totals

- Router (default rule, all 300 tasks): $0.1982, mean quality 0.874
- Mix: $0.0695, mean quality 0.871
- Mix cost as a share of the router's: 35.1%

## Quality difference (mix minus router, 99% paired-bootstrap range over tasks)

| Tasks | n | Difference | 99% range |
|---|---|---|---|
| All | 300 | -0.0033 | [-0.0300, +0.0233] |
| classification | 96 | +0.0312 | [-0.0312, +0.1042] |
| reasoning | 48 | -0.0833 | [-0.2083, +0.0000] |

## Pass rule (fixed in the plan)

- Mix costs at most 50% of the router: **True** (35.1%)
- Low end of the 99% range is above -0.03: **False** (-0.0300)
- Verdict: **does not hold up**

## Answers at the 1,024-token limit

- Router, all tasks: 7 (on the 144 classification and reasoning tasks: 0)
- Haiku alone, on those tasks: 0
- Mix, all tasks: 7

## Per type

| Type | n | Quality router | Quality mix | Cost router | Cost mix |
|---|---|---|---|---|---|
| classification | 96 | 0.823 | 0.854 | $0.1081 | $0.0108 |
| extraction | 84 | 0.893 | 0.893 | $0.0234 | $0.0234 |
| reasoning | 48 | 0.917 | 0.833 | $0.0363 | $0.0049 |
| short_generation | 72 | 0.892 | 0.892 | $0.0304 | $0.0304 |

Extraction and short writing use the router's own rows in both columns, so they tie.
