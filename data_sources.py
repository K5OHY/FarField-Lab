"""Getting spots and skimmer locations: the RBN daily download and pasted rows, WSPR from wspr.live, and the skimmer list."""
import io
import time
import re
import threading
import zipfile
from datetime import datetime, timezone
from io import BytesIO

import pandas as pd
import requests
import streamlit as st

import disk_cache
import example_data
import frozen_data
from conditions import fetch_nearby
from log_check import HOME_POINT_SOURCES, LISTENING_SLOT, _NORTH_AMERICA, finish_place, home_in_grid, listening_day, listening_from_zip, listening_rows, listening_table
from wspr_data import HEADERS
from rbn_data import add_callbook_places, country_location, get_band, load_skimmers, lookup_callsign_location, maidenhead_to_latlon, refresh_skimmer_cache
from wspr_data import clean_callsign, fetch_listening, fetch_wspr_spots, grid_from_spots, latest_tx_grid


# ----------------------------------------------------------------- data loading

def rbn_day_zip(date):
    """The bytes of one day's RBN history file (date as YYYYMMDD), from the disk cache or downloaded."""
    raw = disk_cache.get_bytes("rbnzip", date)  # a day's file never changes once published, and it serves every callsign
    if raw is None:
        resp = requests.get(f"https://data.reversebeacon.net/rbn_history/{date}.zip", timeout=180)
        if resp.status_code == 404:
            raise RuntimeError(f"RBN has no data file for {date} yet. Try an earlier date.")
        resp.raise_for_status()
        raw = resp.content
        if not zipfile.is_zipfile(BytesIO(raw)):          # a busy-server or maintenance page sent instead of the file: never kept, so the next try asks again
            raise zipfile.BadZipFile(f"RBN sent something that is not its file for {date}")
        disk_cache.put_bytes("rbnzip", date, raw)
    return raw


def download_rbn_day(date, callsign):
    """One day of RBN history, only the spots of `callsign`: the saved copy when an example log holds this callsign and day, else the download. The saved copy is
    asked first and is not cached here, because two examples can be cut from one day of one callsign and each has its own stretch of spots."""
    saved = frozen_data.spots(date, callsign)
    return saved if saved is not None else _download_rbn_day(date, callsign)


TEXT_COLUMNS = ("callsign", "de_pfx", "de_cont", "dx", "dx_pfx", "dx_cont", "mode", "band", "date", "tx_mode")     # in RBN's daily file


def _from_collector(date, callsign):
    """`callsign`'s spots on a finished day from the collector's archive (a few kilobytes), read into the same table the daily file gives, or None when
    there is no collector or it does not keep that day. The columns are given their types here, because a callsign's few lines alone would not show,
    for example, that a column of whole numbers can also be empty."""
    import live_rbn
    text = live_rbn.archived("spots", date, callsign)
    if text is None:
        return None
    try:
        df = pd.read_csv(io.StringIO(text), dtype={c: "str" for c in TEXT_COLUMNS})
    except (ValueError, pd.errors.ParserError):
        return None
    for c in ("db", "freq", "speed"):
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def _tidy_day(df):
    """A callsign's spots from the daily file (or the collector's copy of it), with the names and types the rest of the app uses."""
    df = df.rename(columns={"callsign": "spotter", "db": "snr", "date": "time"})
    for c in ("snr", "freq", "speed"):           # always decimals, so a day read from RBN's file and the same day from the collector give the same table
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    df["time"] = pd.to_datetime(df["time"])
    if "band" not in df.columns:
        df["band"] = df["freq"].apply(get_band)
    return df


@st.cache_data(show_spinner=False, ttl=3600)
def _download_rbn_day(date, callsign):
    """One day of RBN history, only the spots of `callsign`: from the collector's archive when it keeps the day (a few kilobytes), otherwise downloaded from
    RBN and searched (streamed, never written to disk). The same reading of the file also makes the day's table of which skimmers were listening
    (log_check.listening_day), which the Log page asks for next, and keeps it in the disk cache, so the large file is read once."""
    kept = _from_collector(date, callsign)
    if kept is not None:
        return _tidy_day(kept)
    raw = rbn_day_zip(date)
    listen = None if disk_cache.has_frame(LISTEN_CACHE, date) else []

    with zipfile.ZipFile(BytesIO(raw)) as z:
        name = next((n for n in z.namelist() if n.endswith(".csv")), None)
        if name is None:
            raise RuntimeError("No CSV file found in the RBN ZIP archive")
        with z.open(name) as f:
            parts = []
            for c in pd.read_csv(f, chunksize=500_000):
                parts.append(c[c["dx"] == callsign])
                if listen is not None:
                    listen.append(listening_rows(c))
    if listen is not None:
        disk_cache.put_frame(LISTEN_CACHE, date, listening_table(listen))

    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    return _tidy_day(df)


SCORES_3830 = re.compile(r"^https?://(www\.)?3830scores\.com/(editionscores|currecscores)\.php\?arg=([A-Za-z0-9]+)")


