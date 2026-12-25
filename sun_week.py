"""The "Sun · last 7 days" line on the Band conditions page: Kp every three hours, the daily solar flux, the M and X flares, and the geomagnetic storms with what NASA links them to
(a solar eruption is drawn from the Sun to its arrival at Earth). Closed it is one line, opened it is a small chart. The same chart shows the worst storms of this solar cycle, from
`examples/worst_storms.json.gz`, which `build_storms.py` makes. The readings are the Log page's (space_weather.history, log_story, donki); nothing here is a forecast or says what a band did."""
import gzip
import json
from datetime import timedelta
from functools import lru_cache
from html import escape
from pathlib import Path

import pandas as pd

import donki
import frozen_data
import log_space as ls
import log_story
import space_weather as sw
from log_space_html import FLARE_COLOUR, KP_COLOUR

DAYS = 7
STORMS_FILE = Path(__file__).resolve().parent / "examples" / "worst_storms.json.gz"
FLUX_STEP = 3           # a change in the flux smaller than this gets no arrow

CSS = """<style>
.s7{--l:rgba(128,128,128,.28);border:1px solid var(--l);border-radius:12px;padding:10px 16px;font-size:14px}
.s7.bare{border:0;padding:0}.s7 summary{cursor:pointer;list-style:none;display:flex;gap:6px 10px;align-items:center;flex-wrap:wrap}.s7 summary::-webkit-details-marker{display:none}
.s7 summary::before{content:"\\203A";font-size:18px;line-height:1;opacity:.7}.s7[open] summary::before{transform:rotate(90deg)}
.s7-h{font-weight:700;font-size:15px}.s7-c{border:1px solid var(--l);border-radius:99px;padding:1px 10px;font-size:13px;white-space:nowrap}
.s7-c.bad,.s7-tag{background:rgba(220,80,80,.18);border:1px solid rgba(220,80,80,.6);font-weight:700}.s7-c.warn{background:rgba(240,160,32,.18);border-color:rgba(240,160,32,.6);font-weight:700}
.s7-t{margin:10px 0 0;line-height:1.5}.s7-g{display:grid;grid-template-columns:104px 1fr;margin-top:10px}
.s7-l{border-top:1px solid var(--l);padding-top:7px;box-sizing:border-box;font-size:13.5px;line-height:1.3}.s7-l small{display:block;opacity:.65;font-size:12px}
.s7-p{position:relative;border-top:1px solid var(--l)}.s7-p i{position:absolute;display:block}.s7-w{inset:0;background:#5b9df0}
.s7-k{top:0;bottom:0;border-left:1px solid rgba(128,128,128,.18)}.s7-n{top:0;bottom:0;border-left:1.5px solid currentColor;opacity:.55}
.s7-b{bottom:0;border-radius:3px 3px 0 0}.s7-5{left:0;right:0;border-top:1px dashed rgba(220,80,80,.75)}
.s7-x{position:absolute;font-size:12px;white-space:nowrap}.s7-x.dim{opacity:.75}.s7-g .s7-tag{background:#3a1c20;color:#fff;border-radius:99px;padding:0 8px;top:4px}
.s7-d{border-radius:50%;transform:translate(-50%,-50%)}.s7-a{position:relative;height:20px}.s7-a span{position:absolute;top:3px;transform:translateX(-50%);font-size:12px;opacity:.75;white-space:nowrap}
.s7-im{top:0;bottom:0;border-left:2px dashed #b07cff}.s7-ar{height:0;border-top:1.5px solid rgba(176,124,255,.8)}.s7-ah{border-left:7px solid #b07cff;border-top:4px solid transparent;border-bottom:4px solid transparent}
.s7-cm{width:9px;height:9px;background:#b07cff;transform:translate(-50%,-50%) rotate(45deg)}.s7-hit{border:1px solid rgba(176,124,255,.7);background:rgba(176,124,255,.22);border-radius:99px;padding:0 7px;font-weight:700;top:2px}
.s7-f{font-size:12px;opacity:.65;margin:8px 0 0}
@media (max-width:640px){.s7-g{grid-template-columns:70px 1fr}.s7-a b,.s7-sp{display:none}.s7-hit{font-size:11px;padding:0 5px}}
</style>"""


