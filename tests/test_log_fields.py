"""The Log page uses what the log gives: a summit or park written the way N3FJP writes it (MY_SIG_INFO with no MY_SIG), the other station's summit the same way,
the power of each contact (TX_PWR), and, with no grid square, the summit or park as where you were. The strip above the lanes shows every band you logged, and a bar
from one receiving station is striped, not see-through, so 10m's pink never passes for 20m's purple.

    python -m unittest tests.test_log_fields -v
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import pandas as pd  # noqa: E402

import log_check as lc  # noqa: E402
import log_check_html as lh  # noqa: E402
import log_openings as lo  # noqa: E402

HEAD = "ADIF Export from N3FJP's Amateur Contact Log <EOH> "


def rec(call, hhmm, band="20M", **extra):
    f = {"Call": call, "QSO_Date": "20261001", "Time_On": hhmm + "00", "Band": band, "Mode": "CW"}
    f.update(extra)
    return "".join(f"<{k}:{len(v)}>{v} " for k, v in f.items()) + "<eor> "


def log_of(*records):
    return lc.parse_adif(HEAD + "".join(records))


class SummitsAndParksWithoutMySig(unittest.TestCase):
    def test_a_summit_in_my_sig_info_with_no_my_sig_is_read(self):
        log = log_of(rec("F4WBN", "1355", MY_SIG_INFO="W4V/BR-006"), rec("K8JLW", "1356", MY_SIG_INFO="W4V/BR-006"))
        self.assertEqual((lc.sota_refs(log), lc.pota_refs(log)), (["W4V/BR-006"], []))

    def test_the_other_stations_summit_in_sig_info_makes_a_summit_to_summit(self):
        log = log_of(rec("N4TU", "1408", MY_SIG_INFO="W4V/BR-006", SIG_INFO="W3/PT-001"), rec("K6YK", "1413", MY_SIG_INFO="W4V/BR-006"))
        self.assertEqual(list(log["sota_ref"]), ["W3/PT-001", ""])
        self.assertEqual(lc.summary(log)["summit_to_summit"], 1)

    def test_a_park_is_read_by_its_shape_and_a_two_fer_too(self):
        self.assertEqual(lc.pota_refs(log_of(rec("W1AW", "1400", MY_SIG_INFO="US-3053"))), ["US-3053"])
        self.assertEqual(lc.program_of("US-3053,US-3054"), "POTA")

    def test_other_programs_and_notes_are_not_taken_for_a_summit_or_park(self):
        for text in ("KFF-1234", "NA-001", "W4V", "home", ""):
            self.assertEqual(lc.program_of(text), "", text)
        log = log_of(rec("W1AW", "1400", MY_SIG="WWFF", MY_SIG_INFO="US-3053"))       # MY_SIG says another program: its reference is left alone
        self.assertEqual((lc.pota_refs(log), lc.sota_refs(log)), ([], []))

    def test_my_sig_still_wins_and_the_ref_fields_still_work(self):
        self.assertEqual(lc.sota_refs(log_of(rec("W1AW", "1400", MY_SIG="SOTA", MY_SIG_INFO="W5T/GU-018"))), ["W5T/GU-018"])
        self.assertEqual(lc.pota_refs(log_of(rec("W1AW", "1400", MY_POTA_REF="US-10272"))), ["US-10272"])


class PowerFromTheLog(unittest.TestCase):
    def test_the_power_of_each_contact_becomes_a_plan_when_it_changes(self):
        log = log_of(rec("A1A", "1355", TX_PWR="10"), rec("B1B", "1400", TX_PWR="10"), rec("C1C", "1437", TX_PWR="5"), rec("D1D", "1440", TX_PWR="5"))
        steps = lc.power_steps(log)
        self.assertEqual([(t.strftime("%H:%M"), w) for t, w in steps], [("13:55", 10.0), ("14:37", 5.0)])
        import log_foundations as lf
        self.assertEqual(lf.PowerPlan(steps).words(), "10 W until 14:37 UTC, then 5 W")

    def test_one_power_is_one_step_and_no_power_is_none(self):
        self.assertEqual(len(lc.power_steps(log_of(rec("A1A", "1355", TX_PWR="100"), rec("B1B", "1400", TX_PWR="100")))), 1)
        self.assertEqual(lc.power_steps(log_of(rec("A1A", "1355"))), ())

    def test_power_written_with_its_unit_is_read_and_nonsense_is_not(self):
        self.assertEqual([lc._watts(t) for t in ("10", "10W", "5 w", "0.5", "", "QRP", "0", "-5")], [10.0, 10.0, 5.0, 0.5, None, None, None, None])

    def test_the_power_box_says_it_comes_from_the_log(self):
        import inspect
        from views import log_view
        source = inspect.getsource(log_view.log_page)
        self.assertIn("lc.power_steps(", source)
        self.assertIn("From the log", source)
        self.assertNotIn("does not read the power from the log", source)


class WhereYouWereWithNoGrid(unittest.TestCase):
    def setUp(self):
        from views import log_view
        self.lv = log_view

    def test_a_summit_log_with_no_grid_is_placed_on_the_summit(self):
        log = log_of(rec("F4WBN", "1355", MY_SIG_INFO="W4V/BR-006"))
        with mock.patch.object(self.lv, "_reference_places", return_value={"W4V/BR-006": (37.751, -79.2052, "Cole Mountain")}) as asked:
            lat, lon, label = self.lv._where("", "K4XX", {}, self.lv._own_place(log))
        self.assertEqual((lat, lon), (37.751, -79.2052))
        self.assertEqual(label, "Cole Mountain (W4V/BR-006), from SOTA")
        self.assertEqual(asked.call_args.args, ((), ("W4V/BR-006",)))                    # only the reference is asked about

    def test_the_logs_own_latitude_and_longitude_come_first(self):
        log = log_of(rec("W1AW", "1400", MY_SIG_INFO="W4V/BR-006", MY_LAT="N037 45.060", MY_LON="W079 12.312"))
        with mock.patch.object(self.lv, "_reference_places", return_value={}) as asked:
            lat, lon, label = self.lv._own_place(log)
        self.assertAlmostEqual(lat, 37.751, places=3)
        self.assertAlmostEqual(lon, -79.2052, places=3)
        asked.assert_not_called()

    def test_a_grid_square_still_wins_and_a_log_with_nothing_says_none(self):
        self.assertEqual(self.lv._where("FM07js", "K4XX", {}, (1.0, 2.0, "x"))[2], "FM07js")
        with mock.patch.object(self.lv, "_reference_places", return_value={}):
            self.assertIsNone(self.lv._own_place(log_of(rec("W1AW", "1400"))))


class EveryBandInTheStrip(unittest.TestCase):
    def test_a_band_with_one_contact_still_shows(self):
        T = pd.Timestamp
        contacts = [(T("2026-10-01 13:55"), "17m"), (T("2026-10-01 14:05"), "17m"), (T("2026-10-01 14:08"), "40m"), (T("2026-10-01 14:13"), "20m"),
                    (T("2026-10-01 14:27"), "30m"), (T("2026-10-01 14:42"), "15m"), (T("2026-10-01 14:46"), "15m"), (T("2026-10-01 14:53"), "12m")]
        runs = lo._band_runs(contacts, T("2026-10-01 13:30"), T("2026-10-01 15:00"))
        self.assertEqual([b for _, _, b in runs if b], ["17m", "40m", "20m", "30m", "15m", "12m"])
        self.assertEqual((runs[0][2], runs[-1][2]), (None, None))
        self.assertEqual(runs[-2][:2], (T("2026-10-01 14:53"), T("2026-10-01 14:55")))      # the last contact is drawn two minutes long


class OneReceiverIsStriped(unittest.TestCase):
    def test_a_one_receiver_bar_is_striped_in_its_own_colour_not_see_through(self):
        self.assertIn(".dv-bar.pale{background-image:repeating-linear-gradient", lh.CSS)
        self.assertNotIn(".dv-bar.pale{opacity", lh.CSS)
        import inspect
        self.assertIn("background-color:{colour}", inspect.getsource(lh.destination_html))   # a colour that keeps the stripes, which 'background' would wipe out

    def test_15m_is_light_grey_on_a_dark_page_only(self):
        from views import log_view
        with mock.patch.object(log_view, "st", mock.Mock(**{"context.theme.type": "dark"})):
            self.assertEqual(log_view._lane_colours()["15m"], "#d9d9d9")
        with mock.patch.object(log_view, "st", mock.Mock(**{"context.theme.type": "light"})):
            self.assertEqual(log_view._lane_colours()["15m"], "#444444")


class WhereRbnHeardYouIsFolded(unittest.TestCase):
    def test_the_skimmer_counts_sit_in_a_closed_box_with_the_title_on_the_box(self):
        import inspect
        from views import log_view
        source = inspect.getsource(log_view._reach_card)
        self.assertIn("st.expander(REACH_TITLE, expanded=False)", source)
        self.assertEqual(log_view.REACH_TITLE, "Where RBN heard you: skimmer counts by band")
        row = {"band": "20m", "farthest": None}
        with mock.patch.object(lh, "_reach_band_html", return_value=""), mock.patch.object(lh, "reach_takeaway", return_value=""):
            self.assertNotIn("<h4>", lh.reach_html([row], {}, title=False))                  # the box carries the title, so the card does not repeat it
            self.assertIn("<h4>Where RBN heard you</h4>", lh.reach_html([row], {}))

if __name__ == "__main__":
    unittest.main()
