"""The 3D look of the contacts video: the same log data as the flat one (share_video.video_data), drawn over a curved Earth with the real day and night,
by a page of its own (share_video_3d.html, with three.js). The page plans everything from the log: the opening (the sunrise when the log starts near
it), one slow camera move back until home and the main DX are in view, the lists of DX, and the length. A wait of more than 5 minutes between two
contacts is skipped. Wide 16:9 or tall 9:16 (picked in the page's bar), and contacts only (no RBN).

Its one world map, right for a station anywhere, is four pictures in static/world3d, which Streamlit serves (enableStaticServing in
.streamlit/config.toml): NASA Blue Marble and city lights, land heights from the AWS open Terrain Tiles, and Natural Earth borders."""
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))


def page_source():
    """The page as it is on disk now. Read each time: a page kept from the start would stay the old one online after an update that changes only it."""
    with open(os.path.join(_HERE, "share_video_3d.html"), encoding="utf-8") as f:
        return f.read()


def video_page(data):
    """The 3D player as a page of its own (for an iframe): the picture, and a bar with Play, the place in the video, the shape, the size and Save video."""
    keep = ("call", "file", "ref", "grid", "segs", "dates", "oneDay", "home", "start", "bands", "colors", "units", "qsos", "conts")      # no spots: contacts only
    return page_source().replace("__DATA__", json.dumps({k: data[k] for k in keep if k in data}, separators=(",", ":")).replace("</", "<\\/"))
