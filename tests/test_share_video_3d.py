"""Checks of the 3D look of the share videos (share_video_3d.py): what the page is given, and that everything it needs is in the app. No network."""
import json
import os
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]

import share_video as sv  # noqa: E402
import share_video_3d as sv3  # noqa: E402
from test_share_video import HOME, PLACES, SKIMMERS, log_of, rec, spots_of  # noqa: E402


def data_of(page):
    return json.loads(re.search(r"window\.DATA = (\{.*?\});</script>", page, re.S)[1].replace("<\\/", "</"))


class Page3D(unittest.TestCase):
    def data(self, **fields):
        log = log_of(rec("W3AAA", "1400", state="PA", country="United States", **fields), rec("DL1AAA", "1410", band="15m", country="Germany", **fields))
        return sv.video_data(log, spots_of(("DL1SKM", "15m", 12, "14:05", "CW")), PLACES, SKIMMERS, HOME, "K5OHY", units="km")

    def test_the_page_has_the_contacts_and_not_the_spots(self):
        page = sv3.video_page(self.data())
        d = data_of(page)
        self.assertEqual([q[1] for q in d["qsos"]], ["W3AAA", "DL1AAA"])
        self.assertEqual(d["units"], "km")
        self.assertNotIn("spots", d)
        self.assertNotIn("DL1SKM", page)
        self.assertNotIn("__DATA__", page)

    def test_every_field_the_page_reads_is_sent(self):
        used = set(re.findall(r"\bD\.([A-Za-z]+)", sv3.page_source()))
        self.assertEqual(used - set(data_of(sv3.video_page(self.data()))), {"kind", "hits"})             # these two only come with My spots

    def test_the_bar_offers_wide_first_and_tall(self):
        page = sv3.page_source()
        shapes = re.search(r'<select id="shape".*?</select>', page)[0]
        self.assertEqual(re.findall(r'value="(\w+)"', shapes), ["wide", "tall"])
        self.assertIn('shape(e.target.value === "tall")', page)
        self.assertIn('TALL ? "-tall" : ""', page)              # a tall file does not take the name of the wide one

    def test_tall_keeps_the_words_where_the_flat_video_does(self):
        """Both keep clear of what YouTube and Instagram lay over a tall video, so the two safe areas must stay the same."""
        flat = re.search(r"SAFE = tall \? \{ l: (\d+) \* U, r: W - (\d+) \* U, t: (\d+) \* U, b: H - (\d+) \* U \}", sv._PAGE)
        l, r, t, b = map(int, flat.groups())
        self.assertIn(f"SAFE = {{ l: {l}, r: {1080 - r}, t: {t}, b: {1920 - b} }}", sv3.page_source())

    def test_my_spots_and_the_log_share_one_look(self):
        page = sv3.page_source()
        self.assertNotIn("uniform float calm", page)                         # one kind of line, one ground: no switch between an old look and a new one
        self.assertNotIn("TINT2", page)
        self.assertIn("if(heard>.5){ float hr=", page)         # of who heard you: a line is bright while that station hears you, dim after

    def test_quick_is_a_choice_and_the_full_video_comes_first(self):
        page = sv3.page_source()
        self.assertLess(page.index('<option value="full">Full video</option>'), page.index('<option value="quick">'))
        self.assertIn("let TALL = false, QUICK = false", page)
        self.assertIn("planStory(); if (QUICK) planQuick();", page)
        self.assertIn('QUICK ? "-quick" : ""', page)             # its file has a name of its own

    def test_quick_runs_a_steady_clock_for_up_to_a_day(self):
        page = sv3.page_source()
        self.assertIn("steady = r1 - r0 <= 1440", page)          # a break is not cut out, so the gray line glides
        self.assertIn("U.sun.value.copy(sunFor(m))", page)

    def test_the_story_is_for_the_video_of_a_log_only(self):
        page = sv3.page_source()
        self.assertIn("STORY = !HEARD;", page)                 # set again each time the shape is changed
        self.assertIn("first.forEach(v => v.title = true)", page)
        self.assertIn(".slice(0, 5)", page)                             # band titles: five at most
        for words in ("Now on ", "Park activated", "Farthest contact", "First DX", "Park to park", "New country"):
            self.assertIn(f'"{words}"', page)
        for part in ("of PLAN.shown)", "of PLAN.moves)", "bandCounts(C)"):
            self.assertEqual(page.count(part), 2, part)          # drawn in wide and in tall

    def test_a_log_cannot_put_markup_in_the_page(self):
        d = self.data()
        d["ref"] = "</script><img src=x onerror=1>"
        page = sv3.video_page(d)
        self.assertNotIn("</script><img", page)
        self.assertEqual(data_of(page)["ref"], d["ref"])

    def test_my_spots_on_streamlits_site_finds_the_map_pictures(self):
        rule = re.search(r"pathname\.match\(/(.+?)/\);", sv3.page_source()).group(1).replace("\\/", "/")                # My spots is /~/+/ itself there: its + must stay
        for path in ("/~/+/", "/~/+", "/~/+/log", "/~/+/log/", "/~/+/spots"):
            self.assertEqual(re.match(rule, path).group(0), "/~/+", path)
        for path in ("/", "/log", "/log/"):
            self.assertIsNone(re.match(rule, path), path)

    def test_the_map_pictures_are_in_the_app_and_served(self):
        names = set(re.findall(r'(?:tex|heightTex)\("(\w+)"', sv3.page_source()))
        self.assertEqual(len(names), 4)
        for name in names:
            path = os.path.join(HERE, "static", "world3d", f"{name}.webp")
            self.assertTrue(os.path.exists(path), path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(12)[8:], b"WEBP", name)
        with open(os.path.join(HERE, ".streamlit", "config.toml"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^enableStaticServing = true")


class WhoHeardYou(unittest.TestCase):
    """My spots in 3D: the stations that heard you, in place of contacts."""

    def page(self, kind="RBN", **kw):
        sp = spots_of(("W1SKM", "20m", 10, "14:00", "CW"), ("W1SKM", "20m", 17, "14:20", "CW"), ("DL1SKM", "15m", 12, "14:05", "CW"), ("XX1UNKNOWN", "20m", 9, "14:07", "CW"))
        return data_of(sv3.video_page(sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY", kind, **kw)))

    def test_a_row_is_a_station_on_a_band_with_its_best_signal(self):
        d = self.page()
        self.assertEqual([(q[1], q[2]) for q in d["qsos"]], [("W1SKM", "20m"), ("DL1SKM", "15m")])        # the two W1SKM spots are one line
        w1 = d["qsos"][0]
        self.assertEqual((w1[0], w1[9], w1[10]), (0, 17, 20))                                            # first heard, best dB, last heard
        flat = sv.spots_video_data(spots_of(("W1SKM", "20m", 10, "14:00", "CW")), SKIMMERS, HOME, "K5OHY")
        self.assertEqual(w1[11], flat["km"]["W1SKM"])                                                    # the same distance as the flat video

    def test_every_spot_is_counted(self):
        d = self.page()
        self.assertEqual({b: len(h) for b, h in d["hits"].items()}, {"20m": 2, "15m": 1})                 # the one that cannot be placed is out, as in the flat video

    def test_every_field_the_page_reads_is_sent(self):
        used = set(re.findall(r"\bD\.([A-Za-z]+)", sv3.page_source()))
        self.assertEqual(used - set(self.page()), {"oneDay"})                                             # a log of many days only

    def test_every_receiver_counts_as_in_the_flat_video(self):
        self.assertIn("const base = c => c.toUpperCase();", sv._PAGE)                                     # W1AW-1 and W1AW-2 are two
        self.assertIn("new Set(L.map(c => c.q[1].toUpperCase())).size", sv3.page_source())

    def test_rbn_and_wspr_say_so_and_a_log_does_not(self):
        self.assertEqual([self.page(k)["kind"] for k in ("RBN", "WSPR")], ["RBN", "WSPR"])
        self.assertNotIn("kind", data_of(sv3.video_page(Page3D().data())))
        self.assertIn('D.kind === "WSPR" ? "receiver" : HEARD ? "skimmer" : "contact"', sv3.page_source())


class PageOnDisk(unittest.TestCase):
    def test_an_update_of_the_page_alone_is_used_at_once(self):
        with mock.patch("builtins.open", mock.mock_open(read_data="new __DATA__")):
            self.assertTrue(sv3.video_page({"call": "K5OHY"}).startswith("new "))


class LookChoice(unittest.TestCase):
    """The Log page's section: flat unless 3D is chosen, and the page that goes with it."""

    def shown(self, look):
        from views import log_view as lv
        log = log_of(rec("W3AAA", "1400"), rec("DL1AAA", "1410"))
        with mock.patch.object(lv, "st") as st, mock.patch.object(lv, "_places_for", return_value=PLACES), mock.patch.object(lv, "_kept", side_effect=lambda d, k, make: make()):
            st.segmented_control.side_effect = lambda label, options, default=None, **k: look or default
            lv._video_section(log, spots_of(("DL1SKM", "20m", 12, "14:05", "CW")), SKIMMERS, HOME, "K5OHY", "DM92", "digest", "mi")
            return st.iframe.call_args[0][0], st.caption.call_args[0][0]

    def test_flat_is_the_default(self):
        page, note = self.shown(None)
        self.assertIn("window.REPLAY", page)
        self.assertNotIn("film3d", page)
        self.assertIn("Contacts or RBN", note)

    def test_3d_gives_the_3d_page(self):
        page, note = self.shown("3d")
        self.assertIn("film3d", page)
        self.assertNotIn("DL1SKM", page)
        self.assertIn("Contacts only", note)


class LookChoiceMySpots(unittest.TestCase):
    """The Video choice on My spots: flat unless 3D is chosen."""

    def shown(self, look):
        from views import spots_view as v
        with mock.patch.object(v, "st") as st:
            st.segmented_control.side_effect = lambda label, options, default=None, **k: look or default
            v._video_view(spots_of(("W1SKM", "20m", 10, "14:00", "CW"), ("DL1SKM", "15m", 12, "14:05", "CW")), SKIMMERS, HOME, "K5OHY", "RBN", "mi")
            return st.iframe.call_args[0][0], st.caption.call_args[0][0]

    def test_flat_is_the_default(self):
        page, note = self.shown(None)
        self.assertNotIn("film3d", page)
        self.assertNotIn("wide or tall", note)

    def test_3d_gives_the_3d_page(self):
        page, note = self.shown("3d")
        self.assertIn("film3d", page)
        self.assertIn("wide or tall", note)
        self.assertIn("Save video", note)


if __name__ == "__main__":
    unittest.main()
