"""Contest logs: what a contest log adds to the Log page. Calling CQ (run) against hunting (search and pounce, S&P) as the log marks it, the
skimmers that heard you while you called, and, from the claimed scores posted on 3830scores.com, your place in your class and the top 5 of each
power class with what RBN heard from them in the same hours. Nothing here draws a page or asks the network: the functions take tables (and the
3830 page as text) and return tables, so they can be tested with made-up data.

Run or S&P comes from the logging program: N1MM writes APP_N1MM_ISRUNQSO on every contact. A log without it has no run/S&P split, and says so; a QRZ copy keeps only the 1s, so a blank there is S&P.
RBN only hears you while you call CQ, so the skimmer line drops when you hunt; that is the point of drawing it beside the bars.

"Louder than you" compares two stations at the same skimmer, on the same band, in the same 5 minutes (each one's strongest report there), and
takes the middle of those differences. It needs MIN_SHARED skimmers in common; fewer and it is not given. The gap mixes the station and where it
is: most skimmers are in the eastern US and Europe, so a station nearer them reads louder with the same signal.
"""
import html as _html
import re

import numpy as np
import pandas as pd

import log_check as lc

BIN_MIN = 5              # the run chart's bars
SKIMMER_HALF_MIN = 5     # the skimmer line counts the skimmers within this many minutes either side of a bar's start: a skimmer
                         # reports a station about every 10 minutes, so a count per 5-minute bar alone zig-zags
MIN_SHARED = 5           # skimmers two stations must have in common before a dB difference is given
TOP_N = 5
GAP_MIN = 5            # skimmers: a continent where the top of your class had at least this many more than you (and twice as many) is named
POWERS = ("HP", "LP", "QRP")
CONTINENTS = {"EU": "Europe", "NA": "North America", "AS": "Asia", "SA": "South America", "AF": "Africa", "OC": "Oceania"}


# ---------------------------------------------------------------- the log

NAMES = {"CW-OPS": "CWT", "CWOPS-CWT": "CWT", "CW-OPEN": "CW Open", "ICWC-MST": "MST", "K1USNSST": "SST", "CQ-WW-CW": "CQ WW CW", "CQ-WPX-CW": "CQ WPX CW",
         "ARRL-DX-CW": "ARRL DX CW", "ARRL-10": "ARRL 10", "ARRL-SS-CW": "Sweepstakes CW", "NAQP-CW": "NAQP CW", "ARRL-FD": "Field Day", "IARU-HF": "IARU HF"}


def contest_name(log):
    """The contest the log says it is from (its most common CONTEST_ID, by its usual name: CW-OPS → CWT), or "" for a log that does not say."""
    if "contest_id" not in log or not len(log):
        return ""
    ids = log["contest_id"].fillna("").astype(str).str.strip().str.upper()
    ids = ids[ids != ""]
    return NAMES.get(ids.mode().iloc[0], ids.mode().iloc[0]) if len(ids) else ""


def has_run_marks(log):
    """True when the log marks each contact as run or S&P (N1MM does), or marks the run contacts and leaves the rest blank: a QRZ copy of an
    N1MM log keeps APP_N1MM_ISRUNQSO only where it is 1, so there a blank is S&P (no contact says S&P, at least one says run)."""
    if "run" not in log or not len(log):
        return False
    run = log["run"]
    return bool(run.notna().mean() >= 0.9 or ((run == True).any() and not (run == False).any()))      # noqa: E712


def run_table(log, spots=None, bin_min=BIN_MIN, half_min=SKIMMER_HALF_MIN):
    """One row per `bin_min` minutes from the first contact to the last: slot, run (contacts made calling CQ), sp (made hunting), and
    skimmers (how many skimmers heard you within `half_min` minutes either side of the slot's start, each receiver counted: W1AW-1 and W1AW-2 are two).
    `spots` should be this log's spots (log_reach.session_spots); with none the skimmers column is 0."""
    if not len(log):
        return pd.DataFrame(columns=["slot", "run", "sp", "skimmers"])
    t = log["time"]
    slots = pd.date_range(t.min().floor(f"{bin_min}min"), t.max().floor(f"{bin_min}min"), freq=f"{bin_min}min")
    slot = t.dt.floor(f"{bin_min}min")
    run = log["run"] if "run" in log else pd.Series(pd.NA, index=log.index)
    out = pd.DataFrame({"slot": slots})
    out["run"] = [int(((slot == s) & (run == True)).sum()) for s in slots]           # noqa: E712 (a column of True, False and missing)
    out["sp"] = [int(((slot == s) & (run != True)).sum()) for s in slots]            # noqa: E712 (unmarked counts as S&P: it was not a run contact)
    if spots is None or not len(spots):
        out["skimmers"] = 0
    else:
        when, who = spots["time"], spots["spotter"].map(lc._rx)
        half = pd.Timedelta(minutes=half_min)
        out["skimmers"] = [int(who[(when >= s - half) & (when < s + half)].nunique()) for s in slots]
    return out


def best_slot(log, bin_min=10):
    """The most contacts in any `bin_min` minutes (clock-aligned, as the run summary counts them). It needs no run marks."""
    return int(log["time"].dt.floor(f"{bin_min}min").value_counts().max()) if len(log) else 0


def run_summary(log, bin_min=10):
    """{"run": contacts made calling CQ, "share": their share of the log, "calling": typical contacts per 10 minutes in the 10 minutes you were
    mostly calling, "hunting": the same when mostly hunting, "best": the most contacts in any 10 minutes}. The typical rate is the middle of the
    10-minute counts; a 10-minute bin counts as calling when most of its contacts were run contacts. None when the log has no run marks."""
    if not has_run_marks(log):
        return None
    slot = log["time"].dt.floor(f"{bin_min}min")
    g = log.assign(slot=slot).groupby("slot").agg(n=("call", "size"), run=("run", lambda r: int((r == True).sum())))   # noqa: E712
    calling, hunting = g[g["run"] * 2 > g["n"]], g[g["run"] * 2 <= g["n"]]
    n_run = int((log["run"] == True).sum())                                                                            # noqa: E712
    return {"run": n_run, "share": n_run / len(log), "best": best_slot(log, bin_min),
            "calling": float(calling["n"].median()) if len(calling) else None, "hunting": float(hunting["n"].median()) if len(hunting) else None}


