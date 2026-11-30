"""Tests for the baseline ladder (router.benchmark.baselines and run_baselines.py). Offline."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("AWR_FORCE_MOCK", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import run_baselines as rb  # noqa: E402
from router import db  # noqa: E402
from router.adapters import cache  # noqa: E402
from router.api import Router  # noqa: E402
from router.benchmark import baselines as bl  # noqa: E402


def arm(costs, qualities):
    return {f"t{i}": (c, q) for i, (c, q) in enumerate(zip(costs, qualities))}


class TestSingleModelPolicy(unittest.TestCase):
    def test_answers_on_its_model_with_no_routing_cost(self):
        p = bl.SingleModelPolicy("gpt-4o-mini")
        self.assertEqual(p.name, "single:gpt-4o-mini")
        self.assertEqual(p.report_tags(), [])
        r = Router(p, allow_mock_fallback=True).complete("What is 2+2?")
        self.assertEqual(r.model, "gpt-4o-mini")
        self.assertEqual(r.routing_cost_usd, 0.0)
        self.assertIsNone(r.effort)

    def test_effort_mirrors_the_default_rule(self):
        from router.api import CONSENSUS_FIRST, CONSENSUS_LAST
        from router.config import EFFORT_OFF
        self.assertEqual((CONSENSUS_FIRST, CONSENSUS_LAST), ("claude-haiku-5-5", "claude-sonnet-5-5"))
        self.assertEqual(bl.single_model_effort("claude-haiku-5-5"), EFFORT_OFF)
        self.assertEqual(bl.single_model_effort("claude-sonnet-5-5"), EFFORT_OFF)
        for m in ("gpt-4o-mini", "deepseek-chat", "claude-opus-4-8"):
            self.assertIsNone(bl.single_model_effort(m))
        r = Router(bl.SingleModelPolicy("claude-sonnet-5-5"), allow_mock_fallback=True).complete("Hi?")
        self.assertEqual((r.model, r.effort), ("claude-sonnet-5-5", EFFORT_OFF))

    def test_run_order_is_cheapest_first_sonnet_last(self):
        order = bl.run_order(["claude-sonnet-5-5", "deepseek-chat", "gpt-4o-mini", "claude-haiku-5-5"])
        self.assertEqual(order, ["claude-haiku-5-5", "gpt-4o-mini", "deepseek-chat", "claude-sonnet-5-5"])


class TestUniformRandom(unittest.TestCase):
    def test_exact_expectation(self):
        singles = {"a": arm([1, 1], [0, 1]), "b": arm([3, 3], [1, 1])}
        cost, q = bl.uniform_random(singles)
        self.assertAlmostEqual(cost, 4.0)
        self.assertAlmostEqual(q, 0.75)

    def test_arms_must_cover_the_same_tasks(self):
        with self.assertRaises(ValueError):
            bl.uniform_random({"a": arm([1], [1]), "b": arm([1, 1], [1, 1])})


class TestNoSkillLine(unittest.TestCase):
    def test_hull_drops_points_below_and_past_the_best(self):
        hull = bl.no_skill_hull({"A": (1, 0.5), "B": (2, 0.9), "C": (3, 0.95),
                                 "D": (2.5, 0.6), "E": (4, 0.9)})
        self.assertEqual([h.model for h in hull], ["A", "B", "C"])

    def test_hull_skips_a_point_under_the_chord(self):
        hull = bl.no_skill_hull({"A": (1, 0.5), "B": (2, 0.6), "C": (3, 0.9)})
        self.assertEqual([h.model for h in hull], ["A", "C"])

    def test_interpolation_and_ends(self):
        hull = bl.no_skill_hull({"A": (1, 0.5), "B": (2, 0.9), "C": (3, 0.95)})
        mix = bl.no_skill_line(hull, 1.5)
        self.assertEqual((mix.a, mix.b), ("A", "B"))
        self.assertAlmostEqual(mix.p, 0.5)
        self.assertAlmostEqual(mix.quality, 0.7)
        self.assertIsNone(bl.no_skill_line(hull, 0.5))
        top = bl.no_skill_line(hull, 5)
        self.assertEqual((top.a, top.b, top.p, top.quality), ("C", "C", 1.0, 0.95))


# A costs 1/task (quality .5 overall), B 3/task (quality 1). The router costs 2/task but scores .25.
SINGLES = {"A": arm([1] * 4, [0, 0, 1, 1]), "B": arm([3] * 4, [1, 1, 1, 1])}
WEAK_ROUTER = arm([2] * 4, [0, 0, 0.5, 0.5])


class TestRouterVsNoSkill(unittest.TestCase):
    def test_router_below_the_line(self):
        r = bl.router_vs_no_skill(WEAK_ROUTER, SINGLES)
        self.assertEqual((r["a"], r["b"]), ("A", "B"))
        self.assertAlmostEqual(r["p"], 0.5)
        self.assertAlmostEqual(r["mix_quality"], 0.75)
        self.assertAlmostEqual(r["diff"], -0.5)
        self.assertLess(r["hi"], 0)

    def test_router_cheaper_than_every_model(self):
        self.assertIsNone(bl.router_vs_no_skill(arm([0.1] * 4, [1] * 4), SINGLES))


class TestOracles(unittest.TestCase):
    def setUp(self):
        self.singles = {
            "F": arm([10] * 6, [1, 0, 1, 1, 0.5, 0.8]),
            "A": arm([1] * 6, [1, 1, 0, 1, 0.4, 0.8]),
            "B": arm([3] * 6, [1, 1, 1, 0, 0.9, 1.0]),
        }

    def test_match_frontier(self):
        o = bl.oracle_match_frontier(self.singles, "F")
        self.assertEqual(o["chosen"], {"t0": "A", "t1": "A", "t2": "B", "t3": "A", "t4": "B", "t5": "A"})
        self.assertAlmostEqual(o["cost"], 10)
        self.assertEqual(o["wins"], {"A": 4, "B": 2})

    def test_best_answer(self):
        o = bl.oracle_best_answer(self.singles)
        self.assertEqual(o["chosen"]["t5"], "B")
        self.assertEqual(o["chosen"]["t1"], "A")  # cheapest among tied best scores
        self.assertAlmostEqual(o["quality"], 1.0 - 0.1 / 6)


class TestVersusSingle(unittest.TestCase):
    def test_a_single_model_dominates_the_router(self):
        vs = bl.versus_single(WEAK_ROUTER, SINGLES)
        self.assertEqual(vs["models"]["A"]["verdict"], "dominated")
        self.assertEqual(vs["models"]["B"]["verdict"], "cheaper-but-worse")
        self.assertEqual(vs["best_at_router_price"], "A")
        self.assertAlmostEqual(vs["models"]["A"]["quality_diff"], -0.25)
        self.assertAlmostEqual(vs["models"]["A"]["cost_diff"], 4.0)
        # Four tasks are too few to separate A from the router: the sentence must say so.
        self.assertEqual(vs["models"]["A"]["quality_call"], "not-separable")
        text = bl.what_this_shows(vs, bl.router_vs_no_skill(WEAK_ROUTER, SINGLES), {"A": "Model A"})
        self.assertIn("Model A alone cost less ($4.0000 vs $8.0000) and its quality cannot be told apart "
                      "from the router's on these 4 tasks", text)
        self.assertIn("the router scored lower", text)  # the no-skill difference is -0.5 on every task
        self.assertNotIn("No single model was at least as good", text)

    def test_a_clearly_better_cheaper_single_model(self):
        singles = {"A": arm([1] * 20, [1] * 20), "B": arm([3] * 20, [1] * 20)}
        vs = bl.versus_single(arm([2] * 20, [0] * 20), singles)
        self.assertEqual(vs["models"]["A"]["quality_call"], "single-better")
        text = bl.what_this_shows(vs, bl.router_vs_no_skill(arm([2] * 20, [0] * 20), singles), {})
        self.assertIn("A alone cost less ($20.0000 vs $40.0000) and scored higher", text)
        self.assertIn("the router does not beat it", text)

    def test_other_verdicts(self):
        self.assertEqual(bl.verdict(2, 1.0, 4, 0.5), "dominates")
        self.assertEqual(bl.verdict(8, 0.9, 4, 0.5), "dearer-but-better")
        self.assertEqual(bl.verdict(4, 0.5, 4, 0.5), "dominated")  # a tie counts against the router

    def test_no_model_as_cheap_as_the_router(self):
        vs = bl.versus_single(arm([0.1] * 4, [1] * 4), SINGLES)
        self.assertIsNone(vs["best_at_router_price"])
        self.assertEqual({r["verdict"] for r in vs["models"].values()}, {"dominates"})


def vsd(models, rc=1.0, rq=0.8, n=300):
    """A hand-made versus_single result: models = {name: (cost, quality, diff, lo, hi)}."""
    rows = {m: {"cost": c, "quality": q, "quality_diff": d, "lo": lo, "hi": hi, "cost_diff": rc - c,
                "verdict": bl.verdict(rc, rq, c, q), "quality_call": bl.quality_call(lo, hi)}
            for m, (c, q, d, lo, hi) in models.items()}
    return {"router_cost": rc, "router_quality": rq, "models": rows, "best_at_router_price": None, "n": n}


def nsd(a, b, p, a_cost, mix_q, lo, hi, rc=1.0, rq=0.8):
    return {"a": a, "b": b, "p": p, "a_cost": a_cost, "b_cost": a_cost, "router_cost": rc,
            "router_quality": rq, "mix_quality": mix_q, "diff": rq - mix_q, "lo": lo, "hi": hi,
            "quality_call": bl.quality_call(lo, hi), "n": 300}


class TestQualityCallSentences(unittest.TestCase):
    def test_quality_call(self):
        self.assertEqual(bl.quality_call(0.01, 0.2), "router-better")
        self.assertEqual(bl.quality_call(-0.2, -0.01), "single-better")
        self.assertEqual(bl.quality_call(-0.01, 0.2), "not-separable")
        self.assertEqual(bl.quality_call(0.0, 0.2), "not-separable")

    def test_cheaper_not_separable_is_said_plainly(self):
        # The point estimate favours the router, but the range straddles 0.
        vs = vsd({"Cheap": (0.5, 0.79, 0.01, -0.02, 0.04)})
        self.assertEqual(vs["models"]["Cheap"]["verdict"], "dearer-but-better")
        text = bl.what_this_shows(vs, None, {})
        self.assertIn("Cheap alone cost less ($0.5000 vs $1.0000) and its quality cannot be told apart "
                      "from the router's on these 300 tasks", text)
        self.assertNotIn("No single model was at least as good", text)

    def test_no_single_model_as_good_only_when_all_cheaper_are_router_better(self):
        vs = vsd({"Cheap": (0.5, 0.6, 0.2, 0.1, 0.3), "Dear": (5.0, 0.9, -0.1, -0.2, -0.05)})
        text = bl.what_this_shows(vs, None, {})
        self.assertIn("No single model was at least as good as the router at the same or lower cost", text)
        self.assertIn("Dear, the best-scoring model that costs more than the router ($5.0000 vs $1.0000): "
                      "Dear scored higher", text)

    def test_dearer_not_separable(self):
        text = bl.what_this_shows(vsd({"Dear": (5.0, 0.81, -0.01, -0.05, 0.03)}), None, {})
        self.assertIn("No single model costs as little as the router", text)
        self.assertIn("their quality cannot be told apart", text)

    def test_no_skill_p1_says_cheaper_not_same_cost(self):
        text = bl.what_this_shows(vsd({}), nsd("Best", "Best", 1.0, 0.7, 0.85, -0.1, -0.01), {})
        self.assertIn("Best alone, the best single model on quality, is cheaper than the router "
                      "($0.7000 vs $1.0000)", text)
        self.assertIn("the router scored lower", text)
        self.assertNotIn("At the same cost", text)

    def test_no_skill_mix_says_same_cost(self):
        ns = nsd("A", "B", 0.4, 0.2, 0.7, 0.02, 0.2)
        text = bl.what_this_shows(vsd({}), ns, {})
        self.assertIn("At the same cost, a coin toss between A and B scores 0.700 against the router's 0.800: "
                      "the router scored higher", text)

    def test_no_skill_report_line_for_p1(self):
        ld = {"router_vs_no_skill": nsd("claude-opus-4-8", "claude-opus-4-8", 1.0, 0.7, 0.85, -0.1, -0.01)}
        line = rb._no_skill_line(ld["router_vs_no_skill"], lambda m: m)
        self.assertIn("costs more than claude-opus-4-8 ($0.7000)", line)
        self.assertNotIn("otherwise", line)


class TestOpus55Arm(unittest.TestCase):
    def test_opus_55_runs_adaptive_medium_with_the_thinking_ceiling(self):
        from router.adapters.anthropic_adapter import AnthropicAdapter
        self.assertEqual(bl.single_model_effort("claude-opus-5-5"), "medium")
        kwargs = AnthropicAdapter("claude-opus-5-5", "k")._request_kwargs("medium", None)
        self.assertEqual(kwargs["thinking"], {"type": "adaptive"})
        self.assertEqual(kwargs["output_config"], {"effort": "medium"})
        self.assertEqual(kwargs["max_tokens"], 8192)
        r = Router(bl.SingleModelPolicy("claude-opus-5-5"), allow_mock_fallback=True).complete("Hi?")
        self.assertEqual((r.model, r.effort), ("claude-opus-5-5", "medium"))


class TestEffortNote(unittest.TestCase):
    def test_note_is_unchanged_without_a_thinking_arm(self):
        self.assertEqual(bl.effort_note({}), bl.EFFORT_REASON)

    def test_note_names_a_thinking_arm_and_does_not_claim_none_is_handicapped(self):
        note = bl.effort_note({"claude-opus-5-5": "medium"})
        self.assertIn("claude-opus-5-5 (adaptive thinking, effort medium) cannot be run without thinking", note)
        self.assertIn("8,192", note)
        self.assertNotIn("so no baseline is handicapped", note)


class TestOutSuffix(unittest.TestCase):
    def test_suffix_is_appended_to_all_three_names(self):
        tasks = "data/public/benchmark/tasks_public_fresh2.json"
        for real, stem in ((True, "baseline_ladder_public_fresh2_opus55"),
                           (False, "baseline_ladder_simulated_public_fresh2_opus55")):
            p = rb._output_paths(tasks, real, suffix="_opus55")
            self.assertEqual((p["md"].name, p["json"].name, p["csv"].name),
                             (stem + ".md", stem + ".json", stem + "_per_task.csv"))
        self.assertEqual(rb._output_paths(tasks, True)["md"].name, "baseline_ladder_public_fresh2.md")

    def test_suffix_with_other_characters_is_refused(self):
        import argparse
        for bad in ("../x", "a b", "a/b", "a.b", "\u00e9"):
            with self.assertRaises(argparse.ArgumentTypeError):
                rb._out_suffix(bad)
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                rb._build_parser().parse_args(["--tasks", "t", "--router-run-group", "g", "--out-suffix", bad])
        self.assertEqual(rb._out_suffix("_a-B_9"), "_a-B_9")


class TestSimulatedNeverPublished(unittest.TestCase):
    def test_simulated_paths(self):
        tasks = "data/public/benchmark/tasks_public_fresh2.json"
        live = rb._output_paths(tasks, all_real=True)
        sim = rb._output_paths(tasks, all_real=False)
        self.assertEqual(live["md"].name, "baseline_ladder_public_fresh2.md")
        for key in ("md", "json", "csv"):
            self.assertIn("_simulated_", sim[key].name)
            self.assertNotEqual(sim[key], live[key])


TASKS = [
    {"id": "c1", "task_type": "classification", "difficulty": "easy", "prompt": "Sentiment of 'great'?",
     "reference": "positive", "scoring": "final_answer"},
    {"id": "r1", "task_type": "reasoning", "difficulty": "medium", "prompt": "What is 6*7?",
     "reference": "42", "scoring": "final_answer"},
    {"id": "g1", "task_type": "short_generation", "difficulty": "easy", "prompt": "Write a haiku about rain.",
     "reference": "A haiku about rain.", "scoring": "rubric_judge"},
]


class TestEndToEndMockRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.data = tmp / "data"
        self.data.mkdir()
        self.tasks = tmp / "tasks_tiny.json"
        self.tasks.write_text(json.dumps({"version": 2, "tasks": TASKS}))
        self.db = tmp / "runs.db"
        db.init_db(self.db)
        for t in TASKS:  # a fake real router run group: router and frontier_only rows
            for strategy, model, cost in (("router", "gpt-4o-mini", 0.001), ("frontier_only", "claude-opus-4-8", 0.02)):
                db.log_run(run_group="G", strategy=strategy, task_id=t["id"], task_type=t["task_type"],
                           difficulty=t["difficulty"], model=model, input_tokens=50, output_tokens=20,
                           cost_usd=cost, latency_ms=1.0, quality_score=1.0, success=True,
                           routing_cost_usd=0.0005 if strategy == "router" else 0.0, db_path=self.db)
        self.patches = [mock.patch.object(db, "DB_PATH", self.db), mock.patch.object(rb, "DATA_DIR", self.data),
                        mock.patch.object(cache, "CACHE_DIR", tmp / "cache")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _main(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rb.main(["--tasks", str(self.tasks), "--router-run-group", "G", "--models", "gpt-4o-mini",
                     "claude-haiku-5-5", *extra])
        return out.getvalue()

    def test_mock_run_writes_only_simulated_names(self):
        self.assertEqual(os.environ.get("AWR_FORCE_MOCK"), "1")
        self._main()
        names = sorted(p.name for p in self.data.iterdir())
        self.assertEqual(names, ["baseline_ladder_simulated_tiny.json", "baseline_ladder_simulated_tiny.md",
                                 "baseline_ladder_simulated_tiny_per_task.csv"])
        report = (self.data / "baseline_ladder_simulated_tiny.md").read_text()
        self.assertTrue(report.startswith("> **PARTIALLY SIMULATED**"))
        for section in ("## What this shows", "## Every arm", "## Router versus each single model",
                        "## No-skill line", "## Oracles", "## Mean quality by task type", "`G`"):
            self.assertIn(section, report)
        ladder = json.loads((self.data / "baseline_ladder_simulated_tiny.json").read_text())
        kinds = sorted({a["kind"] for a in ladder["arms"]})
        self.assertEqual(kinds, ["frontier", "oracle", "random", "router", "single"])
        csv_lines = (self.data / "baseline_ladder_simulated_tiny_per_task.csv").read_text().splitlines()
        self.assertEqual(len(csv_lines), 1 + 3 * len(ladder["arms"]))
        rows = db.fetch_runs(ladder["baseline_run_group"], db_path=self.db)
        self.assertEqual(sorted({r["strategy"] for r in rows}), ["single:claude-haiku-5-5", "single:gpt-4o-mini"])
        self.assertTrue(all(r["simulated"] for r in rows))
        efforts = {r["strategy"]: r["effort"] for r in rows}
        self.assertEqual(efforts, {"single:claude-haiku-5-5": "off", "single:gpt-4o-mini": None})
        self.assertLess(min(r["id"] for r in rows if r["model"] == "claude-haiku-5-5"),
                        min(r["id"] for r in rows if r["model"] == "gpt-4o-mini"))  # cheapest ran first
        arm_effort = {a["name"]: a["effort"] for a in ladder["arms"]}
        self.assertEqual(arm_effort["single:claude-haiku-5-5"], "off")
        self.assertEqual(arm_effort["single:gpt-4o-mini"], "none")
        self.assertIn("thinking off", ladder["effort_note"])
        self.assertIn("| single:claude-haiku-5-5 | off |", report)

    def test_estimate_makes_no_call_and_writes_nothing(self):
        with mock.patch.object(rb, "get_adapter", side_effect=AssertionError("provider call")), \
                mock.patch("router.api.get_adapter", side_effect=AssertionError("provider call")):
            out = self._main("--estimate")
        self.assertIn("TOTAL realistic answers", out)
        self.assertIn("gpt-4o-mini", out)
        self.assertEqual(list(self.data.iterdir()), [])
        self.assertEqual(len(db.fetch_runs("G", db_path=self.db)), 6)

    def _log(self, group, strategy, model, quality=1.0, simulated=False, task_ids=None):
        for t in TASKS:
            if task_ids is None or t["id"] in task_ids:
                db.log_run(run_group=group, strategy=strategy, task_id=t["id"], task_type=t["task_type"],
                           difficulty=t["difficulty"], model=model, input_tokens=40, output_tokens=10,
                           cost_usd=0.0001, latency_ms=1.0, quality_score=quality, success=True,
                           simulated=simulated, effort="off" if "haiku" in model else None, db_path=self.db)

    def test_refuses_an_uncapped_paid_run(self):
        with mock.patch.object(rb, "force_mock", return_value=False), \
                mock.patch.object(rb, "get_adapter", side_effect=AssertionError("provider call")), \
                mock.patch("router.api.get_adapter", side_effect=AssertionError("provider call")), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            self._main()
        self.assertIn("refusing an uncapped paid run", err.getvalue())
        self.assertEqual(list(self.data.iterdir()), [])
        self.assertEqual(len(db.fetch_runs("G", db_path=self.db)), 6)

    def test_only_a_strictly_scored_run_can_be_live(self):
        self._log("S", "single:gpt-4o-mini", "gpt-4o-mini")
        tasks = rb.load_tasks(str(self.tasks))
        router_rows, frontier_rows = rb._load_group("G", tasks)
        singles = rb._load_singles("S", tasks)
        mock_path = rb.build_ladder(tasks, singles, router_rows, frontier_rows, "G", "S", strict_scored=False)
        self.assertEqual(mock_path["status"], "PARTIALLY SIMULATED")
        strict = rb.build_ladder(tasks, singles, router_rows, frontier_rows, "G", "S", strict_scored=True)
        self.assertEqual(strict["status"], "LIVE")

    def test_from_run_group_reproduces_the_files_byte_for_byte(self):
        self._main()
        first = {p.name: p.read_bytes() for p in self.data.iterdir()}
        group = json.loads((self.data / "baseline_ladder_simulated_tiny.json").read_text())["baseline_run_group"]
        n_rows = len(db.fetch_runs(group, db_path=self.db))
        for p in self.data.iterdir():
            p.unlink()
        with mock.patch.object(rb, "get_adapter", side_effect=AssertionError("provider call")), \
                mock.patch("router.api.get_adapter", side_effect=AssertionError("provider call")), \
                mock.patch("router.scoring.score", side_effect=AssertionError("scored again")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rb.main(["--tasks", str(self.tasks), "--router-run-group", "G", "--from-run-group", group])
        self.assertEqual({p.name: p.read_bytes() for p in self.data.iterdir()}, first)
        self.assertEqual(len(db.fetch_runs(group, db_path=self.db)), n_rows)

    def test_from_run_group_with_real_rows_writes_published_names(self):
        self._log("S", "single:gpt-4o-mini", "gpt-4o-mini")
        self._log("S", "single:claude-haiku-5-5", "claude-haiku-5-5", quality=0.5)
        with contextlib.redirect_stdout(io.StringIO()):
            rb.main(["--tasks", str(self.tasks), "--router-run-group", "G", "--from-run-group", "S"])
        self.assertEqual(sorted(p.name for p in self.data.iterdir()),
                         ["baseline_ladder_tiny.json", "baseline_ladder_tiny.md", "baseline_ladder_tiny_per_task.csv"])
        ladder = json.loads((self.data / "baseline_ladder_tiny.json").read_text())
        self.assertEqual(ladder["status"], "LIVE")
        self.assertEqual([a["name"] for a in ladder["arms"][:2]], ["single:claude-haiku-5-5", "single:gpt-4o-mini"])

    def test_from_run_group_with_a_simulated_row_is_simulated(self):
        self._log("S", "single:gpt-4o-mini", "gpt-4o-mini", task_ids={"c1", "r1"})
        self._log("S", "single:gpt-4o-mini", "gpt-4o-mini", simulated=True, task_ids={"g1"})
        with contextlib.redirect_stdout(io.StringIO()):
            rb.main(["--tasks", str(self.tasks), "--router-run-group", "G", "--from-run-group", "S"])
        self.assertTrue((self.data / "baseline_ladder_simulated_tiny.md").exists())
        self.assertFalse((self.data / "baseline_ladder_tiny.md").exists())

    def test_router_group_hardening(self):
        tasks = rb.load_tasks(str(self.tasks))
        self._log("D", "router", "gpt-4o-mini")
        self._log("D", "frontier_only", "claude-opus-4-8")
        self._log("D", "router", "gpt-4o-mini", task_ids={"c1"})
        with self.assertRaisesRegex(SystemExit, "duplicate router rows for task c1"):
            rb._load_group("D", tasks)
        self._log("M", "router", "gpt-4o-mini")
        self._log("M", "frontier_only", "claude-opus-4-8", task_ids={"c1", "r1"})
        self._log("M", "frontier_only", "claude-sonnet-5-5", task_ids={"g1"})
        with self.assertRaisesRegex(SystemExit, "frontier_only rows come from 2 models"):
            rb._load_group("M", tasks)
        rows = db.fetch_runs("G", db_path=self.db)
        rows[0]["quality_score"] = None
        with mock.patch.object(db, "fetch_runs", return_value=rows), \
                self.assertRaisesRegex(SystemExit, "NULL quality score"):
            rb._load_group("G", tasks)

    def test_frontier_model_cannot_be_a_single_arm(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            rb.main(["--tasks", str(self.tasks), "--router-run-group", "G", "--models", "claude-opus-4-8"])


if __name__ == "__main__":
    unittest.main()
