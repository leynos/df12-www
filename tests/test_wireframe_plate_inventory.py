"""Patch inventory checks for the Wireframe plates and poster overrides."""

from __future__ import annotations

import dataclasses as dc
import hashlib
import re
import typing as typ

import pytest

from scripts import import_wireframe_plates as plates
from scripts import render_wireframe_posters as posters

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path


@dc.dataclass(frozen=True)
class Hunk:
    """One hunk of a unified diff: its section header and prefixed lines."""

    header: str
    lines: list[str]

    def side(self, prefixes: str) -> list[str]:
        """Return the hunk's lines whose prefix is in ``prefixes``, unprefixed."""
        return [line[1:] for line in self.lines if line[:1] in prefixes]


HUNK_HEADER = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@ ?(.*)$")


def _hunks(patch: Path) -> dict[str, list[Hunk]]:
    """Return each file's hunks in a unified diff, keyed by the new path.

    Hunk bodies are consumed by the line counts in each ``@@`` header, so a
    removed line that happens to start with ``--`` is not mistaken for a file
    header.
    """
    files: dict[str, list[Hunk]] = {}
    lines = iter(patch.read_text(encoding="utf-8").splitlines())
    current = ""
    for line in lines:
        if line.startswith("+++ "):
            current = line[4:].removeprefix("b/")
            continue
        match = HUNK_HEADER.match(line)
        if match is None:
            continue
        old, new = (int(count or 1) for count in match.group(1, 2))
        body = _hunk_body(lines, old, new)
        files.setdefault(current, []).append(Hunk(match.group(3), body))
    return files


def _hunk_body(lines: cabc.Iterator[str], old: int, new: int) -> list[str]:
    """Consume one hunk: ``old`` removed or context lines, ``new`` added or context."""
    body: list[str] = []
    while old or new:
        text = next(lines)
        if not text.startswith("\\"):
            body.append(text)
            old -= text[:1] in " -"
            new -= text[:1] in " +"
    return body


#: The pinned source binds each exported scene builder to its plates in code
#: the patches do not carry, so the binding is restated here. A patch to a
#: builder missing from this table fails the test below until it is added.
SCENE_BUILDERS = {"corridor": {"09"}, "complexityDiagram": {"28"}}
#: Files whose changes alter the runtime or the catalogue's text, not any
#: scene's drawing, so they never make a poster wrong.
NON_SCENE_FILES = {"src/catalog.js", "src/renderer.js", "src/wireframe-plate.js"}
#: The instrument scenes, one ``NN() {`` method each in ``src/plates.js``.
SCENE_START = re.compile(r"^ {4}(\d+)\(\) \{$")
SCENE_END = "    },"
#: The original scene-table migration changes shared helpers outside scene
#: bodies. Only those reviewed changes are exempt from scene attribution.
STRUCTURAL_SCENE_EDITS = (
    "e24bfe2ff9a0bff0fd6bc5dd96b18069df0785cb685b86054e5e9e418054d1b4"
)


def _contains_run(haystack: list[str], needle: list[str]) -> bool:
    """Return whether ``needle`` occurs as a contiguous run in ``haystack``."""
    width = len(needle)
    return any(
        haystack[i : i + width] == needle for i in range(len(haystack) - width + 1)
    )


def _scene_bodies(lines: list[str]) -> cabc.Iterator[tuple[str, list[str], range]]:
    """Yield each complete scene's plate ID, body, and span in ``lines``."""
    for index, line in enumerate(lines):
        if match := SCENE_START.match(line):
            try:
                end = lines.index(SCENE_END, index)
            except ValueError as error:
                message = f"scene {match.group(1)} has no closing delimiter in its hunk"
                raise AssertionError(message) from error
            body = [text.strip() for text in lines[index + 1 : end]]
            yield f"{int(match.group(1)):02d}", body, range(index, end + 1)


def _changed_outside_scenes(hunk: Hunk, side: str, spans: list[range]) -> list[str]:
    """Return changed lines no complete scene in this hunk can explain."""
    position = 0
    outside = []
    for line in hunk.lines:
        if line[:1] in f" {side}":
            if line.startswith(side) and not any(position in span for span in spans):
                outside.append(line)
            position += 1
    return outside


def _scene_hunk_edits(hunk: Hunk) -> list[str]:
    """Require complete scenes and return changed lines outside their spans."""
    after = [span for _, _, span in _scene_bodies(hunk.side(" +"))]
    assert after, (
        "src/plates.js has a partial or unattributable scene hunk; "
        "inspect the full source and update the poster inventory"
    )
    before = [span for _, _, span in _scene_bodies(hunk.side(" -"))]
    return _changed_outside_scenes(hunk, "+", after) + _changed_outside_scenes(
        hunk, "-", before
    )


