"""The two opt-in hard-task options: the truncation retry and the hard vote. Both are off by default."""

import hashlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_benchmark as rb  # noqa: E402
from router import api  # noqa: E402
from router.adapters.base import Adapter, Response  # noqa: E402
from router.api import (CONSENSUS_FIRST, CONSENSUS_LAST, RETRY_MAX_TOKENS, FrontierOnlyPolicy, RulesPolicy,
                        Router, default_policy)  # noqa: E402
from router.config import EFFORT_OFF, get_model, get_roster  # noqa: E402

RO = get_roster("cross_vendor")
PROMPT = "Which is right?\nEnd your reply with one final line in exactly this form:\nAnswer: <your answer>"
HARD = "data/public/benchmark/tasks_public_hard.json"
SMALL = Path(__file__).resolve().parent / "fixtures" / "t19_small_tasks.json"

GOLDEN_NO_FLAGS = [  # logged by run_benchmark._run at eb9a7d4, before this branch's option code
    ('router', 'cls-001', 'deepseek-chat', 24, 2, 9.6e-06, 0.0, 1.0, None, 'afa6e9ab3ac6'),
    ('router', 'cls-002', 'claude-opus-4-8', 54, 94, 0.00262, 0.0001347, 0.9426004535968029, None, 'a4fc6752cf19'),
    ('router', 'ext-001', 'deepseek-chat', 23, 2, 9.3e-06, 0.0, 1.0, None, '02649c8a0b65'),
    ('router', 'ext-002', 'claude-sonnet-5-5', 67, 90, 0.001034, 0.0001688, 0.8592320610010354, 'off', '01159d50c660'),
    ('router', 'gen-001', 'deepseek-chat', 28, 43, 6e-05, 0.0, 0.918620932943668, None, '86189dd13ba0'),
    ('router', 'gen-002', 'gpt-4o-mini', 82, 77, 5.85e-05, 0.0001889, 0.6773283807909851, None, 'a72c849cf994'),
    ('router', 'rsn-001', 'deepseek-chat', 22, 41, 5.58e-05, 0.0, 0.8230799200557938, None, '18aaa976b397'),
    ('router', 'rsn-002', 'gpt-4o-mini', 79, 64, 5.025e-05, 0.0001608, 0.1854221225066661, None, '137316873056'),
    ('frontier_only', 'cls-001', 'claude-opus-4-8', 24, 2, 0.00017, 0.0, 1.0, None, 'afa6e9ab3ac6'),
    ('frontier_only', 'cls-002', 'claude-opus-4-8', 54, 94, 0.00262, 0.0, 0.9426004535968029, None, 'a4fc6752cf19'),
    ('frontier_only', 'ext-001', 'claude-opus-4-8', 23, 2, 0.000165, 0.0, 1.0, None, '02649c8a0b65'),
    ('frontier_only', 'ext-002', 'claude-opus-4-8', 38, 91, 0.002465, 0.0, 0.9162341079733739, None, 'a7d9ad35a7b7'),
    ('frontier_only', 'gen-001', 'claude-opus-4-8', 28, 62, 0.00169, 0.0, 0.970347282583643, None, '55fc5099ff2c'),
    ('frontier_only', 'gen-002', 'claude-opus-4-8', 66, 129, 0.003555, 0.0, 0.9113226738380076, None, '04e5fd726e3c'),
    ('frontier_only', 'rsn-001', 'claude-opus-4-8', 22, 64, 0.00171, 0.0, 0.9465944815585174, None, '73e3beefb8c3'),
    ('frontier_only', 'rsn-002', 'claude-opus-4-8', 64, 107, 0.002995, 0.0, 0.8982324345396705, None, '74ddeacc7ec1'),
]


