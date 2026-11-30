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
from router.benchmark.baselines import single_model_effort  # noqa: E402
from router.config import get_model  # noqa: E402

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
OPUS_PRICE = get_model(OPUS).cost_for_tokens(1000, 100)


def make_tasks():
    return [{"id": f"t{i}", "task_type": TYPES[i % 4], "difficulty": "medium", "prompt": f"p{i}",
             "reference": "x", "scoring": "exact_match"} for i in range(N)]


def make_rows(vals, simulated=0):
    """vals(i) -> {choice: (cost, q)} incl. OPUS. Returns (router-group rows, singles-group rows)."""
    g, s = [], []
    for i in range(N):
        v = vals(i)
        # every column the score checks, with the values a strict default-policy run logs
        base = {"task_id": f"t{i}", "task_type": TYPES[i % 4], "simulated": simulated, "routing_cost_usd": 0.0,
                "success": 1, "quality_source": None, "effort": None, "roster": t41.DEFAULT_ROSTER,
                "input_tokens": 1000, "output_tokens": 100, "shadow": None, "jev_confidence": None,
                "jev_escalated": None}
        g.append({**base, "strategy": "router", "model": "mid", "cost_usd": v[DEFAULT][0] - 0.0001,
                  "routing_cost_usd": 0.0001, "quality_score": v[DEFAULT][1]})
        g.append({**base, "strategy": "frontier_only", "model": OPUS, "cost_usd": OPUS_PRICE, "quality_score": v[OPUS][1]})
        for m in t41.ROSTER:
            s.append({**base, "strategy": f"single:{m}", "model": m, "cost_usd": v[m][0], "quality_score": v[m][1],
                      "effort": single_model_effort(m)})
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
                                                              "singles_group": "S", "model_sha256": "h",
                                                              "tasks_sha256": "t"}))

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


class TestRunLogChecks(unittest.TestCase):
    """Rows a strict, default-policy run would not log are refused."""

    def _refused(self, change, pattern):
        g, s = make_rows(vals_a)
        change(g, s)
        with self.assertRaisesRegex(ValueError, pattern):
            t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s)

    @staticmethod
    def _row(rows, strategy, task="t1"):
        return next(r for r in rows if r["strategy"] == strategy and r["task_id"] == task)

    def test_clean_rows_pass(self):
        g, s = make_rows(vals_a)
        self._row(g, "router")["quality_source"] = "judge"  # NULL and 'judge' both mean the offline judge
        self.assertEqual(t41.build_score(make_tasks(), make_picks(lambda i: DS), g, s)["status"], "LIVE")

    def test_haiku_or_sonnet_with_thinking_refused(self):
        self._refused(lambda g, s: self._row(s, f"single:{HAIKU}").update(effort="high"), "effort")
        self._refused(lambda g, s: self._row(s, f"single:{SONNET}").update(effort=None), "effort")
        self._refused(lambda g, s: self._row(s, f"single:{DS}").update(effort="off"), "effort")

    def test_failed_answer_or_other_score_source_refused(self):
        self._refused(lambda g, s: self._row(s, f"single:{MINI}").update(success=0), "success")
        self._refused(lambda g, s: self._row(g, "router").update(quality_source="user"), "scored by")
        self._refused(lambda g, s: self._row(g, "frontier_only").update(quality_source="pending"), "scored by")

    def test_frontier_must_be_opus_48_without_retry(self):
        self._refused(lambda g, s: self._row(g, "frontier_only").update(model="claude-opus-5-5"), "not claude-opus-4-8")
        self._refused(lambda g, s: self._row(g, "frontier_only").update(effort="medium"), "effort")
        self._refused(lambda g, s: self._row(g, "frontier_only").update(cost_usd=OPUS_PRICE * 2), "retry-truncated")

    def test_router_must_be_default_roster_and_policy(self):
        self._refused(lambda g, s: self._row(g, "router").update(roster="claude_tiers"), "roster")
        self._refused(lambda g, s: self._row(s, f"single:{DS}").update(roster="claude_tiers"), "roster")
        self._refused(lambda g, s: self._row(g, "router").update(jev_confidence=0.95), "Jev")
        self._refused(lambda g, s: self._row(g, "router").update(shadow="{}"), "shadow")

    def test_missing_column_refused(self):
        self._refused(lambda g, s: self._row(g, "router").pop("effort"), "lacks columns")

    def test_truncated_answers_counted_per_arm(self):
        g, s = make_rows(vals_a)
        for i in (0, 1, 2):
            self._row(s, f"single:{HAIKU}", f"t{i}")["output_tokens"] = 1024
        self._row(g, "router", "t5")["output_tokens"] = 2000
        res = t41.build_score(make_tasks(), make_picks(lambda i: HAIKU if i < 2 else DS), g, s)
        self.assertEqual(res["arms"][HAIKU]["truncated"], 3)
        self.assertEqual(res["arms"]["primary"]["truncated"], 2)
        self.assertEqual(res["arms"][DEFAULT]["truncated"], 1)
        self.assertEqual(res["arms"][DS]["truncated"], 0)


