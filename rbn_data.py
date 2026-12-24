"""Data helpers for FarField Lab.

- Skimmer (reverse beacon) locations are pulled live from reversebeacon.net and
  cached in spotter_coords.csv, refreshed automatically when the cache is stale.
- A callsign's own location is resolved from the skimmer list or a callsign lookup.

Run `python rbn_data.py` to force a skimmer refresh from the command line.
"""
import hashlib
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

NODES_URL = "https://www.reversebeacon.net/cont_includes/status.php?t=skt"
CACHE_FILE = Path(__file__).with_name("spotter_coords.csv")
REFRESH_MARKER = Path(__file__).with_name(".spotters_refreshed")
CACHE_MAX_AGE_HOURS = 24
HEADERS = {"User-Agent": "FarField-Lab (personal project)"}

BAND_RANGES_KHZ = [
    ("2200m", 135, 138), ("630m", 472, 479),  # WSPR only; the RBN does not carry these
    ("160m", 1800, 2000), ("80m", 3500, 4000), ("60m", 5300, 5500), ("40m", 7000, 7300),
    ("30m", 10100, 10150), ("20m", 14000, 14350), ("17m", 18068, 18168), ("15m", 21000, 21450),
    ("12m", 24890, 24990), ("10m", 28000, 29700), ("6m", 50000, 54000),
    ("4m", 69900, 70500), ("2m", 144000, 148000), ("70cm", 420000, 450000), ("23cm", 1240000, 1300000),  # WSPR only
]


def get_band(freq):
    """Amateur band name for a frequency in kHz ('unknown' if it isn't in a supported band)."""
    try:
        freq = float(freq)
    except (TypeError, ValueError):
        return "unknown"
    for name, lo, hi in BAND_RANGES_KHZ:
        if lo <= freq <= hi:
            return name
    return "unknown"

GRID_RE = re.compile(r"^[A-R]{2}\d{2}([A-X]{2}(\d{2})?)?$", re.IGNORECASE)
ROW_RE = re.compile(
    r"<tr class=\"([^\"]*)\">\s*<td><a[^>]*>\s*(\S+)\s*</a>.*?<td>([^<]*)</td>",
    re.DOTALL,
)


def no_position(lat, lon):
    """True for 0 N, 0 E: what a callbook or service sends when it has no position. A real station is never there (it is open sea, off Africa)."""
    return abs(lat) < 0.05 and abs(lon) < 0.05


def _grid4(lat, lon):
    """The 4 character grid square a position is in, like 'FN24'."""
    lon, lat = min(max(lon + 180, 0), 359.999), min(max(lat + 90, 0), 179.999)
    return f"{chr(65 + int(lon // 20))}{chr(65 + int(lat // 10))}{int(lon % 20 // 2)}{int(lat % 10)}"


def maidenhead_to_latlon(locator):
    """Centre of a 4, 6 or 8 character Maidenhead locator as (lat, lon)."""
    loc = locator.strip().upper()
    if not GRID_RE.match(loc):
        raise ValueError(f"Invalid grid square: {locator!r}")

    lon = (ord(loc[0]) - 65) * 20 - 180 + int(loc[2]) * 2
    lat = (ord(loc[1]) - 65) * 10 - 90 + int(loc[3])
    lon_size, lat_size = 2.0, 1.0

    if len(loc) >= 6:
        lon_size, lat_size = 2 / 24, 1 / 24
        lon += (ord(loc[4]) - 65) * lon_size
        lat += (ord(loc[5]) - 65) * lat_size
    if len(loc) == 8:
        lon_size, lat_size = lon_size / 10, lat_size / 10
        lon += int(loc[6]) * lon_size
        lat += int(loc[7]) * lat_size

    return round(lat + lat_size / 2, 5), round(lon + lon_size / 2, 5)


