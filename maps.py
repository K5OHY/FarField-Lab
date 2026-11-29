"""The interactive map of who heard you (Folium): paths, dots, popups with each station's history, and the headline numbers."""
import re

import folium
import numpy as np
import pandas as pd
from functools import lru_cache

# The map library (folium, on branca) compiles a fresh copy of the same small page template for every popup, icon and tooltip it makes. The text of
# each template is fixed (what changes between markers is filled in when the map is drawn), so each one is compiled once and reused: on a log with a few
# hundred stations that took about a second off every band's map. A template is only read when drawing, so sharing it is safe.
import branca.element as _branca_element
from functools import lru_cache as _lru_cache

_JinjaTemplate = _branca_element.Template


@_lru_cache(maxsize=512)
def _compiled(source):
    return _JinjaTemplate(source)


def _template(source, *args, **kwargs):
    return _compiled(source) if not args and not kwargs and isinstance(source, str) else _JinjaTemplate(source, *args, **kwargs)


_branca_element.Template = _template


from geographiclib.geodesic import Geodesic

import cw_speed
from compare_stats import locate as skimmer_location, receiver_table
from ui_common import BAND_COLORS, KM_PER_MILE, RBN_SNR_SCALE, TILE_STYLES, _ESRI_ATTR, esc, snr_color, snr_radius


# --------------------------------------------------------------------- geometry

@lru_cache(maxsize=20000)
def _distance_km(lat1, lon1, lat2, lon2):
    return Geodesic.WGS84.Inverse(lat1, lon1, lat2, lon2)["s12"] / 1000


def distance_km(a, b):
    return _distance_km(float(a[0]), float(a[1]), float(b[0]), float(b[1]))


@lru_cache(maxsize=20000)
def _great_circle(lat1, lon1, lat2, lon2, num_points):
    line = Geodesic.WGS84.InverseLine(lat1, lon1, lat2, lon2)
    pts, last_lon = [], None
    for i in range(num_points + 1):
        pos = line.Position(i * line.s13 / num_points)
        lon = pos["lon2"]
        if last_lon is not None:
            if lon - last_lon > 180:
                lon -= 360
            elif lon - last_lon < -180:
                lon += 360
        last_lon = lon
        pts.append((pos["lat2"], lon))
    return tuple(pts)


def great_circle(start, end, num_points=50):
    """Points along the great circle, with longitudes unwrapped so lines don't jump across the antimeridian. Remembered, because the
    same receiver's path is asked for several times while a map is drawn, and again each time the page redraws."""
    return list(_great_circle(float(start[0]), float(start[1]), float(end[0]), float(end[1]), num_points))


# -------------------------------------------------------------------------- map

def lon_near(lon, ref_lon):
    """`lon` shifted by a multiple of 360 to sit within 180 degrees of `ref_lon`. The map repeats sideways, and
    paths are drawn on the copy of the world nearest the home station, so markers must be placed there too."""
    return ref_lon + (lon - ref_lon + 180) % 360 - 180


