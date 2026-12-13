"""Two logs of the same contest side by side (log_versus): days matched by weekday, the numbers of each, the running totals, each hour with its
skimmers, the signal at the skimmers that heard both, and what each worked. Made-up logs and spots; no network."""
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import log_check as lc  # noqa: E402
import log_versus as lv  # noqa: E402


def adif(rows, station="K5OHY"):
    """An N1MM-style ADIF log from (date, time, call, state, run, mult) rows."""
    out = ["made up <eoh>"]
    for date, time, call, state, run, mult in rows:
        f = {"CALL": call, "QSO_DATE": date, "TIME_ON": time, "BAND": "10M", "MODE": "CW", "STATE": state, "STATION_CALLSIGN": station,
             "CONTEST_ID": "ARRL-10", "APP_N1MM_ISRUNQSO": "1" if run else "0", "APP_N1MM_MULT1": "1" if mult else "0"}
        out.append("".join(f"<{k}:{len(v)}>{v}" for k, v in f.items() if v) + "<eor>")
    return lc.parse_adif("\n".join(out).encode())


# Saturday 13 Dec 2025 and Sunday 14 Dec; Saturday 12 Dec 2026 only (a log exported on Saturday evening)
LAST = adif([("20251213", "150000", "W1AW", "CT", True, True), ("20251213", "150500", "K1ABC", "MA", True, True),
             ("20251213", "151000", "W1XYZ", "CT", True, False), ("20251213", "190000", "DL1ABC", "", False, True),
             ("20251213", "190200", "G4ABC", "", False, True), ("20251214", "160000", "W6ABC", "CA", True, True)])
THIS = adif([("20261212", "142000", "W1AW", "CT", True, True), ("20261212", "142500", "N5AB", "TX", False, True),
             ("20261212", "160000", "CT1ABC", "", True, True)])


def spots(rows):
    return pd.DataFrame(rows, columns=["spotter", "time", "snr", "band", "dx"]).assign(time=lambda d: pd.to_datetime(d["time"]))


class Days(unittest.TestCase):
    def test_weekdays_match_not_dates(self):
        self.assertEqual(lv.weekdays(LAST), ["Sat", "Sun"])
        self.assertEqual(lv.shared_days(THIS, LAST), ["Sat"])
        self.assertEqual(len(lv.on_days(LAST, ["Sat"])), 5)

    def test_labels(self):
        self.assertEqual(lv.label(THIS, LAST), "12 Dec 2026")
        rival = adif([("20261212", "150000", "W1AW", "CT", True, True)], station="N4OGW")
        self.assertEqual(lv.label(rival, THIS), "N4OGW")               # same day, another station → the callsign
        self.assertEqual(lv.label(rival, LAST), "N4OGW · 12 Dec 2026")


class Numbers(unittest.TestCase):
    def test_summary(self):
        s = lv.summary(lv.on_days(LAST, ["Sat"]))
        self.assertEqual(s["qsos"], 5)
        self.assertEqual(s["mults"], 4)
        self.assertEqual(s["gaps"][0][2], 230)                          # 15:10 → 19:00
        self.assertEqual(s["on_air"], 2 + 10 - 0)                       # 15:00–19:02 is 242 min, less the 230 min break
        self.assertAlmostEqual(s["run"], 0.6)
        self.assertEqual(s["best"][10][0], 2)                           # 15:00 and 15:05; 15:10 starts the next ten minutes
        self.assertEqual(s["best"][30][0], 3)
        self.assertIsNone(s["skimmers"])
        self.assertEqual(s["worked"], {"NA": 3, "EU": 2})

    def test_no_marks_no_mults(self):
        plain = lc.parse_adif(b"<eoh><CALL:4>W1AW<QSO_DATE:8>20261212<TIME_ON:4>1500<BAND:3>10M<MODE:2>CW<eor>")
        self.assertFalse(lv.has_mult_marks(plain))
        self.assertIsNone(lv.summary(plain)["mults"])
        self.assertNotIn("mults", lv.running(plain))
        self.assertIsNone(lv.summary(plain)["run"])

    def test_running_counts_from_00z(self):
        r = lv.running(THIS)
        self.assertAlmostEqual(r["hours"].iloc[0], 14 + 20 / 60)
        self.assertEqual(list(r["qsos"]), [1, 2, 3])
        self.assertEqual(list(r["mults"]), [1, 2, 3])

    def test_hourly_with_skimmers(self):
        heard = spots([("KM3T-6", "2026-12-12 14:28", 10, "10m", "K5OHY"), ("W1NT-2", "2026-12-12 14:30", 5, "10m", "K5OHY"),
                       ("KM3T-6", "2026-12-12 14:40", 12, "10m", "K5OHY"), ("DF2CK", "2026-12-12 17:10", 3, "10m", "K5OHY")])
        h = lv.hourly(THIS, heard).set_index("hour")
        self.assertEqual(h.loc[14, "qsos"], 2)
        self.assertEqual(h.loc[14, "skimmers"], 2)
        self.assertEqual(h.loc[17, "qsos"], 0)                           # a spot with no contact that hour still shows
        self.assertEqual(h.loc[16, "skimmers"], 0)


class Signal(unittest.TestCase):
    def test_same_skimmers(self):
        a = spots([("G4IRN", "2026-12-12 15:00", 3, "10m", "K5OHY"), ("W1NT-2", "2026-12-12 15:00", 20, "10m", "K5OHY"),
                   ("W1NT-2", "2026-12-12 16:00", 22, "10m", "K5OHY"), ("KM3T", "2026-12-12 15:00", 10, "10m", "K5OHY")])
        b = spots([("G4IRN", "2025-12-13 19:00", 20, "10m", "K5OHY"), ("W1NT-2", "2025-12-13 19:00", 21, "10m", "K5OHY"),
                   ("VE3EJ", "2025-12-13 19:00", 9, "10m", "K5OHY")])
        s = lv.same_skimmers(a, b)
        self.assertEqual((s["n"], s["louder"], s["same"], s["weaker"]), (2, 0, 1, 1))
        self.assertEqual(s["middle"], -8.0)                             # -17 and +1
        self.assertEqual(s["rows"][0][0], "G4IRN")
        self.assertEqual(lv.same_skimmers(a, None)["n"], 0)


class Worked(unittest.TestCase):
    def test_worked_diff(self):
        d = lv.worked_diff(THIS, lv.on_days(LAST, ["Sat"]))
        self.assertEqual(d["states"], (["TX"], ["MA"], ["CT"]))
        only_this, only_last, both = d["countries"]
        self.assertEqual(only_this, ["Portugal"])
        self.assertEqual(len(only_last), 2)                             # DL and G
        self.assertNotIn("United States", only_this + only_last + both)

    def test_area_peaks(self):
        areas = [{"cont": "EU", "name": "Europe", "series": [[1, 13, 2], [5, 30, 55], [0, 9, 4]], "word": "weaker"}]
        self.assertEqual(lv.area_peaks(areas, ["2026", "2025", "2024"], "2026", "2025"), [("EU", "Europe", 13, 55, "weaker")])
        self.assertEqual(lv.area_peaks(areas, ["2026", "2025", "2024"], "2026", "2019"), [])


if __name__ == "__main__":
    unittest.main()
