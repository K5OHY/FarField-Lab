"""Beyond the shared receivers: who heard only one antenna, how each antenna did with DX (receivers on other continents), and
the result split by where a directional antenna points (front, side and back for a beam; broadside and off the ends for a
wire dipole or doublet).

Plain pandas / numpy, no Streamlit. Every function takes the receiver tables `analyze()` returns: `ta` and `tb` (one row per
located receiver that heard each side, with `km` and `bearing`) and `shared` (the receivers compared, with `delta` = A minus B
in dB and `bearing_a`)."""
import math
import re

import numpy as np
import pandas as pd

from compare_stats import ALPHA, BIN_MIN_SHARED, KM_PER_MILE, MIN_DISCORDANT, SECTOR_NAMES, mcnemar_exact, strength_range

CONTINENTS = {"NA": "North America", "SA": "South America", "EU": "Europe", "AF": "Africa", "AS": "Asia", "OC": "Oceania",
              "AN": "Antarctica"}
BEAM, WIRE = "beam", "wire"
# (label, lowest, highest) in degrees away from where the antenna is best: for a beam 0 = straight ahead, 180 = straight behind;
# for a wire 0 = broadside, 90 = along the wire (off the ends)
AIM_GROUPS = {
    BEAM: [("Front", 0, 45), ("Sides", 45, 135), ("Back", 135, 180.01)],
    WIRE: [("Broadside", 0, 30), ("In between", 30, 60), ("Off the ends", 60, 90.01)],
}
AIM_NOTES = {
    BEAM: {"Front": "within 45° of where it points", "Sides": "45–135° off", "Back": "more than 135° off"},
    WIRE: {"Broadside": "within 30° of broadside", "In between": "30–60° off broadside", "Off the ends": "within 30° of the wire"},
}
_continent_seen = {}


def continent_of(call):
    """A callsign's continent code (NA, EU, …) from cty.dat, or '' when it can't be told. Remembered for the run."""
    if call not in _continent_seen:
        from rbn_data import country_continent, country_location  # cty.dat is read only when it is first needed
        try:
            place = country_location(str(call))
            _continent_seen[call] = (country_continent(place[2]) if place else "") or ""
        except Exception:
            _continent_seen[call] = ""
    return _continent_seen[call]


