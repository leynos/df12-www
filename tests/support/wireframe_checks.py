"""Text checks the wireframe build tests share, kept apart so each is tested.

``panel_is_run_of`` holds a rendered code panel to the sample lines it was cut
from. ``unexpected_versions`` finds versions outside an explicit set, and
``unexpected_page_versions`` applies the site's prose exceptions. The
checks are pure, so their unit tests need no site build.
"""

from __future__ import annotations

import re
import typing as typ

from bs4 import NavigableString, Tag
from pygments import lex
from pygments.lexers.rust import RustLexer
from pygments.token import String

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: An mdBook-style anchor line, in a Rust or TOML comment.
_ANCHOR_RE = re.compile(r"^\s*(?://|#)\s*ANCHOR(?:_END)?:")


def _code_lines(text: str) -> list[str]:
    """Drop genuine anchor comments, preserving anchor text inside literals."""
    lines = text.split("\n")
    in_literal = _multiline_literal_lines(lines)
    return [
        line
        for line, literal in zip(lines, in_literal, strict=True)
        if literal or not _ANCHOR_RE.match(line)
    ]


def _common_prefix(strings: list[str]) -> str:
    """Return the longest prefix every string in ``strings`` shares."""
    if not strings:
        return ""
    shortest, longest = min(strings), max(strings)
    for index, char in enumerate(shortest):
        if char != longest[index]:
            return shortest[:index]
    return shortest


#: Pygments recognises Rust raw and ordinary strings, character literals, and
#: nested comments. Its Rust lexer does not recognise C raw strings, so turn
#: their prefix into an equal-width ordinary raw prefix before lexing.
_C_RAW_PREFIX_RE = re.compile(r'(?<![\w"])(?:cr|br)(?=#+"|")')


def _multiline_literal_lines(lines: list[str]) -> list[bool]:
    """Mark source lines that belong to a multiline Rust string literal."""
    source = "\n".join(lines)
    source = _C_RAW_PREFIX_RE.sub(" r", source)
    marked = [False] * len(lines)
    line = 0
    for token, value in lex(source, RustLexer(stripnl=False, ensurenl=False)):
        newlines = value.count("\n")
        if newlines and token in String:
            for index in range(line, min(line + newlines + 1, len(lines))):
                marked[index] = True
        line += newlines
    return marked


def _margin(lines: list[str]) -> str:
    """Return the indentation every line with text in ``lines`` shares."""
    return _common_prefix(
        [line[: len(line) - len(line.lstrip())] for line in lines if line.strip()]
    )


def _dedented(lines: list[str]) -> list[str]:
    """Remove the indentation common to ``lines``' text, keeping every line.

    A whitespace-only line is kept exactly as it is, margin included. Its
    spaces can only be a value, such as a line inside a raw string, and the
    highlighter's own ``textwrap.dedent`` blanks it, so a panel that lost
    them no longer matches the sample.
    """
    margin = _margin(lines)
    return [line.removeprefix(margin) if line.strip() else line for line in lines]


def panel_is_run_of(panel: str, source: str) -> bool:
    """Say whether a panel's code is consecutive lines of a sample, verbatim.

    Only what the excerpt macro and the highlighter remove is forgiven: anchor
    lines, the indentation common to the run, and the blank lines around it.
    Relative indentation, trailing spaces, and internal blank lines must
    match, so a changed space inside a raw string is a difference.

    Removing a margin changes indentation inside a multiline string. The
    check rejects that removal when the window touches a multiline literal,
    including a string that started before the excerpt.
    """
    excerpt = _dedented(_code_lines(panel.strip("\n")))
    lines = _code_lines(source)
    literal_lines = _multiline_literal_lines(lines)
    width = len(excerpt)
    return any(excerpt) and any(
        _is_verbatim_window(
            lines[start : start + width],
            excerpt,
            has_multiline_literal=any(literal_lines[start : start + width]),
        )
        for start in range(len(lines) - width + 1)
    )


def _is_verbatim_window(
    window: list[str], excerpt: list[str], *, has_multiline_literal: bool
) -> bool:
    """Say whether ``excerpt`` shows ``window`` without changing a value."""
    if _margin(window) and has_multiline_literal:
        return False
    return _dedented(window) == excerpt


