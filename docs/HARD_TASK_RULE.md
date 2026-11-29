# Hard-task rule: signal investigation (draft, offline)

Status: draft for review (T19a, phase 1). No paid call was made, no router behaviour changed, and the test sets (`tasks_public_fresh2.json`, `tasks_public_hard.json`, `tasks_public_fresh4.json`) were not opened for signal design. Every number below is printed by `experiments/t19a_hard_signal.py` from the files named, unless a published report is cited.

## The question

The default rule keeps DeepSeek's answer when Haiku 5.5 and DeepSeek agree. On the 40-task hard set it kept 90.8% of Opus quality [R16, run group `20261124T181625-fda70f0c`]. Is there a signal we already have for free (the lookup's prediction, the neighbours, answer length, a cut-off answer, a third vote) that says when agreement is wrong, so the rule can escalate only then?

## What data the tuning pool really has

**`.cache/` holds none of it.** With the cache key computed for the rule's exact requests (Haiku and Sonnet with thinking `off`, the others with no effort, the extraction answer-only suffix, default `max_tokens`), the merged `.cache/` has 0 answers from any model for `tasks_public.json`, `tasks_public_fresh.json` or `tasks_public_fresh3.json`, including the Opus baseline and the Opus judge. The key function is right: the same code finds 129 of 132 Haiku answers for the 300-task rerun set (a hit count only). For `data/tasks.json` and `data/tasks_v3.json` only the Opus baseline and some rules-table answers are cached (25/25 and 14/14 Opus baselines, 15 and 1 judge scores on Opus answers); their prompts lack an `Answer:` line, so the current rule's requests (with `FINAL_LINE`) were never sent.

**The committed answer files do hold it.** `data/cheap_tier_test.json`, `cheap_tier_confirm.json`, `cheap_tier_round3.json` and `cheap_tier_new.json` were recorded with the same request shape and keep text, tokens and score:

| Tuning file | Reasoning (48) | Extraction (84) | Classification, short writing |
|---|---|---|---|
| `tasks_public.json` | Haiku, DeepSeek 48; mini 6 and Sonnet 6 (disagreements); Opus score and cost only | Haiku, DeepSeek 84; Sonnet 20 | nothing |
| `tasks_public_fresh.json` | Haiku, DeepSeek 48; mini 9, Sonnet 9; Opus score and cost only | Haiku, DeepSeek 84; Sonnet 21 | nothing |
| `tasks_public_fresh3.json` | all five models, 47 tasks | answer-only: Haiku, DeepSeek 84, Sonnet 23; plain prompt: all five | nothing |

So today's rule can be replayed exactly on 143 reasoning tasks (71 MMLU-Pro, 72 GSM8K) for $0. Classification and short writing cannot be studied at all without paid calls.

**Which sets picked today's rule.** The trials in `experiments/cheap_tier_*.py` picked it on `tasks_public_fresh3.json` (the "picking" set) and also looked at the hard set, then confirmed it on `tasks_public.json`, `tasks_public_fresh.json` and `tasks_public_fresh2.json` before R15. All three tuning files are therefore optimistic for today's rule, fresh3 most of all. The hard set and fresh2 were not untouched either when R15 and R16 ran; that is history, but it is worth stating in the next write-up.

**The lookup caveat.** The lookup (`src/router/lookup_tasks.json`, 1,200 rows) is exactly the four public 300-task files: public, fresh, fresh2 and fresh3. No hard-set prompt is in it. The benchmark removes only the prompts under test, so a tuning file is predicted from the other three files, which include the fresh2 test file as reference labels (labels only, no answers). Difficulty in these files is set per source: every MMLU-Pro task is "hard", every GSM8K task "medium". So on the tuning pool, "lookup says hard" is just "looks like MMLU-Pro": it matched the true source on all 122 agreed reasoning tasks. It cannot rank one MMLU-Pro question as harder than another. On fresh2 it will behave the same way. On the hard set, its 30 MMLU-Pro tasks will look like the 96 MMLU-Pro reference rows, but its 10 repo-written tasks resemble nothing in the lookup, so a difficulty-based rule may not fire on them. I did not check this, because it means running the lookup over the hard set.

## Measured on the tuning pool (reasoning, today's rule)

