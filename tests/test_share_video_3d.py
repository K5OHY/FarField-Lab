"""Checks of the 3D look of the contacts video (share_video_3d.py): what the page is given, and that everything it needs is in the app. No network."""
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
        self.assertEqual(used - set(data_of(sv3.video_page(self.data()))), set())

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

    def test_a_log_cannot_put_markup_in_the_page(self):
        d = self.data()
        d["ref"] = "</script><img src=x onerror=1>"
        page = sv3.video_page(d)
        self.assertNotIn("</script><img", page)
        self.assertEqual(data_of(page)["ref"], d["ref"])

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


if __name__ == "__main__":
    unittest.main()
