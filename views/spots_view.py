"""The My spots page: the sidebar, loading spots, the map and the session report."""
import pandas as pd
import streamlit as st

import cw_speed
import session_report as sr
import share_video as sv
import share_video_3d as sv3
from charts import _scorecard_display, bearing_chart
from compare_stats import locate as skimmer_location, placed_by_base
from data_sources import place_old_skimmers, skimmer_data
from maps import ZOOM_HINT, _single_points, build_map, compute_stats
from pdfs import single_report_pdf
from replay import FADE_MIN, build_replay
from ui_common import BANNER, BAND_COLORS, KM_PER_MILE, RBN_SNR_SCALE, WSPR_SNR_SCALE, _views, page_guide, preview, task_chooser
import live_rbn
from views import inputs
from world_map import MAX_KM, MIN_CELL, azimuth_map_figure, fit_radius_km


def _azimuth_single_section(spots, locs, home, callsign, noun, units, scale):
    """The world map for one antenna: average signal strength, or how many stations heard you, by direction and distance."""
    pts = _single_points(spots, locs, home)
    if pts.empty:
        st.caption(f"No located {noun}s to map.")
        return
    bands = spots["band"].nunique()
    views = _views(units)
    c1, c2 = st.columns([3, 2])
    if bands > 1:
        c1.caption(f"{bands} bands are loaded, so the dots are coloured by band. Choose a single band with the band buttons above the map "
                   "to see average signal strength and reach by direction and distance.")
        layer = "dots"
    else:
        layer = {"Average signal strength": "snr", f"{noun.capitalize()}s heard": "reach"}[
            c1.radio("Colour the map by", ["Average signal strength", f"{noun.capitalize()}s heard"], horizontal=True,
                     key="azmap_single_layer")]
    show_dots = c2.checkbox("Show the receivers", value=bands > 1, key="azmap_single_dots") or layer == "dots"
    views = {"Fit to the data": min(fit_radius_km(pts, layer, include_points=show_dots), MAX_KM), **views}  # the default
    choice = st.radio("How much of the world", list(views), index=0, horizontal=True, key="azmap_single_view")
    radius = views[choice]
    map_col, info_col = st.columns([3, 2])
    map_col.pyplot(azimuth_map_figure(home[0], home[1], pts, {"A": "", "B": ""}, callsign, units, radius, layer, show_dots, scale,
                                    label_min=3 if noun == "skimmer" else 5),
                   width="stretch")
    k = KM_PER_MILE if units == "mi" else 1
    far = pts.loc[pts["km"].idxmax()]
    beyond = int((pts["km"] > radius).sum())
    heard = (f"**{len(pts)}** dots, one for each {noun} on each band it heard you on ({spots['spotter'].map(lambda c: str(c).upper()).nunique()} different {noun}s)."
             if bands > 1 else f"**{len(pts)}** {noun}s heard you.")
    info_col.markdown(f"{heard} Farthest: **{far['km'] / k:,.0f} {units}**."
                      + (f" {beyond} beyond this view." if beyond else ""))
    info_col.caption(
        "You are at the centre. Distance from the centre is true distance and the angle is true compass bearing, so a straight "
        f"line from the centre is the path your signal takes. Each cell is one direction (30\u00b0) and distance band with at least "
        f"{MIN_CELL} {noun}s; the colour is the average SNR there, or how many {noun}s heard you. Strength falls with distance "
        "whatever the antenna, so read the shape and the spread, not just the colour. Blank means nobody there heard you, "
        "which also happens wherever there are no receivers.")


