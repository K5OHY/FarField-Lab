"""The Compare page's PDF report (compare_pdf): a short story of pages, each laid out on its own, then the details."""
import math
import os
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import compare_pdf  # noqa: E402


def _pages(pdf):
    return len(re.findall(rb"/Type\s*/Page\b", pdf))


def _report_context(example):
    """The plain data the Compare page hands the PDF button, for one of its examples."""
    import streamlit as st
    from test_app import errors, page_after_example
    import views.compare_view as cv
    grabbed = {}
    real = st.download_button

    def button(label, data=None, *a, **k):
        if callable(data) and "Download report" in label:
            data()
            data = b""
        return real(label, data, *a, **k)
    with mock.patch.object(cv, "compare_report_pdf", lambda ctx: grabbed.setdefault("ctx", ctx) and b""), \
            mock.patch.object(st, "download_button", button):
        at = page_after_example("compare_page", example).run()
    assert errors(at) == [], errors(at)
    return grabbed["ctx"]


class Pieces(unittest.TestCase):
    def test_short_names(self):
        self.assertEqual(compare_pdf.short("Doublet"), "Doublet")
        self.assertEqual(compare_pdf.short("Performer (tuned, elevated)", 12), "Performer…")
        self.assertLessEqual(len(compare_pdf.short("x" * 40, 16)), 16)

    def test_bars_skip_rows_with_no_figure(self):
        rows = [{"label": "Overall", "n": 10, "delta": -1.0, "lo": -2.0, "hi": 0.5, "first": True},
                {"label": "DX", "n": 0, "delta": math.nan, "lo": math.nan, "hi": math.nan}]
        fig = compare_pdf.quick_bars_figure(rows, {"A": "Vertical", "B": "Doublet"})
        text = " ".join(t.get_text() for t in fig.axes[0].texts)
        self.assertIn("Overall", text)
        self.assertNotIn("DX", text)


class Report(unittest.TestCase):
    def test_the_examples_make_a_short_story_with_details(self):
        for example in ("quick", "long"):                      # short names and alternating; long names and blocks
            with self.subTest(example):
                ctx = _report_context(example)
                pdf = compare_pdf.compare_story_pdf(ctx)
                self.assertTrue(pdf.startswith(b"%PDF"))
                self.assertTrue(5 <= _pages(pdf) <= 9, _pages(pdf))

    def test_every_page_numbers_itself_out_of_the_total(self):
        from matplotlib.backends.backend_pdf import PdfPages
        ctx = _report_context("quick")
        footers = []
        real = PdfPages.savefig

        def keep(self, fig=None, **kw):
            footers.extend(t.get_text() for t in fig.texts if "page " in t.get_text())
            return real(self, fig, **kw)
        with mock.patch.object(PdfPages, "savefig", keep):
            compare_pdf.compare_story_pdf(ctx)
        total = len(footers)
        self.assertEqual([re.search(r"page (\d+) of (\d+)", f).groups() for f in footers],
                         [(str(i + 1), str(total)) for i in range(total)])


if __name__ == "__main__":
    unittest.main()
