"""Checks of the share video's data (share_video.py), with made-up logs and spots and no network."""
import json
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import log_check as lc  # noqa: E402
import share_video as sv  # noqa: E402

HOME = (32.25, -101.5)
SKIMMERS = {"DL1SKM": (51.0, 10.0), "W1SKM": (42.0, -71.0), "JA1SKM": (35.7, 139.7)}
PLACES = pd.DataFrame({"lat": [51.0, 40.0, 35.7], "lon": [10.0, -75.0, 139.7], "source": ["center of Fed. Rep. of Germany", "FCC", "HamQTH callbook"]},
                      index=["DL1AAA", "W3AAA", "JA1AAA"])


def log_of(*records):
    return lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH>\n" + "\n".join(records) + "\n")


def rec(call, hhmm, band="20m", mode="CW", day="20261203", **fields):
    extra = "".join(f"<{k.upper()}:{len(str(v))}>{v} " for k, v in fields.items())
    return f"<CALL:{len(call)}>{call} <QSO_DATE:8>{day} <TIME_ON:4>{hhmm} <BAND:{len(band)}>{band} <MODE:{len(mode)}>{mode} {extra}<EOR>"


def spots_of(*rows):
    """RBN spots: (skimmer, band, snr, 'HH:MM', mode)."""
    return pd.DataFrame({"spotter": [r[0] for r in rows], "band": [r[1] for r in rows], "snr": [r[2] for r in rows],
                         "time": pd.to_datetime([f"2026-12-03 {r[3]}" for r in rows]), "tx_mode": [r[4] for r in rows]})


