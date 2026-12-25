"""Contest logs (log_contest.py): run against S&P from N1MM's marks, the skimmers around each bar, and the 3830 claimed scores beside RBN.
Made-up logs, spots and a made-up 3830 page in the site's layout; no network."""
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import log_check as lc  # noqa: E402
import log_contest as kc  # noqa: E402

T = pd.Timestamp


def rec(call, hhmmss, run=None, freq="14.02750", band="20M", contest="CW-OPS"):
    f = {"CALL": call, "QSO_DATE": "20260923", "TIME_ON": hhmmss, "BAND": band, "MODE": "CW", "FREQ": freq, "CONTEST_ID": contest}
    if run is not None:
        f["APP_N1MM_ISRUNQSO"] = "1" if run else "0"
    return " ".join(f"<{k}:{len(v)}>{v}" for k, v in f.items()) + " <EOR>"


def log_of(*records):
    return lc.parse_adif("<ADIF_VER:5>3.1.4 <EOH>\n" + "\n".join(records) + "\n")


def spots(*rows):
    """(skimmer, band, 'HH:MM', snr[, continent])"""
    return pd.DataFrame({"spotter": [r[0] for r in rows], "band": [r[1] for r in rows], "time": [T(f"2026-09-23 {r[2]}") for r in rows],
                         "snr": [float(r[3]) for r in rows], "de_cont": [r[4] if len(r) > 4 else "NA" for r in rows], "speed": 30.0})


class TheLog(unittest.TestCase):
    def log(self):
        return log_of(rec("W1AAA", "190010", True), rec("W2AAA", "190130", True), rec("W3AAA", "190400", True), rec("W4AAA", "190600", True),
                      rec("W5AAA", "191200", False, "14.03100"), rec("W6AAA", "191400", False, "14.03300"), rec("W7AAA", "191800", True, "14.04280"))

    def test_the_log_carries_the_contest_the_run_marks_and_the_frequency(self):
        log = self.log()
        self.assertEqual(list(log["run"]), [True, True, True, True, False, False, True])
        self.assertEqual(log["freq"].iloc[0], 14.0275)
        self.assertEqual(kc.contest_name(log), "CWT")                       # N1MM's CW-OPS, by its usual name
        self.assertTrue(kc.has_run_marks(log))
        plain = log_of(rec("W1AAA", "190010", contest=""))
        self.assertEqual((kc.contest_name(plain), kc.has_run_marks(plain), kc.run_summary(plain)), ("", False, None))
        self.assertIsNone(plain["run"].iloc[0])

    def test_the_run_chart_counts_run_and_sp_and_the_skimmers_around_each_bar(self):
        heard = spots(("W3LPL-2", "20m", "19:01", 10), ("W3LPL-3", "20m", "19:03", 12),     # two receivers at W3LPL
                      ("DL1SKM", "20m", "19:07", 5, "EU"), ("K9SKM", "20m", "19:19", 8))
        t = kc.run_table(self.log(), heard)
        self.assertEqual(list(t["slot"].dt.strftime("%H:%M")), ["19:00", "19:05", "19:10", "19:15"])
        self.assertEqual(list(t["run"]), [3, 1, 0, 1])
        self.assertEqual(list(t["sp"]), [0, 0, 2, 0])
        # ±5 min: 19:00 → 18:55–19:05 (W3LPL-2, -3); 19:05 → 19:00–19:10 (W3LPL-2, -3, DL1SKM); 19:10 → DL1SKM; 19:15 → K9SKM
        self.assertEqual(list(t["skimmers"]), [2, 3, 1, 1])
        self.assertEqual(list(kc.run_table(self.log())["skimmers"]), [0, 0, 0, 0])

    def test_a_log_without_run_marks_keeps_its_best_10_minutes_and_calls_nothing_sp(self):
        log = log_of(rec("W1AAA", "190010"), rec("W2AAA", "190130"), rec("W3AAA", "190400"), rec("W4AAA", "191200"))     # a QRZ or LoTW export: no run marks
        self.assertFalse(kc.has_run_marks(log))
        self.assertIsNone(kc.run_summary(log))
        self.assertEqual(kc.best_slot(log), 3)                                # 19:00–19:10 has three
        self.assertEqual(kc.best_slot(self.log()), kc.run_summary(self.log())["best"])
        from views.log_view import _summary_card
        card = _summary_card(log, lc.summary(log), lc.worked_summary(log), lc.repeat_stations(log), "K5OHY", "", 100, contest="CWT", rbn=None)
        self.assertIn('>3</div><div class="l">QSOs in best 10 min', card)
        self.assertNotIn("run", card.split("QSOs in best")[0].split("QSOs")[-1])      # no run share without the marks
        import inspect
        from views import log_view
        self.assertIn("no run / S&amp;P marks in this log", inspect.getsource(log_view._contest_chart))

    def test_a_qrz_copy_keeps_only_the_run_marks_so_a_blank_is_sp(self):
        log = log_of(rec("W1AAA", "190010", True, contest="ARRL-10", band="10M"), rec("W2AAA", "190130", True, contest="ARRL-10", band="10M"),
                     rec("W3AAA", "191200", contest="ARRL-10", band="10M"), rec("W4AAA", "191400", contest="ARRL-10", band="10M"))
        self.assertEqual(kc.contest_name(log), "ARRL 10")                   # 3830's own name, so the history and the session list match
        self.assertIn("ARRL 10", kc.LISTS_3830)
        self.assertTrue(kc.has_run_marks(log))
        s = kc.run_summary(log)
        self.assertEqual((s["run"], s["share"]), (2, 0.5))
        t = kc.run_table(log)
        self.assertEqual((int(t["run"].sum()), int(t["sp"].sum())), (2, 2))
        mixed = log_of(rec("W1AAA", "190010", True), rec("W2AAA", "190130", False), rec("W3AAA", "191200"), rec("W4AAA", "191400"))
        self.assertFalse(kc.has_run_marks(mixed))                           # some say S&P and half are blank: not a QRZ copy, no split
        none_run = log_of(rec("W1AAA", "190010"), rec("W2AAA", "190130"))
        self.assertFalse(kc.has_run_marks(none_run))

    def test_the_summary_and_where_you_called(self):
        s = kc.run_summary(self.log())
        self.assertEqual((s["run"], s["best"]), (5, 4))
        self.assertAlmostEqual(s["share"], 5 / 7)
        self.assertEqual((s["calling"], s["hunting"]), (4.0, 3.0))           # 19:00 mostly run (4 of 4); 19:10 mostly hunting (2 S&P, 1 run)
        f = kc.run_frequencies(self.log())
        self.assertEqual([x[2] for x in f], [14027.5, 14042.8])           # the S&P contacts on other frequencies do not count
        self.assertEqual((f[0][0], f[0][1]), (T("2026-09-23 19:00:10"), T("2026-09-23 19:06:00")))


