"""The share video on the Log page: your session played back as a short video to post (YouTube Shorts, Instagram Reels and the like), with titles,
a clock, the bands and a closing card, and a picture of the whole session's map. It shows one thing at a time: the stations you worked (from the log),
or the RBN skimmers that heard you, each with the other's count in the corner. The RBN hears CW, so a log with no CW contacts has no RBN video and no
RBN numbers, and only the CW spots are used.

Everything is drawn in the browser on one canvas (the dark Esri map, the night side and the sun, great-circle paths that grow out and burst at the far
end, labels for the farthest stations, with the day slowed down for them). Save video draws it one frame at a time and the browser's own video
encoder (WebCodecs) turns the frames into H.264, written here into a plain MP4 whose header holds the true length (the YouTube app reads the length
from it; the browser's screen recorder leaves it at 0). A browser without the encoder records the canvas as it plays instead. Either way the video is
made on the visitor's own computer or phone and nothing is sent anywhere. The camera is planned for the whole session before it plays, so it moves slowly and every far
station lands in the picture. The length chosen is the whole video, title cards included.

A station worked is placed as the contact maps place it. Its report (RST) is not used: logged reports are often a default."""
import json
import math

import pandas as pd

import log_check as lc
from compare_stats import locate as skimmer_location
from conditions import latlon_to_maidenhead
from log_highlights import stretches
from rbn_data import country_continent, country_location
from maps import distance_km
from replay import glow_colour
from ui_common import BAND_COLORS, RBN_SNR_SCALE, WSPR_SNR_SCALE, snr_color, snr_radius

DX_KM = 4000            # a skimmer this far away is DX (the page has the same figure): its every spot is sent ("beats"), for the ring and the count
QUIET_MIN = 60          # My spots: a station heard again on a band within this many minutes keeps its path lit; only after a longer pause is a new
                        # path drawn (WSPR can be 18,000 spots a day). The counts still take every spot.
MARGIN_MIN = 15         # RBN spots this many minutes before the first contact and after the last are played too (a CQ before the first answer)
CUT_MIN = 3             # a log of several stretches (two days of an activation): the video minutes between one stretch and the next, whatever the
                        # hours cut out between them; the clock then jumps to the next stretch's real time and a card says the date
EQUINOX = pd.Timestamp("2026-03-20")      # a log of many days played as one day: every contact at its time of day on this date, so the night side is
                                          # the equinox's (day and night equal everywhere), between the seasons the contacts came from


def busiest_stretch(log):
    """The stretch of the log with the most contacts (a pause of some hours starts a new stretch, as on the rate charts), as (first contact, last contact,
    how many stretches the log has); None for an empty log. A log of two outings makes a video of the busier one, not of the hours between them."""
    parts = stretches(log)
    if not parts:
        return None
    counts = [int(((log["time"] >= a) & (log["time"] <= b)).sum()) for a, b in parts]
    best = max(range(len(parts)), key=counts.__getitem__)
    return parts[best][0], parts[best][1], len(parts)


def _country(call):
    info = country_location(call)
    return info[2] if info else ""


def _with_continents(d, call):
    """The video's data with the continent of each country in it (`conts`) and of your own station (`homeCont`): a label goes to the first
    station heard (or worked) on a continent other than your own."""
    names = set(d["countries"].values()) | {q[6] for q in d["qsos"]}
    d["conts"] = {n: c for n in sorted(names) if n and (c := country_continent(n))}
    d["homeCont"] = country_continent(_country(call)) or ""
    return d


def _naive(times):
    """Times as UTC with no time zone attached, so the log's and RBN's can be compared."""
    times = pd.to_datetime(times)
    return times.dt.tz_convert("UTC").dt.tz_localize(None) if getattr(times.dt, "tz", None) is not None else times


def _where_from(log):
    """The park or summit the log was made from, as it is written on the video ('POTA US-2989', 'SOTA W5T/GU-018'), or ''."""
    parks = lc.pota_refs(log)
    if parks:
        return "POTA " + ", ".join(parks[:2])
    summits = lc.sota_refs(log)
    return "SOTA " + summits[0] if summits else ""


def stretch_labels(log):
    """Each stretch of the log (a pause of some hours starts a new one), as it is named in the video's choice: '22 Nov 14:02–16:31 UTC · 48 QSOs'."""
    out = []
    for a, b in stretches(log):
        n = int(((log["time"] >= a) & (log["time"] <= b)).sum())
        end = f"{b:%H:%M}" if a.date() == b.date() else f"{b:%d %b %H:%M}"
        out.append(f"{a:%d %b %H:%M}–{end} UTC · {n} QSO{'s' if n != 1 else ''}")
    return out


def _span_text(days):
    """The dates a video covers: '3 Dec 2026', '2–3 Dec 2026', '30 Nov – 1 Dec 2026'."""
    a, b = min(days), max(days)
    if a == b:
        return f"{a.day} {a:%b %Y}"
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}–{b.day} {b:%b %Y}"
    return f"{a.day} {a:%b} – {b.day} {b:%b %Y}" if a.year == b.year else f"{a.day} {a:%b %Y} – {b.day} {b:%b %Y}"


def one_day_note(log):
    """What the video says of a log played as one day: '47 activations as one day' (a park or summit log), else '47 days as one day'."""
    n = log["time"].dt.date.nunique()
    return f"{n} {'activations' if _where_from(log) else 'days'} as one day"


def video_data(log, spots, places, skimmers, home, call, units="mi", grid="", antenna="", stretch=None, one_day=False):
    """What the video plays, as plain data for the page: every stretch of the log (a pause of some hours starts a new one) played one after
    another with the hours between them cut out, or only stretch number `stretch`; their contacts that could be placed (`places` is indexed by
    callsign with lat, lon and source, as the contact maps use) and, when they have CW contacts, the CW RBN spots of `spots` from MARGIN_MIN
    minutes before each stretch's first contact to MARGIN_MIN after its last, at the skimmers that can be placed. Times are minutes of the video
    from the start; `segs` gives, for each stretch, the video minute it starts at and its real start in minutes after `start`, so the clock and the
    night side show real time. None when no contact can be placed.

    `one_day`: a log of many days (a year of activations) played as one day: every contact at its time of day (UTC), whatever its date, from the
    day's first contact to its last with nothing cut, the night side the equinox's (EQUINOX), no RBN; the titles say the real dates."""
    note, real_days = "", None
    if one_day and len(log):
        note, real_days = one_day_note(log), {t.date() for t in log["time"]}
        log = log.assign(time=EQUINOX + (log["time"] - log["time"].dt.floor("D")))
        spots, stretch = None, None
    parts = stretches(log)
    if not parts:
        return None
    if stretch is not None:
        parts = [parts[stretch]]
    if one_day:
        parts = [(log["time"].min(), log["time"].max())]
    inside = pd.Series(False, index=log.index)
    for first, last in parts:
        inside |= (log["time"] >= first) & (log["time"] <= last)
    part = log[inside]
    modes = sorted({str(m).strip().upper() for m in part["mode"] if str(m).strip()})
    places = places[~places.index.duplicated()] if places is not None and len(places) else pd.DataFrame(columns=["lat", "lon", "source"])

    if spots is None or spots.empty or "CW" not in modes:      # RBN hears CW: no CW contacts, no RBN
        sp, when = pd.DataFrame(columns=["spotter", "band", "snr"]), pd.Series([], dtype="datetime64[ns]")
    else:
        when = _naive(spots["time"])
        margin = pd.Timedelta(minutes=MARGIN_MIN)
        near = pd.Series(False, index=spots.index)
        for first, last in parts:
            near |= ((when >= first - margin) & (when <= last + margin)).values
        keep = near & spots["snr"].notna()
        if "tx_mode" in spots.columns:                         # a known other mode (RTTY) is left out; a spot with no mode is taken as CW
            keep &= spots["tx_mode"].astype(str).str.upper().eq("CW") | spots["tx_mode"].isna()
        sp, when = spots[keep.values], when[keep.values]
    # each stretch from its first contact (or an earlier CQ spotted) to its last contact (or a later spot); in the video they follow one another
    # CUT_MIN minutes apart
    bounds = []
    for first, last in parts:
        w = when[(when >= first - pd.Timedelta(minutes=MARGIN_MIN)) & (when <= last + pd.Timedelta(minutes=MARGIN_MIN))] if len(when) else when
        bounds.append((min([first] + ([w.min()] if len(w) else [])).floor("min"), max([last] + ([w.max()] if len(w) else []))))
    start = bounds[0][0]
    segs, at = [], 0.0
    for a, b in bounds:
        segs.append([round(at, 2), round((a - start).total_seconds() / 60, 2)])
        at += (b - a).total_seconds() / 60 + CUT_MIN

    def vmin(t):
        k = max(i for i, (a, _) in enumerate(bounds) if a <= t) if t >= bounds[0][0] else 0
        return round(segs[k][0] + (t - bounds[k][0]).total_seconds() / 60, 2)

    rows, where, far = [], {}, {}
    for spotter, band, snr, t in zip(sp["spotter"], sp["band"], sp["snr"], when):
        if spotter not in where:
            loc = skimmer_location(spotter, skimmers)
            where[spotter] = None if loc is None else [round(float(loc[0]), 3), round(float(loc[1]), 3)]
            if loc is not None:
                far[spotter] = round(distance_km(home, loc), 1)
        if where[spotter] is None:
            continue
        rows.append([vmin(t), spotter, band, int(round(float(snr)))])
    rows.sort()
    skim = {c: p for c, p in where.items() if p is not None and any(r[1] == c for r in rows)}

    qsos = []
    pota = part["pota_ref"] if "pota_ref" in part else pd.Series([""] * len(part), index=part.index)
    for qcall, t, band, p2p, state, country in zip(part["call"], part["time"], part["band"], pota, part["state"], part["country"]):
        if qcall not in places.index:
            continue
        w = places.loc[qcall]
        lat, lon = float(w["lat"]), float(w["lon"])
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        far["Q:" + qcall] = round(distance_km(home, (lat, lon)), 1)
        qsos.append([vmin(t), qcall, band, round(lat, 3), round(lon, 3), 1 if p2p else 0,
                     country or _country(qcall), str(w.get("source", "") or ""), state or ""])
    qsos.sort()
    if not qsos:
        return None

    order = list(BAND_COLORS)
    bands = sorted({r[2] for r in rows} | {q[2] for q in qsos}, key=lambda b: order.index(b) if b in order else 99)
    lo, hi = (min(r[3] for r in rows), max(r[3] for r in rows)) if rows else (0, 0)
    return _with_continents({"call": call, "file": call.replace("/", "-") or "log", "ref": _where_from(log), "grid": grid or latlon_to_maidenhead(*home), "segs": segs, "dates": _span_text(real_days or {t.date() for t in part["time"]}), "oneDay": note,
            "home": [round(float(home[0]), 4), round(float(home[1]), 4)], "start": start.strftime("%Y-%m-%dT%H:%M:00Z"), "modes": modes, "units": units,
            "antenna": antenna, "bands": bands, "colors": {b: glow_colour(BAND_COLORS.get(b, "#3388ff")) for b in bands},
            "places": skim, "countries": {c: _country(c.split("-")[0]) for c in skim}, "snrLow": lo,
            "dots": [[snr_color(s, RBN_SNR_SCALE), round(snr_radius(s, RBN_SNR_SCALE), 1)] for s in range(lo, hi + 1)], "spots": rows, "qsos": qsos,
            "km": {c: d for c, d in far.items() if c in skim or c.startswith("Q:")}}, call)


SPOTS_VIDEO_DAYS = 2      # My spots plays up to two days whole: a contest weekend (CQ WW is 48 hours)


def spots_outings(times):
    """The outings in a set of spots, oldest first: (first, last, spots) for each stretch (a pause of some hours starts a new one, as on the
    Log page), whole up to two days (a contest weekend); of a longer one (a WSPR station on all week), its busiest two UTC days in a row."""
    t = _naive(pd.Series(times)).dropna().sort_values().reset_index(drop=True)
    out = []
    for a, b in stretches(pd.DataFrame({"time": t})):
        part = t[(t >= a) & (t <= b)]
        if b - a > pd.Timedelta(days=SPOTS_VIDEO_DAYS):
            per_day = part.dt.floor("D").value_counts()
            first = max(per_day.index, key=lambda d: sum(per_day.get(d + pd.Timedelta(days=k), 0) for k in range(SPOTS_VIDEO_DAYS)))
            part = part[(part >= first) & (part < first + pd.Timedelta(days=SPOTS_VIDEO_DAYS))]
        out.append((part.min(), part.max(), len(part)))
    return out


def busiest_outing(times):
    """The number of the outing (spots_outings) with the most spots, which the My spots video opens on; None when there are no spots."""
    parts = spots_outings(times)
    return max(range(len(parts)), key=lambda i: parts[i][2]) if parts else None


def busiest_spots(times):
    """The stretch of spots the My spots video opens on: the busiest outing (spots_outings). (first, last) or None."""
    parts, k = spots_outings(times), busiest_outing(times)
    return None if k is None else parts[k][:2]


def outing_labels(times):
    """Each outing as it is named in the My spots video's choice: '10 Dec 17:11–22:21 UTC · 1,034 spots'."""
    out = []
    for a, b, n in spots_outings(times):
        end = f"{b:%H:%M}" if a.date() == b.date() else f"{b:%d %b %H:%M}"
        out.append(f"{a:%d %b %H:%M}–{end} UTC · {n:,} spot{'s' if n != 1 else ''}")
    return out


def spots_video_data(spots, locs, home, call, kind="RBN", units="mi", grid="", antenna="", outing=None):
    """What the My spots video plays: the spots alone, with no log, from one outing (spots_outings: number `outing`, the busiest when None) or
    from all of them when `outing` is "all", played one after another with the hours between cut out (`segs`, as on the Log page's video),
    at the skimmers or WSPR receivers that can be placed. A station's spots on one band go as one row [first minute, station, band, best SNR, last minute] until a pause
    of QUIET_MIN minutes, so a busy WSPR day stays light; "hits" keeps the minute of every spot on each band, so the counts stay whole, and
    "beats" every spot of a DX station ([minute, station, band]), so each repeat shows and its count is whole. None
    when no spot can be placed."""
    if spots is None or spots.empty:
        return None
    sp = spots[spots["snr"].notna()]
    when = _naive(sp["time"])
    parts = spots_outings(when)
    if not parts:
        return None
    if outing != "all":
        k = busiest_outing(when) if outing is None else outing
        parts = [parts[min(max(int(k), 0), len(parts) - 1)]]
    keep = pd.Series(False, index=sp.index)
    for a, b, _ in parts:
        keep |= ((when >= a) & (when <= b)).values
    sp, when = sp[keep.values], when[keep.values]
    bounds = [(a.floor("min"), b) for a, b, _ in parts]
    start = bounds[0][0]
    segs, at = [], 0.0                 # each outing in turn, CUT_MIN video minutes apart: the clock then jumps to its real time
    for a, b in bounds:
        segs.append([round(at, 2), round((a - start).total_seconds() / 60, 2)])
        at += (b - a).total_seconds() / 60 + CUT_MIN

    def vmin(t):
        k = max(i for i, (a, _) in enumerate(bounds) if a <= t) if t >= bounds[0][0] else 0
        return round(segs[k][0] + (t - bounds[k][0]).total_seconds() / 60, 2)

    def seg_of(m):
        return max(i for i, (v, _) in enumerate(segs) if v <= m) if m >= 0 else 0

    where, groups, hits, far, beats = {}, {}, {}, {}, []
    for spotter, band, snr, t in sorted(zip(sp["spotter"], sp["band"], sp["snr"], when), key=lambda r: r[3]):
        if spotter not in where:
            loc = skimmer_location(spotter, locs)
            where[spotter] = None if loc is None else [round(float(loc[0]), 3), round(float(loc[1]), 3)]
            if loc is not None:
                far[spotter] = round(distance_km(home, loc), 1)
        if where[spotter] is None:
            continue
        m, snr = vmin(t), int(round(float(snr)))
        hits.setdefault(band, []).append(int(m))
        if far[spotter] >= DX_KM and kind != "WSPR":           # WSPR repeats every two minutes: rings would never stop
            beats.append([m, spotter, band])
        g = groups.setdefault((spotter, band), [])
        if g and m - g[-1][4] < QUIET_MIN and seg_of(m) == seg_of(g[-1][4]):     # never across a cut: the player clears the paths there
            g[-1][3], g[-1][4] = max(g[-1][3], snr), m
        else:
            g.append([m, spotter, band, snr, m])
    rows = sorted(r for g in groups.values() for r in g)
    if not rows:
        return None
    wspr = kind == "WSPR"
    if wspr:
        modes = ["WSPR"]
    else:
        modes = sorted({str(m).strip().upper() for m in sp.get("tx_mode", pd.Series(dtype=str)).dropna() if str(m).strip()}) or ["CW"]
    skim = {c: p for c, p in where.items() if p is not None}
    order = list(BAND_COLORS)
    bands = sorted({r[2] for r in rows}, key=lambda b: order.index(b) if b in order else 99)
    lo, hi = min(r[3] for r in rows), max(r[3] for r in rows)
    scale = WSPR_SNR_SCALE if wspr else RBN_SNR_SCALE
    return _with_continents({"call": call, "file": call.replace("/", "-") or "spots", "ref": "", "grid": grid or latlon_to_maidenhead(*home),
            "dates": _span_text({t.date() for t in when}), "segs": segs,
            "home": [round(float(home[0]), 4), round(float(home[1]), 4)], "start": start.strftime("%Y-%m-%dT%H:%M:00Z"), "modes": modes, "units": units,
            "antenna": antenna, "bands": bands, "colors": {b: glow_colour(BAND_COLORS.get(b, "#3388ff")) for b in bands},
            "places": skim, "countries": {c: _country(c.split("-")[0]) for c in skim}, "snrLow": lo,
            "dots": [[snr_color(s, scale), round(snr_radius(s, scale), 1)] for s in range(lo, hi + 1)], "spots": rows, "qsos": [],
            "hits": hits, "beats": beats, "km": {c: far[c] for c in skim}, "kind": "WSPR" if wspr else "RBN", "first": parts[0][0].strftime("%H:%M"), "last": parts[-1][1].strftime("%H:%M"), "outings": len(parts)}, call)


