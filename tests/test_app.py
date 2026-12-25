"""Checks that drive the real app, page by page, with Streamlit's own test runner. The ones that need the internet (wspr.live,
NOAA) only run when you ask for them:

    python -m unittest discover -s tests -v                      (quick, offline)
    set RBN_TEST_NETWORK=1 && python -m unittest discover -s tests -v    (everything, a few minutes)
"""
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(HERE)

from streamlit.testing.v1 import AppTest  # noqa: E402

RUNNERS = tempfile.TemporaryDirectory(prefix="farfield_tests_", ignore_cleanup_errors=True)     # one for each process: test runs side by side never read a file another is writing
NETWORK = os.environ.get("RBN_TEST_NETWORK") == "1"
needs_network = unittest.skipUnless(NETWORK, "set RBN_TEST_NETWORK=1 to run the checks that use the internet")


def page(function, **params):
    """A page run on its own, as the menu would, with the web address parameters given."""
    runner = os.path.join(RUNNERS.name, f"rbn_{function}_runner.py")
    with open(runner, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.path.insert(0, r'%s')\nimport web\nweb.%s()\n" % (HERE, function))
    at = AppTest.from_file(runner, default_timeout=600)
    for key, value in params.items():
        at.query_params[key] = value
    return at


def errors(at):
    return [e.value[:200] for e in at.exception]


def click(at, label):
    [b for b in at.sidebar.button if b.label == label][0].click()
    at.run()


def pick_start(at, key):
    """Answers "What are you doing?" on the empty Compare page: 'now', 'done' or 'example'."""
    [b for b in at.main.button if b.key == f"start_{key}"][0].click()
    at.run()


def setup_lines(at):
    """The "Assumed setup" line, which is inside the summary card, as text."""
    import html
    import re
    found = [re.search(r"Assumed setup:[^<]*", m.value) for m in at.main.markdown]
    return [html.unescape(f.group(0)) for f in found if f]


def open_example(at, key):
    """Opens an example on the Compare page the way a visitor does: ask for the examples, then open one."""
    if not [b for b in at.main.button if b.key == f"hero_{key}"]:
        pick_start(at, "example")
    [b for b in at.main.button if b.key == f"hero_{key}"][0].click()
    at.run()


def page_after_example(function, key, as_own_spots=False):
    """A page opened right after an example's own button was pressed on another page: the example's spots and settings are
    already in the session, the way they are when a visitor moves between pages. With `as_own_spots` the spots are no longer
    marked as an example, as if the visitor had loaded them themself."""
    runner = os.path.join(RUNNERS.name, f"rbn_{function}_after_{key}_runner.py")
    lines = ["import sys", "sys.path.insert(0, r'%s')" % HERE, "import streamlit as st", "import web", "from views import inputs",
             "if 'started' not in st.session_state:", "    st.session_state['started'] = True", "    inputs.start_example(%r)" % key]
    if as_own_spots:
        lines.append("    st.session_state['_example'] = False")
    lines.append("web.%s()" % function)
    with open(runner, "w", encoding="utf-8") as f:
        f.write(chr(10).join(lines) + chr(10))
    return AppTest.from_file(runner, default_timeout=600)

class MySpotsPage(unittest.TestCase):
    def test_opens_with_the_load_and_example_buttons(self):
        at = page("spots_page").run()
        self.assertEqual(errors(at), [])
        self.assertEqual([b.label for b in at.sidebar.button], ["Load spots", "Try an example", "Start over"])

    def test_the_old_compare_checkbox_is_gone(self):
        at = page("spots_page").run()
        self.assertEqual([c.label for c in at.sidebar.checkbox if "Compare" in c.label], [])

    def test_a_link_fills_the_sidebar(self):
        at = page("spots_page", call="k5ohy", src="wspr", date="2026-10-04", band="20m", units="km").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["callsign_in"], "K5OHY")
        self.assertEqual(at.session_state["src_in"], "WSPR")
        self.assertEqual(at.session_state["day_in"], date(2026, 10, 4))
        self.assertEqual(at.session_state["band_choice"], "20m")
        self.assertEqual(at.session_state["units_in"], "km")
        self.assertIsNone(at.session_state["raw"])  # no go=1, so nothing is loaded until you click

    def test_a_link_from_the_log_page_sets_the_utc_time_window(self):
        from datetime import time
        at = page("spots_page", call="k5ohy", src="rbn", date="2026-10-23", t0="19:50", t1="22:42").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["_link_window"], (time(19, 50), time(22, 42)))
        slider = [s for s in at.sidebar.slider if s.label == "UTC time window"][0]
        self.assertEqual(slider.value, (time(19, 50), time(22, 42)))                              # the slider opens on the hours of the session
        bad = page("spots_page", call="k5ohy", src="rbn", date="2026-10-23", t0="22:42", t1="19:50").run()
        self.assertNotIn("_link_window", bad.session_state)                                      # a window the wrong way round is ignored
        none = page("spots_page", call="k5ohy", src="rbn", date="2026-10-23", t0="soon", t1="later").run()
        self.assertEqual(errors(none), [])

    def test_the_source_is_rbn_or_wspr_then_download_or_paste(self):
        at = page("spots_page").run()
        net = [r for r in at.sidebar.radio if r.key == "net_in"][0]
        self.assertEqual(net.options, ["RBN", "WSPR"])
        how = [r for r in at.sidebar.radio if r.key == "how_in"][0]
        how.set_value("Paste spots")
        at.run()
        self.assertEqual(at.session_state["src_in"], "Paste from RBN site")
        [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("WSPR")
        at.run()
        self.assertEqual(at.session_state["src_in"], "WSPR")
        self.assertEqual([r.key for r in at.sidebar.radio if r.key == "how_in"], [])
        [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("RBN")
        at.run()
        self.assertEqual(at.session_state["src_in"], "Paste from RBN site")  # it remembers your last RBN choice

    def test_switching_to_wspr_moves_the_date_from_yesterday_to_today(self):
        at = page("spots_page").run()
        yesterday = at.session_state["day_in"]
        [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("WSPR")
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual((at.session_state["day_in"] - yesterday).days, 1)
        [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("RBN")
        at.run()
        self.assertEqual(at.session_state["day_in"], yesterday)  # RBN has no file for today, so it steps back

    def test_a_day_you_picked_stays_when_you_switch_source(self):
        at = page("spots_page", call="K5OHY", src="rbn", date="2024-03-01").run()
        [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("WSPR")
        at.run()
        self.assertEqual(at.session_state["day_in"], date(2024, 3, 1))

    def test_a_date_range_is_picked_on_one_calendar(self):
        at = page("spots_page", call="K5OHY", src="rbn", date="2024-03-01..2024-03-03").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["span_in"], "Date range")
        self.assertEqual(tuple(at.session_state["range_in"]), (date(2024, 3, 1), date(2024, 3, 3)))
        self.assertEqual([d.label for d in at.sidebar.date_input], ["Dates (UTC)"])
        self.assertEqual(at.session_state["to_in"], date(2024, 3, 3))

    def test_start_over_clears_everything_and_goes_back_to_the_latest_day(self):
        at = page("spots_page", call="K5OHY", grid="DM81wx", src="wspr", date="2024-03-01").run()
        self.assertEqual(at.session_state["day_in"], date(2024, 3, 1))
        click(at, "Start over")
        self.assertEqual(errors(at), [])
        self.assertGreater(at.session_state["day_in"], date(2025, 1, 1))
        self.assertEqual(at.session_state["callsign_in"], "")
        self.assertEqual(at.session_state["grid_in"], "")
        self.assertEqual(at.session_state["src_in"], "Download by date")
        self.assertIsNone(at.session_state["raw"])

    def test_start_over_on_compare_clears_both_callsigns_and_keeps_wspr(self):
        at = page("compare_page", call="K5OHY", cb="N3HXZ", grid="DM81wx", src="wspr", date="2024-03-01").run()
        self.assertEqual(at.session_state["callsign_b_in"], "N3HXZ")
        click(at, "Start over")
        self.assertEqual(errors(at), [])
        for key in ("callsign_in", "callsign_b_in", "grid_in"):
            self.assertEqual(at.session_state[key], "", key)
        self.assertEqual(at.session_state["src_in"], "WSPR")

    def test_use_my_own_data_clears_an_example(self):
        at = page("spots_page").run()
        click(at, "Try an example")
        self.assertEqual(at.session_state["callsign_in"], "K5OHY")
        [b for b in at.main.button if b.label == "Use my own data instead"][0].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["callsign_in"], "")
        self.assertIsNone(at.session_state["raw"])
        self.assertFalse(at.session_state["_example"] if "_example" in at.session_state else False)

    def test_a_bad_link_is_ignored(self):
        at = page("spots_page", call="K5OHY", src="nonsense", date="not-a-date", band="99m", units="furlongs").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["callsign_in"], "K5OHY")
        self.assertIn(at.session_state["src_in"], ("Download by date", "Paste from RBN site", "WSPR"))

    def test_the_address_follows_the_sidebar(self):
        at = page("spots_page", call="K5OHY", src="wspr", date="2026-10-04").run()
        self.assertEqual(at.query_params["call"], ["K5OHY"])
        self.assertEqual(at.query_params["src"], ["wspr"])

    def test_empty_page_suggests_the_example_and_the_compare_page(self):
        at = page("spots_page").run()
        self.assertTrue(any("Try an example" in i.value for i in at.info))
        self.assertTrue(any("Compare antennas" in m.value for m in at.markdown))

    def test_the_empty_page_has_an_example_button_on_the_main_stage(self):
        at = page("spots_page").run()
        self.assertEqual([b.label for b in at.main.button], ["Try an example"])

    def test_the_example_shows_rbn_spots_on_the_map_and_a_shareable_link(self):
        at = page("spots_page").run()
        click(at, "Try an example")
        self.assertEqual(errors(at), [])
        self.assertTrue(any("Reverse Beacon Network" in i.value for i in at.info))
        self.assertEqual(at.session_state["kind"], "RBN")
        self.assertEqual(at.session_state["day_in"], date(2025, 10, 23))
        self.assertGreater(len(at.session_state["raw"]), 50)
        self.assertEqual(len(at.tabs), 2)  # Map & direction, Session report
        self.assertTrue(any("call=K5OHY" in c.value for c in at.sidebar.code))

    def test_the_map_has_band_buttons_for_the_bands_that_have_spots_and_opens_on_all(self):
        at = page_after_example("spots_page", "map").run()
        self.assertEqual(errors(at), [])
        self.assertEqual([s.label for s in at.sidebar.selectbox if s.label == "Band"], [])       # the sidebar Band box is gone from this page
        raw = at.session_state["raw"]
        raw = raw[raw["snr"] >= 0]                                                               # the page's minimum SNR is 0 dB
        bands = [r for r in at.main.radio if r.key == "band_choice"][0]
        self.assertEqual(bands.value, "All")
        present = set(raw["band"])
        self.assertGreater(len(present), 1)
        self.assertEqual(set(bands.options[1:]), {f"{b} ({n:,})" for b, n in raw["band"].value_counts().items()})   # only bands with spots, each with its count
        self.assertEqual(bands.options[0], f"All ({len(raw):,})")
        one = max(present, key=lambda b: (raw["band"] == b).sum())
        bands.set_value(one)
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["band_choice"], one)
        shown = [m.value for m in at.metric if m.label == "Spots"][0]
        self.assertEqual(shown, f"{int((raw['band'] == one).sum()):,}")                          # the numbers follow the band
        self.assertEqual(len(at.tabs), 2)

    def test_a_band_with_no_spots_today_falls_back_to_all(self):
        at = page_after_example("spots_page", "map")
        at.session_state["band_choice"] = "2200m"
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["band_choice"], "All")

    def test_the_log_check_page_asks_for_a_log_and_nothing_else(self):
        at = page("log_page").run()
        self.assertEqual(errors(at), [])
        self.assertTrue(any("Upload an ADIF log to begin" in i.value for i in at.info))
        self.assertEqual({b.label for b in at.main.button}, {"Open this example"})      # only the example cards have a button: the comparison starts when a log is loaded
        self.assertEqual(len(at.main.text_input), 0)                    # the callsign and grid appear once the log has been read
        self.assertEqual([n.label for n in at.main.number_input], ["Your power (watts)"])    # the power is asked for before the upload, not after
        self.assertEqual(at.main.number_input[0].value, 100)

    def test_an_example_log_opens_from_its_card_with_its_own_power_and_no_wait(self):
        import log_examples
        at = page("log_page").run()
        cards = log_examples.manifest()
        self.assertEqual(len(at.main.button), len(cards))
        by_key = {b.key: b for b in at.main.button}
        by_key["open_example_sota-efhw"].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["log_example"], "sota-efhw")
        self.assertEqual(at.main.number_input[0].value, 5)                                  # the power the log was made with
        self.assertFalse(at.main.number_input[0].disabled)
        self.assertTrue(any("Example log: A SOTA summit" in m.value for m in at.main.markdown))
        self.assertTrue(any("Read 91 contacts" in c.value for c in at.main.caption))

    def example_asks_no_outside_service(self, key):
        """An example opens from what is saved with it: no station, park, space weather or WSPR lookup is made, so it opens in seconds and cannot be held up by a service."""
        import requests
        asked = []

        def watch(session, method, url, **kwargs):
            asked.append(url)
            raise RuntimeError("blocked in this test")
        with mock.patch.object(requests.sessions.Session, "request", watch):
            at = page("log_page").run()
            {b.key: b for b in at.main.button}[f"open_example_{key}"].click()
            at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["log_example"], key)
        lookups = ("hamdb", "callook", "hamqth", "pota.app", "sota.org", "lmsal", "kp.gfz", "swpc", "api.nasa", "wspr.live", "reversebeacon")
        self.assertEqual([u for u in asked if any(h in u for h in lookups)], [], key)
        self.assertGreater(len(at.session_state["log_places"]["places"]), 5)                       # where the stations were came from the saved data

    def test_the_yagi_and_doublet_example_asks_no_outside_service(self):
        self.example_asks_no_outside_service("yagi-doublet")

    def test_the_sota_example_asks_no_outside_service(self):
        self.example_asks_no_outside_service("sota-efhw")

    def test_the_efhw_example_asks_no_outside_service(self):
        self.example_asks_no_outside_service("efhw-black-friday")

    def test_the_bush_house_example_asks_no_outside_service(self):
        self.example_asks_no_outside_service("bush-house-ocf")

    def test_the_storm_example_asks_no_outside_service(self):
        self.example_asks_no_outside_service("storm-kp9")

    def test_a_loaded_log_can_be_cleared_to_start_over(self):
        import log_examples
        at = page("log_page").run()
        self.assertNotIn("clear_log_button", {b.key for b in at.main.button})                 # nothing loaded, nothing to clear
        first_uploader = [e.proto.id for e in at.get("file_uploader")]
        {b.key: b for b in at.main.button}["open_example_sota-efhw"].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["log_example"], "sota-efhw")
        self.assertEqual(at.main.number_input[0].value, 5)
        clear = {b.key: b for b in at.main.button}["clear_log_button"]
        self.assertEqual(clear.label, "Clear this log and start over")
        clear.click()
        at.run()
        self.assertEqual(errors(at), [])
        for gone in ("log_saved", "log_example", "log_power_plan", "log_spots", "log_result"):
            self.assertNotIn(gone, at.session_state)
        self.assertEqual(at.main.number_input[0].value, 100)                                    # the power an example set is gone too
        self.assertEqual({b.label for b in at.main.button}, {"Open this example"})              # the empty page and its examples are back
        self.assertEqual(len([b for b in at.main.button]), len(log_examples.manifest()))
        self.assertTrue(any("Upload an ADIF log to begin" in i.value for i in at.info))
        self.assertNotEqual([e.proto.id for e in at.get("file_uploader")], first_uploader)      # a new uploader, so the old file is not read again

    def test_a_log_that_could_not_be_read_can_also_be_cleared(self):
        at = page("log_page")
        at.session_state["log_saved"] = ("notes.txt", b"just some words")
        at.run()
        self.assertIn("clear_log_button", {b.key for b in at.main.button})
        {b.key: b for b in at.main.button}["clear_log_button"].click()
        at.run()
        self.assertNotIn("log_saved", at.session_state)
        self.assertEqual(errors(at), [])

    def test_an_example_whose_power_changed_runs_on_its_plan_and_says_so(self):
        at = page("log_page").run()
        {b.key: b for b in at.main.button}["open_example_yagi-doublet"].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertTrue(at.main.number_input[0].disabled)                                   # one number would be wrong for this log
        self.assertEqual(at.main.number_input[0].value, 75)
        self.assertTrue(any("Changes during this log: 75 W until 17:00 UTC, then 5 W." in c.value for c in at.main.caption))
        self.assertTrue(any("Read 281 contacts" in c.value for c in at.main.caption))
        at.session_state["log_file_id"] = None                                              # a log of the visitor's own replaces the example and its plan
        self.assertEqual(at.session_state["log_power_plan"], [("2025-10-23 00:00", 75), ("2025-10-23 17:00", 5)])

    def test_the_uploader_does_not_filter_by_file_type_so_iphones_can_pick_a_log(self):
        at = page("log_page").run()
        uploader = at.get("file_uploader")
        self.assertEqual(len(uploader), 1)
        self.assertEqual(list(uploader[0].proto.type), [])              # iOS greys out every file when it is told to accept only .adi/.adif

    def test_a_file_that_is_not_a_log_is_turned_down_in_plain_words(self):
        at = page("log_page")
        at.session_state["log_saved"] = ("notes.txt", b"just some words")
        at.run()
        self.assertEqual(errors(at), [])
        text = " ".join(e.value for e in at.error)
        self.assertIn("No contacts", text)
        self.assertIn(".adi or .adif", text)

    @needs_network
    def test_a_shared_link_loads_the_spots(self):
        at = page("spots_page", call="K5OHY", src="wspr", date="2026-10-04", band="20m", go="1").run()
        self.assertEqual(errors(at), [])
        self.assertGreater(len(at.session_state["raw"]), 100)