PAGE = """<html><head><title>3830 Scores Summary</title></head><body><div id="wrapper">
<div id="rightcol"><p><strong><a href="listeditions.php?arg=X">CWops Test (CWT)</a> &nbsp; 2026 &nbsp; 1900Z Sep 23 &nbsp; Claimed Scores</strong></p>
<table><tr><td>&nbsp;</td></tr>
<tr><td colspan="4"><strong><a name="Academy Single Op LP">Academy Single Op LP</a></strong></td></tr>
<tr><td class="blightgray">Call</td><td class="blightgray">OpMode</td><td class="blightgray">Remote</td><td class="blightgray">QSOs</td><td class="blightgray">Mults</td><td class="blightgray">Op Time</td><td class="blightgray">Score</td><td class="blightgray">Club</td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=a0">KA1NEW</a></td><td>&nbsp;</td><td>&nbsp;</td><td>20</td><td>20</td><td>1</td><td>400</td><td></td></tr>
<tr><td colspan="4"><strong><a name="Single Op HP">Single Op HP</a></strong></td></tr>
<tr><td class="blightgray">Call</td><td class="blightgray">OpMode</td><td class="blightgray">Remote</td><td class="blightgray">QSOs</td><td class="blightgray">Mults</td><td class="blightgray">Op Time</td><td class="blightgray">Score</td><td class="blightgray">Club</td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=a1">K3WW(@N2SR)</a></td><td>SO2R</td><td class="tctr">x</td><td>252</td><td>218</td><td>1</td><td>54,936</td><td>FRC</td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=a2">AA3B</a></td><td>SO2R</td><td>&nbsp;</td><td>226</td><td>199</td><td>1</td><td>44,974</td><td>FRC</td></tr>
<tr><td colspan="4"><strong><a name="Single Op LP">Single Op LP</a></strong></td></tr>
<tr><td class="blightgray">Call</td><td class="blightgray">OpMode</td><td class="blightgray">Remote</td><td class="blightgray">QSOs</td><td class="blightgray">Mults</td><td class="blightgray">Op Time</td><td class="blightgray">Score</td><td class="blightgray">Club</td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=b1">N4ZZ</a></td><td>SO2R</td><td>&nbsp;</td><td>165</td><td>143</td><td>1</td><td>23,595</td><td>AOCC</td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=b3">W1LOW</a></td><td>&nbsp;</td><td>&nbsp;</td><td>40</td><td>40</td><td>1</td><td>1,600</td><td></td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=b2">K5OHY</a></td><td>&nbsp;</td><td>&nbsp;</td><td>91</td><td>91</td><td>1</td><td>8,281</td><td>Midland ARC</td></tr>
<tr><td>&nbsp;</td></tr>
<tr><td colspan="4"><strong><a name="Single Op QRP">Single Op QRP</a></strong></td></tr>
<tr><td class="blightgray">Call</td><td class="blightgray">OpMode</td><td class="blightgray">Remote</td><td class="blightgray">QSOs</td><td class="blightgray">Mults</td><td class="blightgray">Op Time</td><td class="blightgray">Score</td><td class="blightgray">Club</td></tr>
<tr ><td class="nowrap"><a href="showrumor.php?arg=c1">PE2K</a></td><td>&nbsp;</td><td>&nbsp;</td><td>68</td><td>62</td><td>1</td><td>4,216</td><td></td></tr>
</table></div></div></body></html>"""


