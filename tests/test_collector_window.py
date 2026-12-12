"""The collector's /recent window: every US station's CW CQ spots between a start and an end in the hours it holds, one band, grouped by
slot (collector/rbn_service.py), and the app's side of it (live_rbn.window). No network.

    python -m unittest tests.test_collector_window -v
"""
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "collector"))
sys.path.insert(0, HERE)

import rbn_service as svc  # noqa: E402
import live_rbn  # noqa: E402
from tests.test_collector import get  # noqa: E402

NOW = int(datetime(2026, 12, 12, 23, 30, tzinfo=timezone.utc).timestamp())


def at(hhmm):
    return int(datetime(2026, 12, 12, int(hhmm[:2]), int(hhmm[3:]), tzinfo=timezone.utc).timestamp())


def q(**kw):
    return {k: [str(v)] for k, v in kw.items()}


class TheQuestion(unittest.TestCase):
    def test_no_start_or_end_is_the_last_hour_as_before(self):
        self.assertEqual(svc.window_of(q(minutes=60), NOW), {})

    def test_a_contest_afternoon_on_one_band_by_hour(self):
        w = svc.window_of(q(start="2026-12-12T13:00", end="2026-12-12T22:00", band="10m", slot=60), NOW)
        self.assertEqual(w, {"start": at("13:00"), "end": at("22:00"), "band": "10m", "slot": 60})

    def test_a_short_window_needs_no_band(self):
        self.assertEqual(svc.window_of(q(start="2026-12-12 20:00", end="2026-12-12 21:30"), NOW)["band"], None)

    def test_plain_answers_for_what_cannot_be_asked(self):
        bad = [q(start="2026-12-12T13:00"),                                                         # no end
               q(start="noon", end="2026-12-12T14:00"),
               q(start="2026-12-12T14:00", end="2026-12-12T13:00"),                                 # backwards
               q(start="2026-12-10T13:00", end="2026-12-10T14:00", band="10m", slot=60),           # older than the 48 hours held
               q(start="2026-12-11T00:00", end="2026-12-12T02:00", band="10m", slot=60),           # longer than 24 hours
               q(start="2026-12-12T13:00", end="2026-12-12T22:00"),                                 # long, no band or slot
               q(start="2026-12-12T13:00", end="2026-12-12T22:00", band="10m"),
               q(start="2026-12-12T13:00", end="2026-12-12T22:00", band="11m", slot=60),
               q(start="2026-12-12T13:00", end="2026-12-12T22:00", band="10m", slot=7)]
        for b in bad:
            self.assertIsInstance(svc.window_of(b, NOW), str, b)


