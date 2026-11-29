#!/usr/bin/env python3
"""
Baseline ladder: does the router beat simply using one model for everything?

Runs each roster model alone over every task (same request shape, scorer and guard rails
as run_benchmark.py), then compares the router run group against: each model alone, the
frontier model alone, a uniform random router, the no-skill line (coin tosses between two
models at the router's cost) and two oracles. The result is written whichever way it lands.

Usage:
    python run_baselines.py --tasks data/public/benchmark/tasks_public_fresh2.json \\
        --router-run-group 20261125T100819-172ebd73 --estimate
    python run_baselines.py --tasks ... --router-run-group ... --max-spend 5

--estimate makes no provider call: it counts which answers are already in .cache/ and
prices the rest. A partially simulated run only ever writes `baseline_ladder_simulated_*`.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).parent / "src"))

from router import db  # noqa: E402
from router.adapters import SpendMeter, get_adapter  # noqa: E402
from router.adapters.cache import _cache_path, load_cached  # noqa: E402
from router.api import ProviderError, Router  # noqa: E402
from router.benchmark import baselines as bl  # noqa: E402
from router.benchmark import guards  # noqa: E402
from router.benchmark.guards import RunStopped, _spend_cap  # noqa: E402
from router.benchmark.tasks import load_tasks  # noqa: E402
from router.config import DEFAULT_ROSTER, ROSTERS, get_model  # noqa: E402
from router.scoring import _JUDGE_PROMPT_TEMPLATE, JudgeError, score  # noqa: E402
from router.secrets import force_mock  # noqa: E402
from run_benchmark import _tasks_tag  # noqa: E402

DATA_DIR = Path(__file__).parent / "data"
DEFAULT_MODELS = ["deepseek-chat", "claude-haiku-5-5", "gpt-4o-mini", "claude-sonnet-5-5"]
OUTPUT_CAP = 1024
"""The adapters' default max_tokens: an answer that used all of it was most likely cut off."""
JUDGE_MODEL = ROSTERS[DEFAULT_ROSTER].frontier
JUDGE_ASSUMED_TOKENS = (700, 4)
"""Judge call size used only when no cached judge call can be identified (input, output)."""


# --- inputs -------------------------------------------------------------------------------

def _index_group(run_group: str) -> dict[str, dict[str, dict]]:
    """All rows of `run_group` as {strategy: {task_id: row}}; refuses duplicates and NULL scores."""
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in db.fetch_runs(run_group):
        strategy, task_id = row["strategy"], row["task_id"]
        if task_id in out[strategy]:
            raise SystemExit(f"run group {run_group} has duplicate {strategy} rows for task {task_id}")
        if row["quality_score"] is None:
            raise SystemExit(f"run group {run_group} has a NULL quality score ({strategy}, task {task_id})")
        out[strategy][task_id] = row
    return out


def _check_cover(run_group: str, name: str, rows: dict[str, dict], tasks: list[dict]) -> None:
    ids = {t["id"] for t in tasks}
    if set(rows) != ids:
        raise SystemExit(f"run group {run_group} has {len(rows)} {name} rows that do not match the "
                         f"{len(ids)} tasks in the task file")


def _load_group(run_group: str, tasks: list[dict]) -> tuple[dict[str, dict], dict[str, dict]]:
    """The router and frontier_only rows of `run_group`, keyed by task id; every task must be there."""
    group = _index_group(run_group)
    router, frontier = group.get("router", {}), group.get("frontier_only", {})
    for name, rows in (("router", router), ("frontier_only", frontier)):
        _check_cover(run_group, name, rows, tasks)
    models = {r["model"] for r in frontier.values()}
    if len(models) != 1:
        raise SystemExit(f"run group {run_group}: frontier_only rows come from {len(models)} models "
                         f"({', '.join(sorted(models))}), expected one")
    return router, frontier


