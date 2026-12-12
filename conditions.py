"""Band conditions now: what the WSPR transmitters near you say about which bands are open and where a signal like yours
would be heard.

Every WSPR spot says: this transmitter, at this power, was decoded by this receiver at this SNR. SNR moves one-for-one with
power, so a spot can be restated for a different power: if you run 10 dB more than the WSPR station, your signal there would
be about 10 dB stronger. Each mode needs a minimum SNR (measured in a 2,500 Hz bandwidth). The gap between the two is the
margin. This is arithmetic on measured reports, good to a few dB, so margins are shown as a guide, not a promise.

A receiver that never heard the nearby WSPR stations is not counted, so with more power than they used the real reach is
wider than what is shown.
"""
import math
from datetime import timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
import requests
from geographiclib.geodesic import Geodesic

from session_report import BAND_ORDER, REGION_ORDER, region_of
from wspr_data import BAND_CODES, HEADERS, MAX_ROWS, WSPR_URL, WsprError, clean_callsign

# The SNR (dB, in a 2,500 Hz bandwidth) a mode needs for a solid contact. Approximate: CW and voice depend on the operator.
# The list is CW, SSB, FT8 and WSPR. An earlier "CW spot" setting (how strong you need to be for an RBN skimmer to report you, which
# is what puts you on the spotting sites that POTA hunters watch) was removed from the list; it came out at -3 dB, 2 dB above CW.
# Skimmers report a station from about 3 dB on RBN's own scale, and RBN's scale reads above the
# WSPR-based figure by an amount that depends on the station. First set from two stations on 16 Oct 2026 (K5OHY +12.5 dB with an
# OCF dipole at 75 W; another station +7 dB with a vertical at 100 W). Re-set on 20 Oct 2026 from a week (13 to 19 Oct) of four stations'
# RBN spots against the local WSPR stations, with 100 W assumed: +9.0 dB (749 matches), +7.0 (106, 20m only),
# +5.0 (255), +2.5 (326), each with a spread of about 7 to 9 dB, so about +6 dB. 3 - 6 = -3 dB here.
MODES = {"CW": -5.0, "SSB": 8.0, "FT8": -21.0, "WSPR": -28.0}
CODE_TO_BAND = {code: band for band, code in BAND_CODES.items()}
EARTH_KM = 6371.0


