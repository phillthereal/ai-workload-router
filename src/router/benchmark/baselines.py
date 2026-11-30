"""Baselines that sink most routers: each model alone, a random router and two oracles.

`SingleModelPolicy` answers every task on one model with no routing cost, at the effort the
router's default rule sends that model (SINGLE_MODEL_EFFORT), so cached answers replay and the
arms stay comparable. Everything else here is a pure function over per-task numbers:

    Arm = {task_id: (cost_usd, quality)}

with `singles` mapping each model name (the frontier model included) to its Arm. Nothing
in this module does I/O; run_baselines.py loads the rows and writes the report.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from ..api import CONSENSUS_FIRST, CONSENSUS_LAST, Ctx, Result, _answer
from ..config import EFFORT_OFF, get_model
from .stats import bootstrap

Arm = dict[str, tuple[float, float]]

ALPHA = 0.01
"""99% ranges, the repo's convention for published comparisons."""

VERDICTS = ("dominated", "dominates", "cheaper-but-worse", "dearer-but-better")
"""The router's standing against one single model, judged on point estimates."""


SINGLE_MODEL_EFFORT: dict[str, Optional[str]] = {
    CONSENSUS_FIRST: EFFORT_OFF, CONSENSUS_LAST: EFFORT_OFF,
    # Opus 5.5 cannot run without thinking: Anthropic's thinking page (read 2026-11-25,
    # platform.claude.com/docs/en/build-with-claude/thinking) says it rejects thinking
    # {type: disabled} ("Thinking can't be turned off on these models"), and the models overview
    # lists it as "Adaptive (always on)", default effort medium. So it runs at its documented
    # default, sent explicitly: the adapter then raises max_tokens to 8,192 (thinking counts
    # against it). This arm is NOT like-for-like with the no-thinking Opus 4.8 arm.
    "claude-opus-5-5": "medium",
}
"""Effort each model gets when it answers alone: exactly what the default rule sends it.

The default rule's consensus calls Haiku 5.5 (CONSENSUS_FIRST) and Sonnet 5.5 (CONSENSUS_LAST)
with EFFORT_OFF; every other model gets no effort config. A model left thinking by default under
the 1,024-token cap would be handicapped, which would flatter the router.
"""

EFFORT_REASON = ("Each single model runs the way the router's default rule calls it: Claude Haiku 5.5 "
                 "and Claude Sonnet 5.5 with thinking off, the others (and Opus 4.8) with no effort "
                 "config, so no baseline is handicapped by thinking under the 1,024-token cap.")


def effort_note(thinking_arms: dict[str, str]) -> str:
    """The effort note for a report. `thinking_arms` maps each model that ran with a thinking effort
    (not None, not off) to that effort; with none it is EFFORT_REASON unchanged, so earlier reports
    reproduce byte for byte."""
    if not thinking_arms:
        return EFFORT_REASON
    arms = ", ".join(f"{m} (adaptive thinking, effort {e})" for m, e in sorted(thinking_arms.items()))
    return (EFFORT_REASON.replace("so no baseline is handicapped by thinking under the 1,024-token cap",
                                  "so those arms are not handicapped by thinking under the 1,024-token cap")
            + f" Exception: {arms} cannot be run without thinking, so it thinks, has an 8,192-token "
              "output ceiling and its cost includes thinking tokens. It is not like-for-like with the "
              "no-thinking arms, and truncated counts are not comparable across arms with different ceilings.")


def single_model_effort(model: str) -> Optional[str]:
    """The effort `model` is called with when it answers every task alone (None = send none)."""
    return SINGLE_MODEL_EFFORT.get(model)


def run_order(models: Sequence[str]) -> list[str]:
    """Cheapest list price first (output, then input), so a spend stop loses the least."""
    def price(m: str) -> tuple[float, float, str]:
        cfg = get_model(m)
        return cfg.cost_per_1m_output_tokens, cfg.cost_per_1m_input_tokens, m
    return sorted(models, key=price)