class LiveToday(unittest.TestCase):
    """Today's RBN spots from the live collector: offered only when one is set up and working, and said plainly when part of the day is missing."""

    def body(self, **extra):
        body = {"call": "K5OHY", "date": "2026-11-22", "columns": ["callsign", "freq", "band", "dx", "mode", "db", "date", "speed", "tx_mode"],
                "rows": [["3B8GL", 14033.0, "20m", "K5OHY", "CQ", 22, "2026-11-22 14:05:07", 24, "CW"],
                         ["3D2AG", 7022.3, "40m", "K5OHY", "CQ", -3, "2026-11-22 14:06:30", 21, "CW"]],
                "collected_from": None, "gaps": [], "covered": True, "newest_spot": "2026-11-22 14:06:30", "now": "2026-11-22 14:07:00"}
        body.update(extra)
        return body

    def reply(self, body, status=200):
        from unittest import mock
        r = mock.Mock(ok=status < 400, status_code=status)
        r.json.return_value = body
        return r

    # ---- the collector inside the app, when it runs on your own computer
    def _inside_with_store(self, tmp, connected=True):
        """A stand-in for the collector inside the app: a real store with one spot of K5OHY's and one session, and a collector that says it is connected."""
        import types
        import live_rbn
        svc = live_rbn._service()
        store = svc.Store(os.path.join(tmp, "spots.db"))
        now = svc.utc_now()
        store.add([(now - 30, "W3LPL", 14030.5, "20m", "K5OHY", "CQ", 24, 22, "CW")])
        store.beat(store.open_session())
        collector = types.SimpleNamespace(connected=connected, started=time.time(), is_alive=lambda: True, call="K5OHY")
        return types.SimpleNamespace(store=store, collector=collector, ensure=lambda call: None)

    def test_inside_the_app_the_collector_is_offered_and_answers_from_its_own_store(self):
        import live_rbn
        with tempfile.TemporaryDirectory() as tmp:
            inside = self._inside_with_store(tmp)
            inside.ensure = lambda call: inside
            with mock.patch.dict(os.environ, {"LIVE_RBN_URL": ""}), mock.patch.object(live_rbn, "running_locally", return_value=True), \
                    mock.patch.object(live_rbn, "_inside", return_value=inside):
                self.assertTrue(live_rbn.available())
                df, note = live_rbn.fetch("k5ohy", live_rbn.today())
                self.assertEqual(list(df.columns), ["spotter", "freq", "band", "dx", "mode", "snr", "time", "speed", "tx_mode"])
                self.assertEqual((df["spotter"].tolist(), df["snr"].tolist()), (["W3LPL"], [24]))
                self.assertTrue(note is None or "live collector" in note)          # at most a plain note about when it began listening
                self.assertIn("Collecting today's RBN spots for K5OHY", live_rbn.status_line())
                inside.store.db.close()

    def test_the_collector_inside_the_app_is_off_when_switched_off_or_when_another_is_named_or_when_not_on_your_computer(self):
        import live_rbn
        cases = ((True, {"LIVE_RBN_URL": "", "LIVE_RBN_LOCAL": "0"}, False), (True, {"LIVE_RBN_URL": "https://example.test", "LIVE_RBN_LOCAL": ""}, False),
                 (False, {"LIVE_RBN_URL": "", "LIVE_RBN_LOCAL": ""}, False), (True, {"LIVE_RBN_URL": "", "LIVE_RBN_LOCAL": ""}, True))
        for local, env, expected in cases:
            with mock.patch.dict(os.environ, env), mock.patch.object(live_rbn, "running_locally", return_value=local):
                self.assertEqual(live_rbn._local_enabled(), expected, (local, env))
                if not expected:
                    self.assertIsNone(live_rbn.status_line())

    def test_the_login_callsign_is_the_named_one_or_the_one_the_person_confirmed_and_never_a_guess(self):
        """The app never guesses the callsign to log in with: a callsign typed on a page may be someone else's, looked up."""
        import live_rbn
        with mock.patch.object(live_rbn.st, "session_state", {"callsign_in": "W1AW"}):
            with mock.patch.object(live_rbn, "_saved_call", return_value="K5OHY"):
                with mock.patch.dict(os.environ, {"LIVE_RBN_CALL": "n3hxz"}):
                    self.assertEqual(live_rbn._local_call(), "N3HXZ")
                with mock.patch.dict(os.environ, {"LIVE_RBN_CALL": ""}):
                    self.assertEqual(live_rbn._local_call(), "K5OHY")
            with mock.patch.object(live_rbn, "_saved_call", return_value=""), mock.patch.dict(os.environ, {"LIVE_RBN_CALL": ""}):
                self.assertEqual(live_rbn._local_call(), "")          # nothing confirmed: the callsign on the page (W1AW) is not used
            with mock.patch.object(live_rbn, "_saved_call", return_value="not a callsign!"), mock.patch.dict(os.environ, {"LIVE_RBN_CALL": ""}):
                self.assertEqual(live_rbn._local_call(), "")

    def test_confirming_a_callsign_keeps_it_on_this_computer_and_a_bad_one_is_refused(self):
        import live_rbn
        with tempfile.TemporaryDirectory() as tmp:
            file = __import__("pathlib").Path(tmp) / "FarFieldLab" / "live_call.txt"
            with mock.patch.object(live_rbn, "_call_file", return_value=file):
                with mock.patch.object(live_rbn.st, "session_state", {"live_call_in": " k5ohy "}):
                    live_rbn._confirm()
                    self.assertEqual(live_rbn._saved_call(), "K5OHY")
                bad = {"live_call_in": "hello there"}
                file.unlink()
                with mock.patch.object(live_rbn.st, "session_state", bad):
                    live_rbn._confirm()
                    self.assertEqual(live_rbn._saved_call(), "")
                    self.assertIn("does not look like a callsign", bad["live_call_error"])

    def test_a_running_collector_is_left_alone_when_another_callsign_is_looked_up(self):
        """It logs in once. Looking up a different callsign later must not restart it, which would break the day's record."""
        import types
        import live_rbn
        started = []

        class FakeCollector:
            def __init__(self, store, call):
                self.call, self.stop = call, threading.Event()
                started.append(call)

            def start(self):
                pass

            def is_alive(self):
                return True

        fake = types.SimpleNamespace(Store=lambda path: types.SimpleNamespace(prune=lambda: None), Collector=FakeCollector)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(live_rbn, "_service", return_value=fake), \
                mock.patch.object(live_rbn, "_db_path", return_value=__import__("pathlib").Path(tmp) / "x" / "live.db"):
            inside = live_rbn._Inside()
            inside.ensure("K5OHY")
            inside.ensure("W1AW")
            self.assertEqual(started, ["K5OHY"])
            self.assertEqual(inside.call, "K5OHY")

    def test_the_inside_collectors_file_is_kept_out_of_the_project_folder(self):
        import live_rbn
        with mock.patch.dict(os.environ, {"LIVE_RBN_DB": "", "LOCALAPPDATA": r"C:\Users\x\AppData\Local"}):
            path = str(live_rbn._db_path())
        self.assertIn("FarFieldLab", path)
        self.assertNotIn(HERE, path)

    def test_nothing_changes_when_no_collector_is_set_up(self):
        import live_rbn
        with mock.patch.dict(os.environ, {"LIVE_RBN_URL": ""}):
            live_rbn._healthy.clear()
            self.assertFalse(live_rbn.available())
            with self.assertRaises(RuntimeError):
                live_rbn.fetch("K5OHY", date(2026, 11, 22))

    def test_a_collector_is_offered_only_while_it_answers_and_is_connected(self):
        import live_rbn
        with mock.patch.dict(os.environ, {"LIVE_RBN_URL": "https://example.test/"}), mock.patch.object(live_rbn, "_last_answer", {}):
            for body, expected in (({"ok": True, "connected": True}, True), ({"ok": True, "connected": False}, False)):
                live_rbn._healthy.clear()
                with mock.patch.object(live_rbn.requests, "get", return_value=self.reply(body)):
                    self.assertEqual(live_rbn.available(), expected)
            live_rbn._last_answer.clear()
            live_rbn._healthy.clear()
            with mock.patch.object(live_rbn.requests, "get", side_effect=live_rbn.requests.ConnectionError("down")):
                self.assertFalse(live_rbn.available())                       # never answered: not offered
        live_rbn._healthy.clear()

    def test_a_collector_too_busy_to_answer_is_still_offered_for_an_hour(self):
        # On a contest weekend the collector holds millions of spots and can take longer to answer than the page waits. It is not down, so today
        # stays on offer for an hour after it last answered; one that is down that long, or says it lost the feed, is not offered.
        import live_rbn
        with mock.patch.dict(os.environ, {"LIVE_RBN_URL": "https://example.test/"}), mock.patch.object(live_rbn, "_last_answer", {}):
            live_rbn._healthy.clear()
            with mock.patch.object(live_rbn.requests, "get", return_value=self.reply({"ok": True, "connected": True})):
                self.assertTrue(live_rbn.available())
            slow = live_rbn.requests.ReadTimeout("slow")
            for minutes, expected in ((5, True), (59, True), (61, False)):
                live_rbn._healthy.clear()
                later = time.time() + minutes * 60
                with mock.patch.object(live_rbn.requests, "get", side_effect=slow), mock.patch.object(live_rbn.time, "time", return_value=later):
                    self.assertEqual(live_rbn.available(), expected, minutes)
            live_rbn._healthy.clear()
            with mock.patch.object(live_rbn.requests, "get", return_value=self.reply({"ok": True, "connected": False})):
                self.assertFalse(live_rbn.available())                       # it answered and said it lost the feed
        live_rbn._healthy.clear()

    def test_the_answer_becomes_a_table_like_the_daily_files_and_a_full_day_has_no_note(self):
        import live_rbn
        calls = []

        def get(url, **k):
            calls.append((url, k))
            return self.reply(self.body())

        with mock.patch.dict(os.environ, {"LIVE_RBN_URL": "https://example.test/", "LIVE_RBN_KEY": "k"}), mock.patch.object(live_rbn.requests, "get", get):
            df, note = live_rbn.fetch("K5OHY", date(2026, 11, 22))
        self.assertIsNone(note)
        self.assertEqual(list(df.columns), ["spotter", "freq", "band", "dx", "mode", "snr", "time", "speed", "tx_mode"])
        self.assertEqual((df["snr"].tolist(), df["spotter"].tolist()), ([22, -3], ["3B8GL", "3D2AG"]))
        self.assertEqual(str(df["time"].iloc[0]), "2026-11-22 14:05:07")
        self.assertEqual(calls[0][0], "https://example.test/spots")
        self.assertEqual(calls[0][1]["params"], {"call": "K5OHY", "date": "2026-11-22"})
        self.assertEqual(calls[0][1]["headers"]["X-Api-Key"], "k")

    def test_missing_spots_are_said_plainly(self):
        import live_rbn
        day = date(2026, 11, 22)
        late = live_rbn.coverage_note(self.body(collected_from="2026-11-22 09:41:00"), day)
        self.assertIn("only began listening at 09:41 UTC", late)
        self.assertIn("daily file the next day", late)
        gap = live_rbn.coverage_note(self.body(gaps=[["2026-11-22 03:10:00", "2026-11-22 03:55:00"]]), day)
        self.assertIn("lost its connection to RBN between 03:10–03:55 UTC", gap)
        many = live_rbn.coverage_note(self.body(gaps=[[f"2026-11-22 0{h}:00:00", f"2026-11-22 0{h}:30:00"] for h in range(6)]), day)
        self.assertIn("and 2 more", many)
        self.assertIn("no record of 22 Nov", live_rbn.coverage_note(self.body(covered=False), day))

    def test_a_collector_that_will_not_answer_gives_a_message_and_not_a_crash(self):
        import live_rbn
        with mock.patch.dict(os.environ, {"LIVE_RBN_URL": "https://example.test"}):
            with mock.patch.object(live_rbn.requests, "get", side_effect=live_rbn.requests.ConnectionError("down")):
                with self.assertRaises(RuntimeError) as why:
                    live_rbn.fetch("K5OHY", date(2026, 11, 22))
            self.assertIn("paste your spots", str(why.exception))
            with mock.patch.object(live_rbn.requests, "get", return_value=self.reply({"error": "too many requests; wait a minute"}, 429)):
                with self.assertRaises(RuntimeError) as why:
                    live_rbn.fetch("K5OHY", date(2026, 11, 22))
            self.assertIn("429", str(why.exception))

    def test_the_page_offers_today_and_loads_it_from_the_collector(self):
        import live_rbn
        from datetime import datetime, timezone
        import pandas as pd
        today = datetime.now(timezone.utc).date()
        spots = pd.DataFrame({"spotter": ["3B8GL", "3D2AG"], "freq": [14033.0, 7022.3], "band": ["20m", "40m"], "dx": ["K5OHY", "K5OHY"], "snr": [22, 18],
                              "time": pd.to_datetime([f"{today} 14:05:07", f"{today} 14:06:30"])})
        note = "Spots for today come from RBN's live feed: the live collector only began listening at 09:41 UTC, so spots before that are missing."
        with mock.patch.object(live_rbn, "available", return_value=True), mock.patch.object(live_rbn, "fetch", return_value=(spots, note)) as fetch:
            at = page("spots_page", call="K5OHY", grid="DM81wx", src="rbn", go="1").run()
            self.assertEqual(errors(at), [])
            self.assertEqual(at.session_state["day_in"], today)                      # today is offered, and is where the date opens
            fetch.assert_called_once()
            self.assertEqual(len(at.session_state["raw"]), 2)
            self.assertTrue(any(note in w.value for w in at.warning))                # what is missing is shown above the map
        with mock.patch.object(live_rbn, "available", return_value=False):
            at = page("spots_page", call="K5OHY", grid="DM81wx", src="rbn").run()
            self.assertLess(at.session_state["day_in"], today)                       # with no collector, the last day offered is yesterday, as before

    # ---- the Log page: a log of today reads today's spots from the collector, as My spots does
    def _log_spots(self, days, available=True, fetch=None, state=None):
        """log_view._rbn_spots for a log of `days`, with today 3 Dec 2026, a collector that has one spot of K5OHY's today (as strings and whole
        numbers, as it sends them) and RBN's file for 2 Dec holding one more."""
        import pandas as pd
        from views import log_view
        live = pd.DataFrame({"spotter": ["W3LPL-2"], "freq": [7057.5], "band": ["40m"], "dx": ["K5OHY"], "mode": ["CQ"], "snr": [18],
                             "time": pd.to_datetime(["2026-12-03 13:30:00"]), "speed": [22], "tx_mode": ["CW"]})
        yesterday = pd.DataFrame({"spotter": ["KM3T"], "freq": [7030.0], "band": ["40m"], "dx": ["K5OHY"], "mode": ["CQ"], "snr": [9.0],
                                  "time": pd.to_datetime(["2026-12-02 23:50:00"]), "speed": [20.0], "tx_mode": ["CW"]})
        fetch = fetch or mock.Mock(return_value=(live, None))
        state = {} if state is None else state
        with mock.patch.object(log_view.st, "session_state", state), mock.patch.object(log_view.live_rbn, "today", return_value=date(2026, 12, 3)), \
                mock.patch.object(log_view.live_rbn, "available", return_value=available), mock.patch.object(log_view.live_rbn, "fetch", fetch), \
                mock.patch.object(log_view, "download_rbn_day", return_value=yesterday) as download,                 mock.patch.object(log_view.st, "empty", return_value=mock.MagicMock()):               # the place of the progress box, which needs a running page
            return log_view._rbn_spots("log", "K5OHY", days), fetch, download

    def test_a_log_of_today_reads_todays_spots_from_the_collector_and_earlier_days_from_rbns_file(self):
        (spots, missing, failed, live), fetch, download = self._log_spots(["20261202", "20261203"])
        fetch.assert_called_once_with("K5OHY", date(2026, 12, 3))
        download.assert_called_once_with("20261202", "K5OHY")                        # a finished day still comes from RBN's file
        self.assertEqual((missing, failed, live), ([], [], [("20261203", None)]))
        self.assertEqual(sorted(spots["spotter"]), ["KM3T", "W3LPL-2"])
        self.assertEqual({str(spots[c].dtype) for c in ("snr", "freq", "speed")}, {"float64"})      # the same types as a day from RBN's file

    def test_with_no_collector_today_waits_for_rbns_file_and_a_collector_that_does_not_answer_is_tried_again(self):
        (spots, missing, failed, live), fetch, _ = self._log_spots(["20261203"], available=False)
        fetch.assert_not_called()
        self.assertEqual((len(spots), missing, failed, live), (0, ["20261203"], [], []))
        state = {}
        (spots, missing, failed, live), _, _ = self._log_spots(["20261203"], fetch=mock.Mock(side_effect=RuntimeError("no answer")), state=state)
        self.assertEqual((missing, [d for d, _ in failed], live), ([], ["20261203"], []))
        self.assertNotIn("log_spots", state)                                          # nothing kept, so the next redraw asks again

    def test_todays_spots_are_asked_for_again_after_a_few_minutes_and_the_listening_counts_wait_for_the_day_to_end(self):
        from views import log_view
        state = {}
        _, fetch, _ = self._log_spots(["20261203"], state=state)
        _, fetch_again, _ = self._log_spots(["20261203"], state=state)
        fetch_again.assert_not_called()                                               # kept for a redraw a moment later
        state["log_spots"]["at"] -= log_view.LIVE_KEEP_SECONDS + 1
        _, fetch_later, _ = self._log_spots(["20261203"], state=state)
        fetch_later.assert_called_once()                                              # and asked again later, so new spots come in
        with mock.patch.object(log_view.live_rbn, "today", return_value=date(2026, 12, 3)):
            self.assertEqual(log_view._finished_days(("20261202", "20261203")), ("20261202",))