def run_frequencies(log, tol_khz=1.0):
    """Where you called CQ: [(first, last, kHz), ...], a new stretch whenever the run frequency moves more than `tol_khz`. Needs the run marks
    and the frequency (FREQ); [] without them."""
    if not has_run_marks(log) or "freq" not in log:
        return []
    r = log[(log["run"] == True) & log["freq"].notna()]                               # noqa: E712
    out = []
    for t, f in zip(r["time"], r["freq"] * 1000):
        if out and abs(out[-1][2] - f) <= tol_khz:
            out[-1][1] = t
        else:
            out.append([t, t, round(float(f), 1)])
    return [tuple(x) for x in out]


# ---------------------------------------------------------------- 3830scores.com

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_CLASS = re.compile(r'<a name="([^"]+)">', re.I)


def _text(cell):
    return _html.unescape(re.sub(r"<[^>]+>", "", cell)).replace("\xa0", " ").strip()


def _number(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


# Each contest's list of sessions on 3830scores.com (listeditions.php?arg=…), by the name contest_name gives it.
LISTS_3830 = {"CWT": "Rvne7izVYU", "MST": "RvJeeizVYU", "SST": "RvJ0xizVYU", "CW Open": "RvnDDizVYU", "CQ WW CW": "Rv7nLizVYU",
              "CQ WPX CW": "Rv0eizVYU", "ARRL DX CW": "Rv7eDizVYU", "ARRL 10": "Rv7JnizV7770YU", "Sweepstakes CW": "Rv77xizVYU", "NAQP CW": "Rv7JLizVYU",
              "Field Day": "Rv7xYizVYU", "IARU HF": "RveJizVYU"}
_EDITION = re.compile(r'<tr><td>([^<]*)</td><td>([^<]*)</td><td><a href="editionscores\.php\?(?:c=1&(?:amp;)?)?arg=([A-Za-z0-9]+)"', re.I)
_MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
EARLY_MIN = 10           # a session of one hour (CWT, MST, SST) holds the contacts from this many minutes before its start to an hour and as much after


def _edition_window(year, label):
    """When a session on a 3830 list was, from its year and its label: '1900Z Sep 23' (one hour), 'Nov 28' (a weekend: two days from 0000Z),
    'January' (NAQP: the whole month, until settle_edition finds its weekend) or '2000Z-2359Z' (CW Open: those hours of that year, any day). Returns (start, end) or ('hours', year, from, to), or None for a label it cannot read."""
    m = re.fullmatch(r"(\d{2})(\d{2})Z (\w{3}) (\d{1,2})", label)
    if m and m.group(3) in _MONTHS:
        start = pd.Timestamp(year, _MONTHS[m.group(3)], int(m.group(4)), int(m.group(1)), int(m.group(2)))
        return start - pd.Timedelta(minutes=EARLY_MIN), start + pd.Timedelta(minutes=60 + EARLY_MIN)
    m = re.fullmatch(r"(\w{3}) (\d{1,2})", label)
    if m and m.group(1) in _MONTHS:
        start = pd.Timestamp(year, _MONTHS[m.group(1)], int(m.group(2)))
        return start, start + pd.Timedelta(days=2)
    m = re.fullmatch(r"(\d{2})(\d{2})Z-(\d{2})(\d{2})Z", label)
    if m:
        return ("hours", year, int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4)) + 1)
    if label[:3] in _MONTHS and label.isalpha() and len(label) > 3:      # 'January' (NAQP): somewhere in that month; settle_edition finds the day
        start = pd.Timestamp(year, _MONTHS[label[:3]], 1)
        return start, start + pd.offsets.MonthBegin(1) + pd.Timedelta(days=2)
    return None


# Weekend contests of one evening: their hours from Saturday 0000Z, so the card shows the session whole rather than as two UTC days
EVENING = {"North American QSO Party": (18, 30)}      # NAQP: Saturday 1800Z to Sunday 0600Z

# Weekly contests whose 3830 list gives each session as a date only: the hour of each weekday's session (UTC), from the contest's own schedule
DATED_WEEKLY = {"K1USN Slow Speed Test": {4: "2000Z", 0: "0000Z"}}     # SST: Friday 2000Z and Monday 0000Z


def parse_3830_list(page):
    """A 3830scores.com contest's list of sessions (listeditions.php), newest first: [{'arg', 'label' ('1900Z Sep 23 2026'), 'window'}], the
    window as _edition_window gives it. The year is written only on each year's first row, so it is carried down. A weekly contest listed by date
    only (DATED_WEEKLY) gets each session's hour, so it is set beside the weeks before it like CWT and MST, not beside other years."""
    hours = next((h for name, h in DATED_WEEKLY.items() if name in (page or "")), None)
    evening = next((h for name, h in EVENING.items() if name in (page or "")), None)
    out, year = [], None
    for y, label, arg in _EDITION.findall(page or ""):
        y, label = _text(y), _text(label)
        if y.isdigit():
            year = int(y)
        m = re.fullmatch(r"(\w{3}) (\d{1,2})", label)
        if hours and year and m and m.group(1) in _MONTHS:
            hour = hours.get(pd.Timestamp(year, _MONTHS[m.group(1)], int(m.group(2))).weekday())
            label = f"{hour} {label}" if hour else label
        window = _edition_window(year, label) if year else None
        if window:
            out.append(dict({"arg": arg, "label": f"{label} {year}", "window": window}, **({"undated": True} if label.isalpha() else {}),
                            **({"evening": evening} if evening and not isinstance(window[0], str) else {})))
    return out


def find_edition(editions, log):
    """The session of a 3830 list this log is from: the one that holds the most of its contacts (a log of two sessions gets the busier one), with
    'n', how many. None when no session holds any."""
    t = pd.to_datetime(log["time"])
    if getattr(t.dt, "tz", None) is not None:
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    best = None
    for e in editions:
        w = e["window"]
        if w[0] == "hours":
            minutes = t.dt.hour * 60 + t.dt.minute
            n = int(((t.dt.year == w[1]) & (minutes >= w[2]) & (minutes < w[3])).sum())
        else:
            n = int(((t >= w[0]) & (t < w[1])).sum())
        if n and (best is None or n > best["n"]):
            best = dict(e, n=n)
    return best


