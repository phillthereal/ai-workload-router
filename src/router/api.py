"""
Usable router entry point: ``Router(policy).complete(prompt) -> Result``.

Every routing strategy (frontier-only, rules, learned, cascade) implements the
same one-method ``Policy`` protocol, so the benchmark and a real caller drive
them identically. Policies WRAP the existing logic (classify_task, route_task,
learned.evaluate, run_cascade); they do not reimplement it.

FAILOVER SEAM. All provider calls a policy makes go through ``Ctx.call``.
``Router(allow_mock_fallback=False)`` (the default for real callers) asks
``get_adapter`` for the unwrapped real adapter, so a provider failure surfaces
as an exception / ``Response(success=False)`` instead of being silently turned
into a simulated mock answer. ``Ctx.call`` then retries on the next tier up the
roster ladder (budget -> mid -> frontier), records each hop in the trace, and
raises ``ProviderError`` only if the frontier tier fails too. The benchmark
passes ``allow_mock_fallback=True``, which keeps the historical offline
behaviour (the mock fallback lives in ``get_adapter``, so no failover fires).
AWR_FORCE_MOCK always yields mock answers, flagged ``Result.simulated``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol, Union

from . import db, gates, learned
from .adapters import get_adapter
from .adapters.base import Response
from .cascade import run_cascade
from .classifier import Classification, classify_task
from .config import EFFORT_OFF, MODEL_TIER, TIER_ORDER, get_model, get_roster
from .governors import BudgetPolicy, ShadowPolicy  # noqa: F401  (re-exported)
from .jury import JuryPolicy  # noqa: F401  (re-exported)
from .lookup import Lookup, shared_lookup
from .router import route_task
from .scoring import committed_answer, final_answer
from .untrusted import DEFAULT_PROMPT_VERSION, check_version


CONSENSUS_FIRST = "claude-haiku-5-5"
"""Answers beside the roster's mid model in RulesPolicy._consensus."""
CONSENSUS_LAST = "claude-sonnet-5-5"
"""Decides when the cheaper models in RulesPolicy._consensus cannot agree."""
ANSWER_ONLY = "\nReply with only that final line, with no explanation."
"""Added to extraction prompts in _consensus: a passage answer needs no working."""
FINAL_LINE = "\nEnd with one line of the form 'Answer: <your final answer>'."
"""Added by RulesPolicy.run to consensus prompts that lack an `Answer:` line, so agreement can be checked."""
DEFAULT_CEILING = 1024
"""Output-token ceiling the adapters use when no max_tokens is passed and thinking is off."""
RETRY_MAX_TOKENS = 4096
"""Ceiling for the one retry of a cut-off answer (Router(retry_truncated=True), off by default)."""
HARD_VOTE_MODEL = "gpt-4o-mini"
"""The third vote the opt-in hard vote was designed and tested with (the cross_vendor budget model)."""


def _cut_off(model: str, response: Response, effort: Optional[str], max_tokens: Optional[int]) -> bool:
    """True if `response` stopped at the default 1,024-token ceiling.

    OpenAI-compatible adapters (DeepSeek, GPT-4o mini) never set `truncated`, and cache files
    from before the flag existed lack it, so reaching the ceiling in output tokens also counts.
    Only the default ceiling qualifies: a caller-chosen max_tokens, or an Anthropic call with
    thinking on (8,192-token ceiling), is left alone.
    """
    if max_tokens is not None:
        return False
    if get_model(model).provider == "anthropic" and effort not in (None, EFFORT_OFF):
        return False
    return response.truncated or response.output_tokens >= DEFAULT_CEILING


@dataclass
class ShadowPlan:
    """What RulesPolicy.run would do for a prompt, worked out without any model call."""

    task_type: str
    difficulty: str
    would_call: list[str]
    """Models run would call in the best case (cheap models agree), in order."""
    would_keep: str
    """Whose answer run would return in that best case."""
    consensus: bool = False
    """True when run would take the _consensus branch (it adds its own prompt suffixes there)."""


