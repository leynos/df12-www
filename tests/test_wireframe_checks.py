"""Unit tests for the wireframe build tests' text checks.

The panel cases render through the real highlight filter, so they hold the
comparison to what a reader sees, not to the sample text alone.
"""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup, Tag
from hypothesis import given
from hypothesis import strategies as st

from df12_pages.jinja_highlight import highlight_code
from tests.support.wireframe_checks import (
    panel_is_run_of,
    proposal_link_is_labelled,
    unexpected_checkout_versions,
    unexpected_page_versions,
    unexpected_versions,
    version_reference_blocks,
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
    assert isinstance(code, Tag), f"highlight omitted pre for {excerpt!r}"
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
    assert panel_is_run_of(_rendered_panel(excerpt), _RAW_STRING_SAMPLE) is matches, (
        f"unexpected match for {excerpt!r}"
    )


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
    assert panel_is_run_of(_rendered_panel(body), sample) is matches, (
        f"unexpected match for {body!r}"
    )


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
    assert panel_is_run_of(_rendered_panel(body), _in_function(body)) is matches, (
        f"unexpected match for {body!r}"
    )


def test_a_window_inside_a_multiline_string_keeps_its_indent() -> None:
    """A panel cannot dedent a run that begins after the string opener."""
    sample = 'const TEXT: &str = r#"first\n    second\n    third\n"#;\n'
    assert not panel_is_run_of(_rendered_panel("second\nthird"), sample), (
        "the excerpt lost indentation inside the raw string"
    )


def test_an_anchor_looking_line_inside_a_raw_string_is_literal_content() -> None:
    """Dropping anchor-looking string text changes the value of the sample."""
    source = 'let text = r#"first\n// ANCHOR: note\nlast"#;'
    changed = 'let text = r#"first\nlast"#;'
    assert panel_is_run_of(_rendered_panel(source), source), (
        "the complete raw string did not match its sample"
    )
    assert not panel_is_run_of(_rendered_panel(changed), source), (
        "an anchor-looking line was dropped from the raw string"
    )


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
    assert unexpected_versions(text, {"0.4.0-alpha1"}) == unexpected, text


def test_old_release_is_allowed_only_in_its_own_context() -> None:
    """An installation sentence cannot borrow a migration exception nearby."""
    release = "0.4.0-alpha1"
    mxd_release = "0.3.0"
    assert not unexpected_page_versions("Moving from 0.3.0?", release, mxd_release), (
        "migration reference was rejected"
    )
    assert unexpected_page_versions(
        "Install wireframe 0.3.0. Moving from 0.3.0?", release, mxd_release
    ) == {"0.3.0"}, "installation borrowed the migration exception"
    assert not unexpected_page_versions(
        "mxd depends on wireframe 0.3.0.", release, mxd_release
    ), "mxd release reference was rejected"


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        pytest.param(
            '<div><p>Proposed</p><p><a href="/docs/rfcs/a">RFC</a></p></div>',
            False,
            id="unrelated-sibling",
        ),
        pytest.param(
            '<div class="wf-proposal"><p><a href="/docs/rfcs/a">RFC</a></p></div>',
            False,
            id="unlabelled-container",
        ),
        pytest.param(
            '<p>Proposed <a href="/docs/rfcs/a">RFC</a></p>',
            True,
            id="own-paragraph",
        ),
        pytest.param(
            (
                '<div class="wf-proposal"><p class="wf-proposal__label">Proposed</p>'
                '<p><a href="/docs/rfcs/a">RFC</a></p></div>'
            ),
            True,
            id="shared-visible-label",
        ),
        pytest.param(
            (
                '<div class="wf-proposal"><p class="wf-proposal__label" hidden>'
                'Proposed</p><p><a href="/docs/rfcs/a">RFC</a></p></div>'
            ),
            False,
            id="shared-hidden-label",
        ),
    ],
)
def test_a_proposal_label_belongs_to_the_link_or_its_status_container(
    html: str, *, expected: bool
) -> None:
    """A sibling or an empty proposal container cannot label an RFC link."""
    link = BeautifulSoup(html, "html.parser").select_one("a")
    assert isinstance(link, Tag), f"no RFC link in {html}"
    assert proposal_link_is_labelled(link) is expected, html


@pytest.mark.parametrize(
    "hide",
    [
        "hidden",
        'aria-hidden="true"',
        'style="display: none"',
        'style="visibility: hidden"',
    ],
)
def test_a_hidden_wrapper_cannot_supply_a_proposal_label(hide: str) -> None:
    """A designated label needs a visible path to its proposal container."""
    soup = BeautifulSoup(
        f'<div class="wf-proposal"><div {hide}>'
        '<p class="wf-proposal__label">Proposed</p></div>'
        '<p><a href="/docs/rfcs/a">RFC</a></p></div>',
        "html.parser",
    )
    link = soup.select_one("a")
    assert isinstance(link, Tag), f"no RFC link with wrapper {hide}"
    assert not proposal_link_is_labelled(link), (
        f"label wrapper {hide} was treated as visible"
    )


