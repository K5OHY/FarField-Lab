"""The Openings card (log_contest.openings, openings_summary) and the band choice of band_plan. Made-up counts; no network."""
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import log_check as lc  # noqa: E402
import log_contest as kc  # noqa: E402
from tests.test_contest_years import ARRL  # noqa: E402

T = pd.Timestamp


def row(label, per_step, left_out=False):
    """An rbn_years row whose steps hold {continent: receivers} as given, one dict per step."""
    return {"label": label, "left_out": left_out, "steps": [{"stations": 9, "heard": {}, "skimmers": s} for s in per_step]}


EU = lambda *ns: [{"EU": n, "NA": 40, "AS": 0} for n in ns]


class Openings(unittest.TestCase):
    def test_europe_weaker_and_shorter_home_last(self):
        rows = [row("2026", EU(24, 28, 36, 14, 1, 0)), row("2025", EU(72, 67, 67, 62, 47, 26)), row("2024", EU(83, 86, 82, 62, 53, 16))]
        areas = kc.openings(rows, "NA")
        self.assertEqual([a["cont"] for a in areas], ["EU", "NA"])         # Asia: no one heard any year → left out; home last
        eu = areas[0]
        self.assertEqual(eu["word"], "weaker")
        self.assertEqual(eu["span"], (0, 3))                               # a tenth of the best (86) = 9: 13–17Z here
        self.assertEqual((eu["peak"], eu["past"]), (36, (72, 86)))
        self.assertFalse(eu["thin"])
        self.assertEqual(areas[1]["word"], "about the same")

    def test_closed_when_one_receiver_at_most_and_every_other_year_more(self):
        asia = lambda *ns: [{"AS": n} for n in ns]
        rows = [row("2026", asia(0, 0, 1)), row("2025", asia(0, 3, 8)), row("2024", asia(0, 4, 10)), row("2021", asia(0, 0, 0))]
        a = kc.openings(rows, "NA")[0]
        self.assertEqual((a["word"], a["thin"]), ("closed", True))         # a year at the sunspot low with none does not stop it

    def test_too_few_to_say_where_only_two_or_three_receivers_ever_listen(self):
        sa = lambda *ns: [{"SA": n} for n in ns]
        rows = [row("2024", sa(0, 0, 0)), row("2023", sa(2, 2, 1)), row("2022", sa(2, 1, 2)), row("2021", sa(3, 3, 2))]
        self.assertEqual(kc.openings(rows, "NA")[0]["word"], "too few to say")        # CQ WW 20m: not "closed"
        rows = [row("2025", sa(0, 6, 4)), row("2024", sa(0, 3, 2)), row("2023", sa(0, 1, 2))]
        self.assertEqual(kc.openings(rows, "NA")[0]["word"], "stronger")              # judged: this time reached JUDGE_MIN

    def test_stronger_and_about_the_same(self):
        rows = [row("now", EU(30, 30)), row("then", EU(10, 10)), row("before", EU(12, 12))]
        self.assertEqual(kc.openings(rows, "NA")[0]["word"], "stronger")
        rows = [row("now", EU(10, 10)), row("then", EU(11, 9))]
        self.assertEqual(kc.openings(rows, "NA")[0]["word"], "about the same")

    def test_nothing_when_this_edition_is_left_out_or_alone(self):
        self.assertIsNone(kc.openings([row("now", EU(1), left_out=True), row("then", EU(5)), row("b", EU(5))], "NA"))
        self.assertIsNone(kc.openings([row("now", EU(1))], "NA"))

    def test_left_out_editions_are_skipped(self):
        rows = [row("now", EU(5, 5)), row("gone", EU(90, 90), left_out=True), row("then", EU(5, 5))]
        eu = kc.openings(rows, "NA")[0]
        self.assertEqual((len(eu["series"]), eu["past"], eu["word"]), (2, (5, 5), "about the same"))

    def test_summary_names_changes_and_few_receiver_areas_only_when_closed(self):
        areas = [{"cont": "EU", "name": "Europe", "word": "weaker", "thin": False}, {"cont": "AS", "name": "Japan · Asia", "word": "closed", "thin": True},
                 {"cont": "OC", "name": "Oceania", "word": "weaker", "thin": True}, {"cont": "SA", "name": "South America", "word": "too few to say", "thin": True},
                 {"cont": "NA", "name": "North America", "word": "weaker", "thin": False}]
        self.assertEqual(kc.openings_summary(areas, "NA"), ["Europe weaker", "Japan · Asia closed"])     # your own continent is not DX
        self.assertEqual(kc.openings_summary(None), [])