class ProviderError(RuntimeError):
    """Every tier (including the frontier) failed to answer."""


@dataclass
class Result:
    """What a routed request returns: the answer, who gave it, what it cost and why."""

    text: str
    model: str
    answer_cost_usd: float
    routing_cost_usd: float
    simulated: bool
    trace: list[str] = field(default_factory=list)
    """Why each choice was made, in order (routing reason, failovers, ...)."""
    response: Optional[Response] = None
    effort: Optional[str] = None
    classifier_agreed: Optional[bool] = None
    classifier_fell_back: bool = False
    """The classifying model failed, so the free heuristic picked the route."""
    degraded: bool = False
    """True when the classifier fell back to the heuristic or any provider failover happened on this request."""
    verifier_scores: Optional[list[float]] = None
    learned_evidence: Optional[dict] = None
    task_type: Optional[str] = None
    difficulty: Optional[str] = None
    latency_ms: float = 0.0
    """Summed latency of every provider call the policy made (set by Router.complete)."""
    request_id: Optional[str] = None
    """Set when the Router logs live traffic (log_to); pass to Router.feedback."""
    shadow: Optional[dict[str, Any]] = None
    """Shadow mode only (ShadowComparePolicy): what the router WOULD have called and its
    estimated cost next to the frontier's real cost. None for every other policy."""

    @property
    def total_cost_usd(self) -> float:
        """Answer plus routing overhead, in USD."""
        return self.answer_cost_usd + self.routing_cost_usd


def jev_log_fields(result: Result) -> dict:
    """Run-log columns for a Jev-routed result; empty (so NULLs) for any other policy."""
    if not hasattr(result, "jev_confidence"):
        return {}
    return {"jev_confidence": getattr(result, "jev_confidence", None),
            "jev_escalated": getattr(result, "escalated", None)}