def fetch_skimmers():
    """Scrape the current node list from RBN. Returns a DataFrame(callsign, latitude, longitude)."""
    resp = requests.get(NODES_URL, headers=HEADERS, timeout=30)
    resp.raise_for_status()

    rows = {}
    for _, callsign, grid in ROW_RE.findall(resp.text):
        grid = grid.strip()
        if not GRID_RE.match(grid):
            continue
        rows[callsign.strip().upper()] = maidenhead_to_latlon(grid)

    if len(rows) < 50:  # page layout probably changed; don't clobber a good cache
        raise RuntimeError(f"Only parsed {len(rows)} skimmers from RBN; page format may have changed")

    return pd.DataFrame(
        [(cs, lat, lon) for cs, (lat, lon) in sorted(rows.items())],
        columns=["callsign", "latitude", "longitude"],
    )


HAMQTH_SKIMMERS_URL = "https://www.hamqth.com/api/v2/rbn/skimmers"


def fetch_hamqth_skimmers():
    """HamQTH.com's copy of the RBN skimmer list (no account needed), as a DataFrame(callsign, latitude, longitude). It is built from the same RBN node list, refreshed daily, and kept
    for 90 days after a skimmer last shows in it, so it fills in the skimmers added since the saved list was made. It is asked for at most once a day (with the refresh below) and
    only the list is requested. Data provided by HamQTH.com."""
    resp = requests.get(HAMQTH_SKIMMERS_URL, headers=dict(HEADERS, Accept="application/json"), timeout=30)
    resp.raise_for_status()
    rows = {}
    for item in (resp.json() or {}).get("skimmers", []):
        node, grid = str(item.get("node") or "").strip().upper(), str(item.get("grid") or "").strip()
        if node and GRID_RE.match(grid):
            rows[node] = maidenhead_to_latlon(grid)
    if len(rows) < 50:                                   # not the list we expect: do not trust it
        raise RuntimeError(f"Only {len(rows)} skimmers in HamQTH's list")
    return pd.DataFrame([(cs, lat, lon) for cs, (lat, lon) in sorted(rows.items())], columns=["callsign", "latitude", "longitude"])


def _list_signature():
    """A short fingerprint of the saved skimmer list's content ('' when there is no list). The stamp that says when the list was refreshed carries it, so a list that has changed under
    the stamp (a server that puts the saved copy back when the app is redeployed, while the stamp, which git ignores, stays) is not taken for a fresh one."""
    try:
        return hashlib.sha1(CACHE_FILE.read_bytes()).hexdigest()
    except OSError:
        return ""


def refresh_skimmer_cache(force=False):
    """Refresh spotter_coords.csv if missing or older than CACHE_MAX_AGE_HOURS.

    Returns (updated: bool, message: str). Never raises: on failure the existing
    cache stays in place so the app keeps working offline.
    """
    # Track freshness with a marker file that git ignores. The CSV's own modified time can't be trusted:
    # a fresh checkout on a server stamps it "now", which would hide that the committed copy is stale.
    if not force and CACHE_FILE.exists() and REFRESH_MARKER.exists():
        age_h = (time.time() - REFRESH_MARKER.stat().st_mtime) / 3600
        try:
            stamped = REFRESH_MARKER.read_text(encoding="utf-8").strip()
        except OSError:
            stamped = ""
        if age_h < CACHE_MAX_AGE_HOURS and stamped == _list_signature():      # a stamp from before the list was last changed, or with no fingerprint, does not count
            return False, f"Skimmer list is {age_h:.0f}h old (up to date)."

    frames, problems = [], []
    for name, fetch in (("RBN", fetch_skimmers), ("HamQTH", fetch_hamqth_skimmers)):      # RBN's own list wins; HamQTH's fills in what RBN's could not be read for
        try:
            frames.append(fetch())
        except Exception as exc:
            problems.append(f"{name}: {exc}")
    if not frames:
        return False, f"Could not refresh skimmer list ({'; '.join(problems)}); using cached copy."
    df = frames[0]
    for extra in frames[1:]:
        df = pd.concat([df, extra[~extra["callsign"].isin(df["callsign"])]], ignore_index=True)

    # Keep skimmers that have since dropped off the lists; old history files still reference them.
    if CACHE_FILE.exists():
        old = pd.read_csv(CACHE_FILE)
        df = pd.concat([old[~old["callsign"].isin(df["callsign"])], df], ignore_index=True)
        df = df.sort_values("callsign")

    df.to_csv(CACHE_FILE, index=False)
    REFRESH_MARKER.write_text(_list_signature(), encoding="utf-8")
    return True, f"Skimmer list refreshed: {len(df)} skimmers." + (f" ({'; '.join(problems)}.)" if problems else "")


