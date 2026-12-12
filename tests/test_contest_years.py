"""The contest band and field in other years (log_contest): earlier sessions like this one, the same stretch of each, the WSPR receivers by
continent, the verdict, and your class on 3830 each year. Made-up sessions, spots and classes; no network."""
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import log_check as lc  # noqa: E402
import log_contest as kc  # noqa: E402

T = pd.Timestamp


def weekend(year, month, day, arg):
    start = T(year, month, day)
    return {"arg": arg, "label": f"{start:%b} {day} {year}", "window": (start, start + pd.Timedelta(days=2))}


def hourly(date, arg, hour="1900"):
    start = T(f"{date} {hour[:2]}:{hour[2:]}")
    return {"arg": arg, "label": f"{hour}Z {start:%b} {start.day} {start.year}",
            "window": (start - pd.Timedelta(minutes=kc.EARLY_MIN), start + pd.Timedelta(minutes=60 + kc.EARLY_MIN))}


ARRL = [weekend(2026, 12, 12, "A26"), weekend(2025, 12, 13, "A25"), weekend(2024, 12, 14, "A24"), weekend(2023, 12, 9, "A23"),
        weekend(2022, 12, 10, "A22"), weekend(2021, 12, 11, "A21"), weekend(2020, 12, 12, "A20")]
CWT = [hourly("2026-09-23", "C1", "1900"), hourly("2026-09-23", "C0", "1300"), hourly("2026-09-16", "C2", "1900"),
       hourly("2026-09-16", "C3", "0300"), hourly("2026-09-09", "C4", "1900")]


def log_at(*times, band="10M"):
    rec = lambda t: (f"<CALL:5>W1AAA <QSO_DATE:8>{T(t):%Y%m%d} <TIME_ON:6>{T(t):%H%M%S} <BAND:{len(band)}>{band} <MODE:2>CW "
                     f"<CONTEST_ID:7>ARRL-10 <EOR>")
    return lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH>\n" + "\n".join(rec(t) for t in times) + "\n")


class EarlierSessions(unittest.TestCase):
    def test_a_weekend_contest_gets_one_session_a_year_back_five_years(self):
        got = kc.comparable_editions(ARRL, ARRL[0])
        self.assertEqual([e["arg"] for e in got], ["A26", "A25", "A24", "A23", "A22", "A21"])

    def test_a_weekly_contest_gets_the_earlier_sessions_at_the_same_hour(self):
        self.assertEqual([e["arg"] for e in kc.comparable_editions(CWT, CWT[0])], ["C1", "C2", "C4"])

    def test_nothing_without_a_session_or_for_hours_of_a_year(self):
        self.assertEqual(kc.comparable_editions(ARRL, None), [])
        self.assertEqual(kc.comparable_editions(ARRL, {"arg": "X", "label": "1200Z-1559Z 2026", "window": ("hours", 2026, 720, 960)}), [])


class TheStretch(unittest.TestCase):
    def test_a_weekend_takes_the_busiest_day_from_an_hour_before_to_two_after(self):
        log = log_at("2026-12-12 14:21", "2026-12-12 15:30", "2026-12-12 20:48", "2026-12-13 16:00")
        a, b, step = kc.band_span(log, ARRL[0])
        self.assertEqual((a, b, step), (pd.Timedelta(hours=13), pd.Timedelta(hours=22), 60))

    def test_a_one_hour_session_takes_an_hour_either_side_in_quarter_hours(self):
        a, b, step = kc.band_span(log_at("2026-09-23 19:05"), CWT[0])
        self.assertEqual((a, b, step), (pd.Timedelta(hours=-1), pd.Timedelta(hours=2), 15))
        self.assertEqual(kc.edition_base(CWT[0]), T("2026-09-23 19:00"))

    def test_a_contest_still_going_on_is_cut_at_now_for_every_year(self):
        log = log_at("2026-12-12 14:21", "2026-12-12 20:48")
        plan = kc.band_plan(log, ARRL, now=T("2026-12-12 18:20"))
        self.assertEqual(plan["rel"], (pd.Timedelta(hours=13), pd.Timedelta(hours=18)))
        self.assertEqual(plan["band"], "10m")
        self.assertFalse(plan["weekly"])

    def test_time_on_the_air_breaks_at_thirty_minutes(self):
        log = log_at(*pd.date_range("2026-12-12 14:21", "2026-12-12 16:29", periods=10), *pd.date_range("2026-12-12 18:57", "2026-12-12 20:48", periods=8))
        self.assertEqual(kc.on_air(log, ARRL[0]), [(pd.Timedelta(hours=14, minutes=21), pd.Timedelta(hours=16, minutes=29)),
                                                   (pd.Timedelta(hours=18, minutes=57), pd.Timedelta(hours=20, minutes=48))])


CONT = {"K1A": "NA", "K1B": "NA", "W6C": "NA", "G4X": "EU", "DL1Y": "EU", "JA1Z": "AS", "???": ""}


def wspr(*rows):
    """(time, tx, rx, band)"""
    return pd.DataFrame({"time": [T(r[0]) for r in rows], "tx": [r[1] for r in rows], "rx": [r[2] for r in rows], "band": [r[3] for r in rows]})


