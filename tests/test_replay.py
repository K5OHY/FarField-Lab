"""The replay map on My spots: the spots played back through the day a minute at a time (UTC), each path flying out and fading, on a dark map with the
night side shaded.

    python -m unittest tests.test_replay -v
"""
import os
import sys
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import replay  # noqa: E402

HOME = (39.0, -105.0)
SKIMMERS = {"W3LPL": (39.2, -76.9), "DK9IP": (50.9, 6.9)}


def spots(rows):
    return pd.DataFrame(rows, columns=["spotter", "band", "snr", "time"]).assign(time=lambda d: pd.to_datetime(d["time"]))


class Frames(unittest.TestCase):
    def setUp(self):
        self.df = spots([
            ("W3LPL", "20m", 12, "2026-11-30 14:02:10"),
            ("W3LPL", "20m", 18, "2026-11-30 14:02:40"),  # same skimmer, band and minute: the best SNR is kept
            ("W3LPL", "40m", 9, "2026-11-30 14:02:50"),   # another band in the same minute: its own path
            ("DK9IP", "20m", 7, "2026-11-30 14:50:00"),
            ("NOWHERE", "20m", 20, "2026-11-30 14:51:00"),   # no known place: counted, not drawn
        ])

    def test_time_runs_by_the_minute_in_utc_from_the_first_spot(self):
        f = replay.replay_frames(self.df, SKIMMERS, HOME)
        self.assertEqual((f["start"], f["minutes"]), ("2026-11-30 14:02", 50))
        self.assertEqual(f["counts"], [3, 0, 0, 2])                              # the bars: spots per 15 minutes, empty ones kept
        self.assertEqual(f["T"], sorted(f["T"]))                                  # in time order, so the page can find a window quickly

    def test_one_event_per_skimmer_band_and_minute_at_its_best_snr(self):
        f = replay.replay_frames(self.df, SKIMMERS, HOME)
        events = {(f["T"][i], f["calls"][f["P"][i]], f["bands"][f["B"][i]]): f["S"][i] for i in range(len(f["T"]))}
        self.assertEqual(events, {(0, "W3LPL", "20m"): 18, (0, "W3LPL", "40m"): 9, (48, "DK9IP", "20m"): 7})
        self.assertNotIn("NOWHERE", f["calls"])
        self.assertEqual(f["paths"][f["calls"].index("W3LPL")][0], [39.0, -105.0])      # every path starts at home

    def test_a_skimmer_that_keeps_hearing_you_keeps_one_path_until_a_long_gap(self):
        f = replay.replay_frames(spots([("W3LPL", "20m", 10, "2026-11-30 14:00:00"), ("W3LPL", "20m", 11, "2026-11-30 14:10:00"),
                                        ("W3LPL", "20m", 12, "2026-11-30 14:35:00"), ("W3LPL", "20m", 13, "2026-11-30 15:20:00")]), SKIMMERS, HOME)
        self.assertEqual(f["T"], [0, 10, 35, 80])
        self.assertEqual(f["A"], [0, 0, 0, 80])          # flies out at 14:00, kept by spots 10 and 25 minutes apart, flies again after 45

    def test_no_spots_means_nothing_to_play(self):
        self.assertIsNone(replay.replay_frames(self.df.iloc[0:0], SKIMMERS, HOME))
        self.assertIsNone(replay.build_replay(self.df.iloc[0:0], SKIMMERS, HOME, "DM79", "K5OHY", "Light"))

    def test_the_page_has_the_player_the_night_side_and_says_utc(self):
        html = replay.build_replay(self.df, SKIMMERS, HOME, "DM79", "K5OHY", "Light").get_root().render()
        for part in ("replay-play", "replay-slider", "replay-strip", " UTC", "grey line", "function sun(", "requestAnimationFrame",
                     "World_Dark_Gray_Base", "World_Light_Gray_Base"):              # dark first, the page's own style offered beside it
            self.assertIn(part, html)
        self.assertLess(html.index("World_Dark_Gray_Base"), html.index("World_Light_Gray_Base"))

    def test_more_than_one_day_shows_the_date_on_the_clock(self):
        two = pd.concat([self.df, spots([("W3LPL", "20m", 10, "2026-12-01 01:00:00")])])
        self.assertIn('"oneDay":false', replay.build_replay(two, SKIMMERS, HOME, "DM79", "K5OHY", "Light").get_root().render())
        self.assertIn('"oneDay":true', replay.build_replay(self.df, SKIMMERS, HOME, "DM79", "K5OHY", "Light").get_root().render())

    def test_dark_band_colours_are_lightened_for_the_dark_map_and_bright_ones_kept(self):
        self.assertEqual(replay.glow_colour("#ff0000"), "#ff0000")              # 30m red shows on dark
        self.assertEqual(replay.glow_colour("#ffa500"), "#ffa500")              # 40m orange too
        for dark in ("#093F00", "#444444", "#0000ff", "#800080"):                # 80m, 15m, 17m, 20m
            self.assertGreater(replay._lightness(replay.glow_colour(dark)), replay._lightness(dark) + 15, dark)


class OnTheSpotsPage(unittest.TestCase):
    def test_my_spots_offers_the_replay_beside_the_map(self):
        import inspect
        from views import spots_view
        source = inspect.getsource(spots_view)
        self.assertIn('["All spots", "Replay", "🎬 Video"]', source)       # the replay stays; the video is a third choice
        self.assertIn("_replay_html(spots", source)
        self.assertIn("sv.spots_video_data(spots", source)


if __name__ == "__main__":
    unittest.main()
