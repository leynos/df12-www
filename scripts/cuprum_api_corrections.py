"""Correct Cuprum docstrings that misdescribe the release the site documents.

The API reference reproduces Cuprum's docstrings verbatim, so a docstring that
describes behaviour the release does not have reaches the site as fact. The
corrections here replace such passages in the parsed docstrings before the
reference is rendered. Each one is tied to the release it was written for:
:func:`apply_corrections` refuses to run against any other release, so moving
the site to a new Cuprum release fails the build until whoever moves it checks
whether the release fixed the passages and removes the corrections it fixed.

Examples
--------
>>> apply_corrections([], "0.2.0b3", corrections=())
[]
"""

from __future__ import annotations

import dataclasses as dc
import typing as typ

from packaging.version import InvalidVersion, Version

if __package__:
    from .cuprum_api_parser import ApiEntry, Docstring, Field
else:
    from cuprum_api_parser import ApiEntry, Docstring, Field

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: The Cuprum release the corrections below were checked against.
CORRECTED_RELEASE = "0.2.0b3"

#: Where the corrections are reported upstream.
UPSTREAM_ISSUE = "https://github.com/leynos/cuprum/issues/834"


@dc.dataclass(frozen=True, slots=True)
class Correction:
    """One passage of one docstring, replaced with an accurate one.

    Attributes
    ----------
    entry : str
        The exported name whose docstring holds the passage.
    member : str | None
        The member of ``entry`` that holds it, or ``None`` for the entry's own
        docstring.
    old : str
        The passage as the release's docstring parses, which must occur
        exactly once in that docstring.
    new : str
        The passage to render in its place, in the same reStructuredText.
    """

    entry: str
    member: str | None
    old: str
    new: str

    @property
    def target(self) -> str:
        """Name the docstring corrected, as ``Entry`` or ``Entry.member``."""
        return self.entry if self.member is None else f"{self.entry}.{self.member}"


#: The passages of Cuprum 0.2.0-beta3 that misdescribe it, reported upstream
#: in :data:`UPSTREAM_ISSUE`.
CORRECTIONS = (
    Correction(
        "ByteStreamReader",
        None,
        "Iteration ends normally for ``EOF``, ``READER_CLOSED``, and "
        "``TRUNCATED_BY_SETTLEMENT``, draining any queued chunks first.",
        "Iteration ends normally for ``EOF`` and ``TRUNCATED_BY_SETTLEMENT`` "
        "once the chunks already queued have been read. ``aclose()`` discards "
        "whatever is still queued and ends iteration: it publishes "
        "``READER_CLOSED``, unless the stream had already reached a terminal "
        "state, which it keeps. Read what is wanted before closing.",
    ),
    Correction(
        "StreamClosure",
        None,
        "Normal terminal states drain any queued items before iteration stops;",
        "``EOF`` and ``TRUNCATED_BY_SETTLEMENT`` drain any queued items before "
        "iteration stops. ``READER_CLOSED`` discards them, as does closing the "
        "reader after another terminal state is published, which keeps that "
        "state;",
    ),
    Correction(
        "BytesCommandResult",
        None,
        "``None`` means capture was disabled.",
        "``None`` means the stream was not captured, or that a spilled "
        ":class:`FileBackedCapture` could not be read back, which the stream's "
        "``captures`` record reports as ``storage_failed``.",
    ),
    Correction(
        "CommandResult",
        None,
        "Captured standard output, or ``None`` when capture was disabled.",
        "Captured standard output, or ``None`` when the stream was not captured "
        "or a :class:`FileBackedCapture` spilled it to a file; the stream's "
        "``captures`` record tells the two apart.",
    ),
    Correction(
        "CommandResult",
        None,
        "Captured standard error, or ``None`` when capture was disabled.",
        "Captured standard error, or ``None`` when the stream was not captured "
        "or a :class:`FileBackedCapture` spilled it to a file; the stream's "
        "``captures`` record tells the two apart.",
    ),
    Correction(
        "PipelineResult",
        "stdout",
        "or ``None`` when capture was disabled.",
        "or ``None`` when it was not captured or a :class:`FileBackedCapture` "
        "spilled it to a file.",
    ),
    Correction(
        "BytesPipelineResult",
        "stdout",
        "or ``None`` when capture was disabled.",
        "or ``None`` when it was not captured or a spilled "
        ":class:`FileBackedCapture` could not be read back.",
    ),
)


class CorrectionError(Exception):
    """Raised when the docstring corrections cannot be applied as written."""


class CorrectionExpiredError(CorrectionError):
    """The site documents a release the corrections were not written for."""


class CorrectionMismatchError(CorrectionError):
    """A correction's passage is not in its docstring exactly once."""


