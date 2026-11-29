#!/usr/bin/env python3
"""Draw one static cost-against-quality scatter (SVG) from a baseline-ladder results file.

Usage:
    python scripts/make_cost_quality_chart.py data/baseline_ladder_public_fresh2.json \
        docs/img/cost_quality_public_fresh2.svg

Stdlib only and deterministic: the same input gives the same bytes. No API call.
Every number on the chart comes from the input file. A file whose `status` is not
LIVE is refused unless --allow-simulated is given; the chart footer then says SIMULATED.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from xml.sax.saxutils import escape

# ---- layout constants (all adjustable) ------------------------------------
WIDTH, HEIGHT = 880, 540
FONT = '-apple-system, "Segoe UI", Helvetica, Arial, sans-serif'
BG, BORDER = "#fcfcfb", "#e6e5e0"
INK, INK2 = "#0b0b0b", "#52514e"
GRID = "#e6e5e0"
LINE_COLOUR = "#8a8985"
BLUE, ORANGE = "#2a78d6", "#eb6834"
DARK = "#52514e"

PLOT_L, PLOT_T, PLOT_R, PLOT_B = 76, 88, 700, 452
X_MIN, X_MAX = 0.02, 3.00
X_TICKS = [0.03, 0.10, 0.30, 1.00, 3.00]
Y_MIN, Y_MAX = 0.76, 0.98
Y_TICKS = [0.76, 0.80, 0.84, 0.88, 0.92, 0.96]

TITLE_POS, SUBTITLE_POS, FOOTER_POS = (28, 38), (28, 60), (28, 524)
SUBTITLE = ("300 public tasks, real API calls, 25 Nov 2026. "
            "Up is better, left is cheaper. Cost axis is logarithmic.")
X_AXIS_TITLE = "Cost of answering all 300 tasks (list prices, log scale)"
Y_AXIS_TITLE = "Mean quality score (0 to 1)"
NEUTRAL_TITLE = "Cost against quality: the router and the baselines"
LINE_LABEL = "no-skill line: a coin toss between two models"

R_MARK, R_ROUTER = 5, 7
WHISKER_CAP = 8
CHAR_W = 0.533            # approximate glyph width as a fraction of font size (6.4px at 12px)
LABEL_SIZE, LINE_LABEL_SIZE = 12, 11
# The no-skill label sits below the line, starting right of the router whisker
# (centred above the midpoint it collided with two labels and the whisker).
LINE_LABEL_DX, LINE_LABEL_DY = 10, 22

LEGEND_X, LEGEND_MARK_X, LEGEND_TEXT_X, LEGEND_Y0, LEGEND_PITCH = 716, 724, 738, 100, 20
LEGEND_LINE_H = 14        # extra height for each wrapped legend line after the first
NOTE_GAP, NOTE_LINE_H, NOTE_SIZE = 16, 14, 11
NOTE_TEXT = "Blue bar: 99% range of the router's lead over the no-skill line"
EDGE_PAD = 8              # keep text at least this far inside the canvas

# arm name -> (anchor, dx, dy). dy is the text baseline offset from the mark centre.
LABEL_OFFSETS: dict[str, tuple[str, float, float]] = {
    "single:gpt-4o-mini": ("start", 10, 4),
    "single:claude-haiku-5-5": ("start", 10, 16),
    "single:deepseek-chat": ("start", 10, 16),
    "oracle:match-frontier": ("start", 10, 4),
    "oracle:best-answer": ("start", 10, 4),
    "router": ("end", -12, -14),
    "random": ("middle", 0, 20),
    "single:claude-sonnet-5-5": ("middle", 0, 20),
    "frontier:claude-opus-4-8": ("end", -10, -12),
}
DEFAULT_OFFSET = ("start", 10, 4)
FIXED_NAMES = {
    "router": "Router (default rule)",
    "random": "Random pick",
    "oracle:match-frontier": "Oracle: cheapest model as good as Opus",
    "oracle:best-answer": "Oracle: best answer",
}


# ---- helpers ----------------------------------------------------------------
def sx(cost: float) -> float:
    f = (math.log(cost) - math.log(X_MIN)) / (math.log(X_MAX) - math.log(X_MIN))
    return PLOT_L + f * (PLOT_R - PLOT_L)


def sy(q: float) -> float:
    return PLOT_B - (q - Y_MIN) / (Y_MAX - Y_MIN) * (PLOT_B - PLOT_T)


def n(v: float) -> str:
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def money(c: float) -> str:
    return f"${c:.3f}" if c < 0.10 else f"${c:.2f}"


def text_w(s: str, size: float) -> float:
    return len(s) * size * CHAR_W


def wrap(s: str, max_px: float, size: float) -> list[str]:
    limit = max(1, int(max_px / (size * CHAR_W)))
    lines: list[str] = []
    cur = ""
    for word in s.split():
        trial = f"{cur} {word}".strip()
        if len(trial) <= limit or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def display(arm: dict, names: dict) -> str:
    nm = arm["name"]
    if nm in FIXED_NAMES:
        return FIXED_NAMES[nm]
    model = nm.split(":", 1)[1]
    return names.get(model, model)


def make_title(data: dict) -> str:
    rv = data["router_vs_no_skill"]
    model = rv["a"]
    r = rv["router_cost"] / data["versus_single"]["models"][model]["cost"]
    call = data["versus_single"]["models"][model]["quality_call"]
    if call != "not-separable":
        return NEUTRAL_TITLE
    ratio = "a sixth" if 5.5 <= r < 6.5 else f"1/{round(r)}"
    return f"On this task set, one cheap model matched the router at {ratio} of its cost"


def t(x, y, s, size, fill, anchor="start", weight=None, extra="") -> str:
    w = f' font-weight="{weight}"' if weight else ""
    return (f'<text x="{n(x)}" y="{n(y)}" font-size="{size}"{w} fill="{fill}" '
            f'text-anchor="{anchor}"{extra}>{escape(s)}</text>')


def box(x, y, s, size, anchor):
    w = text_w(s, size)
    x0 = x if anchor == "start" else x - w if anchor == "end" else x - w / 2
    return (x0, y - size * 0.85, x0 + w, y + size * 0.25)


def overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ---- chart ------------------------------------------------------------------
def build_svg(data: dict, allow_simulated: bool = False) -> str:
    status = data.get("status")
    if status != "LIVE" and not allow_simulated:
        raise ValueError(f"input status is {status!r}, not LIVE; pass --allow-simulated to draw it anyway")
    simulated = status != "LIVE"

    names = data["display_names"]
    arms = data["arms"]
    rv = data["router_vs_no_skill"]
    title = make_title(data)
    out: list[str] = []
    boxes: list[tuple[str, tuple[float, float, float, float]]] = []

    # accessibility text
    desc = " ".join(
        f"{display(a, names)} cost ${a['total_cost']:.4f} and scored {a['mean_quality']:.3f}."
        for a in arms)
    desc = (f"Scatter of cost against mean quality for {len(arms)} arms on 300 tasks. " + desc)

    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" '
               f'role="img" aria-labelledby="cqc-title cqc-desc" font-family=\'{FONT}\'>')
    out.append(f'<title id="cqc-title">{escape(title)}</title>')
    out.append(f'<desc id="cqc-desc">{escape(desc)}</desc>')
    out.append(f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{HEIGHT - 1}" rx="8" ry="8" '
               f'fill="{BG}" stroke="{BORDER}" stroke-width="1"/>')
    out.append(t(*TITLE_POS, title, 18, INK, weight=600))
    out.append(t(*SUBTITLE_POS, SUBTITLE, 13, INK2))

    # grid + ticks
    for v in X_TICKS:
        x = sx(v)
        out.append(f'<line x1="{n(x)}" y1="{PLOT_T}" x2="{n(x)}" y2="{PLOT_B}" stroke="{GRID}" stroke-width="1"/>')
        out.append(t(x, PLOT_B + 18, f"${v:.2f}", 12, INK2, "middle"))
    for v in Y_TICKS:
        y = sy(v)
        out.append(f'<line x1="{PLOT_L}" y1="{n(y)}" x2="{PLOT_R}" y2="{n(y)}" stroke="{GRID}" stroke-width="1"/>')
        out.append(t(PLOT_L - 10, y + 4, f"{v:.2f}", 12, INK2, "end"))
    out.append(f'<line x1="{PLOT_L}" y1="{PLOT_B}" x2="{PLOT_R}" y2="{PLOT_B}" stroke="{GRID}" stroke-width="1"/>')
    out.append(f'<line x1="{PLOT_L}" y1="{PLOT_T}" x2="{PLOT_L}" y2="{PLOT_B}" stroke="{GRID}" stroke-width="1"/>')
    out.append(t((PLOT_L + PLOT_R) / 2, PLOT_B + 42, X_AXIS_TITLE, 12, INK2, "middle"))
    cy = (PLOT_T + PLOT_B) / 2
    out.append(t(22, cy, Y_AXIS_TITLE, 12, INK2, "middle", extra=f' transform="rotate(-90 22 {n(cy)})"'))

    router = next(a for a in arms if a["kind"] == "router")
    # no-skill line (under marks)
    hull = data["no_skill_hull"]
    pts = " ".join(f"{n(sx(h['cost']))},{n(sy(h['quality']))}" for h in hull)
    out.append(f'<polyline points="{pts}" fill="none" stroke="{LINE_COLOUR}" stroke-width="1.5" '
               f'stroke-dasharray="5 4"/>')
    ha = next(h for h in hull if h["model"] == rv["a"])
    hb = next(h for h in hull if h["model"] == rv["b"])
    mid_y = (sy(ha["quality"]) + sy(hb["quality"])) / 2
    lx = sx(router["total_cost"]) + LINE_LABEL_DX   # just right of the router whisker
    ly = mid_y + LINE_LABEL_DY
    out.append(t(lx, ly, LINE_LABEL, LINE_LABEL_SIZE, INK2, "start"))
    boxes.append((LINE_LABEL, box(lx, ly, LINE_LABEL, LINE_LABEL_SIZE, "start")))

    # router whisker (under the router circle, over the line)
    rx = sx(router["total_cost"])
    y_lo = sy(router["mean_quality"] + rv["lo"])
    y_hi = sy(router["mean_quality"] + rv["hi"])
    h = WHISKER_CAP / 2
    out.append(f'<path d="M{n(rx)} {n(y_hi)}V{n(y_lo)}M{n(rx - h)} {n(y_hi)}H{n(rx + h)}'
               f'M{n(rx - h)} {n(y_lo)}H{n(rx + h)}" fill="none" stroke="{BLUE}" stroke-width="1.5"/>')

    # marks and labels
    mark_boxes = []
    for a in arms:
        x, y = sx(a["total_cost"]), sy(a["mean_quality"])
        k = a["kind"]
        rr = (R_ROUTER if k == "router" else R_MARK) + 1
        mark_boxes.append((f"mark {a['name']}", (x - rr, y - rr, x + rr, y + rr)))
        if k in ("single", "frontier"):
            out.append(f'<circle cx="{n(x)}" cy="{n(y)}" r="{R_MARK}" fill="{DARK}" stroke="{BG}" stroke-width="2"/>')
        elif k == "router":
            out.append(f'<circle cx="{n(x)}" cy="{n(y)}" r="{R_ROUTER}" fill="{BLUE}" stroke="{BG}" stroke-width="2"/>')
        elif k == "oracle":
            out.append(f'<circle cx="{n(x)}" cy="{n(y)}" r="{R_MARK}" fill="{BG}" stroke="{ORANGE}" stroke-width="2"/>')
        elif k == "random":
            out.append(f'<circle cx="{n(x)}" cy="{n(y)}" r="{R_MARK}" fill="{BG}" stroke="{DARK}" stroke-width="2"/>')
        else:
            raise ValueError(f"unknown arm kind {k!r}")
    for a in arms:
        x, y = sx(a["total_cost"]), sy(a["mean_quality"])
        anchor, dx, dy = LABEL_OFFSETS.get(a["name"], DEFAULT_OFFSET)
        label = f"{display(a, names)} · {money(a['total_cost'])} · {a['mean_quality']:.3f}"
        isr = a["kind"] == "router"
        out.append(t(x + dx, y + dy, label, LABEL_SIZE, INK if isr else INK2, anchor,
                     weight=600 if isr else None))
        boxes.append((label, box(x + dx, y + dy, label, LABEL_SIZE, anchor)))

    # legend
    legend = [
        ("Router", "fill", BLUE, None),
        ("One model for every task", "fill", DARK, None),
        ("Random pick", "ring", DARK, None),
        ("Oracle (a ceiling, not achievable)", "ring", ORANGE, None),
        ("No-skill line", "dash", None, None),
    ]
    ly0 = LEGEND_Y0
    for label, style, colour, _ in legend:
        lines = wrap(label, WIDTH - LEGEND_TEXT_X - EDGE_PAD, 12)
        cyy = ly0 - 4
        if style == "fill":
            out.append(f'<circle cx="{LEGEND_MARK_X}" cy="{n(cyy)}" r="{R_MARK}" fill="{colour}" stroke="{BG}" stroke-width="2"/>')
        elif style == "ring":
            out.append(f'<circle cx="{LEGEND_MARK_X}" cy="{n(cyy)}" r="{R_MARK}" fill="{BG}" stroke="{colour}" stroke-width="2"/>')
        else:
            out.append(f'<line x1="{LEGEND_MARK_X - 10}" y1="{n(cyy)}" x2="{LEGEND_MARK_X + 10}" y2="{n(cyy)}" '
                       f'stroke="{LINE_COLOUR}" stroke-width="1.5" stroke-dasharray="5 4"/>')
        for i, ln in enumerate(lines):
            yy = ly0 + i * LEGEND_LINE_H
            out.append(t(LEGEND_TEXT_X, yy, ln, 12, INK2))
            boxes.append((ln, box(LEGEND_TEXT_X, yy, ln, 12, "start")))
        ly0 += LEGEND_PITCH + (len(lines) - 1) * LEGEND_LINE_H
    ny = ly0 - LEGEND_PITCH + 4 + NOTE_GAP + 12  # first note baseline below the legend end
    for i, ln in enumerate(wrap(NOTE_TEXT, WIDTH - LEGEND_X - EDGE_PAD, NOTE_SIZE)):
        yy = ny + i * NOTE_LINE_H
        out.append(t(LEGEND_X, yy, ln, NOTE_SIZE, INK2))
        boxes.append((ln, box(LEGEND_X, yy, ln, NOTE_SIZE, "start")))

    # footer
    foot = (f"Source: data/baseline_ladder_public_fresh2.json · run groups "
            f"{data['router_run_group']} and {data['baseline_run_group']}")
    if simulated:
        foot += " · SIMULATED"
    out.append(t(*FOOTER_POS, foot, 11, INK2))
    boxes.append((foot, box(FOOTER_POS[0], FOOTER_POS[1], foot, 11, "start")))
    out.append("</svg>")

    # overlap and bounds check
    problems = []
    for lab, b in boxes:
        if b[0] < EDGE_PAD or b[2] > WIDTH - EDGE_PAD or b[1] < 0 or b[3] > HEIGHT:
            problems.append(f"label leaves the canvas: {lab!r}")
    for lab, b in boxes:
        for mlab, mb in mark_boxes:
            if overlap(b, mb):
                problems.append(f"label covers a mark: {lab!r} and {mlab!r}")
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if overlap(boxes[i][1], boxes[j][1]):
                problems.append(f"labels overlap: {boxes[i][0]!r} and {boxes[j][0]!r}")
    if problems:
        raise RuntimeError("label layout check failed:\n  " + "\n  ".join(problems))
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--allow-simulated", action="store_true")
    args = ap.parse_args(argv)
    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    try:
        svg = build_svg(data, args.allow_simulated)
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    Path(args.output).write_text(svg, encoding="utf-8")
    print(f"wrote {args.output} ({len(svg)} bytes); label check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
