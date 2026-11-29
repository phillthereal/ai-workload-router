#!/usr/bin/env python3
"""T40: compare two `run_benchmark.py` run groups on one task file, the default rule against the
default rule with `--haiku-classification`. No model call; reads data/runs.db only.

    python experiments/t40_haiku_default.py --default-group GROUP_A --option-group GROUP_B
    python experiments/t40_haiku_default.py --lookup-confusion data/public/benchmark/tasks_public_fresh7.json

Per arm: total cost (router answers plus routing), % cheaper than the Opus 4.8 baseline (net, the report's
headline), quality kept (router mean quality / baseline mean quality) with a 99% paired-bootstrap range, and
whether the report's bar (>= 40% cheaper and >= 95% kept) is passed at the point estimate.
Between arms: the difference in mean quality (option minus default) with a 99% paired-bootstrap range over
tasks, overall and on the tasks labelled classification; the cost ratio option/default; and how many tasks
changed route (answering model or answer text differs).

Each group needs its router rows and its frontier_only (Opus 4.8) rows for the same tasks. Rows marked
simulated are refused unless --allow-simulated is given, and then only `_simulated_` files are written.
`--lookup-confusion` runs the free lookup (no model call) the way run_benchmark builds it for a task file
(the file's own prompts left out) and tabulates predicted type against the file's `task_type` label.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from router.benchmark.stats import bootstrap, net_reduction, retention  # noqa: E402
from router.report import COST_REDUCTION_TARGET_PCT, QUALITY_RETENTION_TARGET_PCT  # noqa: E402

DATA_DIR = ROOT / "data"
ALPHA = 0.01
HAIKU = "claude-haiku-5-5"
CLASSIFICATION = "classification"


# --- pure logic ---------------------------------------------------------------------------

def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def index_rows(rows: list[dict], strategy: str, allow_simulated: bool = False) -> dict[str, dict]:
    """The `strategy` rows as {task_id: row}; raises on a duplicate task, a NULL score or a simulated row."""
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


def _net(row: dict) -> float:
    return row["cost_usd"] + (row.get("routing_cost_usd") or 0.0)


def pair_arms(default_rows: dict[str, dict], option_rows: dict[str, dict],
              base_default: dict[str, dict], base_option: dict[str, dict]) -> list[dict]:
    """One dict per task, aligned by id. Raises unless all four row sets cover exactly the same tasks."""
    ids = sorted(default_rows)
    for name, rows in (("option router", option_rows), ("default frontier_only", base_default),
                       ("option frontier_only", base_option)):
        if sorted(rows) != ids:
            raise ValueError(f"{name} rows cover {len(rows)} tasks, default router rows cover {len(ids)}, "
                             "or the task ids differ")
    out = []
    for t in ids:
        d, o = default_rows[t], option_rows[t]
        out.append({
            "id": t, "task_type": d["task_type"],
            "default_cost": _net(d), "option_cost": _net(o),
            "default_quality": d["quality_score"], "option_quality": o["quality_score"],
            "base_cost_default": base_default[t]["cost_usd"], "base_cost_option": base_option[t]["cost_usd"],
            "base_quality_default": base_default[t]["quality_score"],
            "base_quality_option": base_option[t]["quality_score"],
            "default_model": d["model"], "option_model": o["model"],
            "changed": d["model"] != o["model"] or d.get("response_text") != o.get("response_text"),
        })
    return out


def _arm(per_task: list[dict], arm: str) -> dict[str, Any]:
    """Cost, % cheaper (net) and quality kept with 99% ranges for one arm, as the report defines them."""
    p = [(t[f"base_cost_{arm}"], t[f"{arm}_cost"], t[f"base_quality_{arm}"], t[f"{arm}_quality"]) for t in per_task]
    cheaper, kept = bootstrap(p, net_reduction, alpha=ALPHA), bootstrap(p, retention, alpha=ALPHA)
    return {"cost": sum(t[f"{arm}_cost"] for t in per_task),
            "baseline_cost": sum(t[f"base_cost_{arm}"] for t in per_task),
            "mean_quality": _mean([t[f"{arm}_quality"] for t in per_task]),
            "baseline_quality": _mean([t[f"base_quality_{arm}"] for t in per_task]),
            "cheaper_pct": cheaper[0], "cheaper_lo": cheaper[1], "cheaper_hi": cheaper[2],
            "kept_pct": kept[0], "kept_lo": kept[1], "kept_hi": kept[2],
            "bar_passed": cheaper[0] >= COST_REDUCTION_TARGET_PCT and kept[0] >= QUALITY_RETENTION_TARGET_PCT}


def _diff(per_task: list[dict]) -> dict[str, Any]:
    diffs = [t["option_quality"] - t["default_quality"] for t in per_task]
    point, lo, hi = bootstrap(diffs, _mean, alpha=ALPHA)
    return {"n": len(per_task), "default_quality": _mean([t["default_quality"] for t in per_task]),
            "option_quality": _mean([t["option_quality"] for t in per_task]),
            "diff": point, "diff_lo": lo, "diff_hi": hi,
            "default_cost": sum(t["default_cost"] for t in per_task),
            "option_cost": sum(t["option_cost"] for t in per_task),
            "better": sum(d > 0 for d in diffs), "worse": sum(d < 0 for d in diffs),
            "same": sum(d == 0 for d in diffs)}


def evaluate(per_task: list[dict]) -> dict[str, Any]:
    """Both arms, the paired differences, the cost ratio and the route-change counts."""
    cls = [t for t in per_task if t["task_type"] == CLASSIFICATION]
    default_cost = sum(t["default_cost"] for t in per_task)
    option_cost = sum(t["option_cost"] for t in per_task)
    ratio = bootstrap([(t["default_cost"], t["option_cost"]) for t in per_task],
                      lambda p: sum(x[1] for x in p) / sum(x[0] for x in p), alpha=ALPHA)
    changed = [t for t in per_task if t["changed"]]
    return {
        "n": len(per_task),
        "default": _arm(per_task, "default"), "option": _arm(per_task, "option"),
        "diff_all": _diff(per_task), "diff_classification": _diff(cls) if cls else None,
        "cost_ratio": ratio[0] if default_cost else None, "cost_ratio_lo": ratio[1], "cost_ratio_hi": ratio[2],
        "default_cost": default_cost, "option_cost": option_cost,
        "routes": {
            "changed": len(changed),
            "changed_classification": sum(t["task_type"] == CLASSIFICATION for t in changed),
            "changed_other": sum(t["task_type"] != CLASSIFICATION for t in changed),
            "classification_labelled": len(cls),
            "classification_answered_by_haiku": sum(t["option_model"] == HAIKU for t in cls),
            "classification_not_answered_by_haiku": sum(t["option_model"] != HAIKU for t in cls),
            "other_answered_by_haiku_in_option_not_default": sum(
                t["task_type"] != CLASSIFICATION and t["option_model"] == HAIKU and t["default_model"] != HAIKU
                for t in per_task),
        },
    }


def lookup_confusion(tasks: list[dict]) -> dict[str, Any]:
    """Predicted type (the free lookup, the file's own prompts left out) against the file's label. No model call."""
    from router.lookup import public_lookup
    lookup = public_lookup(t["prompt"] for t in tasks)
    pairs = [(t["task_type"], lookup.classify({"prompt": t["prompt"]}).task_type) for t in tasks]
    table = Counter(pairs)
    labels = sorted({a for a, _ in pairs} | {b for _, b in pairs})
    return {"labels": labels, "table": {f"{a}|{b}": n for (a, b), n in sorted(table.items())},
            "correct": sum(n for (a, b), n in table.items() if a == b), "n": len(pairs),
            "label_classification_predicted_other": sum(n for (a, b), n in table.items()
                                                        if a == CLASSIFICATION and b != CLASSIFICATION),
            "label_other_predicted_classification": sum(n for (a, b), n in table.items()
                                                        if a != CLASSIFICATION and b == CLASSIFICATION)}


# --- report -------------------------------------------------------------------------------

def _usd(x: float) -> str:
    return f"${x:.4f}"


def format_markdown(res: dict[str, Any], status: str, groups: tuple[str, str]) -> str:
    d, o, a, c, r = res["default"], res["option"], res["diff_all"], res["diff_classification"], res["routes"]
    lines = []
    if status != "LIVE":
        lines += ["> **SIMULATED**: a mock or simulated row is in these runs; the numbers say nothing "
                  "about the real models.", ""]
    lines += ["# Haiku for classification as default: comparison (T40)", "",
              f"Status: {status}", f"Default run group: `{groups[0]}`", f"Option run group (`--haiku-classification`): `{groups[1]}`",
              f"Tasks: {res['n']}. Costs are list prices; the router's include routing cost. Ranges are 99%, "
              "paired bootstrap over whole tasks.", "",
              "## Per arm, against the Opus 4.8 baseline", "",
              "| Arm | Cost | Baseline cost | % cheaper (net) [99% range] | Quality kept [99% range] | Bar |",
              "|---|---|---|---|---|---|"]
    for name, x in (("Default rule", d), ("With Haiku classification", o)):
        lines.append(f"| {name} | {_usd(x['cost'])} | {_usd(x['baseline_cost'])} | {x['cheaper_pct']:.1f}% "
                     f"[{x['cheaper_lo']:.1f}, {x['cheaper_hi']:.1f}] | {x['kept_pct']:.1f}% "
                     f"[{x['kept_lo']:.1f}, {x['kept_hi']:.1f}] | {'passed' if x['bar_passed'] else 'not passed'} |")
    lines += ["", f"Bar: at least {COST_REDUCTION_TARGET_PCT:.0f}% cheaper (net) and at least "
              f"{QUALITY_RETENTION_TARGET_PCT:.0f}% quality kept, at the point estimate (`router.report`).", "",
              "## Option minus default", "",
              "| Tasks | n | Mean quality default / option | Difference | 99% range | better / same / worse |",
              "|---|---|---|---|---|---|"]
    for label, g in (("All", a), ("Classification (file label)", c)):
        if g:
            lines.append(f"| {label} | {g['n']} | {g['default_quality']:.3f} / {g['option_quality']:.3f} | "
                         f"{g['diff']:+.4f} | [{g['diff_lo']:+.4f}, {g['diff_hi']:+.4f}] | "
                         f"{g['better']} / {g['same']} / {g['worse']} |")
    ratio = "n/a" if res["cost_ratio"] is None else (
        f"{res['cost_ratio']:.1%} [{res['cost_ratio_lo']:.1%}, {res['cost_ratio_hi']:.1%}]")
    lines += ["", f"- Cost ratio, option / default: {ratio} ({_usd(res['option_cost'])} / {_usd(res['default_cost'])})", "",
              "## Route changes (answering model or answer text differs)", "",
              f"- Changed: {r['changed']} ({r['changed_classification']} labelled classification, {r['changed_other']} other)",
              f"- Labelled classification: {r['classification_labelled']}; answered by Haiku in the option arm: "
              f"{r['classification_answered_by_haiku']}; not (the lookup predicted another type): "
              f"{r['classification_not_answered_by_haiku']}",
              f"- Other types answered by Haiku in the option arm and not in the default (lookup said classification): "
              f"{r['other_answered_by_haiku_in_option_not_default']}", ""]
    return "\n".join(lines)


def output_paths(live: bool, groups: tuple[str, str], data_dir: Optional[Path] = None) -> dict[str, Path]:
    """`.md` and `.json` paths. Only a live comparison may write the unsimulated names."""
    stem = f"t40_haiku_default{'' if live else '_simulated'}_{groups[0]}_{groups[1]}"
    base = data_dir or DATA_DIR
    return {"md": base / f"{stem}.md", "json": base / f"{stem}.json"}


def build(rows_default: list[dict], rows_option: list[dict], allow_simulated: bool = False) -> dict[str, Any]:
    """Evaluate two groups' rows. Raises ValueError on a mismatch or on simulated rows (unless allowed)."""
    sets = (index_rows(rows_default, "router", allow_simulated), index_rows(rows_option, "router", allow_simulated),
            index_rows(rows_default, "frontier_only", allow_simulated),
            index_rows(rows_option, "frontier_only", allow_simulated))
    if not sets[0]:
        raise ValueError("the default group has no router rows")
    res = evaluate(pair_arms(*sets))
    res["status"] = "SIMULATED" if any(r["simulated"] for s in sets for r in s.values()) else "LIVE"
    return res


# --- command line -------------------------------------------------------------------------

def _fetch(db_path: str, group: str) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM runs WHERE run_group = ?", (group,))]
    finally:
        conn.close()


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--default-group", help="Run group of the default-rule run_benchmark.py run.")
    p.add_argument("--option-group", help="Run group of the run with --haiku-classification.")
    p.add_argument("--db", default=str(DATA_DIR / "runs.db"), help="Run log, opened read-only.")
    p.add_argument("--allow-simulated", action="store_true", help="Test flag: accept simulated rows.")
    p.add_argument("--no-write", action="store_true", help="Print only; write no file.")
    p.add_argument("--lookup-confusion", metavar="TASKS", help="Free lookup's predicted type against the file's labels.")
    return p


def main(argv: Optional[list[str]] = None, data_dir: Optional[Path] = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.lookup_confusion:
        from router.benchmark.tasks import load_tasks
        res = lookup_confusion(load_tasks(args.lookup_confusion))
        print(json.dumps(res, indent=1))
        return
    if not (args.default_group and args.option_group):
        parser.error("pass --default-group and --option-group (or --lookup-confusion TASKS)")
    try:
        res = build(_fetch(args.db, args.default_group), _fetch(args.db, args.option_group), args.allow_simulated)
    except ValueError as exc:
        raise SystemExit(f"STOPPED: {exc}") from None
    groups = (args.default_group, args.option_group)
    text = format_markdown(res, res["status"], groups)
    print(text)
    if not args.no_write:
        paths = output_paths(res["status"] == "LIVE", groups, data_dir)
        paths["md"].parent.mkdir(parents=True, exist_ok=True)
        paths["md"].write_text(text)
        paths["json"].write_text(json.dumps(res, indent=1) + "\n")
        print(f"Written: {paths['md']}, {paths['json']}")


if __name__ == "__main__":
    main()
