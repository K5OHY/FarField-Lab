"""The charts and tables for a comparison and for the session: direction, distance, relative gain, timeline, scoreboard."""
import math
import re

import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from geographiclib.geodesic import Geodesic
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

from compare_stats import BIN_MIN_SHARED, SECTOR_NAMES, locate as skimmer_location, t_crit, welch_interval
from ui_common import KM_PER_MILE, RBN_SNR_SCALE, SNR_CMAP, _bold, esc, signed, snr_color


SECTORS = 16


COMPASS_16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


MIN_SPOTS_FOR_BEST = 3


def bearing_chart(spots, skimmers, home, scale=RBN_SNR_SCALE):
    """Polar bar chart: bar length = number of spots in that direction, colour = average SNR there.
    Returns (figure, markdown summary) or None if no spot has a known skimmer location."""
    rows = []
    for row in spots.itertuples():
        loc = skimmer_location(row.spotter, skimmers)
        if loc:
            bearing = Geodesic.WGS84.Inverse(home[0], home[1], loc[0], loc[1])["azi1"] % 360
            rows.append((int(((bearing + 180 / SECTORS) % 360) // (360 / SECTORS)), row.snr))
    if not rows:
        return None

    df = pd.DataFrame(rows, columns=["sector", "snr"])
    per = df.groupby("sector")["snr"].agg(["count", "mean"]).reindex(range(SECTORS))
    per["count"] = per["count"].fillna(0)

    fig = Figure(figsize=(4.4, 4.4))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot(projection="polar")
    ax.set_facecolor("none")
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    grey = "#8a8f98"
    centers = np.radians(np.arange(SECTORS) * 360 / SECTORS)
    colors = [snr_color(m, scale) if not np.isnan(m) else "#00000000" for m in per["mean"]]
    ax.bar(centers, per["count"], width=np.radians(360 / SECTORS) * 0.88, color=colors, alpha=0.75,
           edgecolor=colors, linewidth=1.2)
    ax.set_xticks(np.radians(np.arange(0, 360, 45)))
    ax.set_xticklabels(["N", "NE", "E", "SE", "S", "SW", "W", "NW"], color=grey, fontsize=11)
    ax.tick_params(axis="y", colors=grey, labelsize=8)
    ax.set_rlabel_position(22.5)
    ax.grid(color=grey, alpha=0.3)
    ax.spines["polar"].set_color(grey)
    ax.spines["polar"].set_alpha(0.3)
    key = fig.colorbar(ScalarMappable(norm=Normalize(*scale), cmap=SNR_CMAP), ax=ax, orientation="horizontal",
                       fraction=0.03, pad=0.12, aspect=45)
    key.set_label("average SNR in that direction (dB): the colour of a bar", color=grey, fontsize=8)
    key.ax.tick_params(colors=grey, labelsize=7)
    key.outline.set_visible(False)

    top = int(per["count"].idxmax())
    # a direction with one or two spots can top the average by luck, so only directions with enough spots are compared
    enough = per["mean"].where(per["count"] >= MIN_SPOTS_FOR_BEST)
    best = int(enough.idxmax()) if enough.notna().any() else int(per["mean"].idxmax())
    summary = (
        f"**Most spots:** {COMPASS_16[top]} ({int(per['count'][top])} spots)  \n"
        f"**Strongest on average:** {COMPASS_16[best]} ({per['mean'][best]:.0f} dB, from {int(per['count'][best])} spots)  \n\n"
        "**A long bar means many spots, not a strong signal.** Bar length is the number of spots in that direction from your "
        "station; the colour is the average SNR there, on the same scale as the map. "
        + (f"Only directions with at least {MIN_SPOTS_FOR_BEST} spots are considered for strongest." if enough.notna().any() else "")
    )
    return fig, summary


COLOR_A, COLOR_B, COLOR_TIE = "#2563eb", "#f97316", "#8a8f98"


def _themed_axes(fig, polar=False):
    fig.patch.set_alpha(0)
    ax = fig.add_subplot(projection="polar") if polar else fig.add_subplot()
    _style_axes(ax)
    return ax


def sector_means(table, min_receivers=1):
    """Average per-skimmer SNR in each of the 8 compass directions (NaN where no skimmer heard you, or fewer than
    `min_receivers` did, so one far-off outlier can't stretch the chart)."""
    if table.empty:
        return pd.Series(np.nan, index=range(8))
    sector = ((table["bearing"] + 22.5) % 360 // 45).astype(int)
    grouped = table.groupby(sector)["snr"]
    means, counts = grouped.mean().reindex(range(8)), grouped.size().reindex(range(8)).fillna(0)
    return means.where(counts >= min_receivers)


def direction_chart(means_a, means_b, name_a, name_b):
    """Radar chart: distance from the centre = average SNR in that direction, one shape per frequency.
    The centre is the weakest SNR (not 0 dB), so WSPR's negative values plot too; ring labels show real dB."""
    fig = Figure(figsize=(4.6, 4.6))
    ax = _themed_axes(fig, polar=True)
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    seen = pd.concat([means_a, means_b]).dropna()
    base = min(0.0, float(np.floor(seen.min())) - 2) if len(seen) else 0.0
    angles = np.radians(np.arange(8) * 45)
    closed = np.append(angles, angles[0])
    for means, color, name in ((means_a, COLOR_A, name_a), (means_b, COLOR_B, name_b)):
        if not means.notna().any():
            continue
        r = (means - base).fillna(0).to_numpy()
        r = np.append(r, r[0])
        ax.plot(closed, r, color=color, linewidth=2.2, label=name)
        ax.fill(closed, r, color=color, alpha=0.18)
    ax.set_xticks(angles)
    ax.set_xticklabels(SECTOR_NAMES, color=COLOR_TIE, fontsize=12)
    ax.set_ylim(0, None)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v + base:.0f}"))
    ax.set_rlabel_position(22.5)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.18), ncol=2, frameon=False, labelcolor=COLOR_TIE)
    return fig


def best_direction(means):
    return f"{SECTOR_NAMES[int(means.idxmax())]} ({means.max():.0f} dB)" if means.notna().any() else "—"


RANGE_COL, CLEAR_COL = "95% range (dB)", "Clear?"


def _clear_word(clear):
    return {"B": "B ✓", "A": "A ✓", "": "not clear"}.get(clear, "few")


def head_to_head_table(shared, units, ranges=None):
    """Styled table of the skimmers that heard both frequencies, with the stronger side's SNR tinted. With `ranges`
    (compare_stats.receiver_ranges), each receiver's 95% range of B minus A and whether it is clear of zero."""
    k = KM_PER_MILE if units == "mi" else 1
    dist, col_a, col_b, col_d = f"Distance ({units})", "🔵 A SNR (dB)", "🟠 B SNR (dB)", "Gain B−A (dB)"
    view = pd.DataFrame({
        dist: (shared["km_a"] / k).round(0).astype(int),
        col_a: shared["snr_a"], col_b: shared["snr_b"], col_d: -shared["gap"],  # B's SNR minus A's: positive = B stronger
    }).sort_values(dist, ascending=False)
    view["Stronger"] = np.where(shared["gap"].reindex(view.index) > 0, "A",
                                np.where(shared["gap"].reindex(view.index) < 0, "B", "Tie"))
    columns = [dist, col_d, col_a, col_b, "Stronger"]
    if ranges is not None:
        r = ranges.reindex(view.index)
        view[RANGE_COL] = [f"{lo:+.1f} to {hi:+.1f}" if lo == lo else "" for lo, hi in zip(r["lo"], r["hi"])]
        view[CLEAR_COL] = [_clear_word(c) for c in r["clear"]]
        columns = [dist, col_d, RANGE_COL, CLEAR_COL, col_a, col_b, "Stronger"]
    view = view[columns]
    view.index.name = "Skimmer"

    def tint(row):
        style = [""] * len(row)
        for side, col, color in (("A", col_a, COLOR_A), ("B", col_b, COLOR_B)):
            if row["Stronger"] == side:
                style[view.columns.get_loc(col)] = f"background-color:{color}33;font-weight:600"
        return style
    return view.style.apply(tint, axis=1).format({col_a: "{:g}", col_b: "{:g}", col_d: signed, dist: "{:,}"})


def scoreboard_html(name_a, name_b, rows):
    """HTML table, one row per measure, with the winning cell highlighted.
    rows: (label, note, (value_a, note_a), (value_b, note_b), winner 'A'/'B'/None)"""
    def cell(side, value, note, winner):
        color = COLOR_A if side == "A" else COLOR_B
        won = winner == side
        style = f"background:{color}26;border-left:4px solid {color}" if won else "border-left:4px solid transparent"
        sub = f'<div style="opacity:.6;font-size:.8rem">{esc(note)}</div>' if note else ""
        return (f'<td style="padding:12px 16px;{style}"><span style="font-size:1.5rem;font-weight:{700 if won else 400}">'
                f'{esc(value)}</span>{" &nbsp;✔" if won else ""}{sub}</td>')

    body = "".join(
        f'<tr style="border-top:1px solid rgba(128,128,128,.25)"><td style="padding:12px 16px">{esc(label)}'
        f'<div style="opacity:.6;font-size:.8rem">{esc(note)}</div></td>{cell("A", *a, w)}{cell("B", *b, w)}</tr>'
        for label, note, a, b, w in rows)
    return (f'<table style="width:100%;border-collapse:collapse"><tr>'
            f'<th style="text-align:left;padding:8px 16px"></th>'
            f'<th style="text-align:left;padding:8px 16px;color:{COLOR_A}">🔵 {esc(name_a)}</th>'
            f'<th style="text-align:left;padding:8px 16px;color:{COLOR_B}">🟠 {esc(name_b)}</th></tr>{body}</table>')


def reach_bar_html(only_a, both, only_b):
    """One bar split into 'only A | both | only B', each segment as wide as its share of unique skimmers."""
    def seg(count, color, text_color, label):
        if not count:
            return ""
        return (f'<div title="{label}: {count}" style="flex:{count} 1 0;min-width:2.6rem;background:{color};'
                f'color:{text_color};padding:10px 0;text-align:center;font-weight:700;font-size:1.1rem">{count}</div>')

    bar = (seg(only_a, COLOR_A, "#fff", "Only A") + seg(both, "#6b7280", "#fff", "Both")
           + seg(only_b, COLOR_B, "#111", "Only B"))
    legend = (f'<span style="color:{COLOR_A}">■</span> Only A heard you: <b>{only_a}</b> &nbsp;&nbsp; '
              f'<span style="color:#6b7280">■</span> Heard both: <b>{both}</b> &nbsp;&nbsp; '
              f'<span style="color:{COLOR_B}">■</span> Only B heard you: <b>{only_b}</b>')
    return (f'<div style="display:flex;border-radius:8px;overflow:hidden;margin:6px 0 8px 0">{bar}</div>'
            f'<div style="font-size:.9rem">{legend}</div>')


def _style_axes(ax):
    ax.set_facecolor("none")
    for spine in ax.spines.values():
        spine.set_color(COLOR_TIE)
        spine.set_alpha(0.3)
    ax.tick_params(colors=COLOR_TIE, labelsize=8)
    ax.grid(color=COLOR_TIE, alpha=0.3)


def distance_chart(dist, names):
    """One row per distance range. Bars grow left where A is stronger and right where B is stronger, from a centre
    line that means 'equal'; the receiver counts sit at the right. Long paths usually mean low take-off angles."""
    rows = dist[(dist["a"] > 0) | (dist["b"] > 0)].reset_index(drop=True)
    short = {k: (v if len(v) <= 10 else v[:9].rstrip() + "…") for k, v in names.items()}  # long names would collide with the bars, so they are cut short
    cut = any(short[k] != names[k] for k in names)
    n_rows = max(len(rows), 1)
    fig = Figure(figsize=(6.4, 0.62 * n_rows + 1.5))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot()
    _style_axes(ax)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", labelsize=9, length=0)
    delta = rows["delta"].to_numpy(dtype=float) if len(rows) else np.array([])
    reach = float(np.nanmax(np.abs(delta))) if len(delta) and np.isfinite(delta).any() else 1.0
    reach = max(reach * 1.45, 3.0)
    y = np.arange(len(rows))
    left = rows["left"].fillna(0).astype(int) if "left" in rows else pd.Series(0, index=rows.index)
    for i, row in rows.iterrows():
        d, n = row["delta"], int(row["shared"])
        if (pd.isna(d) or n == 0) and left[i] and not pd.isna(row["left_delta"]):
            ld = row["left_delta"]  # only stations with too few reports heard both here: shown faint, not counted
            ax.barh(i, -ld, height=0.56, color=COLOR_TIE, alpha=0.3, edgecolor=COLOR_TIE, linewidth=0.8, linestyle=(0, (3, 2)))
            ax.annotate(f"{abs(ld):.1f} dB" if ld else "equal", (-ld, i), xytext=(6 if -ld >= 0 else -6, 0),
                        textcoords="offset points", ha="left" if -ld >= 0 else "right", va="center", fontsize=8,
                        color=COLOR_TIE, alpha=0.8)
            continue
        if pd.isna(d) or n == 0:
            ax.text(0, i, "no receiver heard both", ha="center", va="center", fontsize=8, color=COLOR_TIE, alpha=0.7)
            continue
        color = COLOR_A if d > 0 else COLOR_B if d < 0 else COLOR_TIE
        ax.barh(i, -d, height=0.56, color=color, alpha=0.9 if n >= 3 else 0.3, edgecolor="none")
        label = f"{abs(d):.1f} dB" if d else "equal"
        ax.annotate(label, (-d, i), xytext=(6 if -d >= 0 else -6, 0), textcoords="offset points",
                    ha="left" if -d >= 0 else "right", va="center", fontsize=8, color=COLOR_TIE)
    ax.axvline(0, color=COLOR_TIE, linewidth=1.2)
    ax.set_xlim(-reach, reach)
    ax.set_ylim(len(rows) - 0.5, -0.5)  # nearest range on top
    ax.set_yticks(y)
    ax.set_yticklabels(rows["label"] if len(rows) else [])
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{abs(v):g}"))
    ax.set_xlabel("dB stronger", fontsize=8, color=COLOR_TIE)
    # B is drawn to the right, so a positive A - B (A stronger) points left
    ax.text(0.0, 1.03, f"◀  {short['A']}\nstronger", transform=ax.transAxes, ha="left", va="bottom",
            fontsize=9, color=COLOR_A, fontweight="bold", linespacing=1.15)          # two lines each, so two long names can never run into each other over the centre line
    ax.text(1.0, 1.03, f"{short['B']}  ▶\nstronger", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=9, color=COLOR_B, fontweight="bold", linespacing=1.15, multialignment="right")
    for i, row in rows.iterrows():
        both = (f"{int(row['shared'])} heard both" + (f" (+{left[i]} few reports)" if left[i] else "")
                if int(row["shared"]) or not left[i] else f"{left[i]} heard both, few reports")
        ax.text(1.03, i, f"heard by {short['A']} {int(row['a'])} · {short['B']} {int(row['b'])}\n{both}",
                transform=ax.get_yaxis_transform(), ha="left", va="center", fontsize=7.5, color=COLOR_TIE)
    if cut:     # a name that was cut short is written out in full under the chart
        key = f"A = {names['A']}  ·  B = {names['B']}"
        fig.text(0.02, 0.012, key if len(key) <= 90 else key[:89] + "…", fontsize=7.5, color=COLOR_TIE, va="bottom")
    fig.subplots_adjust(left=0.2, right=0.62, top=0.82, bottom=0.26 if cut else 0.18)
    return fig


def relative_gain_chart(shared, names, units, by="direction"):
    """Relative gain (B's SNR minus A's SNR at the same receiver) of every receiver that heard both, against its direction
    or its distance from you. Above the zero line B was stronger, below it A was."""
    k = KM_PER_MILE if units == "mi" else 1
    gain = -shared["gap"]
    fig = Figure(figsize=(5.4, 3.3))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot()
    _style_axes(ax)
    if by == "direction":
        x = shared["bearing_a"]
        ax.set_xlim(0, 360)
        ax.set_xticks(range(0, 361, 45))
        ax.set_xticklabels(["N", "NE", "E", "SE", "S", "SW", "W", "NW", "N"])
        ax.set_xlabel("Direction from your station", fontsize=9, color=COLOR_TIE)
    else:
        x = shared["km_a"] / k
        ax.set_xlim(0, float(x.max()) * 1.05 if len(x) else 1)
        ax.set_xlabel(f"Distance from your station ({units})", fontsize=9, color=COLOR_TIE)
    colors = np.where(gain > 0, COLOR_B, np.where(gain < 0, COLOR_A, COLOR_TIE))
    ax.scatter(x, gain, c=colors, s=24, alpha=0.8, linewidths=0, zorder=3)
    ax.axhline(0, color=COLOR_TIE, linestyle="--", linewidth=1, zorder=2)
    mean = float(gain.mean())
    ax.axhline(mean, color="#6b7280", linewidth=1.5, zorder=2)  # a mid grey: it has to show on a light page, a dark one and a PDF
    ax.text(0.99, 0.02 if mean >= 0 else 0.98, f"average {mean:+.1f} dB", transform=ax.transAxes, fontsize=8,
            color=COLOR_TIE, ha="right", va="bottom" if mean >= 0 else "top")
    span = float(max(abs(gain.max()), abs(gain.min()), 2)) * 1.15
    ax.set_ylim(-span, span)
    ax.set_ylabel("Relative gain, B − A (dB)", fontsize=9, color=COLOR_TIE)
    ax.text(0.01, 0.97, f"{names['B']} stronger", transform=ax.transAxes, color=COLOR_B, fontsize=8, va="top")
    ax.text(0.01, 0.03, f"{names['A']} stronger", transform=ax.transAxes, color=COLOR_A, fontsize=8, va="bottom")
    fig.tight_layout()
    return fig


def _linear_db(snr):
    """The average power of a set of dB reports, in dB: 10 x log10 of the mean of 10 ^ (dB / 10)."""
    return float(10 * np.log10(np.mean(10 ** (np.asarray(snr, dtype=float) / 10))))


def _gain_interval(snr_a, snr_b):
    """B minus A at one receiver with its 95% range: compare_stats.welch_interval."""
    return welch_interval(snr_a, snr_b)


_OCTANT_NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
RANGE_PICK = "pick"         # the name of the click selection in the 95% range charts
TOOLTIP_HTML = "<b>{receiver}</b><br/>{tip_gain}<br/>{verdict}<br/>{tip_where}"  # fixed: the fields are filled in as plain text


def _hex_rgb(colour, alpha=230):
    return [int(colour[k:k + 2], 16) for k in (1, 3, 5)] + [alpha]


def range_rows(shared, ranges, names, units, locs=None):
    """One row per receiver for the 95% range charts: where it is, its B minus A with the range, and a verdict word and colour.
    Sorted by direction (N, NE, ... NW) and then by bearing. With `locs`, its lat and lon too (receivers without a place are left out)."""
    k = KM_PER_MILE if units == "mi" else 1
    r = ranges.join(shared[["km_a", "bearing_a"]], how="inner").dropna(subset=["mean_gain"])
    verdict = {"B": f"{names['B']} clearly stronger", "A": f"{names['A']} clearly stronger", "": "can't tell (range crosses 0)"}
    colour = {"B": COLOR_B, "A": COLOR_A, "": COLOR_TIE}
    rows = pd.DataFrame({
        "receiver": r.index.astype(str),
        "octant_i": [int(((b + 22.5) % 360) // 45) for b in r["bearing_a"]],
        "bearing": r["bearing_a"].round(0),
        "dist": (r["km_a"] / k).round(0).astype(int),
        "gain": r["mean_gain"].round(1), "lo": r["lo"].round(1), "hi": r["hi"].round(1),
        "n_a": r["n_a"].astype(int), "n_b": r["n_b"].astype(int),
        "verdict": [verdict.get(c, f"too few reports for a range") if pd.notna(c) else "too few reports for a range" for c in r["clear"]],
        "colour": [colour.get(c, COLOR_TIE) if pd.notna(c) else COLOR_TIE for c in r["clear"]],
    })
    rows["octant"] = [_OCTANT_NAMES[i] for i in rows["octant_i"]]
    rows["label"] = [f"{c} \u00b7 {d:,} {units}" for c, d in zip(rows["receiver"], rows["dist"])]
    rows["range"] = [f"{lo:+.1f} to {hi:+.1f} dB" if lo == lo else "too few reports" for lo, hi in zip(rows["lo"], rows["hi"])]
    rows["text"] = [f"{g:+.1f} dB ({rg}) \u00b7 {v} \u00b7 {d:,} {units} {o} \u00b7 {na} reports on A, {nb} on B"
                    for g, rg, v, d, o, na, nb in zip(rows["gain"], rows["range"], rows["verdict"], rows["dist"], rows["octant"],
                                                       rows["n_a"], rows["n_b"])]
    rows["tip_gain"] = [f"{g:+.1f} dB ({rg})" for g, rg in zip(rows["gain"], rows["range"])]
    rows["tip_where"] = [f"{d:,} {units} {o} · {na} reports on A, {nb} on B"
                         for d, o, na, nb in zip(rows["dist"], rows["octant"], rows["n_a"], rows["n_b"])]
    if locs is not None:
        places = [skimmer_location(c, locs) for c in rows["receiver"]]
        rows["lat"] = [p[0] if p else np.nan for p in places]
        rows["lon"] = [p[1] if p else np.nan for p in places]
        rows = rows.dropna(subset=["lat", "lon"])
    return rows.sort_values(["octant_i", "bearing"]).reset_index(drop=True)


_POLAR_RINGS = {"mi": [100, 300, 1000, 3000, 10000], "km": [150, 500, 1500, 5000, 15000]}


def receiver_polar_chart(rows, names, units, size=420):
    """Altair chart of the receivers around you: direction around the circle (N up), distance outward on a log scale, colour = B minus A
    (A's colour through grey to B's). A receiver whose 95% range crosses zero, or has too few reports, is faint. Click a dot to pick that
    receiver (the selection is named RANGE_PICK)."""
    import altair as alt
    rings = _POLAR_RINGS["mi" if units == "mi" else "km"]
    inner = rings[0] / 2
    far = max(float(rows["dist"].max()) if len(rows) else rings[1], rings[1]) * 1.15
    outer = next((r for r in rings if r >= far), far)

    def radius(d):
        return math.log10(max(d, inner) / inner) / math.log10(outer / inner)

    data = rows.assign(
        r=[radius(d) for d in rows["dist"]],
        sure=[0.95 if v.endswith("clearly stronger") else 0.35 for v in rows["verdict"]])
    data["x"] = data["r"] * np.sin(np.radians(data["bearing"]))
    data["y"] = data["r"] * np.cos(np.radians(data["bearing"]))
    ring_pts = pd.DataFrame([{"ring": d, "i": i, "x": radius(d) * math.sin(math.radians(a)), "y": radius(d) * math.cos(math.radians(a))}
                             for d in rings if d <= outer for i, a in enumerate(range(0, 361, 5))])
    ring_lab = pd.DataFrame([{"x": radius(d) * math.sin(math.radians(12)), "y": radius(d) * math.cos(math.radians(12)),
                              "t": f"{d:,} {units}"} for d in rings if d <= outer])
    spokes = pd.DataFrame([{"s": k, "x": v * 1.0 * math.sin(math.radians(k * 45)), "y": v * 1.0 * math.cos(math.radians(k * 45))}
                           for k in range(8) for v in (0, 1)])
    compass = pd.DataFrame([{"x": 1.1 * math.sin(math.radians(k * 45)), "y": 1.1 * math.cos(math.radians(k * 45)), "t": _OCTANT_NAMES[k]}
                            for k in range(8)])
    span = float(np.nanmax(np.abs(data["gain"]))) if len(data) else 1.0
    span = min(max(math.ceil(span * 0.7), 2), 15)  # full colour from about two thirds of the biggest gain, so most dots read clearly
    xs = alt.Scale(domain=[-1.2, 1.2], nice=False)
    ys = alt.Scale(domain=[-1.2, 1.2], nice=False)
    X = lambda f: alt.X(f, scale=xs, axis=None)  # noqa: E731
    Y = lambda f: alt.Y(f, scale=ys, axis=None)  # noqa: E731
    grid = dict(color=COLOR_TIE, opacity=0.35, strokeWidth=0.8)
    pick = alt.selection_point(name=RANGE_PICK, fields=["receiver"], on="click", clear="dblclick")
    layers = [
        alt.Chart(ring_pts).mark_line(**grid).encode(x=X("x:Q"), y=Y("y:Q"), detail="ring:N", order="i:Q"),
        alt.Chart(spokes).mark_line(**grid).encode(x=X("x:Q"), y=Y("y:Q"), detail="s:N"),
        alt.Chart(ring_lab).mark_text(color=COLOR_TIE, fontSize=9, align="left", dx=2).encode(x=X("x:Q"), y=Y("y:Q"), text="t:N"),
        alt.Chart(compass).mark_text(color=COLOR_TIE, fontSize=12, fontWeight="bold").encode(x=X("x:Q"), y=Y("y:Q"), text="t:N"),
        alt.Chart(pd.DataFrame({"x": [0], "y": [0]})).mark_point(shape="cross", color="white", size=60).encode(x=X("x:Q"), y=Y("y:Q")),
        alt.Chart(data).mark_circle(size=75, stroke="white", strokeWidth=0.6, cursor="pointer").encode(
            x=X("x:Q"), y=Y("y:Q"),
            color=alt.Color("gain:Q", scale=alt.Scale(domain=[-span, 0, span], range=[COLOR_A, COLOR_TIE, COLOR_B], interpolate="rgb",
                                            clamp=True),
                            legend=None),  # a legend squeezes the circle out of round: the caption gives the key
            opacity=alt.Opacity("sure:Q", scale=None),
            tooltip=[alt.Tooltip("receiver:N", title="Receiver"), alt.Tooltip("text:N", title="B \u2212 A")]).add_params(pick),
    ]
    return alt.layer(*layers).properties(width=size, height=size).configure_view(stroke=None)


def receiver_rows_chart(rows, names, width=680):
    """Altair chart, one row per receiver grouped by direction: a dot at its B minus A and a bar for its 95% range, coloured by whether
    the range is clear of zero. Click a row to pick that receiver (the selection is named RANGE_PICK)."""
    import altair as alt
    pick = alt.selection_point(name=RANGE_PICK, fields=["receiver"], on="click", clear="dblclick")
    domain = [f"{names['B']} clearly stronger", f"{names['A']} clearly stronger", "can't tell (range crosses 0)",
              "too few reports for a range"]
    colour = alt.Color("verdict:N", scale=alt.Scale(domain=domain, range=[COLOR_B, COLOR_A, COLOR_TIE, COLOR_TIE]),
                       legend=alt.Legend(title=None, orient="top", direction="horizontal", columns=2, labelLimit=400))
    y = alt.Y("label:N", sort=alt.EncodingSortField("order"), title=None, axis=alt.Axis(labelLimit=220, ticks=False, domain=False, labelOverlap=False))
    tip = [alt.Tooltip("receiver:N", title="Receiver"), alt.Tooltip("text:N", title="B \u2212 A")]
    data = rows.assign(order=range(len(rows)))
    lo_all = float(np.nanmin([data["lo"].min(), data["gain"].min(), 0])) if len(data) else -1.0
    hi_all = float(np.nanmax([data["hi"].max(), data["gain"].max(), 0])) if len(data) else 1.0
    pad = max(hi_all - lo_all, 2) * 0.06
    x = alt.X("gain:Q", title="B \u2212 A (dB) \u00b7 dot = average \u00b7 bar = 95% range",
              scale=alt.Scale(domain=[lo_all - pad, hi_all + pad], nice=False))
    base = alt.Chart()
    # a thick see-through copy of each bar, on top, so a row is easy to click
    bars = base.mark_rule(strokeWidth=3, strokeCap="round").encode(x=alt.X("lo:Q"), x2="hi:Q", y=y, color=colour, tooltip=tip)
    dots = base.mark_circle(size=70, cursor="pointer").encode(x=x, y=y, color=colour, tooltip=tip)
    hit = base.mark_rule(strokeWidth=16, opacity=0.01, cursor="pointer").encode(x=alt.X("lo:Q"), x2="hi:Q", y=y, color=colour,
                                                                                 tooltip=tip).add_params(pick)
    zero = base.mark_rule(strokeDash=[4, 4], color=COLOR_TIE).encode(x=alt.datum(0))
    layered = alt.layer(zero, bars, dots, hit).properties(height=alt.Step(22), width=width)  # the see-through bar on top takes the clicks
    return layered.facet(row=alt.Row("octant:N", sort=_OCTANT_NAMES, title=None,
                                      header=alt.Header(labelAngle=0, labelAlign="left", labelFontWeight="bold", labelFontSize=13)),
                         data=data).resolve_scale(y="independent").configure_view(stroke=None)


def _fit_view(lats, lons, width, height):
    """A pydeck view (centre and zoom) that shows every point on a web-Mercator map `width` by `height` pixels, with a margin."""
    import pydeck as pdk
    merc = lambda la: math.degrees(math.log(math.tan(math.pi / 4 + math.radians(max(min(la, 85), -85)) / 2)))  # noqa: E731
    s, n, w, e = min(lats), max(lats), min(lons), max(lons)
    zx = math.log2(width * 360 / (512 * max(e - w, 0.5)))  # deck.gl: the world is 512 pixels wide at zoom 0
    zy = math.log2(height * 360 / (512 * max(merc(n) - merc(s), 0.5)))
    mid = math.degrees(2 * math.atan(math.exp(math.radians((merc(n) + merc(s)) / 2))) - math.pi / 2)
    return pdk.ViewState(latitude=mid, longitude=(w + e) / 2, zoom=max(0.5, min(zx, zy, 9) - 0.35))


def receiver_map_deck(rows, home, width=560, height=600, map_style=None):
    """pydeck map of the receivers, each dot coloured like the 95% range chart, with a faint line from home. Point at a dot for its
    numbers; click it to pick that receiver (the layer is named RANGE_PICK)."""
    import pydeck as pdk
    data = rows.assign(fill=[_hex_rgb(c) for c in rows["colour"]])
    lines = data.assign(home_lon=home[1], home_lat=home[0], line=[_hex_rgb(c, 70) for c in data["colour"]])
    view = _fit_view(list(data["lat"]) + [home[0]], list(data["lon"]) + [home[1]], width, height)
    layers = [
        pdk.Layer("LineLayer", lines, get_source_position=["home_lon", "home_lat"], get_target_position=["lon", "lat"],
                  get_color="line", get_width=1.2, pickable=False),
        pdk.Layer("ScatterplotLayer", data, id=RANGE_PICK, get_position=["lon", "lat"], get_fill_color="fill",
                  get_line_color=[255, 255, 255, 220], stroked=True, line_width_min_pixels=1, get_radius=20000,
                  radius_min_pixels=6, radius_max_pixels=9, pickable=True, auto_highlight=True),
        pdk.Layer("ScatterplotLayer", pd.DataFrame({"lon": [home[1]], "lat": [home[0]]}), get_position=["lon", "lat"],
                  get_fill_color=[255, 255, 255, 255], get_line_color=[0, 0, 0, 255], stroked=True, line_width_min_pixels=1,
                  get_radius=20000, radius_min_pixels=7, radius_max_pixels=10, pickable=False),
    ]
    return pdk.Deck(layers=layers, initial_view_state=view, map_style=map_style,
                    tooltip={"html": TOOLTIP_HTML, "style": {"fontSize": "12px"}})  # the map shows each value as text


def receiver_time_chart(spots_a, spots_b, receiver, names, offset=0.0, linear=True):
    """Every report from one receiver against time, A in blue and B in orange, with a line at each antenna's average. In a test
    run in long blocks the blocks are shaded so you can see when each antenna was connected."""
    a = spots_a[spots_a["spotter"] == receiver].sort_values("time")
    b = spots_b[spots_b["spotter"] == receiver].sort_values("time")
    snr_a, snr_b = a["snr"].to_numpy(float), b["snr"].to_numpy(float) + offset
    fig = Figure(figsize=(8.0, 3.7))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot()
    _style_axes(ax)
    # the stretches of time each antenna was connected, shaded when they are long (blocks), not when they alternate every 2 minutes
    seq = sorted([(t, "A") for t in spots_a["time"].unique()] + [(t, "B") for t in spots_b["time"].unique()])
    runs = []
    for t, who in seq:
        if runs and runs[-1][0] == who:
            runs[-1][2] = t
        else:
            runs.append([who, t, t])
    if runs and len(seq) / len(runs) >= 3:
        for who, start, end in runs:
            ax.axvspan(pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(minutes=2),
                       color=COLOR_A if who == "A" else COLOR_B, alpha=0.07, linewidth=0, zorder=0)
    for t_, s_, color, label in ((a["time"], snr_a, COLOR_A, names["A"]), (b["time"], snr_b, COLOR_B, names["B"])):
        if not len(s_):
            continue
        avg = _linear_db(s_) if linear else float(np.median(s_))
        ax.scatter(t_, s_, color=color, s=30, alpha=0.8, linewidths=0, zorder=3, label=f"{label} ({len(s_)} reports)")
        ax.axhline(avg, color=color, linewidth=1.6, alpha=0.85, zorder=2)
    ax.set_ylabel("SNR (dB)", fontsize=9, color=COLOR_TIE)
    ax.set_xlabel("UTC", fontsize=9, color=COLOR_TIE)
    _time_axis(ax, pd.concat([a["time"], b["time"]]))
    ax.grid(color=COLOR_TIE, alpha=0.2)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.14), ncol=2, frameon=False, labelcolor=COLOR_TIE, fontsize=9)
    fig.tight_layout()
    return fig


def gain_over_time_chart(windows, names, receiver=None):
    """Relative gain (B minus A) in each time window: a bar for the average over all stations with its 95% range, and a line
    for one picked receiver. Shows whether the answer drifts, for example when the band opens during a long test."""
    fig = Figure(figsize=(8.0, 3.6))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot()
    _style_axes(ax)
    x = np.arange(len(windows))
    mean = windows["mean"].to_numpy(float)
    colors = [COLOR_B if v >= 0 else COLOR_A for v in np.nan_to_num(mean)]
    err = np.vstack([np.nan_to_num(mean - windows["lo"].to_numpy(float)), np.nan_to_num(windows["hi"].to_numpy(float) - mean)])
    ax.bar(x, np.nan_to_num(mean), width=0.6, color=colors, alpha=0.55, zorder=2,
           label=f"All stations (average, 95% range)")
    ax.errorbar(x, np.nan_to_num(mean), yerr=err, fmt="none", ecolor=COLOR_TIE, elinewidth=1.2, capsize=4, zorder=3)
    for xi, v, n in zip(x, mean, windows["n"]):
        if not np.isnan(v):
            ax.text(xi, 0.12 if v >= 0 else -0.12, f"{v:+.1f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=8,
                    color=COLOR_TIE, zorder=4)  # at the foot of the bar, clear of the line and its labels
    if receiver is not None and windows["one"].notna().any():
        ax.plot(x, windows["one"].to_numpy(float), color="#16a34a", marker="o", markersize=6, linewidth=1.8, zorder=5,
                label=f"{receiver}")
        for xi, v in zip(x, windows["one"].to_numpy(float)):
            if not np.isnan(v):
                ax.annotate(f"{v:+.1f}", (xi, v), textcoords="offset points", xytext=(8, 6), fontsize=8, color="#16a34a", zorder=6)
    ax.axhline(0, color=COLOR_TIE, linestyle="--", linewidth=1, zorder=1)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{s:%H:%M}\u2013{e:%H:%M}" for s, e in zip(windows["start"], windows["end"])], fontsize=8)
    ax.set_ylabel("Relative gain, B \u2212 A (dB)", fontsize=9, color=COLOR_TIE)
    ax.set_xlabel("UTC time window", fontsize=9, color=COLOR_TIE)
    ax.grid(axis="y", color=COLOR_TIE, alpha=0.2, zorder=0)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.16), ncol=2, frameon=False, labelcolor=COLOR_TIE, fontsize=9)
    fig.tight_layout()
    return fig


