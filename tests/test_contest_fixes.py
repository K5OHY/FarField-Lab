"""Found with K5OHY's CWT log of 23 Dec 2026: calls 3830 writes with Ø, 3830 answering "too many requests", the bands of a contest log, and cards with nothing in them.
Made-up logs and pages; no network."""
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import data_sources as ds
import log_check as lc
import log_check_html as lh
import log_contest as kc
from views import log_view


def _log(calls, bands=("20m",), contest="CW-OPS"):
    tag = f"<CONTEST_ID:{len(contest)}>{contest} " if contest else ""
    return lc.parse_adif("".join(f"<CALL:{len(c)}>{c} <QSO_DATE:8>20261223 <TIME_ON:6>19{i:02d}00 <BAND:3>{bands[i % len(bands)]} <MODE:2>CW {tag}<EOR>\n"
                                 for i, c in enumerate(calls)))


class SlashedZero(unittest.TestCase):
    def test_a_zero_written_with_a_slash_is_the_call_rbn_has(self):
        self.assertEqual(kc.history_station("WØUO"), "W0UO")
        self.assertEqual(kc.history_station("wøuo(@N5XX)"), "W0UO")
        page = ('<div id="rightcol"><p><strong>CWT</strong></p><table><tr><td colspan=6><span class="x"><b>Single Op LP</b></span></td></tr></table></div>')
        self.assertEqual(kc.parse_3830(page)["classes"], {})                         # a class with no rows: nothing to match, nothing raised
        t = {"Single Op LP": pd.DataFrame({"rank": [1], "call": ["WØUO"], "station": ["W0UO"]})}
        self.assertEqual(kc.find_entry(t, "WØUO")[0], "Single Op LP")
        self.assertEqual(kc.find_entry(t, "w0uo")[0], "Single Op LP")

    def test_the_station_in_a_score_list_is_written_with_a_zero(self):
        from tests.test_contest import PAGE
        plain = kc.parse_3830(PAGE)["classes"]
        name = next(iter(plain))
        first = plain[name].iloc[0]["call"].split("(")[0]
        t = kc.parse_3830(PAGE.replace(first, "WØUO"))["classes"][name]
        self.assertEqual((t.iloc[0]["station"], t.iloc[0]["call"][:4]), ("W0UO", "WØUO"))      # matched as W0UO, shown as posted


class Busy3830(unittest.TestCase):
    def setUp(self):
        self.slept, self.clock = [], [100.0]

        def sleep(s):
            self.slept.append(round(s, 1))
            self.clock[0] += s
        for p in (mock.patch.object(ds, "time", mock.Mock(sleep=sleep, monotonic=lambda: self.clock[0])), mock.patch.object(ds, "_next_3830", 0.0),
                  mock.patch.object(ds, "_refused_3830", float("-inf"))):
            p.start()
            self.addCleanup(p.stop)

    def reply(self, status, retry=None):
        r = mock.Mock(status_code=status, text="page", headers={"Retry-After": retry} if retry else {})
        r.raise_for_status.side_effect = RuntimeError(status) if status >= 400 else None
        return r

    def test_pages_are_asked_for_one_after_another(self):
        with mock.patch.object(ds.requests, "get", side_effect=lambda *a, **k: self.reply(200)):
            for _ in range(3):
                ds._read_3830("u")
        self.assertEqual(self.slept, [ds.GAP_3830_S] * 2)

    def test_it_waits_and_tries_again(self):
        with mock.patch.object(ds.requests, "get", side_effect=[self.reply(429), self.reply(429, "7"), self.reply(200)]) as get:
            self.assertEqual(ds._read_3830("u"), "page")
        self.assertEqual(get.call_count, 3)
        self.assertEqual(self.slept, [5, 7])                                           # its own wait, then what the site asked for

    def test_it_gives_up_and_says_so(self):
        with mock.patch.object(ds.requests, "get", side_effect=lambda *a, **k: self.reply(429, "900")) as get:
            self.assertRaises(ds.TooManyRequests, ds._read_3830, "u")
            self.assertEqual(get.call_count, 3)
            self.assertLessEqual(max(self.slept), ds.BUSY_MAX_S)
            self.assertRaises(ds.TooManyRequests, ds._read_3830, "u")                  # and is left alone: not asked again...
            self.assertEqual(get.call_count, 3)
            self.clock[0] += ds.REFUSED_S
            self.assertRaises(ds.TooManyRequests, ds._read_3830, "u")                  # ...until a minute has gone
            self.assertGreater(get.call_count, 3)

    def test_another_error_is_not_tried_again(self):
        with mock.patch.object(ds.requests, "get", side_effect=lambda *a, **k: self.reply(404)) as get:
            self.assertRaises(RuntimeError, ds._read_3830, "u")
        self.assertEqual(get.call_count, 1)

    def test_the_history_says_which_sessions_could_not_be_read(self):
        editions = [{"arg": a, "label": f"1900Z Dec {d} 2026", "window": (pd.Timestamp(2026, 12, d, 18, 50), pd.Timestamp(2026, 12, d, 20, 10))}
                    for a, d in (("A", 23), ("B", 16), ("C", 9))]
        classes = {"Single Op LP": pd.DataFrame({"rank": [1, 2], "station": ["N5AW", "K5OHY"], "score": [12000.0, 9409.0]})}
        with mock.patch.object(log_view, "st") as st, mock.patch.object(log_view, "_3830_list", return_value=""), \
                mock.patch.object(log_view.kc, "parse_3830_list", return_value=editions), \
                mock.patch.object(log_view, "_class_pages", side_effect=lambda chosen: [(chosen[0], classes), (chosen[1], None), (chosen[2], classes)]):
            st.columns.return_value = (mock.Mock(), mock.Mock())
            log_view._contest_history(_log(["W1AAA"]), "K5OHY/P", "CWT")
        said = " ".join(str(c.args[0]) for c in st.caption.call_args_list + st.markdown.call_args_list)
        self.assertIn("could not be read for 1 of 3 sessions", said)
        self.assertIn("on 3830 in 2 of the last 3 sessions at 1900Z", said)
        self.assertIn("this one 9,409 · #2 of 2", said)