def window(now):
    """(start, end) of the days drawn: today and the six before it, in whole UTC days."""
    end = pd.Timestamp(now).floor("D") + timedelta(days=1)
    return end - timedelta(days=DAYS), end


def read(now, timeout=10):
    """The week's readings up to a naive UTC time: facts() of `space_weather.history` and, only when the week holds a storm, NASA's DONKI. None when the Kp could not be read."""
    start, _ = window(now)
    history = sw.history(start, now, timeout, noaa_first=True)
    return facts(history, donki.events(start, now) if log_story.kp_storms(history.get("kp")) else None, now)


def facts(history, found, now, start=None):
    """What the line and the chart show, as a dict (start, end, now, kp, flux, flares, small, storms), or None with no Kp. `flares` are the M and X ones (None when the list could not
    be read), `small` how many weaker ones there were. `start` draws the seven days from there instead of the week up to `now`."""
    now = pd.Timestamp(now)
    start, end = window(now) if start is None else (pd.Timestamp(start), pd.Timestamp(start) + timedelta(days=DAYS))
    kp = sorted(history.get("kp") or [])
    if not kp:
        return None
    every = history.get("flares")
    details = history.get("flare_details") or {}
    rows = [{"class": c, "peak": t, "begin": (details.get(t) or {}).get("begin")} for t, c in every or []]
    storms = log_story.attach_causes(log_story.kp_storms(kp), found, log_story.resolve_flares(found, rows))
    big = None if every is None else [(t, c) for t, c in every if c[:1] in ("M", "X")]
    return {"start": start, "end": end, "now": now, "kp": kp, "flux": sorted((t, v) for t, v in history.get("flux") or [] if start <= t <= now and t < end), "flares": big,
            "small": len(every) - len(big) if every is not None else 0, "source": history.get("source") or "GFZ Potsdam", "storms": storms, "storms_read": bool(found and found.get("storms_ok")),
            "cmes_read": bool(found and found.get("cmes_ok"))}


def _day(t):
    return f"{t.day} {t:%b}"


def _going(storm, f):
    """True while the last three-hour step known is still part of the storm."""
    return storm["end"] >= f["kp"][-1][0] + timedelta(hours=3)


def cause(storm, f):
    """What NASA links a storm to, in a few words, or that it could not be read or is not listed. Never a cause of our own."""
    if not f["storms_read"]:
        return "cause: NASA could not be read"
    if storm["donki"] is None:
        return "NASA lists no cause yet"
    linked = []
    n = sum(log_story._is(i, "CME") for i in storm["donki"]["linked"])
    if n:
        text = "a solar eruption (CME)" if n == 1 else f"{n} solar eruptions (CMEs)"
        speeds = [c["speed"] for c in storm["cmes"] if c.get("speed")]
        extra = ([f"{'' if n == 1 else 'fastest '}{max(speeds):,.0f} km/s"] if speeds else []) + ([f"{storm['flare']['class']} flare" if n == 1 else f"strongest flare {storm['flare']['class']}"] if storm["flare"] else [])
        linked.append(text + (f", {', '.join(extra)}" if extra else ""))
    if storm["stream"] is not None:
        linked.append("a fast solar wind stream")
    return f"NASA links it to {' and '.join(linked)}" if linked else "NASA lists no cause yet"