class Ctx:
    """What a policy may use: roster, effort policy, and the failover-aware call."""

    def __init__(self, router: "Router") -> None:
        self.router = router
        self.roster_name = router.roster.name
        self.roster = router.roster
        self.effort_policy = router.effort_policy
        self.events: list[str] = []
        self.latency_ms = 0.0  # sum of all successful call latencies
        self.discarded_usd = 0.0
        """Cost of cut-off answers replaced by a retry (Router(retry_truncated=True)); Router.complete charges it."""

    def call(
        self, model: str, prompt: str, effort: Optional[str] = None,
        max_tokens: Optional[int] = None,
    ) -> Response:
        """Complete `prompt` on `model`; on provider failure climb the ladder.

        The returned Response's `.model` is the model that actually answered.
        """
        candidates = [model]
        if not self.router.allow_mock_fallback:
            tier = MODEL_TIER.get(model, "budget")
            above = TIER_ORDER[TIER_ORDER.index(tier) + 1:]
            candidates += [self.roster.model_for_tier(t) for t in above
                           if TIER_ORDER.index(t) <= TIER_ORDER.index(self.router.max_tier)]
        last_error = "unknown"
        for i, m in enumerate(candidates):
            # Per candidate: a failover hop to Opus must not inherit Kimi's default.
            want = effort if effort is not None else get_model(m).default_effort
            use_effort = want if gates.effort_supported(m, want) else None
            try:
                # use_cache only passed when off, so 2-arg get_adapter stubs keep working
                extra = {} if self.router.use_cache else {"use_cache": False}
                response = get_adapter(
                    m, self.router.allow_mock_fallback, **extra
                ).complete(
                    prompt, effort=use_effort, max_tokens=max_tokens
                )
                if response.success:
                    self.latency_ms += response.latency_ms
                    if i:
                        self.events.append(f"failover: answered by {m}")
                    if self.router.retry_truncated and _cut_off(m, response, use_effort, max_tokens):
                        response = self._retry(m, prompt, use_effort, response, extra)
                    return response
                last_error = response.error or "unsuccessful response (error/refusal)"
            except Exception as exc:  # noqa: BLE001 - any provider/adapter failure
                # Type name only: exception text can embed raw provider
                # responses (account ids), and the trace reaches API callers.
                last_error = type(exc).__name__
            self.events.append(f"provider error on {m} ({last_error})")
        raise ProviderError(f"all tiers failed, last error: {last_error}")

    def _retry(self, model: str, prompt: str, effort: Optional[str], first: Response,
               extra: dict[str, Any]) -> Response:
        """Ask `model` once more at RETRY_MAX_TOKENS; on a real answer, keep it and charge the cut-off one.

        A retry that raises or comes back unsuccessful never replaces the cut-off answer: that
        answer is returned, nothing extra is charged, and the trace says "provider error", which
        stops a capped benchmark run as any other provider failure does. A simulated retry (the
        offline mock fallback of an uncapped run) never replaces a real cut-off answer either: the
        real answer is kept, nothing extra is charged, and the trace says so.
        """
        try:
            second = get_adapter(model, self.router.allow_mock_fallback, **extra).complete(
                prompt, effort=effort, max_tokens=RETRY_MAX_TOKENS)
        except Exception as exc:  # noqa: BLE001 - type name only, as in call()
            self.events.append(f"provider error on {model} ({type(exc).__name__}, retry): kept the cut-off answer")
            return first
        if not second.success:
            self.events.append(f"provider error on {model} (retry): kept the cut-off answer")
            return first
        if second.simulated and not first.simulated:
            self.events.append(f"retry on {model} was simulated: kept the real cut-off answer")
            return first
        self.latency_ms += second.latency_ms
        self.discarded_usd += self.cost(first)
        again = second.truncated or second.output_tokens >= RETRY_MAX_TOKENS
        self.events.append(
            f"retry: {model} cut off at {DEFAULT_CEILING} tokens, asked again at {RETRY_MAX_TOKENS}: "
            + ("Answer: line" if "Answer:" in (second.text or "") else "no Answer: line")
            + (", cut off again" if again else ""))
        return second

    def cost(self, response: Response) -> float:
        """USD cost of `response`, priced on the model that actually answered."""
        return get_model(response.model).cost_for_tokens(
            response.input_tokens, response.output_tokens
        )


class Policy(Protocol):
    """One routing strategy. Router drives every policy through these three methods."""

    name: str
    """Strategy name used for run logging (db `strategy`) and reports."""

    def run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> Result:
        """Answer `prompt` (also in task["prompt"]), calling providers only through `ctx`."""
        ...

    def report_tags(self) -> list[str]:
        """Filename tags this policy's config adds to a report (in order)."""
        ...

    def before_run_group(self, run_group: str) -> None:
        """Called once per benchmark run (chronological cutoff for learned)."""
        ...


def _agree(a: Response, b: Response) -> bool:
    """True if `a` commits to the same final answer as `b`."""
    return final_answer(a.text, committed_answer(b.text)) == 1.0


def _answer(prompt: str, model: str, effort: Optional[str], ctx: Ctx, routing_cost: float = 0.0,
            trace: Optional[list[str]] = None, **extra: Any) -> Result:
    resp = ctx.call(model, prompt, effort)
    return Result(
        text=resp.text, model=resp.model, answer_cost_usd=ctx.cost(resp),
        routing_cost_usd=routing_cost, simulated=resp.simulated,
        trace=list(trace or []), response=resp, effort=resp.effort, **extra,
    )


class FrontierOnlyPolicy:
    """Baseline: always answer on the roster's frontier model."""

    name = "frontier_only"
    discards_are_answer_cost = True
    """A cut-off answer replaced by a retry is added to answer cost, not routing cost: this arm
    has no routing, and its cost_usd is the baseline total the report and the ranges read."""

    def report_tags(self) -> list[str]:
        """No tags: this is the baseline."""
        return []

    def run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> Result:
        """Answer on the frontier tier."""
        model = ctx.roster.frontier
        effort = (ctx.effort_policy or {}).get("frontier")
        return _answer(prompt, model, effort, ctx,
                       trace=[f"frontier-only baseline -> {model}"])

    def before_run_group(self, run_group: str) -> None:
        """No-op: this policy has no per-run state."""
        pass


