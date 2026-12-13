"""Two logs of the same contest side by side: this year against another year (or against another station's log). Everything comes from the two logs
and the RBN spots of each: no model, no estimate. Nothing here draws a page or asks the network: the functions take tables and return tables or
dicts, so they can be tested with made-up data.

The days are matched by weekday (Saturday against Saturday), because a contest weekend falls on other dates each year; only the weekdays both logs
have are compared, so a log exported on Saturday evening is set beside the other year's Saturday, not its whole weekend. Times are drawn as UTC hours
from the first compared day's 00Z, so 15Z on Saturday sits over 15Z on Saturday.

"Mults" are counted only from the marks a contest logger writes (N1MM's APP_N1MM_MULT1-3 on the contact that was a new multiplier); a log without
them shows no mult line. What was worked (states, provinces, countries) comes from the log itself, as on the Worked lists.

The signal line compares each skimmer that heard you in both logs: its best report (dB) in one against its best in the other. Conditions, antenna,
power and the hours you were on all go into that number; the Openings card says what the band did.
"""
import pandas as pd

import log_check as lc
import log_contest as kc

GAP_MIN = 30             # a stretch this long or longer with no contact is a break
BEST_MIN = (10, 30, 60)  # the busiest stretches given
SAME_DB = 1              # a skimmer within this many dB either way heard you "about the same"
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _times(log):
    t = pd.to_datetime(log["time"])
    return t.dt.tz_convert("UTC").dt.tz_localize(None) if getattr(t.dt, "tz", None) is not None else t


def weekdays(log):
    """The log's UTC days as their weekdays, in order: ['Sat', 'Sun']."""
    days = sorted(set(_times(log).dt.normalize()))
    return [WEEKDAYS[d.weekday()] for d in days]


def shared_days(log_a, log_b):
    """The weekdays both logs have, in the order of `log_a` ([] when none)."""
    b = set(weekdays(log_b))
    return [d for d in weekdays(log_a) if d in b]


def on_days(log, days):
    """The contacts of `log` on those weekdays."""
    t = _times(log)
    return log[t.dt.weekday.map(lambda i: WEEKDAYS[i]).isin(days)]


def base(log):
    """00Z of the log's first day: the hours of the charts count from it."""
    return _times(log).min().normalize()


def label(log, other):
    """What a log is called beside the other: its date ('13 Dec 2025'); the callsign too when the two logs are from different stations, and the
    callsign alone when they are on the same date."""
    call = station(log)
    date = f"{_times(log).min():%d %b %Y}".lstrip("0")
    same_station = call == station(other)
    same_date = date == f"{_times(other).min():%d %b %Y}".lstrip("0")
    if same_station or not call:
        return date
    return call if same_date else f"{call} · {date}"


def station(log):
    """The log's own callsign (its most common STATION_CALLSIGN), '' when it does not say."""
    s = log["station"].replace("", pd.NA).dropna() if "station" in log else pd.Series(dtype=str)
    return str(s.mode().iloc[0]) if len(s) else ""


def has_mult_marks(log):
    """True when the logger marked the new multipliers (N1MM's APP_N1MM_MULT1-3)."""
    return "mult" in log and log["mult"].notna().any()