class The3830Page(unittest.TestCase):
    def test_the_classes_rows_and_title_are_read(self):
        p = kc.parse_3830(PAGE)
        self.assertEqual(p["title"], "CWops Test (CWT) 2026 1900Z Sep 23")
        self.assertEqual(list(p["classes"]), ["Academy Single Op LP", "Single Op HP", "Single Op LP", "Single Op QRP"])
        hp = p["classes"]["Single Op HP"].iloc[0]
        self.assertEqual((hp["call"], hp["station"], hp["qsos"], hp["score"], hp["op_mode"], bool(hp["remote"]), hp["club"]),
                         ("K3WW(@N2SR)", "K3WW", 252, 54936, "SO2R", True, "FRC"))
        lp = p["classes"]["Single Op LP"]
        self.assertEqual(list(lp["station"]), ["N4ZZ", "K5OHY", "W1LOW"])              # ranked by score, whatever the page's order
        self.assertEqual(list(lp["rank"]), [1, 2, 3])

    def test_your_entry_and_the_classes_beside_it(self):
        classes = kc.parse_3830(PAGE)["classes"]
        name, row = kc.find_entry(classes, "k5ohy")
        self.assertEqual((name, int(row["rank"]), int(row["score"])), ("Single Op LP", 2, 8281))
        self.assertEqual(kc.find_entry(classes, "K3WW")[0], "Single Op HP")             # the call on the air, not the operator in brackets
        self.assertEqual(kc.find_entry(classes, "N0NE"), (None, None))
        self.assertEqual(kc.sibling_classes(classes, name), ["Single Op HP", "Single Op LP", "Single Op QRP"])
        self.assertEqual(kc.sibling_classes(classes, None), ["Single Op HP", "Single Op LP", "Single Op QRP"])   # not Academy
        self.assertEqual((kc.power_of("Single Op LP"), kc.power_of("SO-QRP"), kc.power_of("Multi-Single")), ("LP", "QRP", None))

    def test_only_3830_score_lists_are_fetched(self):
        import data_sources as ds
        self.assertEqual(ds.scores_3830_url(" https://www.3830scores.com/currecscores.php?arg=Rvne7izV7n7DuU "),
                         "https://www.3830scores.com/editionscores.php?arg=Rvne7izV7n7DuU")
        for bad in ("https://example.com/editionscores.php?arg=X", "https://www.3830scores.com/showrumor.php?arg=X", "", None):
            self.assertIsNone(ds.scores_3830_url(bad))


