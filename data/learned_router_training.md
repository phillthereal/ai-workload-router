# learned_router_training.csv: where every row comes from

Training data of the learned router test (`docs/LEARNED_ROUTER_TEST.md`), read by
`experiments/t41_learned_router.py train` and `cv`. It holds graded answers already paid for, so the
model file can be rebuilt without the private run logs. No answer text is in it.

One row per (task file, task id, choice):

| column | meaning |
|---|---|
| `task_file` | public benchmark file in `data/public/benchmark/` (the prompts, needed for the free features, are there) |
| `task_id`, `task_type` | the task and the file's own type label |
| `choice` | `deepseek-chat`, `claude-haiku-5-5`, `gpt-4o-mini`, `claude-sonnet-5-5` (each alone), `default_rule`, or `claude-opus-4-8` (the reference) |
| `quality` | the graded score, 0 to 1 |
| `cost_usd` | list-price cost of that answer; for `default_rule` it is answer cost plus routing cost |
| `pool_a` | 1 if the task has all four models, the default rule and Opus 4.8 graded (pool A, 331 tasks) |
| `wide` | 1 for every row: the file holds only the wide pool (1,371 tasks with at least one unbiased choice graded) |
| `source` | where the row came from (below) |

Counts: 5,391 rows; pool A 331 tasks; wide pool 1,371 tasks; all four roster models and Opus graded on
462 tasks. Built from the T41 analysis matrix (`build_dataset.py` of the offline analysis), keeping exactly the
rows that analysis used.

The CSV was assembled offline from the run logs and stored answers of earlier tests by a script that is not
in the repo, so it cannot be rebuilt from the repo alone. The `wide` column is 1 on every row.

## Sources

- `runs.db:<run group>`: rows of the project's run logs (copies in the T16 to T28 and rerun worktrees),
  not simulated, public benchmark tasks only.
  - `20261125T112519-7e7a0b1a`: fresh2, `single:<model>` rows of the four roster models.
  - `20261125T100819-172ebd73`: fresh2, default rule (`router`) and Opus 4.8 (`frontier_only`).
  - `20261125T115927-4ae66304`: fresh4, default rule and Opus 4.8.
  - `20261125T122431-113f9706`: fresh4, Claude Haiku 5.5 alone.
  - `20261125T171723-eecec8a7`: fresh5, default rule, and Claude Haiku 5.5 alone (classification and reasoning).
  - `20261125T205207-42d07f17`: fresh6, default rule, and Claude Haiku 5.5 alone (classification).
  - `20261125T112819-22fb023a`: hard set, default rule and Opus 4.8.
- `cache-rebuild`: answers rebuilt from the answer caches (`.cache/`) for exactly the request
  `run_baselines.py` sends, and scored offline (short writing only from a cached Opus judge call on that
  answer). The analysis found that on the 2,380 (task, model) pairs also in the run log the rebuild matched
  cost and score exactly.
  Only answers the default rule asks for on every task of a type are kept: GPT-4o mini and DeepSeek on
  classification, Haiku 5.5 and DeepSeek on reasoning, DeepSeek on short writing. Answers that exist only
  because cheap models disagreed (mini and Sonnet on reasoning, Opus on classification) are selection-biased
  and left out.
- `data/cheap_tier_test.json`: committed answers in the single-model request shape (fresh3 reasoning and
  extraction, hard set).

Left out: every simulated or mock row, every non-public task, and `tasks_public_fresh7` (the test file).
The `runs.db` and `cheap_tier_test.json` rows were checked against their sources when this file was built
(3,620 and 722 rows, no difference).
