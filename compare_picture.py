"""The Compare page's picture summary: the answer in one line, a map of the stations coloured by the louder antenna, a dial for how
much louder, a dot for each station that heard you, and a bar for each pair of transmissions.

Plain Python that returns HTML with drawings (SVG) in it, no Streamlit. Every name in it goes through `esc`, because the page puts it
in as it is (Streamlit's own HTML boxes throw the drawings away). It decides nothing itself: every figure comes from
`analyze()` and `compare_reach.quick_look()`, so it always agrees with the rows, the words and the PDF."""
import base64
import io
import math
from functools import lru_cache

from charts import COLOR_A, COLOR_B, esc
from compare_reach import BEAM, sure_side
from compare_stats import KM_PER_MILE, SECTOR_NAMES
from rbn_data import country_location

SIZE = 236                                               # the map's radius in its own drawing units
REACHES = (300, 500, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 12000)   # how far the map can go, in the page's unit
MAX_DOTS = 240                                           # more stations than this and a dot stands for several
MAX_RIM = 5                                              # names written at the map's edge
ON_MAP = {"A": "#5b82f5", "B": "#f28a3c"}                # the map is always dark, so its colours do not follow the page's theme
RING = {"A": "#8fa9ff", "B": "#ffb27a"}
CSS = f"""
.ps{{container-type:inline-size;--a:{COLOR_A};--b:{COLOR_B};--at:color-mix(in srgb,{COLOR_A} 72%,currentColor);--bt:color-mix(in srgb,{COLOR_B} 85%,currentColor)}}
.ps svg{{display:block;width:100%;height:auto;overflow:visible}} .ps text{{font-family:inherit}} .ps .A{{color:var(--at)}} .ps .B{{color:var(--bt)}}
.ps-top{{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 14px}} .ps-ans{{font-size:1.5rem;font-weight:800;line-height:1.25}} .ps-dim{{opacity:.72}}
.ps-grid{{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px 28px;align-items:center;margin-top:8px}} .ps-grid.one{{grid-template-columns:minmax(0,1fr)}}
.ps-row{{display:grid;grid-template-columns:minmax(0,170px) minmax(0,1fr);gap:16px;align-items:center;padding:10px 0;border-top:1px solid rgba(128,128,128,.25)}} .ps-row:first-child{{border-top:0}}
.ps-h{{font-size:.86rem;font-weight:600;opacity:.72}} .ps-big{{font-size:1.2rem;font-weight:700;line-height:1.35}} .ps-s{{font-size:.86rem;line-height:1.5}}
.ps-key{{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:.84rem;opacity:.8;margin-top:4px}} .ps-key i{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;box-sizing:border-box}}
@container (max-width:620px){{.ps-grid{{grid-template-columns:minmax(0,1fr)}} .ps-row{{grid-template-columns:minmax(0,140px) minmax(0,1fr)}} .ps-ans{{font-size:1.3rem}}}}
"""


def _short(name, n):
    """A long name cut to about `n` letters, without a comma or an open bracket left hanging before the dots."""
    return name if len(name) <= n else name[:n - 1].rstrip(" ,+-·/(") + "…"


def _at(r, bearing):
    """Where a bearing and a distance from the middle land in the drawing (north up)."""
    b = math.radians(bearing)
    return r * math.sin(b), -r * math.cos(b)


def _side(delta):
    return "A" if delta > 0 else "B"


def _db(delta):
    return "±0 dB" if abs(delta) < 0.05 else f"+{abs(delta):.1f} dB"


def _wedge_path(lo, hi, r=SIZE):
    (x1, y1), (x2, y2) = _at(r, lo), _at(r, hi)
    return f"M0 0L{x1:.1f} {y1:.1f}A{r} {r} 0 {int(hi - lo > 180)} 1 {x2:.1f} {y2:.1f}Z"


def _arc(lo, hi, r):
    (x1, y1), (x2, y2) = _at(r, lo), _at(r, hi)
    return f"M{x1:.1f} {y1:.1f}A{r} {r} 0 0 1 {x2:.1f} {y2:.1f}"


