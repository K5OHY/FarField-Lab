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
    """When a session on a 3830 list was, from its year and its label: '1900Z Sep 23' (one hour), 'Nov 28' (a weekend: two days from 0000Z) or
    '2000Z-2359Z' (CW Open: those hours of that year, any day). Returns (start, end) or ('hours', year, from, to), or None for a label it cannot read."""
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
    return None


def parse_3830_list(page):
    """A 3830scores.com contest's list of sessions (listeditions.php), newest first: [{'arg', 'label' ('1900Z Sep 23 2026'), 'window'}], the
    window as _edition_window gives it. The year is written only on each year's first row, so it is carried down."""
    out, year = [], None
    for y, label, arg in _EDITION.findall(page or ""):
        y, label = _text(y), _text(label)
        if y.isdigit():
            year = int(y)
        window = _edition_window(year, label) if year else None
        if window:
            out.append({"arg": arg, "label": f"{label} {year}", "window": window})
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


def parse_3830_call(page):
    """3830scores.com's search by call (findcall.php): every score the call posted, as a table of contest (its usual name: CWT, MST, SST…),
    session (as 3830 writes it, "CWopsT 1900Z Sep 23"), label ("1900Z Sep 23"), date (the session's start, UTC; none for CW Open, whose list
    gives only its hours), year, call_used ("KD5C(K5OHY)" when operating another station), cls, power, score and window (as _edition_window
    gives it, to match a log) and arg (its score page on 3830). Oldest first. The year is written on a header row above each year's scores."""
    rows, year = [], None
    for r in _ROW.findall(page or ""):
        cells = [_text(c) for c in _CELL.findall(r)]
        if len(cells) >= 2 and re.fullmatch(r"\d{4}", cells[0]) and cells[1] == "Contest":
            year = int(cells[0])
            continue
        if len(cells) != 6 or not cells[1] or _number(cells[5]) is None or year is None:
            continue
        words = cells[1].split()
        for k in range(1, len(words)):
            label = " ".join(words[k:])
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
