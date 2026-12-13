"""Dataclass constructor signatures in the Cuprum API reference.

A dataclass's constructor takes the fields of its dataclass ancestors as well
as its own, so the reference must render them the way :mod:`dataclasses`
orders them. Cuprum's ``CapturedResult`` narrows two fields it inherits from
``CommandResult``, which is the case this module pins.
"""

from __future__ import annotations

import textwrap
import typing as typ

from scripts.cuprum_api_parser import load_api

if typ.TYPE_CHECKING:
    from pathlib import Path

PACKAGE = {
    "__init__.py": '''
        """A fixture package."""
        from pkg.results import Narrow
        __all__ = ["Narrow"]
        ''',
    "results.py": '''
        """Results."""
        import dataclasses as dc
        import typing as typ


        class _Tagged:
            """A plain mixin."""

            tag: str


        @dc.dataclass(frozen=True)
        class Base:
            """A base result."""

            code: int
            text: str | None
            elapsed: float = dc.field(default=0.0, kw_only=True)
            KIND: typ.ClassVar[str] = "base"


        @dc.dataclass(frozen=True)
        class Narrow(_Tagged, Base):
            """A narrowed result."""

            text: str
            extra: int = 0
        ''',
}


def _write_package(root: Path) -> Path:
    """Write the fixture package under ``root`` and return ``root``."""
    for relative, source in PACKAGE.items():
        path = root / "pkg" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source).lstrip(), encoding="utf-8")
    return root


def test_a_dataclass_signature_includes_inherited_fields(tmp_path: Path) -> None:
    """A subclass lists its dataclass ancestors' fields first, as ``dataclasses`` does.

    A redeclared field keeps the ancestor's position with the subclass's
    annotation; a plain mixin's annotations and a class variable are not
    constructor fields.
    """
    (entry,) = load_api(_write_package(tmp_path), "pkg")
    assert entry.signature == (
        "(code: int, text: str, elapsed: float = dc.field(default=0.0, kw_only=True),"
        " extra: int = 0)"
    )
