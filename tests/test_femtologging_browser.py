"""Browser contracts for femtologging's code panels and survey callouts."""

from __future__ import annotations

import json
import typing as typ

import pytest

from tests.support.weaver_browser import _evaluate

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from syrupy.assertion import SnapshotAssertion

pytestmark = [pytest.mark.playwright, pytest.mark.timeout(300)]

BASE_PATH = "/femtologging/"
BLEED_BREAKPOINT = 460
SNAPSHOT_WIDTH = 390
PANELS = (
    ("examples/", ".fl-code", "pre", ".fl-code__scroll", 14, 24, 1, 12),
    ("examples/", ".fl-output", "samp", "samp", 14, 20, 1, 12),
    ("docs/api/loggers/", ".fl-symbol pre", "pre", "pre", 13, 16, 0, 8),
)

PANEL_LAYOUT = """JSON.stringify((() => {
  const panel = document.querySelector(__PANEL__);
  const content = panel.matches(__CONTENT__) ? panel : panel.querySelector(__CONTENT__);
  const scroller = panel.matches(__SCROLLER__)
    ? panel : panel.querySelector(__SCROLLER__);
  const viewport = document.documentElement.clientWidth;
  const box = panel.getBoundingClientRect();
  const article = panel.closest('.fl-article').getBoundingClientRect();
  const style = getComputedStyle(panel);
  const ink = getComputedStyle(content);
  return {
    viewport,
    documentWidth: document.documentElement.scrollWidth,
    left: box.left,
    right: viewport - box.right,
    articleLeft: article.left,
    articleRight: viewport - article.right,
    padding: [parseFloat(ink.paddingLeft), parseFloat(ink.paddingRight)],
    fontSize: parseFloat(ink.fontSize),
    borders: [parseFloat(style.borderLeftWidth), parseFloat(style.borderRightWidth)],
    radius: parseFloat(style.borderTopLeftRadius),
    scrolls: scroller.scrollWidth > scroller.clientWidth
      && getComputedStyle(scroller).overflowX === 'auto',
  };
})())"""

BUFFER_BAY = """JSON.stringify((() => {
  const raster = document.querySelector('img[src$="/panorama.webp"]');
  const field = raster.closest('.fl-plate__field');
  const marker = [...field.querySelectorAll('.fl-marker')]
    .find((element) => element.querySelector('strong').textContent === 'Buffer bay');
  const dot = marker.querySelector('.fl-marker__dot').getBoundingClientRect();
  const box = raster.getBoundingClientRect();
  return {
    number: marker.querySelector('.fl-marker__dot').textContent,
    x: (dot.left + dot.width / 2 - box.left) / box.width,
    y: (dot.top + dot.height / 2 - box.top) / box.height,
  };
})())"""


def _open(drive: cabc.Callable[..., str], served: str, page: str, width: int) -> None:
    """Load the published page at the requested viewport width."""
    drive("set", "viewport", str(width), "900")
    drive("open", f"{served}{BASE_PATH}{page}")


@pytest.mark.parametrize(
    "viewport",
    [
        pytest.param((320, 16), id="320-16"),
        pytest.param((SNAPSHOT_WIDTH, 20), id="390-20"),
        pytest.param((BLEED_BREAKPOINT, 20), id="460-20"),
        pytest.param((1024, 40), id="1024-40"),
    ],
)
def test_code_panels_bleed_only_below_460px(
    drive: cabc.Callable[..., str],
    served: str,
    viewport: tuple[int, int],
    snapshot: SnapshotAssertion,
) -> None:
    """Keep three kinds of panel aligned without widening the document."""
    width, gutter = viewport
    phone = width < BLEED_BREAKPOINT
    sizes = {}
    previous_page = None
    for page, selector, content, scroller, font, padding, border, radius in PANELS:
        if page != previous_page:
            _open(drive, served, page, width)
            previous_page = page
        expression = (
            PANEL_LAYOUT.replace("__PANEL__", json.dumps(selector))
            .replace("__CONTENT__", json.dumps(content))
            .replace("__SCROLLER__", json.dumps(scroller))
        )
        layout = _evaluate(drive, expression)
        where = f"{page} {selector} at {width}px"
        assert layout["documentWidth"] == layout["viewport"] == width, where
        assert layout["articleRight"] == gutter, where
        edges = [0, 0] if phone else [layout["articleLeft"], layout["articleRight"]]
        assert [layout["left"], layout["right"]] == pytest.approx(edges), where
        assert layout["padding"] == [gutter if phone else padding] * 2, where
        assert layout["fontSize"] == (12 if phone else font), where
        assert layout["borders"] == [0 if phone else border] * 2, where
        assert layout["radius"] == (0 if phone else radius), where
        if phone and selector == ".fl-code":
            assert layout["scrolls"], where
        sizes[selector] = {
            name: layout[name]
            for name in ("left", "right", "padding", "fontSize", "borders", "radius")
        }
    if width == SNAPSHOT_WIDTH:
        assert sizes == snapshot


@pytest.mark.parametrize("page", ["", "architecture/"])
@pytest.mark.parametrize("width", [320, 390, 768, 1024, 1280, 1440])
def test_buffer_bay_marker_is_raised_on_both_panorama_plates(
    drive: cabc.Callable[..., str], served: str, page: str, width: int
) -> None:
    """Keep the marker centred horizontally and above the capybara's head."""
    _open(drive, served, page, width)
    position = _evaluate(drive, BUFFER_BAY)
    assert position["number"] == "3"
    assert position["x"] == pytest.approx(0.74, abs=0.01)
    assert position["y"] == pytest.approx(0.36, abs=0.01)