def spot_history_svg(g, gid_seed, w=240, h=100, scale=RBN_SNR_SCALE):
    """Small SNR-over-time chart for one skimmer's repeat spots: a shaded line, its own vertical
    scale (so a narrow swing still fills the chart), coloured on the map's absolute SNR scale so it
    reads as an extension of the dots, with the best spot highlighted. Points are spaced by actual
    elapsed time (not by count), so a gap in testing shows up as a gap, and a day change is labelled
    instead of silently folding into the same HH:MM axis as everything else."""
    g = g.sort_values("time").reset_index(drop=True)
    times, snrs = list(g["time"]), list(g["snr"])         # plain lists: going row by row through the table was most of a popup's time (one is drawn for every skimmer)
    n = len(g)
    pad_l, pad_r, pad_t, pad_b = 8, 8, 22, 18
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    lo, hi = g["snr"].min(), g["snr"].max()
    span = max(hi - lo, 1)
    span_s = (times[-1] - times[0]).total_seconds() or 1
    multi_day = len({t.date() for t in times}) > 1
    fmt = "%d %b %H:%M" if multi_day else "%H:%M"

    if n == 1:
        xs = [pad_l + plot_w / 2]
    else:
        xs = [pad_l + ((t - times[0]).total_seconds() / span_s) * plot_w for t in times]
    ys = [pad_t + plot_h - ((v - lo) / span) * plot_h * 0.82 - plot_h * 0.09 for v in snrs]
    peak_i = int(g["snr"].values.argmax())
    peak_color = snr_color(hi, scale)

    day_breaks = []
    if multi_day:
        prev_date = times[0].date()
        for x, t in zip(xs, times):
            if t.date() != prev_date:
                day_breaks.append((x, t))
                prev_date = t.date()

    path_d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    area_d = f"{path_d} L {xs[-1]:.1f},{pad_t + plot_h:.1f} L {xs[0]:.1f},{pad_t + plot_h:.1f} Z"
    gid = "snrgrad_" + re.sub(r"[^A-Za-z0-9]", "", gid_seed)
    defs = (f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="{peak_color}" stop-opacity="0.5"/>'
            f'<stop offset="100%" stop-color="{peak_color}" stop-opacity="0.02"/></linearGradient></defs>')

    # Skip a date label that would land on the peak's own value label (same collision that motivated
    # day tabs in the first place) - the dashed line alone still marks the boundary, and every date
    # is named on its own tab besides.
    peak_x = xs[peak_i]
    breaks = "".join(
        f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t + plot_h:.1f}" stroke="currentColor" '
        f'stroke-opacity="0.25" stroke-dasharray="2 2"/>'
        + (f'<text x="{x:.1f}" y="{pad_t - 2}" font-size="7.5" text-anchor="middle" fill="currentColor" '
           f'opacity="0.6">{t:%d %b}</text>' if abs(x - peak_x) > 16 else "")
        for x, t in day_breaks)

    points, labels = [], []
    for i, (x, y, when, snr) in enumerate(zip(xs, ys, times, snrs)):
        color, is_peak = snr_color(snr, scale), i == peak_i
        r = 5.5 if is_peak else 3.4
        glow = f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r + 4}" fill="{color}" opacity="0.25"/>' if is_peak else ""
        points.append(f'{glow}<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{color}" stroke="#fff" '
                       f'stroke-opacity="{0.85 if is_peak else 0}" stroke-width="1.2">'
                       f'<title>{when:{fmt}} UTC &middot; {snr:.0f} dB</title></circle>')
        if is_peak or i in (0, n - 1):
            labels.append(f'<text x="{x:.1f}" y="{y - (9 if is_peak else 8):.1f}" '
                           f'font-size="{9.5 if is_peak else 8.5}" font-weight="{700 if is_peak else 400}" '
                           f'text-anchor="middle" fill="{color if is_peak else "currentColor"}" '
                           f'opacity="{1 if is_peak else 0.65}">{snr:.0f}</text>')
    time_labels = (f'<text x="{xs[0]:.1f}" y="{h - 4}" font-size="8" fill="currentColor" opacity="0.5">'
                   f'{times[0]:{fmt}}</text>'
                   f'<text x="{xs[-1]:.1f}" y="{h - 4}" font-size="8" text-anchor="end" fill="currentColor" '
                   f'opacity="0.5">{times[-1]:{fmt}}</text>')
    title = (f'<text x="{pad_l}" y="12" font-size="9.5" font-weight="600" fill="currentColor" '
             f'opacity="0.75">SNR over time</text>')

    return (f'<svg width="{w}" height="{h}" style="display:block;color:inherit;overflow:visible">{defs}{title}'
            f'<path d="{area_d}" fill="url(#{gid})" stroke="none"/>'
            f'<path d="{path_d}" fill="none" stroke="{peak_color}" stroke-width="1.6" stroke-opacity="0.55" '
            f'stroke-linejoin="round"/>' + breaks + "".join(points) + "".join(labels) + time_labels + "</svg>")


def _stats_line(g):
    return (f"{len(g)} spots &middot; median {g['snr'].median():.0f} dB &middot; "
            f"range {g['snr'].min():.0f}&ndash;{g['snr'].max():.0f} dB")


def _single_spot_html(row, scale=RBN_SNR_SCALE):
    """A lone spot has no trend to chart, but it still gets the same colour-coded strength cue as
    every dot on the map and every point in a multi-spot chart, instead of dropping to bare text."""
    color = snr_color(row["snr"], scale)
    return (f'<div style="display:flex;align-items:center;gap:9px;margin:4px 0 2px 0">'
            f'<span style="display:inline-block;width:15px;height:15px;border-radius:50%;flex:none;'
            f'background:{color};box-shadow:0 0 0 4px {color}2a"></span>'
            f'<span><b>{row["snr"]:.0f} dB</b> &middot; {row["time"]:%d %b %H:%M} UTC'
            + (f' &middot; {wpm}' if (wpm := cw_speed.label(row.to_frame().T)) else '') + '</span></div>')