def load_skimmers():
    """Return {callsign: (lat, lon)} from the cache."""
    df = pd.read_csv(CACHE_FILE)
    return {r.callsign: (r.latitude, r.longitude) for r in df.itertuples()}


CTY_URL = "https://www.country-files.com/cty/cty.dat"
CTY_FILE = Path(__file__).with_name("cty.dat")
CTY_MAX_AGE_DAYS = 30
_cty_cache = {}


def _load_cty():
    """Parse cty.dat into ({prefix: (lat, lon, country)}, {exact_call: (lat, lon, country)}).

    Refreshes the file monthly; falls back to whatever copy is on disk.
    """
    if _cty_cache:
        return _cty_cache["prefixes"], _cty_cache["exact"]
    continents = {}

    stale = not CTY_FILE.exists() or (time.time() - CTY_FILE.stat().st_mtime) > CTY_MAX_AGE_DAYS * 86400
    if stale:
        try:
            resp = requests.get(CTY_URL, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            CTY_FILE.write_bytes(resp.content)
        except Exception:
            pass  # keep the old copy if there is one
    if not CTY_FILE.exists():
        return {}, {}

    prefixes, exact = {}, {}
    entity = None
    for line in CTY_FILE.read_text(errors="ignore").splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():  # entity header: name: cq: itu: cont: lat: lon(west+): tz: prefix:
            f = [x.strip() for x in line.split(":")]
            entity = (float(f[4]), -float(f[5]), f[0])
            continents[f[0]] = f[3]
            continue
        for item in line.strip().rstrip(";").split(","):
            item = re.sub(r"[\(\[<\{~].*", "", item.strip())  # drop zone/lat-lon overrides
            if not item or entity is None:
                continue
            if item.startswith("="):
                exact[item[1:]] = entity
            else:
                prefixes[item] = entity

    _cty_cache.update(prefixes=prefixes, exact=exact, continents=continents)
    return prefixes, exact


def country_continent(country):
    """Two-letter continent code (NA, SA, EU, AF, AS, OC, AN) of a country name from cty.dat, or None."""
    _load_cty()
    return _cty_cache.get("continents", {}).get(country)


# What a receiver adds to its callsign to say what it is, not where: /SDR, /SDR1, /SWL, /KIWI, /LOOP, /RX1, /729. No country's prefix is three
# letters or more without a digit among them, or only digits.
_STATION_TAG = re.compile(r"^([A-Z]{3,}\d*|RX\d*|\d+)$")


def country_location(callsign):
    """Approximate (lat, lon, country) of the DXCC entity for a callsign, or None."""
    prefixes, exact = _load_cty()
    call = callsign.strip().upper()

    if "/" in call:  # portable: KH6/K5OHY -> use the prefix part; K5OHY/P -> the base call
        a, b = call.split("/")[:2]
        if re.match(r"^(SDR|SWL)\d*$", a):                # SDR/HB9ABC; SDR/JN69BA has only a grid square and SWL/HU1UB a made-up call, so no country
            call = "" if a.startswith("SWL") or re.match(r"^[A-R]{2}\d\d[A-X]{2}$", b) else b
        elif b.startswith("SWL") and not re.search(r"\d", a):    # PLANB/SWL: a listener's own name, not a call
            call = ""
        else:
            call = a if (len(b) <= 2 or _STATION_TAG.match(b) or len(a) <= len(b)) else b

    if call in exact:
        return exact[call]
    for n in range(len(call), 0, -1):  # longest matching prefix wins
        if call[:n] in prefixes:
            return prefixes[call[:n]]
    return None


_US_CALL = re.compile(r"^(A[A-L]|[KNW][A-Z]?)\d[A-Z]{1,3}$")      # a callsign the FCC licenses (the states and the territories: KH6, KL7, KP4 ...)


def _fcc_location(base):
    """(lat, lon, grid, source) from the FCC through callook.info, or None."""
    try:
        data = requests.get(f"https://callook.info/{base}/json", headers=HEADERS, timeout=10).json()
        if data.get("status") == "VALID":
            loc = data["location"]
            return float(loc["latitude"]), float(loc["longitude"]), loc.get("gridsquare"), "FCC (callook.info)"
    except Exception:
        pass
    return None


HAMDB_TIMEOUT = 5     # HamDB is only asked when the FCC does not know a call, and it can take more than 10 seconds to answer; a log's map waits on it


def _hamdb_location(base):
    """(lat, lon, grid, source) from hamdb.org, or None."""
    try:
        data = requests.get(f"https://api.hamdb.org/{base}/json/farfield-lab", headers=HEADERS, timeout=HAMDB_TIMEOUT).json()
        info = data["hamdb"]["callsign"]
        if info.get("call") != "NOT_FOUND" and info.get("grid"):
            lat, lon = maidenhead_to_latlon(info["grid"])
            return lat, lon, info["grid"], "HamDB"
    except Exception:
        pass
    return None


def _hamqth_location(base):
    """(lat, lon, grid, source) from HamQTH.com's callbook, or None. Its home position (with the key set on the app) is used as the centre of its 4 character grid
    square, so a street is never drawn; without a key, or without a callbook entry, its call-area place is used and called approximate."""
    try:
        import callbook
        found = callbook.locate(base)
    except Exception:
        return None
    if not found:
        return None
    where = str(found.get("where") or "")
    if found.get("source") == "home":
        grid = where[:4].upper() if len(where) >= 4 and GRID_RE.match(where[:4]) else _grid4(found["lat"], found["lon"])
        lat, lon = maidenhead_to_latlon(grid)
        return lat, lon, grid, "HamQTH callbook"
    return found["lat"], found["lon"], None, f"HamQTH call area{', ' + where if where else ''} (approximate - enter a grid for accuracy)"


def lookup_callsign_location(callsign, skimmers=None):
    """Best-effort (lat, lon, grid, source) for a callsign, or None. The first of these that knows the callsign wins:

    1. the RBN skimmer list (instant, no request);
    2. for a US callsign, the FCC through callook.info, then hamdb.org (both are US databases, so any other callsign skips them: asking would only cost the time of
       two failed requests);
    3. HamQTH.com's callbook (its home grid with the key set, else its call area, which is called approximate);
    4. the centre of the callsign's DXCC country, which is approximate.

    An answer of 0 N, 0 E (a service with no position) is skipped and the next one is asked.
    """
    call = callsign.strip().upper()
    base = call.split("/")[0] if "/" in call else call
    if len(base) <= 3 and "/" in call:  # 'W1/K5OHY': the first part is just a prefix
        base = call.split("/")[1]

    if skimmers:
        for key in skimmers:
            if key in (call, base) or key.startswith(base + "-"):
                lat, lon = skimmers[key]
                return lat, lon, None, "RBN skimmer list"

    steps = [_fcc_location, _hamdb_location, _hamqth_location] if _US_CALL.match(base) else [_hamqth_location]
    for step in steps:
        found = step(base)
        if found and not no_position(found[0], found[1]):       # 0 N, 0 E is a service with no position, not a place: try the next one
            return found

    approx = country_location(call)
    if approx:
        lat, lon, country = approx
        return lat, lon, None, f"center of {country} (approximate - enter a grid for accuracy)"

    return None


# ------------------------------------------------------------------ skimmers no list has: their callbook home

CALLBOOK_SKIMMERS_FILE = Path(__file__).with_name("skimmer_callbook.csv")
CALLBOOK_FOUND_DAYS = 180     # a skimmer placed from a callbook is asked about again after this long (an operator can move)
CALLBOOK_MISSING_DAYS = 7     # one no callbook placed is asked about again after this long (a service may only have been down)
CALLBOOK_WORKERS = 8
_callbook_lock = threading.Lock()
_callbook_memory = {}         # {callsign: (place or None, when asked)}, read from the file once
_callbook_read = []


def _skimmer_base(spotter):
    """The callsign to look a skimmer up by: 'DK1MAX' for 'DK1MAX-2', 'KW7MM' for 'KW7MM/7'; None for a prefix form such as 'F/W6ELA', a station abroad."""
    name = str(spotter).strip().upper().split("-")[0]
    head, slash, tail = name.partition("/")
    if not slash:
        return name or None
    if tail and len(head) > len(tail) and any(c.isdigit() for c in head) and any(c.isalpha() for c in head):
        return head
    return None


def _callbook_home(base):
    """(lat, lon, grid, source) for a callsign's home grid square in a callbook, or None. Only a grid square counts: a call area or a country's centre would put a
    skimmer where it is not. The place is the centre of the grid square (6 characters at most), never a street."""
    steps = (_fcc_location, _hamdb_location, _hamqth_location) if _US_CALL.match(base) else (_hamqth_location, _hamdb_location)
    for step in steps:
        try:
            found = step(base)
            grid = str((found and found[2]) or "").strip()[:6]
            if GRID_RE.match(grid):
                lat, lon = maidenhead_to_latlon(grid)
                return lat, lon, grid, found[3]
        except Exception:
            continue
    return None


def _callbook_saved():
    """The remembered answers, read from skimmer_callbook.csv the first time."""
    if not _callbook_read:
        _callbook_read.append(True)
        try:
            for r in pd.read_csv(CALLBOOK_SKIMMERS_FILE, dtype={"callsign": str, "grid": str, "source": str}).itertuples():
                place = (float(r.latitude), float(r.longitude), r.grid, r.source) if pd.notna(r.latitude) else None
                _callbook_memory[r.callsign] = (place, float(r.checked))
        except Exception:
            pass
    return _callbook_memory


def _callbook_save():
    rows = [(call, *(place or (None, None, None, None)), when) for call, (place, when) in sorted(_callbook_memory.items())]
    try:
        temp = CALLBOOK_SKIMMERS_FILE.with_suffix(".tmp")
        pd.DataFrame(rows, columns=["callsign", "latitude", "longitude", "grid", "source", "checked"]).to_csv(temp, index=False)
        temp.replace(CALLBOOK_SKIMMERS_FILE)
    except OSError:
        pass                  # the answers are still remembered while the app runs


def add_callbook_places(skimmers, spotters):
    """Places the skimmers in `spotters` that the skimmer lists in `skimmers` have no place for at the home grid square their callsign has in a callbook (the FCC,
    HamDB or HamQTH). A skimmer that has left RBN drops off the lists, so an older day's spots have some. `skimmers` is changed in place, and the skimmers placed
    this way are returned as {spotter: (grid, source)}. Each callsign is asked about once and the answer kept in skimmer_callbook.csv, so a page drawn again does
    not wait for it. A skimmer no callbook places stays without a place."""
    from compare_stats import locate
    todo = {}
    for spotter in dict.fromkeys(str(s) for s in spotters):
        base = _skimmer_base(spotter)
        if base and locate(spotter, skimmers) is None:
            todo.setdefault(base, []).append(spotter)
    if not todo:
        return {}
    now = time.time()
    with _callbook_lock:
        saved = _callbook_saved()
        ask = [b for b in todo if b not in saved or now - saved[b][1] > (CALLBOOK_FOUND_DAYS if saved[b][0] else CALLBOOK_MISSING_DAYS) * 86400]
    if ask:
        with ThreadPoolExecutor(max_workers=min(CALLBOOK_WORKERS, len(ask))) as pool:
            answers = dict(zip(ask, pool.map(_callbook_home, ask)))
        with _callbook_lock:
            saved.update((b, (place, now)) for b, place in answers.items())
            _callbook_save()
    placed = {}
    for base, names in todo.items():
        place = saved[base][0]
        if place:
            for spotter in names:
                skimmers[spotter] = (place[0], place[1])
                placed[spotter] = (place[2], place[3])
    return placed


if __name__ == "__main__":
    print(refresh_skimmer_cache(force=True)[1])
