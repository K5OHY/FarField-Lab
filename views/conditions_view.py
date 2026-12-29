"""The Band conditions page: the dashboard built from nearby WSPR stations, space weather and the MUF."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

import conditions as cond
import dashboard as dash
import ionosphere as iono
import live_rbn
import rbn_clues
import space_weather as sw
import sun_week
from data_sources import find_home, skimmer_data
from ui_common import KM_PER_MILE, _views, brand_strip, kept_chart, load_settings, page_guide, preview
from maps import reach_map
from world_map import MAX_KM, azimuth_map_figure, fit_radius_km
from wspr_data import WsprError, latest_tx_grid


# ------------------------------------------------------------------------------------------- band conditions

_LOCATE_JS = """
export default function (component) {
  const { parentElement, setTriggerValue, data } = component
  const button = parentElement.querySelector("#locate")
  const note = parentElement.querySelector("#note")
  if (!button || !note) return
  const ask = () => {
    if (!navigator.geolocation) {
      note.textContent = "This browser can't share a location."
      setTriggerValue("error", "unsupported")
      return
    }
    note.textContent = "Asking your browser\u2026"
    navigator.geolocation.getCurrentPosition(
      (p) => {
        note.textContent = ""
        setTriggerValue("position", { lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy })
      },
      (e) => {
        note.textContent = e.code === 1 ? "Location was blocked. Allow it for this site, or use a callsign or grid."
                                        : "Couldn't get a location (" + e.message + ")."
        setTriggerValue("error", e.code)
      },
      { enableHighAccuracy: false, timeout: 20000, maximumAge: 300000 }
    )
  }
  button.onclick = ask
  // The page's own "Use my location" button sends a new ticket; each ticket asks the browser once.
  const ticket = data && data.ticket ? String(data.ticket) : ""
  if (ticket && window.__locateAsked !== ticket) {
    window.__locateAsked = ticket
    ask()
  }
}
"""


_LOCATE_CSS = """
#locate { width: 100%; padding: 0.45rem 0.75rem; border-radius: 0.5rem; cursor: pointer; font: inherit;
          color: var(--st-text-color); background: var(--st-secondary-background-color);
          border: 1px solid var(--st-border-color); }
