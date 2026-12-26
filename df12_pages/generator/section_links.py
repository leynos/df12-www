r"""Point a document's links to its own headings at the published pages.

An upstream guide is one file, and its author links to a heading with the
anchor GitHub gives it: ``[Errors](#handle-errors)``. The generator splits that
file into a page for each second-level heading and names anchors its own way,
so the same link would find nothing. :func:`link_headings` rewrites the
markdown before it is split. Each such link becomes the address of the page and
anchor that now hold the heading, and each heading below the third level, which
the page templates give no anchor, is given its GitHub one, or a numbered form
of it if the page already uses that name.

A link to a heading the document does not have is left as it is, because there
is no right address to give it.

Example
-------
>>> guide = "## Setup\n\nSee [errors](#errors).\n\n## Errors\n\nText\n"
>>> link_headings(guide, "docs/tool").splitlines()[2]
'See [errors](/docs/tool/errors.html).'
"""

from __future__ import annotations

import collections
import itertools
import re
import typing as typ
from urllib.parse import unquote

from df12_pages.doc_addresses import section_url
from df12_pages.generator.prose_blocks import prose_blocks
from df12_pages.markdown_parser import SECTION_PATTERN, parse_sections

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from df12_pages.markdown_parser import Section

#: The heading level that opens a page, and the deepest the templates anchor.
_SECTION_LEVEL = 2
_DEEPEST_TEMPLATE_LEVEL = 3

#: The ids the page templates give their own elements on every page.
PAGE_IDS = frozenset(
    {"doc-title", "footer", "main-content", "mobile-sections-label", "site-header"}
)

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_INLINE_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_HTML_TAG = re.compile(r"<[^>]+>")
#: A code span, which is kept, or the target of a link to an anchor. A span may
#: run over several lines, but an escaped backtick does not open one.
_CODE_OR_LINK = re.compile(
    r"(?P<code>(?<![\\`])(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`))"
    r"|(?P<before>\]\(|^[ ]{0,3}\[[^\]\n]+\]:[ \t]*)#(?P<target>[^)\s]+)",
    re.DOTALL | re.MULTILINE,
)


def github_anchor(heading: str) -> str:
    """Return the anchor GitHub derives from a heading's text.

    Parameters
    ----------
    heading : str
        The heading's markdown, without its leading ``#`` marks.

    Returns
    -------
    str
        The anchor, before any suffix that tells repeated headings apart.

    Examples
    --------
    >>> github_anchor("Choose `min_cluster_size`")
    'choose-min_cluster_size'
    >>> github_anchor("Choose a language with `--locale`")
    'choose-a-language-with---locale'
    """
    text = _HTML_TAG.sub("", _INLINE_LINK.sub(r"\1", heading))
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


def subsection_anchors(section: Section) -> list[str]:
    r"""Return the page anchor of each of a section's subsections, in order.

    Parameters
    ----------
    section : Section
        A parsed second-level section.

    Returns
    -------
    list[str]
        One anchor per subsection, each unique within the section.

    Examples
    --------
    >>> [guide] = parse_sections("## Use\n\n### Run it\n\nText\n")
    >>> subsection_anchors(guide)
    ['use-run-it']
    """
    anchors: list[str] = []
    for index, subsection in enumerate(section.subsections, start=1):
        slug = re.sub(r"[^a-z0-9]+", "-", subsection.title.lower()).strip("-")
        base = f"{section.slug}-{slug or f'part-{index}'}"
        anchors.append(_unused(base, anchors))
    return anchors


def _unused(base: str, taken: cabc.Container[str]) -> str:
    """Return ``base``, numbered from two if it is already taken."""
    candidate = base
    suffix = 2
    while candidate in taken:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def link_headings(markdown: str, output_slug: str) -> str:
    r"""Rewrite a document's links to its own headings as published addresses.

    Parameters
    ----------
    markdown : str
        The whole document, before it is split into sections.
    output_slug : str
        The bundle's path beneath the output root.

    Returns
    -------
    str
        The document with its links rewritten and its fourth-level and deeper
        headings anchored. Code is left alone.

    Examples
    --------
    >>> link_headings("## A\n\n[b](#b)\n\n#### B\n", "docs/x").splitlines()
    ['## A', '', '[b](/docs/x/a.html#b)', '', '#### <span id="b"></span>B']
    """
    lines = markdown.split("\n")
    blocks = prose_blocks(lines)
    pages = _HeadingAddresses(markdown, output_slug)
    addresses = _anchor_headings(lines, blocks, pages)
    for block in blocks:
        text = "\n".join(lines[block.start : block.stop])
        lines[block.start : block.stop] = _rewrite_links(text, addresses).split("\n")
    return "\n".join(lines)


