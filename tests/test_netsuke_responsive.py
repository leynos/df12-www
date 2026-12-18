"""Browser-verified responsive layout contracts for the Netsuke sub-site.

Each test renders the built Netsuke pages in headless Chromium via
``agent-browser`` and asserts computed styles and box geometry directly across
the breakpoints declared in ``src/styles/netsuke/himotoshi.css``.
"""

from __future__ import annotations

import re
import typing as typ
from pathlib import Path

import pytest

from tests.support.netsuke_browser import _evaluate, _open

if typ.TYPE_CHECKING:
    import collections.abc as cabc

pytestmark = [pytest.mark.playwright, pytest.mark.timeout(300)]

HIMOTOSHI_CSS = Path("src/styles/netsuke/himotoshi.css")

WIDE_PILL_COUNT = 2
NARROW_GRID_TRACKS = 2
NAVBAR_ACTION_COUNT = 2
TABLET_ACTION_PX = 36
MIN_DESKTOP_LABEL_WIDTH_PX = 10
HERO_CENTERING_TOLERANCE_PX = 4

PROOF_PILLS_PROBE = """
JSON.stringify([...document.querySelectorAll('.hm-proof-pill')].map((el) => ({
  text: el.textContent.trim(),
  wide: el.classList.contains('hm-proof-pill--wide'),
  display: getComputedStyle(el).display,
})))
"""

INSTALL_TABS_PROBE = """
(() => {
  const list = document.querySelector('.hm-install-tabs');
  const tabs = [...list.querySelectorAll('.tab-btn')].map((el) => {
    const r = el.getBoundingClientRect();
    return {
      text: el.textContent.trim(),
      left: Math.round(r.left),
      top: Math.round(r.top),
      width: Math.round(r.width),
      height: Math.round(r.height),
    };
  });
  return JSON.stringify({
    display: getComputedStyle(list).display,
    scrollWidth: list.scrollWidth,
    clientWidth: list.clientWidth,
    tabs,
  });
})()
"""

NAVBAR_ACTIONS_PROBE = """
JSON.stringify([...document.querySelectorAll('#navbar .hm-navbar-action')].map((el) => {
  const icon = el.querySelector('svg, .iconify');
  const label = el.querySelector('.hm-navbar-action__label');
  const btn = el.getBoundingClientRect();
  const iconRect = icon ? icon.getBoundingClientRect() : null;
  const labelRect = label ? label.getBoundingClientRect() : null;
  return {
    text: el.textContent.trim(),
    width: Math.round(btn.width),
    height: Math.round(btn.height),
    padding: getComputedStyle(el).padding,
    iconWidth: iconRect ? Math.round(iconRect.width) : 0,
    iconHeight: iconRect ? Math.round(iconRect.height) : 0,
    iconOffsetX: iconRect
      ? Math.round((iconRect.left + iconRect.right) / 2 - (btn.left + btn.right) / 2)
      : null,
    labelWidth: labelRect ? Math.round(labelRect.width) : 0,
  };
}))
"""

FEATURED_CARD_PROBE = """
((selector) => {
  const card = document.querySelector(selector);
  const r = card.getBoundingClientRect();
  const cs = getComputedStyle(card);
  return JSON.stringify({
    left: Math.round(r.left),
    right: Math.round(r.right),
    viewportWidth: document.documentElement.clientWidth,
    scrollWidth: document.documentElement.scrollWidth,
    borderRadius: cs.borderRadius,
    borderLeftWidth: cs.borderLeftWidth,
    borderRightWidth: cs.borderRightWidth,
    marginLeft: cs.marginLeft,
    marginRight: cs.marginRight,
    transform: cs.transform,
    interactive: card.classList.contains('hm-card--interactive'),
  });
})(%s)
"""