def _parts(rows, aim):
    """The directions the quick look has a row for, as (row, from, to) in degrees: a directional antenna's groups, which can lie on
    both sides of it, or the 45° compass directions."""
    by_label = {r["label"].replace("Toward ", ""): r for r in rows if r.get("dir")}
    if not aim:
        return [(by_label[name], 45 * i - 22.5, 45 * i + 22.5) for i, name in enumerate(SECTOR_NAMES) if name in by_label]
    _, kind, deg = aim
    spans = ([("Front", -45, 45), ("Sides", 45, 135), ("Back", 135, 225), ("Sides", 225, 315)] if kind == BEAM else
             [("Off the ends", -30, 30), ("In between", 30, 60), ("Broadside", 60, 120), ("In between", 120, 150),
              ("Off the ends", 150, 210), ("In between", 210, 240), ("Broadside", 240, 300), ("In between", 300, 330)])
    return [(by_label[name], deg + lo, deg + hi) for name, lo, hi in spans if name in by_label]


def shaded(rows, aim, shared):
    """The parts of the map to shade: the row is sure, at least 3 of its stations are in this part, and they lean the row's way too
    (a wire's group lies on both sides of it, and the two sides can differ). [(row, side, from, to, stations)]"""
    found = []
    for row, lo, hi in _parts(rows, aim):
        side = sure_side(row)
        here = shared[((shared["bearing_a"] - lo) % 360) < hi - lo]["delta"] if len(shared) else []
        if side and len(here) >= 3 and _side(here.mean()) == side and abs(here.mean()) >= 0.05:
            found.append((row, side, lo, hi, len(here)))
    return found


def map_reach(distances):
    """How far the map goes: the smallest round distance that holds 9 in 10 stations. Farther ones are arrows at its edge."""
    d = sorted(distances)
    if not d:
        return REACHES[0]
    want = d[min(len(d) - 1, math.ceil(0.9 * len(d)) - 1)]
    return next((r for r in REACHES if r >= want), REACHES[-1])


@lru_cache(maxsize=16)
def _land(lat, lon, radius_km):
    from PIL import Image

    from world_map import _map_image
    out = io.BytesIO()
    Image.fromarray(_map_image(lat, lon, radius_km, px=640, supersample=2)).save(out, "WEBP", quality=82)
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


def _stations(an):
    """Every station with a place that heard either side: (name, km, bearing, 'A' / 'B' / 'both', A minus B in dB or None)."""
    ta, tb, shared = an["ta"], an["tb"], an["shared"]
    delta = shared["delta"].to_dict() if len(shared) else {}
    out = []
    for table, other, alone in ((ta, tb, "A"), (tb, ta, "B")):
        for name, km, bearing in zip(table.index, table["km"], table["bearing"]):
            both = name in other.index
            if (both and alone == "B") or km is None or math.isnan(km) or math.isnan(bearing):
                continue
            out.append((name, float(km), float(bearing), "both" if both else alone, delta.get(name)))
    return out


def _corner_labels(parts, aim, names):
    """The dB of each shaded direction, written in the free corner nearest to it. A group on both sides of a wire is named once.
    Returns (the drawing, the boxes it fills)."""
    corners, done = {}, set()
    for row, side, lo, hi, _ in sorted(parts, key=lambda p: -p[4]):
        if row["label"] in done:
            continue
        done.add(row["label"])
        mid = ((lo + hi) / 2) % 360
        if aim and row["label"] in ("In between", "Sides") and len({p[0]["label"] for p in parts}) > 2:
            continue                                     # the shade says it; its figure is in the rows under the map
        nearest = sorted((45, 135, 225, 315), key=lambda c: (abs((mid - c + 180) % 360 - 180), len(corners.get(c, []))))
        where = min(nearest[:2], key=lambda c: (round(abs((mid - c + 180) % 360 - 180) / 23), len(corners.get(c, []))))
        text = (f"{_short(names[side], 14)} {_db(row['delta'])}" if aim else f"{row['label'].replace('Toward ', '')} {_db(row['delta'])}")
        corners.setdefault(where, []).append((side, text))
    out, boxes = [], []
    for corner, lines in corners.items():
        right, top = corner < 180, corner in (45, 315)
        for i, (side, text) in enumerate(lines[:3]):
            y = -SIZE - 14 + 20 * i if top else SIZE + 6 - 20 * (min(len(lines), 3) - 1 - i)
            size = 17 if len(lines) == 1 and aim else 15
            wide = .56 * size * len(text)
            boxes.append((298 - wide if right else -298, y - .75 * size, 298 if right else wide - 298, y + 4))
            out.append(f'<text class="{side}" x="{298 if right else -298}" y="{y}" text-anchor="{"end" if right else "start"}" '
                       f'font-size="{size}" font-weight="700" fill="currentColor">{esc(text)}</text>')
    return "".join(out), boxes


