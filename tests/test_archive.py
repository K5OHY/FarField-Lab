"""The collector's archive of finished days (collector/rbn_archive.py) and the app's use of it: a day is sorted by callsign, served by callsign, the table of
who was listening is the app's own, old days are forgotten, and the app gets exactly the same tables from the collector as from RBN's file, falling back
to RBN's file when the collector does not keep a day. No network: RBN's file is a small made-up one.

    python -m unittest tests.test_archive -v
"""
import io
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "collector"))
sys.path.insert(0, HERE)

import pandas as pd  # noqa: E402

import rbn_archive as ra  # noqa: E402
import rbn_service as svc  # noqa: E402

DAY = "20261118"
CSV = ("callsign,de_pfx,de_cont,freq,band,dx,dx_pfx,dx_cont,mode,db,date,speed,tx_mode\n"
       "K1AAA-2,K,NA,14050.0,20m,N0TEST,K,NA,CQ,10,2026-11-18 20:05:00,20,CW\n"
       "K1AAA-2,K,NA,14050.0,20m,W9XYZ,K,NA,CQ,12,2026-11-18 20:10:00,22,CW\n"
       "K2BBB,K,NA,7050.0,40m,W9XYZ,K,NA,CQ,8,2026-11-18 20:20:00,,CW\n"
       "K2BBB,K,NA,7050.0,40m,DL9XYZ,DL,EU,CQ,11,2026-11-18 20:21:00,21,CW\n"      # a European station, as every real day has
       "DL1CCC,DL,EU,14051.0,20m,N0TEST,K,,CQ,15,2026-11-18 20:31:00,24,CW\n"
       "K3DDD,K,NA,14052.0,,N0TEST,K,NA,CQ,7,2026-11-18 20:40:00,25,CW\n"            # no band: kept as a spot, not as a listening skimmer (as the app)
       "K4EEE,K,NA,14053.0,20m,N0TEST,K,NA,CQ,9,2026-11-18 23:50:00,26,RTTY\n")


def day_zip(folder, text=CSV, day=DAY):
    path = Path(folder) / f"{day}.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{day}.csv", text)
    return path