class VideoData(unittest.TestCase):

    def log(self, mode="CW"):
        return log_of(rec("W3AAA", "1400", mode=mode, my_pota_ref="US-2989", pota_ref="US-1234", state="PA", country="United States"),
                      rec("DL1AAA", "1410", band="15m", mode=mode, my_pota_ref="US-2989", country="Germany"),
                      rec("ZZ9ZZZ", "1420", mode=mode, my_pota_ref="US-2989"))           # a station that could not be placed

    def spots(self):
        return spots_of(("DL1SKM", "15m", 12, "13:50", "CW"), ("W1SKM", "20m", 20, "14:05", "CW"), ("JA1SKM", "20m", 5, "14:06", "RTTY"),
                        ("W1SKM", "20m", 18, "16:00", "CW"), ("XX1UNKNOWN", "20m", 9, "14:07", "CW"), ("DL1SKM", "15m", 7, "14:12", None))

    def test_contacts_and_cw_spots_of_the_session(self):
        d = sv.video_data(self.log(), self.spots(), PLACES, SKIMMERS, HOME, "K5OHY")
        self.assertEqual([q[1] for q in d["qsos"]], ["W3AAA", "DL1AAA"])            # the station with no place is left out
        self.assertEqual(d["qsos"][0][5], 1)                                         # park to park
        self.assertEqual(d["qsos"][1][7], "center of Fed. Rep. of Germany")          # the page says "about" for a country's centre
        # the RTTY spot, the spot hours after the last contact and the skimmer with no place are left out; a spot with no mode counts as CW
        self.assertEqual([(r[1], r[3]) for r in d["spots"]], [("DL1SKM", 12), ("W1SKM", 20), ("DL1SKM", 7)])
        self.assertEqual(d["start"], "2026-12-03T13:50:00Z")                         # a CQ spotted before the first contact starts the video
        self.assertEqual(d["spots"][0][0], 0)
        self.assertEqual(sorted(d["places"]), ["DL1SKM", "W1SKM"])
        self.assertEqual((d["ref"], d["grid"], d["modes"], d["file"]), ("POTA US-2989", "DM92gg", ["CW"], "K5OHY"))
        self.assertEqual(d["bands"], ["20m", "15m"])

    def test_no_rbn_without_cw(self):
        d = sv.video_data(self.log(mode="SSB"), self.spots(), PLACES, SKIMMERS, HOME, "K5OHY")
        self.assertEqual((d["spots"], d["places"], d["modes"]), ([], {}, ["SSB"]))
        self.assertEqual(len(d["qsos"]), 2)

    def test_no_spots_at_all(self):
        d = sv.video_data(self.log(), None, PLACES, SKIMMERS, HOME, "K5OHY/P")
        self.assertEqual((d["spots"], d["file"]), ([], "K5OHY-P"))

    def test_nothing_placed_is_no_video(self):
        self.assertIsNone(sv.video_data(log_of(rec("ZZ9ZZZ", "1400")), self.spots(), PLACES, SKIMMERS, HOME, "K5OHY"))

    def test_the_busiest_stretch_of_two(self):
        log = log_of(rec("W3AAA", "0100", day="20261202"), rec("W3AAA", "1400"), rec("DL1AAA", "1410", band="15m"), rec("JA1AAA", "1430"))
        first, last, parts = sv.busiest_stretch(log)
        self.assertEqual((first, last, parts), (pd.Timestamp("2026-12-03 14:00"), pd.Timestamp("2026-12-03 14:30"), 2))
        d = sv.video_data(log, None, PLACES, SKIMMERS, HOME, "K5OHY", units="km", grid="DM92", stretch=1)
        self.assertEqual(([q[1] for q in d["qsos"]], d["units"], d["grid"], d["ref"]), (["W3AAA", "DL1AAA", "JA1AAA"], "km", "DM92", ""))
        self.assertEqual((d["segs"], d["dates"]), ([[0, 0]], "3 Dec 2026"))

    def test_two_days_play_one_after_the_other_with_the_hours_between_cut(self):
        log = log_of(rec("W3AAA", "2300", day="20261202"), rec("DL1AAA", "2330", day="20261202", band="15m"),
                     rec("W3AAA", "1400"), rec("JA1AAA", "1430"))
        self.assertEqual(sv.stretch_labels(log), ["02 Dec 23:00–23:30 UTC · 2 QSOs", "03 Dec 14:00–14:30 UTC · 2 QSOs"])
        d = sv.video_data(log, self.spots(), PLACES, SKIMMERS, HOME, "K5OHY")
        self.assertEqual([q[1] for q in d["qsos"]], ["W3AAA", "DL1AAA", "W3AAA", "JA1AAA"])
        self.assertEqual(d["start"], "2026-12-02T23:00:00Z")
        # day 1 is 23:00–23:30 (30 min), then CUT_MIN; day 2 starts at 13:50 (a CQ spotted before the first contact), 14h50m after the start
        self.assertEqual(d["segs"], [[0, 0], [30 + sv.CUT_MIN, 890]])
        self.assertEqual([q[0] for q in d["qsos"]], [0, 30, 33 + 10, 33 + 40])
        self.assertEqual(d["spots"][0][:2], [33, "DL1SKM"])                    # the 13:50 CQ opens day 2
        self.assertEqual(d["dates"], "2–3 Dec 2026")
        one = sv.video_data(log, self.spots(), PLACES, SKIMMERS, HOME, "K5OHY", stretch=0)
        self.assertEqual(([q[1] for q in one["qsos"]], one["spots"], one["dates"]), (["W3AAA", "DL1AAA"], [], "2 Dec 2026"))
        page = sv.video_page(d)
        self.assertIn("const realMs", page)                                    # the clock and the night side keep real time through the cut
        self.assertIn("the hours between are cut", page)

    def test_the_dates_a_video_covers(self):
        import datetime as dt
        day = dt.date
        self.assertEqual(sv._span_text({day(2026, 11, 30), day(2026, 12, 1)}), "30 Nov – 1 Dec 2026")
        self.assertEqual(sv._span_text({day(2026, 12, 31), day(2027, 1, 1)}), "31 Dec 2026 – 1 Jan 2027")

    def test_the_page_carries_the_data(self):
        d = sv.video_data(self.log(), self.spots(), PLACES, SKIMMERS, HOME, "K5OHY")
        page = sv.video_page(dict(d, antenna="</script> EFHW"))
        self.assertNotIn("__DATA__", page)
        self.assertNotIn("</script> EFHW", page)                                     # text from the page cannot end the script early
        start = page.index("window.REPLAY = ") + len("window.REPLAY = ")
        self.assertEqual(json.loads(page[start:page.index(";</script>", start)])["qsos"], d["qsos"])
        self.assertIn("new VideoEncoder", page)                                  # Save video encodes frame by frame and writes its own MP4,
        self.assertIn('box("moov"', page)                                        # with the length in the header (the YouTube app needs it)

    def test_side_by_side_plays_contacts_and_rbn_under_one_clock_and_one_camera(self):
        page = sv.video_page(sv.video_data(self.log(), self.spots(), PLACES, SKIMMERS, HOME, "K5OHY"))
        self.assertIn('<option value="both">Side by side (contacts + RBN)</option>', page)
        self.assertIn('<button id="picB">Save side-by-side picture</button>', page)
        self.assertIn("for (const L of LANES) { laneLoad(L); tickLane(dt, cut); laneSave(L); }", page)     # one clock, each map its own paths and counts
        self.assertIn("plan = makePlan(...P, UNION.ev, UNION.near, UNION.wd)", page)                       # one camera, framed on both maps' stations
        self.assertIn("for (const L of LANES) { laneLoad(L); pickStops(len, rate, 0.5); laneSave(L); }", page)   # half the stops each: both slow the one day
        self.assertIn("const labelsOn = () => !BOTH && ", page)                                             # no cards: two maps are enough to read
        self.assertIn('for (const v of ["rbn", "both"]) $("show")', page)                                   # no RBN, no side by side
        self.assertIn('$("picB").remove(); $("picR").textContent = "Save map picture"', page)               # My spots: no log to set beside them
        self.assertIn('BOTH ? "worked-heard"', page)                                                         # the file says what it is
        self.assertIn("`${ppSeen.size} P2P`", page)                                                          # park to park: the park mark and "P2P"
        self.assertNotIn("park to park` : \"\")", page)


