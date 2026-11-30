"""Offline tests for experiments/t28_jev_classification.py. No Jev call, nothing written to data/."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "experiments"),
                str(Path(__file__).resolve().parent.parent / "src")]

import t28_jev_classification as t28  # noqa: E402
from router.adapters.typesafe import Decision  # noqa: E402

PROMPT = "Classify ...\na, b\n\nMessage: {}\n\nEnd your reply with one final line"


def task(i, ref):
    return {"id": f"t{i}", "prompt": PROMPT.format(f"msg {i}"), "reference": ref}


def log(ok, text, cost=0.001, routing=0.0):
    return {"quality_score": ok, "response_text": text, "cost_usd": cost, "routing_cost_usd": routing}


class Fake:
    def __init__(self, decisions):
        self.decisions, self.states = list(decisions), []

    def decide(self, state, instructions, criteria):
        self.states.append(state)
        return self.decisions.pop(0)


RB = mock.Mock(criteria={"a": "x", "b": "y"}, **{"render_instructions.return_value": "pick", "content_hash.return_value": "h"})


class T28(unittest.TestCase):
    def test_message_is_the_text_after_message(self):
        self.assertEqual(t28.message(PROMPT.format("two\nlines")), "two\nlines")
        with self.assertRaises(ValueError):
            t28.message("no block here")

    def test_decide_all_calls_only_for_unsaved_tasks_retries_once_and_sends_the_message_only(self):
        fake = Fake([Decision(None, success=False, error="HTTP 500"),
                     Decision("a", 0.95, {"a": 0.95, "b": 0.05}, input_tokens=1000)])
        saved = {"t0": {"choice": "b", "p": 0.5, "cost_usd": 0.0}}
        with mock.patch.object(t28, "force_mock", return_value=False):
            out = t28.decide_all([task(0, "a"), task(1, "a")], RB, saved, 0.05, client=fake)
        self.assertEqual(fake.states, ["msg 1", "msg 1"])
        self.assertEqual((out["t0"]["choice"], out["t1"]["choice"], out["t1"]["p"]), ("b", "a", 0.95))

    def test_decide_all_stops_on_failure_simulated_cap_or_mock(self):
        bad = [[Decision(None, success=False, error="x")] * 2, [Decision("a", 0.9, {"a": 0.9}, simulated=True)]]
        for decisions in bad:
            with mock.patch.object(t28, "force_mock", return_value=False), self.assertRaises(t28.Stop):
                t28.decide_all([task(1, "a")], RB, {}, 0.05, client=Fake(decisions))
        with mock.patch.object(t28, "force_mock", return_value=False), self.assertRaises(t28.Stop):
            t28.decide_all([task(1, "a")], RB, {}, 0.0, client=Fake([]))
        with mock.patch.object(t28, "force_mock", return_value=True), self.assertRaises(t28.Stop):
            t28.decide_all([task(1, "a")], RB, {}, 0.05, client=Fake([]))

    def test_rows_and_summary(self):
        tasks = [task(0, "a"), task(1, "a"), task(2, "b"), task(3, "b")]
        dec = {"t0": {"choice": "a", "p": 0.95, "cost_usd": 0.01},   # sure, right
               "t1": {"choice": "b", "p": 0.95, "cost_usd": 0.01},   # sure, wrong
               "t2": {"choice": "a", "p": 0.60, "cost_usd": 0.01},   # unsure, wrong -> Haiku's answer
               "t3": {"choice": "b", "p": 0.60, "cost_usd": 0.01}}   # unsure, right -> Haiku's answer
        haiku = {"t0": log(1.0, "Answer: a"), "t1": log(1.0, "Answer: a"), "t2": log(1.0, "Answer: b"),
                 "t3": log(0.0, "Answer: a")}
        router = {k: log(1.0, "Answer: x", cost=0.01, routing=0.01) for k in haiku}
        rows = t28.per_task(tasks, dec, haiku, router)
        self.assertEqual([r["jev_first_ok"] for r in rows], [1.0, 0.0, 1.0, 0.0])
        self.assertEqual([round(r["jev_first_cost"], 3) for r in rows], [0.01, 0.01, 0.011, 0.011])
        self.assertEqual([r["flagged"] for r in rows], [False, True, True, True])
        res = t28.evaluate(rows)
        self.assertEqual((res["jev_alone"]["accuracy"], res["jev_first"]["accuracy"], res["haiku"]["accuracy"]),
                         (0.5, 0.5, 0.75))
        self.assertEqual((res["at_bar"]["covered"], res["at_bar"]["accuracy"]), (2, 0.5))
        self.assertEqual(res["flags"], {"haiku_wrong": 1, "haiku_wrong_flagged": 1,
                                        "haiku_right": 3, "haiku_right_flagged": 2})
        self.assertAlmostEqual(res["router"]["cost"], 0.08)
        self.assertIn("Jev flagged 1 of them", t28.format_markdown(res))


if __name__ == "__main__":
    unittest.main()