class AgainstTheTop(unittest.TestCase):
    def mine(self):
        return spots(*[(f"SK{i}", "20m", "19:02", 10, "NA") for i in range(6)], ("DL1SKM", "20m", "19:03", 3, "EU"))

    def field(self):
        rows = [(f"SK{i}", "20m", "19:01", 18, "NA") for i in range(6)]                # 8 dB louder at the same 6 skimmers, same 5 minutes
        rows += [(f"DL{i}SKM", "20m", "19:02", 12, "EU") for i in range(12)]           # and heard by 12 in Europe
        f = spots(*rows).assign(dx="N4ZZ")
        g = spots(("SK0", "20m", "19:04", 9, "NA")).assign(dx="W1LOW")                  # one shared skimmer: too few for a dB
        return pd.concat([f, g], ignore_index=True)

    def test_a_station_against_you(self):
        s = kc.station_stats(self.field()[self.field()["dx"] == "N4ZZ"], self.mine())
        self.assertEqual((s["skimmers"], s["by_cont"], s["shared"], s["louder"]), (18, {"EU": 12, "NA": 6}, 7, 8.0))   # DL1SKM heard both too (+9 dB)
        w = kc.station_stats(self.field()[self.field()["dx"] == "W1LOW"], self.mine())
        self.assertEqual((w["shared"], w["louder"]), (1, None))
        self.assertEqual(kc.station_stats(None, self.mine())["skimmers"], 0)
        missing = spots(("K1SKM", "20m", "19:01", 5)).assign(de_cont=[None])            # RBN's NA read as missing is North America
        self.assertEqual(kc.station_stats(missing, None)["by_cont"], {"NA": 1})

    def test_the_class_table_and_the_gap(self):
        classes = kc.parse_3830(PAGE)["classes"]
        _, me = kc.find_entry(classes, "K5OHY")
        rows = kc.class_table(classes["Single Op LP"], self.field(), self.mine(), me, n=1)
        self.assertEqual([(r["station"], r["you"]) for r in rows], [("N4ZZ", False), ("K5OHY", True)])     # the top 1, then you
        self.assertEqual((rows[1]["skimmers"], rows[1]["by_cont"]), (7, {"EU": 1, "NA": 6}))
        self.assertEqual(kc.biggest_gap(rows), ("EU", 1, 12.0))
        top = kc.class_table(classes["Single Op LP"], self.field(), self.mine(), me, n=5)
        self.assertEqual([r["station"] for r in top], ["N4ZZ", "K5OHY", "W1LOW"])      # in the top 5 already: not added twice
        self.assertIsNone(kc.biggest_gap(kc.class_table(classes["Single Op HP"], self.field(), self.mine(), None)))   # not your class

    def test_your_signal_against_the_whole_class(self):
        classes = kc.parse_3830(PAGE)["classes"]
        _, me = kc.find_entry(classes, "K5OHY")
        s = kc.class_signal(classes["Single Op LP"], self.field(), self.mine(), me)
        # N4ZZ shares 7 skimmers (+8 dB): compared; W1LOW shares 1: heard on RBN but not compared; you are not compared with yourself
        self.assertEqual((s["compared"], s["louder"], s["weaker"], s["even"], s["middle"], s["on_rbn"], s["entries"]), (1, 1, 0, 0, 8.0, 2, 2))
        self.assertIsNone(kc.class_signal(classes["Single Op LP"], self.field(), None, me))
        self.assertEqual(kc.class_signal(classes["Single Op QRP"], self.field(), self.mine())["compared"], 0)