def slider_trend_chart(trend, chosen=None, opened=None):
    """The result at each setting of the minimum-reports slider, to see whether it has converged. One vertical scale, gain in dB
    (B minus A): the average gain and the pair-by-pair signal advantage as lines, and the band from the smallest to the biggest
    gain at any one receiver. When that band stops jumping and the lines flatten, the result has settled. A strip underneath gives
    the receivers each setting rests on. `chosen` marks where the slider is now and `opened` where it opened."""
    t = trend.reset_index(drop=True)
    x = t["reports"].to_numpy(float)
    gap = float(np.min(np.diff(x))) if len(x) > 1 else 1.0  # settings are 1 apart for a short test, 5 or more for a long one
    avg, sig = t["average"].to_numpy(float), t["signal"].to_numpy(float)
    low, high = t["smallest"].to_numpy(float), t["biggest"].to_numpy(float)
    lines = np.concatenate([avg, sig[~np.isnan(sig)]])
    y_lo = max(np.nanmin(low), np.nanmin(lines) - 8)  # one far-out receiver must not squash the lines, so the band is cut off here
    y_hi = min(np.nanmax(high), np.nanmax(lines) + 8)
    y_lo, y_hi = min(y_lo, np.nanmin(lines) - 1), max(y_hi, np.nanmax(lines) + 1)
    fig = Figure(figsize=(8.0, 4.8))
    fig.patch.set_alpha(0)
    grid = fig.add_gridspec(2, 1, height_ratios=[3.4, 1], hspace=0.1)
    ax, strip = fig.add_subplot(grid[0]), fig.add_subplot(grid[1], sharex=None)
    _style_axes(ax)
    _style_axes(strip)
    pair = "#7c3aed"
    ax.fill_between(x, np.clip(low, y_lo, y_hi), np.clip(high, y_lo, y_hi), color=COLOR_TIE, alpha=0.22, linewidth=0, zorder=1,
                    label="Smallest to biggest gain at one receiver")
    ax.plot(x, avg, color=COLOR_B, marker="o", markersize=6, linewidth=2, zorder=4, label="Average gain")
    if not np.isnan(sig).all():
        ax.plot(x, sig, color=pair, marker="s", markersize=5, linewidth=1.6, linestyle="--", zorder=3,
                label="Signal advantage (the summary's number)")
    for xi, lo_, hi_ in zip(x, low, high):  # say so where the band was cut off
        if lo_ < y_lo:
            ax.annotate(f"{lo_:+.0f} \u25bc", (xi, y_lo), textcoords="offset points", xytext=(0, 3), ha="center", fontsize=7,
                        color=COLOR_TIE)
        if hi_ > y_hi:
            ax.annotate(f"{hi_:+.0f} \u25b2", (xi, y_hi), textcoords="offset points", xytext=(0, -10), ha="center", fontsize=7,
                        color=COLOR_TIE)
    for xi, a, g in zip(x, avg, sig):  # the higher line's number goes above its point, the lower one's below
        sig_up = not np.isnan(g) and g >= a
        ax.annotate(f"{a:+.1f}", (xi, a), textcoords="offset points", xytext=(0, -13 if sig_up else 7), ha="center", fontsize=8,
                    color=COLOR_B, zorder=6)
        if not np.isnan(g):
            ax.annotate(f"{g:+.1f}", (xi, g), textcoords="offset points", xytext=(0, 7 if sig_up else -13), ha="center", fontsize=8,
                        color=pair, zorder=6)
    ax.axhline(0, color=COLOR_TIE, linestyle="--", linewidth=1, zorder=0)
    for value, text, style in ((opened, "opens here", ":"), (chosen, "slider now", "-")):
        if value is not None and value in x and not (text == "opens here" and opened == chosen):
            ax.axvline(value, color=COLOR_TIE, linestyle=style, linewidth=1.4, zorder=2)
            ax.annotate(text, (value, y_hi), textcoords="offset points", xytext=(4, -11), fontsize=8, color=COLOR_TIE)
    ax.set_ylim(y_lo, y_hi)
    ax.set_xlim(x.min() - 0.6 * gap, x.max() + 0.6 * gap)
    ax.set_ylabel("Gain, B \u2212 A (dB)", fontsize=9, color=COLOR_TIE)
    ax.tick_params(labelbottom=False)
    ax.grid(axis="y", color=COLOR_TIE, alpha=0.2, zorder=0)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, frameon=False, labelcolor=COLOR_TIE, fontsize=8)
    counts = t["receivers"].to_numpy(float)
    strip.bar(x, counts, width=0.6 * gap, color=COLOR_TIE, alpha=0.5, zorder=2)
    for xi, n in zip(x, counts):
        strip.annotate(f"{int(n)}", (xi, n), textcoords="offset points", xytext=(0, 2), ha="center", fontsize=8, color=COLOR_TIE)
    strip.set_xlim(ax.get_xlim())
    strip.set_ylim(0, counts.max() * 1.45)
    strip.set_yticks([])
    strip.set_xticks(x)
    strip.set_xticklabels([f"{int(v)}" for v in x], fontsize=8)
    strip.set_ylabel("Receivers", fontsize=9, color=COLOR_TIE)
    strip.set_xlabel("Reports needed on each antenna (the slider)", fontsize=9, color=COLOR_TIE)
    fig.subplots_adjust(left=0.09, right=0.98, top=0.9, bottom=0.14)
    return fig