def storm_line(storm, f):
    """'G1 storm (minor) · 24 Dec 03–21Z · Kp up to 5.3 · NASA links it to a fast solar wind stream'."""
    a, b = storm["start"], storm["end"]
    if _going(storm, f):
        when = f"since {_day(a)} {a:%H}Z"
    elif a.date() == b.date():
        when = f"{_day(a)} {a:%H}–{b:%H}Z"
    elif b == a.floor("D") + timedelta(days=1):
        when = f"{_day(a)} {a:%H}–24Z"
    else:
        when = f"{_day(a)} {a:%H}Z – {_day(b)} {b:%H}Z"
    return f"{storm['level']} storm ({log_story.G_NAMES[int(storm['level'][1])]})", f"{when} · Kp up to {ls.kp_text(storm['peak_kp'])} · {cause(storm, f)}"


def chips(f):
    """The closed line's facts, as (text, tone): the strongest storm, the flux's first and last day, and the strongest flare."""
    out = []
    if f["storms"]:
        top = max(f["storms"], key=lambda s: s["peak_kp"])
        more = len(f["storms"]) - 1
        out.append((f"{top['level']} storm · {'now' if _going(top, f) else _day(top['peak_time'])}" + (f" + {more} more" if more else ""), "bad"))
    else:
        out.append((f"No storm · Kp ≤ {ls.kp_text(max(v for _, v in f['kp']))}", ""))
    if len(f["flux"]) > 1:
        a, b = f["flux"][0][1], f["flux"][-1][1]
        out.append((f"Flux {a:.0f} → {b:.0f}" + (" ↑" if b - a >= FLUX_STEP else " ↓" if a - b >= FLUX_STEP else ""), ""))
    if f["flares"]:
        t, c = ls.strongest_flare(f["flares"])
        n = len(f["flares"])
        out.append((f"{c} flare · {_day(t)}" if n == 1 else f"{n} M/X flares · top {c}, {_day(t)}", "bad" if c[:1] == "X" else "warn"))
    elif f["flares"] is not None:
        out.append(("No M or X flares", ""))
    return out


@lru_cache(maxsize=1)
def worst_storms():
    """The saved storms of this solar cycle that reached G4 or worse, the strongest first, as [{label, start, peak_kp, from, history, found}], or [] with no file."""
    try:
        with gzip.open(STORMS_FILE, "rt", encoding="utf-8") as f:
            return frozen_data._dec(json.load(f))
    except (OSError, ValueError):
        return []


def storm_facts(saved):
    """facts() for the week of one saved storm, with only that storm in it: the others of that week are still there as Kp."""
    f = facts(saved["history"], saved["found"], saved["from"] + timedelta(days=DAYS), saved["from"])
    f["storms"] = [s for s in f["storms"] if s["start"] == saved["start"]]
    return f


