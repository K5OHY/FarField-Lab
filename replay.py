"""The replay map: your spots played back through the day, so you can watch the bands open and close.

Time runs smoothly, a minute at a time. Each spot's path flies out from your station to the skimmer at the minute it was heard, its dot pops in, and it
fades out over FADE_MIN minutes. Skimmers that heard you earlier stay as faint dots, so the day's coverage builds up. The night side of the earth is
shaded and moves with the clock, its edge being the grey line; it is worked out from where the sun is (astronomy, not a propagation model). The map is
dark by default so the band colours glow. Everything is drawn in the page on one canvas, so playing it never redraws the Streamlit page, and a saved copy
plays too. All times are UTC.
"""
import json

import folium
import pandas as pd

from compare_stats import locate as skimmer_location
from maps import base_map, great_circle
from ui_common import BAND_COLORS, RBN_SNR_SCALE, TILE_STYLES, _ESRI_ATTR, esc, snr_color, snr_radius

STEP_MIN = 15      # the bars under the slider: spots per this many minutes
FADE_MIN = 30      # a path fades out over this many minutes after its spot


def _lightness(hex_colour):
    """CIE L* (0 black to 100 white) of a colour like '#800080'."""
    def linear(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    y = 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
    return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


def glow_colour(hex_colour):
    """The band colour as drawn on the dark map: a dark one (80m's dark green, 15m's grey, 17m's blue, 20m's purple) is lightened halfway to
    white so it shows; a bright one is kept."""
    if _lightness(hex_colour) >= 45:
        return hex_colour
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(c + (255 - c) * 0.5):02x}" for c in (r, g, b))