class ThePicture(unittest.TestCase):
    def test_a_contest_log_makes_a_contest_picture_and_another_log_does_not(self):
        import share_card as sc
        log = TheLog().log()
        run = kc.run_summary(log)
        contest = {"name": "CWT", "run": run, "skimmers": 55, "standing": {"rank": 11, "entries": 173, "class": "Single Op LP"},
                   "signal": {"compared": 34, "louder": 13, "weaker": 20, "even": 1}}
        facts = sc.share_facts(log, lc.summary(log), lc.worked_summary(log), "K5OHY", contest=contest)
        self.assertEqual(facts["title"], "CWT · 1900Z")
        self.assertEqual(facts["subtitle"], "#11 of 173 Single Op LP · 3830")
        self.assertEqual([label for _, label, _ in facts["numbers"]], ["QSOs", "run", "best 10 min", "RBN skimmers"])
        self.assertEqual(facts["numbers"][1][0], f"{run['share']:.0%}")
        self.assertIn("Louder than 20 of 34 in my class (same skimmers)", facts["lines"])
        self.assertIn("CWT · 1900Z", sc.share_text(facts))
        bare = sc.share_facts(log, lc.summary(log), lc.worked_summary(log), "K5OHY", contest=dict(contest, standing=None, signal=None))
        self.assertEqual(bare["subtitle"], "7 QSOs · 7 stations")                  # no 3830 link pasted: no place, no signal line
        self.assertFalse(any(x.startswith("Louder") for x in bare["lines"]))
        plain = sc.share_facts(log, lc.summary(log), lc.worked_summary(log), "K5OHY")
        self.assertEqual([label for _, label, _ in plain["numbers"]][0], "contacts")

    def test_the_session_is_named_by_its_hour(self):
        import share_card as sc
        self.assertEqual(sc.contest_start(log_of(rec("W1AAA", "185930"), rec("W2AAA", "195900"))), "1900Z")
        self.assertEqual(sc.contest_start(log_of(rec("W1AAA", "130010"))), "1300Z")


LIST = """<p>Contest: <strong>CWops Test (CWT)</strong></p><table>
<tr><td>2026 &nbsp;</td><td>1900Z Sep 23 &nbsp;</td><td><a href="editionscores.php?c=1&arg=AAA1900">Scores</a> &nbsp; </td></tr>
<tr><td> &nbsp;</td><td>1300Z Sep 23 &nbsp;</td><td><a href="editionscores.php?c=1&arg=AAA1300">Scores</a> &nbsp; </td></tr>
<tr><td>2025 &nbsp;</td><td>1900Z Dec 31 &nbsp;</td><td><a href="editionscores.php?c=1&arg=OLD">Scores</a> &nbsp; </td></tr>
</table>"""
WEEKEND = '<tr><td>2026 &nbsp;</td><td>Nov 28 &nbsp;</td><td><a href="editionscores.php?arg=CQWW26">Scores</a></td></tr>'
OPEN = ('<tr><td>2026 &nbsp;</td><td>2000Z-2359Z &nbsp;</td><td><a href="editionscores.php?arg=OPEN3">Scores</a></td></tr>'
        '<tr><td> &nbsp;</td><td>1200Z-1559Z &nbsp;</td><td><a href="editionscores.php?arg=OPEN2">Scores</a></td></tr>')

SST = ('<a href="x">K1USN Slow Speed Test - Dec 11</a><table>'
       '<tr><td>2026 &nbsp;</td><td>Dec 14 &nbsp;</td><td><a href="editionscores.php?arg=SSTMON">Scores</a></td></tr>'
       '<tr><td> &nbsp;</td><td>Dec 11 &nbsp;</td><td><a href="editionscores.php?arg=SSTFRI">Scores</a></td></tr>'
       '<tr><td> &nbsp;</td><td>Dec 7 &nbsp;</td><td><a href="editionscores.php?arg=SSTMON2">Scores</a></td></tr>'
       '<tr><td> &nbsp;</td><td>Dec 4 &nbsp;</td><td><a href="editionscores.php?arg=SSTFRI2">Scores</a></td></tr></table>')

NAQP = ('<td>North American QSO Party, CW</td><table>'
        '<tr><td>2026 &nbsp;</td><td>January &nbsp;</td><td><a href="editionscores.php?arg=JAN26">Scores</a></td></tr>'
        '<tr><td>2025 &nbsp;</td><td>August &nbsp;</td><td><a href="editionscores.php?arg=AUG25">Scores</a></td></tr>'
        '<tr><td> &nbsp;</td><td>January &nbsp;</td><td><a href="editionscores.php?arg=JAN25">Scores</a></td></tr>'
        '<tr><td>2024 &nbsp;</td><td>August &nbsp;</td><td><a href="editionscores.php?arg=AUG24">Scores</a></td></tr>'
        '<tr><td> &nbsp;</td><td>January &nbsp;</td><td><a href="editionscores.php?arg=JAN24">Scores</a></td></tr></table>')