def _load_singles(run_group: str, tasks: list[dict]) -> dict[str, dict[str, dict]]:
    """The `single:<model>` rows of a baseline run group as {model: {task_id: row}}, cheapest first."""
    group = _index_group(run_group)
    singles = {s.split(":", 1)[1]: rows for s, rows in group.items() if s.startswith("single:")}
    if not singles:
        raise SystemExit(f"run group {run_group} has no single:<model> rows")
    for m, rows in singles.items():
        _check_cover(run_group, f"single:{m}", rows, tasks)
        if any(r["model"] != m for r in rows.values()):
            raise SystemExit(f"run group {run_group}: a single:{m} row was answered by another model")
    return {m: singles[m] for m in bl.run_order(list(singles))}


_SUFFIX_OK = re.compile(r"[A-Za-z0-9_-]*")


def _out_suffix(text: str) -> str:
    """argparse type for --out-suffix: letters, digits, '-' and '_' only (no path characters)."""
    if not _SUFFIX_OK.fullmatch(text):
        raise argparse.ArgumentTypeError("only letters, digits, '-' and '_' are allowed")
    return text


def _output_paths(tasks: str, all_real: bool, data_dir: Optional[Path] = None,
                  suffix: str = "") -> dict[str, Path]:
    """Report, JSON and per-task CSV paths. A simulated run can only write `_simulated_` names.

    `suffix` is appended to the file stem, so a side run never overwrites the published files.
    """
    base = data_dir or DATA_DIR
    tag = _tasks_tag(tasks)
    stem = "baseline_ladder" + ("" if all_real else "_simulated") + (f"_{tag}" if tag else "") + _out_suffix(suffix)
    return {"md": base / f"{stem}.md", "json": base / f"{stem}.json",
            "csv": base / f"{stem}_per_task.csv"}


# --- estimate (no provider call: only files in .cache/ and rows in data/runs.db are read) ---

def _judge_prompt(task: dict, candidate: str) -> str:
    return _JUDGE_PROMPT_TEMPLATE.format(task_prompt=task.get("prompt", ""),
                                         reference=task.get("reference", ""), candidate=candidate)


def estimate(tasks: list[dict], models: list[str], router_rows: dict[str, dict],
             frontier_rows: dict[str, dict]) -> list[str]:
    """Lines describing cached vs uncached answers and three cost estimates. Reads disk only."""
    judge = get_model(JUDGE_MODEL)
    rubric = [t for t in tasks if t.get("scoring") == "rubric_judge"]
    # Judge calls already in .cache/: rebuild the judge prompt from each logged rubric answer.
    seen: list[tuple[int, int]] = []
    for t in rubric:
        for rows in (router_rows, frontier_rows):
            hit = load_cached(JUDGE_MODEL, _judge_prompt(t, rows[t["id"]]["response_text"]))
            if hit is not None:
                seen.append((hit.input_tokens, hit.output_tokens))
    if seen:
        j_in = sum(i for i, _ in seen) / len(seen)
        j_out = sum(o for _, o in seen) / len(seen)
        judge_basis = (f"mean of {len(seen)} cached judge calls identified from the router run group: "
                       f"{j_in:.0f} input / {j_out:.1f} output tokens")
    else:
        j_in, j_out = JUDGE_ASSUMED_TOKENS
        judge_basis = f"ASSUMED {j_in} input / {j_out} output tokens (no cached judge call identified)"
    judge_call = judge.cost_for_tokens(int(round(j_in)), int(round(j_out)))

    lines = [f"Estimate for {len(tasks)} tasks x {len(models)} models. No provider call was made.",
             f"{'model':<20} {'effort':>6} {'cached':>6} {'uncached':>8} {'realistic $':>12} {'worst $':>10} "
             f"{'judge calls':>11}"]
    tot_real = tot_worst = 0.0
    tot_judge = 0
    judge_worst = 0.0
    for m in models:
        cfg = get_model(m)
        cached = 0
        real = worst = 0.0
        judges = 0
        for t in tasks:
            hit = load_cached(m, t["prompt"], bl.single_model_effort(m))
            needs_judge = t.get("scoring") == "rubric_judge"
            if hit is not None:
                cached += 1
                if needs_judge and _cache_path(JUDGE_MODEL, _judge_prompt(t, hit.text)).exists():
                    needs_judge = False
            else:
                f = frontier_rows[t["id"]]
                real += cfg.cost_for_tokens(f["input_tokens"], f["output_tokens"])
                worst += cfg.cost_for_tokens(math.ceil(len(t["prompt"]) / 3), OUTPUT_CAP)
            if needs_judge:
                judges += 1
                # Worst judge call: the prompt, the reference and a full 1,024-token answer in, 1,024 out.
                judge_in = math.ceil(len(_judge_prompt(t, "")) / 3) + OUTPUT_CAP
                judge_worst += judge.cost_for_tokens(judge_in, OUTPUT_CAP)
        lines.append(f"{m:<20} {_effort_label(bl.single_model_effort(m)):>6} {cached:>6} {len(tasks) - cached:>8} {real:>12.4f} {worst:>10.4f} {judges:>11}")
        tot_real += real
        tot_worst += worst
        tot_judge += judges
    lines += [
        "",
        "Run order is cheapest first. Effort is what the router's default rule sends each model.",
        "(i) realistic: list price x the tokens Opus logged for the same task in the router run group",
        "(ii) worst case: prompt chars/3 input tokens and 1,024 output tokens at list price",
        f"(iii) judge ({JUDGE_MODEL}, list price): {judge_basis}",
        f"TOTAL realistic answers:  ${tot_real:.4f}",
        f"TOTAL worst-case answers: ${tot_worst:.4f}",
        f"TOTAL judge: {tot_judge} calls, ${tot_judge * judge_call:.4f} at the per-call basis above "
        f"(worst case ${judge_worst:.4f})",
        f"TOTAL realistic incl. judge: ${tot_real + tot_judge * judge_call:.4f}; "
        f"worst case incl. judge: ${tot_worst + judge_worst:.4f}",
    ]
    return lines


