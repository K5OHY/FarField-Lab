"""The Log analysis page: upload a contact log (ADIF) and the callsign, place and days come from the log. The RBN spots and the WSPR stations
near you are fetched, and the log is set beside them."""
import hashlib
import threading
import time
import zipfile

import numpy as np
import pandas as pd
import streamlit as st

import callbook
import donki
import frozen_data
import live_rbn
import conditions as cond
import log_check as lc
import log_check_html as lh
import log_contest as kc
import log_examples
import log_foundations as lf
import log_highlights as hl
import log_openings as lo
import log_reach as lreach
import log_space as lsp
import log_versus as lv
import log_story as lstory
import log_space_html as lsh
import share_card as sc
import share_video as sv
import share_video_3d as sv3
import space_weather as sw
from compare_stats import locate as skimmer_location
from data_sources import (edition_saturday, load_3830, load_3830_call, load_3830_list, place_3830, rbn_field_spots, scores_3830_url, _settled, download_rbn_day, load_contact_places, load_nearby, load_nearby_band, load_pota_park, near_us, rbn_band_cq, rbn_from_collector, load_rbn_listening, load_reference_places, load_sota_roll,
                          load_sota_summit, place_old_skimmers, sota_activator,
                          skimmer_data)
from maps import build_map, great_circle, p2p_map, park_map, reach_map
from rbn_data import lookup_callsign_location, maidenhead_to_latlon
from ui_common import BAND_COLORS, BANNER, KM_PER_MILE, brand_strip, page_guide, preview
from wspr_data import WsprError

MAX_LOG_BYTES = 5_000_000
MAX_DAYS = 4                    # each day is a large file to read, so a log is limited to a few days
MAPS_HEADING = "Maps for CW: where RBN heard you, and who you worked"
MAPS_HEADING_NO_CW = "Stations you worked"                 # a log with no CW contacts has no skimmer map, so the section is just the stations you worked
HEARD_TITLE, WORKED_TITLE = "Where RBN heard you on {band}", "Stations you worked on {band}"
REACH_TITLE = "Where RBN heard you: skimmer counts by band"


def _kept(digest, name, make):
    """What `make()` gives, worked out once for this log and kept for the visit. Everything the page works out from the log alone (the highlights, the rate, who worked
    you on several bands, the countries, the session chart for the same spots) stays the same when you click something else on the page, so it is not worked out again
    at every click. `name` says what it is (with whatever else it depends on, such as where you were); a new log starts afresh. A table is handed out as a copy, so the
    page cannot change what is kept."""
    held = st.session_state.get("log_kept")
    if not held or held.get("_digest") != digest:
        held = {"_digest": digest}
        st.session_state["log_kept"] = held
    if name not in held:
        held[name] = make()
    value = held[name]
    return value.copy() if isinstance(value, pd.DataFrame) else value


def _power_key(power):
    """The power as a key for what was calculated from it: a plan is told from a plain power of the same first value."""
    return repr(power) if isinstance(power, lf.PowerPlan) else float(power)


def _signature(raw, power, call, grid, spots, radius_km=lf.DEFAULT_RADIUS_KM):
    """What a finished comparison was made from, so a new file, power, callsign, place, radius or spots start again."""
    return (hashlib.sha1(raw).hexdigest(), _power_key(power), call, grid, len(spots), str(spots["time"].min()), str(spots["time"].max()), float(radius_km))


# Each lookup below asks frozen_data first: while an example log is open, what the page derived from the lookup when the example was made is handed back at once (and only then),
# otherwise the lookup runs as it always did and is kept. The saved answer is checked before the cache, so a real log never gets an example's.

@st.cache_data(ttl=3600, show_spinner=False)
def _space_history_live(start_iso, end_iso):
    return sw.history(pd.Timestamp(start_iso), pd.Timestamp(end_iso))


def _space_history(start_iso, end_iso):
    """The Kp, solar flux and flares over a past stretch of time, kept for an hour (GFZ Potsdam and NOAA)."""
    saved = frozen_data.lookup("space_history", start_iso, end_iso)
    return saved if saved is not None else _space_history_live(start_iso, end_iso)


@st.cache_data(ttl=3600, show_spinner=False)
def _donki_events_live(start_iso, end_iso):
    return donki.events(pd.Timestamp(start_iso), pd.Timestamp(end_iso))


def _donki_events(start_iso, end_iso):
    """NASA's DONKI storms and ejections for the days around a session (None when it could not be read), kept for an hour."""
    saved = frozen_data.lookup("donki_events", start_iso, end_iso)
    return saved if saved is not None else _donki_events_live(start_iso, end_iso)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _pota_park_live(ref):
    return load_pota_park(ref)


def _pota_park(ref):
    """POTA's record of a park and its activations, kept for six hours. Raises RuntimeError when POTA cannot be reached (and so is not kept)."""
    saved = frozen_data.lookup("pota_park", ref)
    return saved if saved is not None else _pota_park_live(ref)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _sota_summit_live(ref):
    return load_sota_summit(ref)


def _sota_summit(ref):
    """SOTA's record of a summit and its activations, kept for six hours. Raises RuntimeError when SOTA cannot be reached (and so is not kept)."""
    saved = frozen_data.lookup("sota_summit", ref)
    return saved if saved is not None else _sota_summit_live(ref)


@st.cache_data(ttl=12 * 3600, show_spinner="Fetching SOTA's points table (once a day)…")
def _sota_roll_live():
    return load_sota_roll()


def _sota_total(call, user_ids=()):
    """The activator's line of SOTA's Roll of Honour (points, bonus, total, summits, position), or None when it cannot be read or they are not on it. An example
    log carries the one it was made with."""
    saved = frozen_data.lookup("sota_activator", call)
    if saved is not None:
        return saved or None
    try:
        return sota_activator(_sota_roll_live(), call, user_ids)
    except RuntimeError:
        return None


def _log_grids(log):
    """The place the log itself gives each station, by callsign, as a grid square: the grid it logged (the one most of its contacts carry, so a station that moved is placed where it
    spent most of the log) or, when it logged none, the grid its own LAT and LON fall in. Those stations are placed with no lookup."""
    if "their_grid" not in log:
        return {}
    given = log[log["their_grid"] != ""]
    grids = {call: g["their_grid"].value_counts().index[0] for call, g in given.groupby("call")}
    if "their_lat" in log and "their_lon" in log:
        from conditions import latlon_to_maidenhead
        coords = log[log["their_lat"].notna() & log["their_lon"].notna()].drop_duplicates("call")
        for call, lat, lon in zip(coords["call"], coords["their_lat"], coords["their_lon"]):
            if call not in grids:
                grids[call] = latlon_to_maidenhead(float(lat), float(lon))
    return grids


def _ref_grids(log):
    """The place of the park or summit each other station was at, as {callsign: (grid square, 'park' or 'summit')}, for a station whose log record carries no grid of its own:
    the maps place it at that park or summit, and say so."""
    refs = log.attrs.get("ref_places") or {}
    out = {}
    if not refs or "their_grid" not in log:
        return out
    from conditions import latlon_to_maidenhead
    logged = _log_grids(log)
    for call, pota_cell, sota_cell in zip(log["call"], log["pota_ref"] if "pota_ref" in log else [""] * len(log), log["sota_ref"] if "sota_ref" in log else [""] * len(log)):
        if call not in logged and call not in out:
            point, kind = lc._reference_point(pota_cell, sota_cell, refs)
            if point:
                out[call] = (latlon_to_maidenhead(point[0], point[1]), kind)
    return out


@st.cache_data(ttl=86400, show_spinner="Looking up where the stations outside North America are…")
def _dx_places_live(calls):
    return callbook.load_places(calls)


def _dx_places(calls):
    """Where the stations outside North America with no grid in the log are, kept for a day: {call: {'lat', 'lon', 'source', 'where'}} from HamQTH (their call area, or
    their home when the app has a HamQTH key). Only callsigns are sent."""
    saved = frozen_data.lookup("dx_places", calls)
    return saved if saved is not None else _dx_places_live(calls)


@st.cache_data(ttl=86400, show_spinner="Looking up where the parks and summits you contacted are…")
def _reference_places_live(pota, sota):
    return load_reference_places(pota, sota)


def _reference_places(pota, sota):
    """Where the parks and summits of the other stations are, kept for a day: {reference: (lat, lon)}. Only the references are sent."""
    saved = frozen_data.lookup("reference_places", pota, sota)
    return saved if saved is not None else _reference_places_live(pota, sota)


def _p2p_block(col, p2p, ref, program, own, noun, heading=True):
    """The map of the other parks (or summits) the log names for its contacts (`p2p` is log_check.park_to_park's table), with a line saying how many and what it
    cannot show; only the line when there is no map. Only a contact whose record carries the other station's park is found: the log is the only thing that says a
    contact was park to park. Without `heading` the title goes in front of the line under the map, so the map sits level with one beside it."""
    title = "Summit to summit" if program == "SOTA" else "Park to park"
    if heading:
        col.markdown(f"##### {title}")
    n = p2p.attrs
    if p2p.empty:
        col.caption(f"No {title.lower()} contacts are recorded in this log. A contact shows here when your logging program writes the other station's {noun} into the log "
                    f"({'SOTA_REF' if program == 'SOTA' else 'POTA_REF'}).")
        return
    placed = p2p[p2p["lat"].notna()]
    if placed.empty:
        col.caption(f"{len(p2p)} {noun}s are named in the log, but none could be placed on a map just now.")
        return
    col.iframe(p2p_map(own, p2p, noun=noun).get_root().render(), height=P2P_MAP_H)
    stations = int(p2p["calls"].explode().nunique())
    col.caption(("" if heading else f"**{title}** · ") + f"{n['with_ref']} contact{'s' if n['with_ref'] != 1 else ''} · {stations} station{'s' if stations != 1 else ''} · "
                f"{len(placed)} {noun}{'s' if len(placed) != 1 else ''}"
                + (f" · {n['same']} more named {ref} itself (left off)" if n.get("same") else "") + (f" · {n['unplaced']} not placed" if n["unplaced"] else ""))


PARK_MAP_H, P2P_MAP_H = 443, 275      # the maps' heights, so each sits level with the cards beside it


def _park_trend_block(col, trend):
    """The chart of the place's activations (lh.park_trend) in a card of its own in `col`; nothing when there is none."""
    if trend:
        with col.container(border=True):
            st.html(lh.CSS + lh.park_trend_head_html(trend))
            st.altair_chart(_park_trend_chart(trend["frame"]), width="stretch")


def _park_trend_chart(frame):
    """The dots of a park's activations by date and QSOs: yours blue over everyone else's grey, and the log's own day large and orange on top; a tip on each."""
    import altair as alt
    tip = [alt.Tooltip("date:T", title="Date", format="%d %b %Y"), alt.Tooltip("qsos:Q", title="QSOs"), alt.Tooltip("who:N", title="")]
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%Y", tickCount="year", grid=False))
    y = alt.Y("qsos:Q", title="QSOs", axis=alt.Axis(tickCount=4))
    layers = []
    for who, colour, size, alpha in (("others", "#8c8c8c", 14, 0.45), ("you", "#5B8CFF", 22, 0.85)):
        part = frame[frame["who"] == who]
        if len(part):
            layers.append(alt.Chart(part).mark_circle(size=size, color=colour, opacity=alpha).encode(x=x, y=y, tooltip=tip))
    this = frame[frame["who"] == "this log"]
    if len(this):
        layers.append(alt.Chart(this).mark_circle(size=170, color="#F26B2A", opacity=1, stroke="#ffffff", strokeWidth=2).encode(x=x, y=y, tooltip=tip))
    return alt.layer(*layers).properties(height=170)


def _pota_cards(log, call):
    """One card for each park (POTA) or summit (SOTA) the log was made from (at most four): a map and what is known about the place on the left and
    how the activations compare on the right (the best day's rank and your place among the activators are in the summary at the top of the page). A note instead when the program cannot be reached. Returns the
    comparisons that were made."""
    cards = []
    jobs = [("POTA", r) for r in lc.pota_refs(log)] + [("SOTA", r) for r in lc.sota_refs(log)]
    for program, ref in jobs[:4]:
        noun = "summit" if program == "SOTA" else "park"
        try:
            park, acts, totals = _sota_summit(ref) if program == "SOTA" else _pota_park(ref)
        except RuntimeError as exc:
            st.caption(f"{ref}: {exc} The {noun} comparison is left out.")
            continue
        if park is None and acts.empty:
            st.caption(f"{program} does not know {ref}, so there is no {noun} comparison.")
            continue
        card = lc.pota_compare(log, ref, park, acts, call, totals, program)
        if program == "SOTA":
            ids = tuple(int(u) for u in acts.loc[acts["call"].map(lc._who) == card["me"], "user_id"]) if "user_id" in acts else ()
            card["sota_total"] = _sota_total(card["me"], ids)
        cards.append(card)
        placed = bool(park and park.get("latitude") is not None and park.get("longitude") is not None)
        trend = lh.park_trend(card)                     # your activations here over time
        acts_html = lh.activators_html(card)            # the place's activators by mode
        head = lh.CSS + lh.pota_html(card, rankings=False)
        if not placed:
            st.html(head)
            _park_trend_block(st, trend)
            if acts_html:
                st.html(lh.CSS + acts_html)
        else:                                           # laid out so what sits side by side ends level
            title = lc.place_title(ref, park, program == "SOTA")
            own = (float(park["latitude"]), float(park["longitude"]), title)
            p2p = lc.park_to_park(log, ref, log.attrs.get("ref_places") or {}, program)
            p2p_map_shown = bool(len(p2p) and p2p["lat"].notna().any())
            if trend:                                   # the map beside the card and chart, then the park to park map beside the activators
                left, right = st.columns([2, 3])
                left.iframe(park_map(own[0], own[1], title).get_root().render(), height=PARK_MAP_H)
                right.html(head)
                _park_trend_block(right, trend)
                if p2p_map_shown:
                    left, right = st.columns([2, 3])
                    _p2p_block(left, p2p, ref, program, own, noun)
                    if acts_html:
                        right.html(lh.CSS + acts_html)
                else:                                   # no second map: the activators across the page
                    if acts_html:
                        st.html(lh.CSS + acts_html)
                    _p2p_block(st, p2p, ref, program, own, noun, heading=False)
            elif not p2p_map_shown:                     # few activations, one map: the map beside the card and the activators
                left, right = st.columns([2, 3])
                left.iframe(park_map(own[0], own[1], title).get_root().render(), height=P2P_MAP_H + 60 if acts_html else 200)
                right.html(head)
                if acts_html:
                    right.html(lh.CSS + acts_html)
                _p2p_block(st, p2p, ref, program, own, noun, heading=False)
            else:                                       # few activations, two maps: the maps side by side, then the card beside the activators
                left, right = st.columns(2)
                left.iframe(park_map(own[0], own[1], title).get_root().render(), height=P2P_MAP_H)
                _p2p_block(right, p2p, ref, program, own, noun, heading=False)
                left, right = st.columns(2) if acts_html else (st.container(), None)
                left.html(head)
                if acts_html:
                    right.html(lh.CSS + acts_html)
        facts = (lh.summit_facts_html(card) if program == "SOTA" else lh.park_facts_html(card)) if park else ""
        rankings = lh.pota_rankings_html(card, activators=False)
        if facts or rankings:          # what is known about the place and its leaderboards, folded so they do not push "Who followed you" down the page
            with st.expander(f"{noun.capitalize()} details and rankings"):
                f_col, r_col = st.columns([2, 3])
                if facts:
                    f_col.html(lh.CSS + facts)
                if rankings:
                    r_col.html(lh.CSS + rankings)
    return cards


def _lane_colours():
    """The band colours for the destination view. On a dark page 15m's colour (RBN's dark grey) is drawn light grey, the grey the maps use for 15m, so its bars
    do not look like empty lanes; a light page keeps RBN's colours."""
    try:
        dark = st.context.theme.type == "dark"
    except Exception:
        dark = False
    return dict(BAND_COLORS, **{"15m": "#d9d9d9"}) if dark else BAND_COLORS


def _own_place(log):
    """(lat, lon, label) of where the log says you were when it gives no grid square: its own latitude and longitude (MY_LAT, MY_LON), else the summit or park it was
    made from, as SOTA's or POTA's data places it (the summit or park with the most contacts when there are two). None when the log says none of these."""
    if {"my_lat", "my_lon"} <= set(log.columns):
        both = log[log["my_lat"].notna() & log["my_lon"].notna()]
        if len(both):
            return float(both["my_lat"].median()), float(both["my_lon"].median()), "the latitude and longitude in the log"
    for refs, program, noun in ((lc.sota_refs(log), "SOTA", "summit"), (lc.pota_refs(log), "POTA", "park")):
        if refs:
            ref = refs[0]
            point = _reference_places((ref,) if program == "POTA" else (), (ref,) if program == "SOTA" else ()).get(ref)
            if point:
                name = f"{point[2]} ({ref})" if point[2] else ref
                return point[0], point[1], f"{name}, from {program}" + (f", the {noun} with the most contacts" if len(refs) > 1 else "")
    return None


def _where(grid, call, skimmers, own=None):
    """(lat, lon, label) of where you operated: the grid square when there is one, else where the log itself says (`own`, from _own_place), otherwise where the
    callsign is registered."""
    if grid:
        try:
            lat, lon = maidenhead_to_latlon(grid)
        except ValueError:
            raise RuntimeError(f"\"{grid}\" is not a grid square. Use something like DM81wx, or leave it empty to use the log's summit or park, or where the callsign is registered.")
        return lat, lon, grid
    if own:
        return own
    found = lookup_callsign_location(call, skimmers)
    if not found:
        raise RuntimeError(f"The log does not say where you were and no location was found for {call}. Type your grid square above.")
    return found[0], found[1], f"{found[2] or 'near ' + call} (where {call} is registered)"


def _what_was_read(log, name, call="", where="", dupes=0):
    """One line under the uploader: how many contacts were read, from which file, which callsign and place they are for, and, when records were left
    out, how many and why; and, for a POTA log, how many are dupes POTA would not count (so neither does the page)."""
    n, seen = len(log), log.attrs.get("records", len(log))
    who = (f" · {call}" if call else "") + (f" · {where}" if where else "")
    dupe_text = f" · {dupes} dupe{'s' if dupes != 1 else ''} not counted" if dupes else ""
    if seen == n:
        st.caption(f"Read {n} contacts{who}{dupe_text}")
        return
    why = [f"{k} without a usable {what}" for k, what in ((log.attrs.get("no_time", 0), "date or time"), (log.attrs.get("no_band", 0), "band")) if k]
    st.caption(f"Read {n} of {seen} records{who} · {seen - n} left out: {', '.join(why)}{dupe_text}")


def _mixed_log_warning(log):
    """Says so when the log was made under more than one callsign or from more than one place, because the comparison uses one of each."""
    for column, noun, kind in (("my_grid", "place", "grid squares"), ("station", "callsign", "callsigns")):
        found = lc.origin_counts(log, column)
        if len(found) > 1:
            listed = ", ".join(f"{v} ({n} contacts)" for v, n in found[:4]) + (" and more" if len(found) > 4 else "")
            st.warning(f"This log has more than one {noun}: {listed}. The comparison uses the one with the most contacts, {found[0][0]}, for "
                       f"all of them. If you moved or used another callsign, export each {noun} as its own file to compare it properly.")


def _visitor_timezone():
    """The visitor's time zone name from their browser, or None when it is not known."""
    try:
        return st.context.timezone
    except Exception:
        return None


def _session_chart(digest, log, spots):
    """The session chart (your contacts band by band, with the RBN spots when they have been read), drawn once for the same log and spots."""
    seen = (len(spots), str(spots["time"].min()), str(spots["time"].max())) if len(spots) else (0,)
    return _kept(digest, ("session_chart", seen), lambda: lh.CSS + lh.with_id(lh.afternoon_html(log, spots), "sec-session"))


LIVE_KEEP_SECONDS = 300      # spots of today from the live feed are kept this long, so a log of today picks up new spots when the page is used again later


def _live_day(day, call):
    """`call`'s spots on today's UTC date (YYYYMMDD) from the live collector, as My spots reads them, with the same columns and types as a day from RBN's
    file: (spots, a sentence on what may be missing or None). Raises RuntimeError when the collector does not answer."""
    spots, note = live_rbn.fetch(call, pd.Timestamp(day).date())
    for c in ("snr", "freq", "speed"):
        if c in spots:
            spots[c] = pd.to_numeric(spots[c], errors="coerce").astype(float)
    return spots, note


def _rbn_spots(raw_key, call, days):
    """Your RBN spots for the log's days, kept for this log and callsign. Returns (spots, the days RBN has no file for, the days whose file could not be read just now
    as (day, what went wrong), the days read from the live collector as (day, what may be missing or None)). Today has no RBN file yet, so it comes from the live
    collector when there is one, as on My spots. A day that could not be read (RBN's site down or slow, or a reply that is not its file) is not a day with no file:
    it is said apart, and nothing is kept, so the next redraw tries again."""
    saved = st.session_state.get("log_spots")
    if saved and saved["key"] == (raw_key, call) and (not saved["live"] or time.time() - saved["at"] < LIVE_KEEP_SECONDS):
        return saved["spots"], saved["missing"], [], saved["live"]
    frames, missing, failed, live = [], [], [], []
    today = f"{live_rbn.today():%Y%m%d}"
    hold = st.empty()           # the box goes once the spots are read; one that could not read them stays, to say so
    with hold.status(f"Reading the Reverse Beacon Network files for {call}…", expanded=True) as status:
        for i, day in enumerate(days):
            st.write(f"Day {i + 1} of {len(days)}: {day[:4]}-{day[4:6]}-{day[6:]}"
                     + (" (from the live feed, as RBN's file for today is made after the day ends)" if day == today else " (the first time a day can take a minute)"))
            if day == today:
                if not live_rbn.available():          # no collector: today waits for RBN's file, as before
                    missing.append(day)
                    continue
                try:
                    spots_today, note = _live_day(day, call)
                except RuntimeError:
                    failed.append((day, "the live collector did not answer"))
                    continue
                frames.append(spots_today)
                live.append((day, note))
                continue
            try:
                frames.append(download_rbn_day(day, call))
            except RuntimeError:
                missing.append(day)
            except Exception as exc:                  # no connection, a timeout, a server error, a reply that is not a zip file
                failed.append((day, exc.__class__.__name__))
        unread = len(missing) + len(failed)
        status.update(label="RBN spots read" if unread < len(days) else "RBN has no file for this log yet" if not failed else "RBN's files could not be read just now",
                      state="complete" if unread < len(days) else "error", expanded=False)
    if unread < len(days):
        hold.empty()
    spots = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame({"spotter": [], "band": [], "snr": [], "time": pd.to_datetime([])})
    if not failed:
        st.session_state["log_spots"] = {"key": (raw_key, call), "spots": spots, "missing": missing, "live": live, "at": time.time()}
    return spots, missing, failed, live


