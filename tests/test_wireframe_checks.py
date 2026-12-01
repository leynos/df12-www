"""Unit tests for the wireframe build tests' text checks.

The panel cases render through the real highlight filter, so they hold the
comparison to what a reader sees, not to the sample text alone.
"""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup, Tag

from df12_pages.jinja_highlight import highlight_code
from tests.support.wireframe_checks import (
    panel_is_run_of,
    unexpected_page_versions,
    unexpected_versions,
)

#: A sample with a Rust raw string at the margin, whose leading and trailing
#: spaces are part of its value. Written with explicit newlines so no editor
#: trims the space.
_RAW_STRING_SAMPLE = (
    "// ANCHOR: body\n"
    'const TEXT: &str = r#"first \n'
    '  second"#;\n'
    "\n"
    "const COUNT: u8 = 1;\n"
    "// ANCHOR_END: body\n"
)


def _rendered_panel(excerpt: str) -> str:
    """Return the text a reader sees once ``excerpt`` is highlighted."""
    html = highlight_code(excerpt, "rust", "wf-syntax")
    code = BeautifulSoup(str(html), "html.parser").select_one("pre")
    assert isinstance(code, Tag)
    return code.get_text()


def _in_function(body: str) -> str:
    """Return a sample that holds ``body`` as an anchored run inside a function."""
    return f"fn main() {{\n    // ANCHOR: body\n{body}\n    // ANCHOR_END: body\n}}\n"


@pytest.mark.parametrize(
    ("excerpt", "matches"),
    [
        pytest.param(
            'const TEXT: &str = r#"first \n  second"#;\n\nconst COUNT: u8 = 1;',
            True,
            id="unchanged",
        ),
        pytest.param(
            'const TEXT: &str = r#"first \n second"#;\n\nconst COUNT: u8 = 1;',
            False,
            id="raw-string-indent",
        ),
        pytest.param(
            'const TEXT: &str = r#"first\n  second"#;\n\nconst COUNT: u8 = 1;',
            False,
            id="raw-string-trailing-space",
        ),
        pytest.param(
            'const TEXT: &str = r#"first \n  second"#;\nconst COUNT: u8 = 1;',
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
    body = f'const TEXT: &str = r#"first\n{blank}\nsecond"#;'
    sample = f"// ANCHOR: body\n{body}\n// ANCHOR_END: body\n"
    assert panel_is_run_of(_rendered_panel(body), sample) is matches


@pytest.mark.parametrize(
    ("body", "matches"),
    [
        pytest.param(
            '    let text = r#"first\n\n    second"#;', False, id="raw-string-run"
        ),
        pytest.param(
            '    let text = r#"first\n    \n    second"#;',
            False,
            id="raw-string-with-a-line-of-the-margin",
        ),
        pytest.param(
            '    let bytes = br#"first\n    second"#;', False, id="byte-raw-string-run"
        ),
        pytest.param(
            '    let text = cr#"first\n    second"#;', False, id="c-raw-string-run"
        ),
        pytest.param(
            '    let text = r#"one line"#;\n\n    let n = 1;',
            True,
            id="raw-string-closed-on-its-line",
        ),
        pytest.param(
            '    let app = build().expect("builder");\n\n    let n = 1;',
            True,
            id="ordinary-code",
        ),
        pytest.param(
            '    // Example delimiter: r#"\n    let n = 1;',
            True,
            id="raw-opener-in-comment",
        ),
        pytest.param(
            '    let text = "first\n    second";',
            False,
            id="ordinary-multiline-string",
        ),
        pytest.param(
            '    let text = cr"first\n    second";',
            False,
            id="c-raw-without-hashes",
        ),
        pytest.param(
            '    let text = r"ends with a backslash\\";\n    let n = 1;',
            True,
            id="raw-backslash-before-closing-quote",
        ),
        pytest.param(
            "    let quote = '\"';\n    let n = 1;",
            True,
            id="quote-character-literal",
        ),
        pytest.param(
            '    /* outer /* inner */ r#" is still a comment */\n    let n = 1;',
            True,
            id="nested-comment-delimiter",
        ),
    ],
)
def test_a_margin_cannot_be_removed_from_a_raw_string(
    body: str,
    matches: bool,  # noqa: FBT001 - parametrized expectation
) -> None:
    """Dedenting a run changes a raw string that runs on, so it never matches."""
    assert panel_is_run_of(_rendered_panel(body), _in_function(body)) is matches


def test_a_window_inside_a_multiline_string_keeps_its_indent() -> None:
    """A panel cannot dedent a run that begins after the string opener."""
    sample = 'const TEXT: &str = r#"first\n    second\n    third\n"#;\n'
    assert not panel_is_run_of(_rendered_panel("second\nthird"), sample)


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
        pytest.param("Wireframe 1.2.3 ships.", {"1.2.3"}, id="major-release"),
        pytest.param("Wireframe v2.0.0-rc1 ships.", {"2.0.0-rc1"}, id="major-tag"),
    ],
)
def test_a_version_is_compared_whole(text: str, unexpected: set[str]) -> None:
    """A prerelease is part of the version, so another one is not allowed."""
    assert unexpected_versions(text, {"0.4.0-alpha1"}) == unexpected


def test_old_release_is_allowed_only_in_its_own_context() -> None:
    """An installation sentence cannot borrow a migration exception nearby."""
    release = "0.4.0-alpha1"
    mxd_release = "0.3.0"
    assert not unexpected_page_versions("Moving from 0.3.0?", release, mxd_release)
    assert unexpected_page_versions(
        "Install wireframe 0.3.0. Moving from 0.3.0?", release, mxd_release
    ) == {"0.3.0"}
    assert not unexpected_page_versions(
        "mxd depends on wireframe 0.3.0.", release, mxd_release
    )