class Naqp(unittest.TestCase):
    """NAQP: 3830 lists it by month only, twice a year, and it runs one evening (Saturday 1800Z to Sunday 0600Z)."""

    def log(self):
        recs = [rec("W1AAA", f"{h:02d}1000", contest="NAQP-CW").replace("<QSO_DATE:8>20260923", f"<QSO_DATE:8>{date}")
                for date, hours in (("20260110", range(18, 24)), ("20260111", range(0, 6))) for h in hours]
        return log_of(*recs)

    def test_months_are_read_and_january_is_set_beside_januarys_on_their_own_weekends(self):
        e = kc.parse_3830_list(NAQP)
        self.assertEqual([x["label"] for x in e], ["January 2026", "August 2025", "January 2025", "August 2024", "January 2024"])
        self.assertTrue(e[0]["undated"])
        saturdays = {"JAN25": T("2025-01-11"), "JAN24": T("2024-01-13")}
        plan = kc.band_plan(self.log(), e, saturday_of=saturdays.get)
        self.assertEqual([(x["arg"], x["window"][0]) for x in plan["chosen"]],
                         [("JAN26", T("2026-01-10")), ("JAN25", T("2025-01-11")), ("JAN24", T("2024-01-13"))])
        self.assertEqual(plan["rel"], (pd.Timedelta(hours=17), pd.Timedelta(hours=30)))     # one evening, not two UTC days
        self.assertEqual(plan["days"], [])
        self.assertEqual(kc.openings_plan(plan)["rel"], plan["rel"])

    def test_a_year_that_cannot_be_placed_is_left_out(self):
        plan = kc.band_plan(self.log(), kc.parse_3830_list(NAQP), saturday_of={"JAN25": T("2025-01-11")}.get)
        self.assertEqual([x["arg"] for x in plan["chosen"]], ["JAN26", "JAN25"])

    def test_the_saturday_from_the_comment_dates(self):
        page = "Posted 2022-01-16 ... 2022-01-16 ... 2022-01-17 ... 2022-01-16"           # NAQP January 2022 ran on the 3rd Saturday
        self.assertEqual(kc.saturday_from_comments(page), T("2022-01-15"))
        self.assertIsNone(kc.saturday_from_comments("no dates"))


class FindingTheSession(unittest.TestCase):
    def test_sst_dated_sessions_get_their_hour_and_are_set_beside_earlier_weeks(self):
        e = kc.parse_3830_list(SST)
        self.assertEqual([x["label"] for x in e], ["0000Z Dec 14 2026", "2000Z Dec 11 2026", "0000Z Dec 7 2026", "2000Z Dec 4 2026"])
        self.assertEqual(e[1]["window"], (T("2026-12-11 19:50"), T("2026-12-11 21:10")))
        self.assertEqual([x["arg"] for x in kc.comparable_editions(e, e[1])], ["SSTFRI", "SSTFRI2"])     # Friday beside the Friday before
        self.assertEqual(kc.parse_3830_list(WEEKEND)[0]["label"], "Nov 28 2026")                       # a weekend contest keeps its date

    def test_the_list_carries_the_year_down_and_reads_each_kind_of_label(self):
        e = kc.parse_3830_list(LIST)
        self.assertEqual([(x["arg"], x["label"]) for x in e], [("AAA1900", "1900Z Sep 23 2026"), ("AAA1300", "1300Z Sep 23 2026"), ("OLD", "1900Z Dec 31 2025")])
        self.assertEqual(e[0]["window"], (T("2026-09-23 18:50"), T("2026-09-23 20:10")))
        self.assertEqual(kc.parse_3830_list(WEEKEND)[0]["window"], (T("2026-11-28"), T("2026-11-30")))
        self.assertEqual(kc.parse_3830_list(OPEN)[1]["window"], ("hours", 2026, 720, 960))

    def test_a_log_finds_its_own_session(self):
        log = TheLog().log()                                                    # 19:00–19:18 on 23 Sep
        self.assertEqual(kc.find_edition(kc.parse_3830_list(LIST), log)["arg"], "AAA1900")
        two = log_of(rec("W1AAA", "130500"), rec("W2AAA", "190100"), rec("W3AAA", "190200"))     # the busier session wins
        self.assertEqual(kc.find_edition(kc.parse_3830_list(LIST), two)["arg"], "AAA1900")
        self.assertIsNone(kc.find_edition(kc.parse_3830_list(LIST), log_of(rec("W1AAA", "030000"))))
        self.assertEqual(kc.find_edition(kc.parse_3830_list(OPEN), log_of(rec("W1AAA", "121500")))["arg"], "OPEN2")
        weekend = log_of(rec("W1AAA", "235900", contest="CQ-WW-CW").replace("20260923", "20261129"))
        self.assertEqual(kc.find_edition(kc.parse_3830_list(WEEKEND), weekend)["arg"], "CQWW26")

    def test_every_contest_named_has_a_list(self):
        self.assertTrue(set(kc.LISTS_3830) <= set(kc.NAMES.values()))
        self.assertTrue(all(arg.isalnum() for arg in kc.LISTS_3830.values()))