def video_page(data):
    """The player as a page of its own (for an iframe): the canvas, and a bar with Play, Show (contacts or RBN), the length, the shape, the
    antenna line, the slow-down for DX, Save video and the two map pictures."""
    return _PAGE.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))


# The player. It was tried out as a test page first; see the module's note for what it does.
_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Replay video test</title>
<style>
  :root { --bg: #05070d; --ink: #e8eefc; --muted: #8b97b5; --accent: #1E5BFF; }
  html, body { margin: 0; background: var(--bg); color: var(--ink); font-family: system-ui, "Segoe UI", Roboto, sans-serif; overflow: hidden; }
  body { display: flex; flex-direction: column; height: 640px; }      /* the height is set to fit the window (fitFrame) */
  #stage { flex: 1; min-height: 0; min-width: 0; display: flex; align-items: center; justify-content: center; padding: 6px 0; position: relative; }
  /* on a wide screen the buttons stand in a column beside a tall or square video, where there is room, instead of under it */
  body.side { flex-direction: row; }
  body.side #bar { width: 280px; flex: none; flex-direction: column; flex-wrap: nowrap; align-items: stretch; justify-content: center;
                   border-top: none; border-left: 1px solid #1b2340; padding: 12px 16px; overflow-y: auto; }
  body.side #bar label:not(.chk) { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  body.side #bar select, body.side #bar input:not([type=checkbox]) { width: 160px; box-sizing: border-box; }
  #guide { position: absolute; pointer-events: none; }
  #out { max-width: 100%; max-height: 100%; box-shadow: 0 0 0 1px #1b2340; background: #1c1f26; }
  #bar { min-height: 64px; display: flex; gap: 10px; align-items: center; justify-content: center;
         flex-wrap: wrap; padding: 6px 12px; box-sizing: border-box; background: #070b17; border-top: 1px solid #1b2340; font-size: 14px; }
  button, select, input { font: inherit; color: var(--ink); background: #121a33; border: 1px solid #2a3560; border-radius: 6px; padding: 6px 10px; }
  button { cursor: pointer; }
  button.primary { background: var(--accent); border-color: var(--accent); }
  button:disabled, select:disabled { opacity: .5; cursor: default; }
  #status { color: var(--muted); }
  #status a { color: #7fb0ff; }
</style>
</head>
<body>
<div id="stage"><canvas id="out"></canvas><canvas id="guide"></canvas></div>
<div id="bar">
  <button id="play" class="primary">Play</button>
  <label id="showL">Show <select id="show"><option value="qso" selected>Contacts (my log)</option><option value="rbn">RBN (who heard me)</option><option value="both">Side by side (contacts + RBN)</option></select></label>
  <label>Length <select id="len"><option value="15">15 s</option><option value="20" selected>20 s</option><option value="30">30 s</option><option value="45">45 s</option><option value="60">60 s</option></select></label>
  <label>Shape <select id="shape"><option value="tall" selected>Tall 9:16 (Shorts, Reels)</option><option value="square">Square</option><option value="wide">Wide 16:9</option></select></label>
  <label>Antenna <input id="ant" value="" size="16" placeholder="optional, e.g. EFHW at 30 ft"></label>
  <label id="whereL">Park / place <input id="where" value="" size="16" placeholder="optional, e.g. POTA US-2989"></label>
  <label class="chk"><input type="checkbox" id="slow" checked> Slow down for DX</label>
  <label title="Clean: the paths and dots alone. Standard: a ring for each band and each repeat, and counts where there is room. Full: a count on every DX station">Map detail <select id="detail"><option value="clean">Clean</option><option value="std" selected>Standard</option><option value="full">Full</option></select></label>
  <label class="chk" title="A short card under the map when something stands out: a new continent, the farthest so far, a DX station on another band"><input type="checkbox" id="labels" checked> Cards for big moments</label>
  <label class="chk" title="Only on this screen: it is never in the saved video or picture"><input type="checkbox" id="guideOn"> Show where YouTube and Instagram put their buttons</label>
  <button id="save">Save video</button>
  <button id="picQ">Save QSO map picture</button>
  <button id="picR">Save RBN map picture</button>
  <button id="picB">Save side-by-side picture</button>
  <span id="status"></span>
</div>
<script>window.REPLAY = __DATA__;</script>
<script>
const D = window.REPLAY;
document.getElementById("ant").value = D.antenna || "";
const TILE = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/";
const HILL = "https://server.arcgisonline.com/ArcGIS/rest/services/Elevation/World_Hillshade_Dark/MapServer/tile/";    // the shape of the land, close in
const LABELS = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/"; // town names, close in
const SHAPES = { tall: [1080, 1920], square: [1080, 1080], wide: [1920, 1080] };
let INTRO = 2.8, OUTRO = 5;                // seconds of title card before the day plays, and of closing card after (shorter for a short video)
const DX_KM = 4000;                        // a skimmer this far away is DX
const FADE = 30, DX_FADE = 90, GLOW = 6;   // minutes of the day: a path fades out over FADE after its newest spot; it glows for GLOW
let GROW = 0.6, DX_GROW = 1.6;             // seconds a path takes to grow out (the app uses 0.6)
const POP = 0.55, RING = 1.1;              // seconds the dot's burst and its ring take
let MOMENT = 4.2; const SLOW = 0.15, GAP = 5;  // a DX moment: how long, how slow the day runs, seconds at least between two
// The DX moments a video has room for: a short one gets the few farthest new DX skimmers, a long one more, so the slow-downs take about
// a third of the chosen length on top of it.
let chosen = new Set(), NEWBAND = new Map();     // the DX stations that get a stop; the DX stations on another band that get one (key: call|band)
let STORY = new Set();
// The video's one place milestone (RBN spots only): a DX country heard by 2 or more receivers that together reach more bands than any
// one of them, at the spot that does it ("Canary Islands · 2 receivers · 5 bands"). It gets a card but no slow-down; at most one a video,
// so a contest weekend (Germany alone has dozens of receivers) gets one, not dozens: the most bands, then the farthest.
let PLACE = null;
function placeMilestone() {
  if (MODE !== "rbn") return null;
  const by = {}, seen = new Set(); let best = null;
  for (const { m, call, band } of BEATS) {
    const ct = countryOf(call);
    if (!ct || !isDx(call)) continue;
    const g = by[ct] || (by[ct] = { calls: new Map(), bands: new Set() });
    const mine = g.calls.get(call) || new Set(); g.calls.set(call, mine);
    const grows = !g.bands.has(band); mine.add(band); g.bands.add(band);
    const most = Math.max(...[...g.calls.values()].map(b => b.size));
    if (!grows || g.calls.size < 2 || g.bands.size < 3 || g.bands.size <= most || seen.has(call + "|" + band)) continue;
    seen.add(call + "|" + band);
    const c = { m, call, band, key: call + "|" + band, place: ct, receivers: g.calls.size, bands: g.bands.size, d: dist[call] };
    if (!best || c.bands > best.bands || (c.bands === best.bands && c.d > best.d)) best = c;
  }
  return best;
}                           // the day's story: those stations and the farthest. Only they get a count by the dot, and a bold ring
function timing(len) {
  INTRO = Math.min(2.8, 1.2 + len * 0.04); OUTRO = Math.min(9, 2 + len * 0.11);        // the closing card: 3.7 s in a 15 s video, 8.6 s in a minute
  MOMENT = Math.min(4.2, 1.8 + len * 0.055);                                            // a stop: 2.6 s in a 15 s video, 4.2 s from 45 s
  DX_GROW = Math.min(1.6, MOMENT * 0.4); GROW = len < 30 ? 0.45 : 0.6;
  const rate = LAST / Math.max(4, len * 0.6);
  // the camera's plan in minutes of the day, scaled so its moves take about the same time on screen however fast the day plays
  const P = [Math.round(Math.max(12, rate * 1.3)), Math.round(Math.max(15, rate * 1.6)), Math.round(Math.max(25, rate * 3.2))];
  if (BOTH) {                     // side by side: each map picks its own stops (half as many, as both slow the one day), one camera for both
    for (const L of LANES) { laneLoad(L); pickStops(len, rate, 0.5); laneSave(L); }
    laneLoad(LANES[0]); plan = makePlan(...P, UNION.ev, UNION.near, UNION.wd);
  } else { pickStops(len, rate, 1); plan = makePlan(...P); }
}
function pickStops(len, rate, share) {
  const firstDx = new Set(EV.map(e => e.call).filter(c => dist[c] >= DX_KM));
  const k = Math.max(1, Math.round(share * 0.3 * len / (MOMENT * 0.7)));
  // farthest first, skipping one that comes too soon after another already picked (the video would have no time between them)
  const spacing = 1.2 * rate, firstAt = {};
  for (const { m, call } of EV) if (!(call in firstAt)) firstAt[call] = m;
  // Two kinds of stop: a DX station that sets a record (see record()) when it first comes, and a DX station heard on another band ("heard me
  // on 2 bands"). Your farthest DX contact always gets one; then the farthest of all the others, of either kind.
  const recs = recordsOf(EV), byFar = [...firstDx].filter(c => recs.has(c)), q = byFar.find(isQ), cand = [], seenB = {};
  for (const c of byFar) if (c !== q) cand.push({ m: firstAt[c], d: dist[c], call: c });
  for (const { m, call, band } of BEATS) {
    const s = seenB[call] || (seenB[call] = new Set());
    if (s.size && !s.has(band)) cand.push({ m, d: dist[call], key: call + "|" + band, n: s.size + 1 });
    s.add(band);
  }
  cand.sort((a, b) => b.d - a.d || a.m - b.m);
  const stops = [];
  for (const c of q ? [{ m: firstAt[q], d: dist[q], call: q }, ...cand] : cand) {
    if (stops.length >= k) break;
    if (stops.every(o => Math.abs(o.m - c.m) >= spacing)) stops.push(c);
  }
  chosen = new Set(stops.filter(s => s.call).map(s => s.call));
  NEWBAND = new Map(stops.filter(s => s.key).map(s => [s.key, s.n]));
  PLACE = placeMilestone();
  STORY = new Set([...chosen, ...[...NEWBAND.keys()].map(key => key.split("|")[0]), far[0], qfar[0], PLACE && PLACE.call].filter(Boolean));
}
const rad = Math.PI / 180;
const [HLAT, HLNG] = D.home;
const START = Date.parse(D.start);
// A log of several stretches plays them one after another with the hours between cut out: SEGS gives, for each, the video minute it starts at
// and its real start (minutes after START), so the clock and the night side keep real time; DATES names the days the video covers.
const SEGS = D.segs || [[0, 0]];
const segAt = m => { let k = 0; while (k + 1 < SEGS.length && SEGS[k + 1][0] <= m) k++; return k; };
const realMs = m => { const k = segAt(m); return START + (m - SEGS[k][0] + SEGS[k][1]) * 60000; };
const NICE = { "Fed. Rep. of Germany": "Germany" };
// Each station you worked is a place of its own ("Q:" + call), beside the skimmers, so the paths, distances and the camera cover both.
const isQ = c => c.startsWith("Q:"), name = c => isQ(c) ? c.slice(2) : c;
const CONT_NAMES = { NA: "North America", SA: "South America", EU: "Europe", AF: "Africa", AS: "Asia", OC: "Oceania", AN: "Antarctica" };
const CONTS = D.conts || {}, HOME_CONT = D.homeCont || "";
const QINFO = {};
for (const [m, call, band, lat, lon, p2p, country, source, state] of D.qsos) {
  D.places["Q:" + call] = [lat, lon]; D.countries["Q:" + call] = country;
  QINFO["Q:" + call] = { source, state, p2p: (QINFO["Q:" + call] || {}).p2p || !!p2p };
}
// A video shows one or the other: your contacts (MODE "qso") or the RBN spots (MODE "rbn"). EV is that one timeline; LAST, the bands,
// the places framed all through and the whole-day frame follow it (set by setMode).
const ALL = {
  rbn: D.spots.map(([m, call, band, snr, end]) => ({ m, call, band, snr, q: false, end: end === undefined ? m : end })),
  qso: D.qsos.map(([m, call, band, , , p2p]) => ({ m, call: "Q:" + call, band, snr: 0, q: true, p2p: !!p2p, end: m })).sort((a, b) => a.m - b.m),
};
// My spots has no log: spots alone (ONLY), from the RBN or WSPR (D.kind). Its rows each stand for a station heard on a band until a pause, and
// HITS holds the minute of every spot on each band, so the counts take every spot.
const ONLY = D.qsos.length === 0, WSPR = D.kind === "WSPR", NOUN = WSPR ? "receivers" : "skimmers", HITS = D.hits || null;
const TOTAL = HITS ? Object.values(HITS).reduce((a, l) => a + l.length, 0) : D.spots.length;
const KIND = WSPR ? "wspr" : "rbn";
const NEAR_DOT = WSPR ? 0.55 : 1;           // WSPR: hundreds of receivers close to home, so their dots and rings are smaller and do not run together
const placeLine = () => { const w = document.getElementById("where"); return (w && w.value.trim()) || D.ref; };
// The other kind's running count goes in the corner too: skimmers heard so far in the contacts video, contacts so far in the RBN video.
// No CW in the log means no RBN at all (the RBN hears CW): pick.py then sends no spots, and the RBN choices are hidden.
const ONE = D.oneDay || "";          // a log of many days played as one day: '47 activations as one day'; the night side is the equinox's
const HAS_RBN = D.spots.length > 0, MODES = (D.modes || ["CW"]).join(" / ");
const base = c => c.toUpperCase();          // every receiver counts: W1AW-1 and W1AW-2 are two, each with its own reports, as the app's pages count them
const SKIM_FIRST = Object.values(D.spots.reduce((o, [m, c]) => (base(c) in o ? o : { ...o, [base(c)]: m }), {})).sort((a, b) => a - b);
const QSO_MIN = D.qsos.map(q => q[0]).sort((a, b) => a - b);
const upTo = (list, m) => { let lo = 0, hi = list.length; while (lo < hi) { const k = (lo + hi) >> 1; if (list[k] <= m) lo = k + 1; else hi = k; } return lo; };   // how many of a sorted list are <= m
let MODE = "qso", EV = ALL.qso, LAST = 1, BANDS = D.bands, near = [], wholeDay = null;
// Side by side (BOTH): the contacts and the RBN spots, each on a map of its own, playing the same day under one clock, one title and one
// camera (so a place is at the same spot on both). Each map's own state (its timeline, paths, counts, stops) is a LANE, swapped in to tick
// or draw it; PANELS are where the two maps sit; UNION is both timelines together, for the shared camera.
let BOTH = false, LANES = [], PANELS = [], UNION = null;
let placeShown = false, endSpot = null, begun = new Set();      // begun: the stations, and station|band, whose first path has started;      // the place milestone's card has come; where the closing card sits (worked out once)
let BEATS = [], FULL = new Map();           // every spot (or contact) of a DX station, in order; and each one's bands with their counts, the whole day
// A DX station heard on more than one band: a ring for each band round its dot, the first band innermost, so the bands read at a glance
// however busy the map is (lines on one route would cover each other)
const RING_GAP = 8, COUNTS_MAX = 6;
// Standard detail keeps the map calm: a story station always gets its marks; any other only while it touches none drawn so far
// (its rings' circle and its count's box, with a little gap), and no more than COUNTS_MAX of them. Clean and Full need no room.
function roomFor(det) {
  const circles = [], boxes = [], m = 6 * U; let extra = 0;
  return (story, x, y, r, box) => {
    if (det === "std" && !story) {
      if (extra >= COUNTS_MAX) return false;
      if (circles.some(([cx, cy, cr]) => Math.hypot(x - cx, y - cy) < r + cr + m)) return false;
      if (box && boxes.some(b => box[0] < b[2] + m && box[2] + m > b[0] && box[1] < b[3] + m && box[3] + m > b[1])) return false;
      extra++;
    }
    circles.push([x, y, r]); if (box) boxes.push(box);
    return true;
  };
}
function bandRings(c, t, a, r0, w = 3.5) {
  const [x, y] = scr(...gc[c][64]); let i = 0;
  for (const b of t.keys()) { ctx.beginPath(); ctx.arc(x, y, (r0 + i * RING_GAP) * U, 0, 7); ctx.strokeStyle = D.colors[b]; ctx.lineWidth = w * U; ctx.globalAlpha = a; ctx.stroke(); i++; }
  ctx.globalAlpha = 1;
}
const tallyOf = list => { const t = new Map(); for (const { call, band } of list) { const b = t.get(call) || new Map(); b.set(band, (b.get(band) || 0) + 1); t.set(call, b); } return t; };
const QFADE = 45;                           // minutes a contact's path stays (a DX contact: DX_FADE)

// ---- distances, places and the great-circle paths, worked out once ----
function km(a, b) {
  const [la1, lo1] = a.map(x => x * rad), [la2, lo2] = b.map(x => x * rad);
  const h = Math.sin((la2 - la1) / 2) ** 2 + Math.cos(la1) * Math.cos(la2) * Math.sin((lo2 - lo1) / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(h));
}
const unwrap = (lng, ref) => lng - 360 * Math.round((lng - ref) / 360);
const dist = {}, gc = {};
for (const [c, p] of Object.entries(D.places)) {
  dist[c] = (D.km && D.km[c]) || km(D.home, p);           // the app's own distance (WGS84), so the farthest matches the page
  const v = ll => [Math.cos(ll[0] * rad) * Math.cos(ll[1] * rad), Math.cos(ll[0] * rad) * Math.sin(ll[1] * rad), Math.sin(ll[0] * rad)];
  const a = v(D.home), b = v(p), w = Math.acos(Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2])), s = Math.sin(w) || 1, pts = [];
  let prev = HLNG;
  for (let i = 0; i <= 64; i++) {
    const t = i / 64, k1 = Math.sin((1 - t) * w) / s, k2 = Math.sin(t * w) / s;
    const x = k1 * a[0] + k2 * b[0], y = k1 * a[1] + k2 * b[1], z = k1 * a[2] + k2 * b[2];
    const lat = Math.atan2(z, Math.hypot(x, y)) / rad, lng = unwrap(Math.atan2(y, x) / rad, prev);
    pts.push([lat, lng]); prev = lng;
  }
  gc[c] = pts;
}
const isDx = c => dist[c] >= DX_KM;
let far = ["", 0], qfar = ["", 0];          // the farthest skimmer, and the farthest station you worked
for (const [c, d] of Object.entries(dist)) { if (isQ(c)) { if (d > qfar[1]) qfar = [c, d]; } else if (d > far[1]) far = [c, d]; }
const fade = p => p.q ? (p.dx ? DX_FADE : QFADE) : (p.dx ? DX_FADE : FADE);
const age = p => minute - Math.max(p.last, Math.min(p.until, minute));       // minutes since the path was last heard (0 while it is still being heard)
const KM = D.units === "km", UNIT = KM ? "km" : "mi", UNIT_LONG = KM ? "km" : "miles";
const miles = k => Math.round(KM ? k : k * 0.621371).toLocaleString("en-US");          // a distance in the page's units (miles or km)
const countryOf = c => NICE[D.countries[c]] || D.countries[c] || "";
const arc = c => isDx(c) ? gc[c].filter((_, i) => i % 8 === 0 || i === 64) : [gc[c][64]];      // a DX path's whole arc; a nearby one's end
function laneSave(L) {
  return Object.assign(L, { MODE, EV, LAST, BANDS, BEATS, FULL, near, wholeDay, chosen, NEWBAND, STORY, PLACE, queued, next, paths, heard, worked, ppSeen,
                            bandCount, qCount, lastSeen, moment, lastMomentAt, callouts, tally, pulses, bi, contSeen, farBest, waiting, placeShown, endSpot, begun });
}
function laneLoad(L) {
  ({ MODE, EV, LAST, BANDS, BEATS, FULL, near, wholeDay, chosen, NEWBAND, STORY, PLACE, queued, next, paths, heard, worked, ppSeen,
     bandCount, qCount, lastSeen, moment, lastMomentAt, callouts, tally, pulses, bi, contSeen, farBest, waiting, placeShown, endSpot, begun } = L);
}
function setMode(mode) {
  BOTH = mode === "both";
  if (BOTH) {
    LANES = ["qso", "rbn"].map(m => { setOne(m); resetLane(); return laneSave({}); });
    const last = Math.max(...LANES.map(L => L.LAST)), wd = LANES.map(L => L.wholeDay);
    for (const L of LANES) L.LAST = last;
    UNION = { ev: [...LANES[0].EV, ...LANES[1].EV].sort((a, b) => a.m - b.m), near: [...LANES[0].near, ...LANES[1].near],
              wd: [Math.min(wd[0][0], wd[1][0]), Math.max(wd[0][1], wd[1][1]), Math.min(wd[0][2], wd[1][2]), Math.max(wd[0][3], wd[1][3])] };
    laneLoad(LANES[0]);
    plan = makePlan(12, 15, 25, UNION.ev, UNION.near, UNION.wd);
  } else setOne(mode);
  if (W) setShape(document.getElementById("shape").value);          // the maps' frames follow the choice
}
function setOne(mode) {
  MODE = mode; EV = ALL[mode]; LAST = Math.floor(EV.reduce((a, e) => Math.max(a, e.m, e.end), 0)) + 1;     // to the last spot, so every count is whole at the end
  BANDS = D.bands.filter(b => EV.some(e => e.band === b));
  // a DX station heard again rings its dot and adds to its count; on another band it can have a stop of its own. My spots sends each of its
  // spots (its rows join a station's spots); the Log page's rows are each one spot or contact already.
  BEATS = mode === "rbn" && D.beats ? D.beats.map(([m, call, band]) => ({ m, call, band })) : EV.filter(e => isDx(e.call)).map(e => ({ m: e.m, call: e.call, band: e.band }));
  FULL = tallyOf(BEATS);
  const calls = [...new Set(EV.map(e => e.call))];
  near = calls.filter(c => !isDx(c)).map(c => gc[c][64]);                   // where most of the day happens: framed all through
  wholeDay = bounds([D.home, ...calls.flatMap(arc)]);
  plan = makePlan(12, 15, 25);
}

