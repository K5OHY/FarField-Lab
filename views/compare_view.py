"""Comparing two antennas: separating the A and B sides, setting up the test, and showing the summary and its evidence."""
import math
import re
from contextlib import contextmanager
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from charts import (
    COLOR_A,
    COLOR_B,
    COLOR_TIE,
    COMPASS_16,
    _gain_interval,
    _linear_db,
    best_direction,
    breakdown_table,
    direction_advantage_chart,
    direction_chart,
    distance_chart,
    gain_over_time_chart,
    head_to_head_table,
    paired_scatter,
    quick_bars_html,
    quick_rose,
    quick_tiles_html,
    reach_bar_html,
    receiver_time_chart,
    RANGE_PICK,
    range_rows,
    receiver_map_deck,
    receiver_polar_chart,
    receiver_rows_chart,
    relative_gain_chart,
    scoreboard_html,
    sector_means,
    slider_trend_chart,
    timeline_chart,
    verdict_card_html,
)
from compare_stats import (
    BIN_MIN_SHARED,
    RANGE_MIN_REPORTS,
    receiver_ranges,
    SETTLED_MIN_RECEIVERS,
    FAR_KM,
    DALE_MIN_SPOTS,
    min_reports_plan,
    slider_trend,
    trend_settings,
    DALE_SITE_MIN,
    pair_by_pair_gain,
    station_gains,
    gain_by_window,
    DIRECTION_EDGE_DB,
    best_directions,
    gain_summary,
    group_verdict,
    busiest_direction,
    direction_average,
    gain_readout,
    GAIN_OCTANTS,
    GAIN_QUADRANTS,
    direction_degrees,
    ENOUGH_RECEIVERS,
    WSPR_FLOOR_DB,
    FAR_APART_DB,
    SUGGESTED_WEAK_PCT,
    far_apart,
    mostly_weak,
    EQUAL_DB,
    SLOT_NOISE_DB,
    analyze,
    build_verdict,
    count_pairs,
    default_labels,
    direction_advantage,
    db_from_watts,
    eligible_receivers,
    median_power_dbm,
    power_method,
    t_crit,
    receiver_table,
    _farthest,
    _lead_text,
    round_consistency,
    split_by_labels,
)
from compare_picture import CSS as PICTURE_CSS
from compare_picture import picture_help, picture_summary_html
from compare_reach import (
    BEAM,
    CONTINENTS,
    aim_breakdown,
    aim_point,
    continent_of,
    dx_breakdown,
    dx_call,
    dx_point,
    only_one,
    quick_look,
)
from data_sources import load_listening
from maps import ZOOM_HINT, build_map, compute_stats
from pdfs import compare_report_pdf
from ui_common import KM_PER_MILE, SPLIT_FREQ, _pretty_date, _views, clean_name, esc, kept_chart
from views import test_link
from world_map import MAX_KM, MIN_CELL, aim_preview_figure, azimuth_map_figure, fit_radius_km
from wspr_data import WsprError


CHARTS_KEPT = 40           # the chart pictures remembered for one visitor: a whole result page twice over, few enough not to fill the server's memory


def _chart(where, make, *args, **kwargs):
    """Shows the chart make(*args, **kwargs) in `where`, as st.pyplot would, keeping the picture for the same inputs (ui_common.kept_chart). Turning a chart into a
    picture was nearly half the time every click on this page took."""
    kept_chart(where, make, *args, _store="compare_charts", _keep=CHARTS_KEPT,
               _shared=bool(st.session_state.get("_example")), **kwargs)


def frequency_groups(spots, gap_khz):
    """Split spots into groups of nearby frequencies: a new group starts wherever the gap between
    neighbouring spot frequencies exceeds `gap_khz`. Returns [(median_freq, spots)] in frequency order."""
    ordered = spots.dropna(subset=["freq"]).sort_values("freq")
    group_id = (ordered["freq"].diff() > gap_khz).cumsum()
    return [(g["freq"].median(), g) for _, g in ordered.groupby(group_id)]


# The tabs under the summary hold most of the detail, so they are drawn as a boxed bar with a filled active tab
_TABS_CSS = """<style>
  [data-testid="stTabs"] [role="tablist"] { gap: 6px; padding: 6px; height: auto; border: 1px solid rgba(128,128,128,.35);
                                            border-radius: 12px; background: rgba(128,128,128,.10); }
  [data-testid="stTab"] { padding: 10px 16px; border-radius: 8px; height: auto; border-bottom: none; }
  [data-testid="stTab"]::after { display: none; }
  [data-testid="stTab"] p { font-size: 1.05rem; font-weight: 600; }
  [data-testid="stTab"][aria-selected="true"] { background: rgba(128,128,128,.28); }
  [data-testid="stTab"]:hover { background: rgba(128,128,128,.18); }
</style>"""


@contextmanager
def _box(title, **_):
    """A titled box for the setup. The setup lives inside one expander, and Streamlit cannot put an expander in an expander."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        yield


def _name_inputs():
    """Optional names for the two sides, used everywhere in the results."""
    with _box("Name your antennas (optional)"):
        c1, c2 = st.columns(2)
        return (c1.text_input("\U0001F535 Name for A", placeholder="e.g. Dipole", key="cmp_name_a").strip(),
                c2.text_input("\U0001F7E0 Name for B", placeholder="e.g. 40m loop", key="cmp_name_b").strip())


def _separate_by_frequency(spots, gap_khz):
    """{'a', 'b', 'default'} chosen from frequency groups, or None if that can't be done."""
    groups = frequency_groups(spots, gap_khz)
    for tighter in (0.2, 0.1):  # two tests very close together look like one group: look a little closer before giving up
        if len(groups) >= 2:
            break
        groups = frequency_groups(spots, tighter)
    freqs = ", ".join(f"{f:.1f}" for f, _ in groups)
    if len(groups) < 2:
        st.warning(f"Found only {len(groups)} frequency group ({freqs or 'none'} kHz). Comparing needs spots on at "
                   f"least two frequencies. Call CQ on a different frequency with each antenna, at least 0.5 kHz apart.")
        return None

    def option_label(i):
        f, g = groups[i]
        return (f"{f:.1f} kHz · {g['spotter'].nunique()} skimmers ({len(g)} spots) · "
                f"{g['time'].min():%H:%M}–{g['time'].max():%H:%M} UTC")

    top_two = sorted(sorted(range(len(groups)), key=lambda i: -len(groups[i][1]))[:2])
    pick_a, pick_b = st.columns(2)
    ia = pick_a.selectbox("\U0001F535 Frequency A", range(len(groups)), index=top_two[0], format_func=option_label)
    ib = pick_b.selectbox("\U0001F7E0 Frequency B", range(len(groups)), index=top_two[1], format_func=option_label)
    if ia == ib:
        st.warning("Pick two different frequencies to compare.")
        return None
    (fa, spots_a), (fb, spots_b) = groups[ia], groups[ib]
    return {"a": spots_a, "b": spots_b, "bands": (spots_a["band"].mode().iat[0], spots_b["band"].mode().iat[0]), "default": {"A": f"A ({fa:.1f} kHz)", "B": f"B ({fb:.1f} kHz)"}}


def _ghost_slots(spots):
    """The slots that are probably not real transmissions: (receivers that heard each such slot, the most receivers a slot can
    have and still be one, the typical count). A slot heard by at most 2 receivers, or 10% of the typical count if that is more
    (so 10 when ordinary slots are heard by 100), is nearly always a few receivers with a wrong clock reporting your
    transmission under the next time slot, for instance in the slot where you skipped a transmission. On a weak band, where
    every slot has few reports, nothing is flagged."""
    heard = spots.groupby("time")["spotter"].nunique()
    typical = heard[heard > GHOST_MAX].median()
    if pd.isna(typical) or typical < GHOST_MIN_TYPICAL:
        return heard.iloc[0:0], 0, typical
    limit = max(GHOST_MAX, int(typical * GHOST_SHARE))
    return heard[heard <= limit], limit, typical


def _without_ghost_cycles(spots, counted=()):
    """`spots` without the slots `_ghost_slots` flags, except the ones in `counted` (the visitor said they were real
    transmissions). A flagged slot left in would be given an antenna, and one taken out of a real run puts every label after it
    one step off, so the visitor is shown which were left out and can count them (see `_separate_by_log`)."""
    st.session_state["ghost_cycles"] = 0
    ghosts, _, _ = _ghost_slots(spots)
    left_out = [t for t in ghosts.index if t not in set(counted)]
    if not left_out:
        return spots
    st.session_state["ghost_cycles"] = len(left_out)
    return spots[~spots["time"].isin(left_out)]


def _ghost_choice(spots, quick):
    """Tell the visitor which slots were left out as probably not real transmissions, and (for the every-transmission test, where
    each one gets an antenna) let them count any that were real. Returns the slots they counted."""
    ghosts, limit, typical = _ghost_slots(spots)
    if not len(ghosts):
        return []
    what = (f"{len(ghosts)} slot{'s' if len(ghosts) > 1 else ''} that {limit} or fewer receivers heard, when typical slots were "
            f"heard by about {typical:.0f}")
    if not quick:
        st.caption(f"Left out {what}. A slot that thin says little about an antenna, and it is often a few receivers with a wrong "
                   "clock reporting your signal under the wrong time slot.")
        return []
    names = {f"{t:%d %b %H:%M}": t for t in ghosts.index}
    shown = {name: f"{name} UTC: heard by {int(ghosts[t])} receiver{'s' if ghosts[t] != 1 else ''}" for name, t in names.items()}
    st.session_state["ghost_keep"] = [o for o in st.session_state.get("ghost_keep", []) if o in names]  # a link made for other spots
    st.info(f"Left out {what}. That is usually a slot where you skipped a transmission and a few receivers with a wrong clock "
            "reported your signal anyway, so it is not counted as one. **If you really did transmit in a slot below, count it**, "
            "or every antenna label after it will be one step off. (On a weak band that can happen.)")
    chosen = st.multiselect("Count these slots as transmissions", list(names), key="ghost_keep", format_func=shown.get,
                            help="Pick any slot you really transmitted in. It then gets a row in the list below, with an antenna.")
    return [names[o] for o in chosen]


def _labels_by_call(spots, stamps, call_a, call_b):
    """The antenna for each transmission when each antenna had its own callsign: A for the first callsign, B for the second,
    and empty for a time slot where both were heard (it cannot be told apart, so it is left out unless the user sets it)."""
    heard = spots.groupby("time")["dx"].agg(lambda calls: set(str(c).upper() for c in calls))
    labels = {call_a: "A", call_b: "B"}
    return [labels[next(iter(heard[t]))] if len(heard[t]) == 1 and next(iter(heard[t])) in labels else None for t in stamps]


def _latest_round_by_call(spots, stamps, call_a, call_b):
    """How many of the latest transmissions it takes to hold the last run on each callsign (N0CVL/0 for 3 transmissions, then
    N0CVL/1 for 3, is 6), rounded up to an even number. None when the spots do not hold both callsigns."""
    labels = _labels_by_call(spots, stamps, call_a, call_b)
    if "A" not in labels or "B" not in labels:
        return None
    i = len(labels) - 1
    while i >= 0 and labels[i] is None:       # a last slot heard on both callsigns says nothing
        i -= 1
    last = labels[i]
    while i >= 0 and labels[i] in (last, None):
        i -= 1
    other = labels[i]
    while i >= 0 and labels[i] in (other, None):
        i -= 1
    n = len(labels) - 1 - i
    return n + n % 2


def _separate_by_log(spots):
    """WSPR antenna test: each transmission is logged with the antenna that was connected. Either the antenna changed
    after every transmission (the user says how many there were and where the test started, and the app lists them with a
    first guess the user can correct), or it stayed on one antenna for a long block and then the other, over hours."""
    by_call_early = bool(st.session_state.get("tx_call") and st.session_state.get("tx_call_b"))
    quick = by_call_early or st.session_state.get("test_mode", "After every transmission") != "In long blocks"
    spots = _without_ghost_cycles(spots, _ghost_choice(spots, quick))
    all_stamps = [pd.Timestamp(t) for t in np.sort(spots["time"].unique())]
    if len(all_stamps) < 2:
        st.warning("Only one transmission was found. An antenna test needs at least two, one on each antenna. Spots "
                   "take a few minutes to show up after you transmit, so try again shortly, or pick another day.")
        return None
    if spots["band"].nunique() > 1:
        st.warning(f"These spots cover {spots['band'].nunique()} bands. Test one band at a time: pick it under "
                   "**Filters \u2192 Band** in the sidebar.")
    st.markdown("**Your test**")
    call_a, call_b = st.session_state.get("tx_call"), st.session_state.get("tx_call_b")
    by_call = bool(call_a and call_b)  # each antenna sent under its own callsign: the callsign says which antenna it was
    if by_call:
        st.session_state["test_mode"] = "After every transmission"
        st.caption(f"🔵 A is {call_a} and 🟠 B is {call_b}: each transmission is labelled by the callsign it was "
                   "sent under. Neighbouring transmissions on the two callsigns are compared as a pair.")
        mode = "After every transmission"
    else:
        mode = st.radio("How did you switch antennas?", ["After every transmission", "In long blocks"], horizontal=True,
                        key="test_mode",
                        help="After every transmission: A, then B, then A \u2026 (or A, B, B, A), the quick test. "
                             "In long blocks: one antenna for 30 minutes or an hour, then the other, repeated over several hours, "
                             "which suits a long, time-averaged test.")
    if mode == "In long blocks":
        return _blocks_test(spots, all_stamps)
    top = st.columns([4, 2, 3])
    most = max(2, min(len(all_stamps), 80))
    # Two transmissions is a coin toss; start on 12 (six pairs) when the data has them, and never above what there is
    st.session_state["test_cycles"] = max(2, min(st.session_state.get("test_cycles", 12 - 12 % 2), most - most % 2))
    raised = None
    if by_call and st.session_state.get("test_start", "Latest") == "Latest":  # one callsign per antenna: the latest few must hold both
        need = _latest_round_by_call(spots, all_stamps, call_a, call_b)
        if need and st.session_state["test_cycles"] < need <= most:
            st.session_state["test_cycles"] = raised = need
    n_cycles = int(top[0].number_input(
        "Transmissions in your test", min_value=2, max_value=most, step=2,
        key="test_cycles",
        help="Count every 2-minute transmission, on either antenna: A then B is 2, A B B A is 4, A B B A twice is 8. "
             "More is steadier: 8 or more (4 pairs) is a solid test, 12 to 16 for differences under 1 dB. "
             "Use whole rounds (a multiple of 2, or of 4 for A B B A): an odd count leaves one transmission without a partner."))
    n_cycles = min(n_cycles, len(all_stamps))
    if raised:
        st.caption(f"Set to {raised} so the test holds both {call_a} and {call_b}.")
    if len(all_stamps) >= 20 and n_cycles < len(all_stamps) // 2:
        st.info(f"The data holds **{len(all_stamps)} transmissions**, but this quick test uses only the latest **{n_cycles}**. "
                "If you ran a long test with one antenna for 30 minutes or an hour at a time, choose **In long blocks** above "
                "to use all of it.")
    multi_day = all_stamps[0].date() != all_stamps[-1].date()
    fmt = (lambda t: f"{t:%d %b %H:%M}") if multi_day else (lambda t: f"{t:%H:%M}")
    LATEST = "Latest"
    start_options = [LATEST] + [fmt(t) for t in reversed(all_stamps[:-1])]
    if st.session_state.get("test_start") not in start_options:  # a link made for other spots
        st.session_state["test_start"] = LATEST
    start_choice = top[1].selectbox(
        "Starting at (UTC)", start_options, key="test_start",
        help="Leave on Latest for a test you have just run. To use an earlier test, pick the time of its first "
             "transmission.")
    patterns = {"A, B, A, B \u2026": "ABAB", "A, B, B, A \u2026": "ABBA"}  # every test starts on A
    if by_call:
        pattern = "CALLS"
    else:
        st.session_state.setdefault("test_order", list(patterns)[1])        # A, B, B, A is the recommended order, so it is the one it opens on
        order = top[2].radio("Order", list(patterns), key="test_order",
                             help="The order the antennas were connected, starting with A. A, B, B, A is the usual choice: it balances which "
                                  "antenna goes first in each pair, so a steady change in the band cancels out. A, B, A, B works too, but B "
                                  "always goes second. If a test really started on B, change the Antenna cells below.")
        pattern = patterns[order]
    if start_choice == LATEST:
        first = len(all_stamps) - n_cycles
    else:
        first = next(i for i, t in enumerate(all_stamps) if fmt(t) == start_choice)
    stamps = all_stamps[first:first + n_cycles]
    if len(stamps) < n_cycles:
        st.caption(f"Only {len(stamps)} transmissions are available from that start.")
    if len(stamps) < 2:
        st.warning("Pick an earlier start, or fewer transmissions.")
        return None
    if len(stamps) % 2:
        st.caption("⚠ An odd number of transmissions leaves one without a partner on the other antenna. It is left out "
                   "of the A/B comparison (it still shows on the maps), so an even count is better.")
    pairs = max(len(stamps) // 2, 1)
    smallest = 2.8 * SLOT_NOISE_DB / np.sqrt(pairs)  # 80 % chance of seeing a difference this big, from slot-to-slot fading
    st.caption(f"{len(stamps)} transmissions is about {pairs} pair{'s' if pairs != 1 else ''} of A and B: enough to "
               + (f"reliably show a difference of roughly {smallest:.1f} dB or more. More pairs show smaller differences."
                  if smallest > EQUAL_DB else
                  f"show differences down to about {EQUAL_DB:g} dB. Anything smaller counts as equal, so more pairs "
                  "won't change the answer much."))
    st.caption("Which antenna was connected for each transmission? "
               + ("Each row is labelled by the callsign it was sent under. " if by_call else
                  "The antenna changes after every transmission, down the list. ")
               + "Fix any row to match your notes, or clear a row to leave it out.")
    if not by_call and any(g > 2.5 for g in [(y - x).total_seconds() / 60 for x, y in zip(stamps, stamps[1:])]):
        st.caption("\u26a0 Some cycles are missing between these rows (the transmitter skipped them, or nobody heard "
                   "them). The labels assume you changed antenna after each transmission you made; if you changed on "
                   "a timer instead, correct the rows after each gap.")
    log_key = f"antenna_log_{pattern}_{len(stamps)}_{stamps[0]:%d%H%M}"
    heard = spots.groupby("time")["spotter"].nunique()
    right_now = pd.Timestamp(datetime.now(timezone.utc).replace(tzinfo=None))
    arriving = [(right_now - t).total_seconds() / 60 < DATA_LAG_MINUTES for t in stamps]
    gaps = [0.0] + [(b - a).total_seconds() / 60 for a, b in zip(stamps, stamps[1:])]
    table = pd.DataFrame({"UTC time": [fmt(t) for t in stamps],
                          "Receivers that heard it": [int(heard[t]) for t in stamps],
                          "Antenna": (_labels_by_call(spots, stamps, call_a, call_b) if by_call
                                      else default_labels(stamps, pattern)),
                          "Status": [("\u23f3 may be incomplete" if late else
                                      (f"\u26a0 {gap:.0f} min after the row above" if gap > 2.5 else ""))
                                     for late, gap in zip(arriving, gaps)]})
    for row, lab in test_link.log_base(st.session_state, log_key).items():  # corrections a shared link carried
        if row < len(table):
            table.loc[row, "Antenna"] = lab
    edited = st.data_editor(
        table, key=log_key, hide_index=True, width="stretch",
        disabled=["UTC time", "Receivers that heard it", "Status"], height=min(35 * (len(table) + 1) + 3, 420),
        column_config={"Antenna": st.column_config.SelectboxColumn("Antenna", options=["A", "B"],
                                                                   help="A, B, or empty to leave this one out.")})
    marked = {t: lab for t, lab in zip(stamps, edited["Antenna"]) if lab in ("A", "B")}
    late = [t for t, wait in zip(stamps, arriving) if wait and t in marked]
    labels = marked
    if late:  # still counted; this is only a heads-up that the newest reports may not all be in yet
        ready_at = max(late) + pd.Timedelta(minutes=DATA_LAG_MINUTES)
        plural = len(late) > 1
        st.info(f"\u23f3 The newest transmission{'s' if plural else ''} (from {late[0]:%H:%M} UTC) "
                f"{'are' if plural else 'is'} less than {DATA_LAG_MINUTES} minutes old, so not all of the spots may be in "
                f"yet and the result could still shift. Click **Load spots** again after {ready_at:%H:%M} UTC to refresh it.")
    if "A" not in labels.values() or "B" not in labels.values():
        st.warning("Mark at least one transmission as A and one as B.")
        return None
    in_test = spots[spots["time"].isin(list(labels))]
    spots_a, spots_b = split_by_labels(in_test, labels)
    return {"a": spots_a, "b": spots_b, "time_based": True, "alternating": True, "labeled": True,
            "default": {"A": "A", "B": "B"}, "log": sorted(labels.items())}


def _no_pairs_warning(spots_a, spots_b, names, max_gap=10):
    """Why a test with no neighbouring A/B pair may be off: the closest A and B transmissions and how far apart they are."""
    ta, tb = sorted(spots_a["time"].unique()), sorted(spots_b["time"].unique())
    gap, x, y = min((abs(pd.Timestamp(b) - pd.Timestamp(a)), pd.Timestamp(a), pd.Timestamp(b)) for a in ta for b in tb)
    first, second = sorted([(x, names["A"]), (y, names["B"])])
    return (f"⚠ No pairs: no {names['A']} transmission has a {names['B']} one within {max_gap} min (closest: "
            f"{first[1]} {first[0]:%H:%M} → {second[1]} {second[0]:%H:%M} UTC, {gap.total_seconds() / 60:.0f} min apart). "
            "So each receiver's A reports are compared with its B reports over the whole test. The band changes from minute to "
            "minute, so part of the difference may be the band, not the antenna. Switching after every transmission "
            "(A, B, B, A …) cancels that.")


def _clock(text):
    """(hour, minute) from a typed time such as 12:30, 1230, 12.30, 12 30 or 930, or None."""
    m = re.fullmatch(r"(\d{1,2})[:.\s]?(\d{2})", re.sub(r"\s*(utc|z)$", "", (text or "").strip(), flags=re.IGNORECASE))
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        return int(m[1]), int(m[2])
    return None


def _cell_time(text, day0):
    """A block's From or To cell as a Timestamp: a clock time, with +1 (or +1d) after it for the next UTC day. `day0` is the date
    of the first block. Returns None when the cell isn't a time."""
    m = re.fullmatch(r"\s*(.*?)\s*(?:\+\s*(\d+)\s*d?)?\s*", str(text or ""))
    clock = _clock(m[1]) if m else None
    if clock is None:
        return None
    return pd.Timestamp(day0) + pd.Timedelta(days=int(m[2] or 0), hours=clock[0], minutes=clock[1])


def _parse_schedule(text, day0, pattern):
    """Blocks from pasted lines such as '16:40-17:12 A', one per line (the antenna is optional and then follows the A, B pattern;
    a block that starts earlier in the day than the one before it is taken to be on the next UTC day).
    Returns ([(antenna, lo, hi)], [problem lines])."""
    blocks, problems, day, last_lo = [], [], pd.Timestamp(day0).normalize(), None
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"\s*(\d{1,2}[:.]?\d{2})\s*(?:-|\u2013|to)\s*(\d{1,2}[:.]?\d{2})\s*([AaBb])?\s*", line)
        lo_c, hi_c = (_clock(m[1]), _clock(m[2])) if m else (None, None)
        if not m or lo_c is None or hi_c is None:
            problems.append(line.strip())
            continue
        lo = day + pd.Timedelta(hours=lo_c[0], minutes=lo_c[1])
        if last_lo is not None and lo < last_lo:
            day += pd.Timedelta(days=1)
            lo += pd.Timedelta(days=1)
        hi = day + pd.Timedelta(hours=hi_c[0], minutes=hi_c[1])
        if hi <= lo:
            hi += pd.Timedelta(days=1)
        antenna = m[3].upper() if m[3] else pattern[len(blocks) % len(pattern)]
        blocks.append((antenna, lo, hi))
        last_lo = lo
    return blocks, problems