def _session_report_view(spots, locs, home, units, noun, band_choice):
    """The Session report tab: what the loaded spots say about each band you used, and when."""
    if band_choice != "All":
        st.caption(f"This tab shows every band you loaded; the band you chose on the map tab ({band_choice}) only applies there.")
    for line in sr.headline(spots, locs, home, units, noun):
        st.markdown(f"- {line}")

    st.subheader("When you were heard, band by band")
    days = sorted(spots["time"].dt.date.unique())
    day = None
    if len(days) > 1:
        day = st.selectbox("Day", days, format_func=lambda d: f"{d:%a %d %b %Y}")
    st.pyplot(sr.timeline_figure(spots, BAND_COLORS, day), width="stretch")
    st.caption("Each bar is a stretch of time you were being heard (a pause of up to 30 minutes stays inside one bar) and each "
               "white tick is one spot. A spot only exists when someone heard you, so a gap can mean you were off the air, "
               f"calling to nobody, or the band was closed to you. The number after each band is its spots. The bar colours are "
               "the band colours used on the map.")

    st.subheader("When each band worked")
    label = st.radio("Show", list(sr.GRID_METRICS), horizontal=True, key="sr_grid_metric")
    st.pyplot(sr.hour_grid_figure(spots, locs, home, sr.GRID_METRICS[label], units), width="content")
    st.caption("Each square is one band in one hour (UTC)"
               + (", with all the days you loaded combined" if len(days) > 1 else "")
               + ". " + {"spots": "The number is how many spots you got.",
                         "farthest": f"The number is the farthest {noun} that heard you, in {units} ('k' means thousands).",
                         "snr": "The number is the median SNR of your spots in that hour."}[sr.GRID_METRICS[label]]
               + " Empty means nobody heard you on that band that hour.")

    st.subheader("Band scorecard")
    card = sr.band_scorecard(spots, locs, home, units)
    st.dataframe(_scorecard_display(card, noun, units, multi_day=len(days) > 1), width="stretch")
    thin = [b for b in card.index if card.at[b, "Spots"] < sr.THIN]
    st.caption("Minutes with spots counts the 10-minute blocks that had at least one spot, so it is time you were heard, not "
               "time on the air."
               + (f" ⚠️ {', '.join(thin)} had fewer than {sr.THIN} spots, so treat its numbers as a hint." if thin else ""))

    speeds = cw_speed.table(spots, sr.BAND_ORDER)
    if not speeds.empty:
        st.subheader("Heard by speed")
        if len(speeds) == 1:
            st.caption(f"Every CW spot that has a speed was in one group ({speeds['Speed'].iloc[0]}), so there is nothing to compare.")
        else:
            st.dataframe(speeds, hide_index=True, width="stretch", column_config={"Median signal (dB)": st.column_config.NumberColumn(format="%.0f dB")})
        st.caption("The speed is what each skimmer measured for your sending, not what you set, and only CW spots have one. A speed group that was "
                   "used on one band or at one time of day can't be compared fairly with another, because the band and the hour change too. "
                   f"Groups with fewer than {sr.THIN} spots are only a hint.")

    st.subheader("Where each band reached")
    regions = sr.region_table(spots, locs, home)
    cols = [c for c in regions.columns if c != "Total"]
    view = regions.astype(int)
    body = view.loc[view.index[1:], cols]
    top = max(int(body.to_numpy().max()), 1) if body.size else 1

    def shade(cell):
        """A blue wash that deepens with the count and is see-through, so it reads on both a light and a dark page. A zero
        has no shading and shows nothing."""
        return f"background-color: rgba(37, 99, 235, {0.15 + 0.6 * cell / top:.2f})" if cell > 0 else ""

    try:
        styled = (view.style.format(lambda v: "" if v == 0 else f"{v:.0f}")
                  .map(shade, subset=pd.IndexSlice[view.index[1:], cols]))
        st.dataframe(styled, width="stretch")
    except Exception:  # styling is a nicety; the numbers matter
        st.dataframe(view, width="stretch")
    st.caption(f"The number of different {noun}s that heard you on each band, grouped by where they are. The first row counts "
               f"each {noun} once across all bands. US regions come from the {noun}'s position, the rest from its callsign.")
    with st.expander("Countries heard"):
        st.dataframe(sr.country_table(spots), width="stretch", hide_index=True)


def _band_options(spots):
    """The band buttons' choices: All, then one for each band that has spots, and how many spots each has. It opens on All, which is every
    spot of the day. A band chosen earlier that has no spots now (another day) falls back to All, and with only one band there is nothing
    to choose (the options come back empty). Done before the page is drawn, because the numbers on it follow the band; the buttons themselves
    are drawn later by _band_buttons, just above the map, so switching band does not mean scrolling up and down."""
    ss = st.session_state
    counts = spots["band"].value_counts()
    order = [b for b in BAND_COLORS if b in counts.index] + sorted(b for b in counts.index if b not in BAND_COLORS)
    if len(order) < 2:
        ss["band_choice"] = "All"
        return [], counts
    options = ["All"] + order
    if ss.get("band_choice") not in options:
        ss["band_choice"] = "All"
    return options, counts


def _band_buttons(spots, options, counts):
    """The row of band buttons (see _band_options). Nothing is drawn when there is only one band."""
    if not options:
        return
    st.radio("Band", options, horizontal=True, key="band_choice",
             format_func=lambda b: f"All ({len(spots):,})" if b == "All" else f"{b} ({counts[b]:,})",
             help="Only the bands that have spots are listed, with how many. The map, the numbers and the charts under it follow the band you pick; "
                  "the Session report tab always shows every band.")


MAPS_KEPT = 4          # the maps remembered for one visitor: enough to go back and forth between a few bands, few enough not to fill the server's memory