// ---- the map: Web Mercator, a camera with a fractional zoom, and the dark tiles ----
function world(lat, lng, z, lim = 85) {
  const s = 256 * 2 ** z, la = Math.max(-lim, Math.min(lim, lat)) * rad;
  return [(lng + 180) / 360 * s, (1 - Math.log(Math.tan(la) + 1 / Math.cos(la)) / Math.PI) / 2 * s];
}
let W, H, U, box, cam = null;
function scr(lat, lng, lim) {
  const p = world(lat, lng, cam.z, lim), c = world(cam.lat, cam.lng, cam.z);
  return [p[0] - c[0] + box.cx, p[1] - c[1] + box.cy];
}
function fit(pts) {                                   // the camera that shows these places inside the safe box
  let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
  for (const [la, lo] of pts) { const [x, y] = world(la, lo, 0); x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  const z = Math.max(zMin(), Math.min(ZMAX, Math.log2(Math.min(box.w / Math.max(x1 - x0, 1e-3), box.h / Math.max(y1 - y0, 1e-3)))));
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const lng = cx / 256 * 360 - 180, lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * cy / 256))) / rad;
  return { lat, lng, z };
}
const ZMAX = 11, ZTILE = 13;      // the closest the camera comes (about 40 miles across a tall video: a 2m activation fills it) and the finest tiles
const zMin = () => BOTH ? Math.log2(Math.max(...PANELS.map(P => Math.max(P.rect.w, P.rect.h))) / 256) + 0.02     // side by side: never narrower than a map's panel
                       : Math.log2(Math.max(W, H * (W < H ? 0.66 : 1)) / 256) + 0.02;   // never so far out that the world is narrower than the picture (a tall one may show
                                                                                 // a little past the poles, hidden under the titles and the dark bottom)
function clampCam(c) {                                                // and never past the top or bottom of the world: in a tall video never inside the
  const s = 256 * 2 ** c.z, y = world(c.lat, c.lng, c.z)[1];          // map's frame (past it the titles and the dark bottom cover it), otherwise never in the picture
  // side by side, square and wide: never past the top or bottom of the world in either map's panel (each panel's centre is its own frame's)
  const both = BOTH && !SAFE, ab = both ? [Math.max(...PANELS.map(P => P.box.cy - P.rect.y)), Math.max(...PANELS.map(P => P.rect.y + P.rect.h - P.box.cy))] : null;
  const [a, b] = both ? ab : SAFE ? [box.h / 2, box.h / 2] : [box.cy, H - box.cy];
  const yc = s < a + b ? (both ? s / 2 : box.cy - (H - s) / 2) : Math.max(a, Math.min(s - b, y));       // a world shorter than that sits in the middle
  return { lat: Math.atan(Math.sinh(Math.PI * (1 - 2 * yc / s))) / rad, lng: c.lng, z: c.z };
}
const tiles = new Map();
let loading = [];                           // the tiles the last frame wanted that had not arrived yet
const TILE_LOOK = "brightness(1.18) contrast(1.08)";
function bake(img, look) {                  // a tile brightened once, when it arrives, so a frame does not filter the whole map again
  if (!look) return img;
  try {
    const c = document.createElement("canvas"); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext("2d"); g.filter = look; g.drawImage(img, 0, 0);
    return c;
  } catch (e) { return img; }
}
function tile(z, x, y, src = TILE, look = TILE_LOOK) {
  const n = 2 ** z, k = `${z}/${y}/${((x % n) + n) % n}`;
  let t = tiles.get(src + k);
  if (!t) { t = new Image(); t.crossOrigin = "anonymous"; t.onload = wake; t.src = src + k; tiles.set(src + k, t); }
  if (!t.complete) loading.push(t);
  if (!(t.complete && t.naturalWidth)) return null;
  if (!t.baked) t.baked = bake(t, look);
  return t.baked;
}
function drawLayer(src, look, levels, alpha = 1, op = "source-over") {
  ctx.save(); ctx.globalAlpha = alpha; ctx.globalCompositeOperation = op;
  for (const zt of levels) {
    const scale = 2 ** (cam.z - zt), size = 256 * scale, c = world(cam.lat, cam.lng, zt).map(v => v * scale), n = 2 ** zt;
    const ox = box.cx - c[0], oy = box.cy - c[1];
    for (let ty = Math.max(0, Math.floor(-oy / size)); ty <= Math.min(n - 1, Math.floor((H - oy) / size)); ty++)
      for (let tx = Math.floor(-ox / size); tx <= Math.floor((W - ox) / size); tx++) {
        const img = tile(zt, tx, ty, src, look);
        if (img) ctx.drawImage(img, Math.floor(ox + tx * size), Math.floor(oy + ty * size), Math.ceil(size) + 1, Math.ceil(size) + 1);
      }
  }
  ctx.restore();
}
const HILL_LOOK = "contrast(2.2) brightness(1.25) sepia(1) hue-rotate(170deg) saturate(1.6)", LABEL_LOOK = "brightness(2.2) contrast(1.3)";
const CLOSE_FROM = 6.5, CLOSE_FULL = 8;     // zoom at which the land's shape and the town names start to show, and are fully shown
function drawTiles() {
  loading = [];
  const fine = Math.max(1, Math.min(ZTILE, Math.round(cam.z)));
  drawLayer(TILE, TILE_LOOK, [Math.max(1, Math.round(cam.z) - 2), fine]);         // a coarse layer first, so nothing is ever blank
  const close = Math.max(0, Math.min(1, (cam.z - CLOSE_FROM) / (CLOSE_FULL - CLOSE_FROM)));
  if (close > 0) {                     // a log of nearby contacts (a 2m summit, a local net): hills and valleys, and which town is which
    drawLayer(HILL, HILL_LOOK, [fine], 0.6 * close, "screen");      // flat land stays dark, slopes light up blue-grey
    drawLayer(LABELS, LABEL_LOOK, [Math.max(1, fine - 1)], close);    // one level coarser: bigger, brighter town names
  }
}
function preload() { for (const z of [1, 2, 3]) { const n = 2 ** z; for (let x = 0; x < n; x++) for (let y = 0; y < n; y++) tile(z, x, y); } }

