#!/usr/bin/env python3
"""T19a, phase 1 (offline): is there a free signal that says when cheap-model agreement is wrong?

Reads only the TUNING pool: tasks_public.json, tasks_public_fresh.json, tasks_public_fresh3.json
(and data/tasks.json, data/tasks_v3.json for the cache inventory). Answers come from
  - .cache/ files, found by computing the cache key of the exact request the default rule sends
    (no adapter is ever built or called), and
  - the committed answer files data/cheap_tier_{test,confirm,round3}.json, keeping only their
    rows from the tuning pool ("new tasks"/"picking" = fresh3, "first set" = public,
    "fresh 1" = fresh). Their fresh2 and hard-set rows are dropped unread.
The test sets (tasks_public_fresh2.json, tasks_public_hard.json, tasks_public_fresh4.json) are
never opened. No model is called: this script has no paid path at all.

    PYTHONPATH=src python3 experiments/t19a_hard_signal.py            # tables to stdout
    PYTHONPATH=src python3 experiments/t19a_hard_signal.py --json OUT # also save the rows
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from heapq import nlargest
from pathlib import Path

os.environ["AWR_FORCE_MOCK"] = "1"  # belt and braces: nothing below builds an adapter anyway
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]

from router.adapters.cache import _cache_path  # noqa: E402
from router.api import ANSWER_ONLY, FINAL_LINE  # noqa: E402
from router.benchmark.stats import bootstrap, net_reduction, retention  # noqa: E402
from router.config import EFFORT_OFF, get_model  # noqa: E402
from router.lookup import _bag, public_lookup  # noqa: E402
from router.router import route_task  # noqa: E402
from router.scoring import _JUDGE_PROMPT_TEMPLATE, committed_answer, final_answer  # noqa: E402

BENCH = ROOT / "data" / "public" / "benchmark"
TUNING = {"public": BENCH / "tasks_public.json", "fresh": BENCH / "tasks_public_fresh.json",
          "fresh3": BENCH / "tasks_public_fresh3.json"}
REPO = {"repo25": ROOT / "data" / "tasks.json", "repo_v3": ROOT / "data" / "tasks_v3.json"}
OPUS, SONNET, HAIKU = "claude-opus-4-8", "claude-sonnet-5-5", "claude-haiku-5-5"
MINI, DEEPSEEK = "gpt-4o-mini", "deepseek-chat"
EFFORT = {HAIKU: EFFORT_OFF, SONNET: EFFORT_OFF}  # what _consensus sends; the rest send None
CAP = 1024  # adapters' default max_tokens (thinking off)


def load(path: Path) -> list[dict]:
    data = json.loads(path.read_text())
    return data["tasks"] if isinstance(data, dict) else data


def neighbours(lk, prompt: str) -> list[tuple[tuple[str, str], float]]:
    """The lookup's k nearest labelled rows with their cosine scores (same maths as Lookup.classify)."""
    scores: dict[int, float] = defaultdict(float)
    for word, weight in lk._vector(_bag(prompt)).items():
        for i, other in lk.index.get(word, ()):
            scores[i] += weight * other
    return [(lk.labels[i], scores[i]) for i in nlargest(lk.k, scores, key=scores.__getitem__)]


def cached(model: str, prompt: str) -> dict | None:
    path = _cache_path(model, prompt, EFFORT.get(model))
    return json.loads(path.read_text()) if path.exists() else None


# ---------------------------------------------------------------- 1. cache inventory
def rule_requests(task: dict, pred_type: str, pred_diff: str) -> dict[str, str]:
    """model/role -> prompt the default rule (cross_vendor roster) would send for this task."""
    p = task["prompt"]
    if pred_type in ("reasoning", "extraction"):
        p = p if "Answer:" in p else p + FINAL_LINE
        if pred_type == "extraction":
            p += ANSWER_ONLY
        reqs = {HAIKU: p, DEEPSEEK: p, SONNET: p}
        if pred_type == "reasoning":
            reqs[MINI] = p
        return reqs
    if pred_type == "classification":
        return {MINI: p, DEEPSEEK: p, OPUS + " (decider)": p}
    d = route_task(task, roster_name="cross_vendor", task_type=pred_type, difficulty=pred_diff)
    return {d.chosen_model + " (table)": p}