MAX_DAY_TABS = 12  # beyond this, a row of date pills stops being useful; fall back to the compressed view


def _history_block(g, gid_seed, scale=RBN_SNR_SCALE):
    """Chart plus stats for one skimmer's (band's) spots. A burst of close-together spots inside a
    test spanning many days used to get compressed to a sliver on one shared axis - unreadable, and
    prone to a peak label landing on a date divider. Splitting into a same-style tab per day fixes
    both: each day's tab gets the full chart width to itself, at only that day's own time scale."""
    if len(g) == 1:
        return _single_spot_html(g.iloc[0], scale)

    days = sorted(g["time"].dt.date.unique())
    if len(days) == 1 or len(days) > MAX_DAY_TABS:
        return spot_history_svg(g, gid_seed, scale=scale) + _stats_line(g)

    gid = "daytabs_" + re.sub(r"[^A-Za-z0-9]", "", gid_seed)
    options = [("All", g)] + [(f"{d:%d %b}", g[g["time"].dt.date == d]) for d in days]
    inputs, tabs, panels, rules = [], [], [], []
    for i, (label, dg) in enumerate(options):
        inputs.append(f'<input type="radio" name="{gid}" id="{gid}_{i}" style="display:none"'
                      + (" checked>" if i == 0 else ">"))
        tabs.append(f'<label for="{gid}_{i}" id="{gid}_tab{i}" class="{gid}_tab">{label} ({len(dg)})</label>')
        if len(dg) > 1:
            panel_content = spot_history_svg(dg, f"{gid_seed}{i}", scale=scale) + _stats_line(dg)
        else:
            panel_content = _single_spot_html(dg.iloc[0], scale)
        panels.append(f'<div id="{gid}_panel{i}">{panel_content}</div>')
        rules.append(f'#{gid}_{i}:checked ~ #{gid}_tab{i} {{background:#8888}}')
        rules += [f'#{gid}_{i}:checked ~ #{gid}_panel{j} {{display:none}}' for j in range(len(options)) if j != i]
    style = (f'<style>.{gid}_tab {{display:inline-block;padding:2px 7px;margin:0 3px 6px 0;'
             f'border-radius:10px;font-size:10.5px;font-weight:600;cursor:pointer;background:#8883}}'
             + "".join(rules) + "</style>")
    return style + "".join(inputs) + '<div style="line-height:2.1">' + "".join(tabs) + "</div>" + "".join(panels)


def _band_panel_html(spotter, band, g, gid_seed, scale=RBN_SNR_SCALE):
    """One band's worth of content for a popup: frequency range, then the (possibly day-tabbed) history."""
    best = g.loc[g["snr"].idxmax()]
    freq_label = (f"{best['freq']:.1f} kHz" if g["freq"].nunique() == 1
                  else f"{g['freq'].min():.1f}&ndash;{g['freq'].max():.1f} kHz")
    wpm = cw_speed.label(g)
    sub = (f'<div style="opacity:.7;font-size:12px;margin:2px 0 6px 0">{esc(band)} &middot; {freq_label}'
           + (f' &middot; {wpm}' if wpm else '') + '</div>')
    return sub + _history_block(g, f"{gid_seed}{band}", scale)