// ---- the night side and the sun (astronomy, as the app draws them) ----
function sun(ms) {
  const n = ms / 86400000 + 2440587.5 - 2451545.0;
  const L = 280.460 + 0.9856474 * n, g = (357.528 + 0.9856003 * n) * rad;
  const lam = (L + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * rad, eps = (23.439 - 0.0000004 * n) * rad;
  const dec = Math.asin(Math.sin(eps) * Math.sin(lam)), ra = Math.atan2(Math.cos(eps) * Math.sin(lam), Math.cos(lam)) / rad;
  const gmst = 280.46061837 + 360.98564736629 * n;
  return { lat: dec / rad, lng: ((ra - gmst) % 360 + 540) % 360 - 180, dec };
}
function night() {
  const s = sun(realMs(minute)), dec = Math.abs(s.dec) < 0.002 ? 0.002 : s.dec, edge = [];
  for (let x = cam.lng - 400; x <= cam.lng + 400; x += 2) edge.push(scr(Math.max(-85, Math.min(85, Math.atan(-Math.cos((x - s.lng) * rad) / Math.tan(dec)) / rad)), x));
  const side = (pole, colour) => {
    ctx.beginPath(); edge.forEach((p, i) => i ? ctx.lineTo(...p) : ctx.moveTo(...p));
    const a = scr(pole, cam.lng + 400), b = scr(pole, cam.lng - 400);
    ctx.lineTo(...a); ctx.lineTo(...b); ctx.closePath(); ctx.fillStyle = colour; ctx.fill();
  };
  side(dec > 0 ? -85 : 85, "rgba(0,0,0,0.50)");
  side(dec > 0 ? 85 : -85, "rgba(255,214,140,0.13)");
  ctx.beginPath(); edge.forEach((p, i) => i ? ctx.lineTo(...p) : ctx.moveTo(...p));
  ctx.strokeStyle = "rgba(255,196,90,0.6)"; ctx.lineWidth = 2.2 * U; ctx.stroke();
  for (const k of [-360, 0, 360]) {
    const [x, y] = scr(s.lat, unwrap(s.lng, cam.lng) + k);
    ctx.beginPath(); ctx.arc(x, y, 18 * U, 0, 7); ctx.fillStyle = "rgba(255,210,60,0.22)"; ctx.fill();
    ctx.beginPath(); ctx.arc(x, y, 8 * U, 0, 7); ctx.fillStyle = "#ffd23c"; ctx.fill();
  }
}

// ---- the play state ----
const out = document.getElementById("out"), ctx = out.getContext("2d");
let len = 20, playing = false, recorder = null, phase = "idle", phaseT = 0, minute = 0, speed = 1, clock = 0, lastT = null;
let queued = [], next, paths, heard, worked, ppSeen, bandCount, qCount, lastSeen, moment, lastMomentAt, callouts, seg = 0, jumpAt = null;
let tally, pulses, bi;                  // the DX stations' counts so far (call -> band -> spots), their rings, the next beat
let contSeen, farBest, waiting;           // the records so far: the continents heard (or worked) on, the farthest; a record's label waiting its turn
function reset() {
  seg = 0; jumpAt = null; minute = 0; speed = 1;
  if (BOTH) { for (const L of LANES) { laneLoad(L); resetLane(); laneSave(L); } laneLoad(LANES[0]); }
  else resetLane();
}
function resetLane() {
  next = 0; paths = new Map(); heard = new Map(); worked = new Map(); ppSeen = new Set(); qCount = 0;
  bandCount = Object.fromEntries(BANDS.map(b => [b, 0])); lastSeen = {};
  moment = null; queued = []; lastMomentAt = -99; callouts = [];
  contSeen = new Set(); farBest = 0; waiting = [];
  tally = new Map(); pulses = new Map(); bi = 0; placeShown = false; endSpot = null; begun = new Set();
}
// A station gets a label only when it sets a record: the first on a continent other than your own, or (DX only) farther than every station
// before it. Labelled with why ("Japan \u00b7 first in Asia"), so the labels tell the day's story instead of naming whoever came next.
function record(c) {
  const ct = CONTS[D.countries[c]] || "", d = dist[c] || 0;
  const why = ct && ct !== HOME_CONT && !contSeen.has(ct) ? `first in ${CONT_NAMES[ct] || ct}` : isDx(c) && d > farBest ? "farthest so far" : "";
  if (ct) contSeen.add(ct);
  farBest = Math.max(farBest, d);
  return why;
}
const labelsOn = () => !BOTH && document.getElementById("labels").checked;      // side by side has no cards: two maps are enough to read
const detail = () => document.getElementById("detail").value;     // clean, std or full: how much the map marks the DX stations heard again
function recordsOf(events) {             // the stations of a whole play that set a record, worked out before it plays (for the slow-downs)
  const was = [contSeen, farBest], out = new Set(), seen = new Set();
  contSeen = new Set(); farBest = 0;
  for (const e of events) if (!seen.has(e.call)) { seen.add(e.call); if (record(e.call)) out.add(e.call); }
  [contSeen, farBest] = was;
  return out;
}
// A tall video is posted as a YouTube Short or an Instagram Reel, where the app lays its buttons down the right side, the channel name,
// caption and music along the bottom and a bar across the top. SAFE is the part they leave clear (rough figures: neither app publishes
// exact ones), and everything that must be read stays inside it: the titles, the band buttons, the closing card, the labels and the map's
// frame. Square and wide videos have nothing on top of them.
let SAFE = null, STRIP = null;
function setShape(name) {
  [W, H] = SHAPES[name]; U = Math.min(W, H) / 1080; out.width = W; out.height = H;
  const tall = W < H;
  SAFE = tall ? { l: 66 * U, r: W - 170 * U, t: 236 * U, b: H - 444 * U } : null;
  if (tall) box = { cx: (50 * U + SAFE.r) / 2, cy: (520 * U + H - 600 * U) / 2, w: SAFE.r - 50 * U, h: H - 1120 * U };    // under the titles, above the bands
  else {
    const top = 240 * U, bottom = (W === H ? 160 : 110) * U, side = 50 * U;
    box = { cx: W / 2, cy: top + (H - top - bottom) / 2, w: W - 2 * side, h: H - top - bottom };
  }
  // the cards' strip, at the foot of the map: with the cards on, the camera frames the map above it, so a card never covers a path or a station
  const sh = (tall ? 196 : 158) * U, sw = tall ? SAFE.r - SAFE.l : Math.min(W - 100 * U, 980 * U);
  STRIP = { x: tall ? SAFE.l : (W - sw) / 2, y: box.cy + box.h / 2 - sh, w: sw, h: sh - 8 * U, k: tall ? 1 : 0.8 };
  if (labelsOn()) { box.h -= sh + 6 * U; box.cy -= (sh + 6 * U) / 2; }
  if (BOTH) layoutPanels(name);
  document.getElementById("guideOn").disabled = !tall;
  cam = clampCam(planAt(0)); fitFrame();
}
// Side by side: the title across the top, then the two maps. Tall and square: contacts above, RBN below (a map of the world is wider than
// tall); wide: contacts on the left, RBN on the right. Each map's frame (box: what the camera fits) leaves room for the map's name at its
// top (head) and its bands at its foot. In a tall video the maps fill the whole picture, the top one under the title and the lower one into
// the apps' caption area, but what matters (names, bands, the framed map) stays between the apps' top bar and their captions.
const HDR = { tall: 400, square: 176, wide: 176 };
function layoutPanels(name) {
  const top = HDR[name] * U, gap = 8 * U;
  if (name === "tall") {
    const h = (SAFE.b - top - gap) / 2, mid = top + h;
    const rects = [{ x: 0, y: 0, w: W, h: mid }, { x: 0, y: mid + gap, w: W, h: H - mid - gap }], heads = [top, mid + gap], feet = [mid, SAFE.b];
    const [l, r, tp, b] = [50 * U, W - SAFE.r, 62 * U, 58 * U];
    PANELS = rects.map((R, i) => ({ rect: R, head: heads[i], foot: feet[i],
                                    box: { cx: l + (SAFE.r - l) / 2, cy: heads[i] + tp + (h - tp - b) / 2, w: SAFE.r - l, h: h - tp - b } }));
  } else {
    const rects = name === "wide" ? [0, 1].map(i => ({ x: i * (W + gap) / 2, y: top, w: (W - gap) / 2, h: H - top }))
                : [0, 1].map(i => { const h = (H - top - gap) / 2; return { x: 0, y: top + i * (h + gap), w: W, h }; });
    const [l, r, tp, b] = [40 * U, 40 * U, (name === "wide" ? 92 : 66) * U, (name === "wide" ? 70 : 60) * U];
    PANELS = rects.map(R => ({ rect: R, head: R.y, foot: R.y + R.h,
                               box: { cx: R.x + l + (R.w - l - r) / 2, cy: R.y + tp + (R.h - tp - b) / 2, w: R.w - l - r, h: R.h - tp - b } }));
  }
  box = PANELS[0].box;
}
// The page sets its own height (the app's frame follows it): the whole video fits in the browser window, with the buttons beside it when
// the frame is wide enough for that, or under it on a phone, where the video takes the width and the buttons follow.
function fitFrame() {
  if (!document.body) return;
  const iw = document.documentElement.clientWidth || innerWidth;
  let avail = 760;
  try { avail = window.top.innerHeight - 150; } catch (e) {}       // less the app's header and the section's own heading
  avail = Math.max(420, Math.min(1000, avail));
  const side = iw >= 720 && W <= H;
  document.body.classList.toggle("side", side);
  const bar = document.getElementById("bar");
  const h = side ? Math.max(Math.min(avail, (iw - 280) * H / W + 12), bar.scrollHeight)
                 : Math.min(avail, iw * H / W + 12) + bar.offsetHeight;
  document.body.style.height = Math.round(h) + "px";
  fitStage();
}
function fitStage() {
  const st = document.getElementById("stage").getBoundingClientRect(), s = Math.min(st.width / W, st.height / H);
  out.style.width = W * s + "px"; out.style.height = H * s + "px";
  const g = document.getElementById("guide");
  g.style.left = out.offsetLeft + "px"; g.style.top = out.offsetTop + "px"; g.style.width = out.style.width; g.style.height = out.style.height;
  drawGuide();
}
function drawGuide() {                 // only on screen, over the video: roughly what YouTube and Instagram cover in a tall video
  const g = document.getElementById("guide"), on = document.getElementById("guideOn").checked && SAFE;
  g.width = W; g.height = H; g.style.display = on ? "block" : "none";
  if (!on) return;
  const c = g.getContext("2d");
  const zone = (x0, y0, x1, y1, label, lx, ly, align) => {
    c.fillStyle = "rgba(255,60,60,.32)"; c.fillRect(x0, y0, x1 - x0, y1 - y0);
    c.setLineDash([14 * U, 10 * U]); c.strokeStyle = "rgba(255,120,120,.95)"; c.lineWidth = 3 * U; c.strokeRect(x0, y0, x1 - x0, y1 - y0); c.setLineDash([]);
    c.font = `700 ${26 * U}px ${FONT}`; c.fillStyle = "#fff"; c.textAlign = align; c.shadowColor = "#000"; c.shadowBlur = 8 * U;
    label.split("\n").forEach((t, i) => c.fillText(t, lx, ly + i * 32 * U)); c.shadowBlur = 0;
  };
  zone(0, 0, W, SAFE.t, "Top bar (both apps)", W / 2, SAFE.t - 30 * U, "center");
  zone(SAFE.r, 830 * U, W, 1800 * U, "Like\nComment\nShare", W - 14 * U, 870 * U, "right");
  zone(0, SAFE.b, SAFE.r, H, "Channel name, caption and music", W / 2 - 80 * U, SAFE.b + 60 * U, "center");
}
document.getElementById("guideOn").onchange = drawGuide;
addEventListener("resize", fitFrame);
try { window.top.addEventListener("resize", () => { try { fitFrame(); } catch (e) {} }); } catch (e) {}

function countHits() {               // My spots: every spot up to this minute, on each band and in all
  qCount = 0;
  for (const b of BANDS) { bandCount[b] = upTo(HITS[b] || [], minute); qCount += bandCount[b]; }
}
function bandsAt(call, m) {          // a station's spots per band up to minute m: a card's chips, fixed when it comes on so they match its words
  const t = new Map(); for (const b of BEATS) if (b.call === call && b.m <= m) t.set(b.band, (t.get(b.band) || 0) + 1);
  return t;
}
function startMoment(p) {             // a stop: the day slows, and its card comes on the same beat as the path sets off
  moment = { at: clock, path: p }; lastMomentAt = clock;
  callouts.push({ path: p, at: clock, life: Math.max(3, Math.min(3.4, MOMENT * 0.8)), big: true, t: bandsAt(p.call, p.first) });      // at least 3 s to read, however short the video
}
function tick(dt) {
  if (!BOTH) { tickLane(dt, tickClock(dt, moment && clock - moment.at < MOMENT - 0.9, !!moment)); return; }
  const cut = tickClock(dt, LANES.some(L => L.moment && clock - L.moment.at < MOMENT - 0.9), LANES.some(L => L.moment));     // a stop on either map slows the one day
  for (const L of LANES) { laneLoad(L); tickLane(dt, cut); laneSave(L); }
  laneLoad(LANES[0]);
}
function tickClock(dt, slow, held) {      // the day's clock, shared by both maps side by side; true at a cut to the next stretch
  clock += dt;
  if (phase === "intro" && clock >= INTRO) phase = "play";
  speed += ((slow ? SLOW : 1) - speed) * Math.min(1, dt * 5);
  let cut = false;
  if (phase === "play") {
    minute = Math.min(LAST, minute + dt * speed * LAST / len);
    if (minute >= LAST && !held) { phase = "outro"; phaseT = clock; }
    const now = segAt(minute);
    if (now > seg) { seg = now; jumpAt = clock; cut = true; }       // the next stretch (the next day): a card says the new date and time
  }
  if (phase === "outro" && clock - phaseT > OUTRO && playing) finish();
  return cut;
}
function tickLane(dt, cut) {
  if (cut) {                      // the last stretch's paths go, and its labels: the date card has the strip under the map
    for (const p of paths.values()) { p.last = -1e9; p.until = -1e9; }
    callouts = []; moment = null; queued = []; waiting = [];
  }
  while (phase !== "intro" && next < EV.length && EV[next].m <= minute) {
    const { m, call, band, snr, q, p2p, end } = EV[next++], key = call + "|" + band, dx = isDx(call);
    if (!HITS) { bandCount[band]++; qCount++; }                                         // contacts (or spots) so far, on each band and in all
    lastSeen[band] = Math.max(lastSeen[band] === undefined ? -1e9 : lastSeen[band], end); if (p2p) ppSeen.add(key);
    let p = paths.get(key);
    if (p && m - Math.max(p.last, p.until) <= fade(p)) { p.last = m; p.until = Math.max(p.until, end); p.snr = Math.max(p.snr, snr); p.p2p = p.p2p || p2p; continue; }
    // A station is new, and a band new for it, only the first time a path starts for it: not again when it comes back after a pause, nor when
    // it comes back before its first path has finished drawing (a long day played fast)
    const isNew = !begun.has(call), why = isNew ? record(call) : "";                     // record() names a station once, whichever band comes first
    const nb = isNew || begun.has(key) ? 0 : NEWBAND.get(key) || 0;                       // a DX station on another band, picked for a stop of its own
    begun.add(call); begun.add(key);
    p = { call, band, dx, snr, q, p2p, first: m, last: m, until: end, progress: 0, landed: null, why: why || (nb ? `${q ? "worked on" : "heard me on"} ${nb} bands` : ""), nb: nb > 0 };
    paths.set(key, p);
    if (PLACE && key === PLACE.key && !placeShown && labelsOn()) {          // the place milestone: its card, no slow-down
      placeShown = true;
      callouts.push({ path: p, at: clock, life: 3.2, big: true, t: bandsAt(call, m), place: PLACE });
    }
    if (dx && ((isNew && chosen.has(call)) || nb) && document.getElementById("slow").checked) {
      if (!moment) startMoment(p); else queued.push(p);      // one at a time: the next waits its turn
    }
    else if (p.why && labelsOn()) waiting.push(p);                                // shown when nothing else is, in turn
  }
  while (phase !== "intro" && bi < BEATS.length && BEATS[bi].m <= minute) {     // a DX station heard: its count; heard again on a band, a ring
    const { m, call, band } = BEATS[bi++], t = tally.get(call) || new Map(), again = t.has(band);
    t.set(band, (t.get(band) || 0) + 1); tally.set(call, t);
    if (again || t.size > 1) pulses.set(call, { at: clock, band });       // heard again, or on a new band: a ring
    if (again) { const p = paths.get(call + "|" + band); if (p) p.last = Math.max(p.last, m); }    // and its path glows again
  }
  for (const [key, p] of paths) {
    if (p.landed === null) {
      const star = moment && moment.path === p;
      p.progress = Math.min(1, p.progress + (star ? dt / DX_GROW : dt * Math.max(speed, 0.35) / (p.dx ? 1.1 : GROW)));
      if (p.progress >= 1) {
        p.landed = clock; (p.q ? worked : heard).set(p.call, p.band);
        for (const c of callouts) if (c.path === p && c.at === null) c.at = clock;
      }
    } else if (age(p) > fade(p)) paths.delete(key);
  }
  if (HITS) countHits();
  if (moment && clock - moment.at > MOMENT) moment = null;
  while (!moment && queued.length) { const p = queued.shift(); if (p.landed === null || clock - p.landed < 0.6) startMoment(p); }
  if (jumpAt !== null && clock - jumpAt < JUMP_S) for (const c of callouts) if (c.at !== null) c.at = clock;     // the date card has the strip: a card waits
  callouts = callouts.filter(c => c.at === null || clock - c.at < c.life);
  while (!moment && !callouts.length && waiting.length) {           // a record's label, once the map has room for it (not if its day has moved on far)
    const p = waiting.shift(), late = minute - p.first, first = p.why.startsWith("first");
    // a station's continent first is the day's story, so it waits longer; with more waiting, each is shown for less time (its time is on it)
    if (late < (first ? Math.max(30, LAST / 8) : Math.max(20, LAST / 40)))
      callouts.push({ path: p, at: p.landed === null ? null : clock, life: waiting.length ? 1.7 : 2.4, big: false, t: bandsAt(p.call, p.first) });
  }
}

// ---- the camera: planned for the whole day before it plays, so it moves slowly and smoothly and never misses DX ----
// For every minute of the day the frame must hold your station, every nearby skimmer, and every DX path heard from AHEAD minutes before
// its spot to STAY minutes after (so the map has already opened out when a DX path arrives). Each edge of that frame is then pushed out
// to the widest it needs anywhere within SMOOTH minutes, and eased with a soft average over the same span: the averaged frame still holds
// everything, and the camera glides instead of jumping.
function bounds(pts) {
  let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
  for (const [la, lo] of pts) { const [x, y] = world(la, lo, 0); x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  return [x0, x1, y0, y1];
}
function makePlan(AHEAD, STAY, SMOOTH, ev = EV, nr = near, wd = wholeDay) {
  const n = Math.ceil(LAST) + 1, base = bounds([D.home, ...nr]), need = Array.from({ length: n }, () => base.slice());
  for (const { m, call } of ev) {
    if (!isDx(call)) continue;
    const b = bounds(gc[call].filter((_, i) => i % 8 === 0 || i === 64));          // the whole arc, not just its end
    for (let k = Math.max(0, Math.floor(m - AHEAD)); k <= Math.min(n - 1, Math.ceil(m + STAY)); k++) {
      const f = need[k]; f[0] = Math.min(f[0], b[0]); f[1] = Math.max(f[1], b[1]); f[2] = Math.min(f[2], b[2]); f[3] = Math.max(f[3], b[3]);
    }
  }
  for (let k = Math.max(0, n - 1 - AHEAD); k < n; k++) {                // the end of the day already holds the ending's whole-day map,
    const f = need[k], g = wd;                                          // so the camera settles there instead of zooming in and back out
    f[0] = Math.min(f[0], g[0]); f[1] = Math.max(f[1], g[1]); f[2] = Math.min(f[2], g[2]); f[3] = Math.max(f[3], g[3]);
  }
  const wide = need.map((_, k) => {            // the widest each edge needs within SMOOTH minutes
    const f = need[k].slice();
    for (let j = Math.max(0, k - SMOOTH); j <= Math.min(n - 1, k + SMOOTH); j++) {
      const g = need[j]; f[0] = Math.min(f[0], g[0]); f[1] = Math.max(f[1], g[1]); f[2] = Math.min(f[2], g[2]); f[3] = Math.max(f[3], g[3]);
    }
    return f;
  });
  return wide.map((_, k) => {                  // a soft (raised-cosine) average over the same span
    const f = [0, 0, 0, 0]; let tw = 0;
    for (let j = Math.max(0, k - SMOOTH); j <= Math.min(n - 1, k + SMOOTH); j++) {
      const w = 1 + Math.cos(Math.PI * (j - k) / (SMOOTH + 1)); tw += w;
      for (let i = 0; i < 4; i++) f[i] += w * wide[j][i];
    }
    return f.map(v => v / tw);
  });
}
let plan = null;
function frameOf(b, bx = box) {           // the camera that shows these bounds inside the frame bx (normally the map's frame), with room at the
  const pad = 56 * U, fw = Math.max(bx.w / 2, bx.w - 2 * pad), fh = Math.max(bx.h / 2, bx.h - 2 * pad);    // edge for a far station's ring
  const z = Math.max(zMin(), Math.min(ZMAX, Math.log2(Math.min(fw / Math.max(b[1] - b[0], 1e-3), fh / Math.max(b[3] - b[2], 1e-3)))));
  const s = 256 * 2 ** z, X = (b[0] + b[1]) / 2 / 256 * s + box.cx - bx.cx, Y = (b[2] + b[3]) / 2 / 256 * s + box.cy - bx.cy;
  return { lng: X / s * 360 - 180, lat: Math.atan(Math.sinh(Math.PI * (1 - 2 * Y / s))) / rad, z };
}
function endBox() {                       // the ending's whole-day map: in a tall video it sits above the closing card
  if (!SAFE || BOTH) return box;
  const top = 500 * U, bottom = cardTall().top - 20 * U;
  return { cx: box.cx, cy: (top + bottom) / 2, w: box.w, h: bottom - top };
}
function cardTall() {                     // the tall closing card, just above the band buttons
  const k = 0.82, y = H - 602 * U - 250 * k * U;
  return { k, y, top: y - 90 * k * U, h: 340 * k * U, cx: (SAFE.l + SAFE.r) / 2, w: SAFE.r - SAFE.l - 20 * U };
}
function planAt(m) {
  const k = Math.max(0, Math.min(plan.length - 1, m)), a = plan[Math.floor(k)], b = plan[Math.min(plan.length - 1, Math.floor(k) + 1)], t = k - Math.floor(k);
  return frameOf(a.map((v, i) => v + (b[i] - v) * t));
}
const smooth = t => { t = Math.max(0, Math.min(1, t)); return t * t * (3 - 2 * t); };
function blend(a, b, t) { return { lat: a.lat + (b.lat - a.lat) * t, lng: a.lng + (b.lng - a.lng) * t, z: a.z + (b.z - a.z) * t }; }
function camera() {
  let c = planAt(minute);
  if (phase === "intro") c = blend({ lat: 20, lng: HLNG, z: zMin() }, planAt(0), smooth(clock / INTRO));        // from the whole world down to the day
  else if (phase === "outro" || phase === "done") c = blend(planAt(LAST), frameOf(BOTH ? UNION.wd : wholeDay, endBox()), smooth((clock - phaseT) / 2.8));   // out to the whole day
  cam = clampCam(c);
}

// ---- drawing ----
const FONT = 'system-ui, "Segoe UI", Roboto, sans-serif';
function text(str, x, y, size, color, weight = 600, align = "left", alpha = 1) {
  ctx.globalAlpha = alpha; ctx.font = `${weight} ${size * U}px ${FONT}`; ctx.fillStyle = color; ctx.textAlign = align;
  ctx.shadowColor = "rgba(0,0,0,.9)"; ctx.shadowBlur = 12 * U; ctx.fillText(str, x, y); ctx.shadowBlur = 0; ctx.globalAlpha = 1;
}
function hhmm(m) { return new Date(realMs(m)).toISOString().slice(11, 16); }
const dayAt = m => new Date(realMs(m)).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const DAY = D.dates || dayAt(0);
const dayShort = m => new Date(realMs(m)).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const manyDays = () => dayAt(EV[0].m) !== dayAt(LAST - 1);          // the clock passes midnight: the header and the ending say the day
const ease = x => 1 - (1 - x) ** 3;

// A path over the pole (Pennsylvania to Japan) runs on past the top of the map, where the map's tiles end at 85°, instead of being squashed
// flat along it; mapClip cuts it off at the map's edge, so it leaves the map at the top and comes back further on.
const POLE_LIM = 89.5, TILE_LIM = 85.0511;
function pathLine(p, g) {
  const q = gc[p.call], k = Math.max(1, Math.floor(ease(g) * 64)), s0 = scr(q[0][0], q[0][1], POLE_LIM);
  ctx.beginPath(); ctx.moveTo(...s0);
  for (let j = 1; j <= k; j++) ctx.lineTo(...scr(q[j][0], q[j][1], POLE_LIM));
}
function mapClip() {
  const top = scr(TILE_LIM, cam.lng)[1], bottom = scr(-TILE_LIM, cam.lng)[1];
  ctx.beginPath(); ctx.rect(-W, top, 3 * W, bottom - top); ctx.clip();
}
const PARK = "#3fe07a";
function parkMark(x, y, r, a) {      // a contact with another park: a green ring and a little green tree
  ctx.globalAlpha = a; ctx.strokeStyle = PARK; ctx.lineWidth = 3 * U;
  ctx.beginPath(); ctx.arc(x, y, r + 5 * U, 0, 7); ctx.stroke();
  const tx = x + r + 9 * U, ty = y - r - 9 * U, s = 9 * U;
  ctx.fillStyle = PARK; ctx.beginPath(); ctx.moveTo(tx, ty - s); ctx.lineTo(tx + s * 0.8, ty + s * 0.6); ctx.lineTo(tx - s * 0.8, ty + s * 0.6); ctx.closePath(); ctx.fill();
  ctx.fillRect(tx - 1.5 * U, ty + s * 0.6, 3 * U, 4 * U); ctx.globalAlpha = 1;
}
// The end: the whole day on one map, while the day's paths fade away. Contacts: every station worked, with the park-to-park marks (the
// QSO map). RBN: every skimmer that heard you, its dot coloured and sized by the best signal it heard (the RBN map).
function dayMap() {
  const best = new Map();
  for (const e of EV) { const k = e.call + "|" + e.band, o = best.get(k); if (!o || e.snr > o.snr) best.set(k, e); }
  return [...best.values()];
}
function snrDot(snr) { return D.dots[Math.max(0, Math.min(D.dots.length - 1, snr - D.snrLow))]; }
function drawDayMap(t) {
  const g = ease(Math.min(1, t / 1.6)), list = dayMap(), qso = MODE === "qso";
  ctx.lineCap = "round"; ctx.lineJoin = "round";
  for (const e of list) {
    pathLine(e, g); ctx.strokeStyle = D.colors[e.band]; ctx.globalAlpha = qso ? 0.18 : 0.12; ctx.lineWidth = (qso ? 9 : 7) * U; ctx.stroke();
    ctx.globalAlpha = qso ? 0.9 : 0.75; ctx.lineWidth = (qso ? 3 : 2.2) * U; ctx.stroke();
  }
  if (g < 1) { ctx.globalAlpha = 1; return; }
  const a = Math.min(1, (t - 1.6) / 0.4);
  if (qso) {
    for (const e of list) {
      const [x, y] = scr(...gc[e.call][64]);
      ctx.globalAlpha = a; ctx.fillStyle = D.colors[e.band]; ctx.beginPath(); ctx.arc(x, y, 6 * U, 0, 7); ctx.fill();
      ctx.lineWidth = 1.5 * U; ctx.strokeStyle = "#fff"; ctx.stroke();
    }
    for (const c of Object.keys(QINFO)) if (QINFO[c].p2p) { const [x, y] = scr(...gc[c][64]); parkMark(x, y, 6 * U, a); }
  } else {
    const top = new Map();
    for (const e of list) if (!top.has(e.call) || e.snr > top.get(e.call)) top.set(e.call, e.snr);
    for (const [c, snr] of [...top].sort((x, y) => x[1] - y[1])) {        // the strongest drawn last, on top
      const [x, y] = scr(...gc[c][64]), dot = snrDot(snr);
      ctx.globalAlpha = a; ctx.fillStyle = dot[0]; ctx.beginPath(); ctx.arc(x, y, dot[1] * U * 0.9 * (isDx(c) ? 1 : NEAR_DOT), 0, 7); ctx.fill();
      ctx.lineWidth = 1.2 * U; ctx.strokeStyle = "rgba(0,0,0,.6)"; ctx.stroke();
    }
  }
  const det = detail(), room = roomFor(det), many = [...FULL].filter(([c, bt]) => bt.size > 1 && gc[c]);       // the whole day's bands of each DX station
  if (det !== "clean") for (const [c, bt] of many.sort((p, q) => STORY.has(q[0]) - STORY.has(p[0]) || dist[q[0]] - dist[p[0]])) {
    const [x, y] = scr(...gc[c][64]);
    if (room(STORY.has(c), x, y, (12 + bt.size * RING_GAP) * U)) bandRings(c, bt, a, 12);
  }
  ctx.globalAlpha = 1;
}
function drawSpots() {
  const ending = phase === "outro" || phase === "done", fadeOut = ending ? Math.max(0, 1 - (clock - phaseT) / 1.2) : 1;
  // a faint dot for every skimmer heard so far, or a small dot in the band's colour for every station worked so far
  ctx.fillStyle = "rgba(255,255,255,0.4)"; ctx.globalAlpha = fadeOut;
  for (const c of heard.keys()) { const [x, y] = scr(...gc[c][64]); ctx.beginPath(); ctx.arc(x, y, 3.2 * U, 0, 7); ctx.fill(); }
  for (const [c, band] of worked) { const [x, y] = scr(...gc[c][64]); ctx.fillStyle = D.colors[band]; ctx.beginPath(); ctx.arc(x, y, 5 * U, 0, 7); ctx.fill(); }
  ctx.globalAlpha = 1;
  ctx.save(); mapClip();
  if (ending) drawDayMap(clock - phaseT);
  const list = [...paths.values()].sort((a, b) => a.last - b.last);
  ctx.lineCap = "round"; ctx.lineJoin = "round";
  for (const p of list) {           // the glow on paths heard in the last few minutes
    if (minute - p.last > GLOW) continue;
    pathLine(p, p.progress); ctx.strokeStyle = D.colors[p.band];
    ctx.globalAlpha = (p.q ? (p.dx ? 0.38 : 0.28) : (p.dx ? 0.32 : 0.2)) * fadeOut; ctx.lineWidth = (p.q ? (p.dx ? 24 : 16) : (p.dx ? 20 : 11)) * U; ctx.stroke();
  }
  for (const p of list) {
    const alpha = Math.max(0, 1 - age(p) / fade(p)) * fadeOut;
    pathLine(p, p.progress); ctx.strokeStyle = D.colors[p.band]; ctx.globalAlpha = alpha;
    ctx.lineWidth = (p.q ? (p.dx ? 6.5 : 5) : (p.dx ? 5 : 3.2)) * U; ctx.stroke();
    if (p.landed === null) {        // the bright head of a path still growing
      const q = gc[p.call][Math.floor(ease(p.progress) * 64)], [x, y] = scr(...q);
      ctx.globalAlpha = 1; ctx.fillStyle = "#ffffff"; ctx.shadowColor = D.colors[p.band]; ctx.shadowBlur = (p.q ? 20 : 18) * U;
      ctx.beginPath(); ctx.arc(x, y, (p.q ? (p.dx ? 8 : 6) : (p.dx ? 7 : 4.5)) * U, 0, 7); ctx.fill(); ctx.shadowBlur = 0;
      continue;
    }
    const [x, y] = scr(...gc[p.call][64]), t = (clock - p.landed) / POP, burst = t < 1 ? (1 - t) ** 2 : 0, rt = (clock - p.landed) / RING;
    if (p.q) {                      // a contact: a bold dot in the band's colour with a white rim, a burst and a ring
      const r = (p.dx ? 11 : 6.5) * U;           // nearby contacts land many at a time: kept small so they do not run together
      ctx.beginPath(); ctx.arc(x, y, r * (1 + (p.dx ? 2.8 : 1.1) * burst), 0, 7);
      ctx.fillStyle = D.colors[p.band]; ctx.globalAlpha = alpha; ctx.fill();
      ctx.lineWidth = 2.5 * U; ctx.strokeStyle = "#ffffff"; ctx.stroke();
      if (rt < 1) {
        ctx.beginPath(); ctx.arc(x, y, r * (1.4 + (p.dx ? 6 : 1.8) * ease(rt)), 0, 7);
        ctx.strokeStyle = D.colors[p.band]; ctx.lineWidth = (p.dx ? 4.5 : 2.2) * U; ctx.globalAlpha = (1 - rt) * (p.dx ? 0.95 : 0.6) * fadeOut; ctx.stroke();
      }
      if (p.p2p) parkMark(x, y, r, alpha);
      continue;
    }
    // an RBN spot: the app's SNR dot, with a burst and a ring (as in the RBN video you liked)
    const dot = snrDot(p.snr), r = dot[1] * 1.25 * U * (p.dx ? 1.3 : 0.8 * NEAR_DOT);
    ctx.beginPath(); ctx.arc(x, y, r * (1 + (p.dx ? 2.6 : 1.6) * burst), 0, 7);
    ctx.fillStyle = dot[0]; ctx.globalAlpha = alpha * (0.6 + 0.4 * burst); ctx.fill();
    if (rt < 1) {                   // the ring that spreads out as the path lands
      ctx.beginPath(); ctx.arc(x, y, r * (1.5 + (p.dx ? 7 : 2.6 * NEAR_DOT) * ease(rt)), 0, 7);
      ctx.strokeStyle = D.colors[p.band]; ctx.lineWidth = (p.dx ? 4 : 2) * U; ctx.globalAlpha = (1 - rt) * (p.dx ? 0.9 : 0.55) * fadeOut; ctx.stroke();
    }
  }
  // a DX station heard again or on a new band: a ring in the band's colour at its dot (Map detail: none when Clean; bold for every one when Full)
  const vis = new Map();
  for (const p of list) if (p.landed !== null) vis.set(p.call, Math.max(vis.get(p.call) || 0, Math.max(0, 1 - age(p) / fade(p)) * fadeOut));
  for (const c of callouts) if (c.big && c.at !== null && clock - c.at < c.life) vis.set(c.path.call, Math.max(vis.get(c.path.call) || 0, fadeOut));     // a card's station is lit while its card is up, its line still on the way
  const det = detail();
  if (det !== "clean") for (const [c, pu] of pulses) {
    const rt = (clock - pu.at) / 0.9;
    if (rt >= 1 || !vis.get(c)) continue;
    const [x, y] = scr(...gc[c][64]), bold = det === "full" || STORY.has(c);           // the others' rings are faint, so a busy corner of the map stays calm
    ctx.beginPath(); ctx.arc(x, y, (14 + (bold ? 46 : 22) * ease(rt)) * U, 0, 7);
    ctx.strokeStyle = D.colors[pu.band]; ctx.lineWidth = (1.5 + (bold ? 5 : 1.5) * (1 - rt)) * U; ctx.globalAlpha = (1 - rt) * (bold ? 0.95 : 0.4) * fadeOut; ctx.stroke();
  }
  // Each DX station heard more than once: a ring per band heard so far and how many spots it has sent. Standard: the story stations
  // first, then the others (farthest first) only where there is room, so a contest weekend with hundreds of DX stations stays calm
  // and a quiet day shows most of them. Full: every one.
  const want = [];
  if (det !== "clean") for (const [c, t] of tally) {
    const n = [...t.values()].reduce((s, v) => s + v, 0), a = vis.get(c) || 0;
    if (n >= 2 && a >= 0.05) want.push({ c, t, n, a, story: STORY.has(c) });
  }
  want.sort((p, q) => q.story - p.story || dist[q.c] - dist[p.c] || q.n - p.n);
  const room = roomFor(det);
  for (const { c, t, n, a, story } of want) {
    const [x, y] = scr(...gc[c][64]), label = `\u00d7${n}`;
    ctx.font = `800 ${26 * U}px ${FONT}`;
    const w = ctx.measureText(label).width + 22 * U, xr = SAFE ? SAFE.r : W - 20 * U, xl = SAFE ? SAFE.l : 20 * U;
    const o = (t.size > 1 ? 17 + t.size * RING_GAP : 20) * U;          // clear of its band rings
    const bx = Math.max(xl, x + o + w < xr ? x + o : x - o - w), by = y - o - 26 * U;
    if (!room(story, x, y, o, [bx, by, bx + w, by + 36 * U])) continue;
    if (t.size > 1) bandRings(c, t, a, 17, 5);
    ctx.globalAlpha = a; ctx.fillStyle = "rgba(8,11,22,.85)"; ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 2 * U;
    ctx.beginPath(); ctx.roundRect(bx, by, w, 36 * U, 18 * U); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#ffffff"; ctx.textAlign = "center"; ctx.fillText(label, bx + w / 2, by + 27 * U);
  }
  ctx.restore(); ctx.globalAlpha = 1;
  // your station
  const [hx, hy] = scr(HLAT, HLNG);
  ctx.beginPath(); ctx.arc(hx, hy, 17 * U, 0, 7); ctx.fillStyle = "#d63e2a"; ctx.shadowColor = "rgba(0,0,0,.7)"; ctx.shadowBlur = 10 * U; ctx.fill(); ctx.shadowBlur = 0;
  ctx.lineWidth = 2.5 * U; ctx.strokeStyle = "#fff"; ctx.stroke();
  ctx.beginPath();
  for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, r = (i % 2 ? 4.2 : 10) * U; ctx.lineTo(hx + r * Math.cos(a), hy + r * Math.sin(a)); }
  ctx.closePath(); ctx.fillStyle = "#fff"; ctx.fill();
}

// A card, in its own strip under the map (STRIP), read at a glance: who and where on top, why below, then the bands with how many spots on
// each (a contact: the bands worked), which keep counting while it shows. A ring marks the station on the map.
function drawCallout(c) {
  const p = c.path, age = clock - c.at, a = Math.min(1, age / 0.25) * Math.min(1, (c.life - age) / 0.4);
  if (a <= 0) return;
  const col = D.colors[p.band], [sx, sy] = scr(...gc[p.call][64]), S = STRIP, k = S.k;
  // the station's ring: white (not a band), thin, outside its band rings so they stay clear
  const nb = (tally.get(p.call) || new Map()).size, rr = nb > 1 ? 17 + nb * RING_GAP + 10 : 30;
  ctx.globalAlpha = a; ctx.strokeStyle = "rgba(255,255,255,.75)"; ctx.lineWidth = 2.5 * U; ctx.beginPath(); ctx.arc(sx, sy, rr * U, 0, 7); ctx.stroke();
  ctx.globalAlpha = 1;
  // the words first, so the card can be as wide as its longest line (call and country, why, or the band chips) and no wider, centred in the strip
  const room = S.w - 60 * U;
  const fitted = (t, size, weight) => { ctx.font = `${weight} ${size * U}px ${FONT}`; return size * Math.min(1, room / Math.max(1, ctx.measureText(t).width)); };
  const wide = (t, size, weight) => { ctx.font = `${weight} ${size * U}px ${FONT}`; return ctx.measureText(t).width; };
  const pl = c.place, who = pl ? `${pl.place} · ${pl.receivers} receivers · ${pl.bands} bands` : [name(p.call), countryOf(p.call)].filter(Boolean).join(" · ");
  // a contact placed at its country's centre says "about"; a contact has no signal number (the logged report is not reliable)
  const about = p.q && /^center of/.test(QINFO[p.call].source) ? "about " : "", reach = `${about}${miles(dist[p.call])} ${UNIT}`;
  const why = pl ? `${name(p.call)} heard me on ${p.band}` : [p.nb ? p.why : p.why ? `${p.why} · ${reach}` : reach, p.q && QINFO[p.call].p2p ? "park to park" : ""].filter(Boolean).join(" · ");
  const live = tally.get(p.call), t0 = c.t.size ? c.t : new Map([[p.band, 1]]);
  const chips = new Map([...t0].map(([b, n]) => [b, Math.max(n, (live && live.get(b)) || 0)]));
  const sWho = fitted(who, 50 * k, 800), sWhy = fitted(why, 36 * k, 700);
  const cw = Math.min(S.w, Math.max(wide(who, sWho, 800), wide(why, sWhy, 700), chipsWidth(chips, 30 * k)) + 66 * U), left = S.x + (S.w - cw) / 2;
  ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.fillStyle = "rgba(8,11,22,.9)"; ctx.lineWidth = 3 * U;
  ctx.beginPath(); ctx.roundRect(left, S.y, cw, S.h, 18 * U); ctx.fill(); ctx.stroke();
  ctx.fillStyle = col; ctx.fillRect(left + 12 * U, S.y + 18 * U, 6 * U, S.h - 36 * U);
  ctx.globalAlpha = 1;
  const x = left + 36 * U;
  text(who, x, S.y + 62 * k * U, sWho, "#ffffff", 800, "left", a);
  text(why, x, S.y + 112 * k * U, sWhy, p.nb || pl ? col : "#ffd23c", 700, "left", a);
  bandChips(chips, x, S.y + 128 * k * U, 30 * k, a);
}
// The card at a cut: the new date and time, in the cards' strip under the map (so it covers no path), as wide as its words. A card due
// in those seconds waits under it.
const JUMP_S = 2.2;
function drawJump() {
  const S = STRIP, k = S.k, a = Math.min(1, (clock - jumpAt) / 0.25) * Math.min(1, (JUMP_S - (clock - jumpAt)) / 0.5);
  const day = `⏭  ${dayAt(SEGS[seg][0])}`, sub = `${hhmm(SEGS[seg][0])} UTC · the hours between are cut`;
  ctx.font = `800 ${50 * k * U}px ${FONT}`; const w1 = ctx.measureText(day).width;
  ctx.font = `600 ${30 * k * U}px ${FONT}`; const w2 = ctx.measureText(sub).width;
  const cw = Math.min(S.w, Math.max(w1, w2) + 72 * U), cx = S.x + S.w / 2;
  ctx.globalAlpha = a; ctx.strokeStyle = "rgba(255,255,255,.55)"; ctx.fillStyle = "rgba(8,11,22,.9)"; ctx.lineWidth = 3 * U;
  ctx.beginPath(); ctx.roundRect(cx - cw / 2, S.y, cw, S.h, 18 * U); ctx.fill(); ctx.stroke(); ctx.globalAlpha = 1;
  text(day, cx, S.y + S.h / 2 - 2 * U, 50 * k, "#ffffff", 800, "center", a);
  text(sub, cx, S.y + S.h / 2 + 44 * k * U, 30 * k, "#b8c4e4", 600, "center", a);
}
function chipsWidth(t, size) {       // how wide bandChips draws these chips
  ctx.font = `800 ${size * U}px ${FONT}`;
  return [...t].reduce((s, [b, n]) => s + ctx.measureText(MODE === "qso" && n < 2 ? b : `${b} ×${n}`).width + size * 1.1 * U + 12 * U, -12 * U);
}
const darkColour = hex => { const v = parseInt(String(hex).slice(1, 7), 16); return ((v >> 16) * 299 + ((v >> 8) & 255) * 587 + (v & 255) * 114) / 1000 < 150; };
function bandChips(t, x, top, size, a, centre = false) {      // a station's bands, each in its colour, with its count (a contact's only when more than one)
  const chips = [...t].map(([b, n]) => ({ b, label: MODE === "qso" && n < 2 ? b : `${b} ×${n}` }));
  ctx.font = `800 ${size * U}px ${FONT}`;
  const h = size * 1.5 * U, gap = 12 * U, ws = chips.map(c => ctx.measureText(c.label).width + size * 1.1 * U);
  let cx = centre ? x - ws.reduce((s, w) => s + w + gap, -gap) / 2 : x;
  chips.forEach((c, i) => {
    const col = D.colors[c.b] || "#888888";
    ctx.globalAlpha = a; ctx.fillStyle = col; ctx.beginPath(); ctx.roundRect(cx, top, ws[i], h, h / 2); ctx.fill();
    ctx.fillStyle = darkColour(col) ? "#ffffff" : "#0b0d14"; ctx.textAlign = "left"; ctx.font = `800 ${size * U}px ${FONT}`;
    ctx.fillText(c.label, cx + size * 0.55 * U, top + h / 2 + size * 0.36 * U);
    cx += ws[i] + gap;
  });
  ctx.globalAlpha = 1;
}

function drawTitles() {
  const UU = U;
  const tall = W < H, m = (tall ? 66 : 46) * U, T = tall ? 190 * U : 0, ant = document.getElementById("ant").value.trim();     // tall: below the apps' top bar
  const titleA = phase === "intro" ? Math.max(0, (clock - INTRO + 0.5) / 0.5) : 1;
  // a dark band behind the titles, so they read over any part of the map
  const g = ctx.createLinearGradient(0, 0, 0, box.cy - box.h / 2 + 40 * U);
  g.addColorStop(0, "rgba(5,7,13,.92)"); g.addColorStop(0.75, "rgba(5,7,13,.6)"); g.addColorStop(1, "rgba(5,7,13,0)");
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, box.cy - box.h / 2 + 40 * U);
  const two = W <= H, gh = (tall ? 630 : two ? 210 : 150) * U;          // two rows of band buttons in tall and square; tall darkens the apps' caption area too
  const g2 = ctx.createLinearGradient(0, H - gh, 0, H);
  g2.addColorStop(0, "rgba(5,7,13,0)"); g2.addColorStop(tall ? 0.2 : 0.5, "rgba(5,7,13,.7)"); g2.addColorStop(1, "rgba(5,7,13,.95)");
  ctx.fillStyle = g2; ctx.fillRect(0, H - gh, W, gh);

  text(D.call, m, T + m + 66 * U, 76, "#ffffff", 800, "left", titleA);
  const ref = placeLine();
  text(ref ? `${ref} · ${D.grid}` : D.grid, m, T + m + 112 * U, 32, "#ffd23c", 700, "left", titleA);
  let y = T + m + 152 * U;
  if (ant) { text(ant, m, y, 28, "#ffffff", 600, "left", titleA); y += 38 * U; }
  text([SEGS.length > 1 || manyDays() ? dayAt(minute) : DAY, MODES, ONE || (MODE === "qso" ? "contacts from my log" : WSPR ? "" : "Reverse Beacon Network")].filter(Boolean).join(" · "), m, y, 24, "#b8c4e4", 500, "left", titleA);
  if (tall) {                       // the name and the map credit, where the apps' caption cannot cover them
    text("FarField Lab", m, y + 36 * U, 22, "#ffffff", 700, "left", 0.8 * titleA);
    ctx.font = `700 ${22 * U}px ${FONT}`;
    text("· map tiles © Esri", m + ctx.measureText("FarField Lab").width + 10 * U, y + 36 * U, 16, "#9aa4bf", 500, "left", 0.8 * titleA);
  }
  // the clock
  const fade = (phase === "outro" || phase === "done" ? Math.max(0, 1 - (clock - phaseT - 0.4) / 0.6) : 1) * titleA, cx = W - m;
  if (speed < 0.6) text("SLOWED DOWN", cx, T + m + 2 * U, 20, "#ffd23c", 800, "right", fade * (1 - speed));
  text(`${hhmm(minute)}`, cx, T + m + 66 * U, 76, "#ffffff", 800, "right", fade);
  text(ONE ? "UTC · night side = equinox" : "UTC", cx, T + m + 100 * U, 22, "#b8c4e4", 700, "right", fade);
  const bw = 260 * U, by = T + m + 116 * U;
  ctx.globalAlpha = fade; ctx.fillStyle = "rgba(255,255,255,.2)"; ctx.fillRect(cx - bw, by, bw, 5 * U);
  ctx.fillStyle = "#ffd23c"; ctx.fillRect(cx - bw, by, bw * minute / LAST, 5 * U); ctx.globalAlpha = 1;
  // the counter: contacts (and how many with another park), or skimmers (and how many spots)
  if (MODE === "qso") {
    text(`${qCount} QSOs`, cx, by + 46 * U, 38, "#ffffff", 800, "right", fade);
    let yy = by + 82 * U;
    if (ppSeen.size) { text(`${ppSeen.size} park to park`, cx, yy, 22, PARK, 700, "right", fade); yy += 30 * U; }
    if (HAS_RBN) text(`${upTo(SKIM_FIRST, minute)} RBN skimmers heard me`, cx, yy, 22, "#b8c4e4", 700, "right", fade);
  } else {
    text(`${upTo(SKIM_FIRST, minute)} ${NOUN}`, cx, by + 46 * U, 38, "#ffffff", 800, "right", fade);       // counted as they first hear you, as the spots are
    text(`${qCount.toLocaleString("en-US")} spots`, cx, by + 82 * U, 22, "#b8c4e4", 700, "right", fade);
    if (!ONLY) text(`${upTo(QSO_MIN, minute)} QSOs in my log`, cx, by + 112 * U, 22, "#ffffff", 700, "right", fade);
  }
  // the bands: in a tall video two rows under a heading, just above the apps' caption area (the right side is the apps' buttons); in
  // square and wide a row along the bottom
  ctx.font = `700 ${26 * U}px ${FONT}`;
  const chips = BANDS.map(b => ({ b, label: `${b}  ${bandCount[b].toLocaleString("en-US")}`, active: b in lastSeen && minute - lastSeen[b] < 6 }));
  const widths = chips.map(c => ctx.measureText(c.label).width + 52 * U);
  let gap = 14 * U, cs = 1;
  {                                 // a row that would run past the edge (many bands, big counts) makes all the buttons a little smaller
    const rowsW = (W <= H ? [widths.slice(0, 4), widths.slice(4)] : [widths]).map(r => r.reduce((a, w) => a + w + gap, -gap));     // the rows as drawn below
    cs = Math.min(1, (tall ? SAFE.r - SAFE.l : W - 2 * m) / Math.max(1, ...rowsW));
    widths.forEach((w, i) => { widths[i] = w * cs; }); gap *= cs;
  }
  const chip = (c, x, yy, w) => {
    const col = D.colors[c.b], U = UU * cs;
    ctx.globalAlpha = (c.active ? 1 : 0.55) * titleA;
    ctx.fillStyle = "rgba(6,10,24,.8)"; ctx.strokeStyle = c.active ? col : "rgba(255,255,255,.22)"; ctx.lineWidth = 2.5 * U;
    ctx.beginPath(); ctx.roundRect(x, yy - 34 * U, w, 46 * U, 23 * U); ctx.fill(); ctx.stroke();
    ctx.beginPath(); ctx.arc(x + 22 * U, yy - 11 * U, 8 * U, 0, 7); ctx.fillStyle = col; ctx.fill();
    ctx.font = `700 ${26 * U}px ${FONT}`; ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.fillText(c.label, x + 38 * U, yy - 2 * U);
    ctx.globalAlpha = 1;
  };
  let keyY, keyX = null;
  if (tall) {
    const rows = [chips.slice(0, 4), chips.slice(4)].filter(r => r.length), hy = H - 568 * U;
    const rowW = rows.map((row, ri) => row.reduce((a, _, i) => a + widths[ri * 4 + i] + gap, -gap));
    const span = Math.max(520 * U, ...rowW), x0 = (SAFE.l + SAFE.r) / 2 - span / 2;
    text(MODE === "qso" ? "QSOs per band" : "Spots per band", x0, hy, 22, "#b8c4e4", 700, "left", titleA);
    rows.forEach((row, ri) => {
      let x = x0 + (span - rowW[ri]) / 2;
      row.forEach((c, i) => { chip(c, x, hy + (52 + ri * 58) * U, widths[ri * 4 + i]); x += widths[ri * 4 + i] + gap; });
    });
    keyY = hy; keyX = x0 + span;          // the park-to-park key on the heading's line, at its right
  } else {
    const rows = two ? [chips.slice(0, 4), chips.slice(4)] : [chips];
    let wi = 0;
    rows.forEach((row, ri) => {
      const rowW = row.reduce((a, _, i) => a + widths[wi + i] + gap, -gap);
      let x = (W - rowW) / 2;
      const yy = H - m - 24 * U - (rows.length - 1 - ri) * 58 * U;
      row.forEach((c, i) => { chip(c, x, yy, widths[wi + i]); x += widths[wi + i] + gap; });
      wi += row.length;
    });
    keyY = H - m - 24 * U - (two ? 2 : 1) * 58 * U + 4 * U;
  }
  if (MODE === "qso" && ENDING.p2p) {             // the key: what the green tree means (only when there were park-to-park contacts) (in a tall video it gives way to the closing card)
    const kA = titleA * (phase === "outro" || phase === "done" ? (tall ? 0 : 0.6) : 1);
    ctx.font = `700 ${22 * U}px ${FONT}`;
    const kw = ctx.measureText("park to park").width + 50 * U, kx = keyX === null ? (W - kw) / 2 : keyX - kw;
    parkMark(kx + 14 * U, keyY - 6 * U, 6 * U, kA);
    text("park to park", kx + 50 * U, keyY, 22, "#dbe4ff", 700, "left", kA);
  }
  // one card at a time, in its strip (the place card, else a stop's card, else the newest); none once the closing card comes
  const shown = callouts.filter(c => c.at !== null), card = shown.filter(c => c.place).pop() || shown.filter(c => c.big).pop() || shown.pop();      // the place card over its receiver's own
  const jumping = jumpAt !== null && clock - jumpAt < JUMP_S;
  if (jumping) drawJump();
  else if (labelsOn() && card && phase !== "outro" && phase !== "done") drawCallout(card);
  if (!tall) {
    text("FarField Lab", m, H - 16 * U, 22, "#ffffff", 700, "left", 0.8);
    text("Map tiles © Esri", W - m, H - 16 * U, 16, "#9aa4bf", 500, "right", 0.8);
  }
}