def inventory() -> None:
    print("## Cache inventory (.cache, rule request shape, default max_tokens)\n")
    print("| File | Type (n) | Model / role | Cached |\n|---|---|---|---|")
    for name, path in {**TUNING, **REPO}.items():
        tasks = load(path)
        lk = public_lookup(t["prompt"] for t in tasks)
        counts: Counter = Counter()
        totals: Counter = Counter()
        judge = Counter()
        for t in tasks:
            c = lk.classify(t)
            ty = t["task_type"]
            totals[ty] += 1
            for role, p in rule_requests(t, c.task_type, c.difficulty).items():
                model = role.split(" ")[0]
                hit = cached(model, p)
                counts[(ty, role)] += hit is not None
                counts[(ty, role, "asked")] += 1
                if t["scoring"] == "rubric_judge" and hit and "(table)" in role:
                    jp = _JUDGE_PROMPT_TEMPLATE.format(task_prompt=t["prompt"], reference=t["reference"],
                                                       candidate=hit["text"])
                    judge["routed"] += _cache_path(OPUS, jp).exists()
            base = cached(OPUS, t["prompt"])
            counts[(ty, "opus baseline")] += base is not None
            counts[(ty, "opus baseline", "asked")] += 1
            if t["scoring"] == "rubric_judge":
                judge["tasks"] += 1
                if base:
                    jp = _JUDGE_PROMPT_TEMPLATE.format(task_prompt=t["prompt"], reference=t["reference"],
                                                       candidate=base["text"])
                    judge["baseline"] += _cache_path(OPUS, jp).exists()
        for key in sorted(k for k in counts if len(k) == 2):
            print(f"| {name} | {key[0]} ({totals[key[0]]}) | {key[1]} | {counts[key]}/{counts[key + ('asked',)]} |")
        print(f"| {name} | judged tasks ({judge['tasks']}) | Opus judge on baseline / routed answer | "
              f"{judge['baseline']} / {judge['routed']} |")


# ---------------------------------------------------------------- 2. reasoning rows
def saved_rows() -> dict[tuple[str, str], dict]:
    """(file, id) -> answers by model from the committed files, tuning-pool rows only."""
    out: dict[tuple[str, str], dict] = defaultdict(dict)
    for r in json.loads((ROOT / "data" / "cheap_tier_test.json").read_text()):
        if r["set"] == "new tasks":
            out[("fresh3", r["id"])].update(r["answers"])
    confirm = [r for r in json.loads((ROOT / "data" / "cheap_tier_confirm.json").read_text())
               if r["set"] in ("first set", "fresh 1")]
    for r in confirm:
        f = "public" if r["set"] == "first set" else "fresh"
        a = out[(f, r["id"])]
        a[HAIKU], a[DEEPSEEK] = r["haiku"], r["deepseek"]
        if r["sonnet"]:
            a[SONNET] = r["sonnet"]
        a[OPUS] = {"usd": r["opus_usd"], "score": r["opus_score"]}
    # round3 rows: "picking" = fresh3, then "unseen" = confirm's reasoning rows in order
    # (first set 48, fresh 1 48, fresh 2 48). Map by position, check the id, drop the rest.
    order = [("public" if r["set"] == "first set" else "fresh", r["id"])
             for r in json.loads((ROOT / "data" / "cheap_tier_confirm.json").read_text())
             if r["type"] == "reasoning" and r["set"] in ("first set", "fresh 1")]
    unseen = [r for r in json.loads((ROOT / "data" / "cheap_tier_round3.json").read_text()) if r["set"] == "unseen"]
    for (f, tid), r in zip(order, unseen):
        assert r["id"] == tid, (f, tid, r["id"])
        if r.get("mini"):
            out[(f, tid)][MINI] = r["mini"]
    return out


def score(ans: dict | None, ref: str) -> float | None:
    return None if ans is None or "text" not in ans else final_answer(ans["text"], ref)