def _call_row(name, score, call="K5OHY", cls="Single Op", power="LP"):
    return (f'<tr><td></td><td><a href="editionscores.php?arg=X">{name}</a> &nbsp;</td><td><a href="showrumor.php?arg=Y">{call}</a> &nbsp;</td>'
            f'<td>{cls} &nbsp;</td><td>{power} &nbsp;</td><td class="trght">{score}</td></tr>')


def _year(y):
    return (f'<tr><td class="blightgray"><strong>{y}</strong></td><td class="blightgray">Contest</td><td class="blightgray">Call Used</td>'
            '<td class="blightgray">Class</td><td class="blightgray tctr">Power</td><td class="blightgray tctr">Score</td></tr>')


CALL_PAGE = ('<p>Search for call: <strong>K5OHY</strong></p><table>' + _year(2026) + _call_row("CWopsT 1900Z Sep 23", "8,281")
             + _call_row("CWopsT 1300Z Sep 23", "6,000") + "<tr><td>&nbsp;</td></tr>" + _call_row("KRC SST Sep 18", "1,100") + _year(2025)
             + _call_row("CWopsT 1900Z Dec 17", "11,881") + _call_row("CWOpen 1200Z-1559Z", "51,240") + _call_row("ARRL FD Jun 28", "11,536", "KD5C(K5OHY)", "4A")
             + _call_row("CWopsT 1900Z Oct 1", "4,000") + "</table>")


class YourHistory(unittest.TestCase):
    def test_every_score_is_read_with_its_contest_session_and_year(self):
        h = kc.parse_3830_call(CALL_PAGE)
        self.assertEqual(len(h), 7)
        self.assertEqual(h["contest"].value_counts().to_dict(), {"CWT": 4, "SST": 1, "CW Open": 1, "Field Day": 1})
        cwt = h[h["contest"] == "CWT"]
        self.assertEqual(list(cwt["date"]), [T("2025-10-01 19:00"), T("2025-12-17 19:00"), T("2026-09-23 13:00"), T("2026-09-23 19:00")])     # oldest first
        self.assertEqual(list(cwt["score"]), [4000, 11881, 6000, 8281])
        self.assertTrue(pd.isna(h.loc[h["contest"] == "CW Open", "date"].iloc[0]))         # CW Open: its hours, no date
        self.assertEqual(h.loc[h["contest"] == "Field Day", "call_used"].iloc[0], "KD5C(K5OHY)")
        self.assertEqual(h.loc[h["contest"] == "SST", "date"].iloc[0], T("2026-09-18"))
        self.assertTrue(kc.parse_3830_call("").empty)

    def test_the_newest_scores_under_current_are_read_too(self):
        """3830 lists a call's newest scores under Current, above the years: K5OHY's CWT of 23 Dec 2026 was missing from the chart."""
        page = CALL_PAGE.replace("<table>", "<table>" + _year("Current") + _call_row("ARRL 10 Dec 12", "22,152", cls="SO CW Unlimited")
                                 + _call_row("CWopsT 1900Z Dec 23", "9,409") + "<tr><td>&nbsp;</td></tr>", 1)
        h = kc.parse_3830_call(page, now=T("2026-12-24 12:00"))
        self.assertEqual(len(h), 9)
        self.assertEqual((h.iloc[-1]["contest"], h.iloc[-1]["date"], h.iloc[-1]["score"]), ("CWT", T("2026-12-23 19:00"), 9409))
        self.assertEqual(h.loc[h["session"] == "CWopsT 1900Z Dec 17", "year"].item(), 2025)                 # the years' own scores keep theirs
        log = log_of(rec("W1AAA", "190100").replace("20260923", "20261223"))
        s = kc.history_summary(h, "CWT", log, now=T("2026-12-24 12:00"))
        self.assertEqual((s["sessions"], s["this"]["score"], s["this"]["place"]), (5, 9409, 2))
        january = kc.parse_3830_call(page, now=T("2027-01-03 12:00"))                                       # still under Current after New Year
        self.assertEqual(january.iloc[-1]["date"], T("2026-12-23 19:00"))
        new = kc.parse_3830_call("<table>" + _year("Current") + _call_row("CWopsT 0300Z Dec 24", "900") + "</table>", now=T("2026-12-23 21:30"))
        self.assertEqual(new["date"].item(), T("2026-12-24 03:00"))                                         # a computer some hours behind UTC

    def test_the_summary_finds_this_log_and_the_trend(self):
        h = kc.parse_3830_call(CALL_PAGE)
        s = kc.history_summary(h, "CWT", TheLog().log(), now=T("2026-12-04"))        # the log is 23 Sep, 19:00–19:18
        self.assertEqual((s["sessions"], s["since"], s["best"], s["best_session"]), (4, 2025, 11881, "1900Z Dec 17 2025"))
        self.assertEqual((s["n_last"], s["median"], s["median_before"]), (3, 8281, 4000))      # 1 Oct 2025 is more than 12 months back
        self.assertEqual(s["this"]["score"], 8281)
        self.assertEqual(s["this"]["place"], 2)                                      # your 2nd best CWT
        self.assertIsNone(kc.history_summary(h, "MST"))
        self.assertIsNone(kc.history_summary(h, "CWT", log_of(rec("W1AAA", "030000")))["this"])