function drawCards() {
  const ant = document.getElementById("ant").value.trim();
  if (phase === "intro") {          // the opening title card
    const a = Math.min(1, Math.max(0, (INTRO - 0.4 - clock) / 0.5) + (clock < 0.05 ? 1 : 0));
    ctx.globalAlpha = a * 0.55; ctx.fillStyle = "#05070d"; ctx.fillRect(0, 0, W, H); ctx.globalAlpha = 1;
    const y = H / 2 - 90 * U;
    text(D.call, W / 2, y, 130, "#ffffff", 800, "center", a);
    text(placeLine() || D.grid, W / 2, y + 72 * U, 46, "#ffd23c", 700, "center", a);
    text(DAY, W / 2, y + 126 * U, 34, "#dbe4ff", 600, "center", a);
    if (ant) text(ant, W / 2, y + 176 * U, 34, "#ffffff", 600, "center", a);
    text(BOTH ? "Who I worked · who heard me on the Reverse Beacon Network" : MODE === "qso" ? "Who I worked, from my log" : ONLY ? `Where ${D.call} was heard${WSPR ? " on WSPR" : ", on the Reverse Beacon Network"}`
         : WSPR ? "Who heard my WSPR" : "Who heard my CW, on the Reverse Beacon Network",
         W / 2, y + 236 * U, 26, "#b8c4e4", 500, "center", a);
  }
  if (!BOTH && (phase === "outro" || phase === "done") && clock - phaseT > 1.0) {          // the closing card, once the day's map has drawn
    const tall = W < H, a = Math.min(1, (clock - phaseT - 1.0) / 0.7), t = tall ? cardTall() : null;      // tall: above the band buttons
    const k = tall ? t.k : 0.72, cw = tall ? t.w : (W > H ? 660 : 500) * U, ch = tall ? t.h : 268 * U;
    if (!tall && !endSpot) endSpot = endCorner(cw, ch);
    const cx = tall ? t.cx : endSpot.cx, y = tall ? t.y : endSpot.top + 66 * U;
    ctx.globalAlpha = a * 0.86; ctx.fillStyle = "#070a14";
    ctx.beginPath(); ctx.roundRect(cx - cw / 2, tall ? t.top : y - 66 * U, cw, ch, 22 * U); ctx.fill(); ctx.globalAlpha = 1;
    const line = (str, dy, size, color, weight) => text(str, cx, y + dy * k * U, size * k, color, weight, "center", a);
    if (MODE === "qso") {
      line(`${ENDING.qsos} QSOs`, 0, 72, "#ffffff", 800);
      line([ENDING.states ? `${ENDING.states} state${ENDING.states === 1 ? "" : "s"} and provinces` : "", `${ENDING.countries} countr${ENDING.countries === 1 ? "y" : "ies"}`].filter(Boolean).join(" · "), 56, 32, "#dbe4ff", 600);
      if (ENDING.p2p) {             // only when there were any
        ctx.font = `700 ${30 * k * U}px ${FONT}`;
        const pw = ctx.measureText(`${ENDING.p2p} park to park`).width, px = cx - (pw + 34 * U) / 2;
        parkMark(px + 6 * U, y + 92 * k * U, 6 * U, a);
        text(`${ENDING.p2p} park to park`, px + 34 * U, y + 102 * k * U, 30 * k, PARK, 700, "left", a);
      }
      line(`Farthest: ${name(qfar[0])}, ${countryOf(qfar[0])}`, 152, 30, "#ffd23c", 700);
      line(`${ENDING.qfarAbout}${miles(qfar[1])} ${UNIT_LONG}`, 192, 30, "#ffd23c", 700);
    } else {
      line(`${TOTAL.toLocaleString("en-US")} spots`, 0, 72, "#ffffff", 800);
      line(`${ENDING.skimmers} ${NOUN} · ${BANDS.length} band${BANDS.length === 1 ? "" : "s"}`, 62, 34, "#dbe4ff", 600);
      const ft = FULL.get(far[0]);          // the farthest station, when it is DX: its bands with how many spots on each
      if (ft) {
        const f = `Farthest: ${far[0]}, ${countryOf(far[0])} · ${miles(far[1])} ${UNIT}`;
        ctx.font = `700 ${30 * k * U}px ${FONT}`;
        line(f, 128, 30 * Math.min(1, (cw - 50 * U) / ctx.measureText(f).width), "#ffd23c", 700);
        bandChips(ft, cx, y + 144 * k * U, 30 * k, a, true);
      } else {
        line(`Farthest: ${far[0]}, ${countryOf(far[0])}`, 128, 30, "#ffd23c", 700);
        line(`${miles(far[1])} ${UNIT_LONG}`, 168, 30, "#ffd23c", 700);
      }
    }
    const other = MODE === "qso" ? (HAS_RBN ? ` · heard by ${ENDING.skimmers} RBN skimmers` : "") : ONLY ? "" : ` · ${ENDING.qsos} QSOs in my log`;
    line(manyDays() ? `${dayShort(EV[0].m)} ${hhmm(EV[0].m)} – ${dayShort(LAST - 1)} ${hhmm(LAST - 1)} UTC${other}` : `${hhmm(EV[0].m)}–${hhmm(LAST - 1)} UTC${ONE ? " · " + ONE : other}`, MODE === "qso" ? 232 : 212, 24, "#b8c4e4", 600);
  }
}
// Square and wide: where the closing card covers the least of the finished map. Its three places (the titles have the top left): top
// right as before, bottom right and bottom left just above the band buttons. Each is scored by the dots and path points of the whole-day
// map under it, as the ending's camera will show them; a tie keeps the top right.
function endCorner(cw, ch) {
  const m = 40 * U, two = W <= H, bottom = H - (46 * U) - 24 * U - (two ? 58 * U : 0) - 34 * U - 18 * U;
  const spots = [{ cx: W - m - cw / 2, top: m }, { cx: W - m - cw / 2, top: bottom - ch }, { cx: m + cw / 2, top: bottom - ch }];
  const keep = cam; cam = frameOf(wholeDay, endBox());
  const pts = [];
  for (const c of new Set(EV.map(e => e.call))) {
    const g = gc[c]; if (!g) continue;
    for (let i = 4; i < g.length; i += 6) pts.push(scr(...g[i]));
    const d = scr(...g[64]); pts.push(d, d, d);            // a dot counts more than a stretch of path
  }
  cam = keep;
  const under = s => pts.filter(([x, y]) => x > s.cx - cw / 2 - 10 * U && x < s.cx + cw / 2 + 10 * U && y > s.top - 10 * U && y < s.top + ch + 10 * U).length;
  return spots.map(s => ({ ...s, n: under(s) })).reduce((b, s) => s.n < b.n ? s : b);
}
// The ending card's numbers. States and provinces only for contacts in the US and Canada (the log's state field holds other
// things elsewhere); "about" when the farthest station is placed at its country's centre.
const ENDING = (() => {
  const st = new Set(), ct = new Set(), calls = new Set(), pp = new Set();
  for (const [, call, band, , , p2p, country, , state] of D.qsos) {
    calls.add(call); ct.add(country);
    if (state && (country === "United States" || country === "Canada")) st.add(state);
    if (p2p) pp.add(call + "|" + band);
  }
  return { qsos: D.qsos.length, skimmers: new Set(Object.keys(D.countries).filter(c => !isQ(c)).map(base)).size, states: st.size, countries: ct.size, p2p: pp.size,
           qfarAbout: qfar[0] && /^center of/.test(QINFO[qfar[0]].source) ? "about " : "" };
})();

