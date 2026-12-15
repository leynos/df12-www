"""Dataclass constructor signatures in the Cuprum API reference.

A dataclass's constructor takes the fields of its dataclass ancestors as well
as its own, so the reference must render them the way :mod:`dataclasses`
orders them. Cuprum's ``CapturedResult`` narrows two fields it inherits from
``CommandResult``, which is the case this module pins.
"""

from __future__ import annotations

import dataclasses as dc
import importlib.util
import sys
import tempfile
import textwrap
from pathlib import Path

from hypothesis import example, given, reject, settings
from hypothesis import strategies as st

from scripts.cuprum_api_parser import load_api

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

    The keyword-only ``elapsed`` stays where ``dataclasses.fields()`` puts it,
    ahead of ``extra``, and carries its ``kw_only`` marker in its default; the
    generated ``__init__`` would move it last. A redeclared field keeps the
    ancestor's position with the subclass's annotation; a plain mixin's
    annotations and a class variable are not constructor fields.
    """
    (entry,) = load_api(_write_package(tmp_path), "pkg")
    assert entry.signature == (
        "(code: int, text: str, elapsed: float = dc.field(default=0.0, kw_only=True),"
        " extra: int = 0)"
    )


_FIELD_NAMES = ("a", "b", "c")

# How a drawn class declares one name: a positional field with a default, a
# keyword-only field without one, or a class variable.
_DECLARATIONS = {
    "field": "{name}: int = {value}",
    "kw_only": "{name}: int = dc.field(kw_only=True)",
    "classvar": "{name}: typ.ClassVar[int] = {value}",
}

type _Class = tuple[str, bool, list[str], dict[str, str]]


@st.composite
def _dataclass_hierarchies(draw: st.DrawFn) -> list[_Class]:
    """Draw ``(name, is_dataclass, bases, declarations)`` for a few classes.

    Each class may inherit from any earlier class, so the graph is acyclic and
    covers chains, diamonds, and plain mixins. The last class is always a
    dataclass, since it is the one whose constructor is compared.
    """
    count = draw(st.integers(min_value=1, max_value=4))
    classes: list[_Class] = []
    for index in range(count):
        earlier = [name for name, _, _, _ in classes]
        bases = (
            draw(st.lists(st.sampled_from(earlier), unique=True, max_size=2))
            if earlier
            else []
        )
        is_dataclass = index == count - 1 or draw(st.booleans())
        declarations = draw(
            st.dictionaries(
                st.sampled_from(_FIELD_NAMES),
                st.sampled_from(sorted(_DECLARATIONS)),
                max_size=3,
            )
        )
        classes.append((f"K{index}", is_dataclass, bases, declarations))
    return classes


def _render(name: str, kind: str, owner: str) -> str:
    """Render one declaration, with a default that names its owner."""
    return _DECLARATIONS[kind].format(name=name, value=f"{int(owner[1:]) + 1}")


def _hierarchy_module(classes: list[_Class]) -> str:
    """Render the drawn hierarchy as a module exporting its last class."""
    lines = [
        '"""Generated dataclasses."""',
        "import dataclasses as dc",
        "import typing as typ",
        f'__all__ = ["{classes[-1][0]}"]',
        "",
    ]
    for name, is_dataclass, bases, declarations in classes:
        if is_dataclass:
            lines.append("@dc.dataclass")
        lines.append(f"class {name}({', '.join(bases)}):")
        lines.append(f'    """{name}."""')
        lines.extend(
            f"    {_render(field, kind, name)}" for field, kind in declarations.items()
        )
        lines.append("")
    return "\n".join(lines)


def _execute(path: Path) -> type | None:
    """Import the generated module and return its last class, or ``None``."""
    spec = importlib.util.spec_from_file_location("generated_dataclasses", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except TypeError:
        return None
    finally:
        del sys.modules[spec.name]
    return getattr(module, module.__all__[0])


def _interpreter_signature(cls: type) -> str:
    """Render ``dataclasses.fields(cls)`` from the interpreter's own ``Field`` objects.

    Each parameter is spelt from the field's resolved type, its default, and
    its ``kw_only`` flag, in the notation the generated source uses, so the
    oracle never reads the drawn declarations.
    """
    assert dc.is_dataclass(cls)
    params = []
    for item in dc.fields(cls):
        assert isinstance(item.type, type)
        if item.kw_only:
            assert item.default is dc.MISSING
            default = "dc.field(kw_only=True)"
        else:
            default = repr(item.default)
        params.append(f"{item.name}: {item.type.__name__} = {default}")
    return f"({', '.join(params)})"


@given(_dataclass_hierarchies())
# A class variable that hides an inherited field, which sampling can miss.
@example([("K0", True, [], {"a": "field"}), ("K1", True, ["K0"], {"a": "classvar"})])
@settings(max_examples=200, deadline=None)
def test_dataclass_signatures_match_the_interpreter(classes: list[_Class]) -> None:
    """The rendered constructor lists ``dataclasses.fields()`` in order.

    The generated module is imported so that :mod:`dataclasses` itself is
    the oracle for each field's name, position, type, default, and
    ``kw_only`` flag. A hierarchy Python refuses, such as one with no
    consistent method resolution order, is discarded rather than passed.
    """
    with tempfile.TemporaryDirectory() as directory:
        package = Path(directory) / "pkg"
        package.mkdir()
        source = package / "__init__.py"
        source.write_text(_hierarchy_module(classes), encoding="utf-8")
        cls = _execute(source)
        if cls is None:
            reject()
        (entry,) = load_api(Path(directory), "pkg")
    assert entry.signature == _interpreter_signature(cls)