# The contest names on 3830's search by call ("CWopsT 1900Z Sep 23"), by the name contest_name gives them; others keep 3830's own name.
HISTORY_NAMES = {"CWopsT": "CWT", "ICWC MST": "MST", "KRC SST": "SST", "CWOpen": "CW Open", "CQWW CW": "CQ WW CW", "CQWPX CW": "CQ WPX CW",
                 "ARRLDX CW": "ARRL DX CW", "ARRL FD": "Field Day", "ARRLSS CW": "Sweepstakes CW", "ARRL SS CW": "Sweepstakes CW", "NAQP CW": "NAQP CW",
                 "IARU HF": "IARU HF"}
HISTORY_COLUMNS = ["contest", "session", "label", "date", "year", "call_used", "cls", "power", "score", "window", "arg"]
_SCORES_ARG = re.compile(r'editionscores\.php\?(?:c=1&(?:amp;)?)?arg=([A-Za-z0-9]+)', re.I)
PLACE_FINAL_DAYS = 14    # a session's claimed scores are taken as settled this long after it: its place is then read once


CURRENT = "Current"      # 3830's heading over a call's newest scores, above the years: no year is written for them


def _latest_year(label, now):
    """The year of a session under 3830's Current heading: the latest one that has already started (Dec 23 read in January was last year's)."""
    window = _edition_window(now.year, label)
    if window and window[0] != "hours" and window[0] > now + pd.Timedelta(days=1):      # a day to spare: now is this computer's time, 3830's is UTC
        return now.year - 1
    return now.year


def parse_3830_call(page, now=None):
    """3830scores.com's search by call (findcall.php): every score the call posted, as a table of contest (its usual name: CWT, MST, SST…),
    session (as 3830 writes it, "CWopsT 1900Z Sep 23"), label ("1900Z Sep 23"), date (the session's start, UTC; none for CW Open, whose list
    gives only its hours), year, call_used ("KD5C(K5OHY)" when operating another station), cls, power, score and window (as _edition_window
    gives it, to match a log) and arg (its score page on 3830). Oldest first. The year is written on a header row above each year's scores;
    the newest scores come first, under Current instead of a year (_latest_year)."""
    now = pd.Timestamp.now() if now is None else now
    rows, heading = [], None
    for r in _ROW.findall(page or ""):
        cells = [_text(c) for c in _CELL.findall(r)]
        if len(cells) >= 2 and cells[1] == "Contest" and (cells[0] == CURRENT or re.fullmatch(r"\d{4}", cells[0])):
            heading = cells[0]
            continue
        if len(cells) != 6 or not cells[1] or _number(cells[5]) is None or heading is None:
            continue
        words = cells[1].split()
        for k in range(1, len(words)):
            label = " ".join(words[k:])
            year = _latest_year(label, now) if heading == CURRENT else int(heading)
            window = _edition_window(year, label)
            if window:
                prefix = " ".join(words[:k])
                break
        else:
            continue
        date = pd.NaT if window[0] == "hours" else window[0] + (pd.Timedelta(minutes=EARLY_MIN) if "Z " in label else pd.Timedelta(0))
        link = _SCORES_ARG.search(r)
        rows.append({"contest": HISTORY_NAMES.get(prefix, prefix), "session": cells[1], "label": label, "date": date, "year": year,
                     "call_used": cells[2], "cls": cells[3], "power": cells[4], "score": _number(cells[5]), "window": window,
                     "arg": link.group(1) if link else ""})
    out = pd.DataFrame(rows, columns=HISTORY_COLUMNS)
    return out.sort_values(["year", "date"], na_position="first", kind="stable").reset_index(drop=True)


def place_in(page, station):
    """Where `station` placed in one 3830 score list: {'rank', 'entries' (in its class), 'class'}, or None when it is not on it."""
    classes = parse_3830(page)["classes"]
    mine, me = find_entry(classes, station)
    return None if me is None else {"rank": int(me["rank"]), "entries": int(len(classes[mine])), "class": mine}


def history_station(call_used):
    """The call on the air in a history row: 'KD5C(K5OHY)' (K5OHY operating KD5C) → 'KD5C'."""
    return str(call_used).split("(")[0].strip().upper()


def settled(row, now=None):
    """True when a history row's session is old enough that its claimed scores, and so its place, will not change (PLACE_FINAL_DAYS)."""
    now = pd.Timestamp.now() if now is None else now
    if pd.notna(row["date"]):
        return now - row["date"] > pd.Timedelta(days=PLACE_FINAL_DAYS)
    return int(row["year"]) < now.year


def place_summary(places):
    """The places of one contest's sessions (a table with rank, entries, class and date, as the page reads them): the best (by share of the
    class beaten), and the median 'top %' of the last 12 months. None when no place is known."""
    d = places.dropna(subset=["rank"])
    if d.empty:
        return None
    d = d.assign(top=d["rank"] / d["entries"] * 100)
    best = d.loc[d["top"].idxmin()]
    recent = d[d["date"] > pd.Timestamp.now() - pd.Timedelta(days=365)]
    return {"best": {"rank": int(best["rank"]), "entries": int(best["entries"]), "class": best["class"], "label": f"{best['label']} {best['year']}"},
            "top_median": float(recent["top"].median()) if len(recent) else None, "known": len(d)}


def history_summary(hist, contest, log=None, now=None):
    """One contest in a call's 3830 history: how many sessions and since when, the best (score and session), the median of the last 12 months and
    of the 12 before, and, with `log`, the session the log is from ('this': its score and its place among your own scores, 1 = your best).
    None when the call posted nothing for that contest."""
    d = hist[hist["contest"] == contest]
    if d.empty:
        return None
    now = pd.Timestamp.now() if now is None else now
    year_ago, two_ago = now - pd.Timedelta(days=365), now - pd.Timedelta(days=730)
    last, before = d[d["date"] > year_ago], d[(d["date"] <= year_ago) & (d["date"] > two_ago)]
    best = d.loc[d["score"].idxmax()]
    out = {"contest": contest, "sessions": len(d), "since": int(d["year"].min()), "first": d["date"].min(), "best": int(best["score"]),
           "best_session": best["label"] + f" {best['year']}", "median": int(last["score"].median()) if len(last) else None, "n_last": len(last),
           "median_before": int(before["score"].median()) if len(before) else None, "this": None}
    if log is not None:
        hit = find_edition([{"arg": i, "window": w} for i, w in d["window"].items()], log)
        if hit:
            score = int(d.loc[hit["arg"], "score"])
            out["this"] = {"index": hit["arg"], "score": score, "place": int((d["score"] > score).sum()) + 1}
    return out


