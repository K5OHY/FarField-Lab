"""Beyond the shared receivers on the Compare page: who heard only one antenna, DX (receivers on other continents), and the result
split by where a directional antenna points."""
import math
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import compare_reach as cr  # noqa: E402
from views import test_link  # noqa: E402
import charts  # noqa: E402

NAMES = {"A": "Vertical", "B": "Doublet"}
CONT = {"W1AW": "NA", "K6XX": "NA", "VE7Y": "NA", "VK6PVL": "OC", "VK5ARG": "OC", "EA8/DF4UE": "AF", "DL1X": "EU"}


def _table(rows):
    """rows: (receiver, km, bearing, snr)"""
    return pd.DataFrame([(r, s, 4, km, b) for r, km, b, s in rows],
                        columns=["skimmer", "snr", "spots", "km", "bearing"]).set_index("skimmer")


def _shared(rows):
    """rows: (receiver, bearing, delta A minus B)"""
    return pd.DataFrame([(r, b, d) for r, b, d in rows], columns=["skimmer", "bearing_a", "delta"]).set_index("skimmer")


class OffAim(unittest.TestCase):
    def test_wire_broadside_is_zero_and_the_ends_ninety(self):
        off = cr.off_aim([45, 225, 315, 135, 0], 315, cr.WIRE)   # a wire running NW-SE
        self.assertEqual([round(x) for x in off], [0, 0, 90, 90, 45])

    def test_beam_front_and_back(self):
        off = cr.off_aim([45, 225, 90, 350], 45, cr.BEAM)
        self.assertEqual([round(x) for x in off], [0, 180, 45, 55])


class AimBreakdown(unittest.TestCase):
    def test_groups_count_each_side_and_average_the_difference(self):
        ta = _table([("R1", 2000, 45, -10), ("R2", 2000, 50, -12), ("R3", 2000, 315, -8), ("R4", 1500, 300, -9)])
        tb = _table([("R1", 2000, 45, -6), ("R2", 2000, 50, -8), ("R3", 2000, 315, -12), ("R5", 2500, 40, -15)])
        shared = _shared([("R1", 45, -4.0), ("R2", 50, -4.0), ("R3", 315, 4.0)])
        t = cr.aim_breakdown(ta, tb, shared, 315, cr.WIRE).set_index("label")
        side, ends = t.loc["Broadside"], t.loc["Off the ends"]
        self.assertEqual((side["a"], side["b"], side["only_b"], side["compared"]), (2, 3, 1, 2))
        self.assertAlmostEqual(side["delta"], -4.0)
        self.assertEqual((ends["a"], ends["b"], ends["only_a"], ends["compared"]), (2, 1, 1, 1))
        self.assertTrue(math.isnan(side["lo"]))   # two receivers: too few for a range

    def test_summary_line_names_the_winner_in_each_group(self):
        ta = _table([(f"S{i}", 2000, 45, -10) for i in range(5)] + [(f"E{i}", 2000, 315, -10) for i in range(5)])
        shared = _shared([(f"S{i}", 45, -3.0 - 0.1 * i) for i in range(5)] + [(f"E{i}", 315, 4.0 + 0.1 * i) for i in range(5)])
        t = cr.aim_breakdown(ta, ta, shared, 315, cr.WIRE)
        line = cr.aim_point(t, NAMES, "B", cr.WIRE, 315)
        self.assertIn("Broadside: Doublet +3.2 dB (5 receivers)", line)
        self.assertIn("Off the ends: Vertical +4.2 dB (5 receivers)", line)
        self.assertIn("In between: none compared", line)
        self.assertIn("NW–SE", line)


