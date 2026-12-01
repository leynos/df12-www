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


#: The start of a Rust raw string, ``r"`` or ``r#"`` and so on, possibly a
#: byte or C string (``br"``, ``cr#"``); the guard keeps the ``r"`` ending
#: ``"builder"`` out.
_RAW_OPEN_RE = re.compile(r'(?<![\w"])[bc]?r(#*)"')


def _opens_raw_string(line: str) -> bool:
    """Say whether ``line`` opens a raw string that it does not close."""
    position = 0
    while match := _RAW_OPEN_RE.search(line, position):
        closing = '"' + match.group(1)
        end = line.find(closing, match.end())
        if end == -1:
            return True
        position = end + len(closing)
    return False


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

    Removing a margin is itself a change of value for a raw string that runs
    over several lines, since its later lines lose their leading spaces too.
    A run that has a margin and opens such a string therefore cannot be shown
    verbatim, and is never a match.
    """
    excerpt = _dedented(_code_lines(panel.strip("\n")))
    lines = _code_lines(source)
    width = len(excerpt)
    return any(excerpt) and any(
        _is_verbatim_window(lines[start : start + width], excerpt)
        for start in range(len(lines) - width + 1)
    )


def _is_verbatim_window(window: list[str], excerpt: list[str]) -> bool:
    """Say whether ``excerpt`` shows ``window`` without changing a value."""
    if _margin(window) and any(_opens_raw_string(line) for line in window):
        return False
    return _dedented(window) == excerpt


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