def spot_popup_html(spotter, g, dist, units, scale=RBN_SNR_SCALE):
    """Popup for one skimmer, across every band it heard this session on. A single band renders
    directly; more than one gets small tab pills (pure CSS radio trick, no JS) so switching bands
    doesn't need a second marker fighting for the same map coordinate.

    The tabs use an id per label (not :nth-of-type sibling counting) so the "which tab is active"
    and "which panel to hide" rules stay simple, explicit ID selectors, which also beats needing
    !important: an unadorned base class rule sets the resting look, and each `#radio:checked ~
    #label` override rule outranks it on specificity alone because it includes an ID."""
    header = f"<b>{esc(spotter)}</b><br>{dist:,.0f} {esc(units)}"
    bands = sorted(g["band"].unique(), key=lambda b: -len(g[g["band"] == b]))  # busiest band first
    if len(bands) == 1:
        return header + "<br>" + _band_panel_html(spotter, bands[0], g, spotter, scale)

    gid = "bandtabs_" + re.sub(r"[^A-Za-z0-9]", "", spotter)
    base_style = (f'<style>.{gid}_tab {{display:inline-block;padding:3px 9px;margin:0 4px 6px 0;'
                  f'border-radius:12px;font-size:11.5px;font-weight:600;cursor:pointer;background:#8883}}')
    inputs, tabs, panels, rules = [], [], [], []
    for i, band in enumerate(bands):
        bg = g[g["band"] == band]
        inputs.append(f'<input type="radio" name="{gid}" id="{gid}_{i}" style="display:none"'
                      + (" checked>" if i == 0 else ">"))
        tabs.append(f'<label for="{gid}_{i}" id="{gid}_tab{i}" class="{gid}_tab">{esc(band)} ({len(bg)})</label>')
        panels.append(f'<div id="{gid}_panel{i}">{_band_panel_html(spotter, band, bg, spotter, scale)}</div>')
        rules.append(f'#{gid}_{i}:checked ~ #{gid}_tab{i} {{background:{BAND_COLORS.get(band, "#3388ff")}55}}')
        rules += [f'#{gid}_{i}:checked ~ #{gid}_panel{j} {{display:none}}' for j in range(len(bands)) if j != i]
    style = base_style + "".join(rules) + "</style>"
    return header + "<br>" + style + "".join(inputs) + "".join(tabs) + "".join(panels)


ZOOM_HINT = "Click the map, then use the mouse wheel to zoom. Click anywhere else and the wheel scrolls the page again."


def click_to_zoom(m):
    """The mouse wheel scrolls the page while the pointer passes over a map (so a map in the way never grabs the scroll), and
    zooms the map once the visitor has clicked or dragged it. Clicking anywhere outside the map takes the focus away from the map's
    frame, and the wheel goes back to scrolling the page. A map saved as its own page works the same way, with a click to switch the
    wheel on."""
    m.get_root().script.add_child(folium.Element(f"""
      window.addEventListener('load', function () {{
        var map = {m.get_name()};
        map.scrollWheelZoom.disable();
        map.on('mousedown', function () {{ map.scrollWheelZoom.enable(); }});
        window.addEventListener('blur', function () {{ map.scrollWheelZoom.disable(); }});
      }});"""))
    return m


def base_map(home, tiles):
    base, labels = TILE_STYLES[tiles]
    if base == "OpenStreetMap":
        return click_to_zoom(folium.Map(location=home, zoom_start=3, tiles=base, control_scale=True, scroll_wheel_zoom=False))
    m = click_to_zoom(folium.Map(location=home, zoom_start=3, tiles=None, control_scale=True, scroll_wheel_zoom=False))
    folium.TileLayer(base, attr=_ESRI_ATTR, name=tiles, max_zoom=16).add_to(m)
    if labels:
        folium.TileLayer(labels, attr=_ESRI_ATTR, name="Labels", overlay=True, max_zoom=16).add_to(m)
    return m


def reach_map(points, contacts, home, band, tiles="Street"):
    """A heat map of where the WSPR receivers that decoded the stations near you on one band were (log_check.reach_points: the more half hours a place decoded them, the hotter),
    with your station as a star and your contacts on the band as white dots. Framed on all of them, and never tighter than a region."""
    from folium.plugins import HeatMap
    m = base_map(home, tiles)
    heat = [[float(r.lat), float(r.lon), float(r.windows)] for r in points.itertuples()]
    if heat:
        HeatMap(heat, radius=22, blur=18, min_opacity=0.35, gradient={0.2: "#3b4cc0", 0.45: "#2bb3c0", 0.65: "#7bd36b", 0.82: "#f5d142", 1.0: "#e8452c"}).add_to(m)
    folium.Marker(home, icon=folium.Icon(icon="star", color="red"), tooltip="You").add_to(m)
    seen = [tuple(home)]
    for c in contacts.itertuples():
        if pd.notna(c.c_lat) and pd.notna(c.c_lon):
            folium.CircleMarker((float(c.c_lat), float(c.c_lon)), radius=4, color="#111111", weight=1.5, fill=True, fill_color="#ffffff", fill_opacity=1,
                                tooltip=f"{esc(str(c.call))} on {esc(band)}").add_to(m)
            seen.append((float(c.c_lat), float(c.c_lon)))
    seen += [(float(r.lat), float(r.lon)) for r in points.itertuples()]
    lats, lons = [p[0] for p in seen], [p[1] for p in seen]
    fit_to(m, [(min(lats) - 2, min(lons) - 3), (max(lats) + 2, max(lons) + 3)])
    return m