def apply_corrections(
    entries: cabc.Sequence[ApiEntry],
    release: str,
    corrections: cabc.Sequence[Correction] = CORRECTIONS,
    corrected_release: str = CORRECTED_RELEASE,
) -> list[ApiEntry]:
    """Return ``entries`` with each correction's passage replaced.

    Parameters
    ----------
    entries : collections.abc.Sequence[ApiEntry]
        The parsed reference, as :func:`cuprum_api_parser.load_api` returns it.
    release : str
        The Cuprum release the site documents, such as ``0.2.0b3``.
    corrections : collections.abc.Sequence[Correction]
        The corrections to apply; :data:`CORRECTIONS` by default.
    corrected_release : str
        The release the corrections were written for;
        :data:`CORRECTED_RELEASE` by default.

    Returns
    -------
    list[ApiEntry]
        The entries in their original order, corrected.

    Raises
    ------
    CorrectionExpiredError
        When there are corrections and ``release`` is not
        ``corrected_release``: the corrections must be reviewed against the
        new release before the reference can be built.
    CorrectionMismatchError
        When a correction names an entry or member that does not exist, or
        its passage does not occur exactly once in that docstring.

    Examples
    --------
    >>> apply_corrections([], "0.2.0b4", corrections=[])
    []
    """
    if corrections:
        _require_release(release, corrected_release)
    corrected = {entry.name: entry for entry in entries}
    for correction in corrections:
        entry = _entry_for(corrected, correction)
        corrected[entry.name] = _correct_entry(entry, correction)
    return [corrected[entry.name] for entry in entries]


def _require_release(release: str, corrected_release: str) -> None:
    """Refuse a documented release the corrections were not written for."""
    if _version(release) == _version(corrected_release):
        return
    msg = (
        f"scripts/cuprum_api_corrections.py corrects Cuprum "
        f"{corrected_release}'s docstrings, but the site now documents "
        f"{release}. Check whether {release} fixes the passages reported in "
        f"{UPSTREAM_ISSUE}; delete each correction it fixes, set "
        f"CORRECTED_RELEASE to {release} for any it does not, and delete the "
        "module once CORRECTIONS is empty."
    )
    raise CorrectionExpiredError(msg)


def _entry_for(entries: dict[str, ApiEntry], correction: Correction) -> ApiEntry:
    """Return the entry ``correction`` names, or fail if there is none."""
    try:
        return entries[correction.entry]
    except KeyError:
        msg = f"no exported name {correction.entry!r} to correct"
        raise CorrectionMismatchError(msg) from None


def _version(text: str) -> Version:
    """Parse a release under PEP 440, so ``0.2.0-beta3`` equals ``0.2.0b3``."""
    try:
        return Version(text)
    except InvalidVersion as error:
        msg = f"cannot compare Cuprum releases: {error}"
        raise CorrectionExpiredError(msg) from error


def _correct_entry(entry: ApiEntry, correction: Correction) -> ApiEntry:
    """Apply ``correction`` to the entry's docstring or one member's."""
    if correction.member is None:
        return dc.replace(entry, doc=_correct_doc(entry.doc, correction))
    names = [member.name for member in entry.members]
    if names.count(correction.member) != 1:
        msg = f"{entry.name} has no single member {correction.member!r} to correct"
        raise CorrectionMismatchError(msg)
    members = tuple(
        dc.replace(member, doc=_correct_doc(member.doc, correction))
        if member.name == correction.member
        else member
        for member in entry.members
    )
    return dc.replace(entry, members=members)


def _correct_doc(doc: Docstring, correction: Correction) -> Docstring:
    """Replace the passage in whichever part of ``doc`` holds it."""
    old, new = correction.old, correction.new
    found = sum(text.count(old) for text in _texts(doc))
    if found != 1:
        msg = (
            f"{correction.target}'s docstring holds {found} copies of {old!r}, not one"
        )
        raise CorrectionMismatchError(msg)
    return _edit_texts(doc, lambda text: text.replace(old, new))


def _edit_texts(doc: Docstring, edit: cabc.Callable[[str], str]) -> Docstring:
    """Return ``doc`` with ``edit`` applied to every prose string."""
    return Docstring(
        summary=edit(doc.summary),
        body=tuple(map(edit, doc.body)),
        fields={
            section: _edit_fields(fields, edit)
            for section, fields in doc.fields.items()
        },
        texts={
            section: tuple(map(edit, paragraphs))
            for section, paragraphs in doc.texts.items()
        },
        examples=doc.examples,
    )


def _edit_fields(
    fields: tuple[Field, ...], edit: cabc.Callable[[str], str]
) -> tuple[Field, ...]:
    """Return ``fields`` with ``edit`` applied to each description."""
    return tuple(
        dc.replace(field, description=edit(field.description)) for field in fields
    )


def _texts(doc: Docstring) -> cabc.Iterator[str]:
    """Yield every prose string in ``doc`` a correction may target."""
    yield doc.summary
    yield from doc.body
    for fields in doc.fields.values():
        yield from (field.description for field in fields)
    for paragraphs in doc.texts.values():
        yield from paragraphs


__all__ = [
    "CORRECTED_RELEASE",
    "CORRECTIONS",
    "UPSTREAM_ISSUE",
    "Correction",
    "CorrectionError",
    "CorrectionExpiredError",
    "CorrectionMismatchError",
    "apply_corrections",
]
