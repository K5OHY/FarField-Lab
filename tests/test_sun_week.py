"""The "Sun · last 7 days" line on the Band conditions page, and a fast solar wind stream named as what NASA links a storm to (also on the Log page)."""
import unittest
from datetime import timedelta
from unittest import mock

import pandas as pd

import donki
import log_space_html as lh
import log_story as st
import sun_week as sun

T = pd.Timestamp
NOW = T("2026-12-25 01:20")
STREAM = "2026-12-23T14:59:00-HSS-001"
CME = "2026-12-21T09:00:00-CME-001"


def kp(**high):
    """Kp 1 every three hours of the week up to NOW, but for the steps named ('24_03': 5.33)."""
    out, t = [], T("2026-12-19")
    while t <= NOW:
        out.append((t, high.get(f"{t:%d_%H}", 1.0)))
        t += timedelta(hours=3)
    return out


STORM = {"24_03": 5.33, "24_06": 5.0, "24_15": 5.0, "24_18": 5.0}
FLUX = [(T("2026-12-19") + timedelta(days=k), v) for k, v in enumerate((83.9, 82.1, 84.4, 87.4, 87.9, 92.0))]


def nasa(*linked, cmes=(), storms_ok=True):
    return {"storms": [{"id": "g", "start": T("2026-12-24 03:00"), "kp": [], "max_kp": 5.67, "max_time": None, "linked": list(linked)}], "cmes": list(cmes),
            "storms_ok": storms_ok, "cmes_ok": True, "complete": True, "own_key": True}


def ejection(speed=812.0):
    return {"id": CME, "start": T("2026-12-21 09:00"), "speed": speed, "source": "", "region": None, "note": "", "linked": [], "arrivals": []}


def words(f):
    return [" · ".join(sun.storm_line(s, f)) for s in f["storms"]]


class TheWeek(unittest.TestCase):
    def test_the_week_is_today_and_the_six_days_before(self):
        self.assertEqual(sun.window(NOW), (T("2026-12-19"), T("2026-12-26")))

    def test_a_storm_from_a_fast_wind_stream_is_told_in_one_line(self):
        f = sun.facts({"kp": kp(**STORM), "flux": FLUX, "flares": [(T("2026-12-20 10:00"), "C2.0")]}, nasa(STREAM), NOW)
        self.assertEqual(words(f), ["G1 storm (minor) · 24 Dec 03–21Z · Kp up to 5.3 · NASA links it to a fast solar wind stream"])
        self.assertEqual([c for c, _ in sun.chips(f)], ["G1 storm · 24 Dec", "Flux 84 → 92 ↑", "No M or X flares"])
        html = sun.week_html(f)
        later = sun.facts({"kp": kp(), "flux": FLUX + [(T("2026-12-26"), 200.0)], "flares": []}, None, NOW)
        self.assertEqual(later["flux"], FLUX)                                                    # a day after the week is not part of it
        self.assertIn("none · 1 smaller (C and below)", html)
        self.assertNotIn("<svg", html)                                                          # st.html would take it out without a word
        self.assertIn('<details class="s7"><summary>', html)                                     # closed until it is opened

    def test_the_cause_is_only_what_nasa_lists(self):
        def cause(found):
            f = sun.facts({"kp": kp(**STORM), "flux": FLUX, "flares": []}, found, NOW)
            return sun.cause(f["storms"][0], f)
        self.assertEqual(cause(None), "cause: NASA could not be read")
        self.assertEqual(cause(nasa(storms_ok=False)), "cause: NASA could not be read")
        self.assertEqual(cause(dict(nasa(), storms=[])), "NASA lists no cause yet")
        self.assertEqual(cause(nasa("2026-12-24T01:45:00-MPC-001")), "NASA lists no cause yet")
        self.assertEqual(cause(nasa(CME, cmes=[ejection()])), "NASA links it to a solar eruption (CME), 812 km/s")
        two = nasa(CME, "b-CME-2", cmes=[ejection(), dict(ejection(1330.0), id="b-CME-2")])
        self.assertEqual(cause(two), "NASA links it to 2 solar eruptions (CMEs), fastest 1,330 km/s")
        self.assertEqual(cause(nasa(CME)), "NASA links it to a solar eruption (CME)")               # linked, but the list of eruptions could not be read
        self.assertEqual(cause(nasa(CME, STREAM, cmes=[ejection()])), "NASA links it to a solar eruption (CME), 812 km/s and a fast solar wind stream")

    def test_a_storm_still_going_says_since(self):
        f = sun.facts({"kp": kp(**{"24_21": 5.0, "25_00": 6.33}), "flux": [], "flares": []}, nasa(), NOW)
        self.assertTrue(words(f)[0].startswith("G2 storm (moderate) · since 24 Dec 21Z · Kp up to 6.3"))
        self.assertEqual(sun.chips(f)[0], ("G2 storm · now", "bad"))
        over = sun.facts({"kp": kp(**{"23_21": 5.0, "24_00": 5.0}), "flux": [], "flares": []}, nasa(), NOW)
        self.assertIn("23 Dec 21Z – 24 Dec 03Z", words(over)[0])
        midnight = sun.facts({"kp": kp(**{"22_18": 5.0, "22_21": 5.0}), "flux": [], "flares": []}, nasa(), NOW)
        self.assertIn("22 Dec 18–24Z", words(midnight)[0])

    def test_a_quiet_week_and_flares(self):
        quiet = sun.facts({"kp": kp(**{"21_12": 4.33}), "flux": FLUX[:2], "flares": [(T("2026-12-22 08:00"), "M2.1"), (T("2026-12-23 11:30"), "X1.4")]}, None, NOW)
        self.assertEqual(sun.chips(quiet), [("No storm · Kp ≤ 4.3", ""), ("Flux 84 → 82", ""), ("2 M/X flares · top X1.4, 23 Dec", "bad")])
        self.assertNotIn("NASA", sun.week_html(quiet))
        one = sun.facts({"kp": kp(), "flux": FLUX, "flares": [(T("2026-12-22 08:00"), "M2.1")]}, None, NOW)
        self.assertEqual(sun.chips(one)[-1], ("M2.1 flare · 22 Dec", "warn"))

    def test_what_could_not_be_read_is_said_and_never_filled_in(self):
        f = sun.facts({"kp": kp(), "flux": None, "flares": None}, None, NOW)
        self.assertEqual([c for c, _ in sun.chips(f)], ["No storm · Kp ≤ 1"])                      # nothing is said about flares or flux
        self.assertEqual(sun.week_html(f).count("could not be read"), 2)
        self.assertIsNone(sun.facts({"kp": None, "flux": FLUX, "flares": []}, None, NOW))
        self.assertEqual(sun.week_html(None), "")

    def test_nasa_is_asked_only_when_there_was_a_storm(self):
        with mock.patch.object(donki, "events", return_value=nasa(STREAM)) as asked:
            with mock.patch.object(sun.sw, "history", return_value={"kp": kp(), "flux": FLUX, "flares": []}):
                self.assertEqual(sun.read(NOW)["storms"], [])
            asked.assert_not_called()
            with mock.patch.object(sun.sw, "history", return_value={"kp": kp(**STORM), "flux": FLUX, "flares": []}):
                self.assertEqual(len(sun.read(NOW)["storms"]), 1)
            asked.assert_called_once()
        with mock.patch.object(sun.sw, "history", return_value={"kp": None, "flux": None, "flares": None}):
            self.assertIsNone(sun.read(NOW))