class SpotsVideoData(unittest.TestCase):
    """My spots: the video of the spots alone, with no log."""

    def test_a_station_stays_lit_until_a_pause(self):
        sp = spots_of(("W1SKM", "20m", 10, "14:00", "CW"), ("W1SKM", "20m", 14, "14:40", "CW"), ("W1SKM", "20m", 8, "15:20", "CW"),
                      ("W1SKM", "20m", 9, "16:30", "CW"),                  # 70 minutes quiet: a new path
                      ("W1SKM", "15m", 6, "14:05", "CW"), ("XX1UNKNOWN", "20m", 9, "14:07", "CW"))
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY")
        self.assertEqual(d["spots"], [[0, "W1SKM", "20m", 14, 80], [5, "W1SKM", "15m", 6, 5], [150, "W1SKM", "20m", 9, 150]])
        self.assertEqual(d["hits"], {"20m": [0, 40, 80, 150], "15m": [5]})                # every placed spot is counted
        self.assertEqual((d["qsos"], d["kind"], d["modes"], d["ref"], d["first"], d["last"]), ([], "RBN", ["CW"], "", "14:00", "16:30"))
        self.assertEqual(sorted(d["places"]), ["W1SKM"])

    def test_the_busiest_stretch_and_day(self):
        sp = spots_of(("W1SKM", "20m", 10, "02:00", "CW"), ("DL1SKM", "20m", 10, "14:00", "CW"), ("DL1SKM", "20m", 12, "14:02", "CW"))
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY")
        self.assertEqual((d["first"], d["last"], len(d["spots"])), ("14:00", "14:02", 1))       # the morning spot is hours away: left out
        days = pd.Series(pd.to_datetime(["2026-12-02 23:00", "2026-12-03 01:00", "2026-12-03 02:00", "2026-12-03 03:00"]))
        self.assertEqual(sv.busiest_spots(days), (pd.Timestamp("2026-12-02 23:00"), pd.Timestamp("2026-12-03 03:00")))
        week = pd.Series(pd.date_range("2026-12-01", "2026-12-04", freq="2h").append(pd.date_range("2026-12-02 12:00", periods=5, freq="10min")))
        self.assertEqual(sv.busiest_spots(week), (pd.Timestamp("2026-12-02 00:00"), pd.Timestamp("2026-12-03 22:00")))  # more than two days: its busiest two in a row
        weekend = pd.Series(pd.date_range("2026-11-28 00:00", "2026-11-29 23:59", freq="1min"))           # CQ WW CW: 48 hours, no pause
        self.assertEqual(sv.busiest_spots(weekend), (pd.Timestamp("2026-11-28 00:00"), pd.Timestamp("2026-11-29 23:59")))   # played whole, both days

    def test_wspr(self):
        sp = spots_of(("K1RX", "30m", -21, "10:00", None), ("K1RX", "30m", -15, "10:30", None))
        d = sv.spots_video_data(sp, {"K1RX": (42.0, -72.0)}, HOME, "WB0RLJ", kind="WSPR", units="km")
        self.assertEqual((d["kind"], d["modes"], d["units"], d["snrLow"], len(d["dots"])), ("WSPR", ["WSPR"], "km", -15, 1))      # a row keeps its best SNR
        self.assertEqual(d["spots"], [[0, "K1RX", "30m", -15, 30]])

    def test_nothing_to_play(self):
        self.assertIsNone(sv.spots_video_data(spots_of(("XX1UNKNOWN", "20m", 9, "14:07", "CW")), SKIMMERS, HOME, "K5OHY"))
        self.assertIsNone(sv.spots_video_data(spots_of(), SKIMMERS, HOME, "K5OHY"))

    def test_the_page_carries_the_counts(self):
        d = sv.spots_video_data(spots_of(("W1SKM", "20m", 10, "14:00", "CW")), SKIMMERS, HOME, "K5OHY")
        page = sv.video_page(d)
        start = page.index("window.REPLAY = ") + len("window.REPLAY = ")
        self.assertEqual(json.loads(page[start:page.index(";</script>", start)])["hits"], {"20m": [0]})
        self.assertIn('id="where"', page)                    # the park or place line, typed in, for a video with no log

    def test_the_day_plays_to_its_last_spot_so_the_counts_are_whole_at_the_end(self):
        # a skimmer still hearing you at the end adds spots after the last new path starts: the video must play to them (K3LR, 29 Nov: 51 spots were missing)
        sp = spots_of(("W1SKM", "20m", 10, "14:00", "CW"), ("DL1SKM", "40m", 12, "14:10", "CW"), ("W1SKM", "20m", 11, "14:30", "CW"), ("W1SKM", "20m", 9, "14:50", "CW"))
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K3LR")
        last_hit = max(m for ms in d["hits"].values() for m in ms)
        self.assertEqual(last_hit, 50)
        self.assertEqual(max(max(r[0], r[4]) for r in d["spots"]), last_hit)       # the rows' last minute reaches the last spot
        self.assertEqual(max(r[0] for r in d["spots"]), 10)                         # where the old end (the last new path) stopped
        page = sv.video_page(d)
        self.assertIn("EV.reduce((a, e) => Math.max(a, e.m, e.end), 0)", page)      # the video's last minute takes the rows' ends

    def test_skimmers_are_counted_as_they_hear_you_and_the_title_says_whose_spots(self):
        page = sv.video_page(sv.spots_video_data(spots_of(("W1SKM", "20m", 10, "14:00", "CW")), SKIMMERS, HOME, "K3LR"))
        self.assertIn("${upTo(SKIM_FIRST, minute)} ${NOUN}", page)                  # not when the path finishes drawing: no "0 skimmers · 514 spots"
        self.assertIn("Where ${D.call} was heard", page)                            # My spots can be anyone's call: no "Who heard my CW"
        self.assertIn("OUTRO = Math.min(9, 2 + len * 0.11)", page)                  # a longer closing card in a longer video

    def test_a_still_video_is_not_drawn_over_and_over(self):
        page = sv.video_page(sv.spots_video_data(spots_of(("W1SKM", "20m", 10, "14:00", "CW")), SKIMMERS, HOME, "K3LR"))
        loop = page[page.index("function frame(t)"):page.index("requestAnimationFrame(frame);", page.index("function frame(t)"))]
        self.assertIn("(was || dirty) && onScreen", loop)                       # only while it plays, after a change, and only on screen
        self.assertNotIn("ctx.filter", page)                                     # the tiles are brightened once (bake), not the whole map every frame
        self.assertIn("t.onload = wake", page)                                   # a tile arriving draws the map again
        self.assertIn("IntersectionObserver", page)

    def test_a_path_over_the_pole_runs_off_the_top_of_the_map_instead_of_along_it(self):
        page = sv.video_page(sv.spots_video_data(spots_of(("JA1SKM", "20m", 10, "14:00", "CW")), SKIMMERS, (40.3, -80.0), "K3LR"))
        self.assertIn("scr(q[j][0], q[j][1], POLE_LIM)", page)
        self.assertIn("ctx.save(); mapClip();", page)

    def test_labels_go_to_records_and_can_be_switched_off(self):
        d = sv.spots_video_data(spots_of(("W1SKM", "20m", 10, "14:00", "CW"), ("JA1SKM", "20m", 9, "14:10", "CW")), SKIMMERS, (40.3, -80.0), "K3LR")
        self.assertEqual((d["conts"].get("Japan"), d["homeCont"]), ("AS", "NA"))      # first in Asia, from a station in North America
        page = sv.video_page(d)
        self.assertIn('id="labels" checked', page)                                   # Cards for big moments, on unless unticked
        self.assertIn("if (labelsOn() && card && ", page)                            # one card at a time, in its strip
        self.assertIn("if (labelsOn()) { box.h -= sh", page)                         # with the cards on, the map is framed above their strip
        self.assertIn("`first in ${CONT_NAMES[ct] || ct}`", page)
        self.assertIn('"farthest so far"', page)
        self.assertNotIn("else if (dx && isNew && !moment && !callouts.length)", page)  # no label for whichever DX station came next

    def test_every_dx_spot_is_sent_so_repeats_and_new_bands_show(self):
        # ZL4YL on 10 Dec: five spots on 15m, then one on 12m. The rows join them; the beats keep each one, for the ring and the count
        sp = spots_of(("JA1SKM", "15m", 22, "14:00", "CW"), ("JA1SKM", "15m", 14, "14:11", "CW"), ("JA1SKM", "15m", 18, "14:22", "CW"),
                      ("JA1SKM", "12m", 6, "14:55", "CW"), ("W1SKM", "15m", 20, "14:01", "CW"), ("W1SKM", "15m", 21, "14:02", "CW"))
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY")
        self.assertEqual([r[1:3] for r in d["spots"]], [["JA1SKM", "15m"], ["W1SKM", "15m"], ["JA1SKM", "12m"]])
        self.assertEqual(d["beats"], [[0, "JA1SKM", "15m"], [11, "JA1SKM", "15m"], [22, "JA1SKM", "15m"], [55, "JA1SKM", "12m"]])   # DX only
        page = sv.video_page(d)
        self.assertIn('`${q ? "worked on" : "heard me on"} ${nb} bands`', page)     # a new band is a moment of its own
        self.assertIn("pulses.set(call, { at: clock, band })", page)               # a repeat rings the dot
        self.assertIn("bandChips(ft, cx", page)                                     # the closing card keeps the farthest station's bands
        self.assertIn("if (room(STORY.has(c), x, y, (12 + bt.size * RING_GAP) * U)) bandRings(c, bt, a, 12)", page)           # the end map: a ring per band round a DX station's dot
        self.assertIn("if (t.size > 1) bandRings(c, t, a, 17, 5)", page)               # and while it plays, the bands heard so far
        self.assertIn("const nb = isNew || begun.has(key) ? 0 : NEWBAND.get(key) || 0", page)     # a new band is news once, not again after a quiet hour
        self.assertIn("PLACE = placeMilestone();", page)                              # one place milestone a video ("Canary Islands · 2 receivers · 5 bands")
        self.assertIn("if (!tall && !endSpot) endSpot = endCorner(cw, ch);", page)   # square and wide: the closing card where it covers least
        self.assertIn("  MOMENT = Math.min(4.2, 1.8 + len * 0.055);", page)        # a stop is shorter in a short video
        self.assertIn("if (extra >= COUNTS_MAX) return false", page)                        # counts only where there is room, at most a few at once
        self.assertIn('<option value="std" selected>Standard</option>', page)       # Map detail: Clean, Standard, Full
        wspr = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY", kind="WSPR")
        self.assertEqual(wspr["beats"], [])                                         # WSPR repeats every two minutes: no rings

    def test_two_days_say_their_dates_and_the_ending_says_both_days(self):
        times = pd.date_range("2026-12-03 14:00", "2026-12-04 02:00", freq="30min")                       # heard steadily across midnight
        sp = pd.DataFrame({"spotter": "W1SKM", "band": "20m", "snr": 10, "time": times, "tx_mode": "CW"})
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K3LR")
        self.assertEqual((d["dates"], d["first"], d["last"]), ("3–4 Dec 2026", "14:00", "02:00"))
        self.assertIn("manyDays() ? `${dayShort(EV[0].m)}", sv.video_page(d))