| | public | fresh | fresh3 | all |
|---|---|---|---|---|
| Agreed | 42/48 | 39/48 | 41/47 | 122/143 |
| Agreed and wrong | 2 | 0 | 1 | **3 (2%)** |
| ...on MMLU-Pro (= lookup hard) | 1/19 | 0/16 | 0/19 | 1/54 |
| ...on GSM8K (= lookup medium) | 1/23 | 0/23 | 1/22 | 2/68 |
| Opus also wrong on those 3 | 2 | - | 1 | **3 of 3** |

Per signal, wrong-when-agreed over all 122 agreed tasks: hard share of the 7 neighbours at or above 4/7, 1/53; below 4/7, 2/69 (both GSM8K). Then within the 54 lookup-hard agreed tasks, split at the median: top-1 neighbour similarity under the median 0/27, above 1/27. DeepSeek answer under 86 tokens 0/27, above 1/27. Haiku answer under 140 tokens 0/27, above 1/27. Third vote (GPT-4o mini, fresh3 only, since elsewhere it was only asked on disagreements): mini agrees 0/16, mini differs 0/3. An agreed answer that was cut off: none (a cut-off answer has no `Answer:` line, so it never agrees).

Today's rule against Opus on the same tasks: MMLU-Pro 65 right against Opus's 63, GSM8K 70 against 68. Quality kept 103.1% [99.2, 107.8], 95% range, cost cut 82.4% on these reasoning tasks. The two tasks where the rule is wrong and Opus right both come after a disagreement (the vote or Sonnet), not after an agreement. Extraction, answer-only prompt: agreed and wrong 4/64, 3/63 and 4/61 (Opus not compared).

**Cut-off answers.** At the 1,024-token ceiling: DeepSeek 4 of 71 MMLU-Pro answers, nothing else (Haiku 0/143, mini 0/62, Sonnet 0/62; extraction on public and fresh 0 of 377). No Opus answer in the pool was cut off: the dearest cost $0.0193, below the $0.0256 that 1,024 output tokens alone cost. In 3 of the 4 cut-off cases Haiku was right; the rule then went to the vote and Sonnet, which got 2 of the 3.

## Finding: a null result on this data

No free signal separates right from wrong agreement on the tuning pool, because there is almost nothing to separate: 3 wrong agreements in 122, and Opus was wrong on all 3, so escalating them to Opus would have recovered none. "Lookup hard plus agreement goes to Opus" would cost a lot and gain nothing here: quality 102.3% against 103.1% today, cost cut on reasoning 39.5% against 82.4% (54 escalations). Gating it further on DeepSeek answer length (300, 500 or 800 tokens) escalates 10, 1 or 0 tasks and changes no score. A conformal escalation rule would also change nothing: the error among accepted agreements (2%) is already under any sensible target.

The tuning pool does not reproduce the hard-set gap. The published hard-set report shows how small that gap is: reasoning 0.882 against 0.941 on 34 tasks (about 2 tasks), classification 0.5 against 1.0 on 2 tasks (1 task), short writing 0.5 against 1.0 on 1 task. That is about 3.5 task-points out of 40, with a 99% range of [75.0, 105.7]. It may be a real weakness of the 10 repo-written tasks, or noise. Tuning data from MMLU-Pro and GSM8K cannot tell which.

## Proposal

1. **Cut-off answers: ask once more with a higher ceiling** (one number: the retry ceiling, proposed 4,096). If any call in either arm stops on `max_tokens`, repeat that one call once with the higher ceiling and use the retry. Only cut-off calls get new cache keys, so every cached answer stays valid. This is a correctness fix (a cut-off answer scores 0 by construction), not a tuned signal; on the tuning pool it touches 4 DeepSeek answers in 143 reasoning tasks.
2. **Do not adopt a difficulty-based escalation now.** If the owner still wants one tested, the family is: on lookup-hard tasks (hard share of the 7 neighbours at least *t*, with *t* in {4/7, 5/7, 6/7, 7/7}), keep an agreed answer only if GPT-4o mini also agrees, otherwise Sonnet 5.5 decides; plus the retry ceiling *C* from item 1. Two numbers, *t* and *C*.
3. **Tuning protocol.** Tune on two tuning files, check on the third, all three rotations. Report each held-out fold separately. Never use fresh2, the hard set or fresh4.
4. **Adoption criterion, fixed before any test run.** A new rule becomes the default only if, on the held-out tuning folds: (a) reasoning quality kept rises by at least 2 points over today's rule, pooled, and no fold falls by more than one task; (b) the extra spend is at most 3 points of cost cut on a 300-task mix (about $0.054 at R15's frontier-only total of $1.79). The retry in item 1 is adopted if it recovers an `Answer:` line on at least half of the cut-off calls and costs under $0.01 per 300 tasks. Only then does the hard-set test run (budget up to $2.00), and it counts as a pass at 95% quality kept, as before.

