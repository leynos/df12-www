"""Tests for links between the headings of a split documentation guide.

An upstream guide links to its headings with GitHub's anchors. These tests
check that each form of link reaches the page and anchor the generator
publishes, and that everything that is not such a link is left alone.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from df12_pages.generator.section_links import (
    github_anchor,
    link_headings,
    subsection_anchors,
)
from df12_pages.markdown_parser import parse_sections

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


def _linked(link: str) -> str:
    """Return ``link`` as it reads at the end of the linked guide."""
    return link_headings(f"{GUIDE}\n{link}\n", "docs/tool").splitlines()[-1]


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
    assert _linked(f"[text](#{anchor})") == f"[text]({address})"


def test_a_reference_definition_is_rewritten() -> None:
    """A link defined apart from its text reaches the same address."""
    assert _linked("[usage]: #usage") == "[usage]: /docs/tool/usage.html"


def test_link_text_may_hold_code() -> None:
    """Code in a link's text does not hide the link."""
    assert _linked("[`run`](#usage)") == "[`run`](/docs/tool/usage.html)"


@pytest.mark.parametrize(
    "text",
    [
        "[gone](#no-such-heading)",
        "[elsewhere](https://example.com/#usage)",
        "[file](other.md#usage)",
        "Write `[text](#usage)` to link.",
    ],
)
def test_other_text_is_left_alone(text: str) -> None:
    """Only a link to a heading of this document has an address to give."""
    assert _linked(text) == text


def test_fenced_code_is_left_alone() -> None:
    """A code sample keeps its links, and its comments are not headings."""
    fence = "```markdown\n#### Usage\n[text](#usage)\n```"
    guide = f"## Setup\n\n{fence}\n\n## Usage\n\nText"

    assert link_headings(guide, "docs/tool") == guide


def test_a_real_introduction_is_not_mistaken_for_the_opening_prose() -> None:
    """Prose above the first section has a page of its own, named the same."""
    guide = "# Guide\n\nProse.\n\n## Introduction\n\n[top](#introduction)"

    linked = link_headings(guide, "docs/tool")

    assert linked.endswith("[top](/docs/tool/introduction-2.html)")


def test_a_deep_heading_is_given_its_github_anchor() -> None:
    """The page templates anchor only the second and third levels."""
    lines = link_headings(GUIDE, "docs/tool").splitlines()

    assert '#### <span id="deep-detail"></span>Deep detail' in lines
    assert '#### <span id="deep-detail-1"></span>Deep detail' in lines


@given(titles=st.lists(st.sampled_from(["A", "a", "A!", "B c", "é"]), min_size=1))
def test_every_subsection_has_its_own_anchor(titles: list[str]) -> None:
    """However alike their titles, no two subsections share an anchor."""
    body = "\n\n".join(f"### {title}\n\nText" for title in titles)
    [section] = parse_sections(f"## Use\n\n{body}\n")

    anchors = subsection_anchors(section)

    assert len(anchors) == len(titles)
    assert len(set(anchors)) == len(anchors)
