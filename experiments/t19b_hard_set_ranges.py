#!/usr/bin/env python3
"""T19 phase 2: per-run 99% ranges and the hard-vote comparison for the hard-set runs. Read-only, no model call.

Same method as experiments/rerun_ranges.py (branch wave4/t16-publish-rerun): per-task pairs of
(frontier cost, router answer cost + routing cost, frontier quality, router quality), paired bootstrap
over whole tasks, `bootstrap(..., alpha=0.01)`.

    python3 experiments/t19b_hard_set_ranges.py --groups G1 G2 G3 [--vote G3 --base G2]
"""
import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]
from router.benchmark.stats import bootstrap, net_reduction, retention  # noqa: E402


def rows(db, group):
    out = db.execute("SELECT * FROM runs WHERE run_group=? AND simulated=0", (group,)).fetchall()
    return ({r["task_id"]: r for r in out if r["strategy"] == "frontier_only"},
            {r["task_id"]: r for r in out if r["strategy"] == "router"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", nargs="+", required=True)
    ap.add_argument("--vote", help="run group with --hard-vote")
    ap.add_argument("--base", help="run group to compare the vote against (same retry setting)")
    ap.add_argument("--db", default=str(ROOT / "data" / "runs.db"))
    a = ap.parse_args()
    db = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    print("| Run group | n | Cost cut [99%] | Quality kept [99%] | Router net $ | Frontier $ | Router mean q / Opus mean q |")
    print("|---|---|---|---|---|---|---|")
    for g in a.groups:
        base, rout = rows(db, g)
        ids = sorted(set(base) & set(rout))
        p = [(base[t]["cost_usd"], rout[t]["cost_usd"] + rout[t]["routing_cost_usd"],
              base[t]["quality_score"], rout[t]["quality_score"]) for t in ids]
        c, q = bootstrap(p, net_reduction, alpha=.01), bootstrap(p, retention, alpha=.01)
        print(f"| {g} | {len(p)} | {c[0]:.1f}% [{c[1]:.1f}, {c[2]:.1f}] | {q[0]:.1f}% [{q[1]:.1f}, {q[2]:.1f}] | "
              f"{sum(x[1] for x in p):.6f} | {sum(x[0] for x in p):.6f} | "
              f"{sum(x[3] for x in p) / len(p):.3f} / {sum(x[2] for x in p) / len(p):.3f} |")
    if a.vote and a.base:
        _, v = rows(db, a.vote)
        _, b = rows(db, a.base)
        changed = [t for t in sorted(set(v) & set(b)) if v[t]["model"] != b[t]["model"]]
        print(f"\nTasks whose kept model differs between {a.base} and {a.vote}: {len(changed)}")
        for t in changed:
            print(f"- {t}: {b[t]['model']} {b[t]['quality_score']} -> {v[t]['model']} {v[t]['quality_score']}")
        print(f"wrong->right {sum(b[t]['quality_score'] < v[t]['quality_score'] for t in changed)}, "
              f"right->wrong {sum(b[t]['quality_score'] > v[t]['quality_score'] for t in changed)}")


if __name__ == "__main__":
    main()