class HeatMapBands(unittest.TestCase):
    def test_a_contest_log_leaves_out_the_bands_with_no_contests(self):
        bands = ["10m", "12m", "15m", "17m", "20m", "30m", "40m", "60m", "80m"]
        self.assertEqual(kc.contest_bands(_log(["W1AAA"]), bands), ["10m", "15m", "20m", "40m", "80m"])
        self.assertIn("17m", kc.contest_bands(_log(["W1AAA"], ("17m",)), bands))        # worked, so it stays
        self.assertEqual(kc.contest_bands(_log(["W1AAA"], contest=""), bands), bands)    # any other log keeps every band

    def test_it_opens_on_the_busiest_band_and_uses_the_looked_up_places(self):
        log = _log(["W1AAA", "K2BBB", "N3CCC", "W4DDD", "K6EEE"], ("40m", "20m", "20m"))
        grid = pd.DataFrame({"band": ["17m", "20m", "40m"]})
        points = pd.DataFrame({"lat": [40.0], "lon": [-80.0], "windows": [2]})
        placed = pd.DataFrame({"lat": [41.0, 37.5], "lon": [-73.0, -122.0], "level": ["grid", "state"], "source": ["callbook", "log"]}, index=["K2BBB", "K6EEE"])
        with mock.patch.object(log_view, "st") as st, mock.patch.object(log_view, "_places_for", return_value=placed), \
                mock.patch.object(log_view.lc, "reach_points", return_value=points), mock.patch.object(log_view, "reach_map") as draw:
            pick, radio = mock.Mock(), mock.Mock()
            pick.selectbox.side_effect = lambda label, options, index, key: options[index]
            radio.radio.return_value = "The whole session"
            st.columns.return_value = (pick, radio)
            log_view._reach_map(grid, log, (32.0, -102.1), "heard", {}, "d")
        _, dots, _, band = draw.call_args[0]
        self.assertEqual(band, "20m")
        self.assertEqual(dict(zip(dots["call"], dots["c_lat"])), {"K2BBB": 41.0, "K6EEE": 37.5})
        said = " ".join(str(c.args[0]) for c in st.caption.call_args_list)
        self.assertIn("(1 not placed)", said)


class CardsThatFit(unittest.TestCase):
    def test_one_band_has_no_followers_heading(self):
        log = _log(["W1AAA", "K2BBB", "N3CCC"])
        html = lh.followers_html(log, lc.summary(log))
        self.assertNotIn("Who followed you", html)
        self.assertIn("Session notes", html)
        self.assertIn("Busiest stretch", html)

    def test_two_bands_keep_it(self):
        log = _log(["W1AAA", "K2BBB", "N3CCC"], ("20m", "40m"))
        self.assertIn("Nobody was worked on more than one band", lh.followers_html(log, lc.summary(log)))

    def test_no_empty_continent_table(self):
        import log_highlights as hl
        places = lc.contact_places(_log(["W1AAA", "K2BBB"]), (32.0, -102.1), looked_up={"W1AAA": (42.0, -71.0)})
        first, far = hl.first_by_continent(places), hl.farthest_by_band(places)
        html = lh.highlights_html(first, far, [])
        self.assertIn("The farthest contact on each band", html)
        self.assertNotIn("other continent", html)

    def test_a_weekly_contest_is_set_beside_another_session(self):
        for contest, word in (("CWT", "session"), ("CQ WW CW", "year")):
            with mock.patch.object(log_view, "st") as st:
                st.session_state = {}
                st.file_uploader.return_value = None
                log_view._contest_versus(_log(["W1AAA"]), contest, None, None, "NA")
            self.assertEqual(st.markdown.call_args[0][0], f"##### This log vs another {word}")
            self.assertIn(f"another {word}", st.file_uploader.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