def gaps(log, gap_min=GAP_MIN):
    """The breaks: [(from, to, minutes)] for every stretch of `gap_min` minutes or more between two contacts."""
    t = sorted(_times(log))
    return [(a, b, int((b - a).total_seconds() // 60)) for a, b in zip(t, t[1:]) if b - a >= pd.Timedelta(minutes=gap_min)]


def best_stretch(log, minutes):
    """The most contacts in any `minutes` minutes: (count, its first contact's time); (0, None) for an empty log."""
    t = sorted(_times(log))
    best, at, j = 0, None, 0
    for i in range(len(t)):
        while t[i] - t[j] >= pd.Timedelta(minutes=minutes):
            j += 1
        if i - j + 1 > best:
            best, at = i - j + 1, t[j]
    return best, at


def skimmer_conts(heard):
    """How many skimmers heard you from each continent: {'EU': 4, 'NA': 47}, each receiver counted (W1AW-1 and W1AW-2 are two)."""
    if heard is None or not len(heard):
        return {}
    rx = heard["spotter"].map(lc._rx).drop_duplicates()
    conts = rx.map(lambda c: kc.receiver_continent(c.split("-")[0]) or "?")
    return {k: int(v) for k, v in conts.value_counts().items()}


def summary(log, heard=None):
    """One log's numbers for the side-by-side table: qsos, first, last, on_air (minutes from the first contact to the last, less the breaks), per_hour
    (contacts an hour on the air), run (share made calling CQ, None without run marks), best ({minutes: (count, from)}), gaps, mults (None without mult
    marks), skimmers (how many heard you, None without spots), by_cont (skimmers per continent) and worked (contacts per continent)."""
    t = _times(log)
    breaks = gaps(log)
    on_air = int((t.max() - t.min()).total_seconds() // 60) - sum(m for _, _, m in breaks) if len(log) else 0
    run = None
    if kc.has_run_marks(log):
        run = float((log["run"] == True).mean())      # noqa: E712  (a QRZ copy's blank is S&P)
    worked = lc.worked_entities(log)["ent_cont"].replace("", "?").value_counts()
    return {"qsos": len(log), "first": t.min(), "last": t.max(), "on_air": on_air, "per_hour": len(log) / on_air * 60 if on_air > 0 else None,
            "run": run, "best": {m: best_stretch(log, m) for m in BEST_MIN}, "gaps": breaks,
            "mults": int((log["mult"] == True).sum()) if has_mult_marks(log) else None,        # noqa: E712
            "skimmers": None if heard is None else (int(heard["spotter"].map(lc._rx).nunique()) if len(heard) else 0),
            "by_cont": skimmer_conts(heard), "worked": {k: int(v) for k, v in worked.items()}}


def running(log):
    """The running totals for the chart: one row per contact with hours (from the log's first day 00Z), qsos and mults (None without mult marks)."""
    t = _times(log).sort_values()
    out = pd.DataFrame({"hours": (t - base(log)).dt.total_seconds().values / 3600, "qsos": range(1, len(t) + 1)})
    if has_mult_marks(log):
        out["mults"] = (log.loc[t.index, "mult"] == True).cumsum().values      # noqa: E712
    return out


def hourly(log, heard=None):
    """Each clock hour: hour (0 = the first day's 00Z), qsos, and skimmers (how many heard you that hour; 0 without spots). Only the hours with a contact or a spot."""
    b = base(log)
    q = ((_times(log) - b).dt.total_seconds() // 3600).astype(int).value_counts()
    out = pd.DataFrame({"hour": q.index, "qsos": q.values})
    if heard is not None and len(heard):
        h = heard.assign(hour=((pd.to_datetime(heard["time"]) - b).dt.total_seconds() // 3600).astype(int), rx=heard["spotter"].map(lc._rx))
        sk = h.groupby("hour")["rx"].nunique()
        out = out.merge(pd.DataFrame({"hour": sk.index, "skimmers": sk.values}), on="hour", how="outer")
    else:
        out["skimmers"] = 0
    return out.fillna(0).astype(int).sort_values("hour").reset_index(drop=True)


def same_skimmers(heard_a, heard_b, same_db=SAME_DB):
    """The skimmers that heard you in both logs, each one's best report in `heard_a` against its best in `heard_b`: {'n', 'louder', 'same', 'weaker'
    (in a against b), 'middle' (the middle difference, dB; None when n is 0), 'rows' [(skimmer, best a, best b)] by the difference}."""
    if heard_a is None or heard_b is None or not len(heard_a) or not len(heard_b):
        return {"n": 0, "louder": 0, "same": 0, "weaker": 0, "middle": None, "rows": []}
    a = heard_a.assign(rx=heard_a["spotter"].map(lc._rx)).groupby("rx")["snr"].max()
    b = heard_b.assign(rx=heard_b["spotter"].map(lc._rx)).groupby("rx")["snr"].max()
    both = sorted(set(a.index) & set(b.index))
    diff = pd.Series({s: float(a[s] - b[s]) for s in both}, dtype=float)
    rows = sorted(((s, float(a[s]), float(b[s])) for s in both), key=lambda r: r[1] - r[2])
    return {"n": len(both), "louder": int((diff > same_db).sum()), "same": int((diff.abs() <= same_db).sum()), "weaker": int((diff < -same_db).sum()),
            "middle": float(diff.median()) if len(diff) else None, "rows": rows}


def worked_sets(log):
    """What a log worked, as sets: states, provinces and countries (DXCC entities by name; the United States and Canada left out, their states and
    provinces are counted; Alaska and Hawaii stay, they are entities of their own)."""
    w = lc.worked_summary(log)
    ents = w["ents"]
    countries = {n for k, n in zip(ents.index, ents["name"]) if n not in ("United States", "Canada") and k not in ("291", "1")}
    return {"states": set(w["states"]), "provinces": set(w["provinces"]), "countries": countries}


def worked_diff(log_a, log_b):
    """What each log worked that the other did not: {'states' | 'provinces' | 'countries': (only in a, only in b, in both)}, each sorted."""
    a, b = worked_sets(log_a), worked_sets(log_b)
    return {k: (sorted(a[k] - b[k]), sorted(b[k] - a[k]), sorted(a[k] & b[k])) for k in a}


def continents(log):
    """Contacts per continent from the log: {'NA': 301, 'EU': 23}."""
    return summary(log)["worked"]


def area_peaks(areas, names, this_label, other_label):
    """From the Openings card (log_contest.openings areas, whose series follow `names`, newest first): each area's best step in this edition and in the
    other one, [(cont, name, peak this, peak other, word)]. [] when the other edition is not on the card (it is not an earlier edition of this contest)."""
    if not areas or this_label not in names or other_label not in names:
        return []
    i, j = names.index(this_label), names.index(other_label)
    return [(a["cont"], a["name"], max(a["series"][i]), max(a["series"][j]), a["word"]) for a in areas]