let making = false;                         // a video is being made frame by frame: the screen's own clock stands still meanwhile
// The screen is drawn only when something changed: while it plays, after a click or a change in the controls, when a map tile arrives, or when it
// comes back into view. A still video costs nothing, and a playing one scrolled out of sight is not drawn (unless it is being recorded), so the
// page around it stays quick.
let dirty = true, onScreen = true;
function wake() { dirty = true; }
function frame(t) {
  const dt = lastT === null ? 0 : Math.min(0.1, (t - lastT) / 1000); lastT = t;
  if (!making) {
    const was = playing;
    if (playing) tick(dt);
    if (recorder || ((was || dirty) && onScreen)) { dirty = false; drawNow(); }        // (was: the frame that ends the play is drawn too)
  }
  requestAnimationFrame(frame);
}
for (const type of ["input", "change", "click"]) document.addEventListener(type, wake, true);
addEventListener("resize", wake);
try { new IntersectionObserver(es => { onScreen = es[es.length - 1].isIntersecting; if (onScreen) wake(); }).observe(out); } catch (e) {}

// ---- the buttons ----
const $ = id => document.getElementById(id), status = $("status");
// The length chosen is the whole video: the title cards and the DX slow-downs are taken out of the time the day itself plays in.
// Found by playing the day through quickly, without drawing, and correcting a few times.
function dryRun(play) {
  len = play; reset(); clock = 0; phase = "intro"; playing = true; let f = 0;
  while (playing && f < 20000) { tick(1 / 30); f++; }
  playing = false; return f / 30;
}
function playFor(total) {
  timing(total);
  let play = Math.max(5, total - INTRO - OUTRO);
  let best = play, err = 1e9;
  for (let i = 0; i < 8; i++) { const got = dryRun(play); if (Math.abs(total - got) < err) { err = Math.abs(total - got); best = play; } if (err < 0.1) break; play = Math.max(4, play + (total - got) * (i < 4 ? 1 : 0.5)); }
  return best;
}
function lock(on) {
  for (const id of ["save", "shape", "len", "show", "picQ", "picR", "picB", "slow", "labels", "detail"]) if ($(id)) $(id).disabled = on;
  $("labels").disabled = on || BOTH;
  $("play").textContent = on ? "Restart" : "Play";
}
const what = () => BOTH ? "worked-heard" : MODE === "qso" ? "contacts" : KIND;
const fileName = ext => `${D.file}-${D.start.slice(0, 10)}-${what()}-replay-${$("shape").value}.${ext}`;
function hand(blob, name) {                 // the finished file, to the visitor's downloads
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  status.innerHTML = `Saved <a href="${a.href}" download="${name}">${name}</a> (${(blob.size / 1e6).toFixed(1)} MB).`;
}
function start(record) {
  len = playFor(+$("len").value); reset(); clock = 0; phase = "intro"; playing = true; lock(true);
  status.textContent = record ? "Recording… keep this window in front until it ends." : "";
  if (record) {
    const type = ["video/mp4;codecs=avc1.640028", "video/mp4", "video/webm;codecs=vp9", "video/webm"].find(t => MediaRecorder.isTypeSupported(t));
    const chunks = [];
    recorder = new MediaRecorder(out.captureStream(30), { mimeType: type, videoBitsPerSecond: 16e6 });
    recorder.ondataavailable = e => e.data.size && chunks.push(e.data);
    recorder.onstop = () => hand(new Blob(chunks, { type }), fileName(type.includes("mp4") ? "mp4" : "webm"));
    recorder.start(1000);
  }
}
function finish() { playing = false; phase = "done"; lock(false); if (recorder) { recorder.stop(); recorder = null; } }
// ---- Save video: made frame by frame with the browser's video encoder, faster than it plays and with no frame dropped ----
const FPS = 30;
async function encoderSetup() {             // an H.264 setting this browser can encode at this size, or null
  if (!window.VideoEncoder || !window.VideoFrame) return null;
  for (const codec of ["avc1.640028", "avc1.4d0028", "avc1.42e028", "avc1.640033"]) {
    const config = { codec, width: W, height: H, bitrate: 12e6, framerate: FPS, avc: { format: "avc" } };
    try { if ((await VideoEncoder.isConfigSupported(config)).supported) return config; } catch (e) {}
  }
  return null;
}
function tilesIn(ms) {                      // waits (at most ms) for the tiles the last frame wanted
  const wait = loading.filter(t => !t.complete);
  if (!wait.length) return Promise.resolve();
  return Promise.race([new Promise(r => setTimeout(r, ms)),
    Promise.all(wait.map(t => new Promise(r => { t.addEventListener("load", r, { once: true }); t.addEventListener("error", r, { once: true }); })))]);
}
async function fetchTiles() {               // asks for every map tile the video will show, all at once, and waits for them (at most 20 s)
  reset(); clock = 0; phase = "intro"; playing = true; const want = new Set(); let f = 0;
  while (playing && f < 20000) {
    tick(1 / FPS);
    if (f++ % 3 === 0) { camera(); for (const P of BOTH ? PANELS : [null]) { if (P) box = P.box; drawTiles(); loading.forEach(t => want.add(t)); } }
  }
  if (BOTH) box = PANELS[0].box;
  const wait = [...want].filter(t => !t.complete);
  if (!wait.length) return;
  status.textContent = "Loading the map…";
  await Promise.race([new Promise(r => setTimeout(r, 20000)),
    Promise.all(wait.map(t => new Promise(r => { t.addEventListener("load", r, { once: true }); t.addEventListener("error", r, { once: true }); })))]);
}
async function makeVideo() {
  const config = await encoderSetup();
  if (!config) return start(true);          // no encoder here: record the canvas as it plays
  lock(true); making = true;
  len = playFor(+$("len").value); await fetchTiles();
  reset(); clock = 0; phase = "intro"; playing = true; lock(true);
  const chunks = [], step = 1e6 / FPS; let description = null, failed = null, n = 0;
  const enc = new VideoEncoder({
    output: (chunk, meta) => {
      const data = new Uint8Array(chunk.byteLength); chunk.copyTo(data);
      chunks.push({ data, key: chunk.type === "key", pts: chunk.timestamp });
      if (meta && meta.decoderConfig && meta.decoderConfig.description) {
        const d = meta.decoderConfig.description;          // the avcC record (SPS and PPS) the MP4 header needs
        description = (ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : new Uint8Array(d)).slice();
      }
    },
    error: e => { failed = e; },
  });
  try {
    enc.configure(config);
    while (playing && !failed) {
      if (n) tick(1 / FPS);
      drawNow();
      if (loading.length) { await tilesIn(4000); drawNow(); }          // a map tile not there yet: wait for it, then draw the frame again
      const vf = new VideoFrame(out, { timestamp: Math.round(n * step), duration: Math.round(step) });
      enc.encode(vf, { keyFrame: n % (2 * FPS) === 0 }); vf.close(); n++;
      if (enc.encodeQueueSize > 8 || n % 10 === 0) {
        status.textContent = `Making the video… ${Math.min(99, Math.round(100 * n / (+$("len").value * FPS)))}%`;
        await new Promise(r => setTimeout(r, 0));
        while (enc.encodeQueueSize > 8) await new Promise(r => setTimeout(r, 5));
      }
    }
    await enc.flush(); enc.close();
    if (failed || !description || !chunks.length) throw failed || new Error("the encoder gave nothing back");
    hand(new Blob(mp4(chunks, description, W, H, FPS), { type: "video/mp4" }), fileName("mp4"));
  } catch (e) {
    status.textContent = `The video could not be made here (${e.message || e}). Recording it as it plays instead…`;
    making = false; playing = false; lastT = null;
    return start(true);
  }
  making = false; lastT = null; if (playing) finish(); else lock(false);
}

