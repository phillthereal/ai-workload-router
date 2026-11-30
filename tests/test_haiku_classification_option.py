"""Offline tests for the opt-in haiku-classification setting (T27). No provider call."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

import run_benchmark as rb  # noqa: E402
from router import api  # noqa: E402
from router.api import CONSENSUS_FIRST, Router, RulesPolicy, default_policy  # noqa: E402
from router.config import EFFORT_OFF, get_roster  # noqa: E402
from test_hard_task_options import PROMPT, run, usd  # noqa: E402

RO = get_roster("cross_vendor")
REPLIES = {CONSENSUS_FIRST: "Answer: a", RO.budget: "Answer: a", RO.mid: "Answer: b", RO.frontier: "Answer: c",
           api.CONSENSUS_LAST: "Answer: d"}


def policy(on=True, **kw):
    return RulesPolicy(True, agree_on=("classification",), consensus_on=("reasoning", "extraction"),
                       haiku_classification=on, **kw)


class HaikuClassificationOption(unittest.TestCase):
    def test_off_by_default_classification_keeps_the_agreement_check(self):
        self.assertFalse(default_policy().haiku_classification)
        self.assertFalse(RulesPolicy().haiku_classification)
        r, calls = run("classification", REPLIES, policy=policy(on=False))
        self.assertEqual([c[0] for c in calls], [RO.budget, RO.mid, RO.frontier])
        self.assertEqual(r.model, RO.frontier)

    def test_on_classification_is_one_haiku_call_thinking_off_same_prompt(self):
        r, calls = run("classification", REPLIES, policy=policy())
        self.assertEqual(calls, [(CONSENSUS_FIRST, PROMPT, EFFORT_OFF, calls[0][3])])
        self.assertEqual((r.model, r.text), (CONSENSUS_FIRST, "Answer: a"))
        self.assertAlmostEqual(r.answer_cost_usd, usd(CONSENSUS_FIRST))
        self.assertEqual(r.routing_cost_usd, 0.0)
        self.assertIn("no cross-check", r.trace[-1])

    def test_on_other_types_are_untouched(self):
        for task_type in ("reasoning", "extraction", "short_generation"):
            with self.subTest(task_type=task_type):
                on, off = run(task_type, REPLIES, policy=policy()), run(task_type, REPLIES, policy=policy(on=False))
                self.assertEqual(on[1], off[1])
                self.assertEqual((on[0].model, on[0].text, on[0].answer_cost_usd, on[0].routing_cost_usd),
                                 (off[0].model, off[0].text, off[0].answer_cost_usd, off[0].routing_cost_usd))

    def test_a_frontier_pin_wins(self):
        r, calls = run("classification", REPLIES, policy=policy(frontier_on=("classification",)))
        self.assertNotIn(CONSENSUS_FIRST, [c[0] for c in calls])
        self.assertEqual(r.model, RO.frontier)

    def test_tag_and_dry_run_mirror(self):
        self.assertEqual(default_policy(haiku_classification=True).report_tags(),
                         ["classified", "agree", "consensus", "lookup", "haikucls"])
        lookup = mock.Mock()
        lookup.classify.return_value = api.Classification(
            task_type="classification", difficulty="easy", cost_usd=0.0, model=None, simulated=False)
        ctx = api.Ctx(Router(default_policy(lookup=lookup), "cross_vendor"))
        task = {"id": "t", "prompt": "p"}
        self.assertEqual(default_policy(lookup=lookup).dry_run("p", task, ctx).would_call, [RO.budget, RO.mid])
        plan = default_policy(lookup=lookup, haiku_classification=True).dry_run("p", task, ctx)
        self.assertEqual((plan.would_call, plan.would_keep), ([CONSENSUS_FIRST], CONSENSUS_FIRST))

    def test_benchmark_flag(self):
        tasks = [{"prompt": "unrelated prompt"}]
        args = rb._build_parser().parse_args([])
        self.assertFalse(args.haiku_classification or rb._build_policy(args, tasks).haiku_classification)
        args = rb._build_parser().parse_args(["--haiku-classification"])
        self.assertTrue(rb._is_default_run(args))
        self.assertTrue(rb._build_policy(args, tasks).haiku_classification)
        for flags in (["--strategy", "cascade"], ["--learned"]):
            with self.subTest(flags=flags), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                rb._run(["--haiku-classification", *flags])


if __name__ == "__main__":
    unittest.main()