SHORT_COUNTRY = {"United States": "USA", "Fed. Rep. of Germany": "Germany", "European Russia": "Russia", "Asiatic Russia": "Russia"}


def _country(call):
    """The country a station is in, from its callsign ('' when it cannot be told)."""
    found = country_location(str(call).split("-")[0])
    return SHORT_COUNTRY.get(found[2], found[2]) if found else ""


def _rim(far, names, k, units, taken=()):
    """Stations beyond the map: an arrow at its edge for each, and the farthest of each cluster named with its country and distance.
    `taken` = the boxes (left, top, right, bottom) other words already fill."""
    out, clusters = [], []
    for s in sorted(far, key=lambda s: s[2]):
        if clusters and s[2] - clusters[-1][0][2] < 24:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    if len(clusters) > 1 and clusters[0][0][2] + 360 - clusters[-1][0][2] < 24:      # the cluster across north
        clusters[0] = clusters.pop() + clusters[0]
    for name, km, bearing, heard, _ in far:
        who = "heard both" if heard == "both" else f"heard only {names[heard]}"
        cls = "" if heard == "both" else f' class="{heard}"'
        out.append(f'<path{cls} d="M-5 0L0 -11L5 0Z" transform="rotate({bearing:.1f}) translate(0 {-SIZE - 3})" fill="currentColor">'
                   f'<title>{esc(name)}{esc(" · " + _country(name) if _country(name) else "")} · {km / k:,.0f} {units} · {esc(who)}</title></path>')
    taken = list(taken) + [(x - 7, y - 7, x + 7, y + 7) for x, y in (_at(SIZE + 8, s[2]) for s in far)]
    for cluster in sorted(clusters, key=lambda c: -max(s[1] for s in c))[:MAX_RIM]:
        lead = max(cluster, key=lambda s: s[1])
        first = cluster[0][2]
        mid = first + sum((s[2] - first) % 360 for s in cluster) / len(cluster)
        x, y = _at(SIZE + 25, mid)
        more = f" +{len(cluster) - 1}" if len(cluster) > 1 else ""
        lines = [t for t in (_short(str(lead[0]), 11) + more, _short(_country(lead[0]), 12), f"{lead[1] / k:,.0f} {units}") if t]
        tall, wide, right, beside = 14 * (len(lines) - 1), 6.6 * max(map(len, lines)), x > 0, abs(x) > 195
        for step in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5):              # the first place near the arrow that is free
            top = min(max((y + 8 if y > 0 else y - tall) + 13 * step, -248), 244 - tall)
            edge = (SIZE + 3) ** 2 - min(abs(top - 10), abs(top + tall + 2), 0 if top < 10 < top + tall + 20 else 999) ** 2
            clear = math.sqrt(max(edge, 0)) + 4                          # how far out the map reaches beside these lines
            if beside:                                                   # against the drawing's edge
                x, anchor = (298 if right else -298), "end" if right else "start"
            else:                                                        # over or under the map, right by its edge
                x, anchor = (max(clear, abs(x)) if right else -max(clear, abs(x))), "start" if right else "end"
            box = (x - wide if anchor == "end" else x, top - 10, x if anchor == "end" else x + wide, top + tall + 3)
            inner = min(abs(box[0]), abs(box[2]))
            if inner >= clear - 6 and max(abs(box[0]), abs(box[2])) <= 299 and not any(
                    box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in taken):
                break
        else:
            continue                                     # no room: its arrow still says it when pointed at
        taken.append(box)
        cls = f' class="{lead[3]}"' if lead[3] != "both" else ""
        out += [f'<text{"" if n else cls} x="{x:.0f}" y="{top + 14 * n:.0f}" text-anchor="{anchor}" font-size="{12 if n else 13}" '
                f'fill="currentColor" opacity="{.7 if n else 1}">{esc(t)}</text>' for n, t in enumerate(lines)]
    return "".join(out)