#: A numeric release, with any prerelease identifiers (``0.4.0-alpha1``), or its
#: tag (``v0.4.0-alpha1``); only the version is captured. The guards keep it
#: from starting inside a longer number, from stopping short of an
#: identifier, and from taking a sentence's closing full stop.
_VERSION_RE = re.compile(
    r"(?<![\w.-])v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?)(?![\w-]|\.\w)"
)


def unexpected_versions(text: str, allowed: cabc.Set[str]) -> set[str]:
    """Return each complete version ``text`` names, or tags, that ``allowed`` lacks."""
    return set(_VERSION_RE.findall(text)) - allowed


def unexpected_page_versions(text: str, release: str, mxd_release: str) -> set[str]:
    """Check each sentence's release references in its own context."""
    text = re.sub(r"\bRust \d+\.\d+\.\d+\b", "Rust", text)
    found: set[str] = set()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        contextual = {release}
        if "mxd" in sentence.lower():
            contextual.add(mxd_release)
        if re.search(r"\b(?:moving|migrating) from 0\.3\.0\b", sentence, re.IGNORECASE):
            contextual.add("0.3.0")
        found |= unexpected_versions(sentence, contextual)
    return found


_PROPOSED_RE = re.compile(r"\bProposed\b", re.IGNORECASE)
_HIDDEN_STYLE_RE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden")
_PROPOSAL_LABELS = {
    "wf-proposal": ".wf-proposal__label",
    "wf-proposal-note": ".wf-proposal__label",
    "wf-horizon--proposed": ".wf-label",
}


def _is_hidden(tag: Tag) -> bool:
    """Whether an HTML label is hidden by its own markup or style."""
    if tag.has_attr("hidden") or tag.get("aria-hidden") == "true":
        return True
    if set(tag.get_attribute_list("class")) & {"hidden", "sr-only"}:
        return True
    return bool(_HIDDEN_STYLE_RE.search(str(tag.get("style", ""))))


def _visible_within(text: NavigableString, block: Tag) -> bool:
    """Whether a matching text node reaches ``block`` through visible tags."""
    for ancestor in text.parents:
        if isinstance(ancestor, Tag):
            if _is_hidden(ancestor):
                return False
            if ancestor is block:
                return True
    return False


def _has_visible_proposed_text(block: Tag, *, within: Tag | None = None) -> bool:
    """Find Proposed text with a visible path through the specified container."""
    container = block if within is None else within
    return any(
        _visible_within(text, container) for text in block.find_all(string=_PROPOSED_RE)
    )


def _designated_label(parent: Tag) -> bool:
    """Find a visible status label in a designated proposal container."""
    classes = set(parent.get_attribute_list("class"))
    return any(
        _has_visible_proposed_text(label, within=parent)
        for cls, selector in _PROPOSAL_LABELS.items()
        if cls in classes
        for label in parent.select(selector)
    )


def proposal_link_is_labelled(link: Tag) -> bool:
    """Require Proposed in the link's item or designated proposal status."""
    holder = link.find_parent(["li", "p", "span", "figcaption", "aside"])
    if isinstance(holder, Tag) and _has_visible_proposed_text(holder):
        return True
    return any(
        _designated_label(parent) for parent in link.parents if isinstance(parent, Tag)
    )


def version_reference_blocks(main: Tag) -> cabc.Iterator[str]:
    """Yield visible prose outside sample and command panels."""
    for block in main.select("p, li, dd, h1, h2, h3, figcaption"):
        if block.find_parent(class_="wf-code"):
            continue
        if not block.find_parent(["p", "li", "dd", "figcaption"]):
            yield block.get_text(" ")


def unexpected_checkout_versions(main: Tag, release: str) -> set[str]:
    """Check checkout and wireframe command lines, not other tool versions."""
    codes = main.select(".wf-code--command pre code")
    if len(codes) != len(main.select(".wf-code--command")):
        msg = "command panel has no code"
        raise ValueError(msg)
    lines = (
        line
        for code in codes
        for line in code.get_text().replace("\\\n", " ").splitlines()
    )
    return {
        version
        for line in lines
        if re.search(r"\bgit\s+(?:checkout|switch)\b|\bwireframe\b", line)
        for version in unexpected_versions(line, {release})
    }