class OnlyOneAndDx(unittest.TestCase):
    def setUp(self):
        self.ta = _table([("W1AW", 2500, 60, -10), ("K6XX", 1800, 300, -8), ("VE7Y", 2600, 330, -15), ("VK5ARG", 14400, 249, -24)])
        self.tb = _table([("W1AW", 2500, 60, -7), ("K6XX", 1800, 300, -12), ("VK5ARG", 14400, 249, -22),
                          ("VK6PVL", 16400, 260, -25), ("EA8/DF4UE", 8200, 66, -26)])
        self.shared = _shared([("W1AW", 60, -3.0), ("K6XX", 300, 4.0), ("VK5ARG", 249, -2.0)])

    def test_only_one_is_farthest_first(self):
        a, b = cr.only_one(self.ta, self.tb, CONT.get)
        self.assertEqual(list(a.index), ["VE7Y"])
        self.assertEqual(list(b.index), ["VK6PVL", "EA8/DF4UE"])
        self.assertEqual(list(b["continent"]), ["OC", "AF"])
        self.assertEqual(b.loc["VK6PVL", "compass"], "W")

    def test_dx_counts_other_continents_only(self):
        dx = cr.dx_breakdown(self.ta, self.tb, self.shared, "NA", CONT.get)
        t = dx["total"]
        self.assertEqual((t["a"], t["b"], t["only_a"], t["only_b"], t["compared"]), (1, 3, 0, 2, 1))
        self.assertEqual(list(dx["rows"]["label"]), ["Oceania", "Africa"])
        self.assertEqual(list(dx["only_b"].index), ["VK6PVL", "EA8/DF4UE"])
        line = cr.dx_point(dx, NAMES, units="km")
        self.assertIn("1 DX receiver heard Vertical, 3 heard Doublet", line)
        self.assertIn("VK6PVL (16,400 km) only Doublet", line)
        self.assertIn("too few to compare strength", line)

    def test_no_home_continent_means_no_dx(self):
        self.assertIsNone(cr.dx_breakdown(self.ta, self.tb, self.shared, "", CONT.get))
        self.assertIsNone(cr.dx_point(None, NAMES))

    def test_continent_from_callsign(self):
        self.assertEqual(cr.continent_of("K5OHY"), "NA")
        self.assertEqual(cr.continent_of("VK7JJ"), "OC")
        self.assertEqual(cr.continent_of("EA8/DF4UE"), "AF")


class QuickLook(unittest.TestCase):
    def test_bars_mark_sure_and_not_sure(self):
        rows = [{"label": "Overall", "n": 168, "delta": -1.0, "lo": -2.9, "hi": 0.9, "first": True},
                {"label": "Off the ends", "n": 48, "delta": 4.2, "lo": 3.3, "hi": 5.1},
                {"label": "DX", "n": 2, "delta": -1.0, "lo": math.nan, "hi": math.nan}]
        html = charts.quick_bars_html(rows, NAMES)
        self.assertIn("Vertical louder", html)
        self.assertIn("Doublet louder", html)
        self.assertIn("Vertical +4.2 dB", html)  # each row names its winner
        self.assertIn("Doublet +1.0 dB", html)
        self.assertIn(charts.COLOR_A, html.split("Off the ends")[1].split("DX")[0])  # A (Vertical) louder there, so blue
        self.assertEqual(html.count("✓"), 1)
        self.assertNotIn("?", html)  # not sure = grey, no mark

    def test_direction_rows_use_45_degree_sectors(self):
        shared = _shared([(f"R{i}", 40 + i, -3.0 - 0.2 * i) for i in range(5)] + [("W1", 300, 5.0)])
        rows = cr.direction_rows(shared, ["NE", "NW"])
        self.assertEqual([(r["label"], r["n"]) for r in rows], [("Toward NE", 5), ("Toward NW", 1)])
        self.assertAlmostEqual(rows[0]["delta"], -3.4)
        self.assertTrue(math.isnan(rows[1]["lo"]))

    def test_best_one_side_dx_is_farthest_first_across_both_sides(self):
        ta = _table([("VK5ARG", 14400, 249, -24), ("DL1X", 8000, 40, -20)])
        tb = _table([("VK6PVL", 16400, 260, -25), ("EA8/DF4UE", 8200, 66, -26)])
        dx = cr.dx_breakdown(ta, tb, _shared([]), "NA", CONT.get)
        self.assertEqual([(s, rx) for s, rx, _ in cr.best_one_side_dx(dx)], [("B", "VK6PVL"), ("A", "VK5ARG"), ("B", "EA8/DF4UE")])
        self.assertEqual(cr.best_one_side_dx(None), [])

    def test_the_rose_draws_with_and_without_an_antenna(self):
        import compare_stats as cs
        adv = cs.direction_advantage(_shared([("R1", 45, -3.0), ("R2", 315, 4.0)]), 45)
        for args in ((None, None), (315, "wire"), (45, "beam")):
            self.assertIsNotNone(charts.quick_rose(adv, *args))