class TestIntegrity(unittest.TestCase):
    def test_hashes_must_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "tasks.json").write_text("tasks")
            (tmp / "model.json").write_text("model")
            good = {"tasks_sha256": t41.sha256_file(tmp / "tasks.json"),
                    "model_sha256": t41.sha256_file(tmp / "model.json")}
            self.assertEqual(t41.check_integrity(good, tmp / "tasks.json", tmp / "model.json"),
                             (good["tasks_sha256"], good["model_sha256"]))
            with self.assertRaisesRegex(ValueError, "another task file"):
                t41.check_integrity({**good, "tasks_sha256": "x"}, tmp / "tasks.json", tmp / "model.json")
            with self.assertRaisesRegex(ValueError, "another model file"):
                t41.check_integrity({**good, "model_sha256": "x"}, tmp / "tasks.json", tmp / "model.json")
            with self.assertRaises(ValueError):
                t41.check_integrity({"picks": []}, tmp / "tasks.json", tmp / "model.json")


class TestTrainingGuards(unittest.TestCase):
    def test_training_file_named_like_the_test_file_refused(self):
        data = {"x": {"task_file": "tasks_public_fresh7", "task_type": "classification", "pool_a": True,
                      "wide": True, "choices": {}}}
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, "test file"):
            t41.training_features(data, Path(tmp))

    def test_lookup_leaves_the_tasks_own_file_out(self):
        labelled = json.loads((ROOT / "src/router/lookup_tasks.json").read_text())
        task = {"id": "q", "prompt": labelled[0]["prompt"]}
        feats, rows = t41.file_features([task])
        self.assertEqual(rows, len(labelled) - 1)
        self.assertLess(feats["q"]["lk_top1"], 0.999)
        with_itself = t41.task_features(task, t41.public_lookup())
        self.assertGreater(with_itself["lk_top1"], 0.999)

    def test_training_features_use_the_file_minus_itself(self):
        public = json.loads((ROOT / "data/public/benchmark/tasks_public_fresh2.json").read_text())["tasks"]
        tid = public[0]["id"]
        data = {tid: {"task_file": "tasks_public_fresh2", "task_type": public[0]["task_type"], "pool_a": True,
                      "wide": True, "choices": {}}}
        feats = t41.training_features(data)
        self.assertLess(feats[tid]["lk_top1"], 0.999)  # its own (identical) prompt was left out of the lookup


class TestScoreCommandLine(unittest.TestCase):
    def _setup(self, tmp, simulated=0, picks_tasks_sha=None):
        tmp = Path(tmp)
        tasks_path = tmp / "tasks_public_synth.json"
        tasks_path.write_text(json.dumps({"version": 2, "tasks": make_tasks()}))
        (tmp / "model.json").write_text("{}")
        picks = {"tasks_sha256": picks_tasks_sha or t41.sha256_file(tasks_path),
                 "model_sha256": t41.sha256_file(tmp / "model.json"), **make_picks(lambda i: DS)}
        (tmp / "picks.json").write_text(json.dumps(picks))
        db = tmp / "runs.db"
        cols = ("run_group", "task_type", *t41.ROW_COLUMNS)
        conn = sqlite3.connect(db)
        conn.execute(f"CREATE TABLE runs ({', '.join(cols)})")
        g, s = make_rows(vals_a, simulated)
        other, _ = make_rows(vals_b)  # another run group over the same tasks: must be ignored
        for grp, rows in (("G", g), ("S", s), ("X", other)):
            for r in rows:
                conn.execute(f"INSERT INTO runs VALUES ({', '.join('?' * len(cols))})",
                             (grp, *(r[c] for c in cols[1:])))
        conn.commit()
        conn.close()
        return tmp, ["score", "--tasks", str(tasks_path), "--picks", str(tmp / "picks.json"),
                     "--model", str(tmp / "model.json"),
                     "--router-run-group", "G", "--singles-run-group", "S", "--db", str(db)]

    def test_fetch_keeps_only_the_run_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp, _ = self._setup(tmp)
            rows = t41._fetch(str(tmp / "runs.db"), "G")
            self.assertEqual(len(rows), 2 * N)
            self.assertEqual({r["run_group"] for r in rows}, {"G"})
            self.assertEqual(t41._fetch(str(tmp / "runs.db"), "nope"), [])

    def test_writes_into_the_given_folder_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp, args = self._setup(tmp)
            out = tmp / "out"
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                t41.main(args, data_dir=out)
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["learned_router_test_public_synth.json", "learned_router_test_public_synth.md"])
            text = buf.getvalue()
            self.assertIn("Pass rule", text)
            self.assertNotIn("SIMULATED", text)
            self.assertIn(t41.sha256_file(tmp / "tasks_public_synth.json"), text)
            self.assertIn(t41.sha256_file(tmp / "model.json"), text)
            res = json.loads((out / "learned_router_test_public_synth.json").read_text())
            self.assertAlmostEqual(res["arms"][DEFAULT]["cost"], N * 0.01)  # group X (vals_b) not mixed in

    def test_picks_from_another_task_file_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp, args = self._setup(tmp, picks_tasks_sha="0" * 64)
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "another task file"):
                t41.main(args, data_dir=tmp / "out")
            self.assertFalse((tmp / "out").exists())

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