def _finished_days(days):
    """The days (YYYYMMDD) that are over in UTC, so RBN's file or the collector's copy of it can have the skimmers that were listening."""
    today = f"{live_rbn.today():%Y%m%d}"
    return tuple(d for d in days if d < today)


def _reach_card(cw, log, spots, locs, home, days, missing, live=()):
    """"Where RBN heard you": the skimmers that reported you on each band, counted over the half hours that hold a logged CW contact, beside the skimmers that were
    reporting anyone then. The list of skimmers that were reporting is the one the comparison reads, so it is read once. RBN having no file, the file not being readable
    and a file with no reports of you are three different things, and each says so. `live` are the days whose spots came from the live feed: the skimmers that were
    listening on them are only known from RBN's file, after the day ends, so their half hours are left out of the counts until then."""
    if len(missing) >= len(days):
        st.caption("Where RBN heard you needs the RBN file for your log's days, and it is not available right now.")
        return
    start, end = cw["time"].min() - pd.Timedelta(minutes=lc.LOOKBACK_MIN), cw["time"].max() + pd.Timedelta(minutes=lc.WINDOW_PAD_MIN)
    span = _finished_days(sorted({f"{d:%Y%m%d}" for d in pd.date_range(start.floor("D"), end.floor("D"))}))
    try:
        listening = load_rbn_listening(span, start, end) if span else None
    except (RuntimeError, OSError, ValueError, zipfile.BadZipFile):
        listening = None
    rows = lreach.reach_by_band(log, spots, listening, locs, home, set(missing) | set(live))
    heard = lreach.session_spots(log, spots)          # "over the whole log": this log's spots, not the whole day's
    html = lh.reach_html(rows, BAND_COLORS, len(heard), lreach.reporter_count(heard), title=False)
    if html:                    # folded: the findings row and the maps for CW already say who heard you and where; the counts against the skimmers listening are here
        with st.expander(REACH_TITLE, expanded=False):
            st.caption("Counts: the half hours with a CW contact on each band (RBN gives who was listening per half hour) → can be < the maps above (whole session).")
            st.html(lh.CSS + lh.with_id(html, "sec-rbn"))


NEARBY_KEEP_MAX = 250_000      # a stretch of WSPR this big might have been cut at wspr.live's row limit, so it is not served in pieces (a smaller question could get more)


def _nearby(digest, home, radius_km):
    """A wspr_for(start, end) for this log: the WSPR spots from the stations near you between two times. The band conditions fetch the whole session a few hours at a
    time, and the comparison then asks for an hour around each stretch of the log: those hours are cut from what was already fetched instead of being asked of wspr.live
    again (the site allows only 20 requests a minute, and a big log asked for 26 more). A stretch is only reused when it has settled (ended an hour ago or more) or was
    fetched in the last two minutes, so a session still on the air is not served old spots."""
    key = (digest, round(home[0], 3), round(home[1], 3), float(radius_km))
    held = st.session_state.get("log_wspr_held")
    if not held or held["key"] != key:
        held = {"key": key, "chunks": []}
        st.session_state["log_wspr_held"] = held

    def wspr_for(start, end):
        start, end = pd.Timestamp(start), pd.Timestamp(end)
        for a, b, frame, when in held["chunks"]:
            if a <= start and end <= b and (_settled(b) or time.time() - when < 120):
                return frame[(frame["time"] >= start) & (frame["time"] <= end)].reset_index(drop=True)      # both ends included, as wspr.live answers
        frame = load_nearby(home[0], home[1], radius_km, start, end)
        if len(frame) < NEARBY_KEEP_MAX:
            held["chunks"].append((start, end, frame, time.time()))
        return frame
    return wspr_for


def _run(log, spots, locs, home, power, label, radius_km=lf.DEFAULT_RADIUS_KM, wspr_for=None):
    """Fetches what the comparison needs, with progress shown, and returns lc.compare's tables (or None after saying what went wrong)."""
    saved = frozen_data.result("compare", _power_key(power), round(home[0], 3), round(home[1], 3), float(radius_km))        # an example: made once and saved with it
    if saved is not None:
        return saved
    cw = log[log["mode"] == "CW"]
    start, end = cw["time"].min() - pd.Timedelta(minutes=lc.LOOKBACK_MIN), cw["time"].max() + pd.Timedelta(minutes=lc.WINDOW_PAD_MIN)
    days = _finished_days(sorted({f"{d:%Y%m%d}" for d in pd.date_range(start.floor("D"), end.floor("D"))}))     # today's skimmers listening are in RBN's file after the day ends
    hold = st.empty()           # the box goes when the comparison is done; one that could not finish stays, to say why
    with hold.status("Comparing your log with RBN and WSPR…", expanded=True) as status:
        try:
            if days:
                st.write("Finding the skimmers that were on the band (this reads the day's RBN file; the first time can take a minute)…")
            listening = load_rbn_listening(days, start, end) if days else None
            st.write(f"Fetching the WSPR stations within {lf.radius_text(radius_km)} of {label}, one stretch at a time…")
            result = lc.compare(log, spots, wspr_for or (lambda a, b: load_nearby(home[0], home[1], radius_km, a, b)), listening, locs, home, power)
        except (WsprError, RuntimeError) as exc:
            status.update(label="Could not finish", state="error")
            st.error(str(exc))
            return None
        except (OSError, zipfile.BadZipFile) as exc:          # RBN's site down or slow, or a reply that is not its file: nothing is kept, so a redraw tries again
            status.update(label="Could not finish", state="error")
            st.error(f"RBN's file could not be read just now ({exc.__class__.__name__}), so the comparison is left out. The facts from your log are above; "
                     "reload the page in a few minutes to try again.")
            return None
        status.update(label="Done", state="complete", expanded=False)
    hold.empty()
    return result


def _conditions(log, home, power, label, digest, radius_km=lf.DEFAULT_RADIUS_KM, wspr_for=None):
    """The grid of how open each band looked while you were on the air, kept for this log, power and place. It needs only WSPR, so it works
    on the day of the activation, before RBN has published its file."""
    key = (digest, _power_key(power), round(home[0], 3), round(home[1], 3), float(radius_km))
    held = st.session_state.get("log_conditions")
    if held and held["key"] == key:
        return held["grid"]
    saved = lf.share_attrs(frozen_data.result("conditions_grid", key[1], key[2], key[3], key[4]))      # an example: made once and saved with it (before its attachments were shared)
    if saved is not None:
        st.session_state["log_conditions"] = {"key": key, "grid": saved}
        return saved
    hold = st.empty()           # the box goes when the grid is made; one that could not make it stays, to say why
    with hold.status(f"Looking at how open each band was near {label}…", expanded=True) as status:
        try:
            st.write(f"Fetching the WSPR stations within {lf.radius_text(radius_km)} of you for the hours of the activation…")
            grid = lc.conditions_grid(log, wspr_for or (lambda a, b: load_nearby(home[0], home[1], radius_km, a, b)), home, power, radius_km=radius_km)
        except (WsprError, RuntimeError) as exc:
            status.update(label="Could not work out the band conditions", state="error")
            st.error(str(exc))
            return None
        status.update(label="Band conditions worked out", state="complete", expanded=False)
    hold.empty()
    st.session_state["log_conditions"] = {"key": key, "grid": grid}
    return grid


def _foundations_section(grid, log, home, places):
    """The rules behind the picture, with their numbers: the clock-aligned bins, the exact WSPR window behind each box and how much of it the
    box before shared, how many stations stand behind each box and what it can say, and where your contacts were seen from your station."""
    bin_min = grid.attrs.get("bin_min", lc.CONDITIONS_SLOT_MIN)
    ev = grid.attrs.get("evidence") or {}
    near = lf.radius_text(ev["radius_km"]) if ev.get("radius_km") else "300 miles"
    table = lc.coverage_table(grid)
    st.markdown("**Time bins and WSPR coverage**")
    st.caption(f"Your contacts, the RBN spots and the WSPR are all sorted into the same clock-aligned {bin_min}-minute bins, so a box means the same thing for each. "
               f"A box is judged on the hour of WSPR up to its end, from transmitters within {near} of you, so each box uses part of the same hour as the box before it. "
               "The table gives the exact window and how many of its minutes the box before used too: reports in the shared minutes speak for both boxes. "
               "A box with fewer than "
               f"{lf.SPARSE_MIN_TRANSMITTERS} transmitters or {lf.SPARSE_MIN_RECEIVERS} receivers behind it is marked as having insufficient coverage and says nothing.")
    states = grid["state"].value_counts()
    st.caption("Of the " + f"{len(grid)} boxes: " + ", ".join(f"{n} {name}" for name, n in states.items()) + ".")
    st.dataframe(table, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(table)))
    with st.popover("What the states mean"):
        for name in (lf.EVIDENCE, lf.NO_REPORTS, lf.SPARSE, lf.BELOW, lf.UNAVAILABLE, lf.NOT_APPLICABLE):
            st.markdown(f"**{name}**: {lf.STATE_NOTES[name]}")
    st.markdown("**Where your contacts were**")
    pick = st.radio("Group contacts by", list(lf.REGION_VIEWS.values()), horizontal=True, key="log_contacts_view")
    view = next(k for k, v in lf.REGION_VIEWS.items() if v == pick)
    by_region = lc.contact_direction_table(places, view)
    if by_region.empty:
        st.caption("No contact could be placed.")
    else:
        st.dataframe(by_region, hide_index=True, width="stretch")
    n = by_region.attrs
    if view == "sector":
        st.caption(f"{n['counted']} of the {n['total']} contacts can be placed in one direction: {n['counted'] - n['by_state']} by where the station was (its grid square, park or summit, or its call area when that is far away) and "
                   f"{n['by_state']} by their state, because the whole state lies in that direction from you. {n['between']} are between directions: "
                   "their state spreads over more than one, or they are placed only at the centre of their country, which can be hundreds of km from the station. "
                   + (f"{n['unplaced']} could not be placed at all." if n["unplaced"] else ""))
    else:
        st.caption("The continent comes from the log, or else from the callsign, so every contact counts here even when its place is not known exactly.")


def _clock(df, columns):
    """`df` with the time columns shown as clock times, for a table."""
    return df.assign(**{c: pd.to_datetime(df[c]).dt.strftime("%H:%M:%S") for c in columns if c in df})


def _box_evidence(cells, grid, log, places, spots, locs, home, band, slot, view, dest, min_km, rbn_ok, radius_km):
    """Everything behind one box: what it says, the WSPR window and what stands behind it, and the tables of transmitters, receivers, RBN spots and
    contacts."""
    row = cells[(cells["band"] == band) & (cells["slot"] == pd.Timestamp(slot))]
    if row.empty:
        st.caption("Pick a band and a box above.")
        return
    row = row.iloc[0]
    where = cells.attrs["where"]
    ev = lo.cell_evidence(grid, log, places, spots, locs, lambda a, b: load_nearby(home[0], home[1], radius_km, a, b), home, band, pd.Timestamp(slot), view,
                          dest, cells.attrs["min_km"], rbn_ok)
    start, end = ev["window"]
    b0, b1 = ev["bin"]
    cov = ev["coverage"]
    st.markdown(f"**{band}, {b0:%H:%M}\u2013{b1:%H:%M} UTC.** {row['text']} {lo.rbn_sentence(row['rbn_state'], int(row['rbn_n']), where, row['rbn_why'])}")
    st.caption(f"WSPR window: after {start:%d %b %H:%M} and up to {end:%H:%M} UTC, from transmitters within {lf.radius_text(radius_km)} of you. It shares "
               f"{row['shared_min']:.0f} of its minutes with the box before. Behind it: {cov['reports']} reports from {cov['transmitters']} transmitters, decoded by "
               f"{cov['receivers']} receivers at {cov['sites']} sites. The path in this box is {row['state']}: {lf.STATE_NOTES[row['state']]}")
    tx, rx, rbn, qso = ev["transmitters"], ev["receivers"], ev["rbn"], ev["qsos"]
    _evidence_tables(tx, rx, rbn, qso, row, where, rbn_ok)


def _evidence_tables(tx, rx, rbn, qso, row, where, rbn_ok):
    """The tables behind one window: the WSPR transmitters near you, the receivers in the destination, your RBN spots and your contacts."""
    t1, t2, t3, t4 = st.tabs([f"WSPR transmitters near you ({len(tx)})", f"Receivers there ({len(rx)})", f"Your RBN spots ({len(rbn)})", f"Your contacts ({len(qso)})"])
    with t1:
        st.dataframe(_clock(tx, ["First report", "Last report"]).round({"Km from you": 0}), hide_index=True, width="stretch")
    with t2:
        st.caption("The WSPR stations in the destination, at the distance chosen, that decoded those transmitters in this window." if len(rx)
                   else "No WSPR station in the destination decoded them in this window.")
        st.dataframe(_clock(rx, ["First decode", "Last decode"]), hide_index=True, width="stretch")
    with t3:
        near = int((rbn["In the destination"] == "yes").sum()) if len(rbn) else 0
        st.caption((f"All the spots of you on this band in this box: {len(rbn)}, of which {near} from skimmers in the destination. Most spots are from skimmers near you, which "
                    "is why the shading and rings count only the distant ones.") if len(rbn)
                   else "RBN has no spot of you on this band in this box." if rbn_ok else lo.rbn_sentence(row["rbn_state"], int(row["rbn_n"]), where, row["rbn_why"]))
        st.dataframe(_clock(rbn, ["Time"]), hide_index=True, width="stretch")
    with t4:
        st.dataframe(_clock(qso, ["Time"]), hide_index=True, width="stretch")


def _destination_choices():
    """One list for the destination: all of them, a continent, or a compass direction, as [(key, label)]. A key is 'all', 'continent:EU' or 'sector:NE'."""
    return ([("all", "All destinations")] + [(f"continent:{k}", f"Continent: {v}") for k, v in lf.CONTINENT_NAMES.items() if k != "AN"]
            + [(f"sector:{s}", f"Direction: {lf.sector_label(s)}") for s in lf.SECTORS])


def _busiest_dx_continent(places):
    """The destination to open on: the continent outside North America with the most of your contacts, else all of them."""
    far = places[(places["continent"] != "") & (places["continent"] != "NA")].groupby("continent").size()
    return f"continent:{far.idxmax()}" if len(far) else "all"


LAYOUTS = {"dest": "By destination", "cards": "Band by band", "grid": "Grid"}


def _home_continent(call):
    """The continent your callsign belongs to (NA when it cannot be told), so the DX picture never treats your own continent as a destination."""
    from rbn_data import country_continent, country_location
    try:
        guess = country_location(call)
        return (country_continent(guess[2]) if guess else "") or "NA"
    except Exception:
        return "NA"


def _reach_map(grid, places, home, metric, f_band_default=None, digest=""):
    """A heat map of where nearby WSPR reached on one band, in a box of its own under the openings: the receiving stations that decoded the WSPR transmitters near you (as you chose to read them: what
    was decoded, or what looked strong enough for your power), hotter where a place decoded them in more half hours, with your station and your contacts on that band. It can be
    limited to the half hours you logged a contact on the band, to set the reach beside where you were, and to receivers farther than ground-wave distance."""
    with st.container(border=True):
        st.markdown("#### Heat map: where WSPR from near you was heard")
        st.caption("Where WSPR stations near you were heard during your session · red = often · blue = now and then")
        bands = list(dict.fromkeys(grid["band"]))
        if not bands:
            st.caption("There is no WSPR picture for this log.")
            return
        c1, c2 = st.columns([1, 2])
        band = c1.selectbox("Band", bands, index=bands.index(f_band_default) if f_band_default in bands else 0, key=f"log_reach_band_{digest[:8]}")
        when = c2.radio("When", ["The whole session", "Only the half hours I logged a contact on this band"], horizontal=True, key="log_reach_when")
        far = st.checkbox(f"Leave out receivers within {lo.REGIONAL_MIN_KM} km", value=True, key="log_reach_far",
                          help="Receivers this close can hear you by ground wave and cover the map in heat, so they are left out unless you untick this.")
        mine = places[places["band"] == band]
        slots = None
        if when != "The whole session":
            slots = {pd.Timestamp(t).floor(f"{grid.attrs.get('bin_min', lc.CONDITIONS_SLOT_MIN)}min") for t in mine["time"]}
        points = lc.reach_points(grid, home, band, metric, slots, lo.REGIONAL_MIN_KM if far else 0.0)
        if points.empty:
            st.caption(f"No receiving station decoded WSPR near you on {band} in that time" + (", with the distance set above." if far else "."))
            return
        st.iframe(reach_map(points, mine, home, band).get_root().render(), height=470)
        strong = "" if metric == "heard" else " · only reports strong enough for your power"
        most = int(points["windows"].max())
        st.caption(f"{len(points)} receivers · often = up to {most} half hour{'s' if most != 1 else ''}{strong} · ★ = you · white dots = your {band} contacts · "
                   "blank may = no receiver")


