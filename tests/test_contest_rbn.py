"""RBN near you on the contest band in other years (log_contest.rbn_count and friends; data_sources.rbn_band_cq, rbn_from_collector, near_us):
the US CW stations near you calling CQ, which of them were heard where, and you. Made-up spots and a made-up RBN day file; no network."""
import io
import os
import sys
import unittest
import zipfile
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import data_sources as ds  # noqa: E402
import log_contest as kc  # noqa: E402
from tests.test_contest_years import ARRL, log_at  # noqa: E402

T = pd.Timestamp


def spots(*rows):
    """(spotter, continent, dx, 'HH:MM') on 2025-12-13"""
    return pd.DataFrame({"spotter": [r[0] for r in rows], "cont": [r[1] for r in rows], "dx": [r[2] for r in rows],
                         "time": [T(f"2025-12-13 {r[3]}") for r in rows]})


NEAR = {"N5AA", "W5BB", "K5OHY"}
S = spots(("DL1A", "EU", "N5AA", "14:00"), ("G4B", "EU", "N5AA", "14:00"), ("DL1A", "EU", "W5BB/P", "15:00"), ("W3LPL", "NA", "W5BB", "15:00"),
          ("W3LPL", "NA", "K5OHY", "14:00"), ("EA8C", "AF", "K5OHY", "16:00"), ("DL1A", "EU", "W1FAR", "14:00"), ("F5D", "EU", "W1FAR", "15:00"),
          ("JA1E", "", "N5AA", "14:00"), ("DL1A", "EU", "N5AA", "22:00"))


class Counting(unittest.TestCase):
    def test_stations_near_you_who_heard_them_and_you(self):
        c = kc.rbn_count(S, T("2025-12-13 14:00"), T("2025-12-13 17:00"), 60, NEAR, "K5OHY")
        self.assertEqual(c["stations"], 3)                                  # N5AA, W5BB (portable counted as itself), K5OHY; W1FAR is far
        self.assertEqual(c["heard"], {"EU": 2, "NA": 2, "AF": 1})
        self.assertEqual(c["skimmers"], {"EU": 2, "NA": 1, "AF": 1})
        self.assertEqual(c["listening"], {"EU": 3, "NA": 1, "AF": 1})       # F5D heard only W1FAR: on, but did not hear anyone near you
        self.assertEqual(c["me"], {"NA": 1, "AF": 1})
        self.assertEqual([s["stations"] for s in c["steps"]], [2, 1, 1])
        self.assertEqual(c["steps"][0]["heard"], {"EU": 1, "NA": 1})

    def test_nothing_counts_nothing(self):
        c = kc.rbn_count(spots(), T("2025-12-13 14:00"), T("2025-12-13 16:00"), 60, NEAR, "K5OHY")
        self.assertEqual((c["stations"], c["heard"], len(c["steps"])), (0, {}, 2))
        self.assertEqual(kc.rbn_count(None, T("2025-12-13 14:00"), T("2025-12-13 15:00"), 15, NEAR, "K5OHY")["stations"], 0)


def counted(label, stations, eu, listening=50):
    return {"label": label, "year": int(label), "count": {"stations": stations, "heard": {"EU": eu}, "skimmers": {"EU": eu * 2}, "listening": {"EU": listening},
                                                          "me": {}, "steps": []}}


class TheVerdict(unittest.TestCase):
    def test_down_when_the_share_heard_there_falls(self):
        rows = kc.rbn_years([counted("2026", 37, 7, 98), counted("2025", 90, 40, 87), counted("2021", 2, 0)], "EU")
        self.assertTrue(rows[-1]["left_out"])
        v = kc.rbn_verdict(rows, "EU")
        self.assertEqual(v["word"], "down")
        self.assertAlmostEqual(v["share"][0], 7 / 37)
        self.assertEqual((v["then"], v["listening"], v["heard_by"]), ("2025", (98, 87), 14))

    def test_up_same_and_none(self):
        self.assertEqual(kc.rbn_verdict(kc.rbn_years([counted("2026", 10, 8), counted("2025", 10, 4)], "EU"), "EU")["word"], "up")
        self.assertEqual(kc.rbn_verdict(kc.rbn_years([counted("2026", 10, 4), counted("2025", 10, 4)], "EU"), "EU")["word"], "about the same")
        self.assertIsNone(kc.rbn_verdict(kc.rbn_years([counted("2026", 1, 1), counted("2025", 10, 4)], "EU"), "EU"))