def park_map(lat, lon, name, tiles="Street"):
    """A small map of one park: a green dot at its position, framed on about ten kilometres around it."""
    m = base_map((lat, lon), tiles)
    folium.CircleMarker((lat, lon), radius=9, color="#ffffff", weight=2, fill=True, fill_color="#2e8b57", fill_opacity=1, tooltip=esc(name)).add_to(m)
    fit_to(m, [(lat - 0.04, lon - 0.06), (lat + 0.04, lon + 0.06)])
    return m


def p2p_map(own, parks, tiles="Street", noun="park"):
    """A map of the park (or summit) the log was made from and the others its contacts were at: `own` is (lat, lon, label), `parks` is log_check.park_to_park's table. A green
    dot for your park, and for each other park or summit a line and a dot in the colour of each band worked there (a place worked on several bands gets a dot for each, fanned
    round it), with its reference and name, the stations and when on hover, and a legend of the bands shown. A place that is not known is left off. Framed on all of them,
    and never tighter than a few km."""
    import math
    m = base_map(own[:2], tiles)
    placed = parks[parks["lat"].notna()] if len(parks) else parks
    paths = {r.ref: great_circle(own[:2], (r.lat, r.lon), 40) for r in placed.itertuples()}
    ends = [p[-1] for p in paths.values()]
    lats, lons = [own[0]] + [e[0] for e in ends], [own[1]] + [e[1] for e in ends]
    ring = max(0.004, 0.02 * max(max(lats) - min(lats), (max(lons) - min(lons)) * 0.6))       # how far a dot is fanned from its place, in degrees
    shown = {}
    for r in placed.itertuples():
        end = paths[r.ref][-1]
        bands = list(r.by_band.items())
        for i, (band, info) in enumerate(bands):
            colour = BAND_COLORS.get(band, "#888888")
            at = end
            if len(bands) > 1:
                angle = -math.pi / 2 + 2 * math.pi * i / len(bands)
                at = (end[0] + ring * math.sin(angle) * -1, end[1] + ring * math.cos(angle) / max(0.3, math.cos(math.radians(end[0]))))
            line = paths[r.ref][:-1] + [at]
            folium.PolyLine(line, color=colour, weight=2.5, opacity=0.7).add_to(m)
            calls = ", ".join(info["calls"][:4]) + (f" and {len(info['calls']) - 4} more" if len(info["calls"]) > 4 else "")
            when = f"{info['first']:%H:%M}" + (f"–{info['last']:%H:%M}" if info["last"] != info["first"] else "") + " UTC"
            tip = (f"<b>{esc(r.ref)}</b> {esc(r.name)}<br>{esc(calls)} on <b>{esc(band)}</b><br>{info['contacts']} contact{'s' if info['contacts'] != 1 else ''}, {when}")
            folium.CircleMarker(at, radius=5.5 + min(3.5, info["contacts"] ** 0.5), color="#ffffff", weight=2, fill=True, fill_color=colour, fill_opacity=1, tooltip=tip).add_to(m)
            shown[band] = colour
    folium.CircleMarker(own[:2], radius=9, color="#ffffff", weight=2, fill=True, fill_color="#2e8b57", fill_opacity=1, tooltip=esc(own[2])).add_to(m)
    if shown:
        order = sorted(shown, key=_band_order)
        keys = "".join(f'<span style="display:inline-block;margin:0 8px 2px 0;white-space:nowrap"><i style="display:inline-block;width:11px;height:11px;border-radius:50%;'
                       f'background:{shown[b]};border:1.5px solid #fff;box-shadow:0 0 0 1px rgba(0,0,0,.35);vertical-align:-1px"></i> {esc(b)}</span>' for b in order)
        m.get_root().html.add_child(folium.Element(
            '<div style="position:fixed;right:8px;top:8px;z-index:9999;background:rgba(255,255,255,.88);color:#222;padding:4px 8px;border-radius:6px;font:12px sans-serif;'
            f'max-width:75%;box-shadow:0 1px 4px rgba(0,0,0,.3)">{keys}</div>'))
    pad_lat, pad_lon = max(0.03, 0.08 * (max(lats) - min(lats))), max(0.04, 0.08 * (max(lons) - min(lons)))
    fit_to(m, [(min(lats) - pad_lat, min(lons) - pad_lon), (max(lats) + pad_lat, max(lons) + pad_lon)])
    return m


def _band_order(band):
    """The position of a band from the lowest frequency up, for lists of bands."""
    from log_check import _rank
    return _rank(band)


