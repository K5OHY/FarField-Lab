"""RBN clues for the DX regions of the Band conditions page: of the US stations near you calling CQ on a band in the last hour, how many were
spotted by skimmers in each DX region. No Streamlit here, so it can be checked on its own.

Why: WSPR is thin where few people run it (Japan, South America, the Caribbean), while CW skimmers there spot whoever calls CQ. Other
stations run every kind of power and antenna, so one big station heard in Japan says little; what counts is how many of the stations near
you were heard there. Checked against two stations' real QSOs and RBN spots (55 days, Nov 2026 audit): when 20% or more of the nearby stations
calling CQ on a band were spotted in a DX region, a path there was real about half the time (48%), against 32% for a WSPR green or amber box,
and these clues caught 67% of the real DX paths, against 55% for WSPR. Asking for a share, not just one station, was as good at leaving the
big stations out as weighing each station by how loud it is at home, and much simpler.

Where the stations are comes from us_call_places.npz (see build_call_places.py): US licences only, at their mailing ZIP code.
"""
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from conditions import DX_REGIONS, _km_between
from session_report import region_of

PLACES_FILE = Path(__file__).with_name("us_call_places.npz")
SHARE = 0.20          # the share of nearby CQ stations that must be spotted in a region for a clue
AREA_MILES = 600      # how far a station counts as near you
WINDOW_MINUTES = 60   # how far back the spots are looked at
COLUMNS = ["active", "heard", "share", "stations", "clue"]


@lru_cache(maxsize=1)
def _places():
    d = np.load(PLACES_FILE)
    return d["calls"], d["lat"].astype(float) / 100, d["lon"].astype(float) / 100


def places(calls):
    """(lat, lon) arrays for a list of US callsigns, NaN where the call is not in the licence list."""
    known, lat, lon = _places()
    width = known.dtype.itemsize                                   # US calls are at most 6 characters; anything longer is not one
    q = np.array([c.encode("ascii", "replace") if len(c) <= width else b"" for c in (str(c).upper() for c in calls)], dtype=known.dtype)
    i = np.minimum(np.searchsorted(known, q), len(known) - 1)
    hit = (known[i] == q) & (q != b"")
    return np.where(hit, lat[i], np.nan), np.where(hit, lon[i], np.nan)


def station(call):
    """A spotted callsign as the station itself: the longest part between slashes (W1AW/P -> W1AW, VE3/W1AW -> W1AW)."""
    return max(str(call).upper().split("/"), key=len)


@lru_cache(maxsize=20000)
def skimmer_region(spotter):
    """The region a skimmer is in, from its callsign (a DX region needs no position; -1, -2 receiver numbers are left off)."""
    return region_of(str(spotter).split("-")[0].upper())


def clues(spots, home, miles=AREA_MILES, exclude=()):
    """For each band and DX region, from CQ spots (columns spotter, band, dx; any number of rows per station): how many stations within
    `miles` of `home` were spotted calling CQ on the band ('active'), how many of them a skimmer in the region heard ('heard'), the share,
    up to six of their callsigns ('stations'), and whether that is a clue ('clue': the share is SHARE or more). `exclude`: callsigns to leave
    out, such as your own. An empty table when nothing nearby was spotted."""
    empty = pd.DataFrame(columns=COLUMNS, index=pd.MultiIndex.from_arrays([[], []], names=["band", "region"]))
    if spots is None or len(spots) == 0:
        return empty
    s = spots[["spotter", "band", "dx"]].copy()
    s["st"] = s["dx"].map(station)
    s = s[~s["st"].isin({station(c) for c in exclude})]
    names = s["st"].unique()
    lat, lon = places(names)
    ok = ~np.isnan(lat)
    km = np.full(len(names), np.inf)
    if ok.any():
        km[ok] = np.asarray(_km_between(float(home[0]), float(home[1]), lat[ok], lon[ok]), dtype=float)
    near = set(names[km <= miles * 1.609344])
    s = s[s["st"].isin(near)]
    if s.empty:
        return empty
    s["region"] = s["spotter"].map(skimmer_region)
    active = s.groupby("band")["st"].nunique()
    far = s[s["region"].isin(DX_REGIONS)]
    rows = []
    for (band, region), g in far.groupby(["band", "region"]):
        heard = sorted(g["st"].unique())
        share = len(heard) / active[band]
        rows.append({"band": band, "region": region, "active": int(active[band]), "heard": len(heard), "share": share,
                     "stations": heard[:6], "clue": share >= SHARE})
    if not rows:
        return empty
    return pd.DataFrame(rows).set_index(["band", "region"])[COLUMNS]


def backed(table):
    """The (band, region) pairs with a clue in a clues() table, or None when there is no table (the RBN data could not be had), so the
    page can tell 'no clue' from 'not known'."""
    if table is None:
        return None
    if len(table) == 0:
        return set()
    return {(b, r) for (b, r), clue in table["clue"].items() if bool(clue)}


def sentence(row, band, place, names=3):
    """A clue in words, such as "3 of the 9 stations near you calling CQ on 15m were spotted in Asia in the last hour (N5NU, W4SJP, K5XX)"."""
    calls = ", ".join(row["stations"][:names]) + (", ..." if row["heard"] > min(names, len(row["stations"])) else "")
    if row["active"] == 1:
        return f"The only station near you calling CQ on {band} in the last hour, {calls}, was spotted in {place}"
    who = f"All {row['active']}" if row["heard"] == row["active"] else f"{row['heard']} of the {row['active']}"
    return f"{who} stations near you calling CQ on {band} were spotted in {place} in the last hour ({calls})"


def highlight(table, where=str):
    """One highlight (headline, supporting sentence) for the clues in a clues() table, or None when there are none. `where` turns a region
    into words for the page."""
    if table is None or len(table) == 0:
        return None
    found = table[table["clue"].astype(bool)]
    if found.empty:
        return None
    found = found.sort_values(["heard", "share"], ascending=False)     # more stations heard is a firmer clue than a high share of very few
    (band, region), best = next(found.iterrows())
    return "RBN: " + ", ".join(f"{b} {where(r)}" for b, r in found.index[:3]), sentence(best, band, where(region)) + "."
