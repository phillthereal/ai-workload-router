"""Offline tests for experiments/t41_learned_router.py. Synthetic data only; never writes into data/."""
import contextlib
import csv
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["AWR_FORCE_MOCK"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "experiments"), str(ROOT)]

import t41_learned_router as t41  # noqa: E402

DS, HAIKU, MINI, SONNET, DEFAULT, OPUS = t41.DS, t41.HAIKU, t41.MINI, t41.SONNET, t41.DEFAULT, t41.OPUS
TYPES = t41.TYPES


def feat(ty, i):
    """Synthetic free features (no lookup needed)."""
    return {"lk_type": ty, "lk_diff": "hard" if i % 3 == 0 else "medium", "lk_top1": 0.2 + (i % 7) / 10,
            "lk_mean7": 0.1 + (i % 5) / 10, "lk_type_share": 0.5 + (i % 4) / 8, "log_chars": 4 + (i % 9) / 3,
            "n_options": i % 2, "n_digits": i % 6}


def synthetic_matrix(n_per_type=12):
    """Every choice graded on every task. Haiku is right on classification, Sonnet everywhere."""
    data, feats = {}, {}
    i = 0
    for ty in TYPES:
        for _ in range(n_per_type):
            tid = f"s{i:03d}"
            ch = {DS: (0.002, float(i % 2)), HAIKU: (0.001, 1.0 if ty == "classification" else float(i % 3 == 0)),
                  MINI: (0.0005, float(i % 4 == 0)), SONNET: (0.02, 1.0), DEFAULT: (0.01, 1.0 if i % 5 else 0.0),
                  OPUS: (0.05, 1.0)}
            data[tid] = {"task_file": "tasks_synth", "task_type": ty, "pool_a": True, "wide": True, "choices": ch}
            feats[tid] = feat(ty, i)
            i += 1
    return data, feats


class TestDecisionRule(unittest.TestCase):
    def test_cheapest_within_delta(self):
        est = {"a": 0.90, "b": 0.885, "c": 0.85}
        costs = {"a": 3.0, "b": 2.0, "c": 1.0}
        self.assertEqual(t41.decide(est, costs, 0.0), "a")
        self.assertEqual(t41.decide(est, costs, 0.02), "b")
        self.assertEqual(t41.decide(est, costs, 0.05), "c")

    def test_boundary_is_inclusive(self):
        self.assertEqual(t41.decide({"a": 0.9, "b": 0.88}, {"a": 2.0, "b": 1.0}, 0.02), "b")

    def test_ties(self):
        # equal estimates: the cheaper one; equal cost too: the first by name
        self.assertEqual(t41.decide({"a": 0.9, "b": 0.9}, {"a": 2.0, "b": 1.0}, 0.0), "b")
        self.assertEqual(t41.decide({"b": 0.9, "a": 0.9}, {"a": 1.0, "b": 1.0}, 0.0), "a")