@st.fragment
def _openings_section(grid, log, home, power, mode, zone, radius_km, skimmers, digest, home_cont="NA", spots=None, rbn_ok=False):
    """How you used the openings. The default is *By destination*: one destination at a time (only those with a path in the nearby WSPR, an RBN skimmer or a
    contact get a tab, and the rest are named in a line), shown as a strip of the band you were on above a lane for each band. *Regional* is the last tab: the eight
    compass directions, band by band. Under More options the earlier views remain: *Band by band* (a card for each band you worked, with a lane for each distant
    continent) and *Grid* (a box for each band and time bin, read for one destination). All can be read as what WSPR showed or as an estimate for your station, and all
    are followed by 'look at one box', which shows the evidence behind a bar or box. It is a fragment, so choosing a destination, a band or a time redraws only this section and
    not the whole page; it is drawn once, with the RBN spots when they have been read (`spots`, `rbn_ok`). The sentence for the row of findings is left in session_state
    for the page to read on its next full run."""
    places = _kept(digest, ("places", tuple(home)), lambda: lc.contact_places(log, home))
    names_shown = list(lh.DX_VIEWS.values())
    show = st.segmented_control("Nearby WSPR shows", names_shown, default=names_shown[0], key="log_dx_view",
                                help="What WSPR showed: the stations that decoded WSPR transmitters near you, with nothing assumed about your station. "
                                     "Estimate for my station: the ones whose reports, restated to your power, look strong enough to hear you. This changes what the WSPR bars mean.") or names_shown[0]
    with st.expander("More options"):
        layout = st.radio("View", list(LAYOUTS.values()), horizontal=True, key="log_openings_layout",
                          help="By destination: one destination at a time, with the band you were on above a lane for each band. Band by band: a card for each band you worked, with the "
                               "distant continents WSPR showed a path to, and your contacts, on one time axis. Grid: the earlier view, a box for each band and time bin for one destination.")
        reach = "dx"
        if layout == LAYOUTS["cards"]:
            shown = st.radio("Reach", list(lo.REACH.values()), horizontal=True, key="log_reach",
                             help="DX: the other continents, from the distance set below (3,000 miles by default). Regional: the eight compass directions "
                                  f"from you, for stations from {lo.REGIONAL_MIN_KM} km out to where DX begins, which is where most of a North American activation is worked.")
            reach = next(k for k, v in lo.REACH.items() if v == shown)
        distance = st.selectbox("At least this far away", list(lf.DISTANCE_CHOICES), index=list(lf.DISTANCE_CHOICES).index(lf.DEFAULT_DISTANCE),
                                format_func=lambda k: lf.DISTANCE_CHOICES[k][0], key="log_distance",
                                help="A station nearer than this is not counted as a destination, for the WSPR evidence, your contacts and the RBN skimmers alike.")
    metric_view = next(k for k, v in lh.DX_VIEWS.items() if v == show)
    min_km = lf.DISTANCE_CHOICES[distance][1]
    by_dest, cards = layout == LAYOUTS["dest"], layout == LAYOUTS["cards"]
    pick, focus, current_tab = None, None, None   # the tab chosen in the destination view (a continent code, or "regional") and the band and time its details should open on
    if by_dest:
        base = lo.band_timeline(grid, log, places, None, skimmers, home, min_km, lo.METRIC[metric_view], False, None, "dx", home_cont)
        tabs, _ = lo.destination_views(base)
        options = [v["code"] for v in tabs] + ["regional"]
        names = {v["code"]: f"{v['name']} · {lo.destination_badge(v)}" for v in tabs}
        names["regional"] = "Regional (by direction)"
        pick = st.segmented_control("Destination", options, default=options[0], format_func=names.get, key=f"log_dest_tab_{digest[:8]}_{'_'.join(options)}",
                                    label_visibility="collapsed",
                                    help="Only the destinations that have something to show are listed: a path in the nearby WSPR, an RBN skimmer there that spotted you, or a contact. "
                                         "Regional shows the eight compass directions instead of the other continents.") or options[0]
        view, dest = "continent", (None if pick == "regional" else pick)
        reach = "regional" if pick == "regional" else "dx"
        current_tab = next((v for v in tabs if v["code"] == pick), None)
        focus = current_tab["panels"][0]["focus"] if current_tab and current_tab["panels"] else None
    elif cards:
        lane_codes, lane_names, _, lane_word, _ = lo.lane_set(reach, home_cont)
        options = [("all", f"All {lane_word}s" if lane_word == "continent" else "All directions")] + [(c, lane_names[c][:1].upper() + lane_names[c][1:]) for c in lane_codes]
        choice = st.selectbox("Show", [k for k, _ in options], format_func=dict(options).get, key=f"log_card_dest_{reach}",
                              help="Every destination, or just one. Your own continent is not a DX destination." if reach == "dx" else "Every direction, or just one.")
        view, dest = "continent", (None if choice == "all" else choice)
    else:
        options = _destination_choices()
        default = _busiest_dx_continent(places)
        choice = st.selectbox("Destination", [k for k, _ in options], index=[k for k, _ in options].index(default), format_func=dict(options).get,
                              key=f"log_dest_{digest[:8]}", help="Where to look: a continent, or a compass direction from you (eight sectors of 45 degrees). "
                                                                  "It opens on the continent where you made the most DX contacts.")
        kind, _, code = choice.partition(":")
        view, dest = ("continent" if kind == "continent" else "sector"), (code or None)
    regional = reach == "regional"
    grid_slot, table_slot = st.empty(), st.empty()
    bands = list(dict.fromkeys(grid["band"]))
    slots = sorted(grid["slot"].unique())
    lane_codes, lane_names = lo.lane_set(reach, home_cont)[:2] if (cards or by_dest) else ((), {})
    f_band, f_slot = focus if focus else (None, None)          # open on the band and window of the first line worth a look for this destination, not on the first band of the log
    with st.expander("How to read this, and what it rests on"):
        explain_slot, words_slot = st.empty(), st.empty()
    with st.expander("Details for one band and time: the stations, spots and contacts behind it"):
        cols = st.columns(3 if cards else 2)
        stamps = [pd.Timestamp(t) for t in slots]
        band = cols[0].selectbox("Band", bands, index=bands.index(f_band) if f_band in bands else 0, key=f"log_box_band_{pick or 'x'}")
        slot = cols[1].selectbox("Box (UTC)", slots, index=stamps.index(f_slot) if f_slot in stamps else 0, format_func=lambda t: f"{pd.Timestamp(t):%d %b %H:%M}Z",
                                 key=f"log_box_slot_{pick or 'x'}")
        if cards:
            ev_choice = cols[2].selectbox("Continent" if reach == "dx" else "Direction", ["all"] + list(lane_codes),
                                          format_func=lambda k: "All" if k == "all" else lane_names[k], key=f"log_box_cont_{reach}")
            ev_view, ev_dest = ("continent" if reach == "dx" else "sector"), (None if ev_choice == "all" else ev_choice)
        elif by_dest:
            ev_view, ev_dest = ("sector", None) if regional else ("continent", dest)           # the destination chosen above
        else:
            ev_view, ev_dest = view, dest
        look = st.toggle("Show what is behind this window", key=f"log_look_{pick or 'x'}",
                         help="Off by default: looking up the WSPR window takes a moment each time the band or the time changes, so it is done only when you ask for it.")
        box_slot = st.empty()
    ev_km = lo.REGIONAL_MIN_KM if (regional and (cards or by_dest)) else min_km
    _reach_map(grid, places, home, lo.METRIC[metric_view], f_band_default=(focus[0] if focus else None), digest=digest)

    def draw(spots, rbn_ok):
        metric = lo.METRIC[metric_view]
        headline = ""
        if by_dest and not regional:
            timeline = lo.band_timeline(grid, log, places, spots, skimmers, home, min_km, metric, rbn_ok, None, "dx", home_cont)
            tabs, empty = lo.destination_views(timeline)
            current = next((v for v in tabs if v["code"] == pick), None)
            if current is None:
                grid_slot.caption("Nothing to show for this destination.")
            else:
                note = lo.inside_limit_note(places, home_cont, min_km)
                extra = [v["name"] for v in tabs if v["code"] not in options]
                if extra:                          # a destination only the RBN spots found: it has no tab, so it is said here
                    note = (note + " " if note else "") + f"RBN skimmers in {', '.join(extra)} spotted you, though the nearby WSPR showed no path and you logged no contact there."
                grid_slot.html(lh.CSS + lh.destination_html(current, timeline, _lane_colours(), empty, note, (band, pd.Timestamp(slot))))
                first = current["panels"][0]["short"][0] if current["panels"] and current["panels"][0]["short"] else None
                headline = f"{first[0]} to {current['name']}: {first[1]}" if first else ""      # the findings row's short form; the openings keep the full sentence
            table_slot.empty()
            explain_slot.html(lh.CSS + lh.band_cards_explain_html(timeline, grid))
            words_slot.empty()
        elif cards or (by_dest and regional):
            timeline = lo.band_timeline(grid, log, places, spots, skimmers, home, min_km, metric, rbn_ok, dest, reach, home_cont)
            grid_slot.html(lh.CSS + lh.with_id(lh.band_cards_html(timeline, zone), "sec-openings"))
            table_slot.empty()
            explain_slot.html(lh.CSS + lh.band_cards_explain_html(timeline, grid))
            words_slot.empty()
            headline = timeline["headline"]
        else:
            cells = lo.opening_cells(grid, log, places, spots, skimmers, home, view, dest, min_km, metric, rbn_ok)
            grid_slot.html(lh.CSS + lh.with_id(lh.openings_html(cells, grid, zone, metric_view), "sec-openings"))
            with table_slot.container():
                table = lo.openings_table(cells)
                if len(table):
                    st.dataframe(table, hide_index=True, width="stretch", height=min(300, 38 + 35 * len(table)))
                rbn = lo.rbn_line(cells)
                if rbn:
                    st.caption(rbn)
            explain_slot.html(lh.CSS + lh.openings_explain_html(cells, grid, metric_view))
            lines = lo.openings_summary(cells)
            words_slot.markdown("**In words**\n\n" + "\n".join(f"- {line}" for line in lines) if lines else "")
            headline = lo.openings_headline(cells)
        if look:                                   # the WSPR window behind a box is fetched only when asked for, so changing the band or the time stays quick
            evidence = lo.opening_cells(grid, log, places, spots, skimmers, home, ev_view, ev_dest, ev_km, metric, rbn_ok)
            with box_slot.container():
                _box_evidence(evidence, grid, log, places, spots, skimmers, home, band, slot, ev_view, ev_dest, ev_km, rbn_ok, radius_km)
        else:
            box_slot.empty()
        return headline

    st.session_state["log_openings_headline"] = draw(spots, rbn_ok) or ""
    with st.expander("Another view: the percent of stations that could have heard you"):
        st.html(lh.CSS + lh.conditions_html(grid, lc.conditions_notes(grid), power, mode, zone))
    with st.expander("What each box rests on: the time bins, the WSPR behind them and where your contacts were"):
        _foundations_section(grid, log, home, places)


def _busiest_dx_band(log, bands):
    """The band with the most contacts outside North America, else the first."""
    dx = log[lc.dx_contacts_mask(log)].groupby("band").size()
    return int(bands.index(dx.idxmax())) if len(dx) and dx.idxmax() in bands else 0


def _default_band(bands, regions):
    """The index of the band to open on: the one with the most DX contacts, else the first."""
    dx = regions[~regions["region"].isin(lh.NEAR_REGIONS)].groupby("band")["contacts"].sum()
    return int(bands.index(dx.idxmax())) if len(dx) and dx.max() > 0 and dx.idxmax() in bands else 0


def _places_for(rows, digest, skimmers, grids=None, dx_places=None, ref_grids=None):
    """Where the stations on one band were, looked up only for the ones not looked up before. Kept for this log, so each station is
    only looked up once however often you change band."""
    saved = st.session_state.get("log_places")
    if not saved or saved["digest"] != digest:
        saved = {"digest": digest, "places": pd.DataFrame(columns=["lat", "lon", "source", "level", "grid"]), "tried": set()}
    todo = [r for r in rows if r[0] not in saved["tried"]]
    if todo:
        bar = st.progress(0.0, text="Looking up where your contacts were…")
        tick = st.session_state.get("log_load_tick")         # the loading panel at the top, while the page is first worked out

        def progress(done, total):
            bar.progress(done / total, text=f"Looked up {done} of {total}…")
            if tick:
                tick(f"{done:,} / {total:,} looked up")
        found = load_contact_places(todo, skimmers, progress=progress, grids=grids, dx_places=dx_places, ref_grids=ref_grids)
        bar.empty()
        if len(found):
            saved["places"] = pd.concat([saved["places"], found]) if len(saved["places"]) else found
        saved["tried"] |= {r[0] for r in todo}
    st.session_state["log_places"] = saved
    return saved["places"]


def _prefetch_places(log, skimmers, digest):
    """Starts looking up where the stations of every band were, in the background and busiest band first, as soon as a log is loaded, so the
    contact map of each band is ready when you click it. The answers are saved by the lookup itself; nothing here touches the page."""
    if st.session_state.get("log_prefetch") == digest:
        return
    st.session_state["log_prefetch"] = digest
    saved = frozen_data.lookup("places")                   # an example: where every station was is saved with it, so nothing is looked up
    if saved is not None:
        st.session_state["log_places"] = {"digest": digest, "places": saved, "tried": set(log["call"])}
        return
    jobs = [list(log[log["band"] == band].drop_duplicates("call")[["call", "state", "country"]].itertuples(index=False, name=None))
            for band in log["band"].value_counts().index]

    grids, dx_places, ref_grids = _log_grids(log), log.attrs.get("call_places"), _ref_grids(log)

    def run():
        for rows in jobs:
            try:
                load_contact_places(rows, skimmers, workers=4, grids=grids, dx_places=dx_places, ref_grids=ref_grids)
            except Exception:
                pass
    threading.Thread(target=run, daemon=True, name="log-places").start()


def _view_points(home, spots, worked, locs):
    """The points both maps are framed on, so they show the same area."""
    points = []
    for spotter in spots["spotter"].unique():
        loc = skimmer_location(spotter, locs)
        if loc:
            points.append(great_circle(home, loc)[-1])
    for lat, lon in zip(worked["lat"], worked["lon"]):
        points.append(great_circle(home, (float(lat), float(lon)))[-1])
    return points


@st.fragment
def _maps_section(log, result, spots, locs, home, label, who, tiles, units, digest, spots_url=None):
    """Two maps of one band, side by side and framed alike: the skimmers that reported you in the half hours with your logged CW contacts on it, and the stations you worked. They open on the
    band with the most DX; placing that band's stations takes a few seconds the first time, and each band is only looked up once. It is a fragment, so choosing another
    band redraws only the maps (not the whole page), and a band that has been drawn is kept, so going back to it is instant."""
    has_cw = bool((log["mode"] == "CW").any())
    st.markdown(f"#### {MAPS_HEADING if has_cw else MAPS_HEADING_NO_CW}")
    if spots_url and has_cw:
        st.link_button("Open this activation on the My spots map", spots_url, icon=":material/open_in_new:",
                       help="Opens My spots in a new tab, on the day of this log and the hours of this session, with your callsign and RBN spots loaded.")
    note = ("" if has_cw else "No CW in this log → no skimmer map. ") + (f"{callbook.ATTRIBUTION}." if log.attrs.get("call_places") else "")
    if note:
        st.caption(note)
    if result is not None:
        shown = set(result["bands"]["band"])
        bands = [b for b in lc.bands_top_down(log) if b in shown] or lc.bands_top_down(log)
        extra = set(lreach.heard_in_session(log, spots)["band"]) - set(bands) if has_cw else set()      # a band you called CQ on and worked nobody: where RBN heard you, beside an empty map
        bands = sorted(set(bands) | extra, key=lc._rank, reverse=True)
        first = _default_band(bands, result["regions"])
    else:                       # no RBN to compare with: the stations you worked are still mapped, for every band of the log
        bands = lc.bands_top_down(log)
        first = _busiest_dx_band(log, bands)
    c1, c2 = st.columns([3, 2])
    pick = c1.radio("Band", bands, index=first, horizontal=True, key="log_map_band_" + "_".join(bands), label_visibility="collapsed")
    cw_only = c2.checkbox("CW contacts only", value=has_cw and result is not None, key="log_map_cw",
                          help="RBN is compared with your CW contacts, so these are the ones to hold against the left map. Untick to see every contact.") if has_cw else False
    key = (digest, pick, bool(cw_only), tiles, units, len(spots), result is not None)
    kept = st.session_state.get("log_map_cache")
    if not kept or kept["digest"] != digest:
        kept = {"digest": digest, "maps": {}}
        st.session_state["log_map_cache"] = kept
    drawn = kept["maps"].get(key)
    if drawn is None:
        mine = log[log["band"] == pick]
        shown_log = mine[mine["mode"] == "CW"] if cw_only else mine
        rows = list(shown_log.drop_duplicates("call")[["call", "state", "country"]].itertuples(index=False, name=None))
        places = _places_for(rows, digest, locs, _log_grids(log), log.attrs.get("call_places"), _ref_grids(log))
        worked = lc.where_worked(shown_log, places)
        worked = worked.assign(bands_worked=worked["call"].map(log.groupby("call")["band"].nunique()))
        heard = lreach.heard_in_session(log, spots, pick)                 # every spot on this band during the outing: where you were heard, beside who you worked
        n_heard = lreach.reporter_count(heard)
        view = _view_points(home, heard, worked, locs)
        missing = shown_log["call"].nunique() - worked["call"].nunique()
        drawn = {
            "left": (build_map(heard, locs, home, label, who, False, tiles, units, None, title=f"{who} \u00b7 RBN heard you on {pick}", view=view, show_legend=False).get_root().render()
                     if has_cw else ""),
            "right": build_map(spots.iloc[0:0], locs, home, label, who, False, tiles, units, None, title=f"{who} \u00b7 worked on {pick}",
                               contacts=worked if len(worked) else None, show_spots=False, contact_paths=False, view=view, show_legend=False).get_root().render(),
            "left_caption": (f"{n_heard} skimmer{'s' if n_heard != 1 else ''} · {len(heard)} spot{'s' if len(heard) != 1 else ''} · {pick} · this session · dot = best SNR"
                             if len(heard) else (f"No skimmer heard you on {pick} this session." if result is not None else
                                                 "No RBN spots → no skimmer map. The stations you worked are on the right.")),
            "right_caption": (f"{worked['call'].nunique()} station{'s' if worked['call'].nunique() != 1 else ''}" + (f" · {missing} not placed" if missing else "")
                              + (f" · {int((shown_log['mode'] != 'CW').sum())} in other modes (not compared with RBN)" if has_cw and (shown_log["mode"] != "CW").any() else "")
                              + " · colour = report received · black ring = 2+ bands · click one for its contacts"),
        }
        if mine.empty:
            drawn["right_caption"] = f"No contacts on {pick}."
        elif shown_log.empty:            # e.g. a band worked only in SSB, with CW contacts only ticked: say why the map is empty and how to see the contacts
            drawn["right_caption"] = (f"There are no CW contacts on {pick}, only {len(mine)} in other modes, which are not compared with RBN. "
                                      "Untick **CW contacts only** to see them.")
        kept["maps"][key] = drawn
    if not has_cw:                   # no skimmer map for a log with no CW: the stations worked, once, at full width
        st.markdown(f"**{WORKED_TITLE.format(band=pick)}**")
        st.iframe(drawn["right"], height=520)
        st.caption(drawn["right_caption"])
        return
    left, right = st.columns(2)      # a one line title above each map and the notes below them, so the two maps start level
    left.markdown(f"**{HEARD_TITLE.format(band=pick)}**")
    right.markdown(f"**{WORKED_TITLE.format(band=pick)}**")
    left.iframe(drawn["left"], height=520)
    right.iframe(drawn["right"], height=520)
    left.caption(drawn["left_caption"])
    right.caption(drawn["right_caption"])


RUN_COLOUR, SP_COLOUR, SKIM_COLOUR = "#1f77b4", "#ff7f0e", "#2ca02c"


def _contest_chart(log, heard):
    """QSOs per 5 minutes, run (calling CQ) and S&P (hunting) stacked, and the skimmers that heard you around each bar on its own scale on the right.
    A log without run marks (a QRZ or LoTW export: only N1MM-style loggers write them) gets one colour of bars, not every contact called S&P."""
    import altair as alt
    table = kc.run_table(log, heard)
    if table.empty:
        return
    marked = kc.has_run_marks(log)
    table["end"] = table["slot"] + pd.Timedelta(minutes=kc.BIN_MIN - 0.6)
    table["label"] = table["slot"].dt.strftime("%H:%M") + " UTC"
    bars = table.melt(id_vars=["slot", "end", "label", "skimmers"], value_vars=["run", "sp"], var_name="kind", value_name="qsos")
    bars["kind"] = bars["kind"].map({"run": "run", "sp": "S&P"} if marked else {"run": "QSOs", "sp": "QSOs"})
    x = alt.X("slot:T", axis=alt.Axis(format="%H:%M", title=None))
    stack = alt.Chart(bars).mark_bar(strokeWidth=0).encode(
        x=x, x2="end:T", y=alt.Y("sum(qsos):Q", title="QSOs / 5 min", stack="zero"),
        color=alt.Color("kind:N", scale=alt.Scale(domain=["run", "S&P", "QSOs"], range=[RUN_COLOUR, SP_COLOUR, RUN_COLOUR]), legend=None),
        order=alt.Order("kind:N", sort="descending"),
        tooltip=[alt.Tooltip("label:N", title="From"), alt.Tooltip("kind:N", title=""), alt.Tooltip("qsos:Q", title="QSOs")])
    line = alt.Chart(table.assign(mid=table["slot"] + pd.Timedelta(minutes=kc.BIN_MIN / 2))).mark_line(
        color=SKIM_COLOUR, strokeWidth=2.2, point=alt.OverlayMarkDef(color=SKIM_COLOUR, size=26)).encode(
        x=alt.X("mid:T"), y=alt.Y("skimmers:Q", title="skimmers (±5 min)", axis=alt.Axis(titleColor=SKIM_COLOUR, labelColor=SKIM_COLOUR, orient="right")),
        tooltip=[alt.Tooltip("label:N", title="Around"), alt.Tooltip("skimmers:Q", title="Skimmers hearing your CQ")])
    chart = alt.layer(stack, line).resolve_scale(y="independent").properties(height=230)
    key = (f'<span style="color:{RUN_COLOUR}">■</span> run &nbsp; <span style="color:{SP_COLOUR}">■</span> S&amp;P' if marked
           else f'<span style="color:{RUN_COLOUR}">■</span> QSOs · no run / S&amp;P marks in this log (N1MM writes them)')
    st.html(f'<div style="font-size:.85rem;opacity:.85">{key} &nbsp; <span style="color:{SKIM_COLOUR}">━</span> skimmers hearing your CQ (±5 min)</div>')
    st.altair_chart(chart, width="stretch")
    freqs = kc.run_frequencies(log)
    if freqs:
        st.caption("CQ " + " → ".join(f"{f / 1000:.4f} ({a:%H:%M}–{b:%H:%M})" for a, b, f in freqs) + " · RBN only hears you calling CQ → hunting = a dip")


def _cell(v, fmt="{}"):
    return "—" if v is None or (isinstance(v, float) and pd.isna(v)) else fmt.format(v)


def _class_rows_html(rows):
    """One class: its top 5 and you, with what RBN heard from each."""
    head = "".join(f'<th style="text-align:{a};padding:5px 8px;opacity:.7;font-weight:600">{h}</th>'
                   for h, a in (("#", "right"), ("Call", "left"), ("QSOs", "right"), ("Score", "right"), ("Skimmers", "right"), ("EU", "right"),
                                ("NA", "right"), ("wpm", "right"), ("Louder than you", "left")))
    body = []
    for r in rows:
        if r["you"] and r is rows[-1] and len(rows) > kc.TOP_N:
            body.append('<tr><td colspan="9" style="text-align:center;opacity:.5;padding:0">⋯</td></tr>')
        if r["you"]:
            louder = "—"
        elif r["louder"] is None:
            louder = f'<span style="opacity:.6">too few shared ({r["shared"]})</span>' if r["skimmers"] else '<span style="opacity:.6">not on RBN</span>'
        else:
            louder = ("≈ same" if abs(r["louder"]) < 1 else f'{r["louder"]:+.0f} dB') + f' <span style="opacity:.6">({r["shared"]} sk)</span>'
        tag = "".join(f' <span style="font-size:.72rem;opacity:.75;border:1px solid rgba(128,128,128,.5);border-radius:4px;padding:0 3px">{x}</span>'
                      for x in (r.get("op_mode") or "", "remote" if r.get("remote") else "") if x)
        style = "background:rgba(31,119,180,.16);font-weight:600" if r["you"] else ""
        cells = (str(r["rank"]), _html_escape(r["call"]) + (" (you)" if r["you"] else "") + tag, _cell(r["qsos"]), _cell(r["score"], "{:,}"), str(r["skimmers"]),
                 str(r["by_cont"].get("EU", 0)), str(r["by_cont"].get("NA", 0)), _cell(r["wpm"], "{:.0f}"), louder)
        body.append(f'<tr style="{style};border-top:1px solid rgba(128,128,128,.2)">' + "".join(
            f'<td style="padding:6px 8px;text-align:{"left" if i in (1, 8) else "right"}">{c}</td>' for i, c in enumerate(cells)) + "</tr>")
    return f'<table style="width:100%;border-collapse:collapse;font-size:.92rem"><tr>{head}</tr>{"".join(body)}</table>'


# The contest parts' reads of 3830scores.com and of RBN for the other stations, asked of frozen_data first like the lookups above, so a contest
# example opens with what those pages said when it was made (and the same every time). A real log, or another 3830 link pasted into an example, reads them live.
def _3830_list(arg):
    saved = frozen_data.lookup("3830_list", arg)
    return saved if saved is not None else load_3830_list(arg)


def _3830_scores(url):
    saved = frozen_data.lookup("3830_scores", url)
    return saved if saved is not None else load_3830(url)


def _3830_call(station):
    saved = frozen_data.lookup("3830_call", station)
    return saved if saved is not None else load_3830_call(station)


def _field_spots(days, calls, start, end):
    """The other stations' CQ spots (rbn_field_spots); an example keeps them for its stations, cut here to the stretch asked for."""
    saved = frozen_data.lookup("field_spots", calls)
    if saved is not None:
        return saved[(saved["time"] >= pd.Timestamp(start)) & (saved["time"] <= pd.Timestamp(end))].reset_index(drop=True)
    return rbn_field_spots(days, calls, start, end)


def _html_escape(s):
    import html
    return html.escape(str(s))


HOUR_COLOURS = ["#e6a117", "#6f8cff", "#20b2aa", "#c77dff"]


def _history_table_html(hist):
    """Every contest the call posted on 3830: sessions, since, best, the median of the last 12 months, the last score."""
    now = pd.Timestamp.now()
    head = "".join(f'<th style="text-align:{a};padding:5px 8px;opacity:.7;font-weight:600">{h}</th>'
                   for h, a in (("Contest", "left"), ("Sessions", "right"), ("Since", "right"), ("Best", "right"), ("Median 12 mo", "right"), ("Last", "right")))
    body = []
    for name, d in sorted(hist.groupby("contest"), key=lambda kv: -len(kv[1])):
        recent = d[d["date"] > now - pd.Timedelta(days=365)]
        last = d.iloc[-1]
        cells = (_html_escape(name), str(len(d)), str(int(d["year"].min())), f"{int(d['score'].max()):,}",
                 f"{int(recent['score'].median()):,}" if len(recent) else "—", f"{int(last['score']):,} <span style=\"opacity:.6\">{_html_escape(last['label'])} {last['year']}</span>")
        body.append('<tr style="border-top:1px solid rgba(128,128,128,.2)">' + "".join(
            f'<td style="padding:5px 8px;text-align:{"left" if i == 0 else "right"}">{c}</td>' for i, c in enumerate(cells)) + "</tr>")
    return f'<table style="width:100%;border-collapse:collapse;font-size:.9rem"><tr>{head}</tr>{"".join(body)}</table>'