#locate:hover { border-color: var(--st-primary-color); color: var(--st-primary-color); }
#note { margin-top: 0.35rem; font-size: 0.85rem; color: var(--st-text-color); opacity: 0.75; }
"""


_LOCATE = st.components.v2.component(
    "use_my_location", html='<button id="locate" type="button">\U0001F4CD Use my location</button><div id="note"></div>',
    css=_LOCATE_CSS, js=_LOCATE_JS)


MAP_INCHES = 4.8  # the band conditions map, square; about 480 pixels
RBN_MISSING_MINUTES = 5  # when the collector has no data for more of the last hour than this, the RBN clues are treated as not known (the clues were tested on full hours)


_STATUS = {"Open": "\U0001F7E2 Open", "Marginal": "\U0001F7E1 Marginal", "Local": "\U0001F535 Local only", "Quiet": "\u26AA Quiet", "Few": "\u26AA Too few receivers"}


_TREND = {"opening": "\u2197 opening", "fading": "\u2198 fading", "steady": "\u2192 steady", "new": "\u2197 just started", "unclear": "– too few to tell"}


@st.cache_data(ttl=300, show_spinner=False)
def _nearby_spots(lat, lon, radius_km, end_iso, minutes):
    """Spots from the WSPR stations near a point, cached for five minutes so a change of mode or power costs nothing."""
    end = pd.Timestamp(end_iso).to_pydatetime()
    return cond.fetch_nearby(lat, lon, radius_km, end - timedelta(minutes=minutes), end)


@st.cache_data(ttl=60, show_spinner=False)
def _rbn_recent():
    """(every US station's CW CQ spots in the last hour, or None, and what went wrong if the collector did not answer). Asked once a minute
    for every visitor: the clues are worked out from it for each visitor's own place."""
    try:
        recent = live_rbn.recent(rbn_clues.WINDOW_MINUTES)
    except RuntimeError as exc:
        return None, str(exc)
    missing = recent.attrs.get("missing_minutes", 0) if recent is not None else 0
    if missing > RBN_MISSING_MINUTES:      # the collector had only just started, or lost the feed: too little to say a region had no clue
        return None, f"the RBN collector has no data for {missing:.0f} of the last {rbn_clues.WINDOW_MINUTES} minutes"
    return recent, ""


@st.cache_data(ttl=900, show_spinner=False)
def _reported_grid(call):
    """The grid square this callsign's recent WSPR spots report, or None (nothing sent lately, an odd callsign, or wspr.live unreachable).
    Remembered for 15 minutes, because the page redraws often and wspr.live allows only a few questions a minute."""
    try:
        return latest_tx_grid(call)
    except (WsprError, ValueError):
        return None


@st.cache_data(ttl=300, show_spinner=False)
def _station_spots(call, end_iso, minutes):
    """Spots from one WSPR transmitter, cached for five minutes."""
    end = pd.Timestamp(end_iso).to_pydatetime()
    return cond.fetch_station(call, end - timedelta(minutes=minutes), end)


def _dx_badge(result, units, k):
    """A short label and tone for the top card: how many receivers outside North America heard the stations near you."""
    n = result["receivers"][result["receivers"]["region"].isin(cond.DX_REGIONS)]["rx"].nunique()
    if n < 5:
        return ("DX coverage: very thin", "ta", f"Only {n} receiver{'s' if n != 1 else ''} outside the US and Canada heard these WSPR "
                "signals, so the DX figures rest on very little data. A longer look-back can add some.")
    if not cond._dx_cells(result)[1]:                 # reports from afar, but no one region has enough receivers for a solid reading: the highlights below say "No solid DX yet"
        return ("DX coverage: thin in each region", "ta", f"{n} receivers outside the US and Canada heard these WSPR signals, but no single region has enough "
                "of them yet for a solid reading. The DX highlights below say which regions have only hints.")
    return ("DX coverage: good", "tg", f"{n} receivers outside the US and Canada heard these WSPR signals, and at least one region has enough of them for a solid reading.")


MAP_STYLES = ["Receivers that would hear you", "Heat map"]
HEAT_VIEWS = {"estimate": "Estimate for my station", "observed": "What WSPR showed"}      # the same two readings as the Log page's heat map
HEAT_MAPS_KEPT = 6
ALL_BANDS = "All bands"


def _back_to_all_bands():
    """Clicking the chosen band again leaves no button chosen, which means every band: show that on the All bands button."""
    if st.session_state.get("cond_band") is None:
        st.session_state["cond_band"] = ALL_BANDS


def _band_panels(result, focus, bands, units, k, backed=None):
    """Beside either map: a short summary of each band picked above (at most three), or a line saying a band can be picked.
    `backed`: the DX cells with an RBN clue (rbn_clues.backed), None when the clues are not known."""
    if not focus:
        st.caption("Pick a band above to see only that band on the map, with a short summary of it here.")
    for band in focus[:3]:
        st.html(dash.band_panel_html(band, bands.loc[band], result["chance"].loc[band], result["regions_n"].loc[band],
                                     result["power_needed"].loc[band], units, k, backed))


def _heat_map(result, focus, home, bands, units, k, backed=None):
    """The heat map of where the receivers near you are, on the bands picked above (all of them when none is): every receiver that heard the WSPR stations near you
    (What WSPR showed) or only those that, restated for your power, would hear you (Estimate for my station). Each receiver and band counts once. The map is kept for the
    same receivers, so a click elsewhere on the page does not draw it again (and it keeps your zoom)."""
    choice = st.segmented_control("Nearby WSPR shows", list(HEAT_VIEWS.values()), default=HEAT_VIEWS["estimate"], key="cond_heat_view",
                                  help="Estimate for my station: only the receivers whose reports, restated for your power and mode, look strong enough to hear you. "
                                       "What WSPR showed: every receiver that decoded a WSPR station near you, with nothing assumed about your station.") or HEAT_VIEWS["estimate"]
    rec = result["receivers"]
    if choice == HEAT_VIEWS["estimate"]:
        rec = rec[rec["margin"] >= 0]
    if focus:
        rec = rec[rec["band"].isin(focus)]
    points = cond.heat_points(rec, home)
    map_col, side_col = st.columns([3, 2])
    with side_col:
        _band_panels(result, focus, bands, units, k, backed)
    if points.empty:
        map_col.caption("No receiver would hear you on the bands you picked right now." if choice == HEAT_VIEWS["estimate"]
                        else "No receiver heard the WSPR stations near you on the bands you picked.")
        return
    key = (round(home[0], 3), round(home[1], 3), tuple(zip(points["rx"], points["band"])))
    kept = st.session_state.setdefault("cond_heat_maps", {})
    html = kept.pop(key, None)
    if html is None:
        html = reach_map(points, pd.DataFrame(columns=["call", "c_lat", "c_lon"]), home, "").get_root().render()
    kept[key] = html
    while len(kept) > HEAT_MAPS_KEPT:
        kept.pop(next(iter(kept)))
    map_col.iframe(html, height=470)
    what = "would hear you, restated for your power and mode" if choice == HEAT_VIEWS["estimate"] else "heard the WSPR stations near you"
    on = (" on " + ", ".join(focus)) if focus else ""
    map_col.caption(f"Heat: the {len(points)} receiver and band pairs that {what}{on}, each counted once. The hotter a place, the "
                    "more receivers there. The star is you. Heat follows where WSPR receivers are, so the busiest areas (Europe, the eastern US) tend to look hot, "
                    "and a place with no heat may simply have no receiver.")


def _conditions_body(result, power, mode, margin_db, units, k, lat, lon, who, window=60, area="", dx_area="", rbn=None, rbn_note=""):
    """The dashboard: the summary, a tile for each band, the sun and MUF, the regions, the map and the highlights,
    with the detailed tables in tabs underneath."""
    backed = rbn_clues.backed(rbn)
    lines = cond.headline(result, power, mode, margin_db, units, window, backed)
    bands, dx = result["bands"], result["dx"]
    data, est = _space_weather(), iono.estimate(lat, lon, _ionosondes())
    badge, badge_tone, badge_help = _dx_badge(result, units, k)
    setup = f"{power:g} W {mode} from {cond.latlon_to_maidenhead(lat, lon)}"
    if len(dx):
        far = dx.iloc[0]
        setup += f" \u00b7 farthest: {far['rx']}, {far['km'] / k:,.0f} {units} on {far['band']}"
    st.html(dash.CSS)
    st.html(dash.top_html(setup, f"{result['n_spots']:,} WSPR spots from {result['n_tx']} stations{area}, last {window} minutes",
                          badge, badge_tone, badge_help))
    st.caption(":material/info: An estimate from the WSPR stations near you, restated for your power and mode. A band with no reports is not necessarily closed.")
    tiles_slot = st.container()  # the tiles and the table are drawn once the band buttons by the map have been read
    strip = dash.strip_html(sw.readings(data), est, units)
    if strip:                    # NOAA and the MUF service both out of reach: nothing to show (an empty box would stop the whole page)
        st.html(strip)
    week_slot = st.container()   # the sun's last seven days go here, but are read last, so a slow source never holds up the page

    left, right = st.columns([1.5, 1])
    grid_slot = left.container(border=True)
    with right.container(border=True):
        items = cond.short_highlights(result, power, mode, margin_db, units, window, backed)
        clue = rbn_clues.highlight(rbn, cond._where)
        if clue:
            items.insert(1 if items else 0, clue)
        st.html(dash.highlights_html(items))

    good = result["receivers"][result["receivers"]["margin"] >= 0]
    heat = st.session_state.get("cond_map_style") == MAP_STYLES[1]      # read before the switch is drawn, so the heading above it can follow it
    with st.container(border=True):
        if heat:
            st.html('<div class="cd"><p class="cd-h">Heat map of the receivers near you</p>'
                    '<p class="cd-sub">Where the WSPR receivers near you are: the hotter a place, the more receivers there. Choose below what to count. Pick a band to '
                    'show only that band; it is outlined in the tiles and the table above.</p></div>')
        else:
            st.html('<div class="cd"><p class="cd-h">Map of receivers that would hear you</p>'
                    f'<p class="cd-sub">{len(good)} receiver and band pairs with a good signal. Pick a band to show only that band; it '
                    'is outlined in the tiles and the table above.</p></div>')
        st.segmented_control("Map", MAP_STYLES, default=MAP_STYLES[0], key="cond_map_style", label_visibility="collapsed",
                             help="Receivers that would hear you: each one a dot, at its true direction and distance from you. Heat map: a street map "
                                  "that is hotter where more receivers are, the same kind as the one on the Log analysis page.")
        all_bands = list(bands.index)
        st.html(dash.band_buttons_css("cond_band", all_bands, first=2))      # the first button is All bands
        picked = st.pills("Look closer at a band", [ALL_BANDS] + all_bands, selection_mode="single", default=ALL_BANDS, key="cond_band", on_change=_back_to_all_bands,      # one band at a time: a new band replaces the last
                          help="Pick a band to show only that band on the map, with a short summary of it, and to outline it in the tiles and "
                               "the table above. Pick another to switch to it; All bands brings every band back.")
        focus = [picked] if picked in all_bands else []
        with tiles_slot:
            st.html(dash.tiles_html(bands, result["series"], focus, units))
        with grid_slot:
            st.html(dash.grid_html(result["chance"], result["regions_n"], focus, clues=rbn))
            if dx_area:
                st.caption(f"The DX regions use the WSPR stations within {dx_area}: few stations near you reach that far, and those a little "
                           "further out see the same openings. The US and Canada use your area.")
            if rbn_note:
                st.caption(f"No RBN clues right now: {rbn_note}. The DX boxes show WSPR alone, which promises more than it delivers "
                           "for DX: see How this works.")
        if heat:
            _heat_map(result, focus, (lat, lon), bands, units, k, backed)
        elif len(good):
            views = _views(units)
            shown = good[good["band"].isin(focus)] if focus else good
            points = None
            if len(shown):
                points = pd.DataFrame({"km": shown["km"].to_numpy(), "bearing": shown["bearing"].to_numpy(), "group": "single",
                                       "gap": float("nan"), "snr_a": shown["margin"].to_numpy(), "snr_b": float("nan"),
                                       "color": [dash.MAP_COLORS.get(b, "#8a8f98") for b in shown["band"]]})
                views = {"Fit to the data": min(fit_radius_km(points, "dots", include_points=True), MAX_KM), **views}  # the default
            # The map is a fixed, modest size with its controls and summaries beside it, so the pills, the map and the controls
            # fit on one laptop screen instead of the map filling the whole width and running far below the buttons.
            map_col, side_col = st.columns([1, 1])
            with side_col:
                view_choice = st.selectbox("How much of the world", list(views), index=0, key=f"cond_map_view_{units}")
                night = st.checkbox("Day and night line", key="cond_map_night",
                                    help="Shades the night side and draws the line between day and night (the gray line), "
                                         "which is where the low bands tend to do best.")
                _band_panels(result, focus, bands, units, k, backed)
            if points is not None:
                kept_chart(map_col, azimuth_map_figure, lat, lon, points, {"A": "", "B": ""}, who, units, views[view_choice], "dots", True,
                           (0, 20), size=MAP_INCHES, _store="cond_charts", _keep=12, _width="content",
                           when=datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0) if night else None)     # to the minute, so the picture can be kept
                beyond = int((points["km"] > views[view_choice]).sum())
                if beyond:
                    map_col.caption(f"{beyond} receiver{'s' if beyond != 1 else ''} beyond this view.")
            else:
                map_col.caption("No receiver would hear you on the band you picked right now.")
        else:
            st.caption("No receiver would hear you at this power and mode right now.")
    st.caption("Estimated from WSPR reports, not measured: good for comparing bands and directions, but the percentages run high "
               "for being spotted by a skimmer. The tabs below have the numbers behind this and how far to trust them.")

    t_band, t_margin, t_sun, t_far, t_how = st.tabs(["Band by band", "Margin and power needed", "Sun and MUF", "Farthest receivers",
                                                      "How this works"])
    with t_band:
        bands = result["bands"]
        summary = pd.DataFrame({
            "Status": [_STATUS[s] for s in bands["Status"]], "Trend": [_TREND[t] for t in bands["Trend"]],
            "Receivers hearing it": bands["Receivers"], "Good": bands["Good"], "Marginal": bands["Marginal"],
            f"Farthest good ({units})": [f"{km / k:,.0f}" if pd.notna(km) else "" for km in bands["Farthest good (km)"]],
            "Farthest receiver": [f"{c} ({r})" if c else "" for c, r in zip(bands["Farthest good receiver"],
                                                                             bands["Farthest good region"])],
        }, index=bands.index)
        st.dataframe(summary, width="stretch")
        st.caption("Good means the middle of that receiver's reports, restated for your power, beats the mode's threshold by your "
                   "safety margin. Marginal is above the threshold but by less than the margin. Trend compares the second half "
                   "of the look-back with the first.")

    with t_margin:
        st.html(dash.detail_grid_html(result["regions"], result["power_needed"], result["regions_n"], margin_db))
        st.caption(f"The top figure is dB above the {mode} threshold at a typical receiver in each region (the 75th percentile, so "
                   f"not the best one). Under it is the power that receiver would need to hear you with your {margin_db} dB margin; "
                   f"green means your {power:g} W is enough. A grey cell has only 1 or 2 receivers, so it has no figure: see "
                   "How this works.")

    with t_sun:
        if sw.interpret(data):
            _space_weather_card(boxed=False)
        if est:
            _muf_card(lat, lon, boxed=False)
        else:
            st.caption(f"No MUF figure right now: no working ionosonde (a station that sounds the ionosphere) is within "
                       f"{iono.MAX_KM / k:,.0f} {units} of you.")
    with t_far:
        dx = result["dx"]
        if dx.empty:
            st.caption("None at this power and mode right now.")
        else:
            st.dataframe(pd.DataFrame({
                "Band": dx["band"], "Receiver": dx["rx"], "Region": dx["region"], f"Distance ({units})": (dx["km"] / k).round(0).astype(int),
                "Margin (dB)": dx["margin"].round(0).astype(int)}), width="stretch", hide_index=True)

    with t_how:
        st.markdown(
            "Every WSPR report says: this station, at this power, was heard at this SNR. SNR moves dB for dB with power, so the "
            "report can be restated for your power: run 10 dB more and you would be 10 dB stronger there. Each mode needs a "
            "minimum SNR, and the gap between the two is the margin.\n\n"
            f"- **It is a guide, good to about {cond.SIGMA_DB:g} dB.** Checked against RBN readings from four stations' CW activations over a week, "
            "predictions were off by about 6 dB within 1,000 miles and about 9 dB at 1,000 to 2,000 miles. I had no DX paths in "
            "that check, so DX is the least tested part. The chance figures allow for that error.\n"
            f"- **The DX regions look further out, at least {cond.DX_AREA_MILES} miles.** Few WSPR stations near you reach "
            "Europe, Asia or South America, so with only those the DX boxes are often blank while the band is open. Checked against two "
            "stations' real QSOs and RBN spots in Nov 2026, a 600 mile area for DX nearly doubled the real DX openings shown, and a green DX "
            "box stayed about as reliable. The US and Canada, the band tiles and their status use your area.\n"
            f"- **\U0001F4E1 RBN clues in the DX boxes.** A mark such as \U0001F4E1 3/9 means 3 of the 9 US stations within "
            f"{rbn_clues.AREA_MILES} miles of you calling CQ on that band in the last hour were spotted by RBN skimmers in that region. "
            f"It shows when {rbn_clues.SHARE:.0%} or more of them were. A share, not one station, because a big station can be heard "
            "almost anywhere. Checked against two stations' real QSOs and RBN spots over 55 days, such a mark meant a real path about "
            "half the time (48%), against about a third for a WSPR green or amber DX box, and it is often there when WSPR is blank, as it "
            "is for Japan. It needs other CW stations near you calling CQ, so it is often missing on a quiet band. Stations are placed by "
            "their FCC licence address (US stations only).\n"
            "- **A DX box with WSPR alone is a WSPR hint.** When WSPR would make a DX box green or amber but no \U0001F4E1 backs it, the box "
            "shows hint instead of a percentage (hover over it for the WSPR figure). Checked against eight CW POTA stations' real "
            "QSOs and RBN spots in Nov 2026 (six of them not used to set any of this), such boxes came good only "
            f"{cond.WSPR_HINT_RATE}, against about 3 in 4 with a \U0001F4E1, even when they said 80% or more. A few very sensitive WSPR "
            "receivers can decode a low-power beacon that few CW skimmers or hunters there would hear; Oceania was the worst. With a "
            "\U0001F4E1, the percentage is close to what really happened. A hint is still worth a quick CQ. The \U0001F4E1 counts other "
            "stations, so it cannot know your own power or antenna. When the RBN data cannot be had, the DX boxes show WSPR alone.\n"
            "- **It only counts receivers that heard the nearby WSPR stations.** With more power than they used, you would be "
            "heard in more places than shown.\n"
            "- **A region with only 1 or 2 receivers is a hint, not a result, and it flatters you.** Only receivers that heard "
            "something are counted, so when just one receiver in a region heard the stations near you, it is the lucky exception, "
            "and the others there heard nothing. Its figures look easy, but a contact there is usually hard. In a week of checks, "
            "such regions were really spotted only about 4 times in 10, so they show only a receiver count.\n"
            "- **The percentages are estimates, not measured success rates.** They are good for comparing bands and directions, "
            "but run high for being spotted by a skimmer. In a week of one station's CW activations, of the skimmers the figures "
            "said could hear him, about 1 in 10 spotted him below the usual RBN spotting level (about 2 dB above the CW figure), 4 in 10 at a margin of 0 to 5 dB over it, 5 in 10 at "
            "5 to 10 dB and about 7 in 10 at 15 dB or more.\n"
            "- **WSPR receivers are often quiet sites.** A station you hope to work may have more noise, so keep a margin.\n"
            "- **The thresholds are approximate**, and CW and voice depend on the operator's ear and the receiver.\n"
            "- **It assumes your antenna matches theirs** unless you enter a difference.\n"
            "- **Reports lag by a few minutes**, so this shows the last half hour or so, not this second.")

    week = sun_week.week_html(_sun_week())
    with week_slot:
        if week:
            st.html(week)
        _worst_storms()


