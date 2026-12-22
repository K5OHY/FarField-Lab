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
LOCS = {"R1": (40.0, -100.0), "R2": (35.0, -90.0), "R3": (45.0, -110.0), "R4": (47.0, -95.0)}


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
        self.assertEqual(view.loc["R2", charts.CLEAR_COL], "not clear")
        self.assertEqual(view.loc["R4", charts.CLEAR_COL], "few")
        self.assertEqual(view.loc["R4", charts.RANGE_COL], "")
        self.assertTrue(view.loc["R1", charts.RANGE_COL].startswith("+"))

    def test_table_without_ranges_is_unchanged(self):
        view = charts.head_to_head_table(self.shared, "km").data
        self.assertNotIn(charts.RANGE_COL, view.columns)

    def test_rows_sorted_by_direction_with_places(self):
        rows = charts.range_rows(self.shared, self.ranges, NAMES, "km", LOCS)
        self.assertEqual(list(rows["receiver"]), ["R1", "R2", "R3", "R4"])  # N, E, W, NW
        self.assertEqual(list(rows["octant"]), ["N", "E", "W", "NW"])
        self.assertEqual(rows.loc[0, "colour"], charts.COLOR_B)
        self.assertEqual(rows.loc[2, "colour"], charts.COLOR_A)
        self.assertEqual(rows.loc[3, "verdict"], "too few reports for a range")
        self.assertAlmostEqual(rows.loc[0, "lat"], 40.0)
        without = charts.range_rows(self.shared, self.ranges, NAMES, "km", {"R1": (40.0, -100.0)})
        self.assertEqual(list(without["receiver"]), ["R1"])  # receivers with no known place stay off the map

    def test_rows_chart_has_click_selection(self):
        spec = charts.receiver_rows_chart(charts.range_rows(self.shared, self.ranges, NAMES, "km"), NAMES).to_dict()
        self.assertIn(charts.RANGE_PICK, [p["name"] for p in spec["params"]])
        self.assertEqual(len(next(iter(spec["datasets"].values()))), 4)

    def test_map_has_pickable_layer_and_safe_tooltip(self):
        import json
        names = {"A": "<b>whip</b>", "B": "Vertical"}
        rows = charts.range_rows(self.shared, self.ranges, names, "km", LOCS)
        deck = json.loads(charts.receiver_map_deck(rows, (39.0, -77.0)).to_json())
        layer = next(lay for lay in deck["layers"] if lay.get("id") == charts.RANGE_PICK)
        self.assertTrue(layer["pickable"])
        self.assertEqual(charts.TOOLTIP_HTML, "<b>{receiver}</b><br/>{tip_gain}<br/>{verdict}<br/>{tip_where}")  # names go in as fields
        self.assertIn("<b>whip</b> clearly stronger", set(rows["verdict"]))  # left as typed: the map shows field values as text

    def test_map_view_fits_the_points(self):
        v = charts._fit_view([30, 50], [-120, -75], 900, 520)
        self.assertAlmostEqual(v.longitude, -97.5)
        self.assertTrue(30 < v.latitude < 50)
        self.assertTrue(2 < v.zoom < 4.5, v.zoom)

    def test_click_picks_a_receiver_and_resets_the_charts(self):
        from unittest import mock
        from views import compare_view
        state = {}
        with mock.patch.object(compare_view.st, "session_state", state):
            self.assertFalse(compare_view._pick_from_click([]))
            self.assertNotIn("rx_pick", state)
            self.assertTrue(compare_view._pick_from_click([{"receiver": "R3"}]))
            self.assertEqual((state["rx_pick"], state["_rx_clicks"]), ("R3", 1))  # new chart keys: the click does not linger
            self.assertTrue(compare_view._pick_from_click([{"receiver": "R1"}]))
            self.assertEqual((state["rx_pick"], state["_rx_clicks"]), ("R1", 2))

    def test_note_counts_and_directions(self):
        from views.compare_view import _direction_ranges_note
        note = _direction_ranges_note(self.shared, self.ranges, NAMES, "receiver")
        self.assertTrue(note.startswith("Vertical clearly stronger at 1 (N); Whip clearly stronger at 1 (W); can't tell at 1; "
                                        "too few reports at 1."), note)


if __name__ == "__main__":
    unittest.main()


def _every(gains_by_bearing):
    """A per-receiver table like station_gains gives: gap is A minus B, so B minus A is the gain."""
    rows = [(f"R{i}", b, -g) for i, (b, g) in enumerate(gains_by_bearing)]
    return pd.DataFrame({"bearing_a": [r[1] for r in rows], "gap": [r[2] for r in rows], "km_a": 1000.0},
                        index=[r[0] for r in rows])


