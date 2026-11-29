#!/usr/bin/env python3
"""T21: the router against one single model used alone, side by side with Opus 4.8 alone.

Read-only on data/runs.db, no model call. For All / Reasoning / Extraction / Classification /
Short writing / Hard (difficulty hard) it prints the router's net cost cut and quality kept versus
(1) the single model in --baseline-run-group and (2) the frontier_only (Opus 4.8) arm of
--router-run-group, with 99% bootstrap ranges (router.benchmark.stats, paired by task id).

    python experiments/t21_current_frontier.py --router-run-group 20261125T100819-172ebd73 \\
        --baseline-run-group <group> --model claude-opus-5-5
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from router.benchmark.stats import bootstrap, net_reduction, retention  # noqa: E402

SLICES = [("All", None), ("Reasoning", "reasoning"), ("Extraction", "extraction"),
          ("Classification", "classification"), ("Short writing", "short_generation"),
          ("Hard", "hard")]
OUTPUT_CAP = 1024


def load(db_path: Path, run_group: str, strategy: str) -> dict[str, dict]:
    """{task_id: row} for one strategy of one run group; refuses duplicates and missing scores."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT task_id, task_type, difficulty, model, output_tokens, cost_usd, routing_cost_usd, "
            "quality_score, simulated FROM runs WHERE run_group=? AND strategy=?", (run_group, strategy)
        ).fetchall()
    finally:
        con.close()
    out: dict[str, dict] = {}
    for r in rows:
        if r["task_id"] in out:
            raise SystemExit(f"duplicate {strategy} row for {r['task_id']} in {run_group}")
        if r["quality_score"] is None:
            raise SystemExit(f"NULL quality score in {run_group} {strategy} {r['task_id']}")
        out[r["task_id"]] = dict(r)
    if not out:
        raise SystemExit(f"no {strategy} rows in run group {run_group}")
    return out


def pairs_for(router: dict[str, dict], base: dict[str, dict], key: str | None) -> list[tuple]:
    """(baseline cost, router net cost, baseline quality, router quality) per task, paired by id."""
    if set(router) != set(base):
        raise SystemExit("router and baseline rows cover different task ids")
    ids = sorted(router)
    if key == "hard":
        ids = [t for t in ids if router[t]["difficulty"] == "hard"]
    elif key:
        ids = [t for t in ids if router[t]["task_type"] == key]
    return [(base[t]["cost_usd"], router[t]["cost_usd"] + (router[t]["routing_cost_usd"] or 0.0),
             base[t]["quality_score"], router[t]["quality_score"]) for t in ids]


def table(title: str, router: dict[str, dict], base: dict[str, dict]) -> list[str]:
    out = [f"### {title}", "", "| Tasks | Number | Cost cut [99% range] | Quality kept [99% range] |",
           "|---|---|---|---|"]
    for label, key in SLICES:
        p = pairs_for(router, base, key)
        cut = bootstrap(p, net_reduction, alpha=0.01)
        kept = bootstrap(p, retention, alpha=0.01)
        out.append(f"| {label} | {len(p)} | {cut[0]:.1f}% [{cut[1]:.1f}, {cut[2]:.1f}] | "
                   f"{kept[0]:.1f}% [{kept[1]:.1f}, {kept[2]:.1f}] |")
    return out + [""]


def arm_line(name: str, rows: dict[str, dict]) -> str:
    n = len(rows)
    cost = sum(r["cost_usd"] + (r["routing_cost_usd"] or 0.0) for r in rows.values())
    q = sum(r["quality_score"] for r in rows.values()) / n
    toks = sum(r["output_tokens"] for r in rows.values()) / n
    ge = sum(r["output_tokens"] >= OUTPUT_CAP for r in rows.values())
    sim = sum(bool(r["simulated"]) for r in rows.values())
    return (f"| {name} | {n} | ${cost:.4f} | {q:.3f} | {toks:.0f} | {ge} | {sim} |")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--router-run-group", required=True)
    ap.add_argument("--baseline-run-group", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "runs.db")
    a = ap.parse_args()

    router = load(a.db, a.router_run_group, "router")
    opus48 = load(a.db, a.router_run_group, "frontier_only")
    newest = load(a.db, a.baseline_run_group, f"single:{a.model}")
    print(f"Router run group {a.router_run_group}; {a.model} run group {a.baseline_run_group}\n")
    print("| Arm | n | Total cost | Mean quality | Mean output tokens | Answers with >=1,024 output tokens | Simulated |")
    print("|---|---|---|---|---|---|---|")
    print(arm_line("Router (net of routing)", router))
    print(arm_line(f"Opus 4.8 alone ({opus48[next(iter(opus48))]['model']})", opus48))
    print(arm_line(f"{a.model} alone", newest))
    print()
    print("\n".join(table(f"Router versus {a.model} alone", router, newest)))
    print("\n".join(table("Router versus Opus 4.8 alone (published baseline)", router, opus48)))


if __name__ == "__main__":
    main()
