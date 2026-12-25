"""Makes `examples/worst_storms.json.gz`: the geomagnetic storms of this solar cycle that reached G4 (Kp 8) or worse, each with its week of Kp, solar flux and flares and what NASA's
DONKI links to it, so the Band conditions page shows them at once. The Kp and flux come from space_weather.history, the flares NOAA's (through NASA's HEK), the links NASA's.

    python build_storms.py

Run it again when a new G4 storm has passed. It needs the internet, and the app's own NASA key for more than a few storms. A storm that could not be read whole stops it, and the
old file stays as it was."""
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pandas as pd

import donki
import frozen_data
import log_space as ls
import log_story
import space_weather as sw
import sun_week

CYCLE_START = "2019-12-01"          # solar cycle 25 began in December 2019 (NOAA and NASA)
WORST = 8.0                         # Kp 8 is G4


def one(storm):
    """The saved record of one storm: the seven days from four before its peak, or from the day the first linked eruption left when that keeps the whole storm in."""
    first = storm["peak_time"].floor("D") - timedelta(days=4)
    found = donki.events(first, first + timedelta(days=sun_week.DAYS))
    if not found or not found["complete"] or found["shocks"] is None:
        raise SystemExit(f"NASA could not be read for {storm['start']}: nothing saved")
    linked = log_story.attach_causes([dict(storm)], found)[0]
    ids = {c["id"] for c in linked["cmes"]}
    left = min((c["start"].floor("D") for c in linked["cmes"]), default=first)
    if left < first and storm["end"] <= left + timedelta(days=sun_week.DAYS):
        first = left
    end = first + timedelta(days=sun_week.DAYS)
    history = sw.history(first, end - timedelta(minutes=1), 40)
    if not history["kp"] or not history["flux"] or history["flares"] is None:
        raise SystemExit(f"The readings could not be read for {storm['start']}: nothing saved")
    begins = {t: {"begin": (history["flare_details"].get(t) or {}).get("begin")} for t, _ in history["flares"]}
    found = {"storms": [linked["donki"]] if linked["donki"] else [], "cmes": [c for c in found["cmes"] if c["id"] in ids], "shocks": found["shocks"],
             "storms_ok": True, "cmes_ok": True, "complete": True}
    day = storm["start"]
    return {"label": f"{day.day} {day:%b %Y} · Kp {ls.kp_text(storm['peak_kp'])}", "start": storm["start"], "peak_kp": storm["peak_kp"], "from": first,
            "history": {"kp": history["kp"], "flux": history["flux"], "source": history["source"], "flares": history["flares"], "flare_details": begins}, "found": found}


def main():
    now = pd.Timestamp.now("UTC").tz_localize(None)
    kp = [(t, v) for t, v in sw._gfz("Kp", pd.Timestamp(CYCLE_START), now, 60) if v >= 0]
    worst = [s for s in log_story.kp_storms(kp) if s["peak_kp"] >= WORST and s["end"] < now - timedelta(days=2)]
    with ThreadPoolExecutor(3) as pool:
        saved = list(pool.map(one, worst))
    saved.sort(key=lambda s: (-round(s["peak_kp"], 1), -s["start"].value))
    with gzip.GzipFile(sun_week.STORMS_FILE, "wb", mtime=0) as f:
        f.write(json.dumps(frozen_data._enc(saved), separators=(",", ":")).encode("utf-8"))
    for s in saved:
        print(s["label"], "·", len(s["found"]["cmes"]), "CMEs")


if __name__ == "__main__":
    main()