class SpotsOutings(unittest.TestCase):
    """My spots, a week loaded: a choice of each outing, or all of them with the hours between cut out."""

    @staticmethod
    def week():
        rows = [("W1SKM", "20m", 10, "2026-12-05 21:00"), ("W1SKM", "20m", 12, "2026-12-05 21:20"),                 # outing 1: 2 spots
                ("DL1SKM", "20m", 9, "2026-12-08 14:00"), ("DL1SKM", "20m", 11, "2026-12-08 14:30"), ("W1SKM", "15m", 8, "2026-12-08 15:00"),
                ("JA1SKM", "20m", 7, "2026-12-10 17:00")]                                                             # outing 3: 1 spot
        return pd.DataFrame({"spotter": [r[0] for r in rows], "band": [r[1] for r in rows], "snr": [r[2] for r in rows],
                             "time": pd.to_datetime([r[3] for r in rows]), "tx_mode": "CW"})

    def test_each_outing_is_named_and_the_busiest_is_picked(self):
        sp = self.week()
        self.assertEqual(sv.outing_labels(sp["time"]), ["05 Dec 21:00–21:20 UTC · 2 spots", "08 Dec 14:00–15:00 UTC · 3 spots",
                                                        "10 Dec 17:00–17:00 UTC · 1 spot"])
        self.assertEqual(sv.busiest_outing(sp["time"]), 1)
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY")                                     # opens on the busiest, as before
        self.assertEqual((d["dates"], d["first"], d["last"], d["outings"], d["segs"]), ("8 Dec 2026", "14:00", "15:00", 1, [[0.0, 0.0]]))
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY", outing=0)                           # or any other
        self.assertEqual((d["dates"], d["first"], d["last"], sorted(d["places"])), ("5 Dec 2026", "21:00", "21:20", ["W1SKM"]))

    def test_all_outings_play_one_after_another_with_the_hours_between_cut(self):
        d = sv.spots_video_data(self.week(), SKIMMERS, HOME, "K5OHY", outing="all")
        self.assertEqual((d["dates"], d["first"], d["last"], d["outings"]), ("5–10 Dec 2026", "21:00", "17:00", 3))
        # outing 1 runs 20 min, then CUT_MIN; outing 2 (60 min) starts at video minute 23 and its real start is 2.7 days on
        self.assertEqual(d["segs"], [[0.0, 0.0], [23.0, 3900.0], [86.0, 6960.0]])
        self.assertEqual(d["hits"], {"20m": [0, 20, 23, 53, 86], "15m": [83]})
        self.assertEqual(sorted(r[0] for r in d["spots"]), [0, 23, 83, 86])

    def test_a_station_heard_in_two_outings_gets_a_path_in_each(self):
        sp = pd.DataFrame({"spotter": "W1SKM", "band": "20m", "snr": 10, "tx_mode": "CW",
                           "time": pd.to_datetime(["2026-12-05 21:00", "2026-12-05 21:10", "2026-12-06 03:00"])})   # 6 h apart: two outings
        d = sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY", outing="all")
        self.assertEqual(d["spots"], [[0.0, "W1SKM", "20m", 10, 10.0], [13.0, "W1SKM", "20m", 10, 13.0]])         # not one path across the cut

    def test_one_outing_has_no_choice(self):
        sp = spots_of(("W1SKM", "20m", 10, "14:00", "CW"), ("W1SKM", "20m", 12, "15:00", "CW"))
        self.assertEqual(len(sv.outing_labels(sp["time"])), 1)
        self.assertEqual(sv.spots_video_data(sp, SKIMMERS, HOME, "K5OHY")["outings"], 1)


if __name__ == "__main__":
    unittest.main()