def parse_3830(page):
    """A 3830scores.com claimed-score list (editionscores.php) as {"title": "CWops Test (CWT) 2026 1900Z Sep 23", "classes": {class: table}},
    each table in the page's order with rank, call (as posted, "K3WW(@N2SR)"), station (the call on the air, "K3WW"), qsos, mults, score,
    club, op_mode (SO2R, 2BSIQ) and remote. The columns are read from each class's header row, so a contest with other columns still reads;
    a column the page does not have is left empty."""
    m = re.search(r'id="rightcol"><p><strong>(.*?)</strong>', page, re.S | re.I)
    title = re.sub(r"\s+", " ", _text(m.group(1))).replace(" Claimed Scores", "").strip() if m else ""
    classes, current, header = {}, None, None
    for row in _ROW.findall(page):
        name = _CLASS.search(row)
        if name and "<td colspan" in row.lower():
            current, header = _html.unescape(name.group(1)), None
            classes[current] = []
            continue
        cells = [_text(c) for c in _CELL.findall(row)]
        if current is None or not cells or not any(cells):
            continue
        if "blightgray" in row and cells[0] == "Call":
            header = [c.lower() for c in cells]
            continue
        if header is None or len(cells) < len(header) or "showrumor" not in row:
            continue
        f = dict(zip(header, cells))
        posted = f.get("call", "")
        classes[current].append({"call": posted, "station": posted.split("(")[0].strip().upper(), "qsos": _number(f.get("qsos")),
                                 "mults": _number(f.get("mults")), "score": _number(f.get("score")), "club": f.get("club", ""),
                                 "op_mode": f.get("opmode", ""), "remote": f.get("remote", "") == "x"})
    out = {}
    for name, rows in classes.items():
        if rows:
            t = pd.DataFrame(rows).sort_values("score", ascending=False, kind="stable").reset_index(drop=True)
            t.insert(0, "rank", range(1, len(t) + 1))
            out[name] = t
    return {"title": title, "classes": out}


def find_entry(classes, call):
    """(class, row) of `call` in the parsed classes (the call on the air, so K5OHY finds K5OHY(@K5XX) too), or (None, None)."""
    call = call.strip().upper()
    for name, t in classes.items():
        hit = t[t["station"] == call]
        if len(hit):
            return name, hit.iloc[0]
    return None, None


def power_of(name):
    """HP, LP or QRP from a class name ("Single Op LP" → "LP"), or None."""
    words = name.upper().replace("-", " ").split()
    return next((p for p in POWERS if p in words), None)


def sibling_classes(classes, mine):
    """The classes to compare: your class and the same class at the other powers ("Single Op LP" → Single Op HP, Single Op LP, Single Op QRP),
    in power order, those the page has. Without a class of yours (not on the page), the classes holding HP, LP or QRP that are not Academy, and failing
    that, all of them."""
    if mine and power_of(mine):
        p = power_of(mine)
        names = [re.sub(rf"\b{p}\b", q, mine) for q in POWERS]
        return [n for n in names if n in classes]
    plain = [n for n in classes if power_of(n) and "ACADEMY" not in n.upper()]
    return sorted(plain, key=lambda n: POWERS.index(power_of(n))) if plain else list(classes)


# ---------------------------------------------------------------- RBN: you against the top 5

def _slots(spots):
    s = spots.dropna(subset=["snr"])
    return s.assign(k=s["spotter"].map(lc._rx), slot=s["time"].dt.floor(f"{BIN_MIN}min")).groupby(["band", "k", "slot"])["snr"].max()


def station_stats(spots, mine):
    """What RBN heard from one station in the contest's hours: skimmers (each receiver counted), by continent of the skimmer, its CW speed, and how
    much louder it was than you (`mine`: your spots) at the same skimmer, band and 5 minutes. `spots` has spotter, band, snr, time, speed and
    de_cont (the skimmer's continent; RBN's "NA" read by pandas as missing is North America)."""
    if spots is None or not len(spots):
        return {"skimmers": 0, "by_cont": {}, "wpm": None, "shared": 0, "louder": None}
    cont = spots["de_cont"].fillna("NA") if "de_cont" in spots else pd.Series("", index=spots.index)
    k = spots["spotter"].map(lc._rx)
    by_cont = k.groupby(cont).nunique().to_dict()
    wpm = float(spots["speed"].median()) if "speed" in spots and spots["speed"].notna().any() else None
    shared, louder = 0, None
    if mine is not None and len(mine):
        pair = _slots(spots).rename("them").to_frame().join(_slots(mine).rename("me"), how="inner")
        shared = int(pair.reset_index()["k"].nunique()) if len(pair) else 0
        if shared >= MIN_SHARED:
            louder = float((pair["them"] - pair["me"]).median())
    return {"skimmers": int(k.nunique()), "by_cont": {c: int(n) for c, n in by_cont.items()}, "wpm": wpm, "shared": shared, "louder": louder}


def class_table(scores, field_spots, mine, me=None, n=TOP_N):
    """The top `n` of one class beside what RBN heard from each, and your row last when you are in this class and not in its top `n`.
    `scores`: one class from parse_3830. `field_spots`: the RBN spots of those stations in the contest's hours (a dx column with their calls).
    `mine`: your spots. `me`: your row from find_entry, when it is this class."""
    rows = scores.head(n).to_dict("records")
    if me is not None and int(me["rank"]) > n:
        rows.append(dict(me))
    out = []
    for r in rows:
        theirs = field_spots[field_spots["dx"] == r["station"]] if field_spots is not None and len(field_spots) else None
        you = me is not None and r["station"] == me["station"]
        s = station_stats(mine if you else theirs, None if you else mine)
        out.append(dict(r, you=you, **s))
    return out