# --- the ladder ----------------------------------------------------------------------------

def _effort_label(effort: Optional[str]) -> str:
    return "none" if effort is None else effort


def _efforts(rows: dict[str, dict]) -> str:
    """The effort(s) logged on these rows, e.g. 'off' or 'none'."""
    return "/".join(sorted({_effort_label(r.get("effort")) for r in rows.values()}))


def _arm(rows: dict[str, dict], net: bool = False) -> bl.Arm:
    return {t: (r["cost_usd"] + (r.get("routing_cost_usd") or 0.0) if net else r["cost_usd"],
                r["quality_score"]) for t, r in rows.items()}


def build_ladder(tasks: list[dict], singles_rows: dict[str, dict[str, dict]],
                 router_rows: dict[str, dict], frontier_rows: dict[str, dict],
                 router_group: str, baseline_group: str, strict_scored: bool = False) -> dict[str, Any]:
    """Every arm, the comparisons and the per-task rows, as one JSON-ready dict.

    LIVE only when `strict_scored` (the single-model rows came from a --max-spend run, where a
    judge fallback stops the run) and no row in either group is simulated.
    """
    frontier = next(iter(frontier_rows.values()))["model"]
    singles = {m: _arm(rows) for m, rows in singles_rows.items()}
    singles[frontier] = _arm(frontier_rows)
    router = _arm(router_rows, net=True)
    names = {m: get_model(m).display_name for m in singles}
    rand = bl.uniform_random_arm(singles)
    o_match = bl.oracle_match_frontier(singles, frontier)
    o_best = bl.oracle_best_answer(singles)
    vs = bl.versus_single(router, singles)
    no_skill = bl.router_vs_no_skill(router, singles)
    hull = bl.no_skill_hull({m: bl.totals(a) for m, a in singles.items()})
    thinking_arms: dict[str, str] = {}
    for m, rows in singles_rows.items():
        efforts = {r.get("effort") for r in rows.values()} - {None, bl.EFFORT_OFF}
        if efforts:
            thinking_arms[m] = "/".join(sorted(efforts))
    simulated = (not strict_scored
                 or any(r["simulated"] for rows in singles_rows.values() for r in rows.values())
                 or any(r["simulated"] for r in (*router_rows.values(), *frontier_rows.values())))

    def trunc(rows: dict[str, dict]) -> int:
        return sum(r["output_tokens"] >= OUTPUT_CAP for r in rows.values())

    opus_cost, opus_q = bl.totals(singles[frontier])
    per_arm: list[tuple[dict[str, Any], bl.Arm, dict[str, str]]] = []

    def add(name: str, kind: str, arm: bl.Arm, group: Optional[str], truncated: Optional[int],
            chosen: dict[str, str], effort: Optional[str] = None) -> None:
        cost, q = bl.totals(arm)
        per_arm.append(({"name": name, "kind": kind, "total_cost": cost, "mean_quality": q,
                         "cost_cut_vs_frontier_pct": (opus_cost - cost) / opus_cost * 100,
                         "quality_kept_vs_frontier_pct": q / opus_q * 100, "n": len(arm),
                         "run_group": group, "truncated": truncated, "effort": effort}, arm, chosen))

    ids = sorted(router)
    for m, rows in singles_rows.items():
        add(f"single:{m}", "single", singles[m], baseline_group, trunc(rows), {t: m for t in ids},
            _efforts(rows))
    add(f"frontier:{frontier}", "frontier", singles[frontier], router_group, trunc(frontier_rows),
        {t: frontier for t in ids}, _efforts(frontier_rows))
    add("router", "router", router, router_group, trunc(router_rows),
        {t: router_rows[t]["model"] for t in ids}, "per rule")
    add("random", "random", rand, None, None, {t: f"random({len(singles)})" for t in ids})
    add("oracle:match-frontier", "oracle", o_match["arm"], None, None, o_match["chosen"])
    add("oracle:best-answer", "oracle", o_best["arm"], None, None, o_best["chosen"])

    meta = {t["id"]: t for t in tasks}
    out_tokens: dict[str, dict[str, int]] = {f"single:{m}": {t: r["output_tokens"] for t, r in rows.items()}
                                             for m, rows in singles_rows.items()}
    out_tokens[f"frontier:{frontier}"] = {t: r["output_tokens"] for t, r in frontier_rows.items()}
    out_tokens["router"] = {t: r["output_tokens"] for t, r in router_rows.items()}
    per_task = [{"task_id": t, "task_type": meta[t]["task_type"], "difficulty": meta[t]["difficulty"],
                 "arm": a["name"], "model": chosen[t], "cost": arm[t][0], "quality": arm[t][1],
                 "output_tokens": out_tokens.get(a["name"], {}).get(t, "")}
                for a, arm, chosen in per_arm for t in ids]
    by_type: dict[str, dict[str, float]] = {}
    for a, arm, _ in per_arm:
        groups: dict[str, list[float]] = defaultdict(list)
        for t in ids:
            groups[meta[t]["task_type"]].append(arm[t][1])
        by_type[a["name"]] = {k: sum(v) / len(v) for k, v in sorted(groups.items())}

    return {
        "status": "PARTIALLY SIMULATED" if simulated else "LIVE",
        "router_run_group": router_group, "baseline_run_group": baseline_group,
        "frontier_model": frontier, "display_names": names, "effort_note": bl.effort_note(thinking_arms),
        "arms": [a for a, _, _ in per_arm],
        "no_skill_hull": [{"model": h.model, "cost": h.cost, "quality": h.quality} for h in hull],
        "router_vs_no_skill": no_skill, "versus_single": vs,
        "oracle_match_frontier": {k: v for k, v in o_match.items() if k not in ("arm", "chosen")},
        "oracle_best_answer": {k: v for k, v in o_best.items() if k not in ("arm", "chosen")},
        "quality_by_task_type": by_type,
        "what_this_shows": bl.what_this_shows(vs, no_skill, names),
        "per_task": per_task,
    }


