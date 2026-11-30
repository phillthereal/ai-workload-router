#!/usr/bin/env python3
"""T41: the learned router test of docs/LEARNED_ROUTER_TEST.md. No model call in any subcommand.

    python experiments/t41_learned_router.py train
    python experiments/t41_learned_router.py cv
    python experiments/t41_learned_router.py picks --tasks data/public/benchmark/tasks_public_fresh7.json
    python experiments/t41_learned_router.py score --tasks data/public/benchmark/tasks_public_fresh7.json \\
        --router-run-group G --singles-run-group S

train  fits both selectors on data/learned_router_training.csv (graded answers already paid for) and
       writes data/learned_router_model.json. Deterministic: the same input gives the same bytes.
       PRIMARY: one logistic regression per choice on free features, trained on pool A, delta 0.02.
       SECONDARY: per predicted type, the cheapest choice no other choice beats on their common
       training tasks (delta 0.00, pairs with fewer than 30 common tasks ignored, Sonnet left out),
       trained on the wide pool.
cv     10 task-level folds stratified by type, 5 repeats, on pool A, for the primary at delta 0.02;
       prints the secondary table fitted on the wide pool.
picks  each selector's pick per task of a task file, from free features only (the lookup is
       public_lookup with the file's own prompts left out, as run_benchmark.py builds it), written to
       data/learned_router_picks_<tag>.json.
score  assembles each selector's result from the run log: per task, the row of the choice it picked
       (router rows of --router-run-group for the default rule, single:<model> rows of
       --singles-run-group for each model, frontier_only rows for Opus 4.8). Reports what the plan's
       "What will be reported" and "Pass rule" sections list and writes data/learned_router_test_<tag>.md
       and .json. Simulated rows are refused unless --allow-simulated, and then only `_simulated_`
       names are written. It also refuses rows a strict default-policy run would not log (CHECKED
       below) and a picks file made from another task file or model file.

The decision rule for both selectors: estimate each choice's quality for the task, then take the cheapest
choice (lowest training mean cost in the predicted type) whose estimate is within delta of the best.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from heapq import nlargest
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from router.benchmark.baselines import single_model_effort  # noqa: E402
from router.benchmark.stats import bootstrap  # noqa: E402
from router.config import DEFAULT_ROSTER, get_model  # noqa: E402
from router.lookup import Lookup, _bag, public_lookup  # noqa: E402

DATA_DIR = ROOT / "data"
BENCH_DIR = DATA_DIR / "public" / "benchmark"
TRAINING_CSV = DATA_DIR / "learned_router_training.csv"
MODEL_JSON = DATA_DIR / "learned_router_model.json"

DS, HAIKU, MINI, SONNET = "deepseek-chat", "claude-haiku-5-5", "gpt-4o-mini", "claude-sonnet-5-5"
DEFAULT, OPUS = "default_rule", "claude-opus-4-8"
ROSTER = [DS, HAIKU, MINI, SONNET]
CHOICES = ROSTER + [DEFAULT]               # what both selectors may pick (the plan's five choices)
PRIMARY_CHOICES = CHOICES
SECONDARY_CHOICES = [DS, HAIKU, MINI, DEFAULT]  # Sonnet left out (dearer than the default rule on every type)
TYPES = ["classification", "extraction", "reasoning", "short_generation"]
NAMES = {DS: "DeepSeek", HAIKU: "Claude Haiku 5.5", MINI: "GPT-4o mini", SONNET: "Claude Sonnet 5.5",
         DEFAULT: "default rule", OPUS: "Claude Opus 4.8"}

PRIMARY_DELTA = 0.02
SECONDARY_DELTA = 0.00
MIN_COMMON = 30
L2, ITERS, LR = 1.0, 200, 1.0              # the analysis script's fitting settings (zero start, full batch)
CV_FOLDS, CV_REPEATS, CV_SEED0 = 10, 5, 1000
ALPHA = 0.01
TOL = 1e-12
OUTPUT_CAP = 1024  # run_baselines.OUTPUT_CAP: an answer that used all of it was most likely cut off
ROW_COLUMNS = ("strategy", "task_id", "model", "cost_usd", "routing_cost_usd", "quality_score", "simulated",
               "success", "quality_source", "effort", "roster", "input_tokens", "output_tokens",
               "shadow", "jev_confidence", "jev_escalated")

# Pass rule (docs/LEARNED_ROUTER_TEST.md, fixed before the run)
RULE1_MAX_COST_SHARE = 0.60
RULE1_MIN_LO = -0.03

FEATS = ["log_chars", "lk_top1", "lk_mean7", "lk_type_share", "n_digits", "opts"]
FEATURE_DEFINITIONS = {
    "lk_type": "the free lookup's predicted task type (k=7 TF-IDF neighbours vote); one-hot, classification is the base",
    "hard": "1 if the lookup's predicted difficulty is 'hard'",
    "log_chars": "ln(number of characters in the prompt)",
    "lk_top1": "similarity of the nearest lookup neighbour",
    "lk_mean7": "mean similarity of the 7 nearest lookup neighbours",
    "lk_type_share": "share of the 7 neighbours whose type is the most common one",
    "n_digits": "ln(1 + number of digits 0-9 in the prompt)",
    "opts": "1 if the prompt has at least one lettered option line (^[A-J]. )",
    "type x length": "each type's one-hot times standardised log_chars",
    "scaling": "every continuous feature is standardised with the training mean and population sd (sd 0 -> 1)",
}


# --- training data ------------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_training(path: Path) -> dict[str, dict]:
    """{task_id: {task_file, task_type, pool_a, wide, choices: {choice: (cost, quality)}}}."""
    out: dict[str, dict] = {}
    with Path(path).open(newline="") as f:
        for r in csv.DictReader(f):
            t = out.setdefault(r["task_id"], {"task_file": r["task_file"], "task_type": r["task_type"],
                                              "pool_a": r["pool_a"] == "1", "wide": r["wide"] == "1",
                                              "choices": {}})
            if r["choice"] in t["choices"]:
                raise ValueError(f"duplicate training row: {r['task_id']} {r['choice']}")
            t["choices"][r["choice"]] = (float(r["cost_usd"]), float(r["quality"]))
    return out


def pool_a(data: dict[str, dict]) -> list[str]:
    return sorted(t for t, e in data.items() if e["pool_a"])


def wide_pool(data: dict[str, dict]) -> list[str]:
    return sorted(t for t, e in data.items() if e["wide"])


# --- free features -------------------------------------------------------------------------------

def task_features(task: dict, lk: Lookup) -> dict[str, Any]:
    """Everything a selector may see before any model call (recomputes the lookup's neighbour similarities)."""
    c = lk.classify(task)
    scores: dict[int, float] = defaultdict(float)
    for word, w in lk._vector(_bag(task["prompt"])).items():
        for i, other in lk.index.get(word, ()):
            scores[i] += w * other
    near = nlargest(lk.k, scores, key=scores.__getitem__)
    sims = [scores[i] for i in near]
    labels = [lk.labels[i] for i in near]
    p = task["prompt"]
    return {
        "lk_type": c.task_type, "lk_diff": c.difficulty,
        "lk_top1": sims[0] if sims else 0.0,
        "lk_mean7": sum(sims) / len(sims) if sims else 0.0,
        "lk_type_share": Counter(x[0] for x in labels).most_common(1)[0][1] / len(labels) if labels else 0,
        "log_chars": math.log(len(p)),
        "n_options": len(re.findall(r"(?m)^[A-J]\. ", p)),
        "n_digits": len(re.findall(r"\d", p)),
    }


def file_features(tasks: list[dict]) -> tuple[dict[str, dict], int]:
    """Features of every task of one file, the lookup built as run_benchmark.py builds it (the file's own
    prompts left out). Returns (features by id, lookup rows used)."""
    lk = public_lookup(t["prompt"] for t in tasks)
    return {t["id"]: task_features(t, lk) for t in tasks}, len(lk.labels)


def _read_task_file(path: Path) -> list[dict]:
    raw = json.loads(Path(path).read_text())
    return raw["tasks"] if isinstance(raw, dict) else raw


def training_features(data: dict[str, dict], bench_dir: Path = BENCH_DIR) -> dict[str, dict]:
    by_file: dict[str, set] = defaultdict(set)
    for t, e in data.items():
        by_file[e["task_file"]].add(t)
    out: dict[str, dict] = {}
    for name in sorted(by_file):
        if "fresh7" in name:
            raise ValueError("the test file must never be in the training data")
        tasks = _read_task_file(bench_dir / f"{name}.json")
        feats, _ = file_features(tasks)
        missing = by_file[name] - set(feats)
        if missing:
            raise ValueError(f"{len(missing)} training task ids are not in {name}.json")
        out.update({t: feats[t] for t in by_file[name]})
    return out


def raw_vector(f: dict) -> dict[str, float]:
    return {"log_chars": f["log_chars"], "lk_top1": f["lk_top1"], "lk_mean7": f["lk_mean7"],
            "lk_type_share": f["lk_type_share"], "n_digits": math.log1p(f["n_digits"]),
            "opts": 1.0 if f["n_options"] > 0 else 0.0}


def vector_names() -> list[str]:
    return (["intercept"] + [f"type={ty}" for ty in TYPES[1:]] + ["hard"] + [f"z:{k}" for k in FEATS]
            + [f"type={ty} x z:log_chars" for ty in TYPES])


def xvec(f: dict, scale: dict[str, list[float]]) -> list[float]:
    raw = raw_vector(f)
    z = [(raw[k] - scale[k][0]) / scale[k][1] for k in FEATS]
    oh = [1.0 if f["lk_type"] == ty else 0.0 for ty in TYPES]
    hard = [1.0 if f["lk_diff"] == "hard" else 0.0]
    return [1.0] + oh[1:] + hard + z + [o * z[0] for o in oh]


# --- estimators and the decision rule -------------------------------------------------------------

def _mean(xs: Iterable[float]) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def decide(est: dict[str, float], costs: dict[str, float], delta: float) -> str:
    """The cheapest choice whose estimate is within delta of the best; equal cost -> first by name."""
    best = max(est.values())
    return min((costs[c], c) for c in est if est[c] >= best - delta - TOL)[1]


def type_means(ids: list[str], data: dict, feats: dict, choices: list[str]) -> tuple[dict, dict]:
    """Per predicted type: mean quality and mean cost of each choice (overall mean if the type is absent)."""
    q: dict = defaultdict(lambda: defaultdict(list))
    cost: dict = defaultdict(lambda: defaultdict(list))
    for t in ids:
        ty = feats[t]["lk_type"]
        for c in choices:
            co, qq = data[t]["choices"][c]
            q[ty][c].append(qq)
            cost[ty][c].append(co)
    allq = {c: _mean(data[t]["choices"][c][1] for t in ids) for c in choices}
    allc = {c: _mean(data[t]["choices"][c][0] for t in ids) for c in choices}
    qm = {ty: {c: _mean(q[ty][c]) if q[ty][c] else allq[c] for c in choices} for ty in TYPES}
    cm = {ty: {c: _mean(cost[ty][c]) if cost[ty][c] else allc[c] for c in choices} for ty in TYPES}
    return qm, cm


def fit_logistic(X: list[list[float]], y: list[float], l2: float = L2, iters: int = ITERS,
                 lr: float = LR) -> list[float]:
    """Full-batch gradient descent from zero on a soft-label logistic loss; L2 not on the intercept."""
    w = [0.0] * len(X[0])
    n = len(X)
    for _ in range(iters):
        g = [0.0] * len(w)
        for x, yy in zip(X, y):
            p = 1 / (1 + math.exp(-sum(a * b for a, b in zip(w, x))))
            for j, xj in enumerate(x):
                g[j] += (p - yy) * xj
        w = [wj - lr * (gj / n + (l2 / n) * wj * (j > 0)) for j, (wj, gj) in enumerate(zip(w, g))]
    return w


def fit_primary(ids: list[str], data: dict, feats: dict, choices: list[str] = PRIMARY_CHOICES,
                delta: float = PRIMARY_DELTA) -> dict[str, Any]:
    if not ids:
        raise ValueError("no training tasks for the primary selector")
    for t in ids:
        missing = [c for c in choices if c not in data[t]["choices"]]
        if missing:
            raise ValueError(f"training task {t} lacks {missing}")
    qm, cm = type_means(ids, data, feats, choices)
    scale = {}
    for k in FEATS:
        xs = [raw_vector(feats[t])[k] for t in ids]
        mu = _mean(xs)
        sd = math.sqrt(_mean((x - mu) ** 2 for x in xs)) or 1.0
        scale[k] = [mu, sd]
    X = [xvec(feats[t], scale) for t in ids]
    weights = {c: fit_logistic(X, [data[t]["choices"][c][1] for t in ids]) for c in choices}
    return {"choices": list(choices), "delta": delta, "scale": scale, "weights": weights,
            "type_mean_cost": cm, "type_mean_quality": qm, "train_tasks": len(ids)}


def primary_estimates(model: dict, f: dict) -> dict[str, float]:
    x = xvec(f, model["scale"])
    return {c: 1 / (1 + math.exp(-sum(a * b for a, b in zip(model["weights"][c], x)))) for c in model["choices"]}


def pick_primary(model: dict, f: dict) -> str:
    return decide(primary_estimates(model, f), model["type_mean_cost"][f["lk_type"]], model["delta"])


def fit_table(ids: list[str], data: dict, feats: dict, choices: list[str] = SECONDARY_CHOICES,
              delta: float = SECONDARY_DELTA, min_common: int = MIN_COMMON) -> dict[str, Any]:
    """Per predicted type, the cheapest choice that no other choice beats by more than delta on their
    common tasks (pairs with fewer than min_common common tasks ignored); if none qualifies, the best mean."""
    table: dict[str, str] = {}
    type_cost: dict[str, dict[str, float]] = {}
    counts: dict[str, dict[str, int]] = {}
    for ty in TYPES:
        tids = [t for t in ids if feats[t]["lk_type"] == ty]
        have = {c: [t for t in tids if c in data[t]["choices"]] for c in choices}
        cost = {c: _mean(data[t]["choices"][c][0] for t in have[c]) for c in choices if have[c]}
        if not cost:
            raise ValueError(f"no training task of predicted type {ty}")
        ok = []
        for c in cost:
            worst = -1.0
            for c2 in cost:
                if c2 == c:
                    continue
                common = [t for t in have[c] if c2 in data[t]["choices"]]
                if len(common) >= min_common:
                    worst = max(worst, _mean(data[t]["choices"][c2][1] - data[t]["choices"][c][1] for t in common))
            if worst <= delta + TOL:
                ok.append((cost[c], c))
        if not ok:
            ok = [(-_mean(data[t]["choices"][c][1] for t in have[c]), c) for c in cost]
        table[ty] = min(ok)[1]
        type_cost[ty] = cost
        counts[ty] = {c: len(have[c]) for c in choices}
    return {"choices": list(choices), "delta": delta, "min_common": min_common, "table": table,
            "type_mean_cost": type_cost, "tasks_per_choice": counts, "train_tasks": len(ids)}


def pick_secondary(model: dict, f: dict) -> str:
    return model["table"][f["lk_type"]]


# --- train and cv ---------------------------------------------------------------------------------

def build_model(training_path: Path = TRAINING_CSV, bench_dir: Path = BENCH_DIR) -> dict[str, Any]:
    data = load_training(training_path)
    feats = training_features(data, bench_dir)
    a, w = pool_a(data), wide_pool(data)
    return {
        "experiment": "T41 learned router", "plan": "docs/LEARNED_ROUTER_TEST.md",
        "training_data": {"path": "data/learned_router_training.csv", "sha256": sha256_file(training_path),
                          "pool_a_tasks": len(a), "wide_tasks": len(w)},
        "lookup": {"k": 7, "training": "public_lookup(exclude_prompts=<the training task's own file>)",
                   "test": "public_lookup(exclude_prompts=<the test file's prompts>): all 1,200 rows for fresh7"},
        "decision_rule": "cheapest choice (type_mean_cost for the predicted type) whose estimate is >= best - delta",
        "features": {"vector": vector_names(), "definitions": FEATURE_DEFINITIONS},
        "primary": {"kind": "logistic regression per choice", "trained_on": "pool A",
                    "fit": {"l2": L2, "l2_on_intercept": False, "iterations": ITERS, "learning_rate": LR,
                            "start": "all weights 0", "label": "quality score in [0, 1]", "random_seed": None},
                    **fit_primary(a, data, feats)},
        "secondary": {"kind": "per-type table", "trained_on": "wide pool", **fit_table(w, data, feats)},
        "cv": {"folds": CV_FOLDS, "repeats": CV_REPEATS, "fold_seeds": [CV_SEED0 + r for r in range(CV_REPEATS)],
               "stratified_by": "task_type label of the training file"},
    }


def model_bytes(model: dict) -> bytes:
    return (json.dumps(model, indent=1, sort_keys=True) + "\n").encode()


def folds(ids: list[str], data: dict, k: int, seed: int) -> list[list[str]]:
    rng = random.Random(seed)
    by: dict[str, list[str]] = defaultdict(list)
    for t in ids:
        by[data[t]["task_type"]].append(t)
    out: list[list[str]] = [[] for _ in range(k)]
    for ty in sorted(by):
        xs = by[ty][:]
        rng.shuffle(xs)
        for i, t in enumerate(xs):
            out[i % k].append(t)
    return out


def cross_validate(ids: list[str], data: dict, feats: dict, delta: float = PRIMARY_DELTA,
                   k: int = CV_FOLDS, repeats: int = CV_REPEATS) -> dict[str, Any]:
    """Out-of-fold picks of the primary, one dict per repeat; cost per task and mean quality."""
    reps = []
    for r in range(repeats):
        picks: dict[str, str] = {}
        for test in folds(ids, data, k, CV_SEED0 + r):
            test_set = set(test)
            model = fit_primary([t for t in ids if t not in test_set], data, feats, delta=delta)
            picks.update({t: pick_primary(model, feats[t]) for t in test})
        reps.append(picks)
    per = [(_mean(data[t]["choices"][p[t]][0] for t in ids), _mean(data[t]["choices"][p[t]][1] for t in ids))
           for p in reps]
    q = _mean(x[1] for x in per)
    return {"repeats": per, "cost_per_task": _mean(x[0] for x in per), "quality": q,
            "quality_sd": math.sqrt(_mean((x[1] - q) ** 2 for x in per)),
            "picks": Counter(c for p in reps for c in p.values())}


# --- picks ----------------------------------------------------------------------------------------

def tasks_tag(path: str) -> str:
    stem = Path(path).stem
    return stem[len("tasks_"):] if stem.startswith("tasks_") else stem


def compute_picks(tasks: list[dict], model: dict) -> dict[str, Any]:
    feats, rows = file_features(tasks)
    picks = [{"id": t["id"], "lk_type": feats[t["id"]]["lk_type"],
              "primary": pick_primary(model["primary"], feats[t["id"]]),
              "secondary": pick_secondary(model["secondary"], feats[t["id"]])} for t in tasks]
    counts = {s: {c: sum(p[s] == c for p in picks) for c in CHOICES} for s in ("primary", "secondary")}
    return {"lookup_rows": rows, "counts": counts, "picks": picks}


def picks_path(tag: str, data_dir: Optional[Path] = None) -> Path:
    return (data_dir or DATA_DIR) / f"learned_router_picks_{tag}.json"


# --- score ----------------------------------------------------------------------------------------

def index_rows(rows: list[dict], strategy: str, allow_simulated: bool) -> dict[str, dict]:
    """The `strategy` rows as {task_id: row}; raises on a duplicate, a NULL score or (unless allowed) a simulated row."""
    out: dict[str, dict] = {}
    for r in rows:
        if r["strategy"] != strategy:
            continue
        if r["task_id"] in out:
            raise ValueError(f"duplicate {strategy} row for task {r['task_id']}")
        if r["quality_score"] is None:
            raise ValueError(f"NULL quality score ({strategy}, task {r['task_id']})")
        if r["simulated"] and not allow_simulated:
            raise ValueError(f"simulated {strategy} row for task {r['task_id']} (use --allow-simulated for a test)")
        out[r["task_id"]] = r
    return out


def oracle_choice(vals: dict[str, tuple[float, float]], opus_q: float) -> str:
    """Cheapest of the five choices scoring at least Opus's score, otherwise the best-scoring (cheapest among ties)."""
    ok = [(vals[c][0], c) for c in CHOICES if vals[c][1] >= opus_q]
    if ok:
        return min(ok)[1]
    best = max(vals[c][1] for c in CHOICES)
    return min((vals[c][0], c) for c in CHOICES if vals[c][1] == best)[1]


def _diff(a: list[float], b: list[float]) -> dict[str, float]:
    point, lo, hi = bootstrap([x - y for x, y in zip(a, b)], _mean, alpha=ALPHA)
    return {"diff": point, "lo": lo, "hi": hi}


def best_single_at_or_below(arms: dict[str, dict], cost: float) -> Optional[str]:
    """The roster model with the highest mean quality among those costing no more than `cost`."""
    ok = [m for m in ROSTER if arms[m]["cost"] <= cost + TOL]
    return max(ok, key=lambda m: (arms[m]["quality"], -arms[m]["cost"], m)) if ok else None


def verdict(sel: str, arms: dict[str, dict], q: dict[str, list[float]]) -> dict[str, Any]:
    """Rules 1-3 of the plan, computed mechanically for selector `sel`; rule 4 is reported, with no pass rule."""
    d_def = _diff(q[sel], q[DEFAULT])
    share = arms[sel]["cost"] / arms[DEFAULT]["cost"] if arms[DEFAULT]["cost"] > 0 else float("inf")
    r1 = {"cost_share_of_default": share, "cost_ok": share <= RULE1_MAX_COST_SHARE, **d_def,
          "quality_ok": d_def["lo"] > RULE1_MIN_LO}
    r1["passed"] = r1["cost_ok"] and r1["quality_ok"]
    r2 = {**_diff(q[sel], q[HAIKU])}
    r2["passed"] = r2["lo"] > 0
    best = best_single_at_or_below(arms, arms[sel]["cost"])
    r3: dict[str, Any] = {"model": best}
    if best is None:
        r3["passed"] = None
    else:
        r3.update(_diff(q[sel], q[best]))
        r3["passed"] = r3["lo"] > 0
    r4 = _diff(q["oracle"], q[sel])
    return {"rule1_vs_default": r1, "rule2_vs_haiku": r2, "rule3_vs_best_single_at_or_below_cost": r3,
            "rule4_oracle_minus_selector": r4, "works": r1["passed"] and r2["passed"]}


CHECKED = [
    "every row: run log columns present, success = 1, quality_source NULL or 'judge' (no user/verifier/pending score)",
    f"every row: roster = '{DEFAULT_ROSTER}' (the default roster)",
    "single:<model> rows: answered by that model, with the effort baselines.single_model_effort sends "
    "(Haiku 5.5 and Sonnet 5.5 thinking off, the others none)",
    f"frontier_only rows: model {OPUS}, no effort, and cost equal to the list price of the logged tokens "
    "(a --retry-truncated run logs a discarded cut-off answer's cost on top)",
    "router rows: strategy 'router', no Jev fields and no shadow field (so no Jev or shadow policy)",
]
NOT_CHECKABLE = [
    "judge fallbacks: the run log does not record them; a --max-spend run (run_benchmark.py and run_baselines.py) "
    "stops on one instead of logging it, as run_baselines.py --from-run-group also assumes",
    "--haiku-classification and --hard-vote on the router run: no run log column records them (strategy stays "
    "'router'); the router run group must be arm (a) of docs/HAIKU_DEFAULT_TEST.md, the default rule",
]


def check_rows(source: dict[str, dict[str, dict]]) -> None:
    """Refuse rows that a strict, default-policy run would not have logged (see CHECKED). Raises ValueError."""
    for c, rows in source.items():
        for t, r in rows.items():
            missing = [k for k in ROW_COLUMNS if k not in r]
            if missing:
                raise ValueError(f"the run log lacks columns {missing}")
            where = f"{r['strategy']} row for task {t}"
            if not r["success"]:
                raise ValueError(f"{where} has success = 0")
            if r["quality_source"] not in (None, "judge"):
                raise ValueError(f"{where} was scored by '{r['quality_source']}', not the offline judge")
            if r["roster"] != DEFAULT_ROSTER:
                raise ValueError(f"{where} used roster '{r['roster']}', not '{DEFAULT_ROSTER}'")
            if c in ROSTER:
                if r["model"] != c:
                    raise ValueError(f"{where} was answered by {r['model']}")
                if r["effort"] != single_model_effort(c):
                    raise ValueError(f"{where} has effort {r['effort']!r}; run_baselines sends "
                                     f"{single_model_effort(c)!r}")
            elif c == OPUS:
                if r["model"] != OPUS:
                    raise ValueError(f"{where} was answered by {r['model']}, not {OPUS}")
                if r["effort"] is not None:
                    raise ValueError(f"{where} has effort {r['effort']!r}; the Opus 4.8 baseline sends none")
                price = get_model(OPUS).cost_for_tokens(r["input_tokens"], r["output_tokens"])
                if abs(price - r["cost_usd"]) > 1e-9:
                    raise ValueError(f"{where} costs {r['cost_usd']} but its tokens cost {price} "
                                     "(a --retry-truncated run?)")
            elif c == DEFAULT:
                if r["shadow"] is not None or r["jev_confidence"] is not None or r["jev_escalated"] is not None:
                    raise ValueError(f"{where} carries Jev or shadow fields, so it is not the default rule")


def check_integrity(picks_doc: dict, tasks_path: Path, model_path: Path) -> tuple[str, str]:
    """The picks file must come from this task file and this model file. Returns (tasks, model) SHA-256."""
    tasks_sha, model_sha = sha256_file(tasks_path), sha256_file(model_path)
    if picks_doc.get("tasks_sha256") != tasks_sha:
        raise ValueError(f"the picks file was made from another task file ({picks_doc.get('tasks_sha256')} != {tasks_sha})")
    if picks_doc.get("model_sha256") != model_sha:
        raise ValueError(f"the picks file was made with another model file ({picks_doc.get('model_sha256')} != {model_sha})")
    return tasks_sha, model_sha


def build_score(tasks: list[dict], picks_doc: dict, router_rows: list[dict], singles_rows: list[dict],
                allow_simulated: bool = False) -> dict[str, Any]:
    """Every number of the plan's report, from the run log rows. Raises ValueError on any mismatch."""
    ids = [t["id"] for t in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError("the task file has duplicate ids")
    pk = {p["id"]: p for p in picks_doc["picks"]}
    if len(pk) != len(picks_doc["picks"]) or set(pk) != set(ids):
        raise ValueError(f"the picks file's {len(picks_doc['picks'])} task ids do not match the task file's {len(ids)}")
    router = index_rows(router_rows, "router", allow_simulated)
    opus = index_rows(router_rows, "frontier_only", allow_simulated)
    singles = {m: index_rows(singles_rows, f"single:{m}", allow_simulated) for m in ROSTER}
    source = {DEFAULT: router, OPUS: opus, **singles}
    picked = {(p["id"], p[s]) for p in pk.values() for s in ("primary", "secondary")}
    for t in ids:
        for c, rows in source.items():
            if t not in rows:
                why = " (a selector picked it)" if (t, c) in picked else ""
                raise ValueError(f"task {t} has no row for {c}{why}")
    check_rows({c: {t: rows[t] for t in ids} for c, rows in source.items()})
    per_task = []
    for t in ids:
        r = router[t]
        vals = {DEFAULT: (r["cost_usd"] + (r.get("routing_cost_usd") or 0.0), r["quality_score"])}
        vals.update({m: (singles[m][t]["cost_usd"], singles[m][t]["quality_score"]) for m in ROSTER})
        o = (opus[t]["cost_usd"], opus[t]["quality_score"])
        ora = oracle_choice(vals, o[1])
        per_task.append({"id": t, "task_type": next(x["task_type"] for x in tasks if x["id"] == t),
                         "primary": pk[t]["primary"], "secondary": pk[t]["secondary"], "oracle": ora,
                         "values": {**{c: list(v) for c, v in vals.items()}, OPUS: list(o)},
                         "output_tokens": {c: rows[t]["output_tokens"] for c, rows in source.items()}})
    arm_names = ["primary", "secondary", DEFAULT, *ROSTER, OPUS, "oracle"]
    cost: dict[str, list[float]] = {a: [] for a in arm_names}
    q: dict[str, list[float]] = {a: [] for a in arm_names}
    trunc: dict[str, int] = {a: 0 for a in arm_names}
    for x in per_task:
        for a in arm_names:
            c = x[a] if a in ("primary", "secondary", "oracle") else a
            cost[a].append(x["values"][c][0])
            q[a].append(x["values"][c][1])
            trunc[a] += x["output_tokens"][c] >= OUTPUT_CAP
    arms = {a: {"cost": sum(cost[a]), "quality": _mean(q[a]), "n": len(q[a]), "truncated": trunc[a]}
            for a in arm_names}
    comparisons = {}
    for sel in ("primary", "secondary"):
        comparisons[sel] = {f"vs {c}": _diff(q[sel], q[c]) for c in [DEFAULT, *ROSTER]}
        comparisons[sel]["oracle minus selector"] = _diff(q["oracle"], q[sel])
    used = [*router.values(), *opus.values(), *(r for rows in singles.values() for r in rows.values())]
    used = [r for r in used if r["task_id"] in pk]
    return {
        "status": "SIMULATED" if any(r["simulated"] for r in used) else "LIVE",
        "n": len(ids), "frontier_model": OPUS, "checked": CHECKED, "not_checkable": NOT_CHECKABLE,
        "arms": arms, "comparisons": comparisons,
        "verdict_primary": verdict("primary", arms, q),
        "secondary_rules_for_reference": verdict("secondary", arms, q),
        "pick_counts": {s: {c: sum(x[s] == c for x in per_task) for c in CHOICES} for s in ("primary", "secondary", "oracle")},
        "per_task": per_task,
    }


def _yes(b: Optional[bool]) -> str:
    return "n/a" if b is None else ("PASSED" if b else "not passed")


def format_markdown(res: dict[str, Any], meta: dict[str, str]) -> str:
    a, v = res["arms"], res["verdict_primary"]
    nm = {"primary": "Primary (logistic, delta 0.02)", "secondary": "Secondary (per-type table)",
          "oracle": "Oracle (hindsight ceiling)", **NAMES}
    lines = []
    if res["status"] != "LIVE":
        lines += ["> **SIMULATED**: a mock or simulated row is in these runs; the numbers say nothing "
                  "about the real models.", ""]
    lines += ["# Learned router test (T41)", "", f"Status: {res['status']}  ",
              "Plan: `docs/LEARNED_ROUTER_TEST.md`  ", f"Tasks: `{meta['tasks']}` ({res['n']} tasks)  ",
              f"Default rule and Opus 4.8: run group `{meta['router_group']}`  ",
              f"Single models: run group `{meta['singles_group']}`  ",
              f"Task file SHA-256: `{meta['tasks_sha256']}`  ",
              f"Model file SHA-256: `{meta['model_sha256']}` (both equal the picks file's)", "",
              "Costs are totals at list prices; the default rule's include routing cost. Ranges are 99%, paired "
              "bootstrap over tasks (`router.benchmark.stats.bootstrap`, alpha 0.01, default seed).", "",
              "## Every arm", "", "| Arm | Total cost | Mean quality | n | truncated |", "|---|---:|---:|---:|---:|"]
    for k, x in a.items():
        lines.append(f"| {nm[k]} | ${x['cost']:.4f} | {x['quality']:.3f} | {x['n']} | {x['truncated']} |")
    lines += ["", f"Truncated = answers that used the whole {OUTPUT_CAP:,}-token output cap (as run_baselines.py "
              "counts them), for each arm's own rows."]
    for sel in ("primary", "secondary"):
        lines += ["", f"## {nm[sel]}: difference in mean quality", "",
                  "| Comparison | Difference | 99% range |", "|---|---:|---|"]
        for k, d in res["comparisons"][sel].items():
            label = k if not k.startswith("vs ") else f"{sel} minus {NAMES[k[3:]]}"
            lines.append(f"| {label} | {d['diff']:+.4f} | [{d['lo']:+.4f}, {d['hi']:+.4f}] |")
    r1, r2, r3, r4 = (v["rule1_vs_default"], v["rule2_vs_haiku"], v["rule3_vs_best_single_at_or_below_cost"],
                      v["rule4_oracle_minus_selector"])
    r3_text = ("no roster model costs no more than the primary" if r3["model"] is None else
               f"{NAMES[r3['model']]}: {r3['diff']:+.4f} [{r3['lo']:+.4f}, {r3['hi']:+.4f}], low end above 0: {_yes(r3['passed'])}")
    lines += ["", "## Pass rule (primary selector only)", "",
              f"1. Against the default rule: cost {r1['cost_share_of_default']:.1%} of the default rule "
              f"(at most 60%: {'yes' if r1['cost_ok'] else 'no'}); difference {r1['diff']:+.4f} "
              f"[{r1['lo']:+.4f}, {r1['hi']:+.4f}] (low end above -0.03: {'yes' if r1['quality_ok'] else 'no'}). "
              f"**{'Holds up' if r1['passed'] else 'Does not hold up'}.**",
              f"2. Against Claude Haiku 5.5 alone: {r2['diff']:+.4f} [{r2['lo']:+.4f}, {r2['hi']:+.4f}]. "
              f"**{'Worth its extra cost' if r2['passed'] else 'Haiku alone is not beaten'}.**",
              f"3. Against the best single model at or below its cost: {r3_text}.",
              f"4. Oracle minus primary: {r4['diff']:+.4f} [{r4['lo']:+.4f}, {r4['hi']:+.4f}] (no pass rule).", "",
              f"**The learned router works (rules 1 and 2 both passed): {'YES' if v['works'] else 'NO'}.** "
              "Nothing becomes the default on this test.", ""]
    s = res["secondary_rules_for_reference"]
    lines += ["Secondary, same rules, for reference only (not the verdict): "
              f"rule 1 {_yes(s['rule1_vs_default']['passed'])}, rule 2 {_yes(s['rule2_vs_haiku']['passed'])}, "
              f"rule 3 {_yes(s['rule3_vs_best_single_at_or_below_cost']['passed'])}.", "",
              "## How often each choice was picked", "",
              "| Selector | " + " | ".join(NAMES[c] for c in CHOICES) + " |", "|---|" + "---:|" * len(CHOICES)]
    for sel, cnt in res["pick_counts"].items():
        lines.append(f"| {nm[sel]} | " + " | ".join(str(cnt[c]) for c in CHOICES) + " |")
    lines += ["", "## Run log checks", "", "Checked on every row used (the score refuses otherwise):", ""]
    lines += [f"- {c}" for c in res["checked"]]
    lines += ["", "Not checkable from the run log:", ""] + [f"- {c}" for c in res["not_checkable"]]
    lines.append("")
    return "\n".join(lines)


def output_paths(live: bool, tag: str, data_dir: Optional[Path] = None) -> dict[str, Path]:
    """Only a live score may write the unsimulated names."""
    stem = f"learned_router_test{'' if live else '_simulated'}_{tag}"
    base = data_dir or DATA_DIR
    return {"md": base / f"{stem}.md", "json": base / f"{stem}.json"}


# --- command line ---------------------------------------------------------------------------------

def _fetch(db_path: str, group: str) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM runs WHERE run_group = ?", (group,))]
    finally:
        conn.close()


def _load_model(path: Path, training: Optional[Path]) -> dict:
    model = json.loads(Path(path).read_text())
    if training is not None and Path(training).exists():
        if sha256_file(training) != model["training_data"]["sha256"]:
            raise SystemExit("STOPPED: the model file was not trained on the current training data file; run train")
    return model


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("train", "cv", "picks", "score"):
        s = sub.add_parser(name)
        s.add_argument("--training", default=str(TRAINING_CSV), help="Training data file.")
        s.add_argument("--model", default=str(MODEL_JSON), help="Model file (written by train).")
        s.add_argument("--bench-dir", default=str(BENCH_DIR), help="Folder of the training task files.")
        if name in ("picks", "score"):
            s.add_argument("--tasks", required=True, help="Task file, e.g. data/public/benchmark/tasks_public_fresh7.json.")
            s.add_argument("--picks", default=None, help="Picks file (default data/learned_router_picks_<tag>.json).")
        if name == "score":
            s.add_argument("--router-run-group", required=True, help="Run group with the router and frontier_only rows.")
            s.add_argument("--singles-run-group", required=True, help="Run group with the single:<model> rows.")
            s.add_argument("--db", default=str(DATA_DIR / "runs.db"), help="Run log, opened read-only.")
            s.add_argument("--allow-simulated", action="store_true", help="Test flag: accept simulated rows.")
            s.add_argument("--no-write", action="store_true", help="Print only; write no file.")
    return p


def main(argv: Optional[list[str]] = None, data_dir: Optional[Path] = None) -> None:
    args = _build_parser().parse_args(argv)
    training, model_path, bench = Path(args.training), Path(args.model), Path(args.bench_dir)
    if args.cmd == "train":
        model = build_model(training, bench)
        model_path.write_bytes(model_bytes(model))
        print(f"primary: {model['primary']['train_tasks']} pool-A tasks, delta {model['primary']['delta']}")
        print("secondary table: " + ", ".join(f"{ty} -> {NAMES[c]}" for ty, c in model["secondary"]["table"].items()))
        print(f"Written: {model_path} sha256 {sha256_file(model_path)}")
        return
    if args.cmd == "cv":
        data = load_training(training)
        feats = training_features(data, bench)
        ids = pool_a(data)
        res = cross_validate(ids, data, feats)
        print(f"pool A: {len(ids)} tasks; primary at delta {PRIMARY_DELTA}, {CV_FOLDS} folds x {CV_REPEATS} repeats")
        for i, (c, qq) in enumerate(res["repeats"]):
            print(f"  repeat {i + 1}: quality {qq:.4f}, ${c * 300:.4f} per 300 tasks")
        print(f"mean out-of-fold quality {res['quality']:.4f} (sd over repeats {res['quality_sd']:.4f}), "
              f"${res['cost_per_task'] * 300:.4f} per 300 tasks")
        tot = sum(res["picks"].values())
        print("picks: " + ", ".join(f"{NAMES[c]} {n / tot:.1%}" for c, n in res["picks"].most_common()))
        same = _mean(data[t]["choices"][DEFAULT][1] for t in ids), _mean(data[t]["choices"][DEFAULT][0] for t in ids)
        print(f"default rule on the same tasks: quality {same[0]:.4f}, ${same[1] * 300:.4f} per 300 tasks")
        tab = fit_table(wide_pool(data), data, feats)
        print(f"secondary table (wide pool, {tab['train_tasks']} tasks): "
              + ", ".join(f"{ty} -> {NAMES[c]}" for ty, c in tab["table"].items()))
        return
    from router.benchmark.tasks import load_tasks
    tasks = load_tasks(args.tasks)
    tag = tasks_tag(args.tasks)
    ppath = Path(args.picks) if args.picks else picks_path(tag, data_dir)
    if args.cmd == "picks":
        model = _load_model(model_path, training)
        doc = {"tasks": Path(args.tasks).name, "tasks_sha256": sha256_file(Path(args.tasks)),
               "model_sha256": sha256_file(model_path), **compute_picks(tasks, model)}
        ppath.parent.mkdir(parents=True, exist_ok=True)
        ppath.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
        print(f"{len(tasks)} tasks, lookup over {doc['lookup_rows']} labelled rows")
        for s, cnt in doc["counts"].items():
            print(f"  {s}: " + ", ".join(f"{NAMES[c]} {n}" for c, n in cnt.items()))
        print(f"Written: {ppath}")
        return
    picks_doc = json.loads(ppath.read_text())
    try:
        tasks_sha, model_sha = check_integrity(picks_doc, Path(args.tasks), model_path)
        res = build_score(tasks, picks_doc, _fetch(args.db, args.router_run_group),
                          _fetch(args.db, args.singles_run_group), args.allow_simulated)
    except ValueError as exc:
        raise SystemExit(f"STOPPED: {exc}") from None
    meta = {"tasks": Path(args.tasks).name, "router_group": args.router_run_group,
            "singles_group": args.singles_run_group, "model_sha256": model_sha, "tasks_sha256": tasks_sha}
    res["meta"] = {**meta, "picks_file": ppath.name}
    text = format_markdown(res, meta)
    print(text)
    if not args.no_write:
        paths = output_paths(res["status"] == "LIVE", tag, data_dir)
        paths["md"].parent.mkdir(parents=True, exist_ok=True)
        paths["md"].write_text(text)
        paths["json"].write_text(json.dumps(res, indent=1) + "\n")
        print(f"Written: {paths['md']}, {paths['json']}")


if __name__ == "__main__":
    main()
