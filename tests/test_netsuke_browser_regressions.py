"""Phone layout and self-hosted font regressions for the Netsuke sub-site."""

from __future__ import annotations

import typing as typ
from http import HTTPStatus
from urllib.parse import urlsplit

import pytest

from tests.support.netsuke_browser import (
    BASE_PATH,
    DESKTOP_HEIGHT,
    DESKTOP_WIDTH,
    LAYOUT,
    MOBILE_HEIGHT,
    STANDALONE,
    _evaluate,
    _open,
)
from tests.support.weaver_browser import _requests

if typ.TYPE_CHECKING:
    import collections.abc as cabc

pytestmark = [pytest.mark.playwright, pytest.mark.timeout(300)]


def test_a_keyboard_reader_can_scroll_the_design_token_table(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """At 320px the keyboard can reach and scroll the full design token table."""
    _open(drive, served, "design/", 320, MOBILE_HEIGHT)
    scroller = 'document.querySelector("#tokens table").parentElement'
    attributes = _evaluate(
        drive,
        f"""JSON.stringify((() => {{
            const wrapper = {scroller};
            return {{
                role: wrapper.getAttribute("role"),
                label: wrapper.getAttribute("aria-label"),
                tabindex: wrapper.getAttribute("tabindex"),
                overflow: getComputedStyle(wrapper).overflowX,
                scrolls: wrapper.scrollWidth > wrapper.clientWidth,
            }};
        }})())""",
    )
    assert attributes == {
        "role": "region",
        "label": "Design token table",
        "tabindex": "0",
        "overflow": "auto",
        "scrolls": True,
    }

    _evaluate(drive, f"({scroller}.focus(), null)")
    drive("press", "Shift+Tab")
    drive("press", "Tab")
    assert _evaluate(drive, f"document.activeElement === {scroller}")

    start = _evaluate(drive, f"{scroller}.scrollLeft")
    drive("press", "ArrowRight")
    drive("wait", "--fn", f"{scroller}.scrollLeft > {start}")
    narrow = _evaluate(drive, LAYOUT)
    assert narrow["page"] <= narrow["viewport"]


@pytest.mark.parametrize(
    "page", ["examples/multi-format-documentation/", "forthcoming/property-testing/"]
)
def test_long_netsuke_labels_fit_at_320px(
    drive: cabc.Callable[..., str], served: str, page: str
) -> None:
    """The multi-format breadcrumb and property-testing heading fit at 320px."""
    _open(drive, served, page, 320, MOBILE_HEIGHT)

    narrow = _evaluate(drive, LAYOUT)
    assert narrow["page"] <= narrow["viewport"], (
        f"{BASE_PATH}{page} lays out {narrow['page']}px wide in a 320px viewport"
    )


@pytest.mark.parametrize("page", ["", *sorted(STANDALONE)])
def test_netsuke_typefaces_load_from_the_site(
    drive: cabc.Callable[..., str], served: str, page: str
) -> None:
    """Both page heads load the three local typefaces without using Google Fonts."""
    _open(drive, served, page, DESKTOP_WIDTH, DESKTOP_HEIGHT)
    loaded = _evaluate(
        drive,
        """Promise.all(['Fraunces', 'Source Sans 3', 'JetBrains Mono'].map(
            family => document.fonts.load('16px "' + family + '"')
                .then(faces => faces.some(face => face.status === 'loaded'))
        ))""",
    )
    assert loaded == [True, True, True], f"{BASE_PATH}{page} did not load all typefaces"

    requests = _requests(drive)
    google_fonts = {"fonts.googleapis.com", "fonts.gstatic.com"}
    remote = {
        request["url"]
        for request in requests
        if urlsplit(request["url"]).hostname in google_fonts
    }
    assert not remote, f"{BASE_PATH}{page} requested Google Fonts: {sorted(remote)}"

    font_root = f"{served}{BASE_PATH}assets/fonts/"
    served_fonts = {
        request["url"].removeprefix(font_root)
        for request in requests
        if request["url"].startswith(font_root)
        and request.get("status") == HTTPStatus.OK
    }
    assert {
        "fraunces-latin-full-normal.woff2",
        "source-sans-3-latin-wght-normal.woff2",
        "JetBrainsMono-VariableFont_wght.woff2",
    } <= served_fonts, f"{BASE_PATH}{page} fetched only {sorted(served_fonts)}"