def paired_scatter(shared, names):
    """One dot per receiver that heard both: A's SNR across, B's up. Above the dashed line B was stronger."""
    fig = Figure(figsize=(4.4, 4.4))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot()
    _style_axes(ax)
    lo = float(min(shared["snr_a"].min(), shared["snr_b"].min())) - 2
    hi = float(max(shared["snr_a"].max(), shared["snr_b"].max())) + 2
    ax.plot([lo, hi], [lo, hi], color=COLOR_TIE, linestyle="--", linewidth=1)
    colors = np.where(shared["gap"] > 0, COLOR_A, np.where(shared["gap"] < 0, COLOR_B, COLOR_TIE))
    ax.scatter(shared["snr_a"], shared["snr_b"], c=colors, s=26, alpha=0.75, linewidths=0)
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_aspect("equal")
    ax.set_xlabel(f"{names['A']} SNR (dB)", color=COLOR_A, fontsize=9)
    ax.set_ylabel(f"{names['B']} SNR (dB)", color=COLOR_B, fontsize=9)
    ax.text(0.04, 0.95, f"{names['B']} stronger", transform=ax.transAxes, color=COLOR_B, fontsize=8, va="top")
    ax.text(0.96, 0.05, f"{names['A']} stronger", transform=ax.transAxes, color=COLOR_A, fontsize=8, ha="right")
    return fig


