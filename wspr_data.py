"""WSPR spots for FarField Lab, from the public wspr.live database.

wspr.live mirrors wsprnet.org's spot archive and exposes it over a plain HTTP SQL interface. A spot is one
receiver decoding one WSPR transmission, so it lines up with an RBN spot: spotter, frequency, SNR, time. Unlike RBN,
every spot also carries the receiver's own location and the transmit power, so no skimmer list is needed and
power differences between two tests can be corrected for.

Run `python wspr_data.py K5SWA` to print the last few hours of spots for a callsign (handy for checking access).
"""
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from rbn_data import get_band

WSPR_URL = "https://db1.wspr.live/"
HEADERS = {"User-Agent": "FarField-Lab (personal project)"}
MAX_ROWS = 300_000
MAX_LISTEN_ROWS = 600_000
# wspr.live numbers its bands by the first digits of the frequency; see https://wspr.live
BAND_CODES = {"160m": 1, "80m": 3, "60m": 5, "40m": 7, "30m": 10, "20m": 14, "17m": 18,
              "15m": 21, "12m": 24, "10m": 28, "6m": 50}
# The bands below HF and above 6m, as the first and last wspr.live code each one uses. A VHF/UHF band takes several codes (2m is
# 144, 145 and 146; 70cm is 430, 432, 439 and so on). They are kept out of BAND_CODES on purpose: the Band conditions page asks
# wspr.live for every code in that table, and 630m alone has about 160,000 spots a day, which would crowd out the HF spots it is about.
OTHER_BAND_CODES = {"2200m": (-1, -1), "630m": (0, 0), "4m": (70, 70), "2m": (144, 147), "70cm": (420, 449), "23cm": (1240, 1299)}
# every band a station can be loaded or compared on, as (first code, last code)
STATION_BAND_CODES = {**OTHER_BAND_CODES, **{band: (code, code) for band, code in BAND_CODES.items()}}


def band_filter(band):
    """The SQL test for one band's spots, e.g. 'band = 14' or 'band BETWEEN 144 AND 147'. The numbers come from the tables above."""
    lo, hi = STATION_BAND_CODES[band]
    return f"band = {lo}" if lo == hi else f"band BETWEEN {lo} AND {hi}"
# wspr.live only honours a bare ?query= (no bound parameters), so anything that goes into the SQL is
# checked first. WSPR callsigns are letters, digits and '/'.
CALL_RE = re.compile(r"^[A-Z0-9]{1,6}(/[A-Z0-9]{1,4})?$|^[A-Z0-9]{1,4}/[A-Z0-9]{1,6}$")

COLUMNS = ["spotter", "dx", "freq", "snr", "time", "band", "power", "drift", "rx_lat", "rx_lon", "rx_loc", "tx_loc"]


def empty_spots():
    """A spot table with no rows but the same column types as a full one, so joining it to another keeps the times as times."""
    df = pd.DataFrame({c: pd.Series(dtype="float64") for c in COLUMNS})
    df["time"] = pd.Series(dtype="datetime64[us]")
    for c in ("spotter", "dx", "band", "rx_loc", "tx_loc"):
        df[c] = pd.Series(dtype="object")
    return df[COLUMNS]


class WsprError(RuntimeError):
    """A problem talking to wspr.live that is worth showing to the user as-is."""


def clean_callsign(callsign):
    call = (callsign or "").strip().upper()
    if not CALL_RE.fullmatch(call):
        raise WsprError(f"{callsign!r} doesn't look like a WSPR callsign (letters, digits and one '/' only).")
    return call