class ComparePage(unittest.TestCase):
    # Opening the page or an example is the slow part of these tests, so the checks that only read a page share one opening. Each
    # check sits in its own subTest, so a failure names it and the checks after it still run.

    def test_the_empty_page(self):
        from views import inputs
        at = page("compare_page").run()
        words = lambda: " ".join(c.value for c in at.main.caption) + " " + " ".join(m.value for m in at.main.markdown)  # noqa: E731
        starts = [f"start_{key}" for key in ("now", "done", "example")]
        with self.subTest("opens with one question and nothing else to read"):
            self.assertEqual(errors(at), [])
            self.assertEqual([b.key for b in at.main.button], starts)
            self.assertIn("What are you doing?", words())
            self.assertNotIn("With WSPR", words())
            self.assertEqual([b.label for b in at.sidebar.button], ["Load spots", "Start over"])
            self.assertEqual([s.key for s in at.sidebar.selectbox if s.key == "example_pick"], [])
        with self.subTest("Show me an example lists every test with its result"):
            pick_start(at, "example")
            self.assertEqual(errors(at), [])
            self.assertEqual([b.key for b in at.main.button], starts + [f"hero_{e.key}" for e in inputs.COMPARE_EXAMPLES])
            for e in inputs.COMPARE_EXAMPLES:
                for part in (e.title, e.by, e.how, e.result):
                    self.assertIn(part, words())
        with self.subTest("Finished a test shows the steps, not the examples"):
            pick_start(at, "done")
            self.assertEqual([b.key for b in at.main.button], starts)
            self.assertNotIn("With WSPR", words())
        with self.subTest("Testing now shows how to run one"):
            pick_start(at, "now")
            self.assertEqual([b.key for b in at.main.button], starts)
            self.assertIn("With WSPR", words())
            self.assertIn("With RBN", words())
        with self.subTest("points to WSPRadar for same-cycle tests"):
            text = " ".join(c.value for c in at.main.caption)
            self.assertIn("https://www.wspradar.org/", text)
            self.assertIn("DL1MKS", text)
            self.assertIn("https://www.wspradar.org/", (__import__("pathlib").Path(__file__).resolve().parent.parent / "docs" / "compare-antennas.md").read_text(encoding="utf-8"))
        with self.subTest("starts on WSPR, with no time window"):
            self.assertEqual(at.session_state["src_in"], "WSPR")
            self.assertEqual([s.label for s in at.sidebar.slider if s.label == "UTC time window"], [])

    def test_the_my_spots_example(self):
        import maps
        spots = page_after_example("spots_page", "map").run()
        self.assertEqual(errors(spots), [])
        with self.subTest("shows a typical speed and how you were heard at each speed"):
            tile = [m for m in spots.metric if m.label == "Typical speed"]
            self.assertEqual([m.value for m in tile], ["23 wpm"])
            self.assertIn("Heard by speed", [h.value for h in spots.subheader])
        with self.subTest("the map says how to zoom with the wheel"):
            self.assertTrue(any(c.value == maps.ZOOM_HINT for c in spots.main.caption))
        with self.subTest("a skimmer with a slash is placed and the page says so"):
            # K5OHY's 23 Oct 2025 spots include KW7MM/7, which RBN's list does not have; KW7MM, the callsign it is built on, is there.
            text = " ".join(c.value for c in spots.main.caption)
            self.assertNotIn("No location for KW7MM/7", text)
            self.assertIn("KW7MM/7 shown at KW7MM's location", text)

    def _check_example(self, key):
        """An example opens from the list, from its saved copy, with a short note and the result the list promises."""
        import re
        from views import inputs
        promised = next(e.result for e in inputs.COMPARE_EXAMPLES if e.key == key)
        at = page("compare_page").run()
        open_example(at, key)
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["_example"], key)
        self.assertTrue(at.session_state["setup_ok"])
        self.assertTrue(any("Opened from a saved copy" in c.value for c in at.main.caption))
        notes = [i.value for i in at.info if i.value.startswith("This is an example")]
        self.assertTrue(notes)
        self.assertLess(len(notes[0]), 420)
        card = re.sub(r"<[^>]+>", " ", next(m.value for m in at.markdown if "QUICK LOOK" in m.value))
        by_side = re.findall(r"(\w+) \+([\d.]+) dB (broadside|off the ends)", promised)
        if by_side:  # a result by direction: each part is a sure row of the Quick look
            text = lambda m: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.value)).lower()  # noqa: E731
            rows = next(text(m) for m in at.markdown if "Broadside" in m.value)
            for name, db, where in by_side:
                self.assertRegex(rows, rf"{where} · \d+ {name.lower()} \+{re.escape(db)} db ✓")
        else:
            name, db = promised.rsplit(" +", 1)
            self.assertIn(f"+{db} (95%", card)
            self.assertIn(name.split()[0].lower(), card.split("+")[0].lower())   # the antenna the list names is the one the page names
            self.assertNotIn("Too close", card)

    def test_the_doublets_direction_does_not_stay_for_the_next_example(self):
        at = page("compare_page").run()
        open_example(at, "doublet15")
        self.assertEqual((at.session_state["cmp_aim_side"], at.session_state["cmp_aim_deg"]), ("B", 315))
        [b for b in at.main.button if b.label == "Close example and see the others"][0].click()
        at.run()
        self.assertEqual(errors(at), [])
        open_example(at, "rez")
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["cmp_aim_side"], "Neither")

    def test_the_loop_and_dipole_examples_split_the_result_by_the_dipoles_wire(self):
        """K5OHY's dipole ran NW to SE in both tests, so it should be best to the NE; the note says which way the loop leans."""
        from views import test_link
        for key in ("quick", "rbn"):
            with self.subTest(key):
                at = page("compare_page").run()
                open_example(at, key)
                self.assertEqual(errors(at), [])
                ss = at.session_state
                self.assertEqual((ss["cmp_aim_side"], ss["cmp_aim_kind"], ss["cmp_aim_deg"]), ("B", test_link.AIM_KINDS["wire"], 315))
                self.assertTrue(any("Broadside" in m.value and "Off the ends" in m.value for m in at.markdown))
                self.assertTrue(any("wire ran NW to SE" in i.value and "favors the west or south" in i.value for i in at.info))

    def test_the_dx_commander_examples_use_two_callsigns_and_the_saved_data(self):
        for key, call, other, band, first in (("dxc20", "M0MCX", "M0XXT", "20m", "Delta loop"),
                                              ("dxc40", "M0XXT", "M0MCX", "40m", "Vertical")):
            at = page("compare_page").run()
            open_example(at, key)
            self.assertEqual(errors(at), [], key)
            ss = at.session_state
            self.assertEqual((ss["callsign_in"], ss["callsign_b_in"], ss["band_choice"], ss["cmp_name_a"]), (call, other, band, first))
            self.assertEqual((ss["tx_call"], ss["tx_call_b"]), (call, other))
            self.assertTrue(any("Delta loop" in m.value or "Vertical" in m.value for m in at.markdown))
            self.assertTrue(any("Opened from a saved copy" in c.value for c in at.main.caption), key)

    def test_the_two_verticals_example_gives_the_result_of_the_real_test(self):
        """K5OHY's quarter-wave against a 2 element vertical on 1 Nov 2026: 16 slots from 18:38, four in the middle left out, so 12
        transmissions, judged on receivers with at least 3 reports on each antenna. Same figures as the link he shared."""
        from views import test_link
        at = page("compare_page").run()
        open_example(at, "vert2")
        self.assertEqual(errors(at), [])
        ss = at.session_state
        self.assertEqual((ss["cmp_name_a"], ss["cmp_name_b"], ss["band_choice"], ss["test_start"], ss["test_cycles"]),
                         ("Quarter-wave vertical", "2 el vertical", "20m", "18:38", 16))
        self.assertEqual(ss["rx_min_reports_pair"], 3)
        self.assertEqual((ss["cmp_aim_side"], ss["cmp_aim_kind"], ss["cmp_aim_deg"]), ("B", test_link.AIM_KINDS["beam"], 45))  # it was pointed NE
        metrics = {m.label: (m.value, m.delta) for m in at.main.metric}
        self.assertEqual(metrics["Signal advantage"][0], "+2.7 dB")
        self.assertEqual(metrics["Signal advantage"][1], "87 receivers")
        text = " ".join(m.value for m in at.main.markdown)
        self.assertIn("of 6 rounds", text)  # 16 slots less the four left out is 12 transmissions, six rounds of A then B
        self.assertIn("2 el vertical has the stronger signal", text)
        self.assertTrue(any("1 November 2026" in i.value and "quarter-wave vertical (A)" in i.value for i in at.info))
        self.assertTrue(any("Opened from a saved copy" in c.value for c in at.main.caption))

    def test_closing_an_example_goes_back_to_the_cards_on_wspr_with_no_second_callsign(self):
        at = page("compare_page").run()
        open_example(at, "dxc20")
        self.assertEqual(at.session_state["callsign_b_in"], "M0XXT")
        [b for b in at.main.button if b.label == "Close example and see the others"][0].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["src_in"], "WSPR")
        self.assertEqual(at.session_state["callsign_b_in"], "")
        self.assertTrue([b for b in at.main.button if b.key == "hero_quick"])  # straight back to the list
        open_example(at, "quick")
        self.assertEqual(errors(at), [])
        self.assertIsNone(at.session_state["tx_call_b"])

    def test_the_quick_example(self):
        import maps
        at = page("compare_page").run()
        open_example(at, "quick")
        self.assertEqual(errors(at), [])
        with self.subTest("shows a verdict and a link"):
            text = " ".join(m.value for m in at.markdown) + " " + " ".join(i.value for i in at.info)
            self.assertIn("This is an example", text)
            self.assertIn("better", text)
            self.assertTrue(any("call=K5OHY" in c.value for c in at.sidebar.code))
        with self.subTest("the two maps say how to zoom with the wheel"):
            self.assertGreaterEqual(sum(c.value == maps.ZOOM_HINT for c in at.main.caption), 2)
        with self.subTest("the count card says which number it is"):
            text = " ".join(m.value for m in at.markdown)
            self.assertIn("Receivers compared", text)  # 184 were compared, of 189 that heard both
            self.assertIn("of 189 that heard both", text)
        with self.subTest("the gain tiles say how they differ from the verdict"):
            self.assertIn("pair by pair", " ".join(c.value for c in at.caption))
        with self.subTest("a short test opens on SNR and says nothing about the band closing"):
            self.assertIn("Opens on SNR (dB)", " ".join(c.value for c in at.caption))
            self.assertNotIn("In a long test the lines may never flatten completely", " ".join(m.value for m in at.main.markdown))
        with self.subTest("the receiver minimum opens at two and says how many receivers that leaves"):
            # last, because it moves the slider
            self.assertEqual(at.session_state["rx_min_reports_pair"], 2)
            notes = [c.value for c in at.main.caption if c.value.startswith("Showing ")]
            self.assertEqual(len(notes), 1)
            self.assertIn("with 2 or more reports on each", notes[0])
            [s for s in at.main.slider if s.key == "rx_min_reports_pair"][0].set_value(1)
            at.run()
            self.assertEqual(errors(at), [])
            self.assertTrue(any(c.value.startswith("Showing all") for c in at.main.caption))

    @needs_network
    def test_two_callsigns_compare_as_a_and_b_and_travel_in_the_link(self):
        at = page("compare_page", call="M0MCX", cb="M0XXT", src="wspr", date="2026-01-14", band="20m", go="1", n="6",
                  ts="13:38").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["tx_call_b"], "M0XXT")
        text = " ".join(m.value for m in at.markdown)
        self.assertIn("Signal advantage", text)
        link = [c.value for c in at.sidebar.code if "call=M0MCX" in c.value][0]
        self.assertIn("cb=M0XXT", link)

    @needs_network
    def test_two_callsigns_when_one_sent_nothing_that_day(self):
        """N0CVL/0 sent nothing on 30 Nov 2026, N0CVL/1 did: the page loads the one that did and says so, instead of crashing."""
        at = page("compare_page", call="N0CVL/0", cb="N0CVL/1", src="wspr", date="2026-11-30", band="20m", go="1").run()
        self.assertEqual(errors(at), [])
        self.assertTrue(any("N0CVL/0 has no WSPR spots" in w.value for w in at.warning))

    @needs_network
    def test_two_callsigns_count_covers_both_calls(self):
        """N0CVL/0 sent 3 transmissions, then N0CVL/1 sent 3 (8 Dec 2026, 40m): a count of 2 would hold only /1, so it is raised to 6."""
        at = page("compare_page", call="N0CVL/0", cb="N0CVL/1", src="wspr", date="2026-12-08", band="40m", go="1", n="2").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["test_cycles"], 6)
        self.assertTrue(any("holds both N0CVL/0 and N0CVL/1" in c.value for c in at.main.caption))

    @needs_network
    def test_a_test_with_no_pairs_still_runs_and_says_why(self):
        """N0CVL: 3 on the full dipole, then 3 on the V-dipole 14 minutes later. No pairs, so it compares all reports and warns."""
        at = page("compare_page", call="N0CVL/0", cb="N0CVL/1", src="wspr", date="2026-12-08", band="40m", go="1", n="6").run()
        self.assertEqual(errors(at), [])
        self.assertTrue(any("No pairs" in w.value and "14 min apart" in w.value for w in at.warning))
        shown = {m.label: m.value for m in at.main.metric}
        self.assertGreater(int(shown["Receivers"]), 50)
        self.assertLess(float(shown["Average gain"].replace(" dB", "")), -3)   # the full dipole (A) was ahead
        line = setup_lines(at)
        self.assertEqual(len(line), 1)
        self.assertIn("A is A (N0CVL/0) and B is B (N0CVL/1), each under its own callsign", line[0])
        self.assertIn("order A A A B B B", line[0])
        self.assertNotIn("switched after every transmission", line[0])
        self.assertEqual(len([e for e in at.main.expander if e.label == "Each receiver's 95% range"]), 1)

    @needs_network
    def test_hand_corrected_antenna_cells_travel_in_the_link(self):
        at = page("compare_page", call="K5OHY", src="wspr", date="2026-10-04", band="20m", go="1", n="12", ord="abba",
                  ed="3B,5X").run()
        self.assertEqual(errors(at), [])
        link = [c.value for c in at.sidebar.code if "call=K5OHY" in c.value][0]
        self.assertIn("ed=3B%2C5X", link)

    @needs_network
    def test_a_pasted_block_schedule_travels_in_the_link(self):
        schedule = "12:00-12:30 A;12:30-13:00 B;13:00-13:30 A;13:30-14:00 B"
        at = page("compare_page", call="N3HXZ", src="wspr", date="2026-08-26", band="20m", go="1", sw="blocks", bl="30",
                  bp=schedule).run()
        self.assertEqual(errors(at), [])
        link = [c.value for c in at.sidebar.code if "call=N3HXZ" in c.value][0]
        self.assertIn("bp=12%3A00-12%3A30+A%3B12%3A30-13%3A00+B", link)

    @needs_network
    def test_a_short_test_with_very_different_farthest_reach_does_not_say_similar(self):
        """Callum's 20m delta loop against a vertical: 10,582 mi against 3,827 mi, but only 3 pairs, so it is not called."""
        at = page("compare_page", call="M0MCX", cb="M0XXT", grid="IO92di", src="wspr", units="mi", date="2026-01-14",
                  band="20m", go="1", na="Delta loop", nb="Vertical", n="6", ts="13:38", mr="1").run()
        self.assertEqual(errors(at), [])
        text = " ".join(m.value for m in at.markdown)
        self.assertIn("too short to tell", text)
        self.assertNotIn("Similar farthest reach", text)
        self.assertIn("3 receivers beyond 5,000 mi heard Delta loop, 0 heard Vertical", text)

    def test_a_cut_off_listening_list_is_reported_and_not_used(self):
        import example_data
        from unittest import mock
        from views import compare_view
        rows, _ = example_data.listening("20m", "2026-10-04 18:00:00", "2026-10-04 18:30:00")
        cut_off = (rows, True)  # the saved listening list, reported as having hit its row limit
        with mock.patch.object(compare_view, "load_listening", return_value=cut_off):
            at = page("compare_page").run()
            open_example(at, "quick")
        self.assertEqual(errors(at), [])
        self.assertTrue(any("cut off at its row limit" in w.value for w in at.warning))

    @needs_network
    def test_truly_similar_farthest_reach_still_says_similar(self):
        at = page("compare_page", call="M0XXT", cb="M0MCX", grid="IO92di", src="wspr", units="mi", date="2026-01-14",
                  band="40m", go="1", na="Vertical", nb="Delta loop", n="6", ts="21:34", mr="1").run()
        self.assertEqual(errors(at), [])
        text = " ".join(m.value for m in at.markdown)
        self.assertIn("Similar farthest reach", text)

    @needs_network
    def test_your_own_spots_wait_for_you_to_confirm_the_setup(self):
        at = page("compare_page", call="K5OHY", src="wspr", date="2026-10-04", band="20m", go="1").run()
        self.assertEqual(errors(at), [])
        self.assertFalse(at.session_state["setup_ok"])
        text = " ".join(m.value for m in at.markdown)
        self.assertNotIn("Signal advantage", text)  # no result until it is confirmed
        confirm = [b for b in at.main.button if b.label.startswith("This matches what I did")]
        self.assertEqual(len(confirm), 1)
        confirm[0].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertTrue(at.session_state["setup_ok"])
        self.assertIn("Signal advantage", " ".join(m.value for m in at.markdown))
        self.assertEqual([b for b in at.main.button if b.label.startswith("This matches what I did")], [])

    @needs_network
    def test_examples_and_shared_tests_need_no_confirming(self):
        at = page("compare_page").run()
        open_example(at, "quick")
        self.assertTrue(at.session_state["setup_ok"])
        shared = page("compare_page", call="K5OHY", src="wspr", date="2026-10-04", band="20m", go="1", n="12", ord="abba").run()
        self.assertTrue(shared.session_state["setup_ok"])

    def test_your_own_spots_from_my_spots_are_not_a_confirmed_test_when_you_open_compare(self):
        at = page_after_example("compare_page", "map", as_own_spots=True).run()
        self.assertEqual(errors(at), [])
        self.assertFalse(at.session_state["setup_ok"])
        self.assertNotIn("Signal advantage", " ".join(m.value for m in at.markdown))  # no winner before you check the setup
        self.assertEqual(len([b for b in at.main.button if b.label.startswith("This matches what I did")]), 1)

    def test_the_directional_antenna_is_set_before_the_result(self):
        at = page_after_example("compare_page", "map", as_own_spots=True).run()
        self.assertFalse(at.session_state["setup_ok"])
        side = [r for r in at.radio if r.label == "Which one is directional?"]
        self.assertEqual(len(side), 1)  # there before "This matches what I did"
        side[0].set_value("B").run()
        self.assertEqual(errors(at), [])
        at.pills(key="cmp_aim_pick").set_value("SE–NW").run()  # tapping a button sets the degrees
        self.assertEqual(errors(at), [])
        self.assertEqual([n.value for n in at.number_input if n.label.startswith("Fine-tune")], [135])

    def test_a_result_across_two_bands_is_called_a_band_comparison(self):
        at = page_after_example("compare_page", "map", as_own_spots=True).run()
        [b for b in at.main.button if b.label.startswith("This matches what I did")][0].click()
        at.run()
        self.assertEqual(errors(at), [])
        warnings = " ".join(w.value for w in at.warning)
        self.assertIn("compares two bands, not two antennas", warnings)

    def test_the_compare_examples_still_need_no_confirming(self):
        for key in ("quick", "dxc20"):
            at = page_after_example("compare_page", key).run()
            self.assertEqual(errors(at), [], key)
            self.assertTrue(at.session_state["setup_ok"], key)

    def test_the_long_example(self):
        """Dale N3HXZ's long-block test, as it opens: everything here only reads the page."""
        import re
        at = page("compare_page").run()
        open_example(at, "long")
        self.assertEqual(errors(at), [])
        caps = lambda: [c.value for c in at.main.caption]  # noqa: E731
        with self.subTest("uses Dale's schedule and 40 reports"):
            self.assertEqual(at.session_state["callsign_in"], "N3HXZ")
            self.assertEqual(at.session_state["test_mode"], "In long blocks")
            self.assertEqual(at.session_state["rx_min_reports_blk"], 40)
            self.assertIn("Dale, N3HXZ", " ".join(i.value for i in at.info))
            self.assertTrue(any("with 40 or more reports on each" in c.value for c in at.caption))
            self.assertTrue(any("getting out better" in m.value for m in at.markdown))
        with self.subTest("says the band can open or close"):
            text = " ".join(m.value for m in at.main.markdown)
            self.assertIn("In a long test the lines may never flatten completely", text)
            self.assertIn("it can fade and close", text)  # a closing band drifts the average the other way
            self.assertIn("One receiver over time", text)
            banner = " ".join(i.value for i in at.main.info)
            self.assertIn("set to 40 for this example", banner)
            self.assertIn("open at 20", banner)
        with self.subTest("opens on Linear power and says why"):
            self.assertIn("Opens on Linear power", " ".join(c.value for c in at.caption))
        with self.subTest("the dashboard is shut, with its headline in the title"):
            box = [e for e in at.main.expander if e.label.startswith("Monitoring dashboard")]
            self.assertEqual(len(box), 1)
            self.assertRegex(box[0].label, r"^Monitoring dashboard: average gain [+-][0-9.]+ dB over [0-9]+ receivers$")
            self.assertFalse(box[0].proto.expanded)
        with self.subTest("a test judged by blocks has no pair-by-pair tile"):
            self.assertNotIn("Signal advantage", {m.label for m in at.main.metric})
        with self.subTest("an example opens without scrolling"):
            self.assertEqual([e for e in at.get("html") if "scrollTo" in str(e.proto.body)], [])
        with self.subTest("the trend table reaches the setting a long test opens at"):
            # Dale's long example opens its slider at 40 reports; the table and chart must reach it, not stop at 12.
            self.assertEqual([s for s in at.main.slider if s.key == "rx_min_reports_blk"][0].value, 40)
            tables = [d.value for d in at.main.dataframe if "Reports needed on each antenna" in d.value.columns]
            self.assertEqual(len(tables), 1)
            settings = list(tables[0]["Reports needed on each antenna"])
            self.assertTrue(any(v.startswith("40") and "now" in v for v in settings), settings)  # marked where the slider is
            self.assertGreater(len(settings), 4)
            self.assertLess(len(settings), 20)  # steps of 5, not every number
            self.assertIn("between 20 and 40 reports", " ".join(m.value for m in at.main.markdown))  # what to expect of a long test
        with self.subTest("the summary and the average gain agree"):
            # both are each receiver's average power, over the same receivers (the summary used the middle report)
            tile = [m.value for m in at.main.markdown if "Signal advantage" in m.value and "font-size:1.6rem" in m.value][0]
            summary = float(re.findall(r"(\d+\.\d) dB", tile)[0])
            average = float({m.label: m.value for m in at.main.metric}["Average gain"].replace(" dB", ""))
            self.assertAlmostEqual(summary, average, delta=0.11)
            glance = " ".join(m.value for m in at.main.markdown if m.value.startswith("| Number |"))
            self.assertNotIn("Power average", glance)  # for a long test the summary already is the power average
            self.assertIn("average power on A minus on B", glance)
        with self.subTest("the leave-out box is with the receiver results, shut and not in use"):
            box = [e for e in at.main.expander if e.label.startswith("Leave out some reports or receivers")]
            self.assertEqual(len(box), 1)
            self.assertEqual(box[0].label, "Leave out some reports or receivers")
            self.assertFalse(box[0].proto.expanded)
            self.assertTrue(any(c.startswith("This changes the dashboard") for c in caps()))
        with self.subTest("Data used steps the spots and the receivers down in one place"):
            self.assertEqual(len([e for e in at.main.expander if e.label.startswith("Data used")]), 1)
            spots = [d.value for d in at.main.dataframe if list(d.value.columns) == ["Step", "Spots", "Dropped", "Why"]]
            recv = [d.value for d in at.main.dataframe if list(d.value.columns)[:1] == ["Step"] and "Used for" in d.value.columns]
            self.assertEqual((len(spots), len(recv)), (1, 1))
            self.assertEqual(list(spots[0]["Step"]), ["Loaded", "After your sidebar filters", "In the test", "Used in the comparison"])
            steps = list(recv[0]["Step"])
            self.assertEqual(steps[0], "Heard both in the test")
            self.assertIn("Used for the strength result", steps)
        with self.subTest("says why the minimum is where it is, and how to tell when it has settled"):
            notes = [c for c in caps() if c.startswith("Showing ")]
            self.assertEqual(len(notes), 1)
            self.assertIn("40 or more reports", notes[0])
            self.assertTrue(any(c.startswith("Has it settled?") and "5 to 10 receivers" in c for c in caps()))
        with self.subTest("the setup line says which blocks the results use"):
            line = setup_lines(at)
            self.assertEqual(len(line), 1)
            self.assertIn("18 blocks of about 30 minutes, 9 on A and 9 on B, from 12:00 to 21:00 UTC", line[0])

    def test_the_dashboard_watches_one_direction_and_a_second_on_request(self):
        at = page("compare_page").run()
        open_example(at, "long")
        self.assertEqual(errors(at), [])
        watched = at.session_state["dash_dir_a"]
        self.assertIn(watched, ("N", "NE", "E", "SE", "S", "SW", "W", "NW"))
        self.assertEqual(at.session_state["dash_dir_b"], "Off")
        labels = [m.label for m in at.main.metric]
        self.assertIn(f"{watched} average gain", labels)
        other = "N" if watched != "N" else "S"
        [s for s in at.main.selectbox if s.key == "dash_dir_b"][0].set_value(other)
        at.run()
        self.assertEqual(errors(at), [])
        labels = [m.label for m in at.main.metric]
        self.assertIn(f"{other} average gain", labels)
        self.assertIn(f"{watched} average gain", labels)

    def test_the_dashboard_follows_octants_or_quadrants_and_says_the_degrees(self):
        at = page("compare_page").run()
        open_example(at, "long")
        octants = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
        picker = lambda: [s for s in at.main.selectbox if s.key == "dash_dir_a"][0]  # noqa: E731
        names = lambda: tuple(o.split(" ")[0] for o in picker().options)  # each option also says its degrees  # noqa: E731
        self.assertEqual(names(), octants)
        [r for r in at.main.radio if r.key == "gs_groups"][0].set_value("Quadrants (4)")
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(names(), ("N", "E", "S", "W"))
        self.assertIn(at.session_state["dash_dir_a"], ("N", "E", "S", "W"))
        self.assertIn(f"{at.session_state['dash_dir_a']} average gain", [m.label for m in at.main.metric])
        # the direction table and the watch box say the degrees
        tables = [d.value for d in at.main.dataframe if "Direction" in d.value.columns]
        self.assertTrue(any("W (225°–315°)" in list(t["Direction"]) for t in tables))
        self.assertTrue(any("(" in o for o in [s for s in at.main.selectbox if s.key == "dash_dir_a"][0].options))
        [r for r in at.main.radio if r.key == "gs_groups"][0].set_value("Octants (8)")
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(names(), octants)

    def test_one_receiver_numbers_follow_the_averaging_choice(self):
        at = page("compare_page").run()
        open_example(at, "long")
        method = [r for r in at.main.radio if r.key.startswith("rx_method_")][0]
        method.set_value("SNR (dB)")
        at.run()
        self.assertEqual(errors(at), [])
        text = " ".join(c.value for c in at.caption)
        self.assertIn("Middle of the dB reports", text)
        [r for r in at.main.radio if r.key.startswith("rx_method_")][0].set_value("Linear power")
        at.run()
        self.assertEqual(errors(at), [])
        text = " ".join(c.value for c in at.caption)
        self.assertIn("Linear power, as in the list", text)

    @needs_network
    def test_an_alternating_test_shows_the_verdicts_number_beside_the_dashboard(self):
        """K5OHY's 1 November test: the summary says 2.7 dB and the dashboard's own tiles 2.2 dB. The pair-by-pair tile is the
        summary's number, shown on the same receivers, so a visitor sees why the two differ instead of two unexplained figures."""
        at = page("compare_page", call="K5OHY", src="wspr", units="mi", date="2026-11-01", go="1", na="Vertical", nb="2 el Vertical",
                  n="16", ed="8X,9X,10X,11X", ord="abba", mr="3", uv="1").run()
        self.assertEqual(errors(at), [])
        shown = {m.label: m.value for m in at.main.metric}
        self.assertEqual(shown["Signal advantage"], "+2.7 dB")
        self.assertEqual(shown["Average gain"], "+2.2 dB")
        self.assertEqual(shown["Receivers"], "87")
        self.assertTrue(any(e.label.startswith("Numbers at a glance") for e in at.main.expander))  # the figures side by side
        self.assertIn("Strength:", " ".join(m.value for m in at.main.markdown))  # the summary names the question it answers

    @needs_network
    def test_a_short_test_opens_the_slider_where_it_settles_and_shows_the_verdict_both_ways(self):
        """K5OHY's 1 November test: raising the slider from 3 to 4 moves the average by 0.1 dB, so it opens at 3. The summary
        follows the slider (2.7 dB over 87 receivers) and says in one line what all 131 receivers give (2.1 dB)."""
        at = page("compare_page", call="K5OHY", src="wspr", units="mi", date="2026-11-01", go="1", na="Vertical", nb="2 el Vertical",
                  n="16", ed="8X,9X,10X,11X", ord="abba").run()
        self.assertEqual(errors(at), [])
        slider = [x for x in at.main.slider if x.key == "rx_min_reports_pair"][0]
        self.assertEqual(slider.value, 3)
        text = " ".join(c.value for c in at.main.caption)
        self.assertIn("the result has settled there", text)
        self.assertTrue(any(e.label.startswith("How the result changes as the slider rises") for e in at.main.expander))
        card = " ".join(m.value for m in at.main.markdown)
        self.assertTrue(any(c.value.startswith("The summary and all the tabs use 3 or more reports (87 receivers)") for c in at.main.caption))
        reading = " ".join(m.value for m in at.main.markdown)
        for phrase in ("How to read this.", "Lower settings", "Higher settings", "The setting to trust"):
            self.assertIn(phrase, reading)  # why the numbers change, and what raising the slider gains and costs
        self.assertIn("On all 131 receivers that heard both in the same pair it is", card)
        self.assertIn("Signal advantage, all receivers", card)
        self.assertIn("2.7 dB", card)  # the summary: the receivers the slider keeps
        self.assertIn("2.1 dB", card)  # all receivers

    @needs_network
    def test_showing_the_result_scrolls_the_page_back_up_to_it_once(self):
        """The result is drawn above the setup box, so after "show the result" is clicked the page has to be sent back to the top."""
        scripts = lambda at: [e for e in at.get("html") if "scrollTo" in str(e.proto.body)]  # noqa: E731
        at = page("compare_page", call="K5OHY", src="wspr", units="mi", date="2026-11-01", band="20m", go="1").run()
        self.assertEqual(errors(at), [])
        button = [b for b in at.main.button if b.key == "confirm_setup"]
        self.assertEqual(len(button), 1)  # the setup is not confirmed yet
        self.assertEqual(scripts(at), [])
        button[0].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(len(scripts(at)), 1)
        at.run()  # any later change to the page (a slider, say) must not scroll it again
        self.assertEqual(scripts(at), [])

    def test_the_maps_are_drawn_once_and_not_again_when_the_page_redraws(self):
        """Drawing the maps is the slowest part of the page, and they do not depend on the slider or the switch."""
        from unittest import mock
        from views import compare_view
        real = compare_view.build_map
        calls = []

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        compare_view._map_html.clear()
        with mock.patch.object(compare_view, "build_map", counting):
            at = page("compare_page").run()
            open_example(at, "long")
            self.assertEqual(errors(at), [])
            first = len(calls)
            self.assertEqual(first, 2)  # one map for each antenna
            switch = [t for t in at.main.toggle if t.key == "leave_apply"][0]
            switch.set_value(not switch.value)
            at.run()
            self.assertEqual(errors(at), [])
            slider = [s for s in at.main.slider if s.key == "rx_min_reports_blk"][0]
            slider.set_value(30)
            at.run()
            self.assertEqual(errors(at), [])
        self.assertEqual(len(calls), first)  # nothing drew them again

    @needs_network
    def test_a_name_in_a_link_never_becomes_markup_on_the_page_or_in_the_maps(self):
        evil = "<img src=x onerror=1>"
        at = page("compare_page", call="K5OHY", src="wspr", units="mi", date="2026-11-01", go="1", na=evil, nb="Safe", n="16",
                  ed="8X,9X,10X,11X", ord="abba").run()
        self.assertEqual(errors(at), [])
        self.assertNotIn("<", at.session_state["cmp_name_a"])
        frames = at.get("iframe")
        self.assertGreaterEqual(len(frames), 2)  # the two maps are drawn in frames the browser does not filter
        for frame in frames:
            self.assertNotIn("<img src=x", str(frame.proto.srcdoc))
        for m in at.main.markdown:
            self.assertNotIn("<img src=x", m.value)

    def test_the_switch_sends_the_receiver_settings_to_the_verdict_and_the_table_says_so(self):
        at = page("compare_page").run()
        open_example(at, "long")
        self.assertEqual(errors(at), [])
        switch = [t for t in at.main.toggle if t.key == "leave_apply"]
        self.assertEqual(len(switch), 1)
        self.assertTrue(switch[0].value)  # on by default for WSPR: the summary counts the receivers the slider keeps
        text = lambda: " ".join(m.value for m in at.markdown)  # noqa: E731
        table = lambda: [d.value for d in at.main.dataframe if "Used for" in d.value.columns][0]  # noqa: E731
        used_for = lambda: list(table()[table()["Step"].str.startswith("40+ reports")]["Used for"])  # noqa: E731
        self.assertIn("The Receiver by receiver tab keeps", text())
        self.assertIn("at least 40 reports on each antenna", text())
        self.assertTrue(any(c.value.startswith("On: the summary and the other tabs use only") for c in at.main.caption))
        self.assertEqual(used_for(), ["Summary and all tabs"])
        switch[0].set_value(False)
        at.run()
        self.assertEqual(errors(at), [])
        self.assertNotIn("The Receiver by receiver tab keeps", text())
        self.assertEqual(used_for(), ["Receiver tab only"])
        [t for t in at.main.toggle if t.key == "leave_apply"][0].set_value(True)
        at.run()
        self.assertIn("The Receiver by receiver tab keeps", text())
        self.assertEqual(list(table()["Step"])[-1], "Used for the strength result")

    def test_the_switch_being_off_travels_in_a_link(self):
        from views import test_link
        ss = {}
        test_link.read(ss, {"uv": "0", "n": "12"})
        self.assertFalse(ss["leave_apply"])
        self.assertEqual(test_link.params(ss, "mi")["uv"], "0")
        self.assertNotIn("uv", test_link.params({"leave_apply": True}, "mi"))  # on is the default, so a link need not say it

    def test_the_switch_travels_in_a_link(self):
        at = page("compare_page", call="N3HXZ", src="wspr", date="2026-08-26", band="20m", sw="blocks", bl="30", mr="25",
                  uv="1", units="mi").run()
        self.assertEqual(errors(at), [])
        self.assertTrue(at.session_state["leave_apply"])

    def test_the_leave_out_box_says_when_it_is_in_use(self):
        at = page("compare_page").run()
        open_example(at, "long")
        [n for n in at.main.number_input if n.key == "avg_weak"][0].set_value(25)
        at.run()
        self.assertEqual(errors(at), [])
        self.assertIn("Leave out some reports or receivers (in use)", [e.label for e in at.main.expander])

    def test_the_rbn_example_compares_the_loop_and_the_dipole_by_frequency(self):
        at = page("compare_page").run()
        open_example(at, "rbn")
        self.assertEqual(errors(at), [])
        self.assertFalse([t for t in at.main.toggle if t.key == "leave_apply"][0].value)  # RBN counts every skimmer until it is on
        self.assertEqual(at.session_state["kind"], "RBN")
        self.assertEqual(at.session_state["cmp_name_b"], "20m dipole, 40 ft")
        text = " ".join(m.value for m in at.markdown) + " " + " ".join(i.value for i in at.info)
        self.assertIn("14069.5 kHz", text)
        self.assertIn("20m dipole, 40 ft", text)
        self.assertIn("(A)</span> vs", text)  # the result's title, with A and B coloured
        self.assertIn("on 20 m", text)

    def test_a_long_block_can_be_two_minutes_which_is_one_transmission(self):
        at = page("compare_page").run()
        open_example(at, "long")
        box = [n for n in at.number_input if n.key == "blk_len"][0]
        self.assertEqual(box.min, 2)
        box.set_value(2)
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["blk_len"], 2)

    def test_the_maps_say_where_rbn_heard_you_and_who_you_worked(self):
        import views.log_view as log_view
        self.assertEqual(log_view.MAPS_HEADING, "Maps for CW: where RBN heard you, and who you worked")
        self.assertEqual(log_view.HEARD_TITLE.format(band="20m"), "Where RBN heard you on 20m")
        self.assertEqual(log_view.WORKED_TITLE.format(band="20m"), "Stations you worked on 20m")

    def test_a_test_link_fills_in_the_setup(self):
        at = page("compare_page", call="N3HXZ", src="wspr", date="2026-08-26", band="20m", na="Loop", nb="Dipole", sw="blocks",
                  bl="30", ord="abba", mr="25", fl="1", nr="50", wk="20", units="mi").run()
        self.assertEqual(errors(at), [])
        ss = at.session_state
        self.assertEqual((ss["cmp_name_a"], ss["cmp_name_b"]), ("Loop", "Dipole"))
        self.assertEqual(ss["test_mode"], "In long blocks")
        self.assertEqual(ss["blk_len"], 30)
        self.assertTrue(ss["blk_order"].startswith("A, B, B, A"))
        self.assertEqual(ss["rx_min_reports_blk"], 25)
        self.assertTrue(ss["avg_floor"])
        self.assertEqual((ss["avg_near_mi"], ss["avg_weak"]), (50, 20))

    def test_a_link_always_says_the_order_and_an_older_link_without_one_still_means_a_b_a_b(self):
        """A, B, B, A is the order the page opens on. Links used to leave the order out when it was A, B, A, B (the old default), so a link
        with no order that carries a test's setup must still open as A, B, A, B, and new links must always say which order was used."""
        from views import test_link
        for text, code in (("A, B, B, A \u2026", "abba"), ("A, B, A, B \u2026", "abab")):
            self.assertEqual(test_link.params({"test_mode": "After every transmission", "test_cycles": 12, "test_order": text}, "mi").get("ord"), code)
        old = page("compare_page", call="K5OHY", src="wspr", date="2026-10-04", band="20m", n="12", na="Loop", nb="Dipole").run()
        self.assertEqual(errors(old), [])
        self.assertEqual(old.session_state["test_order"], "A, B, A, B \u2026")
        new = page("compare_page", call="K5OHY", src="wspr", date="2026-10-04", band="20m", n="12", ord="abba").run()
        self.assertEqual(new.session_state["test_order"], "A, B, B, A \u2026")

    def test_a_bad_test_link_is_ignored(self):
        at = page("compare_page", sw="sideways", n="999", bl="1", ord="zzz", mr="0", nr="-5", wk="abc", ts="<script>").run()
        self.assertEqual(errors(at), [])
        self.assertNotIn("test_mode", at.session_state)

    @needs_network
    def test_the_link_box_holds_the_whole_test_and_reopens_it(self):
        at = page("compare_page").run()
        open_example(at, "long")
        link = [c.value for c in at.sidebar.code if "call=N3HXZ" in c.value][0]
        for part in ("sw=blocks", "bl=30", "bn=", "bs=12%3A00", "mr=40", "na=17+ft"):
            self.assertIn(part, link)
        from urllib.parse import parse_qs, urlparse
        q = {k: v[0] for k, v in parse_qs(urlparse(link).query).items()}
        again = page("compare_page", **q).run()
        self.assertEqual(errors(again), [])
        self.assertEqual(again.session_state["rx_min_reports_blk"], 40)
        self.assertTrue(any("getting out better" in m.value for m in again.markdown))

    def test_the_receiver_tab_shows_the_gain_numbers_beside_the_slider(self):
        at = page("compare_page").run()
        open_example(at, "long")
        self.assertEqual(errors(at), [])
        shown = {m.label: m.value for m in at.main.metric}
        for label in ("Typical gain", "Average gain", "Biggest gain", "Smallest gain"):
            self.assertIn(label, shown)
        self.assertEqual(len([s for s in at.main.selectbox if s.key == "dash_dir_a"]), 1)
        self.assertEqual(shown["Receivers"], "28")   # 18 blocks, as Dale asked; 31 with the 20 it used to open on
        slider = [s for s in at.main.slider if s.key == "rx_min_reports_blk"][0]
        slider.set_value(20)
        at.run()
        self.assertEqual(errors(at), [])
        self.assertGreater(int({m.label: m.value for m in at.main.metric}["Receivers"]), 28)

    def test_spots_you_loaded_yourself_carry_over_to_my_spots(self):
        """What you load on one page is there on the other, so you do not have to enter it twice."""
        at = page_after_example("spots_page", "quick", as_own_spots=True).run()
        self.assertEqual(errors(at), [])
        self.assertIsNotNone(at.session_state["raw"])
        self.assertEqual(at.session_state["callsign"], "K5OHY")

    def test_the_my_spots_example_does_not_follow_you_to_compare(self):
        """An example belongs to the page that opened it: Compare shows its own examples, not the map's spots."""
        at = page_after_example("compare_page", "map").run()
        self.assertEqual(errors(at), [])
        self.assertIsNone(at.session_state["raw"])
        self.assertEqual(at.session_state["callsign_in"], "")
        self.assertEqual(at.session_state["src_in"], "WSPR")
        self.assertEqual([b.key for b in at.main.button], ["start_now", "start_done", "start_example"])  # the page as it opens

    def test_a_compare_example_does_not_follow_you_to_my_spots(self):
        at = page_after_example("spots_page", "quick").run()
        self.assertEqual(errors(at), [])
        self.assertIsNone(at.session_state["raw"])
        self.assertEqual(at.session_state["callsign_in"], "")
        self.assertEqual([b.label for b in at.main.button], ["Try an example"])

    def test_choosing_another_source_closes_an_open_example(self):
        for function, key, to_wspr in (("compare_page", "rbn", True), ("compare_page", "quick", False), ("spots_page", "map", True)):
            at = page_after_example(function, key).run()
            self.assertEqual(at.session_state["_example"], key)
            [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("WSPR" if to_wspr else "RBN")
            at.run()
            self.assertEqual(errors(at), [], key)
            self.assertIsNone(at.session_state["raw"], key)
            self.assertEqual(at.session_state["callsign_in"], "", key)
            self.assertEqual(at.session_state["src_in"], "WSPR" if to_wspr else "Download by date", key)

    def test_choosing_another_source_keeps_spots_you_loaded_yourself(self):
        at = page_after_example("compare_page", "quick", as_own_spots=True).run()
        [r for r in at.sidebar.radio if r.key == "net_in"][0].set_value("RBN")
        at.run()
        self.assertIsNotNone(at.session_state["raw"])


def _example_test(key):
    return lambda self: self._check_example(key)


for _key in ("doublet15", "doublet17", "doublet20", "vert2", "quick", "rbn", "long", "rez", "dxc20", "dxc40"):  # one test each, so they run side by side
    setattr(ComparePage, f"test_example_{_key}_opens_and_gives_the_result_in_the_list", _example_test(_key))


class SkippedTransmissions(unittest.TestCase):
    """A transmission you skipped can still show up as a slot a few receivers with wrong clocks reported."""

    @staticmethod
    def spots(counts):
        import pandas as pd
        rows = [(pd.Timestamp("2026-10-29 18:00") + pd.Timedelta(minutes=2 * slot), f"RX{i}")
                for slot, n in enumerate(counts) for i in range(n)]
        return pd.DataFrame(rows, columns=["time", "spotter"])

    def test_a_skipped_slot_heard_by_a_few_receivers_is_not_a_transmission(self):
        from views.compare_view import _without_ghost_cycles
        # 18:16 was skipped (3 receivers logged it anyway) and 18:26 is an echo of the last one (4)
        kept = _without_ghost_cycles(self.spots([131, 108, 83, 93, 95, 129, 133, 115, 3, 121, 121, 109, 125, 4]))
        self.assertEqual(sorted(kept["time"].unique()).__len__(), 12)
        self.assertEqual(sorted(kept["time"].dt.strftime("%H:%M").unique())[8], "18:18")

    def test_a_skipped_slot_heard_by_six_of_about_a_hundred_is_not_a_transmission(self):
        from views.compare_view import _without_ghost_cycles
        # 2026-11-01: 18:46 (4 receivers) and 18:58 (6) were slots the transmitter skipped; the last four cycles were heard by 15 to 22
        kept = _without_ghost_cycles(self.spots([89, 112, 118, 103, 4, 117, 113, 115, 111, 6, 18, 22, 16, 15]))
        self.assertEqual(kept["time"].nunique(), 12)
        self.assertEqual(sorted(kept["time"].dt.strftime("%H:%M").unique())[4:6], ["18:10", "18:12"])  # the two ghosts are gone

    def test_a_weak_slot_that_is_still_a_real_share_of_the_usual_is_kept(self):
        from views.compare_view import _without_ghost_cycles
        kept = _without_ghost_cycles(self.spots([120, 110, 40, 115, 118, 112]))
        self.assertEqual(kept["time"].nunique(), 6)

    def test_a_quiet_band_throws_nothing_out(self):
        from views.compare_view import _without_ghost_cycles
        kept = _without_ghost_cycles(self.spots([6, 5, 3, 7, 6, 4]))
        self.assertEqual(kept["time"].nunique(), 6)

    def test_a_thin_slot_the_visitor_counts_is_kept_as_a_transmission(self):
        """Dale's 3 November test: a real second transmission heard by only 2 receivers, on a day when slots had about 34. Left out,
        it put every antenna label after it one step off, and there was no row to correct."""
        import streamlit as st
        from views.compare_view import _ghost_slots, _without_ghost_cycles
        data = self.spots([5, 2, 9, 41, 40, 22, 27, 34, 40, 22, 10, 34])
        ghosts, limit, _ = _ghost_slots(data)
        self.assertEqual(([int(n) for n in ghosts.values], limit), ([2], 2))
        slot = ghosts.index[0]
        self.assertNotIn(slot, set(_without_ghost_cycles(data)["time"]))  # left out unless counted
        self.assertEqual(st.session_state["ghost_cycles"], 1)
        kept = _without_ghost_cycles(data, counted=[slot])
        self.assertIn(slot, set(kept["time"]))
        self.assertEqual(kept["time"].nunique(), 12)
        self.assertEqual(st.session_state["ghost_cycles"], 0)

    def test_the_slots_counted_travel_in_the_link(self):
        from views import test_link
        ss = {}
        test_link.read(ss, {"n": "12", "gk": "03 Nov 16:52,<script>,03 Nov 17:10"})
        self.assertEqual(ss["ghost_keep"], ["03 Nov 16:52", "03 Nov 17:10"])  # anything that is not a time is ignored
        self.assertEqual(test_link.params(ss, "mi")["gk"], "03 Nov 16:52,03 Nov 17:10")
        self.assertNotIn("gk", test_link.params({"test_cycles": 12}, "mi"))

    @needs_network
    def test_dales_thin_second_transmission_is_listed_and_can_be_counted(self):
        at = page("compare_page", call="N3HXZ", src="wspr", units="mi", date="2026-11-03", band="20m", go="1", n="12", ord="abba").run()
        self.assertEqual(errors(at), [])
        box = [m for m in at.main.multiselect if m.key == "ghost_keep"][0]
        self.assertIn("03 Nov 16:52 UTC: heard by 2 receivers", box.options)
        self.assertEqual(at.session_state["ghost_cycles"], 4)  # 16:52, and three one-receiver slots at 18:12 to 18:16
        box.set_value(["03 Nov 16:52"])
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["ghost_cycles"], 3)


