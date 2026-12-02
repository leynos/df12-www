"""Browser checks for the published wireframe sub-site.

Contrast and overflow are properties of the rendered page rather than of the
markup, so these tests read them back from ``agent-browser`` against the
built ``public/`` tree. They use the shared ``served`` and ``drive``
fixtures, so the suite relies on the site build the ``built_site`` fixture
runs.

The accessibility bar is the one AGENTS.md sets: zero axe violations against
WCAG 2.0 A and AA, at a phone width and a desktop width. Both are checked
because a code region only reports as an unreachable scroller once it
actually scrolls, and because the plates' controls wrap differently at each.
The sub-site carries no waivers, so any failure is a failure.

The plate tests drive the vendored Three.js runtime itself, in the headless
browser's software WebGL: under ordinary motion the hero plays with no Play
gate, and under reduced motion every plate is a poster until one is played,
which the runtime only honours through the site's local `allow-motion` patch.
"""

from __future__ import annotations

import time
import typing as typ

import pytest

from tests.support.weaver_browser import _evaluate, _violations

if typ.TYPE_CHECKING:
    import collections.abc as cabc

pytestmark = pytest.mark.playwright

# The first URL segment of every wireframe page.
BASE_PATH = "/wireframe/"

# Every width is measured at this height, as the rendered-page checks in
# AGENTS.md set it.
HEIGHT = 900

# The narrowest width the site supports, a phone, and a desktop.
NARROWEST = 320
PHONE = 390
DESKTOP = 1440

# Every page the sub-site publishes, legal notices included.
PAGES = (
    "",
    "getting-started/",
    "guides/",
    "guides/routing/",
    "guides/codecs/",
    "guides/middleware/",
    "guides/streaming/",
    "guides/large-messages/",
    "guides/client/",
    "guides/testing/",
    "guides/production/",
    "architecture/",
    "examples/",
    "roadmap/",
    "scope/",
    "commons/",
    "privacy-policy/",
    "terms-of-use/",
    "code-of-conduct/",
)

# The document's width against the viewport's, and the first few elements
# that reach past it, leaving out anything inside a region that scrolls on
# purpose and the content of a closed disclosure, such as the mobile menu,
# which Chrome lays out without painting.
LAYOUT = """JSON.stringify((() => {
  const viewport = document.documentElement.clientWidth;
  const offenders = [...document.querySelectorAll('body *')]
    .filter((el) => el.getBoundingClientRect().right > viewport + 1)
    .filter((el) => !el.closest('.wf-code__scroll, .wf-table-scroll'))
    .filter((el) => !el.closest('details:not([open]) > :not(summary)'))
    .slice(0, 5)
    .map((el) => el.tagName + '.' + String(el.className).slice(0, 40));
  return {page: document.documentElement.scrollWidth, viewport, offenders};
})())"""


def _open(drive: cabc.Callable[..., str], served: str, page: str, width: int) -> None:
    """Size the viewport, then load one wireframe page into it.

    The order matters: a page loaded before the resize lays out at the old
    width, and the media queries would report the wrong layout.
    """
    drive("set", "viewport", str(width), str(HEIGHT))
    drive("open", f"{served}{BASE_PATH}{page}")


@pytest.mark.timeout(900)
@pytest.mark.parametrize("width", [PHONE, DESKTOP])
@pytest.mark.parametrize("page", [pytest.param(p, id=p or "home") for p in PAGES])
def test_a_wireframe_page_meets_wcag_aa(
    drive: cabc.Callable[..., str], served: str, page: str, width: int
) -> None:
    """Every page passes axe over WCAG 2.0 A and AA, at both widths."""
    _open(drive, served, page, width)
    failures = [
        f"{violation['id']} on {node['target']}"
        for violation in _violations(drive)
        for node in violation["nodes"]
    ]
    assert not failures, f"{BASE_PATH}{page} at {width}px fails axe: {failures}"


@pytest.mark.timeout(900)
@pytest.mark.parametrize("page", [pytest.param(p, id=p or "home") for p in PAGES])
def test_a_wireframe_page_fits_the_narrowest_phone(
    drive: cabc.Callable[..., str], served: str, page: str
) -> None:
    """At 320px nothing but a code or table region scrolls sideways."""
    _open(drive, served, page, NARROWEST)
    layout = _evaluate(drive, LAYOUT)
    assert layout["page"] <= layout["viewport"], (
        f"{BASE_PATH}{page} lays out {layout['page']}px wide in a "
        f"{layout['viewport']}px viewport"
    )
    assert not layout["offenders"], (
        f"{BASE_PATH}{page} has elements past the viewport: {layout['offenders']}"
    )