def _block_start(label, all_stamps, fmt):
    """The start of a long test, from a transmission picked in the list or a time typed in. Times can be typed as 12:30, 1230,
    12.30, 12 30, 930 or 1230z, and a date can come first (08 Oct 12:30). Returns a Timestamp, or None if the text isn't a
    time. A time alone takes the date of the first transmission."""
    label = (label or "").strip()
    for t in all_stamps:
        if fmt(t) == label:
            return t
    first = all_stamps[0]
    text = re.sub(r"\s*(utc|z)$", "", label, flags=re.IGNORECASE).strip()
    clock = re.fullmatch(r"(\d{1,2})[:.\s]?(\d{2})", text)
    if clock:
        hour, minute = int(clock[1]), int(clock[2])
        if hour < 24 and minute < 60:
            return pd.Timestamp(first.year, first.month, first.day, hour, minute)
        return None
    for pattern in ("%d %b %H:%M", "%d %b %H%M"):
        try:
            parsed = datetime.strptime(text, pattern)
        except ValueError:
            continue
        return pd.Timestamp(first.year, parsed.month, parsed.day, parsed.hour, parsed.minute)
    return None


def _blocks_test(spots, all_stamps):
    """A long test: one antenna for a block of time, then the other, repeated. Every transmission inside a block counts
    for that block's antenna. Nothing is paired: each receiver's reports on A and on B are compared as a whole."""
    multi_day = all_stamps[0].date() != all_stamps[-1].date()
    fmt = (lambda t: f"{t:%d %b %H:%M}") if multi_day else (lambda t: f"{t:%H:%M}")
    c1, c2, c3, c4 = st.columns([2, 2, 2, 3])
    st.session_state.setdefault("blk_len", 30)
    block_min = int(c1.number_input("Minutes per block", 2, 480, step=2, key="blk_len",
                                    help="How long each antenna stayed connected before you switched. A WSPR transmission lasts 2 minutes, so a 2 minute "
                                         "block is one transmission: that runs the long block averaging on a test that switched after every transmission, "
                                         "which is a way to compare the two methods on the same data."))
    # Open on the whole data set: the first transmission, and enough blocks to reach the last one. The keys carry the data's
    # first and last times, so loading different spots starts fresh instead of keeping the last test's choices.
    sig = f"{all_stamps[0]:%d%H%M}_{all_stamps[-1]:%d%H%M}_{block_min}"
    span_min = (all_stamps[-1] - all_stamps[0]).total_seconds() / 60 + 2
    fit = int(np.ceil(span_min / block_min))
    default_blocks = int(min(40, max(2, fit + fit % 2)))
    test_link.apply_blocks(st.session_state, sig)
    st.session_state.setdefault(f"blk_n_{sig}", default_blocks)
    n_blocks = int(c2.number_input("Number of blocks", 2, 40, step=2, key=f"blk_n_{sig}",
                                   help="Count every block, A and B together: A for 30 minutes then B for 30 is 2. To look at part of a long test, "
                                        "use fewer blocks and set First block starts at to a time when antenna A went on "
                                        "(3 hours of 30 minute blocks is 6)."))
    patterns = {"A, B, A, B \u2026": "ABAB", "A, B, B, A \u2026": "ABBA"}
    st.session_state.setdefault("blk_order", list(patterns)[0])             # long blocks open on A, B, A, B: turns of the same length
    order = c4.radio("Block order", list(patterns), key="blk_order", horizontal=True,
                     help="Starting with A. A, B, A, B is the usual choice for long blocks. A, B, B, A balances which antenna goes first, but each antenna then stays on for two blocks in a row, so use shorter blocks.")
    st.session_state.setdefault(f"blk_start_{sig}", fmt(all_stamps[0]))
    start_label = c3.selectbox(
        "First block starts at (UTC)", [fmt(t) for t in all_stamps], key=f"blk_start_{sig}", accept_new_options=True,
        help="The time you first connected antenna A. Pick a transmission from the list, or type any time such as 12:30 or 1230, "
             "even if nothing was heard at that minute" + (" (a time alone means the first day; add the date as 08 Oct 12:30 "
                                                           "for another day)." if multi_day else "."))
    t0 = _block_start(start_label, all_stamps, fmt)
    if t0 is None:
        c3.caption(f"⚠ Couldn't read '{start_label}'. Type a time like 12:30; using {fmt(all_stamps[0])} for now.")
        t0 = all_stamps[0]
    pattern = patterns[order]
    day0 = t0.normalize()
    with _box("Paste a schedule instead (for uneven blocks)"):
        pasted = st.text_area("One block per line, like 16:40-17:12 A", key=f"blk_paste_{sig}", height=110,
                              help="Use this when the blocks are not all the same length, or when a switch came a cycle early or "
                                   "late. The antenna letter is optional: leave it off and the blocks follow your A, B order. "
                                   "A line that starts earlier than the one above it is taken to be after midnight UTC.")
    schedule, bad_lines = _parse_schedule(pasted, day0, pattern)
    if bad_lines:
        st.warning("Couldn't read: " + "; ".join(bad_lines[:3]) + (" and more" if len(bad_lines) > 3 else "")
                   + ". Use lines like 16:40-17:12 A.")
    pasted_used = bool(schedule)
    if not schedule:
        schedule = [(pattern[k % len(pattern)], t0 + pd.Timedelta(minutes=k * block_min),
                     t0 + pd.Timedelta(minutes=(k + 1) * block_min)) for k in range(n_blocks)]
    chain = False if pasted_used else st.checkbox(
        "Each block ends when the next one starts", value=True, key=f"blk_chain_{sig}",
        help="Then you only have to edit the From times: the To of a block follows the From of the next one, and the last block "
             "runs for the block length. Untick it to set every end time yourself, for blocks with a gap between them.")
    stamp = lambda ts: f"{ts:%H:%M}" + (f" +{(ts.normalize() - day0).days}d" if ts.normalize() > day0 else "")
    columns = {"Block": range(1, len(schedule) + 1), "Antenna": [a for a, _, _ in schedule],
               "From (UTC)": [stamp(lo) for _, lo, _ in schedule]}
    if not chain:
        columns["To (UTC)"] = [stamp(hi) for _, _, hi in schedule]
    table = pd.DataFrame(columns)
    if chain:
        st.caption("Each block is one antenna until the next block starts, so you only need to edit the From times (the last block "
                   "runs for the block length). Change an Antenna cell if you switched differently, or clear it to leave a block "
                   "out. A time after midnight UTC is shown with +1d.")
    else:
        st.caption("Each block is one antenna for its whole time. Change an Antenna cell if you switched differently, or clear it to "
                   "leave a block out. The From and To times can be edited too, for blocks that ran a little long or short; add +1 "
                   "after a time that falls on the next UTC day.")
    config = {"Antenna": st.column_config.SelectboxColumn("Antenna", options=["A", "B"],
                                                          help="A, B, or empty to leave this block out."),
              "From (UTC)": st.column_config.TextColumn("From (UTC)", help="Like 12:30, or 00:10 +1 for the next day.")}
    if not chain:
        config["To (UTC)"] = st.column_config.TextColumn("To (UTC)", help="Like 13:00, or 00:40 +1 for the next day.")
    edited = st.data_editor(
        table, hide_index=True, width="stretch",
        key=f"blocks_{pattern}_{block_min}_{n_blocks}_{t0:%d%H%M}_{abs(hash(pasted)) % 10**8}_{int(chain)}", disabled=["Block"],
        column_config=config)
    blocks, problems = [], []
    rows_list = list(edited.iterrows())
    los = [_cell_time(r["From (UTC)"], day0) for _, r in rows_list]
    if chain:
        his = []
        for i, lo in enumerate(los):
            later = [x for x in los[i + 1:] if x is not None and lo is not None and x > lo]
            his.append(later[0] if later else (lo + pd.Timedelta(minutes=block_min) if lo is not None else None))
    else:
        his = [_cell_time(r["To (UTC)"], day0) for _, r in rows_list]
    for (n, row), lo, hi in zip(rows_list, los, his):
        if row["Antenna"] not in ("A", "B"):
            continue
        if lo is None or hi is None:
            problems.append(f"block {int(row['Block'])}")
            continue
        if hi <= lo:  # a To that is not later than its From is taken to be after midnight
            hi += pd.Timedelta(days=1)
        blocks.append((int(row["Block"]), row["Antenna"], lo, hi))
    if problems:
        st.warning("Couldn't read the times for " + ", ".join(problems[:5]) + ". Use a time like 12:30; those blocks are left out.")
    overlaps = [(x[0], y[0]) for i, x in enumerate(blocks) for y in blocks[i + 1:] if x[2] < y[3] and y[2] < x[3]]
    if overlaps:
        st.warning(f"Blocks {overlaps[0][0]} and {overlaps[0][1]} overlap, so a transmission in the overlap counts for the first one.")
    labels = {}
    for t in all_stamps:
        for _, antenna, lo, hi in blocks:
            if lo <= t < hi:
                labels[t] = antenna
                break
    with _box("The blocks as the test will use them (From, To and what each caught)"):
        caught = pd.DataFrame([{"Block": n, "Antenna": a, "From (UTC)": stamp(lo), "To (UTC)": stamp(hi),
                                "Transmissions": sum(lo <= t < hi for t in all_stamps),
                                "Receivers": int(spots[(spots["time"] >= lo) & (spots["time"] < hi)]["spotter"].nunique())}
                               for n, a, lo, hi in blocks])
        st.dataframe(caught, hide_index=True, width="stretch")
    if "A" not in labels.values() or "B" not in labels.values():
        st.warning("There are no transmissions in at least one antenna's blocks. Check the start time, block length and "
                   "number of blocks against your notes.")
        return None
    sched_start, sched_end = min(b[2] for b in blocks), max(b[3] for b in blocks)
    if sched_end > all_stamps[-1] + pd.Timedelta(minutes=2):
        st.caption("\u26a0 The last block runs past the newest transmission in the data, so it may be cut short.")
        if sched_end.normalize() > all_stamps[-1].normalize() or all_stamps[-1].hour >= 23:
            st.info("This test runs past midnight UTC but the spots loaded stop there. In the sidebar choose **Date range** and "
                    "set **To** to the next day, then click **Load spots** again.")
    in_test = spots[spots["time"].isin(list(labels))]
    in_test = in_test.assign(antenna=in_test["time"].map(labels))
    spots_a, spots_b = in_test[in_test["antenna"] == "A"], in_test[in_test["antenna"] == "B"]
    per_a, per_b = spots_a.groupby("spotter").size(), spots_b.groupby("spotter").size()
    both = per_a.index.intersection(per_b.index)
    if len(both):
        st.caption(f"{spots_a['time'].nunique()} transmissions on A and {spots_b['time'].nunique()} on B. At the "
                   f"{len(both)} receivers that heard both, the middle receiver has {int(per_a[both].median())} reports on A and "
                   f"{int(per_b[both].median())} on B. A long test aims for {DALE_MIN_SPOTS} or more on each; the published method keeps only receivers with {DALE_SITE_MIN}.")
    lengths = [(hi - lo).total_seconds() / 60 for _, _, lo, hi in blocks]
    return {"a": spots_a, "b": spots_b, "time_based": True, "alternating": False, "labeled": False, "blocks": True,
            "t0": sched_start, "t_end": sched_end, "block_min": int(round(float(np.median(lengths)))), "n_blocks_set": len(blocks),
            "n_blocks": len(blocks), "default": {"A": "A", "B": "B"},
            "schedule": [(n, a, lo, hi, sum(lo <= t < hi for t in all_stamps)) for n, a, lo, hi in blocks]}


def _azimuth_points(ta_all, tb_all, an):
    """One row per receiver for the world map: where it is (km, bearing), whether only A, only B or both heard it, how much
    stronger A was than B (for both, from the same numbers the scatter chart uses), and each antenna's SNR there."""
    both = ta_all.index.intersection(tb_all.index)
    gap = an["shared_all"]["gap"] if "shared_all" in an else pd.Series(dtype=float)
    rows = [(ta_all.at[r, "km"], ta_all.at[r, "bearing"], "only_a", np.nan, ta_all.at[r, "snr"], np.nan)
            for r in ta_all.index.difference(both)]
    rows += [(tb_all.at[r, "km"], tb_all.at[r, "bearing"], "only_b", np.nan, np.nan, tb_all.at[r, "snr"])
             for r in tb_all.index.difference(both)]
    rows += [(ta_all.at[r, "km"], ta_all.at[r, "bearing"], "both", float(gap.get(r, ta_all.at[r, "snr"] - tb_all.at[r, "snr"])),
              ta_all.at[r, "snr"], tb_all.at[r, "snr"]) for r in both]
    return pd.DataFrame(rows, columns=["km", "bearing", "group", "gap", "snr_a", "snr_b"])


def _azimuth_map_section(points, an, names, noun, units, home, callsign, scale):
    """The world map for a comparison, with a choice of what the cells show and how much of the world to draw."""
    k = KM_PER_MILE if units == "mi" else 1
    views = _views(units)
    layers = {"Which antenna is stronger": "advantage", f"SNR with {names['A']}": "snr_a", f"SNR with {names['B']}": "snr_b",
              "Receivers only": "dots"}
    c1, c2 = st.columns([3, 2])
    layer_name = c1.radio("Colour the map by", list(layers), horizontal=True, key="azmap_layer")
    layer = layers[layer_name]
    show_dots = c2.checkbox("Show the receivers", value=False, key="azmap_dots") or layer == "dots"
    fit = fit_radius_km(points, layer, include_points=show_dots)
    views = {"Fit to the data": min(fit, MAX_KM), **views}  # the default: zoomed to where there is something to see
    choice = st.radio("How much of the world", list(views), index=0, horizontal=True, key="azmap_view")
    radius = views[choice]
    map_col, info_col = st.columns([3, 2])
    _chart(map_col, azimuth_map_figure, home[0], home[1], points, names, callsign, units, radius, layer, show_dots, scale,
           label_min=3 if noun == "skimmer" else 5)
    outside = int((points["km"] > radius).sum())
    counts = points["group"].value_counts()
    info_col.markdown(
        f"**{int(counts.get('both', 0))}** {noun}s heard both \u00b7 **{int(counts.get('only_a', 0))}** only {names['A']} \u00b7 "
        f"**{int(counts.get('only_b', 0))}** only {names['B']}" + (f" \u00b7 {outside} beyond this view" if outside else ""))
    if int(counts.get("both", 0)) != an["reach"]["both"]:
        info_col.caption(f"This map counts every {noun} with a known position that was heard in the test. The result leaves some "
                         f"out (see **Data used**), so it counts {an['reach']['both']} that heard both.")
    for side in ("a", "b"):
        far = an["dx"][side]
        if far:
            info_col.markdown(f"Farthest {noun} for {names[side.upper()]}: **{far['km'] / k:,.0f} {units}** ({far['who']})")
    info_col.caption(
        "The station is at the centre. Distance from the centre is true distance from you and the angle is true compass "
        "bearing, so a straight line from the centre is the path the signal takes. Each coloured cell is one direction "
        f"(30\u00b0) and distance band, shown only where at least {MIN_CELL} {noun}s were heard, with its number written in it from {3 if noun == 'skimmer' else 5}. "
        f"(The direction tables and the summary need {BIN_MIN_SHARED} {noun}s in a direction before it counts; fewer is a hint.) "
        + ("Blue cells are where A was stronger and orange where B was; a brighter colour is a bigger difference and a more solid "
           "cell rests on more receivers. The number is how many dB stronger the winning antenna was, so it is always positive, and "
           f"the colour says which one. It averages A minus B at the {noun}s that heard both antennas, so it will not equal the "
           "difference between the two SNR layers, which also count a " + noun + " that heard only one." if layer == "advantage" else
           "The colour is the average SNR in the cell." if layer in ("snr_a", "snr_b") else
           "Filled dots heard both antennas, open rings only one.")
        + " Blank means nobody there heard it, which also happens wherever there are no receivers, such as over the oceans.")