def _history_places(rows):
    """Your place in your class in each of these history rows' sessions (one 3830 score page each; a settled session is read once and kept),
    as columns rank, entries and class beside the rows. A page that cannot be read leaves that session's place empty."""
    from concurrent.futures import ThreadPoolExecutor
    jobs = [(i, r["arg"], kc.history_station(r["call_used"]), kc.settled(r)) for i, r in rows.iterrows() if r["arg"]]
    found = {}
    for i, arg, station, _ in jobs:                                     # an example keeps its places: read here, as worker threads cannot see which example is open
        saved = frozen_data.lookup("3830_place", arg, station)
        if saved is not None:
            found[i] = saved or None
    jobs = [j for j in jobs if j[0] not in found]
    bar = st.progress(0.0, text="Reading your place in each session on 3830…") if len(jobs) > 3 else None

    def one(job):
        i, arg, station, final = job
        try:
            return i, place_3830(arg, station, final)
        except Exception:
            return i, None
    with ThreadPoolExecutor(max_workers=3) as pool:                     # a few at a time, to go easy on the site
        for n, (i, got) in enumerate(pool.map(one, jobs), 1):
            found[i] = got
            if bar:
                bar.progress(n / len(jobs), text=f"Reading your place in each session on 3830… {n} of {len(jobs)}")
    if bar:
        bar.empty()
    return rows.assign(rank=[(found.get(i) or {}).get("rank") for i in rows.index], entries=[(found.get(i) or {}).get("entries") for i in rows.index],
                       **{"class": [(found.get(i) or {}).get("class") for i in rows.index]})


def _place_text(row):
    """A place in class as the history caption gives it: "#11 of 189 = top 6%"."""
    return f"#{int(row['rank'])} of {int(row['entries'])} = top {row['rank'] / row['entries'] * 100:.0f}%"


def _contest_history(log, call, contest):
    """Your claimed scores on 3830 for this contest over time (one line for each session hour), with the session of this log marked, a line on
    the best, the last 12 months against the 12 before and where this one stands; and every contest you posted, in a box."""
    import altair as alt
    st.markdown("##### Your history · 3830")
    station = max(str(call or "").upper().split("/"), key=len)          # K5OHY/P → K5OHY: 3830 lists the call itself
    try:
        with st.spinner("Reading your scores on 3830…"):
            hist = kc.parse_3830_call(_3830_call(station))
    except Exception as exc:
        st.caption(f"3830scores.com could not be read just now ({exc.__class__.__name__}) → no history")
        return
    if hist.empty:
        st.caption(f"No scores posted on 3830 for {station}")
        return
    s = kc.history_summary(hist, contest, log)
    if s is None:
        st.caption(f"No {contest} scores posted on 3830 for {station}")
    else:
        parts = [f"**{contest}:** {s['sessions']} session{'s' if s['sessions'] != 1 else ''} since {s['since']}", f"best {s['best']:,} ({s['best_session']})"]
        if s["median"] is not None:
            trend = ""
            if s["median_before"]:
                trend = f" {'↑' if s['median'] > s['median_before'] else '↓' if s['median'] < s['median_before'] else '='} from {s['median_before']:,}"
            parts.append(f"last 12 months: median {s['median']:,}{trend}")
        if s["this"]:
            parts.append(f"this one {s['this']['score']:,} = your #{s['this']['place']} of {s['sessions']}")
        st.markdown(" · ".join(parts))
        placed = _history_places(hist[hist["contest"] == contest])
        p = kc.place_summary(placed)
        if p:
            b = p["best"]
            line = [f"**Place in class:** best #{b['rank']} of {b['entries']} {b['class']} ({b['label']})"]
            if p["top_median"] is not None:
                line.append(f"last 12 months: typically top {p['top_median']:.0f}%")
            if s["this"]:
                mine = placed.loc[s["this"]["index"]]
                if pd.notna(mine["rank"]):
                    line.append(f"this one #{int(mine['rank'])} of {int(mine['entries'])} (top {mine['rank'] / mine['entries'] * 100:.0f}%)")
            st.markdown(" · ".join(line))
        d = placed[placed["date"].notna()].copy()
        if len(d) >= 2:
            d["hour"] = d["label"].str.extract(r"^(\d{4}Z)", expand=False).fillna(contest)
            d["this"] = [bool(s["this"]) and i == s["this"]["index"] for i in d.index]
            hours = sorted(d["hour"].unique())
            colour = alt.Color("hour:N", title=None, scale=alt.Scale(domain=hours, range=HOUR_COLOURS[:len(hours)] or ["#e6a117"]),
                               legend=alt.Legend(orient="top-left") if len(hours) > 1 else None)
            tip = [alt.Tooltip("session:N", title="Session"), alt.Tooltip("year:Q", title="Year", format="d"), alt.Tooltip("score:Q", title="Score", format=","),
                   alt.Tooltip("power:N", title="Power"), alt.Tooltip("call_used:N", title="Call")]
            base = alt.Chart(d).encode(x=alt.X("date:T", title=None), y=alt.Y("score:Q", title="claimed score"), color=colour, tooltip=tip)
            layers = [base.mark_line(strokeWidth=1.3, opacity=0.8), base.mark_circle(size=34, opacity=1)]
            if d["this"].any():
                layers.append(alt.Chart(d[d["this"]]).mark_point(size=260, shape="circle", filled=False, strokeWidth=2.5, color="#ffffff").encode(
                    x="date:T", y="score:Q", tooltip=tip))
            st.altair_chart(alt.layer(*layers).properties(height=230), width="stretch")
            ranked = d.dropna(subset=["rank"]).copy()
            if len(ranked) >= 2:              # the place in class as the share of the class ahead of you: 'top 6%' is #11 of 173; best at the top
                ranked["top"] = (ranked["rank"] / ranked["entries"] * 100).round(1)
                ranked["place"] = ["#" + f"{int(r)} of {int(n)} {c}" for r, n, c in zip(ranked["rank"], ranked["entries"], ranked["class"])]
                ptip = [alt.Tooltip("session:N", title="Session"), alt.Tooltip("year:Q", title="Year", format="d"), alt.Tooltip("place:N", title="Place"),
                        alt.Tooltip("top:Q", title="Top %")]
                pbase = alt.Chart(ranked).encode(x=alt.X("date:T", title=None), y=alt.Y("top:Q", title="top % of class", scale=alt.Scale(reverse=True, zero=True)),
                                                 color=alt.Color("hour:N", scale=alt.Scale(domain=hours, range=HOUR_COLOURS[:len(hours)] or ["#e6a117"]), legend=None),
                                                 tooltip=ptip)
                players = [pbase.mark_line(strokeWidth=1.3, opacity=0.8), pbase.mark_circle(size=34, opacity=1)]
                if ranked["this"].any():
                    players.append(alt.Chart(ranked[ranked["this"]]).mark_point(size=260, shape="circle", filled=False, strokeWidth=2.5, color="#ffffff").encode(
                        x="date:T", y="top:Q", tooltip=ptip))
                st.altair_chart(alt.layer(*players).properties(height=170), width="stretch")
            here = placed.loc[s["this"]["index"]] if s["this"] else None
            example = (f" ({_place_text(here)})" if here is not None and pd.notna(here["rank"]) else "")
            st.caption(f"Claimed scores and places as posted on 3830 · place = top % of your class{example}" + (" · ○ = this log" if d["this"].any() else ""))
    with st.expander(f"All your 3830 scores · {len(hist)} in {hist['contest'].nunique()} contests"):
        st.html(_history_table_html(hist))
        st.caption(f"[3830 search for {station} ↗](https://www.3830scores.com/) · the site's Search box · scores as claimed, before any log checking")


def _find_3830(log):
    """This log's session on 3830scores.com, from its contest's list of sessions: (the session, None), or (None, why not)."""
    name = kc.contest_name(log)
    arg = kc.LISTS_3830.get(name)
    if not arg:
        return None, f"3830 lookup not set up for {name}"
    try:
        with st.spinner("Finding your session on 3830…"):
            found = kc.find_edition(kc.parse_3830_list(_3830_list(arg)), log)
    except Exception as exc:                      # no connection, a timeout, the site down
        return None, f"3830scores.com could not be read just now ({exc.__class__.__name__})"
    return (found, None) if found else (None, f"No {name} session on 3830 for {log['time'].min():%d %b %Y %H:%M}Z")


def _contest_compare(log, call, heard, days, digest):
    """Your class against the top 5 of each power class, from the 3830 claimed scores you link, with what RBN heard from each station."""
    st.markdown("##### Your class vs the top 5 · 3830 + RBN")
    link = st.text_input("3830 scores link for this contest", key=f"log_3830_{digest[:10]}",
                         placeholder="found by the log's date and hour · paste a 3830 scores link to use another",
                         help="The page looks up your session on 3830scores.com by the log's contest, date and hour. If it picks the wrong one, or cannot "
                              "find it, open your contest on 3830scores.com and paste the link of its scores page (the one listing every score).")
    found = None
    if link:
        url = scores_3830_url(link)
        if url is None:
            st.warning("That is not a 3830scores.com scores link (editionscores.php?arg=… or currecscores.php?arg=…).")
            return
    else:
        found, why = _find_3830(log)
        if found is None:
            st.caption(f"{why} → paste the 3830 link: your place in your class, and the top 5 HP · LP · QRP beside what RBN heard from each")
            return
        url = f"https://www.3830scores.com/editionscores.php?arg={found['arg']}"
    try:
        with st.spinner("Reading the 3830 scores…"):
            parsed = kc.parse_3830(_3830_scores(url))
    except Exception as exc:                      # no connection, a timeout, the site down
        st.warning(f"3830scores.com could not be read just now ({exc.__class__.__name__}). Try again in a few minutes.")
        return
    classes = parsed["classes"]
    if not classes:
        if found:
            st.caption(f"3830 has no scores for {found['label']} yet → try again later, or paste the link")
        else:
            st.warning("No scores found on that page.")
        return
    mine, me = kc.find_entry(classes, call)
    names = kc.sibling_classes(classes, mine)
    where = f"#{me['rank']} of {len(classes[mine])} · {mine}" if me is not None else f"{call} not on this list"
    st.caption(f"{parsed['title']} · {where} · [3830 list ↗]({url})" + (" · found by date + hour" if found else ""))
    calls = sorted({s for n in names for s in classes[n]["station"]} - {call})          # everyone in these classes: the top 5, and the whole class for the signal line
    start, end = log["time"].min().floor("min"), log["time"].max().ceil("min") + pd.Timedelta(minutes=1)
    try:
        with st.spinner("Reading RBN for the top stations (the first time a day can take a minute)…"):
            field = _field_spots(tuple(days), tuple(calls), start, end)
    except RuntimeError as exc:                    # RBN posts each day's file just after 00:00Z: today's is not out yet
        if "no data file" not in str(exc):
            raise
        st.caption("Top stations' RBN numbers → once RBN posts today's file (just after 00:00Z) · your own spots = the live collector")
        field = None
    except Exception as exc:
        st.warning(f"RBN's file could not be read just now ({exc.__class__.__name__}), so the top stations' RBN numbers are left out.")
        field = None
    mine_spots = heard[(heard["time"] >= start) & (heard["time"] <= end)] if heard is not None and len(heard) else heard
    labels = {n: f"{n} · {len(classes[n])}" + (" ← you" if n == mine else "") for n in names}
    pick = st.segmented_control("Class", names, default=mine if mine in names else names[0], format_func=labels.get, key=f"log_3830_class_{digest[:10]}",
                                label_visibility="collapsed") or (mine if mine in names else names[0])
    rows = kc.class_table(classes[pick], field, mine_spots, me if pick == mine else None)
    sig = kc.class_signal(classes[pick], field, mine_spots, me if pick == mine else None)
    if sig and sig["compared"]:
        mid = "≈ same as you" if abs(sig["middle"]) < 1 else f"{abs(sig['middle']):.1f} dB {'louder' if sig['middle'] > 0 else 'weaker'} than you"
        st.markdown(f"**Your signal vs {pick}:** {sig['compared']} stations at shared skimmers → **{sig['louder']} louder · {sig['even']} ≈ same · "
                    f"{sig['weaker']} weaker** than you · the middle one: {mid}")
        st.caption(f"{sig['on_rbn']} of {sig['entries']} in the class heard calling CQ on RBN · ≥ {kc.MIN_SHARED} shared skimmers to compare")
    elif sig is not None:
        st.caption(f"Your signal vs {pick}: too few stations share ≥ {kc.MIN_SHARED} skimmers with you to compare")
    st.html(_class_rows_html(rows))
    notes = ["dB = same skimmer, band, 5 min · ≥ 5 shared skimmers · station + location: most skimmers are in E US and Europe"]
    if all(not r["skimmers"] for r in rows if not r["you"]):
        notes.insert(0, "Not on RBN in these hours → mostly hunting, RBN says little")
    if pick == mine:
        gap = kc.biggest_gap(rows)
        if gap:
            c, you, mid = gap
            st.info(f"🌍 Your gap is {kc.CONTINENTS[c]}: {you} skimmers there vs ~{mid:.0f} for the top {kc.TOP_N} of your class", icon=None)
    st.caption(" · ".join(notes))
    if me is None:
        return None
    mine_sig = sig if pick == mine else kc.class_signal(classes[mine], field, mine_spots, me)
    return {"standing": {"rank": int(me["rank"]), "entries": len(classes[mine]), "class": mine}, "signal": mine_sig}


YEAR_COLOURS = ["#F26B2A", "#5B8CFF", "#2FBF8A", "#B07CFF", "#E8C547", "#3FC1C9", "#FF6FA8"]      # this edition orange, the last blue, then a colour of its own each


COUNTS_FRESH_S = 600     # counts that reach into the last two days (the collector, or RBN's file just posted) are counted again after this long


def _remembered(kind, key, plan, make):
    """Counts already made in this visit for these arguments (switching band or day and back is instant), else make() and keep them. Counts of
    a contest whose stretch ended more than two days ago never change; newer ones are kept COUNTS_FRESH_S."""
    mem = st.session_state.setdefault("_contest_counts", {})
    hit = mem.get((kind, key))
    if hit and (hit[1] or time.time() - hit[2] < COUNTS_FRESH_S):
        return hit[0]
    out = make()
    end = pd.Timestamp(kc.edition_base(plan["this"])) + plan["rel"][1]
    mem[(kind, key)] = (out, end < pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(hours=48), time.time())
    return out


def _band_counts(plan, home, radius_km):
    """kc.count_editions for the page: an example keeps them; else WSPR is read for each edition, with a bar."""
    key = kc.band_key(plan, home, radius_km)
    saved = frozen_data.lookup("band_years", *key)
    if saved is not None:
        return saved

    def make():
        bar = st.progress(0.0, text=f"Reading WSPR near you on {plan['band']} for each {'week' if plan['weekly'] else 'year'}…")
        out = kc.count_editions(plan, home, radius_km, load_nearby_band, kc.receiver_continent,
                                lambda i, n: bar.progress(i / n, text=f"Reading WSPR near you on {plan['band']} for each {'week' if plan['weekly'] else 'year'}… {i} of {n}"))
        bar.empty()
        return out
    return _remembered("band_years", key, plan, make)


def _band_chart(rows, home, rel, step, base, stretches):
    """Receivers on your own continent per step, a line for each edition kept (this one orange and thick), with your time on the air shaded."""
    import altair as alt
    kept = [r for r in rows if not r["left_out"]]
    data = []
    for i, r in enumerate(kept):
        for j, cell in enumerate(r["steps"]):
            data.append({"t": base + rel[0] + pd.Timedelta(minutes=step * j + step / 2), "n": cell.get(home, 0), "edition": r["label"], "z": len(kept) - i})
    frame = pd.DataFrame(data)
    names = [r["label"] for r in kept]
    colours = YEAR_COLOURS[:len(names)] + ["#555c68"] * max(0, len(names) - len(YEAR_COLOURS))
    tip = [alt.Tooltip("edition:N", title=""), alt.Tooltip("t:T", title="UTC", format="%H:%M"), alt.Tooltip("n:Q", title="Receivers")]
    lines = alt.Chart(frame).mark_line(point=alt.OverlayMarkDef(size=22)).encode(
        x=alt.X("t:T", title=None, axis=alt.Axis(format="%H:%M")), y=alt.Y("n:Q", title=f"{kc.CONTINENTS.get(home, home)} receivers"),
        color=alt.Color("edition:N", scale=alt.Scale(domain=names, range=colours), legend=alt.Legend(orient="top", title=None)),
        strokeWidth=alt.condition(alt.datum.edition == names[0], alt.value(3.2), alt.value(1.6)), order=alt.Order("z:Q"), tooltip=tip)
    layers = []
    if stretches:
        shade = pd.DataFrame([{"a": base + a, "b": base + b} for a, b in stretches])
        layers.append(alt.Chart(shade).mark_rect(color="#F26B2A", opacity=0.09).encode(x="a:T", x2="b:T"))
    return alt.layer(*layers, lines).properties(height=230)


def _band_tables_html(rows, home, dx, step, base, rel):
    """The editions' whole stretch (receivers at home, at the DX continent, all DX, transmitters near you) and the DX continent per step, as HTML."""
    kept = [r for r in rows if not r["left_out"]]
    colour = {r["label"]: YEAR_COLOURS[i] if i < len(YEAR_COLOURS) else "#555c68" for i, r in enumerate(kept)}
    dx_name = kc.CONTINENTS.get(dx, dx) if dx else "DX"
    head = (f'<tr><th>{"Year" if step == 60 else "Session"}</th><th>{_html_escape(kc.CONTINENTS.get(home, home))}</th>' + (f"<th>{_html_escape(dx_name)}</th>" if dx else "")
            + "<th>All DX</th><th>Tx near you</th></tr>")
    body = "".join(f'<tr{" class=now" if i == 0 else ""}><td><span class="sw" style="background:{colour[r["label"]]}"></span>{_html_escape(r["label"])}</td>'
                   f'<td>{r["home"]}</td>' + (f'<td>{r["dx"].get(dx, 0)}</td>' if dx else "") + f'<td>{sum(r["dx"].values())}</td><td>{r["tx"]}</td></tr>'
                   for i, r in enumerate(kept))
    table = f'<table class="by-yr">{head}{body}</table>'
    strip = ""
    if dx and kept:
        n = len(kept[0]["steps"])
        times = [base + rel[0] + pd.Timedelta(minutes=step * j) for j in range(n)]
        top = max(1, max(c.get(dx, 0) for r in kept for c in r["steps"]))
        cols = "".join(f"<th>{t:%H:%M}</th>" if step < 60 else f"<th>{t:%H}Z</th>" for t in times)
        rws = "".join(f'<tr{" class=now" if i == 0 else ""}><th>{_html_escape(r["label"])}</th>' + "".join(
            f'<td style="background:rgba(91,140,255,{0.08 + 0.8 * min(1, c.get(dx, 0) / top):.2f})">{c.get(dx, 0) or "·"}</td>' for c in r["steps"])
            + f'<td class=t>{r["dx"].get(dx, 0)}</td></tr>' for i, r in enumerate(kept))
        strip = (f'<p class="sub" style="margin:14px 0 4px">{_html_escape(dx_name)} receivers per {"hour" if step == 60 else f"{step} min"}</p>'
                 f'<table class="strip"><tr><th></th>{cols}<th class=t>all</th></tr>{rws}</table>')
    return table, strip


BAND_CSS = """<style>
.by-yr{border-collapse:collapse;width:100%;font-size:13.5px}.by-yr th,.by-yr td{padding:5px 7px;border-bottom:1px solid rgba(128,128,128,.25);text-align:left}
.by-yr th{font-size:12px;opacity:.7;font-weight:600}.by-yr tr.now td{font-weight:700;background:rgba(242,107,42,.10)}
.by-yr td:nth-child(n+2),.by-yr th:nth-child(n+2){text-align:right}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.strip{border-collapse:separate;border-spacing:2px;width:100%;font-size:12px}.strip td,.strip th{text-align:center;padding:4px 2px;border-radius:4px}
.strip th{font-weight:600;opacity:.75}.strip tr th:first-child{text-align:right;padding-right:8px}.strip tr.now th:first-child,.strip tr.now td{font-weight:700}
.strip .t{font-weight:700;background:none !important;padding-left:8px}
.sub{font-size:13px;opacity:.68;margin:0}
.fld{border-collapse:collapse;width:100%;font-size:13.5px}.fld th,.fld td{padding:5px 7px;border-bottom:1px solid rgba(128,128,128,.25);text-align:left}
.fld th{font-size:12px;opacity:.7;font-weight:600}.fld tr.now td{font-weight:700;background:rgba(242,107,42,.10)}.fld .dim{opacity:.6;font-weight:400;font-size:12.5px}
.bar{display:inline-block;width:80px;height:8px;background:rgba(128,128,128,.25);border-radius:4px;vertical-align:middle;margin:0 6px}
.bar span{display:block;height:100%;background:#2FBF8A;border-radius:4px}.by-yr .dim{opacity:.6;font-weight:400;font-size:12.5px}
</style>"""


def _field_html(rows, cls, station):
    """Your class on 3830 in each edition: entries, the middle score (with a bar), the middle QSOs, the middle of the top 10, and you."""
    top = max((r["row"]["median"] for r in rows if r["row"]), default=0) or 1
    body = []
    for i, r in enumerate(rows):
        f = r["row"]
        if f is None:
            body.append(f'<tr><td>{_html_escape(r["label"])}</td><td colspan=5 class=dim>no {_html_escape(cls)} class on 3830</td></tr>')
            continue
        if r.get("partial"):
            body.append(f'<tr class=now><td>{_html_escape(r["label"])}</td><td>{f["n"]:,} <span class=dim>so far</span></td>'
                        f'<td colspan=4 class=dim>posts come in after the contest ends → load the log again in a day or two</td></tr>')
            continue
        part = ""
        qsos = "—" if f["median_qsos"] is None else format(f["median_qsos"], ",.0f")
        you = (f'#{f["rank"]} · {f["score"]:,.0f} <span class=dim>= {f["score"] / f["median"]:.1f}× middle</span>' if f["rank"] and f["median"] else "<span class=dim>—</span>")
        body.append(f'<tr{" class=now" if i == 0 else ""}><td>{_html_escape(r["label"])}</td><td>{f["n"]:,}{part}</td>'
                    f'<td>{f["median"]:,.0f} <span class="bar"><span style="width:{100 * f["median"] / top:.0f}%"></span></span></td>'
                    f'<td>{qsos}</td><td>{f["top10"]:,.0f}</td><td>{you}</td></tr>')
    head = "<tr><th></th><th>Entries</th><th>Middle score</th><th>Middle QSOs</th><th>Top 10 middle</th><th>You</th></tr>"
    return f'<table class="fld">{head}{"".join(body)}</table>'