def latlon_to_maidenhead(lat, lon):
    """Six-character Maidenhead grid square (like DM81wx) for a latitude and longitude."""
    lon, lat = (lon + 180.0) % 360.0, min(max(lat + 90.0, 0.0), 179.999999)
    field = chr(65 + int(lon // 20)) + chr(65 + int(lat // 10))
    square = str(int(lon % 20 // 2)) + str(int(lat % 10))
    sub = chr(97 + int(lon % 2 * 12)) + chr(97 + int(lat % 1 * 24))
    return field + square + sub


def _km_between(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (haversine), vectorised over the second point."""
    p1, p2 = math.radians(lat1), np.radians(lat2)
    dl = np.radians(np.asarray(lon2, dtype=float) - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_KM * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


_COLUMNS = ["time", "tx", "tx_lat", "tx_lon", "rx", "rx_lat", "rx_lon", "band", "power", "snr"]


def _run(query, timeout):
    """Run a wspr.live query and return (rows, column names), turning problems into messages worth showing."""
    try:
        resp = requests.get(WSPR_URL, params={"query": query}, headers=HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise WsprError(f"Couldn't reach wspr.live ({exc.__class__.__name__}). Try again in a minute.") from exc
    if resp.status_code == 429:
        raise WsprError("wspr.live is rate limiting requests (20 per minute). Wait a minute and try again.")
    if resp.status_code != 200:
        raise WsprError(f"wspr.live returned HTTP {resp.status_code}: {resp.text[:200].strip()}")
    try:
        reply = resp.json()
        return reply["data"], [col["name"] for col in reply["meta"]]
    except (ValueError, KeyError) as exc:
        raise WsprError(f"wspr.live sent an unexpected reply: {resp.text[:200].strip()}") from exc


def _tidy(rows, names):
    """The wspr.live rows as one clean table, one row per receiver and transmission."""
    if not rows:
        return pd.DataFrame(columns=_COLUMNS)
    raw = pd.DataFrame(rows, columns=names)
    df = pd.DataFrame({
        "time": pd.to_datetime(raw["time"]), "tx": raw["tx_sign"].str.upper(),
        "tx_lat": raw["tx_lat"].astype(float), "tx_lon": raw["tx_lon"].astype(float),
        "rx": raw["rx_sign"].str.upper(), "rx_lat": raw["rx_lat"].astype(float), "rx_lon": raw["rx_lon"].astype(float),
        "band": raw["band"].map(CODE_TO_BAND), "power": raw["power"].astype(float), "snr": raw["snr"].astype(float)})
    df = df.dropna(subset=["band"])
    return df[(df["rx_lat"] != 0) | (df["rx_lon"] != 0)]  # a receiver with no position can't be placed


def fetch_station(call, start, end, timeout=90):
    """WSPR spots from one transmitter (yours, or a friend's) between two naive UTC datetimes: the same table as fetch_nearby.
    Returns (DataFrame, truncated)."""
    call = clean_callsign(call)  # only letters, digits and one slash get into the query
    query = ("SELECT time, tx_sign, tx_lat, tx_lon, rx_sign, rx_lat, rx_lon, band, power, snr FROM wspr.rx "
             f"WHERE tx_sign = '{call}' AND time BETWEEN '{start:%Y-%m-%d %H:%M:%S}' AND '{end:%Y-%m-%d %H:%M:%S}' "
             f"ORDER BY time DESC LIMIT {MAX_ROWS} FORMAT JSONCompact")
    rows, names = _run(query, timeout)
    df = _tidy(rows, names)
    df = (df.sort_values("snr", ascending=False).drop_duplicates(["time", "rx", "tx"]).sort_values("time")
            .reset_index(drop=True))
    return df[_COLUMNS], len(rows) >= MAX_ROWS


def fetch_nearby(lat, lon, radius_km, start, end, timeout=90, bands=None):
    """WSPR spots, from every transmitter within `radius_km` of a point, between two naive UTC datetimes (only `bands`, such as ("10m",), when given).
    Returns (DataFrame(time, tx, tx_lat, tx_lon, rx, rx_lat, rx_lon, band, power, snr), truncated)."""
    lat, lon, radius_km = float(lat), float(lon), float(radius_km)  # these go into the SQL, so they must be numbers
    dlat = radius_km / 111.0
    dlon = min(180.0, radius_km / (111.0 * max(math.cos(math.radians(lat)), 0.05)))
    codes = ", ".join(str(c) for c in sorted(CODE_TO_BAND) if bands is None or CODE_TO_BAND[c] in bands)
    if not codes:
        return pd.DataFrame(columns=["time", "tx", "tx_lat", "tx_lon", "rx", "rx_lat", "rx_lon", "band", "power", "snr"]), False
    query = (
        "SELECT time, tx_sign, tx_lat, tx_lon, rx_sign, rx_lat, rx_lon, band, power, snr FROM wspr.rx "
        f"WHERE time BETWEEN '{start:%Y-%m-%d %H:%M:%S}' AND '{end:%Y-%m-%d %H:%M:%S}' "
        f"AND tx_lat BETWEEN {lat - dlat:.3f} AND {lat + dlat:.3f} AND tx_lon BETWEEN {lon - dlon:.3f} AND {lon + dlon:.3f} "
        f"AND band IN ({codes}) ORDER BY time DESC LIMIT {MAX_ROWS} FORMAT JSONCompact"
    )
    try:
        resp = requests.get(WSPR_URL, params={"query": query}, headers=HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise WsprError(f"Couldn't reach wspr.live ({exc.__class__.__name__}). Try again in a minute.") from exc
    if resp.status_code == 429:
        raise WsprError("wspr.live is rate limiting requests (20 per minute). Wait a minute and try again.")
    if resp.status_code != 200:
        raise WsprError(f"wspr.live returned HTTP {resp.status_code}: {resp.text[:200].strip()}")
    try:
        reply = resp.json()
        rows, names = reply["data"], [c["name"] for c in reply["meta"]]
    except (ValueError, KeyError) as exc:
        raise WsprError(f"wspr.live sent an unexpected reply: {resp.text[:200].strip()}") from exc
    columns = ["time", "tx", "tx_lat", "tx_lon", "rx", "rx_lat", "rx_lon", "band", "power", "snr"]
    if not rows:
        return pd.DataFrame(columns=columns), False
    raw = pd.DataFrame(rows, columns=names)
    df = pd.DataFrame({
        "time": pd.to_datetime(raw["time"]), "tx": raw["tx_sign"].str.upper(),
        "tx_lat": raw["tx_lat"].astype(float), "tx_lon": raw["tx_lon"].astype(float),
        "rx": raw["rx_sign"].str.upper(), "rx_lat": raw["rx_lat"].astype(float), "rx_lon": raw["rx_lon"].astype(float),
        "band": raw["band"].map(CODE_TO_BAND), "power": raw["power"].astype(float), "snr": raw["snr"].astype(float)})
    df = df.dropna(subset=["band"])
    df = df[(df["rx_lat"] != 0) | (df["rx_lon"] != 0)]  # a receiver with no position can't be placed
    df = df[_km_between(lat, lon, df["tx_lat"], df["tx_lon"]) <= radius_km]  # the box is square, the area is a circle
    df = (df.sort_values("snr", ascending=False).drop_duplicates(["time", "rx", "tx"]).sort_values("time")
            .reset_index(drop=True))
    return df[columns], len(rows) >= MAX_ROWS


# How far a receiver's real reading typically lands from the prediction. Measured on 16 Oct 2026 against two stations' RBN
# readings (about 7.4 dB overall, 6 dB within 1,000 mi, 9 dB at 1,000 to 2,000 mi; no DX paths in the sample), so a receiver whose
# predicted margin is zero is a coin flip, and a margin of +8 dB is about an 84% chance.
SIGMA_DB = 8.0
# Receivers closer than this (miles) do not count toward a band being "Open" or "Marginal". On the upper bands a receiver
# nearby usually hears you by ground wave or local scatter, not by the ionosphere, so it says nothing about the band being open.
# The low bands carry local traffic by steep skywave (NVIS), so close receivers count there. Rules of thumb, not measurements.
MIN_SKIP_MILES = {"160m": 0, "80m": 0, "60m": 0, "40m": 0, "30m": 100, "20m": 250, "17m": 400, "15m": 400, "12m": 500,
                  "10m": 500, "6m": 500}
THIN = 3  # fewer receivers than this in a region and the picture is a hint, not a result
DX_REGIONS = ["Europe", "Africa", "Asia", "Oceania", "South America", "Mexico, Caribbean & Central America"]
# How far out the WSPR stations count for the DX regions (miles), when the area around you is smaller. Few stations near you reach DX,
# and in a check against two stations' real QSOs and RBN spots (Nov 2026) the stations within 600 miles nearly doubled the real DX
# paths shown while a green DX box stayed about as reliable; at 930 miles green became much less reliable. The US and Canada keep your area.
DX_AREA_MILES = 600
DOMESTIC = ["US East", "US Central", "US West", "Canada"]
_REGION_WORDS = {"Mexico, Caribbean & Central America": "Mexico and the Caribbean"}


def _where(region):
    return _REGION_WORDS.get(region, region)


def _watts(w):
    return "under 0.1 W" if w < 0.1 else f"{w:.1f} W" if w < 10 else f"{w:.0f} W"


# A DX box backed by WSPR alone, with no RBN clue, came good far less often than its percentage says: in checks on eight CW POTA
# stations (Nov 2026: K5OHY and WB0RLJ, then six others the rule was not chosen on), about 1 time in 4, against about 3 in 4 with a clue.
# So when the RBN clues are known, such a box is shown as a WSPR hint, without a percentage.
WSPR_HINT_RATE = "about 1 time in 4"


def _dx_cells(result, backed=None):
    """The (band, region, margin) cells outside North America with at least one receiver, those with enough receivers to count
    (`solid`), the solid ones likely to be heard (`good`, best first) and the thin ones likely to be (`hints`, most receivers first).
    `backed`, when the RBN clues are known, is the set of (band, region) with a clue: only those count as `good`; the rest are WSPR
    hints (see wspr_only). None (no RBN data) keeps every solid likely cell as good."""
    reg, count, odds = result["regions"], result["regions_n"], result["chance"]
    cells = [(b, r, float(reg.at[b, r])) for b in reg.index for r in DX_REGIONS
             if r in reg.columns and pd.notna(reg.at[b, r]) and count.at[b, r] >= 1]
    solid = [c for c in cells if count.at[c[0], c[1]] >= THIN]
    good = sorted((c for c in solid if odds.at[c[0], c[1]] >= 0.6), key=lambda c: -odds.at[c[0], c[1]])
    if backed is not None:
        good = [c for c in good if (c[0], c[1]) in backed]
    hints = sorted((c for c in cells if count.at[c[0], c[1]] < THIN and odds.at[c[0], c[1]] >= 0.6),
                   key=lambda c: -count.at[c[0], c[1]])
    return cells, solid, good, hints


def wspr_only(result, backed):
    """The DX (band, region, margin) cells WSPR alone says are likely (enough receivers, 60% or more) but no RBN clue backs, best
    first. Empty when the RBN clues are not known (`backed` None)."""
    if backed is None:
        return []
    _, solid, _, _ = _dx_cells(result)
    odds = result["chance"]
    return [c for c in sorted(solid, key=lambda c: -odds.at[c[0], c[1]]) if odds.at[c[0], c[1]] >= 0.6 and (c[0], c[1]) not in backed]


def _wspr_hint_sentence(cells):
    return (f"WSPR from near you reached {', '.join(f'{b} {_where(r)}' for b, r, _ in cells[:4])}, but no CW station near you calling CQ "
            f"was spotted there in the last hour. Such a box came good only {WSPR_HINT_RATE} in tests, so it is a hint.")


def short_highlights(result, power_w, mode, margin_db, units="mi", window_min=60, backed=None):
    """The dashboard's highlights: a list of (headline, supporting sentence) pairs, each short enough to take in at a glance.
    `backed`: the (band, region) DX cells with an RBN clue, or None when the clues are not known (see _dx_cells)."""
    reg, need, bands, dx = result["regions"], result["power_needed"], result["bands"], result["dx"]
    if bands.empty:
        return []
    k = 1.609344 if units == "mi" else 1.0
    cells, solid, good, hints = _dx_cells(result, backed)
    unbacked = wspr_only(result, backed)
    out = []
    if good:
        out.append(("DX likely: " + ", ".join(f"{b} {_where(r)}" for b, r, _ in good[:4]),
                    f"Best: {good[0][0]} to {_where(good[0][1])}, {result['chance'].at[good[0][0], good[0][1]]:.0%} of "
                    f"{int(result['regions_n'].at[good[0][0], good[0][1]])} receivers"
                    + (", and nearby CW stations were spotted there." if backed is not None else ".")))
        if unbacked:
            out.append(("WSPR hints: " + ", ".join(f"{b} {_where(r)}" for b, r, _ in unbacked[:3]), _wspr_hint_sentence(unbacked)))
    elif unbacked:
        out.append(("DX: WSPR hints only", _wspr_hint_sentence(unbacked)))
    elif solid:                    # a region with enough receivers comes before the thin hints, as the top card's "DX coverage: good" does
        band, region, _ = max(solid, key=lambda c: c[2])
        hinted = (" Only hints beyond that, from 1 or 2 receivers each (" + ", ".join(f"{b} {_where(r)}" for b, r, _ in hints[:3]) + ")."
                  if hints else "")
        out.append((f"DX is hard at {power_w:g} W {mode}", f"Best chance is {band} to {_where(region)}, needing about "
                    f"{_watts(float(need.at[band, region]))}.{hinted}"))
    elif hints:
        out.append(("No solid DX yet", "Only hints, from 1 or 2 receivers each (" + ", ".join(
            f"{b} {_where(r)}" for b, r, _ in hints[:3]) + "). Expect a hard contact."))
    else:
        out.append(("No DX paths yet", "Check again later or widen the area."))
    if len(dx):
        far = dx.iloc[0]
        out.append((f"Farthest: {far['rx']}, {_where(far['region'])}", f"{far['km'] / k:,.0f} {units} away on {far['band']}."))
    home = [r for r in DOMESTIC if r in reg.columns]
    if home:
        avg = reg[home].where(result["regions_n"][home] >= THIN).mean(axis=1).dropna().sort_values(ascending=False)  # only regions with enough receivers
        if len(avg):
            near = [b for b in avg.index[1:3] if avg[b] >= avg.iloc[0] - 2]
            out.append((f"US and Canada: {avg.index[0]}" + (f" (also {', '.join(near)})" if near else ""),
                        f"Strongest, about {avg.iloc[0]:+.0f} dB over the threshold."))
    rising = [b for b in bands.index if bands.at[b, "Trend"] == "opening" and bands.at[b, "Status"] not in ("Quiet", "Local", "Few")]
    falling = [b for b in bands.index if bands.at[b, "Trend"] == "fading" and bands.at[b, "Status"] not in ("Quiet", "Local", "Few")]
    if rising:
        out.append((f"{', '.join(rising)} rising", f"These figures average the last {window_min} minutes, so expect it a little "
                    "stronger now."))
    if falling:
        out.append((f"{', '.join(falling)} fading", "It is weaker now than the average shown."))
    if good and solid:
        need_more = [c for c in solid if c[2] < margin_db and c[2] >= margin_db - 10]
        if need_more:
            band, region, _ = max(need_more, key=lambda c: c[2])
            out.append((f"More power: {band} {_where(region)}", f"Would need about {_watts(float(need.at[band, region]))}."))
    return out


def headline(result, power_w, mode, margin_db, units="mi", window_min=60, backed=None):
    """The conditions in a few plain sentences, DX first. Returns a list of markdown strings. `backed` as for short_highlights."""
    reg, count, need, bands, dx = (result["regions"], result["regions_n"], result["power_needed"], result["bands"], result["dx"])
    odds = result["chance"]
    if bands.empty:
        return []
    k = 1.609344 if units == "mi" else 1.0
    lines = []
    cells, solid, good, hints = _dx_cells(result, backed)
    unbacked = wspr_only(result, backed)
    if unbacked and not good:
        lines.append(f"🌍 **DX shows only WSPR hints right now.** {_wspr_hint_sentence(unbacked)}")
    elif good:
        picks = [f"**{band} to {_where(region)}** ({odds.at[band, region]:.0%} of the {int(count.at[band, region])} receivers there)"
                 for band, region, m in good[:4]]
        lines.append(f"🌍 **Best DX right now:** {', '.join(picks)}.")
        if unbacked:
            lines.append(_wspr_hint_sentence(unbacked))
        if hints:
            lines.append("Thin evidence (1 or 2 receivers, so only a hint): "
                         + ", ".join(f"{b} to {_where(r)}" for b, r, m in hints[:4]) + ".")
    elif solid:                    # a region with enough receivers comes before the thin hints, as the top card does
        band, region, m = max(solid, key=lambda c: c[2])
        lines.append(f"🌍 **DX is hard at {power_w:g} W {mode} right now.** The best chance is {band} to {_where(region)}, "
                     f"which would need about {_watts(float(need.at[band, region]))}.")
        if hints:
            lines.append("Thin evidence (1 or 2 receivers, so only a hint): "
                         + ", ".join(f"{b} to {_where(r)}" for b, r, m in hints[:4]) + ".")
    elif hints:
        lines.append(f"🌍 **DX shows only thin evidence right now:** "
                     + ", ".join(f"{b} to {_where(r)}" for b, r, m in hints[:4])
                     + ". Each rests on 1 or 2 receivers, and in a week of checks only about 4 in 10 such regions were really "
                     "spotted, so treat these as hints.")
    elif cells:
        lines.append(f"🌍 **DX is hard at {power_w:g} W {mode} right now.** The only receivers outside North America that heard "
                     "the stations near you are 1 or 2 per region, too few to say how much power would be needed.")
    else:
        lines.append(f"🌍 **No DX paths show up yet:** nobody outside North America heard the stations near you. "
                     "Check again later or widen the area.")
    if len(dx):
        far = dx.iloc[0]
        lines.append(f"The farthest receiver that would hear you is **{far['rx']}** in {_where(far['region'])}, "
                     f"{far['km'] / k:,.0f} {units} away on {far['band']}.")
    if good and solid:
        need_more = [c for c in solid if c[2] < margin_db and c[2] >= margin_db - 10]
        if need_more:
            band, region, m = max(need_more, key=lambda c: c[2])
            lines.append(f"With more power: {band} to {_where(region)} would need about {_watts(float(need.at[band, region]))}.")
    status = bands["Status"]
    open_, marg, local, quiet, few = (list(status[status == s].index) for s in ("Open", "Marginal", "Local", "Quiet", "Few"))
    parts = []
    if open_:
        parts.append(f"**open:** {', '.join(open_)}")
    if marg:
        parts.append(f"**marginal:** {', '.join(marg)}")
    if local:
        parts.append(f"**local only** (heard nearby, no skip yet): {', '.join(local)}")
    if quiet:
        parts.append(f"**quiet:** {', '.join(quiet)}")
    if few:
        parts.append(f"**too few receivers to say:** {', '.join(few)}")
    lines.append("Bands " + "; ".join(parts) + ".")
    rising = [b for b in bands.index if bands.at[b, "Trend"] == "opening" and bands.at[b, "Status"] not in ("Quiet", "Local", "Few")]
    falling = [b for b in bands.index if bands.at[b, "Trend"] == "fading" and bands.at[b, "Status"] not in ("Quiet", "Local", "Few")]
    moves = ([f"{', '.join(rising)} {'is' if len(rising) == 1 else 'are'} opening up"] if rising else []) +             ([f"{', '.join(falling)} {'is' if len(falling) == 1 else 'are'} fading"] if falling else [])
    if moves:
        lines.append("Right now " + " and ".join(moves) + ".")
    if rising:
        lines.append(f"{', '.join(rising)} {'is' if len(rising) == 1 else 'are'} rising, and the figures are an average of the "
                     f"last {window_min} minutes, so " + ("expect "
                     if window_min <= 30 else "try the 30 minute look-back, and expect ")
                     + ("it" if len(rising) == 1 else "them") + " to be a little stronger now than shown.")
    home = [r for r in DOMESTIC if r in reg.columns]
    if home:
        avg = reg[home].where(count[home] >= THIN).mean(axis=1).dropna()  # only regions with enough receivers
        if len(avg):
            top = avg.sort_values(ascending=False)
            best = top.index[0]
            near = [b for b in top.index[1:3] if top[b] >= top.iloc[0] - 2]
            lines.append(f"For contacts across the US and Canada, **{best}**"
                         + (f" (also {', '.join(near)})" if near else "") + f" is strongest, about {top.iloc[0]:+.0f} dB over the threshold.")
    return lines


_ERF = np.vectorize(math.erf)


def chance(margin_db):
    """The chance a receiver with this predicted margin (dB over the threshold) really hears you, allowing for SIGMA_DB of error."""
    return 0.5 * (1 + _ERF(np.asarray(margin_db, dtype=float) / (SIGMA_DB * math.sqrt(2))))


def _label_margin(margin, good, marginal):
    return "good" if margin >= good else "marginal" if margin >= marginal else "weak"


@lru_cache(maxsize=50000)
def _path(lat1, lon1, lat2, lon2):
    """(km, bearing in degrees) from one place to another along the earth, remembered: the same receivers are measured again in every half hour of a session."""
    inv = Geodesic.WGS84.Inverse(lat1, lon1, lat2, lon2)
    return inv["s12"] / 1000, inv["azi1"] % 360


def _receivers(s, home, your_dbm, antenna_db, threshold, margin_db, half):
    """One row per receiver and band from a window of spots (`s` gets an 'adj' column): margin, chance, distance, bearing, region."""
    s["adj"] = s["snr"] + (your_dbm - s["power"]) + antenna_db  # the SNR you would have had at that receiver
    # One row per receiver and band, worked out for all of them at once (a loop over the receivers was most of the time the Log page took). A receiver's place is
    # the one its first report gives, as before; its distance and bearing are worked out once for each place and remembered, because the same receivers come back in
    # every half hour of a session.
    first = s.groupby(["band", "rx"], sort=True).head(1).set_index(["band", "rx"]).sort_index()
    g = s.groupby(["band", "rx"], sort=True)
    agg = pd.DataFrame({"adj": g["adj"].median(), "reports": g.size(), "latest": g["time"].max(), "earliest": g["time"].min()})
    lat, lon = first.loc[agg.index, "rx_lat"].astype(float).to_numpy(), first.loc[agg.index, "rx_lon"].astype(float).to_numpy()
    paths = [_path(float(home[0]), float(home[1]), a, o) for a, o in zip(lat, lon)]
    rec = pd.DataFrame({"band": agg.index.get_level_values(0), "rx": agg.index.get_level_values(1), "adj": agg["adj"].astype(float).to_numpy(),
                        "reports": agg["reports"].astype(int).to_numpy(), "km": [k for k, _ in paths], "bearing": [b for _, b in paths],
                        "region": [region_of(rx, (a, o)) for rx, a, o in zip(agg.index.get_level_values(1), lat, lon)],
                        "recent": (agg["latest"] > half).to_numpy(), "earlier": (agg["earliest"] <= half).to_numpy()})
    rec["margin"] = rec["adj"] - threshold
    rec["chance"] = chance(rec["margin"])
    rec["verdict"] = [_label_margin(m, margin_db, 0.0) for m in rec["margin"]]
    return rec


def analyze(spots, home, power_w, mode, end, window_min=60, antenna_db=0.0, margin_db=3.0, dx_spots=None):
    """What the spots in the last `window_min` minutes say about a signal of `power_w` watts in `mode`.

    Each receiver's reports on a band are restated for your power (and an antenna adjustment in dB), and the middle of those is
    compared with the mode's threshold: that is the receiver's margin. Returns a dict with
      'receivers': one row per receiver and band (margin, distance, bearing, region, reports),
      'bands': one row per band (status, counts, farthest good receiver, trend),
      'regions': band x region table of the margin at a typical good receiver (75th percentile) and its receiver count,
      'power_needed': band x region watts needed to reach that typical receiver with `margin_db` to spare,
      'dx': the farthest receivers that would hear you.

    `dx_spots`, if given, is a wider set of spots (from stations farther out, the nearby ones included) used only for the DX regions:
    few stations near you reach far, and the stations a few hundred miles further out see the same DX openings (checked against
    real QSOs and RBN spots in Nov 2026). The bands, their status and the US and Canada regions still come from `spots` alone."""
    threshold = MODES[mode]
    your_dbm = 10 * math.log10(max(power_w, 1e-6) * 1000)
    start = end - timedelta(minutes=window_min)
    s = spots[(spots["time"] > start) & (spots["time"] <= end)].copy()
    empty = {"receivers": pd.DataFrame(), "bands": pd.DataFrame(), "regions": pd.DataFrame(), "regions_n": pd.DataFrame(),
             "power_needed": pd.DataFrame(), "dx": pd.DataFrame(), "chance": pd.DataFrame(), "regions_tx": pd.DataFrame(),
             "series": {}, "n_spots": 0, "n_tx": 0}
    if s.empty:
        return empty
    half = end - timedelta(minutes=window_min / 2)
    s = s.reset_index(drop=True)
    rec = _receivers(s, home, your_dbm, antenna_db, threshold, margin_db, half)
    where = {(b, r): reg for b, r, reg in zip(rec["band"], rec["rx"], rec["region"])}
    s["region"] = [where.get((b, r)) for b, r in zip(s["band"], s["rx"])]
    all_rec, all_s = rec, s         # what the regions are worked out from: the nearby stations, with the DX regions from the wider set if there is one
    if dx_spots is not None:
        w = dx_spots[(dx_spots["time"] > start) & (dx_spots["time"] <= end) & dx_spots["band"].isin(set(rec["band"]))].copy()  # only bands the tiles show
        if len(w):
            w = w.reset_index(drop=True)
            wrec = _receivers(w, home, your_dbm, antenna_db, threshold, margin_db, half)
            wwhere = {(b, r): reg for b, r, reg in zip(wrec["band"], wrec["rx"], wrec["region"])}
            w["region"] = [wwhere.get((b, r)) for b, r in zip(w["band"], w["rx"])]
            far_rec, far_s = wrec["region"].isin(DX_REGIONS), w["region"].isin(DX_REGIONS)
            all_rec = pd.concat([rec[~rec["region"].isin(DX_REGIONS)], wrec[far_rec]], ignore_index=True)
            all_s = pd.concat([s[~s["region"].isin(DX_REGIONS)], w[far_s]], ignore_index=True)
        else:
            all_rec, all_s = rec[~rec["region"].isin(DX_REGIONS)], s[~s["region"].isin(DX_REGIONS)]

    bands = []
    for band in [b for b in BAND_ORDER if b in set(rec["band"])]:
        r = rec[rec["band"] == band]
        good, marginal = r[r["verdict"] == "good"], r[r["verdict"] == "marginal"]
        sb = s[s["band"] == band]
        recent, earlier = int(r["recent"].sum()), int(r["earlier"].sum())
        trend = ("unclear" if len(r) < 8 else "new" if earlier == 0 else "opening" if recent >= 1.3 * earlier
                 else "fading" if recent <= 0.7 * earlier else "steady")  # a trend from a handful of receivers is noise
        skip_km = MIN_SKIP_MILES.get(band, 0) * 1.609344
        good_far, marginal_far = good[good["km"] >= skip_km], marginal[marginal["km"] >= skip_km]
        status = ("Open" if len(good_far) >= 3 else "Marginal" if len(good_far) + len(marginal_far) >= 2
                  else "Local" if len(good) >= 3 or len(good) + len(marginal) >= 2 else "Few" if len(r) < 2 else "Quiet")   # 1 receiver says too little to call a band quiet
        far = good.sort_values("km", ascending=False).head(1)
        bands.append({"Band": band, "Status": status, "Spots": len(sb), "Stations near you": sb["tx"].nunique(),
                      "Receivers": len(r), "Good": len(good), "Marginal": len(marginal), "Trend": trend,
                      "Farthest good (km)": float(far["km"].iloc[0]) if len(far) else float("nan"),
                      "Farthest good receiver": far["rx"].iloc[0] if len(far) else "",
                      "Farthest good region": far["region"].iloc[0] if len(far) else ""})
    bands = pd.DataFrame(bands).set_index("Band")
    s["bin"] = ((s["time"] - start).dt.total_seconds() // 300).astype(int)  # the strength of each band in 5-minute steps
    steps = int(math.ceil(window_min / 5))
    strength = s.groupby(["band", "bin"])["adj"].median()
    series = {band: pd.Series([float(strength[(band, i)]) if (band, i) in strength.index else float("nan") for i in range(steps)])
              .rolling(3, center=True, min_periods=1).mean().where(lambda v: v.notna()).tolist() for band in bands.index}

    regions = all_rec.groupby(["band", "region"])["margin"].quantile(0.75).unstack()
    regions_n = all_rec.groupby(["band", "region"]).size().unstack(fill_value=0)
    chances = all_rec.groupby(["band", "region"])["chance"].mean().unstack()
    regions_tx = all_s.groupby(["band", "region"])["tx"].nunique().unstack(fill_value=0)
    order_b = [b for b in BAND_ORDER if b in regions.index]
    order_r = [r for r in REGION_ORDER if r in regions.columns]
    regions, regions_n = regions.reindex(order_b)[order_r], regions_n.reindex(order_b)[order_r]
    chances, regions_tx = chances.reindex(order_b)[order_r], regions_tx.reindex(order_b)[order_r]
    extra_db = margin_db - regions  # the dB more (or less, if negative) than your power that a typical receiver would need
    power_needed = power_w * 10 ** (extra_db / 10)

    dx = all_rec[all_rec["margin"] >= 0].sort_values("km", ascending=False).head(12)
    return {"receivers": all_rec, "bands": bands, "regions": regions, "regions_n": regions_n, "power_needed": power_needed,
            "dx": dx, "chance": chances, "regions_tx": regions_tx, "series": series, "n_spots": len(s), "n_tx": int(s["tx"].nunique())}


HEAT_COLUMNS = ["rx", "band", "lat", "lon", "windows"]


def heat_points(receivers, home):
    """The receivers of an analysis (its 'receivers' table, or part of it) as points for a heat map: rx, band, lat, lon and `windows`, the weight of each point,
    which is 1, so every receiver and band counts once and a busy receiver cannot outweigh the rest (the heat is how many receivers are in a place). The place is found
    again from the distance and bearing the table keeps, which came from the receiver's own reported position."""
    if receivers is None or len(receivers) == 0:
        return pd.DataFrame(columns=HEAT_COLUMNS)
    places = [Geodesic.WGS84.Direct(float(home[0]), float(home[1]), float(b), float(k) * 1000) for k, b in zip(receivers["km"], receivers["bearing"])]
    return pd.DataFrame({"rx": receivers["rx"].to_numpy(), "band": receivers["band"].to_numpy(), "lat": [p["lat2"] for p in places],
                         "lon": [p["lon2"] for p in places], "windows": 1.0})