def _time_axis(ax, times):
    """Readable clock labels on a time axis. A one-day run shows just the clock time, with the date in the axis label; a run over
    several days puts a short date under the clock time where the day changes. (A full date on every label ran together.)"""
    stamps = pd.to_datetime(pd.Series(times))
    locator = mdates.AutoDateLocator(minticks=4, maxticks=8)
    ax.xaxis.set_major_locator(locator)
    if stamps.dt.date.nunique() == 1:
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
        ax.set_xlabel(f"UTC time, {stamps.min():%d %b %Y}", color=COLOR_TIE, fontsize=8)
    else:
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator, show_offset=False))
        ax.set_xlabel("UTC time", color=COLOR_TIE, fontsize=8)


def _gap_text(minutes):
    return f"{minutes / 60:.1f} h later" if minutes >= 120 else f"{minutes:.0f} min later"


def timeline_chart(spots_a, spots_b, names):
    """SNR of every spot over time, with each transmission's median as a dot: shows when each side was connected and
    whether conditions drifted while you tested. Transmissions are placed side by side in order, so a short test fills
    the chart and a long pause (between two rounds, say) shrinks to a marked gap instead of leaving the dots in two thin
    stripes. A very long run (over 80 transmissions) is drawn on the real clock instead."""
    fig = Figure(figsize=(9.5, 2.9))
    fig.patch.set_alpha(0)
    ax = fig.add_subplot()
    _style_axes(ax)
    times = [pd.Timestamp(t) for t in np.sort(pd.concat([spots_a["time"], spots_b["time"]]).unique())]
    if len(times) > 80:
        for spots, color, name in ((spots_a, COLOR_A, names["A"]), (spots_b, COLOR_B, names["B"])):
            if spots.empty:
                continue
            ax.scatter(spots["time"], spots["snr"], s=5, color=color, alpha=0.18, linewidths=0)
            med = spots.groupby("time")["snr"].median()
            ax.plot(med.index, med.to_numpy(), linestyle="none", marker="o", markersize=4, color=color, label=name)
        _time_axis(ax, times)
        fig.subplots_adjust(bottom=0.2)
    else:
        steps = [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:]) if b > a]
        typical = float(np.median(steps)) if steps else 0.0
        pos, x, gaps = {times[0]: 0.0}, 0.0, []
        for before, t in zip(times, times[1:]):
            gap = (t - before).total_seconds() / 60
            if typical and gap > max(3 * typical, 6):  # a long pause: leave a small marked gap, not hours of empty axis
                gaps.append((x + 1.0, gap))
                x += 1.0
            x += 1.0
            pos[t] = x
        shared = set(spots_a["time"]) & set(spots_b["time"])  # both sides at the same moment: nudge them apart
        few = len(times) <= 12
        for spots, color, name, side in ((spots_a, COLOR_A, names["A"], -1), (spots_b, COLOR_B, names["B"], 1)):
            if spots.empty:
                continue
            shift = lambda t: pos[t] + (0.14 * side if t in shared else 0.0)  # noqa: E731
            ax.scatter(spots["time"].map(shift), spots["snr"], s=16 if few else 7, color=color, alpha=0.2, linewidths=0)
            med = spots.groupby("time")["snr"].median()
            ax.plot([shift(t) for t in med.index], med.to_numpy(), linestyle="none", marker="o",
                    markersize=8 if few else 5, color=color, label=name)
        for gx, gap in gaps:
            ax.axvline(gx - 0.0, color=COLOR_TIE, linestyle=":", alpha=0.6, linewidth=1)
            ax.text(gx, 1.0, _gap_text(gap), transform=ax.get_xaxis_transform(), ha="center", va="bottom",
                    fontsize=7, color=COLOR_TIE)
        multi_day = times[0].date() != times[-1].date()
        every = max(1, int(np.ceil(len(times) / 16)))
        shown = times[::every]
        ax.set_xticks([pos[t] for t in shown])
        ax.set_xticklabels([f"{t:%d %b %H:%M}" if multi_day else f"{t:%H:%M}" for t in shown],
                           rotation=0 if len(shown) <= 10 else 45, ha="center" if len(shown) <= 10 else "right")
        ax.set_xlim(-0.8, max(pos.values()) + 0.8)
        ax.set_xlabel("UTC time of each transmission", color=COLOR_TIE, fontsize=8)
    ax.set_ylabel("SNR (dB)", color=COLOR_TIE, fontsize=8)
    ax.legend(frameon=False, fontsize=8, labelcolor=COLOR_TIE, ncol=2, loc="upper right")
    return fig