OPEN_WORD_COLOURS = {"weaker": "#FF6B6B", "closed": "#FF6B6B", "stronger": "#2FBF8A", "about the same": "#9aa3ad", "too few to say": "#9aa3ad"}


def _opening_chart(series, names, colours, times, step, stretches, base):
    """One area of the Openings card: receivers there per step, a line for each edition (this one orange and thick), your time on the air shaded.
    Time runs in hours of the day (past 24 after midnight), labelled every other hour (every half hour for a one-hour session)."""
    import altair as alt
    day = times[0].normalize()
    hours = lambda t: (t - day) / pd.Timedelta(hours=1)
    data = [{"h": hours(times[j]) + step / 120, "n": n, "edition": names[i], "z": len(names) - i}
            for i, v in enumerate(series) for j, n in enumerate(v)]
    top = max(4, max(max(v) for v in series))
    lo, hi = hours(times[0]), hours(times[-1]) + step / 60
    every = (2 if hi - lo <= 12 else 3) if step == 60 else 0.5
    ticks = [x for x in np.arange(np.ceil(lo / every) * every, hi + 1e-9, every)]
    label = ("(floor(datum.value) % 24 < 10 ? '0' : '') + (floor(datum.value) % 24) + 'Z'" if step == 60 else
             "(floor(datum.value) % 24 < 10 ? '0' : '') + (floor(datum.value) % 24) + ':' + (round((datum.value % 1) * 60) < 10 ? '0' : '') + round((datum.value % 1) * 60)")
    x = alt.X("h:Q", title=None, scale=alt.Scale(domain=[lo, hi], nice=False, zero=False),
              axis=alt.Axis(values=ticks, labelExpr=label, grid=False, labelFlush=False))
    lines = alt.Chart(pd.DataFrame(data)).mark_line(point=alt.OverlayMarkDef(size=16), strokeCap="round").encode(
        x=x, y=alt.Y("n:Q", title=None, scale=alt.Scale(domain=[0, top * 1.12], nice=False), axis=alt.Axis(tickCount=4, tickMinStep=1, domain=False, ticks=False)),
        color=alt.Color("edition:N", scale=alt.Scale(domain=names, range=colours), legend=None),
        strokeWidth=alt.condition(alt.datum.edition == names[0], alt.value(3.4), alt.value(1.5)), order=alt.Order("z:Q"),
        tooltip=[alt.Tooltip("edition:N", title=""), alt.Tooltip("n:Q", title="Receivers")])
    layers = []
    if stretches:
        shade = pd.DataFrame([{"a": max(lo, hours(base + a)), "b": min(hi, hours(base + b))} for a, b in stretches])
        layers.append(alt.Chart(shade).mark_rect(color="#F26B2A", opacity=0.06).encode(x="a:Q", x2="b:Q"))
    return alt.layer(*layers, lines).properties(height=165)


def _openings_card(rows, plan, base, stretches, home_cont, radius_km):
    """RBN near you on the contest band, one small chart per part of the world: the skimmers there that heard CW stations near you calling CQ, per
    step, this edition against the earlier ones, with a word for each. Returns the areas (kc.openings), or None when there is nothing to set side by side."""
    areas = kc.openings(rows, home_cont)
    if not areas:
        return None
    step, rel, weekly = plan["step"], plan["rel"], plan["weekly"]
    kept = [r for r in rows if not r["left_out"]]
    names = [r["label"] for r in kept]
    colours = YEAR_COLOURS[:len(names)] + ["#555c68"] * max(0, len(names) - len(YEAR_COLOURS))
    times = [base + rel[0] + pd.Timedelta(minutes=step * j) for j in range(len(kept[0]["steps"]))]
    day0 = times[0].normalize()
    at = (lambda t: "24Z" if t == day0 + pd.Timedelta(days=1) else f"{t:%H}Z") if step == 60 else (lambda t: f"{t:%H:%M}")
    swatches = " ".join(f'<span style="white-space:nowrap;margin-right:14px;{"font-weight:700" if i == 0 else "opacity:.75"}">'
                        f'<span style="display:inline-block;width:16px;height:{4 if i == 0 else 3}px;border-radius:2px;background:{colours[i]};'
                        f'vertical-align:middle;margin-right:6px"></span>{_html_escape(n)}</span>' for i, n in enumerate(names))
    st.caption(f"Receivers in each part of the world that heard CW stations ≤ {radius_km:.0f} km of you calling CQ on {plan['band']} · per "
               f"{'hour' if step == 60 else f'{step} min'} · {'the same hours' if weekly else (f"the contest hours {ev[0]:02d}Z–{ev[1] % 24:02d}Z" if (ev := plan['this'].get('evening')) else 'from your start to 24Z')} of each "
               f"{'year' if not weekly else 'session'} · shaded = you on the air · RBN")
    st.html(f'<div style="font-size:13.5px;margin:2px 0 6px">{swatches}</div>')
    for i in range(0, len(areas), 3):
        cols = st.columns(3)
        for col, a in zip(cols, areas[i:i + 3]):
            span = f"{at(times[a['span'][0]])}–{at(times[a['span'][1]] + pd.Timedelta(minutes=step))}" if a["span"] else "no opening"
            lo, hi = a["past"]
            other = f"{lo}" if lo == hi else f"{lo}–{hi}"
            thin = '<div style="font-size:12px;opacity:.6;font-style:italic">few receivers there → small numbers</div>' if a["thin"] else ""
            with col.container(border=True):
                st.html(f'<div style="display:flex;justify-content:space-between;align-items:baseline"><b style="font-size:16px">{_html_escape(a["name"])}</b>'
                        f'<b style="color:{OPEN_WORD_COLOURS[a["word"]]};font-size:14px">{a["word"]}</b></div>'
                        f'<div style="font-size:12.5px;opacity:.72">{_html_escape(names[0])} {span} · peak {a["peak"]} · others peak {other}</div>{thin}')
                st.altair_chart(_opening_chart(a["series"], names, colours, times, step, stretches, base), width="stretch")
    return areas


def _contest_years(log, call, contest, home, radius_km, power, home_cont, standing, digest):
    """The contest band near you in other years: the openings to each part of the world (RBN), the WSPR and RBN tables behind them, and the whole
    field (your class on 3830 each year): was it the band or you? Returns (WSPR verdict, RBN verdict, openings) for the top of the contest section."""
    name = kc.contest_name(log)
    arg = kc.LISTS_3830.get(name)
    if not arg:
        return None, None, None
    try:
        editions = kc.parse_3830_list(_3830_list(arg))
    except Exception:
        return None, None, None
    plan = kc.band_plan(log, editions, pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(minutes=5), saturday_of=edition_saturday)
    if plan is None:
        return None, None, None
    if len(plan["days"]) > 1 or len(plan["bands"]) > 1:
        day_col, band_col = st.columns([1, 2])
        if len(plan["days"]) > 1:                  # a weekend logged on more than one day: each day set beside the same day of other years
            names = {f"{d:%a %d %b}": d for d in plan["days"]}
            picked_day = day_col.pills("Day", list(names), default=f"{plan['day']:%a %d %b}", key=f"contest_years_day_{digest}", label_visibility="collapsed")
            if picked_day and names[picked_day] != plan["day"]:
                plan = kc.band_plan(log, editions, pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(minutes=5), names[picked_day],
                                    saturday_of=edition_saturday) or plan
        if len(plan["bands"]) > 1:
            picked = band_col.pills("Band", plan["bands"], default=plan["band"], key=f"contest_years_band_{digest}_{plan['day']:%Y%m%d}", label_visibility="collapsed")
            if picked:
                plan = dict(plan, band=picked)
    this, chosen, band, (rel0, rel1), step, weekly = plan["this"], plan["chosen"], plan["band"], plan["rel"], plan["step"], plan["weekly"]
    base = pd.Timestamp(kc.edition_base(this))
    on_band = kc.on_air(log[log["band"] == band], this)
    stretches = [(a, b) for a, b in on_band if b >= rel0 and a <= rel1]
    station = max(str(call or "").upper().split("/"), key=len)
    day_part = f" · {plan['day']:%a}" if len(plan["days"]) > 1 else ""
    st.markdown(f"##### Openings · {band}{day_part} · this contest {'each year' if not weekly else 'each week at this hour'}")
    counts, areas, others, names = None, None, [], []
    whole = kc.openings_plan(plan, pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(minutes=5))      # to 24Z: openings after you stopped show too
    if home_cont == "NA":
        counts = _rbn_counts(whole, home, radius_km, station)
        years_rows = kc.rbn_years(counts, "EU")
        names = [r["label"] for r in years_rows if not r["left_out"]]        # the editions on the charts, newest first, as the areas' series follow them
        areas = _openings_card(years_rows, whole, base, [(a, b) for a, b in on_band if b >= whole["rel"][0] and a <= whole["rel"][1]],
                               home_cont, radius_km)
        if areas is None:
            st.caption(f"Too few RBN spots of CW stations near you calling CQ on {band} in these hours to compare")
        others = []                                 # the top line speaks for every band of the log, not only the one on the charts
        for b in plan["bands"]:
            if b != band:
                wb = dict(whole, band=b)
                got = kc.openings(kc.rbn_years(_rbn_counts(wb, home, radius_km, station), "EU"), home_cont)
                if got:
                    others.append((b, got))
    else:
        st.caption("Openings come from RBN near you → US stations only for now (their places come from the US licence list)")
    verdict, rbn = None, None
    show = not areas or st.toggle(f"Show the WSPR and RBN numbers by {'week' if weekly else 'year'}", key=f"contest_years_numbers_{digest}",
                                  help="The WSPR receivers near you and the RBN table behind the charts. WSPR is read for each session when you turn this on.")
    if show:
        with (st.container(border=True) if areas else st.container()):
            st.markdown(f"##### {band} near you · WSPR")
            rows, dx = kc.band_years(_band_counts(plan, home, radius_km), home_cont)
            kept = [r for r in rows if not r["left_out"]]
            if not (len(kept) >= 2 and kept[0] is rows[0]):
                dx = None
            if len(kept) >= 2 and kept[0] is rows[0]:
                verdict = kc.band_verdict(rows, dx)
                st.caption(f"Receivers that heard the WSPR transmitters ≤ {radius_km:.0f} km of you on {band} · same hours of each "
                           f"{'year' if not weekly else 'session'} · shaded = your time on the air")
                left, right = st.columns([3, 2])
                left.altair_chart(_band_chart(rows, home_cont, (rel0, rel1), step, base, stretches), width="stretch")
                table, strip = _band_tables_html(rows, home_cont, dx, step, base, (rel0, rel1))
                right.html(BAND_CSS + table)
                if strip:
                    st.html(BAND_CSS + strip)
                gone = [r["label"] for r in rows if r["left_out"]]
                if gone:
                    st.caption(f"Left out: {', '.join(gone)} · < {kc.MIN_TX} WSPR transmitters near you on {band} → too few")
            else:
                st.caption(f"Too few WSPR transmitters near you on {band} in these hours to compare years")
            rbn = _rbn_section(log, call, whole, home, radius_km, home_cont, dx, base, counts)
    _field_section(log, call, contest, chosen, power, standing, weekly)
    day_word = day_part.replace(" · ", " ")
    metres = lambda b: float("".join(ch for ch in b if ch.isdigit() or ch == ".") or 0) * (0.01 if b.endswith("cm") else 1)
    opened = sorted(([(band, areas, names)] if areas else []) + [(b, a, None) for b, a in others], key=lambda x: metres(x[0]))     # 10m, 15m, 20m, 40m
    against = f"last {len(plan['chosen']) - 1} weeks" if weekly else "other years"      # a weekly session is set beside the weeks before it
    return verdict, rbn, ([dict(band=f"{b}{day_word}", areas=a, home=home_cont, names=n, on=b, day=plan["day"], against=against)
                           for b, a, n in opened] or None)


VERSUS_THIS, VERSUS_OTHER = YEAR_COLOURS[0], YEAR_COLOURS[1]       # the newer log orange, the older blue, as on the Openings charts


def _other_spots(raw, call, days):
    """The RBN spots for the other log's days (YYYYMMDD), kept for that file and callsign: (spots, the days RBN has no file for or could not be read).
    Today comes from the live collector when there is one, as for the log itself."""
    key = (hashlib.sha1(raw).hexdigest(), call, tuple(days))
    saved = st.session_state.get("log_other_spots")
    if saved and saved["key"] == key:
        return saved["spots"], saved["missing"]
    frames, missing, failed = [], [], False
    today = f"{live_rbn.today():%Y%m%d}"
    with st.spinner(f"Reading RBN's files for {call} on the other log's days…"):
        for day in days:
            try:
                if day == today:
                    if not live_rbn.available():
                        missing.append(day)
                        continue
                    frames.append(_live_day(day, call)[0])
                else:
                    frames.append(download_rbn_day(day, call))
            except RuntimeError:
                missing.append(day)
            except Exception:
                missing.append(day)
                failed = True
    spots = pd.concat(frames, ignore_index=True) if frames else None
    if not failed:
        st.session_state["log_other_spots"] = {"key": key, "spots": spots, "missing": missing}
    return spots, missing


def _versus_hours_axis(days):
    """The x axis of the side-by-side charts: hours from the first compared day's 00Z, written as 15Z (Sat 15Z when more than one day is compared)."""
    import altair as alt
    hh = "(datum.value % 24 < 10 ? '0' : '') + (datum.value % 24) + 'Z'"
    expr = hh if len(days) < 2 else f"{list(days)}[floor(datum.value / 24)] + ' ' + " + hh
    return alt.Axis(title=None, labelExpr=expr, values=list(range(0, 24 * max(1, len(days)) + 1, 2)), grid=False)


def _versus_running(parts, days):
    """QSOs (and mults, when both logs mark them) through the day, one line per log."""
    import altair as alt
    frames = [lv.running(p["log"]).assign(log=p["label"]) for p in parts]
    data = pd.concat(frames, ignore_index=True)
    lo, hi = float(np.floor(data["hours"].min())), float(np.ceil(data["hours"].max()))
    labels = [p["label"] for p in parts]
    colour = alt.Color("log:N", scale=alt.Scale(domain=labels, range=[p["colour"] for p in parts]), legend=None)
    x = alt.X("hours:Q", scale=alt.Scale(domain=[lo, hi]), axis=_versus_hours_axis(days))
    q = alt.Chart(data).mark_line(strokeWidth=2.6, interpolate="step-after").encode(
        x=x, y=alt.Y("qsos:Q", title="QSOs"), color=colour, tooltip=[alt.Tooltip("log:N", title=""), alt.Tooltip("qsos:Q", title="QSOs")])
    layers = [q]
    if "mults" in data and data["mults"].notna().all():
        m = alt.Chart(data).mark_line(strokeWidth=1.6, strokeDash=[5, 4], interpolate="step-after").encode(
            x=x, y=alt.Y("mults:Q", title="mults", axis=alt.Axis(orient="right", titleColor="#c084fc")), color=colour,
            tooltip=[alt.Tooltip("log:N", title=""), alt.Tooltip("mults:Q", title="mults")])
        layers.append(m)
    chart = alt.layer(*layers).resolve_scale(y="independent") if len(layers) > 1 else layers[0]
    return chart.properties(height=230), len(layers) > 1


def _versus_hourly(parts, days):
    """Each hour: the QSOs of each log side by side, and a dot for the skimmers that heard you that hour."""
    import altair as alt
    data = pd.concat([lv.hourly(p["log"], p["heard"]).assign(log=p["label"], order=i) for i, p in enumerate(parts)], ignore_index=True)
    labels = [p["label"] for p in parts]
    colour = alt.Scale(domain=labels, range=[p["colour"] for p in parts])
    lo, hi = int(data["hour"].min()), int(data["hour"].max())
    data["hour_end"] = data["hour"] + 1
    data["x0"] = data["hour"] + 0.1 + 0.4 * data["order"]
    data["x1"] = data["x0"] + 0.38
    data["mid"] = (data["x0"] + data["x1"]) / 2
    x = alt.X("x0:Q", scale=alt.Scale(domain=[lo, hi + 1]), axis=_versus_hours_axis(days))
    bars = alt.Chart(data[data["qsos"] > 0]).mark_rect(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        x=x, x2="x1:Q", y=alt.Y("qsos:Q", title="QSOs an hour", scale=alt.Scale(zero=True)), y2=alt.datum(0), color=alt.Color("log:N", scale=colour, legend=None),
        tooltip=[alt.Tooltip("log:N", title=""), alt.Tooltip("qsos:Q", title="QSOs"), alt.Tooltip("skimmers:Q", title="skimmers")])
    dots = alt.Chart(data[data["skimmers"] > 0]).mark_point(filled=True, size=70, stroke="#ffffff", strokeWidth=1.2).encode(
        x=alt.X("mid:Q"), y=alt.Y("skimmers:Q", title="skimmers", axis=alt.Axis(orient="right")),
        fill=alt.Color("log:N", scale=colour, legend=None),
        tooltip=[alt.Tooltip("log:N", title=""), alt.Tooltip("skimmers:Q", title="skimmers that heard you")])
    return alt.layer(bars, dots).resolve_scale(y="independent").properties(height=220)


def _versus_table_html(a, b, la, lb, conts):
    """The two logs' numbers, one row each: (this, other)."""
    def hm(m):
        return f"{m // 60} h {m % 60:02d} m"

    def best(s):
        return " · ".join(str(s["best"][m][0]) for m in lv.BEST_MIN) + (f' <span style="opacity:.6">({s["best"][60][1]:%H:%M}Z)</span>' if s["best"][60][1] is not None else "")

    def breaks(s):
        return " · ".join(f"{x:%H:%M}–{y:%H:%M}Z ({hm(m)})" for x, y, m in s["gaps"]) or "none"

    def sk(s):
        if s["skimmers"] is None:
            return "—"
        parts = [f"{c} {s['by_cont'][c]}" for c in ("EU", "NA", "AS", "OC", "SA", "AF") if s["by_cont"].get(c)]
        return f"{s['skimmers']}" + (f' <span style="opacity:.6">· {" · ".join(parts)}</span>' if parts else "")

    def worked(s):
        return " · ".join(f"{c} {s['worked'][c]}" for c in conts if s["worked"].get(c)) or "—"

    def arrow(x, y):
        if x is None or y is None or x == y:
            return ""
        return ' <b style="color:#4ade80">▲</b>' if x > y else ' <b style="color:#f87171">▼</b>'

    rows = [("QSOs", a["qsos"], b["qsos"], arrow(a["qsos"], b["qsos"]))]
    if a["mults"] is not None and b["mults"] is not None:
        rows.append(("Mults · logger marks", a["mults"], b["mults"], arrow(a["mults"], b["mults"])))
    rows.append(("On the air", f'{hm(a["on_air"])} · {a["first"]:%H:%M}–{a["last"]:%H:%M}Z', f'{hm(b["on_air"])} · {b["first"]:%H:%M}–{b["last"]:%H:%M}Z', ""))
    if a["per_hour"] and b["per_hour"]:
        rows.append(("QSOs / h on the air", f'{a["per_hour"]:.0f}', f'{b["per_hour"]:.0f}', arrow(round(a["per_hour"]), round(b["per_hour"]))))
    if a["run"] is not None and b["run"] is not None:
        rows.append(("Run", f'{a["run"]:.0%}', f'{b["run"]:.0%}', ""))
    rows.append(("Best 10 · 30 · 60 min", best(a), best(b), arrow(a["best"][60][0], b["best"][60][0])))
    rows.append((f"Breaks ≥ {lv.GAP_MIN} min", breaks(a), breaks(b), ""))
    rows.append(("RBN skimmers", sk(a), sk(b), arrow(a["skimmers"], b["skimmers"])))
    rows.append(("QSOs by continent", worked(a), worked(b), ""))
    head = (f'<tr><th></th><th style="color:{VERSUS_THIS}">{_html_escape(la)}</th><th style="color:{VERSUS_OTHER}">{_html_escape(lb)}</th></tr>')
    body = "".join(f'<tr><td style="opacity:.7;white-space:nowrap">{n}</td><td><b>{x}</b>{ar}</td><td>{y}</td></tr>' for n, x, y, ar in rows)
    return ('<table style="width:100%;border-collapse:collapse;font-size:.88rem" class="versus">' + head + body + "</table>"
            "<style>table.versus td,table.versus th{text-align:left;padding:4px 8px;border-bottom:1px solid rgba(128,128,128,.18)}</style>")


