"""Each receiver's own 95% range of B minus A (Welch, unequal variance) on the Compare page's Receiver by receiver tab, and the
chart and note that show those ranges by direction."""
import math
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import charts  # noqa: E402
import compare_stats as cs  # noqa: E402

NAMES = {"A": "Whip", "B": "Vertical"}


def _spots(rows):
    return pd.DataFrame(rows, columns=["spotter", "snr"])


class WelchInterval(unittest.TestCase):
    def test_equal_spread_matches_hand_calculation(self):
        # means 2 and 5, variance 1 each: SE = sqrt(2/3), 4 degrees of freedom, t = 2.776
        diff, lo, hi = cs.welch_interval([1, 2, 3], [4, 5, 6])
        self.assertAlmostEqual(diff, 3.0)
        half = 2.7764451 * math.sqrt(2 / 3)
        self.assertAlmostEqual(lo, 3 - half, places=3)
        self.assertAlmostEqual(hi, 3 + half, places=3)

    def test_unequal_spread_uses_welch_degrees_of_freedom(self):
        # variances 3 (n=4) and 1 (n=3): Welch-Satterthwaite gives about 4.83 degrees of freedom
        a, b = [0, 0, 3, 3], [10, 11, 12]
        diff, lo, hi = cs.welch_interval(a, b)
        self.assertAlmostEqual(diff, 9.5)
        se = math.sqrt(3 / 4 + 1 / 3)
        df = (3 / 4 + 1 / 3) ** 2 / ((3 / 4) ** 2 / 3 + (1 / 3) ** 2 / 2)
        self.assertAlmostEqual(df, 4.83, places=2)
        self.assertAlmostEqual(hi - diff, cs.t_crit(df) * se, places=6)
        self.assertAlmostEqual(diff - lo, hi - diff, places=9)
        self.assertGreater(hi - diff, 1.96 * se)  # wider than a normal-curve range with so few reports

    def test_too_few_reports_gives_no_range(self):
        diff, lo, hi = cs.welch_interval([1, 2], [4, 5, 6])
        self.assertAlmostEqual(diff, 3.5)
        self.assertTrue(math.isnan(lo) and math.isnan(hi))

    def test_empty_side(self):
        self.assertTrue(all(math.isnan(v) for v in cs.welch_interval([], [1, 2, 3])))

    def test_no_spread(self):
        self.assertEqual(cs.welch_interval([1, 1, 1], [3, 3, 3]), (2.0, 2.0, 2.0))


class ReceiverRanges(unittest.TestCase):
    def setUp(self):
        self.a = _spots([("R1", -20), ("R1", -19), ("R1", -21), ("R2", -10), ("R2", -14), ("R2", -12),
                         ("R3", -5), ("R3", -6), ("R3", -7), ("R4", -8)])
        self.b = _spots([("R1", -10), ("R1", -11), ("R1", -9), ("R2", -11), ("R2", -13), ("R2", -12),
                         ("R3", -15), ("R3", -16), ("R3", -17), ("R4", -2), ("R4", -3), ("R4", -4)])

    def test_clear_each_way_unsure_and_few(self):
        r = cs.receiver_ranges(self.a, self.b, ["R1", "R2", "R3", "R4"])
        self.assertEqual(r.loc["R1", "clear"], "B")
        self.assertEqual(r.loc["R2", "clear"], "")
        self.assertEqual(r.loc["R3", "clear"], "A")
        self.assertTrue(pd.isna(r.loc["R4", "clear"]))
        self.assertAlmostEqual(r.loc["R1", "mean_gain"], 10.0)
        self.assertEqual((r.loc["R4", "n_a"], r.loc["R4", "n_b"]), (1, 3))

    def test_power_offset_moves_b(self):
        r = cs.receiver_ranges(self.a, self.b, ["R1"], offset=-3.0)
        self.assertAlmostEqual(r.loc["R1", "mean_gain"], 7.0)

    def test_receiver_missing_on_one_side(self):
        r = cs.receiver_ranges(self.a, self.b, ["ZZ9"])
        self.assertTrue(pd.isna(r.loc["ZZ9", "clear"]))
        self.assertTrue(math.isnan(r.loc["ZZ9", "mean_gain"]))


class RangeTableChartAndNote(unittest.TestCase):
    def setUp(self):
        a = _spots([("R1", -20), ("R1", -19), ("R1", -21), ("R2", -10), ("R2", -14), ("R2", -12),
                    ("R3", -5), ("R3", -6), ("R3", -7), ("R4", -8)])
        b = _spots([("R1", -10), ("R1", -11), ("R1", -9), ("R2", -11), ("R2", -13), ("R2", -12),
                    ("R3", -15), ("R3", -16), ("R3", -17), ("R4", -2), ("R4", -3), ("R4", -4)])
        self.ranges = cs.receiver_ranges(a, b, ["R1", "R2", "R3", "R4"])
        self.shared = pd.DataFrame({"km_a": [800, 1500, 2500, 400], "snr_a": [-20, -12, -6, -8], "snr_b": [-10, -12, -16, -3],
                                    "gap": [-10, 0, 10, -5], "bearing_a": [10, 95, 270, 300]},
                                   index=pd.Index(["R1", "R2", "R3", "R4"], name="spotter"))

    def test_table_has_range_columns(self):
        view = charts.head_to_head_table(self.shared, "km", self.ranges).data
        self.assertEqual(list(view.columns[1:4]), ["Gain B−A (dB)", charts.RANGE_COL, charts.CLEAR_COL])
        self.assertEqual(view.loc["R1", charts.CLEAR_COL], "B ✓")
        self.assertEqual(view.loc["R3", charts.CLEAR_COL], "A ✓")
        self.assertEqual(view.loc["R2", charts.CLEAR_COL], "?")
        self.assertEqual(view.loc["R4", charts.CLEAR_COL], "few")
        self.assertEqual(view.loc["R4", charts.RANGE_COL], "")
        self.assertTrue(view.loc["R1", charts.RANGE_COL].startswith("+"))

    def test_table_without_ranges_is_unchanged(self):
        view = charts.head_to_head_table(self.shared, "km").data
        self.assertNotIn(charts.RANGE_COL, view.columns)

    def test_chart_draws(self):
        fig = charts.receiver_range_chart(self.shared, self.ranges, NAMES)
        ax = fig.axes[0]
        self.assertEqual(ax.get_xlim(), (0.0, 360.0))
        self.assertGreater(ax.get_ylim()[1], 10)  # room for R1's +10 dB and its bar

    def test_chart_with_only_few_reports(self):
        few = self.ranges.loc[["R4"]]
        fig = charts.receiver_range_chart(self.shared, few, NAMES)
        self.assertEqual(len(fig.axes), 1)

    def test_note_counts_and_directions(self):
        from views.compare_view import _direction_ranges_note
        note = _direction_ranges_note(self.shared, self.ranges, NAMES, "receiver")
        self.assertTrue(note.startswith("Vertical clearly stronger at 1 (N); Whip clearly stronger at 1 (W); can't tell at 1; "
                                        "too few reports at 1."), note)


if __name__ == "__main__":
    unittest.main()
