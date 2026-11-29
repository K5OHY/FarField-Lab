"""A skimmer that has left RBN is on no skimmer list, so an older day's spots had some with no place on the map. Such a skimmer is placed at its callsign's home
grid square in a callbook, only when the callbook gives a grid square (never a call area or a country's centre), and each answer is kept so a page drawn again
does not wait for it.

    python -m unittest tests.test_old_skimmers -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import rbn_data as rd  # noqa: E402

HAMDB = {"KO7SS": (48.72917, -122.29167, "CN88ur", "HamDB"), "DK1MAX": (48.64583, 11.54167, "JN58sp", "HamDB")}


class OldSkimmers(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        file = Path(self.dir.name) / "skimmer_callbook.csv"
        self.asked = []

        def hamdb(base):
            self.asked.append(("hamdb", base))
            return HAMDB.get(base)

        def hamqth(base):
            self.asked.append(("hamqth", base))
            return (52.0, -1.5, None, "HamQTH call area, England (approximate - enter a grid for accuracy)") if base == "2E0INH" else None

        def fcc(base):
            self.asked.append(("fcc", base))
            return None

        self.patches = [mock.patch.object(rd, "CALLBOOK_SKIMMERS_FILE", file), mock.patch.object(rd, "_callbook_memory", {}), mock.patch.object(rd, "_callbook_read", []),
                        mock.patch.object(rd, "_hamdb_location", hamdb), mock.patch.object(rd, "_hamqth_location", hamqth), mock.patch.object(rd, "_fcc_location", fcc)]
        for p in self.patches:
            p.start()
        self.file = file

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.dir.cleanup()

    def test_a_skimmer_on_no_list_is_placed_at_its_callbook_grid_square(self):
        skimmers = {"W3LPL": (39.0, -77.0)}
        placed = rd.add_callbook_places(skimmers, ["W3LPL-2", "KO7SS", "DK1MAX-1"])
        self.assertEqual(placed, {"KO7SS": ("CN88ur", "HamDB"), "DK1MAX-1": ("JN58sp", "HamDB")})
        self.assertAlmostEqual(skimmers["KO7SS"][0], 48.729, places=2)
        self.assertNotIn(("hamdb", "W3LPL"), self.asked)                     # a skimmer on the list is not looked up
        self.assertIn(("hamdb", "DK1MAX"), self.asked)                       # the '-1' of a second skimmer at a site is dropped for the lookup

    def test_a_call_area_or_country_is_not_a_place_for_a_skimmer(self):
        skimmers = {}
        self.assertEqual(rd.add_callbook_places(skimmers, ["2E0INH"]), {})
        self.assertNotIn("2E0INH", skimmers)

    def test_answers_are_kept_and_not_asked_again(self):
        rd.add_callbook_places({}, ["KO7SS", "2E0INH"])
        self.assertTrue(self.file.exists())
        asked = len(self.asked)
        with mock.patch.object(rd, "_callbook_memory", {}), mock.patch.object(rd, "_callbook_read", []):     # as after a restart: read back from the file
            skimmers = {}
            self.assertEqual(rd.add_callbook_places(skimmers, ["KO7SS", "2E0INH"]), {"KO7SS": ("CN88ur", "HamDB")})
        self.assertEqual(len(self.asked), asked)

    def test_a_skimmer_with_no_place_is_asked_again_after_a_week(self):
        rd.add_callbook_places({}, ["2E0INH"])
        asked = len(self.asked)
        later = rd.time.time() + (rd.CALLBOOK_MISSING_DAYS + 1) * 86400
        with mock.patch.object(rd.time, "time", return_value=later):
            rd.add_callbook_places({}, ["2E0INH"])
        self.assertGreater(len(self.asked), asked)

    def test_a_prefix_form_is_not_looked_up_as_the_home_call(self):
        self.assertIsNone(rd._skimmer_base("F/W6ELA"))
        self.assertEqual(rd._skimmer_base("KW7MM/7"), "KW7MM")


class ThePagesUseIt(unittest.TestCase):
    def test_spots_compare_and_log_place_old_skimmers_and_the_map_note_says_so(self):
        import inspect
        from views import compare_page, log_view, spots_view
        for page in (spots_view, compare_page, log_view):
            self.assertIn("place_old_skimmers(skimmers", inspect.getsource(page), page.__name__)
        source = inspect.getsource(spots_view)
        self.assertIn("callbook home grid square", source)
        self.assertIn("not in the skimmer lists or a callbook", source)


if __name__ == "__main__":
    unittest.main()
