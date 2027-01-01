"""The fixes after the code review of 28 Nov 2026: the Log page carries on when RBN's site cannot be read, an accented name never costs a contact, the saved example
results fall back to a live calculation when they cannot be opened, and the NASA key check never shows the key."""
import gzip
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

import data_sources as ds
import frozen_data as fz
import log_check as lc
from test_app import errors, page

ROOT = Path(__file__).resolve().parent.parent
HEAD = b"<ADIF_VER:5>3.1.4 <EOH>\n"


class AccentedNames(unittest.TestCase):
    """A logging program counts a field's length in bytes (most do) or in characters. An accented letter is two bytes in UTF-8, so the two counts differ."""

    def read(self, data):
        return lc.parse_adif(data)

    def test_a_length_counted_in_bytes_keeps_the_contact_and_the_name(self):
        name = "José".encode("utf-8")                                                    # 5 bytes, 4 characters
        before_date = HEAD + b"<CALL:5>EA4XX<NAME:5>" + name + b"<QSO_DATE:8>20251023<TIME_ON:4>1400<BAND:3>20m<MODE:2>CW<EOR>\n"
        before_time = HEAD + b"<CALL:5>EA4XX<QSO_DATE:8>20251023<NAME:5>" + name + b"<TIME_ON:4>1400<BAND:3>20m<MODE:2>CW<EOR>\n"
        for data in (before_date, before_time):
            log = self.read(data)
            self.assertEqual(len(log), 1)
            self.assertEqual(log.attrs["no_time"], 0)
            self.assertEqual(str(log["time"].iloc[0]), "2025-10-23 14:00:00")

    def test_a_length_counted_in_characters_keeps_the_contact_too(self):
        data = HEAD + "<CALL:5>VE2XX<QTH:8>Montréal<QSO_DATE:8>20251023<TIME_ON:4>1400<BAND:3>20m<MODE:2>CW<EOR>\n".encode("utf-8")
        log = self.read(data)
        self.assertEqual(len(log), 1)
        self.assertEqual(log["band"].iloc[0], "20m")

    def test_the_same_record_as_text_or_bytes_reads_the_same(self):
        text = "<ADIF_VER:5>3.1.4 <EOH>\n<CALL:4>W1AW <QSO_DATE:8>20251023 <TIME_ON:4>1400 <BAND:3>20m <MODE:2>CW <STATE:2>CT <EOR>\n"
        self.assertTrue(self.read(text).equals(self.read(text.encode("utf-8"))))

    def test_an_older_windows_file_that_is_not_utf8_is_read(self):
        data = HEAD + "<CALL:5>EA4XX<NAME:4>José<QSO_DATE:8>20251023<TIME_ON:4>1400<BAND:3>20m<MODE:2>CW<COUNTRY:5>Spain<EOR>\n".encode("cp1252")
        log = self.read(data)
        self.assertEqual(len(log), 1)
        self.assertEqual(log["country"].iloc[0], "Spain")

    def test_the_fields_keep_their_text(self):
        f = lc._fields("<NAME:5>José<QTH:4>Lyon".encode("utf-8"))
        self.assertEqual(f, {"NAME": "José", "QTH": "Lyon"})


