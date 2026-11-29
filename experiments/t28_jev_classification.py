#!/usr/bin/env python3
"""T28: a first look at Jev on the 96 classification tasks of fresh6. Plan: docs/JEV_CLASSIFICATION_FIRST_LOOK.md.

Only Jev is called (one decision per task, saved to DECISIONS so a rerun is free). Haiku's and the
router's answers, scores and costs are read from data/runs.db, run group GROUP.

    python experiments/t28_jev_classification.py --max-spend 0.05     # live Jev calls
    python experiments/t28_jev_classification.py                      # rebuild from saved decisions

Refuses mock decisions. Stops with no report on a failed or simulated decision or at the cap.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from router import db  # noqa: E402
from router.adapters.typesafe import COST_PER_1M_INPUT, MODEL, JevClient  # noqa: E402
from router.benchmark.stats import bootstrap  # noqa: E402
from router.benchmark.tasks import load_tasks  # noqa: E402
from router.rulebook import Rulebook  # noqa: E402
from router.scoring import _canonical, committed_answer  # noqa: E402
from router.secrets import force_mock  # noqa: E402

TASKS = ROOT / "data" / "public" / "benchmark" / "tasks_public_fresh6.json"
RULEBOOK = ROOT / "data" / "rulebooks" / "banking77_base.json"
GROUP = "20261125T205207-42d07f17"
HAIKU = "single:claude-haiku-5-5"
T = 0.9
ALPHA = 0.01
EST_TOKENS = 2500  # per call, for the pre-run spend check only
DECISIONS = ROOT / "data" / "jev_classification_first_look_decisions.json"
REPORT = ROOT / "data" / "jev_classification_first_look_public_fresh6"
_MESSAGE = re.compile(r"\n\nMessage: (.*)\n\nEnd your reply", re.S)


class Stop(Exception):
    pass


def message(prompt: str) -> str:
    m = _MESSAGE.search(prompt)
    if not m:
        raise ValueError("no 'Message:' block in the prompt")
    return m.group(1)


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def decide_all(tasks: list[dict], rb: Rulebook, saved: dict[str, dict], cap: float,
               client: Optional[Any] = None) -> dict[str, dict]:
    """Jev decisions for every task, calling only for those not in `saved`. Raises Stop; never guesses."""
    todo = [t for t in tasks if t["id"] not in saved]
    if todo and force_mock():
        raise Stop("AWR_FORCE_MOCK is set: refusing to run on mock decisions")
    spent = sum(d["cost_usd"] for d in saved.values())
    if spent + len(todo) * EST_TOKENS / 1e6 * COST_PER_1M_INPUT > cap:
        raise Stop(f"spend ${spent:.4f} plus {len(todo)} calls would pass the cap ${cap}")
    jev = client or JevClient()
    out = dict(saved)
    for t in todo:
        for _ in range(2):
            d = jev.decide(message(t["prompt"]), rb.render_instructions(), rb.criteria)
            if d.success:
                break
        if not d.success or d.simulated or d.choice is None:
            raise Stop(f"Jev decision failed or was simulated on {t['id']} ({d.error})")
        out[t["id"]] = {"choice": d.choice, "p": d.top_prob, "input_tokens": d.input_tokens,
                        "cost_usd": d.cost_usd, "model": MODEL, "rulebook": rb.content_hash()}
        spent += d.cost_usd
        if spent > cap:
            raise Stop(f"spend ${spent:.4f} passed the cap ${cap}")
    return out


def per_task(tasks: list[dict], decisions: dict[str, dict], haiku: dict[str, dict],
             router: dict[str, dict]) -> list[dict]:
    """One row per task: Jev, Haiku and router correctness and cost, and the two mixes of the plan."""
    rows = []
    for t in tasks:
        d, h, r = decisions[t["id"]], haiku[t["id"]], router[t["id"]]
        jev_ok = float(d["choice"] == t["reference"])
        sure = d["p"] >= T
        agrees = _canonical(d["choice"]) == _canonical(committed_answer(h["response_text"] or ""))
        rows.append({
            "id": t["id"], "jev_choice": d["choice"], "jev_p": d["p"], "jev_ok": jev_ok, "jev_sure": sure,
            "jev_cost": d["cost_usd"], "haiku_ok": h["quality_score"], "haiku_cost": h["cost_usd"],
            "router_ok": r["quality_score"], "router_cost": r["cost_usd"] + (r["routing_cost_usd"] or 0.0),
            "jev_first_ok": jev_ok if sure else h["quality_score"],
            "jev_first_cost": d["cost_usd"] + (0.0 if sure else h["cost_usd"]),
            "flagged": (not agrees) or (not sure), "jev_agrees_haiku": agrees})
    return rows


def evaluate(rows: list[dict]) -> dict[str, Any]:
    n = len(rows)
    sure = [r for r in rows if r["jev_sure"]]

    def arm(ok: str, cost: str) -> dict[str, Any]:
        point, lo, hi = bootstrap([r[ok] - r["haiku_ok"] for r in rows], _mean, alpha=ALPHA)
        return {"accuracy": _mean([r[ok] for r in rows]), "cost": sum(r[cost] for r in rows),
                "diff_vs_haiku": point, "diff_lo": lo, "diff_hi": hi}
    wrong = [r for r in rows if r["haiku_ok"] < 1.0]
    right = [r for r in rows if r["haiku_ok"] >= 1.0]
    return {"n": n, "haiku": arm("haiku_ok", "haiku_cost"), "router": arm("router_ok", "router_cost"),
            "jev_alone": arm("jev_ok", "jev_cost"), "jev_first": arm("jev_first_ok", "jev_first_cost"),
            "at_bar": {"bar": T, "covered": len(sure), "coverage": len(sure) / n,
                       "accuracy": _mean([r["jev_ok"] for r in sure]) if sure else None},
            "flags": {"haiku_wrong": len(wrong), "haiku_wrong_flagged": sum(r["flagged"] for r in wrong),
                      "haiku_right": len(right), "haiku_right_flagged": sum(r["flagged"] for r in right)}}


def _range(a: dict[str, Any]) -> str:
    return f"{a['diff_vs_haiku']:+.3f} [{a['diff_lo']:+.3f}, {a['diff_hi']:+.3f}]"


def format_markdown(res: dict[str, Any]) -> str:
    b, f = res["at_bar"], res["flags"]
    names = (("Haiku 5.5 alone", "haiku"), ("Default router", "router"), ("Jev alone", "jev_alone"),
             ("Jev first, Haiku when unsure", "jev_first"))
    lines = ["# Jev on classification: a first look (T28)", "",
             f"Tasks: the {res['n']} classification tasks of `data/public/benchmark/tasks_public_fresh6.json`.",
             f"Jev: `{MODEL}`, base Banking77 rulebook, bar {T}. Haiku and router rows: run group `{GROUP}`.",
             "Plan: `docs/JEV_CLASSIFICATION_FIRST_LOOK.md`.", "",
             "| | Right | Cost | Difference vs Haiku alone (99% range) |", "|---|---|---|---|"]
    for label, key in names:
        a = res[key]
        lines.append(f"| {label} | {a['accuracy']:.3f} | ${a['cost']:.4f} | "
                     f"{'-' if key == 'haiku' else _range(a)} |")
    acc = "n/a" if b["accuracy"] is None else f"{b['accuracy']:.3f}"
    lines += ["", f"Jev at the {T} bar: sure on {b['covered']} of {res['n']} tasks ({b['coverage']:.1%}), right on {acc} of those.",
              "", f"Does Jev flag Haiku's mistakes? Haiku was wrong on {f['haiku_wrong']} tasks; Jev flagged "
              f"{f['haiku_wrong_flagged']} of them. Haiku was right on {f['haiku_right']}; Jev flagged "
              f"{f['haiku_right_flagged']} of those too (false alarms).", ""]
    return "\n".join(lines)


def _rows(group: str, strategy: str) -> dict[str, dict]:
    out = {r["task_id"]: r for r in db.fetch_runs(group) if r["strategy"] == strategy}
    if any(r["simulated"] or r["quality_score"] is None for r in out.values()):
        raise Stop(f"{strategy}: a simulated or unscored row in run group {group}")
    return out


def main(argv: Optional[list[str]] = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--max-spend", type=float, default=0.0, metavar="USD",
                   help="Cap for live Jev calls. Without it only saved decisions are used.")
    args = p.parse_args(argv)
    tasks = [t for t in load_tasks(str(TASKS)) if t["task_type"] == "classification"]
    saved = json.loads(DECISIONS.read_text()) if DECISIONS.exists() else {}
    try:
        haiku, router = _rows(GROUP, HAIKU), _rows(GROUP, "router")
        if not all(t["id"] in haiku and t["id"] in router for t in tasks):
            raise Stop(f"run group {GROUP} does not cover the {len(tasks)} classification tasks in data/runs.db")
        decisions = decide_all(tasks, Rulebook.load(RULEBOOK), saved, args.max_spend)
    except Stop as exc:
        raise SystemExit(f"STOPPED: {exc}. No report written.") from None
    DECISIONS.write_text(json.dumps(decisions, indent=1, sort_keys=True) + "\n")
    rows = per_task(tasks, decisions, haiku, router)
    res = evaluate(rows)
    res.update(run_group=GROUP, jev_model=MODEL, jev_spend=sum(d["cost_usd"] for d in decisions.values()),
               per_task=rows)
    REPORT.with_suffix(".md").write_text(format_markdown(res))
    REPORT.with_suffix(".json").write_text(json.dumps(res, indent=1) + "\n")
    print(format_markdown(res))
    print(f"Jev spend ${res['jev_spend']:.4f} ({len(decisions) - len(saved)} new calls). Written: {REPORT}.md/.json")


if __name__ == "__main__":
    main()