## What a paid top-up could and could not fix

Mean list cost per answer on these tasks (saved token counts): Haiku + DeepSeek pair $0.00045 (MMLU-Pro) / $0.00023 (GSM8K); mini $0.00016 / $0.00007; Sonnet $0.0038 / $0.0011; Opus $0.0059 / $0.0030.

- **Retry check, about $0.02 (worst $0.03):** re-ask the 4 cut-off DeepSeek answers at 4,096 tokens (4,096 × $1.20/M ≈ $0.005 each at most).
- **Third-vote and Sonnet answers on the 81 agreed public + fresh reasoning tasks, about $0.19 (worst $0.88):** mini ≈ $0.009 (worst $0.05), Sonnet ≈ $0.18 (worst $0.83, every answer at the observed maximum). This measures what item 2 would cost, but it cannot show a benefit: the pool still has only 3 wrong agreements, all also wrong for Opus.
- **More hard tasks:** a new MMLU-Pro tuning file, disjoint from every existing set including fresh4, with Haiku, DeepSeek, mini and Opus on every task and Sonnet on disagreements, costs about $0.0074 per task (Sonnet on the 24% that disagree), so $1.50 buys about 200 tasks (about 47 if every answer cost the observed maximum, Sonnet included). At the pool's rates (76% agree, 1 wrong in 54 agreed MMLU-Pro tasks) that adds about 3 wrong agreements; even at five times that rate it adds about 14. That is too few to tune and confirm a signal within $1.50. Building that file is also a new-task-set decision for the owner, not part of this note.

Recommendation: run the $0.02 retry check, implement the retry (item 1), and leave the agreement rule as it is until there are more hard tasks with known answers. Say plainly that the hard-set bar may not be met by any free signal.

## Phase 2 decisions (orchestrator, 25 Nov 2026)

Phase 1 was accepted as a null finding. The default rule stays exactly as it is. Two options were built, both off by default everywhere:

- **Truncation retry** (`run_benchmark.py --retry-truncated`, `Router(retry_truncated=True)`). If an answer stops at the default 1,024-token ceiling, the same model is asked once more, same prompt and effort, at 4,096 tokens, and the retry is used. "Stopped at the ceiling" means the Anthropic `truncated` flag or 1,024 output tokens, because the OpenAI-compatible adapter (DeepSeek, GPT-4o mini) never sets the flag. It applies to both arms. The cut-off first answer is still charged: in the router arm it goes to routing cost, like any other discarded answer; in the frontier-only arm it goes to answer cost, because that arm's `cost_usd` is the baseline total that the report and the ranges read, and leaving it out would make all-Opus look cheaper than it was. Only the retried calls get new cache keys (`max_tokens=4096`), so every cached answer stays valid.
- **Hard vote** (`run_benchmark.py --hard-vote`, `default_policy(hard_vote=True)`). On a task the lookup predicts as reasoning/hard, Haiku 5.5 and DeepSeek agreeing is not enough: GPT-4o mini answers too. If it gives the same answer, DeepSeek's answer is kept as today; if not, Sonnet 5.5 decides. Nothing else changes.

**Review fixes (25 Nov 2026, after the runs, no paid call).**
- A retry that fails, raises or comes back simulated now never replaces a real cut-off answer, and it costs nothing extra.
- With `--retry-truncated`, a capped run now reserves $0.20 per task instead of $0.10 (`_RETRY_TASK_RESERVE_USD` in `src/router/benchmark/guards.py`, with the arithmetic in a comment). The three hard-set runs were made before this fix, and each ended far under its cap: $0.0044 of $0.40, $0.0928 of $0.60 and $0.0231 of $0.80.
- `--hard-vote` is now refused where it could never fire (reasoning left out of the consensus rule) or where a model other than GPT-4o mini would cast the vote.
- A vote that failed over to a model that had already answered is traced as a failover with no independent third vote.
- Shadow and dry-run cost estimates (`ShadowPlan`, `dry_run`) still leave out the retry and the Sonnet decider when these options are on. That is out of scope here.