@st.cache_data(ttl=900, show_spinner=False)
def _space_weather():
    """NOAA's current space weather, cached for 15 minutes."""
    return sw.fetch()


@st.cache_data(ttl=900, show_spinner=False)
def _sun_week_read():
    facts = sun_week.read(datetime.now(timezone.utc).replace(tzinfo=None))
    if facts is None:
        raise RuntimeError("the Kp could not be read")       # an error is not cached, so the next visit asks again
    return facts


def _sun_week():
    """The sun's last seven days (NOAA, and NASA when there was a storm), cached for 15 minutes. None when the Kp can't be read."""
    try:
        return _sun_week_read()
    except Exception:
        return None


@st.fragment
def _worst_storms():
    """The worst geomagnetic storms of this solar cycle, folded: pick one for its week's chart. Saved with the app, so nothing is asked for."""
    storms = {s["label"]: s for s in sun_week.worst_storms()}
    if not storms:
        return
    with st.expander(f"⚡ **Worst storms of this cycle** · {len(storms)} at G4 or worse", key="worst_storms"):
        picked = st.pills("Pick a storm", list(storms), default=next(iter(storms)), required=True, key="storm_pick", label_visibility="collapsed")
        st.html(sun_week.storm_html(storms[picked]))


def _space_weather_card(boxed=True):
    """The sun and the magnetic field right now, as a few numbers and a short plain reading. Shows nothing if NOAA can't be reached."""
    data = _space_weather()
    lines = sw.interpret(data)
    if not lines:
        return
    items = [(label, value, help_) for label, value, help_ in (
        ("Solar flux", None if data["flux"] is None else f"{data['flux']:.0f}",
         "The 10.7 cm radio flux, measured daily at noon in Penticton. Higher means better HF: about 70 is poor, 120 good, 150 or more very good."),
        ("Sunspots", None if data["ssn"] is None else f"{data['ssn']:.0f}",
         "The sunspot number of the latest complete day. More spots usually means a more active sun and better HF."),
        ("Kp index", None if data["kp"] is None else f"{data['kp']:.1f}",
         "How disturbed Earth's magnetic field is, 0 to 9, updated every 3 hours. Under 3 is quiet, 5 or more is a storm."),
        ("A index", None if data["a_index"] is None else f"{data['a_index']:.0f}",
         "The day's average disturbance of the magnetic field at middle latitudes (yesterday's). Under 8 is quiet, 30 or more is a storm."),
        ("X-ray", sw.xray_class(data["xray"]),
         "The flare level from the GOES satellite. A and B are quiet, C is minor, M can cause a brief radio fade-out, X a strong one."),
        ("Wind (km/s)", None if data["wind"] is None else f"{data['wind']:.0f}",
         "The speed of the wind reaching Earth. Around 400 is calm, 500 or more is elevated, 600 or more is fast."),
        ("Bz (nT)", None if data["bz"] is None else f"{data['bz']:+.0f}",
         "The north-south direction of the solar wind's magnetic field. Negative (south) lets the wind stir Earth's field."))
        if value is not None]
    with st.container(border=True) if boxed else nullcontext():
        if boxed:
            st.markdown("**:material/wb_sunny: Space weather right now**")
        for start in range(0, len(items), 4):
            row = items[start:start + 4]
            for col, (label, value, help_) in zip(st.columns(4)[:len(row)], row):
                col.metric(label, value, help=help_)
        st.markdown("\n".join(f"- {line}" for line in lines))
        flux_t, kp_t = sw.when_text(data["times"].get("flux"), "%d %b"), sw.when_text(data["times"].get("kp"), "%H:%M")
        st.caption("From NOAA's Space Weather Prediction Center. Solar flux is the daily noon reading"
                   + (f" (latest {flux_t})" if flux_t else "")
                   + ", the sunspot number and the A index are daily values, Kp is for the 3-hour period"
                   + (f" starting {kp_t} UTC" if kp_t else "") + ", and the X-ray, wind and Bz readings are near real time. "
                   "This page reads NOAA again every 15 minutes.")


