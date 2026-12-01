"""Text checks the wireframe build tests share, kept apart so each is tested.

``panel_is_run_of`` holds a rendered code panel to the sample lines it was cut
from, and ``unexpected_versions`` finds a release a page names that it should
not. Both are pure, so ``tests/test_wireframe_checks.py`` tests them without a
build.
"""

from __future__ import annotations

import re
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: An mdBook-style anchor line, in a Rust or TOML comment.
_ANCHOR_RE = re.compile(r"^\s*(?://|#)\s*ANCHOR(?:_END)?:")


def _code_lines(text: str) -> list[str]:
    """Return ``text``'s lines with anchor markers dropped, each kept verbatim."""
    return [line for line in text.split("\n") if not _ANCHOR_RE.match(line)]


def _common_prefix(strings: list[str]) -> str:
    """Return the longest prefix every string in ``strings`` shares."""
    if not strings:
        return ""
    shortest, longest = min(strings), max(strings)
    for index, char in enumerate(shortest):
        if char != longest[index]:
            return shortest[:index]
    return shortest


def _dedented(lines: list[str]) -> list[str]:
    """Remove the indentation common to ``lines``' text, keeping every line.

    Unlike ``textwrap.dedent``, a whitespace-only line keeps its spaces, so a
    panel that blanked one, as the highlighter's own dedent does, no longer
    matches a raw string that holds them.
    """
    indents = [line[: len(line) - len(line.lstrip())] for line in lines if line.strip()]
    margin = _common_prefix(indents)
    return [line.removeprefix(margin) for line in lines]


def panel_is_run_of(panel: str, source: str) -> bool:
    """Say whether a panel's code is consecutive lines of a sample, verbatim.

    Only what the excerpt macro and the highlighter remove is forgiven: anchor
    lines, the indentation common to the run, and the blank lines around it.
    Relative indentation, trailing spaces, and internal blank lines must
    match, so a changed space inside a raw string is a difference.
    """
    excerpt = _dedented(_code_lines(panel.strip("\n")))
    lines = _code_lines(source)
    width = len(excerpt)
    return any(excerpt) and any(
        _dedented(lines[start : start + width]) == excerpt
        for start in range(len(lines) - width + 1)
    )


#: A 0.x release, with any prerelease identifiers (``0.4.0-alpha1``), or its
#: tag (``v0.4.0-alpha1``); only the version is captured. The guards keep it
#: from starting inside a longer number, from stopping short of an
#: identifier, and from taking a sentence's closing full stop.
_VERSION_RE = re.compile(
    r"(?<![\w.-])v?(0\.\d+\.\d+(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?)(?![\w-]|\.\w)"
)


def unexpected_versions(text: str, allowed: cabc.Set[str]) -> set[str]:
    """Return each complete version ``text`` names, or tags, that ``allowed`` lacks."""
    return set(_VERSION_RE.findall(text)) - allowed