def _classify_view(task: dict[str, Any]) -> dict[str, Any]:
    """The task as classification sees it: the ``route_on`` text (see Router.complete) as its prompt.

    Only classification reads this view; gates, model calls and the run log keep the full prompt.
    """
    route_on = task.get("route_on")
    return task if route_on is None else {**task, "prompt": route_on}


class RulesPolicy:
    """Classify (hand labels or classifier model), then route by the rules table."""

    name = "router"

    def __init__(self, use_labels: bool = True,
                 prompt_version: str = DEFAULT_PROMPT_VERSION,
                 agree_on: tuple[str, ...] = (), frontier_on: tuple[str, ...] = (),
                 consensus_on: tuple[str, ...] = (), lookup: Optional[Lookup] = None,
                 hard_vote: bool = False, haiku_classification: bool = False) -> None:
        self.use_labels = use_labels
        self.prompt_version = check_version(prompt_version)
        self.agree_on = agree_on
        """Task types answered by _agree_or_frontier instead of the rules table."""
        self.frontier_on = frontier_on
        """Task types always answered on the frontier tier."""
        self.consensus_on = consensus_on
        """Task types answered by _consensus instead of the rules table."""
        self.lookup = lookup
        """If set, predicts type and difficulty for free in place of labels or the classifier."""
        self.hard_vote = hard_vote
        """Opt-in: in _consensus, a reasoning task predicted hard also needs GPT-4o mini to agree."""
        self.haiku_classification = haiku_classification
        """Opt-in: a task typed classification is answered by Haiku 5.5 alone (see _haiku_alone)."""

    def report_tags(self) -> list[str]:
        """Tag reports 'classified' for predicted labels, plus any per-type routing overrides."""
        return (([] if self.use_labels and not self.lookup else ["classified"])
                + (["agree"] if self.agree_on else [])
                + (["pinned"] if self.frontier_on else [])
                + (["consensus"] if self.consensus_on else [])
                + (["lookup"] if self.lookup else [])
                + (["hardvote"] if self.hard_vote else [])
                + (["haikucls"] if self.haiku_classification else []))

    def _haiku_alone(self, c: Classification, gated: Any) -> bool:
        """Opt-in: Haiku 5.5 alone, thinking off, answers a task typed classification.

        A pin to the frontier (frontier_on) and a gated route both win over it. Tested once on 300
        new public tasks (docs/HAIKU_CLASSIFICATION_ONLY_TEST.md); off by default.
        """
        return (self.haiku_classification and c.task_type == "classification"
                and c.task_type not in self.frontier_on and not gated)

    def _hard_vote_applies(self, c: Classification) -> bool:
        return self.hard_vote and c.task_type == "reasoning" and c.difficulty == "hard"

    def before_run_group(self, run_group: str) -> None:
        """No-op: this policy has no per-run state."""
        pass

    def _classify(self, task: dict[str, Any], ctx: Ctx) -> Classification:
        task = _classify_view(task)
        if self.lookup:
            return self.lookup.classify(task)
        # Labels only exist for benchmark tasks; a bare prompt must be classified.
        labelled = bool(task.get("task_type") and task.get("difficulty"))
        return classify_task(
            task, roster_name=ctx.roster_name, use_labels=self.use_labels and labelled,
            prompt_version=self.prompt_version,
        )

    def run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> Result:
        """Classify the task, look up its tier in the rules table, answer there."""
        c = self._classify(task, ctx)
        d = route_task(task, roster_name=ctx.roster_name, effort_policy=ctx.effort_policy,
                       task_type=c.task_type, difficulty=c.difficulty,
                       tier_override="frontier" if c.task_type in self.frontier_on else None)
        if self._haiku_alone(c, d.gated_models):
            return _answer(
                prompt, CONSENSUS_FIRST, EFFORT_OFF, ctx, routing_cost=c.cost_usd,
                trace=[f"classified {c.task_type}/{c.difficulty} (model={c.model})",
                       f"haiku-classification: {CONSENSUS_FIRST} alone, no cross-check"],
                classifier_agreed=c.agreed_with_label, classifier_fell_back=c.fell_back,
                task_type=c.task_type, difficulty=c.difficulty,
            )
        # Agreement is checked on a committed final line. Ask for one if the prompt has none.
        if c.task_type in self.consensus_on and not d.gated_models:
            if "Answer:" in prompt:
                return self._consensus(prompt, c, ctx)
            return self._consensus(prompt + FINAL_LINE, c, ctx)
        if c.task_type in self.agree_on and not d.gated_models:
            return self._agree_or_frontier(prompt, c, ctx)
        return _answer(
            prompt, d.chosen_model, d.effort, ctx, routing_cost=c.cost_usd,
            trace=[f"classified {c.task_type}/{c.difficulty} (model={c.model}, "
                   f"agreed_with_label={c.agreed_with_label})", d.reason],
            classifier_agreed=c.agreed_with_label, classifier_fell_back=c.fell_back,
            task_type=c.task_type, difficulty=c.difficulty,
        )

    # dry_run mirrors run's branches: if you change one, change the other in the same commit.
    def dry_run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> ShadowPlan:
        """What run would call in its best case (agreement), with no model call. Needs a lookup."""
        if self.lookup is None:
            raise ValueError("dry_run needs a lookup-based policy")
        c = self.lookup.classify(_classify_view(task))
        d = route_task(task, roster_name=ctx.roster_name, effort_policy=ctx.effort_policy,
                       task_type=c.task_type, difficulty=c.difficulty,
                       tier_override="frontier" if c.task_type in self.frontier_on else None)
        consensus = False
        if self._haiku_alone(c, d.gated_models):
            calls, keep = [CONSENSUS_FIRST], CONSENSUS_FIRST
        elif c.task_type in self.consensus_on and not d.gated_models:
            calls, keep = [CONSENSUS_FIRST, ctx.roster.mid], ctx.roster.mid
            if self._hard_vote_applies(c):
                calls.append(ctx.roster.budget)
            consensus = True
        elif c.task_type in self.agree_on and not d.gated_models:
            calls, keep = [ctx.roster.budget, ctx.roster.mid], ctx.roster.mid
        else:
            calls, keep = [d.chosen_model], d.chosen_model
        return ShadowPlan(task_type=c.task_type, difficulty=c.difficulty,
                          would_call=calls, would_keep=keep, consensus=consensus)

    def _agree_or_frontier(self, prompt: str, c: Classification, ctx: Ctx) -> Result:
        """Keep the answer if the budget and mid models commit to the same one, else ask the frontier."""
        low = ctx.call(ctx.roster.budget, prompt)
        mid = ctx.call(ctx.roster.mid, prompt)
        extra: dict[str, Any] = dict(
            classifier_agreed=c.agreed_with_label, classifier_fell_back=c.fell_back,
            task_type=c.task_type, difficulty=c.difficulty,
        )
        trace = [f"classified {c.task_type}/{c.difficulty} (model={c.model})"]
        twice = low.model == mid.model  # a failover made one model answer both calls
        if not twice and _agree(low, mid):
            return Result(
                text=mid.text, model=mid.model, answer_cost_usd=ctx.cost(mid),
                routing_cost_usd=c.cost_usd + ctx.cost(low),
                simulated=low.simulated or mid.simulated,
                trace=trace + [f"{low.model} and {mid.model} agree"],
                response=mid, effort=mid.effort, **extra,
            )
        effort = (ctx.effort_policy or {}).get("frontier")
        return _answer(
            prompt, ctx.roster.frontier, effort, ctx,
            routing_cost=c.cost_usd + ctx.cost(low) + ctx.cost(mid),
            trace=trace + ([f"{mid.model} answered twice after a failover: no cross-check"] if twice else [])
            + [f"{low.model} and {mid.model} differ -> frontier"], **extra,
        )

    def _consensus(self, prompt: str, c: Classification, ctx: Ctx) -> Result:
        """Two cheap models answer. If they differ, a reasoning task gets a third vote, then Sonnet decides.

        Never reaches the frontier unless a provider fails. Every discarded call counts as routing cost.
        """
        if c.task_type == "extraction":
            prompt += ANSWER_ONLY
        low = ctx.call(CONSENSUS_FIRST, prompt, EFFORT_OFF)
        mid = ctx.call(ctx.roster.mid, prompt)
        twice = low.model == mid.model  # a failover made one model answer both calls
        calls, keep, why = [low, mid], mid, f"{low.model} and {mid.model} agree"
        if twice or not _agree(low, mid):
            vote = ctx.call(ctx.roster.budget, prompt) if c.task_type == "reasoning" else None
            if vote:
                calls.append(vote)
            # A vote from a model that already answered is no independent vote.
            if (vote and vote.model not in (low.model, mid.model)
                    and (_agree(vote, low) or _agree(vote, mid))):
                keep, why = vote, f"{vote.model} broke the tie"
            else:
                keep = ctx.call(CONSENSUS_LAST, prompt, EFFORT_OFF)
                calls.append(keep)
                why = f"no agreement -> {keep.model}"
        elif self._hard_vote_applies(c):
            # Opt-in hard vote: on a task predicted hard, two agreeing cheap models are not enough.
            vote = ctx.call(ctx.roster.budget, prompt)
            calls.append(vote)
            independent = vote.model not in (low.model, mid.model)
            if independent and _agree(vote, mid):
                why = f"{low.model}, {mid.model} and {vote.model} agree (hard vote)"
            else:
                keep = ctx.call(CONSENSUS_LAST, prompt, EFFORT_OFF)
                calls.append(keep)
                why = (f"hard vote: {vote.model} differs -> {keep.model}" if independent else
                       f"hard vote: {vote.model} answered after a failover: no independent third vote "
                       f"-> {keep.model}")
        return Result(
            text=keep.text, model=keep.model, answer_cost_usd=ctx.cost(keep),
            routing_cost_usd=c.cost_usd + sum(ctx.cost(r) for r in calls if r is not keep),
            simulated=any(r.simulated for r in calls),
            trace=[f"classified {c.task_type}/{c.difficulty} (model={c.model})"]
            + ([f"{mid.model} answered twice after a failover: no cross-check"] if twice else []) + [why],
            response=keep, effort=keep.effort,
            classifier_agreed=c.agreed_with_label, classifier_fell_back=c.fell_back,
            task_type=c.task_type, difficulty=c.difficulty,
        )