class SavedExamplesMatchTheLiveData(unittest.TestCase):
    @needs_network
    def test_the_saved_rbn_example_still_matches_the_download(self):
        """The saved copy is a snapshot; this notices if RBN's file for that day ever changes."""
        import example_data
        from data_sources import download_rbn_day
        _, saved = example_data.load("rbn")
        live = download_rbn_day("20260927", "K5OHY")
        self.assertEqual(len(live), len(saved))
        self.assertAlmostEqual(float(live["snr"].sum()), float(saved["snr"].sum()), places=3)


class BandConditionsPage(unittest.TestCase):
    @needs_network
    def test_the_dashboard_opens(self):
        at = page("conditions_page", call="K5OHY").run()
        self.assertEqual(errors(at), [])
        self.assertEqual([x.label for x in at.selectbox if x.label == "Mode"], ["Mode"])

    @needs_network
    def test_a_refresh_button_sits_beside_the_spots_line_and_works(self):
        at = page("conditions_page", call="K5OHY").run()
        self.assertEqual(errors(at), [])
        labels = [b.label for b in at.button]
        self.assertIn("Refresh", labels)  # beside the spots line, in reach on a phone
        self.assertIn("Refresh now", labels)  # the sidebar one stays
        [b for b in at.button if b.label == "Refresh"][0].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["cond_call"], "K5OHY")  # nothing about the place was lost

    @needs_network
    def test_an_examples_callsign_does_not_become_yours(self):
        at = page_after_example("conditions_page", "dxc20").run()
        self.assertEqual(at.session_state["cond_call"], "")

    @needs_network
    def test_every_mode_works(self):
        at = page("conditions_page", call="K5OHY").run()
        mode = [x for x in at.selectbox if x.label == "Mode"][0]
        self.assertEqual(mode.options, ["CW", "SSB", "FT8", "WSPR"])
        for name in mode.options:
            [x for x in at.selectbox if x.label == "Mode"][0].set_value(name)
            at.run()
            self.assertEqual(errors(at), [], name)

    @needs_network
    def test_a_link_sets_power_mode_and_look_back(self):
        at = page("conditions_page", call="K5OHY", power="5", mode="SSB", window="60", units="km").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["cond_power"], 5.0)
        self.assertEqual(at.session_state["cond_mode"], "SSB")
        self.assertEqual(at.session_state["cond_window"], 60)
        self.assertEqual(at.session_state["cond_units"], "km")

    def test_the_empty_page_offers_a_use_my_location_button(self):
        at = page("conditions_page").run()
        self.assertEqual(errors(at), [])
        self.assertEqual([b.label for b in at.main.button], ["Use my location"])

    def test_the_use_my_location_button_switches_to_your_location(self):
        at = page("conditions_page").run()
        at.main.button[0].click()
        at.run()
        # the test runner cannot load the page's own location component; that is the only thing allowed to fail here
        self.assertEqual([e for e in errors(at) if "not registered" not in e], [])
        self.assertEqual(at.session_state["cond_where"], "My location")
        self.assertEqual(at.session_state["_locate_ticket"], 1)

    def test_a_link_from_my_location_opens_on_it_and_asks_again(self):
        at = page("conditions_page", loc="1").run()
        self.assertEqual([e for e in errors(at) if "not registered" not in e], [])
        self.assertEqual(at.session_state["cond_where"], "My location")
        self.assertEqual(at.session_state["_locate_ticket"], 1)  # the browser is asked once, with no button press

    def test_my_location_goes_in_the_link_but_never_the_position(self):
        import types
        from unittest import mock
        from views import conditions_view
        asked = types.SimpleNamespace(position=None)
        with mock.patch.object(conditions_view, "_LOCATE", lambda **kw: asked):  # the test runner cannot load the real component
            at = page("conditions_page", call="K5OHY", loc="1", power="20", mode="SSB").run()  # opened with a callsign too
            at.session_state["cond_geo"] = (31.99917, -102.158146)
            at.run()
        self.assertEqual([e for e in errors(at) if "not registered" not in e], [])
        self.assertNotIn("call", at.query_params)  # the page rewrote the link for My location, so the callsign is gone from it
        self.assertEqual(str(at.query_params["loc"]).strip("[]'\""), "1")
        self.assertEqual(str(at.query_params["power"]).strip("[]'\""), "20")
        shown = " ".join(str(v) for v in at.query_params.values())
        self.assertNotIn("31.99", shown)  # the position itself never goes in the link
        self.assertNotIn("102.15", shown)

    def test_bad_link_values_are_ignored(self):
        at = page("conditions_page", call="K5OHY", power="99999", mode="bogus", window="7").run()
        self.assertEqual(at.session_state["cond_power"], 100.0)
        self.assertEqual(at.session_state["cond_mode"], "CW")
        self.assertEqual(at.session_state["cond_window"], 30)


