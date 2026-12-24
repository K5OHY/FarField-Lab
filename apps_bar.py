"""The bar across the top that links all of K5OHY's apps.

The other apps load it from https://k5ohy.github.io/bar.js, which Streamlit does not allow, so this is a copy: change both. Its links open a
new tab, so a loaded log or test is not lost."""
from html import escape
from urllib.parse import urlencode, urlsplit

APPS = (("Antenna Bench", "", "https://k5ohy.github.io/antenna-bench/"),
        ("FarField", " Lab", ""),
        ("HF Terrain", " Lab", "https://hfta-lab.web.app/"),
        ("POTA", " Terrain", "https://k5ohy.github.io/pota-terrain/"))
CSS = """
<style>
  .stApp { top: 40px; }   /* moves the whole app, its header and its sidebar below the bar */
  [data-testid="stAppViewContainer"], div:has(> [data-testid="stMain"]), [data-testid="stMain"] { height: 100%; }   /* not the full window, or the end of a page is cut off */
  .k5bar { position: fixed; top: 0; left: 0; right: 0; height: 40px; box-sizing: border-box; z-index: 999999; display: flex; padding: 0 8px;
           overflow-x: auto; scrollbar-width: none; background: #0b1412; border-bottom: 1px solid #2b3f38; font: 500 15px/39px system-ui, sans-serif; }
  .k5bar a, .k5bar b { flex: none; padding: 0 12px; color: #ece6d9 !important; text-decoration: none !important; white-space: nowrap; font-weight: 500; }
  .k5bar a:hover { background: #1b2c27; color: #f2a978 !important; }
  .k5bar b { color: #f2a978 !important; box-shadow: inset 0 -3px #e8834a; }
  .k5bar .home { margin-right: auto; font-weight: 700; font-size: 17px; }
  @media (max-width: 600px) { .k5bar { padding: 0 3px; } .k5bar span { display: none; } .k5bar a, .k5bar b { padding: 0 5px; font-size: 13.5px; } .k5bar .home { font-size: 16px; } }
  @media print { .k5bar { display: none; } .stApp { top: 0; } }
</style>
"""


def count_html(page, url):
    """An unseen picture that counts the visit to this page at https://k5ohy.goatcounter.com (no cookies). Only on the live site: "" anywhere else."""
    if urlsplit(url or "").hostname != "farfieldlab.streamlit.app":
        return ""
    query = urlencode({"p": f"/farfield-lab/{page.url_path}", "t": f"FarField Lab: {page.title}"})
    return f'<img src="https://k5ohy.goatcounter.com/count?{escape(query)}" alt="" style="position:absolute;width:1px;height:1px;opacity:0">'


def bar_html():
    links = "".join(f'<a href="{url}" target="_blank" rel="noopener">{name}<span>{more}</span></a>' if url else f'<b aria-current="page">{name}<span>{more}</span></b>'
                    for name, more, url in APPS)
    return f'<nav class="k5bar" aria-label="K5OHY apps"><a class="home" href="https://k5ohy.github.io/" target="_blank" rel="noopener">K5OHY</a>{links}</nav>'
