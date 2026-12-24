"""The Compare page's picture summary (compare_picture): what it draws, and that it never says more than the rows under it."""
import math
import re
import sys
import unittest
import xml.dom.minidom
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare_picture as cp  # noqa: E402
import compare_reach as cr  # noqa: E402
import compare_stats as cs  # noqa: E402

NAMES = {"A": "Vertical", "B": "Doublet"}
HOME = (32.0, -102.0)


def _test(stations, rounds=4):
    """An alternating test: stations = [(bearing, km, A minus B in dB, or 'A' / 'B' when only that one was heard)]."""
    from geographiclib.geodesic import Geodesic
    a, b, locs = [], [], {}
    for i, (bearing, km, diff) in enumerate(stations):
        g = Geodesic.WGS84.Direct(*HOME, bearing, km * 1000)
        name = f"R{i}"
        locs[name] = (g["lat2"], g["lon2"])
        for r in range(rounds):
            t = pd.Timestamp("2026-01-01") + pd.Timedelta(minutes=4 * r)
            if diff != "B":
                a.append((name, -13.0 + (0 if diff == "A" else diff), t, "20m", float(r)))
            if diff != "A":
                b.append((name, -13.0, t + pd.Timedelta(minutes=2), "20m", float(r)))
    columns = ["spotter", "snr", "time", "band", "round"]
    an = cs.analyze(pd.DataFrame(a, columns=columns), pd.DataFrame(b, columns=columns), locs, HOME)
    return an


def _look(an, aim=None, headline="**Too close to call.**", winner=None):
    table = cr.aim_breakdown(an["ta"], an["tb"], an["shared"], aim[2], aim[1], pairs=an["pairs"]) if aim else None
    return cr.quick_look(an, {"winner": winner, "headline": headline}, None, table, 1.609344)


def _words(html):
    return re.sub(r"\s+", " ", re.sub(r"<title>.*?</title>|<[^>]+>", " ", html))


# a north-east half where B is louder and a north-west one where A is
SPLIT = ([(b, 1500, -4 - b % 3) for b in range(30, 62, 4)] + [(b, 1500, 4 + b % 3) for b in range(300, 332, 4)])
WIRE = ("B", cr.WIRE, 315)


