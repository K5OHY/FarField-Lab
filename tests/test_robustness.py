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