def run(task_type, replies, difficulty="medium", policy=None, retry=False, down=()):
    """replies: model -> text, or model -> list of per-call specs. A spec is an exception to raise,
    or (text, output_tokens, truncated[, success, simulated]). Models in `down` always raise.

    Returns the Result and the (model, prompt, effort, max_tokens) of every call that was made."""
    calls = []

    class Scripted(Adapter):
        def __init__(self, model):
            self.model = model

        def complete(self, prompt, effort=None, max_tokens=None):
            if self.model in down:
                raise ConnectionError("provider down")
            n = sum(c[0] == self.model for c in calls)
            calls.append((self.model, prompt, effort, max_tokens))
            spec = replies[self.model]
            item = spec[min(n, len(spec) - 1)] if isinstance(spec, list) else (spec, 100, False)
            if isinstance(item, Exception):
                raise item
            text, out, cut, ok, sim = (*item, True, False)[:5]
            return Response(text=text, input_tokens=1000, output_tokens=out, latency_ms=1.0,
                            model=self.model, simulated=sim, success=ok, truncated=cut)

    policy = policy or RulesPolicy(True, consensus_on=("reasoning", "extraction"))
    task = {"id": "t", "prompt": PROMPT, "task_type": task_type, "difficulty": difficulty}
    with mock.patch.object(api, "get_adapter", lambda m, allow_mock_fallback=True, **kw: Scripted(m)):
        return Router(policy, "cross_vendor", retry_truncated=retry).complete(PROMPT, task=task), calls


def usd(model, out=100):
    return get_model(model).cost_for_tokens(1000, out)


CUT = ("Working that never ends", 1024, False)  # OpenAI-style: no flag, but at the ceiling