class HelpPage(unittest.TestCase):
    def _topic_text(self, topic):
        """The Help page with one topic picked: its text, and the run itself."""
        at = page("help_page")
        at.session_state["help_topic"] = topic
        at.run()
        self.assertEqual(errors(at), [], topic)
        return at, "\n".join(m.value for m in at.markdown)

    def test_the_readme_shows_without_error(self):
        at = page("help_page").run()
        self.assertEqual(errors(at), [])
        text = "\n".join(m.value for m in at.markdown)
        self.assertIn("See where my signal was decoded", text)              # it opens on Start here: a card for each goal
        _, compare = self._topic_text("Compare antennas")
        self.assertIn("Open an example", compare)                 # the examples in detail are with the Compare guide
        self.assertIn("DX Commander", compare)
        _, spots = self._topic_text("My spots")
        self.assertIn("Share what you are looking at", spots)     # and sharing a view with My spots
        _, about = self._topic_text("About and methodology")
        self.assertIn("/blob/main/docs/METHODOLOGY.md", about)  # the README's relative link, pointed at the repository
        self.assertNotIn("](docs/METHODOLOGY.md)", about)
        for t in (text, about):
            self.assertNotIn("farfield-banner", t)  # the banner is for GitHub, not the Help page
        self.assertIn("Dale, N3HXZ", about)           # the credit is kept, on the About topic

    def test_the_help_page_shows_the_picture_and_the_test_length_guidance(self):
        at, text = self._topic_text("Compare antennas")
        for heading in ("What happens to each receiver", "How long should my test be, and what does the slider do?"):
            self.assertIn(heading, text)
        self.assertEqual(len(at.get("image")), 2)  # the brand strip, and the README's picture of one pair of transmissions
        self.assertTrue(os.path.exists(os.path.join(HERE, "images", "two-transmissions.png")))
        self.assertIn("at least 8 to 12 transmissions", text)  # one recommended test, as a range and not a hard number
        self.assertIn("16 to 28", text)

    def test_each_page_topic_opens_with_the_pages_own_guide(self):
        import ui_common
        from views.help_view import REPLACES_GUIDE, TOPICS
        for topic, key in (("My spots", "spots"), ("Compare antennas", "compare"), ("Band conditions", "conditions"), ("Log analysis", "log")):
            _, text = self._topic_text(topic)
            with open(os.path.join(HERE, "docs", TOPICS[topic][1][0]), encoding="utf-8") as f:
                own = REPLACES_GUIDE in f.read().splitlines()
            if own:                                   # a guide file that carries its own purpose and limits stands in for the page's short guide
                self.assertNotIn(ui_common.GUIDES[key]["purpose"], text, f"{topic}: the same guide twice")
                for heading in ("What this page answers", "Get your first result", "What it cannot tell you"):
                    self.assertIn(heading, text, topic)
                self.assertNotIn(REPLACES_GUIDE, text, topic)
            else:
                self.assertIn(ui_common.GUIDES[key]["purpose"], text, topic)
                self.assertIn(ui_common.GUIDES[key]["limits"], text, topic)   # the limits are not left in a folded block

    def test_the_help_page_has_a_topic_for_each_part_and_loses_no_section_of_the_guides(self):
        """The Help page shows the guide files in docs/. Every topic has its files, a section added to a guide later must still show up, and a link
        from one part to another (which would go nowhere from inside a topic) must not be left as a dead link or as raw markdown."""
        import re
        from views.help_view import LINKED_NOT_SHOWN, TOPICS
        self.assertEqual(list(TOPICS), ["Start here", "My spots", "Compare antennas", "Band conditions", "Log analysis",
                                        "Troubleshooting", "Run it yourself", "About and methodology"])
        docs = os.path.join(HERE, "docs")
        listed = {name for _, names in TOPICS.values() for name in names}
        for name in listed:
            with open(os.path.join(docs, name), encoding="utf-8") as f:
                self.assertGreater(len(f.read().split()), 50, f"docs/{name} is empty")
        for name in os.listdir(docs):
            if name.endswith(".md") and name not in LINKED_NOT_SHOWN:
                self.assertIn(name, listed, f"docs/{name} is not on any Help topic")
        shown = chr(10).join(self._topic_text(topic)[1] for topic in TOPICS)
        for name in listed:
            with open(os.path.join(docs, name), encoding="utf-8") as f:
                for title in re.findall(r"^## (.+)$", f.read(), re.M):
                    if title not in ("Log analysis", "Compare two antennas", "Band conditions now"):          # (those three are the topics themselves)
                        self.assertIn(title, shown, f"docs/{name} section {title!r} is missing from the Help page")
        self.assertEqual(re.findall(r"\]\((?!https?://|/(?:spots|compare|conditions|log)\))[^)]*\)", shown), [], "a link inside Help that goes nowhere, or markdown shown raw")

    def test_start_here_has_a_card_for_each_goal_and_the_details_for_the_curious_below(self):
        """Start here: a card for each of the four goals (what you need, three steps, what to know about examples), the data sources and privacy folded
        from the README (so they are written once), and, for the curious, the install and methodology topics one click away."""
        import re
        import ui_common
        from views.help_view import DATA_SECTIONS
        with open(os.path.join(HERE, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        at, text = self._topic_text("Start here")
        self.assertEqual(len(ui_common.QUICK), 4)
        captions = " ".join(c.value for c in at.caption)
        for q in ui_common.QUICK:
            self.assertEqual(len(q["steps"]), 3, q["goal"])
            for part in (q["goal"], *q["steps"]):
                self.assertIn(part, text, q["goal"])
            for part in (q["need"], q["note"]):                              # the 'you need' and the example note are captions
                self.assertIn(part, captions, q["goal"])
        for title in DATA_SECTIONS:
            self.assertIn(f"## {title}", readme, f"the README lost {title!r}, which Start here shows folded")
            self.assertIn(title, text)
        labels = [e.label for e in at.expander]
        self.assertEqual(labels, ["Where the data comes from, and what happens to yours"])
        self.assertNotIn("streamlit.app/", text)
        self.assertNotIn("a park, say", text)                                # there is no park lookup: the grid you operate from, or My location
        self.assertEqual([b.label for b in at.button], [])                       # the topic tabs above already lead to Troubleshooting, Run it yourself and the methodology
        _, yourself = self._topic_text("Run it yourself")
        for heading in ("Run it locally", "Update your copy", "Optional keys for your own copy", "Live spots and collectors"):
            self.assertIn(heading, yourself)
        at2, _ = self._topic_text("Run it yourself")
        self.assertIn("The live collector, step by step", [e.label for e in at2.expander])      # the long collector guide is there, folded
        self.assertTrue(re.search(r"git pull", yourself))

    def test_every_help_topic_draws_its_pictures(self):
        """A picture in a guide is written relative to docs/ (../images/x.png) so it shows on GitHub; Help draws it from the app's own folder."""
        import re
        from views.help_view import TOPICS
        for topic, (_, names) in TOPICS.items():
            wanted = 0
            for name in names:
                with open(os.path.join(HERE, "docs", name), encoding="utf-8") as f:
                    pictures = re.findall(r"^!\[[^\]]*\]\(((?:\.\./)?images/[^)]+)\)\s*$", f.read(), re.M)
                for path in pictures:
                    self.assertTrue(os.path.exists(os.path.join(HERE, path.replace("../", ""))), path)
                wanted += len(pictures)
            at, _ = self._topic_text(topic)
            self.assertEqual(len(at.get("image")), 1 + wanted, f"{topic}: the brand strip and each picture in its guides")

    def test_the_help_topic_can_be_opened_from_a_link_and_from_a_see_also_button(self):
        at = page("help_page")
        at.query_params["topic"] = "troubleshooting"
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["help_topic"], "Troubleshooting")
        at, _ = self._topic_text("Compare antennas")
        [b for b in at.button if b.label == "Open troubleshooting"][0].click().run()
        self.assertEqual(at.session_state["help_topic"], "Troubleshooting")


class SetupSurvivesOtherPages(unittest.TestCase):
    """Going to the README and back used to bring the Compare page back with its test setup reset (Dale N3HXZ, November 2026):
    Streamlit forgets a widget's value on a page that does not draw it. A page that draws no widgets stands in for the README."""
    SCRIPT = chr(10).join([
        "import sys", "sys.path.insert(0, r'%s')" % HERE,
        "import streamlit as st", "from views import inputs",
        "inputs.keep_between_pages()",
        "if st.session_state.get('on_compare', True):",
        "    st.text_input('A', key='cmp_name_a')",
        "    st.selectbox('Mode', ['After every transmission', 'In long blocks'], key='test_mode')",
        "    st.number_input('Window', 0, 99, key='rx_min_reports_blk')"])

    def test_the_setup_is_still_there_after_a_page_that_does_not_draw_it(self):
        at = AppTest.from_string(self.SCRIPT, default_timeout=60).run()
        at.text_input[0].set_value("17 ft whip").run()
        at.selectbox[0].set_value("In long blocks").run()
        at.number_input[0].set_value(40).run()
        at.session_state["on_compare"] = False  # the README
        at.run()
        at.session_state["on_compare"] = True  # back to Compare
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.text_input[0].value, "17 ft whip")
        self.assertEqual(at.selectbox[0].value, "In long blocks")
        self.assertEqual(at.number_input[0].value, 40)


