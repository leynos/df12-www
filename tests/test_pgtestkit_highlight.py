"""Tests for pgtestkit's two code palettes and their generated stylesheet."""

from __future__ import annotations

import typing as typ

import pytest

from df12_pages.pgtestkit_highlighting import BlueprintStyle, DraftingStyle
from scripts.generate_pgtestkit_pygments_css import STYLESHEET, build_css
from tests.support.stilyagi_browser import contrast_ratio

if typ.TYPE_CHECKING:
    from pygments.style import Style

#: WCAG 2.2 AA floor for body text.
MIN_CONTRAST = 4.5


def _rgb(colour: str) -> tuple[int, int, int]:
    """Split a six-digit hex colour into its channels."""
    digits = colour.lstrip("#")
    return int(digits[:2], 16), int(digits[2:4], 16), int(digits[4:], 16)


def test_the_syntax_partial_is_what_the_generator_writes() -> None:
    """The committed partial matches the styles, so neither was edited alone."""
    assert STYLESHEET.read_text(encoding="utf-8") == build_css(), (
        f"{STYLESHEET} has drifted from scripts/generate_pgtestkit_pygments_css.py"
    )


@pytest.mark.parametrize("style", [DraftingStyle, BlueprintStyle])
def test_every_token_reads_on_its_ground(style: type[Style]) -> None:
    """Each token colour holds AA contrast on the ground its style names."""
    ground = _rgb(style.background_color)
    faint = {
        str(token): definition["color"]
        for token, definition in style
        if definition["color"]
        and contrast_ratio(_rgb(definition["color"]), ground) < MIN_CONTRAST
    }
    assert not faint, (
        f"{style.__name__} tokens below {MIN_CONTRAST}:1 contrast: {faint}"
    )


def test_both_palettes_colour_the_same_tokens() -> None:
    """One set of rules serves both grounds only if the token maps agree."""
    drafting_tokens = set(DraftingStyle.styles)
    blueprint_tokens = set(BlueprintStyle.styles)
    assert drafting_tokens == blueprint_tokens, (
        "DraftingStyle and BlueprintStyle token sets differ: "
        f"{drafting_tokens ^ blueprint_tokens}"
    )
