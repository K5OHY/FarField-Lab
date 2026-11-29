"""Numbers and words that must agree wherever the site says them: how many skimmers, what a flare overlapped, what the dashboard says about DX."""
import re
import unittest
from unittest import mock

import pandas as pd

import log_check as lc
import log_check_html as lh
import log_openings as lo
import log_reach as lr
import log_space as ls
import log_space_html as lsh
import session_report as sr

T = pd.Timestamp


def log_of(*stamps, band="20m"):
    rec = lambda i, d, hhmm, b: f"<CALL:5>W1A{i:02d} <QSO_DATE:8>{d} <TIME_ON:4>{hhmm} <BAND:{len(b)}>{b} <MODE:2>CW <EOR>"
    return lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH>\n" + "\n".join(rec(i, d, h, b) for i, (d, h, b) in enumerate(stamps)) + "\n")


class OneDefinitionOfASkimmer(unittest.TestCase):
    def spots(self):
        return pd.DataFrame({"spotter": ["W3LPL", "W3LPL-2", "W3LPL-3", "DL1AAA", "DL1AAA-1", "K9XYZ"], "band": ["20m"] * 6, "snr": [10.0] * 6,
                             "time": [T("2026-11-21 20:30")] * 6})

    def test_a_station_with_several_receivers_is_one_skimmer_on_the_log_page_and_in_the_card(self):
        spots = self.spots()
        self.assertEqual(spots["spotter"].nunique(), 6)                                   # the old count
        self.assertEqual(lr.reporter_count(spots), 3)                                     # what the findings card and the card under the maps both say now

    def test_the_session_report_counts_the_same_way(self):
        locs = {"W3LPL": (39.0, -77.0), "W3LPL-2": (39.0, -77.0), "W3LPL-3": (39.0, -77.0), "DL1AAA": (50.0, 8.0), "DL1AAA-1": (50.0, 8.0), "K9XYZ": (40.0, -88.0)}
        spots, home = self.spots(), (32.2, -101.5)
        self.assertEqual(sr.band_scorecard(spots, locs, home).loc["20m", "Receivers"], 3)
        self.assertIn("from **3 skimmers**", " ".join(sr.headline(spots, locs, home, noun="skimmer")))
        table = sr.region_table(spots, locs, home)
        self.assertEqual(int(table.loc["All bands", "Total"]), 3)
        self.assertEqual(int(sr.country_table(spots)["Receivers"].sum()), 3)

    def test_the_findings_card_says_the_same_number_as_the_card_under_the_maps(self):
        import inspect
        from views import log_view
        source = inspect.getsource(log_view._glance)
        self.assertIn("lreach.reporter_count(spots)", source)
        self.assertNotIn("spots['spotter'].nunique()", source)


class TheDashboardDoesNotContradictItself(unittest.TestCase):
    def result(self, n):
        rx = pd.DataFrame({"rx": [f"JA{i}AAA" for i in range(n)], "region": ["Asia"] * n})
        return {"receivers": rx}

    def test_reports_from_afar_with_no_solid_region_are_not_called_good(self):
        from views import conditions_view
        with mock.patch.object(conditions_view.cond, "_dx_cells", return_value=([("20m", "Asia", .5)], [], [], [("20m", "Asia", .5)])):
            label, tone, text = conditions_view._dx_badge(self.result(7), "mi", 1.6)
        self.assertEqual(label, "DX coverage: thin in each region")
        self.assertEqual(tone, "ta")
        self.assertIn("no single region has enough", text)

    def test_a_solid_region_is_called_good_and_too_few_receivers_are_thin(self):
        from views import conditions_view
        with mock.patch.object(conditions_view.cond, "_dx_cells", return_value=([], [("20m", "Asia", .8)], [("20m", "Asia", .8)], [])):
            label, tone, text = conditions_view._dx_badge(self.result(7), "mi", 1.6)
        self.assertEqual((label, tone), ("DX coverage: good", "tg"))
        self.assertIn("at least one region has enough", text)
        self.assertEqual(conditions_view._dx_badge(self.result(2), "mi", 1.6)[0], "DX coverage: very thin")