def _utc_naive(dt):
    """Naive UTC datetime, as wspr.live stores times."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def fetch_wspr_spots(tx_call, start, end, band=None, timeout=90):
    """WSPR spots heard from `tx_call` between two UTC datetimes.

    Returns (DataFrame, truncated). Columns follow the RBN spot table (spotter, dx, freq in kHz, snr, time,
    band) plus power (dBm), drift, and the receiver's rx_lat / rx_lon / rx_loc and the transmitter's tx_loc.
    A receiver that decodes the same transmission twice is counted once, at its strongest decode.
    `truncated` is True when the row limit was hit; the newest spots are kept and the oldest are the ones missing.
    """
    call = clean_callsign(tx_call)
    start, end = _utc_naive(start), _utc_naive(end)
    if end <= start:
        raise WsprError("The end time must be after the start time.")
    band_sql = f" AND {band_filter(band)}" if band in STATION_BAND_CODES else ""
    query = (
        "SELECT time, tx_sign, tx_loc, rx_sign, rx_loc, rx_lat, rx_lon, frequency, power, snr, drift "
        f"FROM wspr.rx WHERE tx_sign = '{call}'{band_sql} "
        f"AND time BETWEEN '{start:%Y-%m-%d %H:%M:%S}' AND '{end:%Y-%m-%d %H:%M:%S}' "
        f"ORDER BY time DESC LIMIT {MAX_ROWS} FORMAT JSONCompact"  # newest first: if the limit bites, the old spots go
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
        rows = reply["data"]
        names = [c["name"] for c in reply["meta"]]
    except (ValueError, KeyError) as exc:
        raise WsprError(f"wspr.live sent an unexpected reply: {resp.text[:200].strip()}") from exc

    if not rows:
        return empty_spots(), False
    raw = pd.DataFrame(rows, columns=names)  # JSONCompact sends bare arrays, which is about half the size
    df = pd.DataFrame({
        "spotter": raw["rx_sign"].str.upper(),
        "dx": raw["tx_sign"].str.upper(),
        "freq": raw["frequency"].astype(float) / 1000.0,  # Hz -> kHz, as everywhere else in the app
        "snr": raw["snr"].astype(float),
        "time": pd.to_datetime(raw["time"]),
        "power": raw["power"].astype(float),  # dBm
        "drift": raw["drift"].astype(float),
        "rx_lat": raw["rx_lat"].astype(float),
        "rx_lon": raw["rx_lon"].astype(float),
        "rx_loc": raw["rx_loc"],
        "tx_loc": raw["tx_loc"],
    })
    df["band"] = df["freq"].apply(get_band)
    df = df[df["rx_loc"].astype(bool)]  # a receiver with no grid can't be placed
    df = (df.sort_values("snr", ascending=False)
            .drop_duplicates(["time", "spotter"])
            .sort_values("time", kind="stable")
            .reset_index(drop=True))
    return df[COLUMNS], len(rows) >= MAX_ROWS


def fetch_listening(band, start, end, timeout=120):
    """Which receivers were decoding anything on `band` (a name like '20m') in each transmission slot, from ANY
    transmitter. A receiver that reported nothing in a slot may well not have been listening on that band: many WSPR
    receivers hop between bands. Returns (DataFrame(time, spotter), truncated)."""
    if band not in STATION_BAND_CODES:
        raise WsprError(f"{band!r} is not a band wspr.live knows.")
    start, end = _utc_naive(start), _utc_naive(end)
    query = (f"SELECT time, rx_sign FROM wspr.rx WHERE {band_filter(band)} "
             f"AND time BETWEEN '{start:%Y-%m-%d %H:%M:%S}' AND '{end:%Y-%m-%d %H:%M:%S}' "
             f"GROUP BY time, rx_sign LIMIT {MAX_LISTEN_ROWS} FORMAT JSONCompact")
    try:
        resp = requests.get(WSPR_URL, params={"query": query}, headers=HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise WsprError(f"Couldn't reach wspr.live ({exc.__class__.__name__}).") from exc
    if resp.status_code != 200:
        raise WsprError(f"wspr.live returned HTTP {resp.status_code}.")
    try:
        reply = resp.json()
        rows, names = reply["data"], [c["name"] for c in reply["meta"]]
    except (ValueError, KeyError) as exc:
        raise WsprError("wspr.live sent an unexpected reply.") from exc
    if not rows:
        return pd.DataFrame(columns=["time", "spotter"]), False
    raw = pd.DataFrame(rows, columns=names)
    return (pd.DataFrame({"time": pd.to_datetime(raw["time"]), "spotter": raw["rx_sign"].str.upper()}),
            len(rows) >= MAX_LISTEN_ROWS)


GRID_OK = re.compile(r"^[A-R]{2}\d{2}([A-X]{2})?$", re.IGNORECASE)     # what a WSPR spot can carry: 4 or 6 characters


def choose_grid(values):
    """The grid square a transmitter reports in its spots: the 6-character grid when any spot has one, else the 4-character one, and the
    one reported most often when they differ (a portable station moving about). Anything that is not a valid grid is ignored. None when
    no spot gives a usable grid, which is the only time a caller should fall back on a guess from the callsign."""
    grids = []
    for value in values:
        text = value.strip() if isinstance(value, str) else ""
        if GRID_OK.match(text):
            grids.append(f"{text[:2].upper()}{text[2:4]}{text[4:6].lower()}")
    if not grids:
        return None
    longest = [g for g in grids if len(g) == 6]
    return Counter(longest or grids).most_common(1)[0][0]


def grid_from_spots(spots, call=None):
    """The transmitter's grid square as the loaded spots themselves report it (see choose_grid), or None. `call` limits it to one
    transmitter's spots when a table holds two."""
    if spots is None or len(spots) == 0 or "tx_loc" not in spots:
        return None
    rows = spots if call is None or "dx" not in spots else spots[spots["dx"] == call]
    return choose_grid(rows["tx_loc"])


def latest_tx_grid(call, days=7, timeout=30):
    """The grid square a callsign's recent WSPR spots report, or None when it has sent none lately. One small question to wspr.live,
    for pages that need to know where a station is before they have its spots."""
    call = clean_callsign(call)
    end = datetime.now(timezone.utc).replace(tzinfo=None)
    start = end - timedelta(days=days)
    query = (f"SELECT tx_loc FROM wspr.rx WHERE tx_sign = '{call}' AND time BETWEEN '{start:%Y-%m-%d %H:%M:%S}' "
             f"AND '{end:%Y-%m-%d %H:%M:%S}' ORDER BY time DESC LIMIT 200 FORMAT JSONCompact")
    try:
        resp = requests.get(WSPR_URL, params={"query": query}, headers=HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise WsprError(f"Couldn't reach wspr.live ({exc.__class__.__name__}).") from exc
    if resp.status_code != 200:
        raise WsprError(f"wspr.live returned HTTP {resp.status_code}.")
    try:
        return choose_grid(row[0] for row in resp.json()["data"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise WsprError("wspr.live sent an unexpected reply.") from exc


def receiver_locations(spots):
    """{receiver callsign: (lat, lon)} taken from the spots themselves (the same shape as the RBN skimmer list)."""
    last = spots.drop_duplicates("spotter", keep="last")
    return {r.spotter: (r.rx_lat, r.rx_lon) for r in last.itertuples()}


if __name__ == "__main__":
    who = sys.argv[1] if len(sys.argv) > 1 else "K5SWA"
    now = datetime.now(timezone.utc)
    spots, cut = fetch_wspr_spots(who, now - timedelta(hours=3), now)
    print(f"{len(spots)} spots from {spots['spotter'].nunique() if len(spots) else 0} receivers"
          + (" (row limit hit)" if cut else ""))
    print(spots.head(8).to_string(index=False))
