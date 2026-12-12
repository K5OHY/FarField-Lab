"""The park section beside its maps: the activators ranked by mode, the chart of the place's activations, and the list of park to park contacts."""
import re
import unittest

import pandas as pd

import log_check as lc
import log_check_html as lh

T = pd.Timestamp


def acts_of(*rows):
    """A park's listed activations: (who, date, cw, phone, data)."""
    d = pd.DataFrame(rows, columns=["who", "date", "cw", "phone", "data"])
    return d.assign(call=d["who"], total=d["cw"] + d["phone"] + d["data"], date=pd.to_datetime(d["date"]))


ACTS = acts_of(("K5OHY", "2026-01-02", 80, 0, 0), ("K5OHY", "2026-02-02", 60, 10, 0), ("AI7I", "2026-01-05", 0, 40, 30), ("KE7PEE", "2026-01-06", 0, 90, 0),
               ("KE7PEE", "2026-03-06", 0, 20, 5), ("N0XRG", "2026-01-07", 5, 0, 0), ("W1A", "2026-01-08", 1, 0, 0), ("W1B", "2026-01-09", 2, 0, 0),
               ("W1C", "2026-01-10", 3, 0, 0), ("W1D", "2026-01-11", 4, 0, 0))


class ByMode(unittest.TestCase):
    def test_each_mode_ranks_by_its_own_qsos_and_counts_only_its_activations(self):
        out = lc.activators_by_mode(ACTS, "K5OHY")
        self.assertEqual(set(out), {"total", "cw", "phone", "data"})
        phone = out["phone"]
        self.assertEqual(phone["n"], 3)
        self.assertEqual([r["who"] for r in phone["rows"]], ["KE7PEE", "AI7I", "K5OHY"])
        self.assertEqual(phone["rows"][0], {"rank": 1, "who": "KE7PEE", "activations": 2, "qsos": 110, "best": 90})
        self.assertEqual(phone["me"]["activations"], 1)                      # only the activation with phone in it

    def test_your_row_is_added_with_its_place_when_outside_the_first_five(self):
        acts = acts_of(*[(f"W{i}X", "2026-01-01", 0, 50 + i, 0) for i in range(6)], ("K5OHY", "2026-01-02", 0, 3, 0))
        rows = lc.activators_by_mode(acts, "K5OHY")["phone"]["rows"]
        self.assertEqual(len(rows), 6)
        self.assertEqual((rows[-1]["who"], rows[-1]["rank"]), ("K5OHY", 7))

    def test_a_tie_shares_its_rank_and_an_unused_mode_is_left_out(self):
        out = lc.activators_by_mode(acts_of(("A1A", "2026-01-01", 10, 0, 0), ("B1B", "2026-01-02", 10, 0, 0)), "C1C")
        self.assertEqual([r["rank"] for r in out["cw"]["rows"]], [1, 1])
        self.assertNotIn("phone", out)
        self.assertIsNone(out["cw"]["me"])

    def test_sota_lists_the_total_only(self):
        acts = acts_of(("A1A", "2026-01-01", 10, 0, 0)).drop(columns=["cw", "phone", "data"])
        self.assertEqual(set(lc.activators_by_mode(acts, "A1A", metrics=lc.POTA_METRICS[:1])), {"total"})

    def test_the_table_opens_on_the_mode_most_of_the_log_is_in(self):
        rows = [{"ours": {"total": 30, "cw": 5, "phone": 25, "data": 0}}]
        self.assertEqual(lc._main_mode(rows), "phone")
        self.assertEqual(lc._main_mode(rows, lc.POTA_METRICS[:1]), "total")
        self.assertEqual(lc._main_mode([{"ours": {"total": 0, "cw": 0, "phone": 0, "data": 0}}]), "total")


def card_of(acts=ACTS, me="K5OHY", ref="US-10272", rows=(), program="POTA"):
    metrics = lc.POTA_METRICS if program == "POTA" else lc.POTA_METRICS[:1]
    return {"ref": ref, "me": me, "noun": "park" if program == "POTA" else "summit", "n_acts": len(acts), "n_activators": acts["who"].nunique(),
            "first": ("X", acts["date"].min()), "rows": list(rows), "by_mode": lc.activators_by_mode(acts, me, metrics),
            "my_mode": lc._main_mode(list(rows), metrics) if rows else "total",
            "all_acts": [(d, int(t), w == me) for d, t, w in zip(acts["date"], acts["total"], acts["who"])]}