def breakdown_table(df, names, first_col, noun):
    """Styled distance / direction table: receivers per side, those that heard both, the SNR gap, and who is better."""
    left = df["left"].fillna(0).astype(int) if "left" in df else pd.Series(0, index=df.index)

    def signed(v):
        return "–" if pd.isna(v) or abs(v) < 0.05 else f"{'A' if v > 0 else 'B'} +{abs(v):.1f}"
    # stations the Receiver by receiver setting left out (too few reports) are counted after a +, and where they alone heard
    # both, their figure is shown in brackets: there, but not part of the result
    both = [f"{int(n)} (+{k} few)" if k else f"{int(n)}" for n, k in zip(df["shared"], left)]
    stronger = [f"({signed(ld)}, few reports)" if not n and k and not pd.isna(ld) else signed(v)
                for n, k, v, ld in zip(df["shared"], left, df["delta"], df["left_delta"] if "left_delta" in df else [math.nan] * len(df))]
    better = df["call"].map({"A": names["A"], "B": names["B"]}).fillna("–")
    better = better + np.where(df["basis"] == "more receivers", f" (more {noun}s)", "")
    view = pd.DataFrame({
        first_col: df["label"],
        names["A"]: df["a"], names["B"]: df["b"], "Both": both,
        "Stronger by (dB)": stronger,
        "Better": better,
    })

    def tint(row):
        color = {"A": COLOR_A, "B": COLOR_B}.get(df.loc[row.name, "call"])
        style = [""] * len(row)
        if color:
            style[list(row.index).index("Better")] = f"background-color:{color}33;font-weight:600"
        return style
    return view.style.apply(tint, axis=1)