def _usd(x: float) -> str:
    return f"{'-' if x < 0 else '+'}${abs(x):.4f}"


def _no_skill_line(ns: dict[str, Any], nm: Callable[[str], str]) -> str:
    """The report's no-skill sentence; with p = 1 it names the one model, never 'X and X otherwise'."""
    tail = (f"Router {ns['router_quality']:.3f}, difference {ns['diff']:+.3f} "
            f"(99% range {ns['lo']:+.3f} to {ns['hi']:+.3f}): {ns['quality_call']}.")
    if ns["a"] == ns["b"]:
        return (f"The router (${ns['router_cost']:.4f}) costs more than {nm(ns['a'])} "
                f"(${ns['a_cost']:.4f}), the best single model on quality, so the line there is "
                f"{nm(ns['a'])} alone: quality {ns['mix_quality']:.3f}. " + tail)
    return (f"At the router's cost (${ns['router_cost']:.4f}) the line is {nm(ns['a'])} with "
            f"probability {ns['p']:.3f} and {nm(ns['b'])} otherwise: expected quality "
            f"{ns['mix_quality']:.3f}. " + tail)


def format_markdown(ld: dict[str, Any], tasks_path: str) -> str:
    """The report. Every sentence of interpretation comes from baselines.what_this_shows."""
    names = ld["display_names"]

    def nm(m: str) -> str:
        return names.get(m, m)

    out = []
    if ld["status"] != "LIVE":
        out.append("> **PARTIALLY SIMULATED**: some answers came from the offline mock. "
                   "These numbers are not a result.\n")
    out += [f"# Baseline ladder: {Path(tasks_path).name}", "",
            f"Status: **{ld['status']}**  ",
            f"Router and frontier arms: run group `{ld['router_run_group']}`  ",
            f"Single-model arms: run group `{ld['baseline_run_group']}`", "",
            "## What this shows", "", ld["what_this_shows"], "",
            "## Every arm", "",
            "| arm | effort | cost | cost cut vs Opus | mean quality | quality kept | n | truncated |",
            "|---|---|---:|---:|---:|---:|---:|---:|"]
    for a in ld["arms"]:
        tr = "" if a["truncated"] is None else str(a["truncated"])
        out.append(f"| {a['name']} | {a['effort'] or ''} | ${a['total_cost']:.4f} | {a['cost_cut_vs_frontier_pct']:.1f}% | "
                   f"{a['mean_quality']:.3f} | {a['quality_kept_vs_frontier_pct']:.1f}% | {a['n']} | {tr} |")
    out += ["", f"Router cost is net: answers plus routing calls. Random is the exact expectation of "
            f"picking one of the {len(names)} models per task. Truncated = answers that used the whole "
            f"{OUTPUT_CAP:,}-token output cap. {ld['effort_note']}", "",
            "## Router versus each single model", "",
            "| model | its cost | router cost minus its cost | its quality | router quality minus its quality "
            "(99% range) | quality call | verdict |", "|---|---:|---:|---:|---|---|---|"]
    vs = ld["versus_single"]
    for m, r in vs["models"].items():
        out.append(f"| {nm(m)} | ${r['cost']:.4f} | {_usd(r['cost_diff'])} | {r['quality']:.3f} | "
                   f"{r['quality_diff']:+.3f} ({r['lo']:+.3f} to {r['hi']:+.3f}) | {r['quality_call']} | "
                   f"{r['verdict']} |")
    best = vs["best_at_router_price"]
    out += ["", "Quality call uses the 99% range: router-better or single-better only when the whole range "
            "is on one side of 0, otherwise not-separable. Verdicts compare point estimates only; ties count "
            "against the router. "
            f"Best single model at the router's price (${vs['router_cost']:.4f}): "
            f"{nm(best) if best else 'none'}.", "", "## No-skill line", "",
            "Upper convex hull of the single models (cost, mean quality). Any point on it is reached by "
            "tossing a coin between two models, with no routing skill.", "",
            "| model | cost | mean quality |", "|---|---:|---:|"]
    for h in ld["no_skill_hull"]:
        out.append(f"| {nm(h['model'])} | ${h['cost']:.4f} | {h['quality']:.3f} |")
    ns = ld["router_vs_no_skill"]
    out.append("")
    if ns is None:
        out.append("The router costs less than every single model, so no mix of models matches its cost.")
    else:
        out.append(_no_skill_line(ns, nm))
    out += ["", "## Oracles", "",
            "Hindsight bounds, not reachable policies: each picks per task after seeing every score.", ""]
    for key, label in (("oracle_match_frontier", "Cheapest model scoring at least Opus's score"),
                       ("oracle_best_answer", "Best score any model got, cheapest among ties")):
        o = ld[key]
        wins = ", ".join(f"{nm(m)} {n}" for m, n in o["wins"].items())
        out.append(f"- {label}: ${o['cost']:.4f}, mean quality {o['quality']:.3f}. Tasks won: {wins}.")
    types = sorted({k for v in ld["quality_by_task_type"].values() for k in v})
    out += ["", "## Mean quality by task type", "",
            "| arm | " + " | ".join(types) + " |", "|---|" + "---:|" * len(types)]
    for arm, row in ld["quality_by_task_type"].items():
        out.append(f"| {arm} | " + " | ".join(f"{row[t]:.3f}" for t in types) + " |")
    out += ["", "Per-task rows (to rebuild every number here): the `_per_task.csv` file next to this one.", ""]
    return "\n".join(out)


