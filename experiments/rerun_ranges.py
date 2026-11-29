#!/usr/bin/env python3
"""Print the README's per-group results table (cost cut and quality kept, 99% ranges) for one run group.

Read-only on data/runs.db. Same pieces as the published table: per-task pairs of
(frontier cost, router answer cost + routing cost, frontier quality, router quality),
paired bootstrap over whole tasks, `bootstrap(..., alpha=0.01)` from router.benchmark.stats.
The script that produced the 5 Nov table is not in the repository, so this one matches it
by description, not by reuse.

    python experiments/rerun_ranges.py --run-group 20261125T100819-172ebd73
"""
import argparse, sqlite3, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]
from router.benchmark.stats import bootstrap, net_reduction, retention

ap = argparse.ArgumentParser()
ap.add_argument("--run-group", required=True)
ap.add_argument("--db", default=str(ROOT / "data" / "runs.db"))
a = ap.parse_args()
db = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True); db.row_factory = sqlite3.Row
rows = db.execute("SELECT * FROM runs WHERE run_group=? AND simulated=0", (a.run_group,)).fetchall()
base = {r["task_id"]: r for r in rows if r["strategy"] == "frontier_only"}
rout = {r["task_id"]: r for r in rows if r["strategy"] == "router"}
ids = sorted(set(base) & set(rout))
pairs = {t: (base[t]["cost_usd"], rout[t]["cost_usd"] + rout[t]["routing_cost_usd"],
             base[t]["quality_score"], rout[t]["quality_score"]) for t in ids}
groups = [("All", ids)]
for label, ty in (("Reasoning", "reasoning"), ("Extraction", "extraction"),
                  ("Classification", "classification"), ("Short writing", "short_generation")):
    groups.append((label, [t for t in ids if base[t]["task_type"] == ty]))
groups.append(("Hard", [t for t in ids if base[t]["difficulty"] == "hard"]))
print(f"run group {a.run_group}: {len(ids)} paired tasks (99% ranges, {10_000} resamples)")
print("| Tasks | n | Cost cut [99% range] | Quality vs Opus [99% range] | mean quality router / frontier |")
print("|---|---|---|---|---|")
for label, g in groups:
    if not g:
        continue
    p = [pairs[t] for t in g]
    c, q = bootstrap(p, net_reduction, alpha=.01), bootstrap(p, retention, alpha=.01)
    mr = sum(x[3] for x in p) / len(p); mf = sum(x[2] for x in p) / len(p)
    print(f"| {label} | {len(g)} | {c[0]:.1f}% [{c[1]:.1f}, {c[2]:.1f}] | {q[0]:.1f}% [{q[1]:.1f}, {q[2]:.1f}] | {mr:.3f} / {mf:.3f} |")