class YourPlace(unittest.TestCase):
    def test_each_history_row_keeps_its_score_page(self):
        h = kc.parse_3830_call(CALL_PAGE)
        self.assertEqual(set(h["arg"]), {"X"})
        self.assertEqual(kc.history_station("KD5C(K5OHY)"), "KD5C")
        self.assertEqual(kc.history_station("k5ohy"), "K5OHY")

    def test_your_place_on_a_score_page(self):
        classes = kc.parse_3830(PAGE)["classes"]
        name, me = next((n, t.iloc[-1]) for n, t in classes.items() if len(t) > 1)       # the last of a class with more than one entry
        self.assertEqual(kc.place_in(PAGE, me["station"]), {"rank": int(me["rank"]), "entries": len(classes[name]), "class": name})
        self.assertIsNone(kc.place_in(PAGE, "ZZ9ZZZ"))

    def test_a_session_settles_after_two_weeks(self):
        now = T("2026-12-04")
        self.assertTrue(kc.settled({"date": T("2026-11-01 19:00"), "year": 2026}, now))
        self.assertFalse(kc.settled({"date": T("2026-12-02 19:00"), "year": 2026}, now))
        self.assertTrue(kc.settled({"date": pd.NaT, "year": 2025}, now))                  # CW Open: by its year
        self.assertFalse(kc.settled({"date": pd.NaT, "year": 2026}, now))

    def test_the_best_place_is_by_the_share_of_the_class(self):
        now = pd.Timestamp.now()
        places = pd.DataFrame({"rank": [11, 4, None, 30], "entries": [173, 40, None, 150], "class": ["Single Op LP"] * 4,
                               "label": ["1900Z Sep 23", "1300Z Jan 7", "1900Z Jan 7", "1900Z Oct 7"], "year": [2026, 2025, 2025, 2026],
                               "date": [now - pd.Timedelta(days=70), now - pd.Timedelta(days=700), now - pd.Timedelta(days=700), now - pd.Timedelta(days=58)]})
        p = kc.place_summary(places)
        self.assertEqual(p["best"]["rank"], 11)                                           # 11 of 173 (6%) beats 4 of 40 (10%)
        self.assertEqual(p["known"], 3)
        self.assertAlmostEqual(p["top_median"], (11 / 173 * 100 + 30 / 150 * 100) / 2)
        self.assertIsNone(kc.place_summary(places.iloc[2:3]))



if __name__ == "__main__":
    unittest.main()