class AFlaresPeakAndIntervalAreTold(unittest.TestCase):
    """The 11 May 2024 activation: the M8.8 peaked at 15:25, between a morning on 30m (to 14:54) and an afternoon on 20m (from 19:07), but it ran from 14:46."""

    def facts(self, begin="2024-05-11 14:46", end="2024-05-11 15:52"):
        log = log_of(("20240511", "1424", "30m"), ("20240511", "1454", "30m"), ("20240511", "1907", "20m"), ("20240511", "1950", "20m"))
        peak = T("2024-05-11 15:25")
        details = {peak: {"begin": T(begin), "end": T(end), "region": "13664"}} if begin else {}
        wx = {"kp": [(T("2024-05-11 12:00"), 7.67), (T("2024-05-11 15:00"), 8.67)], "flux": [(T("2024-05-11"), 214.0)], "flares": [(peak, "M8.8")], "flare_details": details, "flare_source": "x"}
        return ls.facts(log, wx, (31.4, -100.4))

    def test_the_peak_between_sessions_and_the_interval_overlapping_one_are_both_said(self):
        f = self.facts()
        self.assertEqual((f["focus"]["bands"], f["focus"]["overlap"]), ([], ["30m"]))
        self.assertIn("An M8.8 flare peaked at 15:25 UTC, between your logged sessions; it ran from 14:46 to 15:52 UTC and overlapped your logged 30m activity.", f["headline"])
        self.assertEqual(lo.unsupported_claims(f["headline"]), [])
        html = lsh.space_html(f, {})
        self.assertIn("Peak between logged sessions", html)
        self.assertIn("Flare overlapped logged 30m activity", html)
        self.assertNotIn("Outside your logged activity", html)
        self.assertIn('class="sw-int"', html)                                                  # the whole interval is drawn faintly under the peak

    def test_a_flare_that_missed_every_session_is_still_outside_them(self):
        f = self.facts(begin="2024-05-11 15:10", end="2024-05-11 15:40")
        self.assertEqual(f["focus"]["overlap"], [])
        self.assertIn("outside your logged activity", f["headline"])
        self.assertIn("Outside your logged activity", lsh.space_html(f, {}))

    def test_a_flare_without_its_times_is_judged_by_its_peak_alone(self):
        f = self.facts(begin=None)
        self.assertEqual(f["focus"]["overlap"], [])
        self.assertIn("outside your logged activity", f["headline"])

    def test_a_peak_during_a_session_is_unchanged(self):
        log = log_of(("20240511", "1500", "15m"), ("20240511", "1530", "15m"))
        peak = T("2024-05-11 15:25")
        f = ls.facts(log, {"kp": [(T("2024-05-11 15:00"), 3.0)], "flux": [], "flares": [(peak, "X1.1")], "flare_details": {peak: {"begin": T("2024-05-11 15:10"), "end": T("2024-05-11 15:40")}}}, (31.4, -100.4))
        self.assertIn("An X1.1 flare peaked at 15:25 UTC during your logged 15m activity.", f["headline"])
        self.assertIn("During logged 15m activity", lsh.space_html(f, {}))


class TheTilesSayWhatTheyAre(unittest.TestCase):
    def test_the_flux_describes_the_sun_and_does_not_praise_it(self):
        self.assertEqual([ls.flux_label(v) for v in (60, 80, 110, 140, 180, 233)], ["Very low", "Low", "Moderate", "Elevated", "High", "Very high"])
        f = ls.facts(log_of(("20240511", "1500", "15m")), {"kp": [(T("2024-05-11 15:00"), 3.0)], "flux": [(T("2024-05-11"), 233.0)], "flares": []}, (31.4, -100.4))
        html = lsh.space_html(f, {})
        self.assertIn("Very high solar activity", html)
        self.assertNotIn("Excellent", html)

    def test_kp_is_a_peak_with_its_range_when_it_moved(self):
        log = log_of(("20240511", "1400", "20m"), ("20240511", "1900", "20m"))
        moved = ls.facts(log, {"kp": [(T("2024-05-11 12:00"), 7.67), (T("2024-05-11 18:00"), 8.67)], "flux": [], "flares": []}, (31.4, -100.4))
        self.assertIn("Peak during your session (it ranged from Kp 7.7 to 8.7).", lsh.space_html(moved, {}))
        steady = ls.facts(log, {"kp": [(T("2024-05-11 12:00"), 2.0), (T("2024-05-11 18:00"), 2.0)], "flux": [], "flares": []}, (31.4, -100.4))
        html = lsh.space_html(steady, {})
        self.assertIn("Peak during your session. A storm starts at Kp 5.", html)
        self.assertNotIn("ranged", html)


class SmallLogs(unittest.TestCase):
    def test_nobody_worked_on_more_than_one_band_is_said_once(self):
        log = log_of(("20240511", "1400", "20m"), ("20240511", "1410", "30m"))
        html = lh.followers_html(log, lc.summary(log))
        text = re.sub(r"<[^>]+>", " ", html)
        self.assertEqual(text.count("Nobody was worked on more than one band."), 1)




