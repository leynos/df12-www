"""Unit tests for the wireframe build tests' text checks.

The panel cases render through the real highlight filter, so they hold the
comparison to what a reader sees, not to the sample text alone.
"""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup, Tag

from df12_pages.jinja_highlight import highlight_code
from tests.support.wireframe_checks import panel_is_run_of, unexpected_versions

#: A sample with a Rust raw string, whose leading and trailing spaces are part
#: of the value. Written with explicit newlines so no editor trims the space.
_RAW_STRING_SAMPLE = (
    "fn main() {\n"
    "    // ANCHOR: body\n"
    '    let text = r#"first \n'
    '  second"#;\n'
    "\n"
    '    println!("{text}");\n'
    "    // ANCHOR_END: body\n"
    "}\n"
)


def _rendered_panel(excerpt: str) -> str:
    """Return the text a reader sees once ``excerpt`` is highlighted."""
    html = highlight_code(excerpt, "rust", "wf-syntax")
    code = BeautifulSoup(str(html), "html.parser").select_one("pre")
    assert isinstance(code, Tag)
    return code.get_text()


@pytest.mark.parametrize(
    ("excerpt", "matches"),
    [
        pytest.param(
            '    let text = r#"first \n  second"#;\n\n    println!("{text}");',
            True,
            id="unchanged",
        ),
        pytest.param(
            '    let text = r#"first \n second"#;\n\n    println!("{text}");',
            False,
            id="raw-string-indent",
        ),
        pytest.param(
            '    let text = r#"first\n  second"#;\n\n    println!("{text}");',
            False,
            id="raw-string-trailing-space",
        ),
        pytest.param(
            '    let text = r#"first \n  second"#;\n    println!("{text}");',
            False,
            id="blank-line-dropped",
        ),
    ],
)
def test_a_panel_is_held_to_its_sample_verbatim(excerpt: str, matches: bool) -> None:  # noqa: FBT001 - parametrized expectation
    """A panel matches its sample only when the run's relative layout is kept."""
    assert panel_is_run_of(_rendered_panel(excerpt), _RAW_STRING_SAMPLE) is matches


@pytest.mark.parametrize(
    ("blank", "matches"),
    [
        pytest.param("", True, id="empty-line"),
        pytest.param("  ", False, id="whitespace-only-line"),
    ],
)
def test_a_blanked_line_in_a_raw_string_is_a_difference(
    blank: str,
    matches: bool,  # noqa: FBT001 - parametrized expectation
) -> None:
    """The highlighter's dedent blanks a whitespace-only line, which is lossy."""
    body = f'    let text = r#"first\n{blank}\nsecond"#;'
    sample = f"fn main() {{\n    // ANCHOR: body\n{body}\n    // ANCHOR_END: body\n}}\n"
    assert panel_is_run_of(_rendered_panel(body), sample) is matches


@pytest.mark.parametrize(
    ("blank", "matches"),
    [
        pytest.param("", True, id="empty-line"),
        pytest.param("    ", False, id="line-of-the-margin"),
        pytest.param("      ", False, id="line-past-the-margin"),
    ],
)
def test_a_blanked_line_is_a_difference_at_any_margin(
    blank: str,
    matches: bool,  # noqa: FBT001 - parametrized expectation
) -> None:
    """A whitespace-only line equal to the run's margin still keeps its spaces."""
    body = f'    let text = r#"first\n{blank}\n    second"#;'
    sample = f"fn main() {{\n    // ANCHOR: body\n{body}\n    // ANCHOR_END: body\n}}\n"
    assert panel_is_run_of(_rendered_panel(body), sample) is matches


@pytest.mark.parametrize(
    ("text", "unexpected"),
    [
        pytest.param("Add wireframe 0.4.0-alpha1.", set(), id="documented"),
        pytest.param(
            "Add wireframe 0.4.0-alpha2.", {"0.4.0-alpha2"}, id="other-prerelease"
        ),
        pytest.param("Add wireframe 0.4.0 today.", {"0.4.0"}, id="bare-release"),
        pytest.param("Then 0.4.0-alpha1.2 ships.", {"0.4.0-alpha1.2"}, id="dotted"),
        pytest.param("Check out v0.4.0-alpha1 first.", set(), id="documented-tag"),
        pytest.param(
            "Check out v0.4.0-alpha2 first.", {"0.4.0-alpha2"}, id="other-tag"
        ),
    ],
)
def test_a_version_is_compared_whole(text: str, unexpected: set[str]) -> None:
    """A prerelease is part of the version, so another one is not allowed."""
    assert unexpected_versions(text, {"0.4.0-alpha1"}) == unexpected