class TheEruptions(unittest.TestCase):
    SHOCK, AWAY = "2026-12-23T18:00:00-IPS-001", "2026-12-23T02:00:00-IPS-001"

    def hit(self, linked, storm_links=(), shocks=None):
        found = dict(nasa(CME, *storm_links, cmes=[dict(ejection(), linked=list(linked))]), shocks=shocks)
        return sun.facts({"kp": kp(**STORM), "flux": FLUX, "flares": []}, found, NOW)["storms"][0]["cmes"][0]["hit"]

    def test_an_eruption_hits_when_nasas_own_link_says_and_only_at_earth(self):
        at_earth = {self.SHOCK: T("2026-12-23 18:00")}
        self.assertEqual(self.hit([self.AWAY, self.SHOCK], shocks=at_earth), T("2026-12-23 18:00"))       # the earlier one reached another spacecraft
        self.assertIsNone(self.hit([self.AWAY], shocks=at_earth))
        self.assertIsNone(self.hit([], [self.SHOCK], at_earth))                                          # the storm's shock is not put on an eruption NASA does not link it to
        self.assertEqual(self.hit([self.AWAY, self.SHOCK], [self.SHOCK]), T("2026-12-23 18:00"))          # the list of shocks was not read: only one linked to both counts
        self.assertIsNone(self.hit([self.AWAY], [self.SHOCK]))
        self.assertIsNone(self.hit(["2026-12-20T00:00:00-IPS-001"], shocks={"2026-12-20T00:00:00-IPS-001": T("2026-12-20")}))    # before it left the Sun

    def test_the_row_is_drawn_only_when_nasa_links_an_eruption(self):
        week = {"kp": kp(**STORM), "flux": FLUX, "flares": []}
        cme = dict(ejection(), linked=[self.SHOCK])
        html = sun.week_html(sun.facts(week, dict(nasa(CME, cmes=[cme]), shocks={self.SHOCK: T("2026-12-23 18:00")}), NOW))
        for part in ("<b>CMEs</b>", "hits Earth 18:00Z", "812 km/s", "reached Earth 23 Dec 18:00Z, 57 h later", "◆ = CME leaves the Sun · dashed = hits Earth", "line = now"):
            self.assertIn(part, html)
        self.assertEqual(html.count('class="s7-im"'), 4)                                                  # the impact runs through all four rows
        no_hit = sun.week_html(sun.facts(week, dict(nasa(CME, cmes=[ejection()]), shocks={}), NOW))
        self.assertIn('class="s7-cm"', no_hit)
        self.assertNotIn('class="s7-ar"', no_hit)
        self.assertNotIn("dashed = hits Earth", no_hit)
        self.assertNotIn("<b>CMEs</b>", sun.week_html(sun.facts(week, nasa(STREAM), NOW)))
        early = sun.week_html(sun.facts(week, dict(nasa(CME, cmes=[dict(cme, start=T("2026-12-18 09:00"))]), shocks={self.SHOCK: T("2026-12-23 18:00")}), NOW))
        self.assertEqual((early.count('class="s7-cm"'), early.count('class="s7-ar"')), (0, 1))            # it left before the week: an arrow, no diamond

    def test_shocks_are_read_only_where_they_reached_earth(self):
        raw = [{"activityID": self.AWAY, "location": "STEREO A", "eventTime": "2026-12-23T02:00Z"}, {"activityID": self.SHOCK, "location": "Earth", "eventTime": "2026-12-23T18:00Z"}]
        self.assertEqual(donki.parse_shocks(raw), {self.SHOCK: T("2026-12-23 18:00")})
        self.assertEqual(donki.parse_shocks(None), {})