class AimInTheLink(unittest.TestCase):
    def test_a_link_carries_the_antenna_and_its_bearing(self):
        ss = {}
        test_link.read(ss, {"aim": "B-wire-315"})
        self.assertEqual((ss["cmp_aim_side"], ss["cmp_aim_deg"]), ("B", 315))
        self.assertEqual(test_link.params(ss, "mi")["aim"], "B-wire-315")

    def test_a_bad_value_is_ignored(self):
        for bad in ("C-wire-10", "A-loop-10", "A-beam-400", "A-beam-"):
            ss = {}
            test_link.read(ss, {"aim": bad})
            self.assertNotIn("cmp_aim_side", ss)

    def test_neither_leaves_it_out(self):
        self.assertNotIn("aim", test_link.params({"cmp_aim_side": "Neither"}, "mi"))



class DirectionButtons(unittest.TestCase):
    def test_a_button_lights_for_its_direction_either_way_round(self):
        from views.compare_view import _aim_pick_label
        self.assertEqual(_aim_pick_label(315, beam=False), "SE–NW")  # a wire running NW–SE is the same wire
        self.assertEqual(_aim_pick_label(135, beam=False), "SE–NW")
        self.assertEqual(_aim_pick_label(90, beam=True), "E")
        self.assertIsNone(_aim_pick_label(300, beam=False))  # fine-tuned off every button: none lit

    def test_the_map_draws_a_wire_and_a_beam(self):
        from world_map import aim_preview_figure
        for kind, deg in (("wire", 315), ("beam", 45)):
            self.assertIsNotNone(aim_preview_figure(31.98, -102.13, "K5OHY", deg, kind, charts.COLOR_B))



class LeftOutStations(unittest.TestCase):
    """Stations that heard both but the Receiver by receiver setting left out (too few reports) still show, faintly."""

    def test_a_distance_range_only_they_heard_is_not_empty(self):
        import compare_stats as cs
        ta = _table([("R1", 1800, 45, -10), ("R2", 1900, 50, -12), ("VK6X", 15000, 250, -20)])
        tb = _table([("R1", 1800, 45, -6), ("R2", 1900, 50, -8), ("VK6X", 15000, 250, -16)])
        shared = pd.DataFrame({"delta": [-4.0, -4.0], "km_a": [1800, 1900], "bearing_a": [45, 50]}, index=["R1", "R2"])
        left = pd.DataFrame({"delta": [-4.0], "km_a": [15000], "bearing_a": [250]}, index=["VK6X"])
        dist = cs.distance_breakdown(ta, tb, shared, "km", left=left)
        far = dist.iloc[-1]
        self.assertEqual((far["shared"], far["left"]), (0, 1))
        self.assertAlmostEqual(far["left_delta"], -4.0)
        fig = charts.distance_chart(dist, NAMES)
        texts = " ".join(t.get_text() for t in fig.axes[0].texts)
        self.assertIn("1 heard both, few reports", texts)
        self.assertNotIn("no receiver heard both", texts)
        table = charts.breakdown_table(dist, NAMES, "Distance", "receiver").data
        self.assertIn("(B +4.0, few reports)", list(table["Stronger by (dB)"]))

    def test_dx_and_quick_look_show_them_marked_few(self):
        ta = _table([("W1AW", 1500, 45, -10), ("VK6PVL", 15000, 250, -20)])
        tb = _table([("W1AW", 1500, 45, -8), ("VK6PVL", 15000, 250, -17)])
        shared = _shared([("W1AW", 45, -2.0)])
        left = pd.DataFrame({"delta": [-3.0], "bearing_a": [250], "km_a": [15000]}, index=["VK6PVL"])
        dx = cr.dx_breakdown(ta, tb, shared, "NA", continent=CONT.get, left=left)
        self.assertEqual((dx["total"]["compared"], dx["total"]["left"]), (0, 1))
        row = cr._group_row(dict(dx["total"], label="DX"))
        self.assertTrue(row["few"])
        html = charts.quick_bars_html([row], NAMES)
        self.assertIn("(Doublet +3.0 dB)", html)
        self.assertIn("dashed", html)

if __name__ == "__main__":
    unittest.main()
