"""Offline tests for experiments/t25_haiku_classification.py. Never writes into data/."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["AWR_FORCE_MOCK"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "experiments"), str(ROOT)]

import t25_haiku_classification as t25  # noqa: E402
from router import db  # noqa: E402
from router.adapters import cache  # noqa: E402

TYPES = ["classification"] * 4 + ["reasoning"] * 2 + ["extraction"] * 3 + ["short_generation"] * 3


def tasks_for(n_types=TYPES):
    out = []
    for i, ty in enumerate(n_types):
        scoring = "rubric_judge" if ty == "short_generation" else "final_answer"
        out.append({"id": f"t{i}", "task_type": ty, "difficulty": "easy", "scoring": scoring,
                    "prompt": f"Question {i}? End with a line: Answer: <x>", "reference": "x"})
    return out


def row(task_id, ty, cost, q, routing=0.0, tokens=50, simulated=False):
    return {"task_id": task_id, "task_type": ty, "cost_usd": cost, "routing_cost_usd": routing,
            "quality_score": q, "output_tokens": tokens, "simulated": simulated, "strategy": "x"}


def hand_rows(tasks, haiku_q=0.5, haiku_cost=0.001):
    router = {t["id"]: row(t["id"], t["task_type"], 0.01, 1.0, routing=0.002) for t in tasks}
    haiku = {t["id"]: row(t["id"], t["task_type"], haiku_cost, haiku_q)
             for t in tasks if t["task_type"] in t25.MIX_TYPES}
    return router, haiku


class TestAssemble(unittest.TestCase):
    def test_other_types_tie_and_known_difference(self):
        tasks = tasks_for()
        router, haiku = hand_rows(tasks, haiku_q=0.5)
        per = t25.assemble(tasks, router, haiku)
        self.assertEqual(len(per), 12)
        for p in per:
            if not p["mix_arm"]:
                self.assertEqual(p["mix_quality"], p["router_quality"])
                self.assertEqual(p["mix_cost"], p["router_cost"])
        res = t25.evaluate(per)
        # 6 tasks differ by -0.5, 6 tie: mean difference -0.25
        self.assertAlmostEqual(res["overall"]["diff"], -0.25)
        self.assertAlmostEqual(res["by_type"]["classification"]["diff"], -0.5)
        self.assertEqual(res["by_type"]["extraction"]["diff"], 0.0)
        self.assertAlmostEqual(res["overall"]["router_cost"], 12 * 0.012)
        self.assertAlmostEqual(res["overall"]["mix_cost"], 6 * 0.001 + 6 * 0.012)

    def test_156_identical_rows_contribute_zero(self):
        tasks = tasks_for(["extraction"] * 100 + ["short_generation"] * 56 + ["classification"] * 144)
        router, haiku = hand_rows(tasks, haiku_q=1.0)
        res = t25.evaluate(t25.assemble(tasks, router, haiku))
        self.assertEqual(res["overall"]["diff"], 0.0)
        self.assertEqual(res["by_type"]["extraction"]["diff_lo"], 0.0)

    def test_missing_duplicate_and_extra_raise(self):
        tasks = tasks_for()
        router, haiku = hand_rows(tasks)
        short = dict(haiku)
        short.popitem()
        with self.assertRaises(ValueError):
            t25.assemble(tasks, router, short)
        extra = dict(haiku)
        extra["t8"] = row("t8", "extraction", 0.0, 1.0)
        with self.assertRaises(ValueError):
            t25.assemble(tasks, router, extra)
        r2 = dict(router)
        r2.popitem()
        with self.assertRaises(ValueError):
            t25.assemble(tasks, r2, haiku)
        with self.assertRaises(ValueError):
            t25.assemble(tasks + [tasks[0]], router, haiku)
        with self.assertRaises(ValueError):
            t25.index_rows([{**row("a", "x", 0, 1), "strategy": "s"}, {**row("a", "x", 0, 1), "strategy": "s"}], "s")


class TestPassRule(unittest.TestCase):
    def test_three_cases(self):
        ok = t25.pass_rule(1.0, 0.4, -0.01)
        self.assertEqual(ok["verdict"], "holds up")
        low = t25.pass_rule(1.0, 0.4, -0.05)
        self.assertEqual(low["verdict"], "does not hold up")
        self.assertTrue(low["cost_ok"])
        self.assertFalse(low["margin_ok"])
        dear = t25.pass_rule(1.0, 0.6, 0.0)
        self.assertEqual(dear["verdict"], "does not hold up")
        self.assertFalse(dear["cost_ok"])
        self.assertTrue(dear["margin_ok"])
        self.assertEqual(t25.pass_rule(1.0, 0.5, 0.0)["verdict"], "holds up")  # exactly half is allowed


class TestRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.data = tmp / "data"
        self.data.mkdir()
        self.tasks = tmp / "tasks_tiny.json"
        self.tasks.write_text(json.dumps({"version": 2, "tasks": tasks_for()}))
        self.db = tmp / "runs.db"
        db.init_db(self.db)
        self.patches = [mock.patch.object(db, "DB_PATH", self.db), mock.patch.object(t25, "DATA_DIR", self.data),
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
            t25.main(["--tasks", str(self.tasks), *extra])
        return out.getvalue()

    def test_refuses_uncapped_run(self):
        with mock.patch.dict(os.environ, {"AWR_FORCE_MOCK": ""}), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                self._main()
        self.assertIn("refusing an uncapped paid run", err.getvalue())
        self.assertEqual(list(self.data.iterdir()), [])

    def test_estimate_makes_no_adapter_call(self):
        with mock.patch.object(t25, "get_adapter", side_effect=AssertionError("provider reached")), \
                mock.patch("router.adapters.get_adapter", side_effect=AssertionError("provider reached")):
            with mock.patch.dict(os.environ, {"AWR_FORCE_MOCK": ""}):
                out = self._main("--estimate")
        self.assertIn("No provider call was made", out)
        self.assertIn("TOTAL realistic: $", out)
        self.assertIn("0 cached, 6 uncached", out)
        self.assertEqual(list(self.data.iterdir()), [])

    def test_mock_run_writes_only_simulated_names(self):
        out = self._main()
        self.assertEqual(sorted(p.name for p in self.data.iterdir()),
                         ["haiku_classification_test_simulated_tiny.json",
                          "haiku_classification_test_simulated_tiny.md"])
        md = (self.data / "haiku_classification_test_simulated_tiny.md").read_text()
        self.assertTrue(md.startswith("> **SIMULATED**"))
        self.assertIn("SIMULATED", out)
        rows = db.fetch_runs(json.loads((self.data / "haiku_classification_test_simulated_tiny.json")
                                        .read_text())["run_group"])
        self.assertEqual(sum(r["strategy"] == "router" for r in rows), 12)
        self.assertEqual(sum(r["strategy"] == "single:claude-haiku-5-5" for r in rows), 6)

    def test_simulated_filename_guard(self):
        paths = t25.output_paths("x/tasks_tiny.json", live=False, data_dir=self.data)
        self.assertIn("_simulated_", paths["md"].name)
        self.assertNotIn("_simulated", t25.output_paths("x/tasks_tiny.json", live=True)["md"].name)
        tasks = tasks_for()
        router, haiku = hand_rows(tasks)
        res = t25.build_report(tasks, router, haiku, "G", strict_scored=False)
        self.assertEqual(res["status"], "SIMULATED")
        self.assertEqual(t25.write_outputs(res, "tasks_tiny.json", self.data)["md"].name,
                         "haiku_classification_test_simulated_tiny.md")
        router["t0"]["simulated"] = True
        self.assertEqual(t25.build_report(tasks, router, haiku, "G", strict_scored=True)["status"], "SIMULATED")
        router["t0"]["simulated"] = False
        self.assertEqual(t25.build_report(tasks, router, haiku, "G", strict_scored=True)["status"], "LIVE")



class MixTypesOption(unittest.TestCase):
    """--mix-types (T26): a non-default choice changes which rows the mix takes and the file name."""

    def tearDown(self) -> None:
        t25.MIX_TYPES = t25.DEFAULT_MIX_TYPES
        t25.COST_RATIO_MAX = 0.5

    def test_cost_bar_moves_the_cost_part_of_the_rule(self) -> None:
        self.assertFalse(t25.pass_rule(1.0, 0.55, 0.0)["cost_ok"])
        t25.COST_RATIO_MAX = 0.6
        self.assertTrue(t25.pass_rule(1.0, 0.55, 0.0)["cost_ok"])
        self.assertFalse(t25.pass_rule(1.0, 0.61, 0.0)["cost_ok"])

    def test_classification_only_takes_router_rows_for_reasoning(self) -> None:
        t25.MIX_TYPES = ("classification",)
        tasks = [{"id": "c", "task_type": "classification"}, {"id": "r", "task_type": "reasoning"}]
        row = {"cost_usd": 1.0, "routing_cost_usd": 0.0, "quality_score": 1.0, "output_tokens": 5}
        cheap = dict(row, cost_usd=0.1, quality_score=0.0)
        per = t25.assemble(tasks, {"c": row, "r": row}, {"c": cheap})
        self.assertEqual([(p["mix_cost"], p["mix_quality"]) for p in per], [(0.1, 0.0), (1.0, 1.0)])
        with self.assertRaises(ValueError):  # a Haiku row for a type outside the mix is refused
            t25.assemble(tasks, {"c": row, "r": row}, {"c": cheap, "r": cheap})

    def test_file_name_names_the_choice(self) -> None:
        self.assertEqual(t25.output_paths("x/tasks_tiny.json", True)["md"].name,
                         "haiku_classification_test_tiny.md")
        t25.MIX_TYPES = ("classification",)
        self.assertEqual(t25.output_paths("x/tasks_tiny.json", True)["md"].name,
                         "haiku_classification_test_classification_only_tiny.md")


if __name__ == "__main__":
    unittest.main()