class FloorHint(unittest.TestCase):
    """Dale N3HXZ (November 2026): warn when receivers hear one antenna 20 dB or more stronger than the other, since those are the
    likeliest to have reports at WSPR's floor, and suggest dropping stations with more than 20% of their reports there."""
    SCRIPT = chr(10).join([
        "import sys", "sys.path.insert(0, r'%s')" % HERE,
        "import pandas as pd", "import streamlit as st", "from views import compare_view as cv",
        "ss = st.session_state",
        "far, calm = ss.get('far', 3), 3",
        "a_snr, b_snr = ss.get('a_snr', -2), ss.get('b_snr', -28)",
        "names = ['FAR%d' % i for i in range(far)] + ['CALM%d' % i for i in range(calm)]",
        "rows_a = [(n, a_snr if n.startswith('FAR') else -10) for n in names for _ in range(8)]",
        "rows_b = [(n, b_snr if n.startswith('FAR') else -12) for n in names for _ in range(8)]",
        "full_a = pd.DataFrame(rows_a, columns=['spotter', 'snr'])",
        "full_b = pd.DataFrame(rows_b, columns=['spotter', 'snr'])",
        "gap = full_a.groupby('spotter')['snr'].median() - full_b.groupby('spotter')['snr'].median()",
        "table = pd.DataFrame({'gap': gap})",
        "kind = ss.get('kind', 'WSPR')",
        "cv._floor_hint(table, full_a, full_b, kind, 'receiver', int(ss.get('avg_weak', 0)))",
        "st.number_input('Drop', 0, 100, key='avg_weak')"])

    def start(self, **state):
        at = AppTest.from_string(self.SCRIPT, default_timeout=60)
        for key, value in state.items():
            at.session_state[key] = value
        return at.run()

    def hint(self, at):
        return [i.value for i in at.info if "hear one antenna" in i.value]

    def button(self, at):
        return [b for b in at.button if b.key == "floor_hint_apply"]

    def test_the_hint_counts_the_far_apart_receivers_and_offers_20_percent(self):
        at = self.start()
        self.assertEqual(errors(at), [])
        text = self.hint(at)
        self.assertEqual(len(text), 1)
        self.assertIn("3 of 6 receivers hear one antenna 20 dB or more stronger", text[0])
        self.assertIn("more than 20% of their reports at the floor, which would drop 3 receivers", text[0])
        self.assertEqual(len(self.button(at)), 1)

    def test_one_click_sets_the_rule_and_the_hint_goes(self):
        at = self.start()
        self.button(at)[0].click()
        at.run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.session_state["avg_weak"], 20)
        self.assertEqual(self.hint(at), [])
        self.assertEqual(self.button(at), [])

    def test_no_hint_once_the_rule_is_already_on(self):
        self.assertEqual(self.hint(self.start(avg_weak=30)), [])

    def test_no_hint_for_rbn(self):
        self.assertEqual(self.hint(self.start(kind="RBN")), [])

    def test_no_hint_for_only_one_or_two_far_apart_receivers(self):
        self.assertEqual(self.hint(self.start(far=2)), [])

    def test_no_hint_when_the_rule_would_drop_nothing(self):
        at = self.start(a_snr=5, b_snr=-20)  # 25 dB apart, but nothing is at the floor
        self.assertEqual(self.hint(at), [])

    def test_it_does_not_matter_which_antenna_is_the_weak_one(self):
        # A at the floor and B strong: the gap is about -26 dB, and still counts
        at = self.start(a_snr=-28, b_snr=-2)
        self.assertEqual(len(self.hint(at)), 1)