_CARD_CSS = """<style>.sumcard{border:1px solid var(--edge);border-left:6px solid var(--side);background:var(--tint);border-radius:10px;padding:12px 18px 14px 16px;margin:0 0 8px 0}
.sumcard .lb{font-size:.7rem;letter-spacing:.1em;text-transform:uppercase;font-weight:700;opacity:.65;margin-bottom:2px}.sumcard .hd{font-size:1.15rem;line-height:1.45}
.sumcard .bt{display:flex;flex-wrap:wrap;gap:8px 10px;margin-top:10px}.sumcard .bt>details[open]{flex:1 1 100%;min-width:0}
.sumcard .bt>details>summary{display:inline-block;list-style:none;cursor:pointer;border:1px solid rgba(128,128,128,.6);border-radius:8px;padding:5px 13px;font-size:.9rem}
.sumcard .bt>details>summary::-webkit-details-marker{display:none}.sumcard .bt>details>summary:hover{filter:brightness(1.15)}
.sumcard .bt>details.main>summary{background:var(--side);border-color:var(--side);color:var(--ink);font-weight:700}
.sumcard .bt>details>summary .shut,.sumcard .bt>details[open]>summary .open{display:inline}.sumcard .bt>details>summary .open,.sumcard .bt>details[open]>summary .shut{display:none}
.sumcard .in{margin-top:12px;font-size:.95rem}.sumcard .in ul{list-style:none;padding:0;margin:12px 0 0 0}.sumcard .in li{margin:7px 0}.sumcard .sm{font-size:.85rem;opacity:.8;margin:6px 0}</style>"""


