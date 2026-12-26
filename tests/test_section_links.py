"""Tests for links between the headings of a split documentation guide.

An upstream guide links to its headings with GitHub's anchors. These tests
check that each form of link reaches the page and anchor the generator
publishes, and that everything that is not such a link is left alone.
"""

from __future__ import annotations

import typing as typ

import pytest
from hypothesis import given
from hypothesis import strategies as st

from df12_pages.generator.models import SectionModel
from df12_pages.generator.renderer import HtmlContentRenderer
from df12_pages.generator.section_links import (
    anchor_headings,
    github_anchor,
    link_section,
    point_links,
    subsection_anchors,
)
from df12_pages.markdown_parser import parse_sections

if typ.TYPE_CHECKING:
    import collections.abc as cabc

GUIDE = """\
# The guide

Start with [setup](#1-setup).

## 1. Setup

### Install `the_tool`

Text.

### Example

#### Deep detail

Text.

## Usage

### Example

#### Deep detail

Text.
"""

RENDERER = HtmlContentRenderer()

#: Lines that, stacked in any order, make prose, code, lists, and tables.
LINES = (
    "",
    "[text](#usage)",
    "Write `a",
    "b` here",
    "`[text](#usage)`",
    "- [text](#usage)",
    "- a stray ` tick",
    "| [text](#usage) | ` |",
    "| - | - |",
    "    [text](#usage)",
    "        [text](#usage)",
    "```",
)


def _addresses(guide: str) -> cabc.Mapping[str, str]:
    """Return the address of each heading in ``guide``."""
    return anchor_headings(guide, "docs/tool").addresses


def _linked(markdown: str) -> str:
    """Render ``markdown`` as part of the guide, with its links replaced."""
    return point_links(RENDERER.markdown(markdown), _addresses(GUIDE))


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("Choose `min_cluster_size`", "choose-min_cluster_size"),
        ("Choose a language with `--locale`", "choose-a-language-with---locale"),
        ("Estate catalogue (Step 1.1)", "estate-catalogue-step-11"),
        ("See the tool's own **warnings**", "see-the-tools-own-warnings"),
        ("Read [the guide](https://example.com)", "read-the-guide"),
    ],
)
def test_an_anchor_matches_the_one_github_gives(heading: str, anchor: str) -> None:
    """Punctuation goes, while underscores and repeated hyphens stay."""
    assert github_anchor(heading) == anchor


@pytest.mark.parametrize(
    ("anchor", "address"),
    [
        ("the-guide", "/docs/tool/introduction.html"),
        ("1-setup", "/docs/tool/setup.html"),
        ("install-the_tool", "/docs/tool/setup.html#setup-install-the-tool"),
        ("Usage", "/docs/tool/usage.html"),
        ("example", "/docs/tool/setup.html#setup-example"),
        ("example-1", "/docs/tool/usage.html#usage-example"),
        ("deep-detail", "/docs/tool/setup.html#deep-detail"),
        ("deep-detail-1", "/docs/tool/usage.html#deep-detail-1"),
    ],
)
def test_a_link_reaches_the_page_that_holds_its_heading(
    anchor: str, address: str
) -> None:
    """Every heading level has an address, and repeated headings stay distinct."""
    assert _linked(f"[text](#{anchor})") == f'<p><a href="{address}">text</a></p>'


def test_a_reference_definition_is_rewritten() -> None:
    """A link defined apart from its text reaches the same address."""
    linked = _linked("See [usage].\n\n[usage]: #usage")

    assert linked == '<p>See <a href="/docs/tool/usage.html">usage</a>.</p>'


def test_an_anchor_outside_ascii_is_found() -> None:
    """A link may give the anchor's letters as they are or percent-encoded."""
    addresses = _addresses("## Café\n\nText")

    for anchor in ("café", "caf%C3%A9"):
        linked = point_links(f'<a href="#{anchor}">', addresses)
        assert linked == f'<a href="{addresses["café"]}">'


def test_link_text_may_hold_code() -> None:
    """Code in a link's text does not hide the link."""
    linked = _linked("[`run`](#usage)")

    assert linked == '<p><a href="/docs/tool/usage.html"><code>run</code></a></p>'