def _map_html(spots, locs, home, label, callsign, show_all, tiles, units, farthest, scale, noun):
    """The map as a web page, built once for the same spots and settings. Building it is the slowest part of the page (every skimmer's popup carries a small chart of
    its reports), and a click anywhere else on the page (a chart option, the Session report tab, a download) would otherwise build it again. The last few are kept
    for this visitor, so going back to a band is instant too. Anything that changes the map (other spots, band, filters, units, map style, the skimmer list) makes a new one."""
    key = (int(pd.util.hash_pandas_object(spots, index=False).sum()), len(spots), hash(tuple(sorted((str(k), tuple(v)) for k, v in locs.items()))),
           tuple(home), label, callsign, bool(show_all), tiles, units, str(farthest), repr(scale), noun)
    kept = st.session_state.setdefault("spots_map_cache", {})
    if key in kept:
        kept[key] = kept.pop(key)                     # the most recently used goes last, so the oldest is the one let go
        return kept[key]
    html = build_map(spots, locs, home, label, callsign, show_all, tiles, units, farthest, scale=scale, noun=noun).get_root().render()
    kept[key] = html
    while len(kept) > MAPS_KEPT:
        kept.pop(next(iter(kept)))
    return html


def _replay_html(spots, locs, home, label, callsign, tiles, scale, noun):
    """The replay map as a web page (replay.py), kept like the main map so a click elsewhere on the page does not build it again. None when
    there is nothing to play."""
    key = ("replay", int(pd.util.hash_pandas_object(spots, index=False).sum()), len(spots),
           hash(tuple(sorted((str(k), tuple(v)) for k, v in locs.items()))), tuple(home), label, callsign, tiles, repr(scale), noun)
    kept = st.session_state.setdefault("spots_map_cache", {})
    if key in kept:
        kept[key] = kept.pop(key)
        return kept[key]
    m = build_replay(spots, locs, home, label, callsign, tiles, scale=scale, noun=noun)
    html = m.get_root().render() if m is not None else None
    kept[key] = html
    while len(kept) > MAPS_KEPT:
        kept.pop(next(iter(kept)))
    return html


def _video_view(spots, locs, home, callsign, kind, units):
    """The Video choice above the map: the spots played back as a short video to post (share_video.py, or share_video_3d.py for the 3D look), in place of
    the map."""
    times = spots.loc[spots["snr"].notna(), "time"]
    labels = sv.outing_labels(times)
    outing = None
    if len(labels) > 1:            # several outings (a week of spots): one at a time, or all of them with the hours between cut out
        busiest = sv.busiest_outing(times)
        first, last = pd.Timestamp(sv._naive(times).min()), pd.Timestamp(sv._naive(times).max())
        choices = list(range(len(labels))) + ["all"]
        outing = st.selectbox("Play", choices, index=busiest, key=f"spots_outing_{hash(tuple(labels))}",
                              format_func=lambda k: (f"All {len(labels)} outings · {sv._span_text({first.date(), last.date()})} · gaps cut" if k == "all"
                                                     else labels[k] + (" · busiest" if k == busiest else "")),
                              help="An outing ends where nobody heard you for more than 4 h.")
    look = st.segmented_control("Look", ["flat", "3d"], default="flat", key="spots_video_look", format_func={"flat": "Flat", "3d": "3D (new)"}.get) or "flat"
    data = sv.spots_video_data(spots, locs, home, callsign, kind, units, outing=outing)
    if data is None:
        st.info("No spots that can be placed on the map → no video.")
        return
    st.iframe((sv3 if look == "3d" else sv).video_page(data), height="content")
    day = pd.Timestamp(data["start"]).strftime("%d %b")
    if data.get("outings", 1) > 1:
        what = f"{data['dates']} · {data['outings']} outings, the hours between cut" + ("" if look == "3d" else " · a longer Length (45–60 s) gives each more time")
    else:
        what = f"{day} · {data['first']}–{data['last']} UTC" + (" · pick another outing above" if len(labels) > 1 else "")
    if look == "3d":
        what += " · wide or tall · waits over 5 min skipped · line bright while they hear you, dim after · rings and line height = for looks"
    st.caption(f":material/movie: {what} · Save video → MP4 made on your computer, nothing uploaded")