def _contest_versus(log, contest, heard, opened, home_cont):
    """This log beside another log of the same contest (another year, or another station's): the numbers, the day, each hour with the skimmers, the
    signal at the skimmers that heard both, and what each worked. The other log is uploaded here; nothing is kept once the page is cleared."""
    st.markdown("##### This log vs another year")
    n = st.session_state.get("log_upload_n", 0)
    up = st.file_uploader("Another log of this contest (ADIF) · another year, or another station's", key=f"log_other_file_{n}",
                          help="Your log from another year of this contest, or someone else's log of the same contest. It is set beside this one: the same "
                               "weekdays, hour by hour. The file is used for this visit only.")
    if up is not None and st.session_state.get("log_other_id") != up.file_id:
        st.session_state["log_other"] = (up.name, up.getvalue())
        st.session_state["log_other_id"] = up.file_id
    if up is None:                       # taken out of the box: the comparison goes with it
        st.session_state.pop("log_other", None)
        st.session_state.pop("log_other_id", None)
        st.caption("→ side by side: rate, best hours, breaks, skimmers, your signal at the same skimmers, mults and what each worked")
        return
    _, raw = st.session_state["log_other"]
    if len(raw) > MAX_LOG_BYTES:
        st.error("That file is larger than 5 MB. Export just this contest.")
        return
    try:
        other = lc.parse_adif(raw)
    except ValueError as exc:
        st.error(str(exc))
        return
    if other[["call", "time"]].reset_index(drop=True).equals(log[["call", "time"]].reset_index(drop=True)):
        st.warning("That is the same log as the one above. Pick another year's log.")
        return
    theirs = kc.contest_name(other)
    if theirs != contest:
        st.warning(f"That log says {theirs or 'no contest'}, this one {contest} → compared anyway, but the two are not the same contest")
    days = lv.shared_days(log, other)
    if not days:
        st.warning("No weekday in common (this log: " + ", ".join(lv.weekdays(log)) + " · the other: " + ", ".join(lv.weekdays(other))
                   + ") → whole logs compared, each from its first day's 00Z")
        days = lv.weekdays(log)
        this_part, other_part = log, other
    else:
        if len(days) > 1:
            pick = st.pills("Days", ["Both days" if len(days) == 2 else "All days"] + days, default="Both days" if len(days) == 2 else "All days",
                            key=f"versus_days_{n}", label_visibility="collapsed")
            if pick in days:
                days = [pick]
        this_part, other_part = lv.on_days(log, days), lv.on_days(other, days)
        dropped = sorted(set(lv.weekdays(log)) ^ set(lv.weekdays(other)))
        if dropped:
            st.caption(f"{', '.join(days)} vs {', '.join(days)} · {', '.join(dropped)} in one log only → left out")
    other_call = lv.station(other) or lv.station(log)
    other_days = sorted({f"{t:%Y%m%d}" for t in pd.to_datetime(other_part["time"])})
    other_spots, missing = _other_spots(raw, other_call, other_days)
    other_heard = lreach.session_spots(other_part, other_spots) if other_spots is not None and len(other_spots) else None
    this_heard = lreach.session_spots(this_part, heard) if heard is not None and len(heard) else None
    newer = pd.to_datetime(this_part["time"]).min() >= pd.to_datetime(other_part["time"]).min()
    la, lb = lv.label(this_part, other_part), lv.label(other_part, this_part)
    a, b = lv.summary(this_part, this_heard), lv.summary(other_part, other_heard)
    parts = [dict(log=this_part, heard=this_heard, label=la, colour=VERSUS_THIS if newer else VERSUS_OTHER),
             dict(log=other_part, heard=other_heard, label=lb, colour=VERSUS_OTHER if newer else VERSUS_THIS)]
    if missing:
        st.caption(f"RBN has no file for the other log's {', '.join(pd.Timestamp(d).strftime('%d %b') for d in missing)} → its skimmers left out")
    # the top line: the counts, and the part of the world whose openings changed most, from the Openings card when the other log's year is on it
    peaks = []
    main = next((o for o in opened or [] if o.get("names")), None)
    if main and contest in kc.LISTS_3830:
        try:
            editions = kc.parse_3830_list(_3830_list(kc.LISTS_3830[contest]))
            e_this, e_other = kc.find_edition(editions, this_part), kc.find_edition(editions, other_part)
        except Exception:
            e_this = e_other = None
        if e_this and e_other and f"{main['day']:%a}" in days:
            peaks = lv.area_peaks(main["areas"], main["names"], kc.edition_name(e_this), kc.edition_name(e_other))
    top = [f'<b>{_html_escape(la)} vs {_html_escape(lb)}</b> · {a["qsos"]} QSOs vs {b["qsos"]}'
           + (f' · {a["mults"]} mults vs {b["mults"]}' if a["mults"] is not None and b["mults"] is not None else "")
           + (f' · {a["skimmers"]} skimmers vs {b["skimmers"]}' if a["skimmers"] is not None and b["skimmers"] is not None else "")]
    moved = sorted((p for p in peaks if p[0] != home_cont and max(p[2], p[3]) >= kc.JUDGE_MIN), key=lambda p: -abs(p[2] - p[3]))
    if moved and moved[0][2] != moved[0][3]:
        c, nm, pa, pb, _ = moved[0]
        top.append(f'{_html_escape(nm)} · RBN near you peak {pa} vs {pb} → your {nm} QSOs {a["worked"].get(c, 0)} vs {b["worked"].get(c, 0)}')
    st.html('<div style="border-left:4px solid #5B8CFF;background:rgba(91,140,255,.08);padding:8px 12px;border-radius:6px;font-size:.93rem;margin:4px 0 8px;'
            f'line-height:1.55">{"<br>".join(top)}</div>')
    conts = [c for c in ("NA", "EU", "AS", "SA", "OC", "AF") if a["worked"].get(c) or b["worked"].get(c)]
    st.html(_versus_table_html(a, b, la, lb, conts))
    key = " &nbsp; ".join(f'<span style="color:{p["colour"]}">━</span> {_html_escape(p["label"])}' for p in parts)
    chart, with_mults = _versus_running(parts, days)
    st.html(f'<div style="font-size:.85rem;opacity:.85;margin-top:8px">{key} &nbsp;·&nbsp; solid = QSOs'
            f'{" · dashed = mults (right)" if with_mults else ""}</div>')
    st.altair_chart(chart, width="stretch")
    st.html(f'<div style="font-size:.85rem;opacity:.85">{key.replace("━", "■")} &nbsp;·&nbsp; QSOs each hour · '
            '<span style="opacity:.9">●</span> = skimmers that heard you that hour (right scale)</div>')
    st.altair_chart(_versus_hourly(parts, days), width="stretch")
    if peaks:
        rows = "".join(f'<tr><td>{_html_escape(nm)}</td><td>{pa}</td><td>{pb}</td><td style="color:{OPEN_WORD_COLOURS.get(w, "#9aa3ad")}">{w}</td>'
                       f'<td>{a["worked"].get(c, 0)} vs {b["worked"].get(c, 0)}</td></tr>' for c, nm, pa, pb, w in peaks)
        st.html(f'<table class="versus" style="width:100%;border-collapse:collapse;font-size:.86rem;margin-top:6px"><tr><th>Openings · {main["on"]} · {main["day"]:%a}</th>'
                f'<th style="color:{VERSUS_THIS if newer else VERSUS_OTHER}">peak {_html_escape(la)}</th><th style="color:{VERSUS_OTHER if newer else VERSUS_THIS}">peak {_html_escape(lb)}</th>'
                f'<th>vs {main.get("against", "other years")}</th><th>your QSOs there</th></tr>' + rows + "</table>"
                "<style>table.versus td,table.versus th{text-align:left;padding:4px 8px;border-bottom:1px solid rgba(128,128,128,.18)}</style>")
        st.caption("peak = most RBN receivers there in one hour hearing CW stations near you calling CQ · from the Openings card above")
    same = lv.same_skimmers(this_heard, other_heard)
    if same["n"]:
        st.markdown(f"**Your signal at the same skimmers** · {same['n']} heard you in both · {same['louder']} louder · {same['same']} ≈ same · "
                    f"{same['weaker']} weaker in {la} · middle {same['middle']:+.0f} dB")
        st.caption("each skimmer's best report in each log · band, antenna, power and hours all go into it")
    diff = lv.worked_diff(this_part, other_part)
    lines = []
    for k, title in (("states", "States"), ("provinces", "Provinces"), ("countries", "Countries")):
        only_a, only_b, both = diff[k]
        if only_a or only_b:
            lines.append(f"**{title}** · {len(both)} in both · only {la} ({len(only_a)}): {', '.join(only_a) or '—'} · only {lb} ({len(only_b)}): {', '.join(only_b) or '—'}")
    if lines:
        with st.expander("Worked in one log only · states, provinces, countries"):
            st.markdown("\n\n".join(lines))


def _verdict_lines(log, verdict, rbn, home_cont, openings=None):
    """The top of the contest section: what the openings near you did against the other editions, else what WSPR and RBN near you say the band did
    against the last edition, when either says up or down."""
    if openings:
        lines = []
        for o in openings:
            words = kc.openings_summary(o["areas"], o["home"])
            lines.append(f'<b>{o["band"]} vs {o.get("against", "other years")}</b> · ' + (" · ".join(_html_escape(w) for w in words) if words else "openings about the same"))
        lines[-1] += ' <span style="opacity:.6">· RBN near you</span>'
        return lines
    band = log["band"].value_counts().idxmax()
    lines = []
    if verdict and verdict["word"] != "about the same":
        dx_part = f" · {kc.CONTINENTS.get(verdict['dx_cont'], '')} {verdict['dx'][0]} vs {verdict['dx'][1]}" if verdict.get("dx") and verdict.get("dx_cont") else ""
        extreme = f" · lowest of {verdict['n']}" if verdict["lowest"] else f" · highest of {verdict['n']}" if verdict["highest"] else ""
        lines.append(f'<b>{band} was {verdict["word"]}</b> · {kc.CONTINENTS.get(home_cont, home_cont)} receivers {verdict["home"][0]} vs {verdict["home"][1]} '
                     f'({_html_escape(verdict["then"])}){dx_part}{extreme} · WSPR near you')
    if rbn and (rbn["word"] != "about the same" or lines):
        lead = ("RBN agrees" if verdict and rbn["word"] == verdict["word"] else f"RBN: {band} {rbn['word']}" if rbn["word"] != "about the same"
                else "RBN: about the same")
        place = kc.CONTINENTS.get(rbn["dx_cont"], rbn["dx_cont"])
        lines.append(f'<b>{lead}</b> · nearby stations heard in {place} {rbn["share"][0]:.0%} vs {rbn["share"][1]:.0%} ({_html_escape(rbn["then"])})'
                     + (f' · {rbn["listening"][0]} {place} skimmers heard US stations, {rbn["heard_by"]} heard anyone near you' if rbn["listening"][0] else ""))
    return lines


def _rbn_counts(plan, home, radius_km, station):
    """kc.count_rbn_editions for the page: an example keeps them; else RBN's daily files (kept on disk), or the live collector for the last two days."""
    key = kc.rbn_key(plan, home, radius_km, station)
    saved = frozen_data.lookup("rbn_years", *key)
    if saved is not None:
        return saved

    def make():
        bar = st.progress(0.0, text=f"Reading RBN on {plan['band']} for each {'week' if plan['weekly'] else 'year'} (a day not read before takes a few seconds)…")
        out = kc.count_rbn_editions(plan, station, rbn_band_cq, rbn_from_collector, near_us(home, radius_km),
                                    lambda i, n: bar.progress(i / n, text=f"Reading RBN on {plan['band']} for each {'week' if plan['weekly'] else 'year'}… {i} of {n}"))
        bar.empty()
        return out
    return _remembered("rbn_years", key, plan, make)


def _rbn_section(log, call, plan, home, radius_km, home_cont, dx, base, counts=None):
    """RBN near you on the contest band in each edition: the US CW stations near you calling CQ, how many were heard at the DX continent, the
    skimmers there, and you. Returns the verdict for the top line, or None. US stations only (where they are comes from the US licence list)."""
    band, step, weekly = plan["band"], plan["step"], plan["weekly"]
    st.markdown(f"##### RBN near you · {band}")
    if home_cont != "NA":
        st.caption("RBN near you → US stations only for now (their places come from the US licence list)")
        return None
    station = max(str(call or "").upper().split("/"), key=len)
    rows = kc.rbn_years(counts if counts is not None else _rbn_counts(plan, home, radius_km, station), dx or "EU")
    kept = [r for r in rows if not r["left_out"]]
    if not kept:
        st.caption(f"Too few RBN spots of CW stations near you calling CQ on {band} in these hours to compare")
        return None
    if not dx:
        sums = {}
        for r in kept:
            for k, v in r["heard"].items():
                if k != home_cont:
                    sums[k] = sums.get(k, 0) + v
        dx = max(sums, key=sums.get) if sums else "EU"
        rows = kc.rbn_years([{"label": r["label"], "year": r["year"], "count": r} for r in rows], dx)
        kept = [r for r in rows if not r["left_out"]]
    place = kc.CONTINENTS.get(dx, dx)
    today = kept[0] is rows[0] and rows[0]["label"] == kc.edition_name(plan["this"]) and base + plan["rel"][1] > pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(hours=48)
    st.caption(f"CW stations ≤ {radius_km:.0f} km of you calling CQ on {band} · same hours of each {'year' if not weekly else 'session'} · heard in {place} = "
               f"spotted by ≥ 1 skimmer there · RBN's daily files" + (" · the newest = live collector until RBN posts its file" if today else ""))
    st.html(BAND_CSS + _rbn_tables_html(rows, home_cont, dx, step, base, plan["rel"]))
    gone = [r["label"] for r in rows if r["left_out"]]
    if gone:
        st.caption(f"Left out: {', '.join(gone)} · < {kc.RBN_MIN_STATIONS} stations near you calling CQ → too few")
    v = kc.rbn_verdict(rows, dx)
    if v:
        v["dx_cont"] = dx
    return v


def _rbn_tables_html(rows, home, dx, step, base, rel):
    """The RBN card's table (one row per edition) and its strip (the share of nearby stations heard at the DX continent, per step)."""
    kept = [r for r in rows if not r["left_out"]]
    colour = {r["label"]: YEAR_COLOURS[i] if i < len(YEAR_COLOURS) else "#555c68" for i, r in enumerate(kept)}
    place, home_name = kc.CONTINENTS.get(dx, dx), kc.CONTINENTS.get(home, home)
    head = (f'<tr><th>{"Year" if step == 60 else "Session"}</th><th>Calling CQ</th><th>Heard in {_html_escape(place)}</th>'
            f'<th>{_html_escape(place)} skimmers that heard them <span class=dim>· of all hearing US</span></th><th>{_html_escape(home_name)} skimmers</th><th>You · skimmers</th></tr>')
    body = []
    for i, r in enumerate(kept):
        share = r["share"] or 0
        you = (f'{sum(r["me"].values())} <span class=dim>· {_html_escape(dx)} {r["me"].get(dx, 0)}</span>' if r["me"] else "<span class=dim>—</span>")
        body.append(f'<tr{" class=now" if i == 0 else ""}><td><span class="sw" style="background:{colour[r["label"]]}"></span>{_html_escape(r["label"])}</td>'
                    f'<td>{r["stations"]}</td><td>{r["heard"].get(dx, 0)} <span class="bar"><span style="width:{100 * share:.0f}%;background:#5B8CFF"></span></span> {share:.0%}</td>'
                    f'<td>{r["skimmers"].get(dx, 0)} <span class=dim>of {r["listening"].get(dx, 0)}</span></td><td>{r["skimmers"].get(home, 0)}</td><td>{you}</td></tr>')
    table = f'<table class="by-yr">{head}{"".join(body)}</table>'
    n = len(kept[0]["steps"])
    times = [base + rel[0] + pd.Timedelta(minutes=step * j) for j in range(n)]
    cols = "".join(f"<th>{t:%H:%M}</th>" if step < 60 else f"<th>{t:%H}Z</th>" for t in times)
    lines = []
    for i, r in enumerate(kept):
        cells = []
        for c in r["steps"]:
            k, h = c["stations"], c["heard"].get(dx, 0)
            s = h / k if k else 0
            alpha = (0.08 + 0.85 * min(1, s / 0.6)) * (0.45 if k < kc.FEW else 1)
            text = "·" if not h else f"{h} of {k}" if k < kc.FEW else f"{s:.0%}"
            cells.append(f'<td title="{h} of {k} heard in {_html_escape(place)} · {c["skimmers"].get(dx, 0)} skimmers there" style="background:rgba(91,140,255,{alpha:.2f})">{text}</td>')
        lines.append(f'<tr{" class=now" if i == 0 else ""}><th>{_html_escape(r["label"])}</th>{"".join(cells)}</tr>')
    strip = (f'<p class="sub" style="margin:14px 0 4px">Share of nearby stations heard in {_html_escape(place)}, per {"hour" if step == 60 else f"{step} min"} · '
             f'&lt; {kc.FEW} calling → count, paler</p><table class="strip"><tr><th></th>{cols}</tr>{"".join(lines)}</table>')
    return table + strip


def _field_section(log, call, contest, chosen, power, standing, weekly):
    """Your class on 3830 in this edition and the earlier ones: did the whole field go down with you?"""
    station = max(str(call or "").upper().split("/"), key=len)
    pages = []
    with st.spinner("Reading the 3830 scores of other years…"):
        for e in chosen:
            try:
                pages.append((e, kc.parse_3830(_3830_scores(f"https://www.3830scores.com/editionscores.php?arg={e['arg']}"))["classes"]))
            except Exception:
                pages.append((e, None))
    mine = (standing or {}).get("standing", {}).get("class")
    history_cls = None
    try:
        hist = kc.parse_3830_call(_3830_call(station))
        h = hist[hist["contest"] == contest]
        if len(h):
            history_cls = f"{h.iloc[-1]['cls']} {h.iloc[-1]['power']}".strip()
    except Exception:
        pass
    biggest = max((c for _, c in pages if c), key=lambda c: sum(len(t) for t in c.values()), default=None)
    cls = kc.field_class(biggest or {}, mine, history_cls, power)
    if not cls:
        return
    rows = []
    for e, classes in pages:
        row = kc.field_row(classes, cls, station) if classes else None
        rows.append({"label": kc.edition_name(e), "row": row})
    if len(rows) >= 2 and rows[0]["row"] and rows[1]["row"] and rows[0]["row"]["n"] < rows[1]["row"]["n"] / 2:
        rows[0]["partial"] = True                   # the posts are still coming in
    st.markdown(f"##### The whole field · {cls} on 3830")
    st.caption(f"Your class each {'year' if not weekly else 'session'} · middle = half scored more, half less · claimed scores")
    st.html(BAND_CSS + _field_html(rows, cls, station))
    now_r, then_r = rows[0], rows[1]
    if now_r["row"] and then_r["row"] and not now_r.get("partial"):
        field = now_r["row"]["median"] / then_r["row"]["median"] - 1 if then_r["row"]["median"] else None
        you = (now_r["row"]["score"] / then_r["row"]["score"] - 1) if now_r["row"]["score"] and then_r["row"]["score"] else None
        if field is not None:
            line = f"Middle score {field:+.0%} vs {then_r['label']}"
            if you is not None:
                gap = (you - field) * 100
                line += f" · yours {you:+.0%} → " + ("you moved with the field = the band" if abs(gap) < 10 else
                                                     f"you did {abs(gap):.0f} points {'better' if gap > 0 else 'worse'} than the field")
            st.caption(line)
    elif not now_r["row"]:
        st.caption("No posts for this one on 3830 yet → load the log again in a day or two")


def _video_section(log, spots, skimmers, home, call, grid, digest, units):
    """The share video (see share_video.py): the session played back on a dark map, the stations you worked or the RBN skimmers that heard you, for a
    short video to post, and the two pictures of the whole session's map. It is drawn and recorded in the browser. The stations are placed as on the
    contact maps, looked up once for the log."""
    rows = list(log.drop_duplicates("call")[["call", "state", "country"]].itertuples(index=False, name=None))
    places = _places_for(rows, digest, skimmers, _log_grids(log), log.attrs.get("call_places"), _ref_grids(log))
    labels = sv.stretch_labels(log)
    many = log["time"].dt.date.nunique() > MAX_DAYS          # a log of many days (a year of activations): played as one day first
    pick, one = None, False
    if len(labels) > 1:            # two days (or two outings): all of them with the hours between cut out, or one
        name = lambda o: (f"All {len(labels)} · gaps cut" if o == "all" else "All as one day · by time of day" if o == "one" else labels[o])
        options, key = (["one"] if many else []) + ["all"] + list(range(len(labels))), f"log_video_part_{digest[:10]}"
        choice = (st.segmented_control("Play", options, default=options[0], key=key, format_func=name) if len(labels) <= 3      # a long log of many outings: a list
                  else st.selectbox("Play", options, key=key, format_func=name)) or options[0]
        pick, one = (None if choice in ("all", "one") else choice), choice == "one"
    look = st.segmented_control("Look", ["flat", "3d"], default="flat", key=f"log_video_look_{digest[:10]}",
                                format_func={"flat": "Flat", "3d": "3D (new)"}.get) or "flat"
    key = ("share_video", look, call, round(home[0], 3), round(home[1], 3), grid, units, len(spots), len(places), pick, one)

    def make():
        data = sv.video_data(log, None if look == "3d" else spots, places, skimmers, home, call, units, grid, stretch=pick, one_day=one)
        return None if data is None else ((sv3 if look == "3d" else sv).video_page(data), bool(data["spots"]))
    made = _kept(digest, key, make)
    if made is None:
        st.caption("None of the stations in this log could be placed on a map, so there is no video.")
        return places
    page, has_rbn = made
    st.iframe(page, height="content")          # the page sizes itself to fit the browser window (share_video.fitFrame); how to use it is under it
    parts = (f" · {sv.one_day_note(log)}: each contact at its time of day (UTC) · night side = equinox (20 Mar)" if one
             else f" · {len(labels)} stretches → the clock jumps over the hours between" if len(labels) > 1 and pick is None else "")
    if look == "3d":
        st.caption("Contacts only · wide or tall · waits over 5 min skipped · real day and night · line height is for looks, not the signal's path" + parts)
    else:
        st.caption("Contacts or RBN → **Play** or **Save video** (keep the window in front while it records) · made in your browser"
                   + ("" if has_rbn else " · no CW spots → no RBN video") + parts)
    return places


def _picture_section(log, summary, worked, call, park_cards, rep, places, home, digest, contest):
    """The picture and the summary to post (share_card.py): made once for a log, from `places` (lc.contact_places, with the places the contact maps
    looked up) and, for a contest log, `contest` (what share_card.share_facts takes)."""
    made = st.session_state.get("log_share")
    share_key = (digest, call, round(home[0], 3), round(home[1], 3), bool(park_cards), int((places["c_source"] == "lookup").sum()), repr(contest))
    if not made or made["key"] != share_key:       # the picture and the text are made once for a log, not at every redraw
        facts = sc.share_facts(log, summary, worked, call, park_cards, rep, places, home, contest)
        made = {"key": share_key, "facts": facts, "png": {}}
        st.session_state["log_share"] = made
    facts = made["facts"]
    shape = st.segmented_control("Shape", list(sc.FORMATS), default=sc.DEFAULT_FORMAT, key="log_share_format",
                                 format_func=lambda k: sc.FORMATS[k]["label"],
                                 help="Each shape is drawn for where you will post it, not cropped from another: landscape for X, Facebook and LinkedIn; square or "
                                      "portrait (4:5) for an Instagram or Facebook post; story (9:16) for an Instagram or TikTok story, with the text kept clear of "
                                      "the top and bottom where those apps put their buttons.") or sc.DEFAULT_FORMAT
    spec = sc.FORMATS[shape]
    if shape not in made["png"]:                    # each shape is drawn once, the first time it is asked for, and not again at every click
        made["png"][shape] = sc.share_png(facts, shape)
    picture = made["png"][shape]
    st.image(picture, width="stretch" if shape == sc.DEFAULT_FORMAT else 480)
    pixels = f"{round(spec['size'][0] * sc.DPI)} \u00d7 {round(spec['size'][1] * sc.DPI)}"
    st.caption(f"{spec['label']}, {pixels}: for {spec['where']}.")
    stem = f"{call or 'log'}-session-{shape}".replace("/", "-")
    c1, c2 = st.columns(2)
    c1.download_button("Download PNG", picture, file_name=f"{stem}.png", mime="image/png", icon=":material/download:")
    c2.download_button("Download JPG (smaller)", lambda: sc.share_jpg(facts, shape), file_name=f"{stem}.jpg", mime="image/jpeg", icon=":material/download:",
                       help="The same picture as a JPEG: a smaller file, and what Instagram keeps whichever it is given. Made when you click.")
    st.caption("The summary, ready to copy (the copy button is at the top right of the box):")
    st.code(sc.share_text(facts), language=None)
    st.caption("Nothing here is saved or sent anywhere. The picture and the text are made on this page from your log.")