class ALogWithNoCwLeavesTheRbnPartsOut(unittest.TestCase):
    """RBN is compared with CW contacts: a log with none (SSB, FT8) says so once and does not draw a dead skimmer map or legend."""

    def logs(self):
        rec = lambda i, mode: f"<CALL:5>W1A{i:02d} <QSO_DATE:8>20241103 <TIME_ON:4>15{i:02d} <BAND:3>20m <MODE:{len(mode)}>{mode} <EOR>"
        build = lambda mode: lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH>" + chr(10) + chr(10).join(rec(i, mode) for i in range(5)) + chr(10))
        return build("CW"), build("SSB")

    def test_the_session_chart_has_no_rbn_legend_for_a_log_with_no_cw(self):
        cw, ssb = self.logs()
        self.assertIn("RBN spots below the line", lh.afternoon_html(cw, None))
        html = lh.afternoon_html(ssb, None)
        self.assertNotIn("RBN spots", html)
        self.assertIn("Your contacts, band by band", html)

    def test_the_maps_section_is_just_the_stations_worked_and_the_heat_map_is_not_folded(self):
        import inspect
        from views import log_view
        self.assertEqual(log_view.MAPS_HEADING_NO_CW, "Stations you worked")
        source = inspect.getsource(log_view._maps_section)
        self.assertIn("if not has_cw:", source)
        heat = inspect.getsource(log_view._reach_map)
        self.assertNotIn("st.expander", heat)                 # the WSPR heat map is easy to find: a box of its own, not a folded one
        self.assertIn("Heat map: where WSPR from near you was heard", heat)
        self.assertIn("Red: heard often. Blue: heard only now and then.", heat)          # said in plain words, the colours the map really uses
        self.assertNotIn("did so", heat)



class AMapOfNobodyDoesNotBreakThePage(unittest.TestCase):
    """A band with no CW contacts, looked at with 'CW contacts only' ticked (an SSB band of a mixed log), once crashed the maps: an empty table of places has a number index."""

    def test_nothing_to_place_is_an_empty_table_not_an_error(self):
        log = log_of(("20240511", "1500", "15m"), ("20240511", "1510", "15m"))
        nothing = pd.DataFrame(columns=["lat", "lon", "source", "level", "grid"])
        for shown, places in ((log.iloc[0:0], nothing), (log, nothing), (log.iloc[0:0], nothing.assign(lat=[]))):
            worked = lc.where_worked(shown, places)
            self.assertEqual(len(worked), 0)
            for column in ("call", "lat", "lon", "level", "source", "place", "s"):
                self.assertIn(column, worked.columns)


class TheSkimmerCardCountsAsTheText(unittest.TestCase):
    def test_a_station_with_several_receivers_is_one_skimmer_on_the_my_spots_card(self):
        from maps import compute_stats
        spots = pd.DataFrame({"spotter": ["W3LPL", "W3LPL-2", "DL1AAA-1", "K9XYZ"], "snr": [10.0] * 4})
        self.assertEqual(compute_stats(spots, {}, (32.0, -97.0))["skimmers"], 3)


class BandConditionsSaysOneThingAboutDx(unittest.TestCase):
    """A region with enough receivers (which makes the top card say 'DX coverage: good') is never followed by 'No solid DX yet' in the highlights."""

    def result(self):
        bands = pd.DataFrame({"Trend": ["steady", "steady"], "Status": ["Local", "Quiet"]}, index=["20m", "15m"])
        grid = lambda v: pd.DataFrame({"Asia": [v, v], "Europe": [v, v]}, index=["20m", "15m"])
        return {"regions": grid(-5.0), "regions_n": pd.DataFrame({"Asia": [8, 0], "Europe": [0, 2]}, index=["20m", "15m"]), "power_needed": grid(40.0),
                "chance": pd.DataFrame({"Asia": [0.3, 0.0], "Europe": [0.0, 1.0]}, index=["20m", "15m"]), "bands": bands,
                "dx": pd.DataFrame(columns=["rx", "region", "km", "band"]), "receivers": pd.DataFrame({"rx": [f"JA{i}AAA" for i in range(8)], "region": ["Asia"] * 8})}

    def test_a_solid_region_comes_before_the_hints(self):
        import conditions as cond
        from views import conditions_view
        result = self.result()
        cells, solid, good, hints = cond._dx_cells(result)
        self.assertEqual((len(solid), len(good), len(hints)), (1, 0, 1))                     # 20m Asia is solid but unlikely; 15m Europe is a 2-receiver hint
        self.assertEqual(conditions_view._dx_badge(result, "mi", 1.6)[0], "DX coverage: good")
        heads = [h for h, _ in cond.short_highlights(result, 5, "CW", 0)]
        self.assertNotIn("No solid DX yet", heads)
        self.assertTrue(heads[0].startswith("DX is hard at 5 W CW"), heads)
        self.assertIn("Only hints beyond that", cond.short_highlights(result, 5, "CW", 0)[0][1])
        lines = cond.headline(result, 5, "CW", 0)
        self.assertTrue(lines[0].startswith("🌍 **DX is hard at 5 W CW"), lines[0])
        self.assertTrue(any(l.startswith("Thin evidence") for l in lines))