class OptionBoxColour(unittest.TestCase):
    """Dale N3HXZ (November 2026): the boxes that open to options are easy to miss while scrolling, so they are tinted. The style
    finds each box by its key, so the key in the page and the name in the style must match."""
    BOXES = {"more_box": os.path.join("views", "inputs.py"), "setup_box": os.path.join("views", "compare_view.py"),
             "leave_box": os.path.join("views", "compare_view.py")}

    def test_each_option_box_has_its_key_and_its_style(self):
        import ui_common
        for key, path in self.BOXES.items():
            with open(os.path.join(HERE, path), encoding="utf-8") as f:
                self.assertIn(f'key="{key}"', f.read(), key)
            self.assertIn(f'.st-key-{key} [data-testid="stExpander"] details', ui_common.CSS, key)

    def test_the_read_only_boxes_are_not_tinted(self):
        import ui_common
        for key in ("dash_box",):
            self.assertNotIn(f".st-key-{key}", ui_common.CSS)

    def test_the_pages_still_draw_with_the_keys(self):
        at = page("compare_page").run()
        open_example(at, "long")
        self.assertEqual(errors(at), [])
        labels = [e.label for e in at.main.expander] + [e.label for e in at.sidebar.expander]
        for start in ("More settings", "Leave out some reports or receivers", "How this test was set up"):
            self.assertTrue(any(label.startswith(start) for label in labels), start)


class WholeApp(unittest.TestCase):
    def test_the_menu_has_the_four_pages(self):
        at = AppTest.from_file(os.path.join(HERE, "web.py"), default_timeout=600).run()
        self.assertEqual(errors(at), [])


if __name__ == "__main__":
    unittest.main()