class RbnSiteDown(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"RBN_CACHE_DIR": self.cache.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.cache.cleanup()

    def test_a_reply_that_is_not_a_zip_file_is_an_error_and_is_not_kept(self):
        class Page:
            status_code, content = 200, b"<html>Down for maintenance</html>"

            def raise_for_status(self):
                pass
        with mock.patch.object(ds.requests, "get", return_value=Page()):
            with self.assertRaises(Exception) as caught:
                ds.rbn_day_zip("20250601")
        self.assertNotIsInstance(caught.exception, RuntimeError)                          # not "RBN has no file yet": a reply that could not be read
        self.assertIsNone(ds.disk_cache.get_bytes("rbnzip", "20250601"))                  # so the next try asks again

    def test_the_log_page_carries_on_when_rbn_cannot_be_reached(self):
        log = HEAD + b"".join(
            f"<CALL:{len(c)}>{c} <QSO_DATE:8>20250601 <TIME_ON:4>{t} <BAND:3>20m <MODE:2>CW <STATE:2>{s} <STATION_CALLSIGN:6>N0TEST <MY_GRIDSQUARE:6>EM10dg <EOR>\n".encode()
            for c, t, s in (("W1AW", "1400", "CT"), ("K2XX", "1405", "NY"), ("W3XX", "1410", "PA")))

        def offline(session, method, url, **kwargs):
            raise requests.ConnectionError(f"no connection to {url}")
        with mock.patch.object(requests.sessions.Session, "request", offline):
            at = page("log_page")
            at.session_state["log_saved"] = ("offline.adi", log)
            at.run()
        self.assertEqual(errors(at), [])
        warnings = " ".join(w.value for w in at.warning)
        self.assertIn("could not be read just now", warnings)
        self.assertIn("ConnectionError", warnings)
        self.assertNotIn("has no file", warnings)                                         # a site that did not answer is not a day with no file
        self.assertNotIn("log_spots", at.session_state)                                   # nothing is kept, so the next redraw tries again
        self.assertTrue(any("Read 3 contacts" in c.value for c in at.main.caption))     # the facts from the log are still there


class SavedExampleResults(unittest.TestCase):
    def test_results_that_cannot_be_opened_mean_a_live_calculation(self):
        with tempfile.TemporaryDirectory() as folder:
            with gzip.open(Path(folder) / "broken.results.pkl.gz", "wb") as f:
                f.write(b"not a pickle")
            with gzip.open(Path(folder) / "broken.lookups.json.gz", "wt", encoding="utf-8") as f:
                f.write("{not json")
            fz._results.cache_clear()
            fz._lookups.cache_clear()
            try:
                with mock.patch.object(fz, "DIR", Path(folder)), mock.patch.object(fz, "_open_example", return_value="broken"):
                    self.assertIsNone(fz.result("compare", 100.0))
                    self.assertIsNone(fz.lookup("places"))
            finally:
                fz._results.cache_clear()
                fz._lookups.cache_clear()


class MySpotsMapIsKept(unittest.TestCase):
    """The map is the slowest part of My spots, so it is built once for the same spots and settings and not again at every click."""

    def test_a_click_elsewhere_reuses_the_map_and_a_new_band_builds_one(self):
        from test_app import page_after_example
        from views import spots_view
        at = page_after_example("spots_page", "map")
        with mock.patch.object(spots_view, "build_map", wraps=spots_view.build_map) as built:
            at.run()
            self.assertEqual(errors(at), [])
            self.assertEqual(built.call_count, 1)
            first = at.get("iframe")[0].proto.srcdoc
            metric = [r for r in at.main.radio if r.key == "sr_grid_metric"][0]       # a choice on the Session report tab
            metric.set_value(metric.options[1])
            at.run()
            self.assertEqual(built.call_count, 1)                                     # the same map, not built again
            self.assertEqual(at.get("iframe")[0].proto.srcdoc, first)                 # and the very same page, so the browser keeps your zoom
            bands = [r for r in at.main.radio if r.key == "band_choice"][0]
            bands.set_value(bands.options[1])
            at.run()
            self.assertEqual(built.call_count, 2)                                     # another band is another map
            self.assertNotEqual(at.get("iframe")[0].proto.srcdoc, first)
            [r for r in at.main.radio if r.key == "band_choice"][0].set_value("All")
            at.run()
            self.assertEqual(built.call_count, 2)                                     # going back is instant
            self.assertEqual(at.get("iframe")[0].proto.srcdoc, first)
        self.assertEqual(errors(at), [])

    def test_only_a_few_maps_are_kept(self):
        from views import spots_view
        with mock.patch.object(spots_view.st, "session_state", {}), mock.patch.object(spots_view, "build_map") as built:
            built.return_value.get_root.return_value.render.side_effect = lambda: "map"
            import pandas as pd
            for n in range(spots_view.MAPS_KEPT + 3):
                spots = pd.DataFrame({"spotter": ["W1AW"] * (n + 1), "snr": [1.0] * (n + 1)})
                spots_view._map_html(spots, {"W1AW": (41.7, -72.7)}, (31.0, -102.0), "DM81", "K5OHY", False, "Street", "mi", "", None, "skimmer")
            self.assertEqual(len(spots_view.st.session_state["spots_map_cache"]), spots_view.MAPS_KEPT)


DAY_CSV = ("callsign,de_pfx,de_cont,freq,band,dx,dx_pfx,dx_cont,cqz,mode,db,date,speed,tx_mode\n"
           "K1AAA-2,K,NA,14050.0,20m,N0TEST,K,NA,5,CQ,10,2026-11-18 20:05:00,20,CW\n"
           "K1AAA-2,K,NA,14050.0,20m,W9XYZ,K,NA,5,CQ,10,2026-11-18 20:10:00,20,CW\n"
           "K2BBB,K,NA,7050.0,40m,W9XYZ,K,NA,5,CQ,10,2026-11-18 20:20:00,20,CW\n"
           "K3CCC,K,NA,14050.0,20m,N0TEST,K,NA,5,CQ,12,2026-11-18 23:50:00,20,CW\n")


def day_zip():
    import io
    import zipfile
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("20261118.csv", DAY_CSV)
    return buffer.getvalue()


class RbnDayReadOnce(unittest.TestCase):
    """A real log's first visit read each RBN day file twice (once for your spots, once for who was listening). It is read once now, and the listening table is kept."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"RBN_CACHE_DIR": self.cache.name})
        self.env.start()
        ds._download_rbn_day.clear()
        ds.load_rbn_listening.clear()

    def tearDown(self):
        ds._download_rbn_day.clear()
        ds.load_rbn_listening.clear()
        self.env.stop()
        self.cache.cleanup()

    def test_the_day_is_read_once_for_your_spots_and_who_was_listening(self):
        import pandas as pd
        with mock.patch.object(ds, "rbn_day_zip", return_value=day_zip()) as fetched, mock.patch.object(ds, "listening_day", wraps=ds.listening_day) as second_read:
            spots = ds._download_rbn_day("20261118", "N0TEST")
            listening = ds.load_rbn_listening(("20261118",), pd.Timestamp("2026-11-18 20:00"), pd.Timestamp("2026-11-18 21:00"))
        self.assertEqual(len(spots), 2)
        self.assertEqual(fetched.call_count, 1)                                           # the file is opened once
        self.assertEqual(second_read.call_count, 0)                                       # the listening came from that same reading
        self.assertEqual(sorted(zip(listening["band"], listening["b"])), [("20m", "K1AAA-2"), ("40m", "K2BBB")]) # each receiver as it is called, 23:50 is outside

    def test_a_day_file_with_no_band_column_takes_the_band_from_the_frequency(self):
        import io
        import zipfile
        import pandas as pd
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("day.csv", "callsign,dx,db,freq,date\nW1AW-1,N0TEST,12,14050.0,2026-11-18 20:05:00\nK2BBB,W9XYZ,8,7020.0,2026-11-18 20:20:00\n")
        with mock.patch.object(ds, "rbn_day_zip", return_value=buffer.getvalue()):
            spots = ds._download_rbn_day("20261118", "N0TEST")
            listening = ds.load_rbn_listening(("20261118",), pd.Timestamp("2026-11-18 20:00"), pd.Timestamp("2026-11-18 21:00"))
        self.assertEqual(list(spots["band"]), ["20m"])
        self.assertEqual(sorted(zip(listening["band"], listening["b"])), [("20m", "W1AW-1"), ("40m", "K2BBB")])

    def test_the_listening_table_matches_the_old_reading_away_from_the_ends(self):
        import pandas as pd
        raw = day_zip()
        start, end = pd.Timestamp("2026-11-18 20:00"), pd.Timestamp("2026-11-18 21:00")
        old = lc.listening_from_zip(raw, start, end)
        with mock.patch.object(ds, "rbn_day_zip", return_value=raw):
            new = ds.load_rbn_listening(("20261118",), start, end)                        # nothing kept yet: the day is read for the listening alone
        key = lambda d: sorted(zip(d["band"], pd.to_datetime(d["slot"]), d["b"]))
        self.assertEqual(key(new), key(old))


class LogPageRedraws(unittest.TestCase):
    def test_the_share_picture_and_log_facts_are_made_once(self):
        import share_card
        at = page("log_page")
        at.run()
        {b.key: b for b in at.main.button}["open_example_storm-kp9"].click()
        with mock.patch.object(share_card, "share_png", wraps=share_card.share_png) as drawn, mock.patch.object(lc, "worked_summary", wraps=lc.worked_summary) as worked:
            at.run()
            at.run()
            at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(drawn.call_count, 1)                                             # the share picture is drawn once, not at every click
        self.assertEqual(worked.call_count, 1)

    def test_attached_places_are_not_copied_at_every_step(self):
        import copy
        import log_foundations as lf
        import pandas as pd
        log = pd.DataFrame({"call": ["W1AW"]})
        places = lf.shared({"W1AW": {"lat": 41.7}})
        log.attrs["call_places"] = places
        receivers = lf.shared(pd.DataFrame({"rx": ["K1AAA"], "band": ["20m"]}))
        log.attrs["receivers"] = receivers
        later = log.assign(x=1)[["call", "x"]]
        self.assertIs(later.attrs["call_places"], places)                                 # the same one, not a copy
        self.assertIs(later.attrs["receivers"], receivers)
        self.assertEqual(later.attrs["call_places"]["W1AW"]["lat"], 41.7)
        self.assertEqual(type(receivers[receivers["band"] == "20m"]), pd.DataFrame)       # anything worked out from it is an ordinary table
        self.assertIs(copy.deepcopy(places), places)


class FirstOpenOfARealLog(unittest.TestCase):
    def test_a_station_wanted_twice_at_once_is_looked_up_once(self):
        import threading
        import time
        asked = []

        def slow_lookup(call, skimmers=None):
            asked.append(call)
            time.sleep(0.3)
            return (41.7, -72.7, "FN31", "FCC (callook.info)")
        with mock.patch.object(ds, "lookup_callsign_location", slow_lookup), mock.patch.object(ds.disk_cache, "get_frame", return_value=None), \
                mock.patch.object(ds.disk_cache, "put_frame"):
            ds._RECENT.pop("W1TEST", None)
            answers = []
            threads = [threading.Thread(target=lambda: answers.append(ds._found("W1TEST", {}))) for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            ds._RECENT.pop("W1TEST", None)
        self.assertEqual(asked, ["W1TEST"])
        self.assertEqual(len(answers), 3)
        self.assertTrue(all(a[2] == "FN31" for a in answers))

    def test_the_comparison_reuses_the_wspr_the_band_conditions_fetched(self):
        import pandas as pd
        from views import log_view as lv
        frame = pd.DataFrame({"time": pd.date_range("2026-11-12 18:00", "2026-11-12 23:00", freq="10min"), "snr": 1.0})
        with mock.patch.object(lv.st, "session_state", {}), mock.patch.object(lv, "load_nearby", return_value=frame) as fetched:
            wspr_for = lv._nearby("abc", (31.5, -100.5), 500)
            wspr_for(pd.Timestamp("2026-11-12 18:00"), pd.Timestamp("2026-11-12 23:00"))           # the band conditions: the whole stretch
            part = wspr_for(pd.Timestamp("2026-11-12 19:00"), pd.Timestamp("2026-11-12 20:00"))    # the comparison: an hour inside it
            wspr_for(pd.Timestamp("2026-11-13 01:00"), pd.Timestamp("2026-11-13 02:00"))           # outside what was fetched: asked
        self.assertEqual(fetched.call_count, 2)
        self.assertEqual((part["time"].min(), part["time"].max()), (pd.Timestamp("2026-11-12 19:00"), pd.Timestamp("2026-11-12 20:00")))   # both ends included
        self.assertEqual(len(part), 7)

    def test_the_wspr_analysis_gives_the_same_answer_as_before(self):
        import pandas as pd
        import conditions as cond
        rows = [("2026-11-12 19:10", "K1AAA", 41.0, -72.0, "20m", 30.0, -12.0), ("2026-11-12 19:40", "K1AAA", 41.5, -72.5, "20m", 30.0, -8.0),
                ("2026-11-12 19:20", "DL1BBB", 50.0, 8.0, "20m", 37.0, -20.0), ("2026-11-12 19:50", "W6CCC", 34.0, -118.0, "40m", 23.0, -15.0),
                ("2026-11-12 19:55", "W6CCC", 34.0, -118.0, "40m", 23.0, -11.0)]
        spots = pd.DataFrame([{"time": pd.Timestamp(t), "tx": "W5TX", "tx_lat": 31.0, "tx_lon": -100.0, "rx": rx, "rx_lat": la, "rx_lon": lo, "band": b, "power": p,
                               "snr": s} for t, rx, la, lo, b, p, s in rows])
        res = cond.analyze(spots, (31.5, -100.5), 100.0, "CW", pd.Timestamp("2026-11-12 20:00").to_pydatetime())
        rec = res["receivers"].set_index("rx")
        self.assertEqual(list(res["receivers"]["rx"]), ["DL1BBB", "K1AAA", "W6CCC"])                   # band then receiver, as the loop gave them
        self.assertAlmostEqual(rec.at["K1AAA", "adj"], -10.0 + 50 - 30)                                 # the middle of its reports, restated to 100 W
        self.assertEqual(int(rec.at["K1AAA", "reports"]), 2)
        self.assertEqual(rec.at["W6CCC", "band"], "40m")
        self.assertTrue(bool(rec.at["K1AAA", "recent"]) and bool(rec.at["K1AAA", "earlier"]))            # reports either side of 19:30
        self.assertFalse(bool(rec.at["W6CCC", "earlier"]))
        self.assertGreater(rec.at["DL1BBB", "km"], 8000)
        place = cond._path(31.5, -100.5, 41.0, -72.0)                                                   # K1AAA's first report gives its place
        self.assertAlmostEqual(rec.at["K1AAA", "km"], place[0])


class EmptyLogPage(unittest.TestCase):
    def test_everything_under_the_uploader_is_one_block(self):
        at = page("log_page").run()
        self.assertEqual(errors(at), [])

        def inside(node):
            found = []
            for child in getattr(node, "children", {}).values():
                found.append(child)
                found += inside(child)
            return found
        tops = list(at.main.children.values())
        holder = [t for t in tops if any("Upload an ADIF log" in str(getattr(e, "body", getattr(e, "value", ""))) for e in inside(t))]
        self.assertEqual(len(holder), 1)                                                                # the message is inside a block, not loose on the page
        held = inside(holder[0])
        self.assertTrue(any(getattr(e, "label", "") == "Open this example" for e in held))              # with the example cards
        self.assertFalse(any("Upload an ADIF log" in str(getattr(t, "body", getattr(t, "value", ""))) for t in tops))


class ComparePageClicks(unittest.TestCase):
    def test_a_chart_is_drawn_once_for_the_same_inputs(self):
        from test_app import page_after_example
        from matplotlib.figure import Figure
        import ui_common
        ui_common._shared_charts()[0].clear()                                             # another test may have drawn this example already
        at = page_after_example("compare_page", "quick")
        real = Figure.savefig
        made = []

        def counted(fig, *a, **k):
            made.append(fig)
            return real(fig, *a, **k)
        with mock.patch.object(Figure, "savefig", counted):
            at.run()
            first = len(made)
            at.run()
            at.run()
        self.assertEqual(errors(at), [])
        self.assertGreater(first, 5)                                                      # the charts are drawn the first time
        self.assertEqual(len(made), first)                                                # and shown again as they were at the next clicks

    def test_only_a_few_chart_pictures_are_kept(self):
        from views import compare_view
        from matplotlib.figure import Figure

        def tiny(n):
            fig = Figure(figsize=(1, 1))
            fig.add_subplot().plot([0, n])
            return fig
        where = mock.Mock()
        with mock.patch.object(compare_view.st, "session_state", {}):
            for n in range(compare_view.CHARTS_KEPT + 5):
                compare_view._chart(where, tiny, n)
            self.assertEqual(len(compare_view.st.session_state["compare_charts"]), compare_view.CHARTS_KEPT)
        self.assertTrue(where.image.call_args[0][0].startswith(b"\x89PNG"))

    def test_the_receiver_table_is_the_middle_report_of_each_receiver(self):
        import pandas as pd
        import compare_stats as cs
        spots = pd.DataFrame({"spotter": ["K1AAA", "K1AAA", "K1AAA", "W6BBB-2", "W6BBB-2", "NOWHERE"], "snr": [10.0, 4.0, 7.0, -3.0, 1.0, 5.0]})
        locs = {"K1AAA": (41.0, -72.0), "W6BBB": (34.0, -118.0)}
        table = cs.receiver_table(spots, locs, (31.5, -100.5))
        self.assertEqual(list(table.index), ["K1AAA", "W6BBB-2"])                             # a receiver with no place is left out
        self.assertEqual(list(table["snr"]), [7.0, -1.0])
        self.assertEqual(list(table["spots"]), [3, 2])
        self.assertAlmostEqual(table.at["K1AAA", "km"], cs._inverse(31.5, -100.5, 41.0, -72.0)[0])
        self.assertTrue(cs.receiver_table(spots.iloc[0:0], locs, (31.5, -100.5)).empty)


class BandConditionsClicks(unittest.TestCase):
    def test_the_home_is_looked_up_once_and_its_warning_still_shows(self):
        from views import conditions_view as cv
        found = (40.0, -100.0, "near W1AW via center of United States", "No exact location found for W1AW, so the pin is approximate.")
        state = {}
        with mock.patch.object(cv.st, "session_state", state), mock.patch.object(cv, "find_home", return_value=found) as looked, \
                mock.patch.object(cv.st, "warning") as warned:
            for _ in range(3):
                self.assertEqual(cv._home("W1AW", "", {}, None), found[:3])
            cv._home("W1AW", "FN31", {}, None)                                            # another grid: looked up again
        self.assertEqual(looked.call_count, 2)
        self.assertEqual(warned.call_count, 4)                                            # the approximate-place warning at every click

    def test_find_home_says_when_a_place_is_approximate_without_drawing(self):
        with mock.patch.object(ds, "lookup_callsign_location", return_value=(39.8, -98.6, None, "center of United States (approximate - enter a grid for accuracy)")), \
                mock.patch.object(ds.st, "warning") as warned:
            lat, lon, label, note = ds.find_home("W1AW", "", {})
            self.assertIn("No exact location found for W1AW", note)
            self.assertEqual(warned.call_count, 0)
            self.assertEqual(ds.resolve_home("W1AW", "", {}), (lat, lon, label))       # resolve_home still shows it
            self.assertEqual(warned.call_count, 1)
        self.assertIsNone(ds.find_home("W1AW", "FN31pr", {})[3])

    def test_the_space_weather_feeds_are_asked_for_together_and_read_as_before(self):
        import threading
        import space_weather as sw
        seen, lock = set(), threading.Lock()
        answers = {"flux": [{"flux": "150", "time_tag": "t"}], "kp": [{"Kp": "2.33", "time_tag": "k"}], "scales": {"0": {k: {"Scale": "1"} for k in "RSG"}},
                   "wind": [{"proton_speed": "400", "time_tag": "w"}], "field": [{"bz_gsm": "-3", "bt": "5"}]}

        def fake(name, timeout=12):
            with lock:
                seen.add(threading.current_thread().name)
            if name in answers:
                return answers[name]
            raise requests.ConnectionError("down")                                        # a feed that fails is left out, as before
        with mock.patch.object(sw, "_get", fake):
            out = sw.fetch()
        self.assertEqual((out["flux"], out["kp"], out["wind"], out["bz"], out["bt"], out["R"]), (150.0, 2.33, 400.0, -3.0, 5.0, 1))
        self.assertIsNone(out["ssn"])
        self.assertGreater(len(seen), 1)                                                  # more than one asked at a time


class BandConditionsHeatMap(unittest.TestCase):
    """The heat map on Band conditions, from a saved example's real WSPR spots moved to the last half hour, with every outside service switched off."""

    def recent_spots(self):
        import pandas as pd
        from datetime import datetime, timezone
        frame = pd.read_csv(fz.DIR / "bush-house-ocf_nearby.csv.gz", parse_dates=["time"])
        frame = frame[frame["time"] >= frame["time"].max() - pd.Timedelta(minutes=30)].copy()
        now = pd.Timestamp(datetime.now(timezone.utc).replace(tzinfo=None))
        frame["time"] = frame["time"] + (now - pd.Timedelta(minutes=3) - frame["time"].max())
        return frame.reset_index(drop=True)

    def run_page(self, style=None, view=None, band=None):
        from views import conditions_view as cv
        spots = self.recent_spots()

        def offline(session, method, url, **kwargs):
            raise requests.ConnectionError("offline in this test")
        at = page("conditions_page", call="K5OHY")
        if style:
            at.session_state["cond_map_style"] = style
        if view:
            at.session_state["cond_heat_view"] = view
        if band:
            at.session_state["cond_band"] = band
        with mock.patch.object(requests.sessions.Session, "request", offline), mock.patch.object(cv, "_nearby_spots", return_value=(spots, False)), \
                mock.patch.object(cv, "_reported_grid", return_value="DM81wx"):
            at.run()
        return at

    def test_the_page_opens_on_the_receivers_map_as_before(self):
        at = self.run_page()
        self.assertEqual(errors(at), [])
        self.assertTrue(any("Map of receivers that would hear you" in h.proto.body for h in at.get("html")))
        self.assertFalse(any("leaflet" in i.proto.srcdoc.lower() for i in at.get("iframe")))      # no heat map until it is chosen

    def test_the_heat_map_shows_the_receivers_that_would_hear_you(self):
        from views import conditions_view as cv
        at = self.run_page(style=cv.MAP_STYLES[1])
        self.assertEqual(errors(at), [])
        maps = [i.proto.srcdoc for i in at.get("iframe") if "leaflet" in i.proto.srcdoc.lower()]
        self.assertEqual(len(maps), 1)
        self.assertIn("heatLayer", maps[0])
        self.assertTrue(any("Heat map of the receivers near you" in h.proto.body for h in at.get("html")))
        caption = " ".join(c.value for c in at.caption)
        self.assertIn("restated for your power and mode", caption)
        self.assertIn("may simply have no receiver", caption)

    def test_power_mode_and_antenna_are_at_the_top_of_the_page(self):
        at = self.run_page()
        self.assertEqual(errors(at), [])
        top = [w.label for w in list(at.main.number_input) + list(at.main.selectbox)]
        for label in ("Power (watts)", "Mode", "Antenna vs theirs (dB)"):
            self.assertIn(label, top)
        side = [w.label for w in list(at.sidebar.number_input) + list(at.sidebar.selectbox)]
        self.assertNotIn("Power (watts)", side)
        self.assertNotIn("Mode", side)
        self.assertIn("Safety margin (dB)", [s.label for s in at.sidebar.slider])               # the fine-tuning stays in the sidebar

    def test_a_link_still_sets_power_and_mode_in_their_new_place(self):
        from views import conditions_view as cv
        spots = self.recent_spots()

        def offline(session, method, url, **kwargs):
            raise requests.ConnectionError("offline in this test")
        at = page("conditions_page", call="K5OHY", power="5", mode="SSB")
        with mock.patch.object(requests.sessions.Session, "request", offline), mock.patch.object(cv, "_nearby_spots", return_value=(spots, False)), \
                mock.patch.object(cv, "_reported_grid", return_value="DM81wx"):
            at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual([w.value for w in at.main.number_input if w.label == "Power (watts)"], [5.0])
        self.assertEqual([w.value for w in at.main.selectbox if w.label == "Mode"], ["SSB"])

    def test_the_band_buttons_pick_one_band_at_a_time(self):
        import re
        from views import conditions_view as cv
        at = self.run_page(style=cv.MAP_STYLES[1], view=cv.HEAT_VIEWS["observed"], band="20m")
        self.assertEqual(errors(at), [])
        caption = " ".join(c.value for c in at.caption)
        self.assertRegex(caption, r"heard the WSPR stations near you on 20m, each counted once")             # that band alone
        pills = [p for p in at.get("button_group") if p.proto.label == "Look closer at a band"][0]
        from streamlit.proto.ButtonGroup_pb2 import ButtonGroup
        self.assertEqual(ButtonGroup.ClickMode.Name(pills.proto.click_mode), "SINGLE_SELECT")              # one at a time: a new band replaces the last

    def test_all_bands_is_chosen_first_and_brings_every_band_back(self):
        import re
        from views import conditions_view as cv

        def row(at):
            return [p for p in at.get("button_group") if p.proto.label == "Look closer at a band"][0]

        def greyed(at):
            return any(re.search(r'class="cd-tile[^"]* dim"', h.proto.body) for h in at.get("html"))
        at = self.run_page()
        self.assertEqual((errors(at), row(at).value, greyed(at)), ([], cv.ALL_BANDS, False))
        self.assertEqual(row(at).options[0], cv.ALL_BANDS)
        at = self.run_page(band="20m")
        self.assertEqual((errors(at), greyed(at)), ([], True))
        at = self.run_page(band=cv.ALL_BANDS)
        self.assertEqual((errors(at), greyed(at)), ([], False))

    def test_what_wspr_showed_counts_more_receivers_than_the_estimate(self):
        import re
        from views import conditions_view as cv
        counts = {}
        for view in cv.HEAT_VIEWS.values():
            at = self.run_page(style=cv.MAP_STYLES[1], view=view)
            self.assertEqual(errors(at), [])
            found = re.search(r"Heat: the (\d+) receiver", " ".join(c.value for c in at.caption))
            counts[view] = int(found.group(1))
        self.assertGreater(counts[cv.HEAT_VIEWS["observed"]], counts[cv.HEAT_VIEWS["estimate"]])

    def test_heat_points_land_on_the_receivers_own_places(self):
        import pandas as pd
        import conditions as cond
        home = (31.98, -102.08)
        spots = self.recent_spots()
        from datetime import datetime, timezone
        res = cond.analyze(spots, home, 100.0, "CW", datetime.now(timezone.utc).replace(tzinfo=None))
        points = cond.heat_points(res["receivers"], home)
        self.assertEqual(len(points), len(res["receivers"]))
        self.assertTrue((points["windows"] == 1.0).all())                                    # each receiver and band counts once
        first = spots.groupby("rx").head(1).set_index("rx")
        for r in points.head(20).itertuples():
            self.assertAlmostEqual(r.lat, float(first.at[r.rx, "rx_lat"]), places=4)
            self.assertAlmostEqual(r.lon, float(first.at[r.rx, "rx_lon"]), places=4)
        self.assertTrue(cond.heat_points(res["receivers"].iloc[0:0], home).empty)


class LogMapsQuicker(unittest.TestCase):
    def test_a_template_is_compiled_once_and_maps_still_differ_by_their_content(self):
        import folium
        import maps  # noqa: F401  (installs the shared templates)
        import branca.element as be
        self.assertIs(be.Template("<b>{{ this.x }}</b>"), be.Template("<b>{{ this.x }}</b>"))
        a, b = folium.Map(), folium.Map()
        folium.Marker((10, 10), popup=folium.Popup("<b>first</b>")).add_to(a)
        folium.Marker((20, 20), popup=folium.Popup("<b>second</b>")).add_to(b)
        ha, hb = a.get_root().render(), b.get_root().render()
        self.assertIn("first", ha)
        self.assertNotIn("second", ha)
        self.assertIn("second", hb)

    def test_the_worked_map_groups_stations_and_their_contacts(self):
        import pandas as pd
        import maps
        rows = pd.DataFrame({"call": ["W1AW", "K2XX", "W1AW"], "band": ["20m", "20m", "40m"], "lat": [41.7, 40.7, 41.7], "lon": [-72.7, -74.0, -72.7],
                             "time": pd.to_datetime(["2026-11-12 18:05", "2026-11-12 18:01", "2026-11-12 17:59"]), "rst_rcvd": ["579", "", "599"],
                             "rst_sent": ["599", "559", ""], "place": "centre of its grid square", "s": [7.0, float("nan"), 9.0], "bands_worked": [2, 1, 2]})
        html = maps.build_map(pd.DataFrame({"spotter": [], "band": [], "snr": [], "time": pd.to_datetime([])}), {}, (31.5, -100.5), "DM91", "K5OHY", False,
                              "Street", "mi", None, contacts=rows, show_spots=False, contact_paths=False, show_legend=False).get_root().render()
        self.assertIn("W1AW · 2 contacts · worked on 2 bands", html)
        self.assertIn("K2XX · 1 contact · worked on 1 band", html)
        w1aw = html[html.index("<b>W1AW</b>"):]
        self.assertLess(w1aw.index("17:59Z"), w1aw.index("18:05Z"))                       # a station's contacts in time order
        self.assertIn("0 0 0 2.5px #111", html)                                           # the ring for a station worked on two bands


class NasaKeyCheck(unittest.TestCase):
    def test_a_failed_connection_never_shows_the_key(self):
        key = "TESTKEY1234567890abcdef"

        def down(url, params=None, **kwargs):
            raise requests.ConnectionError(f"Max retries exceeded with url: /DONKI/GST?api_key={params['api_key']}")
        for status in (None, 500):
            with mock.patch.dict(os.environ, {"NASA_API_KEY": key}):
                if status is None:
                    patch = mock.patch("requests.get", down)
                else:
                    reply = mock.Mock(status_code=status, text=f"error for url ...api_key={key}")
                    reply.raise_for_status.side_effect = requests.HTTPError(f"500 Server Error for url: ...api_key={key}")
                    patch = mock.patch("requests.get", return_value=reply)
                with patch, mock.patch("builtins.print"):
                    with self.assertRaises(SystemExit) as stop:
                        runpy.run_path(str(ROOT / "check_nasa_key.py"), run_name="__main__")
            self.assertNotIn(key, str(stop.exception.code), status)


if __name__ == "__main__":
    unittest.main()