class Counting(unittest.TestCase):
    def test_receivers_are_counted_once_by_continent_over_the_stretch_and_in_each_step(self):
        s = wspr(("2025-12-13 14:02", "W5A", "K1A", "10m"), ("2025-12-13 14:10", "W5B", "K1A", "10m"), ("2025-12-13 14:30", "W5A", "G4X", "10m"),
                 ("2025-12-13 15:04", "W5A", "K1B", "10m"), ("2025-12-13 15:06", "W5A", "DL1Y", "15m"), ("2025-12-13 15:08", "W5A", "???", "10m"),
                 ("2025-12-13 16:00", "W5A", "W6C", "10m"))
        c = kc.band_count(s, "10m", T("2025-12-13 14:00"), T("2025-12-13 16:00"), 60, CONT.get)
        self.assertEqual(c["total"], {"NA": 2, "EU": 1})
        self.assertEqual(c["steps"], [{"NA": 1, "EU": 1}, {"NA": 1}])
        self.assertEqual(c["tx"], 2)

    def test_no_spots_count_nothing(self):
        c = kc.band_count(wspr(), "10m", T("2025-12-13 14:00"), T("2025-12-13 16:00"), 60, CONT.get)
        self.assertEqual((c["tx"], c["total"], c["steps"]), (0, {}, [{}, {}]))

    def test_each_edition_is_read_over_the_same_stretch_after_its_start(self):
        log = log_at("2026-12-12 14:21", "2026-12-12 15:00")
        plan = kc.band_plan(log, ARRL[:3])
        asked = []

        def fetch(lat, lon, r, start, end, band):
            asked.append((start, end, band))
            if start.year == 2024:
                raise RuntimeError("down")
            return wspr((f"{start:%Y-%m-%d} 14:10", "W5A", "K1A", "10m"))
        out = kc.count_editions(plan, (32.0, -102.0), 500, fetch, CONT.get)
        self.assertEqual([a[0] for a in asked], [T("2026-12-12 13:00"), T("2025-12-13 13:00"), T("2024-12-14 13:00")])
        self.assertEqual([o["label"] for o in out], ["2026", "2025"])              # 2024 could not be read: left out
        self.assertEqual(out[1]["count"]["total"], {"NA": 1})


def counted(label, tx, home, eu):
    return {"label": label, "year": int(label), "count": {"tx": tx, "total": {"NA": home, "EU": eu}, "steps": []}}


class TheVerdict(unittest.TestCase):
    def test_down_with_the_dx_continent_and_lowest_of_the_years(self):
        rows, dx = kc.band_years([counted("2026", 10, 95, 1), counted("2025", 11, 197, 13), counted("2024", 10, 177, 14), counted("2021", 1, 0, 0)], "NA")
        self.assertEqual(dx, "EU")
        self.assertTrue(rows[-1]["left_out"])
        v = kc.band_verdict(rows, dx)
        self.assertEqual((v["word"], v["home"], v["dx"], v["then"], v["lowest"], v["n"]), ("down", (95, 197), (1, 13), "2025", True, 3))

    def test_up_and_about_the_same(self):
        rows, dx = kc.band_years([counted("2026", 10, 150, 5), counted("2025", 10, 100, 5)], "NA")
        self.assertEqual(kc.band_verdict(rows, dx)["word"], "up")
        rows, dx = kc.band_years([counted("2026", 10, 110, 5), counted("2025", 10, 100, 5)], "NA")
        self.assertEqual(kc.band_verdict(rows, dx)["word"], "about the same")

    def test_no_verdict_when_this_year_is_left_out_or_alone(self):
        rows, dx = kc.band_years([counted("2026", 1, 5, 0), counted("2025", 10, 100, 5)], "NA")
        self.assertIsNone(kc.band_verdict(rows, dx))
        rows, dx = kc.band_years([counted("2026", 10, 5, 0)], "NA")
        self.assertIsNone(kc.band_verdict(rows, dx))


def cls(*rows):
    t = pd.DataFrame([{"station": s, "score": sc, "qsos": q} for s, sc, q in rows]).sort_values("score", ascending=False).reset_index(drop=True)
    t.insert(0, "rank", range(1, len(t) + 1))
    return t


class TheField(unittest.TestCase):
    def test_the_class_is_yours_then_your_last_then_single_op_at_your_power(self):
        classes = {"SO CW LP": cls(("A", 10, 1)), "SO Mixed LP": cls(("B", 1, 1), ("C", 2, 2)), "SO CW HP": cls(("D", 5, 5))}
        self.assertEqual(kc.field_class(classes, "SO CW HP", "SO CW LP", 100), "SO CW HP")
        self.assertEqual(kc.field_class(classes, None, "SO CW LP", 100), "SO CW LP")
        self.assertEqual(kc.field_class(classes, None, "Gone", 100), "SO Mixed LP")       # the bigger LP single-op class
        self.assertEqual(kc.field_class(classes, None, None, 1000), "SO CW HP")
        self.assertIsNone(kc.field_class({}, None, None, 100))

    def test_a_row_gives_the_middle_the_top_ten_and_you(self):
        t = cls(*[(f"W{i}", 1000 * i, 10 * i) for i in range(1, 22)], ("K5OHY", 3500, 40))
        r = kc.field_row({"SO CW LP": t}, "SO CW LP", "K5OHY")
        self.assertEqual(r["n"], 22)
        self.assertEqual((r["median"], r["median_qsos"]), (float(t["score"].median()), float(t["qsos"].median())))
        self.assertEqual(r["top10"], float(t["score"].head(10).median()))
        self.assertEqual((r["rank"], r["score"]), (19, 3500.0))
        self.assertIsNone(kc.field_row({"SO CW LP": t}, "SO CW HP", "K5OHY"))


class Names(unittest.TestCase):
    def test_a_weekend_is_named_by_its_year_a_session_by_its_date(self):
        self.assertEqual(kc.edition_name(ARRL[1]), "2025")
        self.assertEqual(kc.edition_name(CWT[0]), "23 Sep 2026")


if __name__ == "__main__":
    unittest.main()