class TheMap(unittest.TestCase):
    def test_the_shade_follows_the_sure_rows_only(self):
        an = _test(SPLIT)
        rows = _look(an, WIRE)["rows"]
        found = {(p[0]["label"], p[1]) for p in cp.shaded(rows, WIRE, an["shared"])}
        self.assertEqual(found, {("Broadside", "B"), ("Off the ends", "A")})
        for row in rows:
            row["lo"], row["hi"] = -9.0, 9.0                                        # the same averages, but not sure
        self.assertEqual(cp.shaded(rows, WIRE, an["shared"]), [])

    def test_a_side_of_the_wire_that_disagrees_is_not_shaded(self):
        # broadside is north-east and south-west; B is louder over all of it, but the few stations to the south-west favour A
        an = _test([(b, 1500, -6 - b % 3) for b in range(20, 70, 2)] + [(b, 1500, 2) for b in (220, 225, 230)])
        parts = cp.shaded(_look(an, WIRE)["rows"], WIRE, an["shared"])
        self.assertEqual([(p[0]["label"], p[2] % 360) for p in parts], [("Broadside", 15)])

    def test_without_an_antenna_direction_it_shades_the_compass_directions_in_the_rows(self):
        an = _test(SPLIT)
        rows = _look(an)["rows"]
        self.assertEqual({p[0]["label"] for p in cp.shaded(rows, None, an["shared"])}, {"Toward NE", "Toward NW"})
        north_east = next(r["delta"] for r in rows if r["label"] == "Toward NE")
        self.assertIn(f"NE {cp._db(north_east)}", _words(cp.map_svg(an, rows, NAMES, "mi", HOME, None)[0]))

    def test_a_beam_is_an_arrow_and_its_front_is_one_part(self):
        parts = cp._parts([{"label": n, "dir": True} for n in ("Front", "Sides", "Back")], ("A", cr.BEAM, 45))
        self.assertEqual([(p[0]["label"], p[1], p[2]) for p in parts],
                         [("Front", 0, 90), ("Sides", 90, 180), ("Back", 180, 270), ("Sides", 270, 360)])

    def test_every_station_is_drawn_once(self):
        an = _test(SPLIT + [(40, 1000, "A"), (45, 1200, "B"), (250, 14000, "B")])
        svg, has = cp.map_svg(an, _look(an)["rows"], NAMES, "mi", HOME, None)
        named = re.findall(r"<title>(R\d+) ", svg)
        self.assertEqual(sorted(named), sorted(set(named)))
        self.assertEqual(len(named), len(SPLIT) + 3)
        self.assertTrue(has["far"] and has["alone"])
        self.assertIn("only Doublet", re.search(r"<title>R18 .*?</title>", svg).group(0))

    def test_an_arrow_points_the_true_way_and_says_the_country(self):
        far = [("VK6PVL", 18113.0, 291.9, "both", None), ("DP0GVN", 13580.0, 157.7, "both", None), ("Q0XXX", 15000.0, 80.0, "A", None)]
        svg = cp._rim(far, NAMES, 1.609344, "mi")
        xml.dom.minidom.parseString(f"<svg>{svg}</svg>")
        for name, _, bearing, _, _ in far:
            self.assertRegex(svg, rf'rotate\({bearing}\)[^>]*><title>{name} ')
        self.assertIn("VK6PVL Australia 11,255 mi", _words(svg))
        self.assertIn("DP0GVN Antarctica 8,438 mi", _words(svg))
        self.assertIn("Q0XXX 9,321 mi", _words(svg))                                # no country known: just the distance

    def test_words_at_the_edge_never_cover_each_other_or_an_arrow(self):
        import random
        pick = random.Random(1)
        parts = [({"label": f"Toward {d}", "delta": -4.4}, "B", c - 22, c + 22, 5) for d, c in (("NE", 45), ("N", 0), ("SE", 135), ("S", 180), ("W", 270))]
        _, corner = cp._corner_labels(parts, None, NAMES)
        for _ in range(300):
            far = [(pick.choice(["VK6PVL", "DP0GVN", "ZS6GL", "EA8/DF4UE-RP"]), pick.uniform(1e4, 19e3), pick.uniform(0, 360), "both", None)
                   for _ in range(pick.randint(1, 9))]
            boxes = list(corner)
            for x, y, anchor, text in re.findall(r'<text[^>]*? x="(-?\d+)" y="(-?\d+)" text-anchor="(\w+)"[^>]*>([^<]*)', cp._rim(far, NAMES, 1.609344, "mi", corner)):
                x, y, wide = float(x), float(y), 6 * len(text)
                box = (x - wide if anchor == "end" else x, y - 9, x if anchor == "end" else x + wide, y + 2)
                self.assertFalse([b for b in boxes if box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3]], (text, far))
                self.assertFalse([s for s in far for p in [cp._at(cp.SIZE + 8, s[2])] if box[0] < p[0] < box[2] and box[1] < p[1] < box[3]], (text, far))
                self.assertTrue(-300 <= box[0] and box[2] <= 300 and -268 <= box[1] and box[3] <= 248, (text, box))
                boxes.append(box)

    def test_the_map_holds_nine_in_ten_stations(self):
        self.assertEqual(cp.map_reach([900] * 9 + [9000]), 1000)
        self.assertEqual(cp.map_reach([900] * 8 + [9000] * 2), 12000)
        self.assertEqual(cp.map_reach([]), cp.REACHES[0])

    def test_no_home_no_map_but_the_rest_is_there(self):
        an = _test(SPLIT)
        html = cp.picture_summary_html(an, _look(an), NAMES, "mi", None, None, None)
        self.assertNotIn("<image", html)
        self.assertIn("Who heard you", html)


