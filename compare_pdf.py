"""The Compare page's PDF report, told as a short story: one idea per page, each with a big takeaway line and its pictures,
then one page of details for the curious. Every page is laid out on its own, so nothing spills onto the next page.

Takes plain data (the `ctx` the Compare page builds), never Streamlit objects, so it can be tried on its own."""
import io
import math
import textwrap
from datetime import datetime, timezone

import matplotlib.image as mpimg
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch, Rectangle

from charts import (
    COLOR_A,
    COLOR_B,
    COLOR_TIE,
    direction_advantage_chart,
    distance_chart,
    paired_scatter,
    timeline_chart,
)
from compare_reach import CONTINENTS, only_one, quick_look, sure_side
from report_pdf import GREY, INK, RULE, _Flow, _tint, clean
from ui_common import KM_PER_MILE, _pretty_date
from world_map import MAX_KM, azimuth_map_figure, fit_radius_km

W, H = 8.5, 11.0
M = 0.6                     # page margin
TW = W - 2 * M              # text width
MAP_BACKDROP = "#0b1119"
SIDE = {"A": COLOR_A, "B": COLOR_B, None: COLOR_TIE}
CHART_DPI = 220


# ------------------------------------------------------------------ a page and what goes on it

class Page:
    """One Letter page, positions in inches from the top left."""

    def __init__(self, meta, number):
        self.meta, self.number = meta, number
        self.fig = Figure(figsize=(W, H))
        FigureCanvasAgg(self.fig)
        self.fig.patch.set_facecolor("white")

    def _xy(self, x, y):
        return x / W, 1 - y / H

    def text(self, x, y, s, size=10, weight="normal", color=INK, ha="left", va="top", **kw):
        fx, fy = self._xy(x, y)
        return self.fig.text(fx, fy, s, fontsize=size, fontweight=weight, color=color, ha=ha, va=va, **kw)

    def box(self, x, y, w, h, face, edge="none", radius=0.08, lw=1.0):
        fx, fy = self._xy(x, y + h)
        self.fig.add_artist(FancyBboxPatch((fx, fy), w / W, h / H, boxstyle=f"round,pad=0,rounding_size={radius / W}",
                                           facecolor=face, edgecolor=edge, linewidth=lw, transform=self.fig.transFigure))

    def rect(self, x, y, w, h, color):
        fx, fy = self._xy(x, y + h)
        self.fig.add_artist(Rectangle((fx, fy), w / W, h / H, facecolor=color, edgecolor="none", transform=self.fig.transFigure))

    def rule(self, y, x0=M, x1=W - M):
        self.rect(x0, y, x1 - x0, 0.012, RULE)

    def axes(self, x, y, w, h, **kw):
        fx, fy = self._xy(x, y + h)
        return self.fig.add_axes([fx, fy, w / W, h / H], **kw)

    def width_of(self, s, size, weight="normal"):
        probe = self.fig.text(0, 0, "x" + s + "x", fontsize=size, fontweight=weight)
        tight = self.fig.text(0, 0, "xx", fontsize=size, fontweight=weight)
        r = self.fig.canvas.get_renderer()
        out = (probe.get_window_extent(r).width - tight.get_window_extent(r).width) / self.fig.dpi
        probe.remove()
        tight.remove()
        return out

    def fit(self, parts, size, width, smallest, weight="bold"):
        """The largest type size, from `size` down to `smallest`, at which the pieces fit in `width` inches (None if none)."""
        while size >= smallest:
            if sum(self.width_of(t, size, weight) for t, _ in parts) <= width:
                return size
            size -= 1
        return None

    def pieces(self, x, y, parts, size, weight="bold"):
        """One line of coloured pieces [(text, colour)], each starting where the one before ended. Returns the end x."""
        for s, color in parts:
            lead = len(s) - len(s.lstrip())
            self.text(x + self.width_of(s[:lead], size, weight), y, s.strip(), size, weight, color)
            x += self.width_of(s, size, weight)
        return x

    def wrapped(self, x, y, s, size, width, color=INK, weight="normal", spacing=1.35, max_lines=None):
        """Text wrapped to `width` inches; returns the y below it."""
        chars = max(int(width * 72 / (size * (0.6 if weight == "bold" else 0.53))), 12)
        lines = textwrap.wrap(clean(s), chars) or [""]
        if max_lines and len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1].rstrip(" .,;") + "…"
        for line in lines:
            self.text(x, y, line, size, weight, color)
            y += size * spacing / 72
        return y

    def picture(self, fig, x, y, w, h, face="white"):
        """A chart drawn sharp (at print resolution) and fitted inside the box x, y, w, h, centred. Returns its real box."""
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=CHART_DPI, bbox_inches="tight",
                    facecolor=face if fig.patch.get_alpha() == 0 else fig.get_facecolor())
        buf.seek(0)
        img = mpimg.imread(buf)
        ratio = img.shape[0] / img.shape[1]
        pw = min(w, h / ratio)
        ph = pw * ratio
        px, py = x + (w - pw) / 2, y + (h - ph) / 2
        ax = self.axes(px, py, pw, ph)
        ax.imshow(img, interpolation="none")
        ax.axis("off")
        return px, py, pw, ph

    def frame(self, chapter, takeaway, sub=""):
        """The top of a story page: the report line, the chapter, the takeaway in big type and one plain line under it.
        `takeaway` is plain text or a list of (text, colour) pieces. Returns the y where the page's content starts."""
        self.top()
        self.text(M, 0.98, chapter.upper(), 9, "bold", GREY)
        if isinstance(takeaway, str):
            y = self.wrapped(M, 1.22, takeaway, 19, TW, INK, "bold", 1.22, max_lines=2)
        else:
            size = self.fit(takeaway, 19, TW, 14)
            if size:
                self.pieces(M, 1.22, takeaway, size)
                y = 1.22 + size * 1.25 / 72
            else:  # each coloured piece on its own line
                y = 1.22
                for text, color in [x for x in takeaway if x[0].strip(" ·")]:
                    size = self.fit([(text, color)], 17, TW, 9) or 9
                    self.pieces(M, y, [(text, color)], size)
                    y += size * 1.25 / 72
        if sub:
            y = self.wrapped(M, y + 0.06, sub, 10.5, TW, GREY, max_lines=2)
        return y + 0.25

    def top(self):
        m = self.meta
        self.text(M, 0.45, "FARFIELD LAB  ·  ANTENNA COMPARISON", 7.5, "bold", GREY)
        self.text(W - M, 0.45, m["line"], 7.5, color=GREY, ha="right")
        self.rule(0.68)

    def footer(self, total):
        self.text(W / 2, H - 0.42, f"{self.meta['footer']}  ·  page {self.number} of {total}", 7.5, color=GREY, ha="center")


