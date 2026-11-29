# Haiku alone on classification only (T26)

Status: LIVE
Haiku alone answers: classification
Run group: `20261125T205207-42d07f17`
Tasks: `data/public/benchmark/tasks_public_fresh6.json` (300 tasks)
Plan: `docs/HAIKU_CLASSIFICATION_TEST.md` (T25) or `docs/HAIKU_CLASSIFICATION_ONLY_TEST.md` (T26). Costs are list prices; the router's include routing cost.

## Totals

- Router (default rule, all 300 tasks): $0.2331, mean quality 0.890
- Mix: $0.0899, mean quality 0.910
- Mix cost as a share of the router's: 38.6%

## Quality difference (mix minus router, 99% paired-bootstrap range over tasks)

| Tasks | n | Difference | 99% range |
|---|---|---|---|
| All | 300 | +0.0200 | [-0.0067, +0.0500] |
| classification | 96 | +0.0625 | [-0.0208, +0.1562] |

## Pass rule (fixed in the plan)

- Mix costs at most 60% of the router: **True** (38.6%)
- Low end of the 99% range is above -0.03: **True** (-0.0067)
- Verdict: **holds up**

## Answers at the 1,024-token limit

- Router, all tasks: 3 (on the 96 tasks Haiku answers in the mix: 0)
- Haiku alone, on those tasks: 0
- Mix, all tasks: 3

## Per type

| Type | n | Quality router | Quality mix | Cost router | Cost mix |
|---|---|---|---|---|---|
| classification | 96 | 0.865 | 0.927 | $0.1538 | $0.0105 |
| extraction | 84 | 0.905 | 0.905 | $0.0225 | $0.0225 |
| reasoning | 48 | 0.875 | 0.875 | $0.0248 | $0.0248 |
| short_generation | 72 | 0.916 | 0.916 | $0.0321 | $0.0321 |

Every type Haiku does not answer uses the router's own rows in both columns, so it ties.
