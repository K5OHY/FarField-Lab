"""A log of many days (a year of activations): the numbers across the days, and the video played as one day."""
import unittest

import pandas as pd

import log_check as lc
import log_highlights as hl
import share_video as sv


def rec(call, day, hhmm, band="20m", cont="EU", country="Germany"):
    return (f"<CALL:{len(call)}>{call} <QSO_DATE:8>{day} <TIME_ON:4>{hhmm} <BAND:{len(band)}>{band} <MODE:2>CW <CONT:{len(cont)}>{cont} "
            f"<COUNTRY:{len(country)}>{country} <STATION_CALLSIGN:5>K5OHY <MY_GRIDSQUARE:6>DM92gf <EOR>\n")


LOG = lc.parse_adif("<EOH>\n" + "".join([
    rec("DL1AA", "20240313", "1500"), rec("DL1AA", "20250218", "1430"), rec("F4ILH", "20250218", "1510", "15m", country="France"),
    rec("JA1AA", "20251023", "1230", "40m", "AS", "Japan"), rec("DL2BB", "20251023", "1545"), rec("DL3CC", "20251023", "1600"),
    rec("VK5LA", "20261203", "2110", "30m", "OC", "Australia")]))


class ManyDays(unittest.TestCase):
    def test_facts(self):
        f = hl.many_days_facts(LOG)
        self.assertEqual(f["n_days"], 4)
        self.assertEqual(f["best_day"][1:], (3, 2))
        self.assertEqual(f["loyal"][0][:2], ("DL1AA", 2))
        eu = f["conts"][0]
        self.assertEqual((eu["name"], eu["qsos"], eu["from"]), ("Europe", 5, 14))
        self.assertEqual(f["years"], [(2024, 1), (2025, 5), (2026, 1)])

    def test_best_hours_wrap_midnight(self):
        self.assertEqual(hl.best_hours([23, 23, 0, 1]), (23, 4))

    def test_one_day_video(self):
        places = pd.DataFrame({"lat": [51.0, 48.0, 35.7, 51.0, 51.0, -34.9], "lon": [10.0, 2.0, 139.7, 10.0, 10.0, 138.6], "source": ""},
                              index=["DL1AA", "F4ILH", "JA1AA", "DL2BB", "DL3CC", "VK5LA"])
        d = sv.video_data(LOG, None, places, {}, (32.3, -101.5), "K5OHY", one_day=True)
        self.assertEqual(d["oneDay"], "4 days as one day")
        self.assertEqual(d["dates"], "13 Mar 2024 – 3 Dec 2026")
        self.assertTrue(d["start"].startswith("2026-03-20T12:30"))        # every contact on the equinox, at its time of day
        self.assertEqual(len(d["segs"]), 1)                                # one day, nothing cut
        self.assertEqual([q[1] for q in d["qsos"]][:2], ["JA1AA", "DL1AA"])

    def test_prefix(self):
        self.assertEqual([hl.call_prefix(c) for c in ("K5OHY", "YB3VK", "9A2AA", "S51A", "HB9DAX/QRP", "W1")], ["K5", "YB3", "9A2", "S51", "HB9", ""])

    def test_scorecard(self):
        sc = hl.scorecard(LOG, lc.worked_summary(LOG), None, "NA")
        self.assertEqual((sc["dxcc"], sc["continents"], sc["stations"]), (4, 3, 6))
        self.assertIsNone(sc["states"])                                   # no US contacts: no states tile
        self.assertEqual(sc["new_by_year"], [(2024, 1), (2025, 2), (2026, 1)])
        self.assertEqual(sc["first_dx"]["call"], "DL1AA")
        self.assertEqual(sc["latest_new"]["country"], "Australia")
        self.assertIn("France", sc["once"])
        html = __import__("log_check_html").score_html(sc)
        self.assertIn("DXCC", html)
        self.assertNotIn("US states", html)


if __name__ == "__main__":
    unittest.main()