class TheCard(unittest.TestCase):
    def test_a_button_for_each_mode_with_its_stations_and_the_logs_mode_checked(self):
        html = lh.activators_html(card_of(rows=[{"date": T("2026-12-10"), "ours": {"total": 9, "cw": 9, "phone": 0, "data": 0}, "use": {"total": 9}}]))
        self.assertEqual(re.findall(r"<label[^>]*>([^<]+)</label>", html), ["All · 8", "CW · 6", "Phone · 3", "Data · 2"])
        self.assertRegex(html, r'id="act_US_10272_cw" checked')
        self.assertEqual(html.count('class="lc-actp"'), 4)
        self.assertIn("You: #1 of 6 in CW", html)
        self.assertIn("You: #3 of 3 in Phone", html)
        self.assertIn("You have no data activations here", html)

    def test_a_summit_has_one_table_and_no_buttons(self):
        acts = ACTS.drop(columns=["cw", "phone", "data"])
        html = lh.activators_html(card_of(acts, ref="W5T/GU-018", program="SOTA"))
        self.assertNotIn("<label", html)
        self.assertIn("The summit's activators", html)
        self.assertIn("You: #1 of 8<", html)

    def test_nothing_without_activators(self):
        self.assertEqual(lh.activators_html({"by_mode": {}}), "")


class TheTrend(unittest.TestCase):
    def test_every_activation_is_a_dot_and_the_logs_day_is_marked(self):
        day = T("2026-02-02")
        trend = lh.park_trend(card_of(rows=[{"date": day, "use": {"total": 70}, "ours": {"total": 70, "cw": 60, "phone": 10, "data": 0}}]))
        f = trend["frame"]
        self.assertEqual(len(f), len(ACTS))
        self.assertEqual(f[f["who"] == "this log"][["date", "qsos"]].values.tolist(), [[day, 70]])
        self.assertEqual((f["who"] == "you").sum(), 1)
        self.assertEqual(trend["head"], "Every activation listed for this park")    # 2 of yours: too few to call them yours

    def test_the_heading_counts_yours_and_the_line_gives_your_median_each_year(self):
        acts = acts_of(*[("K5OHY", f"{y}-0{m}-01", q, 0, 0) for y, qs in ((2024, (40, 50, 60)), (2025, (70, 80, 90))) for m, q in zip((1, 2, 3), qs)])
        trend = lh.park_trend(card_of(acts))
        self.assertEqual(trend["head"], "Your 6 activations here")
        self.assertIn("your median 50 (2024) → 80 (2025)", trend["sub_html"])

    def test_too_few_activations_draw_no_chart(self):
        self.assertIsNone(lh.park_trend(card_of(ACTS.head(lh.TREND_MIN - 1))))


class TheParkToParkList(unittest.TestCase):
    def test_one_row_a_park_in_time_order_with_distance_in_the_units_chosen(self):
        p2p = pd.DataFrame([{"ref": "US-2", "name": "Late Park", "calls": ["K1B"], "bands": ["40m"], "first": T("2026-01-01 21:00"), "last": T("2026-01-01 21:00"), "km": 160.9344},
                            {"ref": "US-1", "name": "Early Park", "calls": ["K1A", "K1C", "K1D", "K1E"], "bands": ["20m", "40m"], "first": T("2026-01-01 20:00"),
                             "last": T("2026-01-01 20:30"), "km": float("nan")}])
        html = lh.p2p_list_html(p2p, "mi", {"20m": "#123456"})
        self.assertLess(html.index("US-1"), html.index("US-2"))
        self.assertIn("K1A, K1C, K1D +1", html)
        self.assertIn("20:00–20:30", html)
        self.assertIn(">100</td>", html)
        self.assertIn("#123456", html)
        self.assertIn(">161</td>", lh.p2p_list_html(p2p, "km"))
        self.assertEqual(lh.p2p_list_html(p2p.iloc[0:0]), "")


if __name__ == "__main__":
    unittest.main()
