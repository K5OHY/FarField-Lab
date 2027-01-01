"""The 3D look of the share videos: the same data as the flat ones (share_video.video_data for the contacts of a log, share_video.spots_video_data for who
heard you on My spots), drawn over a curved Earth with the real day and night,
by a page of its own (share_video_3d.html, with three.js). The page plans everything from the log: the opening (the sunrise when the log starts near
it), one slow camera move back until home and the main DX are in view, the lists of DX, and the length. North stays near the top,
and the camera comes closer while only nearer contacts are made. The video of a log also says when the band changes and shows highlights (first DX,
farthest, park activated, park to park, new country); My spots does not (STORY in the page). A wait of more than 5 minutes between two
contacts (or spots) is skipped. Wide 16:9 or tall 9:16 (picked in the page's bar). Quick, in the same bar,
is 9 seconds: a still camera, the clock and the sun run from the first contact to the last in four, and the totals stay. A log's video is its contacts only (no RBN).

Its one world map, right for a station anywhere, is four pictures in static/world3d, which Streamlit serves (enableStaticServing in
.streamlit/config.toml): NASA Blue Marble and city lights, land heights from the AWS open Terrain Tiles, and Natural Earth borders."""
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))


def page_source():
    """The page as it is on disk now. Read each time: a page kept from the start would stay the old one online after an update that changes only it."""
    with open(os.path.join(_HERE, "share_video_3d.html"), encoding="utf-8") as f:
        return f.read()


def heard_rows(d):
    """Who heard you, as rows like a log's contacts, from share_video.spots_video_data: one for each time a station began to hear you on a band, with its best
    SNR, the minute it last heard you, and its distance (km)."""
    return [[m, c, b, *d["places"][c], 0, d["countries"][c] or "", "", "", snr, last, d["km"][c]] for m, c, b, snr, last in d["spots"]]


def video_page(data):
    """The 3D player as a page of its own (for an iframe): the picture, and a bar with Play, the place in the video, the shape, the size and Save video."""
    if data.get("kind"):
        data = {**data, "qsos": heard_rows(data)}
    keep = ("call", "file", "ref", "grid", "segs", "dates", "oneDay", "home", "start", "bands", "colors", "units", "qsos", "conts", "kind", "hits")      # a log's spots stay out: contacts only
    return page_source().replace("__DATA__", json.dumps({k: data[k] for k in keep if k in data}, separators=(",", ":")).replace("</", "<\\/"))