@pytest.mark.parametrize(
    "text",
    [
        "[gone](#no-such-heading)",
        "[elsewhere](https://example.com/#usage)",
        "[file](other.md#usage)",
        "Write `[text](#usage)` to link.",
        'Write `<a href="#usage">` to link.',
        "    [text](#usage)",
        "```markdown\n[text](#usage)\n```",
        "```html\n<a href='#usage'>text</a>\n```",
        "Write `sample\n| [text](#usage)\nend` here.",
        "Write `sample\n- [text](#usage)\nend` here.",
    ],
)
def test_other_text_is_left_alone(text: str) -> None:
    """Only a link to a heading of this document has an address to give."""
    assert _linked(text) == RENDERER.markdown(text)


@given(lines=st.lists(st.sampled_from(LINES), max_size=6))
def test_only_the_target_of_a_link_changes(lines: list[str]) -> None:
    """However code and prose are mixed, a sample of a link is never altered."""
    rendered = RENDERER.markdown("\n".join(lines))

    linked = point_links(rendered, _addresses(GUIDE))

    assert linked == rendered.replace(
        '<a href="#usage">', '<a href="/docs/tool/usage.html">'
    )


def test_every_part_of_a_section_is_linked() -> None:
    """Whichever layout shows the section, its links are the published ones."""
    link = '<a href="#usage">text</a>'
    section = SectionModel(
        title="Setup",
        short_title="Setup",
        slug="setup",
        order=1,
        layout="default",
        intro_html=link,
        default_html=link,
        numbered_steps=[
            {
                "title": "Step",
                "number": 1,
                "html": link,
                "anchor": "setup-step-1",
                "content_anchor": "setup-step",
            }
        ],
        split_panel={"primary_html": link, "secondary_html": link},
        subsections=[{"title": "Step", "anchor": "setup-step", "html": link}],
        toc_items=[],
    )

    linked = link_section(section, _addresses(GUIDE))

    assert str(linked) == str(section).replace("#usage", "/docs/tool/usage.html")


def test_fenced_code_holds_no_headings() -> None:
    """A comment in a code sample is neither anchored nor given an address."""
    guide = "## Setup\n\n```sh\n#### Usage\n```\n"

    document = anchor_headings(guide, "docs/tool")

    assert document.markdown == guide
    assert set(document.addresses) == {"setup"}


def test_a_real_introduction_is_not_mistaken_for_the_opening_prose() -> None:
    """Prose above the first section has a page of its own, named the same."""
    addresses = _addresses("# Guide\n\nProse.\n\n## Introduction\n\nText")

    assert addresses["introduction"] == "/docs/tool/introduction-2.html"


def test_a_deep_heading_is_given_its_github_anchor() -> None:
    """The page templates anchor only the second and third levels."""
    lines = anchor_headings(GUIDE, "docs/tool").markdown.splitlines()

    assert '#### <span id="deep-detail"></span>Deep detail' in lines
    assert '#### <span id="deep-detail-1"></span>Deep detail' in lines


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("Use Run", "use-run-2"),
        ("Use", "use-2"),
        ("Use step 1", "use-step-1-2"),
        ("Footer", "footer-2"),
    ],
)
def test_a_deep_heading_avoids_the_ids_its_page_has(heading: str, anchor: str) -> None:
    """A deep heading never takes the id of a subsection or a page element."""
    guide = f"## 1. Use\n\n#### {heading}\n\nText\n\n### Run\n\nText"

    document = anchor_headings(guide, "docs/tool")

    assert f'#### <span id="{anchor}"></span>{heading}' in document.markdown
    address = document.addresses[github_anchor(heading)]
    assert address == f"/docs/tool/use.html#{anchor}"
    assert document.addresses["run"] == "/docs/tool/use.html#use-run"


@given(titles=st.lists(st.sampled_from(["A", "a", "A!", "B c", "é"]), min_size=1))
def test_every_subsection_has_its_own_anchor(titles: list[str]) -> None:
    """However alike their titles, no two subsections share an anchor."""
    body = "\n\n".join(f"### {title}\n\nText" for title in titles)
    [section] = parse_sections(f"## Use\n\n{body}\n")

    anchors = subsection_anchors(section)

    assert len(anchors) == len(titles)
    assert len(set(anchors)) == len(anchors)
