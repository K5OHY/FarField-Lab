"""The Compare antennas page: load one station's spots, say how the antennas were switched, and read which got out better."""
import streamlit as st

from data_sources import place_old_skimmers, skimmer_data
from ui_common import RBN_SNR_SCALE, brand_strip, page_guide, SPLIT_FREQ, SPLIT_LOG, WSPR_SNR_SCALE, WSPR_SOURCE
import live_rbn
from views import inputs, test_link
from views.compare_view import compare_view

WSPRADAR_URL = "https://www.wspradar.org/"  # a different method (same-cycle, two transmitters)

STEPS_CSS = """<style>
.cs { display:flex; flex-wrap:wrap; gap:10px; margin:4px 0 14px 0; }
.cs div { flex:1 1 200px; border:1px solid rgba(128,128,128,.3); background:rgba(128,128,128,.07); border-radius:12px;
  padding:10px 14px; display:flex; gap:12px; align-items:center; }
.cs b { width:30px; height:30px; border-radius:50%; border:1.5px solid currentColor; display:flex; align-items:center;
  justify-content:center; flex:none; font-size:15px; }
.cs span { font-size:15px; font-weight:600; display:block; } .cs small { opacity:.7; font-size:13px; display:block; }
.cs .done { border-color:#3fb950; } .cs .done b { background:#3fb950; border-color:#3fb950; color:#0d1117; }
.cs .now { border-color:#4da3ff; background:rgba(77,163,255,.10); } .cs .now b { background:#4da3ff; border-color:#4da3ff; color:#0d1117; }
.cs .next { opacity:.6; }
</style>"""


def _steps(loaded, comparing_rbn):
    """The three steps of a comparison as a row, with where you are marked. Shown until the setup is confirmed."""
    states = ["done", "now", "next"] if loaded else ["now", "next", "next"]
    labels = [("Load your spots", "in the sidebar (the » at the top left on a phone)"),
              ("Say how you switched", "I guessed it: check it below, then confirm" if loaded
               else "which frequency was which" if comparing_rbn else "which antenna, and when"),
              ("Read the result", "the summary and the evidence")]
    cells = "".join(f'<div class="{state}"><b>{"&#10003;" if state == "done" else n}</b><div style="border:0;background:none;padding:0;'
                    f'display:block"><span>{head}</span><small>{sub}</small></div></div>'
                    for n, (state, (head, sub)) in enumerate(zip(states, labels), 1))
    st.html(STEPS_CSS + f'<div class="cs">{cells}</div>')


def _how_to_test():
    """What to do before there is anything to compare, in plain steps."""
    left, right = st.columns(2)
    left.markdown(
        "#### With WSPR, the best way\n"
        "1. Connect your WSPR transmitter to an A/B coax switch, antenna A on one side and B on the other. Keep the band, power and settings the same.\n"
        "2. Decide how long each antenna stays on before you switch: **one transmission** (2 minutes), or a **set time**, for example 10 to 30 minutes. Write down the times.\n"
        "3. Switch in this order, **always starting with A**:\n"
        "   - **A, B, B, A, A, B, B, A …** is usually best. Each antenna gets the same mix of earlier and later turns, so a steady change in the band cancels out. Each antenna stays on for two turns in a row, so use shorter turns (for example 15 minutes instead of 30).\n"
        "   - **A, B, A, B …** is simpler, but B always goes second.\n"
        "4. **How long?** At least 8 to 12 transmissions (16 to 24 minutes), though 16 to 28 is better. Shorter tests can be analysed but may be inconclusive. More data narrows the uncertainty, and a long test also shows how changing band conditions affect the result. Repeat on another day before you trust the result.\n"
        "5. Wait about five minutes after the last transmission. Enter your callsign and the date in the sidebar, choose the band, and click **Load spots**.\n"
        "6. Tell the page how you switched. It works out which antenna got out better, by how much, and in which directions.")
    right.markdown(
        "#### With RBN, for a quick CW check\n"
        "1. Call CQ on one frequency with antenna A, then on a nearby frequency with antenna B, a minute or two apart, "
        "at the same speed and power.\n"
        "2. Pick **Download a day** (for yesterday or earlier) or copy the spots from reversebeacon.net and pick "
        "**Paste spots**.\n"
        "3. Load the spots and confirm which frequency was A and which was B.\n\n"
        "RBN is a rough check: skimmers report a CQ a minute or more after it was sent, so the two antennas can only be told "
        "apart by frequency. WSPR is better for a careful test.")
    st.caption("These steps use one transmitter and a switch. If you can send both antennas at the same time, on two transmitters in "
               f"the same WSPR cycle, [WSPRadar]({WSPRADAR_URL}) by Markus (DL1MKS) is built for that kind of test.")


STARTS = (("now", "Testing now", ":material/settings_input_antenna:", "How to run it, step by step"),
          ("done", "Finished a test", ":material/check:", "Load it and see the results"),
          ("example", "Show me an example", ":material/list:", "Real tests, one click"))

LIST_CSS = """<style>
  [class*="st-key-exrow_"] { border-top:1px solid rgba(128,128,128,.25); padding-top:8px; }
  [class*="st-key-exrow_"] [data-testid="stHorizontalBlock"] { flex-wrap:nowrap; gap:12px; }
  [class*="st-key-exrow_"] [data-testid="stColumn"] { min-width:0 !important; }
  [class*="st-key-exrow_"] [data-testid="stColumn"] [data-testid="stVerticalBlock"] { gap:0; }
  [class*="st-key-exrow_"] [data-testid="stColumn"]:last-child { min-width:4.2rem !important; }
  [class*="st-key-exrow_"] button { padding-left:.5rem; padding-right:.5rem; }
</style>"""