def scores_3830_url(text):
    """The full score list (editionscores.php) for a 3830scores.com link to a contest's scores (its summary page works too: both carry the same
    arg), or None for anything else, so the page fetches nothing but 3830's own score lists."""
    m = SCORES_3830.match((text or "").strip())
    return f"https://www.3830scores.com/editionscores.php?arg={m.group(3)}" if m else None


def place_3830(arg, station, final):
    """Your place in your class in one 3830 session, from its score page: {'rank', 'entries', 'class'}, or None when the station is not on it.
    Only the answer is kept, on disk: a settled session (`final`) is read once, a recent one again after 6 hours."""
    import log_contest as kc
    if not re.fullmatch(r"[A-Za-z0-9]+", str(arg or "")):
        return None
    key = f"{arg}|{station}"
    hit = disk_cache.get_frame("3830place", key)
    if hit is not None:
        frame, meta = hit
        if meta.get("final") or time.time() - meta.get("at", 0) < 6 * 3600:
            return None if frame.empty else {"rank": int(frame.iloc[0]["rank"]), "entries": int(frame.iloc[0]["entries"]), "class": str(frame.iloc[0]["class"])}
    resp = requests.get(f"https://www.3830scores.com/editionscores.php?arg={arg}", headers=HEADERS, timeout=30)
    resp.raise_for_status()
    found = kc.place_in(resp.text, station)
    frame = pd.DataFrame([found]) if found else pd.DataFrame(columns=["rank", "entries", "class"])
    disk_cache.put_frame("3830place", key, frame, {"at": time.time(), "final": bool(final)})
    return found


