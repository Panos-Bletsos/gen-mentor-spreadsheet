"""Guard against unpinned CDN URLs in the Univer iframe (G-01).

An unpinned unpkg URL broke the sheet when @univerjs/presets 1.x dropped lib/umd.
Every unpkg URL must name an exact X.Y.Z version, and all @univerjs packages must match.
"""
import re
import sys
from pathlib import Path

FRONTEND = Path(__file__).parents[1]
sys.path.insert(0, str(FRONTEND))

URL_RE = re.compile(r"https://unpkg\.com/([^\"'\s>]+)")
PINNED_RE = re.compile(r"^(@[^/]+/)?[^/@]+@\d+\.\d+\.\d+(/|$)")
UNIVER_VERSION_RE = re.compile(r"^@univerjs/[^/@]+@(\d+\.\d+\.\d+)")


def check_pins(html):
    paths = URL_RE.findall(html)
    assert paths, "no unpkg URLs found"
    unpinned = [p for p in paths if not PINNED_RE.match(p)]
    assert not unpinned, f"unpinned unpkg URLs: {unpinned}"
    univer_versions = {m.group(1) for p in paths if (m := UNIVER_VERSION_RE.match(p))}
    assert len(univer_versions) == 1, f"@univerjs versions differ or missing: {univer_versions}"


def test_index_html_pins():
    check_pins((FRONTEND / "assets" / "univer" / "index.html").read_text(encoding="utf-8"))


def test_built_html_pins():
    from assets.js.univer_sheets import get_univer_sheets_html

    html = get_univer_sheets_html()
    assert "@univerjs/presets@" in html
    check_pins(html)