class DirectionVerdictAndHeadlines(unittest.TestCase):
    def test_group_verdict(self):
        self.assertEqual(cs.group_verdict(0, math.nan, math.nan), "none")
        self.assertEqual(cs.group_verdict(3, 1.0, 5.0), "too few (3)")
        self.assertEqual(cs.group_verdict(6, 1.0, 5.0), "B better")
        self.assertEqual(cs.group_verdict(6, -5.0, -1.0), "A better")
        self.assertEqual(cs.group_verdict(6, -1.0, 2.0), "can't tell")

    def test_best_directions_each_way(self):
        every = _every([(270, g) for g in (5, 6, 7, 6, 5)] + [(90, g) for g in (-3, -4, -5, -4)] + [(0, g) for g in (9, -9, 8, -8)])
        best = cs.best_directions(every)
        self.assertEqual(best["B"]["group"], "W")
        self.assertEqual(best["A"]["group"], "E")  # N has a big but unclear average, so it is not picked

    def test_headlines_with_no_clear_a_direction(self):
        from views.compare_view import _direction_headlines
        every = _every([(270, g) for g in (5, 6, 7, 6, 5)])
        (lb, vb, nb), (la, va, na) = _direction_headlines(every, NAMES, "receiver")
        self.assertEqual((lb, vb), ("Vertical best toward", "W +5.8 dB"))
        self.assertIn("5 receivers", nb)
        self.assertEqual((la, va), ("Whip best toward", "–"))
        self.assertIn("A is clearly ahead", na)

    def test_summary_table_has_verdict(self):
        from views.compare_view import _gain_summary_view
        every = _every([(270, g) for g in (5, 6, 7, 6, 5)] + [(90, 2)])
        view = _gain_summary_view(cs.gain_summary(every, "octant"), "Direction", "receiver", "octant").set_index("Direction")
        self.assertEqual(view.loc["W (247.5°–292.5°)", "Verdict"], "B better")
        self.assertEqual(view.loc["E (67.5°–112.5°)", "Verdict"], "too few (1)")
        self.assertEqual(view.loc["N (337.5°–22.5°)", "Verdict"], "none")


class PolarChart(unittest.TestCase):
    def test_polar_chart_places_and_picks(self):
        a = _spots([("R1", -20), ("R1", -19), ("R1", -21), ("R2", -10), ("R2", -14), ("R2", -12)])
        b = _spots([("R1", -10), ("R1", -11), ("R1", -9), ("R2", -11), ("R2", -13), ("R2", -12)])
        shared = pd.DataFrame({"km_a": [800.0, 3000.0], "bearing_a": [90.0, 180.0]}, index=["R1", "R2"])
        rows = charts.range_rows(shared, cs.receiver_ranges(a, b, ["R1", "R2"]), NAMES, "km")
        spec = charts.receiver_polar_chart(rows, NAMES, "km").to_dict()
        self.assertIn(charts.RANGE_PICK, [p["name"] for p in spec["params"]])
        dots = next(v for v in spec["datasets"].values() if v and "receiver" in v[0])
        r1, r2 = (next(d for d in dots if d["receiver"] == c) for c in ("R1", "R2"))
        self.assertAlmostEqual(r1["y"], 0.0, places=6)   # due east: on the x axis, to the right
        self.assertGreater(r1["x"], 0)
        self.assertAlmostEqual(r2["x"], 0.0, places=6)   # due south: below the centre, and farther out
        self.assertLess(r2["y"], -r1["x"])
        self.assertGreater(r1["sure"], r2["sure"])        # R2's range crosses 0, so it is drawn faint


class LatestRoundByCall(unittest.TestCase):
    def test_last_run_on_each_callsign(self):
        from views.compare_view import _latest_round_by_call
        calls = ["X/1"] * 2 + ["X/0"] * 3 + ["X/1"] * 4        # an older run on /1, then 3 on /0, then 4 on /1
        times = pd.date_range("2026-12-08 02:00", periods=len(calls), freq="2min")
        spots = pd.DataFrame({"time": times, "dx": calls, "spotter": "R1"})
        stamps = list(times)
        self.assertEqual(_latest_round_by_call(spots, stamps, "X/0", "X/1"), 8)   # 3 + 4 = 7, rounded up to 8
        self.assertIsNone(_latest_round_by_call(spots[spots["dx"] == "X/1"], stamps[-4:], "X/0", "X/1"))