def short(name, n=16):
    """A name cut to fit a chart label or a narrow column."""
    name = str(name)
    return name if len(name) <= n else name[:n - 1].rstrip(" ,(+") + "…"


def _signed_db(delta):
    return "±0" if abs(delta) < 0.05 else f"+{abs(delta):.1f}"


def _lead(names, delta, lo, hi):
    """Who was louder, e.g. ('Doublet +3.5 dB ✓', orange) or ('Doublet +1.0 dB', grey when not sure)."""
    if delta is None or math.isnan(delta):
        return "–", COLOR_TIE
    side = sure_side({"delta": delta, "lo": lo, "hi": hi})
    lead = "A" if delta > 0 else "B"
    if side:
        return f"{short(names[side])} {_signed_db(delta)} dB ✓", SIDE[side]
    return f"{short(names[lead])} {_signed_db(delta)} dB", COLOR_TIE


# ------------------------------------------------------------------ the pictures made for the report

def quick_bars_figure(rows, names, width=7.3):
    """Who was louder where: one bar per row, to the left where A was louder (blue) and to the right where B was (orange),
    a thin line across the 95 % range, ✓ when the range leaves out zero. Drawn for a white page."""
    rows = [r for r in rows if r["delta"] is not None and not math.isnan(r["delta"])]
    spans = [abs(v) for r in rows for v in (r["delta"], r["lo"], r["hi"]) if v is not None and not math.isnan(v)]
    scale = max(4.0, min(12.0, 2 * math.ceil(max(spans + [0]) / 2)))
    fig = Figure(figsize=(width, 0.62 * len(rows) + 0.75))
    fig.patch.set_alpha(0)
    ax = fig.add_axes([0.2, 0.16, 0.62, 0.72])
    n = len(rows)
    for i, r in enumerate(rows):
        y = n - 1 - i
        v = -r["delta"]                         # B's side to the right
        side = sure_side(r)
        color = SIDE[side]
        if r.get("few"):  # only stations with too few reports heard both here: an outline, not a bar
            ax.barh(y, v, height=0.56, facecolor="none", edgecolor=GREY, linestyle=(0, (3, 2)), lw=1.2, zorder=2)
        else:
            ax.barh(y, v, height=0.56, color=color, alpha=1 if side else 0.55, zorder=2)
        if not (math.isnan(r["lo"]) or math.isnan(r["hi"])):
            lo, hi = max(-r["hi"], -scale), min(-r["lo"], scale)
            ax.plot([lo, hi], [y, y], color=INK, lw=1.1, alpha=0.75, zorder=3)
            for e, real in ((lo, -r["hi"]), (hi, -r["lo"])):
                if abs(real) <= scale:
                    ax.plot([e, e], [y - 0.13, y + 0.13], color=INK, lw=1.1, alpha=0.75, zorder=3)
        lab = ax.text(-scale * 1.06, y + 0.1, r["label"], ha="right", va="center", fontsize=11,
                      fontweight="bold" if r.get("first") else "normal", color=INK)
        ax.text(-scale * 1.06, y - 0.24, f"{r['n']} station{'' if r['n'] == 1 else 's'}" + (", few reports" if r.get("few") else ""),
                ha="right", va="center", fontsize=8, color=GREY)
        lead = short(names["A"] if r["delta"] > 0 else names["B"], 13)
        text = f"{lead} {_signed_db(r['delta'])} dB" + (" ✓" if side else "")
        ax.text(scale * 1.06, y, f"({text})" if r.get("few") else text, ha="left", va="center", fontsize=11,
                fontweight="bold", color=color if side else GREY)
        del lab
        if r.get("first") and n > 1:
            ax.axhline(y - 0.5, color=RULE, lw=1)
    ax.axvline(0, color=INK, lw=1, alpha=0.6)
    for t in np.arange(-scale, scale + 0.1, 2):
        if t:
            ax.axvline(t, color=RULE, lw=0.6, zorder=0)
    ax.set_xlim(-scale, scale)
    ax.set_ylim(-0.6, n - 0.4)
    ax.set_yticks([])
    ticks = np.arange(-scale, scale + 0.1, 2)
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{abs(t):g}" for t in ticks], fontsize=8, color=GREY)
    ax.set_xlabel("dB louder", fontsize=8, color=GREY)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.text(-scale, n - 0.25, f"◀ {short(names['A'], 18)} louder", ha="left", va="bottom", fontsize=10, fontweight="bold", color=COLOR_A)
    ax.text(scale, n - 0.25, f"{short(names['B'], 18)} louder ▶", ha="right", va="bottom", fontsize=10, fontweight="bold", color=COLOR_B)
    return fig


