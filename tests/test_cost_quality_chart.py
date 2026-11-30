"""Tests for scripts/make_cost_quality_chart.py. Offline, no API call."""

import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "baseline_ladder_public_fresh2.json"
_spec = importlib.util.spec_from_file_location("make_cost_quality_chart", ROOT / "scripts" / "make_cost_quality_chart.py")
chart = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chart)

SVG_NS = "{http://www.w3.org/2000/svg}"


def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


class CostQualityChartTest(unittest.TestCase):
    def test_deterministic(self):
        self.assertEqual(chart.build_svg(load()), chart.build_svg(load()))

    def test_parses_as_xml_and_has_accessibility_text(self):
        root = ET.fromstring(chart.build_svg(load()))
        self.assertEqual(root.get("role"), "img")
        self.assertEqual(root.get("viewBox"), "0 0 880 540")
        self.assertIsNotNone(root.find(f"{SVG_NS}title"))
        desc = root.find(f"{SVG_NS}desc").text
        for arm in load()["arms"]:
            self.assertIn(f"{arm['mean_quality']:.3f}", desc)

    def test_every_arm_is_a_labelled_mark(self):
        data = load()
        svg = chart.build_svg(data)
        texts = [e.text for e in ET.fromstring(svg).iter(f"{SVG_NS}text")]
        for arm in data["arms"]:
            name = chart.display(arm, data["display_names"])
            label = next((t for t in texts if t and t.startswith(name + " ·")), None)
            self.assertIsNotNone(label, name)
            self.assertIn(f"{arm['mean_quality']:.3f}", label)

    def test_refuses_non_live(self):
        data = load()
        data["status"] = "SIMULATED"
        with self.assertRaises(ValueError):
            chart.build_svg(data)
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "in.json", Path(d) / "out.svg"
            src.write_text(json.dumps(data))
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertNotEqual(chart.main([str(src), str(out)]), 0)
            self.assertFalse(out.exists())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(chart.main([str(src), str(out), "--allow-simulated"]), 0)
            self.assertIn("SIMULATED", out.read_text())

    def test_live_chart_does_not_say_simulated(self):
        self.assertNotIn("SIMULATED", chart.build_svg(load()))

    def test_coordinates_follow_the_data(self):
        self.assertGreater(chart.sx(1.0), chart.sx(0.1))
        self.assertLess(chart.sy(0.90), chart.sy(0.80))  # SVG y grows downward
        data = load()
        svg = chart.build_svg(data)
        circles = {}
        for m in re.finditer(r'<circle cx="([\d.]+)" cy="([\d.]+)"', svg):
            circles[(float(m.group(1)), float(m.group(2)))] = 1
        by_cost = sorted(data["arms"], key=lambda a: a["total_cost"])
        xs = [chart.sx(a["total_cost"]) for a in by_cost]
        self.assertEqual(xs, sorted(xs))
        for a in data["arms"]:
            self.assertIn((round(chart.sx(a["total_cost"]), 1), round(chart.sy(a["mean_quality"]), 1)), circles)
        hi, lo = max(data["arms"], key=lambda a: a["mean_quality"]), min(data["arms"], key=lambda a: a["mean_quality"])
        self.assertLess(chart.sy(hi["mean_quality"]), chart.sy(lo["mean_quality"]))

    def test_title_is_generated_from_the_data(self):
        data = load()
        self.assertEqual(chart.make_title(data), "On this task set, one cheap model matched the router at a sixth of its cost")
        data["versus_single"]["models"][data["router_vs_no_skill"]["a"]]["quality_call"] = "router-better"
        self.assertEqual(chart.make_title(data), chart.NEUTRAL_TITLE)


if __name__ == "__main__":
    unittest.main()