def _looked_up(places):
    """The stations the contact maps placed by an exact lookup (the centre of their grid square), as {call: (lat, lon)}, for lc.contact_places."""
    if places is None or not len(places):
        return {}
    d = places[places["level"] == "grid"]
    return {str(c): (float(r["lat"]), float(r["lon"])) for c, r in d.iterrows()}


def _date_span(a, b):
    """The days a log covers: "11 May 2024", "12–13 Nov 2026", "30 Nov – 2 Dec 2026"."""
    if a.date() == b.date():
        return f"{a:%d %b %Y}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{a:%d}–{b:%d %b %Y}"
    return f"{a:%d %b} – {b:%d %b %Y}" if a.year == b.year else f"{a:%d %b %Y} – {b:%d %b %Y}"


def _power_text(power):
    """The power for the summary: "100 W", or "75–5 W"-style when it changed during the log."""
    if isinstance(power, lf.PowerPlan):
        watts = [w for _, w in power.steps]
        return f"{max(watts):g}–{min(watts):g} W" if max(watts) != min(watts) else f"{watts[0]:g} W"
    return f"{float(power):g} W"


def _summary_card(log, summary, worked, rep, call, place, power, park_cards=(), contest="", standing=None, rbn="wait", skimmers=None, home=None, places=None):
    """The card at the top of the page, each number said once: what the session was (the park, summit or contest, else your call), its few numbers, the bands
    and the farthest contacts. `rbn` is None for a log with no CW, "wait" until the spots are read, "none" when RBN has none of its days, else the
    spots that belong to the log; `standing` is what _contest_compare returns; `places` are the contacts placed as on the maps, for the farthest. The rest of
    what was worked is in the reference lists."""
    units = st.session_state.get("units_in", "mi")
    per_unit = KM_PER_MILE if units == "mi" else 1.0
    first, last = summary["first"], summary["last"]
    card = park_cards[0] if park_cards else None
    if card:
        sota = card.get("program") == "SOTA"
        title = lc.place_title(card["ref"], card["park"], sota).replace(" ", " · ", 1)
        if len(park_cards) > 1:
            title += f" + {len(park_cards) - 1} more"
        programs = [p for p in ("POTA", "SOTA") if any(c.get("program", "POTA") == p for c in park_cards)]
        tag = " + ".join(("⛰️ " if p == "SOTA" else "🏞️ ") + p for p in programs)
    elif contest:
        title, tag = call, f"🏁 {contest} · {sc.contest_start(log)}"
    else:
        title, tag = call, ""
    k, n_days = len(hl.stretches(log)), log["time"].dt.date.nunique()
    many = n_days > MAX_DAYS                 # a log of many days: its days, not its hours or a rate
    sub = ([_date_span(first, last)] + ([f"{n_days} {'activations' if card else 'days'}"] if many else [f"{first:%H:%M}–{last:%H:%M} UTC"] + ([f"{k} stretches"] if k > 1 else []))
           + ([call] if title != call else [])
           + ([place.split(" (where")[0]] if place and not card else []) + [_power_text(power)])
    run = kc.run_summary(log) if contest else None
    rate = "" if many or pd.isna(summary["per_hour"]) else f" · {summary['per_hour']:.0f}/h"
    tiles = [{"n": f"{summary['contacts']:,}", "label": "QSOs" + rate + (f" · {run['share']:.0%} run" if run else "")}]
    if many:                  # many days (a year of activations): what was worked, award by award, not a rank among one park's activations
        tiles.append({"n": worked["n_entities"], "label": "DXCC"})
        if worked["states"]:
            tiles.append({"n": len(worked["states"]), "of": len(lc.US_STATES), "label": "US states", "good": len(worked["states"]) == len(lc.US_STATES)})
        n_cont = len(worked["continents"])
        tiles.append({"n": n_cont, "of": len(lc.CONTINENT_NAMES), "label": "continents", "good": n_cont == len(lc.CONTINENT_NAMES)})
        if not worked["states"] and worked["cq"]:
            tiles.append({"n": len(worked["cq"]), "of": lc.CQ_ZONES, "label": "CQ zones"})
    elif card:
        best = None if many else lc.pota_best(card)          # many days: not one activation, so no rank among the park's activations
        if best is not None:
            r, n = best["ranks"]["total"]
            tiles.append({"n": lc._ordinal(r), "label": f"of {n:,} activations here · by QSOs" + (f" · {best['date']:%d %b}" if len(card["rows"]) > 1 else ""), "rank": (r, n)})
        s = None if many else card.get("standing")        # many days: not one activation, so no rank among the park's activators either
        if s and "qsos" in s:
            r, m, _ = s["qsos"]
            tiles.append({"n": lc._ordinal(r), "label": f"of {m:,} activators · by total QSOs", "good": r == 1 and m > 1})
    elif contest:
        tiles.append({"n": run["best"] if run else kc.best_slot(log), "label": "QSOs in best 10 min"})        # a log without run marks still has its best 10 minutes
        place_in = (standing or {}).get("standing")
        if place_in:
            tiles.append({"n": lc._ordinal(int(place_in["rank"])), "label": f"of {place_in['entries']} in {place_in['class']} · 3830", "good": place_in["rank"] == 1})
    else:
        if worked["has_us"]:
            tiles.append({"n": len(worked["states"]), "of": 50, "label": "US states"})
        if worked["n_entities"] > 1 or not worked["has_us"]:
            tiles.append({"n": worked["n_entities"], "label": "DXCC"})
    if rbn is not None:
        tiles.append({"n": "…" if isinstance(rbn, str) and rbn == "wait" else "–" if isinstance(rbn, str) else lreach.reporter_count(rbn), "label": "RBN skimmers"})
    colours = _lane_colours()
    per_band = summary.get("band_n") or log["band"].value_counts().to_dict()        # without the dupes, as the QSOs
    bands = [(b, colours.get(b, "#888888"), int(per_band.get(b, 0))) for b in summary["bands"]]
    far = [("On 2+ bands", f"{len(rep)} station{'s' if len(rep) != 1 else ''}")] if len(rep) else []
    best = hl.farthest_by_band(places) if places is not None else None
    if best is not None and len(best):
        f = best.loc[best["km"].astype(float).idxmax()]
        far.append(("Farthest QSO", f"{f['call']} · {'~' if f['approx'] else ''}{f['km'] / per_unit:,.0f} {units}"))
    if isinstance(rbn, pd.DataFrame) and len(rbn):
        sk = lo.skimmer_table(rbn, skimmers, home)
        if len(sk):
            f = sk.loc[sk["km"].idxmax()]
            far.append(("Farthest skimmer", f"{f['who']} · {f['km'] / per_unit:,.0f} {units}"))
    return lh.summary_card_html(title, " · ".join(sub), tiles, bands, far, tag)


def _jumps(contest, park_cards, cw_on, rep, highlights, space, result, many=False):
    """The row of buttons under the summary card, in the order of the page: only to the parts this log has. No numbers here: the signal comparison says
    its own, with what it rests on."""
    items = [("🏁 Contest", "sec-contest")] if contest else []
    if park_cards:
        items.append(("⛰️ Summit" if {c.get("program") for c in park_cards} == {"SOTA"} else "🏞️ Park", "sec-overview"))
    if len(rep):
        items.append(("🔁 2+ bands", "sec-hunters"))
    if highlights:
        items.append(("⭐ Highlights", "sec-highlights"))
    items += [("📡 Who heard you" if cw_on else "📊 Your session", "sec-heard"), ("🎬 Video / picture", "sec-share")] + ([] if many else [("🌍 Openings", "sec-reach")])
    if many:                    # many days: the video comes first on the page, so it is the first button
        items.insert(0, items.pop(items.index(("🎬 Video / picture", "sec-share"))))
    if space:
        items.append(("☀️ Space weather", "sec-space"))
    if result is not None:
        items.append(("📶 Signal comparison", "sec-signals"))
    items.append(("📋 Worked lists", "sec-reference"))
    return lh.jump_html(items)


def _clear_log():
    """Takes the log off the page, an example or the visitor's own file: everything this page remembered about it goes (the file, the calculations, the maps, the power an example set),
    and the uploader is made new, because a file chosen in an uploader stays in it otherwise and would be read again."""
    n = st.session_state.get("log_upload_n", 0)
    for key in [k for k in st.session_state if k.startswith("log_") and k != "log_upload_n"]:
        del st.session_state[key]
    st.session_state["log_upload_n"] = n + 1


def _open_example(key):
    """Loads an example log as if it had been uploaded, with the power it was made with."""
    example = log_examples.get(key)
    if example:
        st.session_state["log_saved"] = (log_examples.file_name(key), log_examples.log_bytes(key))
        st.session_state["log_power"] = int(example["power_w"])
        st.session_state["log_example"] = key
        if example.get("power_plan"):
            st.session_state["log_power_plan"] = [tuple(step) for step in example["power_plan"]]
        else:
            st.session_state.pop("log_power_plan", None)


def _example_picker():
    """A card for each example log under the empty page: what it is, the antenna and power, a link to the video and a button that opens it."""
    examples = log_examples.manifest()
    if not examples:
        return
    st.markdown("#### Or try an example log")
    st.caption("Real logs, each with the RBN and WSPR data from its day saved with it, so they open at once. They are cut to the stretch each one is about.")
    per_row = 3
    cols = []
    for i in range(0, len(examples), per_row):
        row = st.columns(per_row)
        cols += row[:len(examples[i:i + per_row])]
    for col, example in zip(cols, examples):
        with col.container(border=True):
            st.markdown(f"**{example['title']}**")
            st.caption(example["when"])
            st.markdown(f"{example['antenna']}")
            st.caption(example["blurb"])
            if example.get("video"):
                st.link_button("Watch the video", example["video"], icon=":material/play_circle:")
            st.button("Open this example", key=f"open_example_{example['key']}", on_click=_open_example, args=(example["key"],), icon=":material/folder_open:")


def _example_banner(name):
    """A note over the results when the log on the page is one of the examples: what it is, with its video, and that another log replaces it."""
    key = st.session_state.get("log_example")
    example = log_examples.get(key) if key else None
    if not example or name != log_examples.file_name(key):
        return
    with st.container(border=True):
        st.markdown(f"**Example log: {example['title']}**")
        st.caption(f"{example['when']} · {example['antenna']}")
        st.markdown(example["blurb"])
        if example.get("video"):
            st.link_button("Watch the video", example["video"], icon=":material/play_circle:")
        plan = st.session_state.get("log_power_plan")
        st.caption((f"The power changes during this log ({lf.PowerPlan(plan).words()}) and the estimates follow it. " if plan else "The power above is set to what this log was made with. ")
                   + "Upload your own log to replace it, or clear it to start over.")


class _LoadPanel:
    """The panel at the top of the results while the page works: the steps the page really runs, in the order it runs them, each ticked when its work is done
    with a short fact, and gone when the page is done. A step that could not finish turns red with why, and then the panel stays (the next redraw tries again).
    It is shown only while a log is worked out for the first time (`show`): a redraw after a click reads what was kept and needs no panel. Steps are
    (key, label, what the line says while it runs); a key the log has no step for is ignored, so the page can tick a step without asking whether it is there."""

    def __init__(self, slot, header, steps, show=True):
        self.slot, self.header, self.show, self.t0, self._ticked = slot, header, show, time.monotonic(), 0.0
        self.steps = {key: [label, "wait", "", doing] for key, label, doing in steps}
        self._next()

    def _next(self):
        if not any(s[1] == "run" for s in self.steps.values()):
            waiting = next((s for s in self.steps.values() if s[1] == "wait"), None)
            if waiting is not None:
                waiting[1] = "run"
        self._draw()

    def _set(self, key, state, note):
        if key in self.steps:
            self.steps[key][1:3] = [state, note]
            self._next()

    def done(self, key, note=""):
        self._set(key, "done", note)

    def skip(self, key, note=""):
        self._set(key, "skip", note)

    def fail(self, key, note=""):
        self._set(key, "fail", note)

    def tick(self, note):
        """A fact about the running step while it works (as "312 / 730 looked up"), drawn at most once a second: a lookup reports every station."""
        run = next((s for s in self.steps.values() if s[1] == "run"), None)
        if run is None or not self.show:
            return
        run[2] = note
        if time.monotonic() - self._ticked >= 1:
            self._draw()

    @property
    def failed(self):
        return any(s[1] == "fail" for s in self.steps.values())

    def _draw(self):
        if self.show:
            self._ticked = time.monotonic()
            self.slot.html(lh.CSS + lh.load_panel_html(self.header, [tuple(s) for s in self.steps.values()], int(self._ticked - self.t0)))

    def finish(self):
        """The page is done: the panel goes, unless a step could not finish, when it stays to say so. Returns True when it went."""
        if self.failed:
            return False
        if self.show:
            self.slot.empty()
        return True


def _load_steps(refs_p, refs_s, contest, cw_on, wspr_on):
    """The steps of the loading panel this log goes through, in the order the page runs them."""
    steps = [("log", "Log read", "Reading your log"), ("places", "Contacts placed", "Placing your contacts on the map")]
    if refs_p or refs_s:
        what = "Parks and summits" if refs_p and refs_s else "Summit on SOTA" if refs_s else "Park on POTA"
        steps.append(("park", what, f"Looking up the {'summit on SOTA' if refs_s and not refs_p else 'park on POTA' if refs_p and not refs_s else 'parks and summits'}"))
    if wspr_on:
        steps += [("wspr", "Band conditions · nearby WSPR", "Fetching the WSPR stations near you"), ("space", "Space weather", "Reading the space weather")]
    if cw_on:
        steps.append(("rbn", "RBN skimmer files", "Reading the RBN skimmer files"))
    if contest:
        steps.append(("contest", "Your class on 3830", "Looking up your class on 3830"))
    if wspr_on:
        steps.append(("openings", "Openings", "Matching your contacts to the openings"))
    if cw_on:
        steps.append(("compare", "Signal vs WSPR", "Comparing your signal with the WSPR stations") if lc.SHOW_STRENGTH else ("compare", "Skimmers by band", "Counting the skimmers on each band"))
    steps.append(("maps", "Maps, video and picture", "Drawing the maps, the video and the picture"))
    return steps


def _load_header(log, call, n):
    """The panel's header, in capitals but for QSOs: LOG ANALYSIS · call · the log's day (or days) · its QSOs."""
    first, last = log["time"].min(), log["time"].max()
    when = (f"{first:%d %b %Y}" if first.date() == last.date() else f"{first:%d %b}–{last:%d %b %Y}" if first.year == last.year
            else f"{first:%d %b %Y}–{last:%d %b %Y}")
    return f"LOG ANALYSIS · {call} · {when.upper()} · {n:,} QSO{'s' if n != 1 else ''}"