def _start(ss):
    """What a visitor sees before any spots are loaded: one question, and only the part they pick."""
    st.markdown("#### What are you doing?")
    picked = ss.get("cmp_start")
    for col, (key, label, icon, sub) in zip(st.columns(3), STARTS):
        with col:
            st.button(label, key=f"start_{key}", icon=icon, type="primary" if key == picked else "secondary", width="stretch",
                      on_click=lambda k=key: st.session_state.update(cmp_start=k))
            st.caption(sub)
    if picked == "now":
        st.info("Want a look part-way? Click **Load spots** in the sidebar after any round, and again after the next one. WSPR reports "
                "take a few minutes to arrive.", icon=":material/refresh:")
        _how_to_test()
    elif picked == "done":
        _steps(False, comparing_rbn=ss.get("src_in") != WSPR_SOURCE)
    elif picked == "example":
        _example_list()


def _example_list():
    """Real antenna tests, one short row each with its result, opened with a click and set up the way they were run."""
    st.markdown(LIST_CSS, unsafe_allow_html=True)
    st.markdown("#### Antenna tests")
    st.caption("Real tests. The dB is how much stronger that antenna was, on average, at the stations that heard both.")
    for e in inputs.COMPARE_EXAMPLES:
        with st.container(key=f"exrow_{e.key}"):
            what, result, go = st.columns([3.4, 1.7, 1], vertical_alignment="center")
            what.markdown(f"**{e.title}**")
            what.caption(f"{e.band} · {e.by} · {e.day} · {e.how}")
            result.markdown(e.result)
            go.button("Open", key=f"hero_{e.key}", width="stretch", on_click=inputs.start_example, args=(e.key,))


def compare_page():
    brand_strip()
    st.title(":material/balance: Compare antennas")
    st.markdown('<p class="subtitle">Which of two antennas, power levels or tests gets out better? Load the spots from one '
                'station, say how you switched, and read the summary, with the evidence behind it.</p>', unsafe_allow_html=True)
    guide = st.container()           # filled in once it is known whether anything is loaded

    skimmers, refresh_msg = skimmer_data()
    ss, cfg, pick = inputs.begin(default_source=WSPR_SOURCE)
    inputs.leave_foreign_example(ss, inputs.COMPARE_KEYS, WSPR_SOURCE)
    test_link.read(ss, st.query_params)
    with st.sidebar:
        where = inputs.where_inputs(ss, cfg, second_call=True)
        load = st.button("Load spots", type="primary", width="stretch")
        st.button("Start over", type="tertiary", on_click=inputs.start_over, kwargs={"source": WSPR_SOURCE},
                  help="Clears everything: the callsigns, grid, dates, loaded spots and test setup.")
        where.load = inputs.take_autoload(ss, load)
        st.divider()
        view = inputs.view_controls(ss, cfg, pick, where.kind, comparing=True)
        link_slot = st.container()  # the link is drawn last, once the test's setup widgets exist
        st.caption(f":material/satellite_alt: {refresh_msg}")
        live_rbn.sidebar()
    inputs.load_spots(ss, skimmers, where)
    with guide:
        page_guide("compare")
    _result(ss, skimmers, where, view)
    inputs.remember(ss, cfg, where, view, extra=test_link.params(ss, view.units), slot=link_slot)


def _result(ss, skimmers, where, view):
    """Everything under the title once spots are (or are not yet) loaded."""
    loaded = ss.raw is not None and not ss.raw.empty
    if ss.raw is None:
        _start(ss)
        return
    if not (loaded and ss.get("setup_ok")):  # once the setup is confirmed the strip has done its job; the result gets the room
        _steps(loaded, comparing_rbn=where.kind == "RBN")
    if inputs.nothing_found_message(ss, "**Start over** in the sidebar, then **Show me an example**, shows"):
        return

    wspr = ss.kind == "WSPR"
    locs = ss.locs if wspr else skimmers
    if not wspr:
        place_old_skimmers(skimmers, ss.raw["spotter"].unique())           # skimmers that have left RBN: their callbook home
    scale = WSPR_SNR_SCALE if wspr else RBN_SNR_SCALE
    noun = "receiver" if wspr else "skimmer"
    spots = ss.raw
    spots = spots[(spots["time"].dt.time >= view.start_t) & (spots["time"].dt.time <= view.end_t) & (spots["snr"] >= view.min_snr)]
    if view.band != "All":
        spots = spots[spots["band"] == view.band]
    if spots.empty:
        st.warning("No spots match the current filters. Set **Band** to All, or widen the UTC time window in the sidebar.")
        return

    lat, lon, label = ss.home
    if ss.notice:
        st.warning(ss.notice)
    inputs.example_banner(ss)
    if wspr and ss.loaded_at is not None:
        st.caption(f":material/schedule: Loaded at {ss.loaded_at:%H:%M} UTC. The newest transmission in it is at "
                   f"{ss.raw['time'].max():%H:%M} UTC. Sent something since? Click **Load spots** again.")
    st.caption(f":material/location_on: {ss.callsign}" + (f" (A) and {ss.tx_call_b} (B)" if ss.get("tx_call_b") else "") + f" · {label}")
    st.caption(":material/info: This describes this test and the paths it sampled, not every direction or every condition.")
    if not wspr:
        st.caption("RBN tells A and B apart by frequency: call CQ on one frequency with the first antenna, then on a nearby "
                   "frequency with the other, back to back (a minute or two apart).")
    compare_view(spots, locs, (lat, lon), label, ss.callsign, ss.file_date, view.tiles, view.show_all and not wspr, view.units,
                 SPLIT_LOG if wspr else SPLIT_FREQ, 0.5, scale, noun, ss.kind, ss.raw)
