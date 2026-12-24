"""Chart pictures kept between clicks (ui_common.kept_chart): an example's are kept for every visitor, a visitor's own only for them."""
import sys
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

HERE = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, HERE)

PAGE = f"""
import sys
sys.path.insert(0, r"{HERE}")
import streamlit as st
import tests.test_kept_charts as t
from ui_common import kept_chart
kept_chart(st, t.draw, st.session_state["text"], _shared=st.session_state["shared"])
"""
drawn = []


def draw(text):
    from matplotlib.figure import Figure
    drawn.append(text)
    fig = Figure(figsize=(1, 1))
    fig.text(0.1, 0.5, text)
    return fig


class KeptCharts(unittest.TestCase):
    def visit(self, text, shared):
        at = AppTest.from_string(PAGE, default_timeout=60)
        at.session_state["text"], at.session_state["shared"] = text, shared
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        import tests.test_kept_charts as t
        return t.drawn.count(text)

    def test_an_example_is_drawn_once_for_everyone(self):
        self.assertEqual([self.visit("example", True) for _ in range(3)], [1, 1, 1])
        self.assertEqual(self.visit("another", True), 1)          # other inputs are another picture

    def test_a_visitors_own_test_is_not_shared(self):
        self.assertEqual([self.visit("own", False) for _ in range(2)], [1, 2])


if __name__ == "__main__":
    unittest.main()
