r"""Point a document's links to its own headings at the published pages.

An upstream guide is one file, and its author links to a heading with the
anchor GitHub gives it: ``[Errors](#handle-errors)``. The generator splits that
file into a page for each second-level heading and names anchors its own way,
so the same link would find nothing. Two steps put that right:

- :func:`anchor_headings` reads the markdown before it is split, and records
  the address of the page and anchor that will hold each heading. The page
  templates give headings below the third level no anchor, so each is given its
  GitHub one, or a numbered form of it if the page already uses that name.
- :func:`link_section` replaces the links once a section is rendered. By then
  the renderer has settled what is a link and what is a sample of one, and
  code, being escaped, holds no link to replace.

A link to a heading the document does not have is left as it is, because there
is no right address to give it.

Example
-------
>>> guide = "## Setup\n\nText\n\n## Errors\n\nText\n"
>>> addresses = anchor_headings(guide, "docs/tool").addresses
>>> point_links('See <a href="#errors">errors</a>.', addresses)
'See <a href="/docs/tool/errors.html">errors</a>.'
"""

from __future__ import annotations

import collections
import dataclasses as dc
import html
import re
import typing as typ
from urllib.parse import unquote

from df12_pages.doc_addresses import section_url
from df12_pages.markdown_parser import SECTION_PATTERN, parse_sections

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from df12_pages.generator.models import SectionModel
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
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
#: The target of a rendered link to an anchor on its own page.
_ANCHOR_LINK = re.compile(
    r"""(?P<before><a\b[^>]*?\shref=(?P<quote>["']))#(?P<target>.+?)(?=(?P=quote))"""
)


class AnchoredDocument(typ.NamedTuple):
    """A document whose headings can be linked to once it is split.

    Attributes
    ----------
    markdown : str
        The document, with its fourth-level and deeper headings anchored.
    addresses : Mapping[str, str]
        The published address of each heading, by its GitHub anchor.
    """

    markdown: str
    addresses: cabc.Mapping[str, str]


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


def anchor_headings(markdown: str, output_slug: str) -> AnchoredDocument:
    r"""Give every heading of a document an address on the published site.

    Parameters
    ----------
    markdown : str
        The whole document, before it is split into sections.
    output_slug : str
        The bundle's path beneath the output root.

    Returns
    -------
    AnchoredDocument
        The document with its deep headings anchored, and the addresses.

    Examples
    --------
    >>> document = anchor_headings("## A\n\n#### B\n", "docs/x")
    >>> document.markdown.splitlines()
    ['## A', '', '#### <span id="b"></span>B']
    >>> document.addresses["b"]
    '/docs/x/a.html#b'
    """
    lines = markdown.split("\n")
    pages = _HeadingAddresses(markdown, output_slug)
    addresses: dict[str, str] = {}
    seen: collections.Counter[str] = collections.Counter()
    for number in _unfenced_lines(lines):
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
    return AnchoredDocument("\n".join(lines), addresses)


def link_section(
    section: SectionModel, addresses: cabc.Mapping[str, str]
) -> SectionModel:
    """Return a rendered section with its links to headings pointed at pages.

    Parameters
    ----------
    section : SectionModel
        The section, with its markdown already converted to HTML.
    addresses : Mapping[str, str]
        The addresses from :func:`anchor_headings`.

    Returns
    -------
    SectionModel
        A copy of the section in which every piece of HTML has been through
        :func:`point_links`.
    """
    return dc.replace(
        section,
        intro_html=point_links(section.intro_html, addresses),
        default_html=point_links(section.default_html, addresses),
        numbered_steps=[
            {**step, "html": point_links(step["html"], addresses)}
            for step in section.numbered_steps
        ],
        split_panel={
            name: point_links(panel, addresses)
            for name, panel in section.split_panel.items()
        },
        subsections=[
            {**block, "html": point_links(block["html"], addresses)}
            for block in section.subsections
        ],
    )


def point_links(rendered: str, addresses: cabc.Mapping[str, str]) -> str:
    """Return HTML with its links to known headings given their addresses.

    Parameters
    ----------
    rendered : str
        HTML converted from part of the document.
    addresses : Mapping[str, str]
        The addresses from :func:`anchor_headings`.

    Returns
    -------
    str
        The HTML, with links to unknown anchors left as they are.

    Examples
    --------
    >>> point_links('<a href="#b">b</a>', {"b": "/docs/x/a.html#b"})
    '<a href="/docs/x/a.html#b">b</a>'
    """

    def _point(match: re.Match[str]) -> str:
        """Replace the target if its heading is known."""
        anchor = unquote(html.unescape(match["target"])).lower()
        address = addresses.get(anchor)
        return match[0] if address is None else f"{match['before']}{address}"

    return _ANCHOR_LINK.sub(_point, rendered)


def _unfenced_lines(lines: cabc.Sequence[str]) -> list[int]:
    """Return the numbers of the lines that are not part of a fenced block."""
    unfenced: list[int] = []
    fence = ""
    for number, line in enumerate(lines):
        match = _FENCE.match(line)
        if fence:
            closes = match and match[1].startswith(fence) and not match[2].strip()
            fence = "" if closes else fence
        elif match and "`" not in match[2]:
            fence = match[1]
        else:
            unfenced.append(number)
    return unfenced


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