def fit_to(m, bounds):
    """Zoom the map to show every point in `bounds`. A map in a hidden Streamlit tab has zero size when it loads,
    so Leaflet would fit to nothing and zoom all the way in; fit again the moment the map becomes visible."""
    m.fit_bounds(bounds, padding=(30, 30))
    pts = [[float(lat), float(lon)] for lat, lon in bounds]
    m.get_root().script.add_child(folium.Element(f"""
      window.addEventListener('load', function () {{
        var map = {m.get_name()}, el = map.getContainer(), lastWidth = 0;
        new ResizeObserver(function () {{
          var w = el.clientWidth;
          if (w > 0 && lastWidth === 0) {{ map.invalidateSize(); map.fitBounds({pts}, {{padding: [30, 30]}}); }}
          lastWidth = w;
        }}).observe(el);
      }});"""))


def build_map(spots, skimmers, home, home_label, callsign, show_all, tiles, units, farthest,
              title=None, fit_spots=None, scale=RBN_SNR_SCALE, noun="skimmer", contacts=None, show_spots=True, contact_paths=True,
              view=None, show_legend=True):
    """`title` replaces the callsign in the legend; `fit_spots` also frames those spots in the view,
    so two maps can share the same extent. `scale` is the (weak, strong) SNR range the colours span;
    `noun` is what the stations that heard you are called (skimmer for RBN, receiver for WSPR). `contacts` are the stations you worked
    (from a log): a table with call, band, time, lat, lon, rst_rcvd, rst_sent, s and place, drawn as diamonds coloured by the report they
    gave you. With show_spots False only the contacts are drawn, and with contact_paths False they are drawn without the dotted paths.
    `view` is a list of points to frame instead of the ones drawn, so two maps can show exactly the same area. `show_legend` False leaves
    out the key, for a small map."""
    k = KM_PER_MILE if units == "mi" else 1
    if not show_spots:
        spots, show_all, farthest = spots.iloc[0:0], False, None
    m = base_map(home, tiles)

    if show_all:
        layer = folium.FeatureGroup(name=f"All {noun}s", show=True)
        for call, (lat, lon) in skimmers.items():
            folium.CircleMarker((lat, lon_near(lon, home[1])), radius=2, color="#555", weight=1, fill=True,
                                fill_opacity=0.6, tooltip=call).add_to(layer)
        layer.add_to(m)

    lines = folium.FeatureGroup(name="Paths", show=True)
    dots = folium.FeatureGroup(name=f"{noun.capitalize()}s (sized/coloured by best SNR)", show=True)
    bounds = [home]

    # One path per skimmer per band it reached on (so each band it hit still gets its own colour)...
    for (spotter, band), g in spots.groupby(["spotter", "band"], sort=False):
        loc = skimmer_location(spotter, skimmers)
        if loc is None:
            continue
        path = great_circle(home, loc)
        bounds.extend([path[0], path[-1]])
        folium.PolyLine(path, color=BAND_COLORS.get(band, "#3388ff"), weight=2, opacity=0.75).add_to(lines)

    # ...but one marker per skimmer, full stop, across every band. Grouping by band too would put a
    # skimmer heard on both 20m and 40m back at the original bug: two markers stacked on the exact
    # same coordinate, only the top one clickable. A multi-band popup gets its own tabs instead.
    groups = sorted(spots.groupby("spotter", sort=False), key=lambda kv: kv[1]["snr"].max())
    for spotter, g in groups:  # weakest-best skimmer first so strong dots draw on top
        loc = skimmer_location(spotter, skimmers)
        if loc is None:
            continue
        end = great_circle(home, loc)[-1]
        bounds.append(end)
        best_snr = g["snr"].max()

        folium.CircleMarker(
            end,
            radius=snr_radius(best_snr, scale),
            color=snr_color(best_snr, scale), weight=1.5, opacity=0.8, fill=True,
            fill_color=snr_color(best_snr, scale), fill_opacity=0.55,
            popup=folium.Popup(spot_popup_html(spotter, g, distance_km(home, loc) / k, units, scale), max_width=290),
        ).add_to(dots)

    lines.add_to(m)
    dots.add_to(m)
    has_contacts = contacts is not None and len(contacts) > 0
    if has_contacts:
        bounds.extend(_contacts_layer(m, contacts, home, k, units, contact_paths))

    if fit_spots is not None:
        for spotter in fit_spots["spotter"].unique():
            loc = skimmer_location(spotter, skimmers)
            if loc:
                bounds.append(great_circle(home, loc)[-1])

    far_loc =skimmer_location(farthest, skimmers) if farthest else None
    if far_loc:
        far_end = great_circle(home, far_loc)[-1]
        folium.CircleMarker(
            far_end, radius=18, color="#e11d48", weight=3, dash_array="6 6", fill=False,
            tooltip=folium.Tooltip(f"Farthest: {esc(farthest)} · {distance_km(home, far_loc) / k:,.0f} {esc(units)}",
                                   permanent=True, direction="top", offset=(0, -14)),
        ).add_to(m)

    folium.Marker(
        home, icon=folium.Icon(icon="star", color="red"),
        popup=f"{esc(callsign)}<br>{esc(home_label)}", tooltip=f"{esc(callsign)} ({esc(home_label)})",
    ).add_to(m)

    if view:
        bounds = [home] + list(view)
    if len(bounds) > 1:
        fit_to(m, bounds)
    folium.LayerControl(collapsed=True).add_to(m)

    bands_present = spots["band"].value_counts() if len(spots) or not has_contacts else contacts.drop_duplicates(["call", "band"])["band"].value_counts()
    rows = "".join(
        f'<div><span style="display:inline-block;width:18px;height:4px;background:{BAND_COLORS.get(b, "#3388ff")};'
        f'margin-right:6px;vertical-align:middle;border-radius:2px"></span>{esc(b)} <span style="opacity:.6">({n})</span></div>'
        for b, n in sorted(bands_present.items(), key=lambda kv: list(BAND_COLORS).index(kv[0]) if kv[0] in BAND_COLORS else 99)
    )
    snr_key = "".join(
        f'<div style="text-align:center;width:26px"><div style="height:24px;display:flex;align-items:center;justify-content:center">'
        f'<span style="display:block;border-radius:50%;border:1.5px solid {snr_color(db, scale)};'
        f'width:{2 * snr_radius(db, scale):.0f}px;height:{2 * snr_radius(db, scale):.0f}px;'
        f'background:{snr_color(db, scale)}88"></span></div>'
        f'<div style="opacity:.75">{db}{"+" if db == scale[1] else ""}</div></div>'
        for db in (int(round(x)) for x in np.linspace(scale[0], scale[1], 5)))
    spot_head = f" &middot; {len(spots)} spots" if len(spots) else ""
    snr_part = (f'<div style="margin:8px 0 4px;font-weight:600">SNR (dB)</div>'
                f'<div style="display:flex;justify-content:space-between;width:130px">{snr_key}</div>') if len(spots) else ""
    contact_key = _contact_key(contacts) if has_contacts else ""
    legend = f"""
    <div style="position:fixed;bottom:34px;right:12px;z-index:9999;background:rgba(255,255,255,.92);
      padding:10px 12px;border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.3);
      font:12px/1.5 system-ui,sans-serif;color:#222">
      <b>{esc(title or callsign)}</b>{spot_head}<div style="margin:6px 0 2px;font-weight:600">Band</div>{rows}{snr_part}{contact_key}
    </div>"""
    if show_legend:
        m.get_root().html.add_child(folium.Element(legend))
    return m