class SingleModelPolicy:
    """Baseline: answer every task on one fixed model, as FrontierOnlyPolicy does."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.effort = single_model_effort(model)
        self.name = f"single:{model}"

    def report_tags(self) -> list[str]:
        """No tags: a single-model run is a baseline."""
        return []

    def run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> Result:
        """Answer on `self.model` at its SINGLE_MODEL_EFFORT, with no routing cost."""
        return _answer(prompt, self.model, self.effort, ctx,
                       trace=[f"single-model baseline -> {self.model} (effort {self.effort})"])

    def before_run_group(self, run_group: str) -> None:
        """No-op: this policy has no per-run state."""
        pass


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def task_ids(singles: dict[str, Arm]) -> list[str]:
    """The task ids every arm answered, sorted. Raises if the arms cover different tasks."""
    sets = [set(arm) for arm in singles.values()]
    if not sets or any(s != sets[0] for s in sets):
        raise ValueError("every arm must cover the same tasks")
    return sorted(sets[0])


def totals(arm: Arm) -> tuple[float, float]:
    """(total cost, mean quality) of one arm."""
    return sum(c for c, _ in arm.values()), _mean([q for _, q in arm.values()])


# --- a. uniform random router -------------------------------------------------------------

def uniform_random_arm(singles: dict[str, Arm]) -> Arm:
    """Per task, the expected cost and quality of picking one model uniformly at random."""
    k = len(singles)
    return {t: (sum(a[t][0] for a in singles.values()) / k, sum(a[t][1] for a in singles.values()) / k)
            for t in task_ids(singles)}


def uniform_random(singles: dict[str, Arm]) -> tuple[float, float]:
    """Exact expected (total cost, mean quality) of a uniform random router. No sampling."""
    return totals(uniform_random_arm(singles))


# --- b. no-skill line ---------------------------------------------------------------------

@dataclass(frozen=True)
class HullPoint:
    """One single model as a point: total cost over the task set and mean quality."""

    model: str
    cost: float
    quality: float


@dataclass(frozen=True)
class Mix:
    """A coin toss: model `a` with probability p, model `b` with 1 - p."""

    a: str
    b: str
    p: float
    quality: float


def no_skill_hull(points: dict[str, tuple[float, float]]) -> list[HullPoint]:
    """Upper convex hull of (cost, quality) points, cheapest first, ending at the best model.

    Past the highest-quality model the hull only falls, and that model is cheaper than any
    point there, so the line stops at it.
    """
    pts = sorted((HullPoint(m, c, q) for m, (c, q) in points.items()),
                 key=lambda h: (h.cost, -h.quality, h.model))
    hull: list[HullPoint] = []
    for p in pts:
        if hull and p.cost == hull[-1].cost:
            continue  # same cost, lower or equal quality: never on the upper hull
        while len(hull) >= 2:
            o, a = hull[-2], hull[-1]
            cross = (a.cost - o.cost) * (p.quality - o.quality) - (a.quality - o.quality) * (p.cost - o.cost)
            if cross >= 0:
                hull.pop()
            else:
                break
        hull.append(p)
    best = max(range(len(hull)), key=lambda i: (hull[i].quality, -hull[i].cost))
    return hull[:best + 1]


def no_skill_line(hull: list[HullPoint], cost: float) -> Optional[Mix]:
    """The hull's quality at `cost` and the coin toss that reaches it.

    None when `cost` is below the cheapest model (no mix of models costs that little).
    Above the best model's cost the best model alone is the answer (p = 1).
    """
    if not hull or cost < hull[0].cost:
        return None
    if cost >= hull[-1].cost:
        top = hull[-1]
        return Mix(top.model, top.model, 1.0, top.quality)
    for a, b in zip(hull, hull[1:]):
        if a.cost <= cost <= b.cost:
            p = (b.cost - cost) / (b.cost - a.cost)
            return Mix(a.model, b.model, p, p * a.quality + (1 - p) * b.quality)
    raise AssertionError("unreachable: cost lies within the hull's range")


# --- c. router versus the no-skill line ---------------------------------------------------

def router_vs_no_skill(router: Arm, singles: dict[str, Arm]) -> Optional[dict[str, Any]]:
    """Router quality minus the same-cost coin toss, per task, with a 99% paired-bootstrap range.

    The two models and p are fixed from the full data; per task the mix's expected quality is
    p*qA + (1-p)*qB. None if the router is cheaper than every single model.
    """
    ids = task_ids({**singles, "_router": router})
    points = {m: totals(a) for m, a in singles.items()}
    hull = no_skill_hull(points)
    router_cost, router_q = totals(router)
    mix = no_skill_line(hull, router_cost)
    if mix is None:
        return None
    a, b = singles[mix.a], singles[mix.b]
    pairs = [(router[t][1], mix.p * a[t][1] + (1 - mix.p) * b[t][1]) for t in ids]
    diff, lo, hi = bootstrap(pairs, lambda ps: _mean([r - m for r, m in ps]), alpha=ALPHA)
    return {"a": mix.a, "b": mix.b, "p": mix.p, "a_cost": points[mix.a][0], "b_cost": points[mix.b][0],
            "router_cost": router_cost, "router_quality": router_q, "mix_quality": mix.quality,
            "diff": diff, "lo": lo, "hi": hi, "quality_call": quality_call(lo, hi), "n": len(ids)}


# --- d, e. oracles ------------------------------------------------------------------------

def _cheapest(cands: list[tuple[float, str]]) -> str:
    return min(cands)[1]  # by cost, then model name, so ties are deterministic


def _oracle(singles: dict[str, Arm], pick: Any) -> dict[str, Any]:
    arm: Arm = {}
    chosen: dict[str, str] = {}
    for t in task_ids(singles):
        m = pick(t)
        chosen[t] = m
        arm[t] = singles[m][t]
    cost, quality = totals(arm)
    return {"arm": arm, "chosen": chosen, "cost": cost, "quality": quality,
            "wins": dict(sorted(Counter(chosen.values()).items()))}


def oracle_match_frontier(singles: dict[str, Arm], frontier: str) -> dict[str, Any]:
    """Per task, the cheapest model scoring at least the frontier's score (the frontier always qualifies)."""
    def pick(t: str) -> str:
        floor = singles[frontier][t][1]
        return _cheapest([(a[t][0], m) for m, a in singles.items() if a[t][1] >= floor])
    return _oracle(singles, pick)