def agree(a: dict, b: dict) -> bool:
    return final_answer(a["text"], committed_answer(b["text"])) == 1.0


def usd(model: str, ans: dict) -> float:
    return ans.get("usd") if "usd" in ans else get_model(model).cost_for_tokens(ans["in"], ans["out"])


def cut(ans: dict | None) -> bool:
    return bool(ans and (ans.get("cut_off") or ans.get("truncated") or (ans.get("out") or 0) >= CAP))


def reasoning_rows() -> list[dict]:
    saved = saved_rows()
    rows = []
    for f, path in TUNING.items():
        tasks = load(path)
        lk = public_lookup(t["prompt"] for t in tasks)
        for t in tasks:
            if t["task_type"] != "reasoning":
                continue
            a = dict(saved.get((f, t["id"]), {}))
            for m in (HAIKU, DEEPSEEK, MINI, SONNET, OPUS):  # fill gaps from .cache
                if m not in a:
                    hit = cached(m, t["prompt"])
                    if hit:
                        a[m] = {"text": hit["text"], "in": hit["input_tokens"], "out": hit["output_tokens"],
                                "cut_off": hit.get("truncated", False)}
            if HAIKU not in a or DEEPSEEK not in a:
                continue
            nn = neighbours(lk, t["prompt"])
            c = lk.classify(t)
            ref = t["reference"]
            h, d = a[HAIKU], a[DEEPSEEK]
            row = {"file": f, "id": t["id"], "source": t["source"], "pred_type": c.task_type,
                   "pred_hard": c.difficulty == "hard",
                   "hard_share": sum(lab[1] == "hard" for lab, _ in nn) / len(nn),
                   "top1": nn[0][1], "gap": nn[0][1] - nn[-1][1],
                   "letter": "letter of the correct option" in t["prompt"],
                   "h_out": h["out"], "d_out": d["out"], "cut": cut(h) or cut(d),
                   "agree": h["answered"] and d["answered"] and agree(h, d),
                   "h_ok": score(h, ref), "d_ok": score(d, ref), "cheap_usd": usd(HAIKU, h) + usd(DEEPSEEK, d)}
            for m, key in ((MINI, "mini"), (SONNET, "sonnet"), (OPUS, "opus")):
                if m in a:
                    s = a[m].get("score") if "text" not in a[m] else score(a[m], ref)
                    row[key + "_ok"], row[key + "_usd"] = s, usd(m, a[m])
                    if "out" in a[m]:  # Opus rows from the confirm file carry only usd and score
                        row[key + "_cut"] = cut(a[m])
                    if m == MINI and "text" in a[m]:
                        row["mini_agree_d"] = agree(a[m], d)
                        row["mini_agree_h"] = agree(a[m], h)
            rows.append(row)
    return rows


def current_rule(r: dict) -> tuple[float, float] | None:
    """(router usd, router score) under today's rule, or None if an answer it needs is missing."""
    if r["agree"]:
        return r["cheap_usd"], r["d_ok"]
    if "mini_ok" not in r:
        return None
    if r.get("mini_agree_d") or r.get("mini_agree_h"):
        return r["cheap_usd"] + r["mini_usd"], r["mini_ok"]
    if "sonnet_ok" not in r:
        return None
    return r["cheap_usd"] + r["mini_usd"] + r["sonnet_usd"], r["sonnet_ok"]


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "0/0"