def _cme_row(f, left):
    """(the row's marks, its height, the lines through every row) for the eruptions NASA links to the storms drawn: a diamond as each left the Sun, an arrow to when it reached Earth.
    ('', 0, '') with none."""
    cmes = sorted({c["id"]: c for s in f["storms"] for c in s["cmes"]}.values(), key=lambda c: c["start"])
    if not cmes:
        return "", 0, ""
    when = lambda t: f"{_day(t)} {t:%H:%M}Z"
    fastest = max((c for c in cmes if c.get("speed")), key=lambda c: c["speed"], default=None)
    body = ""
    for i, c in enumerate(cmes):
        y, x0, hit = 32 + 12 * i, left(c["start"]), c.get("hit")
        about = f"CME left the Sun {when(c['start'])}" + (f" · {c['speed']:,.0f} km/s" if c.get("speed") else "")
        if hit is not None:
            x1 = left(hit)
            about += f" · reached Earth {when(hit)}, {(hit - c['start']).total_seconds() / 3600:.0f} h later"
            body += (f'<i class="s7-ar" style="left:{x0:.2f}%;width:calc({max(x1 - x0, 0):.2f}% - 7px);top:{y}px" title="{about}"></i>'
                     f'<i class="s7-ah" style="left:calc({x1:.2f}% - 7px);top:{y - 4}px"></i>')
        if c["start"] >= f["start"]:                          # one that left before the first day drawn has only its arrow
            body += f'<i class="s7-cm" style="left:{x0:.2f}%;top:{y}px" title="{about}"></i>'
        if c is fastest and x0 > 25:
            body += f'<span class="s7-x s7-sp" style="left:calc({x0:.2f}% - 10px);top:{y - 9}px;transform:translateX(-100%)">{c["speed"]:,.0f} km/s</span>'
    hits = sorted({c["hit"] for c in cmes if c.get("hit") is not None and c["hit"] >= f["start"]})
    lines = "".join(f'<i class="s7-im" style="left:{left(t):.2f}%"></i>' for t in hits)
    taken, wide = [], 24                                       # a label goes to the free side of its line, or is left off (its arrow still has the time on hover)
    for k, t in enumerate(hits):
        x = left(t)
        sides = [(x - wide, x, "calc(-100% - 7px)"), (x, x + wide, "7px")]
        if x <= 60 and not (k == 0 and len(hits) > 1):
            sides.reverse()
        for a, b, shift in sides:
            if a >= 0 and b <= 100 and all(b <= p or a >= q for p, q in taken):
                taken.append((a, b))
                body += f'<span class="s7-x s7-hit" style="left:{x:.2f}%;transform:translateX({shift})">hits Earth {t:%H:%M}Z</span>'
                break
    return body, 32 + 12 * len(cmes), lines


def _anchor(x):
    return "translate(0,0)" if x < 9 else "translate(-100%,0)" if x > 91 else "translate(-50%,0)"


def week_html(f):
    """The whole box as HTML for st.html: closed one line, opened the storms in words and the chart. '' with no facts."""
    if not f:
        return ""
    line = "".join(f'<span class="s7-c {tone}">{escape(text)}</span>' for text, tone in chips(f))
    return f'{CSS}<details class="s7"><summary><span class="s7-h">☀️ Sun · last 7 days</span>{line}</summary>{_chart(f)}</details>'


def storm_html(saved):
    """One saved storm as HTML for st.html: what it was and its week's chart."""
    return f'{CSS}<div class="s7 bare">{_chart(storm_facts(saved))}</div>'