def _sector_detail(shared, adv, label, width_deg, names, noun):
    """One sentence about the chosen direction: how many receivers, who is stronger, and the 95% range."""
    row = adv[adv["label"] == label]
    if row.empty or int(row["n"].iloc[0]) == 0:
        return f"No {noun} in that direction."
    center, n = float(row["center"].iloc[0]), int(row["n"].iloc[0])
    sector = (((shared["bearing_a"] + width_deg / 2) % 360) // width_deg).astype(int)
    d = shared[sector == int(round(center / width_deg))]["delta"].to_numpy()
    text = f"**{label}: {n} {noun}{'s' if n != 1 else ''} heard both.** {_lead_text(names, float(d.mean()))}."
    if n >= 3:
        t_value = t_crit(n - 1)
        half = t_value * float(d.std(ddof=1)) / np.sqrt(n)
        text += f" 95% range: {_range_text(names, float(d.mean()) - half, float(d.mean()) + half)}."
    else:
        text += " Too few for a range."
    return text


def _shared_counts_note(an, noun):
    """Why 'heard both' and 'compared' are different numbers: the Receiver by receiver settings, then pairing, each step named with its own count."""
    both, every, n = an["reach"]["both"], len(an["shared_all"]), an["strength"]["n"]
    cut = an.get("leave_out")
    kept = cut["kept"] if cut and 0 < cut["kept"] < both else None
    text = f"**{both} {noun}s heard both sides in the comparison.**"
    if kept:
        text += f" The Receiver by receiver settings keep {kept} of them."
    if an["paired"] and every != (kept or both):
        text += (f" {every} of {'those' if kept else 'them'} heard both in the same pair of neighbouring transmissions, which is what the strength "
                 "comparison needs.")
    if n != both:
        text += f" The strength result rests on {n}."
    return text


_FOLD_CSS = ("<style>:is(.st-key-full_summary,.st-key-picture_help) details{border:1.5px solid rgba(128,128,128,.55)}"
             ":is(.st-key-full_summary,.st-key-picture_help) summary:hover{background:rgba(128,128,128,.12)}</style>")


def _main_line(an, names):
    """The main numbers in one line for the top of the Quick look: the dB with its range and how many stations it rests on, e.g.
    'Doublet +4.4 dB (95% range 2.7–6.0) · 40 stations compared'."""
    s = an["strength"]
    if not s["n"]:
        return ""
    side = "A" if s["mean"] > 0 else "B"
    lo, hi = (s["lo"], s["hi"]) if side == "A" else (-s["hi"], -s["lo"])
    span = "" if math.isnan(lo) else f" (95% range {lo:.1f}–{hi:.1f})"
    lead = "±0 dB" if abs(s["mean"]) < 0.05 else f"{esc(names[side])} +{abs(s['mean']):.1f} dB"
    return f"{lead}{span} · {s['n']} station{'s' if s['n'] != 1 else ''} compared"


# st.html and st.markdown strip drawings (SVG) out, so the card is put in by a component; its text is made safe in compare_picture
_PICTURE = st.components.v2.component(
    "picture_summary", html='<div id="card"></div>', css=PICTURE_CSS,
    js='export default function({ data, parentElement }) { parentElement.querySelector("#card").innerHTML = data.html }')


def _picture_summary(an, q, names, units, home, aim, rounds):
    """The answer as pictures, first on the page: the map, the dial, who heard you and each pair."""
    with st.container(border=True, key="picture_summary"):
        html = picture_summary_html(an, q, names, units, home, aim, rounds)
        try:
            _PICTURE(data={"html": html}, key="picture_card")
        except StreamlitAPIException:                    # the component is not there (the test runner has none): the words without the drawings
            st.html(f"<style>{PICTURE_CSS}</style>{html}")


def _quick_look(an, q, names, units, aim):
    """Right under the pictures, in a slim strip: who was louder where with each range (overall, by where a directional antenna
    points or by the compass directions that stood out, and DX), a small compass rose, the DX count and the farthest station.
    What the pictures already show (the verdict, who heard you) is not said again."""
    with st.container(border=True, key="quick_look"):
        main = _main_line(an, names)
        st.markdown('<div style="display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 12px">'
                    '<span style="font-size:.68rem;letter-spacing:.1em;opacity:.6;font-weight:700">QUICK LOOK</span>'
                    f'<span style="font-size:.88rem;opacity:.75">{main}</span></div>', unsafe_allow_html=True)
        tiles = [(f"{label} ({units})" if label == "Farthest" else label, a, b, w)
                 for label, a, b, w in q["tiles"] if label in ("DX stations", "Farthest")]
        bars, side = st.columns([1.6, 1.15], vertical_alignment="center")
        bars.markdown(quick_bars_html(q["rows"], names), unsafe_allow_html=True)
        with side:
            rose, counts = st.columns([1, 1.2], vertical_alignment="center", gap="small")
            _chart(rose, quick_rose, direction_advantage(an["shared"], 45), aim[2] if aim else None, aim[1] if aim else None)
            counts.markdown(quick_tiles_html(names, tiles), unsafe_allow_html=True)
        few = any(r.get("few") for r in q["rows"])
        st.caption("✓ sure · grey = not sure · bar = average, line = 95% range · rose = by compass"
                   + (" · (dashed) = only stations with few reports heard both" if few else "")
                   + (f", {'arrow' if aim[1] == BEAM else 'dashed line'} = {esc(names[aim[0]])}" if aim else
                      " · Beam or dipole? Set it in *How this test was set up*."))


WIRE_PICKS = {"N–S": 0, "NE–SW": 45, "E–W": 90, "SE–NW": 135}  # anything in between: the degrees box
BEAM_PICKS = {"N": 0, "NE": 45, "E": 90, "SE": 135, "S": 180, "SW": 225, "W": 270, "NW": 315}


def _aim_pick_label(deg, beam):
    """The button that matches `deg`, or None when it was fine-tuned off every button (a wire runs both ways, so 315 is SE–NW)."""
    picks = BEAM_PICKS if beam else WIRE_PICKS
    deg = int(deg) % (360 if beam else 180)
    return next((label for label, d in picks.items() if d == deg), None)


def _aim_picked():
    """A direction button was pressed: it sets the degrees (pressing the lit one again changes nothing)."""
    label = st.session_state.get("cmp_aim_pick")
    picks = BEAM_PICKS if st.session_state.get("cmp_aim_kind") == test_link.AIM_KINDS["beam"] else WIRE_PICKS
    if label in picks:
        st.session_state["cmp_aim_deg"] = picks[label]


def _aim_inputs(names, home, callsign):
    """Optional: which side is a directional antenna and which way it points, so the result can be split by front, side and back
    (a beam) or broadside and off the ends (a wire dipole or doublet). Picked with compass buttons and shown on a map centred on
    the station; the degrees fine-tune it. Returns (side, kind, degrees) or None."""
    for key in ("cmp_aim_side", "cmp_aim_kind", "cmp_aim_deg"):
        if key in st.session_state:  # set again so the boxes show a value a link filled in on an earlier run (the browser
            st.session_state[key] = st.session_state[key]  # otherwise draws them at their defaults while the result uses it)
    with _box("Directional antenna (optional)"):
        st.caption("A beam, dipole or doublet? Say which way it points and the result is also split by where it should be best.")
        side = st.radio("Which one is directional?", ["Neither", "A", "B"], horizontal=True, key="cmp_aim_side",
                        format_func=lambda x: x if x == "Neither" else f"{x}: {names[x]}")
        if side == "Neither":
            return None
        controls, picture = st.columns([1.35, 1])
        kinds = list(test_link.AIM_KINDS.values())
        kind = controls.radio("What kind", kinds, key="cmp_aim_kind")
        beam = kind == test_link.AIM_KINDS["beam"]
        st.session_state.setdefault("cmp_aim_deg", 0)
        st.session_state["cmp_aim_pick"] = _aim_pick_label(st.session_state["cmp_aim_deg"], beam)
        controls.pills("Which way does it point?" if beam else "Which way does the wire run?",
                       list(BEAM_PICKS if beam else WIRE_PICKS), key="cmp_aim_pick", on_change=_aim_picked)
        deg = controls.number_input("Fine-tune (°)", min_value=0, max_value=359, step=1, key="cmp_aim_deg",
                                    help=("Where the beam points: 0 = N, 90 = E, 180 = S, 270 = W." if beam else
                                          "The direction the wire runs, either end: a wire running NW–SE is 315 (or 135). "
                                          "It is best broadside, at right angles to the wire."))
        if home is not None:
            _chart(picture, aim_preview_figure, home[0], home[1], callsign, int(deg), BEAM if beam else "wire",
                   COLOR_A if side == "A" else COLOR_B)
        return side, BEAM if beam else "wire", int(deg)


def _lead_cell(names, delta, lo, hi):
    """'Doublet +3.3 dB, sure' for a table cell: who was louder, and whether the whole 95 % range is on that side."""
    if delta is None or math.isnan(delta):
        return "–"
    if abs(delta) < 0.05:
        return "no difference"
    text = f"{names['A' if delta > 0 else 'B']} +{abs(delta):.1f} dB"
    if math.isnan(lo):
        return text + ", too few"
    return text + (", sure" if lo > 0 or hi < 0 else ", not sure")


def _only_one_section(an, names, noun, units, points, home, callsign, scale):
    """Who heard only one antenna: the farthest each side in one line, where they all were on a small map, and the full lists
    folded. These receivers are not in the dB figure."""
    only_a, only_b = only_one(an["ta"], an["tb"])
    if not len(only_a) and not len(only_b):
        return
    k = KM_PER_MILE if units == "mi" else 1

    def far(side, t):
        if not len(t):
            return ""
        row = t.iloc[0]
        return (f'<b style="color:{COLOR_A if side == "A" else COLOR_B}">● {esc(t.index[0])} {row["km"] / k:,.0f} {units} '
                f'{row["compass"]}</b>')
    one = points[points["group"].isin(["only_a", "only_b"])] if points is not None and len(points) else None
    map_col, text_col = st.columns([1, 1]) if one is not None and len(one) and home is not None else (None, st)
    text_col.markdown("**Farthest heard by only one**<br>" + "<br>".join(x for x in (far("A", only_a), far("B", only_b)) if x),
                      unsafe_allow_html=True)
    if map_col is not None:
        _chart(map_col, azimuth_map_figure, home[0], home[1], one, names, callsign, units,
               min(fit_radius_km(one, "dots", include_points=True), MAX_KM), "dots", True, scale)
        text_col.caption(f"The map: where the {len(one)} {noun}s that heard only one antenna were. ○ only {names['A']} (blue) · "
                         f"○ only {names['B']} (orange).")
    with st.expander(f"Every {noun} that heard only one ({len(only_a)} · {len(only_b)})", key="only_one_lists"):
        st.caption(f"Not in the dB figures: those need a {noun} that heard both.")
        cols = st.columns(2)
        for col, side, t in ((cols[0], "A", only_a), (cols[1], "B", only_b)):
            col.markdown(f"{'🔵' if side == 'A' else '🟠'} **Only {names[side]}: {len(t)}**")
            if not len(t):
                continue
            col.dataframe(pd.DataFrame({
                noun.capitalize(): t.index, units: (t["km"] / k).round().astype(int), "Dir": t["compass"],
                "Cont.": [c or "?" for c in t["continent"]], "SNR": t["snr"].round().astype(int)}),
                hide_index=True, width="stretch", height=min(35 * (len(t) + 1) + 3, 250))


def _dx_section(dx, names, noun):
    """How each antenna did with receivers on other continents: heard by how many, and louder at the ones that heard both."""
    if dx is None:
        return
    home = CONTINENTS.get(dx["home"], dx["home"])
    t = dx["total"]
    if not t["a"] and not t["b"]:
        st.caption(f"DX: no {noun} outside {home} heard either side.")
        return
    box = st.expander(f"DX by continent: {noun}s outside {home} ({t['a']} · {t['b']})", key="dx_table")
    with box:
        _dx_table(dx, names, noun)


def _dx_table(dx, names, noun):
    """The DX table: for each continent, how many heard each side and only one, and who was louder at the ones that heard both."""
    t = dx["total"]
    rows = dx["rows"].to_dict("records") + ([t] if len(dx["rows"]) > 1 else [])
    st.dataframe(pd.DataFrame({
        "Where": [r["label"] for r in rows],
        "Louder there": [f"({_lead_cell(names, r['left_delta'], math.nan, math.nan).replace(', too few', '')}, few reports)"
                         if not r["compared"] and r.get("left") else _lead_cell(names, r["delta"], r["lo"], r["hi"]) for r in rows],
        "Compared": [f"{r['compared']} (+{r['left']} few)" if r.get("left") else str(r["compared"]) for r in rows],  # all text: a column of text and numbers cannot be drawn
        "🔵 heard": [r["a"] for r in rows], "🟠 heard": [r["b"] for r in rows],
        "Only 🔵": [r["only_a"] for r in rows], "Only 🟠": [r["only_b"] for r in rows]}),
        hide_index=True, width="stretch", height=min(35 * (len(rows) + 1) + 3, 320))
    st.caption(f"DX = a {noun} on a continent other than yours, from its callsign. *Louder there* is the average difference at "
               f"the DX {noun}s that heard both (*Compared*); *sure* means its whole 95% range is on that side. 🔵 = {names['A']}, "
               f"🟠 = {names['B']}. Only {noun}s counted in the comparison are here.")


@st.cache_data(show_spinner=False, max_entries=12, ttl=3600)
def _map_html(group, _locs, home, label, callsign, show_all, tiles, units, title, fit_spots, scale, noun):
    """One side's map as HTML. Drawing it is the slowest part of the page and it depends only on the spots and the map settings, so it
    is remembered: moving the slider or flipping a switch no longer redraws both maps, and a saved example is drawn once for everyone.
    (`_locs` is not part of the key: receiver positions come with the spots.)"""
    return build_map(group, _locs, home, label, callsign, show_all, tiles, units, compute_stats(group, _locs, home)["farthest"],
                     title=title, fit_spots=fit_spots, scale=scale, noun=noun).get_root().render()


def _auto_min_reports(spots_a, spots_b, locs, home, long_test, offset, floor, min_km, weak_pct):
    """default_min_reports, remembered until the spots or the averaging settings change (it works out every receiver several times)."""
    sig = (len(spots_a), len(spots_b), long_test, offset, floor, round(min_km), weak_pct)
    cached = st.session_state.get("_auto_min")
    if not (cached and cached[0] == sig):
        trend = None if long_test else slider_trend(spots_a, spots_b, locs, home, "snr", offset, floor, min_km, weak_pct)
        value, step = min_reports_plan(spots_a, spots_b, locs, home, long_test, offset, floor, min_km, weak_pct, trend=trend)
        cached = st.session_state["_auto_min"] = (sig, value, step, trend)  # the trend is kept for the table and chart
    st.session_state["_auto_min_step"] = cached[2]  # how far the next step moves the result, when it opens where it settled
    return cached[1]


def _min_reports_caption(noun, chosen, auto, long_test, shown, total, step=None):
    """One line under the 'at least this many reports' slider: how many receivers are on the table out of how many heard both
    antennas, and why the slider sits where it does."""
    if chosen == 1:
        text = f"Showing all {shown} {noun}s that heard both antennas."
        if auto == 1:
            return text + f" Too few {noun}s have more than one report on each antenna to filter this test, so none are left out."
        return text + f" A {noun} heard once on an antenna can swing the biggest gain; raise the slider for steadier averages."
    text = f"Showing {shown} of {total} {noun}s that heard both antennas: those with {chosen} or more reports on each."
    if chosen > auto:
        return text + f" That is above where it opens ({auto}): fewer {noun}s, steadier averages."
    if chosen < auto:
        return text + f" That is below where it opens ({auto}): more {noun}s, rougher averages."
    if not long_test and step is not None:
        return text + (f" It opens at {auto} because the result has settled there: going from {auto} to {auto + 1} moves the average by "
                       f"only {step:.1f} dB. Below that, a {noun} heard once or twice on an antenna can swing it; above it, only the "
                       f"{noun}s that heard you most are left, so the number keeps changing as fewer remain.")
    if not long_test:
        return text + " It opens at 2 so that one lucky report cannot set a result; move the slider to see more or fewer."
    if chosen == DALE_MIN_SPOTS:
        return text + f" A long test aims for {DALE_MIN_SPOTS} or more per antenna."
    return text + f" A long test aims for {DALE_MIN_SPOTS}, but this one is shorter, so it opens at {chosen} to leave enough {noun}s."


def _linear_average_view(spots_a, spots_b, an, names, noun, locs, home, kind, callsign, paired=None, floor=None, min_km=0.0,
                         weak_pct=0, default_min=1):
    """The SNR average (the standard comparison) next to the same comparison worked out by averaging power instead of dB,
    overall and by direction, and
    when to use which."""
    st.markdown(
        "Reports use dB, a logarithmic scale. The **SNR average** (the standard comparison) measures the **typical SNR difference "
        "at each receiver**. The **linear average** converts SNR to power ratios, averages them for each antenna, then converts back "
        "to dB and subtracts. Linear power averages signal power over time, and it gives stronger "
        "signals more weight, so it needs many reports per receiver. The SNR average is the typical dB difference, and one "
        "strong report can't dominate it, so it holds up better with few reports. Both compare **relative signal strength "
        "at the same receivers**, not absolute antenna gain.")
    with st.expander("Show the arithmetic"):
        st.markdown(
            "1. For every report, turn dB into power: **power = 10 ^ (dB / 10)**\n"
            "2. Average those power numbers for each antenna.\n"
            "3. Turn each average back into dB: **dB = 10 x log10(average power)**\n"
            "4. Subtract the two. That is the relative gain of A against B.\n\n"
            "Example: reports of 0, 0, 0 and 20 dB are powers of 1, 1, 1 and 100. Their average is 25.75, which is **14.1 dB**. "
            "Averaging the dB numbers directly gives 5 dB. The single strong report counts for much more in power.")
    min_spots = st.slider(f"Only {noun}s with at least this many reports on each antenna", 1, 60, default_min,
                          key=f"pm_min_spots_{default_min}",
                          help=f"A long test aims for {DALE_MIN_SPOTS} or more per receiver on each antenna, and the published "
                               f"method keeps only receivers with {DALE_SITE_MIN} or more. A short test can't reach that, but "
                               "raising this drops receivers heard only once or twice, whose single reports can swing a power "
                               "average.")
    s_ = an["strength"]
    pm = power_method(spots_a, spots_b, locs, home, min_spots=min_spots, floor=floor, offset=an["power"]["offset"], min_km=min_km,
                      weak_pct=weak_pct)
    if paired is not None and (paired[0]["time"].nunique() + paired[1]["time"].nunique()
                               != spots_a["time"].nunique() + spots_b["time"].nunique()):
        st.caption(f"The linear average uses every transmission ({spots_a['time'].nunique()} on A, {spots_b['time'].nunique()} on B), "
                   "because averaging power needs no partner transmission. The SNR average compares only paired transmissions "
                   f"({paired[0]['time'].nunique()} on A, {paired[1]['time'].nunique()} on B).")
    if pm["n"] < 2:
        st.info(f"Too few {noun}s heard both antennas with that many reports each. Lower the setting above.")
        return
    if min_spots < DALE_SITE_MIN:
        strict = power_method(spots_a, spots_b, locs, home, min_spots=DALE_SITE_MIN, floor=floor, offset=an["power"]["offset"],
                              min_km=min_km, weak_pct=weak_pct)
        st.caption(f"With the published minimum of {DALE_SITE_MIN} reports on each antenna, "
                   + (f"{strict['n']} {noun}s qualify: linear average {_lead_text(names, strict['mean'])}."
                      if strict["n"] >= 2 else f"too few {noun}s qualify ({strict['n']}), so a long test is needed for that."))
    m1, m2 = st.columns(2)
    m1.metric("SNR average: typical dB difference at the same receiver", _card_lead(s_["mean"]))
    m1.caption(f"{s_['n']} {noun}s. 95% range: {_range_text(names, s_['lo'], s_['hi'])}.")
    m2.metric("Linear average: each receiver's average power, A against B", _card_lead(pm["mean"]))
    m2.caption(f"{pm['n']} {noun}s. 95% range: {_range_text(names, pm['lo'], pm['hi'])}."
               + (" Reports or receivers you left out above are left out here, but not from the SNR average." if floor is not None or min_km or weak_pct else ""))
    if names["A"] != "A" or names["B"] != "B":
        st.caption(f"A is {names['A']}. B is {names['B']}.")
    gap = abs(s_["mean"] - pm["mean"]) if not np.isnan(s_["mean"]) else np.nan
    if not np.isnan(gap):
        if gap < 1.0:
            st.success(f"The two agree within 1 dB ({gap:.1f} dB apart), so how it is averaged isn't driving the answer. That is a consistency check, not proof.")
        else:
            st.warning(f"The two are {gap:.1f} dB apart. That usually means a few strong reports, or {noun}s with only one or "
                       "two reports each, are pulling the linear average. Try raising the minimum reports above.")
    if pm["near_floor"] >= 0.1:
        st.warning(f"{pm['near_floor']:.0%} of the reports are at or below {WSPR_FLOOR_DB} dB, the edge of what WSPR can decode. "
                   "Signals too weak to decode never appear at all, so the weaker antenna's weakest reports are missing, which can "
                   "shrink the apparent difference. Ticking the box to ignore these reports is a check on how much they matter, "
                   "not a correction. Compare how many receivers heard each antenna too.")
    elif pm["dropped"]:
        st.caption(f"{pm['dropped']} reports at or below {WSPR_FLOOR_DB} dB were ignored.")

    st.subheader("By direction, both ways")
    width = st.radio("Sector width", [45, 30, 15], horizontal=True, key="lin_width", format_func=lambda w: f"{w}\u00b0")
    adv_default = direction_advantage(an["shared"], width)
    adv_linear = direction_advantage(pm["sites"].rename(columns={"gain": "delta"}), width)
    tops = [float(a["delta"].abs().max()) for a in (adv_default, adv_linear) if a["delta"].notna().any()]
    shared_scale = max(4.0, float(np.ceil(max(tops) / 2) * 2)) if tops else 4.0
    left, right = st.columns(2)
    left.markdown("**SNR average**")
    _chart(left, direction_advantage_chart, adv_default, names, width, callsign, scale=shared_scale)
    right.markdown("**Linear average**")
    _chart(right, direction_advantage_chart, adv_linear, names, width, callsign, scale=shared_scale)
    both = adv_default.assign(linear=adv_linear["delta"], n_linear=adv_linear["n"])
    both = both[(both["n"] > 0) | (both["n_linear"] > 0)]
    st.dataframe(pd.DataFrame({
        "Direction": both["label"], f"{noun.capitalize()}s": both["n"].astype(int),
        "SNR average": [_gain_text(v) for v in both["delta"]], "Linear average": [_gain_text(v) for v in both["linear"]]}),
        width="stretch", hide_index=True, height=min(38 * (len(both) + 1), 360))
    st.caption("Both charts use the same scale, so you can compare bar lengths. Where the two differ a lot in one direction, "
               "a few strong reports from there are probably pulling the linear average.")

    with st.expander(f"Receiver by receiver, both ways"):
        t = pm["table"]
        default = an["shared_all"]["delta"] if "shared_all" in an else pd.Series(dtype=float)
        view = pd.DataFrame({
            noun.capitalize(): t.index, "Reports A": t["spots_a"].astype(int).to_numpy(),
            "Reports B": t["spots_b"].astype(int).to_numpy(), "Linear average": [_gain_text(v) for v in t["gain"]],
            "SNR average": [_gain_text(default.get(i, np.nan)) for i in t.index]}).sort_values("Reports A", ascending=False)
        st.dataframe(view, width="stretch", hide_index=True, height=min(38 * (len(view) + 1), 380))

    st.subheader("Which should you use?")
    left, right = st.columns(2)
    left.markdown(
        "**SNR average: the typical dB difference at the same receiver**\n\n"
        "Best for a **quick test** (8 to 16 transmissions, switching after each one). A and B are measured minutes apart, so "
        "fading and band changes mostly cancel, and one very strong report can't dominate. It gives a summary and ranges by "
        "direction and distance.\n\n"
        "*Limits:* it averages in dB, which isn't a power average, and it assumes conditions barely change between "
        "neighbouring transmissions, which isn't always true (WSPR SNR can move several dB between 2-minute windows). It "
        "relies on having many receivers to average that out.")
    right.markdown(
        "**Linear average: each receiver's average power**\n\n"
        "Best for a **long test**: run one antenna for 30 minutes to an hour, then the other, and repeat for several hours. "
        "Each receiver then hears you 20 to 40 times on each antenna. For every receiver, the site averages all its reports "
        "for A and all its reports for B (as power, not dB) and compares the two averages.\n\n"
        "Any single report bounces up and down with fading, but over 20 to 40 reports those bounces even out, so the "
        "averages are steady. The result no longer depends on two particular transmissions lining up, and the 95% range "
        "(how far off the answer could plausibly be) comes out narrow.\n\n"
        "*Limits:* it needs many reports per receiver, so on a short test one lucky report can swing the result. Strong "
        "reports count for far more than weak ones, so a single peak can pull the average up. "
        "Reports right at WSPR's -28 dB floor throw it off, and a long run mixes in whatever the band did meanwhile.")
    st.markdown(
        "**In practice:** if the two agree within 1 dB, the answer holds either way. If they don't, look at the reports near the "
        "floor and raise the minimum reports. To use the long-test method as intended, choose **In long blocks** under *Your test* "
        "and give the start time, block length and number of blocks.")


def _glance_rows(an, names, noun, glance, pm):
    """The figures that all answer 'how much stronger?', one row each: its name, this test's reading, and how it is worked out, so
    two different numbers on screen are never a puzzle. `glance` holds what the Receiver by receiver tab worked out (gain_readout,
    and the direction and distance tables); `pm` is the power average. A figure that cannot be worked out is left out."""
    s, rows = an["strength"], []
    if s["n"]:
        how = (f"Pair by pair: at each {noun}, only an A transmission and the B one right after it count. Averaged over the "
               f"{s['n']} {noun}s that heard both in the same pair." if an["paired"] else
               f"Each {noun}'s average power on A minus on B (a long test gives each {noun} many reports), averaged over the "
               f"{s['n']} {noun}s that heard both.")
        rows.append(("**Signal advantage** (the summary's number)", _lead_text(names, s["mean"]), how))
        if glance.get("other"):
            rows.append(glance["other"])
    gr = glance.get("gr")
    if gr and gr["n"] and not pd.isna(gr["mean"]):
        whole = (f"Each {noun}'s {'average power' if glance.get('linear') else 'middle report'} on A minus on B over the whole test, even from rounds where only one side was heard, "
                 f"then averaged over the {gr['n']} {noun}s the Receiver by receiver tab keeps. It follows that tab's settings; "
                 "the summary does too only if \"Use these settings for the summary and the other tabs too\" is on.")
        rows.append(("**Average gain**" + (", whole test" if an["paired"] else ""), _lead_text(names, -gr["mean"]), whole))
        rows.append(("**Typical gain**", _lead_text(names, -gr["typical"]),
                     f"The middle {noun}: half gained more than this and half less. Less pulled around by a few extreme {noun}s."))
    if an["paired"] and pm["n"] >= 2 and not pd.isna(pm["mean"]):  # a long test's summary is already the power average
        rows.append(("**Power average** (Linear average tab)", _lead_text(names, pm["mean"]),
                     f"Each {noun}'s average power instead of its middle dB report, a cross-check. Steadiest on a long test with many "
                     "reports per receiver."))

    def biggest(summary):
        t = summary[summary["receivers"] >= BIN_MIN_SHARED].dropna(subset=["mean"])
        return None if t.empty else t.loc[t["mean"].abs().idxmax()]

    for key, label, what in (("direction", "direction", "compass group"), ("distance", "distance", "distance group")):
        found = glance.get(key)
        if found is None:
            continue
        by, summary = found if key == "direction" else (None, found)
        top = biggest(summary)
        if top is not None:
            group = f"{top['group']} ({direction_degrees(top['group'], by)})" if by else str(top["group"])
            rows.append((f"**Biggest difference by {label}**",
                         f"{group}: {_lead_text(names, -float(top['mean']))} ({int(top['receivers'])} {noun}s)",
                         f"The average gain in each {what}, as set on the Receiver by receiver tab; this is the {what} where it "
                         f"was largest. Groups with fewer than {BIN_MIN_SHARED} {noun}s are skipped. The full table is on that tab."))
    return rows


def _method_summary(spots_a, spots_b, an, names, noun, locs, home):
    """One paragraph for the PDF: the SNR average next to the linear average, and whether they agree."""
    s_ = an["strength"]
    pm = power_method(spots_a, spots_b, locs, home, offset=an["power"]["offset"])
    if pm["n"] < 2 or np.isnan(s_["mean"]):
        return ""
    gap = abs(s_["mean"] - pm["mean"])
    return (f"SNR average (typical dB difference at the same {noun}): {_lead_text(names, s_['mean'])}. "
            f"Linear average (each {noun}'s average power, A against B): {_lead_text(names, pm['mean'])}. "
            + (f"The two agree within 1 dB ({gap:.1f} dB apart)." if gap < 1.0 else
               f"The two are {gap:.1f} dB apart, usually a few strong reports or {noun}s with only one or two reports."))


def _range_text(names, lo, hi):
    """'B ahead by 6.3 to 14.7 dB' when the whole range favours one side; otherwise 'A ahead by 1.4 dB to B ahead by 0.9 dB'."""
    if lo > 0 and hi > 0:
        return f"{names['A']} ahead by {lo:.1f} to {hi:.1f} dB"
    if lo < 0 and hi < 0:
        return f"{names['B']} ahead by {-hi:.1f} to {-lo:.1f} dB"
    return f"{_lead_text(names, lo)} to {_lead_text(names, hi)}"


def _gain_text(v):
    return "-" if pd.isna(v) or abs(v) < 0.05 else f"{'A' if v > 0 else 'B'} +{abs(v):.1f}"


_OCTANTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def _direction_headlines(every, names, noun):
    """The two headline boxes of the direction section: where B gained most and where A gained most, as (label, value, note)."""
    best = best_directions(every, "octant")
    out = []
    for side in ("B", "A"):
        row = best[side]
        label = f"{names[side]} best toward"
        if row is None:
            out.append((label, "\u2013", f"no direction with \u2265 {BIN_MIN_SHARED} {noun}s where {side} is clearly ahead"))
        else:
            gain = row["mean"] if side == "B" else -row["mean"]
            out.append((label, f"{row['group']} +{gain:.1f} dB",
                        f"{int(row['receivers'])} {noun}s \u00b7 95% range {abs(row['low' if side == 'B' else 'high']):.1f} to "
                        f"{abs(row['high' if side == 'B' else 'low']):.1f} dB"))
    return out


def _pick_from_click(picked):
    """Send a click on the 95% range chart or map to the "One receiver over time" list. True when there was one: the caller then
    reruns, and the new click count gives both charts new keys, so they start unselected and an old click cannot undo a later pick
    from the list."""
    now = (picked[0] or {}).get("receiver") if picked else None
    if not now:
        return False
    st.session_state["rx_pick"] = now
    st.session_state["_rx_clicks"] = st.session_state.get("_rx_clicks", 0) + 1
    return True


def _direction_ranges_note(every, ranges, names, noun):
    """One line under the 95% range chart: how many receivers show a clear difference each way, and in which directions."""
    r = ranges.join(every[["bearing_a"]], how="inner")
    where = lambda d: sorted({_OCTANTS[int(((b + 22.5) % 360) // 45)] for b in d["bearing_a"]}, key=_OCTANTS.index)  # noqa: E731
    parts = []
    for side in ("B", "A"):
        d = r[r["clear"] == side]
        if len(d):
            parts.append(f"{names[side]} clearly stronger at {len(d)} ({', '.join(where(d))})")
    unsure, few = int((r["clear"] == "").sum()), int(r["clear"].isna().sum())
    if unsure:
        parts.append(f"can't tell at {unsure}")
    if few:
        parts.append(f"too few reports at {few}")
    head = "; ".join(parts) + "." if parts else ""
    return (f"{head} Click a {noun}, in the chart or on the map, to show it in **One {noun} over time** below. Colour = whole range "
            f"one side of 0 · grey = crosses 0 or < {RANGE_MIN_REPORTS} reports. A beam shows colour in front, grey or the other colour behind.")


def _gain_summary_view(summary, first_col, noun, by=None):
    """A gain_summary table as text for the screen and the PDF: the group, how many receivers, the average and its range.
    With `by` ('octant' or 'quadrant') each direction also says the compass range it covers."""
    def fmt(v):
        return "\u2013" if pd.isna(v) else f"{v:+.1f}"

    def rng(row):
        return "\u2013" if pd.isna(row["low"]) else f"{row['low']:+.1f} to {row['high']:+.1f}"

    return pd.DataFrame({
        first_col: [g if by is None else f"{g} ({direction_degrees(g, by)})" for g in summary["group"]],
        f"{noun.capitalize()}s": summary["receivers"],
        "B \u2212 A (dB)": [fmt(v) for v in summary["mean"]],
        "Verdict": [group_verdict(r["receivers"], r["low"], r["high"]) for _, r in summary.iterrows()],
        "95% range": [rng(r) for _, r in summary.iterrows()]})


def _card_lead(v):
    """A short value for a big summary card, such as 'B +4.9 dB', so a long antenna name can't cut it off."""
    if pd.isna(v) or abs(v) < 0.05:
        return "no difference"
    return f"{'A' if v > 0 else 'B'} +{abs(v):.1f} dB"


def _data_used(spots, map_a, map_b, spots_a, spots_b, an, noun, sep):
    """The per-side counts and a few notes on what went into a comparison, for the screen and the PDF. _data_flow adds the
    step-by-step tables once the Receiver by receiver settings are known."""
    n = lambda x: f"{int(x):,}"  # noqa: E731
    compared = len(spots_a) + len(spots_b)
    heard_a, heard_b = set(map_a["spotter"]), set(map_b["spotter"])
    shared = an["shared_all"]
    reports = pd.concat([spots_a.groupby("spotter").size().reindex(shared.index),
                         spots_b.groupby("spotter").size().reindex(shared.index)], axis=1).min(axis=1).fillna(0)
    enough = {t: int((reports >= t).sum()) for t in (5, 20, 40)}
    rows = {"Spots in the test": [n(len(map_a)), n(len(map_b))],
            "Spots used in the comparison": [n(len(spots_a)), n(len(spots_b))],
            f"{noun.capitalize()}s that heard it": [n(len(heard_a)), n(len(heard_b))]}
    if sep.get("time_based"):
        rows["Transmissions"] = [n(map_a["time"].nunique()), n(map_b["time"].nunique())]
    lines = [f"With at least 5, 20 and 40 reports on each antenna: {enough[5]}, {enough[20]} and {enough[40]} {noun}s."
             + (f" A long test aims for {DALE_MIN_SPOTS} or more, and the published method keeps {DALE_SITE_MIN}."
                if sep.get("blocks") else "")]
    total_tx, used_tx = spots["time"].nunique(), pd.concat([map_a["time"], map_b["time"]]).nunique()
    if sep.get("time_based") and not sep.get("blocks") and total_tx >= 20 and used_tx < total_tx / 2:
        lines.insert(0, f"\u26a0 This quick test uses {used_tx} of the {total_tx} transmissions in the data. For a long test with "
                        "one antenna at a time for 30 minutes or more, choose In long blocks.")
    label = (f"Data used: {n(compared)} spots from {len(set(spots_a['spotter']) | set(spots_b['spotter']))} {noun}s, "
             f"{len(shared)} compared")
    return {"label": label, "rows": rows, "lines": lines}


def _data_flow(all_spots, spots, map_a, map_b, spots_a, spots_b, an, locs, home, noun, units, unpaired, listening_note,
               ghosts, cfg):
    """The data's journey in two short tables, so that every count on the page can be found in one place: the spots, from what
    was loaded to what the comparison used, and the receivers, from everyone who heard both antennas to the ones the strength
    result rests on. `cfg` holds the Receiver by receiver settings (floor, near_km, weak_pct, min_reports) and `applied`, whether
    they also drive the summary. Returns {"tables": {"spots": rows, "receivers": rows}, "notes": [...]}; the rows are lists of
    strings, ready to show."""
    n = lambda x: f"{int(x):,}"  # noqa: E731
    cut = lambda k: "" if not k else f"-{n(k)}"  # noqa: E731
    in_test, compared = len(map_a) + len(map_b), len(spots_a) + len(spots_b)
    gone = (listening_note["total"] - listening_note["kept"]) if listening_note else 0

    outside = len(spots) - in_test
    used_why = "; ".join(([f"{gone} {noun}{'s' if gone != 1 else ''} not on the band during both sides"] if gone else [])
                         + ([f"{unpaired} unpaired transmission{'s' if unpaired != 1 else ''}"] if unpaired else []))
    spot_rows = [
        ["Loaded", n(len(all_spots)), "", "Everything fetched"],
        ["After your sidebar filters", n(len(spots)), cut(len(all_spots) - len(spots)),
         "Band and other filters" if len(all_spots) != len(spots) else "Nothing dropped"],
        ["In the test", n(in_test), cut(outside),
         ("Outside the test's transmissions" + (f", incl. {ghosts} skipped slot{'s' if ghosts != 1 else ''}" if ghosts else ""))
         if outside else "Nothing dropped"],
        ["Used in the comparison", n(compared), cut(in_test - compared), used_why if in_test != compared else "Nothing dropped"],
    ]

    heard_a, heard_b = set(map_a["spotter"]), set(map_b["spotter"])
    both_test = len(heard_a & heard_b)
    after_listen = len(set(spots_a["spotter"]) & set(spots_b["spotter"]))
    gains = lambda m, **kw: len(station_gains(spots_a, spots_b, locs, home, "snr", m, 0.0, **kw))  # noqa: E731
    located = gains(1)
    floor, near_km, weak_pct, min_reports = cfg["floor"], cfg["near_km"], cfg["weak_pct"], cfg["min_reports"]
    rows = []

    def add(step, count, parent, why, used):
        rows.append([step, n(count), "" if parent is None else cut(parent - count), why, used])

    add("Heard both in the test", both_test, None, f"{len(heard_a)} heard A, {len(heard_b)} heard B", "")
    parent = both_test
    if after_listen != parent:
        add("On the band during both sides", after_listen, parent,
            f"{gone} in all were not on the band" if gone else "", "Everything")
        parent = after_listen
    if located != parent:
        add("With a known position", located, parent, "No position for the rest", "Everything")
        parent = located

    near = near_km / (KM_PER_MILE if units == "mi" else 1.0)
    leave_on = floor is not None or bool(near_km) or bool(weak_pct)
    after_leave = gains(1, floor=floor, min_km=near_km, weak_pct=weak_pct) if leave_on else located
    after_min = gains(min_reports, floor=floor, min_km=near_km, weak_pct=weak_pct) if min_reports > 1 else after_leave
    steps = []
    if leave_on:
        steps.append(("After leave-out settings", after_leave, located, "; ".join(
            ([f"reports at or below {WSPR_FLOOR_DB} dB ignored"] if floor is not None else [])
            + ([f"closer than {near:g} {units}"] if near_km else [])
            + ([f"over {weak_pct}% of reports at the floor"] if weak_pct else []))))
    if min_reports > 1:
        steps.append((f"{min_reports}+ reports on each antenna", after_min, after_leave, "The slider setting"))
    final = len(an["shared_all"])
    final_why = "In the same pair of transmissions" if an["paired"] else "Heard both antennas"
    tab_used = "Summary and all tabs" if cfg["applied"] else "Receiver tab only"
    if cfg["applied"]:
        for step in steps:
            add(*step, tab_used)
        add("Used for the strength result", final, after_min, final_why, "Strength result")
    else:
        add("Used for the strength result", final, located, final_why, "Strength result")
        for step in steps:
            add(*step, tab_used)

    notes = [f"Spots and {noun}s are counted separately: a {noun} that is left out takes all of its spots with it, so the two "
             "tables do not add up to each other."]
    if an["paired"]:
        notes.append(f"The Receiver by receiver tab counts any {noun} that heard both antennas. The strength result also needs "
                     f"the {noun} to hear both within the same pair of neighbouring transmissions, so it can use fewer.")
    return {"tables": {"spots": spot_rows, "receivers": rows}, "notes": notes}


def _thin_slots(listening, slots):
    """The transmission slots in which far fewer receivers than usual reported anything on the band: a sign that wspr.live is
    missing most of the reports for that slot (seen at the start of each hour in some 2024 data). `listening` is from
    fetch_listening and `slots` the times of the test's transmissions. Returns the affected times, oldest first."""
    per_slot = listening.groupby("time")["spotter"].nunique()
    if len(per_slot) < 10 or per_slot.median() < 100:  # a quiet band has few receivers anyway, so nothing to compare with
        return []
    return sorted(t for t in slots if per_slot.get(t, 0) < 0.25 * per_slot.median())


def _test_setup(sep, names, kind, callsign, label, file_date, bands, pa, pb, offset):
    """What went into a comparison, for the PDF's Test setup section: the settings as rows, and the schedule of the test (the
    blocks, or the transmissions in order) as a table, so the analysis can be repeated from the report alone."""
    watts = lambda dbm: 10 ** ((dbm - 30) / 10)  # noqa: E731
    rows = [("Transmitter" if kind == "WSPR" else "Callsign", callsign), ("Location", label),
            ("Data source", "WSPR (wspr.live)" if kind == "WSPR" else "Reverse Beacon Network"),
            ("Date (UTC)", _pretty_date(file_date)), ("Band", bands), ("Antenna A", names["A"]), ("Antenna B", names["B"])]
    multi_day = len(file_date) > 8
    fmt = (lambda t: f"{t:%d %b %H:%M}") if multi_day else (lambda t: f"{t:%H:%M}")
    table = None
    if sep.get("blocks"):
        rows.append(("Switching", f"In long blocks, {sep['n_blocks']} blocks, about {sep['block_min']} minutes each"))
        table = (["Block", "Antenna", "From (UTC)", "To (UTC)", "Transmissions"],
                 [[str(n), a, fmt(lo), fmt(hi), str(c)] for n, a, lo, hi, c in sep["schedule"]], [0.12, 0.14, 0.26, 0.26, 0.22])
    elif sep.get("labeled"):
        rows.append(("Switching", f"After every transmission ({len(sep['log'])} transmissions, listed below)"))
        table = (["Transmission (UTC)", "Antenna"], [[fmt(t), lab] for t, lab in sep["log"][:80]], [0.5, 0.5])
    else:
        rows.append(("Switching", "By frequency: " + sep["default"]["A"] + " and " + sep["default"]["B"]))
    if kind == "WSPR":
        rows.append(("Transmit power", f"A {pa:.0f} dBm ({watts(pa):.2g} W), B {pb:.0f} dBm ({watts(pb):.2g} W)"))
    if offset:
        rows.append(("Power correction", f"B shifted by {offset:+.1f} dB to match A's power"))
    note = ("To repeat this analysis, load the same callsign, date and band in the app, choose the same way of switching, and "
            "enter these blocks or transmissions.") if table else ""
    return {"rows": rows, "table": table, "note": note}


def _summary_tiles_html(an, names, rounds, noun):
    """Three tiles above the summary: how much stronger the leader was, how many receivers that rests on, and which was stronger in each round."""
    s, r = an["strength"], an["reach"]
    color = {"A": COLOR_A, "B": COLOR_B}
    if s["n"]:
        side = "A" if s["mean"] > 0 else "B"
        lo, hi = (s["lo"], s["hi"]) if side == "A" else (-s["hi"], -s["lo"])
        if abs(s["mean"]) < 0.05:
            big, sub, edge = "0.0 dB", "no difference at the receivers that heard both", COLOR_TIE
        else:
            who = f"{names[side]} stronger" if s["call"] in ("A", "B") else f"{names[side]} ahead, but not decisive"
            big, sub, edge = f"{abs(s['mean']):.1f} dB", f"{who} (95% range {lo:.1f} to {hi:.1f} dB)", color[side]
    else:
        big, sub, edge = "—", f"no {noun} heard both, so strength can't be compared", COLOR_TIE
    only = f"{r['only_a']} heard only A, {r['only_b']} heard only B"
    if r["both"] != s["n"]:  # some that heard both could not be paired or placed, so say which number this is
        count_tile = (f"{noun.capitalize()}s compared", f"{s['n']}", f"of {r['both']} that heard both. {only}", COLOR_TIE)
    else:
        count_tile = (f"{noun.capitalize()}s that heard both", f"{s['n']}", only, COLOR_TIE)
    tiles = [("Signal advantage", big, sub, edge), count_tile]
    if rounds is not None and len(rounds) >= 3:
        a_r, b_r = int((rounds["delta"] > 0).sum()), int((rounds["delta"] < 0).sum())
        tiles.append(("Stronger in", f"A {a_r} · B {b_r}", f"of {len(rounds)} rounds, an A transmission and the B one after it", COLOR_TIE))
    elif s["n"]:
        tiles.append((f"{noun.capitalize()}s that were stronger on", f"A {s['wins_a']} · B {s['wins_b']}", f"tied at {s['ties']}", COLOR_TIE))
    cells = "".join(
        f'<div style="flex:1 1 210px;border:1px solid rgba(128,128,128,.3);border-left:5px solid {edge};border-radius:10px;'
        f'padding:10px 14px"><div style="font-size:.8rem;opacity:.7">{esc(head)}</div>'
        f'<div style="font-size:1.6rem;font-weight:700;line-height:1.3">{esc(big)}</div>'
        f'<div style="font-size:.82rem;opacity:.75">{esc(sub)}</div></div>' for head, big, sub, edge in tiles)
    return f'<div style="display:flex;flex-wrap:wrap;gap:10px;margin:2px 0 10px 0">{cells}</div>'


def _headline_html(names, bands):
    """The title of the result, 'Loop (A) vs Dipole (B) on 20 m', with A and B in their colours."""
    e = esc
    on = " on " + re.sub(r"(\d)m\b", r"\1 m", bands) if bands else ""
    if names["A"] == "A" and names["B"] == "B":
        body = f'<span style="color:{COLOR_A}">A</span> vs <span style="color:{COLOR_B}">B</span>{e(on)}'
    else:
        body = (f'<span style="color:{COLOR_A}">{e(names["A"])} (A)</span> vs '
                f'<span style="color:{COLOR_B}">{e(names["B"])} (B)</span>{e(on)}')
    return f'<div style="font-size:1.45rem;font-weight:700;line-height:1.35;margin:2px 0 8px 0">{body}</div>'


def _setup_line(sep, names, kind):
    """One line saying what the comparison assumed, so a wrong guess is spotted without opening anything."""
    if sep.get("blocks"):
        sides = [a for _, a, _, _, _ in sep["schedule"]]
        span = (f"{sep['t0']:%H:%M} to {sep['t_end']:%H:%M} UTC" if sep["t0"].date() == sep["t_end"].date()
                else f"{sep['t0']:%d %b %H:%M} to {sep['t_end']:%d %b %H:%M} UTC")
        how = (f"switched in long blocks (these results use {sep['n_blocks']} blocks of about {sep['block_min']} minutes, "
               f"{sides.count('A')} on A and {sides.count('B')} on B, from {span})")
    elif sep.get("labeled"):
        log = sep["log"]
        order = [str(lab) for _, lab in log]
        detail = (f"{len(log)} transmissions from {log[0][0]:%H:%M} UTC, order "
                  + " ".join(order[:8]) + (" …" if len(order) > 8 else ""))
        calls = (st.session_state.get("tx_call"), st.session_state.get("tx_call_b"))
        if all(calls):                               # each antenna under its own callsign: the callsign says which, not a switch
            how = f"each under its own callsign ({detail})"
            names = {"A": f"{names['A']} ({calls[0]})", "B": f"{names['B']} ({calls[1]})"}
        elif any(x == y for x, y in zip(order, order[1:])):   # some neighbours on the same antenna: do not claim a switch each time
            how = f"labelled transmission by transmission ({detail})"
        else:
            how = f"switched after every transmission ({detail})"
    elif sep.get("time_based"):
        how = "separated by time window"
    else:
        how = "separated by frequency"
    who = f"A is {names['A']} and B is {names['B']}, " if (names["A"], names["B"]) != ("A", "B") else ""
    if how.startswith("each under") and not who:
        who = f"A is {names['A']} and B is {names['B']}, "
    return (f"Assumed setup: {who}{how}. If that is not what you did, open \"How this test was set up\" just below to change it.")


_APPLY_KEY = "leave_apply"  # the switch on the Receiver by receiver tab that sends its settings to the summary as well


def _leave_out_note(floor_on, near, weak_pct, units):
    """What the leave-out settings drop, in plain words, empty when nothing is dropped."""
    return ", ".join(([f"reports at or below {WSPR_FLOOR_DB} dB left out"] if floor_on else [])
                     + ([f"receivers closer than {near:g} {units} left out"] if near else [])
                     + ([f"stations with more than {weak_pct}% of their reports at the floor left out"] if weak_pct else []))


def _leave_out_choices(kind, units):
    """The leave-out settings as the Receiver by receiver tab last held them (from the session, so they can be read before
    that tab is drawn): (floor in dB or None, nearest distance to keep in km, share of floor reports that drops a station,
    plain-words note). All off until the tab has been drawn once."""
    ss = st.session_state
    floor_on = kind == "WSPR" and bool(ss.get("avg_floor"))
    near, weak_pct = float(ss.get(f"avg_near_{units}") or 0), int(ss.get("avg_weak") or 0)
    return ((WSPR_FLOOR_DB if floor_on else None), near * (KM_PER_MILE if units == "mi" else 1.0), weak_pct,
            _leave_out_note(floor_on, near, weak_pct, units))


def _leave_out_box(kind, units):
    """The controls that leave reports or receivers out of the averages on the Receiver by receiver and Linear average tabs.
    Returns (floor in dB or None, the nearest distance to keep in km, the share of floor reports that drops a station, and a
    plain-words note of what is left out, empty when nothing is)."""
    ss = st.session_state
    in_use = bool(ss.get("avg_floor") or ss.get(f"avg_near_{units}") or ss.get("avg_weak"))  # shut by default, so say when it is doing something
    with st.expander("Leave out some reports or receivers" + (" (in use)" if in_use else ""), key="leave_box"):
        f1, f2, f3 = st.columns(3)
        floor_on = kind == "WSPR" and f1.checkbox(
            f"Ignore reports at or below {WSPR_FLOOR_DB} dB", key="avg_floor",
            help="WSPR can only decode down to about -28 dB. A report at that edge is unreliable, and the weaker antenna's "
                 "weakest reports are often missing altogether.")
        near = float(f2.number_input(f"Leave out receivers closer than ({units})", 0, 5000, step=10, key=f"avg_near_{units}",
                                     help="Close stations can hear you by ground wave, which says little about the antenna's "
                                          "take-off angle. Leave at 0 to keep every receiver."))
        weak_pct = int(f3.number_input("Drop a station if more than this % of its reports are at the floor", 0, 100, step=5,
                                       key="avg_weak", disabled=kind != "WSPR",
                                       help="Stations that only hear you at the very edge, below about -27 dB, give weak and "
                                            "noisy numbers. Instead of ignoring just those reports, this removes the whole "
                                            "station when more than this share of its reports (both antennas together) are at "
                                            "the floor. Leave at 0 to keep every station."))
        st.caption("This changes the dashboard and the charts and tables on this tab, and the linear average on the Linear "
                   "average tab. " + ("The summary and the other tabs use it too, because the switch above is on."
                                      if ss.get(_APPLY_KEY) else
                                      "The summary, the SNR average and the other tabs are not changed unless you switch on "
                                      "\"Use these settings for the summary and the other tabs too\" above."))
    note = _leave_out_note(floor_on, near, weak_pct, units)
    return (WSPR_FLOOR_DB if floor_on else None), near * (KM_PER_MILE if units == "mi" else 1.0), weak_pct, note


FLOOR_HINT_MIN = 3  # fewer far-apart receivers than this is not worth a hint


def _set_weak_pct(pct):
    st.session_state["avg_weak"] = pct


def _floor_hint(table, full_a, full_b, kind, noun, weak_pct):
    """A hint above the Receiver by receiver results when some receivers hear one antenna FAR_APART_DB or more stronger than the
    other, which is where reports at WSPR's floor are most likely, and the rule that drops stations with many reports at the
    floor would remove some of them. It offers that rule at SUGGESTED_WEAK_PCT with one click. Nothing is shown for RBN, once
    the rule is already on, or when the rule would not drop anything."""
    if kind != "WSPR" or weak_pct:
        return
    n, total = far_apart(table)
    if n < FLOOR_HINT_MIN:
        return
    dropped = len(mostly_weak(full_a, full_b, SUGGESTED_WEAK_PCT) & set(table.index))
    if not dropped:
        return
    st.info(f"**{n} of {total} {noun}s hear one antenna {FAR_APART_DB:g} dB or more stronger than the other.** Receivers like "
            f"these often have many reports at WSPR's floor (about −28 dB), where the weaker antenna's reports go missing and "
            f"the gap looks smaller than it really is. A good first step is to drop the stations with more than "
            f"{SUGGESTED_WEAK_PCT}% of their reports at the floor, which would drop {dropped} {noun}{'s' if dropped != 1 else ''}.")
    st.button(f"Drop stations with over {SUGGESTED_WEAK_PCT}% of their reports at the floor", key="floor_hint_apply",
              on_click=_set_weak_pct, args=(SUGGESTED_WEAK_PCT,),
              help="This sets *Drop a station if more than this % of its reports are at the floor*, in *Leave out some reports "
                   "or receivers* above, and you can change it there. It changes this tab and the Linear average tab; the "
                   "summary changes only if the switch below is on.")


def _dashboard(every, reference, noun, pairwise=None, trend=None, chosen=None, opened=None, settled=False, long_test=False):
    """The monitoring dashboard: the few numbers to watch as the slider moves, to see whether the result has settled.
    `every` is the receivers left at this slider setting; `reference` is the receivers left where the slider opens, which is
    what picks the direction to watch (so the choice does not hop about as the slider moves). `pairwise` is (receivers, average
    gain) taken pair by pair, for a test that alternates; None when the test is not judged that way. `trend` is the result at each
    slider setting (slider_trend), shown as a chart and a table with the setting `chosen` marked, and `opened` where the slider opened (`settled` when it opened there because the result settles, not on a fixed default). `long_test` swaps in the note for long blocks, where the band changing is the likelier reason a line keeps moving."""
    signed_db = lambda v: "–" if v is None or pd.isna(v) else f"{v:+.1f} dB"  # noqa: E731
    gr = gain_readout(every)
    ss = st.session_state
    by = "quadrant" if str(ss.get("gs_groups", "")).startswith("Quadrants") else "octant"  # follows "Group directions as" below
    directions = GAIN_QUADRANTS if by == "quadrant" else GAIN_OCTANTS
    auto = busiest_direction(reference, by)  # follows the data until you pick a direction yourself
    if "dash_dir_a" not in ss or ss["dash_dir_a"] == ss.get("dash_dir_a_auto") or ss["dash_dir_a"] not in directions:
        ss["dash_dir_a"] = auto
    ss["dash_dir_a_auto"] = auto
    if ss.get("dash_dir_b", "Off") not in ["Off"] + directions:  # a direction the other grouping does not have
        ss["dash_dir_b"] = "Off"
    title = "Monitoring dashboard"  # shut by default, so the charts below are what most people see; the headline stays in its title
    if gr["n"] and not pd.isna(gr["mean"]):
        title += f": average gain {signed_db(gr['mean'])} over {gr['n']} {noun}{'s' if gr['n'] != 1 else ''}"
    with st.expander(title, key="dash_box"):
        st.caption("Has it settled? Raise the slider a step at a time and watch these numbers. When they stop moving the result is "
                   "steady, "
                   f"as long as at least {ENOUGH_RECEIVERS // 2} to {ENOUGH_RECEIVERS} {noun}s are left. Relative gain is B minus A in dB: "
                   "above zero, B was stronger.")
        c_n, c_avg, c_typ, c_big, c_small = st.columns(5)
        c_n.metric(f"{noun.capitalize()}s", gr["n"], help=f"How many {noun}s are left at this slider setting.")
        c_avg.metric("Average gain", signed_db(gr["mean"]),
                     help=f"The average relative gain of all {gr['n']} {noun}s left. For an antenna that radiates equally in "
                          "every direction this is its overall gain. For a directional antenna it has no physical meaning "
                          "by itself, but it still shows whether the result is settling.")
        c_typ.metric("Typical gain", signed_db(gr["typical"]),
                     help=f"The middle relative gain of the {gr['n']} {noun}s left: half were above it and half below.")
        c_big.metric("Biggest gain", signed_db(gr["biggest"]), gr["biggest_who"] or None, delta_color="off", delta_arrow="off",
                     help=f"The largest relative gain at any one {noun}, and which {noun} it was. A {noun} far out of line with "
                          "the rest is an outlier, usually from too few reports. It tends to go away as the slider rises.")
        c_small.metric("Smallest gain", signed_db(gr["smallest"]), gr["smallest_who"] or None, delta_color="off", delta_arrow="off",
                       help=f"The smallest relative gain at any one {noun}, and which {noun} it was. A {noun} far out of line "
                            "with the rest is an outlier, usually from too few reports.")
        if pairwise is not None and pairwise[0]:
            c_pair, c_why = st.columns([1, 4])
            c_pair.metric("Signal advantage", signed_db(pairwise[1]), f"{pairwise[0]} {noun}{'s' if pairwise[0] != 1 else ''}",
                          delta_color="off", delta_arrow="off",
                          help="The summary's number, on the same receivers as the tiles above: for each one, only an A transmission "
                               "and the B transmission right after it count, and only where the receiver heard both. Shown as a gain "
                               "(B minus A), like the tiles above.")
            c_why.caption("This is the summary's Signal advantage. The gains above use every report a receiver made, including "
                          "rounds where it heard only one antenna, so the two can differ by a few tenths of a dB. If they stay "
                          "close as you raise the slider, the result does not depend on how it is averaged.")
        if trend is not None and len(trend) >= 2:
            shown = trend[trend["receivers"] >= ENOUGH_RECEIVERS // 2]
            if len(shown) >= 2:
                with st.expander("How the result changes as the slider rises"):
                    st.markdown(
                        "**How to read this.** Each point is the same test with the slider at that setting.\n\n"
                        f"- **Lower settings** keep more {noun}s, so the range is narrower. But some were heard only once or twice, and "
                        "one lucky or unlucky report can swing the result. That is the wide grey band on the left.\n"
                        f"- **Higher settings** keep only {noun}s heard many times. Each is steadier and the outliers drop out, but "
                        f"fewer {noun}s are left, so the range widens, and the ones left are the nearer, stronger ones. The weak, far "
                        "ones are gone, and they are where reports near WSPR's floor (about \u221228 dB) are partly missing because "
                        "they cannot be decoded, which pulls the gap toward zero. So the gain reads higher.\n"
                        + (
                        "- **The setting to trust.** In a long test the lines may never flatten completely. Over hours the band keeps "
                        "changing: it can open to other parts of the world, such as Europe coming alive late in the day, or it can fade "
                        "and close to places that were coming in well earlier. Either one changes which "
                        f"{noun}s hear you and how strongly, so the average gain can drift up or down as the test goes on. A line that "
                        "keeps drifting is usually the band changing, not a sign that you need more reports. To check, open **Receiver by "
                        f"receiver** and look at **One {noun} over time**: if the same {noun}s get stronger or weaker on both antennas as the "
                        "test goes on, it is the band. In Dale's experience a long test is usually settled somewhere between "
                        f"{DALE_MIN_SPOTS} and {DALE_SITE_MIN} reports per antenna at each {noun}. Keep at least 5 to 10 {noun}s whatever you pick."
                        if long_test else
                        "- **The setting to trust** is where the grey band stops jumping and the lines flatten, with plenty of "
                        f"{noun}s left. "
                        + (f"The slider opens there, as long as at least {SETTLED_MIN_RECEIVERS} are left. " if settled else
                           f"The slider opens at {opened} here: a long test aims for {DALE_MIN_SPOTS} reports on each antenna (Dale's "
                           f"method), or the most that still leaves enough {noun}s. " if opened is not None and opened >= 5 else
                           f"The slider opens at {opened} here, because no setting settled with at least {SETTLED_MIN_RECEIVERS} "
                           f"{noun}s left. ")
                        + "Keep at least 5 to 10 whatever you pick."))
                    _chart(st, slider_trend_chart, shown, chosen, opened)
                    if chosen is not None:
                        st.caption(f"The summary and all the tabs use {chosen} or more reports ({len(every)} {noun}s). Turn that off with "
                                   "\"Use these settings for the summary and the other tabs too\" above."
                                   if st.session_state.get(_APPLY_KEY) else
                                   f"Only this tab uses the slider; the summary and the other tabs count every {noun}. Turn on "
                                   "\"Use these settings for the summary and the other tabs too\" above to change that.")
                    table = {"Reports needed on each antenna": [f"{int(m)}" + ("  \u25c0 now" if m == chosen else "") for m in shown["reports"]],
                             f"{noun.capitalize()}s": shown["receivers"].astype(int).to_numpy(),
                             "Average gain": [signed_db(v) for v in shown["average"]],
                             "Typical gain": [signed_db(v) for v in shown["typical"]]}
                    if shown["signal"].notna().any():
                        table["Signal advantage"] = [signed_db(v) for v in shown["signal"]]
                    table["Biggest gain"] = [signed_db(v) for v in shown["biggest"]]
                    table["Smallest gain"] = [signed_db(v) for v in shown["smallest"]]
                    st.dataframe(pd.DataFrame(table), width="stretch", hide_index=True, height=min(38 * (len(shown) + 1), 420))
                    st.caption("The table has the same numbers as the chart. The \u25c0 marks where the slider is now.")
        st.markdown("###### Watch a direction")
        picks = st.columns(2)
        for col, key, options in ((picks[0], "dash_dir_a", directions), (picks[1], "dash_dir_b", ["Off"] + directions)):
            with col:
                d = st.selectbox("Direction to watch" if key.endswith("a") else "A second direction (optional)", options,
                                 key=key, format_func=lambda o: o if o == "Off" else f"{o} ({direction_degrees(o, by)})", help="The average relative gain of the receivers in this compass direction from "
                                               "you, which is where a directional antenna's gain shows. It opens on the "
                                               "direction with the most receivers. The directions follow the Octants (8) or "
                                               "Quadrants (4) choice under Average relative gain by direction and distance.")
                if d != "Off":
                    n, mean = direction_average(every, d, by)
                    st.metric(f"{d} average gain", signed_db(mean), f"{n} {noun}{'s' if n != 1 else ''}", delta_color="off",
                              delta_arrow="off")
                    if 0 < n < BIN_MIN_SHARED:
                        st.caption(f":orange[Only {n} {noun}{'s' if n != 1 else ''} in this direction, a hint, not a number.]")
        if gr["n"] < ENOUGH_RECEIVERS:
            st.caption(f":orange[Only {gr['n']} {noun}s left. With fewer than {ENOUGH_RECEIVERS}, a handful of stations decide "
                       "the answer.]")


def compare_view(spots, locs, home, label, callsign, file_date, tiles, show_all, units, split, gap_khz,
                 scale, noun, kind, all_spots):
    """Compare antennas: separate `spots` into an A side and a B side (by frequency, time window, timed blocks,
    or every other transmission), then say which one is getting out better, by how much, and in which directions."""
    # The summary follows the Receiver by receiver slider unless this is switched off, so the headline and the dashboard count the
    # same receivers. For WSPR only: RBN keeps counting every skimmer that heard both.
    st.session_state.setdefault(_APPLY_KEY, kind == "WSPR")
    top = st.container()  # the answer comes first; the setup it rests on sits just below it
    notes = top.container()
    setup = st.container()
    details = st.container()
    scroll_now = bool(st.session_state.pop("_scroll_top", False))  # the result is drawn above the setup: bring it into view
    confirmed = bool(st.session_state.get("setup_ok"))
    with setup:  # open until you say it is right, then it folds away and the result is all you see
        box = st.expander("How this test was set up" if confirmed else "Check how this test was set up", expanded=not confirmed,
                          key="setup_box")
    with box:
        if confirmed:
            st.caption("Change anything here and the result above updates.")
        else:
            st.info("I guessed how you switched, from the spots. Check it below and fix anything that is wrong, then confirm "
                    "and I will work out the result.")
        name_a, name_b = _name_inputs()
        if split == SPLIT_FREQ:
            sep = _separate_by_frequency(spots, gap_khz)
        else:
            sep = _separate_by_log(spots)
        if sep is None:
            return
        spots_a, spots_b = sep["a"], sep["b"]
        if len(set(sep.get("bands", ()))) > 1:  # shown above the result, which is where a reader looks
            notes.warning(f"A is on {sep['bands'][0]} and B is on {sep['bands'][1]}. That compares two bands, not two antennas: "
                          "the bands open and close differently, so a winner here says little about the antennas. For an antenna "
                          "test, use the same band for both.")
        if spots_a.empty or spots_b.empty:
            st.warning("One side has no spots. Adjust the selection above, or the filters in the sidebar.")
            return
        aim = _aim_inputs({"A": clean_name(name_a) or clean_name(sep["default"]["A"]) or "A",
                           "B": clean_name(name_b) or clean_name(sep["default"]["B"]) or "B"}, home, callsign)
        if not confirmed:
            st.button("This matches what I did: show the result", type="primary", key="confirm_setup",
                      on_click=lambda: st.session_state.update(setup_ok=True, _scroll_top=True))
            return
        map_a, map_b = spots_a, spots_b  # the maps and timeline show everything that was heard
        unpaired = 0
        if kind == "WSPR" and sep.get("time_based"):
            if sep.get("labeled") and count_pairs(spots_a, spots_b) >= 1:
                # An alternating test is judged pair by pair, and a pair has exactly one transmission on each antenna, so
                # the time on the air is equal by construction. A transmission with no partner on the other antenna has
                # nothing to be compared with, so it is left out of the comparison (it still shows on the maps). Thinning
                # the longer side at random instead could throw away a paired transmission and leave nothing to compare.
                spots_a, spots_b = spots_a[spots_a["round"].notna()], spots_b[spots_b["round"].notna()]
                sep["exposure"] = None
                unpaired = (map_a["time"].nunique() - spots_a["time"].nunique()
                            + map_b["time"].nunique() - spots_b["time"].nunique())
                if unpaired:
                    notes.caption(f"\u2139\ufe0f {unpaired} transmission{'s' if unpaired != 1 else ''} had no partner on the other "
                               "antenna, so they are left out of the A/B comparison (they still show on the maps).")
            else:
                if sep.get("labeled"):  # no A has a B close enough to pair with: still run it, on every report, and say why it may be off
                    spots_a, spots_b = spots_a.drop(columns="round"), spots_b.drop(columns="round")
                    notes.warning(_no_pairs_warning(spots_a, spots_b, {"A": "A", "B": "B"}))
                # For WSPR the time on the air that matters is the transmissions that actually happened (2 minutes each),
                # not the scheduled minutes: a transmitter that picks its slots at random can put far more of them on one side.
                n_a, n_b = spots_a["time"].nunique(), spots_b["time"].nunique()
                sep["exposure"] = (2.0 * n_a, 2.0 * n_b) if abs(n_a - n_b) > 1 else None
        listening_note = None
        if kind == "WSPR" and sep.get("time_based"):
            bands = set(spots_a["band"]) | set(spots_b["band"])
            if len(bands) == 1:
                times = pd.concat([spots_a["time"], spots_b["time"]])
                try:
                    with st.spinner("Checking which receivers were on the band\u2026"):
                        listening, truncated = load_listening(next(iter(bands)), times.min().to_pydatetime(),
                                                              (times.max() + pd.Timedelta(minutes=2)).to_pydatetime(),
                                                              example=st.session_state.get("_example") or None)
                    if truncated:
                        # a cut-off list would leave out receivers that really were on the band, so it is not used to drop anyone
                        notes.warning("wspr.live's list of which receivers were on the band was cut off at its row limit, so I "
                                      "could not check who was on the band during both sides' transmissions. Every receiver that "
                                      "heard you is counted, so a receiver that hops between bands can make one side look as if "
                                      "it reached more. A shorter test, on one band and one day, avoids this.")
                        eligible = set(spots_a["spotter"]) | set(spots_b["spotter"])
                    else:
                        eligible = eligible_receivers(spots_a, spots_b, listening)
                        heard = set(spots_a["spotter"]) | set(spots_b["spotter"])
                        listening_note = {"kept": len(heard & eligible), "total": len(heard)}
                    thin = [] if truncated else _thin_slots(listening, set(times.unique()))
                    if thin:
                        notes.warning(f"wspr.live seems to be missing most of the reports for {len(thin)} of your "
                                   f"{times.nunique()} transmissions (for example {', '.join(f'{x:%H:%M}' for x in thin[:4])} UTC): far "
                                   "fewer receivers than usual reported anything on this band in those slots. Spots from them are "
                                   "undercounted, which can favour whichever antenna was on the air at other times. This is a gap in "
                                   "wspr.live's own data, mostly in older dates; a recent test is not affected.")
                    spots_a = spots_a[spots_a["spotter"].isin(eligible)]
                    spots_b = spots_b[spots_b["spotter"].isin(eligible)]
                except WsprError as exc:
                    notes.warning(f"Couldn't check which receivers were on the band ({exc}). Receivers that are on the band only in some "
                               "time slots may make one side look like it reached more.")
                if spots_a.empty or spots_b.empty:
                    notes.warning("No receiver was on the band during both sides' transmissions, so there is nothing fair to "
                               "compare. Try a longer test.")
                    return
        names = {"A": clean_name(name_a) or clean_name(sep["default"]["A"]) or "A",
                 "B": clean_name(name_b) or clean_name(sep["default"]["B"]) or "B"}  # no markup or links from a typed name or a link
        if names["A"] == names["B"]:  # the names become table headings, so they have to differ
            names = {"A": names["A"] + " (A)", "B": names["B"] + " (B)"}

        # ---- power: WSPR sends it with every spot; for RBN you can say what you ran
        with _box("Power"):
            if kind == "WSPR":
                pa, pb = median_power_dbm(spots_a), median_power_dbm(spots_b)
                watts = lambda dbm: 10 ** ((dbm - 30) / 10)  # noqa: E731
                st.caption(f"Transmit power from the spots: {names['A']} {pa:.0f} dBm ({watts(pa):.2g} W), "
                           f"{names['B']} {pb:.0f} dBm ({watts(pb):.2g} W).")
                normalize = st.checkbox("Correct for any power difference (recommended)", value=True,
                                        help="If the two tests used different power, B's SNR is shifted to A's power so the "
                                             "antennas are compared, not the transmitters.")
            else:
                st.caption("Optional. If the two tests ran at different power, enter both so the comparison is about "
                           "the antennas, not the transmitters. Leave at 0 if you don't know or they were equal.")
                c1, c2 = st.columns(2)
                watts_a = c1.number_input(f"Power for {names['A']} (watts)", min_value=0.0, value=0.0, step=5.0)
                watts_b = c2.number_input(f"Power for {names['B']} (watts)", min_value=0.0, value=0.0, step=5.0)
                pa, pb = db_from_watts(watts_a), db_from_watts(watts_b)
                normalize = True

        full_a, full_b = spots_a, spots_b  # the Receiver by receiver tab always starts from these
        lin = bool(sep.get("blocks"))  # a long test: each receiver's average power, not the middle of its reports
        leave_out, leave_text, applied_min, leave_fallback = None, "", None, False
        if st.session_state.get(_APPLY_KEY):  # the tab's settings narrow the summary's strength figures too
            floor_, near_km, weak_, leave_text = _leave_out_choices(kind, units)
            applied_min = int(st.session_state.get("rx_min_reports_" + ("blk" if sep.get("blocks") else "pair"))
                              or _auto_min_reports(full_a, full_b, locs, home, bool(sep.get("blocks")),
                                                   (pa - pb) if normalize and pa is not None and pb is not None else 0.0,
                                                   floor_, near_km, weak_))
            if applied_min > 1 or floor_ is not None or near_km or weak_:
                leave_out = dict(min_spots=applied_min, floor=floor_, min_km=near_km, weak_pct=weak_)
        an = analyze(spots_a, spots_b, locs, home, pa, pb, normalize, units, exposure=sep.get("exposure"), linear=lin, leave_out=leave_out)
        if leave_out and (not an["leave_out"]["kept"] or not an["strength"]["n"]):  # nothing left to compare: use everything
            an = analyze(spots_a, spots_b, locs, home, pa, pb, normalize, units, exposure=sep.get("exposure"), linear=lin)
            leave_out, leave_fallback = None, True
        # The same strength figure counted the other way, so both are on screen and the reader sees why they differ: with the
        # receivers the Receiver by receiver slider keeps when the summary counts everyone, with everyone when it uses the slider's.
        other = None
        if not leave_fallback:
            floor_o, near_o, weak_o, _ = _leave_out_choices(kind, units)
            blocks_o = bool(sep.get("blocks"))
            m_o = int(st.session_state.get("rx_min_reports_" + ("blk" if blocks_o else "pair"))
                      or _auto_min_reports(full_a, full_b, locs, home, blocks_o, an["power"]["offset"], floor_o, near_o, weak_o))
            if leave_out:
                other = analyze(spots_a, spots_b, locs, home, pa, pb, normalize, units, exposure=sep.get("exposure"), linear=lin)
            elif m_o > 1 or floor_o is not None or near_o or weak_o:
                other = analyze(spots_a, spots_b, locs, home, pa, pb, normalize, units, exposure=sep.get("exposure"), linear=lin,
                                leave_out=dict(min_spots=m_o, floor=floor_o, min_km=near_o, weak_pct=weak_o))
                if not other["leave_out"]["kept"]:
                    other = None
            if other is not None and (not other["strength"]["n"] or other["strength"]["n"] == an["strength"]["n"]):
                other = None  # nothing to compare, or the same receivers either way
        # Describe what was heard the way the maps do, from every receiver that heard each side. The fairness checks (listening
        # during both sides, real A/B pairs) decide who counts for the reach and strength summary, but they would otherwise
        # hide a receiver from the "farthest" figure that the map plainly shows.
        ta_all, tb_all = receiver_table(map_a, locs, home), receiver_table(map_b, locs, home)
        far_all_a, far_all_b = _farthest(ta_all), _farthest(tb_all)
        if far_all_a and far_all_b:
            an["dx"] = {**an["dx"], "a": far_all_a, "b": far_all_b}
        an["dx"] = {**an["dx"], "far_a": int((ta_all["km"] > FAR_KM).sum()), "far_b": int((tb_all["km"] > FAR_KM).sum())}
        rounds = None
        if sep.get("alternating") and "round" in spots_a:
            rounds = round_consistency(spots_a, spots_b, locs, home, an["power"]["offset"])
        n_pairs = count_pairs(map_a, map_b)
        sequential = not sep.get("alternating")
        if sep.get("labeled"):  # a log of mostly unpaired transmissions (A A A B B B) is a one-after-the-other test
            transmissions = map_a["time"].nunique() + map_b["time"].nunique()
            sequential = transmissions > 0 and 2 * n_pairs < 0.5 * transmissions
        if sep.get("blocks"):
            sequential = sep["n_blocks"] < 4  # a few alternations average out the changing band; one A then one B does not
        close_in_time = None
        if sequential and not sep.get("labeled") and not sep.get("blocks"):
            # Two frequencies or two windows sent within a few minutes of each other saw the same band conditions, so the
            # warning that the time of day could explain the difference does not apply.
            all_times = pd.concat([map_a["time"], map_b["time"]])
            span_minutes = (all_times.max() - all_times.min()).total_seconds() / 60
            if span_minutes <= SIMULTANEOUS_MINUTES:
                sequential, close_in_time = False, span_minutes
        verdict = build_verdict(an, names, exposure=sep.get("exposure") if sep.get("time_based") else None,
                                rounds=rounds, receiver_word=noun, sequential=sequential,
                                n_pairs=n_pairs if sep.get("alternating") else None)

        if close_in_time is not None:
            verdict["caveats"].append(
                "A and B were sent within " + (f"{close_in_time:.0f} minute{'s' if round(close_in_time) != 1 else ''}"
                                               if close_in_time >= 1 else "a minute") +
                " of each other, so they saw the same band conditions and the time of day is not a concern here.")
        home_cont = continent_of(callsign) if callsign else ""
        dx_info = dx_breakdown(an["ta"], an["tb"], an["shared"], home_cont, left=an.get("shared_left"), pairs=an.get("pairs"))
        aim_table = aim_breakdown(an["ta"], an["tb"], an["shared"], aim[2], aim[1], left=an.get("shared_left"), pairs=an.get("pairs")) if aim else None
        icons = [icon for icon, _ in verdict["points"]]
        extra = [("\U0001F310", dx_point(dx_info, names, noun, units))] if dx_info else []
        if aim_table is not None:
            extra.append(("\U0001F3AF", aim_point(aim_table, names, aim[0], aim[1], aim[2], noun)))
        at = icons.index("\U0001F30D") + 1 if "\U0001F30D" in icons else len(icons)
        verdict["points"][at:at] = [x for x in extra if x[1]]
        picked = verdict.setdefault("selection", [])   # how the receivers were chosen: folded under the summary, not warnings
        if listening_note and listening_note["kept"] < listening_note["total"]:
            picked.append(
                f"Only receivers that were on the band during both sides' transmissions are counted ({listening_note['kept']} "
                f"of {listening_note['total']}): they decoded other stations in your transmission slots. Many WSPR receivers hop between bands and are on this band only in some time slots, "
                "which would otherwise look like one side reaching more.")

        if leave_out and an["leave_out"]["kept"] < an["leave_out"]["total"]:
            cut = an["leave_out"]
            pair_note = (f" {an['strength']['n']} of those heard both in the same pair of neighbouring transmissions, which the strength comparison needs, "
                         f"so the strength figures rest on {an['strength']['n']}." if an["paired"] and an["strength"]["n"] < cut["kept"] else "")
            picked.append(
                f"The Receiver by receiver tab keeps {cut['kept']} of the {cut['total']} {noun}s that heard both: " + "; ".join(
                    ([f"at least {applied_min} reports on each antenna"] if applied_min > 1 else []) + ([leave_text] if leave_text else []))
                + f".{pair_note} How many {noun}s heard each side is not changed.")

        other_row = None
        if other is not None:
            sa, so = an["strength"], other["strength"]
            def counting(x):  # "B ahead by 2.7 dB (95% range 1.4 to 4.1)", without repeating the name when the range is on one side
                one_side = (x["lo"] > 0 and x["hi"] > 0) or (x["lo"] < 0 and x["hi"] < 0)
                span = (f"{min(abs(x['lo']), abs(x['hi'])):.1f} to {max(abs(x['lo']), abs(x['hi'])):.1f}" if one_side
                        else _range_text(names, x["lo"], x["hi"]))
                return f"{_lead_text(names, x['mean'])} (95% range {span})"
            if leave_out:
                in_pair = " in the same pair" if an["paired"] else ""
                extra = (f"the extra {noun}s had fewer than {applied_min} reports on at least one antenna, so they swing more" if applied_min > 1 and not leave_text
                         else f"the extra {noun}s are the ones those settings leave out")
                picked.append(f"On all {so['n']} {noun}s that heard both{in_pair} it is {counting(so)}; {extra}.")
                other_row = (f"**Signal advantage, all {noun}s**", _lead_text(names, so["mean"]),
                             f"The same figure on all {so['n']} {noun}s that heard both{in_pair}, instead of the {sa['n']} the Receiver by "
                             f"receiver settings keep, which this summary uses. {extra[0].upper()}{extra[1:]}.")
            else:
                picked.append(
                    f"On the {so['n']} {noun}s the slider keeps ({m_o} or more reports on each antenna) it is {counting(so)}. Turn on "
                    "\"Use these settings for the summary and the other tabs too\" on the Receiver by receiver tab to use it.")
                other_row = (f"**Signal advantage, slider's {noun}s**", _lead_text(names, so["mean"]),
                             f"The same figure on the {so['n']} {noun}s the Receiver by receiver slider keeps ({m_o} or more reports "
                             f"on each antenna), instead of all {sa['n']}, which this summary uses.")
        r, s_, dx = an["reach"], an["strength"], an["dx"]
        k = KM_PER_MILE if units == "mi" else 1
        means_a, means_b = sector_means(ta_all), sector_means(tb_all)
    with top:
        st.markdown(_headline_html(names, ", ".join(sorted(set(map_a["band"]) | set(map_b["band"])))), unsafe_allow_html=True)
        q = quick_look(an, verdict, dx_info, aim_table, KM_PER_MILE if units == "mi" else 1)
        _picture_summary(an, q, names, units, home, aim, rounds)
        _quick_look(an, q, names, units, aim)
        st.markdown(_FOLD_CSS, unsafe_allow_html=True)
        with st.expander("🖼️ **What do these pictures mean?**", key="picture_help"):
            st.markdown(picture_help(an, units, aim, rounds))
        with st.expander("📋 **Every number, in words**, and how sure it is", key="full_summary"):
            st.caption(_setup_line(sep, names, kind))
            st.markdown(_summary_tiles_html(an, names, rounds, noun), unsafe_allow_html=True)
            st.markdown(verdict_card_html(verdict), unsafe_allow_html=True)

    with details:
        st.markdown(_TABS_CSS, unsafe_allow_html=True)
        st.markdown("#### Explore the results")
        st.caption("Each tab answers a different question.")
        tab_result, tab_where, tab_each, tab_method, tab_maps = st.tabs(
            [":material/bar_chart: Result", ":material/explore: Direction & distance", ":material/table_rows: Receiver by receiver",
             ":material/functions: Linear average", ":material/map: Maps"])
        glance = {"other": other_row}  # and what the Receiver by receiver tab works out, for "Numbers at a glance" on the Result tab

        with tab_result:
            st.caption("The scoreboard for each side, who heard you, and a timeline of every spot in the order it happened.")
            snr_note = (f"at the {s_['n']} {noun}s that heard both · each side's own average; the summary uses the difference"
                        if s_["n"] else f"no {noun} heard both")
            avg_a = f"{an['shared']['snr_a'].mean():.1f} dB" if s_["n"] else "—"
            avg_b = f"{an['shared']['snr_b'].mean():.1f} dB" if s_["n"] else "—"
            far = lambda d: (f"{d['km'] / k:,.0f} {units}", d["who"]) if d else ("—", "")  # noqa: E731
            typical = lambda t: (f"{t['km'].median() / k:,.0f} {units}", "") if len(t) else ("—", "")  # noqa: E731
            score_rows = [
                (f"Unique {noun}s that heard you", ("equal time on the air, " if an["equalized"] else "") + ("on the band during both, " if listening_note else "") + "each one counted once · more is better",
                 (r["a"], f"from {r['spots_a']:,} spots"), (r["b"], f"from {r['spots_b']:,} spots"),
                 r["call"] if r["call"] in ("A", "B") else None),
                ("Average SNR", snr_note, (avg_a, ""), (avg_b, ""), s_["call"] if s_["call"] in ("A", "B") else None),
                (f"Farthest {noun}", "your longest path", far(dx["a"]), far(dx["b"]), dx["call"]),
                *([(f"DX {noun}s", f"on other continents · more is better",
                    (dx_info["total"]["a"], f"{dx_info['total']['only_a']} only this one"),
                    (dx_info["total"]["b"], f"{dx_info['total']['only_b']} only this one"),
                    dx_call(dx_info))] if dx_info else []),
                ("Typical distance", "half the stations were closer than this", typical(ta_all), typical(tb_all), None),
                ("Strongest direction", "where your signal was best",
                 (best_direction(means_a), ""), (best_direction(means_b), ""), None),
            ]
            n_a, n_b = map_a["time"].nunique(), map_b["time"].nunique()
            used = _data_used(spots, map_a, map_b, spots_a, spots_b, an, noun, sep)
            pdf_ctx = dict(data_used=used,
                setup=_test_setup(sep, names, kind, callsign, label, file_date, ", ".join(sorted(set(map_a["band"]) | set(map_b["band"]))),
                                  pa, pb, an["power"]["offset"]), 
                names=names, an=an, verdict=verdict, noun=noun, units=units, score_rows=score_rows, callsign=callsign, label=label,
                file_date=file_date, source="WSPR" if kind == "WSPR" else "Reverse Beacon Network",
                bands=", ".join(sorted(set(map_a["band"]) | set(map_b["band"]))),
                test=(f"Test: {n_a} transmission{'s' if n_a != 1 else ''} on A, {n_b} on B" if sep.get("labeled")
                      else "Test: A and B separated by " + ("frequency" if not sep.get("time_based") else "time")),
                time_based=bool(sep.get("time_based")), means_a=means_a, means_b=means_b,
                adv=direction_advantage(an["shared"], 45), counts_note=_shared_counts_note(an, noun),
                az_points=_azimuth_points(ta_all, tb_all, an), home=home, scale=scale,
                method=_method_summary(spots_a, spots_b, an, names, noun, locs, home),
                timeline=(map_a, map_b), dx=dx_info, aim=aim, aim_table=aim_table, rounds=rounds)
            st.download_button(":material/download: Download report (PDF)", data=lambda: compare_report_pdf(pdf_ctx),
                               file_name=f"FarFieldLab_compare_{callsign}_{file_date}.pdf", mime="application/pdf",
                               help="The summary, scoreboard and every chart and table, as a PDF you can keep or share.")
            glance_slot = st.container()  # filled below, once the Receiver by receiver settings are known
            used_slot = st.container()  # likewise
            st.markdown(scoreboard_html(names["A"], names["B"], score_rows), unsafe_allow_html=True)

            st.markdown(f"##### Who heard you on each {'side' if sep.get('time_based') else 'frequency'}?")
            st.markdown(reach_bar_html(r["only_a"], r["both"], r["only_b"]), unsafe_allow_html=True)
            st.caption(f"Each {noun} is counted once, however many times it spotted you. A *spot* is one report, so "
                       "spots always outnumber stations.")
            st.caption(_shared_counts_note(an, noun))
            _only_one_section(an, names, noun, units, pdf_ctx["az_points"], home, callsign, scale)
            _dx_section(dx_info, names, noun)

            st.subheader("Timeline")
            _chart(st, timeline_chart, map_a, map_b, names)
            st.caption("Each faint dot is one spot; the solid dots are the median of each transmission, placed in the "
                       "order they happened (a dotted line marks a long pause). If one colour sits above the other "
                       "throughout, that's a real difference; if they swap places, propagation moved around more than "
                       "the antennas differ.")
            if rounds is not None and len(rounds) >= 3:
                if len(rounds) <= 12:
                    st.caption("Who was stronger in each round, and by how much (dB): "
                               + " \u00b7 ".join("equal" if abs(d) < 0.05 else f"{'A' if d > 0 else 'B'} +{abs(d):.1f}"
                                                 for d in rounds["delta"]))
                else:
                    st.caption(f"{len(rounds)} rounds (one A transmission and the B one after it). A was stronger in "
                               f"{int((rounds['delta'] > 0).sum())}, B in {int((rounds['delta'] < 0).sum())}; the typical "
                               f"round: {_lead_text(names, float(rounds['delta'].median()))}.")

        with tab_where:
            st.caption("Where each antenna was stronger, by compass direction and by how far away the receiver was.")
            az_points = _azimuth_points(ta_all, tb_all, an)
            if len(az_points):
                st.subheader("Where each antenna reached")
                _azimuth_map_section(az_points, an, names, noun, units, home, callsign, scale)
            if s_["n"]:
                st.subheader("Which side is stronger, by direction")
                width = st.radio("Sector width", [45, 30, 15], horizontal=True, key="adv_width",
                                 format_func=lambda w: f"{w}\u00b0", help="Narrower sectors show more detail but each holds fewer receivers.")
                adv = direction_advantage(an["shared"], width)
                have = adv[adv["n"] > 0]
                options = ["All"] + list(have["label"])
                picked = st.pills("Look at one direction", options, default="All", key="adv_sector",
                                  help="Outlines that direction on the chart and gives its numbers.")
                picked = picked if picked in options else "All"
                chart_col, table_col = st.columns([1, 1])
                _chart(chart_col, direction_advantage_chart, adv, names, width, callsign, None if picked == "All" else picked)
                if picked != "All":
                    table_col.markdown(_sector_detail(an["shared"], adv, picked, width, names, noun))
                table_col.dataframe(pd.DataFrame({
                    "Direction": have["label"], f"{noun.capitalize()}s": have["n"].astype(int),
                    "Stronger by": [_gain_text(v) for v in have["delta"]],
                    "Note": ["only " + str(int(n)) + " - treat as a hint" if n < BIN_MIN_SHARED else "" for n in have["n"]]}),
                    width="stretch", hide_index=True, height=min(38 * (len(have) + 1), 420))
                table_col.caption("The longer the bar, the more one side beat the other toward that direction; blue is A and orange "
                                  f"is B. A more solid bar rests on more receivers, and a hatched one on fewer than {BIN_MIN_SHARED}, too few to trust. Unlike "
                                  "the average-SNR chart below, there is nothing to subtract in your head.")
            if means_a.notna().any() or means_b.notna().any():
                st.subheader("Average SNR by direction")
                min_dir = int(st.slider(f"Only directions with at least this many {noun}s", 1, 20, 1, key="snr_dir_min",
                                        help="A direction with only one or two receivers can stretch the chart. Raise this to leave "
                                             "those directions out of the chart (the table keeps them)."))
                if min_dir > 1:
                    means_a, means_b = sector_means(ta_all, min_dir), sector_means(tb_all, min_dir)
                    pdf_ctx["means_a"], pdf_ctx["means_b"] = means_a, means_b
                chart_col, table_col = st.columns([1, 1])
                _chart(chart_col, direction_chart, means_a, means_b, names["A"], names["B"])
                table_col.dataframe(breakdown_table(an["direction"], names, "Direction", noun), width="stretch", hide_index=True,
                                    height=35 * (len(an["direction"]) + 1) + 3)
                table_col.caption("Distance from the centre in the chart is the average SNR toward that direction. In the "
                                  "table, “Stronger by” is measured at the stations that heard both, and a side is "
                                  f"“better” past {DIRECTION_EDGE_DB:g} dB.")
            if len(an["distance"]) and an["distance"][["a", "b"]].to_numpy().sum():
                st.subheader("Distance")
                chart_col, table_col = st.columns([1, 1])
                _chart(chart_col, distance_chart, an["distance"], names)
                table_col.dataframe(breakdown_table(an["distance"], names, "Distance", noun), width="stretch", hide_index=True,
                                    height=35 * (len(an["distance"]) + 1) + 3)
                table_col.caption("Bars show how much stronger one side was at the stations that heard both; a faded bar "
                                  "means fewer than 3 stations, so don't lean on it. A grey bar with a dashed edge, and *few* in the "
                                  "table, = stations that heard both but had too few reports for the Receiver by receiver setting: "
                                  "shown, not counted. "
                                  "Longer paths usually mean a lower take-off angle. If one antenna is stronger close in and the "
                                  "other far out, that's the signature of high-angle versus low-angle performance.")

        with tab_each:
            st.caption(f"Every {noun} that heard both antennas, side by side. Use the slider to leave out {noun}s with only a few "
                       "reports.")
            controls, apply_slot, dash_slot, leave_slot = (st.container(), st.container(), st.container(),
                                                           st.container())  # in the order they are read
            with leave_slot:  # drawn first: what it leaves out decides everything the dashboard and the slider show
                avg_floor, avg_min_km, weak_pct, avg_note = _leave_out_box(kind, units)
                _floor_hint(an["shared_all"], full_a, full_b, kind, noun, weak_pct)
            apply_slot.toggle("Use these settings for the summary and the other tabs too", key=_APPLY_KEY,
                              help="Off, the summary counts every receiver that heard both antennas, and the settings here only "
                                   "change this tab. On, the summary, the scoreboard's strength figures, the direction and distance "
                                   "tabs and the PDF use only the receivers these settings keep (the minimum reports, and anything "
                                   "left out below). How many receivers heard each side is not changed.")
            flow_min = 1
            auto_min = _auto_min_reports(full_a, full_b, locs, home, bool(sep.get("blocks")), an["power"]["offset"], avg_floor,
                                         avg_min_km, weak_pct)
            if s_["n"]:
                blocks_mode = bool(sep.get("blocks"))
                ctrl_method, ctrl_min = controls.columns([2, 3])
                method_label = ctrl_method.radio(
                    f"Average each {noun}'s reports by", ["SNR (dB)", "Linear power"], index=1 if blocks_mode else 0,
                    horizontal=True, key=f"rx_method_{'blk' if blocks_mode else 'pair'}",
                    help="SNR (dB) takes the middle of a station's reports in dB. Linear power turns each report into power, "
                         "averages the power and turns it back into dB. Linear is the proper average of signal power over "
                         "time and suits a long test with many reports per station; the dB middle is steadier when a station "
                         "has only a few reports.")
                ctrl_method.caption("Opens on " + ("Linear power, because a long test gives each " + noun + " many reports, and the power average "
                                                   "is then the proper time average." if blocks_mode else
                                                   "SNR (dB), because a short test gives each " + noun + " only a few reports, and "
                                                   "the middle of the dB reports is steadier than a power average pulled up by one strong one."))
                min_key = f"rx_min_reports_{'blk' if blocks_mode else 'pair'}"
                # Opens at the strictest setting that still leaves enough receivers, and follows the data until you move it
                auto_key = min_key + "_auto"
                if min_key not in st.session_state or st.session_state.get(min_key) == st.session_state.get(auto_key):
                    st.session_state[min_key] = auto_min
                st.session_state[auto_key] = auto_min
                min_reports = int(ctrl_min.slider(
                    f"Only {noun}s with at least this many reports on each antenna", 1, 60,
                    key=min_key,
                    help="Raising this drops stations with few reports. The far, weak ones go first, but each station left has a "
                         "steadier average. To see whether the relative gain has settled, raise it a step at a time and watch the "
                         "biggest and smallest gain: when they stop moving, the result has converged. Keep at least 5 to 10 "
                         "receivers, because with fewer a handful of stations decide the answer. About 5 or more reports on each "
                         "antenna is typical, but how many it takes depends on the test."))
                flow_min = min_reports
                method_key = "linear" if method_label == "Linear power" else "snr"
                plain = method_label == "SNR (dB)" and min_reports == 1 and avg_floor is None and not avg_min_km and not weak_pct
                if avg_note:
                    st.caption("Averages here have " + avg_note + ".")
                fa = full_a if avg_floor is None else full_a[full_a["snr"] > avg_floor]
                fb = full_b if avg_floor is None else full_b[full_b["snr"] > avg_floor]
                if plain:
                    every, scatter_src = an["shared_all"], an["shared"]
                else:
                    every = station_gains(full_a, full_b, locs, home, method_key,
                                          min_reports, an["power"]["offset"], avg_floor, avg_min_km, weak_pct)
                    scatter_src = every
                everyone = (station_gains(full_a, full_b, locs, home, method_key, 1, an["power"]["offset"], avg_floor, avg_min_km,
                                          weak_pct) if min_reports > 1 else every)
                ctrl_min.caption(_min_reports_caption(noun, min_reports, auto_min, blocks_mode, len(every), len(everyone),
                                                      st.session_state.get("_auto_min_step")))
                ctrl_min.caption("Where these counts come from: **Data used**, on the Result tab.")
                if st.session_state.get(_APPLY_KEY):
                    if min_reports != applied_min:  # the summary above used an older setting (first visit from a link): redo it
                        st.rerun()
                    if leave_fallback:
                        apply_slot.warning(f"These settings leave no {noun} that heard both, so the summary still uses every one.")
                    elif leave_out:
                        apply_slot.caption(f"On: the summary and the other tabs use only the {an['leave_out']['kept']} of "
                                           f"{an['leave_out']['total']} {noun}s these settings keep. How many {noun}s heard each "
                                           "side is not changed.")
                    else:
                        apply_slot.caption("On, but these settings leave out nothing, so the summary is unchanged.")
                opening = every if min_reports == auto_min else station_gains(  # where the slider opens
                    full_a, full_b, locs, home, method_key, auto_min, an["power"]["offset"], avg_floor, avg_min_km, weak_pct)
                if every.empty:
                    st.info(f"No {noun} has {min_reports} or more reports on both antennas. Lower the number above.")
                else:
                    trend_sig = (len(fa), len(fb), method_key, an["power"]["offset"], avg_floor, round(avg_min_km), weak_pct,
                                 min_reports, auto_min)
                    cached_trend = st.session_state.get("_trend")
                    if not (cached_trend and cached_trend[0] == trend_sig):
                        wanted = trend_settings(full_a, full_b, locs, home, method_key, an["power"]["offset"], avg_floor, avg_min_km,
                                                weak_pct, extra=(min_reports, auto_min))
                        auto_cached = st.session_state.get("_auto_min")
                        known = auto_cached[3] if auto_cached and len(auto_cached) > 3 and method_key == "snr" else None
                        if known is not None and set(wanted) <= set(known["reports"]):  # already worked out for the opening setting
                            shown_trend = known[known["reports"].isin(wanted)].reset_index(drop=True)
                        else:
                            shown_trend = slider_trend(full_a, full_b, locs, home, method_key, an["power"]["offset"], avg_floor,
                                                       avg_min_km, weak_pct, settings=wanted)
                        cached_trend = st.session_state["_trend"] = (trend_sig, shown_trend)
                    with dash_slot:
                        _dashboard(every, opening, noun, pair_by_pair_gain(every, fa, fb, locs, home, an["power"]["offset"])
                                   if an["paired"] else None, cached_trend[1], min_reports, auto_min,
                                   st.session_state.get("_auto_min_step") is not None, bool(sep.get("blocks")))
                        st.caption("The summary's number is the average over every receiver compared"
                                   f"{', taking each one pair by pair' if an['paired'] else ''}, so it can differ from the "
                                   "average and the typical gain here, most when a few receivers gain far more than the rest.")
                    pdf_ctx["every"], pdf_ctx["scatter_src"] = every, scatter_src
                    pdf_ctx["settings"] = (
                        f"Settings for this section: each {noun}'s reports are averaged by "
                        f"{'linear power' if method_label == 'Linear power' else 'the SNR (dB) median'}; only {noun}s with at least "
                        f"{min_reports} report{'s' if min_reports != 1 else ''} on each antenna are used; "
                        + (avg_note + "; " if avg_note else "no reports or receivers were left out; ")
                        + f"every {noun} counts on its own; distances are in {units}.")
                    pdf_ctx["rx_note"] = (f"Each SNR is the {'average power, in dB,' if method_label == 'Linear power' else 'median'} "
                                          f"of that station's spots"
                                          + (f"; only {noun}s with at least {min_reports} reports on each antenna are included." if min_reports > 1
                                             else "."))
                    ranges = receiver_ranges(fa, fb, every.index, an["power"]["offset"])     # each receiver's own 95% range (Welch)
                    chart_col, table_col = st.columns([1, 1])
                    _chart(chart_col, paired_scatter, scatter_src, names)
                    if plain:
                        table_col.caption(f"{s_['n']} {noun}s heard both. \U0001F535 A was stronger at {s_['wins_a']}, "
                                          f"\U0001F7E0 B at {s_['wins_b']}, tied at {s_['ties']}. Each SNR is the median of that "
                                          f"{noun}'s spots. Click a column heading to sort.")
                    else:
                        wins_a, wins_b = int((every["gap"] > 0).sum()), int((every["gap"] < 0).sum())
                        table_col.caption(f"\U0001F535 A was stronger at {wins_a},\U0001F7E0 B at {wins_b}, tied at "
                                          f"{len(every) - wins_a - wins_b}. Each SNR is the "
                                          f"{'average power, in dB,' if method_label == 'Linear power' else 'median'} of that "
                                          f"{noun}'s spots. Click a column heading to sort.")
                    table_col.dataframe(head_to_head_table(every, units, ranges), width="stretch",
                                        height=min(38 * (len(every) + 1), 420))
                    table_col.caption(f"95% range = B − A from the dB average (Welch), so it can differ a little from the gain column. "
                                      f"✓ = whole range one side of 0 · ? = crosses 0 · few = < {RANGE_MIN_REPORTS} reports on an antenna.")
                    table_col.download_button(":material/download: This table (CSV)", head_to_head_table(every, units, ranges).data.rename(
                                                  columns=lambda c: c.replace("🔵 ", "").replace("🟠 ", "")).to_csv(),
                                              f"FarFieldLab_compare_{callsign}_{file_date}_by_{noun}.csv", "text/csv",
                                              help="Every receiver's average SNR on A and B and the relative gain, as shown.")
                if not every.empty:
                    st.subheader("Relative gain by direction and distance")
                    st.caption(f"Relative gain is B's SNR minus A's SNR at the same {noun}. Think of A as the reference antenna and "
                               f"B as the test antenna: above zero, the test antenna gave that {noun} more signal. Because it is "
                               f"a difference at one {noun}, that {noun}'s own noise level cancels, so {noun}s can be compared "
                               "with each other. This holds when both antennas used the same power and receiver and have "
                               "similar patterns.")
                    gain_dir, gain_dist = st.columns(2)
                    _chart(gain_dir, relative_gain_chart, every, names, units, "direction")
                    _chart(gain_dist, relative_gain_chart, every, names, units, "distance")

                    rows_all = range_rows(every, ranges, names, units)
                    rows_map = range_rows(every, ranges, names, units, locs)
                    n_click = st.session_state.get("_rx_clicks", 0)  # a new key after each click starts the charts unselected
                    st.markdown("##### By direction")
                    c_polar, c_best = st.columns([3, 2])
                    with c_polar:
                        ev_polar = st.altair_chart(receiver_polar_chart(rows_all, names, units), on_select="rerun",
                                                   key=f"rx_polar_sel_{n_click}", width="content")
                    for label, value, note in _direction_headlines(every, names, noun):
                        c_best.metric(label, value)
                        c_best.caption(note)
                    c_best.caption(f"Dot = one {noun}: direction around the circle, distance out from the centre (log scale). "
                                   f"Orange = {names['B']} stronger · blue = {names['A']} stronger · grey ≈ equal · "
                                   f"faint = its range crosses 0. Click a dot to show it in **One {noun} over time**.")

                    with st.expander(f"Each {noun}'s 95% range"):     # folded: the round chart above already tells the story
                        st.caption(_direction_ranges_note(every, ranges, names, noun))
                        ev_rows = st.altair_chart(receiver_rows_chart(rows_all, names), on_select="rerun", key=f"rx_rows_sel_{n_click}",
                                                  width="content")
                        ev_map = st.pydeck_chart(receiver_map_deck(rows_map, home, width=900, height=520), on_select="rerun",
                                                 selection_mode="single-object", key=f"rx_map_sel_{n_click}", height=520)
                    if (_pick_from_click(ev_polar.selection.get(RANGE_PICK, [])) or _pick_from_click(ev_rows.selection.get(RANGE_PICK, []))
                            or _pick_from_click(ev_map.selection.objects.get(RANGE_PICK, []))):
                        st.rerun()

                    st.markdown("##### Average relative gain by direction and distance")
                    c_groups, c_short, c_medium = st.columns([2, 1, 1])
                    groups = c_groups.radio("Group directions as", ["Octants (8)", "Quadrants (4)"], horizontal=True, key="gs_groups",
                                            help="Each direction is centred on its compass point, like the direction charts: N covers "
                                                 "337.5\u00b0 to 22.5\u00b0 for octants, and 315\u00b0 to 45\u00b0 for quadrants.")
                    kk_gs = KM_PER_MILE if units == "mi" else 1.0
                    short_max = float(c_short.number_input(f"Short ends at ({units})", min_value=50, max_value=20000,
                                                           value=1000 if units == "mi" else 1500, step=100, key=f"gs_short_{units}"))
                    medium_max = float(c_medium.number_input(f"Medium ends at ({units})", min_value=100, max_value=20000,
                                                             value=2500 if units == "mi" else 4000, step=100, key=f"gs_med_{units}"))
                    if medium_max <= short_max:
                        st.warning("Medium has to end beyond where Short ends. Using the two numbers in order.")
                        short_max, medium_max = sorted((short_max, medium_max))
                    dir_by = "octant" if groups.startswith("Octants") else "quadrant"
                    dir_sum = gain_summary(every, dir_by)
                    dist_labels = [f"Short: under {short_max:,.0f} {units}", f"Medium: {short_max:,.0f} to {medium_max:,.0f} {units}",
                                   f"Long: over {medium_max:,.0f} {units}"]
                    dist_sum = gain_summary(every, "distance", [short_max * kk_gs, medium_max * kk_gs], dist_labels)
                    glance.update(gr=gain_readout(every), direction=(dir_by, dir_sum), distance=dist_sum,
                                  linear=method_label == "Linear power",
                                  pm_args=dict(min_spots=min_reports, floor=avg_floor, min_km=avg_min_km, weak_pct=weak_pct))
                    gs_dir = _gain_summary_view(dir_sum, "Direction", noun, dir_by)
                    gs_dist = _gain_summary_view(dist_sum, "Distance", noun)
                    pdf_ctx["gain_summary"] = {"direction": gs_dir, "distance": gs_dist}
                    t_dir, t_dist = st.columns(2)
                    t_dir.dataframe(gs_dir, width="stretch", hide_index=True, height=35 * (len(gs_dir) + 1) + 3)
                    t_dist.dataframe(gs_dist, width="stretch", hide_index=True, height=35 * (len(gs_dist) + 1) + 3)
                    st.caption(f"The average of B \u2212 A at the {noun}s in each group, with each {noun} counting once and "
                               f"a 95% range. Above zero, B was stronger there. A group with fewer than {BIN_MIN_SHARED} {noun}s is a "
                               f"hint, not a result. It uses the same averaging ({method_label}) and minimum reports as the charts above.")

                    st.subheader(f"One {noun} over time")
                    reports_a, reports_b = fa.groupby("spotter").size(), fb.groupby("spotter").size()
                    kk = KM_PER_MILE if units == "mi" else 1
                    sort_by = st.radio("Sort the list by", ["A\u2013Z", "Distance", "Direction", "Most reports"], horizontal=True,
                                       key="rx_sort", help="You can also click the box and type part of a callsign to find it.")
                    order_key = {"A\u2013Z": lambda r: r,
                                 "Distance": lambda r: every.at[r, "km_a"],
                                 "Direction": lambda r: every.at[r, "bearing_a"],
                                 "Most reports": lambda r: (-min(reports_a.get(r, 0), reports_b.get(r, 0)), every.at[r, "km_a"])}[sort_by]
                    ranked = sorted(every.index, key=order_key)
                    if st.session_state.get("rx_pick") not in ranked:
                        st.session_state.pop("rx_pick", None)
                    pick = st.selectbox(
                        f"Pick a {noun}", ranked, key="rx_pick",
                        format_func=lambda r: (f"{r} \u00b7 {every.at[r, 'km_a'] / kk:,.0f} {units} "
                                               f"{COMPASS_16[int(((every.at[r, 'bearing_a'] + 11.25) % 360) // 22.5)]} \u00b7 "
                                               f"{reports_a.get(r, 0)} on A, {reports_b.get(r, 0)} on B"))
                    offset = an["power"]["offset"]
                    _chart(st, receiver_time_chart, fa, fb, pick, names, offset, linear=method_label == "Linear power")
                    one_a = fa[fa["spotter"] == pick]["snr"].to_numpy(float)
                    one_b = fb[fb["spotter"] == pick]["snr"].to_numpy(float) + offset
                    linear = method_label == "Linear power"
                    shown = (lambda v: round(_linear_db(v), 1)) if linear else (lambda v: round(float(np.median(v)), 1))  # as in the list
                    m_a, m_b, m_gain = st.columns(3)
                    for col, label, values in ((m_a, names["A"], one_a), (m_b, names["B"], one_b)):
                        col.metric(label, f"{shown(values):.1f} dB")
                        col.caption(f"{'Linear average' if linear else 'Middle of the dB reports'} \u00b7 {len(values)} reports \u00b7 "
                                    f"{'dB average' if linear else 'linear average'} {values.mean() if linear else _linear_db(values):.1f} "
                                    f"\u00b7 {'middle' if linear else 'dB average'} "
                                    f"{np.median(values) if linear else values.mean():.1f} "
                                    f"\u00b7 spread (std) {values.std(ddof=1) if len(values) > 1 else float('nan'):.1f} dB")
                    diff, lo, hi = _gain_interval(one_a, one_b)
                    m_gain.metric("Relative gain B \u2212 A", f"{round(shown(one_b) - shown(one_a), 1):+.1f} dB")
                    m_gain.caption(f"{'Linear power' if linear else 'Middle of the dB reports'}, as in the list. "
                                   f"dB averages: {diff:+.1f} dB"
                                   + (f", 95% range {lo:+.1f} to {hi:+.1f} dB" if not np.isnan(lo) else ", too few reports for a range"))
                    st.caption(f"Each dot is one report from this {noun}; the line is each antenna's average "
                               f"({'linear power' if method_label == 'Linear power' else 'middle of the dB reports'}). "
                               "Wide scatter means the signal was fading or the band was changing, which is why a few reports "
                               "can give a misleading average. In a long-block test the shading shows when each antenna was "
                               "connected.")
                    if sep.get("blocks") and sep.get("t0") is not None:
                        st.subheader("Relative gain over time")
                        block_min = sep["block_min"]
                        t_start = sep["t0"]
                        t_end = sep.get("t_end") or t_start + pd.Timedelta(minutes=block_min * sep["n_blocks_set"])
                        multiples = [m for m in (2, 4, 6, 8) if m * block_min <= (t_end - t_start).total_seconds() / 60]
                        c_len, c_min = st.columns(2)
                        mult = c_len.selectbox("Window length", multiples or [2], index=min(1, max(len(multiples) - 1, 0)),
                                               format_func=lambda m: (f"{m * block_min // 60} hour{'s' if m * block_min != 60 else ''}"
                                                                      if m * block_min >= 60 and m * block_min % 60 == 0
                                                                      else f"{m * block_min:g} minutes"),
                                               key=f"rx_win_len_{block_min}",
                                               help="A window should hold whole A and B blocks so both antennas get equal time. "
                                                    "Two hours (four 30-minute blocks) balances either block order.")
                        win_min = c_min.slider(f"Minimum reports per {noun} in a window", 1, 20, 3, key="rx_win_min",
                                               help=f"Each window is averaged on its own, so it holds fewer reports per {noun} than "
                                                    "the whole test. A low number keeps more stations; a higher one is steadier.")
                        step = pd.Timedelta(minutes=mult * block_min)
                        windows, cursor = [], t_start
                        while cursor < t_end:
                            windows.append((cursor, min(cursor + step, t_end)))
                            cursor += step
                        over_time = gain_by_window(full_a, full_b, locs, home, windows,
                                                   "linear" if method_label == "Linear power" else "snr", win_min, offset,
                                                   receiver=pick, floor=avg_floor, min_km=avg_min_km, weak_pct=weak_pct)
                        if over_time["n"].sum() == 0:
                            st.caption("No window has enough reports at that minimum. Lower it.")
                        else:
                            _chart(st, gain_over_time_chart, over_time, names, pick)
                            st.dataframe(pd.DataFrame({
                                "Window (UTC)": [f"{s:%H:%M}\u2013{e:%H:%M}" for s, e in zip(over_time["start"], over_time["end"])],
                                f"{noun.capitalize()}s": over_time["n"],
                                "Average gain B \u2212 A (dB)": over_time["mean"].round(1),
                                "95% range": [f"{lo:+.1f} to {hi:+.1f}" if not np.isnan(lo) else "" for lo, hi in
                                              zip(over_time["lo"], over_time["hi"])],
                                f"{pick} (dB)": over_time["one"].round(1),
                                f"{pick} reports (A / B)": [f"{a} / {b}" for a, b in over_time["one_n"]]}),
                                width="stretch", hide_index=True)
                            st.caption("The bars are the average relative gain over every station that heard both antennas in that "
                                       "window, with the 95% range across stations; the line is the picked "
                                       f"{noun}. If the bars and line move up or down during the test, a single average over the "
                                       "whole test hides it. A band opening, for example Europe late in the day, shows up here.")
            else:
                st.info(f"No {noun} heard both sides, so there is nothing to compare receiver by receiver.")

        with glance_slot:
            pm = (power_method(spots_a, spots_b, locs, home, offset=an["power"]["offset"], **glance.get("pm_args", {}))  # the same receivers
                  if an["paired"] else {"n": 0, "mean": float("nan")})                                              # as the other rows
            rows = _glance_rows(an, names, noun, glance, pm)
            if rows:
                with st.expander("Numbers at a glance: which figure is which"):
                    st.markdown("| Number | Reading | How it is worked out |\n|---|---|---|\n"
                                + "\n".join("| " + " | ".join(c.replace("|", "/") for c in row) + " |" for row in rows))
                    st.caption("These are different ways of averaging the same receivers. The first three usually land within a few "
                               "tenths of a dB of each other, more when a few receivers gain far more than the rest. The power "
                               "average can sit a dB or more away, because strong reports count for more in power. The summary's "
                               "Signal advantage is the number to quote.")

        flow = _data_flow(all_spots, spots, map_a, map_b, spots_a, spots_b, an, locs, home, noun, units, unpaired, listening_note,
                          st.session_state.get("ghost_cycles", 0),
                          dict(floor=avg_floor, near_km=avg_min_km, weak_pct=weak_pct, min_reports=flow_min, applied=bool(leave_out)))
        used["flow"], used["lines"] = flow["tables"], used["lines"] + flow["notes"]  # the PDF reads the same dict
        with used_slot:
            with st.expander(used["label"]):
                st.markdown("**Spots** (single reports)")
                st.dataframe(pd.DataFrame(used["flow"]["spots"], columns=["Step", "Spots", "Dropped", "Why"]),
                             width="stretch", hide_index=True)
                st.markdown(f"**{noun.capitalize()}s** (each counted once)")
                st.dataframe(pd.DataFrame(used["flow"]["receivers"], columns=["Step", f"{noun.capitalize()}s", "Dropped", "Why",
                                                                              "Used for"]), width="stretch", hide_index=True)
                st.markdown("**By side**")
                st.dataframe(pd.DataFrame(used["rows"], index=[names["A"], names["B"]]).T, width="stretch")
                for line in used["lines"]:
                    st.markdown(f"- {line}")

        with tab_method:
            st.caption("The same comparison worked out a second way, as a cross-check.")
            _linear_average_view(map_a, map_b, an, names, noun, locs, home, kind, callsign, paired=(spots_a, spots_b),
                                 floor=avg_floor, min_km=avg_min_km, weak_pct=weak_pct,
                                 default_min=auto_min)

        with tab_maps:
            st.caption(f"Where the {noun}s are, one map for each antenna. Both use the same view, the same SNR scale and the same "
                       "dot sizes. Zoom with the + and − buttons or a double-click; the mouse wheel scrolls the page.")
            both = pd.concat([map_a, map_b])
            col_a, col_b = st.columns(2)
            for col, side, group in ((col_a, "A", map_a), (col_b, "B", map_b)):
                html = _map_html(group, locs, home, label, callsign, show_all, tiles, units, f"{callsign} · {names[side]}", both,
                                 scale, noun)
                icon = "\U0001F535" if side == "A" else "\U0001F7E0"
                slug = re.sub(r"[^A-Za-z0-9]+", "_", names[side]).strip("_")
                with col:
                    st.markdown(f"#### {icon} {names[side]}")
                    st.iframe(html, height=620)
                    st.caption(ZOOM_HINT)
                    st.download_button(f":material/download: Download map {side}", html,
                                       f"FarFieldLab_map_{callsign}_{file_date}_{slug}.html", "text/html", key=f"dl_{side}")

    if scroll_now:  # drawn last, once everything is on the page
        st.html(_SCROLL_TOP, unsafe_allow_javascript=True)


    # wspr.live fills a slot in over several minutes: about 1 receiver at 2 minutes old, half by 3-4, complete by 6-8 (measured).
    # A transmission younger than this is left out of a comparison, since a half-filled slot makes its antenna look worse.
GHOST_MAX, GHOST_MIN_TYPICAL, GHOST_SHARE = 2, 16, 0.10  # see _without_ghost_cycles

# After "show the result" is clicked, the result sits above the setup box the visitor was working in, so the page scrolls back to the top.
_SCROLL_TOP = ("<script>(function () { var main = document.querySelector('[data-testid=\"stMain\"]'); "
               "if (main && main.scrollTo) { main.scrollTo({top: 0, behavior: 'smooth'}); } else { window.scrollTo(0, 0); } })();</script>")


SIMULTANEOUS_MINUTES = 10  # A and B sent within this many minutes of each other count as the same conditions


DATA_LAG_MINUTES = 5  # measured: reports for a slot are complete ~3 min after it ends, ~5 min after it starts