# Each plate's figure: its id, its live element's reported state, and its
# controls' visibility, for the playback tests to wait on.
PLATES = """JSON.stringify([...document.querySelectorAll('[data-wf-plate]')]
  .map((f) => {
  const live = f.querySelector('wireframe-plate');
  return {
    id: f.dataset.wfPlate,
    live: live ? live.dataset.state || 'mounting' : null,
    motion: live ? live.hasAttribute('allow-motion') : false,
    play: !f.querySelector('[data-wf-plate-play]').hidden,
    still: !f.querySelector('[data-wf-plate-still]').hidden,
    pause: !f.querySelector('[data-wf-plate-pause]').hidden,
    hidden: f.querySelector('[data-wf-plate-controls]').hidden,
  };
}))"""

# Press the hero plate's playback button, as a visitor would.
HERO_PLAY = (
    "document.querySelector('[data-wf-plate=\"27\"] [data-wf-plate-play]').click()"
)
HERO_PAUSE = "document.querySelector('[data-wf-plate=\"27\"] [data-wf-plate-pause]')"
MOTION_TOGGLE = "document.querySelector('[data-wf-motion-toggle]')"

# A plate the renderer is drawing and animating.
PLAYING = ("scanning", "stable")


class PlateState(typ.TypedDict):
    """One plate's state, as the ``PLATES`` snippet reports it."""

    id: str
    live: str | None
    motion: bool
    play: bool
    still: bool
    pause: bool
    hidden: bool


def _plates(drive: cabc.Callable[..., str]) -> dict[str, PlateState]:
    """Read every plate's state from the current page, keyed by plate id."""
    return {plate["id"]: plate for plate in _evaluate(drive, PLATES)}


def _await_plate(
    drive: cabc.Callable[..., str], plate: str, states: tuple[str, ...]
) -> PlateState:
    """Wait up to 20 seconds for a plate's live element to report a state."""
    deadline = time.monotonic() + 20
    while True:
        current = _plates(drive)[plate]
        if current["live"] in states or time.monotonic() > deadline:
            return current
        drive("wait", "250")


def _assert_poster_opacity(
    drive: cabc.Callable[..., str], plate: str, expected: str
) -> None:
    """Read back the poster opacity for the named plate."""
    selector = f'[data-wf-plate="{plate}"] [data-wf-plate-poster]'
    expression = (
        "JSON.stringify(getComputedStyle("
        f"document.querySelector(`{selector}`)).opacity)"
    )
    opacity = _evaluate(drive, expression)
    assert opacity == expected, (
        f"plate {plate} poster opacity {opacity}, expected {expected}"
    )


