"""Offline tests for experiments/t40_haiku_default.py. Never writes into data/."""
import contextlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["AWR_FORCE_MOCK"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "experiments"), str(ROOT)]

import t40_haiku_default as t40  # noqa: E402

HAIKU = t40.HAIKU
TYPES = ["classification"] * 4 + ["reasoning"] * 3 + ["extraction"] * 3


def row(strategy, i, ty, cost, q, routing=0.0, model="m", text="a", simulated=0):
    return {"strategy": strategy, "task_id": f"t{i}", "task_type": ty, "cost_usd": cost,
            "routing_cost_usd": routing, "quality_score": q, "model": model, "response_text": text,
            "simulated": simulated}


def group(option, haiku_q=1.0, simulated=0):
    """Router rows plus Opus rows. In the option group the classification tasks are answered by Haiku."""
    rows = []
    for i, ty in enumerate(TYPES):
        rows.append(row("frontier_only", i, ty, 0.10, 1.0, model="opus", simulated=simulated))
        if option and ty == "classification":
            rows.append(row("router", i, ty, 0.001, haiku_q, model=HAIKU, text="h", simulated=simulated))
        else:
            rows.append(row("router", i, ty, 0.02, 1.0, routing=0.005 if ty == "classification" else 0.0,
                            model="mid", simulated=simulated))
    return rows


class TestCompare(unittest.TestCase):
    def test_known_numbers(self):
        res = t40.build(group(False), group(True, haiku_q=0.5))
        self.assertEqual(res["n"], 10)
        self.assertAlmostEqual(res["default"]["cost"], 4 * 0.025 + 6 * 0.02)
        self.assertAlmostEqual(res["option"]["cost"], 4 * 0.001 + 6 * 0.02)
        self.assertAlmostEqual(res["default"]["baseline_cost"], 1.0)
        self.assertAlmostEqual(res["default"]["cheaper_pct"], (1.0 - 0.22) / 1.0 * 100)
        self.assertAlmostEqual(res["default"]["kept_pct"], 100.0)
        self.assertAlmostEqual(res["option"]["kept_pct"], 80.0)
        self.assertTrue(res["default"]["bar_passed"])
        self.assertFalse(res["option"]["bar_passed"])
        self.assertAlmostEqual(res["diff_all"]["diff"], -0.2)
        self.assertAlmostEqual(res["diff_classification"]["diff"], -0.5)
        self.assertEqual((res["diff_all"]["better"], res["diff_all"]["same"], res["diff_all"]["worse"]), (0, 6, 4))
        self.assertAlmostEqual(res["cost_ratio"], res["option_cost"] / res["default_cost"])
        self.assertEqual(res["status"], "LIVE")

    def test_route_changes(self):
        res = t40.build(group(False), group(True))
        r = res["routes"]
        self.assertEqual((r["changed"], r["changed_classification"], r["changed_other"]), (4, 4, 0))
        self.assertEqual((r["classification_answered_by_haiku"], r["classification_not_answered_by_haiku"]), (4, 0))
        self.assertEqual(res["diff_all"]["diff"], 0.0)
        same = t40.build(group(False), group(False))
        self.assertEqual(same["routes"]["changed"], 0)
        self.assertEqual(same["cost_ratio"], 1.0)

    def test_lookup_miss_is_counted(self):
        opt = group(True)
        for r in opt:  # task t0 is labelled classification but the lookup sent it down the default route
            if r["task_id"] == "t0" and r["strategy"] == "router":
                r.update(model="mid", response_text="a", cost_usd=0.02)
        r = t40.build(group(False), opt)["routes"]
        self.assertEqual((r["classification_answered_by_haiku"], r["classification_not_answered_by_haiku"]), (3, 1))
        self.assertEqual(r["changed"], 3)

    def test_mismatched_tasks_raise(self):
        opt = [r for r in group(True) if r["task_id"] != "t9"]
        with self.assertRaises(ValueError):
            t40.build(group(False), opt)
        with self.assertRaises(ValueError):
            t40.build(group(False), group(True) + [row("router", 0, "classification", 0, 1)])

    def test_null_score_raises(self):
        opt = group(True)
        opt[0]["quality_score"] = None
        with self.assertRaises(ValueError):
            t40.build(group(False), opt)

    def test_simulated_rows_refused_unless_allowed(self):
        with self.assertRaises(ValueError):
            t40.build(group(False), group(True, simulated=1))
        res = t40.build(group(False), group(True, simulated=1), allow_simulated=True)
        self.assertEqual(res["status"], "SIMULATED")
        live = t40.output_paths(True, ("a", "b"), Path("/x"))
        sim = t40.output_paths(False, ("a", "b"), Path("/x"))
        self.assertNotIn("simulated", live["md"].name)
        self.assertIn("simulated", sim["md"].name)

    def test_ranges_are_deterministic(self):
        a = t40.build(group(False), group(True, haiku_q=0.5))
        b = t40.build(group(False), group(True, haiku_q=0.5))
        self.assertEqual(a["diff_all"], b["diff_all"])
        self.assertLessEqual(a["diff_all"]["diff_lo"], a["diff_all"]["diff"])
        self.assertGreaterEqual(a["diff_all"]["diff_hi"], a["diff_all"]["diff"])


class TestCommandLine(unittest.TestCase):
    def _db(self, tmp):
        path = Path(tmp) / "runs.db"
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE runs (run_group TEXT, strategy TEXT, task_id TEXT, task_type TEXT, "
                     "cost_usd REAL, routing_cost_usd REAL, quality_score REAL, model TEXT, "
                     "response_text TEXT, simulated INTEGER)")
        for g, rows in (("A", group(False)), ("B", group(True))):
            for r in rows:
                conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (g, r["strategy"], r["task_id"], r["task_type"], r["cost_usd"],
                              r["routing_cost_usd"], r["quality_score"], r["model"], r["response_text"], r["simulated"]))
        conn.commit()
        conn.close()
        return path

    def test_cli_writes_into_the_given_folder_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = self._db(tmp)
            out = Path(tmp) / "out"
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                t40.main(["--default-group", "A", "--option-group", "B", "--db", str(db)], data_dir=out)
            self.assertEqual(sorted(p.suffix for p in out.iterdir()), [".json", ".md"])
            self.assertIn("Option minus default", buf.getvalue())
            self.assertNotIn("SIMULATED", buf.getvalue())

    def test_cli_needs_both_groups(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            t40.main(["--default-group", "A"])

    def test_lookup_confusion_offline(self):
        tasks = [{"id": "x1", "task_type": "classification", "difficulty": "easy", "prompt":
                  "Classify this bank customer message into exactly one of these categories: card_arrival, "
                  "lost_or_stolen_card\n\nMessage: where is my card"},
                 {"id": "x2", "task_type": "reasoning", "difficulty": "hard", "prompt": "What is 17 times 23?"}]
        res = t40.lookup_confusion(tasks)
        self.assertEqual(res["n"], 2)
        self.assertEqual(sum(res["table"].values()), 2)


if __name__ == "__main__":
    unittest.main()
