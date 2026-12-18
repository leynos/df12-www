"""Browser-verified responsive layout contracts for the Netsuke sub-site.

Each test renders the built Netsuke pages in headless Chromium via
``agent-browser`` and asserts computed styles and box geometry directly across
the breakpoints declared in ``src/styles/netsuke/himotoshi.css``.
"""

from __future__ import annotations

import typing as typ

import pytest

from tests.support.netsuke_browser import _evaluate, _open

if typ.TYPE_CHECKING:
    import collections.abc as cabc

pytestmark = [pytest.mark.playwright, pytest.mark.timeout(300)]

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
  return JSON.stringify({
    left: Math.round(r.left),
    right: Math.round(r.right),
    viewportWidth: document.documentElement.clientWidth,
    scrollWidth: document.documentElement.scrollWidth,
    borderRadius: getComputedStyle(card).borderRadius,
    interactive: card.classList.contains('hm-card--interactive'),
  });
})(%s)
"""

HERO_CENTERING_PROBE = """
(() => {
  const nav = document.querySelector('#navbar').getBoundingClientRect();
  const hero = document.querySelector('#hero').getBoundingClientRect();
  const panel = document.querySelector('.hm-hero-panel').getBoundingClientRect();
  const topGap = Math.round(panel.top - nav.bottom);
  const bottomGap = Math.round(hero.bottom - panel.bottom);
  return JSON.stringify({ topGap, bottomGap });
})()
"""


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
    """Secondary hero proof pills hide below 420px while the third stays visible."""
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
    """Install tabs lay out as a 2x2 grid below 480px and a single row at 480px+."""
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


def test_tablet_navbar_action_buttons_keep_centred_visible_icons(
    drive: cabc.Callable[..., str],
    served: str,
) -> None:
    """Tablet navbar squares (768px-1023px) keep non-zero centred icons."""
    _open(drive, served, "", 800, 800)
    drive("wait", "1000")
    tablet = _evaluate(drive, NAVBAR_ACTIONS_PROBE)
    assert len(tablet) == NAVBAR_ACTION_COUNT, (
        f"expected two navbar actions, got {tablet}"
    )
    for button in tablet:
        assert button["width"] == TABLET_ACTION_PX, (
            f"{button['text']} width at 800px: {button}"
        )
        assert button["height"] == TABLET_ACTION_PX, (
            f"{button['text']} height at 800px: {button}"
        )
        assert button["padding"] == "0px", (
            f"{button['text']} must have 0px padding at 800px: {button}"
        )
        assert button["iconWidth"] > 0, (
            f"{button['text']} icon width collapsed at 800px: {button}"
        )
        assert button["iconHeight"] > 0, (
            f"{button['text']} icon height collapsed at 800px: {button}"
        )
        assert abs(button["iconOffsetX"]) <= 1, (
            f"{button['text']} icon is not centred at 800px: {button}"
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
    """Featured hero cards bleed edge-to-edge below 460px and stay static on hover."""
    probe = FEATURED_CARD_PROBE % repr(selector)

    _open(drive, served, page, 459, 900)
    bleed = _evaluate(drive, probe)
    assert bleed["left"] == 0, f"{page} hero card left edge at 459px: {bleed}"
    assert bleed["right"] == bleed["viewportWidth"], (
        f"{page} hero card right edge at 459px: {bleed}"
    )
    assert bleed["borderRadius"] == "0px", f"{page} hero card radius at 459px: {bleed}"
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


@pytest.mark.parametrize(
    ("width", "height"),
    [
        pytest.param(1280, 900, id="desktop"),
        pytest.param(390, 844, id="phone"),
    ],
)
def test_landing_hero_card_is_vertically_centred_below_navbar(
    drive: cabc.Callable[..., str],
    served: str,
    width: int,
    height: int,
) -> None:
    """The landing hero panel sits centred within the visible banner below #navbar."""
    _open(drive, served, "", width, height)
    gaps = _evaluate(drive, HERO_CENTERING_PROBE)
    assert gaps["topGap"] > 0, f"hero panel overlaps navbar at {width}px: {gaps}"
    assert abs(gaps["topGap"] - gaps["bottomGap"]) <= HERO_CENTERING_TOLERANCE_PX, (
        f"hero panel is not vertically centred at {width}px: {gaps}"
    )
