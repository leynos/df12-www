"""Docstring corrections for the Cuprum release the site documents.

``scripts/cuprum_api_corrections.py`` replaces passages of Cuprum's docstrings
that misdescribe the documented release. The corrections belong to one
release, so these tests pin both halves of that contract: they apply exactly
as written, and they stop the build the moment the site documents another
release.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.build_cuprum_api_data import documented_release
from scripts.cuprum_api_corrections import (
    CORRECTED_RELEASE,
    CORRECTIONS,
    UPSTREAM_ISSUE,
    Correction,
    CorrectionExpiredError,
    CorrectionMismatchError,
    apply_corrections,
)
from scripts.cuprum_api_parser import ApiEntry, Docstring, Field, Member

PAGES_CONFIG = Path(__file__).resolve().parents[1] / "config" / "pages.yaml"


def _doc(
    summary: str = "", *, body: tuple[str, ...] = (), stdout: str = ""
) -> Docstring:
    """Build a docstring with an optional ``stdout`` attribute."""
    fields = {"Attributes": (Field("stdout", "", stdout),)} if stdout else {}
    return Docstring(summary, body, fields, {}, "")


def _entry(name: str, doc: Docstring, members: tuple[Member, ...] = ()) -> ApiEntry:
    """Build an exported class entry."""
    return ApiEntry(name, "class", "pkg", "pkg.py", 1, "", (), doc, members)


def test_the_corrections_target_the_documented_release() -> None:
    """The site's release and the corrections' release move together.

    When ``cuprum_pypi`` moves on, this fails before any checkout is read:
    check whether the new release fixes the passages reported upstream, then
    remove the corrections it fixes.
    """
    assert documented_release(PAGES_CONFIG) == CORRECTED_RELEASE, (
        f"config/pages.yaml documents {documented_release(PAGES_CONFIG)}, but "
        f"scripts/cuprum_api_corrections.py was written for {CORRECTED_RELEASE}; "
        f"review its corrections against {UPSTREAM_ISSUE}"
    )


def test_another_release_refuses_to_build() -> None:
    """A release other than the corrected one fails, naming what to do."""
    with pytest.raises(CorrectionExpiredError) as caught:
        apply_corrections([], "0.2.0b4")
    message = str(caught.value)
    assert "scripts/cuprum_api_corrections.py" in message
    assert UPSTREAM_ISSUE in message
    assert "0.2.0b4" in message


def test_an_unparseable_release_refuses_to_build() -> None:
    """A release PEP 440 cannot read is not mistaken for the corrected one."""
    with pytest.raises(CorrectionExpiredError, match="cannot compare"):
        apply_corrections([], "beta three")


def test_no_corrections_build_against_any_release() -> None:
    """With nothing left to correct, the release check stands down."""
    entries = [_entry("Thing", _doc("Fine."))]
    assert apply_corrections(entries, "1.0.0", corrections=[]) == entries


def test_the_release_is_compared_under_pep_440() -> None:
    """The checkout's ``0.2.0-beta3`` spelling counts as ``0.2.0b3``."""
    entries = [_entry("Thing", _doc("Old."))]
    (corrected,) = apply_corrections(
        entries,
        "0.2.0-beta3",
        corrections=[Correction("Thing", None, "Old.", "New.")],
        corrected_release="0.2.0b3",
    )
    assert corrected.doc.summary == "New."


def test_a_correction_replaces_its_passage_and_nothing_else() -> None:
    """Body paragraphs, attribute descriptions, and members are corrected."""
    member = Member("stdout", "property", "", _doc("Out.", body=("Old tail.",)))
    entries = [
        _entry("Reader", _doc("Reads.", body=("Ends on old close.",))),
        _entry("Result", _doc("Holds.", stdout="None means old."), (member,)),
        _entry("Untouched", _doc("Old close stays here.")),
    ]
    corrections = [
        Correction("Reader", None, "old close", "a new close"),
        Correction("Result", None, "None means old.", "None means new."),
        Correction("Result", "stdout", "Old tail.", "New tail."),
    ]
    reader, result, untouched = apply_corrections(
        entries, CORRECTED_RELEASE, corrections=corrections
    )
    assert reader.doc.body == ("Ends on a new close.",)
    assert result.doc.fields["Attributes"][0].description == "None means new."
    assert result.members[0].doc.body == ("New tail.",)
    assert untouched == entries[2]


@pytest.mark.parametrize(
    ("correction", "complaint"),
    [
        (Correction("Missing", None, "x", "y"), "no exported name"),
        (Correction("Thing", "absent", "x", "y"), "no single member"),
        (Correction("Thing", None, "not there", "y"), "0 copies"),
        (Correction("Thing", None, "twice", "y"), "2 copies"),
    ],
)
def test_a_correction_that_does_not_match_fails(
    correction: Correction, complaint: str
) -> None:
    """A passage that is missing or ambiguous stops the build."""
    entries = [_entry("Thing", _doc("twice, twice."))]
    with pytest.raises(CorrectionMismatchError, match=complaint):
        apply_corrections(entries, CORRECTED_RELEASE, corrections=[correction])


def test_every_correction_says_something_new() -> None:
    """A correction that leaves its passage unchanged is a mistake."""
    assert all(correction.old != correction.new for correction in CORRECTIONS)