class TestTruncationRetry(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(Router(FrontierOnlyPolicy(), "cross_vendor").retry_truncated)
        r, calls = run("classification", {RO.frontier: [CUT, ("Answer: x", 300, False)]},
                       policy=FrontierOnlyPolicy())
        self.assertEqual([c[0] for c in calls], [RO.frontier])
        self.assertEqual(r.text, CUT[0])
        self.assertAlmostEqual(r.answer_cost_usd, usd(RO.frontier, 1024))

    def test_fires_only_on_a_cut_off_answer(self):
        r, calls = run("classification", {RO.frontier: "Answer: x"}, policy=FrontierOnlyPolicy(), retry=True)
        self.assertEqual(len(calls), 1)
        self.assertFalse(any(e.startswith("retry: ") for e in r.trace))

    def test_frontier_arm_asks_once_more_at_4096_and_charges_both_calls_as_answer_cost(self):
        r, calls = run("classification", {RO.frontier: [CUT, ("Long.\nAnswer: x", 1500, False)]},
                       policy=FrontierOnlyPolicy(), retry=True)
        self.assertEqual([(c[0], c[1], c[3]) for c in calls],
                         [(RO.frontier, PROMPT, None), (RO.frontier, PROMPT, RETRY_MAX_TOKENS)])
        self.assertEqual(r.text, "Long.\nAnswer: x")
        self.assertAlmostEqual(r.answer_cost_usd, usd(RO.frontier, 1024) + usd(RO.frontier, 1500))
        self.assertEqual(r.routing_cost_usd, 0.0)
        self.assertIn(f"retry: {RO.frontier} cut off at 1024 tokens, asked again at 4096: Answer: line", r.trace)

    def test_the_anthropic_truncated_flag_also_fires_it(self):
        r, calls = run("classification", {RO.frontier: [("Cut", 900, True), ("Answer: x", 100, False)]},
                       policy=FrontierOnlyPolicy(), retry=True)
        self.assertEqual(len(calls), 2)

    def test_retries_only_once(self):
        r, calls = run("classification", {RO.frontier: [CUT, ("Still going", 4096, True)]},
                       policy=FrontierOnlyPolicy(), retry=True)
        self.assertEqual(len(calls), 2)
        self.assertEqual(r.text, "Still going")
        self.assertIn(f"retry: {RO.frontier} cut off at 1024 tokens, asked again at 4096: no Answer: line, "
                      "cut off again", r.trace)

    def test_router_arm_charges_the_cut_off_answer_as_routing_cost(self):
        # DeepSeek is cut off, its retry agrees with Haiku, so DeepSeek's retry is kept.
        r, calls = run("reasoning", {CONSENSUS_FIRST: "Answer: 4", RO.mid: [CUT, ("Answer: 4", 1200, False)]},
                       retry=True)
        self.assertEqual([(c[0], c[3]) for c in calls],
                         [(CONSENSUS_FIRST, None), (RO.mid, None), (RO.mid, RETRY_MAX_TOKENS)])
        self.assertEqual((r.model, r.text), (RO.mid, "Answer: 4"))
        self.assertAlmostEqual(r.answer_cost_usd, usd(RO.mid, 1200))
        self.assertAlmostEqual(r.routing_cost_usd, usd(CONSENSUS_FIRST) + usd(RO.mid, 1024))

    def test_a_caller_chosen_ceiling_is_left_alone(self):
        router = Router(FrontierOnlyPolicy(), "cross_vendor", retry_truncated=True)
        seen = []

        class Cut(Adapter):
            def complete(self, prompt, effort=None, max_tokens=None):
                seen.append(max_tokens)
                return Response(text="x", input_tokens=1, output_tokens=16, latency_ms=1.0,
                                model=RO.frontier, simulated=False, success=True, truncated=True)

        with mock.patch.object(api, "get_adapter", lambda m, allow_mock_fallback=True, **kw: Cut()):
            api.Ctx(router).call(RO.frontier, "hi", max_tokens=16)
        self.assertEqual(seen, [16])


class TestHardVote(unittest.TestCase):
    def policy(self):
        return RulesPolicy(True, consensus_on=("reasoning", "extraction"), hard_vote=True)

    def test_three_way_agreement_keeps_the_mid_answer_and_charges_the_vote(self):
        r, calls = run("reasoning", {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 4", RO.budget: "Answer: 4"},
                       difficulty="hard", policy=self.policy())
        self.assertEqual([c[0] for c in calls], [CONSENSUS_FIRST, RO.mid, RO.budget])
        self.assertEqual(r.model, RO.mid)
        self.assertAlmostEqual(r.routing_cost_usd, usd(CONSENSUS_FIRST) + usd(RO.budget))
        self.assertIn(f"{CONSENSUS_FIRST}, {RO.mid} and {RO.budget} agree (hard vote)", r.trace)

    def test_a_dissenting_vote_sends_the_task_to_sonnet(self):
        r, calls = run("reasoning", {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 4", RO.budget: "Answer: 5",
                                     CONSENSUS_LAST: "Answer: 6"}, difficulty="hard", policy=self.policy())
        self.assertEqual([c[0] for c in calls], [CONSENSUS_FIRST, RO.mid, RO.budget, CONSENSUS_LAST])
        self.assertEqual(calls[-1][2], EFFORT_OFF)
        self.assertEqual(r.model, CONSENSUS_LAST)
        self.assertAlmostEqual(r.routing_cost_usd, usd(CONSENSUS_FIRST) + usd(RO.mid) + usd(RO.budget))
        self.assertIn(f"hard vote: {RO.budget} differs -> {CONSENSUS_LAST}", r.trace)

    def test_a_task_not_predicted_hard_is_unchanged(self):
        replies = {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 4"}
        with_vote = run("reasoning", replies, difficulty="medium", policy=self.policy())
        without = run("reasoning", replies, difficulty="medium")
        self.assertEqual(with_vote[1], without[1])
        self.assertEqual((with_vote[0].model, with_vote[0].trace), (without[0].model, without[0].trace))

    def test_a_hard_extraction_task_is_unchanged(self):
        replies = {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 4"}
        with_vote = run("extraction", replies, difficulty="hard", policy=self.policy())
        without = run("extraction", replies, difficulty="hard")
        self.assertEqual(with_vote[1], without[1])
        self.assertEqual([c[0] for c in with_vote[1]], [CONSENSUS_FIRST, RO.mid])

    def test_a_disagreement_takes_the_existing_path(self):
        replies = {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 5", RO.budget: "Answer: 4"}
        with_vote = run("reasoning", replies, difficulty="hard", policy=self.policy())
        without = run("reasoning", replies, difficulty="hard")
        self.assertEqual(with_vote[1], without[1])
        self.assertEqual(with_vote[0].model, RO.budget)

    def test_off_by_default_and_tagged_when_on(self):
        self.assertFalse(default_policy().hard_vote)
        self.assertEqual(default_policy().report_tags(), ["classified", "agree", "consensus", "lookup"])
        self.assertEqual(default_policy(hard_vote=True).report_tags(),
                         ["classified", "agree", "consensus", "lookup", "hardvote"])
        r, calls = run("reasoning", {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 4"}, difficulty="hard")
        self.assertEqual([c[0] for c in calls], [CONSENSUS_FIRST, RO.mid])

    def test_dry_run_mirrors_the_vote(self):
        lookup = mock.Mock()
        lookup.classify.return_value = api.Classification(
            task_type="reasoning", difficulty="hard", cost_usd=0.0, model=None, simulated=False)
        ctx = api.Ctx(Router(default_policy(lookup=lookup), "cross_vendor"))
        self.assertEqual(default_policy(lookup=lookup).dry_run("p", {"id": "t", "prompt": "p"}, ctx).would_call,
                         [CONSENSUS_FIRST, RO.mid])
        self.assertEqual(default_policy(lookup=lookup, hard_vote=True).dry_run(
            "p", {"id": "t", "prompt": "p"}, ctx).would_call, [CONSENSUS_FIRST, RO.mid, RO.budget])


class TestBenchmarkWiring(unittest.TestCase):
    TASKS = [{"prompt": "unrelated prompt"}]

    def build(self, *flags):
        args = rb._build_parser().parse_args(list(flags))
        return args, rb._build_policy(args, self.TASKS)

    def test_options_keep_the_default_policy_and_add_themselves(self):
        args, plain = self.build()
        self.assertFalse(args.retry_truncated or args.hard_vote)
        for flags in (["--hard-vote"], ["--retry-truncated"], ["--hard-vote", "--retry-truncated"]):
            args, pol = self.build(*flags)
            self.assertTrue(rb._is_default_run(args))
            self.assertEqual((pol.agree_on, pol.consensus_on, pol.use_labels),
                             (plain.agree_on, plain.consensus_on, plain.use_labels))
            self.assertIsNotNone(pol.lookup)
            self.assertEqual(pol.hard_vote, "--hard-vote" in flags)

    def test_report_names_for_the_hard_set_runs(self):
        names = [rb._policy_report_path("cross_vendor", True, default_policy(hard_vote=v), None, HARD, retry=r).name
                 for v, r in ((False, False), (False, True), (True, True))]
        self.assertEqual(names, [
            "benchmark_report_cross_vendor_classified_agree_consensus_lookup_public_hard.md",
            "benchmark_report_cross_vendor_classified_agree_consensus_lookup_retry_public_hard.md",
            "benchmark_report_cross_vendor_classified_agree_consensus_lookup_hardvote_retry_public_hard.md"])

    def test_hard_vote_is_refused_where_it_would_be_ignored(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            rb._run(["--hard-vote", "--strategy", "cascade"])


    def test_hard_vote_is_refused_where_it_could_never_fire_or_another_model_would_vote(self):
        for flags in (["--classic"], ["--agree-on", "reasoning"], ["--consensus-on", "extraction"],
                      ["--classify"], ["--roster", "claude_tiers", "--consensus-on", "reasoning"]):
            with self.subTest(flags=flags), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                rb._run(["--hard-vote", *flags])

    def test_hard_vote_is_accepted_with_reasoning_in_the_consensus_rule(self):
        for flags in ([], ["--consensus-on", "reasoning", "--lookup"]):
            args = rb._build_parser().parse_args(["--hard-vote", *flags])
            self.assertTrue(rb._build_policy(args, self.TASKS).hard_vote)

    def test_the_spend_reserve_is_larger_only_with_the_retry(self):
        self.assertEqual(rb._TASK_RESERVE_USD, 0.10)
        self.assertEqual(rb._RETRY_TASK_RESERVE_USD, 0.20)
        for retry, want in ((False, 0.10), (True, 0.20)):
            with mock.patch.object(rb.guards, "_run_tasks") as inner:
                rb._run_tasks("router", [], 4, 1.0, retry)
            self.assertEqual(inner.call_args.kwargs["reserve"], want)
        with mock.patch.object(rb.guards, "_run_tasks") as inner:
            rb._run_tasks("router", [], 4, 1.0)
        self.assertEqual(inner.call_args.kwargs["reserve"], 0.10)

    def test_a_mock_run_with_no_flags_logs_exactly_what_it_did_before_this_branch(self):
        rows = []

        def log_run(**kw):
            rows.append((kw["strategy"], kw["task_id"], kw["model"], kw["input_tokens"], kw["output_tokens"],
                         round(kw["cost_usd"], 9), round(kw["routing_cost_usd"] or 0.0, 9), kw["quality_score"],
                         kw["effort"], hashlib.sha256((kw["response_text"] or "").encode()).hexdigest()[:12]))

        with mock.patch.dict(os.environ, {"AWR_FORCE_MOCK": "1"}), \
                mock.patch.object(rb.db, "log_run", log_run), mock.patch.object(rb.db, "init_db"), \
                mock.patch.object(rb, "build_report", return_value=mock.Mock(all_real=False)), \
                mock.patch.object(rb, "print_report"), mock.patch.object(rb, "format_report_markdown", return_value=""), \
                mock.patch.object(rb, "_policy_report_path", return_value=mock.Mock()), mock.patch("builtins.print"):
            rb._run(["--tasks", str(SMALL)])
        self.assertEqual(rows, GOLDEN_NO_FLAGS)


class TestRetryFailuresAndSpend(unittest.TestCase):
    def test_a_retry_that_raises_keeps_the_cut_off_answer_and_charges_nothing_extra(self):
        r, calls = run("classification", {RO.frontier: [CUT, TimeoutError("slow")]}, policy=FrontierOnlyPolicy(),
                       retry=True)
        self.assertEqual((r.text, len(calls)), (CUT[0], 2))
        self.assertAlmostEqual(r.answer_cost_usd, usd(RO.frontier, 1024))
        self.assertIn(f"provider error on {RO.frontier} (TimeoutError, retry): kept the cut-off answer", r.trace)

    def test_an_unsuccessful_retry_keeps_the_cut_off_answer(self):
        r, calls = run("classification", {RO.frontier: [CUT, ("", 0, False, False, False)]},
                       policy=FrontierOnlyPolicy(), retry=True)
        self.assertEqual(r.text, CUT[0])
        self.assertAlmostEqual(r.answer_cost_usd, usd(RO.frontier, 1024))
        self.assertIn(f"provider error on {RO.frontier} (retry): kept the cut-off answer", r.trace)

    def test_a_simulated_retry_never_replaces_a_real_answer(self):
        r, calls = run("classification", {RO.frontier: [CUT, ("Answer: x", 200, False, True, True)]},
                       policy=FrontierOnlyPolicy(), retry=True)
        self.assertEqual((r.text, r.simulated), (CUT[0], False))
        self.assertAlmostEqual(r.answer_cost_usd, usd(RO.frontier, 1024))
        self.assertIn(f"retry on {RO.frontier} was simulated: kept the real cut-off answer", r.trace)
        self.assertFalse(any(e.startswith("retry: ") for e in r.trace))

    def test_the_retry_goes_to_the_model_that_actually_answered_after_a_failover(self):
        router = Router(FrontierOnlyPolicy(), "cross_vendor", retry_truncated=True)
        calls = []

        class Scripted(Adapter):
            def __init__(self, model):
                self.model = model

            def complete(self, prompt, effort=None, max_tokens=None):
                if self.model == RO.budget:
                    raise ConnectionError("provider down")
                calls.append((self.model, max_tokens))
                out = 1024 if max_tokens is None else 300
                return Response(text="Answer: x", input_tokens=1000, output_tokens=out, latency_ms=1.0,
                                model=self.model, simulated=False, success=True)

        ctx = api.Ctx(router)
        with mock.patch.object(api, "get_adapter", lambda m, allow_mock_fallback=True, **kw: Scripted(m)):
            resp = ctx.call(RO.budget, PROMPT)
        self.assertEqual(calls, [(RO.mid, None), (RO.mid, RETRY_MAX_TOKENS)])
        self.assertEqual((resp.model, resp.output_tokens), (RO.mid, 300))
        self.assertAlmostEqual(ctx.discarded_usd, usd(RO.mid, 1024))

    def test_retry_and_vote_calls_reach_the_spend_meter(self):
        from router import adapters
        replies = {CONSENSUS_FIRST: [("Answer: 4", 100, False)], RO.mid: [CUT, ("Answer: 4", 300, False)],
                   RO.budget: [("Answer: 5", 100, False)], CONSENSUS_LAST: [("Answer: 4", 100, False)]}
        made = []

        class Inner(Adapter):
            def __init__(self, model):
                self.model = model

            def complete(self, prompt, effort=None, max_tokens=None):
                n = sum(m == self.model for m, _ in made)
                text, out, cut = replies[self.model][min(n, len(replies[self.model]) - 1)]
                made.append((self.model, out))
                return Response(text=text, input_tokens=1000, output_tokens=out, latency_ms=1.0,
                                model=self.model, simulated=False, success=True, truncated=cut)

        policy = RulesPolicy(True, consensus_on=("reasoning", "extraction"), hard_vote=True)
        task = {"id": "t", "prompt": PROMPT, "task_type": "reasoning", "difficulty": "hard"}
        before = adapters.SpendMeter.usd
        with mock.patch.object(adapters, "force_mock", return_value=False), \
                mock.patch.object(adapters, "get_api_key", return_value="not-a-real-key"), \
                mock.patch.object(adapters, "_build_real_adapter", lambda m, p, k: Inner(m)):
            r = Router(policy, "cross_vendor", use_cache=False, retry_truncated=True).complete(PROMPT, task=task)
        spent = adapters.SpendMeter.usd - before
        self.assertEqual([m for m, _ in made], [CONSENSUS_FIRST, RO.mid, RO.mid, RO.budget, CONSENSUS_LAST])
        self.assertAlmostEqual(spent, sum(usd(m, out) for m, out in made))
        self.assertAlmostEqual(r.answer_cost_usd + r.routing_cost_usd, spent)


class TestVoteFailoverWording(unittest.TestCase):
    def test_a_vote_answered_by_the_mid_model_after_a_failover_is_not_called_a_dissent(self):
        policy = RulesPolicy(True, consensus_on=("reasoning", "extraction"), hard_vote=True)
        r, calls = run("reasoning", {CONSENSUS_FIRST: "Answer: 4", RO.mid: "Answer: 4", CONSENSUS_LAST: "Answer: 4"},
                       difficulty="hard", policy=policy, down=(RO.budget,))
        self.assertEqual([c[0] for c in calls], [CONSENSUS_FIRST, RO.mid, RO.mid, CONSENSUS_LAST])
        self.assertIn(f"hard vote: {RO.mid} answered after a failover: no independent third vote "
                      f"-> {CONSENSUS_LAST}", r.trace)
        self.assertFalse(any("differs" in e for e in r.trace))


if __name__ == "__main__":
    unittest.main()