def signal_tables(rows: list[dict]) -> None:
    ag = [r for r in rows if r["agree"]]
    print("\n## Reasoning rows found (tuning pool)\n")
    for f in TUNING:
        fr = [r for r in rows if r["file"] == f]
        print(f"- {f}: {len(fr)} tasks with Haiku+DeepSeek answers, agreed {sum(r['agree'] for r in fr)}, "
              f"Opus score known {sum('opus_ok' in r for r in fr)}, GPT-4o mini {sum('mini_ok' in r for r in fr)}, "
              f"Sonnet {sum('sonnet_ok' in r for r in fr)}")
    print("\n## When the cheap models agree, how often is the kept answer wrong?\n")
    print("| Signal | Bucket | public | fresh | fresh3 | all |\n|---|---|---|---|---|---|")

    def line(label: str, bucket: str, pred) -> None:
        cells = []
        for f in (*TUNING, None):
            part = [r for r in ag if (f is None or r["file"] == f) and pred(r)]
            cells.append(pct(sum(r["d_ok"] == 0 for r in part), len(part)))
        print(f"| {label} | {bucket} | " + " | ".join(cells) + " |")

    line("all agreed", "-", lambda r: True)
    line("source (true label)", "MMLU-Pro", lambda r: r["source"] == "mmlu_pro")
    line("source (true label)", "GSM8K", lambda r: r["source"] == "gsm8k")
    line("lookup difficulty", "hard", lambda r: r["pred_hard"])
    line("lookup difficulty", "medium", lambda r: not r["pred_hard"])
    for lo, hi in ((0, 4 / 7), (4 / 7, 1.01)):
        line("hard share of 7 neighbours", f"[{lo:.2f}, {min(hi, 1):.2f}{']' if hi > 1 else ')'}", lambda r, lo=lo, hi=hi: lo <= r["hard_share"] < hi)
    hard = [r for r in ag if r["pred_hard"]]
    for label, key in (("top-1 similarity", "top1"), ("DeepSeek output tokens", "d_out"),
                       ("Haiku output tokens", "h_out")):
        vals = sorted(r[key] for r in hard)
        if not vals:
            continue
        med = vals[len(vals) // 2]
        line(f"{label}, lookup-hard only", f"< {med:.3g}", lambda r, k=key, m=med: r["pred_hard"] and r[k] < m)
        line(f"{label}, lookup-hard only", f">= {med:.3g}", lambda r, k=key, m=med: r["pred_hard"] and r[k] >= m)
    line("either cheap answer cut off", "yes", lambda r: r["cut"])
    line("GPT-4o mini also agrees (3-way)", "yes", lambda r: r.get("mini_agree_d") is True)
    line("GPT-4o mini also agrees (3-way)", "no", lambda r: r.get("mini_agree_d") is False)
    line("3-way, lookup-hard only", "mini agrees", lambda r: r["pred_hard"] and r.get("mini_agree_d") is True)
    line("3-way, lookup-hard only", "mini differs", lambda r: r["pred_hard"] and r.get("mini_agree_d") is False)
    line("Opus wrong too (agreed tasks)", "Opus 0", lambda r: r.get("opus_ok") == 0)


def rule_sim(rows: list[dict]) -> None:
    """Today's rule against 'escalate an agreed, lookup-hard answer to Opus when DeepSeek wrote >= L tokens'."""
    print("\n## Rule simulation on tuning reasoning tasks (escalation target Opus 4.8; Opus score from saved rows)\n")
    usable = [r for r in rows if current_rule(r) is not None and "opus_ok" in r]
    print(f"Usable rows (every answer the rule needs is saved): {len(usable)} of {len(rows)}\n")
    print("| Rule | Split | n | Escalated | Wrong kept | Quality kept % [95%] | Cost cut % [95%] |\n|---|---|---|---|---|---|---|")
    variants = [("today", None), ("hard: always", 0), ("hard & DeepSeek >= 300 tok", 300),
                ("hard & DeepSeek >= 500 tok", 500), ("hard & DeepSeek >= 800 tok", 800)]
    for name, L in variants:
        for split, part in (("public+fresh", [r for r in usable if r["file"] != "fresh3"]),
                            ("fresh3", [r for r in usable if r["file"] == "fresh3"]),
                            ("hard only, all 3", [r for r in usable if r["source"] == "mmlu_pro"]),
                            ("all 3", usable)):
            pairs, esc, wrong = [], 0, 0
            for r in part:
                cost, q = current_rule(r)
                if L is not None and r["agree"] and r["pred_hard"] and r["d_out"] >= L:
                    cost, q, esc = cost + r["opus_usd"], r["opus_ok"], esc + 1
                wrong += r["agree"] and q == 0
                pairs.append((r["opus_usd"], cost, r["opus_ok"], q))
            if not pairs:
                continue
            qk, ct = bootstrap(pairs, retention), bootstrap(pairs, net_reduction)
            print(f"| {name} | {split} | {len(pairs)} | {esc} | {wrong} | {qk[0]:.1f} [{qk[1]:.1f}, {qk[2]:.1f}] | "
                  f"{ct[0]:.1f} [{ct[1]:.1f}, {ct[2]:.1f}] |")


def truncation(rows: list[dict]) -> None:
    print("\n## Answers at the 1,024-token ceiling (tuning pool, saved + cached answers)\n")
    print("| Model | Reasoning (MMLU-Pro) | Reasoning (GSM8K) |\n|---|---|---|")
    for m, key in ((HAIKU, "h"), (DEEPSEEK, "d"), (MINI, "mini"), (SONNET, "sonnet"), (OPUS, "opus")):
        cells = []
        for src in ("mmlu_pro", "gsm8k"):
            part = [r for r in rows if r["source"] == src]
            if key in ("h", "d"):
                n, k = len(part), sum((r[f"{key}_out"]) >= CAP for r in part)
            else:
                have = [r for r in part if f"{key}_cut" in r]
                n, k = len(have), sum(r[f"{key}_cut"] for r in have)
            cells.append(pct(k, n))
        print(f"| {m} | " + " | ".join(cells) + " |")
    ext = Counter()
    for r in json.loads((ROOT / "data" / "cheap_tier_confirm.json").read_text()):
        if r["set"] in ("first set", "fresh 1") and r["type"] == "extraction":
            for m in ("haiku", "deepseek", "sonnet"):
                if r[m]:
                    ext[m, "n"] += 1
                    ext[m, "cut"] += (r[m].get("out") or 0) >= CAP
    print("\nExtraction (answer-only prompt, public + fresh): " + ", ".join(
        f"{m} {ext[m, 'cut']}/{ext[m, 'n']}" for m in ("haiku", "deepseek", "sonnet")))


def outcomes(rows: list[dict]) -> None:
    """Where today's rule loses or gains against Opus, per source."""
    print("\n## Today's rule against Opus, per task (tuning reasoning)\n")
    print("| Source | n | Rule right | Opus right | Rule wrong, Opus right | Rule right, Opus wrong |"
          " Rule wrong after agreement | Rule wrong after vote/Sonnet |\n|---|---|---|---|---|---|---|---|")
    for src in ("mmlu_pro", "gsm8k"):
        part = [r for r in rows if r["source"] == src]
        q = [(r, current_rule(r)[1]) for r in part]
        print(f"| {src} | {len(q)} | {sum(s == 1 for _, s in q)} | {sum(r['opus_ok'] == 1 for r, _ in q)} | "
              f"{sum(s == 0 and r['opus_ok'] == 1 for r, s in q)} | {sum(s == 1 and r['opus_ok'] == 0 for r, s in q)} | "
              f"{sum(s == 0 and r['agree'] for r, s in q)} | {sum(s == 0 and not r['agree'] for r, s in q)} |")


def extraction_agreement() -> None:
    """Agreed-but-wrong rate on extraction, answer-only prompt (the rule's request), tuning pool."""
    rows = [(("public" if r["set"] == "first set" else "fresh"), r["haiku"], r["deepseek"])
            for r in json.loads((ROOT / "data" / "cheap_tier_confirm.json").read_text())
            if r["set"] in ("first set", "fresh 1") and r["type"] == "extraction"]
    new = json.loads((ROOT / "data" / "cheap_tier_new.json").read_text())["answer only"]
    fresh3 = {t["id"] for t in load(TUNING["fresh3"])}
    rows += [("fresh3", a[HAIKU], a[DEEPSEEK]) for tid, a in new.items() if tid in fresh3]
    print("\n## Extraction: agreed but wrong (answer-only prompt)\n")
    for f in TUNING:
        part = [(h, d) for g, h, d in rows if g == f]
        ag = [d for h, d in part if h["answered"] and d["answered"] and agree(h, d)]
        print(f"- {f}: {len(part)} tasks, agreed {len(ag)}, agreed and wrong {sum(d['score'] == 0 for d in ag)}")


def unit_costs(rows: list[dict]) -> None:
    """Mean list-price cost per answer, from the saved token counts (for the top-up estimate)."""
    print("\n## Mean cost per answer, USD (saved answers, list prices in src/router/config.py)\n")
    print("| Model | MMLU-Pro | GSM8K |\n|---|---|---|")
    for m, key in ((HAIKU, None), (DEEPSEEK, None), (MINI, "mini"), (SONNET, "sonnet"), (OPUS, "opus")):
        cells = []
        for src in ("mmlu_pro", "gsm8k"):
            part = [r for r in rows if r["source"] == src]
            if key is None:
                vals = [r["cheap_usd"] for r in part]
                label = "Haiku + DeepSeek pair"
            else:
                vals = [r[key + "_usd"] for r in part if key + "_usd" in r]
            cells.append(f"{sum(vals) / len(vals):.6f} (n={len(vals)}, max {max(vals):.6f})" if vals else "-")
        print(f"| {label if key is None else m} | " + " | ".join(cells) + " |")
        if key is None:
            break
    for m, key in ((MINI, "mini"), (SONNET, "sonnet"), (OPUS, "opus")):
        cells = []
        for src in ("mmlu_pro", "gsm8k"):
            vals = [r[key + "_usd"] for r in rows if r["source"] == src and key + "_usd" in r]
            cells.append(f"{sum(vals) / len(vals):.6f} (n={len(vals)}, max {max(vals):.6f})" if vals else "-")
        print(f"| {m} | " + " | ".join(cells) + " |")


def hard_vote_replay(rows: list[dict]) -> None:
    """T19 phase 2: what the opt-in hard vote would have done on fresh3 (all five models saved)."""
    part = [r for r in rows if r["file"] == "fresh3"]
    asked = [r for r in part if r["agree"] and r["pred_hard"]]
    to_sonnet = [r for r in asked if not r["mini_agree_d"]]
    w2r = sum(r["d_ok"] == 0 and r["sonnet_ok"] == 1 for r in to_sonnet)
    r2w = sum(r["d_ok"] == 1 and r["sonnet_ok"] == 0 for r in to_sonnet)
    extra = sum(r["mini_usd"] for r in asked) + sum(r["sonnet_usd"] for r in to_sonnet)
    print("\n## Hard vote, free replay on fresh3 reasoning (47 tasks)\n")
    print(f"Agreed and lookup-hard (vote asked): {len(asked)}; GPT-4o mini agreed {len(asked) - len(to_sonnet)}; "
          f"sent to Sonnet {len(to_sonnet)}; wrong->right {w2r}; right->wrong {r2w}; extra spend ${extra:.6f}")
    print("| Rule | Quality kept % [99%] | Cost cut % [99%] |\n|---|---|---|")
    for name, vote in (("today", False), ("hard vote", True)):
        pairs = []
        for r in part:
            cost, q = current_rule(r)
            if vote and r in asked:
                cost += r["mini_usd"]
                if r in to_sonnet:
                    cost, q = cost + r["sonnet_usd"], r["sonnet_ok"]
            pairs.append((r["opus_usd"], cost, r["opus_ok"], q))
        qk, ct = bootstrap(pairs, retention, alpha=.01), bootstrap(pairs, net_reduction, alpha=.01)
        print(f"| {name} | {qk[0]:.1f} [{qk[1]:.1f}, {qk[2]:.1f}] | {ct[0]:.1f} [{ct[1]:.1f}, {ct[2]:.1f}] |")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", type=Path, help="also write the reasoning rows here")
    ap.add_argument("--skip-inventory", action="store_true")
    a = ap.parse_args()
    if not a.skip_inventory:
        inventory()
    rows = reasoning_rows()
    signal_tables(rows)
    rule_sim(rows)
    truncation(rows)
    outcomes(rows)
    extraction_agreement()
    unit_costs(rows)
    hard_vote_replay(rows)
    if a.json:
        a.json.write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main()