@st.cache_data(ttl=900, show_spinner=False)
def _ionosondes():
    """The working ionosondes with a fresh reading, cached for 15 minutes."""
    return iono.fetch()


def _muf_card(lat, lon, boxed=True):
    """The MUF and foF2 near the user, estimated from the nearest working ionosondes. Shows nothing if none is close enough."""
    est = iono.estimate(lat, lon, _ionosondes())
    if not est:
        return
    with st.container(border=True) if boxed else nullcontext():
        st.markdown("**:material/cell_tower: MUF near you** (MHz)" if boxed else "MHz:")
        shown = [(f"{d:,} km", f"{est['muf'][d]:.0f}", f"The highest frequency expected to work over a {d:,} km path. "
                  "Shorter paths cannot use as high a frequency, because the signal meets the ionosphere at a steeper angle.")
                 for d in (3000, 2000, 1000, 500)]
        shown.append(("NVIS (foF2)", f"{est['fof2']:.1f}", "The critical frequency: the highest frequency that still bounces straight "
                      "back for local contacts. Above it, signals pass up and out and skip over nearby stations."))
        for col, (label, value, help_) in zip(st.columns(len(shown)), shown):
            col.metric(label, value, help=help_)
        st.markdown("\n".join(f"- {line}" for line in iono.interpret(est)))
        st.caption("Measured by ionosondes (ionospheric radars) collected by GIRO and republished by Andrew KC2G at prop.kc2g.com. "
                   "Only a few dozen report at any time, so this is an estimate for your location, not a measurement.")