def default_policy(prompt_version: str = DEFAULT_PROMPT_VERSION,
                   lookup: Optional[Lookup] = None, hard_vote: bool = False,
                   haiku_classification: bool = False) -> RulesPolicy:
    """The router's default: free lookup, classification by agreement, the rest by consensus.

    `hard_vote=True` adds the opt-in hard vote (see RulesPolicy._consensus); it is off by default.
    `haiku_classification=True` sends classification to Haiku 5.5 alone instead of the agreement
    check (see RulesPolicy._haiku_alone); it is off by default.
    """
    return RulesPolicy(use_labels=False, prompt_version=prompt_version, agree_on=("classification",),
                       consensus_on=("reasoning", "extraction"), lookup=lookup or shared_lookup(),
                       hard_vote=hard_vote, haiku_classification=haiku_classification)


class LearnedPolicy(RulesPolicy):
    """RulesPolicy's classification, then outcome history may override the tier."""

    def __init__(self, use_labels: bool = True, before_run_group: Optional[str] = None,
                 prompt_version: str = DEFAULT_PROMPT_VERSION) -> None:
        super().__init__(use_labels, prompt_version)
        self._cutoff = before_run_group

    def report_tags(self) -> list[str]:
        """RulesPolicy's tags plus 'learned'."""
        return super().report_tags() + ["learned"]

    def before_run_group(self, run_group: str) -> None:
        """Chronological cutoff: only evidence from strictly earlier run groups."""
        self._cutoff = run_group

    def run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> Result:
        """Classify, let logged outcomes override the tier, then answer."""
        c = self._classify(task, ctx)
        ld = learned.evaluate(task, c.task_type, c.difficulty,
                              roster_name=ctx.roster_name, before_run_group=self._cutoff)
        d = route_task(task, roster_name=ctx.roster_name, effort_policy=ctx.effort_policy,
                       tier_override=ld.chosen_tier)
        return _answer(
            prompt, d.chosen_model, d.effort, ctx, routing_cost=c.cost_usd,
            trace=[f"classified {c.task_type}/{c.difficulty} (model={c.model})",
                   f"learned: {ld.direction} {ld.classifier_tier}->{ld.chosen_tier}: {ld.reason}",
                   d.reason],
            classifier_agreed=c.agreed_with_label, classifier_fell_back=c.fell_back,
            learned_evidence=ld.to_log_dict(),
            task_type=c.task_type, difficulty=c.difficulty,
        )


