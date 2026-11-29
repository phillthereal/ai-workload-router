# Jev on classification: a first look (T28)

Tasks: the 96 classification tasks of `data/public/benchmark/tasks_public_fresh6.json`.
Jev: `jev-1.14.0`, base Banking77 rulebook, bar 0.9. Haiku and router rows: run group `20261125T205207-42d07f17`.
Plan: `docs/JEV_CLASSIFICATION_FIRST_LOOK.md`.

| | Right | Cost | Difference vs Haiku alone (99% range) |
|---|---|---|---|
| Haiku 5.5 alone | 0.927 | $0.0105 | - |
| Default router | 0.865 | $0.1538 | -0.062 [-0.156, +0.021] |
| Jev alone | 0.917 | $0.0089 | -0.010 [-0.062, +0.031] |
| Jev first, Haiku when unsure | 0.927 | $0.0112 | +0.000 [+0.000, +0.000] |

Jev at the 0.9 bar: sure on 77 of 96 tasks (80.2%), right on 0.974 of those.

Does Jev flag Haiku's mistakes? Haiku was wrong on 7 tasks; Jev flagged 6 of them. Haiku was right on 89; Jev flagged 14 of those too (false alarms).
