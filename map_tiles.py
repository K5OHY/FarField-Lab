"""The close-up map under the share picture, from the same Esri tiles the share video draws (share_video.py): the dark grey land, the shape of the land
and the town names. Only the area's tile numbers are sent to Esri, never a callsign or anything from the log. A tile that does not arrive is left dark,
and when too few arrive the picture falls back to its own world map (share_card._world_image), so the picture is always made."""
import io
import math
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import requests
from PIL import Image

ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/"
BASE = ESRI + "Canvas/World_Dark_Gray_Base/MapServer/tile/"
HILL = ESRI + "Elevation/World_Hillshade_Dark/MapServer/tile/"
LABELS = ESRI + "Canvas/World_Dark_Gray_Reference/MapServer/tile/"
CREDIT = "map tiles © Esri"
MAX_ZOOM = 13
MAX_TILES = 80              # tiles per layer: a picture never asks for more than this (it is about 40 at the usual sizes)
HEADERS = {"User-Agent": "FarField-Lab share picture"}
HILL_TINT = np.array([0.62, 0.82, 0.95])     # the blue-grey the video gives the slopes
RELIEF = 2.2                                 # how strongly the shape of the land shows


def _x(lon, z):
    return (np.asarray(lon, dtype=float) + 180.0) / 360.0 * (2 ** z) * 256


def _y(lat, z):
    r = np.radians(np.clip(np.asarray(lat, dtype=float), -85.05, 85.05))
    return (1 - np.log(np.tan(r) + 1 / np.cos(r)) / math.pi) / 2 * (2 ** z) * 256


def zoom_for(west, east, width_px):
    """The tile zoom whose pixels are about as fine as the picture's, for a map `width_px` pixels across from `west` to `east`."""
    per_degree = width_px / max(east - west, 1e-6)
    return int(max(1, min(MAX_ZOOM, math.floor(math.log2(per_degree * 360 / 256)))))


def _fetch(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=(4, 8))
        if r.status_code == 200:
            img = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGBA"), dtype=float) / 255
            return img if img.shape[:2] == (256, 256) else None
    except Exception:
        pass
    return None


def layer(src, z, west, east, south, north, width, height):
    """One tile layer over the box, as an RGBA array (height, width, 4) in equal steps of longitude and latitude (as the picture's map is drawn), and
    the share of its tiles that arrived (0 to 1)."""
    n = 2 ** z
    tx0, tx1 = int(_x(west, z) // 256), int(_x(east, z) // 256)
    ty0, ty1 = max(0, int(_y(north, z) // 256)), min(n - 1, int(_y(south, z) // 256))
    jobs = [(tx, ty) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]
    if not jobs or len(jobs) > MAX_TILES:
        return np.zeros((height, width, 4)), 0.0
    with ThreadPoolExecutor(max_workers=8) as pool:
        got = list(pool.map(lambda t: _fetch(f"{src}{z}/{t[1]}/{t[0] % n}"), jobs))
    mosaic = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256, 4))
    for (tx, ty), img in zip(jobs, got):
        if img is not None:
            mosaic[(ty - ty0) * 256:(ty - ty0 + 1) * 256, (tx - tx0) * 256:(tx - tx0 + 1) * 256] = img
    lons = west + (np.arange(width) + 0.5) * (east - west) / width
    lats = north - (np.arange(height) + 0.5) * (north - south) / height
    px = np.clip(_x(lons, z) - tx0 * 256 - 0.5, 0, mosaic.shape[1] - 1.001)
    py = np.clip(_y(lats, z) - ty0 * 256 - 0.5, 0, mosaic.shape[0] - 1.001)
    x0, y0 = px.astype(int), py.astype(int)
    fx, fy = (px - x0)[None, :, None], (py - y0)[:, None, None]
    top = mosaic[y0][:, x0] * (1 - fx) + mosaic[y0][:, x0 + 1] * fx                # bilinear: smooth when a tile is drawn a little larger than it is
    bottom = mosaic[y0 + 1][:, x0] * (1 - fx) + mosaic[y0 + 1][:, x0 + 1] * fx
    return top * (1 - fy) + bottom * fy, sum(g is not None for g in got) / len(got)


@lru_cache(maxsize=6)
def close_map(west, east, south, north, width, height):
    """The close-up map as two 8-bit pictures (height, width): the land (RGB), dark grey with its shape shown (sunlit slopes blue-grey, shaded ones darker),
    and the town names, brightened, on their own (RGBA), so they can be drawn over the paths. None when the tiles cannot be had (offline, or Esri not answering)."""
    z = zoom_for(west, east, width)
    base, ok = layer(BASE, z, west, east, south, north, width, height)
    if ok < 0.5:
        return None
    rgb = base[..., :3] * 0.92                                                     # a shade darker than the tiles, to sit with the dark panel
    hill, _ = layer(HILL, z, west, east, south, north, width, height)
    g = hill[..., :3].mean(axis=2)
    flat = np.median(g[hill[..., 3] > 0]) if (hill[..., 3] > 0).any() else 0.37      # the grey of flat land in this view: it is left as it is
    relief = np.clip((g - flat) * RELIEF, -0.18, 0.45)[..., None] * hill[..., 3:4]    # sunlit slopes lighter (blue-grey), shaded ones darker
    rgb = np.clip(rgb + relief * np.where(relief > 0, HILL_TINT, 1.0), 0, 1)
    names, _ = layer(LABELS, max(1, z - 1), west, east, south, north, width, height)      # one level coarser: bigger town names
    text = np.clip((names[..., :3] * 2.2 - 0.5) * 1.3 + 0.5, 0, 1)
    return (np.clip(rgb, 0, 1) * 255).astype(np.uint8), (np.concatenate([text, names[..., 3:4] * 0.85], axis=2) * 255).astype(np.uint8)