@st.cache_data(show_spinner=False, ttl=3600)
def load_3830_call(call):
    """The text of 3830scores.com's search by call (findcall.php) for one callsign: every score it posted, read when a contest log is loaded
    for the history of your scores; kept an hour, so a score posted after the log was first loaded shows up soon."""
    call = str(call or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,10}", call):
        raise ValueError("not a callsign")
    resp = requests.post("https://www.3830scores.com/findcall.php", data={"call": call}, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


@st.cache_data(show_spinner=False, ttl=12 * 3600)
def load_3830_list(arg):
    """The text of a 3830scores.com contest's list of sessions (listeditions.php), read when a contest log is loaded to find its session's
    scores; kept 12 hours for everyone, so the list is read about twice a day however many logs are loaded."""
    if not re.fullmatch(r"[A-Za-z0-9]+", str(arg or "")):
        raise ValueError("not a 3830 list")
    resp = requests.get(f"https://www.3830scores.com/listeditions.php?arg={arg}", headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


def edition_saturday(arg):
    """The Saturday of a past 3830 session listed by month only (NAQP), from the dates of the comments posted on it (log_contest.
    saturday_from_comments). Kept on disk: a past contest's date never changes. None when the page has no dates."""
    if not re.fullmatch(r"[A-Za-z0-9]+", str(arg or "")):
        raise ValueError("not a 3830 session")
    kept = disk_cache.get_bytes("3830saturday", arg)
    if kept:
        return pd.Timestamp(kept.decode())
    import log_contest
    resp = requests.get(f"https://www.3830scores.com/editioncomments.php?arg={arg}", headers=HEADERS, timeout=30)
    resp.raise_for_status()
    sat = log_contest.saturday_from_comments(resp.text)
    if sat is not None and sat < pd.Timestamp.now() - pd.Timedelta(days=14):     # comments still coming in for two weeks: keep only settled ones
        disk_cache.put_bytes("3830saturday", arg, f"{sat:%Y-%m-%d}".encode())
    return sat


@st.cache_data(show_spinner=False, ttl=6 * 3600)
def load_3830(url):
    """The text of a 3830scores.com score list, fetched once when the user gives its link (claimed scores change little after a contest)."""
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


@st.cache_data(show_spinner=False, ttl=24 * 3600, max_entries=20)
def rbn_field_spots(days, calls, start, end):
    """The CW CQ spots of the stations in `calls` between `start` and `end` (UTC), from RBN's daily files for `days` (YYYYMMDD): spotter, band,
    snr, time, speed, de_cont and dx, as the contest comparison reads them. Each day's file is read once (it is kept on disk for the Log page's own
    spots), streamed, and nothing but these rows is kept."""
    want, parts = set(calls), []
    for day in days:
        with zipfile.ZipFile(BytesIO(rbn_day_zip(day))) as z:
            name = next((n for n in z.namelist() if n.endswith(".csv")), None)
            if name is None:
                continue
            with z.open(name) as f:
                for c in pd.read_csv(f, chunksize=500_000, usecols=["callsign", "de_cont", "band", "dx", "mode", "db", "date", "speed", "tx_mode"],
                                     dtype={"de_cont": "str"}, keep_default_na=False, na_values={"db": [""], "speed": [""]}):   # RBN's "NA" is North America, not missing
                    c = c[c["dx"].isin(want) & (c["tx_mode"] == "CW") & (c["mode"] == "CQ")]
                    if len(c):
                        c = c.assign(date=pd.to_datetime(c["date"]))
                        parts.append(c[(c["date"] >= start) & (c["date"] <= end)])
    cols = ["spotter", "band", "snr", "time", "speed", "de_cont", "dx"]
    if not parts:
        return pd.DataFrame({c: [] for c in cols})
    df = pd.concat(parts, ignore_index=True).rename(columns={"callsign": "spotter", "db": "snr", "date": "time"})
    for c in ("snr", "speed"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df[cols]


US_CALL = re.compile(r"^(A[A-L]|[KNW][A-Z]?)[0-9][A-Z]{1,3}$")       # the collector's own test (collector/rbn_service.US_CALL_RE)


CQ_DAY_SLOT = "15min"      # rbn_cq_day keeps each skimmer's spots of a station on a band once per 15 minutes: the finest step a contest card uses


def rbn_cq_day(day):
    """Every US station's CW CQ spots on every band in RBN's daily file for `day` (YYYYMMDD), one row per skimmer, station, band and 15 minutes
    (spotter, cont: the skimmer's continent, dx, band, time: the 15 minutes' start). Read from the day's file once and kept on disk (a few MB,
    against 11 MB for the file), so another band or stretch of the day is cut from it in a moment. Raises RuntimeError when RBN has no file yet."""
    hit = disk_cache.get_frame("rbn_cq_day", day)
    if hit:                                     # the disk copy is CSV: RBN's "NA" (North America) comes back as missing, and an unknown one was kept as "?"
        return hit[0].assign(cont=hit[0]["cont"].fillna("NA").replace("?", ""))
    parts = []
    with zipfile.ZipFile(BytesIO(rbn_day_zip(day))) as z:
        name = next((n for n in z.namelist() if n.endswith(".csv")), None)
        if name is not None:
            with z.open(name) as f:
                for c in pd.read_csv(f, chunksize=500_000, usecols=["callsign", "de_cont", "band", "dx", "mode", "date", "tx_mode"],
                                     dtype=str, keep_default_na=False):     # RBN's "NA" is North America, not missing
                    c = c[(c["tx_mode"] == "CW") & (c["mode"] == "CQ")]
                    if len(c):
                        us = c["dx"].map(lambda x: bool(US_CALL.match(max(str(x).upper().split("/"), key=len)))).astype(bool)
                        parts.append(c.loc[us, ["callsign", "de_cont", "dx", "band", "date"]])
    cols = ["spotter", "cont", "dx", "band", "time"]
    if parts:
        df = pd.concat(parts, ignore_index=True).rename(columns={"callsign": "spotter", "de_cont": "cont"})
        df["time"] = pd.to_datetime(df.pop("date")).dt.floor(CQ_DAY_SLOT)
        df = df.drop_duplicates(cols).reset_index(drop=True)[cols]
    else:
        df = pd.DataFrame({c: [] for c in cols})
    disk_cache.put_frame("rbn_cq_day", day, df.assign(cont=df["cont"].replace("", "?")))
    return df


def rbn_band_cq(day, band, start, end, slot_min=60):
    """Every US station's CW CQ spots on `band` between `start` and `end` (UTC, on 15-minute marks) from RBN's daily file for `day` (YYYYMMDD),
    one row per skimmer, station and slot of slot_min minutes (spotter, cont: the skimmer's continent, dx, time: the slot's start): what the
    collector's window gives for the last two days, for older ones. Cut from rbn_cq_day. Raises RuntimeError when RBN has no file for the day yet."""
    d = rbn_cq_day(day)
    cols = ["spotter", "cont", "dx", "time"]
    d = d[(d["band"] == band) & (d["time"] >= pd.Timestamp(start)) & (d["time"] < pd.Timestamp(end))]
    if not len(d):
        return pd.DataFrame({c: [] for c in cols})
    return d.assign(time=d["time"].dt.floor(f"{slot_min}min")).drop_duplicates(cols).reset_index(drop=True)[cols]


def rbn_from_collector(start, end, band, slot_min=60):
    """The same as rbn_band_cq, from the live collector's window, for a stretch in its last two days before RBN posts the day's file; None when
    there is no collector or it cannot answer a window. The skimmer's continent is told from its callsign."""
    import live_rbn
    import log_contest as kc
    df = live_rbn.window(start, end, band, slot_min)
    if df is None:
        return None
    cols = ["spotter", "cont", "dx", "time"]
    if not len(df):
        return pd.DataFrame({c: [] for c in cols})
    df = df.assign(time=pd.to_datetime(df["time"]).dt.floor(f"{slot_min}min"),
                   cont=df["spotter"].map(lambda s: kc.receiver_continent(str(s).split("-")[0].upper())))
    return df[cols].drop_duplicates().reset_index(drop=True)


def near_us(home, radius_km):
    """A function giving, of a set of callsigns, those of US licences within `radius_km` of `home` (at their mailing ZIP code; see rbn_clues)."""
    import numpy as np
    import rbn_clues
    from conditions import _km_between

    def near(calls):
        calls = sorted(calls)
        if not calls:
            return set()
        lat, lon = rbn_clues.places(calls)
        with np.errstate(invalid="ignore"):
            km = _km_between(home[0], home[1], lat, lon)
        return {c for c, k in zip(calls, km) if k <= radius_km}
    return near


# A row copied from the RBN spots page:
#   K1RA-4  K5OHY  DM81wx  1443 mi  14073.0  CW  CQ  7 dB  25 wpm  1908z 26 Sep  94 seconds ago
PASTE_ROW_RE = re.compile(
    r"^\W*(?P<spotter>[A-Z0-9/-]+)\s+(?P<dx>[A-Z0-9/-]+)\s+(?:[A-R]{2}\d{2}\w*\s+)?"
    r"(?:[\d,.]+\s*(?:mi|km)\s+)?(?P<freq>\d+\.\d+)\s+(?P<tx>\S+)\s+(?P<kind>\S+)\s+(?P<snr>-?\d+)\s*dB\b"
    r"(?:.*?\b(?P<speed>\d+)\s*wpm\b)?.*?(?P<time>\d{4})z\s+(?P<day>\d{1,2})\s+(?P<month>[A-Za-z]{3})",
    re.IGNORECASE,
)


def parse_pasted_data(text):
    """Parse rows copied from the RBN spots web page (header lines and trailing 'seen' column are ignored)."""
    year = datetime.now(timezone.utc).year
    rows, unread = [], []
    for line in filter(None, (l.strip() for l in text.splitlines())):
        m = PASTE_ROW_RE.match(line)
        if not m:
            if "spotter" not in line.lower():  # the copied header row is expected, anything else isn't
                unread.append(line)
            continue
        try:
            when = datetime.strptime(f"{year} {m['time']}z {m['day']} {m['month'].title()}", "%Y %H%Mz %d %b")
            speed = float(m["speed"]) if m["speed"] else float("nan")
            rows.append([m["spotter"].upper(), m["dx"].upper(), float(m["freq"]), float(m["snr"]), when, speed, m["tx"].upper(), m["kind"].upper()])
        except ValueError:
            unread.append(line)
    if not rows:
        raise RuntimeError("Couldn't read any spot rows from the pasted text."
                           + (f" The first line I couldn't read was: {unread[0][:120]!r}" if unread else ""))
    df = pd.DataFrame(rows, columns=["spotter", "dx", "freq", "snr", "time", "speed", "tx_mode", "mode"])   # the names the daily file uses
    df["band"] = df["freq"].apply(get_band)
    return df


@st.cache_data(show_spinner=False, ttl=3600)
def skimmer_data():
    """Check hourly whether the skimmer list is stale (it only re-downloads if >24h old), so a
    long-running server keeps itself up to date. Returns (skimmers, status message)."""
    _, msg = refresh_skimmer_cache()
    return load_skimmers(), msg


def place_old_skimmers(skimmers, spotters):
    """Places the skimmers that heard you and are on no skimmer list (they have left RBN since) at their callbook home grid square, changing `skimmers` in
    place, and returns {spotter: (grid, source)} for them. The first time takes a few seconds; the answers are kept, so a page drawn again does not wait."""
    with st.spinner("Looking up skimmers that are no longer on RBN's list…"):
        return add_callbook_places(skimmers, spotters)


def find_home(callsign, grid_override, skimmers, spot_grid=None):
    """(lat, lon, label, note) for the map pin, without drawing anything: `note` is the warning to show when the place is only approximate,
    else None. In order: the grid typed in, the grid the station's own WSPR spots report (`spot_grid`), then a lookup of the callsign. The
    lookup ends at the centre of the country, which can be hundreds of km off, so it is the last resort."""
    if grid_override.strip():
        grid = grid_override.strip()
        lat, lon = maidenhead_to_latlon(grid)
        return lat, lon, f"{grid[:2].upper()}{grid[2:]} (manual)", None
    if spot_grid:
        lat, lon = maidenhead_to_latlon(spot_grid)
        return lat, lon, f"{spot_grid} from your WSPR spots", None
    found = lookup_callsign_location(callsign, skimmers)
    if not found:
        raise RuntimeError(
            f"Couldn't find a location for {callsign}. Enter your grid square in the sidebar to place the pin.")
    lat, lon, grid, source = found
    note = (f"No exact location found for {callsign}, so the pin is at the {source}. Enter your grid square in the sidebar for an accurate map."
            if "approximate" in source else None)
    return lat, lon, f"{grid or f'{lat:.2f}, {lon:.2f}'} via {source}", note


def resolve_home(callsign, grid_override, skimmers, spot_grid=None):
    """Return (lat, lon, label) for the map pin (see find_home), showing a warning when the place is only approximate."""
    lat, lon, label, note = find_home(callsign, grid_override, skimmers, spot_grid)
    if note:
        st.warning(note)
    return lat, lon, label


SETTLED_HOURS = 1  # wspr.live has everything for a period within minutes; an hour on is long past any late reports


def _settled(end):
    """True when a period ended long enough ago that nothing more will arrive for it, so what was fetched can be reused."""
    return pd.Timestamp(end) <= pd.Timestamp(datetime.now(timezone.utc).replace(tzinfo=None)) - pd.Timedelta(hours=SETTLED_HOURS)


def load_wspr(tx_call, start, end):
    """WSPR spots from wspr.live. A period that has ended is remembered, because it will not change and wspr.live allows the whole
    site only 20 requests a minute. A period that reaches into the last hour is always fetched fresh, so a test you have only just
    sent is there."""
    key = f"{clean_callsign(tx_call)}|{pd.Timestamp(start):%Y-%m-%d %H:%M:%S}|{pd.Timestamp(end):%Y-%m-%d %H:%M:%S}"
    settled = _settled(end)
    if settled:
        hit = disk_cache.get_frame("wspr", key)
        if hit:
            return hit[0], bool(hit[1].get("truncated"))
    spots, truncated = fetch_wspr_spots(tx_call, start, end)
    if settled and len(spots.columns):
        disk_cache.put_frame("wspr", key, spots, {"truncated": bool(truncated)})
    return spots, truncated


@st.cache_data(show_spinner=False, ttl=60)
def load_listening(band, start, end, example=None):
    """Which receivers were decoding on `band` in each slot. Remembered for a minute because the screen redraws often. The
    saved examples carry their own copy, so they work without asking wspr.live (`example` is the one that is open)."""
    saved = example_data.listening(band, start, end, example)
    if saved is not None:
        return saved
    key = f"{band}|{pd.Timestamp(start):%Y-%m-%d %H:%M:%S}|{pd.Timestamp(end):%Y-%m-%d %H:%M:%S}"
    settled = _settled(end)
    if settled:
        hit = disk_cache.get_frame("listening", key)
        if hit:
            return hit[0], bool(hit[1].get("truncated"))
    listening, truncated = fetch_listening(band, start, end)
    if settled and len(listening.columns):
        disk_cache.put_frame("listening", key, listening, {"truncated": bool(truncated)})
    return listening, truncated


def load_nearby(lat, lon, radius_km, start, end):
    """WSPR spots from every transmitter within `radius_km` of a point, as the Band conditions page uses them. Like load_wspr, a period
    that has ended is remembered on disk, because it will not change and wspr.live allows the whole site only 20 requests a minute."""
    saved = frozen_data.nearby(lat, lon, radius_km, start, end)         # an example log's stretch, kept with the example
    if saved is not None:
        return saved
    key = f"{lat:.3f}|{lon:.3f}|{radius_km:.0f}|{pd.Timestamp(start):%Y-%m-%d %H:%M:%S}|{pd.Timestamp(end):%Y-%m-%d %H:%M:%S}"
    settled = _settled(end)
    if settled:
        hit = disk_cache.get_frame("nearby", key)
        if hit:
            return hit[0]
    spots, _ = fetch_nearby(lat, lon, radius_km, pd.Timestamp(start).to_pydatetime(), pd.Timestamp(end).to_pydatetime())
    if settled and len(spots.columns):
        disk_cache.put_frame("nearby", key, spots)
    return spots


def load_nearby_band(lat, lon, radius_km, start, end, band):
    """WSPR spots on one band from every transmitter within `radius_km` of a point, for the contest band in other years. A stretch that has ended
    is kept on disk, as it will not change."""
    key = f"{lat:.3f}|{lon:.3f}|{radius_km:.0f}|{band}|{pd.Timestamp(start):%Y-%m-%d %H:%M:%S}|{pd.Timestamp(end):%Y-%m-%d %H:%M:%S}"
    settled = _settled(end)
    if settled:
        hit = disk_cache.get_frame("nearby_band", key)
        if hit:
            return hit[0]
    spots, _ = fetch_nearby(lat, lon, radius_km, pd.Timestamp(start).to_pydatetime(), pd.Timestamp(end).to_pydatetime(), bands=(band,))
    if settled and len(spots.columns):
        disk_cache.put_frame("nearby_band", key, spots)
    return spots


@st.cache_data(show_spinner=False, ttl=3600)
def load_rbn_listening(days, start, end):
    """The skimmers that spotted anyone between two times: (band, slot of 15 minutes, callsign). `days` are the YYYYMMDD files to read."""
    saved = frozen_data.listening(days, start, end)                      # an example log's stretch, kept with the example
    if saved is not None:
        return saved
    whole = listening_table([listening_for_day(d) for d in days])
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    keep = (whole["slot"] >= start.floor(LISTENING_SLOT)) & (whole["slot"] <= end)        # the slots that reach into the stretch, as the saved examples cut them
    return whole[keep].reset_index(drop=True)[["band", "slot", "b"]]


LISTEN_CACHE = "rbnlisten-rx"   # each receiver kept apart (W1AW-1 and W1AW-2 are two); the older "rbnlisten" files counted stations and are not read


def listening_for_day(date):
    """Which skimmers were listening on one day (YYYYMMDD), as (band, slot, receiver callsign): from the disk cache, where reading your spots for that day put it, or else
    from the collector's copy of the day, or read from the day's file now, and kept."""
    hit = disk_cache.get_frame(LISTEN_CACHE, date)
    if hit:
        table = hit[0]
        table["slot"] = pd.to_datetime(table["slot"])
        return table
    import live_rbn
    text = live_rbn.archived("receivers", date)              # the collector's copy, when it keeps the day: no 20 to 60 MB download
    table = None
    if text is not None:
        try:
            table = pd.read_csv(io.StringIO(text), dtype={"band": "str", "b": "str"})
            table["slot"] = pd.to_datetime(table["slot"])
        except (ValueError, KeyError, pd.errors.ParserError):
            table = None
    if table is None:
        table = listening_day(rbn_day_zip(date))
    disk_cache.put_frame(LISTEN_CACHE, date, table)
    return table


POTA_API = "https://api.pota.app"


def load_pota_park(ref):
    """POTA's record of a park, every activation listed for it, and its totals, from POTA's public data service: (park dict or None,
    activations as a table of call, date, total, cw, phone, data, and the totals dict or None). Only the park reference is sent. Raises
    RuntimeError when POTA cannot be reached (the totals alone failing is not an error: they are left out)."""
    def ask(url, params=None, timeout=20):
        for attempt in (1, 2):                    # one retry: a connection that is reset once usually works the second time
            try:
                resp = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
                resp.raise_for_status()
                return resp
            except requests.RequestException:
                if attempt == 2:
                    raise

    try:
        park = ask(f"{POTA_API}/park/{ref}")
        acts = ask(f"{POTA_API}/park/activations/{ref}", {"count": "all"}, 30)
        info, rows = (park.json() if park.content else None), (acts.json() or [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"POTA could not be reached ({exc.__class__.__name__}).") from exc
    try:
        totals = ask(f"{POTA_API}/park/stats/{ref}").json()
        totals = totals if isinstance(totals, dict) and "contacts" in totals else None
    except (requests.RequestException, ValueError):
        totals = None
    table = pd.DataFrame({"call": [str(r.get("activeCallsign", "")) for r in rows],
                          "date": pd.to_datetime([str(r.get("qso_date", "")) for r in rows], format="%Y%m%d", errors="coerce"),
                          "total": [int(r.get("totalQSOs") or 0) for r in rows], "cw": [int(r.get("qsosCW") or 0) for r in rows],
                          "phone": [int(r.get("qsosPHONE") or 0) for r in rows], "data": [int(r.get("qsosDATA") or 0) for r in rows]})
    return (info if isinstance(info, dict) and info.get("reference") else None), table.dropna(subset=["date"]).reset_index(drop=True), totals


SOTA_API = "https://api2.sota.org.uk/api"


def load_sota_summit(ref):
    """SOTA's record of a summit and every activation listed for it, from SOTA's public data service: (summit dict or None, activations as a table of
    call, date, total, cw, phone, data (SOTA gives the QSOs of an activation, not the modes, so the mode columns are 0), and None). Only the
    summit reference is sent. Raises RuntimeError when SOTA cannot be reached."""
    def ask(url):
        for attempt in (1, 2):
            try:
                resp = requests.get(url, headers=HEADERS, timeout=30)
                resp.raise_for_status()
                return resp
            except requests.RequestException:
                if attempt == 2:
                    raise

    try:
        summit = ask(f"{SOTA_API}/summits/{ref}").json()
        rows = ask(f"{SOTA_API}/activations/{ref}").json() or []
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"SOTA could not be reached ({exc.__class__.__name__}).") from exc
    dates = pd.to_datetime([str(r.get("activationDate", "")) for r in rows], utc=True, errors="coerce")
    table = pd.DataFrame({"call": [str(r.get("ownCallsign", "")) for r in rows], "date": dates.tz_localize(None).normalize() if len(rows) else pd.to_datetime([]),
                          "total": [int(r.get("qsos") or 0) for r in rows]}).assign(cw=0, phone=0, data=0)
    table["user_id"] = [int(r.get("userId") or 0) for r in rows]          # SOTA's number for the activator, to find their total on the Roll of Honour
    return (summit if isinstance(summit, dict) and summit.get("summitCode") else None), table.dropna(subset=["date"]).reset_index(drop=True), None


SOTA_ROLL_URL = "https://api-db2.sota.org.uk/rolls/activator/-1/0/all/all"


def load_sota_roll():
    """SOTA's activator Roll of Honour (all associations): one row per activator with call, user_id, points, bonus, total, summits and position. It is one list
    of about 15,000 activators (2 MB), fetched whole, so no callsign is sent; it is kept on disk for the UTC day. SOTA's list also carries each activator's
    account name, which can be an email address: it is dropped here and never kept or shown. Raises RuntimeError when SOTA cannot be reached."""
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    hit = disk_cache.get_frame("sotaroll", day)
    if hit and len(hit[0]):
        return hit[0]
    try:
        resp = requests.get(SOTA_ROLL_URL, headers=HEADERS, timeout=60)
        resp.raise_for_status()
        rows = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"SOTA's points table could not be read ({exc.__class__.__name__}).") from exc

    def number(x):
        try:
            return int(float(x))
        except (TypeError, ValueError):
            return 0
    table = pd.DataFrame([{"call": str(r.get("Callsign") or "").strip().upper(), "user_id": number(r.get("UserID")), "points": number(r.get("Points")),
                           "bonus": number(r.get("BonusPoints")), "total": number(r.get("totalPoints")), "summits": number(r.get("Summits")),
                           "position": str(r.get("Position") or "").strip()} for r in rows if isinstance(r, dict)],
                         columns=["call", "user_id", "points", "bonus", "total", "summits", "position"])
    if len(table):
        disk_cache.put_frame("sotaroll", day, table)
    return table


def sota_activator(roll, call, user_ids=()):
    """One activator's line of the Roll of Honour as a dict (points, bonus, total, summits, position, of), found by SOTA's user number when one is known (the
    summit's activation list gives it), else by callsign; None when they are not on it."""
    if roll is None or not len(roll):
        return None
    row = roll[roll["user_id"].isin([u for u in user_ids if u])] if user_ids else roll.iloc[0:0]
    if not len(row):
        row = roll[roll["call"] == str(call).upper()]
    if not len(row):
        return None
    r = row.iloc[0]
    return {"call": str(r["call"]), "points": int(r["points"]), "bonus": int(r["bonus"]), "total": int(r["total"]), "summits": int(r["summits"]),
            "position": str(r["position"]).lstrip("="), "shared": str(r["position"]).startswith("="), "of": int(len(roll)),
            "as_of": datetime.now(timezone.utc).strftime("%d %b %Y")}


_REF_PLACES = {}              # park or summit reference -> (lat, lon, name) or None: kept for as long as the app runs, so a reference is asked for once


def load_reference_places(pota_refs=(), sota_refs=(), workers=8):
    """Where the parks and summits are, for contacts made with another activator: {reference: (lat, lon, name)}, from POTA's and SOTA's public data services, one small request
    for each reference (only the reference is sent). A reference that cannot be found or reached is left out, and nothing here raises, so a contact is then placed by its
    state or country as before."""
    from concurrent.futures import ThreadPoolExecutor

    def ask(ref, kind):
        if ref in _REF_PLACES:
            return ref, _REF_PLACES[ref]
        url = f"{POTA_API}/park/{ref}" if kind == "POTA" else f"{SOTA_API}/summits/{ref}"
        point = None
        for attempt in (1, 2):
            try:
                resp = requests.get(url, headers=HEADERS, timeout=15)
                resp.raise_for_status()
                data = resp.json() if resp.content else None
                if isinstance(data, dict) and data.get("latitude") is not None and data.get("longitude") is not None:
                    point = (float(data["latitude"]), float(data["longitude"]), str(data.get("name") or data.get("summitName") or data.get("title") or ""))
                break
            except (requests.RequestException, ValueError, TypeError):
                if attempt == 2:
                    return ref, None                      # not remembered: it may work next time
        _REF_PLACES[ref] = point
        return ref, point

    jobs = [(r, "POTA") for r in dict.fromkeys(pota_refs)] + [(r, "SOTA") for r in dict.fromkeys(sota_refs)]
    if not jobs:
        return {}
    with ThreadPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        found = list(pool.map(lambda job: ask(*job), jobs))
    return {ref: point for ref, point in found if point}


_RECENT = {}                  # callsign -> (answer, when it was asked): misses and guesses are kept for an hour, so a band is never asked twice
RECENT_SECONDS = 3600
_ASKING, _ASKING_LOCK = {}, threading.Lock()     # callsign -> an Event set when the lookup that is under way for it has finished
ASK_WAIT_SECONDS = 30


def _found(call, skimmers):
    """One callsign's lookup (lat, lon, grid, source), from the disk cache when an exact answer was saved, else asked of the
    FCC and HamDB. Only exact answers are saved on disk: a guess at the country's centre should be asked again next time. Whatever was
    answered, a miss included, is remembered in memory for an hour, so the lookups started in the background are not repeated."""
    recent = _RECENT.get(call)                       # memory first: reading a small file from disk for each of several hundred stations took about a second a band
    if recent and time.time() - recent[1] < RECENT_SECONDS:
        return recent[0]
    hit = disk_cache.get_frame("callloc", call)
    if hit and len(hit[0]):
        row = hit[0].iloc[0]
        found = float(row["lat"]), float(row["lon"]), None if pd.isna(row["grid"]) else row["grid"], str(row["source"])
        _RECENT[call] = (found, time.time())
        return found
    with _ASKING_LOCK:                     # the map and the background lookups often want the same station at the same moment: it is asked once
        asking = _ASKING.get(call)
        mine = asking is None
        if mine:
            asking = _ASKING[call] = threading.Event()
    if not mine:
        asking.wait(timeout=ASK_WAIT_SECONDS)
        recent = _RECENT.get(call)
        if recent:
            return recent[0]                # otherwise (the other lookup failed or is still going) it is asked here as well
    try:
        found = lookup_callsign_location(call, skimmers)
        if found is not None and not str(found[3]).startswith("center of"):
            disk_cache.put_frame("callloc", call, pd.DataFrame([{"lat": found[0], "lon": found[1], "grid": found[2], "source": found[3]}]))
        _RECENT[call] = (found, time.time())
        return found
    finally:
        if mine:
            with _ASKING_LOCK:
                _ASKING.pop(call, None)
            asking.set()


def _place_without_lookup(call, state, country, dx_places=None):
    """A contact the FCC and HamDB cannot know about (the log says it is outside North America), or None. It is placed from `dx_places` ({call: {'lat', 'lon', 'source',
    'where'}} from callbook.load_places) when that has it: its HamQTH home as the centre of its 4 character grid square, or its call area; failing that at the centre of
    its country. Asking the FCC and HamDB about a European callsign only costs the time of two failed requests."""
    known = (dx_places or {}).get(call)
    if known and known["source"] == "home":
        return finish_place((known["lat"], known["lon"], None, "HamQTH callbook"), state, country)
    if known:
        return {"lat": known["lat"], "lon": known["lon"], "source": "HamQTH call area" + (f", {known['where']}" if known.get("where") else ""), "level": "area", "grid": ""}
    guess = country_location(call)
    return finish_place((guess[0], guess[1], None, f"center of {guess[2]}") if guess else None, state, country)


def _place_from_log_grid(call, state, country, grids):
    """A contact placed from the grid square the log itself gives, as the centre of that square (4, 6 or 8 characters, as given: a 6 character square is
    about 3 by 4 miles, an 8 character one about 1/4 by 1/2 mile), or None."""
    from rbn_data import maidenhead_to_latlon
    grid = str((grids or {}).get(call, "")).strip()
    if len(grid) < 4:
        return None
    for size in (8, 6, 4):
        if len(grid) >= size:
            try:
                lat, lon = maidenhead_to_latlon(grid[:size])
            except ValueError:
                continue
            return {"lat": lat, "lon": lon, "source": "grid square in the log", "level": "grid", "grid": grid[:4].upper() + grid[4:6].lower() + grid[6:size]}
    return None


def _place_from_reference(call, ref_grids):
    """A contact placed at the park or summit the log says it was made from, or None: `ref_grids` maps a call to (grid square, 'park' or 'summit'), and the place is the centre of
    that grid square (about 5 km), said to be a park or summit reference and not the station's own grid."""
    from rbn_data import maidenhead_to_latlon
    found = (ref_grids or {}).get(call)
    if not found:
        return None
    grid, kind = found
    try:
        lat, lon = maidenhead_to_latlon(str(grid)[:6])
    except ValueError:
        return None
    return {"lat": lat, "lon": lon, "source": f"{kind} reference", "level": kind, "grid": str(grid)[:6]}


def load_contact_places(rows, skimmers, progress=None, workers=6, grids=None, dx_places=None, ref_grids=None):
    """Where each station in a log was, as a table indexed by call (lat, lon, level, source, grid). `rows` is a list of
    (call, state, country). Exact answers are shown at the centre of the 4 character grid square (a logged 6 character grid is narrowed to its home's 8 character square when the home is inside it: see home_in_grid), a miss falls back to the centre of
    the state in the log, and a call that cannot be placed at all is left out. Stations the log puts outside North America are placed at
    the centre of their country without a lookup. `grids` maps a call to the grid square the log gives it: such a contact is placed from that, with no
    lookup at all. `dx_places` is callbook.load_places' answer for the stations outside North America (a station in it is placed from it even when the log gives no
    country, so the map puts it where the log's highlights do), and `ref_grids` maps a call to the (grid, 'park' or 'summit') of the park or summit the log says it was at, which places it there (not at its own grid). A few lookups run at once; `progress(done, total)` is called as they finish."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    done, out = 0, {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for call, state, country in rows:
            from_log = _place_from_log_grid(call, state, country, grids) or _place_from_reference(call, ref_grids)
            if from_log and len(from_log["grid"]) == 6 and "/" not in call:     # a 6 character grid (3 by 4 miles): its home, when inside it, narrows it to 1/4 mile
                known = (dx_places or {}).get(call)
                if known and known["source"] == "home":
                    out[call] = home_in_grid(known["lat"], known["lon"], from_log["grid"]) or from_log
                    done += 1
                    continue
                if country in _NORTH_AMERICA and call not in (dx_places or {}):
                    out[call] = from_log                                       # kept as it is when the lookup fails or the home is elsewhere
                    futures[pool.submit(_found, call, skimmers)] = (call, state, country, from_log["grid"])
                    continue
            if from_log:
                out[call] = from_log
                done += 1
            elif country in _NORTH_AMERICA and call not in (dx_places or {}):    # a log with no COUNTRY field: a station its callsign puts abroad is in `dx_places`,
                futures[pool.submit(_found, call, skimmers)] = (call, state, country)      # and is placed from that, as the highlights place it, not looked up again
            else:
                placed = _place_without_lookup(call, state, country, dx_places)
                if placed:
                    out[call] = placed
                done += 1
        if progress and done:
            progress(done, len(rows))
        for future in as_completed(futures):
            call, state, country, *logged = futures[future]
            if logged:
                try:
                    found = future.result()
                except Exception:
                    found = None
                if found is not None and str(found[3]).startswith(HOME_POINT_SOURCES):
                    out[call] = home_in_grid(found[0], found[1], logged[0]) or out[call]
                done += 1
                if progress:
                    progress(done, len(rows))
                continue
            try:
                placed = finish_place(future.result(), state, country)
            except Exception:
                placed = finish_place(None, state, country)
            if placed:
                out[call] = placed
            done += 1
            if progress:
                progress(done, len(rows))
    table = pd.DataFrame.from_dict(out, orient="index", columns=["lat", "lon", "source", "level", "grid"]) if out else pd.DataFrame(
        columns=["lat", "lon", "source", "level", "grid"])
    table.index.name = "call"
    return table