def summary_card_html(v, numbers="", setup="", pictures=""):
    """The overall answer in a card tinted for the winner (blue = A, orange = B, grey = neither), labelled Summary. The answer itself always shows; one button opens the rest of it
    (`numbers`, the tiles as HTML, the evidence line by line, the warnings and `setup`, what was assumed), the other `pictures`, what the pictures above mean (markdown with **bold**
    and *italic* only)."""
    color, ink = {"A": (COLOR_A, "#ffffff"), "B": (COLOR_B, "#16100b")}.get(v["winner"], (COLOR_TIE, "#16100b"))
    points = "".join(f"<li>{icon} {_bold(text)}</li>" for icon, text in v["points"])
    notes = "".join(f'<div class="sm">⚠️ {_bold(c)}</div>' for c in v["caveats"])
    if v.get("selection"):      # the counts behind the receivers used: there when wanted, folded so the summary stays short
        notes += ('<details class="sm"><summary style="cursor:pointer">How receivers were selected</summary>'
                  + "".join(f'<div style="margin-top:6px">{_bold(c)}</div>' for c in v["selection"]) + "</details>")
    if setup:
        notes += f'<div class="sm">{_bold(setup)}</div>'

    def button(kind, shut, opened, inside):
        return (f'<details class="{kind}"><summary><span class="shut">▾ {shut}</span><span class="open">▴ {opened}</span></summary>'
                f'<div class="in">{inside}</div></details>')
    buttons = button("main", "Every number, and how sure it is", "Hide the numbers", f"{numbers}<ul>{points}</ul>{notes}")
    if pictures:
        lines = "".join(f'<div style="margin:7px 0">{re.sub(r"[*](.+?)[*]", r"<i>\1</i>", _bold(line))}</div>' for line in pictures.split("\n\n"))
        buttons += button("side", "🖼️ What do these pictures mean?", "🖼️ Hide", lines)
    return (f'{_CARD_CSS}<div class="sumcard" style="--side:{color};--ink:{ink};--tint:{color}1c;--edge:{color}70"><div class="lb">Summary</div>'
            f'<div class="hd">{_bold(v["headline"])}</div><div class="bt">{buttons}</div></div>').replace("\n", "")


def _breakdown_rows(df, names):
    """Rows for the distance / direction tables in a report: label, A count, B count, both, who by how much, better."""
    rows = []
    for _, row in df.iterrows():
        lead = "–" if pd.isna(row["delta"]) or abs(row["delta"]) < 0.05 else f"{'A' if row['delta'] > 0 else 'B'} +{abs(row['delta']):.1f} dB"
        better = names.get(row["call"], "–") if row["call"] else "–"
        rows.append([row["label"], str(int(row["a"])), str(int(row["b"])), str(int(row["shared"])), lead, better])
    return rows


def direction_advantage_chart(adv, names, width_deg, callsign="", selected=None, scale=None):
    """A rose of direction sectors. A bar's LENGTH is how many dB stronger one side is in that direction, its colour says
    which side (blue A, orange B), and how solid it is says how many receivers it rests on (hatched: too few to trust).
    `selected` outlines one sector; `scale` fixes the dB at the outer ring so two roses can be compared."""
    fig = Figure(figsize=(5.2, 5.2))
    ax = _themed_axes(fig, polar=True)
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    deltas = adv["delta"].dropna()
    top = float(deltas.abs().max()) if len(deltas) else 0.0
    scale = scale or max(4.0, float(np.ceil(top / 2) * 2))
    hole = 0.2
    theta = np.linspace(0, 2 * np.pi, 240)
    for frac in (0.25, 0.5, 0.75, 1.0):  # rings, labelled in dB
        ax.plot(theta, [hole + (1 - hole) * frac] * len(theta), linestyle="--", linewidth=0.7, color=COLOR_TIE, alpha=0.4)
        ax.text(np.radians(202), hole + (1 - hole) * frac, f"{scale * frac:g} dB", fontsize=6.5, color=COLOR_TIE, ha="center")
    width = np.radians(width_deg) * 0.94
    for _, row in adv.iterrows():
        if row["n"] == 0 or pd.isna(row["delta"]):
            continue
        length = max((1 - hole) * min(abs(row["delta"]) / scale, 1.0), 0.02)
        thin = row["n"] < BIN_MIN_SHARED
        chosen = selected is not None and row["label"] == selected
        color = COLOR_A if row["delta"] > 0 else COLOR_B
        ax.bar(np.radians(row["center"]), length, width=width, bottom=hole, color=color,
               alpha=0.28 if thin else 0.45 + 0.5 * min(row["n"] / 12, 1.0), hatch="///" if thin else None,
               edgecolor="white" if chosen else color, linewidth=2.6 if chosen else 0.6, zorder=2)
        if width_deg >= 30:
            ax.text(np.radians(row["center"]), min(hole + length + 0.06, 1.04), f"{abs(row['delta']):.1f}",
                    ha="center", va="center", fontsize=7.5, color=COLOR_TIE, fontweight="bold")
    ax.fill(theta, [hole] * len(theta), color="#1b2230", zorder=3)
    ax.text(0, 0, callsign or "TX", ha="center", va="center", fontsize=9, color="white", fontweight="bold", zorder=4)
    ax.set_ylim(0, 1.1)
    ax.set_yticks([])
    ax.set_xticks(np.radians(np.arange(0, 360, 45)))
    ax.set_xticklabels(SECTOR_NAMES, color=COLOR_TIE, fontsize=11)
    ax.text(0.5, -0.08, f"Length = how much stronger.  Blue: {names['A']}   Orange: {names['B']}", transform=ax.transAxes,
            ha="center", fontsize=8, color=COLOR_TIE)
    return fig