def reach_bar_figure(only_a, both, only_b, names, width=7.3):
    fig = Figure(figsize=(width, 0.95))
    fig.patch.set_alpha(0)
    ax = fig.add_axes([0, 0.38, 1, 0.6])
    total = max(only_a + both + only_b, 1)
    left = 0
    for count, color, label in ((only_a, COLOR_A, "A"), (both, "#6b7280", "Both"), (only_b, COLOR_B, "B")):
        if count:
            ax.barh(0, count, left=left, color=color, height=1)
            ax.text(left + count / 2, 0, f"{count}", ha="center", va="center", color="white", fontsize=13, fontweight="bold")
        left += count
    ax.set_xlim(0, total)
    ax.axis("off")
    fig.text(0, 0.05, f"■ Only {short(names['A'], 22)}: {only_a}", color=COLOR_A, fontsize=9, fontweight="bold")
    fig.text(0.5, 0.05, f"■ Heard both: {both}", color="#6b7280", fontsize=9, fontweight="bold", ha="center")
    fig.text(1, 0.05, f"■ Only {short(names['B'], 22)}: {only_b}", color=COLOR_B, fontsize=9, fontweight="bold", ha="right")
    return fig


# ------------------------------------------------------------------ the pages

def _cover(p, ctx, q):
    names = ctx["names"]
    p.top()
    p.text(M, 0.98, "ANTENNA COMPARISON REPORT", 9, "bold", GREY)
    on = f" on {ctx['bands'].replace('m', ' m')}" if ctx.get("bands") else ""
    on = on.replace(" on ", "  on ")
    one = [(f"{names['A']} (A)", COLOR_A), ("  vs  ", INK), (f"{names['B']} (B)", COLOR_B), (on, INK)]
    size = p.fit(one, 24, TW, 17)
    if size:
        p.pieces(M, 1.22, one, size)
        y = 1.22 + size * 1.4 / 72 + 0.05
    else:  # A on one line, "vs B on 20 m" on the next
        two = [[(f"{names['A']} (A)", COLOR_A)], [("vs  ", INK), (f"{names['B']} (B)", COLOR_B), (on, INK)]]
        size = min(p.fit(two[0], 22, TW, 9) or 9, p.fit(two[1], 22, TW, 9) or 9)
        y = 1.22
        for line in two:
            p.pieces(M, y, line, size)
            y += size * 1.35 / 72
        y += 0.05
    p.text(M, y, f"{ctx['callsign']}  ·  {ctx['label']}  ·  {ctx['source']}  ·  {_pretty_date(ctx['file_date'])}", 10, color=GREY)
    y += 0.42

    # the verdict panel
    color = SIDE[q["winner"]]
    p.box(M, y, TW, 0.95, _tint(color, 0.9))
    p.rect(M, y, 0.07, 0.95, color)
    verdict = ("✔ " if q["winner"] else "≈ ") + q["text"]
    vsize = p.fit([(verdict, INK)], 22, TW - 0.5, 12)
    if vsize:
        p.text(M + 0.3, y + 0.18, verdict, vsize, "bold", color if q["winner"] else INK)
    else:
        p.wrapped(M + 0.3, y + 0.1, verdict, 12, TW - 0.5, color if q["winner"] else INK, "bold", 1.2, max_lines=2)
    p.text(M + 0.3, y + 0.62, q["sub"] or "the bars below say where", 12, color=GREY)
    y += 1.2

    # who was louder where
    rows = [r for r in q["rows"] if r["delta"] is not None and not math.isnan(r["delta"])]
    if rows:
        p.text(M, y, "WHO WAS LOUDER, AND WHERE", 8.5, "bold", GREY)
        room = (H - 1.45) - y - 0.2 - (1.1 if q["tiles"] else 0) - (0.6 if q["best"] else 0) - 0.3
        h = min(0.62 * len(rows) + 0.75, 4.2, room)
        _, py, _, ph = p.picture(quick_bars_figure(rows, names), M, y + 0.2, TW, h)
        y = y + 0.2 + h + 0.15

    # the counts
    tiles = q["tiles"]
    if tiles:
        gap = 0.15
        tw = (TW - gap * (len(tiles) - 1)) / len(tiles)
        for i, (label, a, b, win) in enumerate(tiles):
            x = M + i * (tw + gap)
            p.box(x, y, tw, 0.9, "#f6f7f9", RULE, lw=0.8)
            p.text(x + 0.15, y + 0.14, label + (f" ({ctx['units']})" if label == "Farthest" else ""), 8.5, color=GREY)
            ta, tb = a + (" ✔" if win == "A" else ""), b + (" ✔" if win == "B" else "")
            size = 17
            while size > 9 and p.width_of(ta, size, "bold") + p.width_of(tb, size, "bold") + 0.18 > tw - 0.3:
                size -= 1
            end = p.pieces(x + 0.15, y + 0.4, [(ta, COLOR_A)], size)
            p.pieces(end + 0.18, y + 0.4, [(tb, COLOR_B)], size)
        y += 1.1
    if q["best"]:
        p.text(M, y, "Best DX heard by one antenna only", 8.5, "bold", GREY)
        parts = []
        for side, rx, dist in q["best"]:
            parts += [(f"{rx} {dist:,.0f} {ctx['units']}", SIDE[side]), ("   ·   ", GREY)]
        p.pieces(M, y + 0.2, parts[:-1], 11.5)
        y += 0.6
    p.text(M, y, "✓ sure   grey = not sure   bar = average, line = 95% range   ✔ = clearly more", 8, color=GREY)

    # what is inside
    p.rule(H - 1.35)
    p.text(M, H - 1.22, "INSIDE", 7.5, "bold", GREY)
    p.text(M, H - 1.02, "  ·  ".join(ctx["_chapters"]), 9, color=INK)