def _verify_scene_structure(hunks: list[Hunk], patch: Path | None) -> None:
    """Reject changes outside complete scenes unless they match the migration."""
    outside = [line for hunk in hunks for line in _scene_hunk_edits(hunk)]
    approved_structure = (
        patch is not None
        and patch.name == "diagram-plates.patch"
        and hashlib.sha256("\n".join(outside).encode()).hexdigest()
        == STRUCTURAL_SCENE_EDITS
    )
    assert not outside or approved_structure, (
        "src/plates.js edits fall outside complete scene bodies; "
        f"inspect the full source and update the poster inventory: {outside[:3]}"
    )


def _redrawn_instrument_scenes(
    hunks: list[Hunk], *, patch: Path | None = None
) -> set[str]:
    """Return the instrument scenes whose bodies are new rather than moved."""
    _verify_scene_structure(hunks, patch)
    before = [line.strip() for hunk in hunks for line in hunk.side(" -")]
    after = [line for hunk in hunks for line in hunk.side(" +")]
    return {
        plate
        for plate, body, _ in _scene_bodies(after)
        if not _contains_run(before, body)
    }


def test_partial_scene_hunks_require_explicit_inventory_review() -> None:
    """A colour-only hunk cannot silently pass without a scene attribution."""
    with pytest.raises(AssertionError, match="partial or unattributable"):
        _redrawn_instrument_scenes(
            [
                Hunk(
                    "",
                    ["     d.circle(0, 0, C.blue);", "+    d.circle(0, 0, C.green);"],
                )
            ]
        )
    with pytest.raises(AssertionError, match="no closing delimiter"):
        _redrawn_instrument_scenes([Hunk("", ["+    10() {", "+      title('x');"])])
    with pytest.raises(AssertionError, match="outside complete scene bodies"):
        _redrawn_instrument_scenes(
            [
                Hunk(
                    "",
                    [
                        "+    10() {",
                        "+      title('x');",
                        "+    },",
                        "+      d.circle(0, 0, C.green);",
                    ],
                )
            ]
        )


def _builders_named(hunks: list[Hunk]) -> set[str]:
    """Return the exported functions named in the hunks' section headers."""
    names = (re.match(r"export function (\w+)\(", hunk.header) for hunk in hunks)
    return {name.group(1) for name in names if name}


def _plates_changed_by_patch(path: str, hunks: list[Hunk], patch: Path) -> set[str]:
    """Classify one patched source file's poster impact."""
    if path in NON_SCENE_FILES:
        return set()
    if path == "src/plates.js":
        return _redrawn_instrument_scenes(hunks, patch=patch)
    builders = _builders_named(hunks)
    assert builders, f"{patch.name}: no exported builder named in {path}"
    unmapped = builders - SCENE_BUILDERS.keys()
    assert not unmapped, f"{patch.name}: map {sorted(unmapped)} to plates"
    return set().union(*(SCENE_BUILDERS[builder] for builder in builders))


def test_patched_names_exactly_the_plates_the_patches_redraw_or_add() -> None:
    """``PATCHED`` is derived from what the patches under wireframe-plates/ draw.

    Two kinds of hunk change what a plate looks like. In ``src/plates.js`` the
    instrument plates are ``NN() {`` methods of one ``scenes`` table; a method
    is redrawn or new unless its whole body already appears, line for line, in
    the removed and context text — plate 06 is only moved into the table, so
    its source poster stays right. A hunk without a complete scene refuses
    classification until its poster inventory is reviewed. In other files a section
    header names the exported builder it falls in, mapped to plates by
    ``SCENE_BUILDERS``; a helper hunk (``chassis`` above ``label``) counts
    through the builder the same patch names. Catalogue, renderer, and element
    changes are runtime or text, not drawing, and any other file fails the
    test so that a new kind of patch is classified deliberately.
    """
    derived = set().union(
        *(
            _plates_changed_by_patch(path, hunks, patch)
            for patch in sorted(plates.PATCHES.glob("*.patch"))
            for path, hunks in _hunks(patch).items()
        )
    )
    assert len(set(posters.PATCHED)) == len(posters.PATCHED), "PATCHED repeats a plate"
    assert set(posters.PATCHED) == derived, (
        f"PATCHED omits {sorted(derived - set(posters.PATCHED))}; "
        f"lists unchanged plates {sorted(set(posters.PATCHED) - derived)}"
    )
    assert derived <= set(plates.POSTERS), "a patched plate is not published"