def write_outputs(ld: dict[str, Any], tasks_path: str, data_dir: Optional[Path] = None,
                  suffix: str = "") -> dict[str, Path]:
    """Write the report, JSON and CSV; a simulated ladder only reaches `_simulated_` names."""
    paths = _output_paths(tasks_path, ld["status"] == "LIVE", data_dir, suffix)
    paths["md"].write_text(format_markdown(ld, tasks_path))
    paths["json"].write_text(json.dumps({k: v for k, v in ld.items() if k != "per_task"}, indent=2) + "\n")
    with paths["csv"].open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ld["per_task"][0]))
        w.writeheader()
        w.writerows(ld["per_task"])
    return paths


# --- the run -------------------------------------------------------------------------------

def _checker(model: str) -> Callable[[Any], None]:
    """run_benchmark's strict checks, plus: the answer must come from the model under test."""
    def check(result: Any) -> None:
        guards._check_real(result)
        if result.model != model:
            raise RunStopped(f"{model} was asked but {result.model} answered")
    return check


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tasks", required=True, help="Task file, e.g. data/public/benchmark/tasks_public_fresh2.json.")
    p.add_argument("--models", nargs="+", default=DEFAULT_MODELS,
                   help="Models to run alone over every task (the frontier arm comes from the run group).")
    p.add_argument("--router-run-group", required=True,
                   help="Run group in data/runs.db holding the router and frontier_only rows.")
    p.add_argument("--workers", type=int, default=1, help="Answer this many tasks at a time.")
    p.add_argument("--max-spend", type=_spend_cap, default=None, metavar="USD",
                   help="Live run with run_benchmark's guard rails: preflight each model, stop before "
                        "spend passes USD, stop on a simulated answer, judge failure or provider error. "
                        "A stopped run writes no report.")
    p.add_argument("--estimate", action="store_true",
                   help="Make no provider call: count cached answers and estimate the cost of the rest.")
    p.add_argument("--out-suffix", type=_out_suffix, default="", metavar="TEXT",
                   help="Append TEXT (letters, digits, '-', '_') to the three output file names, "
                        "so a side run does not overwrite the published baseline_ladder_* files.")
    p.add_argument("--from-run-group", default=None, metavar="GROUP",
                   help="Make no provider call and log nothing: rebuild the three output files from the "
                        "single:<model> rows of GROUP already in data/runs.db.")
    return p