def _direction_takeaway(names, q):
    wins = {"A": [], "B": []}
    for r in q["rows"]:
        side = sure_side(r) if r.get("dir") else None
        if side:
            wins[side].append(r["label"].replace("Toward ", "toward ").replace("Broadside", "broadside").replace("Off the", "off the").replace("In between", "in between")
                              .replace("Front", "to the front").replace("Sides", "to the sides").replace("Back", "to the back"))
    parts = []
    for side in ("B", "A") if len(wins["B"]) >= len(wins["A"]) else ("A", "B"):
        if wins[side]:
            parts.append((f"{names[side]} louder {' & '.join(wins[side])}", SIDE[side]))
    if not parts:
        return "No direction stood out"
    out = []
    for part in parts:
        out += [part, ("  ·  ", GREY)]
    return out[:-1]


def _direction_page(p, ctx, q):
    names, an = ctx["names"], ctx["an"]
    take = _direction_takeaway(names, q)
    if not isinstance(take, str) and sum(len(t) for t, _ in take) > 52:  # too long for one big line: plain text wraps instead
        take = "  ·  ".join(t for t, _ in take if t.strip(" ·"))
    y = p.frame("Where each antenna was stronger", take,
                "Each wedge is a direction and distance where at least 3 stations heard both. "
                "Colour = the louder antenna, number = dB louder.")
    if len(ctx.get("az_points", [])):
        radius = fit_radius_km(ctx["az_points"])
        fig = azimuth_map_figure(ctx["home"][0], ctx["home"][1], ctx["az_points"], names, ctx["callsign"], ctx["units"],
                                 radius, "advantage", False, ctx["scale"], label_min=3 if ctx["noun"] == "skimmer" else 5,
                                 backdrop=MAP_BACKDROP)
        _, py, _, ph = p.picture(fig, M, y, TW, 5.0)
        y = py + ph + 0.25
    if ctx["adv"]["n"].sum():
        p.picture(direction_advantage_chart(ctx["adv"], names, 45, ctx["callsign"]), M, y, 3.2, H - 0.8 - y)
    # the groups beside the rose
    rows = [r for r in q["rows"] if r.get("dir")]
    if not rows:  # no direction stood out: every compass direction with enough stations
        from compare_reach import direction_rows
        rows = [r for r in direction_rows(an["shared"], ["N", "NE", "E", "SE", "S", "SW", "W", "NW"], an.get("pairs")) if r["n"]]
    x0 = M + 3.5
    aim = ctx.get("aim")
    head = ({"wire": f"{short(names[aim[0]], 18)}: wire along {aim[2]:.0f}°–{(aim[2] + 180) % 360:.0f}°",
             "beam": f"{short(names[aim[0]], 18)}: beam aimed {aim[2]:.0f}°"}.get(aim[1], "") if aim else "By compass direction")
    p.text(x0, y + 0.2, head.upper(), 8.5, "bold", GREY)
    yy = y + 0.5
    for r in rows[:8]:
        text, color = _lead(names, r["delta"], r["lo"], r["hi"])
        p.text(x0, yy, r["label"].replace("Toward ", ""), 11, "bold", INK)
        p.text(x0, yy + 0.2, f"{r['n']} stations", 8, color=GREY)
        p.text(W - M, yy + 0.05, text, 11, "bold", color, ha="right")
        p.rule(yy + 0.45, x0, W - M)
        yy += 0.55


