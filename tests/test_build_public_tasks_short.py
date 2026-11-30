"""Offline test for the opt-in --allow-short-ifeval row selection. No network."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import build_public_tasks as b  # noqa: E402

DATASET = "google/IFEval"


def run(n, allow, total=10):
    rows = [{"row": {"i": i}} for i in range(total)]
    with mock.patch.object(b, "check_pin"), \
            mock.patch.object(b, "_get", return_value={"num_rows_total": total}), \
            mock.patch.object(b, "_page", return_value=rows), \
            contextlib.redirect_stdout(io.StringIO()) as out:
        got = b.sample(DATASET, n, lambda row, i: {"id": i}, allow)
    return got, out.getvalue()


class AllowShort(unittest.TestCase):
    def test_full_batch_unchanged_with_or_without_flag(self):
        a, out_a = run(8, False)
        c, out_c = run(8, True)
        self.assertEqual(a, c)
        self.assertEqual(len(a), 8)
        self.assertEqual(out_a + out_c, "")

    def test_short_stops_without_the_flag(self):
        with self.assertRaises(SystemExit):
            run(12, False)

    def test_short_returns_what_is_left_and_prints_shortfall(self):
        got, out = run(12, True)
        self.assertEqual(len(got), 10)
        self.assertEqual(len({t["id"] for t in got}), 10)
        self.assertIn("SHORTFALL", out)
        self.assertIn("2 short of 12", out)

    def test_batch_slice_takes_the_remainder(self):
        got, _ = run(12, True)
        self.assertEqual(len(got[8:]), 2)


if __name__ == "__main__":
    unittest.main()