HERO_CENTERING_PROBE = """
(() => {
  const nav = document.querySelector('#navbar').getBoundingClientRect();
  const heroEl = document.querySelector('#hero');
  const hero = heroEl.getBoundingClientRect();
  const heroStyle = getComputedStyle(heroEl);
  const panel = document.querySelector('.hm-hero-panel').getBoundingClientRect();
  const topGap = Math.round(panel.top - nav.bottom);
  const bottomGap = Math.round(hero.bottom - panel.bottom);
  return JSON.stringify({
    topGap,
    bottomGap,
    paddingTop: heroStyle.paddingTop,
    paddingBottom: heroStyle.paddingBottom,
  });
})()
"""


def test_stylesheet_declares_responsive_breakpoint_contracts() -> None:
    """Assert `himotoshi.css` declares each responsive layout breakpoint.

    Verifies that the stylesheet keeps the exact media-query boundaries for
    phone hero padding, narrow proof-pill hiding, 2x2 install tabs, tablet
    navbar action squares, and phone full-bleed featured hero cards.
    """
    css = HIMOTOSHI_CSS.read_text(encoding="utf-8")
    expected_patterns = (
        r"@media\s*\(width\s*<=\s*499\.98px\)\s*\{[^}]*\.hm-hero\s*\{[^}]*padding-block:\s*6rem\s+2rem;",
        r"@media\s*\(width\s*<\s*420px\)\s*\{[^}]*\.hm-proof-pill--wide\s*\{[^}]*display:\s*none;",
        r"@media\s*\(width\s*<\s*480px\)\s*\{[^}]*\.hm-install-tabs\s*\{[^}]*display:\s*grid;",
        r"@media\s*\(width\s*>=\s*768px\)\s*and\s*\(width\s*<=\s*1023\.98px\)\s*\{[^}]*#navbar\s+\.hm-navbar-action\s*\{[^}]*padding:\s*0;",
        r"@media\s*\(width\s*<=\s*459\.98px\)\s*\{[\s\S]*#featured-example\s*>\s*\.hm-card,\s*#featured-guide\s*>\s*\.hm-card\s*\{[^}]*margin-inline:\s*-1rem;",
    )
    for pattern in expected_patterns:
        assert re.search(pattern, css) is not None, (
            f"missing breakpoint rule matching {pattern!r} in {HIMOTOSHI_CSS}"
        )


@pytest.mark.parametrize(
    ("width", "wide_hidden"),
    [
        pytest.param(419, True, id="below-420px"),
        pytest.param(420, False, id="at-420px"),
    ],
)
def test_proof_pills_hide_secondary_items_below_420px(
    drive: cabc.Callable[..., str],
    served: str,
    width: int,
    *,
    wide_hidden: bool,
) -> None:
    """Verify secondary hero proof pills hide strictly below 420px.

    Parameters
    ----------
    drive : collections.abc.Callable[..., str]
        Headless browser command runner for ``agent-browser``.
    served : str
        Base URL of the locally served built site.
    width : int
        Viewport width in CSS pixels to evaluate.
    wide_hidden : bool
        Whether the two ``.hm-proof-pill--wide`` badges must have
        ``display: none`` at ``width``.
    """
    _open(drive, served, "", width, 800)
    pills = _evaluate(drive, PROOF_PILLS_PROBE)
    wide_pills = [p for p in pills if p["wide"]]
    always_pills = [p for p in pills if not p["wide"]]

    assert len(wide_pills) == WIDE_PILL_COUNT, (
        f"expected two wide-only pills, got {pills}"
    )
    assert len(always_pills) == 1, f"expected one always-visible pill, got {pills}"
    for pill in wide_pills:
        if wide_hidden:
            assert pill["display"] == "none", (
                f"{pill['text']} must be hidden at {width}px"
            )
        else:
            assert pill["display"] != "none", (
                f"{pill['text']} must be visible at {width}px"
            )
    assert always_pills[0]["display"] != "none", (
        f"primary proof pill must remain visible at {width}px"
    )