CONTACT_SCALE = (3, 9)  # the S digit of the report they gave you, from S3 (weak) to S9 (strong), on the same colours as the SNR dots


def _contact_popup(call, rows, km, units):
    """The popup of one station you worked: `rows` are its contacts (dicts with band, time, rst_rcvd, rst_sent and place), shown in time order."""
    lines = "".join(f'<tr><td style="padding-right:8px">{esc(r["band"])}</td><td style="padding-right:8px">{r["time"]:%H:%M}Z</td>'
                    f'<td style="padding-right:8px">{esc(r["rst_rcvd"] or "-")}</td><td>{esc(r["rst_sent"] or "-")}</td></tr>'
                    for r in sorted(rows, key=lambda r: r["time"]))
    return (f'<div style="font:12px/1.4 system-ui,sans-serif"><b>{esc(call)}</b> &middot; {km:,.0f} {esc(units)}'
            f'<table style="margin-top:4px;border-collapse:collapse"><tr style="opacity:.65"><td>Band</td><td>Time</td><td>They gave</td>'
            f'<td>You gave</td></tr>{lines}</table><div style="opacity:.6;margin-top:4px">Shown at the {esc(rows[0]["place"])}</div></div>')


def _contacts_layer(m, contacts, home, k, units, paths=True):
    """The stations you worked: a dotted path for each band, and one diamond for each station (not each contact), coloured by the best
    report they gave you. Returns the points to fit the view to. The contacts are gone through as plain records, grouped in the order they
    first appear: a table operation for each of several hundred stations was most of the time a band's map took."""
    lines = folium.FeatureGroup(name="Paths to stations you worked", show=True)
    marks = folium.FeatureGroup(name="Stations you worked (coloured by the report they gave you)", show=True)
    bounds = []
    has_bands = "bands_worked" in contacts
    by_path, by_call = {}, {}
    for r in contacts.to_dict("records"):
        by_path.setdefault((r["call"], r["band"]), r)
        by_call.setdefault(r["call"], []).append(r)
    for (call, band), r in by_path.items():
        path = great_circle(home, (float(r["lat"]), float(r["lon"])))
        bounds.extend([path[0], path[-1]])
        if paths:
            folium.PolyLine(path, color=BAND_COLORS.get(band, "#3388ff"), weight=1.8, opacity=0.85, dash_array="2 6").add_to(lines)
    for call, rows in by_call.items():
        first = rows[0]
        loc = (float(first["lat"]), float(first["lon"]))
        end = great_circle(home, loc)[-1]
        reports = [r["s"] for r in rows if r["s"] == r["s"]]                       # a report missing from the log is not a report
        best = max(reports) if reports else float("nan")
        colour = snr_color(best, CONTACT_SCALE) if best == best else "#8a8f98"        # the report they gave you; grey when the log has none
        worked_on = int(first["bands_worked"]) if has_bands else 0
        ring = has_bands and worked_on >= 2                                          # a black ring: worked on more than one band
        icon = folium.DivIcon(html=f'<div style="width:13px;height:13px;background:{colour};border:2px solid #fff;'
                                   f'box-shadow:{"0 0 0 2.5px #111," if ring else ""}0 0 3px rgba(0,0,0,.7);transform:rotate(45deg)"></div>',
                              icon_size=(13, 13), icon_anchor=(7, 7))
        n = len(rows)
        on = f" \u00b7 worked on {worked_on} band{'s' if worked_on != 1 else ''}" if has_bands else ""
        folium.Marker(end, icon=icon, tooltip=f"{esc(call)} \u00b7 {n} contact{'s' if n != 1 else ''}{on}",
                      popup=folium.Popup(_contact_popup(call, rows, distance_km(home, loc) / k, units), max_width=280)).add_to(marks)
    lines.add_to(m)
    marks.add_to(m)
    return bounds