def oracle_best_answer(singles: dict[str, Arm]) -> dict[str, Any]:
    """Per task, the highest score any model got, cheapest among ties."""
    def pick(t: str) -> str:
        best = max(a[t][1] for a in singles.values())
        return _cheapest([(a[t][0], m) for m, a in singles.items() if a[t][1] == best])
    return _oracle(singles, pick)


# --- f. router versus each single model ---------------------------------------------------

QUALITY_CALLS = ("router-better", "single-better", "not-separable")
"""What the 99% range of (router minus other) quality allows us to say. Sentences use only this."""


def quality_call(lo: float, hi: float) -> str:
    """router-better if the whole 99% range is above 0, single-better if below, else not-separable."""
    if lo > 0:
        return "router-better"
    if hi < 0:
        return "single-better"
    return "not-separable"


def verdict(router_cost: float, router_q: float, cost: float, q: float) -> str:
    """The router's standing against one model, on point estimates (ties count against the router)."""
    if q >= router_q and cost <= router_cost:
        return "dominated"
    if router_q >= q and router_cost <= cost:
        return "dominates"
    if router_cost < cost:
        return "cheaper-but-worse"
    return "dearer-but-better"


def versus_single(router: Arm, singles: dict[str, Arm]) -> dict[str, Any]:
    """Router minus each model: quality (mean, 99% range) and net cost, plus a verdict.

    Also names the best single model at the router's price: the highest-quality model
    whose total cost is no more than the router's (None if none is that cheap).
    """
    ids = task_ids({**singles, "_router": router})
    router_cost, router_q = totals(router)
    rows: dict[str, dict[str, Any]] = {}
    for m, arm in singles.items():
        cost, q = totals(arm)
        pairs = [(router[t][1], arm[t][1]) for t in ids]
        diff, lo, hi = bootstrap(pairs, lambda ps: _mean([r - s for r, s in ps]), alpha=ALPHA)
        rows[m] = {"cost": cost, "quality": q, "quality_diff": diff, "lo": lo, "hi": hi,
                   "cost_diff": router_cost - cost, "verdict": verdict(router_cost, router_q, cost, q),
                   "quality_call": quality_call(lo, hi)}
    affordable = [(r["quality"], -r["cost"], m) for m, r in rows.items() if r["cost"] <= router_cost]
    best = max(affordable)[2] if affordable else None
    return {"router_cost": router_cost, "router_quality": router_q, "models": rows,
            "best_at_router_price": best, "n": len(ids)}