def _reach_page(p, ctx):
    names, an, units, noun = ctx["names"], ctx["an"], ctx["units"], ctx["noun"]
    r = an["reach"]
    k = KM_PER_MILE if units == "mi" else 1
    lead = "B" if r["only_b"] > r["only_a"] else "A" if r["only_a"] > r["only_b"] else None
    if lead:
        other = "A" if lead == "B" else "B"
        take = [(f"{r['only_' + lead.lower()]} heard only the {names[lead]}", SIDE[lead]), ("  ·  ", GREY),
                (f"{r['only_' + other.lower()]} only the {names[other]}", SIDE[other])]
    else:
        take = f"{r['only_a']} heard only one antenna, {r['only_b']} only the other"
    y = p.frame("Who heard you", take,
                f"{r['a']} {noun}s heard the {names['A']}, {r['b']} heard the {names['B']}, {r['both']} heard both. "
                "The ones that heard only one are not in the dB figures, so here they are.")
    p.picture(reach_bar_figure(r["only_a"], r["both"], r["only_b"], names), M, y, TW, 0.95)
    y += 1.2
    only_a, only_b = only_one(an["ta"], an["tb"])
    pts = ctx.get("az_points")
    top = y
    if pts is not None and len(pts) and "group" in pts:
        one = pts[pts["group"].isin(["only_a", "only_b"])]
        if len(one):
            fig = azimuth_map_figure(ctx["home"][0], ctx["home"][1], one, names, ctx["callsign"], units, MAX_KM, "dots",
                                     True, ctx["scale"], backdrop=MAP_BACKDROP)
            p.picture(fig, M, y, 3.7, 3.9)
    x0 = M + 3.95
    col_w = (W - M - x0 - 0.2) / 2
    for i, (side, t) in enumerate((("A", only_a), ("B", only_b))):
        x = x0 + i * (col_w + 0.2)
        head = f"Only {names[side]}: {len(t)}"
        size = p.fit([(head, INK)], 11, col_w, 8)
        if not size:
            head, size = f"Only {short(names[side], 10)}: {len(t)}", p.fit([(f"Only {short(names[side], 10)}: {len(t)}", INK)], 11, col_w, 6) or 6
        p.text(x, top, head, size, "bold", SIDE[side])
        p.text(x, top + 0.22, "farthest first", 7.5, color=GREY)
        yy = top + 0.5
        for rx, row in t.head(12).iterrows():
            where = f"{row['km'] / k:,.0f} {units} {row['compass']}"
            call, room = str(rx), col_w - p.width_of(where, 8) - 0.1
            while len(call) > 4 and p.width_of(call, 8.5, "bold") > room:
                call = call[:-2] + "…"
            p.text(x, yy, call, 8.5, "bold", INK)
            p.text(x + col_w, yy, where, 8, color=GREY, ha="right")
            yy += 0.255
        if len(t) > 12:
            p.text(x, yy, f"+ {len(t) - 12} more", 8, color=GREY)
    y = top + 4.15
    dx = ctx.get("dx")
    if dx and (dx["total"]["a"] or dx["total"]["b"]):
        home = CONTINENTS.get(dx["home"], dx["home"])
        p.text(M, y, f"DX: STATIONS OUTSIDE {home.upper()}", 8.5, "bold", GREY)
        y += 0.28
        cols = [("Where", M, GREY), (f"Heard {short(names['A'], 12)}", M + 2.0, COLOR_A),
                (f"Heard {short(names['B'], 12)}", M + 3.2, COLOR_B), ("Heard only one", M + 4.4, GREY), ("Louder there", W - M, GREY)]
        for label, x, color in cols:
            p.text(x, y, label, 7.5, "bold", color, ha="right" if label == "Louder there" else "left")
        y += 0.25
        rows = dx["rows"].to_dict("records") + ([dx["total"]] if len(dx["rows"]) > 1 else [])
        for row in rows[:6]:
            p.rule(y - 0.04)
            bold = "bold" if row is dx["total"] else "normal"
            p.text(M, y, row["label"], 9.5, bold, INK)
            p.text(M + 2.0, y, f"{row['a']}", 9.5, "bold", COLOR_A)
            p.text(M + 3.2, y, f"{row['b']}", 9.5, "bold", COLOR_B)
            end = p.pieces(M + 4.4, y, [(f"{row['only_a']}", COLOR_A)], 9.5)
            p.pieces(end, y, [(" · ", GREY), (f"{row['only_b']}", COLOR_B)], 9.5)
            text, color = _lead(names, row["delta"], row["lo"], row["hi"]) if row["compared"] else ("none heard both", COLOR_TIE)
            p.text(W - M, y, text, 9.5, "bold", color, ha="right")
            y += 0.3