class TheCard(unittest.TestCase):
    def card(self, an, rounds=None, names=NAMES, aim=None, **kw):
        return cp.picture_summary_html(an, _look(an, aim, **kw), names, "mi", HOME, aim, rounds)

    def test_the_drawings_are_well_formed(self):
        html = self.card(_test(SPLIT + [(250, 14000, "B")]), pd.DataFrame({"delta": [1.0, -2.0, 0.5]}), aim=WIRE)
        drawings = re.findall(r"<svg.*?</svg>", html, flags=re.S)
        self.assertEqual(len(drawings), 4)
        for svg in drawings:
            xml.dom.minidom.parseString(svg)
            self.assertNotIn("nan", re.sub(r'href="[^"]*"', "", svg))

    def test_names_cannot_put_markup_in_the_page(self):
        bad = {"A": '<img src=x onerror="alert(1)">', "B": '"><script>alert(1)</script>'}
        html = self.card(_test(SPLIT), pd.DataFrame({"delta": [1.0, -2.0, 0.5]}), names=bad)
        self.assertNotRegex(html, r"<script|<img")
        an = _test(SPLIT)
        for key in ("ta", "tb", "shared"):
            an[key] = an[key].rename(index={"R0": "<script>x</script>"})
        self.assertNotIn("<script", self.card(an))

    def test_a_range_across_zero_could_be_even(self):
        an = _test(SPLIT)
        self.assertTrue(an["strength"]["lo"] < 0 < an["strength"]["hi"])
        self.assertIn("could be even", self.card(an))
        sure = self.card(_test([(b, 1500, -5 - b % 3) for b in range(30, 62, 2)]))
        self.assertNotIn("could be even", sure)
        self.assertRegex(_words(sure), r"Doublet \+[56]\.\d dB like \d\.\d× the power")

    def test_counts_are_the_ones_in_the_result(self):
        an = _test(SPLIT + [(40, 1000, "A"), (45, 1200, "B"), (50, 1200, "B")])
        self.assertIn(f"Who heard you {an['reach']['both']} both 1 only Vertical 2 only Doublet", _words(self.card(an)))

    def test_many_stations_share_a_dot(self):
        svg, each = cp.dots_svg(3, 900, 40)
        self.assertEqual(each, 4)
        self.assertEqual(svg.count("<circle"), 1 + 225 + 10)                      # the few that heard only one are never lost
        self.assertEqual(cp.dots_svg(1, 5, 0)[1], 1)

    def test_pairs_need_three_and_are_counted(self):
        an = _test(SPLIT)
        self.assertNotIn("Same each time", self.card(an, pd.DataFrame({"delta": [1.0, -2.0]})))
        self.assertIn("Same each time? 3 of 4 Doublet ahead", _words(self.card(an, pd.DataFrame({"delta": [1.0, -2.0, -1.0, -3.0]}))))
        self.assertIn("split evenly", self.card(an, pd.DataFrame({"delta": [1.0, -2.0, 1.0, -3.0]})))

    def test_nobody_heard_both(self):
        an = _test([(40, 1000, "A"), (45, 1200, "B")])
        html = self.card(an)
        self.assertNotIn("How much louder", html)
        self.assertIn("0 both", html)
        self.assertNotIn("nan", _words(html))
        self.assertIn("Who heard you", cp.picture_help(an, "mi"))

    def test_the_dial_points_to_the_louder_side(self):
        tip = lambda svg: float(re.search(r'<line x1="0" y1="0" x2="(-?[\d.]+)"', svg).group(1))  # noqa: E731
        self.assertLess(tip(cp.dial_svg(3.0, 1.0, 5.0, NAMES)), 0)                 # A minus B above zero: A, on the left
        self.assertGreater(tip(cp.dial_svg(-3.0, -5.0, -1.0, NAMES)), 0)
        self.assertIn("Dial", cp.dial_svg(-55.0, math.nan, math.nan, NAMES))        # off the scale and no range: still a dial


if __name__ == "__main__":
    unittest.main()