class Building(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.arch = ra.Archive(Path(self.tmp.name) / "archive")
        self.spots, self.calls = self.arch.build(DAY, day_zip(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_spot_is_kept_under_the_callsign_that_was_spotted(self):
        self.assertEqual((self.spots, self.calls), (7, 3))
        text = self.arch.spots_csv(DAY, "N0TEST")
        lines = text.strip().split("\n")
        self.assertEqual(lines[0], CSV.split("\n")[0])                                       # the file's own header
        self.assertEqual(lines[1:], [l for l in CSV.strip().split("\n")[1:] if ",N0TEST," in l])   # the file's own lines, in the file's order

    def test_a_callsign_not_spotted_that_day_gets_just_the_header(self):
        self.assertEqual(self.arch.spots_csv(DAY, "K9NONE"), CSV.split("\n")[0] + "\n")

    def test_a_day_not_kept_is_none(self):
        self.assertIsNone(self.arch.spots_csv("20261117", "N0TEST"))
        self.assertIsNone(self.arch.listening_csv("20261117"))

    def test_the_receivers_table_is_the_apps_own(self):
        import log_check as lc
        raw = (Path(self.tmp.name) / f"{DAY}.zip").read_bytes()
        app = lc.listening_day(raw)
        kept = pd.read_csv(io.StringIO(self.arch.receivers_csv(DAY)))
        key = lambda d: sorted(zip(d["band"], pd.to_datetime(d["slot"]), d["b"]))
        self.assertEqual(key(kept), key(app))
        self.assertEqual(set(kept["b"]), {"K1AAA-2", "K2BBB", "DL1CCC", "K4EEE"})          # each receiver as it is called; K3DDD had no band

    def test_the_older_listening_table_still_counts_stations_for_apps_that_ask_for_it(self):
        kept = pd.read_csv(io.StringIO(self.arch.listening_csv(DAY)))
        self.assertEqual(set(kept["b"]), {"K1AAA", "K2BBB", "DL1CCC", "K4EEE"})            # the -2 is dropped, as before

    def test_a_day_kept_before_the_receivers_table_gets_one_without_being_sorted_again(self):
        import shutil
        import sqlite3
        db = sqlite3.connect(str(self.arch.folder / "index.db"))
        db.execute("delete from receivers")
        db.commit()
        db.close()
        self.assertFalse(self.arch.has_receivers(DAY))
        before = (self.arch.folder / f"{DAY}.blk").stat().st_mtime_ns
        archiver = ra.Archiver(self.arch, keep_days=100_000, log=lambda *_: None)   # kept however old DAY gets, so the pass does not prune it
        zip_path = Path(self.tmp.name) / f"{DAY}.zip"
        fake = lambda d, folder: Path(shutil.copy(zip_path, Path(folder) / "copy.zip"))  # noqa: E731
        with mock.patch.object(ra, "wanted_days", return_value=[DAY]), mock.patch.object(ra, "download", side_effect=fake), mock.patch.object(ra, "BETWEEN_DAYS", 0):
            self.assertEqual(archiver.run_once(), [])                                       # nothing new archived, only the table added
        self.assertTrue(self.arch.has_receivers(DAY))
        self.assertEqual((self.arch.folder / f"{DAY}.blk").stat().st_mtime_ns, before)       # the sorted spots were left alone
        self.assertIn("K1AAA-2", self.arch.receivers_csv(DAY))

    def test_a_file_with_no_band_column_takes_the_band_from_the_frequency(self):
        arch = ra.Archive(Path(self.tmp.name) / "other")
        no_band = "callsign,dx,db,freq,date\nW1AW-1,N0TEST,12,14050.0,2026-11-18 20:05:00\nK2BBB,W9XYZ,8,7020.0,2026-11-18 20:20:00\n"
        arch.build(DAY, day_zip(Path(self.tmp.name), no_band, DAY))
        kept = pd.read_csv(io.StringIO(arch.listening_csv(DAY)))
        self.assertEqual(sorted(zip(kept["band"], kept["b"])), [("20m", "W1AW"), ("40m", "K2BBB")])

    def test_old_days_are_forgotten(self):
        self.assertEqual(self.arch.prune(keep_days=31, today=date(2026, 12, 18)), [])
        self.assertEqual(self.arch.prune(keep_days=31, today=date(2026, 12, 20)), [DAY])
        self.assertEqual(self.arch.days(), [])
        self.assertFalse((self.arch.folder / f"{DAY}.blk").exists())

    def test_a_file_that_is_not_rbns_is_refused(self):
        bad = Path(self.tmp.name) / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("notes.txt", "hello")
        with self.assertRaises(ValueError):
            self.arch.build("20261117", bad)
        self.assertFalse(self.arch.has("20261117"))


class WhichDays(unittest.TestCase):
    def test_yesterday_once_rbn_has_had_time_and_a_month_before_it(self):
        days = ra.wanted_days(datetime(2026, 11, 28, 0, 20, tzinfo=timezone.utc), 31)
        self.assertEqual((days[0], days[-1], len(days)), ("20261127", "20261028", 31))
        self.assertIn("20261110", days)                                                       # back past 10 November
        early = ra.wanted_days(datetime(2026, 11, 28, 0, 5, tzinfo=timezone.utc), 31)
        self.assertEqual(early[0], "20261126")                                                # too early for yesterday's file


class Filling(unittest.TestCase):
    def test_missing_days_are_fetched_once_newest_first_and_a_missing_file_is_tried_later(self):
        with tempfile.TemporaryDirectory() as tmp:
            arch = ra.Archive(Path(tmp) / "archive")
            asked = []

            def fake_download(day, folder, timeout=300):
                asked.append(day)
                return None if day == "20261127" else day_zip(folder, CSV, day)               # yesterday not published yet
            filler = ra.Archiver(arch, keep_days=3, backfill=3, log=lambda text: None)
            now = datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)
            with mock.patch.object(ra, "download", fake_download), mock.patch.object(ra, "BETWEEN_DAYS", 0), \
                    mock.patch.object(ra, "datetime", wraps=datetime) as fake_dt:
                fake_dt.now.return_value = now
                self.assertEqual(filler.run_once(now), ["20261126", "20261125"])
                self.assertEqual(asked, ["20261127", "20261126", "20261125"])
                asked.clear()
                filler.run_once(now)
                self.assertEqual(asked, ["20261127"])                                          # only the one still missing is asked again
            self.assertEqual(arch.days(), ["20261125", "20261126"])
            self.assertEqual(list(Path(tmp, "archive").glob("*.zip*")), [])                    # the downloads are not kept


class Serving(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.arch = ra.Archive(Path(self.tmp.name) / "archive")
        self.arch.build(DAY, day_zip(self.tmp.name))
        store = svc.Store(Path(self.tmp.name) / "spots.db")

        class Idle:
            connected, total, reconnects, started, last_error = False, 0, 0, 0, ""
        self.store = store
        self.server = svc.serve(store, Idle(), "127.0.0.1", 0, key="k", archive=self.arch)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.store.db.close()                         # Windows will not delete a database file that is still open
        self.tmp.cleanup()

    def get(self, path, key="k"):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.url + path, headers={"X-Api-Key": key} if key else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.headers.get("Content-Type"), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type"), e.read().decode()

    def test_a_callsigns_spots_and_who_was_listening_come_back_as_csv(self):
        code, ctype, body = self.get("/archive/spots?call=n0test&date=2026-11-18")
        self.assertEqual((code, ctype.split(";")[0]), (200, "text/csv"))
        self.assertEqual(body.count(",N0TEST,"), 4)
        code, ctype, body = self.get("/archive/listening?date=2026-11-18")
        self.assertEqual(code, 200)
        self.assertTrue(body.startswith("band,slot,b\n"))
        code, ctype, body = self.get("/archive/receivers?date=2026-11-18")
        self.assertEqual((code, ctype.split(";")[0]), (200, "text/csv"))
        self.assertIn(",K1AAA-2\n", body)

    def test_a_day_not_kept_bad_input_and_no_key_get_plain_answers(self):
        self.assertEqual(self.get("/archive/spots?call=N0TEST&date=2026-11-17")[0], 404)
        self.assertEqual(self.get("/archive/spots?call=N0TEST&date=18-Nov")[0], 400)
        self.assertEqual(self.get("/archive/spots?call=BAD%3BCALL&date=2026-11-18")[0], 400)
        self.assertEqual(self.get("/archive/listening?date=2026-11-18", key=None)[0], 401)

    def test_health_says_which_days_are_kept(self):
        import json
        code, _, body = self.get("/health", key=None)
        self.assertEqual(json.loads(body)["archive"]["days"], 1)


class TheAppUsesIt(unittest.TestCase):
    """The app asks the collector first and gets exactly the table RBN's file gives; when the collector does not keep the day, it reads RBN's file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.zip = day_zip(self.tmp.name)
        self.arch = ra.Archive(Path(self.tmp.name) / "archive")
        self.arch.build(DAY, self.zip)
        self.env = mock.patch.dict(os.environ, {"RBN_CACHE_DIR": str(Path(self.tmp.name) / "cache"), "LIVE_RBN_URL": "http://collector.test", "LIVE_RBN_KEY": "k"})
        self.env.start()
        import data_sources as ds
        self.ds = ds
        ds._download_rbn_day.clear()
        ds.load_rbn_listening.clear()

    def tearDown(self):
        self.ds._download_rbn_day.clear()
        self.ds.load_rbn_listening.clear()
        self.env.stop()
        self.tmp.cleanup()

    def collector(self, kind, day, call=None):
        return self.arch.receivers_csv(day) if kind == "receivers" else self.arch.spots_csv(day, call)

    def test_the_same_tables_from_the_collector_as_from_rbns_file(self):
        import live_rbn
        raw = self.zip.read_bytes()
        with mock.patch.object(live_rbn, "archived", self.collector), mock.patch.object(self.ds, "rbn_day_zip", side_effect=AssertionError("not downloaded")):
            kept = {c: self.ds._download_rbn_day(DAY, c) for c in ("N0TEST", "W9XYZ", "K9NONE")}
            listen_kept = self.ds.load_rbn_listening((DAY,), pd.Timestamp("2026-11-18 20:00"), pd.Timestamp("2026-11-18 21:00"))
        self.ds._download_rbn_day.clear()
        self.ds.load_rbn_listening.clear()
        for f in Path(self.tmp.name, "cache").glob("rbnlisten*"):
            f.unlink()
        with mock.patch.object(live_rbn, "archived", return_value=None), mock.patch.object(self.ds, "rbn_day_zip", return_value=raw):
            from_rbn = {c: self.ds._download_rbn_day(DAY, c) for c in kept}
            listen_rbn = self.ds.load_rbn_listening((DAY,), pd.Timestamp("2026-11-18 20:00"), pd.Timestamp("2026-11-18 21:00"))
        for c in kept:
            pd.testing.assert_frame_equal(kept[c].reset_index(drop=True), from_rbn[c].reset_index(drop=True))
        key = lambda d: sorted(zip(d["band"], d["slot"], d["b"]))
        self.assertEqual(key(listen_kept), key(listen_rbn))
        self.assertEqual(len(kept["N0TEST"]), 4)

    def test_a_day_the_collector_does_not_keep_is_read_from_rbn(self):
        import live_rbn
        with mock.patch.object(live_rbn, "archived", return_value=None), mock.patch.object(self.ds, "rbn_day_zip", return_value=self.zip.read_bytes()) as fetched:
            got = self.ds._download_rbn_day(DAY, "N0TEST")
        self.assertEqual(len(got), 4)
        self.assertEqual(fetched.call_count, 1)

    def test_no_collector_set_means_no_question_to_it(self):
        import live_rbn
        with mock.patch.dict(os.environ, {"LIVE_RBN_URL": ""}), mock.patch.object(live_rbn.requests, "get") as asked:
            self.assertIsNone(live_rbn.archived("spots", DAY, "N0TEST"))
        self.assertEqual(asked.call_count, 0)

    def test_a_collector_that_is_down_or_says_no_means_rbns_file(self):
        import live_rbn
        with mock.patch.object(live_rbn.requests, "get", side_effect=live_rbn.requests.ConnectionError("down")):
            self.assertIsNone(live_rbn.archived("spots", DAY, "N0TEST"))
        not_kept = mock.Mock(status_code=404, headers={"Content-Type": "application/json"}, text='{"error": "not kept"}')
        with mock.patch.object(live_rbn.requests, "get", return_value=not_kept):
            self.assertIsNone(live_rbn.archived("listening", DAY))


if __name__ == "__main__":
    unittest.main()