class TestTraining(unittest.TestCase):
    def test_primary_is_deterministic(self):
        data, feats = synthetic_matrix()
        ids = sorted(data)
        a = t41.fit_primary(ids, data, feats)
        b = t41.fit_primary(ids, data, feats)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(len(a["weights"][HAIKU]), len(t41.vector_names()))
        self.assertEqual(a["delta"], 0.02)
        # the logistic regression learns that Haiku is right on classification and not elsewhere
        cls = t41.primary_estimates(a, feats["s000"])
        rea = t41.primary_estimates(a, feats[ids[-1]])
        self.assertGreater(cls[HAIKU], rea[HAIKU])
        self.assertEqual(t41.pick_primary(a, feats["s000"]), HAIKU)

    def test_primary_refuses_incomplete_training_task(self):
        data, feats = synthetic_matrix()
        del data["s000"]["choices"][SONNET]
        with self.assertRaises(ValueError):
            t41.fit_primary(sorted(data), data, feats)

    def test_cli_train_twice_gives_identical_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            data, _ = synthetic_matrix(6)
            # real public prompts (a committed repo file), so the free lookup sees every type
            public = json.loads((ROOT / "data/public/benchmark/tasks_public_fresh2.json").read_text())["tasks"]
            by_type = {ty: [t["prompt"] for t in public if t["task_type"] == ty] for ty in TYPES}
            tasks = [{"id": tid, "task_type": e["task_type"], "difficulty": "medium", "reference": "x",
                      "scoring": "exact_match", "prompt": by_type[e["task_type"]][i]}
                     for i, (tid, e) in enumerate(sorted(data.items()))]
            (tmp / "tasks_synth.json").write_text(json.dumps({"version": 2, "tasks": tasks}))
            with (tmp / "train.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["task_file", "task_id", "task_type", "choice", "quality", "cost_usd", "pool_a", "wide", "source"])
                for tid, e in sorted(data.items()):
                    for c, (co, q) in e["choices"].items():
                        w.writerow(["tasks_synth", tid, e["task_type"], c, q, co, 1, 1, "synthetic"])
            args = ["train", "--training", str(tmp / "train.csv"), "--model", str(tmp / "m.json"),
                    "--bench-dir", str(tmp)]
            with contextlib.redirect_stdout(io.StringIO()):
                t41.main(args)
                first = (tmp / "m.json").read_bytes()
                t41.main(args)
            self.assertEqual(first, (tmp / "m.json").read_bytes())
            model = json.loads(first)
            self.assertEqual(model["training_data"]["sha256"], t41.sha256_file(tmp / "train.csv"))
            self.assertEqual(model["secondary"]["delta"], 0.0)
            self.assertNotIn(SONNET, model["secondary"]["choices"])


def table_data(n_common):
    """One type. A is cheapest but B beats it on n_common shared tasks; A also has extra solo tasks."""
    data, feats = {}, {}
    for i in range(n_common):
        data[f"c{i}"] = {"task_type": "classification", "choices": {"A": (0.001, 0.0), "B": (0.01, 1.0)}}
    for i in range(40):
        data[f"a{i}"] = {"task_type": "classification", "choices": {"A": (0.001, 1.0)}}
    for t in data:
        feats[t] = {"lk_type": "classification"}
    return data, feats


class TestTable(unittest.TestCase):
    def _fit(self, data, feats, delta=0.0):
        # fit_table walks every type, so give the other types one trivial task each
        for ty in TYPES[1:]:
            data[f"z-{ty}"] = {"task_type": ty, "choices": {"A": (0.001, 1.0)}}
            feats[f"z-{ty}"] = {"lk_type": ty}
        return t41.fit_table(sorted(data), data, feats, choices=["A", "B"], delta=delta)

    def test_pairs_under_30_common_tasks_are_ignored(self):
        data, feats = table_data(29)
        self.assertEqual(self._fit(data, feats)["table"]["classification"], "A")

    def test_30_common_tasks_count(self):
        data, feats = table_data(30)
        self.assertEqual(self._fit(data, feats)["table"]["classification"], "B")

    def test_delta_lets_the_cheaper_one_through(self):
        data, feats = table_data(30)
        for i in range(30):  # B now wins by only 1/30 on the common tasks
            data[f"c{i}"]["choices"]["A"] = (0.001, 1.0 if i else 0.0)
            data[f"c{i}"]["choices"]["B"] = (0.01, 1.0)
        self.assertEqual(self._fit(data, feats, 0.0)["table"]["classification"], "B")
        self.assertEqual(self._fit(data, feats, 0.04)["table"]["classification"], "A")

    def test_cost_is_type_mean(self):
        data, feats = table_data(30)
        tab = self._fit(data, feats)
        self.assertAlmostEqual(tab["type_mean_cost"]["classification"]["A"], 0.001)
        self.assertEqual(tab["tasks_per_choice"]["classification"], {"A": 70, "B": 30})


class TestOracle(unittest.TestCase):
    def test_cheapest_at_or_above_opus(self):
        vals = {DS: (0.002, 1.0), HAIKU: (0.001, 1.0), MINI: (0.0005, 0.5), SONNET: (0.02, 1.0), DEFAULT: (0.01, 1.0)}
        self.assertEqual(t41.oracle_choice(vals, 1.0), HAIKU)
        self.assertEqual(t41.oracle_choice(vals, 0.5), MINI)

    def test_otherwise_best_scoring_cheapest(self):
        vals = {DS: (0.002, 0.6), HAIKU: (0.001, 0.2), MINI: (0.0005, 0.1), SONNET: (0.02, 0.6), DEFAULT: (0.01, 0.4)}
        self.assertEqual(t41.oracle_choice(vals, 1.0), DS)


# --- score ------------------------------------------------------------------------------------

N = 40


def make_tasks():
    return [{"id": f"t{i}", "task_type": TYPES[i % 4], "difficulty": "medium", "prompt": f"p{i}",
             "reference": "x", "scoring": "exact_match"} for i in range(N)]


def make_rows(vals, simulated=0):
    """vals(i) -> {choice: (cost, q)} incl. OPUS. Returns (router-group rows, singles-group rows)."""
    g, s = [], []
    for i in range(N):
        v = vals(i)
        base = {"task_id": f"t{i}", "task_type": TYPES[i % 4], "simulated": simulated, "routing_cost_usd": 0.0}
        g.append({**base, "strategy": "router", "model": "mid", "cost_usd": v[DEFAULT][0] - 0.0001,
                  "routing_cost_usd": 0.0001, "quality_score": v[DEFAULT][1]})
        g.append({**base, "strategy": "frontier_only", "model": OPUS, "cost_usd": v[OPUS][0], "quality_score": v[OPUS][1]})
        for m in t41.ROSTER:
            s.append({**base, "strategy": f"single:{m}", "model": m, "cost_usd": v[m][0], "quality_score": v[m][1]})
    return g, s


def make_picks(primary, secondary=None):
    return {"picks": [{"id": f"t{i}", "lk_type": TYPES[i % 4], "primary": primary(i),
                       "secondary": (secondary or primary)(i)} for i in range(N)]}


def vals_a(i):
    """Haiku right on half the tasks; DeepSeek always right at twice Haiku's cost; the default rule dear."""
    return {DS: (0.002, 1.0), HAIKU: (0.001, float(i % 2)), MINI: (0.0005, 0.0), SONNET: (0.02, 1.0),
            DEFAULT: (0.01, 1.0), OPUS: (0.05, 1.0)}


def vals_b(i):
    """Haiku right on even tasks, mini on odd ones; the default rule almost free."""
    return {DS: (0.002, 0.0), HAIKU: (0.001, float(i % 2 == 0)), MINI: (0.0005, float(i % 2)),
            SONNET: (0.02, 0.0), DEFAULT: (0.00002, 1.0), OPUS: (0.05, 1.0)}


class TestScore(unittest.TestCase):
    def test_rules_1_and_2_pass(self):
        g, s = make_rows(vals_a)
        res = t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s)
        v = res["verdict_primary"]
        self.assertEqual(res["status"], "LIVE")
        self.assertAlmostEqual(res["arms"]["primary"]["cost"], N * 0.002)
        self.assertAlmostEqual(res["arms"][DEFAULT]["cost"], N * 0.01)  # includes routing cost
        self.assertAlmostEqual(v["rule1_vs_default"]["cost_share_of_default"], 0.2)
        self.assertTrue(v["rule1_vs_default"]["passed"])
        self.assertAlmostEqual(v["rule2_vs_haiku"]["diff"], 0.5)
        self.assertTrue(v["rule2_vs_haiku"]["passed"])
        self.assertTrue(v["works"])
        # best single at or below the selector's cost is DeepSeek itself: difference 0, not passed
        self.assertEqual(v["rule3_vs_best_single_at_or_below_cost"]["model"], DS)
        self.assertFalse(v["rule3_vs_best_single_at_or_below_cost"]["passed"])
        # oracle: Haiku where it is right, DeepSeek otherwise
        self.assertEqual(res["pick_counts"]["oracle"][HAIKU], N // 2)
        self.assertEqual(res["pick_counts"]["oracle"][DS], N // 2)
        self.assertAlmostEqual(v["rule4_oracle_minus_selector"]["diff"], 0.0)
        self.assertEqual(res["pick_counts"]["primary"][DS], N)

    def test_rules_1_and_2_fail(self):
        g, s = make_rows(vals_a)
        res = t41.build_score(make_tasks(), make_picks(lambda i: HAIKU), g, s)
        v = res["verdict_primary"]
        self.assertTrue(v["rule1_vs_default"]["cost_ok"])
        self.assertFalse(v["rule1_vs_default"]["quality_ok"])
        self.assertFalse(v["rule1_vs_default"]["passed"])
        self.assertEqual(v["rule2_vs_haiku"]["diff"], 0.0)
        self.assertFalse(v["rule2_vs_haiku"]["passed"])
        self.assertFalse(v["works"])

    def test_rule_3_passes_and_rule_1_fails_on_cost(self):
        g, s = make_rows(vals_b)
        pick = lambda i: MINI if i % 2 else HAIKU  # noqa: E731
        res = t41.build_score(make_tasks(), make_picks(pick), g, s)
        v = res["verdict_primary"]
        self.assertAlmostEqual(res["arms"]["primary"]["quality"], 1.0)
        self.assertFalse(v["rule1_vs_default"]["cost_ok"])
        self.assertFalse(v["rule1_vs_default"]["passed"])
        r3 = v["rule3_vs_best_single_at_or_below_cost"]
        self.assertEqual(r3["model"], MINI)  # Haiku costs more than the selector
        self.assertTrue(r3["passed"])
        self.assertTrue(v["rule2_vs_haiku"]["passed"])

    def test_no_single_model_at_or_below_cost(self):
        g, s = make_rows(vals_b)
        res = t41.build_score(make_tasks(), make_picks(lambda i: DEFAULT), g, s)
        self.assertIsNone(res["verdict_primary"]["rule3_vs_best_single_at_or_below_cost"]["model"])
        self.assertIsNone(res["verdict_primary"]["rule3_vs_best_single_at_or_below_cost"]["passed"])

    def test_secondary_is_scored_beside_it(self):
        g, s = make_rows(vals_a)
        res = t41.build_score(make_tasks(), make_picks(lambda i: DS, lambda i: HAIKU), g, s)
        self.assertAlmostEqual(res["arms"]["secondary"]["quality"], 0.5)
        self.assertTrue(res["verdict_primary"]["works"])
        self.assertFalse(res["secondary_rules_for_reference"]["works"])
        self.assertAlmostEqual(res["comparisons"]["secondary"][f"vs {DS}"]["diff"], -0.5)

    def test_missing_row_for_a_picked_choice_refused(self):
        g, s = make_rows(vals_a)
        s = [r for r in s if not (r["task_id"] == "t3" and r["strategy"] == f"single:{DS}")]
        with self.assertRaisesRegex(ValueError, "selector picked"):
            t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s)

    def test_picks_ids_must_match_task_file(self):
        g, s = make_rows(vals_a)
        picks = make_picks(lambda i: DS)
        picks["picks"] = picks["picks"][:-1]
        with self.assertRaisesRegex(ValueError, "do not match"):
            t41.build_score(make_tasks(), picks, g, s)
        picks = make_picks(lambda i: DS)
        picks["picks"][0]["id"] = "other"
        with self.assertRaises(ValueError):
            t41.build_score(make_tasks(), picks, g, s)

    def test_simulated_refused_unless_allowed(self):
        g, s = make_rows(vals_a, simulated=1)
        with self.assertRaisesRegex(ValueError, "simulated"):
            t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s)
        res = t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s, allow_simulated=True)
        self.assertEqual(res["status"], "SIMULATED")
        self.assertIn("_simulated_", t41.output_paths(False, "x", Path("/x"))["md"].name)
        self.assertNotIn("simulated", t41.output_paths(True, "x", Path("/x"))["md"].name)
        self.assertIn("SIMULATED", t41.format_markdown(res, {"tasks": "x", "router_group": "G",
                                                              "singles_group": "S", "model_sha256": "h"}))

    def test_wrong_answering_model_refused(self):
        g, s = make_rows(vals_a)
        s[0]["model"] = "someone-else"
        with self.assertRaises(ValueError):
            t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s)

    def test_ranges_deterministic(self):
        g, s = make_rows(vals_a)
        a = t41.build_score(make_tasks(), make_picks(lambda i: HAIKU), g, s)
        b = t41.build_score(make_tasks(), make_picks(lambda i: HAIKU), g, s)
        self.assertEqual(a["comparisons"], b["comparisons"])