def spots_page():
    if BANNER.exists():
        st.image(str(BANNER), width="stretch")
    else:
        st.title("FarField Lab")
    st.markdown('<p class="subtitle">See who heard your signal, how strong it was and in which directions.</p>', unsafe_allow_html=True)
    guide = st.container()           # the closed "how to use this page" box, drawn here once something is loaded

    skimmers, refresh_msg = skimmer_data()
    ss, cfg, pick = inputs.begin()
    inputs.leave_foreign_example(ss, ("map",))
    with st.sidebar:
        where = inputs.where_inputs(ss, cfg)
        load = st.button("Load spots", type="primary", width="stretch")
        st.button("Try an example", width="stretch", on_click=inputs.start_example, args=("map",),
                  help="Loads K5OHY's real Reverse Beacon Network spots from 23 October 2025, so you can see what the map and reports look like.")
        st.button("Start over", type="tertiary", on_click=inputs.start_over,
                  help="Clears everything: the callsign, grid, date and loaded spots.")
        where.load = inputs.take_autoload(ss, load)
        st.divider()
        view = inputs.view_controls(ss, cfg, pick, where.kind, band_box=False)
        st.caption(f":material/satellite_alt: {refresh_msg}")
        live_rbn.sidebar()
    inputs.remember(ss, cfg, where, view)
    inputs.load_spots(ss, skimmers, where)
    if ss.raw is None:
        task_chooser("spots")
        st.info(icon=":material/arrow_back:", body="Enter your callsign and click **Load spots**. "
                "The map is centered on the grid square your WSPR spots report, else on your callsign's registered location, unless you enter a grid square. "
                "Just looking around? Click **Try an example** to see real spots.")
        st.button("Try an example", key="hero_map", type="primary", on_click=inputs.start_example, args=("map",),
                  help="Loads real RBN spots, so you can see what the map and reports look like.")
        page_guide("spots")
        preview("spots", "What you get: K5OHY's Reverse Beacon Network spots for 23 October 2025, with a line to every skimmer that heard the signal.")
        return
    with guide:
        page_guide("spots")
    if inputs.nothing_found_message(ss):
        return
    units, tiles, show_all = view.units, view.tiles, view.show_all

    wspr = ss.kind == "WSPR"
    locs = ss.locs if wspr else skimmers
    from_callbook = {} if wspr else place_old_skimmers(skimmers, ss.raw["spotter"].unique())      # skimmers that have left RBN: their callbook home
    scale = WSPR_SNR_SCALE if wspr else RBN_SNR_SCALE
    noun = "receiver" if wspr else "skimmer"
    spots = ss.raw
    spots = spots[(spots["time"].dt.time >= view.start_t) & (spots["time"].dt.time <= view.end_t) & (spots["snr"] >= view.min_snr)]
    all_bands = spots
    if spots.empty:
        st.warning("No spots match the current filters. Widen the UTC time window, or lower the minimum SNR, in the sidebar.")
        return

    lat, lon, label = ss.home
    home = (lat, lon)
    who = ss.callsign
    if ss.notice:
        st.warning(ss.notice)
    inputs.example_banner(ss)
    if wspr and ss.loaded_at is not None:
        st.caption(f":material/schedule: Loaded at {ss.loaded_at:%H:%M} UTC. The newest transmission in it is at "
                   f"{ss.raw['time'].max():%H:%M} UTC. Sent something since? Click **Load spots** again.")
    tab_map, tab_report = st.tabs([":material/map: Map & direction", ":material/event_note: Session report"])
    with tab_map:
        band_options, band_counts = _band_options(all_bands)
        band_choice = st.session_state["band_choice"]
        spots = all_bands if band_choice == "All" else all_bands[all_bands["band"] == band_choice]
        stats = compute_stats(spots, locs, home)
        missing = {s for s in spots["spotter"].unique() if skimmer_location(s, locs) is None}
        placed = sorted((s, b) for s in spots["spotter"].unique() if (b := placed_by_base(s, locs)))  # shown at the base callsign's place
        homes = sorted(s for s in spots["spotter"].unique() if s in from_callbook)

        k = KM_PER_MILE if units == "mi" else 1
        speed = cw_speed.summary(spots)           # RBN's CW spots carry the speed the skimmer measured; WSPR spots do not
        c = st.columns(3) + st.columns(3)     # two rows of three: six in one row cut the numbers off ("6,...") on all but wide screens
        c[0].metric("Spots", f"{stats['spots']:,}")
        c[1].metric(f"{noun.capitalize()}s", f"{stats['skimmers']:,}")
        c[2].metric(f"Farthest ({units})", f"{stats['max_km'] / k:,.0f}", help=stats["farthest"])
        c[3].metric("Best SNR", f"{stats['max_snr']:.0f} dB")
        c[4].metric("Average SNR", f"{stats['avg_snr']:.1f} dB")
        if speed:
            c[5].metric("Typical speed", f"{speed['median']:.0f} wpm",
                        help=f"The CW speed the skimmers measured for your sending, from {speed['n']:,} spots. Most were between "
                             f"{speed['low']:.0f} and {speed['high']:.0f} wpm. It is the skimmers' measurement, not what you set.")
        st.caption(f":material/location_on: {who} · {label}"
                   + (f" · ⚠️ No location for {', '.join(sorted(missing)[:5])}"
                      f"{f' and {len(missing) - 5} more' if len(missing) > 5 else ''}"
                      f" (not in the skimmer lists or a callbook), so not shown on the map" if missing else "")
                   + (f" · ℹ️ {', '.join(homes[:5])}{f' and {len(homes) - 5} more' if len(homes) > 5 else ''} no longer on RBN's skimmer list, so shown at "
                      f"{'its' if len(homes) == 1 else 'their'} callbook home grid square" if homes else "")
                   + (f" · ℹ️ {', '.join(f'{s} shown at {b}' + chr(39) + 's location' for s, b in placed[:3])}"
                      f"{f' and {len(placed) - 3} more' if len(placed) > 3 else ''}" if placed else ""))

        _band_buttons(all_bands, band_options, band_counts)                   # just above the map, where it is in view while you look at it
        mode = st.segmented_control("Map", ["All spots", "Replay", "🎬 Video"], default="All spots", key="spots_map_mode", label_visibility="collapsed",
                                    help="Replay plays your spots back through the day (UTC), so you can watch the bands open and close. "
                                         "Video makes a short video of them to post (YouTube Shorts, Instagram Reels).")
        replay, video = mode == "Replay", mode == "🎬 Video"
        replay_html = _replay_html(spots, locs, home, label, ss.callsign, tiles, scale, noun) if replay else None
        map_html = replay_html or _map_html(spots, locs, home, label, ss.callsign, show_all and not wspr, tiles, units, stats["farthest"], scale, noun)
        if video:
            _video_view(spots, locs, home, ss.callsign, ss.kind, units)
        else:
            st.iframe(map_html, height=720)
        if replay_html:
            st.caption(f":material/play_circle: Press ▶ to play your spots through the day, in UTC. Each path flies out at the minute it was heard and "
                       f"fades over {FADE_MIN} minutes; faint white dots are {noun}s that heard you earlier. The shaded side is night, and its edge is the "
                       "grey line. Drag the slider, or click a bar under it (a taller bar has more spots), to jump to a time. The map style is in the "
                       "layer button at the bottom left.")
        if not video:
            st.caption(ZOOM_HINT)
        st.caption(":material/info: A quiet part of the map can mean no one was listening there, not that the path was closed.")

        # The PDF is built when the button is clicked, outside this script run, where st.session_state is not available,
        # so everything it needs is read here and captured.
        pdf_call, pdf_date, pdf_kind, pdf_all_bands = ss.callsign, ss.file_date, ss.kind, all_bands
        left, middle, csv_col, right = st.columns([1, 1, 1, 2])
        left.download_button(":material/download: Download map", map_html,
                             f"FarFieldLab_{'replay' if replay_html else 'map'}_{ss.callsign}_{ss.file_date}.html", "text/html", width="stretch",
                             help="The map as a web page that opens in any browser" + (", and plays there too." if replay_html else "."))
        csv_col.download_button(":material/download: Spots (CSV)", spots.sort_values("time").to_csv(index=False), 
                                f"FarFieldLab_spots_{ss.callsign}_{ss.file_date}.csv", "text/csv", width="stretch",
                                help="The spots on the map, with the band and time filters applied, for a spreadsheet.")
        middle.download_button(":material/download: Download report (PDF)", width="stretch", mime="application/pdf",
                               data=lambda: single_report_pdf(spots, locs, home, label, pdf_call, pdf_date, pdf_kind, noun,
                                                              units, scale, pdf_all_bands),
                               file_name=f"FarFieldLab_report_{pdf_call}_{pdf_date}.pdf")
        st.subheader("Direction of your spots")
        chart_col, text_col = st.columns([2, 3])
        result = bearing_chart(spots, locs, home, scale)
        if result:
            fig, summary = result
            chart_col.pyplot(fig, width="stretch")
            text_col.markdown(summary)
        else:
            chart_col.caption(f"No located {noun}s to chart.")

        st.subheader("World view from your station")
        _azimuth_single_section(spots, locs, home, who, noun, units, scale)

        with st.expander("Spot table"):
            st.dataframe(spots.sort_values("time").assign(time=lambda d: d["time"].dt.strftime("%d %b %H:%M")),
                         width="stretch", hide_index=True)
    with tab_report:
        _session_report_view(all_bands, locs, home, units, noun, band_choice)