# --- the generated "What this shows" paragraph ---------------------------------------------

def _versus(r: dict[str, Any], other: str) -> str:
    diff = r["diff"] if "diff" in r else r["quality_diff"]
    return f"router minus {other}: {diff:+.3f}, 99% range {r['lo']:+.3f} to {r['hi']:+.3f}"


def what_this_shows(vs: dict[str, Any], no_skill: Optional[dict[str, Any]],
                    names: dict[str, str]) -> str:
    """Sentences from fixed templates, driven only by quality_call (the 99% ranges), never hand-written.

    The router is called better or worse than a model only when the whole 99% range of the quality
    difference is on one side of 0; otherwise the sentence says the two cannot be told apart.
    """
    def name(m: str) -> str:
        return names.get(m, m)

    out: list[str] = []
    rq, rc, n = vs["router_quality"], vs["router_cost"], vs["n"]
    models = vs["models"]
    cheap = [m for m, r in models.items() if r["cost"] <= rc]
    for m in cheap:
        r = models[m]
        cost_words = "cost less" if r["cost"] < rc else "cost the same"
        if r["quality_call"] == "single-better":
            out.append(f"{name(m)} alone {cost_words} (${r['cost']:.4f} vs ${rc:.4f}) and scored higher "
                       f"({r['quality']:.3f} vs {rq:.3f}; {_versus(r, name(m))}): the router does not beat it.")
        elif r["quality_call"] == "not-separable":
            out.append(f"{name(m)} alone {cost_words} (${r['cost']:.4f} vs ${rc:.4f}) and its quality cannot be "
                       f"told apart from the router's on these {n} tasks ({_versus(r, name(m))}).")
    if not cheap:
        out.append(f"No single model costs as little as the router (${rc:.4f}).")
    elif all(models[m]["quality_call"] == "router-better" for m in cheap):
        out.append("No single model was at least as good as the router at the same or lower cost: every one "
                   "that costs no more scored lower, with the 99% range of the difference entirely above 0.")
    dear = [m for m in models if m not in cheap]
    if dear:
        m = max(dear, key=lambda x: (models[x]["quality"], -models[x]["cost"]))
        r = models[m]
        call = {"router-better": "the router scored higher",
                "single-better": f"{name(m)} scored higher",
                "not-separable": "their quality cannot be told apart"}[r["quality_call"]]
        out.append(f"{name(m)}, the best-scoring model that costs more than the router (${r['cost']:.4f} vs "
                   f"${rc:.4f}): {call} ({r['quality']:.3f} vs {rq:.3f}; {_versus(r, name(m))}).")
    if no_skill is None:
        out.append("The router is cheaper than every single model, so no coin toss between models matches its cost.")
        return " ".join(out)
    ns = no_skill
    call = {"router-better": "the router scored higher",
            "single-better": "the router scored lower",
            "not-separable": "their quality cannot be told apart"}[ns["quality_call"]]
    if ns["a"] == ns["b"]:
        out.append(f"No coin toss is needed against the no-skill line: {name(ns['a'])} alone, the best single "
                   f"model on quality, is cheaper than the router (${ns['a_cost']:.4f} vs ${rc:.4f}); "
                   f"{call} ({ns['mix_quality']:.3f} vs {rq:.3f}; {_versus(ns, name(ns['a']))}).")
    else:
        out.append(f"At the same cost, a coin toss between {name(ns['a'])} and {name(ns['b'])} scores "
                   f"{ns['mix_quality']:.3f} against the router's {rq:.3f}: {call} "
                   f"({_versus(ns, 'the coin toss')}).")
    return " ".join(out)