def _scorecard_display(card, noun, units, multi_day):
    """The band scorecard as the tab and the PDF show it."""
    fmt = "%d %b %H:%M" if multi_day else "%H:%M"
    shown = pd.DataFrame({
        "Spots": card["Spots"], f"{noun.capitalize()}s": card["Receivers"],
        "Heard (UTC)": [f"{a:{fmt}} to {b:{fmt}}" for a, b in zip(card["Heard from"], card["Heard until"])],
        "Minutes with spots": card["Minutes with spots"],
        "Median SNR": card["Median SNR"].round(1), "Best SNR": card["Best SNR"].round(0).astype(int),
    })
    far_col = f"Farthest ({units})"
    shown[far_col] = card[far_col].round(0)
    shown["Farthest " + noun] = card["Farthest receiver"]
    for col in card.columns:
        if col.startswith("Receivers beyond"):
            shown[col.replace("Receivers", f"{noun.capitalize()}s")] = card[col]
    return shown


# ------------------------------------------------------------------ the Compare page's quick look

def _short(name, n=12):
    return name if len(name) <= n else name[:n - 1].rstrip() + "…"


def quick_bars_html(rows, names):
    """'Who was louder where' as one compact diverging bar chart in HTML: a thin row per group, A's side to the left (blue) and
    B's to the right (orange), the bar at the average and a thin line across its 95 % range, and the winner named with its dB.
    rows: dicts with label, n, delta (A minus B, dB), lo, hi (its range, nan when too few) and first (a line under it)."""
    def x(v):  # dB, B's side positive, as a percentage across the track
        return max(0.0, min(100.0, 50 + 50 * v / scale))

    spans = [abs(v) for r in rows for v in (r["delta"], r["lo"], r["hi"]) if v is not None and not math.isnan(v)]
    scale = max(4.0, min(12.0, 2 * math.ceil(max(spans + [0]) / 2)))
    ticks = list(range(-int(scale), int(scale) + 1, 2))
    grid = "".join(f'<div style="position:absolute;left:{x(t):.2f}%;top:0;bottom:0;border-left:1px solid rgba(128,128,128,'
                   f'{.7 if t == 0 else .15})"></div>' for t in ticks)
    cols = "display:grid;grid-template-columns:minmax(5rem,8rem) minmax(6rem,1fr) minmax(5.5rem,9rem);align-items:center;column-gap:8px"
    head = (f'<div style="{cols};font-size:.76rem;font-weight:700"><div></div><div style="position:relative;height:1.3em">'
            f'<span style="position:absolute;right:50%;margin-right:5px;white-space:nowrap;color:{COLOR_A}">◀ '
            f'{esc(_short(names["A"]))} louder</span><span style="position:absolute;left:50%;margin-left:5px;white-space:nowrap;'
            f'color:{COLOR_B}">{esc(_short(names["B"]))} louder ▶</span></div><div></div></div>')
    body = []
    for r in rows:
        d, lo, hi = r["delta"], r["lo"], r["hi"]
        if d is None or math.isnan(d):
            continue
        v = -d                                   # B's side to the right
        has_range = not (math.isnan(lo) or math.isnan(hi))
        sure = has_range and (lo > 0 or hi < 0)
        color = (COLOR_B if v > 0 else COLOR_A) if sure else COLOR_TIE
        left, right = sorted((x(0), x(v)))
        bar = (f'<div style="position:absolute;left:{left:.2f}%;width:{max(right - left, 0.6):.2f}%;top:20%;bottom:20%;'
               f'background:{color};opacity:{1 if sure else .55};border-radius:2px"></div>')
        whisker = ""
        if has_range:
            a, b = x(-hi), x(-lo)
            whisker = (f'<div style="position:absolute;left:{a:.2f}%;width:{b - a:.2f}%;top:calc(50% - 4px);height:8px;'
                       f'border-left:1.5px solid currentColor;border-right:1.5px solid currentColor;opacity:.7">'
                       f'<div style="position:absolute;left:0;right:0;top:3px;border-top:1.5px solid currentColor"></div></div>')
        mark = "✓" if sure else ""                # not sure: the grey says it
        if abs(d) < 0.05:
            value = "±0 dB"
        else:
            value = f'{esc(_short(names["A" if d > 0 else "B"]))} +{abs(d):.1f} dB'
        if r.get("few"):                         # only stations the Receiver by receiver setting left out heard both here
            value = f"({value})"
            bar = bar.replace("border-radius:2px", "border-radius:2px;background:none;border:1.5px dashed " + COLOR_TIE)
        first = r.get("first")
        stations = "station" if r["n"] == 1 else "stations"
        body.append(
            f'<div style="{cols};padding:1px 0;{"border-bottom:1px solid rgba(128,128,128,.3);padding-bottom:3px;margin-bottom:2px" if first else ""}">'
            f'<div style="text-align:right;font-size:.88rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" '
            f'title="{r["n"]} {stations}"><span style="font-weight:{700 if first else 400}">{esc(r["label"])}</span>'
            f'<span style="opacity:.55"> · {r["n"]}</span></div>'
            f'<div style="position:relative;height:20px">{grid}{bar}{whisker}</div>'
            f'<div style="font-weight:{700 if sure else 400};font-size:.88rem;color:{color};white-space:nowrap">{value} '
            f'<span style="opacity:{1 if sure else .7}">{mark}</span></div></div>')
    return f'<div style="margin:2px 0">{head}{"".join(body)}</div>'


def quick_tiles_html(names, tiles):
    """The counts as short lines, each one count for A (blue) against B (orange), ✔ by the clear winner.
    tiles: (label, value_a, value_b, winner 'A'/'B'/None)."""
    def num(side, value, winner):
        color = COLOR_A if side == "A" else COLOR_B
        tick = "✔" if winner == side else ""
        return f'<b style="color:{color}">{esc(value)}{tick}</b>'
    lines = "".join(
        f'<div><span style="opacity:.65">{esc(label)}</span> <span style="white-space:nowrap">{num("A", a, w)} · {num("B", b, w)}</span></div>'
        for label, a, b, w in tiles)
    return f'<div style="font-size:.86rem;line-height:1.6">{lines}</div>'


def quick_rose(adv, aim_deg=None, aim_kind=None):
    """A small compass rose for the quick look: each 45° sector's bar as long as one side was stronger that way (blue A, orange B;
    hatched = fewer than BIN_MIN_SHARED receivers). A wire antenna is drawn as a dashed line along it, a beam as an arrow."""
    fig = Figure(figsize=(3.0, 3.0))
    ax = _themed_axes(fig, polar=True)
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    top = float(adv["delta"].abs().max()) if adv["delta"].notna().any() else 0.0
    scale = max(4.0, float(np.ceil(top / 2) * 2))
    theta = np.linspace(0, 2 * np.pi, 240)
    for frac in (0.5, 1.0):
        ax.plot(theta, [frac] * len(theta), linewidth=0.7, color=COLOR_TIE, alpha=0.45)
    for _, row in adv.iterrows():
        if row["n"] == 0 or pd.isna(row["delta"]):
            continue
        thin = row["n"] < BIN_MIN_SHARED
        color = COLOR_A if row["delta"] > 0 else COLOR_B
        ax.bar(np.radians(row["center"]), max(min(abs(row["delta"]) / scale, 1.0), 0.03), width=np.radians(40), bottom=0,
               color=color, alpha=0.3 if thin else 0.9, hatch="///" if thin else None, edgecolor=color, linewidth=0.5, zorder=2)
    if aim_deg is not None:
        a = np.radians(aim_deg)
        if aim_kind == "beam":
            ax.annotate("", xy=(a, 1.0), xytext=(a, 0), arrowprops=dict(arrowstyle="-|>", color=COLOR_TIE, lw=2), zorder=3)
        else:
            ax.plot([a, 0, a + np.pi], [1.0, 0, 1.0], color=COLOR_TIE, lw=2, ls=(0, (4, 3)), zorder=3)
    ax.set_ylim(0, 1.05)
    ax.set_yticks([])
    ax.set_xticks(np.radians(np.arange(0, 360, 45)))
    ax.set_xticklabels(SECTOR_NAMES, color=COLOR_TIE, fontsize=10)
    ax.grid(color=COLOR_TIE, alpha=0.2)
    ax.spines["polar"].set_alpha(0.3)
    return fig