class TestScoreCommandLine(unittest.TestCase):
    def _setup(self, tmp, simulated=0):
        tmp = Path(tmp)
        (tmp / "tasks_public_synth.json").write_text(json.dumps({"version": 2, "tasks": make_tasks()}))
        (tmp / "picks.json").write_text(json.dumps({"model_sha256": "h", **make_picks(lambda i: DS)}))
        db = tmp / "runs.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE runs (run_group TEXT, strategy TEXT, task_id TEXT, task_type TEXT, model TEXT, "
                     "cost_usd REAL, routing_cost_usd REAL, quality_score REAL, simulated INTEGER)")
        g, s = make_rows(vals_a, simulated)
        for grp, rows in (("G", g), ("S", s)):
            for r in rows:
                conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                             (grp, r["strategy"], r["task_id"], r["task_type"], r["model"], r["cost_usd"],
                              r["routing_cost_usd"], r["quality_score"], r["simulated"]))
        conn.commit()
        conn.close()
        return tmp, ["score", "--tasks", str(tmp / "tasks_public_synth.json"), "--picks", str(tmp / "picks.json"),
                     "--router-run-group", "G", "--singles-run-group", "S", "--db", str(db)]

    def test_writes_into_the_given_folder_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp, args = self._setup(tmp)
            out = tmp / "out"
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                t41.main(args, data_dir=out)
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["learned_router_test_public_synth.json", "learned_router_test_public_synth.md"])
            self.assertIn("Pass rule", buf.getvalue())
            self.assertNotIn("SIMULATED", buf.getvalue())

    def test_simulated_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp, args = self._setup(tmp, simulated=1)
            out = tmp / "out"
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                t41.main(args, data_dir=out)
            self.assertFalse(out.exists())
            with contextlib.redirect_stdout(io.StringIO()):
                t41.main(args + ["--allow-simulated"], data_dir=out)
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["learned_router_test_simulated_public_synth.json",
                              "learned_router_test_simulated_public_synth.md"])


if __name__ == "__main__":
    unittest.main()