def _station_page(p, ctx):
    names, an, noun = ctx["names"], ctx["an"], ctx["noun"]
    s = an["strength"]
    lead = "B" if s["wins_b"] > s["wins_a"] else "A" if s["wins_a"] > s["wins_b"] else None
    if lead:
        other = "A" if lead == "B" else "B"
        take = [(f"{names[lead]} louder at {s['wins_' + lead.lower()]}", SIDE[lead]), ("  ·  ", GREY),
                (f"{names[other]} at {s['wins_' + other.lower()]}", SIDE[other])]
    else:
        take = f"Each louder at {s['wins_a']} {noun}s"
    y = p.frame(f"{noun.capitalize()} by {noun}", take,
                f"At the {s['n']} {noun}s that heard both (tied at {s['ties']}). Each dot is one {noun}: above the dashed line "
                f"the {names['B']} was louder there, below it the {names['A']}.")
    _, py, _, ph = p.picture(paired_scatter(ctx.get("scatter_src", an["shared"]), names), M, y, TW, 4.3)
    y = py + ph + 0.3
    if len(an["distance"]) and an["distance"][["a", "b"]].to_numpy().sum():
        p.text(M, y, "BY DISTANCE", 8.5, "bold", GREY)
        _, py, _, ph = p.picture(distance_chart(an["distance"], names), M, y + 0.2, TW, H - 1.1 - (y + 0.2))
        p.text(M, py + ph + 0.05, "Pale bars rest on few stations: a hint, not a result.", 8, color=GREY)