def main(argv: Optional[list[str]] = None) -> None:
    """Run the ladder, turning a guard-rail stop into a clear exit."""
    try:
        _run(argv)
    except (RunStopped, JudgeError, ProviderError) as exc:
        raise SystemExit(f"STOPPED: {exc}. Real spend ${SpendMeter.usd:.4f}. No report written.") from None


def _run(argv: Optional[list[str]] = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.max_spend is not None and force_mock():
        parser.error("--max-spend is for live runs; unset AWR_FORCE_MOCK")
    if sum(bool(x) for x in (args.estimate, args.from_run_group, args.max_spend is not None)) > 1:
        parser.error("--estimate, --from-run-group and --max-spend do not combine")
    if not (args.estimate or args.from_run_group or args.max_spend is not None or force_mock()):
        parser.error("refusing an uncapped paid run: pass --max-spend USD (or --estimate, "
                     "--from-run-group, or set AWR_FORCE_MOCK=1 for an offline mock run)")
    for m in args.models:
        get_model(m)  # unknown name: fail before anything runs
    tasks = load_tasks(args.tasks)
    router_rows, frontier_rows = _load_group(args.router_run_group, tasks)
    frontier = next(iter(frontier_rows.values()))["model"]
    if frontier in args.models or len(set(args.models)) != len(args.models):
        parser.error(f"--models must be distinct and must not include the frontier arm ({frontier})")
    args.models = bl.run_order(args.models)  # cheapest first: a spend stop loses the least

    if args.estimate:
        print("\n".join(estimate(tasks, args.models, router_rows, frontier_rows)))
        return
    if args.from_run_group:
        singles = _load_singles(args.from_run_group, tasks)
        if frontier in singles:
            raise SystemExit(f"run group {args.from_run_group} holds single:{frontier} rows; "
                             "the frontier arm comes from the router run group")
        ladder = build_ladder(tasks, singles, router_rows, frontier_rows, args.router_run_group,
                              args.from_run_group, strict_scored=True)
        _finish(ladder, args.tasks, args.from_run_group, "rebuilt from data/runs.db, no provider call",
                args.out_suffix)
        return

    db.init_db()
    run_group = f"{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"
    capped = args.max_spend is not None
    if capped:
        roster = ROSTERS[DEFAULT_ROSTER]
        extra = [m for m in args.models if m not in (roster.budget, roster.mid, roster.frontier)]
        guards._preflight(DEFAULT_ROSTER, extra_models=extra, adapter_factory=get_adapter)
    singles_rows: dict[str, dict[str, dict]] = {}
    for m in args.models:
        policy = bl.SingleModelPolicy(m)
        router = Router(policy, roster_name=DEFAULT_ROSTER, allow_mock_fallback=not capped)
        router.before_run_group(run_group)
        rows: dict[str, dict] = {}
        for task, result, quality in guards._run_tasks(router, tasks, args.workers, args.max_spend,
                                                       scorer=score, checker=_checker(m)):
            resp = result.response
            db.log_run(
                run_group=run_group, strategy=policy.name, task_id=task["id"],
                task_type=task["task_type"], difficulty=task["difficulty"], model=result.model,
                input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
                cost_usd=result.answer_cost_usd, latency_ms=result.latency_ms or resp.latency_ms,
                quality_score=quality, success=resp.success, simulated=resp.simulated,
                response_text=resp.text, effort=resp.effort, roster=DEFAULT_ROSTER,
                routing_cost_usd=result.routing_cost_usd,
            )
            rows[task["id"]] = {"cost_usd": result.answer_cost_usd, "routing_cost_usd": result.routing_cost_usd,
                                "quality_score": quality, "output_tokens": resp.output_tokens,
                                "model": result.model, "simulated": resp.simulated, "effort": resp.effort}
        singles_rows[m] = rows
        print(f"{m}: {len(rows)} tasks done, real spend so far ${SpendMeter.usd:.4f}")

    # Only a --max-spend run scored strictly (a judge fallback stops it); any other run is a mock run.
    ladder = build_ladder(tasks, singles_rows, router_rows, frontier_rows, args.router_run_group, run_group,
                          strict_scored=capped)
    _finish(ladder, args.tasks, run_group, f"Real spend ${SpendMeter.usd:.4f}", args.out_suffix)


def _finish(ladder: dict[str, Any], tasks_path: str, run_group: str, note: str, suffix: str = "") -> None:
    paths = write_outputs(ladder, tasks_path, suffix=suffix)
    print(f"\n{ladder['status']}: {ladder['what_this_shows']}")
    print(f"Written: {paths['md']}, {paths['json']}, {paths['csv']}")
    print(f"Baseline run group {run_group}. {note}")
    if ladder["status"] != "LIVE":
        print("NOTE: partially simulated, so only `_simulated_` filenames were written.")


if __name__ == "__main__":
    main()