def map_svg(an, rows, names, units, home, aim):
    """The stations on a map centred on yours, or '' when there is no place to centre it on or no station to show."""
    stations = _stations(an)
    if not home or not stations:
        return "", {}
    k = KM_PER_MILE if units == "mi" else 1
    reach = map_reach([s[1] / k for s in stations])
    near, far = [s for s in stations if s[1] / k <= reach], [s for s in stations if s[1] / k > reach]
    parts = shaded(rows, aim, an["shared"])
    r = SIZE
    out = [f'<image href="{_land(round(float(home[0]), 2), round(float(home[1]), 2), reach * k)}" x="{-r}" y="{-r}" width="{2 * r}" height="{2 * r}"/>']
    out += [f'<path d="{_wedge_path(lo, hi)}" fill="{ON_MAP[side]}" opacity=".26"/>' for _, side, lo, hi, _ in parts]
    out += [f'<circle r="{r * f:.0f}" fill="none" stroke="#fff" stroke-opacity="{.35 if f == 1 else .13}"/>' for f in (.25, .5, .75, 1)]
    if aim:
        x, y = _at(r, aim[2])
        if aim[1] == BEAM:
            out.append(f'<line x1="0" y1="0" x2="{x * .9:.1f}" y2="{y * .9:.1f}" stroke="#fff" stroke-opacity=".75" stroke-width="2"/>'
                       f'<path d="M-6 0L0 -12L6 0Z" transform="rotate({aim[2]:.1f}) translate(0 {-r * .9:.1f})" fill="#fff" fill-opacity=".85"/>')
        else:
            out.append(f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{-x:.1f}" y2="{-y:.1f}" stroke="#fff" stroke-opacity=".6" stroke-width="1.6" stroke-dasharray="7 6"/>')
    label = lambda s, what: f"<title>{esc(s[0])} · {s[1] / k:,.0f} {units} · {esc(what)}</title>"  # noqa: E731
    place = lambda s: _at(r * s[1] / k / reach, s[2])  # noqa: E731
    small = [s for s in near if s[3] == "both" and s[4] is None]
    compared = sorted((s for s in near if s[4] is not None), key=lambda s: abs(s[4]))
    alone = [s for s in near if s[3] != "both"]
    for s in small:
        x, y = place(s)
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="#9aa1ad" opacity=".6">{label(s, "heard both, not compared")}</circle>')
    for s in compared:
        x, y = place(s)
        even = abs(s[4]) < 0.5
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{3 + min(abs(s[4]), 12) * .42:.1f}" fill="{"#aab0bb" if even else ON_MAP[_side(s[4])]}" '
                   f'fill-opacity=".9" stroke="#0b1119" stroke-width=".8">{label(s, "even" if even else names[_side(s[4])] + " " + _db(s[4]))}</circle>')
    for s in alone:
        x, y = place(s)
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="none" stroke="{RING[s[3]]}" stroke-width="2">{label(s, "heard only " + names[s[3]])}</circle>')
    out.append('<circle r="5" fill="#fff" stroke="#0b1119" stroke-width="1.5"/>')
    out.append(f'<text y="{-r + 15}" text-anchor="middle" font-size="12" fill="#fff" opacity=".7">N</text>'
               f'<text y="{r - 8}" text-anchor="middle" font-size="12" fill="#fff" opacity=".7">{reach:,} {units}</text>')
    corner, taken = _corner_labels(parts, aim, names)
    out += [_rim(far, names, k, units, taken), corner]
    svg = (f'<svg viewBox="-300 -268 600 516" role="img" aria-label="Map of the {len(stations):,} stations that heard you, coloured by the louder side">'
           + "".join(out) + "</svg>")
    return svg, {"reach": reach, "far": bool(far), "shaded": bool(parts), "alone": bool(alone), "small": bool(small)}