def _chart(f):
    """The storms in words and the chart of the seven days."""
    start, end = f["start"], f["end"]
    span = (end - start).total_seconds()
    left = lambda t: max(0.0, min(100.0, (pd.Timestamp(t) - start).total_seconds() / span * 100))
    days = [start + timedelta(days=k) for k in range(DAYS)]
    grid = "".join(f'<i class="s7-k" style="left:{left(d):.2f}%"></i>' for d in days[1:])
    cmes, cme_h, impacts = _cme_row(f, left)
    grid += impacts + (f'<i class="s7-n" style="left:{left(f["now"]):.2f}%"></i>' if f["now"] < end else "")

    high, room = 96, 26                                       # the room above Kp 9 is for the storm labels
    step = 3 * 3600 / span * 100
    bars = "".join(f'<i class="s7-b" style="left:{left(t):.2f}%;width:calc({step:.2f}% - 2px);height:{max(3.0, v / 9 * (high - room)):.1f}px;background:{KP_COLOUR[0 if v < 3 else 1 if v < 5 else 2]}" '
                   f'title="Kp {ls.kp_text(v)} ({ls.kp_label(v)}) · {_day(t)} {t:%H}Z, 3 h"></i>' for t, v in f["kp"])
    five = high - 5 / 9 * (high - room)
    bars += f'<i class="s7-5" style="top:{five:.1f}px"></i><span class="s7-x dim" style="left:4px;top:{five - 17:.1f}px">storm ≥ 5</span>'
    last = -100.0
    for s in f["storms"]:
        x = left(s["peak_time"] + timedelta(minutes=90))
        if x - last > 14:                                   # a label on top of the one before is left off: the line above the chart has every storm
            last = x
            bars += f'<span class="s7-x s7-tag" style="left:{x:.2f}%;transform:{_anchor(x)}">{s["level"]} · Kp {ls.kp_text(s["peak_kp"])}</span>'

    fh = 62
    values = [v for _, v in f["flux"]]
    if values:
        lo, hi = min([60.0] + values), max([160.0] + values)
        y = lambda v: fh - 8 - (v - lo) / (hi - lo) * (fh - 34)
        points = [(left(t + timedelta(hours=12)), y(v), v, t) for t, v in f["flux"]]
        edge = [f"{px:.2f}% {py - 1:.1f}px" for px, py, _, _ in points] + [f"{px:.2f}% {py + 1:.1f}px" for px, py, _, _ in reversed(points)]
        flux = f'<i class="s7-w" style="clip-path:polygon({", ".join(edge)})"></i>'            # a thin band, as st.html takes SVG out
        flux += "".join(f'<i class="s7-d" style="left:{px:.2f}%;top:{py:.1f}px;width:8px;height:8px;background:#5b9df0" title="Solar flux {v:.0f} · {_day(t)}"></i>'
                        f'<span class="s7-x" style="left:{px:.2f}%;top:{py - 22:.1f}px;transform:translateX(-50%)">{v:.0f}</span>' for px, py, v, t in points)
    else:
        flux = '<span class="s7-x dim" style="left:8px;top:6px">could not be read</span>'

    small = f" · {f['small']} smaller (C and below)" if f["small"] else ""
    if not f["flares"]:
        flares = f'<span class="s7-x dim" style="left:8px;top:6px">{"could not be read" if f["flares"] is None else "none" + small}</span>'
        flare_h = 30
    else:
        flares, last, flare_h = "", -100.0, 40
        top = ls.strongest_flare(f["flares"])
        for t, c in f["flares"]:
            x, size = left(t), 13 if c[:1] == "X" else 9
            flares += (f'<i class="s7-d" style="left:{x:.2f}%;top:28px;width:{size}px;height:{size}px;background:{FLARE_COLOUR[c[:1]]}" '
                       f'title="{escape(c)} flare · {_day(t)} {t:%H:%M}Z · {ls.r_level(c)}"></i>')
            if (t, c) == top or (c[:1] == "X" and abs(x - left(top[0])) > 7 and x - last > 7):
                last = x
                flares += f'<span class="s7-x" style="left:{x:.2f}%;top:3px;transform:{_anchor(x)}">{escape(c)}</span>'

    row = lambda name, sub, body, h: (f'<div class="s7-l" style="height:{h}px"><b>{name}</b><small>{sub}</small></div><div class="s7-p" style="height:{h}px">{grid}{body}</div>')
    storms = "".join(f'<p class="s7-t"><b>{escape(a)}</b> · {escape(b)}</p>' for a, b in (storm_line(s, f) for s in f["storms"]))
    axis = "".join(f'<span style="left:{left(d + timedelta(hours=12)):.2f}%"><b style="font-weight:400">{d:%a} </b>{d.day}</span>' for d in days)
    key = (" · line = now" if f["now"] < end else "") + (" · ◆ = CME leaves the Sun" if cmes else "") + (" · dashed = hits Earth" if impacts else "")
    return (f'{storms}<div class="s7-g">'
            + row("Kp", "3-hour steps", bars, high) + row("Solar flux", "daily", flux, fh) + row("Flares", "M and X", flares, flare_h)
            + (row("CMEs", "Sun → Earth", cmes, cme_h) if cmes else "")
            + f'<div></div><div class="s7-a">{axis}</div></div><p class="s7-f">UTC{key} · Kp, flux: {f["source"]} · flares: NOAA'
            + (" · storm cause: NASA DONKI" if f["storms"] else "") + "</p>")