def replay_frames(spots, skimmers, home, step_min=STEP_MIN):
    """What the replay plays, as plain data. `start` is the first spot's minute (UTC) and `minutes` how many minutes the replay runs. `calls`
    and `paths` are the located skimmers and their great-circle paths from home. The events are four lists of the same length, in time order:
    `T` (minutes after the start), `P` (the skimmer's index), `B` (the band's index in `bands`) and `S` (the best SNR, whole dB), one per skimmer,
    band and minute, and `A`, the minute its path arrived: a skimmer that keeps hearing you on a band keeps one path, which flies out at its
    first spot and is only drawn afresh after a gap longer than FADE_MIN minutes. `counts` is the spots in each `step_min` minutes, for the bars
    under the slider. Spots of a skimmer with no known place are counted but not drawn. None when there are no spots."""
    if spots is None or spots.empty:
        return None
    t = pd.to_datetime(spots["time"]).dt.floor("min")
    start = t.min()
    minute = ((t - start).dt.total_seconds() // 60).astype(int)
    total = int(minute.max()) + 1
    steps = -(-total // step_min)
    counts = (minute // step_min).value_counts().reindex(range(steps), fill_value=0).astype(int).tolist()

    calls, paths, where, bands = [], [], {}, []
    T, P, B, S = [], [], [], []
    best = spots.assign(_m=minute).groupby(["_m", "spotter", "band"], sort=True)["snr"].max()
    for (m, spotter, band), snr in best.items():
        if pd.isna(snr):
            continue
        if spotter not in where:
            loc = skimmer_location(spotter, skimmers)
            where[spotter] = None if loc is None else len(calls)
            if loc is not None:
                calls.append(spotter)
                paths.append([[round(float(a), 3), round(float(b), 3)] for a, b in great_circle(home, loc, num_points=28)])
        if where[spotter] is None:
            continue
        if band not in bands:
            bands.append(band)
        T.append(int(m))
        P.append(where[spotter])
        B.append(bands.index(band))
        S.append(int(round(float(snr))))
    ev = pd.DataFrame({"T": T, "P": P, "B": B})
    gap = ev.groupby(["P", "B"])["T"].diff()
    ev["A"] = ev["T"].where(gap.isna() | (gap > FADE_MIN))
    A = ev.groupby(["P", "B"])["A"].ffill().astype(int).tolist() if len(ev) else []
    return {"start": start.strftime("%Y-%m-%d %H:%M"), "minutes": total, "counts": counts, "calls": calls, "paths": paths, "bands": bands,
            "T": T, "P": P, "B": B, "S": S, "A": A}


def build_replay(spots, skimmers, home, home_label, callsign, tiles, scale=RBN_SNR_SCALE, noun="skimmer"):
    """The replay as a folium map (see the module's note), or None when there are no spots to play. It opens on the dark map; `tiles`, the map
    style chosen for the page, is offered beside it in the map's layer menu."""
    frames = replay_frames(spots, skimmers, home)
    if frames is None:
        return None
    m = base_map(home, "Dark")
    if tiles != "Dark":
        base = TILE_STYLES[tiles][0]
        folium.TileLayer(base, attr=None if base == "OpenStreetMap" else _ESRI_ATTR, name=tiles, max_zoom=16, show=False).add_to(m)
    folium.LayerControl(collapsed=True, position="bottomleft").add_to(m)          # the player is across the top
    folium.Marker(home, icon=folium.Icon(icon="star", color="red"), tooltip=f"{esc(callsign)} ({esc(home_label)})").add_to(m)
    ends = [p[-1] for p in frames["paths"]]
    if ends:
        m.fit_bounds([home] + ends, padding=(30, 30))        # the page frames it again under the player once it knows the player's height

    order = sorted(range(len(frames["bands"])), key=lambda i: list(BAND_COLORS).index(frames["bands"][i]) if frames["bands"][i] in BAND_COLORS else 99)
    colours = [glow_colour(BAND_COLORS.get(b, "#3388ff")) for b in frames["bands"]]
    lo, hi = (min(frames["S"]), max(frames["S"])) if frames["S"] else (0, 0)
    dots = [[snr_color(s, scale), round(snr_radius(s, scale), 1)] for s in range(lo, hi + 1)]       # the main map's SNR colours and sizes
    end = pd.Timestamp(frames["start"]) + pd.Timedelta(minutes=frames["minutes"] - 1)
    data = {**frames, "fit": [list(home)] + ends, "colours": colours, "dots": dots, "snrLow": lo, "stepMin": STEP_MIN, "fadeMin": FADE_MIN,
            "oneDay": frames["start"][:10] == f"{end:%Y-%m-%d}", "noun": noun}

    key = "".join(f'<span style="white-space:nowrap;margin-right:9px"><span style="display:inline-block;width:14px;height:3px;'
                  f'background:{colours[i]};vertical-align:middle;border-radius:2px;margin-right:4px;box-shadow:0 0 4px {colours[i]}"></span>'
                  f'{esc(frames["bands"][i])}</span>' for i in order)
    panel = f"""
    <style>.leaflet-container {{ background: #1c1f26; }}</style>
    <div id="replay-panel" style="position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:9999;width:min(94vw,560px);
      background:rgba(17,20,28,.86);padding:8px 10px 6px;border-radius:10px;box-shadow:0 2px 10px rgba(0,0,0,.5);
      font:13px/1.4 system-ui,sans-serif;color:#e8eaf0">
      <div style="display:flex;align-items:center;gap:8px">
        <button id="replay-play" title="Play or pause" style="width:36px;height:30px;font-size:14px;border:1px solid #556;border-radius:6px;
          background:#262b38;color:#fff;cursor:pointer">&#9654;</button>
        <div style="flex:1;min-width:60px">
          <input id="replay-slider" type="range" min="0" max="{frames['minutes'] - 1}" value="0" step="1" style="width:100%;margin:0;accent-color:#e11d48">
          <div id="replay-strip" style="position:relative;display:flex;align-items:flex-end;height:16px;gap:1px;margin-top:2px"></div>
        </div>
        <select id="replay-speed" title="Speed" style="border:1px solid #556;border-radius:6px;padding:3px;background:#262b38;color:#fff">
          <option value="10">1&times;</option><option value="20" selected>2&times;</option><option value="40">4&times;</option>
        </select>
      </div>
      <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:3px">
        <b id="replay-clock" style="font-size:15px;letter-spacing:.3px"></b><span id="replay-count" style="opacity:.8"></span>
      </div>
      <div style="margin-top:3px;font-size:12px">{key}</div>
      <div style="margin-top:2px;font-size:11px;opacity:.7">Shaded: night, its edge the grey line &middot; &#9728; sun overhead &middot; paths fade over {FADE_MIN} min</div>
    </div>"""
    m.get_root().html.add_child(folium.Element(panel))
    m.get_root().script.add_child(folium.Element(_SCRIPT.replace("__MAP__", m.get_name()).replace("__DATA__", json.dumps(data, separators=(",", ":")))))
    return m


# The player. One canvas over the map is cleared and drawn again on every frame: the night side and the sun, a faint dot for every skimmer heard so
# far, then a path for each skimmer and band heard in the last FADE_MIN minutes, faded by the age of its newest spot. A path grows out from home over
# GROW_S seconds when it arrives, and its dot pops in. Paths whose newest spot is a few minutes old get a soft glow, drawn in one stroke per band: a
# glow on every path took about a second a frame on a contest day. The canvas sits under the map's markers (the home star stays on top) and over the
# tiles. The clock follows real time even when frames come slowly, so the day plays at the chosen speed on any computer.
_SCRIPT = """
window.addEventListener('load', function () {
  var map = __MAP__, D = __DATA__, el = map.getContainer();
  var GROW_S = 0.6, POP_S = 0.35, FADE = D.fadeMin, GLOW = 4;
  var cv = document.createElement('canvas');
  cv.style.cssText = 'position:absolute;left:0;top:0;pointer-events:none;z-index:450';
  el.appendChild(cv);
  var ctx = cv.getContext('2d'), W = 0, H = 0, proj = {};
  var slider = document.getElementById('replay-slider'), play = document.getElementById('replay-play');
  var speed = document.getElementById('replay-speed'), clock = document.getElementById('replay-clock');
  var count = document.getElementById('replay-count'), strip = document.getElementById('replay-strip');
  var start = Date.parse(D.start.replace(' ', 'T') + ':00Z'), now = 0, playing = false, last = 0;
  var MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  var first = {};
  D.T.forEach(function (t, i) { if (!(D.P[i] in first)) first[D.P[i]] = t; });

  function rate() { return +speed.value; }                       // minutes of the day per second
  function pts(p) {
    if (!proj[p]) proj[p] = D.paths[p].map(function (ll) { return map.latLngToContainerPoint(ll); });
    return proj[p];
  }
  function lower(t) { var a = 0, b = D.T.length; while (a < b) { var c = (a + b) >> 1; if (D.T[c] < t) a = c + 1; else b = c; } return a; }
  function two(n) { return ('0' + n).slice(-2); }
  function stamp(minutes) {
    var d = new Date(start + Math.floor(minutes) * 60000);
    return (D.oneDay ? '' : d.getUTCDate() + ' ' + MONTHS[d.getUTCMonth()] + ' ') + two(d.getUTCHours()) + ':' + two(d.getUTCMinutes()) + ' UTC';
  }

  // Where the sun is overhead at a moment (low-precision solar position, good to a fraction of a degree).
  function sun(ms) {
    var n = ms / 86400000 + 2440587.5 - 2451545.0, r = Math.PI / 180;
    var L = 280.460 + 0.9856474 * n, g = (357.528 + 0.9856003 * n) * r;
    var lam = (L + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * r, eps = (23.439 - 0.0000004 * n) * r;
    var dec = Math.asin(Math.sin(eps) * Math.sin(lam)), ra = Math.atan2(Math.cos(eps) * Math.sin(lam), Math.cos(lam)) / r;
    var gmst = 280.46061837 + 360.98564736629 * n;
    var lon = ((ra - gmst) % 360 + 540) % 360 - 180;
    return {lat: dec / r, lon: lon, dec: dec};
  }
  function night() {
    var s = sun(start + now * 60000), dec = Math.abs(s.dec) < 0.002 ? 0.002 * (s.dec < 0 ? -1 : 1) : s.dec, r = Math.PI / 180;
    var edge = [];
    for (var x = -540; x <= 540; x += 3) {
      var lat = Math.atan(-Math.cos((x - s.lon) * r) / Math.tan(dec)) / r;
      edge.push(map.latLngToContainerPoint([Math.max(-85, Math.min(85, lat)), x]));
    }
    function side(pole, colour) {                                 // the area between the grey line and one pole
      ctx.beginPath();
      edge.forEach(function (p, i) { if (i) ctx.lineTo(p.x, p.y); else ctx.moveTo(p.x, p.y); });
      var a = map.latLngToContainerPoint([pole, 540]), b = map.latLngToContainerPoint([pole, -540]);
      ctx.lineTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.closePath();
      ctx.fillStyle = colour; ctx.fill();
    }
    side(dec > 0 ? -85 : 85, 'rgba(0,0,0,0.50)');                // night, darker
    side(dec > 0 ? 85 : -85, 'rgba(255,214,140,0.15)');           // day, a little warmer
    ctx.beginPath();
    edge.forEach(function (p, i) { if (i) ctx.lineTo(p.x, p.y); else ctx.moveTo(p.x, p.y); });
    ctx.strokeStyle = 'rgba(255,196,90,0.55)'; ctx.lineWidth = 1.5; ctx.stroke();
    [-360, 0, 360].forEach(function (k) {
      var c = map.latLngToContainerPoint([s.lat, s.lon + k]);
      ctx.beginPath(); ctx.arc(c.x, c.y, 11, 0, 7); ctx.fillStyle = 'rgba(255,210,60,0.25)'; ctx.fill();
      ctx.beginPath(); ctx.arc(c.x, c.y, 5, 0, 7); ctx.fillStyle = '#ffd23c'; ctx.fill();
    });
  }
  function ease(x) { return 1 - Math.pow(1 - x, 3); }
  function draw() {
    ctx.clearRect(0, 0, W, H);
    night();
    ctx.fillStyle = 'rgba(255,255,255,0.35)';
    Object.keys(first).forEach(function (p) {
      if (first[p] > now) return;
      var q = pts(p), e = q[q.length - 1];
      ctx.beginPath(); ctx.arc(e.x, e.y, 2.2, 0, 7); ctx.fill();
    });
    var grow = rate() * GROW_S, pop = rate() * POP_S;          // in minutes of the day
    var lo = lower(now - FADE), hi = lower(Math.floor(now) + 1), seen = {}, newest = [], heard = {}, n = 0;
    for (var i = hi - 1; i >= lo; i--) {                         // newest first: each skimmer and band once, at its newest spot
      var key = D.P[i] * 64 + D.B[i];
      if (key in seen) continue;
      seen[key] = 1; newest.push(i);
      if (!heard[D.P[i]]) { heard[D.P[i]] = 1; n++; }
    }
    function trace(i, g) {
      var q = pts(D.P[i]), k = Math.max(1, Math.floor(g * (q.length - 1)));
      ctx.moveTo(q[0].x, q[0].y);
      for (var j = 1; j <= k; j++) ctx.lineTo(q[j].x, q[j].y);
    }
    function grown(i) { return playing ? ease(Math.min(1, (now - D.A[i]) / grow)) : 1; }
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    var glow = {};
    newest.forEach(function (i) { if (now - D.T[i] < GLOW) (glow[D.B[i]] = glow[D.B[i]] || []).push(i); });
    ctx.lineWidth = 5; ctx.globalAlpha = 0.22;
    Object.keys(glow).forEach(function (b) {
      ctx.beginPath(); glow[b].forEach(function (i) { trace(i, grown(i)); });
      ctx.strokeStyle = D.colours[b]; ctx.stroke();
    });
    ctx.lineWidth = 1.8;
    for (var m = newest.length - 1; m >= 0; m--) {               // oldest first, so the newest paths are drawn on top
      var i = newest[m], alpha = Math.max(0, 1 - (now - D.T[i]) / FADE), g = grown(i);
      ctx.beginPath(); trace(i, g);
      ctx.strokeStyle = D.colours[D.B[i]]; ctx.globalAlpha = alpha; ctx.stroke();
      if (g >= 1) {
        var dot = D.dots[D.S[i] - D.snrLow], burst = playing ? Math.max(0, 1 - (now - D.A[i] - grow) / pop) : 0, q = pts(D.P[i]), e = q[q.length - 1];
        ctx.beginPath(); ctx.arc(e.x, e.y, dot[1] * (1 + 0.9 * burst), 0, 7);
        ctx.fillStyle = dot[0]; ctx.globalAlpha = alpha * 0.75; ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
    clock.textContent = stamp(now);
    count.textContent = n ? n + ' ' + D.noun + (n === 1 ? '' : 's') + ' in the last ' + FADE + ' min' : 'no spots in the last ' + FADE + ' min';
    slider.value = Math.floor(now);
    cursor.style.left = (100 * now / Math.max(1, D.minutes)) + '%';
  }

  var most = Math.max.apply(null, D.counts.concat([1]));
  D.counts.forEach(function (c, i) {
    var bar = document.createElement('div');
    bar.style.cssText = 'flex:1;cursor:pointer;background:' + (c ? '#8b93a7' : 'rgba(255,255,255,.06)') + ';height:' + (c ? Math.max(2, 16 * c / most) : 2) + 'px';
    bar.title = stamp(i * D.stepMin) + ': ' + c + ' spot' + (c === 1 ? '' : 's');
    bar.onclick = function () { stop(); now = i * D.stepMin; draw(); };
    strip.appendChild(bar);
  });
  var cursor = document.createElement('div');
  cursor.style.cssText = 'position:absolute;top:-2px;bottom:-2px;width:2px;background:#e11d48;pointer-events:none';
  strip.appendChild(cursor);

  function frame(t) {
    if (!playing) return;
    var dt = last ? (t - last) / 1000 : 0; last = t;
    now += rate() * Math.min(dt, 1);
    if (now >= D.minutes - 1) { now = D.minutes - 1; draw(); stop(); return; }
    draw();
    requestAnimationFrame(frame);
  }
  function stop() { playing = false; play.innerHTML = '&#9654;'; draw(); }
  function startPlaying() {
    if (now >= D.minutes - 1) now = 0;
    playing = true; last = 0; play.innerHTML = '&#10074;&#10074;';
    requestAnimationFrame(frame);
  }
  // The player covers the top of the map: the paths are framed below it, and on a narrow screen, where it also covers the zoom buttons, those move
  // down under it. Done when the map first has a size (a map in a hidden tab has none until it is shown) and when the width changes.
  var panel = document.getElementById('replay-panel'), zoomBox = el.querySelector('.leaflet-top.leaflet-left'), framedWidth = 0;
  function layout() {
    if (!W || W === framedWidth) return;
    framedWidth = W;
    var below = panel.getBoundingClientRect().bottom - el.getBoundingClientRect().top + 12;
    if (zoomBox) zoomBox.style.top = panel.getBoundingClientRect().left < 60 ? below + 'px' : '';
    if (D.fit.length > 1) map.fitBounds(D.fit, {paddingTopLeft: [24, below], paddingBottomRight: [24, 24]});
  }
  function resize() {
    var dpr = window.devicePixelRatio || 1;
    W = el.clientWidth; H = el.clientHeight;
    map.invalidateSize(); layout();
    cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + 'px'; cv.style.height = H + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    proj = {}; draw();
  }
  play.onclick = function () { playing ? stop() : startPlaying(); };
  slider.oninput = function () { playing = false; play.innerHTML = '&#9654;'; now = +slider.value; draw(); };
  map.on('move zoom viewreset', function () { proj = {}; if (!playing) draw(); });
  new ResizeObserver(resize).observe(el);
  resize();
});
"""