class Reading(unittest.TestCase):
    def test_older_years_from_the_daily_file_this_one_from_the_collector(self):
        plan = kc.band_plan(log_at("2026-12-12 14:21", "2026-12-12 15:00"), ARRL[:3])
        asked = []

        def from_day(day, band, start, end, step):
            asked.append(("day", day))
            if day == "20261212":
                raise RuntimeError("RBN has no data file for 20261212 yet.")
            if day == "20241214":
                raise OSError("the download broke")
            return spots(("DL1A", "EU", "N5AA", "14:00"))

        def from_collector(start, end, band, step):
            asked.append(("collector", f"{start:%Y%m%d}"))
            return spots(("G4B", "EU", "N5AA", "14:00")).assign(time=start + pd.Timedelta(hours=1))
        out = kc.count_rbn_editions(plan, "K5OHY", from_day, from_collector, lambda calls: calls & NEAR)
        self.assertEqual(asked, [("day", "20261212"), ("collector", "20261212"), ("day", "20251213"), ("day", "20241214")])
        self.assertEqual([o["label"] for o in out], ["2026", "2025"])         # 2024 could not be read: left out
        self.assertEqual(out[0]["count"]["skimmers"], {"EU": 1})

    def test_the_daily_file_keeps_us_cw_cq_on_the_band_in_the_window_once_per_slot(self):
        csv = ("callsign,de_pfx,de_cont,freq,band,dx,dx_pfx,dx_cont,mode,db,date,speed,tx_mode\n"
               "DL1A,DL,EU,28020.0,10m,N5AA,K,NA,CQ,10,2025-12-13 14:05:00,28,CW\n"
               "DL1A,DL,EU,28020.0,10m,N5AA,K,NA,CQ,12,2025-12-13 14:40:00,28,CW\n"     # same hour: one row
               "DL1A,DL,EU,28020.0,10m,N5AA,K,NA,CQ,12,2025-12-13 15:10:00,28,CW\n"
               "W3LPL,K,NA,28030.0,10m,K5OHY/P,K,NA,CQ,20,2025-12-13 14:10:00,28,CW\n"
               "W3LPL,K,NA,28030.0,10m,DL5ZZ,DL,EU,CQ,20,2025-12-13 14:10:00,28,CW\n"   # not US
               "W3LPL,K,NA,14030.0,20m,N5AA,K,NA,CQ,20,2025-12-13 14:10:00,28,CW\n"     # other band
               "W3LPL,K,NA,28030.0,10m,N5AA,K,NA,DX,20,2025-12-13 14:10:00,28,CW\n"     # not CQ
               "W3LPL,K,NA,28030.0,10m,N5AA,K,NA,CQ,20,2025-12-13 14:10:00,28,RTTY\n"   # not CW
               "W3LPL,K,NA,28030.0,10m,N5AA,K,NA,CQ,20,2025-12-13 13:59:00,28,CW\n")    # before the window
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("20251213.csv", csv)
        with mock.patch.object(ds, "rbn_day_zip", return_value=buf.getvalue()), mock.patch.object(ds.disk_cache, "get_frame", return_value=None), \
                mock.patch.object(ds.disk_cache, "put_frame"):
            got = ds.rbn_band_cq("20251213", "10m", T("2025-12-13 14:00"), T("2025-12-13 16:00"), 60)
        self.assertEqual(sorted(map(tuple, got.astype(str).values.tolist())),
                         [("DL1A", "EU", "N5AA", "2025-12-13 14:00:00"), ("DL1A", "EU", "N5AA", "2025-12-13 15:00:00"),
                          ("W3LPL", "NA", "K5OHY/P", "2025-12-13 14:00:00")])

    def test_north_america_survives_the_disk_copy(self):
        """The disk copy is CSV, where RBN's "NA" reads back as missing: it must come back as North America, and an unknown continent as unknown."""
        import tempfile
        from pathlib import Path
        csv = ("callsign,de_pfx,de_cont,freq,band,dx,dx_pfx,dx_cont,mode,db,date,speed,tx_mode\n"
               "W3LPL,K,NA,28030.0,10m,N5AA,K,NA,CQ,20,2025-12-13 14:10:00,28,CW\n"
               "DL1A,DL,EU,28030.0,10m,N5AA,K,NA,CQ,20,2025-12-13 14:10:00,28,CW\n"
               "X1X,X,,28030.0,10m,N5AA,K,NA,CQ,20,2025-12-13 14:10:00,28,CW\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("20251213.csv", csv)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ds.disk_cache, "_name", lambda kind, key, ext: Path(d) / f"frame{ext}"), \
                mock.patch.object(ds.disk_cache, "_prune"), mock.patch.object(ds, "rbn_day_zip", return_value=buf.getvalue()):
            args = ("20251213", "10m", T("2025-12-13 14:00"), T("2025-12-13 16:00"), 60)
            fresh = ds.rbn_band_cq(*args)                       # read from the file, and kept on disk
            again = ds.rbn_band_cq(*args)                       # read back from the disk
        self.assertEqual(sorted(fresh["cont"]), ["", "EU", "NA"])
        self.assertEqual(sorted(again["cont"]), ["", "EU", "NA"])

    def test_the_collector_window_gets_continents_and_slots(self):
        df = pd.DataFrame({"spotter": ["DL1A-2", "W3LPL"], "band": ["10m", "10m"], "dx": ["N5AA", "N5AA"], "snr": [10, 20],
                           "time": ["2026-12-12 14:40:00", "2026-12-12 14:05:00"]})
        with mock.patch("live_rbn.window", return_value=df):
            got = ds.rbn_from_collector(T("2026-12-12 14:00"), T("2026-12-12 16:00"), "10m", 60)
        self.assertEqual(sorted(got["cont"]), ["EU", "NA"])
        self.assertEqual(set(got["time"]), {T("2026-12-12 14:00")})
        with mock.patch("live_rbn.window", return_value=None):
            self.assertIsNone(ds.rbn_from_collector(T("2026-12-12 14:00"), T("2026-12-12 16:00"), "10m", 60))

    def test_near_you_uses_the_us_licence_list(self):
        import numpy as np
        with mock.patch("rbn_clues.places", return_value=(np.array([32.0, 40.7, np.nan]), np.array([-102.0, -74.0, np.nan]))):
            self.assertEqual(ds.near_us((32.0, -102.1), 500)({"N5AA", "W2FAR", "VE3X"}), {"N5AA"})
        self.assertEqual(ds.near_us((32.0, -102.1), 500)(set()), set())


if __name__ == "__main__":
    unittest.main()
