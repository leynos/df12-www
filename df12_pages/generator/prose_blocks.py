r"""Find the prose in a markdown document, leaving out its code blocks.

A document's text can only be edited safely where it is prose: the same
characters inside a code block are a sample the reader is meant to see.
:func:`prose_blocks` divides the lines the way Python-Markdown, which renders
the documentation, does. Inline markup never crosses from one block into the
next, so a caller can look for code spans and links in each block alone.

Example
-------
>>> prose_blocks(["One", "two", "", "    code", "", "Three"])
[range(0, 2), range(5, 6)]
"""

from __future__ import annotations

import itertools
import re
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: How far a line is indented to be code, or to continue a list item.
_INDENT = 4

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
#: A line that is a block by itself: a heading, or a row of a table.
_SINGLE_LINE = re.compile(r"^(?:#{1,6}\s|\s*\|)")


def prose_blocks(lines: cabc.Sequence[str]) -> list[range]:
    """Return the line numbers of each block of prose, in order.

    Parameters
    ----------
    lines : Sequence[str]
        The document's lines, without their line endings.

    Returns
    -------
    list[range]
        One range for each paragraph, list item, heading, and table row. Blank
        lines, fenced code, and indented code are in none of them.

    Examples
    --------
    >>> prose_blocks(["- item", "", "    still the item", "", "        code"])
    [range(0, 1), range(2, 3)]
    """
    blocks: list[range] = []
    depth = 0
    for run in _runs(lines):
        prose = _after_code(run, lines, depth)
        if not prose:
            continue
        items = [number for number in prose if _LIST_ITEM.match(lines[number])]
        if items:
            depth = _level(lines[items[-1]]) + 1
        else:
            depth = min(depth, _level(lines[prose.start]))
        blocks += _split([prose.start, *items], prose.stop)
    return blocks


def _after_code(run: range, lines: cabc.Sequence[str], depth: int) -> range:
    """Return a run without the lines at its start that are indented code."""
    levels = (_level(lines[number]) for number in run)
    return run[sum(1 for _ in itertools.takewhile(depth.__lt__, levels)) :]


def _split(starts: cabc.Iterable[int], stop: int) -> list[range]:
    """Return the ranges that begin at each start, the last ending at ``stop``."""
    edges = [*dict.fromkeys(starts), stop]
    return [range(*pair) for pair in itertools.pairwise(edges)]


def _runs(lines: cabc.Sequence[str]) -> cabc.Iterator[range]:
    """Yield each run of lines that no blank line, fence, or lone line breaks."""

    def _group(number: int) -> int:
        """Return a value shared only by neighbours that belong together."""
        return -number if _SINGLE_LINE.match(lines[number]) else 1

    unfenced = _unfenced_lines(lines)
    for has_text, group in itertools.groupby(
        range(len(lines)), lambda n: n in unfenced and bool(lines[n].strip())
    ):
        if has_text:
            for _, run in itertools.groupby(group, _group):
                numbers = list(run)
                yield range(numbers[0], numbers[-1] + 1)


def _level(line: str) -> int:
    """Return how many whole indents a line starts with, counting tabs."""
    expanded = line.expandtabs(_INDENT)
    return (len(expanded) - len(expanded.lstrip())) // _INDENT


def _unfenced_lines(lines: cabc.Sequence[str]) -> set[int]:
    """Return the numbers of the lines that are not part of a fenced block."""
    unfenced: set[int] = set()
    fence = ""
    for number, line in enumerate(lines):
        match = _FENCE.match(line)
        if fence:
            closes = match and match[1].startswith(fence) and not match[2].strip()
            fence = "" if closes else fence
        elif match and "`" not in match[2]:
            fence = match[1]
        else:
            unfenced.add(number)
    return unfenced