def log_bands(*pairs):
    rec = lambda t, b: (f"<CALL:5>W1AAA <QSO_DATE:8>{T(t):%Y%m%d} <TIME_ON:6>{T(t):%H%M%S} <BAND:{len(b)}>{b} <MODE:2>CW <CONTEST_ID:7>ARRL-10 <EOR>")
    return lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH>\n" + "\n".join(rec(t, b) for t, b in pairs) + "\n")


class BandChoice(unittest.TestCase):
    def test_bands_busiest_first_and_a_stray_contact_left_out(self):
        pairs = [(f"2026-12-12 14:{m:02d}", "20M") for m in range(30)] + [(f"2026-12-12 16:{m:02d}", "40M") for m in range(8)] + [("2026-12-12 17:00", "15M")]
        plan = kc.band_plan(log_bands(*pairs), ARRL)
        self.assertEqual((plan["band"], plan["bands"]), ("20m", ["20m", "40m"]))

    def test_openings_run_to_the_end_of_the_utc_day_cut_at_now(self):
        log = log_bands(*[(f"2026-12-12 14:{m:02d}", "10M") for m in range(10)])
        plan = kc.band_plan(log, ARRL)
        self.assertEqual(plan["rel"], (pd.Timedelta(hours=13), pd.Timedelta(hours=16)))
        self.assertEqual(kc.openings_plan(plan)["rel"], (pd.Timedelta(hours=13), pd.Timedelta(days=1)))
        self.assertEqual(kc.openings_plan(plan, now=T("2026-12-12 18:20"))["rel"], (pd.Timedelta(hours=13), pd.Timedelta(hours=18)))
        log = log_bands(*[(f"2026-12-13 15:{m:02d}", "10M") for m in range(10)])     # the Sunday: its own day
        self.assertEqual(kc.openings_plan(kc.band_plan(log, ARRL))["rel"], (pd.Timedelta(hours=38), pd.Timedelta(days=2)))

    def test_a_weekend_offers_each_logged_day_busiest_first_shown(self):
        sat = [(f"2026-12-12 15:{m:02d}", "10M") for m in range(20)]
        sun = [(f"2026-12-13 14:{m:02d}", "10M") for m in range(8)]
        stray = [("2026-12-14 00:10", "10M")]
        log = log_bands(*(sat + sun + stray))
        plan = kc.band_plan(log, ARRL)
        self.assertEqual(plan["days"], [T("2026-12-12"), T("2026-12-13")])     # one contact on Monday UTC: not offered
        self.assertEqual((plan["day"], plan["rel"][0]), (T("2026-12-12"), pd.Timedelta(hours=14)))
        sunday = kc.band_plan(log, ARRL, day=T("2026-12-13"))
        self.assertEqual((sunday["day"], sunday["rel"]), (T("2026-12-13"), (pd.Timedelta(hours=37), pd.Timedelta(hours=40))))
        self.assertEqual(kc.openings_plan(sunday)["rel"], (pd.Timedelta(hours=37), pd.Timedelta(days=2)))

    def test_a_one_hour_session_keeps_its_own_stretch(self):
        plan = {"weekly": True, "rel": (pd.Timedelta(hours=-1), pd.Timedelta(hours=2))}
        self.assertIs(kc.openings_plan(plan), plan)


if __name__ == "__main__":
    unittest.main()