def test_install_tabs_wrap_to_2x2_below_480px_and_row_at_480px(
    drive: cabc.Callable[..., str],
    served: str,
) -> None:
    """Verify install tabs wrap to a 2x2 grid below 480px and one row at 480px.

    Parameters
    ----------
    drive : collections.abc.Callable[..., str]
        Headless browser command runner for ``agent-browser``.
    served : str
        Base URL of the locally served built site.
    """
    _open(drive, served, "install/", 479, 800)
    narrow = _evaluate(drive, INSTALL_TABS_PROBE)
    assert narrow["display"] == "grid", (
        f"expected grid at 479px, got {narrow['display']}"
    )
    assert narrow["scrollWidth"] <= narrow["clientWidth"], (
        f"install tabs overflow horizontally at 479px: {narrow}"
    )
    narrow_rows = {tab["top"] for tab in narrow["tabs"]}
    narrow_cols = {tab["left"] for tab in narrow["tabs"]}
    assert len(narrow_rows) == NARROW_GRID_TRACKS, (
        f"expected 2 rows at 479px, got {narrow['tabs']}"
    )
    assert len(narrow_cols) == NARROW_GRID_TRACKS, (
        f"expected 2 columns at 479px, got {narrow['tabs']}"
    )

    _open(drive, served, "install/", 480, 800)
    wide = _evaluate(drive, INSTALL_TABS_PROBE)
    assert wide["display"] == "flex", f"expected flex at 480px, got {wide['display']}"
    assert wide["scrollWidth"] <= wide["clientWidth"], (
        f"install tabs should fit without horizontal scrolling at 480px: {wide}"
    )
    wide_rows = {tab["top"] for tab in wide["tabs"]}
    assert len(wide_rows) == 1, f"expected 1 row at 480px, got {wide['tabs']}"


@pytest.mark.parametrize(
    "tablet_width",
    [
        pytest.param(768, id="lower-bound-768px"),
        pytest.param(800, id="midpoint-800px"),
        pytest.param(1023, id="upper-bound-1023px"),
    ],
)
def test_tablet_navbar_action_buttons_keep_centred_visible_icons(
    drive: cabc.Callable[..., str],
    served: str,
    tablet_width: int,
) -> None:
    """Verify tablet navbar squares (768px-1023px) keep centred visible icons.

    Parameters
    ----------
    drive : collections.abc.Callable[..., str]
        Headless browser command runner for ``agent-browser``.
    served : str
        Base URL of the locally served built site.
    tablet_width : int
        Tablet viewport width in CSS pixels within ``[768, 1023]``.
    """
    _open(drive, served, "", tablet_width, 800)
    drive("wait", "1000")
    tablet = _evaluate(drive, NAVBAR_ACTIONS_PROBE)
    assert len(tablet) == NAVBAR_ACTION_COUNT, (
        f"expected two navbar actions at {tablet_width}px, got {tablet}"
    )
    for button in tablet:
        assert button["width"] == TABLET_ACTION_PX, (
            f"{button['text']} width at {tablet_width}px: {button}"
        )
        assert button["height"] == TABLET_ACTION_PX, (
            f"{button['text']} height at {tablet_width}px: {button}"
        )
        assert button["padding"] == "0px", (
            f"{button['text']} must have 0px padding at {tablet_width}px: {button}"
        )
        assert button["iconWidth"] > 0, (
            f"{button['text']} icon width collapsed at {tablet_width}px: {button}"
        )
        assert button["iconHeight"] > 0, (
            f"{button['text']} icon height collapsed at {tablet_width}px: {button}"
        )
        assert abs(button["iconOffsetX"]) <= 1, (
            f"{button['text']} icon is not centred at {tablet_width}px: {button}"
        )

    _open(drive, served, "", 1024, 800)
    desktop = _evaluate(drive, NAVBAR_ACTIONS_PROBE)
    for button in desktop:
        assert button["labelWidth"] > MIN_DESKTOP_LABEL_WIDTH_PX, (
            f"{button['text']} label should be visible at 1024px: {button}"
        )