**Free replay of the hard vote on fresh3** (47 reasoning tasks, all five models saved in `data/cheap_tier_test.json`; `experiments/t19a_hard_signal.py`). The vote would have been asked on 19 tasks. GPT-4o mini agreed on 16 and 3 went to Sonnet. None changed from wrong to right or right to wrong. It would have cost $0.008952 more. Cost cut on these tasks would fall from 87.1% [69.8, 93.5] to 81.9% [64.9, 91.4], and quality kept would stay at 109.8% [95.7, 130.6], 99% ranges. On the data we have, the vote costs money and changes nothing.

## Test plan, fixed before the run (25 Nov 2026)

This section is committed together with the code and tests, before any paid call.

**Task file.** `data/public/benchmark/tasks_public_hard.json` (40 tasks).

**Runs**, one at a time, each against frontier-only Opus 4.8 under the same retry setting, with `--max-spend` and AWR_FORCE_MOCK unset for these three commands only:

1. Default rule: `run_benchmark.py --tasks data/public/benchmark/tasks_public_hard.json --max-spend 0.40 --workers 3`. This is R16 again (run group `20261124T181625-fda70f0c`) and should replay from cache. One change from the brief: it runs with 3 workers, not 4. The spend guard keeps $0.10 per worker before each batch and stops once spend plus that reserve reaches the cap. With 4 workers and a $0.40 cap, $0.40 ≥ $0.40 stops the run before its first task. The cap stays at $0.40. The worker count does not change any answer. This run writes to the same filename as the R16 report. If any number differs from R16, I report both.
2. Default + `--retry-truncated`: same command with `--max-spend 0.60 --workers 4`.
3. Default + `--retry-truncated --hard-vote`: same with `--max-spend 0.80 --workers 4`.

The budget for the whole phase is $2.00. If a run stops on its cap, I do not raise the cap; I report it as stopped. A credit or auth error stops everything, with no retry. Spend per run is the run's own `Real spend $` line.

**Expected cost.** Run 1 should cost only the three preflight calls (under $0.001). For run 2, R16 had 4 kept answers at the ceiling (2 per arm), and DeepSeek cut-offs were never counted. On the tuning pool DeepSeek was cut off on 6% of MMLU-Pro answers, so about 2 more are likely. That means up to 2 Opus retries (at most about $0.10 each at 4,096 tokens) and a few cheap ones, plus any vote or Sonnet calls the retried answers set off: about $0.05 to $0.15. Run 3 replays run 2's retries from cache and adds GPT-4o mini on the agreed hard tasks plus Sonnet on any dissent: about $0.01 to $0.06.

**What will be reported**, each with its run group id:

- cost cut and quality kept, with 99% paired-bootstrap ranges: per-task pairs, net cost, `bootstrap(..., alpha=0.01)`, the same method as `experiments/rerun_ranges.py`, via `experiments/t19b_hard_set_ranges.py`;
- extra real spend per 40 tasks;
- the number of truncation retries per arm and how many ended with an `Answer:` line;
- the number of tasks the vote sent to Sonnet, and of those, how many went from wrong to right and from right to wrong (run 3 against run 2, which has the same retry setting).

**How the result is used.** The result is published whichever way it lands. Neither option becomes the default on the strength of this test, because choosing on a test set is tuning on it. A held-out 300-task exam ([`HELD_OUT_EXAM.md`](HELD_OUT_EXAM.md)) will run the default rule and, as a labelled exploratory arm, the default with both options.

**Caveat: this test set was not untouched.** In the earlier rule-picking experiments:

