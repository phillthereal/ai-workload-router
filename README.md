# AI Workload Router

![tests](https://github.com/phillthereal/ai-workload-router/actions/workflows/tests.yml/badge.svg)

**[Read the case study →](https://phillthereal.github.io/ai-workload-router/case-study.html)** (the benchmark story, with charts) · **[Do you even need a router? →](https://phillthereal.github.io/ai-workload-router/calculator.html)** (an interactive calculator that will tell you when the answer is no) · License: MIT

A portfolio project that sends each LLM task to the cheapest model that can still do it well, and records what that cost and what it did to quality. The cleanest number is from a held-out exam: on 300 public tasks that no rule was ever tuned on, with real API calls, the default rule was **86.9%** cheaper than sending everything to Claude Opus 4.8 and kept **98.5%** of its quality (run on 25 Nov 2026, [report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh4.md), [details](docs/HELD_OUT_EXAM.md)). The 95% quality bar is met on the average, but the low end of the 99% range is 93.9%, so I cannot say with 99% certainty that it passes. Two runs of the same rule on an older set of 300 tasks agree: 86.7% and 98.4% on 25 Nov ([report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh2.md)), and 86.4% and 98.7% on 5 Nov ([report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh2_20261105.md)). **But Opus is not the only alternative, and against a cheaper one the router does not win.** On those older 300 tasks, Claude Haiku 5.5 on its own cost $0.0396 and scored 0.867, while the router cost $0.2404 and scored 0.872. I cannot tell the two apart on quality (the 99% range of the difference is -0.038 to +0.048), and Haiku costs about a sixth as much. So on these tasks the router beats "everything to Opus" but not "everything to Haiku" ([comparison](docs/BASELINES.md)). **That did not repeat on the held-out exam tasks.** There, Haiku 5.5 alone scored 0.776 at $0.0424 and the router 0.833 at $0.2514, and the router was clearly ahead (99% range of the difference +0.013 to +0.101; run group `20261125T122431-113f9706`, [report](data/baseline_ladder_public_fresh4.md)). So the two task sets disagree, and I cannot claim either "the router beats Haiku" or "Haiku is enough" in general. It also still falls short on hard work: 90.9% of quality kept on the 24 hard tasks in the older 300, and 90.8% on a separate 40-task hard set, both below the bar. The first version missed the target, at 84.1% saved and 91.8% quality ([report](data/benchmark_report_cross_vendor_classified_public.md)). It is a personal project and has not served any customer or company traffic.

![Scatter of cost against quality for the router and its baselines on 300 public tasks: Claude Haiku 5.5 alone costs about a sixth of the router and scores about the same, and the router sits on the no-skill line between Haiku and Sonnet. This is the older task set; on the held-out set the router beat Haiku.](docs/img/cost_quality_public_fresh2.svg)

*Cost against quality on the same 300 tasks, for the router and each model alone. The router is no better than one cheap model; details in [`docs/BASELINES.md`](docs/BASELINES.md).*

## The problem

Teams building on LLMs tend to send every request to one expensive frontier model, to be safe. Much of that work is simple: labelling a ticket or pulling a date out of a sentence does not need the most capable model available.

Choosing a cheaper model per task raises three questions:

- **What is it worth?** That depends on how much of the work is easy, and on the price gap between models.
- **How do you know quality held?** You need a score, not a feeling.
- **What does the deciding cost?** A router that pays a model to choose has to charge that against its savings.

This repo tests those questions with measurements, and publishes the cases where routing loses.

## Architecture

```mermaid
flowchart LR
    subgraph entry["Ways in"]
        WEB["Web UI + POST /route<br/>demo mode by default"]
        OAI["OpenAI-compatible server"]
        MCP["MCP server"]
        RAG["RAG demo"]
        BENCH["Benchmark"]
    end

    ROUTER["Router +<br/>policy picks a model<br/>rules · learned ·<br/>cascade · jury"]

    subgraph tiers["Tiers (default roster)"]
        BUDGET["Budget<br/>GPT-4o mini"]
        MID["Mid<br/>DeepSeek Chat"]
        FRONTIER["Frontier<br/>Claude Opus 4.8"]
    end

    ADAPTER["Provider adapters<br/>failover up the ladder<br/>disk cache"]
    RESULT["Result<br/>answer, model,<br/>cost, reasons"]
    MEASURE["Benchmark only:<br/>scoring, SQLite log,<br/>reports in data/"]

    WEB --> ROUTER
    OAI --> ROUTER
    MCP --> ROUTER
    RAG --> ROUTER
    BENCH --> ROUTER
    ROUTER --> BUDGET
    ROUTER --> MID
    ROUTER --> FRONTIER
    BUDGET --> ADAPTER
    MID --> ADAPTER
    FRONTIER --> ADAPTER
    ADAPTER --> RESULT
    RESULT --> MEASURE
```

- **Policies** decide the model, and all share one interface. *Rules* classify the task and look up a tier. The default adds a free lookup for the task type, and answers from cheap models that must agree (see [Measured results](#measured-results)). *Learned* checks logged outcomes for similar tasks first. *Cascade* tries the cheap model, has a verifier check the answer, and escalates if it fails. *Jury* escalates when cheap models from different vendors disagree.
- **Adapters** give Anthropic and the OpenAI-style providers one interface, so a model is a config change. If a provider errors, the router tries the next model up and records that in the trace.
- **Rosters** are the sets of models the router can pick from. The default spans three vendors, with about a 42× gap in output price between budget and frontier (list prices, from `Roster.price_range()`; see [`docs/DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md) section 3.1). `claude_tiers` stays inside one vendor, with a 5× gap.
- **Scoring** only happens in the benchmark, because it needs an answer key. Of the 25 tasks in `data/tasks.json`, 10 are graded by exact match and 15 by a Claude Opus 4.8 judge against a rubric ([`docs/DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md) section 2.3).

## Run it in 2 commands

You need Git and Docker. No API keys, and it costs nothing.

```bash
git clone https://github.com/phillthereal/ai-workload-router.git && cd ai-workload-router
```

```bash
docker compose up --build
```

That starts two services from one image. Open http://localhost:8000, paste a task, and see which model it would go to and why. This is demo mode: **the task-type lookup is real, but the answer, cost and quality score are simulated, and so is any agreement between models**, and the page says so. Real calls need keys and an explicit opt-in, covered in [`docs/DOCKER.md`](docs/DOCKER.md).

The second service, `api`, is the OpenAI-compatible endpoint on http://localhost:8787/v1. Both ports are published on localhost only. Its answers are simulated too, until you set `AWR_API_FORCE_MOCK=0` and have keys in `.env`. It needs a bearer token. Either set one before you start (`AWR_SERVER_TOKEN=... docker compose up --build`), or leave it empty and read the generated one, shown once, with `docker compose logs api`. Its daily budget is $1.00 per UTC day; change it with `AWR_API_DAILY_BUDGET_USD`. Both services share one volume, so the daily spend total survives restarts.

The same thing from the command line, while the app is running:

```bash
curl -s -H "Content-Type: application/json" -d '{"prompt":"Classify this review as positive or negative: great phone"}' http://localhost:8000/route
```

```bash
curl -s -H "Authorization: Bearer $AWR_SERVER_TOKEN" -H "Content-Type: application/json" -d '{"model":"router","messages":[{"role":"user","content":"What is 2+2?"}]}' http://localhost:8787/v1/chat/completions
```

### Without Docker

Needs Python 3.11 or newer. All the commands below assume this environment is active.

```bash
python3 -m venv .venv && source .venv/bin/activate
```

```bash
pip install -e ".[web]"
```

```bash
ai-router-web
```

### Ask questions over documents (RAG demo)

A small retrieval demo over three UK government construction and cost documents, which routes its answer through the router. It is command line only, and not in the web UI or Docker image. Retrieval is real and free. Without `--paid` no model is called, so you get the passages and a routing decision but no answer. Details in [`examples/rag/README.md`](examples/rag/README.md).

```bash
pip install -e ".[rag]"
```

```bash
python examples/rag/rag.py ask "How should unknown uncertainties in an estimate be corrected?"
```

```bash
python examples/rag/rag.py eval
```

### Check it offline

These run with no keys and no spend. The benchmark numbers they print are made up by a mock, which is the point: they prove the pipeline works, not that routing does. Remove `AWR_FORCE_MOCK=1` and add keys to `.env` for a live, billed run.

```bash
AWR_FORCE_MOCK=1 python -m unittest discover -s tests
```

```bash
AWR_FORCE_MOCK=1 python run_benchmark.py --classify
```

```bash
AWR_FORCE_MOCK=1 python run_benchmark.py --roster claude_tiers --strategy cascade
```

```bash
python redteam.py heuristic
```

## Measured results

**The default rule: 300 public tasks, run twice.** Both runs use the same 300 tasks and the same rule, and are compared with sending every task to Claude Opus 4.8. Ranges here are 99%, and the cost includes every discarded answer.

- **25 Nov 2026, final code** (run group `20261125T100819-172ebd73`, [report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh2.md)): 86.7% cheaper, 98.4% of the quality. The 95% bar is passed on the average, but the low end of the quality range is 94.2%, so I cannot say it passes with 99% certainty.
- **5 Nov 2026, first run** (run group `20261105T192443-526ca924`, [report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh2_20261105.md)): 86.4% cheaper, 98.7% of the quality, low end 95.1%.

| Tasks | Number | Cost cut, 25 Nov [99% range] | Quality vs Opus, 25 Nov [99% range] | Cost cut, 5 Nov [99% range] | Quality vs Opus, 5 Nov [99% range] |
|---|---|---|---|---|---|
| All | 300 | **86.7%** [81.4, 90.9] | **98.4%** [94.2, 102.6] | 86.4% [80.8, 90.7] | 98.7% [95.1, 102.4] |
| Reasoning | 48 | 82.0% [65.0, 92.6] | 95.7% [83.3, 106.8] | 84.1% [67.7, 92.4] | 97.8% [90.9, 100.0] |
| Extraction | 84 | 86.1% [81.1, 90.3] | 100.0% [91.9, 109.0] | 87.5% [82.8, 91.4] | 98.7% [89.9, 108.3] |
| Classification | 96 | 73.2% [62.0, 83.5] | 101.3% [93.9, 109.6] | 71.0% [59.2, 81.9] | 98.7% [90.9, 106.8] |
| Short writing | 72 | 94.9% [88.4, 97.3] | 95.1% [87.8, 101.9] | 94.8% [87.8, 97.3] | 99.3% [94.3, 104.2] |
| Hard | 24 | 76.4% [50.8, 92.5] | 90.9% [68.2, 115.8] | 80.0% [56.7, 92.9] | 95.2% [80.0, 100.0] |
| Hard set, 40 tasks (separate run) | 40 | 83.5% [70.0, 93.8] | 90.8% [75.0, 105.7] | | |

**What got worse on the rerun, and what I know about why.**

- On the 24 hard tasks, quality kept fell from 95.2% to 90.9%. That is below the 95% bar.
- Reasoning slipped from 97.8% to 95.7%, and short writing from 99.3% to 95.1%.
- 10 of the 300 tasks had an Opus answer cut off at the 1,024-token limit (6 of them also had a cut-off router answer). All 10 are short-writing tasks, and they hit the limit in the frontier arm as well, so the cap is not only a router problem. I have not checked how much of the short-writing drop it explains.
- The overall cost cut and quality kept barely moved (86.4% to 86.7%, 98.7% to 98.4%). Classification and extraction did not get worse.
- What I do not know: why. It is the same tasks and the same rule, but every model answered afresh. The difference could be ordinary run-to-run variation, or the providers changing their models, and one rerun cannot separate the two. Every 5 Nov figure does fall inside the matching 25 Nov range, but these ranges only cover which tasks I happened to pick. They do not cover a model answering differently on a second try, so that is not proof that nothing changed.
- A stopped attempt: earlier on 25 Nov a run (`20261125T091407-21c5e8e3`) got through all 300 router answers but only 69 of the 300 frontier-only answers and wrote no report. The cause is not recorded. The full run above replayed those cached router answers.
- The ranges in the 25 Nov columns come from [`experiments/rerun_ranges.py`](experiments/rerun_ranges.py), which I wrote afterwards. The script behind the 5 Nov columns is not in the repository and that run's database is not on disk, so those figures are quoted from the committed 5 Nov report and notes, not recomputed.

On 24 Nov 2026 I ran the default rule on the 40-task public hard set on its own ([report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_hard.md), run group `20261124T181625-fda70f0c`). It cut cost 83.5% but kept 90.8% of quality, below the 95% bar, so on hard work alone the rule does not meet the target. The cheap models agreed on 33 of 40 tasks, and that agreement was wrong often enough to lose the bar: agreement is not correctness. 4 answers (2 per arm, one task in both) hit the 1,024-token ceiling and scored 0. The run cost $0.29.

- **How it routes.** A free nearest-match lookup picks the task type. Reasoning and extraction go to Haiku 5.5 and DeepSeek, and the DeepSeek answer is kept if they agree. If they differ on reasoning, GPT-4o mini votes, and Sonnet 5.5 decides when it sides with neither. Extraction skips the vote. Classification goes to GPT-4o mini and DeepSeek, then Opus if they differ. Short writing follows the rules table. If a provider failover makes both cheap answers come from the same model, that is not treated as agreement and the decider answers.
- **Two opt-in switches, both off by default.** `run_benchmark.py --retry-truncated` asks a cut-off answer once more with a 4,096-token ceiling, in both arms. `run_benchmark.py --hard-vote` makes GPT-4o mini join the vote on reasoning tasks the lookup calls hard. Neither is the default, because neither earned it on the tests (see "Hard tasks" below and [`docs/HARD_TASK_RULE.md`](docs/HARD_TASK_RULE.md)).
- **A third opt-in switch, also off by default: Haiku for classification.** `run_benchmark.py --haiku-classification` (or `default_policy(haiku_classification=True)` in Python) sends tasks the lookup types as classification to Haiku 5.5 alone, with no cross-check and no Opus. On one pre-registered test of 300 new public tasks it cost 38.6% of the default rule with quality +0.020 (99% range -0.007 to +0.050). That is one run on one kind of classification (Banking77), so it stays opt-in ([`docs/HAIKU_CLASSIFICATION_ONLY_TEST.md`](docs/HAIKU_CLASSIFICATION_ONLY_TEST.md)). A second, stricter test on 265 other new tasks (30 Nov 2026) asked whether it should become the default. It cost 34.6% of the default rule, but the quality difference was -0.0075 with a 99% range of -0.034 to +0.015, and the rule fixed beforehand needed the low end above -0.03. It failed by a small margin, so **the setting stays opt-in** ([`docs/HAIKU_DEFAULT_TEST.md`](docs/HAIKU_DEFAULT_TEST.md); figures below).
- **`run_baselines.py` is for comparing the router with single models, a random pick and an oracle** on one task file ([`docs/BASELINES.md`](docs/BASELINES.md)). `--from-run-group GROUP` rebuilds its report from an earlier run in the run log, with no model call.
- **Chain of Draft was tested and left out.** On 96 reasoning tasks it saved more (92.0% against 80.4%), but quality fell from 98.9% to 95.6%, and on 48 hard tasks to 90.5% ([test](experiments/cheap_tier_draft.py)).
- **To repeat the run,** use `python run_benchmark.py --tasks data/public/benchmark/tasks_public_fresh2.json` (the 25 Nov report overwrites the report file at that path, so keep a copy of the one you want to compare; the 5 Nov report is saved with a `_20261105` suffix). To rebuild the 25 Nov ranges from the run log, use `python experiments/rerun_ranges.py --run-group 20261125T100819-172ebd73`. Use `--classic` for the hand-label setup behind the July report.

### Against single models, a random pick and an oracle

This is the result that goes against the router. On the older 300 tasks I ran each model alone, with thinking off for Haiku 5.5 and Sonnet 5.5 (run groups `20261125T100819-172ebd73` for the router and Opus, `20261125T112519-7e7a0b1a` for the single models; full write-up in [`docs/BASELINES.md`](docs/BASELINES.md)). Haiku 5.5 alone matches the router's quality at about a sixth of its cost. The router also cannot be told apart from a no-skill coin toss between Haiku and Sonnet at the same cost (+0.001, 99% range -0.038 to +0.039). It clearly beats only GPT-4o mini and DeepSeek Chat. An oracle that picks the best model after the fact scores higher at under a third of the router's cost, so the five models together hold more skill than the router finds. Against all-Opus the router saves about 87%. Against the best cheap single model it does not pay for itself on these tasks.

| Arm | Cost | Mean quality | Quality kept vs Opus |
|---|---:|---:|---:|
| Haiku 5.5 alone | $0.0396 | 0.867 | 97.9% |
| GPT-4o mini alone | $0.0310 | 0.792 | 89.5% |
| DeepSeek Chat alone | $0.0687 | 0.819 | 92.4% |
| Sonnet 5.5 alone | $0.8690 | 0.882 | 99.5% |
| Opus 4.8 alone | $1.8119 | 0.886 | 100.0% |
| **Router** | **$0.2404** | **0.872** | **98.4%** |
| Random pick of the five | $0.5640 | 0.849 | 95.9% |
| Oracle, cheapest model that matches Opus | $0.0684 | 0.921 | 103.9% |
| Oracle, best answer any model gave | $0.0717 | 0.951 | 107.4% |

One run per arm, 1,024-token output limit for all, list prices. Part of the oracle's lead is luck, since it collects every lucky hit.

### A further data point: 265 new tasks, the Haiku setting and a learned router (30 Nov 2026)

Two tests, plans fixed before any model answered, ran on one new file, `tasks_public_fresh7.json`. **It has 265 tasks, not 300** (IFEval ran out, and short writing is 14% of it), so its figures are not directly comparable with the 300-task runs above. It is a further data point; it does not replace or average with them. Ranges are 99%.

- **The default rule** (run group `20261130T080056-28a98709`): 83.9% cheaper than Opus 4.8 alone [78.1, 88.5], 100.1% of its quality kept [95.0, 105.4]. With the opt-in Haiku-for-classification setting on (run group `20261130T081124-db52c63f`): 94.4% cheaper [92.9, 95.5], 99.2% kept [93.5, 105.0]. The setting cost 34.6% of the default rule; the quality difference was -0.0075 (range -0.034 to +0.015). The pass rule needed the low end above -0.03, so it failed by a small margin and **the setting stays opt-in**. The earlier test on `fresh6` had gone the other way (+0.020). Real spend $1.7863 ([`docs/HAIKU_DEFAULT_TEST.md`](docs/HAIKU_DEFAULT_TEST.md)).
- **A learned router did not pass** (single-model run group `20261130T081206-5474ee66`, real spend $1.1778). The primary selector, a per-task logistic regression, cost $0.1232 for mean quality 0.822. The simple per-type table cost $0.0689 for 0.820. The default rule cost $0.2232 for 0.833. The primary cost 55.2% of the default rule, which is fine, but its quality difference was -0.011 (range -0.050 to +0.027), which fails the -0.03 rule fixed beforehand. It beat Haiku 5.5 alone by +0.035 [+0.002, +0.072] but did not clearly beat DeepSeek alone, +0.034 [-0.021, +0.093]. The fitted model did no better than the simple table, and nothing becomes the default ([`docs/LEARNED_ROUTER_TEST.md`](docs/LEARNED_ROUTER_TEST.md)).
- **Against single models on this file:** Haiku 5.5 alone $0.0307 / 0.788, DeepSeek alone $0.0530 / 0.788, GPT-4o mini alone $0.0245 / 0.726, Sonnet 5.5 alone $0.6499 / 0.853, Opus 4.8 alone $1.3851 / 0.832, oracle $0.0374 / 0.855. The default rule led Haiku and DeepSeek alone by about 4.5 points, with the low end of the 99% range at zero, so the lead is borderline. It matched Opus 4.8 alone (0.833 against 0.832) at 16% of its cost ([`data/learned_router_test_public_fresh7.md`](data/learned_router_test_public_fresh7.md), [`data/baseline_ladder_public_fresh7.md`](data/baseline_ladder_public_fresh7.md), [`data/t40_haiku_default_20261130T080056-28a98709_20261130T081124-db52c63f.md`](data/t40_haiku_default_20261130T080056-28a98709_20261130T081124-db52c63f.md)).

### Held-out exam

I froze a new 300-task file (`tasks_public_fresh4.json`) before any run on it, with no rule ever tuned or chosen on it, and ran the default rule once ([plan and result](docs/HELD_OUT_EXAM.md), [report](data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_fresh4.md)). Result: 86.9% cheaper [82.2, 90.5], 98.5% of Opus quality [93.9, 103.2], 99% ranges. The bar is met on the average, not with 99% certainty. Classification was the weakest group (97.1% kept, 66.5% cheaper). The 24 hard tasks kept 95.5% [81.0, 100.0], too few to settle anything. The run stopped once on its spend cap and was restarted from cached answers (run group `20261125T115927-4ae66304`; first attempt `20261125T114359-b93d9c84`), so no answer was chosen between attempts. This exam had no single-model arms, so it says nothing about the Haiku finding above. An exploratory arm with both switches on (run group `20261125T120300-4ac70616`) gave 87.6% [82.9, 91.1] and 98.2% [93.7, 102.8], and is not the headline.

### Hard tasks: two options tested, neither adopted

The default rule keeps the cheap answer when Haiku and DeepSeek agree, and that is wrong often enough on hard tasks to miss the bar. I looked offline for a free signal that separates right from wrong agreement and found none: on the tuning data only 3 of 122 agreements were wrong, and Opus was wrong on the same 3 ([`docs/HARD_TASK_RULE.md`](docs/HARD_TASK_RULE.md)). That is a null result. I then built two switches, `--retry-truncated` and `--hard-vote`, and tried them on the 40-task hard set. None of three runs met the 95% bar: 92.1% (default, run group `20261125T112819-22fb023a`), 89.7% (with retry, `20261125T112840-8d981be2`) and 92.3% (retry and vote, `20261125T113027-522b9f94`) of quality kept. On the held-out set the vote changed no score. Both switches stay off. The hard set had been used when the rule was picked, so those three runs were not on untouched data.

### Against the newest Opus

Claude Opus 5.5 cannot run without thinking, so the comparison is not like-for-like ([`docs/CURRENT_FRONTIER.md`](docs/CURRENT_FRONTIER.md), run group `20261125T115253-edfcede0`). As it comes, it cost $3.2893 on the 300 tasks against $1.8119 for Opus 4.8, and scored 0.909 against 0.886. Against it the router is 92.7% cheaper [89.5, 95.1] and keeps 95.9% of the quality [90.9, 101.0]. The saving is bigger only because this Opus is dearer. The quality bar is met on the average but the low end is 90.9%.

The older benchmark rows below came from real API calls, and each links to its committed report. Row-level data for them is in [`data/bi/fact_runs.csv`](data/bi/fact_runs.csv). The confidence intervals are explained in [`docs/ANALYSIS.md`](docs/ANALYSIS.md).

**The first public test: 300 public tasks, target missed.** The tasks, the plan and the target were [fixed before any paid call](docs/BENCHMARK_PLAN.md). Both runs use the three-vendor roster and a real classifier, and are compared with sending every task to Claude Opus 4.8.

| Run | Cost cut [95% CI] | Quality vs frontier only [95% CI] | Target |
|---|---|---|---|
| Mixed, 300 tasks ([report](data/benchmark_report_cross_vendor_classified_public.md)) | **84.1%** [79.0, 88.7] | **91.8%** [86.9, 96.6] | **Missed** |
| Hard, 40 tasks ([report](data/benchmark_report_cross_vendor_classified_public_hard.md)) | 22.2% [9.0, 40.3] | 96.1% [89.5, 100.0] | Applies to the mixed run only |

- **Quality fell most where the cheap model did the work.** Classification kept 80.3% of quality and extraction 91.8%. Reasoning kept 97.8% and short writing 101.1%.
- **The classifier missed hard tasks.** Only 27 of the 40 hard tasks went to Opus.
- **One rule changed after the first attempt.** That attempt stopped at task 190 because the judge wrote out its working before its score, so the check now also reads a score alone on the last line. The [plan](docs/BENCHMARK_PLAN.md) records this.
- **The judge was only partly confirmed.** A blind hand check of 29 answers agreed with it on 22, but the scores barely moved together. A [code check](check_ifeval_rules.py) of the countable rules agreed on 115 of 138 answers and showed the judge is generous, so short writing is nearer 98.2% than 101.1%. Using code instead of the judge, the mixed run would keep 90.8% of quality, so the target is still missed. The [plan](docs/BENCHMARK_PLAN.md#review) has the details.

**The July runs, kept as history.** These two runs use the same 25 tasks and the three-vendor roster, and are compared with sending every task to Claude Opus 4.8.

| | Frontier only | Hand labels ([report](data/benchmark_report.md)) | Real classifier ([report](data/benchmark_report_cross_vendor_classified.md)) |
|---|---|---|---|
| Run | | `20260717T082024-098a7982` | `20260717T164636-ee1ddc99` |
| Total cost, including routing | $0.125980 | $0.058506 | $0.043299 |
| **Cost cut** [95% CI] | | **53.6%** [29.9, 82.6] | **65.6%** [40.3, 97.7] |
| Mean quality | 0.992 | 0.996 | 0.990 |
| **Quality vs frontier only** [95% CI] | | **100.4%** [99.0, 102.0] | **99.8%** [97.8, 101.6] |
| Mean latency | 4,155 ms | 2,237 ms | 1,989 ms |

How to read them:

- **They are two different claims.** Hand labels are a clean test of the idea, but a real system only gets a prompt. The classifier is what a real system would use, and its result includes the $0.000822 it cost to run. It agreed with my hand labels on 68% of tasks.
- **Saving more was not free.** Quality on short writing tasks fell from 0.975 to 0.958 in the classifier run, which the overall mean hides.
- **The sample is small.** This is 25 short tasks and about 13 cents of spend at frontier prices, so the intervals are wide. Treat the percentages as directional.
- **Reasoning tasks do not get cheaper.** They go to the frontier model either way. They are 16% of the tasks and 33% of the baseline bill, which limits what routing can save here.
- **The target was set first:** at least 40% cheaper while keeping at least 95% of quality. Both runs passed.

**Other runs.** The easy set scores about 0.99 on every tier, so it cannot show whether routing protects quality. The 10-task hard set can: on it, Haiku scored 0.70, Sonnet 0.90 and Opus 1.00 ([`docs/V2_FINDINGS.md`](docs/V2_FINDINGS.md)). The classifier was never run on this 10-task hard set with the three-vendor roster, so the hard rows do not compare directly with the July runs.

| Models | Method | Task set | Cost cut | Quality vs frontier only | Report |
|---|---|---|---|---|---|
| Claude tiers | Classifier | Easy, 25 | 42.5% [23.4, 66.8] | 100.3% | [report](data/benchmark_report_claude_tiers_classified.md) |
| Claude tiers | Cascade | Easy, 25 | 53.1% [25.1, 72.1] | 99.6% | [report](data/benchmark_report_claude_tiers_cascade.md) |
| Claude tiers | Classifier | Hard, 10 | **−6.3%** [−21.6, 6.7] | 100% | [report](data/benchmark_report_claude_tiers_classified_hard.md) |
| Claude tiers | Cascade | Hard, 10 | **−19.9%** [−63.4, 7.1] | 100% | [report](data/benchmark_report_claude_tiers_cascade_hard.md) |
| Claude tiers | Cascade, Haiku as verifier | Easy, 25 | 85.0% | 99.6% | [report](data/benchmark_report_claude_tiers_cascade_verifier-claude-haiku-4-5.md) |
| Claude tiers | Cascade, Haiku as verifier | Hard, 10 | 73.8% | **70.0%** | [report](data/benchmark_report_claude_tiers_cascade_verifier-claude-haiku-4-5_hard.md) |
| Three cheap models, then Opus | Jury, unanimous | Easy, 25 | 66.1% | 99.8% | [report](data/benchmark_report_claude_tiers_jury_unanimous.md) |
| Three cheap models, then Opus | Jury, unanimous | Hard, 10 | 22.4% | **86.0%** | [report](data/benchmark_report_claude_tiers_jury_unanimous_hard.md) |

The lesson across these runs: **savings depend on how much of the work is genuinely easy, and on the price gap between models.** On all-hard work, routing costs more than it saves. The cheap shortcuts that looked best on the easy set, a Haiku verifier and a jury of cheap models, lost quality on the hard set: Haiku scored its own wrong answers highly, and all three jury vendors agreed on the same wrong answer in one task.

**Experiments on specific risks.** These vary in method, and each row says so where it matters.

| Question | Finding | Write-up |
|---|---|---|
| Can a router learn from its own history? | On a 14-task held-out set it saved 26.1%, against 4.4% for the static router, at equal quality. Only works if task shapes repeat. | [V3_FINDINGS](docs/V3_FINDINGS.md) |
| Can words in a prompt steer the routing? | Attacks that inflate cost fell from 7/10 to 0/10 on the keyword classifier after hardening, and 3/10 to 0/10 on the LLM classifier. Making a hard task look easy still works 2/9 times. | [V5_REDTEAM](docs/V5_REDTEAM.md) |
| Does the result survive price changes? | Re-priced at OpenRouter's list prices, the 53.6% run came out at 53.58%. | [V5_PRICES](docs/V5_PRICES.md) |
| Can a spend cap and a background check run unattended? | In simulation only: checking 5% of traffic caught a quality drop in 83.3% of runs, for 6.1% extra cost. | [V5_BUDGET_SHADOW](docs/V5_BUDGET_SHADOW.md) |
| Is Kimi K3 a cheaper mid tier? | No. It lists above Sonnet ($3/$15 against $2/$10, list prices) and adds billed reasoning. An offline projection from real token counts, with no live quality run. | [V5_KIMI_OFFLINE](docs/V5_KIMI_OFFLINE.md) |
| Does it work on real text? | On 150 of my own emails, from a personal setup, the keyword classifier sent everything to the top tier. A cheap-first cascade saved 76.4% at 95.3% agreement with Haiku, but missed 1 of 13 emails that needed action. | [REAL_TRAFFIC_ASSESSMENT](docs/REAL_TRAFFIC_ASSESSMENT.md), [SHADOW_TEST](docs/SHADOW_TEST.md) |
| Can a model's stated confidence be trusted? | On 800 public banking queries with true labels, the Jev model was 94.2% right when at least 90% sure, covering 71.5% of queries. GPT-4o mini was 83.7% right at the same bar, on 300 of them. A self-improving rulebook loop did not help here: all three proposed edits were rejected. This tests confidence, not routing savings. | [PUBLIC_DATASET](docs/PUBLIC_DATASET.md) |
| Is the judge reliable? | A second judge from another vendor, GPT-4o mini, re-scored the 30 rubric-judged answers from the hand-label run: 96.7% within 0.15, mean difference 0.010. No human has scored them yet. | [CASE_STUDY](CASE_STUDY.md#validating-the-judge) |

**RAG retrieval**, from `rag.py eval` ([`examples/rag/README.md`](examples/rag/README.md)). The first set is 13 questions I wrote after reading the pages. The second is harder on purpose: 66 questions on randomly drawn pages, reworded to avoid the documents' own terms and fixed before any retriever ran on them. Trust the second set more.

| Retrieval | First set: right page first | First set: top 4 | Second set: right page first | Second set: top 4 |
|---|---|---|---|---|
| Embeddings only | 6/13 | 11/13 | 20/66 | 34/66 |
| Keywords only | 9/13 | 12/13 | 19/66 | 36/66 |
| **Hybrid (used)** | **10/13** | **12/13** | **27/66** | **44/66** |

Hybrid search is the best option on both sets, but on reworded questions it misses the right page in the top 4 about a third of the time.

### Simulated output (not results)

None of the following is evidence of anything. It exists so the project runs for free.

- **Web UI and Docker demo mode:** answers, tokens, costs and quality scores are simulated, and the response says `simulated: true` and `quality_source: simulated`. The free lookup is real, but agreement between simulated answers means nothing, so the final model shown for most tasks is not a real outcome.
- **`AWR_FORCE_MOCK=1` benchmark runs:** the numbers come from a fixed table and go to gitignored `data/benchmark_report_simulated_*.md` files. They can never overwrite a published report.
- **RAG demo without `--paid`:** the retrieved passages are real, the cost is simulated, and there is no answer.

## Limitations

**What the default rule has not proven.**

- **Against the best cheap single model the answer depends on the task set.** On the older 300 tasks it did not beat Haiku 5.5 alone; on the 300 held-out tasks it did (0.833 against 0.776, range of the difference +0.013 to +0.101). Two sets, two answers, one run each. The older-set detail: Haiku 5.5 alone scored 0.867 at $0.0396; the router scored 0.872 at $0.2404, and the two cannot be told apart. The router is also not distinguishable from a no-skill coin toss between two models at the same cost ([`docs/BASELINES.md`](docs/BASELINES.md)). On a third set, the 265 new tasks of 30 Nov, the default rule led Haiku 5.5 and DeepSeek alone by about 4.5 points with the low end of the range at zero, which is borderline. Its real result is the saving against all-Opus, which is the baseline I chose.
- **No evidence yet that it would win on other workloads.** Every comparison is on public benchmark tasks. A different mix, or a different price gap, could give a different answer, in either direction.
- **There is a large gap to an oracle.** Picking the best model after the fact costs under a third of the router and scores higher (0.951 against 0.872). The router does not yet know, before answering, which cheap model will get a task right. Part of that gap is luck that an oracle collects, so it is a ceiling, not a target.
- **I have not found a selector that closes the oracle gap.** A learned router (a per-task logistic regression trained on earlier paid answers) cost 55.2% of the default rule but lost 0.011 of quality, range -0.050 to +0.027, and did not clearly beat DeepSeek alone; a simple per-type table did as well (30 Nov 2026, 265 tasks, [`docs/LEARNED_ROUTER_TEST.md`](docs/LEARNED_ROUTER_TEST.md)). The Haiku-for-classification setting is much cheaper with about the same quality (-0.0075), but a 99% range down to -0.034 means it was not shown to be safe as a default, so it stays opt-in ([`docs/HAIKU_DEFAULT_TEST.md`](docs/HAIKU_DEFAULT_TEST.md)).
- **The newest file has 265 tasks, not 300.** `tasks_public_fresh7.json` ran short because IFEval ran out; short writing is 14% of it. Its figures are a further data point and not directly comparable with the 300-task runs. No further batch can be built the same way.
- **Hard tasks are still below the bar, and I found no signal to fix it.** On the 40-task hard set none of three runs reached 95% quality kept (92.1%, 89.7%, 92.3%). The 24 hard tasks inside the 300 kept 90.9% on the 25 Nov rerun. The offline search for a free signal was a null result, and the two switches I built did not help ([`docs/HARD_TASK_RULE.md`](docs/HARD_TASK_RULE.md)). The 24 hard tasks in the held-out exam kept 95.5%, but the range is 81.0 to 100.0.
- **The pass bar holds on averages, not at the low end.** Every 99% quality range in this wave dips below 95%: 94.2% (25 Nov rerun), 93.9% (held-out exam), 93.7% (held-out exploratory arm) and 90.9% against Opus 5.5. Only the 5 Nov run had a low end above it (95.1%). So I cannot say with 99% certainty that the rule clears the bar.
- **Test sets were not untouched before the published runs.** The hard set was used when the rule was picked, and the older 300 tasks (`tasks_public_fresh2.json`) were looked at before R15, though by the scripts' own labels not used to choose the rule (the exact wording is in [`docs/HARD_TASK_RULE.md`](docs/HARD_TASK_RULE.md)). The held-out exam is the only clean test, and I ran it once. It did not include single-model arms.
- **One run per arm.** The 99% ranges cover which tasks I picked, not a model answering differently on a second try. The rerun already differed from the first run on hard tasks, and I do not know why.
- **The judge is the softest score.** Short writing is scored by Claude Opus 4.8, which may favour its own style. See "The benchmark is small" below.
- **The Opus 5.5 comparison is not like-for-like.** That model cannot run without thinking, so its arm thinks, has an 8,192-token ceiling and costs more ([`docs/CURRENT_FRONTIER.md`](docs/CURRENT_FRONTIER.md)).
- **Agreement is checked on a final `Answer:` line.** On a reasoning or extraction prompt without one, the router now adds an instruction asking the cheap models to end with that line, then runs the agreement check. The live effect of this is unmeasured: no paid re-run was done. Free-form answers may agree less often, so more of these prompts may end at Sonnet 5.5.
- **By default the lookup has only seen benchmark tasks.** It knows four task types, and it rates almost all writing as medium, so hard writing goes to DeepSeek rather than Opus. The server can opt in to adding live requests that were rated good through `/v1/feedback` or by a judge (`--lookup-from-log`); what that does to real traffic is unmeasured, and the rebuild itself (it needs 50 rated rows) has not been seen working live.

**The newest parts have barely been tested with real models.** A small live smoke test on 25 Nov 2026 cost $0.0125 in total ([`docs/LIVE_SMOKE.md`](docs/LIVE_SMOKE.md)). It shows that some paths run, not how good they are.

- The web app and RAG demo have only been run in free demo mode. **No real paid call has gone through either of them.** Paid mode is covered by stubbed tests only.
- Quality scores in the web app are simulated in demo mode. In paid mode they would be a model's estimate with no answer key, from a model other than the one that answered where possible, and labelled `self-check` when no other model is available. They are not the benchmark's score.
- RAG retrieval is 10/13 first place and 12/13 in the top 4 on a small set I wrote after reading the pages, so its wording matches the documents. On 66 reworded questions from random pages it falls to 27/66 and 44/66, so expect real users to get the wrong passages often. I wrote both sets, and a page that also answers a question but was not listed counts as a miss.
- **RAG answer quality has not been measured.**
- **Shadow mode's saving is an estimate.** It prices the router's best case at list prices on the frontier answer's token counts. Three real requests have gone through it (the smoke test), which shows it runs and nothing about the real saving.
- **`awr bench` (bring your own workload) was tested live on 4 rows only**, on 25 Nov 2026 for $0.0060. With 4 rows it gave no verdict and its ranges mean nothing. Everything else about it is covered by mock runs and stubbed tests.
- **The OpenAI-compatible server routes a conversation on its last turns.** The task type and difficulty are decided on the last user message plus up to 2 earlier messages (`ROUTE_WINDOW_MESSAGES`); the model still gets the whole conversation. This was checked only with the offline mock, and what the window does to routing quality is not measured. With `--lookup-from-log`, the run log keeps the whole conversation while the label was decided on the last turns, so a lookup rebuilt from multi-turn rows learns from a different text than it is later asked about; this is not fixed.
- **The server's `stream=true` is buffered.** The default rule compares two full cheap answers before it chooses, so the server sends the finished answer in streaming chunks afterwards. Streaming clients work, but the first token comes no sooner. Confirmed live with curl on 2 requests; the OpenAI Python SDK path has not been tried (the SDK is not installed here).

**Degraded routing is now flagged.** Every result carries `degraded: true` when the LLM classifier fell back to the keyword heuristic or a provider failover happened, and all three entry points (`/route`, the OpenAI-compatible server's `x_router`, the MCP paid result) pass it on, so a caller can tell the routing was not what the policy intended; the web app then shows no quality score. This and 13 other design problems are listed in [PR #2](https://github.com/phillthereal/ai-workload-router/pull/2). Two more affect cost: failed calls are not costed, and the HTTP server's daily budget can overshoot under concurrent requests.

**The benchmark is small.**

- 300 public tasks are still a fixed mix, not a real workload, and the mix drives the answer. These models have probably seen public benchmarks in training.
- The July set is 25 tasks and its hard set is 10, and the intervals on the two hard cost results include zero.
- Tasks are single-turn. Conversations and tool use are not covered.
- Benchmark runs that use the LLM classifier, including the first public test, use the older v2 prompt so that published runs replay. The current default has no classifier prompt.
- The judge is an LLM. Two judges agreeing does not rule out a shared blind spot, and [`data/human_label_sheet.csv`](data/human_label_sheet.csv) has not been scored against them. The public run had a separate 29-answer hand check, which did not confirm the judge. A hostile task could also try to inject instructions into the judge.
- The results cannot be replayed from a fresh clone. `.cache/` and `data/runs.db` are not committed, so a live re-run needs your own keys and your own spend. A few scripts, such as `analyze.py` and `simulate_v5.py`, need `data/runs.db` and will not run without it.

**It is not ready to serve real users.**

- The web app has no login, so it only accepts localhost.
- Set `AWR_HOME` to move `data/` and `.cache/` out of the source tree (default: the repo root). The Docker image sets it to `/var/lib/awr`.
- The daily spend total is kept in `data/spend.db` (override the path with `AWR_SPEND_STORE`; set it empty to keep it in memory). It survives restarts and is shared by the web app, the OpenAI-compatible server and the MCP server on one machine. Each server compares that shared total with its own cap, so set the same cap on all three. The budget is checked before each call, so requests in flight, now across all three servers, can still overshoot it slightly. The per-minute rate limit is still held in memory per process.
- `.cache/` and `--log-db` store prompts and responses in plain text. Both are gitignored, but treat them as sensitive.

## What I'd do next

1. **Find a signal that beats Haiku alone, or simplify.** Either find a way to tell, before answering, which cheap model will get a task right (the oracle gap says that skill exists), or drop the router's default to one cheap model with escalation to a stronger one. I have not tried the second. The first was tried once on 30 Nov 2026 with a learned selector and did not pass ([`docs/LEARNED_ROUTER_TEST.md`](docs/LEARNED_ROUTER_TEST.md)), so I do not know which would hold up.
2. **Run one small, capped real call** through the web app and the RAG `--paid` path, so those paid paths have been proven once. It would cost cents, and it was deliberately left out of this round.
3. **See the live lookup rebuild work** (50 rated rows) and stream through the OpenAI SDK, the two live paths the smoke test did not reach.
4. **Stop the classifier falling back silently** on the opt-in classifier path. Today a downgrade is flagged in the result (`degraded`), not prevented.
5. **Improve RAG retrieval and measure answer quality:** look at why reworded questions miss, write answers in advance, and add a "not found" threshold.
6. **Count the cost of failed calls** and reserve the worst case before each call, so reported spend matches what a provider bills.
7. **Grow the eval:** more tasks from one real workload, more hard tasks with known answers, human scores against the judges.
8. **For real users:** add authentication, per-client limits, and a spend store that works across machines (today's `data/spend.db` is shared only on one machine).

## Other ways to use it

**Python.** With keys in `.env`, or `AWR_FORCE_MOCK=1` set for a free simulated answer:

```python
from router.api import Router, CascadePolicy
r = Router(CascadePolicy(), roster_name="claude_tiers").complete("Summarize: ...")
print(r.model, r.total_cost_usd, r.trace)
```

**OpenAI-compatible endpoint** (standard library only). Point any OpenAI SDK at `http://127.0.0.1:8787/v1` and choose a policy with the `model` field: `router`, `router:cascade`, `router:learned`, `router:frontier` or `router:shadow`. Each response has an `x_router` block showing the decision and its cost. `router:shadow` answers on the frontier and records what the router would have called and an estimate of its cost; see [`docs/SHADOW_MODE.md`](docs/SHADOW_MODE.md). Without the mock flag this makes real calls.

```bash
AWR_FORCE_MOCK=1 python serve.py --port 8787
```

- **Auth:** bearer auth is on by default. `serve.py` prints a generated token once to stderr, or set `AWR_SERVER_TOKEN`.
- **Request checks:** localhost only by default. Requests must be `application/json`, the `Host` header must be loopback or the explicit `--host`, and anything with an `Origin` header is refused.
- **Spend guards:** `--daily-budget` (default $1.00 per UTC day), `router:frontier` and `router:shadow` off unless `--allow-frontier`, 30 requests a minute (`/v1/feedback` has its own limit of 10 a minute), a 256 KB body cap, a 30 s socket timeout and 8 concurrent requests. Auth and body checks come before a concurrency slot or a rate count is taken, and `GET /healthz` needs no token.
- **Logging:** `--log-db live.db` also logs requests, including prompt text, and turns on `POST /v1/feedback`, which feeds ratings to the learned policy. Adding `--lookup-from-log` (needs `--log-db`) also rebuilds the free lookup from logged `router` requests rated good through `/v1/feedback` (or by a judge), on start and after every `--lookup-rebuild-every` router/auto requests.

**Bring your own workload.** `awr bench` runs your own JSONL prompts through the same paired test as the benchmark (default rule versus frontier-only) and reports cost cut and quality kept with 99% ranges. It prints a list-price worst-case estimate first. `AWR_FORCE_MOCK=1 awr bench tests/fixtures/byo_mixed.jsonl` is the free simulated demo; `awr bench my_prompts.jsonl --max-spend 2.00` is a live run, refused before any call if the cap is below the printed minimum (list-price worst case plus a reserve and the preflight calls). Reports and the run log go to the gitignored `data/byo/`. See [`docs/BYO_WORKLOAD.md`](docs/BYO_WORKLOAD.md).

**MCP server.** `ai-router-mcp` gives any MCP client (Claude Code, Cursor, Claude Desktop) five tools to classify a task, estimate cost and explain a decision. It is free and offline by default. See [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) and a real session in [`docs/MCP_DEMO.md`](docs/MCP_DEMO.md).

## Project docs

- [`CASE_STUDY.md`](CASE_STUDY.md): why it was built, how scope was cut, method and full results.
- [`docs/DECISION_LOG.md`](docs/DECISION_LOG.md): the product calls, what each was traded against, and the evidence.
- [`docs/PRD.md`](docs/PRD.md): requirements, success metrics and the core hypothesis.
- [`docs/ANALYSIS.md`](docs/ANALYSIS.md): confidence intervals and SQL answers to product questions. Power BI tables are in `data/bi/`, with a guide in [`docs/POWER_BI_GUIDE.md`](docs/POWER_BI_GUIDE.md).
- [`docs/V2_FINDINGS.md`](docs/V2_FINDINGS.md): the full strategy matrix, the effort grid and verifier economics.
- [`docs/V3_DESIGN.md`](docs/V3_DESIGN.md) and [`docs/V3_FINDINGS.md`](docs/V3_FINDINGS.md): the learned router.
- [`docs/V5_JURY.md`](docs/V5_JURY.md): the cheap-model jury and why it is not safe on hard work.
- [`docs/JEV_CALIBRATION.md`](docs/JEV_CALIBRATION.md) and [`docs/JEV_LOOP.md`](docs/JEV_LOOP.md): a self-improving email classifier. Rulebook rounds raised the share of held-out emails it handled alone from 36% to 60%, and showed where more rounds started to overfit.
- [`docs/IMPROVEMENT_ROUND_2026-10.md`](docs/IMPROVEMENT_ROUND_2026-10.md): six ideas tested against a bar set in advance, most of which failed.
- [`docs/DOCKER.md`](docs/DOCKER.md): every environment variable and the Docker limits.
- [`docs/DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md): the design trade-offs, what was rejected, and what would change if real users depended on it.
- Wave 5, two tests on 265 new tasks: [`docs/HAIKU_DEFAULT_TEST.md`](docs/HAIKU_DEFAULT_TEST.md) (should Haiku-for-classification be the default? It stays opt-in) and [`docs/LEARNED_ROUTER_TEST.md`](docs/LEARNED_ROUTER_TEST.md) (a learned router, which did not pass).
- Wave 4, the hard questions: [`docs/BASELINES.md`](docs/BASELINES.md) (the router against single models, a random pick and an oracle), [`docs/HARD_TASK_RULE.md`](docs/HARD_TASK_RULE.md) (hard tasks: a null result and two opt-in switches), [`docs/HELD_OUT_EXAM.md`](docs/HELD_OUT_EXAM.md) (the held-out exam), [`docs/CURRENT_FRONTIER.md`](docs/CURRENT_FRONTIER.md) (against Opus 5.5) and [`docs/LIVE_SMOKE.md`](docs/LIVE_SMOKE.md) (a small live test of shadow mode, streaming and `awr bench`).