@pytest.mark.parametrize(
    ("page", "selector"),
    [
        pytest.param("examples/", "#featured-example > .hm-card", id="examples"),
        pytest.param("guides/", "#featured-guide > .hm-card", id="guides"),
    ],
)
def test_featured_hero_cards_bleed_below_460px_without_hover_lift(
    drive: cabc.Callable[..., str],
    served: str,
    page: str,
    selector: str,
) -> None:
    """Verify featured hero cards bleed below 460px and stay static on hover.

    Parameters
    ----------
    drive : collections.abc.Callable[..., str]
        Headless browser command runner for ``agent-browser``.
    served : str
        Base URL of the locally served built site.
    page : str
        Netsuke sub-path relative to ``/netsuke/`` to inspect.
    selector : str
        CSS selector for the featured full-width hero card element.
    """
    probe = FEATURED_CARD_PROBE % repr(selector)

    _open(drive, served, page, 459, 900)
    bleed = _evaluate(drive, probe)
    assert bleed["left"] == 0, f"{page} hero card left edge at 459px: {bleed}"
    assert bleed["right"] == bleed["viewportWidth"], (
        f"{page} hero card right edge at 459px: {bleed}"
    )
    assert bleed["borderRadius"] == "0px", f"{page} hero card radius at 459px: {bleed}"
    assert bleed["borderLeftWidth"] == "0px", (
        f"{page} hero card left border at 459px: {bleed}"
    )
    assert bleed["borderRightWidth"] == "0px", (
        f"{page} hero card right border at 459px: {bleed}"
    )
    assert bleed["marginLeft"] == "-16px", (
        f"{page} hero card left margin at 459px: {bleed}"
    )
    assert bleed["marginRight"] == "-16px", (
        f"{page} hero card right margin at 459px: {bleed}"
    )
    assert bleed["scrollWidth"] <= bleed["viewportWidth"], (
        f"{page} overflows horizontally at 459px: {bleed}"
    )
    assert not bleed["interactive"], (
        f"{page} full-width hero card must not use hm-card--interactive"
    )

    _open(drive, served, page, 460, 900)
    framed = _evaluate(drive, probe)
    assert framed["left"] > 0, f"{page} hero card should be inset at 460px: {framed}"
    assert framed["borderRadius"] != "0px", (
        f"{page} hero card should keep rounded corners at 460px: {framed}"
    )

    _open(drive, served, page, 1280, 900)
    drive("hover", selector)
    hovered = _evaluate(drive, probe)
    assert hovered["transform"] == "none", (
        f"{page} full-width hero card lifted on hover: {hovered}"
    )


@pytest.mark.parametrize(
    ("viewport", "expected_padding"),
    [
        pytest.param((1280, 900), ("128px", "64px"), id="desktop"),
        pytest.param((390, 844), ("96px", "32px"), id="phone"),
    ],
)
def test_landing_hero_card_is_vertically_centred_below_navbar(
    drive: cabc.Callable[..., str],
    served: str,
    viewport: tuple[int, int],
    expected_padding: tuple[str, str],
) -> None:
    """Verify the landing hero panel sits centred below `#navbar`.

    Parameters
    ----------
    drive : collections.abc.Callable[..., str]
        Headless browser command runner for ``agent-browser``.
    served : str
        Base URL of the locally served built site.
    viewport : tuple[int, int]
        ``(width, height)`` viewport dimensions in CSS pixels.
    expected_padding : tuple[str, str]
        Expected computed ``(paddingTop, paddingBottom)`` CSS values on
        ``#hero`` at ``viewport``.
    """
    width, height = viewport
    expected_top, expected_bottom = expected_padding
    _open(drive, served, "", width, height)
    hero = _evaluate(drive, HERO_CENTERING_PROBE)
    assert hero["paddingTop"] == expected_top, (
        f"unexpected #hero padding-top at {width}px: {hero}"
    )
    assert hero["paddingBottom"] == expected_bottom, (
        f"unexpected #hero padding-bottom at {width}px: {hero}"
    )
    assert hero["topGap"] > 0, f"hero panel overlaps navbar at {width}px: {hero}"
    assert abs(hero["topGap"] - hero["bottomGap"]) <= HERO_CENTERING_TOLERANCE_PX, (
        f"hero panel is not vertically centred at {width}px: {hero}"
    )