class CascadePolicy:
    """Try the cheap model first; a verifier decides whether to climb (see router.cascade)."""

    name = "cascade"

    def __init__(self, verifier_model: Optional[str] = None, escalate_threshold: float = 0.7,
                 prompt_version: str = DEFAULT_PROMPT_VERSION):
        self.verifier_model = verifier_model
        self.prompt_version = check_version(prompt_version)
        self.escalate_threshold = escalate_threshold

    def report_tags(self) -> list[str]:
        """Tag reports with the verifier model when it is overridden."""
        return [f"verifier-{self.verifier_model}"] if self.verifier_model else []

    def before_run_group(self, run_group: str) -> None:
        """No-op: this policy has no per-run state."""
        pass

    def run(self, prompt: str, task: dict[str, Any], ctx: Ctx) -> Result:
        """Run the cascade; verifier checks and discarded attempts count as routing cost."""
        r = run_cascade(
            task, roster_name=ctx.roster_name, verifier_model=self.verifier_model,
            escalate_threshold=self.escalate_threshold, complete=ctx.call,
            prompt_version=self.prompt_version,
        )
        trace = [f"cascade tried {' -> '.join(r.tiers_used)}; verifier scores "
                 f"{r.verifier_scores} (threshold {self.escalate_threshold})"]
        return Result(
            text=r.response.text, model=r.response.model, answer_cost_usd=r.answer_cost,
            routing_cost_usd=r.overhead_cost, simulated=r.response.simulated,
            trace=trace, response=r.response, effort=r.response.effort,
            verifier_scores=r.verifier_scores,
        )