class TheMapAndTheHighlightsPlaceAStationAlike(unittest.TestCase):
    def test_a_station_abroad_in_a_log_with_no_country_is_placed_from_the_callbook_answer(self):
        import data_sources as ds
        dx = {"JH1OCC": {"lat": 36.045185, "lon": 140.588943, "source": "home", "where": "QM06HB"},
              "HI7S": {"lat": 18.46, "lon": -69.31, "source": "area", "where": "San Pedro de Macoris"}}
        with mock.patch.object(ds, "_found", side_effect=AssertionError("looked up again")):
            places = ds.load_contact_places([("JH1OCC", "", ""), ("HI7S", "", "")], None, dx_places=dx)
        self.assertEqual(tuple(places.loc["JH1OCC", ["lat", "lon"]]), (36.5, 141.0))           # the centre of its 4 character grid, as the highlights use
        self.assertEqual(tuple(places.loc["HI7S", ["lat", "lon"]]), (18.46, -69.31))

    def test_every_example_log_puts_a_station_abroad_at_the_same_place_on_the_map_and_in_the_highlights(self):
        import frozen_data as fd
        import log_examples
        from rbn_data import maidenhead_to_latlon
        for key in [c["key"] for c in log_examples.manifest()]:
            saved = fd._lookups(key)
            if "dx_places" not in saved or "places" not in saved:
                continue
            places, dx = fd._dec(saved["places"][0][1]), fd._dec(saved["dx_places"][0][1])
            log = lc.parse_adif((fd.DIR / f"{key}.adi").read_bytes())
            log.attrs["call_places"] = dx
            where = lc.contact_places(log, maidenhead_to_latlon(log["my_grid"].iloc[0][:6])).drop_duplicates("call").set_index("call")
            for call in dx:
                if call in places.index:
                    self.assertAlmostEqual(where.at[call, "c_lat"], places.at[call, "lat"], places=2, msg=(key, call))
                    self.assertAlmostEqual(where.at[call, "c_lon"], places.at[call, "lon"], places=2, msg=(key, call))


class CompareNamesEachCountItGives(unittest.TestCase):
    def test_the_counts_note_says_what_the_settings_keep_and_what_was_paired(self):
        from views import compare_view
        an = {"reach": {"both": 189}, "shared_all": pd.DataFrame(index=range(158)), "strength": {"n": 158}, "paired": True,
              "leave_out": {"kept": 160, "total": 189}}
        text = compare_view._shared_counts_note(an, "receiver")
        self.assertIn("**189 receivers heard both sides in the comparison.**", text)
        self.assertIn("settings keep 160 of them", text)
        self.assertIn("158 of those heard both in the same pair", text)
        an["leave_out"] = None
        self.assertIn("158 of them heard both in the same pair", compare_view._shared_counts_note(an, "receiver"))


