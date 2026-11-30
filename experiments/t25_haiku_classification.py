#!/usr/bin/env python3
"""T25: does "the mix" (Haiku 5.5 alone on classification and reasoning) beat the default rule on cost
without losing quality? The plan is fixed in docs/HAIKU_CLASSIFICATION_TEST.md before any run.

Two arms over one task file, logged under ONE run group:
  (a) the default rule (strategy `router`) on every task;
  (b) Claude Haiku 5.5 alone, thinking off (strategy `single:claude-haiku-5-5`), on the
      classification and reasoning tasks only (T25), or on the types named by --mix-types
      (T26: `--mix-types classification`, plan in docs/HAIKU_CLASSIFICATION_ONLY_TEST.md).
The mix is assembled from (b) on those tasks and from (a)'s own rows on all the others.

    python experiments/t25_haiku_classification.py --tasks data/public/benchmark/tasks_public_fresh5.json --estimate
    python experiments/t25_haiku_classification.py --tasks ... --max-spend 0.80
    python experiments/t25_haiku_classification.py --tasks ... --from-run-group GROUP

--estimate makes no provider call. A run needs --max-spend, --estimate, --from-run-group or
AWR_FORCE_MOCK=1. A mock or simulated run only writes `haiku_classification_test_simulated_*`.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from router import db  # noqa: E402
from router.adapters import SpendMeter, get_adapter  # noqa: E402
from router.adapters.cache import load_cached  # noqa: E402
from router.api import ProviderError, Router, default_policy  # noqa: E402
from router.benchmark import baselines as bl  # noqa: E402
from router.benchmark import guards  # noqa: E402
from router.benchmark.guards import RunStopped, _spend_cap  # noqa: E402
from router.benchmark.stats import bootstrap  # noqa: E402
from router.benchmark.tasks import load_tasks  # noqa: E402
from router.config import DEFAULT_ROSTER, ROSTERS, get_model  # noqa: E402
from router.lookup import public_lookup  # noqa: E402
from router.scoring import JudgeError, score  # noqa: E402
from router.secrets import force_mock  # noqa: E402
from run_benchmark import _tasks_tag  # noqa: E402

DATA_DIR = ROOT / "data"
HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"
PROMPT_VERSION = "v2"  # run_benchmark's _PV
DEFAULT_MIX_TYPES = ("classification", "reasoning")  # T25; T26 passes --mix-types classification
MIX_TYPES: tuple[str, ...] = DEFAULT_MIX_TYPES  # set once from --mix-types before anything runs
COST_RATIO_MAX = 0.5  # pass rule: the mix costs at most this share of the router (T25; T26 passes --cost-bar 0.6)
MARGIN = -0.03  # pass rule: the low end of the 99% range of (mix - router) must be above this
ALPHA = 0.01
OUTPUT_CAP = 1024  # an answer that used all of it was most likely cut off
ROUTER_COST_PER_300 = 0.25  # earlier runs on sibling sets (answers plus routing)
JUDGE_CALL_USD = 0.0045  # earlier runs on sibling sets
HAIKU_ASSUMED_OUT_TOKENS = 300


# --- pure logic ---------------------------------------------------------------------------

def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def index_rows(rows: list[dict], strategy: str) -> dict[str, dict]:
    """The `strategy` rows as {task_id: row}; raises on a duplicate task or a NULL score."""
    out: dict[str, dict] = {}
    for r in rows:
        if r["strategy"] != strategy:
            continue
        if r["task_id"] in out:
            raise ValueError(f"duplicate {strategy} row for task {r['task_id']}")
        if r["quality_score"] is None:
            raise ValueError(f"NULL quality score ({strategy}, task {r['task_id']})")
        out[r["task_id"]] = r
    return out


def _net(row: dict) -> float:
    return row["cost_usd"] + (row.get("routing_cost_usd") or 0.0)


def assemble(tasks: list[dict], router_rows: dict[str, dict], haiku_rows: dict[str, dict]) -> list[dict]:
    """One dict per task, aligned by task id: router and mix cost, quality and cut-off flags.

    Mix tasks (classification, reasoning by the file's `task_type`) take Haiku's row; every other
    task takes the router's own row, so it ties. Raises on a missing, duplicate or extra task.
    """
    ids = [t["id"] for t in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate task id in the task file")
    mix_ids = {t["id"] for t in tasks if t["task_type"] in MIX_TYPES}
    if set(router_rows) != set(ids):
        raise ValueError(f"router rows cover {len(router_rows)} tasks, the file has {len(ids)}")
    if set(haiku_rows) != mix_ids:
        raise ValueError(f"Haiku rows cover {len(haiku_rows)} tasks, expected the {len(mix_ids)} "
                         f"{'/'.join(MIX_TYPES)} tasks")
    out = []
    for t in tasks:
        r = router_rows[t["id"]]
        m = haiku_rows.get(t["id"], r)
        out.append({"id": t["id"], "task_type": t["task_type"], "mix_arm": t["id"] in mix_ids,
                    "router_cost": _net(r), "router_quality": r["quality_score"],
                    "router_truncated": r["output_tokens"] >= OUTPUT_CAP,
                    "mix_cost": _net(m), "mix_quality": m["quality_score"],
                    "mix_truncated": m["output_tokens"] >= OUTPUT_CAP})
    return out


def pass_rule(router_cost: float, mix_cost: float, diff_lo: float) -> dict[str, Any]:
    """The plan's rule, from the numbers: cheap enough AND the low end of the range above -0.03."""
    cheap = mix_cost <= COST_RATIO_MAX * router_cost
    within = diff_lo > MARGIN
    return {"cost_ok": cheap, "cost_ratio": mix_cost / router_cost if router_cost else math.inf,
            "margin_ok": within, "diff_low_end": diff_lo,
            "verdict": "holds up" if cheap and within else "does not hold up"}


def _group(per_task: list[dict]) -> dict[str, Any]:
    diffs = [p["mix_quality"] - p["router_quality"] for p in per_task]
    point, lo, hi = bootstrap(diffs, _mean, alpha=ALPHA)
    return {"n": len(per_task),
            "router_cost": sum(p["router_cost"] for p in per_task),
            "mix_cost": sum(p["mix_cost"] for p in per_task),
            "router_quality": _mean([p["router_quality"] for p in per_task]),
            "mix_quality": _mean([p["mix_quality"] for p in per_task]),
            "diff": point, "diff_lo": lo, "diff_hi": hi}


def evaluate(per_task: list[dict]) -> dict[str, Any]:
    """Overall, per-type and classification/reasoning results plus the pass rule."""
    overall = _group(per_task)
    by_type = {ty: _group([p for p in per_task if p["task_type"] == ty])
               for ty in sorted({p["task_type"] for p in per_task})}
    return {"overall": overall, "by_type": by_type,
            "pass_rule": pass_rule(overall["router_cost"], overall["mix_cost"], overall["diff_lo"]),
            "truncated": {"router_all": sum(p["router_truncated"] for p in per_task),
                          "router_on_mix_tasks": sum(p["router_truncated"] for p in per_task if p["mix_arm"]),
                          "haiku": sum(p["mix_truncated"] for p in per_task if p["mix_arm"]),
                          "mix": sum(p["mix_truncated"] for p in per_task)}}


# --- report -------------------------------------------------------------------------------

def _usd(x: float) -> str:
    return f"${x:.4f}"


def format_markdown(res: dict[str, Any], status: str, run_group: str, tasks_path: str) -> str:
    o, pr, tr = res["overall"], res["pass_rule"], res["truncated"]
    n_mix = sum(g["n"] for ty, g in res["by_type"].items() if ty in MIX_TYPES)
    lines = []
    if status != "LIVE":
        lines += ["> **SIMULATED**: a mock or simulated answer is in this run, so these numbers say nothing "
                  "about the real models.", ""]
    lines += [
        "# Haiku-for-classification test (T25)" if MIX_TYPES == DEFAULT_MIX_TYPES else f"# Haiku alone on {', '.join(MIX_TYPES)} only (T26)", "",
        f"Status: {status}", f"Haiku alone answers: {', '.join(MIX_TYPES)}", f"Run group: `{run_group}`", f"Tasks: `{tasks_path}` ({o['n']} tasks)",
        "Plan: `docs/HAIKU_CLASSIFICATION_TEST.md` (T25) or `docs/HAIKU_CLASSIFICATION_ONLY_TEST.md` (T26). Costs are list prices; the router's include routing cost.", "",
        "## Totals", "",
        f"- Router (default rule, all {o['n']} tasks): {_usd(o['router_cost'])}, mean quality {o['router_quality']:.3f}",
        f"- Mix: {_usd(o['mix_cost'])}, mean quality {o['mix_quality']:.3f}",
        f"- Mix cost as a share of the router's: {pr['cost_ratio']:.1%}", "",
        "## Quality difference (mix minus router, 99% paired-bootstrap range over tasks)", "",
        "| Tasks | n | Difference | 99% range |", "|---|---|---|---|",
        f"| All | {o['n']} | {o['diff']:+.4f} | [{o['diff_lo']:+.4f}, {o['diff_hi']:+.4f}] |"]
    for ty in MIX_TYPES:
        g = res["by_type"].get(ty)
        if g:
            lines.append(f"| {ty} | {g['n']} | {g['diff']:+.4f} | [{g['diff_lo']:+.4f}, {g['diff_hi']:+.4f}] |")
    lines += ["", "## Pass rule (fixed in the plan)", "",
              f"- Mix costs at most {COST_RATIO_MAX:.0%} of the router: **{pr['cost_ok']}** ({pr['cost_ratio']:.1%})",
              f"- Low end of the 99% range is above {MARGIN}: **{pr['margin_ok']}** ({pr['diff_low_end']:+.4f})",
              f"- Verdict: **{pr['verdict']}**", "",
              "## Answers at the 1,024-token limit", "",
              f"- Router, all tasks: {tr['router_all']} (on the {n_mix} tasks Haiku answers in the mix: {tr['router_on_mix_tasks']})",
              f"- Haiku alone, on those tasks: {tr['haiku']}",
              f"- Mix, all tasks: {tr['mix']}", "",
              "## Per type", "",
              "| Type | n | Quality router | Quality mix | Cost router | Cost mix |", "|---|---|---|---|---|---|"]
    for ty, g in res["by_type"].items():
        lines.append(f"| {ty} | {g['n']} | {g['router_quality']:.3f} | {g['mix_quality']:.3f} | "
                     f"{_usd(g['router_cost'])} | {_usd(g['mix_cost'])} |")
    lines += ["", "Every type Haiku does not answer uses the router's own rows in both columns, so it ties.", ""]
    return "\n".join(lines)


def output_paths(tasks: str, live: bool, data_dir: Optional[Path] = None) -> dict[str, Path]:
    """`.md` and `.json` paths. Only a live run may write the unsimulated names."""
    tag = _tasks_tag(tasks)
    only = "" if MIX_TYPES == DEFAULT_MIX_TYPES else "_" + "_".join(MIX_TYPES) + "_only"
    stem = "haiku_classification_test" + only + ("" if live else "_simulated") + (f"_{tag}" if tag else "")
    base = data_dir or DATA_DIR
    return {"md": base / f"{stem}.md", "json": base / f"{stem}.json"}


def build_report(tasks: list[dict], router_rows: dict[str, dict], haiku_rows: dict[str, dict],
                 run_group: str, strict_scored: bool) -> dict[str, Any]:
    per_task = assemble(tasks, router_rows, haiku_rows)
    simulated = (not strict_scored
                 or any(r["simulated"] for r in (*router_rows.values(), *haiku_rows.values())))
    res = evaluate(per_task)
    res.update(status="SIMULATED" if simulated else "LIVE", run_group=run_group, per_task=per_task)
    return res


def write_outputs(res: dict[str, Any], tasks_path: str, data_dir: Optional[Path] = None) -> dict[str, Path]:
    paths = output_paths(tasks_path, res["status"] == "LIVE", data_dir)
    paths["md"].parent.mkdir(parents=True, exist_ok=True)
    paths["md"].write_text(format_markdown(res, res["status"], res["run_group"], tasks_path))
    paths["json"].write_text(json.dumps(res, indent=1) + "\n")
    return paths


# --- estimate (reads files only; get_adapter is never called) -----------------------------

def estimate(tasks: list[dict]) -> list[str]:
    mix = [t for t in tasks if t["task_type"] in MIX_TYPES]
    haiku = get_model(HAIKU)
    effort = bl.single_model_effort(HAIKU)
    cached = real = worst = 0.0
    for t in mix:
        if load_cached(HAIKU, t["prompt"], effort) is not None:
            cached += 1
            continue
        in_tok = math.ceil(len(t["prompt"]) / 3)
        real += haiku.cost_for_tokens(in_tok, HAIKU_ASSUMED_OUT_TOKENS)
        worst += haiku.cost_for_tokens(in_tok, OUTPUT_CAP)
    router = ROUTER_COST_PER_300 * len(tasks) / 300
    judges = sum(t.get("scoring") == "rubric_judge" for t in tasks)
    judge = judges * JUDGE_CALL_USD
    total = router + judge + real
    return [
        f"Estimate for {len(tasks)} tasks. No provider call was made.",
        f"Arm (a), default rule on all {len(tasks)} tasks: answers cannot be looked up in the cache ahead of "
        f"time (its calls depend on the classifier), so all are priced as new.",
        f"  router answers + routing: about ${router:.4f} ({ROUTER_COST_PER_300} per 300 tasks, earlier runs on sibling sets)",
        f"  judge: {judges} calls x ${JUDGE_CALL_USD} = ${judge:.4f}",
        f"Arm (b), Haiku 5.5 alone, thinking off, on {len(mix)} {'/'.join(MIX_TYPES)} tasks: "
        f"{int(cached)} cached, {len(mix) - int(cached)} uncached",
        f"  list price, prompt chars/3 input tokens and {HAIKU_ASSUMED_OUT_TOKENS} assumed output tokens "
        f"per answer: ${real:.4f} (worst case at {OUTPUT_CAP} output tokens: ${worst:.4f})",
        f"TOTAL realistic: ${total:.4f} (excludes the five preflight calls, a few cents at most)",
    ]


# --- the run ------------------------------------------------------------------------------

def _checker(model: Optional[str]) -> Callable[[Any], None]:
    def check(result: Any) -> None:
        guards._check_real(result)
        if model and result.model != model:
            raise RunStopped(f"{model} was asked but {result.model} answered")
    return check


def _log(run_group: str, strategy: str, task: dict, result: Any, quality: float) -> dict:
    resp = result.response
    db.log_run(
        run_group=run_group, strategy=strategy, task_id=task["id"],
        # TRUE task labels, as run_benchmark logs them
        task_type=task["task_type"], difficulty=task["difficulty"], model=result.model,
        input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
        cost_usd=result.answer_cost_usd, latency_ms=result.latency_ms or resp.latency_ms,
        quality_score=quality, success=resp.success, simulated=resp.simulated,
        response_text=resp.text, effort=resp.effort, roster=DEFAULT_ROSTER,
        routing_cost_usd=result.routing_cost_usd, classifier_agreed=result.classifier_agreed,
    )
    return {"cost_usd": result.answer_cost_usd, "routing_cost_usd": result.routing_cost_usd,
            "quality_score": quality, "output_tokens": resp.output_tokens,
            "simulated": resp.simulated}


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tasks", required=True, help="Task file, e.g. data/public/benchmark/tasks_public_fresh5.json.")
    p.add_argument("--workers", type=int, default=1, help="Answer this many tasks at a time.")
    p.add_argument("--max-spend", type=_spend_cap, default=None, metavar="USD",
                   help="Live run, one cap for the whole process (both arms). Stops before spend passes USD, "
                        "on a simulated answer, classifier fallback, judge failure or provider error.")
    p.add_argument("--mix-types", nargs="+", default=list(DEFAULT_MIX_TYPES), metavar="TYPE",
                   choices=("classification", "reasoning", "extraction", "short_generation"),
                   help="Task types Haiku answers alone in the mix (default: classification reasoning). "
                        "A non-default choice is named in the report and its file name.")
    p.add_argument("--cost-bar", type=float, default=COST_RATIO_MAX, metavar="SHARE",
                   help="Pass rule: the mix may cost at most this share of the router (default 0.5, the T25 plan; "
                        "the T26 plan fixes 0.6). Set from the plan, before the run.")
    p.add_argument("--estimate", action="store_true", help="Make no provider call; print an estimate.")
    p.add_argument("--from-run-group", default=None, metavar="GROUP",
                   help="No model call, nothing logged: rebuild the report from GROUP's rows in data/runs.db.")
    return p


def main(argv: Optional[list[str]] = None) -> None:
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
    global MIX_TYPES, COST_RATIO_MAX
    if not 0 < args.cost_bar <= 1:
        parser.error("--cost-bar must be above 0 and at most 1")
    COST_RATIO_MAX = args.cost_bar
    MIX_TYPES = tuple(dict.fromkeys(args.mix_types))
    tasks = load_tasks(args.tasks)

    if args.estimate:
        print("\n".join(estimate(tasks)))
        return
    if args.from_run_group:
        rows = db.fetch_runs(args.from_run_group)
        try:
            res = build_report(tasks, index_rows(rows, "router"),
                               index_rows(rows, f"single:{HAIKU}"), args.from_run_group, strict_scored=True)
        except ValueError as exc:
            raise SystemExit(f"run group {args.from_run_group}: {exc}") from None
        _finish(res, args.tasks, "rebuilt from data/runs.db, no model call")
        return

    db.init_db()
    run_group = f"{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"
    capped = args.max_spend is not None
    if capped:
        roster = ROSTERS[DEFAULT_ROSTER]
        extra = [m for m in (HAIKU, SONNET) if m not in (roster.budget, roster.mid, roster.frontier)]
        guards._preflight(DEFAULT_ROSTER, extra_models=extra, adapter_factory=get_adapter)
    # Same construction as run_benchmark._build_policy for a default run: the lookup never sees these tasks.
    policy_a = default_policy(PROMPT_VERSION, public_lookup(t["prompt"] for t in tasks))
    policy_b = bl.SingleModelPolicy(HAIKU)
    mix_tasks = [t for t in tasks if t["task_type"] in MIX_TYPES]
    rows: dict[str, dict[str, dict]] = {}
    # One spend cap: SpendMeter is a process-wide counter and each _run_tasks call checks it against the
    # same args.max_spend before every batch, so arm (b) only gets what arm (a) left.
    for policy, arm_tasks, checker in ((policy_a, tasks, _checker(None)),
                                       (policy_b, mix_tasks, _checker(HAIKU))):
        router = Router(policy, roster_name=DEFAULT_ROSTER, allow_mock_fallback=not capped)
        router.before_run_group(run_group)
        rows[policy.name] = {}
        for task, result, quality in guards._run_tasks(router, arm_tasks, args.workers, args.max_spend,
                                                       scorer=score, checker=checker):
            rows[policy.name][task["id"]] = _log(run_group, policy.name, task, result, quality)
        print(f"{policy.name}: {len(rows[policy.name])} tasks done, real spend so far ${SpendMeter.usd:.4f}")
    res = build_report(tasks, rows[policy_a.name], rows[policy_b.name], run_group, strict_scored=capped)
    _finish(res, args.tasks, f"Real spend ${SpendMeter.usd:.4f}")


def _finish(res: dict[str, Any], tasks_path: str, note: str) -> None:
    paths = write_outputs(res, tasks_path)
    pr = res["pass_rule"]
    print(f"\n{res['status']}: the mix {pr['verdict']} (cost share {pr['cost_ratio']:.1%}, "
          f"low end {pr['diff_low_end']:+.4f}).")
    print(f"Written: {paths['md']}, {paths['json']}")
    print(f"Run group {res['run_group']}. {note}")
    if res["status"] != "LIVE":
        print("NOTE: simulated, so only `_simulated_` filenames were written.")


if __name__ == "__main__":
    main()