def _anchor_headings(
    lines: list[str], blocks: cabc.Iterable[range], pages: _HeadingAddresses
) -> dict[str, str]:
    """Anchor the deep headings in place, and return each heading's address."""
    addresses: dict[str, str] = {}
    seen: collections.Counter[str] = collections.Counter()
    for number in itertools.chain.from_iterable(blocks):
        heading = _HEADING.match(lines[number])
        if heading is None:
            continue
        marks, text = heading.groups()
        base = github_anchor(text)
        anchor = f"{base}-{seen[base]}" if seen[base] else base
        seen[base] += 1
        address = pages.follow(len(marks), base, anchor)
        addresses[anchor] = address
        if len(marks) > _DEEPEST_TEMPLATE_LEVEL:
            fragment = address.partition("#")[2]
            lines[number] = f'{marks} <span id="{fragment}"></span>{text}'
    return addresses


class _HeadingAddresses:
    """Follow a document's headings in order, giving each its address."""

    def __init__(self, markdown: str, output_slug: str) -> None:
        """Start on the first page of the document's sections."""
        sections = parse_sections(markdown)
        # Prose before the first second-level heading becomes a page that no
        # heading opens, so it is where the document starts and never returns.
        headed = len(SECTION_PATTERN.findall(markdown))
        self._output_slug = output_slug
        self._unopened = sections[len(sections) - headed :]
        self._page = sections[0].slug if sections else "introduction"
        self._subsections = _subsection_addresses(sections[0]) if sections else []
        self._taken = _page_ids(sections[0]) if sections else set(PAGE_IDS)

    def follow(self, level: int, base: str, anchor: str) -> str:
        """Return the address of the next heading in the document."""
        if level == _SECTION_LEVEL:
            self._open_section(base)
        page = section_url(self._output_slug, self._page)
        if level <= _SECTION_LEVEL:
            return page
        if level > _DEEPEST_TEMPLATE_LEVEL:
            fragment = _unused(anchor, self._taken)
            self._taken.add(fragment)
            return f"{page}#{fragment}"
        for index, (name, fragment) in enumerate(self._subsections):
            if name == base:
                del self._subsections[: index + 1]
                return f"{page}#{fragment}"
        return page

    def _open_section(self, base: str) -> None:
        """Move to the next section with this heading."""
        for index, section in enumerate(self._unopened):
            if github_anchor(section.title) == base:
                del self._unopened[: index + 1]
                self._page = section.slug
                self._subsections = _subsection_addresses(section)
                self._taken = _page_ids(section)
                return


def _subsection_addresses(section: Section) -> list[tuple[str, str]]:
    """Pair each subsection's GitHub anchor with its anchor on the page."""
    names = [github_anchor(subsection.title) for subsection in section.subsections]
    return list(zip(names, subsection_anchors(section), strict=True))


def _page_ids(section: Section) -> set[str]:
    """Return the ids a section's page has before its deep headings get any."""
    anchors = subsection_anchors(section)
    steps = {f"{section.slug}-step-{number}" for number in range(1, len(anchors) + 1)}
    return {section.slug, *PAGE_IDS, *anchors, *steps}


def _rewrite_links(text: str, addresses: cabc.Mapping[str, str]) -> str:
    """Return a block with links to known headings given their addresses."""

    def _rewrite(match: re.Match[str]) -> str:
        """Keep a code span, and rewrite the target of a link."""
        if match["code"]:
            return match["code"]
        target = match["target"]
        address = addresses.get(unquote(target).lower(), f"#{target}")
        return f"{match['before']}{address}"

    return _CODE_OR_LINK.sub(_rewrite, text)
