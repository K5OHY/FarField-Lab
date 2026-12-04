"""The Log page follows the programs' rules: POTA's dupes (same callsign, band, mode, UTC day, park and other park; SUBMODE is the mode) are not counted and
each UTC day is judged against POTA's 10 contacts; a SOTA activation qualifies with 4 different stations and earns the summit's points once a calendar year; an
activator's total comes from SOTA's Roll of Honour, found by user number or callsign, with the account name (which can be an email address) never kept.

    python -m unittest tests.test_rules -v
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import pandas as pd  # noqa: E402

import data_sources as ds  # noqa: E402
import log_check as lc  # noqa: E402

HEAD = "<ADIF_VER:5>3.1.4 <EOH>\n"


def rec(call, day="20261112", hhmm="1800", band="20m", mode="CW", park="US-3053", their="", submode="", summit=""):
    f = {"CALL": call, "QSO_DATE": day, "TIME_ON": hhmm, "BAND": band, "MODE": mode, "STATION_CALLSIGN": "K5OHY"}
    if park:
        f["MY_POTA_REF"] = park
    if their:
        f["POTA_REF"] = their
    if submode:
        f["SUBMODE"] = submode
    if summit:
        f["MY_SOTA_REF"] = summit
    return "".join(f"<{k}:{len(v)}>{v} " for k, v in f.items()) + "<EOR>\n"


def log_of(*records):
    return lc.parse_adif(HEAD + "".join(records))


class PotaDupes(unittest.TestCase):
    def test_a_dupe_is_the_same_station_band_mode_and_utc_day(self):
        log = log_of(rec("W1AW", hhmm="1800"), rec("W1AW", hhmm="1830"),                 # a dupe
                     rec("W1AW", hhmm="1840", band="40m"),                                 # another band: counts
                     rec("W1AW", hhmm="1850", mode="SSB"),                                 # another mode: counts
                     rec("W1AW", day="20261113", hhmm="0010"))                             # the next UTC day: counts
        self.assertEqual(list(lc.pota_dupes(log)), [False, True, False, False, False])
        counted = lc.counted(log)
        self.assertEqual((len(counted), counted.attrs["dupes"]), (4, 1))

    def test_a_station_at_another_park_is_a_new_contact(self):
        log = log_of(rec("K4XX", their="US-0001"), rec("K4XX", hhmm="1900", their="US-0002"))   # the other activator moved parks
        self.assertEqual(lc.counted(log).attrs["dupes"], 0)

    def test_the_submode_is_the_mode(self):
        log = log_of(rec("W1AW", mode="MFSK", submode="FT4"), rec("W1AW", hhmm="1810", mode="FT8"))
        self.assertEqual(lc.counted(log).attrs["dupes"], 0)                               # FT4 and FT8 are two modes
        log = log_of(rec("W1AW", mode="SSB", submode="USB"), rec("W1AW", hhmm="1810", mode="SSB", submode="USB"))
        self.assertEqual(lc.counted(log).attrs["dupes"], 1)

    def test_the_contacts_card_says_how_many_dupes_are_left_out(self):
        import log_check_html as lh
        log = log_of(rec("W1AW", hhmm="1800"), rec("W1AW", hhmm="1830"), rec("K2XX", hhmm="1840"))
        counted = lc.counted(log)
        card = lambda lg, n, pota: lh.tiles_html(dict(lc.summary(lg), dupes=n, pota=pota, states=0), 0)
        self.assertIn("1 dupe not counted", card(counted, counted.attrs["dupes"], True))
        self.assertIn(">2<", card(counted, counted.attrs["dupes"], True).replace(" ", ""))          # the number already leaves the dupe out
        self.assertIn("no dupes", card(lc.counted(log_of(rec("W1AW"))), 0, True))                    # a POTA log with none says so
        self.assertNotIn("dupe", card(log, 0, False))                                                 # not a POTA log: nothing said

    def test_a_log_not_made_from_a_park_keeps_every_contact(self):
        log = log_of(rec("W1AW", park=""), rec("W1AW", hhmm="1830", park=""))
        self.assertEqual(len(lc.counted(log)), 2)

    def test_a_sota_log_keeps_every_contact(self):
        log = log_of(rec("W1AW", park="", summit="W5T/GU-018"), rec("W1AW", hhmm="1830", park="", summit="W5T/GU-018"))
        self.assertEqual((len(lc.counted(log)), lc.counted(log).attrs["dupes"]), (2, 0))


class PotaValidDays(unittest.TestCase):
    def test_each_utc_day_needs_ten_contacts_that_count(self):
        records = [rec(f"W{i}AW", hhmm=f"18{i:02d}") for i in range(10)] + [rec(f"K{i}XX", day="20261113", hhmm=f"00{i:02d}") for i in range(4)]
        log = log_of(*records)
        acts = pd.DataFrame(columns=["call", "date", "total", "cw", "phone", "data"])
        card = lc.pota_compare(lc.counted(log), "US-3053", {"reference": "US-3053", "name": "Test park"}, acts, "K5OHY")
        self.assertEqual([(r["date"].day, r["valid"]) for r in card["rows"]], [(12, True), (13, False)])
        notes = " ".join(b for _, b in lc.pota_notes(card))
        self.assertNotIn("A valid POTA activation", notes)                       # a valid day needs no saying
        self.assertIn("Not a valid POTA activation on its own: < 10", notes)

    def test_dupes_do_not_make_up_the_ten(self):
        records = [rec(f"W{i}AW", hhmm=f"18{i:02d}") for i in range(9)] + [rec("W0AW", hhmm="1830")]      # the tenth is a dupe
        card = lc.pota_compare(lc.counted(log_of(*records)), "US-3053", {"reference": "US-3053"}, pd.DataFrame(columns=["call", "date", "total", "cw", "phone", "data"]), "K5OHY")
        self.assertEqual((card["rows"][0]["use"]["total"], card["rows"][0]["valid"]), (9, False))


class SotaRules(unittest.TestCase):
    SUMMIT = {"summitCode": "W5T/GU-018", "points": 10, "regionName": "Guadalupe Mountains", "associationName": "USA - Texas"}

    def card(self, calls, acts=None, day="20260331"):
        log = log_of(*[rec(c, day=day, hhmm=f"18{i:02d}", park="", summit="W5T/GU-018") for i, c in enumerate(calls)])
        acts = acts if acts is not None else pd.DataFrame(columns=["call", "date", "total", "cw", "phone", "data"])
        return lc.pota_compare(log, "W5T/GU-018", self.SUMMIT, acts, "K5OHY", None, "SOTA")

    def test_four_different_stations_qualify_for_the_summits_points(self):
        row = self.card(["W1AW", "K2XX", "W3XX", "K4XX"])["rows"][0]
        self.assertEqual((row["stations"], row["qualified"], row["points"]), (4, True, 10))

    def test_the_same_station_twice_is_not_a_fourth_station(self):
        card = self.card(["W1AW", "K2XX", "W3XX", "W1AW"])
        row = card["rows"][0]
        self.assertEqual((row["stations"], row["qualified"], row["points"]), (3, False, 0))
        self.assertIn("does not qualify", " ".join(b for _, b in lc.pota_notes(card)))

    def test_points_once_a_calendar_year(self):
        earlier = pd.DataFrame({"call": ["K5OHY"], "date": [pd.Timestamp("2026-03-01")], "total": [12], "cw": [0], "phone": [0], "data": [0]})
        row = self.card(["W1AW", "K2XX", "W3XX", "K4XX"], earlier)["rows"][0]
        self.assertEqual((row["qualified"], row["points"], row["claimed_on"]), (True, 0, pd.Timestamp("2026-03-01")))
        last_year = earlier.assign(date=[pd.Timestamp("2025-06-01")])
        self.assertEqual(self.card(["W1AW", "K2XX", "W3XX", "K4XX"], last_year)["rows"][0]["points"], 10)


class SotaRoll(unittest.TestCase):
    ROWS = [{"Average": "7.81", "BonusPoints": 3, "Callsign": "K5OHY", "Points": 122, "Position": "=3280", "Summits": 16, "totalPoints": 125, "UserID": 95717,
             "Username": "someone@example.com"},
            {"Average": "6.07", "BonusPoints": 672, "Callsign": "M0RWX", "Points": 5334, "Position": "1", "Summits": 990, "totalPoints": 6006, "UserID": 11574,
             "Username": "m0rwx"}]

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"RBN_CACHE_DIR": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_the_whole_list_is_fetched_without_a_callsign_and_the_account_name_is_dropped(self):
        reply = mock.Mock(status_code=200, json=lambda: self.ROWS)
        reply.raise_for_status = lambda: None
        with mock.patch.object(ds.requests, "get", return_value=reply) as asked:
            roll = ds.load_sota_roll()
            again = ds.load_sota_roll()                                                        # the day's copy on disk
        self.assertEqual(asked.call_count, 1)
        self.assertNotIn("K5OHY", str(asked.call_args))
        self.assertNotIn("Username", list(roll.columns))
        self.assertFalse(roll.astype(str).apply(lambda c: c.str.contains("@")).any().any())
        self.assertEqual(len(again), 2)

    def test_an_activator_is_found_by_user_number_then_callsign(self):
        roll = pd.DataFrame([{"call": "K5OHY", "user_id": 95717, "points": 122, "bonus": 3, "total": 125, "summits": 16, "position": "=3280"},
                             {"call": "M0RWX", "user_id": 11574, "points": 5334, "bonus": 672, "total": 6006, "summits": 990, "position": "1"}])
        by_id = ds.sota_activator(roll, "K5OHY/P", (95717,))
        self.assertEqual((by_id["total"], by_id["summits"], by_id["position"], by_id["shared"], by_id["of"]), (125, 16, "3280", True, 2))
        self.assertEqual(ds.sota_activator(roll, "M0RWX")["total"], 6006)
        self.assertIsNone(ds.sota_activator(roll, "N0NE"))

    def test_sota_not_answering_is_a_plain_error(self):
        with mock.patch.object(ds.requests, "get", side_effect=ds.requests.ConnectionError("down")):
            with self.assertRaises(RuntimeError):
                ds.load_sota_roll()


if __name__ == "__main__":
    unittest.main()
