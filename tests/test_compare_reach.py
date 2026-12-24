"""Beyond the shared receivers on the Compare page: who heard only one antenna, DX (receivers on other continents), and the result
split by where a directional antenna points."""
import math
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import compare_reach as cr  # noqa: E402
import compare_stats as cs  # noqa: E402
from views import test_link  # noqa: E402
import charts  # noqa: E402

NAMES = {"A": "Vertical", "B": "Doublet"}
HOME = (32.0, -102.0)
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


def _paired_test(bearings, round_offsets, receiver_offsets=(-1, 0, 1), heard=None):
    """An alternating test as (spots A, spots B, places): B reads -13 dB at every receiver, and A is that plus what its round and
    its receiver add. `heard` says which (receiver number, round) are there; everything when None."""
    from geographiclib.geodesic import Geodesic
    a, b, locs = [], [], {}
    for i, bearing in enumerate(bearings):
        g = Geodesic.WGS84.Direct(*HOME, bearing, 1.5e6)
        locs[f"R{i}"] = (g["lat2"], g["lon2"])
        for r, extra in enumerate(round_offsets):
            if heard is None or heard(i, r):
                t = pd.Timestamp("2026-01-01") + pd.Timedelta(minutes=4 * r)
                a.append((f"R{i}", -13.0 + extra + receiver_offsets[i % len(receiver_offsets)], t, "20m", float(r)))
                b.append((f"R{i}", -13.0, t + pd.Timedelta(minutes=2), "20m", float(r)))
    columns = ["spotter", "snr", "time", "band", "round"]
    return pd.DataFrame(a, columns=columns), pd.DataFrame(b, columns=columns), locs


class DirectionsKnowAboutFading(unittest.TestCase):
    """Fading moves every receiver at once, so a direction's range has to allow for it the way the whole test's does."""

    def _groups(self, a, b, locs, axis=0):
        an = cs.analyze(a, b, locs, HOME)
        return an, cr.aim_breakdown(an["ta"], an["tb"], an["shared"], axis, cr.WIRE, pairs=an["pairs"]).set_index("label")

    def test_all_receivers_in_one_group_get_the_range_of_the_whole_test(self):
        an, t = self._groups(*_paired_test(range(75, 99, 2), (3, -1, 1, 1)))                     # 12 receivers, all broadside to a north-south wire
        s, broadside = an["strength"], t.loc["Broadside"]
        self.assertEqual((broadside["compared"], s["n"]), (12, 12))
        self.assertEqual((broadside["delta"], broadside["lo"], broadside["hi"]), (s["mean"], s["lo"], s["hi"]))
        self.assertAlmostEqual(s["lo"], -1.60, places=2)
        self.assertAlmostEqual(s["hi"], 3.60, places=2)
        self.assertIsNone(cr.sure_side(broadside))                                                 # the receivers alone say +0.6 to +1.5, which looked sure
        toward_e = cr.direction_rows(an["shared"], ["E"], an["pairs"])[0]
        self.assertEqual((toward_e["lo"], toward_e["hi"]), (s["lo"], s["hi"]))
        dx = cr.dx_breakdown(an["ta"], an["tb"], an["shared"], "NA", lambda rx: "EU", pairs=an["pairs"])
        self.assertEqual((dx["total"]["lo"], dx["total"]["hi"]), (s["lo"], s["hi"]))

    def test_without_pairs_one_group_still_gets_the_range_of_the_whole_test(self):
        a, b, locs = _paired_test(range(75, 99, 2), (3, -1, 1, 1))
        an, t = self._groups(a.drop(columns="round"), b.drop(columns="round"), locs)
        self.assertIsNone(an["pairs"])
        self.assertEqual((t.loc["Broadside", "lo"], t.loc["Broadside", "hi"]), (an["strength"]["lo"], an["strength"]["hi"]))

    def test_swapping_the_antennas_only_turns_the_signs_round(self):
        a, b, locs = _paired_test(range(5, 180, 6), (4, 2, 3, 5), receiver_offsets=(-2, 0, 1, 3))
        (one, t1), (two, t2) = self._groups(a, b, locs), self._groups(b, a, locs)
        for label in t1.index:
            g, h = t1.loc[label], t2.loc[label]
            self.assertEqual(g["compared"], h["compared"])
            for x, y in ((g["delta"], -h["delta"]), (g["lo"], -h["hi"]), (g["hi"], -h["lo"])):
                self.assertAlmostEqual(x, y, places=9)
            self.assertEqual({"A": "B", "B": "A", None: None}[cr.sure_side(g)], cr.sure_side(h))

    def test_a_small_group_counts_every_round_it_was_heard_in(self):
        a, b, locs = _paired_test(range(80, 100, 5), (6, -4, 5, -3), heard=lambda i, r: (i + r) % 2 == 0)      # 4 receivers, 2 of them in each round
        pairs = cs.pair_differences(a, b)
        self.assertEqual(len(cs.group_round_means(pairs, list(locs))), 4)
        lo, hi = cs.strength_range(cs.analyze(a, b, locs, HOME)["shared"]["delta"], pairs)
        self.assertTrue(lo < 0 < hi)

    def test_an_unsure_lead_does_not_become_a_call_for_the_other_side(self):
        # B is louder at the 4 that heard both, but not surely; A was heard by many more. Neither is called.
        both = [(f"R{i}", 1000, 45, -10) for i in range(4)]
        ta, tb = _table(both + [(f"X{i}", 1000, 45, -20) for i in range(10)]), _table(both)
        shared = pd.DataFrame({"delta": [-1.0, -3.0, -3.0, -9.0], "bearing_a": 45.0, "km_a": 1000.0}, index=[r for r, *_ in both])
        row = cs.direction_breakdown(ta, tb, shared).set_index("label").loc["NE"]
        self.assertEqual((row["call"], row["hint"]), ("", ""))

    def test_equal_antennas_are_seldom_marked_sure(self):
        import contextlib
        import io

        import simulate_validation
        with contextlib.redirect_stdout(io.StringIO()):
            share = simulate_validation.directions(60, n_txs=(8,))[8]
        self.assertLess(share["counted"][0], 0.10)                 # a direction marked sure although nothing is there
        self.assertLess(share["counted"][1], share["left out"][1])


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