def compass(bearing):
    return SECTOR_NAMES[int(((float(bearing) + 22.5) % 360) // 45)]


def _range(deltas, pairs=None):
    """Average and 95 % range of these receivers' A-minus-B differences (nan when there are too few to say), by the same rule as
    the whole test: `pairs` is analyze()'s, so the fading that moves all of them together widens the range (None: no pairs)."""
    if not len(deltas):
        return math.nan, math.nan, math.nan
    if len(deltas) < BIN_MIN_SHARED:
        return float(deltas.mean()), math.nan, math.nan
    lo, hi = strength_range(deltas, pairs)
    return float(deltas.mean()), float(lo), float(hi)


# ------------------------------------------------------------------ heard only one antenna

def only_one(ta, tb, continent=continent_of):
    """The receivers that heard only A and only B, farthest first: (only_a, only_b), each with km, bearing, compass,
    continent and its SNR on the antenna it heard."""
    def side(mine, other):
        t = mine.loc[~mine.index.isin(other.index), ["km", "bearing", "snr", "spots"]].sort_values("km", ascending=False)
        return t.assign(compass=[compass(b) for b in t["bearing"]], continent=[continent(rx) for rx in t.index])
    return side(ta, tb), side(tb, ta)


# ------------------------------------------------------------------ DX: receivers on other continents

def _left_in(left, members=None, mask=None):
    """How many of the stations the Receiver by receiver setting left out (too few reports) are in a group, and their average."""
    if left is None or not len(left):
        return 0, math.nan
    picked = left[left.index.isin(members)] if members is not None else left[mask]
    return len(picked), (float(picked["delta"].mean()) if len(picked) else math.nan)


def dx_breakdown(ta, tb, shared, home_continent, continent=continent_of, left=None, pairs=None):
    """How each side did with DX, a receiver on a continent other than `home_continent`. Returns None when the home continent
    is not known, else {'rows': one row per DX continent (heard A, heard B, only A, only B, compared, A-minus-B average and
    95 % range), 'total': the same for all DX together, 'only_a' / 'only_b': the DX receivers that heard only that side}."""
    if not home_continent:
        return None
    cont = {rx: continent(rx) for rx in set(ta.index) | set(tb.index)}
    dx = {rx for rx, c in cont.items() if c and c != home_continent}

    def row(label, members):
        a, b = set(ta.index) & members, set(tb.index) & members
        compared = shared[shared.index.isin(members)]
        mean, lo, hi = _range(compared["delta"], pairs)
        n_left, left_delta = _left_in(left, members)
        return {"label": label, "a": len(a), "b": len(b), "only_a": len(a - b), "only_b": len(b - a), "both": len(a & b),
                "compared": len(compared), "delta": mean, "lo": lo, "hi": hi, "left": n_left, "left_delta": left_delta}

    rows = [row(CONTINENTS.get(c, c), {rx for rx in dx if cont[rx] == c}) for c in sorted({cont[rx] for rx in dx})]
    rows.sort(key=lambda r: -(r["a"] + r["b"]))
    a_only, b_only = only_one(ta[ta.index.isin(dx)], tb[tb.index.isin(dx)], continent)
    return {"rows": pd.DataFrame(rows, columns=["label", "a", "b", "only_a", "only_b", "both", "compared", "delta", "lo", "hi",
                                                "left", "left_delta"]),
            "total": row("All DX", dx), "only_a": a_only, "only_b": b_only, "home": home_continent}


def dx_point(dx, names, receiver_word="receiver", units="mi"):
    """One line for the summary: who was heard by more DX receivers, and who was louder at the DX receivers that heard both."""
    if dx is None:
        return None
    t = dx["total"]
    home = CONTINENTS.get(dx["home"], dx["home"])
    plural = lambda n: f"{n} DX {receiver_word}{'' if n == 1 else 's'}"  # noqa: E731
    if not t["a"] and not t["b"]:
        return f"**DX (outside {home}):** no {receiver_word} on another continent heard either side."
    text = (f"**DX (outside {home}):** {plural(t['a'])} heard {names['A']}, {t['b']} heard {names['B']}; "
            f"{t['only_a']} heard only {names['A']} and {t['only_b']} only {names['B']}.")
    n, d, lo, hi = t["compared"], t["delta"], t["lo"], t["hi"]
    if n and not math.isnan(d):
        if math.isnan(lo):
            text += f" At the {plural(n)} that heard both, too few to compare strength."
        elif lo > 0 or hi < 0:
            text += f" {names['A' if d > 0 else 'B']} was {abs(d):.1f} dB louder at the {plural(n)} that heard both."
        else:
            text += (f" At the {plural(n)} that heard both, no clear difference (anywhere from {_ahead(names, lo)} to "
                     f"{_ahead(names, hi)}).")
    k = KM_PER_MILE if units == "mi" else 1
    best = [f"{rx} ({dx[key].loc[rx, 'km'] / k:,.0f} {units}) only {names[side]}"
            for side, key in (("A", "only_a"), ("B", "only_b")) if len(dx[key]) for rx in dx[key].index[:1]]
    if best:
        text += " Best DX heard by one antenna only: " + "; ".join(best) + "."
    return text


def _ahead(names, v):
    return f"{names['A' if v > 0 else 'B']} ahead by {abs(v):.1f} dB"


# ------------------------------------------------------------------ a directional antenna

def off_aim(bearing, aim_deg, kind):
    """Degrees between each receiver and the antenna's best direction: a beam pointing `aim_deg` (0 ahead to 180 behind),
    or a wire running along `aim_deg`, either way (0 broadside to 90 along the wire)."""
    diff = np.abs((np.asarray(bearing, dtype=float) - float(aim_deg) + 180) % 360 - 180)  # 0 to 180
    if kind == BEAM:
        return diff
    along = np.minimum(diff, 180 - diff)  # 0 = along the wire, 90 = broadside
    return 90 - along


def _in(off, lo, hi):
    return (off >= lo) & (off < hi)


def aim_breakdown(ta, tb, shared, aim_deg, kind, left=None, pairs=None):
    """The comparison split by where a directional antenna is best. One row per group (front / sides / back, or broadside /
    in between / off the ends): how many receivers heard each side, only one side, were compared, and the A-minus-B average
    with its 95 % range."""
    off_a, off_b = off_aim(ta["bearing"], aim_deg, kind), off_aim(tb["bearing"], aim_deg, kind)
    off_s = off_aim(shared["bearing_a"], aim_deg, kind) if len(shared) else np.array([])
    rows = []
    for label, lo, hi in AIM_GROUPS[kind]:
        a, b = set(ta.index[_in(off_a, lo, hi)]), set(tb.index[_in(off_b, lo, hi)])
        compared = shared[_in(off_s, lo, hi)] if len(shared) else shared
        mean, rlo, rhi = _range(compared["delta"], pairs) if len(compared) else (math.nan, math.nan, math.nan)
        n_left, left_delta = (_left_in(left, mask=_in(off_aim(left["bearing_a"], aim_deg, kind), lo, hi))
                              if left is not None and len(left) else (0, math.nan))
        rows.append({"label": label, "note": AIM_NOTES[kind][label], "a": len(a), "b": len(b), "only_a": len(a - b),
                     "only_b": len(b - a), "compared": len(compared), "delta": mean, "lo": rlo, "hi": rhi,
                     "left": n_left, "left_delta": left_delta})
    return pd.DataFrame(rows)


def aim_point(table, names, side, kind, aim_deg, receiver_word="receiver"):
    """One line for the summary: the result in each group, e.g. 'Broadside: Doublet +3.3 dB (117) · …'."""
    what = (f"{names[side]} is a beam pointing {aim_deg:.0f}° ({compass(aim_deg)})" if kind == BEAM else
            f"{names[side]} is a wire running {aim_deg:.0f}°–{(aim_deg + 180) % 360:.0f}° "
            f"({compass(aim_deg)}–{compass(aim_deg + 180)})")
    bits = []
    for _, r in table.iterrows():
        if not r["compared"] or math.isnan(r["delta"]):
            bits.append(f"{r['label']}: none compared")
            continue
        lead = "no difference" if abs(r["delta"]) < 0.05 else f"{names['A' if r['delta'] > 0 else 'B']} +{abs(r['delta']):.1f} dB"
        sure = "" if not math.isnan(r["lo"]) and (r["lo"] > 0 or r["hi"] < 0) else ", not sure"
        bits.append(f"{r['label']}: {lead} ({r['compared']} {receiver_word}s{sure})")
    return f"**{what}.** " + " · ".join(bits) + "."


# ------------------------------------------------------------------ the quick look

def direction_rows(shared, labels, pairs=None):
    """For the compass directions in `labels` (N, NE, …): the A-minus-B average, its 95 % range and how many receivers, from
    the receivers compared in that 45° sector."""
    if not len(shared):
        return []
    sector = (((shared["bearing_a"] + 22.5) % 360) // 45).astype(int)
    rows = []
    for label in labels:
        d = shared.loc[sector == SECTOR_NAMES.index(label), "delta"]
        mean, lo, hi = _range(d, pairs)
        rows.append({"label": f"Toward {label}", "n": len(d), "delta": mean, "lo": lo, "hi": hi})
    return rows


def best_one_side_dx(dx, top=3):
    """The farthest DX receivers that heard only one side: [(side, receiver, km), …], farthest first."""
    if dx is None:
        return []
    found = [(side, rx, float(t.loc[rx, "km"])) for side, t in (("A", dx["only_a"]), ("B", dx["only_b"])) for rx in t.index]
    return sorted(found, key=lambda x: -x[2])[:top]


def dx_call(dx):
    """Which side was heard by more DX receivers, only when the one-sided ones split clearly enough not to be chance."""
    t = dx["total"]
    if t["only_a"] + t["only_b"] >= MIN_DISCORDANT and mcnemar_exact(t["only_a"], t["only_b"]) < ALPHA:
        return "A" if t["only_a"] > t["only_b"] else "B"
    return None


def sure_side(row):
    """'A' or 'B' when a quick-look row's 95 % range leaves out zero, else None."""
    d, lo, hi = row["delta"], row["lo"], row["hi"]
    if d is None or lo is None or hi is None or math.isnan(d) or math.isnan(lo) or math.isnan(hi) or not (lo > 0 or hi < 0):
        return None
    return "A" if d > 0 else "B"


def _group_row(g, **extra):
    """A quick-look row from a group (an aim group or all DX). When only stations the Receiver by receiver setting left out
    (too few reports) heard both there, their average is shown, marked `few`: there, but not sure and not part of the result."""
    if not int(g["compared"]) and g.get("left"):
        return {"label": g["label"], "n": int(g["left"]), "delta": g["left_delta"], "lo": math.nan, "hi": math.nan, "few": True,
                **extra}
    return {"label": g["label"], "n": int(g["compared"]), "delta": g["delta"], "lo": g["lo"], "hi": g["hi"], **extra}


def quick_look(an, verdict, dx, aim_table, km_per_unit):
    """Everything the quick look shows, as plain data for the page and the PDF:
    rows   who was louder where (Overall, then the aim groups or the compass directions that stood out, then DX)
    text   the verdict in a few words, winner 'A'/'B'/None, sub ('but it depends on direction' when the directions split)
    tiles  (label, A value, B value, winner) counts side by side
    best   the farthest DX heard by one antenna only, [(side, receiver, distance in the units)]"""
    s, r, far = an["strength"], an["reach"], an["dx"]
    rows = [{"label": "Overall", "n": s["n"], "delta": s["mean"], "lo": s["lo"], "hi": s["hi"], "first": True}]
    if aim_table is not None:
        rows += [_group_row(g, dir=True) for _, g in aim_table.iterrows()]
    else:
        called = [d["label"] for _, d in an["direction"].iterrows() if d["call"] and d["basis"] == "stronger"]
        rows += [dict(x, dir=True) for x in direction_rows(an["shared"], called, an.get("pairs"))]
    if dx and (dx["total"]["compared"] or dx["total"].get("left")):
        rows.append(_group_row(dict(dx["total"], label="DX")))
    sides = {sure_side(x) for x in rows if x.get("dir")} | {c for c in an["direction"]["call"] if c in ("A", "B")}
    winner = verdict.get("winner")
    found = re.search(r"\*\*(.+?)\*\*", verdict["headline"])
    text = found.group(1).strip().rstrip(".;:") if found else ""
    sub = ("but not in every direction" if winner else "but it depends on direction") if {"A", "B"} <= sides else ""
    tiles = [("Heard you", f"{r['a']:,}", f"{r['b']:,}", r["call"] if r["call"] in ("A", "B") else None),
             ("Heard only one", f"{r['only_a']:,}", f"{r['only_b']:,}", None)]
    if dx:
        tiles.append(("DX stations", f"{dx['total']['a']:,}", f"{dx['total']['b']:,}", dx_call(dx)))
    if far.get("a") and far.get("b"):
        tiles.append(("Farthest", f"{far['a']['km'] / km_per_unit:,.0f}", f"{far['b']['km'] / km_per_unit:,.0f}", far.get("call")))
    best = [(side, rx, km / km_per_unit) for side, rx, km in best_one_side_dx(dx)]
    return {"rows": rows, "text": text, "winner": winner, "sub": sub, "tiles": tiles, "best": best}