- The hard set was used in picking. `experiments/cheap_tier_test.py` (added in commit `abd24c2`, 5 Nov) asked all five models (Opus 4.8, Sonnet 5.5, Haiku 5.5, GPT-4o mini, DeepSeek) the hard set's 31 reasoning and extraction tasks. It scored the answers with `final_answer` and printed cost and quality tables for the hard set beside the picking set. The answers and scores are committed in `data/cheap_tier_test.json` (commit `b2d0a2a`). `experiments/cheap_tier_ideas.py` worked out each candidate routing idea from those answers for both sets, and `experiments/cheap_tier_confirm.py` reports the hard set under the label "hard set (used in picking)".
- fresh2 was looked at before R15 but, by the scripts' own labels, not used to choose. `experiments/cheap_tier_confirm.py` (commit `b2d0a2a`) ran Haiku and DeepSeek (Sonnet on disagreement) on fresh2's 132 reasoning and extraction tasks. It computed the rule's cost cut and quality kept on them against an earlier fresh2 frontier-only run (`20261105T175936-c27f3a54`), under the heading "unseen". That was before the R15 run (`20261105T192443-526ca924`, report committed in `1a75226`). `experiments/cheap_tier_round3.py` and `cheap_tier_draft.py` (`e0360d9`) also include fresh2 and hard-set rows.

So R15 and R16 were not run on untouched data, and neither is this test.

## Results of the three hard-set runs (25 Nov 2026)

All three ran as planned, one at a time; none stopped. Real spend: run 1 $0.0044, run 2 $0.0928, run 3 $0.0231, total $0.1203 of the $2.00 budget. 99% paired-bootstrap ranges from `experiments/t19b_hard_set_ranges.py`.

| Run | Run group | Cost cut [99%] | Quality kept [99%] | Router net / Opus, per 40 tasks |
|---|---|---|---|---|
| 1. Default | `20261125T112819-22fb023a` | 83.5% [70.0, 93.8] | 92.1% [76.9, 105.9] | $0.040194 / $0.242915 |
| 2. Default + retry | `20261125T112840-8d981be2` | 76.2% [52.8, 93.8] | 89.7% [75.0, 100.0] | $0.072131 / $0.303635 |
| 3. Default + retry + hard vote | `20261125T113027-522b9f94` | 68.7% [43.9, 88.8] | 92.3% [79.5, 100.0] | $0.095107 / $0.303635 |

The bad news first:

- **No run meets the 95% quality bar.** The best result, 92.3%, has a 99% range of [79.5, 100.0].
- **The retry made the router look worse, not better.** It helped Opus more than it helped the router. In the router arm it fired 7 times on 3 tasks, and every retry ended with an `Answer:` line, but no router score changed. On two of those tasks the kept answer was Sonnet's, cut off at 1,024 tokens; after the retry Sonnet finished and was still wrong. In the frontier-only arm it fired twice: one Opus answer went from wrong to right (`mmlu-12251`), and the other finished and was still wrong (`mmlu-11948`). Opus's mean quality rose from 0.950 to 0.975, the router's stayed at 0.875, so quality kept fell from 92.1% to 89.7%. The retry added $0.031937 to the router's net cost and $0.060720 to Opus's per 40 tasks.
- **The hard vote costs a lot for one task.** It was asked on 25 tasks and sent 6 to Sonnet. One went from wrong to right (`mmlu-6790`), none from right to wrong, and the other 5 kept the same score (4 right, 1 wrong). That lifted quality kept from 89.7% to 92.3%, and cost cut fell from 76.2% to 68.7%. The router's net cost rose by $0.022976 per 40 tasks, against run 2.
- **Run 1 was not an exact replay of R16.** It cost $0.0044, not the expected preflight-only amount: the one short-writing task (both arms) and one extraction answer were not in the cache and were asked again. The new short-writing answer was judged 1.0 where R16's got 0.5. That alone moves quality kept from R16's 90.8% to 92.1%. The cost cut is the same, 83.5%. I kept the R16 report file as it was, because `docs/DESIGN_DECISIONS.md` cites it, and saved run 1's report as `data/benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_hard_rerun_t19.md`.

What this does and does not show:

- One task changed in each direction that matters: the retry rescued one Opus answer, and the vote rescued one router answer. On 40 tasks, with ranges this wide, that is not evidence for either option.
- The free replay on fresh3 found the same pattern: the vote costs money and rarely changes an answer.
- As the plan said, neither option becomes the default on the strength of this test. Both stay opt-in, and the held-out 300-task exam carries them only as a labelled exploratory arm.
- The hard set was used when the current rule was picked (see the caveat above), so these numbers are not from untouched data.