class Router:
    """Entry point: runs a Policy on a prompt, with failover, a trace and optional logging."""

    def __init__(
        self, policy: Policy, roster_name: Optional[str] = None,
        effort_policy: Optional[dict[str, Optional[str]]] = None,
        allow_mock_fallback: bool = False,
        log_to: Union[None, bool, str, Path] = None,
        use_cache: bool = True,
        max_tier: str = "frontier",
        retry_truncated: bool = False,
    ) -> None:
        # use_cache=False: no record/replay disk cache. max_tier caps failover
        # (e.g. "mid" stops a failover climbing to the frontier). Defaults = old behaviour.
        # retry_truncated=True: an answer cut off at the default 1,024-token ceiling is asked
        # once more at RETRY_MAX_TOKENS, and the cut-off answer is charged (see complete()).
        self.use_cache = use_cache
        self.retry_truncated = retry_truncated
        self.max_tier = max_tier
        self.policy = policy
        self.roster = get_roster(roster_name)
        self.effort_policy = effort_policy
        self.allow_mock_fallback = allow_mock_fallback
        # None = no logging; True = default data/runs.db; else a db path.
        self.log_db: Optional[Path] = (
            None if not log_to else (db.DB_PATH if log_to is True else Path(log_to))
        )
        if self.log_db:
            db.init_db(self.log_db)

    def before_run_group(self, run_group: str) -> None:
        """Forward the benchmark's chronological cutoff to the policy."""
        self.policy.before_run_group(run_group)

    def complete(self, prompt: str, task: Optional[dict[str, Any]] = None,
                 route_on: Optional[str] = None) -> Result:
        """Answer `prompt` through the policy and return the Result, logged if log_to is set.

        `route_on`, when given, is the text classification decides on (e.g. the last turns of
        a conversation); the model, the gates and the log still get the whole `prompt`.
        """
        task = {"id": "adhoc", **(task or {}), "prompt": prompt}
        task.pop("route_on", None)
        if route_on is not None and route_on != prompt:
            task["route_on"] = route_on
        ctx = Ctx(self)
        start = time.monotonic()
        result = self.policy.run(prompt, task, ctx)
        if ctx.discarded_usd:  # only with retry_truncated: the cut-off answers a retry replaced
            if getattr(self.policy, "discards_are_answer_cost", False):
                result.answer_cost_usd += ctx.discarded_usd
            else:
                result.routing_cost_usd += ctx.discarded_usd
        result.trace.extend(ctx.events)
        result.degraded = result.classifier_fell_back or any(
            e.startswith("failover:") or "provider error" in e for e in ctx.events)
        if not result.latency_ms:
            result.latency_ms = ctx.latency_ms  # same measure for every policy
        if self.log_db:
            self._log_live(prompt, task, result, result.latency_ms or (time.monotonic() - start) * 1000)
        return result

    def _log_live(self, prompt: str, task: dict, result: Result, latency_ms: float) -> None:
        """Log a live row; it counts as evidence only once it has an outcome."""
        rid = str(uuid.uuid4())
        scores = result.verifier_scores
        threshold = getattr(self.policy, "escalate_threshold", None)
        # A cascade answer that PASSED the verifier has a final adequacy score;
        # an escalated-to-top answer was never verified, so stays pending.
        provisional = scores[-1] if scores and threshold is not None and scores[-1] >= threshold else None
        resp = result.response
        db.log_run(
            run_group="live", strategy=f"live:{self.policy.name}", task_id=rid,
            task_type=result.task_type or task.get("task_type") or "unknown",
            difficulty=result.difficulty or task.get("difficulty") or "unknown",
            model=result.model,
            input_tokens=resp.input_tokens if resp else 0,
            output_tokens=resp.output_tokens if resp else 0,
            cost_usd=result.total_cost_usd, latency_ms=latency_ms,
            quality_score=0.0 if provisional is None else provisional,
            success=True, simulated=result.simulated, response_text=result.text,
            effort=result.effort, roster=self.roster.name,
            routing_cost_usd=result.routing_cost_usd,
            classifier_agreed=result.classifier_agreed,
            verifier_scores=scores, learned_evidence=result.learned_evidence,
            quality_source=db.SOURCE_PENDING if provisional is None else "verifier",
            prompt_text=prompt, shadow=result.shadow, db_path=self.log_db,
            **jev_log_fields(result),
        )
        result.request_id = rid

    def feedback(self, request_id: str, score: float, source: str = "user") -> None:
        """Record an outcome in [0,1] for a logged request (overrides a provisional score)."""
        if not self.log_db:
            raise RuntimeError("feedback() needs Router(log_to=...)")
        if (isinstance(score, bool) or not isinstance(score, (int, float))
                or not 0.0 <= score <= 1.0):
            raise ValueError(f"score must be a number in [0, 1], got {score!r}")
        if source not in ("user", "judge", "verifier"):
            raise ValueError(f"unknown source {source!r}")
        db.set_outcome(request_id, float(score), source, self.log_db)