@pytest.mark.timeout(300)
def test_the_hero_plate_plays_without_a_play_gate(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Plate 27 starts on load and can be paused and resumed in place."""
    _open(drive, served, "", DESKTOP)
    hero = _await_plate(drive, "27", PLAYING)
    assert hero["live"] in PLAYING, f"the hero never started: {hero}"
    _assert_poster_opacity(drive, "27", "0")
    assert hero["hidden"], f"autoplay showed the reduced-motion controls: {hero}"
    assert hero["pause"], f"autoplay did not offer Pause: {hero}"
    assert not hero["motion"], (
        f"autoplay unexpectedly opted into reduced motion: {hero}"
    )
    below = _plates(drive)["15"]
    assert below["live"] is None, f"the below-fold plate rendered early: {below}"
    drive("eval", f"{HERO_PAUSE}.focus()")
    opacity = _evaluate(
        drive, f"JSON.stringify(getComputedStyle({HERO_PAUSE}).opacity)"
    )
    assert opacity == "1", f"keyboard focus left the overlay at opacity {opacity}"
    drive("press", "Space")
    paused = _await_plate(drive, "27", ("paused",))
    assert paused["live"] == "paused", f"Space did not pause the live plate: {paused}"
    drive("press", "Space")
    resumed = _await_plate(drive, "27", PLAYING)
    assert resumed["live"] in PLAYING, f"Space did not resume the plate: {resumed}"


@pytest.mark.timeout(300)
def test_a_paused_plate_keeps_its_poster_after_a_mode_change(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Switching back to Animate holds a paused plate until Resume."""
    _open(drive, served, "", DESKTOP)
    hero = _await_plate(drive, "27", PLAYING)
    assert hero["live"] in PLAYING, f"the hero never started: {hero}"
    drive("eval", f"{HERO_PAUSE}.click()")
    try:
        drive("eval", f"{MOTION_TOGGLE}.click()")
        drive("eval", f"{MOTION_TOGGLE}.click()")
        hero = _plates(drive)["27"]
        assert hero["live"] is None, f"a mode change remounted the paused plate: {hero}"
        _assert_poster_opacity(drive, "27", "1")
        drive("eval", f"{HERO_PAUSE}.click()")
        hero = _await_plate(drive, "27", PLAYING)
        assert hero["live"] in PLAYING, f"Resume did not mount the hero: {hero}"
        _assert_poster_opacity(drive, "27", "0")
    finally:
        drive("eval", "sessionStorage.removeItem('wireframe-motion')")


@pytest.mark.timeout(300)
def test_a_paused_plate_keeps_its_poster_after_eviction(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Mounting later plates can release a paused renderer without blanking it."""
    _open(drive, served, "roadmap/", PHONE)
    first = _await_plate(drive, "06", PLAYING)
    assert first["live"] in PLAYING, f"the roadmap's first plate never started: {first}"
    paused = "document.querySelector('[data-wf-plate=\"06\"]')"
    drive("eval", f"{paused}.querySelector('[data-wf-plate-pause]').click()")
    for plate in ("33", "10", "11", "21"):
        drive(
            "eval",
            f"document.querySelector('[data-wf-plate=\"{plate}\"]').scrollIntoView()",
        )
        current = _await_plate(drive, plate, PLAYING)
        assert current["live"] in PLAYING, f"plate {plate} never drew: {current}"
    first = _plates(drive)["06"]
    assert first["live"] is None, f"the later plates did not evict plate 06: {first}"
    drive("eval", f"{paused}.scrollIntoView()")
    _assert_poster_opacity(drive, "06", "1")
    drive("eval", f"{paused}.querySelector('[data-wf-plate-pause]').click()")
    resumed = _await_plate(drive, "06", PLAYING)
    assert resumed["live"] in PLAYING, f"Resume did not remount plate 06: {resumed}"


@pytest.mark.timeout(300)
def test_the_header_motion_setting_stops_the_rail_and_persists(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Static stops the rail and scenes across pages until Animate is chosen."""
    _open(drive, served, "", DESKTOP)
    hero = _await_plate(drive, "27", PLAYING)
    assert hero["live"] in PLAYING, f"the hero never started: {hero}"
    rail = (
        "JSON.stringify(getComputedStyle(document.querySelector('.wf-track'), "
        "'::after').animationName)"
    )
    animation = _evaluate(drive, rail)
    assert "wf-rail-pulse" in animation, f"the rail never started: {animation}"
    try:
        drive("eval", f"{MOTION_TOGGLE}.click()")
        animation = _evaluate(drive, rail)
        assert animation == "none", f"Static left the rail animated: {animation}"
        _assert_poster_opacity(drive, "27", "1")
        plates = _plates(drive)
        assert all(p["live"] is None for p in plates.values()), (
            f"Static left live plates: {plates}"
        )
        _open(drive, served, "architecture/", PHONE)
        pressed = _evaluate(drive, f"JSON.stringify({MOTION_TOGGLE}.ariaPressed)")
        assert pressed == "false", f"Static did not persist on the next page: {pressed}"
        plates = _plates(drive)
        assert all(p["live"] is None for p in plates.values()), (
            f"Static restored live plates: {plates}"
        )
        drive("eval", f"{MOTION_TOGGLE}.click()")
        _open(drive, served, "", DESKTOP)
        pressed = _evaluate(drive, f"JSON.stringify({MOTION_TOGGLE}.ariaPressed)")
        assert pressed == "true", (
            f"Animate did not persist on returning home: {pressed}"
        )
        animation = _evaluate(drive, rail)
        assert "wf-rail-pulse" in animation, (
            f"Animate did not resume the rail: {animation}"
        )
    finally:
        drive("eval", "sessionStorage.removeItem('wireframe-motion')")


@pytest.mark.timeout(300)
def test_the_poster_returns_when_the_plate_runtime_cannot_load(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """A failed live import restores the poster and removes the pause control."""
    drive("open")
    runtime = "**/vendor/plates/wireframe-plate.js"
    drive("network", "route", runtime, "--abort")
    try:
        _open(drive, served, "", DESKTOP)
        drive("wait", '[data-wf-plate="27"][data-wf-plate-state="fallback"]')
        _assert_poster_opacity(drive, "27", "1")
        hero = _plates(drive)["27"]
        assert not hero["pause"], f"runtime failure left Pause available: {hero}"
    finally:
        drive("network", "unroute", runtime)


@pytest.mark.timeout(300)
def test_reduced_motion_is_posters_until_one_is_played(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Under reduced motion, nothing renders until Play, then only that plate."""
    drive("set", "media", "dark", "reduced-motion")
    try:
        _open(drive, served, "", DESKTOP)
        drive("wait", "1000")
        plates = _plates(drive)
        assert all(plate["live"] is None for plate in plates.values()), (
            f"reduced motion started live plates before Play: {plates}"
        )
        _assert_poster_opacity(drive, "27", "1")
        assert all(plate["play"] for plate in plates.values()), (
            f"reduced motion failed to offer Play on every poster: {plates}"
        )
        drive("eval", HERO_PLAY)
        hero = _await_plate(drive, "27", PLAYING)
        assert hero["live"] in PLAYING, f"Play did not animate the plate: {hero}"
        assert hero["motion"], f"Play did not mark the hero as opted in: {hero}"
        assert not hero["play"], f"the playing hero still offered Play: {hero}"
        assert hero["still"], f"Play did not offer Show still on the hero: {hero}"
        others = {id_: plate for id_, plate in _plates(drive).items() if id_ != "27"}
        assert all(plate["live"] is None for plate in others.values()), (
            f"playing the hero started other plates: {others}"
        )
    finally:
        drive("set", "media", "dark")