def _contact_key(contacts):
    """The legend part for the stations you worked."""
    swatches = "".join(f'<span style="display:inline-block;width:10px;height:10px;background:{snr_color(s, CONTACT_SCALE)};'
                       f'transform:rotate(45deg);margin:0 7px"></span>' for s in (3, 5, 7, 9))
    n = contacts["call"].nunique()
    return (f'<div style="margin:8px 0 3px;font-weight:600">Stations you worked ({n})</div>'
            f'<div>{swatches}</div><div style="opacity:.7">report they gave you, S3 to S9</div>')


def compute_stats(spots, skimmers, home):
    best = (0.0, None)
    for spotter in spots["spotter"].unique():
        loc = skimmer_location(spotter, skimmers)
        if loc:
            d = distance_km(home, loc)
            if d > best[0]:
                best = (d, spotter)
    return {
        "spots": len(spots),
        "skimmers": spots["spotter"].map(lambda c: str(c).split("-")[0].upper()).nunique(),   # one with several receivers (W1AW-1, W1AW-2) counts once, as the page's text does
        "max_km": best[0],
        "farthest": best[1],
        "max_snr": spots["snr"].max(),
        "avg_snr": spots["snr"].mean(),
    }


def _single_points(spots, locs, home):
    """Points for the one-antenna world map: one per receiver and band, coloured by band when several are loaded."""
    frames = []
    for band, g in spots.groupby("band"):
        t = receiver_table(g, locs, home)
        if len(t):
            frames.append(pd.DataFrame({"km": t["km"].to_numpy(), "bearing": t["bearing"].to_numpy(), "group": "single",
                                        "gap": np.nan, "snr_a": t["snr"].to_numpy(), "snr_b": np.nan,
                                        "color": BAND_COLORS.get(band, "#8a8f98")}))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        columns=["km", "bearing", "group", "gap", "snr_a", "snr_b", "color"])