def _time_page(p, ctx):
    names = ctx["names"]
    rounds = ctx.get("rounds")
    if rounds is not None and len(rounds) >= 2:
        a_r, b_r = int((rounds["delta"] > 0).sum()), int((rounds["delta"] < 0).sum())
        lead = "B" if b_r > a_r else "A" if a_r > b_r else None
        take = ([(f"{names[lead]} louder in {max(a_r, b_r)} of {len(rounds)} rounds", SIDE[lead])] if lead
                else f"Each louder in {a_r} of {len(rounds)} rounds")
    else:
        take = "How the test went over time"
    y = p.frame("The test, over time", take,
                "If one colour stays on top all the way, that is the antenna. If they swap, the band moved more than the antennas differ.")
    setup = ctx.get("setup") or {}
    sched = setup.get("table")
    if sched and sched[1]:
        p.text(M, y, "WHAT WAS SENT, IN ORDER", 8.5, "bold", GREY)
        y += 0.28
        cols, times = sched[0], sched[1]
        ant = cols.index("Antenna") if "Antenna" in cols else -1
        when = cols.index("From (UTC)") if "From (UTC)" in cols else 0
        n = len(times)
        if n <= 24:
            gap = 0.06
            cw = min(0.85, (TW - gap * (n - 1)) / n)
            for i, row in enumerate(times):
                side = str(row[ant]).strip()[:1]
                x = M + i * (cw + gap)
                p.box(x, y, cw, 0.55, SIDE.get(side, COLOR_TIE), radius=0.05)
                p.text(x + cw / 2, y + 0.1, side, 12 if cw > 0.4 else 9, "bold", "white", ha="center")
                if cw > 0.45:
                    p.text(x + cw / 2, y + 0.34, str(row[when])[-5:], 7, color="white", ha="center")
            y += 0.8
        else:
            p.text(M, y, f"{n} transmissions; see the details page.", 9, color=GREY)
            y += 0.35
    if ctx.get("timeline") is not None:
        p.text(M, y, "SIGNAL AT EVERY STATION, EACH TRANSMISSION", 8.5, "bold", GREY)
        _, py, _, ph = p.picture(timeline_chart(*ctx["timeline"], names), M, y + 0.2, TW, 3.2)
        p.text(M, py + ph + 0.05, "Faint dots: one report each. Big dots: the middle of each transmission.", 8, color=GREY)
        y = py + ph + 0.45
    if rounds is not None and len(rounds) >= 2:
        p.text(M, y, "ROUND BY ROUND (one A transmission and the B one next to it)", 8.5, "bold", GREY)
        y += 0.28
        n = len(rounds)
        gap = 0.08
        cw = min(1.4, (TW - gap * (n - 1)) / n)
        for i, d in enumerate(rounds["delta"]):
            side = "A" if d > 0.05 else "B" if d < -0.05 else None
            x = M + i * (cw + gap)
            p.box(x, y, cw, 0.75, _tint(SIDE[side], 0.82), SIDE[side], lw=1)
            p.text(x + cw / 2, y + 0.1, f"Round {i + 1}", 7.5, color=GREY, ha="center")
            p.text(x + cw / 2, y + 0.32, (short(names[side], 11) if side else "Equal"), 9.5, "bold", SIDE[side], ha="center")
            p.text(x + cw / 2, y + 0.53, f"+{abs(d):.1f} dB" if side else "", 8, color=INK, ha="center")
        y += 1.0
    if ctx.get("method"):
        p.text(M, y, "TWO WAYS TO AVERAGE", 8.5, "bold", GREY)
        p.wrapped(M, y + 0.22, ctx["method"], 9.5, TW, INK, max_lines=4)


# ------------------------------------------------------------------ the report