def dial_svg(mean, lo, hi, names):
    """How much louder: the needle at the average, the bright band across the 95 % range, A's side to the left."""
    v, low, high = -mean, -hi, -lo                       # B's side to the right
    has = not (math.isnan(low) or math.isnan(high))
    top = max([abs(v)] + ([abs(low), abs(high)] if has else []))
    scale = next((s for s in (8, 12, 20, 30) if top <= s), 40)
    turn = lambda x: max(-1, min(1, x / scale)) * 86  # noqa: E731
    sure = has and (low > 0 or high < 0)
    color = f"var(--{'b' if v > 0 else 'a'})" if sure else "#c3c8d1"
    x, y = _at(74, turn(v))
    band = (f'<path d="{_arc(turn(low), max(turn(high), turn(low) + 1), 92)}" fill="none" stroke="{color}" stroke-width="16"/>') if has else ""
    return (f'<svg viewBox="-136 -122 272 146" role="img" aria-label="Dial: {esc(names[_side(mean)])} {_db(mean)}">'
            f'<path d="{_arc(-86, -1, 92)}" fill="none" stroke="var(--a)" stroke-opacity=".32" stroke-width="16"/>'
            f'<path d="{_arc(1, 86, 92)}" fill="none" stroke="var(--b)" stroke-opacity=".32" stroke-width="16"/>{band}'
            f'<line x1="0" y1="0" x2="{x:.1f}" y2="{y:.1f}" stroke="currentColor" stroke-width="4" stroke-linecap="round"/><circle r="7" fill="currentColor"/>'
            f'<text class="A" x="-134" y="18" font-size="16" fill="currentColor">{esc(_short(names["A"], 14))}</text>'
            f'<text class="B" x="134" y="18" text-anchor="end" font-size="16" fill="currentColor">{esc(_short(names["B"], 14))}</text>'
            '<text y="-105" text-anchor="middle" font-size="16" fill="currentColor" opacity=".7">even</text></svg>')


def dots_svg(only_a, both, only_b):
    """One dot per station: only A (blue), both (grey), only B (orange). (drawing, stations per dot)"""
    total = only_a + both + only_b
    each = max(1, math.ceil(total / MAX_DOTS))
    count = lambda n: max(1, round(n / each)) if n else 0  # noqa: E731
    a, m, b = count(only_a), count(both), count(only_b)
    fills = ["var(--a)"] * a + ["#7a8190"] * m + ["var(--b)"] * b
    cols = 20
    marks = "".join(f'<circle cx="{5 + 10 * (i % cols)}" cy="{5 + 10 * (i // cols)}" r="3.6" fill="{c}"/>' for i, c in enumerate(fills))
    return (f'<svg viewBox="0 0 {10 * cols} {10 * math.ceil(len(fills) / cols)}" role="img" '
            f'aria-label="{only_a:,} stations heard only A, {both:,} both, {only_b:,} only B">{marks}</svg>'), each


def pairs_svg(deltas):
    """A bar for each pair of transmissions: up and orange when B was louder in it, down and blue when A was."""
    n = len(deltas)
    top = max([abs(d) for d in deltas] + [4])
    ups, downs = any(d < 0 for d in deltas), any(d > 0 for d in deltas)
    write = n <= 6
    tall = 26 if ups and downs else 48
    pad = 15 if write else 4
    zero = (pad + tall if ups else 2)
    step = 200 / max(n, 4)
    wide = min(32, step * .68)
    out = []
    for i, d in enumerate(deltas):
        h, x = max(1.0, abs(d) / top * tall), step * (i + .5)
        y = zero - h if d < 0 else zero
        out.append(f'<rect x="{x - wide / 2:.1f}" y="{y:.1f}" width="{wide:.1f}" height="{h:.1f}" rx="2" fill="var(--{"b" if d < 0 else "a"})"><title>pair {i + 1} · {_db(d)}</title></rect>')
        if write:
            out.append(f'<text x="{x:.1f}" y="{y - 4 if d < 0 else y + h + 13:.1f}" text-anchor="middle" font-size="12" fill="currentColor">{abs(d):.1f}</text>')
    high = zero + (tall + pad if downs else 3)
    return (f'<svg viewBox="0 0 200 {high:.0f}" role="img" aria-label="{n} pairs of transmissions, each with the louder side">{"".join(out)}'
            f'<line x1="0" x2="200" y1="{zero}" y2="{zero}" stroke="currentColor" stroke-opacity=".5"/></svg>')


def _power(delta):
    times = 10 ** (abs(delta) / 10)
    return f"like {times:.1f}× the power" if times < 9.95 else f"like {times:,.0f}× the power"