class TheAnswer(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = svc.Store(os.path.join(self.dir.name, "s.db"))
        rows = [(at("13:10"), "DL1AAA", 28020.0, "10m", "K5OHY", "CQ", 10, 25, "CW"),
                (at("13:40"), "DL1AAA", 28020.0, "10m", "K5OHY", "CQ", 14, 25, "CW"),      # same hour: one row, the best SNR
                (at("14:05"), "DL1AAA", 28020.0, "10m", "K5OHY", "CQ", 8, 25, "CW"),       # next hour: a row of its own
                (at("13:20"), "W3LPL", 28030.0, "10m", "N5XX", "CQ", 20, 28, "CW"),
                (at("13:20"), "W3LPL", 14030.0, "20m", "N5XX", "CQ", 20, 28, "CW"),        # another band
                (at("13:25"), "W3LPL", 28040.0, "10m", "DL5ZZ", "CQ", 20, 28, "CW"),       # not a US station
                (at("13:30"), "W3LPL", 28050.0, "10m", "K1ABC", "DX", 20, 28, "CW"),       # not a CQ
                (at("12:59"), "W3LPL", 28030.0, "10m", "N5XX", "CQ", 20, 28, "CW"),        # before the window
                (at("22:00"), "W3LPL", 28030.0, "10m", "N5XX", "CQ", 20, 28, "CW")]        # at its end: out
        self.store.add(rows)
        self.store.db.execute("insert into sessions values (?, ?)", (at("00:00"), NOW))
        self.store.db.commit()

    def tearDown(self):
        self.store.db.close()
        self.dir.cleanup()

    def test_one_row_per_station_skimmer_and_hour_on_the_band(self):
        a = svc.recent_answer(self.store, 0, now=NOW, start=at("13:00"), end=at("22:00"), band="10m", slot=60)
        got = sorted((r[0], r[1], r[2], r[3], r[4][11:16]) for r in a["rows"])
        self.assertEqual(got, [("DL1AAA", "10m", "K5OHY", 8, "14:05"), ("DL1AAA", "10m", "K5OHY", 14, "13:40"), ("W3LPL", "10m", "N5XX", 20, "13:20")])
        self.assertEqual(a["window"], ["2026-12-12 13:00:00", "2026-12-12 22:00:00"])
        self.assertEqual(a["minutes"], 540)
        self.assertTrue(a["covered"])
        self.assertEqual(a["gaps"], [])

    def test_without_a_slot_or_band_it_is_one_row_per_station_band_and_skimmer(self):
        a = svc.recent_answer(self.store, 0, now=NOW, start=at("13:00"), end=at("15:00"))
        self.assertEqual(sorted((r[0], r[1], r[2]) for r in a["rows"]), [("DL1AAA", "10m", "K5OHY"), ("W3LPL", "10m", "N5XX"), ("W3LPL", "20m", "N5XX")])

    def test_the_last_hour_works_as_before(self):
        self.store.add([(NOW - 600, "KM3T", 14033.0, "20m", "K5OHY", "CQ", 22, 24, "CW")])
        a = svc.recent_answer(self.store, 60, now=NOW)
        self.assertEqual([(r[0], r[2]) for r in a["rows"]], [("KM3T", "K5OHY")])
        self.assertEqual(a["minutes"], 60)

    def test_end_to_end_over_the_web(self):
        server = svc.serve(self.store, None, "127.0.0.1", 0, key=None, per_minute=1000)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with mock.patch.object(svc, "utc_now", return_value=NOW):
                status, body = get(base + "/recent?start=2026-12-12T13:00&end=2026-12-12T22:00&band=10m&slot=60")
                self.assertEqual((status, len(body["rows"])), (200, 3))
                status, body = get(base + "/recent?start=2026-12-12T13:00&end=2026-12-12T22:00")
                self.assertEqual(status, 400)
                self.assertIn("band and a slot", body["error"])
        finally:
            server.shutdown()
            server.server_close()


class TheApp(unittest.TestCase):
    def answer(self, body, status=200):
        r = mock.Mock(status_code=status, ok=status < 400, text="")
        r.json.return_value = body
        return r

    def test_the_rows_come_back_as_a_table_with_what_is_missing(self):
        body = {"minutes": 540, "window": ["2026-12-12 13:00:00", "2026-12-12 22:00:00"], "columns": ["spotter", "band", "dx", "snr", "time"],
                "rows": [["DL1AAA", "10m", "K5OHY", 14, "2026-12-12 13:40:00"]], "collected_from": None, "gaps": [["2026-12-12 15:00:00", "2026-12-12 15:30:00"]],
                "covered": True, "now": "2026-12-12 23:30:00"}
        with mock.patch.object(live_rbn, "base_url", return_value="http://c"), mock.patch.object(live_rbn.requests, "get", return_value=self.answer(body)) as g:
            df = live_rbn.window(pd.Timestamp("2026-12-12 13:00"), pd.Timestamp("2026-12-12 22:00"), "10m", 60)
        self.assertEqual(g.call_args.kwargs["params"], {"start": "2026-12-12T13:00:00", "end": "2026-12-12T22:00:00", "band": "10m", "slot": 60})
        self.assertEqual(list(df["dx"]), ["K5OHY"])
        self.assertEqual(df.attrs["missing_minutes"], 30.0)

    def test_an_older_collector_that_answers_the_last_hour_instead_gives_none(self):
        body = {"minutes": 60, "columns": ["spotter", "band", "dx", "snr", "time"], "rows": [], "now": "2026-12-12 23:30:00"}
        with mock.patch.object(live_rbn, "base_url", return_value="http://c"), mock.patch.object(live_rbn.requests, "get", return_value=self.answer(body)):
            self.assertIsNone(live_rbn.window(pd.Timestamp("2026-12-12 13:00"), pd.Timestamp("2026-12-12 22:00"), "10m"))

    def test_a_refusal_is_an_error(self):
        with mock.patch.object(live_rbn, "base_url", return_value="http://c"), mock.patch.object(live_rbn.requests, "get", return_value=self.answer({}, 400)):
            with self.assertRaises(RuntimeError):
                live_rbn.window(pd.Timestamp("2026-12-10 13:00"), pd.Timestamp("2026-12-10 22:00"), "10m")


if __name__ == "__main__":
    unittest.main()