def log_page():
    """The page."""
    brand_strip()
    st.title(":material/fact_check: Log analysis")
    st.markdown('<p class="subtitle">Upload the log of a session and see it beside the skimmers that heard you and the WSPR stations around you.</p>',
                unsafe_allow_html=True)
    guide = st.container()
    skimmers, _ = skimmer_data()
    # The power sits beside the uploader. A log that gives its power (TX_PWR) sets it: the new file is read for it and the page is drawn again, because the box cannot
    # be changed once it is on the page. Without one, the box keeps what was typed (100 W at first).
    power_box, file_box = st.columns([1, 3])
    st.session_state.setdefault("log_power", 100)         # an example log sets it too, so the box has no default of its own
    from_file = st.session_state.pop("log_power_from_file", None)
    if from_file:
        st.session_state["log_power"] = min(1500, max(1, int(round(from_file[0][1]))))
        st.session_state["log_power_note"] = "From the log."
        if len(from_file) > 1:
            st.session_state["log_power_plan"] = list(from_file)
        else:
            st.session_state.pop("log_power_plan", None)
    example = bool(st.session_state.get("log_example"))
    plan_steps = st.session_state.get("log_power_plan")     # an example's or a log's power that changed during the log
    power = power_box.number_input("Your power (watts)", min_value=1, max_value=1500, step=5, key="log_power", disabled=bool(plan_steps) and example,
                                   on_change=lambda: [st.session_state.pop(k, None) for k in ("log_power_plan", "log_power_note")],
                                   help="Taken from the log when it gives one (TX_PWR); otherwise enter what you ran. It is used to restate the WSPR stations' signals to your power. "
                                        "Changing it starts the calculations again, and a power typed here replaces the log's.")
    if plan_steps:
        power = lf.PowerPlan(plan_steps)
        power_box.caption(f"{'' if example else 'From the log: '}{'Changes during this log: ' if example else ''}{power.words()}.")
    elif st.session_state.get("log_power_note") and not example:
        power_box.caption(st.session_state["log_power_note"])
    # No file-type filter on purpose: iPhones and iPads do not know .adi, so a filter greys out every log in the picker. A file that is not a log is caught below.
    file = file_box.file_uploader("Your log (ADIF file, .adi or .adif)", key=f"log_file_{st.session_state.get('log_upload_n', 0)}",
                                  help="Most logging programs can export one. Contacts need a call, date, time and band. A file can be up to 5 MB, "
                                       "which is many thousands of contacts. The log is used for this visit only and is not saved or shared.")
    if file is not None and st.session_state.get("log_file_id") != file.file_id:        # a file that was just chosen replaces what is on the page, an example included
        st.session_state["log_saved"] = (file.name, file.getvalue())
        st.session_state["log_file_id"] = file.file_id
        st.session_state.pop("log_example", None)
        st.session_state.pop("log_power_plan", None)
        st.session_state.pop("log_power_note", None)
        try:
            steps = lc.power_steps(lc.parse_adif(file.getvalue()))
        except ValueError:
            steps = ()
        if steps:                                       # the log gives its power: set the box to it and draw the page again
            st.session_state["log_power_from_file"] = steps
            st.rerun()
    saved = st.session_state.get("log_saved")
    with guide:
        page_guide("log")
    if saved is None:
        # One block for everything below the uploader, so the moment a log is loaded the first thing the page draws for it takes the block's place: drawn as
        # separate pieces, the example cards and the sample picture stayed on screen, greyed out, until the slow work of the new page reached their place.
        with st.container():
            st.info(icon=":material/upload_file:", body="Upload an ADIF log to begin. If your log does not give its power, set it above first if you ran something other "
                                                               "than 100 W: the calculations start as soon as a log is loaded and use it.")
            _example_picker()
            preview("log", "What you get: where the skimmers heard you on a band, beside the stations you worked on it. Here, a POTA activation on 20m.")
        return
    name, raw = saved
    st.button("Clear this log and start over", key="clear_log_button", on_click=_clear_log, icon=":material/restart_alt:",
              help="Takes the log off the page, whether it is an example or your own file, and brings back the empty page with the examples. Nothing was saved anywhere.")
    _example_banner(name)
    if file is None and not st.session_state.get("log_example"):
        st.caption(f"Showing {name}. Upload another file to replace it, or clear it to start over.")
    if len(raw) > MAX_LOG_BYTES:
        st.error("That file is larger than 5 MB. Export just the day or two you want to look at.")
        return
    try:
        log = lc.parse_adif(raw)          # read as bytes: a logging program counts a field's length in bytes, and an accented name is two of them
    except ValueError as exc:
        st.error(str(exc) + ("" if name.lower().endswith((".adi", ".adif")) else f" {name} does not look like an ADIF log (those end in .adi or .adif). Pick the exported log file."))
        return
    digest = hashlib.sha1(raw).hexdigest()
    contacted_parks, contacted_summits = lc.contact_references(log)
    if contacted_parks or contacted_summits:      # a contact with another park or summit is placed at that park or summit, not at its state's centre
        log.attrs["ref_places"] = lf.shared(_reference_places(tuple(sorted(contacted_parks)), tuple(sorted(contacted_summits))))     # shared: pandas must not copy it at every step
    dx_calls = lc.contact_dx_calls(log)
    if dx_calls:                                  # a station outside North America with no grid is placed by its call area (or its HamQTH home), not at its country's centre
        log.attrs["call_places"] = lf.shared(_dx_places(tuple(dx_calls)))
    read_slot = st.container()
    cw = log[log["mode"] == "CW"]
    counted = lc.counted(log)              # the contacts that count by POTA's rules (dupes left out); every contact for SOTA and any other log
    summary, rep = _kept(digest, "summary", lambda: dict(lc.summary(counted), dupes=counted.attrs["dupes"], pota=bool(lc.pota_refs(log)), band_n=counted["band"].value_counts().to_dict())), \
        _kept(digest, "repeats", lambda: lc.repeat_stations(log))
    call0, grid0 = lc.log_origin(log)

    _mixed_log_warning(log)
    if cw.empty:
        st.info(icon=":material/info:", body="This log has no CW contacts, which is what RBN is compared with, so the RBN parts of this page are left out. "
                                             "Everything else comes from your log and the WSPR stations near you.")
    with st.expander("Change the callsign, the place or the nearby radius", expanded=not call0):
        c1, c2, c3 = st.columns(3)
        call = c1.text_input("Your callsign", value=call0, key=f"log_call_{digest[:10]}",
                             help="Taken from the log. RBN spots are looked up under this callsign, exactly as it was sent (K5OHY/P is not K5OHY).").strip().upper()
        grid = c2.text_input("Where you operated (grid square)", value=grid0, key=f"log_grid_{digest[:10]}",
                             help="Taken from the log. Leave it empty to use where the log says you were (its summit or park), or else where your callsign is registered.").strip()
        radius_km = c3.selectbox("Nearby WSPR stations", lf.RADIUS_CHOICES_KM, index=lf.RADIUS_CHOICES_KM.index(lf.DEFAULT_RADIUS_KM),
                                 key="log_radius_km", format_func=lf.radius_text,
                                 help="How far from you a WSPR transmitter counts as near you. The band conditions are worked out from the stations this close, so a smaller "
                                      "circle is more local and has fewer stations behind it. Changing it later works, but starts the calculations again.")
    if not call:
        st.warning("The log does not say which callsign it is for. Type yours above.")
        return
    try:
        lat, lon, label = _where(grid, call, skimmers, None if grid else _own_place(log))
    except RuntimeError as exc:
        st.error(str(exc))
        return
    with read_slot:
        _what_was_read(log, name, call, label, counted.attrs["dupes"])
    home = (lat, lon)
    units, tiles = st.session_state.get("units_in", "mi"), "Street"
    _prefetch_places(log, skimmers, digest)

    progress_slot = st.empty()         # the loading panel: above the summary card while the page works, gone when it is done
    tiles_slot = st.empty()
    worked = _kept(digest, "worked", lambda: lc.worked_summary(log))
    contest = kc.contest_name(log)            # a contest log (N1MM writes CONTEST_ID) opens with its own section: run vs S&P, and your class on 3830
    if contest:                               # a contest log seldom has the state (the CWT exchange is a member number): no states tile, list or count
        worked = dict(worked, states=[], provinces=[], has_us=False, has_ca=False)
    summary = dict(summary, states=len(worked["states"]) + len(worked["provinces"]))      # US states and Canadian provinces only, not a foreign station's region codes
    days = sorted({f"{d:%Y%m%d}" for d in log["time"].dt.date})
    many = len(days) > MAX_DAYS              # a log of many days (a year of activations): its own short page, the video first, no RBN, WSPR or rate charts
    if many:
        cw = cw.iloc[0:0]
    park_cards, standing, rbn_now, sum_places, hl_shown, space_shown = [], None, None if cw.empty else "wait", None, False, False
    refs_p, refs_s = lc.pota_refs(counted), lc.sota_refs(counted)
    load_key = (digest, call, grid, _power_key(power), float(radius_km))
    loading = _LoadPanel(progress_slot, _load_header(log, call, len(counted)), _load_steps(refs_p, refs_s, contest, not cw.empty, len(days) <= MAX_DAYS),
                         show=st.session_state.get("log_loaded") != load_key)
    st.session_state["log_load_tick"] = loading.tick if loading.show else None
    bands_used = lc.bands_top_down(log)
    loading.done("log", f"{' '.join(bands_used) if len(bands_used) <= 3 else f'{len(bands_used)} bands'} · {len(days)} day{'s' if len(days) != 1 else ''}")

    def draw_summary():
        tiles_slot.html(lh.CSS + _summary_card(log, summary, worked, rep, call, label, power, park_cards, contest, standing, rbn_now, skimmers, home, sum_places))
    draw_summary()
    # The page is laid out in this order whatever order the work finishes in: who followed you, the session chart, the maps, the band
    # conditions, the progress of the RBN download, and last the comparison with RBN and the band conditions page. The log alone is drawn
    # first; the RBN spots are added to the chart, and the maps appear, when the spots have been read.
    glance_slot = st.empty()
    # The order of the page: what happened (the park, who worked you on more than one band, the highlights and the rate), who heard you (the session chart, the two
    # maps and, under them, the numbers by band), the share section (video, picture and text to post), the openings and the space weather, the signals, and last the
    # reference lists. Each group opens with a heading. The analysis comes first; a button under the summary card goes to the share section, one click away.
    slot_names = ["contest_slot", "overview_head", "pota_slot", "followers_slot", "highlights_slot", "heard_head", "chart_slot", "maps_slot", "reach_slot", "share_slot",
                  "open_head", "conditions_slot", "space_slot", "signal_head", "reports_slot", "work", "compare_slot", "ref_slot"]
    if many:                                  # many days: what you came for, the video, first; then the numbers across the days
        slot_names = ["share_slot", "highlights_slot"] + [n for n in slot_names if n not in ("share_slot", "highlights_slot")]
    slots = {n: st.container() for n in slot_names}
    (contest_slot, overview_head, pota_slot, followers_slot, highlights_slot, heard_head, chart_slot, maps_slot, reach_slot, share_slot, open_head, conditions_slot, space_slot,
     signal_head, reports_slot, work, compare_slot, ref_slot) = (slots[n] for n in ("contest_slot", "overview_head", "pota_slot", "followers_slot", "highlights_slot",
     "heard_head", "chart_slot", "maps_slot", "reach_slot", "share_slot", "open_head", "conditions_slot", "space_slot", "signal_head", "reports_slot", "work",
     "compare_slot", "ref_slot"))
    if contest:
        with contest_slot:
            st.html(lh.CSS + lh.section_heading_html("sec-contest", f"🏁 Contest · {contest}"))
            contest_verdict = st.empty()
            contest_chart = st.empty()
            contest_chart.caption("The run chart appears once the RBN spots have been read.")
            contest_compare = st.container()
            contest_years = st.container()
            contest_versus = st.container()
            contest_history = st.container()
    has_overview = bool(refs_p) or bool(refs_s)
    place_head = ("Parks and summits" if refs_p and refs_s else ("Summits" if len(refs_s) > 1 else "Summit") if refs_s else "Parks" if len(refs_p) > 1 else "Park")
    for slot, ident, title in ((overview_head, "sec-overview", place_head),
                               (heard_head, "sec-heard", "Who heard you" if not cw.empty else "Your session and who you worked"),
                               (open_head, "sec-reach", "Openings and reach"),
                               (signal_head, "sec-signals", "Signal comparison")):
        if ident == "sec-overview" and not has_overview:        # nothing under it (not a POTA or SOTA log): no empty heading
            continue
        if many and ident in ("sec-reach", "sec-signals"):       # many days: no openings, space weather or signal comparison under them
            continue
        with slot:
            st.html(lh.CSS + lh.section_heading_html(ident, title))
    home_cont = _home_continent(call)
    maps_hold = maps_slot.empty()
    if not cw.empty and st.session_state.get("log_maps_seen") != digest:        # only the first time: afterwards the maps stay on the page while it works
        maps_hold.caption("The maps appear here when the RBN spots have been read.")
    with followers_slot:
        st.html(_kept(digest, "followers", lambda: lh.CSS + lh.with_id(lh.followers_html(log, summary, many_days=many), "sec-hunters")))
        if len(rep) > lh.LADDER_ROWS:
            rest_k = rep["k"].iloc[lh.LADDER_ROWS:]
            lo_k, hi_k = int(rest_k.min()), int(rest_k.max())
            with st.expander(f"Show the other {len(rest_k)} station{'s' if len(rest_k) != 1 else ''} "
                             f"(worked on {lo_k}{'' if lo_k == hi_k else f' to {hi_k}'} bands)"):
                st.html(_kept(digest, "ladder_rest", lambda: lh.CSS + lh.ladder_rest_html(log)))
    with ref_slot:
        st.html(lh.CSS + lh.section_heading_html("sec-reference", "Reference"))
        shown_bands = lc.bands_top_down(log)
        with st.expander("What you worked, and what is still to work: countries, continents, states, provinces and zones"):
            st.html(_kept(digest, "worked_html", lambda: lh.CSS + lh.worked_html(worked, shown_bands, rows=worked["n_entities"])))
            still = _kept(digest, "still_to_work", lambda: lh.still_to_work_html(worked))
            if still:
                st.html(lh.CSS + still)
    with highlights_slot:
        def highlights(hl_places):
            hl_first, hl_far = hl.first_by_continent(hl_places, home_cont), hl.farthest_by_band(hl_places)
            dated = log["time"].dt.date.nunique() > 1                 # a log over more than one UTC day: a time of day comes twice, so it carries its date
            return lh.highlights_html(hl_first, hl_far, hl.highlight_lines(hl_first, hl_far, hl.repeat_contacts(log), dated), dated)
        hl_hold = st.empty()           # redrawn at the end with the places the contact maps looked up
        sum_places = _kept(digest, ("places", tuple(home)), lambda: lc.contact_places(log, home))
        def card(hl_places, n_found=0):        # many days: the numbers across the days in place of one session's highlights
            if many:
                word = "activations" if refs_p or refs_s else "days"
                units = st.session_state.get("units_in", "mi")
                return _kept(digest, ("many_days", tuple(home), n_found, units), lambda: lh.many_days_html(
                    hl.many_days_facts(counted), hl.farthest_by_band(hl_places), word, f"> {MAX_DAYS} days → no RBN, WSPR or space weather",
                    lh.score_html(hl.scorecard(counted, lc.worked_summary(counted), hl_places, home_cont), units)))
            return _kept(digest, ("highlights", tuple(home), home_cont) + ((n_found,) if n_found else ()), lambda: highlights(hl_places))
        hl_html = card(sum_places)
        if hl_html:
            hl_hold.html(lh.CSS + hl_html)
            hl_shown = True
        rate = None if many else _kept(digest, "rate_charts", lambda: hl.rate_charts(counted, BAND_COLORS))       # without dupes, as the tiles count
        if rate is not None:
            st.markdown("#### How fast the contacts came in")
            st.caption("Top: contacts / 10 min by band (▲ = first on a band) · Bottom: contacts / hour (on-air time)")
            st.html(lh.CSS + lh.band_key_html(rate["bands"]))
            rate_columns = st.columns([c["weight"] for c in rate["columns"]]) if len(rate["columns"]) > 1 else [st.container()]
            for rate_column, pair in zip(rate_columns, rate["columns"]):
                with rate_column:
                    st.altair_chart(pair["top"], width="stretch")
                    st.altair_chart(pair["bottom"], width="stretch")
            for line in _kept(digest, "rate_lines", lambda: hl.rate_lines(counted)):
                st.caption(line)
            if _kept(digest, "stretches", lambda: len(hl.stretches(log))) > 1:
                st.caption("The log has long pauses, so each stretch of activity has its own chart and its own date, as on the session chart; the pauses are not drawn.")
    placed_n = int((sum_places["c_source"] != "").sum()) if "c_source" in sum_places else 0
    loading.done("places", f"{placed_n:,} / {len(sum_places):,}")
    no_spots = pd.DataFrame({"spotter": [], "band": [], "snr": [], "time": pd.to_datetime([])})
    chart = chart_slot.empty()
    held_spots = st.session_state.get("log_spots")             # the spots read on an earlier click: the chart is drawn with them at once, and only once
    early = held_spots["spots"] if held_spots and held_spots["key"] == (digest, call) and not cw.empty else no_spots
    chart.html(_session_chart(digest, log, early))
    speed_hold = chart_slot.empty()        # one line on how fast you sent, under the session chart, once the RBN spots have been read
    with pota_slot:         # a POTA log opens with how its park compares; the card is laid out above the rest and filled once the session chart is drawn
        park_cards = _pota_cards(counted, call)
    if park_cards:
        loading.done("park", " ".join((refs_p + refs_s)[:4]))
    else:
        loading.skip("park", "no comparison")
    with share_slot:
        st.html(lh.CSS + lh.section_heading_html("sec-share", "Share this session", "Video for YouTube Shorts / Instagram Reels · picture + summary to post"))
        video_tab, picture_tab = st.tabs(["🎬 Video", "🖼️ Picture and summary"])
        with video_tab:
            video_hold = st.empty()          # filled at the end, once the RBN spots have been read and the stations placed
            video_hold.caption("The video appears here once the RBN spots have been read.")
        with picture_tab:
            picture_hold = st.empty()        # filled at the end, once the stations are placed as on the contact maps
            picture_hold.caption("The picture appears here once your contacts are placed on the map.")
    draw_summary()
    mode, zone = lc.condition_mode(log), _visitor_timezone()
    nearby = _nearby(digest, home, radius_km)          # the WSPR near you, fetched once for the session and shared by the band conditions and the comparison
    openings_note = None
    with conditions_slot:
        grid_of_conditions = _conditions(log, home, power, label, digest, radius_km, nearby) if len(days) <= MAX_DAYS else None
        if grid_of_conditions is not None and len(grid_of_conditions) > 0:
            openings_note = st.empty()
            openings_note.caption("How you used the openings is drawn once the RBN spots have been read (the first time a day can take a minute).")
    if grid_of_conditions is None:
        loading.fail("wspr", "WSPR did not answer")
    else:
        ev = grid_of_conditions.attrs.get("evidence") or {}
        loading.done("wspr", f"{int(ev.get('transmitters', 0)):,} stations · {int(ev.get('reports', 0)):,} reports" if ev else "")
    with reports_slot:      # who hears whom comes from the log alone, so it is drawn at once; not for a contest, where every report is 599
        balance = None if contest or many else _kept(digest, "balance", lambda: lh.balance_html(lc.reports_balance(log)))
        if balance:
            st.html(lh.CSS + balance)
    with space_slot:
        if len(days) <= MAX_DAYS:
            story_from, story_to = lstory.window(log)
            weather = _space_history(str(story_from), str(story_to))             # the days around the session: the session's own hours are cut from it
            asked = lstory.needs_donki(weather, log)                              # NASA is asked only when there was a storm to explain
            found = _donki_events(str(story_from), str(story_to)) if asked else None
            weather_html = lsh.space_html(lsp.facts(log, weather, home), BAND_COLORS, lstory.build(log, weather, found, asked))
            if weather_html:
                st.html(lh.CSS + lh.with_id(weather_html, "sec-space"))
                space_shown = True
                loading.done("space", "storm" if asked else "no storm")
            else:
                loading.skip("space", "no data")
    glance_slot.html(lh.CSS + _jumps(contest, park_cards, not cw.empty, rep, hl_shown, space_shown, None, many))
    with work:
        if len(days) > MAX_DAYS and not cw.empty:
            st.warning(f"This log spans {len(days)} days. Each day is a large file to read, so only logs of up to {MAX_DAYS} days are compared. "
                       "Export a shorter stretch.")
            cw = cw.iloc[0:0]
        failed = []
        live = []
        if cw.empty:
            spots, missing = no_spots, []
        else:
            spots, missing, failed, live = _rbn_spots(digest, call, days)
            place_old_skimmers(skimmers, spots["spotter"].unique())          # skimmers that have left RBN: their callbook home
        if failed:                                  # RBN's site did not answer: said plainly, and those days are left out like a day with no file
            names_failed = ", ".join(f"{pd.Timestamp(d):%d %b}" for d, _ in failed)
            st.warning(f"RBN's file for {names_failed} could not be read just now ({', '.join(sorted({why for _, why in failed}))}), so the parts of this page that "
                       "need it leave that day out. The facts from your log are above. Reload the page in a few minutes to try again.")
        if live:                                    # today, read from the live collector as on My spots
            names_live = ", ".join(f"{pd.Timestamp(d):%d %b}" for d, _ in live)
            notes = " ".join(n for _, n in live if n)
            st.caption(f":material/sensors: Your spots for {names_live} come from RBN's live feed, up to {pd.Timestamp.now(tz='UTC'):%H:%M} UTC. "
                       f"{notes + ' ' if notes else ''}"
                       "Which skimmers were listening (the counts in Where RBN heard you and the regions in the comparison) is only in RBN's daily file. "
                       + lc.rbn_ready_message([d for d, _ in live], _visitor_timezone(), "Load this log again then for those counts."))
    unread = missing + [d for d, _ in failed]         # the days with no RBN spots to compare, for whatever reason
    heard = lreach.session_spots(log, spots)          # the day's spots that belong to this log (not another outing that day): for the tile and the speed
    if cw.empty:                                      # more days than are read: the RBN parts are left out
        loading.skip("rbn", f"> {MAX_DAYS} days")
        loading.skip("compare", f"> {MAX_DAYS} days")
    elif len(unread) >= len(days):
        loading.fail("rbn", "RBN did not answer") if failed else loading.skip("rbn", "no RBN file yet")
    else:
        read_n = len(days) - len(unread)
        loading.done("rbn", f"{read_n} day{'s' if read_n != 1 else ''} · {lreach.reporter_count(heard):,} skimmers · {len(heard):,} reports")
    if not cw.empty:
        rbn_now = heard if len(unread) < len(days) else "none"
    if len(spots) and spots is not early:
        chart.html(_session_chart(digest, log, spots))
        speed = lh.speed_line(log, heard)
        if speed:
            speed_hold.markdown(f":material/speed: {speed}")
    if contest:
        with contest_chart.container():
            _contest_chart(log, heard if len(spots) else None)
        with contest_compare:
            standing = _contest_compare(log, call, heard if len(spots) else None, [d for d in days if d not in unread], digest)
        with contest_history:
            _contest_history(log, call, contest)
        with contest_years:
            verdict, rbn, opened = _contest_years(log, call, contest, home, radius_km, power, home_cont, standing, digest)
        with contest_versus:
            _contest_versus(log, contest, heard if len(spots) else None, opened, home_cont)
        top = _verdict_lines(log, verdict, rbn, home_cont, opened)
        if top:
            contest_verdict.html('<div style="border-left:4px solid #F26B2A;background:rgba(242,107,42,.08);padding:8px 12px;border-radius:6px;font-size:.95rem;'
                                 f'margin:2px 0 10px;line-height:1.55">{"<br>".join(top)}</div>')
        mine = (standing or {}).get("standing")
        if mine:
            loading.done("contest", f"{lc._ordinal(mine['rank'])} / {mine['entries']:,} · {mine['class']}")
        else:
            loading.skip("contest", "not found")
    reach_hold = reach_slot.empty()            # "Where RBN heard you": drawn once the skimmers that were listening have been counted
    if not cw.empty and len(unread) < len(days):
        reach_hold.caption("Counting the skimmers that were reporting while you were on each band…")
    if openings_note is not None:   # the openings, with the skimmers that spotted you now the spots have been read (or are known to be missing)
        openings_note.empty()
        with conditions_slot:
            _openings_section(grid_of_conditions, log, home, power, mode, zone, radius_km, skimmers, digest, home_cont, spots, not cw.empty and len(unread) < len(days))
        loading.done("openings")
    elif grid_of_conditions is not None:
        loading.skip("openings", "no WSPR")
    draw_summary()
    result = None
    with work:
        if not cw.empty:
            if missing:
                when = lc.rbn_ready_message(missing, _visitor_timezone())
                names = ", ".join(f"{pd.Timestamp(d):%d %b}" for d in missing)
                if len(missing) < len(days):
                    st.caption(f"RBN has no file for {names} yet, so that part of the log is left out of the comparison. {when}")
            loaded = log[~log["time"].dt.strftime("%Y%m%d").isin(unread)]
            if loaded[loaded["mode"] == "CW"].empty:
                if missing:                                  # a day that could not be read was said above
                    st.warning(f"RBN has no file for {names} yet. {when} The facts from the log alone are above.")
            elif spots.empty:
                if not failed:
                    st.warning(f"RBN has no spots for {call} on {'that day' if len(days) == 1 else 'those days'}. Check the callsign above: it must "
                               "match what you sent (a /P or /M counts). The facts here come from the log alone.")
            else:
                signature = _signature(raw, power, call, grid, spots, radius_km)
                held = st.session_state.get("log_result")
                result = held["result"] if held and held["signature"] == signature else None
                if result is None:
                    result = _run(loaded, spots, skimmers, home, power, label, radius_km, nearby)
                    if result is not None:
                        st.session_state["log_result"] = {"signature": signature, "result": result}
    if result is not None:
        o = result["overall"]
        loading.done("compare", f"{int(o.get('match_rx', 0)):,} skimmers · {int(o.get('matches', 0)):,} matches" if lc.SHOW_STRENGTH else "")
    elif not cw.empty and len(spots) and len(unread) < len(days):
        loading.fail("compare", "could not finish")
    else:
        loading.skip("compare", "no RBN spots")
    if not cw.empty:
        with reach_hold.container():
            _reach_card(cw, log, spots, skimmers, home, days, unread, [d for d, _ in live])
    st.session_state["log_maps_seen"] = digest
    with maps_hold.container():
        _maps_section(log, result, spots, skimmers, home, label, call, tiles, units, digest, lc.spots_link(call, grid, log))
    with video_hold.container():
        placed = _video_section(log, spots, skimmers, home, call, grid, digest, units)
    found = _looked_up(placed)
    best_places = _kept(digest, ("places", tuple(home), len(found)), lambda: lc.contact_places(log, home, looked_up=found))
    if found:                  # the highlights again, from the same places as the contact maps
        hl_html = card(best_places, len(found))
        if hl_html:
            hl_hold.html(lh.CSS + hl_html)
    contest_facts = None
    if contest:
        contest_facts = {"name": contest, "run": kc.run_summary(log), "skimmers": lreach.reporter_count(heard) if len(spots) else 0,
                         "standing": (standing or {}).get("standing"), "signal": (standing or {}).get("signal")}
    with picture_hold.container():
        _picture_section(log, summary, worked, call, park_cards, rep, best_places, home, digest, contest_facts)
    sum_places = best_places
    draw_summary()
    glance_slot.html(lh.CSS + _jumps(contest, park_cards, not cw.empty, rep, hl_shown, space_shown, result, many))
    loading.done("maps")
    st.session_state.pop("log_load_tick", None)          # a map redrawn later by a click has no panel to report to
    if loading.finish():                      # the page is done: next time it is drawn (a click) there is no panel
        st.session_state["log_loaded"] = load_key
    if result is None:
        return
    with compare_slot:
        shown = set(result["bands"].loc[result["bands"]["contacts"] >= 3, "band"])          # the bands that have a bar below
        table = lc.match_table(result["matches"])
        table = table[table["Band"].isin(shown)].reset_index(drop=True)
        if not lc.SHOW_STRENGTH:                 # the strength against WSPR is off the page for now (log_check.SHOW_STRENGTH): contacts and skimmers only
            st.html(lh.CSS + lh.band_table_html(result["bands"], strength=False))
        else:
            o = result["overall"]
            st.html(lh.CSS + lh.signal_intro_html(lc.TYPICAL_OFFSET_DB, o, power))
            st.html(lh.CSS + lh.band_table_html(result["bands"]))
            with st.expander("How this estimate works: the steps, the power, the mode and a worked example"):
                example = lh.signal_example(table)
                if example and result.get("power_by_band"):
                    example["power_w"] = result["power_by_band"].get(example["band"])         # the power that band was worked out for, when the log changed power
                st.html(lh.CSS + lh.signal_method_html(power, "CW", lc.TYPICAL_OFFSET_DB, example, cond.MODES))
            if len(table):
                with st.expander(f"The {len(table)} receiver-band comparisons behind these bars ({table['Receiving station'].nunique()} receiving stations)"):
                    st.caption("One row for each band and receiving station (a comparison). A station that was matched in more than one stretch of the log has more than one match in its row; in the bars a skimmer still counts once, however many rows it has.")
                    st.dataframe(table, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(table)))
            st.caption(f"Striped = < {lc.MIN_MATCHES} skimmers → a hint only")