// A plain MP4 (ISO BMFF) of H.264 samples: ftyp, then moov with the true length and every sample's size and place, then mdat. One video track, no
// sound. Samples are in the encoder's order; if it reordered frames (B-frames) a ctts box gives each one's display time.
function mp4(chunks, avcC, w, h, fps) {
  const TS = fps * 1000, D1 = 1000, n = chunks.length;
  const u32 = v => [(v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255], u16 = v => [(v >>> 8) & 255, v & 255];
  const str = t => [...t].map(c => c.charCodeAt(0));
  const box = (type, ...parts) => { const body = parts.flat(Infinity); return [...u32(body.length + 8), ...str(type), ...body]; };
  const full = (type, version, flags, ...parts) => box(type, version, (flags >>> 16) & 255, (flags >>> 8) & 255, flags & 255, ...parts);
  const matrix = [0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000].flatMap(u32);
  const dur = n * D1, ms = Math.round(n * 1000 / fps);
  const pts = chunks.map(c => Math.round(c.pts * TS / 1e6)), offsets = pts.map((p, i) => p - i * D1), reordered = offsets.some(o => o !== 0);
  const keys = chunks.map((c, i) => c.key ? i + 1 : 0).filter(Boolean);
  const stbl = mdatAt => box("stbl",
    full("stsd", 0, 0, u32(1), box("avc1", [0, 0, 0, 0, 0, 0], u16(1), u16(0), u16(0), u32(0), u32(0), u32(0), u16(w), u16(h),
                                   u32(0x00480000), u32(0x00480000), u32(0), u16(1), new Array(32).fill(0), u16(0x18), u16(0xffff), box("avcC", [...avcC]))),
    full("stts", 0, 0, u32(1), u32(n), u32(D1)),
    reordered ? full("ctts", 1, 0, u32(n), offsets.map(o => [...u32(1), ...u32(o >>> 0)])) : [],
    full("stss", 0, 0, u32(keys.length), keys.map(u32)),
    full("stsc", 0, 0, u32(1), u32(1), u32(n), u32(1)),
    full("stsz", 0, 0, u32(0), u32(n), chunks.map(c => u32(c.data.length))),
    full("stco", 0, 0, u32(1), u32(mdatAt)));
  const moov = mdatAt => box("moov",
    full("mvhd", 0, 0, u32(0), u32(0), u32(1000), u32(ms), u32(0x00010000), u16(0x0100), u16(0), u32(0), u32(0), matrix, new Array(24).fill(0), u32(2)),
    box("trak",
      full("tkhd", 0, 3, u32(0), u32(0), u32(1), u32(0), u32(ms), u32(0), u32(0), u16(0), u16(0), u16(0), u16(0), matrix, u32(w << 16), u32(h << 16)),
      box("mdia",
        full("mdhd", 0, 0, u32(0), u32(0), u32(TS), u32(dur), u16(0x55c4), u16(0)),
        full("hdlr", 0, 0, u32(0), str("vide"), u32(0), u32(0), u32(0), str("FarField Lab video"), 0),
        box("minf", full("vmhd", 0, 1, u16(0), u16(0), u16(0), u16(0)), box("dinf", full("dref", 0, 0, u32(1), full("url ", 0, 1))), stbl(mdatAt)))));
  const ftyp = box("ftyp", str("isom"), u32(512), str("isom"), str("iso2"), str("avc1"), str("mp41"));
  const size = chunks.reduce((a, c) => a + c.data.length, 0);
  const head = ftyp.length + moov(0).length;           // the moov is the same size whatever the offset, so the samples' place is known first
  return [new Uint8Array([...ftyp, ...moov(head + 8), ...u32(size + 8), ...str("mdat")]), ...chunks.map(c => c.data)];
}
window._mp4 = mp4;                          // for the checks

$("play").onclick = () => start(false);
$("save").onclick = () => makeVideo();
$("shape").onchange = e => { setShape(e.target.value); if (phase === "done" && !playing) showWholeDay(); };
$("detail").onchange = () => { if (phase === "done" && !playing) showWholeDay(); };
$("labels").onchange = () => { setShape($("shape").value); if (phase === "done" && !playing) showWholeDay(); };     // the cards' strip comes or goes
$("show").onchange = e => { setMode(e.target.value); reset(); clock = 0; phase = "idle"; cam = clampCam(planAt(0)); status.textContent = ""; lock(false); };

// ---- the pictures: the finished map of the whole day, with the titles and the card, saved as an image without playing the video ----
function showWholeDay() {
  reset(); minute = LAST; clock = 100; phaseT = 0; phase = "done";
  if (BOTH) { for (const L of LANES) { laneLoad(L); wholeDayLane(); laneSave(L); } laneLoad(LANES[0]); }
  else wholeDayLane();
}
function wholeDayLane() {
  tally = tallyOf(BEATS); bi = BEATS.length; qCount = EV.length;
  for (const e of EV) { if (!HITS) bandCount[e.band]++; lastSeen[e.band] = LAST; if (e.p2p) ppSeen.add(e.call + "|" + e.band); (e.q ? worked : heard).set(e.call, e.band); }
  if (HITS) countHits();
}
function drawNow() {
  if (BOTH) return drawBoth();
  camera(); ctx.fillStyle = "#1c1f26"; ctx.fillRect(0, 0, W, H);
  drawTiles(); night(); drawSpots(); drawTitles(); drawCards();          // (the tiles were brightened once, as they arrived: see bake)
}
// ---- side by side ----
const SIDE = { qso: { name: "WORKED · my log", col: "#4fd1ff" }, rbn: { name: "HEARD · RBN", col: "#ff7ac8" } };
function drawBoth() {
  box = PANELS[0].box; camera();
  ctx.fillStyle = "#05070d"; ctx.fillRect(0, 0, W, H);
  const want = [];
  PANELS.forEach((P, i) => {
    laneLoad(LANES[i]); box = P.box; const R = P.rect;
    ctx.save(); ctx.beginPath(); ctx.rect(R.x, R.y, R.w, R.h); ctx.clip();
    ctx.fillStyle = "#1c1f26"; ctx.fillRect(R.x, R.y, R.w, R.h);
    drawTiles(); want.push(...loading); night(); drawSpots(); panelMarks(P);
    ctx.restore();
  });
  laneLoad(LANES[0]); box = PANELS[0].box; loading = want;
  ctx.fillStyle = "rgba(60,72,110,.9)";                                  // the seam between the maps
  const [a, b] = PANELS.map(P => P.rect);
  if (a.x === b.x) ctx.fillRect(0, a.y + a.h, W, b.y - a.y - a.h); else ctx.fillRect(a.x + a.w, a.y, b.x - a.x - a.w, a.h);
  if (W < H) {                             // tall: the title sits on the top map, over a dark fade
    const top = HDR.tall * U, g = ctx.createLinearGradient(0, 0, 0, top + 40 * U);
    g.addColorStop(0, "rgba(5,7,13,.9)"); g.addColorStop(0.8, "rgba(5,7,13,.75)"); g.addColorStop(1, "rgba(5,7,13,0)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, top + 40 * U);
    const f = ctx.createLinearGradient(0, SAFE.b, 0, SAFE.b + 160 * U);       // and the apps' caption area under a dark fade, as in a single map
    f.addColorStop(0, "rgba(5,7,13,.55)"); f.addColorStop(1, "rgba(5,7,13,.85)");
    ctx.fillStyle = f; ctx.fillRect(0, SAFE.b, W, H - SAFE.b);
  }
  headerBoth(); drawCards();
}
function headerBoth() {                    // the one title over both maps: who, where, when, and the clock
  const tall = W < H, m = (tall ? 66 : 46) * U, T = tall ? 190 * U : 0, ant = document.getElementById("ant").value.trim();
  const titleA = phase === "intro" ? Math.max(0, (clock - INTRO + 0.5) / 0.5) : 1, ref = placeLine();
  text(D.call, m, T + m + 50 * U, 64, "#ffffff", 800, "left", titleA);
  text(ref ? `${ref} · ${D.grid}` : D.grid, m, T + m + 90 * U, 28, "#ffd23c", 700, "left", titleA);
  const day = [SEGS.length > 1 || manyDays() ? dayAt(minute) : DAY, MODES, ant].filter(Boolean).join(" · ");
  text(day, m, T + m + 124 * U, 22, "#b8c4e4", 500, "left", titleA);
  const credit = "FarField Lab · map tiles © Esri";
  const fade = (phase === "outro" || phase === "done" ? Math.max(0, 1 - (clock - phaseT - 0.4) / 0.6) : 1) * titleA, cx = tall ? SAFE.r : W - m;
  if (speed < 0.6) text("SLOWED DOWN", cx, T + m - 6 * U, 18, "#ffd23c", 800, "right", fade * (1 - speed));
  text(`${hhmm(minute)}`, cx, T + m + 50 * U, 64, "#ffffff", 800, "right", fade);
  text("UTC", cx, T + m + 80 * U, 20, "#b8c4e4", 700, "right", fade);
  const bw = 220 * U, by = T + m + 94 * U;
  ctx.globalAlpha = fade; ctx.fillStyle = "rgba(255,255,255,.2)"; ctx.fillRect(cx - bw, by, bw, 5 * U);
  ctx.fillStyle = "#ffd23c"; ctx.fillRect(cx - bw, by, bw * minute / LAST, 5 * U); ctx.globalAlpha = 1;
  text(credit, cx, T + m + 124 * U, tall ? 18 : 16, "#9aa4bf", 600, "right", 0.8 * titleA);
}
function panelMarks(P) {                   // a map's name and count at its top left, its bands at its foot (the lane drawn is loaded)
  const R = P.rect;
  const s = SIDE[MODE], tall = W < H, titleA = phase === "intro" ? Math.max(0, (clock - INTRO + 0.5) / 0.5) : 1;
  const ending = (phase === "outro" || phase === "done") && clock - phaseT > 1.0, endA = ending ? Math.min(1, (clock - phaseT - 1.0) / 0.7) : 0;
  const count = MODE === "qso" ? `${qCount} QSOs`
                               : `${upTo(SKIM_FIRST, minute)} skimmers · ${qCount.toLocaleString("en-US")} spots`;
  const lines = [];                        // at the end, the totals and the farthest, in place of the closing card
  if (ending && MODE === "qso") {
    lines.push([ENDING.states ? `${ENDING.states} states and provinces` : "", `${ENDING.countries} countr${ENDING.countries === 1 ? "y" : "ies"}`].filter(Boolean).join(" · "));
    if (qfar[0]) lines.push(`Farthest: ${name(qfar[0])}, ${countryOf(qfar[0])} · ${ENDING.qfarAbout}${miles(qfar[1])} ${UNIT}`);
  } else if (ending) {
    lines.push(`${BANDS.length} band${BANDS.length === 1 ? "" : "s"}`);
    if (far[0]) lines.push(`Farthest: ${far[0]}, ${countryOf(far[0])} · ${miles(far[1])} ${UNIT}`);
  }
  const x = R.x + (tall ? 30 : 22) * U, y = P.head + 14 * U, hs = 22, cs = 34, ls = 22;
  ctx.font = `800 ${hs * U}px ${FONT}`; let w = ctx.measureText(s.name).width;
  // park to park: the green park mark and "7 P2P", as on the website, after the QSOs
  const pp = MODE === "qso" && ppSeen.size ? `${ppSeen.size} P2P` : "";
  ctx.font = `800 ${cs * U}px ${FONT}`; const cw = ctx.measureText(count).width, dot = ctx.measureText(" · ").width;
  w = Math.max(w, cw + (pp ? dot + 38 * U + ctx.measureText(pp).width : 0));
  ctx.font = `700 ${ls * U}px ${FONT}`; for (const l of lines) w = Math.max(w, ctx.measureText(l).width);
  const h = (hs + cs + 22 + lines.length * (ls + 10) * endA) * U, bw = w + 34 * U;
  ctx.globalAlpha = 0.9 * titleA; ctx.fillStyle = "rgba(6,9,20,.9)"; ctx.strokeStyle = s.col; ctx.lineWidth = 3 * U;
  ctx.beginPath(); ctx.roundRect(x, y, bw, h, 14 * U); ctx.fill(); ctx.stroke(); ctx.globalAlpha = 1;
  text(s.name, x + 17 * U, y + (hs + 6) * U, hs, s.col, 800, "left", titleA);
  text(count, x + 17 * U, y + (hs + cs + 6) * U, cs, "#ffffff", 800, "left", titleA);
  if (pp) {
    const px = x + 17 * U + cw, py = y + (hs + cs + 6) * U;
    text("·", px + dot / 2, py, cs, "#ffffff", 800, "center", titleA);
    parkMark(px + dot + 11 * U, py - 11 * U, 5 * U, titleA);
    text(pp, px + dot + 38 * U, py, cs, PARK, 800, "left", titleA);
  }
  lines.forEach((l, i) => text(l, x + 17 * U, y + (hs + cs + 12 + (i + 1) * (ls + 10)) * U, ls, i === lines.length - 1 && l.startsWith("Farthest") ? "#ffd23c" : "#dbe4ff", 700, "left", endA));
  // the bands, one row at the foot, over a dark fade
  const g = ctx.createLinearGradient(0, P.foot - 90 * U, 0, P.foot);
  g.addColorStop(0, "rgba(5,7,13,0)"); g.addColorStop(1, "rgba(5,7,13,.85)"); ctx.fillStyle = g; ctx.fillRect(R.x, P.foot - 90 * U, R.w, 90 * U);
  const chips = BANDS.map(b => ({ b, label: `${b}  ${bandCount[b].toLocaleString("en-US")}`, active: !ending && b in lastSeen && minute - lastSeen[b] < 6 }));
  ctx.font = `700 ${22 * U}px ${FONT}`;
  const room = (tall ? SAFE.r - R.x - 40 * U : R.w - 40 * U), raw = chips.map(c => ctx.measureText(c.label).width + 44 * U);
  const k = Math.min(1, room / Math.max(1, raw.reduce((a, v) => a + v + 10 * U, -10 * U))), ws = raw.map(v => v * k), gap = 10 * U * k;
  let cx = (tall ? R.x + 30 * U : R.x + (R.w - ws.reduce((a, v) => a + v + gap, -gap)) / 2), yy = P.foot - 16 * U;
  chips.forEach((c, i) => {
    const col = D.colors[c.b], u = U * k;
    ctx.globalAlpha = (c.active || ending ? 1 : 0.55) * titleA;
    ctx.fillStyle = "rgba(6,10,24,.85)"; ctx.strokeStyle = c.active ? col : "rgba(255,255,255,.22)"; ctx.lineWidth = 2.2 * u;
    ctx.beginPath(); ctx.roundRect(cx, yy - 36 * u, ws[i], 40 * u, 20 * u); ctx.fill(); ctx.stroke();
    ctx.beginPath(); ctx.arc(cx + 19 * u, yy - 16 * u, 7 * u, 0, 7); ctx.fillStyle = col; ctx.fill();
    ctx.font = `700 ${22 * u}px ${FONT}`; ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.fillText(c.label, cx + 33 * u, yy - 8 * u);
    ctx.globalAlpha = 1; cx += ws[i] + gap;
  });
}
async function savePicture(mode) {
  lock(true); status.textContent = "Making the picture…";
  const was = BOTH ? "both" : MODE;
  setMode(mode); showWholeDay();
  for (let i = 0; i < 40; i++) {           // wait for the map tiles it needs (at most about 6 seconds)
    drawNow(); await new Promise(r => setTimeout(r, 150));
    if (i > 2 && [...tiles.values()].every(t => t.complete)) break;
  }
  drawNow();
  const blob = await new Promise(r => out.toBlob(r, "image/png"));
  const name = `${D.file}-${D.start.slice(0, 10)}-${mode === "both" ? "worked-heard" : mode === "qso" ? "qso" : KIND}-map-${$("shape").value}.png`;
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  status.innerHTML = `Saved <a href="${a.href}" download="${name}">${name}</a> (${(blob.size / 1e6).toFixed(1)} MB).`;
  if (was !== mode && $("show")) { $("show").value = mode; }           // leave the picture's map on screen, with Show set to match
  lock(false); $("play").textContent = "Play";
}
if (ONLY) { $("showL").remove(); $("picQ").remove(); $("picB").remove(); $("picR").textContent = "Save map picture"; }     // My spots: the spots alone
else { $("whereL").remove(); $("picQ").onclick = () => savePicture("qso"); }
if (!HAS_RBN) { for (const v of ["rbn", "both"]) $("show").querySelector(`option[value="${v}"]`).remove(); $("picR").remove(); $("picB").remove(); }
if (HAS_RBN && !ONLY) $("picB").onclick = () => savePicture("both");
if (HAS_RBN) $("picR").onclick = () => savePicture("rbn");
for (const id of ["ant", "where"]) if ($(id)) $(id).oninput = () => { if (!playing) drawNow(); };

setMode(ONLY ? "rbn" : "qso"); preload(); setShape("tall"); reset(); phase = "idle";
requestAnimationFrame(frame);
window._run = (seconds, until) => {        // for checking while the window is hidden: play frames by hand
  let t = performance.now();
  for (let i = 0; i < seconds * 30; i++) { if (playing) tick(1 / 30); drawNow(); if (until && until()) break; }
  lastT = null; return window._state();
};
window._state = () => ({ phase, minute: Math.round(minute), speed: +speed.toFixed(2), paths: paths.size, moment: moment && moment.path.call,
  callouts: callouts.map(c => c.path.call), cam: { lat: +cam.lat.toFixed(1), lng: +cam.lng.toFixed(1), z: +cam.z.toFixed(2) } });
</script>
</body>
</html>
"""