class TheWorstStorms(unittest.TestCase):
    def test_every_saved_storm_is_whole(self):
        storms = sun.worst_storms()
        self.assertGreaterEqual(len(storms), 9)
        self.assertEqual((storms[0]["start"], storms[0]["label"]), (T("2024-05-10 15:00"), "10 May 2024 · Kp 9"))
        self.assertEqual(len({s["label"] for s in storms}), len(storms))
        peaks = [round(s["peak_kp"], 1) for s in storms]
        self.assertEqual(peaks, sorted(peaks, reverse=True))
        for s in storms:
            f = sun.storm_facts(s)
            self.assertEqual(len(f["storms"]), 1, s["label"])
            storm, html = f["storms"][0], sun.storm_html(s)
            self.assertGreaterEqual(storm["peak_kp"], 8, s["label"])
            self.assertTrue(f["start"] <= storm["start"] and storm["end"] <= f["end"], s["label"])
            self.assertEqual((len(f["kp"]), len(f["flux"])), (56, 7), s["label"])                         # every three hours and every day of the seven
            self.assertIn("NASA links it to", html)
            self.assertTrue(storm["cmes"] and all(c["hit"] is not None for c in storm["cmes"]), s["label"])
            self.assertIn("hits Earth", html)
            self.assertNotIn("could not be read", html)
            self.assertNotIn("line = now", html)

    def test_the_big_one_has_two_arrivals(self):
        html = sun.storm_html(sun.worst_storms()[0])
        self.assertIn("hits Earth 16:36Z", html)
        self.assertIn("hits Earth 09:30Z", html)

    def test_no_file_no_storms(self):
        sun.worst_storms.cache_clear()
        self.addCleanup(sun.worst_storms.cache_clear)
        with mock.patch.object(sun, "STORMS_FILE", sun.STORMS_FILE.with_name("nothing.gz")):
            self.assertEqual(sun.worst_storms(), [])


class ThePage(unittest.TestCase):
    def test_a_week_that_could_not_be_read_is_asked_for_again(self):
        from views import conditions_view as cv
        cv._sun_week_read.clear()
        self.addCleanup(cv._sun_week_read.clear)
        week = {"kp": "the week"}
        with mock.patch.object(sun, "read", side_effect=[None, week, AssertionError("asked again")]):
            self.assertIsNone(cv._sun_week())
            self.assertEqual(cv._sun_week(), week)                       # the failure was not remembered
            self.assertEqual(cv._sun_week(), week)                       # the answer is, for 15 minutes


class TheLogPage(unittest.TestCase):
    def story(self, found):
        log = pd.DataFrame({"time": [T("2026-12-23 19:00"), T("2026-12-23 20:00")], "band": "20m", "call": "K1ABC"})
        return st.build(log, {"kp": kp(**STORM), "flares": []}, found)

    def test_a_stream_is_named_as_what_nasa_links_the_storm_to(self):
        story = self.story(nasa(STREAM))
        text = " ".join(story["sentences"])
        self.assertIn("NASA's DONKI links it to a fast solar wind stream that reached Earth near 14:59 UTC on 23 Dec, and to no coronal mass ejection.", text)
        self.assertIn("links a fast solar wind stream instead", lh._story_box(story))

    def test_an_ejection_and_a_stream_are_both_named(self):
        text = " ".join(self.story(nasa(CME, STREAM, cmes=[ejection()]))["sentences"])
        self.assertIn("links it to 1 coronal mass ejection", text)
        self.assertIn("DONKI also links a fast solar wind stream that reached Earth near 14:59 UTC on 23 Dec.", text)

    def test_an_ejection_that_could_not_be_read_is_not_said_to_be_missing(self):
        text = " ".join(self.story(dict(nasa(CME, STREAM), cmes_ok=False))["sentences"])
        self.assertNotIn("to no coronal mass ejection", text)
        self.assertIn("could not be read", text)


if __name__ == "__main__":
    unittest.main()