class ASummitWithNoNameIsCalledByItsReference(unittest.TestCase):
    SUMMIT = {"summitCode": "W5T/GU-018", "name": "7916", "altFt": 7916, "points": 10}

    def test_its_height_is_not_used_as_a_name(self):
        self.assertEqual(lc.place_name(self.SUMMIT, sota=True), "")
        self.assertEqual(lc.place_title("W5T/GU-018", self.SUMMIT, sota=True), "W5T/GU-018 (no name, 7,916 ft)")
        self.assertEqual(lc.place_title("W5T/GU-001", {"name": "Guadalupe Peak", "altFt": 8751}, sota=True), "W5T/GU-001 Guadalupe Peak")
        self.assertEqual(lc.place_title("US-10272", {"name": "Bush Family Home"}), "US-10272 Bush Family Home")

    def test_the_headline_and_the_card_use_the_reference(self):
        log = lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH> " + "".join(
            f"<CALL:5>W{i}AAA <QSO_DATE:8>20260331 <TIME_ON:4>18{i:02d} <BAND:3>20m <MODE:2>CW <STATION_CALLSIGN:5>K5OHY <MY_SOTA_REF:10>W5T/GU-018 <EOR> " for i in range(4)))
        acts = pd.DataFrame({"call": ["N5XX"], "date": [T("2025-05-01")], "total": [4], "cw": [0], "phone": [0], "data": [0]})
        card = lc.pota_compare(log, "W5T/GU-018", self.SUMMIT, acts, "K5OHY", None, "SOTA")
        self.assertNotIn("7916", lc.pota_headline(card)["title"])
        self.assertIn("W5T/GU-018", lc.pota_headline(card)["title"])
        self.assertIn("W5T/GU-018 (no name, 7,916 ft)", lh.pota_html(card))


class TheParkRankingsAreFolded(unittest.TestCase):
    def test_the_card_leaves_the_tables_to_their_own_box(self):
        log = lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH> " + "".join(
            f"<CALL:5>W{i}AAA <QSO_DATE:8>20261121 <TIME_ON:4>18{i:02d} <BAND:3>20m <MODE:2>CW <STATION_CALLSIGN:5>K5OHY <MY_POTA_REF:8>US-10272 <EOR> " for i in range(10)))
        acts = pd.DataFrame({"call": ["N5XX", "K5OHY"], "date": [T("2025-05-01"), T("2026-11-21")], "total": [30, 10], "cw": [30, 10], "phone": [0, 0], "data": [0, 0]})
        card = lc.pota_compare(lc.counted(log), "US-10272", {"name": "Bush Family Home"}, acts, "K5OHY")
        full, short, folded = lh.pota_html(card), lh.pota_html(card, rankings=False), lh.pota_rankings_html(card)
        for table in ("top activators", "biggest activations listed"):
            self.assertIn(table, full)
            self.assertNotIn(table, short)
            self.assertIn(table, folded)
        self.assertIn("How this park compares", short)


class SpaceWeatherOnAQuietDay(unittest.TestCase):
    def facts(self, level=None, kp=1.7):
        focus = {"class": "M2.0" if level else "B4.7", "level": level, "bands": [], "overlap": [], "light": "daylight", "peak": T("2026-11-21 19:27"), "detail": {}}
        return {"focus": focus, "flares": [(T("2026-11-21 19:27"), focus["class"])], "kp_peak": (T("2026-11-21 18:00"), kp)}

    def test_a_small_flare_gets_no_box_and_the_days_around_are_folded(self):
        import log_space_html as sh
        quiet = self.facts()
        self.assertTrue(sh.quiet_day(quiet, {"storms": [], "kp": [(T("2026-11-20"), 4.7)]}))
        self.assertEqual(sh._focus_box(quiet, {}), "")
        self.assertFalse(sh.quiet_day(self.facts(level="R1")))                                  # an M flare in the session
        self.assertIn("Flare in focus", sh._focus_box(self.facts(level="R1"), {}))
        self.assertFalse(sh.quiet_day(self.facts(kp=5.3)))                                      # a storm in the session
        self.assertFalse(sh.quiet_day(quiet, {"storms": [], "kp": [(T("2026-11-20"), 6.0)]}))   # a storm in the days around

    def test_what_it_means_takes_the_whole_width_when_there_is_no_flare_box(self):
        import log_space_html as sh
        self.assertEqual(sh._pair("", "<div>means</div>"), "<div>means</div>")
        self.assertIn('class="sw-2"', sh._pair("<div>flare</div>", "<div>means</div>"))


class ABandWithOneReceiverIsNotCalledQuiet(unittest.TestCase):
    def test_the_tile_and_the_summary_say_too_few_receivers(self):
        import conditions as cond
        import dashboard
        self.assertEqual(dashboard.state("Few", "unclear"), ("Too few receivers", "tm"))
        result = BandConditionsSaysOneThingAboutDx().result()
        result["bands"] = pd.DataFrame({"Trend": ["steady", "unclear"], "Status": ["Local", "Few"]}, index=["20m", "15m"])
        text = " ".join(cond.headline(result, 5, "CW", 0))
        self.assertIn("**too few receivers to say:** 15m", text)
        self.assertNotIn("**quiet:**", text)


if __name__ == "__main__":
    unittest.main()