def _home(callsign, grid, skimmers, spot_grid):
    """(lat, lon, label) of the place the page is about, found once for this callsign and grid and remembered for the visit: looking the callsign up again (at the
    FCC, for a US call) took about a third of every click on this page. The warning for a place that is only approximate is shown at every click, as before."""
    key = (callsign, grid.strip(), spot_grid)
    held = st.session_state.get("cond_home")
    if not held or held[0] != key:
        held = (key, find_home(callsign, grid, skimmers, spot_grid))
        st.session_state["cond_home"] = held
    lat, lon, label, note = held[1]
    if note:
        st.warning(note)
    return lat, lon, label


def _lookup_point(lat, lon):
    """The point the spots are looked up around: the position to about a kilometre. A phone's position wobbles a little from one reading
    to the next, and the saved copy of the spots is filed under this point, so without the rounding a refresh never finds it."""
    return round(float(lat), 2), round(float(lon), 2)


def _refresh_data():
    """Forget the spots kept for five minutes, so the next draw asks wspr.live again."""
    _nearby_spots.clear()
    _station_spots.clear()


def _caption_with_refresh(text):
    """The line saying where and when the spots are from, with a Refresh button beside it where it is easy to reach on a phone."""
    words, button = st.columns([5, 2], vertical_alignment="center")
    words.caption(text)
    button.button("Refresh", key="cond_refresh_top", icon=":material/refresh:", width="stretch", on_click=_refresh_data,
                  help="Ask wspr.live again for the latest spots. Your place and settings stay as they are.")