def picture_summary_html(an, q, names, units, home=None, aim=None, rounds=None):
    """The whole card. `q` is `quick_look()`'s answer for the same test, so the two never disagree."""
    s, r = an["strength"], an["reach"]
    win = q["winner"]
    top = (f'<div class="ps-top"><div class="ps-ans {win or ""}">{"✔" if win else "≈"} {esc(q["text"])}</div>'
           + (f'<div class="ps-dim">{esc(q["sub"])}</div>' if q["sub"] else "") + "</div>")
    svg, has = map_svg(an, q["rows"], names, units, home, aim)
    a, b = esc(_short(names["A"], 16)), esc(_short(names["B"], 16))
    left = ""
    if svg:
        key = [f'<span><i style="background:{ON_MAP["A"]}"></i>{a} louder</span>', f'<span><i style="background:{ON_MAP["B"]}"></i>{b} louder</span>']
        if has["alone"]:
            key.append('<span><i style="border:2px solid currentColor"></i>heard only one</span>')
        if has["far"]:
            key.append(f"<span>▲ beyond {has['reach']:,} {units}</span>")
        if has["shaded"]:
            key.append("<span>shaded = sure</span>")
        if aim:
            key.append(f"<span>{'arrow = beam' if aim[1] == BEAM else '- - wire'}</span>")
        left = f'<div>{svg}<div class="ps-key">{"".join(key)}</div></div>'
    side = []
    if s["n"] and not math.isnan(s["mean"]):
        lead = _side(s["mean"])
        sure = not math.isnan(s["lo"]) and (s["lo"] > 0 or s["hi"] < 0)
        side.append((dial_svg(s["mean"], s["lo"], s["hi"], names), "How much louder",
                     f'<span class="{lead if sure else ""}">{esc(_short(names[lead], 16))} {_db(s["mean"])}</span>' if abs(s["mean"]) >= 0.05 else "±0 dB",
                     _power(s["mean"]) if sure else "could be even"))
    if r["only_a"] + r["both"] + r["only_b"]:
        dots, each = dots_svg(r["only_a"], r["both"], r["only_b"])
        side.append((dots, "Who heard you", f"{r['both']:,} both",
                     f'<span class="A">{r["only_a"]:,} only {a}</span><br><span class="B">{r["only_b"]:,} only {b}</span>'
                     + (f"<br>1 dot = {each} stations" if each > 1 else "")))
    each_round = [float(d) for d in rounds["delta"] if not math.isnan(d)] if rounds is not None and len(rounds) else []
    if len(each_round) >= 3:                             # fewer say nothing about how steady it was
        ahead_a, ahead_b = sum(d > 0 for d in each_round), sum(d < 0 for d in each_round)
        lead = "A" if ahead_a > ahead_b else "B"
        split = ahead_a == ahead_b
        tint = lead if win == lead else ""
        side.append((pairs_svg(each_round), "Same each time?",
                     f'<span class="{tint}">{max(ahead_a, ahead_b)} of {len(each_round)}</span>',
                     "split evenly" if split else f"{esc(_short(names[lead], 16))} ahead"))
    right = "".join(f'<div class="ps-row"><div>{pic}</div><div><div class="ps-h">{title}</div><div class="ps-big">{big}</div>'
                    f'<div class="ps-s">{small}</div></div></div>' for pic, title, big, small in side)
    right = f"<div>{right}</div>" if right else ""
    return f'<div class="ps">{top}<div class="ps-grid{"" if left and right else " one"}">{left}{right}</div></div>'


def picture_help(an, units, aim=None, rounds=None):
    """What the pictures mean, in short lines (markdown), for the fold under the card."""
    s, r = an["strength"], an["reach"]
    lines = ["**The map** · a dot = a station that heard both, in the louder side's colour. Bigger = bigger difference. Shaded = sure, and the "
             "stations there agree. Point at a dot for its name.",
             "**▲ at the map's edge** · a station farther away, in its true direction: the short way round the globe. So Australia can be west or northwest."]
    if s["n"] and not math.isnan(s["mean"]):
        lines.append(f"**How much louder** · needle = average of the {s['n']:,} stations compared, bright band = 95% range. Band clear of *even* → sure.")
    lines.append(f"**Who heard you** · A {r['a']:,}, B {r['b']:,}. Grey = heard both.")
    if rounds is not None and len(rounds) >= 3:
        lines.append("**Same each time?** · a bar = one pair (one A transmission and the B next to it). Same way, same height → steady. Jumping → fading.")
    lines.append("**Quick look** · bar = average, line = 95% range, ✓ = sure, grey = not sure.")
    return "\n\n".join(lines)