def compare_story_pdf(ctx):
    names, an = ctx["names"], ctx["an"]
    units = ctx["units"]
    q = quick_look(an, ctx["verdict"], ctx.get("dx"), ctx.get("aim_table"), KM_PER_MILE if units == "mi" else 1)
    meta = {"line": f"{ctx['callsign']}  ·  {ctx['bands']}  ·  {_pretty_date(ctx['file_date'])}",
            "footer": f"Made with FarField Lab by K5OHY  ·  generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC"}
    pages = [("The answer", _cover)]
    if (ctx["means_a"].notna().any() or ctx["means_b"].notna().any()) and (len(ctx.get("az_points", [])) or ctx["adv"]["n"].sum()):
        pages.append(("Where each was stronger", _direction_page))
    if an["reach"]["a"] or an["reach"]["b"]:
        pages.append(("Who heard you", lambda p, c, q: _reach_page(p, c)))
    if an["strength"]["n"]:
        pages.append((f"{ctx['noun'].capitalize()} by {ctx['noun']}", lambda p, c, q: _station_page(p, c)))
    if ctx.get("timeline") is not None or ctx.get("rounds") is not None:
        pages.append(("Over time", lambda p, c, q: _time_page(p, c)))
    ctx = dict(ctx, _chapters=[f"{i + 1} {t}" for i, (t, _) in enumerate(pages)] + [f"{len(pages) + 1} Details"])

    buf = io.BytesIO()
    with PdfPages(buf, metadata={"Title": f"Antenna comparison: {clean(names['A'])} vs {clean(names['B'])}",
                                 "Author": "FarField Lab"}) as pdf:
        drawn = []
        for i, (_, draw) in enumerate(pages):
            page = Page(meta, i + 1)
            draw(page, ctx, q)
            drawn.append(page)
        details = _details_blocks(ctx)
        # the details flow on from the story pages, so their page count is known only once they are laid out: lay them out
        # once to count, then draw the story pages with the right total
        counter = _CountingFlow(len(pages), meta)
        for block in details:
            getattr(counter, block[0])(*block[1:])
        total = len(pages) + counter.page
        for page in drawn:
            page.footer(total)
            pdf.savefig(page.fig)
        flow = _DetailsFlow(pdf, meta, len(pages), total)
        for block in details:
            getattr(flow, block[0])(*block[1:])
        flow.finish()
    return buf.getvalue()


def _details_blocks(ctx):
    """The last page, for the curious: the full summary in words, how the test was set up and what data it used."""
    v, names = ctx["verdict"], ctx["names"]
    blocks = [("heading", "The full summary", 2.5), ("verdict", v, SIDE)]
    setup = ctx.get("setup")
    if setup:
        rows = [[k, val] for k, val in setup["rows"]]
        sched = setup.get("table")
        if sched and sched[1] and len(sched[1]) <= 10:
            cols = sched[0]
            ant = cols.index("Antenna") if "Antenna" in cols else -1
            when = cols.index("From (UTC)") if "From (UTC)" in cols else 0
            rows.append(["Schedule", "  ".join(f"{r[when]} {r[ant]}" for r in sched[1])])
        blocks += [("heading", "How the test was set up", 0.7 + 0.24 * (len(rows) + 1)), ("table", ["Setting", "Value"], rows, [0.26, 0.74])]
    flow = ctx["data_used"].get("flow")
    if flow:
        blocks += [("heading", "What data was used", 0.7 + 0.24 * (len(flow["spots"]) + 1)),
                   ("table", ["Step", "Spots", "Dropped", "Why"], flow["spots"], [0.28, 0.11, 0.11, 0.5]),
                   ("table", ["Step", ctx["noun"].capitalize() + "s", "Dropped", "Why", "Used for"], flow["receivers"],
                    [0.31, 0.09, 0.08, 0.31, 0.21])]
    blocks.append(("note", f"Antenna A = {names['A']}, B = {names['B']}. To repeat this analysis, load the same callsign, date "
                           "and band in FarField Lab and enter the same schedule."))
    return blocks


class _DetailsFlow(_Flow):
    """The report's flowing pages (report_pdf), carried on after the story pages with the same top line and page numbers."""

    def __init__(self, pdf, meta, done, total):
        self.done, self.total = done, total
        super().__init__(pdf, {"title": "", "footer": meta["footer"], "line": meta["line"]})

    def new_page(self):
        if self.fig is not None:
            self._footer()
            if self.pdf is not None:
                self.pdf.savefig(self.fig)
        self.page += 1
        self.fig = Figure(figsize=(W, H))
        FigureCanvasAgg(self.fig)
        self.fig.patch.set_facecolor("white")
        top = Page(self.meta, 0)
        top.fig = self.fig
        top.top()
        if self.page == 1:
            top.text(M, 0.98, "DETAILS, FOR THE CURIOUS", 9, "bold", GREY)
        self.y = 1.15

    def _footer(self):
        self.fig.text(0.5, 0.42 / H, f"{self.meta['footer']}  ·  page {self.done + self.page} of {self.total}",
                      ha="center", va="bottom", fontsize=7.5, color=GREY)

    def finish(self):
        self._footer()
        if self.pdf is not None:
            self.pdf.savefig(self.fig)


class _CountingFlow(_DetailsFlow):
    """Lays the details out without saving them, to count their pages."""

    def __init__(self, done, meta):
        super().__init__(None, meta, done, 0)

    def finish(self):
        pass