def _use_my_location():
    """The page's own button: switch to My location and have the browser asked for it straight away."""
    ss = st.session_state
    ss.update(cond_where="My location", _locate_ticket=ss.get("_locate_ticket", 0) + 1)


def conditions_page():
    """Which bands are open and where a signal like yours would be heard, from the WSPR stations near you."""
    brand_strip()
    st.header(":material/public: Band conditions now")
    st.markdown('<p class="subtitle">Which bands are open and where you would be heard, worked out from the WSPR stations near '
                'you in the last half hour, restated for your power and mode.</p>', unsafe_allow_html=True)
    guide = st.container()
    skimmers, _ = skimmer_data()
    saved = st.session_state.get("cfg") or load_settings()
    ss = st.session_state
    if not ss.get("_cond_link_read"):  # a shared link sets the choices once per visit
        ss["_cond_link_read"] = True
        q = st.query_params
        if q.get("call"):
            ss["cond_call"] = q["call"].strip().upper()[:12]
        if "grid" in q:
            ss["cond_grid"] = q["grid"][:8]
        if q.get("units") in ("mi", "km"):
            ss["cond_units"] = q["units"]
        try:
            if 0.1 <= float(q.get("power", 0)) <= 1500:
                ss["cond_power"] = float(q["power"])
        except ValueError:
            pass
        if q.get("loc") == "1":  # opened from My location: ask the browser again (it never goes in the link, only that it was used)
            ss["cond_where"] = "My location"
            ss["_locate_ticket"] = ss.get("_locate_ticket", 0) + 1
        if q.get("mode") in cond.MODES:
            ss["cond_mode"] = q["mode"]
        if q.get("window", "").isdigit() and int(q["window"]) in (30, 60, 120):
            ss["cond_window"] = int(q["window"])
    # The callsign you typed on another page carries over, but an example's callsign belongs to the example, not to you.
    own_call = saved.get("callsign", "") if ss.get("_example") else ss.get("callsign_in", saved.get("callsign", ""))
    ss.setdefault("cond_call", own_call)
    ss.setdefault("cond_grid", saved.get("grid", ""))
    ss.setdefault("cond_units", saved.get("units", "mi"))
    ss.setdefault("cond_power", 100.0)
    ss.setdefault("cond_window", 30)
    with guide:
        page_guide("conditions")
    # Your station, at the top of the page where everyone sees it (in the sidebar it was below the first screen, and on a phone the sidebar is folded away), and before
    # the results, so it is set first. The boxes keep their names, so a shared link and the settings remembered on this computer still fill them in.
    st.markdown("##### Your station")
    c_power, c_mode, c_antenna = st.columns(3, vertical_alignment="bottom")      # the boxes line up even when a narrow window wraps a label
    power = c_power.number_input("Power (watts)", 0.1, 1500.0, step=1.0, key="cond_power")
    mode = c_mode.selectbox("Mode", list(cond.MODES), key="cond_mode",
                            help="Each mode needs a minimum signal-to-noise ratio. These are approximate, in a 2,500 Hz "
                                 + "bandwidth: " + ", ".join(f"{m} {v:+g} dB" for m, v in cond.MODES.items()) + ".")
    antenna_db = c_antenna.number_input("Antenna vs theirs (dB)", -20.0, 20.0, 0.0, step=1.0, key="cond_antenna",
                                        help="Your antenna compared with the WSPR stations' near you. 0 assumes it is about as good as theirs. Use a negative "
                                             "number for a weaker antenna (a compromise portable antenna, say). A relative-gain "
                                             "test on the Compare antennas page can tell you the number.")
    with st.sidebar:
        st.header("Where")
        where = st.radio("Find me by", ["Callsign or grid", "My location"], horizontal=True, key="cond_where")
        callsign, grid = "", ""
        if where == "Callsign or grid":
            callsign = st.text_input("Callsign", key="cond_call").strip().upper()
            grid = st.text_input("Grid square (optional)", key="cond_grid",
                                 placeholder="Taken from your WSPR spots, else your callsign",
                                 help="Leave blank and your place is the grid square your recent WSPR spots report, or else your callsign's registered "
                                      "location. Enter the grid you are activating from, such as a park, to see conditions there.")
        else:
            fix = _LOCATE(key="cond_locate", data={"ticket": ss.get("_locate_ticket", 0)}, on_position_change=lambda: None, on_error_change=lambda: None)
            if fix.position:
                st.session_state["cond_geo"] = (float(fix.position["lat"]), float(fix.position["lon"]))
            geo = st.session_state.get("cond_geo")
            if geo:
                st.caption(f":material/location_on: {geo[0]:.3f}, {geo[1]:.3f} \u00b7 grid {cond.latlon_to_maidenhead(*geo)}")
            st.caption("Your browser asks before sharing. The position is used only to find WSPR stations near you and is not "
                       "saved; only a box around it goes to wspr.live. After a refresh it asks again; choose Allow in the browser's "
                       "site settings (not Allow this time) to skip the question.")
        source = st.radio("Learn from", ["Stations near me", "One transmitter"], horizontal=True, key="cond_source",
                          help="Stations near me uses every WSPR transmitter inside the area below. One transmitter uses just "
                               "your own WSPR transmitter, or a friend's, and treats it as you: its spots, at its own power, "
                               "show where a station at that spot is being heard. It is the closest match to your own antenna. A single transmitter "
                               "sends each band only now and then, so a look-back of an hour or two gives it more to go on.")
        ref_call = ""
        if source == "One transmitter":
            ref_call = st.text_input("Transmitter callsign", value=own_call,
                                     key="cond_ref_call", help="The callsign it sends in WSPR.").strip().upper()
        units = st.radio("Distance units", ["mi", "km"], horizontal=True, key="cond_units")
        if source == "One transmitter":
            radius_choice = 500.0  # not used: the transmitter's own spots are the data
        elif units == "mi":
            radius_choice = st.slider("Area around you (miles)", 60, 930, 300, 25, key="cond_radius_mi",
                                      help="WSPR stations inside this distance count as being near you. A wider area gives "
                                           "more data where few stations transmit. The DX regions always look at least "
                                           f"{cond.DX_AREA_MILES} miles out.") * KM_PER_MILE
        else:
            radius_choice = float(st.slider("Area around you (km)", 100, 1500, 500, 50, key="cond_radius_km",
                                            help="WSPR stations inside this distance count as being near you. A wider area "
                                                 "gives more data where few stations transmit. The DX regions always look at least "
                                                 f"{cond.DX_AREA_MILES * KM_PER_MILE:,.0f} km out."))
        st.header("Fine-tuning")             # power, mode and antenna are at the top of the page
        margin_db = st.slider("Safety margin (dB)", 0, 10, 3, key="cond_margin",
                              help="Signals fade, so a path counts as good only when it beats the mode's threshold by this much.")
        window = st.radio("Look back", [30, 60, 120], horizontal=True, key="cond_window",
                          format_func=lambda m: f"{m} min" if m < 60 else f"{m // 60} h")
        st.button("Refresh now", width="stretch", key="cond_refresh", on_click=_refresh_data)
    link = {"units": units, "power": f"{power:g}", "mode": mode, "window": str(window)}
    if where == "My location":
        link["loc"] = "1"  # only that My location was used, never the position
    else:
        link = {"call": callsign, **link}
        if grid.strip():
            link["grid"] = grid.strip()
    if (callsign or where == "My location") and dict(st.query_params) != link:
        st.query_params.from_dict(link)
    k = KM_PER_MILE if units == "mi" else 1.0
    now = datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    end = now.replace(minute=now.minute - now.minute % 5)  # steady for five minutes so the cache can work
    if source == "One transmitter":
        try:
            if not ref_call:
                st.info("Enter the transmitter's callsign in the sidebar.")
                return
            with st.spinner(f"Asking wspr.live where {ref_call} was heard\u2026"):
                spots, cut = _station_spots(ref_call, end.isoformat(), int(window))
        except WsprError as exc:
            st.error(str(exc))
            return
        if spots.empty:
            st.warning(f"{ref_call} had no WSPR spots in the last {window} minutes. Check the callsign, or look back further.")
            return
        lat, lon = float(spots["tx_lat"].median()), float(spots["tx_lon"].median())
        home, label, radius, widened = (lat, lon), f"{ref_call}, grid {cond.latlon_to_maidenhead(lat, lon)}", 0.0, False
        _caption_with_refresh(f"\U0001F4CD {label} \u00b7 spots up to {end:%H:%M} UTC (WSPR reports arrive a few minutes late)")
        if cut:
            st.warning("That was more data than the limit, so the oldest spots are missing. Try a shorter look-back.")
        result = cond.analyze(spots, home, power, mode, end, window, antenna_db, margin_db)
        if result["bands"].empty:
            st.warning("No receivers heard that transmitter in that time.")
            return
        st.caption(f"{ref_call}'s own antenna and location stand in for yours.")
        _conditions_body(result, power, mode, margin_db, units, k, lat, lon, ref_call, window)
        return
    try:
        if where == "My location":
            geo = st.session_state.get("cond_geo")
            if not geo:
                st.info("Allow your browser to share your location when it asks. If it can't, or you would rather not, switch "
                        "to **Callsign or grid** in the sidebar.")
                return
            lat, lon = geo
            label = f"your location, grid {cond.latlon_to_maidenhead(lat, lon)}"
        elif not (callsign or grid.strip()):
            st.info("Enter your callsign or a grid square in the sidebar, or choose **My location**.")
            st.button("Use my location", key="hero_cond", type="primary", on_click=_use_my_location,
                      help="Your browser asks before sharing your location. It is used only to find the WSPR stations near "
                           "you and is not saved.")
            preview("conditions", "What you get: a tile for each band, the sun and the MUF, and which regions would hear you, from the WSPR stations near you.")
            return
        else:
            lat, lon, label = _home(callsign, grid, skimmers, None if grid.strip() else _reported_grid(callsign))
    except (RuntimeError, ValueError) as exc:
        st.error(str(exc))
        return
    home = (lat, lon)
    radius, widened = radius_choice, False
    dx_km = cond.DX_AREA_MILES * KM_PER_MILE
    point = _lookup_point(lat, lon)
    try:
        with st.spinner("Asking wspr.live which stations near you were heard\u2026"):
            fetched = None
            while True:
                reach = max(radius, dx_km)          # one question to wspr.live covers both the DX regions and the area around you
                if fetched is None or reach > fetched:
                    wide, cut = _nearby_spots(*point, float(reach), end.isoformat(), int(window))
                    fetched = reach
                spots = wide[cond._km_between(point[0], point[1], wide["tx_lat"], wide["tx_lon"]) <= radius] if radius < fetched else wide
                if spots["tx"].nunique() >= 3 or radius >= 1490:
                    break
                radius, widened = min(1500.0, radius * 2), True
    except WsprError as exc:
        st.error(str(exc))
        return
    _caption_with_refresh(f"\U0001F4CD {label} \u00b7 spots up to {end:%H:%M} UTC (WSPR reports arrive a few minutes late)")
    if spots.empty:
        st.warning(f"No WSPR station within {radius / k:,.0f} {units} of this spot was heard in the last {window} minutes, so there is "
                   "nothing to base conditions on. Widen the area, or try again in a few minutes.")
        return
    if widened:
        st.info(f"Only a few WSPR stations transmit near you, so I widened the area to {radius / k:,.0f} {units} to get enough data.")
    if cut:
        st.warning("That was more data than the limit, so the oldest spots are missing. Try a shorter look-back.")
    wider_dx = fetched > radius             # the DX regions look further out than the area around you
    result = cond.analyze(spots, home, power, mode, end, window, antenna_db, margin_db, dx_spots=wide if wider_dx else None)
    if result["bands"].empty:
        st.warning("No receivers heard the stations near you in that time.")
        return

    recent, problem = _rbn_recent()
    if recent is not None and len(recent) == 0:       # the collector answered with nothing at all: that is a gap in the data, not a quiet hour
        recent, problem = None, "the RBN collector has no spots for the last hour"
    clues = rbn_clues.clues(recent, home, exclude=(callsign,) if callsign else ()) if recent is not None else None
    _conditions_body(result, power, mode, margin_db, units, k, lat, lon, callsign or "You", window,
                     area=f" within {radius / k:,.0f} {units}" + (f" (DX: within {fetched / k:,.0f} {units})" if wider_dx else ""),
                     dx_area=f"{fetched / k:,.0f} {units}" if wider_dx else "", rbn=clues, rbn_note=problem)
