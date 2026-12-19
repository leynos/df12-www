"""Browser checks for the published pgtestkit sub-site.

Contrast, overflow, and which example is on show are properties of the
rendered page rather than of the markup, so these tests read them back from
``agent-browser`` against the built ``public/`` tree.

The accessibility bar is the one AGENTS.md sets: zero axe violations against
WCAG 2.0 A and AA, at a phone width and a desktop width. The sub-site carries
no waivers.
"""

from __future__ import annotations

import typing as typ

import pytest

from tests.support.weaver_browser import _evaluate, _violations

if typ.TYPE_CHECKING:
    import collections.abc as cabc

pytestmark = [pytest.mark.playwright, pytest.mark.timeout(900)]

BASE_PATH = "/pgtestkit/"
PAGES = ("", "privacy-policy/", "terms-of-use/", "code-of-conduct/")
EXAMPLES = ("templates", "shared", "plain", "tokio", "diesel")

# The widths the rendered-page checks in AGENTS.md set, at its height.
WIDTHS = (320, 390, 768, 1024, 1280, 1440)
HEIGHT = 900
PHONE = 390
DESKTOP = 1440

# The document's width against the viewport's, and the first few elements that
# reach past it, leaving out code inside its own scroller and the closed menu.
LAYOUT = """JSON.stringify((() => {
  const viewport = document.documentElement.clientWidth;
  const offenders = [...document.querySelectorAll('body *')]
    .filter((el) => el.getBoundingClientRect().right > viewport + 1)
    .filter((el) => !el.closest('.pk-code__scroll, svg'))
    .slice(0, 5)
    .map((el) => el.tagName + '.' + String(el.className).slice(0, 40));
  return {page: document.documentElement.scrollWidth, viewport, offenders};
})())"""

# The examples a visitor can see, by name.
VISIBLE = """JSON.stringify([...document.querySelectorAll('[data-pk-example]')]
  .filter((el) => el.offsetParent !== null)
  .map((el) => el.dataset.pkExample))"""


def _open(drive: cabc.Callable[..., str], served: str, page: str, width: int) -> None:
    """Size the viewport, then load one page into it, in that order."""
    drive("set", "viewport", str(width), str(HEIGHT))
    drive("open", f"{served}{BASE_PATH}{page}")


def _axe_failures(drive: cabc.Callable[..., str]) -> list[str]:
    """Describe every axe violation on the current page."""
    return [
        f"{violation['id']} on {node['target']}"
        for violation in _violations(drive)
        for node in violation["nodes"]
    ]


@pytest.mark.parametrize("width", [PHONE, DESKTOP])
@pytest.mark.parametrize("page", [pytest.param(p, id=p or "home") for p in PAGES])
def test_a_page_meets_wcag_aa(
    drive: cabc.Callable[..., str], served: str, page: str, width: int
) -> None:
    """Every page passes axe over WCAG 2.0 A and AA, at both widths."""
    _open(drive, served, page, width)
    failures = _axe_failures(drive)
    assert not failures, f"/pgtestkit/{page} at {width}px failed axe: {failures}"


@pytest.mark.parametrize("page", [pytest.param(p, id=p or "home") for p in PAGES])
def test_a_page_fits_every_supported_width(
    drive: cabc.Callable[..., str], served: str, page: str
) -> None:
    """Nothing but a code region scrolls sideways, from 320px to 1440px."""
    for width in WIDTHS:
        _open(drive, served, page, width)
        layout = _evaluate(drive, LAYOUT)
        assert layout["page"] <= layout["viewport"], f"{width}px: {layout}"
        assert not layout["offenders"], f"{width}px: {layout}"


def test_each_choice_shows_only_its_example(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Choosing an example shows it alone, and each one passes axe on show."""
    _open(drive, served, "", PHONE)
    assert _evaluate(drive, VISIBLE) == [EXAMPLES[0]], (
        f"initial visible example should be [{EXAMPLES[0]!r}]"
    )
    for key in EXAMPLES:
        drive("eval", f"document.querySelector('input[value={key}]').click()")
        assert _evaluate(drive, VISIBLE) == [key], (
            f"selecting {key!r} should show only that example"
        )
        assert not _axe_failures(drive), f"axe failures while showing example {key!r}"


def test_the_diesel_link_chooses_the_diesel_example(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """The quick start's link to the query example lands with it on show."""
    _open(drive, served, "", DESKTOP)
    drive("eval", "document.querySelector('[data-pk-choose=diesel]').click()")
    assert _evaluate(drive, VISIBLE) == ["diesel"], (
        "clicking [data-pk-choose=diesel] should show the diesel example"
    )


# The answers in "Will it fit?" that are open, by position.
OPEN_ANSWERS = """JSON.stringify([...document.querySelectorAll('.pk-questions details')]
  .flatMap((d, i) => (d.open ? [i] : [])))"""


def _answer_count(drive: cabc.Callable[..., str]) -> int:
    """Count the answers in "Will it fit?"."""
    return _evaluate(drive, "document.querySelectorAll('.pk-questions details').length")


def test_opening_an_answer_closes_the_others(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """The answers form one exclusive accordion, with the first open on load."""
    _open(drive, served, "", DESKTOP)
    assert _evaluate(drive, OPEN_ANSWERS) == [0], (
        "only the first FAQ answer should be open on load"
    )
    count = _answer_count(drive)
    for index in [*range(1, count), 0]:
        drive(
            "eval",
            f"document.querySelectorAll('.pk-questions summary')[{index}].click()",
        )
        assert _evaluate(drive, OPEN_ANSWERS) == [index], (
            f"clicking FAQ summary {index} should leave only answer {index} open"
        )


def test_every_answer_passes_axe_when_open(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Every answer is opened in turn, because axe skips a closed disclosure."""
    _open(drive, served, "", DESKTOP)
    for index in range(_answer_count(drive)):
        drive(
            "eval",
            f"document.querySelectorAll('.pk-questions details')[{index}].open = true",
        )
        assert not _axe_failures(drive), f"axe failures with FAQ answer {index} open"


@pytest.mark.parametrize(
    "page", [pytest.param(p, id=p or "home") for p in ("", "privacy-policy/")]
)
def test_nav_popover_closes_when_widened_to_desktop(
    drive: cabc.Callable[..., str], served: str, page: str
) -> None:
    """Widening past 64rem closes an open mobile navigation popover."""
    _open(drive, served, page, PHONE)
    drive("eval", "document.querySelector('.pk-nav__toggle').click()")
    assert _evaluate(
        drive, "document.getElementById('pk-primary-nav').matches(':popover-open')"
    ), f"/pgtestkit/{page} menu popover should open on click at {PHONE}px"
    drive("set", "viewport", str(DESKTOP), str(HEIGHT))
    assert not _evaluate(
        drive, "document.getElementById('pk-primary-nav').matches(':popover-open')"
    ), f"/pgtestkit/{page} menu popover should close when widened to {DESKTOP}px"