def class_signal(scores, field_spots, mine, me=None):
    """Your signal against everyone in one class whom RBN heard calling CQ: for each station with MIN_SHARED skimmers in common with you, how much
    louder it was than you (same skimmer, band and 5 minutes, the middle of the differences). Returns {"compared", "louder" (stations louder than
    you), "weaker", "even" (within 1 dB), "middle" (the middle station's dB), "on_rbn" (stations of the class RBN heard at all), "entries"} or None
    without your spots. The class's other stations only: you are not compared with yourself."""
    if mine is None or not len(mine) or field_spots is None:
        return None
    stations = [s for s in scores["station"] if me is None or s != me["station"]]
    on = field_spots[field_spots["dx"].isin(stations)] if len(field_spots) else field_spots
    mine_slots = _slots(mine).rename("me")
    diffs = []
    for station, theirs in on.groupby("dx"):
        pair = _slots(theirs).rename("them").to_frame().join(mine_slots, how="inner")
        if len(pair) and pair.reset_index()["k"].nunique() >= MIN_SHARED:
            diffs.append(float((pair["them"] - pair["me"]).median()))
    d = pd.Series(diffs, dtype=float)
    return {"compared": len(d), "louder": int((d >= 1).sum()), "weaker": int((d <= -1).sum()), "even": int((d.abs() < 1).sum()),
            "middle": float(d.median()) if len(d) else None, "on_rbn": int(on["dx"].nunique()) if len(on) else 0, "entries": len(stations)}


def biggest_gap(rows):
    """The continent where the top of your class was heard by the most more skimmers than you, as (continent code, you, their middle), or
    None when you are not in the rows or nothing stands out (the middle of the others is less than double yours, or fewer than GAP_MIN more)."""
    me = next((r for r in rows if r["you"]), None)
    others = [r for r in rows if not r["you"] and r["skimmers"]]
    if me is None or not others:
        return None
    best = None
    for c in CONTINENTS:
        mid = float(pd.Series([r["by_cont"].get(c, 0) for r in others]).median())
        yours = me["by_cont"].get(c, 0)
        if mid - yours >= GAP_MIN and mid >= 2 * max(yours, 1) and (best is None or mid - yours > best[2] - best[1]):
            best = (c, yours, mid)
    return best


# ---------------------------------------------------------------- the band and the field in other years

YEARS_BACK = 5           # a weekend contest is set beside this many earlier years; a weekly one (CWT) beside this many earlier sessions at the same hour
MIN_TX = 3               # an edition with fewer WSPR transmitters near you on the band than this is left out: too few to count
SESSION_BIN_MIN = 15     # a one-hour session's band is counted in 15-minute steps; a weekend day's in hours
DOWN, UP = 0.75, 1.33    # receivers this share of the last edition or less = down, this or more = up
BAND_MIN_QSOS, BAND_MIN_SHARE = 5, 0.05     # a band of the log with fewer contacts than both of these is not offered in the band choice


def _year(edition):
    return int(edition["label"].split()[-1])


def _hourly(edition):
    return bool(re.match(r"\d{4}Z [A-Z]", edition["label"]))


def comparable_editions(editions, this, n=YEARS_BACK):
    """`this` 3830 session and the earlier ones like it, newest first: for a weekend contest one session in each earlier year (its weekend that year),
    for a one-hour session (CWT, MST, SST) the earlier sessions at the same hour. At most n + 1 in all. Empty for a contest whose sessions 3830 gives
    only as hours of a year (CW Open), as they cannot be placed on a day."""
    if not this or this["window"][0] == "hours":
        return []
    start = this["window"][0]
    earlier = [e for e in editions if e["window"][0] != "hours" and e["window"][0] < start]
    out = [this]
    if _hourly(this):
        hour = this["label"][:5]
        out += [e for e in earlier if e["label"].startswith(hour)][:n]
    else:                                       # one per earlier year: the one nearest this one's day of the year (NAQP: January beside Januarys)
        near = lambda e: abs(pd.Timestamp(e["window"][0]).dayofyear - pd.Timestamp(start).dayofyear)
        by_year = {}
        for e in earlier:
            if not _hourly(e) and _year(e) != _year(this) and (_year(e) not in by_year or near(e) < near(by_year[_year(e)])):
                by_year[_year(e)] = e
        out += [by_year[y] for y in sorted(by_year, reverse=True)][:n]
    return out


def settle_edition(edition, log=None, saturday_of=None):
    """A session 3830 lists by month only (NAQP: 'undated') placed on its weekend: from this log's first contact in it, else from
    `saturday_of(arg)` (its Saturday, from 3830's comments on it). The window becomes that Saturday 0000Z and two days. None when it cannot be
    placed; any other session comes back as it is."""
    if not edition or not edition.get("undated"):
        return edition
    sat = None
    if log is not None and len(log):
        t = pd.to_datetime(log["time"])
        t = t[(t >= edition["window"][0]) & (t < edition["window"][1])]
        if len(t):
            first = t.min().normalize()
            sat = first - pd.Timedelta(days=(first.weekday() - 5) % 7)
    if sat is None and saturday_of is not None:
        try:
            sat = saturday_of(edition["arg"])
        except Exception:
            sat = None
    if sat is None:
        return None
    sat = pd.Timestamp(sat).normalize()
    return {k: v for k, v in edition.items() if k != "undated"} | {"window": (sat, sat + pd.Timedelta(days=2))}


def saturday_from_comments(page):
    """The Saturday of a weekend contest from its 3830 comments page: most posts carry the date they were posted, and most are posted the day the
    contest ends or the day after; the Saturday on or before the commonest date. None when the page has no dates."""
    dates = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", page or "")
    if not dates:
        return None
    day = pd.Timestamp(max(set(dates), key=dates.count))
    return day - pd.Timedelta(days=(day.weekday() - 5) % 7)


def edition_base(edition):
    """Where an edition's clock starts: a weekend's first day at 0000Z, a one-hour session's start."""
    start = edition["window"][0]
    return start + pd.Timedelta(minutes=EARLY_MIN) if _hourly(edition) else start.normalize()


def log_days(log):
    """The UTC days of a log with at least BAND_MIN_QSOS contacts, in order (the days a weekend's card can show)."""
    counts = pd.to_datetime(log["time"]).dt.normalize().value_counts()
    return sorted(d for d, n in counts.items() if n >= BAND_MIN_QSOS) or [counts.idxmax()]


def band_span(log, this, day=None):
    """The stretch of a contest to set beside the same stretch of other years, as (from, to) after edition_base, and the minutes in a step. A one-hour
    session: an hour before its start to an hour after its end, in 15 minutes. A weekend: `day` of the log (by default the day with the most
    contacts), from the hour before its first contact to two hours after its last."""
    if _hourly(this):
        return pd.Timedelta(hours=-1), pd.Timedelta(hours=2), SESSION_BIN_MIN
    t = pd.to_datetime(log["time"])
    day = pd.Timestamp(day).normalize() if day is not None else t.dt.normalize().value_counts().idxmax()
    on = t[t.dt.normalize() == day]
    first = max(day, on.min().floor("h") - pd.Timedelta(hours=1))
    last = min(day + pd.Timedelta(days=1), on.max().floor("h") + pd.Timedelta(hours=2))
    base = edition_base(this)
    return first - base, last - base, 60