@pytest.mark.parametrize(
    ("command", "unexpected"),
    [
        pytest.param("git checkout v0.4.0-alpha1", set(), id="pinned-checkout"),
        pytest.param("git checkout v0.3.0", {"0.3.0"}, id="old-checkout"),
        pytest.param("git checkout v0.3.\\\n0", {"0.3.0"}, id="continued-version"),
        pytest.param("cargo add wireframe@=0.4.0-alpha1", set(), id="pinned-cargo"),
        pytest.param("cargo add wireframe@0.3.0", {"0.3.0"}, id="old-cargo"),
        pytest.param("npm install other@3.2.1", set(), id="unrelated-tool"),
        pytest.param("git checkout \\\nv0.3.0", {"0.3.0"}, id="continued-checkout"),
        pytest.param("cargo add wireframe@\\\n0.3.0", {"0.3.0"}, id="continued-cargo"),
    ],
)
def test_command_panels_name_only_the_documented_release(
    command: str, unexpected: set[str]
) -> None:
    """Prose filtering leaves command panels intact for release validation."""
    html = (
        '<main><figure class="wf-code" data-wf-sample="Cargo.toml">'
        '<pre><code>bincode = "2.0.1"</code></pre></figure>'
        '<figure class="wf-code wf-code--command"><pre><code>'
        f"{command}\n</code></pre></figure></main>"
    )
    main = BeautifulSoup(html, "html.parser").select_one("main")
    assert isinstance(main, Tag), f"no main in {html}"
    panel_count = len(main.select(".wf-code"))
    assert not list(version_reference_blocks(main)), html
    assert unexpected_checkout_versions(main, "0.4.0-alpha1") == unexpected, html
    assert len(main.select(".wf-code")) == panel_count, (
        "prose scan removed a code panel"
    )


@given(
    version=st.tuples(
        st.integers(min_value=0, max_value=9),
        st.integers(min_value=0, max_value=20),
        st.integers(min_value=0, max_value=20),
        st.sampled_from(("", "-alpha1", "-rc2.1")),
    ),
    tagged=st.booleans(),
)
def test_version_boundaries_hold_for_numeric_releases(
    version: tuple[int, int, int, str], *, tagged: bool
) -> None:
    """An exact release or tag passes; a changed major or suffix does not."""
    major, minor, patch, suffix = version
    release = f"{major}.{minor}.{patch}{suffix}"
    prefix = "v" if tagged else ""
    assert not unexpected_versions(f"wireframe {prefix}{release}.", {release}), (
        f"exact release {prefix}{release} was rejected"
    )
    changed_major = f"{major + 1}.{minor}.{patch}{suffix}"
    assert unexpected_versions(f"wireframe {prefix}{changed_major}.", {release}) == {
        changed_major
    }, f"major change from {release} to {changed_major} was accepted"
    changed_suffix = (
        f"{major}.{minor}.{patch}{'-rc2.1' if suffix != '-rc2.1' else '-alpha1'}"
    )
    assert unexpected_versions(f"wireframe {prefix}{changed_suffix}.", {release}) == {
        changed_suffix
    }, f"suffix change from {release} to {changed_suffix} was accepted"


@given(
    margin=st.integers(min_value=1, max_value=8),
    name=st.text(alphabet="abcdefghijklmnpqrstuvwxyz", min_size=1, max_size=8),
    value=st.integers(min_value=0, max_value=9999),
)
def test_ordinary_sample_windows_keep_common_indentation(
    margin: int, name: str, value: int
) -> None:
    """Presentation dedent still accepts consecutive ordinary code lines."""
    indent = " " * margin
    body = f"{indent}let {name} = {value};\n{indent}let next = {name} + 1;"
    source = (
        f"fn main() {{\n{indent}// ANCHOR: run\n{body}\n{indent}// ANCHOR_END: run\n}}"
    )
    assert panel_is_run_of(_rendered_panel(body), source), (
        f"ordinary indented panel did not match {source!r}"
    )


@given(
    first=st.text(alphabet="abcdefghijklmnopqrstuvwxy", min_size=1, max_size=12),
    second=st.text(alphabet="abcdefghijklmnopqrstuvwxy", min_size=1, max_size=12),
)
def test_mutating_a_multiline_raw_literal_is_rejected(first: str, second: str) -> None:
    """A changed character inside a generated raw literal changes the panel."""
    source = f'let text = r#"{first}\n  {second}"#;'
    changed = f'let text = r#"{first}\n  z{second[1:]}"#;'
    assert panel_is_run_of(_rendered_panel(source), source), (
        f"unchanged raw literal did not match {source!r}"
    )
    assert not panel_is_run_of(_rendered_panel(changed), source), (
        f"changed raw literal matched {source!r}"
    )