def on_air(log, this, gap_min=30):
    """The log's stretches on the air within band_span's day, as (from, to) after edition_base: a pause of gap_min or more (ARRL's off time) ends one."""
    t = pd.to_datetime(log["time"]).sort_values()
    base = edition_base(this)
    out, start, prev = [], None, None
    for x in t:
        if start is None:
            start = prev = x
        elif x - prev >= pd.Timedelta(minutes=gap_min):
            out.append((start - base, prev - base))
            start = x
        prev = x
    if start is not None:
        out.append((start - base, prev - base))
    return out


def band_count(spots, band, start, end, step_min, cont_of):
    """The WSPR receivers that heard the transmitters near you on `band` between two times: how many transmitters, the receivers on each continent
    over the stretch ({continent: n}), and in each step of step_min minutes ([{continent: n}], one per step). `cont_of` gives a receiver's continent
    from its callsign ('' when it cannot be told: counted in no continent)."""
    n = max(1, int((end - start) / pd.Timedelta(minutes=step_min)))
    d = spots[(spots["band"] == band) & (spots["time"] >= start) & (spots["time"] < end)] if len(spots) else spots
    steps = [{} for _ in range(n)]
    if d is None or not len(d):
        return {"tx": 0, "total": {}, "steps": steps}
    d = d.assign(cont=d["rx"].map(cont_of), step=((d["time"] - start) // pd.Timedelta(minutes=step_min)).astype(int).clip(0, n - 1))
    d = d[d["cont"] != ""]
    for (i, c), g in d.groupby(["step", "cont"]):
        steps[i][c] = int(g["rx"].nunique())
    return {"tx": int(spots.loc[(spots["band"] == band) & (spots["time"] >= start) & (spots["time"] < end), "tx"].nunique()),
            "total": {c: int(g["rx"].nunique()) for c, g in d.groupby("cont")}, "steps": steps}


def band_years(counts, home):
    """The editions' band counts made ready to show: [{label, year, tx, home, dx: {continent: n}, steps, left_out}], newest first, and the DX continent
    to show (the one other than `home` with the most receivers over the editions kept). An edition with fewer than MIN_TX transmitters is left out
    (left_out=True, kept so the page can say so)."""
    rows = []
    for c in counts:
        total = c["count"]["total"]
        rows.append({"label": c["label"], "year": c["year"], "tx": c["count"]["tx"], "home": total.get(home, 0),
                     "dx": {k: v for k, v in total.items() if k != home}, "steps": c["count"]["steps"], "left_out": c["count"]["tx"] < MIN_TX})
    kept = [r for r in rows if not r["left_out"]]
    sums = {}
    for r in kept:
        for k, v in r["dx"].items():
            sums[k] = sums.get(k, 0) + v
    dx = max(sums, key=sums.get) if sums else None
    return rows, dx


def band_verdict(rows, dx):
    """This edition's band against the last one kept: {'word': 'down' / 'up' / 'about the same', 'home': (now, then), 'dx': (now, then) or None,
    'lowest' / 'highest': True when this edition has the fewest / most home receivers of all kept, 'n': editions kept}. None when this edition or no
    earlier one is kept."""
    kept = [r for r in rows if not r["left_out"]]
    if len(kept) < 2 or kept[0] is not rows[0]:
        return None
    now, then = kept[0], kept[1]
    ratio = now["home"] / then["home"] if then["home"] else None
    word = "about the same" if ratio is None else "down" if ratio <= DOWN else "up" if ratio >= UP else "about the same"
    homes = [r["home"] for r in kept]
    return {"word": word, "home": (now["home"], then["home"]), "then": then["label"], "dx_cont": dx,
            "dx": (now["dx"].get(dx, 0), then["dx"].get(dx, 0)) if dx else None, "lowest": now["home"] == min(homes) and len(kept) > 2,
            "highest": now["home"] == max(homes) and len(kept) > 2, "n": len(kept)}


def field_class(classes, mine=None, history_cls=None, power=None):
    """The class to follow over the years: yours on this list, else the one you posted last time in this contest, else the single-op class at your
    power (LP for 6–150 W) with the most entries, else the class with the most entries. None when the list has no classes."""
    for name in (mine, history_cls):
        if name and name in classes:
            return name
    want = None if power is None else "QRP" if power <= 5 else "LP" if power <= 150 else "HP"
    single = [n for n in classes if power_of(n) == want and re.search(r"\bSO\b|SINGLE", n.upper())] if want else []
    pool = single or list(classes)
    return max(pool, key=lambda n: len(classes[n])) if pool else None


def field_row(classes, cls, station):
    """One edition of a class on 3830: entries, the middle score and QSOs, the middle of the top 10, and your rank and score when you are on it. None
    when the edition has no such class."""
    t = classes.get(cls)
    if t is None or not len(t):
        return None
    me = t[t["station"] == station]
    row = {"n": len(t), "median": float(t["score"].median()), "median_qsos": float(t["qsos"].median()) if t["qsos"].notna().any() else None,
           "top10": float(t["score"].head(10).median()), "rank": None, "score": None}
    if len(me):
        row.update(rank=int(me.iloc[0]["rank"]), score=float(me.iloc[0]["score"]))
    return row


def band_plan(log, editions, now=None, day=None, saturday_of=None):
    """What the band card needs, from a contest log and its contest's 3830 sessions: {'chosen' (comparable_editions), 'band' (the log's busiest),
    'bands', 'rel' (band_span for `day`, cut at `now` for a contest still going on, the same for every edition), 'step', 'weekly', 'day' (the day
    shown) and 'days' (log_days; one for a one-hour session)}, or None when there is nothing to compare (no session found, or none earlier).
    `saturday_of(arg)` places an earlier session 3830 lists by month only (settle_edition)."""
    this = settle_edition(find_edition(editions, log), log)
    chosen = comparable_editions(editions, this)
    chosen = [e for e in (settle_edition(e, saturday_of=saturday_of) for e in chosen) if e]      # NAQP: each earlier one on its weekend
    if len(chosen) < 2:
        return None
    rel0, rel1, step = band_span(log, this, day)
    if this.get("evening"):                     # NAQP: the whole evening, an hour before the start to the end, as one session
        rel0, rel1, step = pd.Timedelta(hours=this["evening"][0] - 1), pd.Timedelta(hours=this["evening"][1]), 60
    base = edition_base(this)
    if now is not None and base + rel1 > now:
        rel1 = max(rel0 + pd.Timedelta(minutes=step), (now - base).floor(f"{step}min"))
    days = [] if _hourly(this) or this.get("evening") else log_days(log)
    shown = (pd.Timestamp(edition_base(this)) + rel0).normalize()
    t = pd.to_datetime(log["time"])
    on_day = log[(t >= shown) & (t < shown + pd.Timedelta(days=1))] if len(days) > 1 else log      # the bands of the day shown
    on_day = on_day if len(on_day) else log
    counts = on_day["band"].value_counts()
    bands = [b for b, n in counts.items() if n >= max(BAND_MIN_QSOS, BAND_MIN_SHARE * len(on_day))] or [counts.idxmax()]
    return {"this": this, "chosen": chosen, "band": counts.idxmax(), "bands": bands, "rel": (rel0, rel1), "step": step, "weekly": _hourly(this),
            "day": shown, "days": days}


def openings_plan(plan, now=None):
    """band_plan for the Openings card: a weekend contest's stretch from band_span's start (an hour before your first contact of the busiest day) to
    the end of that UTC day (cut at `now` while it is still going on), so an opening after your time on the air shows too; a one-hour session keeps
    its own stretch, and so does an evening contest (NAQP), whose stretch is already the whole contest."""
    if plan["weekly"] or plan["this"].get("evening"):
        return plan
    rel0 = plan["rel"][0]
    rel1 = rel0.floor("D") + pd.Timedelta(days=1)
    base = edition_base(plan["this"])
    if now is not None and base + rel1 > now:
        rel1 = max(rel0 + pd.Timedelta(minutes=plan["step"]), (now - base).floor(f"{plan['step']}min"))
    return dict(plan, rel=(rel0, rel1))


def band_key(plan, home, radius_km):
    """The arguments an example keeps the band counts under."""
    rel = plan["rel"]
    return (tuple(e["label"] for e in plan["chosen"]), plan["band"], round(home[0], 3), round(home[1], 3), float(radius_km),
            int(rel[0] / pd.Timedelta(minutes=1)), int(rel[1] / pd.Timedelta(minutes=1)), plan["step"])


def edition_name(e):
    """A 3830 session as the band and field cards name it: its year for a weekend contest, its date for a weekly one."""
    return e["label"].split()[-1] if not _hourly(e) else pd.Timestamp(edition_base(e)).strftime("%d %b %Y")


def count_editions(plan, home, radius_km, fetch, cont_of, progress=None):
    """Each chosen edition's band_count over the same stretch after its start: [{label, year, count}], newest first. `fetch(lat, lon, radius_km,
    start, end, band)` reads the WSPR spots; an edition it cannot read is left out. `progress(i, n)` is told after each."""
    out, rel = [], plan["rel"]
    for i, e in enumerate(plan["chosen"]):
        base = pd.Timestamp(edition_base(e))
        start, end = base + rel[0], base + rel[1]
        try:
            spots = fetch(home[0], home[1], radius_km, start, end - pd.Timedelta(seconds=1), plan["band"])
        except Exception:
            spots = None
        if spots is not None:
            out.append({"label": edition_name(e), "year": int(e["label"].split()[-1]), "count": band_count(spots, plan["band"], start, end, plan["step"], cont_of)})
        if progress:
            progress(i + 1, len(plan["chosen"]))
    return out


def receiver_continent(call, _seen={}):
    """A WSPR receiver's continent from its callsign ('' when it cannot be told), remembered for the run."""
    if call not in _seen:
        from rbn_data import country_continent, country_location
        try:
            guess = country_location(call)
            _seen[call] = (country_continent(guess[2]) if guess else "") or ""
        except Exception:
            _seen[call] = ""
    return _seen[call]


RBN_MIN_STATIONS = 3     # fewer stations near you calling CQ than this in an edition → too few to say what the band did
FEW = 5                  # a step with fewer stations calling than this shows its count, not a share


def rbn_count(spots, start, end, step_min, near, station):
    """RBN on the contest band near you between two times, from CW CQ spots of US stations (spotter, dx, time, cont: the skimmer's continent):
    'stations' calling CQ near you (`near`: the set of those callsigns), 'heard' {continent: how many of them a skimmer there heard}, 'skimmers'
    {continent: skimmers that heard any of them}, 'listening' {continent: skimmers that heard any US station on the band}, 'me' {continent: skimmers
    that heard `station`}, and the same three for each step of step_min minutes in 'steps'."""
    n = max(1, int((end - start) / pd.Timedelta(minutes=step_min)))
    empty = {"stations": 0, "heard": {}, "skimmers": {}, "listening": {}, "me": {}, "steps": [{"stations": 0, "heard": {}, "skimmers": {}} for _ in range(n)]}
    if spots is None or not len(spots):
        return empty
    d = spots[(spots["time"] >= start) & (spots["time"] < end)]
    d = d.assign(base=d["dx"].map(lambda c: max(str(c).upper().split("/"), key=len)))
    d = d[d["cont"] != ""]
    if not len(d):
        return empty
    by = lambda g, col: {c: int(x[col].nunique()) for c, x in g.groupby("cont")}
    mine = d[d["base"] == station]
    d_near = d[d["base"].isin(near)]
    out = {"stations": int(d_near["base"].nunique()), "heard": by(d_near, "base"), "skimmers": by(d_near, "spotter"),
           "listening": by(d, "spotter"), "me": by(mine, "spotter"), "steps": empty["steps"]}
    step = ((d_near["time"] - start) // pd.Timedelta(minutes=step_min)).astype(int).clip(0, n - 1)
    for i, g in d_near.groupby(step):
        out["steps"][i] = {"stations": int(g["base"].nunique()), "heard": by(g, "base"), "skimmers": by(g, "spotter")}
    return out


def rbn_years(counts, dx):
    """The editions' RBN counts made ready to show: [{label, year, stations, heard, share (of `dx`), skimmers, listening, me, steps, left_out}],
    newest first. An edition with fewer than RBN_MIN_STATIONS stations calling near you is left out (kept, left_out=True)."""
    rows = []
    for c in counts:
        r = dict(c["count"], label=c["label"], year=c["year"])
        r["share"] = r["heard"].get(dx, 0) / r["stations"] if r["stations"] else None
        r["left_out"] = r["stations"] < RBN_MIN_STATIONS
        rows.append(r)
    return rows


def rbn_verdict(rows, dx):
    """This edition against the last one kept: {'word': 'down' / 'up' / 'about the same' for the share heard at `dx`, 'share': (now, then), 'then',
    'listening': (now, then) skimmers there that heard any US station, 'heard_by': skimmers there that heard someone near you now}. None when
    this edition or no earlier one is kept."""
    kept = [r for r in rows if not r["left_out"]]
    if len(kept) < 2 or kept[0] is not rows[0]:
        return None
    now, then = kept[0], kept[1]
    a, b = now["share"] or 0, then["share"] or 0
    word = "about the same" if not b and not a else "up" if not b else "down" if a / b <= DOWN else "up" if a / b >= UP else "about the same"
    return {"word": word, "share": (a, b), "then": then["label"], "listening": (now["listening"].get(dx, 0), then["listening"].get(dx, 0)),
            "heard_by": now["skimmers"].get(dx, 0)}


def count_rbn_editions(plan, station, from_day, from_collector, near, progress=None):
    """Each chosen edition's rbn_count over the same stretch after its start as the band card: [{label, year, count}], newest first.
    `from_day(day, band, start, end, step)` reads RBN's daily file for a day (YYYYMMDD; RuntimeError when RBN has not posted it yet: then
    `from_collector(start, end, band, step)` is asked, which gives None when it cannot help); `near(calls)` gives the set of those calls within reach
    of you. An edition neither can read is left out. `progress(i, n)` is told after each."""
    out, rel, step, band = [], plan["rel"], plan["step"], plan["band"]
    for i, e in enumerate(plan["chosen"]):
        base = pd.Timestamp(edition_base(e))
        start, end = base + rel[0], base + rel[1]
        days = sorted({f"{d:%Y%m%d}" for d in pd.date_range(start.floor("D"), (end - pd.Timedelta(seconds=1)).floor("D"))})
        try:
            spots = pd.concat([from_day(d, band, start, end, step) for d in days], ignore_index=True)
        except RuntimeError:
            try:
                spots = from_collector(start, end, band, step)
            except Exception:
                spots = None
        except Exception:
            spots = None
        if spots is not None:
            calls = {max(str(c).upper().split("/"), key=len) for c in spots["dx"]} if len(spots) else set()
            out.append({"label": edition_name(e), "year": int(e["label"].split()[-1]), "count": rbn_count(spots, start, end, step, near(calls), station)})
        if progress:
            progress(i + 1, len(plan["chosen"]))
    return out


AREA_NAMES = {"EU": "Europe", "AS": "Japan · Asia", "OC": "Oceania", "SA": "South America", "AF": "Africa", "NA": "North America"}
THIN = 10                # an area whose best step over the editions had this many receivers or fewer → few receivers there, small numbers
WEAKER, STRONGER = 0.6, 1.4      # this edition's receivers over the stretch against the middle of the earlier ones: this share or less = weaker, more = stronger
JUDGE_MIN = 4            # an area is judged only when its best step had this many receivers this time or in the middle earlier edition; else 'too few to say'


def openings(rows, home):
    """The Openings card, from rbn_years rows: for each part of the world whose skimmers heard someone near you in any edition kept, {'cont', 'name',
    'series' ([receivers there per step] for each edition kept, newest first), 'word' ('weaker' / 'stronger' / 'about the same' / 'closed' / 'too few to say',
    this edition against the middle of the earlier ones; too few to say = under JUDGE_MIN receivers at best both now and in the middle earlier
    edition; closed = one receiver at most where the middle earlier edition had JUDGE_MIN or more), 'span' ((first, last) step with at least a tenth of the area's best, this edition; None = none), 'peak'
    (this edition's best step), 'past' ((lowest, highest) best step of the earlier ones), 'thin'}. Your own continent last, the rest by receivers.
    None when this edition or no earlier one is kept."""
    kept = [r for r in rows if not r["left_out"]]
    if len(kept) < 2 or kept[0] is not rows[0]:
        return None
    conts = {c for r in kept for s in r["steps"] for c in s.get("skimmers", {})}
    out = []
    for c in conts:
        series = [[s.get("skimmers", {}).get(c, 0) for s in r["steps"]] for r in kept]
        now, past = series[0], series[1:]
        best = max(max(v) for v in series)
        if not best:
            continue
        floor = max(1, round(best * 0.1))
        open_at = [i for i, n in enumerate(now) if n >= floor]
        peaks = [max(v) for v in past]
        tot_now, tot_past = sum(now), float(np.median([sum(v) for v in past]))
        middle = float(np.median(peaks))
        if max(now) < JUDGE_MIN and middle < JUDGE_MIN:
            word = "too few to say"
        elif max(now) <= 1:
            word = "closed"
        elif not tot_past:
            word = "stronger" if tot_now else "about the same"
        else:
            ratio = tot_now / tot_past
            word = "weaker" if ratio <= WEAKER else "stronger" if ratio >= STRONGER else "about the same"
        out.append({"cont": c, "name": AREA_NAMES.get(c, CONTINENTS.get(c, c)), "series": series, "word": word,
                    "span": (open_at[0], open_at[-1]) if open_at else None, "peak": max(now), "past": (min(peaks), max(peaks)),
                    "thin": best <= THIN, "total": sum(map(sum, series))})
    out.sort(key=lambda a: (a["cont"] == home, -a["total"]))
    return out


def openings_summary(areas, home=None):
    """The top line's words: the DX areas that changed (not `home`, your own continent), those with few receivers only when closed. [] when
    nothing changed."""
    return [f"{a['name']} {a['word']}" for a in areas or [] if a["word"] not in ("about the same", "too few to say") and a.get("cont") != home
            and (not a["thin"] or a["word"] == "closed")]


def rbn_key(plan, home, radius_km, station):
    """The arguments an example keeps the RBN counts under."""
    return ("rbn",) + band_key(plan, home, radius_km) + (station,)
